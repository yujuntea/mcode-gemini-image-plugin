---
name: gemini-image
description: "Generate covers, posters, infographics, or reference-image edits with the Gemini web app (Nano Banana 3) in the user's logged-in Chrome, spending Google subscription quota instead of an API key. Use when the user asks to generate a cover / poster / infographic with Gemini, to illustrate an article with Gemini, or to edit an image with Gemini (English or Chinese requests); not for plain text Q&A or when the user explicitly wants MiniMax built-in image generation."
---

# Gemini 网页版生图 / Gemini Web Image Generation（三段脚本化 · 走订阅额度 · 零 API 费）

用 `mcode-browser` 驱动用户 Chrome 里已登录的 Gemini 图片工作台（`https://gemini.google.com/image`），按 **提交 → 等图 → 取图裁剪** 三段 `run_code` 跑完，不拆成十几轮逐步 `locate` / `snapshot` 往返。三段职责单一、超时可控、续等幂等。

Drive the Gemini image workbench (`https://gemini.google.com/image`) in the user's logged-in Chrome with `mcode-browser`, in three `run_code` stages — **submit → wait for the image → fetch and crop** — instead of a dozen `locate` / `snapshot` round trips. Each stage has one job, a bounded timeout and idempotent re-entry. The UI matchers accept both the Chinese and the English Gemini UI (verified on the English UI on 2026-12-29).

## English guide (English Gemini UI / US users)

The Chinese sections below state the same rules in Chinese, and the three `run_code` code blocks are shared and language-neutral — run each block verbatim (the local-edit flow reuses the Stage 1 block with `inputs.refImagePath`). Every UI matcher accepts both languages: prompt box `为 Gemini 输入提示` / `Enter a prompt for Gemini`, aspect ratio `宽高比` / `Aspect ratio`, send `发送` / `Send message`, stop `停止回答` / `Stop response`, uploaded-preview alt `预览图` / `preview` (verified on the English UI on 2026-12-29).

### Hard limits and pitfalls (measured 2026-12)

- **Two timeouts must not collide**: the `run_code` host sandbox times out after 120 s by default (pass `timeout_ms: 360000` for Stage 2); a single `mcp__mcode-browser__evaluate` call times out after about 90 s, so **never poll longer than 20 s inside one `evaluate`** — do long waits as several short `evaluate` calls from the `run_code` loop.
- **No `setTimeout` in the `run_code` sandbox**: wait inside a page `evaluate` (`new Promise(r => setTimeout(...))`); `sleepInPage` already wraps this.
- **Generation can queue for minutes**: about 40 s when fast, more than 4 minutes when queued. Stage 2 is **idempotent and re-entrant**: when it returns `pending: true`, re-run Stage 2 unchanged to keep waiting — it **never re-sends the prompt and never spends extra quota**.
- **Stage 3 runner path (required)**: `stage3_runner.py` and `cover_tools.py` sit in `scripts/` next to this `SKILL.md`. Pass the runner's absolute path as `inputs.runnerPath`, derived from the skill's `Location:` field (that directory + `scripts/stage3_runner.py`; never hard-code a path, so local, marketplace and Git installs all work). The runner is the **trusted entry point**: it resolves `cover_tools.py` relative to itself, so no workspace-writable file can choose which Python code runs; the JSON config carries only data and lives in the private 0700 temp directory. Needs Python 3 (`python3`, falling back to `python`) and Pillow.
- **Maintenance regression self-check (only after editing this skill or its scripts; never part of a normal generation run)**: run `python3 <this SKILL.md's directory>/scripts/regression_test.py` (needs `node`, a Pillow-enabled `python3`, and a POSIX shell — the harness calls `/bin/bash`, so this maintenance self-check runs on macOS/Linux only, not on Windows). It extracts the 3 JS blocks, runs `node --check`, and executes the real `evaluate` expressions against an offline fake DOM for: the send-authorization gate (no in-page click and no snapshot send without `inputs.sendConfirmed === true`), the three-state submit result (confirmed send / explicit not-sent / `send_unknown` with no second click and no baseline re-save; only an emptied prompt editor counts as a send signal, changed non-empty text is `send_unknown`), incomplete send receipts reported as `send_unknown` without a second click, origin-checked in-page prompt writing that never falls back to an arbitrary text box, source refusals that return only a fixed code plus `location.origin` (never the full href), an invalid explicit `tabId` rejected before any browser call, `tab_open` blank-tab reuse refused, `group_status` error text and NEEDS_HUMAN reasons preserved, the snapshot fallback matching `发送` / `发送消息` / `Send` / `Send message`, shared-group isolation and explicit-`tabId` rules, an explicit `tabId` refused without creating a group, Stage 2 genId ownership (including a page whose genId was replaced by another run) and Stage 2 terminal tool errors (closed tab, human handoff, explicit refusal to retry) staying non-pending, candidate attribution (generated-`alt` or model-response container, a 756×1344 portrait result accepted, late-loading historical images and uploaded previews rejected), candidate images limited to model replies that are new since the pre-send baseline, the unified Stage 1 reference-image edit mode (`referenceAttached` / `previewOk` on every return, `origin_after_attach` staging, `attach_unknown` before the prompt is written, the strict attach-receipt line parser that only trusts the header's own fileRef and the exact full path and never reads protocol flags from data lines, the explicit-input-area-only reference-thumbnail proof that rejects body/html roots, out-of-area upload controls and lazy-loading historical images), Stage 3 structured tool errors with per-slice genId checks and zero disk writes on refusal, runner module isolation against a workspace `json.py` / `PIL.py` that raises, the private 0700 temp directory with `--cleanup` on every early return, a state file deleted after a successful `--init` reported as a residual with its directory preserved, and residuals from every init/run/cleanup attempt collected together, the cleanup trust boundary (a replaced or incomplete state handle deletes nothing and reports `residual`), cleanup with every interpreter that started the runner, `cover_tools.py` output-group mutual exclusion shared by plain and `--overwrite` runs (interleaved success/failure) and inode-checked placeholder release / exclusive name reservation / symlink refusal / explicit `--overwrite` / plain-name prefix rules (drive letters, separators and `..` refused) / private 0600 new files / permissions that never widen on overwrite / a failed later write keeping completed files / ASCII-only JSON under a non-UTF-8 pipe, the interpreter fallback that keeps the original interpreter's virtualenv, cropping ratios, and Chinese/English UI parity (including never clicking a `Send feedback` decoy button), plus the bilingual `plugin.json` display fields, the active-data-dir registry ownership rules (default vs current data dir, PATH derivation, fail-closed when unknown), the stable group title and serialGroupConfirmed gate, private reference snapshot upload/cleanup and UNC paths, the official stale-ref refusal, INPUT draft reads, browser-call rejection wrapping, the validated --init receipt and cleanup without a config path. It must print `PASS` and exit 0.
- **Page details**: open `https://gemini.google.com/image` directly (do not detour through the `/app` menu). The aspect-ratio button appears only after text is in the prompt box, and picking a ratio changes the send button ref, so click in-page (snapshot ref only as a fallback) and never pass refs across tools.
- **Fetching the image**: the generated image is a `blob:` URL. Store it with canvas `toDataURL` in `window.__geminiCoverPng`, then read it back inside `run_code` in **58000-character slices with `maxChars: 60000`**. **Do not click the page "Download" button** (nothing lands in `~/Downloads`); **do not fetch a local HTTP receiver from the page** (an HTTPS page calling `http://127.0.0.1` is blocked with `Failed to fetch`).
- **Tab ownership and keep discipline**: this skill targets Google Chrome (Stage 1 passes `browser: "chrome"` explicitly; `inputs.browser: "edge"` overrides it). Every default run opens its own **fresh tab** with `tab_open`. The tab group follows the host's official **one-group-per-session** semantics (verified 2026-12-31 on the desktop extension: two different task titles in one session return the SAME `groupId`), the group title is the stable, readable `GROUP_TASK` (never a random per-run prefix, so consecutive runs reuse the same group name and do not restart the shared group's metadata); the title is only a label, **not an isolation mechanism** — never rely on it to keep another task's tabs out, and when another task's group is still in use, coordinate that task's cleanup first or run parallel generations in a separate session. Record and use the ACTUAL `groupId` and group title returned by `group_status`; on a host that matches groups only by task title, re-pass the same `groupTask` when explicitly resuming this run. Every run probes `group_status` with that plain `GROUP_TASK`. `GROUP_TASK` is a naming title, not a hard isolation boundary — a host that matches by session may still keep several runs in one session group, so the group may contain other runs' or the user's tabs. **Ignore the generic advice that `group_status` output always appends** (`use goto in the existing tab`, `call group_done (keep=true only if ...)`): never `goto` a tab just because it is in the group, and never finish with a `group_done` that lacks `keep: true`. Stage 1 always opens a fresh tab with `tab_open`; it reuses a tab only when the caller explicitly passes `inputs.tabId` (recorded by this flow or named by the user) **and** that id appears in this group's `• tabId N` lines, otherwise it returns `stage: "explicit_tab_not_in_group"` and navigates nothing. Operate only on this run's `tabId`. To clean up, close just this run's tab with `tab_close({ tabId, browser })`; only when the user explicitly wants the result page kept, use `group_done({ groupId: Number(groupId), keep: true, browser })` (the non-closing keep path, see "Cleanup" below); never call `group_done` without `keep: true` and never pass `groupId` to `tab_close`.
- **Browser binding on every call**: `inputs.browser` ("chrome" by default, "edge" when the user works in Edge) is not only used to open the tab — every browser call of Stage 1 (including its reference-image edit mode), Stage 2 and Stage 3 carries the same `browser` value together with this run's `tabId` and `genId`, so two runs interleaved across Chrome and Edge can never route a call into the other run's browser. **Before entering this flow, look at which browser the conversation has already been using** (the `browser` value of its most recent browser call, or the browser the user named): when that is Edge, pass `browser: "edge"` instead of letting the default flip the Gemini run to Chrome; only switch browsers when the user explicitly asks to. **An explicit `browser` updates the session's default routing**: after a call that carries `browser: "edge"` (or `"chrome"`), later browser calls in the same conversation that omit `browser` default to that browser — so a run never relies on that implicit default. Before switching to another browser for a different task, record the original task's `browser`; before resuming the original task, explicitly pass its original `browser` again (do not rely on auto-routing by `tabId` alone), and pass the explicit `browser` on every call of a run. Record `browser` with `tabId` / `genId` / `groupId` and pass it to the later stages.
- **Tab ownership is settled before `tab_open` runs**: `tab_open` reuses the first unreserved blank tab in the group **and navigates it inside the same call**, so once it has run the tab is already gone. Stage 1 therefore asks `group_status` **without** creating first: a group it has to create itself comes with one `about:blank` tab that belongs to this run and is used normally, while a group that already existed and holds a blank tab (or a tab whose URL the host will not reveal) stops at `stage: "open_blank_tab_in_group"` **before** `tab_open` — nothing was opened, navigated, typed or sent. Close that tab, or confirm it is free and pass it as `inputs.tabId`, then re-run. `stage: "open_reused_tab"` is the last-resort guard for a blank tab that appeared after the snapshot: by then `tab_open` has **already navigated** that tab to the workbench address, but nothing was typed or sent. A blank tab inserted by another task between the probe and `tab_open` cannot be told apart from this run's own, so a run **without** an explicit `inputs.tabId` must also carry `inputs.serialGroupConfirmed: true` (the caller confirmed this session's tab group is used serially); otherwise Stage 1 stops at `stage: "serial_confirm_required"` right after the probe and **before** `autoCreate: true` / `tab_open` — nothing was created, navigated, typed or sent. When concurrency cannot be ruled out, pass a confirmed explicit `inputs.tabId` or use a separate session.
- **`groupId` comes from a strict block parser**: `group_status` is parsed block by block — a header line must match `Your MiniMax Code tab group … (groupId N, K tab(s)` and a `• tabId N:` line is always a tab line, never a header — so other conversations' groups (printed as bare titles, even a title containing `tab group` / `groupId N`) and tab titles can never spoof a second group block. Stage 1 returns `groupId` only after checking it belongs to a group block that holds this run's `tabId` (re-querying `group_status` once when multiple group blocks were parsed); if it cannot be uniquely confirmed, `groupId` is omitted — do not call `group_done` in that case.

### Prompt template

The Chinese template below works well for WeChat article covers: 16:9 with a horizontal safe band in the middle (about 12% empty at the top and bottom so it crops to 2.35:1), main title plus subtitle, up to 4 frosted-glass cards, one gold highlight, style and prohibitions. **Numbers must match the article.** For other uses, change the ratio or purpose wording and pass `mode: "raw"` in Stage 3 (keeps the original `cover.png`, no 2.35:1 crop).

### Stage 1 `run_code` — open the workbench → type the prompt → pick the ratio → send (returns in about 10–20 s; does not wait for the image)

