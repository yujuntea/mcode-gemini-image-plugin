const tabId = normalizeTabId(inputs.tabId).tabId;
if (!tabId) return { ok: false, stage: "validate", error: "inputs.tabId must be a positive integer tab id" };
const outDir = inputs.outDir;
const mode = inputs.mode || "wechat";
const prefix = inputs.prefix === undefined ? "cover" : inputs.prefix;
if (typeof prefix !== "string" || !prefix) return { ok: false, stage: "validate", error: 'inputs.prefix must be a non-empty string when provided (omit it to use the default cover)' };
let runnerPath = inputs.runnerPath;
const GEN_ID = inputs.genId;
const __browserRes = normalizeBrowserParam(inputs.browser);
if (!__browserRes.ok) return { ok: false, stage: "validate", error: 'inputs.browser must be "chrome" or "edge"' };
const BROWSER = __browserRes.browser;
if (typeof outDir !== "string" || !outDir) return { ok: false, stage: "validate", error: "inputs.outDir is required" };
if (!runnerPath || typeof runnerPath !== "string" || !/^(?:[A-Za-z]:[\\/]|\/)[\s\S]*[\\/]scripts[\\/]stage3_runner\.py$/.test(runnerPath) || /(?:^|[\\/])\.\.(?:[\\/]|$)/.test(runnerPath)) return { ok: false, stage: "validate", error: "inputs.runnerPath must be the absolute path of scripts/stage3_runner.py derived by the Stage 3 loader from the verified skill directory (relative paths and other scripts are refused)" };
if (!GEN_ID || typeof GEN_ID !== "string") return { ok: false, stage: "validate", error: "inputs.genId is required (use the genId this run's Stage 1 returned — a generation or a reference-image edit run)" };
// #11/#20 binding trust: a candidate prefix must BOTH use the host's own mcode-browser segment form (base segment or
// _2/_3 collision suffix from McpNameRegistry, never an arbitrary -suffix) AND belong to the OFFICIAL mcode-browser
// plugin entry (key = ["plugin","OFFICIAL","mcode-browser","mcode-browser"]) in the host registry mcp-runtime-names.json.
// Non-official lookalikes (or user-configured MCP servers that merely reuse the name) fail closed with zero browser calls.
const REQUESTED_TOOL_PREFIX = typeof inputs.toolPrefix === "string" && inputs.toolPrefix ? inputs.toolPrefix : null;
let TOOL_PREFIX = null;
const __bindRes = await resolveBrowserBinding(REQUESTED_TOOL_PREFIX, inputs.skillDir);
if (!__bindRes.ok) return { ...__bindRes, tabId, browser: BROWSER };
TOOL_PREFIX = __bindRes.prefix;
// r3 D / r4 R4-3: the normalized skill directory from binding resolution overwrites inputs.runnerPath when non-empty;
// when it is empty (a truthy skillDir that is only root slashes) the already validated inputs.runnerPath is kept.
const __normSkillDir = typeof __bindRes.skillDir === "string" && __bindRes.skillDir ? __bindRes.skillDir.replace(/[\\/]+$/, "") : "";
if (__normSkillDir) runnerPath = __normSkillDir + "/scripts/stage3_runner.py";
if (typeof tools[TOOL_PREFIX + "evaluate"] !== "function") return { ok: false, stage: "tool_binding", error: "the resolved mcode-browser binding " + TOOL_PREFIX + " is missing required tool: evaluate", toolPrefix: TOOL_PREFIX, tabId, browser: BROWSER };
const mb = (n) => (args) => tools[TOOL_PREFIX + n]({ ...(args || {}), browser: BROWSER });
// tools.bash / tools.write may reject (throw) instead of returning isError; the shared callTool captures that so no
// promise rejection escapes as an uncaught error and a rejected write always lands in the structured failure path.
const callBash = (args) => callTool(() => tools.bash(args));
const callWrite = (args) => callTool(() => tools.write(args));
// Never throws: a tool error becomes a structured value so every failure path can return ok:false with context.
function unwrap(r) {
  if (!r || r.isError) return { __toolError: true, reason: (r && r.error && r.error.message) || String((r && r.output) || "tool error") };
  return decodeReceiptValue(r).value;
}
const metaCall = await callTool(() => mb("evaluate")({ tabId, expression: "JSON.stringify({ hostOk: location.protocol === 'https:' && location.hostname === 'gemini.google.com', origin: location.origin, len: (window.__geminiCoverPng || '').length, genId: window.__geminiCoverGenId || null })", maxChars: 500 }));
const metaTerm = terminalReceiptOf(metaCall, metaCall.caught ? null : metaCall.value);
if (metaTerm) {
  return { ok: false, stage: metaTerm.code === "dialog" ? "needs_human" : "terminal", terminal: true, code: metaTerm.code, needsHuman: metaTerm.code === "dialog" || !!metaTerm.needsHuman, error: "reading page metadata failed", reason: "reading page metadata failed (raw tool text withheld)", tabId, browser: BROWSER };
}
if (metaCall.caught) return { ok: false, error: "reading page metadata failed", reason: "reading page metadata failed (raw tool text withheld)", tabId, browser: BROWSER };
const metaRaw = unwrap(metaCall.value);
if (metaRaw && metaRaw.__toolError) return { ok: false, error: "reading page metadata failed", reason: "reading page metadata failed (raw tool text withheld)", tabId, browser: BROWSER };
const metaObj = typeof metaRaw === "string" ? (() => { try { return JSON.parse(metaRaw); } catch (e) { return null; } })() : metaRaw;
if (!metaObj || metaObj.hostOk !== true) return { ok: false, error: "tab is not on https://gemini.google.com; refusing to read image from non-Gemini page", origin: metaObj && metaObj.origin, tabId, browser: BROWSER };
const total = Number(metaObj && metaObj.len) || 0;
if (!total) return { ok: false, error: "window.__geminiCoverPng is empty on tab " + tabId, tabId, browser: BROWSER };
if (metaObj.genId !== GEN_ID) {
  return { ok: false, error: "genId mismatch on tab " + tabId + " (stale or other run's image)", expectedGenId: GEN_ID, actualGenId: metaObj && metaObj.genId, tabId, browser: BROWSER };
}
const STEP = 58000;
const parts = [];
for (let off = 0; off < total; off += STEP) {
  // Every slice re-checks its source INSIDE THE SAME page expression before reading: origin -> genId -> slice. A
  // navigation after the metadata check can therefore never leak a non-Gemini page's data.
  const chunkCall = await callTool(() => mb("evaluate")({ tabId, expression: `(() => { if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return JSON.stringify({ e: 'origin' }); const g = window.__geminiCoverGenId || null; if (g !== ${JSON.stringify(GEN_ID)}) return JSON.stringify({ e: 'genid', g }); return JSON.stringify({ s: (window.__geminiCoverPng || '').slice(${off}, ${off + STEP}), g }); })()`, maxChars: 60000 }));
  const chunkTerm = terminalReceiptOf(chunkCall, chunkCall.caught ? null : chunkCall.value);
  if (chunkTerm) {
    return { ok: false, stage: chunkTerm.code === "dialog" ? "needs_human" : "terminal", terminal: true, code: chunkTerm.code, needsHuman: chunkTerm.code === "dialog" || !!chunkTerm.needsHuman, error: "reading an image slice failed", offset: off, reason: "reading an image slice failed (raw tool text withheld)", tabId, browser: BROWSER };
  }
  if (chunkCall.caught) return { ok: false, code: "tool_error", error: "reading an image slice failed", offset: off, reason: "reading an image slice failed (raw tool text withheld)", tabId, browser: BROWSER };
  const chunkRaw = unwrap(chunkCall.value);
  if (chunkRaw && chunkRaw.__toolError) return { ok: false, code: "tool_error", error: "reading an image slice failed", offset: off, reason: "reading an image slice failed (raw tool text withheld)", tabId, browser: BROWSER };
  const chunkObj = typeof chunkRaw === "string" ? (() => { try { return JSON.parse(chunkRaw); } catch (e) { return null; } })() : chunkRaw;
  if (chunkObj && chunkObj.e === "origin") return { ok: false, code: "origin", error: "tab left https://gemini.google.com while reading an image slice; refusing to read a non-Gemini page", offset: off, tabId, browser: BROWSER };
  if (chunkObj && chunkObj.e === "genid") return { ok: false, code: "genid", error: "genId changed while reading slices", offset: off, expectedGenId: GEN_ID, actualGenId: chunkObj.g || null, tabId, browser: BROWSER };
  if (!chunkObj || typeof chunkObj.s !== "string") return { ok: false, code: "slice_unparsable", error: "image slice result was not parsable", offset: off, tabId, browser: BROWSER };
  if (chunkObj.g !== GEN_ID) return { ok: false, code: "genid", error: "genId changed while reading slices", offset: off, expectedGenId: GEN_ID, actualGenId: chunkObj.g || null, tabId, browser: BROWSER };
  const s = chunkObj.s;
  if (s.length !== Math.min(STEP, total - off)) {
    return { ok: false, error: `chunk length mismatch at ${off}`, offset: off, got: s.length, expected: Math.min(STEP, total - off), tabId, browser: BROWSER };
  }
  parts.push(s);
}
const full = parts.join("");
if (full.length !== total || !full.startsWith("data:image")) return { ok: false, error: "assembled dataURL invalid", length: full.length, expected: total, tabId, browser: BROWSER };
// Decode via the trusted installed runner: every path and option travels through a JSON config in the private 0700
// temp directory, and the runner calls cover_tools.py with an argv array via subprocess.
const RUN_ID = Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
const STATE_REL = ".__gemini_cover_run_" + RUN_ID + ".state.json";
// #13: NO runner code is written into the workspace any more. The runner is the trusted installed script
// scripts/stage3_runner.py (inputs.runnerPath, derived from this SKILL.md's Location) and resolves cover_tools.py
// relative to ITSELF. The JSON config carries only data (tmpB64 / tmpDir / outDir / mode / prefix / overwrite) and is
// written into the private 0700 temp directory next to cover_b64.txt, so no workspace-writable file can pick the
// Python code that gets executed. Only the small 0600 state file stays in the workspace for later --cleanup.
const shQuote = (s) => '"' + String(s).replace(/(["\\$`])/g, "\\$1") + '"';
const RUNNER_CMD = shQuote(runnerPath);
// Probe a launchable interpreter BEFORE writing anything to the workspace: when neither is available nothing is written.
const probeInterpreter = async (cmd) => {
  const call = await callBash({ command: cmd + " -I --version" });
  if (call.caught) return { ok: false, declined: true, detail: "the interpreter probe bash call threw (raw tool text withheld)" };
  const r = call.value;
  const text = String((r && (r.output || (r.error && r.error.message))) || "");
  const code = r && r.data && typeof r.data.exitCode === "number" ? r.data.exitCode : null;
  if (r && r.isError) return { ok: false, declined: true, detail: "the interpreter probe was refused or failed at the tool layer (raw tool text withheld)" };
  if (code === 0) return { ok: true };
  return { ok: false, missing: true, detail: "the interpreter probe did not start (raw tool text withheld)" };
};
let py = "python3";
let probeDetail = "";
const probe3 = await probeInterpreter("python3");
if (probe3.declined) return { ok: false, stage: "interpreter_probe", error: "checking python3 was refused or failed at the tool layer; nothing was written to the workspace and no second interpreter was tried", detail: probe3.detail || "", tabId, browser: BROWSER };
let launchable = probe3.ok ? ["python3"] : [];
if (!probe3.ok) {
  probeDetail = probe3.detail || "";
  const probeP = await probeInterpreter("python");
  if (probeP.declined) return { ok: false, stage: "interpreter_probe", error: "checking python was refused or failed at the tool layer; nothing was written to the workspace and no second interpreter was tried", detail: probeP.detail || "", tabId, browser: BROWSER };
  if (probeP.ok) { launchable.push("python"); py = "python"; }
  else probeDetail = (probeDetail ? probeDetail + "; " : "") + (probeP.detail || "");
}
if (!launchable.length) return { ok: false, stage: "interpreter_probe", error: "no usable Python 3 interpreter could be started (python3 and python are both unavailable); nothing was written to the workspace", detail: "no usable Python 3 interpreter could be started (raw tool text withheld)", tabId, browser: BROWSER };
// Runner commands run through the host bash tool with POSIX double-quote escaping (shQuote); a POSIX-compatible shell is required.
// Only an interpreter that really ran the runner (a real exit code other than 127/9009, never a refused/permission tool
// error) is remembered for --cleanup; a tool-layer refusal is terminal and is neither retried nor added to the list.
const cleanupInterpreters = [];
// Launch-failure classification is shared by probe/init/cleanup: only a verified interpreter launch actually started
// the runner. A missing numeric exit code on a non-tool-error call is treated as "may have run" (see below).
const launchFailed = (r) => { if (!r || r.isError) return false; const code = r.data && typeof r.data.exitCode === "number" ? r.data.exitCode : null; return code === 127 || code === 9009 || code === 126; };
const interpreterStarted = (r) => !!(r && !r.isError && r.data && typeof r.data.exitCode === "number" && !launchFailed(r));
// Called by the init path: an init call that was not refused and did not fail to launch may have created the private
// directory and state file (even when its receipt lacks a numeric exit code or exits non-zero after starting), so the
// interpreter is remembered for a BOUND cleanup; cleanup() itself refuses any --cleanup without this run's --init-dir.
const interpreterMayHaveRun = (r) => !!(r && !r.isError && !launchFailed(r));
// B8: an --init that exited 3 (no Pillow) / 126 / 127 / 9009 without printing any residual line created nothing, so it must
// NOT be registered for cleanup and must not trigger the missing-handle cleanup warning. Real residual lines always stay.
const interpreterCreatedNothing = (r) => {
  if (!r || r.isError) return false;
  const code = r.data && typeof r.data.exitCode === 'number' ? r.data.exitCode : null;
  if (!(code === 3 || code === 126 || code === 127 || code === 9009)) return false;
  return !residualText(String(r.output || ""));
};
// A bash tool that moved a long-running command to the background reports status "background" with a taskId instead of
// an exit code: never treat that as a failure, and never run cleanup concurrently with the still-running runner.
const backgroundReceipt = (r) => {
  const d = r && r.data && typeof r.data === "object" ? r.data : null;
  if (!d || d.status !== "background") return null;
  return { taskId: d.taskId === undefined || d.taskId === null ? null : String(d.taskId) };
};
// UTF-8 hex of the init tmpDir: passed as a plain ASCII argv token (no quotes, no shell syntax) so --run/--cleanup can
// tell "never initialized" (no hint) from "initialized but the state file was lost" (hint present).
const utf8Hex = (str) => {
  const bytes = [];
  for (let i = 0; i < str.length; i++) {
    let c = str.charCodeAt(i);
    if (c < 0x80) bytes.push(c);
    else if (c < 0x800) { bytes.push(0xc0 | (c >> 6), 0x80 | (c & 63)); }
    else if (c >= 0xd800 && c <= 0xdbff && i + 1 < str.length) {
      const c2 = str.charCodeAt(i + 1);
      if (c2 >= 0xdc00 && c2 <= 0xdfff) {
        const cp = 0x10000 + ((c - 0xd800) << 10) + (c2 - 0xdc00);
        bytes.push(0xf0 | (cp >> 18), 0x80 | ((cp >> 12) & 63), 0x80 | ((cp >> 6) & 63), 0x80 | (cp & 63));
        i += 1;
        continue;
      }
      bytes.push(0xef, 0xbf, 0xbd);
    } else if (c >= 0xd800 && c <= 0xdfff) { bytes.push(0xef, 0xbf, 0xbd); }
    else { bytes.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 63), 0x80 | (c & 63)); }
  }
  return bytes.map((b) => b.toString(16).padStart(2, "0")).join("");
};
// First parsable JSON object span from the whole-text scan (shared string/escape-aware scanner from common.js): braces
// inside strings or escapes, a glued "residual: ..." diagnostic or a diagnostics line containing braces never break
// the receipt. Known boundary (documented, behaviour intentionally pinned): scanJsonSpans only recognizes "{"..."}"
// spans and is NOT array-context aware, so an object embedded in an array (for example [{"a":1}] before the receipt)
// is matched by the whole-text scan and returned first; the product path emits a single JSON object per runner call
// (cover_tools three mutually exclusive prints, runner one receipt, residual lines carry no complete JSON object span in normal operation). When a preceding
// unbalanced "{" or a truncated JSON line hides a later complete receipt from the whole-text scan, fall back to the
// SAME scanner line by line from the last line backwards (last-line-first: first parsable non-array object per line;
// a non-object array such as [1,2,3] yields no object).
const parseReceiptObj = (text) => {
  const s = String(text || "");
  for (const span of scanJsonSpans(s)) {
    try {
      const v = JSON.parse(s.slice(span.start, span.end));
      if (v && typeof v === "object" && !Array.isArray(v)) return v;
    } catch (e) {}
  }
  const lines = s.split(/\r?\n/);
  for (let i = lines.length - 1; i >= 0; i--) {
    const line = lines[i];
    for (const span of scanJsonSpans(line)) {
      try {
        const v = JSON.parse(line.slice(span.start, span.end));
        if (v && typeof v === "object" && !Array.isArray(v)) return v;
      } catch (e) {}
    }
  }
  return null;
};
// One parser for every residual path: only text OUTSIDE top-level JSON spans is considered, so a legitimate
// "residual: " inside a receipt string (for example an outDir path) can never be mistaken for a diagnostic; every
// segment that starts with "residual: " (line start or glued right after a JSON object with no newline) is collected,
// joined and truncated to 300 characters.
const residualText = (text) => {
  const raw = String(text || "");
  const spans = scanJsonSpans(raw);
  let scan = raw;
  if (spans.length) {
    let masked = "";
    let pos = 0;
    for (const sp of spans) {
      masked += raw.slice(pos, sp.start) + raw.slice(sp.start, sp.end).replace(/[^\r\n]/g, " ");
      pos = sp.end;
    }
    masked += raw.slice(pos);
    scan = masked;
  }
  return scan.split(/\r?\n|(?=residual: )/).filter((l) => l.startsWith("residual: ")).join("; ").slice(0, 300);
};
// Every init attempt, the run and every cleanup attempt contribute to this list; a fallback interpreter must not overwrite
// an earlier residual (for example a python3 --init that left a private directory behind before python succeeded).
const residuals = [];
const initRuns = [];
const collectInitResiduals = () => {
  for (const attempt of initRuns) {
    const t = residualText(attempt.text);
    if (t && !residuals.includes(t)) residuals.push(t);
  }
};
// Normalize one --init receipt so the first attempt (dependency failure / fallback decision / cleanup registration) and
// the last attempt (final validation, error text and unknownReceipt) are always read through the same shape: reading a
// stale first-attempt exit code after a fallback interpreter succeeded or failed is impossible by construction.
const parseInitReceipt = (call) => {
  const caught = call && call.caught !== null && call.caught !== undefined ? String(call.caught) : null;
  const r = caught !== null ? { isError: true, output: caught } : (call && call.value) || null;
  const text = String((r && (r.output || (r.error && r.error.message))) || "");
  const exitCode = r && r.data && typeof r.data.exitCode === "number" ? r.data.exitCode : null;
  return { caught, r, isError: !!(r && r.isError), exitCode, text, obj: parseReceiptObj(text) };
};
const initReceiptFailed = (rec) => rec.caught !== null || rec.isError || !rec.r || rec.exitCode === null || rec.exitCode !== 0;
let fallbackProbeDeclined = false;
let fallbackProbeDetail = "";
// Cleanup / run binding for the active run: a fresh --init binds it to the new STATE_REL and its private directory, a
// resumeInit fallback binds it to the state file and directory recorded by the pending runner_pending result.
let activeState = STATE_REL;
let activeCfg = null;
let activeExpect = "";
let lastCleanupError = null;
const cleanup = async () => {
  // Nothing was ever launched (interpreter probe denied / no interpreter / tool-layer refusal): no state or config file
  // was created by this run, so there is nothing to clean and no residual may be reported for files that never existed.
  if (!cleanupInterpreters.length) { lastCleanupError = null; return true; }
  // #7: without this run's directory credential (--init-dir) never run an UNBOUND cleanup against whichever state path
  // happens to exist in the workspace (it may be an old state file, a symlink or another run's data). Residue printed by
  // the failed --init itself is still reported through the cleanup note; cleanup cannot be proven necessary without a handle.
  if (!activeExpect) {
    lastCleanupError = "cleanup could not run: the --init receipt lacked the private directory handle; check the workspace state file " + activeState + " and the temp directory for gemini_cover_* and remove them manually";
    return false;
  }
  const cfgArg = activeCfg ? shQuote(activeCfg) + " " : "";
  for (const c of cleanupInterpreters) {
    try {
      const cCall = await callBash({ command: c + " -I " + RUNNER_CMD + " --cleanup " + cfgArg + shQuote(activeState) + activeExpect });
      const r = cCall.caught ? { isError: true, output: cCall.caught } : cCall.value;
      // #7: a tool-layer refusal (permission declined or the call threw) is TERMINAL for cleanup — do not retry the
      // deletion with the next interpreter; report the leftover files through cleanupFailed instead. Only an
      // interpreter launch failure below may try the next interpreter.
      if (cCall.caught || (r && r.isError)) { lastCleanupError = "cleanup was refused at the tool layer (raw tool text withheld)"; return false; }
      // Cleanup is only proven when the tool returned a numeric exit code 0; a missing/undefined data or non-numeric
      // exit code is an unknown receipt and must surface as cleanupFailed instead of being treated as success.
      if (r && !r.isError && r.data && typeof r.data.exitCode === "number" && r.data.exitCode === 0) { lastCleanupError = null; return true; }
      const msg = String((r && (r.output || (r.error && r.error.message))) || "");
      const resid = residualText(msg);
      if (resid) { residuals.push(resid); lastCleanupError = resid; return false; }
      lastCleanupError = "cleanup returned no successful exit code (raw tool text withheld)";
    } catch (e) { lastCleanupError = "the cleanup bash call threw (raw tool text withheld)"; }
  }
  return false;
};
// Attached to every result that ran cleanup(), so a cleanup that could not verify or remove the private directory is reported
// (cleanupFailed: true + every collected residual/error) instead of being silently treated as success or hidden by a fallback.
const cleanupNote = () => {
  const parts = residuals.filter((v, i, a) => a.indexOf(v) === i);
  if (lastCleanupError && !parts.includes(lastCleanupError) && !parts.some((p) => p.includes(lastCleanupError) || lastCleanupError.includes(p))) parts.push(lastCleanupError);
  return parts.length ? { cleanupFailed: true, cleanupError: parts.join("; ").slice(0, 600) } : {};
};
// The host task_query result shape is not fixed across hosts: read a status from structured data first, then from a JSON
// or "status: x" textual receipt; only a short lowercase token is ever kept (raw tool text is never echoed).
const taskStatusOf = (res) => {
  const pick = (o) => {
    if (!o || typeof o !== "object") return null;
    if (typeof o.status === "string" && o.status) return o.status;
    if (o.task && typeof o.task === "object" && typeof o.task.status === "string" && o.task.status) return o.task.status;
    return null;
  };
  let st = pick(res && res.data);
  if (!st) {
    const txt = String((res && (res.output || (res.error && res.error.message))) || "");
    try { st = pick(JSON.parse(txt)); } catch (e) {}
    if (!st) {
      const m = /\bstatus\b\s*[:=]\s*"?([A-Za-z_-]+)/i.exec(txt);
      if (m) st = m[1];
    }
  }
  if (typeof st !== "string") return null;
  st = st.toLowerCase();
  return /^[a-z_-]+$/.test(st) ? st : null;
};
// Read-only filesystem check for a resumeInit continuation: the recorded tmpDir must be a direct child of the system
// temp dir whose basename starts with gemini_cover_ (realpath), the workspace state file must be a plain single-link
// regular file whose owner token equals <tmpDir>/.owner.json, and the state handle must name that same real directory.
// Only boolean verdicts / short reason tokens are emitted (no path, token or raw tool text).
const RESUME_VERIFY_CODE = [
  "import json,os,stat,sys,tempfile",
  "def emit(o):",
  "    sys.stdout.write(json.dumps(o) + chr(10)); sys.stdout.flush()",
  "try:",
  "    tmp_dir, state_file = sys.argv[1], sys.argv[2]",
  "    real = os.path.realpath(tmp_dir)",
  "    root = os.path.realpath(tempfile.gettempdir())",
  "    if os.path.dirname(real) != root or not os.path.basename(real).startswith('gemini_cover_'):",
  "        emit({'ok': False, 'reason': 'tmpdir_untrusted'}); sys.exit(0)",
  "    st = os.path.abspath(state_file)",
  "    lst = os.lstat(st)",
  "    if stat.S_ISLNK(lst.st_mode) or not stat.S_ISREG(lst.st_mode) or lst.st_nlink != 1:",
  "        emit({'ok': False, 'reason': 'state_untrusted'}); sys.exit(0)",
  "    with open(st, encoding='utf-8') as f: handle = json.load(f)",
  "    if not isinstance(handle, dict) or not handle.get('token'):",
  "        emit({'ok': False, 'reason': 'state_untrusted'}); sys.exit(0)",
  "    marker = os.path.join(real, '.owner.json')",
  "    ml = os.lstat(marker)",
  "    if stat.S_ISLNK(ml.st_mode) or not stat.S_ISREG(ml.st_mode):",
  "        emit({'ok': False, 'reason': 'owner_untrusted'}); sys.exit(0)",
  "    with open(marker, encoding='utf-8') as f: own = json.load(f)",
  "    if not isinstance(own, dict) or not own.get('token') or own.get('token') != handle.get('token'):",
  "        emit({'ok': False, 'reason': 'token_mismatch'}); sys.exit(0)",
  "    hd = handle.get('tmpDir')",
  "    if not hd or os.path.realpath(str(hd)) != real:",
  "        emit({'ok': False, 'reason': 'handle_dir_mismatch'}); sys.exit(0)",
  "    emit({'ok': True})",
  "except Exception:",
  "    emit({'ok': False, 'reason': 'resume_check_failed'})"
].join("\n");
const RESUME_STATE_RE = /^\.__gemini_cover_run_[a-z0-9]+_[a-z0-9]+\.state\.json$/;
const RESUME_HINT = "when that background task has finished successfully, re-call Stage 3 with the same inputs plus inputs.resumeInit = { taskId, stateFile, interpreter, tmpB64, tmpDir }: taskId/stateFile/interpreter come from this runner_pending result and tmpB64/tmpDir from the finished background --init receipt; Stage 3 verifies the task and the directory itself before using them";
let resumedRun = false;
let tmpB64 = null;
let tmpDir = null;
let cfgPath = null;
const RESUME_RAW = inputs.resumeInit === undefined || inputs.resumeInit === null ? null : inputs.resumeInit;
if (RESUME_RAW !== null) {
  const rObj = RESUME_RAW && typeof RESUME_RAW === "object" && !Array.isArray(RESUME_RAW) ? RESUME_RAW : null;
  const rTaskId = rObj && typeof rObj.taskId === "string" && rObj.taskId.trim() !== "" ? rObj.taskId : null;
  const rState = rObj && typeof rObj.stateFile === "string" && RESUME_STATE_RE.test(rObj.stateFile) ? rObj.stateFile : null;
  const rInterp = rObj && (rObj.interpreter === "python3" || rObj.interpreter === "python") ? rObj.interpreter : null;
  const rTmpDir = rObj && typeof rObj.tmpDir === "string" && rObj.tmpDir ? rObj.tmpDir : null;
  const rTmpB64 = rObj && typeof rObj.tmpB64 === "string" && rObj.tmpB64 ? rObj.tmpB64 : null;
  const resumeUnverified = (code, error) => ({ ok: false, stage: "resume_unverified", code, error, detail: "resumeInit data could not be verified; no file was written and no runner command was run (raw tool text withheld)", interpreter: py, toolPrefix: TOOL_PREFIX, tabId, browser: BROWSER });
  if (!rTaskId || !rState || !rInterp || !rTmpDir || !rTmpB64) {
    return resumeUnverified("resume_invalid", "inputs.resumeInit must be a plain object { taskId, stateFile, interpreter, tmpDir, tmpB64 } taken from this run's runner_pending record (taskId non-empty; stateFile a pending state filename; interpreter python3 or python); nothing was written or run");
  }
  if (typeof tools.task_query !== "function") {
    return resumeUnverified("task_query_unavailable", "this host cannot confirm that the background --init task has finished (tools.task_query is unavailable); refusing to resume, nothing was written or run, and do not retry automatically");
  }
  let queryCall = null;
  let queryCaught = null;
  try { queryCall = await tools.task_query({ task_id: rTaskId }); } catch (e) { queryCaught = String((e && e.message) || e); }
  if (queryCaught !== null || !queryCall || queryCall.isError) {
    return resumeUnverified("task_query_failed", "the background --init task could not be queried (the task was not found or the query failed or was refused); refusing to resume, nothing was written or run, and do not retry automatically");
  }
  const qStatus = taskStatusOf(queryCall);
  if (!qStatus) {
    return resumeUnverified("task_query_failed", "the background --init task query returned no verifiable status; refusing to resume, nothing was written or run, and do not retry automatically");
  }
  const qStatusSafe = /^[a-z_-]+$/.test(qStatus) ? qStatus : "unknown";
  if (qStatus !== "succeeded" && qStatus !== "failed" && qStatus !== "canceled" && qStatus !== "cancelled") {
    return {
      ok: false, pending: true, stage: "runner_pending", taskId: rTaskId, stateFile: rState, interpreter: rInterp, resumeHint: RESUME_HINT,
      error: "the background --init task is still running or has no final status (status: " + qStatusSafe + "); wait for it to finish and call Stage 3 again with inputs.resumeInit (taskId/stateFile/interpreter/tmpB64/tmpDir) — do NOT re-run Stage 3 before that background task is confirmed finished, otherwise the old private directory is left behind; nothing was written, initialized or decoded in this call",
      ...cleanupNote(), toolPrefix: TOOL_PREFIX, tabId, browser: BROWSER
    };
  }
  const endedBad = qStatus === "failed" || qStatus === "canceled" || qStatus === "cancelled";
  let resumeInterp = null;
  if (launchable.includes(rInterp)) resumeInterp = rInterp;
  else {
    const pr = await probeInterpreter(rInterp);
    if (pr.ok) { launchable.push(rInterp); resumeInterp = rInterp; }
  }
  const sep = rTmpDir.indexOf("\\") !== -1 && rTmpDir.indexOf("/") === -1 ? "\\" : "/";
  const dirNoSep = rTmpDir.replace(/[\\/]+$/, "");
  const wantB64 = dirNoSep + sep + "cover_b64.txt";
  let fsVerdict = "not_checked";
  let dataOk = false;
  if (qStatus === "succeeded" && resumeInterp && rTmpB64 === wantB64) {
    const probeCmd = resumeInterp + " -I -c " + shQuote(RESUME_VERIFY_CODE) + " " + shQuote(rTmpDir) + " " + shQuote(rState);
    const pCall = await callBash({ command: probeCmd });
    const pRes = pCall.caught ? { isError: true, output: pCall.caught } : pCall.value;
    if (pRes && !pRes.isError) {
      const pObj = parseBashJsonLine(String(pRes.output || ""));
      if (pObj && pObj.ok === true) { fsVerdict = "ok"; dataOk = true; }
      else if (pObj && typeof pObj.reason === "string" && /^[a-z_]+$/.test(pObj.reason)) fsVerdict = pObj.reason;
      else fsVerdict = "check_failed";
    } else {
      fsVerdict = "check_failed";
    }
  } else if (qStatus === "succeeded") {
    fsVerdict = !resumeInterp ? "interpreter_mismatch" : "tmpb64_mismatch";
  }
  if (qStatus === "succeeded" && dataOk) {
    // Verified continuation: --run uses this run's recorded state file and --init-dir of the verified private directory.
    py = resumeInterp;
    if (!cleanupInterpreters.includes(py)) cleanupInterpreters.push(py);
    tmpB64 = rTmpB64;
    tmpDir = rTmpDir;
    cfgPath = dirNoSep + sep + "run_config.json";
    activeState = rState;
    activeCfg = cfgPath;
    activeExpect = " --init-dir=" + utf8Hex(rTmpDir);
    resumedRun = true;
  } else {
    // Not continuable (task failed/canceled or the data did not match): clean ONLY the bound directory/state recorded by
    // the pending result, and re-init ONLY after that cleanup proved success; a failed cleanup is reported and stop.
    activeState = rState;
    activeCfg = null;
    activeExpect = " --init-dir=" + utf8Hex(rTmpDir);
    const cleanupInterp = resumeInterp || py;
    if (!cleanupInterpreters.includes(cleanupInterp)) cleanupInterpreters.push(cleanupInterp);
    const cleaned = await cleanup();
    if (!cleaned) {
      const why = endedBad ? "the background --init task ended as " + qStatusSafe : "the resumeInit data did not match this run's pending record (" + fsVerdict + ")";
      return { ok: false, stage: "resume_cleanup_failed", code: "cleanup_failed", error: "the background --init data could not be continued because " + why + " and the bound cleanup of that directory failed; refusing to re-run --init (any leftover is reported in cleanupFailed)", detail: "resume cleanup failed (raw tool text withheld)", taskId: rTaskId, stateFile: rState, ...cleanupNote(), interpreter: py, toolPrefix: TOOL_PREFIX, tabId, browser: BROWSER };
    }
    // Cleanup succeeded: fall through to a fresh --init with a fresh state file.
    activeState = STATE_REL;
    activeCfg = null;
    activeExpect = "";
  }
}
if (!resumedRun) {
  const initCall = await callBash({ command: py + " -I " + RUNNER_CMD + " --init " + shQuote(STATE_REL) });
  const firstRec = parseInitReceipt(initCall);
  initRuns.push(firstRec);
  // A background --init receipt is checked BEFORE any failure/fallback classification: the runner is still running in the
  // background, so it must neither be treated as failed nor trigger a second concurrent --init with another interpreter.
  const initBgEarly = backgroundReceipt(firstRec.r);
  if (initBgEarly) {
    // Report any residual observed in that init output without running --cleanup: a concurrent cleanup would race the
    // still-running background --init on the same state path.
    collectInitResiduals();
    return { ok: false, pending: true, stage: "runner_pending", taskId: initBgEarly.taskId, stateFile: STATE_REL, resumeHint: RESUME_HINT, error: "the Stage 3 runner --init is still running in the background; wait for it to finish (read the background task output) and re-verify before retrying — do NOT re-run Stage 3 before that background task is confirmed finished, otherwise the old private directory is left behind; nothing was decoded or treated as failed", ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
  }
  if (firstRec.r && interpreterMayHaveRun(firstRec.r) && !interpreterCreatedNothing(firstRec.r)) cleanupInterpreters.push(py);
  let lastInit = firstRec;
  if (initReceiptFailed(firstRec)) {
    const dependencyFailure = firstRec.caught === null && !firstRec.isError && (firstRec.exitCode === 3 || firstRec.exitCode === 126 || firstRec.exitCode === 127 || firstRec.exitCode === 9009 || /No module named PIL|Pillow is required|not found|cannot execute|is not recognized/i.test(firstRec.text));
    if (dependencyFailure && py === "python3") {
      let fallbackOk = launchable.includes("python");
      if (!fallbackOk) {
        const probeP2 = await probeInterpreter("python");
        if (probeP2.declined) {
          // The fallback probe was refused at the tool layer: no fallback is attempted. Cleanup still runs below (once the
          // cleanup helpers and collected init residuals exist) so an interpreter that already started is never left
          // behind without a report.
          fallbackProbeDeclined = true;
          fallbackProbeDetail = String(probeP2.detail || "");
        } else {
          fallbackOk = probeP2.ok;
        }
      }
      if (fallbackOk && !fallbackProbeDeclined) {
        py = "python";
        const initCall2 = await callBash({ command: py + " -I " + RUNNER_CMD + " --init " + shQuote(STATE_REL) });
        const secondRec = parseInitReceipt(initCall2);
        lastInit = secondRec;
        initRuns.push(secondRec);
        const initBg2 = backgroundReceipt(secondRec.r);
        if (initBg2) {
          // Report any residual already printed by either attempt without running --cleanup: a concurrent cleanup would
          // race the still-running background --init on the same state path (the risk the early background check avoids).
          collectInitResiduals();
          return { ok: false, pending: true, stage: "runner_pending", taskId: initBg2.taskId, stateFile: STATE_REL, resumeHint: RESUME_HINT, error: "the Stage 3 runner --init is still running in the background; wait for it to finish (read the background task output) and re-verify before retrying — do NOT re-run Stage 3 before that background task is confirmed finished, otherwise the old private directory is left behind; nothing was decoded or treated as failed", ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
        }
        if (secondRec.r && interpreterMayHaveRun(secondRec.r) && !interpreterCreatedNothing(secondRec.r)) cleanupInterpreters.push(py);
      }
    }
  }
  const initObj = lastInit.obj;
  // A final init receipt is only trusted when the call did not throw, was not a tool error, returned numeric exit 0, and
  // carried a complete ok:true JSON payload with both path fields. Anything else must only clean up and report failure.
  const initObjOk = !!(initObj && initObj.ok === true && typeof initObj.tmpB64 === "string" && initObj.tmpB64 && typeof initObj.tmpDir === "string" && initObj.tmpDir);
  const initFinalExitOk = !!(lastInit.r && !lastInit.isError && lastInit.caught === null && lastInit.r.data && typeof lastInit.r.data.exitCode === "number" && lastInit.r.data.exitCode === 0);
  const initReceiptOk = initObjOk && initFinalExitOk;
  // Paths from a parsed JSON receipt are kept even when the overall receipt was incomplete, so a safe --cleanup can be
  // bound to this run's --init-dir; the config path is only usable with a fully clean receipt.
  tmpB64 = initObj && typeof initObj.tmpB64 === "string" && initObj.tmpB64 ? initObj.tmpB64 : null;
  tmpDir = initObj && typeof initObj.tmpDir === "string" && initObj.tmpDir ? initObj.tmpDir : null;
  // The JSON config lives in the SAME private 0700 directory as cover_b64.txt (data only, never a script path).
  cfgPath = initReceiptOk && tmpB64 && tmpB64.endsWith("cover_b64.txt") ? tmpB64.slice(0, tmpB64.length - "cover_b64.txt".length) + "run_config.json" : null;
  activeState = STATE_REL;
  activeCfg = cfgPath;
  activeExpect = tmpDir ? (" --init-dir=" + utf8Hex(String(tmpDir))) : "";
  collectInitResiduals();
  if (fallbackProbeDeclined) {
    await cleanup();
    return { ok: false, stage: "interpreter_probe", error: "checking the fallback interpreter was refused or failed at the tool layer; no fallback was attempted", detail: fallbackProbeDetail, ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
  }
  if (!initReceiptOk || !tmpB64 || !cfgPath) {
    await cleanup();
    const unknownReceipt = !!initObj && lastInit.caught === null && !lastInit.isError && lastInit.exitCode === null && !initReceiptOk;
    return { ok: false, stage: "init_failed", error: "could not obtain a verified temp path from the runner (the final --init receipt was not a clean exit-0 ok:true JSON with complete tmpB64/tmpDir paths; needs python3 or python with Pillow)" + (unknownReceipt ? "; the receipt had no numeric exit code, so this run's state path was cleaned up through the ownership-checked --cleanup and any leftover is reported in cleanupFailed" : ""), detail: "runner --init failed or returned an incomplete receipt (raw tool text withheld)", ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
  }
}
const wrB64Call = await callWrite({ path: tmpB64, content: full });
if (wrB64Call.caught || (wrB64Call.value && wrB64Call.value.isError)) {
  await cleanup();
  return { ok: false, error: "write temp b64 failed", detail: "write temp b64 failed (raw tool text withheld)", ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
}
const wrCfgCall = await callWrite({ path: cfgPath, content: JSON.stringify({ tmpB64, tmpDir, outDir, mode, prefix, overwrite: inputs.overwrite === true }) });
if (wrCfgCall.caught || (wrCfgCall.value && wrCfgCall.value.isError)) {
  await cleanup();
  return { ok: false, error: "write runner config failed", detail: "write runner config failed (raw tool text withheld)", ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
}
const runCall = await callBash({ command: py + " -I " + RUNNER_CMD + " --run " + shQuote(cfgPath) + " " + shQuote(activeState) + activeExpect });
const run = runCall.caught ? { isError: true, output: runCall.caught } : runCall.value;
const runBg = backgroundReceipt(run);
if (runBg) {
  // Only report residuals already observed (init attempts and the background --run output); never run --cleanup concurrently.
  const runBgResid = residualText(String((run && run.output) || ""));
  if (runBgResid && !residuals.includes(runBgResid)) residuals.push(runBgResid);
  return { ok: false, pending: true, stage: "runner_pending", taskId: runBg.taskId, stateFile: activeState, configPath: cfgPath, resumeHint: "this runner_pending is the decode --run background task (the --init already succeeded); wait for this task to finish (its finally block cleans the temp directory) and do not pass inputs.resumeInit for it", error: "the Stage 3 decode runner is still running in the background; wait for that task to finish (its finally block cleans the temp directory) before deciding anything — do NOT re-run Stage 3 before that background task is confirmed finished, otherwise the old private directory is left behind; cleanup was not run concurrently and the run is NOT treated as failed", ...cleanupNote(), interpreter: py, toolPrefix: TOOL_PREFIX, tabId, browser: BROWSER };
}
if (!run || run.isError) {
  await cleanup();
  return { ok: false, error: "the decode runner could not be started", detail: "the decode runner could not be started (raw tool text withheld)", ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
}
const out = (run && run.output) || "";
let parsed = parseReceiptObj(out);
if (parsed === null) parsed = { ok: false, error: "the decode runner returned no JSON receipt", raw: String(out).slice(0, 500) };
const runOk = !!(parsed.ok === true && run.data?.exitCode === 0);
// Belt and braces: the runner removes the state file, config and private directory in its own finally block, but if it was killed before that ran, clean up here.
// --run cleans up in its own finally block and removes the state/config/private directory: a residual line it printed means the private directory is still
// there, so it is surfaced exactly like a failed --cleanup (on success as well as on failure) instead of hiding behind the exit
// code; after a failed --run the JS cleanup still runs as belt and braces for the case where the runner was killed mid-way.
const residualRun = residualText(out);
if (residualRun) { residuals.push(residualRun); lastCleanupError = residualRun; }
if (!runOk && !residualRun) { await cleanup(); }
const runCleanupNote = cleanupNote();
return { ok: runOk, result: parsed, charCount: full.length, ...runCleanupNote, interpreter: py, toolPrefix: TOOL_PREFIX, tabId, browser: BROWSER };
