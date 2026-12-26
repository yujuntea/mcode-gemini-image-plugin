---
name: gemini-image
description: "通过 Gemini 网页版（Nano Banana 3）在用户已登录的 Chrome 中生成封面、海报、信息图或基于参考图改图，消耗 Google 订阅额度而非 API Key。当用户要求「用 Gemini 生成封面 / 用 Gemini 画海报或信息图 / Nano Banana 生图 / 给文章用 Gemini 配图 / 用 Gemini 改图」时使用；不用于纯文字问答或用户明确指定 MiniMax 自带生图的场景。"
---

# Gemini 网页版生图（三段脚本化 · 走订阅额度 · 零 API 费）

用 `mcode-browser` 驱动用户 Chrome 里已登录的 Gemini 图片工作台（`https://gemini.google.com/image`），按 **提交 → 等图 → 取图裁剪** 三段 `run_code` 跑完，不拆成十几轮逐步 `locate` / `snapshot` 往返。三段职责单一、超时可控、续等幂等。

## 硬边界与避坑（2026-12 实测，务必遵守）

- **两个超时别撞上**：`run_code` 宿主沙箱默认 120 秒超时（第 2 段等待时须给 `run_code` 传 `timeout_ms: 360000`）；`mcp__mcode-browser__evaluate` 单次宿主超时约 **90 秒**——因此**每个 `evaluate` 里的页面轮询不得超过 20 秒**，长等待放在 `run_code` 循环里串行调多次短 `evaluate`。
- **`run_code` 沙箱没有 `setTimeout`**：等待必须放在页面 `evaluate` 的 `new Promise(r => setTimeout(...))` 里执行（模板中的 `sleepInPage` 已封装）。
- **出图可能排队数分钟**：实测快时约 40 秒，慢时排队超过 4 分钟。第 2 段设计成**幂等可重入**：没等到就返回 `pending: true`，原样再跑一次第 2 段即可续等，**不会重复发送提示词、不会多扣生图额度**。
- **脚本路径（第 3 段必传）**：`cover_tools.py` 在本 `SKILL.md` 同目录的 `scripts/cover_tools.py`。调用第 3 段时通过 `inputs.scriptPath` 传入它的绝对路径——从本技能加载信息的 `Location:` 字段拿到本 `SKILL.md` 的绝对路径，取所在目录拼接 `scripts/cover_tools.py` 即可（自动适配本地、插件市场或 Git 导入等不同安装目录，不要写死路径）。依赖 `python3` 与 Pillow。
- **维护回归自检（仅修改本 Skill 或脚本后手动跑，正常生图流程不执行）**：运行同目录脚本 `python3 <本 SKILL.md 所在目录>/scripts/regression_test.py`（相对本 SKILL.md 路径为 `scripts/regression_test.py`）——离线抽取本 SKILL 第 3 段 JS 模板实测含字面量 `$HOME`、反引号、`$()`、单引号的目录/前缀参数在真 bash 下原样传入且不执行命令，并测宽图/16:9/方图裁剪比例；输出 `PASS` 且退出码为 0 才算通过。
- **页面细节**：直达 `https://gemini.google.com/image`（不要从 `/app` 菜单绕）。输入框 aria-label 为 `为 Gemini 输入提示`（2026-12-26 复核未变）。「宽高比」按钮在输入提示词后才出现；选完比例后「发送」ref 会变，所以用页面内 DOM 点击（带快照 ref 兜底），不跨工具传 ref。界面文案按中文 Gemini 适配（英文界面 `locate`/停止状态判断可能退化，按 `submitted:false`/`pending` 指引人工补点处理）。
- **取图方式**：生成图是 `blob:` URL。用 canvas `toDataURL` 存 `window.__geminiCoverPng` 后按 **58000 字符切片、`maxChars: 60000`** 在 `run_code` 内循环取回。**不要点页面「下载」按钮**（实测 `~/Downloads` 不落文件）；**不要在页面内 fetch 本地 HTTP 接收服务**（HTTPS 页调 `http://127.0.0.1` 被拦报 `Failed to fetch`）。
- **标签页纪律**：本 Skill 面向 Google Chrome（第 1 段默认显式传 `browser: "chrome"` 绑定）。`GROUP_TASK` 仅用于标签组归属命名，**不视为本插件独占隔离组**（同名 `task` 可能与其它对话共享标签组，组内也可能有用户或别的任务开的页面）；只操作本轮返回/传入的 `tabId` 标签，收尾只用 `tab_close` 关本轮标签，**不用 `group_done` 整组关闭**。

