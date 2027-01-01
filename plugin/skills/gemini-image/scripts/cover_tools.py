#!/usr/bin/env python3
"""Decode Gemini canvas dataURL/base64 (or image file) and optionally crop WeChat covers.

Usage:
  python3 cover_tools.py --b64 /tmp/cover.txt --out-dir /path/to/images --mode wechat
  python3 cover_tools.py --png /path/to/src.png --out-dir /path/to/images --mode raw
Prints one ASCII-only JSON object to stdout; exits 1 on failure (argument errors included).

Output safety:
  * Every final resolved output name (including an auto-assigned "-N" suffix and the derived
    JPG names) has its own exclusive OS lock. A run acquires the locks of all its final target
    names (in sorted order) before reserving or replacing anything, so ordinary and
    explicit-overwrite runs, auto-suffixed runs and runs with another prefix that resolves to
    the same final name can never interleave or take over a placeholder another run is still
    writing. Lock files are hidden 0600 files ".gemini-cover-<hash>.lock" in the target
    directory, one per locked final file name, and are OS mutexes only: they are never
    truncated, written or unlinked. A symlink, a non-regular file or a hard-linked lock file
    (st_nlink != 1) is refused untouched. A run whose target lock is held by another process
    fails with a JSON error (ok=false, code="locked") and writes nothing; only real lock
    contention (EAGAIN/EWOULDBLOCK, or EACCES/EDEADLOCK on Windows) is reported as
    code="locked", any other lock error (for example a filesystem that does not support
    flock) is reported as a plain failure.
  * In the ordinary mode every planned output name is reserved exclusively (O_CREAT|O_EXCL)
    inside the target directory before anything is written. When a name is already taken the
    whole group is renamed with a "-N" suffix and the actual paths are returned in "files".
    Each placeholder records its (st_dev, st_ino) from the open descriptor; a release only
    unlinks a placeholder whose inode is still this run's placeholder, and the commit of a
    reserved target re-checks the same (st_dev, st_ino) record right before it replaces the
    placeholder — a placeholder another task replaced makes the run refuse to write over it.
  * Bytes are written to an exclusive temp file inside the target directory, handed to Pillow
    as a file object, then moved into place with os.replace, which never follows a symlink at
    the destination.
  * Existing symlinks and non-regular files are never followed, replaced or overwritten.
    Replacing an existing regular file requires the explicit --overwrite flag; new files are written 0600 (private) and an
    overwrite keeps the existing file's mode.
"""
from __future__ import annotations

import argparse
import base64
import errno
import hashlib
import io
import json
import math
import os
import stat
import sys
import tempfile
import unicodedata
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
try:
    import msvcrt
except ImportError:  # POSIX
    msvcrt = None

from PIL import Image


def load_bytes(b64_path: str | None, png_path: str | None) -> bytes:
    if b64_path:
        text = Path(b64_path).read_text(encoding="utf-8").strip()
        if text.startswith("data:"):
            comma = text.find(",")
            if comma < 0:
                raise ValueError("invalid data URL (no comma)")
            text = text[comma + 1:]
        text = "".join(text.split())
        return base64.b64decode(text, validate=True)
    if png_path:
        return Path(png_path).read_bytes()
    raise ValueError("one of --b64 or --png is required")


def to_rgb(im: Image.Image) -> Image.Image:
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        return bg
    return im.convert("RGB")


def _reserve(path: Path):
    """Exclusively create an empty placeholder; None when the name is already taken.

    Returns the placeholder's (st_dev, st_ino) ownership record, read from the open descriptor itself (never from a
    later path lookup), so a release can verify the file at that path is still this run's placeholder. Created with
    mode 0o600 (never world-readable by default); the final file's mode is settled in safe_save.
    """
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return None
    try:
        st = os.fstat(fd)
    finally:
        os.close(fd)
    return (st.st_dev, st.st_ino)


