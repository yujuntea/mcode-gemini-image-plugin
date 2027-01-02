#!/usr/bin/env python3
"""Offline maintenance regression test for gemini-image (not run during image generation).

Requires `node` on PATH and `python3` with Pillow. Browser `evaluate` expressions for origin
guards, prompt editor read-back/insertText verification, Stage 2 inner loop, Stage 3 meta/slice
reader and Local-Edit preparation/upload/DOM-restore are executed FOR REAL against an
instrumented fake DOM inside Node harnesses (only tool boundaries such as
goto/evaluate/locate/type/snapshot/attach_files are mocked, timers sleep simulated instantly).
Node harness timeouts are 120s.

Checks:
1. The SKILL.md loader blocks are short (no stage body transcribed) and, executed with tools.read against the
   real installed scripts, load scripts/common.js + scripts/stage1..3.js and run them; every stage source passes
   `node --check` inside its async function wrapper (the local-edit flow is merged into the Stage 1 script).
2. Stage 3 JS template is cross-platform: it never builds a shell command line from data. It runs the
   trusted installed scripts/stage3_runner.py in place (never copied into or deleted from the workspace),
   keeps only a short-lived 0600 state file in the workspace root and writes a data-only JSON config
   into the runner's private temp directory, and calls `python3`/`python` with a bare relative runner
   path and no shell syntax at all; every path and option travels through JSON and reaches
   cover_tools.py as an argv array. Literal $HOME, backticks, $() and single quotes in
   `prefix`/`outDir` therefore land unchanged, leading-hyphen `prefix` values (`-poster-2026`,
   `-post'er`) work, no command-substitution side effects, the runner's own data/state/config/temp
   files are all cleaned up by its ownership-checked --cleanup/--run, and non-Gemini origin
   (hostOk=false) or genId mismatch refuses with zero disk writes and zero bash invocations.
3. Stage 1 JS template on explicit caller-authorized tabs (901/902 plus foreign 999):
   - two interleaved explicit runs (901/902) each goto their own tab, each sends its own prompt
     (recorded at sendBtn.click time) with isolated per-tab genIds; no group tool is ever called;
   - a run without tabId (or with a non-positive-integer tabId) stops at stage='tab_required'
     after the sendConfirmed gate and before resolveBrowserBinding/tools.bash, with zero browser
     calls and zero file writes; invalid browser stays at validate;
   - explicit tab reuse works; a foreign tab id 999 is accepted as caller-authorized and
     navigated once; non-Gemini origin on an explicit tab aborts at stage='origin' before
     locate/type/send;
4. Stage 2 JS template: non-Gemini origin and missing `__geminiBaseSrcs` return fatal ok=false
   on first evaluate; normal new blob image is drawn and returned with genId.
5. Reference-image edit mode (merged into the Stage 1 block): refuses non-Gemini origin before DOM touch/upload; picks tagged
   file input over decoy ref; aborts without attach on pre-attach origin/token failure;
   restores aria-label/aria-hidden/css/token via real restoreUpload execution; enforces prompt
   read-back after attach: insertText false / type stale leaves OLD_EDIT_PROMPT → stage='type'
   with zero send clicks, while fallback insertText recovery sends only the new prompt.
6. tab_close static call contract and no-group-tool doc contract: lexer-based balanced-paren
   extractor skips single/double quotes, backtick templates, escapes, and line/block comments
   (strings masked to blank in the code view used for checks, so parens inside strings cannot
   truncate a call). Every tab_close(...) must have tabId and browser and no groupId; SKILL.md
   must document no group tool invocation. Self-tests cover string-paren calls, escaped quotes,
   backtick/comment parens, bracket-form calls and unbalanced input raising AssertionError.
7. cover_tools.py crop aspect/size consistency (default and --aspect 1) and `--prefix=-poster`.
8. Bilingual metadata and English-UI decoys: plugin.json display fields and the SKILL frontmatter
   description must keep real English copy (brand words stripped) before the Chinese segment;
   English send matchers must never click a `Send feedback` decoy button or a `Send feedback` /
   `发送反馈` snapshot line, must still match a bare `Send` label and a double-space
   `Send  message` snapshot line; workbenchUrl must reject whitespace; the privacy skip clause
   must cover both the `read` and the temporary-upload paths.

Usage: python3 tests/regression_test.py   (from a clone of the upstream repository; this suite is NOT shipped in the plugin package)
Exit code 0 and prints PASS summary on success; non-zero on failure.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata

from PIL import Image

# P1-1 (#20): cover_tools.py is imported in-process by this suite; never write __pycache__ into the shipped plugin package.
sys.dont_write_bytecode = True


def _write_fake_interp(path: Path, py_exe: str, no_pillow: bool = False) -> None:
    """Write a shell launcher that behaves like a python interpreter: --version passes through to py_exe (so the
    interpreter probe sees a working interpreter); every other call optionally masks PIL to emulate a Python without
    Pillow. The original interpreter path is exec'd directly, so virtualenv detection is preserved."""
    q = chr(34)
    lines = ["#!/bin/sh", 'for a in "$@"; do if [ "$a" = "--version" ]; then exec ' + q + py_exe + q + ' "$@"; fi; done']
    if no_pillow:
        inner = (
            "import sys, runpy; sys.modules['PIL'] = None; a = [x for x in sys.argv[1:] if x != '-I']; "
            "code = a[1] if len(a) >= 2 and a[0] == '-c' else None; "
            "(sys.argv.__setitem__(slice(None), ['-c'] + a[2:])) if code is not None else None; "
            "exec(compile(code, '<string>', 'exec'), {'__name__': '__main__'}) if code is not None "
            "else (sys.argv.__setitem__(slice(None), a), runpy.run_path(a[0], run_name='__main__'))"
        )
        lines.append("exec " + q + py_exe + q + " -c " + q + inner + q + " " + q + "$@" + q)
    else:
        lines.append("exec " + q + py_exe + q + " " + q + "$@" + q)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o755)


# v1.2.20 W4: the temporary PENDING_DOC_STAGES exemption (W1/W2a) was removed — every stage value is documented.
# Loader block character gate: raised from 5200 to 12000 (measured ~11.4k in v1.2.20) because W4 (#1/#27/#28/#29)
# embeds a pure-JS SHA-256 implementation (~2.9k), the six published script hashes (~0.5k), strict skillLocation path
# parsing (~1.1k), the optional install-root matcher, the six-script paginated reader with the hash binding (~2.6k) and
# the structured validate/load_failed returns inside the single shared loader block. Both gates (static + loader check)
# use this constant; the stage body still lives in scripts/. Reason recorded here per taskbook.
LOADER_MAX_CHARS = 12000

COMMON_JS = r"""
const fs = require('fs');
const sleepNode = (ms) => new Promise((r) => setTimeout(r, ms));
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
class FakeKeyboardEvent { constructor(k, o) { this.key = k; Object.assign(this, o || {}); } }
let __vnow = 0;
const __fakeSetTimeout = (fn, ms) => { __vnow += (ms || 0); return setTimeout(fn, 0); };
const __fakeDate = { now: () => __vnow };
// setInterval is faked as a self-rescheduling setTimeout(0) chain whose every tick advances the fake clock by the
// interval, so a page poll with a 15 s deadline that never finds its target resolves after ~40 macrotasks.
const __fakeSetInterval = (fn, ms) => { const h = { cleared: false }; const tick = () => { if (h.cleared) return; __vnow += (ms || 0); fn(); setTimeout(tick, 0); }; setTimeout(tick, 0); return h; };
const __fakeClearInterval = (h) => { if (h) h.cleared = true; };
async function runPageExpr(ex, windowObj, documentObj, locationObj) {
  if (process.env.REG_FAST_TIMERS === '1') {
    const fn = new Function('window', 'document', 'location', 'KeyboardEvent', 'setTimeout', 'Date', 'setInterval', 'clearInterval', 'return (' + ex + ');');
    return await fn(windowObj, documentObj, locationObj, FakeKeyboardEvent, __fakeSetTimeout, __fakeDate, __fakeSetInterval, __fakeClearInterval);
  }
  const fn = new Function('window', 'document', 'location', 'KeyboardEvent', 'return (' + ex + ');');
  return await fn(windowObj, documentObj, locationObj, FakeKeyboardEvent);
}
function makePromptEditor(initialText, ariaLabel) {
  const label = ariaLabel === undefined ? '为 Gemini 输入提示' : ariaLabel;
  return {
    tagName: 'DIV', isContentEditable: true, innerText: initialText, textContent: initialText, value: initialText,
    focus() {},
    getAttribute(k) { if (k === 'aria-label') return label || null; if (k === 'role') return label ? 'textbox' : null; return null; },
    getBoundingClientRect() { return { width: 500, height: 60 }; },
  };
}
function setEditorText(e, txt) { e.innerText = txt; e.textContent = txt; e.value = txt; }
// v1.2.20 W3: harness guard so a page expression that never settles (for example an unbounded decode in old code) is
// observed as a structured timeout instead of hanging the harness process; never used by production code.
function withTimeout(promise, ms) {
  let t = null;
  const guard = new Promise((resolve) => { t = setTimeout(() => resolve({ __harnessTimeout: true }), ms); });
  return Promise.race([promise, guard]).finally(() => { try { clearTimeout(t); } catch (e) {} });
}
"""

NODE_HARNESS = COMMON_JS + r"""
const inputs = JSON.parse(process.env.REG_INPUTS);
if (inputs && inputs.skillDir === undefined) { const __sm = /^(.*)[\\/]scripts[\\/]stage3_runner\.py$/.exec(String(inputs.runnerPath || '')); if (__sm) inputs.skillDir = __sm[1]; }
const stage3Code = process.env.REG_STAGE3;
const fakePng = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
const writtenPaths = [];
const bashCommands = [];
const initInfo = [];
const taskQueryCalls = [];
let sliceCalls = 0;
const pageGenId = process.env.REG_PAGE_GEN_ID || 'reg_gen_1';
const hostOk = process.env.REG_HOST_OK !== '0';
const failChunk = (process.env.REG_FAIL_CHUNK || '') === '' ? -1 : Number(process.env.REG_FAIL_CHUNK);
const genIdChangeAfter = (process.env.REG_GENID_CHANGE_AFTER || '') === '' ? -1 : Number(process.env.REG_GENID_CHANGE_AFTER);
const originJumpAfter = (process.env.REG_ORIGIN_JUMP_AFTER || '') === '' ? -1 : Number(process.env.REG_ORIGIN_JUMP_AFTER);
const writeFailKind = process.env.REG_WRITE_FAIL || '';
const fakeWindow = { __geminiCoverPng: fakePng, __geminiCoverGenId: pageGenId };
if (process.env.REG_FAKE_PNG_LEN) fakeWindow.__geminiCoverPng = 'data:image/png;base64,' + 'A'.repeat(Number(process.env.REG_FAKE_PNG_LEN));
const fakeLocation = {
  href: hostOk ? 'https://gemini.google.com/image?token=SECRET#frag' : 'https://example.com/other?token=SECRET#frag',
  protocol: 'https:', hostname: hostOk ? 'gemini.google.com' : 'example.com',
  origin: hostOk ? 'https://gemini.google.com' : 'https://example.com',
};
const tools = {
  write: async ({ path: p, content }) => {
    if (writeFailKind === 'b64_throw' && p.endsWith('cover_b64.txt')) throw new Error('simulated write promise rejection');
    if (writeFailKind === 'cfg_throw' && (p.endsWith('.json') && !p.endsWith('.state.json'))) throw new Error('simulated config write promise rejection');
    if (writeFailKind === 'b64' && p.endsWith('cover_b64.txt')) return { isError: true, output: 'simulated temp b64 write failure' };
    if (writeFailKind === 'cfg' && p.endsWith('.json') && !p.endsWith('.state.json')) return { isError: true, output: 'simulated config write failure' };
    if (fs.existsSync(p)) return { isError: true, output: 'Refusing to overwrite ' + p + ': this session has not read the file. Nothing was written.' };
    fs.writeFileSync(p, content);
    writtenPaths.push(p);
    return { isError: false };
  },
  bash: async ({ command }) => {
    if (String(command).indexOf('mcp-runtime-names.json') !== -1) {
      const segs = JSON.parse(process.env.REG_OFFICIAL_SEGMENTS || '["mcode-browser"]');
      return { isError: false, output: JSON.stringify({ ok: true, reason: 'ok', activeDataDir: '/tmp/reg-active-data-dir', registryPath: '/tmp/reg-active-data-dir/mcp-runtime-names.json', segments: segs, skillDirOk: true, skillDirReal: process.env.REG_SKILL_DIR_REAL || (inputs && inputs.skillDir) || '/tmp/reg-skill-dir', skillDirIsDir: true }) + String.fromCharCode(10), data: { exitCode: 0 } };
    }
    bashCommands.push(command);
    const cmdMode = (c) => { const m = String(c).match(/ --(init|run|cleanup)(?:\s+"[^"]*"){1,2}(?: --init-dir=[0-9a-f]+)?$/); return m ? m[1] : null; };
    const cleanupsSoFar = bashCommands.filter((c) => cmdMode(c) === 'cleanup').length;
    if (String(command) === 'python -I --version' && process.env.REG_PROBE_PY_DECLINED === '1') {
      return { isError: true, output: 'The user declined this command.' };
    }
    if (cmdMode(command) === 'init' && process.env.REG_INIT_TWO_PHASE === 'no_exit_after_exit3') {
      if (command.startsWith('python3 ')) return { isError: false, output: 'Pillow is required by this runner: No module named PIL', data: { exitCode: 3 } };
      const dd = process.env.REG_INIT_TWO_PHASE_DIR || '/tmp/gemini_cover_phase_probe';
      return { isError: false, output: JSON.stringify({ ok: true, tmpB64: dd + '/cover_b64.txt', tmpDir: dd }), data: {} };
    }
    if (cmdMode(command) === 'init' && process.env.REG_INIT_TWO_PHASE === 'exit3_after_no_exit') {
      const dd = process.env.REG_INIT_TWO_PHASE_DIR || '/tmp/gemini_cover_phase_probe';
      if (command.startsWith('python3 ')) return { isError: false, output: 'No module named PIL' + String.fromCharCode(10) + JSON.stringify({ ok: false, tmpB64: dd + '/cover_b64.txt', tmpDir: dd }), data: {} };
      return { isError: false, output: 'Pillow is required by this runner: No module named PIL' + String.fromCharCode(10) + JSON.stringify({ ok: false, tmpB64: dd + '/cover_b64.txt', tmpDir: dd }), data: { exitCode: 3 } };
    }
    if (cmdMode(command) === 'init' && command.startsWith('python3 ') && process.env.REG_INIT_PILLOW_RESIDUAL === '1') {
      return { isError: false, output: 'Pillow is required by this runner: No module named PIL' + String.fromCharCode(10) + 'residual: private directory left behind after a failed --init: /tmp/gemini_cover_first_probe' + String.fromCharCode(10), data: { exitCode: 3 } };
    }
    if (cmdMode(command) === 'init' && process.env.REG_INIT_FAIL_PILLOW_CLEAN === '1') {
      return { isError: false, output: 'Pillow is required by this runner: No module named PIL' + String.fromCharCode(10), data: { exitCode: 3 } };
    }
    if (cmdMode(command) === 'init' && process.env.REG_BG_INIT === '1') {
      const bgTail = process.env.REG_BG_INIT_RESIDUAL === '1' ? String.fromCharCode(10) + 'residual: simulated residual from background --init' : '';
      return { isError: false, output: 'started in background (not found marker)' + bgTail, data: { status: 'background', taskId: process.env.REG_BG_TASK_ID || 'task-init-1' } };
    }
    if (cmdMode(command) === 'init' && command.startsWith('python ') && process.env.REG_BG_FALLBACK_INIT === '1') {
      const bgTail2 = process.env.REG_BG_FALLBACK_INIT_RESIDUAL === '1' ? String.fromCharCode(10) + 'residual: simulated residual from background fallback --init' : '';
      return { isError: false, output: 'started in background (fallback python)' + bgTail2, data: { status: 'background', taskId: process.env.REG_BG_TASK_ID || 'task-init-fallback' } };
    }
    if (cmdMode(command) === 'run' && process.env.REG_BG_RUN === '1') {
      return { isError: false, output: 'started in background', data: { status: 'background', taskId: process.env.REG_BG_TASK_ID || 'task-run-1' } };
    }
    if (process.env.REG_BASH_DECLINED === '1' && String(command).startsWith('python')) {
      return { isError: true, output: 'The user declined this command.' };
    }
    if (process.env.REG_INIT_DENIED === '1' && cmdMode(command) === 'init') {
      return { isError: true, output: 'The user declined the bash command.' };
    }
    if (cmdMode(command) === 'init' && process.env.REG_INIT_FAKE_JSON) {
      return { isError: false, output: process.env.REG_INIT_FAKE_JSON + String.fromCharCode(10), data: process.env.REG_INIT_NO_EXIT === '1' ? {} : { exitCode: Number(process.env.REG_INIT_FAKE_EXIT || '0') } };
    }
    if (cmdMode(command) === 'init' && process.env.REG_INIT_RESIDUAL === '1') {
      return { isError: false, output: 'could not prepare the private temp directory: simulated failure' + String.fromCharCode(10) + 'residual: private directory left behind after a failed --init: /tmp/gemini_cover_probe' + String.fromCharCode(10), data: { exitCode: 4 } };
    }
    if (cmdMode(command) === 'run' && process.env.REG_RUN_NO_JSON === '1') {
      return { isError: false, output: 'no json receipt here' + String.fromCharCode(10), data: { exitCode: 0 } };
    }
    if (cmdMode(command) === 'run' && process.env.REG_RUN_SUCCESS_GLUED_RESIDUAL === '1') {
      const cp0 = require('child_process');
      const sp0 = cp0.spawnSync('/bin/bash', ['-c', command], { encoding: 'utf8' });
      if (sp0.status !== 0) return { isError: false, output: String(sp0.stdout || '') + String(sp0.stderr || sp0.message || ''), data: { exitCode: sp0.status || 1 } };
      const oneLine = String(sp0.stdout || '').split(String.fromCharCode(10)).filter((l) => l.trim().startsWith('{')).join('');
      return { isError: false, output: oneLine + 'residual: simulated glued residual from a successful --run', data: { exitCode: 0 } };
    }
    if (cmdMode(command) === 'run' && process.env.REG_RUN_FAIL_RESIDUAL_MULTI === '1') {
      return { isError: false, output: 'residual: first leftover' + String.fromCharCode(10) + 'residual: second leftover' + String.fromCharCode(10) + '{"ok": false, "error": "simulated decode failure"}', data: { exitCode: 1 } };
    }
    if (cmdMode(command) === 'run' && process.env.REG_RUN_FAIL === '1') {
      // the real runner's finally block removes the runner/config/state (and the private dir) before exiting non-zero
      if (process.env.REG_RUN_FAIL_REMOVES_RUNNER === '1') {
        // match the real runner's finally: remove b64 + config (writtenPaths), the workspace state file AND the private tmpDir
        for (const p of writtenPaths.slice()) { try { if (fs.existsSync(p)) fs.unlinkSync(p); } catch (e) {} }
        for (const f of fs.readdirSync(process.cwd())) { if (f.indexOf('.__gemini_cover_run_') === 0 && f.endsWith('.state.json')) { try { fs.unlinkSync(process.cwd() + '/' + f); } catch (e) {} } }
        for (const info of initInfo) { if (info.tmpDir && fs.existsSync(info.tmpDir)) { try { fs.rmSync(info.tmpDir, { recursive: true, force: true }); } catch (e) {} } }
      }
      const residual = process.env.REG_RUN_FAIL_GLUED_RESIDUAL === '1' ? 'abcresidual: simulated glued leftover from a failed --run' + String.fromCharCode(10) : (process.env.REG_RUN_FAIL_RESIDUAL === '1' ? 'residual: simulated leftover from a failed --run' + String.fromCharCode(10) : '');
      return { isError: false, output: residual + '{"ok": false, "error": "simulated decode failure"}', data: { exitCode: 1 } };
    }
    // the real tools.bash reports "command not found" as isError:false + exitCode 127 (never isError:true)
    if (command.startsWith('python ') && process.env.REG_BASH_127 === '1') {
      return { isError: false, output: '/bin/bash: line 1: python: command not found', data: { exitCode: 127 } };
    }
    if (cmdMode(command) === 'cleanup' && cleanupsSoFar === 1 && process.env.REG_CLEANUP_FIRST_DECLINED === '1') {
      return { isError: true, output: 'The user declined the cleanup bash command.' };
    }
    if (cmdMode(command) === 'cleanup' && process.env.REG_CLEANUP_DECLINED === '1') {
      return { isError: true, output: 'The user declined the cleanup bash command.' };
    }
    if (cmdMode(command) === 'cleanup' && process.env.REG_CLEANUP_NO_DATA === '1') {
      return { isError: false, output: 'raw cleanup detail SECRET_CLEANUP', data: undefined };
    }
    if (cmdMode(command) === 'cleanup' && cleanupsSoFar === 1 && process.env.REG_CLEANUP_RESIDUAL_MULTI === '1') {
      return { isError: false, output: 'residual: first cleanup problem' + String.fromCharCode(10) + 'residual: second cleanup problem' + String.fromCharCode(10), data: { exitCode: 6 } };
    }
    if (cmdMode(command) === 'cleanup' && cleanupsSoFar === 1 && process.env.REG_CLEANUP_RESIDUAL === '1') {
      return { isError: false, output: 'residual: simulated leftover private dir', data: { exitCode: 6 } };
    }
    if (cmdMode(command) === 'cleanup' && cleanupsSoFar === 1 && process.env.REG_CLEANUP_FAIL_FIRST === '1') {
      return { isError: false, output: 'simulated cleanup failure', data: { exitCode: 2 } };
    }
    if (cmdMode(command) === 'run' && process.env.REG_CORRUPT_CFG_STATE === '1') {
      for (const f of fs.readdirSync(process.cwd())) {
        if (f.indexOf('.__gemini_cover_run_') === 0 && f.endsWith('.json')) fs.writeFileSync(process.cwd() + '/' + f, '{bad');
      }
      // the config now lives in the private temp dir next to cover_b64.txt
      for (const info of initInfo) {
        if (info.tmpB64) { try { fs.writeFileSync(String(info.tmpB64).replace(/cover_b64\.txt$/, 'run_config.json'), '{bad'); } catch (e) {} }
      }
    }
    if (cmdMode(command) === 'init' && command.startsWith('python3 ') && process.env.REG_INIT_FAIL_FIRST === '1') {
      // simulate python3 starting the runner but import PIL failing (exit 3), with a residual from the failed --init
      return { isError: false, output: 'Pillow is required by this runner: simulated first failure' + String.fromCharCode(10) + 'residual: private directory left behind after a failed --init: /tmp/gemini_cover_first_probe' + String.fromCharCode(10), data: { exitCode: 3 } };
    }
    try {
      if (cmdMode(command) === 'init' && process.env.REG_INIT_UNSAFE_STATE) {
        const mm = String(command).match(/ --init "([^"]+)"/);
        if (mm) {
          const sp = process.cwd() + '/' + mm[1];
          let has = false;
          try { fs.lstatSync(sp); has = true; } catch (e) {}
          if (!has) {
            if (process.env.REG_INIT_UNSAFE_STATE === 'symlink') {
              const victim = process.cwd() + '/.old_victim.json';
              if (!fs.existsSync(victim)) fs.writeFileSync(victim, '{"tmpDir":"OLD_VICTIM","token":"oldtok"}');
              fs.symlinkSync(victim, sp);
            } else if (process.env.REG_INIT_UNSAFE_STATE === 'dir') {
              fs.mkdirSync(sp);
            }
          }
        }
      }
      const cp = require('child_process');
      const sp = cp.spawnSync('/bin/bash', ['-c', command], { encoding: 'utf8' });
      if (sp.status !== 0) {
        const err = new Error(sp.stderr || ('exit ' + sp.status));
        err.stdout = sp.stdout; err.stderr = sp.stderr; err.status = sp.status;
        throw err;
      }
      const stdout = String(sp.stdout || '') + String(sp.stderr || '');
      if (cmdMode(command) === 'init') {
        if (process.env.REG_DELETE_STATE_AFTER_INIT === '1') {
          for (const f of fs.readdirSync(process.cwd())) {
            if (f.indexOf('.__gemini_cover_run_') === 0 && f.endsWith('.state.json')) fs.unlinkSync(process.cwd() + '/' + f);
          }
        }
        const line = String(stdout).split('\n').filter((l) => l.trim().startsWith('{')).pop();
        if (line) {
          const o = JSON.parse(line);
          let mode = null;
          try { mode = fs.statSync(o.tmpDir).mode & 0o777; } catch (e) {}
          initInfo.push({ tmpDir: o.tmpDir, tmpB64: o.tmpB64, mode });
        }
      }
      if (cmdMode(command) === 'run' && process.env.REG_RUN_RESIDUAL === '1') return { isError: false, output: stdout + 'residual: simulated leftover from --run' + String.fromCharCode(10), data: { exitCode: 0 } };
      return { isError: false, output: stdout, data: { exitCode: 0 } };
    } catch (e) {
      // the real tools.bash reports a non-zero exit with isError:false and data.exitCode, never isError:true
      return { isError: false, output: String(e.stdout || '') + String(e.stderr || e.message), data: { exitCode: e.status || 1 } };
    }
  },
  'mcp__mcode-browser__evaluate': async (args) => {
    const ex = args.expression || '';
    const isMeta = ex.startsWith('JSON.stringify({ hostOk:');
    const isSlice = ex.includes('__geminiCoverPng') && ex.includes('.slice(') && !ex.startsWith('JSON.stringify({ hostOk:');
    if (!isMeta && !isSlice) return { isError: true, output: 'STAGE3_UNEXPECTED_EXPR: ' + ex.slice(0, 120) };
    if (isMeta && process.env.REG_FAIL_META === '1') return { isError: true, output: 'meta failed https://gemini.google.com/app/private?token=SECRET_QUERY#SECRET_FRAGMENT Title: PRIVATE_TITLE' };
    if (isMeta && process.env.REG_META_THROW === '1') throw new Error('SECRET_META_THROW raw bridge error');
    if (isMeta && process.env.REG_META_DECLINED === '1') return { isError: true, output: 'The user declined browser action. (raw detail)' };
    if (isMeta && process.env.REG_META_NEEDS_HUMAN === '1') return { isError: true, output: 'NEEDS_HUMAN: browser extension is not installed' };
    if (isMeta && process.env.REG_META_THROW_DECLINED === '1') throw new Error('Do not retry the same call: browser tool refused');
    if (isMeta && process.env.REG_META_SUCCESS_DIALOG === '1') return { isError: false, output: '⚠️ JS_DIALOG (confirm) is open on the page: "SECRET_DIALOG_META".' + String.fromCharCode(10) + 'The page is frozen until it is answered. Call handle_dialog(tabId, accept=true|false).' + String.fromCharCode(10) + '{"hostOk":true,"origin":"https://gemini.google.com","len":10,"genId":"reg_gen_1"}' };
    if (isSlice && process.env.REG_CHUNK_SUCCESS_DIALOG === '1' && sliceCalls === 0) { sliceCalls += 1; return { isError: false, output: '⚠️ JS_DIALOG (confirm) is open on the page: "SECRET_DIALOG_CHUNK".' + String.fromCharCode(10) + 'The page is frozen until it is answered. Call handle_dialog(tabId, accept=true|false).' + String.fromCharCode(10) + JSON.stringify({ s: 'data:image/png;base64,AAAA', g: pageGenId }) }; }
    if (isSlice && process.env.REG_CHUNK_DECLINED === '1' && sliceCalls === 0) { sliceCalls += 1; return { isError: true, output: 'Do not retry the same call (raw slice detail)' }; }
    if (isSlice && process.env.REG_CHUNK_THROW_DECLINED === '1' && sliceCalls === 0) { sliceCalls += 1; throw new Error('The user declined browser action.'); }
    if (isSlice && process.env.REG_CHUNK_THROW === '1' && sliceCalls === 0) { sliceCalls += 1; throw new Error('SECRET_CHUNK_THROW raw bridge error'); }
    if (isSlice && process.env.REG_FAIL_CHUNK_SECRET === '1' && sliceCalls === 0) { sliceCalls += 1; return { isError: true, output: 'slice failed https://gemini.google.com/app/private?token=SECRET_QUERY#SECRET_FRAGMENT Title: PRIVATE_TITLE' }; }
    if (isSlice) {
      if (failChunk >= 0 && sliceCalls === failChunk) { sliceCalls += 1; return { isError: true, output: 'simulated slice evaluate failure' }; }
      if (genIdChangeAfter >= 0 && sliceCalls === genIdChangeAfter) fakeWindow.__geminiCoverGenId = 'other_run_gen';
      if (originJumpAfter >= 0 && sliceCalls === originJumpAfter) { fakeLocation.hostname = 'evil.example.com'; fakeLocation.origin = 'https://evil.example.com'; }
      sliceCalls += 1;
    }
    const r = await runPageExpr(ex, fakeWindow, {}, fakeLocation);
    return { isError: false, output: r };
  },
};
if (process.env.REG_ONLY_TAB_CLOSE === '1') {
  delete tools['mcp__mcode-browser__evaluate'];
  tools['mcp__mcode-browser__tab_close'] = async () => ({ isError: false, output: 'ok' });
}
const taskQueryMode = process.env.REG_TASK_QUERY_MODE || '';
if (taskQueryMode && taskQueryMode !== 'unavailable') {
  tools.task_query = async (args) => {
    taskQueryCalls.push(args && args.task_id);
    if (taskQueryMode === 'throw') throw new Error('simulated task_query throw');
    if (taskQueryMode === 'error') return { isError: true, output: 'task query refused SECRET_TASK' };
    if (taskQueryMode === 'nostatus') return { isError: false, output: 'no status in this receipt', data: {} };
    if (taskQueryMode === 'outputonly') return { isError: false, output: JSON.stringify({ task_id: args && args.task_id, status: 'succeeded' }) };
    return { isError: false, output: JSON.stringify({ task_id: args && args.task_id, status: taskQueryMode }), data: { taskId: args && args.task_id, status: taskQueryMode } };
  };
}
const runner = new AsyncFunction('inputs', 'tools', stage3Code);
runner(inputs, tools).then((r) => {
  const leftoverTemp = writtenPaths.filter((p) => fs.existsSync(p));
  const tmpDirLeft = initInfo.length && fs.existsSync(initInfo[0].tmpDir) ? initInfo[0].tmpDir : null;
  console.log(JSON.stringify({ result: r, leftoverTemp, tmpDirLeft, writtenPaths, bashCommands, initInfo, sliceCalls, taskQueryCalls }));
}).catch((e) => { console.error(e); process.exit(1); });
"""

STAGE1_HARNESS = COMMON_JS + r"""
const code = process.env.REG_STAGE1;
function makeTools(opts = {}) {
  const state = {
    nextId: 1000, calls: [], genIdsByTab: {}, sentTextsByTab: {}, sendClicksTotal: 0,
    decoySendClicks: 0, decoySentTextsByTab: {}, baselineWrites: 0, snapshotCalls: 0,
    clickCalls: 0, locateCalls: 0, typeCalls: 0, evaluatedKinds: [], ratioClicks: 0, ratioDecoyClicks: 0, groupDoneCalls: [], attachCalls: [], extraSendClicks: 0,
  };
  const locByTab = {
    901: { protocol: 'https:', hostname: 'gemini.google.com', origin: 'https://gemini.google.com', href: 'https://gemini.google.com/app/abc?token=SECRET#frag', pathname: '/app/abc' },
    902: { protocol: 'https:', hostname: 'gemini.google.com', origin: 'https://gemini.google.com', href: 'https://gemini.google.com/image', pathname: '/image' },
    903: { protocol: 'https:', hostname: 'accounts.google.com', origin: 'https://accounts.google.com', href: 'https://accounts.google.com/signin?continue=SECRET#frag', pathname: '/signin' },
    905: { protocol: 'about:', hostname: '', origin: 'null', href: 'about:blank', pathname: 'blank' },
  };
  const en = opts.uiLang === 'en';
  const L = en
    ? { editor: 'Enter a prompt for Gemini', aspect: 'Aspect ratio', send: 'Send message', decoy: 'Search', domDecoy: 'Send feedback', snapDecoy: 'Send feedback' }
    : { editor: '为 Gemini 输入提示', aspect: '宽高比', send: '发送', decoy: '搜索', domDecoy: '发送反馈', snapDecoy: '发送反馈' };
  const sendLabel = opts.sendLabel || L.send;
  const mkEd = (draft) => {
    const e = makePromptEditor(draft, L.editor);
    if (opts.inputEditor) { e.tagName = 'INPUT'; e.innerText = undefined; e.textContent = ''; e.value = draft; }
    return e;
  };
  const editorsByTab = { 901: mkEd(opts.initialDraft || ''), 902: mkEd(opts.initialDraft || '') };
  const decoysByTab = {};
  const winsByTab = {};
  const imgsByTab = {};
  // One stable pre-existing model-reply container per tab: the reply-container baseline must contain it after PREPARE and after
  // the type-branch saveBaseline, otherwise Stage 2 would accept an image lazy-loaded into that old reply.
  const replyNodesByTab = {};
  const rec = (op, tabId, extra) => { state.calls.push({ op, tabId: tabId != null ? tabId : null, ...(extra || {}) }); };
  const mkReplyNode = (parent) => {
    const attrs = {};
    return {
      attrs,
      matches: (sel) => /message-content|model-response|response-container|generated/.test(String(sel || '')),
      parentElement: parent || null,
      getAttribute: (k) => (Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
      setAttribute: (k, v) => { attrs[k] = String(v); },
      removeAttribute: (k) => { delete attrs[k]; },
    };
  };

  function getDomForTab(tabId, locObj) {
    if (!editorsByTab[tabId]) editorsByTab[tabId] = mkEd(opts.initialDraft || '');
    if (!decoysByTab[tabId]) decoysByTab[tabId] = makePromptEditor('DECOY_TEXT', L.decoy);
    if (!imgsByTab[tabId]) imgsByTab[tabId] = [];
    const editor = editorsByTab[tabId];
    if (opts.textContentFallbackWorks) {
      let _tc = editor.textContent;
      Object.defineProperty(editor, 'textContent', {
        configurable: true,
        get() { return _tc; },
        set(v) { _tc = v; editor.innerText = v; editor.value = v; },
      });
    }
    const imgs = imgsByTab[tabId];
    // The prompt editor lives inside an explicit prompt input area (never containing replies); draft checks only count
    // attachments inside that area.
    const fakeUploadInput = { accept: 'image/png', parentElement: null };
    const pdfUploadInput = { accept: 'application/pdf', files: opts.draftFileInputHasPdf ? [{ name: 'USER_UNSENT.pdf', size: 12345 }] : [], parentElement: null };
    const editorArea = {
      nodeType: 1,
      parentElement: null,
      matches: (sel) => /form|composer|input-area|text-input-field|inputbox|input-container/.test(sel),
      contains: (x) => x === editor || x === fakeUploadInput || x === pdfUploadInput || !!(x && x.__inArea === true),
      querySelector: () => null,
    };
    fakeUploadInput.parentElement = editorArea;
    pdfUploadInput.parentElement = editorArea;
    // Late unapproved attachment visible ONLY inside the prompt-write expression (opts.attachBeforeWrite): the draft
    // check before the write must not see it (state.__inWriteExpr is only set while the write expression runs).
    const lateWritePdfInput = { accept: 'application/pdf', files: [{ name: 'LATE_UNCONFIRMED.pdf', size: 4321 }], isConnected: true, __inArea: true, parentElement: editorArea };
    const attachButtonEl = { tagName: 'BUTTON', isConnected: true, __inArea: true, parentElement: editorArea, matches: (sel) => /button/.test(String(sel || '')), getAttribute: (k) => (k === 'class' ? 'attachment-button' : (k === 'role' ? 'button' : null)) };
    const mkAttachEl = (label) => ({ tagName: 'DIV', isConnected: true, __inArea: true, parentElement: editorArea, matches: (sel) => /button|role/.test(String(sel || '')), getAttribute: (k) => (k === 'aria-label' ? label : (k === 'role' ? 'button' : null)), innerText: label, textContent: label });
    const clickableDocCard = mkAttachEl('report.pdf');
    const opControlOnly = mkAttachEl('remove');
    const mkCustomAttachEl = (o) => ({ tagName: o.tag || 'DIV', isConnected: true, __inArea: true, parentElement: editorArea, matches: (sel) => /button|role/.test(String(sel || '')), getAttribute: (k) => (k === 'aria-label' ? (o.aria === undefined ? null : o.aria) : (k === 'role' ? 'button' : (k === 'title' ? (o.title === undefined ? null : o.title) : null))), innerText: o.text || '', textContent: o.text || '', contains: o.contains || (() => false) });
    const verbAriaCard = mkCustomAttachEl({ aria: '预览 report.pdf', text: 'report.pdf' });
    const subtreeVerbCard = mkCustomAttachEl({ aria: null, text: '移除 report.pdf' });
    const nestedRemoveBtn = mkCustomAttachEl({ aria: '移除', text: '移除' });
    const nestedRemoveCard = mkCustomAttachEl({ aria: 'preview report.pdf', text: '移除 report.pdf', contains: (x) => x === nestedRemoveBtn });
    const glyphOpOnly = mkCustomAttachEl({ aria: '移除', text: '×' });
    const enGlyphOpOnly = mkCustomAttachEl({ aria: 'Remove', text: 'X' });
    const sizeOpOnly = mkCustomAttachEl({ aria: '移除 1.5MB 的文件', text: '' });
    const versionOpOnly = mkCustomAttachEl({ aria: 'Remove (v2.1)', text: '' });
    const egOpOnly = mkCustomAttachEl({ aria: '移除 e.g. this file', text: '' });
    const r1SingleExtCard = mkCustomAttachEl({ aria: 'view main.c', text: 'main.c' });
    const r1DigitExtCard = mkCustomAttachEl({ aria: 'preview archive.7z', text: 'archive.7z' });
    const r1UpperSingleExtCard = mkCustomAttachEl({ aria: 'view MAIN.C', text: 'MAIN.C' });
    const r1UpperDigitExtCard = mkCustomAttachEl({ aria: 'open clip.3GP', text: 'clip.3GP' });
    const glyphOnlyOp = mkCustomAttachEl({ aria: null, text: '×' });
    const glyphLeadOp = mkCustomAttachEl({ aria: null, text: '×' + String.fromCharCode(10) + '移除' });
    if (opts.draftNestedArea) {
      // The editor's nearest explicit-area ancestor is a small wrapper that does NOT hold the upload control or the
      // attachment preview; the real prompt input area is one level higher (like Gemini's composer wrapping an inputbox).
      const innerArea = {
        nodeType: 1,
        parentElement: editorArea,
        matches: (sel) => /inputbox|input-container/.test(sel),
        contains: (x) => x === editor,
        querySelector: () => null,
      };
      editor.parentElement = innerArea;
    } else {
      editor.parentElement = editorArea;
    }
    if (opts.draftAreaDataAttachment) imgs.push({ isConnected: true, src: 'data:image/png;base64,AAAA', alt: '', naturalWidth: 1200, __inArea: true, parentElement: null });
    if (opts.draftAreaSmallImage) imgs.push({ isConnected: true, src: 'blob:small-draft-image', alt: '', naturalWidth: 40, __inArea: true, parentElement: null });
    if (opts.draftReplyBlob) {
      const rn = replyNodesByTab[tabId] || (replyNodesByTab[tabId] = mkReplyNode());
      imgs.push({ isConnected: true, src: 'blob:reply-in-history', alt: '', naturalWidth: 1200, parentElement: rn });
    }
    const menu = { open: false };
    let menuDelayCount = 0;
    let menuQueryCount = 0;
    let decoyAsyncVisible = false;
    let pollCalls = 0;
    const stopBtn = { offsetParent: {}, innerText: '', getAttribute: (k) => (k === 'aria-label' ? (en ? 'Stop response' : '停止回答') : null) };
    const aspectAria = opts.aspectAria !== undefined ? opts.aspectAria : L.aspect;
    const aspectInner = opts.aspectInnerText !== undefined ? opts.aspectInnerText : L.aspect;
    const aspectBtn = {
      disabled: false,
      getAttribute: (k) => (k === 'aria-label' ? aspectAria : (k === 'aria-controls' ? 'aspect-menu' : (k === 'id' ? 'aspect-button' : null))),
      innerText: aspectInner,
      getBoundingClientRect: () => ({ width: 100, height: 40 }),
      click: () => {
        if (opts.ratioNoOpen) return;
        if (opts.ratioMenuDelayed || opts.ratioAsyncUnrelated) { menu.open = 'pending'; menuDelayCount = 0; } else { menu.open = true; }
      },
    };
    const item16 = {
      checked: false, disabled: !!opts.ratioItemDisabled,
      getAttribute: (k) => (k === 'aria-label' ? '16:9' : (k === 'aria-checked' ? String(item16.checked) : (k === 'aria-disabled' ? (opts.ratioItemDisabled ? 'true' : 'false') : null))),
      innerText: '16:9',
      getBoundingClientRect: () => ({ width: 80, height: 30 }),
      click: () => { state.ratioClicks += 1; menu.open = false; if (!opts.ratioClickNoop) item16.checked = true; },
    };
    const menuEl = {
      nodeType: 1,
      getAttribute: (k) => (k === 'id' ? 'aspect-menu' : null),
      getBoundingClientRect: () => ({ width: 200, height: 120 }),
      querySelectorAll: (sel) => (menu.open === true ? [item16] : []),
    };
    const decoyItem = {
      checked: false, disabled: false,
      getAttribute: (k) => (k === 'aria-label' ? '16:9' : (k === 'aria-checked' ? 'false' : null)),
      innerText: '16:9', textContent: '16:9',
      getBoundingClientRect: () => ({ width: 80, height: 30 }),
      click: () => { state.ratioDecoyClicks += 1; },
    };
    const decoyMenuEl = {
      nodeType: 1,
      getAttribute: (k) => (k === 'id' ? 'decoy-menu' : null),
      getBoundingClientRect: () => ({ width: 200, height: 120 }),
      querySelectorAll: (sel) => [decoyItem],
    };
    const domDecoyLabel = opts.domDecoyLabel || L.domDecoy;
    const mkBtnAttrs = (obj, init) => { const a = init || {}; obj.getAttribute = (k) => (Object.prototype.hasOwnProperty.call(a, k) ? a[k] : null); obj.setAttribute = (k, v) => { a[k] = String(v); }; obj.removeAttribute = (k) => { delete a[k]; }; return obj; };
    const decoySendBtn = domDecoyLabel ? {
      disabled: false,
      __inArea: !!opts.decoySendInArea,
      getBoundingClientRect: () => ({ width: 100, height: 40 }),
      click: () => {
        state.decoySendClicks += 1;
        (state.decoySentTextsByTab[tabId] = state.decoySentTextsByTab[tabId] || []).push(editor.innerText);
      },
    } : null;
    if (decoySendBtn) mkBtnAttrs(decoySendBtn, { 'aria-label': domDecoyLabel });
    const sendBtn = mkBtnAttrs({
      disabled: !!opts.revertDuringSendPoll || !!opts.sendPollDrift || !!opts.originDriftDuringSendPoll,
      __inArea: true,
      innerText: sendLabel,
      getBoundingClientRect: () => (opts.sendBtnMissing && !state.sendExprDone ? { width: 0, height: 0 } : { width: 100, height: 40 }),
      click: () => {
        state.sendClicksTotal += 1;
        (state.sentTextsByTab[tabId] = state.sentTextsByTab[tabId] || []).push(editor.innerText);
        if (opts.directClickSetsText) setEditorText(editor, opts.directClickSetsText);
        else if (!opts.directClickDoesNothing) setEditorText(editor, '');
        if (opts.directClickRemovesEditor) editor.__removed = true;
        if (opts.directClickAddsNewReplyImg) imgs.push({ isConnected: true, src: 'blob:new-reply-' + tabId, alt: '', naturalWidth: 1344, parentElement: mkReplyNode() });
        if (opts.directClickAddsNestedReply) {
          const outer = mkReplyNode();
          const inner = mkReplyNode(outer);
          inner.parentElement = outer;
          const nimg = { isConnected: true, src: 'blob:nested-reply-' + tabId, alt: '', naturalWidth: 1344, parentElement: inner, getBoundingClientRect: () => ({ width: 300, height: 200 }) };
          state.__nestedNodes = [outer, inner];
          state.__nestedList = opts.directClickAddsNestedReplyDelayed ? [outer] : [outer, inner];
          state.__nestedInner = inner;
          state.__nestedImg = nimg;
          if (!opts.directClickAddsNestedReplyDelayed) imgs.push(nimg);
        }
        if (opts.directClickAddsOldReplyImg) { const rn = replyNodesByTab[tabId] || (replyNodesByTab[tabId] = mkReplyNode()); imgs.push({ isConnected: true, src: 'blob:old-reply-' + tabId, alt: '', naturalWidth: 1344, parentElement: rn }); }
        if (opts.directClickAddsUnrelatedImg) imgs.push({ isConnected: true, src: 'blob:unrelated-' + tabId, alt: '', naturalWidth: 1344, parentElement: null });
      },
    }, ((state.sendAttrsByTab = state.sendAttrsByTab || {})[tabId] || (state.sendAttrsByTab[tabId] = { 'aria-label': sendLabel })));
    const extraSendBtn = opts.extraSendInArea ? mkBtnAttrs({
      disabled: false,
      __inArea: true,
      getBoundingClientRect: () => ({ width: 100, height: 40 }),
      click: () => { state.extraSendClicks += 1; state.decoySendClicks += 1; },
    }, { 'aria-label': sendLabel }) : null;
    if (extraSendBtn) extraSendBtn.innerText = sendLabel;
    const buttons = [];
    if (decoySendBtn) buttons.push(decoySendBtn);
    buttons.push(aspectBtn);
    buttons.push(sendBtn);
    if (extraSendBtn) buttons.push(extraSendBtn);
    return {
      editor, imgs,
      fakeDoc: {
        querySelectorAll: (sel) => {
          if (sel.indexOf('message-content') === 0) {
            if (opts.directClickAddsNestedReply && state.__nestedList) {
              if (opts.directClickAddsNestedReplyDelayed && state.__nestedList.length === 1) {
                state.__nestedChecks = (state.__nestedChecks || 0) + 1;
                if (state.__nestedChecks >= 2) { state.__nestedList.push(state.__nestedInner); imgs.push(state.__nestedImg); }
              }
              return state.__nestedList;
            }
            const rn = replyNodesByTab[tabId] || (replyNodesByTab[tabId] = mkReplyNode());
            return [rn];
          }
          if (sel === 'img') return imgs;
          if (sel === 'input[type=file]') return opts.draftAreaMissing ? [] : ((opts.attachBeforeWrite && state.__inWriteExpr) ? [fakeUploadInput, lateWritePdfInput] : (opts.draftFileInputHasPdf ? [fakeUploadInput, pdfUploadInput] : [fakeUploadInput]));
          if (String(sel).indexOf('data-test-id*="attachment"') !== -1) return [...(opts.draftAreaAttachButton ? [attachButtonEl] : []), ...(opts.draftAreaClickableCard ? [clickableDocCard] : []), ...(opts.draftAreaOpOnly ? [opControlOnly] : []), ...(opts.draftAreaVerbAriaCard ? [verbAriaCard] : []), ...(opts.draftAreaSubtreeVerbCard ? [subtreeVerbCard] : []), ...(opts.draftAreaNestedCard ? [nestedRemoveCard, nestedRemoveBtn] : []), ...(opts.draftAreaNonWhitelistOpOnly ? [glyphOpOnly, enGlyphOpOnly, sizeOpOnly, versionOpOnly, egOpOnly] : []), ...(opts.draftAreaSingleExtCard ? [r1SingleExtCard] : []), ...(opts.draftAreaDigitExtCard ? [r1DigitExtCard] : []), ...(opts.draftAreaGlyphOpOnly ? [glyphOnlyOp, glyphLeadOp] : []), ...(opts.draftAreaUpperSingleExtCard ? [r1UpperSingleExtCard] : []), ...(opts.draftAreaUpperDigitExtCard ? [r1UpperDigitExtCard] : [])];
          if (sel === 'button') return (opts.stopButtonPresent || (opts.stopButtonAtSend && state.__inSendExpr) || (opts.stopButtonAtPrepare && state.__inPrepareExpr)) ? [stopBtn] : [];
          if (sel === 'button, [role=button]') {
            if (opts.revertDuringSendPoll) { pollCalls += 1; if (pollCalls >= 2) { sendBtn.disabled = false; setEditorText(editor, 'CHANGED_DURING_POLL'); } }
            if (opts.sendPollDrift) { pollCalls += 1; if (pollCalls >= 3) { sendBtn.disabled = false; setEditorText(editor, 'DRIFTED_DURING_POLL'); } }
            if (opts.originDriftDuringSendPoll) { pollCalls += 1; if (pollCalls >= 3 && locObj) { sendBtn.disabled = false; locObj.hostname = 'evil.example.com'; locObj.origin = 'https://evil.example.com'; } }
            return buttons;
          }
          if (sel === '[role="menuitemradio"], [role="menuitem"], li, button') return menu.open === true ? [item16] : [];
          if (sel === '[role="menu"], [role="listbox"]') {
            if (menu.open === 'pending') {
              menuDelayCount += 1;
              if (menuDelayCount >= (opts.ratioMenuDelayQueries || 3)) menu.open = true;
            }
            if (opts.ratioAsyncUnrelated) {
              menuQueryCount += 1;
              if (menuQueryCount >= 2) decoyAsyncVisible = true;
            }
            const decoyShown = opts.ratioDecoyMenu || decoyAsyncVisible;
            return (decoyShown ? [decoyMenuEl] : []).concat(menu.open === true ? [menuEl] : []);
          }
          if (sel === '[contenteditable="true"],[role="textbox"]') {
            if (opts.editorMissing) return [decoysByTab[tabId]];
            if (editor.__removed) return [];
            return opts.decoyVisibleFirst ? [decoysByTab[tabId], editor] : [editor];
          }
          return [];
        },
        execCommand: (cmd, _sel, val) => {
          if (cmd === 'insertText') {
            if (opts.insertFails) return false;
            // Measured on gemini.google.com: insertText turns each newline into its own block, so innerText joins the
            // lines with a doubled newline while textContent drops the newlines entirely.
            editor.innerText = String(val).replace(/\n/g, '\n\n');
            editor.textContent = String(val).replace(/\n/g, '');
            editor.value = editor.innerText;
            return true;
          }
          return cmd === 'selectAll' ? true : false;
        },
        body: { dispatchEvent: () => {} },
      },
    };
  }

  const mb = {
    goto: async (a) => { rec('goto', a.tabId, { browser: a.browser, url: a.url }); await sleepNode(3); if (a && locByTab[a.tabId] && locByTab[a.tabId].href === 'about:blank') locByTab[a.tabId] = { protocol: 'https:', hostname: 'gemini.google.com', origin: 'https://gemini.google.com', href: a.url || 'https://gemini.google.com/image', pathname: '/image' }; return { isError: false, output: 'navigated' }; },
    locate: async (a) => { state.locateCalls += 1; rec('locate', a.tabId, { query: a.query, browser: a.browser }); await sleepNode(2); return { isError: false, output: '[e1] textbox "' + L.editor + '"' }; },
    type: async (a) => { state.typeCalls += 1; rec('type', a.tabId, { text: a.text, browser: a.browser }); await sleepNode(2); return { isError: false, output: 'typed' }; },
    attach_files: async (a) => {
      state.attachCalls.push(a);
      rec('attach_files', a.tabId, { browser: a.browser });
      return { isError: false, output: 'attached' };
    },
    snapshot: async (a) => {
      state.snapshotCalls += 1;
      rec('snapshot', a.tabId, { filter: a.filter, browser: a.browser });
      await sleepNode(2);
      if (!opts.hasSnapshotSendBtn) return { isError: false, output: '' };
      return { isError: false, output: (opts.snapDecoyLine || ('[e10] button "' + L.snapDecoy + '"')) + '\n[e77] button "' + ((state.sendTagByTab && state.sendTagByTab[a.tabId]) || opts.snapshotSendLabel || sendLabel) + '"' };
    },
    click: async (a) => {
      state.clickCalls += 1;
      rec('click', a.tabId, { ref: a.ref, browser: a.browser });
      await sleepNode(2);
      if (opts.clickFails) return { isError: true, output: 'simulated click transport error after the click was dispatched' };
      // A real click on the send button consumes the prompt (the editor empties); the post-click verification relies on that.
      // A click on any other ref leaves the page unchanged, so the verification must reject it as "not landed".
      if (a.ref === 'e77' && !opts.clickDoesNothing) {
        state.sendClicksTotal += 1;
        const ed = editorsByTab[a.tabId];
        if (ed) { (state.sentTextsByTab[a.tabId] = state.sentTextsByTab[a.tabId] || []).push(ed.innerText); setEditorText(ed, opts.fallbackClickSetsText || ''); }
        if (opts.directClickRemovesEditor && ed) ed.__removed = true;
      }
      return { isError: false, output: 'clicked' };
    },
    evaluate: async (a) => {
      const ex = a.expression || '';
      const isSleep = ex.startsWith('new Promise(r => setTimeout');
      const isDraftCheck = ex.includes('draftLen') && !ex.includes("execCommand('insertText'");
      const isWrite = ex.includes("execCommand('insertText'");
      const isPrepare = ex.includes('__geminiBaseSrcs = new Set') && ex.includes('ratioOk');
      const isSend = ex.includes('sendBtn.click()');
      const isVerify = ex.includes('newReplyImage');
      const isRecheck = ex.includes('newSincePre');
      const isPost = ex.includes('JSON.stringify({ ok: location.protocol');
      const isBaselineSave = ex.includes('window.__geminiBaseSrcs instanceof Set') && !isVerify;
      const kind = isSleep ? 'sleep' : (isWrite ? 'write' : (isPrepare ? 'prepare' : (isSend ? 'send' : (isVerify ? 'verify' : (isRecheck ? 'recheck' : (isPost ? 'post' : (isBaselineSave ? 'baseline' : 'other')))))));
      state.evaluatedKinds.push(kind);
      rec('evaluate', a.tabId, { kind, browser: a.browser });
      if (isSleep && opts.sleepRefused) return { isError: true, output: opts.sleepRefused, ...(opts.sleepRefusedError ? { error: { message: opts.sleepRefusedError } } : {}) };
      if (isSleep && opts.sleepRefusedThrows) throw new Error(opts.sleepRefusedThrows);
      if (isSleep && opts.successDialogKind === 'sleep') return { isError: false, output: '⚠️ JS_DIALOG (confirm) is open on the page: "SECRET_DIALOG_PROMPT".' + String.fromCharCode(10) + 'The page is frozen until it is answered. Call handle_dialog(tabId, accept=true|false).' };
      if (isSleep) return { isError: false, output: 'true' };
      if (isDraftCheck && opts.draftCheckFails) return { isError: true, output: 'simulated draft check failure' };
      if (isWrite && opts.writeRefused) return { isError: true, output: opts.writeRefused };
      if (isWrite && opts.writeUnknownReceipt) return { isError: false, output: 'unexpected-non-json-receipt' };
      if (isBaselineSave) {
        if (opts.preSaveFails) return { isError: true, output: 'simulated baseline pre-save failure' };
        state.baselineWrites += 1;
      }
      if (isPrepare) state.baselineWrites += 1;
      const loc = locByTab[a.tabId] || { protocol: 'https:', hostname: 'gemini.google.com', origin: 'https://gemini.google.com', href: 'https://gemini.google.com/image', pathname: '/image' };
      const { fakeDoc, editor, imgs } = getDomForTab(a.tabId, loc);
      const win = winsByTab[a.tabId] || (winsByTab[a.tabId] = {});
      if (opts.priorTaskState && !state.__priorSeeded) { state.__priorSeeded = true; win.__geminiGenId = 'prior_gen'; win.__geminiCoverPng = 'data:image/png;base64,PRIOR'; win.__geminiCoverGenId = 'prior_gen'; win.__geminiBaseSrcs = new Set(['blob:prior']); win.__geminiBaseImgs = new Set(); win.__geminiBaseResponses = new Set(); win.__geminiPreClickStable = new Set(); }
      if (opts.fillDraftBeforeWrite && isWrite) setEditorText(editor, 'USER_DRAFT_BEFORE_WRITE');
      if (opts.writeToolFails && isWrite) return { isError: true, output: 'simulated write expression transport error' };
      if (opts.evalThrowsOnWrite && isWrite) throw new Error('simulated bridge crash on write expression');
      if (opts.evalThrowsOnSend && isSend) throw new Error('simulated bridge crash on send expression');
      if (opts.prepareFails && isPrepare) return { isError: true, output: 'simulated prepare evaluate failure' };
      if (opts.revertBeforePrepare && isPrepare) setEditorText(editor, 'STALE_AFTER_TYPE');
      if (opts.revertBeforeSend && isSend) setEditorText(editor, 'STALE_RIGHT_BEFORE_SEND');
      if (opts.genIdDriftBeforeSend && isSend) win.__geminiGenId = 'other_run_gen';
      if (isRecheck) {
        if (opts.driftAtPreClickRecheck) { state.rechecks = (state.rechecks || 0) + 1; if (state.rechecks >= 2) setEditorText(editor, 'DRIFTED_BEFORE_CLICK'); }
        if (opts.driftBeforeFallback) setEditorText(editor, 'DRIFTED_BEFORE_FALLBACK');
        if (opts.newImageBeforeFallback) imgs.push({ src: 'blob:new-before-fallback-' + a.tabId, alt: '', naturalWidth: 1344, getBoundingClientRect: () => ({ width: 300, height: 200 }) });
      }
      // Write-time / send-time late state: only the write (or send) expression itself sees the late attachment (or the
      // stop button); the draft check before the write must not, so the late guard (not the draft check) has to stop it.
      if (opts.attachBeforeWrite && isWrite) state.__inWriteExpr = true;
      if (opts.stopButtonAtSend && isSend) state.__inSendExpr = true;
      if (opts.stopButtonAtPrepare && isPrepare) state.__inPrepareExpr = true;
      let out;
      try {
        out = await runPageExpr(ex, win, fakeDoc, loc);
      } finally {
        if (opts.attachBeforeWrite && isWrite) delete state.__inWriteExpr;
        if (opts.stopButtonAtSend && isSend) delete state.__inSendExpr;
        if (opts.stopButtonAtPrepare && isPrepare) delete state.__inPrepareExpr;
      }
      if (isSend) state.sendExprDone = true;
      try {
        if (out && typeof out === 'object' && typeof out.tag === 'string' && out.tag.indexOf('gemini-send-target-') === 0) { state.sendTagByTab = state.sendTagByTab || {}; state.sendTagByTab[a.tabId] = out.tag; }
        if (ex.includes('data-gemini-send-tag') && ex.includes("b.removeAttribute('data-gemini-send-tag')")) { if (state.sendTagByTab) delete state.sendTagByTab[a.tabId]; }
      } catch (e) {}
      if (isSend && opts.sendReceiptLost) return { isError: true, output: 'simulated transport error after the in-page click already ran' };
      // an incomplete receipt from the send expression: the in-page click may or may not have happened
      if (isSend && opts.incompleteReceipt) return { isError: false, output: JSON.stringify(opts.incompleteReceipt) };
      if (win.__geminiGenId) state.genIdsByTab[String(a.tabId)] = win.__geminiGenId;
      if (win.__geminiBaseResponses instanceof Set) { state.baseResponsesOk = true; state.baseResponsesHasOldReply = !!replyNodesByTab[a.tabId] && win.__geminiBaseResponses.has(replyNodesByTab[a.tabId]); }
      if (opts.terminalOnKind && opts.terminalOnKind[kind]) return { isError: opts.terminalIsError !== false, output: opts.terminalOnKind[kind] };
      if (opts.successDialogKind === kind) return { isError: false, output: '⚠️ JS_DIALOG (confirm) is open on the page: "SECRET_DIALOG_PROMPT".' + String.fromCharCode(10) + 'The page is frozen until it is answered. Call handle_dialog(tabId, accept=true|false).' + String.fromCharCode(10) + (typeof out === 'string' ? out : JSON.stringify(out)) };
      let respText = typeof out === 'string' ? out : ((opts.prettyJsonOnKind && opts.prettyJsonOnKind.indexOf(kind) !== -1) ? JSON.stringify(out, null, 2) : JSON.stringify(out));
      if (opts.noticeLinesOnKind && opts.noticeLinesOnKind[kind]) { const nn = Number(opts.noticeLinesOnKind[kind]) || 1; for (let ni = 0; ni < nn; ni++) respText += '\nℹ️ JS alert auto-accepted: "auto-notice-' + (ni + 1) + '"'; }
      return { isError: false, output: respText };
    },
  };
  let tools = {};
  if (opts.toolBinding === 'empty') {
    tools = new Proxy({}, { get: (_, k) => mb[String(k).replace('mcp__mcode-browser__', '')], ownKeys: () => [] });
  } else if (opts.toolBinding === 'two') {
    for (const k of Object.keys(mb)) { tools['mcp__mcode-browser__' + k] = mb[k]; tools['mcp__mcode-browser_2__' + k] = mb[k]; }
  } else if (opts.toolBinding === 'lookalike') {
    for (const k of Object.keys(mb)) { tools['mcp__mcode-browser-extra__' + k] = mb[k]; tools['mcp__mcode-browser-evil__' + k] = mb[k]; }
  } else if (opts.toolBinding === 'unregisteredSuffix') {
    for (const k of Object.keys(mb)) { tools['mcp__mcode-browser_9__' + k] = mb[k]; }
  } else if (opts.toolBinding === 'suffixAlias') {
    for (const k of Object.keys(mb)) { tools['mcp__mcode-browser_2__' + k] = mb[k]; }
  } else {
    for (const k of Object.keys(mb)) { if (opts.toolBinding === 'missing' && k === 'goto') continue; tools['mcp__mcode-browser__' + k] = mb[k]; }
  }
  if (opts.toolBinding !== 'empty') {
    tools.bash = async (a) => {
      state.bashCalls = state.bashCalls || [];
      state.bashCalls.push(String(a && a.command || ''));
      const segs = JSON.parse(opts.officialSegmentsJson || '["mcode-browser","mcode-browser_2"]');
      return { isError: false, output: JSON.stringify({ ok: true, reason: 'ok', activeDataDir: '/tmp/reg-active-data-dir', registryPath: '/tmp/reg-active-data-dir/mcp-runtime-names.json', segments: segs, skillDirOk: true, skillDirReal: '/tmp/reg-skill-dir', skillDirIsDir: true }) + '\n', data: { exitCode: 0 } };
    };
  }
  return { tools, state, editorsByTab, decoysByTab, winsByTab };
}
const __rawRunner = new AsyncFunction('inputs', 'tools', code);
const runner = (inputs, tools) => __rawRunner(inputs && inputs.skillDir !== undefined ? inputs : Object.assign({ skillDir: '/tmp/reg-skill-dir' }, inputs), tools);
async function s(fnOpts, runInputs) {
  // Every full-flow scenario runs on an explicit caller-authorized tab (tabId 901) unless it supplies its own tabId;
  // the tab_required cases use sRaw below, which injects nothing.
  const inputs = (runInputs && runInputs.tabId === undefined && runInputs.sendConfirmed !== undefined) ? { tabId: 901, ...runInputs } : runInputs;
  const { tools, state, editorsByTab, decoysByTab, winsByTab } = makeTools(fnOpts);
  const r = await runner(inputs, tools);
  const tid = r && r.tabId;
  let nestedStamps = null;
  if (state && Array.isArray(state.__nestedNodes)) nestedStamps = state.__nestedNodes.map((n) => (n && n.getAttribute ? n.getAttribute('data-gemini-gen-token') : null));
  delete state.__nestedNodes; delete state.__nestedList; delete state.__nestedInner; delete state.__nestedImg;
  const winObj = winsByTab[tid] || null;
  return { r, state, nestedStamps, editorText: editorsByTab[tid] ? editorsByTab[tid].innerText : null, decoyText: decoysByTab[tid] ? decoysByTab[tid].innerText : null, winGenId: winObj ? (winObj.__geminiGenId || null) : null, winSessionKey: winObj ? (winObj.__geminiSessionKey || null) : null, winBaseSrcs: winObj && winObj.__geminiBaseSrcs instanceof Set ? [...winObj.__geminiBaseSrcs] : null, winBaseResponsesSize: winObj && winObj.__geminiBaseResponses instanceof Set ? winObj.__geminiBaseResponses.size : null, winCoverPng: winObj ? (winObj.__geminiCoverPng || null) : null };
}
async function sRaw(fnOpts, runInputs) {
  const { tools, state } = makeTools(fnOpts);
  const r = await runner(runInputs, tools);
  return { r, state };
}
const CONF = { sendConfirmed: true };
(async () => {
  const out = {};
  {
    const { tools, state } = makeTools();
    const [ra, rb] = await Promise.all([
      runner({ prompt: 'PROMPT_A', aspectRatio: '16:9', tabId: 901, ...CONF }, tools),
      runner({ prompt: 'PROMPT_B', aspectRatio: '16:9', tabId: 902, ...CONF }, tools),
    ]);
    out.interleaved = { ra, rb, state };
  }
  {
    const { tools, state } = makeTools();
    const [ra, rb] = await Promise.all([
      runner({ prompt: 'PROMPT_MIX_A', aspectRatio: '16:9', tabId: 901, ...CONF }, tools),
      runner({ prompt: 'PROMPT_MIX_B', aspectRatio: '16:9', tabId: 902, ...CONF }, tools),
    ]);
    out.mixed = { ra, rb, state };
  }
  out.explicitReuse = await s({}, { prompt: 'PROMPT_C', tabId: 901, ...CONF }).then((x) => ({ rc: x.r, state: x.state }));
  out.foreignTab = await s({}, { prompt: 'PROMPT_FOREIGN', tabId: 999, ...CONF }).then((x) => ({ rf: x.r, state: x.state }));
  out.originFail = await s({ originFailForNewTabs: true }, { prompt: 'PROMPT_ORIGIN', tabId: 903, ...CONF }).then((x) => ({ ro: x.r, state: x.state }));
  out.invalidTabZero = await s({}, { prompt: 'P', tabId: 0, ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.invalidTabText = await s({}, { prompt: 'P', tabId: 'abc', ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.invalidTabFloat = await s({}, { prompt: 'P', tabId: 12.5, ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.invalidBrowser = await s({}, { prompt: 'P', browser: 'firefox', ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.noConfirm = await s({}, { prompt: 'PROMPT_NOCONFIRM', }).then((x) => ({ rn: x.r, state: x.state, editorText: x.editorText }));
  out.tabRequiredNoTab = await sRaw({}, { prompt: 'PROMPT_NOTAB', aspectRatio: '16:9', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.edgeBinding = await s({}, { prompt: 'PROMPT_EDGE', browser: 'edge', ...CONF }).then((x) => ({ re: x.r, state: x.state }));
  out.writeFails = await s({ insertFails: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.writeFailsPreSaveFails = await s({ insertFails: true, preSaveFails: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.writeToolError = await s({ writeToolFails: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.editorMissing = await s({ editorMissing: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.prepareFails = await s({ prepareFails: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.revertBeforePrepare = await s({ revertBeforePrepare: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.revertBeforeSend = await s({ revertBeforeSend: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.sendReceiptLost = await s({ sendReceiptLost: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.sendReceiptEmpty = await s({ incompleteReceipt: {} }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.sendReceiptNoSent = await s({ incompleteReceipt: { ok: true, promptReady: true, origin: 'https://gemini.google.com' } }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.sendReceiptSentNotBool = await s({ incompleteReceipt: { ok: true, sent: 'yes', promptReady: true, origin: 'https://gemini.google.com' } }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.fallbackClickDoesNothing = await s({ sendBtnMissing: true, hasSnapshotSendBtn: true, clickDoesNothing: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.sendBtnMissingFallbackWorks = await s({ sendBtnMissing: true, hasSnapshotSendBtn: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.sendBtnMissingSnapshotLineZh = await s({ sendBtnMissing: true, hasSnapshotSendBtn: true, snapshotSendLabel: '发送消息' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.fallbackClickFails = await s({ sendBtnMissing: true, hasSnapshotSendBtn: true, clickFails: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.fallbackGenerating = await s({ sendBtnMissing: true, hasSnapshotSendBtn: true, stopButtonPresent: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.fallbackDrifted = await s({ sendBtnMissing: true, hasSnapshotSendBtn: true, driftBeforeFallback: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.fallbackDriftedAtPreClick = await s({ sendBtnMissing: true, hasSnapshotSendBtn: true, driftAtPreClickRecheck: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.fallbackNewImage = await s({ sendBtnMissing: true, hasSnapshotSendBtn: true, newImageBeforeFallback: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.noConfirmWriteFails = await s({ insertFails: true }, { prompt: 'NEW_PROMPT', }).then((x) => ({ res: x.r, state: x.state }));
  out.sendPollDrift = await s({ sendPollDrift: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.sendPollOriginDrift = await s({ originDriftDuringSendPoll: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.multiLineHappy = await s({}, { prompt: 'LINE1\nLINE2\nLINE3', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.multiLineFallback = await s({ insertFails: true, textContentFallbackWorks: true }, { prompt: 'LINE1\nLINE2\nLINE3', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.decoyFirst = await s({ decoyVisibleFirst: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, decoyText: x.decoyText }));
  out.enHappy = await s({ uiLang: 'en' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.enSnapshotFallback = await s({ uiLang: 'en', sendBtnMissing: true, hasSnapshotSendBtn: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.enBareSend = await s({ uiLang: 'en', sendLabel: 'Send' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.enSnapshotDoubleSpace = await s({ uiLang: 'en', sendBtnMissing: true, hasSnapshotSendBtn: true, snapshotSendLabel: 'Send  message' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.enDecoyFirst = await s({ uiLang: 'en', decoyVisibleFirst: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, decoyText: x.decoyText }));
  out.enDomDecoyLooksLikeSend = await s({ uiLang: 'en', domDecoyLabel: 'Send message feedback' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.enSnapDecoyLooksLikeSend = await s({ uiLang: 'en', sendBtnMissing: true, hasSnapshotSendBtn: true, snapDecoyLine: '[e10] button "Send message" (Send feedback)' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.workbenchUrlEn = await s({ uiLang: 'en' }, { prompt: 'NEW_PROMPT', workbenchUrl: 'https://gemini.google.com/image?hl=en', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.workbenchUrlEvil = await s({}, { prompt: 'NEW_PROMPT', workbenchUrl: 'https://evil.example.com/image', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.workbenchUrlLookalike = await s({}, { prompt: 'NEW_PROMPT', tabId: 901, workbenchUrl: 'https://gemini.google.com.evil.com/image', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.workbenchUrlNewline = await s({}, { prompt: 'NEW_PROMPT', workbenchUrl: 'https://gemini.google.com/\n@evil.example.com', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitCallerTabDirect = await s({}, { prompt: 'PROMPT_CALLER_TAB', tabId: 777, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.directClickDoesNothing = await s({ directClickDoesNothing: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.directClickUnrelatedImg = await s({ directClickDoesNothing: true, directClickAddsUnrelatedImg: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.directClickOldReplyImg = await s({ directClickDoesNothing: true, directClickAddsOldReplyImg: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.directClickNewReplyImg = await s({ directClickDoesNothing: true, directClickAddsNewReplyImg: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.directClickGenIdChanged = await s({ genIdDriftBeforeSend: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.directClickRemovesEditor = await s({ directClickRemovesEditor: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.directClickChangesEditorText = await s({ directClickSetsText: 'OTHER_NONEMPTY_TEXT' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.fallbackClickChangesEditorText = await s({ sendBtnMissing: true, hasSnapshotSendBtn: true, fallbackClickSetsText: 'OTHER_NONEMPTY_TEXT' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.toolBindingEmpty = await s({ toolBinding: 'empty' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.toolBindingTwo = await s({ toolBinding: 'two' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.toolBindingMissing = await s({ toolBinding: 'missing' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitDraftNotEmpty = await s({ initialDraft: 'USER_UNSENT_DRAFT' }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state, editorText: x.editorText }));
  out.explicitDraftDataAttachment = await s({ draftAreaDataAttachment: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitReplyBlobAllowsReuse = await s({ draftReplyBlob: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitDraftCheckError = await s({ draftCheckFails: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitDraftOuterAttachment = await s({ draftNestedArea: true, draftAreaDataAttachment: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitDraftAreaMissing = await s({ draftAreaMissing: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitDraftFileInputPdf = await s({ draftFileInputHasPdf: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitDraftPersistentAttachButton = await s({ draftAreaAttachButton: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitDraftSmallImage = await s({ draftAreaSmallImage: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitEditorMissingWithDraft = await s({ editorMissing: true, initialDraft: 'USER_UNSENT_DRAFT' }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state, editorText: x.editorText }));
  out.writeComposerNotEmpty = await s({ fillDraftBeforeWrite: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, editorText: x.editorText }));
  out.evalThrowsOnWrite = await s({ evalThrowsOnWrite: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.evalThrowsOnSend = await s({ evalThrowsOnSend: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.directGenerating = await s({ stopButtonPresent: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitReuseBusy = await s({ stopButtonPresent: true }, { prompt: 'PROMPT_BUSY_REUSE', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.writePendingAttachmentAtWrite = await s({ attachBeforeWrite: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.stopButtonAtSend = await s({ stopButtonAtSend: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.nestedReplyStamp = await s({ directClickDoesNothing: true, directClickAddsNestedReply: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, nestedStamps: x.nestedStamps }));
  out.nestedReplyStampDelayed = await s({ directClickDoesNothing: true, directClickAddsNestedReply: true, directClickAddsNestedReplyDelayed: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, nestedStamps: x.nestedStamps }));
  out.terminalPermissionDenied = await s({ sleepRefused: 'Permission denied: browser cannot control this page' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, editorText: x.editorText }));
  out.terminalBothFields = await s({ sleepRefused: 'ECONNRESET temporary socket error', sleepRefusedError: 'Permission denied by browser bridge' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, editorText: x.editorText }));
  out.explicitDraftInput = await s({ inputEditor: true, initialDraft: 'INPUT_DRAFT' }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state, editorValue: null }));
  out.inputEditorHappy = await s({ inputEditor: true }, { prompt: 'INPUT_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.legacyInputsIgnored = await s({}, { prompt: 'PROMPT_LEGACY', tabId: 901, sendConfirmed: true, serialGroupConfirmed: false, keptGroupIds: [555] }).then((x) => ({ res: x.r, state: x.state }));
  out.ratioDisabled = await s({ ratioItemDisabled: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.ratioClickNoop = await s({ ratioClickNoop: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.domDecoySameLabelOutside = await s({ domDecoyLabel: '发送' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.sendAmbiguousInArea = await s({ extraSendInArea: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.enSendMessageDecoyOutside = await s({ uiLang: 'en', domDecoyLabel: 'Send message' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.snapFallbackSameLabelDecoy = await s({ sendBtnMissing: true, hasSnapshotSendBtn: true, snapDecoyLine: '[e10] button "发送"' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.terminalWaitRefused = await s({ sleepRefused: 'Do not retry the same call; user declined browser action' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, editorText: x.editorText }));
  out.terminalWaitNeedsHuman = await s({ sleepRefused: 'NEEDS_HUMAN (enable_extension): enable the extension' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, editorText: x.editorText }));
  out.terminalWaitThrows = await s({ sleepRefusedThrows: 'browser tool refused: user declined browser action' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, editorText: x.editorText }));
  out.terminalWriteRefused = await s({ writeRefused: 'Do not retry the same call: user declined browser action' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, editorText: x.editorText }));
  out.sleepSuccessDialog = await s({ successDialogKind: 'sleep' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.writeUnknownReceipt = await s({ writeUnknownReceipt: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.tabRequiredRefNoTab = await sRaw({}, { prompt: 'EDIT_PROMPT', refImagePath: '/tmp/ref.png', aspectRatio: '16:9', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.draftClickableCard = await s({ draftAreaClickableCard: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.draftOpControlOnly = await s({ draftAreaOpOnly: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.ratioDecoyMenu = await s({ ratioDecoyMenu: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.draftVerbAriaCard = await s({ draftAreaVerbAriaCard: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.draftSubtreeVerbCard = await s({ draftAreaSubtreeVerbCard: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.draftNestedCard = await s({ draftAreaNestedCard: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.draftNonWhitelistOpOnly = await s({ draftAreaNonWhitelistOpOnly: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.ratioMenuDelayed = await s({ ratioMenuDelayed: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.ratioNoOpenedMenu = await s({ ratioDecoyMenu: true, ratioNoOpen: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.draftSingleExtCard = await s({ draftAreaSingleExtCard: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.draftDigitExtCard = await s({ draftAreaDigitExtCard: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.draftGlyphOpOnly = await s({ draftAreaGlyphOpOnly: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.ratioAsyncUnrelated = await s({ ratioAsyncUnrelated: true, ratioMenuDelayQueries: 5 }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.draftUpperSingleExtCard = await s({ draftAreaUpperSingleExtCard: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.draftUpperDigitExtCard = await s({ draftAreaUpperDigitExtCard: true }, { prompt: 'NEW_PROMPT', tabId: 901, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.ratioBtnDuplicate = await s({ ratioClickNoop: true, aspectAria: '宽高比 16:9', aspectInnerText: '宽高比 16:9' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.ratioBtnWrong = await s({ ratioClickNoop: true, aspectAria: '宽高比 4:3', aspectInnerText: '宽高比 4:3' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.ratioFullwidthColonSpaced = await s({ ratioClickNoop: true, aspectAria: '宽高比：1 6:9', aspectInnerText: 'Aspect ratio: 1 6:9' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.ratioPlainColonSpaced = await s({ ratioClickNoop: true, aspectAria: '宽高比 1 6:9', aspectInnerText: 'Aspect ratio 1 6:9' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.sendButtonMissing = await s({ sendBtnMissing: true }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state, editorText: x.editorText }));
  out.sendTerminal = await s({ terminalOnKind: { send: 'Tab 77 no longer exists (closed by the user)' } }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.sendVerifyTerminal = await s({ terminalOnKind: { verify: 'Tab 77 no longer exists (closed by the user)' } }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.sendSuccessDialog = await s({ successDialogKind: 'send' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.prepareSuccessDialog = await s({ successDialogKind: 'prepare' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.writeSuccessDialog = await s({ successDialogKind: 'write' }, { prompt: 'NEW_PROMPT', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  // v1.2.20 W1: strict tabId typing, non-Gemini origin gate, about:blank allowance, prepare busy check, official notice lines.
  out.tabIdArrayNum = await s({}, { prompt: 'P_TID1', tabId: [12], ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.tabIdArrayStr = await s({}, { prompt: 'P_TID2', tabId: ['12'], ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.tabIdBool = await s({}, { prompt: 'P_TID3', tabId: true, ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.tabIdObj = await s({}, { prompt: 'P_TID4', tabId: {}, ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.tabIdSpace = await s({}, { prompt: 'P_TID5', tabId: ' 12 ', ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.tabIdLeadingZero = await s({}, { prompt: 'P_TID6', tabId: '012', ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.tabIdStrOk = await s({}, { prompt: 'P_TID7', tabId: '12', ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.tabIdNumOk = await s({}, { prompt: 'P_TID8', tabId: 12, ...CONF }).then((x) => ({ ri: x.r, state: x.state }));
  out.aboutBlankOk = await s({}, { prompt: 'P_BLANK', tabId: 905, ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  out.prepareBusy = await s({ stopButtonAtPrepare: true, priorTaskState: true }, { prompt: 'P_PREP_BUSY', ...CONF }).then((x) => ({ res: x.r, state: x.state, winGenId: x.winGenId, winBaseSrcs: x.winBaseSrcs, winCoverPng: x.winCoverPng }));
  out.officialNoticePrepare = await s({ noticeLinesOnKind: { prepare: 2 }, prettyJsonOnKind: ['prepare'] }, { prompt: 'P_NOTICE', ...CONF }).then((x) => ({ res: x.r, state: x.state }));
  // v1.2.20 W3: Stage 1 records the conversation key after a confirmed submit, without returning it.
  out.sessionKeyRecorded = await s({}, { prompt: 'P_SESSION_KEY', ...CONF }).then((x) => ({ res: x.r, state: x.state, winSessionKey: x.winSessionKey }));
  out.sessionKeyRecordedWorkbench = await s({}, { prompt: 'P_SESSION_KEY_WB', tabId: 902, ...CONF }).then((x) => ({ res: x.r, state: x.state, winSessionKey: x.winSessionKey }));
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""

CROSS_STAGE_HARNESS = COMMON_JS + r"""
const s1 = process.env.REG_STAGE1;
const s2 = process.env.REG_STAGE2;
const loc = { protocol: 'https:', hostname: 'gemini.google.com', origin: 'https://gemini.google.com', href: 'https://gemini.google.com/image', pathname: '/image' };
const mkImg = (o) => {
  // one stable reply node per image, like the real DOM (Stage 2 walks parentElement + matches against its baseline)
  const respNode = o.inResponse ? { tagName: 'DIV', parentElement: null, matches: (sel) => /message-content|model-response|response-container|data-message-author-role/.test(sel) } : null;
  return {
    src: o.src, alt: o.alt || '', naturalWidth: o.w, naturalHeight: o.h,
    parentElement: respNode,
    getBoundingClientRect: () => ({ width: 300, height: 200 }),
    decode: async () => {},
    closest: (sel) => (respNode && /message-content|model-response|response-container|generated/.test(sel)) ? respNode : null,
  };
};
const mkTab = (label) => {
  const editor = makePromptEditor('');
  const oldImg = mkImg({ src: 'blob:old-' + label, w: 1200, h: 800 });
  const imgs = [oldImg];
  const areaInp = { accept: 'image/png', parentElement: null };
  const inputArea = { nodeType: 1, parentElement: null, matches: (sel) => /form|composer|input-area|text-input-field/.test(sel), contains: (x) => x === editor || x === areaInp, querySelector: () => null };
  editor.parentElement = inputArea;
  areaInp.parentElement = inputArea;
  const win = {};
  const aspectBtn = { disabled: false, getAttribute: (k) => (k === 'aria-label' ? '宽高比' : null), innerText: '宽高比', getBoundingClientRect: () => ({ width: 100, height: 40 }), click: () => {} };
  const fakeDoc = {
    querySelectorAll: (sel) => {
      if (sel === 'img') return imgs;
      if (sel === '[contenteditable="true"],[role="textbox"]') return [editor];
      if (sel === 'button, [role=button]') return [aspectBtn];
      if (sel === 'button') return [];
      if (sel === 'input[type=file]') return [areaInp];
      return [];
    },
    execCommand: () => false,
    createElement: () => ({ width: 0, height: 0, getContext: () => ({ drawImage: () => {} }), toDataURL: () => 'data:image/png;base64,Q1JPU1M=' }),
    body: { innerText: 'ok', dispatchEvent: () => {} },
  };
  return { win, editor, imgs, fakeDoc, oldImg };
};
const tabs = { 901: mkTab('tab901'), 902: mkTab('tab902') };
let nextTab = 1000;
const evalTool = async (a) => {
  const ex = a.expression || '';
  if (ex.startsWith('new Promise(r => setTimeout')) return { isError: false, output: 'true' };
  const t = tabs[a.tabId];
  if (!t) return { isError: true, output: 'unknown tabId ' + a.tabId };
  const r = await runPageExpr(ex, t.win, t.fakeDoc, loc);
  return { isError: false, output: typeof r === 'string' ? r : JSON.stringify(r) };
};
const tools1 = {
  bash: async () => ({ isError: false, output: JSON.stringify({ ok: true, reason: 'ok', activeDataDir: '/tmp/reg-active-data-dir', registryPath: '/tmp/reg-active-data-dir/mcp-runtime-names.json', segments: ['mcode-browser'], skillDirOk: true, skillDirReal: '/tmp/reg-skill-dir', skillDirIsDir: true }) + '\n', data: { exitCode: 0 } }),
  'mcp__mcode-browser__goto': async () => ({ isError: false, output: 'ok' }),
  'mcp__mcode-browser__evaluate': evalTool,
};
const AsyncFn = Object.getPrototypeOf(async function () {}).constructor;
(async () => {
  const r1 = await new AsyncFn('inputs', 'tools', s1)({ prompt: 'NEW_PROMPT', aspectRatio: '16:9', sendConfirmed: true, tabId: 902, groupTask: 'ignored', serialGroupConfirmed: true, skillDir: '/tmp/reg-skill-dir' }, tools1);
  const t1 = tabs[r1.tabId];
  const baseOk = !!(t1 && t1.win.__geminiBaseSrcs && typeof t1.win.__geminiBaseSrcs.has === 'function' && t1.win.__geminiBaseSrcs.has('blob:old-tab' + r1.tabId));
  if (t1) {
    setEditorText(t1.editor, 'NEW_PROMPT');
    t1.imgs.push(mkImg({ src: 'blob:manual-new-' + r1.tabId, alt: ', AI generated', w: 1344, h: 756, inResponse: true }));
  }
  const regOk = JSON.stringify({ ok: true, reason: 'ok', activeDataDir: '/tmp/reg-active-data-dir', registryPath: '/tmp/reg-active-data-dir/mcp-runtime-names.json', segments: ['mcode-browser'], skillDirOk: true, skillDirReal: '/tmp/reg-skill-dir', skillDirIsDir: true }) + '\n';
  const r2 = await new AsyncFn('inputs', 'tools', s2)({ tabId: r1.tabId, genId: r1.genId, maxWaitMs: 3000, browser: 'chrome', skillDir: '/tmp/reg-skill-dir' }, { 'mcp__mcode-browser__evaluate': evalTool, bash: async () => ({ isError: false, output: regOk, data: { exitCode: 0 } }) });
  const rNeg = await new AsyncFn('inputs', 'tools', s2)({ tabId: 901, genId: 'g_neg', maxWaitMs: 3000, browser: 'chrome', skillDir: '/tmp/reg-skill-dir' }, { 'mcp__mcode-browser__evaluate': evalTool, bash: async () => ({ isError: false, output: regOk, data: { exitCode: 0 } }) });
  console.log(JSON.stringify({ r1, baseOk, winGenId: t1 ? t1.win.__geminiGenId : null, coverGenId: t1 ? t1.win.__geminiCoverGenId : null, r2, rNeg, tab901Editor: tabs[901].editor.innerText }));
})().catch((e) => { console.error(e); process.exit(1); });
"""

STAGE2_HARNESS = COMMON_JS + r"""
const code = process.env.REG_STAGE2;
// Each image gets ONE stable composer node and ONE stable reply node, like the real DOM: the reply node's identity is what
// the candidate filter compares against the pre-send __geminiBaseResponses baseline.
function mkNode(kind, stamp) {
  const attrs = {};
  if (stamp) attrs['data-gemini-gen-token'] = stamp;
  return {
    kind,
    parentElement: null,
    attrs,
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null; },
    setAttribute(k, v) { attrs[k] = String(v); },
    matches: (sel) => {
      if (kind === 'stable') return /message-content|model-response|response-container|data-message-author-role/.test(sel);
      if (kind === 'generated') return /generated/.test(sel);
      return false;
    },
  };
}
// Each image lives in a node chain: stable reply root -> (optional generated wrapper) -> img, like the real DOM.
// The candidate filter walks parentElement + matches (never Element.closest), so an img whose own class matches is not a node.
function mkImg(o) {
  const compNode = mkNode('composer');
  let stable = null;
  let parent = null;
  if (o.inResponse || o.inOldReply) { stable = mkNode('stable'); parent = stable; }
  if (o.newStableReply) { stable = mkNode('stable'); parent = stable; }
  if (o.stampedNew) { stable = mkNode('stable', 'g_stage2_1'); parent = stable; }
  if (o.onlyGeneratedWrapper) { parent = mkNode('generated'); }
  if (o.oldReplyNewWrapper) { stable = mkNode('stable'); const gw = mkNode('generated'); gw.parentElement = stable; parent = gw; }
  if (o.oldWrapperNewStable) { const ow = mkNode('generated'); stable = mkNode('stable'); stable.parentElement = ow; parent = stable; o.__ow = ow; }
  const img = {
    __stableNode: stable,
    __oldWrapper: o.__ow || null,
    src: o.src, alt: o.alt || '',
    naturalWidth: o.w, naturalHeight: o.h,
    complete: o.complete !== false,
    getBoundingClientRect: () => ({ width: o.rw || 300, height: o.rh || 200 }),
    decode: async () => {},
    __moveToComposer() { img.__movedComposer = true; },
    closest: (sel) => {
      if (o.selfGenerated && /generated/.test(sel)) return img;
      if ((o.inComposer || img.__movedComposer) && /hidden-uploader|composer|input-area|form/.test(sel)) return compNode;
      return null;
    },
  };
  img.parentElement = parent;
  if (o.selfGenerated) img.matches = (sel) => /generated/.test(sel);
  return img;
}
async function scenario(kind) {
  const loc = kind === 'originLeft'
    ? { protocol: 'https:', hostname: 'evil.example.com', origin: 'https://evil.example.com', href: 'https://evil.example.com/x?token=SECRET#frag', pathname: '/x' }
    : { protocol: 'https:', hostname: 'gemini.google.com', origin: 'https://gemini.google.com', href: 'https://gemini.google.com/app/s1', pathname: '/app/s1' };
  // v1.2.20 W3: the conversation key written by Stage 1 (location.pathname) and the tab path are configurable per scenario.
  const sessionKeyMap = {
    sessionKeyWorkbenchToConversationAtStart: '/image',
    sessionJumpDuringDecodeWorkbench: '/image',
    sessionJumpDuringDecodeGem: '/',
    sessionSwitchedRecordedApp: '/app/abc123',
    sessionSwitchedWorkbenchToTwoConversations: '/image',
    sessionSwitchedToWorkbench: '/app/abc123',
    sessionSwitchedWorkbenchToOther: '/image',
  };
  let sessionKey = Object.prototype.hasOwnProperty.call(sessionKeyMap, kind) ? sessionKeyMap[kind] : '/app/s1';
  if (kind === 'sessionKeyMissing') sessionKey = undefined;
  if (kind === 'sessionKeyWorkbenchToConversationAtStart') loc.pathname = '/app/abc123';
  if (kind === 'sessionSwitchedRecordedApp' || kind === 'sessionSwitchedToWorkbench') loc.pathname = '/app/abc123';
  if (kind === 'sessionJumpDuringDecodeWorkbench' || kind === 'sessionSwitchedWorkbenchToOther') loc.pathname = '/image';
  if (kind === 'sessionJumpDuringDecodeGem') loc.pathname = '/';
  if (kind === 'sessionSwitchedWorkbenchToTwoConversations') {
    let reads = 0;
    Object.defineProperty(loc, 'pathname', { configurable: true, get() { reads += 1; return reads <= 2 ? '/app/abc123' : '/app/other'; } });
  }
  const oldSrc = 'blob:old-img';
  const oldImg = mkImg({ src: oldSrc, w: 1344, h: 756 });
  const win = kind === 'baselineMissing' ? {} : Object.assign({
    __geminiBaseSrcs: new Set([oldSrc]),
    __geminiBaseImgs: new Set([oldImg]),
    __geminiBaseResponses: new Set(),
    __geminiPreClickStable: new Set(),
    __geminiCoverPng: null,
    __geminiGenId: kind === 'genIdMismatch' ? 'other_run_gen' : 'g_stage2_1',
  }, sessionKey === undefined ? {} : { __geminiSessionKey: sessionKey });
  if (kind === 'genIdChangesWhileWaiting') {
    let reads = 0;
    Object.defineProperty(win, '__geminiGenId', { configurable: true, get() { reads += 1; return reads <= 2 ? 'g_stage2_1' : 'other_run_gen'; } });
  }
  const imgs = [oldImg];
  const extraStampedNodes = [];
  let nestedOuter = null, nestedInner = null, nestedLateImg = null, nestedLateCount = 0;
  // Generated images always live inside this turn's model reply (a reply container that did not exist at baseline time).
  if (kind === 'happy') imgs.push(mkImg({ src: 'blob:new-1', alt: ', AI generated', w: 1344, h: 756, inResponse: true }));
  if (kind === 'happyZhAlt') imgs.push(mkImg({ src: 'blob:new-zh', alt: '，AI 生成', w: 1344, h: 756, inResponse: true }));
  if (kind === 'portrait') imgs.push(mkImg({ src: 'blob:new-portrait', alt: ', AI generated', w: 756, h: 1344, inResponse: true }));
  if (kind === 'containerAttribution') imgs.push(mkImg({ src: 'blob:new-container', alt: '', w: 1344, h: 756, inResponse: true }));
  if (kind === 'previewAlt') {
    imgs.push(mkImg({ src: 'blob:preview-zh', alt: '预览图', w: 900, h: 900 }));
    imgs.push(mkImg({ src: 'blob:preview-en', alt: 'Uploaded image preview', w: 1024, h: 1024 }));
  }
  if (kind === 'lateHistorical') {
    // an element that already existed at baseline time but only gets its src later
    const late = mkImg({ src: 'blob:late-historical', alt: ', AI generated', w: 1344, h: 756 });
    win.__geminiBaseImgs.add(late);
    imgs.push(late);
  }
  if (kind === 'unattributed') imgs.push(mkImg({ src: 'blob:unattributed', alt: '', w: 1344, h: 756 }));
  if (kind === 'noContainerGenAlt') imgs.push(mkImg({ src: 'blob:gen-alt-no-container', alt: ', AI generated', w: 1344, h: 756 }));
  if (kind === 'oldReplyNewImage') {
    // a generated image inserted into a reply container that already existed at baseline time (lazy load / re-render)
    const inOld = mkImg({ src: 'blob:old-reply-new-img', alt: ', AI generated', w: 1344, h: 756, inOldReply: true });
    win.__geminiBaseResponses = new Set([inOld.__stableNode]);
    imgs.push(inOld);
  }
  if (kind === 'oldReplyNewNode') {
    // the same, but the whole image node is new while its reply container is old
    const inOld2 = mkImg({ src: 'blob:old-reply-new-node', alt: '', w: 1344, h: 756, inOldReply: true });
    win.__geminiBaseResponses = new Set([inOld2.__stableNode]);
    imgs.push(inOld2);
  }
  if (kind === 'oldReplyNewWrapper') {
    // a freshly inserted generated wrapper inside an old reply that lazy-loads a new image
    const inWrap = mkImg({ src: 'blob:old-reply-new-wrapper', alt: '', w: 1344, h: 756, oldReplyNewWrapper: true });
    win.__geminiBaseResponses = new Set([inWrap.__stableNode]);
    imgs.push(inWrap);
  }
  if (kind === 'onlyGeneratedWrapper') imgs.push(mkImg({ src: 'blob:only-generated-wrapper', alt: '', w: 1344, h: 756, onlyGeneratedWrapper: true }));
  if (kind === 'oldWrapperNewStable') {
    const owImg = mkImg({ src: 'blob:old-wrapper-new-stable', alt: '', w: 1344, h: 756, oldWrapperNewStable: true });
    win.__geminiBaseResponses = new Set([owImg.__oldWrapper]);
    imgs.push(owImg);
  }
  if (kind === 'newStableReply') imgs.push(mkImg({ src: 'blob:new-stable-reply', alt: '', w: 1344, h: 756, newStableReply: true }));
  if (kind === 'ambiguousReplies') {
    imgs.push(mkImg({ src: 'blob:amb-a', alt: ', AI generated', w: 1344, h: 756, newStableReply: true }));
    imgs.push(mkImg({ src: 'blob:amb-b', alt: '', w: 1344, h: 756, newStableReply: true }));
  }
  if (kind === 'decodeAddsSecondRoot') {
    const im = mkImg({ src: 'blob:decode-root-a', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    let added = false;
    im.decode = async () => { if (!added) { added = true; imgs.push(mkImg({ src: 'blob:decode-root-b', alt: '', w: 100, h: 100, newStableReply: true })); } };
    imgs.push(im);
  }
  if (kind === 'decodeSrcDriftForever') {
    const im = mkImg({ src: 'blob:decode-drift-0', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    let dn = 0;
    im.decode = async () => { dn += 1; im.src = 'blob:decode-drift-' + dn; };
    imgs.push(im);
  }
  if (kind === 'decodeSrcChangeOnce') {
    const im = mkImg({ src: 'blob:decode-once-0', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    let once = false;
    im.decode = async () => { if (!once) { once = true; im.src = 'blob:decode-once-1'; } };
    imgs.push(im);
  }
  if (kind === 'ambiguousWithEmptyReply') {
    // one qualifying new reply root plus a SECOND new reply root with no image yet -> still ambiguous
    imgs.push(mkImg({ src: 'blob:amb-with-empty', alt: ', AI generated', w: 1344, h: 756, newStableReply: true }));
    extraStampedNodes.push(mkNode('stable'));
  }
  if (kind === 'rejectedThenSecondRoot') {
    // first reply only held a rejected (preview/small) image, then the user manually generated a second one -> two new roots
    imgs.push(mkImg({ src: 'blob:rejected-preview', alt: '预览图', w: 900, h: 900, newStableReply: true }));
    imgs.push(mkImg({ src: 'blob:second-generation', alt: ', AI generated', w: 1344, h: 756, newStableReply: true }));
  }
  if (kind === 'newRootNoImageYet') {
    // one new reply root exists but holds no qualifying image yet -> keep waiting with attribution unverified
    imgs.push(mkImg({ src: 'blob:small-placeholder', alt: '', w: 0, h: 0, newStableReply: true }));
  }
  if (kind === 'nestedRoots') {
    const outer = mkNode('stable');
    const inner = mkNode('stable');
    inner.parentElement = outer;
    outer.contains = (x) => x === inner;
    const img = mkImg({ src: 'blob:nested-new-root', alt: ', AI generated', w: 1344, h: 756 });
    img.parentElement = inner;
    img.__stableNode = outer;
    extraStampedNodes.push(outer, inner);
    imgs.push(img);
  }
  if (kind === 'priorOnlyRoot') {
    const prior = mkImg({ src: 'blob:prior-root', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    imgs.push(prior);
    win.__geminiPreClickStable.add(prior.__stableNode);
  }
  if (kind === 'stampedPreferred') {
    imgs.push(mkImg({ src: 'blob:stamped-first', alt: ', AI generated', w: 1344, h: 756, stampedNew: true }));
    imgs.push(mkImg({ src: 'blob:unstamped-last', alt: '', w: 1344, h: 756, newStableReply: true }));
  }
  if (kind === 'stampedSingle') imgs.push(mkImg({ src: 'blob:stamped-single', alt: ', AI generated', w: 1344, h: 756, stampedNew: true }));
  if (kind === 'stampedEmptyOtherReply') {
    extraStampedNodes.push(mkNode('stable', 'g_stage2_1'));
    imgs.push(mkImg({ src: 'blob:other-reply-img', alt: '', w: 1344, h: 756, newStableReply: true }));
  }
  if (kind === 'nestedStamped') {
    const outer = mkNode('stable', 'g_stage2_1');
    const inner = mkNode('stable', 'g_stage2_1');
    inner.parentElement = outer;
    outer.contains = (x) => x === inner;
    const img = mkImg({ src: 'blob:nested-stamped', alt: ', AI generated', w: 1344, h: 756 });
    img.parentElement = inner;
    img.__stableNode = outer;
    imgs.push(img);
    extraStampedNodes.push(outer, inner);
  }
  if (kind === 'nestedInnerLate') {
    nestedOuter = mkNode('stable', 'g_stage2_1');
    nestedInner = mkNode('stable', 'g_stage2_1');
    nestedInner.parentElement = nestedOuter;
    nestedOuter.contains = (x) => x === nestedInner;
    nestedLateImg = mkImg({ src: 'blob:nested-late', alt: ', AI generated', w: 1344, h: 756 });
    nestedLateImg.parentElement = nestedInner;
    nestedLateImg.__stableNode = nestedOuter;
    extraStampedNodes.push(nestedOuter, nestedInner);
  }
  if (kind === 'twoStamped') {
    imgs.push(mkImg({ src: 'blob:stamped-a', alt: ', AI generated', w: 1344, h: 756, stampedNew: true }));
    imgs.push(mkImg({ src: 'blob:stamped-b', alt: ', AI generated', w: 1344, h: 756, stampedNew: true }));
  }
  if (kind === 'twoStampedOneImage') {
    // two stamped reply roots, but only one holds a qualifying image: the multiple-stamped-roots guard itself must
    // fail closed (without it the single qualifying image would be accepted from a stamped root)
    extraStampedNodes.push(mkNode('stable', 'g_stage2_1'));
    imgs.push(mkImg({ src: 'blob:stamped-one-img', alt: ', AI generated', w: 1344, h: 756, stampedNew: true }));
  }
  if (kind === 'priorOnlyStamped') {
    // a reply root that already existed right before the click (an earlier in-flight generation on a reused tab): even if it
    // carries this run's token it can never be attributed to this run
    const prior = mkImg({ src: 'blob:prior-generation', alt: ', AI generated', w: 1344, h: 756, stampedNew: true });
    imgs.push(prior);
    win.__geminiPreClickStable.add(prior.__stableNode);
  }
  if (kind === 'missingPreClick') {
    imgs.push(mkImg({ src: 'blob:new-1', alt: ', AI generated', w: 1344, h: 756, stampedNew: true }));
    delete win.__geminiPreClickStable;
  }
  if (kind === 'selfMatchingGeneratedImgInOldReply' || kind === 'selfMatchingGeneratedImgNoContainer' || kind === 'selfMatchingGeneratedImgInNewReply') {
    // the image's own class contains generated (L2b-1 P2-L1): it must never count as its own reply container; the parent chain
    // holds an old (baselined), absent, or new stable reply respectively
    const img = mkImg({ src: 'blob:self-generated-' + kind, alt: kind === 'selfMatchingGeneratedImgNoContainer' ? '' : ', AI generated', w: 1344, h: 756, inOldReply: kind === 'selfMatchingGeneratedImgInOldReply', inResponse: kind === 'selfMatchingGeneratedImgInNewReply', selfGenerated: true });
    if (kind === 'selfMatchingGeneratedImgInOldReply') win.__geminiBaseResponses = new Set([img.__stableNode]);
    imgs.push(img);
  }
  if (kind === 'composerImage') imgs.push(mkImg({ src: 'blob:composer', alt: ', AI generated', w: 1344, h: 756, inComposer: true }));
  // v1.2.20 W3: conversation-key scenarios (recorded key + tab path can change at start or during the decode).
  if (kind === 'sessionKeyWorkbenchToConversationAtStart' || kind === 'sessionKeyMissing') imgs.push(mkImg({ src: 'blob:key-' + kind, alt: ', AI generated', w: 1344, h: 756, newStableReply: true }));
  if (kind === 'sessionJumpDuringDecodeWorkbench' || kind === 'sessionJumpDuringDecodeGem') {
    const im = mkImg({ src: 'blob:jump-decode', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    im.decode = async () => { loc.pathname = kind === 'sessionJumpDuringDecodeGem' ? '/gem/g1' : '/app/abc123'; };
    imgs.push(im);
  }
  if (kind === 'sessionSwitchedRecordedApp' || kind === 'sessionSwitchedToWorkbench' || kind === 'sessionSwitchedWorkbenchToOther') {
    const im = mkImg({ src: 'blob:switch-decode', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    im.decode = async () => { loc.pathname = kind === 'sessionSwitchedRecordedApp' ? '/app/other' : (kind === 'sessionSwitchedToWorkbench' ? '/image' : '/settings'); };
    imgs.push(im);
  }
  if (kind === 'sessionSwitchedWorkbenchToTwoConversations') imgs.push(mkImg({ src: 'blob:two-jumps', alt: ', AI generated', w: 1344, h: 756, newStableReply: true }));
  // v1.2.20 W3: decode budget / post-decode candidate re-check scenarios.
  if (kind === 'decodeHangs') {
    const im = mkImg({ src: 'blob:decode-hang', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    im.decode = () => new Promise(() => {});
    imgs.push(im);
  }
  if (kind === 'decodeRejects') {
    const im = mkImg({ src: 'blob:decode-reject', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    im.decode = async () => { throw new Error('simulated decode rejection'); };
    imgs.push(im);
  }
  if (kind === 'decodeBecomesZero') {
    const im = mkImg({ src: 'blob:decode-zero', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    im.decode = async () => { im.naturalWidth = 0; im.naturalHeight = 0; };
    imgs.push(im);
  }
  if (kind === 'decodeIncomplete') {
    const im = mkImg({ src: 'blob:decode-incomplete', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    im.decode = async () => { im.complete = false; };
    imgs.push(im);
  }
  if (kind === 'decodeAltToPreview') {
    const im = mkImg({ src: 'blob:decode-preview', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    im.decode = async () => { im.alt = '预览图'; };
    imgs.push(im);
  }
  if (kind === 'decodeShrink') {
    const im = mkImg({ src: 'blob:decode-shrink', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    im.decode = async () => { im.naturalWidth = 100; im.naturalHeight = 100; };
    imgs.push(im);
  }
  if (kind === 'decodeMovesToComposer') {
    const im = mkImg({ src: 'blob:decode-composer', alt: ', AI generated', w: 1344, h: 756, newStableReply: true });
    im.decode = async () => { im.__moveToComposer(); };
    imgs.push(im);
  }
  if (kind === 'decodeAppendLast') {
    // the same single new reply root gets a second qualifying image appended during the async decode: the LAST one must be saved
    const rootNode = mkNode('stable');
    const im = mkImg({ src: 'blob:decode-first', alt: ', AI generated', w: 1344, h: 756 });
    im.parentElement = rootNode; im.__stableNode = rootNode;
    let appended = false;
    im.decode = async () => {
      if (!appended) {
        appended = true;
        const im2 = mkImg({ src: 'blob:decode-last', alt: ', AI generated', w: 1344, h: 756 });
        im2.parentElement = rootNode; im2.__stableNode = rootNode;
        imgs.push(im2);
      }
    };
    imgs.push(im);
  }
  let toolErr = null;
  if (kind.indexOf('toolErr') === 0) {
    const M = {
      toolErrTabClosed: 'Tab 1300766627 no longer exists (closed by the user, or auto-closed after 30 minutes idle). Call group_status for the current tabs, or tab_open(url) to reopen the page.',
      toolErrNeedsHuman: 'NEEDS_HUMAN (enable_extension) 用户的 Chrome 装了 MiniMax Code 扩展，但它被关掉了。请让用户启用扩展后重试。',
      toolErrNotConnected: 'MiniMax Code error: Browser not connected (ENOENT). MiniMax Code 扩展已安装，但还没连上本机程序。请让用户确认：Chrome 已打开，chrome://extensions 里 MiniMax Code 处于开启状态，工具栏图标显示 ON。刚安装或刚开启扩展时，等 30 秒再调用一次 group_status。',
      toolErrRetryRefused: '(3) ask the user to disable that extension for this site. Do not retry the same call on this tab.',
      toolErrDeclined: 'The user declined browser action "evaluate" on gemini.google.com. Do NOT call need_human; report this directly in chat.',
      toolErrTransient: 'bridge socket ECONNRESET while reading the evaluate response; temporary connection error',
      toolErrUnknown: 'something odd happened',
      toolErrJsDialog: '⚠️ JS_DIALOG (confirm) is open on the page: "SECRET_DIALOG_TEXT".' + String.fromCharCode(10) + 'The page is frozen until it is answered. Call handle_dialog(tabId, accept=true|false).',
      toolErrSecretUrl: 'Error: evaluate failed on https://gemini.google.com/app/private?token=SECRET_QUERY#SECRET_FRAGMENT Title: PRIVATE_TITLE',
      toolErrPermissionDenied: 'Permission denied: this extension cannot access the page; access denied',
    };
    toolErr = M[kind] || 'odd';
  }
  let evalCalls = 0;
  const browsers = [];
  const caps = [];
  const drawnSrcs = [];
  const stopBtn = { getAttribute: (k) => (k === 'aria-label' ? ' Stop response ' : null), offsetParent: {} };
  const fakeDoc = {
    querySelectorAll: (sel) => (kind === 'nestedInnerLate' && String(sel).indexOf('message-content') === 0
      ? (nestedLateCount += 1, nestedLateCount >= 2 ? (imgs.includes(nestedLateImg) ? [nestedOuter, nestedInner] : (imgs.push(nestedLateImg), [nestedOuter, nestedInner])) : [nestedOuter])
      : (sel === 'img' ? imgs : (sel === 'button' ? (kind === 'previewAlt' ? [stopBtn] : []) : (String(sel).indexOf('message-content') === 0 ? [...new Set(imgs.map((i) => i.__stableNode).concat(extraStampedNodes).filter(Boolean))] : [])))),
    createElement: () => ({ width: 0, height: 0, getContext: () => ({ drawImage: (im) => { drawnSrcs.push(im && im.src); } }), toDataURL: () => 'data:image/png;base64,QUJD' }),
    body: { innerText: 'normal page text' },
  };
  const regOut = JSON.stringify({ ok: true, reason: 'ok', activeDataDir: '/tmp/reg-active-data-dir', registryPath: '/tmp/reg-active-data-dir/mcp-runtime-names.json', segments: ['mcode-browser'], skillDirOk: true, skillDirReal: '/tmp/reg-skill-dir', skillDirIsDir: true }) + '\n';
  const realDateNow = Date.now;
  let fakeOuterNow = 0;
  const tools = kind === 'onlySnapshot' ? {
    bash: async () => ({ isError: false, output: regOut, data: { exitCode: 0 } }),
    'mcp__mcode-browser__snapshot': async () => ({ isError: false, output: 'ok' }),
  } : {
    bash: async () => ({ isError: false, output: regOut, data: { exitCode: 0 } }),
    'mcp__mcode-browser__evaluate': async (args) => {
      evalCalls += 1;
      browsers.push(args.browser);
      if (kind.indexOf('maxWait') === 0) {
        fakeOuterNow += 10000;
        if (evalCalls > 100) return { isError: false, output: JSON.stringify({ ok: true, w: 1, h: 1, len: 1, genId: 'g_stage2_1', attribution: 'runaway_stub' }) };
        return { isError: false, output: JSON.stringify({ ok: false, timedOut: true, code: 'timeout', stillRunning: false, attribution: 'none' }) };
      }
      const capMatch = /const POLL_CAP = (\d+);/.exec(String(args.expression || ''));
      if (capMatch) caps.push(Number(capMatch[1]));
      if (kind === 'evalThrows') throw new Error('SECRET_STAGE2_THROW raw bridge error');
      if (kind === 'toolErrThrowsDeclined') throw new Error('The user declined browser action evaluate');
      if (kind === 'toolErrBothFields') return { isError: true, output: 'transient socket ECONNRESET', error: { message: 'Permission denied: browser action refused' } };
      if (kind === 'okJsDialog') return { isError: false, output: '⚠️ JS_DIALOG (confirm) is open on the page: "SECRET_DIALOG_STAGE2".' + String.fromCharCode(10) + 'The page is frozen until it is answered. Call handle_dialog(tabId, accept=true|false).' + String.fromCharCode(10) + '{"ok":true}' };
      if (kind === 'okJsDialogLegacy') return { isError: false, output: 'JS_DIALOG: SECRET_DIALOG_STAGE2_LEGACY' + String.fromCharCode(10) + '{"ok":true}' };
      if (toolErr) return { isError: true, output: toolErr };
      const out = await runPageExpr(args.expression, win, fakeDoc, loc);
      return { isError: false, output: JSON.stringify(out) };
    },
  };
  const __rawRunner = new AsyncFunction('inputs', 'tools', code);
const runner = (inputs, tools) => __rawRunner(inputs && inputs.skillDir !== undefined ? inputs : Object.assign({ skillDir: '/tmp/reg-skill-dir' }, inputs), tools);
  const maxWaitByKind = {
    decodeHangs: 2500,
    decodeHangsTinyBudget: 900,
    decodeRejects: 1300, decodeBecomesZero: 1300, decodeIncomplete: 1300, decodeAltToPreview: 1300, decodeShrink: 1300, decodeMovesToComposer: 1300,
    decodeAppendLast: 2500,
    decodeSrcDriftForever: 1300,
    maxWaitValid: 25000,
  };
  const maxWaitInvalidByKind = {
    maxWaitAbc: 'abc', maxWaitNaN: NaN, maxWaitInfinity: Infinity, maxWaitNegative: -1, maxWaitZero: 0,
    maxWaitObject: {}, maxWaitBool: true, maxWaitHuge: 1e12,
  };
  const isMaxWaitKind = kind.indexOf('maxWait') === 0;
  const inputs = kind === 'genIdMissing'
    ? { tabId: 42, maxWaitMs: 2000, browser: 'chrome', skillDir: '/tmp/reg-skill-dir' }
    : { tabId: 42, genId: 'g_stage2_1', maxWaitMs: Object.prototype.hasOwnProperty.call(maxWaitByKind, kind) ? maxWaitByKind[kind] : 2000, browser: 'chrome', skillDir: '/tmp/reg-skill-dir' };
  if (isMaxWaitKind) {
    if (Object.prototype.hasOwnProperty.call(maxWaitInvalidByKind, kind)) inputs.maxWaitMs = maxWaitInvalidByKind[kind];
    if (kind === 'maxWaitOmitted') delete inputs.maxWaitMs;
    Date.now = () => fakeOuterNow;
  }
  let result;
  try {
    result = await withTimeout(runner(inputs, tools), isMaxWaitKind ? 1500 : 8000);
  } finally {
    if (isMaxWaitKind) Date.now = realDateNow;
  }
  return { result, evalCalls, browsers, caps, drawnSrcs, coverGenId: win.__geminiCoverGenId || null, hasCoverPng: !!win.__geminiCoverPng, winCoverPng: win.__geminiCoverPng || null, winSessionKey: win.__geminiSessionKey || null, harnessTimeout: !!(result && result.__harnessTimeout) };
}
(async () => {
  const out = {};
  for (const k of ['originLeft', 'baselineMissing', 'genIdMissing', 'genIdMismatch', 'genIdChangesWhileWaiting', 'happy', 'happyZhAlt', 'portrait', 'containerAttribution', 'previewAlt', 'lateHistorical', 'unattributed', 'noContainerGenAlt', 'oldReplyNewImage', 'oldReplyNewNode', 'oldReplyNewWrapper', 'onlyGeneratedWrapper', 'oldWrapperNewStable', 'newStableReply', 'ambiguousReplies', 'ambiguousWithEmptyReply', 'rejectedThenSecondRoot', 'decodeAddsSecondRoot', 'decodeSrcDriftForever', 'decodeSrcChangeOnce', 'newRootNoImageYet', 'nestedRoots', 'priorOnlyRoot', 'missingPreClick', 'composerImage', 'selfMatchingGeneratedImgInOldReply', 'selfMatchingGeneratedImgNoContainer', 'selfMatchingGeneratedImgInNewReply', 'toolErrTabClosed', 'toolErrNeedsHuman', 'toolErrNotConnected', 'toolErrRetryRefused', 'toolErrDeclined', 'toolErrPermissionDenied', 'toolErrThrowsDeclined', 'toolErrBothFields', 'toolErrTransient', 'toolErrUnknown', 'toolErrJsDialog', 'okJsDialog', 'okJsDialogLegacy', 'toolErrSecretUrl', 'evalThrows', 'onlySnapshot', 'sessionKeyWorkbenchToConversationAtStart', 'sessionJumpDuringDecodeWorkbench', 'sessionJumpDuringDecodeGem', 'sessionSwitchedRecordedApp', 'sessionSwitchedWorkbenchToTwoConversations', 'sessionSwitchedToWorkbench', 'sessionSwitchedWorkbenchToOther', 'sessionKeyMissing', 'decodeHangs', 'decodeHangsTinyBudget', 'decodeRejects', 'decodeBecomesZero', 'decodeIncomplete', 'decodeAltToPreview', 'decodeShrink', 'decodeMovesToComposer', 'decodeAppendLast', 'maxWaitAbc', 'maxWaitNaN', 'maxWaitInfinity', 'maxWaitNegative', 'maxWaitZero', 'maxWaitObject', 'maxWaitBool', 'maxWaitOmitted', 'maxWaitValid', 'maxWaitHuge']) {
    out[k] = await scenario(k);
  }
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""

EDIT_HARNESS = COMMON_JS + r"""
const code = process.env.REG_EDIT;
const refImagePath = '/tmp/fake ref.png';

function makeEl(attrs, css, parentGetter) {
  return {
    isConnected: true,
    attrs: Object.assign({}, attrs || {}),
    style: { cssText: css || '' },
    get accept() { return this.getAttribute('accept') || ''; },
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    removeAttribute(k) { delete this.attrs[k]; },
    hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k); },
    getBoundingClientRect() {
      if (this.style.cssText.includes('display:none')) return { width: 0, height: 0 };
      const wm = this.style.cssText.match(/width:\s*([0-9.]+)px/i);
      const hm = this.style.cssText.match(/height:\s*([0-9.]+)px/i);
      return { width: wm ? Number(wm[1]) : 0, height: hm ? Number(hm[1]) : 0 };
    },
    closest() { return parentGetter ? parentGetter() : null; },
  };
}

async function runScenario(cfg) {
  const refImagePath = cfg.refImagePath || '/tmp/fake ref.png';
  const refSize = 4321;
  const refSha = 'a'.repeat(64);
  const state = { attachCalls: [], sendClicks: 0, sentTexts: [], clicks: 0, clickRefs: [], decoySendClicks: 0, baselineWrites: 0, evaluateKinds: [], browsers: [], locateCalls: 0, typeCalls: 0, refCleanups: 0, gotoCalls: 0 };
  const wrap = makeEl({ 'aria-hidden': 'true' }, 'display:none');
  const inp = makeEl({ type: 'file', accept: 'image/png', 'aria-label': '上传图片' }, 'opacity:0', () => wrap);
  const pdfInp = makeEl({ type: 'file', accept: 'application/pdf', 'aria-label': '上传 PDF' }, '', () => wrap);
  pdfInp.files = [{ name: 'USER_UNSENT.pdf', size: 12345 }];
  // An element carrying another run's upload token (pre-existing handle / stale tagged DOM element scenarios).
  const foreignEl = makeEl({}, 'opacity:0.5');
  if (cfg.staleTaggedElement) foreignEl.setAttribute('data-gemini-upload-token', 'other_run_token');
  const en = cfg.uiLang === 'en';
  const L = en
    ? { editor: 'Enter a prompt for Gemini', send: 'Send message', decoy: 'Search', domDecoy: 'Send feedback', snapDecoy: 'Send feedback' }
    : { editor: '为 Gemini 输入提示', send: '发送', decoy: '搜索', domDecoy: '发送反馈', snapDecoy: '发送反馈' };
  const editor = makePromptEditor(cfg.initialDraft || '', L.editor);
  const decoy = makePromptEditor('DECOY_EDIT', L.decoy);
  // Composer input area: the ancestor container holding the aria-labelled prompt editor and the tagged upload input.
  // Only a new blob: preview inside this area can prove the upload; elements marked __inArea count as descendants.
  const areaNoSem = !!cfg.areaNoSemantics;
  const uploadOutside = !!cfg.uploadOutsideArea;
  const areaClass = cfg.areaClass || 'composer';
  const composerArea = {
    nodeType: 1,
    parentElement: null,
    attrs: { class: areaClass },
    matches: (sel) => areaNoSem ? false : String(sel || '').includes(areaClass),
    querySelector: () => (cfg.areaContainsReply ? { tagName: 'MESSAGE-CONTENT' } : null),
    dispatchEvent: () => {},
    contains: (el) => !!el && (el === editor || el === decoy || (!uploadOutside && (el === inp || el === wrap || el === pdfInp)) || el === composerArea || el.__inArea === true),
  };
  pdfInp.parentElement = composerArea;
  editor.parentElement = composerArea;
  decoy.parentElement = composerArea;
  wrap.parentElement = composerArea;
  inp.parentElement = uploadOutside ? null : composerArea;
  const mkReplyNode = (tag) => ({ tagName: tag || 'MESSAGE-CONTENT', parentElement: null, matches: (sel) => /message-content|model-response|response-container|generated|data-message-author-role/.test(sel) });
  const oldReplyNode = mkReplyNode('MESSAGE-CONTENT');
  const replyNodes = [oldReplyNode];
  const imgs = [];
  const mkImg = (o) => {
    const attrs = {};
    return {
      isConnected: o.isConnected !== false,
      src: o.src || '',
      naturalWidth: o.w || 0,
      alt: o.alt || '',
      __inArea: !!o.inArea,
      parentElement: o.parentElement || null,
      attrs,
      getAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null; },
      setAttribute(k, v) { attrs[k] = String(v); },
      hasAttribute(k) { return Object.prototype.hasOwnProperty.call(attrs, k); },
      removeAttribute(k) { delete attrs[k]; },
      matches: (sel) => !!(o.inArea && /composer/.test(String(sel || '')) && o.parentElement) ? false : false,
      getBoundingClientRect: () => ({ width: o.rw || 256, height: o.rh || 256 }),
      closest: () => null,
    };
  };
  // An image element that already exists before the upload (for example an old reply image still waiting for its source)
  if (cfg.historyImgAtStart) imgs.push(mkImg({ isConnected: true, src: '', w: 0, alt: '', inArea: !!cfg.historyImgInArea }));
  if (cfg.existingAttachmentInArea) imgs.push(mkImg({ isConnected: true, src: 'blob:existing-attachment', w: 512, alt: '', inArea: true, parentElement: composerArea }));
  let snapCalls = 0;
  const stopBtn = { offsetParent: {}, innerText: '', getAttribute: (k) => (k === 'aria-label' ? (en ? 'Stop response' : '停止回答') : null) };
  let loc = {
    protocol: 'https:', hostname: cfg.originOkAtUnhide ? 'gemini.google.com' : 'example.com',
    origin: cfg.originOkAtUnhide ? 'https://gemini.google.com' : 'https://example.com',
    href: cfg.originOkAtUnhide ? 'https://gemini.google.com/image?token=SECRET#frag' : 'https://example.com/other?token=SECRET#frag',
    pathname: cfg.originOkAtUnhide ? '/image' : '/other',
  };
  const evilLoc = { protocol: 'https:', hostname: 'evil.example.com', origin: 'https://evil.example.com', href: 'https://evil.example.com/?token=SECRET#frag', pathname: '/' };
  const domDecoyLabel = cfg.domDecoyLabel || L.domDecoy;
  const decoySendBtn = domDecoyLabel ? {
    disabled: false, offsetParent: {},
    getAttribute: (k) => (k === 'aria-label' ? domDecoyLabel : null),
    innerText: domDecoyLabel,
    getBoundingClientRect: () => ({ width: 100, height: 40 }),
    click: () => { state.decoySendClicks += 1; },
  } : null;
  const sendBtnAttrs = { 'aria-label': L.send };
  const sendBtn = {
    disabled: false, offsetParent: {}, __inArea: true,
    getAttribute: (k) => (Object.prototype.hasOwnProperty.call(sendBtnAttrs, k) ? sendBtnAttrs[k] : null),
    setAttribute: (k, v) => { sendBtnAttrs[k] = String(v); },
    removeAttribute: (k) => { delete sendBtnAttrs[k]; },
    innerText: L.send,
    getBoundingClientRect: () => (cfg.sendBtnMissing && !state.sendExprDone ? { width: 0, height: 0 } : { width: 100, height: 40 }),
    click: () => {
      state.sendClicks += 1;
      state.sentTexts.push(editor.innerText);
      if (cfg.directClickChangesText) setEditorText(editor, cfg.directClickChangesText);
      else if (!cfg.directClickDoesNothing) setEditorText(editor, '');
      if (cfg.directClickRemovesEditor) editor.__removed = true;
      if (cfg.directClickAddsNewReplyImg) imgs.push(mkImg({ src: 'blob:new-reply-' + state.sendClicks, w: 1344, alt: '', parentElement: mkReplyNode('MODEL-RESPONSE') }));
      if (cfg.directClickAddsOldReplyImg) imgs.push(mkImg({ src: 'blob:old-reply-' + state.sendClicks, w: 1344, alt: '', parentElement: oldReplyNode }));
      if (cfg.directClickAddsUnrelatedImg) imgs.push(mkImg({ src: 'blob:unrelated-' + state.sendClicks, w: 1344, alt: '' }));
    },
  };
  const buttons = [];
  if (decoySendBtn) buttons.push(decoySendBtn);
  buttons.push(sendBtn);
  const win = {};
  if (cfg.preexistingHandle) {
    foreignEl.setAttribute('data-gemini-upload-token', 'other_run_token');
    win.__tmpUploadEls = [{ el: foreignEl, css: 'display:none', ah: 'true', al: 'old-aria', token: 'other_run_token', hadToken: null }];
  }
  if (cfg.priorTaskState) {
    win.__geminiGenId = 'prior_gen';
    win.__geminiCoverPng = 'data:image/png;base64,PRIOR';
    win.__geminiCoverGenId = 'prior_gen';
    win.__geminiBaseSrcs = new Set(['blob:prior-src']);
    win.__geminiBaseImgs = new Set();
    win.__geminiBaseResponses = new Set();
  }
  const cards = [];
  let previewKeepCard = null;
  let previewExtraImg = null;
  const mkDocCard = (label, containsFn) => ({ isConnected: true, __inArea: true, parentElement: composerArea, attrs: { class: 'attachment-card', 'aria-label': label }, getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }, setAttribute(k, v) { this.attrs[k] = String(v); }, hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k); }, removeAttribute(k) { delete this.attrs[k]; }, matches: (sel) => /button|role/.test(String(sel || '')), contains: containsFn || (() => false), getBoundingClientRect: () => ({ width: 120, height: 40 }), closest: () => null });
  if (cfg.clickableDocCardAtStart) cards.push(mkDocCard('report.pdf'));
  const dropUploadedPreview = () => { for (const im of imgs) { if (im.src && im.src.indexOf('blob:uploaded-ref-thumb') === 0) im.isConnected = false; } };
  const fakeDoc = {
    querySelectorAll: (sel) => {
      if (sel === 'input[type=file]') return [inp].concat(cfg.existingPdfAttachment ? [pdfInp] : []).concat(state.extraFileInputs || []);
      if (String(sel).indexOf('data-test-id*="attachment"') !== -1) return cards;
      if (sel === 'img') return imgs;
      if (sel === 'button') return (cfg.stopButtonAtStart || (cfg.stopButtonPresent && state.sendExprDone)) ? [stopBtn] : [];
      if (sel === 'button, [role=button]') return buttons;
      if (sel === '[contenteditable="true"],[role="textbox"]') {
        if (cfg.editorMissing) return [decoy];
        if (editor.__removed) return [];
        return cfg.decoyVisibleFirst ? [decoy, editor] : [editor];
      }
      if (sel.indexOf('message-content') === 0) return replyNodes;
      if (sel.indexOf('form, [class*="composer"]') === 0 || sel.indexOf('form, [role="form"]') === 0) return [composerArea];
      return [];
    },
    querySelector: (sel) => {
      if (sel === '[data-gemini-upload-token]') {
        for (const el of [inp, wrap, foreignEl]) { try { if (el && typeof el.hasAttribute === 'function' && el.hasAttribute('data-gemini-upload-token')) return el; } catch (e) {} }
        return null;
      }
      const m = sel.match(/data-gemini-upload-token="([^"]+)"/);
      if (m) return (inp.isConnected && inp.getAttribute('data-gemini-upload-token') === m[1]) ? inp : null;
      return null;
    },
    execCommand: (cmd, _sel, val) => {
      if (cmd === 'insertText') {
        if (cfg.insertFails) return false;
        // Measured on gemini.google.com: insertText turns each newline into its own block, so innerText joins the
        // lines with a doubled newline while textContent drops the newlines entirely.
        editor.innerText = String(val).replace(/\n/g, '\n\n');
        editor.textContent = String(val).replace(/\n/g, '');
        editor.value = editor.innerText;
        return true;
      }
      return cmd === 'selectAll' ? true : false;
    },
    body: { dispatchEvent: () => {} },
    documentElement: {},
  };
  if (cfg.areaIsBody) fakeDoc.body = composerArea;
  if (cfg.areaIsHtml) fakeDoc.documentElement = composerArea;
  const badReceipt = !!(cfg.attachErrorDefinite || cfg.attachErrorTimeout || cfg.attachErrorEmpty || cfg.attachErrorMixed || cfg.attachOutputUnconfirmed || cfg.attachOutputEmpty || cfg.attachOutputNoHeader || cfg.attachOutputWrongPath || cfg.attachOutputHeadUnconfirmed);
  const tools = {
    bash: async (a) => {
      const cmd = String(a && a.command || '');
      if (cmd.indexOf('mcp-runtime-names.json') !== -1) {
        state.registryCalls = (state.registryCalls || 0) + 1;
        if (cfg.registryUnreadable) return { isError: false, output: JSON.stringify({ ok: false, reason: 'registry_unreadable', activeDataDir: '/nonexistent/home/.minimax', registryPath: '/nonexistent/home/.minimax/mcp-runtime-names.json' }) + '\n', data: { exitCode: 0 } };
        const segs = JSON.parse(cfg.officialSegmentsJson || '["mcode-browser"]');
        return { isError: false, output: JSON.stringify({ ok: true, reason: 'ok', activeDataDir: '/tmp/reg-active-data-dir', registryPath: '/tmp/reg-active-data-dir/mcp-runtime-names.json', segments: segs, skillDirOk: true, skillDirReal: '/tmp/reg-skill-dir', skillDirIsDir: true }) + '\n', data: { exitCode: 0 } };
      }
      if (cmd.indexOf('shutil.rmtree(rd)') !== -1) {
        state.refCleanups += 1;
        if (cfg.refCleanupFail) return { isError: false, output: JSON.stringify({ ok: false, reason: 'cleanup_error' }) + String.fromCharCode(10) + 'SECRET_CLEANUP_RAW_OUTPUT', data: { exitCode: 0 } };
        return { isError: false, output: JSON.stringify({ ok: true, removed: true }) + String.fromCharCode(10), data: { exitCode: 0 } };
      }
      if (cmd.indexOf('snapshot_recheck') !== -1) {
        state.recheckCalls = (state.recheckCalls || 0) + 1;
        if (cfg.refSnapshotChanged) return { isError: false, output: JSON.stringify({ ok: false, reason: 'changed' }) + String.fromCharCode(10), data: { exitCode: 0 } };
        return { isError: false, output: JSON.stringify({ ok: true, size: refSize, sha256: refSha }) + String.fromCharCode(10), data: { exitCode: 0 } };
      }
      state.bashCalls = (state.bashCalls || []);
      state.bashCalls.push(cmd);
      const rf = (reason) => JSON.stringify({ ok: false, reason: reason }) + '\n';
      const rok = (rp) => JSON.stringify({ ok: true, reason: 'ok', realPath: rp, snapshotDir: '/tmp/gemini_ref_mock', snapshotToken: 'regtok', sourceRealPath: rp, size: refSize, sha256: refSha }) + '\n';
      if (cfg.refVerifyMode === 'py3_no_pillow' && cmd.indexOf('python3 ') === 0) return { isError: false, output: rf('no_pillow'), data: { exitCode: 4 } };
      if (cfg.refVerifyMode === 'both_no_pillow') return { isError: false, output: rf('no_pillow'), data: { exitCode: 4 } };
      if (cfg.refVerifyMode === 'symlink') return { isError: false, output: rf('symlink'), data: { exitCode: 3 } };
      if (cfg.refVerifyMode === 'missing_file') return { isError: false, output: rf('missing'), data: { exitCode: 6 } };
      if (cfg.refVerifyMode === 'bad_path_nl') return { isError: false, output: rf('bad_path'), data: { exitCode: 7 } };
      if (cfg.refVerifyMode === 'traceback_keyword') return { isError: false, output: 'Traceback (most recent call last):\n  File "/tmp/symlink_missing_dir/x.py", line 9, in <module>\nFileNotFoundError: [Errno 2] No such file or directory\n', data: { exitCode: 1 } };
      if (cfg.refVerifyMode === 'ok_no_realpath') return { isError: false, output: '{"ok":true}\n', data: { exitCode: 0 } };
      if (cfg.refVerifyMode === 'snapshot_invalid_with_dir') return { isError: false, output: JSON.stringify({ ok: true, snapshotDir: '/tmp/gemini_ref_mock', snapshotToken: 'regtok' }) + String.fromCharCode(10), data: { exitCode: 0 } };
      if (cfg.refVerifyMode === 'snapshot_failed_left') return { isError: false, output: JSON.stringify({ ok: false, reason: 'snapshot_failed', snapshotCleanupFailed: true, snapshotDir: '/tmp/gemini_ref_left', snapshotToken: 'regtok' }) + String.fromCharCode(10), data: { exitCode: 8 } };
      if (cfg.refVerifyMode === 'snapshot_failed_clean') return { isError: false, output: JSON.stringify({ ok: false, reason: 'snapshot_failed', snapshotCleanupFailed: false, snapshotDir: '', snapshotToken: '' }) + String.fromCharCode(10), data: { exitCode: 8 } };
      if (cfg.refVerifyMode === 'no_exit_code') return { isError: false, output: JSON.stringify({ ok: true, reason: 'ok', realPath: cfg.refVerifyRealPath || refImagePath, snapshotDir: '/tmp/gemini_ref_mock', snapshotToken: 'regtok' }) + String.fromCharCode(10), data: {} };
      if (cfg.refVerifyMode === 'declined') return { isError: true, output: 'The user declined' };
      if (cfg.refVerifyMode === 'background') return { isError: false, output: '', data: { status: 'background', taskId: 'bg-ref-1' } };
      if (cfg.refVerifyTruncatedNotice) return { isError: false, output: '{"ok": true, "reason": "ok", "realPath": "/tmp/trunca' + String.fromCharCode(10) + 'ℹ️ JS alert auto-accepted: "v1"' + String.fromCharCode(10), data: { exitCode: 0 } };
      const verifyOut = rok(cfg.refVerifyRealPath || refImagePath);
      if (cfg.refVerifyNotice) return { isError: false, output: verifyOut + 'ℹ️ JS alert auto-accepted: "v1"' + String.fromCharCode(10) + 'ℹ️ JS alert auto-accepted: "v2"' + String.fromCharCode(10), data: { exitCode: 0 } };
      return { isError: false, output: verifyOut, data: { exitCode: 0 } };
    },
    'mcp__mcode-browser__goto': async (a) => {
      state.gotoCalls += 1;
      state.browsers.push(a && a.browser);
      return { isError: false, output: 'navigated' };
    },
    'mcp__mcode-browser__evaluate': async (args) => {
      const ex = args.expression || '';
      state.browsers.push(args.browser);
      if (cfg.tabTerminalError && ex.includes('hasGenId')) return { isError: true, output: cfg.tabTerminalError };
      const isSleep = ex.startsWith('new Promise(r => setTimeout');
      const isRestore = ex.includes('const els = window.__tmpUploadEls') || ex.includes('window.__tmpUploadEls || []');
      const isUnhide = ex.includes('window.__preUploadSrcs = new Set');
      const isPreAttach = ex.includes('hasTaggedInput');
      const isThumb = ex.includes('setInterval');
      const isWrite = ex.includes("execCommand('insertText'");
      const isPrepare = ex.includes('__geminiBaseSrcs = new Set');
      const isSend = ex.includes('sendBtn.click()');
      const isVerify = ex.includes('newReplyImage');
      const isRecheck = ex.includes('newSincePre');
      const isPost = ex.includes('JSON.stringify({ ok: location.protocol');
      const isBaseline = ex.includes('window.__geminiBaseSrcs instanceof Set') && !isVerify;
      let kind = 'other';
      if (isSleep) kind = 'sleep';
      else if (isRestore) kind = 'restore';
      else if (isUnhide) kind = 'unhide';
      else if (isPreAttach) kind = 'preattach';
      else if (isThumb) kind = 'thumb';
      else if (isWrite) kind = 'write';
      else if (isPrepare) kind = 'prepare';
      else if (isSend) kind = 'send';
      else if (isVerify) kind = 'verify';
      else if (isRecheck) { state.rechecks = (state.rechecks || 0) + 1; kind = state.rechecks >= 2 ? 'recheck2' : 'recheck'; }
      else if (isPost) kind = 'post';
      else if (isBaseline) kind = 'baseline';
      state.evaluateKinds.push(kind);
      if (cfg.thumbThrows && isThumb) throw new Error('SECRET_THUMB_THROW raw bridge error');
      if (isSleep) return { isError: false, output: 'true' };
      if (isWrite && cfg.writeToolError) return { isError: true, output: 'simulated write expression transport error' };
      if (isWrite && cfg.evalThrowsOnWrite) throw new Error('simulated bridge crash on write expression');
      if (isBaseline) {
        if (cfg.preSaveFails) return { isError: true, output: 'simulated baseline pre-save failure' };
        state.baselineWrites += 1;
      }
      if (isPrepare) state.baselineWrites += 1;
      if (cfg.prepareFails && isPrepare) return { isError: true, output: 'simulated prepare evaluate failure' };
      if (cfg.prepareRefused && isPrepare) return { isError: true, output: 'Permission denied: prepare call refused by the browser bridge' };
      if (cfg.revertBeforeSend && isSend) setEditorText(editor, 'STALE_EDIT_RIGHT_BEFORE_SEND');
      if (cfg.genIdDriftBeforeSend && isSend) win.__geminiGenId = 'other_run_gen';
      if (cfg.previewLostBeforeSend && isSend) dropUploadedPreview();
      if (cfg.previewReplacedBeforePrepare && isPrepare) {
        for (const im of imgs) { if (im.src && im.src.indexOf('blob:uploaded-ref-thumb') === 0) im.isConnected = false; }
        imgs.push(mkImg({ src: 'blob:replaced-ref-preview', w: 512, alt: '预览图', inArea: true, parentElement: composerArea }));
      }
      if (cfg.extraAttachmentBeforePrepare && isPrepare) {
        imgs.push(mkImg({ src: 'blob:extra-before-prepare', w: 512, alt: '', inArea: true, parentElement: composerArea }));
      }
      if (cfg.extraPdfBeforeSend && isPrepare) {
        const p = makeEl({ type: 'file', accept: 'application/pdf' }, '', () => composerArea);
        p.__inArea = true;
        p.files = [{ name: 'ADDED_BEFORE_SEND.pdf', size: 4321 }];
        state.extraFileInputs = [p];
      }
      if (cfg.smallExtraBeforeSend && isPrepare) {
        imgs.push(mkImg({ src: 'blob:small-extra-before-send', w: 40, rh: 40, alt: '', inArea: true, parentElement: composerArea }));
      }
      if (cfg.extraAttachmentBeforeSend && isSend) {
        imgs.push(mkImg({ src: 'blob:extra-before-send', w: 512, alt: '', inArea: true, parentElement: composerArea }));
      }
      if (isRecheck) {
        if (cfg.driftAtPreClickRecheck && state.rechecks >= 2) setEditorText(editor, 'DRIFTED_EDIT_BEFORE_CLICK');
        if (cfg.driftBeforeFallback) setEditorText(editor, 'DRIFTED_EDIT_BEFORE_FALLBACK');
        if (cfg.newImageBeforeFallback) imgs.push({ src: 'blob:new-edit-before-fallback', alt: '', naturalWidth: 1344, getBoundingClientRect: () => ({ width: 300, height: 200 }) });
        if (cfg.genIdDriftBeforeFallback && state.rechecks === 1) win.__geminiGenId = 'other_run_gen';
        if (cfg.previewLostBeforeFallback) dropUploadedPreview();
      }
      if (isPreAttach) {
        // Historical images that lazy-load after the upload began: an OLD element whose src arrives late, or a NEW node inside an old reply.
        if (cfg.lazyHistoryElementSrc && imgs.length) { imgs[0].src = 'blob:lazy-history-element'; imgs[0].naturalWidth = 1024; }
        if (cfg.lazyHistoryNewNode) imgs.push(mkImg({ src: 'blob:lazy-history-node', w: 1024, alt: 'AI generated', parentElement: oldReplyNode }));
      }
      if (isRestore && cfg.foreignHandleAtRestore && !state.__foreignSwapped) {
        state.__foreignSwapped = true;
        foreignEl.setAttribute('data-gemini-upload-token', 'other_run_token');
        win.__tmpUploadEls = [{ el: foreignEl, css: 'display:none', ah: 'true', al: 'old-aria', token: 'other_run_token', hadToken: null }];
      }
      if (isRestore && cfg.restoreThrows) throw new Error('SECRET_RESTORE_THROW raw bridge error');
      if (isRestore && cfg.restoreToolError) return { isError: true, output: 'simulated restore tool error SECRET_RESTORE_RAW' };
      if (isRestore && cfg.restoreDeclined) return { isError: true, output: 'The user declined browser action: restore the upload control' };
      if (isPrepare && cfg.extraClickableCardBeforeSend) cards.push(mkDocCard('extra.pdf'));
      if (cfg.secondImgInKeepCardAfterConfirm && isPrepare && !previewExtraImg) {
        previewExtraImg = mkImg({ src: 'blob:extra-in-card-after-confirm', w: 512, alt: '', inArea: true, parentElement: previewKeepCard });
        previewExtraImg.setAttribute('class', 'thumb');
        imgs.push(previewExtraImg);
      }
      if (isSend) state.refCleanupsAtSend = state.refCleanups;
      const r = await runPageExpr(ex, win, fakeDoc, loc);
      if (isSend) state.sendExprDone = true;
      try {
        if (r && typeof r === 'object' && typeof r.tag === 'string' && r.tag.indexOf('gemini-send-target-') === 0) { state.sendTagByTab = state.sendTagByTab || {}; state.sendTagByTab[args.tabId] = r.tag; }
        if (ex.includes('data-gemini-send-tag') && ex.includes("b.removeAttribute('data-gemini-send-tag')")) { if (state.sendTagByTab) delete state.sendTagByTab[args.tabId]; }
      } catch (e) {}
      if (cfg.navigateAfter === kind) loc = evilLoc;
      if (isSend && cfg.sendReceiptLost) return { isError: true, output: 'simulated transport error after the in-page click already ran' };
      if (isSend && cfg.incompleteReceipt) return { isError: false, output: JSON.stringify(cfg.incompleteReceipt) };
      if (cfg.terminalOnKind && cfg.terminalOnKind[kind]) return { isError: cfg.terminalIsError !== false, output: cfg.terminalOnKind[kind] };
      if (cfg.successDialogKind === kind) return { isError: false, output: '⚠️ JS_DIALOG (confirm) is open on the page: "SECRET_DIALOG_EDIT".' + String.fromCharCode(10) + 'The page is frozen until it is answered. Call handle_dialog(tabId, accept=true|false).' + String.fromCharCode(10) + (typeof r === 'string' ? r : JSON.stringify(r)) };
      return { isError: false, output: typeof r === 'string' ? r : JSON.stringify(r) };
    },
    'mcp__mcode-browser__snapshot': async (a) => {
      snapCalls += 1;
      state.browsers.push(a.browser);
      if (snapCalls === 1) {
        if (cfg.navigatesBeforeAttach) loc = { protocol: 'https:', hostname: 'evil.example.com', origin: 'https://evil.example.com', href: 'https://evil.example.com/?token=SECRET#frag', pathname: '/' };
        if (cfg.dropsTokenBeforeAttach) inp.removeAttribute('data-gemini-upload-token');
      }
      // The real snapshot tool lists interactive elements (file inputs and buttons) under filter "interactive" and only
      // adds visible text under filter "all"; both snapshot calls of the edit flow use "interactive", so the mock returns
      // the file-input lines for every call and appends the send-button line whenever the scenario provides one.
      const fileLines = '[e99] file "upload-decoy" (no file)\n[e42] file "' + inp.getAttribute('aria-label') + '" (no file)';
      if (cfg.hasSnapshotSendBtn) {
        return { isError: false, output: fileLines + '\n' + (cfg.snapDecoyLine || ('[e10] button "' + L.snapDecoy + '"')) + '\n[e77] button "' + ((state.sendTagByTab && state.sendTagByTab[a.tabId]) || cfg.snapshotSendLabel || L.send) + '"' };
      }
      return { isError: false, output: fileLines };
    },
    'mcp__mcode-browser__attach_files': async (args) => {
      state.browsers.push(args.browser);
      state.attachCalls.push(args);
      const n = state.attachCalls.length;
      if (cfg.attachRejects) throw new Error('socket hang up during attach_files');
      const willFail = cfg.attachRejects || cfg.attachErrorDefinite || cfg.attachErrorTimeout || cfg.attachErrorEmpty || cfg.attachErrorMixed || cfg.attachOutputUnconfirmed || cfg.attachOutputEmpty || cfg.attachOutputNoHeader || cfg.attachOutputWrongPath || cfg.attachOutputHeadUnconfirmed || (cfg.attachOutputCustom && !cfg.attachCustomProducesThumb) || cfg.attachErrorPathWords || cfg.attachErrorDataLineWord || cfg.attachErrorDisabled || cfg.attachStaleOfficial;
      if (!cfg.attachProducesNoThumb && !willFail) {
        const __pv = mkImg({ src: cfg.httpsPreview ? 'https://lh3.googleusercontent.com/not-a-blob-thumb.png' : ('blob:uploaded-ref-thumb-' + n), w: 512, alt: '预览图', inArea: true, parentElement: composerArea });
        imgs.push(__pv);
        const mkCardEl = (cls, par, containsFn) => ({ isConnected: true, __inArea: true, parentElement: par, attrs: { class: cls }, getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }, setAttribute(k, v) { this.attrs[k] = String(v); }, hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k); }, removeAttribute(k) { delete this.attrs[k]; }, matches: () => false, contains: containsFn || (() => false), getBoundingClientRect: () => ({ width: 120, height: 40 }), closest: () => null });
        if (cfg.previewCardShape) {
          const card = mkCardEl('attachment-card', composerArea, (x) => x === __pv);
          cards.push(card);
          cards.push(mkCardEl('attachment-name', card));
          if (cfg.previewCardShape === 'withRemove') cards.push(mkCardEl('file-chip-remove', card));
        }
        if (cfg.previewCardNestedThumb) {
          const card = mkCardEl('attachment-card', composerArea, (x) => x === __pv);
          const thumb = mkCardEl('attachment-thumb', card, (x) => x === card || x === thumb || x === __pv);
          thumb.querySelector = (sel) => (/img|input\[type=file\]/.test(String(sel || '')) ? { tagName: 'IMG' } : null);
          card.contains = (x) => x === card || x === thumb || x === __pv;
          __pv.parentElement = card;
          cards.push(card, thumb);
        }
        if (cfg.outerTextDocCardBesidePreview) {
          // P1: a pure-text document card (no img / file input) beside the confirmed image preview inside the SAME outer
          // container must still count as an unapproved extra attachment unit.
          const outer = mkCardEl('attachment-list', composerArea, null);
          const innerCard = mkCardEl('attachment-card', outer, (x) => x === __pv);
          const textCard = mkCardEl('attachment-card file-card', outer, () => false);
          textCard.setAttribute('aria-label', 'notes.txt');
          textCard.innerText = 'notes.txt';
          outer.contains = (x) => x === outer || x === innerCard || x === textCard || x === __pv;
          __pv.parentElement = innerCard;
          cards.push(outer, innerCard, textCard);
        }
        if (cfg.keepCardTextExt) {
          const outer = mkCardEl('attachment-card', composerArea, null);
          const labelEl = mkCardEl('attachment-file attachment-ext', outer, () => false);
          labelEl.setAttribute('aria-label', cfg.keepCardTextExt);
          labelEl.innerText = cfg.keepCardTextExt;
          const innerCard = mkCardEl('attachment-card', outer, (x) => x === __pv || x === labelEl);
          outer.contains = (x) => x === outer || x === innerCard || x === labelEl || x === __pv;
          __pv.parentElement = innerCard;
          cards.push(outer, innerCard, labelEl);
        }
        if (cfg.secondImgInKeepCardAfterConfirm) {
          const card = mkCardEl('attachment-card', composerArea, (x) => x === __pv || (previewExtraImg && x === previewExtraImg));
          __pv.parentElement = card;
          cards.push(card);
          previewKeepCard = card;
        }
        if (cfg.outerSiblingCard) {
          const outer = mkCardEl('attachment-list', composerArea, null);
          const innerCard = mkCardEl('attachment-card', outer, (x) => x === __pv);
          const sib = mkCardEl('attachment-card', outer, () => false);
          outer.contains = (x) => x === outer || x === innerCard || x === sib || x === __pv;
          __pv.parentElement = innerCard;
          cards.push(outer, innerCard, sib);
        }
        if (cfg.outerSiblingCardDirect) {
          const outer = mkCardEl('attachment-list', composerArea, null);
          const sib = mkCardEl('attachment-card', outer, () => false);
          sib.querySelector = (sel) => (/img|input\[type=file\]/.test(String(sel || '')) ? { tagName: 'IMG' } : null);
          outer.contains = (x) => x === outer || x === sib || x === __pv;
          __pv.parentElement = outer;
          cards.push(outer, sib);
        }
      }
      if (cfg.attachPushesOldReplyLazy) imgs.push(mkImg({ src: 'blob:old-reply-lazy-' + n, w: 1024, alt: '', inArea: true, parentElement: oldReplyNode }));
      if (cfg.attachPushesUserMsgLazy) imgs.push(mkImg({ src: 'blob:user-msg-lazy-' + n, w: 1024, alt: '' }));
      if (cfg.attachPushesOutsideBlob) imgs.push(mkImg({ src: 'blob:outside-blob-' + n, w: 1024, alt: '' }));
      if (cfg.attachErrorMixed) return { isError: true, output: 'attach_files timed out: element e42 not found' };
      if (cfg.attachOutputHeadUnconfirmed) return { isError: false, output: 'Attached 1 file(s) to e42:\n- ' + refImagePath + '\n(upload unconfirmed)' };
      if (cfg.attachErrorPathWords) return { isError: true, output: 'Element e42 not found for ' + refImagePath };
      if (cfg.attachErrorDataLineWord) return { isError: true, output: 'upload failed:' + String.fromCharCode(10) + '- /tmp/not found cover.png' };
      if (cfg.attachErrorDisabled) return { isError: true, output: 'File input for e42 (upload) is disabled.' };
      if (cfg.attachStaleOfficial) return { isError: true, output: 'Ref e42 is stale or unknown (the page changed). Call snapshot again.' };
      if (cfg.attachOutputCustom) return { isError: false, output: cfg.attachOutputCustom };
      if (cfg.attachErrorCustom) return { isError: true, output: cfg.attachErrorCustom };
      if (cfg.attachErrorDefinite) return { isError: true, output: 'Element e42 (file input) is not an <input type="file"> and has no associated file input.' };
      if (cfg.attachErrorTimeout) return { isError: true, output: 'attach_files timed out; upload outcome unconfirmed' };
      if (cfg.attachErrorEmpty) return { isError: true, output: '' };
      if (cfg.attachOutputUnconfirmed) return { isError: false, output: 'Page navigated while committing 1 file(s) to e42 (commit receipt unavailable - upload outcome unconfirmed):\n- ' + refImagePath + '\nInspect the current page state with snapshot before deciding whether to retry.' };
      if (cfg.attachOutputEmpty) return { isError: false, output: '' };
      if (cfg.attachOutputNoHeader) return { isError: false, output: 'attached' };
      if (cfg.attachOutputWrongPath) return { isError: false, output: 'Attached 1 file(s) to e42:\n- /tmp/other.png\nsettled' };
      return { isError: false, output: 'Attached 1 file(s) to e42:\n- ' + ((args && args.paths && args.paths[0]) || refImagePath) + '\nsettled' };
    },
    'mcp__mcode-browser__locate': async () => { state.locateCalls += 1; return { isError: false, output: '[e5] textbox' }; },
    'mcp__mcode-browser__type': async () => { state.typeCalls += 1; return { isError: false, output: 'typed' }; },
    'mcp__mcode-browser__click': async (a) => {
      state.clicks += 1;
      state.clickRefs.push(a && a.ref);
      state.browsers.push(a.browser);
      if (cfg.clickFails) return { isError: true, output: 'simulated click transport error after the click was dispatched' };
      // A real click on the send button consumes the prompt; the post-click verification relies on that.
      if (a && a.ref === 'e77' && !cfg.clickDoesNothing) { state.refCleanupsAtClick = state.refCleanups; state.sendClicks += 1; state.sentTexts.push(editor.innerText); setEditorText(editor, cfg.clickChangesText || ''); if (cfg.directClickRemovesEditor) editor.__removed = true; }
      return { isError: false, output: 'clicked' };
    },
  };
  const __rawRunner = new AsyncFunction('inputs', 'tools', code);
const runner = (inputs, tools) => __rawRunner(inputs && inputs.skillDir !== undefined ? inputs : Object.assign({ skillDir: '/tmp/reg-skill-dir' }, inputs), tools);
  const inputs = { tabId: 777, refImagePath, prompt: '只改数字 1 为 2', browser: 'chrome', skillDir: '/tmp/reg-skill-dir' };
  if (cfg.sendConfirmed !== false) inputs.sendConfirmed = true;
  if (cfg.tabId !== undefined) inputs.tabId = cfg.tabId;
  const result = await runner(inputs, tools);
  const domAfter = {
    inpAria: inp.getAttribute('aria-label'),
    inpHasToken: inp.hasAttribute('data-gemini-upload-token'),
    inpCss: inp.style.cssText,
    wrapAh: wrap.getAttribute('aria-hidden'),
    wrapCss: wrap.style.cssText,
  };
  return { result, state, domAfter, editorText: editor.innerText, decoyText: decoy.innerText, winHasBase: !!(win.__geminiBaseSrcs instanceof Set), winHasBaseResponses: !!(win.__geminiBaseResponses instanceof Set), winGenId: win.__geminiGenId || null, winCoverGenId: win.__geminiCoverGenId || null, winCoverPng: win.__geminiCoverPng || null, winBaseSize: (win.__geminiBaseSrcs instanceof Set) ? win.__geminiBaseSrcs.size : null, winHasTmpUploadEls: Array.isArray(win.__tmpUploadEls), foreignAfter: { token: foreignEl.getAttribute('data-gemini-upload-token'), css: foreignEl.style.cssText, aria: foreignEl.getAttribute('aria-label') }, foreignHandleKept: Array.isArray(win.__tmpUploadEls) && win.__tmpUploadEls.length === 1 && !!win.__tmpUploadEls[0] && win.__tmpUploadEls[0].token === 'other_run_token' };
}
(async () => {
  const NL = String.fromCharCode(10);
  const OFF = String.fromCharCode(0x2139, 0xfe0f) + ' JS alert auto-accepted: ';
  const OK_RECEIPT = 'Attached 1 file(s) to e42:' + NL + '- /tmp/fake ref.png' + NL + 'settled';
  console.log(JSON.stringify({
    noConfirm: await runScenario({ originOkAtUnhide: true, sendConfirmed: false }),
    invalidTabId: await runScenario({ originOkAtUnhide: true, tabId: 'abc' }),
    nonGemini: await runScenario({ originOkAtUnhide: false }),
    navigatedBeforeAttach: await runScenario({ originOkAtUnhide: true, navigatesBeforeAttach: true }),
    missingTaggedInput: await runScenario({ originOkAtUnhide: true, dropsTokenBeforeAttach: true }),
    attachErrorDefinite: await runScenario({ originOkAtUnhide: true, attachErrorDefinite: true }),
    attachErrorTimeout: await runScenario({ originOkAtUnhide: true, attachErrorTimeout: true }),
    attachErrorEmpty: await runScenario({ originOkAtUnhide: true, attachErrorEmpty: true }),
    attachOutputUnconfirmed: await runScenario({ originOkAtUnhide: true, attachOutputUnconfirmed: true }),
    attachOutputEmpty: await runScenario({ originOkAtUnhide: true, attachOutputEmpty: true }),
    attachOutputNoHeader: await runScenario({ originOkAtUnhide: true, attachOutputNoHeader: true }),
    attachOutputWrongPath: await runScenario({ originOkAtUnhide: true, attachOutputWrongPath: true }),
    attachErrorMixedWording: await runScenario({ originOkAtUnhide: true, attachErrorMixed: true }),
    attachOutputHeadUnconfirmed: await runScenario({ originOkAtUnhide: true, attachOutputHeadUnconfirmed: true }),
    attachThrows: await runScenario({ originOkAtUnhide: true, attachRejects: true }),
    attachStaleOfficial: await runScenario({ originOkAtUnhide: true, attachStaleOfficial: true }),
    attachOfficialNoticeBenign: await runScenario({ originOkAtUnhide: true, attachCustomProducesThumb: true, attachOutputCustom: OK_RECEIPT + NL + OFF + JSON.stringify('upload completed') + NL + OFF + JSON.stringify('second notice') }),
    attachOfficialNoticeClosedOnly: await runScenario({ originOkAtUnhide: true, attachCustomProducesThumb: true, attachOutputCustom: OK_RECEIPT + NL + OFF + JSON.stringify('dialog closed') + NL + OFF + JSON.stringify('operation timed out') }),
    attachOfficialNoticeFlagWord: await runScenario({ originOkAtUnhide: true, attachCustomProducesThumb: true, attachOutputCustom: OK_RECEIPT + NL + OFF + JSON.stringify('dialog closed: upload unconfirmed') }),
    attachErrorRefusalOfficialNotice: await runScenario({ originOkAtUnhide: true, attachErrorCustom: 'Element e42 (file input) is not an <input type="file"> and has no associated file input.' + NL + OFF + JSON.stringify('dialog closed') + NL + OFF + JSON.stringify('operation timed out') }),
    attachOfficialNoticeNotStripped: await runScenario({ originOkAtUnhide: true, attachOutputCustom: OK_RECEIPT + NL + 'upload unconfirmed (not an official notice)' }),
    attachMalformedOfficialNotice: await runScenario({ originOkAtUnhide: true, attachOutputCustom: OK_RECEIPT + NL + OFF + 'upload unconfirmed' }),
    thumbThrows: await runScenario({ originOkAtUnhide: true, thumbThrows: true }),
    uncRefPath: await runScenario({ originOkAtUnhide: true, refImagePath: '\\\\server\\share\\ref image.png', refVerifyRealPath: '\\\\server\\share\\ref image.png' }),
    happyPath: await runScenario({ originOkAtUnhide: true }),
    writeFails: await runScenario({ originOkAtUnhide: true, insertFails: true }),
    writeFailsPreSaveFails: await runScenario({ originOkAtUnhide: true, insertFails: true, preSaveFails: true }),
    editorMissing: await runScenario({ originOkAtUnhide: true, editorMissing: true }),
    prepareFails: await runScenario({ originOkAtUnhide: true, prepareFails: true }),
    revertBeforeSend: await runScenario({ originOkAtUnhide: true, revertBeforeSend: true }),
    sendReceiptLost: await runScenario({ originOkAtUnhide: true, sendReceiptLost: true }),
    sendReceiptEmpty: await runScenario({ originOkAtUnhide: true, incompleteReceipt: {} }),
    sendReceiptNoSent: await runScenario({ originOkAtUnhide: true, incompleteReceipt: { ok: true, promptReady: true, origin: 'https://gemini.google.com' } }),
    sendReceiptSentNotBool: await runScenario({ originOkAtUnhide: true, incompleteReceipt: { ok: true, sent: 'yes', promptReady: true, origin: 'https://gemini.google.com' } }),
    directClickDoesNothing: await runScenario({ originOkAtUnhide: true, directClickDoesNothing: true }),
    directClickUnrelatedImg: await runScenario({ originOkAtUnhide: true, directClickDoesNothing: true, directClickAddsUnrelatedImg: true }),
    directClickOldReplyImg: await runScenario({ originOkAtUnhide: true, directClickDoesNothing: true, directClickAddsOldReplyImg: true }),
    directClickNewReplyImg: await runScenario({ originOkAtUnhide: true, directClickDoesNothing: true, directClickAddsNewReplyImg: true }),
    directClickGenIdChanged: await runScenario({ originOkAtUnhide: true, genIdDriftBeforeSend: true }),
    directClickRemovesEditor: await runScenario({ originOkAtUnhide: true, directClickRemovesEditor: true }),
    previewLostBeforeSend: await runScenario({ originOkAtUnhide: true, previewLostBeforeSend: true }),
    previewLostBeforeFallback: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, previewLostBeforeSend: true }),
    fallbackClickDoesNothing: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, clickDoesNothing: true }),
    fallbackWorks: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true }),
    fallbackZhSendMessage: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, snapshotSendLabel: '发送消息' }),
    fallbackClickFails: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, clickFails: true }),
    fallbackGenerating: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, stopButtonPresent: true }),
    fallbackDrifted: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, driftBeforeFallback: true }),
    fallbackDriftedAtPreClick: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, driftAtPreClickRecheck: true }),
    fallbackNewImage: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, newImageBeforeFallback: true }),
    fallbackGenIdChanged: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, genIdDriftBeforeSend: true }),
    decoyFirst: await runScenario({ originOkAtUnhide: true, decoyVisibleFirst: true }),
    enHappyPath: await runScenario({ originOkAtUnhide: true, uiLang: 'en' }),
    enSnapshotFallback: await runScenario({ originOkAtUnhide: true, uiLang: 'en', sendBtnMissing: true, hasSnapshotSendBtn: true }),
    enSnapshotDoubleSpace: await runScenario({ originOkAtUnhide: true, uiLang: 'en', sendBtnMissing: true, hasSnapshotSendBtn: true, snapshotSendLabel: 'Send  message' }),
    enDomDecoyLooksLikeSend: await runScenario({ originOkAtUnhide: true, uiLang: 'en', domDecoyLabel: 'Send message feedback' }),
    enSnapDecoyLooksLikeSend: await runScenario({ originOkAtUnhide: true, uiLang: 'en', sendBtnMissing: true, hasSnapshotSendBtn: true, snapDecoyLine: '[e10] button "Send message" (Send feedback)' }),
    // only a NEW blob: image inside the composer input area and outside every model-reply container proves the upload
    thumbLazyHistoryElement: await runScenario({ originOkAtUnhide: true, attachProducesNoThumb: true, historyImgAtStart: true, lazyHistoryElementSrc: true }),
    thumbLazyHistoryNewNode: await runScenario({ originOkAtUnhide: true, attachProducesNoThumb: true, lazyHistoryNewNode: true }),
    thumbLazyReplyModelResponse: await runScenario({ originOkAtUnhide: true, attachProducesNoThumb: true, attachPushesOldReplyLazy: true }),
    thumbLazyHistoryUserMsg: await runScenario({ originOkAtUnhide: true, attachProducesNoThumb: true, attachPushesUserMsgLazy: true }),
    thumbOldElementInAreaLateSrc: await runScenario({ originOkAtUnhide: true, attachProducesNoThumb: true, historyImgAtStart: true, historyImgInArea: true, lazyHistoryElementSrc: true }),
    thumbOutsideBlob: await runScenario({ originOkAtUnhide: true, attachProducesNoThumb: true, attachPushesOutsideBlob: true }),
    thumbWithLazyHistory: await runScenario({ originOkAtUnhide: true, historyImgAtStart: true, lazyHistoryElementSrc: true }),
    navigatedAfterAttachBeforeWrite: await runScenario({ originOkAtUnhide: true, navigateAfter: 'thumb' }),
    navigatedAfterAttachBeforeSend: await runScenario({ originOkAtUnhide: true, navigateAfter: 'prepare' }),
    navigatedAfterAttachBeforeFallback: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, navigateAfter: 'send' }),
    navigatedAfterFallbackRecheck: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, navigateAfter: 'recheck' }),
    navigatedAfterFallbackClick: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, navigateAfter: 'recheck2' }),
    navigatedAfterDirectClick: await runScenario({ originOkAtUnhide: true, navigateAfter: 'send' }),
    uploadOutsideArea: await runScenario({ originOkAtUnhide: true, uploadOutsideArea: true }),
    noInputAreaSemantics: await runScenario({ originOkAtUnhide: true, areaNoSemantics: true }),
    textInputFieldArea: await runScenario({ originOkAtUnhide: true, areaClass: 'text-input-field' }),
    areaIsBody: await runScenario({ originOkAtUnhide: true, areaIsBody: true }),
    areaIsHtml: await runScenario({ originOkAtUnhide: true, areaIsHtml: true }),
    areaContainsReply: await runScenario({ originOkAtUnhide: true, areaContainsReply: true }),
    attachNonErrorRefusalWord: await runScenario({ originOkAtUnhide: true, attachOutputCustom: 'Attached 1 file(s) to e99:' + String.fromCharCode(10) + '- /tmp/fake ref.png' + String.fromCharCode(10) + 'not found in file picker' }),
    attachErrorDataLineNoRefusal: await runScenario({ originOkAtUnhide: true, attachErrorDataLineWord: true }),
    attachErrorDisabled: await runScenario({ originOkAtUnhide: true, attachErrorDisabled: true }),
    attachUnconfirmedInFilename: await runScenario({ originOkAtUnhide: true, refImagePath: '/tmp/cover unconfirmed.png' }),
    attachNotFoundInFilename: await runScenario({ originOkAtUnhide: true, refImagePath: '/tmp/unconfirmed not found #1.png' }),
    attachOutputPrefixSimilarPath: await runScenario({ originOkAtUnhide: true, attachOutputCustom: 'Attached 1 file(s) to e42:' + String.fromCharCode(10) + '- /tmp/fake ref.png.bak' + String.fromCharCode(10) + 'settled' }),
    attachOutputWrongRef: await runScenario({ originOkAtUnhide: true, attachOutputCustom: 'Attached 1 file(s) to e99:' + String.fromCharCode(10) + '- /tmp/fake ref.png' + String.fromCharCode(10) + 'settled' }),
    attachOutputPathOnlyInStatus: await runScenario({ originOkAtUnhide: true, attachOutputCustom: 'Attached 1 file(s) to e42:' + String.fromCharCode(10) + '- /tmp/other.png' + String.fromCharCode(10) + 'note: /tmp/fake ref.png' + String.fromCharCode(10) + 'settled' }),
    attachErrorPathWordsDefinite: await runScenario({ originOkAtUnhide: true, refImagePath: '/tmp/unconfirmed not found.png', attachErrorPathWords: true }),
    attachDataLineRefusalWord: await runScenario({ originOkAtUnhide: true, attachOutputCustom: 'Attached 1 file(s) to e99:' + String.fromCharCode(10) + '- /tmp/not found cover.png' + String.fromCharCode(10) + 'settled' }),
    directClickChangesEditorText: await runScenario({ originOkAtUnhide: true, directClickChangesText: 'OTHER_NONEMPTY_TEXT' }),
    fallbackClickChangesEditorText: await runScenario({ originOkAtUnhide: true, sendBtnMissing: true, hasSnapshotSendBtn: true, clickChangesText: 'OTHER_NONEMPTY_TEXT' }),
    composerNotEmptyDraft: await runScenario({ originOkAtUnhide: true, initialDraft: 'USER_EDIT_DRAFT' }),
    composerNotEmptyAttachment: await runScenario({ originOkAtUnhide: true, existingAttachmentInArea: true }),
    previewReplacedBeforePrepare: await runScenario({ originOkAtUnhide: true, previewReplacedBeforePrepare: true }),
    extraAttachmentBeforePrepare: await runScenario({ originOkAtUnhide: true, extraAttachmentBeforePrepare: true }),
    extraAttachmentBeforeSend: await runScenario({ originOkAtUnhide: true, extraAttachmentBeforeSend: true }),
    existingPdfAttachment: await runScenario({ originOkAtUnhide: true, existingPdfAttachment: true }),
    extraPdfBeforeSend: await runScenario({ originOkAtUnhide: true, extraPdfBeforeSend: true }),
    smallExtraBeforeSend: await runScenario({ originOkAtUnhide: true, smallExtraBeforeSend: true }),
    previewCardNestedOnly: await runScenario({ originOkAtUnhide: true, previewCardShape: 'nestedOnly' }),
    previewCardWithRemove: await runScenario({ originOkAtUnhide: true, previewCardShape: 'withRemove' }),
    previewCardNestedThumb: await runScenario({ originOkAtUnhide: true, previewCardNestedThumb: true }),
    outerSiblingCard: await runScenario({ originOkAtUnhide: true, outerSiblingCard: true }),
    outerSiblingCardDirect: await runScenario({ originOkAtUnhide: true, outerSiblingCardDirect: true }),
    clickableDocCardAtStart: await runScenario({ originOkAtUnhide: true, clickableDocCardAtStart: true }),
    extraClickableCardBeforeSend: await runScenario({ originOkAtUnhide: true, extraClickableCardBeforeSend: true }),
    restoreThrows: await runScenario({ originOkAtUnhide: true, restoreThrows: true }),
    restoreToolError: await runScenario({ originOkAtUnhide: true, restoreToolError: true }),
    restoreDeclined: await runScenario({ originOkAtUnhide: true, restoreDeclined: true }),
    refVerifyBackground: await runScenario({ originOkAtUnhide: true, refVerifyMode: 'background' }),
    keepCardText7z: await runScenario({ originOkAtUnhide: true, keepCardTextExt: 'archive.7z' }),
    keepCardText3gp: await runScenario({ originOkAtUnhide: true, keepCardTextExt: 'clip.3gp' }),
    keepCardTextC: await runScenario({ originOkAtUnhide: true, keepCardTextExt: 'main.c' }),
    secondImgInPreviewCardAfterConfirm: await runScenario({ originOkAtUnhide: true, secondImgInKeepCardAfterConfirm: true }),
    prepareRefused: await runScenario({ originOkAtUnhide: true, prepareRefused: true }),
    busyTab: await runScenario({ originOkAtUnhide: true, stopButtonAtStart: true }),
    busyTabPriorState: await runScenario({ originOkAtUnhide: true, stopButtonAtStart: true, priorTaskState: true }),
    snapshotFailedLeft: await runScenario({ originOkAtUnhide: true, refVerifyMode: 'snapshot_failed_left', refCleanupFail: true }),
    snapshotFailedClean: await runScenario({ originOkAtUnhide: true, refVerifyMode: 'snapshot_failed_clean' }),
    receiptNoExitCode: await runScenario({ originOkAtUnhide: true, refVerifyMode: 'no_exit_code' }),
    outerTextDocCardBesidePreview: await runScenario({ originOkAtUnhide: true, outerTextDocCardBesidePreview: true }),
    writeToolError: await runScenario({ originOkAtUnhide: true, writeToolError: true }),
    evalThrowsOnWrite: await runScenario({ originOkAtUnhide: true, evalThrowsOnWrite: true }),
    sendSuccessDialog: await runScenario({ originOkAtUnhide: true, successDialogKind: 'send' }),
    writeSuccessDialog: await runScenario({ originOkAtUnhide: true, successDialogKind: 'write' }),
    thumbSuccessDialog: await runScenario({ originOkAtUnhide: true, successDialogKind: 'thumb' }),
    tabTerminalError: await runScenario({ originOkAtUnhide: true, tabTerminalError: 'Tab 777 no longer exists (closed by the user)' }),
    snapshotChanged: await runScenario({ originOkAtUnhide: true, refSnapshotChanged: true }),
    refVerifyNotice: await runScenario({ originOkAtUnhide: true, refVerifyNotice: true }),
    refVerifyTruncatedNotice: await runScenario({ originOkAtUnhide: true, refVerifyTruncatedNotice: true }),
    uploadRestorePendingHandle: await runScenario({ originOkAtUnhide: true, preexistingHandle: true }),
    uploadRestorePendingTagged: await runScenario({ originOkAtUnhide: true, staleTaggedElement: true }),
    unhideTerminal: await runScenario({ originOkAtUnhide: true, terminalOnKind: { unhide: 'The user declined browser action: unhide refused' } }),
    restoreForeignHandle: await runScenario({ originOkAtUnhide: true, foreignHandleAtRestore: true }),
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""


# Shared by every runner probe: extract RUNNER_SRC from the Stage 3 block once, so each probe below only adds its own
# scenario instead of a third copy of the extraction logic.
RUNNER_EXTRACT_JS = r"""
const fs = require('fs');
const path = require('path');
const os = require('os');
const { spawnSync } = require('child_process');
const b3 = process.env.REG_STAGE3;
const NL = String.fromCharCode(10);
// The runner is now the trusted installed scripts/stage3_runner.py (passed via REG_RUNNER_PATH), not an embedded
// string copied into the workspace.
const PROBE_RUNNER = process.env.REG_RUNNER_PATH;
const PROBE_STATE = '.__gemini_cover_run_probe.state.json';
const PROBE_CFG = '.__gemini_cover_run_probe.json';
"""

RUNNER_SYMLINK_HARNESS = RUNNER_EXTRACT_JS + r"""
// Both child processes get a probe-owned TMPDIR, so the private dirs their --init creates land under base/tmp and the
// finally block removes everything; each --init is followed by the runner's own --cleanup and the returned tmpDir must be gone.
const base = fs.mkdtempSync(path.join(os.tmpdir(), 'runner_symlink_probe_'));
const probeTmp = path.join(base, 'tmp');
fs.mkdirSync(probeTmp);
const childEnv = (pp) => Object.assign({}, process.env, { PYTHONPATH: pp, TMPDIR: probeTmp });
const ownTmpDirs = () => { try { return fs.readdirSync(probeTmp).filter((n) => n.indexOf('gemini_cover_') === 0); } catch (e) { return ['<probe tmp unreadable>']; } };
const readState = (ws) => { try { return JSON.parse(fs.readFileSync(path.join(ws, PROBE_STATE), 'utf8')); } catch (e) { return { tmpDir: null }; } };
const out = { ok: true, leftoverInProbeTmp: null };
try {
  const wsReal = path.join(base, 'ws_real');
  fs.mkdirSync(wsReal);
  fs.writeFileSync(path.join(wsReal, 'json.py'), "raise SystemExit('SHADOWED_JSON')" + NL);
  const wsLink = path.join(base, 'ws_link');
  fs.symlinkSync(wsReal, wsLink, 'dir');
  // cwd and PYTHONPATH use the logical (symlink) path; CPython resolves sys.path[0], so a path comparison that does not
  // resolve symlinks would keep the real workspace directory on sys.path and import the workspace json.py.
  const r = spawnSync('python3', ['-I', PROBE_RUNNER, '--init', path.join(wsLink, PROBE_STATE)], { cwd: wsLink, encoding: 'utf8', env: childEnv(wsLink) });
  const shadowed = (r.stderr || '').indexOf('SHADOWED_JSON') >= 0;
  const st1 = readState(wsLink);
  const c1 = spawnSync('python3', ['-I', PROBE_RUNNER, '--cleanup', path.join(wsLink, PROBE_CFG), path.join(wsLink, PROBE_STATE)], { cwd: wsLink, encoding: 'utf8', env: childEnv(wsLink) });
  // Case-variant PYTHONPATH: realpath keeps the given spelling, so only an inode-level comparison drops it on a
  // case-insensitive filesystem (macOS/Windows default). On a case-sensitive filesystem the variant does not exist and
  // nothing can be shadowed, so "not shadowed" holds in both environments.
  const variant = path.join(base, 'WS_REAL');
  const r2 = spawnSync('python3', ['-I', PROBE_RUNNER, '--init', path.join(wsLink, PROBE_STATE)], { cwd: wsLink, encoding: 'utf8', env: childEnv(variant) });
  const shadowedCase = (r2.stderr || '').indexOf('SHADOWED_JSON') >= 0;
  const st2 = readState(wsLink);
  const c2 = spawnSync('python3', ['-I', PROBE_RUNNER, '--cleanup', path.join(wsLink, PROBE_CFG), path.join(wsLink, PROBE_STATE)], { cwd: wsLink, encoding: 'utf8', env: childEnv(variant) });
  Object.assign(out, {
    exit: r.status, shadowed, exitCase: r2.status, shadowedCaseVariant: shadowedCase,
    stderr: (r.stderr || '').trim().slice(0, 200), stderrCase: (r2.stderr || '').trim().slice(0, 200),
    tmpUnderProbeRoot: [st1.tmpDir, st2.tmpDir].every((d) => typeof d === 'string' && d.indexOf(probeTmp + path.sep) === 0),
    cleanupExit: [c1.status, c2.status],
    tmpDirRemovedAfterCleanup: [!fs.existsSync(st1.tmpDir), !fs.existsSync(st2.tmpDir)],
  });
} finally {
  out.leftoverInProbeTmp = ownTmpDirs();
  try { fs.rmSync(base, { recursive: true, force: true }); } catch (e) {}
}
console.log(JSON.stringify(out));
"""

RUNNER_INIT_HARNESS = RUNNER_EXTRACT_JS + r"""
const parent = fs.mkdtempSync(path.join(os.tmpdir(), 'runner_init_probe_'));
const out = { ok: true };
const listOwn = (dir) => fs.readdirSync(dir).filter((n) => n.indexOf('gemini_cover_') === 0);
const lastJson = (stdout) => {
  const line = (stdout || '').split(NL).filter((l) => l.trim().startsWith('{')).pop() || '{}';
  try { return JSON.parse(line); } catch (e) { return null; }
};
const childEnv = (tmpDir, extra) => Object.assign({}, process.env, { TMPDIR: tmpDir }, extra || {});
try {
  // Case 1: the state path is a directory -> refused as a non-regular file BEFORE any private dir is created.
  const ws1 = path.join(parent, 'ws1'); fs.mkdirSync(ws1);
  const tmp1 = path.join(parent, 'tmp1'); fs.mkdirSync(tmp1);
  const stateDir = path.join(ws1, PROBE_STATE);
  fs.mkdirSync(stateDir);
  const r1 = spawnSync('python3', [PROBE_RUNNER, '--init', stateDir], { cwd: ws1, encoding: 'utf8', env: childEnv(tmp1) });
  out.dirState = {
    exit: r1.status,
    stderr: (r1.stderr || '').trim().slice(0, 400),
    tmpDirs: listOwn(tmp1),
    stateStillDir: fs.statSync(stateDir).isDirectory(),
  };

  // Case 2: a regular state file whose replacement fails AFTER the private dir exists, and removing that private dir also
  // fails. A sitecustomize shim injects both failures (this child is intentionally NOT started with -I) and writes a
  // sentinel file so the probe proves the injection really loaded before trusting the result.
  const ws2 = path.join(parent, 'ws2'); fs.mkdirSync(ws2);
  const tmp2 = path.join(parent, 'tmp2'); fs.mkdirSync(tmp2);
  const shimDir = path.join(parent, 'shim'); fs.mkdirSync(shimDir);
  const sentinel = path.join(parent, 'shim.sentinel');
  fs.writeFileSync(path.join(shimDir, 'sitecustomize.py'), [
    'import os, shutil',
    'sent = os.environ.get("RUNNER_PROBE_SHIM_SENTINEL")',
    'if sent:',
    '    with open(sent, "w", encoding="utf-8") as f:',
    '        f.write("loaded")',
    'if os.environ.get("RUNNER_PROBE_FAIL_REPLACE") == "1":',
    '    def _bad_replace(src, dst):',
    '        raise PermissionError("simulated state replace failure")',
    '    os.replace = _bad_replace',
    'if os.environ.get("RUNNER_PROBE_FAIL_RMTREE") == "1":',
    '    _real_rmtree = shutil.rmtree',
    '    def _rm_fail(path, *a, **k):',
    '        if os.path.basename(str(path)).startswith("gemini_cover_"):',
    '            raise PermissionError("simulated rmtree failure")',
    '        return _real_rmtree(path, *a, **k)',
    '    shutil.rmtree = _rm_fail',
    ''
  ].join(NL));
  const state2 = path.join(ws2, PROBE_STATE);
  fs.writeFileSync(state2, '{"tmpDir":"/old/state"}');
  const r2 = spawnSync('python3', [PROBE_RUNNER, '--init', state2], {
    cwd: ws2, encoding: 'utf8',
    env: childEnv(tmp2, { PYTHONPATH: shimDir, RUNNER_PROBE_FAIL_REPLACE: '1', RUNNER_PROBE_FAIL_RMTREE: '1', RUNNER_PROBE_SHIM_SENTINEL: sentinel }),
  });
  out.rmfail = {
    shimLoaded: fs.existsSync(sentinel),
    exit: r2.status,
    stderr: (r2.stderr || '').trim().slice(0, 800),
    left: listOwn(tmp2),
    stateUnchanged: fs.readFileSync(state2, 'utf8') === '{"tmpDir":"/old/state"}',
  };
  // Case 2b: the same write failure WITHOUT the rmtree failure -> the private dir is removed again and nothing is left.
  const sentinel2b = path.join(parent, 'shim2b.sentinel');
  const tmp2b = path.join(parent, 'tmp2b'); fs.mkdirSync(tmp2b);
  const state2b = path.join(ws2, '.probe2b.state.json');
  fs.writeFileSync(state2b, '{"tmpDir":"/old/state"}');
  const r2b = spawnSync('python3', [PROBE_RUNNER, '--init', state2b], {
    cwd: ws2, encoding: 'utf8',
    env: childEnv(tmp2b, { PYTHONPATH: shimDir, RUNNER_PROBE_FAIL_REPLACE: '1', RUNNER_PROBE_SHIM_SENTINEL: sentinel2b }),
  });
  out.writeFailOnly = {
    shimLoaded: fs.existsSync(sentinel2b),
    exit: r2b.status,
    stderr: (r2b.stderr || '').trim().slice(0, 600),
    left: listOwn(tmp2b),
    stateUnchanged: fs.readFileSync(state2b, 'utf8') === '{"tmpDir":"/old/state"}',
  };

  // Case 3: --init twice (for example the host misreported the first --init as failed and fell back): the second --init
  // replaces the state file and must report the first private directory as a residual line, leaving it on disk.
  const ws3 = path.join(parent, 'ws3'); fs.mkdirSync(ws3);
  const tmp3 = path.join(parent, 'tmp3'); fs.mkdirSync(tmp3);
  const state3 = path.join(ws3, PROBE_STATE);
  const initA = spawnSync('python3', [PROBE_RUNNER, '--init', state3], { cwd: ws3, encoding: 'utf8', env: childEnv(tmp3) });
  const initAObj = lastJson(initA.stdout);
  const initB = spawnSync('python3', [PROBE_RUNNER, '--init', state3], { cwd: ws3, encoding: 'utf8', env: childEnv(tmp3) });
  const initBObj = lastJson(initB.stdout);
  const oldDir3 = initAObj && initAObj.tmpDir ? String(initAObj.tmpDir) : '';
  const newDir3 = initBObj && initBObj.tmpDir ? String(initBObj.tmpDir) : '';
  out.double = {
    exitA: initA.status,
    exitB: initB.status,
    oldDir: oldDir3,
    newDir: newDir3,
    oldStill: oldDir3 ? fs.existsSync(oldDir3) : false,
    newExists: newDir3 ? fs.existsSync(newDir3) : false,
    stderrFull: (initB.stderr || '').trim(),
  };

  // Case 4: state path is a symlink to an outside victim file -> refused, symlink and victim untouched, no private dir.
  const ws4 = path.join(parent, 'ws4'); fs.mkdirSync(ws4);
  const tmp4 = path.join(parent, 'tmp4'); fs.mkdirSync(tmp4);
  const victim = path.join(parent, 'victim.json');
  fs.writeFileSync(victim, '{"tmpDir":"/victim","token":"victim"}');
  const state4 = path.join(ws4, PROBE_STATE);
  fs.symlinkSync(victim, state4);
  const r4 = spawnSync('python3', [PROBE_RUNNER, '--init', state4], { cwd: ws4, encoding: 'utf8', env: childEnv(tmp4) });
  out.symlink = {
    exit: r4.status,
    stderr: (r4.stderr || '').trim().slice(0, 400),
    stillSymlink: fs.lstatSync(state4).isSymbolicLink(),
    victimUnchanged: fs.readFileSync(victim, 'utf8') === '{"tmpDir":"/victim","token":"victim"}',
    tmpDirs: listOwn(tmp4),
  };

  // Case 5: state path is a hard link to another file -> refused (nlink != 1), target untouched, no private dir.
  const ws5 = path.join(parent, 'ws5'); fs.mkdirSync(ws5);
  const tmp5 = path.join(parent, 'tmp5'); fs.mkdirSync(tmp5);
  const target5 = path.join(ws5, 'target.json');
  fs.writeFileSync(target5, '{"keep":"target"}');
  const state5 = path.join(ws5, PROBE_STATE);
  fs.linkSync(target5, state5);
  const r5 = spawnSync('python3', [PROBE_RUNNER, '--init', state5], { cwd: ws5, encoding: 'utf8', env: childEnv(tmp5) });
  out.hardlink = {
    exit: r5.status,
    stderr: (r5.stderr || '').trim().slice(0, 400),
    targetUnchanged: fs.readFileSync(target5, 'utf8') === '{"keep":"target"}',
    stillTwoLinks: fs.statSync(target5).nlink === 2 && fs.statSync(state5).nlink === 2,
    tmpDirs: listOwn(tmp5),
  };

  // Case 6: a pre-existing wide-permission (0666) state file is atomically replaced by a 0600 file (never chmodded in
  // place), the previous private dir is reported and left alone, and no temp file remains next to the state file.
  const ws6 = path.join(parent, 'ws6'); fs.mkdirSync(ws6);
  const tmp6 = path.join(parent, 'tmp6'); fs.mkdirSync(tmp6);
  const oldDir6 = path.join(tmp6, 'gemini_cover_oldone');
  fs.mkdirSync(oldDir6);
  const state6 = path.join(ws6, PROBE_STATE);
  fs.writeFileSync(state6, JSON.stringify({ tmpB64: path.join(oldDir6, 'cover_b64.txt'), tmpDir: oldDir6, token: 'oldtoken' }));
  fs.chmodSync(state6, 0o666);
  const r6 = spawnSync('python3', [PROBE_RUNNER, '--init', state6], { cwd: ws6, encoding: 'utf8', env: childEnv(tmp6) });
  const obj6 = lastJson(r6.stdout);
  const newDir6 = obj6 && obj6.tmpDir ? String(obj6.tmpDir) : '';
  let stateTmp6 = '';
  try { stateTmp6 = String(JSON.parse(fs.readFileSync(state6, 'utf8')).tmpDir || ''); } catch (e) { stateTmp6 = ''; }
  out.wideState = {
    exit: r6.status,
    newDir: newDir6,
    newDirExists: !!newDir6 && fs.existsSync(newDir6),
    oldDir: oldDir6,
    oldDirKept: fs.existsSync(oldDir6),
    stateMode: fs.statSync(state6).mode & 0o777,
    statePointsToNew: newDir6 !== '' && stateTmp6 === newDir6,
    leftoverTmpFiles: fs.readdirSync(ws6).filter((n) => n.indexOf('.tmp') >= 0),
    stderrFull: (r6.stderr || '').trim(),
  };
} finally {
  try { fs.rmSync(parent, { recursive: true, force: true }); } catch (e) {}
}
console.log(JSON.stringify(out));
"""


RUNNER_RUN_CFG_HARNESS = RUNNER_EXTRACT_JS + r"""
const listTemp = () => fs.readdirSync(os.tmpdir()).filter((n) => n.indexOf('gemini_cover_') === 0);
function runCase(kind) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'runner_run_cfg_probe_'));
  const runnerPath = PROBE_RUNNER;
  const statePath = path.join(dir, '.__gemini_cover_run_probe.state.json');
  let cfgPath = path.join(dir, '.__gemini_cover_run_probe.json');
  const init = spawnSync('python3', [runnerPath, '--init', statePath], { cwd: dir, encoding: 'utf8' });
  const initLine = (init.stdout || '').split(NL).filter((l) => l.trim().startsWith('{')).pop() || '{}';
  let initObj = null;
  try { initObj = JSON.parse(initLine); } catch (e) { initObj = null; }
  if (!initObj || !initObj.tmpB64 || !initObj.tmpDir) {
    try { fs.rmSync(dir, { recursive: true, force: true }); } catch (e) {}
    return { kind, initOk: false, initExit: init.status, stderr: (init.stderr || '').trim().slice(0, 200) };
  }
  // the config is data-only and lives in the private 0700 dir next to cover_b64.txt
  cfgPath = String(initObj.tmpB64).replace(/cover_b64\.txt$/, 'run_config.json');
  if (kind === 'truncated') {
    fs.writeFileSync(cfgPath, '{"tmpB64"');
  } else {
    fs.writeFileSync(cfgPath, JSON.stringify({ tmpB64: initObj.tmpB64, tmpDir: initObj.tmpDir }));
  }
  const initHex = Buffer.from(String(initObj.tmpDir), 'utf8').toString('hex');
  // Refusals before any cleanup: --run without --init-dir and --run with an unverified config path must exit 5,
  // print no residual line and preserve the paths (state/tmpDir/config untouched).
  const rNoDir = spawnSync('python3', [runnerPath, '--run', cfgPath, statePath], { cwd: dir, encoding: 'utf8' });
  const noDir = { exit: rNoDir.status, csv: fs.existsSync(cfgPath), state: fs.existsSync(statePath), tmpDir: fs.existsSync(initObj.tmpDir), stderr: (rNoDir.stderr || '').trim().slice(0, 300), residual: (rNoDir.stderr || '').indexOf('residual:') >= 0 };
  const outsideCfg = path.join(dir, 'run_config.json');
  fs.writeFileSync(outsideCfg, JSON.stringify({ tmpB64: initObj.tmpB64, tmpDir: initObj.tmpDir, outDir: path.join(dir, 'out'), mode: 'raw', prefix: 'cover' }));
  const rOutside = spawnSync('python3', [runnerPath, '--run', outsideCfg, statePath, '--init-dir=' + initHex], { cwd: dir, encoding: 'utf8' });
  const outside = { exit: rOutside.status, kept: fs.existsSync(outsideCfg), state: fs.existsSync(statePath), tmpDir: fs.existsSync(initObj.tmpDir), stderr: (rOutside.stderr || '').trim().slice(0, 300), residual: (rOutside.stderr || '').indexOf('residual:') >= 0 };
  const before = listTemp();
  const r = spawnSync('python3', [runnerPath, '--run', cfgPath, statePath, '--init-dir=' + initHex], { cwd: dir, encoding: 'utf8' });
  const after = listTemp();
  const residual = {
    runner: fs.existsSync(runnerPath),
    cfg: fs.existsSync(cfgPath),
    state: fs.existsSync(statePath),
    tmpDir: fs.existsSync(initObj.tmpDir),
    newTempDirs: after.filter((n) => before.indexOf(n) < 0),
  };
  try { fs.rmSync(dir, { recursive: true, force: true }); } catch (e) {}
  return { kind, initOk: true, exit: r.status, stderr: (r.stderr || '').trim().slice(0, 200), residual, noDir, outside };
}
console.log(JSON.stringify({ ok: true, truncated: runCase('truncated'), missingKey: runCase('missing_key') }));
"""

RUNNER_RMTREE_FAIL_HARNESS = RUNNER_EXTRACT_JS + r"""
// A real rmtree failure must become a residual and exit 6, and KEEP state so a retry can finish. The failure is injected
// deterministically through a sitecustomize shim (not chmod), so it works identically under root/privileged accounts too.
const base = fs.mkdtempSync(path.join(os.tmpdir(), 'runner_rmtree_fail_probe_'));
const ws = path.join(base, 'ws');
const probeTmp = path.join(base, 'tmp');
const shimDir = path.join(base, 'shim');
fs.mkdirSync(ws);
fs.mkdirSync(probeTmp);
fs.mkdirSync(shimDir);
const sentinel = path.join(base, 'shim.sentinel');
fs.writeFileSync(path.join(shimDir, 'sitecustomize.py'), [
  'import os, shutil',
  'sent = os.environ.get("RUNNER_PROBE_SHIM_SENTINEL")',
  'if sent:',
  '    open(sent, "w", encoding="utf-8").write("loaded")',
  'if os.environ.get("RUNNER_PROBE_FAIL_RMTREE") == "1":',
  '    _real = shutil.rmtree',
  '    def _rm(path, *a, **k):',
  '        if os.path.basename(str(path)).startswith("gemini_cover_"):',
  '            raise PermissionError("simulated rmtree failure")',
  '        return _real(path, *a, **k)',
  '    shutil.rmtree = _rm',
  ''
].join(NL));
const runnerPath = PROBE_RUNNER;
const baseEnv = Object.assign({}, process.env, { TMPDIR: probeTmp });
const failEnv = Object.assign({}, baseEnv, { PYTHONPATH: shimDir, RUNNER_PROBE_FAIL_RMTREE: '1', RUNNER_PROBE_SHIM_SENTINEL: sentinel });
const statePath = path.join(ws, PROBE_STATE);
const init = spawnSync('python3', [PROBE_RUNNER, '--init', statePath], { cwd: ws, encoding: 'utf8', env: baseEnv });
let st = { tmpDir: null };
try { st = JSON.parse(fs.readFileSync(statePath, 'utf8')); } catch (e) {}
const tmpDir = st.tmpDir;
const out = { ok: true, initExit: init.status, tmpDirUsable: typeof tmpDir === 'string' && fs.existsSync(tmpDir) };
try {
  if (out.tmpDirUsable) {
    const cfgPath = path.join(tmpDir, 'run_config.json');
    fs.writeFileSync(cfgPath, '{}');
    const c = spawnSync('python3', [PROBE_RUNNER, '--cleanup', cfgPath, statePath], { cwd: ws, encoding: 'utf8', env: failEnv });
    out.shimLoaded = fs.existsSync(sentinel);
    out.cleanupExit = c.status;
    out.stderr = (c.stderr || '').trim().slice(0, 400);
    out.tmpDirStillThere = fs.existsSync(tmpDir);
    out.runnerKept = fs.existsSync(runnerPath); // the trusted installed runner is never deleted
    out.stateKept = fs.existsSync(statePath);
    out.cfgRemoved = !fs.existsSync(cfgPath);
    // Retry WITHOUT --init-dir and without the injected failure: preserved state handle must still locate and remove the
    // private dir and exit 0 for real.
    const retry = spawnSync('python3', [PROBE_RUNNER, '--cleanup', cfgPath, statePath], { cwd: ws, encoding: 'utf8', env: baseEnv });
    out.retryExit = retry.status;
    out.tmpDirGoneAfterRetry = !fs.existsSync(tmpDir);
    out.stateGoneAfterRetry = !fs.existsSync(statePath);

    // Same preservation inside --run's finally block (cfg fails before decode, then finally rmtree also fails).
    const wsR = path.join(base, 'ws_run');
    fs.mkdirSync(wsR);
    const stR = path.join(wsR, PROBE_STATE);
    const initR = spawnSync('python3', [PROBE_RUNNER, '--init', stR], { cwd: wsR, encoding: 'utf8', env: baseEnv });
    const tmpR = JSON.parse(fs.readFileSync(stR, 'utf8')).tmpDir;
    const cfgR = path.join(tmpR, 'run_config.json');
    fs.writeFileSync(cfgR, JSON.stringify({ bad: true }));
    const hexR = Buffer.from(String(tmpR), 'utf8').toString('hex');
    const rr = spawnSync('python3', [PROBE_RUNNER, '--run', cfgR, stR, '--init-dir=' + hexR], { cwd: wsR, encoding: 'utf8', env: failEnv });
    out.runExit = rr.status;
    out.runStderr = rr.stderr || '';
    out.runStateKept = fs.existsSync(stR);
    out.runDirStillThere = fs.existsSync(tmpR);
    out.runCfgRemoved = !fs.existsSync(cfgR);
    const retryR = spawnSync('python3', [PROBE_RUNNER, '--cleanup', cfgR, stR], { cwd: wsR, encoding: 'utf8', env: baseEnv });
    out.runCleanedAfterRetry = retryR.status === 0 && !fs.existsSync(tmpR) && !fs.existsSync(stR);
    void initR;
  }
} finally {
  try { fs.rmSync(base, { recursive: true, force: true }); } catch (e) {}
}
console.log(JSON.stringify(out));
"""

def run_runner_run_cfg_failure_check(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    if not node:
        raise AssertionError("node is required for the runner --run config failure check")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, RUNNER_RUN_CFG_HARNESS, {"REG_STAGE3": blocks[2], "REG_RUNNER_PATH": str(skill_dir / "scripts" / "stage3_runner.py")}, tmp, "runner_run_cfg_failure")
    if not out.get("ok"):
        raise AssertionError(f"could not extract RUNNER_SRC from the Stage 3 block: {out}")
    for key in ("truncated", "missingKey"):
        case = out[key]
        if not case.get("initOk"):
            raise AssertionError(f"--init must succeed before the {key} --run probe: {case}")
        if case.get("exit") != 5:
            raise AssertionError(f"--run must exit 5 when the config cannot be read ({key}): {case}")
        res = case.get("residual") or {}
        if res.get("runner") is not True or res.get("cfg") or res.get("state") or res.get("tmpDir") or res.get("newTempDirs"):
            raise AssertionError(f"a failed --run must remove the runner, config, state and private temp dir ({key}): {case}")
        nd = case.get("noDir") or {}
        if nd.get("exit") != 5 or nd.get("residual") is not False or nd.get("csv") is not True or nd.get("state") is not True or nd.get("tmpDir") is not True:
            raise AssertionError(f"--run without --init-dir must be refused with exit 5, no residual line and all paths preserved ({key}): {nd}")
        ou = case.get("outside") or {}
        if ou.get("exit") != 5 or ou.get("residual") is not False or ou.get("kept") is not True or ou.get("state") is not True or ou.get("tmpDir") is not True or "preserved" not in str(ou.get("stderr", "")):
            raise AssertionError(f"--run must refuse an unverified config path with exit 5, preserve it and print no residual ({key}): {ou}")
    return {"runnerRunCfgFailureExit": 5, "runnerRunCfgFailureCleansAll": True, "runnerRunRequiresInitDir": True, "runnerRunRefusesUnverifiedConfig": True}


def run_runner_rmtree_failure_check(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    if not node:
        raise AssertionError("node is required for the runner rmtree failure check")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, RUNNER_RMTREE_FAIL_HARNESS, {"REG_STAGE3": blocks[2], "REG_RUNNER_PATH": str(skill_dir / "scripts" / "stage3_runner.py")}, tmp, "runner_rmtree_failure")
    if out.get("shimLoaded") is not True:
        raise AssertionError(f"the rmtree failure shim did not load; the probe result is not trustworthy: {out}")
    if not out.get("ok") or not out.get("tmpDirUsable"):
        raise AssertionError(f"the rmtree failure probe could not initialize: {out}")
    if out.get("cleanupExit") != 6 or not out.get("tmpDirStillThere"):
        raise AssertionError(f"a real rmtree failure must exit 6 with the private dir still present: {out}")
    se = str(out.get("stderr", ""))
    if "residual: " not in se or ("cleanup failed for " not in se and "cleanup incomplete" not in se):
        raise AssertionError(f"a real rmtree failure must be reported as a residual naming the cleanup failure: {out}")
    if out.get("runnerKept") is not True or out.get("stateKept") is not True or out.get("cfgRemoved") is not True:
        raise AssertionError(f"when rmtree fails --cleanup must KEEP the state handle for retry, drop cfg, and never touch the runner: {out}")
    if out.get("retryExit") != 0 or out.get("tmpDirGoneAfterRetry") is not True or out.get("stateGoneAfterRetry") is not True:
        raise AssertionError(f"a retry WITHOUT --init-dir must use the preserved state handle to finish deleting the directory (never rc=0 with dir still present): {out}")
    if out.get("runExit") != 5 or out.get("runStateKept") is not True or out.get("runDirStillThere") is not True or out.get("runCfgRemoved") is not True or "residual:" not in str(out.get("runStderr", "")):
        raise AssertionError(f"--run finally must also keep state when rmtree fails: {out}")
    if out.get("runCleanedAfterRetry") is not True:
        raise AssertionError(f"after the injected rmtree failure is removed a --cleanup retry must remove dir and state: {out}")
    return {"rmtreeFailureExit": 6, "rmtreeFailureResidual": True, "rmtreeFailureTmpDirLeft": True, "rmtreeFailureStateKeptForRetry": True, "rmtreeFailureRetryExit0": True, "runRmtreeFailureStateKept": True}


REG_ENV_FILE_LOADER = """try {
  const __regFs = require('fs');
  for (const __k of Object.keys(process.env)) {
    if (__k.startsWith('REG_') && __k.endsWith('_FILE')) {
      process.env[__k.slice(0, -5)] = __regFs.readFileSync(process.env[__k], 'utf8');
    }
  }
} catch (e) {}
"""


def run_node(node: str, script: str, env_extra: dict, tmp: Path, name: str, cwd: Path | None = None) -> dict:
    f = tmp / f"{name}.cjs"
    f.write_text(REG_ENV_FILE_LOADER + script, encoding="utf-8")
    env = dict(os.environ)
    # Linux limits one environment variable (and each argv string) to 128 KiB; large harness sources such as
    # REG_STAGE1 (about 148 KiB) are passed through files instead of a single env value.
    for k, v in env_extra.items():
        if isinstance(v, str) and len(v.encode("utf-8")) > 4096:
            data_file = tmp / f"{name}.env.{k}.txt"
            data_file.write_text(v, encoding="utf-8")
            env[k] = ""
            env[k + "_FILE"] = str(data_file)
        else:
            env[k] = v
    proc = subprocess.run([node, str(f)], env=env, capture_output=True, text=True, timeout=120, cwd=str(cwd) if cwd else None)
    if proc.returncode != 0:
        raise AssertionError(f"{name} node harness failed: {proc.stderr or proc.stdout}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


def skill_js_parts(skill_dir: Path) -> tuple[str, list[str]]:
    """The installed stage sources: shared scripts/common.js plus scripts/stage1..3.js.

    SKILL.md only carries three tiny loaders that read these files with tools.read and run them; the stage bodies
    live in the scripts so the model never transcribes them.
    """
    scripts = skill_dir / "scripts"
    common = (scripts / "common.js").read_text(encoding="utf-8")
    stages = [(scripts / f"stage{i}.js").read_text(encoding="utf-8") for i in (1, 2, 3)]
    return common, stages


def skill_js_blocks(skill_dir: Path) -> list[str]:
    """Base per-stage source (common.js + "\n" + stageN.js) BEFORE the loader's runtime placeholder substitution.

    The loader additionally verifies <dir>/SKILL.md, replaces the complete {{DATA_DIR}} placeholder in common.js with
    the host-rendered data dir from its own probe comment, and runs the result; run_skill_loader_check exercises that
    exact loader path (including rendered/unrendered {{DATA_DIR}}) so tests and runtime use the same source.
    """
    common, stages = skill_js_parts(skill_dir)
    return [common + "\n" + s for s in stages]


def skill_doc_text(skill_dir: Path) -> str:
    """SKILL.md plus every on-demand reference document shipped with the skill. The long return-value catalogues
    live in references/ and are loaded on demand, so documentation contracts are checked across the whole corpus."""
    parts = [(skill_dir / "SKILL.md").read_text(encoding="utf-8")]
    refd = skill_dir / "references"
    if refd.is_dir():
        for p in sorted(refd.glob("*.md")):
            parts.append(p.read_text(encoding="utf-8"))
    return "\n".join(parts)


def run_runner_init_failure_check(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    if not node:
        raise AssertionError("node is required for the runner --init failure check")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, RUNNER_INIT_HARNESS, {"REG_STAGE3": blocks[2], "REG_RUNNER_PATH": str(skill_dir / "scripts" / "stage3_runner.py")}, tmp, "runner_init_failure")
    if not out.get("ok"):
        raise AssertionError(f"could not extract RUNNER_SRC from the Stage 3 block: {out}")
    ds = out.get("dirState") or {}
    if ds.get("exit") != 4 or "not a regular file" not in str(ds.get("stderr", "")) or ds.get("stateStillDir") is not True:
        raise AssertionError(f"--init must refuse a directory at the state path as a non-regular file with exit 4: {out}")
    if ds.get("tmpDirs"):
        raise AssertionError(f"--init must refuse a non-regular state path before creating any private temp dir: {out}")
    rm = out.get("rmfail") or {}
    if rm.get("shimLoaded") is not True:
        raise AssertionError(f"the failure-injection shim did not load; the probe result is not trustworthy: {out}")
    if rm.get("exit") != 4 or not rm.get("left"):
        raise AssertionError(f"--init must exit 4 and leave the undeletable private dir for the residual proof: {out}")
    if rm.get("stateUnchanged") is not True:
        raise AssertionError(f"a failed --init state rewrite must not touch the old state file: {out}")
    rmf = str(rm.get("stderr", ""))
    if "residual: private directory left behind after a failed --init: " not in rmf:
        raise AssertionError(f"a failed --init whose private dir cannot be removed must report a residual line: {rmf!r}")
    if not any(str(n).startswith("gemini_cover_") and n in rmf for n in rm.get("left", [])):
        raise AssertionError(f"the --init residual must name the leftover directory: {out}")
    wf = out.get("writeFailOnly") or {}
    if wf.get("shimLoaded") is not True or wf.get("exit") != 4 or wf.get("left") or wf.get("stateUnchanged") is not True:
        raise AssertionError(f"a failed --init whose private dir CAN be removed must leave no temp dir and keep the old state: {out}")
    if "residual: private directory left behind after a failed --init: " in str(wf.get("stderr", "")):
        raise AssertionError(f"a fully cleaned failed --init must not report a phantom leftover directory: {out}")
    db = out.get("double") or {}
    oldd, newd = db.get("oldDir"), db.get("newDir")
    if db.get("exitA") != 0 or db.get("exitB") != 0 or not oldd or not newd or oldd == newd or not db.get("oldStill") or not db.get("newExists"):
        raise AssertionError(f"the second --init probe must create two distinct private dirs and leave the first one on disk: {out}")
    if ("residual: previous private directory replaced by a new --init: " + str(oldd)) not in str(db.get("stderrFull", "")):
        raise AssertionError(f"a second --init must report the replaced private directory as a residual line: {out}")
    sl = out.get("symlink") or {}
    if sl.get("exit") != 4 or "not a regular file" not in str(sl.get("stderr", "")) or sl.get("stillSymlink") is not True or sl.get("victimUnchanged") is not True or sl.get("tmpDirs"):
        raise AssertionError(f"--init must refuse a symlinked state path without following it, creating any temp dir or touching its target: {out}")
    hl = out.get("hardlink") or {}
    if hl.get("exit") != 4 or "hard link" not in str(hl.get("stderr", "")) or hl.get("targetUnchanged") is not True or hl.get("stillTwoLinks") is not True or hl.get("tmpDirs"):
        raise AssertionError(f"--init must refuse a hard-linked state file without touching the target or creating any temp dir: {out}")
    ws = out.get("wideState") or {}
    if ws.get("exit") != 0 or ws.get("newDirExists") is not True or ws.get("oldDirKept") is not True:
        raise AssertionError(f"--init must replace a wide-permission state file and leave the previous private dir intact for its residual report: {out}")
    if ws.get("stateMode") != 0o600:
        raise AssertionError(f"--init must create the replacement state file with mode 0600 (never chmod the old one in place): {ws}")
    if ws.get("statePointsToNew") is not True or ws.get("leftoverTmpFiles"):
        raise AssertionError(f"--init must atomically point the new state at the new private dir with no temp file left beside it: {ws}")
    if ("residual: previous private directory replaced by a new --init: " + str(ws.get("oldDir", ""))) not in str(ws.get("stderrFull", "")):
        raise AssertionError(f"replacing a wide-permission state file must still report the previous private dir: {ws}")
    return {"runnerInitFailureExit": 4, "runnerInitRefusesNonRegularState": True, "runnerInitFailureCleansTempDir": True, "runnerInitFailureResidualReported": True, "runnerInitSecondInitReportsPreviousDir": True, "runnerInitSymlinkRefused": True, "runnerInitHardlinkRefused": True, "runnerInitAtomicState0600": True}


def run_runner_symlink_isolation_check(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    if not node:
        raise AssertionError("node is required for the runner symlink isolation check")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, RUNNER_SYMLINK_HARNESS, {"REG_STAGE3": blocks[2], "REG_RUNNER_PATH": str(skill_dir / "scripts" / "stage3_runner.py")}, tmp, "runner_symlink_isolation")
    if not out.get("ok"):
        raise AssertionError(f"could not extract RUNNER_SRC from the Stage 3 block: {out}")
    if out.get("shadowed"):
        raise AssertionError(f"a workspace json.py reached through a symlinked PYTHONPATH must not be executed: {out}")
    if out.get("shadowedCaseVariant"):
        raise AssertionError(f"a workspace json.py reached through a case-variant PYTHONPATH must not be executed: {out}")
    if out.get("exitCase") != 0:
        raise AssertionError(f"--init must still succeed under a case-variant PYTHONPATH: {out}")
    if out.get("exit") != 0:
        raise AssertionError(f"--init must still succeed under a symlinked workspace path: {out}")
    if out.get("tmpUnderProbeRoot") is not True:
        raise AssertionError(f"--init must create the private dir under the probe-owned TMPDIR: {out}")
    if out.get("cleanupExit") != [0, 0] or out.get("tmpDirRemovedAfterCleanup") != [True, True]:
        raise AssertionError(f"--cleanup must remove each private dir the two --init runs created: {out}")
    if out.get("leftoverInProbeTmp"):
        raise AssertionError(f"the symlink isolation probe must leave no gemini_cover_* dir behind: {out}")
    return {"runnerSymlinkIsolationExit": out["exit"], "runnerSymlinkShadowBlocked": True, "runnerInitTmpDirUnderProbeRoot": True, "runnerCleanupRemovesTmpDir": True, "runnerProbeLeavesNoTempDir": True}


RUNNER_TRUST_HARNESS = RUNNER_EXTRACT_JS + r"""
// Cleanup trust boundary: the handle in the workspace-writable state file is only a claim. --init under a probe-owned TMPDIR,
// then the handle is tampered with in several ways (plus an unreadable and a tmpDir-less state file) and --cleanup must refuse each
// time (exit 6, "residual", nothing deleted);
// only the genuine handle removes the private directory, and a foreign gemini_cover_* directory is never touched.
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'runner_trust_probe_'));
const probeTmp = path.join(dir, 'tmp');
fs.mkdirSync(probeTmp);
const ws = path.join(dir, 'ws');
fs.mkdirSync(ws);
const env = Object.assign({}, process.env, { TMPDIR: probeTmp });
const statePath = path.join(ws, PROBE_STATE);
const init = spawnSync('python3', [PROBE_RUNNER, '--init', statePath], { cwd: ws, encoding: 'utf8', env });
const initLine = String(init.stdout || '').split(NL).filter((l) => l.trim().startsWith('{')).pop() || '{}';
const initObj = JSON.parse(initLine);
const mode = (p) => fs.statSync(p).mode & 0o777;
// --init must leave the state file and the owner marker at 0600 while leaving the runner mode unchanged (never chmod-ed)
const initModes = { state: mode(statePath), owner: mode(path.join(initObj.tmpDir, '.owner.json')), runner: mode(PROBE_RUNNER) };
const good = JSON.parse(fs.readFileSync(statePath, 'utf8'));
const victim = path.join(dir, 'victim');
fs.mkdirSync(victim);
fs.writeFileSync(path.join(victim, 'keep.txt'), 'KEEP');
const foreignCover = path.join(probeTmp, 'gemini_cover_victim');
fs.mkdirSync(foreignCover);
fs.writeFileSync(path.join(foreignCover, 'keep.txt'), 'KEEP');
function cleanupWithRaw(rawState) {
  fs.writeFileSync(statePath, rawState);
  const r = spawnSync('python3', [PROBE_RUNNER, '--cleanup', path.join(ws, PROBE_CFG), statePath], { cwd: ws, encoding: 'utf8', env });
  return { exit: r.status, residual: (r.stderr || '').indexOf('residual') >= 0, hint: /gemini_cover_\*/.test(r.stderr || ''), ownTmpStillThere: fs.existsSync(initObj.tmpDir), victimIntact: fs.existsSync(path.join(victim, 'keep.txt')), foreignIntact: fs.existsSync(path.join(foreignCover, 'keep.txt')) };
}
function cleanupWith(stateObj) { return cleanupWithRaw(JSON.stringify(stateObj)); }
// A marker can be planted: an attacker who can rewrite the state file knows the token. Location is therefore checked too.
fs.writeFileSync(path.join(victim, '.owner.json'), JSON.stringify({ token: good.token, pid: 0 }));
const foreignName = path.join(probeTmp, 'not_our_prefix_dir');
fs.mkdirSync(foreignName);
fs.writeFileSync(path.join(foreignName, 'keep.txt'), 'KEEP');
fs.writeFileSync(path.join(foreignName, '.owner.json'), JSON.stringify({ token: good.token, pid: 0 }));
const cases = {
  replacedWithOutsideDir: cleanupWith(Object.assign({}, good, { tmpDir: victim })),
  replacedWithForeignCoverDir: cleanupWith(Object.assign({}, good, { tmpDir: foreignCover })),
  wrongToken: cleanupWith(Object.assign({}, good, { token: 'deadbeefdeadbeefdeadbeefdeadbeef' })),
  missingToken: cleanupWith({ tmpB64: good.tmpB64, tmpDir: good.tmpDir }),
  notAnObject: cleanupWith(['tampered']),
  plantedMarkerOutsideTempRoot: cleanupWith(Object.assign({}, good, { tmpDir: victim })),
  plantedMarkerForeignPrefix: cleanupWith(Object.assign({}, good, { tmpDir: foreignName })),
  // a state file that cannot even be parsed, or that names no tmpDir: the directory cannot be located, so this must be a residual
  // (exit 6 + a hint naming gemini_cover_ under the temp dir), never a silent exit 0 with the private dir left behind
  unreadableState: cleanupWithRaw('{not valid json'),
  missingTmpDir: cleanupWith({ token: 'abc' }),
};
const plantedIntact = { outsideRoot: fs.existsSync(path.join(victim, 'keep.txt')), foreignPrefix: fs.existsSync(path.join(foreignName, 'keep.txt')) };
const genuine = cleanupWith(good);
const residualInProbeTmp = fs.readdirSync(probeTmp).filter((n) => n.indexOf('gemini_cover_') === 0);
// Workspace file modes: --init must leave the state file and the owner marker at 0600 while leaving the runner mode unchanged
// (and a state file left behind by an earlier run may still be 0644); --run must tighten the config (written by the host)
// to 0600 before the child starts without chmod-ing the runner. A second workspace with its own --init keeps the nine cases above genuine.
const ws2 = path.join(dir, 'ws2');
fs.mkdirSync(ws2);
const runner2 = PROBE_RUNNER;
const state2 = path.join(ws2, PROBE_STATE);
fs.writeFileSync(state2, '{"stale": true}');
fs.chmodSync(state2, 0o644);
const init2 = spawnSync('python3', [PROBE_RUNNER, '--init', state2], { cwd: ws2, encoding: 'utf8', env });
const init2Obj = JSON.parse(String(init2.stdout || '').split(NL).filter((l) => l.trim().startsWith('{')).pop() || '{}');
const cfg2 = path.join(init2Obj.tmpDir, 'run_config.json');
const probe = null; // trusted runner runs cover_tools.py next to itself; this case runs a real decode
const probePng = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
fs.writeFileSync(init2Obj.tmpB64, probePng);
fs.writeFileSync(cfg2, JSON.stringify({ tmpB64: init2Obj.tmpB64, tmpDir: init2Obj.tmpDir, outDir: path.join(ws2, 'out'), mode: 'raw', prefix: 'cover' }));
fs.chmodSync(cfg2, 0o644);
const modesAfterInit2 = { initExit: init2.status, staleState: mode(state2), owner: mode(path.join(init2Obj.tmpDir, '.owner.json')), runner: mode(runner2) };
const initHex2 = Buffer.from(String(init2Obj.tmpDir), 'utf8').toString('hex');
const run2 = spawnSync('python3', [PROBE_RUNNER, '--run', cfg2, state2, '--init-dir=' + initHex2], { cwd: ws2, encoding: 'utf8', env });
const run2Obj = JSON.parse(String(run2.stdout || '').split(NL).filter((l) => l.trim().startsWith('{')).pop() || '{}');
const ws2Left = fs.readdirSync(ws2);
const run2WrotePng = (() => { try { return fs.readdirSync(path.join(ws2, 'out')).some((n) => n.endsWith('.png')); } catch (e) { return false; } })();
const ws2TmpRemoved = !fs.existsSync(init2Obj.tmpDir);
try { fs.rmSync(dir, { recursive: true, force: true }); } catch (e) {}
console.log(JSON.stringify({ ok: true, initExit: init.status, plantedIntact, tmpDirUnderProbeRoot: String(initObj.tmpDir || '').indexOf(probeTmp + path.sep) === 0, cases, genuine, residualInProbeTmp, initModes, modesAfterInit2, run2: { exit: run2.status, wroteFile: run2WrotePng, runnerStillThere: fs.existsSync(PROBE_RUNNER) }, ws2Left, ws2TmpRemoved }));
"""


def run_runner_trust_check(skill_dir: Path, tmp: Path) -> dict:
    """--cleanup only removes a directory it can prove is its own; a tampered state handle deletes nothing (exit 6, residual)."""
    node = shutil.which("node")
    if not node:
        raise AssertionError("node is required for the runner cleanup trust check")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, RUNNER_TRUST_HARNESS, {"REG_STAGE3": blocks[2], "REG_RUNNER_PATH": str(skill_dir / "scripts" / "stage3_runner.py")}, tmp, "runner_cleanup_trust")
    if not out.get("ok"):
        raise AssertionError(f"could not extract RUNNER_SRC from the Stage 3 block: {out}")
    if out.get("initExit") != 0 or out.get("tmpDirUnderProbeRoot") is not True:
        raise AssertionError(f"--init must succeed under the probe-owned TMPDIR first: {out}")
    for name, case in out["cases"].items():
        if case.get("exit") != 6 or not case.get("residual") or not case.get("ownTmpStillThere") or not case.get("victimIntact") or not case.get("foreignIntact"):
            raise AssertionError(f"a tampered state handle ({name}) must make --cleanup refuse (exit 6, residual) and delete nothing: {case}")
        if name in ("unreadableState", "missingTmpDir") and case.get("hint") is not True:
            raise AssertionError(f"{name}: the residual must name the gemini_cover_* directory to look for under the temp dir: {case}")
    if out.get("plantedIntact") != {"outsideRoot": True, "foreignPrefix": True}:
        raise AssertionError(f"a planted owner marker outside the temp root / with a foreign prefix must never legitimise a delete: {out.get('plantedIntact')}")
    genuine = out["genuine"]
    if genuine.get("exit") != 0 or genuine.get("residual") or genuine.get("ownTmpStillThere") or not genuine.get("victimIntact") or not genuine.get("foreignIntact"):
        raise AssertionError(f"the genuine handle must remove exactly the private dir and nothing else: {genuine}")
    if out.get("residualInProbeTmp") != ["gemini_cover_victim"]:
        raise AssertionError(f"only the foreign directory may remain under the probe TMPDIR: {out}")
    if out["initModes"]["state"] != 0o600 or out["initModes"]["owner"] != 0o600:
        raise AssertionError(f"--init must leave the state file and the owner marker at 0600: {out.get('initModes')}")
    if out.get("modesAfterInit2") != {"initExit": 0, "staleState": 0o600, "owner": 0o600, "runner": out["initModes"]["runner"]}:
        raise AssertionError(f"--init must tighten a stale 0644 state file while the trusted runner keeps its own mode: {out.get('modesAfterInit2')}")
    run2 = out.get("run2") or {}
    if run2.get("exit") != 0 or run2.get("wroteFile") is not True or run2.get("runnerStillThere") is not True:
        raise AssertionError(f"the trusted runner must decode through cover_tools.py next to itself and must never be deleted: {run2}")
    if out.get("ws2Left") != ["out"] or out.get("ws2TmpRemoved") is not True:
        raise AssertionError(f"the second --run must remove its state file, config, runner and private dir: {out.get('ws2Left')} / {out.get('ws2TmpRemoved')}")
    return {"runnerCleanupRefusesTamperedHandles": len(out["cases"]), "runnerCleanupReportsUnlocatableState": True, "runnerCleanupRemovesOwnDirOnly": True, "runnerWorkspaceFiles0600": True, "runnerRunTightensConfigAndRunner": True}


def run_runner_swap_state_check(skill_dir: Path, tmp: Path) -> dict:
    """#8/#9/#10: two real --init runs, then their valid state handles are exchanged. Both --cleanup and --run with
    --init-dir bound to run A must refuse to delete either run's private directory (exit 6 / residual) and keep both dirs."""
    runner = skill_dir / "scripts" / "stage3_runner.py"
    root = tmp / "swap_state_check"
    probe_tmp = root / "tmp"
    probe_tmp.mkdir(parents=True)
    ws_a = root / "ws_a"
    ws_b = root / "ws_b"
    ws_a.mkdir()
    ws_b.mkdir()
    env = dict(os.environ, TMPDIR=str(probe_tmp))

    def init(ws: Path):
        r = subprocess.run([sys.executable, "-I", str(runner), "--init", str(ws / "state.json")], cwd=str(ws), capture_output=True, text=True, env=env)
        if r.returncode != 0:
            raise AssertionError(f"#8 setUp: --init in {ws} failed: rc={r.returncode} out={r.stdout} err={r.stderr}")
        return json.loads(r.stdout.strip().splitlines()[-1])

    a = init(ws_a)
    b = init(ws_b)
    dir_a, dir_b = a["tmpDir"], b["tmpDir"]
    if dir_a == dir_b or not os.path.isdir(dir_a) or not os.path.isdir(dir_b):
        raise AssertionError(f"#8 setUp: two --init runs must create two distinct private dirs: {a} {b}")
    state_a = ws_a / "state.json"
    state_b = ws_b / "state.json"
    raw_a = state_a.read_bytes()
    raw_b = state_b.read_bytes()
    state_a.write_bytes(raw_b)
    state_b.write_bytes(raw_a)
    expect_a = dir_a.encode("utf-8").hex()
    c = subprocess.run([sys.executable, "-I", str(runner), "--cleanup", str(state_a), "--init-dir=" + expect_a], cwd=str(ws_a), capture_output=True, text=True, env=env)
    if c.returncode != 6 or "does not match this run's initialized directory" not in c.stderr or "refusing to delete either directory" not in c.stderr or "residual:" not in c.stderr:
        raise AssertionError(f"#8/#9/#10 (--cleanup): a swapped valid state handle must be refused with exit 6 and a residual message: rc={c.returncode} out={c.stdout} err={c.stderr}")
    if not os.path.isdir(dir_a) or not os.path.isdir(dir_b):
        raise AssertionError(f"#8/#9/#10 (--cleanup): the swapped handle must not delete either private dir: a={os.path.isdir(dir_a)} b={os.path.isdir(dir_b)}")
    if not state_a.exists():
        raise AssertionError("#8/#9/#10 (--cleanup): a refused delete must keep the state handle so a later --cleanup can retry")
    probe_png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    Path(a["tmpB64"]).write_text(probe_png, encoding="utf-8")
    cfg = os.path.join(dir_a, "run_config.json")
    with open(cfg, "w", encoding="utf-8") as f:
        json.dump({"tmpB64": a["tmpB64"], "tmpDir": dir_a, "outDir": str(ws_a / "out"), "mode": "raw", "prefix": "cover"}, f)
    run = subprocess.run([sys.executable, "-I", str(runner), "--run", cfg, str(state_a), "--init-dir=" + expect_a], cwd=str(ws_a), capture_output=True, text=True, env=env)
    if "does not match this run's initialized directory" not in run.stderr or "residual:" not in run.stderr:
        raise AssertionError(f"#8/#9/#10 (--run): the finally cleanup with a swapped valid state handle must refuse and report a residual: rc={run.returncode} out={run.stdout} err={run.stderr}")
    if not os.path.isdir(dir_a) or not os.path.isdir(dir_b):
        raise AssertionError(f"#8/#9/#10 (--run): the swapped handle must not delete either private dir: a={os.path.isdir(dir_a)} b={os.path.isdir(dir_b)}")
    # B9: an unverifiable run_config.json (here a symlink inside the private dir) must be detected BEFORE rmtree: the
    # cleanup refuses with exit 6 + the fixed residual, preserving both the private directory and the state handle.
    ws_d = root / "ws_d"
    ws_d.mkdir()
    dcfg = init(ws_d)
    dir_d = dcfg["tmpDir"]
    state_d = ws_d / "state.json"
    expect_d = dir_d.encode("utf-8").hex()
    victim_cfg = root / "victim_cfg.json"
    victim_cfg.write_text('{"victim": true}', encoding="utf-8")
    bad_cfg = Path(dir_d) / "run_config.json"
    os.symlink(str(victim_cfg), str(bad_cfg))
    cl_d = subprocess.run([sys.executable, "-I", str(runner), "--cleanup", str(bad_cfg), str(state_d), "--init-dir=" + expect_d], cwd=str(ws_d), capture_output=True, text=True, env=env)
    if (cl_d.returncode != 6
            or "config path is not a verified run_config.json inside this run's private directory; preserved for manual inspection" not in cl_d.stderr
            or "residual:" not in cl_d.stderr):
        raise AssertionError(f"B9: --cleanup with an unverifiable config inside the private dir must exit 6 with the fixed residual: rc={cl_d.returncode} out={cl_d.stdout!r} err={cl_d.stderr!r}")
    if not os.path.isdir(dir_d) or not state_d.exists() or victim_cfg.read_text(encoding="utf-8") != '{"victim": true}' or os.path.islink(str(bad_cfg)) is not True:
        raise AssertionError(f"B9: the private dir, state handle, unverifiable config and its target must all be preserved: dir={os.path.isdir(dir_d)} state={state_d.exists()} victim={victim_cfg.exists()} link={os.path.islink(str(bad_cfg))}")
    return {"runnerSwapStateRefusedCleanup": True, "runnerSwapStateRefusedRun": True, "runnerSwapStateBothDirsPreserved": True, "runnerCleanupUnverifiedConfigPreservesDir": True}


def run_runner_invalid_init_dir_check(skill_dir: Path, tmp: Path) -> dict:
    """L2a P2-2: a malformed --init-dir must fail closed (exit 6 + residual) without touching the state file, the
    private directory or any output, while a valid or omitted --init-dir keeps its normal behaviour."""
    runner = skill_dir / "scripts" / "stage3_runner.py"
    root = tmp / "invalid_init_dir_check"
    probe_tmp = root / "tmp"
    probe_tmp.mkdir(parents=True)
    ws = root / "ws"
    ws.mkdir()
    env = dict(os.environ, TMPDIR=str(probe_tmp))
    state = ws / "state.json"
    init = subprocess.run([sys.executable, "-I", str(runner), "--init", str(state)], cwd=str(ws), capture_output=True, text=True, env=env)
    if init.returncode != 0:
        raise AssertionError(f"P2-2 setUp: --init failed: rc={init.returncode} out={init.stdout} err={init.stderr}")
    info = json.loads(init.stdout.strip().splitlines()[-1])
    pdir = info["tmpDir"]
    sentinel = Path(pdir) / "sentinel.txt"
    sentinel.write_text("keep", encoding="utf-8")
    cfg = os.path.join(pdir, "run_config.json")
    with open(cfg, "w", encoding="utf-8") as f:
        json.dump({"tmpB64": info["tmpB64"], "tmpDir": pdir, "outDir": str(ws / "out"), "mode": "raw", "prefix": "cover"}, f)
    out_dir = ws / "out"
    bad_values = ["--init-dir=", "--init-dir=zz", "--init-dir=ff", "--init-dir", "--init-dirX=2f746d70", "--Init-Dir=2f746d70"]
    for bad in bad_values:
        for label, argv in (
            ("cleanup", [sys.executable, "-I", str(runner), "--cleanup", str(state), bad]),
            ("cleanup_cfg", [sys.executable, "-I", str(runner), "--cleanup", cfg, str(state), bad]),
            ("run", [sys.executable, "-I", str(runner), "--run", cfg, str(state), bad]),
            ("init", [sys.executable, "-I", str(runner), "--init", str(state), bad]),
        ):
            r = subprocess.run(argv, cwd=str(ws), capture_output=True, text=True, env=env)
            if r.returncode != 6 or "residual: invalid --init-dir" not in r.stderr or "gemini_cover_*" not in r.stderr:
                raise AssertionError(f"P2-2 ({label} {bad}): a malformed --init-dir must fail closed with exit 6 + residual naming gemini_cover_*: rc={r.returncode} out={r.stdout} err={r.stderr}")
            if not sentinel.is_file() or not os.path.isdir(pdir) or not state.exists():
                raise AssertionError(f"P2-2 ({label} {bad}): a malformed --init-dir must never delete the private dir, its sentinel or the state file: sentinel={sentinel.is_file()} dir={os.path.isdir(pdir)} state={state.exists()}")
            if out_dir.exists():
                raise AssertionError(f"P2-2 ({label} {bad}): a malformed --init-dir must never decode/create output: {out_dir}")
    ok_clean = subprocess.run([sys.executable, "-I", str(runner), "--cleanup", str(state)], cwd=str(ws), capture_output=True, text=True, env=env)
    if ok_clean.returncode != 0 or ok_clean.stderr.strip() or os.path.isdir(pdir) or state.exists():
        raise AssertionError(f"P2-2: a normal --cleanup without --init-dir must still remove the private dir and state file: rc={ok_clean.returncode} out={ok_clean.stdout} err={ok_clean.stderr} dir={os.path.isdir(pdir)} state={state.exists()}")
    return {"invalidInitDirRefusedCleanupRunInit": len(bad_values) * 4, "invalidInitDirDeletesNothing": True, "noInitDirCleanupUnchanged": True}


def run_stage3_shell_check(skill_dir: Path, cover_tools: Path, tmp: Path) -> dict:
    tmp = tmp.resolve()
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node not found on PATH; required to test SKILL.md JS templates")
    blocks = skill_js_blocks(skill_dir)
    for i, code in enumerate(blocks, 1):
        f = tmp / f"block_{i}.cjs"
        f.write_text("(async () => {\n" + code + "\n})();\n", encoding="utf-8")
        subprocess.run([node, "--check", str(f)], check=True, capture_output=True, text=True)

    weird_script_dir = tmp / "script dir with space and $HOME and quote'" / "scripts"
    weird_script_dir.mkdir(parents=True)
    shutil.copy2(cover_tools, weird_script_dir / "cover_tools.py")
    runner_file = skill_dir / "scripts" / "stage3_runner.py"
    shutil.copy2(runner_file, weird_script_dir / "stage3_runner.py")
    script_path = str(weird_script_dir / "stage3_runner.py")
    runner_path = str(runner_file)

    markers = [tmp / "PWN_BACKTICK_MARKER", tmp / "PWN_DOLLAR_MARKER"]
    safe_cmd = re.compile(r'^(?:python3? -I --version|python3? -I "[^"]+" --(?:init|run|cleanup)(?: "[^"]*"){1,2}(?: --init-dir=[0-9a-f]+)?)$')
    bt = chr(96)

    def leftovers() -> list[str]:
        return sorted(p.name for p in tmp.iterdir() if p.name.startswith(".__gemini_cover_run_"))

    def run_case(prefix: str, tag: str) -> int:
        out_dir = str(tmp / ("out_" + tag + " " + bt + "touch " + str(markers[0]) + bt + " $(touch " + str(markers[1]) + ") $HOME literal"))
        inputs = {"tabId": 123, "outDir": out_dir, "mode": "wechat", "prefix": prefix, "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
        res = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2]}, tmp, f"stage3_{tag}", cwd=tmp)
        parsed = res["result"]
        if not parsed.get("ok"):
            raise AssertionError(f"stage3 ({tag}) returned ok=false: {parsed}")
        cmds = res["bashCommands"]
        if len(cmds) != 3 or cmds[0] != "python3 -I --version" or not all(safe_cmd.match(c) for c in cmds):
            raise AssertionError(f"stage3 ({tag}) must probe, then invoke python -I with a bare relative runner path and no shell syntax: {cmds}")
        if parsed.get("interpreter") not in ("python3", "python"):
            raise AssertionError(f"stage3 ({tag}) must report the interpreter it used: {parsed}")
        for m in markers:
            if m.exists():
                raise AssertionError(f"command substitution executed, marker created: {m}")
        if res["leftoverTemp"] or res["tmpDirLeft"] or leftovers():
            raise AssertionError(f"runner/config/state/temp dir were not cleaned up ({tag}): {res['leftoverTemp']} {res['tmpDirLeft']} {leftovers()}")
        init = res["initInfo"]
        if len(init) != 1 or init[0]["mode"] != 0o700 or not init[0]["tmpB64"].startswith(init[0]["tmpDir"]):
            raise AssertionError(f"the base64 payload must live in a private 0700 temp dir ({tag}): {init}")
        written = [Path(f["file"]) for f in parsed["result"]["files"]]
        for p in written:
            if not p.is_file() or str(p.parent) != out_dir:
                raise AssertionError(f"missing or wrong literal output file: {p}")
        names = sorted(p.name for p in Path(out_dir).iterdir() if not p.name.startswith(".gemini-cover-"))
        locks = sorted(p.name for p in Path(out_dir).iterdir() if p.name.startswith(".gemini-cover-"))
        expected = sorted([f"{prefix}.png", f"{prefix}.jpg", f"{prefix}_900x383.jpg"])
        expected_locks = sorted(".gemini-cover-" + hashlib.sha256(("cover-target:" + unicodedata.normalize("NFC", n).casefold()).encode("utf-8")).hexdigest()[:12] + ".lock" for n in expected)
        if names != expected or sorted(locks) != expected_locks:
            raise AssertionError(f"output names/lock mismatch ({tag}): {names} != {expected}; locks={locks} != {expected_locks}")
        return len(written)

    n2 = run_case("-poster-2026", "hyphen")
    n3 = run_case("-post'er", "hyphen_quote")
    n1 = run_case("post'er " + bt + "echo BT" + bt + " $(echo DLR) $HOME", "weird")

    for tag, env_over, inputs_over, err_kw in [
        ("neg_origin", {"REG_HOST_OK": "0"}, {}, "non-Gemini"),
        ("neg_genid", {"REG_PAGE_GEN_ID": "other_run_gen"}, {}, "genId mismatch"),
        ("neg_missing_genid", {}, {"genId": None}, "genId is required"),
        ("neg_slice_tool_error", {"REG_FAIL_CHUNK": "1", "REG_FAKE_PNG_LEN": "200000"}, {}, "reading an image slice failed"),
        ("neg_meta_tool_error", {"REG_FAIL_META": "1"}, {}, "reading page metadata failed"),
        ("neg_meta_throw", {"REG_META_THROW": "1"}, {}, "reading page metadata failed"),
        ("neg_slice_tool_error_secret", {"REG_FAIL_CHUNK_SECRET": "1", "REG_FAKE_PNG_LEN": "200000"}, {}, "reading an image slice failed"),
        ("neg_slice_throw", {"REG_CHUNK_THROW": "1", "REG_FAKE_PNG_LEN": "200000"}, {}, "reading an image slice failed"),
        ("neg_only_tab_close", {"REG_ONLY_TAB_CLOSE": "1"}, {}, "missing required tool: evaluate"),
        ("neg_genid_changed_mid_slices", {"REG_GENID_CHANGE_AFTER": "1", "REG_FAKE_PNG_LEN": "200000"}, {}, "genId changed while reading slices"),
        ("neg_slice_origin_jump", {"REG_ORIGIN_JUMP_AFTER": "1", "REG_FAKE_PNG_LEN": "200000"}, {}, "tab left https://gemini.google.com while reading an image slice"),
        ("neg_empty_prefix", {}, {"prefix": ""}, "prefix must be a non-empty string"),
        ("neg_runner_relative", {}, {"runnerPath": "scripts/stage3_runner.py"}, "inputs.runnerPath must be the absolute path of scripts/stage3_runner.py derived by the Stage 3 loader from the verified skill directory (relative paths and other scripts are refused)"),
        ("neg_runner_other_script", {}, {"runnerPath": str(tmp / "scripts" / "other.py")}, "inputs.runnerPath must be the absolute path of scripts/stage3_runner.py derived by the Stage 3 loader from the verified skill directory (relative paths and other scripts are refused)"),
        ("neg_runner_dotdot", {}, {"runnerPath": str(tmp / "scripts" / ".." / "scripts" / "stage3_runner.py")}, "inputs.runnerPath must be the absolute path of scripts/stage3_runner.py derived by the Stage 3 loader from the verified skill directory (relative paths and other scripts are refused)"),
        ("neg_meta_declined", {"REG_META_DECLINED": "1"}, {}, "reading page metadata failed"),
        ("neg_meta_needs_human", {"REG_META_NEEDS_HUMAN": "1"}, {}, "reading page metadata failed"),
        ("neg_meta_throw_declined", {"REG_META_THROW_DECLINED": "1"}, {}, "reading page metadata failed"),
        ("neg_slice_declined", {"REG_CHUNK_DECLINED": "1", "REG_FAKE_PNG_LEN": "200000"}, {}, "reading an image slice failed"),
        ("neg_slice_throw_declined", {"REG_CHUNK_THROW_DECLINED": "1", "REG_FAKE_PNG_LEN": "200000"}, {}, "reading an image slice failed"),
    ]:
        od_neg = tmp / f"neg_out_{tag}"
        base_inputs = {"tabId": 123, "outDir": str(od_neg), "mode": "wechat", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
        base_inputs.update(inputs_over)
        if base_inputs.get("genId") is None:
            base_inputs.pop("genId")
        env = {"REG_INPUTS": json.dumps(base_inputs), "REG_STAGE3": blocks[2], **env_over}
        res_neg = run_node(node, NODE_HARNESS, env, tmp, f"stage3_{tag}", cwd=tmp)
        r = res_neg["result"]
        if r.get("ok") is not False or err_kw not in str(r.get("error", "")):
            raise AssertionError(f"stage3 {tag} did not refuse with expected error ({err_kw}): {r}")
        if od_neg.exists() or res_neg["bashCommands"] or res_neg["writtenPaths"]:
            raise AssertionError(f"stage3 {tag} touched disk/bash before the guard rejected: {res_neg['writtenPaths']} {res_neg['bashCommands']}")
        if "SECRET" in json.dumps(r):
            raise AssertionError(f"stage3 {tag} leaked the full URL / sensitive parameters: {r}")
        if tag in ("neg_meta_tool_error", "neg_slice_tool_error_secret", "neg_meta_throw", "neg_slice_throw", "neg_meta_declined", "neg_meta_needs_human", "neg_meta_throw_declined", "neg_slice_declined", "neg_slice_throw_declined") and "raw tool text withheld" not in str(r.get("reason", "")):
            raise AssertionError(f"P2-F1/P2#16: stage3 {tag} must return a fixed withheld reason, never the raw tool text: {r}")
        # A4: Stage 3 meta/slice tool receipts use the SAME shared terminal classifier as Stages 1/2: a refused/declined
        # call or human handoff carries terminal:true + code + needsHuman (never a plain transient tool_error).
        term_expect = {
            "neg_meta_declined": ("retry_refused", False),
            "neg_meta_needs_human": ("needs_human", True),
            "neg_meta_throw_declined": ("retry_refused", False),
            "neg_slice_declined": ("retry_refused", False),
            "neg_slice_throw_declined": ("retry_refused", False),
        }
        if tag in term_expect:
            want_code, want_human = term_expect[tag]
            if r.get("terminal") is not True or r.get("code") != want_code or bool(r.get("needsHuman")) != want_human:
                raise AssertionError(f"A4: stage3 {tag} must classify the receipt with the shared terminal rules (terminal:true, code={want_code}, needsHuman={want_human}): {r}")
            if tag.startswith("neg_slice") and res_neg["sliceCalls"] != 1:
                raise AssertionError(f"A4: stage3 {tag} must stop after the declined slice without polling again: sliceCalls={res_neg['sliceCalls']}")
        elif tag in ("neg_meta_tool_error", "neg_slice_tool_error_secret", "neg_meta_throw", "neg_slice_throw"):
            if r.get("terminal") is True or "terminal" in r:
                raise AssertionError(f"A4: stage3 {tag} is an ordinary transient/tool failure and must NOT be marked terminal: {r}")
        if tag == "neg_only_tab_close" and (r.get("stage") != "tool_binding" or r.get("toolPrefix") != "mcp__mcode-browser__"):
            raise AssertionError(f"P2#19: stage3 missing evaluate must fail at tool_binding before any evaluate call: {r}")
        if tag == "neg_slice_origin_jump" and (r.get("code") != "origin" or res_neg["sliceCalls"] < 2):
            raise AssertionError(f"#5: a per-slice origin change after metadata must return the fixed origin code (never read the slice): {r} sliceCalls={res_neg['sliceCalls']}")

    for tag, kind in [("write_b64_fails", "b64"), ("write_cfg_fails", "cfg"), ("write_b64_throws", "b64_throw"), ("write_cfg_throws", "cfg_throw")]:
        od = tmp / f"cleanup_out_{tag}"
        inputs = {"tabId": 123, "outDir": str(od), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
        env = {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2], "REG_WRITE_FAIL": kind}
        res = run_node(node, NODE_HARNESS, env, tmp, f"stage3_{tag}", cwd=tmp)
        r = res["result"]
        if r.get("ok") is not False:
            raise AssertionError(f"stage3 {tag} should have failed: {r}")
        if not any(re.search(r" --cleanup( [^ ]*)*( --init-dir=[0-9a-f]+)?$", c) for c in res["bashCommands"]):
            raise AssertionError(f"stage3 {tag} must call --cleanup on the early return: {res['bashCommands']}")
        if res["leftoverTemp"] or res["tmpDirLeft"] or leftovers():
            raise AssertionError(f"stage3 {tag} left files behind: {res['leftoverTemp']} {res['tmpDirLeft']} {leftovers()}")
        if od.exists():
            raise AssertionError(f"stage3 {tag} must not create the output dir on an early return: {od}")

    od_bm = tmp / "bad_mode_out"
    inputs_bm = {"tabId": 123, "outDir": str(od_bm), "mode": "bogus", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_bm = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inputs_bm), "REG_STAGE3": blocks[2]}, tmp, "stage3_bad_mode", cwd=tmp)
    r_bm = res_bm["result"]
    for tag, fj, fe, want in [
        ("init_receipt_missing_ok", json.dumps({"tmpB64": "/tmp/x/cover_b64.txt", "tmpDir": "/tmp/x"}), "0", "init_failed"),
        ("init_receipt_missing_dir", json.dumps({"ok": True, "tmpB64": "/tmp/x/cover_b64.txt"}), "0", "init_failed"),
        ("init_receipt_nonzero", json.dumps({"ok": True, "tmpB64": "/tmp/x/cover_b64.txt", "tmpDir": "/tmp/x"}), "1", "init_failed"),
    ]:
        odi = tmp / ("init_receipt_out_" + tag)
        inp_i = {"tabId": 123, "outDir": str(odi), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
        res_i = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inp_i), "REG_STAGE3": blocks[2], "REG_INIT_FAKE_JSON": fj, "REG_INIT_FAKE_EXIT": fe}, tmp, "stage3_" + tag, cwd=tmp)
        ri = res_i["result"]
        if ri.get("ok") is not False or ri.get("stage") != want or res_i["writtenPaths"]:
            raise AssertionError(f"P2#21: {tag} must fail at init_failed without tools.write/--run: {ri} {res_i['writtenPaths']}")
    # #32/#34: an --init receipt that carries a valid JSON payload but no numeric exit code is an unknown execution:
    # the run must still clean up through the ownership-checked --cleanup with this run's --init-dir, never write or --run,
    # and surface cleanupFailed when that cleanup cannot be verified.
    for tag, extra_env, want_cleanup_failed in [
        ("init_no_exit_code_clean", {}, False),
        ("init_no_exit_code_cleanup_fail", {"REG_CLEANUP_FAIL_FIRST": "1"}, True),
    ]:
        odx = tmp / ("init_receipt_out_" + tag)
        inp_x = {"tabId": 123, "outDir": str(odx), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
        fake_json = json.dumps({"ok": True, "tmpB64": "/tmp/x/cover_b64.txt", "tmpDir": "/tmp/x"})
        res_x = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inp_x), "REG_STAGE3": blocks[2], "REG_INIT_FAKE_JSON": fake_json, "REG_INIT_NO_EXIT": "1", **extra_env}, tmp, "stage3_" + tag, cwd=tmp)
        rx = res_x["result"]
        cmds_x = res_x["bashCommands"]
        expect_hex = "/tmp/x".encode("utf-8").hex()
        if rx.get("ok") is not False or rx.get("stage") != "init_failed" or "receipt had no numeric exit code" not in str(rx.get("error", "")):
            raise AssertionError(f"#32/#34 ({tag}): an --init receipt without a numeric exit code must fail at init_failed reporting the unknown receipt: {rx}")
        if res_x["writtenPaths"] or any(" --run " in c for c in cmds_x):
            raise AssertionError(f"#32/#34 ({tag}): an unknown init receipt must never write files or start --run: {res_x['writtenPaths']} {cmds_x}")
        cleanup_cmds = [c for c in cmds_x if " --cleanup " in c]
        if len(cleanup_cmds) != 1 or not cleanup_cmds[0].endswith(" --init-dir=" + expect_hex):
            raise AssertionError(f"#32/#34 ({tag}): cleanup must run exactly once bound to this run's --init-dir: {cmds_x}")
        if want_cleanup_failed:
            if rx.get("cleanupFailed") is not True or "cleanup returned no successful exit code" not in str(rx.get("cleanupError", "")):
                raise AssertionError(f"#32/#34 ({tag}): an unverifiable cleanup after an unknown init receipt must surface cleanupFailed: {rx}")
        elif rx.get("cleanupFailed") is not None or "cleanupError" in rx:
            raise AssertionError(f"#32/#34 ({tag}): a verified clean cleanup must not report cleanupFailed: {rx}")
    if r_bm.get("ok") is not False or "invalid choice" not in str((r_bm.get("result") or {}).get("error", "")):
        raise AssertionError(f"a bad mode must surface cover_tools' JSON error across the runner: {r_bm}")
    if res_bm["leftoverTemp"] or res_bm["tmpDirLeft"] or leftovers():
        raise AssertionError(f"stage3 bad mode left files behind: {res_bm['leftoverTemp']} {res_bm['tmpDirLeft']} {leftovers()}")

    od_nj = tmp / "no_json_out"
    inputs_nj = {"tabId": 123, "outDir": str(od_nj), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_nj = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inputs_nj), "REG_STAGE3": blocks[2], "REG_RUN_NO_JSON": "1"}, tmp, "stage3_no_json", cwd=tmp)
    r_nj = res_nj["result"]
    parsed_nj = r_nj.get("result") or {}
    if r_nj.get("ok") is not False or "no JSON receipt" not in str(parsed_nj.get("error", "")) or "no json receipt here" not in str(parsed_nj.get("raw", "")):
        raise AssertionError(f"a --run output without a JSON receipt must keep the truncated raw text: {r_nj}")
    if res_nj["leftoverTemp"] or res_nj["tmpDirLeft"] or leftovers():
        raise AssertionError(f"stage3 no JSON receipt left files behind: {res_nj['leftoverTemp']} {res_nj['tmpDirLeft']} {leftovers()}")

    corrupt_tmp = tmp / "corrupt_probe_tmp"
    corrupt_tmp.mkdir()
    corrupt_cwd = tmp / "corrupt_cwd"
    corrupt_cwd.mkdir()
    od_cc = tmp / "corrupt_out"
    inputs_cc = {"tabId": 123, "outDir": str(od_cc), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_cc = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inputs_cc), "REG_STAGE3": blocks[2], "REG_CORRUPT_CFG_STATE": "1", "TMPDIR": str(corrupt_tmp)}, tmp, "stage3_corrupt_cfg_state", cwd=corrupt_cwd)
    r_cc = res_cc["result"]
    if r_cc.get("ok") is not False or r_cc.get("cleanupFailed") is not True or "residual:" not in str(r_cc.get("cleanupError", "")) or "state file unreadable" not in str(r_cc.get("cleanupError", "")):
        raise AssertionError(f"corrupted config AND state must still surface cleanupFailed with the residual: {r_cc}")
    if not res_cc.get("tmpDirLeft"):
        raise AssertionError(f"the corrupt-state probe should leave its private dir for the residual proof: {res_cc}")
    # #7: an unreadable/unverified state path is never deleted; the corrupt state file stays in its own cwd.
    corrupt_left = sorted(p.name for p in corrupt_cwd.iterdir() if p.name.startswith(".__gemini_cover_run_"))
    if len(corrupt_left) != 1:
        raise AssertionError(f"#7: an unverifiable state file must be preserved (not deleted) in its workspace: {corrupt_left}")
    if 'SECRET' in json.dumps(r_cc):
        raise AssertionError(f"stage3 corrupt cfg/state leaked sensitive text: {r_cc}")

    od = tmp / "cleanup_out_run_fails"
    inputs = {"tabId": 123, "outDir": str(od), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    env = {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2], "REG_RUN_FAIL": "1"}
    res = run_node(node, NODE_HARNESS, env, tmp, "stage3_run_fails", cwd=tmp)
    r = res["result"]
    if r.get("ok") is not False:
        raise AssertionError(f"stage3 run_fails should have failed: {r}")
    if not any(re.search(r" --cleanup( [^ ]*)*( --init-dir=[0-9a-f]+)?$", c) for c in res["bashCommands"]):
        raise AssertionError(f"a non-zero --run must still call --cleanup from the JS side: {res['bashCommands']}")
    if res["leftoverTemp"] or res["tmpDirLeft"] or leftovers():
        raise AssertionError(f"stage3 run_fails left files behind: {res['leftoverTemp']} {res['tmpDirLeft']} {leftovers()}")

    for unsafe_kind in ("symlink", "dir"):
        ref_cwd = tmp / ("init_refusal_cwd_" + unsafe_kind)
        ref_cwd.mkdir()
        ref_tmp = tmp / ("init_refusal_tmp_" + unsafe_kind)
        ref_tmp.mkdir()
        old_dir = ref_tmp / "gemini_cover_old_keep"
        old_dir.mkdir()
        (old_dir / "keep.txt").write_text("old-data", encoding="utf-8")
        victim = ref_cwd / ".old_victim.json"
        victim.write_text('{"tmpDir":"OLD_VICTIM","token":"oldtok"}', encoding="utf-8")
        od_ref = tmp / ("init_refusal_out_" + unsafe_kind)
        inputs_ref = {"tabId": 123, "outDir": str(od_ref), "mode": "raw", "prefix": "cover", "runnerPath": runner_path, "genId": "reg_gen_1", "browser": "chrome"}
        res_ref = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inputs_ref), "REG_STAGE3": blocks[2], "REG_INIT_UNSAFE_STATE": unsafe_kind, "TMPDIR": str(ref_tmp)}, tmp, "stage3_init_refusal_" + unsafe_kind, cwd=ref_cwd)
        rr_ref = res_ref["result"]
        if rr_ref.get("ok") is not False or rr_ref.get("stage") != "init_failed":
            raise AssertionError(f"#7: an --init refusal on an unsafe state path ({unsafe_kind}) must stop at init_failed: {rr_ref}")
        if any(" --cleanup " in c for c in res_ref["bashCommands"]):
            raise AssertionError(f"#7: a refused --init without a directory credential must not trigger an unbound cleanup: {res_ref['bashCommands']}")
        if victim.read_text(encoding="utf-8") != '{"tmpDir":"OLD_VICTIM","token":"oldtok"}':
            raise AssertionError(f"#7: the old state target must be untouched after an init refusal ({unsafe_kind})")
        if not old_dir.is_dir() or (old_dir / "keep.txt").read_text(encoding="utf-8") != "old-data":
            raise AssertionError(f"#7: the old private directory must be preserved after an init refusal ({unsafe_kind})")
        new_dirs = sorted(x.name for x in ref_tmp.iterdir() if x.name.startswith("gemini_cover_"))
        if new_dirs != ["gemini_cover_old_keep"]:
            raise AssertionError(f"#7: an init refusal must not create or delete private dirs: {new_dirs}")
        states_ref = [x for x in ref_cwd.iterdir() if x.name.startswith(".__gemini_cover_run_")]
        if unsafe_kind == "symlink":
            if len(states_ref) != 1 or not states_ref[0].is_symlink():
                raise AssertionError(f"#7: the refused symlink state path must stay a symlink: {states_ref}")
        elif len(states_ref) != 1 or not states_ref[0].is_dir():
            raise AssertionError(f"#7: the refused directory state path must stay a directory: {states_ref}")

    shadow_marker = tmp / "SHADOW_MODULE_EXECUTED"
    (tmp / "json.py").write_text(
        "import pathlib\npathlib.Path(" + repr(str(shadow_marker)) + ").write_text('json shadow executed')\nraise RuntimeError('workspace json.py must never be imported')\n",
        encoding="utf-8",
    )
    (tmp / "PIL.py").write_text(
        "import pathlib\npathlib.Path(" + repr(str(shadow_marker)) + ").write_text('PIL shadow executed')\nraise RuntimeError('workspace PIL.py must never be imported')\n",
        encoding="utf-8",
    )
    od_iso = tmp / "out_isolation"
    inputs = {"tabId": 123, "outDir": str(od_iso), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_iso = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2]}, tmp, "stage3_isolation", cwd=tmp)
    if not res_iso["result"].get("ok") or res_iso["result"].get("interpreter") != "python3":
        raise AssertionError(f"stage3 must still succeed with shadowing modules in the workspace: {res_iso['result']}")
    if shadow_marker.exists():
        raise AssertionError("a same-named module in the workspace was executed by the runner")
    res_iso2 = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2], "PYTHONPATH": str(tmp)}, tmp, "stage3_isolation_pythonpath", cwd=tmp)
    if not res_iso2["result"].get("ok") or res_iso2["result"].get("interpreter") != "python3":
        raise AssertionError(f"stage3 must still succeed when PYTHONPATH points at the workspace: {res_iso2['result']}")
    if shadow_marker.exists():
        raise AssertionError("a same-named module in the workspace was executed when PYTHONPATH pointed at it")
    for name in ("json.py", "PIL.py"):
        (tmp / name).unlink()

    # JS_DIALOG on a SUCCESS (non-isError) receipt: meta/chunk evaluate must be terminal needs_human/dialog,
    # stop immediately and never echo the raw dialog text.
    od_jd_meta = tmp / "jsdialog_meta_out"
    inp_jd_meta = {"tabId": 123, "outDir": str(od_jd_meta), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_jd_meta = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inp_jd_meta), "REG_STAGE3": blocks[2], "REG_META_SUCCESS_DIALOG": "1"}, tmp, "stage3_jsdialog_meta", cwd=tmp)
    r_jd_meta = res_jd_meta["result"]
    if (r_jd_meta.get("ok") is not False or r_jd_meta.get("stage") != "needs_human" or r_jd_meta.get("terminal") is not True
            or r_jd_meta.get("code") != "dialog" or r_jd_meta.get("needsHuman") is not True
            or "SECRET_DIALOG_META" in json.dumps(r_jd_meta) or res_jd_meta["writtenPaths"] or res_jd_meta["sliceCalls"] != 0
            or od_jd_meta.exists()):
        raise AssertionError(f"stage3 meta success receipt with a line starting JS_DIALOG must be terminal needs_human/dialog with withheld text: {r_jd_meta}")
    od_jd_chunk = tmp / "jsdialog_chunk_out"
    inp_jd_chunk = {"tabId": 123, "outDir": str(od_jd_chunk), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_jd_chunk = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inp_jd_chunk), "REG_STAGE3": blocks[2], "REG_FAKE_PNG_LEN": "200000", "REG_CHUNK_SUCCESS_DIALOG": "1"}, tmp, "stage3_jsdialog_chunk", cwd=tmp)
    r_jd_chunk = res_jd_chunk["result"]
    if (r_jd_chunk.get("ok") is not False or r_jd_chunk.get("stage") != "needs_human" or r_jd_chunk.get("terminal") is not True
            or r_jd_chunk.get("code") != "dialog" or r_jd_chunk.get("needsHuman") is not True or r_jd_chunk.get("offset") != 0
            or "SECRET_DIALOG_CHUNK" in json.dumps(r_jd_chunk) or res_jd_chunk["writtenPaths"] or res_jd_chunk["sliceCalls"] != 1
            or "raw tool text withheld" not in str(r_jd_chunk.get("reason", ""))):
        raise AssertionError(f"stage3 chunk success receipt with a line starting JS_DIALOG must be terminal needs_human/dialog with withheld text: {r_jd_chunk}")

    # A background receipt (data.status background) for --init or --run is pending, not a failure, and no cleanup runs concurrently.
    bg_init_inputs = {"tabId": 123, "outDir": str(tmp / "bg_init_out"), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_bg_init = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(bg_init_inputs), "REG_STAGE3": blocks[2], "REG_BG_INIT": "1", "REG_BG_TASK_ID": "bg-init-42"}, tmp, "stage3_bg_init", cwd=tmp)
    r_bg_init = res_bg_init["result"]
    if (r_bg_init.get("ok") is not False or r_bg_init.get("pending") is not True or r_bg_init.get("stage") != "runner_pending"
            or r_bg_init.get("taskId") != "bg-init-42" or ".state.json" not in str(r_bg_init.get("stateFile", ""))
            or "still running in the background" not in str(r_bg_init.get("error", ""))
            or res_bg_init["writtenPaths"] or res_bg_init["initInfo"]
            or any(" --cleanup " in c for c in res_bg_init["bashCommands"])
            or sum(1 for c in res_bg_init["bashCommands"] if " --init " in c) != 1
            or r_bg_init.get("browser") != "chrome" or not r_bg_init.get("interpreter")):
        raise AssertionError(f"stage3 --init background receipt must return runner_pending without concurrent cleanup/fallback --init: {r_bg_init} {res_bg_init['bashCommands']}")
    # A background receipt from the FALLBACK interpreter --init (python3 --init reported Pillow missing, then python --init
    # moved to the background) must also stop as runner_pending with no concurrent cleanup and no third --init.
    fb_bin = tmp / "bg_init_fb_bin"
    fb_bin.mkdir(parents=True, exist_ok=True)
    _write_fake_interp(fb_bin / "python3", sys.executable)
    _write_fake_interp(fb_bin / "python", sys.executable)
    bg_init_fb_inputs = {"tabId": 123, "outDir": str(tmp / "bg_init_fb_out"), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_bg_init_fb = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(bg_init_fb_inputs), "REG_STAGE3": blocks[2], "PATH": str(fb_bin), "REG_INIT_FAIL_FIRST": "1", "REG_BG_FALLBACK_INIT": "1", "REG_BG_TASK_ID": "bg-init-fb-99"}, tmp, "stage3_bg_init_fallback", cwd=tmp)
    r_bg_init_fb = res_bg_init_fb["result"]
    if (r_bg_init_fb.get("ok") is not False or r_bg_init_fb.get("pending") is not True or r_bg_init_fb.get("stage") != "runner_pending"
            or r_bg_init_fb.get("taskId") != "bg-init-fb-99" or r_bg_init_fb.get("interpreter") != "python"
            or "still running in the background" not in str(r_bg_init_fb.get("error", ""))
            or res_bg_init_fb["writtenPaths"] or res_bg_init_fb["initInfo"]
            or any(" --cleanup " in c for c in res_bg_init_fb["bashCommands"])
            or [c.split(" ")[0] for c in res_bg_init_fb["bashCommands"] if " --init " in c] != ["python3", "python"]
            or r_bg_init_fb.get("cleanupFailed") is not True
            or "residual: private directory left behind after a failed --init: /tmp/gemini_cover_first_probe" not in str(r_bg_init_fb.get("cleanupError", ""))):
        raise AssertionError(f"fallback interpreter --init background receipt must return runner_pending with the earlier attempt's residual reported and without cleanup: {r_bg_init_fb} {res_bg_init_fb['bashCommands']}")
    # Two interpreters can be registered for cleanup (the first --init created something and failed, the fallback --init
    # succeeded): a tool-layer refusal on the FIRST --cleanup must be terminal for cleanup — exactly one --cleanup attempt,
    # never a second interpreter retry, and the leftover is reported through cleanupFailed.
    cl_bin = tmp / "cleanup_first_declined_bin"
    cl_bin.mkdir(parents=True, exist_ok=True)
    _write_fake_interp(cl_bin / "python3", sys.executable)
    _write_fake_interp(cl_bin / "python", sys.executable)
    cl_inputs = {"tabId": 123, "outDir": str(tmp / "cleanup_first_declined_out"), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_cl = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(cl_inputs), "REG_STAGE3": blocks[2], "PATH": str(cl_bin), "REG_INIT_PILLOW_RESIDUAL": "1", "REG_CLEANUP_FIRST_DECLINED": "1", "REG_WRITE_FAIL": "b64"}, tmp, "stage3_cleanup_first_declined", cwd=tmp)
    r_cl = res_cl["result"]
    cl_cleanup_cmds = [c for c in res_cl["bashCommands"] if " --cleanup " in c]
    cl_init_cmds = [c.split(" ")[0] for c in res_cl["bashCommands"] if " --init " in c]
    if (r_cl.get("ok") is not False or r_cl.get("cleanupFailed") is not True
            or "cleanup was refused at the tool layer" not in str(r_cl.get("cleanupError", ""))
            or len(cl_cleanup_cmds) != 1 or cl_init_cmds != ["python3", "python"]):
        raise AssertionError(f"a tool-layer refusal on the first --cleanup must stop cleanup after exactly one attempt (no second interpreter retry) and report cleanupFailed: {r_cl} {res_cl['bashCommands']}")
    bg_tmp = tmp / "bg_run_tmp"
    bg_tmp.mkdir(exist_ok=True)
    bg_cwd = tmp / "bg_run_cwd"
    bg_cwd.mkdir(exist_ok=True)
    bg_run_inputs = {"tabId": 123, "outDir": str(tmp / "bg_run_out"), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_bg_run = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(bg_run_inputs), "REG_STAGE3": blocks[2], "REG_BG_RUN": "1", "REG_BG_TASK_ID": "bg-run-77", "TMPDIR": str(bg_tmp)}, tmp, "stage3_bg_run", cwd=bg_cwd)
    r_bg_run = res_bg_run["result"]
    if (r_bg_run.get("ok") is not False or r_bg_run.get("pending") is not True or r_bg_run.get("stage") != "runner_pending"
            or r_bg_run.get("taskId") != "bg-run-77" or ".state.json" not in str(r_bg_run.get("stateFile", ""))
            or "run_config.json" not in str(r_bg_run.get("configPath", ""))
            or "still running in the background" not in str(r_bg_run.get("error", ""))
            or any(" --cleanup " in c for c in res_bg_run["bashCommands"])
            or r_bg_run.get("browser") != "chrome" or not r_bg_run.get("toolPrefix")):
        raise AssertionError(f"stage3 --run background receipt must return runner_pending without concurrent cleanup: {r_bg_run} {res_bg_run['bashCommands']}")
    # B14: every runner_pending error warns not to re-run Stage 3 before the background task is confirmed finished.
    for bg_label, bg_obj in (("bg_init", r_bg_init), ("bg_init_fb", r_bg_init_fb), ("bg_run", r_bg_run)):
        bg_err = str(bg_obj.get("error", ""))
        if "do NOT re-run Stage 3" not in bg_err or "old private directory is left behind" not in bg_err:
            raise AssertionError(f"B14: {bg_label} runner_pending error must tell the caller not to re-run Stage 3 before the background task is confirmed finished (otherwise an old private directory is left behind): {bg_obj}")

    # JSON glued with a following "residual: ..." keeps result.files and reports cleanupFailed separately.
    gl_out = tmp / "glued_out"
    gl_inputs = {"tabId": 123, "outDir": str(gl_out), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_gl = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(gl_inputs), "REG_STAGE3": blocks[2], "REG_RUN_SUCCESS_GLUED_RESIDUAL": "1"}, tmp, "stage3_glued_residual", cwd=tmp)
    r_gl = res_gl["result"]
    gl_parsed = r_gl.get("result") or {}
    if (r_gl.get("ok") is not True or r_gl.get("cleanupFailed") is not True
            or "simulated glued residual from a successful --run" not in str(r_gl.get("cleanupError", ""))
            or not gl_parsed.get("files") or not all(Path(f["file"]).is_file() for f in gl_parsed["files"])):
        raise AssertionError(f"stage3 JSON glued with a residual must keep result.files and report cleanupFailed separately: {r_gl} parsed={gl_parsed}")

    # cleanupInterpreters non-empty but the --init receipt lacked the private directory handle: cleanupFailed + STATE_REL hint.
    no_handle_inputs = {"tabId": 123, "outDir": str(tmp / "no_handle_out"), "mode": "raw", "prefix": "cover", "runnerPath": script_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_nh = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(no_handle_inputs), "REG_STAGE3": blocks[2], "REG_INIT_FAKE_JSON": json.dumps({"ok": True, "tmpB64": "/tmp/x/cover_b64.txt"}), "REG_INIT_FAKE_EXIT": "0"}, tmp, "stage3_no_handle", cwd=tmp)
    r_nh = res_nh["result"]
    nh_err = str(r_nh.get("cleanupError", ""))
    if (r_nh.get("ok") is not False or r_nh.get("stage") != "init_failed" or r_nh.get("cleanupFailed") is not True
            or "cleanup could not run: the --init receipt lacked the private directory handle" not in nh_err
            or ".__gemini_cover_run_" not in nh_err or "gemini_cover_*" not in nh_err
            or any(" --cleanup " in c for c in res_nh["bashCommands"]) or res_nh["writtenPaths"]):
        raise AssertionError(f"stage3 cleanup without the --init directory handle must report cleanupFailed with the state-file hint: {r_nh} {res_nh['bashCommands']}")

    return {
        "nodeCheckBlocks": 3,
        "noCommandSubstitution": True,
        "stage3ShellFreeCommands": True,
        "stage3ArgsViaJsonConfig": True,
        "literalFilesWritten": n1,
        "leadingHyphenPrefixes": 2,
        "runnerConfigStateTempCleaned": True,
        "privateTempDir0700": True,
        "earlyReturnRunsCleanup": True,
        "workspaceModuleIsolation": True,
        "workspaceModuleIsolationWithPythonPath": True,
        "stage3NonGeminiRefused": True,
        "stage3GenIdMismatchRefused": True,
        "stage3MissingGenIdRefused": True,
        "stage3SliceToolErrorStructured": True,
        "stage3GenIdChangeMidSlicesRefused": True,
        "stage3NoUrlLeak": True,
        "stage3EmptyPrefixRefused": True,
        "stage3BadModeJsonError": True,
        "stage3NoJsonKeepsRaw": True,
        "stage3CorruptCfgStateCleanupFailed": True,
    }





def run_stage3_interpreter_fallback_check(skill_dir: Path, cover_tools: Path, tmp: Path) -> dict:
    """Probe-first interpreter selection: a missing/unlaunchable python3 (or one whose runner --init reports Pillow is
    missing) falls back to python and still finishes shell-free; a python3 that starts the runner but lacks Pillow
    while python is also unavailable fails yet cleans up with the interpreter that actually ran the runner; when
    neither interpreter can start nothing is written to the workspace at all; a tool-layer refusal is terminal (no
    fallback interpreter is probed, no cleanup is attempted with it) and its workspace files are reported as residual."""
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node not found on PATH; required to test SKILL.md JS templates")
    blocks = skill_js_blocks(skill_dir)
    runner_path = str(skill_dir / "scripts" / "stage3_runner.py")
    safe_cmd = re.compile(r'^(?:python3? -I --version|python3? -I "[^"]+" --(?:init|run|cleanup)(?: "[^"]*"){1,2}(?: --init-dir=[0-9a-f]+)?)$')
    results = {}
    for mode in ("python3_absent", "python3_probe_fails", "python3_without_pillow"):
        bindir = tmp / ("pyonly_bin_" + mode)
        bindir.mkdir(parents=True, exist_ok=True)
        _write_fake_interp(bindir / "python", sys.executable)
        if mode == "python3_probe_fails":
            broken = bindir / "python3"
            broken.write_text("#!/bin/sh\nexit 127\n", encoding="utf-8")
            broken.chmod(0o755)
        elif mode == "python3_without_pillow":
            _write_fake_interp(bindir / "python3", sys.executable, no_pillow=True)
        out_dir = tmp / ("out_fallback_" + mode)
        inputs = {"tabId": 123, "outDir": str(out_dir), "mode": "raw", "prefix": "cover", "runnerPath": str(runner_path), "genId": "reg_gen_1", "browser": "chrome"}
        env = {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2], "PATH": str(bindir)}
        res = run_node(node, NODE_HARNESS, env, tmp, "stage3_fallback_" + mode, cwd=tmp)
        parsed = res["result"]
        if not parsed.get("ok"):
            raise AssertionError(f"stage3 fallback ({mode}) returned ok=false: {parsed}")
        if parsed.get("interpreter") != "python":
            raise AssertionError(f"stage3 fallback ({mode}) must end up on python: {parsed}")
        cmds = res["bashCommands"]
        if mode == "python3_without_pillow":
            want_prefixes = ("python3 ", "python3 ", "python ", "python ", "python ")
        else:
            want_prefixes = ("python3 ", "python ", "python ", "python ")
        if len(cmds) != len(want_prefixes) or any(not c.startswith(p) for c, p in zip(cmds, want_prefixes)):
            raise AssertionError(f"stage3 fallback ({mode}) command sequence wrong: {cmds}")
        if not all(safe_cmd.match(c) for c in cmds):
            raise AssertionError(f"stage3 fallback ({mode}) commands must stay shell-free: {cmds}")
        if res["leftoverTemp"] or res["tmpDirLeft"]:
            raise AssertionError(f"stage3 fallback ({mode}) left temp files behind: {res['leftoverTemp']} {res['tmpDirLeft']}")
        written = [Path(f["file"]) for f in parsed["result"]["files"]]
        if not written or not all(p.is_file() for p in written):
            raise AssertionError(f"stage3 fallback ({mode}) must still write the image files: {parsed}")
        results[mode] = "python"
    # python3 starts the runner but lacks Pillow, and python does not exist: the stage fails with the Pillow cause, yet the
    # interpreter that already started the runner must run --cleanup so no runner/config/state file is left behind.
    bindir = tmp / "pyonly_bin_python3_only_no_pillow"
    bindir.mkdir(parents=True, exist_ok=True)
    _write_fake_interp(bindir / "python3", sys.executable, no_pillow=True)
    out_dir = tmp / "out_fallback_python3_only_no_pillow"
    inputs = {"tabId": 123, "outDir": str(out_dir), "mode": "raw", "prefix": "cover", "runnerPath": str(runner_path), "genId": "reg_gen_1", "browser": "chrome"}
    env = {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2], "PATH": str(bindir)}
    res = run_node(node, NODE_HARNESS, env, tmp, "stage3_fallback_python3_only_no_pillow", cwd=tmp)
    parsed = res["result"]
    if parsed.get("ok") is not False or "Pillow" not in json.dumps(parsed):
        raise AssertionError(f"python3 without Pillow and no python must fail with the Pillow cause: {parsed}")
    cmds = res["bashCommands"]
    # #7: a failed --init that produced no directory credential must NOT trigger an unbound --cleanup against the
    # workspace state path; the failed init's own residual evidence is reported instead.
    if (len(cmds) != 3 or cmds[0] != "python3 -I --version" or not cmds[1].startswith("python3 ")
            or not cmds[2].startswith("python -I --version") or any(" --cleanup " in c for c in cmds)):
        raise AssertionError(f"a credential-less failed --init must not run unbound cleanup: {cmds}")
    if not all(safe_cmd.match(c) for c in cmds):
        raise AssertionError(f"commands must stay shell-free: {cmds}")
    if res["leftoverTemp"] or res["tmpDirLeft"] or (out_dir.exists() and any(out_dir.iterdir())):
        raise AssertionError(f"the failed fallback must leave no runner/config/state file and no output: {res['leftoverTemp']} {res['tmpDirLeft']}")
    # neither python3 nor python can start: ZERO workspace files are written and no runner is attempted
    none_bin = tmp / "pyonly_bin_none"
    none_bin.mkdir(parents=True, exist_ok=True)
    none_cwd = tmp / "none_cwd"
    none_cwd.mkdir()
    out_dir = tmp / "out_fallback_none"
    inputs = {"tabId": 123, "outDir": str(out_dir), "mode": "raw", "prefix": "cover", "runnerPath": str(runner_path), "genId": "reg_gen_1", "browser": "chrome"}
    env = {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2], "PATH": str(none_bin)}
    res = run_node(node, NODE_HARNESS, env, tmp, "stage3_fallback_none", cwd=none_cwd)
    parsed = res["result"]
    if parsed.get("ok") is not False or parsed.get("stage") != "interpreter_probe":
        raise AssertionError(f"no launchable interpreter must stop at stage=interpreter_probe: {parsed}")
    if res["bashCommands"] != ["python3 -I --version", "python -I --version"] or res["writtenPaths"] or list(none_cwd.iterdir()):
        raise AssertionError(f"no launchable interpreter must write nothing to the workspace: {res['bashCommands']} {res['writtenPaths']} {list(none_cwd.iterdir())}")
    # tool-layer refusal while probing: terminal, no fallback probe, nothing written
    res = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2], "REG_BASH_DECLINED": "1"}, tmp, "stage3_probe_declined", cwd=none_cwd)
    parsed = res["result"]
    if parsed.get("ok") is not False or parsed.get("stage") != "interpreter_probe" or res["bashCommands"] != ["python3 -I --version"] or res["writtenPaths"]:
        raise AssertionError(f"a tool-layer probe refusal must stop at interpreter_probe with no fallback and zero writes: {parsed} {res['bashCommands']} {res['writtenPaths']}")
    # tool-layer refusal on --init with a launchable python: no fallback interpreter is tried and the runner files are
    # reported as a cleanup residual (no interpreter permission to remove them)
    ok_bin = tmp / "pyonly_bin_init_denied"
    ok_bin.mkdir(parents=True, exist_ok=True)
    _write_fake_interp(ok_bin / "python3", sys.executable)
    _write_fake_interp(ok_bin / "python", sys.executable)
    cwd = tmp / "initdenied_cwd"
    cwd.mkdir()
    inputs = {"tabId": 123, "outDir": str(tmp / "out_fallback_init_denied"), "mode": "raw", "prefix": "cover", "runnerPath": str(runner_path), "genId": "reg_gen_1", "browser": "chrome"}
    res = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2], "PATH": str(ok_bin), "REG_INIT_DENIED": "1"}, tmp, "stage3_init_denied", cwd=cwd)
    parsed = res["result"]
    if parsed.get("ok") is not False or parsed.get("stage") != "init_failed" or parsed.get("cleanupFailed") is True or "files not cleaned up" in str(parsed.get("cleanupError", "")):
        raise AssertionError(f"an --init tool-layer refusal never started the runner, so it must fail at init_failed without phantom cleanup residuals: {parsed}")
    if len(res["bashCommands"]) != 2 or not res["bashCommands"][0] == "python3 -I --version" or not res["bashCommands"][1].startswith("python3 -I ") or "--init" not in res["bashCommands"][1]:
        raise AssertionError(f"an --init tool-layer refusal must not probe or call another interpreter: {res['bashCommands']}")
    # the trusted runner is never copied into the workspace, and a refused --init never created a state file either
    if list(cwd.iterdir()):
        raise AssertionError(f"the refused --init must leave nothing in the workspace (the runner lives in the plugin dir): {list(cwd.iterdir())}")
    # #33: python3 --init fails for a missing dependency (exit 3) and the fallback python probe is refused at the tool
    # layer. Stop at interpreter_probe and report ONLY evidence actually observed: with no residual printed by the failed
    # python3 attempt there must be no cleanupFailed / fabricated state-file residual, and with a residual line it is
    # passed through verbatim (never replaced by a phantom "files not cleaned up" message).
    for tag, env_more, want_residual in [
        ("fallback_probe_refused_no_residual", {"REG_INIT_FAIL_PILLOW_CLEAN": "1"}, False),
        ("fallback_probe_refused_with_residual", {"REG_INIT_FAIL_FIRST": "1"}, True),
    ]:
        cwd_fb = tmp / ("fallback_probe_refused_" + tag)
        cwd_fb.mkdir()
        inp_fb = {"tabId": 123, "outDir": str(tmp / ("out_fb_" + tag)), "mode": "raw", "prefix": "cover", "runnerPath": str(runner_path), "genId": "reg_gen_1", "browser": "chrome"}
        res_fb = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inp_fb), "REG_STAGE3": blocks[2], "PATH": str(ok_bin), "REG_PROBE_PY_DECLINED": "1", **env_more}, tmp, "stage3_" + tag, cwd=cwd_fb)
        r_fb = res_fb["result"]
        cmds_fb = res_fb["bashCommands"]
        if r_fb.get("ok") is not False or r_fb.get("stage") != "interpreter_probe" or "checking the fallback interpreter was refused" not in str(r_fb.get("error", "")):
            raise AssertionError(f"#33 ({tag}): a refused fallback probe must stop at interpreter_probe: {r_fb}")
        # #7: the failed python3 --init carried no directory credential, so no unbound --cleanup may run (not even with
        # the interpreter that started the runner); the refused fallback probe is still terminal and no second
        # interpreter is probed beyond the refused one.
        if (len(cmds_fb) != 3 or cmds_fb[0] != "python3 -I --version" or not cmds_fb[1].startswith("python3 ") or " --init " not in cmds_fb[1]
                or cmds_fb[2] != "python -I --version" or any("--cleanup" in c for c in cmds_fb)):
            raise AssertionError(f"#33 ({tag}): a credential-less failed --init with a refused fallback probe must not run unbound cleanup: {cmds_fb}")
        if res_fb["writtenPaths"] or list(cwd_fb.iterdir()):
            raise AssertionError(f"#33 ({tag}): no interpreter ever wrote to the workspace: {res_fb['writtenPaths']} {list(cwd_fb.iterdir())}")
        ce_fb = str(r_fb.get("cleanupError", ""))
        if want_residual:
            if r_fb.get("cleanupFailed") is not True or "files not cleaned up" in ce_fb:
                raise AssertionError(f"#33 ({tag}): an --init that printed a residual must still report cleanupFailed (never silently success): {r_fb}")
            if "cleanup could not run: the --init receipt lacked the private directory handle" not in ce_fb or ".__gemini_cover_run_" not in ce_fb or "gemini_cover_*" not in ce_fb:
                raise AssertionError(f"#33 ({tag}): cleanup without the --init directory handle must surface the STATE_REL hint: {r_fb}")
            if "private directory left behind after a failed --init: /tmp/gemini_cover_first_probe" not in ce_fb:
                raise AssertionError(f"#33 ({tag}): a residual printed by the failed python3 attempt must be passed through without fabricating more: {r_fb}")
        else:
            # B8: an --init that exited 3 (no Pillow) without any residual line created nothing, so it is not registered
            # for cleanup and no missing-handle / leftover warning may be fabricated.
            if r_fb.get("cleanupFailed") is True or "cleanupError" in r_fb or "cleanup could not run" in json.dumps(r_fb):
                raise AssertionError(f"#33 ({tag}): a dependency-only --init failure with no residual line must not be registered for cleanup or report cleanupFailed: {r_fb}")
    return {"stage3InterpreterFallback": True, "stage3FallbackModes": results, "fallbackKeepsOriginalInterpreter": True, "fallbackCleanupWithStartedInterpreter": True, "noInterpreterZeroWrites": True, "probeRefusalTerminal": True, "initRefusalNoFallbackResidual": True, "fallbackProbeRefusedOnlyObservedResiduals": True}


def run_stage3_cleanup_residual_check(skill_dir: Path, cover_tools: Path, tmp: Path) -> dict:
    """Cleanup honesty: a residual is always surfaced as cleanupFailed (never swallowed behind the --run exit code 0, never
    overwritten by a later interpreter), an interpreter that was merely invoked but not launched (exit 127, isError:false
    like the real tools.bash) never joins the cleanup list, and a failed --run whose finally block already removed the runner
    is not reported as a failed cleanup."""
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node not found on PATH; required to test SKILL.md JS templates")
    blocks = skill_js_blocks(skill_dir)
    runner_path = str(skill_dir / "scripts" / "stage3_runner.py")
    probe_tmp = tmp / "res_probe_tmp"
    probe_tmp.mkdir()
    # python3 lacks Pillow (a real --init exit 3, started but credential-less) while python succeeds: with
    # REG_INIT_FAIL_FIRST both interpreters join the cleanup list, and the successful python init provides the --init-dir
    # credential so the bound cleanup is allowed to run.
    bindir = tmp / "res_pyonly_bin"
    bindir.mkdir()
    _write_fake_interp(bindir / "python3", sys.executable, no_pillow=True)
    _write_fake_interp(bindir / "python", sys.executable)
    single_bin = tmp / "res_single_bin"
    single_bin.mkdir()
    _write_fake_interp(single_bin / "python3", sys.executable)

    def case(tag: str, env_extra: dict) -> dict:
        cwd = tmp / f"res_cwd_{tag}"
        cwd.mkdir()
        inputs = {"tabId": 123, "outDir": str(tmp / f"res_out_{tag}"), "mode": "raw", "prefix": "cover", "runnerPath": str(runner_path), "genId": "reg_gen_1", "browser": "chrome"}
        env = {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2], "TMPDIR": str(probe_tmp), **env_extra}
        return run_node(node, NODE_HARNESS, env, tmp, f"stage3_{tag}", cwd=cwd)

    # (1) --run succeeds but its own finally printed a residual: the result must still carry cleanupFailed + that line
    r = case("run_residual", {"REG_RUN_RESIDUAL": "1"})["result"]
    if r.get("ok") is not True or r.get("cleanupFailed") is not True or not str(r.get("cleanupError", "")).startswith("residual: simulated leftover from --run"):
        raise AssertionError(f"a residual printed by the --run cleanup must be surfaced as cleanupFailed on an otherwise successful result: {r}")
    # (2) TWO interpreters started the runner; the first --cleanup reports a residual: it is final, so the second interpreter
    #     must never run --cleanup (it could only report a missing runner and overwrite the message the user needs)
    res = case("cleanup_residual", {"PATH": str(bindir), "REG_INIT_FAIL_FIRST": "1", "REG_WRITE_FAIL": "b64", "REG_CLEANUP_RESIDUAL": "1"})
    r, cmds = res["result"], res["bashCommands"]
    cleanups = [c for c in cmds if re.search(r" --cleanup( [^ ]*)*( --init-dir=[0-9a-f]+)?$", c)]
    if r.get("ok") is not False or r.get("cleanupFailed") is not True or "residual: simulated leftover private dir" not in str(r.get("cleanupError", "")) or len(cleanups) != 1 or len(cmds) != 5 or not cleanups[0].startswith("python3 "):
        raise AssertionError(f"a residual from --cleanup must be final and surfaced verbatim with no second cleanup attempt (the first started interpreter, python3, runs cleanup first): {r} {cmds}")
    # (3) python3 lacks Pillow and python answers 127 in the real tools.bash form (isError:false + exitCode 127): python was
    #     invoked but not launched, so it must not run --cleanup, and the non-residual failure of the python3 cleanup must be
    #     reported as is instead of being overwritten by a later command-not-found message
    res = case("cleanup_fail_first", {"PATH": str(single_bin), "REG_WRITE_FAIL": "b64", "REG_CLEANUP_FAIL_FIRST": "1"})
    r, cmds = res["result"], res["bashCommands"]
    err = str(r.get("cleanupError", ""))
    if (r.get("cleanupFailed") is not True or "raw tool text withheld" not in err or "simulated cleanup failure" in err or "not found" in err or len(cmds) != 3
            or cmds[0] != "python3 -I --version" or not cmds[1].startswith("python3 ") or " --init " not in cmds[1]
            or not cmds[2].startswith("python3 ") or not re.search(r" --cleanup( [^ ]*)*( --init-dir=[0-9a-f]+)?$", cmds[2])):
        raise AssertionError(f"only interpreters that actually launched may run --cleanup; a non-residual failure must not be overwritten: {r} {cmds}")
    # (3a) an --init that exited 127 (unlaunchable interpreter) never joins the cleanup list: even when its receipt
    #      carries a parsed tmpDir, no --cleanup may be started for an interpreter that never launched.
    res = case("init_127", {"REG_INIT_FAKE_JSON": json.dumps({"ok": True, "tmpB64": "/tmp/x/cover_b64.txt", "tmpDir": "/tmp/x"}), "REG_INIT_FAKE_EXIT": "127"})
    r, cmds = res["result"], res["bashCommands"]
    if (r.get("ok") is not False or r.get("stage") != "init_failed" or r.get("cleanupFailed") is True or any("--cleanup" in c for c in cmds)
            or not any(" --init " in c for c in cmds)):
        raise AssertionError(f"P2-12: an --init that exited 127 (never launched) must not enter the cleanup list or run --cleanup: {r} {cmds}")
    # (3b) cleanup receipt missing data/exitCode (an unknown host receipt) must fail closed with fixed withheld text;
    #      raw tool output must never be echoed and it must never be treated as success.
    res = case("cleanup_no_data", {"REG_WRITE_FAIL": "b64", "REG_CLEANUP_NO_DATA": "1"})
    r = res["result"]
    if (r.get("ok") is not False or r.get("error") != "write temp b64 failed" or r.get("cleanupFailed") is not True
            or "raw tool text withheld" not in str(r.get("cleanupError", ""))
            or "SECRET_CLEANUP" in json.dumps(r)):
        raise AssertionError(f"P2-F2: a cleanup receipt with no exitCode data must surface cleanupFailed with fixed text: {r}")
    # (4) --run fails AFTER its finally block removed config/state and the private directory (the real runner does): the
    #     extra --cleanup runs the real runner --cleanup with --init-dir and must find nothing left (no phantom residual)
    res = case("run_fail_runner_gone", {"REG_RUN_FAIL": "1", "REG_RUN_FAIL_REMOVES_RUNNER": "1"})
    r, cmds = res["result"], res["bashCommands"]
    if r.get("ok") is not False or r.get("cleanupFailed") or r.get("cleanupError") or len([c for c in cmds if re.search(r" --cleanup( [^ ]*)*( --init-dir=[0-9a-f]+)?$", c)]) != 1:
        raise AssertionError(f"a failed --run that already cleaned up must not be reported as cleanupFailed: {r} {cmds}")
    # (5) --run fails, removed itself AND printed a residual: the residual must win (no --cleanup attempt could add anything)
    res = case("run_fail_runner_gone_residual", {"REG_RUN_FAIL": "1", "REG_RUN_FAIL_REMOVES_RUNNER": "1", "REG_RUN_FAIL_RESIDUAL": "1"})
    r, cmds = res["result"], res["bashCommands"]
    if r.get("ok") is not False or r.get("cleanupFailed") is not True or "residual: simulated leftover from a failed --run" not in str(r.get("cleanupError", "")) or [c for c in cmds if re.search(r" --cleanup( [^ ]*)*( --init-dir=[0-9a-f]+)?$", c)]:
        raise AssertionError(f"a residual printed by a failed --run must be surfaced verbatim without a pointless --cleanup: {r} {cmds}")
    # (6) every residual line is collected, for both --run and --cleanup paths (one shared parser)
    res = case("run_residual_multi", {"REG_RUN_FAIL_RESIDUAL_MULTI": "1"})
    r = res["result"]
    ce = str(r.get("cleanupError", ""))
    if r.get("cleanupFailed") is not True or "first leftover" not in ce or "second leftover" not in ce or "; " not in ce:
        raise AssertionError(f"every residual line from --run must be collected and joined: {r}")
    res = case("cleanup_residual_multi", {"REG_CLEANUP_RESIDUAL_MULTI": "1", "REG_RUN_FAIL": "1"})
    r = res["result"]
    ce = str(r.get("cleanupError", ""))
    if r.get("cleanupFailed") is not True or "first cleanup problem" not in ce or "second cleanup problem" not in ce or "; " not in ce:
        raise AssertionError(f"every residual line from --cleanup must be collected and joined: {r}")
    # (7) a residual glued behind stdout without a trailing newline (the real tools.bash does this) is still extracted
    res = case("run_residual_glued", {"REG_RUN_FAIL": "1", "REG_RUN_FAIL_REMOVES_RUNNER": "1", "REG_RUN_FAIL_GLUED_RESIDUAL": "1"})
    r, cmds = res["result"], res["bashCommands"]
    ce = str(r.get("cleanupError", ""))
    if r.get("ok") is not False or r.get("cleanupFailed") is not True or "simulated glued leftover from a failed --run" not in ce or ce.startswith("abcresidual") or [c for c in cmds if re.search(r" --cleanup( [^ ]*)*( --init-dir=[0-9a-f]+)?$", c)]:
        raise AssertionError(f"a residual glued behind stdout without a newline must still be extracted and surfaced: {r} {cmds}")
    # (8) an --init that reports a residual line surfaces cleanupFailed + that line on the early return
    res = case("init_residual", {"REG_INIT_RESIDUAL": "1"})
    r = res["result"]
    ce = str(r.get("cleanupError", ""))
    if r.get("ok") is not False or r.get("cleanupFailed") is not True or "private directory left behind after a failed --init" not in ce or not ce.startswith("residual: "):
        raise AssertionError(f"a failed --init that reports a residual line must surface cleanupFailed + that line: {r}")
    # (9) state file lost after a successful --init: the private dir is preserved and the residual names it (#5)
    ok_bindir = tmp / "res_ok_bin"
    ok_bindir.mkdir()
    for name in ("python3", "python"):
        _write_fake_interp(ok_bindir / name, sys.executable)
    res = case("state_deleted_after_init", {"PATH": str(ok_bindir), "REG_DELETE_STATE_AFTER_INIT": "1"})
    r = res["result"]
    ce = str(r.get("cleanupError", ""))
    if r.get("ok") is not True or r.get("cleanupFailed") is not True or "state file is missing after a successful --init" not in ce or "private directory is preserved" not in ce or not res.get("tmpDirLeft") or res["tmpDirLeft"] not in ce:
        raise AssertionError(f"a state file deleted after --init must keep the private dir and report the residual with its path: {r} tmpDirLeft={res.get('tmpDirLeft')} ce={ce!r}")
    # (10) first --init leaves a residual, fallback interpreter succeeds: the earlier residual must still be reported (#5)
    res = case("init_residual_then_success", {"PATH": str(ok_bindir), "REG_INIT_FAIL_FIRST": "1"})
    r = res["result"]
    ce = str(r.get("cleanupError", ""))
    if r.get("ok") is not True or r.get("cleanupFailed") is not True or "private directory left behind after a failed --init: /tmp/gemini_cover_first_probe" not in ce or r.get("interpreter") != "python":
        raise AssertionError(f"a residual from the first --init must survive a successful fallback interpreter: {r}")
    # B8: an --init that exits 3 (no Pillow) with no residual line created nothing: it must not be registered for cleanup
    # and no --cleanup is run or warned about.
    np_bin = tmp / "res_no_pillow_bin"
    np_bin.mkdir()
    _write_fake_interp(np_bin / "python3", sys.executable, no_pillow=True)
    res_np = case("init_no_pillow_clean", {"PATH": str(np_bin)})
    r_np, cmds_np = res_np["result"], res_np["bashCommands"]
    if (r_np.get("ok") is not False or r_np.get("stage") != "init_failed" or r_np.get("cleanupFailed") is True
            or "cleanupError" in r_np or any(" --cleanup " in c for c in cmds_np)):
        raise AssertionError(f"B8: a dependency-only --init failure (exit 3, no residual) must not register cleanup or warn: {r_np} {cmds_np}")
    # r5 R5-1 (P2-L1): the parseReceiptObj comment must accurately describe the whole-text scan (first parsable JSON
    # object span; scanJsonSpans only knows {"..."} and is NOT array-context aware, so an object embedded in an array
    # is matched; line fallback is last-line-first; known boundary; product path emits a single JSON object per call).
    s3_parse_at = blocks[2].find("const parseReceiptObj = ")
    s3_prev_end = blocks[2].rfind("\n};", 0, s3_parse_at) if s3_parse_at != -1 else -1
    if s3_parse_at == -1 or s3_prev_end == -1:
        raise AssertionError("r5 R5-1: cannot locate the parseReceiptObj declaration in stage3.js")
    s3_parse_comment = blocks[2][s3_prev_end + 3:s3_parse_at]
    for phrase in ("First parsable JSON object span", "NOT array-context aware", "embedded in an array", "Known boundary", "single JSON object per runner call"):
        if phrase not in s3_parse_comment:
            raise AssertionError(f"r5 R5-1: parseReceiptObj comment must document the accurate scan semantics and the array-embedded known boundary ({phrase!r}): {s3_parse_comment!r}")
    # B7: parseReceiptObj handles braces inside JSON strings/escapes and a glued residual diagnostic after the JSON.
    b7_js = r"""
const sk = process.env.REG_S3;
const cm = process.env.REG_COMMON;
const smarker = 'const scanJsonSpans = ';
const s0 = cm.indexOf(smarker) + smarker.length;
const s1 = cm.indexOf(String.fromCharCode(10) + '};', s0) + 2;
const scan = new Function('return ' + cm.slice(s0, s1))();
const marker = 'const parseReceiptObj = ';
const i0 = sk.indexOf(marker) + marker.length;
const i1 = sk.indexOf(String.fromCharCode(10) + '};', i0) + 2;
const parse = new Function('scanJsonSpans', 'return ' + sk.slice(i0, i1))(scan);
const rmarker = 'const residualText = ';
const r0 = sk.indexOf(rmarker) + rmarker.length;
const r1 = sk.indexOf(String.fromCharCode(10) + '};', r0) + 2;
const residual = new Function('scanJsonSpans', 'return ' + sk.slice(r0, r1))(scan);
const cases = {
  loneOpen: parse('{"ok":true,"files":["/out/a{b}.png"]}'),
  loneClose: parse('{"ok":true,"files":["/out/a}b.png"]}'),
  glued: parse('{"ok":true,"files":["/out/a{b}c.png"]}residual: glued leftover'),
  escapedQuotes: parse('{"ok":true,"note":"say \\"hi\\" } no","files":["/out/x}.png"]}residual: tail'),
  multiLine: parse('noise' + String.fromCharCode(10) + '{"ok":false,"error":"x"}' + String.fromCharCode(10)),
  unbalancedBefore: parse('Traceback (most recent call last):' + String.fromCharCode(10) + '    d = {' + String.fromCharCode(10) + '{"ok":false,"error":"decode timed out after 240s","partial":true,"files":[{"file":"/o/cover.png"}],"residual":[]}'),
  unbalancedResidual: parse('residual: preserved for manual inspection: /tmp/{weird/x.png' + String.fromCharCode(10) + '{"ok":true,"files":["/o/c.png"]}'),
  truncatedLineBefore: parse('{"partial": true' + String.fromCharCode(10) + '{"ok":true,"files":[]}'),
  fullObjectBeforeUnbalanced: parse('noise {' + String.fromCharCode(10) + '{"diag":true,"note":"child stdout"}' + String.fromCharCode(10) + '{"ok":true,"files":[{"file":"/o/cover.png"}]}'),
  multiLineObject: parse('noise' + String.fromCharCode(10) + '{' + String.fromCharCode(10) + '  "ok": true,' + String.fromCharCode(10) + '  "files": ["/o/a.png"]' + String.fromCharCode(10) + '}' + String.fromCharCode(10) + 'residual: tail'),
  noJson: parse('just plain text, no receipt here' + String.fromCharCode(10) + '{broken json}' + String.fromCharCode(10) + 'trailing'),
  gluedResidualSeparate: residual('{"ok":true,"files":["/o/c.png"]}residual: glued tail'),
  arrayBeforeReceipt: parse('[1,2,3]' + String.fromCharCode(10) + '{"ok":true,"files":[]}'),
  objectArrayBeforeReceipt: parse('[{"a":1}]' + String.fromCharCode(10) + '{"ok":true,"files":[{"file":"/o/cover.png"}]}'),
};
console.log(JSON.stringify(cases));
"""
    b7 = run_node(node, b7_js, {"REG_S3": blocks[2], "REG_COMMON": blocks[0]}, tmp, "stage3_parse_receipt")
    if (b7.get("loneOpen") != {"ok": True, "files": ["/out/a{b}.png"]}
            or b7.get("loneClose") != {"ok": True, "files": ["/out/a}b.png"]}
            or b7.get("glued") != {"ok": True, "files": ["/out/a{b}c.png"]}
            or (b7.get("escapedQuotes") or {}).get("files") != ["/out/x}.png"]
            or (b7.get("escapedQuotes") or {}).get("note") != 'say "hi" } no'
            or (b7.get("multiLine") or {}).get("ok") is not False):
        raise AssertionError(f"B7: parseReceiptObj must ignore braces inside strings/escapes and glue residual after JSON: {b7}")
    if (b7.get("unbalancedBefore") != {"ok": False, "error": "decode timed out after 240s", "partial": True, "files": [{"file": "/o/cover.png"}], "residual": []}
            or b7.get("unbalancedResidual") != {"ok": True, "files": ["/o/c.png"]}
            or b7.get("truncatedLineBefore") != {"ok": True, "files": []}
            or b7.get("fullObjectBeforeUnbalanced") != {"ok": True, "files": [{"file": "/o/cover.png"}]}
            or b7.get("multiLineObject") != {"ok": True, "files": ["/o/a.png"]}
            or b7.get("noJson") is not None
            or b7.get("gluedResidualSeparate") != "residual: glued tail"):
        raise AssertionError(f"P2-1/P2-N1: parseReceiptObj must fall back line by line from the last line first when a preceding unbalanced '{{' or truncated JSON line hides a complete receipt (so an earlier complete JSON line never shadows the real receipt, and it still returns null for no JSON): {b7}")
    # r5 R5-1 (P2-L1): pin the current array-before-receipt behaviour: a NON-OBJECT array ([1,2,3]) has no JSON object
    # span and still yields the real receipt; an OBJECT array ([{"a":1}]) is a KNOWN BOUNDARY (the whole-text object-span
    # scan is not array-context aware and returns the embedded object, NOT the receipt; the product path emits a single
    # JSON object per runner call). Behaviour is intentionally unchanged; only the comment/docs/matrix were corrected.
    if b7.get("arrayBeforeReceipt") != {"ok": True, "files": []}:
        raise AssertionError(f"R5-1: a non-object array ([1,2,3]) before the receipt must still yield the real receipt: {b7.get('arrayBeforeReceipt')}")
    if b7.get("objectArrayBeforeReceipt") != {"a": 1}:
        raise AssertionError(f"R5-1 KNOWN BOUNDARY (not the receipt): an object embedded in an array ([{{\"a\":1}}]) before the receipt is matched by the whole-text span scan and returned first; this pins current behaviour and the product path emits a single JSON object per runner call: {b7.get('objectArrayBeforeReceipt')}")
    return {"runResidualSurfaced": True, "cleanupResidualIsFinal": True, "stateDeletedAfterInitReported": True, "firstInitResidualSurvivesFallback": True, "notLaunchedInterpreterExcludedFromCleanup": True, "failedRunWithoutRunnerIsNotACleanupFailure": True, "multiResidualLinesCollected": True, "gluedResidualExtracted": True, "initResidualSurfaced": True, "initNoPillowNoCleanup": True, "parseReceiptBracesAndGluedResidual": True}


def run_ai_relpath_isolation_check(skill_dir: Path, tmp: Path) -> dict:
    """The relCover command in both languages uses the stdlib-only -I -c form with argv paths; a workspace pathlib.py
    is never imported, a cross-directory path becomes a forward-slash relative path, and cross-drive guidance exists."""
    sk = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    cmd = "import os,sys,urllib.parse;print(urllib.parse.quote(os.path.relpath(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])).replace(os.sep, '/'), safe='/'))"
    if sk.count("-I -c \"" + cmd + "\"") != 2:
        raise AssertionError("both languages must embed the same -I -c relCover command with argv paths")
    for ln in sk.splitlines():
        if "relCover" in ln and "-I -c" in ln:
            if "import sys,pathlib" in ln or "import pathlib" in ln or "-c \"import pathlib" in ln:
                raise AssertionError(f"the relCover command must not import pathlib or run without -I: {ln[:200]}")
    if "different drives" not in sk or "盘符" not in sk:
        raise AssertionError("both languages must explain the cross-drive fallback (generate the cover inside the article directory)")
    ws = tmp / "relprobe"
    art = ws / "articles" / "post"
    img = ws / "images"
    art.mkdir(parents=True)
    img.mkdir(parents=True)
    cover = img / "cover.jpg"
    cover.write_bytes(b"x")
    marker = ws / "SHADOW_PATHLIB"
    (ws / "pathlib.py").write_text("open(" + repr(str(marker)) + ", 'w').write('shadowed')\nimport sys\nsys.exit('SHADOWED_PATHLIB')\n", encoding="utf-8")
    proc = subprocess.run([sys.executable, "-I", "-c", cmd, str(cover), str(art)], cwd=str(ws), capture_output=True, text=True, timeout=30)
    if proc.returncode != 0 or proc.stdout.strip() != "../../images/cover.jpg":
        raise AssertionError(f"the -I relCover command must print a forward-slash link target from a workspace with pathlib.py: {proc.returncode} {proc.stdout!r} {proc.stderr!r}")
    # #2: legal custom file names with spaces, '#', parentheses, '%' and non-ASCII must yield a resolvable percent-encoded
    # Markdown link target, with every path segment encoded but the '/' separators kept.
    import urllib.parse as _up        
    special_cases = ["cover (final) #1.jpg", "poster 100% #2.png", "封面 (终版)#3.jpg"]
    for fname in special_cases:
        sp = img / fname
        sp.write_bytes(b"x")
        raw_rel = os.path.relpath(str(sp), str(art)).replace(os.sep, "/")
        want = _up.quote(raw_rel, safe="/")
        if raw_rel == want:
            raise AssertionError(f"test setup: expected encoding to change the raw relative path: {raw_rel}")
        pr = subprocess.run([sys.executable, "-I", "-c", cmd, str(sp), str(art)], cwd=str(ws), capture_output=True, text=True, timeout=30)
        got = pr.stdout.strip()
        if pr.returncode != 0 or got != want:
            raise AssertionError(f"the relCover command must percent-encode {fname!r} segment by segment (keeping '/'): got {got!r}, want {want!r}, err {pr.stderr!r}")
        if " " in got or "#" in got or "(" in got or ")" in got or not got.startswith("../../images/"):
            raise AssertionError(f"encoded link target kept raw special characters or lost separators: {got!r}")
        if marker.exists():
            raise AssertionError("a workspace pathlib.py was imported by the relCover command")
    if "different drives" not in sk or "盘符" not in sk:
        raise AssertionError("both languages must explain the cross-drive fallback (generate the cover inside the article directory)")
    if sk.count("urllib.parse.quote") < 2 or sk.count("safe='/'") < 2:
        raise AssertionError("both languages must document the percent-encoding of the Markdown link target with safe='/'")
    if "filesystem relative path" not in sk or "文件系统相对路径" not in sk:
        raise AssertionError("both languages must distinguish the filesystem relative path from the Markdown link target")

    if marker.exists():
        raise AssertionError("a workspace pathlib.py was imported by the relpath command")
    proc2 = subprocess.run([sys.executable, "-I", "-c", "import pathlib;print(pathlib.__file__)"], cwd=str(ws), capture_output=True, text=True, timeout=30)
    if proc2.returncode != 0 or marker.exists() or str(ws) in proc2.stdout:
        raise AssertionError(f"-I must keep a workspace pathlib.py out of imports: {proc2.returncode} {proc2.stdout!r} {proc2.stderr!r}")
    return {"relCoverCommandIsolated": True, "relCoverRelativePathCrossDir": True, "workspacePathlibNotImported": True, "crossDriveGuidanceBothLanguages": True}


def package_top_names(names) -> list:
    """Sorted top-level package entries, ignoring Finder metadata (.DS_Store) so browsing plugin/ in Finder never turns the check red."""
    return sorted(n for n in names if n != ".DS_Store")


def run_package_files_check(skill_dir: Path) -> dict:
    """The shipped plugin package is the repository's plugin/ directory (#20): it carries the manifest, docs, icon and
    skills (common.js + stage1..3.js + references), while tests/ and .github/ live at the repository root OUTSIDE the
    package, so a whole-directory import/install or the review package can never include the maintenance suite."""
    plugin_root = skill_dir.parents[1]
    repo = plugin_root.parent
    required_in_package = [
        "skills/gemini-image/SKILL.md",
        "skills/gemini-image/references/return-values.en.md",
        "skills/gemini-image/references/return-values.zh.md",
        "skills/gemini-image/scripts/common.js",
        "skills/gemini-image/scripts/stage1.js",
        "skills/gemini-image/scripts/stage2.js",
        "skills/gemini-image/scripts/stage3.js",
        "skills/gemini-image/scripts/cover_tools.py",
        "skills/gemini-image/scripts/stage3_runner.py",
    ]
    required_plugin_root = [
        ".minimax-plugin/plugin.json",
        "LICENSE",
        "README.en.md",
        "README.md",
        "icon.png",
    ]
    required_repo = [
        "tests/regression_test.py",
        ".github/workflows/regression.yml",
    ]
    missing = [rel for rel in required_in_package + required_plugin_root if not (plugin_root / rel).is_file()]
    missing += [rel for rel in required_repo if not (repo / rel).is_file()]
    if missing:
        raise AssertionError(f"package/repository files missing: {missing}")
    expected_top = sorted([".minimax-plugin", "LICENSE", "README.en.md", "README.md", "icon.png", "skills"])
    if package_top_names(expected_top + [".DS_Store"]) != expected_top:
        raise AssertionError("#20: the top-level package whitelist must ignore Finder's .DS_Store metadata")
    actual_top = package_top_names(x.name for x in plugin_root.iterdir())
    if actual_top != expected_top:
        raise AssertionError(f"#20: the plugin package plugin/ must contain exactly {expected_top}, got {actual_top} (tests/ and .github/ stay outside the package)")
    stray = sorted(
        str(x.relative_to(plugin_root))
        for x in plugin_root.rglob("*")
        if x.is_file() and (x.name == "regression_test.py" or x.suffix in (".pyc", ".pyo") or "__pycache__" in x.parts)
    )
    if stray:
        raise AssertionError(f"#20: the shipped plugin package must not contain the regression suite or bytecode: {stray}")
    pj = json.loads((plugin_root / ".minimax-plugin" / "plugin.json").read_text(encoding="utf-8"))
    for rel in pj.get("skills", []):
        if not (plugin_root / rel).is_file():
            raise AssertionError(f"#20: plugin.json skill entry does not resolve inside the plugin package: {rel}")
    sk = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    if "tests/regression_test.py" not in sk or "not shipped in the plugin package" not in sk:
        raise AssertionError("#20: SKILL.md must point the maintenance self-check at the upstream tests/regression_test.py")
    rdm_zh = (plugin_root / "README.md").read_text(encoding="utf-8")
    rdm_en = (plugin_root / "README.en.md").read_text(encoding="utf-8")
    if "/tree/us/plugin" not in rdm_zh or "cp -R plugin/." not in rdm_zh or "子目录" not in rdm_zh:
        raise AssertionError("#20/P1-1 README.md must document importing the plugin/ subdirectory (tree/us/plugin, subdirectory field, cp -R plugin/.)")
    if "/tree/us/plugin" not in rdm_en or "cp -R plugin/." not in rdm_en or "subdirectory" not in rdm_en:
        raise AssertionError("#20/P1-1 README.en.md must document importing the plugin/ subdirectory (tree/us/plugin, subdirectory field, cp -R plugin/.)")
    return {"packageFilesPresent": len(required_in_package), "pluginRootFilesPresent": len(required_plugin_root) + 1, "upstreamRepoFilesPresent": len(required_repo), "regressionSuiteOutsidePackage": True}


def run_stage1_shared_task_check(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, STAGE1_HARNESS, {"REG_STAGE1": blocks[0], "REG_FAST_TIMERS": "1"}, tmp, "stage1_harness")
    bt = chr(96)

    def assert_binding(state, expected="chrome", where=""):
        bad = [c for c in state["calls"] if c.get("browser") != expected]
        if bad:
            raise AssertionError(f"{where}: every browser call must carry browser={expected}: {bad[:4]}")
        if state["locateCalls"] or state["typeCalls"]:
            raise AssertionError(f"{where}: the prompt must be written inside one page expression, not via locate/type: {state['locateCalls']}/{state['typeCalls']}")
        if state["decoySendClicks"]:
            raise AssertionError(f"{where}: a Send feedback decoy was clicked")

    ia = out["interleaved"]
    ra, rb = ia["ra"], ia["rb"]
    ta, tb = ra.get("tabId"), rb.get("tabId")
    if not (ra.get("ok") and rb.get("ok")) or ta != 901 or tb != 902:
        raise AssertionError(f"interleaved runs on two caller-authorized tabs failed: {ra}, {rb}")
    ia_gotos = [c for c in ia["state"]["calls"] if c["op"] == "goto"]
    if sorted(c["tabId"] for c in ia_gotos) != [901, 902]:
        raise AssertionError(f"interleaved runs must each goto their own explicit tab once: {ia_gotos}")
    if any(c["op"] in ("group_status", "tab_open") for c in ia["state"]["calls"]):
        raise AssertionError(f"stage1 must never call group_status or tab_open: {ia['state']['calls']}")
    assert_binding(ia["state"], where="interleaved")
    sent_map = ia["state"]["sentTextsByTab"]
    if sent_map.get("901") != ["PROMPT_A"] or sent_map.get("902") != ["PROMPT_B"]:
        raise AssertionError(f"interleaved sent prompts not isolated on own tabs: {sent_map}")
    gen_by_tab = ia["state"]["genIdsByTab"]
    if gen_by_tab.get("901") != ra.get("genId") or gen_by_tab.get("902") != rb.get("genId") or ra["genId"] == rb["genId"]:
        raise AssertionError(f"per-tab genId isolation broken: {gen_by_tab}")

    mx = out["mixed"]
    mra, mrb, mc = mx["ra"], mx["rb"], mx["state"]["calls"]
    if not (mra.get("ok") and mrb.get("ok")) or mra["tabId"] != 901 or mrb["tabId"] != 902:
        raise AssertionError(f"mixed explicit tab assignment wrong: {mra}, {mrb}")
    m_gotos = [c for c in mc if c["op"] == "goto"]
    if sorted(c["tabId"] for c in m_gotos) != [901, 902]:
        raise AssertionError(f"each explicit tab must be navigated once: {m_gotos}")
    assert_binding(mx["state"], where="mixed")
    msent = mx["state"]["sentTextsByTab"]
    if msent.get("901") != ["PROMPT_MIX_A"] or msent.get("902") != ["PROMPT_MIX_B"]:
        raise AssertionError(f"mixed sent texts crossed tabs: {msent}")

    er = out["explicitReuse"]
    rc, st_c = er["rc"], er["state"]
    gotos_c = [c for c in st_c["calls"] if c["op"] == "goto"]
    if not rc.get("ok") or rc.get("tabId") != 901 or len(gotos_c) != 1 or "reusedExplicitTab" in rc:
        raise AssertionError(f"explicit member tab reuse failed (the dead reusedExplicitTab field must be gone): {rc}, gotos={gotos_c}")
    if any(c["op"] in ("group_status", "tab_open") for c in st_c["calls"]):
        raise AssertionError(f"stage1 must never call group_status/tab_open: {st_c['calls']}")
    if "groupId" in rc:
        raise AssertionError(f"stage1 must not return groupId: {rc}")
    assert_binding(st_c, where="explicitReuse")

    # An explicit tabId is caller-authorized: no group probe or tab opening; normal mode does draft check + goto.
    ft = out["foreignTab"]
    if ft["rf"].get("ok") is not True or ft["rf"].get("stage") or ft["rf"].get("tabId") != 999 or "reusedExplicitTab" in ft["rf"] or "groupId" in ft["rf"]:
        raise AssertionError(f"explicit caller-authorized tab must run directly (and must not carry the dead reusedExplicitTab field): {ft['rf']}")
    ft_ops = [c["op"] for c in ft["state"]["calls"]]
    if "group_status" in ft_ops or "tab_open" in ft_ops:
        raise AssertionError(f"stage1 must never call group_status/tab_open: {ft['state']['calls']}")
    if [c["op"] for c in ft["state"]["calls"] if c["op"] == "goto"] != ["goto"] or not any(c.get("tabId") == 999 for c in ft["state"]["calls"] if c["op"] == "goto"):
        raise AssertionError(f"explicit normal generation must goto the given tabId once: {ft['state']['calls']}")
    assert_binding(ft["state"], where="foreignTab")

    of_origin = out["originFail"]
    if of_origin["ro"].get("stage") != "origin" or of_origin["ro"].get("ok") is not False:
        raise AssertionError(f"stage1 origin guard failed: {of_origin}")
    if "SECRET" in json.dumps(of_origin["ro"]) or "href" in json.dumps(of_origin["ro"]):
        raise AssertionError(f"origin refusal must not return the full href: {of_origin['ro']}")
    if of_origin["ro"].get("origin") != "https://accounts.google.com":
        raise AssertionError(f"origin refusal must return location.origin only: {of_origin['ro']}")
    if any(c["op"] in ("locate", "type") for c in of_origin["state"]["calls"]):
        raise AssertionError("origin guard must stop before writing the prompt")
    if any(c["op"] == "goto" for c in of_origin["state"]["calls"]):
        raise AssertionError(f"W1: a non-Gemini tab must be refused at stage origin BEFORE any goto: {of_origin['state']['calls']}")
    if (any(k in ("write", "prepare", "send", "baseline") for k in of_origin["state"]["evaluatedKinds"])
            or of_origin["state"]["attachCalls"] or of_origin["state"]["sendClicksTotal"]
            or len([c for c in of_origin["state"]["calls"] if c["op"] == "evaluate"]) != 1):
        raise AssertionError(f"W1: a non-Gemini tab must be refused before any prompt write/send (only the draft-check evaluate may run): {of_origin['state']}")

    tab_fixed = "this plugin never opens tabs: open a Gemini workbench tab yourself (for example with your own browser tool) and pass its id as inputs.tabId; nothing was opened, navigated, typed or sent"
    for key in ("tabRequiredNoTab", "tabRequiredRefNoTab"):
        item = out[key]
        r = item["res"]
        stt = item["state"]
        if r.get("ok") is not False or r.get("stage") != "tab_required" or r.get("error") != tab_fixed:
            raise AssertionError(f"{key} must stop at stage tab_required with the fixed message: {r}")
        if stt.get("bashCalls"):
            raise AssertionError(f"{key}: tab_required must return BEFORE resolveBrowserBinding/tools.bash (zero bash calls): {stt.get('bashCalls')}")
        if (stt["calls"] or stt["evaluatedKinds"] or stt["clickCalls"] or stt["sendClicksTotal"] or stt["attachCalls"]
                or stt["snapshotCalls"] or any(c["op"] == "goto" for c in stt["calls"]) or stt["locateCalls"] or stt["typeCalls"]):
            raise AssertionError(f"{key}: tab_required must make zero browser calls: {stt}")
        if "toolPrefix" in r:
            raise AssertionError(f"{key}: tab_required must not resolve the browser binding (no toolPrefix): {r}")
        if "tabId" in r:
            raise AssertionError(f"{key}: tab_required must not report a tabId: {r}")

    for key in ("invalidTabZero", "invalidTabText", "invalidTabFloat"):
        item = out[key]
        ri = item["ri"]
        if ri.get("stage") != "tab_required" or ri.get("ok") is not False or ri.get("error") != tab_fixed:
            raise AssertionError(f"{key}: a non-positive-integer tabId must stop at tab_required: {ri}")
        if item["state"]["calls"] or item["state"].get("bashCalls"):
            raise AssertionError(f"{key}: tab_required must make zero browser calls and zero bash calls: {item['state']}")
    ib = out["invalidBrowser"]
    if ib["ri"].get("stage") != "validate" or ib["state"]["calls"]:
        raise AssertionError(f"invalidBrowser must be rejected at stage='validate' with zero browser calls: {ib}")
    for key in ("tabIdArrayNum", "tabIdArrayStr", "tabIdBool", "tabIdObj", "tabIdSpace", "tabIdLeadingZero"):
        item = out[key]
        ri = item["ri"]
        if ri.get("stage") != "tab_required" or ri.get("ok") is not False or ri.get("error") != tab_fixed:
            raise AssertionError(f"W1: {key} must be rejected at tab_required without any String() coercion: {ri}")
        if item["state"]["calls"] or item["state"].get("bashCalls"):
            raise AssertionError(f"W1: {key} must stop before any bash/browser call: {item['state']}")
        if "toolPrefix" in ri or "tabId" in ri:
            raise AssertionError(f"W1: {key} must not resolve the binding or report a tabId: {ri}")
    for key in ("tabIdStrOk", "tabIdNumOk"):
        ri = out[key]["ri"]
        if ri.get("ok") is not True or ri.get("tabId") != 12 or ri.get("submitted") is not True:
            raise AssertionError(f"W1: a positive integer tabId (12 or \"12\") must still run on tab 12 ({key}): {ri}")
    abk = out["aboutBlankOk"]
    abk_gotos = [c for c in abk["state"]["calls"] if c["op"] == "goto"]
    if abk["res"].get("ok") is not True or abk["res"].get("submitted") is not True or len(abk_gotos) != 1 or abk_gotos[0].get("tabId") != 905 or abk["state"]["sendClicksTotal"] != 1:
        raise AssertionError(f"W1: an about:blank tab must be allowed to navigate to the workbench and finish normally: {abk}")
    pbs = out["prepareBusy"]
    pbsr = pbs["res"]
    if (pbsr.get("stage") != "tab_busy" or pbsr.get("ok") is not False or pbsr.get("baselineReady") is not False
            or pbsr.get("promptWritten") is not True or pbs["state"]["sendClicksTotal"] or pbs["state"]["clickCalls"]):
        raise AssertionError(f"W1: a stop button visible before the prepare baseline save must stop at tab_busy with baselineReady:false, promptWritten:true and zero clicks: {pbsr}")
    if pbs.get("winGenId") != "prior_gen" or pbs.get("winBaseSrcs") != ["blob:prior"] or pbs.get("winCoverPng") != "data:image/png;base64,PRIOR":
        raise AssertionError(f"W1: a busy prepare must not overwrite the page's existing genId/baselines/cached image: genId={pbs.get('winGenId')} base={pbs.get('winBaseSrcs')} png={pbs.get('winCoverPng')}")
    onp = out["officialNoticePrepare"]
    if onp["res"].get("ok") is not True or onp["res"].get("submitted") is not True or onp["state"]["sendClicksTotal"] != 1:
        raise AssertionError(f"W1: a multi-line JSON receipt followed by official JS-alert notice lines must still parse (prepare): {onp['res']}")
    # v1.2.20 W3 (cluster 8): after a confirmed submit Stage 1 records the conversation key (location.pathname) on window
    # and never returns or echoes it to the caller.
    for skey, want in (("sessionKeyRecorded", "/app/abc"), ("sessionKeyRecordedWorkbench", "/image")):
        sk = out[skey]
        if sk["res"].get("ok") is not True or sk["res"].get("submitted") is not True or sk.get("winSessionKey") != want:
            raise AssertionError(f"W3: Stage 1 must record window.__geminiSessionKey={want} after a confirmed submit ({skey}): {sk['res']} key={sk.get('winSessionKey')}")
        sk_blob = json.dumps(sk["res"])
        if "sessionKey" in sk["res"] or "__geminiSessionKey" in sk_blob or want in sk_blob:
            raise AssertionError(f"W3: Stage 1 must never return or echo the recorded conversation key ({skey}): {sk['res']}")

    nc = out["noConfirm"]
    if nc["rn"].get("stage") != "await_send_confirm" or nc["rn"].get("ok") is not False or nc["rn"].get("submitted"):
        raise AssertionError(f"without sendConfirmed the stage must stop at await_send_confirm: {nc['rn']}")
    if nc["state"]["calls"] or nc["state"]["evaluatedKinds"] or nc["state"]["sendClicksTotal"] or nc["state"]["clickCalls"] or nc["state"]["snapshotCalls"]:
        raise AssertionError(f"await_send_confirm must return BEFORE any browser call: {nc['state']}")
    for forbidden in ("tabId", "genId", "baselineReady", "ratioOk"):
        if nc["rn"].get(forbidden) is not None:
            raise AssertionError(f"the entry gate must not report {forbidden}: {nc['rn']}")
    for field in ("target", "promptSummary", "quotaNote", "browser"):
        if not nc["rn"].get(field):
            raise AssertionError(f"await_send_confirm must report {field}: {nc['rn']}")

    ncw = out["noConfirmWriteFails"]
    if ncw["res"].get("stage") != "await_send_confirm" or ncw["state"]["calls"]:
        raise AssertionError(f"an unauthorized run must return before writing, even when the write would fail: {ncw}")

    spd = out["sendPollDrift"]
    if spd["res"].get("stage") != "type" or spd["res"].get("ok") is not False or spd["state"]["sendClicksTotal"] or spd["state"]["clickCalls"] or spd["res"].get("baselineReady") is not True or spd["res"].get("promptReady") is not False:
        raise AssertionError(f"prompt drift during the send wait loop must stop at stage=type without clicking: {spd}")

    spo = out["sendPollOriginDrift"]
    if spo["res"].get("stage") != "origin" or spo["state"]["sendClicksTotal"] or spo["state"]["clickCalls"]:
        raise AssertionError(f"an origin change during the send wait loop must block the click: {spo}")

    mlh = out["multiLineHappy"]
    # The fake editor models the measured real DOM, where insertText doubles every newline in innerText.
    if not mlh["res"].get("ok") or mlh["state"]["sentTextsByTab"].get(str(mlh["res"].get("tabId"))) != ["LINE1\n\nLINE2\n\nLINE3"]:
        raise AssertionError(f"a multi-line prompt must be written and read back through execCommand: {mlh}")
    mlf = out["multiLineFallback"]
    if not mlf["res"].get("ok") or mlf["state"]["sentTextsByTab"].get(str(mlf["res"].get("tabId"))) != ["LINE1\nLINE2\nLINE3"]:
        raise AssertionError(f"a multi-line prompt must also work through the textContent fallback: {mlf}")

    eb = out["edgeBinding"]
    if not eb["re"].get("ok"):
        raise AssertionError(f"edge-bound run failed: {eb['re']}")
    assert_binding(eb["state"], expected="edge", where="edgeBinding")

    for key, want_pw in (("writeFails", True), ("writeToolError", None)):
        item = out[key]
        if item["res"].get("stage") != "type" or item["res"].get("ok") is not False or item["res"].get("baselineReady") is not False:
            raise AssertionError(f"Stage1 {key} should abort at stage='type' with baselineReady:false (no baseline saved on type failure): {item['res']}")
        if item["res"].get("promptWritten") is not want_pw:
            raise AssertionError(f"Stage1 {key}: promptWritten tri-state wrong (want {want_pw!r}): {item['res']}")
        if item["res"].get("submitted") or item["state"]["sendClicksTotal"] or item["state"]["clickCalls"]:
            raise AssertionError(f"Stage1 {key} clicked send despite a failed prompt write: {item['state']}")
        if item["state"].get("baselineWrites") or item["state"].get("baseResponsesOk"):
            raise AssertionError(f"Stage1 {key}: a type failure must NOT save the stage-2 baseline: {item['state']}")
    st_c2 = out["explicitReuse"]["state"]
    if st_c2.get("baseResponsesOk") is not True or st_c2.get("baseResponsesHasOldReply") is not True:
        raise AssertionError(f"Stage1 explicitReuse: the reply-container baseline (__geminiBaseResponses) must be saved by PREPARE and must contain the pre-existing reply: {st_c2.get('baseResponsesOk')} {st_c2.get('baseResponsesHasOldReply')}")
    psf = out["writeFailsPreSaveFails"]
    if psf["res"].get("stage") != "type" or psf["res"].get("baselineReady") is not False or psf["state"]["sendClicksTotal"]:
        raise AssertionError(f"Stage1 pre-save failure must report baselineReady=false: {psf['res']}")

    em = out["editorMissing"]
    if em["res"].get("stage") != "editor_missing" or em["state"]["sendClicksTotal"] or em["state"]["baselineWrites"]:
        raise AssertionError(f"a missing Gemini prompt box must abort without writing or sending: {em}")

    pf = out["prepareFails"]
    if pf["res"].get("stage") != "prepare_unknown" or pf["res"].get("baselineReady") is not False or pf["res"].get("promptWritten") is not True or pf["state"]["sendClicksTotal"] or pf["state"]["clickCalls"]:
        raise AssertionError(f"a failed prepare expression must stop at prepare_unknown with baselineReady:false and promptWritten:true: {pf}")

    rbp = out["revertBeforePrepare"]
    if rbp["res"].get("stage") != "type" or rbp["res"].get("promptReady") is not False or rbp["state"]["sendClicksTotal"]:
        raise AssertionError(f"prompt drift before sending must abort at stage='type': {rbp['res']}")

    rbs = out["revertBeforeSend"]
    if rbs["res"].get("stage") != "type" or rbs["res"].get("baselineReady") is not True or rbs["res"].get("promptReady") is not False or rbs["res"].get("submitted") or rbs["state"]["sendClicksTotal"] or rbs["state"]["clickCalls"]:
        raise AssertionError(f"prompt drift right before the direct click must stop at stage=type with baselineReady:true and zero clicks: {rbs}")

    srl = out["sendReceiptLost"]
    if srl["res"].get("stage") != "send_unknown" or srl["res"].get("submitState") != "unknown" or srl["res"].get("ok") is not False:
        raise AssertionError(f"a lost send receipt must be reported as send_unknown: {srl['res']}")
    if srl["state"]["sendClicksTotal"] != 1 or srl["state"]["clickCalls"] != 0:
        raise AssertionError(f"send_unknown must not click a second time: {srl['state']}")
    if srl["state"]["baselineWrites"] != 1:
        raise AssertionError(f"send_unknown must not re-save the baseline: {srl['state']['baselineWrites']}")
    if srl["res"].get("baselineReady") is not True or not srl["res"].get("genId"):
        raise AssertionError(f"send_unknown must preserve the pre-send baseline and genId: {srl['res']}")

    # Direct in-page send only: sent:false stops with an explicit stage and ZERO clicks / snapshot / click tool calls.
    sm = out["sendButtonMissing"]
    if (sm["res"].get("stage") != "send_button_missing" or sm["res"].get("ok") is not False or sm["res"].get("submitted") is not False
            or sm["res"].get("baselineReady") is not True or sm["res"].get("promptReady") is not True
            or sm["state"]["sendClicksTotal"] or sm["state"]["clickCalls"] or sm["state"]["snapshotCalls"]
            or sm["state"]["baselineWrites"] != 1 or sm["editorText"] != "NEW_PROMPT"):
        raise AssertionError(f"a missing send button must stop at send_button_missing with zero clicks and the prompt kept: {sm}")
    for key in ("sendBtnMissingFallbackWorks", "sendBtnMissingSnapshotLineZh", "fallbackClickFails"):
        item = out[key]
        if (item["res"].get("stage") != "send_button_missing" or item["res"].get("ok") is not False or item["res"].get("submitted")
                or item["state"]["sendClicksTotal"] or item["state"]["clickCalls"] or item["state"]["snapshotCalls"]
                or item["state"]["baselineWrites"] != 1):
            raise AssertionError(f"{key}: no send button -> send_button_missing with zero clicks and no fallback: {item}")
    for key in ("sendReceiptEmpty", "sendReceiptNoSent", "sendReceiptSentNotBool"):
        item = out[key]
        if item["res"].get("stage") != "send_unknown" or item["res"].get("submitState") != "unknown" or item["state"]["clickCalls"]:
            raise AssertionError(f"an incomplete send receipt ({key}) must be send_unknown with no fallback click: {item}")

    # Terminal receipts during send/verify keep submitState:unknown and stop all further browser calls; a JS_DIALOG line
    # on a SUCCESS (non-isError) receipt is terminal needs_human/dialog in every stage and never echoes its text.
    sterm = out["sendTerminal"]
    if (sterm["res"].get("stage") != "terminal" or sterm["res"].get("terminal") is not True or sterm["res"].get("code") != "tab_missing"
            or sterm["res"].get("submitState") != "unknown" or sterm["res"].get("baselineReady") is not True
            or sterm["res"].get("ok") is not False or "verify" in sterm["state"]["evaluatedKinds"]
            or sterm["state"]["clickCalls"] or sterm["state"]["sendClicksTotal"] != 1):
        raise AssertionError(f"a terminal send receipt must stop at stage=terminal with submitState unknown and no further call: {sterm}")
    vterm = out["sendVerifyTerminal"]
    if (vterm["res"].get("stage") != "terminal" or vterm["res"].get("terminal") is not True or vterm["res"].get("code") != "tab_missing"
            or vterm["res"].get("submitState") != "unknown" or vterm["res"].get("baselineReady") is not True
            or vterm["res"].get("ok") is not False or "verify" not in vterm["state"]["evaluatedKinds"]
            or vterm["state"]["clickCalls"] or vterm["state"]["sendClicksTotal"] != 1):
        raise AssertionError(f"a terminal post-click verify receipt must stop at stage=terminal with submitState unknown and no further call: {vterm}")
    sdialog = out["sendSuccessDialog"]
    if (sdialog["res"].get("stage") != "terminal" or sdialog["res"].get("code") != "dialog" or sdialog["res"].get("needsHuman") is not True
            or sdialog["res"].get("terminal") is not True or sdialog["res"].get("submitState") != "unknown"
            or sdialog["res"].get("baselineReady") is not True or "SECRET_DIALOG_PROMPT" in json.dumps(sdialog["res"])
            or "verify" in sdialog["state"]["evaluatedKinds"] or sdialog["state"]["clickCalls"]):
        raise AssertionError(f"a JS_DIALOG line on a successful send receipt must be terminal dialog with submitState unknown and withheld text: {sdialog}")
    pdialog = out["prepareSuccessDialog"]
    if (pdialog["res"].get("stage") != "terminal" or pdialog["res"].get("code") != "dialog" or pdialog["res"].get("needsHuman") is not True
            or pdialog["res"].get("baselineReady") is not False
            or pdialog["res"].get("promptWritten") is not True or "SECRET_DIALOG_PROMPT" in json.dumps(pdialog["res"])
            or pdialog["state"]["sendClicksTotal"] or "send" in pdialog["state"]["evaluatedKinds"]):
        raise AssertionError(f"a JS_DIALOG line on a successful prepare receipt must be terminal dialog with baselineReady:false and withheld text: {pdialog}")
    wdialog = out["writeSuccessDialog"]
    if (wdialog["res"].get("stage") != "terminal" or wdialog["res"].get("code") != "dialog" or wdialog["res"].get("needsHuman") is not True
            or wdialog["res"].get("promptWritten") is not None
            or "whether the prompt was written is UNKNOWN" not in str(wdialog["res"].get("error", ""))
            or "SECRET_DIALOG_PROMPT" in json.dumps(wdialog["res"]) or wdialog["state"]["baselineWrites"]
            or any(k in ("prepare", "send") for k in wdialog["state"]["evaluatedKinds"])):
        raise AssertionError(f"a JS_DIALOG line on a successful write receipt must be terminal dialog with promptWritten:null (unknown) and withheld text: {wdialog}")

    df = out["decoyFirst"]
    if not df["res"].get("ok") or df["decoyText"] != "DECOY_TEXT" or df["state"]["sentTextsByTab"].get(str(df["res"].get("tabId"))) != ["NEW_PROMPT"]:
        raise AssertionError(f"Stage1 must write into the aria-labelled prompt box, never the decoy: {df}")

    en_h = out["enHappy"]
    if not en_h["res"].get("ok") or en_h["state"]["sentTextsByTab"].get(str(en_h["res"].get("tabId"))) != ["NEW_PROMPT"] or en_h["state"]["sendClicksTotal"] != 1:
        raise AssertionError(f"Stage1 English UI happy path must send once: {en_h}")
    en_dc = out["enDecoyFirst"]
    if not en_dc["res"].get("ok") or en_dc["decoyText"] != "DECOY_TEXT":
        raise AssertionError(f"Stage1 English UI must pick the aria-labelled prompt box: {en_dc}")
    en_bare = out["enBareSend"]
    if not en_bare["res"].get("ok") or en_bare["state"]["sendClicksTotal"] != 1:
        raise AssertionError(f"Stage1 English bare 'Send' label must still be matched: {en_bare}")
    edl = out["enDomDecoyLooksLikeSend"]
    if not edl["res"].get("ok") or edl["state"]["sendClicksTotal"] != 1 or edl["state"]["decoySendClicks"] != 0:
        raise AssertionError(f"a DOM decoy labelled 'Send message feedback' must never be clicked: {edl}")
    wb = out["workbenchUrlEn"]
    wb_gotos = [c for c in wb["state"]["calls"] if c["op"] == "goto"]
    if not wb["res"].get("ok") or len(wb_gotos) != 1 or wb_gotos[0].get("url") != "https://gemini.google.com/image?hl=en" or wb_gotos[0].get("tabId") != 901:
        raise AssertionError(f"workbenchUrl override must be used for goto on the explicit tab: {wb}")
    for wkey in ("workbenchUrlEvil", "workbenchUrlLookalike", "workbenchUrlNewline"):
        wbad = out[wkey]
        if wbad["res"].get("ok") is not False or wbad["res"].get("stage") != "validate" or wbad["state"]["calls"]:
            raise AssertionError(f"{wkey} must be rejected at stage='validate' with zero browser calls: {wbad}")

    # An explicit tabId is caller-authorized: the run proceeds directly on it, makes zero group tool calls, gotos it
    # exactly once and sends once (no group probe, no group ownership check, no group field in the result).
    ct = out["explicitCallerTabDirect"]
    if ct["res"].get("ok") is not True or ct["res"].get("stage") or ct["res"].get("tabId") != 777 or "groupId" in ct["res"]:
        raise AssertionError(f"explicitCallerTabDirect must run directly on the explicit caller-authorized tab 777: {ct['res']}")
    if any(c["op"] in ("group_status", "tab_open", "group_done") for c in ct["state"]["calls"]):
        raise AssertionError(f"explicitCallerTabDirect must make zero group_status/tab_open/group_done calls: {ct['state']['calls']}")
    ct_gotos = [c for c in ct["state"]["calls"] if c["op"] == "goto"]
    if len(ct_gotos) != 1 or ct_gotos[0].get("tabId") != 777:
        raise AssertionError(f"explicitCallerTabDirect must goto the explicit tab exactly once: {ct_gotos}")
    if ct["state"]["sendClicksTotal"] != 1:
        raise AssertionError(f"explicitCallerTabDirect must send exactly once on the explicit tab: {ct['state']['sendClicksTotal']}")

    for key, item in out.items():
        st2 = item.get("state") if isinstance(item, dict) else None
        if isinstance(st2, dict):
            if st2.get("decoySendClicks"):
                raise AssertionError(f"Stage1 {key} clicked the Send feedback decoy button")
            if key not in ("invalidTabZero", "invalidTabText", "invalidTabFloat", "invalidBrowser"):
                assert_binding(st2, expected=("edge" if key == "edgeBinding" else "chrome"), where=key)

    dcd = out["directClickDoesNothing"]
    if dcd["res"].get("stage") != "send_unknown" or dcd["res"].get("submitState") != "unknown" or dcd["res"].get("ok") is not False or dcd["state"]["sendClicksTotal"] != 1 or dcd["state"]["clickCalls"] != 0 or dcd["state"]["snapshotCalls"] != 0 or dcd["state"]["baselineWrites"] != 1 or dcd["res"].get("baselineReady") is not True or not dcd["res"].get("genId"):
        raise AssertionError(f"Stage1 direct click with no visible effect must be send_unknown with no fallback click and baseline preserved: {dcd}")
    # #3: the editor changing to another non-empty text is NOT a send signal; without generating/new-reply evidence it
    # must be send_unknown (never landed), both for the direct in-page click and for the snapshot fallback click.
    dct = out["directClickChangesEditorText"]
    if dct["res"].get("stage") != "send_unknown" or dct["res"].get("submitState") != "unknown" or dct["res"].get("ok") is not False or dct["state"]["sendClicksTotal"] != 1 or dct["state"]["clickCalls"] != 0 or dct["state"]["snapshotCalls"] != 0 or dct["state"]["baselineWrites"] != 1:
        raise AssertionError(f"Stage1: editor text changed to another non-empty string after a direct click must be send_unknown, not landed: {dct}")
    dcre = out["directClickRemovesEditor"]
    if dcre["res"].get("stage") != "send_unknown" or dcre["res"].get("ok") is not False or dcre["state"]["sendClicksTotal"] != 1 or dcre["state"]["clickCalls"] != 0 or dcre["state"]["snapshotCalls"] != 0 or dcre["state"]["baselineWrites"] != 1:
        raise AssertionError(f"Stage1: a click that removes the prompt editor must not count as a landed submission: {dcre}")
    for key in ("directClickUnrelatedImg", "directClickOldReplyImg"):
        item = out[key]
        if item["res"].get("stage") != "send_unknown" or item["res"].get("ok") is not False or item["state"]["sendClicksTotal"] != 1 or item["state"]["clickCalls"] != 0 or item["state"]["snapshotCalls"] != 0 or item["state"]["baselineWrites"] != 1:
            raise AssertionError(f"Stage1 {key}: an unrelated or old-reply image must not confirm the submission: {item}")
    dnr = out["directClickNewReplyImg"]
    if not dnr["res"].get("ok") or not dnr["res"].get("submitted") or dnr["state"]["sendClicksTotal"] != 1 or dnr["state"]["clickCalls"] != 0 or dnr["state"]["baselineWrites"] != 1:
        raise AssertionError(f"Stage1 direct click confirmed by a new image in a new reply must succeed without fallback: {dnr}")
    dgc = out["directClickGenIdChanged"]
    r_ = dgc["res"]
    if r_.get("stage") != "genid" or r_.get("ok") is not False or dgc["state"]["sendClicksTotal"] != 0 or dgc["state"]["clickCalls"] != 0 or dgc["state"]["snapshotCalls"] != 0 or dgc["state"]["baselineWrites"] != 1 or r_.get("baselineReady") is not True or not r_.get("genId"):
        raise AssertionError(f"Stage1 genId change before the direct click must stop at stage=genid without clicking or falling back: {dgc}")
    for key, needle in (("toolBindingEmpty", "no mcode-browser tool binding"), ("toolBindingTwo", "more than one mcode-browser tool binding"), ("toolBindingMissing", "missing required tools: goto")):
        item = out[key]
        if item["res"].get("stage") != "tool_binding" or item["res"].get("ok") is not False or item["state"]["calls"]:
            raise AssertionError(f"{key} must fail closed at tool_binding with zero browser calls: {item}")
    dne = out["explicitDraftNotEmpty"]
    if (dne["res"].get("stage") != "composer_not_empty" or dne["res"].get("ok") is not False
            or any(c["op"] in ("goto", "tab_open", "type", "locate", "click", "snapshot") for c in dne["state"]["calls"])
            or dne["state"]["sendClicksTotal"] or dne["state"]["baselineWrites"]
            or dne["editorText"] != "USER_UNSENT_DRAFT" or dne["res"].get("draftLen", 0) <= 0):
        raise AssertionError(f"an explicit tab with an unsent draft must stop at composer_not_empty before goto/write/send and keep the draft: {dne}")
    dce = out["explicitDraftCheckError"]
    if (dce["res"].get("stage") != "composer_check" or dce["res"].get("ok") is not False
            or any(c["op"] in ("goto", "tab_open", "type", "locate", "click", "snapshot") for c in dce["state"]["calls"])
            or dce["state"]["sendClicksTotal"]):
        raise AssertionError(f"an unverifiable draft check on a reused tab must stop at composer_check before goto/write/send: {dce}")
    dda = out["explicitDraftDataAttachment"]
    if (dda["res"].get("stage") != "composer_not_empty" or dda["res"].get("ok") is not False
            or dda["res"].get("attachmentCount", 0) <= 0
            or any(c["op"] in ("goto", "tab_open", "type", "locate", "click", "snapshot") for c in dda["state"]["calls"])
            or dda["state"]["sendClicksTotal"] or dda["state"]["baselineWrites"]):
        raise AssertionError(f"an attachment inside the prompt input area (any src, including data:) must stop at composer_not_empty before goto/write/send: {dda}")
    dra = out["explicitReplyBlobAllowsReuse"]
    if (not dra["res"].get("ok") or not dra["res"].get("submitted") or dra["res"].get("stage")):
        raise AssertionError(f"a blob image inside an old reply is not a prompt-box attachment and must not block reuse: {dra}")
    doa = out["explicitDraftOuterAttachment"]
    if (doa["res"].get("stage") != "composer_not_empty" or doa["res"].get("ok") is not False
            or doa["res"].get("attachmentCount", 0) <= 0
            or any(c["op"] in ("goto", "tab_open", "type", "locate", "click", "snapshot") for c in doa["state"]["calls"])
            or doa["state"]["sendClicksTotal"] or doa["state"]["baselineWrites"]):
        raise AssertionError(f"an attachment in the higher prompt input area (not the editor's nearest wrapper) must still block reuse: {doa}")
    dam = out["explicitDraftAreaMissing"]
    if (dam["res"].get("stage") != "composer_check" or dam["res"].get("ok") is not False
            or "input area" not in str(dam["res"].get("detail", ""))
            or any(c["op"] in ("goto", "tab_open", "type", "locate", "click", "snapshot") for c in dam["state"]["calls"])
            or dam["state"]["sendClicksTotal"] or dam["state"]["baselineWrites"]):
        raise AssertionError(f"a reused tab whose prompt input area cannot be located must stop at composer_check with an input-area detail (not a tool-error detail): {dam}")
    dff = out["explicitDraftFileInputPdf"]
    if (dff["res"].get("stage") != "composer_not_empty" or dff["res"].get("ok") is not False
            or dff["res"].get("attachmentCount", 0) <= 0
            or any(c["op"] in ("goto", "tab_open", "type", "locate", "click", "snapshot") for c in dff["state"]["calls"])
            or dff["state"]["sendClicksTotal"] or dff["state"]["baselineWrites"]):
        raise AssertionError(f"P1-F2: a non-image file attachment (PDF file input with files) on a reused explicit tab must stop at composer_not_empty before goto/write/send: {dff}")
    dsm = out["explicitDraftSmallImage"]
    if (dsm["res"].get("stage") != "composer_not_empty" or dsm["res"].get("ok") is not False
            or dsm["res"].get("attachmentCount", 0) <= 0
            or any(c["op"] in ("goto", "tab_open", "type", "locate", "click", "snapshot") for c in dsm["state"]["calls"])
            or dsm["state"]["sendClicksTotal"] or dsm["state"]["baselineWrites"]):
        raise AssertionError(f"P1-F2: a small (<100px) image attachment inside the prompt input area must still block reuse at composer_not_empty: {dsm}")
    dpb = out["explicitDraftPersistentAttachButton"]
    if (dpb["res"].get("ok") is not True or dpb["res"].get("stage") is not None or dpb["res"].get("submitted") is not True
            or not any(c["op"] == "goto" for c in dpb["state"]["calls"]) or dpb["state"]["sendClicksTotal"] != 1):
        raise AssertionError(f"P2-D1: a persistent interactive control matching the attachment selector must not block an empty explicit tab reuse: {dpb}")
    emd = out["explicitEditorMissingWithDraft"]
    if (emd["res"].get("stage") != "editor_missing" or emd["res"].get("ok") is not False
            or any(c["op"] in ("goto", "tab_open", "type", "locate", "click", "snapshot") for c in emd["state"]["calls"])
            or emd["state"]["sendClicksTotal"] or emd["state"]["baselineWrites"] or emd["editorText"] != "USER_UNSENT_DRAFT"):
        raise AssertionError(f"P1-F1: a reused explicit tab whose prompt editor cannot be located must stop at editor_missing BEFORE goto and keep the unsent draft intact: {emd}")
    ewt = out["evalThrowsOnWrite"]
    if (ewt["res"].get("stage") != "type" or ewt["res"].get("ok") is not False or ewt["res"].get("baselineReady") is not False
            or ewt["res"].get("promptWritten") is not None
            or ewt["state"]["sendClicksTotal"] or ewt["state"]["clickCalls"] or ewt["state"].get("baselineWrites")):
        raise AssertionError(f"#25: a rejecting write evaluate tool call must be caught and reported as stage=type with promptWritten:null, baselineReady:false and no baseline: {ewt}")
    est = out["evalThrowsOnSend"]
    if (est["res"].get("stage") != "send_unknown" or est["res"].get("submitState") != "unknown" or est["res"].get("ok") is not False
            or est["state"]["sendClicksTotal"] or est["state"]["clickCalls"] or est["res"].get("baselineReady") is not True):
        raise AssertionError(f"#25: a rejecting send evaluate tool call must be caught and reported as send_unknown without a second click: {est}")
    dgn = out["directGenerating"]
    if (dgn["res"].get("stage") != "tab_busy" or dgn["res"].get("ok") is not False
            or dgn["state"]["sendClicksTotal"] or dgn["state"]["clickCalls"] or dgn["state"]["baselineWrites"]
            or any(c["op"] in ("goto", "write") for c in dgn["state"]["calls"])):
        raise AssertionError(f"#24: a busy explicit tab must stop at tab_busy during the draft check with zero goto/write/clicks: {dgn}")
    erb = out["explicitReuseBusy"]
    if (erb["res"].get("stage") != "tab_busy" or erb["res"].get("ok") is not False
            or any(c["op"] in ("goto", "type", "locate", "tab_open", "click", "snapshot") for c in erb["state"]["calls"])
            or erb["state"]["sendClicksTotal"] or erb["state"]["baselineWrites"]):
        raise AssertionError(f"#14: reusing an explicit normal tab that is still generating must return tab_busy before goto/write/send: {erb}")
    # Late write-time / send-time guards (the page state changes AFTER the earlier draft check / write): the draft check
    # passes, then the write-time pending-attachment guard or the send-time stop-button guard must stop the run.
    wpa = out["writePendingAttachmentAtWrite"]
    if (wpa["res"].get("ok") is not False or wpa["res"].get("stage") != "attachment_set"
            or (wpa["res"].get("attachmentCount") or 0) < 1 or wpa["res"].get("promptWritten") is not False
            or wpa["state"]["sendClicksTotal"] or wpa["state"]["baselineWrites"] or "write" not in wpa["state"]["evaluatedKinds"]):
        raise AssertionError(f"an unapproved attachment that appears only inside the prompt-write expression must stop the write at attachment_set with promptWritten:false, attachmentCount>=1, no baseline and no send click: {wpa}")
    sbs = out["stopButtonAtSend"]
    if (sbs["res"].get("ok") is not False or sbs["res"].get("stage") != "tab_busy"
            or sbs["res"].get("submitted") is not False or sbs["res"].get("promptWritten") is not True
            or sbs["state"]["sendClicksTotal"] or sbs["state"]["baselineWrites"] < 1 or "send" not in sbs["state"]["evaluatedKinds"]):
        raise AssertionError(f"a stop button that appears only inside the send expression must stop before the click at tab_busy with submitted:false, promptWritten:true, the pre-send baseline saved and zero send clicks: {sbs}")
    for nkey in ("nestedReplyStamp", "nestedReplyStampDelayed"):
        nitem = out[nkey]
        nstamps = nitem.get("nestedStamps")
        if not isinstance(nstamps, list) or len(nstamps) != 2 or any(s is not None for s in nstamps):
            raise AssertionError(f"Stage 1 must NOT stamp reply nodes (no data-gemini-gen-token): {nitem}")
    if not out["nestedReplyStamp"]["res"].get("ok") or not out["nestedReplyStamp"]["res"].get("submitted"):
        raise AssertionError(f"nested containers of one new reply must still confirm a landed direct click: {out['nestedReplyStamp']}")
    wcn = out["writeComposerNotEmpty"]
    if (wcn["res"].get("stage") != "composer_not_empty" or wcn["res"].get("ok") is not False
            or wcn["state"]["sendClicksTotal"] or wcn["state"]["baselineWrites"] or wcn["editorText"] != "USER_DRAFT_BEFORE_WRITE"):
        raise AssertionError(f"a non-empty draft detected at write time must stop at composer_not_empty without clearing it or sending: {wcn}")
    edi = out["explicitDraftInput"]
    if (edi["res"].get("stage") != "composer_not_empty" or edi["res"].get("draftLen") != len("INPUT_DRAFT")
            or edi["state"]["sendClicksTotal"] or any(c["op"] in ("goto", "tab_open", "type", "locate", "click") for c in edi["state"]["calls"])):
        raise AssertionError(f"P2#10: an INPUT prompt editor holding a draft must be detected as composer_not_empty before goto: {edi}")
    ieh = out["inputEditorHappy"]
    if ieh["res"].get("ok") is not True or ieh["res"].get("submitted") is not True or ieh["state"]["sendClicksTotal"] != 1:
        raise AssertionError(f"P2#10: an INPUT prompt editor must be writable and read back for submission: {ieh}")
    suc = out["legacyInputsIgnored"]
    if (suc["res"].get("ok") is not True or suc["res"].get("stage") or not suc["res"].get("submitted")
            or "keptGroupRestore" in suc["res"] or "groupId" in suc["res"]
            or any(c["op"] in ("group_status", "tab_open", "group_done") for c in suc["state"]["calls"])
            or suc["state"]["sendClicksTotal"] != 1 or suc["res"].get("tabId") != 901):
        raise AssertionError(f"the legacy groupTask/serialGroupConfirmed/keptGroupIds inputs must be ignored with no group tool calls and no keptGroupRestore: {suc}")
    rdis = out["ratioDisabled"]
    if (rdis["res"].get("ok") is not False or rdis["res"].get("ratioOk") is not False or rdis["state"]["ratioClicks"] != 0):
        raise AssertionError(f"#26/#27: a disabled ratio option must be skipped (never clicked) and ratioOk must stay false: {rdis}")
    rnoop = out["ratioClickNoop"]
    if (rnoop["res"].get("ok") is not False or rnoop["res"].get("ratioOk") is not False or rnoop["state"]["ratioClicks"] != 1):
        raise AssertionError(f"#26/#27: a ratio click that does not change the selected state must leave ratioOk false after read-back: {rnoop}")
    rdec = out["ratioDecoyMenu"]
    if (rdec["res"].get("ok") is not True or rdec["res"].get("ratioOk") is not True or rdec["state"]["ratioClicks"] != 1 or rdec["state"].get("ratioDecoyClicks") != 0):
        raise AssertionError(f"#26/#27: ratio candidates must be limited to the menu this click opened (a visible unrelated menu with a same-named item must never be clicked): {rdec}")
    rmd = out["ratioMenuDelayed"]
    if (rmd["res"].get("ok") is not True or rmd["res"].get("ratioOk") is not True or rmd["state"]["ratioClicks"] != 1):
        raise AssertionError(f"#26/#27 (L2a fix1 P2-B): an aspect menu that becomes visible after the first 100ms capture must still be recaptured inside the poll loop and selected: {rmd}")
    rnm = out["ratioNoOpenedMenu"]
    if (rnm["res"].get("ratioOk") is not False or rnm["state"].get("ratioDecoyClicks") != 0):
        raise AssertionError(f"#26/#27 (L2a fix1 P2-C): clicking the aspect button without opening a new menu must never adopt an unrelated single visible menu (no click, ratioOk false): {rnm}")
    rau = out["ratioAsyncUnrelated"]
    if (rau["res"].get("ok") is not True or rau["res"].get("ratioOk") is not True or rau["state"]["ratioClicks"] != 1 or rau["state"].get("ratioDecoyClicks") != 0):
        raise AssertionError(f"#26/#27 (L2b R-4): an unrelated ratio-looking menu appearing asynchronously while the real aspect menu is late must be ignored (only the menu linked to the aspect button counts): {rau}")
    rdup = out["ratioBtnDuplicate"]
    if (rdup["res"].get("ok") is not True or rdup["res"].get("ratioOk") is not True or rdup["res"].get("submitted") is not True or rdup["state"]["ratioClicks"] != 1):
        raise AssertionError(f"ratio button duplicate text (aria-label and innerText both contain 16:9) must still confirm ratioOk true after separate field matching: {rdup}")
    rwrong = out["ratioBtnWrong"]
    if (rwrong["res"].get("ratioOk") is not False or rwrong["res"].get("ok") is not False or rwrong["res"].get("submitted") is not True or rwrong["state"]["ratioClicks"] != 1):
        raise AssertionError(f"ratio button showing a different ratio (4:3) must keep ratioOk false even after the item click: {rwrong}")
    for b5key in ("ratioFullwidthColonSpaced", "ratioPlainColonSpaced"):
        b5it = out[b5key]
        if b5it["res"].get("ok") is not True or b5it["res"].get("ratioOk") is not True or b5it["state"]["ratioClicks"] != 1:
            raise AssertionError(f"B5: ratio read-back must normalize spaces and full-width/plain colons (a broken /s+/ regex in the generated expression would fail) ({b5key}): {b5it['res']}")
    ddso = out["domDecoySameLabelOutside"]
    if (ddso["res"].get("ok") is not True or ddso["res"].get("submitted") is not True or ddso["state"]["decoySendClicks"] != 0 or ddso["state"]["sendClicksTotal"] != 1):
        raise AssertionError(f"#4: a same-named send button OUTSIDE the confirmed input area/form must never be clicked: {ddso}")
    samb = out["sendAmbiguousInArea"]
    if (samb["res"].get("stage") != "send_ambiguous" or samb["res"].get("ok") is not False or samb["state"]["sendClicksTotal"] or samb["state"]["extraSendClicks"] or samb["state"]["snapshotCalls"]):
        raise AssertionError(f"#4: two same-named send buttons inside the confirmed area must fail as send_ambiguous with zero clicks and no fallback: {samb}")
    enso = out["enSendMessageDecoyOutside"]
    if (enso["res"].get("ok") is not True or enso["res"].get("submitted") is not True or enso["state"]["decoySendClicks"] != 0 or enso["state"]["sendClicksTotal"] != 1):
        raise AssertionError(f"#4: English Send message must be accepted while a same-named out-of-area decoy is ignored: {enso}")
    sfld = out["snapFallbackSameLabelDecoy"]
    if (sfld["res"].get("stage") != "send_button_missing" or sfld["res"].get("ok") is not False or sfld["state"]["decoySendClicks"] != 0
            or sfld["state"]["sendClicksTotal"] or sfld["state"]["clickCalls"] or sfld["state"].get("sendTagByTab")):
        raise AssertionError(f"#4: with no DOM send button there is no snapshot/click fallback at all (send_button_missing, zero clicks): {sfld}")
    for tkey, tcode, tnh, t_pw in (("terminalWaitRefused", "retry_refused", False, False), ("terminalWaitNeedsHuman", "needs_human", True, False), ("terminalWaitThrows", "retry_refused", False, False), ("terminalWriteRefused", "retry_refused", False, None), ("terminalPermissionDenied", "retry_refused", False, False), ("terminalBothFields", "retry_refused", False, False)):
        it = out[tkey]
        r = it["res"]
        kinds = it["state"]["evaluatedKinds"]
        # A terminal receipt ON the prompt-write call leaves the write outcome UNKNOWN (the page expression may have run
        # before the receipt arrived): promptWritten must be null, never false. Terminal receipts on earlier calls still
        # report promptWritten false because nothing was written yet.
        if (r.get("ok") is not False or r.get("stage") != "terminal" or r.get("code") != tcode or r.get("needsHuman") is not tnh
                or r.get("promptWritten") is not t_pw
                or (tkey == "terminalWriteRefused" and "whether the prompt was written is UNKNOWN" not in str(r.get("error", "")))
                or it["state"]["sendClicksTotal"] or it["state"]["clickCalls"]
                or it["state"]["baselineWrites"] or it.get("editorText") not in (None, "")
                or any(k in (("prepare", "send", "baseline") if tkey == "terminalWriteRefused" else ("write", "prepare", "send", "baseline")) for k in kinds)
                or "Do not retry" in json.dumps(r) or "NEEDS_HUMAN" in json.dumps(r)):
            raise AssertionError(f"#2: a terminal receipt ({tkey}) must stop all page operations without writing a prompt, saving a baseline or sending: {it}")
    sld = out["sleepSuccessDialog"]
    if (sld["res"].get("ok") is not False or sld["res"].get("stage") != "terminal"
            or sld["res"].get("code") != "dialog" or sld["res"].get("needsHuman") is not True
            or "SECRET_DIALOG_PROMPT" in json.dumps(sld["res"]) or sld["state"]["sendClicksTotal"]
            or sld["state"]["baselineWrites"] or sld["state"]["clickCalls"]
            or any(k in ("write", "prepare", "send", "verify") for k in sld["state"]["evaluatedKinds"])):
        raise AssertionError(f"an official JS_DIALOG notice on the sleep evaluate must stop at terminal before any write/prepare/send: {sld}")
    wur = out["writeUnknownReceipt"]
    if (wur["res"].get("ok") is not False or wur["res"].get("stage") != "type"
            or wur["res"].get("promptWritten") is not None
            or "whether the prompt was written is UNKNOWN" not in str(wur["res"].get("error", ""))
            or "WAS written" in str(wur["res"].get("error", ""))
            or wur["res"].get("baselineReady") is not False or wur["state"]["baselineWrites"]
            or wur["state"]["sendClicksTotal"]):
        raise AssertionError(f"an unparsable write receipt must report promptWritten:null with UNKNOWN wording (never WAS written) and save no baseline: {wur}")
    dcc = out["draftClickableCard"]
    if (dcc["res"].get("stage") != "composer_not_empty" or dcc["res"].get("ok") is not False or dcc["res"].get("attachmentCount", 0) < 1
            or any(c["op"] in ("goto", "tab_open", "type", "locate", "click", "snapshot") for c in dcc["state"]["calls"])
            or dcc["state"]["sendClicksTotal"] or dcc["state"]["baselineWrites"]):
        raise AssertionError(f"#1: a clickable document attachment card (role=button with a file name) must count as a pending attachment and stop reuse at composer_not_empty: {dcc}")
    doo = out["draftOpControlOnly"]
    if (doo["res"].get("ok") is not True or doo["res"].get("stage") is not None or doo["res"].get("submitted") is not True
            or not any(c["op"] == "goto" for c in doo["state"]["calls"]) or doo["state"]["sendClicksTotal"] != 1):
        raise AssertionError(f"#1: an operation-only control (remove) inside the input area must not be mistaken for an attachment card: {doo}")
    for key, label in (("draftVerbAriaCard", "aria-label starts with an operation verb"), ("draftSubtreeVerbCard", "subtree text starts with a nested remove control"), ("draftNestedCard", "nested card labelled preview + remove")):
        dvc = out[key]
        if (dvc["res"].get("stage") != "composer_not_empty" or dvc["res"].get("ok") is not False or dvc["res"].get("attachmentCount", 0) < 1
                or any(c["op"] in ("goto", "tab_open", "type", "locate", "click", "snapshot") for c in dvc["state"]["calls"])
                or dvc["state"]["sendClicksTotal"] or dvc["state"]["baselineWrites"]):
            raise AssertionError(f"#1 (L2a P1-1): a clickable document card whose {label} must still count as a pending attachment and stop reuse at composer_not_empty: {dvc}")
    dwn = out["draftNonWhitelistOpOnly"]
    if (dwn["res"].get("ok") is not True or dwn["res"].get("stage") is not None or dwn["res"].get("submitted") is not True or dwn["state"]["sendClicksTotal"] != 1):
        raise AssertionError(f"#1 (L2a fix1 P2-A): real operation controls with glyph/unit/version/abbreviation labels (移除×, Remove X, 移除 1.5MB 的文件, Remove (v2.1), 移除 e.g. this file) must not be counted as attachments: {dwn}")
    for key, label in (("draftSingleExtCard", "single-letter extension card view main.c"), ("draftDigitExtCard", "digit-led extension card preview archive.7z"), ("draftUpperSingleExtCard", "uppercase single-letter extension card view MAIN.C"), ("draftUpperDigitExtCard", "uppercase digit-led extension card open clip.3GP")):
        dvc2 = out[key]
        if (dvc2["res"].get("stage") != "composer_not_empty" or dvc2["res"].get("ok") is not False or dvc2["res"].get("attachmentCount", 0) < 1):
            raise AssertionError(f"#1 (L2b R-1): a verb-led document card labelled {label} must still count as a pending attachment and stop at composer_not_empty: {dvc2}")
    dgo = out["draftGlyphOpOnly"]
    if (dgo["res"].get("ok") is not True or dgo["res"].get("stage") is not None or dgo["res"].get("submitted") is not True or dgo["state"]["sendClicksTotal"] != 1):
        raise AssertionError(f"#1 (L2b R-2): glyph-only / glyph-before-verb operation controls (× / ×移除) must not be counted as attachments: {dgo}")
    code_stages = set(re.findall(r'stage:\s*"([a-z_]+)"', blocks[0]))
    sk_text = skill_doc_text(skill_dir)
    guide_cn = [ln for ln in sk_text.splitlines() if "若返回 " + bt + "ok: false" + bt + " 且带 " + bt + "stage" + bt + "（" in ln]
    guide_en = [ln for ln in sk_text.splitlines() if "If " + bt + "ok: false" + bt + " comes back with a " + bt + "stage" + bt + " (" in ln]
    if len(guide_cn) != 1 or len(guide_en) != 1:
        raise AssertionError(f"expected exactly 1 zh and 1 en stage guide line, got zh={len(guide_cn)} en={len(guide_en)}")
    m_cn = re.search(r"且带 " + bt + "stage" + bt + "（([^）]+)）", guide_cn[0])
    m_en = re.search(r"comes back with a " + bt + "stage" + bt + r" \(([^)]+)\)", guide_en[0])
    if not m_cn or not m_en:
        raise AssertionError("stage guide enum list missing in zh or en bullet")
    pat = bt + r"([a-z_]+)" + bt
    doc_cn = set(re.findall(pat, m_cn.group(1)))
    doc_en = set(re.findall(pat, m_en.group(1)))
    missing_in_doc = sorted(s for s in code_stages if (s not in doc_cn or s not in doc_en))
    if missing_in_doc:
        raise AssertionError(f"Stage 1 stage values missing in SKILL guide bullet: {missing_in_doc}")

    return {
        "interleavedExplicitTabs": [ta, tb],
        "noGroupToolCalls": True,
        "mixedExplicitTabsIsolated": True,
        "explicitReuseTab": 901,
        "foreignExplicitTabAllowed": True,
        "explicitCallerTabDirectGotoOnce": True,
        "stage1OriginGuardRefused": True,
        "originRefusalReturnsOriginOnly": True,
        "tabRequiredZeroToolCalls": True,
        "invalidTabIdStopsAtTabRequired": True,
        "sendAuthorizationGateBlocks": True,
        "sendUnknownNoSecondClickNoBaselineResave": True,
        "fallbackClickTransportErrorIsUnknown": True,
        "browserBoundOnEveryCall": True,
        "promptWrittenInPageOnly": True,
        "stageValuesDocumented": sorted(code_stages),
        "decoyEditorSkipped": True,
        "englishUiHappyAndFallback": True,
        "englishSnapshotSendLine": True,
        "snapshotFallbackMatchesSendMessage": True,
        "enFeedbackDecoyLookingLikeSendNeverClicked": True,
        "englishBareSendLabelMatched": True,
        "englishSnapshotDoubleSpaceMatched": True,
        "workbenchUrlRejectsWhitespace": True,
        "fallbackRecheckBlocksSend": True,
        "workbenchUrlSameOriginOnly": True,
        "editorTextChangeIsNotASendSignal": 2,
    }





def run_stage2_checks(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, STAGE2_HARNESS, {"REG_STAGE2": blocks[1], "REG_FAST_TIMERS": "1"}, tmp, "stage2_harness")
    if "innerText" in blocks[1] or "textContent" in blocks[1]:
        raise AssertionError("stage2 runner must never read page text (innerText/textContent); timeout diagnostics are fixed codes only")
    for k, stage in (("originLeft", "origin"), ("baselineMissing", "baseline")):
        r = out[k]["result"]
        if r.get("ok") is not False or r.get("stage") != stage or out[k]["evalCalls"] != 1:
            raise AssertionError(f"stage2 {k} should fail fast with stage={stage}: {out[k]}")
    gm = out["genIdMissing"]
    if gm["result"].get("ok") is not False or gm["result"].get("stage") != "validate" or gm["evalCalls"] != 0:
        raise AssertionError(f"stage2 must refuse to run without inputs.genId: {gm}")
    gmm = out["genIdMismatch"]
    if gmm["result"].get("ok") is not False or gmm["result"].get("stage") != "genid_mismatch" or gmm["hasCoverPng"]:
        raise AssertionError(f"stage2 must refuse when the page genId is not this run's: {gmm}")
    gcw = out["genIdChangesWhileWaiting"]
    if gcw["result"].get("ok") is not False or gcw["result"].get("stage") != "genid_mismatch" or gcw["hasCoverPng"]:
        raise AssertionError(f"stage2 must stop with genid_mismatch when the page genId changes while waiting: {gcw}")
    hp = out["happy"]["result"]
    if not hp.get("ok") or hp.get("w") != 1344 or hp.get("genId") != "g_stage2_1" or hp.get("attribution") != "generated-alt":
        raise AssertionError(f"stage2 happy path wrong: {hp}")
    if out["happy"]["coverGenId"] != "g_stage2_1" or out["happy"]["browsers"] != ["chrome"]:
        raise AssertionError(f"stage2 must store this run's genId and bind the browser: {out['happy']}")
    zh = out["happyZhAlt"]["result"]
    if not zh.get("ok") or zh.get("attribution") != "generated-alt":
        raise AssertionError(f"stage2 must accept a Chinese AI 生成 alt: {zh}")
    pt = out["portrait"]["result"]
    if not pt.get("ok") or pt.get("w") != 756 or pt.get("h") != 1344:
        raise AssertionError(f"stage2 must accept a 756x1344 portrait result: {pt}")
    ca = out["containerAttribution"]["result"]
    if not ca.get("ok") or ca.get("attribution") != "response-container":
        raise AssertionError(f"stage2 must accept a candidate inside a model-response container: {ca}")
    for k in ("previewAlt", "lateHistorical", "unattributed", "noContainerGenAlt", "oldReplyNewImage", "oldReplyNewNode", "oldReplyNewWrapper", "onlyGeneratedWrapper", "oldWrapperNewStable", "composerImage", "selfMatchingGeneratedImgInOldReply", "selfMatchingGeneratedImgNoContainer"):
        item = out[k]
        if item["result"].get("ok") is not False or not item["result"].get("pending") or item["hasCoverPng"]:
            raise AssertionError(f"stage2 must not pick {k}: {item}")
    if out["previewAlt"]["result"].get("stillRunning") is not True:
        raise AssertionError("stage2 must trim the stop button aria-label before matching the English 'Stop response'")
    for k in ("oldReplyNewImage", "oldReplyNewNode", "oldReplyNewWrapper", "onlyGeneratedWrapper", "oldWrapperNewStable", "noContainerGenAlt", "selfMatchingGeneratedImgInOldReply", "selfMatchingGeneratedImgNoContainer"):
        if out[k]["result"].get("attribution") != "unverified":
            raise AssertionError(f"stage2 must report attribution=unverified for {k}: {out[k]['result']}")
    if out["unattributed"]["result"].get("attribution") != "unverified":
        raise AssertionError(f"stage2 must report attribution=unverified when only unattributable images exist: {out['unattributed']['result']}")
    nsr = out["newStableReply"]["result"]
    if not nsr.get("ok") or nsr.get("attribution") != "response-container" or nsr.get("w") != 1344:
        raise AssertionError(f"stage2 must accept an image inside a new stable reply root: {nsr}")
    for k in ("previewAlt", "unattributed", "oldReplyNewImage", "oldReplyNewWrapper"):
        rr = out[k]["result"]
        if rr.get("code") != "timeout" or rr.get("pending") is not True or "tail" in rr or "normal page text" in json.dumps(rr):
            raise AssertionError(f"stage2 {k}: timeout must return only a fixed code/attribution, never page tail text: {rr}")
    # #4: real terminal mcode-browser tool errors are non-pending structured states; recoverable connection errors stay transient
    for key, stage, code, nh, rawNeedle in [
        ("toolErrTabClosed", "tab_missing", "tab_missing", False, "no longer exists"),
        ("toolErrNeedsHuman", "needs_human", "needs_human", True, "NEEDS_HUMAN"),
        ("toolErrNotConnected", "needs_human", "needs_human", True, "not connected"),
        ("toolErrRetryRefused", "retry_refused", "retry_refused", False, "Do not retry"),
        ("toolErrDeclined", "retry_refused", "retry_refused", False, "declined"),
        ("toolErrPermissionDenied", "retry_refused", "retry_refused", False, "permission"),
        ("toolErrThrowsDeclined", "retry_refused", "retry_refused", False, "declined"),
        ("toolErrBothFields", "retry_refused", "retry_refused", False, "permission"),
    ]:
        rr = out[key]["result"]
        if (rr.get("ok") is not False or rr.get("pending") is not False or rr.get("terminal") is not True
                or rr.get("transient") is not False or rr.get("stage") != stage or rr.get("code") != code
                or rr.get("needsHuman") is not nh or "withheld" not in str(rr.get("error", ""))
                or rawNeedle in json.dumps(rr)):
            raise AssertionError(f"stage2 terminal tool error {key} must return a non-pending structured state ({stage}/{code}) with fixed error text only: {rr}")
    tsu = out["toolErrSecretUrl"]["result"]
    if (tsu.get("ok") is not False or tsu.get("pending") is not True or tsu.get("transient") is not True
            or "withheld" not in str(tsu.get("error", ""))
            or any(sec in json.dumps(tsu) for sec in ("SECRET_QUERY", "SECRET_FRAGMENT", "PRIVATE_TITLE"))):
        raise AssertionError(f"P2-F1: stage2 must withhold raw browser error text (no URL query/fragment/title): {tsu}")
    for key in ("toolErrTransient", "toolErrUnknown"):
        rr = out[key]["result"]
        if (rr.get("ok") is not False or rr.get("pending") is not True or rr.get("transient") is not True
                or rr.get("terminal") is True or "stage" in rr or "withheld" not in str(rr.get("error", ""))
                or "ECONNRESET" in json.dumps(rr) or "something odd" in json.dumps(rr)):
            raise AssertionError(f"stage2 recoverable tool error {key} must stay pending:true + transient:true with fixed error text only: {rr}")
    sg = out["selfMatchingGeneratedImgInNewReply"]["result"]
    if not sg.get("ok") or sg.get("attribution") != "generated-alt" or sg.get("w") != 1344:
        raise AssertionError(f"stage2 must still accept an image whose own class matches respSel inside a NEW reply: {sg}")
    for akey in ("ambiguousReplies", "ambiguousWithEmptyReply", "rejectedThenSecondRoot"):
        amb = out[akey]["result"]
        if (amb.get("ok") is not False or amb.get("stage") != "attribution_unverified" or amb.get("code") != "ambiguous_replies"
                or amb.get("terminal") is not True or amb.get("pending") is not False or amb.get("needsHuman") is not True
                or out[akey]["hasCoverPng"]):
            raise AssertionError(f"stage2 {akey}: >1 new stable reply roots (incl. an empty reply or a rejected first image + manual second generation) must fail closed as attribution_unverified/ambiguous_replies: {out[akey]}")
    for nk, want_attr in (("newStableReply", "response-container"), ("nestedRoots", "generated-alt")):
        ng = out[nk]
        rr = ng["result"]
        if not rr.get("ok") or rr.get("attribution") != want_attr or rr.get("w") != 1344:
            raise AssertionError(f"stage2 {nk}: a single new stable reply root (nested containers of one logical reply count as one root) must accept its image: {ng}")
    nrw = out["newRootNoImageYet"]
    if (nrw["result"].get("ok") is not False or nrw["hasCoverPng"] or nrw["result"].get("pending") is not True
            or nrw["result"].get("code") != "timeout" or nrw["result"].get("attribution") != "unverified"):
        raise AssertionError(f"stage2: a single new reply root with no qualifying image yet must keep waiting (timeout, attribution unverified): {nrw}")
    po = out["priorOnlyRoot"]
    if (po["result"].get("ok") is not False or po["hasCoverPng"] or po["result"].get("attribution") != "unverified"
            or po["result"].get("pending") is not True or po["result"].get("code") != "timeout"):
        raise AssertionError(f"stage2: a reply root that already existed at the pre-click baseline must never be taken as this run's result: {po}")
    # B6: the reply roots and the candidate identity are re-checked AFTER the async decode and before any canvas write.
    d2 = out["decodeAddsSecondRoot"]
    if (d2["result"].get("ok") is not False or d2["result"].get("stage") != "attribution_unverified" or d2["result"].get("code") != "ambiguous_replies"
            or d2["result"].get("terminal") is not True or d2["result"].get("needsHuman") is not True or d2["hasCoverPng"]):
        raise AssertionError(f"B6: a second reply root appearing during decode must fail closed as ambiguous_replies without writing the canvas: {d2}")
    dd = out["decodeSrcDriftForever"]
    if (dd["result"].get("ok") is not False or dd["result"].get("pending") is not True or dd["result"].get("code") != "timeout" or dd["hasCoverPng"]):
        raise AssertionError(f"B6: a candidate whose src changes on every decode must keep waiting and never write the canvas: {dd}")
    dc1 = out["decodeSrcChangeOnce"]
    if dc1["result"].get("ok") is not True or dc1["result"].get("w") != 1344 or not dc1["hasCoverPng"]:
        raise AssertionError(f"B6: a candidate whose src changed once during decode must be skipped that round and accepted once stable again: {dc1}")
    mpc = out["missingPreClick"]
    if (mpc["result"].get("ok") is not False or mpc["result"].get("stage") != "attribution_unverified"
            or mpc["result"].get("code") != "unconfirmed_reply" or mpc["result"].get("terminal") is not True
            or mpc["result"].get("needsHuman") is not True or mpc["hasCoverPng"]):
        raise AssertionError(f"#26: Stage 2 must fail closed when the pre-click reply baseline is missing: {mpc}")
    jd = out["toolErrJsDialog"]["result"]
    if (jd.get("ok") is not False or jd.get("stage") != "needs_human" or jd.get("code") != "dialog" or jd.get("needsHuman") is not True
            or jd.get("terminal") is not True or jd.get("transient") is True or "SECRET_DIALOG_TEXT" in json.dumps(jd)):
        raise AssertionError(f"#27/#28: a JS_DIALOG error must become a terminal needs_human/dialog state without echoing the dialog text: {jd}")
    jd_ok = out["okJsDialog"]["result"]
    if (jd_ok.get("ok") is not False or jd_ok.get("stage") != "needs_human" or jd_ok.get("code") != "dialog"
            or jd_ok.get("needsHuman") is not True or jd_ok.get("terminal") is not True or jd_ok.get("pending") is not False
            or "SECRET_DIALOG_STAGE2" in json.dumps(jd_ok) or "withheld" not in str(jd_ok.get("error", ""))
            or out["okJsDialog"]["evalCalls"] != 1):
        raise AssertionError(f"the OFFICIAL ⚠️ JS_DIALOG notice on a SUCCESS receipt must be terminal needs_human/dialog with withheld text: {jd_ok}")
    jd_leg = out["okJsDialogLegacy"]["result"]
    if (jd_leg.get("ok") is not False or jd_leg.get("stage") != "needs_human" or jd_leg.get("code") != "dialog"
            or jd_leg.get("needsHuman") is not True or jd_leg.get("terminal") is not True or jd_leg.get("pending") is not False
            or "SECRET_DIALOG_STAGE2_LEGACY" in json.dumps(jd_leg) or "withheld" not in str(jd_leg.get("error", ""))
            or out["okJsDialogLegacy"]["evalCalls"] != 1):
        raise AssertionError(f"the legacy line-start JS_DIALOG receipt must remain terminal needs_human/dialog (backward compatible): {jd_leg}")
    et2 = out["evalThrows"]["result"]
    if (et2.get("ok") is not False or et2.get("pending") is not True or et2.get("transient") is not True
            or "withheld" not in str(et2.get("error", "")) or "SECRET_STAGE2_THROW" in json.dumps(et2) or out["evalThrows"]["evalCalls"] != 1):
        raise AssertionError(f"P2#16/18: a rejecting stage-2 evaluate must become the existing transient structured failure without echoing the exception: {et2}")
    ogs = out["onlySnapshot"]
    if (ogs["result"].get("ok") is not False or ogs["result"].get("stage") != "tool_binding"
            or "missing required tool: evaluate" not in str(ogs["result"].get("error", "")) or ogs["evalCalls"] != 0):
        raise AssertionError(f"P2#19: auto-resolved stage-2 prefix without evaluate must fail at tool_binding before any evaluate call: {ogs}")
    # v1.2.20 W3 (cluster 8): conversation key binding. One normal workbench -> conversation jump is pinned and the image
    # is accepted; any other mismatch (or a second change while polling) fails closed as conversation_switched.
    for k, want_pin in (("sessionKeyWorkbenchToConversationAtStart", "/app/abc123"),
                        ("sessionJumpDuringDecodeWorkbench", "/app/abc123"),
                        ("sessionJumpDuringDecodeGem", "/gem/g1")):
        j = out[k]
        if (j.get("harnessTimeout") or not j["result"].get("ok") or j["result"].get("w") != 1344
                or not j["hasCoverPng"] or j.get("winSessionKey") != want_pin):
            raise AssertionError(f"W3: a single normal workbench->conversation jump must be pinned and the image accepted ({k}): {j['result']} key={j.get('winSessionKey')}")
    for k, want_key in (("sessionSwitchedRecordedApp", "/app/abc123"),
                        ("sessionSwitchedWorkbenchToTwoConversations", "/app/abc123"),
                        ("sessionSwitchedToWorkbench", "/app/abc123"),
                        ("sessionSwitchedWorkbenchToOther", "/image")):
        j = out[k]
        r = j["result"]
        if (j.get("harnessTimeout") or r.get("ok") is not False or r.get("stage") != "attribution_unverified"
                or r.get("code") != "conversation_switched" or r.get("terminal") is not True or r.get("pending") is not False
                or r.get("needsHuman") is not True or r.get("attribution") != "unverified"
                or j["hasCoverPng"] or j.get("winCoverPng") or j.get("winSessionKey") != want_key):
            raise AssertionError(f"W3: a conversation switch must fail closed as attribution_unverified/conversation_switched without writing the canvas ({k}): {j}")
        blob = json.dumps(r)
        if any(p in blob for p in ("/app/other", "/app/abc123", "/app/s1", "/gem/", "/settings", "/image", "pathname")):
            raise AssertionError(f"W3: conversation_switched must never echo the tab path/URL ({k}): {r}")
        if "the Gemini tab's path changed" not in str(r.get("error", "")):
            raise AssertionError(f"W3: conversation_switched must carry the fixed error text ({k}): {r}")
    skm = out["sessionKeyMissing"]
    if (skm.get("harnessTimeout") or skm["result"].get("ok") is not False or skm["result"].get("stage") != "baseline"
            or skm["result"].get("pending") or skm["hasCoverPng"] or skm["evalCalls"] != 1
            or "session key (window.__geminiSessionKey) missing" not in str(skm["result"].get("error", ""))):
        raise AssertionError(f"W3: a missing conversation key must follow the existing baseline fail-fast semantics without guessing or writing the canvas: {skm}")
    # v1.2.20 W3 (cluster 9): the decode is bounded by the remaining poll budget passed from the outer clock; a hung
    # decode returns a resumable pending timeout and never draws; the last evaluate never exceeds the remaining budget.
    dh = out["decodeHangs"]
    if (dh.get("harnessTimeout") or dh["result"].get("ok") is not False or dh["result"].get("pending") is not True
            or dh["result"].get("code") != "timeout" or dh["result"].get("attribution") != "unverified"
            or dh["hasCoverPng"] or dh.get("winCoverPng") or not dh["caps"] or dh["evalCalls"] < 2):
        raise AssertionError(f"W3: a hung decode must stay within the poll budget and return a resumable pending timeout without drawing: {dh}")
    if any(c < 1000 or c > 2500 for c in dh["caps"]):
        raise AssertionError(f"W3: every evaluate poll cap must stay within the outer remaining budget (1000..2500 ms): {dh['caps']}")
    dt = out["decodeHangsTinyBudget"]
    if (dt.get("harnessTimeout") or dt["result"].get("ok") is not False or dt["result"].get("pending") is not True
            or dt["result"].get("code") != "timeout" or dt["evalCalls"] != 0 or dt["hasCoverPng"]):
        raise AssertionError(f"W3: with under 1 s of outer budget left no evaluate may be issued and the result must be a resumable pending timeout: {dt}")
    for k in ("decodeRejects", "decodeBecomesZero", "decodeIncomplete", "decodeAltToPreview", "decodeShrink", "decodeMovesToComposer"):
        j = out[k]
        r = j["result"]
        if (j.get("harnessTimeout") or r.get("ok") is not False or r.get("pending") is not True or r.get("code") != "timeout"
                or r.get("attribution") != "unverified" or j["hasCoverPng"] or j.get("winCoverPng") or j["evalCalls"] < 1):
            raise AssertionError(f"W3: a failed/shrunk/moved/zero/incomplete decode must keep waiting and never write the canvas ({k}): {j}")
    da = out["decodeAppendLast"]
    if (da.get("harnessTimeout") or not da["result"].get("ok") or da["result"].get("w") != 1344 or da["drawnSrcs"] != ["blob:decode-last"]):
        raise AssertionError(f"W3: when a qualifying image is appended to the same reply root during decode the LAST one must be saved: {da}")
    # P2-2: a non-numeric / non-finite / non-positive / absurdly large maxWaitMs must normalize to the finite positive
    # default budget (bounded polling, never an unbounded loop); a legal numeric value keeps its own budget.
    for k in ("maxWaitAbc", "maxWaitNaN", "maxWaitInfinity", "maxWaitNegative", "maxWaitZero", "maxWaitObject", "maxWaitBool", "maxWaitOmitted", "maxWaitHuge"):
        j = out[k]
        rr = j["result"]
        if (j.get("harnessTimeout") or not isinstance(rr, dict) or rr.get("ok") is not False or rr.get("pending") is not True
                or rr.get("code") != "timeout" or not (2 <= j["evalCalls"] <= 60)):
            raise AssertionError(f"P2-2: maxWaitMs={k} must normalize to the finite positive default budget and terminate (no unbounded loop): {j}")
    mv = out["maxWaitValid"]
    if (mv.get("harnessTimeout") or not isinstance(mv["result"], dict) or mv["result"].get("ok") is not False
            or mv["result"].get("pending") is not True or mv["result"].get("code") != "timeout" or mv["evalCalls"] != 3):
        raise AssertionError(f"P2-2: a legal numeric maxWaitMs must keep its own budget (25000ms / 10000ms per poll = 3 evaluates): {mv}")
    # r3: the documented 280000 ms cap is enforced for an absurdly large maxWaitMs (280000 / 10000 = 28 polls), and the
    # omitted value defaults to the same 280000 ms budget.
    for cap_key in ("maxWaitHuge", "maxWaitOmitted"):
        cj = out[cap_key]
        if cj.get("harnessTimeout") or cj["result"].get("ok") is not False or cj["result"].get("code") != "timeout" or cj["evalCalls"] != 28:
            raise AssertionError(f"r3 maxWaitMs cap: {cap_key} must be capped/defaulted to 280000 ms (28 polls at 10000ms each): {cj}")
    return {
        "stage2OriginFatal": True,
        "stage2BaselineFatal": True,
        "stage2GenIdRequired": True,
        "stage2GenIdMismatchFatal": True,
        "stage2HappyGenId": hp["genId"],
        "stage2ChineseGeneratedAlt": True,
        "stage2PortraitAccepted": True,
        "stage2ResponseContainerAccepted": True,
        "stage2PreviewAltExcludedZhEn": True,
        "stage2LateHistoricalExcluded": True,
        "stage2UnattributedStaysPending": True,
        "stage2ComposerImageExcluded": True,
        "stage2BrowserBound": True,
        "stage2SelfMatchingImgOldReplyExcluded": True,
        "stage2SelfMatchingImgNoContainerExcluded": True,
        "stage2SelfMatchingImgNewReplyAccepted": True,
        "stage2OldReplyNewWrapperExcluded": True,
        "stage2OnlyGeneratedWrapperExcluded": True,
        "stage2NewStableReplyAccepted": True,
        "stage2TimeoutHasNoPageText": True,
        "stage2GenIdChangeWhileWaitingFatal": True,
        "stage2TerminalToolErrorsNonPending": 4,
        "stage2TransientToolErrorsStayPending": 2,
        "stage2AmbiguousRepliesFailClosed": True,
        "stage2StampedRootPreferred": True,
        "stage2JsDialogNeedsHuman": True,
        "stage2ConversationJumpPinned": True,
        "stage2ConversationSwitchedFailClosed": True,
        "stage2SessionKeyMissingFatal": True,
        "stage2DecodeBoundedByBudget": True,
        "stage2DecodeFailureNoCanvas": True,
        "stage2DecodeAppendSavesLast": True,
    }





def run_edit_origin_checks(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, EDIT_HARNESS, {"REG_EDIT": blocks[0], "REG_FAST_TIMERS": "1"}, tmp, "edit_harness")

    expected_restored = {"inpAria": "上传图片", "inpHasToken": False, "inpCss": "opacity:0", "wrapAh": "true", "wrapCss": "display:none"}

    nc = out["noConfirm"]
    if nc["result"].get("stage") != "await_send_confirm" or nc["result"].get("ok") is not False:
        raise AssertionError(f"the edit script must stop at await_send_confirm without sendConfirmed: {nc['result']}")
    if nc["state"]["attachCalls"] or nc["state"]["evaluateKinds"] or nc["state"]["sendClicks"] or nc["state"]["clicks"]:
        raise AssertionError(f"await_send_confirm must not touch the page at all: {nc['state']}")
    if nc["domAfter"] != expected_restored:
        raise AssertionError(f"await_send_confirm must leave the DOM untouched: {nc['domAfter']}")
    for field in ("refImagePath", "promptSummary", "quotaNote", "target"):
        if not nc["result"].get(field):
            raise AssertionError(f"await_send_confirm must report {field}: {nc['result']}")

    it = out["invalidTabId"]
    if (it["result"].get("stage") != "tab_required" or it["result"].get("ok") is not False
            or it["result"].get("error") != "this plugin never opens tabs: open a Gemini workbench tab yourself (for example with your own browser tool) and pass its id as inputs.tabId; nothing was opened, navigated, typed or sent"
            or it["state"]["evaluateKinds"] or it["state"]["attachCalls"] or it["state"]["gotoCalls"]):
        raise AssertionError(f"an invalid tabId in reference-edit mode must stop at tab_required before any browser call: {it}")
    ng = out["nonGemini"]
    if ng["result"].get("ok") is not False or ng["result"].get("stage") != "origin" or ng["state"]["attachCalls"] or ng["domAfter"] != expected_restored:
        raise AssertionError(f"non-Gemini edit page was not stopped cleanly: {ng}")
    if "SECRET" in json.dumps(ng["result"]) or "href" in json.dumps(ng["result"]):
        raise AssertionError(f"origin refusal must not return the full href: {ng['result']}")
    if ng["winHasBase"] or ng["winGenId"]:
        raise AssertionError("origin-rejected edit must not initialize the stage-2 baseline")

    for key in ("navigatedBeforeAttach", "missingTaggedInput"):
        item = out[key]
        if item["result"].get("ok") is not False or item["result"].get("stage") != "pre_attach_check" or item["state"]["attachCalls"]:
            raise AssertionError(f"{key} did not fail pre_attach_check cleanly: {item}")
        # #23: when the page left Gemini or the tagged control is gone, the temporary upload styling must NOT be touched
        # on an unconfirmed page/control; instead the restore handle is kept and the caller is told DOM was not restored.
        if item["domAfter"] == expected_restored or item["result"].get("domRestoreFailed") is not True:
            raise AssertionError(f"{key} must keep the restore handle and report domRestoreFailed instead of touching an unconfirmed page/control: {item}")
        if "SECRET" in json.dumps(item["result"]):
            raise AssertionError(f"{key} must not leak the full URL: {item['result']}")
    ad = out["attachErrorDefinite"]
    if ad["result"].get("ok") is not False or ad["result"].get("stage") != "attach" or ad["result"].get("referenceAttached") is not False or len(ad["state"]["attachCalls"]) != 1 or ad["state"]["sendClicks"] or ad["state"]["clicks"] or "write" in ad["state"]["evaluateKinds"] or "send" in ad["state"]["evaluateKinds"]:
        raise AssertionError(f"an explicit attach_files refusal must be stage=attach with referenceAttached=false and no prompt/send: {ad}")
    if ad["result"].get("reason") != "file_input_rejected":
        raise AssertionError(f"#4/#15: an attach refusal must return its fixed reason code, not the raw tool text: {ad['result']}")
    if ad["domAfter"] != expected_restored:
        raise AssertionError(f"attach refusal DOM restore incomplete: {ad['domAfter']}")
    sto = out["attachStaleOfficial"]
    if (sto["result"].get("ok") is not False or sto["result"].get("stage") != "attach"
            or sto["result"].get("reason") != "file_input_rejected" or sto["result"].get("referenceAttached") is not False
            or sto["result"].get("previewOk") is not False or len(sto["state"]["attachCalls"]) != 1
            or sto["state"]["sendClicks"] or sto["state"]["clicks"] or "SECRET" in json.dumps(sto["result"])):
        raise AssertionError(f"P2#15: the official stale-ref attach error must be a definite attach refusal mapped to file_input_rejected (never attach_unknown) with no write/send: {sto}")
    reason_expect = {"attachThrows": "tool_threw"}
    allowed_reasons = {"receipt_unconfirmed", "interrupted", "disconnected", "no_receipt", "unknown", "tool_threw", "no_header", "header_mismatch", "path_mismatch", "unconfirmed"}
    for key in ("attachErrorTimeout", "attachErrorEmpty", "attachErrorMixedWording", "attachOutputUnconfirmed", "attachOutputEmpty", "attachOutputNoHeader", "attachOutputWrongPath", "attachOutputHeadUnconfirmed", "attachThrows"):
        item = out[key]
        rr = item["result"]
        if rr.get("reason") not in allowed_reasons or (key in reason_expect and rr.get("reason") != reason_expect[key]):
            raise AssertionError(f"#4/#15: {key} must return a fixed attach reason code ({reason_expect.get(key, 'any allowed')}): {rr}")
        if rr.get("stage") != "attach_unknown" or rr.get("ok") is not False or rr.get("referenceAttached") is not False or rr.get("previewOk") is not False or len(item["state"]["attachCalls"]) != 1 or item["state"]["sendClicks"] or item["state"]["clicks"] or "write" in item["state"]["evaluateKinds"] or "send" in item["state"]["evaluateKinds"]:
            raise AssertionError(f"{key}: an unconfirmed/lost attach receipt must be stage=attach_unknown with no referenceAttached boolean and no prompt/send: {item}")
        if item["domAfter"] != expected_restored:
            raise AssertionError(f"{key} DOM restore incomplete: {item['domAfter']}")

    hp = out["happyPath"]
    if not hp["result"].get("ok") or len(hp["state"]["attachCalls"]) != 1 or hp["state"]["attachCalls"][0].get("ref") != "e42" or hp["state"]["sendClicks"] != 1 or hp["state"]["sentTexts"] != ["只改数字 1 为 2"]:
        raise AssertionError(f"edit happy path attach/send wrong: {hp}")
    if hp["domAfter"] != expected_restored:
        raise AssertionError("happy path DOM restore incomplete")
    if hp["state"]["locateCalls"] or hp["state"]["typeCalls"]:
        raise AssertionError("the edit prompt must be written inside one page expression, not via locate/type")
    if hp["state"].get("gotoCalls", 0) != 0:
        raise AssertionError(f"an explicit reference-image edit must make ZERO goto calls: {hp['state']}")
    if hp["result"].get("promptWritten") is not True or hp["result"].get("baselineReady") is not True or "groupId" in hp["result"]:
        raise AssertionError(f"edit happy path must report promptWritten:true, baselineReady:true and no groupId: {hp['result']}")
    for key in ("happyPath", "enHappyPath", "textInputFieldArea", "thumbWithLazyHistory", "directClickNewReplyImg"):
        item = out[key]
        rr = item["result"]
        if rr.get("ok") is not True or rr.get("submitted") is not True or rr.get("referenceAttached") is not True or rr.get("previewOk") is not True or rr.get("promptWritten") is not True:
            raise AssertionError(f"edit {key}: a successful reference-image result must carry submitted=true, referenceAttached=true, previewOk=true, promptWritten=true: {rr}")

    wf = out["writeFails"]
    if (wf["result"].get("ok") is not False or wf["result"].get("stage") != "type"
            or wf["result"].get("baselineReady") is not False or wf["result"].get("promptWritten") is not True):
        raise AssertionError(f"edit write read-back mismatch must abort at stage='type' with baselineReady:false and promptWritten:true: {wf['result']}")
    if wf["state"]["sendClicks"] or wf["state"]["clicks"] or not wf["state"]["attachCalls"] or wf["state"].get("baselineWrites"):
        raise AssertionError(f"edit write failure must not send or save a baseline: {wf['state']}")
    if wf["winHasBase"] or wf["winHasBaseResponses"] or wf["winGenId"]:
        raise AssertionError("edit type failure must NOT pre-save the stage-2 baseline or genId")
    wpf = out["writeFailsPreSaveFails"]
    if wpf["result"].get("baselineReady") is not False or wpf["result"].get("promptWritten") is not True or wpf["state"]["sendClicks"] != 0 or wpf["state"].get("baselineWrites"):
        raise AssertionError(f"edit write read-back failure must report baselineReady=false and promptWritten=true with no baseline: {wpf['result']}")

    # promptWritten tri-state on the edit write call: thrown / unparsable tool call -> null (unknown), readback mismatch -> true.
    wte = out["writeToolError"]
    if (wte["result"].get("stage") != "type" or wte["result"].get("ok") is not False or wte["result"].get("baselineReady") is not False
            or wte["result"].get("promptWritten") is not None or wte["state"]["sendClicks"] or wte["state"]["clicks"]
            or wte["state"].get("baselineWrites") or wte["winHasBase"]):
        raise AssertionError(f"edit write tool error must report promptWritten:null, baselineReady:false and no baseline/send: {wte}")
    etw = out["evalThrowsOnWrite"]
    if (etw["result"].get("stage") != "type" or etw["result"].get("ok") is not False or etw["result"].get("baselineReady") is not False
            or etw["result"].get("promptWritten") is not None or etw["state"]["sendClicks"] or etw["state"]["clicks"]
            or etw["state"].get("baselineWrites")):
        raise AssertionError(f"edit write evaluate throw must report promptWritten:null, baselineReady:false and no baseline/send: {etw}")

    # P1: a pure-text document card (no img / file input) beside the confirmed preview inside the SAME outer container ->
    # prepare stops at attachment_set with referenceAttached:true, extraAttachments>=1 and ZERO send clicks.
    p1 = out["outerTextDocCardBesidePreview"]
    p1r = p1["result"]
    if (p1r.get("stage") != "attachment_set" or p1r.get("ok") is not False or p1r.get("referenceAttached") is not True
            or (p1r.get("extraAttachments") or 0) < 1 or p1["state"]["sendClicks"] or p1["state"]["clicks"]
            or len(p1["state"]["attachCalls"]) != 1 or "send" in p1["state"]["evaluateKinds"]):
        raise AssertionError(f"P1: a pure-text file card beside the image preview in the same outer container must stop at attachment_set with referenceAttached:true and zero send clicks: {p1}")
    # B11: the preview-owned label rule and the operation-control rule share one file-extension definition, so .7z / .3gp /
    # .c filenames inside the confirmed preview card count as extra attachments instead of being treated as preview labels.
    for b11key in ("keepCardText7z", "keepCardText3gp", "keepCardTextC"):
        kc = out[b11key]
        kcr = kc["result"]
        if (kcr.get("stage") != "attachment_set" or kcr.get("ok") is not False or kcr.get("referenceAttached") is not True
                or (kcr.get("extraAttachments") or 0) < 1 or kc["state"]["sendClicks"] or kc["state"]["clicks"]
                or "send" in kc["state"]["evaluateKinds"]):
            raise AssertionError(f"B11: a pure-text file label with extension .7z/.3gp/.c inside the confirmed preview card must stop at attachment_set with zero send clicks ({b11key}): {kc}")
    # B12: a second ordinary image inserted into the preview's own card after the first preview confirmation is an extra
    # attachment (no same-container exemption), stopping at attachment_set with zero send clicks.
    b12 = out["secondImgInPreviewCardAfterConfirm"]
    b12r = b12["result"]
    if (b12r.get("stage") != "attachment_set" or b12r.get("ok") is not False or b12r.get("referenceAttached") is not True
            or (b12r.get("extraAttachments") or 0) < 1 or b12["state"]["sendClicks"] or b12["state"]["clicks"]
            or "send" in b12["state"]["evaluateKinds"]):
        raise AssertionError(f"B12: a second ordinary image inside the preview card after confirmation must stop at attachment_set with zero send clicks: {b12}")
    # B4/#15: a background reference-verification receipt is background_pending: the host taskId is passed through
    # verbatim, the fixed message says still running + cleanup state unknown + do NOT re-run + nothing uploaded/written
    # or sent, and there are zero uploads/writes/sends.
    b4 = out["refVerifyBackground"]
    b4r = b4["result"]
    b4_err = str(b4r.get("error", ""))
    if (b4r.get("stage") != "ref_path" or b4r.get("ok") is not False or b4r.get("reason") != "background_pending"
            or b4r.get("taskId") != "bg-ref-1"
            or "background_pending" not in b4_err or "do NOT re-run" not in b4_err
            or "nothing was uploaded/written or sent" not in b4_err or "UNKNOWN" not in b4_err
            or "still running" not in b4_err
            or b4["state"]["attachCalls"] or b4["state"]["sendClicks"] or b4["state"]["clicks"]
            or "write" in b4["state"]["evaluateKinds"] or "send" in b4["state"]["evaluateKinds"]):
        raise AssertionError(f"B4/#15: a background reference-verification receipt must stop at ref_path with reason background_pending, the original taskId, a fixed do-not-rerun message and zero uploads/writes/sends: {b4}")

    # JS_DIALOG on a SUCCESS (non-isError) receipt in edit mode: terminal dialog needs_human; send keeps submitState:unknown.
    sd_edit = out["sendSuccessDialog"]
    if (sd_edit["result"].get("stage") != "terminal" or sd_edit["result"].get("code") != "dialog"
            or sd_edit["result"].get("needsHuman") is not True or sd_edit["result"].get("terminal") is not True
            or sd_edit["result"].get("submitState") != "unknown" or sd_edit["result"].get("referenceAttached") is not True
            or sd_edit["result"].get("baselineReady") is not True
            or "SECRET_DIALOG_EDIT" in json.dumps(sd_edit["result"]) or "verify" in sd_edit["state"]["evaluateKinds"]
            or sd_edit["state"]["sendClicks"] != 1 or sd_edit["state"]["clicks"]):
        raise AssertionError(f"edit JS_DIALOG on a successful send receipt must be terminal dialog with submitState unknown and withheld text: {sd_edit}")
    wd_edit = out["writeSuccessDialog"]
    if (wd_edit["result"].get("stage") != "terminal" or wd_edit["result"].get("code") != "dialog"
            or wd_edit["result"].get("needsHuman") is not True
            or wd_edit["result"].get("promptWritten") is not None
            or "whether the prompt was written is UNKNOWN" not in str(wd_edit["result"].get("error", ""))
            or "SECRET_DIALOG_EDIT" in json.dumps(wd_edit["result"]) or wd_edit["state"]["sendClicks"]
            or any(k in ("prepare", "send") for k in wd_edit["state"]["evaluateKinds"])):
        raise AssertionError(f"edit JS_DIALOG on a successful write receipt must be terminal dialog with promptWritten:null (unknown) and withheld text: {wd_edit}")
    td_edit = out["thumbSuccessDialog"]
    if (td_edit["result"].get("stage") != "terminal" or td_edit["result"].get("code") != "dialog"
            or td_edit["result"].get("needsHuman") is not True
            or td_edit["result"].get("referenceAttached") is not True
            or "(the reference image IS attached)" not in str(td_edit["result"].get("error", ""))
            or td_edit["result"].get("promptWritten") is not False
            or "SECRET_DIALOG_EDIT" in json.dumps(td_edit["result"])
            or any(k in ("write", "prepare", "send") for k in td_edit["state"]["evaluateKinds"])
            or td_edit["state"]["sendClicks"]):
        raise AssertionError(f"an official JS_DIALOG notice on the reference preview evaluate must be terminal dialog with the reference image reported attached and no write/send: {td_edit}")

    # Host-side tab permission error during the edit busy check surfaces as a terminal receipt.
    tte = out["tabTerminalError"]
    if (tte["result"].get("stage") != "terminal" or tte["result"].get("code") != "tab_missing"
            or tte["result"].get("ok") is not False
            or tte["state"]["attachCalls"] or tte["state"]["sendClicks"] or tte["state"]["clicks"]
            or tte["result"].get("referenceAttached") is not False or tte["result"].get("promptWritten") is not False
            or any(k in ("unhide", "preattach", "thumb", "write", "prepare", "send") for k in tte["state"]["evaluateKinds"])):
        raise AssertionError(f"a host-side tab permission error during the edit busy check must become a terminal receipt before any upload/write/send: {tte}")

    for key in ("composerNotEmptyDraft", "composerNotEmptyAttachment"):
        item = out[key]
        rr = item["result"]
        if (rr.get("stage") != "composer_not_empty" or rr.get("ok") is not False or rr.get("referenceAttached") is not False
                or rr.get("previewOk") is not False or item["state"]["attachCalls"] or item["state"]["sendClicks"]
                or item["state"]["clicks"] or "write" in item["state"]["evaluateKinds"] or "send" in item["state"]["evaluateKinds"]
                or item["domAfter"] != expected_restored):
            raise AssertionError(f"#1/#5: an edit target whose prompt input area already holds a draft or attachment must stop at composer_not_empty before any upload/write/send: {item}")
    prp = out["previewReplacedBeforePrepare"]
    if (prp["result"].get("stage") != "preview_lost" or prp["result"].get("ok") is not False or prp["result"].get("referenceAttached") is not True
            or prp["result"].get("previewOk") is not False or prp["state"]["sendClicks"] or prp["state"]["clicks"] or len(prp["state"]["attachCalls"]) != 1):
        raise AssertionError(f"#2: a replaced preview before sending must never fall back to the new image; it stops at preview_lost with no click: {prp}")
    for key in ("extraAttachmentBeforePrepare", "extraAttachmentBeforeSend"):
        item = out[key]
        rr = item["result"]
        if (rr.get("stage") != "attachment_set" or rr.get("ok") is not False or rr.get("referenceAttached") is not True
                or (rr.get("extraAttachments") or 0) < 1 or item["state"]["sendClicks"] or item["state"]["clicks"]):
            raise AssertionError(f"#2/#5: an unapproved extra attachment beside the confirmed preview must stop at attachment_set with no send click: {item}")
        if key == "extraAttachmentBeforePrepare" and "send" in item["state"]["evaluateKinds"]:
            raise AssertionError(f"#2: an extra attachment must already block at prepare, before the send expression runs: {item['state']['evaluateKinds']}")
        if key == "extraAttachmentBeforeSend" and "send" not in item["state"]["evaluateKinds"]:
            raise AssertionError(f"#2: the send expression must perform the last-moment extra-attachment check: {item['state']['evaluateKinds']}")
    epa = out["existingPdfAttachment"]
    if (epa["result"].get("stage") != "composer_not_empty" or epa["result"].get("ok") is not False
            or epa["result"].get("referenceAttached") is not False or epa["result"].get("attachmentCount", 0) <= 0
            or epa["state"]["attachCalls"] or epa["state"]["sendClicks"] or epa["state"]["clicks"]
            or "write" in epa["state"]["evaluateKinds"] or "send" in epa["state"]["evaluateKinds"]
            or epa["domAfter"] != expected_restored):
        raise AssertionError(f"P1-F2: an existing non-image attachment (PDF) in the edit input area must stop at composer_not_empty before any upload/write/send: {epa}")
    for key in ("extraPdfBeforeSend", "smallExtraBeforeSend"):
        item = out[key]
        rr = item["result"]
        if (rr.get("stage") != "attachment_set" or rr.get("ok") is not False or rr.get("referenceAttached") is not True
                or (rr.get("extraAttachments") or 0) < 1 or item["state"]["sendClicks"] or item["state"]["clicks"]):
            raise AssertionError(f"P1-F2: an unapproved extra attachment added after the preview ({key}) must stop at attachment_set without clicking send: {item}")
    for key in ("previewCardNestedOnly", "previewCardWithRemove", "previewCardNestedThumb"):
        item = out[key]
        rr = item["result"]
        if (rr.get("ok") is not True or rr.get("submitted") is not True or rr.get("stage") is not None
                or (rr.get("extraAttachments") or 0) != 0 or len(item["state"]["attachCalls"]) != 1 or item["state"]["sendClicks"] != 1):
            raise AssertionError(f"P2-D1: nested/control elements inside the confirmed preview card must not be counted as unapproved extra attachments ({key}): {item}")
    osc = out["outerSiblingCard"]
    rr = osc["result"]
    if (rr.get("stage") != "attachment_set" or rr.get("ok") is not False or (rr.get("extraAttachments") or 0) < 1 or osc["state"]["sendClicks"]):
        raise AssertionError(f"P2-D1: a new attachment card inside an outer matching container (not the preview's own card) must still be counted as an extra attachment: {osc}")
    oscd = out["outerSiblingCardDirect"]
    rr = oscd["result"]
    if (rr.get("stage") != "attachment_set" or rr.get("ok") is not False or (rr.get("extraAttachments") or 0) < 1 or oscd["state"]["sendClicks"]):
        raise AssertionError(f"P2-D1: a new attachment card with its own payload inside a matching container that also wraps the preview directly must still be counted: {oscd}")

    em = out["editorMissing"]
    # With the prompt editor missing, upload preparation stops at editor_missing BEFORE any attach_files call: nothing is
    # uploaded, written or sent, and the DOM is restored.
    if (em["result"].get("stage") != "editor_missing" or em["result"].get("ok") is not False or em["state"]["attachCalls"]
            or em["state"]["sendClicks"] or em["state"]["baselineWrites"] or em["result"].get("referenceAttached") is not False
            or em["result"].get("previewOk") is not False or em["domAfter"] != expected_restored):
        raise AssertionError(f"a missing Gemini prompt box must abort at editor_missing without uploading, writing or sending: {em}")

    pf = out["prepareFails"]
    pfr = pf["result"]
    if (pfr.get("stage") != "prepare_unknown" or pf["state"]["sendClicks"] or pf["state"]["clicks"]
            or pfr.get("baselineReady") is not False or pfr.get("promptWritten") is not True or pfr.get("referenceAttached") is not True
            or "NOT confirmed" not in str(pfr.get("error", "")) or "prompt was written" not in str(pfr.get("error", ""))):
        raise AssertionError(f"a failed prepare expression must stop at prepare_unknown with baselineReady:false and real promptWritten/referenceAttached flags: {pf}")
    prf = out["prepareRefused"]
    prr = prf["result"]
    if (prr.get("stage") != "terminal" or prr.get("code") != "retry_refused" or prf["state"]["sendClicks"] or prf["state"]["clicks"]
            or prr.get("baselineReady") is not False or prr.get("promptWritten") is not True or prr.get("referenceAttached") is not True
            or "NOT confirmed" not in str(prr.get("error", "")) or "raw tool text withheld" not in str(prr.get("error", ""))):
        raise AssertionError(f"a refused prepare after writing must stop at terminal with baselineReady:false and preserve promptWritten/referenceAttached: {prf}")

    rbs = out["revertBeforeSend"]
    if (rbs["result"].get("stage") != "type" or rbs["result"].get("ok") is not False or rbs["result"].get("baselineReady") is not True
            or rbs["result"].get("promptReady") is not False or rbs["result"].get("submitted") is not False
            or rbs["state"]["sendClicks"] or rbs["state"]["clicks"] or rbs["result"].get("referenceAttached") is not True):
        raise AssertionError(f"edit prompt drift right before the direct click must stop at stage=type with baselineReady:true and zero clicks: {rbs}")

    srl = out["sendReceiptLost"]
    if srl["result"].get("stage") != "send_unknown" or srl["result"].get("submitState") != "unknown":
        raise AssertionError(f"a lost edit send receipt must be reported as send_unknown: {srl['result']}")
    if srl["state"]["sendClicks"] != 1 or srl["state"]["clicks"] != 0 or srl["state"]["baselineWrites"] != 1:
        raise AssertionError(f"edit send_unknown must not click again or re-save the baseline: {srl['state']}")

    # Direct in-page send only: a missing send button stops at send_button_missing with zero clicks and no snapshot/click fallback.
    for key in ("fallbackWorks", "fallbackZhSendMessage", "fallbackClickFails", "fallbackClickDoesNothing", "fallbackGenerating", "fallbackDrifted", "fallbackNewImage"):
        eitem = out[key]
        er = eitem["result"]
        if (er.get("stage") != "send_button_missing" or er.get("ok") is not False or er.get("submitted") is not False
                or er.get("baselineReady") is not True or er.get("promptReady") is not True
                or er.get("referenceAttached") is not True
                or eitem["state"]["sendClicks"] or eitem["state"]["clicks"] or eitem["state"]["decoySendClicks"]
                or "verify" in eitem["state"]["evaluateKinds"]):
            raise AssertionError(f"edit {key}: no DOM send button -> send_button_missing with zero clicks and no fallback: {eitem}")

    for key in ("sendReceiptEmpty", "sendReceiptNoSent", "sendReceiptSentNotBool"):
        item = out[key]
        if item["result"].get("stage") != "send_unknown" or item["result"].get("submitState") != "unknown" or item["state"]["clicks"] or item["result"].get("referenceAttached") is not True:
            raise AssertionError(f"an incomplete edit send receipt ({key}) must be send_unknown with no fallback click: {item}")

    df = out["decoyFirst"]
    if not df["result"].get("ok") or df["decoyText"] != "DECOY_EDIT" or df["state"]["sentTexts"] != ["只改数字 1 为 2"]:
        raise AssertionError(f"edit must write/send the real prompt editor only: {df}")
    en_hp = out["enHappyPath"]
    if not en_hp["result"].get("ok") or en_hp["state"]["sendClicks"] != 1 or len(en_hp["state"]["attachCalls"]) != 1:
        raise AssertionError(f"edit English UI happy path wrong: {en_hp}")
    for key in ("enSnapshotFallback", "enSnapshotDoubleSpace", "enSnapDecoyLooksLikeSend"):
        item = out[key]
        if (item["result"].get("stage") != "send_button_missing" or item["result"].get("ok") is not False
                or item["state"]["sendClicks"] or item["state"]["clicks"] or item["state"]["decoySendClicks"]):
            raise AssertionError(f"edit {key}: sendBtnMissing must stop at send_button_missing with zero clicks (no snapshot fallback): {item}")
    edl2 = out["enDomDecoyLooksLikeSend"]
    if not edl2["result"].get("ok") or edl2["state"]["sendClicks"] != 1 or edl2["state"]["decoySendClicks"] != 0:
        raise AssertionError("edit: a DOM decoy labelled 'Send message feedback' must never be clicked")

    for ekey, item in out.items():
        st3 = item.get("state") if isinstance(item, dict) else None
        if isinstance(st3, dict):
            if st3.get("decoySendClicks"):
                raise AssertionError(f"edit {ekey} clicked the Send feedback decoy button")
            if st3.get("browsers") and any(b != "chrome" for b in st3["browsers"]):
                raise AssertionError(f"edit {ekey} lost the browser binding: {st3['browsers']}")

    # referenceAttached: false before attach_files, true from the thumbnail check onwards; origin after attach is its own stage
    for key in ("nonGemini", "navigatedBeforeAttach", "missingTaggedInput", "attachErrorDefinite", "editorMissing", "uploadOutsideArea", "noInputAreaSemantics", "areaIsBody", "areaIsHtml", "areaContainsReply", "composerNotEmptyDraft", "composerNotEmptyAttachment"):
        if out[key]["result"].get("referenceAttached") is not False:
            raise AssertionError(f"{key} failed before/at attach_files and must report referenceAttached=false: {out[key]['result']}")
    for key, item in out.items():
        kinds = item.get("state", {}).get("evaluateKinds", [])
        if "thumb" in kinds and item["result"].get("referenceAttached") is not True:
            raise AssertionError(f"edit {key} ran past attach_files and must report referenceAttached=true: {item['result']}")
        if ("unhide" in kinds and "thumb" not in kinds
                and item["result"].get("stage") not in ("attach_unknown", "upload_restore", "terminal")
                and item["result"].get("referenceAttached") is not False and item["result"].get("attachOutcome") != "attached"):
            raise AssertionError(f"edit {key} stopped before attach_files and must report referenceAttached=false: {item['result']}")
    tt = out["thumbThrows"]
    ttr = tt["result"]
    if (ttr.get("ok") is not False or ttr.get("stage") != "thumb" or ttr.get("referenceAttached") is not True
            or ttr.get("previewOk") is not False or tt["state"]["sendClicks"] or tt["state"]["clicks"]
            or "SECRET" in json.dumps(ttr) or "raw bridge error" in json.dumps(ttr)
            or "write" in tt["state"]["evaluateKinds"] or "send" in tt["state"]["evaluateKinds"]):
        raise AssertionError(f"P2#16/17: a rejecting preview-wait evaluate must become the fixed stage=thumb failure with referenceAttached=true and the raw exception withheld: {tt}")
    unc = out["uncRefPath"]
    unc_path = "\\\\server\\share\\ref image.png"
    if (unc["result"].get("ok") is not True or unc["result"].get("submitted") is not True
            or len(unc["state"]["attachCalls"]) != 1
            or unc["state"]["attachCalls"][0].get("paths") != [unc_path]
            or unc["state"]["sendClicks"] != 1 or "SECRET" in json.dumps(unc["result"])):
        raise AssertionError(f"P2#14: a Windows UNC reference path must pass JS untouched (no POSIX absolute-path filter or trim) and reach attach_files/receipt matching unchanged: {unc}")
    for key in ("happyPath", "enHappyPath", "fallbackWorks", "attachErrorDefinite", "attachStaleOfficial", "attachThrows",
                "attachOutputUnconfirmed", "thumbLazyHistoryElement", "thumbThrows", "uploadOutsideArea", "areaIsBody",
                "composerNotEmptyDraft", "editorMissing"):
        if out[key]["state"].get("refCleanups") != 1:
            raise AssertionError(f"P2#4: the verified private reference snapshot must be cleaned up exactly once after upload ends or fails ({key}): {out[key]['state'].get('refCleanups')} {out[key]['result'].get('stage')}")
    for key in ("noConfirm", "invalidTabId", "nonGemini"):
        if out[key]["state"].get("refCleanups") != 0:
            raise AssertionError(f"P2#4: a run rejected before reference verification must not report a snapshot cleanup ({key}): {out[key]['state'].get('refCleanups')}")
    for key in ("thumbLazyHistoryElement", "thumbLazyHistoryNewNode", "thumbLazyReplyModelResponse", "thumbLazyHistoryUserMsg", "thumbOldElementInAreaLateSrc", "thumbOutsideBlob"):
        item = out[key]
        r = item["result"]
        if r.get("stage") != "thumb" or r.get("ok") is not False or len(item["state"]["attachCalls"]) != 1:
            raise AssertionError(f"{key}: a lazy-loading historical image must not pass as the reference thumbnail: {r}")
        if item["state"]["sendClicks"] or item["state"]["clicks"] or "write" in item["state"]["evaluateKinds"] or "send" in item["state"]["evaluateKinds"]:
            raise AssertionError(f"{key}: without a composer preview nothing may be written or sent: {item['state']}")
        if "SECRET" in json.dumps(r):
            raise AssertionError(f"{key} must not leak the full URL: {r}")
    tl = out["thumbWithLazyHistory"]
    if not tl["result"].get("ok") or tl["result"].get("referenceAttached") is not True or tl["state"]["sendClicks"] != 1 or tl["state"]["sentTexts"] != ["只改数字 1 为 2"]:
        raise AssertionError(f"a lazy-loading historical image must not block a real composer preview: {tl}")
    for key in ("navigatedAfterAttachBeforeWrite", "navigatedAfterAttachBeforeSend"):
        item = out[key]
        r = item["result"]
        if r.get("stage") != "origin_after_attach" or r.get("ok") is not False or len(item["state"]["attachCalls"]) != 1:
            raise AssertionError(f"{key}: leaving Gemini after attach must be origin_after_attach: {r}")
        if item["state"]["sendClicks"] or item["state"]["clicks"]:
            raise AssertionError(f"{key}: nothing may be sent after the tab left Gemini: {item['state']}")
        dumped = json.dumps(r)
        if "SECRET" in dumped or "not uploaded" in dumped or "unknown" not in dumped:
            raise AssertionError(f"{key}: must say the upload state is unknown, never 'not uploaded', and never leak the URL: {r}")
    # No snapshot/click fallback path exists any more: if the single in-page send expression returns sent:false because
    # the send button is missing, a navigation after that expression cannot trigger any recheck, snapshot or click.
    for key in ("navigatedAfterAttachBeforeFallback", "navigatedAfterFallbackRecheck", "navigatedAfterFallbackClick"):
        item = out[key]
        r = item["result"]
        if (r.get("stage") != "send_button_missing" or r.get("ok") is not False or r.get("submitted") is not False
                or r.get("referenceAttached") is not True or len(item["state"]["attachCalls"]) != 1
                or item["state"]["sendClicks"] or item["state"]["clicks"]
                or "recheck" in item["state"]["evaluateKinds"] or "verify" in item["state"]["evaluateKinds"]):
            raise AssertionError(f"{key}: with no snapshot fallback a missing send button must stop at send_button_missing with no recheck/verify (zero clicks): {item}")
    ndc = out["navigatedAfterDirectClick"]
    # A navigation that lands right after the direct in-page click is caught by the post-click origin check: submitState
    # stays unknown and nothing is clicked again.
    if (ndc["result"].get("stage") != "send_unknown" or ndc["result"].get("submitState") != "unknown"
            or ndc["result"].get("ok") is not False or ndc["result"].get("referenceAttached") is not True
            or ndc["state"]["sendClicks"] != 1 or ndc["state"]["clicks"] != 0
            or "SECRET" in json.dumps(ndc["result"])):
        raise AssertionError(f"a navigation right after the direct in-page click must be caught by the post-click origin check (send_unknown, submitState unknown, no extra click): {ndc}")
    for key in ("happyPath", "enHappyPath", "fallbackWorks", "writeFails", "sendReceiptLost", "fallbackBlocked"):
        if key in out and out[key]["result"].get("referenceAttached") is not True:
            raise AssertionError(f"{key} must carry referenceAttached=true")
    for key in ("previewLostBeforeSend", "previewLostBeforeFallback"):
        item = out[key]
        rr = item["result"]
        if rr.get("stage") != "preview_lost" or rr.get("ok") is not False or rr.get("referenceAttached") is not True or item["state"]["sendClicks"] or item["state"]["clicks"] or "verify" in item["state"]["evaluateKinds"]:
            raise AssertionError(f"edit {key}: a missing preview before sending must stop at preview_lost with nothing clicked: {item}")
    dcd = out["directClickDoesNothing"]
    rr = dcd["result"]
    if rr.get("stage") != "send_unknown" or rr.get("submitState") != "unknown" or rr.get("ok") is not False or dcd["state"]["sendClicks"] != 1 or dcd["state"]["clicks"] != 0 or dcd["state"]["baselineWrites"] != 1 or rr.get("referenceAttached") is not True:
        raise AssertionError(f"edit direct click with no visible effect must be send_unknown without a fallback click: {dcd}")
    dcre = out["directClickRemovesEditor"]
    rr = dcre["result"]
    if rr.get("stage") != "send_unknown" or rr.get("submitState") != "unknown" or rr.get("ok") is not False or dcre["state"]["sendClicks"] != 1 or dcre["state"]["clicks"] != 0 or dcre["state"]["baselineWrites"] != 1 or rr.get("referenceAttached") is not True:
        raise AssertionError(f"edit: a click that removes the prompt editor must not count as a landed submission: {dcre}")
    for key in ("directClickUnrelatedImg", "directClickOldReplyImg"):
        item = out[key]
        rr = item["result"]
        if rr.get("stage") != "send_unknown" or rr.get("ok") is not False or item["state"]["sendClicks"] != 1 or item["state"]["clicks"] != 0 or item["state"]["baselineWrites"] != 1:
            raise AssertionError(f"edit {key}: an unrelated or old-reply image must not confirm the submission: {item}")
    dnr = out["directClickNewReplyImg"]
    if not dnr["result"].get("ok") or not dnr["result"].get("submitted") or dnr["state"]["sendClicks"] != 1 or dnr["state"]["clicks"] != 0 or dnr["result"].get("referenceAttached") is not True:
        raise AssertionError(f"edit direct click confirmed by a new reply image must succeed without a fallback click: {dnr}")
    dgc = out["directClickGenIdChanged"]
    rr = dgc["result"]
    if rr.get("stage") != "genid" or rr.get("ok") is not False or dgc["state"]["sendClicks"] != 0 or dgc["state"]["clicks"] != 0 or rr.get("referenceAttached") is not True or rr.get("baselineReady") is not True:
        raise AssertionError(f"edit genId change before the direct click must stop at stage=genid: {dgc}")
    fgc = out["fallbackGenIdChanged"]
    rr = fgc["result"]
    if rr.get("stage") != "genid" or rr.get("ok") is not False or fgc["state"]["sendClicks"] != 0 or fgc["state"]["clicks"] != 0 or rr.get("referenceAttached") is not True:
        raise AssertionError(f"edit genId change before the fallback click must stop at stage=genid: {fgc}")
    for key in ("uploadOutsideArea", "noInputAreaSemantics", "areaIsBody", "areaIsHtml", "areaContainsReply"):
        item = out[key]
        rr = item["result"]
        if (rr.get("stage") != "upload_area" or rr.get("ok") is not False or rr.get("referenceAttached") is not False or rr.get("previewOk") is not False
                or item["state"]["attachCalls"] or item["state"]["sendClicks"] or item["state"]["clicks"]
                or "write" in item["state"]["evaluateKinds"] or "send" in item["state"]["evaluateKinds"] or item["domAfter"] != expected_restored):
            raise AssertionError(f"edit {key}: an upload control outside a confirmable explicit input area must stop at upload_area BEFORE any upload/write/send with the DOM restored: {item}")
    tfa = out["textInputFieldArea"]
    if not tfa["result"].get("ok") or tfa["state"]["sendClicks"] != 1:
        raise AssertionError(f"edit: a text-input-field container must be accepted as the input area: {tfa}")
    for key in ("attachUnconfirmedInFilename", "attachNotFoundInFilename"):
        item = out[key]
        if not item["result"].get("ok") or len(item["state"]["attachCalls"]) != 1 or item["state"]["sendClicks"] != 1:
            raise AssertionError(f"edit {key}: a legal file name containing 'unconfirmed'/'not found' must still attach normally: {item}")
    for key in ("attachOutputPrefixSimilarPath", "attachOutputWrongRef", "attachOutputPathOnlyInStatus", "attachDataLineRefusalWord", "attachNonErrorRefusalWord", "attachErrorDataLineNoRefusal"):
        item = out[key]
        rr = item["result"]
        if rr.get("stage") != "attach_unknown" or rr.get("ok") is not False or rr.get("referenceAttached") is not False or rr.get("previewOk") is not False or len(item["state"]["attachCalls"]) != 1 or item["state"]["sendClicks"] or item["state"]["clicks"] or "write" in item["state"]["evaluateKinds"] or "send" in item["state"]["evaluateKinds"]:
            raise AssertionError(f"edit {key}: a receipt whose header/path does not exactly match this run must be attach_unknown, not attached: {item}")
    aed = out["attachErrorDisabled"]
    if aed["result"].get("stage") != "attach" or aed["result"].get("ok") is not False or aed["result"].get("referenceAttached") is not False or aed["result"].get("previewOk") is not False or aed["state"]["sendClicks"] or aed["state"]["clicks"]:
        raise AssertionError(f"edit: a disabled upload control is a definite refusal (stage=attach, nothing uploaded/sent): {aed}")
    aep = out["attachErrorPathWordsDefinite"]
    if aep["result"].get("stage") != "attach" or aep["result"].get("referenceAttached") is not False or aep["result"].get("previewOk") is not False or aep["state"]["sendClicks"] or aep["state"]["clicks"]:
        raise AssertionError(f"edit: a definite refusal whose text quotes a file name with 'unconfirmed'/'not found' must stay a refusal: {aep}")
    dce = out["directClickChangesEditorText"]
    if dce["result"].get("stage") != "send_unknown" or dce["result"].get("submitState") != "unknown" or dce["result"].get("ok") is not False or dce["state"]["sendClicks"] != 1 or dce["state"]["clicks"] != 0 or dce["result"].get("referenceAttached") is not True:
        raise AssertionError(f"edit: an editor turned into another non-empty text must be send_unknown, not a landed send: {dce}")
    cdc = out["clickableDocCardAtStart"]
    if (cdc["result"].get("stage") != "composer_not_empty" or cdc["result"].get("ok") is not False or cdc["result"].get("attachmentCount", 0) < 1 or cdc["state"]["attachCalls"] or cdc["state"]["sendClicks"] or cdc["state"]["clicks"]):
        raise AssertionError(f"#1: a clickable document attachment card in the edit composer must count as an attachment and stop at composer_not_empty before upload: {cdc}")
    ecb = out["extraClickableCardBeforeSend"]
    if (ecb["result"].get("stage") != "attachment_set" or ecb["result"].get("ok") is not False or ecb["result"].get("extraAttachments", 0) < 1 or ecb["state"]["sendClicks"]):
        raise AssertionError(f"#1: an extra clickable document card appearing beside the confirmed reference preview must be reported as attachment_set before sending: {ecb}")

    # --- v1.2.20 W1 (cluster 5/6/7/13): snapshot identity recheck, handle ownership, unhide guards, reference write guard ---
    # W1-5: the private reference snapshot replaced between verification and attach_files fails closed with snapshot_changed.
    sc = out["snapshotChanged"]
    scr = sc["result"]
    if (scr.get("ok") is not False or scr.get("stage") != "pre_attach_check" or scr.get("reason") != "snapshot_changed"
            or scr.get("referenceAttached") is not False or scr.get("previewOk") is not False
            or sc["state"]["attachCalls"] or sc["state"]["sendClicks"] or sc["state"]["clicks"]
            or (sc["state"].get("recheckCalls") or 0) < 1 or sc.get("editorText") != ""
            or any(k in ("write", "prepare", "send") for k in sc["state"]["evaluateKinds"])):
        raise AssertionError(f"W1: a reference snapshot replaced after verification must fail closed (snapshot_changed) with zero attach/write/send: {sc}")
    # W1-4: official JS-alert notice lines after a bash JSON receipt still parse; a truncated JSON + notice stays refused.
    rvn = out["refVerifyNotice"]
    if rvn["result"].get("ok") is not True or rvn["result"].get("submitted") is not True or rvn["state"]["sendClicks"] != 1:
        raise AssertionError(f"W1: a bash verification receipt followed by official JS-alert notice lines must still parse: {rvn['result']}")
    rvt = out["refVerifyTruncatedNotice"]
    if (rvt["result"].get("ok") is not False or rvt["result"].get("stage") != "ref_path" or rvt["result"].get("reason") != "snapshot_invalid"
            or rvt["state"]["attachCalls"] or rvt["state"]["sendClicks"]):
        raise AssertionError(f"W1: a truncated verification JSON followed by a notice line must stay refused (snapshot_invalid) with zero upload: {rvt['result']}")
    # W1-6a: an unreleased upload handle or a foreign tagged element blocks unhide without touching the DOM.
    untouched = {"inpAria": "上传图片", "inpHasToken": False, "inpCss": "opacity:0", "wrapAh": "true", "wrapCss": "display:none"}
    for key in ("uploadRestorePendingHandle", "uploadRestorePendingTagged"):
        it = out[key]
        rr = it["result"]
        if (rr.get("stage") != "upload_restore_pending" or rr.get("ok") is not False
                or rr.get("referenceAttached") is not False or rr.get("previewOk") is not False
                or rr.get("domRestoreFailed") is not True
                or it["state"]["attachCalls"] or it["state"]["sendClicks"] or it["state"]["clicks"]
                or it["domAfter"] != untouched
                or it["foreignAfter"]["token"] != "other_run_token" or it["foreignAfter"]["css"] != "opacity:0.5"
                or (key == "uploadRestorePendingHandle" and it["foreignHandleKept"] is not True)
                or (key == "uploadRestorePendingTagged" and it["winHasTmpUploadEls"] is not False)
                or any(k in ("write", "prepare", "send", "restore", "thumb", "preattach") for k in it["state"]["evaluateKinds"])):
            raise AssertionError(f"W1: an existing unreleased handle / foreign tagged element must stop unhide at upload_restore_pending with domRestoreFailed, zero DOM change and no upload/write/send ({key}): {it}")
    # W1-6b: a terminal receipt on unhide sets domRestoreFailed and makes no further page call.
    ut = out["unhideTerminal"]
    utr = ut["result"]
    if (utr.get("stage") != "terminal" or utr.get("ok") is not False or utr.get("code") != "retry_refused"
            or utr.get("domRestoreFailed") is not True or utr.get("referenceAttached") is not False
            or ut["state"]["attachCalls"] or ut["state"]["sendClicks"] or ut["state"]["clicks"]
            or any(k in ("restore", "preattach", "thumb", "write", "prepare", "send") for k in ut["state"]["evaluateKinds"])):
        raise AssertionError(f"W1: a terminal receipt on unhide must set domRestoreFailed:true and stop with zero further page calls: {ut}")
    # W1-6c: restoreUpload only accepts this run's UP_TOKEN handle; a foreign handle is neither claimed/cleared nor modified.
    rfh = out["restoreForeignHandle"]
    rfhr = rfh["result"]
    if (rfhr.get("stage") != "upload_restore" or rfhr.get("ok") is not False or rfhr.get("referenceAttached") is not True
            or rfhr.get("domRestoreFailed") is not True or "withheld" not in str(rfhr.get("domRestoreError", ""))
            or len(rfh["state"]["attachCalls"]) != 1 or rfh["state"]["sendClicks"] or rfh["state"]["clicks"]
            or rfh["foreignAfter"]["token"] != "other_run_token" or rfh["foreignAfter"]["css"] != "opacity:0.5"
            or rfh["foreignAfter"]["aria"] is not None or rfh["foreignHandleKept"] is not True):
        raise AssertionError(f"W1: restoreUpload must fail closed (foreign_handle) on a foreign handle without clearing it or touching its DOM: {rfh}")
    # W1-7: an extra attachment beside the confirmed preview now stops the reference write BEFORE any edit action.
    if p1r.get("promptWritten") is not False or p1.get("editorText") != "" or "prepare" in p1["state"]["evaluateKinds"]:
        raise AssertionError(f"W1: an extra attachment beside the confirmed preview must stop at attachment_set before the prompt write (promptWritten:false, editor untouched, no prepare): promptWritten={p1r.get('promptWritten')} editor={p1.get('editorText')!r} kinds={p1['state']['evaluateKinds']}")
    for rkey in ("restoreThrows", "restoreToolError"):
        it = out[rkey]
        rr = it["result"]
        if (rr.get("ok") is not False or rr.get("stage") != "upload_restore" or rr.get("referenceAttached") is not True
                or rr.get("domRestoreFailed") is not True or "withheld" not in str(rr.get("domRestoreError", ""))
                or len(it["state"]["attachCalls"]) != 1 or it["state"]["sendClicks"] or it["state"]["clicks"]
                or "SECRET_RESTORE" in json.dumps(rr) or it["winHasTmpUploadEls"] is not True
                or any(k in ("write", "prepare", "send") for k in it["state"]["evaluateKinds"])):
            raise AssertionError(f"upload_restore: a {rkey} during upload restore must stop BEFORE preview/write/send with stage upload_restore, referenceAttached:true, domRestoreFailed:true and fixed text: {it}")
    rdecl = out["restoreDeclined"]
    rdr = rdecl["result"]
    if (rdr.get("ok") is not False or rdr.get("stage") != "terminal" or rdr.get("code") != "retry_refused" or rdr.get("referenceAttached") is not True
            or rdr.get("domRestoreFailed") is not True or len(rdecl["state"]["attachCalls"]) != 1 or rdecl["state"]["sendClicks"]
            or rdecl["state"]["clicks"] or "write" in rdecl["state"]["evaluateKinds"] or "prepare" in rdecl["state"]["evaluateKinds"]
            or "send" in rdecl["state"]["evaluateKinds"] or "prompt" in rdecl["state"]["evaluateKinds"] or "raw tool text withheld" not in str(rdr.get("error", ""))):
        raise AssertionError(f"#3/#15: an explicit refusal while restoring the upload control after a confirmed attach must stop at terminal with referenceAttached:true, domRestoreFailed:true and no write/send: {rdecl}")
    for bkey in ("busyTab", "busyTabPriorState"):
        it = out[bkey]
        rr = it["result"]
        if (rr.get("stage") != "tab_busy" or rr.get("ok") is not False or it["state"]["attachCalls"] or it["state"]["sendClicks"] or it["state"]["clicks"] or it["state"]["baselineWrites"]
                or any(k in ("unhide", "preattach", "thumb", "write", "prepare", "send", "baseline") for k in it["state"]["evaluateKinds"])):
            raise AssertionError(f"#25: a busy tab must stop at tab_busy before upload/write/baseline with zero sends: {it}")
    bp = out["busyTabPriorState"]
    if bp["winCoverGenId"] != "prior_gen" or bp["winGenId"] != "prior_gen" or bp["winBaseSize"] != 1 or bp["winCoverPng"] != "data:image/png;base64,PRIOR":
        raise AssertionError(f"#25: a busy tab check must leave the prior run's genId, baselines and cached image untouched so that run can continue in Stage 2: {bp}")
    sfl = out["snapshotFailedLeft"]
    rr = sfl["result"]
    if (rr.get("stage") != "ref_path" or rr.get("reason") != "snapshot_failed" or rr.get("ok") is not False or rr.get("snapshotCleanupFailed") is not True
            or sfl["state"]["refCleanups"] < 1 or sfl["state"]["attachCalls"] or rr.get("referenceAttached") is not False):
        raise AssertionError(f"#3/#21: a failed reference snapshot whose private dir cannot be removed must clean the handle, flag snapshotCleanupFailed and stop before upload: {sfl}")
    sfc = out["snapshotFailedClean"]
    rr = sfc["result"]
    if (rr.get("stage") != "ref_path" or rr.get("reason") != "snapshot_failed" or rr.get("ok") is not False or rr.get("snapshotCleanupFailed") is not None
            or sfc["state"]["refCleanups"] or sfc["state"]["attachCalls"]):
        raise AssertionError(f"#3/#21: a failed reference snapshot that was fully removed must be reported once without a phantom cleanup failure: {sfc}")
    rne = out["receiptNoExitCode"]
    rr = rne["result"]
    if (rr.get("stage") != "ref_path" or rr.get("reason") != "receipt_unconfirmed" or rr.get("ok") is not False or rne["state"]["refCleanups"] != 1
            or rne["state"]["attachCalls"] or rr.get("snapshotCleanupFailed") is not None or rr.get("referenceAttached") is not False):
        raise AssertionError(f"#22: a verification receipt with a snapshot handle but no numeric exit code must clean the handle and report receipt_unconfirmed (not invalid_image): {rne}")
    hp_c = out["happyPath"]["state"]
    if hp_c.get("refCleanupsAtSend") != 0 or hp_c.get("refCleanups") != 1:
        raise AssertionError(f"#24: the reference snapshot must exist while the page consumes it (cleanup after the send confirmation, not before): {hp_c}")
    fbw_c = out["fallbackWorks"]["state"]
    if fbw_c.get("refCleanups") != 1 or fbw_c.get("sendClicks") or fbw_c.get("clicks"):
        raise AssertionError(f"#24: a missing send button must still clean the reference snapshot once through the unified exit with zero clicks: {fbw_c}")
    if out["previewLostBeforeSend"]["state"].get("refCleanups") != 1:
        raise AssertionError("#24: an early failure must still clean the reference snapshot through the unified exit")
    # P2-5: official tail notice lines (appended by the extension to every tool result) are stripped from attach receipts
    # through the shared stripOfficialNotices; non-official / malformed tail lines are never stripped.
    for key in ("attachOfficialNoticeBenign", "attachOfficialNoticeClosedOnly", "attachOfficialNoticeFlagWord"):
        item = out[key]
        rr = item["result"]
        if (rr.get("ok") is not True or rr.get("submitted") is not True or rr.get("referenceAttached") is not True
                or rr.get("previewOk") is not True or rr.get("promptWritten") is not True
                or len(item["state"]["attachCalls"]) != 1 or item["state"]["sendClicks"] != 1 or item["domAfter"] != expected_restored):
            raise AssertionError(f"P2-5: official tail notice line(s) must not affect attach receipt parsing ({key}): {rr} state={item['state']}")
    aon = out["attachErrorRefusalOfficialNotice"]
    aonr = aon["result"]
    if (aonr.get("ok") is not False or aonr.get("stage") != "attach" or aonr.get("reason") != "file_input_rejected"
            or aonr.get("referenceAttached") is not False or aonr.get("previewOk") is not False
            or len(aon["state"]["attachCalls"]) != 1 or aon["state"]["sendClicks"] or aon["state"]["clicks"]
            or aon["domAfter"] != expected_restored):
        raise AssertionError(f"P2-5: a definite refusal followed by official notice lines containing closed/timed out must stay a refusal (never attach_unknown): {aon}")
    for key in ("attachOfficialNoticeNotStripped", "attachMalformedOfficialNotice"):
        item = out[key]
        rr = item["result"]
        if (rr.get("stage") != "attach_unknown" or rr.get("ok") is not False or rr.get("referenceAttached") is not False
                or rr.get("previewOk") is not False or len(item["state"]["attachCalls"]) != 1
                or item["state"]["sendClicks"] or item["state"]["clicks"] or item["domAfter"] != expected_restored):
            raise AssertionError(f"P2-5: a non-official / malformed tail line must never be stripped (the unconfirmed status still flags as attach_unknown) ({key}): {item}")
    return {
        "editSendAuthorizationGateBlocks": True,
        "editInputAreaSemanticsEnforced": 6,
        "editReceiptLineStructureParsed": 6,
        "editEditorTextChangeNotSendSignal": 2,
        "editComposerDraftOrAttachmentBlocked": 2,
        "editPreviewIdentityNeverFallsBack": True,
        "editExtraAttachmentsBlocked": 2,
        "editGateLeavesDomUntouched": True,
        "editInvalidTabIdRejected": True,
        "nonGeminiStopped": True,
        "originRefusalReturnsOriginOnly": True,
        "preAttachRecheckAborts": 2,
        "taggedRefNotDecoy": "e42",
        "domRestoreVerified": True,
        "editPromptWrittenInPageOnly": True,
        "editTypeAbortPreSavesBaseline": True,
        "editPreSaveFailureBaselineReadyFalse": True,
        "editSendUnknownNoSecondClick": True,
        "editFallbackClicksRealSendOnce": True,
        "editSnapshotFallbackMatchesSendMessage": True,
        "editDecoySkipped": True,
        "editEnglishUiHappyFallback": True,
        "editReferenceAttachedBeforeAndAfterAttach": True,
        "editOriginAfterAttachDistinctStage": 2,
        "editNoSnapshotFallback": True,
        "editPostClickOriginCheck": True,
        "editThumbRequiresNewComposerPreview": True,
        "editLazyHistoryNeverCountsAsThumbnail": 2,
        "editFeedbackDecoyNeverClicked": True,
        "editBrowserBoundOnEveryCall": True,
        "editFallbackRecheckBlocksSend": True,
        "editAttachTriState": True,
        "editThumbInputAreaScoped": True,
        "editPreviewLostBeforeSend": True,
        "editDirectClickVerified": True,
        "editGenIdChangeStopsBeforeClick": True,
    }





def _extract_balanced_calls(text: str, fn_name: str) -> list[str]:
    """Extract call argument code views for `fn_name(` and bracket forms like `fn_name"](`.

    Lexical rules: single/double-quoted strings, backtick template strings (with backslash
    escapes) and // or /* */ comments are skipped during paren matching, so `)` inside a
    string/comment cannot close the call early. For the returned code view, string contents
    are replaced by `""` and comments are removed, so keywords inside strings/comments cannot
    spoof or hide parameter keys. Unbalanced parens raise AssertionError naming fn_name.
    Declared boundary: JS regex literals (e.g. /\)/) are NOT parsed as regex tokens and
    group_done/tab_close example args must stay flat literals (accepted limit).
    """
    out = []
    pos = 0
    pat = re.compile(re.escape(fn_name) + r"""(?:["']\])?\(""")
    while True:
        m = pat.search(text, pos)
        if not m:
            break
        start = m.end()
        depth = 1
        i = start
        code_buf = []
        while i < len(text) and depth > 0:
            ch = text[i]
            if ch in ('"', "'", "`"):
                q = ch
                i += 1
                while i < len(text):
                    if text[i] == "\\":
                        i += 2
                        continue
                    if text[i] == q:
                        i += 1
                        break
                    i += 1
                code_buf.append('""')
                continue
            if ch == "/" and i + 1 < len(text) and text[i + 1] == "*":
                end = text.find("*/", i + 2)
                if end < 0:
                    raise AssertionError(f"unterminated block comment in {fn_name} call at offset {i}")
                i = end + 2
                continue
            if ch == "/" and i + 1 < len(text) and text[i + 1] == "/":
                end = text.find("\n", i + 2)
                i = len(text) if end < 0 else end
                continue
            if ch == "(":
                depth += 1
                code_buf.append(ch)
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    i += 1
                    break
                code_buf.append(ch)
            else:
                code_buf.append(ch)
            i += 1
        if depth != 0:
            raise AssertionError(f"unbalanced parens for {fn_name} at offset {m.start()}")
        out.append("".join(code_buf))
        pos = i
    return out


def _validate_tc_args(args: str) -> None:
    low = args.lower()
    if "tabid" not in low or "groupid" in low:
        raise AssertionError(f"tab_close call missing tabId or passing groupId: tab_close({args})")
    if "browser" not in low:
        raise AssertionError(f"tab_close call missing the run's browser binding: tab_close({args})")


def run_keep_contract_text_check(skill_dir: Path) -> dict:
    skill_text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    # This plugin never touches tab groups: the skill must not document any group tool invocation.
    for fn in ("group_done", "group_status", "tab_open"):
        calls = _extract_balanced_calls(skill_text, fn)
        if calls:
            raise AssertionError(f"SKILL.md must not document any {fn}(...) invocation: {calls}")
    for bad in ('stage: "group"', 'stage: "open"', 'stage: "group_create_unverified"'):
        if bad in skill_text:
            raise AssertionError(f"SKILL.md must not document the removed stage {bad}")
    docs = [skill_text,
            (skill_dir / "references" / "return-values.zh.md").read_text(encoding="utf-8"),
            (skill_dir / "references" / "return-values.en.md").read_text(encoding="utf-8")]
    root = skill_dir.parent.parent
    for name in ("README.md", "README.en.md"):
        docs.append((root / name).read_text(encoding="utf-8"))
    joined = "\n".join(docs)
    for gone in ("serialGroupConfirmed", "keptGroupIds", "groupTask", "GROUP_TASK",
                 "group_create_unverified", "keptGroupRestore", "`group`", "`open`"):
        if gone in joined:
            raise AssertionError(f"docs must not mention the removed group flow token {gone!r}")

    tc_calls = _extract_balanced_calls(skill_text, "tab_close")
    if len(tc_calls) < 3:
        raise AssertionError(f"expected at least 3 tab_close(...) call sites, found {len(tc_calls)}")
    for args in tc_calls:
        _validate_tc_args(args)
    try:
        _validate_tc_args("tabId")
    except AssertionError as exc:
        if "browser" not in str(exc):
            raise AssertionError(f"unexpected tab_close validation error: {exc}")
    else:
        raise AssertionError("tab_close without the browser binding passed validation")

    # Lexer self-tests: string/comment parens and bracket-form calls stay balanced and keyword-spoofing is masked.
    tpl_comment_src = 'tab_close({ tabId, /* ) fake */ note: `a)b(c`, // ) keep: false\n browser })'
    tpl_ext = _extract_balanced_calls(tpl_comment_src, "tab_close")
    if len(tpl_ext) != 1 or "groupid" in tpl_ext[0].lower():
        raise AssertionError(f"template/comment parens should not split or truncate call: {tpl_ext}")
    _validate_tc_args(tpl_ext[0])
    n2_src = 'tab_close({ tabId, browser, note: ")" })'
    n2_extracted = _extract_balanced_calls(n2_src, "tab_close")
    if len(n2_extracted) != 1 or '""' not in n2_extracted[0]:
        raise AssertionError(f"string-paren truncation still present: {n2_extracted}")
    esc_src = "tab_close({ tabId, browser, note: 'it\\')s' })"
    esc_ext = _extract_balanced_calls(esc_src, "tab_close")
    if len(esc_ext) != 1:
        raise AssertionError(f"escaped-quote string parsing broken: {esc_ext}")
    bracket_src = 'tools[p + "tab_close"]({ tabId, browser })'
    bracket_ext = _extract_balanced_calls(bracket_src, "tab_close")
    if len(bracket_ext) != 1:
        raise AssertionError(f"bracket-form tab_close call not extracted: {bracket_ext}")
    comment_only = _extract_balanced_calls('tab_close({ tabId, browser /* groupId */ })', "tab_close")
    if len(comment_only) != 1 or "groupid" in comment_only[0].lower():
        raise AssertionError(f"comment content leaked into code view: {comment_only}")
    try:
        _extract_balanced_calls("prose tab_close({ tabId, browser }", "tab_close")
    except AssertionError as exc:
        if "unbalanced parens for tab_close" not in str(exc):
            raise AssertionError(f"unexpected unbalanced error message: {exc}")
    else:
        raise AssertionError("unbalanced tab_close call did not raise")
    return {"noGroupToolInvocationsInDocs": True, "tabCloseCallSites": len(tc_calls), "docStaleGroupTokensAbsent": True}


def run_crop_check(cover_tools: Path, tmp: Path) -> dict:
    cases = 0
    for w, h in [(3000, 1000), (1344, 756), (1000, 1000)]:
        src = tmp / f"src_{w}_{h}.png"
        Image.new("RGBA", (w, h), (200, 100, 50, 200)).save(src)
        for asp in [None, 1.0]:
            od = tmp / f"crop_{w}_{h}_{asp}"
            cmd = [sys.executable, str(cover_tools), f"--png={src}", f"--out-dir={od}", "--mode=wechat"]
            if asp is not None:
                cmd += [f"--aspect={asp}"]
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

    od_h = tmp / "hyphen_direct"
    src = tmp / "src_1344_756.png"
    proc = subprocess.run([sys.executable, str(cover_tools), f"--png={src}", f"--out-dir={od_h}", "--prefix=-direct", "--mode=raw"], capture_output=True, text=True, timeout=30)
    if proc.returncode != 0 or not (od_h / "-direct.png").is_file():
        raise AssertionError(f"cover_tools --prefix=-direct failed: {proc.stdout} {proc.stderr}")
    return {"cropCases": cases, "directEqualsHyphenPrefix": True}


def run_type_abort_stage2_recovery_check(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, CROSS_STAGE_HARNESS, {"REG_STAGE1": blocks[0], "REG_STAGE2": blocks[1]}, tmp, "cross_stage_recovery")
    r1, r2, rneg = out["r1"], out["r2"], out["rNeg"]
    # A type failure NEVER saves the stage-2 baseline: baselineReady:false, promptWritten:true (read-back mismatch), no
    # window.__geminiBaseSrcs and no window.__geminiGenId written.
    if (r1.get("ok") is not False or r1.get("stage") != "type" or r1.get("baselineReady") is not False
            or r1.get("promptWritten") is not True or not r1.get("genId") or out["baseOk"] or out.get("winGenId") is not None):
        raise AssertionError(f"stage1 type abort must report baselineReady:false/promptWritten:true and NOT save any baseline or genId: {out}")
    if r1.get("tabId") != 902 or r2.get("tabId") != 902 or out["tab901Editor"] != "":
        raise AssertionError(f"cross-stage recovery must stay on the explicit r1.tabId 902 and not touch tab 901: {out}")
    if r2.get("ok") is not False or r2.get("stage") != "baseline" or r2.get("pending") or "__geminiBaseSrcs missing" not in str(r2.get("error", "")) or out.get("coverGenId") is not None:
        raise AssertionError(f"stage2 after a type-abort manual send must fail fast at stage=baseline because no baseline was saved: {r2}")
    if "genId mismatch" not in blocks[2] or "GEN_ID" not in blocks[2]:
        raise AssertionError("stage3 must verify this run's genId")
    if rneg.get("ok") is not False or rneg.get("pending") or "__geminiBaseSrcs missing" not in str(rneg.get("error", "")):
        raise AssertionError(f"stage2 missing-baseline negative control must stay fail-fast: {rneg}")
    return {"typeAbortNoBaselineSaved": True, "typeAbortPromptWrittenTrue": True, "manualSendWithoutBaselineFailsFast": True, "stage3GenIdCheckVerifiedStatically": True, "missingBaselineStillFatal": True}





_BRAND_RE = re.compile(r"(?i)(?<![A-Za-z0-9])(?:gemini|chrome|google|api|key|nano|banana)(?![A-Za-z0-9])")
_EN_WORD_RE = re.compile(r"[A-Za-z]{3,}")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _mask_brands(text: str) -> str:
    """Blank out brand / technical proper nouns (Gemini, Chrome, API Key, ...) while keeping offsets."""
    return _BRAND_RE.sub(lambda m: " " * len(m.group(0)), text)


def _english_words(text: str) -> list[str]:
    """English words left after removing brand / technical proper nouns."""
    return _EN_WORD_RE.findall(_mask_brands(text))


def _assert_english_first(name: str, text: str, min_words: int, require_chinese: bool = True) -> None:
    masked = _mask_brands(text)
    words = _EN_WORD_RE.findall(masked)
    if len(words) < min_words:
        raise AssertionError(f"{name} must keep real English copy beyond brand words (got {words}): {text[:80]!r}")
    m_cjk = _CJK_RE.search(text)
    if not require_chinese:
        if m_cjk:
            raise AssertionError(f"{name} must stay English-only on this branch: {text[:80]!r}")
        return
    if not m_cjk:
        raise AssertionError(f"{name} must keep the Chinese copy too: {text[:80]!r}")
    m_en = _EN_WORD_RE.search(masked)
    if not m_en or m_en.start() > m_cjk.start():
        raise AssertionError(f"{name} must put the real English segment (brand words excluded) before the Chinese one: {text[:80]!r}")


def run_bilingual_metadata_check(skill_dir: Path) -> dict:
    plugin_json = json.loads((skill_dir.parents[1] / ".minimax-plugin" / "plugin.json").read_text(encoding="utf-8"))
    fields = {"displayName": plugin_json.get("displayName", ""), "description": plugin_json.get("description", "")}
    for i, q in enumerate(plugin_json.get("exampleQueries", [])):
        fields[f"exampleQueries[{i}]"] = q
    en_only = not any(_CJK_RE.search(v) for v in fields.values())
    for name, text in fields.items():
        _assert_english_first(f"plugin.json {name}", text, 2, require_chinese=not en_only)
    if len(plugin_json.get("exampleQueries", [])) != 3 or plugin_json.get("name") != "gemini-image":
        raise AssertionError("plugin.json exampleQueries/name changed unexpectedly")
    sk_text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    doc_text = skill_doc_text(skill_dir)
    fm = re.findall(r'^description:\s*"(.*)"$', sk_text, re.M)
    if len(fm) != 1:
        raise AssertionError(f"expected exactly 1 frontmatter description line, got {len(fm)}")
    sk_en_only = not _CJK_RE.search(fm[0])
    _assert_english_first("SKILL.md frontmatter description", fm[0], 5, require_chinese=not sk_en_only)
    for needle in ["Enter a prompt for Gemini", "Send message", "Aspect ratio", "Send feedback", "workbenchUrl", "local only", "skip the temporary-upload path", "ask for explicit consent", "明确同意", "发送消息", "send_button_missing", "upload_restore"]:
        if needle not in doc_text:
            raise AssertionError(f"English guidance missing in SKILL.md/references: {needle}")
    en_read = [ln for ln in sk_text.splitlines() if "If the model can read images directly" in ln]
    zh_read = [ln for ln in sk_text.splitlines() if "主模型能直接看图" in ln]
    if len(en_read) != 1 or "local only" not in en_read[0] or "do **not** `read` the image" not in en_read[0]:
        raise AssertionError(f"English read-branch privacy clause missing: {en_read}")
    if len(zh_read) != 1 or "本地" not in zh_read[0] or "不要用 `read` 读这张图" not in zh_read[0]:
        raise AssertionError(f"Chinese read-branch privacy clause missing: {zh_read}")
    return {"pluginJsonLanguageMode": "en-only" if en_only else "bilingual", "skillDescriptionLanguageMode": "en-only" if sk_en_only else "bilingual", "pluginJsonFields": sorted(fields), "englishGuidePresent": True, "englishFirstEnforced": (not en_only) and (not sk_en_only), "privacyReadPathCovered": True}


def run_cover_tools_safety_check(cover_tools: Path, tmp: Path) -> dict:
    """Output-name reservation, symlink refusal, explicit overwrite and ASCII-only JSON."""
    src_a = tmp / "safe_a.png"
    src_b = tmp / "safe_b.png"
    Image.new("RGB", (1344, 756), (10, 200, 30)).save(src_a)
    Image.new("RGB", (1344, 756), (200, 10, 30)).save(src_b)

    def run(args, env_extra=None):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run([sys.executable, "-B", str(cover_tools)] + args, capture_output=True, env=env, timeout=60)
        return proc.returncode, proc.stdout, proc.stderr

    out = tmp / "safe_out"
    rc, so, _ = run([f"--png={src_a}", f"--out-dir={out}", "--mode=wechat"])
    r1 = json.loads(so.decode("ascii"))
    if rc != 0 or not r1["ok"] or r1["nameSuffix"] != "":
        raise AssertionError(f"first round must use the plain names: {r1}")
    rc, so, _ = run([f"--png={src_b}", f"--out-dir={out}", "--mode=wechat"])
    r2 = json.loads(so.decode("ascii"))
    if rc != 0 or not r2["ok"] or not r2["nameSuffix"]:
        raise AssertionError(f"second round in the same directory must be renamed, not overwritten: {r2}")
    names1 = {Path(f["file"]).name for f in r1["files"]}
    names2 = {Path(f["file"]).name for f in r2["files"]}
    if names1 & names2:
        raise AssertionError(f"two rounds in one directory produced overlapping names: {names1} {names2}")
    if Image.open(r1["files"][0]["file"]).getpixel((5, 5)) != (10, 200, 30) or Image.open(r2["files"][0]["file"]).getpixel((5, 5)) != (200, 10, 30):
        raise AssertionError("a later round overwrote an earlier round's image")
    if len(r1["files"]) != 3 or len(r2["files"]) != 3:
        raise AssertionError("each round must still write its own three files")
    # A cluster: the second round reports its real -N paths in result.files, which is the only thing the visual check may read
    by_w = {f["w"]: Path(f["file"]).name for f in r2["files"] if f["file"].endswith(".jpg")}
    if by_w != {2400: "cover-1.jpg", 900: "cover-1_900x383.jpg"} or Path(r2["files"][0]["file"]).name != "cover-1.png":
        raise AssertionError(f"the second round must report its actual -N paths in result.files: {r2['files']}")

    link_dir = tmp / "safe_link"
    link_dir.mkdir()
    outside = tmp / "outside_target.txt"
    outside.write_text("DO NOT TOUCH", encoding="utf-8")
    os.symlink(outside, link_dir / "cover.png")
    rc, so, _ = run([f"--png={src_a}", f"--out-dir={link_dir}", "--mode=raw"])
    r3 = json.loads(so.decode("ascii"))
    if rc != 0 or not r3["ok"] or r3["nameSuffix"] == "":
        raise AssertionError(f"an existing symlink must be treated as a taken name: {r3}")
    if outside.read_text(encoding="utf-8") != "DO NOT TOUCH" or not os.path.islink(link_dir / "cover.png"):
        raise AssertionError("the symlink target outside the output directory was modified")
    rc, so, _ = run([f"--png={src_a}", f"--out-dir={link_dir}", "--mode=raw", "--overwrite"])
    r4 = json.loads(so.decode("ascii"))
    if rc != 1 or r4.get("ok") is not False or "non-regular" not in str(r4.get("error", "")):
        raise AssertionError(f"--overwrite must refuse a symlink / non-regular target: {r4}")
    if outside.read_text(encoding="utf-8") != "DO NOT TOUCH":
        raise AssertionError("--overwrite must not follow a symlink")

    rc, so, _ = run([f"--png={src_b}", f"--out-dir={out}", "--mode=raw", "--overwrite"])
    r5 = json.loads(so.decode("ascii"))
    if rc != 0 or not r5["ok"] or r5["nameSuffix"] != "" or not Path(r5["files"][0]["file"]).is_file():
        raise AssertionError(f"explicit --overwrite must replace an existing regular file: {r5}")

    zh_dir = tmp / "中文目录"
    zh_dir.mkdir()
    rc, so, se = run([f"--png={src_a}", f"--out-dir={zh_dir}", "--mode=raw", "--prefix=封面"], env_extra={"PYTHONIOENCODING": "ascii", "LC_ALL": "C"})
    r6 = json.loads(so.decode("ascii"))
    if rc != 0 or not r6["ok"] or not Path(r6["files"][0]["file"]).is_file() or Path(r6["files"][0]["file"]).name != "封面.png":
        raise AssertionError(f"a Chinese directory/prefix must still work under a non-UTF-8 pipe: rc={rc} {so!r} {se!r}")
    if any(b > 127 for b in so):
        raise AssertionError("the JSON printed to stdout must be pure ASCII")
    # D cluster: a prefix must be a plain file name (no drive letter, separator or parent reference), in default and overwrite mode
    bad_dir = tmp / "safe_bad_prefix"
    bad_dir.mkdir()
    for bad in ("C:foo", "a:stream", "cover:x", "c:", "a/b", "..", "x\\y", "a\\b"):
        for extra in ([], ["--overwrite"]):
            rc, so, _ = run([f"--png={src_a}", f"--out-dir={bad_dir}", "--mode=wechat", f"--prefix={bad}"] + extra)
            r = json.loads(so.decode("ascii"))
            if rc != 1 or r.get("ok") is not False or "prefix" not in str(r.get("error", "")):
                raise AssertionError(f"--prefix={bad!r} must be refused (extra={extra}): rc={rc} {r}")
    if any(bad_dir.iterdir()):
        raise AssertionError(f"a refused prefix must not create any file: {list(bad_dir.iterdir())}")
    rc, so, _ = run([f"--png={src_a}", f"--out-dir={bad_dir}", "--mode=raw", "--prefix=ok-name"])
    r7 = json.loads(so.decode("ascii"))
    if rc != 0 or not r7["ok"] or Path(r7["files"][0]["file"]).name != "ok-name.png":
        raise AssertionError(f"a plain prefix must still work: {r7}")
    # D cluster: new files are private (0600, never forced 0644) and an overwrite keeps the existing mode (never widens it)
    def run_umask(args, mask):
        return subprocess.run([sys.executable, "-B", str(cover_tools)] + args, capture_output=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"), preexec_fn=lambda: os.umask(mask), timeout=60)
    strict_dir = tmp / "safe_umask_077"
    proc = run_umask([f"--png={src_a}", f"--out-dir={strict_dir}", "--mode=raw"], 0o077)
    r8 = json.loads(proc.stdout.decode("ascii"))
    if proc.returncode != 0 or not r8["ok"] or stat.S_IMODE(os.lstat(r8["files"][0]["file"]).st_mode) != 0o600:
        raise AssertionError(f"a new file must be private (0600, also under umask 077): rc={proc.returncode} {r8} {oct(stat.S_IMODE(os.lstat(r8['files'][0]['file']).st_mode))}")
    os.chmod(r8["files"][0]["file"], 0o640)
    proc = run_umask([f"--png={src_b}", f"--out-dir={strict_dir}", "--mode=raw", "--overwrite"], 0o022)
    if proc.returncode != 0 or stat.S_IMODE(os.lstat(r8["files"][0]["file"]).st_mode) != 0o640:
        raise AssertionError(f"--overwrite must keep the existing file mode 0640 instead of widening it: {oct(stat.S_IMODE(os.lstat(r8['files'][0]['file']).st_mode))}")
    if Image.open(r8["files"][0]["file"]).getpixel((5, 5)) != (200, 10, 30):
        raise AssertionError("--overwrite must replace the content")
    loose_dir = tmp / "safe_umask_022"
    proc = run_umask([f"--png={src_a}", f"--out-dir={loose_dir}", "--mode=raw"], 0o022)
    r9 = json.loads(proc.stdout.decode("ascii"))
    if proc.returncode != 0 or stat.S_IMODE(os.lstat(r9["files"][0]["file"]).st_mode) != 0o600:
        raise AssertionError(f"a new file must stay 0600 even under a permissive umask (never world-readable by default): {oct(stat.S_IMODE(os.lstat(r9['files'][0]['file']).st_mode))}")
    # D cluster, in-process: a reservation failing midway leaves no placeholder; a later write failing keeps completed files
    import contextlib
    import importlib.util
    import io
    spec = importlib.util.spec_from_file_location("cover_tools_reg", cover_tools)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    real_reserve, real_safe_save = mod._reserve, mod.safe_save
    def run_main(argv):
        old_argv, buf = sys.argv, io.StringIO()
        sys.argv = [str(cover_tools)] + argv
        try:
            with contextlib.redirect_stdout(buf):
                rc = mod.main()
        finally:
            sys.argv = old_argv
        return rc, json.loads(buf.getvalue().strip().splitlines()[-1])
    calls = {"n": 0}
    def flaky_reserve(pth):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("simulated reservation failure")
        return real_reserve(pth)
    mod._reserve = flaky_reserve
    d_fail = tmp / "second_reserve_fails"
    d_fail.mkdir()
    try:
        rc, r10 = run_main([f"--png={src_a}", f"--out-dir={d_fail}", "--mode=wechat"])
    finally:
        mod._reserve = real_reserve
    d_fail_visible = sorted(x.name for x in d_fail.iterdir() if not x.name.startswith(".gemini-cover-"))
    if rc != 1 or r10.get("ok") is not False or "simulated reservation failure" not in r10.get("error", "") or d_fail_visible:
        raise AssertionError(f"a reservation failing midway must leave no placeholder: rc={rc} {r10} {d_fail_visible}")
    calls["n"] = 0
    def flaky_save(im, target, fmt, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("simulated disk full on the second file")
        return real_safe_save(im, target, fmt, **kw)
    mod.safe_save = flaky_save
    d_keep = tmp / "second_write_fails"
    d_keep.mkdir()
    try:
        rc, r11 = run_main([f"--png={src_a}", f"--out-dir={d_keep}", "--mode=wechat"])
    finally:
        mod.safe_save = real_safe_save
    kept = sorted(pth.name for pth in d_keep.iterdir() if not pth.name.startswith(".gemini-cover-"))
    if rc != 1 or r11.get("ok") is not False or "simulated disk full" not in r11.get("error", "") or kept != ["cover.png"]:
        raise AssertionError(f"a later write failure must keep the completed file and release only the placeholders: rc={rc} {r11} {kept}")
    if Image.open(d_keep / "cover.png").getpixel((5, 5)) != (10, 200, 30):
        raise AssertionError("the kept file must be the complete first image")

    # #1: release verifies the placeholder is still this run's file (same st_dev/st_ino). Another task that replaced a
    # pending placeholder with a new file at the same path (different inode) must survive our failure release.
    real_release = mod._release
    release_calls = []
    def observing_release(owned):
        release_calls.append([(str(p), tuple(o)) for p, o in owned])
        real_release(owned)
    mod._release = observing_release
    del_calls = {"n": 0}
    def flaky_save2(im, target, fmt, **kw):
        del_calls["n"] += 1
        if del_calls["n"] == 2:
            # simulate another task taking over the second pending placeholder with a new file (new inode)
            Path(target).unlink()
            Path(target).write_bytes(b"OTHER_TASK_FILE")
            raise OSError("simulated failure after reservation")
        return real_safe_save(im, target, fmt, **kw)
    mod.safe_save = flaky_save2
    d_race = tmp / "race_release"
    d_race.mkdir()
    try:
        rc, r12 = run_main([f"--png={src_a}", f"--out-dir={d_race}", "--mode=wechat"])
    finally:
        mod.safe_save = real_safe_save
        mod._release = real_release
    other_file = d_race / "cover_900x383.jpg"
    pending_placeholder = d_race / "cover.jpg"
    if rc != 1 or r12.get("ok") is not False or len(release_calls) != 1 or not other_file.exists() or other_file.read_bytes() != b"OTHER_TASK_FILE":
        raise AssertionError(f"release must not delete a file at the placeholder path that is no longer this run's inode: rc={rc} {r12} calls={len(release_calls)} other={other_file.exists()}")
    if pending_placeholder.exists():
        raise AssertionError("release must still remove this run's own untouched pending placeholder")
    # direct unit: a matching (st_dev, st_ino) record is removed, a stale one is kept
    u_dir = tmp / "release_owner_unit"
    u_dir.mkdir()
    up = u_dir / "x.png"
    up.write_bytes(b"")
    st1 = os.lstat(up)
    mod._release([(up, (st1.st_dev, st1.st_ino))])
    if up.exists():
        raise AssertionError("_release must remove a placeholder whose inode matches this run's record")
    up.write_bytes(b"")
    st_old = os.lstat(up)
    # Replace with an EMPTY regular file of a guaranteed different inode (moved into place while the old file is
    # still linked elsewhere), so the inode check is tested independently of the non-empty / hard-link guards.
    other_empty = u_dir / "other_empty.png"
    other_empty.write_bytes(b"")
    assert_inodes_differ = os.lstat(other_empty).st_ino != st_old.st_ino and os.lstat(other_empty).st_dev == st_old.st_dev
    if not assert_inodes_differ:
        raise AssertionError("test fixture error: replacement file must have a different inode on the same device")
    os.replace(str(other_empty), str(up))
    mod._release([(up, (st_old.st_dev, st_old.st_ino))])
    if not up.exists() or up.read_bytes() != b"":
        raise AssertionError("_release must keep an empty replacement file whose inode no longer matches the recorded ownership")

    # #1: plain and explicit-overwrite runs share one per-(out_dir, prefix) output-group lock. While another process
    # holds the group lock both modes fail with a JSON locked error and write nothing (so an overwrite can never take
    # over a placeholder another run is still writing); after the lock is released both succeed. A different prefix is
    # not blocked.
    try:
        import fcntl  # noqa: F401
        has_flock = True
    except ImportError:
        has_flock = False
    if has_flock:
        import hashlib
        lock_dir = tmp / "group_lock"
        lock_dir.mkdir()
        rc0, so0, _ = run([f"--png={src_a}", f"--out-dir={lock_dir}", "--mode=raw"])
        if rc0 != 0:
            raise AssertionError(f"initial plain run before lock test failed: {so0!r}")
        before_bytes = (lock_dir / "cover.png").read_bytes()
        lname = mod._lock_name("cover.png")
        if mod._lock_name("Cover.PNG") != lname:
            raise AssertionError("case-variant target names (cover.png / Cover.PNG) must share one lock name")
        if mod._lock_name("café.png") != mod._lock_name("cafe\u0301.png"):
            raise AssertionError("Unicode NFC/NFD variant target names must share one lock name")
        lock_path = lock_dir / lname
        ready = tmp / "group_lock_ready"
        holder_src = ("import fcntl,os,sys,time\n"
                      "fd=os.open(sys.argv[1], os.O_CREAT|os.O_RDWR, 0o600)\n"
                      "fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
                      "open(sys.argv[2],'w').write('1')\n"
                      "time.sleep(60)\n")
        holder = subprocess.Popen([sys.executable, "-c", holder_src, str(lock_path), str(ready)])
        try:
            import time as _time
            for _ in range(100):
                if ready.exists():
                    break
                _time.sleep(0.05)
            if not ready.exists():
                raise AssertionError("group lock holder did not start")
            # plain run is refused while the group lock is held
            rc_p, so_p, _ = run([f"--png={src_b}", f"--out-dir={lock_dir}", "--mode=raw"])
            rp = json.loads(so_p.decode("ascii"))
            if rc_p != 1 or rp.get("ok") is not False or rp.get("code") != "locked" or "another cover_tools run is writing this output group" not in str(rp.get("error", "")):
                raise AssertionError(f"a plain run must fail with code=locked while another run holds the group lock: {rc_p} {rp}")
            if sorted(x.name for x in lock_dir.iterdir() if x.name != lname) != ["cover.png"] or (lock_dir / "cover.png").read_bytes() != before_bytes:
                raise AssertionError(f"a locked plain run must write nothing: {sorted(x.name for x in lock_dir.iterdir())}")
            # explicit overwrite is refused too and never touches the existing file (no placeholder takeover)
            rc_o, so_o, _ = run([f"--png={src_b}", f"--out-dir={lock_dir}", "--mode=raw", "--overwrite"])
            ro = json.loads(so_o.decode("ascii"))
            if rc_o != 1 or ro.get("ok") is not False or ro.get("code") != "locked":
                raise AssertionError(f"an --overwrite run must fail with code=locked while another run holds the group lock: {rc_o} {ro}")
            if (lock_dir / "cover.png").read_bytes() != before_bytes:
                raise AssertionError("--overwrite must not replace any file while the group lock is held by another run")
            # a different prefix in the same directory is not blocked by this group's lock
            rc_x, so_x, _ = run([f"--png={src_b}", f"--out-dir={lock_dir}", "--mode=raw", "--prefix=other"])
            if rc_x != 0 or not json.loads(so_x.decode("ascii")).get("ok"):
                raise AssertionError(f"a different prefix must not be blocked by another group's lock: {rc_x} {so_x!r}")
        finally:
            holder.terminate()
            try:
                holder.wait(timeout=5)
            except Exception:
                holder.kill()
            try:
                ready.unlink()
            except OSError:
                pass
        # after the lock is released both modes succeed: plain gets the -1 suffix, overwrite replaces cover.png
        rc_p2, so_p2, _ = run([f"--png={src_b}", f"--out-dir={lock_dir}", "--mode=raw"])
        rp2 = json.loads(so_p2.decode("ascii"))
        if rc_p2 != 0 or not rp2.get("ok") or rp2.get("nameSuffix") != "-1" or not (lock_dir / "cover-1.png").is_file():
            raise AssertionError(f"after the group lock is released a plain run must succeed with the -1 suffix: {rc_p2} {rp2}")
        rc_o2, so_o2, _ = run([f"--png={src_b}", f"--out-dir={lock_dir}", "--mode=raw", "--overwrite"])
        ro2 = json.loads(so_o2.decode("ascii"))
        if rc_o2 != 0 or not ro2.get("ok") or Image.open(lock_dir / "cover.png").getpixel((5, 5)) != (200, 10, 30):
            raise AssertionError(f"after the group lock is released an --overwrite run must replace cover.png: {rc_o2} {ro2}")

    # P2-N2/P2-N6: lock error classification is checked for both the POSIX (fcntl) and the Windows (msvcrt) branch, so
    # the errno module and the probe directory are shared definitions available even when fcntl is absent (Windows).
    import errno as _errno
    lock_unit_dir = tmp / "lock_error_unit"
    lock_unit_dir.mkdir()
    # P2-N2: a lock error that is not contention (for example a filesystem without flock -> ENOTSUP/ENOLCK) must not be
    # reported as "another cover_tools run is writing this output group" (main turns that message into code="locked",
    # which would tell the caller to retry forever); only EAGAIN/EWOULDBLOCK is contention.
    if has_flock:
        real_flock = mod.fcntl.flock
        try:
            enotsup = _errno.ENOTSUP if hasattr(_errno, "ENOTSUP") else _errno.EOPNOTSUPP
            for eno, expect_locked in ((enotsup, False), (_errno.ENOLCK, False), (_errno.EAGAIN, True)):
                def _fake_flock(fd, op, _eno=eno):
                    raise OSError(_eno, "simulated lock error")
                mod.fcntl.flock = _fake_flock
                gl = mod._TargetLock(lock_unit_dir, "cover.png", "tok")
                try:
                    gl.acquire()
                    raise AssertionError(f"acquire must fail when flock raises errno {eno}")
                except ValueError as ex:
                    msg = str(ex)
                    if expect_locked:
                        if "another cover_tools run is writing this output group" not in msg:
                            raise AssertionError(f"real contention (EAGAIN) must stay the locked message: {msg}")
                    else:
                        if "another cover_tools run is writing this output group" in msg or "cannot lock the output-group lock" not in msg:
                            raise AssertionError(f"a non-contention flock error {eno} must not be reported as another run writing: {msg}")
        finally:
            mod.fcntl.flock = real_flock

    # P2-N6: the Windows (msvcrt) branch distinguishes contention (EACCES/EDEADLOCK -> locked) from any other lock
    # error (plain failure). The branch is unreachable on POSIX, so exercise it with a fake msvcrt and fcntl=None.
    class _FakeMsvcrt:
        LK_NBLCK = 2
        LK_UNLCK = 0
        def __init__(self, err):
            self.err = err
        def locking(self, fd, mode, n):
            if mode == self.LK_NBLCK:
                raise OSError(self.err, "simulated msvcrt lock error")
            return None
    real_fcntl, real_msvcrt = mod.fcntl, mod.msvcrt
    try:
        mod.fcntl = None
        edeadlock = getattr(_errno, "EDEADLOCK", _errno.EACCES)
        for eno, expect_locked in ((_errno.EACCES, True), (edeadlock, True), (_errno.EINVAL, False)):
            mod.msvcrt = _FakeMsvcrt(eno)
            gl = mod._TargetLock(lock_unit_dir, "cover.png", "tok")
            try:
                gl.acquire()
                raise AssertionError(f"acquire must fail when msvcrt.locking raises errno {eno}")
            except ValueError as ex:
                msg = str(ex)
                if expect_locked:
                    if "another cover_tools run is writing this output group" not in msg:
                        raise AssertionError(f"msvcrt contention (errno {eno}) must stay the locked message: {msg}")
                else:
                    if "another cover_tools run is writing this output group" in msg or "cannot lock the output-group lock" not in msg:
                        raise AssertionError(f"a non-contention msvcrt error {eno} must not be reported as another run writing: {msg}")
    finally:
        mod.fcntl, mod.msvcrt = real_fcntl, real_msvcrt

    # F cluster: argparse errors (bad mode / bad aspect) use the JSON + exit 1 contract
    for bad_args, kw in ((["--mode=bogus"], "mode"), (["--aspect=abc"], "aspect")):
        rc, so, se = run([f"--png={src_a}", f"--out-dir={tmp / 'badarg_out'}"] + bad_args)
        r = json.loads(so.decode("ascii"))
        if rc != 1 or r.get("ok") is not False or kw not in str(r.get("error", "")):
            raise AssertionError(f"invalid CLI arg {bad_args} must fail with JSON ok=false and exit 1: rc={rc} {so!r} {se!r}")

    # F cluster: an explicit empty prefix is refused before any write and an existing cover.png is untouched
    ep_dir = tmp / "empty_prefix_dir"
    ep_dir.mkdir()
    Image.new("RGB", (12, 12), (1, 2, 3)).save(ep_dir / "cover.png")
    before = (ep_dir / "cover.png").read_bytes()
    rc, so, _ = run([f"--png={src_b}", f"--out-dir={ep_dir}", "--mode=raw", "--prefix=", "--overwrite"])
    rm = json.loads(so.decode("ascii"))
    if rc != 1 or rm.get("ok") is not False or "prefix" not in str(rm.get("error", "")) or (ep_dir / "cover.png").read_bytes() != before:
        raise AssertionError(f"an explicit empty prefix with overwrite must be refused and leave the existing cover.png unchanged: rc={rc} {rm}")

    # #3/#8/#9: one OS lock per FINAL target name (including -N and derived JPG names); lock files are pure mutexes that
    # are never truncated, written or unlinked; a symlink or hard-linked lock is refused untouched; an auto-renamed group
    # and an explicit --prefix=<name>-N run cannot interleave.
    lock_names_dir = tmp / "lock_names_dir"
    rc_ln, so_ln, _ = run([f"--png={src_a}", f"--out-dir={lock_names_dir}", "--mode=wechat"])
    r_ln = json.loads(so_ln.decode("ascii"))
    want_locks = sorted(mod._lock_name(n) for n in ("cover.png", "cover.jpg", "cover_900x383.jpg"))
    got_locks = sorted(p.name for p in lock_names_dir.iterdir() if p.name.startswith(".gemini-cover-"))
    if rc_ln != 0 or not r_ln.get("ok") or got_locks != want_locks:
        raise AssertionError(f"each final target name must get its own lock file: rc={rc_ln} {got_locks} != {want_locks}")
    if any(Path(r_ln["files"][i]["file"]).name in got_locks for i in range(3)):
        raise AssertionError("lock file names must never collide with output file names")
    # the per-target lock files remain on disk after the run and are 0600 regular files
    for ln in got_locks:
        st_ln = os.lstat(lock_names_dir / ln)
        if not stat.S_ISREG(st_ln.st_mode) or stat.S_IMODE(st_ln.st_mode) != 0o600:
            raise AssertionError(f"lock files must be private 0600 regular files: {ln} {oct(st_ln.st_mode)}")
    # lock file content is never truncated/written
    sentinel_lock = lock_names_dir / mod._lock_name("sentinel.png")
    sentinel_lock.write_bytes(b"SENTINEL-LOCK-CONTENT")
    sentinel_lock.chmod(0o600)
    rc_sl, so_sl, _ = run([f"--png={src_b}", f"--out-dir={lock_names_dir}", "--mode=raw", "--prefix=sentinel"])
    if rc_sl != 0 or sentinel_lock.read_bytes() != b"SENTINEL-LOCK-CONTENT":
        raise AssertionError(f"a lock file must never be truncated or written: rc={rc_sl} content={sentinel_lock.read_bytes()!r}")
    # hard-linked lock file is refused untouched: the linked outside file must not be modified
    hl_outside = tmp / "hardlink_lock_target.bin"
    hl_outside.write_bytes(b"HARDLINK-TARGET-DO-NOT-TOUCH")
    hl_dir = tmp / "hardlink_lock_dir"
    hl_dir.mkdir()
    hl_lock = hl_dir / mod._lock_name("cover.png")
    os.link(hl_outside, hl_lock)
    rc_hl, so_hl, _ = run([f"--png={src_a}", f"--out-dir={hl_dir}", "--mode=raw"])
    r_hl = json.loads(so_hl.decode("ascii"))
    if rc_hl != 1 or r_hl.get("ok") is not False or "hard-linked" not in str(r_hl.get("error", "")) or hl_outside.read_bytes() != b"HARDLINK-TARGET-DO-NOT-TOUCH":
        raise AssertionError(f"a hard-linked lock file must be refused without touching the linked file: rc={rc_hl} {r_hl} outside={hl_outside.read_bytes()!r}")
    if (hl_dir / "cover.png").exists():
        raise AssertionError("a refused hard-linked lock must not create any output file")
    # symlink lock file is refused untouched
    sl_outside = tmp / "symlink_lock_target.bin"
    sl_outside.write_bytes(b"SYMLINK-TARGET-DO-NOT-TOUCH")
    sl_dir = tmp / "symlink_lock_dir"
    sl_dir.mkdir()
    os.symlink(sl_outside, sl_dir / mod._lock_name("cover.png"))
    rc_sl2, so_sl2, _ = run([f"--png={src_a}", f"--out-dir={sl_dir}", "--mode=raw"])
    r_sl2 = json.loads(so_sl2.decode("ascii"))
    if rc_sl2 != 1 or r_sl2.get("ok") is not False or sl_outside.read_bytes() != b"SYMLINK-TARGET-DO-NOT-TOUCH":
        raise AssertionError(f"a symlink lock file must be refused without following it: rc={rc_sl2} {r_sl2}")
    if (sl_dir / "cover.png").exists():
        raise AssertionError("a refused symlink lock must not create any output file")
    # auto-rename cover-1 vs explicit --prefix=cover-1 interleaving: while an explicit cover-1 run holds its target lock,
    # a plain cover run (where cover.png is already taken) must fail locked instead of writing over cover-1's group
    if has_flock:
        inter_dir = tmp / "interleave_lock"
        inter_dir.mkdir()
        run([f"--png={src_a}", f"--out-dir={inter_dir}", "--mode=raw"])
        inter_ready = tmp / "interleave_ready"
        inter_lock = inter_dir / mod._lock_name("cover-1.png")
        holder2 = subprocess.Popen([sys.executable, "-c", holder_src, str(inter_lock), str(inter_ready)])
        try:
            import time as _time2
            for _ in range(100):
                if inter_ready.exists():
                    break
                _time2.sleep(0.05)
            if not inter_ready.exists():
                raise AssertionError("interleave lock holder did not start")
            rc_i, so_i, _ = run([f"--png={src_b}", f"--out-dir={inter_dir}", "--mode=raw"])
            r_i = json.loads(so_i.decode("ascii"))
            if rc_i != 1 or r_i.get("ok") is not False or r_i.get("code") != "locked" or (inter_dir / "cover-1.png").exists():
                raise AssertionError(f"a plain cover run that resolves to cover-1 must not interleave with a locked cover-1 target: rc={rc_i} {r_i}")
        finally:
            holder2.terminate()
            try:
                holder2.wait(timeout=5)
            except Exception:
                holder2.kill()
            try:
                inter_ready.unlink()
            except OSError:
                pass
    # #10: a reserved placeholder replaced by another file right before the commit is refused (expected_owner mismatch)
    po_dir = tmp / "placeholder_owner_unit"
    po_dir.mkdir()
    po_target = po_dir / "x.png"
    owner = mod._reserve(po_target)
    if owner is None:
        raise AssertionError("test setup: placeholder reservation failed")
    po_target.unlink()
    po_target.write_bytes(b"OTHER-TASK-REPLACED-ME")
    try:
        mod.safe_save(Image.new("RGB", (8, 8), (1, 2, 3)), po_target, "PNG", expected_owner=owner)
        raise AssertionError("safe_save must refuse to commit over a placeholder replaced by another file")
    except ValueError as ex:
        if "was replaced by another file" not in str(ex):
            raise AssertionError(f"placeholder ownership failure must explain the takeover: {ex}")
    if po_target.read_bytes() != b"OTHER-TASK-REPLACED-ME":
        raise AssertionError("the other task's file at the placeholder path must survive the refused commit")
    if [p.name for p in po_dir.iterdir() if p.name != "x.png"]:
        raise AssertionError(f"a refused commit must not leave a temp file behind: {list(po_dir.iterdir())}")

    # P2#5/#6: an --overwrite target is snapshotted at planning time (type, identity, mode) and re-verified right before
    # the commit; a target swapped for a symlink or another regular file after planning is refused, the swapped file and
    # any symlink target are never touched, no .part temp file remains and permissions are never copied from the
    # unverified target. The swap is injected between planning and commit via the safe_save call boundary.
    def swap_during_commit(swapper):
        swap_state = {"done": False}
        def wrapped_save(im, target, fmt, **kw):
            if not swap_state["done"] and Path(target).name == "cover.png":
                swap_state["done"] = True
                swapper(Path(target))
            return real_safe_save(im, target, fmt, **kw)
        return wrapped_save, swap_state

    ow_link_dir = tmp / "overwrite_swap_symlink"
    ow_link_dir.mkdir()
    ow_victim = tmp / "overwrite_victim.bin"
    ow_victim.write_bytes(b"VICTIM-DATA")
    os.chmod(ow_victim, 0o644)
    ow_link_target = ow_link_dir / "cover.png"
    Image.new("RGB", (8, 8), (9, 8, 7)).save(ow_link_target)
    os.chmod(ow_link_target, 0o640)
    sw_a, sw_a_state = swap_during_commit(lambda t: (t.unlink(), os.symlink(ow_victim, t)))
    mod.safe_save = sw_a
    try:
        rc_swa, r_swa = run_main([f"--png={src_b}", f"--out-dir={ow_link_dir}", "--mode=raw", "--overwrite"])
    finally:
        mod.safe_save = real_safe_save
    if rc_swa != 1 or r_swa.get("ok") is not False or not sw_a_state["done"] or "non-regular file or symlink" not in str(r_swa.get("error", "")):
        raise AssertionError(f"P2#5: an overwrite target swapped for a symlink between planning and commit must be refused: rc={rc_swa} {r_swa} swapped={sw_a_state['done']}")
    if not os.path.islink(ow_link_target) or os.path.realpath(ow_link_target) != os.path.realpath(ow_victim) or ow_victim.read_bytes() != b"VICTIM-DATA":
        raise AssertionError("P2#5: a refused symlink swap must leave the symlink and its target untouched")
    if stat.S_IMODE(os.lstat(ow_victim).st_mode) != 0o644:
        raise AssertionError(f"P2#6: a refused overwrite must never chmod through a symlink: {oct(stat.S_IMODE(os.lstat(ow_victim).st_mode))}")
    if [p.name for p in ow_link_dir.iterdir() if p.name.endswith(".part")]:
        raise AssertionError(f"P2#5: a refused symlink swap must not leave a .part temp file: {list(ow_link_dir.iterdir())}")

    ow_file_dir = tmp / "overwrite_swap_file"
    ow_file_dir.mkdir()
    ow_file_target = ow_file_dir / "cover.png"
    Image.new("RGB", (8, 8), (9, 8, 7)).save(ow_file_target)
    os.chmod(ow_file_target, 0o640)
    def swap_regular(t):
        other = ow_file_dir / "replacement.tmpfile"
        other.write_bytes(b"REPLACEMENT-FILE")
        os.chmod(other, 0o666)
        os.replace(str(other), str(t))
    sw_b, sw_b_state = swap_during_commit(swap_regular)
    mod.safe_save = sw_b
    try:
        rc_swb, r_swb = run_main([f"--png={src_b}", f"--out-dir={ow_file_dir}", "--mode=raw", "--overwrite"])
    finally:
        mod.safe_save = real_safe_save
    if rc_swb != 1 or r_swb.get("ok") is not False or not sw_b_state["done"] or "replaced by another file after planning" not in str(r_swb.get("error", "")):
        raise AssertionError(f"P2#5: an overwrite target replaced by another regular file after planning must be refused: rc={rc_swb} {r_swb} swapped={sw_b_state['done']}")
    if ow_file_target.read_bytes() != b"REPLACEMENT-FILE" or stat.S_IMODE(os.lstat(ow_file_target).st_mode) != 0o666:
        raise AssertionError(f"P2#5/#6: a refused overwrite must leave the replacement file and its mode untouched: {ow_file_target.read_bytes()!r} {oct(stat.S_IMODE(os.lstat(ow_file_target).st_mode))}")
    if [p.name for p in ow_file_dir.iterdir() if p.name.endswith(".part")]:
        raise AssertionError(f"P2#5: a refused file swap must not leave a .part temp file: {list(ow_file_dir.iterdir())}")
    # B3: the overwrite mode is applied with os.fchmod on the still-open temp fd; without os.fchmod the mode copy is
    # skipped (no os.chmod(path) fallback), the temp file keeps mkstemp's 0600 mode, and the commit still verifies the
    # temp file's fstat identity before os.replace.
    b3_dir = tmp / "overwrite_fchmod_dir"
    b3_dir.mkdir()
    b3_target = b3_dir / "cover.png"
    Image.new("RGB", (8, 8), (11, 12, 13)).save(b3_target)
    os.chmod(b3_target, 0o640)
    b3_st = os.lstat(b3_target)
    b3_snap = (b3_st.st_dev, b3_st.st_ino, stat.S_IMODE(b3_st.st_mode) & 0o777)
    b3_chmod_paths = []
    real_chmod = os.chmod
    def spy_chmod(path, mode, *a, **k):
        b3_chmod_paths.append(str(path))
        return real_chmod(path, mode, *a, **k)
    had_fchmod = hasattr(os, "fchmod")
    real_fchmod = getattr(os, "fchmod", None)
    if had_fchmod:
        delattr(os, "fchmod")
    os.chmod = spy_chmod
    try:
        mod.safe_save(Image.new("RGB", (8, 8), (21, 22, 23)), b3_target, "PNG", overwrite_snapshot=b3_snap)
    finally:
        os.chmod = real_chmod
        if had_fchmod:
            os.fchmod = real_fchmod
    if b3_target.read_bytes()[:4] != b"\x89PNG":
        raise AssertionError("B3: safe_save without os.fchmod must still write the overwrite target")
    b3_mode = stat.S_IMODE(os.lstat(b3_target).st_mode)
    if b3_mode != 0o600:
        raise AssertionError(f"B3: without os.fchmod the overwrite mode copy must be skipped (temp stays 0600, no chmod fallback), got {oct(b3_mode)}")
    if any(p.endswith(".part") for p in b3_chmod_paths) or any(n.endswith(".part") for n in os.listdir(b3_dir)):
        raise AssertionError(f"B3: safe_save must never chmod the temp file by path and must leave no .part file: chmods={b3_chmod_paths} files={os.listdir(b3_dir)}")
    ow_new_dir = tmp / "overwrite_swap_appeared"
    ow_new_dir.mkdir()
    sw_c, sw_c_state = swap_during_commit(lambda t: t.write_bytes(b"APPEARED-AFTER-PLANNING"))
    mod.safe_save = sw_c
    try:
        rc_swc, r_swc = run_main([f"--png={src_b}", f"--out-dir={ow_new_dir}", "--mode=raw", "--overwrite"])
    finally:
        mod.safe_save = real_safe_save
    if rc_swc != 1 or r_swc.get("ok") is not False or not sw_c_state["done"] or "a file appeared" not in str(r_swc.get("error", "")):
        raise AssertionError(f"P2#5: an overwrite target absent at planning must refuse when a file appears before commit: rc={rc_swc} {r_swc} swapped={sw_c_state['done']}")
    if (ow_new_dir / "cover.png").read_bytes() != b"APPEARED-AFTER-PLANNING":
        raise AssertionError("P2#5: the file that appeared before commit must not be replaced")

    # #6: if the existing target's permissions are tightened after planning, restoring the planning-time mode would widen
    # them again, so the overwrite must be refused and the tightened file left untouched.
    ow_tight_dir = tmp / "overwrite_permission_tightened"
    ow_tight_dir.mkdir()
    ow_tight_target = ow_tight_dir / "cover.png"
    Image.new("RGB", (8, 8), (11, 12, 13)).save(ow_tight_target)
    os.chmod(ow_tight_target, 0o640)
    sw_d, sw_d_state = swap_during_commit(lambda t: os.chmod(t, 0o600))
    mod.safe_save = sw_d
    try:
        rc_swd, r_swd = run_main([f"--png={src_b}", f"--out-dir={ow_tight_dir}", "--mode=raw", "--overwrite"])
    finally:
        mod.safe_save = real_safe_save
    if rc_swd != 1 or r_swd.get("ok") is not False or not sw_d_state["done"] or "permissions changed after planning" not in str(r_swd.get("error", "")):
        raise AssertionError(f"#6: an overwrite target whose permissions were tightened after planning must be refused: rc={rc_swd} {r_swd} swapped={sw_d_state['done']}")
    if stat.S_IMODE(os.lstat(ow_tight_target).st_mode) != 0o600 or [p.name for p in ow_tight_dir.iterdir() if p.name.endswith(".part")]:
        raise AssertionError(f"#6: the refused overwrite must leave the tightened target and mode 0600 untouched with no .part file: {list(ow_tight_dir.iterdir())} {oct(stat.S_IMODE(os.lstat(ow_tight_target).st_mode))}")

    # L2b N-6: --overwrite keeps only the rwx permission bits; setuid/setgid/sticky are never inherited onto the new file.
    ow_perm_dir = tmp / "overwrite_permission_bits"
    ow_perm_dir.mkdir()
    ow_perm_target = ow_perm_dir / "cover.png"
    Image.new("RGB", (8, 8), (4, 5, 6)).save(ow_perm_target)
    os.chmod(ow_perm_target, 0o4755)
    if stat.S_IMODE(os.lstat(ow_perm_target).st_mode) & 0o7000:
        rc_perm, r_perm = run_main([f"--png={src_b}", f"--out-dir={ow_perm_dir}", "--mode=raw", "--overwrite"])
        new_mode = stat.S_IMODE(os.lstat(ow_perm_target).st_mode)
        if rc_perm != 0 or r_perm.get("ok") is not True or new_mode != 0o755:
            raise AssertionError(f"L2b N-6: --overwrite must keep only the rwx bits of the existing mode (0o4755 -> 0o755, never setuid): rc={rc_perm} {r_perm} mode={oct(new_mode)}")

    return {
        "outputNamesReservedNotOverwritten": True,
        "parallelRoundsIsolated": True,
        "symlinkTargetUntouched": True,
        "overwriteRefusesNonRegular": True,
        "explicitOverwriteReplacesRegularFile": True,
        "asciiOnlyJsonUnderNonUtf8Pipe": True,
        "secondRoundReportsRealSuffixPaths": True,
        "plainNamePrefixEnforced": True,
        "newFilesArePrivate0600": True,
        "overwriteKeepsExistingMode": True,
        "midReservationFailureLeavesNoPlaceholder": True,
        "laterWriteFailureKeepsCompletedFiles": True,
        "singleReleaseDoesNotDeleteOtherTasksPlaceholder": True,
        "releaseVerifiesInodeOwnership": True,
        "groupLockBlocksPlainAndOverwriteWhileHeld": True,
        "groupLockPermitsOtherPrefix": True,
        "groupLockReleasedRunsSucceed": True,
        "argparseErrorsStayJsonExit1": True,
        "emptyPrefixOverwriteLeavesOldFileUntouched": True,
        "lockNonContentionNotReportedAsLocked": True,
        "perTargetLocksForFinalNames": True,
        "lockFilesNeverWritten": True,
        "hardLinkedLockRefused": True,
        "symlinkLockRefused": True,
        "autoRenameAndExplicitPrefixCannotInterleave": True,
        "replacedPlaceholderCommitRefused": True,
        "overwriteTargetSwapSymlinkRefused": True,
        "overwriteTargetSwapFileRefused": True,
        "overwriteTargetAppearedRefused": True,
        "overwritePermissionTightenedRefused": True,
    }


def run_0533_extra_checks(skill_dir: Path, tmp: Path, cover_tools: Path) -> dict:
    """Runtime and real-file checks for the PLUGIN-202612310533 batch (attachments on normal runs, blob-only preview,
    anchored tool binding, submit-verify receipt classification, controlled-page terminal error, cleanup refusal stop,
    reference pre-upload verification, placeholder non-empty/hardlink protection and partial receipts)."""
    import importlib.util
    node = shutil.which("node")
    blocks = skill_js_blocks(skill_dir)
    s1 = blocks[0]
    # Extract harness prefixes (everything before their scenario IIFE) so the real runScenario/makeTools are reused.
    s1_prefix = STAGE1_HARNESS.split("const CONF = { sendConfirmed: true };")[0]
    ei = EDIT_HARNESS.rindex("\n(async () => {")
    edit_prefix = EDIT_HARNESS[:ei]

    # 1) Normal (non-reference) generation refuses pending attachments / missing area before writing or sending.
    st1_h = s1_prefix + r"""
const CONF = { sendConfirmed: true };
(async () => {
  const out = {};
  out.pdf = await s({ draftFileInputHasPdf: true }, { prompt: 'P_NORM', aspectRatio: '16:9', ...CONF });
  out.img = await s({ draftAreaSmallImage: true }, { prompt: 'P_NORM2', aspectRatio: '16:9', ...CONF });
  out.noArea = await s({ draftAreaMissing: true }, { prompt: 'P_NORM3', aspectRatio: '16:9', ...CONF });
  out.happy = await s({}, { prompt: 'P_NORM4', aspectRatio: '16:9', ...CONF });
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
    r1 = run_node(node, st1_h, {"REG_STAGE1": s1}, tmp, "s0533_stage1_attach")
    for k in ("pdf", "img"):
        rr = r1[k]["r"]
        if (rr.get("ok") is not False or rr.get("stage") not in ("composer_not_empty", "attachment_set")
                or (rr.get("attachmentCount") or 0) < 1 or r1[k]["state"]["sendClicksTotal"] != 0
                or r1[k]["state"]["baselineWrites"] != 0 or r1[k]["editorText"] != ""):
            raise AssertionError(f"normal generation with a pending {k} attachment must stop before write/send with zero writes/clicks: {rr} clicks={r1[k]['state']['sendClicksTotal']}")
    if r1["noArea"]["r"].get("stage") != "composer_check" or r1["noArea"]["state"]["sendClicksTotal"] != 0:
        raise AssertionError(f"normal generation without a confirmable input area must stop at composer_check with zero clicks: {r1['noArea']}")
    if r1["happy"]["r"].get("ok") is not True or r1["happy"]["state"]["sendClicksTotal"] != 1:
        raise AssertionError(f"clean normal run must still submit exactly once: {r1['happy']['r']}")

    # 2) Reference preview must be blob: (an https image appearing in the area is never upload proof); ref path verification.
    edit_h = edit_prefix + r"""
(async () => {
  const out = {};
  out.httpsPrev = await runScenario({ originOkAtUnhide: true, httpsPreview: true });
  out.symlinkRef = await runScenario({ originOkAtUnhide: true, refVerifyMode: 'symlink' });
  out.py3NoPillow = await runScenario({ originOkAtUnhide: true, refVerifyMode: 'py3_no_pillow' });
  out.bothNoPillow = await runScenario({ originOkAtUnhide: true, refVerifyMode: 'both_no_pillow' });
  out.refMissing = await runScenario({ originOkAtUnhide: true, refVerifyMode: 'missing_file' });
  out.badPathNl = await runScenario({ originOkAtUnhide: true, refVerifyMode: 'bad_path_nl' });
  out.refTraceback = await runScenario({ originOkAtUnhide: true, refVerifyMode: 'traceback_keyword' });
  out.refNoRealpath = await runScenario({ originOkAtUnhide: true, refVerifyMode: 'ok_no_realpath' });
  out.refInvalidWithDir = await runScenario({ originOkAtUnhide: true, refVerifyMode: 'snapshot_invalid_with_dir' });
  out.happyPathCleanupFail = await runScenario({ originOkAtUnhide: true, refCleanupFail: true });
  out.realPathOk = await runScenario({ originOkAtUnhide: true, refImagePath: '/tmp/parentlink/ref.png', refVerifyRealPath: '/private/tmp/realdir/ref.png' });
  out.realPathMismatch = await runScenario({ originOkAtUnhide: true, refImagePath: '/tmp/parentlink/ref.png', refVerifyRealPath: '/private/tmp/realdir/ref.png', attachOutputCustom: 'Attached 1 file(s) to e42:\n- /tmp/parentlink/ref.png\nsettled' });
  out.regUnreadable = await runScenario({ registryUnreadable: true });
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
    r2 = run_node(node, edit_h, {"REG_EDIT": s1}, tmp, "s0533_edit_blob_ref")
    if r2["httpsPrev"]["result"].get("stage") != "thumb" or r2["httpsPrev"]["state"]["sendClicks"] != 0:
        raise AssertionError(f"an https: image in the input area must never be accepted as the uploaded reference preview: {r2['httpsPrev']['result']}")
    sr = r2["symlinkRef"]["result"]
    if sr.get("stage") != "ref_path" or r2["symlinkRef"]["state"]["attachCalls"] != [] or r2["symlinkRef"]["state"]["sendClicks"] != 0:
        raise AssertionError(f"a symlink reference image must be refused at stage ref_path before attach: {sr}")
    pn_fb = r2["py3NoPillow"]
    pfb_calls = pn_fb["state"].get("bashCalls") or []
    if pn_fb["result"].get("stage") == "ref_path" or len(pfb_calls) != 2 or not pfb_calls[0].startswith("python3 -I -c") or not pfb_calls[1].startswith("python -I -c"):
        raise AssertionError(f"P1-2: python3 lacking Pillow (exit 4 no_pillow) must fall back to python and continue the edit: {pn_fb['result']} calls={pfb_calls}")
    pbn = r2["bothNoPillow"]
    if pbn["result"].get("stage") != "ref_path" or pbn["result"].get("reason") != "no_pillow" or "Pillow is not importable" not in str(pbn["result"].get("error", "")) or pbn["state"]["attachCalls"] != [] or pbn["state"]["sendClicks"] != 0:
        raise AssertionError(f"P1-2: both interpreters lacking Pillow must report reason no_pillow (never invalid_image) with zero upload/send: {pbn['result']}")

    rm_f = r2["refMissing"]
    if rm_f["result"].get("stage") != "ref_path" or rm_f["result"].get("reason") != "missing" or "does not exist or is not readable" not in str(rm_f["result"].get("error", "")) or rm_f["state"]["attachCalls"]:
        raise AssertionError(f"L2b P2-3: missing/unreadable reference (exit 6 missing) must report reason=missing and dedicated text with zero uploads: {rm_f['result']}")
    bp_nl = r2["badPathNl"]
    if bp_nl["result"].get("stage") != "ref_path" or bp_nl["result"].get("reason") != "bad_path" or "newline" not in str(bp_nl["result"].get("error", "")) or bp_nl["state"]["attachCalls"] or bp_nl["state"]["sendClicks"] != 0:
        raise AssertionError(f"L2b P2-10: bad_path exit 7 must stop at ref_path with reason=bad_path and zero uploads/sends: {bp_nl['result']}")
    rt_kw = r2["refTraceback"]["result"]
    if rt_kw.get("reason") != "invalid_image" or r2["refTraceback"]["state"]["attachCalls"]:
        raise AssertionError(f"L2b P2-3: keywords like symlink/missing inside stderr traceback paths must never be read as reason codes (expected invalid_image): {rt_kw}")
    rnr = r2["refNoRealpath"]["result"]
    if rnr.get("stage") != "ref_path" or rnr.get("reason") != "snapshot_invalid" or r2["refNoRealpath"]["state"]["attachCalls"]:
        raise AssertionError(f"P2#3: exit 0 without a complete snapshot receipt must fail closed before attach: {rnr}")
    if rnr.get("snapshotCleanupFailed") is not True or "gemini_ref_*" not in str(rnr.get("snapshotCleanupError", "")) or r2["refNoRealpath"]["state"].get("refCleanups") != 0:
        raise AssertionError(f"L2b P2-2: an incomplete receipt without a snapshot dir must flag snapshotCleanupFailed with the fixed hint and attempt no cleanup: {rnr} cleanups={r2['refNoRealpath']['state'].get('refCleanups')}")
    rvd = r2["refInvalidWithDir"]["result"]
    if (rvd.get("stage") != "ref_path" or rvd.get("reason") != "snapshot_invalid" or rvd.get("snapshotCleanupFailed") is not None
            or r2["refInvalidWithDir"]["state"].get("refCleanups") != 1 or r2["refInvalidWithDir"]["state"]["attachCalls"]):
        raise AssertionError(f"L2b P2-2: an incomplete receipt that carries snapshotDir/snapshotToken must clean that snapshot once (no failure flag): {rvd} cleanups={r2['refInvalidWithDir']['state'].get('refCleanups')}")
    hcf = r2["happyPathCleanupFail"]["result"]
    hcf_json = json.dumps(hcf)
    if (hcf.get("ok") is not True or hcf.get("snapshotCleanupFailed") is not True or "gemini_ref_*" not in str(hcf.get("snapshotCleanupError", ""))
            or "SECRET" in hcf_json or "cleanup_error" in hcf_json or r2["happyPathCleanupFail"]["state"].get("refCleanups") != 1):
        raise AssertionError(f"L2b P2-3: a failed snapshot cleanup after a successful edit must surface snapshotCleanupFailed with the fixed withheld message (never raw tool text): {hcf}")
    hpo = r2["realPathOk"]["result"]
    if hpo.get("snapshotCleanupFailed") is not None or r2["realPathOk"]["state"].get("refCleanups") != 1:
        raise AssertionError(f"L2b P2-3: a successful cleanup must not carry snapshotCleanupFailed: {hpo} cleanups={r2['realPathOk']['state'].get('refCleanups')}")
    rpo = r2["realPathOk"]
    if rpo["result"].get("ok") is not True or len(rpo["state"]["attachCalls"]) != 1 or rpo["state"]["attachCalls"][0].get("paths") != ["/private/tmp/realdir/ref.png"]:
        raise AssertionError(f"L2b P2-1: attach_files must upload refRealPath (resolved realpath) and accept its matching receipt: {rpo['result']} calls={rpo['state']['attachCalls']}")
    rpm = r2["realPathMismatch"]
    if rpm["result"].get("ok") is not False or rpm["result"].get("stage") != "attach_unknown" or rpm["state"]["sendClicks"] != 0 or len(rpm["state"]["attachCalls"]) != 1:
        raise AssertionError(f"L2b P2-1: receipt listing raw input path instead of uploaded refRealPath must be attach_unknown (never trusted): {rpm['result']}")
    rgu = r2["regUnreadable"]
    if rgu["result"].get("stage") != "tool_binding" or "registry_unreadable" not in str(rgu["result"].get("error", "")) or "/nonexistent/home/.minimax/mcp-runtime-names.json" not in str(rgu["result"].get("error", "")) or "probed registry file" not in str(rgu["result"].get("error", "")) or rgu["state"]["sendClicks"] != 0 or rgu["state"]["attachCalls"]:
        raise AssertionError(f"L2b P2-2: unreadable registry must fail at tool_binding naming the full probed registry path and reason: {rgu['result']}")

    # 3) Pure-function checks: tool binding regex, classifySubmitVerify, terminal regex for uncontrolled pages.
    pure_js = r"""
const sk = process.env.REG_SK;
const i0 = sk.indexOf('const m = /') + 'const m = '.length;
const i1 = sk.indexOf('/.exec', i0);
const reObj = eval(sk.slice(i0, i1 + 1));
const keys = ['mcp__mcode-browser__evaluate', 'mcp__mcode-browser_2__evaluate', 'mcp__other-mcode-browser__evaluate', 'evil-mcode-browser__evaluate', 'mcp__mcode-browser-extra__evaluate'];
const prefixes = keys.map((k) => { const m = reObj.exec(k); return m ? m[1] : null; });
const csSrc = sk.slice(sk.indexOf('const classifySubmitVerify ='), sk.indexOf('const SEND_EXPR ='));
const classify = new Function(csSrc + ' return classifySubmitVerify;')();
const cases = {
  originBeforeLanded: classify({ ok: false, code: 'origin', origin: 'https://evil.example.com' }).kind,
  genidBeforeLanded: classify({ ok: false, code: 'genid', genId: 'g2' }).kind,
  incomplete: classify({ ok: true }).kind,
  landed: classify({ ok: true, landed: true }).kind,
  notLanded: classify({ ok: true, landed: false }).kind,
};
console.log(JSON.stringify({ prefixes, cases }));
"""
    r3 = run_node(node, pure_js, {"REG_SK": s1}, tmp, "s0533_pure_js")
    if r3["prefixes"] != ["mcp__mcode-browser__", "mcp__mcode-browser_2__", None, None, None]:
        raise AssertionError(f"tool binding regex must only match host segment format (base or _N collision suffix) and reject arbitrary -suffix aliases: {r3['prefixes']}")
    if r3["cases"] != {"originBeforeLanded": "origin", "genidBeforeLanded": "genid", "incomplete": "unknown", "landed": "landed", "notLanded": "not_landed"}:
        raise AssertionError(f"classifySubmitVerify must honor origin/genid before ok/landed completeness: {r3['cases']}")

    # Stage 2 terminal classification for a page the browser must not control (and no false positive on not-connected).
    s2_js = r"""
const sk = process.env.REG_SK;
const line = sk.split('\n').find((l) => l.indexOf('code: "retry_refused"') !== -1);
const a = line.indexOf('re: /') + 4;
const b = line.lastIndexOf('/i');
const re = eval(line.slice(a, b + 1));
console.log(JSON.stringify({
  controlledPage: re.test('MiniMax Code error: This page cannot be controlled by the extension; restore control first'),
  chromeUrlErr: re.test('Cannot access a chrome URL from the extension'),
  notConnected: re.test('Browser not connected (ENOENT), see chrome://extensions for status'),
}));
"""
    r4 = run_node(node, s2_js, {"REG_SK": blocks[1]}, tmp, "s0533_terminal_re")
    if r4.get("controlledPage") is not True or r4.get("chromeUrlErr") is not True or r4.get("notConnected") is not False:
        raise AssertionError(f"terminal regex must flag uncontrolled pages without misclassifying not-connected guidance: {r4}")

    # 4) Real cover_tools #14: placeholder written by someone else (non-empty) or hard-linked is neither overwritten nor deleted.
    spec = importlib.util.spec_from_file_location("cover_tools_under_test", str(cover_tools))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    tdir = tmp / "ph_0533"
    tdir.mkdir(exist_ok=True)
    im = Image.new("RGB", (32, 32), (10, 20, 30))
    # (a) non-empty placeholder
    t1 = tdir / "nonempty.png"
    own1 = mod._reserve(t1)
    t1.write_bytes(b"OTHER PROGRAM DATA")
    refused = False
    try:
        mod.safe_save(im, t1, "PNG", expected_owner=own1)
    except ValueError:
        refused = True
    mod._release([(t1, own1)])
    if not refused or t1.read_bytes() != b"OTHER PROGRAM DATA":
        raise AssertionError("non-empty placeholder was overwritten or deleted on commit/release")
    # (b) hard-linked placeholder
    t2 = tdir / "hardlink.png"
    own2 = mod._reserve(t2)
    t2h = tdir / "hardlink_alias.png"
    os.link(str(t2), str(t2h))
    refused2 = False
    try:
        mod.safe_save(im, t2, "PNG", expected_owner=own2)
    except ValueError:
        refused2 = True
    mod._release([(t2, own2)])
    if not refused2 or not t2.exists() or not t2h.exists():
        raise AssertionError("hard-linked placeholder was overwritten or deleted on commit/release")
    # (c) normal empty singly-linked placeholder still commits
    t3 = tdir / "normal.png"
    own3 = mod._reserve(t3)
    mod.safe_save(im, t3, "PNG", expected_owner=own3)
    if not t3.exists() or t3.stat().st_size == 0:
        raise AssertionError("normal placeholder commit failed")

    # #15: partial write failure emits partial=true, files and nameSuffix in its JSON receipt.
    import io, contextlib
    od = tmp / "partial_out"
    od.mkdir(exist_ok=True)
    src_png = tdir / "normal.png"
    real_save = mod.safe_save
    calls = {"n": 0}
    def flaky_save(image, target, fmt, **kw):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("simulated second-file write failure")
        return real_save(image, target, fmt, **kw)
    mod.safe_save = flaky_save
    argv_backup = sys.argv
    buf = io.StringIO()
    try:
        sys.argv = [str(cover_tools), "--png", str(src_png), "--out-dir", str(od), "--mode", "wechat"]
        with contextlib.redirect_stdout(buf):
            rc = mod.main()
    finally:
        sys.argv = argv_backup
        mod.safe_save = real_save
    out_json = json.loads(buf.getvalue().strip())
    if rc != 1 or out_json.get("ok") is not False or out_json.get("partial") is not True or not out_json.get("files") or "nameSuffix" not in out_json:
        raise AssertionError(f"partial write failure must report partial/files/nameSuffix in JSON: {out_json}")

    # #7: cleanup refused at the tool layer is terminal — no retry with the next interpreter, cleanupFailed reported.
    # python3 lacks Pillow (credential-less --init exit 3) and python succeeds (providing --init-dir); a later write
    # failure triggers the bound cleanup, which is refused at the tool layer and must not fall through to python.
    bindir2 = tmp / "py_mixed_0533"
    bindir2.mkdir(exist_ok=True)
    _write_fake_interp(bindir2 / "python3", sys.executable, no_pillow=True)
    _write_fake_interp(bindir2 / "python", sys.executable)
    cwd2 = tmp / "cwd_cleanup_refused"
    cwd2.mkdir(exist_ok=True)
    os.makedirs(tmp / "tmp_cl_0533", exist_ok=True)
    inputs_cl = {"tabId": 123, "outDir": str(tmp / "out_cl_0533"), "mode": "raw", "prefix": "cover", "runnerPath": str(skill_dir / "scripts" / "stage3_runner.py"), "genId": "reg_gen_1", "browser": "chrome"}
    res_cl = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inputs_cl), "REG_STAGE3": blocks[2], "PATH": str(bindir2), "TMPDIR": str(tmp / "tmp_cl_0533"), "REG_WRITE_FAIL": "b64", "REG_CLEANUP_DECLINED": "1"}, tmp, "s0533_cleanup_declined", cwd=cwd2)
    r_cl, cmds_cl = res_cl["result"], res_cl["bashCommands"]
    cleanups_cl = [c for c in cmds_cl if "--cleanup" in c]
    if r_cl.get("cleanupFailed") is not True or "refused at the tool layer" not in str(r_cl.get("cleanupError", "")) or len(cleanups_cl) != 1 or len(cmds_cl) != 5:
        raise AssertionError(f"a cleanup refused at the tool layer must not retry with the next interpreter: {r_cl} {cmds_cl}")

    # #12: execute the exact REF_VERIFY_CODE embedded in SKILL.md against a real PNG, a symlink to it and a relative path.
    vh = "const sk = process.env.REG_SK; const m = sk.slice(sk.indexOf('const REF_VERIFY_CODE = '), sk.indexOf('const runRefCleanup = ')); const code = new Function(m + ' return REF_VERIFY_CODE;')(); const cm = sk.slice(sk.indexOf('const REF_CLEANUP_CODE = '), sk.indexOf('const REF_SNAPSHOT_RECHECK_CODE = ')); const ccode = new Function(cm + ' return REF_CLEANUP_CODE;')(); const ls = sk.slice(sk.indexOf('const shQuoteRef = '), sk.indexOf('\\n', sk.indexOf('const shQuoteRef = '))); const qf = new Function(ls + '; return shQuoteRef;')(); const sample = process.env.REG_Q_SAMPLE; console.log(JSON.stringify({ code, ccode, q: qf(sample), sample }));"
    import shutil as _sh
    node_p = _sh.which("node")
    q_sample = r'ref\\dir\\\"quo$tick`cmd`.png'
    vres = run_node(node_p, vh, {"REG_SK": s1, "REG_Q_SAMPLE": q_sample}, tmp, "s0533_ref_code")
    real_png = tmp / "real_ref.png"
    Image.new("RGB", (16, 16), (5, 6, 7)).save(str(real_png), "PNG")
    vcode = vres["code"]
    ccode = vres["ccode"]
    bash_q = subprocess.run(["/bin/bash", "-c", 'python3 -I -c "import sys; sys.stdout.write(sys.argv[1])" ' + vres["q"]], capture_output=True, text=True)
    if bash_q.returncode != 0 or bash_q.stdout != q_sample:
        raise AssertionError(f"P2-3: shQuoteRef must round-trip backslash/quote/dollar/backtick safely through bash: out={bash_q.stdout!r} err={bash_q.stderr!r}")
    no_pil_interp = tmp / "py_no_pillow_ref_interp"
    _write_fake_interp(no_pil_interp, sys.executable, no_pillow=True)
    p_nopil = subprocess.run([str(no_pil_interp), "-I", "-c", vcode, str(real_png)], capture_output=True, text=True)
    p_nopil_reason = ""
    try:
        p_nopil_reason = json.loads(p_nopil.stdout.strip().splitlines()[-1]).get("reason", "")
    except Exception:
        p_nopil_reason = ""
    if p_nopil.returncode != 4 or p_nopil_reason != "no_pillow":
        raise AssertionError(f"P1-2: REF_VERIFY_CODE without importable Pillow must exit 4 with no_pillow (not traceback/invalid_image): rc={p_nopil.returncode} out={p_nopil.stdout} err={p_nopil.stderr}")
    sym = tmp / "link_ref.png"
    if not sym.exists():
        os.symlink(str(real_png), str(sym))
    def _ref_json(proc):
        try:
            return json.loads(proc.stdout.strip().splitlines()[-1])
        except Exception:
            return None

    def _ref_cleanup(obj):
        if isinstance(obj, dict) and isinstance(obj.get("snapshotDir"), str):
            _sh.rmtree(obj["snapshotDir"], ignore_errors=True)

    p_ok = subprocess.run([sys.executable, "-I", "-c", vcode, str(real_png)], capture_output=True, text=True)
    p_sym = subprocess.run([sys.executable, "-I", "-c", vcode, str(sym)], capture_output=True, text=True)
    p_rel = subprocess.run([sys.executable, "-I", "-c", vcode, real_png.name], capture_output=True, text=True, cwd=str(tmp))
    ok_obj = _ref_json(p_ok)
    if p_ok.returncode != 0 or not ok_obj or ok_obj.get("ok") is not True or p_sym.returncode != 3 or p_rel.returncode != 2:
        raise AssertionError(f"REF_VERIFY_CODE must accept a real image and refuse symlinks (3) and relative paths (2): ok={p_ok.returncode} out={p_ok.stdout} sym={p_sym.returncode} rel={p_rel.returncode} {p_sym.stderr}")
    if not isinstance(ok_obj.get("snapshotDir"), str) or not isinstance(ok_obj.get("realPath"), str) or not os.path.isfile(ok_obj["realPath"]):
        raise AssertionError(f"P2#4: REF_VERIFY_CODE must create a verified private snapshot and return its path: {ok_obj}")
    if Path(ok_obj["realPath"]).read_bytes() != real_png.read_bytes() or stat.S_IMODE(os.lstat(ok_obj["realPath"]).st_mode) != 0o600 or stat.S_IMODE(os.lstat(ok_obj["snapshotDir"]).st_mode) != 0o700:
        raise AssertionError(f"P2#4: the snapshot must hold the verified bytes with private 0600/0700 permissions: {ok_obj}")
    _ref_cleanup(ok_obj)
    # B2: even where O_NOFOLLOW is missing (simulated) the pre-open lstat must refuse a final symlink (exit 3, symlink);
    # and a FIFO with no writer must be rejected immediately as not_regular (exit 5) without blocking or reading it.
    ref_code_file = tmp / "ref_verify_code_b2.py"
    ref_code_file.write_text(vcode, encoding="utf-8")
    no_follow_shim = tmp / "ref_no_onofollow_shim.py"
    no_follow_shim.write_text(
        "import os, sys\n"
        "if hasattr(os, 'O_NOFOLLOW'): delattr(os, 'O_NOFOLLOW')\n"
        "src = open(sys.argv[1], encoding='utf-8').read()\n"
        "sys.argv = ['ref_verify', sys.argv[2]]\n"
        "exec(compile(src, 'ref_verify', 'exec'), {'__name__': '__main__'})\n",
        encoding="utf-8",
    )
    b2_tmp = tmp / "ref_b2_tmp"
    b2_tmp.mkdir()
    p_nf = subprocess.run([sys.executable, str(no_follow_shim), str(ref_code_file), str(sym)], capture_output=True, text=True, env=dict(os.environ, TMPDIR=str(b2_tmp)), timeout=30)
    nf_obj = _ref_json(p_nf)
    if p_nf.returncode != 3 or not nf_obj or nf_obj.get("reason") != "symlink" or any(n.startswith("gemini_ref_") for n in os.listdir(b2_tmp)):
        raise AssertionError(f"B2: without O_NOFOLLOW the lstat pre-check must still refuse a final symlink (exit 3 symlink) with no snapshot dir: rc={p_nf.returncode} out={p_nf.stdout} err={p_nf.stderr}")
    if hasattr(os, "mkfifo"):
        fifo_path = tmp / "ref_fifo.png"
        if not fifo_path.exists():
            os.mkfifo(fifo_path)
        b2_tmp2 = tmp / "ref_fifo_tmp"
        b2_tmp2.mkdir()
        try:
            p_fifo = subprocess.run([sys.executable, "-I", "-c", vcode, str(fifo_path)], capture_output=True, text=True, env=dict(os.environ, TMPDIR=str(b2_tmp2)), timeout=15)
        except subprocess.TimeoutExpired:
            raise AssertionError("B2: a FIFO with no writer must be rejected immediately without blocking")
        fifo_obj = _ref_json(p_fifo)
        if p_fifo.returncode != 5 or not fifo_obj or fifo_obj.get("reason") != "not_regular" or any(n.startswith("gemini_ref_") for n in os.listdir(b2_tmp2)):
            raise AssertionError(f"B2: a FIFO (no writer) must be rejected as not_regular (exit 5) before reading, with no snapshot dir: rc={p_fifo.returncode} out={p_fifo.stdout} err={p_fifo.stderr}")
    # #12: a file over the 50 MiB verification limit is refused with too_large (exit 9) on the opened fd, before any
    # Pillow decode or snapshot directory is created (a sparse file keeps the probe instant).
    big_ref = tmp / "big_ref.png"
    with open(big_ref, "wb") as _bf:
        _bf.truncate(52428801)
    before_dirs = set(p.name for p in Path(tempfile.gettempdir()).glob("gemini_ref_*"))
    p_big = subprocess.run([sys.executable, "-I", "-c", vcode, str(big_ref)], capture_output=True, text=True)
    big_obj = _ref_json(p_big)
    after_dirs = set(p.name for p in Path(tempfile.gettempdir()).glob("gemini_ref_*"))
    if p_big.returncode != 9 or not big_obj or big_obj.get("reason") != "too_large" or (after_dirs - before_dirs):
        raise AssertionError(f"#12: a reference file over 50 MiB must be refused with too_large (exit 9) before Pillow verify or snapshot creation: rc={p_big.returncode} out={p_big.stdout} err={p_big.stderr} newDirs={sorted(after_dirs - before_dirs)}")
    # #3/#21 real fault injection: execute the exact REF_VERIFY_CODE embedded in SKILL.md in a shim process that patches
    # os.fsync (snapshot write failure) and, optionally, shutil.rmtree. The shim prints a sentinel first so a passing
    # result proves the injection actually loaded. When the private dir cannot be removed the receipt must carry
    # snapshot_failed + snapshotCleanupFailed true + the leftover dir/token; when removal works it must report
    # snapshotCleanupFailed false and leave no gemini_ref_* directory behind.
    fault_dir = tmp / "ref_verify_fault"
    fault_dir.mkdir(exist_ok=True)
    ref_code_file = fault_dir / "ref_verify_code.py"
    ref_code_file.write_text(vcode, encoding="utf-8")
    ref_shim = fault_dir / "ref_fault_shim.py"
    ref_shim.write_text(
        "import os, sys, shutil\n"
        "print('REF_FAULT_SHIM_LOADED', flush=True)\n"
        "def _bad_fsync(fd):\n"
        "    raise OSError('injected fsync failure')\n"
        "os.fsync = _bad_fsync\n"
        "if os.environ.get('FAIL_RMTREE') == '1':\n"
        "    def _bad_rmtree(*a, **k):\n"
        "        raise OSError('injected rmtree failure')\n"
        "    shutil.rmtree = _bad_rmtree\n"
        "src = open(os.environ['REF_CODE_PATH'], encoding='utf-8').read()\n"
        "sys.argv = ['ref_verify', os.environ['REF_IMG_PATH']]\n"
        "exec(compile(src, 'ref_verify', 'exec'), {'__name__': '__main__'})\n",
        encoding="utf-8",
    )
    fault_results = {}
    for tag, fail_rmtree in [("clean", False), ("left", True)]:
        ftmp = fault_dir / ("tmp_" + tag)
        ftmp.mkdir()
        env_f = dict(os.environ, TMPDIR=str(ftmp), REF_CODE_PATH=str(ref_code_file), REF_IMG_PATH=str(real_png), FAIL_RMTREE="1" if fail_rmtree else "0")
        pf = subprocess.run([sys.executable, str(ref_shim)], capture_output=True, text=True, env=env_f)
        if "REF_FAULT_SHIM_LOADED" not in pf.stdout:
            raise AssertionError(f"#3/#21 ({tag}): the fault-injection shim did not load (sentinel missing): {pf.stdout} {pf.stderr}")
        fj = _ref_json(pf)
        if pf.returncode != 8 or not fj or fj.get("reason") != "snapshot_failed":
            raise AssertionError(f"#3/#21 ({tag}): a snapshot write failure must exit 8 with reason snapshot_failed: rc={pf.returncode} out={pf.stdout} err={pf.stderr}")
        if fail_rmtree:
            sdir = fj.get("snapshotDir")
            if fj.get("snapshotCleanupFailed") is not True or not isinstance(sdir, str) or not os.path.isdir(sdir) or not str(fj.get("snapshotToken", "")) or not sdir.startswith(str(ftmp)):
                raise AssertionError(f"#3/#21 (left): an undeletable snapshot dir must report snapshotCleanupFailed true with the leftover dir and token: {fj}")
            shutil.rmtree(sdir, ignore_errors=True)
        else:
            leftovers = [n for n in os.listdir(ftmp) if n.startswith("gemini_ref_")]
            if fj.get("snapshotCleanupFailed") is not False or fj.get("snapshotDir") != "" or fj.get("snapshotToken") != "" or leftovers:
                raise AssertionError(f"#3/#21 (clean): a cleaned-up snapshot failure must report snapshotCleanupFailed false and leave no dir: {fj} leftovers={leftovers}")
        fault_results[tag] = fj
    # L2b N-3: execute the exact REF_CLEANUP_CODE embedded in SKILL.md with real subprocesses: a wrong token, a directory
    # without the gemini_ref_ prefix and a missing owner marker all keep the directory and report a reason; only the
    # matching owner token removes it (and an already-removed dir reports removed:false already_gone).
    cl_tmp = tmp / "ref_cleanup_tmpdir"
    cl_tmp.mkdir(exist_ok=True)
    cl_env = dict(os.environ, TMPDIR=str(cl_tmp))
    p_cl0 = subprocess.run([sys.executable, "-I", "-c", vcode, str(real_png)], capture_output=True, text=True, env=cl_env)
    cl_obj = _ref_json(p_cl0)
    if p_cl0.returncode != 0 or not cl_obj or cl_obj.get("ok") is not True or not os.path.isdir(str(cl_obj.get("snapshotDir", ""))):
        raise AssertionError(f"L2b N-3 setup: verify with TMPDIR override must create a snapshot: rc={p_cl0.returncode} out={p_cl0.stdout} err={p_cl0.stderr}")
    def _run_ref_cleanup(rd, tok):
        pr = subprocess.run([sys.executable, "-I", "-c", ccode, str(rd), str(tok)], capture_output=True, text=True, env=cl_env)
        return pr, _ref_json(pr)
    w_cmd, w_out = _run_ref_cleanup(cl_obj["snapshotDir"], "WRONGTOKEN")
    if w_cmd.returncode != 0 or not w_out or w_out.get("ok") is not False or w_out.get("reason") != "owner_mismatch" or not os.path.isdir(cl_obj["snapshotDir"]):
        raise AssertionError(f"L2b N-3: a wrong owner token must keep the snapshot directory and report owner_mismatch: rc={w_cmd.returncode} out={w_cmd.stdout} err={w_cmd.stderr}")
    g_cmd, g_out = _run_ref_cleanup(cl_obj["snapshotDir"], cl_obj["snapshotToken"])
    if g_cmd.returncode != 0 or not g_out or g_out.get("ok") is not True or g_out.get("removed") is not True or os.path.exists(cl_obj["snapshotDir"]):
        raise AssertionError(f"L2b N-3: the matching owner token must remove the snapshot directory and report removed:true: rc={g_cmd.returncode} out={g_cmd.stdout} err={g_cmd.stderr}")
    bad_prefix = cl_tmp / "other_ref_dir"
    bad_prefix.mkdir()
    (bad_prefix / ".owner.json").write_text(json.dumps({"token": "tokx"}), encoding="utf-8")
    bp_cmd, bp_out = _run_ref_cleanup(bad_prefix, "tokx")
    if bp_cmd.returncode != 0 or not bp_out or bp_out.get("ok") is not False or bp_out.get("reason") != "unsafe_path" or not os.path.isdir(bad_prefix):
        raise AssertionError(f"L2b N-3: a directory without the gemini_ref_ prefix must never be removed (unsafe_path): rc={bp_cmd.returncode} out={bp_cmd.stdout}")
    no_owner = cl_tmp / "gemini_ref_noowner"
    no_owner.mkdir()
    no_cmd, no_out = _run_ref_cleanup(no_owner, "tokx")
    if no_cmd.returncode != 0 or not no_out or no_out.get("ok") is not False or no_out.get("reason") != "owner_missing" or not os.path.isdir(no_owner):
        raise AssertionError(f"L2b N-3: a gemini_ref_ directory without .owner.json must be kept (owner_missing): rc={no_cmd.returncode} out={no_cmd.stdout}")
    gone_dir = cl_tmp / "gemini_ref_gone"
    gone_cmd, gone_out = _run_ref_cleanup(gone_dir, "tokx")
    if gone_cmd.returncode != 0 or not gone_out or gone_out.get("ok") is not True or gone_out.get("removed") is not False or gone_out.get("reason") != "already_gone":
        raise AssertionError(f"L2b N-3: an already-removed snapshot dir must report removed:false already_gone: rc={gone_cmd.returncode} out={gone_cmd.stdout}")
    _sh.rmtree(cl_tmp, ignore_errors=True)
    p_sym_np = subprocess.run([str(no_pil_interp), "-I", "-c", vcode, str(sym)], capture_output=True, text=True)
    p_rel_np = subprocess.run([str(no_pil_interp), "-I", "-c", vcode, real_png.name], capture_output=True, text=True, cwd=str(tmp))
    if p_sym_np.returncode != 3 or p_rel_np.returncode != 2:
        raise AssertionError(f"P2-D: path diagnostics (symlink exit 3, relative exit 2) must not be masked by missing Pillow: sym={p_sym_np.returncode} rel={p_rel_np.returncode}")
    real_dir = tmp / "l2b_p21_realdir"
    real_dir.mkdir(exist_ok=True)
    good_png_bytes = real_png.read_bytes()
    real_img = real_dir / "real.png"
    real_img.write_bytes(good_png_bytes)
    parent_link = tmp / "l2b_p21_parent_link"
    if parent_link.exists() or parent_link.is_symlink():
        parent_link.unlink()
    parent_link.symlink_to(real_dir, target_is_directory=True)
    p_parent = subprocess.run([sys.executable, "-I", "-c", vcode, str(parent_link / "real.png")], capture_output=True, text=True)
    expected_rp = os.path.realpath(str(real_img))
    parent_obj = _ref_json(p_parent)
    if p_parent.returncode != 0 or not parent_obj or parent_obj.get("ok") is not True or parent_obj.get("sourceRealPath") != expected_rp or not os.path.isfile(str(parent_obj.get("realPath", ""))) or Path(parent_obj["realPath"]).read_bytes() != good_png_bytes:
        raise AssertionError(f"L2b P2-1 NC-1: a parent-dir symlink path must verify, resolve its source realpath and snapshot the same bytes: rc={p_parent.returncode} out={p_parent.stdout} err={p_parent.stderr}")
    _ref_cleanup(parent_obj)
    # P2#4: the original path can be replaced after verification without changing what gets uploaded: the snapshot is the
    # only path the browser receives, and its bytes are the verified ones.
    swap_dir = tmp / "p2_4_swap"
    swap_dir.mkdir(exist_ok=True)
    orig = swap_dir / "ref.png"
    orig.write_bytes(good_png_bytes)
    p_swap = subprocess.run([sys.executable, "-I", "-c", vcode, str(orig)], capture_output=True, text=True)
    swap_obj = _ref_json(p_swap)
    if p_swap.returncode != 0 or not swap_obj or swap_obj.get("ok") is not True:
        raise AssertionError(f"P2#4 swap setup failed: rc={p_swap.returncode} out={p_swap.stdout}")
    orig.write_bytes(b"NOT_AN_IMAGE_REPLACEMENT_CONTENT")
    if swap_obj.get("realPath") == str(orig) or Path(swap_obj["realPath"]).read_bytes() != good_png_bytes:
        raise AssertionError(f"P2#4: after the original path is replaced the upload snapshot must still hold the verified bytes (and never point at the original path): {swap_obj}")
    _ref_cleanup(swap_obj)
    # P2#3/#13: two files differing only by trailing spaces stay distinct through verification and snapshotting (JSON path, no trim).
    sp_dir = tmp / "p2_trailing_space"
    sp_dir.mkdir(exist_ok=True)
    img_a = Image.new("RGB", (4, 4), (1, 2, 3))
    img_b = Image.new("RGB", (4, 4), (9, 8, 7))
    png_a = sp_dir / "ref"
    png_b = sp_dir / "ref "
    img_a.save(str(png_a), "PNG")
    img_b.save(str(png_b), "PNG")
    p_sp_a = subprocess.run([sys.executable, "-I", "-c", vcode, str(png_a)], capture_output=True, text=True)
    p_sp_b = subprocess.run([sys.executable, "-I", "-c", vcode, str(png_b)], capture_output=True, text=True)
    sp_a, sp_b = _ref_json(p_sp_a), _ref_json(p_sp_b)
    if p_sp_a.returncode != 0 or p_sp_b.returncode != 0 or not sp_a or not sp_b or sp_a.get("sourceRealPath") == sp_b.get("sourceRealPath") or Path(sp_a["realPath"]).read_bytes() != png_a.read_bytes() or Path(sp_b["realPath"]).read_bytes() != png_b.read_bytes():
        raise AssertionError(f"P2#3: trailing-space distinct files must verify and snapshot their own bytes (JSON preserves the path): {sp_a} {sp_b}")
    _ref_cleanup(sp_a)
    _ref_cleanup(sp_b)
    miss_kw = tmp / "symlink_missing_target.png"
    p_miss = subprocess.run([sys.executable, "-I", "-c", vcode, str(miss_kw)], capture_output=True, text=True)
    p_miss_np = subprocess.run([str(no_pil_interp), "-I", "-c", vcode, str(miss_kw)], capture_output=True, text=True)
    miss_obj = _ref_json(p_miss)
    if p_miss.returncode != 6 or not miss_obj or miss_obj.get("reason") != "missing" or p_miss_np.returncode != 6:
        raise AssertionError(f"L2b P2-3 NC-3: missing file (even named with 'symlink') must exit 6 with reason 'missing' before Pillow import: rc={p_miss.returncode} out={p_miss.stdout}")
    # L2b P2-10: reviewer exploit setup — real PNG named "a\nb.png" plus a decoy unverified file "a" at the truncated prefix.
    nl_dir = tmp / "l2b_p210_nl"
    nl_dir.mkdir(exist_ok=True)
    nl_png = nl_dir / ("a" + chr(10) + "b.png")
    nl_png.write_bytes(real_png.read_bytes())
    decoy = nl_dir / "a"
    decoy.write_bytes(b"NOT_AN_IMAGE_DECOY")
    p_nl = subprocess.run([sys.executable, "-I", "-c", vcode, str(nl_png)], capture_output=True, text=True)
    p_nl_np = subprocess.run([str(no_pil_interp), "-I", "-c", vcode, str(nl_png)], capture_output=True, text=True)
    nl_obj = _ref_json(p_nl)
    if p_nl.returncode != 7 or not nl_obj or nl_obj.get("reason") != "bad_path" or "realPath" in nl_obj or p_nl_np.returncode != 7:
        raise AssertionError(f"L2b P2-10 NC (newline filename): path with LF must exit 7 with bad_path and no snapshot (even without Pillow): rc={p_nl.returncode} out={p_nl.stdout} err={p_nl.stderr}")
    # Discriminating branch for the input-p guard alone: parent directory symlink NAME has LF, its real target has NONE,
    # so realpath(p) is newline-free and ONLY the first guard can refuse it (kills M182).
    clean_target_dir = tmp / "l2b_p210_clean_target"
    clean_target_dir.mkdir(exist_ok=True)
    (clean_target_dir / "real.png").write_bytes(real_png.read_bytes())
    nl_named_link = tmp / ("nl_link" + chr(10) + "parent")
    if nl_named_link.exists() or nl_named_link.is_symlink():
        nl_named_link.unlink()
    nl_named_link.symlink_to(clean_target_dir, target_is_directory=True)
    p_only_in_input = str(nl_named_link / "real.png")
    assert chr(10) in p_only_in_input and chr(10) not in os.path.realpath(p_only_in_input)
    p_m182 = subprocess.run([sys.executable, "-I", "-c", vcode, p_only_in_input], capture_output=True, text=True)
    if p_m182.returncode != 7 or (_ref_json(p_m182) or {}).get("reason") != "bad_path":
        raise AssertionError(f"L2b P2-10: newline in input parent symlink name (even when realpath is clean) must exit 7 bad_path via first guard: rc={p_m182.returncode} out={p_m182.stdout}")
    # Second branch: input path has NO newline, but its parent directory is a symlink whose TARGET directory name contains LF.
    nl_target_dir = tmp / ("nl_target" + chr(10) + "dir")
    nl_target_dir.mkdir(exist_ok=True)
    (nl_target_dir / "clean.png").write_bytes(real_png.read_bytes())
    clean_link = tmp / "l2b_p210_clean_parent_link"
    if clean_link.exists() or clean_link.is_symlink():
        clean_link.unlink()
    clean_link.symlink_to(nl_target_dir, target_is_directory=True)
    p_nl_rp = subprocess.run([sys.executable, "-I", "-c", vcode, str(clean_link / "clean.png")], capture_output=True, text=True)
    if chr(10) in str(clean_link / "clean.png") or p_nl_rp.returncode != 7 or (_ref_json(p_nl_rp) or {}).get("reason") != "bad_path":
        raise AssertionError(f"L2b P2-10: realpath containing LF via symlinked parent must also exit 7 bad_path (second guard not dead code): rc={p_nl_rp.returncode} out={p_nl_rp.stdout}")
    # P1#1/2/9: the embedded registry probe reads ONLY the current session's activeDataDir (never the default ~/.minimax
    # registry). Extract the exact REG_SEGMENTS_CODE expression and exercise it with real Python in isolated temp homes.
    reg_extract_js = 'const sk = process.env.REG_SK; const a = sk.indexOf("const REG_SEGMENTS_CODE = ["); const b = sk.indexOf(";" + String.fromCharCode(10) + "const officialSegmentOfPrefix", a); const expr = sk.slice(a + "const REG_SEGMENTS_CODE = ".length, b); const code = new Function("return (" + expr + ")")(); console.log(JSON.stringify({ code }));'
    reg_code = run_node(node, reg_extract_js, {"REG_SK": s1}, tmp, "p1_reg_code")["code"]

    def _official_entry(seg):
        return {"servers": [
            {"key": json.dumps(["plugin", "OFFICIAL", "mcode-browser", "mcode-browser"]), "raw": "mcode-browser", "segment": seg},
            {"key": json.dumps(["configured", "other"]), "raw": "other", "segment": "other"},
        ]}

    def _probe_reg(env, hint="", cwd=None):
        args = [sys.executable, "-I", "-c", reg_code]
        if hint:
            args.append(hint)
        rr = subprocess.run(args, capture_output=True, text=True, env=env, timeout=30, cwd=str(cwd) if cwd else None)
        return _ref_json(rr)

    reg_home = tmp / "p1_reg_home"
    reg_default = reg_home / ".minimax"
    reg_current = tmp / "p1_reg_current_data_dir"
    (reg_current / "bin" / "hosts" / "host-reg").mkdir(parents=True, exist_ok=True)
    reg_default.mkdir(parents=True, exist_ok=True)
    # Default registry claims mcode-browser_2 is official; the CURRENT registry declares the same segment configured/non-official.
    (reg_default / "mcp-runtime-names.json").write_text(json.dumps({"servers": [
        {"key": json.dumps(["plugin", "OFFICIAL", "mcode-browser", "mcode-browser"]), "raw": "mcode-browser", "segment": "mcode-browser_2"},
    ]}), encoding="utf-8")
    (reg_current / "mcp-runtime-names.json").write_text(json.dumps({"servers": [
        {"key": json.dumps(["configured", "mcode-browser"]), "raw": "mcode-browser", "segment": "mcode-browser_2"},
    ]}), encoding="utf-8")
    env_cur = dict(os.environ, HOME=str(reg_home), PATH=str(reg_current / "bin" / "hosts" / "host-reg") + os.pathsep + str(Path(sys.executable).parent) + os.pathsep + "/usr/bin:/bin")
    pr_cur = _probe_reg(env_cur)
    if not pr_cur or pr_cur.get("ok") is not True or pr_cur.get("activeDataDir") != str(reg_current) or pr_cur.get("segments") != []:
        raise AssertionError(f"P1#1/9: a same-segment non-official tool in the current activeDataDir must not inherit the default registry's official identity: {pr_cur}")
    pr_hint = _probe_reg(env_cur, str(reg_current))
    if not pr_hint or pr_hint.get("ok") is not True or pr_hint.get("segments") != []:
        raise AssertionError(f"P1#1: the explicit activeDataDir hint must be used and not the default registry: {pr_hint}")
    (reg_current / "mcp-runtime-names.json").write_text(json.dumps(_official_entry("mcode-browser_2")), encoding="utf-8")
    pr_cur2 = _probe_reg(env_cur)
    if not pr_cur2 or pr_cur2.get("ok") is not True or pr_cur2.get("segments") != ["mcode-browser_2"]:
        raise AssertionError(f"P1#1/2: the current activeDataDir registry's official entry must authorize the same segment: {pr_cur2}")
    env_no_dir = dict(os.environ, HOME=str(reg_home), PATH=str(Path(sys.executable).parent) + os.pathsep + "/usr/bin:/bin")
    pr_unknown = _probe_reg(env_no_dir)
    if not pr_unknown or pr_unknown.get("ok") is not False or pr_unknown.get("reason") != "active_data_dir_unknown" or "segments" in pr_unknown:
        raise AssertionError(f"P1#2/9: when the current activeDataDir cannot be determined the probe must fail closed and never read the default registry: {pr_unknown}")
    # #15: a RELATIVE PATH candidate or relative hint must never be resolved against the workspace: even when the
    # workspace holds a matching bin/hosts/<id> layout and registry next to it, the probe reports active_data_dir_unknown.
    rel_cwd = tmp / "p1_reg_rel_cwd"
    (rel_cwd / "bin" / "hosts" / "h1").mkdir(parents=True, exist_ok=True)
    (rel_cwd / "mcp-runtime-names.json").write_text(json.dumps(_official_entry("mcode-browser")), encoding="utf-8")
    env_rel_path = dict(os.environ, HOME=str(reg_home), PATH="bin" + os.sep + "hosts" + os.sep + "h1" + os.pathsep + str(Path(sys.executable).parent) + os.pathsep + "/usr/bin:/bin")
    pr_rel_path = _probe_reg(env_rel_path, cwd=rel_cwd)
    if not pr_rel_path or pr_rel_path.get("ok") is not False or pr_rel_path.get("reason") != "active_data_dir_unknown" or "segments" in pr_rel_path:
        raise AssertionError(f"#15: a relative PATH entry must be rejected, never resolved against the workspace: {pr_rel_path}")
    pr_rel_hint = _probe_reg(env_no_dir, hint="p1_reg_rel_cwd", cwd=tmp)
    if not pr_rel_hint or pr_rel_hint.get("ok") is not False or pr_rel_hint.get("reason") != "active_data_dir_unknown" or "segments" in pr_rel_hint:
        raise AssertionError(f"#15: a relative activeDataDir hint must be rejected, never resolved against the workspace: {pr_rel_hint}")
    # L2b N-1: a Windows-style backslash PATH entry must still derive the active data dir (the embedded Python replaces a
    # single backslash, so the fallback is not dead code).
    reg_bs = tmp / "p1_reg_bs_data"
    (reg_bs / "bin" / "hosts" / "h1").mkdir(parents=True, exist_ok=True)
    (reg_bs / "mcp-runtime-names.json").write_text(json.dumps(_official_entry("mcode-browser")), encoding="utf-8")
    env_bs = dict(os.environ, HOME=str(reg_home), PATH=str(reg_bs) + "\\bin\\hosts\\h1" + os.pathsep + str(Path(sys.executable).parent) + os.pathsep + "/usr/bin:/bin")
    pr_bs = _probe_reg(env_bs)
    if not pr_bs or pr_bs.get("ok") is not True or pr_bs.get("activeDataDir") != str(reg_bs) or pr_bs.get("segments") != ["mcode-browser"]:
        raise AssertionError(f"L2b N-1: a backslash PATH entry (<dataDir>\\bin\\hosts\\h1) must derive that activeDataDir: {pr_bs}")
    # L2b N-2: two different data dirs on PATH must fail closed (never pick the first candidate).
    reg_amb_a = tmp / "p1_reg_amb_a"
    reg_amb_b = tmp / "p1_reg_amb_b"
    (reg_amb_a / "bin" / "hosts" / "h1").mkdir(parents=True, exist_ok=True)
    (reg_amb_b / "bin" / "hosts" / "h2").mkdir(parents=True, exist_ok=True)
    env_amb = dict(os.environ, HOME=str(reg_home), PATH=str(reg_amb_a / "bin" / "hosts" / "h1") + os.pathsep + str(reg_amb_b / "bin" / "hosts" / "h2") + os.pathsep + str(Path(sys.executable).parent) + os.pathsep + "/usr/bin:/bin")
    pr_amb = _probe_reg(env_amb)
    amb_cands = pr_amb.get("candidates") if pr_amb else None
    if (not pr_amb or pr_amb.get("ok") is not False or pr_amb.get("reason") != "active_data_dir_ambiguous" or "segments" in pr_amb
            or not isinstance(amb_cands, list) or str(reg_amb_a) not in amb_cands or str(reg_amb_b) not in amb_cands):
        raise AssertionError(f"L2b N-2: two different activeDataDir candidates on PATH must fail closed as active_data_dir_ambiguous listing both: {pr_amb}")
    reg_other = tmp / "p1_reg_other_data_dir"
    reg_other.mkdir(exist_ok=True)
    pr_unreadable = _probe_reg(env_cur, str(reg_other))
    if not pr_unreadable or pr_unreadable.get("ok") is not False or pr_unreadable.get("reason") != "registry_unreadable" or pr_unreadable.get("registryPath") != str(reg_other / "mcp-runtime-names.json"):
        raise AssertionError(f"P1#1: an explicit activeDataDir without its own registry must fail closed on that path, never fall back to the default registry: {pr_unreadable}")

    # --- P1-1 / P2-4: direct real stage3_runner.py subprocess checks ---
    import shutil as _sh2, base64 as _b64
    runner_py = skill_dir / "scripts" / "stage3_runner.py"
    pdir = tmp / "p11_real_runner_cwd"
    pdir.mkdir(exist_ok=True)
    def rrun(*args):
        return subprocess.run([sys.executable, "-B", "-I", str(runner_py)] + [str(a) for a in args], cwd=str(pdir), capture_output=True, text=True, timeout=90)
    def init_one(name):
        st = pdir / name
        r = rrun("--init", st)
        if r.returncode != 0:
            raise AssertionError(f"--init failed: rc={r.returncode} {r.stderr}")
        lines = [l for l in r.stdout.splitlines() if l.strip().startswith("{")]
        obj = json.loads(lines[-1])
        return st, obj["tmpDir"], obj["tmpB64"]
    png_b64_url = "data:image/png;base64," + _b64.b64encode(real_png.read_bytes()).decode("ascii")
    st1, td1, tb1 = init_one(".__gemini_cover_run_p11a.state.json")
    Path(tb1).write_text(png_b64_url, encoding="utf-8")
    cfg1 = Path(td1) / "run_config.json"
    cfg1.write_text(json.dumps({"tmpB64": tb1, "tmpDir": td1, "outDir": str(pdir / "out1"), "mode": "raw", "prefix": "bad/prefix", "overwrite": False}), encoding="utf-8")
    hex1 = str(td1).encode("utf-8").hex()
    run1 = rrun("--run", cfg1, st1, "--init-dir=" + hex1)
    if run1.returncode == 0 or st1.exists() or Path(td1).exists():
        raise AssertionError(f"real --run failure must clean state and private dir in its finally block: rc={run1.returncode} {run1.stderr}")
    cl1 = rrun("--cleanup", cfg1, st1, "--init-dir=" + hex1)
    if cl1.returncode != 0 or "residual:" in (cl1.stderr or ""):
        raise AssertionError(f"P1-1: --cleanup after a self-cleaned failed --run must exit 0 with NO phantom residual: rc={cl1.returncode} stderr={cl1.stderr}")
    # positive control: state file missing but private directory STILL EXISTS -> must report residual and preserve it
    st2, td2, tb2 = init_one(".__gemini_cover_run_p11b.state.json")
    cfg2 = Path(td2) / "run_config.json"
    st2.unlink()
    hex2 = str(td2).encode("utf-8").hex()
    cl2 = rrun("--cleanup", cfg2, st2, "--init-dir=" + hex2)
    ctrl_ok = (cl2.returncode == 6 and "private directory is preserved" in cl2.stderr and Path(td2).is_dir())
    _sh2.rmtree(td2, ignore_errors=True)
    if not ctrl_ok:
        raise AssertionError(f"true post-init state loss (private dir still present) must still be reported as residual exit 6: rc={cl2.returncode} err={cl2.stderr}")
    # P2-4: --init failure while rewriting an existing state file must report old_dir as residual and keep old_dir intact.
    # The failure is injected deterministically (monkeypatched os.replace via a sitecustomize shim) instead of relying on
    # chmod, which a privileged account ignores (#7).
    st3, td3, _tb3 = init_one(".__gemini_cover_run_p11c.state.json")
    st3_before = st3.read_text(encoding="utf-8")
    p24_tmp = tmp / "p24_tmp"
    p24_tmp.mkdir(exist_ok=True)
    p24_shim = tmp / "p24_shim"
    p24_shim.mkdir(exist_ok=True)
    (p24_shim / "sitecustomize.py").write_text(
        "import os\n"
        "sent = os.environ.get('RUNNER_PROBE_SHIM_SENTINEL')\n"
        "if sent:\n"
        "    open(sent, 'w', encoding='utf-8').write('loaded')\n"
        "def _bad_replace(src, dst):\n"
        "    raise PermissionError('simulated state replace failure')\n"
        "os.replace = _bad_replace\n",
        encoding="utf-8",
    )
    p24_sentinel = tmp / "p24_shim.sentinel"
    env_p24 = dict(os.environ, TMPDIR=str(p24_tmp), PYTHONPATH=str(p24_shim), RUNNER_PROBE_SHIM_SENTINEL=str(p24_sentinel))
    init3 = subprocess.run([sys.executable, "-B", str(runner_py), "--init", str(st3)], cwd=str(pdir), capture_output=True, text=True, timeout=90, env=env_p24)
    p24_left = [n for n in os.listdir(p24_tmp) if n.startswith("gemini_cover_")]
    p24_ok = (
        p24_sentinel.exists()
        and init3.returncode == 4
        and str(td3) in init3.stderr
        and "residual:" in init3.stderr
        and Path(td3).is_dir()
        and st3.exists()
        and st3.read_text(encoding="utf-8") == st3_before
        and not p24_left
    )
    try:
        st3.unlink()
    except OSError:
        pass
    _sh2.rmtree(td3, ignore_errors=True)
    _sh2.rmtree(p24_tmp, ignore_errors=True)
    if not p24_ok:
        raise AssertionError(f"P2-4: failed --init rewrite must surface previous private dir old_dir as residual, keep the old state and remove its new private dir: rc={init3.returncode} shim={p24_sentinel.exists()} left={p24_left} err={init3.stderr}")

    # --- P2-1 / P2-2: Stage 1 binding scenarios + tab_required; Stage 2/3 requested prefix checks ---
    st1_bind_h = s1_prefix + r"""
const CONF = { sendConfirmed: true };
(async () => {
  const pick = (x) => ({ res: x.r, calls: x.state.calls, bashCalls: x.state.bashCalls || [] });
  const out = {};
  out.lookalike = pick(await s({ toolBinding: 'lookalike' }, { prompt: 'P_LK', ...CONF }));
  out.unregSuffix = pick(await s({ toolBinding: 'unregisteredSuffix' }, { prompt: 'P_UN', ...CONF }));
  out.suffixOk = pick(await s({ toolBinding: 'suffixAlias' }, { prompt: 'P_SA', ...CONF }));
  out.noTab = pick(await sRaw({}, { prompt: 'P_NOTAB', aspectRatio: '16:9', ...CONF }));
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
    rb = run_node(node, st1_bind_h, {"REG_STAGE1": s1}, tmp, "s0533_stage1_bind")
    lk = rb["lookalike"]
    if lk["res"].get("stage") != "tool_binding" or lk["calls"] != [] or lk["bashCalls"] != []:
        raise AssertionError(f"P2-1: lookalike mcode-browser-extra/evil bindings alone must fail closed at tool_binding with ZERO browser AND ZERO bash calls: {lk['res']}")
    un = rb["unregSuffix"]
    if un["res"].get("stage") != "tool_binding" or un["calls"] != []:
        raise AssertionError(f"P2-1: suffix segment mcode-browser_9 not owned by official plugin in registry must fail tool_binding with zero browser calls: {un['res']}")
    sa = rb["suffixOk"]
    if sa["res"].get("ok") is not True or sa["res"].get("toolPrefix") != "mcp__mcode-browser_2__":
        raise AssertionError(f"#1/#16/#11: host collision-suffix alias mcp__mcode-browser_2__ registered to official plugin must be accepted end-to-end: {sa['res']}")
    nt = rb["noTab"]
    if (nt["res"].get("stage") != "tab_required" or nt["res"].get("ok") is not False or nt["calls"] or nt["bashCalls"]):
        raise AssertionError(f"a run without tabId must stop at tab_required with zero browser calls and zero bash calls: {nt}")
    # P2-A: no package doc may still claim cleanup removes the runner/wrapper itself
    text_all = skill_doc_text(skill_dir)
    reg_src_for_doc_check = Path(__file__).read_text(encoding="utf-8")
    plugin_root = skill_dir.parents[1]
    rdm_zh = (plugin_root / "README.md").read_text(encoding="utf-8")
    rdm_en = (plugin_root / "README.en.md").read_text(encoding="utf-8")
    stale_phrases = ["A tiny runner is written", "removes itself", "contain no quotes and no shell metacharacters", "pass the same per-run title back", "把本轮组名原样传回", "不依赖任何 shell 专有语法", "shell-specific syntax", "由于全程不依赖任何 shell 语法",
                     "GROUP_RUN_TOKEN", "per-run random token in the group title", "default dataDir", "默认 dataDir", "structural lookup for a custom dataDir is deferred", "自定义 dataDir 的注册表自动定位属宿主侧延后项", "自定义 dataDir 下默认路径假设的结构性定位延后处理",
                     "~/.minimax/mcp-runtime-names.json"]
    for ph in stale_phrases:
        hay = text_all
        if ph in hay:
            raise AssertionError(f"L2b P2-5/6/7/8/9 stale wording still present ({ph})")
    if "POSIX double-quote escaping" not in rdm_en or "POSIX 双引号转义" not in rdm_zh:
        raise AssertionError("L2b P2-9 corrected shell-quoting wording must be present in the READMEs")
    for nm, rd in (("README.md", rdm_zh), ("README.en.md", rdm_en)):
        if "<activeDataDir>/mcp-runtime-names.json" not in rd or "{{DATA_DIR}}" not in rd or "probed registry file" not in rd or "registry_unreadable" not in rd:
            raise AssertionError(f"P2-A/P2#1-2 {nm}: the README prerequisite table and tool_binding notes must name the active-data-dir registry file (<activeDataDir>/mcp-runtime-names.json), the {{DATA_DIR}} host variable, registry_unreadable and the probed-registry error path")
    if "serialGroupConfirmed" in rdm_zh or "serialGroupConfirmed" in rdm_en or "serial_confirm_required" in rdm_zh or "serial_confirm_required" in rdm_en:
        raise AssertionError("P2#12: the removed serial gate wording must be gone from the READMEs")
    if "tab_required" not in rdm_zh or "tab_required" not in rdm_en or "每轮新建独立标签组" in rdm_zh or "each run creates its own tab group" in rdm_en:
        raise AssertionError("the READMEs must document the mandatory tabId / tab_required flow and must not claim per-run tab groups in either language")
    if "包装脚本自身" in rdm_zh or "配置与包装脚本" in rdm_zh or "the config and the runner itself" in rdm_en or "state file, config and runner are still removed" in s1:
        raise AssertionError("P2-A: README or SKILL must never claim cleanup removes the runner/wrapper itself")

    # Stage 2 & Stage 3 requested toolPrefix validation (bad format vs unregistered segment)
    s23_js = r"""
const AsyncFn = Object.getPrototypeOf(async function () {}).constructor;
(async () => {
  const out = {};
  let evalCalls = 0;
  let regCalls = 0;
  const mkTools = () => {
    evalCalls = 0; regCalls = 0;
    const spy = async () => { evalCalls++; return { isError: true, output: 'stop after binding' }; };
    const t = { bash: async () => { regCalls++; return { isError: false, output: JSON.stringify({ ok: true, reason: 'ok', activeDataDir: '/tmp/reg-active-data-dir', registryPath: '/tmp/reg-active-data-dir/mcp-runtime-names.json', segments: ['mcode-browser'], skillDirOk: true, skillDirReal: '/tmp/reg-skill-dir', skillDirIsDir: true }), data: { exitCode: 0 } }; } };
    t['mcp__mcode-browser__evaluate'] = spy;
    t['mcp__mcode-browser-extra__evaluate'] = spy;
    t['mcp__mcode-browser_9__evaluate'] = spy;
    return t;
  };
  const s2 = process.env.REG_S2, s3 = process.env.REG_S3;
  const r2bad = await new AsyncFn('inputs', 'tools', s2)({ tabId: 42, genId: 'g1', toolPrefix: 'mcp__mcode-browser-extra__', skillDir: '/tmp/reg-skill-dir' }, mkTools());
  out.s2BadEval = evalCalls;
  const r2un = await new AsyncFn('inputs', 'tools', s2)({ tabId: 42, genId: 'g1', toolPrefix: 'mcp__mcode-browser_9__', skillDir: '/tmp/reg-skill-dir' }, mkTools());
  out.s2UnEval = evalCalls;
  const r3bad = await new AsyncFn('inputs', 'tools', s3)({ tabId: 42, genId: 'g1', runnerPath: '/tmp/scripts/stage3_runner.py', outDir: '/tmp/out_s23_test', toolPrefix: 'mcp__mcode-browser-extra__', skillDir: '/tmp/reg-skill-dir' }, mkTools());
  out.s3BadEval = evalCalls;
  const r3un = await new AsyncFn('inputs', 'tools', s3)({ tabId: 42, genId: 'g1', runnerPath: '/tmp/scripts/stage3_runner.py', outDir: '/tmp/out_s23_test', toolPrefix: 'mcp__mcode-browser_9__', skillDir: '/tmp/reg-skill-dir' }, mkTools());
  out.s3UnEval = evalCalls;
  out.stages = [r2bad.stage, r2un.stage, r3bad.stage, r3un.stage];
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
    r23 = run_node(node, s23_js, {"REG_S2": blocks[1], "REG_S3": blocks[2]}, tmp, "s0533_s23_prefix")
    if r23.get("stages") != ["tool_binding"] * 4 or any(r23.get(k) != 0 for k in ("s2BadEval", "s2UnEval", "s3BadEval", "s3UnEval")):
        raise AssertionError(f"P2-1: Stage 2/3 must reject malformed or registry-unverified REQUESTED_TOOL_PREFIX before any browser evaluate call: {r23}")

    return {
        "refVerifyCodeReal": True,
        "registryCommandRealBashOk": True,
        "phantomResidualFixed": True,
        "initFailureOldDirResidual": True,
        "refNoPillowFallback": True,
        "toolBindingRegistryVerified": True,
        "tabRequiredZeroCallsVerified": True,
        "shQuoteRefBackslashEscaped": True,
        "cleanupRefusalTerminal": True,
        "normalRunAttachmentRefused": True,
        "httpsPreviewRejected": True,
        "symlinkRefRefused": True,
        "toolPrefixAnchored": True,
        "submitVerifyOrderFixed": True,
        "controlledPageTerminal": True,
        "placeholderContentProtected": True,
        "partialReceiptReported": True,
    }



STAGE_MISC_0536_HARNESS = r"""
const s1 = process.env.REG_S1, s2 = process.env.REG_S2, s3 = process.env.REG_S3;
const AsyncFn = Object.getPrototypeOf(async function () {}).constructor;
const OPS = ["goto", "evaluate", "snapshot", "attach_files", "click", "tab_close"];
const NL = String.fromCharCode(10);
const regOk = (segs) => ({ isError: false, output: JSON.stringify({ ok: true, reason: "ok", activeDataDir: "/tmp/ad", registryPath: "/tmp/ad/mcp-runtime-names.json", segments: segs || ["mcode-browser"], skillDirOk: true, skillDirReal: "/tmp/reg-skill-dir", skillDirIsDir: true }) + NL, data: { exitCode: 0 } });
function mkTools(groups, bashImpl) {
  const calls = [];
  const tools = {};
  for (const g of groups) {
    for (const op of g.ops) {
      tools[g.prefix + op] = async () => {
        calls.push(g.prefix + op);
        if (op === "evaluate") return { isError: false, output: JSON.stringify({ ok: false, fatal: true, code: "origin", origin: "https://example.com" }) };
        return { isError: false, output: "ok" };
      };
    }
  }
  tools.bash = async (a) => { calls.push("bash:" + String((a && a.command) || "")); return bashImpl ? bashImpl(String((a && a.command) || ""), calls) : regOk(); };
  return { tools, calls };
}
const S1_IN = { prompt: "P", aspectRatio: "16:9", sendConfirmed: true, tabId: 901, browser: "chrome", skillDir: "/tmp/reg-skill-dir" };
const S2_IN = { tabId: 42, genId: "g1", maxWaitMs: 100, browser: "chrome", skillDir: "/tmp/reg-skill-dir" };
const S3_IN = { tabId: 42, genId: "g1", outDir: "/tmp/misc_out", runnerPath: "/tmp/scripts/stage3_runner.py", mode: "raw", browser: "chrome", skillDir: "/tmp/reg-skill-dir" };
const call = async (code, inputs, tools) => { try { return await new AsyncFn("inputs", "tools", code)(inputs, tools); } catch (e) { return { __harnessError: String(e && e.message || e) }; } };
(async () => {
  const out = {};
  out.validate = [];
  for (const [stage, code, base] of [["s2", s2, S2_IN], ["s3", s3, S3_IN]]) {
    for (const bad of [{ tabId: "abc" }, { tabId: 0 }, { tabId: 12.5 }, { browser: "firefox" }]) {
      let called = 0;
      const tools = {
        bash: async () => { called += 1; return regOk(); },
        "mcp__mcode-browser__evaluate": async () => { called += 1; return { isError: true, output: "should not be called" }; },
      };
      const r = await call(code, Object.assign({}, base, bad), tools);
      out.validate.push({ stage, bad, res: r, called });
    }
  }
  const samples = {
    onlyClosers: [{ prefix: "mcp__mcode-browser__", ops: ["tab_close", "snapshot"] }],
    partialTwoPrefixes: [{ prefix: "mcp__mcode-browser__", ops: ["tab_close"] }, { prefix: "mcp__mcode-browser_2__", ops: ["snapshot"] }],
    multiFull: [{ prefix: "mcp__mcode-browser__", ops: OPS }, { prefix: "mcp__mcode-browser_2__", ops: OPS }],
    nonBrowserExtraPrefix: [{ prefix: "mcp__mcode-browser__", ops: OPS }, { prefix: "mcp__mcode-browser_2__", ops: ["hover"] }],
  };
  out.binding = {};
  for (const [name, groups] of Object.entries(samples)) {
    out.binding[name] = [];
    for (const [stage, code, inputs] of [["s1", s1, S1_IN], ["s2", s2, S2_IN], ["s3", s3, S3_IN]]) {
      const { tools, calls } = mkTools(groups);
      const r = await call(code, inputs, tools);
      const browserCalls = calls.filter((c) => c.indexOf("bash:") !== 0);
      out.binding[name].push({ stage, stageOut: r && r.stage, ok: r && r.ok, toolPrefix: r && r.toolPrefix, browserCalls });
    }
  }
  out.fallback126 = [];
  out.refuse = [];
  for (const [stage, code, inputs] of [["s1", s1, S1_IN], ["s2", s2, S2_IN], ["s3", s3, S3_IN]]) {
    const groups = [{ prefix: "mcp__mcode-browser__", ops: OPS }];
    const attempts126 = [];
    const { tools: t126 } = mkTools(groups, (cmd) => {
      if (cmd.indexOf("mcp-runtime-names.json") === -1) return { isError: false, output: "", data: { exitCode: 0 } };
      const isPy3 = cmd.indexOf("python3 ") === 0;
      attempts126.push(isPy3 ? "python3" : "python");
      if (isPy3) return { isError: false, output: "", data: { exitCode: 126 } };
      return regOk(["mcode-browser"]);
    });
    const r126 = await call(code, inputs, t126);
    out.fallback126.push({ stage, stageOut: r126 && r126.stage, ok: r126 && r126.ok, stagesSeen: attempts126 });
    const attemptsRef = [];
    const { tools: tRef } = mkTools(groups, (cmd) => {
      if (cmd.indexOf("mcp-runtime-names.json") === -1) return { isError: false, output: "", data: { exitCode: 0 } };
      attemptsRef.push(cmd.indexOf("python3 ") === 0 ? "python3" : "python");
      return { isError: true, output: "The user declined this command." };
    });
    const rRef = await call(code, inputs, tRef);
    out.refuse.push({ stage, stageOut: rRef && rRef.stage, ok: rRef && rRef.ok, attempts: attemptsRef });
  }
  out.unregistered = [];
  out.unreadable = [];
  for (const [stage, code, inputs] of [["s1", s1, S1_IN], ["s2", s2, S2_IN], ["s3", s3, S3_IN]]) {
    const { tools: tu } = mkTools([{ prefix: "mcp__mcode-browser_9__", ops: OPS }], () => regOk(["mcode-browser"]));
    const ru = await call(code, inputs, tu);
    out.unregistered.push({ stage, stageOut: ru && ru.stage, ok: ru && ru.ok, toolPrefix: ru && ru.toolPrefix });
    const { tools: tr } = mkTools([{ prefix: "mcp__mcode-browser__", ops: OPS }], () => ({ isError: false, output: JSON.stringify({ ok: false, reason: "registry_unreadable", activeDataDir: "/tmp/ad", registryPath: "/tmp/ad/mcp-runtime-names.json" }) + NL, data: { exitCode: 0 } }));
    const rr = await call(code, inputs, tr);
    out.unreadable.push({ stage, stageOut: rr && rr.stage, ok: rr && rr.ok, toolPrefix: rr && rr.toolPrefix });
  }
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
def run_stage_misc_0536_check(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    if not node:
        raise AssertionError("node is required for the 0536 misc checks")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, STAGE_MISC_0536_HARNESS, {"REG_S1": blocks[0], "REG_S2": blocks[1], "REG_S3": blocks[2], "REG_FAST_TIMERS": "1"}, tmp, "stage_misc_0536")
    for item in out.get("validate", []):
        r = item.get("res") or {}
        if r.get("stage") != "validate" or r.get("ok") is not False or item.get("called") != 0:
            raise AssertionError(f"#28/#29: invalid {item['stage']} inputs ({item['bad']}) must return stage=validate with zero tool calls: {item}")
    if len(out.get("validate", [])) != 8:
        raise AssertionError(f"expected 8 stage2/3 validation cases: {out.get('validate')}")
    for name in ("onlyClosers", "partialTwoPrefixes", "multiFull"):
        rows = out.get("binding", {}).get(name, [])
        if len(rows) != 3:
            raise AssertionError(f"#30 binding sample {name} must run in all 3 stages: {rows}")
        for row in rows:
            if row.get("stageOut") != "tool_binding" or row.get("ok") is not False or row.get("browserCalls"):
                raise AssertionError(f"#30: binding sample {name} must fail closed as tool_binding with zero browser calls in every stage: {row}")
        stages = sorted(r.get("stageOut") for r in rows)
        if len(set(stages)) != 1:
            raise AssertionError(f"#30: the 3 stages must classify the {name} binding sample identically: {rows}")
    nbe = out.get("binding", {}).get("nonBrowserExtraPrefix", [])
    if len(nbe) != 3:
        raise AssertionError(f"#30 non-browser extra prefix sample must run in all 3 stages: {nbe}")
    for row in nbe:
        if row.get("stageOut") == "tool_binding" or any(str(x).startswith("mcp__mcode-browser_2__") for x in (row.get("browserCalls") or [])):
            raise AssertionError(f"#30: a second mcp__mcode-browser_2__ prefix exposing only non-BROWSER_OPS tools (hover) must not count as a second binding (never tool_binding; prefix _2 never called): {row}")
    for row in out.get("fallback126", []):
        if row.get("stageOut") == "tool_binding" or row.get("stagesSeen") != ["python3", "python"]:
            raise AssertionError(f"#16: a registry probe where python3 exits 126 must fall back to python (never tool_binding) in {row.get('stage')}: {row}")
    if len(out.get("fallback126", [])) != 3:
        raise AssertionError(f"expected 3 stage 126 fallback rows: {out.get('fallback126')}")
    for row in out.get("refuse", []):
        if row.get("stageOut") != "tool_binding" or row.get("attempts") != ["python3"]:
            raise AssertionError(f"#16: a tool-layer refusal of the registry probe must be terminal without probing python: {row}")
    for group in ("unregistered", "unreadable"):
        rows = out.get(group, [])
        if len(rows) != 3:
            raise AssertionError(f"#17 expected 3 rows for {group}: {rows}")
        for row in rows:
            if row.get("stageOut") != "tool_binding" or row.get("toolPrefix") is not None:
                raise AssertionError(f"#17 ({group}): a failed registry verification must not return a reusable toolPrefix: {row}")
    # #14 (rendered {{DATA_DIR}} hint) and the P0-1 loader-path checks now live in run_skill_loader_check, which
    # renders the placeholder in SKILL.md and executes the real loader blocks against the real scripts (same source
    # path the host uses) instead of directly concatenating common.js + stageN.js.
    return {"stage23ValidateZeroCalls": 8, "bindingConsistency3x3": True, "registry126Fallback3Stages": True, "registryRefusalTerminalNoRetry": True, "failedRegistryNoReusablePrefix": 6}

def run_static_gate_text_check(skill_dir: Path) -> dict:
    sk_text = skill_doc_text(skill_dir)
    sk_md = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    ct_text = (skill_dir / "scripts" / "cover_tools.py").read_text(encoding="utf-8")
    runner_text = (skill_dir / "scripts" / "stage3_runner.py").read_text(encoding="utf-8")
    plugin_root = skill_dir.parents[1]
    rdm_zh = (plugin_root / "README.md").read_text(encoding="utf-8")
    rdm_en = (plugin_root / "README.en.md").read_text(encoding="utf-8")
    repo_root = plugin_root.parent
    suite_text = (repo_root / "tests" / "regression_test.py").read_text(encoding="utf-8")
    workflow_text = (repo_root / ".github" / "workflows" / "regression.yml").read_text(encoding="utf-8")
    p1_guard_at = suite_text.find("sys.dont_write_bytecode = True")
    p1_exec_at = suite_text.find("spec.loader.exec_module(")
    blocks = skill_js_blocks(skill_dir)
    common_js, stage_js = skill_js_parts(skill_dir)
    joined = "\n".join(blocks)
    loader_blocks = re.findall(r"```js\n(.*?)\n```", sk_md, re.S)
    # Shared common.js helpers used by all three stages.
    shared_helpers = [
        "const normalizeBrowserParam = (value) => {",
        "const callTool = async (fn) => {",
        "const decodeReceiptValue = (r) => {",
        "const normalizeTabId = (value) => {",
        "const stripOfficialNotices = (text) => {",
        "const parseBashJsonLine = (out) => {",
        "const scanJsonSpans = (text) => {",
        "const AREA_VALID_FN_JS =",
        "const IS_GENERATING_FN_JS =",
        "const TERMINAL_RECEIPT_RULES = [",
        "const JS_DIALOG_RE =",
        "const terminalReceiptOf = (call, r) => {",
        "const RESP_SEL =",
        "const STABLE_RESP_SEL =",
        "const PICK_EDITOR_JS =",
        "const AREA_SEL_JS =",
        "const REPLY_ROOT_HELPERS_JS =",
        "const resolveBrowserBinding = async (requested, skillDir) => {",
        "const officialSegmentOfPrefix =",
        "function __geminiDataDirProbe() { /*{{DATA_DIR}}*/ }",
    ]
    # Docs must describe the new v1.2.18 contract and drop the removed mechanisms.
    new_doc_terms = [
        "skillLocation", "STAGE = 1", "send_button_missing", "upload_restore", "runner_pending",
        "promptWritten", "too_large", "50 MiB", "attachment_set", "ambiguous_replies",
        "attribution_unverified", "cleanupFailed", "JS_DIALOG", "run_config.json",
        "--init-dir=<hex>", "240s", "timed out after 240s", "tab_required", "never opens tabs",
        "load_failed", "script_read_failed", "script_incomplete", "script_integrity", "skill_name_mismatch",
        "upload_restore_pending", "resume_unverified", "resume_cleanup_failed", "resumeInit", "resumeHint",
        "conversation_switched", "snapshot_changed", "foreign_handle", "residualTemp", "out_plan.json",
    ]
    stale_terms = [
        "fallback_blocked", "explicit_tab_not_in_group", "sendTargetTagPending", "refreshPreClickStable",
        "saveBaseline", "data-gemini-gen-token", "stampNewStable", "gen-token", "snapshot fallback",
        "快照兜底", "three loader blocks", "3 loader blocks", "三份加载块",
    ]
    retained_doc_needles = [
        "sendConfirmed", "await_send_confirm", "send_unknown",
        "editor_missing", "prepare_unknown", "--cleanup", "tempfile.mkdtemp()", "overwrite: true", "发送消息",
        "promptWritten", "domRestoreFailed", "snapshotCleanupFailed",
        "send_ambiguous", "tab_busy", "terminal",
        "Side-effect judgement", "副作用判定",
        "POSIX double-quote escaping", "POSIX 双引号转义",
        "`inputs.tabId` is mandatory", "**`inputs.tabId` 必传**", "本插件从不自己开标签",
    ]
    required = [
        ("common.js carries the shared v1.2.18 helpers", all(h in common_js for h in shared_helpers)),
        ("v1.2.20 W1 shared helpers are defined once in common.js and reused by the stages (single implementation)",
         all(x not in s for s in stage_js for x in ("const normalizeTabId = ", "const stripOfficialNotices = ", "const parseBashJsonLine = ", "const scanJsonSpans = ", "const AREA_VALID_FN_JS = ", "const IS_GENERATING_FN_JS = "))
         and all("normalizeTabId(inputs.tabId)" in s for s in stage_js)
         and stage_js[0].count("parseBashJsonLine(") >= 3
         and "parseRefVerifyJson" not in stage_js[0]
         and stage_js[0].count("AREA_VALID_FN_JS") >= 3
         and stage_js[0].count("IS_GENERATING_FN_JS") >= 4
         and all(x not in stage_js[0] for x in ("TAB_ID_PROVIDED", "__geminiEditThumb", "reusedExplicitTab", "rec.token ||"))
         and "stripOfficialNotices(" in common_js),
        ("all three stages share normalizeBrowserParam/resolveBrowserBinding/callTool/decodeReceiptValue",
         all("normalizeBrowserParam(inputs.browser)" in s for s in stage_js)
         and all("resolveBrowserBinding(" in s for s in stage_js)
         and all("callTool(" in s for s in stage_js)
         and all("decodeReceiptValue(" in s for s in stage_js)
         and all("const mb = (n) => (args) => tools[TOOL_PREFIX + n]" in s for s in stage_js)
         and all("browser: BROWSER" in b for b in blocks)),
        ("stage files do not redefine the shared terminal classifier/selector helpers",
         all("const TERMINAL_RECEIPT_RULES" not in s and "const terminalReceiptOf" not in s for s in stage_js)
         and "const REPLY_ROOT_HELPERS_JS" not in stage_js[1]),
        ("sendConfirmed gate runs before the first browser call", "if (SEND_CONFIRMED !== true)" in blocks[0] and blocks[0].index("if (SEND_CONFIRMED !== true)") < blocks[0].index("resolveBrowserBinding(") and "await_send_confirm" in blocks[0]),
        ("single direct SEND_EXPR/SUBMIT_VERIFY_EXPR and no snapshot-click fallback path",
         blocks[0].count("const SEND_EXPR =") == 1 and blocks[0].count("const SUBMIT_VERIFY_EXPR =") == 1
         and "SEND_EXPR" not in blocks[1] and "SEND_EXPR" not in blocks[2]
         and all(x not in blocks[0] for x in ("FALLBACK_CHECK_EXPR", "SEND_SCOPE_TAG", "sendTargetTagPending", "fallback_blocked", "untagSend", "taggedFinish"))
         and "SEND_EXPR" in blocks[0] and blocks[0].count("sendBtn.click()") == 1),
        ("removed mechanisms are gone from stage sources",
         all(x not in joined for x in ("fallback_blocked", "explicit_tab_not_in_group", "sendTargetTagPending", "refreshPreClickStable", "saveBaseline", "data-gemini-gen-token", "stampNewStable"))),
        ("tab_required returns after the sendConfirmed gate and before resolveBrowserBinding; no group tools in stage1.js",
         'stage: "tab_required"' in stage_js[0]
         and 'this plugin never opens tabs: open a Gemini workbench tab yourself (for example with your own browser tool) and pass its id as inputs.tabId; nothing was opened, navigated, typed or sent' in stage_js[0]
         and stage_js[0].index("if (SEND_CONFIRMED !== true)") < stage_js[0].index("if (!EXPLICIT_TAB_ID)")
         and stage_js[0].index("if (!EXPLICIT_TAB_ID)") < stage_js[0].index("resolveBrowserBinding(")
         and all(x not in stage_js[0] for x in ("group_status", "tab_open", "GROUP_PROBE_TASK", "GROUP_HEADER_RE", "parseGroupBlocks", "structuredGroupBlocks", "groupBlocksOf", "group_create_unverified", "groupId", "GROUP_TASK"))
         and all(x not in common_js for x in ("group_status", "tab_open", "group_done"))
         and 'const REQUIRED_OPS = HAS_REF ? ["evaluate", "snapshot", "attach_files"] : ["evaluate", "goto"];' in stage_js[0]
         and "if (!HAS_REF || !EXPLICIT_TAB_ID) {" not in stage_js[0]
         and stage_js[0].count("if (!HAS_REF) {") >= 2
         and "if (!HAS_REF) {\n  const waitRes = await sleepInPage(1500);" in stage_js[0]),
        ("background_pending verification returns the host taskId verbatim and refuses to re-run",
         'reason: "background_pending", taskId: (r.data.taskId === undefined ? null : r.data.taskId)' in blocks[0]
         and "do NOT re-run" in blocks[0]
         and "nothing was uploaded/written or sent" in blocks[0]
         and "taskId: (refCheck.taskId === undefined ? null : refCheck.taskId)" in blocks[0]
         and all(x not in joined for x in ("GROUP_SERIAL_CONFIRMED", "keptGroupRestore", "classifyGroupError", "restoreKeptGroups", "retGroup", "open_blank_tab_in_group", "open_reused_tab", "serial_confirm_required", "autoCreate: false"))),
        ("direct send outcomes and unknown-state preservation in Stage 1",
         all(x in blocks[0] for x in ('snd.sendMissing ? "send_button_missing"', 'stage: "send_ambiguous"', 'stage: "tab_busy"', 'submitState: "unknown"', 'stage: "send_unknown"', "sendAmbiguous: cands.length > 1", "sendMissing: cands.length === 0", "generatingBefore"))
         and blocks[0].count('submitState: "unknown"') >= 6),
        ("terminal receipts checked before business parsing in all three stages",
         all("terminalReceiptOf(" in s for s in stage_js)
         and blocks[0].count("terminalReceiptOf(") >= 8
         and blocks[1].count("terminalReceiptOf(") >= 1
         and blocks[2].count("terminalReceiptOf(") >= 2
         and "JS_DIALOG" in common_js and "code: \"dialog\"" in common_js),
        ("promptWritten tri-state and type failure never saves a baseline",
         "let promptWritten = false;" in blocks[0] and "promptWritten = true;" in blocks[0] and "promptWritten = null;" in blocks[0]
         and "const preWriteRefusal =" in blocks[0] and "const executedWrite =" in blocks[0]
         and "stage: \"type\", baselineReady: false" in blocks[0]
         and "baselineReady: false" in blocks[0]),
        ("ratio button fields are matched separately so duplicate text still confirms; whitespace regex is double-escaped",
         "const fieldsOf = (b) =>" in blocks[0] and "fieldsOf(aspectBtn).some(hasWantInField)" in blocks[0]
         and "const hasWantInField = (raw) =>" in blocks[0]
         and r"split(/\\s+/)" in blocks[0]),
        ("reference edit: upload_restore stops before preview/write/send; too_large 50 MiB; private snapshot",
         'stage: "upload_restore"' in blocks[0] and "if (uploadDomRestoreFailed) {" in blocks[0]
         and '"too_large"' in blocks[0] and "50 MiB" in blocks[0]
         and "O_NOFOLLOW" in blocks[0] and "tempfile.mkdtemp(prefix='gemini_ref_')" in blocks[0]
         and "paths: [refRealPath]" in blocks[0] and "parseAttachReceipt(atOut, fileRef, refRealPath)" in blocks[0]
         and "snapshotCleanupFailed" in blocks[0] and "domRestoreFailed: true" in blocks[0]),
        ("reference preview/attachment unit diff covers document cards beside the preview",
         "const diffAttachments = (keepEl) => {" in blocks[0] and "const previewOwned = (el) => {" in blocks[0]
         and "const isCardish = (el) =>" in blocks[0] and "const hasPayload = (el) =>" in blocks[0]
         and "__preUploadAttachCards" in blocks[0] and "__geminiExtraAttachments" in blocks[0]
         and 'stage: "attachment_set"' in blocks[0]),
        ("attach receipt parsing by line structure and fixed refusal/unknown reasons",
         "const parseAttachReceipt = (text, ref, filePath) => {" in blocks[0]
         and "paths.length === 1 && paths[0] === filePath" in blocks[0]
         and "const refusalReason = (t) =>" in blocks[0] and "const unknownReason = (t) =>" in blocks[0]
         and "raw tool text withheld" in blocks[0]),
        ("Stage 2: no stamped replies; selectCandidate re-enumerates roots/pool; ambiguous/unconfirmed fail closed; conversation key + bounded decode",
         "data-gemini-gen-token" not in blocks[1] and "stampedRoot" not in blocks[1]
         and "MutationObserver" not in blocks[1]
         and "const newRoots = () => {" in blocks[1] and "outermostRoots(fresh)" in blocks[1]
         and "const selectCandidate = () => {" in blocks[1]
         and "if (roots.length > 1) return { multiple: roots.length };" in blocks[1]
         and "const pick = selectCandidate();" in blocks[1] and "const pickAfter = selectCandidate();" in blocks[1]
         and "stableOf(i) === root" in blocks[1] and "target: pool[pool.length - 1]" in blocks[1]
         and "if (pick && pick.multiple) return { ok: false, fatal: true, code: 'ambiguous_replies'" in blocks[1]
         and "if (pickAfter && pickAfter.multiple) return { ok: false, fatal: true, code: 'ambiguous_replies'" in blocks[1]
         and "code: 'attribution_unverified'" in blocks[1] and "preClickStable.has(el)" in blocks[1]
         and "window.__geminiSessionKey" in blocks[1] and "location.pathname" in blocks[1]
         and "code: 'conversation_switched'" in blocks[1]
         and "const POLL_CAP = " + "${JSON.stringify(pollCap)}" in blocks[1]
         and "remaining < 1000" in blocks[1]
         and "Promise.race(" in blocks[1] and "decodeBounded(" in blocks[1]
         and "target.complete === true" in blocks[1] and "(target.naturalWidth || 0) > 0" in blocks[1]
         and "pending: false, terminal: true" in blocks[1] and "attribution: (newRoots().length || sawNewImage) ? 'unverified' : 'none'" in blocks[1]),
        ("Stage 1 and 2 inject the shared DOM helpers and the shared composer predicate",
         "${REPLY_ROOT_HELPERS_JS}" in stage_js[0] and "${REPLY_ROOT_HELPERS_JS}" in stage_js[1]
         and "${IN_COMPOSER_FN_JS}" in stage_js[0] and "${IN_COMPOSER_FN_JS}" in stage_js[1]
         and "const IN_COMPOSER_FN_JS =" in common_js
         and "${JSON.stringify(AREA_SEL_JS)}" not in stage_js[1]
         and "replyAncestors" not in stage_js[0] and "window.__preSetupSrcs" not in blocks[0]
         and "${JSON.stringify(STABLE_RESP_SEL)}" in stage_js[1]),
        ("Stage 3 runnerPath validation, bounded receipt parsing and runner_pending background handling",
         "inputs.runnerPath must be the absolute path of scripts/stage3_runner.py derived by the Stage 3 loader from the verified skill directory (relative paths and other scripts are refused)" in blocks[2]
         and "const parseReceiptObj = (text) => {" in blocks[2]
         and "const backgroundReceipt = (r) =>" in blocks[2]
         and 'stage: "runner_pending"' in blocks[2]
         and "cleanup could not run: the --init receipt lacked the private directory handle; check the workspace state file " in blocks[2]
         and "cleanupFailed: true" in blocks[2] and "cleanupInterpreters" in blocks[2]
         and "if (!runOk && !residualRun) { await cleanup(); }" in blocks[2]
         and "typeof snd.sent" in blocks[0]),
        ("Stage 3 per-slice origin/genId re-check and no raw tool text",
         "return JSON.stringify({ e: 'origin' });" in blocks[2] and "return JSON.stringify({ e: 'genid', g });" in blocks[2]
         and "JSON.stringify({ s: (window.__geminiCoverPng || '').slice(" in blocks[2]
         and 'code: "origin"' in blocks[2] and 'code: "genid"' in blocks[2]
         and "raw tool text withheld" in blocks[2] and "throw new Error" not in blocks[2] and "function unwrap(r) {" in blocks[2]),
        ("Stage 3 calls python3/python with -I and the trusted installed runner",
         ' + " -I " + RUNNER_CMD + " --init "' in blocks[2] and ' + " -I " + RUNNER_CMD + " --run "' in blocks[2]
         and ' + " -I " + RUNNER_CMD + " --cleanup "' in blocks[2] and 'cmd + " -I --version"' in blocks[2]
         and "[sys.executable, '-I', '-c', bootstrap" in runner_text and "cover_tools = os.path.join(here, 'cover_tools.py')" in runner_text),
        ("interpreter probe happens before any workspace write; no embedded runner is written",
         blocks[2].index('probeInterpreter("python3")') < blocks[2].index('callBash({ command: py + " -I " + RUNNER_CMD')
         and "RUNNER_SRC" not in blocks[2] and "tools.write({ path: RUNNER_REL" not in blocks[2]
         and "def _add_trusted_user_site(here):" in runner_text),
        ("runner --run requires --init-dir and a verified private config",
         "def _cfg_in_private(cand, expect=''):" in runner_text
         and "if not expect_dir:" in runner_text
         and "runner --run refused: --init-dir of this run" in runner_text
         and "private directory is required to verify the config file" in runner_text
         and "return 5" in runner_text
         and "runner --run refused an unverified config path" in runner_text),
        ("runner decode timeout is 240s with one JSON line and exit 7",
         "timeout=240" in runner_text
         and "'error': 'decode timed out after 240s'" in runner_text
         and "return 7" in runner_text
         and "except subprocess.TimeoutExpired:" in runner_text),
        ("runner cleanup removes only verified private config/state and reports residual",
         "def _cleanup_run_state():" in runner_text
         and "config path is not a verified run_config.json inside this run" in runner_text
         and "private directory; preserved for manual inspection: " in runner_text
         and "os.fchmod(fd, 0o600)" in runner_text
         and "os.replace(tmp_state, state_path)" in runner_text
         and "os.O_TRUNC" not in runner_text and "os.remove(os.path.abspath(__file__))" not in runner_text
         and "residual: invalid --init-dir argument" in runner_text
         and "state file is missing after a successful --init" in runner_text
         and "def _trusted_rmtree(handle, expect_dir=''):" in runner_text
         and "os.path.realpath(str(d)) != os.path.realpath(expect_dir)" in runner_text),
        ("cover_tools lock/overwrite/placeholder/partial-receipt invariants retained; overwrite mode uses fchmod on the fd",
         "def _lock_name(target_name: str)" in ct_text and 'unicodedata.normalize("NFC", target_name).casefold()' in ct_text
         and "class _TargetLock" in ct_text and "def _verify_overwrite_target(target: Path, snapshot)" in ct_text
         and "cur.st_size != 0" in ct_text and "cur.st_nlink != 1" in ct_text
         and 'out["partial"] = True' in ct_text and 'out["nameSuffix"] = suffix' in ct_text
         and "os.O_TRUNC" not in ct_text
         and "os.fchmod(fh.fileno(), overwrite_snapshot[2])" in ct_text
         and "os.chmod(tmp, overwrite_snapshot[2])" not in ct_text
         and "tmp_identity = os.fstat(fh.fileno())" in ct_text
         and "(cur_tmp.st_dev, cur_tmp.st_ino) != (tmp_identity.st_dev, tmp_identity.st_ino)" in ct_text),
        ("tool binding verification lives only in common.js and probes the active data dir registry",
         common_js.count("probed registry file:") == 2
         and all("probed registry file:" not in s for s in stage_js)
         and all("function __geminiDataDirProbe()" not in s for s in stage_js)
         and all("loadOfficialToolSegments" not in s for s in stage_js)
         and "mcp-runtime-names.json" in common_js
         and "~/.minimax/mcp-runtime-names.json" not in common_js
         and "const BROWSER_OPS =" in common_js and "const resolveToolPrefixes = () => {" in common_js),
        ("single loader block in SKILL.md using inputs.skillLocation and paginated tools.read",
         len(loader_blocks) == 1 and len(loader_blocks[0]) < LOADER_MAX_CHARS
         and "const STAGE = 1;" in loader_blocks[0]
         and "inputs.skillLocation" in loader_blocks[0]
         and r"files?:\/\/" in loader_blocks[0] and "tools.read" in loader_blocks[0]
         and "r.truncation" in loader_blocks[0] and "tr.truncated !== true" in loader_blocks[0] and "tr.truncated === false" in loader_blocks[0] and 'r.status !== "unverified"' in loader_blocks[0] and "tr.nextOffset" in loader_blocks[0]
         and "i < 50" in loader_blocks[0]
         and 'STAGE === 3 ? { runnerPath: __skillDir + "/scripts/stage3_runner.py" }' in loader_blocks[0]
         and "name must be gemini-image" in loader_blocks[0]
         and "does not point at an installed gemini-image skill directory" in loader_blocks[0]
         and "cannot read " in loader_blocks[0]
         and sk_md.count("{{DATA_DIR}}") == 1
         and 'function __geminiDataDirProbe() { /*{{DATA_DIR}}*/ }' in sk_md
         and '.split("{{" + "DATA_DIR" + "}}").join(__ddSafe)' in loader_blocks[0]
         and '__fail("validate"' in loader_blocks[0] and '__fail("load_failed"' in loader_blocks[0]
         and all(c in loader_blocks[0] for c in ("script_read_failed", "script_incomplete", "script_integrity", "skill_name_mismatch"))
         and "__sha256Hex" in loader_blocks[0] and "const __HASHES = " in loader_blocks[0]
         and "promptWritten: false" in loader_blocks[0] and "referenceAttached: false" in loader_blocks[0]
         and "previewOk: null" in loader_blocks[0] and "baselineReady: false" in loader_blocks[0]
         and "pending: false" in loader_blocks[0] and "transient: false" in loader_blocks[0]
         and "// [path]" in loader_blocks[0] and "// [sha256]" in loader_blocks[0]
         and "// [root]" not in loader_blocks[0] and "__hintOk" not in loader_blocks[0] and "__normPath" not in loader_blocks[0]
         and "{ skillDir: __skillDir }" in loader_blocks[0]
         and "throw new Error" not in loader_blocks[0] and "throw (" not in loader_blocks[0]),
        ("docs cover the new stages/returns and removed mechanisms are gone",
         all(t in sk_text for t in new_doc_terms)
         and all(t not in sk_text for t in stale_terms)
         and all(t not in rdm_zh for t in stale_terms)
         and all(t not in rdm_en for t in stale_terms)
         and all(n in sk_text for n in retained_doc_needles)
         and all(x not in (sk_text + "\n" + rdm_zh + "\n" + rdm_en) for x in ("serialGroupConfirmed", "keptGroupIds", "keptGroupRestore", "open_blank_tab_in_group", "open_reused_tab", "serial_confirm_required"))
         and all(x not in sk_text and x not in rdm_zh and x not in rdm_en for x in ("serialGroupConfirmed", "keptGroupIds", "keptGroupRestore", "open_blank_tab_in_group", "open_reused_tab", "serial_confirm_required"))
         and "snapshotCleanupFailed" in rdm_zh and "snapshotCleanupFailed" in rdm_en
         and "never copied into or deleted from the workspace" in sk_text
         and "never copied into or deleted from the workspace" in rdm_en
         and "promptWritten" in rdm_zh and "promptWritten" in rdm_en
         and "send_button_missing" in rdm_zh and "send_button_missing" in rdm_en
         and "upload_restore" in rdm_zh and "upload_restore" in rdm_en
         and "runner_pending" in rdm_zh and "runner_pending" in rdm_en
         and sk_md.count("写入调用抛错、回执无法解析或写入回执被判为终止回执") == 2
         and sk_md.count("or the write receipt was classified as a terminal receipt") == 2
         and "写入调用抛错或回执无法解析" not in sk_md
         and "or its receipt was unparsable" not in sk_md),
        ("every Stage 1/2/3 stage value is documented at least twice",
         all(s == "validate" or sk_text.count(f"`{s}`") >= 2
             for idx in range(3)
             for s in set(re.findall(r'stage:\s*"([a-z_]+)"', blocks[idx])))),
        ("P1-1 the maintenance suite suppresses bytecode writes process-wide before any in-process cover_tools import, while docs/CI keep the bare command",
         p1_guard_at != -1 and p1_exec_at != -1 and p1_guard_at < p1_exec_at
         and "run: python3 tests/regression_test.py" in workflow_text
         and "-B tests/regression_test.py" not in workflow_text and "PYTHONDONTWRITEBYTECODE" not in workflow_text
         and sk_md.count("python3 tests/regression_test.py") >= 2
         and "PYTHONDONTWRITEBYTECODE=1 python3" not in sk_md and "-B tests/regression_test.py" not in sk_md),
    ]
    missing = [name for name, ok in required if not ok]
    if missing:
        raise AssertionError(f"static contract checks failed: {missing}")
    for needle in ["Enter a prompt for Gemini", "Send message", "Aspect ratio", "Send feedback", "workbenchUrl"]:
        if needle not in sk_text:
            raise AssertionError(f"guide text missing: {needle}")
    # v1.2.20 r4 (R4-4): the dead probe field has no consumer; it must stay removed from every script, doc and test
    # (built by concatenation so this assertion itself does not reintroduce the literal field name).
    r4_dead = "skillDir" + "Same"
    en_ref_txt = (skill_dir / "references" / "return-values.en.md").read_text(encoding="utf-8")
    zh_ref_txt = (skill_dir / "references" / "return-values.zh.md").read_text(encoding="utf-8")
    if (r4_dead in common_js or any(r4_dead in s for s in stage_js) or r4_dead in sk_md or r4_dead in rdm_zh
            or r4_dead in rdm_en or r4_dead in en_ref_txt or r4_dead in zh_ref_txt or r4_dead in suite_text):
        raise AssertionError("r4 R4-4: the dead " + r4_dead + " probe field must be removed from scripts, docs and tests")
    return {"staticContractChecks": len(required), "singleLoaderBlock": True, "newDocsContract": True}


def run_doc_consistency_check(skill_dir: Path) -> dict:
    """Documentation claims vs the v1.2.18 code contract in both languages: the visual check reads result.files only,
    the edit flow without tabId reuses the ownership probe, every stage is documented in both languages, the English
    guide stays English, and both languages document promptWritten tri-state, direct send and the new stages."""
    text = skill_doc_text(skill_dir)
    blocks = skill_js_blocks(skill_dir)
    edit = blocks[0]
    lines = text.split("\n")
    visual = [l for l in lines if "Pick the file to verify from this run's Stage 3" in l or "要核对的文件只能从本轮第 3 段返回的" in l]
    if len(visual) != 2:
        raise AssertionError(f"expected the visual-verification rule in both languages, found {len(visual)}")
    for l in visual:
        if "result.files" not in l or "2400" not in l or "900" not in l or ("never rebuild a path" not in l and "绝不按 `prefix` 重建路径" not in l):
            raise AssertionError(f"visual verification must pick the file from result.files only: {l[:200]}")
        if "read <outDir>" in l or "read <prefix>" in l:
            raise AssertionError("visual verification must not instruct reading a rebuilt path")
    if "group_create_unverified" in text or "groupTask" in text or "serialGroupConfirmed" in text or "keptGroupIds" in text:
        raise AssertionError("the removed group flow wording must be gone from the SKILL guide")
    if text.count("`tab_required`") < 2:
        raise AssertionError(f"both languages must document the tab_required stage: {text.count('`tab_required`')}")
    if "this plugin never opens tabs: open a Gemini workbench tab yourself" not in text or "本插件从不自己开标签" not in text:
        raise AssertionError("both languages must state that the plugin never opens tabs and how to obtain tabId")
    if "`inputs.tabId` is mandatory" not in text or "**`inputs.tabId` 必传**" not in text:
        raise AssertionError("both languages must document inputs.tabId as mandatory")
    if "An explicit `browser` updates the session's default routing" not in text or "显式传入的 `browser` 会更新整个会话的默认路由" not in text or "never changes the host's session-wide routing" in text or "不会改变整个会话的默认路由" in text:
        raise AssertionError("both languages must document that an explicit browser updates the session default routing")
    en_resume = [l for l in lines if l.startswith("2. **Wait and save**")]
    zh_resume = [l for l in lines if l.startswith("2. **等图与落盘**")]
    if (
        len(en_resume) != 1 or len(zh_resume) != 1
        or "Both stages require the returned `tabId`, `genId` and `browser`." not in en_resume[0]
        or any(k not in en_resume[0] for k in ("`tabId`", "`genId`"))
        or en_resume[0].count("`browser`") < 2
        or zh_resume[0].count("`browser`") < 2
        or any(k not in zh_resume[0] for k in ("`tabId`", "`genId`"))
    ):
        raise AssertionError(f"both languages must require the backticked tabId, genId and browser for both edit Stages: {en_resume} {zh_resume}")
    stages = sorted(set(re.findall(r'stage: "([a-z_]+)"', edit)) | {"pre_attach_check", "origin", "origin_after_attach", "attach"})
    undocumented = [s for s in stages if s != "validate" and text.count(f"`{s}`") < 2]
    if undocumented:
        raise AssertionError(f"edit stages missing from the EN/ZH return-value docs: {undocumented}")
    if "referenceAttached: false" not in text or text.count("`referenceAttached: true`") < 2:
        raise AssertionError("both languages must document referenceAttached")
    if "baselineReady: false" not in text or text.count("promptWritten: true") < 2:
        raise AssertionError("both languages must document the type failure contract (baselineReady false, promptWritten true)")
    # B1: both Stage 2 input examples carry the required inputs.skillLocation and tell the caller every independent call
    # must pass it again (never reusing Stage 1 inputs); the resume bullet repeats it.
    en_s2 = [l for l in lines if "genId: <Stage 1's genId>" in l and "skillLocation" in l]
    zh_s2 = [l for l in lines if "genId: 第1段返回的genId" in l and "skillLocation" in l]
    if (len(en_s2) != 1 or len(zh_s2) != 1
            or "never reuse the Stage 1 inputs" not in en_s2[0] or "不能沿用第 1 段 inputs" not in zh_s2[0]):
        raise AssertionError(f"B1: both Stage 2 run_code examples must pass inputs.skillLocation and require it on every independent call: en={len(en_s2)} zh={len(zh_s2)}")
    if "inputs.skillLocation" not in en_resume[0] or "skillLocation" not in zh_resume[0]:
        raise AssertionError("B1: the resume bullet must state that every Stage 2/3 call passes its own skillLocation")
    # B10: both languages separate a write-stage type (baselineReady:false -> manual handling or a new round with fresh
    # confirmation) from a pre-send recheck type (baselineReady:true -> manual send then Stage 2 with the same genId).
    if (text.count("sending manually cannot be followed by a scripted Stage 2 fetch") < 2
            or text.count("手动发送后无法用脚本自动取图") < 2
            or text.count("baselineReady: true") < 2 or text.count("baselineReady: false") < 2):
        raise AssertionError("B10: both languages must distinguish baselineReady:false type (manual/new round) from baselineReady:true type (manual send then Stage 2)")
    for term in ("send_button_missing", "upload_restore", "runner_pending", "promptWritten", "too_large", "50 MiB", "ambiguous_replies", "attribution_unverified", "cleanupFailed", "JS_DIALOG"):
        if text.count(term) < 2:
            raise AssertionError(f"new contract term missing from the EN/ZH docs: {term} ({text.count(term)})")
    for stale in ("fallback_blocked", "explicit_tab_not_in_group", "refreshPreClickStable", "saveBaseline", "sendTargetTagPending", "data-gemini-gen-token"):
        if stale in text:
            raise AssertionError(f"stale mechanism wording remains in docs: {stale}")
    # English guide stays English (CJK only inside the image alt), and both languages state the SAME report.json contract
    # (fixed images/cover.jpg, never the actual relative path) and run transform.py with <interpreter>.
    cjk = "[" + chr(0x4E00) + "-" + chr(0x9FFF) + "]"
    en_lines, in_en = [], False
    for l in lines:
        if l.startswith("## English guide"):
            in_en = True
            continue
        if in_en and l.startswith("## ") and re.search(cjk, l):
            break
        if in_en:
            en_lines.append(l)
    if not en_lines:
        raise AssertionError("could not locate the English guide section")
    stray = [l[:120] for l in en_lines if re.search(cjk, re.sub("\"[^\"]*\"", "", re.sub("`[^`]*`", "", l)).replace("![封面：<summary>]", ""))]
    if stray:
        raise AssertionError(f"the English guide must not contain Chinese prose outside code spans: {stray}")
    cover_items = [l for l in lines if l.startswith("   - The transform script belongs to a separate skill") or "转换脚本属于另一个独立的 `wechat-publish` 技能" in l]
    if len(cover_items) != 2 or any("`images/cover.jpg`" not in l or "<interpreter> ~/.agents/skills/wechat-publish/scripts/transform.py" not in l for l in cover_items):
        raise AssertionError(f"both languages must document the fixed report.json cover value and run transform.py with <interpreter>: {[l[:160] for l in cover_items]}")
    if "python3 ~/.agents/skills/wechat-publish/scripts/transform.py" in text or "equals the actual relative path" in text or "等于实际相对路径" in text:
        raise AssertionError("transform.py must run with <interpreter> and the report.json cover is the fixed images/cover.jpg in both languages")
    repo = skill_dir.parents[1]
    readme = {}
    for name in ("README.md", "README.en.md"):
        rd = (repo / name).read_text(encoding="utf-8")
        prompt = [l for l in rd.split(chr(10)) if "import PIL" in l and "mcode-browser" in l]
        if len(prompt) != 1 or "-I -c" not in prompt[0] or ("任意目录" not in prompt[0] and "any directory" not in prompt[0]):
            raise AssertionError(f"{name}: the one-line self-check prompt must use python -I from any directory (no cd to a trusted temp dir): {prompt}")
        if re.search(r"python3? -c .import PIL.", rd):
            raise AssertionError(f"{name}: no self-check may run python -c with import PIL without -I")
        if "python3 -I -m pip install Pillow" not in rd:
            raise AssertionError(f"{name}: the Pillow install command must use python3 -I -m pip install Pillow")
        if "cd /tmp" in rd or "可信目录" in rd and "不需要" not in rd:
            raise AssertionError(f"{name}: the README must not tell readers to cd to /tmp or treat a temp directory as trusted")
        calls = re.findall(r"tab_close\({[^}]*}\)", rd)
        if not calls or any("browser" not in c for c in calls):
            raise AssertionError(f"{name}: every tab_close example must carry browser (#19): {calls}")
        if re.search(r"group_(?:done|status|open)\(", rd):
            raise AssertionError(f"{name}: must not document any group tool invocation")
        readme[name] = len(calls)
    pj_text = (repo / ".minimax-plugin" / "plugin.json").read_text(encoding="utf-8")
    pj_obj = json.loads(pj_text)
    current_version = pj_obj["version"]
    for name in ("README.md", "README.en.md"):
        rd = (repo / name).read_text(encoding="utf-8")
        if "clone -b us" not in rd or "/tree/us" not in rd:
            raise AssertionError(f"{name}: install steps must point at the us branch (the default main branch is the old v1.2.7 package)")
        if "局部改图脚本" in rd or "local-edit script template" in rd:
            raise AssertionError(f"{name}: must not claim a separate local-edit script template (local edit is merged into Stage 1)")
        if "或位于模型回复容器内" in rd or "or sits inside a model-response container" in rd:
            raise AssertionError(f"{name}: Stage 2 candidates must be inside a new model-response container; alt alone is never sufficient")
        if (name == "README.md" and "默认不上传" not in rd) or (name == "README.en.md" and "does not upload by default" not in rd):
            raise AssertionError(f"{name}: privacy section must state the temporary-upload path is off by default and needs explicit consent")
        if (name == "README.md" and "装完核对分支" not in rd) or (name == "README.en.md" and "Verify the branch after installing" not in rd) or f"`{current_version}`" not in rd or "`1.2.7`" not in rd:
            raise AssertionError(f"{name}: install steps must tell the reader how to verify the us branch after installing (README must name the current plugin.json version {current_version} and the old main version 1.2.7)")
        if "snapshotCleanupFailed" not in rd:
            raise AssertionError(f"{name}: keep snapshotCleanupFailed wording")
        if "serialGroupConfirmed" in rd or "serial_confirm_required" in rd or "keptGroupIds" in rd:
            raise AssertionError(f"{name}: the removed shared-group/serial-gate wording must be gone")
        if "tab_required" not in rd or "tabId" not in rd:
            raise AssertionError(f"{name}: document the mandatory tabId and the tab_required stage")
    if "本改图脚本" in text:
        raise AssertionError("stale 'separate edit script' wording remains in SKILL.md")
    if "stage: \"validate\"` before any browser call" not in text or "缺少 `tabId`／`genId` 在任何浏览器调用之前返回" not in text:
        raise AssertionError("Stage 2 validate/origin/baseline stage names must be documented in both languages")
    if "reference-image edits" not in pj_text:
        raise AssertionError("plugin.json description must mention reference-image edits")
    if "never opens tabs" not in pj_text or "tab_required" not in pj_text or "caller-supplied tabId" not in pj_text:
        raise AssertionError("plugin.json description must state the explicit caller-supplied tabId contract (never opens tabs; missing/invalid tabId returns tab_required)")
    # v1.2.20 W4 (#30 + batches W1/W2a/W2b/W3): tab_busy is split into two documented forms, every new stage/code/field/input
    # appears in both reference catalogs, and the SKILL guide documents the loader trust model (strict paths + SHA-256
    # binding + optional install-root check + structured load_failed) including its known limitation in both languages.
    sk_md = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    en_ref = (skill_dir / "references" / "return-values.en.md").read_text(encoding="utf-8")
    zh_ref = (skill_dir / "references" / "return-values.zh.md").read_text(encoding="utf-8")
    # v1.2.20 r3 (B/D): the loader-trust paragraph states the authentication source (embedded six-script SHA-256),
    # that skillLocation is only for locating, that the frontmatter name check is name-consistency only, the realpath
    # binding with skill_dir_unresolved, and that there is no root whitelist; the dead install-root wording is gone.
    zh_trust_lines = [ln for ln in zh_ref.splitlines() if ln.startswith("共享加载块在")]
    if len(zh_trust_lines) != 1:
        raise AssertionError(f"P2-3: Chinese return-values must carry exactly one loader-trust paragraph, found {len(zh_trust_lines)}")
    zh_trust = zh_trust_lines[0]
    if "宿主渲染了宿主渲染了" in zh_trust or "absolute" in zh_trust or "宿主渲染了 absolute" in zh_trust:
        raise AssertionError("P2-3: Chinese return-values loader-trust wording must not duplicate '宿主渲染了' or mix in 'absolute'")
    if "**已知局限：**" not in zh_trust or "不等同" not in zh_trust:
        raise AssertionError("P2-3: Chinese return-values must keep the known-limitation paragraph")
    for needle in ("认证来源", "只用于定位", "不是认证来源", "仅是一致性检查", "skill_dir_unresolved", "`skillDir`", "realpath", "不做根白名单"):
        if needle not in zh_trust:
            raise AssertionError(f"r3 B/D: Chinese return-values loader-trust paragraph missing {needle!r}")
    for needle in ("authentication source", "only to locate", "not an authentication source", "name-consistency check", "skill_dir_unresolved", "`skillDir`", "realpath", "No root whitelist", "maxWaitMs", "280000", "not equivalent"):
        if needle not in en_ref:
            raise AssertionError(f"r3 B/D: English return-values missing trust-model/realpath wording {needle!r}")
    for label, txt in (("SKILL.md", sk_md), ("return-values.en.md", en_ref), ("return-values.zh.md", zh_ref)):
        for bad in ("__hintOk", "安装根", "install-root", "install root"):
            if bad in txt:
                raise AssertionError(f"r3 B: {label} must not carry the removed install-root check wording {bad!r}")
    w4_ref_terms = [
        "`load_failed`", "`script_read_failed`", "`script_incomplete`", "`script_integrity`", "`skill_name_mismatch`",
        "`upload_restore_pending`", "`snapshot_changed`", "`foreign_handle`", "`restore_pending`", "`extraAttachments`",
        "`about:blank`", "`origin`", "`conversation_switched`", "`resumeInit`", "`resume_unverified`", "`resume_invalid`",
        "`task_query_unavailable`", "`task_query_failed`", "`resume_cleanup_failed`", "`resumeHint`", "`partial`",
        "`residual`", "`residualTemp`", "`out_plan.json`", "`--journal`", "`domRestoreFailed`", "`promptWritten`",
        "`baselineReady`", "`genId`", "SHA-256", "localhost", "`skill_dir_unresolved`", "`skillDir`", "realpath", "maxWaitMs", "280000",
    ]
    for label, ref_text in (("en", en_ref), ("zh", zh_ref)):
        missing_terms = [t for t in w4_ref_terms if t not in ref_text]
        if missing_terms:
            raise AssertionError(f"W4: {label} return-values reference is missing terms: {missing_terms}")
    if "`tab_busy` (before any write or upload)" not in en_ref or "`tab_busy` (before the send)" not in en_ref:
        raise AssertionError("W4 #30: English return-values must split tab_busy into the pre-write/upload form and the pre-send form")
    if "`tab_busy`（写入前／上传前）" not in zh_ref or "`tab_busy`（发送前）" not in zh_ref:
        raise AssertionError("W4 #30: Chinese return-values must split tab_busy into 写入前/上传前 and 发送前 forms")
    if any(k not in en_ref for k in ("promptWritten: true", "referenceAttached: true", "baselineReady: true")) or any(k not in zh_ref for k in ("promptWritten: true", "referenceAttached: true", "baselineReady: true")):
        raise AssertionError("W4 #30: both tab_busy forms must carry promptWritten/referenceAttached/baselineReady/genId guidance")
    if sk_md.count("SHA-256") < 2 or sk_md.count("load_failed") < 2 or sk_md.count("script_integrity") < 2:
        raise AssertionError(f"W4 loader trust docs: both SKILL.md languages must document SHA-256 binding, load_failed and script_integrity: sha={sk_md.count('SHA-256')} lf={sk_md.count('load_failed')} si={sk_md.count('script_integrity')}")
    if any(k not in sk_md for k in ("localhost", "about:blank", "conversation_switched", "resumeInit", "resume_unverified", "resume_cleanup_failed", "out_plan.json", "partial", "residualTemp", "不等同",
                                     "认证来源", "只用于定位", "不是认证来源", "仅是一致性检查", "skill_dir_unresolved", "skillDir", "realpath", "不做根白名单", "maxWaitMs", "280000",
                                     "authentication source", "only to locate", "not an authentication source", "name-consistency check", "No root whitelist")):
        raise AssertionError("r3 B/D: SKILL.md must document the trust model, realpath binding, no root whitelist, maxWaitMs and the existing contracts in both languages")
    if "not equivalent" not in sk_md:
        raise AssertionError("W4: the English loader trust section must state the known limitation (not equivalent to the host trusted install-location binding)")
    for phrase in ("**信任模型**：认证来源是宿主加载的 SKILL.md 正文里内嵌的六个脚本 SHA-256",
                   "the authentication source is the six script SHA-256 digests embedded in the SKILL.md text the host loaded",
                   "**只用于定位**，**不是认证来源**", "is used **only to locate** the skill directory and is **not an authentication source**"):
        if phrase not in sk_md:
            raise AssertionError(f"r3 B/D: SKILL.md must state the trust model phrase {phrase!r} in both languages")
    for nm in ("README.md", "README.en.md"):
        rd = (repo / nm).read_text(encoding="utf-8")
        need = ("认证来源", "不是认证来源", "只用于定位", "仅是一致性检查", "skill_dir_unresolved", "skillDir", "realpath", "不做根白名单", "maxWaitMs", "280000") if nm == "README.md" else ("authentication source", "not an authentication source", "only to locate", "name-consistency check", "skill_dir_unresolved", "skillDir", "realpath", "No root whitelist", "maxWaitMs", "280000")
        missing = [k for k in need if k not in rd]
        if missing:
            raise AssertionError(f"r3 B/D: {nm} must document the trust model, realpath binding, no root whitelist and maxWaitMs: missing {missing}")
        for bad in ("__hintOk", "安装根", "install-root", "install root"):
            if bad in rd:
                raise AssertionError(f"r3 B: {nm} must not carry the removed install-root check wording {bad!r}")
    # v1.2.20 r4 (R4-1 / R4-5): URI-form and absolute-filesystem-path rejection rules are distinct and accurate, and
    # the realpath wording no longer promises booleans-only. The old blanket wording must be gone from all five docs.
    r4_zh_path = "**URI 形式**会拒绝 query/fragment、无法解码的百分号、解码后出现的 `..` 段（含 `%2e%2e`）、控制字符/NUL、单斜杠 `file:/` 形式以及非绝对结果；**绝对文件系统路径**只拒绝控制字符/NUL、非绝对路径（如相对路径）以及**字面** `..` 段——字面 `%2e%2e` 目录名、`?`、`#`、`%ZZ` 在文件系统路径中是合法文件名字符、不构成穿越，按字面处理且**不拒绝**"
    r4_en_path = "**URI form** refuses query/fragment, undecodable percent-encoding, `..` segments that appear after decoding (including `%2e%2e`), control characters/NUL, a bare `file:/` form and a non-absolute result; an **absolute filesystem path** only refuses control characters/NUL, non-absolute paths (such as relative paths) and **literal** `..` segments — a literal `%2e%2e` directory name, `?`, `#` and `%ZZ` are valid filename characters in a filesystem path, do not constitute traversal, are treated literally and are **not refused**"
    r4_zh_probe = "探测内部使用规范化路径，不把它返回给调用方，也不出现在任何错误文案中"
    r4_en_probe = "the probe uses the normalized path internally; it is never returned to the caller and never appears in any error text"
    r4_readmes = {nm: (repo / nm).read_text(encoding="utf-8") for nm in ("README.md", "README.en.md")}
    for label, txt in (("SKILL.md", sk_md), ("return-values.zh.md", zh_ref), ("README.md", r4_readmes["README.md"])):
        for needle, why in ((r4_zh_path, "accurate URI-vs-filesystem path rule"), (r4_zh_probe, "accurate realpath wording")):
            if needle not in txt:
                raise AssertionError(f"r4 R4-1/R4-5: {label} must carry the {why}: missing {needle[:80]!r}")
    for label, txt in (("SKILL.md", sk_md), ("return-values.en.md", en_ref), ("README.en.md", r4_readmes["README.en.md"])):
        for needle, why in ((r4_en_path, "accurate URI-vs-filesystem path rule"), (r4_en_probe, "accurate realpath wording")):
            if needle not in txt:
                raise AssertionError(f"r4 R4-1/R4-5: {label} must carry the {why}: missing {needle[:80]!r}")
    for label, txt in (("SKILL.md", sk_md), ("return-values.zh.md", zh_ref), ("return-values.en.md", en_ref), ("README.md", r4_readmes["README.md"]), ("README.en.md", r4_readmes["README.en.md"])):
        for bad in ("一律拒绝", "一律拒絕", "仅布尔", "booleans only", "绝不回显路径", "the path is never echoed", "规范化前后是否一致", "whether the normalized path changed"):
            if bad in txt:
                raise AssertionError(f"r4 R4-1/R4-4/R4-5: {label} must not carry the old inaccurate wording {bad!r}")
    # v1.2.20 r5 (P2-L2): five docs carry the two path-rule boundary notes: a leading "//" (UNC form) is rejected (only
    # single-slash POSIX absolute paths or Windows drive paths are accepted), and the URI-form query/fragment check runs
    # BEFORE percent-decoding, so %3F/%23 decode to literal ?/# filename characters (treated literally and allowed).
    r5_zh_boundary = "（边界补充：前导 `//`（UNC 形式，如 `//server/share/…`）不被接受，仅接受单斜杠开头的 POSIX 绝对路径或 Windows 盘符；URI 形式的 query/fragment 检查在**百分号解码之前**执行，因此 `%3F`／`%23` 解码后是字面 `?`／`#` 字符，按字面处理并放行）"
    r5_en_boundary = "(Boundary note: a leading `//` (UNC form, such as `//server/share/...`) is not accepted — only single-slash POSIX absolute paths or Windows drive paths are; the URI-form query/fragment check runs **before** percent-decoding, so `%3F` / `%23` decode to literal `?` / `#` characters, which are treated literally and allowed)"
    for label, txt in (("SKILL.md", sk_md), ("return-values.zh.md", zh_ref), ("README.md", r4_readmes["README.md"])):
        if r5_zh_boundary not in txt:
            raise AssertionError(f"r5 R5-2: {label} must document the leading // (UNC) rejection and the pre-decoding URI query/fragment check (%3F/%23 decoded to literal ?/# allowed): missing {r5_zh_boundary[:70]!r}")
    for label, txt in (("SKILL.md", sk_md), ("return-values.en.md", en_ref), ("README.en.md", r4_readmes["README.en.md"])):
        if r5_en_boundary not in txt:
            raise AssertionError(f"r5 R5-2: {label} must document the leading // (UNC) rejection and the pre-decoding URI query/fragment check (%3F/%23 decoded to literal ?/# allowed): missing {r5_en_boundary[:70]!r}")
    r5_loader_js = re.findall(r"```js\n(.*?)\n```", sk_md, re.S)[0]
    for needle in ('leading "//" (UNC form) is not accepted', "before percent-decoding", "%3F/%23"):
        if needle not in r5_loader_js:
            raise AssertionError(f"r5 R5-2: the SKILL.md loader block comment must document the path-rule boundaries ({needle!r})")
    return {"visualCheckReadsResultFilesOnly": True, "tabRequiredDocumentedBothLanguages": True, "editStagesDocumentedInBothLanguages": stages, "editReferenceAttachedDocumented": True, "typeFailureDocsNewContract": True, "englishGuideHasNoChineseProse": True, "coverStepParityBothLanguages": True, "readmeSelfCheckUsesIsolatedEntry": True, "readmeCleanupExamplesCarryBrowser": readme, "tabBusySplitDocumentedBothLanguages": True, "w4DocsCoverNewContracts": True, "loaderTrustDocsBothLanguages": True}
def run_runner_platform_compat_check(skill_dir: Path, tmp: Path) -> dict:
    """Windows-like platform capability checks: os.fchmod missing must not break --init/--run/--cleanup, and a failing
    fchmod must close the open descriptor and clean up the temp state/dir before returning exit 4."""
    import base64 as _b64
    runner = skill_dir / "scripts" / "stage3_runner.py"
    ws = tmp / "win_compat_ws"
    ws.mkdir()
    probe_tmp = tmp / "win_compat_tmp"
    probe_tmp.mkdir()
    state_rel = ".__gemini_cover_run_wincompat.state.json"
    wrapper = tmp / "no_fchmod_wrapper.py"
    wrapper.write_text(
        "import os,sys,runpy\n"
        "if hasattr(os,'fchmod'): delattr(os,'fchmod')\n"
        "sys.argv = sys.argv[1:]\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')\n",
        encoding="utf-8",
    )
    env = dict(os.environ, TMPDIR=str(probe_tmp))
    env.pop("PYTHONPATH", None)
    def run_w(*args):
        return subprocess.run([sys.executable, "-I", str(wrapper), str(runner)] + list(args), cwd=str(ws), env=env, capture_output=True, text=True)
    init_p = run_w("--init", state_rel)
    if init_p.returncode != 0:
        raise AssertionError(f"#5/#8: --init without os.fchmod (Windows) must succeed: rc={init_p.returncode} err={init_p.stderr}")
    init_obj = None
    for ln in init_p.stdout.splitlines():
        if ln.strip().startswith("{"):
            try:
                init_obj = json.loads(ln)
            except Exception:
                pass
    if not init_obj or init_obj.get("ok") is not True or not init_obj.get("tmpDir") or not init_obj.get("tmpB64"):
        raise AssertionError(f"#5/#8: --init without os.fchmod must return the normal JSON receipt: {init_p.stdout!r}")
    tmp_dir = Path(init_obj["tmpDir"])
    tmp_b64 = Path(init_obj["tmpB64"])
    state_path = ws / state_rel
    if not state_path.is_file() or not tmp_dir.is_dir() or not tmp_b64.parent.samefile(tmp_dir):
        raise AssertionError("#5/#8: --init without os.fchmod must create the state file and private dir")
    if os.name == "posix":
        if stat.S_IMODE(state_path.stat().st_mode) != 0o600 or stat.S_IMODE(tmp_dir.stat().st_mode) != 0o700:
            raise AssertionError(f"#5/#8: private permissions must stay 0600/0700 without fchmod: state={oct(state_path.stat().st_mode)} dir={oct(tmp_dir.stat().st_mode)}")
    tmp_b64.write_text("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", encoding="utf-8")
    out_dir = tmp / "win_compat_out"
    cfg_path = tmp_dir / "run_config.json"
    cfg_path.write_text(json.dumps({"tmpB64": str(tmp_b64), "tmpDir": str(tmp_dir), "outDir": str(out_dir), "mode": "raw", "prefix": "cover", "overwrite": False}), encoding="utf-8")
    exp_hex = str(tmp_dir).encode("utf-8").hex()
    run_p = run_w("--run", str(cfg_path), state_rel, "--init-dir=" + exp_hex)
    if run_p.returncode != 0:
        raise AssertionError(f"#5/#8: --run without os.fchmod must still save the output: rc={run_p.returncode} out={run_p.stdout[-400:]!r} err={run_p.stderr[-400:]!r}")
    if not (out_dir / "cover.png").is_file() or (out_dir / "cover.png").stat().st_size <= 0:
        raise AssertionError("#5/#8: --run without os.fchmod must write cover.png")
    if state_path.exists() or tmp_dir.exists():
        raise AssertionError("#5/#8: --run without os.fchmod must clean state and private dir")
    init2 = run_w("--init", state_rel)
    obj2 = None
    for ln in init2.stdout.splitlines():
        if ln.strip().startswith("{"):
            try:
                obj2 = json.loads(ln)
            except Exception:
                pass
    if init2.returncode != 0 or not obj2 or not obj2.get("tmpDir"):
        raise AssertionError(f"#5/#8: second --init without os.fchmod must succeed: {init2.stdout!r} {init2.stderr!r}")
    tmp_dir2 = Path(obj2["tmpDir"])
    clean_p = run_w("--cleanup", state_rel, "--init-dir=" + str(tmp_dir2).encode("utf-8").hex())
    if clean_p.returncode != 0 or state_path.exists() or tmp_dir2.exists():
        raise AssertionError(f"#5/#8: --cleanup without os.fchmod must succeed and remove state/dir: rc={clean_p.returncode} err={clean_p.stderr!r}")
    # fchmod raising: the runner must close the descriptor, remove its temp state/private dir and return 4.
    ws2 = tmp / "win_fchmod_fail_ws"
    ws2.mkdir()
    probe_tmp2 = tmp / "win_fchmod_fail_tmp"
    probe_tmp2.mkdir()
    state_rel2 = ".__gemini_cover_run_fchmodfail.state.json"
    wrapper2 = tmp / "fchmod_fail_wrapper.py"
    wrapper2.write_text(
        "import json,os,sys,runpy,tempfile,shutil\n"
        "orig_mk = tempfile.mkstemp; mkfds = []\n"
        "def mk(*a, **k):\n"
        "    fd, pth = orig_mk(*a, **k); mkfds.append(fd); return fd, pth\n"
        "tempfile.mkstemp = mk\n"
        "orig_close = os.close; closed = []\n"
        "def cl(fd):\n"
        "    closed.append(fd); return orig_close(fd)\n"
        "os.close = cl\n"
        "def bad(fd, mode): raise OSError('simulated fchmod failure')\n"
        "os.fchmod = bad\n"
        "code = 0\n"
        "try:\n"
        "    sys.argv = sys.argv[1:]\n"
        "    runpy.run_path(sys.argv[0], run_name='__main__')\n"
        "except SystemExit as e:\n"
        "    code = e.code if isinstance(e.code, int) else 1\n"
        "print('FCHMOD_RESULT ' + json.dumps({'mkfds': mkfds, 'closed': closed, 'code': code}))\n"
        "sys.exit(code)\n",
        encoding="utf-8",
    )
    env2 = dict(os.environ, TMPDIR=str(probe_tmp2))
    env2.pop("PYTHONPATH", None)
    fail_p = subprocess.run([sys.executable, "-I", str(wrapper2), str(runner), "--init", state_rel2], cwd=str(ws2), env=env2, capture_output=True, text=True)
    lines = [l for l in fail_p.stdout.splitlines() if l.startswith("FCHMOD_RESULT ")]
    if fail_p.returncode != 4 or not lines:
        raise AssertionError(f"#5/#8: a failing os.fchmod must return exit 4 with the probe summary: rc={fail_p.returncode} out={fail_p.stdout!r} err={fail_p.stderr!r}")
    fres = json.loads(lines[-1][len("FCHMOD_RESULT "):])
    if fres.get("code") != 4 or not fres.get("mkfds") or fres["mkfds"][0] not in fres.get("closed", []):
        raise AssertionError(f"#5/#8: a failing os.fchmod must close the opened descriptor: {fres}")
    if (ws2 / state_rel2).exists() or any(x.name.startswith("gemini_cover_") for x in probe_tmp2.iterdir()):
        raise AssertionError("#5/#8: a failing os.fchmod must remove the temp state file and private dir")
    return {"windowsNoFchmodInitRunCleanup": True, "fchmodFailureClosesFdAndCleans": True}


def run_runner_decode_timeout_check(skill_dir: Path, tmp: Path) -> dict:
    """The decode subprocess is bounded to 240 s: on timeout the runner sends SIGTERM, waits DECODE_GRACE_SECONDS and
    kills a child that ignored SIGTERM, then reads the output plan journal (still inside the private dir) and prints
    ONE JSON line {"ok": false, "error": "decode timed out after 240s", "partial": ..., "files": [...], "residual": [...]}
    and exits 7; its finally block still removes the state file, config and private temp directory. Exercised by a
    wrapper that replaces subprocess.Popen so the test stays fast."""
    runner = skill_dir / "scripts" / "stage3_runner.py"
    ws = tmp / "decode_timeout_ws"
    ws.mkdir()
    probe_tmp = tmp / "decode_timeout_tmp"
    probe_tmp.mkdir()
    state_rel = ".__gemini_cover_run_timeout.state.json"
    env = dict(os.environ, TMPDIR=str(probe_tmp))
    env.pop("PYTHONPATH", None)
    init_p = subprocess.run([sys.executable, "-I", str(runner), "--init", state_rel], cwd=str(ws), env=env, capture_output=True, text=True)
    if init_p.returncode != 0:
        raise AssertionError(f"decode-timeout probe: --init failed: {init_p.returncode} {init_p.stderr!r}")
    init_obj = None
    for ln in init_p.stdout.splitlines():
        if ln.strip().startswith("{"):
            try:
                init_obj = json.loads(ln)
            except Exception:
                pass
    if not init_obj or init_obj.get("ok") is not True or not init_obj.get("tmpDir"):
        raise AssertionError(f"decode-timeout probe: --init did not return a JSON receipt: {init_p.stdout!r}")
    tmp_dir = Path(init_obj["tmpDir"])
    tmp_b64 = Path(init_obj["tmpB64"])
    tmp_b64.write_text("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", encoding="utf-8")
    out_dir = tmp / "decode_timeout_out"
    cfg_path = tmp_dir / "run_config.json"
    cfg_path.write_text(json.dumps({"tmpB64": str(tmp_b64), "tmpDir": str(tmp_dir), "outDir": str(out_dir), "mode": "raw", "prefix": "cover", "overwrite": False}), encoding="utf-8")
    wrapper = tmp / "decode_timeout_wrapper.py"
    wrapper.write_text(
        "import json, subprocess, sys, runpy\n"
        "procs = []\n"
        "class FakeProc:\n"
        "    def __init__(self, argv, **kw):\n"
        "        self.argv = argv\n"
        "        self.timeouts = []\n"
        "        self.terminated = False\n"
        "        self.killed = False\n"
        "        procs.append(self)\n"
        "    def __enter__(self):\n"
        "        return self\n"
        "    def __exit__(self, *a):\n"
        "        return False\n"
        "    def wait(self, timeout=None):\n"
        "        self.returncode = -9\n"
        "        return -9\n"
        "    def communicate(self, input=None, timeout=None):\n"
        "        self.timeouts.append(timeout)\n"
        "        if not self.terminated or not self.killed:\n"
        "            raise subprocess.TimeoutExpired(self.argv, timeout if timeout is not None else 0)\n"
        "        return (b'', b'')\n"
        "    def terminate(self):\n"
        "        self.terminated = True\n"
        "    def kill(self):\n"
        "        self.killed = True\n"
        "def fake_popen(argv, **kw):\n"
        "    return FakeProc(argv, **kw)\n"
        "subprocess.Popen = fake_popen\n"
        "sys.argv = sys.argv[1:]\n"
        "try:\n"
        "    runpy.run_path(sys.argv[0], run_name='__main__')\n"
        "except SystemExit:\n"
        "    sys.stderr.write('POPEN_PROBE ' + json.dumps({'calls': [{'timeouts': p.timeouts, 'terminated': p.terminated, 'killed': p.killed} for p in procs]}) + '\\n')\n"
        "    raise\n",
        encoding="utf-8",
    )
    exp_hex = str(tmp_dir).encode("utf-8").hex()
    run_p = subprocess.run([sys.executable, str(wrapper), str(runner), "--run", str(cfg_path), state_rel, "--init-dir=" + exp_hex], cwd=str(ws), env=env, capture_output=True, text=True, timeout=60)
    if run_p.returncode != 7:
        raise AssertionError(f"decode timeout must exit 7: rc={run_p.returncode} stdout={run_p.stdout!r} stderr={run_p.stderr!r}")
    receipts = []
    for ln in run_p.stdout.splitlines():
        if ln.strip().startswith("{"):
            try:
                receipts.append(json.loads(ln))
            except Exception:
                pass
    if len(receipts) != 1:
        raise AssertionError(f"decode timeout must print exactly one JSON line: {run_p.stdout!r}")
    timeout_receipt = receipts[0]
    if timeout_receipt.get("ok") is not False or timeout_receipt.get("error") != "decode timed out after 240s":
        raise AssertionError(f"decode timeout must keep {{'ok': false, 'error': 'decode timed out after 240s'}}: {timeout_receipt}")
    if not isinstance(timeout_receipt.get("partial"), bool) or not isinstance(timeout_receipt.get("files"), list) or not isinstance(timeout_receipt.get("residual"), list):
        raise AssertionError(f"decode timeout receipt must add typed partial/files/residual fields: {timeout_receipt}")
    if timeout_receipt["partial"] is not False or timeout_receipt["files"] != [] or not timeout_receipt["residual"]:
        raise AssertionError(f"decode timeout without a journal must report partial=false/files=[] and a residual explaining the missing journal: {timeout_receipt}")
    probe_lines = [ln for ln in (run_p.stderr or "").splitlines() if ln.startswith("POPEN_PROBE ")]
    if len(probe_lines) != 1:
        raise AssertionError(f"decode timeout probe failed (runner did not use subprocess.Popen): {run_p.stderr!r}")
    probe = json.loads(probe_lines[0][len("POPEN_PROBE "):])
    calls = probe.get("calls") or []
    if len(calls) != 1 or calls[0]["timeouts"] != [240, 10, None] or not calls[0]["terminated"] or not calls[0]["killed"]:
        raise AssertionError(f"decode timeout must Popen, communicate(timeout=240), SIGTERM, wait 10s, kill, reap: {probe}")
    if (ws / state_rel).exists() or tmp_dir.exists() or cfg_path.exists() or (out_dir.exists() and any(out_dir.iterdir())):
        raise AssertionError(f"decode timeout must still clean state/config/private dir and write no output: state={(ws / state_rel).exists()} dir={tmp_dir.exists()} out={out_dir.exists()}")
    return {"decodeTimeoutExit": 7, "decodeTimeoutJsonLine": True, "decodeTimeoutCleansUp": True, "decodeTimeoutSeconds": 240, "decodeTimeoutReceiptExtended": True, "decodeTimeoutSigtermThenKill": True}


SKILL_LOADER_HARNESS = r'''
const fs = require("fs");
(async () => {
  const cfg = JSON.parse(process.env.REG_CASES);
  const AsyncFn = Object.getPrototypeOf(async function () {}).constructor;
  const BROWSER_OPS = ["group_status", "tab_open", "goto", "evaluate", "snapshot", "attach_files", "click", "tab_close", "group_done"];
  const out = {};
  for (const tc of cfg) {
    const reads = [];
    const readsDetailed = [];
    const bashCmds = [];
    const browserCalls = [];
    const tools = {
      read: async (args) => {
        const p = args && args.path;
        const off = args && typeof args.offset === "number" ? args.offset : 0;
        reads.push(p);
        readsDetailed.push({ path: p, offset: (args && typeof args.offset === "number") ? args.offset : null, limit: (args && typeof args.limit === "number") ? args.limit : null });
        let rp = p;
        if (tc.pathMap && typeof p === "string") {
          for (const k of Object.keys(tc.pathMap)) {
            if (p === k) { rp = tc.pathMap[k]; break; }
            if (p.startsWith(k + "/") || p.startsWith(k + "\\")) { rp = tc.pathMap[k] + p.slice(k.length).replace(/\\/g, "/"); break; }
          }
        }
        if (!fs.existsSync(rp)) return { isError: true, output: "no such file", data: {} };
        const c = fs.readFileSync(rp, "utf8");
        if (tc.paginateScripts && /[\\/]scripts[\\/]/.test(p)) {
          if (tc.badPagination === "unknown") {
            return { status: "unverified", isError: false, data: { kind: "text", content: c.slice(off, off + (tc.pageSize || 100)) }, truncation: { truncated: "unknown" } };
          }
          if (tc.badPagination === "loop") {
            return { status: "partial", isError: false, data: { kind: "text", content: c.charAt(off) || "x" }, truncation: { truncated: true, nextOffset: off } };
          }
          if (tc.badPagination === "missing") {
            return { status: "partial", isError: false, data: { kind: "text", content: c.slice(off, off + (tc.pageSize || 100)) }, truncation: { truncated: true } };
          }
          const size = tc.pageSize || 100;
          const end = Math.min(c.length, off + size);
          return { status: end < c.length ? "partial" : "complete", isError: false, data: { kind: "text", content: c.slice(off, end) }, truncation: end < c.length ? { truncated: true, nextOffset: end } : { truncated: false } };
        }
        return { status: "complete", isError: false, data: { kind: "text", content: c }, truncation: { truncated: false } };
      },
    };
    if (Object.prototype.hasOwnProperty.call(tc, "bashExpectDir")) {
      const expectArg = " " + JSON.stringify(tc.bashExpectDir) + " " + JSON.stringify(tc.expectedSkillDir);
      tools.bash = async ({ command }) => {
        bashCmds.push(String(command));
        if (!String(command).endsWith(expectArg)) {
          return { isError: false, output: JSON.stringify({ ok: false, reason: "registry_unreadable", activeDataDir: "wrong-hint", registryPath: "wrong-hint/mcp-runtime-names.json" }) + "\n", data: { exitCode: 0 } };
        }
        return { isError: false, output: JSON.stringify({ ok: true, reason: "ok", activeDataDir: tc.bashExpectDir, registryPath: tc.bashExpectDir + "/mcp-runtime-names.json", segments: ["mcode-browser"], skillDirOk: true, skillDirReal: tc.expectedSkillDir, skillDirIsDir: true }) + "\n", data: { exitCode: 0 } };
      };
    }
    if (tc.browserPrefix) {
      for (const op of BROWSER_OPS) {
        tools[tc.browserPrefix + op] = async () => {
          browserCalls.push(tc.browserPrefix + op);
          return { isError: true, output: "user declined browser action" };
        };
      }
    }
    let res = null, err = null;
    try {
      const fn = new AsyncFn("inputs", "tools", tc.src);
      res = await fn(tc.inputs || {}, tools);
    } catch (e) { err = String((e && e.message) || e); }
    out[tc.name] = { res, err, reads, readsDetailed, bashCmds, browserCalls };
  }
  console.log(JSON.stringify(out));
})();
'''

def run_skill_loader_check(skill_dir: Path, tmp: Path) -> dict:
    """SKILL.md carries ONE shared loader block (STAGE 1/2/3) that never raises. Executed against the real installed
    scripts it strictly parses inputs.skillLocation (absolute paths and file:// / files:// URIs with an empty or
    localhost host; relative paths, other hosts, "..", control chars, query/fragment and undecodable percent-encoding
    are refused at stage "validate" before any tools.read), verifies <dir>/SKILL.md frontmatter (load_failed /
    skill_name_mismatch), reads all six installed scripts with tools.read pagination (truncation.truncated /
    nextOffset, max 50 pages) and binds each of them to its embedded SHA-256 (CRLF normalised to LF, UTF-8 bytes)
    before {{DATA_DIR}} substitution or execution (mismatch -> load_failed / script_integrity, never AsyncFunction),
    has no install-root check (trust model only: the embedded hashes are the authentication source), substitutes the
    complete {{DATA_DIR}} placeholder in common.js with the value captured by its own probe, passes the resolved skill
    directory to the stages as inputs.skillDir, overwrites inputs.runnerPath with __skillDir/scripts/stage3_runner.py
    for STAGE 3, and runs the stage. Every failure is a structured return carrying promptWritten:false,
    referenceAttached:false, previewOk:null, baselineReady:false, pending:false and transient:false."""
    node = shutil.which("node")
    if not node:
        raise AssertionError("node is required for the SKILL loader check")
    import urllib.parse as _up
    sk = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    blocks = re.findall(r"\`\`\`js\n(.*?)\n\`\`\`", sk, re.S)
    if len(blocks) != 1:
        raise AssertionError(f"expected exactly 1 inline js loader block in SKILL.md, got {len(blocks)}")
    if sk.count("{{DATA_DIR}}") != 1:
        raise AssertionError(f"SKILL.md must carry exactly one {{{{DATA_DIR}}}} probe in the single loader block, got {sk.count('{{DATA_DIR}}')}")
    base = blocks[0]
    if len(base) > LOADER_MAX_CHARS:
        raise AssertionError(f"the loader block is too long ({len(base)} chars > {LOADER_MAX_CHARS}); raise the documented gate only with a reason, otherwise keep the stage body in scripts/")
    needle = "function __geminiDataDirProbe() { /*{{DATA_DIR}}*/ }"
    for nd in ("const STAGE = 1;", "inputs.skillLocation", "tools.read", "common.js", 'stage" + STAGE + ".js', needle,
               'Object.getPrototypeOf(async function () {})', "await __verifySkillHome();", "name must be gemini-image",
               "does not point at an installed gemini-image skill directory",
               "r.truncation", "tr.truncated !== true", "tr.truncated === false", 'r.status !== "unverified"', "tr.nextOffset", "i < 50", r"files?:\/\/",
               'STAGE === 3 ? { runnerPath: __skillDir + "/scripts/stage3_runner.py" }',
               # v1.2.20 r3: strict path parsing, embedded SHA-256 binding, structured failure returns (never raise)
               # with the fixed zero-side-effect fields, and the resolved skill directory passed to the stages.
               '__fail("validate"', '__fail("load_failed"', "script_read_failed", "script_incomplete", "script_integrity",
               "skill_name_mismatch", "__sha256Hex", "const __HASHES = ", "promptWritten: false", "referenceAttached: false",
               "previewOk: null", "baselineReady: false", "pending: false", "transient: false",
               "// [path]", "// [/path]", "// [sha256]", "// [/sha256]", "{ skillDir: __skillDir }"):
        if nd not in base:
            raise AssertionError(f"loader block missing {nd!r}")
    for gone in ("__hintOk", "__normPath", "// [root]", "// [/root]", "v2/plugin-cache/official/", "plugins/gemini-image"):
        if gone in base:
            raise AssertionError(f"loader block must not carry the removed install-root check surface {gone!r}")
    if base.count("{{DATA_DIR}}") != 1:
        raise AssertionError(f"loader block must contain exactly one {{{{DATA_DIR}}}} probe placeholder, got {base.count('{{DATA_DIR}}')}")
    for forbidden in ("const SEND_EXPR =", "const GEN_ID =", "const RAW_TAB_ID =", "await_send_confirm", "group_status", "throw new Error", "throw ("):
        if forbidden in base:
            raise AssertionError(f"loader block must not contain {forbidden!r}")

    def stage_src(i: int, rendered_sk: str | None = None) -> str:
        text = rendered_sk if rendered_sk is not None else sk
        b = re.findall(r"\`\`\`js\n(.*?)\n\`\`\`", text, re.S)[0]
        return b.replace("const STAGE = 1;", f"const STAGE = {i};")

    def check_structured(name: str, r: dict, stage: str, code: str | None) -> dict:
        res = r.get("res")
        if r.get("err") is not None or not isinstance(res, dict):
            raise AssertionError(f"{name}: loader must return a structured failure (no exception): {r}")
        for k, v in (("ok", False), ("stage", stage), ("pending", False), ("transient", False), ("terminal", True),
                     ("promptWritten", False), ("referenceAttached", False), ("previewOk", None), ("baselineReady", False)):
            if res.get(k) != v or (isinstance(v, bool) and res.get(k) is not v) or (v is None and (k not in res or res.get(k) is not None)):
                raise AssertionError(f"{name}: structured failure must carry {k}={v!r}: {res}")
        if code is not None and res.get("code") != code:
            raise AssertionError(f"{name}: expected code {code!r}, got {res.get('code')!r}: {res}")
        err = res.get("error")
        if not isinstance(err, str) or not err or "raw" not in err:
            raise AssertionError(f"{name}: structured failure must carry a fixed error (raw values withheld): {res}")
        return res

    cases = []
    stage_err = {1: "inputs.prompt is required", 2: "inputs.tabId must be a positive integer tab id", 3: "inputs.outDir is required"}
    variants = [
        ("dir", str(skill_dir)),
        ("skillmd", str(skill_dir / "SKILL.md")),
        ("filesuri", "files://" + _up.quote(str(skill_dir / "SKILL.md"), safe="/:")),
        ("fileuri", "file://" + _up.quote(str(skill_dir / "SKILL.md"), safe="/:")),
        ("fileurilocalhost", "file://localhost" + _up.quote(str(skill_dir / "SKILL.md"), safe="/:")),
    ]
    for i in (1, 2, 3):
        for tag, loc in variants:
            vin = {"skillLocation": loc}
            if i == 3:
                vin["tabId"] = 1
            cases.append({"name": f"s{i}_{tag}", "src": stage_src(i), "inputs": vin})
    cases.append({"name": "s1_missing_location", "src": stage_src(1), "inputs": {}})
    cases.append({"name": "s1_empty_location", "src": stage_src(1), "inputs": {"skillLocation": ""}})
    cases.append({"name": "s1_nonstring_location", "src": stage_src(1), "inputs": {"skillLocation": 123}})
    path_negs = [
        ("neg_relative", "relative/skill/dir"), ("neg_dot_relative", "./skill"), ("neg_dotdot_only", "../skill"),
        ("neg_posix_dotdot", "/tmp/../etc/gemini-image"), ("neg_double_slash", "//server/share/skill"),
        ("neg_file_host", "file://evil.example/tmp/skill"), ("neg_files_host", "files://localhost.evil/tmp/skill"),
        ("neg_file_dotdot", "file:///tmp/../etc"), ("neg_file_percent_dotdot", "file:///tmp/%2e%2e/etc"),
        ("neg_file_percent_dotdot_upper", "file:///tmp/%2E%2E/etc"), ("neg_file_decoded_dotdot", "file:///tmp/a%2F..%2Fetc"),
        ("neg_file_query", "file:///tmp/skill?x=1"), ("neg_file_fragment", "file:///tmp/skill#frag"),
        ("neg_file_bad_percent", "file:///tmp/%ZZ"), ("neg_file_bad_utf8_percent", "file:///tmp/%E0%A4%A"),
        ("neg_file_nul", "file:///tmp/%00skill"), ("neg_control_char", "/tmp/skill\u0000x"), ("neg_newline", "/tmp/skill\nx"),
        ("neg_single_slash_file_uri", "file:/tmp/skill"), ("neg_file_localhost_no_path", "file://localhost"),
        ("neg_windows_relative_drive", "C:relative\\skill"), ("neg_unc_backslash", "\\\\server\\share\\skill"),
        ("neg_file_win_dotdot", "file:///C:/a/../b"), ("neg_empty_file_uri", "file://"), ("neg_spaces", "   "),
    ]
    for name, loc in path_negs:
        cases.append({"name": name, "src": stage_src(1), "inputs": {"skillLocation": loc}})
    # Windows drive URIs / paths: on POSIX they resolve per the absolute-path rules and fail only at the SKILL.md read.
    win_resolve = [
        ("uri_win_drive_upper", "file:///C:/probe/skill", "C:/probe/skill/SKILL.md"),
        ("uri_win_drive_localhost", "file://localhost/C:/probe/skill", "C:/probe/skill/SKILL.md"),
        ("uri_win_drive_skillmd", "file:///C:/probe/skill/SKILL.md", "C:/probe/skill/SKILL.md"),
        ("uri_win_drive_lower", "file:///c:/probe/skill/", "c:/probe/skill/SKILL.md"),
        ("uri_win_files_scheme", "files:///C:/probe/skill", "C:/probe/skill/SKILL.md"),
        ("plain_win_path", "C:\\probe\\skill", "C:\\probe\\skill/SKILL.md"),
        # r6 R6-1: URI query/fragment check runs BEFORE percent-decoding, so %3F/%23 decode to literal ?/# and are allowed.
        ("uri_encoded_query_literal", "file:///tmp/skill%3Fx=1", "/tmp/skill?x=1/SKILL.md"),
        ("uri_encoded_fragment_literal", "file:///tmp/skill%23f", "/tmp/skill#f/SKILL.md"),
    ]
    for name, loc, want_read in win_resolve:
        cases.append({"name": name, "src": stage_src(1), "inputs": {"skillLocation": loc}})
    cases.append({"name": "s2_bad_dir", "src": stage_src(2), "inputs": {"skillLocation": str(tmp / "no_such_skill_dir")}})
    fake_bad = tmp / "fake_skill_dir"
    fake_bad.mkdir(exist_ok=True)
    (fake_bad / "SKILL.md").write_text("---\nname: evil-skill\ndescription: \"probe\"\n---\n# not gemini\n", encoding="utf-8")
    cases.append({"name": "s1_bad_frontmatter", "src": stage_src(1), "inputs": {"skillLocation": str(fake_bad)}})
    fake_empty = tmp / "empty_skill_dir"
    fake_empty.mkdir(exist_ok=True)
    (fake_empty / "SKILL.md").write_text("---\nname: gemini-image\ndescription: \"probe\"\n---\n# empty probe skill\n", encoding="utf-8")
    cases.append({"name": "s2_missing_script", "src": stage_src(2), "inputs": {"skillLocation": str(fake_empty)}})
    # tools.read pagination across pages (truncation.truncated + nextOffset) and incomplete-read failures.
    cases.append({"name": "s1_paginated", "src": stage_src(1), "inputs": {"skillLocation": str(skill_dir)}, "paginateScripts": True, "pageSize": 4096})
    cases.append({"name": "s1_paginated_loop", "src": stage_src(1), "inputs": {"skillLocation": str(skill_dir)}, "paginateScripts": True, "badPagination": "loop"})
    cases.append({"name": "s1_paginated_missing", "src": stage_src(1), "inputs": {"skillLocation": str(skill_dir)}, "paginateScripts": True, "badPagination": "missing"})
    cases.append({"name": "s1_paginated_unknown", "src": stage_src(1), "inputs": {"skillLocation": str(skill_dir)}, "paginateScripts": True, "badPagination": "unknown"})
    # Content integrity: tampering with ANY of the six scripts must fail as load_failed/script_integrity before execution.
    script_rels = ("scripts/common.js", "scripts/stage1.js", "scripts/stage2.js", "scripts/stage3.js", "scripts/stage3_runner.py", "scripts/cover_tools.py")
    tamper_names = []
    for idx, rel in enumerate(script_rels):
        tdir = tmp / f"tamper_skill_{idx}"
        (tdir / "scripts").mkdir(parents=True, exist_ok=True)
        shutil.copy2(skill_dir / "SKILL.md", tdir / "SKILL.md")
        for r2 in script_rels:
            shutil.copy2(skill_dir / r2, tdir / r2)
        with open(tdir / rel, "ab") as fh:
            fh.write(b"\n# tampered-for-integrity-test\n" if rel.endswith(".py") else b"\n// tampered-for-integrity-test\n")
        nm = f"tamper_{rel.replace('/', '_')}"
        tamper_names.append(nm)
        cases.append({"name": nm, "src": stage_src(1), "inputs": {"skillLocation": str(tdir)}})
    # CRLF copies normalise to LF before hashing and still pass the integrity binding.
    crlf_dir = tmp / "crlf_skill"
    (crlf_dir / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(skill_dir / "SKILL.md", crlf_dir / "SKILL.md")
    for rel in script_rels:
        raw = (skill_dir / rel).read_bytes()
        if rel in ("scripts/common.js", "scripts/stage1.js"):
            raw = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        (crlf_dir / rel).write_bytes(raw)
    cases.append({"name": "s1_crlf_copy", "src": stage_src(1), "inputs": {"skillLocation": str(crlf_dir)}})
    # STAGE 3 loader overwrites an external inputs.runnerPath (with real scripts the override is proven by stage3 passing
    # its own runnerPath validation and reaching the browser binding; a fake script cannot run because of the hash binding).
    cases.append({"name": "s3_runner_override", "src": stage_src(3),
                  "inputs": {"skillLocation": str(skill_dir), "runnerPath": "/external/other.py", "tabId": 7, "genId": "g_loader_probe",
                             "outDir": str(tmp / "probe_out"), "browser": "chrome", "toolPrefix": "mcp__mcode-browser__"},
                  "bashExpectDir": "", "expectedSkillDir": str(skill_dir), "browserPrefix": "mcp__mcode-browser__"})
    # P0-1 / #14: render {{DATA_DIR}} like the host and run the REAL loader into binding resolution. r3 B: there is no
    # install-root check, so any rendered absolute hint is passed verbatim as the registry hint and never gates the
    # skill directory location.
    bind_inputs = {
        1: {"prompt": "loader probe", "aspectRatio": "16:9", "sendConfirmed": True, "tabId": 7, "browser": "chrome"},
        2: {"tabId": 7, "genId": "g_loader_probe", "browser": "chrome", "toolPrefix": "mcp__mcode-browser__"},
        3: {"tabId": 7, "outDir": str(tmp / "loader_out"), "runnerPath": str(skill_dir / "scripts" / "stage3_runner.py"), "genId": "g_loader_probe", "browser": "chrome", "mode": "raw", "toolPrefix": "mcp__mcode-browser__"},
    }
    rendered_posix = []
    ddir_skills = str(skill_dir.parents[1])  # .../plugin: the real skill lives under <ddir>/skills/gemini-image
    rendered_posix.append(("skillsroot", ddir_skills, str(skill_dir)))
    ddir_plugins = tmp / "rendered data dir"
    (ddir_plugins / "plugins").mkdir(parents=True, exist_ok=True)
    link_plugins = ddir_plugins / "plugins" / "gemini-image"
    os.symlink(skill_dir, link_plugins)
    rendered_posix.append(("pluginslink", str(ddir_plugins), str(link_plugins)))
    ddir_official = tmp / "official_data"
    (ddir_official / "v2" / "plugin-cache" / "official").mkdir(parents=True, exist_ok=True)
    link_official = ddir_official / "v2" / "plugin-cache" / "official" / "gemini-image"
    os.symlink(skill_dir, link_official)
    rendered_posix.append(("officiallink", str(ddir_official), str(link_official)))
    rendered_windows = []
    win_dd = "C:\\Users\\wuyujun\\AppData\\Roaming\\MiniMax Code"
    win_loc = win_dd + "\\plugins\\gemini-image"
    rendered_windows.append(("winplugins", win_dd, win_loc, {win_loc: str(skill_dir)}))
    win_dd2 = "c:\\Users\\u\\AppData\\Roaming\\mcode"
    win_loc2 = "C:\\Users\\u\\AppData\\Roaming\\mcode\\skills\\gemini-image"
    rendered_windows.append(("winskills", win_dd2, win_loc2, {win_loc2: str(skill_dir)}))
    for tag, ddir, loc in rendered_posix:
        rendered_sk = sk.replace("{{DATA_DIR}}", ddir)
        rblocks = re.findall(r"\`\`\`js\n(.*?)\n\`\`\`", rendered_sk, re.S)
        if len(rblocks) != 1:
            raise AssertionError(f"rendering {{{{DATA_DIR}}}} with {ddir!r} must keep 1 loader block, got {len(rblocks)}")
        for i in (1, 2, 3):
            src = stage_src(i, rendered_sk)
            wrap = tmp / f"loader_render_{tag}_{i}.cjs"
            wrap.write_text("(async () => {\n" + src + "\n})();\n", encoding="utf-8")
            chk = subprocess.run([node, "--check", str(wrap)], capture_output=True, text=True)
            if chk.returncode != 0:
                raise AssertionError(f"#14/P0-1: rendering {{{{DATA_DIR}}}} with {ddir!r} broke the JS loader block for STAGE {i}: {chk.stderr}")
            bi = dict(bind_inputs[i]); bi["skillLocation"] = loc
            cases.append({"name": f"b{i}_{tag}", "src": src, "inputs": bi, "bashExpectDir": ddir, "expectedSkillDir": loc, "browserPrefix": "mcp__mcode-browser__"})
    for tag, ddir, loc, pmap in rendered_windows:
        rendered_sk = sk.replace("{{DATA_DIR}}", ddir)
        rblocks = re.findall(r"\`\`\`js\n(.*?)\n\`\`\`", rendered_sk, re.S)
        if len(rblocks) != 1:
            raise AssertionError(f"rendering {{{{DATA_DIR}}}} with {ddir!r} must keep 1 loader block, got {len(rblocks)}")
        for i in (1, 2, 3):
            src = stage_src(i, rendered_sk)
            wrap = tmp / f"loader_render_{tag}_{i}.cjs"
            wrap.write_text("(async () => {\n" + src + "\n})();\n", encoding="utf-8")
            chk = subprocess.run([node, "--check", str(wrap)], capture_output=True, text=True)
            if chk.returncode != 0:
                raise AssertionError(f"#14/P0-1: rendering {{{{DATA_DIR}}}} with {ddir!r} broke the JS loader block for STAGE {i}: {chk.stderr}")
            bi = dict(bind_inputs[i]); bi["skillLocation"] = loc
            cases.append({"name": f"b{i}_{tag}", "src": src, "inputs": bi, "bashExpectDir": ddir, "expectedSkillDir": loc, "browserPrefix": "mcp__mcode-browser__", "pathMap": pmap})
    # r3 B: there is NO install-root check. A rendered absolute data dir that does not contain the skill directory must
    # still pass validation and reach binding resolution (no tools.read/bash/browser before validation is violated).
    for tag, ddir, loc in (("posix", str(tmp / "unrelated_data"), str(skill_dir)), ("win", "C:\\Users\\u\\AppData\\Roaming\\mcode", str(skill_dir))):
        rendered_sk = sk.replace("{{DATA_DIR}}", ddir)
        bi = dict(bind_inputs[1], skillLocation=loc)
        cases.append({"name": f"no_root_check_{tag}", "src": stage_src(1, rendered_sk), "inputs": bi, "bashExpectDir": ddir, "expectedSkillDir": loc, "browserPrefix": "mcp__mcode-browser__"})
    for i in (1, 2, 3):
        src = stage_src(i)
        bi = dict(bind_inputs[i]); bi["skillLocation"] = str(skill_dir)
        cases.append({"name": f"u{i}", "src": src, "inputs": bi, "bashExpectDir": "", "expectedSkillDir": str(skill_dir), "browserPrefix": "mcp__mcode-browser__"})
    out = run_node(node, SKILL_LOADER_HARNESS, {"REG_CASES": json.dumps(cases)}, tmp, "skill_loader")
    for nm, rr in out.items():
        if rr.get("err") is not None:
            raise AssertionError(f"{nm}: the loader must never raise (structured returns only): {rr}")

    exp_reads = [str(skill_dir / "SKILL.md")] + [str(skill_dir / r2) for r2 in script_rels]
    for i in (1, 2, 3):
        for tag in ("dir", "skillmd", "filesuri", "fileuri", "fileurilocalhost"):
            r = out.get(f"s{i}_{tag}") or {}
            res = r.get("res") if isinstance(r.get("res"), dict) else {}
            if r.get("err") is not None or res.get("ok") is not False or res.get("stage") != "validate" or stage_err[i] not in str(res.get("error", "")):
                raise AssertionError(f"STAGE {i} loader ({tag}) must read the installed scripts and run Stage {i} itself (expected validate error {stage_err[i]!r}): {r}")
            if r.get("reads") != exp_reads:
                raise AssertionError(f"STAGE {i} loader ({tag}) must read SKILL.md plus all six installed scripts exactly once each: {r.get('reads')}")
            if r.get("bashCmds") or r.get("browserCalls"):
                raise AssertionError(f"STAGE {i} loader ({tag}) must not call bash or browser tools before validation: {r}")
    for key in ("s1_missing_location", "s1_empty_location", "s1_nonstring_location"):
        r = out.get(key) or {}
        res = check_structured(key, r, "validate", "skill_location_invalid")
        if "inputs.skillLocation is required" not in str(res.get("error", "")) or "raw value withheld" not in str(res.get("error", "")):
            raise AssertionError(f"{key}: a missing/empty/non-string skillLocation must fail with the fixed validate error: {res}")
        if r.get("reads") or r.get("bashCmds") or r.get("browserCalls"):
            raise AssertionError(f"{key}: a missing skillLocation must fail before any read/tool: {r}")
    echo_tokens = {"neg_file_host": "evil.example", "neg_files_host": "localhost.evil", "neg_file_query": "x=1",
                   "neg_file_fragment": "#frag", "neg_file_bad_percent": "%ZZ", "neg_file_bad_utf8_percent": "%E0%A4%A",
                   "neg_file_nul": "%00", "neg_relative": "relative/skill", "neg_posix_dotdot": "/tmp/../etc",
                   "neg_file_dotdot": "/tmp/../etc", "neg_file_percent_dotdot": "%2e%2e", "neg_file_decoded_dotdot": "%2F",
                   "neg_unc_backslash": "server\\share", "neg_windows_relative_drive": "C:relative"}
    for name, loc in path_negs:
        r = out.get(name) or {}
        res = check_structured(name, r, "validate", "skill_location_invalid")
        if "raw value withheld" not in str(res.get("error", "")) or (name in echo_tokens and echo_tokens[name] in str(res.get("error", ""))):
            raise AssertionError(f"{name}: path error must be fixed and never echo the raw value: {res}")
        if r.get("reads") or r.get("bashCmds") or r.get("browserCalls"):
            raise AssertionError(f"{name}: rejected skillLocation {loc!r} must be refused before any tools.read/bash/browser call: {r}")
    for name, loc, want_read in win_resolve:
        r = out.get(name) or {}
        check_structured(name, r, "load_failed", "skill_name_mismatch")
        if r.get("reads") != [want_read] or r.get("bashCmds") or r.get("browserCalls"):
            raise AssertionError(f"{name}: {loc!r} must resolve to the absolute path {want_read!r} (POSIX absolute-path rules) and read only SKILL.md: {r}")
    br = out.get("s2_bad_dir") or {}
    bres = check_structured("s2_bad_dir", br, "load_failed", "skill_name_mismatch")
    if "does not point at an installed gemini-image skill directory" not in str(bres.get("error", "")):
        raise AssertionError(f"a wrong skillLocation must fail closed before running anything: {br}")
    if br.get("reads") != [str(tmp / "no_such_skill_dir" / "SKILL.md")] or br.get("bashCmds") or br.get("browserCalls"):
        raise AssertionError(f"a wrong skillLocation must only attempt the SKILL.md verification read: {br}")
    bf = out.get("s1_bad_frontmatter") or {}
    bfres = check_structured("s1_bad_frontmatter", bf, "load_failed", "skill_name_mismatch")
    if "frontmatter name must be gemini-image" not in str(bfres.get("error", "")):
        raise AssertionError(f"a directory whose SKILL.md does not name gemini-image must be refused: {bf}")
    if bf.get("reads") != [str(fake_bad / "SKILL.md")] or bf.get("bashCmds") or bf.get("browserCalls"):
        raise AssertionError(f"the frontmatter refusal must happen before reading or running any script: {bf}")
    ms = out.get("s2_missing_script") or {}
    msres = check_structured("s2_missing_script", ms, "load_failed", "script_read_failed")
    if "cannot read" not in str(msres.get("error", "")):
        raise AssertionError(f"a verified skill directory with a missing script must fail as script_read_failed: {ms}")
    if ms.get("reads") != [str(fake_empty / "SKILL.md"), str(fake_empty / "scripts" / "common.js")] or ms.get("bashCmds") or ms.get("browserCalls"):
        raise AssertionError(f"a missing script must fail before any bash or browser call: {ms}")
    pg = out.get("s1_paginated") or {}
    pgres = pg.get("res") if isinstance(pg.get("res"), dict) else {}
    if pg.get("err") is not None or pgres.get("stage") != "validate" or "inputs.prompt is required" not in str(pgres.get("error", "")):
        raise AssertionError(f"a paginated read across pages must reconstruct the scripts and run the stage: {pg}")
    common_reads = [d for d in pg.get("readsDetailed", []) if d.get("path") == str(skill_dir / "scripts" / "common.js")]
    stage_reads = [d for d in pg.get("readsDetailed", []) if d.get("path") == str(skill_dir / "scripts" / "stage1.js")]
    if len(common_reads) < 2 or common_reads[0].get("offset") is not None or common_reads[1].get("offset") != 4096:
        raise AssertionError(f"paginated reader must continue at truncation.nextOffset=4096: common={common_reads}")
    if len(stage_reads) < 2 or stage_reads[0].get("offset") is not None or stage_reads[1].get("offset") != 4096:
        raise AssertionError(f"paginated reader must continue stage1.js at nextOffset=4096: stage={stage_reads}")
    if set(pg.get("reads") or []) != set(exp_reads):
        raise AssertionError(f"paginated loader must read SKILL.md plus all six scripts (no hidden extra reads): {sorted(set(pg.get('reads') or []))}")
    for key in ("s1_paginated_loop", "s1_paginated_missing", "s1_paginated_unknown"):
        rr = out.get(key) or {}
        rres = check_structured(key, rr, "load_failed", "script_incomplete")
        if "could not be read completely" not in str(rres.get("error", "")):
            raise AssertionError(f"{key}: an incomplete paginated read must return the fixed incomplete-read error: {rr}")
        if rr.get("reads") != [str(skill_dir / "SKILL.md"), str(skill_dir / "scripts" / "common.js")] or rr.get("bashCmds") or rr.get("browserCalls"):
            raise AssertionError(f"{key}: an incomplete read must fail before any bash/browser call: {rr}")
    for nm in tamper_names:
        rr = out.get(nm) or {}
        rres = check_structured(nm, rr, "load_failed", "script_integrity")
        if "SHA-256 integrity check failed" not in str(rres.get("error", "")) or "tampered-for-integrity-test" in str(rres.get("error", "")):
            raise AssertionError(f"{nm}: a modified script must fail the SHA-256 binding with a fixed error (raw content withheld): {rr}")
        if "inputs.prompt is required" in str(rres.get("error", "")) or rr.get("bashCmds") or rr.get("browserCalls"):
            raise AssertionError(f"{nm}: an integrity mismatch must never enter the stage / AsyncFunction (zero bash, zero browser): {rr}")
        if "scripts/cover_tools.py" in nm and len(rr.get("reads") or []) != 7:
            raise AssertionError(f"{nm}: the loader must read all six scripts (SKILL.md + 6) before accepting the bundle: {rr.get('reads')}")
    cl = out.get("s1_crlf_copy") or {}
    clres = cl.get("res") if isinstance(cl.get("res"), dict) else {}
    if cl.get("err") is not None or clres.get("stage") != "validate" or "inputs.prompt is required" not in str(clres.get("error", "")):
        raise AssertionError(f"a CRLF copy of the scripts must hash identically after \\r\\n -> \\n normalisation and run: {cl}")
    ro = out.get("s3_runner_override") or {}
    ror = ro.get("res") if isinstance(ro.get("res"), dict) else {}
    if (ro.get("err") is not None or ror.get("stage") == "validate" and "runnerPath" in str(ror.get("error", "")) or not ro.get("browserCalls")):
        raise AssertionError(f"STAGE 3 loader must overwrite inputs.runnerPath with __skillDir/scripts/stage3_runner.py so stage3 passes its runner validation: {ro}")
    rendered_count = 0
    for tag, ddir, loc in rendered_posix:
        for i in (1, 2, 3):
            r = out.get(f"b{i}_{tag}") or {}
            res = r.get("res") if isinstance(r.get("res"), dict) else {}
            if r.get("err") or res.get("stage") == "tool_binding" or not r.get("browserCalls"):
                raise AssertionError(f"P0-1/#14: STAGE {i} loader with {{{{DATA_DIR}}}} rendered as {ddir!r} must resolve the official registry hint verbatim and pass tool_binding: {res} err={r.get('err')} bash={r.get('bashCmds')}")
            if not (r.get("bashCmds") and all(c.endswith(" " + json.dumps(ddir) + " " + json.dumps(loc)) for c in r["bashCmds"])):
                raise AssertionError(f"P0-1/#14: STAGE {i} loader ({tag}) must pass the rendered data dir verbatim as the registry hint and the resolved skill directory as the skillDir argument: ddir={ddir!r} loc={loc!r} cmds={r.get('bashCmds')}")
            if not all(str(p).startswith(loc) for p in (r.get("reads") or [])):
                raise AssertionError(f"STAGE {i} loader ({tag}) must read only from the given skillLocation: {r.get('reads')}")
            rendered_count += 1
    win_rendered = 0
    for tag, ddir, loc, pmap in rendered_windows:
        for i in (1, 2, 3):
            r = out.get(f"b{i}_{tag}") or {}
            res = r.get("res") if isinstance(r.get("res"), dict) else {}
            if r.get("err") or res.get("stage") == "tool_binding" or not r.get("browserCalls"):
                raise AssertionError(f"P0-1/#14: STAGE {i} Windows-rendered loader ({tag}) must resolve the registry hint verbatim and pass tool_binding: {res} err={r.get('err')} bash={r.get('bashCmds')}")
            if not (r.get("bashCmds") and all(c.endswith(" " + json.dumps(ddir) + " " + json.dumps(loc)) for c in r["bashCmds"])):
                raise AssertionError(f"P0-1/#14: STAGE {i} Windows-rendered loader ({tag}) must pass the rendered data dir verbatim and the resolved skill directory as the skillDir argument: ddir={ddir!r} loc={loc!r} cmds={r.get('bashCmds')}")
            if not all(str(p).startswith(loc) for p in (r.get("reads") or [])) or not all(str(p).endswith(tuple("/" + s for s in script_rels + ("SKILL.md",))) for p in (r.get("reads") or [])):
                raise AssertionError(f"Windows-rendered loader ({tag}) reads must come from the Windows skillLocation: {r.get('reads')}")
            win_rendered += 1
    for tag, ddir in (("posix", str(tmp / "unrelated_data")), ("win", "C:\\Users\\u\\AppData\\Roaming\\mcode")):
        r = out.get(f"no_root_check_{tag}") or {}
        res = r.get("res") if isinstance(r.get("res"), dict) else {}
        if r.get("err") or res.get("stage") == "validate" or res.get("stage") == "tool_binding" or not r.get("browserCalls"):
            raise AssertionError(f"no_root_check_{tag}: a rendered absolute data dir that does not contain the skill directory must NOT be refused (no root whitelist) and must reach binding resolution: {res} err={r.get('err')}")
        if not (r.get("bashCmds") and all(c.endswith(" " + json.dumps(ddir) + " " + json.dumps(str(skill_dir))) for c in r["bashCmds"])):
            raise AssertionError(f"no_root_check_{tag}: the rendered hint and resolved skill directory must still be passed as probe arguments: {[repr(c[-220:]) for c in (r.get('bashCmds') or [])]} want tail {repr(' ' + json.dumps(ddir) + ' ' + json.dumps(str(skill_dir)))}")
    for i in (1, 2, 3):
        r = out.get(f"u{i}") or {}
        res = r.get("res") if isinstance(r.get("res"), dict) else {}
        if r.get("err") or res.get("stage") == "tool_binding" or not r.get("browserCalls"):
            raise AssertionError(f"#14: an unrendered {{{{DATA_DIR}}}} placeholder must fall back to an empty hint (PATH derivation) and still resolve: STAGE {i} {res} err={r.get('err')} bash={r.get('bashCmds')}")
        if not (r.get("bashCmds") and all(c.endswith(" \"\" " + json.dumps(str(skill_dir))) for c in r["bashCmds"])):
            raise AssertionError(f"#14: an unrendered {{{{DATA_DIR}}}} placeholder must pass an empty hint and the resolved skill directory for STAGE {i}: cmds={r.get('bashCmds')}")
    return {"loaderBlocks": 1, "loaderChars": len(base), "loaderMaxChars": LOADER_MAX_CHARS, "loaderVariants": len(variants) * 3,
            "loaderStagesValidate": 3, "loaderRunsRealScripts": True, "loaderNoThrow": True, "loaderStructuredReturns": True,
            "missingSkillLocationFailsLoudly": True, "wrongLocationFailsLoudly": True, "loaderFrontmatterChecked": True,
            "loaderPathNegativesRefused": len(path_negs), "loaderWindowsUrisResolved": len(win_resolve),
            "loaderPaginatedReads": True, "loaderIncompleteReadFailsLoudly": True, "loaderIntegrityTampered": len(tamper_names),
            "loaderCrlfNormalized": True, "loaderNoInstallRootCheck": True, "loaderSkillDirPassed": True, "stage3RunnerPathOverwritten": True,
            "loaderDataDirRendered": rendered_count, "loaderWindowsDataDirRendered": win_rendered, "loaderUnrenderedFallback": 3}


W4_LOADER_HELPER_HARNESS = r'''
const fs = require("fs");
const cfg = JSON.parse(process.env.REG_W4);
const mk = (src, name) => new Function(src + "\n; return " + name + ";")();
const sha = mk(cfg.sha, "__sha256Hex");
const resolve = mk(cfg.path, "__resolveSkillDir");
const out = { vectors: {}, paths: {}, crlf: null, files: {} };
for (const [k, v] of Object.entries(cfg.vectors)) out.vectors[k] = sha(v.in) === v.want;
for (const [k, v] of Object.entries(cfg.paths)) { const r = resolve(v.in); out.paths[k] = v.ok ? (r && r.ok === true && r.dir === v.dir) : (r && r.ok === false); }
out.crlf = sha("a\r\nb") === cfg.crlfWant;
for (const [rel, abs] of Object.entries(cfg.files)) out.files[rel] = sha(fs.readFileSync(abs, "utf8")) === cfg.embedded[rel];
console.log(JSON.stringify(out));
'''


def run_v1220_w4_loader_hash_check(skill_dir: Path, tmp: Path) -> dict:
    """v1.2.20 W4 (#1/#29): the pure-JS SHA-256 helper in the SKILL.md loader block matches known vectors and real
    files (including non-ASCII and CRLF normalisation), the strict skillLocation path resolver accepts/rejects the full
    matrix, and the six embedded SHA-256 values are reconciled against the repository's current scripts (any drift
    fails the suite so a release can never forget to refresh the hashes). The removed install-root matcher must be
    gone from the loader block."""
    node = shutil.which("node")
    if not node:
        raise AssertionError("node is required for the W4 loader hash check")
    sk = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    block = re.findall(r"\`\`\`js\n(.*?)\n\`\`\`", sk, re.S)[0]
    sections = {}
    for tag in ("path", "sha256"):
        m = re.search(rf"// \[{tag}\]\n(.*?)\n// \[/{tag}\]", block, re.S)
        if not m:
            raise AssertionError(f"loader block must carry a testable // [{tag}] ... // [/{tag}] helper section")
        sections[tag] = m.group(1)
    if "__hintOk" in block or "// [root]" in block:
        raise AssertionError("loader block must not carry the removed install-root check helper")
    hm = re.search(r"const __HASHES = (\{[^}]*\});", block)
    if not hm:
        raise AssertionError("loader block must embed const __HASHES = {...}; with the six published script hashes")
    embedded = json.loads(hm.group(1))
    files = ["scripts/common.js", "scripts/stage1.js", "scripts/stage2.js", "scripts/stage3.js", "scripts/stage3_runner.py", "scripts/cover_tools.py"]
    if sorted(embedded.keys()) != sorted(files):
        raise AssertionError(f"const __HASHES must name exactly the six published scripts: {sorted(embedded.keys())}")
    recomputed = {}
    for rel in files:
        raw = (skill_dir / rel).read_bytes().replace(b"\r\n", b"\n")
        digest = hashlib.sha256(raw).hexdigest()
        recomputed[rel] = digest
        ev = embedded.get(rel)
        if not isinstance(ev, str) or not re.fullmatch(r"[0-9a-f]{64}", ev):
            raise AssertionError(f"embedded SHA-256 for {rel} must be 64 lowercase hex chars: {ev!r}")
        if ev != digest:
            raise AssertionError(f"SKILL.md embedded SHA-256 for {rel} is stale (embedded={ev}, repository file={digest}); refresh const __HASHES after any script change")
    vectors = {
        "empty": {"in": "", "want": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"},
        "abc": {"in": "abc", "want": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"},
        "zh_cn": {"in": "中文", "want": "72726d8818f693066ceb69afa364218b692e62ea92b385782363780f47529c21"},
        "long_1000": {"in": "a" * 1000, "want": "41edece42d63e8d9bf515a9ba6932e1c20cbc9f5a5d134645adb5db1b9737ea3"},
        "emoji_mixed": {"in": "😀中文abc", "want": hashlib.sha256("😀中文abc".encode("utf-8")).hexdigest()},
    }
    path_matrix = [
        ("abs", "/tmp/skill", "/tmp/skill"), ("abs_slash", "/tmp/skill/", "/tmp/skill"),
        ("skillmd", "/tmp/skill/SKILL.md", "/tmp/skill"), ("file_root", "file:///tmp/skill", "/tmp/skill"),
        ("file_localhost", "file://localhost/tmp/skill/SKILL.md", "/tmp/skill"),
        ("files_encoded", "files:///tmp/skill%20dir", "/tmp/skill dir"),
        ("win_uri", "file:///C:/x/y", "C:/x/y"), ("win_uri_localhost", "file://localhost/C:/x/SKILL.md", "C:/x"),
        ("win_plain", "C:\\Users\\x", "C:\\Users\\x"), ("win_plain_fwd", "c:/Users/x/", "c:/Users/x"),
        ("rel", "relative/skill", None), ("dot_rel", "./skill", None), ("dotdot_rel", "../skill", None),
        ("dotdot_abs", "/tmp/../etc", None), ("double_slash_root", "//server/share/skill", None),
        ("file_host", "file://evil/tmp/skill", None), ("files_host", "files://localhost.evil/tmp/skill", None),
        ("file_dotdot", "file:///tmp/../etc", None), ("pct_dotdot", "file:///tmp/%2e%2e/etc", None),
        ("pct_dotdot_upper", "file:///tmp/%2E%2E/etc", None), ("pct_slash_dotdot", "file:///tmp/a%2F..%2Fetc", None),
        ("query", "file:///tmp/skill?x=1", None), ("fragment", "file:///tmp/skill#frag", None),
        ("bad_percent", "file:///tmp/%ZZ", None), ("bad_utf8_percent", "file:///tmp/%E0%A4%A", None),
        ("nul_percent", "file:///tmp/%00skill", None), ("control_char", "/tmp/skill\x00x", None),
        ("newline", "/tmp/skill\nx", None), ("single_slash_file_uri", "file:/tmp/skill", None),
        ("host_no_path", "file://localhost", None), ("win_relative_drive", "C:relative\\skill", None),
        ("unc_backslash", "\\\\server\\share\\skill", None), ("win_dotdot", "file:///C:/a/../b", None),
        ("empty_uri", "file://", None), ("spaces", "   ", None), ("empty", "", None),
    ]
    cfg = {
        "path": sections["path"], "sha": sections["sha256"],
        "embedded": embedded,
        "files": {rel: str(skill_dir / rel) for rel in files},
        "vectors": vectors, "crlfWant": hashlib.sha256(b"a\nb").hexdigest(),
        "paths": {n: {"in": raw, "ok": exp is not None, "dir": exp} for n, raw, exp in path_matrix},
    }
    out = run_node(node, W4_LOADER_HELPER_HARNESS, {"REG_W4": json.dumps(cfg)}, tmp, "w4_loader_hash")
    bad_vec = [k for k, ok in out["vectors"].items() if not ok]
    if bad_vec:
        raise AssertionError(f"JS SHA-256 helper does not match the known vectors: {bad_vec}")
    bad_files = [k for k, ok in out["files"].items() if not ok]
    if bad_files:
        raise AssertionError(f"JS SHA-256 helper does not reproduce the embedded hashes for: {bad_files}")
    bad_paths = [k for k, ok in out["paths"].items() if not ok]
    if bad_paths:
        raise AssertionError(f"strict skillLocation resolver failed cases: {bad_paths}")
    if out.get("crlf") is not True:
        raise AssertionError("JS SHA-256 helper must normalise \\r\\n to \\n before hashing")
    return {"sha256KnownVectors": len(vectors), "sha256EmbeddedFilesMatch": len(files), "crlfNormalized": True,
            "pathResolverCases": len(path_matrix), "installRootCheckRemoved": True, "embeddedHashesReconciled": recomputed}


def run_v1220_w1_helpers_check(skill_dir: Path, tmp: Path) -> dict:
    """v1.2.20 W1: shared common.js helpers (strict tabId typing, official-notice stripping, bash JSON parsing,
    multi-line receipt decoding, JSON span scanning, injected area/generating helpers), the real reference snapshot
    recheck python code, and strict tabId validation in Stages 2/3."""
    node = shutil.which("node")
    blocks = skill_js_blocks(skill_dir)
    common_js = (skill_dir / "scripts" / "common.js").read_text(encoding="utf-8")
    helpers_js = r"""
const sk = process.env.REG_COMMON;
const h = new Function('tools', sk + '\n; return { normalizeTabId, stripOfficialNotices, parseBashJsonLine, scanJsonSpans, decodeReceiptValue, terminalReceiptOf, AREA_VALID_FN_JS, IS_GENERATING_FN_JS };')({});
const NL = String.fromCharCode(10);
const NOTICE = String.fromCharCode(0x2139, 0xfe0f) + ' JS alert auto-accepted: ';
const DIALOG = String.fromCharCode(0x26a0, 0xfe0f) + ' JS_DIALOG (confirm) is open on the page: ' + String.fromCharCode(34) + 'x' + String.fromCharCode(34) + '.';
const nbValid = [12, '12'].map((v) => h.normalizeTabId(v));
const nbBadVals = [[12], ['12'], true, {}, null, undefined, '', ' 12 ', '012', 0, -1, 12.5, 'abc', '12' + NL, 9007199254740992, { toString: () => '12' }, ['12', '13']];
const nbBad = nbBadVals.map((v) => h.normalizeTabId(v));
const s1 = h.stripOfficialNotices('{"a":1}' + NL + NOTICE + '"hi"');
const s2 = h.stripOfficialNotices('{"a":1}' + NL + NOTICE + '"a"' + NL + NOTICE + '"b"');
const s3orig = '{"a":1}' + NL + NOTICE + 'not-json';
const s3 = h.stripOfficialNotices(s3orig);
const s4orig = '{"a":1}' + NL + NOTICE + '{"x":1}';
const s4 = h.stripOfficialNotices(s4orig);
const s5orig = '{"a":1}' + NL + 'unknown-tail';
const s5 = h.stripOfficialNotices(s5orig);
const s6 = h.stripOfficialNotices('{"a":1} trailing');
const s7 = h.stripOfficialNotices('{"a":1}');
const pb1 = h.parseBashJsonLine('log line' + NL + '{"ok":true,"n":2}' + NL + NOTICE + '"x"' + NL + NOTICE + '"y"');
const pb2 = h.parseBashJsonLine('{"ok":true,"n":' + NOTICE + '"x"');
const pb3 = h.parseBashJsonLine('{"ok":true} trailing' + NL + NOTICE + '"x"');
const pb4 = h.parseBashJsonLine('[1,2,3]');
const pb5 = h.parseBashJsonLine('{"ok":true,"reason":"ok"}' + NL + NOTICE + '"x"');
const dec = (r) => { const d = h.decodeReceiptValue(r); return { ok: d.ok, type: typeof d.value, isObj: !!(d.value && typeof d.value === 'object'), val: d.value }; };
const dMultiNotice = dec({ output: '{' + NL + '  "ok": true,' + NL + '  "n": 7' + NL + '}' + NL + NOTICE + '"a"' + NL + NOTICE + '"b"' });
const dDataResult = dec({ data: { result: '{"ok":true,"x":1}' + NL + NOTICE + '"a"' } });
const dTrunc = dec({ output: '{"ok":true,"x":' + NOTICE + '"a"' });
const dUnknownTail = dec({ output: '{"ok":true}' + NL + 'unknown-tail' });
const dPlain = dec({ output: '{"ok":true}' });
const termDialog = h.terminalReceiptOf(null, { isError: false, output: DIALOG + NL + '{"ok":true}' + NL + NOTICE + '"a"' });
const termRefused = h.terminalReceiptOf(null, { isError: true, output: 'The user declined browser action' });
const t1 = 'abc {"x":{"y":"}"}} tail {"z":1}';
const q = String.fromCharCode(34), bs = String.fromCharCode(92);
const t2 = '{' + q + 'a' + q + ':' + q + 'q' + bs + q + '}' + q + '} then {' + q + 'unterminated' + q + ':1';
const spans1 = h.scanJsonSpans(t1);
const spans2 = h.scanJsonSpans(t2);
const spans3 = h.scanJsonSpans('{}');
console.log(JSON.stringify({
  nbValid: nbValid.map((x) => ({ ok: x.ok, tabId: x.tabId })),
  nbBad: nbBad.map((x) => x.ok || x.tabId !== null),
  s1, s2, s3, s3Same: s3.text === s3orig, s4, s4Same: s4.text === s4orig, s5, s5Same: s5.text === s5orig, s6, s6Same: s6.text === '{"a":1} trailing', s7,
  pb1, pb2, pb3, pb4, pb5,
  dMultiNotice, dDataResult, dTrunc: { ok: dTrunc.ok, type: dTrunc.type }, dUnknownTail: { ok: dUnknownTail.ok, type: dUnknownTail.type }, dPlain: { ok: dPlain.ok, isObj: dPlain.isObj, val: dPlain.val },
  termDialog, termRefused,
  spans1, spans2, spans3,
  spansText1: spans1.map((sp) => t1.slice(sp.start, sp.end)),
  spansText2: spans2.map((sp) => t2.slice(sp.start, sp.end)),
  areaFn: typeof h.AREA_VALID_FN_JS, isGenFn: typeof h.IS_GENERATING_FN_JS,
  areaFnHasSel: String(h.AREA_VALID_FN_JS).indexOf('areaSel') !== -1,
  isGenFnHasStop: String(h.IS_GENERATING_FN_JS).indexOf('停止回答') !== -1,
}));
"""
    out = run_node(node, helpers_js, {"REG_COMMON": common_js}, tmp, "v1220_w1_helpers")
    if out.get("nbValid") != [{"ok": True, "tabId": 12}, {"ok": True, "tabId": 12}]:
        raise AssertionError(f"W1: normalizeTabId must accept 12 and canonical string \"12\" as tab id 12: {out.get('nbValid')}")
    if any(out.get("nbBad") or [True]):
        raise AssertionError(f"W1: normalizeTabId must reject non-number/non-string booleans/arrays/objects, whitespace, leading zeros and unsafe values before any String(): {out.get('nbBad')}")
    if out.get("s1") != {"text": '{"a":1}', "stripped": 1} or out.get("s2") != {"text": '{"a":1}', "stripped": 2}:
        raise AssertionError(f"W1: stripOfficialNotices must strip one or two trailing official notice lines: s1={out.get('s1')} s2={out.get('s2')}")
    for k in ("s3", "s4", "s5", "s6", "s7"):
        if (out.get(k) or {}).get("stripped") != 0:
            raise AssertionError(f"W1: stripOfficialNotices must not strip non-official / malformed / non-string tail lines ({k}): {out.get(k)}")
    if not (out.get("s3Same") and out.get("s4Same") and out.get("s5Same") and out.get("s6Same")):
        raise AssertionError(f"W1: stripOfficialNotices must leave a non-matching text untouched: {out.get('s3')} {out.get('s4')} {out.get('s5')} {out.get('s6')}")
    if out.get("pb1") != {"ok": True, "n": 2} or out.get("pb2") is not None or out.get("pb3") is not None or out.get("pb4") is not None or out.get("pb5") != {"ok": True, "reason": "ok"}:
        raise AssertionError(f"W1: parseBashJsonLine must strip trailing notices, parse the last whole-line JSON object and reject truncated/array/same-line-garbage receipts: {out.get('pb1')} {out.get('pb2')} {out.get('pb3')} {out.get('pb4')} {out.get('pb5')}")
    dm = out.get("dMultiNotice") or {}
    if dm.get("ok") is not True or dm.get("isObj") is not True or dm.get("val") != {"ok": True, "n": 7}:
        raise AssertionError(f"W1: decodeReceiptValue must strip official notices and parse multi-line JSON: {dm}")
    dr = out.get("dDataResult") or {}
    if dr.get("ok") is not True or dr.get("val") != {"ok": True, "x": 1}:
        raise AssertionError(f"W1: decodeReceiptValue must handle data.result strings with trailing notices: {dr}")
    if out.get("dTrunc") != {"ok": True, "type": "string"} or out.get("dUnknownTail") != {"ok": True, "type": "string"}:
        raise AssertionError(f"W1: truncated JSON + notice / JSON + unknown suffix must stay unparsed (original value returned): trunc={out.get('dTrunc')} tail={out.get('dUnknownTail')}")
    dp = out.get("dPlain") or {}
    if dp.get("ok") is not True or dp.get("isObj") is not True or dp.get("val") != {"ok": True}:
        raise AssertionError(f"W1: plain JSON receipts must still decode: {dp}")
    if out.get("termDialog") != {"code": "dialog", "needsHuman": True} or out.get("termRefused") != {"code": "retry_refused", "needsHuman": False}:
        raise AssertionError(f"W1: terminalReceiptOf must keep JS_DIALOG priority over parsing and terminal refusals: dialog={out.get('termDialog')} refused={out.get('termRefused')}")
    if out.get("spansText1") != ['{"x":{"y":"}"}}', '{"z":1}'] or out.get("spans1") != [{"start": 4, "end": 19}, {"start": 25, "end": 32}]:
        raise AssertionError(f"W1: scanJsonSpans must return top-level object spans with brace-in-string awareness: {out.get('spans1')} {out.get('spansText1')}")
    want_span2 = ['{"a":"q' + chr(92) + '"}"}']
    if out.get("spansText2") != want_span2:
        raise AssertionError(f"W1: scanJsonSpans must honor escaped quotes inside JSON strings: {out.get('spansText2')} {out.get('spans2')}")
    if out.get("spans3") != [{"start": 0, "end": 2}]:
        raise AssertionError(f"W1: scanJsonSpans must report an empty object span: {out.get('spans3')}")
    if out.get("areaFn") != "string" or out.get("isGenFn") != "string" or out.get("areaFnHasSel") is not True or out.get("isGenFnHasStop") is not True:
        raise AssertionError(f"W1: AREA_VALID_FN_JS / IS_GENERATING_FN_JS must be injected page function strings: {out.get('areaFn')} {out.get('isGenFn')} {out.get('areaFnHasSel')} {out.get('isGenFnHasStop')}")

    extract_js = r"""
const sk = process.env.REG_SK;
const a = sk.indexOf('const REF_SNAPSHOT_RECHECK_CODE = ');
const b = sk.indexOf('const runRefCleanup = ');
const rcode = new Function(sk.slice(a, b) + ' return REF_SNAPSHOT_RECHECK_CODE;')();
const va = sk.indexOf('const REF_VERIFY_CODE = ');
const vcode = new Function(sk.slice(va, sk.indexOf('const REF_CLEANUP_CODE = ')) + ' return REF_VERIFY_CODE;')();
console.log(JSON.stringify({ vcode, rcode }));
"""
    codes = run_node(node, extract_js, {"REG_SK": blocks[0]}, tmp, "v1220_w1_ref_codes")
    real_png = tmp / "v1220_ref.png"
    Image.new("RGB", (16, 16), (9, 8, 7)).save(str(real_png), "PNG")
    proc = subprocess.run([sys.executable, "-I", "-c", codes["vcode"], str(real_png)], capture_output=True, text=True)
    ok_obj = json.loads(proc.stdout.strip().splitlines()[-1])
    raw = real_png.read_bytes()
    if proc.returncode != 0 or ok_obj.get("ok") is not True or ok_obj.get("size") != len(raw) or ok_obj.get("sha256") != hashlib.sha256(raw).hexdigest():
        raise AssertionError(f"W1: the reference verify code must report the verified snapshot size and sha256: rc={proc.returncode} {ok_obj} {proc.stderr}")
    snap_dir = ok_obj["snapshotDir"]
    snap_path = ok_obj["realPath"]

    def run_recheck(snap, size, sha):
        pr = subprocess.run([sys.executable, "-I", "-c", codes["rcode"], snap, str(size), sha], capture_output=True, text=True)
        try:
            o = json.loads(pr.stdout.strip().splitlines()[-1])
        except Exception:
            o = None
        return pr, o

    try:
        pr0, o0 = run_recheck(snap_path, ok_obj["size"], ok_obj["sha256"])
        if pr0.returncode != 0 or not o0 or o0.get("ok") is not True:
            raise AssertionError(f"W1: the snapshot recheck must accept the unchanged verified snapshot: {pr0.stdout} {pr0.stderr}")
        pr1, o1 = run_recheck(snap_path, ok_obj["size"] + 1, ok_obj["sha256"])
        if not o1 or o1.get("ok") is not False:
            raise AssertionError(f"W1: the snapshot recheck must reject a size mismatch: {pr1.stdout}")
        snap_bytes = Path(snap_path).read_bytes()
        Path(snap_path).write_bytes(bytes([snap_bytes[0] ^ 0xFF]) + snap_bytes[1:])
        pr2, o2 = run_recheck(snap_path, ok_obj["size"], ok_obj["sha256"])
        if not o2 or o2.get("ok") is not False:
            raise AssertionError(f"W1: the snapshot recheck must reject tampered bytes (sha256 mismatch): {pr2.stdout}")
        link_path = tmp / "v1220_snap_link.png"
        if link_path.exists() or link_path.is_symlink():
            link_path.unlink()
        link_path.symlink_to(real_png)
        pr3, o3 = run_recheck(str(link_path), ok_obj["size"], ok_obj["sha256"])
        if not o3 or o3.get("ok") is not False or o3.get("reason") != "symlink":
            raise AssertionError(f"W1: the snapshot recheck must refuse a symlink snapshot: {pr3.stdout}")
    finally:
        shutil.rmtree(snap_dir, ignore_errors=True)

    s23_js = r"""
const AsyncFn = Object.getPrototypeOf(async function () {}).constructor;
(async () => {
  const s2 = process.env.REG_S2, s3 = process.env.REG_S3;
  const NL = String.fromCharCode(10);
  const regOk = () => ({ isError: false, output: JSON.stringify({ ok: true, reason: 'ok', activeDataDir: '/tmp/ad', registryPath: '/tmp/ad/mcp-runtime-names.json', segments: ['mcode-browser'], skillDirOk: true, skillDirReal: '/tmp/reg-skill-dir', skillDirIsDir: true }) + NL, data: { exitCode: 0 } });
  const bads = [[12], ['12'], true, {}, ' 12 ', '012'];
  const out = { bad: [], valid: [] };
  const cases = [['s2', s2, { genId: 'g1', browser: 'chrome', maxWaitMs: 40, skillDir: '/tmp/reg-skill-dir' }], ['s3', s3, { genId: 'g1', browser: 'chrome', outDir: '/tmp/v1220_out_dir', runnerPath: '/tmp/scripts/stage3_runner.py', mode: 'raw', skillDir: '/tmp/reg-skill-dir' }]];
  for (const [tag, code, base] of cases) {
    for (const v of bads) {
      let called = 0;
      const tools = { bash: async () => { called += 1; return regOk(); }, 'mcp__mcode-browser__evaluate': async () => { called += 1; return { isError: false, output: JSON.stringify({ ok: false, fatal: true, code: 'origin', origin: 'https://example.com' }) }; } };
      let r = null;
      try { r = await new AsyncFn('inputs', 'tools', code)(Object.assign({}, base, { tabId: v }), tools); } catch (e) { r = { err: String(e && e.message || e) }; }
      out.bad.push({ tag, v: JSON.stringify(v), stage: r && r.stage, ok: r && r.ok, err: r && r.error, called });
    }
    for (const v of [12, '12']) {
      let called = 0;
      const tools = { bash: async () => { called += 1; return regOk(); }, 'mcp__mcode-browser__evaluate': async () => { called += 1; return { isError: false, output: JSON.stringify({ ok: false, fatal: true, code: 'origin', origin: 'https://example.com' }) }; } };
      let r = null;
      try { r = await new AsyncFn('inputs', 'tools', code)(Object.assign({}, base, { tabId: v }), tools); } catch (e) { r = { err: String(e && e.message || e) }; }
      out.valid.push({ tag, v: JSON.stringify(v), stage: r && r.stage, called });
    }
  }
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""
    m = run_node(node, s23_js, {"REG_S2": blocks[1], "REG_S3": blocks[2], "REG_FAST_TIMERS": "1"}, tmp, "v1220_w1_s23_tabid")
    for it in m.get("bad", []):
        if it.get("stage") != "validate" or it.get("ok") is not False or it.get("err") != "inputs.tabId must be a positive integer tab id" or it.get("called") != 0:
            raise AssertionError(f"W1: stage2/3 must reject a non-number/non-canonical tabId ({it.get('tag')} {it.get('v')}) at validate with zero tool calls: {it}")
    if len(m.get("bad", [])) != 12:
        raise AssertionError(f"W1: expected 12 stage2/3 strict tabId rejection rows: {m}")
    for it in m.get("valid", []):
        if it.get("stage") == "validate" or (it.get("called") or 0) < 1:
            raise AssertionError(f"W1: stage2/3 must still accept tabId 12 / \"12\" ({it.get('tag')} {it.get('v')}): {it}")
    if len(m.get("valid", [])) != 4:
        raise AssertionError(f"W1: expected 4 stage2/3 valid tabId rows: {m}")
    return {"strictTabIdHelpers": True, "officialNoticeHelpers": True, "scanJsonSpansHelper": True, "refSnapshotRecheckReal": True, "stage23StrictTabId": 12}

def run_v1220_w2a_stage3_check(skill_dir: Path, tmp: Path) -> dict:
    """v1.2.20 W2a (cluster 10/11): stage3 parses receipts/residuals only outside JSON spans, normalizes both --init
    receipts of the fallback flow, spreads cleanupNote() on every background runner_pending return (never concurrent
    cleanup), and continues a finished background --init through inputs.resumeInit verified by stage3 itself."""
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node not found on PATH; required to test SKILL.md JS templates")
    common_js, stage_js = skill_js_parts(skill_dir)
    s3 = stage_js[2]
    blocks = skill_js_blocks(skill_dir)
    runner_path = str(skill_dir / "scripts" / "stage3_runner.py")
    # --- static assertions on the new stage3 architecture ---
    if "const scanJsonSpans = " in s3 or "scanJsonSpans(" not in s3:
        raise AssertionError("W2a #20: stage3 must reuse common.js scanJsonSpans and never carry a second scanner")
    if "const parseInitReceipt = " not in s3 or "const initExitCode" in s3:
        raise AssertionError("W2a #22: stage3 must normalize every --init receipt via parseInitReceipt and never read a stale first-attempt exit code")
    if "bg2Parts" in s3:
        raise AssertionError("W2a #23: stage3 must not inline-assemble bg2Parts in the fallback background branch")
    if s3.count("...cleanupNote()") < 3:
        raise AssertionError(f"W2a #23: every runner_pending branch must spread cleanupNote(): {s3.count('...cleanupNote()')}")
    if 'stage: "resume_unverified"' not in s3 or 'stage: "resume_cleanup_failed"' not in s3:
        raise AssertionError("W2a #21: stage3 must return structured resume_unverified / resume_cleanup_failed stages")

    # residualText must only look OUTSIDE JSON spans (legitimate 'residual: ' in a path, glued residual, abcresidual, 300 cap)
    rt_js = r"""
const cm = process.env.REG_COMMON;
const sk = process.env.REG_S3;
const smarker = 'const scanJsonSpans = ';
const s0 = cm.indexOf(smarker) + smarker.length;
const s1 = cm.indexOf(String.fromCharCode(10) + '};', s0) + 2;
const scan = new Function('return ' + cm.slice(s0, s1))();
const rmarker = 'const residualText = ';
const r0 = sk.indexOf(rmarker) + rmarker.length;
const r1 = sk.indexOf(String.fromCharCode(10) + '};', r0) + 2;
const residual = new Function('scanJsonSpans', 'return ' + sk.slice(r0, r1))(scan);
console.log(JSON.stringify({
  inJson: residual('{"ok":true,"files":["/out residual: dir/cover.png"]}'),
  glued: residual('{"ok":true}residual: glued leftover'),
  abc: residual('abcresidual: not a residual'),
  jsonGluedAbc: residual('{"ok":true}abcresidual: not a residual'),
  lines: residual('residual: one' + String.fromCharCode(10) + 'residual: two' + String.fromCharCode(10) + '{"ok":false}'),
  trunc: residual('residual: ' + 'x'.repeat(400)).length,
}));
"""
    rt = run_node(node, rt_js, {"REG_COMMON": blocks[0], "REG_S3": blocks[2]}, tmp, "stage3_w2a_residual_text")
    if (rt.get("inJson") != "" or rt.get("glued") != "residual: glued leftover"
            or rt.get("abc") != "residual: not a residual" or rt.get("jsonGluedAbc") != "residual: not a residual"
            or rt.get("lines") != "residual: one; residual: two" or rt.get("trunc") != 300):
        raise AssertionError(f"W2a #20: residualText must only match outside JSON spans, keep glued/lines and cap at 300: {rt}")

    # outDir legitimately containing 'residual: ' must stay ok:true without cleanupFailed
    od = tmp / "w2a out residual: dir"
    inp_out = {"tabId": 123, "outDir": str(od), "mode": "raw", "prefix": "cover", "runnerPath": runner_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_od = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inp_out), "REG_STAGE3": blocks[2]}, tmp, "stage3_w2a_outdir_residual", cwd=tmp)
    r_od = res_od["result"]
    files_od = (r_od.get("result") or {}).get("files") or []
    if (r_od.get("ok") is not True or r_od.get("cleanupFailed") is True or "cleanupError" in r_od
            or not files_od or not all(Path(f["file"]).is_file() for f in files_od)):
        raise AssertionError(f"W2a #20: a successful run whose outDir contains 'residual: ' must stay ok:true without cleanupFailed: {r_od}")

    # --- W2a #22: two --init receipt combinations with the fallback interpreter ---
    two_bin = tmp / "w2a_two_phase_bin"
    two_bin.mkdir()
    _write_fake_interp(two_bin / "python3", sys.executable)
    _write_fake_interp(two_bin / "python", sys.executable)
    for tag, phase, want_no_exit, want_cleanup_interp in [
        ("no_exit_after_exit3", "no_exit_after_exit3", True, "python"),
        ("exit3_after_no_exit", "exit3_after_no_exit", False, "python3"),
    ]:
        cwd = tmp / ("w2a_two_phase_ws_" + tag)
        cwd.mkdir()
        dpath = str(tmp / ("gemini_cover_phase_" + tag))
        inp = {"tabId": 123, "outDir": str(tmp / ("w2a_two_phase_out_" + tag)), "mode": "raw", "prefix": "cover", "runnerPath": runner_path, "genId": "reg_gen_1", "browser": "chrome"}
        res = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inp), "REG_STAGE3": blocks[2], "PATH": str(two_bin), "REG_INIT_TWO_PHASE": phase, "REG_INIT_TWO_PHASE_DIR": dpath}, tmp, "stage3_w2a_" + tag, cwd=cwd)
        r, cmds = res["result"], res["bashCommands"]
        init_cmds = [c for c in cmds if " --init " in c]
        cleanup_cmds = [c for c in cmds if " --cleanup " in c]
        want_hex = dpath.encode("utf-8").hex()
        if r.get("ok") is not False or r.get("stage") != "init_failed":
            raise AssertionError(f"W2a #22 ({tag}): a failed fallback --init must end at init_failed: {r}")
        has_no_exit_msg = "receipt had no numeric exit code" in str(r.get("error", ""))
        if has_no_exit_msg != want_no_exit:
            raise AssertionError(f"W2a #22 ({tag}): the final error text must describe the LAST --init receipt only (no-numeric-exit-code expected={want_no_exit}): {r}")
        if [c.split(" ")[0] for c in init_cmds] != ["python3", "python"]:
            raise AssertionError(f"W2a #22 ({tag}): python3 failure must fall back to python exactly once: {cmds}")
        if (len(cleanup_cmds) != 1 or not cleanup_cmds[0].startswith(want_cleanup_interp + " ")
                or not cleanup_cmds[0].endswith(" --init-dir=" + want_hex)):
            raise AssertionError(f"W2a #22 ({tag}): cleanup must run once with the real cleanup interpreter ({want_cleanup_interp}) and still carry --init-dir: {cmds}")
        if res["writtenPaths"]:
            raise AssertionError(f"W2a #22 ({tag}): a failed --init must never write to the workspace: {res['writtenPaths']}")

    # --- W2a #23: all three runner_pending branches spread cleanupNote() and never run --cleanup ---
    ws1 = tmp / "w2a_bg1_ws"
    ws1.mkdir()
    inp_bg = {"tabId": 123, "outDir": str(tmp / "w2a_bg_out"), "mode": "raw", "prefix": "cover", "runnerPath": runner_path, "genId": "reg_gen_1", "browser": "chrome"}
    res_b1 = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inp_bg), "REG_STAGE3": blocks[2], "REG_BG_INIT": "1", "REG_BG_INIT_RESIDUAL": "1", "REG_BG_TASK_ID": "bg-init-res-7"}, tmp, "stage3_w2a_bg_init_res", cwd=ws1)
    r_b1 = res_b1["result"]
    if (r_b1.get("ok") is not False or r_b1.get("pending") is not True or r_b1.get("stage") != "runner_pending"
            or r_b1.get("taskId") != "bg-init-res-7" or r_b1.get("interpreter") != "python3"
            or r_b1.get("cleanupFailed") is not True
            or "residual: simulated residual from background --init" not in str(r_b1.get("cleanupError", ""))
            or "resumeHint" not in r_b1 or not r_b1.get("stateFile")
            or any(" --cleanup " in c for c in res_b1["bashCommands"])
            or sum(1 for c in res_b1["bashCommands"] if " --init " in c) != 1
            or res_b1["writtenPaths"]):
        raise AssertionError(f"W2a #23 (preferred --init background): runner_pending must spread cleanupNote() with the observed residual and never run --cleanup: {r_b1} {res_b1['bashCommands']}")
    ws2 = tmp / "w2a_bg2_ws"
    ws2.mkdir()
    res_b2 = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inp_bg), "REG_STAGE3": blocks[2], "PATH": str(two_bin), "REG_INIT_FAIL_FIRST": "1", "REG_BG_FALLBACK_INIT": "1", "REG_BG_FALLBACK_INIT_RESIDUAL": "1", "REG_BG_TASK_ID": "bg-init-fb-res-8"}, tmp, "stage3_w2a_bg_init_fb_res", cwd=ws2)
    r_b2 = res_b2["result"]
    ce_b2 = str(r_b2.get("cleanupError", ""))
    if (r_b2.get("ok") is not False or r_b2.get("pending") is not True or r_b2.get("stage") != "runner_pending"
            or r_b2.get("taskId") != "bg-init-fb-res-8" or r_b2.get("interpreter") != "python"
            or r_b2.get("cleanupFailed") is not True
            or "residual: private directory left behind after a failed --init: /tmp/gemini_cover_first_probe" not in ce_b2
            or "residual: simulated residual from background fallback --init" not in ce_b2
            or "resumeHint" not in r_b2 or not r_b2.get("stateFile")
            or any(" --cleanup " in c for c in res_b2["bashCommands"])
            or [c.split(" ")[0] for c in res_b2["bashCommands"] if " --init " in c] != ["python3", "python"]
            or res_b2["writtenPaths"]):
        raise AssertionError(f"W2a #23 (fallback --init background): both attempts' residuals must be reported through cleanupNote() and no --cleanup may run: {r_b2} {res_b2['bashCommands']}")
    rt3 = tmp / "w2a_bg3_tmp"
    rt3.mkdir()
    ws3 = tmp / "w2a_bg3_ws"
    ws3.mkdir()
    res_b3 = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inp_bg), "REG_STAGE3": blocks[2], "PATH": str(two_bin), "TMPDIR": str(rt3), "REG_INIT_FAIL_FIRST": "1", "REG_BG_RUN": "1", "REG_BG_TASK_ID": "bg-run-res-9"}, tmp, "stage3_w2a_bg_run_res", cwd=ws3)
    r_b3 = res_b3["result"]
    if (r_b3.get("ok") is not False or r_b3.get("pending") is not True or r_b3.get("stage") != "runner_pending"
            or r_b3.get("taskId") != "bg-run-res-9" or r_b3.get("cleanupFailed") is not True
            or "residual: private directory left behind after a failed --init: /tmp/gemini_cover_first_probe" not in str(r_b3.get("cleanupError", ""))
            or "resumeHint" not in r_b3 or "run_config.json" not in str(r_b3.get("configPath", ""))
            or any(" --cleanup " in c for c in res_b3["bashCommands"])
            or sum(1 for c in res_b3["bashCommands"] if " --init " in c) != 2
            or sum(1 for c in res_b3["bashCommands"] if " --run " in c) != 1):
        raise AssertionError(f"W2a #23 (--run background after fallback init residual): runner_pending must report the init residual via cleanupNote() and never run --cleanup: {r_b3} {res_b3['bashCommands']}")

    # --- W2a #21: data continuation of a finished background --init (inputs.resumeInit) ---
    rb_bin = tmp / "w2a_resume_bin"
    rb_bin.mkdir()
    _write_fake_interp(rb_bin / "python3", sys.executable)
    _write_fake_interp(rb_bin / "python", sys.executable)

    def make_bg_init(ws: Path, tdir: Path, state_rel: str) -> tuple:
        ws.mkdir(parents=True, exist_ok=True)
        tdir.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env["TMPDIR"] = str(tdir)
        sp = subprocess.run([sys.executable, "-I", runner_path, "--init", state_rel], cwd=str(ws), env=env, capture_output=True, text=True, timeout=120)
        if sp.returncode != 0:
            raise AssertionError(f"W2a fixture: real runner --init failed: {sp.returncode} {sp.stdout} {sp.stderr}")
        line = [ln for ln in sp.stdout.splitlines() if ln.strip().startswith("{")][-1]
        o = json.loads(line)
        return o["tmpDir"], o["tmpB64"]

    def resume_case(tag: str, resume_init: dict, ws: Path, tdir: Path, qmode: str | None, extra: dict | None = None) -> dict:
        inp = {"tabId": 123, "outDir": str(tmp / ("w2a_resume_out_" + tag)), "mode": "raw", "prefix": "cover", "runnerPath": runner_path, "genId": "reg_gen_1", "browser": "chrome", "resumeInit": resume_init}
        env = {"REG_INPUTS": json.dumps(inp), "REG_STAGE3": blocks[2], "PATH": str(rb_bin), "TMPDIR": str(tdir)}
        if qmode is not None:
            env["REG_TASK_QUERY_MODE"] = qmode
        if extra:
            env.update(extra)
        return run_node(node, NODE_HARNESS, env, tmp, "stage3_w2a_resume_" + tag, cwd=ws)

    # success: finished task -> direct --run with --init-dir and the recorded state file, zero leftovers
    ws = tmp / "w2a_res_ok_ws"
    tt = tmp / "w2a_res_ok_tmp"
    state_rel = ".__gemini_cover_run_resok_abc123.state.json"
    td, tb = make_bg_init(ws, tt, state_rel)
    res = resume_case("ok", {"taskId": "res-ok-1", "stateFile": state_rel, "interpreter": "python3", "tmpDir": td, "tmpB64": tb}, ws, tt, "succeeded")
    r, cmds = res["result"], res["bashCommands"]
    run_cmds = [c for c in cmds if " --run " in c]
    files = (r.get("result") or {}).get("files") or []
    if (r.get("ok") is not True or r.get("interpreter") != "python3"
            or res["taskQueryCalls"] != ["res-ok-1"]
            or any(" --init " in c or " --cleanup " in c for c in cmds)
            or len(run_cmds) != 1 or not run_cmds[0].endswith(" --init-dir=" + td.encode("utf-8").hex())
            or state_rel not in run_cmds[0]
            or not files or not all(Path(f["file"]).is_file() for f in files)
            or Path(td).exists() or (ws / state_rel).exists() or res["leftoverTemp"]):
        raise AssertionError(f"W2a resume success: a finished background --init must resume directly with --run carrying --init-dir and the recorded state file: {r} {cmds}")

    # running/queued/unknown -> runner_pending with zero writes / zero init / zero cleanup
    ws = tmp / "w2a_res_run_ws"
    tt = tmp / "w2a_res_run_tmp"
    state_rel = ".__gemini_cover_run_resrun_abc124.state.json"
    td, tb = make_bg_init(ws, tt, state_rel)
    res = resume_case("running", {"taskId": "res-run-2", "stateFile": state_rel, "interpreter": "python3", "tmpDir": td, "tmpB64": tb}, ws, tt, "running")
    r, cmds = res["result"], res["bashCommands"]
    if (r.get("ok") is not False or r.get("pending") is not True or r.get("stage") != "runner_pending"
            or r.get("taskId") != "res-run-2" or r.get("stateFile") != state_rel or r.get("interpreter") != "python3"
            or "resumeHint" not in r or "resumeInit" not in str(r.get("resumeHint", ""))
            or "do NOT re-run Stage 3" not in str(r.get("error", ""))
            or res["writtenPaths"] or any((" --init " in c or " --run " in c or " --cleanup " in c) for c in cmds)
            or not (ws / state_rel).is_file() or not Path(td).is_dir()):
        raise AssertionError(f"W2a resume running: a still-running background task must return runner_pending with zero writes/init/cleanup and keep the pending state intact: {r} {cmds}")

    # task_query unavailable -> structured resume_unverified, zero writes / zero init / zero cleanup, no retry
    ws = tmp / "w2a_res_unavail_ws"
    tt = tmp / "w2a_res_unavail_tmp"
    state_rel = ".__gemini_cover_run_resuna_abc125.state.json"
    td, tb = make_bg_init(ws, tt, state_rel)
    res = resume_case("unavailable", {"taskId": "res-una-3", "stateFile": state_rel, "interpreter": "python3", "tmpDir": td, "tmpB64": tb}, ws, tt, "unavailable")
    r, cmds = res["result"], res["bashCommands"]
    if (r.get("ok") is not False or r.get("stage") != "resume_unverified" or r.get("code") != "task_query_unavailable"
            or res["writtenPaths"] or any((" --init " in c or " --run " in c or " --cleanup " in c) for c in cmds)
            or not (ws / state_rel).is_file() or not Path(td).is_dir()):
        raise AssertionError(f"W2a resume unavailable: a host without tools.task_query must return resume_unverified with zero writes/init/cleanup: {r} {cmds}")

    # task_query error / missing status -> resume_unverified (task not found), zero writes, no raw tool text leak
    for qm in ("nostatus", "error", "throw"):
        ws = tmp / ("w2a_res_q_" + qm + "_ws")
        tt = tmp / ("w2a_res_q_" + qm + "_tmp")
        state_rel = ".__gemini_cover_run_resq" + qm[:2] + "_abc126.state.json"
        td, tb = make_bg_init(ws, tt, state_rel)
        res = resume_case("q_" + qm, {"taskId": "res-q-4", "stateFile": state_rel, "interpreter": "python3", "tmpDir": td, "tmpB64": tb}, ws, tt, qm)
        r, cmds = res["result"], res["bashCommands"]
        if (r.get("ok") is not False or r.get("stage") != "resume_unverified" or r.get("code") != "task_query_failed"
                or "SECRET_TASK" in json.dumps(r)
                or res["writtenPaths"] or any((" --init " in c or " --run " in c or " --cleanup " in c) for c in cmds)
                or not (ws / state_rel).is_file() or not Path(td).is_dir()):
            raise AssertionError(f"W2a resume query ({qm}): an unverifiable/refused task query must return resume_unverified with zero writes/init/cleanup: {r} {cmds}")

    # malformed resumeInit (empty taskId / unsafe stateFile) -> resume_unverified, zero writes/init/cleanup
    ws = tmp / "w2a_res_invalid_ws"
    ws.mkdir()
    tt = tmp / "w2a_res_invalid_tmp"
    tt.mkdir()
    for tag, bad in [("empty_task", {"taskId": "", "stateFile": ".__gemini_cover_run_a_b.state.json", "interpreter": "python3", "tmpDir": "/tmp/x", "tmpB64": "/tmp/x/cover_b64.txt"}),
                     ("unsafe_state", {"taskId": "t", "stateFile": "../x.state.json", "interpreter": "python3", "tmpDir": "/tmp/x", "tmpB64": "/tmp/x/cover_b64.txt"})]:
        res = resume_case("invalid_" + tag, bad, ws, tt, "succeeded")
        r, cmds = res["result"], res["bashCommands"]
        if (r.get("ok") is not False or r.get("stage") != "resume_unverified" or r.get("code") != "resume_invalid"
                or res["writtenPaths"] or any((" --init " in c or " --run " in c or " --cleanup " in c) for c in cmds)
                or res.get("taskQueryCalls")):
            raise AssertionError(f"W2a resume invalid ({tag}): malformed resumeInit data must be refused at resume_unverified before any query/write/init: {r} {cmds}")

    # failed/canceled task -> bound cleanup of that directory succeeds, then a fresh --init/--run
    for qm in ("failed", "canceled"):
        ws = tmp / ("w2a_res_t_" + qm + "_ws")
        tt = tmp / ("w2a_res_t_" + qm + "_tmp")
        state_rel = ".__gemini_cover_run_rest" + qm[:2] + "_abc127.state.json"
        td, tb = make_bg_init(ws, tt, state_rel)
        res = resume_case("task_" + qm, {"taskId": "res-t-" + qm, "stateFile": state_rel, "interpreter": "python3", "tmpDir": td, "tmpB64": tb}, ws, tt, qm)
        r, cmds = res["result"], res["bashCommands"]
        cl_cmds = [c for c in cmds if " --cleanup " in c]
        init_cmds = [c for c in cmds if " --init " in c]
        run_cmds = [c for c in cmds if " --run " in c]
        want_hex = td.encode("utf-8").hex()
        if (r.get("ok") is not True or len(cl_cmds) != 1 or len(init_cmds) != 1 or len(run_cmds) != 1
                or not cl_cmds[0].endswith(" --init-dir=" + want_hex) or state_rel not in cl_cmds[0]
                or state_rel in run_cmds[0]
                or not (cmds.index(cl_cmds[0]) < cmds.index(init_cmds[0]) < cmds.index(run_cmds[0]))
                or Path(td).exists() or (ws / state_rel).exists()):
            raise AssertionError(f"W2a resume task {qm}: a failed/canceled task must run the bound --cleanup first and only then a fresh --init/--run: {r} {cmds}")

    # tmpDir not a direct child of the system temp dir -> never --run; bound cleanup fails -> cleanupFailed, no re-init
    ws = tmp / "w2a_res_baddir_ws"
    tt = tmp / "w2a_res_baddir_tmp"
    state_rel = ".__gemini_cover_run_resbad_abc128.state.json"
    td, tb = make_bg_init(ws, tt, state_rel)
    bad_dir = tmp / "gemini_cover_not_a_direct_temp_child"
    bad_dir.mkdir()
    res = resume_case("bad_tmpdir", {"taskId": "res-bad-4", "stateFile": state_rel, "interpreter": "python3", "tmpDir": str(bad_dir), "tmpB64": str(bad_dir / "cover_b64.txt")}, ws, tt, "succeeded")
    r, cmds = res["result"], res["bashCommands"]
    cl_cmds = [c for c in cmds if " --cleanup " in c]
    if (r.get("ok") is not False or r.get("stage") != "resume_cleanup_failed" or r.get("cleanupFailed") is not True
            or any((" --init " in c or " --run " in c) for c in cmds)
            or len(cl_cmds) != 1 or not cl_cmds[0].endswith(" --init-dir=" + str(bad_dir).encode("utf-8").hex())
            or res["writtenPaths"] or not Path(td).is_dir() or not (ws / state_rel).is_file()):
        raise AssertionError(f"W2a resume bad tmpDir: an untrusted tmpDir must never --run, must bind cleanup to it and report cleanupFailed without re-init: {r} {cmds}")

    # state token mismatch -> never --run; bound cleanup refuses (residual) -> cleanupFailed, no re-init, files kept
    ws = tmp / "w2a_res_token_ws"
    tt = tmp / "w2a_res_token_tmp"
    state_rel = ".__gemini_cover_run_restok_abc129.state.json"
    td, tb = make_bg_init(ws, tt, state_rel)
    sp_path = ws / state_rel
    sj = json.loads(sp_path.read_text(encoding="utf-8"))
    sj["token"] = "0" * 32
    sp_path.write_text(json.dumps(sj), encoding="utf-8")
    res = resume_case("token_mismatch", {"taskId": "res-tok-5", "stateFile": state_rel, "interpreter": "python3", "tmpDir": td, "tmpB64": tb}, ws, tt, "succeeded")
    r, cmds = res["result"], res["bashCommands"]
    if (r.get("ok") is not False or r.get("stage") != "resume_cleanup_failed" or r.get("cleanupFailed") is not True
            or "owner token mismatch" not in str(r.get("cleanupError", ""))
            or any((" --init " in c or " --run " in c) for c in cmds)
            or res["writtenPaths"] or not Path(td).is_dir() or not sp_path.is_file()):
        raise AssertionError(f"W2a resume token mismatch: a state/owner token mismatch must never --run and must report cleanupFailed without re-init: {r} {cmds}")

    # tmpB64 path mismatch -> bound cleanup succeeds, then a fresh --init/--run (never a direct --run with the bad path)
    ws = tmp / "w2a_res_badb64_ws"
    tt = tmp / "w2a_res_badb64_tmp"
    state_rel = ".__gemini_cover_run_resb64_abc130.state.json"
    td, tb = make_bg_init(ws, tt, state_rel)
    wrong_b64 = td + "/other_b64.txt"
    res = resume_case("bad_tmpb64", {"taskId": "res-b64-6", "stateFile": state_rel, "interpreter": "python3", "tmpDir": td, "tmpB64": wrong_b64}, ws, tt, "succeeded")
    r, cmds = res["result"], res["bashCommands"]
    cl_cmds = [c for c in cmds if " --cleanup " in c]
    init_cmds = [c for c in cmds if " --init " in c]
    run_cmds = [c for c in cmds if " --run " in c]
    if (r.get("ok") is not True or len(cl_cmds) != 1 or len(init_cmds) != 1 or len(run_cmds) != 1
            or not cl_cmds[0].endswith(" --init-dir=" + td.encode("utf-8").hex())
            or not (cmds.index(cl_cmds[0]) < cmds.index(init_cmds[0]) < cmds.index(run_cmds[0]))
            or wrong_b64 in res["writtenPaths"] or state_rel in run_cmds[0]
            or Path(td).exists() or (ws / state_rel).exists()):
        raise AssertionError(f"W2a resume tmpB64 mismatch: a mismatched tmpB64 must go through the bound cleanup then a fresh --init/--run and never --run directly: {r} {cmds} {res['writtenPaths']}")

    # tool-layer cleanup refusal in the resume fallback -> cleanupFailed, never re-init
    ws = tmp / "w2a_res_cldecl_ws"
    tt = tmp / "w2a_res_cldecl_tmp"
    state_rel = ".__gemini_cover_run_rescld_abc131.state.json"
    td, tb = make_bg_init(ws, tt, state_rel)
    res = resume_case("cleanup_declined", {"taskId": "res-cld-7", "stateFile": state_rel, "interpreter": "python3", "tmpDir": td, "tmpB64": tb}, ws, tt, "failed", extra={"REG_CLEANUP_DECLINED": "1"})
    r, cmds = res["result"], res["bashCommands"]
    if (r.get("ok") is not False or r.get("stage") != "resume_cleanup_failed" or r.get("cleanupFailed") is not True
            or "cleanup was refused at the tool layer" not in str(r.get("cleanupError", ""))
            or any((" --init " in c or " --run " in c) for c in cmds)
            or res["writtenPaths"] or not Path(td).is_dir() or not (ws / state_rel).is_file()):
        raise AssertionError(f"W2a resume cleanup refusal: a refused bound cleanup must report cleanupFailed and never re-init: {r} {cmds}")

    return {
        "scanJsonSpansResidualOnly": True,
        "outDirResidualColonOk": True,
        "fallbackReceiptNormalized": True,
        "bgPendingCleanupNote3": True,
        "resumeSuccessRun": True,
        "resumeRunningPendingZeroWrite": True,
        "resumeTaskQueryUnavailable": True,
        "resumeQueryFailuresZeroWrite": True,
        "resumeInvalidRefused": True,
        "resumeFailedTaskCleanupThenInit": True,
        "resumeBadTmpDirNoRunNoInit": True,
        "resumeTokenMismatchNoInit": True,
        "resumeBadTmpB64CleanupThenInit": True,
        "resumeCleanupRefusalNoInit": True,
    }

W2B_PNG_DATA_URL = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


def _w2b_write_cover_stub(dst: Path, real_cover: Path) -> None:
    """Write the test-only cover_tools stub: it loads the real cover_tools module and patches safe_save (or im.save)
    per REG_W2B_STUB_MODE so the real output plan / cleanup code runs while the child hangs or swaps a file."""
    dst.write_text(
        "import importlib.util, os, sys, time\n"
        "sys.dont_write_bytecode = True\n"
        f"spec = importlib.util.spec_from_file_location('cover_tools_real', {str(real_cover)!r})\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "sys.modules['cover_tools_real'] = mod\n"
        "spec.loader.exec_module(mod)\n"
        "mode = os.environ.get('REG_W2B_STUB_MODE', '')\n"
        "marker = os.environ.get('REG_W2B_MARKER', '')\n"
        "def _hang():\n"
        "    while True:\n"
        "        try:\n"
        "            time.sleep(0.05)\n"
        "        except BaseException:\n"
        "            pass\n"
        "real_safe = mod.safe_save\n"
        "if mode == 'replace_temp':\n"
        "    def wrap_replace(im, target, fmt, *a, **k):\n"
        "        orig_save = im.save\n"
        "        done = {'v': False}\n"
        "        def save_replacer(*sa, **sk):\n"
        "            orig_save(*sa, **sk)\n"
        "            if not done['v']:\n"
        "                done['v'] = True\n"
        "                parent = os.path.dirname(str(target))\n"
        "                base = os.path.basename(str(target))\n"
        "                for n in os.listdir(parent):\n"
        "                    if n.startswith('.' + base + '.') and n.endswith('.part'):\n"
        "                        p = os.path.join(parent, n)\n"
        "                        os.unlink(p)\n"
        "                        with open(p, 'wb') as f:\n"
        "                            f.write(b'FOREIGN-PART-REPLACED')\n"
        "        im.save = save_replacer\n"
        "        return real_safe(im, target, fmt, *a, **k)\n"
        "    mod.safe_save = wrap_replace\n"
        "elif mode == 'hang_after_reserve':\n"
        "    def hang_save(im, target, fmt, *a, **k):\n"
        "        _hang()\n"
        "    mod.safe_save = hang_save\n"
        "elif mode == 'hang_after_partial':\n"
        "    st = {'n': 0}\n"
        "    def wrap_partial(im, target, fmt, *a, **k):\n"
        "        st['n'] += 1\n"
        "        if st['n'] >= 2:\n"
        "            orig_save = im.save\n"
        "            def slow_save(*sa, **sk):\n"
        "                orig_save(*sa, **sk)\n"
        "                _hang()\n"
        "            im.save = slow_save\n"
        "        return real_safe(im, target, fmt, *a, **k)\n"
        "    mod.safe_save = wrap_partial\n"
        "elif mode == 'replace_placeholder_then_hang':\n"
        "    def replace_save(im, target, fmt, *a, **k):\n"
        "        try:\n"
        "            os.unlink(str(target))\n"
        "        except OSError:\n"
        "            pass\n"
        "        with open(str(target), 'wb') as f:\n"
        "            f.write(b'FOREIGN-REPLACED-PLACEHOLDER')\n"
        "        _hang()\n"
        "    mod.safe_save = replace_save\n"
        "elif mode == 'sigterm_grace':\n"
        "    st = {'n': 0}\n"
        "    def wrap_sigterm(im, target, fmt, *a, **k):\n"
        "        st['n'] += 1\n"
        "        if st['n'] == 2:\n"
        "            orig_save = im.save\n"
        "            def slow_sigterm(*sa, **sk):\n"
        "                orig_save(*sa, **sk)\n"
        "                if marker:\n"
        "                    with open(marker, 'w') as f:\n"
        "                        f.write('1')\n"
        "                time.sleep(120)\n"
        "            im.save = slow_sigterm\n"
        "        return real_safe(im, target, fmt, *a, **k)\n"
        "    mod.safe_save = wrap_sigterm\n"
        "rc = mod.main()\n"
        "if marker:\n"
        "    try:\n"
        "        with open(marker + '.exit', 'w') as f:\n"
        "            f.write(str(rc))\n"
        "    except Exception:\n"
        "        pass\n"
        "sys.exit(rc)\n",
        encoding="utf-8",
    )


def run_v1220_w2b_cover_tools_check(skill_dir: Path, tmp: Path) -> dict:
    """v1.2.20 W2b (#3 + output plan journal + SIGTERM): a .part temp file replaced before commit is preserved and
    reported as residualTemp; the journal is written only inside the verified private dir (0600) and records committed /
    placeholder / temp identities; on SIGTERM cover_tools unwinds its own cleanup and prints a partial receipt."""
    import shutil as _shutil
    import signal as _signal
    import time as _time
    cover_tools = skill_dir / "scripts" / "cover_tools.py"
    runner = skill_dir / "scripts" / "stage3_runner.py"
    src_png = tmp / "w2b_src.png"
    Image.new("RGB", (64, 64), (7, 8, 9)).save(src_png)
    stub = tmp / "w2b_cover_stub.py"
    _w2b_write_cover_stub(stub, cover_tools)
    base_env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    base_env.pop("PYTHONPATH", None)

    # --- safe_save: the .part temp file is replaced before commit -> the replacement survives and the receipt reports it
    rt_out = tmp / "w2b_replace_temp_out"
    rt_out.mkdir()
    env = dict(base_env, REG_W2B_STUB_MODE="replace_temp")
    proc = subprocess.run([sys.executable, "-B", str(stub), f"--png={src_png}", f"--out-dir={rt_out}", "--mode=raw"], capture_output=True, text=True, env=env, timeout=60)
    if proc.returncode != 1:
        raise AssertionError(f"W2b #3: a replaced temp file must fail with exit 1: rc={proc.returncode} out={proc.stdout!r} err={proc.stderr!r}")
    receipt = json.loads(proc.stdout.strip().splitlines()[-1])
    part_files = [p for p in rt_out.iterdir() if p.name.endswith(".part")]
    if len(part_files) != 1 or part_files[0].read_bytes() != b"FOREIGN-PART-REPLACED":
        raise AssertionError(f"W2b #3: a temp file replaced before commit must be preserved untouched (never unlinked by name): {[(p.name, p.stat().st_size) for p in rt_out.iterdir()]}")
    if receipt.get("ok") is not False or "replaced or is not the file that was written" not in str(receipt.get("error", "")):
        raise AssertionError(f"W2b #3: the replaced temp file must still refuse the commit: {receipt}")
    if "residualTemp" not in receipt or "temporary output file" not in str(receipt.get("residualTemp", "")):
        raise AssertionError(f"W2b #3: the failure receipt must report the preserved foreign temp as residualTemp: {receipt}")
    if "FOREIGN-PART-REPLACED" in json.dumps(receipt) or (rt_out / "cover.png").exists():
        raise AssertionError(f"W2b #3: the receipt must not echo foreign content and no output may be committed: {receipt}")

    # --- a --journal outside the verified private temp dir is refused before anything is written
    bad_j = tmp / "w2b_bad_journal_out"
    bad_j.mkdir()
    env = dict(base_env, REG_W2B_STUB_MODE="")
    proc = subprocess.run([sys.executable, "-B", str(stub), f"--png={src_png}", f"--out-dir={bad_j}", "--mode=raw", f"--journal={bad_j / 'out_plan.json'}"], capture_output=True, text=True, env=env, timeout=60)
    bad_rec = json.loads(proc.stdout.strip().splitlines()[-1])
    if proc.returncode != 1 or bad_rec.get("ok") is not False or "verified private temp directory" not in str(bad_rec.get("error", "")) or (bad_j / "out_plan.json").exists() or [p.name for p in bad_j.iterdir() if not p.name.startswith(".gemini-cover-")]:
        raise AssertionError(f"W2b journal: --journal outside the verified private dir must be refused with nothing written to outDir: rc={proc.returncode} {bad_rec} {[p.name for p in bad_j.iterdir()]}")

    # --- SIGTERM: the child unwinds its cleanup, removes placeholders/.part by identity and prints a partial receipt
    ws = tmp / "w2b_sigterm_ws"
    ws.mkdir()
    probe_tmp = tmp / "w2b_sigterm_tmp"
    probe_tmp.mkdir()
    state_rel = ".__gemini_cover_run_w2bsig.state.json"
    init_env = dict(base_env, TMPDIR=str(probe_tmp))
    init_p = subprocess.run([sys.executable, "-I", str(runner), "--init", state_rel], cwd=str(ws), env=init_env, capture_output=True, text=True, timeout=60)
    init_obj = None
    for ln in init_p.stdout.splitlines():
        if ln.strip().startswith("{"):
            try:
                init_obj = json.loads(ln)
            except Exception:
                pass
    if init_p.returncode != 0 or not init_obj or not init_obj.get("tmpDir"):
        raise AssertionError(f"W2b SIGTERM fixture: real runner --init failed: {init_p.returncode} {init_p.stdout!r} {init_p.stderr!r}")
    tmp_dir = Path(init_obj["tmpDir"])
    journal_path = tmp_dir / "out_plan.json"
    st_out = tmp / "w2b_sigterm_out"
    marker = tmp / "w2b_sigterm_marker"
    env = dict(base_env, TMPDIR=str(probe_tmp), REG_W2B_STUB_MODE="sigterm_grace", REG_W2B_MARKER=str(marker))
    child = subprocess.Popen([sys.executable, "-B", str(stub), f"--png={src_png}", f"--out-dir={st_out}", "--mode=wechat", f"--journal={journal_path}"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    try:
        for _ in range(200):
            if marker.exists():
                break
            _time.sleep(0.05)
        if not marker.exists():
            child.kill()
            raise AssertionError("W2b SIGTERM fixture: the child never reached the second save")
        child.send_signal(_signal.SIGTERM)
        try:
            so, se = child.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            raise AssertionError("W2b SIGTERM: cover_tools did not exit within the grace period after SIGTERM (no SIGTERM handler?)")
        if child.returncode != 1:
            raise AssertionError(f"W2b SIGTERM: cover_tools must handle SIGTERM itself and exit 1 with a partial receipt (default kill leaves rc=-15 and no receipt): rc={child.returncode} out={so!r} err={se!r}")
        rec_lines = [ln for ln in so.splitlines() if ln.strip().startswith("{")]
        if len(rec_lines) != 1:
            raise AssertionError(f"W2b SIGTERM: exactly one JSON receipt expected: out={so!r} err={se!r}")
        srec = json.loads(rec_lines[-1])
        if srec.get("ok") is not False or srec.get("partial") is not True or [Path(x["file"]).name for x in srec.get("files", [])] != ["cover.png"] or "SIGTERM" not in str(srec.get("error", "")):
            raise AssertionError(f"W2b SIGTERM: the receipt must be ok=false, partial=true, files=[cover.png] and name SIGTERM: {srec}")
        if "residualTemp" in srec:
            raise AssertionError(f"W2b SIGTERM: the child's own .part temp file must be removed by identity, not reported residual: {srec}")
        visible = sorted(p.name for p in st_out.iterdir() if not p.name.startswith(".gemini-cover-"))
        if visible != ["cover.png"] or any(p.name.endswith(".part") for p in st_out.iterdir()):
            raise AssertionError(f"W2b SIGTERM: uncommitted placeholders and the .part file must be released, leaving only cover.png: {sorted(p.name for p in st_out.iterdir())}")
        if (st_out / "cover.png").stat().st_size <= 0 or Image.open(st_out / "cover.png").size != (64, 64):
            raise AssertionError("W2b SIGTERM: the committed cover.png must stay intact")
        # the journal lives inside the private dir only, is 0600 and recorded identities/commit state
        if (st_out / "out_plan.json").exists():
            raise AssertionError("W2b journal: out_plan.json must never be written into outDir")
        jst = os.lstat(journal_path)
        if not stat.S_ISREG(jst.st_mode) or stat.S_IMODE(jst.st_mode) != 0o600:
            raise AssertionError(f"W2b journal: out_plan.json must be a private 0600 regular file: {oct(jst.st_mode)}")
        jd = json.loads(journal_path.read_text(encoding="utf-8"))
        items = jd.get("items") or []
        if jd.get("outDir") != str(st_out.resolve()) or len(items) != 3:
            raise AssertionError(f"W2b journal: outDir/items mismatch: {jd}")
        if items[0].get("committed") is not True or items[0].get("temp") is not None or items[0].get("kind") != "png" or items[0].get("nameSuffix") != "":
            raise AssertionError(f"W2b journal: the committed png must be recorded as committed with no temp: {items[0]}")
        ph = items[1].get("placeholder")
        if items[1].get("committed") is not False or not isinstance(ph, dict) or not isinstance(ph.get("dev"), int) or not isinstance(ph.get("ino"), int) or items[1].get("temp") is not None:
            raise AssertionError(f"W2b journal: an uncommitted item must record its placeholder (dev,ino) and clear the temp after cleanup: {items[1]}")
        if items[2].get("committed") is not False or not isinstance(items[2].get("placeholder"), dict):
            raise AssertionError(f"W2b journal: the third reserved placeholder must be recorded uncommitted: {items[2]}")
    finally:
        _shutil.rmtree(tmp_dir, ignore_errors=True)

    return {
        "replacedTempPreservedAndReported": True,
        "journalOutsidePrivateDirRefused": True,
        "sigtermUnwindsCleanupWithPartialReceipt": True,
        "journalPrivateInsidePrivateDir": True,
        "journalRecordsIdentitiesAndCommits": True,
    }


def run_v1220_w2b_runner_timeout_check(skill_dir: Path, tmp: Path) -> dict:
    """v1.2.20 W2b (#24-26): real-subprocess decode timeouts. The installed runner source is copied with only its
    timeout/grace constants shortened and next to a stub cover_tools.py that loads the real cover_tools module and hangs
    (or replaces a file), so the runner must SIGTERM, wait the grace period, kill, then read the journal inside the
    private dir and clean uncommitted placeholders/.part files strictly by (dev, ino) identity."""
    real_runner = skill_dir / "scripts" / "stage3_runner.py"
    real_cover = skill_dir / "scripts" / "cover_tools.py"
    runner_text = real_runner.read_text(encoding="utf-8")
    if "timeout=240" not in runner_text or "DECODE_GRACE_SECONDS = 10" not in runner_text:
        raise AssertionError("W2b runner must keep timeout=240 and DECODE_GRACE_SECONDS = 10")
    fast_text = runner_text.replace("timeout=240", "timeout=2", 1).replace("DECODE_GRACE_SECONDS = 10", "DECODE_GRACE_SECONDS = 2", 1)
    if "timeout=2" not in fast_text or "DECODE_GRACE_SECONDS = 2" not in fast_text or "timeout=240" in fast_text:
        raise AssertionError("W2b test fixture could not shorten the runner timeout constants")
    fake_scripts = tmp / "w2b_fake_skill" / "scripts"
    fake_scripts.mkdir(parents=True)
    fake_runner = fake_scripts / "stage3_runner.py"
    fake_runner.write_text(fast_text, encoding="utf-8")
    _w2b_write_cover_stub(fake_scripts / "cover_tools.py", real_cover)

    def run_case(tag: str, stub_mode: str, out_mode: str) -> dict:
        ws = tmp / ("w2b_rt_ws_" + tag)
        ws.mkdir()
        probe_tmp = tmp / ("w2b_rt_tmp_" + tag)
        probe_tmp.mkdir()
        out_dir = tmp / ("w2b_rt_out_" + tag)
        state_rel = ".__gemini_cover_run_w2b" + tag + ".state.json"
        marker = tmp / ("w2b_rt_marker_" + tag)
        env = dict(os.environ, TMPDIR=str(probe_tmp), PYTHONDONTWRITEBYTECODE="1", REG_W2B_STUB_MODE=stub_mode, REG_W2B_MARKER=str(marker))
        env.pop("PYTHONPATH", None)
        init_p = subprocess.run([sys.executable, "-I", str(fake_runner), "--init", state_rel], cwd=str(ws), env=env, capture_output=True, text=True, timeout=60)
        init_obj = None
        for ln in init_p.stdout.splitlines():
            if ln.strip().startswith("{"):
                try:
                    init_obj = json.loads(ln)
                except Exception:
                    pass
        if init_p.returncode != 0 or not init_obj or init_obj.get("ok") is not True or not init_obj.get("tmpDir"):
            raise AssertionError(f"W2b runner timeout fixture ({tag}): --init failed: {init_p.returncode} {init_p.stdout!r} {init_p.stderr!r}")
        tmp_dir = Path(init_obj["tmpDir"])
        tmp_b64 = Path(init_obj["tmpB64"])
        tmp_b64.write_text(W2B_PNG_DATA_URL, encoding="utf-8")
        cfg_path = tmp_dir / "run_config.json"
        cfg_path.write_text(json.dumps({"tmpB64": str(tmp_b64), "tmpDir": str(tmp_dir), "outDir": str(out_dir), "mode": out_mode, "prefix": "cover", "overwrite": False}), encoding="utf-8")
        exp_hex = str(tmp_dir).encode("utf-8").hex()
        run_p = subprocess.run([sys.executable, "-I", str(fake_runner), "--run", str(cfg_path), state_rel, "--init-dir=" + exp_hex], cwd=str(ws), env=env, capture_output=True, text=True, timeout=60)
        receipts = []
        for ln in run_p.stdout.splitlines():
            if ln.strip().startswith("{"):
                try:
                    receipts.append(json.loads(ln))
                except Exception:
                    pass
        return {"rc": run_p.returncode, "receipts": receipts, "stdout": run_p.stdout, "stderr": run_p.stderr, "out_dir": out_dir, "tmp_dir": tmp_dir, "cfg_path": cfg_path, "ws": ws, "state_rel": state_rel, "marker": marker}

    def assert_timeout_receipt(res: dict, tag: str) -> dict:
        if res["rc"] != 7:
            raise AssertionError(f"W2b runner timeout ({tag}): runner must exit 7: rc={res['rc']} out={res['stdout']!r} err={res['stderr']!r}")
        if len(res["receipts"]) != 1:
            raise AssertionError(f"W2b runner timeout ({tag}): exactly one JSON receipt expected: {res['receipts']} out={res['stdout']!r}")
        rec = res["receipts"][0]
        if rec.get("ok") is not False or rec.get("error") != "decode timed out after 240s":
            raise AssertionError(f"W2b runner timeout ({tag}): the legacy timeout fields must be preserved: {rec}")
        for key in ("partial", "files", "residual"):
            if key not in rec:
                raise AssertionError(f"W2b runner timeout ({tag}): receipt must add '{key}': {rec}")
        if not isinstance(rec["partial"], bool) or not isinstance(rec["files"], list) or not isinstance(rec["residual"], list) or not all(isinstance(x, str) for x in rec["residual"]):
            raise AssertionError(f"W2b runner timeout ({tag}): partial/files/residual must be typed (residual as strings): {rec}")
        if res["tmp_dir"].exists() or res["cfg_path"].exists() or (res["ws"] / res["state_rel"]).exists():
            raise AssertionError(f"W2b runner timeout ({tag}): the finally block must still clean state/config/private dir: dir={res['tmp_dir'].exists()} cfg={res['cfg_path'].exists()} state={(res['ws'] / res['state_rel']).exists()}")
        return rec

    # 1) timeout after the placeholders were reserved (journal written, nothing committed): all 0-byte placeholders cleaned
    r1 = run_case("reserve", "hang_after_reserve", "raw")
    rec1 = assert_timeout_receipt(r1, "reserve")
    if rec1["partial"] is not False or rec1["files"] != [] or rec1["residual"] != []:
        raise AssertionError(f"W2b runner timeout (reserve): reserved placeholders must be cleaned by identity and nothing reported committed: {rec1}")
    leftovers1 = sorted(p.name for p in r1["out_dir"].iterdir() if not p.name.startswith(".gemini-cover-"))
    if leftovers1 or any(p.name.endswith(".part") for p in r1["out_dir"].iterdir()) or any(p.stat().st_size == 0 for p in r1["out_dir"].iterdir() if not p.name.startswith(".gemini-cover-")):
        raise AssertionError(f"W2b runner timeout (reserve): outDir must not keep 0-byte placeholders or .part files: {sorted(p.name for p in r1['out_dir'].iterdir())}")

    # 2) timeout after a partial commit (png committed, jpg900 hung after its .part existed, jpgbig only a placeholder)
    r2 = run_case("partial", "hang_after_partial", "wechat")
    rec2 = assert_timeout_receipt(r2, "partial")
    if rec2["partial"] is not True or [x.get("file") for x in rec2["files"]] != [str(r2["out_dir"] / "cover.png")] or rec2["residual"] != []:
        raise AssertionError(f"W2b runner timeout (partial): the committed png must be kept and reported in files with partial=true, the rest cleaned: {rec2}")
    leftovers2 = sorted(p.name for p in r2["out_dir"].iterdir() if not p.name.startswith(".gemini-cover-"))
    if leftovers2 != ["cover.png"] or any(p.name.endswith(".part") for p in r2["out_dir"].iterdir()):
        raise AssertionError(f"W2b runner timeout (partial): uncommitted placeholders/.part must be removed by identity, leaving only cover.png: {sorted(p.name for p in r2['out_dir'].iterdir())}")
    if (r2["out_dir"] / "cover.png").stat().st_size <= 0 or Image.open(r2["out_dir"] / "cover.png").size != (1, 1):
        raise AssertionError("W2b runner timeout (partial): the committed cover.png must stay whole")

    # 3) a placeholder replaced on disk (identity mismatch) must be preserved and reported as residual, never deleted
    r3 = run_case("identity", "replace_placeholder_then_hang", "raw")
    rec3 = assert_timeout_receipt(r3, "identity")
    foreign = r3["out_dir"] / "cover.png"
    if rec3["partial"] is not False or rec3["files"] != [] or not rec3["residual"] or not any("cover.png" in msg for msg in rec3["residual"]):
        raise AssertionError(f"W2b runner timeout (identity): an identity-mismatched placeholder must be reported in residual and never listed as committed: {rec3}")
    if not foreign.is_file() or foreign.read_bytes() != b"FOREIGN-REPLACED-PLACEHOLDER":
        raise AssertionError(f"W2b runner timeout (identity): the file that replaced the placeholder must survive untouched: exists={foreign.exists()} bytes={foreign.read_bytes()[:40] if foreign.exists() else None!r}")
    if any(p.name.endswith(".part") for p in r3["out_dir"].iterdir()):
        raise AssertionError(f"W2b runner timeout (identity): no .part file should remain: {sorted(p.name for p in r3['out_dir'].iterdir())}")

    # 4) the child handles SIGTERM itself (unwinds cleanup, prints its partial receipt and exits 1 within the grace period)
    r4 = run_case("grace", "sigterm_grace", "wechat")
    rec4 = assert_timeout_receipt(r4, "grace")
    if rec4["partial"] is not True or [x.get("file") for x in rec4["files"]] != [str(r4["out_dir"] / "cover.png")] or rec4["residual"] != []:
        raise AssertionError(f"W2b runner timeout (grace): the committed png must be reported with partial=true and no residual: {rec4}")
    exit_mark = Path(str(r4["marker"]) + ".exit")
    if not exit_mark.exists() or exit_mark.read_text(encoding="utf-8") != "1":
        raise AssertionError(f"W2b runner timeout (grace): the child must exit gracefully after SIGTERM (rc=1 receipt), not be SIGKILLed: marker={exit_mark.exists()} err={r4['stderr']!r}")
    leftovers4 = sorted(p.name for p in r4["out_dir"].iterdir() if not p.name.startswith(".gemini-cover-"))
    if leftovers4 != ["cover.png"] or any(p.name.endswith(".part") for p in r4["out_dir"].iterdir()):
        raise AssertionError(f"W2b runner timeout (grace): only cover.png may remain: {sorted(p.name for p in r4['out_dir'].iterdir())}")

    return {
        "timeoutAfterReserveCleansPlaceholders": True,
        "timeoutAfterPartialKeepsCommittedReportsFiles": True,
        "timeoutIdentityMismatchPreservesAndReportsResidual": True,
        "timeoutSigtermGraceChildExitsCleanly": True,
        "timeoutJournalInsidePrivateDirReadBeforeCleanup": True,
    }


R3_SKILL_DIR_HARNESS = r'''
const cp = require("child_process");
const cfg = JSON.parse(process.env.REG_R3);
const common = process.env.REG_COMMON;
const stage2 = process.env.REG_STAGE2;
const mkTools = () => {
  const calls = { browser: 0, write: 0, bash: 0 };
  const bash = async (a) => {
    calls.bash += 1;
    const sp = cp.spawnSync("/bin/bash", ["-c", String((a && a.command) || "")], { encoding: "utf8", env: process.env });
    return { isError: false, output: String(sp.stdout || "") + String(sp.stderr || ""), data: { exitCode: sp.status } };
  };
  const write = async () => { calls.write += 1; return { isError: false }; };
  const evalStub = async () => { calls.browser += 1; return { isError: false, output: JSON.stringify({ ok: false, fatal: true, code: "origin", origin: "https://example.com" }) }; };
  const t = { bash, write };
  for (const op of ["goto", "evaluate", "snapshot", "attach_files", "click", "tab_close"]) t["mcp__mcode-browser__" + op] = evalStub;
  return { t, calls };
};
(async () => {
  const out = { bind: {}, stage2: {} };
  const AsyncFn = Object.getPrototypeOf(async function () {}).constructor;
  for (const [name, dir] of Object.entries(cfg.dirs)) {
    const { t } = mkTools();
    const h = new Function("tools", common + String.fromCharCode(10) + "; return { resolveBrowserBinding }; ")(t);
    let r = null, e = null;
    try { r = await h.resolveBrowserBinding("mcp__mcode-browser__", dir === "__MISSING__" ? undefined : dir); } catch (err) { e = String((err && err.message) || err); }
    out.bind[name] = {
      r: r ? { ok: r.ok, stage: r.stage || null, code: r.code || null, error: r.error || null,
               prefix: r.prefix === undefined ? "__undef__" : r.prefix,
               toolPrefix: r.toolPrefix === undefined ? "__undef__" : r.toolPrefix,
               skillDir: r.skillDir === undefined ? "__undef__" : r.skillDir } : null,
      e,
    };
  }
  for (const [name, dir] of Object.entries(cfg.dirs)) {
    const { t, calls } = mkTools();
    const ins = { tabId: 42, genId: "g1", maxWaitMs: 2000, browser: "chrome", toolPrefix: "mcp__mcode-browser__" };
    if (dir !== "__MISSING__") ins.skillDir = dir;
    let r = null, e = null;
    try { r = await new AsyncFn("inputs", "tools", stage2)(ins, t); } catch (err) { e = String((err && err.message) || err); }
    out.stage2[name] = {
      stage: r && r.stage, ok: r && r.ok, code: r && r.code, error: r && r.error,
      browser: calls.browser, write: calls.write, bash: calls.bash, e,
    };
  }
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
'''

def run_v1220_r3_skill_dir_binding_check(skill_dir: Path, tmp: Path) -> dict:
    """r3 D: the single common.js probe also resolves inputs.skillDir with os.path.realpath (same bash call). A
    resolvable directory is returned as the normalized skillDir; an unresolvable realpath or a non-directory result
    fails closed with stage tool_binding + code skill_dir_unresolved, a fixed error that never echoes the path, zero
    browser calls, zero file writes and zero execution. Symlinked skill directories are accepted and normalized, and
    Stage 3 overwrites inputs.runnerPath with the normalized directory."""
    node = shutil.which("node")
    if not node:
        raise AssertionError("node is required for the r3 skillDir check")
    common_js, stage_js = skill_js_parts(skill_dir)
    blocks = skill_js_blocks(skill_dir)
    act = tmp / "r3_active_data"
    (act / "bin" / "hosts" / "h1").mkdir(parents=True, exist_ok=True)
    (act / "mcp-runtime-names.json").write_text(json.dumps({"servers": [
        {"key": json.dumps(["plugin", "OFFICIAL", "mcode-browser", "mcode-browser"]), "raw": "mcode-browser", "segment": "mcode-browser"},
    ]}), encoding="utf-8")
    link_dir = tmp / "r3_skill_link"
    if link_dir.exists() or link_dir.is_symlink():
        link_dir.unlink()
    os.symlink(str(skill_dir), str(link_dir))
    not_dir = tmp / "r3_skill_not_a_dir"
    not_dir.write_text("not a directory" + chr(10), encoding="utf-8")
    missing_dir = tmp / "r3_no_such_skill_dir"
    rel_skill_dir = tmp / "r3_rel_skill_dir"
    rel_skill_dir.mkdir(exist_ok=True)
    dirs = {"valid": str(skill_dir), "symlink": str(link_dir), "missing": str(missing_dir), "file": str(not_dir), "missing_input": "__MISSING__",
            "empty": "", "non_string": 123, "relative": rel_skill_dir.name}
    probe_env = dict(os.environ)
    probe_env["PATH"] = str(act / "bin" / "hosts" / "h1") + os.pathsep + str(Path(sys.executable).parent) + os.pathsep + "/usr/bin:/bin"
    probe_env["HOME"] = str(tmp / "r3_home")
    out = run_node(node, R3_SKILL_DIR_HARNESS, {
        "REG_COMMON": common_js, "REG_STAGE2": blocks[1], "REG_R3": json.dumps({"dirs": dirs}),
        "PATH": probe_env["PATH"], "HOME": probe_env["HOME"],
    }, tmp, "r3_skill_dir_binding", cwd=tmp)
    real_skill = os.path.realpath(str(skill_dir))
    for name in ("valid", "symlink"):
        br = out["bind"].get(name) or {}
        rr = br.get("r") or {}
        if br.get("e") is not None or rr.get("ok") is not True or rr.get("skillDir") != real_skill or rr.get("prefix") != "mcp__mcode-browser__":
            raise AssertionError(f"r3 D: skillDir {name} must resolve to the normalized realpath and succeed: {br}")
        s2 = out["stage2"].get(name) or {}
        if s2.get("stage") == "tool_binding" or not ((s2.get("browser") or 0) >= 1):
            raise AssertionError(f"r3 D: a valid skillDir ({name}) must pass binding resolution and reach the stage: {s2}")
    for name in ("missing", "file", "missing_input", "empty", "non_string", "relative"):
        br = out["bind"].get(name) or {}
        rr = br.get("r") or {}
        err = str(rr.get("error") or "")
        if (br.get("e") is not None or rr.get("ok") is not False or rr.get("stage") != "tool_binding"
                or rr.get("code") != "skill_dir_unresolved" or rr.get("toolPrefix") is not None
                or "withheld" not in err or rr.get("skillDir") not in (None, "__undef__")):
            raise AssertionError(f"r3 D: skillDir {name} must fail closed as stage tool_binding / code skill_dir_unresolved with a fixed path-withheld error and no normalized skillDir: {br}")
        if isinstance(dirs.get(name), str) and dirs[name] and dirs[name] != "__MISSING__" and dirs[name] in err:
            raise AssertionError(f"r3 D: the skill_dir_unresolved error must never echo the path: {br}")
        s2 = out["stage2"].get(name) or {}
        if (s2.get("e") is not None or s2.get("stage") != "tool_binding" or s2.get("ok") is not False
                or s2.get("code") != "skill_dir_unresolved" or (s2.get("browser") or 0) != 0 or (s2.get("write") or 0) != 0
                or "withheld" not in str(s2.get("error") or "")):
            raise AssertionError(f"r3 D: Stage 2 with skillDir {name} must fail at tool_binding/skill_dir_unresolved with zero browser calls and zero writes: {s2}")
        if isinstance(dirs.get(name), str) and dirs[name] and dirs[name] != "__MISSING__" and dirs[name] in str(s2.get("error") or ""):
            raise AssertionError(f"r3 D: the Stage 2 skill_dir_unresolved error must never echo the path: {s2}")
    link2 = tmp / "r3_runner_link"
    if link2.exists() or link2.is_symlink():
        link2.unlink()
    os.symlink(str(skill_dir), str(link2))
    real_runner = os.path.join(real_skill, "scripts", "stage3_runner.py")
    link_runner = str(link2 / "scripts" / "stage3_runner.py")
    inputs_s3 = {"tabId": 123, "outDir": str(tmp / "r3_norm_out"), "mode": "raw", "prefix": "cover",
                 "runnerPath": link_runner, "skillDir": str(link2), "genId": "reg_gen_1", "browser": "chrome"}
    s3_res = run_node(node, NODE_HARNESS, {
        "REG_INPUTS": json.dumps(inputs_s3), "REG_STAGE3": blocks[2], "REG_SKILL_DIR_REAL": real_skill,
    }, tmp, "r3_stage3_normalized", cwd=tmp)
    r3 = s3_res.get("result") or {}
    cmds = s3_res.get("bashCommands") or []
    if r3.get("ok") is not True:
        raise AssertionError(f"r3 D: Stage 3 must run with the normalized skill directory: {r3}")
    if not any(('"' + real_runner + '"') in c for c in cmds) or any(('"' + link_runner + '"') in c for c in cmds):
        raise AssertionError(f"r3 D: Stage 3 must overwrite inputs.runnerPath with the normalized skillDir: real={real_runner} link={link_runner} cmds={cmds}")
    # v1.2.20 r4 (R4-3): the probe may report the filesystem root "/" (truthy but empty after stripping trailing slashes).
    # The defense-in-depth guard must keep the already validated inputs.runnerPath instead of overwriting it with
    # "/scripts/stage3_runner.py"; no browser call is made before binding and no path is echoed.
    inputs_root = {"tabId": 123, "outDir": str(tmp / "r3_root_guard_out"), "mode": "raw", "prefix": "cover",
                   "runnerPath": real_runner, "skillDir": "/", "genId": "reg_gen_1", "browser": "chrome"}
    root_res = run_node(node, NODE_HARNESS, {
        "REG_INPUTS": json.dumps(inputs_root), "REG_STAGE3": blocks[2], "REG_SKILL_DIR_REAL": "/",
    }, tmp, "r3_stage3_root_guard", cwd=tmp)
    r_root = root_res.get("result") or {}
    cmds_root = root_res.get("bashCommands") or []
    if r_root.get("ok") is not True:
        raise AssertionError(f"r4 R4-3: Stage 3 must keep the validated inputs.runnerPath when the normalized skillDir is empty: {r_root} {cmds_root}")
    if not any(('"' + real_runner + '"') in c for c in cmds_root) or any('"/scripts/stage3_runner.py"' in c for c in cmds_root):
        raise AssertionError(f"r4 R4-3: an empty normalized skillDir must never produce /scripts/stage3_runner.py: cmds={cmds_root}")
    return {"skillDirNormalized": True, "skillDirMissingRefused": True, "skillDirFileRefused": True,
            "skillDirMissingInputRefused": True, "skillDirEmptyRefused": True, "skillDirNonStringRefused": True,
            "skillDirRelativeRefused": True, "skillDirRawPathNeverEchoed": True, "stage3RunnerPathNormalized": True,
            "stage3EmptyNormKeepsRunnerPath": True}


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    plugin_root = repo_root / "plugin"
    skill_dir = plugin_root / "skills" / "gemini-image"
    scripts_dir = skill_dir / "scripts"
    cover_tools = scripts_dir / "cover_tools.py"
    with tempfile.TemporaryDirectory(prefix="gemini_reg_test_") as td:
        tmp = Path(td).resolve()
        summary = {
            "shellEscape": run_stage3_shell_check(skill_dir, cover_tools, tmp),
            "shellEscapeFallback": run_stage3_interpreter_fallback_check(skill_dir, cover_tools, tmp),
            "sharedTaskTabs": run_stage1_shared_task_check(skill_dir, tmp),
            "aiRelpathIsolation": run_ai_relpath_isolation_check(skill_dir, tmp),
            "stage2": run_stage2_checks(skill_dir, tmp),
            "typeAbortRecovery": run_type_abort_stage2_recovery_check(skill_dir, tmp),
            "editOriginGuards": run_edit_origin_checks(skill_dir, tmp),
            "keepContract": run_keep_contract_text_check(skill_dir),
            "bilingual": run_bilingual_metadata_check(skill_dir),
            "crop": run_crop_check(cover_tools, tmp),
            "coverSafety": run_cover_tools_safety_check(cover_tools, tmp),
            "runnerTrust": run_runner_trust_check(skill_dir, tmp),
            "runnerSwapState": run_runner_swap_state_check(skill_dir, tmp),
            "runnerInvalidInitDir": run_runner_invalid_init_dir_check(skill_dir, tmp),
            "docConsistency": run_doc_consistency_check(skill_dir),
            "runnerInitFailure": run_runner_init_failure_check(skill_dir, tmp),
            "runnerPlatformCompat": run_runner_platform_compat_check(skill_dir, tmp),
            "runnerDecodeTimeout": run_runner_decode_timeout_check(skill_dir, tmp),
            "runnerSymlinkIsolation": run_runner_symlink_isolation_check(skill_dir, tmp),
            "runnerRunCfgFailure": run_runner_run_cfg_failure_check(skill_dir, tmp),
            "runnerRmtreeFailure": run_runner_rmtree_failure_check(skill_dir, tmp),
            "cleanupResidual": run_stage3_cleanup_residual_check(skill_dir, cover_tools, tmp),
            "s0533Extra": run_0533_extra_checks(skill_dir, tmp, cover_tools),
            "stageMisc0536": run_stage_misc_0536_check(skill_dir, tmp),
            "staticContracts": run_static_gate_text_check(skill_dir),
            "skillLoader": run_skill_loader_check(skill_dir, tmp),
            "w1220W4LoaderHash": run_v1220_w4_loader_hash_check(skill_dir, tmp),
            "w1220Helpers": run_v1220_w1_helpers_check(skill_dir, tmp),
            "r3SkillDirBinding": run_v1220_r3_skill_dir_binding_check(skill_dir, tmp),
            "w1220W2aStage3": run_v1220_w2a_stage3_check(skill_dir, tmp),
            "w1220W2bCoverTools": run_v1220_w2b_cover_tools_check(skill_dir, tmp),
            "w1220W2bRunnerTimeout": run_v1220_w2b_runner_timeout_check(skill_dir, tmp),
            "package": run_package_files_check(skill_dir),
        }
    print("PASS")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
