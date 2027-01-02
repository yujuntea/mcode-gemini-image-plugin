const TOOL_SEG_RE = /^(?:mcp__)?(mcode-browser(?:_\d+)?)__$/;
// Current-session registry ONLY: the host renders {{DATA_DIR}} into skill content when the skill loads; if the
// placeholder was not rendered, the Python probe derives the active data dir from the host-injected bash PATH layout
// (<dataDir>/bin/hosts/<host-id>). If neither yields exactly one absolute data dir it fails closed with tool_binding —
// never falling back to another profile's registry.
// RAW FILE CONTRACT: this literal placeholder lives only in this scripts/common.js file (read as bytes by tools.read);
// the SKILL.md loader substitutes the full placeholder with the host-rendered data dir from its own probe. Keep it whole.
// The host renders {{DATA_DIR}} inside a block comment of this tiny probe; reading Function.prototype.toString keeps
// the rendered path as data (backslashes in a native Windows path never enter a JS string literal), and any value
// containing "*/" is rejected without parsing it as code. Unrendered or unsafe values fall back to PATH derivation.
function __geminiDataDirProbe() { /*{{DATA_DIR}}*/ }
const __geminiDataDirSrc = String(Function.prototype.toString.call(__geminiDataDirProbe));
const __geminiDataDirM = /\/\*([\s\S]*?)\*\//.exec(__geminiDataDirSrc);
const ACTIVE_DATA_DIR_RAW = __geminiDataDirM ? __geminiDataDirM[1] : "";
const ACTIVE_DATA_DIR_TEMPLATE = ACTIVE_DATA_DIR_RAW && !/\{\{/.test(ACTIVE_DATA_DIR_RAW) && ACTIVE_DATA_DIR_RAW.indexOf("*" + "/") === -1 ? ACTIVE_DATA_DIR_RAW : "";
const ACTIVE_DATA_DIR_HINT = ACTIVE_DATA_DIR_TEMPLATE;
const REG_SEGMENTS_CODE = [
  "import json,os,sys",
  "hint = sys.argv[1] if len(sys.argv) > 1 else ''",
  "skill = sys.argv[2] if len(sys.argv) > 2 else ''",
  "def skill_info(raw):",
  "    base = {'skillDirOk': False, 'skillDirReal': None, 'skillDirIsDir': False}",
  "    try:",
  "        if not isinstance(raw, str) or not raw or not os.path.isabs(raw): return base",
  "        rp = os.path.realpath(raw)",
  "        if not rp or not os.path.isabs(rp): return base",
  "        isd = bool(os.path.isdir(rp))",
  "        return {'skillDirOk': bool(isd), 'skillDirReal': rp if isd else None, 'skillDirIsDir': isd}",
  "    except Exception:",
  "        return base",
  "si = skill_info(skill)",
  "def emit(o):",
  "    o.update(si)",
  "    print(json.dumps(o, ensure_ascii=True)); sys.stdout.flush()",
  "cands = []",
  "if hint and '{{' not in hint and os.path.isabs(hint): cands.append(os.path.normpath(hint))",
  "if not cands:",
  "    for ent in (os.environ.get('PATH') or '').split(os.pathsep):",
  "        if not ent or not os.path.isabs(ent): continue",
  "        try: e = os.path.normpath(ent)",
  "        except Exception: continue",
  "        p = e.replace('\\\\', '/').split('/')",
  "        if len(p) >= 4 and p[-3] == 'bin' and p[-2] == 'hosts' and p[-1]:",
  "            d = os.path.normpath('/'.join(p[:-3]) or '/')",
  "            if os.path.isabs(d) and os.path.isdir(d) and d not in cands: cands.append(d)",
  "if len(cands) != 1:",
  "    emit({'ok': False, 'reason': 'active_data_dir_unknown' if not cands else 'active_data_dir_ambiguous', 'activeDataDir': None, 'registryPath': '<activeDataDir>/mcp-runtime-names.json', 'candidates': cands})",
  "    sys.exit(0)",
  "dd = cands[0]",
  "rp = os.path.join(dd, 'mcp-runtime-names.json')",
  "try:",
  "    with open(rp, encoding='utf-8') as f: d = json.load(f)",
  "except Exception:",
  "    emit({'ok': False, 'reason': 'registry_unreadable', 'activeDataDir': dd, 'registryPath': rp})",
  "    sys.exit(0)",
  "segs = []",
  "for s in (d.get('servers') or []):",
  "    if not isinstance(s, dict) or s.get('raw') != 'mcode-browser' or not isinstance(s.get('segment'), str): continue",
  "    try: k = json.loads(s.get('key') or '[]')",
  "    except Exception: k = None",
  "    if isinstance(k, list) and len(k) == 4 and k[0] == 'plugin' and k[1] == 'OFFICIAL' and k[2] == 'mcode-browser' and k[3] == 'mcode-browser': segs.append(s['segment'])",
  "emit({'ok': True, 'reason': 'ok', 'activeDataDir': dd, 'registryPath': rp, 'segments': sorted(set(segs))})"
].join("\n");
const officialSegmentOfPrefix = (p) => { const m = TOOL_SEG_RE.exec(String(p || "")); return m ? m[1] : null; };
const loadOfficialToolSegments = async (skillDir) => {
  const q = (s) => '"' + String(s).replace(/(["\\$`])/g, "\\$1") + '"';
  const unknownPath = "<activeDataDir>/mcp-runtime-names.json";
  const sd = typeof skillDir === "string" ? skillDir : "";
  for (const pyCmd of ["python3", "python"]) {
    let r = null, caught = null;
    try { r = await tools.bash({ command: pyCmd + " -I -c " + q(REG_SEGMENTS_CODE) + " " + q(ACTIVE_DATA_DIR_HINT) + " " + q(sd) }); }
    catch (e) { caught = String((e && e.message) || e); }
    if (caught !== null || !r || r.isError) return { ok: false, reason: "registry_refused", path: unknownPath };
    const code = r.data && typeof r.data.exitCode === "number" ? r.data.exitCode : null;
    const parsed = parseBashJsonLine(r.output);
    if (code === 0) {
      if (parsed && parsed.ok === true && Array.isArray(parsed.segments)) {
        const sdReal = typeof parsed.skillDirReal === "string" && parsed.skillDirReal ? parsed.skillDirReal : null;
        if (parsed.skillDirOk !== true || parsed.skillDirIsDir !== true || !sdReal) return { ok: false, reason: "skill_dir_unresolved", path: typeof parsed.registryPath === "string" && parsed.registryPath ? parsed.registryPath : unknownPath, activeDataDir: typeof parsed.activeDataDir === "string" ? parsed.activeDataDir : null };
        return { ok: true, segments: parsed.segments, path: typeof parsed.registryPath === "string" && parsed.registryPath ? parsed.registryPath : unknownPath, activeDataDir: typeof parsed.activeDataDir === "string" ? parsed.activeDataDir : null, skillDir: sdReal };
      }
      return { ok: false, reason: (parsed && typeof parsed.reason === "string" && parsed.reason) || "registry_unreadable", path: (parsed && typeof parsed.registryPath === "string" && parsed.registryPath) || unknownPath, activeDataDir: parsed && typeof parsed.activeDataDir === "string" ? parsed.activeDataDir : null };
    }
    if (code === 127 || code === 9009 || code === 126) continue;
    return { ok: false, reason: "registry_unreadable", path: (parsed && typeof parsed.registryPath === "string" && parsed.registryPath) || unknownPath };
  }
  return { ok: false, reason: "no_interpreter", path: unknownPath };
};
// Resolve the official mcode-browser tool binding from this session's real tool registry (a host may register only a
// suffix alias, or two copies may coexist); never guess between bindings. Every browser call of this run uses the one
// resolved binding and carries the same browser value, and the binding is returned so later stages reuse it.
const BROWSER_OPS = ["goto", "evaluate", "snapshot", "attach_files", "click", "tab_close"];
const resolveToolPrefixes = () => {
  let keys = [];
  try { keys = Object.keys(tools || {}); } catch (e) { keys = []; }
  const prefixes = new Set();
  for (const k of keys) {
    const m = /^((?:mcp__)?mcode-browser(?:_\d+)?__)([a-z_]+)$/.exec(String(k));
    if (m && BROWSER_OPS.includes(m[2])) prefixes.add(m[1]);
  }
  return [...prefixes];
};

// Shared binding resolution used by ALL three stages: reuse the passed prefix (stages 2/3) or auto-discover it (stage 1),
// then verify it against this session's official registry. Returns { ok:true, prefix } or a ready tool_binding error object.
const SKILL_DIR_UNRESOLVED_ERROR = "the skill directory could not be resolved to an existing directory with realpath; refusing the run before any browser call, file write or execution (path withheld)";
const resolveBrowserBinding = async (requested, skillDir) => {
  const skillDirFail = () => ({ ok: false, stage: "tool_binding", code: "skill_dir_unresolved", error: SKILL_DIR_UNRESOLVED_ERROR, toolPrefix: null });
  if (requested) {
    const reqSeg = officialSegmentOfPrefix(requested);
    if (!reqSeg) return { ok: false, stage: "tool_binding", error: "the toolPrefix passed from Stage 1 is not an official mcode-browser binding or host alias: " + requested, toolPrefix: null };
    const reqReg = await loadOfficialToolSegments(skillDir);
    if (!reqReg.ok && reqReg.reason === "skill_dir_unresolved") return skillDirFail();
    if (!reqReg.ok || !reqReg.segments.includes(reqSeg)) return { ok: false, stage: "tool_binding", error: "the toolPrefix passed from Stage 1 is not verified as an official mcode-browser plugin binding in the host registry (probed registry file: " + (reqReg.path || "<activeDataDir>/mcp-runtime-names.json") + "; reason: " + (reqReg.reason || "unverified") + ")", toolPrefix: null };
    return { ok: true, prefix: requested, skillDir: reqReg.skillDir };
  }
  const arr = resolveToolPrefixes();
  if (arr.length !== 1) {
    return { ok: false, stage: "tool_binding", error: arr.length ? "more than one mcode-browser tool binding is registered in this session (" + arr.join(", ") + "); refusing to guess" : "no mcode-browser tool binding (goto/evaluate/snapshot/attach_files/click/tab_close) is registered in this session; the official browser extension plugin is not enabled", toolPrefix: null };
  }
  const autoSeg = officialSegmentOfPrefix(arr[0]);
  const autoReg = autoSeg ? await loadOfficialToolSegments(skillDir) : { ok: false, reason: "bad_prefix_format" };
  if (!autoReg.ok && autoReg.reason === "skill_dir_unresolved") return skillDirFail();
  if (!autoReg.ok || !autoReg.segments.includes(autoSeg)) return { ok: false, stage: "tool_binding", error: "the resolved mcode-browser binding could not be verified as belonging to the official mcode-browser plugin in the host registry mcp-runtime-names.json (" + (autoReg.reason || "segment_not_official") + "; probed registry file: " + (autoReg.path || "<activeDataDir>/mcp-runtime-names.json") + ")", toolPrefix: null };
  return { ok: true, prefix: arr[0], skillDir: autoReg.skillDir };
};

// Shared DOM selectors + model-reply-root helpers used by Stage 1 and Stage 2 (same implementation injected into both
// page expressions). Stable roots exclude the bare generated wrapper; response selectors include it for ancestor checks.
const RESP_SEL = 'message-content, [data-message-author-role="model"], [class*="model-response"], [class*="response-container"], [class*="generated"]';
const STABLE_RESP_SEL = 'message-content, [data-message-author-role="model"], [class*="model-response"], [class*="response-container"]';
const PICK_EDITOR_JS = "(() => { const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }; const all = [...document.querySelectorAll('[contenteditable=\"true\"],[role=\"textbox\"]')].filter(vis); const aria = (e) => (e.getAttribute ? (e.getAttribute('aria-label') || '') : ''); return all.find(e => /为 Gemini 输入提示|Enter a prompt for Gemini/i.test(aria(e))) || null; })()";
const AREA_SEL_JS = 'form, [role="form"], [class*="composer"], [class*="input-area"], [class*="text-input-field"], [class*="inputbox"], [class*="input-container"]';
// Shared "inside the prompt input area" predicate used by Stage 1's submit verification and Stage 2's candidate filter.
const IN_COMPOSER_FN_JS = `(el) => { try { return !!(el && typeof el.closest === 'function' && el.closest(${JSON.stringify(AREA_SEL_JS)})); } catch (e) { return false; } }`;
const REPLY_ROOT_HELPERS_JS = `
      const stableOf = (el) => { let p = el && el.parentElement, root = null; while (p) { if (typeof p.matches === "function" && p.matches(${JSON.stringify(STABLE_RESP_SEL)})) root = p; p = p.parentElement; } return root; };
      const respChainOf = (el) => { const out = []; let p = el && el.parentElement; while (p) { if (typeof p.matches === "function" && p.matches(${JSON.stringify(RESP_SEL)})) out.push(p); p = p.parentElement; } return out; };
      const outermostRoots = (els) => els.filter((el) => !els.some((o) => o !== el && typeof o.contains === "function" && o.contains(el)));
`;
// Shared browser parameter validation for all three stages: only "chrome" / "edge"; omitted means "chrome".
const normalizeBrowserParam = (value) => {
  if (value === undefined || value === null || value === "") return { ok: true, browser: "chrome" };
  if (value === "chrome" || value === "edge") return { ok: true, browser: value };
  return { ok: false, browser: null };
};
// Strict tabId normalization shared by all three stages (single implementation): only a positive safe integer number or
// its canonical decimal string is accepted. Every other type (array / object / boolean / null / undefined) is rejected
// BEFORE any String() coercion, and whitespace / leading zeros are never normalized away.
const normalizeTabId = (value) => {
  if (typeof value === "number") return Number.isSafeInteger(value) && value > 0 ? { ok: true, tabId: value } : { ok: false, tabId: null };
  if (typeof value === "string") {
    if (!/^[1-9]\d*$/.test(value)) return { ok: false, tabId: null };
    const n = Number(value);
    return Number.isSafeInteger(n) && n > 0 ? { ok: true, tabId: n } : { ok: false, tabId: null };
  }
  return { ok: false, tabId: null };
};
// Official mcode-browser SUCCESS receipts may end with one or more auto-accepted JS-dialog notice lines appended by the
// extension: "\n\u2139\ufe0f JS alert auto-accepted: <JSON string>" (one line per auto-accepted alert). Only lines at the
// very tail that match that exact prefix and carry a valid JSON string are stripped; any other suffix is left untouched.
const OFFICIAL_NOTICE_PREFIX = "\u2139\ufe0f JS alert auto-accepted: ";
const stripOfficialNotices = (text) => {
  if (typeof text !== "string") return { text, stripped: 0 };
  let rest = text;
  let stripped = 0;
  for (;;) {
    let body = rest;
    while (/\r?\n$/.test(body)) body = body.slice(0, body.length - (body.endsWith("\r\n") ? 2 : 1));
    const nl = Math.max(body.lastIndexOf("\n"), body.lastIndexOf("\r"));
    const line = nl === -1 ? body : body.slice(nl + 1);
    if (!line.startsWith(OFFICIAL_NOTICE_PREFIX)) break;
    let ok = false;
    try { const v = JSON.parse(line.slice(OFFICIAL_NOTICE_PREFIX.length)); ok = typeof v === "string"; } catch (e) { ok = false; }
    if (!ok) break;
    rest = nl === -1 ? "" : body.slice(0, nl);
    stripped += 1;
  }
  return { text: stripped ? rest : text, stripped };
};
// Shared bash-receipt parser (promoted from loadOfficialToolSegments): strip trailing official notice lines, then scan
// whole lines from the back for a JSON object (arrays and non-objects are ignored).
const parseBashJsonLine = (out) => {
  const stripped = stripOfficialNotices(String(out || ""));
  const ls = stripped.text.split(/\r?\n/);
  for (let i = ls.length - 1; i >= 0; i--) {
    const t = ls[i].trim();
    if (t.startsWith("{") && t.endsWith("}")) {
      try { const o = JSON.parse(t); if (o && typeof o === "object" && !Array.isArray(o)) return o; } catch (e) {}
    }
  }
  return null;
};
// String/escape-aware scan for top-level JSON object spans (start inclusive, end exclusive). Used by Stage 3's receipt
// parser to tell real receipt JSON apart from free-text diagnostics such as residual lines.
const scanJsonSpans = (text) => {
  const s = String(text == null ? "" : text);
  const spans = [];
  let depth = 0, start = -1, inStr = false, esc = false;
  for (let i = 0; i < s.length; i++) {
    const ch = s.charAt(i);
    if (inStr) {
      if (esc) { esc = false; continue; }
      if (ch === "\\") { esc = true; continue; }
      if (ch === "\"") inStr = false;
      continue;
    }
    if (ch === "\"") { inStr = true; continue; }
    if (ch === "{") { if (depth === 0) start = i; depth += 1; continue; }
    if (ch === "}" && depth > 0) { depth -= 1; if (depth === 0) { spans.push({ start, end: i + 1 }); start = -1; } continue; }
  }
  return spans;
};
// Injected page-expression helpers (single definitions shared by every Stage 1 expression): the "is this element still a
// valid prompt input area" predicate, and "is a generation currently running" (visible stop button) predicate.
const AREA_VALID_FN_JS = `(area, ed, inp, respSel, areaSel) => {
  const isPageRoot = (n) => !n || n.nodeType !== 1 || n === document.body || n === document.documentElement;
  const hasAreaSemantics = (n) => { if (isPageRoot(n)) return false; try { return typeof n.matches === 'function' && n.matches(areaSel); } catch (e) { return false; } };
  const containsReply = (n) => { try { return !!n.querySelector(respSel); } catch (e) { return false; } };
  return !!(area && area.isConnected !== false && ed && inp && hasAreaSemantics(area) && typeof area.contains === 'function' && area.contains(ed) && area.contains(inp) && !containsReply(area));
}`;
const IS_GENERATING_FN_JS = `() => [...document.querySelectorAll('button')].some((b) => { const a = ((b.getAttribute && b.getAttribute('aria-label')) || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); })`;
// Shared tool-call capture + receipt decoding for all three stages (each stage keeps its own error shape): a thrown tool
// error is captured so a click that may already have happened always becomes a structured result, never an uncaught throw.
const callTool = async (fn) => { try { return { caught: null, value: await fn() }; } catch (e) { return { caught: String((e && e.message) || e), value: undefined }; } };
const decodeReceiptValue = (r) => {
  if (!r || r.isError) return { ok: false, value: undefined };
  let v = (r.data && typeof r.data === "object" && "result" in r.data) ? r.data.result : r.data;
  if (v === undefined || v === null || (typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 0)) v = r.output;
  for (let i = 0; i < 3 && typeof v === "string"; i++) {
    const t = stripOfficialNotices(v).text.trim();
    if (t.startsWith("\"") || t.startsWith("{") || t.startsWith("[")) { try { v = JSON.parse(t); continue; } catch (e) {} }
    break;
  }
  return { ok: true, value: v };
};
// Terminal receipt classifier shared by every stage: a tool-layer refusal (thrown call or isError receipt) whose internal
// text names a closed tab, a refused/declined action or a human handoff stops the run without any further page operation.
// A native JS dialog is terminal even when the tool call itself returned successfully, so it is checked before parsing
// any ordinary result. The official mcode-browser notice starts with "⚠️ JS_DIALOG (...)" (U+26A0 U+FE0F + space), while
// older harnesses used a plain line-start "JS_DIALOG:"; both forms are accepted. The raw tool text is never echoed back.
const TERMINAL_RECEIPT_RULES = [
  { code: "tab_missing", re: /Tab\s+\d+\s+no longer exists|no tab with id|Tab not found|Unknown tab|(?<![A-Za-z])target closed|Session closed|No target with given id|web page closed|page has been closed|No such tab/i },
  { code: "retry_refused", re: /Do not retry the same call|without retrying|Do NOT call need_human|do not keep polling|user declined browser action|Timed out waiting for user approval|belongs to another conversation|not a MiniMax Code group|does not allow extensions to automate|cannot be controlled|can not be controlled|not allowed to control|cannot access this page|Cannot access (?:a )?(?:chrome|edge)|permission denied|tool (?:call )?(?:refused|denied)|refused by (?:the )?user|user (?:declined|denied|refused)|access denied|is not allowed|refused|declined|permission/i },
  { code: "needs_human", re: /NEEDS_HUMAN|need_human|human handoff|ask the user to do this step by hand|install_extension|enable_extension|install_chrome|install_edge|custom_user_data_dir|not connected|ENOENT|还没连上/i },
];
const JS_DIALOG_RE = /(?:^|\r?\n)\s*(?:\u26A0\uFE0F\s+)?JS_DIALOG\b/;
const receiptTextOf = (call, r) => {
  const texts = [];
  if (call && call.caught !== null && call.caught !== undefined) texts.push(String(call.caught));
  if (r) {
    if (r.output) texts.push(String(r.output));
    if (r.error && r.error.message) texts.push(String(r.error.message));
    if (r.error && r.error.code) texts.push(String(r.error.code));
  }
  return texts.join("\n");
};
const terminalReceiptOf = (call, r) => {
  const $text = receiptTextOf(call, r);
  if (JS_DIALOG_RE.test($text)) return { code: "dialog", needsHuman: true };
  const caught = !!(call && call.caught !== null && call.caught !== undefined);
  const isErr = !!(r && r.isError);
  if (!caught && !isErr) return null;
  const hit = TERMINAL_RECEIPT_RULES.find((t) => t.re.test($text));
  return hit ? { code: hit.code, needsHuman: hit.code === "needs_human" } : null;
};
const terminalData = (o, hit, fallbackCode) => ({ ok: false, stage: "terminal", code: (hit && hit.code) || fallbackCode || "tool_error", needsHuman: !!(hit && hit.needsHuman), error: "a browser tool call was refused or returned a terminal error; stopping without any further page operation and without writing a prompt or saving a new baseline (raw tool text withheld)", ...o });