## 提示词模板（公众号封面实测好用）

要点：16:9 + 中间横向安全带（上下各留约 12% 空白便于裁 2.35:1）→ 主标题 + 副标题 → ≤4 张磨砂玻璃卡片（每张只有名称、一行小字、一个超大数字、单位、价格，第 k 张金色高亮）→ 风格与禁止项。**数字必须与正文口径一致。**

```text
为微信公众号技术文章设计一张 16:9 横版封面海报，关键信息放在画面中间横向安全带（上下各留约 12% 空白，便于裁成 2.35:1）。深蓝到黑的渐变背景，细网格纹理和柔和蓝紫光晕。画面正中大标题「<主标题>」（白色粗体大字），标题下一行小字副标题「<副标题>」。标题下方并排 <N> 张半透明磨砂玻璃卡片，自左至右依次：① 顶部「<名称>」、中间小字「<说明>」、超大数字「<数字>」、单位「<单位>」、底部「<价格>」；②……。第 <k> 张卡片用暖金色高亮描边作为视觉焦点。风格：干净、专业、信息图海报感、科技感、高对比；中文与数字清晰锐利、排版对齐、不重叠、无错别字；不要多余装饰文字、不要 logo、不要水印。
```

非公众号封面：改提示词的比例/用途说明，并在第 3 段传 `mode: "raw"`（只落原图 `cover.png`，不裁 2.35:1）。

## 第 1 段 `run_code`：打开工作台 → 输入提示词 → 选比例并发送（约 10–20 秒返回，不等图）

在 `run_code` 参数里传 `inputs: { prompt: "完整提示词", aspectRatio: "16:9", groupTask: "Gemini 封面生成", browser: "chrome" }`（后三个可省略，有默认值；默认 `chrome` 显式绑定已登录 Chrome，确需 Edge 时可传 `"edge"`）。代码原样运行：

