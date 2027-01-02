const tabId = normalizeTabId(inputs.tabId).tabId;
if (!tabId) return { ok: false, stage: "validate", error: "inputs.tabId must be a positive integer tab id" };
const GEN_ID = inputs.genId;
if (!GEN_ID || typeof GEN_ID !== "string") return { ok: false, stage: "validate", error: "inputs.genId is required (use the genId this run's Stage 1 returned — a generation or a reference-image edit run)" };
const __browserRes = normalizeBrowserParam(inputs.browser);
if (!__browserRes.ok) return { ok: false, stage: "validate", error: 'inputs.browser must be "chrome" or "edge"' };
const BROWSER = __browserRes.browser;
const MAX_WAIT_MS = (typeof inputs.maxWaitMs === "number" && Number.isFinite(inputs.maxWaitMs) && inputs.maxWaitMs > 0) ? Math.min(inputs.maxWaitMs, 280000) : 280000;
const REQUESTED_TOOL_PREFIX = typeof inputs.toolPrefix === "string" && inputs.toolPrefix ? inputs.toolPrefix : null;
let TOOL_PREFIX = null;
const __bindRes = await resolveBrowserBinding(REQUESTED_TOOL_PREFIX, inputs.skillDir);
if (!__bindRes.ok) return { ...__bindRes, tabId, browser: BROWSER };
TOOL_PREFIX = __bindRes.prefix;
if (typeof tools[TOOL_PREFIX + "evaluate"] !== "function") return { ok: false, stage: "tool_binding", error: "the resolved mcode-browser binding " + TOOL_PREFIX + " is missing required tool: evaluate", toolPrefix: TOOL_PREFIX, tabId, browser: BROWSER };
const mb = (n) => (args) => tools[TOOL_PREFIX + n]({ ...(args || {}), browser: BROWSER });
function unwrap(r) {
  const d = decodeReceiptValue(r);
  return d.ok ? d.value : { ok: false, err: (r && r.error && r.error.message) || String((r && r.output) || "tool error") };
}
// v1.2.20 W3 (#17): fixed text for a conversation switch; the tab path/URL is never echoed.
const CONVERSATION_SWITCHED_ERROR = "the Gemini tab's path changed after this run was recorded (a different conversation is now open); refusing to attribute any reply to this run — check the tab manually";
const t0 = Date.now();
let last = null;
while (true) {
  // v1.2.20 W3 (#18): this round's poll cap is the outer remaining budget (never more than 18 s, and never under 1 s —
  // with less than 1 s left no evaluate is issued at all and the result is a resumable pending timeout).
  const remaining = MAX_WAIT_MS - (Date.now() - t0);
  if (remaining < 1000) break;
  const pollCap = Math.min(18000, remaining);
  const evCall = await callTool(() => mb("evaluate")({
    tabId,
    maxChars: 1500,
    expression: `(async () => {
      const POLL_CAP = ${JSON.stringify(pollCap)};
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
      // v1.2.20 W3 (#17): conversation key recorded by Stage 1 (location.pathname). One normal workbench -> conversation
      // jump after submit is allowed and pinned; anything else fails closed. No DOM marker, no page text.
      const pathNow = () => (typeof location.pathname === 'string' ? location.pathname : '');
      const isWorkbenchPath = (p) => p === '/image' || p === '/';
      const isConversationPath = (p) => (p.indexOf('/app/') === 0 || p.indexOf('/gem/') === 0) && p.length > 5;
      const checkSession = () => {
        const recorded = (typeof window.__geminiSessionKey === 'string' && window.__geminiSessionKey) ? window.__geminiSessionKey : null;
        if (!recorded) return { ok: false, fatal: true, code: 'baseline', error: "session key (window.__geminiSessionKey) missing (page reloaded or navigated); refusing to attribute any reply to this run — do NOT blindly re-run stage 1 if the prompt may already be sent" };
        const cur = pathNow();
        if (cur === recorded) return { ok: true };
        if (isWorkbenchPath(recorded) && isConversationPath(cur)) { window.__geminiSessionKey = cur; return { ok: true }; }
        return { ok: false, fatal: true, code: 'conversation_switched', error: ${JSON.stringify(CONVERSATION_SWITCHED_ERROR)} };
      };
      ${REPLY_ROOT_HELPERS_JS}
      const isGenAlt = (el) => /AI\\s*generated|AI\\s*生成/i.test(el.alt || '');
      const inComposer = ${IN_COMPOSER_FN_JS};
      const isNew = (i) => i.src && !base.has(i.src) && !(baseImgs && baseImgs.has(i));
      const bigEnough = (i) => Math.max(i.naturalWidth || 0, i.naturalHeight || 0) >= 800 && (i.getBoundingClientRect().width || 0) > 100;
      const qualifying = (i) => isNew(i) && !/预览图|preview/i.test(i.alt || '') && bigEnough(i) && !inComposer(i);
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
      // v1.2.20 W3 (#19): one pure selector run before AND after the async decode: re-enumerate the new reply roots,
      // recompute the candidate pool and take the last qualifying image in document order.
      const selectCandidate = () => {
        const roots = newRoots();
        if (roots.length > 1) return { multiple: roots.length };
        if (roots.length === 0) return null;
        const root = roots[0];
        const pool = [...document.querySelectorAll('img')].filter((i) => qualifying(i) && stableOf(i) === root);
        if (!pool.length) return null;
        return { root, target: pool[pool.length - 1] };
      };
      const tStart = Date.now();
      let sawNewImage = false;
      const pollLeft = () => Math.max(0, POLL_CAP - (Date.now() - tStart));
      // v1.2.20 W3 (#18): the decode never exceeds the remaining poll budget; a timeout or a rejection both mean
      // 'not decoded' and the canvas is never drawn for it.
      const decodeBounded = (img, ms) => Promise.race([
        Promise.resolve().then(() => img.decode()).then(() => true, () => false),
        new Promise((resolve) => setTimeout(() => resolve(false), Math.max(0, ms))),
      ]);
      const checkGenAndSession = () => {
        if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id changed while waiting; refusing to read another run's image" };
        return checkSession();
      };
      const session0 = checkSession();
      if (session0 && session0.ok === false) return session0;
      while (pollLeft() > 0) {
        if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, fatal: true, code: 'origin', origin: location.origin, error: "tab left https://gemini.google.com while waiting; refusing to read a non-Gemini page" };
        const gate = checkGenAndSession();
        if (gate && gate.ok === false) return gate;
        const pick = selectCandidate();
        if (pick && pick.multiple) return { ok: false, fatal: true, code: 'ambiguous_replies', replies: pick.multiple, error: "multiple new model replies appeared since the pre-click baseline; refusing to guess which one belongs to this run" };
        if (pick) {
          sawNewImage = true;
          const root = pick.root;
          const target = pick.target;
          const candSrc = target.src;
          const decOk = await decodeBounded(target, Math.min(5000, pollLeft()));
          // Full post-decode re-check with the same pure selector: same unique root, same image object, unchanged src,
          // still connected, still the last qualifying image, complete and non-zero sized.
          const pickAfter = selectCandidate();
          if (pickAfter && pickAfter.multiple) return { ok: false, fatal: true, code: 'ambiguous_replies', replies: pickAfter.multiple, error: "multiple new model replies appeared since the pre-click baseline; refusing to guess which one belongs to this run" };
          const stillSame = !!decOk && !!pickAfter && pickAfter.root === root && pickAfter.target === target
            && target.isConnected !== false && target.src === candSrc && pickAfter.target.src === candSrc
            && target.complete === true && (target.naturalWidth || 0) > 0 && (target.naturalHeight || 0) > 0;
          if (!stillSame) {
            if (pollLeft() <= 0) break;
            await sleep(Math.min(1000, pollLeft()));
            continue;
          }
          // Re-check the conversation key and genId right before writing the canvas (nothing awaits in between).
          const preWrite = checkGenAndSession();
          if (preWrite && preWrite.ok === false) return preWrite;
          const c = document.createElement('canvas');
          c.width = target.naturalWidth; c.height = target.naturalHeight;
          c.getContext('2d').drawImage(target, 0, 0);
          if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id changed before the canvas write; refusing to store another run's image" };
          window.__geminiCoverPng = c.toDataURL('image/png');
          window.__geminiCoverGenId = EXPECTED;
          return { ok: true, w: c.width, h: c.height, len: window.__geminiCoverPng.length, origin: location.origin, genId: window.__geminiCoverGenId, attribution: isGenAlt(target) ? 'generated-alt' : 'response-container' };
        }
        const imgs = [...document.querySelectorAll('img')].filter(qualifying);
        if (imgs.length) sawNewImage = true;
        if (pollLeft() <= 0) break;
        await sleep(Math.min(1000, pollLeft()));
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
    if (last.code === 'conversation_switched') return { ok: false, pending: false, terminal: true, stage: "attribution_unverified", code: "conversation_switched", attribution: "unverified", needsHuman: true, error: CONVERSATION_SWITCHED_ERROR, waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
    if (last.code === 'ambiguous_replies') return { ok: false, pending: false, terminal: true, stage: "attribution_unverified", code: "ambiguous_replies", attribution: "unverified", needsHuman: true, error: "multiple new model replies appeared since the pre-click baseline; refusing to guess which one belongs to this run — check the tab manually", replies: last.replies, waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
    if (last.code === 'attribution_unverified') return { ok: false, pending: false, terminal: true, stage: "attribution_unverified", code: "unconfirmed_reply", attribution: "unverified", needsHuman: true, error: "no single new model reply could be attributed to this run (the pre-click reply baseline is missing or the image is not in a new post-click reply); refusing to guess — check the tab manually", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
    return { ok: false, stage: last.code === 'genid' ? 'genid_mismatch' : (last.code === 'origin' ? 'origin' : 'baseline'), error: last.error, expectedGenId: last.expected, actualGenId: last.actual, origin: last.origin, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
  }
  if (!last || typeof last !== "object" || last.err) {
    return { ok: false, pending: true, transient: true, error: "temporary browser tool error (raw tool text withheld)", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
  }
}
return { ok: false, pending: true, code: "timeout", stillRunning: !!(last && last.stillRunning), attribution: (last && last.attribution) || "none", waitedMs: Date.now() - t0, tabId, browser: BROWSER, toolPrefix: TOOL_PREFIX };