def _lock_name(target_name: str) -> str:
    """Lock file name for one final output file name (the OS mutex key is the resolved target, never the input prefix).

    Normalized to Unicode NFC and case-folded so on case-insensitive / normalizing filesystems (macOS APFS default) names
    that address the same physical file (cover.png / Cover.png, or café vs cafe + combining acute) share one OS lock;
    on case-sensitive filesystems this only serializes those variants.
    """
    normalized = unicodedata.normalize("NFC", target_name).casefold()
    digest = hashlib.sha256(("cover-target:" + normalized).encode("utf-8", "surrogatepass")).hexdigest()[:12]
    return f".gemini-cover-{digest}.lock"


_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def _is_reparse(st) -> bool:
    return bool(getattr(st, "st_file_attributes", 0) & _REPARSE_POINT)


class _TargetLock:
    """Exclusive, non-blocking OS lock on ONE final output file name.

    The lock file is a pure OS mutex: it is opened without O_TRUNC and nothing is ever written to or truncated from
    it, so pointing the lock path at a hard link can never modify the linked file. A symlink, a non-regular file, a
    Windows reparse point or a hard-linked file (st_nlink != 1) is refused untouched; after locking, the path is
    re-checked against the open descriptor so a file swapped in during the open is caught. The OS releases the lock
    when the process exits. The lock file is never unlinked (another process may already hold the same inode).
    """

    def __init__(self, out_dir: Path, target_name: str, prefix_label: str):
        self.path = out_dir / _lock_name(target_name)
        self.out_dir = out_dir
        self.target_name = target_name
        self.prefix_label = prefix_label
        self.fd = None

    def _locked_error(self, cause: OSError) -> ValueError:
        return ValueError(
            "another cover_tools run is writing this output group (directory "
            + str(self.out_dir) + ", prefix " + repr(self.prefix_label) + ", target " + repr(self.target_name)
            + "); nothing was written — retry after it finishes"
        )

    def acquire(self) -> None:
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(str(self.path), flags, 0o600)
        except OSError as e:
            raise ValueError(f"cannot open the output-group lock {self.path}: {e}") from e
        ok = False
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise ValueError(f"refusing to use a non-regular output-group lock: {self.path}")
            if _is_reparse(st):
                raise ValueError(f"refusing to use a symlink / reparse-point output-group lock: {self.path}")
            if st.st_nlink != 1:
                raise ValueError(
                    f"refusing to use a hard-linked output-group lock (link count {st.st_nlink}): {self.path}"
                )
            # The path must still name the very inode we opened: a file swapped in before the lock is not used.
            try:
                lst = os.lstat(self.path)
            except OSError as e:
                raise ValueError(f"cannot verify the output-group lock {self.path}: {e}") from e
            if (lst.st_dev, lst.st_ino) != (st.st_dev, st.st_ino) or not stat.S_ISREG(lst.st_mode) or _is_reparse(lst):
                raise ValueError(f"the output-group lock changed while it was being opened: {self.path}")
            try:
                if fcntl is not None:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except OSError as e:
                        if getattr(e, "errno", None) in (errno.EAGAIN, getattr(errno, "EWOULDBLOCK", errno.EAGAIN)):
                            raise self._locked_error(e) from e
                        raise ValueError(f"cannot lock the output-group lock {self.path}: {e}") from e
                elif msvcrt is not None:
                    try:
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    except OSError as e:
                        if getattr(e, "errno", None) in (errno.EACCES, getattr(errno, "EDEADLOCK", errno.EACCES)):
                            raise self._locked_error(e) from e
                        raise ValueError(f"cannot lock the output-group lock {self.path}: {e}") from e
                else:
                    raise ValueError("no file-locking primitive is available on this platform")
            except OSError as e:
                raise ValueError(f"cannot lock the output-group lock {self.path}: {e}") from e
            self.fd = fd
            ok = True
        finally:
            if not ok:
                try:
                    if fcntl is not None:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                try:
                    os.close(fd)
                except OSError:
                    pass

    def release(self) -> None:
        fd, self.fd = self.fd, None
        if fd is None:
            return
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
            elif msvcrt is not None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass


