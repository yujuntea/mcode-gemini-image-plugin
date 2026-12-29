#!/usr/bin/env python3
"""Offline maintenance regression test for gemini-image (not run during image generation).

Requires `node` on PATH and `python3` with Pillow. Browser `evaluate` expressions for origin
guards, prompt editor read-back/insertText verification, Stage 2 inner loop, Stage 3 meta/slice
reader and Local-Edit preparation/upload/DOM-restore are executed FOR REAL against an
instrumented fake DOM inside Node harnesses (only tool boundaries such as
tab_open/goto/locate/type/snapshot/attach_files are mocked, timers sleep simulated instantly).
Node harness timeouts are 120s.

Checks:
1. All 4 JS blocks in sibling SKILL.md pass `node --check`.
2. Stage 3 JS template is cross-platform: it never builds a shell command line from data. It writes a
   short-lived runner plus a JSON config into the workspace root and calls `python3`/`python` with a
   bare relative runner path and no shell syntax at all; every path and option travels through JSON
   and reaches cover_tools.py as an argv array. Literal $HOME, backticks, $() and single quotes in
   `prefix`/`outDir` therefore land unchanged, leading-hyphen `prefix` values (`-poster-2026`,
   `-post'er`) work, no command-substitution side effects, runner/config/temp b64 are all cleaned up,
   and non-Gemini origin (hostOk=false) or genId mismatch refuses with zero disk writes and zero bash
   invocations.
3. Stage 1 JS template in a shared group (pre-populated Gemini tabs 901/902, tab 901 title
   containing decoy text `tabId 999`, official `group_status` generic advice tail):
   - two interleaved default runs each open a new tab, never goto, each sends its own prompt
     (recorded at sendBtn.click time) with isolated per-tab genIds;
   - interleaved explicit (901) + default run keeps B off tab 901 and explicit goto uses
     browser='chrome'; single explicit member 901 reuse works; foreign non-member 999 rejected
     before goto/type despite poison title; tab_open failure has no fallback to 901/902;
   - non-Gemini origin after open aborts at stage='origin' before locate/type/send;
   - prompt read-back enforcement (L2b-P1-1): insertText returning false with stale input
     'OLD_PROMPT' (type skipped / type tool error / type stale Current value:"OLD_PROMPT")
     aborts at stage='type' with zero send clicks; type stale + working fallback insertText
     recovers and sends ONLY the new prompt (never OLD_PROMPT);
   - every `stage: "..."` value emitted by Stage 1 code is documented in the SKILL stage guide.
4. Stage 2 JS template: non-Gemini origin and missing `__geminiBaseSrcs` return fatal ok=false
   on first evaluate; normal new blob image is drawn and returned with genId.
5. Local-edit JS template: refuses non-Gemini origin before DOM touch/upload; picks tagged
   file input over decoy ref; aborts without attach on pre-attach origin/token failure;
   restores aria-label/aria-hidden/css/token via real restoreUpload execution; enforces prompt
   read-back after attach: insertText false / type stale leaves OLD_EDIT_PROMPT → stage='type'
   with zero send clicks, while fallback insertText recovery sends only the new prompt.
6. keep/close static call contracts: lexer-based balanced-paren extractor skips single/double
   quotes, backtick templates, escapes, and line/block comments (strings masked to `""` in the
   code view used for checks, so `)` inside strings cannot truncate a call and keywords inside
   strings/comments cannot spoof checks). Every group_done(...) call site (including
   `group_done"](` bracket form) must have literal `keep: true`, groupId, browser, and no
   task/GROUP_TASK or tabId in its code view; every tab_close(...) must have tabId and no groupId.
   Self-tests cover N2 `note: ")"` hiding `task`, escaped quotes, backtick/comment parens,
   comment-only `keep: true` spoofing, and unbalanced input raising AssertionError.
7. cover_tools.py crop aspect/size consistency (default and --aspect 1) and `--prefix=-poster`.
8. Bilingual metadata and English-UI decoys: plugin.json display fields and the SKILL frontmatter
   description must keep real English copy (brand words stripped) before the Chinese segment;
   English send matchers must never click a `Send feedback` decoy button or a `Send feedback` /
   `发送反馈` snapshot line, must still match a bare `Send` label and a double-space
   `Send  message` snapshot line; workbenchUrl must reject whitespace; the privacy skip clause
   must cover both the `read` and the temporary-upload paths.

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

COMMON_JS = r"""
const fs = require('fs');
const sleepNode = (ms) => new Promise((r) => setTimeout(r, ms));
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
class FakeKeyboardEvent { constructor(k, o) { this.key = k; Object.assign(this, o || {}); } }
async function runPageExpr(ex, windowObj, documentObj, locationObj) {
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
"""

NODE_HARNESS = COMMON_JS + r"""
const inputs = JSON.parse(process.env.REG_INPUTS);
const stage3Code = process.env.REG_STAGE3;
const fakePng = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
const writtenPaths = [];
const bashCommands = [];
const pageGenId = process.env.REG_PAGE_GEN_ID || 'reg_gen_1';
const hostOk = process.env.REG_HOST_OK !== '0';
const fakeWindow = { __geminiCoverPng: fakePng, __geminiCoverGenId: pageGenId };
const fakeLocation = { href: hostOk ? 'https://gemini.google.com/image' : 'https://example.com/other', protocol: 'https:', hostname: hostOk ? 'gemini.google.com' : 'example.com' };
const tools = {
  write: async ({ path: p, content }) => {
    if (fs.existsSync(p)) return { isError: true, output: 'Refusing to overwrite ' + p + ': this session has not read the file. Nothing was written.' };
    fs.writeFileSync(p, content);
    writtenPaths.push(p);
    return { isError: false };
  },
  bash: async ({ command }) => {
    bashCommands.push(command);
    try {
      const cp = require('child_process');
      const stdout = cp.execFileSync('/bin/bash', ['-c', command], { encoding: 'utf8' });
      return { isError: false, output: stdout, data: { exitCode: 0 } };
    } catch (e) {
      return { isError: true, output: String(e.stdout || '') + String(e.stderr || e.message), data: { exitCode: e.status || 1 } };
    }
  },
  'mcp__mcode-browser__evaluate': async (args) => {
    const ex = args.expression || '';
    if (ex.startsWith('JSON.stringify(') || ex.includes('window.__geminiCoverPng.slice(')) {
      const r = await runPageExpr(ex, fakeWindow, {}, fakeLocation);
      return { isError: false, output: r };
    }
    return { isError: true, output: 'STAGE3_UNEXPECTED_EXPR: ' + ex.slice(0, 120) };
  },
};
const runner = new AsyncFunction('inputs', 'tools', stage3Code);
runner(inputs, tools).then((r) => {
  const leftoverTemp = writtenPaths.filter((p) => fs.existsSync(p));
  console.log(JSON.stringify({ result: r, leftoverTemp, writtenPaths, bashCommands }));
}).catch((e) => { console.error(e); process.exit(1); });
"""

STAGE1_HARNESS = COMMON_JS + r"""
const code = process.env.REG_STAGE1;
function makeTools(opts = {}) {
  const state = { nextId: 1000, calls: [], genIdsByTab: {}, sentTextsByTab: {}, sendClicksTotal: 0, decoySendClicks: 0, decoySentTextsByTab: {} };
  const locByTab = {
    901: { protocol: 'https:', hostname: 'gemini.google.com', href: 'https://gemini.google.com/app/abc' },
    902: { protocol: 'https:', hostname: 'gemini.google.com', href: 'https://gemini.google.com/image' },
  };
  const en = opts.uiLang === 'en';
  const L = en
    ? { editor: 'Enter a prompt for Gemini', aspect: 'Aspect ratio', send: 'Send message', decoy: 'Search', domDecoy: 'Send feedback', snapDecoy: 'Send feedback' }
    : { editor: '为 Gemini 输入提示', aspect: '宽高比', send: '发送', decoy: '搜索', domDecoy: '发送反馈', snapDecoy: '发送反馈' };
  const sendLabel = opts.sendLabel || L.send;
  const editorsByTab = { 901: makePromptEditor('OLD_PROMPT', L.editor), 902: makePromptEditor('OLD_PROMPT', L.editor) };
  const decoysByTab = {};
  const winsByTab = {};
  const imgsByTab = {};
  const rec = (op, tabId, extra) => { state.calls.push({ op, tabId: tabId != null ? tabId : null, ...(extra || {}) }); };

  function getDomForTab(tabId) {
    if (!editorsByTab[tabId]) editorsByTab[tabId] = makePromptEditor('OLD_PROMPT', L.editor);
    if (!decoysByTab[tabId]) decoysByTab[tabId] = makePromptEditor('DECOY_TEXT', L.decoy);
    if (!imgsByTab[tabId]) imgsByTab[tabId] = [];
    const editor = editorsByTab[tabId];
    const imgs = imgsByTab[tabId];
    const menu = { open: false };
    let pollCalls = 0;
    const stopBtn = { offsetParent: {}, innerText: '', getAttribute: (k) => (k === 'aria-label' ? (en ? 'Stop response' : '停止回答') : null) };
    const aspectBtn = {
      disabled: false,
      getAttribute: (k) => (k === 'aria-label' ? L.aspect : null),
      innerText: L.aspect,
      getBoundingClientRect: () => ({ width: 100, height: 40 }),
      click: () => { menu.open = true; },
    };
    const item16 = {
      getAttribute: (k) => (k === 'aria-label' ? '16:9' : null),
      innerText: '16:9',
      getBoundingClientRect: () => ({ width: 80, height: 30 }),
      click: () => { menu.open = false; },
    };
    const domDecoyLabel = opts.domDecoyLabel || L.domDecoy;
    const decoySendBtn = domDecoyLabel ? {
      disabled: false,
      getAttribute: (k) => (k === 'aria-label' ? domDecoyLabel : null),
      innerText: domDecoyLabel,
      getBoundingClientRect: () => ({ width: 100, height: 40 }),
      click: () => {
        state.decoySendClicks += 1;
        (state.decoySentTextsByTab[tabId] = state.decoySentTextsByTab[tabId] || []).push(editor.innerText);
      },
    } : null;
    const sendBtn = {
      disabled: !!opts.revertDuringSendPoll,
      getAttribute: (k) => (k === 'aria-label' ? sendLabel : null),
      innerText: sendLabel,
      getBoundingClientRect: () => ({ width: 100, height: 40 }),
      click: () => {
        state.sendClicksTotal += 1;
        (state.sentTextsByTab[tabId] = state.sentTextsByTab[tabId] || []).push(editor.innerText);
      },
    };
    return {
      editor, imgs,
      fakeDoc: {
        querySelectorAll: (sel) => {
          if (sel === 'img') return imgs;
          if (sel === 'button') return opts.stopButtonPresent ? [stopBtn] : [];
          if (sel === 'button, [role=button]') {
            if (opts.revertDuringSendPoll) { pollCalls += 1; if (pollCalls >= 2) { sendBtn.disabled = false; setEditorText(editor, 'CHANGED_DURING_POLL'); } }
            return decoySendBtn ? [decoySendBtn, aspectBtn, sendBtn] : [aspectBtn, sendBtn];
          }
          if (sel === '[role="menuitemradio"], [role="menuitem"], li, button') return menu.open ? [item16] : [];
          if (sel === '[role="menu"]') return [];
          if (sel === '[contenteditable="true"],[role="textbox"]') return opts.decoyVisibleFirst ? [decoysByTab[tabId], editor] : [editor];
          return [];
        },
        execCommand: (cmd, _sel, val) => {
          if (cmd === 'insertText') {
            if (opts.insertFails) return false;
            setEditorText(editor, val);
            return true;
          }
          return cmd === 'selectAll' ? true : false;
        },
        body: { dispatchEvent: () => {} },
      },
    };
  }

  const mb = {
    group_status: async (a) => {
      rec('group_status', null, { browser: a.browser, task: a.task });
      await sleepNode(4);
      const memberTitle = opts.memberTitleLooksLikeHeader ? 'Gemini (tab group groupId 999)' : 'Gemini (讨论 tabId 999)';
      let out = 'Your MiniMax Code tab group "Shared" (groupId 555, 2 tab(s), last used just now) — in the user\'s Chrome window:\n  • tabId 901: "' + memberTitle + '" (https://gemini.google.com/app/abc)\n  • tabId 902: "Gemini" (https://gemini.google.com/image)\n\nWork only in these tabs (use goto in the existing tab; tab_open only when you really need a second page). When the browser part of the task is done, call group_done (keep=true only if the user should look at the result).';
      if (opts.secondGroup) out += '\n\nYour MiniMax Code tab group "Other" (groupId 777, 1 tab(s), last used just now) — in the user\'s Chrome window:\n' + opts.secondGroup.map((t) => '  • tabId ' + t + ': "Other" (https://example.com)').join('\n') + '\n\nWork only in these tabs.';
      if (opts.ownTabs) out += '\n\nUser\'s own browser tabs (act on them by tabId, or tab_adopt to move one into your group):\n' + opts.ownTabs.map((t) => '  • tabId ' + t + ': "新标签页" (chrome://newtab/)').join('\n');
      if (opts.ownTabsLookLikeHeader) out += '\n\nUser\'s own browser tabs (act on them by tabId, or tab_adopt to move one into your group):\n' + opts.ownTabsLookLikeHeader.map((t) => '  • tabId ' + t + ': "tab group groupId 999" (https://example.com/lookalike)').join('\n');
      return { isError: false, output: out };
    },
    tab_open: async (a) => {
      await sleepNode(5);
      const id = state.nextId++;
      rec('tab_open', id, { browser: a.browser, task: a.task, url: a.url });
      if (opts.tabOpenFails) return { isError: true, output: 'simulated tab_open failure' };
      locByTab[id] = opts.originFailForNewTabs
        ? { protocol: 'https:', hostname: 'accounts.google.com', href: 'https://accounts.google.com/signin' }
        : { protocol: 'https:', hostname: 'gemini.google.com', href: 'https://gemini.google.com/image' };
      return { isError: false, output: `Created tabId ${id} in group "Shared".` };
    },
    goto: async (a) => { rec('goto', a.tabId, { browser: a.browser, url: a.url }); await sleepNode(3); return { isError: false, output: 'navigated' }; },
    locate: async (a) => {
      rec('locate', a.tabId, { query: a.query });
      await sleepNode(2);
      if (opts.locateEmpty) return { isError: false, output: '' };
      // Only the label of the simulated UI language matches; the other language must miss (as on the real English page)
      return a.query === L.editor ? { isError: false, output: '[e1] textbox "' + L.editor + '"' } : { isError: false, output: 'No element matches "' + a.query + '".' };
    },
    type: async (a) => {
      rec('type', a.tabId, { text: a.text });
      await sleepNode(3);
      if (opts.typeFails) return { isError: true, output: 'simulated type failure' };
      const { editor } = getDomForTab(a.tabId);
      if (opts.typeStale) return { isError: false, output: 'Typed 10 chars into e1. Current value: "OLD_PROMPT"' };
      setEditorText(editor, a.text);
      return { isError: false, output: 'Typed into e1. Current value: ' + JSON.stringify(a.text) };
    },
    snapshot: async (a) => {
      rec('snapshot', a.tabId, { filter: a.filter });
      await sleepNode(2);
      if (!opts.hasSnapshotSendBtn) return { isError: false, output: '' };
      return { isError: false, output: (opts.snapDecoyLine || ('[e10] button "' + L.snapDecoy + '"')) + '\n[e77] button "' + (opts.snapshotSendLabel || sendLabel) + '"' };
    },
    click: async (a) => { rec('click', a.tabId, { ref: a.ref }); await sleepNode(2); return { isError: false, output: 'clicked' }; },
    evaluate: async (a) => {
      const ex = a.expression || '';
      const isSetup = ex.includes('__geminiBaseSrcs = new Set') && ex.includes('ratioOk');
      const isRecheck = ex.includes('newSincePre');
      rec('evaluate', a.tabId, { kind: isSetup ? 'setup' : (isRecheck ? 'recheck' : (ex.includes('location.hostname') ? 'origin' : 'eval')) });
      if (ex.startsWith('new Promise(r => setTimeout')) return { isError: false, output: 'true' };
      if (opts.preSaveFails && ex.includes('window.__geminiBaseSrcs instanceof Set')) return { isError: true, output: 'simulated baseline pre-save failure' };
      const { fakeDoc, editor, imgs } = getDomForTab(a.tabId);
      const loc = locByTab[a.tabId] || { protocol: 'https:', hostname: 'gemini.google.com', href: 'https://gemini.google.com/image' };
      const win = winsByTab[a.tabId] || (winsByTab[a.tabId] = {});
      if (opts.setupFails && isSetup) {
        if (!opts.setupFailsEarly) await runPageExpr("(() => { window.__preSetupSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src)); return true; })()", win, fakeDoc, loc);
        return { isError: true, output: 'simulated setup evaluate failure' };
      }
      if (opts.revertBeforeSetup && isSetup) setEditorText(editor, 'STALE_AFTER_TYPE');
      if (isRecheck) {
        if (opts.driftBeforeFallback) setEditorText(editor, 'DRIFTED_BEFORE_FALLBACK');
        if (opts.newImageBeforeFallback) imgs.push({ src: 'blob:new-before-fallback-' + a.tabId, alt: '', naturalWidth: 1344, getBoundingClientRect: () => ({ width: 300, height: 200 }) });
      }
      const out = await runPageExpr(ex, win, fakeDoc, loc);
      if (win.__geminiGenId) state.genIdsByTab[String(a.tabId)] = win.__geminiGenId;
      return { isError: false, output: typeof out === 'string' ? out : JSON.stringify(out) };
    },
  };
  const tools = new Proxy({}, { get: (_, k) => mb[String(k).replace('mcp__mcode-browser__', '')] });
  return { tools, state, editorsByTab, decoysByTab };
}
const runner = new AsyncFunction('inputs', 'tools', code);
async function s(fnOpts, runInputs) {
  const { tools, state, editorsByTab, decoysByTab } = makeTools(fnOpts);
  const r = await runner(runInputs, tools);
  const tid = r && r.tabId;
  return { r, state, editorText: editorsByTab[tid] ? editorsByTab[tid].innerText : null, decoyText: decoysByTab[tid] ? decoysByTab[tid].innerText : null };
}
(async () => {
  const out = {};
  {
    const { tools, state } = makeTools();
    const [ra, rb] = await Promise.all([
      runner({ prompt: 'PROMPT_A', aspectRatio: '16:9', groupTask: 'SharedTask' }, tools),
      runner({ prompt: 'PROMPT_B', aspectRatio: '16:9', groupTask: 'SharedTask' }, tools),
    ]);
    out.interleaved = { ra, rb, state };
  }
  {
    const { tools, state } = makeTools();
    const [ra, rb] = await Promise.all([
      runner({ prompt: 'PROMPT_MIX_A', aspectRatio: '16:9', groupTask: 'SharedTask', tabId: 901 }, tools),
      runner({ prompt: 'PROMPT_MIX_B', aspectRatio: '16:9', groupTask: 'SharedTask' }, tools),
    ]);
    out.mixed = { ra, rb, state };
  }
  out.explicitReuse = await s({}, { prompt: 'PROMPT_C', groupTask: 'SharedTask', tabId: 901 }).then((x) => ({ rc: x.r, state: x.state }));
  out.foreignTab = await s({}, { prompt: 'PROMPT_FOREIGN', groupTask: 'SharedTask', tabId: 999 }).then((x) => ({ rf: x.r, state: x.state }));
  out.originFail = await s({ originFailForNewTabs: true }, { prompt: 'PROMPT_ORIGIN', groupTask: 'SharedTask' }).then((x) => ({ ro: x.r, state: x.state }));
  out.openFail = await s({ tabOpenFails: true }, { prompt: 'PROMPT_D', groupTask: 'SharedTask' }).then((x) => ({ rf: x.r, state: x.state }));
  out.n1InsertFalse = await s({ locateEmpty: true, insertFails: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.n4StaleTypeInsertFalse = await s({ typeStale: true, insertFails: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.typeErrorInsertFalse = await s({ typeFails: true, insertFails: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.staleTypeFallbackRecovers = await s({ typeStale: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.revertBeforeSetup = await s({ revertBeforeSetup: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.decoyFirst = await s({ decoyVisibleFirst: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state, decoyText: x.decoyText }));
  out.decoyFirstTypeStale = await s({ decoyVisibleFirst: true, typeStale: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state, decoyText: x.decoyText }));
  out.revertDuringSendPoll = await s({ revertDuringSendPoll: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.preSaveFails = await s({ typeStale: true, insertFails: true, preSaveFails: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.setupFailPreSaveFails = await s({ setupFails: true, preSaveFails: true, hasSnapshotSendBtn: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.setupFailFallbackWorks = await s({ setupFails: true, hasSnapshotSendBtn: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.enHappy = await s({ uiLang: 'en' }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.enStaleFallback = await s({ uiLang: 'en', typeStale: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.enRefusal = await s({ uiLang: 'en', typeStale: true, insertFails: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.enSnapshotFallback = await s({ uiLang: 'en', setupFails: true, hasSnapshotSendBtn: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.enDecoyFirst = await s({ uiLang: 'en', decoyVisibleFirst: true, typeStale: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state, decoyText: x.decoyText }));
  out.workbenchUrlEn = await s({ uiLang: 'en' }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask', workbenchUrl: 'https://gemini.google.com/image?hl=en' }).then((x) => ({ res: x.r, state: x.state }));
  out.workbenchUrlEvil = await s({}, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask', workbenchUrl: 'https://evil.example.com/image' }).then((x) => ({ res: x.r, state: x.state }));
  out.workbenchUrlLookalike = await s({}, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask', tabId: 901, workbenchUrl: 'https://gemini.google.com.evil.com/image' }).then((x) => ({ res: x.r, state: x.state }));
  out.enBareSend = await s({ uiLang: 'en', sendLabel: 'Send' }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.enSnapshotDoubleSpace = await s({ uiLang: 'en', setupFails: true, hasSnapshotSendBtn: true, snapshotSendLabel: 'Send  message' }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.workbenchUrlNewline = await s({}, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask', workbenchUrl: 'https://gemini.google.com/\n@evil.example.com' }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitOwnTab = await s({ ownTabs: [777] }, { prompt: 'PROMPT_OWN', groupTask: 'SharedTask', tabId: 777 }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitSecondGroupTab = await s({ secondGroup: [888] }, { prompt: 'PROMPT_SECOND', groupTask: 'SharedTask', tabId: 888 }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitMemberTitleLooksLikeHeader = await s({ memberTitleLooksLikeHeader: true }, { prompt: 'PROMPT_MEMBER_LIKE', groupTask: 'SharedTask', tabId: 901 }).then((x) => ({ res: x.r, state: x.state }));
  out.explicitOwnTabTitleLooksLikeHeader = await s({ ownTabsLookLikeHeader: [778] }, { prompt: 'PROMPT_OWN_LIKE', groupTask: 'SharedTask', tabId: 778 }).then((x) => ({ res: x.r, state: x.state }));
  out.enDomDecoyLooksLikeSend = await s({ uiLang: 'en', domDecoyLabel: 'Send message feedback' }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.enSnapDecoyLooksLikeSend = await s({ uiLang: 'en', setupFails: true, hasSnapshotSendBtn: true, snapDecoyLine: '[e10] button "Send message" (Send feedback)' }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.fallbackGenerating = await s({ setupFails: true, hasSnapshotSendBtn: true, stopButtonPresent: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.fallbackDrifted = await s({ setupFails: true, hasSnapshotSendBtn: true, driftBeforeFallback: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.fallbackNewImage = await s({ setupFails: true, hasSnapshotSendBtn: true, newImageBeforeFallback: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  out.fallbackNoPreBaseline = await s({ setupFails: true, setupFailsEarly: true, hasSnapshotSendBtn: true }, { prompt: 'NEW_PROMPT', groupTask: 'SharedTask' }).then((x) => ({ res: x.r, state: x.state }));
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
"""

CROSS_STAGE_HARNESS = COMMON_JS + r"""
const s1 = process.env.REG_STAGE1;
const s2 = process.env.REG_STAGE2;
const loc = { protocol: 'https:', hostname: 'gemini.google.com', href: 'https://gemini.google.com/image' };
const mkTab = (label) => {
  const editor = makePromptEditor('OLD_PROMPT');
  const imgs = [{ src: 'blob:old-' + label, alt: '', naturalWidth: 1200, getBoundingClientRect: () => ({ width: 200, height: 150 }), decode: async () => {} }];
  const win = {};
  const fakeDoc = {
    querySelectorAll: (sel) => {
      if (sel === 'img') return imgs;
      if (sel === '[contenteditable="true"],[role="textbox"]') return [editor];
      if (sel === 'button, [role=button]') return [];
      return [];
    },
    execCommand: () => false,
    createElement: () => ({ width: 0, height: 0, getContext: () => ({ drawImage: () => {} }), toDataURL: () => 'data:image/png;base64,Q1JPU1M=' }),
    body: { innerText: 'ok', dispatchEvent: () => {} },
  };
  return { win, editor, imgs, fakeDoc };
};
const tabs = { 901: mkTab('tab901') };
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
  'mcp__mcode-browser__group_status': async () => ({ isError: false, output: 'groupId 555:\n  • tabId 901: "Gemini" (https://gemini.google.com/image)' }),
  'mcp__mcode-browser__tab_open': async () => { const id = nextTab++; tabs[id] = mkTab('tab' + id); return { isError: false, output: 'Created tabId ' + id + ' in group "g".' }; },
  'mcp__mcode-browser__goto': async () => ({ isError: false, output: 'ok' }),
  'mcp__mcode-browser__locate': async () => ({ isError: false, output: '[e1] textbox' }),
  'mcp__mcode-browser__type': async () => ({ isError: false, output: 'Typed. Current value: "OLD_PROMPT"' }),
  'mcp__mcode-browser__evaluate': evalTool,
};
const AsyncFn = Object.getPrototypeOf(async function () {}).constructor;
(async () => {
  const r1 = await new AsyncFn('inputs', 'tools', s1)({ prompt: 'NEW_PROMPT', aspectRatio: '16:9' }, tools1);
  const t1 = tabs[r1.tabId];
  const baseOk = !!(t1 && t1.win.__geminiBaseSrcs && typeof t1.win.__geminiBaseSrcs.has === 'function' && t1.win.__geminiBaseSrcs.has('blob:old-tab' + r1.tabId));
  // Simulate user manually typing & sending on THAT tab, then Gemini producing a new image there.
  if (t1) {
    setEditorText(t1.editor, 'NEW_PROMPT');
    t1.imgs.push({ src: 'blob:manual-new-' + r1.tabId, alt: '', naturalWidth: 1344, getBoundingClientRect: () => ({ width: 300, height: 200 }), decode: async () => {} });
  }
  const r2 = await new AsyncFn('inputs', 'tools', s2)({ tabId: r1.tabId, maxWaitMs: 3000 }, { 'mcp__mcode-browser__evaluate': evalTool });
  // Negative control on existing group tab 901 (never ran stage 1 on it -> no baseline).
  const rNeg = await new AsyncFn('inputs', 'tools', s2)({ tabId: 901, maxWaitMs: 3000 }, { 'mcp__mcode-browser__evaluate': evalTool });
  console.log(JSON.stringify({ r1, baseOk, winGenId: t1 ? t1.win.__geminiGenId : null, coverGenId: t1 ? t1.win.__geminiCoverGenId : null, r2, rNeg, tab901Editor: tabs[901].editor.innerText }));
})().catch((e) => { console.error(e); process.exit(1); });
"""

STAGE2_HARNESS = COMMON_JS + r"""
const code = process.env.REG_STAGE2;
async function scenario(kind) {
  const loc = kind === 'originLeft'
    ? { protocol: 'https:', hostname: 'evil.example.com', href: 'https://evil.example.com/x' }
    : { protocol: 'https:', hostname: 'gemini.google.com', href: 'https://gemini.google.com/app/s1' };
  const oldSrc = 'blob:old-img';
  const win = kind === 'baselineMissing' ? {} : { __geminiBaseSrcs: new Set([oldSrc]), __geminiCoverPng: null, __geminiGenId: 'g_stage2_1' };
  const imgs = [
    { src: oldSrc, alt: '', naturalWidth: 1344, getBoundingClientRect: () => ({ width: 300, height: 200 }), decode: async () => {} },
  ];
  if (kind === 'happy') {
    imgs.push({ src: 'blob:new-img-1', alt: '生成图', naturalWidth: 1344, getBoundingClientRect: () => ({ width: 300, height: 200 }), decode: async () => {} });
  }
  if (kind === 'previewAlt') {
    // Uploaded-reference previews that are NOT in the baseline and are big enough to pass the size filter; only the alt rule excludes them
    imgs.push({ src: 'blob:preview-zh', alt: '预览图', naturalWidth: 900, getBoundingClientRect: () => ({ width: 300, height: 200 }), decode: async () => {} });
    imgs.push({ src: 'blob:preview-en', alt: 'Preview image', naturalWidth: 900, getBoundingClientRect: () => ({ width: 300, height: 200 }), decode: async () => {} });
  }
  let evalCalls = 0;
  const stopBtn = { getAttribute: (k) => (k === 'aria-label' ? ' Stop response ' : null), offsetParent: {} };
  const fakeDoc = {
    querySelectorAll: (sel) => (sel === 'img' ? imgs : (sel === 'button' ? (kind === 'previewAlt' ? [stopBtn] : []) : [])),
    createElement: () => ({ width: 0, height: 0, getContext: () => ({ drawImage: () => {} }), toDataURL: () => 'data:image/png;base64,QUJD' }),
    body: { innerText: 'normal page text' },
  };
  const tools = {
    'mcp__mcode-browser__evaluate': async (args) => {
      evalCalls += 1;
      const out = await runPageExpr(args.expression, win, fakeDoc, loc);
      return { isError: false, output: JSON.stringify(out) };
    },
  };
  const runner = new AsyncFunction('inputs', 'tools', code);
  const result = await runner({ tabId: 42, maxWaitMs: 5000 }, tools);
  return { result, evalCalls };
}
(async () => {
  console.log(JSON.stringify({
    originLeft: await scenario('originLeft'),
    baselineMissing: await scenario('baselineMissing'),
    happy: await scenario('happy'),
    previewAlt: await scenario('previewAlt'),
  }));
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
  const state = { attachCalls: [], promptTyped: 0, sendClicks: 0, sentTexts: [], clicks: 0, decoySendClicks: 0, clickRefs: [] };
  const wrap = makeEl({ 'aria-hidden': 'true' }, 'display:none');
  const inp = makeEl({ type: 'file', accept: 'image/png', 'aria-label': '上传图片' }, 'opacity:0', () => wrap);
  const en = cfg.uiLang === 'en';
  const L = en
    ? { editor: 'Enter a prompt for Gemini', send: 'Send message', decoy: 'Search', domDecoy: 'Send feedback', snapDecoy: 'Send feedback' }
    : { editor: '为 Gemini 输入提示', send: '发送', decoy: '搜索', domDecoy: '发送反馈', snapDecoy: '发送反馈' };
  const editor = makePromptEditor('OLD_EDIT_PROMPT', L.editor);
  const decoy = makePromptEditor('DECOY_EDIT', L.decoy);
  const imgs = [];
  let snapCalls = 0;
  const stopBtn = { offsetParent: {}, innerText: '', getAttribute: (k) => (k === 'aria-label' ? (en ? 'Stop response' : '停止回答') : null) };
  let loc = { protocol: 'https:', hostname: cfg.originOkAtUnhide ? 'gemini.google.com' : 'example.com', origin: cfg.originOkAtUnhide ? 'https://gemini.google.com' : 'https://example.com', href: cfg.originOkAtUnhide ? 'https://gemini.google.com/image' : 'https://example.com/other' };
  const domDecoyLabel = cfg.domDecoyLabel || L.domDecoy;
  const decoySendBtn = domDecoyLabel ? {
    disabled: false, offsetParent: {},
    getAttribute: (k) => (k === 'aria-label' ? domDecoyLabel : null),
    innerText: domDecoyLabel,
    getBoundingClientRect: () => ({ width: 100, height: 40 }),
    click: () => { state.decoySendClicks += 1; },
  } : null;
  const sendBtn = {
    disabled: false, offsetParent: {},
    getAttribute: (k) => (k === 'aria-label' ? L.send : null),
    getBoundingClientRect: () => ({ width: 100, height: 40 }),
    click: () => { state.sendClicks += 1; state.sentTexts.push(editor.innerText); },
  };
  const win = {};
  const fakeDoc = {
    querySelectorAll: (sel) => {
      if (sel === 'input[type=file]') return [inp];
      if (sel === 'img') return imgs;
      if (sel === 'button') return cfg.stopButtonPresent ? [stopBtn] : [];
      if (sel === 'button, [role=button]') return decoySendBtn ? [decoySendBtn, sendBtn] : [sendBtn];
      if (sel === '[contenteditable="true"],[role="textbox"]') return cfg.decoyVisibleFirst ? [decoy, editor] : [editor];
      return [];
    },
    querySelector: (sel) => {
      const m = sel.match(/data-gemini-upload-token="([^"]+)"/);
      if (m) return (inp.isConnected && inp.getAttribute('data-gemini-upload-token') === m[1]) ? inp : null;
      return null;
    },
    execCommand: (cmd, _sel, val) => {
      if (cmd === 'insertText') {
        if (cfg.insertFails) return false;
        setEditorText(editor, val);
        return true;
      }
      return cmd === 'selectAll' ? true : false;
    },
    body: { dispatchEvent: () => {} },
  };
  const tools = {
    'mcp__mcode-browser__evaluate': async (args) => {
      const ex = args.expression || '';
      if (ex.startsWith('new Promise(r => setTimeout')) return { isError: false, output: 'true' };
      const isSetup = ex.includes('__geminiBaseSrcs = new Set') && ex.includes('promptReady');
      const isRecheck = ex.includes('newSincePre');
      if (cfg.setupFails && isSetup) {
        if (!cfg.setupFailsEarly) await runPageExpr("(() => { window.__preSetupSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src)); return true; })()", win, fakeDoc, loc);
        return { isError: true, output: 'simulated setup evaluate failure' };
      }
      if (cfg.revertBeforeSetup && isSetup) setEditorText(editor, 'STALE_EDIT_AFTER_TYPE');
      if (cfg.preSaveFails && ex.includes('window.__geminiBaseSrcs instanceof Set')) return { isError: true, output: 'simulated baseline pre-save failure' };
      if (isRecheck) {
        if (cfg.driftBeforeFallback) setEditorText(editor, 'DRIFTED_EDIT_BEFORE_FALLBACK');
        if (cfg.newImageBeforeFallback) imgs.push({ src: 'blob:new-edit-before-fallback', alt: '', naturalWidth: 1344, getBoundingClientRect: () => ({ width: 300, height: 200 }) });
      }
      const r = await runPageExpr(ex, win, fakeDoc, loc);
      return { isError: false, output: typeof r === 'string' ? r : JSON.stringify(r) };
    },
    'mcp__mcode-browser__snapshot': async (a) => {
      snapCalls += 1;
      if (snapCalls === 1) {
        if (cfg.navigatesBeforeAttach) {
          loc = { protocol: 'https:', hostname: 'evil.example.com', origin: 'https://evil.example.com', href: 'https://evil.example.com/' };
        }
        if (cfg.dropsTokenBeforeAttach) inp.removeAttribute('data-gemini-upload-token');
      }
      if (a && a.filter === 'all' && cfg.hasSnapshotSendBtn) {
        return { isError: false, output: (cfg.snapDecoyLine || ('[e10] button "' + L.snapDecoy + '"')) + '\n[e77] button "' + L.send + '"' };
      }
      return { isError: false, output: `[e99] file "upload-decoy" (no file)\n[e42] file "${inp.getAttribute('aria-label')}" (no file)` };
    },
    'mcp__mcode-browser__attach_files': async (args) => {
      state.attachCalls.push(args);
      imgs.push({ src: 'blob:uploaded-ref-thumb-' + state.attachCalls.length, naturalWidth: 512, alt: '预览图' });
      return { isError: false, output: 'attached' };
    },
    'mcp__mcode-browser__locate': async (a) => ({ isError: false, output: a.query === L.editor ? '[e5] textbox "' + L.editor + '"' : 'No element matches "' + a.query + '".' }),
    'mcp__mcode-browser__type': async (a) => {
      if (cfg.typeFails) return { isError: true, output: 'simulated type error' };
      if (cfg.typeStale) return { isError: false, output: 'Current value: "OLD_EDIT_PROMPT"' };
      setEditorText(editor, a.text);
      state.promptTyped += 1;
      return { isError: false, output: 'Current value: ' + JSON.stringify(a.text) };
    },
    'mcp__mcode-browser__click': async (a) => { state.clicks += 1; state.clickRefs.push(a && a.ref); return { isError: false, output: 'clicked' }; },
  };
  const runner = new AsyncFunction('inputs', 'tools', code);
  const result = await runner({ tabId: 777, refImagePath, prompt: '只改数字 1 为 2' }, tools);
  const domAfter = {
    inpAria: inp.getAttribute('aria-label'),
    inpHasToken: inp.hasAttribute('data-gemini-upload-token'),
    inpCss: inp.style.cssText,
    wrapAh: wrap.getAttribute('aria-hidden'),
    wrapCss: wrap.style.cssText,
  };
  return { result, state, domAfter, decoyText: decoy.innerText, winHasBase: !!(win.__geminiBaseSrcs instanceof Set), winGenId: win.__geminiGenId || null };
}
(async () => {
  console.log(JSON.stringify({
    nonGemini: await runScenario({ originOkAtUnhide: false }),
    navigatedBeforeAttach: await runScenario({ originOkAtUnhide: true, navigatesBeforeAttach: true }),
    missingTaggedInput: await runScenario({ originOkAtUnhide: true, dropsTokenBeforeAttach: true }),
    happyPath: await runScenario({ originOkAtUnhide: true }),
    n3InsertFails: await runScenario({ originOkAtUnhide: true, typeFails: true, insertFails: true }),
    n4StaleTypeFails: await runScenario({ originOkAtUnhide: true, typeStale: true, insertFails: true }),
    staleTypeFallbackRecovers: await runScenario({ originOkAtUnhide: true, typeStale: true }),
    revertBeforeSetup: await runScenario({ originOkAtUnhide: true, revertBeforeSetup: true }),
    decoyFirstTypeStale: await runScenario({ originOkAtUnhide: true, decoyVisibleFirst: true, typeStale: true }),
    typePreSaveFails: await runScenario({ originOkAtUnhide: true, typeFails: true, insertFails: true, preSaveFails: true }),
    enHappyPath: await runScenario({ originOkAtUnhide: true, uiLang: 'en' }),
    enStaleTypeRecovers: await runScenario({ originOkAtUnhide: true, uiLang: 'en', typeStale: true }),
    enTypeRefusal: await runScenario({ originOkAtUnhide: true, uiLang: 'en', typeFails: true, insertFails: true }),
    enSnapshotFallback: await runScenario({ originOkAtUnhide: true, uiLang: 'en', setupFails: true, hasSnapshotSendBtn: true }),
    enFallbackGenerating: await runScenario({ originOkAtUnhide: true, uiLang: 'en', setupFails: true, hasSnapshotSendBtn: true, stopButtonPresent: true }),
    enFallbackDrifted: await runScenario({ originOkAtUnhide: true, uiLang: 'en', setupFails: true, hasSnapshotSendBtn: true, driftBeforeFallback: true }),
    zhSendFeedbackDecoy: await runScenario({ originOkAtUnhide: true }),
    enDomDecoyLooksLikeSend: await runScenario({ originOkAtUnhide: true, uiLang: 'en', domDecoyLabel: 'Send message feedback' }),
    enSnapDecoyLooksLikeSend: await runScenario({ originOkAtUnhide: true, uiLang: 'en', setupFails: true, hasSnapshotSendBtn: true, snapDecoyLine: '[e10] button "Send message" (Send feedback)' }),
  }));
})().catch((e) => { console.error(e); process.exit(1); });
"""


def run_node(node: str, script: str, env_extra: dict, tmp: Path, name: str, cwd: Path | None = None) -> dict:
    f = tmp / f"{name}.cjs"
    f.write_text(script, encoding="utf-8")
    env = dict(os.environ, **env_extra)
    proc = subprocess.run([node, str(f)], env=env, capture_output=True, text=True, timeout=120, cwd=str(cwd) if cwd else None)
    if proc.returncode != 0:
        raise AssertionError(f"{name} node harness failed: {proc.stderr or proc.stdout}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


def skill_js_blocks(skill_dir: Path) -> list[str]:
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```js\n(.*?)\n```", text, re.S)
    if len(blocks) != 4:
        raise AssertionError(f"expected 4 js blocks in SKILL.md, got {len(blocks)}")
    return blocks


def run_stage3_shell_check(skill_dir: Path, cover_tools: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node not found on PATH; required to test SKILL.md JS templates")
    blocks = skill_js_blocks(skill_dir)
    for i, code in enumerate(blocks, 1):
        f = tmp / f"block_{i}.cjs"
        f.write_text("(async () => {\n" + code + "\n})();\n", encoding="utf-8")
        subprocess.run([node, "--check", str(f)], check=True, capture_output=True, text=True)

    weird_script_dir = tmp / "script dir with space and $HOME and quote'"
    weird_script_dir.mkdir()
    shutil.copy2(cover_tools, weird_script_dir / "cover tools.py")
    script_path = str(weird_script_dir / "cover tools.py")

    markers = [tmp / "PWN_BACKTICK_MARKER", tmp / "PWN_DOLLAR_MARKER"]

    safe_cmd = re.compile(r"^python3? \.__gemini_cover_run_[0-9a-z_]+\.py --(init|run)$")

    def run_case(prefix: str, tag: str) -> int:
        out_dir = str(tmp / (f"out_{tag} `touch {markers[0]}` $(touch {markers[1]}) $HOME literal"))
        inputs = {"tabId": 123, "outDir": out_dir, "mode": "wechat", "prefix": prefix, "scriptPath": script_path, "genId": "reg_gen_1"}
        res = run_node(node, NODE_HARNESS, {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2]}, tmp, f"stage3_{tag}", cwd=tmp)
        parsed = res["result"]
        if not parsed.get("ok"):
            raise AssertionError(f"stage3 ({tag}) returned ok=false: {parsed}")
        cmds = res["bashCommands"]
        if len(cmds) != 2 or not all(safe_cmd.match(c) for c in cmds):
            raise AssertionError(f"stage3 ({tag}) must invoke python with a bare relative runner path and no shell syntax: {cmds}")
        if not parsed.get("interpreter") in ("python3", "python"):
            raise AssertionError(f"stage3 ({tag}) must report the interpreter it used: {parsed}")
        for m in markers:
            if m.exists():
                raise AssertionError(f"command substitution executed, marker created: {m}")
        if res["leftoverTemp"]:
            raise AssertionError(f"runner/config/temp b64 files were not cleaned up: {res['leftoverTemp']}")
        written = [Path(f["file"]) for f in parsed["result"]["files"]]
        for p in written:
            if not p.is_file() or str(p.parent) != out_dir:
                raise AssertionError(f"missing or wrong literal output file: {p}")
        names = sorted(p.name for p in Path(out_dir).iterdir())
        expected = sorted([f"{prefix}.png", f"{prefix}.jpg", f"{prefix}_900x383.jpg"])
        if names != expected:
            raise AssertionError(f"output names mismatch ({tag}): {names} != {expected}")
        return len(written)

    n2 = run_case("-poster-2026", "hyphen")
    n3 = run_case("-post'er", "hyphen_quote")
    n1 = run_case("post'er `echo BT` $(echo DLR) $HOME", "weird")

    for tag, env_over, inputs_over, err_kw in [
        ("neg_origin", {"REG_HOST_OK": "0"}, {}, "non-Gemini"),
        ("neg_genid", {"REG_PAGE_GEN_ID": "other_run_gen"}, {"genId": "reg_gen_1"}, "genId mismatch"),
    ]:
        od_neg = tmp / f"neg_out_{tag}"
        base_inputs = {"tabId": 123, "outDir": str(od_neg), "mode": "wechat", "prefix": "cover", "scriptPath": script_path, "genId": "reg_gen_1"}
        base_inputs.update(inputs_over)
        env = {"REG_INPUTS": json.dumps(base_inputs), "REG_STAGE3": blocks[2], **env_over}
        res_neg = run_node(node, NODE_HARNESS, env, tmp, f"stage3_{tag}", cwd=tmp)
        r = res_neg["result"]
        if r.get("ok") is not False or err_kw not in str(r.get("error", "")):
            raise AssertionError(f"stage3 {tag} did not refuse with expected error ({err_kw}): {r}")
        if od_neg.exists() or res_neg["bashCommands"] or res_neg["writtenPaths"]:
            raise AssertionError(f"stage3 {tag} touched disk/bash before guard rejected: {res_neg['writtenPaths']}")

    return {
        "nodeCheckBlocks": 4,
        "noCommandSubstitution": True,
        "stage3ShellFreeCommands": True,
        "stage3ArgsViaJsonConfig": True,
        "literalFilesWritten": n1,
        "leadingHyphenPrefixes": 2,
        "runnerConfigTempCleaned": True,
        "stage3NonGeminiRefused": True,
        "stage3GenIdMismatchRefused": True,
    }


def run_stage3_interpreter_fallback_check(skill_dir: Path, cover_tools: Path, tmp: Path) -> dict:
    """python3 unavailable, or present but without Pillow, must fall back to python and still finish shell-free."""
    node = shutil.which("node")
    if not node:
        raise RuntimeError("node not found on PATH; required to test SKILL.md JS templates")
    blocks = skill_js_blocks(skill_dir)
    safe_cmd = re.compile(r"^python3? \.__gemini_cover_run_[0-9a-z_]+\.py --(init|run)$")
    results = {}
    for mode in ("python3_absent", "python3_without_pillow"):
        bindir = tmp / ("pyonly_bin_" + mode)
        bindir.mkdir(parents=True, exist_ok=True)
        os.symlink(sys.executable, bindir / "python")
        if mode == "python3_without_pillow":
            # A real interpreter that starts fine but cannot import PIL, so --init must fail on the Pillow self-check.
            fake = bindir / "python3"
            inner = "import sys, runpy; sys.modules['PIL'] = None; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"
            fake.write_text('#!/bin/sh\nexec "' + sys.executable + '" -c "' + inner + '" "$@"\n', encoding="utf-8")
            fake.chmod(0o755)
        out_dir = tmp / ("out_fallback_" + mode)
        inputs = {"tabId": 123, "outDir": str(out_dir), "mode": "raw", "prefix": "cover", "scriptPath": str(cover_tools), "genId": "reg_gen_1"}
        env = {"REG_INPUTS": json.dumps(inputs), "REG_STAGE3": blocks[2], "PATH": str(bindir)}
        res = run_node(node, NODE_HARNESS, env, tmp, "stage3_fallback_" + mode, cwd=tmp)
        parsed = res["result"]
        if not parsed.get("ok"):
            raise AssertionError(f"stage3 fallback ({mode}) returned ok=false: {parsed}")
        if parsed.get("interpreter") != "python":
            raise AssertionError(f"stage3 fallback ({mode}) must end up on python: {parsed}")
        cmds = res["bashCommands"]
        if len(cmds) != 3 or not cmds[0].startswith("python3 ") or not all(c.startswith("python ") for c in cmds[1:]):
            raise AssertionError(f"stage3 fallback ({mode}) must retry --init with python and then run with python: {cmds}")
        if not all(safe_cmd.match(c) for c in cmds):
            raise AssertionError(f"stage3 fallback ({mode}) commands must stay shell-free: {cmds}")
        if res["leftoverTemp"]:
            raise AssertionError(f"stage3 fallback ({mode}) left temp files behind: {res['leftoverTemp']}")
        written = [Path(f["file"]) for f in parsed["result"]["files"]]
        if not written or not all(p.is_file() for p in written):
            raise AssertionError(f"stage3 fallback ({mode}) must still write the image files: {parsed}")
        results[mode] = "python"
    return {"stage3InterpreterFallback": True, "stage3FallbackModes": results}


def run_package_files_check(skill_dir: Path) -> dict:
    """The marketplace package is a fixed 8-file set; assert every one of them is present."""
    repo = skill_dir.parent.parent
    required = [
        ".minimax-plugin/plugin.json",
        "LICENSE",
        "README.en.md",
        "README.md",
        "icon.png",
        "skills/gemini-image/SKILL.md",
        "skills/gemini-image/scripts/cover_tools.py",
        "skills/gemini-image/scripts/regression_test.py",
    ]
    missing = [rel for rel in required if not (repo / rel).is_file()]
    if missing:
        raise AssertionError(f"package files missing: {missing}")
    return {"packageFilesPresent": len(required)}


def run_stage1_shared_task_check(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, STAGE1_HARNESS, {"REG_STAGE1": blocks[0]}, tmp, "stage1_harness")

    ia = out["interleaved"]
    ra, rb = ia["ra"], ia["rb"]
    ta, tb = ra.get("tabId"), rb.get("tabId")
    if not (ra.get("ok") and rb.get("ok")) or not ta or not tb or ta == tb or ta in (901, 902) or tb in (901, 902):
        raise AssertionError(f"interleaved runs reused shared/wrong tabs or failed: {ra}, {rb}")
    calls = ia["state"]["calls"]
    if any(c["op"] == "goto" for c in calls):
        raise AssertionError("interleaved default runs called goto")
    if not all(c.get("browser") == "chrome" for c in calls if c["op"] in ("group_status", "tab_open")):
        raise AssertionError("browser='chrome' not passed to group_status/tab_open")
    sent_map = ia["state"]["sentTextsByTab"]
    if sent_map.get(str(ta)) != ["PROMPT_A"] or sent_map.get(str(tb)) != ["PROMPT_B"]:
        raise AssertionError(f"interleaved sent prompts not isolated on own tabs: {sent_map}")
    gen_by_tab = ia["state"]["genIdsByTab"]
    if gen_by_tab.get(str(ta)) != ra.get("genId") or gen_by_tab.get(str(tb)) != rb.get("genId") or ra["genId"] == rb["genId"]:
        raise AssertionError(f"per-tab genId isolation broken: {gen_by_tab}")

    mx = out["mixed"]
    mra, mrb, mc = mx["ra"], mx["rb"], mx["state"]["calls"]
    if not (mra.get("ok") and mrb.get("ok")) or mra["tabId"] != 901 or mrb["tabId"] in (901, 902, None):
        raise AssertionError(f"mixed explicit+default tab assignment wrong: {mra}, {mrb}")
    m_gotos = [c for c in mc if c["op"] == "goto"]
    if len(m_gotos) != 1 or m_gotos[0]["tabId"] != 901 or m_gotos[0].get("browser") != "chrome":
        raise AssertionError(f"mixed goto must happen once on 901 with browser: {m_gotos}")
    msent = mx["state"]["sentTextsByTab"]
    if msent.get("901") != ["PROMPT_MIX_A"] or msent.get(str(mrb["tabId"])) != ["PROMPT_MIX_B"]:
        raise AssertionError(f"mixed sent texts crossed tabs: {msent}")

    er = out["explicitReuse"]
    rc, st_c = er["rc"], er["state"]
    gotos_c = [c for c in st_c["calls"] if c["op"] == "goto"]
    if not rc.get("ok") or rc.get("tabId") != 901 or rc.get("reusedExplicitTab") is not True or len(gotos_c) != 1 or gotos_c[0].get("browser") != "chrome":
        raise AssertionError(f"explicit member tab reuse failed: {rc}, gotos={gotos_c}")
    if any(c.get("tabId") not in (None, 901) for c in st_c["calls"]):
        raise AssertionError(f"explicit reuse touched other tabs: {st_c['calls']}")

    ft = out["foreignTab"]
    if ft["rf"].get("ok") is not False or ft["rf"].get("stage") != "explicit_tab_not_in_group":
        raise AssertionError(f"foreign explicit tab (poison title present) not rejected: {ft}")
    if any(c["op"] in ("goto", "type", "locate") for c in ft["state"]["calls"]):
        raise AssertionError("foreign explicit tab still navigated/typed")

    of_origin = out["originFail"]
    if of_origin["ro"].get("stage") != "origin" or of_origin["ro"].get("ok") is not False or any(c["op"] in ("locate", "type") for c in of_origin["state"]["calls"]):
        raise AssertionError(f"stage1 origin guard failed: {of_origin}")
    opf = out["openFail"]
    if opf["rf"].get("ok") is not False or any(c["op"] in ("goto", "type") for c in opf["state"]["calls"]):
        raise AssertionError("tab_open failure fell back to shared tabs")

    for key in ("n1InsertFalse", "n4StaleTypeInsertFalse", "typeErrorInsertFalse"):
        item = out[key]
        if item["res"].get("ok") is not False or item["res"].get("stage") != "type" or item["res"].get("submitted"):
            raise AssertionError(f"Stage1 {key} should abort at stage='type' with ok=false: {item}")
        if item["res"].get("baselineReady") is not True or "baseline pre-saved" not in str(item["res"].get("error")):
            raise AssertionError(f"Stage1 {key} should report verified baselineReady=true: {item['res']}")
        if item["state"]["sendClicksTotal"] != 0 or item["state"]["sentTextsByTab"] != {}:
            raise AssertionError(f"Stage1 {key} clicked send despite failed prompt write: {item['state']}")
        if any(c["op"] == "click" for c in item["state"]["calls"]):
            raise AssertionError(f"Stage1 {key} triggered fallback snapshot click: {item['state']['calls']}")

    rec = out["staleTypeFallbackRecovers"]
    if not rec["res"].get("ok") or rec["state"]["sentTextsByTab"] != {str(rec["res"]["tabId"]): ["NEW_PROMPT"]} or rec["state"]["sendClicksTotal"] != 1:
        raise AssertionError(f"Stage1 fallback recovery should send only NEW_PROMPT once: {rec}")

    rb = out["revertBeforeSetup"]
    if rb["res"].get("ok") is not False or rb["state"]["sendClicksTotal"] != 0 or rb["state"]["sentTextsByTab"] != {}:
        raise AssertionError(f"Stage1 revertBeforeSetup should not click send: {rb}")
    if rb["res"].get("stage") != "type" or rb["res"].get("promptReady") is not False or not rb["res"].get("genId"):
        raise AssertionError(f"Stage1 promptAbort return missing stage='type'/promptReady/genId: {rb['res']}")
    if any(c["op"] in ("click", "snapshot") for c in rb["state"]["calls"]):
        raise AssertionError(f"Stage1 revertBeforeSetup triggered snapshot fallback click: {rb['state']['calls']}")

    rdp = out["revertDuringSendPoll"]
    if rdp["res"].get("ok") is not False or rdp["state"]["sendClicksTotal"] != 0 or rdp["state"]["sentTextsByTab"] != {}:
        raise AssertionError(f"Stage1 revertDuringSendPoll should not click send with stale promptReady: {rdp}")

    psf = out["preSaveFails"]
    if psf["res"].get("ok") is not False or psf["res"].get("stage") != "type" or psf["res"].get("baselineReady") is not False:
        raise AssertionError(f"Stage1 preSaveFails must return baselineReady=false stage='type': {psf}")
    if "baseline pre-saved" in str(psf["res"].get("error")) or "baseline pre-save FAILED" not in str(psf["res"].get("error")) or psf["state"]["sendClicksTotal"] != 0:
        raise AssertionError(f"Stage1 preSaveFails must not claim baseline pre-saved: {psf}")

    both_fail = out["setupFailPreSaveFails"]
    if both_fail["res"].get("submitted") or both_fail["res"].get("baselineReady") is not False or both_fail["state"]["sendClicksTotal"] != 0:
        raise AssertionError(f"Stage1 setupFail+preSaveFail must not click fallback send: {both_fail}")
    if any(c["op"] == "click" for c in both_fail["state"]["calls"]):
        raise AssertionError(f"Stage1 setupFail+preSaveFail triggered snapshot click: {both_fail['state']['calls']}")

    fb_ok = out["setupFailFallbackWorks"]
    fb_clicks = [c for c in fb_ok["state"]["calls"] if c["op"] == "click"]
    if not fb_ok["res"].get("submitted") or fb_ok["res"].get("baselineReady") is not True or len(fb_clicks) != 1:
        raise AssertionError(f"Stage1 setupFail with healthy baseline save should allow 1 verified fallback click: {fb_ok}")
    for fkey in ("setupFailFallbackWorks", "enSnapshotFallback", "enSnapshotDoubleSpace"):
        frefs = [c.get("ref") for c in out[fkey]["state"]["calls"] if c["op"] == "click"]
        if frefs != ["e77"]:
            raise AssertionError(f"{fkey} snapshot fallback must click the real send line e77, got {frefs}")

    # English UI (aria-label Enter a prompt for Gemini / Aspect ratio / Send message, English snapshot send line)
    en_h = out["enHappy"]
    en_tid = str(en_h["res"].get("tabId"))
    en_queries = [c.get("query") for c in en_h["state"]["calls"] if c["op"] == "locate"]
    if not en_h["res"].get("ok") or en_h["state"]["sentTextsByTab"].get(en_tid) != ["NEW_PROMPT"] or en_h["state"]["sendClicksTotal"] != 1:
        raise AssertionError(f"Stage1 English UI happy path must send once: {en_h}")
    if en_queries != ["为 Gemini 输入提示", "Enter a prompt for Gemini"]:
        raise AssertionError(f"Stage1 must try zh then en locate labels on the English UI: {en_queries}")
    en_sf = out["enStaleFallback"]
    if not en_sf["res"].get("ok") or en_sf["state"]["sentTextsByTab"].get(str(en_sf["res"].get("tabId"))) != ["NEW_PROMPT"] or en_sf["state"]["sendClicksTotal"] != 1:
        raise AssertionError(f"Stage1 English UI stale type must recover via fallback and send once: {en_sf}")
    en_rf = out["enRefusal"]
    if en_rf["res"].get("ok") is not False or en_rf["res"].get("stage") != "type" or en_rf["res"].get("baselineReady") is not True or en_rf["state"]["sendClicksTotal"] != 0:
        raise AssertionError(f"Stage1 English UI refusal must abort at stage='type' without sending: {en_rf}")
    en_fb = out["enSnapshotFallback"]
    en_fb_clicks = [c for c in en_fb["state"]["calls"] if c["op"] == "click"]
    if not en_fb["res"].get("submitted") or en_fb["res"].get("baselineReady") is not True or len(en_fb_clicks) != 1:
        raise AssertionError(f"Stage1 English snapshot fallback must click the English send line once: {en_fb}")
    en_dc = out["enDecoyFirst"]
    if not en_dc["res"].get("ok") or en_dc["decoyText"] != "DECOY_TEXT" or en_dc["state"]["sentTextsByTab"].get(str(en_dc["res"].get("tabId"))) != ["NEW_PROMPT"]:
        raise AssertionError(f"Stage1 English UI must pick the aria-labelled prompt box, not the decoy: {en_dc}")

    for okey in ("explicitOwnTab", "explicitSecondGroupTab"):
        oitem = out[okey]
        if oitem["res"].get("ok") is not False or oitem["res"].get("stage") != "explicit_tab_not_in_group":
            raise AssertionError(f"{okey} must be rejected at stage='explicit_tab_not_in_group': {oitem}")
        if any(c["op"] in ("goto", "type", "locate", "tab_open") for c in oitem["state"]["calls"]):
            raise AssertionError(f"{okey} must not navigate/type/open before refusing: {oitem['state']['calls']}")

    mt = out["explicitMemberTitleLooksLikeHeader"]
    mt_gotos = [c for c in mt["state"]["calls"] if c["op"] == "goto"]
    if not mt["res"].get("ok") or mt["res"].get("tabId") != 901 or mt["res"].get("reusedExplicitTab") is not True or len(mt_gotos) != 1:
        raise AssertionError(f"member tab whose title looks like a group header must stay reusable: {mt}")
    if any(c["op"] == "tab_open" for c in mt["state"]["calls"]):
        raise AssertionError(f"member lookalike reuse must not open a new tab: {mt['state']['calls']}")
    ot = out["explicitOwnTabTitleLooksLikeHeader"]
    if ot["res"].get("ok") is not False or ot["res"].get("stage") != "explicit_tab_not_in_group":
        raise AssertionError(f"user tab whose title looks like a group header must stay rejected: {ot}")
    if any(c["op"] in ("goto", "type", "locate", "tab_open") for c in ot["state"]["calls"]):
        raise AssertionError(f"own lookalike tab must not be navigated before refusing: {ot['state']['calls']}")

    edl = out["enDomDecoyLooksLikeSend"]
    if not edl["res"].get("ok") or edl["state"]["sendClicksTotal"] != 1 or edl["state"]["decoySendClicks"] != 0:
        raise AssertionError(f"a DOM decoy labelled 'Send message feedback' must never be clicked: {edl}")
    if edl["state"]["sentTextsByTab"].get(str(edl["res"].get("tabId"))) != ["NEW_PROMPT"]:
        raise AssertionError(f"enDomDecoyLooksLikeSend must send the real prompt exactly once: {edl}")
    esl = out["enSnapDecoyLooksLikeSend"]
    esl_refs = [c.get("ref") for c in esl["state"]["calls"] if c["op"] == "click"]
    if not esl["res"].get("submitted") or esl_refs != ["e77"] or esl["state"]["decoySendClicks"] != 0:
        raise AssertionError(f"a snapshot decoy line that also mentions feedback must never be clicked: {esl}")

    for fbk in ("fallbackGenerating", "fallbackDrifted", "fallbackNewImage", "fallbackNoPreBaseline"):
        fb = out[fbk]
        if fb["res"].get("ok") is not False or fb["res"].get("stage") != "fallback_blocked" or fb["res"].get("submitted"):
            raise AssertionError(f"{fbk} must be blocked at stage='fallback_blocked' without sending: {fb}")
        if fb["state"]["sendClicksTotal"] != 0 or fb["state"]["decoySendClicks"] != 0:
            raise AssertionError(f"{fbk} must not click any send button: {fb['state']}")
        if any(c["op"] in ("click", "snapshot") for c in fb["state"]["calls"]):
            raise AssertionError(f"{fbk} must not reach the snapshot fallback click: {fb['state']['calls']}")

    # workbenchUrl: same-origin override honoured, anything else rejected before any browser call
    wb = out["workbenchUrlEn"]
    wb_opens = [c for c in wb["state"]["calls"] if c["op"] == "tab_open"]
    if not wb["res"].get("ok") or len(wb_opens) != 1 or wb_opens[0].get("url") != "https://gemini.google.com/image?hl=en":
        raise AssertionError(f"workbenchUrl override must be used for tab_open: {wb}")
    for wkey in ("workbenchUrlEvil", "workbenchUrlLookalike", "workbenchUrlNewline"):
        wbad = out[wkey]
        if wbad["res"].get("ok") is not False or wbad["res"].get("stage") != "validate" or wbad["state"]["calls"]:
            raise AssertionError(f"{wkey} must be rejected at stage='validate' with zero browser calls: {wbad}")

    for dkey in ("decoyFirst", "decoyFirstTypeStale"):
        d = out[dkey]
        dtid = str(d["res"].get("tabId"))
        if not d["res"].get("ok") or d["state"]["sentTextsByTab"].get(dtid) != ["NEW_PROMPT"] or d["decoyText"] != "DECOY_TEXT":
            raise AssertionError(f"Stage1 {dkey} must pick real aria-labelled editor not decoy: {d}")

    en_bare = out["enBareSend"]
    if not en_bare["res"].get("ok") or en_bare["state"]["sendClicksTotal"] != 1 or en_bare["state"]["sentTextsByTab"].get(str(en_bare["res"].get("tabId"))) != ["NEW_PROMPT"]:
        raise AssertionError(f"Stage1 English bare 'Send' label must still be matched and sent once: {en_bare}")
    en_ds = out["enSnapshotDoubleSpace"]
    if not en_ds["res"].get("submitted") or en_ds["res"].get("baselineReady") is not True:
        raise AssertionError(f"Stage1 English snapshot send line with a double space must still be matched: {en_ds}")
    for dkey2, item in out.items():
        st2 = item.get("state") if isinstance(item, dict) else None
        if isinstance(st2, dict) and st2.get("decoySendClicks"):
            raise AssertionError(f"Stage1 {dkey2} clicked the Send feedback decoy button: {st2.get('decoySendClicks')}")

    code_stages = set(re.findall(r'stage:\s*"([a-z_]+)"', blocks[0]))
    sk_text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    guide_cn = [ln for ln in sk_text.splitlines() if "若返回 `ok: false` 且带 `stage`" in ln]
    guide_en = [ln for ln in sk_text.splitlines() if "If `ok: false` comes back with a `stage`" in ln]
    if len(guide_cn) != 1 or len(guide_en) != 1:
        raise AssertionError(f"expected exactly 1 zh and 1 en stage guide line, got zh={len(guide_cn)} en={len(guide_en)}")
    m_cn = re.search(r"若返回 `ok: false` 且带 `stage`（([^）]+)）", guide_cn[0])
    m_en = re.search(r"If `ok: false` comes back with a `stage` \(([^)]+)\)", guide_en[0])
    if not m_cn or not m_en:
        raise AssertionError("stage guide enum list missing in zh or en bullet")
    doc_cn = set(re.findall(r"`([a-z_]+)`", m_cn.group(1)))
    doc_en = set(re.findall(r"`([a-z_]+)`", m_en.group(1)))
    missing_in_doc = sorted(s for s in code_stages if s not in doc_cn or s not in doc_en)
    if missing_in_doc:
        raise AssertionError(f"Stage 1 stage values missing in SKILL guide bullet: {missing_in_doc}")

    return {
        "interleavedNewTabs": [ta, tb],
        "noSharedTabGoto": True,
        "mixedExplicitDefaultIsolated": True,
        "explicitReuseTab": 901,
        "foreignExplicitTabRejected": True,
        "memberTitleLooksLikeHeaderReused": True,
        "ownTabTitleLooksLikeHeaderRejected": True,
        "stage1OriginGuardRefused": True,
        "openFailNoFallback": True,
        "stage1PromptReadbackRefusals": 3,
        "stage1FallbackRecoverySentCorrectPrompt": True,
        "stageValuesDocumented": sorted(code_stages),
        "decoyEditorSkipped": True,
        "englishUiHappyAndFallback": True,
        "englishSnapshotSendLine": True,
        "enFeedbackDecoyLookingLikeSendNeverClicked": True,
        "englishSendFeedbackDecoyNeverClicked": True,
        "englishBareSendLabelMatched": True,
        "englishSnapshotDoubleSpaceMatched": True,
        "workbenchUrlRejectsWhitespace": True,
        "explicitTabOutsideOwnGroupBlockRejected": True,
        "fallbackRecheckBlocksSend": True,
        "workbenchUrlSameOriginOnly": True,
        "promptAbortReturnHasStageType": True, "preSaveFailureHonestBaselineReadyFalse": True, "snapshotFallbackBaselineGated": True,
    }


def run_stage2_checks(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, STAGE2_HARNESS, {"REG_STAGE2": blocks[1]}, tmp, "stage2_harness")
    for k in ("originLeft", "baselineMissing"):
        r = out[k]["result"]
        if r.get("ok") is not False or r.get("pending") or out[k]["evalCalls"] != 1:
            raise AssertionError(f"stage2 {k} should fail fast: {out[k]}")
    hp = out["happy"]["result"]
    if not hp.get("ok") or hp.get("w") != 1344 or hp.get("genId") != "g_stage2_1" or hp.get("tabId") != 42:
        raise AssertionError(f"stage2 happy path wrong: {hp}")
    pa = out["previewAlt"]["result"]
    if pa.get("ok") is not False or not pa.get("pending") or out["previewAlt"]["evalCalls"] != 1:
        raise AssertionError(f"stage2 must not pick uploaded preview thumbnails (alt 预览图 / preview): {out['previewAlt']}")
    if pa.get("stillRunning") is not True:
        raise AssertionError(f"stage2 must trim the stop button aria-label before matching the English 'Stop response': {pa}")
    return {"stage2OriginFatal": True, "stage2BaselineFatal": True, "stage2HappyGenId": hp["genId"], "stage2PreviewAltExcludedZhEn": True}


def run_edit_origin_checks(skill_dir: Path, tmp: Path) -> dict:
    node = shutil.which("node")
    blocks = skill_js_blocks(skill_dir)
    out = run_node(node, EDIT_HARNESS, {"REG_EDIT": blocks[3]}, tmp, "edit_harness")

    ng = out["nonGemini"]
    expected_restored = {"inpAria": "上传图片", "inpHasToken": False, "inpCss": "opacity:0", "wrapAh": "true", "wrapCss": "display:none"}
    if ng["result"].get("ok") is not False or ng["result"].get("stage") != "origin" or ng["state"]["attachCalls"] or ng["domAfter"] != expected_restored:
        raise AssertionError(f"non-Gemini edit page was not stopped cleanly: {ng}")

    for key in ("navigatedBeforeAttach", "missingTaggedInput"):
        item = out[key]
        if item["result"].get("ok") is not False or item["result"].get("stage") != "pre_attach_check" or item["state"]["attachCalls"]:
            raise AssertionError(f"{key} did not fail pre_attach_check cleanly: {item}")
        if item["domAfter"] != expected_restored:
            raise AssertionError(f"{key} DOM restore incomplete: {item['domAfter']}")

    hp = out["happyPath"]
    if not hp["result"].get("ok") or len(hp["state"]["attachCalls"]) != 1 or hp["state"]["attachCalls"][0].get("ref") != "e42" or hp["state"]["sendClicks"] != 1 or hp["state"]["sentTexts"] != ["只改数字 1 为 2"]:
        raise AssertionError(f"edit happy path attach/send wrong: {hp}")
    if hp["domAfter"] != expected_restored:
        raise AssertionError(f"happy path DOM restore incomplete: {hp['domAfter']}")

    for key in ("n3InsertFails", "n4StaleTypeFails"):
        item = out[key]
        if item["result"].get("ok") is not False or item["result"].get("stage") != "type":
            raise AssertionError(f"edit {key} should abort with stage='type': {item['result']}")
        if item["state"]["sendClicks"] != 0 or item["state"]["sentTexts"] or not item["state"]["attachCalls"]:
            raise AssertionError(f"edit {key} send count must be 0 (attach did happen): {item['state']}")
        if item["result"].get("baselineReady") is not True or "baseline pre-saved" not in str(item["result"].get("error")):
            raise AssertionError(f"edit {key} should report verified baselineReady=true: {item['result']}")
        if not item["winHasBase"] or not item["winGenId"] or item["result"].get("genId") != item["winGenId"]:
            raise AssertionError(f"edit {key} must pre-save stage-2 baseline and genId before type abort: {item}")
    if ng["winHasBase"] or ng["winGenId"]:
        raise AssertionError(f"origin-rejected edit must not initialize stage-2 baseline: {ng}")

    rec = out["staleTypeFallbackRecovers"]
    if not rec["result"].get("ok") or rec["state"]["sentTexts"] != ["只改数字 1 为 2"] or rec["state"]["sendClicks"] != 1:
        raise AssertionError(f"edit stale-type fallback recovery must send new prompt once: {rec}")

    erb = out["revertBeforeSetup"]
    if erb["result"].get("ok") is not False or erb["state"]["sendClicks"] != 0 or erb["state"]["clicks"] != 0 or erb["state"]["sentTexts"]:
        raise AssertionError(f"edit revertBeforeSetup should not click send via setup or fallback: {erb}")
    if erb["result"].get("stage") != "type" or erb["result"].get("promptReady") is not False:
        raise AssertionError(f"edit promptAbort return missing stage='type'/promptReady: {erb['result']}")
    edf = out["decoyFirstTypeStale"]
    if not edf["result"].get("ok") or edf["state"]["sentTexts"] != ["只改数字 1 为 2"] or edf["decoyText"] != "DECOY_EDIT":
        raise AssertionError(f"edit decoyFirstTypeStale must write/send real prompt editor only: {edf}")
    en_hp = out["enHappyPath"]
    if not en_hp["result"].get("ok") or en_hp["state"]["sendClicks"] != 1 or en_hp["state"]["sentTexts"] != ["只改数字 1 为 2"] or len(en_hp["state"]["attachCalls"]) != 1 or en_hp["state"]["attachCalls"][0].get("ref") != "e42":
        raise AssertionError(f"edit English UI happy path wrong: {en_hp}")
    en_rec = out["enStaleTypeRecovers"]
    if not en_rec["result"].get("ok") or en_rec["state"]["sentTexts"] != ["只改数字 1 为 2"] or en_rec["state"]["sendClicks"] != 1:
        raise AssertionError(f"edit English UI stale type must recover and send once: {en_rec}")
    en_ref = out["enTypeRefusal"]
    if en_ref["result"].get("ok") is not False or en_ref["result"].get("stage") != "type" or en_ref["state"]["sendClicks"] != 0 or en_ref["result"].get("baselineReady") is not True:
        raise AssertionError(f"edit English UI refusal must abort at stage='type' without sending: {en_ref}")
    for ekey2 in ("enFallbackGenerating", "enFallbackDrifted"):
        eitem = out[ekey2]
        if eitem["result"].get("ok") is not False or eitem["result"].get("stage") != "fallback_blocked" or eitem["result"].get("submitted"):
            raise AssertionError(f"edit {ekey2} must be blocked at stage='fallback_blocked': {eitem}")
        if eitem["state"]["sendClicks"] != 0 or eitem["state"]["decoySendClicks"] != 0 or eitem["state"]["clicks"] != 0:
            raise AssertionError(f"edit {ekey2} must not click send: {eitem['state']}")
    zsd = out["zhSendFeedbackDecoy"]
    if not zsd["result"].get("ok") or zsd["state"]["decoySendClicks"] != 0 or zsd["state"]["sendClicks"] != 1:
        raise AssertionError(f"edit Chinese UI must send once and never click the 发送反馈 decoy: {zsd}")
    eps = out["typePreSaveFails"]
    if eps["result"].get("ok") is not False or eps["result"].get("baselineReady") is not False or eps["state"]["sendClicks"] != 0:
        raise AssertionError(f"edit typePreSaveFails must return baselineReady=false with sendClicks=0: {eps}")
    if "baseline pre-saved" in str(eps["result"].get("error")) or "baseline pre-save FAILED" not in str(eps["result"].get("error")):
        raise AssertionError(f"edit typePreSaveFails must not claim baseline pre-saved: {eps['result']}")

    for ekey, item in out.items():
        st3 = item.get("state") if isinstance(item, dict) else None
        if isinstance(st3, dict) and st3.get("decoySendClicks"):
            raise AssertionError(f"edit {ekey} clicked the Send feedback decoy button: {st3.get('decoySendClicks')}")
    edl2 = out["enDomDecoyLooksLikeSend"]
    if not edl2["result"].get("ok") or edl2["state"]["sendClicks"] != 1 or edl2["state"]["decoySendClicks"] != 0:
        raise AssertionError(f"edit: a DOM decoy labelled 'Send message feedback' must never be clicked: {edl2}")
    esl2 = out["enSnapDecoyLooksLikeSend"]
    if not esl2["result"].get("ok") or esl2["state"]["clicks"] != 1 or esl2["state"]["clickRefs"] != ["e77"]:
        raise AssertionError(f"edit: a snapshot decoy line that also mentions feedback must never be clicked: {esl2}")
    en_fb = out["enSnapshotFallback"]
    if not en_fb["result"].get("ok") or en_fb["state"]["sendClicks"] != 0 or en_fb["state"]["clicks"] != 1 or en_fb["state"]["clickRefs"] != ["e77"]:
        raise AssertionError(f"edit English snapshot fallback must click the real send line e77 exactly once: {en_fb}")

    return {"nonGeminiStopped": True, "preAttachRecheckAborts": 2, "taggedRefNotDecoy": "e42", "domRestoreVerified": True, "editPromptReadbackRefusals": 2, "editFallbackRecoverySentCorrectPrompt": True, "editBaselinePreInitOnTypeAbort": True, "editPreSaveFailureBaselineReadyFalse": True, "editDecoySkipped": True, "editEnglishUiHappyFallbackRefusal": True, "editEnglishSnapshotSendLine": True, "editFeedbackDecoyLookingLikeSendNeverClicked": True, "editSendFeedbackDecoyNeverClicked": True, "editFallbackRecheckBlocksSend": True, "editChineseSendFeedbackDecoyNeverClicked": True}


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


def _validate_gd_args(args: str) -> None:
    low = args.lower()
    if not re.search(r"\bkeep\s*:\s*true\b", args):
        raise AssertionError(f"group_done call without literal keep: true: group_done({args})")
    if "groupid" not in low or "browser" not in low:
        raise AssertionError(f"group_done call missing groupId/browser: group_done({args})")
    if "task" in low or "tabid" in low:
        raise AssertionError(f"group_done call contains forbidden task/tabId arg: group_done({args})")


def _validate_tc_args(args: str) -> None:
    if "tabid" not in args.lower() or "groupid" in args.lower():
        raise AssertionError(f"tab_close call missing tabId or passing groupId: tab_close({args})")


def run_keep_contract_text_check(skill_dir: Path) -> dict:
    skill_text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    gd_calls = _extract_balanced_calls(skill_text, "group_done")
    if len(gd_calls) < 5:
        raise AssertionError(f"expected at least 5 group_done(...) call sites, found {len(gd_calls)}")
    for args in gd_calls:
        _validate_gd_args(args)

    tc_calls = _extract_balanced_calls(skill_text, "tab_close")
    if len(tc_calls) < 5:
        raise AssertionError(f"expected at least 5 tab_close(...) call sites, found {len(tc_calls)}")
    for args in tc_calls:
        _validate_tc_args(args)

    n2_src = 'group_done({ groupId, keep: true, browser, note: ")", task: GROUP_TASK })'
    n2_extracted = _extract_balanced_calls(n2_src, "group_done")
    if len(n2_extracted) != 1 or "task" not in n2_extracted[0].lower():
        raise AssertionError(f"N2 string-paren truncation still present: {n2_extracted}")
    try:
        _validate_gd_args(n2_extracted[0])
    except AssertionError:
        pass
    else:
        raise AssertionError(f"N2 call with hidden task passed validation: {n2_extracted}")

    esc_src = "group_done({ groupId, keep: true, browser, note: 'it\\')s', task: 123 })"
    esc_ext = _extract_balanced_calls(esc_src, "group_done")
    if len(esc_ext) != 1 or "task" not in esc_ext[0].lower():
        raise AssertionError(f"escaped-quote string parsing broken: {esc_ext}")

    tpl_comment_src = 'group_done({ groupId: Number(groupId), /* ) fake */ note: `a)b(c`, // ) keep: false\n browser, keep: true })'
    tpl_ext = _extract_balanced_calls(tpl_comment_src, "group_done")
    if len(tpl_ext) != 1:
        raise AssertionError(f"template/comment parens should not split or truncate call: {tpl_ext}")
    _validate_gd_args(tpl_ext[0])

    # Flat-literal boundary (declared limit): regex literals like /\)/ are out of scope; see helper docstring.
    comment_only = _extract_balanced_calls('group_done({ groupId, browser /* keep: true */ })', "group_done")
    if len(comment_only) != 1 or "keep" in comment_only[0].lower():
        raise AssertionError(f"comment content leaked into code view: {comment_only}")

    try:
        _extract_balanced_calls("prose group_done({ groupId, keep: true, browser }", "group_done")
    except AssertionError as exc:
        if "unbalanced parens for group_done" not in str(exc):
            raise AssertionError(f"unexpected unbalanced error message: {exc}")
    else:
        raise AssertionError("unbalanced call string did not raise AssertionError")

    for needle in ["reapIdle", "关闭 0 个标签", "closes 0 tabs", "nothing to clean up", "use goto in the existing tab", "call group_done", "Enter a prompt for Gemini", "Send message", "Aspect ratio", "Send feedback", "## English guide"]:
        if needle not in skill_text:
            raise AssertionError(f"required contract string missing in SKILL: {needle}")
    return {"keepCallsChecked": len(gd_calls), "tabCloseCallsChecked": len(tc_calls), "unbalancedRaisesAssertionError": True, "lexerSelfTestsPassed": True}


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
    if r1.get("ok") is not False or r1.get("stage") != "type" or r1.get("baselineReady") is not True or not r1.get("genId") or not out["baseOk"] or out["winGenId"] != r1["genId"]:
        raise AssertionError(f"stage1 type abort did not verify+pre-save baseline/genId: {out}")
    if not r1.get("tabId") or r1.get("tabId") == 901 or r2.get("tabId") != r1.get("tabId") or out["tab901Editor"] != "OLD_PROMPT":
        raise AssertionError(f"cross-stage recovery must stay on same r1.tabId and not touch group tab 901: {out}")
    if not r2.get("ok") or r2.get("genId") != r1["genId"] or out["coverGenId"] != r1["genId"]:
        raise AssertionError(f"stage2 after manual send on type-abort baseline failed or genId mismatch: {out}")
    if "metaObj.genId !== inputs.genId" not in blocks[2]:
        raise AssertionError("stage3 inputs.genId check expression missing")
    if rneg.get("ok") is not False or rneg.get("pending") or "__geminiBaseSrcs missing" not in str(rneg.get("error")):
        raise AssertionError(f"stage2 missing-baseline negative control must stay fail-fast: {rneg}")
    return {"typeAbortBaselinePreSaved": True, "manualSendStage2FindsNewImageSameTab": True, "stage2CoverGenIdMatchesR1": True, "stage3GenIdCheckVerifiedStatically": True, "missingBaselineStillFatal": True}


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
    plugin_json = json.loads((skill_dir.parent.parent / ".minimax-plugin" / "plugin.json").read_text(encoding="utf-8"))
    fields = {"displayName": plugin_json.get("displayName", ""), "description": plugin_json.get("description", "")}
    for i, q in enumerate(plugin_json.get("exampleQueries", [])):
        fields[f"exampleQueries[{i}]"] = q
    en_only = not any(_CJK_RE.search(v) for v in fields.values())
    for name, text in fields.items():
        _assert_english_first(f"plugin.json {name}", text, 2, require_chinese=not en_only)
    if len(plugin_json.get("exampleQueries", [])) != 3 or plugin_json.get("name") != "gemini-image":
        raise AssertionError("plugin.json exampleQueries/name changed unexpectedly")
    sk_text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    fm = re.findall(r'^description:\s*"(.*)"$', sk_text, re.M)
    if len(fm) != 1:
        raise AssertionError(f"expected exactly 1 frontmatter description line, got {len(fm)}")
    sk_en_only = not _CJK_RE.search(fm[0])
    _assert_english_first("SKILL.md frontmatter description", fm[0], 5, require_chinese=not sk_en_only)
    for needle in ["Enter a prompt for Gemini", "Send message", "Aspect ratio", "Send feedback", "workbenchUrl", "local only", "skip the temporary-upload path", "ask for explicit consent", "明确同意", "发送消息", "fallback_blocked"]:
        if needle not in sk_text:
            raise AssertionError(f"English guidance missing in SKILL.md: {needle}")
    en_read = [ln for ln in sk_text.splitlines() if "If the model can read images directly" in ln]
    zh_read = [ln for ln in sk_text.splitlines() if "主模型能直接看图" in ln]
    if len(en_read) != 1 or "local only" not in en_read[0] or "do **not** `read` the image" not in en_read[0]:
        raise AssertionError(f"English read-branch privacy clause missing: {en_read}")
    if len(zh_read) != 1 or "本地" not in zh_read[0] or "不要用 `read` 读这张图" not in zh_read[0]:
        raise AssertionError(f"Chinese read-branch privacy clause missing: {zh_read}")
    return {"pluginJsonLanguageMode": "en-only" if en_only else "bilingual", "skillDescriptionLanguageMode": "en-only" if sk_en_only else "bilingual", "pluginJsonFields": sorted(fields), "englishGuidePresent": True, "englishFirstEnforced": (not en_only) and (not sk_en_only), "privacyReadPathCovered": True}


def main() -> int:
    scripts_dir = Path(__file__).resolve().parent
    skill_dir = scripts_dir.parent
    cover_tools = scripts_dir / "cover_tools.py"
    with tempfile.TemporaryDirectory(prefix="gemini_reg_test_") as td:
        tmp = Path(td).resolve()
        summary = {
            "shellEscape": run_stage3_shell_check(skill_dir, cover_tools, tmp),
            "shellEscapeFallback": run_stage3_interpreter_fallback_check(skill_dir, cover_tools, tmp),
            "sharedTaskTabs": run_stage1_shared_task_check(skill_dir, tmp),
            "stage2": run_stage2_checks(skill_dir, tmp),
            "typeAbortRecovery": run_type_abort_stage2_recovery_check(skill_dir, tmp),
            "editOriginGuards": run_edit_origin_checks(skill_dir, tmp),
            "keepContract": run_keep_contract_text_check(skill_dir),
            "bilingual": run_bilingual_metadata_check(skill_dir),
            "crop": run_crop_check(cover_tools, tmp),
            "package": run_package_files_check(skill_dir),
        }
    print("PASS " + json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
