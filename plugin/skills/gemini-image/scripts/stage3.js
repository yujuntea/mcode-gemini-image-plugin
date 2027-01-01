const RAW_TAB_ID = inputs.tabId;
let tabId = null;
if (RAW_TAB_ID !== undefined && RAW_TAB_ID !== null && RAW_TAB_ID !== "") {
  const rawStr = String(RAW_TAB_ID).trim();
  const n = typeof RAW_TAB_ID === "number" ? RAW_TAB_ID : (/^\d+$/.test(rawStr) ? Number(rawStr) : NaN);
  if (Number.isSafeInteger(n) && n > 0) tabId = n;
}
if (!tabId) return { ok: false, stage: "validate", error: "inputs.tabId must be a positive integer tab id" };
const outDir = inputs.outDir;
const mode = inputs.mode || "wechat";
const prefix = inputs.prefix === undefined ? "cover" : inputs.prefix;
if (typeof prefix !== "string" || !prefix) return { ok: false, stage: "validate", error: 'inputs.prefix must be a non-empty string when provided (omit it to use the default cover)' };
const runnerPath = inputs.runnerPath;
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
const __bindRes = await resolveBrowserBinding(REQUESTED_TOOL_PREFIX);
if (!__bindRes.ok) return { ...__bindRes, tabId, browser: BROWSER };
TOOL_PREFIX = __bindRes.prefix;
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
// One parser for every residual path: every segment that starts with "residual: " is collected (the runner writes one
// residual line per problem; the real tools.bash can glue stderr right after stdout with no newline), joined, and truncated.
const residualText = (text) => String(text || "").split(/\r?\n|(?=residual: )/).filter((l) => l.startsWith("residual: ")).join("; ").slice(0, 300);
// Every init attempt, the run and every cleanup attempt contribute to this list; a fallback interpreter must not overwrite
// an earlier residual (for example a python3 --init that left a private directory behind before python succeeded).
const residuals = [];
const initRuns = [];
let fallbackProbeDeclined = false;
let fallbackProbeDetail = "";
const initCall = await callBash({ command: py + " -I " + RUNNER_CMD + " --init " + shQuote(STATE_REL) });
let init = initCall.caught ? { isError: true, output: initCall.caught } : initCall.value;
let initToolCaught = !!initCall.caught;
// A background --init receipt is checked BEFORE any failure/fallback classification: the runner is still running in the
// background, so it must neither be treated as failed nor trigger a second concurrent --init with another interpreter.
const initBgEarly = backgroundReceipt(init);
if (initBgEarly) return { ok: false, pending: true, stage: "runner_pending", taskId: initBgEarly.taskId, stateFile: STATE_REL, error: "the Stage 3 runner --init is still running in the background; wait for it to finish (read the background task output) and re-verify before retrying — do NOT re-run Stage 3 before that background task is confirmed finished, otherwise the old private directory is left behind; nothing was decoded or treated as failed", interpreter: py, tabId, browser: BROWSER };
initRuns.push({ py, r: init });
if (interpreterMayHaveRun(init) && !interpreterCreatedNothing(init)) cleanupInterpreters.push(py);
let initDenied = !!(initCall.caught || (init && init.isError));
const initExitCode = init && init.data && typeof init.data.exitCode === "number" ? init.data.exitCode : null;
const initText = String((init && (init.output || (init.error && init.error.message))) || "");
const initFailed = initDenied || !init || initExitCode === null || initExitCode !== 0;
if (initFailed) {
  const dependencyFailure = !initDenied && (initExitCode === 3 || initExitCode === 126 || initExitCode === 127 || initExitCode === 9009 || /No module named PIL|Pillow is required|not found|cannot execute|is not recognized/i.test(initText));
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
      init = initCall2.caught ? { isError: true, output: initCall2.caught } : initCall2.value;
      initToolCaught = !!initCall2.caught;
      const initBg2 = backgroundReceipt(init);
      if (initBg2) {
        // Report any residual already printed by the earlier interpreter attempt without running --cleanup: a concurrent
        // cleanup would race the still-running background --init on the same state path (the risk the early background
        // check exists to avoid). Residuals only, never a cleanup attempt.
        for (const attempt of initRuns) { const t = residualText(String((attempt.r && attempt.r.output) || "")); if (t) residuals.push(t); }
        const bg2Parts = residuals.filter((v, i, a) => a.indexOf(v) === i);
        return { ok: false, pending: true, stage: "runner_pending", taskId: initBg2.taskId, stateFile: STATE_REL, error: "the Stage 3 runner --init is still running in the background; wait for it to finish (read the background task output) and re-verify before retrying — do NOT re-run Stage 3 before that background task is confirmed finished, otherwise the old private directory is left behind; nothing was decoded or treated as failed", ...(bg2Parts.length ? { cleanupFailed: true, cleanupError: bg2Parts.join("; ").slice(0, 600) } : {}), interpreter: py, tabId, browser: BROWSER };
      }
      initRuns.push({ py, r: init });
      if (interpreterMayHaveRun(init) && !interpreterCreatedNothing(init)) cleanupInterpreters.push(py);
      initDenied = !!(initCall2.caught || (init && init.isError));
    }
  }
}
// Extract the first balanced JSON object of a line, so a clean receipt followed by a glued "residual: ..." diagnostic
// still decodes (and the residual is reported separately through cleanupNote).
const parseReceiptObj = (text) => {
  const lines = String(text || "").split(String.fromCharCode(10));
  const firstObject = (t) => {
    // Whole-line JSON.parse first: a clean receipt parses even when paths contain braces or quotes.
    try { const v = JSON.parse(t); if (v && typeof v === "object" && !Array.isArray(v)) return v; } catch (e) {}
    // Fallback: scan for the first balanced {...} while skipping string contents and escapes, so a lone brace inside a
    // filename or a glued "residual: ..." diagnostic after the JSON can never break the structure.
    for (let start = 0; start < t.length; start++) {
      if (t.charAt(start) !== "{") continue;
      let depth = 0, inStr = false, esc = false, end = -1;
      for (let k = start; k < t.length; k++) {
        const ch = t.charAt(k);
        if (inStr) {
          if (esc) esc = false;
          else if (ch === "\\") esc = true;
          else if (ch === "\"") inStr = false;
          continue;
        }
        if (ch === "\"") { inStr = true; continue; }
        if (ch === "{") depth += 1;
        else if (ch === "}") { depth -= 1; if (depth === 0) { end = k; break; } }
      }
      if (end <= start) continue;
      try { const v = JSON.parse(t.slice(start, end + 1)); if (v && typeof v === "object" && !Array.isArray(v)) return v; } catch (e) {}
      break;
    }
    return null;
  };
  for (let i = lines.length - 1; i >= 0; i--) {
    const t = lines[i].trim();
    if (!t.startsWith("{")) continue;
    const v = firstObject(t);
    if (v) return v;
  }
  return null;
};
let initObj = parseReceiptObj(String((init && init.output) || ""));
// A final init receipt is only trusted when the call did not throw, was not a tool error, returned numeric exit 0, and
// carried a complete ok:true JSON payload with both path fields. Anything else must only clean up and report failure.
const initObjOk = !!(initObj && initObj.ok === true && typeof initObj.tmpB64 === "string" && initObj.tmpB64 && typeof initObj.tmpDir === "string" && initObj.tmpDir);
const initFinalExitOk = !!(init && !init.isError && !initToolCaught && init.data && typeof init.data.exitCode === "number" && init.data.exitCode === 0);
const initReceiptOk = initObjOk && initFinalExitOk;
// Paths from a parsed JSON receipt are kept even when the overall receipt was incomplete, so a safe --cleanup can be
// bound to this run's --init-dir; the config path is only usable with a fully clean receipt.
const tmpB64 = initObj && typeof initObj.tmpB64 === "string" && initObj.tmpB64 ? initObj.tmpB64 : null;
const tmpDir = initObj && typeof initObj.tmpDir === "string" && initObj.tmpDir ? initObj.tmpDir : null;
// The JSON config lives in the SAME private 0700 directory as cover_b64.txt (data only, never a script path).
const cfgPath = initReceiptOk && tmpB64 && tmpB64.endsWith("cover_b64.txt") ? tmpB64.slice(0, tmpB64.length - "cover_b64.txt".length) + "run_config.json" : null;
const expectArg = tmpDir ? (" --init-dir=" + utf8Hex(String(tmpDir))) : "";
// Cleanup tries every interpreter that could start the runner, in order, until one returns exit 0.
let lastCleanupError = null;
for (const attempt of initRuns) { const t = residualText(String((attempt.r && attempt.r.output) || "")); if (t) residuals.push(t); }
const cleanup = async () => {
  // Nothing was ever launched (interpreter probe denied / no interpreter / tool-layer refusal): no state or config file
  // was created by this run, so there is nothing to clean and no residual may be reported for files that never existed.
  if (!cleanupInterpreters.length) { lastCleanupError = null; return true; }
  // #7: without this run's directory credential (--init-dir) never run an UNBOUND cleanup against whichever state path
  // happens to exist in the workspace (it may be an old state file, a symlink or another run's data). Residue printed by
  // the failed --init itself is still reported through the cleanup note; cleanup cannot be proven necessary without a handle.
  if (!expectArg) {
    lastCleanupError = "cleanup could not run: the --init receipt lacked the private directory handle; check the workspace state file " + STATE_REL + " and the temp directory for gemini_cover_* and remove them manually";
    return false;
  }
  const cfgArg = cfgPath ? shQuote(cfgPath) + " " : "";
  for (const c of cleanupInterpreters) {
    try {
      const cCall = await callBash({ command: c + " -I " + RUNNER_CMD + " --cleanup " + cfgArg + shQuote(STATE_REL) + expectArg });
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
if (fallbackProbeDeclined) {
  await cleanup();
  return { ok: false, stage: "interpreter_probe", error: "checking the fallback interpreter was refused or failed at the tool layer; no fallback was attempted", detail: fallbackProbeDetail, ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
}
if (!initReceiptOk || !tmpB64 || !cfgPath) {
  await cleanup();
  const unknownReceipt = !!initObj && !initDenied && initExitCode === null && !initReceiptOk;
  return { ok: false, stage: "init_failed", error: "could not obtain a verified temp path from the runner (the final --init receipt was not a clean exit-0 ok:true JSON with complete tmpB64/tmpDir paths; needs python3 or python with Pillow)" + (unknownReceipt ? "; the receipt had no numeric exit code, so this run's state path was cleaned up through the ownership-checked --cleanup and any leftover is reported in cleanupFailed" : ""), detail: "runner --init failed or returned an incomplete receipt (raw tool text withheld)", ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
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
const runCall = await callBash({ command: py + " -I " + RUNNER_CMD + " --run " + shQuote(cfgPath) + " " + shQuote(STATE_REL) + expectArg });
const run = runCall.caught ? { isError: true, output: runCall.caught } : runCall.value;
const runBg = backgroundReceipt(run);
if (runBg) return { ok: false, pending: true, stage: "runner_pending", taskId: runBg.taskId, stateFile: STATE_REL, configPath: cfgPath, error: "the Stage 3 decode runner is still running in the background; wait for that task to finish (its finally block cleans the temp directory) before deciding anything — do NOT re-run Stage 3 before that background task is confirmed finished, otherwise the old private directory is left behind; cleanup was not run concurrently and the run is NOT treated as failed", interpreter: py, toolPrefix: TOOL_PREFIX, tabId, browser: BROWSER };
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
let runCleanupNote = {};
if (residualRun) { residuals.push(residualRun); lastCleanupError = residualRun; }
if (!runOk && !residualRun) { await cleanup(); }
runCleanupNote = cleanupNote();
return { ok: runOk, result: parsed, charCount: full.length, ...runCleanupNote, interpreter: py, toolPrefix: TOOL_PREFIX, tabId, browser: BROWSER };
