---
name: gemini-image
description: "Generate covers, posters, infographics, or reference-image edits with the Gemini web app (Nano Banana 3) in the user's logged-in Chrome, spending Google subscription quota instead of an API key. Use when the user asks to generate a cover / poster / infographic with Gemini, to illustrate an article with Gemini, or to edit an image with Gemini (English or Chinese requests); not for plain text Q&A or when the user explicitly wants MiniMax built-in image generation. 通过 Gemini 网页版（Nano Banana 3）在用户已登录的 Chrome 中生成封面、海报、信息图或基于参考图改图，消耗 Google 订阅额度而非 API Key。当用户要求「用 Gemini 生成封面 / 用 Gemini 画海报或信息图 / Nano Banana 生图 / 给文章用 Gemini 配图 / 用 Gemini 改图」时使用；不用于纯文字问答或用户明确指定 MiniMax 自带生图的场景。"
---

# Gemini 网页版生图 / Gemini Web Image Generation（三段脚本化 · 走订阅额度 · 零 API 费）

用 `mcode-browser` 驱动用户 Chrome 里已登录的 Gemini 图片工作台（`https://gemini.google.com/image`），按 **提交 → 等图 → 取图裁剪** 三段 `run_code` 跑完，不拆成十几轮逐步 `locate` / `snapshot` 往返。三段职责单一、超时可控、续等幂等。

Drive the Gemini image workbench (`https://gemini.google.com/image`) in the user's logged-in Chrome with `mcode-browser`, in three `run_code` stages — **submit → wait for the image → fetch and crop** — instead of a dozen `locate` / `snapshot` round trips. Each stage has one job, a bounded timeout and idempotent re-entry. The UI matchers accept both the Chinese and the English Gemini UI (verified on the English UI on 2026-12-29).

## English guide (English Gemini UI / US users)

The Chinese sections below state the same rules in Chinese, and the four `run_code` code blocks are shared and language-neutral — run each block verbatim. Every UI matcher accepts both languages: prompt box `为 Gemini 输入提示` / `Enter a prompt for Gemini`, aspect ratio `宽高比` / `Aspect ratio`, send `发送` / `Send message`, stop `停止回答` / `Stop response`, uploaded-preview alt `预览图` / `preview` (verified on the English UI on 2026-12-29).

### Hard limits and pitfalls (measured 2026-12)

- **Two timeouts must not collide**: the `run_code` host sandbox times out after 120 s by default (pass `timeout_ms: 360000` for Stage 2); a single `mcp__mcode-browser__evaluate` call times out after about 90 s, so **never poll longer than 20 s inside one `evaluate`** — do long waits as several short `evaluate` calls from the `run_code` loop.
- **No `setTimeout` in the `run_code` sandbox**: wait inside a page `evaluate` (`new Promise(r => setTimeout(...))`); `sleepInPage` already wraps this.
- **Generation can queue for minutes**: about 40 s when fast, more than 4 minutes when queued. Stage 2 is **idempotent and re-entrant**: when it returns `pending: true`, re-run Stage 2 unchanged to keep waiting — it **never re-sends the prompt and never spends extra quota**.
- **Script path (required by Stage 3)**: `cover_tools.py` sits in `scripts/` next to this `SKILL.md`. Pass its absolute path as `inputs.scriptPath`, derived from the skill's `Location:` field (that directory + `scripts/cover_tools.py`; never hard-code a path, so local, marketplace and Git installs all work). Needs Python 3 (`python3`, falling back to `python`) and Pillow.
- **Maintenance regression self-check (only after editing this skill or its scripts; never part of a normal generation run)**: run `python3 <this SKILL.md's directory>/scripts/regression_test.py` (needs `node`, a Pillow-enabled `python3`, and a POSIX shell — the harness calls `/bin/bash`, so this maintenance self-check runs on macOS/Linux only, not on Windows). It extracts the 4 JS blocks, runs `node --check`, and executes the real `evaluate` expressions against an offline fake DOM for shell escaping and leading-hyphen prefixes, non-Gemini and genId refusals, shared-group isolation and explicit-`tabId` rules (including a member tab whose own title contains `tab group` / `groupId <N>`, which must stay reusable, and a user tab whose title does the same, which must stay rejected), prompt read-back and fallback handling (including the pre-fallback re-check that blocks the snapshot send with `fallback_blocked`), Stage 2 fatal branches, the edit-flow origin and pre-attach guards with DOM restore, the lexical `keep=true` contract, cropping ratios, and Chinese/English UI parity (including never clicking a `Send feedback` decoy button), plus the bilingual `plugin.json` display fields. It must print `PASS` and exit 0.
- **Page details**: open `https://gemini.google.com/image` directly (do not detour through the `/app` menu). The aspect-ratio button appears only after text is in the prompt box, and picking a ratio changes the send button ref, so click in-page (snapshot ref only as a fallback) and never pass refs across tools.
- **Fetching the image**: the generated image is a `blob:` URL. Store it with canvas `toDataURL` in `window.__geminiCoverPng`, then read it back inside `run_code` in **58000-character slices with `maxChars: 60000`**. **Do not click the page "Download" button** (nothing lands in `~/Downloads`); **do not fetch a local HTTP receiver from the page** (an HTTPS page calling `http://127.0.0.1` is blocked with `Failed to fetch`).
- **Tab ownership and keep discipline**: this skill targets Google Chrome (Stage 1 passes `browser: "chrome"` explicitly; `inputs.browser: "edge"` overrides it). `GROUP_TASK` only names the tab group; it is **not an exclusive group** — the desktop bridge matches the group by session first and by `task` title on older hosts, so the group may contain other runs' or the user's tabs. **Ignore the generic advice that `group_status` output always appends** (`use goto in the existing tab`, `call group_done (keep=true only if ...)`): never `goto` a tab just because it is in the group, and never finish with a `group_done` that lacks `keep: true`. Stage 1 always opens a fresh tab with `tab_open`; it reuses a tab only when the caller explicitly passes `inputs.tabId` (recorded by this flow or named by the user) **and** that id appears in this group's `• tabId N` lines, otherwise it returns `stage: "explicit_tab_not_in_group"` and navigates nothing. Operate only on this run's `tabId`. To clean up, close just this run's tab with `tab_close({ tabId, browser })`; only when the user explicitly wants the result page kept, use `group_done({ groupId: Number(groupId), keep: true, browser })` (the non-closing keep path, see "Cleanup" below); never call `group_done` without `keep: true` and never pass `groupId` to `tab_close`.

### Prompt template

The Chinese template below works well for WeChat article covers: 16:9 with a horizontal safe band in the middle (about 12% empty at the top and bottom so it crops to 2.35:1), main title plus subtitle, up to 4 frosted-glass cards, one gold highlight, style and prohibitions. **Numbers must match the article.** For other uses, change the ratio or purpose wording and pass `mode: "raw"` in Stage 3 (keeps the original `cover.png`, no 2.35:1 crop).

### Stage 1 `run_code` — open the workbench → type the prompt → pick the ratio → send (returns in about 10–20 s; does not wait for the image)