def _acquire_locks(out_dir: Path, target_names: list[str], prefix_label: str) -> list["_TargetLock"]:
    """Acquire one lock per final output file name, in sorted order; release all on any failure."""
    locks: list[_TargetLock] = []
    try:
        for name in sorted(set(target_names)):
            lk = _TargetLock(out_dir, name, prefix_label)
            lk.acquire()
            locks.append(lk)
        return locks
    except BaseException:
        for lk in reversed(locks):
            lk.release()
        raise


def _release_locks(locks: list["_TargetLock"]) -> None:
    for lk in reversed(locks):
        try:
            lk.release()
        except Exception:
            pass
    locks.clear()


class _NameTaken(Exception):
    """Internal: a placeholder name already exists."""


class _JsonArgumentParser(argparse.ArgumentParser):
    """Argument errors use the same JSON + exit-code contract as runtime errors."""

    def error(self, message):
        raise ValueError('argument error: ' + message)


def _release(owned) -> None:
    """Unlink only placeholders that are still this run's own placeholder (same device and inode)."""
    for p, owner in owned:
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        if (st.st_dev, st.st_ino) != owner:
            continue
        # #14: only an EMPTY, singly-linked placeholder may be released. Content another program wrote into the
        # placeholder (or a file it hard-linked elsewhere) is never deleted.
        if st.st_size != 0 or st.st_nlink != 1:
            continue
        try:
            os.unlink(p)
        except OSError:
            pass


def plan_targets(out_dir: Path, prefix: str, mode: str, h900: int, overwrite: bool):
    """Return ([(path, kind, reserved, owner)], suffix, locks) for a name group free or explicitly overwritten.

    The locks of every FINAL resolved target name (including the "-N" suffix and the derived JPG names) are acquired
    in sorted order before anything is reserved or replaced, and stay held until the run finishes. Every target must
    be a direct child of the resolved out_dir: a prefix with path or drive semantics must never escape the directory
    the caller chose. A group is reserved atomically: if any placeholder cannot be created, the ones already created
    and the candidate locks are released before the next attempt (or before raising).
    """

    def names(k: int):
        suffix = "" if k == 0 else f"-{k}"
        out = [(f"{prefix}{suffix}.png", "png")]
        if mode == "wechat":
            out.append((f"{prefix}{suffix}_900x{h900}.jpg", "jpg900"))
            out.append((f"{prefix}{suffix}.jpg", "jpgbig"))
        return out

    def checked(p: Path) -> Path:
        if p.parent != out_dir:
            raise ValueError(f"target escapes the output directory: {p} (out_dir={out_dir})")
        return p

    if overwrite:
        group = names(0)
        for name, _kind in group:
            checked(out_dir / name)
        locks = _acquire_locks(out_dir, [name for name, _kind in group], prefix)
        try:
            targets = []
            for name, kind in group:
                p = checked(out_dir / name)
                # Save the verified regular file's identity and permission bits at planning time. The commit re-checks
                # this exact snapshot; it never re-reads permissions from a path that may have been swapped for a symlink.
                # Only rwx permission bits are kept (mode & 0o777): setuid/setgid/sticky are never inherited onto the new file.
                snap = None
                if os.path.lexists(p):
                    st = os.lstat(p)
                    if stat.S_ISLNK(st.st_mode) or _is_reparse(st) or not stat.S_ISREG(st.st_mode):
                        raise ValueError(f"refusing to overwrite a non-regular file: {p}")
                    snap = (st.st_dev, st.st_ino, stat.S_IMODE(st.st_mode) & 0o777)
                targets.append((p, kind, False, None, snap))
            return targets, "", locks
        except BaseException:
            _release_locks(locks)
            raise

    for k in range(0, 10000):
        group = names(k)
        for name, _kind in group:
            checked(out_dir / name)
        locks = _acquire_locks(out_dir, [name for name, _kind in group], prefix)
        reserved = []
        try:
            for name, kind in group:
                p = checked(out_dir / name)
                owner = _reserve(p)
                if owner is None:
                    raise _NameTaken()
                reserved.append((p, kind, True, owner, None))
            return reserved, ("" if k == 0 else f"-{k}"), locks
        except _NameTaken:
            _release([(p, owner) for p, _k, _r, owner, _s in reserved if owner is not None])
            _release_locks(locks)
        except BaseException:
            # An unexpected failure (OSError, a target escaping out_dir, ...) must not leave placeholders behind.
            _release([(p, owner) for p, _k, _r, owner, _s in reserved if owner is not None])
            _release_locks(locks)
            raise
    raise ValueError(f"could not reserve free output names in {out_dir}")


