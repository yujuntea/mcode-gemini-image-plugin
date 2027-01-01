const PROMPT = inputs.prompt;
const ASPECT = inputs.aspectRatio || "16:9";
const GROUP_TASK = inputs.groupTask || "Gemini 生图";
const BROWSER = inputs.browser || "chrome";
const SEND_CONFIRMED = inputs.sendConfirmed === true;
const GROUP_SERIAL_CONFIRMED = inputs.serialGroupConfirmed === true;
const RAW_TAB_ID = inputs.tabId;
const TAB_ID_PROVIDED = !(RAW_TAB_ID === undefined || RAW_TAB_ID === null || RAW_TAB_ID === "");
const RAW_REF = inputs.refImagePath;
const HAS_REF = !(RAW_REF === undefined || RAW_REF === null || RAW_REF === "");
const REF_PATH = HAS_REF && typeof RAW_REF === "string" ? RAW_REF : null;
// Shared state carried by every return branch (via ret): referenceAttached turns true only after the confirmed attach
// receipt, and previewOk is null when no reference image was requested, false until the reference preview is verified
// (and again if it is lost before sending), true once it is present.
let referenceAttached = false;
let previewOk = HAS_REF ? false : null;
let promptWritten = false;
let uploadDomRestoreFailed = false;
let TOOL_PREFIX = null;
let refCleanupFailed = false;
const REF_CLEANUP_FAIL_MSG = "the private reference snapshot could not be confirmed removed; check the temp directory for gemini_ref_* and remove it manually (raw tool text withheld)";
const DOM_RESTORE_FAIL_MSG = "the temporary upload control could not be confirmed restored on the page (the restore handle was kept in the page; do not upload or send again — re-verify the page and restore it before any further action) (raw tool text withheld)";
const ret = (o) => ({ ...o, ...(refCleanupFailed && !o.snapshotCleanupFailed ? { snapshotCleanupFailed: true, snapshotCleanupError: REF_CLEANUP_FAIL_MSG } : {}), ...(uploadDomRestoreFailed ? { domRestoreFailed: true, domRestoreError: DOM_RESTORE_FAIL_MSG } : {}), referenceAttached, previewOk, promptWritten: (typeof o.promptWritten === "boolean" ? o.promptWritten : promptWritten), ...(Object.prototype.hasOwnProperty.call(o, "toolPrefix") ? {} : (TOOL_PREFIX ? { toolPrefix: TOOL_PREFIX } : {})) });
if (!PROMPT || typeof PROMPT !== "string") return ret({ ok: false, stage: "validate", error: "inputs.prompt is required" });
if (!/^\d+:\d+$/.test(ASPECT)) return ret({ ok: false, stage: "validate", error: "inputs.aspectRatio must look like 16:9" });
if (BROWSER !== "chrome" && BROWSER !== "edge") return ret({ ok: false, stage: "validate", error: 'inputs.browser must be "chrome" or "edge"' });
if (HAS_REF && !REF_PATH) return ret({ ok: false, stage: "validate", error: "inputs.refImagePath must be a non-empty string when provided" });
let EXPLICIT_TAB_ID = null;
if (TAB_ID_PROVIDED) {
  const rawStr = String(RAW_TAB_ID).trim();
  const n = typeof RAW_TAB_ID === "number" ? RAW_TAB_ID : (/^\d+$/.test(rawStr) ? Number(rawStr) : NaN);
  if (!Number.isSafeInteger(n) || n <= 0) return ret({ ok: false, stage: "validate", error: "inputs.tabId must be a positive integer tab id; omit it to open a new tab" });
  EXPLICIT_TAB_ID = n;
}
// A reference-image edit WITHOUT inputs.tabId reuses the normal generation group ownership + serial confirmation flow
// below to open a fresh workbench; an explicit tabId edits that caller-owned tab directly.
// Optional same-origin workbench URL override (e.g. https://gemini.google.com/image?hl=en to force the English UI); default stays /image
const WORKBENCH_URL = (typeof inputs.workbenchUrl === "string" && inputs.workbenchUrl.trim()) ? inputs.workbenchUrl.trim() : "https://gemini.google.com/image";
if (!/^https:\/\/gemini\.google\.com(\/[^\s]*)?$/.test(WORKBENCH_URL)) return ret({ ok: false, stage: "validate", error: "inputs.workbenchUrl must be an https://gemini.google.com URL with no whitespace (e.g. https://gemini.google.com/image?hl=en)" });
// Send authorization gate: this runs BEFORE any browser call, so an unauthorized run opens no tab,
// writes no prompt into any page and sends nothing. The caller must tell the user the target,
// the prompt summary and the quota cost, and only re-run with inputs.sendConfirmed === true after
// the user explicitly confirms.
if (SEND_CONFIRMED !== true) {
  return ret({
    ok: false,
    stage: "await_send_confirm",
    error: HAS_REF
      ? "send not authorized: no reference image was uploaded and no prompt was sent; tell the user the target, the reference file, the prompt summary and the quota cost, then re-run this stage with inputs.sendConfirmed === true only after the user explicitly confirms"
      : "send not authorized: nothing was opened, typed or sent; tell the user the target, the prompt summary and the quota cost, then re-run this stage with inputs.sendConfirmed === true only after the user explicitly confirms",
    target: HAS_REF ? "https://gemini.google.com/image" : WORKBENCH_URL,
    ...(HAS_REF ? { ...(EXPLICIT_TAB_ID ? { tabId: EXPLICIT_TAB_ID } : {}), refImagePath: REF_PATH } : {}),
    promptSummary: PROMPT.slice(0, 200),
    promptLength: PROMPT.length,
    quotaNote: HAS_REF ? "one reference-image upload plus one image generation from the signed-in Google account's subscription quota" : "one image generation from the signed-in Google account's subscription quota",
    browser: BROWSER,
  });
}
const GEN_ID = (HAS_REF ? "edit_" : "") + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
const UP_TOKEN = "geu_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
const UP_LABEL = "gemini-edit-upload-" + UP_TOKEN;
// The group title is the stable, readable task name (the host's one-group-per-session contract; a random per-run
// prefix would rename the shared group on every probe). Per-run uniqueness lives only in GEN_ID / tab ownership checks.
// Auto tab_open cannot atomically guarantee a brand-new tab (another task could insert a blank tab between probe and
// tab_open), so callers must explicitly confirm serial use of this session's group before any auto tab_open.
const GROUP_HEADER_RE = /^Your MiniMax Code tab group\b.*\(groupId\s+(\d+),\s*\d+\s+tab\(s\)/;
const RESP_SEL = 'message-content, [data-message-author-role="model"], [class*="model-response"], [class*="response-container"], [class*="generated"]';
// Stable model-reply roots only (no [class*="generated"] wrapper): shared by Stage 1 submission confirmation and the
// reference-preview attribution so both never accept a bare generated wrapper or an input-area image.
const STABLE_RESP_SEL = 'message-content, [data-message-author-role="model"], [class*="model-response"], [class*="response-container"]';
const PICK_EDITOR_JS = "(() => { const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }; const all = [...document.querySelectorAll('[contenteditable=\"true\"],[role=\"textbox\"]')].filter(vis); const aria = (e) => (e.getAttribute ? (e.getAttribute('aria-label') || '') : ''); return all.find(e => /为 Gemini 输入提示|Enter a prompt for Gemini/i.test(aria(e))) || null; })()";
const AREA_SEL_JS = 'form, [role="form"], [class*="composer"], [class*="input-area"], [class*="text-input-field"], [class*="inputbox"], [class*="input-container"]';
// Single definition of a pending (unsent) attachment inside the confirmed prompt input area: any file held by any file
// input (any accept type, including PDF/documents), any image in the area (no size threshold), and file-card / attachment
// elements. Shared by the reused-tab draft check, the edit pre-upload check and the preview extra-attachment check.
const ATTACH_SEL_JS = '[data-test-id*="attachment"], [class*="attachment"], [class*="file-chip"], [class*="file-preview"], [class*="file-card"], [class*="upload-chip"], [class*="upload-file"], [class*="attached-file"]';
// Dedicated operation controls (remove / close / select / replace ...) inside or beside a card are skipped, but a clickable
// document attachment card itself is still an attachment: never exclude a whole card just because it has a button role.
const ATTACH_OP_FN_JS = `(el) => {
  const interactive = (n) => { try { return !!(typeof n.matches === 'function' && n.matches('button, [role="button"], input, select, textarea, a[href]')); } catch (e) { return false; } };
  const partsOf = (n) => {
    const out = [];
    try {
      for (const s of [((n.getAttribute && n.getAttribute('aria-label')) || ''), ((n.getAttribute && n.getAttribute('title')) || ''), (n.innerText || n.textContent || '')]) {
        const v = String(s || '').trim();
        if (v && out.indexOf(v) === -1) out.push(v);
      }
    } catch (e) {}
    return out;
  };
  if (!el || !interactive(el)) return false;
  const parts = partsOf(el);
  // An icon-only interactive control (no accessible name, no filename text — e.g. a bare attachment-select button) is an
  // operation control, not an attachment card; a clickable card carries its file name or preview content.
  if (!parts.length) return true;
  // A clickable document card can carry an operation verb too ("预览 report.pdf" / "preview report.pdf"), and its
  // subtree text can start with a nested remove/close button ("移除 report.pdf"): any label holding a file-name token
  // always belongs to an attachment card, never to an operation control. Real extensions include letter-led ones of
  // any length (pdf, docx, c, h) and digit-led archives/videos (7z, 3gp), while size/version/abbreviation tokens such
  // as 1.5MB, v2.1 and e.g. are NOT file names.
  const hasFile = (s) => /[.](?:[A-Za-z][A-Za-z0-9]{1,7}|[0-9](?:z|gp|g2)|[chmrd])(?:$|[^A-Za-z0-9])/i.test(s);
  if (parts.some(hasFile)) return false;
  // A short label led by an operation verb (or its Chinese equivalent) is an operation control: leading glyph/space
  // decoration (×, ✕, X) and descriptive suffixes (file size, version) are tolerated as long as no file name is
  // present. A glyph-only label is an icon-only operation control too.
  const joined = parts.join(' ');
  const GLYPH = '×✕✖✗✘xX';
  let cut = 0;
  while (cut < joined.length) {
    const ch = joined.charAt(cut);
    const cc = joined.charCodeAt(cut);
    if (cc === 32 || cc === 9 || cc === 10 || cc === 13 || GLYPH.indexOf(ch) !== -1) cut += 1; else break;
  }
  const lead = joined.slice(cut).trim();
  if (!lead) return true;
  return lead.length < 80 && /^(?:(?:remove|delete|close|clear|dismiss|unselect|deselect|select|choose|replace|edit|more|options|open|preview|download|view)(?:$|[^A-Za-z])|移除|删除|关闭|清除|取消|选择|替换|预览|下载|查看|更多)/i.test(lead);
}`;
const PENDING_ATTACH_FN_JS = `(area, inArea, inReply) => {
  const out = { count: 0, files: 0, imgs: 0, cards: 0 };
  const ATTACH_SEL = ${JSON.stringify(ATTACH_SEL_JS)} + '';
  try {
    for (const inp of [...document.querySelectorAll('input[type=file]')]) {
      if (!inp || inp.isConnected === false || !inArea(inp) || inReply(inp)) continue;
      const n = inp.files && typeof inp.files.length === 'number' ? inp.files.length : 0;
      if (n > 0) out.files += n;
    }
  } catch (e) {}
  try {
    for (const img of [...document.querySelectorAll('img')]) {
      if (!img || img.isConnected === false || !img.src || !inArea(img) || inReply(img)) continue;
      out.imgs += 1;
    }
  } catch (e) {}
  const isAttachMatch = (n) => { if (!n) return false; try { if (typeof n.matches === 'function' && n.matches(ATTACH_SEL)) return true; } catch (e) {} try { const cls = typeof n.getAttribute === 'function' ? (n.getAttribute('class') || '') : ''; const tid = typeof n.getAttribute === 'function' ? (n.getAttribute('data-test-id') || '') : ''; return /attachment|file-chip|file-preview|file-card|upload-chip|upload-file|attached-file/i.test(String(cls) + ' ' + String(tid)); } catch (e) { return false; } };
  const isOpControl = ${ATTACH_OP_FN_JS};
  try {
    const matches = [...document.querySelectorAll(ATTACH_SEL)].filter((el) => el && el.isConnected !== false && inArea(el) && !inReply(el));
    const cards = matches.filter((el) => !isOpControl(el));
    const isContainer = (el) => cards.some((o) => o !== el && (() => { try { return typeof el.contains === 'function' && el.contains(o); } catch (e) { return false; } })());
    for (const el of cards) {
      if (isContainer(el)) continue;
      out.cards += 1;
    }
  } catch (e) {}
  out.count = out.files + out.imgs + out.cards;
  return out;
}`;
// Reference-preview finder + attachment-set check: after first confirmation only the SAME recorded preview element (token,
// src and the confirmed input area) counts — a replaced or removed preview returns null and never falls back to another
// new image; any other new attachment image in that area is reported as an unapproved extra attachment.
const PREVIEW_FINDER_FN_JS = `() => {
  const respSel = ${JSON.stringify(RESP_SEL)};
  const preImgs = window.__preUploadImgs instanceof Set ? window.__preUploadImgs : null;
  const preSrcs = window.__preUploadSrcs instanceof Set ? window.__preUploadSrcs : null;
  const inp = window.__geminiEditUploadInput || null;
  window.__geminiPreviewAreaFound = false;
  window.__geminiExtraAttachments = 0;
  const vis = (e) => { const r = e.getBoundingClientRect(); return !!(r && r.width > 0 && r.height > 0); };
  const ed = ${PICK_EDITOR_JS};
  const AREA_SEL = ${JSON.stringify(AREA_SEL_JS)};
  const isPageRoot = (n) => !n || n.nodeType !== 1 || n === document.body || n === document.documentElement;
  const hasAreaSemantics = (n) => { if (isPageRoot(n)) return false; try { return typeof n.matches === 'function' && n.matches(AREA_SEL); } catch (e) { return false; } };
  const containsReply = (n) => { try { return !!n.querySelector(respSel); } catch (e) { return false; } };
  const enclosesBoth = (n) => { try { return !!(ed && inp && typeof n.contains === 'function' && n.contains(ed) && n.contains(inp)); } catch (e) { return false; } };
  let area = window.__geminiEditArea || null;
  const areaValid = !!(area && area.isConnected !== false && ed && inp && hasAreaSemantics(area) && enclosesBoth(area) && !containsReply(area));
  window.__geminiPreviewAreaFound = areaValid;
  if (!areaValid) area = null;
  const within = (el) => { if (!area) return false; try { if (typeof area.contains === 'function' && area.contains(el)) return true; } catch (e) {} let n = el; while (n) { if (n === area) return true; n = n.parentElement || null; } return false; };
  const inReply = (el) => { let n = el && el.parentElement ? el.parentElement : null; while (n) { if (typeof n.matches === 'function') { try { if (n.matches(respSel)) return true; } catch (e) {} } n = n.parentElement || null; } return false; };
  const okAtt = (i) => {
    // Only a real upload preview counts: the Gemini composer renders it as a blob: image (verified on the live UI);
    // an ordinary https: image that merely appears in the input area is never upload proof.
    if (!i || !i.isConnected || !i.src || !/^blob:/i.test(i.src) || (i.naturalWidth || 0) < 100) return false;
    if (preSrcs && preSrcs.has(i.src)) return false;
    if (preImgs && preImgs.has(i)) return false;
    if (inReply(i)) return false;
    return within(i);
  };
  const recorded = window.__geminiEditPreviewEl || null;
  const recSrc = window.__geminiEditPreviewSrc || null;
  const baseFileCounts = Array.isArray(window.__preUploadFileCounts) ? window.__preUploadFileCounts : [];
  const preCards = window.__preUploadAttachCards instanceof Set ? window.__preUploadAttachCards : null;
  const diffAttachments = (keepEl) => {
    let extra = 0;
    const ATTACH_SEL = ${JSON.stringify(ATTACH_SEL_JS)};
    const baseOf = (el) => { let n = 0; for (const x of baseFileCounts) { if (x && x.el === el) { n = (typeof x.n === "number" ? x.n : 0); break; } } return n; };
    const containsKeep = (el) => { try { return !!(keepEl && typeof el.contains === "function" && el.contains(keepEl)); } catch (e) { return false; } };
    const isAttachMatch = (n) => { if (!n) return false; try { if (typeof n.matches === 'function' && n.matches(ATTACH_SEL)) return true; } catch (e) {} try { const cls = typeof n.getAttribute === 'function' ? (n.getAttribute('class') || '') : ''; const tid = typeof n.getAttribute === 'function' ? (n.getAttribute('data-test-id') || '') : ''; return /attachment|file-chip|file-preview|file-card|upload-chip|upload-file|attached-file/i.test(String(cls) + ' ' + String(tid)); } catch (e) { return false; } };
    const isOpControl = ${ATTACH_OP_FN_JS};
    const nearestAttachAncestor = (n) => { let p = n && n.parentElement ? n.parentElement : null; while (p && p !== area && p !== document.body && p !== document.documentElement) { if (isAttachMatch(p)) return p; p = p.parentElement || null; } return null; };
    const keepCard = keepEl ? nearestAttachAncestor(keepEl) : null;
    // Only the confirmed preview's own attachment card is excluded: elements inside it (labels, remove buttons) are part of
    // that preview. A separate new card inside an outer matching container (or a sibling of the preview card) is NOT skipped.
    const hasPayload = (el) => { try { return !!(typeof el.querySelector === 'function' && el.querySelector('img, input[type=file]')); } catch (e) { return false; } };
    const inKeepCard = (el) => {
      if (!keepEl || !el) return false;
      if (el === keepEl || containsKeep(el)) return true;
      if (keepCard) {
        if (el === keepCard) return true;
        let inside = false;
        try { inside = !!(typeof keepCard.contains === 'function' && keepCard.contains(el)); } catch (e) {}
        if (inside) return !hasPayload(el);
        return false;
      }
      const near = nearestAttachAncestor(el);
      if (near) { try { if (typeof near.contains === 'function' && near.contains(keepEl)) return !hasPayload(el); } catch (e) {} }
      return false;
    };
    try {
      for (const fi of [...document.querySelectorAll('input[type=file]')]) {
        if (!fi || fi.isConnected === false || !within(fi) || inReply(fi)) continue;
        const n = fi.files && typeof fi.files.length === "number" ? fi.files.length : 0;
        const allowed = baseOf(fi) + (fi === inp ? 1 : 0);
        if (n > allowed) extra += n - allowed;
      }
    } catch (e) {}
    try {
      for (const img of [...document.querySelectorAll('img')]) {
        if (!img || img === keepEl || img.isConnected === false || !img.src || inReply(img) || !within(img)) continue;
        if (preSrcs && preSrcs.has(img.src)) continue;
        if (preImgs && preImgs.has(img)) continue;
        extra += 1;
      }
    } catch (e) {}
    try {
      const candidates = [...document.querySelectorAll(ATTACH_SEL)].filter((el) => el && el !== keepEl && el.isConnected !== false && !inReply(el) && within(el) && !isOpControl(el) && !(preCards && preCards.has(el)) && !inKeepCard(el));
      for (const el of candidates) {
        let dup = false;
        let n = el.parentElement || null;
        while (n && n !== area && n !== document.body && n !== document.documentElement) {
          if (candidates.indexOf(n) !== -1) { dup = true; break; }
          n = n.parentElement || null;
        }
        if (!dup) extra += 1;
      }
    } catch (e) {}
    return extra;
  };
  if (recorded) {
    let same = false;
    try {
      same = recorded.isConnected !== false && !!recorded.getAttribute && recorded.getAttribute('data-gemini-ref-preview') === ${JSON.stringify(UP_TOKEN)} && (!recSrc || recorded.src === recSrc) && okAtt(recorded);
    } catch (e) { same = false; }
    window.__geminiExtraAttachments = diffAttachments(recorded);
    return same ? recorded : null;
  }
  let found = null;
  if (area) {
    try { const cands = [...document.querySelectorAll('img')].filter(okAtt); if (cands.length === 1) found = cands[0]; } catch (e) { found = null; }
  }
  if (found) {
    try { found.setAttribute('data-gemini-ref-preview', ${JSON.stringify(UP_TOKEN)}); } catch (e) {}
    window.__geminiEditPreviewEl = found;
    window.__geminiEditPreviewSrc = found.src || null;
    window.__geminiExtraAttachments = diffAttachments(found);
  }
  return found;
}`;
const shQuoteRef = (s) => '"' + String(s).replace(/(["\\$`])/g, "\\$1") + '"';
// #11/#20 binding trust: a candidate prefix must BOTH use the host's own mcode-browser segment form (base segment or
// _2/_3 collision suffix from McpNameRegistry, never an arbitrary -suffix) AND belong to the OFFICIAL mcode-browser
// plugin entry (key = ["plugin","OFFICIAL","mcode-browser","mcode-browser"]) in the host registry mcp-runtime-names.json.
// Non-official lookalikes (or user-configured MCP servers that merely reuse the name) fail closed with zero browser calls.
const __bindRes = await resolveBrowserBinding(null);
if (!__bindRes.ok) return ret({ ...__bindRes, browser: BROWSER });
TOOL_PREFIX = __bindRes.prefix;
const REQUIRED_OPS = (HAS_REF && EXPLICIT_TAB_ID) ? ["group_status", "evaluate", "snapshot", "attach_files"] : (HAS_REF ? ["group_status", "tab_open", "goto", "evaluate", "snapshot", "attach_files"] : ["group_status", "tab_open", "goto", "evaluate"]);
const missingOps = REQUIRED_OPS.filter((op) => typeof tools[TOOL_PREFIX + op] !== "function");
if (missingOps.length) return ret({ ok: false, stage: "tool_binding", error: "the mcode-browser binding " + TOOL_PREFIX + " is missing required tools: " + missingOps.join(", "), browser: BROWSER });
const mb = (n) => (args) => tools[TOOL_PREFIX + n]({ ...(args || {}), browser: BROWSER });
function unwrap(r) {
  if (!r || r.isError) return ret({ ok: false, err: (r && r.error && r.error.message) || String((r && r.output) || "tool error") });
  let v = (r.data && typeof r.data === "object" && "result" in r.data) ? r.data.result : r.data;
  if (v === undefined || v === null || (typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 0)) v = r.output;
  for (let i = 0; i < 3 && typeof v === "string"; i++) {
    const t = v.trim();
    if (t.startsWith("\"") || t.startsWith("{") || t.startsWith("[")) { try { v = JSON.parse(t); continue; } catch (e) {} }
    break;
  }
  return v;
}
// Safe diagnostics: a tool returning undefined / null must never make JSON.stringify(...).slice throw.
const diag = (x) => { let d; try { d = typeof x === "string" ? x : JSON.stringify(x); } catch (e) { d = String(x); } if (d === undefined) d = "undefined"; return String(d).slice(0, 300); };
// Tool calls that may reject (a thrown tool error is not an isError result) are captured, so a click that may already
// have happened always becomes send_unknown instead of an uncaught exception.
const callTool = async (fn) => { try { return { caught: null, value: await fn() }; } catch (e) { return { caught: String((e && e.message) || e), value: undefined }; } };
// Group errors (probe/create) classify NEEDS_HUMAN / not-connected from BOTH a thrown call and an error receipt, while
// the public detail stays fixed and sanitized.
const classifyGroupError = (call, r) => {
  const texts = [];
  if (call && call.caught) texts.push(String(call.caught));
  if (r) { texts.push(String(r.output || "")); if (r.error && r.error.message) texts.push(String(r.error.message)); }
  const s = texts.join("\n");
  return { needsHuman: /NEEDS_HUMAN|need_human|human handoff|not connected|ENOENT|还没连上/i.test(s) };
};
// Previously kept groups (optional inputs.keptGroupIds): after this run touched the shared group (group_status/tab_open),
// re-apply the non-closing keep so probing never silently drops another task's/user's kept state — on early exits too.
const KEPT_GROUP_IDS = [];
try {
  if (Array.isArray(inputs.keptGroupIds)) for (const v of inputs.keptGroupIds) { const n = Number(v); if (Number.isSafeInteger(n) && n > 0 && !KEPT_GROUP_IDS.includes(n)) KEPT_GROUP_IDS.push(n); }
} catch (e) {}
let groupTouched = false;
const restoreKeptGroups = async () => {
  if (!groupTouched || !KEPT_GROUP_IDS.length) return null;
  if (!TOOL_PREFIX || typeof tools[TOOL_PREFIX + "group_done"] !== "function") return { restored: false, reason: "group_done_unavailable", groupIds: KEPT_GROUP_IDS.slice() };
  const failed = [];
  for (const gid of KEPT_GROUP_IDS) {
    const c = await callTool(() => tools[TOOL_PREFIX + "group_done"]({ groupId: gid, keep: true, browser: BROWSER }));
    const r = c.value;
    const txt = String((r && r.output) || "");
    if (c.caught || !r || r.isError || !(txt.includes("Kept ") && txt.includes("tab(s) in group"))) failed.push(gid);
  }
  return failed.length ? { restored: false, failedGroupIds: failed } : { restored: true, groupIds: KEPT_GROUP_IDS.slice() };
};
const retGroup = async (o) => { const keep = await restoreKeptGroups(); return ret(keep ? { ...o, keptGroupRestore: keep } : o); };
// Terminal-receipt return for Stage 1 only (it wraps retGroup); Stage 2/3 use terminalReceiptOf + their own return shapes.
const terminalRet = async (o, hit, fallbackCode) => await retGroup(terminalData(o, hit, fallbackCode));
// ONE shared input-area locator (review #21): every stage that must find the explicit prompt input area uses this same
// definition instead of maintaining a divergent copy. It walks up from the prompt editor and returns the nearest ancestor
// that has explicit input-area semantics, encloses both the editor and the upload control and holds no model reply.
const FIND_AREA_FN_JS = `(ed, respSel, AREA_SEL) => {
  const isPageRoot = (n) => !n || n.nodeType !== 1 || n === document.body || n === document.documentElement;
  const hasAreaSemantics = (n) => { if (isPageRoot(n)) return false; try { return typeof n.matches === 'function' && n.matches(AREA_SEL); } catch (e) { return false; } };
  const containsReply = (n) => { try { return !!n.querySelector(respSel); } catch (e) { return false; } };
  return (inp) => { for (let n = ed && ed.parentElement ? ed.parentElement : null; n && !isPageRoot(n); n = n.parentElement || null) { try { if (hasAreaSemantics(n) && typeof n.contains === 'function' && n.contains(ed) && n.contains(inp) && !containsReply(n)) return n; } catch (e) {} } return null; };
}`;
// Non-reference generation must send NO attachment: before the prompt is written and before either send click, the
// confirmed input area must hold zero pending attachments (any file input's file, any image, any file card). Without a
// confirmable input area the run fails closed instead of shipping an unapproved file.
const PENDING_CHECK_FN_JS = `() => {
  const ed = ${PICK_EDITOR_JS};
  const respSel = ${JSON.stringify(RESP_SEL)};
  const AREA_SEL = ${JSON.stringify(AREA_SEL_JS)};
  const findArea = (${FIND_AREA_FN_JS})(ed, respSel, AREA_SEL);
  const inReply = (el) => { let n = el && el.parentElement ? el.parentElement : null; while (n) { if (typeof n.matches === 'function') { try { if (n.matches(respSel)) return true; } catch (e) {} } n = n.parentElement || null; } return false; };
  const inputs = [...document.querySelectorAll('input[type=file]')].filter(e => (e.accept || '').includes('image/'));
  let area = null;
  for (const cand of inputs) { const a = findArea(cand); if (a) { area = a; break; } }
  if (!area) return { ok: false, code: 'area_missing', attachmentCount: 0 };
  const att = (${PENDING_ATTACH_FN_JS})(area, (x) => { try { return typeof area.contains === 'function' && area.contains(x); } catch (e) { return false; } }, inReply);
  return { ok: att.count === 0, code: att.count ? 'attachment_set' : 'clear', attachmentCount: att.count };
}`;
const RAW_EDITOR_TEXT_FN_JS = `(el) => { const tag = el && el.tagName; if (tag === 'TEXTAREA' || tag === 'INPUT') return el && el.value != null ? String(el.value) : ''; return el && el.innerText !== undefined && el.innerText !== null ? el.innerText : ((el && el.textContent) || ''); }`;
const NORM_TEXT_FN_JS = `(v) => String(v == null ? '' : v).replace(/[\\u200b\\u200c\\ufeff]/g, '').replace(/\\u00a0/g, ' ').replace(/\\r\\n/g, '\\n').replace(/\\n+/g, '\\n').trim()`;
// Unsent draft / attachment check for a reused tab before it is navigated or written into (an explicit tabId may hold the
// user's unfinished prompt): checks only, never modifies the page.
const DRAFT_CHECK_EXPR = `(() => {
  if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: true, onGemini: false, draftLen: 0, attachmentCount: 0, busy: false };
  const ed = ${PICK_EDITOR_JS};
  const busy = [...document.querySelectorAll('button')].some((b) => { const a = ((b.getAttribute && b.getAttribute('aria-label')) || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
  if (!ed) return { ok: false, onGemini: true, code: 'editor_missing', draftLen: 0, attachmentCount: 0, busy };
  const norm = ${NORM_TEXT_FN_JS};
  const raw = (${RAW_EDITOR_TEXT_FN_JS})(ed);
  const respSel = ${JSON.stringify(RESP_SEL)};
  const AREA_SEL = ${JSON.stringify(AREA_SEL_JS)};
  const inReply = (el) => { let n = el && el.parentElement ? el.parentElement : null; while (n) { if (typeof n.matches === 'function') { try { if (n.matches(respSel)) return true; } catch (e) {} } n = n.parentElement || null; } return false; };
  const inputs = [...document.querySelectorAll('input[type=file]')].filter(e => (e.accept || '').includes('image/'));
  const findArea = (${FIND_AREA_FN_JS})(ed, respSel, AREA_SEL);
  let area = null;
  for (const cand of inputs) { const a = findArea(cand); if (a) { area = a; break; } }
  // Same pending-attachment definition as the edit-mode pre-upload check (file inputs of any type + any image + file
  // cards inside the prompt input area, never the page or a reply). Without a confirmed input area -> fail closed.
  if (!area) return { ok: false, onGemini: true, code: 'area_missing', draftLen: norm(raw).length, attachmentCount: 0, busy };
  const att = (${PENDING_ATTACH_FN_JS})(area, (x) => { try { return typeof area.contains === 'function' && area.contains(x); } catch (e) { return false; } }, inReply);
  return { ok: true, onGemini: true, draftLen: norm(raw).length, attachmentCount: att.count, busy };
})()`;

// Shared strict group_status block parser (first probe, explicit-tab ownership check, auto-create and second check).
const parseGroupBlocks = (text) => {
  const blocks = [];
  let cur = null;
  for (const ln of String(text || "").split("\n")) {
    const tl = ln.match(/^\s*•\s+tabId\s+(\d+)\s*:(.*)$/);
    const h = tl ? null : ln.trim().match(GROUP_HEADER_RE);
    if (h) { cur = { groupId: Number(h[1]), tabIds: [], unownedTabIds: [] }; blocks.push(cur); continue; }
    if (!cur) continue;
    if (tl) {
      const id = Number(tl[1]);
      cur.tabIds.push(id);
      // A tab line reads: • tabId N: "title" (url) [active]. A URL the host will not reveal prints an approval marker instead of (url).
      // Take the LAST balanced parenthesised group as the URL (the title itself may contain parentheses).
      const rest = tl[2].replace(/\s*\[[^\]]*\]\s*$/, "");
      let url = null;
      if (rest.endsWith(")")) {
        let depth = 0;
        for (let i = rest.length - 1; i >= 0; i--) {
          const ch = rest[i];
          if (ch === ")") depth += 1;
          else if (ch === "(") { depth -= 1; if (depth === 0) { url = rest.slice(i + 1, rest.length - 1).trim(); break; } }
        }
      }
      if (url === null || url === "" || !/^[a-z][a-z0-9+.-]*:/i.test(url) || /^about:blank$/i.test(url)) cur.unownedTabIds.push(id);
      continue;
    }
    cur = null;
  }
  return blocks;
};
// Structured group_status data (when the host provides r.data with a positive numeric groupId and a tabs array) is
// preferred; otherwise fall back to the strict text block parser above. The raw tool text is never scanned loosely.
const structuredGroupBlocks = (r) => {
  try {
    let d = r && r.data;
    if (typeof d === "string") { try { d = JSON.parse(d); } catch (e) { d = null; } }
    if (d && typeof d === "object" && !Array.isArray(d) && d.result && typeof d.result === "object") d = d.result;
    if (!d || typeof d !== "object" || Array.isArray(d)) return null;
    const gid = d.groupId;
    const tabs = Array.isArray(d.tabs) ? d.tabs : null;
    if (!Number.isSafeInteger(gid) || gid <= 0 || !tabs) return null;
    const tabIds = [], unownedTabIds = [];
    for (const t of tabs) {
      const id = t && Number(t.tabId !== undefined ? t.tabId : t.id);
      if (!Number.isSafeInteger(id) || id <= 0) continue;
      tabIds.push(id);
      const u = t && t.url !== undefined ? t.url : (t && t.href !== undefined ? t.href : t);
      if (u && typeof u === "string" && /^about:blank$/i.test(u)) unownedTabIds.push(id);
      else if (!t || typeof t !== "object" || typeof u !== "string" || !/^[a-z][a-z0-9+.-]*:/i.test(u)) unownedTabIds.push(id);
    }
    return [{ groupId: gid, tabIds, unownedTabIds }];
  } catch (e) { return null; }
};
const groupBlocksOf = (r) => {
  const sb = structuredGroupBlocks(r);
  return sb || parseGroupBlocks(String((r && r.output) || ""));
};
const t0 = Date.now();
let tabId = EXPLICIT_TAB_ID;
let groupId = undefined;
if (HAS_REF && EXPLICIT_TAB_ID) {
  // Reference-image edit on an explicit tabId: read-only session-group ownership check. It never creates a group,
  // opens/navigates/closes a tab, or renames the group; it only confirms tabId is a member of this session's own
  // existing group block. No group, another session's tab or several blocks fails closed before any page operation.
  groupTouched = true;
  const refGsCall = await callTool(() => mb("group_status")({ task: GROUP_TASK, autoCreate: false }));
  const refGsTerm = terminalReceiptOf(refGsCall, (!refGsCall.caught && refGsCall.value && refGsCall.value.isError) ? refGsCall.value : null);
  if (refGsTerm) return await retGroup(terminalData({ tabId: EXPLICIT_TAB_ID, groupId, browser: BROWSER }, refGsTerm));
  const refGs = refGsCall.caught ? { isError: true } : refGsCall.value;
  if (!refGs || refGs.isError) {
    const cls = classifyGroupError(refGsCall, refGsCall.caught ? null : refGs);
    return await retGroup({ ok: false, stage: "group", error: "group_status ownership check failed for the explicit reference-edit tabId", detail: "group_status tool error (raw tool text withheld: it can list tab titles and URLs)", needsHuman: cls.needsHuman, tabId: EXPLICIT_TAB_ID, browser: BROWSER });
  }
  const refBlocks = groupBlocksOf(refGs);
  const refContaining = refBlocks.filter((b) => b.tabIds.includes(EXPLICIT_TAB_ID));
  if (refBlocks.length !== 1 || refContaining.length !== 1) {
    return await retGroup({ ok: false, stage: "explicit_tab_not_in_group", error: "inputs.tabId is not a member tab of this session's own group block (read-only ownership check; no tab was opened, created, navigated, uploaded, written or sent)", tabId: EXPLICIT_TAB_ID, browser: BROWSER });
  }
  groupId = refContaining[0].groupId;
} else {
// Ownership probe, asked WITHOUT creating: a group this run creates itself comes with one about:blank tab that belongs to
// this run, while a group that already existed may hold another task's or the user's blank tab. tab_open reuses the first
// unreserved blank tab in the group AND navigates it inside the same call, so ownership has to be settled before it runs.
const GROUP_PROBE_TASK = GROUP_TASK;
// The serial confirmation gate does not depend on any browser result: check it BEFORE the first group_status probe so
// an unconfirmed run never touches the shared group (probing resets meta.kept on the session's group).
if (!EXPLICIT_TAB_ID && !GROUP_SERIAL_CONFIRMED) {
  return ret({ ok: false, stage: "serial_confirm_required", error: "auto tab_open cannot atomically guarantee that a new tab is created instead of reusing a blank tab inserted by another task between the group_status probe and tab_open; nothing was created, navigated, typed or sent — confirm this session's tab group is used serially (no concurrent generation/task in this session), then re-run with inputs.serialGroupConfirmed: true, or pass a confirmed explicit inputs.tabId, or use a separate session", groupId, browser: BROWSER });
}
groupTouched = true;
const gsProbeCall = await callTool(() => mb("group_status")({ task: GROUP_PROBE_TASK, autoCreate: false }));
const gsProbe = gsProbeCall.caught ? { isError: true } : gsProbeCall.value;
if (!gsProbe || gsProbe.isError) {
  const cls = classifyGroupError(gsProbeCall, gsProbeCall.caught ? null : gsProbe);
  return await retGroup({ ok: false, stage: "group", error: "group_status failed", detail: "group_status tool error (raw tool text withheld: it can list tab titles and URLs)", needsHuman: cls.needsHuman, browser: BROWSER });
}
// No-group state is only the tool protocol's own first line ("No MiniMax Code group for this task yet. ..."); never scan
// the whole output, where a tab / page title or another group's name could contain the same words. A real group header
// ("Your MiniMax Code tab group ... groupId N") always wins.
const gsProbeLines = String(gsProbe.output || "").split("\n");
const gsProbeFirst = (gsProbeLines.map((l) => l.trim()).find((l) => l) || "");
const probeHasGroupHeader = gsProbeLines.some((l) => GROUP_HEADER_RE.test(l.trim()));
const gsProbeBlocks = groupBlocksOf(gsProbe);
const noGroupYet = !gsProbeBlocks.length && !probeHasGroupHeader && /^No MiniMax Code group for this task yet\./.test(gsProbeFirst);
// An explicit tabId can only be a member of an EXISTING group. With no group at all there is nothing to validate it against,
// and creating one here would leave a stray blank tab that later blocks default runs — refuse without creating anything.
if (noGroupYet && EXPLICIT_TAB_ID) {
  return await retGroup({ ok: false, stage: "explicit_tab_not_in_group", error: "this session has no tab group yet, so the explicit inputs.tabId cannot be a member tab of it; nothing was created, navigated or sent — omit tabId to open a new tab, or re-run after the group exists", tabId: EXPLICIT_TAB_ID, browser: BROWSER });
}
const groupCreatedByThisRun = noGroupYet;
const gsCall = groupCreatedByThisRun ? await callTool(() => mb("group_status")({ task: GROUP_PROBE_TASK, autoCreate: true })) : null;
const gs = groupCreatedByThisRun ? (gsCall.caught ? { isError: true } : gsCall.value) : gsProbe;
if (!gs || gs.isError) {
  const cls = classifyGroupError(gsCall, gsCall.caught ? null : gs);
  return await retGroup({ ok: false, stage: "group", error: "group_status failed", detail: "group_status tool error (raw tool text withheld: it can list tab titles and URLs)", needsHuman: cls.needsHuman, browser: BROWSER });
}
// Parse the group_status TEXT block by block: a block starts at a header line carrying `groupId <N>` and ends at the first
// blank or non-tab line. Never scan the whole output — it also lists the user's own tabs and other conversations' groups.
// A `• tabId N:` line is always a tab line and never a block header, even when the tab title itself contains `tab group` / `groupId <N>`.
const gsBlocks = groupBlocksOf(gs);
groupId = gsBlocks.length ? gsBlocks[0].groupId : undefined;
// After asking for autoCreate:true the reply must be a single freshly created group holding exactly one about:blank tab
// (the tab this run owns and that tab_open will reuse). Never skip the ownership check on the strength of the first
// text match alone: anything else means ownership is unclear, so stop before creating, navigating or typing anything.
if (groupCreatedByThisRun && (gsBlocks.length !== 1 || gsBlocks[0].tabIds.length !== 1 || gsBlocks[0].unownedTabIds.length !== 1)) {
  return await retGroup({ ok: false, stage: "group_create_unverified", error: "group_status(autoCreate:true) did not return one freshly created group with exactly one about:blank tab, so ownership is unclear; nothing was opened, navigated, typed or sent — re-run or pass an explicit inputs.tabId you have confirmed", groupId, tabIds: gsBlocks.length ? gsBlocks[0].tabIds : [], browser: BROWSER });
}
const preExistingTabIds = groupCreatedByThisRun ? [] : gsBlocks.reduce((acc, b) => acc.concat(b.tabIds), []);
// Only reuse caller-explicit tabId; never infer ownership from Gemini URLs, and never accept a tab outside this session's own group block
if (tabId) {
  if (gsBlocks.length !== 1 || !gsBlocks[0].tabIds.includes(tabId)) return await retGroup({ ok: false, stage: "explicit_tab_not_in_group", error: "inputs.tabId is not a member tab of this session's own group block (group_status parsed " + gsBlocks.length + " group block(s)); refusing to navigate", tabId, browser: BROWSER });
  // Reusing a tab may hold the user's unsent draft: check BEFORE goto (navigation would discard it) and never clear it.
  const dcall = await callTool(() => mb("evaluate")({ tabId, maxChars: 400, expression: DRAFT_CHECK_EXPR }));
  const dchkTerm = terminalReceiptOf(dcall, (!dcall.caught && dcall.value && dcall.value.isError) ? dcall.value : null);
  if (dchkTerm) return await retGroup(terminalData({ tabId, browser: BROWSER }, dchkTerm));
  const dchk = dcall.caught ? { err: dcall.caught } : unwrap(dcall.value);
  if (!dchk || typeof dchk !== "object" || dchk.err || dchk.ok !== true) {
    if (dchk && typeof dchk === "object" && dchk.code === "editor_missing") {
      return await retGroup({ ok: false, stage: "editor_missing", error: "the Gemini prompt box could not be located on the reused tab; nothing was navigated, written or sent — confirm the page state before reusing this tab", detail: "the prompt editor could not be located on the reused tab", tabId, browser: BROWSER });
    }
    if (dchk && typeof dchk === "object" && dchk.code === "area_missing") {
      return await retGroup({ ok: false, stage: "composer_check", error: "could not locate the reused tab's prompt input area (the prompt box and its image upload control are not inside one explicit prompt input area); nothing was navigated, written or sent — ask the user to check the page before reusing this tab", detail: "the prompt input area could not be located on the reused tab", tabId, browser: BROWSER });
    }
    return await retGroup({ ok: false, stage: "composer_check", error: "could not verify whether the reused tab holds an unsent draft; nothing was navigated, written or sent", detail: "draft check tool error or unparsable receipt (raw tool text withheld)", tabId, browser: BROWSER });
  }
  if (dchk.busy === true) {
    return await retGroup({ ok: false, stage: "tab_busy", error: "this reused tab is currently generating for another run (a stop button is visible); the tab was NOT navigated and nothing was uploaded, written or sent — wait for that run and continue it with its own tabId/genId, or retry later", tabId, browser: BROWSER });
  }
  if (dchk.draftLen > 0 || dchk.attachmentCount > 0) {
    return await retGroup({ ok: false, stage: "composer_not_empty", error: "the reused Gemini tab holds unsent draft text or attachments; the tab was NOT navigated and nothing was written or sent — ask the user to clear or keep that content first", draftLen: dchk.draftLen || 0, attachmentCount: dchk.attachmentCount || 0, tabId, browser: BROWSER });
  }
  const gCall = await callTool(() => mb("goto")({ tabId, url: WORKBENCH_URL }));
  const gTerm = terminalReceiptOf(gCall, (!gCall.caught && gCall.value && gCall.value.isError) ? gCall.value : null);
  if (gTerm) return await retGroup(terminalData({ tabId, browser: BROWSER }, gTerm));
  const g = gCall.caught ? { isError: true } : gCall.value;
  if (!g || g.isError) return await retGroup({ ok: false, stage: "reuse_goto", error: "failed to navigate explicit inputs.tabId to Gemini workbench", detail: "goto tool error (raw tool text withheld)", tabId, browser: BROWSER });
} else {
  // Settle ownership BEFORE tab_open: it reuses the first unreserved blank tab in the group and navigates it in the same call,
  // so once it has run the tab is already gone. Stop here, with nothing opened or navigated, whenever ownership is unclear.
  const unownedTabIds = groupCreatedByThisRun ? [] : (gsBlocks.length ? gsBlocks[0].unownedTabIds : null);
  if (unownedTabIds === null || unownedTabIds.length) {
    return await retGroup({ ok: false, stage: "open_blank_tab_in_group", error: unownedTabIds === null
      ? "group_status did not yield a parsable group block, so this run cannot tell which tab tab_open might reuse; nothing was opened, navigated, typed or sent — re-run, or pass an explicit inputs.tabId you have confirmed"
      : "this session's tab group already holds a blank tab (or a tab whose URL could not be read), so tab_open could hand that tab back and navigate it instead of creating a new one; nothing was opened, navigated, typed or sent — close that tab, or confirm it is free and pass it as inputs.tabId, then re-run",
      tabIds: unownedTabIds || [], groupId, browser: BROWSER });
  }
  const openedCall = await callTool(() => mb("tab_open")({ url: WORKBENCH_URL, task: GROUP_PROBE_TASK }));
  const opened = openedCall.caught ? { isError: true } : openedCall.value;
  // Prefer the structured tabId; fall back to a line that is ONLY the tool's own tab id announcement (never a loose scan of
  // the whole output/data blob, where a page title or another field could carry a decoy tabId).
  let openedTabId = null;
  try {
    const od = opened && opened.data && typeof opened.data === "object" ? opened.data : {};
    const or = od.result && typeof od.result === "object" ? od.result : {};
    const cand = [od.tabId, or.tabId].find((v) => typeof v === "number" && Number.isSafeInteger(v) && v > 0);
    if (cand) openedTabId = cand;
    if (!openedTabId) {
      const ot = String((opened && opened.output) || "");
      for (const ln of ot.split("\n")) {
        const lm = ln.match(/^\s*(?:•\s+)?(?:Created\s+|Opened\s+)?tabId\s+(\d+)\b/) || ln.match(/^\s*Created\s+tabId\s+(\d+)\b/);
        if (lm) { openedTabId = Number(lm[1]); break; }
      }
    }
  } catch (e) { openedTabId = null; }
  tabId = opened && !opened.isError ? openedTabId : null;
  if (!tabId) return await retGroup({ ok: false, stage: "open", error: "tab_open returned no usable tabId", detail: "tab_open returned no parsable tab id (raw tool text withheld)", browser: BROWSER });
  // Last-resort guard for a blank tab that appeared after the group_status snapshot: tab_open has already navigated it.
  if (preExistingTabIds.includes(tabId)) {
    return await retGroup({ ok: false, stage: "open_reused_tab", error: "tab_open handed back a tabId that was already listed in this group before the call; tab_open has already navigated that tab to the workbench address, but nothing was typed or sent — confirm the tab is free before passing it as inputs.tabId", tabId, groupId, browser: BROWSER });
  }
  // Only report a groupId verified to hold this run's tabId (never blindly gsBlocks[0] when several blocks were parsed).
  {
    const containing = gsBlocks.filter((b) => b.tabIds.includes(tabId));
    if (containing.length === 1) groupId = containing[0].groupId;
    else {
      let verifiedGid = undefined;
      try {
        const gs2Call = await callTool(() => mb("group_status")({ task: GROUP_PROBE_TASK, autoCreate: false }));
        const gs2Term = terminalReceiptOf(gs2Call, (!gs2Call.caught && gs2Call.value && gs2Call.value.isError) ? gs2Call.value : null);
        if (gs2Term) return await retGroup(terminalData({ tabId, groupId, browser: BROWSER }, gs2Term));
        const gs2 = gs2Call.caught ? { isError: true } : gs2Call.value;
        if (gs2 && !gs2.isError) {
          const gs2Blocks = groupBlocksOf(gs2);
          const uniq = [...new Set(gs2Blocks.filter((b) => b.tabIds.includes(tabId)).map((b) => b.groupId))];
          if (uniq.length === 1) verifiedGid = uniq[0];
        }
      } catch (e) { verifiedGid = undefined; }
      groupId = verifiedGid;
    }
  }
}
}
// The wait helper never swallows a tool refusal: a thrown call or an error receipt stops the run (terminal) so no
// further page operation, prompt write or baseline save happens after the refusal. Returns { ok: true } or { ok:false, hit }.
const sleepInPage = async (ms) => {
  const call = await callTool(() => mb("evaluate")({ tabId, expression: `new Promise(r => setTimeout(() => r(true), ${ms}))`, maxChars: 50 }));
  if (call.caught) return { ok: false, hit: terminalReceiptOf(call, null) };
  const r = call.value;
  if (!r || r.isError) return { ok: false, hit: terminalReceiptOf(call, r) };
  return { ok: true };
};
if (!HAS_REF || !EXPLICIT_TAB_ID) {
  const waitRes = await sleepInPage(1500);
  if (!waitRes.ok) return terminalRet({ tabId, groupId, browser: BROWSER }, waitRes.hit, "tool_error");
}

// ---- Reference-image edit (runs only when inputs.refImagePath was passed) ----
// #12: verify the reference image BEFORE upload — absolute path, NOT a symbolic link on the final component
// (os.path.islink), a regular file, and a real image Pillow can verify. Parent-directory symlinks (such as macOS /tmp)
// are allowed, resolved via os.path.realpath to rp; the verified bytes are copied through one no-follow fd into an
// exclusive 0600 snapshot inside a private 0700 per-run directory, and BOTH attach_files and receipt parsing use that
// snapshot path (refRealPath), so a parent symlink or a post-verify replacement never changes what gets uploaded.
// L2b P2-3: a missing/unreadable file exits 6 with exact token 'missing' (never misread from stderr tracebacks).
// L2b P2-10: paths (input or realpath) containing CR/LF exit 7 with bad_path so REALPATH= can never be line-truncated.
const REF_VERIFY_CODE = [
  "import os,sys,stat,site,json,io,tempfile,secrets,shutil,errno",
  "us=site.getusersitepackages(); us and os.path.isdir(us) and us not in sys.path and sys.path.append(us)",
  "def emit(o): print(json.dumps(o, ensure_ascii=True)); sys.stdout.flush()",
  "def fail(reason, code): emit({'ok': False, 'reason': reason}); sys.exit(code)",
  "p=sys.argv[1]",
  "if not os.path.isabs(p): fail('not_absolute', 2)",
  "if '\\n' in p or '\\r' in p: fail('bad_path', 7)",
  "if os.path.islink(p): fail('symlink', 3)",
  "try: st=os.stat(p)",
  "except OSError: fail('missing', 6)",
  "if not stat.S_ISREG(st.st_mode): fail('not_regular', 5)",
  "rp=os.path.realpath(p)",
  "if '\\n' in rp or '\\r' in rp: fail('bad_path', 7)",
  "flags=os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)",
  "try: fd=os.open(rp, flags)",
  "except OSError as e:",
  "    eloop=getattr(errno, 'ELOOP', -1)",
  "    fail('symlink' if getattr(e, 'errno', None) == eloop else 'missing', 3 if getattr(e, 'errno', None) == eloop else 6)",
  "try:",
  "    st2=os.fstat(fd)",
  "    if not stat.S_ISREG(st2.st_mode): fail('not_regular', 5)",
  "    try:",
  "        from PIL import Image",
  "    except Exception:",
  "        fail('no_pillow', 4)",
  "    chunks=[]",
  "    while True:",
  "        b=os.read(fd, 1048576)",
  "        if not b: break",
  "        chunks.append(b)",
  "finally:",
  "    try: os.close(fd)",
  "    except OSError: pass",
  "data=b''.join(chunks)",
  "try:",
  "    im=Image.open(io.BytesIO(data)); im.verify()",
  "except Exception:",
  "    fail('invalid_image', 1)",
  "d=None",
  "tok=''",
  "try:",
  "    d=tempfile.mkdtemp(prefix='gemini_ref_')",
  "    os.chmod(d, 0o700)",
  "    tok=secrets.token_hex(16)",
  "    mfd=os.open(os.path.join(d, '.owner.json'), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)",
  "    with os.fdopen(mfd, 'w', encoding='utf-8') as f: json.dump({'token': tok, 'pid': os.getpid()}, f)",
  "    base=os.path.basename(rp); ext=os.path.splitext(base)[1]; ext=ext if len(ext)<=10 and ext.replace('.','').isalnum() else '.img'",
  "    snap=os.path.join(d, 'ref' + ext)",
  "    sfd=os.open(snap, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)",
  "    with os.fdopen(sfd, 'wb') as f:",
  "        f.write(data); f.flush(); os.fsync(f.fileno())",
  "except Exception:",
  "    left=''",
  "    if d:",
  "        try: shutil.rmtree(d)",
  "        except Exception: pass",
  "        if os.path.exists(d): left=d",
  "    emit({'ok': False, 'reason': 'snapshot_failed', 'snapshotCleanupFailed': bool(left), 'snapshotDir': left, 'snapshotToken': tok if left else ''})",
  "    sys.exit(8)",
  "emit({'ok': True, 'reason': 'ok', 'realPath': snap, 'snapshotDir': d, 'snapshotToken': tok, 'sourceRealPath': rp})"
].join("\n");
const REF_CLEANUP_CODE = [
  "import json,os,shutil,sys,tempfile",
  "def emit(o): print(json.dumps(o, ensure_ascii=True)); sys.stdout.flush()",
  "d=sys.argv[1] if len(sys.argv)>1 else ''",
  "tok=sys.argv[2] if len(sys.argv)>2 else ''",
  "try:",
  "    if not d or not tok: emit({'ok': False, 'reason': 'missing_args'}); sys.exit(0)",
  "    rd=os.path.realpath(d)",
  "    parent=os.path.realpath(tempfile.gettempdir())",
  "    if os.path.dirname(rd)!=parent or not os.path.basename(rd).startswith('gemini_ref_'): emit({'ok': False, 'reason': 'unsafe_path'}); sys.exit(0)",
  "    if not os.path.isdir(rd): emit({'ok': True, 'removed': False, 'reason': 'already_gone'}); sys.exit(0)",
  "    marker=os.path.join(rd,'.owner.json')",
  "    if not os.path.isfile(marker): emit({'ok': False, 'reason': 'owner_missing'}); sys.exit(0)",
  "    with open(marker,encoding='utf-8') as f: own=json.load(f)",
  "    if not isinstance(own,dict) or own.get('token')!=tok: emit({'ok': False, 'reason': 'owner_mismatch'}); sys.exit(0)",
  "    shutil.rmtree(rd)",
  "    if os.path.exists(rd): emit({'ok': False, 'reason': 'incomplete'}); sys.exit(0)",
  "    emit({'ok': True, 'removed': True})",
  "except Exception:",
  "    emit({'ok': False, 'reason': 'cleanup_error'})"
].join("\n");
const parseRefVerifyJson = (out) => {
  const ls = String(out || "").split(/\r?\n/);
  for (let i = ls.length - 1; i >= 0; i--) {
    const t = ls[i].trim();
    if (t.startsWith("{") && t.endsWith("}")) { try { const o = JSON.parse(t); if (o && typeof o === "object" && !Array.isArray(o)) return o; } catch (e) {} }
  }
  return null;
};
const runRefCleanup = async (d, t) => {
  if (!d || !t) return false;
  for (const pyCmd of ["python3", "python"]) {
    const call = await callTool(() => tools.bash({ command: pyCmd + " -I -c " + shQuoteRef(REF_CLEANUP_CODE) + " " + shQuoteRef(d) + " " + shQuoteRef(t) }));
    if (call.caught) return false;
    const r = call.value;
    if (!r || r.isError) return false;
    const code = r.data && typeof r.data.exitCode === "number" ? r.data.exitCode : null;
    if (code === 127 || code === 9009 || code === 126 || code === 4) continue;
    if (code !== 0) return false;
    const parsed = parseRefVerifyJson(r.output);
    return !!(parsed && parsed.ok === true && (parsed.removed === true || (parsed.removed === false && parsed.reason === "already_gone")));
  }
  return false;
};
const verifyRefImage = async () => {
  let sawNoPillow = false;
  let carryCleanupFailed = false;
  const KNOWN = ["not_absolute", "symlink", "not_regular", "missing", "bad_path", "no_pillow", "invalid_image", "snapshot_failed", "receipt_unconfirmed"];
  const cleanupPartial = async (parsed) => {
    if (parsed && typeof parsed.snapshotDir === "string" && parsed.snapshotDir && typeof parsed.snapshotToken === "string" && parsed.snapshotToken) {
      const ok = await runRefCleanup(parsed.snapshotDir, parsed.snapshotToken);
      return { attempted: true, ok, flagged: parsed.snapshotCleanupFailed === true };
    }
    return { attempted: false, ok: false, flagged: !!(parsed && parsed.snapshotCleanupFailed === true) };
  };
  const withCleanup = (res, cp) => {
    const failed = cp.attempted ? (!cp.ok || carryCleanupFailed) : (cp.flagged || carryCleanupFailed);
    return failed ? { ...res, snapshotCleanupFailed: true } : res;
  };
  for (const pyCmd of ["python3", "python"]) {
    let call;
    try { call = { caught: null, value: await tools.bash({ command: pyCmd + " -I -c " + shQuoteRef(REF_VERIFY_CODE) + " " + shQuoteRef(REF_PATH) }) }; }
    catch (e) { call = { caught: String((e && e.message) || e), value: undefined }; }
    const r = call.value;
    const code = r && r.data && typeof r.data.exitCode === "number" ? r.data.exitCode : null;
    const parsed = parseRefVerifyJson(r && r.output);
    if (call.caught || (r && r.isError)) {
      // A refused/thrown verification call may or may not have created a snapshot: any handle in the receipt is cleaned
      // first; without a handle nothing can be confirmed, so the conservative cleanup-failed flag is kept.
      const cp = await cleanupPartial(parsed);
      return withCleanup({ ok: false, reason: "tool_refused" }, { attempted: true, ok: cp.attempted ? cp.ok : false, flagged: cp.flagged });
    }
    if (code === 0) {
      if (parsed && parsed.ok === true && typeof parsed.realPath === "string" && parsed.realPath && typeof parsed.snapshotDir === "string" && parsed.snapshotDir && typeof parsed.snapshotToken === "string" && parsed.snapshotToken) {
        return carryCleanupFailed ? { ok: true, realPath: parsed.realPath, snapshotDir: parsed.snapshotDir, snapshotToken: parsed.snapshotToken, snapshotCleanupFailed: true } : { ok: true, realPath: parsed.realPath, snapshotDir: parsed.snapshotDir, snapshotToken: parsed.snapshotToken };
      }
      const cp = await cleanupPartial(parsed);
      return withCleanup({ ok: false, reason: "snapshot_invalid" }, { attempted: true, ok: cp.attempted ? cp.ok : false, flagged: cp.flagged });
    }
    if (code === 127 || code === 9009 || code === 126 || code === 4) { // interpreter missing or lacks Pillow: try the next one
      const cp = await cleanupPartial(parsed);
      if (cp.attempted && !cp.ok) carryCleanupFailed = true;
      if (code === 4) sawNoPillow = true;
      continue;
    }
    if (code === null) {
      // Missing numeric exit code: the receipt cannot say whether a snapshot dir was created or removed. Never map it to
      // invalid_image; clean any handle first and report the receipt as unconfirmed.
      const cp = await cleanupPartial(parsed);
      return withCleanup({ ok: false, reason: "receipt_unconfirmed" }, cp);
    }
    // Any other non-zero exit: clean a partial snapshot handle when present, and carry a flagged cleanup failure up.
    const cp = await cleanupPartial(parsed);
    const reason = parsed && typeof parsed.reason === "string" && KNOWN.includes(parsed.reason) ? parsed.reason : (code === 7 ? "bad_path" : "invalid_image");
    return withCleanup({ ok: false, reason }, cp);
  }
  return carryCleanupFailed ? { ok: false, reason: sawNoPillow ? "no_pillow" : "no_interpreter", snapshotCleanupFailed: true } : { ok: false, reason: sawNoPillow ? "no_pillow" : "no_interpreter" };
};
let refRealPath = REF_PATH;
let refSnapshotDir = null;
let refSnapshotToken = null;
const cleanupRefSnapshot = async () => {
  if (!refSnapshotDir) return true;
  const d = refSnapshotDir, t = refSnapshotToken || "";
  refSnapshotDir = null; refSnapshotToken = null;
  const ok = await runRefCleanup(d, t);
  if (!ok) refCleanupFailed = true;
  return ok;
};
// Unified exit for every return from here on: the reference snapshot is released only NOW — after the page confirmed
// the preview and the submission, or on any failure/early exit — then previously kept groups are re-applied and the
// shared return (with snapshotCleanupFailed / domRestoreFailed / promptWritten) is built.
const finish = async (o) => {
  await cleanupRefSnapshot();
  const keep = await restoreKeptGroups();
  return ret(keep ? { ...o, keptGroupRestore: keep } : o);
};
if (HAS_REF) {
  // #25: a reused tab may still be generating for another run. Check BEFORE upload, prompt write or baseline
  // initialization: a busy tab is reported without touching its genId, baselines or cached image.
  const busyCall = await callTool(() => mb("evaluate")({ tabId, maxChars: 400, expression: `(() => { if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin', origin: location.origin }; const stop = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); }); return { ok: true, busy: stop, hasGenId: !!window.__geminiGenId, origin: location.origin }; })()` }));
  if (busyCall.caught || !busyCall.value || busyCall.value.isError) return await finish(terminalData({ tabId, groupId, browser: BROWSER }, terminalReceiptOf(busyCall, busyCall.caught ? null : busyCall.value), "composer_check"));
  const busy = unwrap(busyCall.value);
  if (busy && busy.code === "origin") return await finish({ ok: false, stage: "origin", error: "current tab origin is not https://gemini.google.com; nothing was uploaded or sent", origin: busy.origin, tabId, groupId, browser: BROWSER });
  if (!busy || busy.ok !== true) return await finish({ ok: false, stage: "composer_check", error: "could not check whether this tab is currently generating before a reference edit; nothing was uploaded, written or sent — verify the page first", tabId, groupId, browser: BROWSER });
  if (busy.busy === true) return await finish({ ok: false, stage: "tab_busy", error: "this tab is currently generating for another run (a stop button is visible); nothing was uploaded, written or sent and its genId, baselines and cached image were left untouched — wait for that run and continue it with its own tabId/genId (Stage 2), or retry later", tabId, groupId, browser: BROWSER });
  const refCheck = await verifyRefImage();
  if (!refCheck.ok) {
    const refErrMsg = refCheck.reason === "no_pillow"
      ? "reference image could not be verified because Pillow is not importable by python3 or python (no_pillow): install Pillow (see the README -I virtualenv fallback) and retry; nothing was uploaded, written or sent"
      : refCheck.reason === "missing"
      ? "the reference image file does not exist or is not readable (missing): check the path and its read permissions, re-confirm the file with the user, and retry; nothing was uploaded, written or sent"
      : refCheck.reason === "bad_path"
      ? "the reference image path must not contain newline characters (bad_path): rename the file or pass a newline-free absolute path, re-confirm it with the user, and retry; nothing was uploaded, written or sent"
      : refCheck.reason === "receipt_unconfirmed"
      ? "the reference image verification receipt had no numeric exit code, so the snapshot state could not be confirmed (receipt_unconfirmed): nothing was uploaded, written or sent — check the temp directory for gemini_ref_* and re-verify before retrying; do not assume the image is invalid"
      : "the reference image failed the pre-upload verification (" + refCheck.reason + "): it must be an absolute path to a regular non-symlink image file that Pillow can decode; nothing was uploaded, written or sent — re-confirm the file with the user before retrying";
    return await finish({ ok: false, stage: "ref_path", error: refErrMsg, reason: refCheck.reason, ...(refCheck.snapshotCleanupFailed ? { snapshotCleanupFailed: true, snapshotCleanupError: REF_CLEANUP_FAIL_MSG } : {}), tabId, browser: BROWSER });
  }
  refRealPath = refCheck.realPath;
  refSnapshotDir = refCheck.snapshotDir;
  refSnapshotToken = refCheck.snapshotToken;
  if (refCheck.snapshotCleanupFailed) refCleanupFailed = true;
  // Verified DOM restore: only touches elements still carrying this run's upload token on the Gemini origin, clears the
  // in-page restore handle only after a verified restore, and keeps the handle (reporting domRestoreFailed) on any
  // thrown / tool-error / mismatched result. Never re-uploads or sends because of a restore failure.
  const restoreUpload = async () => {
    const rCall = await callTool(() => mb("evaluate")({
      tabId, maxChars: 300,
      expression: `(() => {
        if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin' };
        const els = window.__tmpUploadEls;
        if (!Array.isArray(els)) return { ok: true, restored: 0, already: true };
        let n = 0;
        for (const rec of els) {
          const el = rec && rec.el;
          if (!el || el.isConnected === false) continue;
          const tok = rec.token || ${JSON.stringify(UP_TOKEN)};
          if (!el.getAttribute || el.getAttribute('data-gemini-upload-token') !== tok) return { ok: false, code: 'mismatch' };
          el.style.cssText = rec.css || '';
          if (rec.ah === null || rec.ah === undefined) el.removeAttribute('aria-hidden'); else el.setAttribute('aria-hidden', rec.ah);
          if (rec.al === null || rec.al === undefined) el.removeAttribute('aria-label'); else el.setAttribute('aria-label', rec.al);
          if (rec.hadToken === null || rec.hadToken === undefined) el.removeAttribute('data-gemini-upload-token'); else el.setAttribute('data-gemini-upload-token', rec.hadToken);
          n += 1;
        }
        window.__tmpUploadEls = null;
        return { ok: true, restored: n };
      })()`,
    }));
    if (rCall.caught) { uploadDomRestoreFailed = true; return { ok: false, code: "tool", terminal: terminalReceiptOf(rCall, null) }; }
    const r = rCall.value;
    if (!r || r.isError) { uploadDomRestoreFailed = true; return { ok: false, code: "tool", terminal: terminalReceiptOf(rCall, r) }; }
    const v = unwrap(r);
    if (!v || typeof v !== "object" || v.err || v.ok !== true) { uploadDomRestoreFailed = true; return { ok: false, code: (v && v.code) || "unverified" }; }
    return { ok: true, code: "ok", restored: v.restored || 0 };
  };
  const unCall = await callTool(() => mb("evaluate")({
    tabId, maxChars: 900,
    expression: `(() => {
      if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, originMismatch: true, origin: location.origin };
      const ed = ${PICK_EDITOR_JS};
      if (!ed) return { ok: false, code: 'editor_missing', origin: location.origin };
      const norm = ${NORM_TEXT_FN_JS};
      const rawEd = (${RAW_EDITOR_TEXT_FN_JS})(ed);
      const draftLen = norm(rawEd).length;
      const respSel = ${JSON.stringify(RESP_SEL)};
      const AREA_SEL = ${JSON.stringify(AREA_SEL_JS)};
      const findArea = (${FIND_AREA_FN_JS})(ed, respSel, AREA_SEL);
      const inputs = [...document.querySelectorAll('input[type=file]')].filter(e => (e.accept || '').includes('image/'));
      let inp = null, area = null;
      for (const cand of inputs) { const a = findArea(cand); if (a) { inp = cand; area = a; break; } }
      // The upload control must belong to an explicit prompt input area that also contains the prompt box, and the
      // area must be confirmed BEFORE anything is attached; an editor-less or out-of-area control stops with zero upload.
      if (inputs.length && !inp) return { ok: false, code: 'upload_area', origin: location.origin };
      if (!inp) return { ok: false, code: 'no_image_input', origin: location.origin };
      const inReply = (el) => { let n = el && el.parentElement ? el.parentElement : null; while (n) { if (typeof n.matches === 'function') { try { if (n.matches(respSel)) return true; } catch (e) {} } n = n.parentElement || null; } return false; };
      const inArea = (el) => { try { return typeof area.contains === 'function' && area.contains(el); } catch (e) { return false; } };
      const pendingAtt = (${PENDING_ATTACH_FN_JS})(area, inArea, inReply);
      if (draftLen > 0 || pendingAtt.count > 0) return { ok: false, code: 'composer_not_empty', origin: location.origin, draftLen, attachmentCount: pendingAtt.count };
      const imgs = [...document.querySelectorAll('img')];
      window.__preUploadSrcs = new Set(imgs.map(i => i.src));
      window.__preUploadImgs = new Set(imgs);
      window.__preUploadFileCounts = [...document.querySelectorAll('input[type=file]')].map(el => ({ el, n: (el.files && typeof el.files.length === 'number') ? el.files.length : 0 }));
      window.__preUploadAttachCards = new Set([...document.querySelectorAll(${JSON.stringify(ATTACH_SEL_JS)})].filter(el => el && el.isConnected !== false && inArea(el) && !inReply(el)));
      window.__geminiEditUploadInput = inp;
      window.__geminiEditArea = area;
      window.__geminiEditPreviewEl = null;
      window.__geminiEditPreviewSrc = null;
      const wrap = inp.closest('.hidden-uploader') || inp.parentElement;
      window.__tmpUploadEls = [inp, wrap].filter(Boolean).map(el => ({ el, css: el.style.cssText || '', ah: el.getAttribute('aria-hidden'), al: el.getAttribute('aria-label'), token: ${JSON.stringify(UP_TOKEN)}, hadToken: el.getAttribute('data-gemini-upload-token') }));
      inp.setAttribute('data-gemini-upload-token', ${JSON.stringify(UP_TOKEN)});
      inp.setAttribute('aria-label', ${JSON.stringify(UP_LABEL)});
      if (wrap) {
        wrap.setAttribute('data-gemini-upload-token', ${JSON.stringify(UP_TOKEN)});
        wrap.removeAttribute('aria-hidden');
        wrap.style.cssText = 'display:block !important; visibility:visible !important; opacity:1 !important; width:220px !important; height:44px !important; position:fixed !important; left:12px !important; top:12px !important; z-index:2147483647 !important;';
      }
      inp.style.cssText = 'display:block !important; visibility:visible !important; opacity:1 !important; width:200px !important; height:36px !important; position:relative !important; z-index:2147483647 !important;';
      return { ok: true, origin: location.origin };
    })()`,
  }));
  const unTerm = terminalReceiptOf(unCall, (!unCall.caught && unCall.value && unCall.value.isError) ? unCall.value : null);
  if (unTerm) return await finish(terminalData({ tabId, groupId, browser: BROWSER }, unTerm, "unhide"));
  const un = unCall.caught ? { err: unCall.caught } : unwrap(unCall.value);
  if (!un || un.ok !== true) {
    if (!un || !un.originMismatch) {
      const preRestore = await restoreUpload();
      if (preRestore && preRestore.terminal) return await finish(terminalData({ tabId, groupId, browser: BROWSER }, preRestore.terminal, "unhide"));
    }
    const code = un && un.code;
    const stage = (un && un.originMismatch) ? "origin" : (code === "editor_missing" ? "editor_missing" : (code === "upload_area" ? "upload_area" : (code === "composer_not_empty" ? "composer_not_empty" : "unhide")));
    const errText = (un && un.originMismatch) ? "current tab origin is not https://gemini.google.com; nothing was uploaded or sent"
      : code === "editor_missing" ? "the Gemini prompt box (aria-label 为 Gemini 输入提示 / Enter a prompt for Gemini) was not found; refusing to upload or write into an arbitrary place"
      : code === "upload_area" ? "the image upload control does not sit in a confirmable prompt input area together with the prompt box (an explicit form/composer/input-area container that is not body/html and holds no reply); nothing was uploaded or sent"
      : code === "composer_not_empty" ? "the target prompt input area already holds an unsent draft or attachments; nothing was uploaded, written or sent — ask the user to clear or keep that content first"
      : (un && un.err) ? "the upload preparation expression failed; nothing was uploaded or sent"
      : (code === "no_image_input" ? "no image file upload control was found in the prompt input area; nothing was uploaded or sent" : "upload preparation failed; nothing was uploaded or sent");
    return await finish({ ok: false, stage, error: errText, origin: un && un.origin, tabId, browser: BROWSER, ...(code === "composer_not_empty" ? { draftLen: un.draftLen || 0, attachmentCount: un.attachmentCount || 0 } : {}) });
  }
  // Official attach receipt line structure (mcode-browser bridge and MCP server both print):
  //   Attached N file(s) to <ref>:   <- header line, matched exactly against this run's fileRef and N == 1
  //   - <full path>                  <- DATA lines; only an exact match of this run's uploaded snapshot path (refRealPath) counts
  //   <status / warning lines>       <- only these lines may carry a protocol flag such as "unconfirmed"
  // Page metadata lines (URL / Title etc.) are data, never protocol warnings: drop them and mask any remaining URL so a
  // page title containing "unconfirmed" or a URL with query/fragment can neither flip the classification nor leak back.
  const PAGE_DATA_LINE_RE = /^\s*(?:URL|Title|Page URL|Page title|Location|Address|地址|标题)\s*[:：]/i;
  const pageSanitizedLines = (text) => String(text == null ? "" : text)
    .split(/\r?\n/)
    .filter((l) => !PAGE_DATA_LINE_RE.test(l))
    .map((l) => l.replace(/https?:\/\/\S+/gi, "<url>"));
  const parseAttachReceipt = (text, ref, filePath) => {
    const lines = pageSanitizedLines(text);
    let head = null;
    let i = 0;
    for (; i < lines.length; i++) {
      const m = lines[i].match(/^Attached (\d+) file\(s\) to (\S+):\s*$/);
      if (m) { head = { count: Number(m[1]), ref: m[2] }; i += 1; break; }
    }
    if (!head) return ret({ ok: false, reason: "no_header", head: null, paths: [], statusLines: [] });
    const paths = [];
    for (; i < lines.length; i++) {
      if (/^- /.test(lines[i])) { paths.push(lines[i].slice(2)); continue; }
      if (lines[i].trim() === "") continue;
      break;
    }
    const statusLines = [];
    for (; i < lines.length; i++) { if (lines[i].trim() !== "") statusLines.push(lines[i]); }
    const statusText = statusLines.join("\n");
    const flagged = /unconfirmed/i.test(statusText) || /Page navigated while committing/i.test(statusText);
    const headOk = head.count === 1 && head.ref === ref;
    const pathListed = paths.length === 1 && paths[0] === filePath;
    return ret({ ok: headOk && pathListed && !flagged, reason: !headOk ? "header_mismatch" : (!pathListed ? "path_mismatch" : (flagged ? "unconfirmed" : "ok")), head, paths, statusLines });
  };
  // Protocol text for the refusal/unknown classifiers: receipt DATA lines ("- <path>"), the literal path and page
  // metadata lines (URL/Title) are data, never protocol flags, so a file named "unconfirmed.png", "not found.png" or
  // "closed.png" — or a page title containing those words — can never be classified as a protocol state.
  const attachProtocolText = (text) => pageSanitizedLines(text)
    .filter((l) => !/^- /.test(l))
    .map((l) => { const a = l.split(REF_PATH).join("<path>"); return refRealPath !== REF_PATH ? a.split(refRealPath).join("<path>") : a; })
    .join("\n");
  const ATTACH_UNKNOWN_RE = /unconfirmed|timed?\s*out|timeout|abort|cancel|disconnect|not connected|closed|navigat|blocked|interrupt|socket|econn|target closed|detached|no receipt|missing receipt/i;
  const ATTACH_REFUSAL_RE = /not an <input|has no associated file input|requires at least one file path|accepts at most|requires absolute local file paths|local file not found|not a regular file|exceeds 64 MiB|exceeds 128 MiB|unknown ref|no element|not found|cannot find|invalid ref|refused|denied|permission|not a file input|is disabled/i;
  // Official stale-ref receipt: "Ref <ref> is stale or unknown (the page changed). Call snapshot again."
  const ATTACH_INVALIDATED_RE = /Ref\s+\S+\s+is stale or unknown \(the page changed\)\.\s*Call snapshot again\./i;
  const isDefiniteAttachRefusal = (t) => { const s = attachProtocolText(t); if (!s.trim()) return false; if (ATTACH_INVALIDATED_RE.test(s)) return true; if (ATTACH_UNKNOWN_RE.test(s)) return false; return ATTACH_REFUSAL_RE.test(s); };
  // Only fixed reason codes are ever returned; the raw tool text (which may carry the full page URL/title) never is.
  const refusalReason = (t) => {
    const x = attachProtocolText(t);
    if (ATTACH_INVALIDATED_RE.test(x)) return "file_input_rejected";
    if (/not a regular file|local file not found/i.test(x)) return "file_path_rejected";
    if (/exceeds \d+ MiB/i.test(x)) return "file_too_large";
    if (/not an <input|not a file input|has no associated file input|is disabled|not found|no element|invalid ref|unknown ref|cannot find/i.test(x)) return "file_input_rejected";
    if (/requires at least one file path|accepts at most|requires absolute local file paths/i.test(x)) return "arguments_rejected";
    if (/refused|denied|permission/i.test(x)) return "permission_refused";
    return "refused";
  };
  const unknownReason = (t) => {
    const x = attachProtocolText(t);
    if (/unconfirmed/i.test(x)) return "receipt_unconfirmed";
    if (/timed?\s*out|timeout|abort|cancel|interrupt|blocked/i.test(x)) return "interrupted";
    if (/disconnect|not connected|closed|navigat|socket|econn|detached|target closed/i.test(x)) return "disconnected";
    if (/no receipt|missing receipt/i.test(x)) return "no_receipt";
    return "unknown";
  };
  let attachState = "refused", attachErr = "", attachStage = "attach", attachReason = "unknown";
  let uploadTerminal = null;
  try {
    const snapCall = await callTool(() => mb("snapshot")({ tabId, filter: "interactive", maxChars: 25000 }));
    const snapTerm = terminalReceiptOf(snapCall, (!snapCall.caught && snapCall.value && snapCall.value.isError) ? snapCall.value : null);
    if (snapTerm) uploadTerminal = snapTerm;
    const snap = snapCall.caught ? { isError: true } : snapCall.value;
    // Match only the uniquely tagged file input by its per-run aria-label, never an arbitrary file input
    const fileLine = snapTerm ? null : String((snap && snap.output) || "").split("\n").find((l) => /\[(e\d+)\]\s+file\b/.test(l) && l.includes(UP_LABEL));
    const fileRef = fileLine ? (fileLine.match(/^\[(e\d+)\]/) || [])[1] : null;
    if (!fileRef) {
      attachStage = "pre_attach_check";
      attachErr = "tagged file input ref not found in snapshot; refusing to attach to an untagged file input";
    } else {
      // Re-check origin and tagged image file input immediately before attach_files
      const preAttachCall = await callTool(() => mb("evaluate")({
        tabId, maxChars: 600,
        expression: `(() => {
          const onGemini = location.protocol === 'https:' && location.hostname === 'gemini.google.com';
          const inp = document.querySelector('input[data-gemini-upload-token="' + ${JSON.stringify(UP_TOKEN)} + '"]');
          const box = inp ? inp.getBoundingClientRect() : null;
          const ed = ${PICK_EDITOR_JS};
          const area = window.__geminiEditArea || null;
          const respSel = ${JSON.stringify(RESP_SEL)};
          const AREA_SEL = ${JSON.stringify(AREA_SEL_JS)};
          const isPageRoot = (n) => !n || n.nodeType !== 1 || n === document.body || n === document.documentElement;
          const hasAreaSemantics = (n) => { if (isPageRoot(n)) return false; try { return typeof n.matches === 'function' && n.matches(AREA_SEL); } catch (e) { return false; } };
          const containsReply = (n) => { try { return !!n.querySelector(respSel); } catch (e) { return false; } };
          const areaOk = !!(ed && inp && area && area.isConnected !== false && hasAreaSemantics(area) && typeof area.contains === 'function' && area.contains(ed) && area.contains(inp) && !containsReply(area));
          return { ok: onGemini && !!inp && inp.isConnected && (inp.getAttribute('type') || '').toLowerCase() === 'file' && !!box && box.width > 0 && box.height > 0 && areaOk, origin: location.origin, hasTaggedInput: !!inp, onGemini, areaOk };
        })()`,
      }));
      const preAttachTerm = terminalReceiptOf(preAttachCall, (!preAttachCall.caught && preAttachCall.value && preAttachCall.value.isError) ? preAttachCall.value : null);
      if (preAttachTerm) {
        uploadTerminal = preAttachTerm;
        attachStage = "pre_attach_check";
        attachErr = "pre-attach check received a terminal browser refusal; upload aborted";
      } else {
      const preAttach = preAttachCall.caught ? { err: preAttachCall.caught } : unwrap(preAttachCall.value);
      if (!preAttach || preAttach.ok !== true) {
        attachStage = "pre_attach_check";
        attachErr = "pre-attach check failed (expected https://gemini.google.com, a visible tagged image file input and the previously confirmed prompt input area still enclosing both the prompt box and that control); upload aborted";
      } else {
        const atCall = await callTool(() => mb("attach_files")({ tabId, ref: fileRef, paths: [refRealPath] }));
        const atTerm = terminalReceiptOf(atCall, (!atCall.caught && atCall.value && atCall.value.isError) ? atCall.value : null);
        if (atTerm) uploadTerminal = atTerm;
        const at = atCall.caught ? null : atCall.value;
        const atOut = String((at && at.output) || "");
        const atErrText = String((at && at.error && at.error.message) || atOut || "");
        if (atCall.caught) {
          attachState = "unknown";
          attachReason = "tool_threw";
        } else if (at && !at.isError) {
          // Only a confirmed receipt is positive: a non-error receipt that does not match this run is UNKNOWN, never a
          // definite refusal (refusal wording is only trusted on the isError branch), so a status line can never
          // downgrade a possibly-attached file into "not uploaded".
          const rc = parseAttachReceipt(atOut, fileRef, refRealPath);
          if (rc.ok) { attachState = "attached"; attachReason = "ok"; }
          else { attachState = "unknown"; attachReason = rc.reason || "unknown_receipt"; }
        } else if (isDefiniteAttachRefusal(atErrText)) {
          attachState = "refused";
          attachReason = refusalReason(atErrText);
        } else {
          attachState = "unknown";
          attachReason = unknownReason(atErrText);
        }
      }
      }
    }
  } catch (e) {
    attachState = "unknown";
    attachReason = "tool_threw";
  } finally {
    if (uploadTerminal) {
      uploadDomRestoreFailed = true;
    } else {
      const rr = await restoreUpload();
      if (rr && rr.terminal) uploadTerminal = rr.terminal;
    }
  }
  if (uploadTerminal) {
    referenceAttached = attachState === "attached";
    const td = terminalData({ tabId, groupId, browser: BROWSER, attachOutcome: attachState }, uploadTerminal, attachStage === "pre_attach_check" ? "pre_attach_check" : "attach");
    return await finish({ ...td, error: "a browser tool call was refused or returned a terminal error during reference upload/restore; stopping without any further page operation" + (referenceAttached ? " (the reference image IS attached and its confirmed receipt is preserved)" : " (no confirmed reference upload)") + (promptWritten ? "" : "; the prompt was not written and nothing was sent") + (uploadDomRestoreFailed ? "; the temporary upload control may still be visible (domRestoreFailed)" : "") + " (raw tool text withheld)" });
  }
  if (attachState === "refused") return await finish({ ok: false, stage: attachStage, error: (attachStage === "pre_attach_check" ? "pre-attach check failed" : "attach_files refused the reference image (" + attachReason + ")") + ": the reference image was NOT uploaded and nothing was written or sent", reason: attachReason, tabId, browser: BROWSER });
  if (attachState !== "attached") return await finish({ ok: false, stage: "attach_unknown", error: "attach_files returned no confirmed receipt for the reference image (timeout, disconnect, navigation, cancellation, blocked or missing/unconfirmed receipt): the upload outcome is UNKNOWN; nothing was written or sent — snapshot the tab and verify whether the reference image is attached before deciding anything (never assume it was not uploaded)", reason: attachReason, tabId, browser: BROWSER });
  // From here on the reference image IS attached with a confirmed receipt (Attached 1 file(s) to <ref> listing this
  // run's complete refImagePath, with no warning line). Every later result carries referenceAttached: true.
  referenceAttached = true;
  // Upload proof: the attach counts only when a new blob: image element of at least 100px appears inside the prompt
  // box's explicit input area (never body/html/page root) and outside every model-reply container. A historical reply or
  // user-message image that lazy-loads never passes; an unconfirmed input area stops immediately with stage preview_area.
  const thumbCall = await callTool(() => mb("evaluate")({
    tabId, maxChars: 300,
    expression: `new Promise((res) => { const t0 = Date.now(); const findPreview = ${PREVIEW_FINDER_FN_JS}; const step = () => { const t = findPreview(); if (window.__geminiPreviewAreaFound === false) { res({ ok: false, code: "no_input_area" }); return true; } if (t) { window.__geminiEditThumb = t; res({ ok: true, code: "preview" }); return true; } if (Date.now() - t0 > 15000) { res({ ok: false, code: "no_preview" }); return true; } return false; }; if (step()) return; const iv = setInterval(() => { if (step()) clearInterval(iv); }, 400); })`,
  }));
  const thumbTerm = terminalReceiptOf(thumbCall, (!thumbCall.caught && thumbCall.value && thumbCall.value.isError) ? thumbCall.value : null);
  if (thumbTerm) return await finish(terminalData({ tabId, groupId, browser: BROWSER }, thumbTerm));
  const thumb = thumbCall.caught ? { err: thumbCall.caught } : unwrap(thumbCall.value);
  if (!thumb || thumb.ok !== true) {
    const areaMissing = !!(thumb && thumb.code === "no_input_area");
    return await finish({ ok: false, stage: areaMissing ? "preview_area" : "thumb", error: areaMissing ? "cannot confirm which container is the prompt box's input area: the common ancestor of the prompt editor and the upload control must itself be an explicit input-area container (form, composer, input-area or text-input-field) and never body/html/the page root; the reference image was confirmed attached but nothing was written or sent — snapshot the tab before any re-run" : "no new reference preview appeared in the prompt box's input area within 15s (only a new blob: image element of at least 100px inside that explicit input area and outside every model-reply container — checked along the parent chain with the full reply selector — counts; a historical reply or user-message image that lazy-loads never does); the reference image was confirmed attached but nothing was written or sent — snapshot the tab before any re-run", tabId, browser: BROWSER });
  }
  previewOk = true;
}
// Strict prompt editor locator (single definition shared by the preview finder and every prompt read/write expression below).
// Single prompt read-back definition, re-executed (never cached) inside the write, prepare, send and recheck expressions.
const READ_PROMPT_EXPR = `(() => {
  const norm = ${NORM_TEXT_FN_JS};
  const el = ${PICK_EDITOR_JS};
  const raw = (${RAW_EDITOR_TEXT_FN_JS})(el);
  return { ok: !!el && norm(raw) === norm(${JSON.stringify(PROMPT)}), found: !!el, actualLen: norm(raw).length, expectedLen: norm(${JSON.stringify(PROMPT)}).length };
})()`;
// Origin check + editor selection + text write + read-back inside ONE page expression, so a navigation between check and write cannot leak the prompt.
const WRITE_PROMPT_EXPR = `(() => {
  if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin', origin: location.origin };
  const el = ${PICK_EDITOR_JS};
  if (!el) return { ok: false, code: 'editor_missing', origin: location.origin };
  const norm0 = ${NORM_TEXT_FN_JS};
  const raw0 = (${RAW_EDITOR_TEXT_FN_JS})(el);
  if (norm0(raw0).length > 0) return { ok: false, code: 'composer_not_empty', draftLen: norm0(raw0).length, origin: location.origin };
  // Normal (non-reference) generation ships no attachment: refuse to write while any unapproved attachment is pending.
  if (!${HAS_REF}) { const pc = (${PENDING_CHECK_FN_JS})(); if (!pc.ok) return { ok: false, code: pc.code, attachmentCount: pc.attachmentCount || 0, origin: location.origin }; }
  const want = ${JSON.stringify(PROMPT)};
  let wrote = false;
  try { el.focus(); } catch (e) {}
  try { document.execCommand('selectAll', false, null); } catch (e) {}
  try { wrote = document.execCommand('insertText', false, want) === true; } catch (e) { wrote = false; }
  if ((${READ_PROMPT_EXPR}).ok !== true) {
    try {
      if (el.tagName === 'TEXTAREA' || el.tagName === 'INPUT') {
        const proto = el.tagName === 'TEXTAREA' ? (typeof HTMLTextAreaElement !== 'undefined' ? HTMLTextAreaElement.prototype : null) : (typeof HTMLInputElement !== 'undefined' ? HTMLInputElement.prototype : null);
        const desc = proto ? Object.getOwnPropertyDescriptor(proto, 'value') : null;
        if (desc && desc.set) desc.set.call(el, want); else el.value = want;
      } else {
        el.textContent = want;
      }
      if (typeof Event === 'function') { el.dispatchEvent(new Event('input', { bubbles: true })); el.dispatchEvent(new Event('change', { bubbles: true })); }
    } catch (e) {}
  }
  const ok = (${READ_PROMPT_EXPR}).ok === true;
  return { ok, wrote, code: ok ? 'written' : 'readback_mismatch', origin: location.origin };
})()`;
// Single reusable baseline initializer (images + reply containers + genId) shared by PREPARE and the recovery save.
const BASELINE_INIT_JS = `
  const imgs = [...document.querySelectorAll('img')];
  const respSel = ${JSON.stringify(RESP_SEL)};
  window.__geminiBaseResponses = new Set([...document.querySelectorAll(respSel)]);
  // Seed the pre-click reply-root baseline from the pre-send state: a run that never reaches its click (type abort + manual
  // send) keeps this seed so Stage 2 can still find the manually requested reply; both click paths overwrite it right
  // before clicking, so a reply that existed at click time is always excluded.
  window.__geminiPreClickStable = new Set([...document.querySelectorAll(${JSON.stringify(STABLE_RESP_SEL)})]);
  window.__preSetupSrcs = new Set(imgs.map(i => i.src));
  window.__geminiBaseSrcs = new Set(imgs.map(i => i.src));
  window.__geminiBaseImgs = new Set(imgs);
  window.__geminiCoverPng = null;
  window.__geminiCoverGenId = null;
  window.__geminiGenId = ${JSON.stringify(GEN_ID)};`;
const saveBaseline = async () => {
  const call = await callTool(() => mb("evaluate")({
    tabId, maxChars: 1400,
    expression: `(() => {
      if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin', origin: location.origin };
      ${BASELINE_INIT_JS}
      return { ok: window.__geminiBaseSrcs instanceof Set && window.__geminiBaseResponses instanceof Set && window.__geminiGenId === ${JSON.stringify(GEN_ID)}, count: window.__geminiBaseSrcs.size, responses: window.__geminiBaseResponses.size, genId: window.__geminiGenId, origin: location.origin };
    })()`,
  }));
  if (call.caught) return { ok: false, code: "tool", origin: undefined, terminal: terminalReceiptOf(call, null) };
  const r = call.value;
  if (r && r.isError) return { ok: false, code: "tool", origin: undefined, terminal: terminalReceiptOf(call, r) };
  const v = unwrap(r);
  if (r && !r.isError && v && typeof v === "object" && v.code === "origin") return { ok: false, code: "origin", origin: v.origin };
  const ok = !!(r && !r.isError && v && v.ok === true && v.genId === GEN_ID && typeof v.responses === "number");
  return { ok, code: ok ? "ok" : (r && r.isError ? "tool" : "unverified"), origin: v && v.origin };
};
// Narrow the manual-send window: when Stage 1 aborts at the type stage without clicking, refresh the pre-click reply
// baseline now so replies that already existed at the abort are excluded from Stage 2; a later manual send still works.
const refreshPreClickStable = async () => {
  const call = await callTool(() => mb("evaluate")({ tabId, maxChars: 200, expression: `(() => { const stableSel = ${JSON.stringify(STABLE_RESP_SEL)}; try { window.__geminiPreClickStable = new Set([...document.querySelectorAll(stableSel)]); } catch (e) { return { ok: false }; } return { ok: true }; })()` }));
  const term = terminalReceiptOf(call, (!call.caught && call.value && call.value.isError) ? call.value : null);
  if (term) return { ok: false, terminal: term };
  if (call.caught) return { ok: false };
  const r = call.value;
  if (!r || r.isError) return { ok: false };
  const v = unwrap(r);
  return { ok: !!(v && v.ok === true) };
};
const originStage = () => (referenceAttached ? "origin_after_attach" : "origin");
const originMsg = (where) => referenceAttached
  ? "tab left https://gemini.google.com AFTER the reference image was attached and before " + where + ": the file is in the page (remote upload state unknown) and the prompt was NOT sent"
  : "tab left https://gemini.google.com before " + where + "; nothing was sent";
const wrCall = await callTool(() => mb("evaluate")({ tabId, maxChars: 1200, expression: WRITE_PROMPT_EXPR }));
const wrTerm = terminalReceiptOf(wrCall, (!wrCall.caught && wrCall.value && wrCall.value.isError) ? wrCall.value : null);
// A terminal refusal while writing stops here: nothing further is written and no baseline is saved on its behalf.
if (wrTerm) return await finish(terminalData({ tabId, groupId, browser: BROWSER }, wrTerm));
const wr = wrCall.caught ? { err: wrCall.caught } : unwrap(wrCall.value);
if (!wr || typeof wr !== "object" || wr.err || wr.ok !== true) {
  if (wr && wr.code === "origin") return await finish({ ok: false, stage: originStage(), error: originMsg("prompt input"), origin: wr.origin, tabId, browser: BROWSER });
  if (wr && wr.code === "editor_missing") return await finish({ ok: false, stage: "editor_missing", error: "the Gemini prompt box (aria-label 为 Gemini 输入提示 / Enter a prompt for Gemini) was not found; refusing to write into an arbitrary text box", origin: wr.origin, tabId, browser: BROWSER });
  if (wr && wr.code === "composer_not_empty") return await finish({ ok: false, stage: "composer_not_empty", error: "the prompt editor already holds unsent draft text; nothing was written or sent — ask the user to clear or keep it first", draftLen: wr.draftLen || 0, origin: wr.origin, tabId, browser: BROWSER });
  if (wr && wr.code === "attachment_set") return await finish({ ok: false, stage: "attachment_set", error: "the prompt input area already holds an unapproved attachment (a file held by a file input, an image or a file card); nothing was written or sent — ask the user to clear or explicitly confirm that attachment first", attachmentCount: wr.attachmentCount || 0, tabId, browser: BROWSER });
  if (wr && wr.code === "area_missing") return await finish({ ok: false, stage: "composer_check", error: "could not locate the prompt input area (the prompt box and its image upload control are not inside one explicit prompt input area); nothing was written or sent", tabId, browser: BROWSER });
  const base = await saveBaseline();
  if (base && base.terminal) return await finish(terminalData({ tabId, groupId, browser: BROWSER }, base.terminal));
  if (base && base.code === "origin") return await finish({ ok: false, stage: originStage(), error: originMsg("saving the stage-2 baseline"), origin: base.origin, tabId, browser: BROWSER });
  const baselineReady = !!(base && base.ok === true && !base.terminal);
  let refreshRes = { ok: true };
  if (baselineReady) refreshRes = await refreshPreClickStable();
  if (refreshRes && refreshRes.terminal) return await finish(terminalData({ tabId, groupId, genId: GEN_ID, baselineReady: false, browser: BROWSER }, refreshRes.terminal, "type"));
  const baseMsg = (wr && wr.err)
    ? (HAS_REF ? "edit prompt write expression failed (nothing was sent)" : "prompt write expression failed (nothing was sent)")
    : (HAS_REF ? "edit prompt input read-back mismatch after in-page write (reference image may already be attached; do not re-run blindly); refusing to click send" : "prompt input read-back mismatch after in-page write; refusing to click send");
  return await finish({ ok: false, stage: "type", baselineReady, error: baselineReady ? baseMsg + " (stage-2 baseline pre-saved and verified; after manual send run stage 2 then stage 3 with genId)" : baseMsg + " (stage-2 baseline pre-save FAILED; do not assume stage 2 can run yet — check page/connection and existing images first)", genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: (wr && typeof wr === "object") ? { code: wr.code || null, wrote: !!wr.wrote, toolError: !!wr.err } : null });
}
promptWritten = true;
// Prepare: save the pre-send baseline + genId, pick the aspect ratio, re-read the prompt. No send happens here.
const PREPARE_EXPR = `(async () => {
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin', origin: location.origin };
  const hasRef = ${HAS_REF};
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const want = ${JSON.stringify(ASPECT)};
  ${BASELINE_INIT_JS}
  let ratioOk = false;
  if (hasRef) {
    // Edit mode keeps the session's current ratio; write the wanted ratio in the edit prompt if needed.
    await sleep(300);
  } else {
    const findBtn = (pred) => [...document.querySelectorAll('button, [role=button]')].find(b => vis(b) && pred(b));
    const label = (b) => ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '') + ' ' + (b.textContent || '')).trim();
    const aspectBtn = findBtn(b => /宽高比|aspect/i.test(label(b)));
    const matchesWant = (e) => { const t = (e.getAttribute('aria-label') || e.innerText || e.textContent || '').trim(); return t.startsWith(want) && (t.length === want.length || !/[0-9:]/.test(t[want.length])); };
    let ratioMenus = [];
    const visibleRatioMenus = () => [...document.querySelectorAll('[role="menu"], [role="listbox"]')].filter(vis);
    const linkedToAspectBtn = (m) => {
      try {
        const ctrl = (aspectBtn && aspectBtn.getAttribute) ? String(aspectBtn.getAttribute('aria-controls') || '') : '';
        const mid = (m && m.getAttribute) ? String(m.getAttribute('id') || m.id || '') : '';
        if (ctrl) {
          if (mid && ctrl === mid) return true;
          if (typeof document.getElementById === 'function') return document.getElementById(ctrl) === m;
          return false;
        }
        const aid = (aspectBtn && aspectBtn.getAttribute) ? String(aspectBtn.getAttribute('id') || aspectBtn.id || '') : '';
        const lbl = (m && m.getAttribute) ? String(m.getAttribute('aria-labelledby') || '') : '';
        if (aid && lbl && lbl.split(' ').indexOf(aid) !== -1) return true;
        if (aspectBtn && typeof aspectBtn.contains === 'function' && aspectBtn.contains(m)) return true;
        if (m && typeof m.contains === 'function' && m.contains(aspectBtn)) return true;
        const ap = aspectBtn && aspectBtn.parentElement ? aspectBtn.parentElement : null;
        let p = m && m.parentElement ? m.parentElement : null;
        for (let i = 0; p && p !== document.body && p !== document.documentElement && i < 3; i++) {
          if (p === ap) return true;
          p = p.parentElement || null;
        }
      } catch (e) {}
      return false;
    };
    const openedRatioMenus = (before) => visibleRatioMenus().filter((m) => before.indexOf(m) === -1 && linkedToAspectBtn(m));
    const menuItems = () => {
      const out = [];
      for (const m of ratioMenus) {
        try { out.push(...[...m.querySelectorAll('[role="menuitemradio"], [role="menuitem"], li, button')].filter(vis)); } catch (e) {}
      }
      return out;
    };
    const isDisabledItem = (e) => !!(e.disabled === true || (e.getAttribute && e.getAttribute('aria-disabled') === 'true') || (e.hasAttribute && e.hasAttribute('disabled')));
    const ratioSelected = () => {
      for (const e of menuItems()) {
        if (!matchesWant(e)) continue;
        const checked = (e.getAttribute && (e.getAttribute('aria-checked') === 'true' || e.getAttribute('aria-selected') === 'true' || e.getAttribute('aria-pressed') === 'true')) || e.checked === true;
        if (checked) return true;
      }
      if (!aspectBtn) return false;
      const rawLbl = label(aspectBtn);
      const normLbl = rawLbl.split(' ').join('').split(String.fromCharCode(0x3000)).join('').split('：').join(':');
      let pos = normLbl.indexOf(want);
      while (pos !== -1) {
        const before = pos > 0 ? normLbl.charAt(pos - 1) : '';
        const after = pos + want.length < normLbl.length ? normLbl.charAt(pos + want.length) : '';
        if (!/[0-9]/.test(before) && !/[0-9]/.test(after)) return true;
        pos = normLbl.indexOf(want, pos + 1);
      }
      return false;
    };
    if (aspectBtn) {
      // Only items inside the aspect-ratio menu THIS click opened are candidates (a visible unrelated menu on the page
      // must never be scanned); a reopened menu is captured again the same way.
      const beforeMenus = visibleRatioMenus();
      aspectBtn.click();
      await sleep(100);
      ratioMenus = openedRatioMenus(beforeMenus);
      // Disabled entries are skipped and the selection is confirmed by read-back (checked state or the aspect button
      // showing the wanted ratio). No confirmation -> ratioOk stays false.
      let clickedItem = null;
      for (let i = 0; i < 25 && !clickedItem; i++) {
        if (!ratioMenus.length) ratioMenus = openedRatioMenus(beforeMenus);
        const items = menuItems();
        const it = items.find(e => matchesWant(e) && !isDisabledItem(e));
        if (it) { it.click(); clickedItem = it; break; }
        await sleep(100);
      }
      if (clickedItem) {
        for (let i = 0; i < 10 && !ratioOk; i++) {
          await sleep(100);
          if (ratioSelected()) ratioOk = true;
        }
        // The menu usually closes on click; reopen it once to read the checked item when the aspect button itself does
        // not show the selected ratio. Still no confirmation -> ratioOk stays false.
        if (!ratioOk) {
          const beforeReopen = visibleRatioMenus();
          aspectBtn.click();
          await sleep(150);
          ratioMenus = openedRatioMenus(beforeReopen);
          for (let i = 0; i < 10 && !ratioOk; i++) {
            await sleep(100);
            if (!ratioMenus.length) ratioMenus = openedRatioMenus(beforeReopen);
            if (ratioSelected()) ratioOk = true;
          }
        }
      }
    }
    await sleep(700);
    if ([...document.querySelectorAll('[role="menu"]')].some(vis)) { document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', keyCode: 27, bubbles: true })); await sleep(200); }
  }
  const rp = (${READ_PROMPT_EXPR});
  const pvFound = hasRef ? (${PREVIEW_FINDER_FN_JS})() : null;
  const previewOk = hasRef ? !!pvFound : null;
  const extraAttachments = hasRef ? (window.__geminiExtraAttachments || 0) : 0;
  const pending = hasRef ? null : (${PENDING_CHECK_FN_JS})();
  if (pending && !pending.ok) return { ok: true, ratioOk: false, promptReady: rp.ok === true, previewOk: null, extraAttachments: pending.attachmentCount || 0, pendingCode: pending.code, origin: location.origin, genId: window.__geminiGenId };
  return { ok: true, ratioOk: hasRef ? true : ratioOk, promptReady: rp.ok === true, previewOk, extraAttachments, origin: location.origin, genId: window.__geminiGenId };
})()`;

const prepCall = await callTool(() => mb("evaluate")({ tabId, maxChars: 1600, expression: PREPARE_EXPR }));
const prepTerm = terminalReceiptOf(prepCall, (!prepCall.caught && prepCall.value && prepCall.value.isError) ? prepCall.value : null);
if (prepTerm) {
  const prepTd = terminalData({ tabId, groupId, genId: GEN_ID, baselineReady: false, promptWritten, referenceAttached, browser: BROWSER }, prepTerm, "prepare_unknown");
  return await finish({ ...prepTd, error: "the prepare step was refused or returned a terminal browser error after the prompt was written; nothing was sent" + (referenceAttached ? " (the reference image IS attached)" : "") + ", and the stage-2 baseline was NOT confirmed (baselineReady: false) — verify the page before running Stage 2 (raw tool text withheld)" });
}
const prep = prepCall.caught ? { err: prepCall.caught } : unwrap(prepCall.value);
if (!prep || typeof prep !== "object" || prep.err || prep.ok !== true) {
  if (prep && prep.code === "origin") return await finish({ ok: false, stage: originStage(), error: originMsg("the prompt was prepared"), origin: prep.origin, tabId, browser: BROWSER });
  return await finish({ ok: false, stage: "prepare_unknown", baselineReady: false, promptWritten, referenceAttached, error: "the prepare expression failed or returned an unparsable result; nothing was sent and the stage-2 baseline was NOT confirmed (baselineReady: false)" + (promptWritten ? " (the prompt was written)" : "") + (referenceAttached ? " (the reference image IS attached)" : ""), detail: "prepare tool error or unparsable receipt (raw tool text withheld)", genId: GEN_ID, tabId, groupId, browser: BROWSER });
}
if (!HAS_REF && prep.pendingCode) {
  if (prep.pendingCode === "area_missing") return await finish({ ok: false, stage: "composer_check", error: "could not locate the prompt input area right before sending; the send button was NOT clicked", tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER });
  return await finish({ ok: false, stage: "attachment_set", error: "an unapproved attachment (a file, an image or a file card) is pending in the prompt input area before sending; the send button was NOT clicked — ask the user to clear or explicitly confirm it first", extraAttachments: prep.extraAttachments || 0, tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER });
}
if (HAS_REF && prep.previewOk !== true) {
  previewOk = false;
  return await finish({ ok: false, stage: "preview_lost", error: "the reference preview is no longer in the prompt box's input area right before sending; the prompt is in the editor but the send button was NOT clicked — verify the page and whether the reference image is still attached before any re-run", tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER });
}
if (HAS_REF && prep.extraAttachments > 0) {
  return await finish({ ok: false, stage: "attachment_set", error: "additional unapproved attachments appeared in the prompt box input area before sending; the send button was NOT clicked — verify the attachments before any re-run", extraAttachments: prep.extraAttachments, tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER });
}
if (prep.promptReady !== true) {
  const refreshRes2 = await refreshPreClickStable();
  if (refreshRes2 && refreshRes2.terminal) return await finish(terminalData({ tabId, groupId, genId: GEN_ID, baselineReady: true, promptWritten: true, referenceAttached, browser: BROWSER }, refreshRes2.terminal));
  return await finish({ ok: false, stage: "type", baselineReady: true, promptReady: false, error: "prompt read-back failed right before sending (the editor content changed); the send button was NOT clicked", genId: GEN_ID, tabId, groupId, browser: BROWSER });
}
// Send: re-check origin and re-read the prompt immediately before the click, inside the same page expression.
// Fallback, in steps around one snapshot: (1) FALLBACK_CHECK_EXPR re-verifies origin, genId, prompt read-back,
// generation state and the pre-send baseline; only if it is healthy do we take a snapshot to find the send button's ref;
// (1b) the same expression runs again right before the click, so a navigation or a drift during the snapshot is caught
// before anything is clicked; (2) SUBMIT_VERIFY_EXPR then proves the click landed on THIS page's send button (prompt cleared, generating,
// or a new image since the pre-send baseline). The pre-click check is never trusted on its own for a later ref: a click whose
// effect cannot be confirmed is send_unknown, never "sent".
const FALLBACK_CHECK_EXPR = `(() => {
  const g = window.__geminiGenId;
  if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin', origin: location.origin };
  if (g !== ${JSON.stringify(GEN_ID)}) return { ok: false, code: 'genid', genId: g || null };
  const hasRef = ${HAS_REF};
  const rp = (${READ_PROMPT_EXPR});
  const generating = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
  window.__geminiPreClickGenerating = generating;
  const stableSel = ${JSON.stringify(STABLE_RESP_SEL)};
  try { window.__geminiPreClickStable = new Set([...document.querySelectorAll(stableSel)]); } catch (e) { window.__geminiPreClickStable = new Set(); }
  const pre = window.__preSetupSrcs;
  const baseImgs = window.__geminiBaseImgs instanceof Set ? window.__geminiBaseImgs : null;
  const newSincePre = pre ? [...document.querySelectorAll('img')].filter(i => i.src && !pre.has(i.src) && !(baseImgs && baseImgs.has(i)) && !/预览图|preview/i.test(i.alt || '')).length : -1;
  const pv = hasRef ? (${PREVIEW_FINDER_FN_JS})() : null;
  const previewOk = hasRef ? !!pv : null;
  const extraAttachments = hasRef ? (window.__geminiExtraAttachments || 0) : 0;
  const pending = hasRef ? null : (${PENDING_CHECK_FN_JS})();
  const pendingCode = pending && !pending.ok ? pending.code : null;
  const promptOk = rp.ok === true;
  const healthy = promptOk && !generating && newSincePre === 0 && !pendingCode && (hasRef ? (previewOk === true && extraAttachments === 0) : true);
  return { ok: true, healthy, promptOk, generating, newSincePre, previewOk, extraAttachments, pendingCode, attachmentCount: pending ? (pending.attachmentCount || 0) : 0, origin: location.origin };
})()`;
// SUBMIT_VERIFY_EXPR is the shared bounded post-click confirmation for the direct in-page click and the snapshot fallback:
// it re-checks origin and genId, then polls up to 8 s for an explicit send signal (editor emptied, generating, or a new
// image inside a NEW model reply — an unrelated image or an old reply never counts). No signal within the bound is `landed: false`,
// which the caller reports as send_unknown without clicking again.
const SUBMIT_VERIFY_EXPR = `(async () => {
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const onGemini = () => location.protocol === 'https:' && location.hostname === 'gemini.google.com';
  if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin };
  const g0 = window.__geminiGenId;
  if (g0 !== ${JSON.stringify(GEN_ID)}) return { ok: false, code: 'genid', genId: g0 || null };
  const respSel = ${JSON.stringify(RESP_SEL)};
  const stableSel = ${JSON.stringify(STABLE_RESP_SEL)};
  const baseImgs = window.__geminiBaseImgs instanceof Set ? window.__geminiBaseImgs : null;
  const baseSrcs = window.__geminiBaseSrcs instanceof Set ? window.__geminiBaseSrcs : null;
  const baseResp = window.__geminiBaseResponses instanceof Set ? window.__geminiBaseResponses : null;
  const preGen = window.__geminiPreClickGenerating === true;
  const preClickStable = window.__geminiPreClickStable instanceof Set ? window.__geminiPreClickStable : null;
  const replyAncestors = (el) => { const out = []; let n = el && el.parentElement ? el.parentElement : null; while (n) { if (typeof n.matches === 'function') { try { if (n.matches(respSel)) out.push(n); } catch (e) {} } n = n.parentElement || null; } return out; };
  const stableOf = (el) => {
    let p = el && el.parentElement ? el.parentElement : null;
    let root = null;
    while (p) {
      if (typeof p.matches === 'function') { try { if (p.matches(stableSel)) root = p; } catch (e) {} }
      p = p.parentElement || null;
    }
    return root;
  };
  const inComposer = (el) => { try { return !!(el && el.closest && el.closest('.hidden-uploader, [class*="composer"], [class*="input-area"], form')); } catch (e) { return false; } };
  const newReplyImage = () => [...document.querySelectorAll('img')].some(i => {
    if (!i || !i.isConnected || !i.src) return false;
    if ((i.naturalWidth || 0) < 100) return false;
    if (/预览图|preview/i.test(i.alt || '')) return false;
    if (baseSrcs && baseSrcs.has(i.src)) return false;
    if (baseImgs && baseImgs.has(i)) return false;
    if (inComposer(i)) return false;
    const anc = replyAncestors(i);
    if (!anc.length) return false;
    if (!baseResp) return false;
    if (anc.some(n => baseResp.has(n))) return false;
    const sr = stableOf(i);
    if (!sr) return false;
    if (baseResp.has(sr)) return false;
    if (!preClickStable) return false;
    // Any matching ancestor already present right before the click (not only the nearest stable root) means this image
    // belongs to an older in-flight reply: nested new nodes inside such a reply never count as this run's result.
    if (anc.some((n) => preClickStable.has(n))) return false;
    return true;
  });
  // Only reply roots that did not exist right before the click count as this run's new replies: a reply that completed in
  // the baseline-to-click window (for example an earlier in-flight generation on a reused tab) is never stamped or landed.
  const stampNewStable = () => {
    if (!preClickStable) return;
    try {
      const newRoots = [];
      for (const el of document.querySelectorAll(stableSel)) {
        if (!el) continue;
        let root = el;
        let oldNested = false;
        let p = el.parentElement || null;
        while (p) {
          if (typeof p.matches === 'function') {
            try {
              if (p.matches(stableSel)) {
                if (preClickStable.has(p) || (baseResp && baseResp.has(p))) { oldNested = true; break; }
                root = p;
              }
            } catch (e) {}
          }
          p = p.parentElement || null;
        }
        if (oldNested) continue;
        if (preClickStable.has(root) || (baseResp && baseResp.has(root))) continue;
        if (newRoots.indexOf(root) === -1) newRoots.push(root);
      }
      for (const root of newRoots) {
        if (typeof root.setAttribute === 'function') root.setAttribute('data-gemini-gen-token', ${JSON.stringify(GEN_ID)});
      }
    } catch (e) {}
  };
  const check = () => {
    stampNewStable();
    const rp = (${READ_PROMPT_EXPR});
    const generatingNow = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
    const generating = generatingNow && !preGen;
    const newReply = newReplyImage();
    return { landed: (rp.found && rp.actualLen === 0) || generating || newReply, promptStillThere: rp.ok === true, generating, newReply };
  };
  const deadline = Date.now() + 8000;
  let cur = check();
  while (!cur.landed && Date.now() < deadline) { await sleep(300); if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin }; const g = window.__geminiGenId; if (g !== ${JSON.stringify(GEN_ID)}) return { ok: false, code: 'genid', genId: g || null }; cur = check(); }
  if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin };
  const gf = window.__geminiGenId;
  if (gf !== ${JSON.stringify(GEN_ID)}) return { ok: false, code: 'genid', genId: gf || null };
  return { ok: true, landed: cur.landed, promptStillThere: cur.promptStillThere, generating: cur.generating, newReply: cur.newReply, origin: location.origin };
})()`;
// #24: shared post-click receipt classification for BOTH click paths. An explicit origin/genid error receipt carries
// ok:false and no landed flag, so those codes must be honored BEFORE requiring a complete ok:true + boolean landed
// receipt (the previous order made the origin/genid branches unreachable). Anything else needs the complete receipt.
const classifySubmitVerify = (v) => {
  const o = !!v && typeof v === "object" && !Array.isArray(v) ? v : null;
  if (!o || o.err) return { kind: "unknown", obj: o };
  if (o.code === "origin") return { kind: "origin", obj: o };
  if (o.code === "genid") return { kind: "genid", obj: o };
  if (o.ok !== true || typeof o.landed !== "boolean") return { kind: "unknown", obj: o };
  return { kind: o.landed ? "landed" : "not_landed", obj: o };
};
const SEND_EXPR = `(async () => {
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const onGemini = () => location.protocol === 'https:' && location.hostname === 'gemini.google.com';
  if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin };
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const ed = ${PICK_EDITOR_JS};
  const respSel = ${JSON.stringify(RESP_SEL)};
  const AREA_SEL = ${JSON.stringify(AREA_SEL_JS)};
  const findArea = (${FIND_AREA_FN_JS})(ed, respSel, AREA_SEL);
  const fileInputs = [...document.querySelectorAll('input[type=file]')].filter(e => (e.accept || '').includes('image/'));
  let area = null;
  for (const cand of fileInputs) { const a = findArea(cand); if (a) { area = a; break; } }
  if (!area) return { ok: false, code: 'area_missing' };
  const scope = (area.closest && area.closest('form')) || area;
  const sendLabel = (b) => ((b.getAttribute && b.getAttribute('aria-label') || '').trim() || (b.innerText || '').trim() || (b.textContent || '').trim());
  const isAllowedSend = (b) => { const a = sendLabel(b); if (/反馈|feedback/i.test(a)) return false; return a === '发送' || a === '发送消息' || /^Send( message)?$/i.test(a); };
  const inScope = (b) => { try { return typeof scope.contains === 'function' ? scope.contains(b) : true; } catch (e) { return false; } };
  const sendCandidates = () => {
    const list = [...document.querySelectorAll('button, [role=button]')];
    try { for (const b of document.querySelectorAll('[role="button"]')) if (list.indexOf(b) === -1) list.push(b); } catch (e) {}
    return list.filter(b => vis(b) && isAllowedSend(b) && inScope(b));
  };
  let cands = sendCandidates();
  for (let i = 0; i < 20 && (cands.length === 0 || cands.every(b => b.disabled || b.getAttribute('aria-disabled') === 'true')); i++) { await sleep(200); cands = sendCandidates(); }
  // Re-check origin and re-read the prompt AFTER the wait loop, immediately before the click.
  if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin };
  const g = window.__geminiGenId;
  if (g !== ${JSON.stringify(GEN_ID)}) return { ok: false, code: 'genid', genId: g || null };
  const pv = ${HAS_REF} ? (${PREVIEW_FINDER_FN_JS})() : null;
  const extraAtt = ${HAS_REF} ? (window.__geminiExtraAttachments || 0) : 0;
  if (${HAS_REF} && !pv) return { ok: false, code: 'preview_lost' };
  if (${HAS_REF} && extraAtt > 0) return { ok: false, code: 'attachment_set', extraAttachments: extraAtt };
  // Direct in-page click path: a normal run sends only when the input area holds no unapproved attachment.
  if (!${HAS_REF}) { const pc = (${PENDING_CHECK_FN_JS})(); if (!pc.ok) return { ok: false, code: pc.code, extraAttachments: pc.attachmentCount || 0 }; }
  const rp = (${READ_PROMPT_EXPR});
  // The send button must be the UNIQUE allowed match inside the confirmed prompt input area (or its form); several
  // same-named buttons (inside or outside the area) are never clicked and are reported as send_ambiguous.
  if (cands.length !== 1) return { ok: true, sent: false, promptReady: rp.ok === true, clickable: false, sendAmbiguous: cands.length > 1, sendMissing: cands.length === 0, origin: location.origin };
  const sendBtn = cands[0];
  const generatingBefore = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
  if (generatingBefore) return { ok: true, sent: false, promptReady: rp.ok === true, clickable: true, generatingBefore: true, origin: location.origin };
  const clickable = !!(sendBtn && !sendBtn.disabled && sendBtn.getAttribute('aria-disabled') !== 'true');
  if (!clickable || rp.ok !== true) return { ok: true, sent: false, promptReady: rp.ok === true, clickable, origin: location.origin };
  window.__geminiPreClickGenerating = generatingBefore;
  try { window.__geminiPreClickStable = new Set([...document.querySelectorAll(${JSON.stringify(STABLE_RESP_SEL)})]); } catch (e) { window.__geminiPreClickStable = new Set(); }
  sendBtn.click();
  return { ok: true, sent: true, promptReady: true, origin: location.origin };
})()`;
const sndCall = await callTool(() => mb("evaluate")({ tabId, maxChars: 1400, expression: SEND_EXPR }));
const sndTerm = terminalReceiptOf(sndCall, (!sndCall.caught && sndCall.value && sndCall.value.isError) ? sndCall.value : null);
if (sndTerm) return await finish(terminalData({ baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER }, sndTerm));
if (sndCall.caught) {
  return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the send expression threw before a receipt could be read: it is unknown whether the send button was clicked; the pre-send baseline and genId are preserved and nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "send tool error (raw tool text withheld)", toolThrew: true });
}
const snd = unwrap(sndCall.value);
// Receipt validation: an explicit origin refusal is safe to report as "not sent". Anything else must be a COMPLETE receipt
// (ok === true with a boolean sent); an empty object, a missing or non-boolean sent, or an unparsable result says NOTHING
// about whether the click happened, so it is send_unknown and the fallback must NOT run (a second click could double-spend).
const sndIsObject = !!snd && typeof snd === "object" && !Array.isArray(snd);
if (!sndIsObject || snd.err) {
  return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the send expression failed or returned an unparsable result: it is unknown whether the send button was clicked; the pre-send baseline and genId are preserved and nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "send receipt unparsable or tool error (raw tool text withheld)" });
}
if (snd.code === "origin") return await finish({ ok: false, stage: originStage(), error: originMsg("sending"), origin: snd.origin, tabId, groupId, browser: BROWSER });
if (snd.code === "preview_lost") { previewOk = false; return await finish({ ok: false, stage: "preview_lost", error: "the reference preview disappeared from the prompt box's input area right before the send button could be clicked; the prompt was NOT sent and nothing was clicked", tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER }); }
if (snd.code === "attachment_set") return await finish({ ok: false, stage: "attachment_set", error: "additional unapproved attachments appeared in the prompt box input area right before sending; the prompt was NOT sent and nothing was clicked", extraAttachments: snd.extraAttachments || 0, tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER });
if (snd.code === "area_missing") return await finish({ ok: false, stage: "composer_check", error: "could not locate the prompt input area right before the send click; the prompt was NOT sent and nothing was clicked", tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER });
if (snd.code === "genid") return await finish({ ok: false, stage: "genid", error: "the page generation id changed before the send button was clicked: another run may own this page now; nothing was clicked and no fallback was run", genId: GEN_ID, actualGenId: snd.genId || null, baselineReady: true, tabId, groupId, browser: BROWSER });
if (snd.sendAmbiguous) return await finish({ ok: false, stage: "send_ambiguous", error: "more than one send button matched inside the confirmed prompt input area (or its form); nothing was clicked and the fallback was not run — snapshot the page and verify which control sends the prompt", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER });
if (snd.ok !== true || typeof snd.sent !== "boolean") {
  return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the send expression returned an incomplete receipt (ok or sent missing, or sent not boolean): it is unknown whether the send button was clicked; nothing was clicked again and the fallback was not run", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: diag(snd) });
}
let submitted = false;
let fallbackClicked = false;
let fallbackBlocked = null;
let promptReady = snd.promptReady === true;
if (snd.sent === true) {
  // Direct in-page click: confirm the submission with the same bounded post-click check used by the snapshot fallback.
  const verCall = await callTool(() => mb("evaluate")({ tabId, maxChars: 1200, expression: SUBMIT_VERIFY_EXPR }));
  if (verCall.caught) {
    return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the send button was clicked in-page but the post-click check threw: it is unknown whether the prompt went out; nothing was clicked again and the fallback was not run", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "post-click check tool error (raw tool text withheld)", toolThrew: true });
  }
  const verKind = classifySubmitVerify(unwrap(verCall.value));
  if (verKind.kind === "origin") return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the tab left https://gemini.google.com right after the in-page click; treat the submission state as unknown and verify the page before doing anything else", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER });
  if (verKind.kind === "genid") return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the page generation id changed right after the in-page click: another run may own this page now; nothing was clicked again; verify the page before doing anything else", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: String(verKind.obj.genId || "") });
  if (verKind.kind === "unknown") return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the send button was clicked in-page but the post-click check failed or returned an incomplete receipt: it is unknown whether the prompt went out; nothing was clicked again and the fallback was not run", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "post-click check failed or returned an incomplete receipt (raw tool text withheld)" });
  if (verKind.kind === "not_landed") return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the send button was clicked in-page but the page shows no sign that this prompt was sent (prompt still in the editor, not generating, no new image in a new stable reply): it is unknown whether the click landed; nothing was clicked again and the fallback was not run", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: diag(verKind.obj) });
  submitted = true;
}
if (!submitted) {
  // Explicit sent:false — the page expression ran and did not click. The fallback re-verifies origin, genId, prompt,
  // generation state and baseline AND clicks, all inside ONE page expression, so no navigation can slip in between.
  // Fallback = check (page expr) → tag the unique scoped send button → snapshot ref → re-check (page expr) → verify
  // the same tagged control → click(ref) → verify (page expr). The pre-click check alone is never trusted for a later
  // ref: the click only counts if the post-click page shows this prompt actually went out.
  const chkCall = await callTool(() => mb("evaluate")({ tabId, maxChars: 1200, expression: FALLBACK_CHECK_EXPR }));
  const chkTerm = terminalReceiptOf(chkCall, (!chkCall.caught && chkCall.value && chkCall.value.isError) ? chkCall.value : null);
  if (chkTerm) return await finish({ ...terminalData({ tabId, groupId, genId: GEN_ID, baselineReady: true, browser: BROWSER }, chkTerm, "send_unknown"), error: "the pre-fallback check received a terminal browser refusal before any click; nothing was clicked; the prompt is still in the editor (raw tool text withheld)" });
  if (chkCall.caught) {
    return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-fallback check threw before any click; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "pre-fallback check tool error (raw tool text withheld)", toolThrew: true });
  }
  const chk = unwrap(chkCall.value);
  const chkObj = !!chk && typeof chk === "object" && !Array.isArray(chk) ? chk : null;
  if (!chkObj || chkObj.err) {
    return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-fallback check failed or returned an unparsable result; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "pre-fallback check failed or returned an incomplete receipt (raw tool text withheld)" });
  }
  if (chkObj.code === "origin") return await finish({ ok: false, stage: originStage(), error: originMsg("the fallback could click"), origin: chkObj.origin, tabId, browser: BROWSER });
  if (chkObj.code === "genid") return await finish({ ok: false, stage: "genid", error: "the page generation id changed before the fallback could click: another run may own this page now; nothing was clicked", baselineReady: true, genId: GEN_ID, actualGenId: String(chkObj.genId || ""), tabId, groupId, browser: BROWSER });
  if (chkObj.ok !== true || typeof chkObj.healthy !== "boolean") {
    return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-fallback check returned an incomplete receipt; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: diag(chkObj) });
  }
  promptReady = chkObj.promptOk === true;
  if (HAS_REF && chkObj.previewOk === false) { previewOk = false; return await finish({ ok: false, stage: "preview_lost", error: "the reference preview disappeared from the prompt box's input area before the fallback could click; nothing was clicked", tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER }); }
  if (HAS_REF && (chkObj.extraAttachments || 0) > 0) return await finish({ ok: false, stage: "attachment_set", error: "additional unapproved attachments appeared in the prompt box input area before the fallback could click; nothing was clicked", extraAttachments: chkObj.extraAttachments, tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER });
  if (!HAS_REF && chkObj.pendingCode) return await finish({ ok: false, stage: chkObj.pendingCode === "area_missing" ? "composer_check" : "attachment_set", error: "an unapproved attachment is pending in the prompt input area (or the input area cannot be confirmed) before the fallback could click; nothing was clicked", extraAttachments: chkObj.attachmentCount || 0, tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER });
  if (chkObj.healthy !== true) {
    fallbackBlocked = { promptOk: chkObj.promptOk === true, generating: chkObj.generating, newSincePre: chkObj.newSincePre, code: chkObj.code || "recheck_failed" };
  } else {
    if (typeof tools[TOOL_PREFIX + "snapshot"] !== "function") {
      return await finish({ ok: false, stage: "tool_binding", error: "the mcode-browser binding " + TOOL_PREFIX + " is missing snapshot required by the fallback send path; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER });
    }
    const SEND_SCOPE_TAG = "gemini-send-target-" + UP_TOKEN;
    const SEND_SCOPE_JS = `
      const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
      const ed = ${PICK_EDITOR_JS};
      const respSel = ${JSON.stringify(RESP_SEL)};
      const AREA_SEL = ${JSON.stringify(AREA_SEL_JS)};
      const findArea = (${FIND_AREA_FN_JS})(ed, respSel, AREA_SEL);
      const fileInputs = [...document.querySelectorAll('input[type=file]')].filter(e => (e.accept || '').includes('image/'));
      let area = null;
      for (const cand of fileInputs) { const a = findArea(cand); if (a) { area = a; break; } }
      const scope = area ? ((area.closest && area.closest('form')) || area) : null;
      const sendLabel = (b) => ((b.getAttribute && b.getAttribute('aria-label') || '').trim() || (b.innerText || '').trim() || (b.textContent || '').trim());
      const isAllowedSend = (b) => { const a = sendLabel(b); if (b.getAttribute && /^gemini-send-target-/.test(String(b.getAttribute('data-gemini-send-tag') || ''))) return true; if (/反馈|feedback/i.test(a)) return false; return a === '发送' || a === '发送消息' || /^Send( message)?$/i.test(a); };
      const scopedSends = () => { if (!scope) return []; const list = [...document.querySelectorAll('button, [role=button]')]; try { for (const b of document.querySelectorAll('[role="button"]')) if (list.indexOf(b) === -1) list.push(b); } catch (e) {} return list.filter(b => vis(b) && isAllowedSend(b) && (typeof scope.contains !== 'function' || scope.contains(b))); };
    `;
    let sendTagged = false;
    const untagSend = async () => {
      if (!sendTagged) return;
      sendTagged = false;
      await callTool(() => mb("evaluate")({ tabId, maxChars: 200, expression: `(() => { if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return false; for (const b of [...document.querySelectorAll('[data-gemini-send-tag]')]) { if (b.getAttribute('data-gemini-send-tag') === ${JSON.stringify(SEND_SCOPE_TAG)}) { const prev = window.__geminiSendTagPrevLabel; if (prev === null || prev === undefined) b.removeAttribute('aria-label'); else b.setAttribute('aria-label', prev); b.removeAttribute('data-gemini-send-tag'); } } return true; })()` }));
    };
    const taggedFinish = async (o) => { await untagSend(); return await finish(o); };
    const tagCall = await callTool(() => mb("evaluate")({ tabId, maxChars: 500, expression: `(() => {
      if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin', origin: location.origin };
      ${SEND_SCOPE_JS}
      if (!scope) return { ok: false, code: 'area_missing' };
      const cands = scopedSends();
      if (cands.length !== 1) return { ok: false, code: cands.length ? 'ambiguous' : 'missing' };
      const b = cands[0];
      if (b.disabled || b.getAttribute('aria-disabled') === 'true') return { ok: false, code: 'disabled' };
      window.__geminiSendTagPrevLabel = b.getAttribute('aria-label');
      b.setAttribute('data-gemini-send-tag', ${JSON.stringify(SEND_SCOPE_TAG)});
      b.setAttribute('aria-label', ${JSON.stringify(SEND_SCOPE_TAG)});
      return { ok: true, tag: ${JSON.stringify(SEND_SCOPE_TAG)}, origin: location.origin };
    })()` }));
    const tagTerm = terminalReceiptOf(tagCall, (!tagCall.caught && tagCall.value && tagCall.value.isError) ? tagCall.value : null);
    if (tagTerm) return await finish({ ...terminalData({ tabId, groupId, genId: GEN_ID, baselineReady: true, browser: BROWSER }, tagTerm, "send_unknown"), error: "the fallback send-target check received a terminal browser refusal before any click; nothing was clicked; the prompt is still in the editor (raw tool text withheld)" });
    const tagRes = tagCall.caught ? { err: tagCall.caught } : unwrap(tagCall.value);
    if (!tagRes || tagRes.ok !== true) {
      const tc = tagRes && tagRes.code;
      if (tc === "origin") return await taggedFinish({ ok: false, stage: originStage(), error: originMsg("the fallback could click"), origin: tagRes.origin, tabId, groupId, browser: BROWSER });
      if (tc === "ambiguous" || tc === "missing" || tc === "area_missing" || tc === "disabled") {
        fallbackBlocked = { promptOk: chkObj.promptOk === true, generating: chkObj.generating, newSincePre: chkObj.newSincePre, code: tc === "ambiguous" ? "ambiguous_send_button" : (tc === "disabled" ? "send_button_disabled" : "no_scoped_send_button") };
        await untagSend();
      } else {
        return await taggedFinish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback send-target check failed or returned an unparsable result; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "send-target check failed (raw tool text withheld)" });
      }
    } else {
      sendTagged = true;
      const snapCall = await callTool(() => mb("snapshot")({ tabId, filter: "interactive", maxChars: 25000 }));
      const fbSnapTerm = terminalReceiptOf(snapCall, (!snapCall.caught && snapCall.value && snapCall.value.isError) ? snapCall.value : null);
      if (fbSnapTerm) return await finish({ ...terminalData({ tabId, groupId, genId: GEN_ID, baselineReady: true, sendTargetTagPending: true, browser: BROWSER }, fbSnapTerm, "send_unknown"), error: "the fallback snapshot received a terminal browser refusal before any click; nothing was clicked, the send-target tag was left pending (raw tool text withheld)" });
      if (snapCall.caught || !snapCall.value || snapCall.value.isError) {
        return await taggedFinish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback snapshot failed before any click; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "snapshot tool error (raw tool text withheld)" });
      }
      const snap2 = snapCall.value;
      const s2 = String((snap2 && snap2.output) || "");
      // Only the line carrying this run's unique tag label is accepted: a same-named button outside the confirmed input
      // area, a decoy or a feedback button can never be selected by the fallback.
      const taggedLines = s2.split("\n").filter((l) => /^\[(e\d+)\]/.test(l) && l.includes(SEND_SCOPE_TAG) && !/\bdisabled\b/.test(l));
      const sendRef = taggedLines.length === 1 ? (taggedLines[0].match(/^\[(e\d+)\]/) || [])[1] : undefined;
      if (!sendRef) {
        fallbackBlocked = { promptOk: chkObj.promptOk === true, generating: chkObj.generating, newSincePre: chkObj.newSincePre, code: "no_send_button_in_snapshot" };
        await untagSend();
      } else {
        // Pre-click re-check: the snapshot took time, so origin, genId, prompt read-back and generation state are verified
        // once more right before the click; a navigation or a drift in that window is caught BEFORE anything is clicked
        // (the post-click verify still has the final say over whether the click counts).
        const chk2Call = await callTool(() => mb("evaluate")({ tabId, maxChars: 1200, expression: FALLBACK_CHECK_EXPR }));
        const chk2Term = terminalReceiptOf(chk2Call, (!chk2Call.caught && chk2Call.value && chk2Call.value.isError) ? chk2Call.value : null);
        if (chk2Term) return await finish({ ...terminalData({ tabId, groupId, genId: GEN_ID, baselineReady: true, sendTargetTagPending: true, browser: BROWSER }, chk2Term, "send_unknown"), error: "the pre-click re-check received a terminal browser refusal before any click; nothing was clicked, the send-target tag was left pending (raw tool text withheld)" });
        if (chk2Call.caught) {
          return await taggedFinish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-click re-check threw before any click; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "pre-click re-check tool error (raw tool text withheld)", toolThrew: true });
        }
        const chk2 = unwrap(chk2Call.value);
        const chk2Obj = !!chk2 && typeof chk2 === "object" && !Array.isArray(chk2) ? chk2 : null;
        if (!chk2Obj || chk2Obj.err) {
          return await taggedFinish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-click re-check failed or returned an unparsable result; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "pre-click re-check failed or returned an incomplete receipt (raw tool text withheld)" });
        }
        if (chk2Obj.code === "origin") return await taggedFinish({ ok: false, stage: originStage(), error: originMsg("the fallback click"), origin: chk2Obj.origin, tabId, groupId, browser: BROWSER });
        if (chk2Obj.code === "genid") return await taggedFinish({ ok: false, stage: "genid", error: "the page generation id changed between the fallback check and the click: another run may own this page now; nothing was clicked", baselineReady: true, genId: GEN_ID, actualGenId: String(chk2Obj.genId || ""), tabId, groupId, browser: BROWSER });
        if (chk2Obj.ok !== true || typeof chk2Obj.healthy !== "boolean") {
          return await taggedFinish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-click re-check returned an incomplete receipt; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: diag(chk2Obj) });
        }
        promptReady = chk2Obj.promptOk === true;
        if (HAS_REF && chk2Obj.previewOk === false) { previewOk = false; return await taggedFinish({ ok: false, stage: "preview_lost", error: "the reference preview disappeared from the prompt box's input area before the fallback could click; nothing was clicked", tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER }); }
        if (HAS_REF && (chk2Obj.extraAttachments || 0) > 0) return await taggedFinish({ ok: false, stage: "attachment_set", error: "additional unapproved attachments appeared in the prompt box input area before the fallback could click; nothing was clicked", extraAttachments: chk2Obj.extraAttachments, tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER });
        if (!HAS_REF && chk2Obj.pendingCode) return await taggedFinish({ ok: false, stage: chk2Obj.pendingCode === "area_missing" ? "composer_check" : "attachment_set", error: "an unapproved attachment is pending in the prompt input area (or the input area cannot be confirmed) right before the fallback click; nothing was clicked", extraAttachments: chk2Obj.attachmentCount || 0, tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER });
        if (chk2Obj.healthy !== true) {
          fallbackBlocked = { promptOk: chk2Obj.promptOk === true, generating: chk2Obj.generating, newSincePre: chk2Obj.newSincePre, code: "pre_click_recheck_failed" };
        await untagSend();
        } else {
          // Verify the SAME tagged control is still the unique allowed send button inside the confirmed input area,
          // then restore its original aria-label before clicking the snapshot ref.
          const tvCall = await callTool(() => mb("evaluate")({ tabId, maxChars: 400, expression: `(() => {
            if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin', origin: location.origin };
            ${SEND_SCOPE_JS}
            if (!scope) return { ok: false, code: 'area_missing' };
            const cands = scopedSends();
            if (cands.length !== 1) return { ok: false, code: cands.length ? 'ambiguous' : 'missing' };
            const b = cands[0];
            const tagged = !!(b.getAttribute && b.getAttribute('data-gemini-send-tag') === ${JSON.stringify(SEND_SCOPE_TAG)});
            const prev = window.__geminiSendTagPrevLabel;
            if (tagged) {
              if (prev === null || prev === undefined) b.removeAttribute('aria-label'); else b.setAttribute('aria-label', prev);
              b.removeAttribute('data-gemini-send-tag');
            }
            return { ok: tagged, code: tagged ? 'ok' : 'target_changed', origin: location.origin };
          })()` }));
          const tvTerm = terminalReceiptOf(tvCall, (!tvCall.caught && tvCall.value && tvCall.value.isError) ? tvCall.value : null);
          if (tvTerm) return await finish({ ...terminalData({ tabId, groupId, genId: GEN_ID, baselineReady: true, sendTargetTagPending: true, browser: BROWSER }, tvTerm, "send_unknown"), error: "verifying the fallback send target received a terminal browser refusal before any click; nothing was clicked, the send-target tag was left pending (raw tool text withheld)" });
          const tvRaw = tvCall.caught ? null : tvCall.value;
          if (tvCall.caught || (tvRaw && tvRaw.isError)) return await taggedFinish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "verifying the fallback send target failed before any click; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "send-target verify tool error (raw tool text withheld)" });
          const tv = unwrap(tvRaw);
          if (tv && tv.ok === true) sendTagged = false;
          if (tv && tv.code === "origin") return await taggedFinish({ ok: false, stage: originStage(), error: originMsg("the fallback click"), origin: tv.origin, tabId, groupId, browser: BROWSER });
          if (!tv || tv.ok !== true) {
            fallbackBlocked = { promptOk: chk2Obj.promptOk === true, generating: chk2Obj.generating, newSincePre: chk2Obj.newSincePre, code: "send_target_changed" };
        await untagSend();
          } else {
            if (typeof tools[TOOL_PREFIX + "click"] !== "function") {
              return await finish({ ok: false, stage: "tool_binding", error: "the mcode-browser binding " + TOOL_PREFIX + " is missing click required by the fallback send path; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER });
            }
            const clickCall = await callTool(() => mb("click")({ tabId, ref: sendRef }));
            if (clickCall.caught) {
              return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback click threw: it is unknown whether the click landed; nothing was clicked again and the pre-send baseline and genId are preserved", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "click tool error (raw tool text withheld)", toolThrew: true });
            }
            const fc = clickCall.value;
            if (!fc || fc.isError) {
              return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback click returned an error: it is unknown whether the click landed; nothing was clicked again and the pre-send baseline and genId are preserved", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "click tool error (raw tool text withheld)" });
            }
            const verCall2 = await callTool(() => mb("evaluate")({ tabId, maxChars: 1200, expression: SUBMIT_VERIFY_EXPR }));
            if (verCall2.caught) {
              return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback click was dispatched but the post-click check threw: it is unknown whether the prompt went out; nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "post-click check tool error (raw tool text withheld)", toolThrew: true });
            }
            const ver2Kind = classifySubmitVerify(unwrap(verCall2.value));
            if (ver2Kind.kind === "origin") {
              return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the tab left https://gemini.google.com right after the fallback click; treat the submission state as unknown and verify the page before doing anything else", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER });
            }
            if (ver2Kind.kind === "genid") {
              return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the page generation id changed right after the fallback click: another run may own this page now; nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: String(ver2Kind.obj.genId || "") });
            }
            if (ver2Kind.kind === "unknown") {
              return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback click was dispatched but the post-click check failed or returned an incomplete receipt: it is unknown whether the prompt went out; nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: "post-click check failed or returned an incomplete receipt (raw tool text withheld)" });
            }
            if (ver2Kind.kind === "not_landed") {
              return await finish({ ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback click was dispatched but the page shows no sign that this prompt was sent (prompt still in the editor, not generating, no new image): it is unknown whether the click landed; nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: diag(ver2Kind.obj) });
            }
            fallbackClicked = true;
          }
        }
      }
    }
  }
}
submitted = submitted || fallbackClicked;
const ratioOk = !!prep.ratioOk;
return await finish({
  ok: submitted && ratioOk,
  submitted,
  ratioOk,
  baselineReady: true,
  promptReady,
  ...(fallbackBlocked ? { stage: "fallback_blocked", fallbackCheck: fallbackBlocked } : {}),
  genId: GEN_ID,
  tabId,
  groupId,
  reusedExplicitTab: !!EXPLICIT_TAB_ID,
  browser: BROWSER,
  ms: Date.now() - t0,
});
