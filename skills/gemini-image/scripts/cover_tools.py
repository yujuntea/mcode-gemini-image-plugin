#!/usr/bin/env python3
"""Decode Gemini canvas dataURL/base64 (or PNG file) and optionally crop WeChat covers.

Usage:
  python3 cover_tools.py --b64 /tmp/cover.txt --out-dir /path/to/images --mode wechat
  python3 cover_tools.py --png /path/to/src.png --out-dir /path/to/images --mode raw
Prints one JSON object to stdout; exits 1 on failure.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import sys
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


def main() -> int:
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--b64", help="text file holding data:image/...;base64,... or raw base64")
    src.add_argument("--png", help="existing image file path")
    ap.add_argument("--out-dir", required=True, help="target image directory")
    ap.add_argument("--mode", choices=["wechat", "raw"], default="wechat")
    ap.add_argument("--aspect", type=float, default=900.0 / 383.0, help="crop width/height ratio (default 900/383)")
    ap.add_argument("--prefix", default="cover", help="output file basename prefix")
    args = ap.parse_args()

    try:
        raw = load_bytes(args.b64, args.png)
        im = Image.open(io.BytesIO(raw))
        im.load()
        w, h = im.size
        out_dir = Path(args.out_dir).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        written = []

        orig_path = out_dir / f"{args.prefix}.png"
        im.save(orig_path, format="PNG")
        written.append({"file": str(orig_path), "w": w, "h": h})

        result = {"ok": True, "mode": args.mode, "original": {"w": w, "h": h}, "files": written}
        if args.mode == "wechat":
            rgb = im.convert("RGB")
            crop_h = min(h, max(64, round(w / args.aspect)))
            y0 = max(0, (h - crop_h) // 2)
            crop = rgb.crop((0, y0, w, y0 + crop_h))
            w900 = 900
            h900 = round(w900 / args.aspect)
            p900 = out_dir / f"{args.prefix}_900x{h900}.jpg"
            crop.resize((w900, h900), Image.LANCZOS).save(p900, quality=92)
            written.append({"file": str(p900), "w": w900, "h": h900})

            wbig = 2400
            hbig = round(wbig * crop.height / crop.width)
            pbig = out_dir / f"{args.prefix}.jpg"
            crop.resize((wbig, hbig), Image.LANCZOS).save(pbig, quality=92)
            written.append({"file": str(pbig), "w": wbig, "h": hbig})
            result["crop"] = {"y0": y0, "crop_w": crop.width, "crop_h": crop.height}

        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
