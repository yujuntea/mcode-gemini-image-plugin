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
- **页面细节**：直达 `https://gemini.google.com/image`（不要从 `/app` 菜单绕）。输入框 aria-label 为 `为 Gemini 输入提示`（2026-12-26 复核未变）。「宽高比」按钮在输入提示词后才出现；选完比例后「发送」ref 会变，所以用页面内 DOM 点击（带快照 ref 兜底），不跨工具传 ref。
- **取图方式**：生成图是 `blob:` URL。用 canvas `toDataURL` 存 `window.__geminiCoverPng` 后按 **58000 字符切片、`maxChars: 60000`** 在 `run_code` 内循环取回。**不要点页面「下载」按钮**（实测 `~/Downloads` 不落文件）；**不要在页面内 fetch 本地 HTTP 接收服务**（HTTPS 页调 `http://127.0.0.1` 被拦报 `Failed to fetch`）。
- **标签页纪律**：只操作本 Skill 的 `GROUP_TASK` 标签组里的标签。`group_done` **不能传 `task`**（传 `{ groupId }` 或 `{}`）。

## 提示词模板（公众号封面实测好用）

要点：16:9 + 中间横向安全带（上下各留约 12% 空白便于裁 2.35:1）→ 主标题 + 副标题 → ≤4 张磨砂玻璃卡片（每张只有名称、一行小字、一个超大数字、单位、价格，第 k 张金色高亮）→ 风格与禁止项。**数字必须与正文口径一致。**

```text
为微信公众号技术文章设计一张 16:9 横版封面海报，关键信息放在画面中间横向安全带（上下各留约 12% 空白，便于裁成 2.35:1）。深蓝到黑的渐变背景，细网格纹理和柔和蓝紫光晕。画面正中大标题「<主标题>」（白色粗体大字），标题下一行小字副标题「<副标题>」。标题下方并排 <N> 张半透明磨砂玻璃卡片，自左至右依次：① 顶部「<名称>」、中间小字「<说明>」、超大数字「<数字>」、单位「<单位>」、底部「<价格>」；②……。第 <k> 张卡片用暖金色高亮描边作为视觉焦点。风格：干净、专业、信息图海报感、科技感、高对比；中文与数字清晰锐利、排版对齐、不重叠、无错别字；不要多余装饰文字、不要 logo、不要水印。
```

非公众号封面：改提示词的比例/用途说明，并在第 3 段传 `mode: "raw"`（只落原图 `cover.png`，不裁 2.35:1）。

## 第 1 段 `run_code`：打开工作台 → 输入提示词 → 选比例并发送（约 10–20 秒返回，不等图）

在 `run_code` 参数里传 `inputs: { prompt: "完整提示词", aspectRatio: "16:9", groupTask: "Gemini 封面生成" }`（后两个可省略，有默认值）。代码原样运行：

```js
const PROMPT = inputs.prompt;
const ASPECT = inputs.aspectRatio || "16:9";
const GROUP_TASK = inputs.groupTask || "Gemini 生图";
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
const gs = await mb("group_status")({ task: GROUP_TASK, autoCreate: true });
const gsOut = gs.output || "";
const gm = gsOut.match(/groupId (\d+)/);
const groupId = gm ? Number(gm[1]) : undefined;
const existM = gsOut.match(/• tabId (\d+):[^\n]*\(https:\/\/gemini\.google\.com\//);
let tabId = existM ? Number(existM[1]) : null;
if (tabId) {
  await mb("goto")({ tabId, url: "https://gemini.google.com/image" });
} else {
  const opened = await mb("tab_open")({ url: "https://gemini.google.com/image", task: GROUP_TASK });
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
  typedOk = !t.isError;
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
    const findBtn = (pred) => [...document.querySelectorAll('button, [role=button]')].find(b => vis(b) && pred(b));
    const label = (b) => ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).trim();
    const aspectBtn = findBtn(b => label(b).includes('宽高比') || /Aspect/i.test(b.getAttribute('aria-label') || ''));
    let ratioOk = false;
    if (aspectBtn) {
      aspectBtn.click();
      for (let i = 0; i < 25 && !ratioOk; i++) {
        await sleep(100);
        const items = [...document.querySelectorAll('[role="menuitemradio"], [role="menuitem"], li, button')].filter(vis);
        const it = items.find(e => { const t = (e.getAttribute('aria-label') || e.innerText || '').trim(); return t === want || t.startsWith(want + ' '); });
        if (it) { it.click(); ratioOk = true; }
      }
    }
    await sleep(700);
    if ([...document.querySelectorAll('[role="menu"]')].some(vis)) { document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', keyCode: 27, bubbles: true })); await sleep(200); }
    const findSend = () => findBtn(b => { const a = (b.getAttribute('aria-label') || '').trim(); return a === '发送' || a === 'Send' || a.includes('发送'); });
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
  const sendRef = (s2.match(/\[(e\d+)\][^\n]*button[^\n]*"发送"/) || [])[1];
  if (sendRef) { await mb("click")({ tabId, ref: sendRef }); fallbackClicked = true; }
}
const submitted = !!(setup && setup.sent) || fallbackClicked;
return { ok: submitted, submitted, ratioOk: !!(setup && setup.ratioOk), tabId, groupId, ms: Date.now() - t0 };
```