_NO_OVERWRITE = object()


def _verify_overwrite_target(target: Path, snapshot) -> None:
    """Re-check the planning-time target snapshot right before commit.

    snapshot is None when the target did not exist at planning; otherwise it is (st_dev, st_ino, rwx-mode) of a verified
    regular non-symlink file (mode keeps only the rwx bits, never setuid/setgid/sticky). Any change (new file appeared, target disappeared, became a symlink/reparse point/non-regular
    file, or a different inode) refuses the overwrite; permissions are only ever taken from the saved snapshot.
    """
    if snapshot is None:
        if os.path.lexists(target):
            raise ValueError(f"the overwrite target {target} changed after planning (a file appeared); refusing to write over it")
        return
    try:
        cur = os.lstat(target)
    except OSError as e:
        raise ValueError(f"the overwrite target {target} disappeared before it could be committed: {e}") from e
    dev, ino, _mode = snapshot
    if stat.S_ISLNK(cur.st_mode) or _is_reparse(cur) or not stat.S_ISREG(cur.st_mode):
        raise ValueError(f"the overwrite target {target} changed into a non-regular file or symlink; refusing to write over it")
    if (cur.st_dev, cur.st_ino) != (dev, ino):
        raise ValueError(f"the overwrite target {target} was replaced by another file after planning; refusing to write over it")
    # #6: permissions are also part of the verified snapshot. If the file was tightened after planning, restoring the
    # old (wider) rwx bits would widen it again; refuse the overwrite instead of ever granting more access.
    cur_mode = stat.S_IMODE(cur.st_mode) & 0o777
    if cur_mode != _mode:
        raise ValueError(
            f"the overwrite target {target} had its permissions changed after planning ({oct(_mode)} -> {oct(cur_mode)}); refusing to write over it"
        )


