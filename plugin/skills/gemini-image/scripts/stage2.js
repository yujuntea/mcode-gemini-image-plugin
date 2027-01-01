const RAW_TAB_ID = inputs.tabId;
let tabId = null;
if (RAW_TAB_ID !== undefined && RAW_TAB_ID !== null && RAW_TAB_ID !== "") {
  const rawStr = String(RAW_TAB_ID).trim();
  const n = typeof RAW_TAB_ID === "number" ? RAW_TAB_ID : (/^\d+$/.test(rawStr) ? Number(rawStr) : NaN);
  if (Number.isSafeInteger(n) && n > 0) tabId = n;
}
if (!tabId) return { ok: false, stage: "validate", error: "inputs.tabId must be a positive integer tab id" };
const GEN_ID = inputs.genId;
if (!GEN_ID || typeof GEN_ID !== "string") return { ok: false, stage: "validate", error: "inputs.genId is required (use the genId this run's Stage 1 returned — a generation or a reference-image edit run)" };
const BROWSER = (inputs.browser === undefined || inputs.browser === null || inputs.browser === "") ? "chrome" : inputs.browser;
if (BROWSER !== "chrome" && BROWSER !== "edge") return { ok: false, stage: "validate", error: 'inputs.browser must be "chrome" or "edge"' };
const MAX_WAIT_MS = inputs.maxWaitMs || 280000;
// #11/#20 binding trust: a candidate prefix must BOTH use the host's own mcode-browser segment form (base segment or
// _2/_3 collision suffix from McpNameRegistry, never an arbitrary -suffix) AND belong to the OFFICIAL mcode-browser
// plugin entry (key = ["plugin","OFFICIAL","mcode-browser","mcode-browser"]) in the host registry mcp-runtime-names.json.
// Non-official lookalikes (or user-configured MCP servers that merely reuse the name) fail closed with zero browser calls.
const REQUESTED_TOOL_PREFIX = typeof inputs.toolPrefix === "string" && inputs.toolPrefix ? inputs.toolPrefix : null;
let TOOL_PREFIX = null;
const __bindRes = await resolveBrowserBinding(REQUESTED_TOOL_PREFIX);
if (!__bindRes.ok) return __bindRes;
TOOL_PREFIX = __bindRes.prefix;
if (typeof tools[TOOL_PREFIX + "evaluate"] !== "function") return { ok: false, stage: "tool_binding", error: "the resolved mcode-browser binding " + TOOL_PREFIX + " is missing required tool: evaluate", toolPrefix: TOOL_PREFIX };
const mb = (n) => (args) => tools[TOOL_PREFIX + n]({ ...(args || {}), browser: BROWSER });
const callTool = async (fn) => { try { return { caught: null, value: await fn() }; } catch (e) { return { caught: String((e && e.message) || e), value: undefined }; } };
function unwrap(r) {
  if (!r || r.isError) return { ok: false, err: (r && r.error && r.error.message) || String((r && r.output) || "tool error") };
  let v = (r.data && typeof r.data === "object" && "result" in r.data) ? r.data.result : r.data;
  if (v === undefined || v === null || (typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 0)) v = r.output;
  for (let i = 0; i < 3 && typeof v === "string"; i++) {
    const t = v.trim();
    if (t.startsWith("\"") || t.startsWith("{") || t.startsWith("[")) { try { v = JSON.parse(t); continue; } catch (e) {} }
    break;
  }
  return v;
}
const receiptTextOf = (call, r) => {
  const parts = [];
  if (call && call.caught !== null && call.caught !== undefined) parts.push(String(call.caught));
  if (r) { if (r.output) parts.push(String(r.output)); if (r.error && r.error.message) parts.push(String(r.error.message)); }
  return parts.join("\n");
};
const t0 = Date.now();
let last = null;
while (Date.now() - t0 < MAX_WAIT_MS) {
  const evCall = await callTool(() => mb("evaluate")({
    tabId,
    maxChars: 1500,
    expression: `(async () => {
      const sleep = (ms) => new Promise(r => setTimeout(r, ms));
      const EXPECTED = ${JSON.stringify(GEN_ID)};
      if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) {
        return { ok: false, fatal: true, code: 'origin', origin: location.origin, error: "tab left https://gemini.google.com; refusing to read a non-Gemini page" };
      }
      if (!window.__geminiBaseSrcs) return { ok: false, fatal: true, code: 'baseline', error: "baseline __geminiBaseSrcs missing (page reloaded or navigated); do NOT blindly re-run stage 1 if prompt may already be sent" };
      if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id is not this run's genId; refusing to read another run's image" };
      const base = window.__geminiBaseSrcs;
      const baseImgs = window.__geminiBaseImgs instanceof Set ? window.__geminiBaseImgs : null;
      const baseResponses = window.__geminiBaseResponses instanceof Set ? window.__geminiBaseResponses : null;
      // The stable reply roots that already existed immediately before this run's click. A reply in that set (for example an
      // earlier in-flight generation on a reused tab that completed after the baseline was saved) can never belong to this run.
      const preClickStable = window.__geminiPreClickStable instanceof Set ? window.__geminiPreClickStable : null;
      if (!preClickStable) return { ok: false, fatal: true, code: 'attribution_unverified', error: "the pre-click reply baseline (window.__geminiPreClickStable) is missing; refusing to attribute any new reply to this run" };
      const isGenAlt = (el) => /AI\\s*generated|AI\\s*生成/i.test(el.alt || '');
      const inComposer = (el) => !!(el.closest && el.closest('.hidden-uploader, [class*="composer"], [class*="input-area"], form'));
      const respSel = 'message-content, [data-message-author-role="model"], [class*="model-response"], [class*="response-container"], [class*="generated"]';
      // Only an ANCESTOR counts as the reply container. Element.closest() checks the element itself first, so an <img> whose own
      // class contains generated would match respSel by itself and skip the container baseline (a lazy-loaded image inside an old
      // reply would then pass as this run's result). The element's own match is skipped; with no ancestor container the candidate is
      // attributed to no reply and is not picked.
      const STABLE_SEL = "message-content, [data-message-author-role='model'], [class*='model-response'], [class*='response-container']";
      // Walk ALL matching ancestors (parentElement chain + matches; never Element.closest, which also matches the element
      // itself). A candidate is attributed to this run only when a STABLE model-message root is among its ancestors, no
      // matching ancestor is in the pre-send baseline, and the stable root is not in the baseline either: a freshly inserted
      // generated wrapper inside an old reply (or a wrapper with no stable root at all) is never a new reply.
      const respChain = (el) => {
        const out = [];
        let p = el && el.parentElement;
        while (p) {
          if (typeof p.matches === 'function' && p.matches(respSel)) out.push(p);
          p = p.parentElement;
        }
        return out;
      };
      const stableOf = (el) => {
        let p = el && el.parentElement;
        let root = null;
        while (p) {
          if (typeof p.matches === 'function' && p.matches(STABLE_SEL)) root = p;
          p = p.parentElement;
        }
        return root;
      };
      const stampedRoot = (el) => { const sr = stableOf(el); try { return !!(sr && typeof sr.getAttribute === 'function' && sr.getAttribute('data-gemini-gen-token') === EXPECTED); } catch (e) { return false; } };
      const inNewResponse = (el) => {
        const c = respChain(el);
        if (!c.length) return false;
        if (baseResponses && c.some((a) => baseResponses.has(a))) return false;
        const sr = stableOf(el);
        if (!sr) return false;
        if (baseResponses && baseResponses.has(sr)) return false;
        // Check the WHOLE matching ancestor chain, not only the nearest stable root: a new node nested inside a reply
        // that existed right before the click is never this run's reply.
        if (c.some((a) => preClickStable.has(a))) return false;
        return true;
      };
      const isNew = (i) => i.src && !base.has(i.src) && !(baseImgs && baseImgs.has(i));
      const bigEnough = (i) => Math.max(i.naturalWidth || 0, i.naturalHeight || 0) >= 800 && (i.getBoundingClientRect().width || 0) > 100;
      const tStart = Date.now();
      let unattributed = 0;
      while (Date.now() - tStart < 18000) {
        if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, fatal: true, code: 'origin', origin: location.origin, error: "tab left https://gemini.google.com while waiting; refusing to read a non-Gemini page" };
        if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id changed while waiting; refusing to read another run's image" };
        const all = [...document.querySelectorAll('img')];
        const cands = all.filter(i => isNew(i) && !/预览图|preview/i.test(i.alt || '') && bigEnough(i) && !inComposer(i) && inNewResponse(i));
        // Independently locate this run's stamped reply roots (stable roots marked by the submission confirmation). When a
        // stamped root exists, candidates are taken ONLY from it: if it holds no qualifying image yet the loop keeps
        // waiting and never falls back to another unstamped reply.
        const STAMP_SEL = "message-content, [data-message-author-role='model'], [class*='model-response'], [class*='response-container']";
        let stampedEls = [];
        try { stampedEls = [...document.querySelectorAll(STAMP_SEL)]; } catch (e) { stampedEls = []; }
        const stampedCandidates = [];
        for (const el of stampedEls) {
          if (!el) continue;
          let tag = null; try { tag = el.getAttribute && el.getAttribute('data-gemini-gen-token'); } catch (e) {}
          if (tag !== EXPECTED) continue;
          if (baseResponses && baseResponses.has(el)) continue;
          if (preClickStable && preClickStable.has(el)) continue;
          if (!stampedCandidates.includes(el)) stampedCandidates.push(el);
        }
        // One logical reply can contain nested matching containers (outer model-response + inner message-content):
        // only the outermost tagged root counts, so an ancestor/descendant pair is never treated as two replies.
        const stampedRootEls = stampedCandidates.filter((el) => !stampedCandidates.some((o) => o !== el && typeof o.contains === "function" && o.contains(el)));
        if (stampedRootEls.length > 1) return { ok: false, fatal: true, code: 'ambiguous_replies', replies: stampedRootEls.length, error: "multiple stamped replies exist for this run; refusing to guess which one belongs to this run" };
        const pool = stampedRootEls.length ? cands.filter((i) => { const sr = stableOf(i); return !!(sr && stampedRootEls.includes(sr)); }) : cands;
        const roots = new Set();
        for (const i of pool) { const sr = stableOf(i); roots.add(sr || i); }
        if (roots.size > 1) return { ok: false, fatal: true, code: 'ambiguous_replies', replies: roots.size, error: "multiple different new model replies contain qualifying images; refusing to guess which one belongs to this run" };
        if (roots.size === 1) {
          const target = pool[pool.length - 1];
          if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id changed while waiting; refusing to read another run's image" };
          try { await target.decode(); } catch (e) {}
          const c = document.createElement('canvas');
          c.width = target.naturalWidth; c.height = target.naturalHeight;
          c.getContext('2d').drawImage(target, 0, 0);
          if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id changed before the canvas write; refusing to store another run's image" };
          window.__geminiCoverPng = c.toDataURL('image/png');
          window.__geminiCoverGenId = EXPECTED;
          return { ok: true, w: c.width, h: c.height, len: window.__geminiCoverPng.length, origin: location.origin, genId: window.__geminiCoverGenId, attribution: isGenAlt(target) ? 'generated-alt' : 'response-container' };
        }
        unattributed = all.filter(i => isNew(i) && !/预览图|preview/i.test(i.alt || '') && bigEnough(i)).length + (stampedRootEls.length && !roots.size ? 1 : 0);
        await sleep(1000);
      }
      // Re-check attribution before reading diagnostics: never return page text, only fixed codes/states.
      if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, fatal: true, code: 'origin', origin: location.origin, error: "tab left https://gemini.google.com before the wait timed out; refusing to read a non-Gemini page" };
      if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id changed before the wait timed out; refusing to read another run's image" };
      const stillRunning = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
      return { ok: false, timedOut: true, code: 'timeout', stillRunning, attribution: unattributed ? 'unverified' : 'none' };
    })()`,
  }));
  const evReceiptErr = !!(evCall.caught || (evCall.value && evCall.value.isError));
  last = evReceiptErr ? { err: receiptTextOf(evCall, evCall.caught ? null : evCall.value) || "tool error" } : unwrap(evCall.value);
  if (last && typeof last === "object" && last.ok) return { ok: true, w: last.w, h: last.h, len: last.len, genId: last.genId, attribution: last.attribution, waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
  if (last && typeof last === "object" && last.fatal) {
    if (last.code === 'ambiguous_replies') return { ok: false, pending: false, terminal: true, stage: "attribution_unverified", code: "ambiguous_replies", attribution: "unverified", needsHuman: true, error: "multiple different new model replies contain qualifying images; refusing to guess which one belongs to this run — check the tab manually", replies: last.replies, waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
    if (last.code === 'attribution_unverified') return { ok: false, pending: false, terminal: true, stage: "attribution_unverified", code: "unconfirmed_reply", attribution: "unverified", needsHuman: true, error: "no single new model reply could be attributed to this run (the pre-click reply baseline is missing or the image is not in a new post-click reply); refusing to guess — check the tab manually", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
    return { ok: false, stage: last.code === 'genid' ? 'genid_mismatch' : (last.code === 'origin' ? 'origin' : 'baseline'), error: last.error, expectedGenId: last.expected, actualGenId: last.actual, origin: last.origin, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
  }
  if (!last || typeof last !== "object" || last.err) {
    const rawErr = typeof last === "string" ? last : ((last && last.err) || "");
    // A native JS dialog freezes the page; recognize the official JS_DIALOG protocol before any transient/pending
    // classification and hand it to a human with a fixed code (never echo the dialog text or auto-accept it).
    if (/JS_DIALOG/.test(rawErr)) {
      return { ok: false, pending: false, terminal: true, stage: "needs_human", code: "dialog", needsHuman: true, error: "a native JavaScript dialog froze the page (JS_DIALOG); this stage does not auto-accept or dismiss it — read the dialog, confirm its consequences with the user, handle it manually, then verify the page", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
    }
    const errText = String(rawErr || "unexpected evaluate result");
    // Real mcode-browser tool errors are classified before deciding whether waiting can continue. A closed tab, a
    // human handoff request or an explicit refusal to retry is TERMINAL and must never be reported as pending/transient
    // (re-running would wait forever); everything else (a short bridge/socket/connection error, an unparsable result, an
    // unexpected tool error) stays recoverable: pending: true + transient: true, retried by re-running this stage.
    const TERMINAL = TERMINAL_RECEIPT_RULES.map((t) => ({ code: t.code, stage: t.code, re: t.re }));
    const TERMINAL_MSG = {
      tab_missing: "the tab was closed or is no longer available (raw tool text withheld)",
      retry_refused: "the browser bridge refused to retry this call (raw tool text withheld)",
      needs_human: "the browser extension requires a human handoff (raw tool text withheld)",
    };
    const hit = TERMINAL.find((t) => t.re.test(errText));
    if (hit) {
      return { ok: false, pending: false, terminal: true, transient: false, stage: hit.stage, code: hit.code, needsHuman: hit.code === "needs_human", error: TERMINAL_MSG[hit.code] || "terminal browser tool error (raw tool text withheld)", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
    }
    return { ok: false, pending: true, transient: true, error: "temporary browser tool error (raw tool text withheld)", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
  }
}
return { ok: false, pending: true, code: "timeout", stillRunning: !!(last && last.stillRunning), attribution: (last && last.attribution) || "none", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