若 `submitted: false`：用 `snapshot` 查看该 `tabId` 页面状态（可能是页面未加载完或按钮文案改版），手动补点发送后再跑第 2 段；不要原样重跑第 1 段以免重复提交。

## 第 2 段 `run_code`：等图并转 dataURL（幂等可续等；务必给 `run_code` 传 `timeout_ms: 360000`）

传入 `inputs: { tabId: 第1段返回的tabId }`。每次 `evaluate` 只轮询 18 秒（远低于 90s 工具超时），累计最多等约 280 秒。若返回 `pending: true`（Gemini 排队慢），**原样再运行一次本段**即可继续等（基线 `__geminiBaseSrcs` 已在提交前保存，不会误拿旧图，也不会重复发提示词）。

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
      const base = window.__geminiBaseSrcs || new Set();
      const tStart = Date.now();
      while (Date.now() - tStart < 18000) {
        const cands = [...document.querySelectorAll('img')].filter(i => i.src && !base.has(i.src) && i.naturalWidth >= 800 && i.getBoundingClientRect().width > 100);
        if (cands.length) {
          const target = cands[cands.length - 1];
          try { await target.decode(); } catch (e) {}
          const c = document.createElement('canvas');
          c.width = target.naturalWidth; c.height = target.naturalHeight;
          c.getContext('2d').drawImage(target, 0, 0);
          window.__geminiCoverPng = c.toDataURL('image/png');
          return { ok: true, w: c.width, h: c.height, len: window.__geminiCoverPng.length, url: location.href };
        }
        await sleep(1000);
      }
      const stillRunning = [...document.querySelectorAll('button')].some(b => b.offsetParent && (b.getAttribute('aria-label')||'').includes('停止回答'));
      return { ok: false, stillRunning, tail: document.body.innerText.slice(-240) };
    })()`,
  }));
  if (last && last.ok) return { ok: true, w: last.w, h: last.h, len: last.len, waitedMs: Date.now() - t0, url: last.url, tabId };
  if (last && last.err) return { ok: false, error: last.err, tabId };
}
return { ok: false, pending: true, stillRunning: !!(last && last.stillRunning), tail: last ? last.tail : null, waitedMs: Date.now() - t0, tabId };
```

若 `stillRunning: false` 且连续两次返回都没有新图：看 `tail` 文本判断是审核拒图（修改提示词换措辞重跑第 1 段）还是页面异常。

## 第 3 段 `run_code`：循环取回分片 → 解码落盘并裁剪

传入 `inputs: { tabId: 上面同一个tabId, outDir: 目标图片目录绝对路径, mode: "wechat", scriptPath: cover_tools.py 的绝对路径 }`（`scriptPath` 从本 `SKILL.md` 所在目录拼出；`mode` 缺省 `"wechat"` 生成 `cover.png`、`cover.jpg`、`cover_900x383.jpg`；普通配图传 `"raw"` 只落 `cover.png`，可用 `prefix` 改文件名前缀）。

