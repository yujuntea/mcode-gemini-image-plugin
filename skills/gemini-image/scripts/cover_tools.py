#!/usr/bin/env python3
"""Decode Gemini canvas dataURL/base64 (or image file) and optionally crop WeChat covers.

Usage:
  python3 cover_tools.py --b64 /tmp/cover.txt --out-dir /path/to/images --mode wechat
  python3 cover_tools.py --png /path/to/src.png --out-dir /path/to/images --mode raw
Prints one ASCII-only JSON object to stdout; exits 1 on failure.

Output safety:
  * Every planned output name is reserved exclusively (O_CREAT|O_EXCL) inside the target
    directory before anything is written, so two runs in the same directory never overwrite
    each other. When a name is already taken the whole group is renamed with a "-N" suffix
    and the actual paths are returned in "files".
  * Bytes are written to an exclusive temp file inside the target directory, handed to Pillow
    as a file object, then moved into place with os.replace, which never follows a symlink at
    the destination.
  * Existing symlinks and non-regular files are never followed, replaced or overwritten.
    Replacing an existing regular file requires the explicit --overwrite flag.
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
    """Exclusively create an empty placeholder; False when the name is already taken."""
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    os.close(fd)
    return True


def _release(paths) -> None:
    for p in paths:
        try:
            os.unlink(p)
        except OSError:
            pass


def plan_targets(out_dir: Path, prefix: str, mode: str, h900: int, overwrite: bool):
    """Return ([(path, kind, reserved)], suffix) for a name group that is free (or explicitly overwritten)."""

    def names(k: int):
        suffix = "" if k == 0 else f"-{k}"
        out = [(f"{prefix}{suffix}.png", "png")]
        if mode == "wechat":
            out.append((f"{prefix}{suffix}_900x{h900}.jpg", "jpg900"))
            out.append((f"{prefix}{suffix}.jpg", "jpgbig"))
        return out

    if overwrite:
        targets = []
        for name, kind in names(0):
            p = out_dir / name
            if os.path.lexists(p):
                st = os.lstat(p)
                if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                    raise ValueError(f"refusing to overwrite a non-regular file: {p}")
            targets.append((p, kind, False))
        return targets, ""

    for k in range(0, 10000):
        reserved = []
        ok = True
        for name, kind in names(k):
            p = out_dir / name
            if not _reserve(p):
                ok = False
                break
            reserved.append((p, kind, True))
        if ok:
            return reserved, ("" if k == 0 else f"-{k}")
        _release([p for p, _k, _r in reserved])
    raise ValueError(f"could not reserve free output names in {out_dir}")


def safe_save(im: Image.Image, target: Path, fmt: str, **kw) -> None:
    """Write through an exclusive temp file in the target directory, then atomically replace."""
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix="." + target.name + ".", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as fh:
            im.save(fh, format=fmt, **kw)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def main() -> int:
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--b64", help="text file holding data:image/...;base64,... or raw base64")
    src.add_argument("--png", help="existing image file path")
    ap.add_argument("--out-dir", required=True, help="target image directory")
    ap.add_argument("--mode", choices=["wechat", "raw"], default="wechat")
    ap.add_argument("--aspect", type=float, default=900.0 / 383.0, help="crop width/height ratio (default 900/383)")
    ap.add_argument("--prefix", default="cover", help="output file basename prefix")
    ap.add_argument("--overwrite", action="store_true", help="explicitly replace existing regular output files")
    args = ap.parse_args()

    reserved_paths: list[Path] = []
    try:
        if not math.isfinite(args.aspect) or not (0.2 <= args.aspect <= 10):
            raise ValueError("--aspect must be a finite number between 0.2 and 10")
        prefix = args.prefix
        if not prefix or prefix in (".", "..") or "/" in prefix or "\\" in prefix or "\x00" in prefix:
            raise ValueError(f"--prefix must be a plain file name without path separators: {prefix!r}")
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
        written = []
        try:
            for path, kind, _reserved in targets:
                if kind == "png":
                    safe_save(im, path, "PNG")
                    written.append({"file": str(path), "w": w, "h": h})
                elif kind == "jpg900":
                    safe_save(crop.resize((900, h900), Image.LANCZOS), path, "JPEG", quality=92)
                    written.append({"file": str(path), "w": 900, "h": h900})
                else:
                    wbig = 2400
                    hbig = max(1, round(wbig / args.aspect))
                    safe_save(crop.resize((wbig, hbig), Image.LANCZOS), path, "JPEG", quality=92)
                    written.append({"file": str(path), "w": wbig, "h": hbig})
        except BaseException:
            _release([p for p in reserved_paths if not any(str(p) == entry["file"] for entry in written)])
            raise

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
    except Exception as e:
        _release(reserved_paths)
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=True))
        return 1


if __name__ == "__main__":
    sys.exit(main())