```js
const PROMPT = inputs.prompt;
const ASPECT = inputs.aspectRatio || "16:9";
const GROUP_TASK = inputs.groupTask || "Gemini 生图";
const BROWSER = inputs.browser || "chrome";
if (!PROMPT || typeof PROMPT !== "string") return { ok: false, stage: "validate", error: "inputs.prompt is required" };
if (!/^\d+:\d+$/.test(ASPECT)) return { ok: false, stage: "validate", error: "inputs.aspectRatio must look like 16:9" };
const GEN_ID = Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
const mb = (n) => tools["mcp__mcode-browser__" + n];
function unwrap(r) {
  if (r.isError) return { ok: false, err: (r.error && r.error.message) || String(r.output) };
  let v = (r.data && typeof r.data === "object" && "result" in r.data) ? r.data.result : r.data;
  if (v === undefined || v === null || (typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 0)) v = r.output;
  for (let i = 0; i < 3 && typeof v === "string"; i++) {
    const t = v.trim();
    if (t.startsWith("\"") || t.startsWith("{") || t.startsWith("[")) { try { v = JSON.parse(t); continue; } catch (e) {} }
    break;
  }
  return v;
}
const t0 = Date.now();
const gs = await mb("group_status")({ task: GROUP_TASK, autoCreate: true, browser: BROWSER });
const gsOut = gs.output || "";
const gm = gsOut.match(/groupId (\d+)/);
const groupId = gm ? Number(gm[1]) : undefined;
const existM = gsOut.match(/• tabId (\d+):[^\n]*\(https:\/\/gemini\.google\.com\//);
let tabId = existM ? Number(existM[1]) : null;
if (tabId) {
  await mb("goto")({ tabId, url: "https://gemini.google.com/image" });
} else {
  const opened = await mb("tab_open")({ url: "https://gemini.google.com/image", task: GROUP_TASK, browser: BROWSER });
  const m = (opened.output || "").match(/tabId (\d+)/);
  tabId = m ? Number(m[1]) : null;
}
if (!tabId) return { ok: false, stage: "open" };
const sleepInPage = async (ms) => { await mb("evaluate")({ tabId, expression: `new Promise(r => setTimeout(() => r(true), ${ms}))`, maxChars: 50 }); };
await sleepInPage(1500);

let ref = null;
try {
  const loc = await mb("locate")({ tabId, query: "为 Gemini 输入提示", limit: 5 });
  const rm = String((loc.output || "") + JSON.stringify(loc.data || {})).match(/\[(e\d+)\]|"ref"\s*:\s*"(e\d+)"|ref=(e\d+)/);
  if (rm) ref = rm[1] || rm[2] || rm[3];
} catch (e) {}
let typedOk = false;
if (ref) {
  const t = await mb("type")({ tabId, ref, text: PROMPT, clear: true });
  typedOk = !t.isError && !(typeof t.output === "string" && t.output.includes('Current value: ""'));
}
if (!typedOk) {
  await mb("evaluate")({
    tabId,
    maxChars: 300,
    expression: `(() => { const el = [...document.querySelectorAll('[contenteditable="true"],[role="textbox"]')].find(e => e.getBoundingClientRect().width > 0); if (!el) return false; el.focus(); document.execCommand('selectAll', false, null); document.execCommand('insertText', false, ${JSON.stringify(PROMPT)}); return true; })()`,
  });
}

const setup = unwrap(await mb("evaluate")({
  tabId,
  maxChars: 2000,
  expression: `(async () => {
    const sleep = (ms) => new Promise(r => setTimeout(r, ms));
    const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    const want = ${JSON.stringify(ASPECT)};
    window.__geminiBaseSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src));
    window.__geminiCoverPng = null;
    window.__geminiGenId = ${JSON.stringify(GEN_ID)};
    const findBtn = (pred) => [...document.querySelectorAll('button, [role=button]')].find(b => vis(b) && pred(b));
    const label = (b) => ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).trim();
    const aspectBtn = findBtn(b => label(b).includes('宽高比') || /Aspect/i.test(b.getAttribute('aria-label') || ''));
    let ratioOk = false;
    if (aspectBtn) {
      aspectBtn.click();
      for (let i = 0; i < 25 && !ratioOk; i++) {
        await sleep(100);
        const items = [...document.querySelectorAll('[role="menuitemradio"], [role="menuitem"], li, button')].filter(vis);
        const it = items.find(e => { const t = (e.getAttribute('aria-label') || e.innerText || '').trim(); return t.startsWith(want) && (t.length === want.length || !/[0-9:]/.test(t[want.length])); });
        if (it) { it.click(); ratioOk = true; }
      }
    }
    await sleep(700);
    if ([...document.querySelectorAll('[role="menu"]')].some(vis)) { document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', keyCode: 27, bubbles: true })); await sleep(200); }
    const findSend = () => findBtn(b => { const a = (b.getAttribute('aria-label') || '').trim(); return a === '发送' || /^Send(\\s|$)/i.test(a) || a.includes('发送'); });
    let sendBtn = findSend();
    for (let i = 0; i < 20 && (!sendBtn || sendBtn.disabled || sendBtn.getAttribute('aria-disabled') === 'true'); i++) { await sleep(200); sendBtn = findSend(); }
    let sent = false;
    if (sendBtn && !sendBtn.disabled && sendBtn.getAttribute('aria-disabled') !== 'true') { sendBtn.click(); sent = true; }
    return { ratioOk, sent, url: location.href };
  })()`,
}));

let fallbackClicked = false;
if (!setup || !setup.sent) {
  const snap2 = await mb("snapshot")({ tabId, filter: "all", maxChars: 12000 });
  const s2 = snap2.output || "";
  const sendLine = s2.split("\n").find((l) => /\[(e\d+)\][^\n]*button[^\n]*"发送"/.test(l) && !/\bdisabled\b/.test(l));
  const sendRef = sendLine ? (sendLine.match(/\[(e\d+)\]/) || [])[1] : undefined;
  if (sendRef) {
    const fc = await mb("click")({ tabId, ref: sendRef });
    fallbackClicked = !!(fc && !fc.isError);
  }
}
const submitted = !!(setup && setup.sent) || fallbackClicked;
const ratioOk = !!(setup && setup.ratioOk);
return { ok: submitted && ratioOk, submitted, ratioOk, genId: GEN_ID, tabId, groupId, ms: Date.now() - t0 };
```

返回状态口径与处置：
- `ok` 只有在 `submitted && ratioOk` 时才为 `true`。
- 若 `submitted: false`：用 `snapshot` 查看该 `tabId` 页面状态（可能是页面未加载完、输入未生效或按钮文案改版），确认提示词仍在输入框后手动补点发送，成功后再跑第 2 段；**不要原样重跑第 1 段以免重复提交**。
- 若 `submitted: true` 但 `ratioOk: false`：提示词**已经发出**，不要重跑第 1 段（会重复扣生图额度）。用 `snapshot`/`locate` 手动在页面上补选目标宽高比（若图已按错误比例生成，先看图比例是否仍满足裁切安全带再决定是否重抽）。
- 若该标签组已有标签页正在跑上一轮任务（第 2 段还没取到图或第 3 段还没落盘），先把上一轮第 2/3 段跑完再发起新第 1 段——第 1 段复用已有标签页 `goto` 回 `/image` 会清空该页 `window` 里的基线与未取回的图。