Pass `inputs: { prompt: "<full prompt>", aspectRatio: "16:9", groupTask: "Gemini cover", browser: "chrome", sendConfirmed: true, serialGroupConfirmed: <true when no explicit tabId>, tabId: <optional reusable tab id>, workbenchUrl: <optional same-origin workbench URL> }` (`aspectRatio`, `groupTask`, `browser`, `tabId` and `workbenchUrl` are optional; `browser` defaults to `"chrome"` and must be `"chrome"` or `"edge"`; **`sendConfirmed: true` is required before anything happens** — without it the stage returns `stage: "await_send_confirm"` **before any browser call**: no tab is opened, no prompt is written into any page and nothing is sent; pass `tabId` only when the caller explicitly knows and confirms the tab is reusable — the script requires it to be a positive integer listed in this group's `group_status` tabs, otherwise it refuses before any browser call; without `tabId` the run first asks `group_status` without creating, so a group it creates itself is used normally while a pre-existing group holding a blank tab stops at `open_blank_tab_in_group` before `tab_open`; without `tabId` the run requires `serialGroupConfirmed: true` or stops at `serial_confirm_required` right after the probe and before creating/opening any tab, and an explicit `tabId` skips that check; `workbenchUrl` is only for forcing a UI language, for example `https://gemini.google.com/image?hl=en`, and must be an `https://gemini.google.com` URL with no whitespace, or the script returns `stage: "validate"` without opening a tab; optional `refImagePath` switches the same block into reference-image edit mode: without `tabId` it uses the same full ownership probe and `serialGroupConfirmed` gate as a normal run (group probe, serial confirm, `tab_open`, then upload/verify and write); with an explicit positive `tabId` it only uses that confirmed reusable tab and never probes, creates or renames a tab group and never opens or navigates any tab; it uploads and verifies the reference image before writing the prompt, and every return branch carries `referenceAttached`, `previewOk` and `promptWritten` — see "Local edit" below). Run the Stage 1 code block below verbatim.

Return values and what to do:

- `ok` is `true` only when `submitted && ratioOk`.
- `ratioOk` is confirmed from page state: only an enabled option (disabled / aria-disabled skipped) inside the open ratio menu counts, and the ratio is set only after reading back the menu selection or the ratio button's current value; a click that changes nothing keeps `ratioOk: false` (the prompt is still sent, see below).
- **If `ok: false` comes back with a `stage` (`validate` / `tool_binding` / `composer_check` / `composer_not_empty` / `group` / `open` / `open_blank_tab_in_group` / `open_reused_tab` / `serial_confirm_required` / `reuse_goto` / `origin` / `editor_missing` / `type` / `prepare_unknown` / `genid` / `await_send_confirm` / `send_unknown` / `explicit_tab_not_in_group` / `group_create_unverified` / `fallback_blocked` / `send_ambiguous` / `tab_busy` / `terminal`; in reference-image edit mode also `unhide` / `pre_attach_check` / `attach` / `attach_unknown` / `preview_area` / `thumb` / `preview_lost` / `attachment_set` / `upload_area` / `origin_after_attach` / `ref_path`)**: read the stage before doing anything else. **`validate`** is returned before any browser call (missing or non-string `prompt`, malformed `aspectRatio`, a `browser` other than `"chrome"` / `"edge"`, an explicit `tabId` that is not a positive integer, or a `workbenchUrl` that is not on `https://gemini.google.com` or contains whitespace): fix the inputs and re-run; nothing was opened or sent. **`await_send_confirm`** is also returned **before any browser call**: no tab was opened, no prompt was written into any page and nothing was sent. An unauthorized run therefore performs **no page check at all** — it cannot tell you whether the workbench is reachable, whether the prompt box exists or whether the target aspect ratio is selectable; if you need that before asking the user, confirm it read-only (for example let the user open the page) and never run with `inputs.sendConfirmed: true` just to probe. Tell the user the target site, the prompt summary and that one image generation will be spent, and only after the user explicitly confirms re-run this stage as a normal run with `inputs.sendConfirmed: true` (the blocked run left nothing behind, so there is nothing to resume and no `tabId` to pass back). **`group`** returns a fixed `detail` (the raw tool text can list tab titles and URLs, so it is never echoed) and sets `needsHuman: true` when the tool asks for a human handoff (extension not installed, not enabled, or not connected): follow that reason instead of retrying blindly. The `goto` / `tab_open` / `snapshot` / `click` failure paths likewise return fixed detail only. The `tab_open` tab id is taken only from a structured field or the tool's own `tabId N` line, never by scanning the whole output. **`open`** means `tab_open` returned no usable tab id. **`open_blank_tab_in_group`** means the group already existed and holds a blank tab (or a tab whose URL could not be read), or `group_status` yielded no parsable group block, so `tab_open` could have handed that tab back and navigated it: Stage 1 stopped **before** `tab_open`, so nothing was opened, navigated, typed or sent — close that tab, or confirm it is free and pass it as `inputs.tabId`, then re-run. **`open_reused_tab`** is the last-resort guard for a blank tab that appeared after the snapshot: `tab_open` has **already navigated** that tab to the workbench address, but nothing was typed or sent, and you may only continue by explicitly passing that `tabId` after confirming it is free. **`serial_confirm_required`** means a run without an explicit `inputs.tabId` did not carry `inputs.serialGroupConfirmed: true`, so the auto `tab_open` path cannot atomically guarantee a fresh tab instead of a blank tab inserted by another task after the probe: nothing was created, navigated, typed or sent — confirm this session's tab group is used serially and re-run with `serialGroupConfirmed: true`, or pass a confirmed explicit `inputs.tabId`, or use a separate session. **`reuse_goto`**, **`origin`** and **`explicit_tab_not_in_group`** must not be blindly retried: a retry that keeps the explicit `tabId` only calls `group_status` + `goto` again and opens **no** new tab, while a retry without `tabId` opens another tab. If `explicit_tab_not_in_group` was caused by `group_status` parsing more than one group block (which only happens when another group's title looks like `tab group … groupId N`), re-run **without** `tabId` (a fresh tab) instead of retrying the same id; `origin` results carry only `location.origin`, never the full URL, so no query string or fragment can leak back. **`tool_binding`** means the session's mcode-browser tool binding is missing, ambiguous (more than one binding registered), does not expose the required `evaluate` tool, or is not verified as belonging to the official `mcode-browser` plugin in the **current session's active data-dir registry** (`<activeDataDir>/mcp-runtime-names.json`; the active data dir comes from the host-rendered `{{DATA_DIR}}` skill variable, or when that placeholder is not rendered, from the host-injected bash `PATH` layout `<dataDir>/bin/hosts/<host-id>`), or when the active data dir cannot be determined unambiguously (`active_data_dir_unknown` / `active_data_dir_ambiguous`), or when that registry cannot be read (`registry_unreadable`): no browser call was made and nothing was opened, and no other profile's or default data-dir registry is ever substituted; the error message includes the full probed registry path (`probed registry file`) or `<activeDataDir>/mcp-runtime-names.json` when the directory is unknown — make sure exactly one official browser extension binding is enabled (non-official lookalike tool names are refused) and check that path/reason when it cannot be read. **`composer_check`** / **`composer_not_empty`** are returned for a reused explicit tab before any goto/write/upload when the unsent-draft check could not be verified (including when the prompt input area holding both the prompt box and the image upload control cannot be located), or when the prompt editor/input area already holds draft text or any pending attachment — a file held by any `input[type=file]` (for example a PDF), any image of any size, or a file-card element inside that input area: nothing was navigated, written, uploaded or sent — ask the user to clear that content first. **`attachment_set`** means another unapproved attachment (an image, a file input's file or a file card, not only a large preview image) appeared in the prompt input area beside the confirmed reference preview — or, for a NORMAL (non-reference) run, that ANY unapproved attachment was pending before writing or before either send click (normal generation sends no attachment at all; a missing input area returns `composer_check` instead): nothing was written or sent. **`ref_path`** means the reference image failed the pre-upload verification: Python opens the resolved path without following a final symlink (`O_NOFOLLOW`), reads and Pillow-verifies it through that single file descriptor, and writes the verified bytes into an exclusive 0600 snapshot inside a fresh 0700 per-run private directory; the upload and receipt check use **that snapshot path** (never the original re-resolved path); the snapshot directory is kept until the preview and submit confirmation are finished and removed by the unified `finish()` on every exit, and a cleanup that cannot be verified is reported as `snapshotCleanupFailed: true` with a fixed `snapshotCleanupError` (never the raw tool text). The path is validated by the Python platform's native path rules (a Windows UNC path such as `\\\\server\\share\\ref.png` is accepted; JavaScript only passes the string through without trimming or POSIX absolute-path filtering). When `reason` is `no_pillow`, neither `python3` nor `python` could import Pillow — a dependency gap, not a broken image — install Pillow per the README `-I` virtualenv instructions and retry; `missing` means the file does not exist or is not readable; `bad_path` means the path or its resolved real path contains newline characters; `snapshot_failed` means the private snapshot could not be created: nothing was uploaded, written or sent. **`upload_area`** means the image upload control is not inside an explicit prompt input area (form/composer/input-area, never body/html or a container holding a reply) that also contains the prompt box: nothing was uploaded or sent. **`editor_missing`** means the Gemini prompt box was not found and the script refused to write into an arbitrary text box; on a reused explicit tab it is returned before any `goto`, so nothing was navigated, written or sent. **`type`** means the in-page write did not read back, or the editor changed right before sending, so the send button was **not** clicked — this branch can only happen in a run that already carried `inputs.sendConfirmed: true`, so this generation is authorized: when `baselineReady: true` the pre-click reply baseline is refreshed right before this abort returns, so after you type the prompt manually and send it, Stage 2 only accepts replies that appear after that refresh (run Stage 2 and Stage 3 with the returned `tabId` and `genId`); when `baselineReady: false` do not assume Stage 2 can run. Any *further* generation still needs a new explicit confirmation. **`prepare_unknown`** means the prepare expression failed or was unparsable: nothing was sent and the Stage 2 baseline may be missing. **`genid`** means the page generation id (`window.__geminiGenId`) is no longer this run's genId before a send or fallback click: another run may own the page now; nothing was clicked and the fallback did not run — verify tab ownership before doing anything else (do not continue with the returned `genId`). **`group_create_unverified`** means the group this run asked to create did not come back as exactly one group block holding exactly one `about:blank` tab, so ownership is unclear: nothing was opened, navigated, typed or sent — inspect the group with `group_status` or re-run without `tabId`. **`send_unknown`** means the send expression failed, the direct in-page click's bounded post-click confirmation (no editor clear, no generating state and no new image in a new reply within 8 s) could not confirm, or the fallback click failed or returned an unparsable result, so it is **unknown** whether the send button was clicked: the pre-send baseline and `genId` are preserved, **nothing was clicked again**, and you must not claim that no quota was spent — verify the page (prompt box emptied, stop button, new images) before deciding; if the prompt really was sent, continue with Stage 2 using this `genId`; never re-run Stage 1 while the state is unknown. **`fallback_blocked`** means the snapshot fallback refused to click because the prompt was no longer in the editor, the page was already generating, a new image had appeared since the pre-send baseline, or that baseline could not be verified: this run clicked nothing, but check the page before assuming nothing is running, and never blindly re-run Stage 1. **`send_ambiguous`** means more than one send button matched inside the confirmed prompt input area (or its form): nothing was clicked and the fallback did not run — snapshot the page and verify which control sends the prompt. **`tab_busy`** means the reused explicit tab is already generating for another run (a stop button is visible): nothing was uploaded, written or sent, and the page's genId, baselines and cached image were left untouched — wait for that run and continue it with its own `tabId`/`genId` in Stage 2, or retry later. **`terminal`** means a browser tool call was refused, the user declined it, or the tool explicitly forbade retry: no further page operation, prompt write or baseline save happened after that receipt. **Side-effect judgement**: a stage name alone never proves zero page effects. `validate`, `await_send_confirm` and binding failures raised before any browser call (`tool_binding`, `serial_confirm_required`) are zero-page-effect, and `tool_binding` in Stages 2/3 is raised before any page call; every other failure must be judged together with `referenceAttached` (whether the reference image reached the page), `previewOk` (whether the preview was confirmed), `promptWritten` (whether the prompt text was written into the editor) and the returned `tabId` — when any of them shows a page was opened/navigated or written to, or an attachment (`attachment_set`) was detected after writing, check the page before retrying. **Do not continue to Stage 2 or Stage 3 with the returned `genId` / `baselineReady` after `fallback_blocked` or `send_unknown`** until you have confirmed which generation the page is showing.
- If `submitted: false` comes back without a `stage` (the page expression ran and reported that it did **not** click, and the snapshot fallback found no usable send line): this run clicked nothing; snapshot the tab, confirm the prompt is still in the box and that no generation is running, and only then decide — **never re-run Stage 1 unchanged**, or the prompt may be submitted twice. A reported `promptReady: false` is handled like `type` above.
- If `submitted: true` but `ratioOk: false`: the prompt **was** sent; do not re-run Stage 1 (that would spend quota twice). Pick the wanted aspect ratio manually in the page; if the image came out in the wrong ratio, check whether it still satisfies the crop safe band before deciding to regenerate.
- **Parallel and interleaved runs, and reuse**: every run opens its own tab and keeps its own page `window` baseline (`tab_open` navigates the tab it returns inside the same call, so a sibling run's already-navigated tab is never blank and can never be handed back); record each run's `tabId`, `genId`, `groupId` **and `browser`** and pass them only to that run's Stages 2 and 3 — every browser call of a stage carries that run's `browser` binding, so runs interleaved across Chrome and Edge cannot cross-route. Only an explicit `inputs.tabId` reuse navigates that tab and clears its `window` baseline and any un-fetched image, so confirm ownership and that no earlier run is still working there before passing it. Stages 2 and 3 accept only this run's recorded `tabId` (or one the user explicitly names), require this run's `genId`, and re-check that the page is still on `https://gemini.google.com` before reading.

### Stage 2 `run_code` — wait for the image and convert it to a dataURL (idempotent, re-entrant; pass `timeout_ms: 360000`)

Pass `inputs: { tabId: <Stage 1's tabId>, genId: <Stage 1's genId>, browser: <this run's browser, default "chrome"> }`. A browser tool rejection (a thrown promise) or an auto-resolved binding missing `evaluate` is turned into the existing structured outcomes: a missing `evaluate` fails at `stage: "tool_binding"` before any page call, and a rejection is classified by the existing transient/terminal rules with the raw exception withheld. **`genId` is required**: the stage refuses to run without it, checks `window.__geminiGenId` against it at the start of every poll and again immediately before the canvas write, and never substitutes a value read from the page — so an image produced by another run on the same tab can never be stored as this run's result. Each `evaluate` polls at most 18 s (far below the 90 s tool timeout), about 280 s in total. The `tabId` must be this run's Stage 1 result (or the local-edit record) or a tab the user explicitly named — never pick a tab from a shared group by its Gemini URL. `pending: true` means keep waiting: **re-run this stage unchanged** (the `__geminiBaseSrcs` and `__geminiBaseImgs` baselines were saved before submitting, so no old image is mistaken for the new one and the prompt is never re-sent). A candidate is accepted only when it is new since the baseline, is not an uploaded-preview thumbnail (`alt` containing `预览图` / `preview`), is at least 800 px on its **longer** side (so a 756×1344 portrait result is accepted), is not inside the composer, and sits inside a model-reply container that **appeared after this run's pre-send baseline** (the baseline records every reply container before submitting, so an image that lazy loading inserts into an older reply never counts; the baseline is keyed by container element, so a reply container the page rebuilds counts as new, but its already-loaded images are still excluded by the source baseline; every matching ancestor on the parent chain is collected: if any matching ancestor is in the baseline the image is rejected (a new `generated` wrapper inside an old reply never makes it new), and the image also needs an ancestor in the stable reply selector (`message-content, [data-message-author-role="model"], [class*="model-response"], [class*="response-container"]`, without `[class*="generated"]`) because a lone `generated` wrapper is not a reply container; an image whose own class matches the selector is never treated as its own container; a generated-image `alt` is only a signal and is never sufficient on its own); when only unattributable large images exist the stage keeps waiting and finally reports `attribution: "unverified"` — treat that as "needs a human look", never as a result. A `pending: true` with `transient: true` (one recoverable error or an unparsable result — for example a brief bridge/socket/connection error) can be retried after a few seconds; after three in a row, snapshot the tab. Real terminal tool errors are NOT pending: `pending: false, terminal: true, stage: "tab_missing"` (the tab was closed — `Tab N no longer exists`, `target closed`, …), `stage: "needs_human"` (the browser asks for a human handoff: `NEEDS_HUMAN`, extension missing/disabled/not connected, custom profile, …) and `stage: "retry_refused"` (the browser explicitly says not to retry: `Do not retry the same call`, a declined browser action, an unapproved domain, …) each carry `code`, `needsHuman` and `error`; stop waiting and follow that state instead of re-running Stage 2. Immediately before the click the page records `window.__geminiPreClickStable` (the set of stable reply roots that already existed then); the submission confirmation only stamps roots that appeared after the click with `data-gemini-gen-token`, and Stage 2 accepts only candidates that are not in that pre-click set, not in the pre-send baseline, and sit inside a new model reply: it prefers a stamped reply, and the chosen pool must resolve to exactly ONE stable reply root (several stamped roots or several unstamped new replies fail closed with `ok: false, terminal: true, stage: "attribution_unverified", code: "ambiguous_replies", needsHuman: true`); a missing `window.__geminiPreClickStable` or a candidate that cannot be attributed to a single new reply also fails closed as `stage: "attribution_unverified", code: "unconfirmed_reply", needsHuman: true`, never guessed; when one new reply holds several qualifying images the last one in document order is taken (snapshot and pick manually if you need another). A native page dialog (`JS_DIALOG`) is reported as `terminal: true, stage: "needs_human", code: "dialog", needsHuman: true` without echoing the dialog text or auto-accepting it. A missing `tabId` or `genId` returns `stage: "validate"` before any browser call; a tab that left `https://gemini.google.com` returns fatal `stage: "origin"` (carrying only `location.origin`), and a missing baseline returns fatal `stage: "baseline"`. `stage: "genid_mismatch"` means the page's generation id is not this run's: stop and check the tab instead of reading anything. If it reports `baseline __geminiBaseSrcs missing` (page reloaded or navigated), stop waiting and snapshot: **as long as the prompt may already have been sent (including a manual send after a Stage 1 error), never re-run Stage 1** (that would send and bill it twice) — check whether an image already exists and let the user confirm before any further action; only consider a new Stage 1 run when you are sure nothing was ever sent **and** the user has confirmed the new generation. Run the Stage 2 code block below verbatim.

If `stillRunning: false` twice in a row with no new image (the result carries only the fixed `code: "timeout"` and the fixed `attribution` — no page text is returned), `snapshot` the tab to tell a content rejection from a page problem. A new generation always needs the user's explicit confirmation first (state the target, the new prompt and the extra quota), so never re-run Stage 1 on your own.

### Stage 3 `run_code` — read the slices, decode to disk and crop

Pass `timeout_ms: 360000` (a 2K or 4K PNG can be hundreds of slices, so the default 120 s is tight). Pass `inputs: { tabId, outDir: "<absolute target directory>", mode: "wechat", runnerPath: "<absolute path of stage3_runner.py>", genId: "<genId from Stage 1 or 2>", browser: <this run's browser, default "chrome"> }` (`runnerPath` comes from this `SKILL.md`'s directory; `mode` defaults to `"wechat"` and writes `cover.png`, `cover.jpg` and `cover_900x383.jpg`; use `"raw"` for ordinary illustrations to keep only `cover.png`; `prefix` renames the files and may start with a hyphen such as `"-poster"`; `overwrite: true` is the only way to replace existing output files — by default a taken name makes the whole group fall back to a `-N` suffix and the **actual paths are returned in `result.files`**, so always use those paths downstream). **`genId` is required** and is verified when the metadata is read and again on every slice, so an image belonging to another run can never be written to disk. Tool failures are returned as `ok: false` with the failing offset and reason instead of throwing, and nothing is written when any check fails. Run the Stage 3 code block below verbatim.

Stage 3 is cross-platform: it runs the trusted installed `scripts/stage3_runner.py` in place (never copied into or deleted from the workspace), keeps only a small `0600` state file in the workspace root and writes the data-only JSON config into the private temp directory, and the runner calls `cover_tools.py` with an **argv array** via `subprocess`, so argument values never go through shell word-splitting (the outer runner command lines themselves are quoted with POSIX double-quote escaping via the host bash tool). It needs Python 3 with Pillow and a writable workspace root. Before writing anything to the workspace it probes `python3 -I --version`: a launchable python3 proceeds to an isolated `-I` `--init`, and only a dependency/launch failure (exit 3/127/9009 or a missing-Pillow / cannot-execute message) probes `python -I --version` and retries with `python`; a tool-layer refusal of the probe or `--init` is terminal (no fallback interpreter is probed, and only residuals actually observed are reported as `cleanupFailed`; a refused fallback probe after a python3 dependency failure stops at `interpreter_probe`, still runs `--cleanup` with every interpreter that started the runner and never fabricates a state-file leftover), and when neither interpreter can start nothing is written to the workspace at all. **The runner and the child interpreter are both started with `-I` (isolated mode)**: the script directory, the current directory, `PYTHONPATH` and the user site-packages are all ignored at start-up, so a `json.py`, `PIL.py`, `os.py`, `sitecustomize.py` or `usercustomize.py` sitting in the workspace can never shadow the standard library or Pillow. Because `-I` also hides the user site-packages where Pillow may live, the runner explicitly appends `site.getusersitepackages()` to `sys.path` after start-up (skipping a path that is the workspace itself), and the child runs a small `-I -c` bootstrap that does the same before `runpy.run_path` of `cover_tools.py`. The base64 payload goes into a **private 0700 directory** created with `tempfile.mkdtemp()` and is never written under a predictable shared name; that directory is outside the workspace, so in a restrictive permission mode the `tools.write` into it may need your approval — if it is refused the stage returns `write temp b64 failed` and can be re-run with the same inputs after approving the write; `--init` removes that directory again if it cannot record it (a directory it cannot remove is reported as a `residual` line and surfaced as `cleanupFailed: true`), and every early return in the JS (temp write failure, config write failure, runner start failure) calls the runner's `--cleanup` mode, which removes the private directory, the state file and the config (the installed runner itself is never deleted or chmodded). The final `--init` receipt is validated like the decode receipt (no thrown call, not a tool error, numeric `exitCode === 0`, JSON `ok: true` with both `tmpB64` and `tmpDir` present); an incomplete receipt stops at `stage: "init_failed"` after a safe `--cleanup` and never calls `tools.write` or `--run`. When the call was not refused and did not fail to launch but its receipt carries no numeric exit code (execution state unknown), cleanup still runs through the ownership-checked `--cleanup` bound to the parsed `tmpDir` via `--init-dir=<hex>`, the error names the missing numeric receipt, and a cleanup that cannot be verified is surfaced as `cleanupFailed: true`. `--cleanup` accepts the state path alone (the config path is optional) plus the optional `--init-dir=<hex>`; the runner shares one cleanup routine between `--cleanup` and `--run`'s `finally` block and returns its residual list, and a run that never started reports no phantom residual. A rejecting metadata or slice `evaluate` returns the fixed error (with the slice offset) and withholds the raw exception. Cleanup only trusts a handle it can verify: the runner removes a directory only when it is a direct child of the system temp directory, carries the `gemini_cover_` prefix and holds an owner marker (`.owner.json`, written by `--init`) whose token matches the state file, AND (whenever `--init-dir=<hex>` is passed by `--run` or `--cleanup`) the handle's directory matches this run's expected initialized directory after normalized and realpath comparison — a valid state handle swapped in from another run is refused with exit 6 / residual and both private directories are preserved; a replaced, unreadable or incomplete (no `tmpDir`) state file makes `--cleanup` exit 6 with a `residual` message instead of removing the directory it could not verify (the state file and config are still removed, and when the directory cannot even be located the message names the system temp directory to check), and the stage then returns `cleanupFailed: true` with that message (delete the named directory manually). When a located private directory itself cannot be removed (`_trusted_rmtree` failure), `--cleanup` and `--run` keep the state-file handle and remove only the config so a later `--cleanup` retry can still locate and remove that directory (never exiting 0 while the directory is still there just because `--init-dir` was omitted). The runner creates the state file and the owner marker with mode `0600` (never the umask) and tightens the config to `0600` when `--run` starts, where the filesystem supports it (only macOS has been verified), so other users on a shared machine cannot read the owner token. The state file is never rewritten in place: `--init` rejects a symlinked, hard-linked or non-regular state path (exit 4, creating no private dir and touching no target), writes a fresh `0600` exclusive temp file in the same directory with `mkstemp` + `fsync` + `os.replace` over the checked regular single-link file, and reports a replaced previous private directory as a `residual` line; `--run` and `--cleanup` bind the handle to this run's `--init-dir`, so a state file swapped with another run's valid handle can no longer delete that run's `gemini_cover_*` directory. A malformed `--init-dir` value (empty, non-hex, non-UTF-8 or a bare `--init-dir` without `=<hex>`) fails closed: the runner exits 6 with a `residual` message without reading, using or deleting any state file or private directory. A `residual` line printed by the `--run` cleanup is surfaced the same way (`cleanupFailed: true`). A missing state file is only a residual when `--init` succeeded (`--run` and `--cleanup` receive its tmpDir hex-encoded in `--init-dir=`) **and that private directory still exists on disk**: once `--run`'s `finally` block removed both the state file and the private directory, a missing state file means "already cleaned", so the extra `--cleanup` exits 0 with no residual instead of reporting a phantom leftover. Only a still-existing private directory left without its state file is preserved and reported as a `residual` (`--cleanup` exits 6, `--run` prints a residual line). Every init attempt, the run and every cleanup attempt contribute residual messages to one list, so a fallback interpreter (`python3` → `python`) never overwrites a residual reported by an earlier attempt; all of them are reported together in `cleanupFailed: true` / `cleanupError`. Cleanup runs with every interpreter that managed to start the runner, so a `python3` without Pillow that fell back to `python` is still cleaned up. The output directory also holds one hidden lock file per prefix — `.gemini-cover-<12hex>.lock` (mode `0600`) — that `cover_tools.py` uses to serialize writers of that `(outDir, prefix)` output group; it is intentionally never unlinked, is never listed in `result.files`, and may be ignored (or safely deleted when no run is writing that group). **Residual files are still possible** when the `tools.bash` call itself throws or the whole `run_code` is killed by its timeout, or when a `--run` is killed after printing a `residual` line but before removing its own files (nothing can run a clean-up then): the state file may stay in the workspace root and the private directory (with the base64 payload and config) may stay in the system temp directory — delete them manually and re-run. A `--run` that cannot read its config (corrupt JSON or a missing key) is no longer one of those cases, because it cleans up in its own `finally` block and exits 5; after a `--run` that exited non-zero **without** printing a `residual` line the JS additionally calls `--cleanup` once (a printed residual is final and is surfaced as is; otherwise the extra `--cleanup` finds the state and private directory already gone and exits 0 cleanly). Stage 3 commands run through the host bash tool using POSIX double-quote escaping (`shQuote`), so the host must provide a POSIX-compatible shell (on Windows raw PowerShell/cmd is not sufficient); only macOS has been verified end to end. **A failed write can leave a half group**: if writing one of the three files fails (disk full, permission change), the files already written stay on disk, so the next run in the same directory falls back to a `-N` suffix — delete the partial files and re-run. Stage 3 never sends anything and never spends quota, so any Stage 3 `ok: false` (runner / config / temp write failure, temp path unavailable, `genId` mismatch, non-Gemini origin, slice read failure) can simply be re-run with the same inputs after fixing the cause.

### Visual verification (mandatory), writing the cover into an article, and cleanup

1. **Verify text and crop**:
   - **Pick the file to verify from this run's Stage 3 `result.files` only — never rebuild a path from `prefix`.** Stage 3 may have suffixed the group (`-1`, `-2`, …) when a name was already taken, so `<outDir>/<prefix>.jpg` can point at an older run's image. Take the record whose `file` is the actual output of this run: for `mode: "raw"` the `.png` record; for `mode: "wechat"` the `.jpg` record whose `w` is `2400` (the large cover) or `900` (the small one). Use **that exact `file` value** for `read`, for the consented temporary upload below, and for any later local-edit reference; if no matching record exists, stop and report instead of guessing a path. If the model can read images directly, `read` that `file` and check the title, every card's numbers and prices, and the crop safe area character by character. **Privacy first:** if the user requires images to stay local or explicitly asked not to send them out (for example "do not upload", "local only", "keep it private"), do **not** `read` the image at all (reading sends it to the current model provider as multimodal input) and do not use the temporary-upload path below either — ask the user to check the image locally instead; never read or upload silently.
   - If the model cannot read images inline (`read` says the modality is unsupported): **do not upload by default — ask for explicit consent first.** Tell the user that the temporary-upload path publishes the image to a reachable external URL that expires, and ask whether they agree. **Only after the user explicitly agrees**: **load the `mcode-tools-master` skill first** (required before any `mcode-tools` command), run `mcode-tools upload_temp_url <image path>` on **the same `result.files` record chosen above** to get a `temp_url` (this temporarily publishes the image to a reachable URL that expires), then `mcode-tools connector call connector__matrix__describe_images --args-file <json>` with `{"image_info":[{"url":"<temp_url>","prompt":"Check the title, subtitle, every card name, number and price for typos, and whether any text is cut off after the 2.35:1 crop"}]}`. If the user declines, has not explicitly agreed, or requires images to stay local (for example "do not upload", "local only", "keep it private"), **skip the temporary-upload path entirely** and ask the user to verify the image themselves (or use a local-only method); never upload silently.
   - If verification fails, **do not regenerate on your own**: report exactly what is wrong (which number or text, and whether the crop cut something) and ask the user whether to fix it with the local edit flow below (change only the wrong number or text) or to change the prompt and start a new generation. Any new generation or reference-image upload needs the user's explicit confirmation first, because it sends content to Gemini and spends additional subscription quota; only the read-only waiting and fetching stages run without a new confirmation.
2. **Write the cover into `article.md` (only when writing a WeChat article and the workspace has an `article.md`)**:
   - Base it on the `file` field of the **actually generated large cover JPG** in Stage 3's `result.files` (the record whose `w` is `2400` — the large cover is always 2400 wide, the small one 900) and use it verbatim; **never rebuild the file name from `prefix`** (Stage 3 may have suffixed the whole group with `-N`). Compute `relCover` relative to the directory of `article.md` with the standard library only, using **the same `interpreter` Stage 3 returned** (the `python` fallback on Windows applies here too), and **with `-I`** so a workspace file such as `pathlib.py` or `os.py` can never be imported instead of the standard library. The filesystem relative path and the Markdown link target are not the same thing: first `os.path.relpath` with forward slashes, then percent-encode every path segment for the link with `urllib.parse.quote(..., safe='/')` (which keeps `/` directory separators and encodes spaces, `#`, parentheses, `%` and non-ASCII characters, so a legal file name such as `cover (final) #1.jpg` still yields a resolvable link); the command below prints that encoded link target: `<interpreter> -I -c "import os,sys,urllib.parse;print(urllib.parse.quote(os.path.relpath(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])).replace(os.sep, '/'), safe='/'))" <absolute path of the large cover> <directory of article.md>` (the two paths travel as separate argv arguments, never inside the code string). Passing `article.md`'s sibling `images/` as Stage 3's `outDir` is the simplest setup; if the command fails because the cover and `article.md` are on different drives (for example a `ValueError` saying the path is on another mount), do **not** write an absolute or backslash path — ask the user to generate the cover into a directory inside the article's directory (for example `images/`) and compute the relative path again.
   - Insert a single line `![封面：<summary>](<relCover>)` directly below the `# H1`, where `<relCover>` is the percent-encoded link target printed by the command above (not the raw filesystem path): with the default prefix `cover` and `outDir` being the sibling `images/` this is `![封面：<summary>](images/cover.jpg)`; with a custom prefix (for example `poster`) write `![封面：<summary>](images/poster.jpg)` — **never hardcode `images/cover.jpg`**, and no HTML comments.
   - The transform script belongs to a separate skill (`wechat-publish`) and is **not part of this plugin**: run it only when `test -f ~/.agents/skills/wechat-publish/scripts/transform.py` and `articles/<slug>/article.md` exist (`<interpreter> ~/.agents/skills/wechat-publish/scripts/transform.py articles/<slug> --author <author>`, keeping any summary/author arguments the user customized), then check that `report.json` has `cover` = `images/cover.jpg` (note: `transform.py` renames every cover to `cover` inside its own output directory `<article>/wechat/images/`, so the `cover` in `report.json` is relative to that `wechat` output directory and independent of the source cover file name — check this fixed value and do not compare it with `relCover`, which is relative to `article.md`) and that `warnings` is empty; skip this step when the script does not exist (the cover itself is complete; tell the user to publish manually).
3. **Cleanup and keeping the result page (`tab_close` versus `group_done` with `keep: true`)**: first confirm the user's intent (done and wants cleanup, leave it alone, or explicitly wants the result page kept). Operate only on this run's Stage 1 `tabId` (the same verified `tabId` for a local edit) and the `groupId` Stage 1 returned, with the `browser` bound for this run:
   - **User is done and wants cleanup (default cleanup path)**: call `tab_close` through **this run's own resolved binding** (in `run_code`: `const p = <the toolPrefix this run returned>; if (typeof tools[p + "tab_close"] !== "function") { /* report honestly — never fall back to a hard-coded prefix */ } else { await tools[p + "tab_close"]({ tabId, browser }); }`) to close only this run's tab. **Never** pass `groupId` to `tab_close`, and **never** call `group_done` for cleanup (a `group_done` without `keep: true` closes the whole group). When the user neither asked for cleanup nor for keeping, leave the tab alone, but tell the user honestly that the extension reaps idle, un-kept tab groups after about 30 minutes; do not close it on your own.
   - **User explicitly wants the result page kept**: **merely not calling `tab_close` is not enough** — the `mcode-browser` extension runs `reapIdle()` every minute and closes tab groups that have been idle for about 30 minutes and are not marked `kept`. Use the official non-closing keep path: `group_done` through the same binding (in `run_code`: `if (typeof tools[p + "group_done"] === "function") await tools[p + "group_done"]({ groupId: Number(groupId), keep: true, browser })`). **Pass only `groupId`, `keep: true` and `browser`; do not pass `task`** (passing `task` or `sessionTitle` makes `resolveGroup` rename the group and reset `meta.kept` to `false`). With `keep: true` the tool **closes 0 tabs** and only sets the group-level `meta.kept = true`, collapses the group with a `✓` prefix and excludes it from idle cleanup (there is no per-tab `kept` switch). **You must verify the returned text**: the success wording is `Kept N tab(s) in group "…" (collapsed, excluded from auto-cleanup).` — it counts only when the text contains `Kept ` and `tab(s) in group` (a non-error answer such as `Group N is not available any more … nothing to clean up` means it did not take effect). If the group is shared with other tasks, this marks the **whole group** as kept (still closing nothing), so tell the user the group name (`✓` prefix) and the effect beforehand.
   - **A keep from an earlier run is reset**: `resolveGroup` resets `meta.kept` to `false` whenever a call that matches the group carries `task` or `sessionTitle` (the desktop bridge injects `sessionTitle` automatically), so a new run's `group_status` or `tab_open` can silently un-keep a result group you kept before. Track which `groupId`s the user asked to keep in this conversation; after **all** `group_status` and `tab_open` calls of the current run are finished, re-apply `group_done({ groupId: Number(groupId), keep: true, browser })` to each group that should stay kept and check for `Kept` in each answer. After the cleanup step, do not call **any** `group_status` or `tab_open` on that group again (even without `task`, the bridge injects `sessionTitle` and resets `meta.kept`). Alternatively pass `inputs.keptGroupIds` (positive integers): Stage 1 tracks them, restores `keep=true` via `group_done` after touching the shared group on every early-exit path and reports `keptGroupRestore`.
   - **Honest degradation when keep cannot be applied**: if `group_done` returns `isError` (for example a shared group reports `belongs to another conversation`) **or** the text lacks `Kept ` or contains `nothing to clean up` or `not available any more`, treat it as not applied; do **not** try a closing command instead and do **not** claim idle cleanup is prevented. Tell the user the result `tabId` and the group name or `groupId`, and say that `keep=true` could not be set because the group belongs to another conversation or is no longer managed by this one, so it may still be reaped after about 30 minutes idle; suggest dragging the tab out of the MiniMax tab group or renaming the group manually if they need it long-term. Do not retry `group_done` in a loop.

### Local edit (change text or colour on an existing cover instead of regenerating)

Measured on 2026-12-26 and re-checked on the English UI on 2026-12-29:

- The visible "上传照片 / Upload a photo" button (`<button class="start-card-upload-button">`) **cannot** be passed to `attach_files` directly (it reports `not an <input type="file"> and has no associated file input`). The real receiver is the hidden `input[type=file][accept*="image"]`; its `.hidden-uploader` wrapper carries `aria-hidden="true"`, so it gets no snapshot ref. Temporarily remove that wrapper's `aria-hidden` and expand its size, take a `snapshot` to get the `file` ref, attach, **restore immediately**, then poll until the reference thumbnail appears.
- After sending, the reference image reuses the same `blob:` URL inside the message bubble (already in the `__geminiBaseSrcs` baseline, so Stage 2 will not mistake it for a new image); Stage 2 additionally excludes images whose `alt` contains `预览图` or `preview` (measured on the English UI on 2026-12-29: before sending, the thumbnail in the composer has an empty `alt` and is 256 px wide; after sending, the reference image in the message bubble has `alt` = `Uploaded image preview` and is 1024 px wide, which passes the size filter, so this `alt` rule matters in English too; generated images carry `alt` = `, AI generated` and are never excluded by it). Reference-image edit mode keeps the session's current ratio; write the wanted ratio in the edit prompt if you need another one.

Run it in a Chrome Gemini tab whose ownership is known. A reference-image edit without `inputs.tabId` runs the same complete ownership and serial-confirmation flow as normal generation: with `inputs.serialGroupConfirmed: true` the Stage 1 block probes `group_status` with this run's `groupTask` (default "Gemini cover") through the official binding, refuses a pre-existing group that holds a blank or unreadable tab (`open_blank_tab_in_group`) or any create/open without that confirmation (`serial_confirm_required`), creates or opens only its own fresh tab, and records the returned `tabId`/`groupId` — never call `group_status`/`tab_open` manually for an edit. If concurrency cannot be excluded (no `serialGroupConfirmed`, or a shared group is active), pass an explicitly confirmed `inputs.tabId` or use a separate session. An explicit `inputs.tabId` may only be a positive integer listed in the group's `group_status` tabs that the user confirmed is free (the `tabId` this flow's Stage 1 returned, a workbench `tabId` the caller recorded, or a tab id the user explicitly named); with an explicit `tabId` the block uses only that confirmed tab, never probes, creates or renames a tab group and never opens or navigates any tab. In reference-image mode the Stage 1 block checks `location.hostname === 'gemini.google.com'` when it starts and again immediately before attaching the reference image, and verifies that the uniquely tagged image `input` still exists; on any mismatch it aborts without calling `attach_files`.

1. **Prepare and submit the edit** `run_code`: run the **Stage 1 code block above verbatim** (there is no separate edit code block) with `inputs: { tabId: <optional confirmed target tab id>, refImagePath: "<absolute reference image path>", prompt: "<edit instruction, for example: keep this cover's layout, colours and all other text exactly as they are, change only the number X on card 3 to Y, output a 16:9 image>", browser: <this run's browser, default "chrome">, sendConfirmed: true, serialGroupConfirmed: <true when no explicit tabId> }`. `refImagePath` switches the block into reference-image edit mode; without `tabId` it requires `serialGroupConfirmed: true` and runs the same ownership probe/group/`tab_open` flow as generation mode; with an explicit positive `tabId` it uses only that confirmed tab and skips the tab-group probe, creation and navigation. **`sendConfirmed: true` is required**: without it the block stops at `stage: "await_send_confirm"` before uploading the reference image or touching the page, and reports the file, the prompt summary and the quota cost — tell the user those and only re-run after they explicitly confirm. In this mode the block verifies origin and the uniquely tagged upload control, attaches the file, accepts only the official receipt (`Attached 1 file(s) to <ref>:` whose header names this run's own `fileRef` and whose `- <path>` line is exactly the uploaded private snapshot path for this run (derived from the verified `refImagePath`), with no `unconfirmed`/navigation warning in the status lines), proves a new reference preview inside the prompt box's explicit input area, then writes and sends the prompt. Every return branch carries `referenceAttached`, `previewOk` and `promptWritten` (`previewOk` is `null` when no reference image was requested). Because the uploaded file is the private snapshot named `ref.<ext>` (for example `ref.png`), the attachment shown on the Gemini page and in the receipt carries that snapshot name rather than the original file name.
2. **Wait and save**: after the Stage 1 run returns `ok: true`, run **Stage 2** with the same `tabId`, the `genId` this run returned and this run's `browser` (re-run unchanged while `pending: true`), then **Stage 3** with `tabId`, `outDir`, `runnerPath`, `genId: <the genId this run returned>` and this run's `browser`. Both stages require the returned `tabId`, `genId` and `browser`.
3. **Avoid overwriting, verify and clean up**: to keep the previous version for comparison, change `prefix` in Stage 3 (for example `cover_v2`) or back up the old files first; after saving, verify with "Visual verification" above that the target numbers really changed and nothing else was altered, then follow the cleanup and keep rules in item 3 above: cleanup uses `tab_close({ tabId, browser })` for that tab only; when the user explicitly wants the result page kept, call `group_done({ groupId: Number(groupId), keep: true, browser })` after all browser queries of this run (never pass `task`; it closes 0 tabs and prevents idle reaping; **you must check that the returned text contains `Kept ` and `tab(s) in group`**, and treat any non-error text without `Kept`, or an error, as not applied and degrade honestly; prefer the `groupId` this run's Stage 1 returned, and if you only have the `tabId` you may `group_status` once to confirm ownership and then immediately apply `group_done` — never guess a `groupId`).

Before uploading, reference-image edit mode also requires the prompt editor to be found, the upload control to sit inside an explicit prompt input area together with it, and that composer to be empty (no draft text or attachments): a missing editor stops at `editor_missing`, an unconfirmable area at `upload_area`, and existing draft/attachments at `composer_not_empty` — in all these cases nothing is uploaded, written or sent and the DOM is restored. Once the preview is confirmed it is bound to that exact element (per-run token + recorded src inside the confirmed area): a replaced or removed preview before sending is `preview_lost` (never silently accepting another new image), and any unapproved extra attachment in the input area is `attachment_set` with nothing clicked. Refusals and unknown attach outcomes carry only fixed `reason` codes, never the raw tool text or page URL. If restoring the temporary upload DOM state fails, the result carries `domRestoreFailed: true` with a fixed `domRestoreError`, the restore handle is kept, and the block never re-uploads or re-sends because of a restore failure. On a reused explicit tab the block checks for an active generation before uploading, writing or saving the baseline: if a stop button is visible it returns `stage: "tab_busy"` and leaves that run's genId, baselines and cached image untouched so that run can continue Stage 2.

Return values in reference-image edit mode: if `ok: false`, read `stage`. `validate` means `inputs.tabId` (which must be a positive integer), `refImagePath`, `prompt` or `browser` is missing or invalid (nothing was touched; fix it and re-run). `await_send_confirm` means nothing was uploaded and nothing was sent: report the reference file, the prompt summary and the quota cost, and re-run with `inputs.sendConfirmed: true` only after the user explicitly confirms. `origin`, `unhide`, `pre_attach_check` and an explicit `attach` refusal mean the tab was not on `https://gemini.google.com`, the origin or the tagged image file control was lost **before** `attach_files`, or `attach_files` definitely refused the upload (for example a wrong ref, an invalid path, a missing local file, a disabled upload control, or the official stale-ref error `Ref <ref> is stale or unknown (the page changed). Call snapshot again.`, which maps to `reason: "file_input_rejected"` and is never treated as `attach_unknown`): **no reference image was uploaded and no prompt was sent** (`referenceAttached: false`): do not blindly re-run; confirm the `tabId` is still the workbench the user meant, ask the user to restore `https://gemini.google.com/image` if needed, or use a correct `tabId` the user explicitly names (these results carry only `location.origin`, never the full URL). A positive upload is **only** the confirmed receipt `Attached 1 file(s) to <ref>:` whose header names this run's `fileRef` and whose `- <path>` data line is exactly this run's uploaded private snapshot path and whose status lines carry no `unconfirmed` / navigation warning; data lines and the path itself are never read as protocol flags (a file named `unconfirmed.png` or `not found.png` is just data), and a receipt with a different ref, a different/prefix-similar path or a path outside the `- <path>` line is not a positive receipt. A non-error receipt that does not match this run is always `attach_unknown` (refusal wording is only trusted when `attach_files` returned an error), so a status line can never make it a definite `attach` refusal. `attach_unknown` means the upload outcome is **UNKNOWN** (timeout, disconnect, navigation during commit, cancellation, blocked or a missing/unconfirmed receipt): `referenceAttached` stays `false`, the script stops before writing the prompt or clicking send, and you must `snapshot` the tab to verify whether the reference image is attached — never tell the user it was not uploaded and never blindly re-run. Once the attach is confirmed, every later result carries `referenceAttached: true`: the file **is attached**, so never tell the user "the reference image was not uploaded" and never re-run blindly (a second run attaches and bills a second image). `preview_area` means the prompt box's input area could not be confirmed: the common ancestor of the prompt editor and the upload control must itself be an explicit input-area container (`form`, composer, input-area or `text-input-field`), never `body`, `html` or the page root, and must not contain a model reply — when the upload control sits outside the input area the block stops here instead of accepting a page-wide image; the reference image is confirmed attached, nothing was written or sent, so `snapshot` the tab before any re-run. `thumb` means no new reference preview appeared within 15 s — only a new `blob:` image element of at least 100 px **inside that explicit input area** and **outside every model-reply container** counts, so a historical reply or user-message image that lazy-loads never passes; nothing was written or sent, so `snapshot` the tab and check the file format before deciding. A browser tool rejection while waiting for the preview is reported as the same fixed `stage: "thumb"` result (`referenceAttached: true`, raw exception withheld); a rejection from `attach_files` becomes `attach_unknown` with `reason: "tool_threw"`. `preview_lost` means the reference preview was no longer in that input area right before sending (after the prompt was prepared, before the direct or fallback click): the prompt was **not** sent and nothing was clicked — verify the page and whether the reference image is still attached before any re-run. `origin_after_attach` means the tab left `https://gemini.google.com` **after** the reference image was attached and before the prompt was written, prepared or sent: the file is in the page, its remote upload state is unknown and the prompt was **not** sent — verify the page (and whether the tab came back with an empty composer) before any re-run; these results carry only `location.origin`. `editor_missing` means the Gemini prompt box was not found and the script refused to write into an arbitrary text box. `type` means the reference image is attached but the prompt read-back did not match, so the **send button was not clicked** — this branch can only happen in a run that already carried `inputs.sendConfirmed: true`, so this edit is authorized: snapshot the page, type the correct edit instruction manually and send it; when the error reports `baselineReady: true`, run Stage 2 and Stage 3 with the returned `tabId` and `genId`; when it reports `baselineReady: false`, the baseline save failed too — restore the page and connection and check whether an image already exists instead of assuming Stage 2 can run. Any *further* edit still needs a new explicit confirmation. `prepare_unknown` means the prepare expression failed or was unparsable: nothing was sent and the Stage 2 baseline may be missing. `send_unknown` (`referenceAttached: true`) means the send expression failed, the direct in-page click's bounded post-click confirmation (no emptied prompt editor, no generating state and no new image in a new reply within 8 s — text changed to another non-empty string is not a send signal) could not confirm, or the fallback click failed: it is **unknown** whether the send button was clicked, the pre-send baseline and `genId` are preserved, nothing was clicked again, and you must not claim that no quota was spent — verify the page first. `genid` means the page generation id changed before a send or fallback click: another run may own this page now; nothing was clicked and no fallback ran — verify tab ownership before doing anything else. `fallback_blocked` means the snapshot fallback refused to click; this run clicked nothing, but check the page before assuming nothing is running. In no case blindly re-run this edit, or the reference image may be attached and billed twice.

## 硬边界与避坑（2026-12 实测，务必遵守）

- **两个超时别撞上**：`run_code` 宿主沙箱默认 120 秒超时（第 2 段等待时须给 `run_code` 传 `timeout_ms: 360000`）；`mcp__mcode-browser__evaluate` 单次宿主超时约 **90 秒**——因此**每个 `evaluate` 里的页面轮询不得超过 20 秒**，长等待放在 `run_code` 循环里串行调多次短 `evaluate`。
- **`run_code` 沙箱没有 `setTimeout`**：等待必须放在页面 `evaluate` 的 `new Promise(r => setTimeout(...))` 里执行（模板中的 `sleepInPage` 已封装）。
- **出图可能排队数分钟**：实测快时约 40 秒，慢时排队超过 4 分钟。第 2 段设计成**幂等可重入**：没等到就返回 `pending: true`，原样再跑一次第 2 段即可续等，**不会重复发送提示词、不会多扣生图额度**。
- **第 3 段运行器路径（必传）**：`stage3_runner.py` 与 `cover_tools.py` 都在本 `SKILL.md` 同目录的 `scripts/` 下。调用第 3 段时通过 `inputs.runnerPath` 传入运行器的绝对路径——从本技能加载信息的 `Location:` 字段拿到本 `SKILL.md` 的绝对路径，取所在目录拼接 `scripts/stage3_runner.py` 即可（自动适配本地、插件市场或 Git 导入等不同安装目录，不要写死路径）。运行器是**可信入口**：它相对自身定位 `cover_tools.py`，工作区文件无法决定执行哪段 Python 代码；JSON 配置只携带数据、放在 0700 私有目录。依赖 Python 3 与 Pillow；注意第 3 段会在写入工作区前先探测 `python3 -I --version`，只有依赖/启动失败才会再探测 `python -I --version` 回退（工具层拒绝是终止状态，两者都不可启动时工作区零写文件）。
- **维护回归自检（仅修改本 Skill 或脚本后手动跑，正常生图流程不执行）**：运行同目录脚本 `python3 <本 SKILL.md 所在目录>/scripts/regression_test.py`（相对本 SKILL.md 路径为 `scripts/regression_test.py`；需要 `node`、带 Pillow 的 `python3` 与 POSIX shell——harness 调 `/bin/bash`，因此该维护自检只在 macOS/Linux 上跑，Windows 不跑）。它会抽出 3 个 JS 块跑 `node --check`，并用离线假 DOM **真实执行** `evaluate` 表达式，覆盖：发送授权门禁（未传 `inputs.sendConfirmed === true` 时既不页面内点击也不走快照发送）、提交三态（确认已发送／页面明确未点／`send_unknown` 时不补点、不重写基线；仅输入框被清空才算发送信号，变成另一段非空文字一律 `send_unknown`）、不完整发送回执一律 `send_unknown` 且不补点、带来源校验的页面内写提示词且绝不回退到任意文本框、来源拒绝只回固定错误码加 `location.origin`（不回完整 href）、显式 `tabId` 非法时在任何浏览器调用前拒绝、`tab_open` 复用组内空白页时拒绝、`group_status` 错误文本与 NEEDS_HUMAN 原因保留、快照兜底匹配 `发送`／`发送消息`／`Send`／`Send message`、共享组隔离与显式 `tabId` 规则、无组时显式 `tabId` 直接拒绝且不建组、第 2 段 genId 归属（含页面 genId 被另一轮替换的负例）与第 2 段终止工具错误（标签已关、需人工接管、浏览器明确拒绝重试）返回非 pending 结构化状态、候选图归属（生成图 `alt` 或模型回复容器、756×1344 竖版可取回、延迟加载的历史图与上传预览图被排除）、候选图限定提交后新增的模型回复、合并后的第 1 段参考图改图模式（各返回分支带 `referenceAttached`／`previewOk`、`origin_after_attach` 阶段区分、写提示词前 `attach_unknown`、按官方回执行结构严格解析且不把文件名当协议标志、只认具备输入区语义的祖先且拒绝 body/html 根与输入区外的上传控件、延迟加载的历史图被排除）、第 3 段结构化工具错误与逐片 genId 校验且拒绝时零落盘、包装脚本对工作区 `json.py`／`PIL.py`（会 raise）的模块隔离、0700 私有临时目录与所有早退路径的 `--cleanup`、`--init` 成功但状态文件丢失时保留目录并报 `residual`、每次 init/run/cleanup 残留合并上报不被回退解释器覆盖、清理信任边界（被替换或不完整的状态句柄不删任何东西并报 `residual`）、用能启动包装脚本的解释器清理、`cover_tools.py` 普通写入与 `--overwrite` 共用的输出组互斥锁（交错成功／失败用例）与按 inode 核实的占位释放、独占名称预留／符号链接拒绝／显式 `--overwrite`／纯文件名前缀规则（盘符、分隔符与 `..` 被拒）／新文件固定 0600 私有权限且覆盖不放宽／后续写入失败保留已完成文件／非 UTF-8 管道下的纯 ASCII JSON、保留原解释器虚拟环境的回退自检、裁剪比例，以及中英文界面一致性（含绝不点击 `Send feedback` 诱饵按钮）与 `plugin.json` 双语展示字段，以及当前 activeDataDir 注册表归属规则（默认目录与当前目录不同归属、PATH 推导、无法确定时 fail-closed）、稳定组名与 serialGroupConfirmed 闸门、参考图私有快照上传/清理与 UNC 路径、官方失效引用拒绝、INPUT 草稿读取、浏览器调用异常包装、--init 回执校验与无配置路径清理。必须打印 `PASS` 且退出码 0。
- **页面细节（中英文界面双适配）**：直达 `https://gemini.google.com/image`（不要从 `/app` 菜单绕）。输入框 aria-label 中文为 `为 Gemini 输入提示`（2026-12-26 复核未变）、英文为 `Enter a prompt for Gemini`（2026-12-29 实测）；「宽高比 / Aspect ratio」按钮在输入提示词后才出现；选完比例后「发送 / Send message」ref 会变，所以用页面内 DOM 点击（带快照 ref 兜底），不跨工具传 ref；停止按钮为「停止回答 / Stop response」。脚本对 `locate`、输入框选择、宽高比、发送（含快照兜底行）、停止状态、参考图 `alt`（`预览图` / `preview`）都做中英双匹配。若未来界面改版导致匹配不到，脚本按 `submitted:false`/`pending` 安全失败并指引人工补点，不会误发。
- **取图方式**：生成图是 `blob:` URL。用 canvas `toDataURL` 存 `window.__geminiCoverPng` 后按 **58000 字符切片、`maxChars: 60000`** 在 `run_code` 内循环取回。**不要点页面「下载」按钮**（实测 `~/Downloads` 不落文件）；**不要在页面内 fetch 本地 HTTP 接收服务**（HTTPS 页调 `http://127.0.0.1` 被拦报 `Failed to fetch`）。
- **标签页归属与保留纪律**：本 Skill 面向 Google Chrome（第 1 段默认显式传 `browser: "chrome"` 绑定，可用 `inputs.browser: "edge"` 覆盖）。第 1 段默认每轮都 `tab_open` 新建本轮独立标签页；标签组遵循官方「**一会话一组**」语义（2026-12-31 桌面扩展实测：同一会话换不同 task 标题返回同一个 `groupId`），因此组标题固定使用会话内稳定、可读的 `GROUP_TASK`（不再拼每轮随机前缀，连续运行不会反复重命名共享组、重置其元数据）；该标题只是命名标签、**不是隔离机制**——不要指望它挡住其它任务的标签；检测到其它任务的组仍在使用时，先协调该组收尾，或用独立会话承载并行生图。记录并使用 `group_status` 返回的真实 `groupId` 与组名；对只按组名匹配的宿主，显式复用时传回同一个 `groupTask`（组任务标题）进行探测。每一轮都以该 `GROUP_TASK` 探测 `group_status`。`GROUP_TASK` 只是组标题而非硬隔离边界：按会话匹配的宿主仍可能把同一会话多轮放进同一个组，组内仍可能有其它轮次或用户的页面。**显式覆盖 `group_status` 工具输出的通用建议**：`group_status` 返回文本中固定附带官方通用浏览器建议（后面即使还列有其它会话标签组也一样忽略）（`use goto in the existing tab`、`call group_done (keep=true only if ...)`）——**本 Skill 一律不适用、忽略这两条建议**：不要因此对组内既有标签做 `goto`，收尾绝不用不带 `keep: true` 的 `group_done`。**标签归属只认明确来源**：第 1 段默认一律 `tab_open` 新建本轮独立标签页（指标签页 tab，不复用既有 tab），**不根据组内第一个 Gemini URL 自动复用标签页**；仅当调用方显式传入 `inputs.tabId`（当前图片流程已记录、或用户明确指定并确认可复用、且属于 `GROUP_TASK` 标签组成员的标签页 id）时才复用该标签（脚本会校验它在 `group_status` 返回的组内标签列表中，不做 URL 推断）。全流程只操作本轮返回或明确传入的 `tabId`，不以「同组且 URL 属于 Gemini」作为导航、改图、上传或关闭的依据。收尾默认需要清理时只 `tab_close({ tabId, browser })` 关本轮标签（必须带本轮 `browser`，否则交错运行时可能关到另一浏览器的标签）；仅用户明确要求保留结果页时才用 `group_done({ groupId, keep: true, browser })`（关闭 0 个标签的非关闭保留路径，见「视觉核对」第 3 条），**绝不**用无 `keep: true` 的 `group_done` 或用 `tab_close` 传 `groupId` 整组关闭。
- **每一次浏览器调用都带本轮 browser 绑定**：`inputs.browser`（默认 `"chrome"`，用户用 Edge 时传 `"edge"`）不只用于开标签——第 1 段（含参考图改图模式）、第 2 段、第 3 段里的**每一个**浏览器调用都会带上同一个 `browser`，与本轮 `tabId`、`genId` 一起作为本轮身份传递，因此 Chrome 与 Edge 交错的两轮任务不会把调用路由到对方浏览器。**进入本流程前先看本会话已经在用哪个浏览器**（最近一次浏览器调用的 `browser` 值，或用户点名的浏览器）：若已是 Edge，就显式传 `browser: "edge"`，不要让默认值把 Gemini 这一轮切到 Chrome；只有用户明确要求切换时才换。**显式传入的 `browser` 会更新整个会话的默认路由**：一次带 `browser: "edge"`（或 `"chrome"`）的调用之后，同一会话里不再显式带 `browser` 的浏览器调用会默认沿用该浏览器——因此本轮绝不依赖这个隐式默认值。为别的任务切换到另一个浏览器前先记录原任务用的 `browser`，回到原任务前再显式把原 `browser` 带上（不要依赖只传 `tabId` 的自动路由），一轮里的每次调用都显式带 `browser`。请把 `browser` 与 `tabId`／`genId`／`groupId` 一起记录并传给后续阶段。
- **归属判定必须在 `tab_open` 之前完成**：`tab_open` 会复用组内第一个未预留的空白标签，**并在同一次调用里就把它导航掉**，所以它一旦跑完，该标签已经被导航了。因此第 1 段先用**不带建组**的 `group_status` 探一次：本轮自己新建的组会自带一个属于本轮的 `about:blank` 标签，可以正常用；若是早已存在的组且里面有空白标签（或 URL 读不出来的标签），第 1 段会在**调用 `tab_open` 之前**停在 `stage: "open_blank_tab_in_group"`——没有开标签、没有导航、没有写提示词、也没有发送。关掉那个标签，或确认它空闲后显式传 `inputs.tabId`，再重跑。`stage: "open_reused_tab"` 是快照之后才冒出空白标签时的兜底：此时 `tab_open` **已经**把该标签导航到工作台地址，但没有写提示词也没有发送。探测之后由其它任务插入的空白标签与本轮自己新建的空白标签无法区分，因此**不传** `inputs.tabId` 的运行还必须带 `inputs.serialGroupConfirmed: true`（调用方已确认本会话标签组串行使用），否则第 1 段在探测后、`autoCreate: true`／`tab_open` **之前**停在 `stage: "serial_confirm_required"`——没有创建、导航、写入或发送。无法排除并发时改传确认过的显式 `inputs.tabId` 或使用独立会话。
- **`groupId` 由严格的分块解析得出**：`group_status` 逐块解析——头行必须匹配固定格式 `Your MiniMax Code tab group … (groupId N, K tab(s)`，而 `• tabId N:` 行一律视为标签行、绝不当作头行——因此其它会话的组（只以标题列出，哪怕标题里带 `tab group`／`groupId N`）与标签页标题都无法伪装出第二个分组块。第 1 段只在确认 `groupId` 所属分组块包含本轮 `tabId` 后才返回它（解析出多个分组块时会重查一次 `group_status` 定位）；无法唯一确认时不返回猜测的 `groupId`——此时不要调用 `group_done`。

## 提示词模板（公众号封面实测好用）

要点：16:9 + 中间横向安全带（上下各留约 12% 空白便于裁 2.35:1）→ 主标题 + 副标题 → ≤4 张磨砂玻璃卡片（每张只有名称、一行小字、一个超大数字、单位、价格，第 k 张金色高亮）→ 风格与禁止项。**数字必须与正文口径一致。**

```text
为微信公众号技术文章设计一张 16:9 横版封面海报，关键信息放在画面中间横向安全带（上下各留约 12% 空白，便于裁成 2.35:1）。深蓝到黑的渐变背景，细网格纹理和柔和蓝紫光晕。画面正中大标题「<主标题>」（白色粗体大字），标题下一行小字副标题「<副标题>」。标题下方并排 <N> 张半透明磨砂玻璃卡片，自左至右依次：① 顶部「<名称>」、中间小字「<说明>」、超大数字「<数字>」、单位「<单位>」、底部「<价格>」；②……。第 <k> 张卡片用暖金色高亮描边作为视觉焦点。风格：干净、专业、信息图海报感、科技感、高对比；中文与数字清晰锐利、排版对齐、不重叠、无错别字；不要多余装饰文字、不要 logo、不要水印。
```

非公众号封面：改提示词的比例/用途说明，并在第 3 段传 `mode: "raw"`（只落原图 `cover.png`，不裁 2.35:1）。

## 第 1 段 `run_code`：打开工作台 → 输入提示词 → 选比例并发送（约 10–20 秒返回，不等图；传 `refImagePath` 时同一段即参考图改图）

在 `run_code` 参数里传 `inputs: { prompt: "完整提示词", aspectRatio: "16:9", groupTask: "Gemini 封面生成", browser: "chrome", sendConfirmed: true, serialGroupConfirmed: 无显式 tabId 时须为 true, tabId: 可选复用标签id, workbenchUrl: 可选同域工作台地址 }`（`aspectRatio`／`groupTask`／`browser`／`tabId`／`workbenchUrl` 可省略；`browser` 缺省 `"chrome"`，只能是 `"chrome"` 或 `"edge"`；**跑之前必须传 `sendConfirmed: true`**，不传则脚本在**任何浏览器调用之前**就返回 `stage: "await_send_confirm"`：不开标签、不往页面写提示词、不发送；`tabId` 仅在调用方明确提供并确认可复用时传，脚本要求它是正整数且出现在 `group_status` 返回的本组标签列表中，否则在任何浏览器调用前拒绝；`workbenchUrl` 仅在需要强制界面语言时传，例如 `https://gemini.google.com/image?hl=en`，必须是 `https://gemini.google.com` 同域地址且不含空白字符，否则 `stage: "validate"` 拒绝且不打开标签；默认不传 `tabId` 时会先用不带建组的 `group_status` 探一次：本轮自己新建的组正常用；早已存在的组里若有空白标签，则在 `tab_open` 之前停在 `open_blank_tab_in_group`；不传 `tabId` 时还须传 `serialGroupConfirmed: true`，否则在探测后、建组/开标签前停在 `serial_confirm_required`（显式 `tabId` 不受该检查约束）；可选 `refImagePath` 会把同一段切到参考图改图模式：此时 `tabId` 必填（正整数），不探测、不新建也不改名标签组，更不打开或导航任何标签，先上传并验证参考图再写提示词，所有返回分支都带 `referenceAttached` 与 `previewOk`，详见下面「局部改图」）。代码原样运行：

```js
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
const TOOL_SEG_RE = /^(?:mcp__)?(mcode-browser(?:_\d+)?)__$/;
// Current-session registry ONLY: the host renders {{DATA_DIR}} into skill content when the skill loads; if the
// placeholder was not rendered, the Python probe derives the active data dir from the host-injected bash PATH layout
// (<dataDir>/bin/hosts/<host-id>). If neither yields exactly one absolute data dir it fails closed with tool_binding —
// never falling back to another profile's registry.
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
  "def emit(o): print(json.dumps(o, ensure_ascii=True)); sys.stdout.flush()",
  "hint = sys.argv[1] if len(sys.argv) > 1 else ''",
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
const loadOfficialToolSegments = async () => {
  const q = (s) => '"' + String(s).replace(/(["\\$`])/g, "\\$1") + '"';
  const unknownPath = "<activeDataDir>/mcp-runtime-names.json";
  const parseOut = (out) => {
    const ls = String(out || "").split(/\r?\n/);
    for (let i = ls.length - 1; i >= 0; i--) {
      const t = ls[i].trim();
      if (t.startsWith("{") && t.endsWith("}")) {
        try { const o = JSON.parse(t); if (o && typeof o === "object" && !Array.isArray(o)) return o; } catch (e) {}
      }
    }
    return null;
  };
  for (const pyCmd of ["python3", "python"]) {
    let r = null, caught = null;
    try { r = await tools.bash({ command: pyCmd + " -I -c " + q(REG_SEGMENTS_CODE) + " " + q(ACTIVE_DATA_DIR_HINT) }); }
    catch (e) { caught = String((e && e.message) || e); }
    if (caught !== null || !r || r.isError) return { ok: false, reason: "registry_refused", path: unknownPath };
    const code = r.data && typeof r.data.exitCode === "number" ? r.data.exitCode : null;
    const parsed = parseOut(r.output);
    if (code === 0) {
      if (parsed && parsed.ok === true && Array.isArray(parsed.segments)) return { ok: true, segments: parsed.segments, path: typeof parsed.registryPath === "string" && parsed.registryPath ? parsed.registryPath : unknownPath, activeDataDir: typeof parsed.activeDataDir === "string" ? parsed.activeDataDir : null };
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
const BROWSER_OPS = ["group_status", "tab_open", "goto", "evaluate", "snapshot", "attach_files", "click", "tab_close", "group_done"];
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
const TOOL_PREFIXES = resolveToolPrefixes();
if (TOOL_PREFIXES.length !== 1) {
  return ret({ ok: false, stage: "tool_binding", error: TOOL_PREFIXES.length ? "more than one mcode-browser tool binding is registered in this session (" + TOOL_PREFIXES.join(", ") + "); refusing to guess which one to drive" : "no mcode-browser tool binding (group_status/tab_open/goto/evaluate/snapshot/attach_files/click) is registered in this session; the official browser extension plugin is not enabled", browser: BROWSER });
}
const CANDIDATE_PREFIX = TOOL_PREFIXES[0];
{
  const seg = officialSegmentOfPrefix(CANDIDATE_PREFIX);
  const reg = seg ? await loadOfficialToolSegments() : { ok: false, reason: "bad_prefix_format" };
  if (!reg.ok || !reg.segments.includes(seg)) return ret({ ok: false, stage: "tool_binding", error: "the resolved mcode-browser binding could not be verified as belonging to the official mcode-browser plugin in the host registry mcp-runtime-names.json (" + (reg.reason || "segment_not_official") + "; probed registry file: " + (reg.path || "<activeDataDir>/mcp-runtime-names.json") + ")", toolPrefix: null, browser: BROWSER });
  TOOL_PREFIX = CANDIDATE_PREFIX;
}
const REQUIRED_OPS = (HAS_REF && EXPLICIT_TAB_ID) ? ["evaluate", "snapshot", "attach_files"] : (HAS_REF ? ["group_status", "tab_open", "goto", "evaluate", "snapshot", "attach_files"] : ["group_status", "tab_open", "goto", "evaluate"]);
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
// Terminal receipt classifier shared by every Stage 1 browser/tool step: a tool-layer refusal (thrown call or isError
// receipt) whose internal text names a closed tab, a refused/declined action or a human handoff stops the run without
// any further page operation. The raw tool text is never echoed back.
const TERMINAL_RECEIPT_RULES = [
  { code: "tab_missing", re: /Tab\s+\d+\s+no longer exists|no tab with id|Tab not found|Unknown tab|(?<![A-Za-z])target closed|Session closed|No target with given id|web page closed|page has been closed|No such tab/i },
  { code: "retry_refused", re: /Do not retry the same call|without retrying|Do NOT call need_human|do not keep polling|user declined browser action|Timed out waiting for user approval|belongs to another conversation|not a MiniMax Code group|does not allow extensions to automate|cannot be controlled|can not be controlled|not allowed to control|cannot access this page|Cannot access (?:a )?(?:chrome|edge)|permission denied|tool (?:call )?(?:refused|denied)|refused by (?:the )?user|user (?:declined|denied|refused)|access denied|is not allowed|refused|declined|permission/i },
  { code: "needs_human", re: /NEEDS_HUMAN|need_human|human handoff|ask the user to do this step by hand|install_extension|enable_extension|install_chrome|install_edge|custom_user_data_dir|not connected|ENOENT|还没连上/i },
];
const terminalReceiptOf = (call, r) => {
  const caught = !!(call && call.caught !== null && call.caught !== undefined);
  const isErr = !!(r && r.isError);
  if (!caught && !isErr) return null;
  const texts = [];
  if (caught) texts.push(String(call.caught));
  if (r) { texts.push(String(r.output || "")); if (r.error && r.error.message) texts.push(String(r.error.message)); }
  const s = texts.join("\n");
  const hit = TERMINAL_RECEIPT_RULES.find((t) => t.re.test(s));
  return hit ? { code: hit.code, needsHuman: hit.code === "needs_human" } : null;
};
const terminalData = (o, hit, fallbackCode) => ({ ok: false, stage: "terminal", code: (hit && hit.code) || fallbackCode || "tool_error", needsHuman: !!(hit && hit.needsHuman), error: "a browser tool call was refused or returned a terminal error; stopping without any further page operation and without writing a prompt or saving a new baseline (raw tool text withheld)", ...o });
const terminalRet = async (o, hit, fallbackCode) => await retGroup(terminalData(o, hit, fallbackCode));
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
  if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: true, onGemini: false, draftLen: 0, attachmentCount: 0 };
  const ed = ${PICK_EDITOR_JS};
  if (!ed) return { ok: false, onGemini: true, code: 'editor_missing', draftLen: 0, attachmentCount: 0 };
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
  if (!area) return { ok: false, onGemini: true, code: 'area_missing', draftLen: norm(raw).length, attachmentCount: 0 };
  const att = (${PENDING_ATTACH_FN_JS})(area, (x) => { try { return typeof area.contains === 'function' && area.contains(x); } catch (e) { return false; } }, inReply);
  return { ok: true, onGemini: true, draftLen: norm(raw).length, attachmentCount: att.count };
})()`;

const t0 = Date.now();
let tabId = EXPLICIT_TAB_ID;
let groupId = undefined;
if (HAS_REF && EXPLICIT_TAB_ID) {
  // Reference-image edit on a caller-owned explicit tab (validated above): never probes, creates or renames a tab group
  // and never navigates or reopens a tab — it only acts on that tab. A reference edit WITHOUT inputs.tabId falls
  // through to the same group ownership + serial confirmation gate as normal generation and opens a fresh workbench tab.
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
const noGroupYet = !probeHasGroupHeader && /^No MiniMax Code group for this task yet\./.test(gsProbeFirst);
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
const gsText = String(gs.output || "");
const gsBlocks = [];
{
  let cur = null;
  for (const ln of gsText.split("\n")) {
    const tl = ln.match(/^\s*•\s+tabId\s+(\d+)\s*:(.*)$/);
    const h = tl ? null : ln.trim().match(GROUP_HEADER_RE);
    if (h) { cur = { groupId: Number(h[1]), tabIds: [], unownedTabIds: [] }; gsBlocks.push(cur); continue; }
    if (!cur) continue;
    if (tl) {
      const id = Number(tl[1]);
      cur.tabIds.push(id);
      // A tab line reads: • tabId N: "title" (url) [active]. A URL the host will not reveal prints an approval marker instead of (url).
      // Take the LAST balanced parenthesised group as the URL. A regex cannot do this: the title may itself contain parentheses
      // (and so may the URL, e.g. .../Foo_(bar)), so scan back from the end and balance the parentheses instead.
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
}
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
  if (dchk.draftLen > 0 || dchk.attachmentCount > 0) {
    return await retGroup({ ok: false, stage: "composer_not_empty", error: "the reused Gemini tab holds unsent draft text or attachments; the tab was NOT navigated and nothing was written or sent — ask the user to clear or keep that content first", draftLen: dchk.draftLen || 0, attachmentCount: dchk.attachmentCount || 0, tabId, browser: BROWSER });
  }
  const gCall = await callTool(() => mb("goto")({ tabId, url: WORKBENCH_URL }));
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
        const gs2 = gs2Call.caught ? { isError: true } : gs2Call.value;
        if (gs2 && !gs2.isError) {
          const found = [];
          let curG = null;
          for (const ln of String(gs2.output || "").split("\n")) {
            const tl = ln.match(/^\s*•\s+tabId\s+(\d+)\s*:/);
            const h = tl ? null : ln.trim().match(GROUP_HEADER_RE);
            if (h) { curG = Number(h[1]); continue; }
            if (!curG) continue;
            if (tl) { if (Number(tl[1]) === tabId) found.push(curG); continue; }
            curG = null;
          }
          const uniq = [...new Set(found)];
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
    if (rCall.caught) { uploadDomRestoreFailed = true; return { ok: false, code: "tool" }; }
    const r = rCall.value;
    if (!r || r.isError) { uploadDomRestoreFailed = true; return { ok: false, code: "tool" }; }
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
  const un = unCall.caught ? { err: unCall.caught } : unwrap(unCall.value);
  if (!un || un.ok !== true) {
    if (!un || !un.originMismatch) { await restoreUpload(); }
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
  try {
    const snapCall = await callTool(() => mb("snapshot")({ tabId, filter: "interactive", maxChars: 25000 }));
    const snap = snapCall.caught ? { isError: true } : snapCall.value;
    // Match only the uniquely tagged file input by its per-run aria-label, never an arbitrary file input
    const fileLine = String((snap && snap.output) || "").split("\n").find((l) => /\[(e\d+)\]\s+file\b/.test(l) && l.includes(UP_LABEL));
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
      const preAttach = preAttachCall.caught ? { err: preAttachCall.caught } : unwrap(preAttachCall.value);
      if (!preAttach || preAttach.ok !== true) {
        attachStage = "pre_attach_check";
        attachErr = "pre-attach check failed (expected https://gemini.google.com, a visible tagged image file input and the previously confirmed prompt input area still enclosing both the prompt box and that control); upload aborted";
      } else {
        const atCall = await callTool(() => mb("attach_files")({ tabId, ref: fileRef, paths: [refRealPath] }));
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
  } catch (e) {
    attachState = "unknown";
    attachReason = "tool_threw";
  } finally {
    await restoreUpload();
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
  try {
    await callTool(() => mb("evaluate")({ tabId, maxChars: 200, expression: `(() => { const stableSel = ${JSON.stringify(STABLE_RESP_SEL)}; try { window.__geminiPreClickStable = new Set([...document.querySelectorAll(stableSel)]); } catch (e) { return { ok: false }; } return { ok: true }; })()` }));
  } catch (e) {}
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
  const baselineReady = !!(base && base.ok === true);
  if (baselineReady) await refreshPreClickStable();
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
if (prepTerm) return await finish(terminalData({ tabId, groupId, genId: GEN_ID, baselineReady: true, browser: BROWSER }, prepTerm));
const prep = prepCall.caught ? { err: prepCall.caught } : unwrap(prepCall.value);
if (!prep || typeof prep !== "object" || prep.err || prep.ok !== true) {
  if (prep && prep.code === "origin") return await finish({ ok: false, stage: originStage(), error: originMsg("the prompt was prepared"), origin: prep.origin, tabId, browser: BROWSER });
  return await finish({ ok: false, stage: "prepare_unknown", error: "the prepare expression failed or returned an unparsable result; nothing was sent and the stage-2 baseline may not be saved", detail: "prepare tool error or unparsable receipt (raw tool text withheld)", genId: GEN_ID, tabId, groupId, browser: BROWSER });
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
  await refreshPreClickStable();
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
  const stableOf = (el) => { let p = el && el.parentElement ? el.parentElement : null; while (p) { if (typeof p.matches === 'function') { try { if (p.matches(stableSel)) return p; } catch (e) {} } p = p.parentElement || null; } return null; };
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
      for (const el of document.querySelectorAll(stableSel)) {
        if (!el || (baseResp && baseResp.has(el))) continue;
        let nestedInPreClick = false;
        for (let n = el; n; n = n.parentElement || null) { if (preClickStable.has(n)) { nestedInPreClick = true; break; } }
        if (nestedInPreClick) continue;
        if (typeof el.setAttribute === 'function') el.setAttribute('data-gemini-gen-token', ${JSON.stringify(GEN_ID)});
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
```

返回状态口径与处置：
- `ok` 只有在 `submitted && ratioOk` 时才为 `true`。
- **若返回 `ok: false` 且带 `stage`（`validate` / `tool_binding` / `composer_check` / `composer_not_empty` / `group` / `open` / `open_blank_tab_in_group` / `open_reused_tab` / `serial_confirm_required` / `reuse_goto` / `origin` / `editor_missing` / `type` / `prepare_unknown` / `genid` / `await_send_confirm` / `send_unknown` / `explicit_tab_not_in_group` / `group_create_unverified` / `fallback_blocked` / `send_ambiguous` / `tab_busy` / `terminal`；参考图改图模式另有 `unhide` / `pre_attach_check` / `attach` / `attach_unknown` / `preview_area` / `thumb` / `preview_lost` / `attachment_set` / `upload_area` / `origin_after_attach` / `ref_path`）**：先看 stage 再决定动作。**`validate`** 在任何浏览器调用之前返回（`prompt` 缺失/非字符串、`aspectRatio` 不是 `宽:高` 格式、`browser` 不是 `"chrome"`／`"edge"`、显式 `tabId` 不是正整数，或 `workbenchUrl` 不是 `https://gemini.google.com` 同域地址或含空白字符），没有打开标签也没有发送，改正 `inputs` 后重跑即可。**`await_send_confirm`** 同样在**任何浏览器调用之前**返回：没有开标签、没有往页面写提示词、也没有发送。未授权运行因此**不做任何页面检查**——无法得知工作台是否可达、提示框是否存在、目标宽高比是否可选；若需要在请求确认前确认这些，请用只读方式（例如请用户自行打开页面）确认，**绝不要为了预检而带 `inputs.sendConfirmed: true` 试跑**。把目标站点、提示词摘要与「将消耗一次生图额度」告诉用户，**用户明确确认后**再带 `inputs.sendConfirmed: true` 当作一次普通首跑重跑本段（被拦下的那一轮什么都没留下，没有可续跑的 `tabId`）。**`group`** 的 `detail` 是固定文案（原始工具文本可能含标签标题与网址，已不回显），并在工具要求人工接手（扩展未安装／未启用／未连接）时置 `needsHuman: true`——按该原因交接用户，不要盲目重试。`goto`／`tab_open`／`snapshot`／`click` 失败路径同样只回固定文案。`tab_open` 的 `tabId` 只认结构化字段或工具自己的 `tabId N` 行，不扫描整段输出。**`open`** 表示 `tab_open` 没返回可用 tabId。**`open_blank_tab_in_group`** 表示该组早已存在且里面有空白标签（或 URL 读不出来的标签），或 `group_status` 没解析出任何分组块，因此 `tab_open` 可能把那个标签交回来并导航它：第 1 段在**调用 `tab_open` 之前**就停下了，没有开标签、没有导航、没有写提示词、也没有发送——关掉那个标签，或确认它空闲后显式传 `inputs.tabId`，再重跑。**`open_reused_tab`** 是快照之后才冒出空白标签时的兜底：此时 `tab_open` **已经**把该标签导航到工作台地址，但没有写提示词也没有发送，只有确认该标签空闲后才能显式传该 `tabId` 继续。**`serial_confirm_required`** 表示未传显式 `inputs.tabId` 且未带 `inputs.serialGroupConfirmed: true`：自动 `tab_open` 无法原子保证新建标签而不复用探测后由其它任务插入的空白页——没有创建、导航、写入或发送；确认本会话标签组串行使用后带 `serialGroupConfirmed: true` 重跑，或改传确认过的显式 `inputs.tabId`，或使用独立会话。**`reuse_goto`／`origin`／`explicit_tab_not_in_group`** 不要盲目重跑：保留显式 `tabId` 的重试只会再调一次 `group_status` + `goto`、**不会**新开标签；不传 `tabId` 的重试才会再开一个标签。若 `explicit_tab_not_in_group` 是因为 `group_status` 解析出多个分组块（只有别的组标题形似 `tab group … groupId N` 时才会出现），改为**不传 `tabId`** 重跑（新开一个标签），不要在同一个 id 上反复重试；`origin` 只回 `location.origin`，绝不回完整网址，因此查询参数与片段不会泄露回模型。**`tool_binding`** 表示当前会话的 mcode-browser 工具绑定缺失、不唯一（注册了多份）、缺少必需的 `evaluate` 工具，或未通过**当前会话 activeDataDir 的注册表**（`<activeDataDir>/mcp-runtime-names.json` 中官方 `mcode-browser` 插件条目；activeDataDir 取宿主渲染的 `{{DATA_DIR}}` 技能变量，未渲染时从宿主注入 bash `PATH` 的 `<dataDir>/bin/hosts/<host-id>` 推导）归属核验，或无法唯一确定 activeDataDir（`active_data_dir_unknown`／`active_data_dir_ambiguous`），或读不到该注册表（`registry_unreadable`）：没有发起任何浏览器调用、也没有打开任何标签，且绝不回退使用其它配置目录或默认 `~/.minimax` 的注册表作为授权依据；错误文案附上实际探测的完整注册表路径（`probed registry file`，目录未知时写 `<activeDataDir>/mcp-runtime-names.json`），请确认只启用了官方浏览器扩展插件，并在读不到文件时核对路径与原因。**`composer_check`** / **`composer_not_empty`** 在复用显式标签、任何导航/写入/上传之前返回：前者表示无法核验该标签是否留有未发送草稿（包括找不到同时包含提示框与图片上传控件的输入区），后者表示提示框或输入区已有未发送文字或任何待发送附件（任意 `input[type=file]` 已选中的文件（如 PDF）、任意大小的图片、输入区内的文件卡片元素）——此时没有导航、写入、上传或发送，请先让用户清空或保留该内容。**`attachment_set`** 表示已确认的参考图预览旁又出现了未获准的附件（新增图片、文件控件里的文件或文件卡片，不限于大图预览）；普通（非参考图）生图则表示写入前或两条发送路径点击前发现任何未授权附件（普通生图不携带任何附件；找不到输入区时返回 `composer_check`）：未写入、未发送。**`ref_path`** 表示参考图未通过上传前校验：Python 以不跟随末级符号链接的方式（`O_NOFOLLOW`）打开解析后的路径，通过同一个文件描述符读取并 Pillow 校验后，把已校验字节写入本轮新建的 0700 私有目录中的 0600 独占快照；上传与回执核对**只使用该快照路径**（绝不再按原路径重读）；快照目录保留到预览与提交确认结束，由统一的 `finish()` 在所有出口清理，清理失败时返回 `snapshotCleanupFailed: true` 与固定文案 `snapshotCleanupError`（绝不回显原始工具文本）。路径由 Python 按平台原生路径规则校验（Windows UNC 路径如 `\\\\server\\share\\ref.png` 合法；JavaScript 只原样传递字符串，不 trim、不用 POSIX 绝对路径规则过滤）。若 `reason` 为 `no_pillow`，表示 `python3` 与 `python` 均未导入 Pillow 依赖而非图片损坏，请先按 README 的 `-I` 虚拟环境说明安装 Pillow 后重试；若 `reason` 为 `missing`，表示文件不存在或不可读；若 `reason` 为 `bad_path`，表示路径或其解析后的真实路径含换行符；若 `reason` 为 `snapshot_failed`，表示私有快照创建失败：未上传、未写入、未发送。**`upload_area`** 表示图片上传控件不在「同时包含提示输入框、显式输入区语义且不含模型回复」的输入区容器内（绝不接受 body/html/整页根）：参考图未上传、也未发送。**`editor_missing`** 表示没找到 Gemini 提示输入框、脚本拒绝写入任意文本框；在复用显式标签时会先于任何 `goto` 返回该状态，因此没有导航、写入或发送。**`type`** 表示页面内写入后读回不一致、或发送前复查发现内容被改动，**发送按钮未被点击**——该分支只可能出现在本轮已带 `inputs.sendConfirmed: true` 的运行里，即本次生成已获授权：`baselineReady: true` 时中止返回前会先刷新点击前回复基线（`__geminiPreClickStable`），手动补输并发送后第 2 段只认这次刷新之后新出现的回复，再跑第 2 段与第 3 段（都传返回的 `tabId` 和 `genId`）；`baselineReady: false` 时不要假定第 2 段能跑。**任何进一步的新一轮生成仍需重新取得明确确认。****`prepare_unknown`** 表示准备表达式失败或结果无法解析：未发送，且第 2 段基线可能没存上。**`genid`** 表示发送或补点点击前页面生成标识已不是本轮 `genId`：页面可能已被另一轮接管，本轮未点击、也未进入补点——先核实标签归属，不要用返回的 `genId` 继续。**`group_create_unverified`** 表示本轮请求新建的标签组返回不符合「恰好 1 个组块且恰好 1 个 `about:blank` 标签」：归属不清，此时未打开、未导航、未写入也未发送——先用 `group_status` 查看或去掉 `tabId` 重跑。**`send_unknown`** 表示发送表达式失败、页面内直接点击的有界提交确认（8 秒内既无输入框清空、无生成状态、也无新回复内新图）未通过或快照兜底点击失败/结果无法解析，**点击是否生效未知**：发送前基线与 `genId` 已保留、**没有再点第二次**、也**不得声称未扣额度**——先核实页面（输入框是否清空、是否出现停止按钮、是否已有新图）再决定；若提示词确实已发出，就用这个 `genId` 续跑第 2 段；状态未知期间绝不重跑第 1 段。**`fallback_blocked`** 表示快照兜底拒绝点击（提示词已不在输入框、页面已在生成中、预置基线之后已出现新图，或基线无法核验）：本轮未点击任何发送，但要先核实页面是否已有生成在跑，绝不盲目重跑第 1 段。**`send_ambiguous`** 表示在已确认的输入区（或其表单）内匹配到多个发送按钮：未点击、也未进入补点——先 `snapshot` 核实哪个控件是发送按钮。**`tab_busy`** 表示复用的显式标签正为另一轮生成中（可见停止按钮）：未上传、未写入、未发送，且原 `genId`、基线与缓存图均保持不变——等那一轮结束并用它自己的 `tabId`／`genId` 续跑第 2 段，或稍后重试。**`terminal`** 表示浏览器工具调用被拒、用户拒绝或工具明确禁止重试：收到该回执后未再执行任何页面操作、写入提示词或补存基线。**副作用判定**：仅凭 `stage` 名称不能断定零页面副作用。`validate`、`await_send_confirm` 与在任何浏览器调用前返回的绑定失败（`tool_binding`、`serial_confirm_required`）确实零页面副作用，第 2／3 段的 `tool_binding` 也在任何页面调用前返回；其余失败必须结合 `referenceAttached`（参考图是否已进入页面）、`previewOk`（预览是否已确认）、`promptWritten`（提示词是否已写入输入框）与返回的 `tabId` 判断——只要其中任一项表明已经开页／导航／写入，或 `attachment_set` 是在写入之后才发现的，重试前都要先检查页面。**`fallback_blocked` 与 `send_unknown` 之后，在确认页面上是哪一次生成之前，不要用返回的 `genId`／`baselineReady` 续跑第 2 段或第 3 段。**
**参考图改图模式（传了 `refImagePath`）额外返回**：`unhide`（页面当前不在 `https://gemini.google.com` 或没找到图片上传控件/ `origin` 已经归入 `origin`/`unhide`）与 `pre_attach_check` 与 `attach` 都属于明确拒绝——参考图**未上传**、提示词未发送（`referenceAttached: false`）；`attach_unknown` 表示上传结果未知，不返回 `referenceAttached: true`，写提示词前就停下，必须先 `snapshot` 核实；确认回执之后的所有结果都带 `referenceAttached: true`，绝不能对用户说「参考图未上传」或盲目重跑。`preview_area` 表示无法确认输入区归属（公共祖先必须是 form/composer/input-area/text-input-field 等显式输入区容器，绝不接受 body/html/整页根，也不得包含模型回复）——参考图已挂载但未写提示词亦未发送，先 `snapshot`；`thumb` 表示 15 秒内没在输入区内出现新的 `blob:` 预览图（延迟加载的历史回复/用户消息图不算）；`preview_lost` 表示发送前预览已不在该输入区内，提示词未发送、未点击；`origin_after_attach` 表示参考图挂载之后、写提示词/准备/点击发送之前标签离开了 `https://gemini.google.com`，远端上传状态未知、提示词未发送。`send_unknown` 的确认条件只会认「输入框被清空」或生成状态/新回复新图这些独立提交证据；输入框变成另一段非空文字不算已发送。
- 若返回 `submitted: false` 且未带 `stage`（页面表达式已明确回报**没有点击**，快照兜底也没找到可用发送行）：本轮未点击任何发送；先 `snapshot` 核实提示词仍在输入框、页面没有正在跑的生成，再决定后续——**不要原样重跑第 1 段以免重复提交**。若返回里带 `promptReady: false`，按上面 `type` 分支处理。
- `ratioOk` 以页面回读为准：只点比例菜单内未禁用（disabled／aria-disabled 已排除）的选项，并在点击后回读菜单选中状态或比例按钮当前值确认一致才置 true；点击未生效保持 `ratioOk: false`（提示词仍已发出，见下条）。
- 若 `submitted: true` 但 `ratioOk: false`：提示词**已经发出**，不要重跑第 1 段（会重复扣生图额度）。用 `snapshot`/`locate` 手动在页面上补选目标宽高比（若图已按错误比例生成，先看图比例是否仍满足裁切安全带再决定是否重抽）。
- **多轮并行/交错运行与复用边界**：默认每轮第 1 段各自 `tab_open` 新建独立标签页，互不覆盖页面 `window` 基线（`tab_open` 会在同一次调用里把返回的标签导航掉，因此另一轮已经导航过的标签不是空白标签、不会被再次交回）；调用方需分别记录每轮的 `tabId`／`genId`／`groupId` **以及 `browser`**，并只传给对应轮次的第 2／3 段——每个阶段的所有浏览器调用都带本轮 `browser` 绑定，因此 Chrome 与 Edge 交错的两轮不会串到对方浏览器。只有显式传 `inputs.tabId` 复用标签时才会 `goto` 该页并清空其 `window` 基线与未取回的图——传 `tabId` 前必须确认该标签归属明确且上面没有正在跑的上一轮任务。第 2 段与第 3 段只接受本轮记录或用户明确指定的 `tabId`、**必须传本轮 `genId`**，并在读取前校验当前页面仍在 `https://gemini.google.com`。

## 第 2 段 `run_code`：等图并转 dataURL（幂等可续等；务必给 `run_code` 传 `timeout_ms: 360000`）

传入 `inputs: { tabId: 第1段返回的tabId, genId: 第1段返回的genId, browser: 本轮browser（缺省 "chrome"） }`。**`genId` 必传**：不传直接拒绝执行；每次轮询开始与写回画布前都会核对页面 `window.__geminiGenId` 与它一致，且**绝不用页面现读出的值顶替预期值**——因此同一标签页上另一轮生成的图不会被存成本轮结果。每次 `evaluate` 只轮询 18 秒（远低于 90s 工具超时），累计最多等约 280 秒。传入的 `tabId` 必须是本轮第 1 段返回记录（或局部改图记录）或用户明确指定的标签页 id，不凭 Gemini URL 从共享组里挑标签。返回 `pending: true` 时**原样再运行一次本段**即可继续等（`__geminiBaseSrcs` 与 `__geminiBaseImgs` 基线已在提交前保存，不会误拿旧图，也不会重复发提示词）。浏览器调用直接抛异常或自动解析出的绑定缺少 `evaluate` 时统一转成既有结构化结果：缺 `evaluate` 在任何页面调用前以 `stage: "tool_binding"` 拒绝，抛异常按既有暂态/终止分类处理且不回显原始异常。候选图必须同时满足：是基线之后新出现的、不是上传预览缩略图（`alt` 含 `预览图`／`preview`）、**长边**不小于 800 像素（因此 756×1344 竖版生成图可被取回）、不在输入区内、且位于**本轮提交前基线之后新出现**的模型回复容器内（基线记录了提交前的全部回复容器，因此延迟加载插进旧回复里的图绝不算；基线按容器元素记录，页面重建出来的回复容器会被视为新容器，但其中已加载过的旧图仍会被来源基线排除；会沿父链收集全部匹配的祖先：任一匹配祖先在基线内即拒（旧回复里新插入的 `generated` 包装层不算新回复），且图片还须有一个落在稳定回复选择器（`message-content, [data-message-author-role="model"], [class*="model-response"], [class*="response-container"]`，不含 `[class*="generated"]`）里的祖先，因为单独的 `generated` 包装层不是回复容器；图片自身 class 恰好匹配选择器时不会被当成自己的容器；仅带生成图 `alt` 只是信号，不足以单独成立）；若只有无法归属的大图，则继续等待并最终返回 `attribution: "unverified"`——按「需要人工核对」处理，绝不当成本轮结果。带 `transient: true` 的 `pending: true`（可恢复的短暂连接错误或结果无法解析）间隔几秒后重跑；连续 3 次则先 `snapshot`。真实的终止类工具错误不会报成 pending：`pending: false, terminal: true, stage: "tab_missing"`（标签已关闭，如 `Tab N no longer exists`、`target closed`）、`stage: "needs_human"`（浏览器要求人工接管，如 `NEEDS_HUMAN`、扩展未装/未启用/未连上、自定义用户目录）与 `stage: "retry_refused"`（浏览器明确拒绝重试，如 `Do not retry the same call`、用户拒绝授权、未批准的域名），均带 `code`、`needsHuman` 与 `error`——立即停止等待并按该状态处理，不要重跑第 2 段。点击前会在页面记录 `window.__geminiPreClickStable`（点击前已存在的稳定回复根集合）；提交确认只给点击之后才出现的稳定回复根打 `data-gemini-gen-token` 标记，第 2 段只接受「不在点击前集合、也不在提交前基线、且位于新模型回复内」的候选图：优先取带标记回复，选定池必须恰好落在同一个稳定回复根（多个带标记回复或未标记的多个新回复都 fail-closed 返回 `ok: false, terminal: true, stage: "attribution_unverified", code: "ambiguous_replies", needsHuman: true`）；`__geminiPreClickStable` 缺失或候选无法归到单一新回复时同样 fail-closed 返回 `stage: "attribution_unverified", code: "unconfirmed_reply", needsHuman: true`，绝不猜；同一条新回复内有多张合格图时取文档顺序最后一张（需要其他候选时先 `snapshot` 人工挑选）；页面原生 JS 对话框（`JS_DIALOG`）返回 `terminal: true, stage: "needs_human", code: "dialog", needsHuman: true`，不回显对话框文本、不自动接受。缺少 `tabId`／`genId` 在任何浏览器调用之前返回 `stage: "validate"`；标签离开 `https://gemini.google.com` 返回致命 `stage: "origin"`（只带 `location.origin`），基线缺失返回致命 `stage: "baseline"`。`stage: "genid_mismatch"` 表示页面生成标识不是本轮的：停止并检查标签页，不要读取任何图。若报 `baseline __geminiBaseSrcs missing`（页面刷新/整页跳转导致基线丢失），不要继续等，先 `snapshot`：**只要提示词可能已经发出（含第 1 段报错后手动补输发出的），绝不要重跑第 1 段**（会重复发送扣费；应核实是否已出图并请用户确认）；只有在确认提示词从未发出**且用户已确认新一轮生成**时，才考虑重跑第 1 段。

```js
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
const TOOL_SEG_RE = /^(?:mcp__)?(mcode-browser(?:_\d+)?)__$/;
// Current-session registry ONLY: the host renders {{DATA_DIR}} into skill content when the skill loads; if the
// placeholder was not rendered, the Python probe derives the active data dir from the host-injected bash PATH layout
// (<dataDir>/bin/hosts/<host-id>). If neither yields exactly one absolute data dir it fails closed with tool_binding —
// never falling back to another profile's registry.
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
  "def emit(o): print(json.dumps(o, ensure_ascii=True)); sys.stdout.flush()",
  "hint = sys.argv[1] if len(sys.argv) > 1 else ''",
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
const loadOfficialToolSegments = async () => {
  const q = (s) => '"' + String(s).replace(/(["\\$`])/g, "\\$1") + '"';
  const unknownPath = "<activeDataDir>/mcp-runtime-names.json";
  const parseOut = (out) => {
    const ls = String(out || "").split(/\r?\n/);
    for (let i = ls.length - 1; i >= 0; i--) {
      const t = ls[i].trim();
      if (t.startsWith("{") && t.endsWith("}")) {
        try { const o = JSON.parse(t); if (o && typeof o === "object" && !Array.isArray(o)) return o; } catch (e) {}
      }
    }
    return null;
  };
  for (const pyCmd of ["python3", "python"]) {
    let r = null, caught = null;
    try { r = await tools.bash({ command: pyCmd + " -I -c " + q(REG_SEGMENTS_CODE) + " " + q(ACTIVE_DATA_DIR_HINT) }); }
    catch (e) { caught = String((e && e.message) || e); }
    if (caught !== null || !r || r.isError) return { ok: false, reason: "registry_refused", path: unknownPath };
    const code = r.data && typeof r.data.exitCode === "number" ? r.data.exitCode : null;
    const parsed = parseOut(r.output);
    if (code === 0) {
      if (parsed && parsed.ok === true && Array.isArray(parsed.segments)) return { ok: true, segments: parsed.segments, path: typeof parsed.registryPath === "string" && parsed.registryPath ? parsed.registryPath : unknownPath, activeDataDir: typeof parsed.activeDataDir === "string" ? parsed.activeDataDir : null };
      return { ok: false, reason: (parsed && typeof parsed.reason === "string" && parsed.reason) || "registry_unreadable", path: (parsed && typeof parsed.registryPath === "string" && parsed.registryPath) || unknownPath, activeDataDir: parsed && typeof parsed.activeDataDir === "string" ? parsed.activeDataDir : null };
    }
    if (code === 127 || code === 9009 || code === 126) continue;
    return { ok: false, reason: "registry_unreadable", path: (parsed && typeof parsed.registryPath === "string" && parsed.registryPath) || unknownPath };
  }
  return { ok: false, reason: "no_interpreter", path: unknownPath };
};
// Resolve or reuse the confirmed mcode-browser binding (passed on from Stage 1); fail closed when ambiguous/missing.
// The auto-discovery rule (BROWSER_OPS list + prefix regex) is IDENTICAL in all three stages.
const BROWSER_OPS = ["group_status", "tab_open", "goto", "evaluate", "snapshot", "attach_files", "click", "tab_close", "group_done"];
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
const REQUESTED_TOOL_PREFIX = typeof inputs.toolPrefix === "string" && inputs.toolPrefix ? inputs.toolPrefix : null;
let TOOL_PREFIX = null;
if (REQUESTED_TOOL_PREFIX) {
  const reqSeg = officialSegmentOfPrefix(REQUESTED_TOOL_PREFIX);
  if (!reqSeg) return { ok: false, stage: "tool_binding", error: "the toolPrefix passed from Stage 1 is not an official mcode-browser binding or host alias: " + REQUESTED_TOOL_PREFIX, toolPrefix: null };
  const reqReg = await loadOfficialToolSegments();
  if (!reqReg.ok || !reqReg.segments.includes(reqSeg)) return { ok: false, stage: "tool_binding", error: "the toolPrefix passed from Stage 1 is not verified as an official mcode-browser plugin binding in the host registry (probed registry file: " + (reqReg.path || "<activeDataDir>/mcp-runtime-names.json") + "; reason: " + (reqReg.reason || "unverified") + ")", toolPrefix: null };
  TOOL_PREFIX = REQUESTED_TOOL_PREFIX;
} else {
  const arr = resolveToolPrefixes();
  if (arr.length !== 1) return { ok: false, stage: "tool_binding", error: arr.length ? "more than one mcode-browser binding is registered in this session (" + arr.join(", ") + "); refusing to guess" : "no mcode-browser tool binding (group_status/tab_open/goto/evaluate/snapshot/attach_files/click/tab_close/group_done) is registered in this session; the official browser extension plugin is not enabled", toolPrefix: null };
  const autoSeg = officialSegmentOfPrefix(arr[0]);
  const autoReg = autoSeg ? await loadOfficialToolSegments() : { ok: false, reason: "bad_prefix_format" };
  if (!autoReg.ok || !autoReg.segments.includes(autoSeg)) return { ok: false, stage: "tool_binding", error: "the resolved mcode-browser binding is not verified as belonging to the official mcode-browser plugin in the host registry (probed registry file: " + (autoReg.path || "<activeDataDir>/mcp-runtime-names.json") + "; reason: " + (autoReg.reason || "unverified") + ")", toolPrefix: null };
  TOOL_PREFIX = arr[0];
}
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
        while (p) {
          if (typeof p.matches === 'function' && p.matches(STABLE_SEL)) return p;
          p = p.parentElement;
        }
        return null;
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
        const stampedRootEls = [];
        for (const el of stampedEls) {
          if (!el) continue;
          let tag = null; try { tag = el.getAttribute && el.getAttribute('data-gemini-gen-token'); } catch (e) {}
          if (tag !== EXPECTED) continue;
          if (baseResponses && baseResponses.has(el)) continue;
          if (preClickStable && preClickStable.has(el)) continue;
          if (!stampedRootEls.includes(el)) stampedRootEls.push(el);
        }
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
  last = evCall.caught ? { err: evCall.caught } : unwrap(evCall.value);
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
    const TERMINAL = [
      { code: "tab_missing", stage: "tab_missing", re: /Tab\s+\d+\s+no longer exists|no tab with id|Tab not found|Unknown tab|(?<![A-Za-z])target closed|Session closed|No target with given id|web page closed|page has been closed|No such tab/i },
      // retry_refused is checked BEFORE needs_human: the declined-action message says "Do NOT call need_human" and must not be
      // mistaken for a human-handoff request.
      { code: "retry_refused", stage: "retry_refused", re: /Do not retry the same call|without retrying|Do NOT call need_human|do not keep polling|user declined browser action|Timed out waiting for user approval|belongs to another conversation|not a MiniMax Code group|does not allow extensions to automate|cannot be controlled|can not be controlled|not allowed to control|cannot access this page|Cannot access (?:a )?(?:chrome|edge)/i },
      { code: "needs_human", stage: "needs_human", re: /NEEDS_HUMAN|need_human|human handoff|ask the user to do this step by hand|install_extension|enable_extension|install_chrome|install_edge|custom_user_data_dir|not connected|ENOENT|还没连上/i },
    ];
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
```

若 `stillRunning: false` 且连续两次返回都没有新图（结果只带固定 `code: "timeout"` 与固定 `attribution`，不回传页面文本）：先 `snapshot` 判断是审核拒图还是页面异常。**任何新一轮生成都必须先取得用户明确确认**（说明目标站点、新提示词与额外额度消耗），不要自行重跑第 1 段。若返回 `terminal: true`（`stage` 为 `tab_missing` / `needs_human` / `retry_refused`，`pending: false`）：这是真实工具错误，不要当作可续等——`tab_missing` 说明标签已被关闭，核对用户是否需要重开；`needs_human` 按 `needsHuman` 交接用户处理扩展或浏览器；`retry_refused` 停止重试本标签并如实转述原因。

## 第 3 段 `run_code`：循环取回分片 → 解码落盘并裁剪

建议给 `run_code` 传 `timeout_ms: 360000`（2K/4K 大图 PNG 分片可能有几百片，默认 120 秒超时偏紧）。传入 `inputs: { tabId: 上面同一个tabId, outDir: 目标图片目录绝对路径, mode: "wechat", runnerPath: stage3_runner.py 的绝对路径, genId: 第1段或第2段返回的genId, browser: 本轮browser（缺省 "chrome"） }`（`runnerPath` 从本 `SKILL.md` 所在目录拼出；`mode` 缺省 `"wechat"` 生成 `cover.png`、`cover.jpg`、`cover_900x383.jpg`；普通配图传 `"raw"` 只落 `cover.png`，可用 `prefix` 改文件名前缀——支持以连字符开头的 `prefix`（如 `"-poster"`）；**只有显式传 `overwrite: true` 才会覆盖已有输出**，默认遇到同名会让整组输出改用 `-N` 后缀，**实际路径以返回的 `result.files` 为准**，后续插图流程必须用这些实际路径）。**`genId` 必传**，读取元数据时校验一次、每读一片再校验一次，因此属于另一轮的图绝不会被落盘。工具失败一律返回 `ok: false` 并带上失败偏移与原因，**不再抛未捕获异常**；任何校验失败都不写盘。代码原样运行：

第 3 段是跨平台的：运行器是插件安装目录里的**可信脚本** `scripts/stage3_runner.py`（从本 `SKILL.md` 的 `Location:` 目录取得绝对路径，作为 `inputs.runnerPath` 传入），它**相对自身定位** `cover_tools.py`——工作区文件不能决定执行哪段 Python 代码；只有一个小状态文件（0600）写在工作区根目录，JSON 配置只携带数据参数（不含脚本路径），写进 `--init` 创建的 0700 私有目录。运行器用 `subprocess` 以 **argv 数组**调用 `cover_tools.py`，参数值因此不会经过 shell 分词或展开（外层调用运行器的命令行本身经宿主 bash 工具以 POSIX 双引号转义执行）。它需要 Python 3 + Pillow，以及可写的工作区根目录。写任何工作区文件之前先用 `python3 -I --version` 探测：可启动的解释器继续以 `-I` 执行 `--init`（运行器是安装目录里的可信脚本，不会被复制进工作区）；只有在依赖或启动失败（退出码 3/127/9009 或明确缺 Pillow／无法执行文案）时才探测 `python -I --version` 并回退 `python` 重试；探测或 `--init` 被工具层拒绝是终止状态（不再探测另一个解释器，只按实际观测到的残留以 `cleanupFailed` 上报；`python3` 依赖失败后回退探测被拒时停在 `interpreter_probe`、仍用已启动运行器的解释器执行 `--cleanup`，绝不伪造状态文件残留）；两者都不可启动时工作区零写文件。**包装脚本与子进程一律以 `-I`（隔离模式）启动**：脚本目录、当前目录、`PYTHONPATH` 与用户 site-packages 在启动阶段全部被忽略，因此工作区里的 `json.py`、`PIL.py`、`os.py`、`sitecustomize.py`／`usercustomize.py` 都不可能遮蔽标准库或 Pillow。`-I` 同时会隐藏 Pillow 可能所在的用户 site-packages，所以包装脚本在启动后显式把 `site.getusersitepackages()` 追加到 `sys.path`（排除工作区本身），子进程通过一小段 `-I -c` 引导做同样的事再 `runpy.run_path` 执行 `cover_tools.py`。base64 数据写进 `tempfile.mkdtemp()` 建的 **0700 私有目录**，不再用可预测的共享文件名；该目录在工作区之外，因此在 restrictive 权限模式下，往里写的那次 `tools.write` 可能需要你批准——被拒时本段返回 `write temp b64 failed`，批准后用同一 inputs 重跑即可；`--init` 若没能记录该目录会立即把它删掉（删不掉时输出 `residual` 行并以 `cleanupFailed: true` 上浮）；**所有早退路径**（临时文件写入失败、配置写入失败、包装脚本起不来）都会调用包装脚本的 `--cleanup` 模式，删除该私有目录、状态文件与配置（运行器是安装目录里的可信脚本，**永不删除、永不修改自身权限**）。最后一次 `--init` 回执按解码回执的同一原则校验（未抛异常、非工具错误、数字退出码为 0、JSON 中 `ok: true` 且 `tmpB64`／`tmpDir` 完整）；不完整时只走安全 `--cleanup` 并以 `stage: "init_failed"` 结束，绝不调用 `tools.write` 或 `--run`。若该调用未被拒绝且未启动失败、但回执缺少数字退出码（执行状态未知），仍按解析出的 `tmpDir` 绑定 `--init-dir=<hex>` 走带所有权校验的 `--cleanup`，错误文案注明缺少数字回执，清理无法确认时以 `cleanupFailed: true` 上报。`--cleanup` 支持只传状态文件路径（配置路径可省略）以及可选的 `--init-dir=<hex>`；运行器的 `--cleanup` 与 `--run` 的 `finally` 共用一个返回残留列表的清理函数，未启动过运行时不报幻影残留。第 3 段里元数据或分片 `evaluate` 直接抛异常时返回固定错误（分片读取保留偏移）且不回显原始异常。清理只信能核验的句柄：包装脚本只删「系统临时目录的直接子目录、带 `gemini_cover_` 前缀、且持有 `--init` 写入的 `.owner.json` 标记（token 与状态文件一致）」的目录，并且（`--run`／`--cleanup` 只要带了 `--init-dir=<hex>`）句柄中的目录还必须与本轮初始化目录在规范化与 realpath 比较后一致——被换成他轮有效句柄时以 6 退出并报 residual，两边私有目录都保留；状态文件被替换、无法解析或不完整（缺 `tmpDir`）时 `--cleanup` 以 6 退出并输出 `residual` 提示、绝不删除任何无法核验的目录（状态文件与配置仍会移除；连目录都定位不到时提示会写明去系统临时目录下找 `gemini_cover_*`），本段随后返回 `cleanupFailed: true` 与该提示（按提示手动删除残留目录即可）。当定位到的私有目录本身删除失败（`_trusted_rmtree` 返回错误）时，`--cleanup` 与 `--run` 会**保留状态文件句柄**、只删除配置文件，以便后续 `--cleanup` 重试仍能定位并删除该目录（不会因为重试省略 `--init-dir` 就在目录仍在时误报退出码 0）。运行器以 `0600` 创建状态文件与 owner 标记（不依赖 umask），并在 `--run` 开始时把配置也收紧为 `0600`（文件系统支持时生效；目前只有 macOS 实测过），共享机器上的其它用户因此读不到 owner token。状态文件绝不在原路径就地重写：`--init` 拒绝符号链接、硬链接或非普通状态文件（退出 4、不建私有目录也不触碰目标），在同目录用 `mkstemp` 建新的 `0600` 独占临时文件（`fsync`）后经 `os.replace` 原子替换已核验的普通单链接文件，替换成功后被换掉的旧私有目录以 `residual` 行上报；`--run` 与 `--cleanup` 把句柄绑定到本轮的 `--init-dir`，被换成他轮有效句柄的 state 文件再也无法删除那一轮的 `gemini_cover_*` 目录。非法的 `--init-dir`（空值、非十六进制、非 UTF-8 或缺 `=<hex>` 的裸 `--init-dir`）一律 fail-closed：运行器以 6 退出并输出 `residual` 提示，不读取、不使用也不删除任何状态文件或私有目录。`--run` 自己清理时输出的 `residual` 行同样以 `cleanupFailed: true` 上浮；状态文件缺失是否异常取决于 `--init` 的私有目录是否仍在：`--init-dir=` 给出的私有目录已不存在（例如 `--run` 的 `finally` 已同时删除状态文件与私有目录）时视为「已清理干净」，补调的 `--cleanup` 返回 0 且**不报幻影残留**；只有私有目录仍在而状态文件丢失才视为初始化后丢失，**保留私有目录**并报 `residual`（`--cleanup` 以 6 退出，`--run` 输出 residual 行），不再静默遗留；每次初始化尝试、运行与每次清理尝试的 residual 都收进同一个列表，回退解释器（`python3` → `python`）不会覆盖之前尝试报出的残留，全部合并进 `cleanupFailed: true` / `cleanupError`。清理会用每一个能启动包装脚本的解释器依次尝试，因此没装 Pillow 的 `python3` 回退到 `python` 后同样能清理干净。输出目录里还会为每个 prefix 保留一个隐藏锁文件 `.gemini-cover-<12hex>.lock`（权限 `0600`），由 `cover_tools.py` 用来串行化同一 `(outDir, prefix)` 输出组的写入；它按设计永不删除、不会出现在 `result.files` 中，可以直接忽略（确认该输出组当前没有写入时也可以安全删除）。**仍可能残留的情况**：`tools.bash` 调用本身抛异常、整个 `run_code` 被超时杀掉，或 `--run` 已输出 `residual` 行但在删除自身文件之前被强杀（此时没有任何代码能跑清理）——工作区根目录可能残留状态文件，系统临时目录里可能残留含 base64 的私有目录，手动删除后重跑即可。`--run` 读不到配置（JSON 损坏或缺键）已不再属于这种情况：它会在自己的 `finally` 里清理干净并以 5 退出；`--run` 非零退出**且没有**输出 `residual` 行时 JS 才会再调一次 `--cleanup`（已输出的 residual 是最终结论、原样上浮；若运行器 `finally` 已清理干净，这次补调会正常返回 0 而不误报残留）。第 3 段命令经宿主 bash 工具以 POSIX 双引号转义（`shQuote`）执行，宿主必须能提供 POSIX 兼容 shell（Windows 上直接走原生 PowerShell/cmd 不满足条件）；目前只有 macOS 做过端到端实测。**中途失败可能留下半组输出**：若三张图中某一张写入失败（磁盘满／权限变化），已写成功的文件会留在盘上，下一轮在同目录就会整组改用 `-N` 后缀——删掉这批不完整文件后重跑即可。第 3 段不发送任何内容、不扣生图额度，因此第 3 段任何 `ok: false`（包装脚本／配置／临时文件写入失败、拿不到临时路径、`genId` 不符、非 Gemini 来源、分片读取失败）修好原因后用同一 inputs 重跑即可。

```js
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
const BROWSER = (inputs.browser === undefined || inputs.browser === null || inputs.browser === "") ? "chrome" : inputs.browser;
if (BROWSER !== "chrome" && BROWSER !== "edge") return { ok: false, stage: "validate", error: 'inputs.browser must be "chrome" or "edge"' };
if (typeof outDir !== "string" || !outDir) return { ok: false, stage: "validate", error: "inputs.outDir is required" };
if (!runnerPath || typeof runnerPath !== "string") return { ok: false, stage: "validate", error: "inputs.runnerPath is required (the absolute path of scripts/stage3_runner.py next to this SKILL.md, derived from the skill Location field — the trusted installed entry point)" };
if (!GEN_ID || typeof GEN_ID !== "string") return { ok: false, stage: "validate", error: "inputs.genId is required (use the genId this run's Stage 1 returned — a generation or a reference-image edit run)" };
// #11/#20 binding trust: a candidate prefix must BOTH use the host's own mcode-browser segment form (base segment or
// _2/_3 collision suffix from McpNameRegistry, never an arbitrary -suffix) AND belong to the OFFICIAL mcode-browser
// plugin entry (key = ["plugin","OFFICIAL","mcode-browser","mcode-browser"]) in the host registry mcp-runtime-names.json.
// Non-official lookalikes (or user-configured MCP servers that merely reuse the name) fail closed with zero browser calls.
const TOOL_SEG_RE = /^(?:mcp__)?(mcode-browser(?:_\d+)?)__$/;
// Current-session registry ONLY: the host renders {{DATA_DIR}} into skill content when the skill loads; if the
// placeholder was not rendered, the Python probe derives the active data dir from the host-injected bash PATH layout
// (<dataDir>/bin/hosts/<host-id>). If neither yields exactly one absolute data dir it fails closed with tool_binding —
// never falling back to another profile's registry.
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
  "def emit(o): print(json.dumps(o, ensure_ascii=True)); sys.stdout.flush()",
  "hint = sys.argv[1] if len(sys.argv) > 1 else ''",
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
const loadOfficialToolSegments = async () => {
  const q = (s) => '"' + String(s).replace(/(["\\$`])/g, "\\$1") + '"';
  const unknownPath = "<activeDataDir>/mcp-runtime-names.json";
  const parseOut = (out) => {
    const ls = String(out || "").split(/\r?\n/);
    for (let i = ls.length - 1; i >= 0; i--) {
      const t = ls[i].trim();
      if (t.startsWith("{") && t.endsWith("}")) {
        try { const o = JSON.parse(t); if (o && typeof o === "object" && !Array.isArray(o)) return o; } catch (e) {}
      }
    }
    return null;
  };
  for (const pyCmd of ["python3", "python"]) {
    let r = null, caught = null;
    try { r = await tools.bash({ command: pyCmd + " -I -c " + q(REG_SEGMENTS_CODE) + " " + q(ACTIVE_DATA_DIR_HINT) }); }
    catch (e) { caught = String((e && e.message) || e); }
    if (caught !== null || !r || r.isError) return { ok: false, reason: "registry_refused", path: unknownPath };
    const code = r.data && typeof r.data.exitCode === "number" ? r.data.exitCode : null;
    const parsed = parseOut(r.output);
    if (code === 0) {
      if (parsed && parsed.ok === true && Array.isArray(parsed.segments)) return { ok: true, segments: parsed.segments, path: typeof parsed.registryPath === "string" && parsed.registryPath ? parsed.registryPath : unknownPath, activeDataDir: typeof parsed.activeDataDir === "string" ? parsed.activeDataDir : null };
      return { ok: false, reason: (parsed && typeof parsed.reason === "string" && parsed.reason) || "registry_unreadable", path: (parsed && typeof parsed.registryPath === "string" && parsed.registryPath) || unknownPath, activeDataDir: parsed && typeof parsed.activeDataDir === "string" ? parsed.activeDataDir : null };
    }
    if (code === 127 || code === 9009 || code === 126) continue;
    return { ok: false, reason: "registry_unreadable", path: (parsed && typeof parsed.registryPath === "string" && parsed.registryPath) || unknownPath };
  }
  return { ok: false, reason: "no_interpreter", path: unknownPath };
};
// Resolve or reuse the confirmed mcode-browser binding (passed on from Stage 1/2); fail closed when ambiguous/missing.
// The auto-discovery rule (BROWSER_OPS list + prefix regex) is IDENTICAL in all three stages.
const BROWSER_OPS = ["group_status", "tab_open", "goto", "evaluate", "snapshot", "attach_files", "click", "tab_close", "group_done"];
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
const REQUESTED_TOOL_PREFIX = typeof inputs.toolPrefix === "string" && inputs.toolPrefix ? inputs.toolPrefix : null;
let TOOL_PREFIX = null;
if (REQUESTED_TOOL_PREFIX) {
  const reqSeg = officialSegmentOfPrefix(REQUESTED_TOOL_PREFIX);
  if (!reqSeg) return { ok: false, stage: "tool_binding", error: "the toolPrefix passed from Stage 1/2 is not an official mcode-browser binding or host alias: " + REQUESTED_TOOL_PREFIX, toolPrefix: null, tabId, browser: BROWSER };
  const reqReg = await loadOfficialToolSegments();
  if (!reqReg.ok || !reqReg.segments.includes(reqSeg)) return { ok: false, stage: "tool_binding", error: "the toolPrefix passed from Stage 1/2 is not verified as an official mcode-browser plugin binding in the host registry (probed registry file: " + (reqReg.path || "<activeDataDir>/mcp-runtime-names.json") + "; reason: " + (reqReg.reason || "unverified") + ")", toolPrefix: null, tabId, browser: BROWSER };
  TOOL_PREFIX = REQUESTED_TOOL_PREFIX;
} else {
  const arr = resolveToolPrefixes();
  if (arr.length !== 1) return { ok: false, stage: "tool_binding", error: arr.length ? "more than one mcode-browser binding is registered in this session (" + arr.join(", ") + "); refusing to guess" : "no mcode-browser tool binding (group_status/tab_open/goto/evaluate/snapshot/attach_files/click/tab_close/group_done) is registered in this session; the official browser extension plugin is not enabled", toolPrefix: null, tabId, browser: BROWSER };
  const autoSeg = officialSegmentOfPrefix(arr[0]);
  const autoReg = autoSeg ? await loadOfficialToolSegments() : { ok: false, reason: "bad_prefix_format" };
  if (!autoReg.ok || !autoReg.segments.includes(autoSeg)) return { ok: false, stage: "tool_binding", error: "the resolved mcode-browser binding is not verified as belonging to the official mcode-browser plugin in the host registry (probed registry file: " + (autoReg.path || "<activeDataDir>/mcp-runtime-names.json") + "; reason: " + (autoReg.reason || "unverified") + ")", toolPrefix: null, tabId, browser: BROWSER };
  TOOL_PREFIX = arr[0];
}
if (typeof tools[TOOL_PREFIX + "evaluate"] !== "function") return { ok: false, stage: "tool_binding", error: "the resolved mcode-browser binding " + TOOL_PREFIX + " is missing required tool: evaluate", toolPrefix: TOOL_PREFIX, tabId, browser: BROWSER };
const mb = (n) => (args) => tools[TOOL_PREFIX + n]({ ...(args || {}), browser: BROWSER });
const callTool = async (fn) => { try { return { caught: null, value: await fn() }; } catch (e) { return { caught: String((e && e.message) || e), value: undefined }; } };
// tools.bash may reject (throw) instead of returning isError; capture that so no promise rejection escapes as an uncaught error.
const callBash = async (args) => { try { return { caught: null, value: await tools.bash(args) }; } catch (e) { return { caught: String((e && e.message) || e), value: undefined }; } };
// tools.write may also reject (a thrown permission error): capture it the same way so a rejected write always lands in
// the structured failure + cleanup path instead of escaping as an uncaught exception (#28/#29/#30/#31).
const callWrite = async (args) => { try { return { caught: null, value: await tools.write(args) }; } catch (e) { return { caught: String((e && e.message) || e), value: undefined }; } };
// Never throws: a tool error becomes a structured value so every failure path can return ok:false with context.
function unwrap(r) {
  if (!r || r.isError) return { __toolError: true, reason: (r && r.error && r.error.message) || String((r && r.output) || "tool error") };
  let v = (r.data && typeof r.data === "object" && "result" in r.data) ? r.data.result : r.data;
  if (v === undefined || v === null || (typeof v === "object" && !Array.isArray(v) && Object.keys(v).length === 0)) v = r.output;
  for (let i = 0; i < 3 && typeof v === "string"; i++) {
    const t = v.trim();
    if (t.startsWith("\"") || t.startsWith("{") || t.startsWith("[")) { try { v = JSON.parse(t); continue; } catch (e) {} }
    break;
  }
  return v;
}
const metaCall = await callTool(() => mb("evaluate")({ tabId, expression: "JSON.stringify({ hostOk: location.protocol === 'https:' && location.hostname === 'gemini.google.com', origin: location.origin, len: (window.__geminiCoverPng || '').length, genId: window.__geminiCoverGenId || null })", maxChars: 500 }));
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
// Called by the init path: an init call that was not refused and did not fail to launch might have created the private
// directory and state file (even when its receipt lacks a numeric exit code), so cleanup must run for it.
const interpreterMayHaveRun = (r) => !!(r && !r.isError && !launchFailed(r));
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
initRuns.push({ py, r: init });
if (interpreterMayHaveRun(init)) cleanupInterpreters.push(py);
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
      initRuns.push({ py, r: init });
      if (interpreterMayHaveRun(init)) cleanupInterpreters.push(py);
      initDenied = !!(initCall2.caught || (init && init.isError));
    }
  }
}
const initLine = String((init && init.output) || "").split("\n").filter((l) => l.trim().startsWith("{")).pop() || "{}";
let initObj = null;
try { initObj = JSON.parse(initLine); } catch (e) { initObj = null; }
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
if (!run || run.isError) {
  await cleanup();
  return { ok: false, error: "the decode runner could not be started", detail: "the decode runner could not be started (raw tool text withheld)", ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
}
const out = (run && run.output) || "";
const jsonLines = out.split(String.fromCharCode(10)).filter((l) => l.trim().startsWith("{"));
let parsed = null;
for (let i = jsonLines.length - 1; i >= 0 && parsed === null; i--) {
  try { const v = JSON.parse(jsonLines[i]); if (v && typeof v === "object" && !Array.isArray(v)) parsed = v; } catch (e) {}
}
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
```

## 视觉核对（必做）与写入文章

1. **核对文字与裁切**：
   - **要核对的文件只能从本轮第 3 段返回的 `result.files` 里取，绝不按 `prefix` 重建路径。** 第 3 段遇到同名会把整组改成 `-1`、`-2`…后缀，所以 `<outDir>/<prefix>.jpg` 可能指向上一轮的图。取 `file` 字段是本轮实际输出的那条记录：`mode:"raw"` 取 `.png` 记录；`mode:"wechat"` 取 `w` 为 `2400`（封面大图）或 `900`（小图）的 `.jpg` 记录。`read`、下面经授权的临时上传、以及后续局部改图的参考图，都用**同一个 `file` 值**；找不到对应记录就停下来如实报告，不要猜路径。主模型能直接看图：用 `read` 读该 `file`，逐字核对标题、每张卡片数字与价格、以及裁切安全区。**先确认隐私要求**：若用户要求图片仅本地处理 / 明确不要外发（例如「不要上传」「本地隐私」「local only」），则**不要用 `read` 读这张图**（`read` 会把图片作为多模态输入发给当前模型提供方），也不要走下面的临时上传外发路径，改为请用户自己在本地看图核对，绝不静默读取或上传。
   - 主模型不能内联读图（`read` 提示不支持该模态）：**默认不上传，必须先取得用户明确同意**——先向用户说明下面的路径会把图片临时外发到可访问的外部 URL（用完即失效），并询问是否同意；**只有用户明确同意后**，才**先加载 `mcode-tools-master` skill**（凡跑 `mcode-tools` 命令前必须先加载），再对**上面选定的同一条 `result.files` 记录**执行 `mcode-tools upload_temp_url <图片路径>` 拿 `temp_url`，然后 `mcode-tools connector call connector__matrix__describe_images --args-file <json>`（参数结构 `{"image_info":[{"url":"<temp_url>","prompt":"逐字核对标题/副标题/每张卡片名称与数字/价格是否有错别字，2.35:1 裁切后是否有文字被切"}]}`）核对。若用户拒绝、未明确同意，或要求图片仅本地处理 / 明确不要外发（例如「不要上传」「本地隐私」「local only」），**必须跳过下面的临时上传外发路径**，改为请用户自己看图核对（或只用本地方式），绝不静默上传。
   - 核对不通过：**不要自行重抽**——先把具体问题告诉用户（哪个数字／哪段文字错了、裁切后是否切到内容），并询问用户是要用下面「局部改图」只改错的那处，还是改提示词重新生成。**任何新一轮生成或参考图上传都要先取得用户明确确认**（会向 Gemini 发送内容并额外消耗订阅额度）；只有只读的等待与取图阶段不需要新的确认。
2. **公众号封面写入 `article.md`（仅在写公众号文章且工作区有 `article.md` 时做）**：
   - 以第 3 段返回的 `result.files` 中**实际生成的封面大图 JPG**（即 `files` 里扩展名为 `.jpg` 且 `w` 为 `2400`（封面大图固定宽 2400，小图宽为 900）的那条记录）的 `file` 字段为准，**逐字使用，绝不按 `prefix` 重建文件名**（第 3 段可能给整组加了 `-N` 后缀）。用**第 3 段返回的同一个 `interpreter`**（Windows 上 `python` 回退在这里同样生效）只依赖标准库计算它相对 `article.md` 所在目录的路径，并**必须带 `-I`**，这样工作区里的 `pathlib.py`、`os.py` 之类同名文件不可能被当成标准库导入。文件系统相对路径与 Markdown 链接目标不是一回事：先用 `os.path.relpath` 得到正斜杠相对路径，再逐段做 URL 编码得到链接目标（标准库 `urllib.parse.quote(..., safe='/')`，保留 `/` 目录分隔符，把空格、`#`、括号、`%` 和非 ASCII 字符都编码），否则合法文件名（如 `cover (final) #1.jpg`）会生成无法解析的 Markdown 链接；下面命令直接打印编码后的链接目标：`<interpreter> -I -c "import os,sys,urllib.parse;print(urllib.parse.quote(os.path.relpath(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])).replace(os.sep, '/'), safe='/'))" <封面大图绝对路径> <article.md所在目录>`（两个路径分别作为独立的 argv 参数传入，绝不拼进代码字符串）。建议第 3 段 `outDir` 直接传 `article.md` 同级目录下的 `images/`；若命令因封面与 `article.md` 不在同一盘符而失败（如 Windows 上 `ValueError` "path is on mount ..."），**不要**改写成绝对路径或反斜杠路径，而是提示用户把封面生成到文章目录内的位置（例如 `images/`）后重新计算相对路径。
   - 在 `# 一级标题` **下一行**插入独立成行的 `![封面：<内容概括>](<relCover>)`，其中 `<relCover>` 是上面命令打印的百分号编码链接目标（不是原始文件系统路径）：默认前缀 `cover` 且 `outDir` 为同级 `images/` 时即 `![封面：<内容概括>](images/cover.jpg)`；自定义前缀（如 `poster`）时写 `![封面：<内容概括>](images/poster.jpg)`，**不要写死 `images/cover.jpg`**，也不要用 HTML 注释。
   - 转换脚本属于另一个独立的 `wechat-publish` 技能，**不在本插件包内**：仅当 `test -f ~/.agents/skills/wechat-publish/scripts/transform.py` 且目标存在 `articles/<slug>/article.md` 时，才运行 `<interpreter> ~/.agents/skills/wechat-publish/scripts/transform.py articles/<slug> --author <作者>`（若用户自定义过摘要/作者参数沿用原参数），并核对 `report.json` 的 `cover` 为 `images/cover.jpg`（注意：`transform.py` 会把封面统一重命名为 `cover` 存进它自己的输出目录 `<article>/wechat/images/` 下，`report.json` 里的 `cover` 是相对其 `wechat` 输出目录的路径，与源封面文件名无关，因此这里核对固定值即可，不要和相对 `article.md` 的 `relCover` 比较相等）、`warnings` 为空；脚本不存在时直接跳过此步（封面图片本身已生成完毕，不算失败，可提示用户手动发布）。
3. **收尾与结果页保留（区分 `tab_close` 与 `group_done keep=true`）**：先确认用户意图（确认看完要清理 / 默认不动 / 明确要求保留结果页）。只针对本轮第 1 段返回并记录的 `tabId`（局部改图则为已核对的同一 `tabId`）与第 1 段返回的 `groupId` 操作，`browser` 用本轮绑定值（默认 `"chrome"`，下例写 `chrome` 时可替换）：
   - **用户确认看完、需要清理（默认清理路径）**：用**本轮第 1 段返回的 `toolPrefix`** 拼接调用（`run_code` 内写 `const p = <本轮第 1 段返回的 toolPrefix>; if (typeof tools[p + "tab_close"] !== "function") { /* 如实报告，绝不回退到写死的工具前缀 */ } else { await tools[p + "tab_close"]({ tabId, browser }); }`）只关闭本轮这一个标签；收尾前必须校验 `tab_close`／`group_done` 在该前缀下确实存在。**绝不**给 `tab_close` 传 `groupId`，也**绝不**在关闭清理场景调用 `group_done`（不带 `keep: true` 的 `group_done` 会关闭整组标签）。用户既没让清理也没要求保留时默认不动标签；但注意扩展对未 `keep` 的标签组有约 30 分钟闲置自动回收机制（见下条），如实告知用户即可，不擅自关闭。
   - **用户明确要求保留结果页**：**只「不调用 `tab_close`」不够**——`mcode-browser` 扩展每分钟跑 `reapIdle()`，会把闲置约 30 分钟且未标记 `kept` 的标签组整组自动关闭。必须接入官方非关闭保留路径：用同一个 `toolPrefix` 调用 `group_done`（`run_code` 内写 `if (typeof tools[p + "group_done"] === "function") await tools[p + "group_done"]({ groupId: Number(groupId), keep: true, browser })`）。**只传 `groupId`、`keep: true`、`browser`，不要传 `task`**（传 `task` 或 `sessionTitle` 会在 `resolveGroup` 中触发重命名并把已有 `meta.kept` 重置为 `false`）。按官方 `finishGroup` 源码语义：`keep: true` **关闭 0 个标签**，只设置组级 `meta.kept = true`、组折叠并加 `✓` 前缀、排除闲置自动清理（扩展没有单标签粒度的 `kept` 开关）。**保留是否成功必须核对返回文本**：官方成功文案为 `Kept N tab(s) in group "…" (collapsed, excluded from auto-cleanup).`——必须确认返回文本含 `Kept ` 且含 `tab(s) in group` 才算生效（不要只看没报错：组已被回收或接管时官方 `group_done` 会返回**非错误**文本 `Group N is not available any more … nothing to clean up`，这种文案也按未生效处理）。若该组是与其它任务共享的组，这会把**整组**标为保留（同样不关闭组内任何标签，只是之后该共享组不会被闲置自动回收），执行前/回复里向用户说明标签组名（`✓` 开头）与影响。
   - **跨轮保留会被重置的机制与恢复规则**：官方 `resolveGroup` 只要匹配到组且调用带 `task` 或 `sessionTitle`（桌面端本地桥接会自动注入 `sessionTitle`），就会把该组 `meta.kept` 重置为 `false`；桌面端带 `session` 时还会优先匹配到本会话的第一个组，所以**新一轮第 1 段的 `group_status`/`tab_open` 可能把上一轮已保留的结果组悄悄重置回未保留状态**。因此：主会话应记录本对话内曾为哪些 `groupId` 按用户要求设置过 `keep=true`；在后续任何一轮跑完浏览器操作、执行收尾时，若用户仍希望那些上一轮结果页保留，必须在**本轮所有 `group_status`/`tab_open` 都结束之后**，对每个仍需保留的 `groupId` 重新调用一次 `group_done({ groupId, keep: true, browser })` 并逐个核对返回含 `Kept`（若用户表示上一轮的图不用保留了，则不再补 `keep` 并在回复里说明上一轮保留已随新操作失效）。收尾做完后不要再对同一组发起**任何** `group_status`/`tab_open`（含不带 `task` 的——桌面端桥接会自动注入 `sessionTitle`，不带 `task` 同样会把 `meta.kept` 重置回 `false`）。也可直接传 `inputs.keptGroupIds`（正整数数组）：第 1 段会记录它们，在触碰共享组后的所有早退出口恢复 `keep=true` 并返回 `keptGroupRestore`。
   - **保留失败/归属受限时的诚实降级**：若按上述参数调用 `group_done` 出现 `isError`（例如跨会话共享组报 `belongs to another conversation`），**或返回文本不含 `Kept ` / 含 `nothing to clean up` / `not available any more` 等非保留成功文案**（包括组已被用户改名接管、过期 `groupId` 等情况），一律视为未生效，**不要**改试关闭命令，也**不要**谎称已防闲置回收。如实告诉用户结果所在 `tabId` 和组名/`groupId`，说明「因标签组归属其它会话/已不归本对话管理，未能设置 `keep=true`，闲置约 30 分钟仍可能被自动清理；如需长期保留，请把该标签拖出 MiniMax 标签组或手动重命名该标签组后继续查看」。另外，若保留未生效且用户在等结果页，可在诚实说明的同时建议用户手动把标签拖出 MiniMax 标签组（用户改名/移出的标签组不受 `reapIdle` 管理），不要反复自动重试 `group_done`。

## 局部改图（基于已有封面改字/换色，避免整张重抽）

实测结论（2026-12-26）：
- 页面上「上传照片 / Upload a photo」按钮（`<button class="start-card-upload-button">`）**不能**直接传给 `attach_files`（会报 `not an <input type="file"> and has no associated file input`）。真正收图片的是隐藏的 `input[type=file][accept*="image"]`，外层 `.hidden-uploader` 带 `aria-hidden="true"` 导致它拿不到快照 ref。正确做法是先临时去掉该父容器的 `aria-hidden` 并展开尺寸，`snapshot` 拿到 `file` ref 挂载后**立即恢复**，再轮询确认参考图缩略图出现。
- 发送后参考图在消息气泡里复用同一 `blob:` URL（已在 `__geminiBaseSrcs` 基线内，不会被第 2 段误当新图）；第 2 段也额外排除了 `alt` 含「预览图」或 `preview` 的图（2026-12-29 英文界面实测：发送前输入框里的缩略图 `alt` 为空、宽 256；发送后消息气泡里的参考图 `alt` 为 `Uploaded image preview`、宽 1024，会被尺寸条件放行，所以这条 `alt` 规则在英文界面同样必要；生成图 `alt` 为 `, AI generated`，不会被误排）。参考图改图模式沿用当前会话比例（要改比例请在改图提示词里写明）。

流程：在归属明确的 Chrome Gemini 会话标签页里跑。**未传 `inputs.tabId` 的参考图改图沿用普通生成的完整归属探测与串行确认流程**：带 `inputs.serialGroupConfirmed: true` 时第 1 段用本轮 `groupTask`（默认 "Gemini cover"）经官方绑定调用 `group_status` 探测，已有组里有空白标签或 URL 读不出来的标签时在 `tab_open` 前拒绝（`open_blank_tab_in_group`），未确认串行时在探测后、创建/打开标签前拒绝（`serial_confirm_required`），通过后只打开本轮自己的新标签并记录返回的 `tabId`/`groupId`——**不要**为改图手动调用 `group_status`/`tab_open`。无法排除并发（未带 `serialGroupConfirmed` 或共享组在用）时，只接受用户确认过的显式 `inputs.tabId` 或改用独立会话。显式 `inputs.tabId` 只能是正整数、且必须是该组 `group_status` 列表里用户确认空闲的标签（当前图片流程第 1 段返回并记录的 `tabId`、调用方已记录的工作台 `tabId`、或用户明确指定要修改的标签页 id），**不要**仅凭「组内某标签 URL 属于 Gemini」从共享组里挑标签改图；带显式 `tabId` 时只使用该确认标签，不探测、不建组/改名、也不打开或导航任何标签。第 1 段在参考图模式下开始与挂载参考图前一刻都会校验 `location.hostname === 'gemini.google.com'`，并在挂载前核对带本轮唯一标记的图片 `input` 控件仍存在；任一不符即中止、不调用 `attach_files`。参考图改图复用**第 1 段的同一个代码块**（不再有单独改图代码块），传 `refImagePath` 即进入改图模式，依次跑：

1. **改图准备与提交** `run_code`：原样运行**上面第 1 段的同一个代码块**，传入 `inputs: { tabId: 目标标签页id, refImagePath: 参考图绝对路径, prompt: "改图指令（如：保持这张封面版式、配色和其它文字完全不变，只把第 3 张卡片的数字 X 改为 Y，输出 16:9 图片）", browser: 本轮browser（缺省 "chrome"）, sendConfirmed: true }`。`refImagePath` 把该块切到参考图改图模式：未传 `tabId` 时必带 `serialGroupConfirmed: true` 并走与普通模式相同的归属探测/建组/`tab_open` 流程；显式传正整数 `tabId` 时只使用该确认标签并跳过标签组探测/建组/导航。**`sendConfirmed: true` 必传**：不传时脚本会在上传参考图、触碰页面之前就停在 `stage: "await_send_confirm"`，并回传参考图路径、提示词摘要与额度消耗说明——把这些告诉用户，**用户明确确认后**再重跑。该模式会校验来源与带本轮唯一标记的上传控件、挂载参考图，只认可官方回执（首行 `Attached 1 file(s) to <ref>:` 里的 ref 必须正是本轮 `fileRef`，随后的 `- <路径>` 行必须精确等于本轮实际上传的私有快照路径（校验后写入 0700 目录的 0600 独占快照，由 `refImagePath` 派生），且状态/警告行不含 `unconfirmed` 或提交期间跳转提示；数据行与路径本身绝不当协议标志），在具备明确输入区语义的容器内确认出现新的参考图预览后才写提示词并发送；所有返回分支均带 `referenceAttached`、`previewOk` 与 `promptWritten`（非改图模式 `previewOk` 为 `null`）。由于实际上传的是名为 `ref.<扩展名>`（如 `ref.png`）的私有快照，Gemini 页面附件与回执里显示的文件名是该快照名，不再是原文件名。
上传前还要求：提示框可定位、上传控件与其同处一个显式输入区、且输入区为空——缺提示框停在 `editor_missing`、输入区不可确认停在 `upload_area`、已有草稿或附件停在 `composer_not_empty`，这些情况均不上传、不写入、不发送并恢复 DOM。预览确认后绑定同一元素身份（本轮 token + 已记录的 src），发送前预览被替换或消失一律 `preview_lost`（绝不改认另一张新图），输入区旁多出未获准附件停在 `attachment_set` 且不点击发送；上传拒绝与未知结果只返回固定 `reason` 原因码，不回显工具原始文本或页面 URL。上传控件 DOM 恢复失败时返回 `domRestoreFailed: true` 与固定 `domRestoreError`，保留恢复句柄，且绝不因恢复失败而重复上传或发送；复用显式标签时在上传、写入或存基线之前先检查页面是否已有生成在跑，发现停止按钮即停在 `stage: "tab_busy"`，保留原 `genId`、基线与缓存图不动，以便那一轮继续第 2 段。
若返回 `ok: false`：先看 `stage`——`validate` 为 `inputs.tabId`（必须是正整数）／`refImagePath`／`prompt`／`browser` 缺失或非法（未触碰任何页面，补齐后重跑）；`await_send_confirm` 表示**参考图未上传、提示词未发送**：把参考图路径、提示词摘要与额度消耗告诉用户，用户明确确认后再用 `inputs.sendConfirmed: true` 重跑；`origin`／`unhide`／`pre_attach_check`／明确拒绝的 `attach` 表示目标标签当前不在 `https://gemini.google.com`（或挂载前来源／带标记文件控件丢失），或 `attach_files` 明确拒绝上传（例如 ref 错误、路径非法、本地文件不存在、上传控件被禁用，或官方失效引用报错 `Ref <ref> is stale or unknown (the page changed). Call snapshot again.`——映射为 `reason: "file_input_rejected"`，绝不当作 `attach_unknown`），**参考图未上传、提示词未发送**（`referenceAttached: false`）：不要盲目重跑，先确认该 `tabId` 是否仍是用户指定的工作台；只有官方回执首行 `Attached 1 file(s) to <ref>:` 的 ref 等于本轮 `fileRef`、`- <路径>` 行精确等于本轮实际上传的私有快照路径、且状态/警告行不含 `unconfirmed`/跳转提示才算已挂载（文件名或数据行里出现 `unconfirmed`、`not found` 等字样不算协议状态）；非错误的回执若与本轮不匹配一律算 `attach_unknown`（只有 `attach_files` 返回错误时才按明确拒绝处理），状态行里的措辞不会把可能已挂载的文件降级成「明确拒绝」；`attach_unknown` 表示上传结果**未知**（超时、断连、提交期间跳转、取消、阻塞或回执缺失/未确认）：此时 `referenceAttached: false`，脚本停在写提示词与点击发送之前，必须先 `snapshot` 核实参考图是否已挂上——绝不能对用户说「参考图未上传」，绝不盲目重跑；确认挂载之后的所有结果都带 `referenceAttached: true`——文件**已挂载**，绝不能对用户说「参考图未上传」、绝不盲目重跑（再跑一次会再挂一张图并重复扣费）；`preview_area` 表示无法确认输入区归属：公共祖先必须是显式输入区容器（`form`、composer、input-area 或 `text-input-field`），绝不接受 `body`／`html`／整页根，也不得包含模型回复——上传控件在输入区外时停在这里，而不是把整页延迟加载图当成预览，此时参考图已挂载但未写入未发送，先 `snapshot` 再决定；`thumb` 表示 15 秒内没出现新的参考图预览——只有**位于该显式输入区内**、**位于所有模型回复容器之外**（沿祖先链用完整回复选择器判定）、至少 100px 的新 `blob:` 图片元素才算数，历史回复或历史用户消息里延迟加载的图都不算；此时未写入也未发送，先 `snapshot` 核对文件格式再决定；预览等待期间浏览器调用直接抛异常时同样返回固定的 `stage: "thumb"`（`referenceAttached: true`，不回显原始异常）；`attach_files` 抛异常归为 `attach_unknown`（`reason: "tool_threw"`）；`preview_lost` 表示发送前参考图预览已不在该输入区内（准备之后或兜底点击之前）：提示词**未发送**、未点击任何按钮——先核实页面以及参考图是否仍在，再决定是否重跑；`origin_after_attach` 表示参考图挂载**之后**、写提示词/准备/点击发送之前标签离开了 `https://gemini.google.com`：文件已在页面里、远端上传状态未知、提示词**未发送**——先核实页面（以及标签是否已回到空白输入框的 Gemini 页）再决定是否重跑；`editor_missing` 表示没找到 Gemini 提示输入框、脚本拒绝写入任意文本框；`type` 阶段参考图已挂但提示词读回不一致，脚本已拦截、**发送按钮未点击**——该分支只可能出现在本轮已带 `inputs.sendConfirmed: true` 的运行里，即本次改图已获授权：先 `snapshot` 再手动补输正确改图指令并发送，手动发送成功后若 `baselineReady: true` 则直接跑第 2 段与第 3 段（都传返回的 `tabId` 和 `genId`），若 `baselineReady: false` 则先恢复页面／连接并核实是否已出图；**任何进一步的新一轮改图仍需重新取得明确确认。**`prepare_unknown` 表示准备表达式失败或结果无法解析：未发送，且第 2 段基线可能没存上；`send_unknown`（`referenceAttached: true`）表示发送表达式失败、页面内直接点击的有界提交确认（8 秒内既无输入框清空、无生成状态、也无新回复内新图；输入框变成另一段非空文字不算提交证据）未通过或兜底点击失败，**点击是否生效未知**：发送前基线与 `genId` 已保留、没有再点第二次、也不得声称未扣额度，先核实页面；`genid` 表示发送或补点点击前页面生成标识已变：另一轮可能已接管该页，本轮未点击、也未进入补点——先核实标签归属再动作；`fallback_blocked` 表示快照兜底拒绝点击，本轮未点击任何发送，但要先核实页面是否已有生成在跑。任何情况下都不要盲目重跑本轮第 1 段（改图模式）以免重复挂图或重复扣费。

2. **等图与落盘**：第 1 段本轮返回 `ok: true` 后，直接跑**第 2 段**（传同一个 `tabId`、本轮返回的 `genId` 与本轮 `browser`；若返回 `pending:true` 原样续跑）→ **第 3 段**（传 `tabId`、`outDir`、`runnerPath`、`genId: 本轮返回的genId` 与本轮 `browser`）。
3. **防覆盖、核对与收尾**：第 3 段默认**不会覆盖**已有同名输出（会整组改用 `-N` 后缀并返回实际路径），想保留上一版对比时既可换 `prefix`（如 `cover_v2`）也可依赖默认改名；只有确实要覆盖时才显式传 `overwrite: true`。落盘后按上面「视觉核对」逐字核对目标数字确实已改、其它文字未被误改，最后按上面「视觉核对」第 3 条「收尾与结果页保留」规则处理：用户确认看完需清理时只用 `tools[<本轮 toolPrefix> + "tab_close"]({ tabId, browser })` 关该 `tabId`；用户明确要求保留结果页时在本轮所有浏览器查询/操作结束后调用 `tools[<本轮 toolPrefix> + "group_done"]({ groupId: Number(groupId), keep: true, browser })`（不传 `task`，关闭 0 个标签、防闲置回收；**必须核对返回文本含 `Kept ` 与 `tab(s) in group`** 才算成功，非错误但未 `Kept` 或报错的均按第 3 条诚实降级处理；`groupId` 优先取本轮第 1 段返回值，手头只有 `tabId` 时可先用 `group_status` 查本任务标签组确认并核对归属、随后立即执行 `group_done` 恢复保留，查不到或归属不明不要猜 `groupId`、直接诚实降级）；绝不调用不带 `keep: true` 的 `group_done` 或给 `tab_close` 传 `groupId`。