Pass `inputs: { prompt: "<full prompt>", aspectRatio: "16:9", groupTask: "Gemini cover", browser: "chrome", tabId: <optional reusable tab id>, workbenchUrl: <optional same-origin workbench URL> }` (`aspectRatio`, `groupTask`, `browser`, `tabId` and `workbenchUrl` are optional; `browser` defaults to `"chrome"`; pass `tabId` only when the caller explicitly knows and confirms the tab is reusable — the script requires it to be listed in this group's `group_status` tabs, otherwise it refuses with `stage: "explicit_tab_not_in_group"`; without `tabId` every run opens its own tab; `workbenchUrl` is only for forcing a UI language, for example `https://gemini.google.com/image?hl=en`, and must be an `https://gemini.google.com` URL with no whitespace, or the script returns `stage: "validate"` without opening a tab). Run the Stage 1 code block below verbatim.

Return values and what to do:

- `ok` is `true` only when `submitted && ratioOk`.
- **If `ok: false` comes back with a `stage` (`validate` / `type` / `group` / `open` / `reuse_goto` / `origin` / `explicit_tab_not_in_group` / `fallback_blocked`)**: in every case the prompt was **not** sent and no quota was spent. **`validate`** is returned before any tab is opened (missing or non-string `prompt`, malformed `aspectRatio`, or a `workbenchUrl` that is not on `https://gemini.google.com` or contains whitespace): fix the inputs and re-run, and do not try to clean up tabs. **`type`** means the prompt read-back did not match (neither `type` nor the `insertText` fallback made the editor match, or the pre-send re-check inside `setup` found the text changed), so the send button was **not** clicked: snapshot the tab, then type the correct prompt manually in the page and send it. If the error also reports **`baselineReady: true`**, run Stage 2 with the returned `tabId` and then Stage 3 with the returned `genId` (the script verified and saved the page image baseline and `genId` before aborting, so Stage 2 recognises the image from your manual send; do not re-run Stage 1). If it reports **`baselineReady: false`**, the baseline save itself failed (usually a degraded page or browser connection): do not assume Stage 2 can run and do not blindly re-run Stage 1 — snapshot, check the browser connection and whether an image already exists, and only proceed once the page and connection are healthy and you know the prompt was not sent. The other five stages (`group` / `open` / `reuse_goto` / `origin` / `explicit_tab_not_in_group`) must **not** be blindly retried, because each retry opens another tab: for `group` / `open` check the `mcode-browser` connection and the `group_status` output; for `reuse_goto` / `origin` / `explicit_tab_not_in_group`, if the result carries a `tabId` you know is this run's failed tab, snapshot it, confirm nothing is running, close that one empty tab with `tab_close({ tabId, browser })` and only then decide whether to retry. If `origin` was caused by a redirect to `accounts.google.com` (not signed in), follow the `mcode-browser` login handoff rules (use `need_human` when the user must sign in) and never loop `goto` automatically. `explicit_tab_not_in_group` means the `tabId` you passed is not a member tab of **this session's own group block** in the `group_status` output (the output may also list the user's own tabs and other conversations' groups, and those never count as members), and it also refuses when the output parses into more than one group block rather than guessing which block is this session's: use a correct member `tabId` or omit it. `fallback_blocked` means the snapshot fallback **refused to click send**: the prompt was no longer in the editor, the page was already generating, a new image had appeared since the pre-setup baseline, or that baseline could not be verified — so **nothing was sent and no quota was spent**. Snapshot the tab, check whether a generation is already running, and only then decide; never blindly re-run Stage 1. **Do not continue to Stage 2 or Stage 3 with the returned `genId` / `baselineReady`:** the page baseline may already have been overwritten by another generation on the same tab, so the image you would fetch may not belong to this run's prompt — continue only after you have confirmed that the generation on the page is the one this run's prompt started.
- If `submitted: false` (no `stage`, or with a `promptReady` field): snapshot the tab. `promptReady: false` is handled like `type` above. Otherwise, when `baselineReady: true` (the baseline was written by `setup`, or verified before the snapshot fallback), confirm the prompt is still in the box, click send manually, then run Stage 2 with the returned `tabId` and Stage 3 with the returned `genId`; when `baselineReady: false`, restore the page and connection first and do not click send or re-run. **Never re-run Stage 1 unchanged**, or the prompt may be submitted twice.
- If `submitted: true` but `ratioOk: false`: the prompt **was** sent; do not re-run Stage 1 (that would spend quota twice). Pick the wanted aspect ratio manually in the page; if the image came out in the wrong ratio, check whether it still satisfies the crop safe band before deciding to regenerate.
- **Parallel and interleaved runs, and reuse**: every run opens its own tab and keeps its own page `window` baseline; record each run's `tabId`, `genId` and `groupId` and pass them only to that run's Stages 2 and 3. Only an explicit `inputs.tabId` reuse navigates that tab and clears its `window` baseline and any un-fetched image, so confirm ownership and that no earlier run is still working there before passing it. Stages 2 and 3 accept only this run's recorded `tabId` (or one the user explicitly names) and re-check that the page is still on `https://gemini.google.com` before reading.

### Stage 2 `run_code` — wait for the image and convert it to a dataURL (idempotent, re-entrant; pass `timeout_ms: 360000`)

Pass `inputs: { tabId: <Stage 1's tabId> }`. Each `evaluate` polls at most 18 s (far below the 90 s tool timeout), about 280 s in total. The `tabId` must be this run's Stage 1 result (or the local-edit record) or a tab the user explicitly named — never pick a tab from a shared group by its Gemini URL. `pending: true` means keep waiting: **re-run this stage unchanged** (the `__geminiBaseSrcs` baseline was saved before submitting, so no old image is mistaken for the new one and the prompt is never re-sent). A `pending: true` with `transient: true` (one recoverable error or an unparsable result) can be retried after a few seconds; after three in a row, snapshot the tab. If it reports `baseline __geminiBaseSrcs missing` (page reloaded or navigated), stop waiting and snapshot: **as long as the prompt may already have been sent (including a manual send after a Stage 1 error), never re-run Stage 1** (that would send and bill it twice) — check whether an image already exists and let the user confirm before any further action; only consider re-running Stage 1 when you are sure nothing was ever sent. Run the Stage 2 code block below verbatim.

If `stillRunning: false` twice in a row with no new image, read `tail` to tell a content rejection (rephrase the prompt and re-run Stage 1) from a page problem.

### Stage 3 `run_code` — read the slices, decode to disk and crop

Pass `timeout_ms: 360000` (a 2K or 4K PNG can be hundreds of slices, so the default 120 s is tight). Pass `inputs: { tabId, outDir: "<absolute target directory>", mode: "wechat", scriptPath: "<absolute path of cover_tools.py>", genId: "<genId from Stage 1 or 2; optional but recommended>" }` (`scriptPath` comes from this `SKILL.md`'s directory; `mode` defaults to `"wechat"` and writes `cover.png`, `cover.jpg` and `cover_900x383.jpg`; use `"raw"` for ordinary illustrations to keep only `cover.png`; `prefix` renames the files and may start with a hyphen such as `"-poster"`). When `genId` is passed, the script verifies that the image on the page belongs to this run and refuses to write anything on a mismatch. Run the Stage 3 code block below verbatim.

Stage 3 is cross-platform: it writes a short-lived runner `.__gemini_cover_run_<id>.py` and a JSON config into the workspace root, and the runner calls `cover_tools.py` with an **argv array** via `subprocess`, so no shell quoting is involved and no value is ever expanded or executed by a shell. It needs Python 3 with Pillow and a writable workspace root; it tries `python3` first and falls back to `python` whenever `--init` fails (cannot start, no Pillow, and so on). Because nothing in it depends on shell syntax, it is not tied to a particular shell and is designed to behave the same on macOS, Linux and Windows; only macOS has been verified end to end. The runner deletes the temp base64 file, the config and itself when it finishes; if the run aborts before the runner finishes (for example neither interpreter could be started), the runner and/or the config may be left behind in the workspace root, and the temporary base64 file (`gemini_cover_*.txt` in the system temp directory) may be left behind too — all of them can be deleted manually. Stage 3 never sends anything and never spends quota, so any Stage 3 `ok: false` (runner / config / temp write failure, temp path unavailable, `genId` mismatch, non-Gemini origin) can simply be re-run with the same inputs after fixing the cause.

### Visual verification (mandatory), writing the cover into an article, and cleanup

1. **Verify text and crop**:
   - If the model can read images directly, `read` `<outDir>/<prefix>.jpg` (or the 900×383 version; for `mode: "raw"` read `<outDir>/<prefix>.png`) and check the title, every card's numbers and prices, and the crop safe area character by character. **Privacy first:** if the user requires images to stay local or explicitly asked not to send them out (for example "do not upload", "local only", "keep it private"), do **not** `read` the image at all (reading sends it to the current model provider as multimodal input) and do not use the temporary-upload path below either — ask the user to check the image locally instead; never read or upload silently.
   - If the model cannot read images inline (`read` says the modality is unsupported): **do not upload by default — ask for explicit consent first.** Tell the user that the temporary-upload path publishes the image to a reachable external URL that expires, and ask whether they agree. **Only after the user explicitly agrees**: **load the `mcode-tools-master` skill first** (required before any `mcode-tools` command), run `mcode-tools upload_temp_url <image path>` to get a `temp_url` (this temporarily publishes the image to a reachable URL that expires), then `mcode-tools connector call connector__matrix__describe_images --args-file <json>` with `{"image_info":[{"url":"<temp_url>","prompt":"Check the title, subtitle, every card name, number and price for typos, and whether any text is cut off after the 2.35:1 crop"}]}`. If the user declines, has not explicitly agreed, or requires images to stay local (for example "do not upload", "local only", "keep it private"), **skip the temporary-upload path entirely** and ask the user to verify the image themselves (or use a local-only method); never upload silently.
   - If verification fails, prefer the local edit flow below to change only the wrong number or text, or change the prompt and re-run the three stages.
2. **Write the cover into `article.md` (only when writing a WeChat article and the workspace has an `article.md`)**: take the actual large cover JPG from Stage 3's `result.files` (the `.jpg` entry whose `w` is `2400`; the large cover is always 2400 wide and the small one 900), compute `relCover` relative to `article.md`'s directory (forward slashes; `python3 -c "import os,sys;print(os.path.relpath(sys.argv[1],sys.argv[2]))" <large cover absolute path> <article.md directory>`), and insert a standalone line `![封面：<summary>](<relCover>)` right after the `# H1` (with the default prefix `cover` and `outDir` set to a sibling `images/` this is `![封面：<summary>](images/cover.jpg)`; with a custom prefix use that file name; **never hard-code `images/cover.jpg`** and do not use HTML comments). The conversion script belongs to a separate skill (`wechat-publish`) and is **not part of this plugin**: run it only when `test -f ~/.agents/skills/wechat-publish/scripts/transform.py` and `articles/<slug>/article.md` exists (`python3 ~/.agents/skills/wechat-publish/scripts/transform.py articles/<slug> --author <author>`), then check that `report.json` has `cover` = `images/cover.jpg` and empty `warnings`; when the script does not exist, skip this step (the cover image itself is finished; tell the user to publish manually).
3. **Cleanup and keeping the result page (`tab_close` versus `group_done` with `keep: true`)**: first confirm the user's intent (done and wants cleanup, leave it alone, or explicitly wants the result page kept). Operate only on this run's Stage 1 `tabId` (the same verified `tabId` for a local edit) and the `groupId` Stage 1 returned, with the `browser` bound for this run:
   - **User is done and wants cleanup (default cleanup path)**: call `tab_close({ tabId, browser })` (in `run_code`: `await tools["mcp__mcode-browser__tab_close"]({ tabId, browser })`) to close only this run's tab. **Never** pass `groupId` to `tab_close`, and **never** call `group_done` for cleanup (a `group_done` without `keep: true` closes the whole group). When the user neither asked for cleanup nor for keeping, leave the tab alone, but tell the user honestly that the extension reaps idle, un-kept tab groups after about 30 minutes; do not close it on your own.
   - **User explicitly wants the result page kept**: **merely not calling `tab_close` is not enough** — the `mcode-browser` extension runs `reapIdle()` every minute and closes tab groups that have been idle for about 30 minutes and are not marked `kept`. Use the official non-closing keep path: `group_done({ groupId: Number(groupId), keep: true, browser })` (in `run_code`: `await tools["mcp__mcode-browser__group_done"]({ groupId: Number(groupId), keep: true, browser })`). **Pass only `groupId`, `keep: true` and `browser`; do not pass `task`** (passing `task` or `sessionTitle` makes `resolveGroup` rename the group and reset `meta.kept` to `false`). With `keep: true` the tool **closes 0 tabs** and only sets the group-level `meta.kept = true`, collapses the group with a `✓` prefix and excludes it from idle cleanup (there is no per-tab `kept` switch). **You must verify the returned text**: the success wording is `Kept N tab(s) in group "…" (collapsed, excluded from auto-cleanup).` — it counts only when the text contains `Kept ` and `tab(s) in group` (a non-error answer such as `Group N is not available any more … nothing to clean up` means it did not take effect). If the group is shared with other tasks, this marks the **whole group** as kept (still closing nothing), so tell the user the group name (`✓` prefix) and the effect beforehand.
   - **A keep from an earlier run is reset**: `resolveGroup` resets `meta.kept` to `false` whenever a call that matches the group carries `task` or `sessionTitle` (the desktop bridge injects `sessionTitle` automatically), so a new run's `group_status` or `tab_open` can silently un-keep a result group you kept before. Track which `groupId`s the user asked to keep in this conversation; after **all** `group_status` and `tab_open` calls of the current run are finished, re-apply `group_done({ groupId: Number(groupId), keep: true, browser })` to each group that should stay kept and check for `Kept` in each answer. After the cleanup step, do not call **any** `group_status` or `tab_open` on that group again (even without `task`, the bridge injects `sessionTitle` and resets `meta.kept`).
   - **Honest degradation when keep cannot be applied**: if `group_done` returns `isError` (for example a shared group reports `belongs to another conversation`) **or** the text lacks `Kept ` or contains `nothing to clean up` or `not available any more`, treat it as not applied; do **not** try a closing command instead and do **not** claim idle cleanup is prevented. Tell the user the result `tabId` and the group name or `groupId`, and say that `keep=true` could not be set because the group belongs to another conversation or is no longer managed by this one, so it may still be reaped after about 30 minutes idle; suggest dragging the tab out of the MiniMax tab group or renaming the group manually if they need it long-term. Do not retry `group_done` in a loop.

### Local edit (change text or colour on an existing cover instead of regenerating)

Measured on 2026-12-26 and re-checked on the English UI on 2026-12-29:

- The visible "上传照片 / Upload a photo" button (`<button class="start-card-upload-button">`) **cannot** be passed to `attach_files` directly (it reports `not an <input type="file"> and has no associated file input`). The real receiver is the hidden `input[type=file][accept*="image"]`; its `.hidden-uploader` wrapper carries `aria-hidden="true"`, so it gets no snapshot ref. Temporarily remove that wrapper's `aria-hidden` and expand its size, take a `snapshot` to get the `file` ref, attach, **restore immediately**, then poll until the reference thumbnail appears.
- After sending, the reference image reuses the same `blob:` URL inside the message bubble (already in the `__geminiBaseSrcs` baseline, so Stage 2 will not mistake it for a new image); Stage 2 additionally excludes images whose `alt` contains `预览图` or `preview` (measured on the English UI on 2026-12-29: before sending, the thumbnail in the composer has an empty `alt` and is 256 px wide; after sending, the reference image in the message bubble has `alt` = `Uploaded image preview` and is 1024 px wide, which passes the size filter, so this `alt` rule matters in English too; generated images carry `alt` = `, AI generated` and are never excluded by it). The edit script keeps the session's current ratio; write the wanted ratio in the edit prompt if you need another one.

Run it in a Chrome Gemini tab whose ownership is known. `inputs.tabId` may only be the `tabId` this flow's Stage 1 returned and recorded, a workbench `tabId` the caller already recorded, or a tab id the user explicitly named — **never** pick a tab from a shared group just because its URL is Gemini (if you need a fresh workbench without ownership evidence, `tab_open` `https://gemini.google.com/image` first and use the new `tabId`, but a brand-new `/image` session has no earlier context, so text edits should normally stay on the original tab). The script checks `location.hostname === 'gemini.google.com'` when it starts and again immediately before attaching the reference image, and verifies that the uniquely tagged image `input` still exists; on any mismatch it aborts without calling `attach_files`. It creates no tab group or tab.

1. **Prepare and submit the edit** `run_code`: pass `inputs: { tabId: <target tab id>, refImagePath: "<absolute reference image path>", prompt: "<edit instruction, for example: keep this cover's layout, colours and all other text exactly as they are, change only the number X on card 3 to Y, output a 16:9 image>" }`. Run the edit code block below verbatim.
2. **Wait and save**: after the script returns `ok: true`, run **Stage 2** with the same `tabId` (re-run unchanged while `pending: true`), then **Stage 3** with `tabId`, `outDir`, `scriptPath` and `genId: <the genId this script returned>`.
3. **Avoid overwriting, verify and clean up**: to keep the previous version for comparison, change `prefix` in Stage 3 (for example `cover_v2`) or back up the old files first; after saving, verify with "Visual verification" above that the target numbers really changed and nothing else was altered, then follow the cleanup and keep rules in item 3 above: cleanup uses `tab_close({ tabId, browser })` for that tab only; when the user explicitly wants the result page kept, call `group_done({ groupId: Number(groupId), keep: true, browser })` after all browser queries of this run (never pass `task`; it closes 0 tabs and prevents idle reaping; **you must check that the returned text contains `Kept ` and `tab(s) in group`**, and treat any non-error text without `Kept`, or an error, as not applied and degrade honestly; prefer the `groupId` this run's Stage 1 returned, and if you only have the `tabId` you may `group_status` once to confirm ownership and then immediately apply `group_done` — never guess a `groupId`).

Return values of the edit script: if `ok: false`, read `stage`. `validate` means `inputs.tabId`, `refImagePath` or `prompt` is missing or empty (nothing was touched; fill it in and re-run). `origin` or `pre_attach_check` means the tab is not on `https://gemini.google.com`, or the origin or the tagged image file control was lost before attaching, so **no reference image was uploaded and no prompt was sent**: do not blindly re-run; confirm the `tabId` is still the workbench the user meant, ask the user to restore `https://gemini.google.com/image` if needed, or use a correct `tabId` the user explicitly names. `unhide`, `attach` and `thumb` mean the prompt was not sent yet and can be investigated with a `snapshot`. `type` means the reference image is attached but the prompt read-back did not match (read-back failed before `setup`, or the pre-send `promptReady` re-check failed) and the script intercepted it, so the **send button was not clicked**: snapshot the page, type the correct edit instruction manually and send it; when the error reports `baselineReady: true`, run Stage 2 with the returned `tabId` and Stage 3 with the returned `genId` (the baseline and `genId` were verified before the abort); when it reports `baselineReady: false`, the baseline save failed too — restore the page and connection and check whether an image already exists instead of assuming Stage 2 can run. In both cases do not blindly re-run this edit script, or the reference image may be attached and billed twice.

## 硬边界与避坑（2026-12 实测，务必遵守）

- **两个超时别撞上**：`run_code` 宿主沙箱默认 120 秒超时（第 2 段等待时须给 `run_code` 传 `timeout_ms: 360000`）；`mcp__mcode-browser__evaluate` 单次宿主超时约 **90 秒**——因此**每个 `evaluate` 里的页面轮询不得超过 20 秒**，长等待放在 `run_code` 循环里串行调多次短 `evaluate`。
- **`run_code` 沙箱没有 `setTimeout`**：等待必须放在页面 `evaluate` 的 `new Promise(r => setTimeout(...))` 里执行（模板中的 `sleepInPage` 已封装）。
- **出图可能排队数分钟**：实测快时约 40 秒，慢时排队超过 4 分钟。第 2 段设计成**幂等可重入**：没等到就返回 `pending: true`，原样再跑一次第 2 段即可续等，**不会重复发送提示词、不会多扣生图额度**。
- **脚本路径（第 3 段必传）**：`cover_tools.py` 在本 `SKILL.md` 同目录的 `scripts/cover_tools.py`。调用第 3 段时通过 `inputs.scriptPath` 传入它的绝对路径——从本技能加载信息的 `Location:` 字段拿到本 `SKILL.md` 的绝对路径，取所在目录拼接 `scripts/cover_tools.py` 即可（自动适配本地、插件市场或 Git 导入等不同安装目录，不要写死路径）。依赖 Python 3（先试 `python3`，失败回退 `python`）与 Pillow。
- **维护回归自检（仅修改本 Skill 或脚本后手动跑，正常生图流程不执行）**：运行同目录脚本 `python3 <本 SKILL.md 所在目录>/scripts/regression_test.py`（相对本 SKILL.md 路径为 `scripts/regression_test.py`，需 PATH 中有 `node` 与带 Pillow 的 `python3`，且需要 POSIX shell——harness 写死调用 `/bin/bash`，因此该维护自检目前只能在 macOS / Linux 上跑，Windows 上跑不了）——离线抽取本 SKILL 全部 4 个 JS 代码块做 `node --check`，并在离线伪 DOM 上执行各段真实 `evaluate` 表达式实测：①第 3 段在真 bash 下含字面量 `$HOME`/反引号/`$()`/单引号参数不执行命令、以连字符开头的 `prefix` 经 `--prefix=...` 原样落盘，非 Gemini 域名或 `genId` 不符拒绝落盘且不留临时 b64；②第 1 段共享标签组/共享 `task` 下两轮默认并发与「显式 `tabId` + 默认」并发各自隔离、不抢组内既有 Gemini 标签，只有显式传本组成员 `inputs.tabId` 才复用（含成员标签标题里自带 `tab group`/`groupId <N>` 文本时仍可复用、用户自有标签标题带同样文本时仍被拒），非组成员 `tabId` 与第 1 段非 Gemini 来源直接中止，另含快照兜底前复核拦截（生成中／提示词漂移／出现新图／无预置基线一律 `fallback_blocked`），另含官方 `group_status` 通用建议覆盖声明，以及提示词写入读回拦截/fallback 恢复（type 陈旧或 insertText 失败时不点发送、早退后已核验基线（`baselineReady` 标识）可续跑第 2 段、多可见输入框 aria 优先、setup 前内容漂移不盲点发送）；③第 2 段非 Gemini 域名与基线缺失 fatal 分支及正常出图；④改图在非 Gemini 域名页面或 `attach_files` 前来源/文件控件丢失时中止上传（含干扰 file ref 不串台），且 `restoreUpload` 真实恢复 `aria-label`/`aria-hidden`/内联样式并移除 token 属性，另含改图提示词读回拦截与 fallback 恢复；⑤经词法扫描（跳过字符串/模板/注释）的 `keep=true` 参数白名单契约（只含 `groupId`/`keep`/`browser`、不含 `task`，`tab_close` 不含 `groupId`，含 N2/转义/未配平自检）；⑥宽图/16:9/方图居中裁剪比例与两档 JPG 尺寸一致；⑦中英文界面双适配（英文 `Enter a prompt for Gemini`/`Send message`/`Aspect ratio`/英文快照发送行/英文 `preview` alt、`workbenchUrl` 同域校验）以及 `plugin.json` 中英双语展示字段（英文在前、剔除品牌词后仍含英文词）、隐私跳过条款（中英 `read` 与临时上传两条路径都要覆盖）。输出 `PASS` 且退出码为 0 才算通过。
- **页面细节（中英文界面双适配）**：直达 `https://gemini.google.com/image`（不要从 `/app` 菜单绕）。输入框 aria-label 中文为 `为 Gemini 输入提示`（2026-12-26 复核未变）、英文为 `Enter a prompt for Gemini`（2026-12-29 实测）；「宽高比 / Aspect ratio」按钮在输入提示词后才出现；选完比例后「发送 / Send message」ref 会变，所以用页面内 DOM 点击（带快照 ref 兜底），不跨工具传 ref；停止按钮为「停止回答 / Stop response」。脚本对 `locate`、输入框选择、宽高比、发送（含快照兜底行）、停止状态、参考图 `alt`（`预览图` / `preview`）都做中英双匹配。若未来界面改版导致匹配不到，脚本按 `submitted:false`/`pending` 安全失败并指引人工补点，不会误发。
- **取图方式**：生成图是 `blob:` URL。用 canvas `toDataURL` 存 `window.__geminiCoverPng` 后按 **58000 字符切片、`maxChars: 60000`** 在 `run_code` 内循环取回。**不要点页面「下载」按钮**（实测 `~/Downloads` 不落文件）；**不要在页面内 fetch 本地 HTTP 接收服务**（HTTPS 页调 `http://127.0.0.1` 被拦报 `Failed to fetch`）。
- **标签页归属与保留纪律**：本 Skill 面向 Google Chrome（第 1 段默认显式传 `browser: "chrome"` 绑定，可用 `inputs.browser: "edge"` 覆盖）。`GROUP_TASK` 仅用于标签组归属命名，**不视为本插件独占隔离组**：桌面端本地桥接注入 `session` 时 `resolveGroup` 优先按会话匹配组（同一会话多轮会落进同一个组），拿不到会话 id 的旧宿主或本地开发版则按 `task` 标题匹配（同名 `task` 可能跨对话共享），两种情况下组内都可能有其它轮次或用户的页面。**显式覆盖 `group_status` 工具输出的通用建议**：`group_status` 返回文本中固定附带官方通用浏览器建议（后面即使还列有其它会话标签组也一样忽略）（`use goto in the existing tab`、`call group_done (keep=true only if ...)`）——**本 Skill 一律不适用、忽略这两条建议**：不要因此对组内既有标签做 `goto`，收尾绝不用不带 `keep: true` 的 `group_done`。**标签归属只认明确来源**：第 1 段默认一律 `tab_open` 新建本轮独立标签页（指标签页 tab，不复用既有 tab），**不根据组内第一个 Gemini URL 自动复用标签页**；仅当调用方显式传入 `inputs.tabId`（当前图片流程已记录、或用户明确指定并确认可复用、且属于 `GROUP_TASK` 标签组成员的标签页 id）时才复用该标签（脚本会校验它在 `group_status` 返回的组内标签列表中，不做 URL 推断）。全流程只操作本轮返回或明确传入的 `tabId`，不以「同组且 URL 属于 Gemini」作为导航、改图、上传或关闭的依据。收尾默认需要清理时只 `tab_close({ tabId })` 关本轮标签；仅用户明确要求保留结果页时才用 `group_done({ groupId, keep: true, browser })`（关闭 0 个标签的非关闭保留路径，见「视觉核对」第 3 条），**绝不**用无 `keep: true` 的 `group_done` 或用 `tab_close` 传 `groupId` 整组关闭。

## 提示词模板（公众号封面实测好用）

要点：16:9 + 中间横向安全带（上下各留约 12% 空白便于裁 2.35:1）→ 主标题 + 副标题 → ≤4 张磨砂玻璃卡片（每张只有名称、一行小字、一个超大数字、单位、价格，第 k 张金色高亮）→ 风格与禁止项。**数字必须与正文口径一致。**

```text
为微信公众号技术文章设计一张 16:9 横版封面海报，关键信息放在画面中间横向安全带（上下各留约 12% 空白，便于裁成 2.35:1）。深蓝到黑的渐变背景，细网格纹理和柔和蓝紫光晕。画面正中大标题「<主标题>」（白色粗体大字），标题下一行小字副标题「<副标题>」。标题下方并排 <N> 张半透明磨砂玻璃卡片，自左至右依次：① 顶部「<名称>」、中间小字「<说明>」、超大数字「<数字>」、单位「<单位>」、底部「<价格>」；②……。第 <k> 张卡片用暖金色高亮描边作为视觉焦点。风格：干净、专业、信息图海报感、科技感、高对比；中文与数字清晰锐利、排版对齐、不重叠、无错别字；不要多余装饰文字、不要 logo、不要水印。
```

非公众号封面：改提示词的比例/用途说明，并在第 3 段传 `mode: "raw"`（只落原图 `cover.png`，不裁 2.35:1）。

## 第 1 段 `run_code`：打开工作台 → 输入提示词 → 选比例并发送（约 10–20 秒返回，不等图）

在 `run_code` 参数里传 `inputs: { prompt: "完整提示词", aspectRatio: "16:9", groupTask: "Gemini 封面生成", browser: "chrome", tabId: 可选复用标签id, workbenchUrl: 可选同域工作台地址 }`（`aspectRatio`/`groupTask`/`browser`/`tabId`/`workbenchUrl` 可省略；`workbenchUrl` 仅在需要强制界面语言时传，例如 `https://gemini.google.com/image?hl=en` 强制英文界面，脚本会校验必须是 `https://gemini.google.com` 同域地址且不含空白字符，否则 `stage: "validate"` 拒绝且不打开标签；默认 `browser` 为 `"chrome"` 显式绑定已登录 Chrome，确需 Edge 时可传 `"edge"`；`tabId` 仅在调用方明确提供并确认可复用时传，例如当前图片流程已记录的 `tabId` 或用户明确指定要复用的标签页 id；脚本要求它出现在 `group_status` 返回的本组标签列表中，不在则报 `stage: "explicit_tab_not_in_group"` 拒绝导航，若用户指定的标签不在本组可改传对应 `groupTask` 或不传 `tabId` 走默认新开；默认不传 `tabId` 则每次 `tab_open` 新建独立标签页）。代码原样运行：

```js
const PROMPT = inputs.prompt;
const ASPECT = inputs.aspectRatio || "16:9";
const GROUP_TASK = inputs.groupTask || "Gemini 生图";
const BROWSER = inputs.browser || "chrome";
const EXPLICIT_TAB_ID = Number(inputs.tabId) > 0 ? Number(inputs.tabId) : null;
if (!PROMPT || typeof PROMPT !== "string") return { ok: false, stage: "validate", error: "inputs.prompt is required" };
if (!/^\d+:\d+$/.test(ASPECT)) return { ok: false, stage: "validate", error: "inputs.aspectRatio must look like 16:9" };
// Optional same-origin workbench URL override (e.g. https://gemini.google.com/image?hl=en to force the English UI); default stays /image
const WORKBENCH_URL = (typeof inputs.workbenchUrl === "string" && inputs.workbenchUrl.trim()) ? inputs.workbenchUrl.trim() : "https://gemini.google.com/image";
if (!/^https:\/\/gemini\.google\.com(\/[^\s]*)?$/.test(WORKBENCH_URL)) return { ok: false, stage: "validate", error: "inputs.workbenchUrl must be an https://gemini.google.com URL with no whitespace (e.g. https://gemini.google.com/image?hl=en)" };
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
if (!gs || gs.isError) return { ok: false, stage: "group", error: "group_status failed" };
// Parse the group_status TEXT block by block: a block starts at a header line carrying `groupId <N>` and ends at the first
// blank or non-tab line. Never scan the whole output — it also lists the user's own tabs and other conversations' groups.
// A `• tabId N:` line is always a tab line and never a block header, even when the tab title itself contains `tab group` / `groupId <N>`.
const gsText = String(gs.output || "");
const gsBlocks = [];
{
  let cur = null;
  for (const ln of gsText.split("\n")) {
    const tl = ln.match(/^\s*•\s+tabId\s+(\d+)/);
    const h = tl ? null : (/tab group/i.test(ln) ? ln.match(/groupId\s+(\d+)/) : null);
    if (h) { cur = { groupId: Number(h[1]), tabIds: [] }; gsBlocks.push(cur); continue; }
    if (!cur) continue;
    if (tl) { cur.tabIds.push(Number(tl[1])); continue; }
    cur = null;
  }
}
const gmFallback = gsText.match(/groupId[":\s]+(\d+)/);
const groupId = gsBlocks.length ? gsBlocks[0].groupId : (gmFallback ? Number(gmFallback[1]) : undefined);
// Only reuse caller-explicit tabId; never infer ownership from Gemini URLs, and never accept a tab outside this session's own group block
let tabId = EXPLICIT_TAB_ID;
if (tabId) {
  if (gsBlocks.length !== 1 || !gsBlocks[0].tabIds.includes(tabId)) return { ok: false, stage: "explicit_tab_not_in_group", error: "inputs.tabId is not a member tab of this session's own group block (group_status parsed " + gsBlocks.length + " group block(s)); refusing to navigate", tabId };
  const g = await mb("goto")({ tabId, url: WORKBENCH_URL, browser: BROWSER });
  if (!g || g.isError) return { ok: false, stage: "reuse_goto", error: "failed to navigate explicit inputs.tabId to Gemini workbench", tabId };
} else {
  const opened = await mb("tab_open")({ url: WORKBENCH_URL, task: GROUP_TASK, browser: BROWSER });
  const m = (String((opened && opened.output) || "") + " " + JSON.stringify((opened && opened.data) || {})).match(/tabId[":\s]+(\d+)/);
  tabId = opened && !opened.isError && m ? Number(m[1]) : null;
}
if (!tabId) return { ok: false, stage: "open", error: "tab_open returned no usable tabId" };
const sleepInPage = async (ms) => { await mb("evaluate")({ tabId, expression: `new Promise(r => setTimeout(() => r(true), ${ms}))`, maxChars: 50 }); };
await sleepInPage(1500);
const originRaw = unwrap(await mb("evaluate")({ tabId, maxChars: 300, expression: "JSON.stringify({ ok: location.protocol === 'https:' && location.hostname === 'gemini.google.com', url: location.href })" }));
const originObj = typeof originRaw === "string" ? JSON.parse(originRaw) : originRaw;
if (!originObj || originObj.ok !== true) return { ok: false, stage: "origin", error: "tab is not on https://gemini.google.com before prompt input", detail: originObj, tabId };

let ref = null;
// Gemini UI language varies (zh: 为 Gemini 输入提示 / en: Enter a prompt for Gemini); try each label, page-side read-back stays the real guard
for (const q of ["为 Gemini 输入提示", "Enter a prompt for Gemini"]) {
  try {
    const loc = await mb("locate")({ tabId, query: q, limit: 5 });
    const rm = String((loc.output || "") + JSON.stringify(loc.data || {})).match(/\[(e\d+)\]|"ref"\s*:\s*"(e\d+)"|ref=(e\d+)/);
    if (rm) { ref = rm[1] || rm[2] || rm[3]; break; }
  } catch (e) {}
}
// Prompt input verification: never trust tool non-error alone; read back visible prompt editor text on the page.
const PICK_EDITOR_JS = "(() => { const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }; const all = [...document.querySelectorAll('[contenteditable=\"true\"],[role=\"textbox\"]')].filter(vis); const aria = (e) => (e.getAttribute ? (e.getAttribute('aria-label') || '') : ''); return all.find(e => /为 Gemini 输入提示|Enter a prompt for Gemini/i.test(aria(e))) || all.find(e => e.getAttribute && e.getAttribute('role') === 'textbox') || all[0] || null; })()";
const readPromptExpr = `(() => {
  const norm = (s) => String(s == null ? '' : s).replace(/[\\u200b\\u200c\\ufeff]/g, '').replace(/\\u00a0/g, ' ').replace(/\\r\\n/g, '\\n').trim();
  const el = ${PICK_EDITOR_JS};
  const raw = el ? (el.tagName === 'TEXTAREA' ? el.value : (el.innerText !== undefined && el.innerText !== null ? el.innerText : (el.textContent || ''))) : '';
  return { ok: !!el && norm(raw) === norm(${JSON.stringify(PROMPT)}), found: !!el, actualLen: norm(raw).length, expectedLen: norm(${JSON.stringify(PROMPT)}).length };
})()`;
const readPrompt = async () => {
  const r = unwrap(await mb("evaluate")({ tabId, maxChars: 1000, expression: readPromptExpr }));
  return (r && typeof r === "object") ? r : { ok: false };
};
const saveBaseline = async () => {
  try {
    const r = await mb("evaluate")({
      tabId, maxChars: 1000,
      expression: `(() => { window.__geminiBaseSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src)); window.__geminiCoverPng = null; window.__geminiGenId = ${JSON.stringify(GEN_ID)}; return { ok: window.__geminiBaseSrcs instanceof Set && window.__geminiGenId === ${JSON.stringify(GEN_ID)}, count: window.__geminiBaseSrcs.size, genId: window.__geminiGenId }; })()`,
    });
    const v = unwrap(r);
    return !!(r && !r.isError && v && v.ok === true && v.genId === GEN_ID);
  } catch (e) {
    return false;
  }
};
if (ref) {
  await mb("type")({ tabId, ref, text: PROMPT, clear: true });
}
let promptChk = await readPrompt();
if (!promptChk.ok) {
  const ie = await mb("evaluate")({
    tabId, maxChars: 1000,
    expression: `(() => { const el = ${PICK_EDITOR_JS}; if (!el) return false; el.focus(); document.execCommand('selectAll', false, null); const ok = document.execCommand('insertText', false, ${JSON.stringify(PROMPT)}); return ok === true; })()`,
  });
  await sleepInPage(300);
  const ieVal = unwrap(ie);
  const ieOk = !ie || ie.isError ? false : (ieVal === true || ieVal === 'true');
  const afterIe = await readPrompt();
  promptChk = { ...afterIe, ok: ieOk && afterIe.ok === true };
}
if (!promptChk.ok) {
  const baselineReady = await saveBaseline();
  const baseMsg = "prompt input read-back mismatch after type and fallback insertText; refusing to click send";
  return { ok: false, stage: "type", baselineReady, error: baselineReady ? baseMsg + " (stage-2 baseline pre-saved and verified; after manual send run stage 2 then stage 3 with genId)" : baseMsg + " (stage-2 baseline pre-save FAILED; do not assume stage 2 can run yet — check page/connection and existing images first)", genId: GEN_ID, tabId, detail: promptChk };
}

const setup = unwrap(await mb("evaluate")({
  tabId,
  maxChars: 2000,
  expression: `(async () => {
    const sleep = (ms) => new Promise(r => setTimeout(r, ms));
    const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    const want = ${JSON.stringify(ASPECT)};
    window.__preSetupSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src));
    window.__geminiBaseSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src));
    window.__geminiCoverPng = null;
    window.__geminiGenId = ${JSON.stringify(GEN_ID)};
    const findBtn = (pred) => [...document.querySelectorAll('button, [role=button]')].find(b => vis(b) && pred(b));
    const label = (b) => ((b.getAttribute('aria-label') || '') + ' ' + (b.innerText || '')).trim();
    const aspectBtn = findBtn(b => /宽高比|aspect/i.test(label(b)));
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
    const findSend = () => findBtn(b => { const a = ((b.getAttribute('aria-label') || '').trim() || (b.innerText || '').trim()); if (/反馈|feedback/i.test(a)) return false; return a === '发送' || a === '发送消息' || /^Send(\\s+message\\b|$)/i.test(a); });
    const normP = (s) => String(s == null ? '' : s).replace(/[\\u200b\\u200c\\ufeff]/g, '').replace(/\\u00a0/g, ' ').replace(/\\r\\n/g, '\\n').trim();
    let sendBtn = findSend();
    for (let i = 0; i < 20 && (!sendBtn || sendBtn.disabled || sendBtn.getAttribute('aria-disabled') === 'true'); i++) { await sleep(200); sendBtn = findSend(); }
    const pEl = ${PICK_EDITOR_JS};
    const pRaw = pEl ? (pEl.tagName === 'TEXTAREA' ? pEl.value : (pEl.innerText !== undefined && pEl.innerText !== null ? pEl.innerText : (pEl.textContent || ''))) : '';
    const promptReady = !!pEl && normP(pRaw) === normP(${JSON.stringify(PROMPT)});
    let sent = false;
    if (sendBtn && promptReady && !sendBtn.disabled && sendBtn.getAttribute('aria-disabled') !== 'true') { sendBtn.click(); sent = true; }
    return { ratioOk, sent, promptReady, url: location.href };
  })()`,
}));

let fallbackClicked = false;
let fbBaselineSaved = false;
let fallbackBlocked = null;
if (!(setup && setup.promptReady === false) && (!setup || !setup.sent)) {
  fbBaselineSaved = await saveBaseline();
  if (fbBaselineSaved) {
    // Re-verify before any fallback click: the prompt must still be in the editor AND the page must not already be generating
    // (no stop button, and no image that appeared after the pre-setup baseline). Otherwise a second send would double-bill.
    const recheck = unwrap(await mb("evaluate")({
      tabId, maxChars: 1000,
      expression: `(() => {
        const norm = (s) => String(s == null ? '' : s).replace(/[\\u200b\\u200c\\ufeff]/g, '').replace(/\\u00a0/g, ' ').replace(/\\r\\n/g, '\\n').trim();
        const el = ${PICK_EDITOR_JS};
        const raw = el ? (el.tagName === 'TEXTAREA' ? el.value : (el.innerText !== undefined && el.innerText !== null ? el.innerText : (el.textContent || ''))) : '';
        const promptOk = !!el && norm(raw) === norm(${JSON.stringify(PROMPT)});
        const generating = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
        const pre = window.__preSetupSrcs;
        const newSincePre = pre ? [...document.querySelectorAll('img')].filter(i => i.src && !pre.has(i.src) && !/预览图|preview/i.test(i.alt || '')).length : -1;
        return { promptOk, generating, newSincePre };
      })()`,
    }));
    if (!(recheck && recheck.promptOk === true && recheck.generating === false && recheck.newSincePre === 0)) {
      fallbackBlocked = (recheck && typeof recheck === "object") ? recheck : { promptOk: false, generating: null, newSincePre: -1 };
    } else {
      const snap2 = await mb("snapshot")({ tabId, filter: "all", maxChars: 12000 });
      const s2 = snap2.output || "";
      const sendLine = s2.split("\n").find((l) => /\[(e\d+)\][^\n]*button[^\n]*"(?:发送|Send(?:\s+message)?)"/i.test(l) && !/\bdisabled\b/.test(l) && !/反馈|feedback/i.test(l));
      const sendRef = sendLine ? (sendLine.match(/\[(e\d+)\]/) || [])[1] : undefined;
      if (sendRef) {
        const fc = await mb("click")({ tabId, ref: sendRef });
        fallbackClicked = !!(fc && !fc.isError);
      }
    }
  }
}
const submitted = !!(setup && setup.sent) || fallbackClicked;
const ratioOk = !!(setup && setup.ratioOk);
const promptAbort = !submitted && !!(setup && setup.promptReady === false);
return { ok: submitted && ratioOk, submitted, ratioOk, baselineReady: !!(setup && typeof setup.promptReady === "boolean") || fbBaselineSaved, ...(promptAbort ? { stage: "type" } : {}), ...(fallbackBlocked ? { stage: "fallback_blocked", fallbackCheck: fallbackBlocked } : {}), promptReady: setup && typeof setup.promptReady === "boolean" ? setup.promptReady : undefined, genId: GEN_ID, tabId, groupId, reusedExplicitTab: !!EXPLICIT_TAB_ID, browser: BROWSER, ms: Date.now() - t0 };
```