## 第 2 段 `run_code`：等图并转 dataURL（幂等可续等；务必给 `run_code` 传 `timeout_ms: 360000`）

传入 `inputs: { tabId: 第1段返回的tabId }`。每次 `evaluate` 只轮询 18 秒（远低于 90s 工具超时），累计最多等约 280 秒。若返回 `pending: true`（Gemini 排队慢），**原样再运行一次本段**即可继续等（基线 `__geminiBaseSrcs` 已在提交前保存，不会误拿旧图，也不会重复发提示词）。若返回带 `transient: true` 的 `pending: true`（遇到一次可恢复异常或返回解析异常），间隔几秒后重跑本段；连续 3 次 `transient: true` 则先 `snapshot` 查标签页状态。若报 `baseline __geminiBaseSrcs missing`（页面刷新或整页跳转导致基线丢失），不要继续等，先确认上一次提示词是否已出图，避免重复扣额度后再决定是否重跑第 1 段。

```js
const tabId = inputs.tabId;
const MAX_WAIT_MS = inputs.maxWaitMs || 280000;
const mb = (n) => tools["mcp__mcode-browser__" + n];
function unwrap(r) {
  if (r.isError) return { ok: false, err: (r.error && r.error.message) || String(r.output) };
  let v = (r.data && typeof r.data === "object" && "result" in r.data) ? r.data.result : r.data;
  if (v === undefined || v === null || (typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 0)) v = r.output;
  for (let i = 0; i < 3 && typeof v === "string"; i++) {
    const t = v.trim();
    if (t.startsWith("\"") || t.startsWith("{")) { try { v = JSON.parse(t); continue; } catch (e) {} }
    break;
  }
  return v;
}
const t0 = Date.now();
let last = null;
while (Date.now() - t0 < MAX_WAIT_MS) {
  last = unwrap(await mb("evaluate")({
    tabId,
    maxChars: 1500,
    expression: `(async () => {
      const sleep = (ms) => new Promise(r => setTimeout(r, ms));
      if (!window.__geminiBaseSrcs) return { ok: false, fatal: true, error: "baseline __geminiBaseSrcs missing (page reloaded or navigated); re-run stage 1" };
      const base = window.__geminiBaseSrcs;
      const tStart = Date.now();
      while (Date.now() - tStart < 18000) {
        const cands = [...document.querySelectorAll('img')].filter(i => i.src && !base.has(i.src) && !(i.alt || '').includes('预览图') && i.naturalWidth >= 800 && i.getBoundingClientRect().width > 100);
        if (cands.length) {
          const target = cands[cands.length - 1];
          try { await target.decode(); } catch (e) {}
          const c = document.createElement('canvas');
          c.width = target.naturalWidth; c.height = target.naturalHeight;
          c.getContext('2d').drawImage(target, 0, 0);
          window.__geminiCoverPng = c.toDataURL('image/png');
          window.__geminiCoverGenId = window.__geminiGenId || null;
          return { ok: true, w: c.width, h: c.height, len: window.__geminiCoverPng.length, url: location.href, genId: window.__geminiCoverGenId };
        }
        await sleep(1000);
      }
      const stillRunning = [...document.querySelectorAll('button')].some(b => { const a = b.getAttribute('aria-label') || ''; return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
      return { ok: false, stillRunning, tail: document.body.innerText.slice(-240) };
    })()`,
  }));
  if (last && typeof last === "object" && last.ok) return { ok: true, w: last.w, h: last.h, len: last.len, genId: last.genId, waitedMs: Date.now() - t0, url: last.url, tabId };
  if (last && typeof last === "object" && last.fatal) return { ok: false, error: last.error, tabId };
  if (!last || typeof last !== "object" || last.err) {
    return { ok: false, pending: true, transient: true, error: (last && last.err) || "unexpected evaluate result", waitedMs: Date.now() - t0, tabId };
  }
}
return { ok: false, pending: true, stillRunning: !!(last && last.stillRunning), tail: last ? last.tail : null, waitedMs: Date.now() - t0, tabId };
```

若 `stillRunning: false` 且连续两次返回都没有新图：看 `tail` 文本判断是审核拒图（修改提示词换措辞重跑第 1 段）还是页面异常。

## 第 3 段 `run_code`：循环取回分片 → 解码落盘并裁剪

建议给 `run_code` 传 `timeout_ms: 360000`（2K/4K 大图 PNG 分片可能有几百片，默认 120 秒超时偏紧）。传入 `inputs: { tabId: 上面同一个tabId, outDir: 目标图片目录绝对路径, mode: "wechat", scriptPath: cover_tools.py 的绝对路径, genId: 第1段或第2段返回的genId（可选，建议传） }`（`scriptPath` 从本 `SKILL.md` 所在目录拼出；`mode` 缺省 `"wechat"` 生成 `cover.png`、`cover.jpg`、`cover_900x383.jpg`；普通配图传 `"raw"` 只落 `cover.png`，可用 `prefix` 改文件名前缀）。传了 `genId` 时会校验页面上的图确实属于本轮生成，不一致直接报错而不落盘。

```js
const tabId = inputs.tabId;
const outDir = inputs.outDir;
const mode = inputs.mode || "wechat";
const prefix = inputs.prefix || "cover";
const scriptPath = inputs.scriptPath;
if (!tabId || !outDir) return { ok: false, error: "inputs.tabId and inputs.outDir are required" };
if (!scriptPath) return { ok: false, error: "inputs.scriptPath is required" };
const mb = (n) => tools["mcp__mcode-browser__" + n];
function unwrap(r) {
  if (r.isError) throw new Error(JSON.stringify(r.error || r.output));
  let v = (r.data && typeof r.data === "object" && "result" in r.data) ? r.data.result : r.data;
  if (v === undefined || v === null || (typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 0)) v = r.output;
  for (let i = 0; i < 3 && typeof v === "string"; i++) {
    const t = v.trim();
    if (t.startsWith("\"") || t.startsWith("{")) { try { v = JSON.parse(t); continue; } catch (e) {} }
    break;
  }
  return v;
}
const metaRaw = unwrap(await mb("evaluate")({ tabId, expression: "JSON.stringify({ len: (window.__geminiCoverPng || '').length, genId: window.__geminiCoverGenId || null })", maxChars: 500 }));
const metaObj = typeof metaRaw === "string" ? JSON.parse(metaRaw) : metaRaw;
const total = Number(metaObj && metaObj.len) || 0;
if (!total) return { ok: false, error: "window.__geminiCoverPng is empty on tab " + tabId };
if (inputs.genId && (!metaObj || metaObj.genId !== inputs.genId)) {
  return { ok: false, error: "genId mismatch on tab " + tabId + " (stale or other run's image)", expectedGenId: inputs.genId, actualGenId: metaObj && metaObj.genId };
}
const STEP = 58000;
const parts = [];
for (let off = 0; off < total; off += STEP) {
  const s = unwrap(await mb("evaluate")({ tabId, expression: `window.__geminiCoverPng.slice(${off}, ${off + STEP})`, maxChars: 60000 }));
  if (typeof s !== "string" || s.length !== Math.min(STEP, total - off)) {
    return { ok: false, error: `chunk length mismatch at ${off}`, got: typeof s === "string" ? s.length : typeof s };
  }
  parts.push(s);
}
const full = parts.join("");
if (full.length !== total || !full.startsWith("data:image")) return { ok: false, error: "assembled dataURL invalid", length: full.length, expected: total };
const tmpB64 = `/tmp/gemini_cover_${Date.now()}_${Math.random().toString(36).slice(2, 8)}.txt`;
let run;
// Bash 参数统一用单引号转义（不要用 JSON.stringify：双引号内 $HOME、反引号、$() 仍会被 shell 展开或执行）
const shq = (s) => "'" + String(s).replace(/'/g, "'\\''") + "'";
try {
  const wr = await tools.write({ path: tmpB64, content: full });
  if (wr && wr.isError) return { ok: false, error: "write temp b64 failed", detail: String(wr.output || "") };
  run = await tools.bash({
    command: `python3 ${shq(scriptPath)} --b64 ${shq(tmpB64)} --out-dir ${shq(outDir)} --mode ${shq(mode)} --prefix ${shq(prefix)}`,
  });
} finally {
  await tools.bash({ command: `rm -f ${shq(tmpB64)}` });
}
const out = (run && run.output) || "";
const line = out.split("\n").filter((l) => l.trim().startsWith("{")).pop() || "{}";
let parsed;
try { parsed = JSON.parse(line); } catch (e) { parsed = { ok: false, raw: out.slice(0, 500) }; }
return { ok: !!(parsed.ok === true && run && !run.isError && run.data?.exitCode === 0), result: parsed, charCount: full.length };
```

## 视觉核对（必做）与写入文章

1. **核对文字与裁切**：
   - 主模型能直接看图：用 `read` 读 `<outDir>/<prefix>.jpg`（或 900×383 版；`mode:"raw"` 时读 `<outDir>/<prefix>.png`），逐字核对标题、每张卡片数字与价格、以及裁切安全区。
   - 主模型不能内联读图（`read` 提示不支持该模态）：**先加载 `mcode-tools-master` skill**（凡跑 `mcode-tools` 命令前必须先加载），再执行 `mcode-tools upload_temp_url <图片路径>` 拿 `temp_url`，然后 `mcode-tools connector call connector__matrix__describe_images --args-file <json>`（参数结构 `{"image_info":[{"url":"<temp_url>","prompt":"逐字核对标题/副标题/每张卡片名称与数字/价格是否有错别字，2.35:1 裁切后是否有文字被切"}]}`）核对。
   - 核对不通过：优先用下面「局部改图」只改错的那处数字/文字，或改提示词重跑三段。
2. **公众号封面写入 `article.md`（仅在写公众号文章且工作区有 `article.md` 时做）**：
   - 以第 3 段返回的 `result.files` 中**实际生成的封面大图 JPG**（即 `files` 里扩展名为 `.jpg` 且 `w` 为 `2400`（封面大图固定宽 2400，小图宽为 900）的那条记录，其 `file` 字段就是绝对路径）为准，计算它相对该 `article.md` 所在目录的相对路径 `relCover`（路径分隔符统一为正斜杠 `/`；可用 `python3 -c "import os,sys;print(os.path.relpath(sys.argv[1],sys.argv[2]))" <封面大图绝对路径> <article.md所在目录>` 得到相对路径）。建议第 3 段 `outDir` 直接传 `article.md` 同级目录下的 `images/`。
   - 在 `# 一级标题` **下一行**插入独立成行的 `![封面：<内容概括>](<relCover>)`：默认前缀 `cover` 且 `outDir` 为同级 `images/` 时即 `![封面：<内容概括>](images/cover.jpg)`；自定义前缀（如 `poster`）时写 `![封面：<内容概括>](images/poster.jpg)`，**不要写死 `images/cover.jpg`**，也不要用 HTML 注释。
   - 转换脚本属于另一个独立的 `wechat-publish` 技能，**不在本插件包内**：仅当 `test -f ~/.agents/skills/wechat-publish/scripts/transform.py` 且目标存在 `articles/<slug>/article.md` 时，才运行 `python3 ~/.agents/skills/wechat-publish/scripts/transform.py articles/<slug> --author <作者>`（若用户自定义过摘要/作者参数沿用原参数），并核对 `report.json` 的 `cover` 为 `images/cover.jpg`（注意：`transform.py` 会把封面统一重命名为 `cover` 存进它自己的输出目录 `<article>/wechat/images/` 下，`report.json` 里的 `cover` 是相对其 `wechat` 输出目录的路径，与源封面文件名无关，因此这里核对固定值即可，不要和相对 `article.md` 的 `relCover` 比较相等）、`warnings` 为空；脚本不存在时直接跳过此步（封面图片本身已生成完毕，不算失败，可提示用户手动发布）。
3. **收尾只关本轮使用的标签（不整组关闭）**：先确认用户不需要在浏览器里继续看结果图；需要清理时，只关闭本轮使用的那一个标签（第 1 段返回的 `tabId`，或局部改图传入的 `tabId`）——调用 MCP 工具 `mcp__mcode-browser__tab_close`（参数 `{ tabId }`；在 `run_code` 内调用写 `await tools["mcp__mcode-browser__tab_close"]({ tabId })`）。**不要调用 `group_done` 整组关闭**：标签组可能与其它对话共享或含有用户的其它页面；只关本轮使用的标签，组内其它页面和用户想保留的标签一律保留。用户说想保留结果页时不调用 `tab_close`。

## 局部改图（基于已有封面改字/换色，避免整张重抽）

实测结论（2026-12-26）：
- 页面上「上传照片」按钮（`<button class="start-card-upload-button">`）**不能**直接传给 `attach_files`（会报 `not an <input type="file"> and has no associated file input`）。真正收图片的是隐藏的 `input[type=file][accept*="image"]`，外层 `.hidden-uploader` 带 `aria-hidden="true"` 导致它拿不到快照 ref。正确做法是先临时去掉该父容器的 `aria-hidden` 并展开尺寸，`snapshot` 拿到 `file` ref 挂载后**立即恢复**，再轮询确认参考图缩略图出现。
- 发送后参考图在消息气泡里复用同一 `blob:` URL（已在 `__geminiBaseSrcs` 基线内，不会被第 2 段误当新图）；第 2 段也额外排除了 `alt` 含「预览图」的图。局部改图脚本沿用当前会话比例（要改比例请在改图提示词里写明）。

流程：在同一个已打开的 Chrome Gemini 会话标签页（或第 1 段返回的 `tabId`）里，依次跑（本步骤不新建标签组或标签页）：

1. **改图准备与提交** `run_code`：传入 `inputs: { tabId: 目标标签页id, refImagePath: 参考图绝对路径, prompt: "改图指令（如：保持这张封面版式、配色和其它文字完全不变，只把第 3 张卡片的数字 X 改为 Y，输出 16:9 图片）" }`。代码原样运行：

```js
const tabId = inputs.tabId;
const refImagePath = inputs.refImagePath;
const PROMPT = inputs.prompt;
if (!tabId || !refImagePath || typeof PROMPT !== "string" || !PROMPT) {
  return { ok: false, stage: "validate", error: "inputs.tabId, inputs.refImagePath, inputs.prompt are all required" };
}
const mb = (n) => tools["mcp__mcode-browser__" + n];
function unwrap(r) {
  if (r.isError) return { ok: false, err: (r.error && r.error.message) || String(r.output) };
  let v = (r.data && typeof r.data === "object" && "result" in r.data) ? r.data.result : r.data;
  if (v === undefined || v === null || (typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 0)) v = r.output;
  for (let i = 0; i < 3 && typeof v === "string"; i++) {
    const t = v.trim();
    if (t.startsWith("\"") || t.startsWith("{")) { try { v = JSON.parse(t); continue; } catch (e) {} }
    break;
  }
  return v;
}
const GEN_ID = "edit_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);

const un = unwrap(await mb("evaluate")({
  tabId, maxChars: 500,
  expression: `(() => {
    const inp = [...document.querySelectorAll('input[type=file]')].find(e => (e.accept || '').includes('image/'));
    if (!inp) return { ok: false, error: "image file input not found on page" };
    const wrap = inp.closest('.hidden-uploader') || inp.parentElement;
    window.__preUploadSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src));
    window.__tmpUploadEls = [inp, wrap].map(el => ({ el, css: el.style.cssText, ah: el.getAttribute('aria-hidden') }));
    wrap.removeAttribute('aria-hidden');
    wrap.style.cssText = 'display:block !important; visibility:visible !important; opacity:1 !important; width:220px !important; height:44px !important; position:fixed !important; left:12px !important; top:12px !important; z-index:2147483647 !important;';
    inp.style.cssText = 'display:block !important; visibility:visible !important; opacity:1 !important; width:200px !important; height:36px !important; position:relative !important; z-index:2147483647 !important;';
    return { ok: true };
  })()`,
}));
const restoreUpload = async () => {
  await mb("evaluate")({
    tabId, maxChars: 200,
    expression: `(() => { (window.__tmpUploadEls || []).forEach(({ el, css, ah }) => { el.style.cssText = css; if (ah === null) el.removeAttribute('aria-hidden'); else el.setAttribute('aria-hidden', ah); }); window.__tmpUploadEls = null; return true; })()`,
  });
};
if (!un || !un.ok) {
  await restoreUpload();
  return { ok: false, stage: "unhide", error: (un && (un.error || un.err)) || "unhide failed", tabId };
}

let attachOk = false, attachErr = "";
try {
  const snap = await mb("snapshot")({ tabId, filter: "interactive", maxChars: 25000 });
  const fileLine = String(snap.output || "").split("\n").find((l) => /\[(e\d+)\]\s+file\b/.test(l));
  const fileRef = fileLine ? (fileLine.match(/^\[(e\d+)\]/) || [])[1] : null;
  if (fileRef) {
    const at = await mb("attach_files")({ tabId, ref: fileRef, paths: [refImagePath] });
    attachOk = !at.isError;
    if (!attachOk) attachErr = String(at.output || (at.error && at.error.message) || "attach_files error");
  } else {
    attachErr = "file input ref not found in snapshot";
  }
} finally {
  await restoreUpload();
}
if (!attachOk) return { ok: false, stage: "attach", error: attachErr.slice(0, 300), tabId };

const thumbOk = unwrap(await mb("evaluate")({
  tabId, maxChars: 200,
  expression: `new Promise(res => { const t0 = Date.now(); const iv = setInterval(() => { const t = [...document.querySelectorAll('img')].find(i => i.src && i.src.startsWith('blob:') && i.naturalWidth >= 100 && (!window.__preUploadSrcs || !window.__preUploadSrcs.has(i.src))); if (t || Date.now() - t0 > 15000) { clearInterval(iv); res({ ok: !!t }); } }, 400); })`,
}));
if (!thumbOk || !thumbOk.ok) return { ok: false, stage: "thumb", error: "reference thumbnail did not appear within 15s; check file format", tabId };

let ref = null;
try {
  const loc = await mb("locate")({ tabId, query: "为 Gemini 输入提示", limit: 5 });
  const rm = String(loc.output || "").match(/\[(e\d+)\]/);
  if (rm) ref = rm[1];
} catch (e) {}
let typedOk = false;
if (ref) {
  const t = await mb("type")({ tabId, ref, text: PROMPT, clear: true });
  typedOk = !t.isError && !(typeof t.output === "string" && t.output.includes('Current value: ""'));
}
if (!typedOk) {
  const ie = await mb("evaluate")({
    tabId, maxChars: 300,
    expression: `(() => { const el = [...document.querySelectorAll('[contenteditable="true"],[role="textbox"]')].find(e => e.getBoundingClientRect().width > 0); if (!el) return false; el.focus(); document.execCommand('selectAll', false, null); document.execCommand('insertText', false, ${JSON.stringify(PROMPT)}); return true; })()`,
  });
  typedOk = !ie.isError && String(ie.output).trim() === "true";
}
if (!typedOk) return { ok: false, stage: "type", tabId, error: "failed to type edit prompt (reference image already attached; do not re-run blindly to avoid duplicate attach)" };

const setup = unwrap(await mb("evaluate")({
  tabId,
  maxChars: 2000,
  expression: `(async () => {
    const sleep = (ms) => new Promise(r => setTimeout(r, ms));
    const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    window.__geminiBaseSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src));
    window.__geminiCoverPng = null;
    window.__geminiGenId = ${JSON.stringify(GEN_ID)};
    const findBtn = (pred) => [...document.querySelectorAll('button, [role=button]')].find(b => vis(b) && pred(b));
    const findSend = () => findBtn(b => { const a = (b.getAttribute('aria-label') || '').trim(); return a === '发送' || /^Send(\\s|$)/i.test(a) || a.includes('发送'); });
    let sendBtn = findSend();
    for (let i = 0; i < 20 && (!sendBtn || sendBtn.disabled || sendBtn.getAttribute('aria-disabled') === 'true'); i++) { await sleep(200); sendBtn = findSend(); }
    let sent = false;
    if (sendBtn && !sendBtn.disabled && sendBtn.getAttribute('aria-disabled') !== 'true') { sendBtn.click(); sent = true; }
    return { sent, url: location.href, genId: window.__geminiGenId };
  })()`,
}));

let fallbackClicked = false;
if (!setup || !setup.sent) {
  const snap2 = await mb("snapshot")({ tabId, filter: "all", maxChars: 12000 });
  const s2 = snap2.output || "";
  const sendLine = s2.split("\n").find((l) => /\[(e\d+)\][^\n]*button[^\n]*"发送"/.test(l) && !/\bdisabled\b/.test(l));
  const sendRef = sendLine ? (sendLine.match(/\[(e\d+)\]/) || [])[1] : undefined;
  if (sendRef) {
    const fc = await mb("click")({ tabId, ref: sendRef });
    fallbackClicked = !!(fc && !fc.isError);
  }
}
const submitted = !!(setup && setup.sent) || fallbackClicked;
return { ok: submitted, submitted, genId: (setup && setup.genId) || GEN_ID, tabId };
```

若返回 `ok: false`：先看 `stage`（`unhide`/`attach`/`thumb` 尚未发送提示词，可在 `snapshot` 排查后处理；`type` 阶段参考图已挂但提示词可能未输入，先 `snapshot` 看输入框与页面状态再手动补输补发，不要盲目重跑本脚本以免重复挂图或重复扣费）。

2. **等图与落盘**：本脚本返回 `ok: true` 后，直接跑**第 2 段**（传同一个 `tabId`；若返回 `pending:true` 原样续跑）→ **第 3 段**（传 `tabId`、`outDir`、`scriptPath`、`genId: 本脚本返回的genId`）。
3. **防覆盖与核对**：想保留上一版对比时，第 3 段先换 `prefix`（如 `cover_v2`）或先备份旧文件；落盘后按上面「视觉核对」逐字核对目标数字确实已改、其它文字未被误改，最后按上面「收尾只关本轮使用的标签（不整组关闭）」规则处理（默认不动标签；用户确认看完需清理时只用 `mcp__mcode-browser__tab_close({ tabId })` 关该标签，不用 `group_done`）。