```js
const tabId = inputs.tabId;
const outDir = inputs.outDir;
const mode = inputs.mode || "wechat";
const prefix = inputs.prefix || "cover";
const scriptPath = inputs.scriptPath;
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
const total = Number(unwrap(await mb("evaluate")({ tabId, expression: "(window.__geminiCoverPng || '').length", maxChars: 200 }))) || 0;
if (!total) return { ok: false, error: "window.__geminiCoverPng is empty on tab " + tabId };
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
const tmpB64 = `/tmp/gemini_cover_${Date.now()}.txt`;
await tools.write({ path: tmpB64, content: full });
const run = await tools.bash({
  command: `python3 ${JSON.stringify(scriptPath)} --b64 ${JSON.stringify(tmpB64)} --out-dir ${JSON.stringify(outDir)} --mode ${JSON.stringify(mode)} --prefix ${JSON.stringify(prefix)}; rc=$?; rm -f ${JSON.stringify(tmpB64)}; exit $rc`,
});
const out = run.output || "";
const line = out.split("\n").filter((l) => l.trim().startsWith("{")).pop() || "{}";
let parsed;
try { parsed = JSON.parse(line); } catch (e) { parsed = { ok: false, raw: out.slice(0, 500) }; }
return { ok: parsed.ok === true && run.data?.exitCode === 0, result: parsed, charCount: full.length };
```

## 视觉核对（必做）与写入文章

1. **核对文字与裁切**：
   - 主模型能直接看图：用 `read` 读 `<outDir>/<prefix>.jpg`（或 900×383 版），逐字核对标题、每张卡片数字与价格、以及裁切安全区。
   - 主模型不能内联读图（`read` 提示不支持该模态）：**先加载 `mcode-tools-master` skill**（凡跑 `mcode-tools` 命令前必须先加载），再执行 `mcode-tools upload_temp_url <图片路径>` 拿 `temp_url`，然后 `mcode-tools connector call connector__matrix__describe_images --args-file <json>`（参数结构 `{"image_info":[{"url":"<temp_url>","prompt":"逐字核对标题/副标题/每张卡片名称与数字/价格是否有错别字，2.35:1 裁切后是否有文字被切"}]}`）核对。
   - 核对不通过：优先用下面「局部改图」只改错的那处数字/文字，或改提示词重跑三段。
2. **公众号封面写入 `article.md`**：
   - 在 `# 一级标题` **下一行**插入独立成行的 `![封面：<内容概括>](images/cover.jpg)`（不要用 HTML 注释）。
   - 之后运行 `python3 ~/.agents/skills/wechat-publish/scripts/transform.py articles/<slug> --author <作者>`（若用户自定义过摘要/作者参数沿用原参数），`report.json` 的 `cover` 应为 `images/cover.jpg`，`warnings` 为空。
3. **收尾关闭本插件标签组**：确认用户不需要在浏览器里继续看时，调 `group_done(groupId ? { groupId } : {})`（`groupId` 用第 1 段返回值），只关本组不动用户其它标签。

## 局部改图（基于已有封面改字/换色，避免整张重抽）

1. 在已生成的会话页上传参考图：先 `evaluate` 查隐藏 `input[type=file]` 或 `locate` 找「上传照片」按钮得到 ref，用 `mcp__mcode-browser__attach_files({ tabId, ref, paths: ["<已有封面绝对路径>"] })` 挂载；`evaluate` 轮询确认缩略图已出现。
2. 在**同一个标签页**发送改图指令（`locate` + `type` 输入如「保持这张封面版式、配色和其它文字完全不变，只把第 3 张卡片的数字 X 改为 Y，输出 16:9 图片」）。
3. 点发送前在同一 `evaluate` 里把 `window.__geminiBaseSrcs` 更新为当前页所有 `img.src` 的集合、`window.__geminiCoverPng = null`，然后点「发送」（可复用第 1 段第 2 个 `evaluate` 里除选宽高比外的逻辑）。随后**直接跑第 2 段**（幂等等新图）→ **第 3 段**落盘（想保留上一版对比就先改 `prefix` 或备份旧文件）。