返回状态口径与处置：
- `ok` 只有在 `submitted && ratioOk` 时才为 `true`。
- **若返回 `ok: false` 且带 `stage`（`validate` / `type` / `group` / `open` / `reuse_goto` / `origin` / `explicit_tab_not_in_group` / `fallback_blocked`）**：提示词均未发出、未扣生图额度。其中 **`validate` 只在打开标签前校验输入失败时返回（`prompt` 缺失/非字符串、`aspectRatio` 不是 `宽:高` 格式，或 `workbenchUrl` 不是 `https://gemini.google.com` 同域地址或含空白字符），没有任何标签副作用，改正 `inputs` 后直接重跑即可（不要去 `tab_close` 清理标签）**；**`type` 表示提示词读回不一致（setup 前 type 与 fallback insertText 都没让编辑器匹配，或 setup 发送前复查 `promptReady` 发现内容被页面改动），发送按钮未被点击、提示词未发出**——标签页已打开但内容可能是旧提示词，先 `snapshot` 核实输入框与标签归属后手动在页面补输正确提示词再发送；**手动发送成功后，若报错返回 `baselineReady: true` 则直接跑第 2 段（传报错返回的 `tabId`），再跑第 3 段传报错返回的 `genId`**（脚本在 `type` 早退前已核验保存当前图片基线与 `genId`，第 2 段能识别手动发送后新出的图，无需也不应重跑第 1 段）；**若返回 `baselineReady: false`**，说明 `type` 早退前的基线预置本身也失败了（常见于页面/浏览器连接退化），**不要按「基线已保存」直接跑第 2 段、更不要盲目重跑第 1 段**——先 `snapshot` 并检查浏览器连接与页面是否已有图，待页面/连接恢复且确认提示词未发出后才重新处理；其余 `group` / `open` / `reuse_goto` / `origin` / `explicit_tab_not_in_group` 五个 `stage` **不要盲目原样重跑第 1 段**（默认每次会再 `tab_open` 一个新标签，反复重试会在组里累积孤儿空标签）。处置：`group`/`open` 先查 `mcode-browser` 连接与 `group_status` 输出排查原因；`reuse_goto`/`origin`/`explicit_tab_not_in_group` 时若返回里带 `tabId` 且确认是本轮新建的失败标签，先 `snapshot` 核实其确无正在运行的任务后用 `tab_close({ tabId, browser })` 清掉这一个空标签再决定是否重跑。`origin` 若因未登录跳到了 `accounts.google.com`，按 `mcode-browser` 登录交接规则处理（必要时 `need_human` 请用户在浏览器完成登录），不要自动循环 `goto`；`explicit_tab_not_in_group` 说明传入 `tabId` 不在**本会话所属分组块**的成员里（`group_status` 输出里还可能列出用户自己的标签页和其它会话的标签组，那些一律不算成员），输出若解析出多个分组块也会直接拒绝而不猜哪个是本会话的；改用正确的组内 `tabId` 或不传 `tabId` 默认新开。`fallback_blocked` 表示快照兜底**拒绝点击发送**：提示词已不在输入框、页面已在生成中、预置基线之后已出现新图，或基线无法核验——**提示词未发出、未扣生图额度**；先 `snapshot` 核实是否已有生成在跑，再决定后续处理，绝不要盲目重跑第 1 段。**不要用返回的 `genId` / `baselineReady` 续跑第 2 段或第 3 段**：页面基线可能已被同一标签页上其它轮次的生成覆盖，取回的图未必属于本轮提示词；只有确认页面上的那次生成就是本轮提示词发出的，才可继续。
- 若 `submitted: false`（未带 `stage` 或带 `promptReady` 字段）：用 `snapshot` 查看该 `tabId` 页面状态；`promptReady: false` 的按上面 `type` 分支处理。其它 `submitted: false`：若返回 `baselineReady: true`（setup 已写基线或快照兜底前基线核验通过），确认提示词仍在输入框后手动补点发送成功，同样可直接跑第 2 段（传返回的 `tabId`）与第 3 段（传返回的 `genId`）；若 `baselineReady: false` 则先恢复页面/连接、勿盲点发送或重跑；**不要原样重跑第 1 段以免重复提交**。
- 若 `submitted: true` 但 `ratioOk: false`：提示词**已经发出**，不要重跑第 1 段（会重复扣生图额度）。用 `snapshot`/`locate` 手动在页面上补选目标宽高比（若图已按错误比例生成，先看图比例是否仍满足裁切安全带再决定是否重抽）。
- **多轮并行/交错运行与复用边界**：默认每轮第 1 段各自 `tab_open` 新建独立标签页，互不覆盖页面 `window` 基线；调用方只需分别记录每轮返回的 `tabId`/`genId`/`groupId` 并传给对应第 2/3 段，不要混用不同轮次的 `tabId`。只有显式传 `inputs.tabId` 复用标签时才会 `goto` 该页并清空其 `window` 基线与未取回的图——因此传 `tabId` 前调用方必须确认该标签归属明确且上面没有正在跑的上一轮任务。第 2 段与第 3 段同样只接受本轮第 1 段返回记录或用户明确指定的 `tabId`，并在读取前校验当前页面仍在 `https://gemini.google.com`。