def safe_save(im: Image.Image, target: Path, fmt: str, expected_owner=None, overwrite_snapshot=_NO_OVERWRITE, **kw) -> None:
    """Write through an exclusive temp file in the target directory, then atomically replace.

    Permissions: a NEW file (including one that replaces this run's own 0-byte placeholder) stays 0600 — private, and never
    wider than any umask; an explicit --overwrite keeps only the rwx permission bits (mode & 0o777) saved from the verified
    regular target at planning time and re-checks that target's identity/type right before the replace (a target swapped for a symlink or another
    file is refused, and permissions are never re-read from an unverified path). For a reserved target, expected_owner is
    the (st_dev, st_ino) record of this run's placeholder: right before the atomic replace the path must still be that
    very inode, otherwise the commit is refused and the temp file is removed.
    """
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix="." + target.name + ".", suffix=".part")
    try:
        tmp_identity = None
        with os.fdopen(fd, "wb") as fh:
            im.save(fh, format=fmt, **kw)
            fh.flush()
            os.fsync(fh.fileno())
            tmp_identity = os.fstat(fh.fileno())
            if overwrite_snapshot is not _NO_OVERWRITE:
                _verify_overwrite_target(target, overwrite_snapshot)
                if overwrite_snapshot is not None:
                    # Set the saved rwx bits on the STILL-OPEN temp fd (never by path, so a swapped temp path can never be
                    # chmod-ed). Platforms without os.fchmod skip the mode copy instead of falling back to os.chmod(path).
                    try:
                        os.fchmod(fh.fileno(), overwrite_snapshot[2])
                    except (AttributeError, OSError):
                        pass
        if expected_owner is not None:
            try:
                cur = os.lstat(target)
            except OSError as e:
                raise ValueError(f"the reserved placeholder {target} disappeared before it could be committed: {e}") from e
            if not stat.S_ISREG(cur.st_mode) or _is_reparse(cur) or (cur.st_dev, cur.st_ino) != tuple(expected_owner):
                raise ValueError(
                    f"the reserved placeholder {target} was replaced by another file; refusing to write over it"
                )
            # #14: inode identity alone is not enough — a different program may have written into our placeholder or
            # hard-linked it. Refuse the commit instead of overwriting (or later deleting) that content.
            if cur.st_size != 0:
                raise ValueError(f"the reserved placeholder {target} is no longer empty; refusing to overwrite another program's content")
            if cur.st_nlink != 1:
                raise ValueError(f"the reserved placeholder {target} has {cur.st_nlink} hard links; refusing to write over it")
        # The commit path must still be the very temp file that was written (saved fstat identity, regular non-link file).
        try:
            cur_tmp = os.lstat(tmp)
        except OSError as e:
            raise ValueError(f"the temporary output file {tmp} disappeared before commit: {e}") from e
        if (
            stat.S_ISLNK(cur_tmp.st_mode)
            or _is_reparse(cur_tmp)
            or not stat.S_ISREG(cur_tmp.st_mode)
            or tmp_identity is None
            or (cur_tmp.st_dev, cur_tmp.st_ino) != (tmp_identity.st_dev, tmp_identity.st_ino)
        ):
            raise ValueError(f"the temporary output file {tmp} was replaced or is not the file that was written; refusing to commit it")
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main() -> int:
    ap = _JsonArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--b64", help="text file holding data:image/...;base64,... or raw base64")
    src.add_argument("--png", help="existing image file path")
    ap.add_argument("--out-dir", required=True, help="target image directory")
    ap.add_argument("--mode", choices=["wechat", "raw"], default="wechat")
    ap.add_argument("--aspect", type=float, default=900.0 / 383.0, help="crop width/height ratio (default 900/383)")
    ap.add_argument("--prefix", default="cover", help="output file basename prefix")
    ap.add_argument("--overwrite", action="store_true", help="explicitly replace existing regular output files")
    try:
        args = ap.parse_args()
    except SystemExit as e:
        # --help (and anything else that exits cleanly) keeps the standard behavior.
        return int(e.code or 0)
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=True))
        return 1

    reserved: list[tuple[Path, tuple]] = []
    pending: set[str] = set()
    locks: list[_TargetLock] = []
    written = []
    suffix = None
    try:
        if not math.isfinite(args.aspect) or not (0.2 <= args.aspect <= 10):
            raise ValueError("--aspect must be a finite number between 0.2 and 10")
        prefix = args.prefix
        # A prefix must be a plain file name: no separators, no Windows drive/UNC semantics (also covers drive-relative
        # `c:name` and NTFS alternate data streams `name:stream`), no parent reference, no empty name.
        if (
            not prefix
            or prefix in (".", "..")
            or any(ch in prefix for ch in ("/", "\\", "\x00"))
            or ":" in prefix
        ):
            raise ValueError(f"--prefix must be a plain file name without path separators, drive letters or parent references: {prefix!r}")
        raw = load_bytes(args.b64, args.png)
        im = Image.open(io.BytesIO(raw))
        im.load()
        w, h = im.size
        out_dir = Path(args.out_dir).expanduser().resolve()

        crop = None
        x0 = y0 = 0
        h900 = 0
        if args.mode == "wechat":
            rgb = to_rgb(im)
            # Center-crop to target aspect first: wide sources crop left/right, tall sources crop top/bottom
            if w / h > args.aspect:
                crop_h = h
                crop_w = min(w, max(1, round(h * args.aspect)))
            else:
                crop_w = w
                crop_h = min(h, max(1, round(w / args.aspect)))
            x0 = (w - crop_w) // 2
            y0 = (h - crop_h) // 2
            crop = rgb.crop((x0, y0, x0 + crop_w, y0 + crop_h))
            w900 = 900
            h900 = max(1, round(w900 / args.aspect))
            wbig = 2400
            hbig = max(1, round(wbig / args.aspect))
            if min(crop.width, crop.height, h900, hbig) <= 0:
                raise ValueError(f"crop dimensions invalid for --aspect {args.aspect}: {crop.size}, h900={h900}, hbig={hbig}")

        out_dir.mkdir(parents=True, exist_ok=True)
        targets, suffix, locks = plan_targets(out_dir, prefix, args.mode, h900, args.overwrite)
        reserved = [(p, owner) for p, _kind, is_reserved, owner, _snap in targets if is_reserved and owner is not None]
        pending = {str(p) for p, _k, is_reserved, _o, _s in targets if is_reserved}
        for path, kind, is_reserved, owner, overwrite_snap in targets:
            expected_owner = owner if is_reserved else None
            save_kw = {"expected_owner": expected_owner} if is_reserved else {"overwrite_snapshot": overwrite_snap}
            if kind == "png":
                safe_save(im, path, "PNG", **save_kw)
                written.append({"file": str(path), "w": w, "h": h})
            elif kind == "jpg900":
                safe_save(crop.resize((900, h900), Image.LANCZOS), path, "JPEG", **save_kw, quality=92)
                written.append({"file": str(path), "w": 900, "h": h900})
            else:
                wbig = 2400
                hbig = max(1, round(wbig / args.aspect))
                safe_save(crop.resize((wbig, hbig), Image.LANCZOS), path, "JPEG", **save_kw, quality=92)
                written.append({"file": str(path), "w": wbig, "h": hbig})
            # This file is complete: it is no longer a placeholder to release on a later failure.
            pending.discard(str(path))

        result = {
            "ok": True,
            "mode": args.mode,
            "original": {"w": w, "h": h},
            "files": written,
            "nameSuffix": suffix,
            "overwrite": bool(args.overwrite),
        }
        if crop is not None:
            result["crop"] = {"x0": x0, "y0": y0, "crop_w": crop.width, "crop_h": crop.height}

        print(json.dumps(result, ensure_ascii=True))
        return 0
    except BaseException as e:
        # The single release place: only placeholders still in this run's pending set AND still carrying this run's
        # (st_dev, st_ino) ownership record are removed (a file another process put at that path in the meantime is
        # never deleted). The ownership record is dropped as soon as they are released.
        _release([(p, owner) for p, owner in reserved if str(p) in pending])
        pending.clear()
        if not isinstance(e, Exception):
            raise
        out = {"ok": False, "error": str(e)}
        # #15: keep the committed file paths, the suffix actually used and an explicit partial marker on failure so
        # the caller can report a partially written group instead of losing which files exist.
        if written:
            out["files"] = written
            out["partial"] = True
        else:
            out["partial"] = False
        out["nameSuffix"] = suffix
        out["overwrite"] = bool(args.overwrite)
        if "another cover_tools run is writing this output group" in str(e):
            out["code"] = "locked"
        print(json.dumps(out, ensure_ascii=True))
        return 1
    finally:
        _release_locks(locks)


if __name__ == "__main__":
    sys.exit(main())
