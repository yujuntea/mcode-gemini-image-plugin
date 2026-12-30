#!/usr/bin/env python3
"""Decode Gemini canvas dataURL/base64 (or image file) and optionally crop WeChat covers.

Usage:
  python3 cover_tools.py --b64 /tmp/cover.txt --out-dir /path/to/images --mode wechat
  python3 cover_tools.py --png /path/to/src.png --out-dir /path/to/images --mode raw
Prints one ASCII-only JSON object to stdout; exits 1 on failure (argument errors included).

Output safety:
  * Every planned output name is reserved exclusively (O_CREAT|O_EXCL) inside the target
    directory before anything is written, so two runs in the same directory never overwrite
    each other. When a name is already taken the whole group is renamed with a "-N" suffix
    and the actual paths are returned in "files".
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
import io
import json
import math
import os
import stat
import sys
import tempfile
from pathlib import Path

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


def _reserve(path: Path) -> bool:
    """Exclusively create an empty placeholder; False when the name is already taken.

    Created with mode 0o600 (never world-readable by default); the final file's mode is settled in safe_save.
    """
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    os.close(fd)
    return True


class _NameTaken(Exception):
    """Internal: a placeholder name already exists."""


class _JsonArgumentParser(argparse.ArgumentParser):
    """Argument errors use the same JSON + exit-code contract as runtime errors."""

    def error(self, message):
        raise ValueError('argument error: ' + message)


def _release(paths) -> None:
    for p in paths:
        try:
            os.unlink(p)
        except OSError:
            pass


def plan_targets(out_dir: Path, prefix: str, mode: str, h900: int, overwrite: bool):
    """Return ([(path, kind, reserved)], suffix) for a name group that is free (or explicitly overwritten).

    Every target must be a direct child of the resolved out_dir: a prefix with path or drive semantics must never
    escape the directory the caller chose. A group is reserved atomically: if any placeholder cannot be created, the
    ones already created in this attempt are released before the next attempt (or before raising).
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
        targets = []
        for name, kind in names(0):
            p = checked(out_dir / name)
            if os.path.lexists(p):
                st = os.lstat(p)
                if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                    raise ValueError(f"refusing to overwrite a non-regular file: {p}")
            targets.append((p, kind, False))
        return targets, ""

    for k in range(0, 10000):
        reserved = []
        try:
            for name, kind in names(k):
                p = checked(out_dir / name)
                if not _reserve(p):
                    raise _NameTaken()
                reserved.append((p, kind, True))
            return reserved, ("" if k == 0 else f"-{k}")
        except _NameTaken:
            _release([p for p, _k, _r in reserved])
        except BaseException:
            # An unexpected failure (OSError, a target escaping out_dir, ...) must not leave placeholders behind.
            _release([p for p, _k, _r in reserved])
            raise
    raise ValueError(f"could not reserve free output names in {out_dir}")


def safe_save(im: Image.Image, target: Path, fmt: str, keep_mode: bool = False, **kw) -> None:
    """Write through an exclusive temp file in the target directory, then atomically replace.

    Permissions: a NEW file (including one that replaces this run's own 0-byte placeholder) stays 0600 — private, and never
    wider than any umask; only an explicit --overwrite of an existing file keeps that file's mode, so an overwrite can never
    widen access.
    """
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix="." + target.name + ".", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as fh:
            im.save(fh, format=fmt, **kw)
            fh.flush()
            os.fsync(fh.fileno())
        if keep_mode:
            try:
                os.chmod(tmp, stat.S_IMODE(os.lstat(target).st_mode))
            except OSError:
                pass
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

    reserved_paths: list[Path] = []
    pending: set[str] = set()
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
        targets, suffix = plan_targets(out_dir, prefix, args.mode, h900, args.overwrite)
        reserved_paths = [p for p, _kind, reserved in targets if reserved]
        pending = {str(p) for p, _k, _r in targets if _r}
        written = []
        for path, kind, _reserved in targets:
            if kind == "png":
                safe_save(im, path, "PNG", keep_mode=not _reserved)
                written.append({"file": str(path), "w": w, "h": h})
            elif kind == "jpg900":
                safe_save(crop.resize((900, h900), Image.LANCZOS), path, "JPEG", keep_mode=not _reserved, quality=92)
                written.append({"file": str(path), "w": 900, "h": h900})
            else:
                wbig = 2400
                hbig = max(1, round(wbig / args.aspect))
                safe_save(crop.resize((wbig, hbig), Image.LANCZOS), path, "JPEG", keep_mode=not _reserved, quality=92)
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
        # The single release place: only placeholders still in this run's pending set are removed, and the ownership
        # record is dropped as soon as they are released. Never infer ownership from file size: another run may have
        # reserved the same name in the meantime.
        _release([p for p in reserved_paths if str(p) in pending])
        pending.clear()
        if not isinstance(e, Exception):
            raise
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
