#!/usr/bin/env python3
"""Offline maintenance regression test for gemini-image (not run during image generation).

Checks:
1. All JS blocks in sibling SKILL.md pass `node --check`.
2. Stage 3 JS template (extracted verbatim from SKILL.md) passes shell arguments containing
   literal $HOME, backticks, $() and single quotes unchanged via Bash single-quote escaping,
   with no command substitution side effects and temp b64 cleanup.
3. cover_tools.py center-crops wide/tall/square sources to the target aspect and produces
   consistent JPEG sizes (default and --aspect 1).

Usage: python3 skills/gemini-image/scripts/regression_test.py
Exit code 0 and prints PASS summary on success; non-zero on failure.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from PIL import Image

NODE_HARNESS = r"""
const cp = require('child_process');
const fs = require('fs');
const inputs = JSON.parse(process.env.REG_INPUTS);
const stage3Code = process.env.REG_STAGE3;
const fakePng = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
const tools = {
  write: async ({ path: p, content }) => { fs.writeFileSync(p, content); return { isError: false }; },
  bash: async ({ command }) => {
    try {
      const stdout = cp.execFileSync('/bin/bash', ['-c', command], { encoding: 'utf8' });
      return { isError: false, output: stdout, data: { exitCode: 0 } };
    } catch (e) {
      return { isError: true, output: String(e.stdout || '') + String(e.stderr || e.message), data: { exitCode: e.status || 1 } };
    }
  },
  'mcp__mcode-browser__evaluate': async (args) => {
    if (args.expression.startsWith('JSON.stringify')) {
      return { isError: false, output: JSON.stringify({ len: fakePng.length, genId: 'reg_gen_1' }) };
    }
    const m = args.expression.match(/slice\((\d+),\s*(\d+)\)/);
    if (!m) return { isError: true, output: 'unexpected expr' };
    return { isError: false, output: fakePng.slice(Number(m[1]), Number(m[2])) };
  },
};
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const runner = new AsyncFunction('inputs', 'tools', stage3Code);
runner(inputs, tools).then((r) => console.log(JSON.stringify(r))).catch((e) => { console.error(e); process.exit(1); });
"""


def run_stage3_shell_check(skill_dir: Path, cover_tools: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node not found on PATH; required to test SKILL.md JS templates")
    skill_text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```js\n(.*?)\n```", skill_text, re.S)
    if len(blocks) != 4:
        raise AssertionError(f"expected 4 js blocks in SKILL.md, got {len(blocks)}")
    for i, code in enumerate(blocks, 1):
        f = tmp / f"block_{i}.cjs"
        f.write_text("(async () => {\n" + code + "\n})();\n", encoding="utf-8")
        subprocess.run([node, "--check", str(f)], check=True, capture_output=True, text=True)

    weird_script_dir = tmp / "script dir with space and $HOME and quote'"
    weird_script_dir.mkdir()
    shutil.copy2(cover_tools, weird_script_dir / "cover tools.py")
    script_path = str(weird_script_dir / "cover tools.py")

    markers = [tmp / "PWN_BACKTICK_MARKER", tmp / "PWN_DOLLAR_MARKER"]
    for m in markers:
        if m.exists():
            raise AssertionError(f"unexpected pre-existing marker {m}")
    out_dir = str(tmp / (f"out `touch {markers[0]}` $(touch {markers[1]}) $HOME literal"))
    # prefix 禁止路径分隔符（cover_tools 安全校验），故此处用不含 / 的注入字符串验证原样传参
    prefix = "post'er `echo BT` $(echo DLR) $HOME"
    inputs = {
        "tabId": 123,
        "outDir": out_dir,
        "mode": "wechat",
        "prefix": prefix,
        "scriptPath": script_path,
        "genId": "reg_gen_1",
    }
    harness_file = tmp / "stage3_harness.cjs"
    harness_file.write_text(NODE_HARNESS, encoding="utf-8")
    env = dict(os.environ, REG_INPUTS=json.dumps(inputs), REG_STAGE3=blocks[2])
    proc = subprocess.run([node, str(harness_file)], env=env, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise AssertionError(f"stage3 harness failed: {proc.stderr or proc.stdout}")
    parsed = json.loads(proc.stdout.strip().splitlines()[-1])
    if not parsed.get("ok"):
        raise AssertionError(f"stage3 returned ok=false: {parsed}")
    for m in markers:
        if m.exists():
            raise AssertionError(f"command substitution executed, marker created: {m}")
    written = [Path(f["file"]) for f in parsed["result"]["files"]]
    for p in written:
        if not p.is_file() or str(p.parent) != out_dir:
            raise AssertionError(f"missing or wrong literal output file: {p}")
    names = sorted(p.name for p in Path(out_dir).iterdir())
    expected = sorted([f"{prefix}.png", f"{prefix}.jpg", f"{prefix}_900x383.jpg"])
    if names != expected:
        raise AssertionError(f"output names mismatch: {names} != {expected}")
    return {"nodeCheckBlocks": 4, "noCommandSubstitution": True, "literalFilesWritten": len(written)}


def run_crop_check(cover_tools: Path, tmp: Path) -> dict:
    cases = 0
    for w, h in [(3000, 1000), (1344, 756), (1000, 1000)]:
        src = tmp / f"src_{w}_{h}.png"
        Image.new("RGBA", (w, h), (200, 100, 50, 200)).save(src)
        for asp in [None, 1.0]:
            od = tmp / f"crop_{w}_{h}_{asp}"
            cmd = [sys.executable, str(cover_tools), "--png", str(src), "--out-dir", str(od), "--mode", "wechat"]
            if asp is not None:
                cmd += ["--aspect", str(asp)]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if proc.returncode != 0:
                raise AssertionError(f"cover_tools failed: {proc.stderr or proc.stdout}")
            result = json.loads(proc.stdout)
            target = asp if asp is not None else (900.0 / 383.0)
            h900, hbig = round(900 / target), round(2400 / target)
            im900 = Image.open(od / f"cover_900x{h900}.jpg")
            imbig = Image.open(od / "cover.jpg")
            if im900.size != (900, h900) or imbig.size != (2400, hbig):
                raise AssertionError(f"wrong jpg sizes: {im900.size}, {imbig.size}")
            c = result["crop"]
            if not (0 <= c["x0"] and 0 <= c["y0"] and c["x0"] + c["crop_w"] <= w and c["y0"] + c["crop_h"] <= h):
                raise AssertionError(f"crop box out of bounds: {c} for {w}x{h}")
            if abs((c["crop_w"] / c["crop_h"]) - target) / target > 0.01:
                raise AssertionError(f"crop aspect mismatch: {c} vs {target}")
            cases += 1
    return {"cropCases": cases}


def main() -> int:
    scripts_dir = Path(__file__).resolve().parent
    skill_dir = scripts_dir.parent
    cover_tools = scripts_dir / "cover_tools.py"
    with tempfile.TemporaryDirectory(prefix="gemini_reg_test_") as td:
        tmp = Path(td).resolve()
        summary = {
            "shellEscape": run_stage3_shell_check(skill_dir, cover_tools, tmp),
            "crop": run_crop_check(cover_tools, tmp),
        }
    print("PASS " + json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())