## 第 2 段 `run_code`：等图并转 dataURL（幂等可续等；务必给 `run_code` 传 `timeout_ms: 360000`）

传入 `inputs: { tabId: 第1段返回的tabId }`。每次 `evaluate` 只轮询 18 秒（远低于 90s 工具超时），累计最多等约 280 秒。传入的 `tabId` 必须是本轮第 1 段返回记录（或局部改图记录）或用户明确指定的标签页 id，不凭 Gemini URL 从共享组里挑标签。若返回 `pending: true`（Gemini 排队慢），**原样再运行一次本段**即可继续等（基线 `__geminiBaseSrcs` 已在提交前保存，不会误拿旧图，也不会重复发提示词）。若返回带 `transient: true` 的 `pending: true`（遇到一次可恢复异常或返回解析异常），间隔几秒后重跑本段；连续 3 次 `transient: true` 则先 `snapshot` 查标签页状态。若报 `baseline __geminiBaseSrcs missing`（页面刷新/整页跳转导致基线丢失），不要继续等，先用 `snapshot` 查看页面状态：**只要提示词可能已经发出（含第 1 段报错后手动补输发出的），绝不要重跑第 1 段**（会重复发送扣费；应核实是否已出图，已出图则按页面状态人工/快照核对处理，未出图请用户在页面确认后再操作）；只有确认提示词从未发出时才考虑重跑第 1 段（默认新开标签）。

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
      if (location.protocol !== 'https:' || location.hostname !== 'gemini.google.com') return { ok: false, fatal: true, error: "tab left https://gemini.google.com (now " + location.href + "); refusing to read non-Gemini page", url: location.href };
      if (!window.__geminiBaseSrcs) return { ok: false, fatal: true, error: "baseline __geminiBaseSrcs missing (page reloaded or navigated); do NOT blindly re-run stage 1 if prompt may already be sent" };
      const base = window.__geminiBaseSrcs;
      const tStart = Date.now();
      while (Date.now() - tStart < 18000) {
        const cands = [...document.querySelectorAll('img')].filter(i => i.src && !base.has(i.src) && !/预览图|preview/i.test(i.alt || '') && i.naturalWidth >= 800 && i.getBoundingClientRect().width > 100);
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
      const stillRunning = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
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

建议给 `run_code` 传 `timeout_ms: 360000`（2K/4K 大图 PNG 分片可能有几百片，默认 120 秒超时偏紧）。传入 `inputs: { tabId: 上面同一个tabId, outDir: 目标图片目录绝对路径, mode: "wechat", scriptPath: cover_tools.py 的绝对路径, genId: 第1段或第2段返回的genId（可选，建议传） }`（`scriptPath` 从本 `SKILL.md` 所在目录拼出；`mode` 缺省 `"wechat"` 生成 `cover.png`、`cover.jpg`、`cover_900x383.jpg`；普通配图传 `"raw"` 只落 `cover.png`，可用 `prefix` 改文件名前缀——支持以连字符开头的 `prefix`（如 `"-poster"`））。传了 `genId` 时会校验页面上的图确实属于本轮生成，不一致直接报错而不落盘。

第 3 段是跨平台的：它把一个短命的包装脚本 `.__gemini_cover_run_<id>.py` 与一份 JSON 配置写进工作区根目录，包装脚本用 `subprocess` 以 **argv 数组**调用 `cover_tools.py`，因此完全不经过 shell 引号、任何值都不会被 shell 展开或执行。它需要 Python 3 + Pillow，以及可写的工作区根目录；先试 `python3`，只要 `--init` 失败（起不来、没装 Pillow 等）就自动回退 `python`。由于全程不依赖任何 shell 语法，它不绑定特定 shell，设计上在 macOS / Linux / Windows 上行为一致；目前只有 macOS 做过端到端实测。包装脚本结束时会删除临时 b64 文件、配置与自身；若在包装脚本跑完之前就中断（例如两个解释器都起不来），工作区根目录可能残留包装脚本和／或配置文件，系统临时目录里也可能残留临时 b64 文件（`gemini_cover_*.txt`），均可手动删除。第 3 段不发送任何内容、不扣生图额度，因此第 3 段任何 `ok: false`（包装脚本／配置／临时文件写入失败、拿不到临时路径、`genId` 不符、非 Gemini 来源）修好原因后用同一 inputs 重跑即可。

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
const metaRaw = unwrap(await mb("evaluate")({ tabId, expression: "JSON.stringify({ hostOk: location.protocol === 'https:' && location.hostname === 'gemini.google.com', url: location.href, len: (window.__geminiCoverPng || '').length, genId: window.__geminiCoverGenId || null })", maxChars: 500 }));
const metaObj = typeof metaRaw === "string" ? JSON.parse(metaRaw) : metaRaw;
if (!metaObj || metaObj.hostOk !== true) return { ok: false, error: "tab is not on https://gemini.google.com; refusing to read image from non-Gemini page", url: metaObj && metaObj.url, tabId };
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
// Cross-platform decode: no /tmp, no shell quoting, no rm, no python3-only assumption (falls back to python).
// A tiny runner is written to a relative path in the workspace root; every path and option travels through a JSON config,
// and the runner calls cover_tools.py with an argv array via subprocess, so no shell ever sees the values.
const RUN_ID = Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
const RUNNER_REL = ".__gemini_cover_run_" + RUN_ID + ".py";
const CFG_REL = ".__gemini_cover_run_" + RUN_ID + ".json";
const RUNNER_SRC = [
  "import json, os, subprocess, sys, tempfile",
  "",
  "def main():",
  "    here = os.path.dirname(os.path.abspath(__file__))",
  "    cfg_path = os.path.join(here, " + JSON.stringify(CFG_REL) + ")",
  "    if len(sys.argv) > 1 and sys.argv[1] == '--init':",
  "        try:",
  "            import PIL  # noqa: F401",
  "        except Exception as e:",
  "            sys.stderr.write('Pillow is required by this runner: ' + str(e))",
  "            return 3",
  "        fd, path = tempfile.mkstemp(prefix='gemini_cover_', suffix='.txt')",
  "        os.close(fd)",
  "        os.remove(path)",
  "        print(json.dumps({'ok': True, 'tmpB64': path}))",
  "        return 0",
  "    with open(cfg_path, encoding='utf-8') as f:",
  "        cfg = json.load(f)",
  "    argv = [sys.executable, cfg['scriptPath'], '--b64=' + cfg['tmpB64'], '--out-dir=' + cfg['outDir'], '--mode=' + cfg['mode'], '--prefix=' + cfg['prefix']]",
  "    try:",
  "        p = subprocess.run(argv, capture_output=True, text=True)",
  "        sys.stdout.write(p.stdout)",
  "        sys.stderr.write(p.stderr)",
  "        return p.returncode",
  "    finally:",
  "        for f in (cfg.get('tmpB64'), cfg_path):",
  "            try:",
  "                if f and os.path.exists(f):",
  "                    os.remove(f)",
  "            except OSError:",
  "                pass",
  "        try:",
  "            os.remove(os.path.abspath(__file__))",
  "        except OSError:",
  "            pass",
  "",
  "sys.exit(main())",
  "",
].join("\n");
const wrRunner = await tools.write({ path: RUNNER_REL, content: RUNNER_SRC });
if (wrRunner && wrRunner.isError) return { ok: false, error: "write runner failed (the workspace root must be writable)", detail: String(wrRunner.output || "") };
// The two command strings below contain no quotes and no shell metacharacters, so bash / PowerShell / cmd behave identically.
let py = "python3";
let init = await tools.bash({ command: py + " " + RUNNER_REL + " --init" });
if (!init || init.isError || (init.data && init.data.exitCode !== 0)) {
  py = "python";
  init = await tools.bash({ command: py + " " + RUNNER_REL + " --init" });
}
const initLine = String((init && init.output) || "").split("\n").filter((l) => l.trim().startsWith("{")).pop() || "{}";
let tmpB64 = null;
try { tmpB64 = (JSON.parse(initLine) || {}).tmpB64 || null; } catch (e) { tmpB64 = null; }
if (!tmpB64) return { ok: false, error: "could not obtain a temp path from the runner (needs python3 or python with Pillow)", detail: String((init && init.output) || ""), interpreter: py };
const wrB64 = await tools.write({ path: tmpB64, content: full });
if (wrB64 && wrB64.isError) return { ok: false, error: "write temp b64 failed", detail: String(wrB64.output || "") };
const wrCfg = await tools.write({ path: CFG_REL, content: JSON.stringify({ scriptPath, tmpB64, outDir, mode, prefix }) });
if (wrCfg && wrCfg.isError) return { ok: false, error: "write runner config failed", detail: String(wrCfg.output || "") };
const run = await tools.bash({ command: py + " " + RUNNER_REL + " --run" });
const out = (run && run.output) || "";
const line = out.split("\n").filter((l) => l.trim().startsWith("{")).pop() || "{}";
let parsed;
try { parsed = JSON.parse(line); } catch (e) { parsed = { ok: false, raw: out.slice(0, 500) }; }
return { ok: !!(parsed.ok === true && run && !run.isError && run.data?.exitCode === 0), result: parsed, charCount: full.length, interpreter: py };
```

## 视觉核对（必做）与写入文章

1. **核对文字与裁切**：
   - 主模型能直接看图：用 `read` 读 `<outDir>/<prefix>.jpg`（或 900×383 版；`mode:"raw"` 时读 `<outDir>/<prefix>.png`），逐字核对标题、每张卡片数字与价格、以及裁切安全区。**先确认隐私要求**：若用户要求图片仅本地处理 / 明确不要外发（例如「不要上传」「本地隐私」「local only」），则**不要用 `read` 读这张图**（`read` 会把图片作为多模态输入发给当前模型提供方），也不要走下面的临时上传外发路径，改为请用户自己在本地看图核对，绝不静默读取或上传。
   - 主模型不能内联读图（`read` 提示不支持该模态）：**默认不上传，必须先取得用户明确同意**——先向用户说明下面的路径会把图片临时外发到可访问的外部 URL（用完即失效），并询问是否同意；**只有用户明确同意后**，才**先加载 `mcode-tools-master` skill**（凡跑 `mcode-tools` 命令前必须先加载），再执行 `mcode-tools upload_temp_url <图片路径>` 拿 `temp_url`，然后 `mcode-tools connector call connector__matrix__describe_images --args-file <json>`（参数结构 `{"image_info":[{"url":"<temp_url>","prompt":"逐字核对标题/副标题/每张卡片名称与数字/价格是否有错别字，2.35:1 裁切后是否有文字被切"}]}`）核对。若用户拒绝、未明确同意，或要求图片仅本地处理 / 明确不要外发（例如「不要上传」「本地隐私」「local only」），**必须跳过下面的临时上传外发路径**，改为请用户自己看图核对（或只用本地方式），绝不静默上传。
   - 核对不通过：优先用下面「局部改图」只改错的那处数字/文字，或改提示词重跑三段。
2. **公众号封面写入 `article.md`（仅在写公众号文章且工作区有 `article.md` 时做）**：
   - 以第 3 段返回的 `result.files` 中**实际生成的封面大图 JPG**（即 `files` 里扩展名为 `.jpg` 且 `w` 为 `2400`（封面大图固定宽 2400，小图宽为 900）的那条记录，其 `file` 字段就是绝对路径）为准，计算它相对该 `article.md` 所在目录的相对路径 `relCover`（路径分隔符统一为正斜杠 `/`；可用 `python3 -c "import os,sys;print(os.path.relpath(sys.argv[1],sys.argv[2]))" <封面大图绝对路径> <article.md所在目录>` 得到相对路径）。建议第 3 段 `outDir` 直接传 `article.md` 同级目录下的 `images/`。
   - 在 `# 一级标题` **下一行**插入独立成行的 `![封面：<内容概括>](<relCover>)`：默认前缀 `cover` 且 `outDir` 为同级 `images/` 时即 `![封面：<内容概括>](images/cover.jpg)`；自定义前缀（如 `poster`）时写 `![封面：<内容概括>](images/poster.jpg)`，**不要写死 `images/cover.jpg`**，也不要用 HTML 注释。
   - 转换脚本属于另一个独立的 `wechat-publish` 技能，**不在本插件包内**：仅当 `test -f ~/.agents/skills/wechat-publish/scripts/transform.py` 且目标存在 `articles/<slug>/article.md` 时，才运行 `python3 ~/.agents/skills/wechat-publish/scripts/transform.py articles/<slug> --author <作者>`（若用户自定义过摘要/作者参数沿用原参数），并核对 `report.json` 的 `cover` 为 `images/cover.jpg`（注意：`transform.py` 会把封面统一重命名为 `cover` 存进它自己的输出目录 `<article>/wechat/images/` 下，`report.json` 里的 `cover` 是相对其 `wechat` 输出目录的路径，与源封面文件名无关，因此这里核对固定值即可，不要和相对 `article.md` 的 `relCover` 比较相等）、`warnings` 为空；脚本不存在时直接跳过此步（封面图片本身已生成完毕，不算失败，可提示用户手动发布）。
3. **收尾与结果页保留（区分 `tab_close` 与 `group_done keep=true`）**：先确认用户意图（确认看完要清理 / 默认不动 / 明确要求保留结果页）。只针对本轮第 1 段返回并记录的 `tabId`（局部改图则为已核对的同一 `tabId`）与第 1 段返回的 `groupId` 操作，`browser` 用本轮绑定值（默认 `"chrome"`，下例写 `chrome` 时可替换）：
   - **用户确认看完、需要清理（默认清理路径）**：调用 `mcp__mcode-browser__tab_close({ tabId, browser })`（`run_code` 内写 `await tools["mcp__mcode-browser__tab_close"]({ tabId, browser })`）只关闭本轮这一个标签。**绝不**给 `tab_close` 传 `groupId`，也**绝不**在关闭清理场景调用 `group_done`（不带 `keep: true` 的 `group_done` 会关闭整组标签）。用户既没让清理也没要求保留时默认不动标签；但注意扩展对未 `keep` 的标签组有约 30 分钟闲置自动回收机制（见下条），如实告知用户即可，不擅自关闭。
   - **用户明确要求保留结果页**：**只「不调用 `tab_close`」不够**——`mcode-browser` 扩展每分钟跑 `reapIdle()`，会把闲置约 30 分钟且未标记 `kept` 的标签组整组自动关闭。必须接入官方非关闭保留路径：调用 `mcp__mcode-browser__group_done({ groupId: Number(groupId), keep: true, browser })`（`run_code` 内写 `await tools["mcp__mcode-browser__group_done"]({ groupId: Number(groupId), keep: true, browser })`）。**只传 `groupId`、`keep: true`、`browser`，不要传 `task`**（传 `task` 或 `sessionTitle` 会在 `resolveGroup` 中触发重命名并把已有 `meta.kept` 重置为 `false`）。按官方 `finishGroup` 源码语义：`keep: true` **关闭 0 个标签**，只设置组级 `meta.kept = true`、组折叠并加 `✓` 前缀、排除闲置自动清理（扩展没有单标签粒度的 `kept` 开关）。**保留是否成功必须核对返回文本**：官方成功文案为 `Kept N tab(s) in group "…" (collapsed, excluded from auto-cleanup).`——必须确认返回文本含 `Kept ` 且含 `tab(s) in group` 才算生效（不要只看没报错：组已被回收或接管时官方 `group_done` 会返回**非错误**文本 `Group N is not available any more … nothing to clean up`，这种文案也按未生效处理）。若该组是与其它任务共享的组，这会把**整组**标为保留（同样不关闭组内任何标签，只是之后该共享组不会被闲置自动回收），执行前/回复里向用户说明标签组名（`✓` 开头）与影响。
   - **跨轮保留会被重置的机制与恢复规则**：官方 `resolveGroup` 只要匹配到组且调用带 `task` 或 `sessionTitle`（桌面端本地桥接会自动注入 `sessionTitle`），就会把该组 `meta.kept` 重置为 `false`；桌面端带 `session` 时还会优先匹配到本会话的第一个组，所以**新一轮第 1 段的 `group_status`/`tab_open` 可能把上一轮已保留的结果组悄悄重置回未保留状态**。因此：主会话应记录本对话内曾为哪些 `groupId` 按用户要求设置过 `keep=true`；在后续任何一轮跑完浏览器操作、执行收尾时，若用户仍希望那些上一轮结果页保留，必须在**本轮所有 `group_status`/`tab_open` 都结束之后**，对每个仍需保留的 `groupId` 重新调用一次 `group_done({ groupId, keep: true, browser })` 并逐个核对返回含 `Kept`（若用户表示上一轮的图不用保留了，则不再补 `keep` 并在回复里说明上一轮保留已随新操作失效）。收尾做完后不要再对同一组发起**任何** `group_status`/`tab_open`（含不带 `task` 的——桌面端桥接会自动注入 `sessionTitle`，不带 `task` 同样会把 `meta.kept` 重置回 `false`）。
   - **保留失败/归属受限时的诚实降级**：若按上述参数调用 `group_done` 出现 `isError`（例如跨会话共享组报 `belongs to another conversation`），**或返回文本不含 `Kept ` / 含 `nothing to clean up` / `not available any more` 等非保留成功文案**（包括组已被用户改名接管、过期 `groupId` 等情况），一律视为未生效，**不要**改试关闭命令，也**不要**谎称已防闲置回收。如实告诉用户结果所在 `tabId` 和组名/`groupId`，说明「因标签组归属其它会话/已不归本对话管理，未能设置 `keep=true`，闲置约 30 分钟仍可能被自动清理；如需长期保留，请把该标签拖出 MiniMax 标签组或手动重命名该标签组后继续查看」。另外，若保留未生效且用户在等结果页，可在诚实说明的同时建议用户手动把标签拖出 MiniMax 标签组（用户改名/移出的标签组不受 `reapIdle` 管理），不要反复自动重试 `group_done`。

## 局部改图（基于已有封面改字/换色，避免整张重抽）

实测结论（2026-12-26）：
- 页面上「上传照片 / Upload a photo」按钮（`<button class="start-card-upload-button">`）**不能**直接传给 `attach_files`（会报 `not an <input type="file"> and has no associated file input`）。真正收图片的是隐藏的 `input[type=file][accept*="image"]`，外层 `.hidden-uploader` 带 `aria-hidden="true"` 导致它拿不到快照 ref。正确做法是先临时去掉该父容器的 `aria-hidden` 并展开尺寸，`snapshot` 拿到 `file` ref 挂载后**立即恢复**，再轮询确认参考图缩略图出现。
- 发送后参考图在消息气泡里复用同一 `blob:` URL（已在 `__geminiBaseSrcs` 基线内，不会被第 2 段误当新图）；第 2 段也额外排除了 `alt` 含「预览图」或 `preview` 的图（2026-12-29 英文界面实测：发送前输入框里的缩略图 `alt` 为空、宽 256；发送后消息气泡里的参考图 `alt` 为 `Uploaded image preview`、宽 1024，会被尺寸条件放行，所以这条 `alt` 规则在英文界面同样必要；生成图 `alt` 为 `, AI generated`，不会被误排）。局部改图脚本沿用当前会话比例（要改比例请在改图提示词里写明）。

流程：在归属明确的 Chrome Gemini 会话标签页里跑。`inputs.tabId` 只能是：当前图片流程第 1 段返回并记录的 `tabId`、调用方已记录的工作台 `tabId`、或用户明确指定要修改的标签页 id——**不要**仅凭「组内某标签 URL 属于 Gemini」从共享组里挑标签改图（没有归属证据时如需新工作台，先用 `tab_open` 打开 `https://gemini.google.com/image` 拿到新 `tabId` 再改图，但注意全新 `/image` 会话没有上一轮上下文，局部改字通常应沿用原会话标签）。脚本在改图准备开始与挂载参考图前一刻都会校验 `location.hostname === 'gemini.google.com'`，并在挂载前核对带本轮唯一标记的图片 `input` 控件仍存在；任一不符即中止、不调用 `attach_files`。改图脚本本身不新建标签组或标签页，依次跑：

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
const UP_TOKEN = "geu_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
const UP_LABEL = "gemini-edit-upload-" + UP_TOKEN;

const un = unwrap(await mb("evaluate")({
  tabId, maxChars: 500,
  expression: `(() => {
    if (location.protocol !== 'https:' || location.hostname !== 'gemini.google.com') return { ok: false, originMismatch: true, url: location.href, error: "current tab origin is " + location.origin + ", expected https://gemini.google.com" };
    const inp = [...document.querySelectorAll('input[type=file]')].find(e => (e.accept || '').includes('image/'));
    if (!inp) return { ok: false, error: "image file input not found on page" };
    const wrap = inp.closest('.hidden-uploader') || inp.parentElement;
    window.__preUploadSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src));
    window.__tmpUploadEls = [inp, wrap].map(el => ({ el, css: el.style.cssText, ah: el.getAttribute('aria-hidden'), al: el.getAttribute('aria-label') }));
    inp.setAttribute('data-gemini-upload-token', ${JSON.stringify(UP_TOKEN)});
    inp.setAttribute('aria-label', ${JSON.stringify(UP_LABEL)});
    wrap.removeAttribute('aria-hidden');
    wrap.style.cssText = 'display:block !important; visibility:visible !important; opacity:1 !important; width:220px !important; height:44px !important; position:fixed !important; left:12px !important; top:12px !important; z-index:2147483647 !important;';
    inp.style.cssText = 'display:block !important; visibility:visible !important; opacity:1 !important; width:200px !important; height:36px !important; position:relative !important; z-index:2147483647 !important;';
    return { ok: true, host: location.hostname };
  })()`,
}));
const restoreUpload = async () => {
  await mb("evaluate")({
    tabId, maxChars: 200,
    expression: `(() => { (window.__tmpUploadEls || []).forEach(({ el, css, ah, al }) => { if (!el || !el.isConnected) return; el.style.cssText = css; if (ah === null) el.removeAttribute('aria-hidden'); else el.setAttribute('aria-hidden', ah); if (al === null || al === undefined) el.removeAttribute('aria-label'); else el.setAttribute('aria-label', al); if (el.hasAttribute && el.hasAttribute('data-gemini-upload-token')) el.removeAttribute('data-gemini-upload-token'); }); window.__tmpUploadEls = null; return true; })()`,
  });
};
if (!un || !un.ok) {
  if (!un || !un.originMismatch) await restoreUpload();
  return { ok: false, stage: (un && un.originMismatch) ? "origin" : "unhide", error: (un && (un.error || un.err)) || "unhide failed", url: un && un.url, tabId };
}

let attachOk = false, attachErr = "", attachStage = "attach";
try {
  const snap = await mb("snapshot")({ tabId, filter: "interactive", maxChars: 25000 });
  // Match only the uniquely tagged file input by its per-run aria-label, never an arbitrary file input
  const fileLine = String(snap.output || "").split("\n").find((l) => /\[(e\d+)\]\s+file\b/.test(l) && l.includes(UP_LABEL));
  const fileRef = fileLine ? (fileLine.match(/^\[(e\d+)\]/) || [])[1] : null;
  if (!fileRef) {
    attachStage = "pre_attach_check";
    attachErr = "tagged file input (" + UP_LABEL + ") ref not found in snapshot; refusing to attach to an untagged file input";
  } else {
    // Re-check origin and tagged image file input immediately before attach_files
    const preAttach = unwrap(await mb("evaluate")({
      tabId, maxChars: 500,
      expression: `(() => {
        const onGemini = location.protocol === 'https:' && location.hostname === 'gemini.google.com';
        const inp = document.querySelector('input[data-gemini-upload-token="' + ${JSON.stringify(UP_TOKEN)} + '"]');
        const box = inp ? inp.getBoundingClientRect() : null;
        return { ok: onGemini && !!inp && inp.isConnected && (inp.getAttribute('type') || '').toLowerCase() === 'file' && !!box && box.width > 0 && box.height > 0, url: location.href, hasTaggedInput: !!inp };
      })()`,
    }));
    if (!preAttach || preAttach.ok !== true) {
      attachStage = "pre_attach_check";
      attachErr = "pre-attach check failed (expected https://gemini.google.com and visible tagged image file input); upload aborted: " + JSON.stringify(preAttach);
    } else {
      const at = await mb("attach_files")({ tabId, ref: fileRef, paths: [refImagePath] });
      attachOk = !at.isError;
      if (!attachOk) attachErr = String(at.output || (at.error && at.error.message) || "attach_files error");
    }
  }
} finally {
  await restoreUpload();
}
if (!attachOk) return { ok: false, stage: attachStage, error: attachErr.slice(0, 400), tabId };

const thumbOk = unwrap(await mb("evaluate")({
  tabId, maxChars: 200,
  expression: `new Promise(res => { const t0 = Date.now(); const iv = setInterval(() => { const t = [...document.querySelectorAll('img')].find(i => i.src && i.src.startsWith('blob:') && i.naturalWidth >= 100 && (!window.__preUploadSrcs || !window.__preUploadSrcs.has(i.src))); if (t || Date.now() - t0 > 15000) { clearInterval(iv); res({ ok: !!t }); } }, 400); })`,
}));
if (!thumbOk || !thumbOk.ok) return { ok: false, stage: "thumb", error: "reference thumbnail did not appear within 15s; check file format", tabId };

let ref = null;
for (const q of ["为 Gemini 输入提示", "Enter a prompt for Gemini"]) {
  try {
    const loc = await mb("locate")({ tabId, query: q, limit: 5 });
    const rm = String(loc.output || "").match(/\[(e\d+)\]/);
    if (rm) { ref = rm[1]; break; }
  } catch (e) {}
}
const PICK_EDITOR_JS = "(() => { const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }; const all = [...document.querySelectorAll('[contenteditable=\"true\"],[role=\"textbox\"]')].filter(vis); const aria = (e) => (e.getAttribute ? (e.getAttribute('aria-label') || '') : ''); return all.find(e => /为 Gemini 输入提示|Enter a prompt for Gemini/i.test(aria(e))) || all.find(e => e.getAttribute && e.getAttribute('role') === 'textbox') || all[0] || null; })()";
const readPromptExpr = `(() => {
  const norm = (s) => String(s == null ? '' : s).replace(/[\\u200b\\u200c\\ufeff]/g, '').replace(/\\u00a0/g, ' ').replace(/\\r\\n/g, '\\n').trim();
  const el = ${PICK_EDITOR_JS};
  const raw = el ? (el.tagName === 'TEXTAREA' ? el.value : (el.innerText !== undefined && el.innerText !== null ? el.innerText : (el.textContent || ''))) : '';
  return { ok: !!el && norm(raw) === norm(${JSON.stringify(PROMPT)}), found: !!el, actualLen: norm(raw).length, expectedLen: norm(${JSON.stringify(PROMPT)}).length };
})()`;
const readPrompt = async () => {
  const r = unwrap(await mb("evaluate")({ tabId, maxChars: 1000, expression: readPromptExpr }));
  return (r && typeof r === "object") ? r : { ok: false };
};
const saveBaseline = async () => {
  try {
    const r = await mb("evaluate")({
      tabId, maxChars: 1000,
      expression: `(() => { window.__geminiBaseSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src)); window.__geminiCoverPng = null; window.__geminiGenId = ${JSON.stringify(GEN_ID)}; return { ok: window.__geminiBaseSrcs instanceof Set && window.__geminiGenId === ${JSON.stringify(GEN_ID)}, count: window.__geminiBaseSrcs.size, genId: window.__geminiGenId }; })()`,
    });
    const v = unwrap(r);
    return !!(r && !r.isError && v && v.ok === true && v.genId === GEN_ID);
  } catch (e) {
    return false;
  }
};
if (ref) {
  await mb("type")({ tabId, ref, text: PROMPT, clear: true });
}
let promptChk = await readPrompt();
if (!promptChk.ok) {
  const ie = await mb("evaluate")({
    tabId, maxChars: 1000,
    expression: `(() => { const el = ${PICK_EDITOR_JS}; if (!el) return false; el.focus(); document.execCommand('selectAll', false, null); const ok = document.execCommand('insertText', false, ${JSON.stringify(PROMPT)}); return ok === true; })()`,
  });
  await mb("evaluate")({ tabId, maxChars: 1000, expression: "new Promise(r => setTimeout(() => r(true), 300))" });
  const ieVal = unwrap(ie);
  const ieOk = !ie || ie.isError ? false : (ieVal === true || ieVal === 'true');
  const afterIe = await readPrompt();
  promptChk = { ...afterIe, ok: ieOk && afterIe.ok === true };
}
if (!promptChk.ok) {
  const baselineReady = await saveBaseline();
  const baseMsg = "edit prompt input read-back mismatch after type and fallback (reference image may already be attached; do not re-run blindly); refusing to click send";
  return { ok: false, stage: "type", tabId, genId: GEN_ID, baselineReady, error: baselineReady ? baseMsg + " (stage-2 baseline pre-saved and verified; after manual send run stage 2 then stage 3 with genId)" : baseMsg + " (stage-2 baseline pre-save FAILED; do not assume stage 2 can run yet — check page/connection and existing images first)", detail: promptChk };
}

const setup = unwrap(await mb("evaluate")({
  tabId,
  maxChars: 2000,
  expression: `(async () => {
    const sleep = (ms) => new Promise(r => setTimeout(r, ms));
    const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    window.__preSetupSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src));
    window.__geminiBaseSrcs = new Set([...document.querySelectorAll('img')].map(i => i.src));
    window.__geminiCoverPng = null;
    window.__geminiGenId = ${JSON.stringify(GEN_ID)};
    const findBtn = (pred) => [...document.querySelectorAll('button, [role=button]')].find(b => vis(b) && pred(b));
    const findSend = () => findBtn(b => { const a = ((b.getAttribute('aria-label') || '').trim() || (b.innerText || '').trim()); if (/反馈|feedback/i.test(a)) return false; return a === '发送' || a === '发送消息' || /^Send(\\s+message\\b|$)/i.test(a); });
    const normP = (s) => String(s == null ? '' : s).replace(/[\\u200b\\u200c\\ufeff]/g, '').replace(/\\u00a0/g, ' ').replace(/\\r\\n/g, '\\n').trim();
    let sendBtn = findSend();
    for (let i = 0; i < 20 && (!sendBtn || sendBtn.disabled || sendBtn.getAttribute('aria-disabled') === 'true'); i++) { await sleep(200); sendBtn = findSend(); }
    const pEl = ${PICK_EDITOR_JS};
    const pRaw = pEl ? (pEl.tagName === 'TEXTAREA' ? pEl.value : (pEl.innerText !== undefined && pEl.innerText !== null ? pEl.innerText : (pEl.textContent || ''))) : '';
    const promptReady = !!pEl && normP(pRaw) === normP(${JSON.stringify(PROMPT)});
    let sent = false;
    if (sendBtn && promptReady && !sendBtn.disabled && sendBtn.getAttribute('aria-disabled') !== 'true') { sendBtn.click(); sent = true; }
    return { sent, promptReady, url: location.href, genId: window.__geminiGenId };
  })()`,
}));

let fallbackClicked = false;
let fbBaselineSaved = false;
let fallbackBlocked = null;
if (!(setup && setup.promptReady === false) && (!setup || !setup.sent)) {
  fbBaselineSaved = await saveBaseline();
  if (fbBaselineSaved) {
    const recheck = unwrap(await mb("evaluate")({
      tabId, maxChars: 1000,
      expression: `(() => {
        const norm = (s) => String(s == null ? '' : s).replace(/[\\u200b\\u200c\\ufeff]/g, '').replace(/\\u00a0/g, ' ').replace(/\\r\\n/g, '\\n').trim();
        const el = ${PICK_EDITOR_JS};
        const raw = el ? (el.tagName === 'TEXTAREA' ? el.value : (el.innerText !== undefined && el.innerText !== null ? el.innerText : (el.textContent || ''))) : '';
        const promptOk = !!el && norm(raw) === norm(${JSON.stringify(PROMPT)});
        const generating = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
        const pre = window.__preSetupSrcs;
        const newSincePre = pre ? [...document.querySelectorAll('img')].filter(i => i.src && !pre.has(i.src) && !/预览图|preview/i.test(i.alt || '')).length : -1;
        return { promptOk, generating, newSincePre };
      })()`,
    }));
    if (!(recheck && recheck.promptOk === true && recheck.generating === false && recheck.newSincePre === 0)) {
      fallbackBlocked = (recheck && typeof recheck === "object") ? recheck : { promptOk: false, generating: null, newSincePre: -1 };
    } else {
      const snap2 = await mb("snapshot")({ tabId, filter: "all", maxChars: 12000 });
      const s2 = snap2.output || "";
      const sendLine = s2.split("\n").find((l) => /\[(e\d+)\][^\n]*button[^\n]*"(?:发送|Send(?:\s+message)?)"/i.test(l) && !/\bdisabled\b/.test(l) && !/反馈|feedback/i.test(l));
      const sendRef = sendLine ? (sendLine.match(/\[(e\d+)\]/) || [])[1] : undefined;
      if (sendRef) {
        const fc = await mb("click")({ tabId, ref: sendRef });
        fallbackClicked = !!(fc && !fc.isError);
      }
    }
  }
}
const submitted = !!(setup && setup.sent) || fallbackClicked;
const promptAbort = !submitted && !!(setup && setup.promptReady === false);
return { ok: submitted, submitted, baselineReady: !!(setup && typeof setup.promptReady === "boolean") || fbBaselineSaved, ...(promptAbort ? { stage: "type" } : {}), ...(fallbackBlocked ? { stage: "fallback_blocked", fallbackCheck: fallbackBlocked } : {}), promptReady: setup && typeof setup.promptReady === "boolean" ? setup.promptReady : undefined, genId: (setup && setup.genId) || GEN_ID, tabId };
```

若返回 `ok: false`：先看 `stage`——`validate` 为 `inputs.tabId`/`refImagePath`/`prompt` 缺失或为空（未触碰任何页面），补齐参数后重跑；`origin` 或 `pre_attach_check` 表示目标标签当前不在 `https://gemini.google.com`（或挂载前来源/带标记文件控件丢失），**参考图未上传、提示词未发送**：不要盲目重跑，先确认该 `tabId` 是否仍是用户指定的工作台，必要时提示用户在浏览器里恢复 `https://gemini.google.com/image` 工作台后重试，或改用用户明确指定的正确 `tabId`。`unhide`/`attach`/`thumb` 尚未发送提示词，可在 `snapshot` 排查后处理；`type` 阶段参考图已挂但提示词读回不一致（setup 前读回失败或 setup 发送前复查 `promptReady` 失败，脚本已拦截、**发送按钮未点击**），先 `snapshot` 看输入框与页面状态再手动在页面补输正确改图指令并发送；**手动发送成功后，若报错返回 `baselineReady: true` 则直接跑第 2 段（传返回的 `tabId`）和第 3 段（传返回的 `genId`）**（此时脚本在 `type` 早退前或 setup 内已核验保存当前图片基线与 `genId`）；若返回 `baselineReady: false`，说明基线预置也未成功，先恢复页面/连接并核实是否已出图，勿按已预置基线续跑。两种情况都不要盲目重跑本改图脚本以免重复挂图或重复扣费。

2. **等图与落盘**：本脚本返回 `ok: true` 后，直接跑**第 2 段**（传同一个 `tabId`；若返回 `pending:true` 原样续跑）→ **第 3 段**（传 `tabId`、`outDir`、`scriptPath`、`genId: 本脚本返回的genId`）。
3. **防覆盖、核对与收尾**：想保留上一版对比时，第 3 段先换 `prefix`（如 `cover_v2`）或先备份旧文件；落盘后按上面「视觉核对」逐字核对目标数字确实已改、其它文字未被误改，最后按上面「视觉核对」第 3 条「收尾与结果页保留」规则处理：用户确认看完需清理时只用 `mcp__mcode-browser__tab_close({ tabId, browser })` 关该 `tabId`；用户明确要求保留结果页时在本轮所有浏览器查询/操作结束后调用 `mcp__mcode-browser__group_done({ groupId: Number(groupId), keep: true, browser })`（不传 `task`，关闭 0 个标签、防闲置回收；**必须核对返回文本含 `Kept ` 与 `tab(s) in group`** 才算成功，非错误但未 `Kept` 或报错的均按第 3 条诚实降级处理；`groupId` 优先取本轮第 1 段返回值，手头只有 `tabId` 时可先用 `group_status` 查本任务标签组确认并核对归属、随后立即执行 `group_done` 恢复保留，查不到或归属不明不要猜 `groupId`、直接诚实降级）；绝不调用不带 `keep: true` 的 `group_done` 或给 `tab_close` 传 `groupId`。
