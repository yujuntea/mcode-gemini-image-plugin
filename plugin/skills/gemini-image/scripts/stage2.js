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
const __browserRes = normalizeBrowserParam(inputs.browser);
if (!__browserRes.ok) return { ok: false, stage: "validate", error: 'inputs.browser must be "chrome" or "edge"' };
const BROWSER = __browserRes.browser;
const MAX_WAIT_MS = inputs.maxWaitMs || 280000;
const REQUESTED_TOOL_PREFIX = typeof inputs.toolPrefix === "string" && inputs.toolPrefix ? inputs.toolPrefix : null;
let TOOL_PREFIX = null;
const __bindRes = await resolveBrowserBinding(REQUESTED_TOOL_PREFIX);
if (!__bindRes.ok) return { ...__bindRes, tabId, browser: BROWSER };
TOOL_PREFIX = __bindRes.prefix;
if (typeof tools[TOOL_PREFIX + "evaluate"] !== "function") return { ok: false, stage: "tool_binding", error: "the resolved mcode-browser binding " + TOOL_PREFIX + " is missing required tool: evaluate", toolPrefix: TOOL_PREFIX, tabId, browser: BROWSER };
const mb = (n) => (args) => tools[TOOL_PREFIX + n]({ ...(args || {}), browser: BROWSER });
function unwrap(r) {
  const d = decodeReceiptValue(r);
  return d.ok ? d.value : { ok: false, err: (r && r.error && r.error.message) || String((r && r.output) || "tool error") };
}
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
      const preClickStable = window.__geminiPreClickStable instanceof Set ? window.__geminiPreClickStable : null;
      if (!preClickStable) return { ok: false, fatal: true, code: 'attribution_unverified', error: "the pre-click reply baseline (window.__geminiPreClickStable) is missing; refusing to attribute any new reply to this run" };
      ${REPLY_ROOT_HELPERS_JS}
      const isGenAlt = (el) => /AI\\s*generated|AI\\s*生成/i.test(el.alt || '');
      const inComposer = ${IN_COMPOSER_FN_JS};
      const isNew = (i) => i.src && !base.has(i.src) && !(baseImgs && baseImgs.has(i));
      const bigEnough = (i) => Math.max(i.naturalWidth || 0, i.naturalHeight || 0) >= 800 && (i.getBoundingClientRect().width || 0) > 100;
      // Enumerate ALL new outermost model-reply roots since the pre-click baseline — not only roots that already hold a
      // qualifying image. Two or more new replies can never be attributed to this run; one reply may still be rendering.
      const newRoots = () => {
        const all = [...document.querySelectorAll(${JSON.stringify(STABLE_RESP_SEL)})];
        const fresh = all.filter((el) => {
          if (!el) return false;
          if (baseResponses && baseResponses.has(el)) return false;
          if (preClickStable.has(el)) return false;
          const chain = respChainOf(el);
          if (baseResponses && chain.some((a) => baseResponses.has(a))) return false;
          if (chain.some((a) => preClickStable.has(a))) return false;
          return true;
        });
        return outermostRoots(fresh);
      };
      const tStart = Date.now();
      let sawNewImage = false;
      while (Date.now() - tStart < 18000) {
        if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, fatal: true, code: 'origin', origin: location.origin, error: "tab left https://gemini.google.com while waiting; refusing to read a non-Gemini page" };
        if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id changed while waiting; refusing to read another run's image" };
        const roots = newRoots();
        if (roots.length > 1) return { ok: false, fatal: true, code: 'ambiguous_replies', replies: roots.length, error: "multiple new model replies appeared since the pre-click baseline; refusing to guess which one belongs to this run" };
        if (roots.length === 1) {
          const root = roots[0];
          const all = [...document.querySelectorAll('img')];
          const pool = all.filter((i) => isNew(i) && !/预览图|preview/i.test(i.alt || '') && bigEnough(i) && !inComposer(i) && stableOf(i) === root);
          if (pool.length) {
            const target = pool[pool.length - 1];
            const candSrc = target.src;
            if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id changed while waiting; refusing to read another run's image" };
            try { await target.decode(); } catch (e) {}
            // Re-enumerate the reply roots AFTER the async decode: another reply may have appeared, or the candidate may
            // have moved to another root / changed src / detached. Re-check before writing anything to the canvas.
            const rootsAfter = newRoots();
            if (rootsAfter.length > 1) return { ok: false, fatal: true, code: 'ambiguous_replies', replies: rootsAfter.length, error: "multiple new model replies appeared since the pre-click baseline; refusing to guess which one belongs to this run" };
            if (rootsAfter.length !== 1 || rootsAfter[0] !== root || target.isConnected === false || target.src !== candSrc || stableOf(target) !== root) { await sleep(1000); continue; }
            const c = document.createElement('canvas');
            c.width = target.naturalWidth; c.height = target.naturalHeight;
            c.getContext('2d').drawImage(target, 0, 0);
            if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id changed before the canvas write; refusing to store another run's image" };
            window.__geminiCoverPng = c.toDataURL('image/png');
            window.__geminiCoverGenId = EXPECTED;
            return { ok: true, w: c.width, h: c.height, len: window.__geminiCoverPng.length, origin: location.origin, genId: window.__geminiCoverGenId, attribution: isGenAlt(target) ? 'generated-alt' : 'response-container' };
          }
        }
        const imgs = [...document.querySelectorAll('img')].filter((i) => isNew(i) && !/预览图|preview/i.test(i.alt || '') && bigEnough(i) && !inComposer(i));
        if (imgs.length) sawNewImage = true;
        await sleep(1000);
      }
      if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, fatal: true, code: 'origin', origin: location.origin, error: "tab left https://gemini.google.com before the wait timed out; refusing to read a non-Gemini page" };
      if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id changed before the wait timed out; refusing to read another run's image" };
      const stillRunning = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
      return { ok: false, timedOut: true, code: 'timeout', stillRunning, attribution: (newRoots().length || sawNewImage) ? 'unverified' : 'none' };
    })()`,
  }));
  const evTerm = terminalReceiptOf(evCall, evCall.caught ? null : evCall.value);
  if (evTerm) {
    const st = evTerm.code === "dialog" ? "needs_human" : (evTerm.code === "tab_missing" || evTerm.code === "retry_refused" || evTerm.code === "needs_human" ? evTerm.code : "terminal");
    return { ok: false, pending: false, terminal: true, transient: false, stage: st, code: evTerm.code, needsHuman: evTerm.code === "dialog" || !!evTerm.needsHuman, error: "terminal browser tool error (raw tool text withheld)", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
  }
  const evReceiptErr = !!(evCall.caught || (evCall.value && evCall.value.isError));
  last = evReceiptErr ? { err: "tool error (raw tool text withheld)" } : unwrap(evCall.value);
  if (last && typeof last === "object" && last.ok) return { ok: true, w: last.w, h: last.h, len: last.len, genId: last.genId, attribution: last.attribution, waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
  if (last && typeof last === "object" && last.fatal) {
    if (last.code === 'ambiguous_replies') return { ok: false, pending: false, terminal: true, stage: "attribution_unverified", code: "ambiguous_replies", attribution: "unverified", needsHuman: true, error: "multiple new model replies appeared since the pre-click baseline; refusing to guess which one belongs to this run — check the tab manually", replies: last.replies, waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
    if (last.code === 'attribution_unverified') return { ok: false, pending: false, terminal: true, stage: "attribution_unverified", code: "unconfirmed_reply", attribution: "unverified", needsHuman: true, error: "no single new model reply could be attributed to this run (the pre-click reply baseline is missing or the image is not in a new post-click reply); refusing to guess — check the tab manually", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
    return { ok: false, stage: last.code === 'genid' ? 'genid_mismatch' : (last.code === 'origin' ? 'origin' : 'baseline'), error: last.error, expectedGenId: last.expected, actualGenId: last.actual, origin: last.origin, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
  }
  if (!last || typeof last !== "object" || last.err) {
    return { ok: false, pending: true, transient: true, error: "temporary browser tool error (raw tool text withheld)", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
  }
}
return { ok: false, pending: true, code: "timeout", stillRunning: !!(last && last.stillRunning), attribution: (last && last.attribution) || "none", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
