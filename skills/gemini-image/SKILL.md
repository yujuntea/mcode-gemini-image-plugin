---
name: gemini-image
description: "Generate covers, posters, infographics, or reference-image edits with the Gemini web app (Nano Banana 3) in the user's logged-in Chrome, spending Google subscription quota instead of an API key. Use when the user asks to generate a cover / poster / infographic with Gemini, to illustrate an article with Gemini, or to edit an image with Gemini (English or Chinese requests); not for plain text Q&A or when the user explicitly wants MiniMax built-in image generation."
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
- **Maintenance regression self-check (only after editing this skill or its scripts; never part of a normal generation run)**: run `python3 <this SKILL.md's directory>/scripts/regression_test.py` (needs `node`, a Pillow-enabled `python3`, and a POSIX shell — the harness calls `/bin/bash`, so this maintenance self-check runs on macOS/Linux only, not on Windows). It extracts the 4 JS blocks, runs `node --check`, and executes the real `evaluate` expressions against an offline fake DOM for: the send-authorization gate (no in-page click and no snapshot send without `inputs.sendConfirmed === true`), the three-state submit result (confirmed send / explicit not-sent / `send_unknown` with no second click and no baseline re-save), incomplete send receipts reported as `send_unknown` without a second click, origin-checked in-page prompt writing that never falls back to an arbitrary text box, source refusals that return only a fixed code plus `location.origin` (never the full href), an invalid explicit `tabId` rejected before any browser call, `tab_open` blank-tab reuse refused, `group_status` error text and NEEDS_HUMAN reasons preserved, the snapshot fallback matching `发送` / `发送消息` / `Send` / `Send message`, shared-group isolation and explicit-`tabId` rules, an explicit `tabId` refused without creating a group, Stage 2 genId ownership (including a page whose genId was replaced by another run), candidate attribution (generated-`alt` or model-response container, a 756×1344 portrait result accepted, late-loading historical images and uploaded previews rejected), candidate images limited to model replies that are new since the pre-send baseline, the local-edit flow's `referenceAttached` / `origin_after_attach` staging and its composer-only reference-thumbnail proof (lazy-loading historical images rejected), Stage 3 structured tool errors with per-slice genId checks and zero disk writes on refusal, runner module isolation against a workspace `json.py` / `PIL.py` that raises, the private 0700 temp directory with `--cleanup` on every early return, the cleanup trust boundary (a replaced or incomplete state handle deletes nothing and reports `residual`), cleanup with every interpreter that started the runner, `cover_tools.py` exclusive name reservation / symlink refusal / explicit `--overwrite` / plain-name prefix rules (drive letters, separators and `..` refused) / private 0600 new files / permissions that never widen on overwrite / a failed later write keeping completed files / ASCII-only JSON under a non-UTF-8 pipe, the interpreter fallback that keeps the original interpreter's virtualenv, cropping ratios, and Chinese/English UI parity (including never clicking a `Send feedback` decoy button), plus the bilingual `plugin.json` display fields. It must print `PASS` and exit 0.
- **Page details**: open `https://gemini.google.com/image` directly (do not detour through the `/app` menu). The aspect-ratio button appears only after text is in the prompt box, and picking a ratio changes the send button ref, so click in-page (snapshot ref only as a fallback) and never pass refs across tools.
- **Fetching the image**: the generated image is a `blob:` URL. Store it with canvas `toDataURL` in `window.__geminiCoverPng`, then read it back inside `run_code` in **58000-character slices with `maxChars: 60000`**. **Do not click the page "Download" button** (nothing lands in `~/Downloads`); **do not fetch a local HTTP receiver from the page** (an HTTPS page calling `http://127.0.0.1` is blocked with `Failed to fetch`).
- **Tab ownership and keep discipline**: this skill targets Google Chrome (Stage 1 passes `browser: "chrome"` explicitly; `inputs.browser: "edge"` overrides it). `GROUP_TASK` only names the tab group; it is **not an exclusive group** — the desktop bridge matches the group by session first and by `task` title on older hosts, so the group may contain other runs' or the user's tabs. **Ignore the generic advice that `group_status` output always appends** (`use goto in the existing tab`, `call group_done (keep=true only if ...)`): never `goto` a tab just because it is in the group, and never finish with a `group_done` that lacks `keep: true`. Stage 1 always opens a fresh tab with `tab_open`; it reuses a tab only when the caller explicitly passes `inputs.tabId` (recorded by this flow or named by the user) **and** that id appears in this group's `• tabId N` lines, otherwise it returns `stage: "explicit_tab_not_in_group"` and navigates nothing. Operate only on this run's `tabId`. To clean up, close just this run's tab with `tab_close({ tabId, browser })`; only when the user explicitly wants the result page kept, use `group_done({ groupId: Number(groupId), keep: true, browser })` (the non-closing keep path, see "Cleanup" below); never call `group_done` without `keep: true` and never pass `groupId` to `tab_close`.
- **Browser binding on every call**: `inputs.browser` ("chrome" by default, "edge" when the user works in Edge) is not only used to open the tab — every browser call of Stage 1, Stage 2, Stage 3 and the local-edit block carries the same `browser` value together with this run's `tabId` and `genId`, so two runs interleaved across Chrome and Edge can never route a call into the other run's browser. **Before entering this flow, look at which browser the conversation has already been using** (the `browser` value of its most recent browser call, or the browser the user named): when that is Edge, pass `browser: "edge"` instead of letting the default flip the Gemini run to Chrome; only switch browsers when the user explicitly asks to. **An explicit `browser` updates the session's default routing**: after a call that carries `browser: "edge"` (or `"chrome"`), later browser calls in the same conversation that omit `browser` default to that browser — so a run never relies on that implicit default. Before switching to another browser for a different task, record the original task's `browser`; before resuming the original task, explicitly pass its original `browser` again (do not rely on auto-routing by `tabId` alone), and pass the explicit `browser` on every call of a run. Record `browser` with `tabId` / `genId` / `groupId` and pass it to the later stages.
- **Tab ownership is settled before `tab_open` runs**: `tab_open` reuses the first unreserved blank tab in the group **and navigates it inside the same call**, so once it has run the tab is already gone. Stage 1 therefore asks `group_status` **without** creating first: a group it has to create itself comes with one `about:blank` tab that belongs to this run and is used normally, while a group that already existed and holds a blank tab (or a tab whose URL the host will not reveal) stops at `stage: "open_blank_tab_in_group"` **before** `tab_open` — nothing was opened, navigated, typed or sent. Close that tab, or confirm it is free and pass it as `inputs.tabId`, then re-run. `stage: "open_reused_tab"` is the last-resort guard for a blank tab that appeared after the snapshot: by then `tab_open` has **already navigated** that tab to the workbench address, but nothing was typed or sent.
- **`groupId` is only trustworthy when `group_status` parsed one group block**: the real tool prints exactly one header block for this session's group and lists other conversations' groups as bare titles with no `groupId` and no tab lines, so more than one block only happens when another group's **title** happens to look like `tab group … groupId N`. Stage 1 returns the first parsed block's id, so in that case it may name another conversation's group. Before calling `group_done({ groupId, keep: true, browser })` on such a result, confirm the group really holds this run's tab; when in doubt, tell the user the tab id and let them keep it manually instead of marking someone else's group as kept.

### Prompt template

The Chinese template below works well for WeChat article covers: 16:9 with a horizontal safe band in the middle (about 12% empty at the top and bottom so it crops to 2.35:1), main title plus subtitle, up to 4 frosted-glass cards, one gold highlight, style and prohibitions. **Numbers must match the article.** For other uses, change the ratio or purpose wording and pass `mode: "raw"` in Stage 3 (keeps the original `cover.png`, no 2.35:1 crop).

### Stage 1 `run_code` — open the workbench → type the prompt → pick the ratio → send (returns in about 10–20 s; does not wait for the image)

Pass `inputs: { prompt: "<full prompt>", aspectRatio: "16:9", groupTask: "Gemini cover", browser: "chrome", sendConfirmed: true, tabId: <optional reusable tab id>, workbenchUrl: <optional same-origin workbench URL> }` (`aspectRatio`, `groupTask`, `browser`, `tabId` and `workbenchUrl` are optional; `browser` defaults to `"chrome"` and must be `"chrome"` or `"edge"`; **`sendConfirmed: true` is required before anything happens** — without it the stage returns `stage: "await_send_confirm"` **before any browser call**: no tab is opened, no prompt is written into any page and nothing is sent; pass `tabId` only when the caller explicitly knows and confirms the tab is reusable — the script requires it to be a positive integer listed in this group's `group_status` tabs, otherwise it refuses before any browser call; without `tabId` the run first asks `group_status` without creating, so a group it creates itself is used normally while a pre-existing group holding a blank tab stops at `open_blank_tab_in_group` before `tab_open`; `workbenchUrl` is only for forcing a UI language, for example `https://gemini.google.com/image?hl=en`, and must be an `https://gemini.google.com` URL with no whitespace, or the script returns `stage: "validate"` without opening a tab). Run the Stage 1 code block below verbatim.

Return values and what to do:

- `ok` is `true` only when `submitted && ratioOk`.
- **If `ok: false` comes back with a `stage` (`validate` / `group` / `open` / `open_blank_tab_in_group` / `open_reused_tab` / `reuse_goto` / `origin` / `editor_missing` / `type` / `prepare_unknown` / `genid` / `await_send_confirm` / `send_unknown` / `explicit_tab_not_in_group` / `group_create_unverified` / `fallback_blocked`)**: read the stage before doing anything else. **`validate`** is returned before any browser call (missing or non-string `prompt`, malformed `aspectRatio`, a `browser` other than `"chrome"` / `"edge"`, an explicit `tabId` that is not a positive integer, or a `workbenchUrl` that is not on `https://gemini.google.com` or contains whitespace): fix the inputs and re-run; nothing was opened or sent. **`await_send_confirm`** is also returned **before any browser call**: no tab was opened, no prompt was written into any page and nothing was sent. An unauthorized run therefore performs **no page check at all** — it cannot tell you whether the workbench is reachable, whether the prompt box exists or whether the target aspect ratio is selectable; if you need that before asking the user, confirm it read-only (for example let the user open the page) and never run with `inputs.sendConfirmed: true` just to probe. Tell the user the target site, the prompt summary and that one image generation will be spent, and only after the user explicitly confirms re-run this stage as a normal run with `inputs.sendConfirmed: true` (the blocked run left nothing behind, so there is nothing to resume and no `tabId` to pass back). **`group`** keeps the browser tool's own error text in `detail` and sets `needsHuman: true` when the tool asks for a human handoff (extension not installed, not enabled, or not connected): follow that reason instead of retrying blindly. **`open`** means `tab_open` returned no usable tab id. **`open_blank_tab_in_group`** means the group already existed and holds a blank tab (or a tab whose URL could not be read), or `group_status` yielded no parsable group block, so `tab_open` could have handed that tab back and navigated it: Stage 1 stopped **before** `tab_open`, so nothing was opened, navigated, typed or sent — close that tab, or confirm it is free and pass it as `inputs.tabId`, then re-run. **`open_reused_tab`** is the last-resort guard for a blank tab that appeared after the snapshot: `tab_open` has **already navigated** that tab to the workbench address, but nothing was typed or sent, and you may only continue by explicitly passing that `tabId` after confirming it is free. **`reuse_goto`**, **`origin`** and **`explicit_tab_not_in_group`** must not be blindly retried: a retry that keeps the explicit `tabId` only calls `group_status` + `goto` again and opens **no** new tab, while a retry without `tabId` opens another tab. If `explicit_tab_not_in_group` was caused by `group_status` parsing more than one group block (which only happens when another group's title looks like `tab group … groupId N`), re-run **without** `tabId` (a fresh tab) instead of retrying the same id; `origin` results carry only `location.origin`, never the full URL, so no query string or fragment can leak back. **`editor_missing`** means the Gemini prompt box was not found and the script refused to write into an arbitrary text box. **`type`** means the in-page write did not read back, or the editor changed right before sending, so the send button was **not** clicked — this branch can only happen in a run that already carried `inputs.sendConfirmed: true`, so this generation is authorized: when `baselineReady: true` you may type the prompt manually, send it, and then run Stage 2 and Stage 3 with the returned `tabId` and `genId`; when `baselineReady: false` do not assume Stage 2 can run. Any *further* generation still needs a new explicit confirmation. **`prepare_unknown`** means the prepare expression failed or was unparsable: nothing was sent and the Stage 2 baseline may be missing. **`genid`** means the page generation id (`window.__geminiGenId`) is no longer this run's genId before a send or fallback click: another run may own the page now; nothing was clicked and the fallback did not run — verify tab ownership before doing anything else (do not continue with the returned `genId`). **`group_create_unverified`** means the group this run asked to create did not come back as exactly one group block holding exactly one `about:blank` tab, so ownership is unclear: nothing was opened, navigated, typed or sent — inspect the group with `group_status` or re-run without `tabId`. **`send_unknown`** means the send expression failed, the direct in-page click's bounded post-click confirmation (no editor clear, no generating state and no new image in a new reply within 8 s) could not confirm, or the fallback click failed or returned an unparsable result, so it is **unknown** whether the send button was clicked: the pre-send baseline and `genId` are preserved, **nothing was clicked again**, and you must not claim that no quota was spent — verify the page (prompt box emptied, stop button, new images) before deciding; if the prompt really was sent, continue with Stage 2 using this `genId`; never re-run Stage 1 while the state is unknown. **`fallback_blocked`** means the snapshot fallback refused to click because the prompt was no longer in the editor, the page was already generating, a new image had appeared since the pre-send baseline, or that baseline could not be verified: this run clicked nothing, but check the page before assuming nothing is running, and never blindly re-run Stage 1. **Do not continue to Stage 2 or Stage 3 with the returned `genId` / `baselineReady` after `fallback_blocked` or `send_unknown`** until you have confirmed which generation the page is showing.
- If `submitted: false` comes back without a `stage` (the page expression ran and reported that it did **not** click, and the snapshot fallback found no usable send line): this run clicked nothing; snapshot the tab, confirm the prompt is still in the box and that no generation is running, and only then decide — **never re-run Stage 1 unchanged**, or the prompt may be submitted twice. A reported `promptReady: false` is handled like `type` above.
- If `submitted: true` but `ratioOk: false`: the prompt **was** sent; do not re-run Stage 1 (that would spend quota twice). Pick the wanted aspect ratio manually in the page; if the image came out in the wrong ratio, check whether it still satisfies the crop safe band before deciding to regenerate.
- **Parallel and interleaved runs, and reuse**: every run opens its own tab and keeps its own page `window` baseline (`tab_open` navigates the tab it returns inside the same call, so a sibling run's already-navigated tab is never blank and can never be handed back); record each run's `tabId`, `genId`, `groupId` **and `browser`** and pass them only to that run's Stages 2 and 3 — every browser call of a stage carries that run's `browser` binding, so runs interleaved across Chrome and Edge cannot cross-route. Only an explicit `inputs.tabId` reuse navigates that tab and clears its `window` baseline and any un-fetched image, so confirm ownership and that no earlier run is still working there before passing it. Stages 2 and 3 accept only this run's recorded `tabId` (or one the user explicitly names), require this run's `genId`, and re-check that the page is still on `https://gemini.google.com` before reading.

### Stage 2 `run_code` — wait for the image and convert it to a dataURL (idempotent, re-entrant; pass `timeout_ms: 360000`)

Pass `inputs: { tabId: <Stage 1's tabId>, genId: <Stage 1's genId>, browser: <this run's browser, default "chrome"> }`. **`genId` is required**: the stage refuses to run without it, checks `window.__geminiGenId` against it at the start of every poll and again immediately before the canvas write, and never substitutes a value read from the page — so an image produced by another run on the same tab can never be stored as this run's result. Each `evaluate` polls at most 18 s (far below the 90 s tool timeout), about 280 s in total. The `tabId` must be this run's Stage 1 result (or the local-edit record) or a tab the user explicitly named — never pick a tab from a shared group by its Gemini URL. `pending: true` means keep waiting: **re-run this stage unchanged** (the `__geminiBaseSrcs` and `__geminiBaseImgs` baselines were saved before submitting, so no old image is mistaken for the new one and the prompt is never re-sent). A candidate is accepted only when it is new since the baseline, is not an uploaded-preview thumbnail (`alt` containing `预览图` / `preview`), is at least 800 px on its **longer** side (so a 756×1344 portrait result is accepted), is not inside the composer, and sits inside a model-reply container that **appeared after this run's pre-send baseline** (the baseline records every reply container before submitting, so an image that lazy loading inserts into an older reply never counts; the baseline is keyed by container element, so a reply container the page rebuilds counts as new, but its already-loaded images are still excluded by the source baseline; every matching ancestor on the parent chain is collected: if any matching ancestor is in the baseline the image is rejected (a new `generated` wrapper inside an old reply never makes it new), and the image also needs an ancestor in the stable reply selector (`message-content, [data-message-author-role="model"], [class*="model-response"], [class*="response-container"]`, without `[class*="generated"]`) because a lone `generated` wrapper is not a reply container; an image whose own class matches the selector is never treated as its own container; a generated-image `alt` is only a signal and is never sufficient on its own); when only unattributable large images exist the stage keeps waiting and finally reports `attribution: "unverified"` — treat that as "needs a human look", never as a result. A `pending: true` with `transient: true` (one recoverable error or an unparsable result) can be retried after a few seconds; after three in a row, snapshot the tab. `stage: "genid_mismatch"` means the page's generation id is not this run's: stop and check the tab instead of reading anything. If it reports `baseline __geminiBaseSrcs missing` (page reloaded or navigated), stop waiting and snapshot: **as long as the prompt may already have been sent (including a manual send after a Stage 1 error), never re-run Stage 1** (that would send and bill it twice) — check whether an image already exists and let the user confirm before any further action; only consider a new Stage 1 run when you are sure nothing was ever sent **and** the user has confirmed the new generation. Run the Stage 2 code block below verbatim.

If `stillRunning: false` twice in a row with no new image (the result carries only the fixed `code: "timeout"` and the fixed `attribution` — no page text is returned), `snapshot` the tab to tell a content rejection from a page problem. A new generation always needs the user's explicit confirmation first (state the target, the new prompt and the extra quota), so never re-run Stage 1 on your own.

### Stage 3 `run_code` — read the slices, decode to disk and crop

Pass `timeout_ms: 360000` (a 2K or 4K PNG can be hundreds of slices, so the default 120 s is tight). Pass `inputs: { tabId, outDir: "<absolute target directory>", mode: "wechat", scriptPath: "<absolute path of cover_tools.py>", genId: "<genId from Stage 1 or 2>", browser: <this run's browser, default "chrome"> }` (`scriptPath` comes from this `SKILL.md`'s directory; `mode` defaults to `"wechat"` and writes `cover.png`, `cover.jpg` and `cover_900x383.jpg`; use `"raw"` for ordinary illustrations to keep only `cover.png`; `prefix` renames the files and may start with a hyphen such as `"-poster"`; `overwrite: true` is the only way to replace existing output files — by default a taken name makes the whole group fall back to a `-N` suffix and the **actual paths are returned in `result.files`**, so always use those paths downstream). **`genId` is required** and is verified when the metadata is read and again on every slice, so an image belonging to another run can never be written to disk. Tool failures are returned as `ok: false` with the failing offset and reason instead of throwing, and nothing is written when any check fails. Run the Stage 3 code block below verbatim.

Stage 3 is cross-platform: it writes a short-lived runner `.__gemini_cover_run_<id>.py`, a JSON config and a small state file into the workspace root, and the runner calls `cover_tools.py` with an **argv array** via `subprocess`, so no shell quoting is involved and no value is ever expanded or executed by a shell. It needs Python 3 with Pillow and a writable workspace root; it tries `python3` first and falls back to `python` whenever `--init` fails (cannot start, no Pillow, and so on). **The workspace never takes part in module lookup for the modules this runner and the child import**: the runner uses only the builtin `sys` module to drop its own script directory (`sys.path[0]`), every empty or relative entry, and any other entry that is the same directory by inode (for example `PYTHONPATH=<workspace root>`, including a symlinked path or a case-variant spelling on a case-insensitive filesystem), and the child process gets a `PYTHONPATH` with the workspace root removed, so a `json.py` or `PIL.py` sitting in the workspace can never shadow the standard library or Pillow (plain `python3 -I` is deliberately not used, because it would also disable the user site-packages where Pillow may live). **Not covered**: files the interpreter itself imports at start-up before any of our code runs — a workspace `sitecustomize.py` / `usercustomize.py` still executes when `PYTHONPATH` explicitly contains the workspace root. **Also not covered**: a `PYTHONPATH` entry pointing at a **sub-directory** of the workspace or at a **zip file inside** the workspace — a same-named module there is still imported; the runner only drops entries that are the workspace root itself by inode, and extending that to descendants would wrongly drop third-party packages installed in workspace sub-directories. The base64 payload goes into a **private 0700 directory** created with `tempfile.mkdtemp()` and is never written under a predictable shared name; that directory is outside the workspace, so in a restrictive permission mode the `tools.write` into it may need your approval — if it is refused the stage returns `write temp b64 failed` and can be re-run with the same inputs after approving the write; `--init` removes that directory again if it cannot record it (a directory it cannot remove is reported as a `residual` line and surfaced as `cleanupFailed: true`), and every early return in the JS (temp write failure, config write failure, runner start failure) calls the runner's `--cleanup` mode, which removes the private directory, the state file, the config and the runner itself. Cleanup only trusts a handle it can verify: the runner removes a directory only when it is a direct child of the system temp directory, carries the `gemini_cover_` prefix and holds an owner marker (`.owner.json`, written by `--init`) whose token matches the state file; a replaced, unreadable or incomplete (no `tmpDir`) state file makes `--cleanup` exit 6 with a `residual` message instead of removing the directory it could not verify (the state file, config and runner are still removed, and when the directory cannot even be located the message names the system temp directory to check), and the stage then returns `cleanupFailed: true` with that message (delete the named directory manually). The runner creates the state file and the owner marker with mode `0600` (never the umask) and tightens the config and the runner itself to `0600` when `--run` starts, where the filesystem supports it (only macOS has been verified), so other users on a shared machine cannot read the owner token. **Still not covered**: someone who can already rewrite this run's state file in the workspace (the same user, or anyone with that write access) can point the handle at another run's `gemini_cover_*` directory under the same temp directory — the three checks above do not tell runs apart, so that other directory would be removed. A `residual` line printed by the `--run` cleanup is surfaced the same way (`cleanupFailed: true`). Cleanup runs with every interpreter that managed to start the runner, so a `python3` without Pillow that fell back to `python` is still cleaned up. **Residual files are still possible** when the `tools.bash` call itself throws or the whole `run_code` is killed by its timeout, or when a `--run` is killed after printing a `residual` line but before removing its own files (nothing can run a clean-up then): the runner, config and state file may stay in the workspace root and the private directory with the base64 payload may stay in the system temp directory — delete them manually and re-run. A `--run` that cannot read its config (corrupt JSON or a missing key) is no longer one of those cases, because it cleans up in its own `finally` block and exits 5; after a `--run` that exited non-zero **without** printing a `residual` line the JS additionally calls `--cleanup` once (a printed residual is final, is surfaced as is, and means the runner has already removed itself, so no second cleanup is attempted). Because nothing in it depends on shell syntax, it is not tied to a particular shell and is designed to behave the same on macOS, Linux and Windows; only macOS has been verified end to end. **A failed write can leave a half group**: if writing one of the three files fails (disk full, permission change), the files already written stay on disk, so the next run in the same directory falls back to a `-N` suffix — delete the partial files and re-run. Stage 3 never sends anything and never spends quota, so any Stage 3 `ok: false` (runner / config / temp write failure, temp path unavailable, `genId` mismatch, non-Gemini origin, slice read failure) can simply be re-run with the same inputs after fixing the cause.

### Visual verification (mandatory), writing the cover into an article, and cleanup

1. **Verify text and crop**:
   - **Pick the file to verify from this run's Stage 3 `result.files` only — never rebuild a path from `prefix`.** Stage 3 may have suffixed the group (`-1`, `-2`, …) when a name was already taken, so `<outDir>/<prefix>.jpg` can point at an older run's image. Take the record whose `file` is the actual output of this run: for `mode: "raw"` the `.png` record; for `mode: "wechat"` the `.jpg` record whose `w` is `2400` (the large cover) or `900` (the small one). Use **that exact `file` value** for `read`, for the consented temporary upload below, and for any later local-edit reference; if no matching record exists, stop and report instead of guessing a path. If the model can read images directly, `read` that `file` and check the title, every card's numbers and prices, and the crop safe area character by character. **Privacy first:** if the user requires images to stay local or explicitly asked not to send them out (for example "do not upload", "local only", "keep it private"), do **not** `read` the image at all (reading sends it to the current model provider as multimodal input) and do not use the temporary-upload path below either — ask the user to check the image locally instead; never read or upload silently.
   - If the model cannot read images inline (`read` says the modality is unsupported): **do not upload by default — ask for explicit consent first.** Tell the user that the temporary-upload path publishes the image to a reachable external URL that expires, and ask whether they agree. **Only after the user explicitly agrees**: **load the `mcode-tools-master` skill first** (required before any `mcode-tools` command), run `mcode-tools upload_temp_url <image path>` on **the same `result.files` record chosen above** to get a `temp_url` (this temporarily publishes the image to a reachable URL that expires), then `mcode-tools connector call connector__matrix__describe_images --args-file <json>` with `{"image_info":[{"url":"<temp_url>","prompt":"Check the title, subtitle, every card name, number and price for typos, and whether any text is cut off after the 2.35:1 crop"}]}`. If the user declines, has not explicitly agreed, or requires images to stay local (for example "do not upload", "local only", "keep it private"), **skip the temporary-upload path entirely** and ask the user to verify the image themselves (or use a local-only method); never upload silently.
   - If verification fails, **do not regenerate on your own**: report exactly what is wrong (which number or text, and whether the crop cut something) and ask the user whether to fix it with the local edit flow below (change only the wrong number or text) or to change the prompt and start a new generation. Any new generation or reference-image upload needs the user's explicit confirmation first, because it sends content to Gemini and spends additional subscription quota; only the read-only waiting and fetching stages run without a new confirmation.
2. **Write the cover into `article.md` (only when writing a WeChat article and the workspace has an `article.md`)**:
   - Base it on the `file` field of the **actually generated large cover JPG** in Stage 3's `result.files` (the record whose `w` is `2400` — the large cover is always 2400 wide, the small one 900) and use it verbatim; **never rebuild the file name from `prefix`** (Stage 3 may have suffixed the whole group with `-N`). Compute `relCover` relative to the directory of `article.md` with the standard library only (`os.path.relpath`), using **the same `interpreter` Stage 3 returned** (the `python` fallback on Windows applies here too), with forward slashes, and **with `-I`** so a workspace file such as `pathlib.py` or `os.py` can never be imported instead of the standard library: `<interpreter> -I -c "import os,sys;print(os.path.relpath(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])).replace(os.sep, '/'))" <absolute path of the large cover> <directory of article.md>` (the two paths travel as separate argv arguments, never inside the code string). Passing `article.md`'s sibling `images/` as Stage 3's `outDir` is the simplest setup; if the command fails because the cover and `article.md` are on different drives (for example a `ValueError` saying the path is on another mount), do **not** write an absolute or backslash path — ask the user to generate the cover into a directory inside the article's directory (for example `images/`) and compute the relative path again.
   - Insert a single line `![封面：<summary>](<relCover>)` directly below the `# H1`: with the default prefix `cover` and `outDir` being the sibling `images/` this is `![封面：<summary>](images/cover.jpg)`; with a custom prefix (for example `poster`) write `![封面：<summary>](images/poster.jpg)` — **never hardcode `images/cover.jpg`**, and no HTML comments.
   - The transform script belongs to a separate skill (`wechat-publish`) and is **not part of this plugin**: run it only when `test -f ~/.agents/skills/wechat-publish/scripts/transform.py` and `articles/<slug>/article.md` exist (`<interpreter> ~/.agents/skills/wechat-publish/scripts/transform.py articles/<slug> --author <author>`, keeping any summary/author arguments the user customized), then check that `report.json` has `cover` = `images/cover.jpg` (note: `transform.py` renames every cover to `cover` inside its own output directory `<article>/wechat/images/`, so the `cover` in `report.json` is relative to that `wechat` output directory and independent of the source cover file name — check this fixed value and do not compare it with `relCover`, which is relative to `article.md`) and that `warnings` is empty; skip this step when the script does not exist (the cover itself is complete; tell the user to publish manually).
3. **Cleanup and keeping the result page (`tab_close` versus `group_done` with `keep: true`)**: first confirm the user's intent (done and wants cleanup, leave it alone, or explicitly wants the result page kept). Operate only on this run's Stage 1 `tabId` (the same verified `tabId` for a local edit) and the `groupId` Stage 1 returned, with the `browser` bound for this run:
   - **User is done and wants cleanup (default cleanup path)**: call `tab_close({ tabId, browser })` (in `run_code`: `await tools["mcp__mcode-browser__tab_close"]({ tabId, browser })`) to close only this run's tab. **Never** pass `groupId` to `tab_close`, and **never** call `group_done` for cleanup (a `group_done` without `keep: true` closes the whole group). When the user neither asked for cleanup nor for keeping, leave the tab alone, but tell the user honestly that the extension reaps idle, un-kept tab groups after about 30 minutes; do not close it on your own.
   - **User explicitly wants the result page kept**: **merely not calling `tab_close` is not enough** — the `mcode-browser` extension runs `reapIdle()` every minute and closes tab groups that have been idle for about 30 minutes and are not marked `kept`. Use the official non-closing keep path: `group_done({ groupId: Number(groupId), keep: true, browser })` (in `run_code`: `await tools["mcp__mcode-browser__group_done"]({ groupId: Number(groupId), keep: true, browser })`). **Pass only `groupId`, `keep: true` and `browser`; do not pass `task`** (passing `task` or `sessionTitle` makes `resolveGroup` rename the group and reset `meta.kept` to `false`). With `keep: true` the tool **closes 0 tabs** and only sets the group-level `meta.kept = true`, collapses the group with a `✓` prefix and excludes it from idle cleanup (there is no per-tab `kept` switch). **You must verify the returned text**: the success wording is `Kept N tab(s) in group "…" (collapsed, excluded from auto-cleanup).` — it counts only when the text contains `Kept ` and `tab(s) in group` (a non-error answer such as `Group N is not available any more … nothing to clean up` means it did not take effect). If the group is shared with other tasks, this marks the **whole group** as kept (still closing nothing), so tell the user the group name (`✓` prefix) and the effect beforehand.
   - **A keep from an earlier run is reset**: `resolveGroup` resets `meta.kept` to `false` whenever a call that matches the group carries `task` or `sessionTitle` (the desktop bridge injects `sessionTitle` automatically), so a new run's `group_status` or `tab_open` can silently un-keep a result group you kept before. Track which `groupId`s the user asked to keep in this conversation; after **all** `group_status` and `tab_open` calls of the current run are finished, re-apply `group_done({ groupId: Number(groupId), keep: true, browser })` to each group that should stay kept and check for `Kept` in each answer. After the cleanup step, do not call **any** `group_status` or `tab_open` on that group again (even without `task`, the bridge injects `sessionTitle` and resets `meta.kept`).
   - **Honest degradation when keep cannot be applied**: if `group_done` returns `isError` (for example a shared group reports `belongs to another conversation`) **or** the text lacks `Kept ` or contains `nothing to clean up` or `not available any more`, treat it as not applied; do **not** try a closing command instead and do **not** claim idle cleanup is prevented. Tell the user the result `tabId` and the group name or `groupId`, and say that `keep=true` could not be set because the group belongs to another conversation or is no longer managed by this one, so it may still be reaped after about 30 minutes idle; suggest dragging the tab out of the MiniMax tab group or renaming the group manually if they need it long-term. Do not retry `group_done` in a loop.

### Local edit (change text or colour on an existing cover instead of regenerating)

Measured on 2026-12-26 and re-checked on the English UI on 2026-12-29:

- The visible "上传照片 / Upload a photo" button (`<button class="start-card-upload-button">`) **cannot** be passed to `attach_files` directly (it reports `not an <input type="file"> and has no associated file input`). The real receiver is the hidden `input[type=file][accept*="image"]`; its `.hidden-uploader` wrapper carries `aria-hidden="true"`, so it gets no snapshot ref. Temporarily remove that wrapper's `aria-hidden` and expand its size, take a `snapshot` to get the `file` ref, attach, **restore immediately**, then poll until the reference thumbnail appears.
- After sending, the reference image reuses the same `blob:` URL inside the message bubble (already in the `__geminiBaseSrcs` baseline, so Stage 2 will not mistake it for a new image); Stage 2 additionally excludes images whose `alt` contains `预览图` or `preview` (measured on the English UI on 2026-12-29: before sending, the thumbnail in the composer has an empty `alt` and is 256 px wide; after sending, the reference image in the message bubble has `alt` = `Uploaded image preview` and is 1024 px wide, which passes the size filter, so this `alt` rule matters in English too; generated images carry `alt` = `, AI generated` and are never excluded by it). The edit script keeps the session's current ratio; write the wanted ratio in the edit prompt if you need another one.

Run it in a Chrome Gemini tab whose ownership is known. `inputs.tabId` may only be the `tabId` this flow's Stage 1 returned and recorded, a workbench `tabId` the caller already recorded, or a tab id the user explicitly named — **never** pick a tab from a shared group just because its URL is Gemini (if you need a fresh workbench without ownership evidence, do **not** call `tab_open` directly and never before the user's send confirmation: first run the Stage 1 ownership probe with this run's `browser` — `group_status({ task: <the same groupTask as Stage 1, default "Gemini cover">, autoCreate: false, browser })`; no group for that task → `group_status({ task: <same>, autoCreate: true, browser })` and use the `about:blank` tab it created; a group that already exists and holds a blank tab, or a tab whose URL cannot be read → stop and ask the user to close it or confirm it is free (pass it as `inputs.tabId` only after that); only then `tab_open` `https://gemini.google.com/image` — and never treat a successful `tab_open` as proof of a brand-new tab: it reuses the first unreserved blank tab in the group and navigates it inside the same call, which is exactly what the probe above rules out. Record the returned `tabId` as this run's and pass only that. A brand-new `/image` session has no earlier context, so text edits should normally stay on the original tab). The script checks `location.hostname === 'gemini.google.com'` when it starts and again immediately before attaching the reference image, and verifies that the uniquely tagged image `input` still exists; on any mismatch it aborts without calling `attach_files`. It creates no tab group or tab.

1. **Prepare and submit the edit** `run_code`: pass `inputs: { tabId: <target tab id>, refImagePath: "<absolute reference image path>", prompt: "<edit instruction, for example: keep this cover's layout, colours and all other text exactly as they are, change only the number X on card 3 to Y, output a 16:9 image>", browser: <this run's browser, default "chrome">, sendConfirmed: true }`. **`sendConfirmed: true` is required**: without it the script stops at `stage: "await_send_confirm"` before uploading the reference image or touching the page, and reports the file, the prompt summary and the quota cost — tell the user those and only re-run after they explicitly confirm. Run the edit code block below verbatim.
2. **Wait and save**: after the script returns `ok: true`, run **Stage 2** with the same `tabId`, the `genId` this script returned and this run's `browser` (re-run unchanged while `pending: true`), then **Stage 3** with `tabId`, `outDir`, `scriptPath`, `genId: <the genId this script returned>` and this run's `browser`. Both stages require the returned `tabId`, `genId` and `browser`.
3. **Avoid overwriting, verify and clean up**: to keep the previous version for comparison, change `prefix` in Stage 3 (for example `cover_v2`) or back up the old files first; after saving, verify with "Visual verification" above that the target numbers really changed and nothing else was altered, then follow the cleanup and keep rules in item 3 above: cleanup uses `tab_close({ tabId, browser })` for that tab only; when the user explicitly wants the result page kept, call `group_done({ groupId: Number(groupId), keep: true, browser })` after all browser queries of this run (never pass `task`; it closes 0 tabs and prevents idle reaping; **you must check that the returned text contains `Kept ` and `tab(s) in group`**, and treat any non-error text without `Kept`, or an error, as not applied and degrade honestly; prefer the `groupId` this run's Stage 1 returned, and if you only have the `tabId` you may `group_status` once to confirm ownership and then immediately apply `group_done` — never guess a `groupId`).

Return values of the edit script: if `ok: false`, read `stage`. `validate` means `inputs.tabId` (which must be a positive integer), `refImagePath`, `prompt` or `browser` is missing or invalid (nothing was touched; fix it and re-run). `await_send_confirm` means nothing was uploaded and nothing was sent: report the reference file, the prompt summary and the quota cost, and re-run with `inputs.sendConfirmed: true` only after the user explicitly confirms. `origin`, `unhide`, `pre_attach_check` and an explicit `attach` refusal mean the tab was not on `https://gemini.google.com`, the origin or the tagged image file control was lost **before** `attach_files`, or `attach_files` definitely refused the upload (for example a wrong ref, an invalid path or a missing local file): **no reference image was uploaded and no prompt was sent** (`referenceAttached: false`): do not blindly re-run; confirm the `tabId` is still the workbench the user meant, ask the user to restore `https://gemini.google.com/image` if needed, or use a correct `tabId` the user explicitly names (these results carry only `location.origin`, never the full URL). A positive upload is **only** the confirmed receipt `Attached 1 file(s) to <ref>:` listing this run's `refImagePath` (without `unconfirmed`); `attach_unknown` means the upload outcome is **UNKNOWN** (timeout, disconnect, navigation during commit, cancellation, blocked or a missing/unconfirmed receipt): no `referenceAttached` boolean is reported, the script stops before writing the prompt or clicking send, and you must `snapshot` the tab to verify whether the reference image is attached — never tell the user it was not uploaded and never blindly re-run. Once the attach is confirmed, every later result carries `referenceAttached: true`: the file **is attached**, so never tell the user "the reference image was not uploaded" and never re-run blindly (a second run attaches and bills a second image). `thumb` means no new reference preview appeared within 15 s — only a new `blob:` image element of at least 100 px **inside the prompt box's input area** (the ancestor container holding both the aria-labelled prompt editor and the tagged upload input, with a composer/input-area/form fallback) and **outside every model-reply container** (checked along its ancestor chain with the full reply selector) counts, so a historical reply or user-message image that lazy-loads never passes; nothing was written or sent, so `snapshot` the tab and check the file format before deciding. `preview_lost` means the reference preview was no longer in that input area right before sending (after the prompt was prepared, or before a fallback click): the prompt was **not** sent and nothing was clicked — verify the page and whether the reference image is still attached before any re-run. `origin_after_attach` means the tab left `https://gemini.google.com` **after** the reference image was attached and before the send button was clicked: the file is in the page, its remote upload state is unknown and the prompt was **not** sent — verify the page (and whether the tab came back with an empty composer) before any re-run; these results carry only `location.origin`. `editor_missing` means the Gemini prompt box was not found and the script refused to write into an arbitrary text box. `type` means the reference image is attached but the prompt read-back did not match, so the **send button was not clicked** — this branch can only happen in a run that already carried `inputs.sendConfirmed: true`, so this edit is authorized: snapshot the page, type the correct edit instruction manually and send it; when the error reports `baselineReady: true`, run Stage 2 with the returned `tabId` and Stage 3 with the returned `genId`; when it reports `baselineReady: false`, the baseline save failed too — restore the page and connection and check whether an image already exists instead of assuming Stage 2 can run. Any *further* edit still needs a new explicit confirmation. `prepare_unknown` means the prepare expression failed or was unparsable: nothing was sent and the Stage 2 baseline may be missing. `send_unknown` (`referenceAttached: true`) means the send expression failed, the direct in-page click's bounded post-click confirmation (no editor clear, no generating state and no new image in a new reply within 8 s) could not confirm, or the fallback click failed: it is **unknown** whether the send button was clicked, the pre-send baseline and `genId` are preserved, nothing was clicked again, and you must not claim that no quota was spent — verify the page first. `genid` means the page generation id changed before a send or fallback click: another run may own this page now; nothing was clicked and no fallback ran — verify tab ownership before doing anything else. `fallback_blocked` means the snapshot fallback refused to click; this run clicked nothing, but check the page before assuming nothing is running. In no case blindly re-run this edit script, or the reference image may be attached and billed twice.

## 硬边界与避坑（2026-12 实测，务必遵守）

- **两个超时别撞上**：`run_code` 宿主沙箱默认 120 秒超时（第 2 段等待时须给 `run_code` 传 `timeout_ms: 360000`）；`mcp__mcode-browser__evaluate` 单次宿主超时约 **90 秒**——因此**每个 `evaluate` 里的页面轮询不得超过 20 秒**，长等待放在 `run_code` 循环里串行调多次短 `evaluate`。
- **`run_code` 沙箱没有 `setTimeout`**：等待必须放在页面 `evaluate` 的 `new Promise(r => setTimeout(...))` 里执行（模板中的 `sleepInPage` 已封装）。
- **出图可能排队数分钟**：实测快时约 40 秒，慢时排队超过 4 分钟。第 2 段设计成**幂等可重入**：没等到就返回 `pending: true`，原样再跑一次第 2 段即可续等，**不会重复发送提示词、不会多扣生图额度**。
- **脚本路径（第 3 段必传）**：`cover_tools.py` 在本 `SKILL.md` 同目录的 `scripts/cover_tools.py`。调用第 3 段时通过 `inputs.scriptPath` 传入它的绝对路径——从本技能加载信息的 `Location:` 字段拿到本 `SKILL.md` 的绝对路径，取所在目录拼接 `scripts/cover_tools.py` 即可（自动适配本地、插件市场或 Git 导入等不同安装目录，不要写死路径）。依赖 Python 3（先试 `python3`，失败回退 `python`）与 Pillow。
- **维护回归自检（仅修改本 Skill 或脚本后手动跑，正常生图流程不执行）**：运行同目录脚本 `python3 <本 SKILL.md 所在目录>/scripts/regression_test.py`（相对本 SKILL.md 路径为 `scripts/regression_test.py`；需要 `node`、带 Pillow 的 `python3` 与 POSIX shell——harness 调 `/bin/bash`，因此该维护自检只在 macOS/Linux 上跑，Windows 不跑）。它会抽出 4 个 JS 块跑 `node --check`，并用离线假 DOM **真实执行** `evaluate` 表达式，覆盖：发送授权门禁（未传 `inputs.sendConfirmed === true` 时既不页面内点击也不走快照发送）、提交三态（确认已发送／页面明确未点／`send_unknown` 时不补点、不重写基线）、不完整发送回执一律 `send_unknown` 且不补点、带来源校验的页面内写提示词且绝不回退到任意文本框、来源拒绝只回固定错误码加 `location.origin`（不回完整 href）、显式 `tabId` 非法时在任何浏览器调用前拒绝、`tab_open` 复用组内空白页时拒绝、`group_status` 错误文本与 NEEDS_HUMAN 原因保留、快照兜底匹配 `发送`／`发送消息`／`Send`／`Send message`、共享组隔离与显式 `tabId` 规则、无组时显式 `tabId` 直接拒绝且不建组、第 2 段 genId 归属（含页面 genId 被另一轮替换的负例）、候选图归属（生成图 `alt` 或模型回复容器、756×1344 竖版可取回、延迟加载的历史图与上传预览图被排除）、候选图限定提交后新增的模型回复、局部改图的 `referenceAttached`／`origin_after_attach` 阶段区分与仅认输入区新预览的参考图成功条件（延迟加载的历史图被排除）、第 3 段结构化工具错误与逐片 genId 校验且拒绝时零落盘、包装脚本对工作区 `json.py`／`PIL.py`（会 raise）的模块隔离、0700 私有临时目录与所有早退路径的 `--cleanup`、清理信任边界（被替换或不完整的状态句柄不删任何东西并报 `residual`）、用能启动包装脚本的解释器清理、`cover_tools.py` 的独占名称预留／符号链接拒绝／显式 `--overwrite`／纯文件名前缀规则（盘符、分隔符与 `..` 被拒）／新文件固定 0600 私有权限且覆盖不放宽／后续写入失败保留已完成文件／非 UTF-8 管道下的纯 ASCII JSON、保留原解释器虚拟环境的回退自检、裁剪比例，以及中英文界面一致性（含绝不点击 `Send feedback` 诱饵按钮）与 `plugin.json` 双语展示字段。必须打印 `PASS` 且退出码 0。
- **页面细节（中英文界面双适配）**：直达 `https://gemini.google.com/image`（不要从 `/app` 菜单绕）。输入框 aria-label 中文为 `为 Gemini 输入提示`（2026-12-26 复核未变）、英文为 `Enter a prompt for Gemini`（2026-12-29 实测）；「宽高比 / Aspect ratio」按钮在输入提示词后才出现；选完比例后「发送 / Send message」ref 会变，所以用页面内 DOM 点击（带快照 ref 兜底），不跨工具传 ref；停止按钮为「停止回答 / Stop response」。脚本对 `locate`、输入框选择、宽高比、发送（含快照兜底行）、停止状态、参考图 `alt`（`预览图` / `preview`）都做中英双匹配。若未来界面改版导致匹配不到，脚本按 `submitted:false`/`pending` 安全失败并指引人工补点，不会误发。
- **取图方式**：生成图是 `blob:` URL。用 canvas `toDataURL` 存 `window.__geminiCoverPng` 后按 **58000 字符切片、`maxChars: 60000`** 在 `run_code` 内循环取回。**不要点页面「下载」按钮**（实测 `~/Downloads` 不落文件）；**不要在页面内 fetch 本地 HTTP 接收服务**（HTTPS 页调 `http://127.0.0.1` 被拦报 `Failed to fetch`）。
- **标签页归属与保留纪律**：本 Skill 面向 Google Chrome（第 1 段默认显式传 `browser: "chrome"` 绑定，可用 `inputs.browser: "edge"` 覆盖）。`GROUP_TASK` 仅用于标签组归属命名，**不视为本插件独占隔离组**：桌面端本地桥接注入 `session` 时 `resolveGroup` 优先按会话匹配组（同一会话多轮会落进同一个组），拿不到会话 id 的旧宿主或本地开发版则按 `task` 标题匹配（同名 `task` 可能跨对话共享），两种情况下组内都可能有其它轮次或用户的页面。**显式覆盖 `group_status` 工具输出的通用建议**：`group_status` 返回文本中固定附带官方通用浏览器建议（后面即使还列有其它会话标签组也一样忽略）（`use goto in the existing tab`、`call group_done (keep=true only if ...)`）——**本 Skill 一律不适用、忽略这两条建议**：不要因此对组内既有标签做 `goto`，收尾绝不用不带 `keep: true` 的 `group_done`。**标签归属只认明确来源**：第 1 段默认一律 `tab_open` 新建本轮独立标签页（指标签页 tab，不复用既有 tab），**不根据组内第一个 Gemini URL 自动复用标签页**；仅当调用方显式传入 `inputs.tabId`（当前图片流程已记录、或用户明确指定并确认可复用、且属于 `GROUP_TASK` 标签组成员的标签页 id）时才复用该标签（脚本会校验它在 `group_status` 返回的组内标签列表中，不做 URL 推断）。全流程只操作本轮返回或明确传入的 `tabId`，不以「同组且 URL 属于 Gemini」作为导航、改图、上传或关闭的依据。收尾默认需要清理时只 `tab_close({ tabId, browser })` 关本轮标签（必须带本轮 `browser`，否则交错运行时可能关到另一浏览器的标签）；仅用户明确要求保留结果页时才用 `group_done({ groupId, keep: true, browser })`（关闭 0 个标签的非关闭保留路径，见「视觉核对」第 3 条），**绝不**用无 `keep: true` 的 `group_done` 或用 `tab_close` 传 `groupId` 整组关闭。
- **每一次浏览器调用都带本轮 browser 绑定**：`inputs.browser`（默认 `"chrome"`，用户用 Edge 时传 `"edge"`）不只用于开标签——第 1 段、第 2 段、第 3 段与局部改图块里的**每一个**浏览器调用都会带上同一个 `browser`，与本轮 `tabId`、`genId` 一起作为本轮身份传递，因此 Chrome 与 Edge 交错的两轮任务不会把调用路由到对方浏览器。**进入本流程前先看本会话已经在用哪个浏览器**（最近一次浏览器调用的 `browser` 值，或用户点名的浏览器）：若已是 Edge，就显式传 `browser: "edge"`，不要让默认值把 Gemini 这一轮切到 Chrome；只有用户明确要求切换时才换。**显式传入的 `browser` 会更新整个会话的默认路由**：一次带 `browser: "edge"`（或 `"chrome"`）的调用之后，同一会话里不再显式带 `browser` 的浏览器调用会默认沿用该浏览器——因此本轮绝不依赖这个隐式默认值。为别的任务切换到另一个浏览器前先记录原任务用的 `browser`，回到原任务前再显式把原 `browser` 带上（不要依赖只传 `tabId` 的自动路由），一轮里的每次调用都显式带 `browser`。请把 `browser` 与 `tabId`／`genId`／`groupId` 一起记录并传给后续阶段。
- **归属判定必须在 `tab_open` 之前完成**：`tab_open` 会复用组内第一个未预留的空白标签，**并在同一次调用里就把它导航掉**，所以它一旦跑完，该标签已经被导航了。因此第 1 段先用**不带建组**的 `group_status` 探一次：本轮自己新建的组会自带一个属于本轮的 `about:blank` 标签，可以正常用；若是早已存在的组且里面有空白标签（或 URL 读不出来的标签），第 1 段会在**调用 `tab_open` 之前**停在 `stage: "open_blank_tab_in_group"`——没有开标签、没有导航、没有写提示词、也没有发送。关掉那个标签，或确认它空闲后显式传 `inputs.tabId`，再重跑。`stage: "open_reused_tab"` 是快照之后才冒出空白标签时的兜底：此时 `tab_open` **已经**把该标签导航到工作台地址，但没有写提示词也没有发送。
- **`group_status` 解析出多个分组块时，返回的 `groupId` 不可信**：真实工具只为本会话的组输出**一个**头块，其它会话的组只以标题列出（没有 `groupId`、也没有 tab 行），所以只有当别的组**标题**恰好形似 `tab group … groupId N` 时才会解析出多块。第 1 段取的是第一个分组块的 id，多块时它可能指向别的会话的标签组。对这种结果调用 `group_done({ groupId, keep: true, browser })` 之前，先确认该组确实包含本轮标签；无法确认时改为把 tabId 告诉用户、由用户自行保留，不要把别人的标签组标成保留。

## 提示词模板（公众号封面实测好用）

要点：16:9 + 中间横向安全带（上下各留约 12% 空白便于裁 2.35:1）→ 主标题 + 副标题 → ≤4 张磨砂玻璃卡片（每张只有名称、一行小字、一个超大数字、单位、价格，第 k 张金色高亮）→ 风格与禁止项。**数字必须与正文口径一致。**

```text
为微信公众号技术文章设计一张 16:9 横版封面海报，关键信息放在画面中间横向安全带（上下各留约 12% 空白，便于裁成 2.35:1）。深蓝到黑的渐变背景，细网格纹理和柔和蓝紫光晕。画面正中大标题「<主标题>」（白色粗体大字），标题下一行小字副标题「<副标题>」。标题下方并排 <N> 张半透明磨砂玻璃卡片，自左至右依次：① 顶部「<名称>」、中间小字「<说明>」、超大数字「<数字>」、单位「<单位>」、底部「<价格>」；②……。第 <k> 张卡片用暖金色高亮描边作为视觉焦点。风格：干净、专业、信息图海报感、科技感、高对比；中文与数字清晰锐利、排版对齐、不重叠、无错别字；不要多余装饰文字、不要 logo、不要水印。
```

非公众号封面：改提示词的比例/用途说明，并在第 3 段传 `mode: "raw"`（只落原图 `cover.png`，不裁 2.35:1）。

## 第 1 段 `run_code`：打开工作台 → 输入提示词 → 选比例并发送（约 10–20 秒返回，不等图）

在 `run_code` 参数里传 `inputs: { prompt: "完整提示词", aspectRatio: "16:9", groupTask: "Gemini 封面生成", browser: "chrome", sendConfirmed: true, tabId: 可选复用标签id, workbenchUrl: 可选同域工作台地址 }`（`aspectRatio`／`groupTask`／`browser`／`tabId`／`workbenchUrl` 可省略；`browser` 缺省 `"chrome"`，只能是 `"chrome"` 或 `"edge"`；**跑之前必须传 `sendConfirmed: true`**，不传则脚本在**任何浏览器调用之前**就返回 `stage: "await_send_confirm"`：不开标签、不往页面写提示词、不发送；`tabId` 仅在调用方明确提供并确认可复用时传，脚本要求它是正整数且出现在 `group_status` 返回的本组标签列表中，否则在任何浏览器调用前拒绝；`workbenchUrl` 仅在需要强制界面语言时传，例如 `https://gemini.google.com/image?hl=en`，必须是 `https://gemini.google.com` 同域地址且不含空白字符，否则 `stage: "validate"` 拒绝且不打开标签；默认不传 `tabId` 时会先用不带建组的 `group_status` 探一次：本轮自己新建的组正常用；早已存在的组里若有空白标签，则在 `tab_open` 之前停在 `open_blank_tab_in_group`）。代码原样运行：

```js
const PROMPT = inputs.prompt;
const ASPECT = inputs.aspectRatio || "16:9";
const GROUP_TASK = inputs.groupTask || "Gemini 生图";
const BROWSER = inputs.browser || "chrome";
const SEND_CONFIRMED = inputs.sendConfirmed === true;
const RAW_TAB_ID = inputs.tabId;
const TAB_ID_PROVIDED = !(RAW_TAB_ID === undefined || RAW_TAB_ID === null || RAW_TAB_ID === "");
if (!PROMPT || typeof PROMPT !== "string") return { ok: false, stage: "validate", error: "inputs.prompt is required" };
if (!/^\d+:\d+$/.test(ASPECT)) return { ok: false, stage: "validate", error: "inputs.aspectRatio must look like 16:9" };
if (BROWSER !== "chrome" && BROWSER !== "edge") return { ok: false, stage: "validate", error: 'inputs.browser must be "chrome" or "edge"' };
let EXPLICIT_TAB_ID = null;
if (TAB_ID_PROVIDED) {
  const rawStr = String(RAW_TAB_ID).trim();
  const n = typeof RAW_TAB_ID === "number" ? RAW_TAB_ID : (/^\d+$/.test(rawStr) ? Number(rawStr) : NaN);
  if (!Number.isSafeInteger(n) || n <= 0) return { ok: false, stage: "validate", error: "inputs.tabId must be a positive integer tab id; omit it to open a new tab" };
  EXPLICIT_TAB_ID = n;
}
// Optional same-origin workbench URL override (e.g. https://gemini.google.com/image?hl=en to force the English UI); default stays /image
const WORKBENCH_URL = (typeof inputs.workbenchUrl === "string" && inputs.workbenchUrl.trim()) ? inputs.workbenchUrl.trim() : "https://gemini.google.com/image";
if (!/^https:\/\/gemini\.google\.com(\/[^\s]*)?$/.test(WORKBENCH_URL)) return { ok: false, stage: "validate", error: "inputs.workbenchUrl must be an https://gemini.google.com URL with no whitespace (e.g. https://gemini.google.com/image?hl=en)" };
// Send authorization gate: this runs BEFORE any browser call, so an unauthorized run opens no tab,
// writes no prompt into any page and sends nothing. The caller must tell the user the target,
// the prompt summary and the quota cost, and only re-run with inputs.sendConfirmed === true after
// the user explicitly confirms.
if (SEND_CONFIRMED !== true) {
  return {
    ok: false,
    stage: "await_send_confirm",
    error: "send not authorized: nothing was opened, typed or sent; tell the user the target, the prompt summary and the quota cost, then re-run this stage with inputs.sendConfirmed === true only after the user explicitly confirms",
    target: WORKBENCH_URL,
    promptSummary: PROMPT.slice(0, 200),
    promptLength: PROMPT.length,
    quotaNote: "one image generation from the signed-in Google account's subscription quota",
    browser: BROWSER,
  };
}
const GEN_ID = Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
const RESP_SEL = 'message-content, [data-message-author-role="model"], [class*="model-response"], [class*="response-container"], [class*="generated"]';
// Every browser call of this run carries the same browser binding, so interleaved Chrome/Edge runs cannot cross-route.
const mb = (n) => (args) => tools["mcp__mcode-browser__" + n]({ ...(args || {}), browser: BROWSER });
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
// Ownership probe, asked WITHOUT creating: a group this run creates itself comes with one about:blank tab that belongs to
// this run, while a group that already existed may hold another task's or the user's blank tab. tab_open reuses the first
// unreserved blank tab in the group AND navigates it inside the same call, so ownership has to be settled before it runs.
const gsProbe = await mb("group_status")({ task: GROUP_TASK, autoCreate: false });
if (!gsProbe || gsProbe.isError) {
  const msg = String((gsProbe && (gsProbe.output || (gsProbe.error && gsProbe.error.message))) || "group_status failed");
  return { ok: false, stage: "group", error: "group_status failed", detail: msg.slice(0, 400), needsHuman: /NEEDS_HUMAN|need_human|human handoff/i.test(msg), browser: BROWSER };
}
// No-group state is only the tool protocol's own first line ("No MiniMax Code group for this task yet. ..."); never scan
// the whole output, where a tab / page title or another group's name could contain the same words. A real group header
// ("Your MiniMax Code tab group ... groupId N") always wins.
const gsProbeLines = String(gsProbe.output || "").split("\n");
const gsProbeFirst = (gsProbeLines.map((l) => l.trim()).find((l) => l) || "");
const probeHasGroupHeader = gsProbeLines.some((l) => /^Your MiniMax Code tab group\b/.test(l.trim()) && /groupId\s+\d+/.test(l));
const noGroupYet = !probeHasGroupHeader && /^No MiniMax Code group for this task yet\./.test(gsProbeFirst);
// An explicit tabId can only be a member of an EXISTING group. With no group at all there is nothing to validate it against,
// and creating one here would leave a stray blank tab that later blocks default runs — refuse without creating anything.
if (noGroupYet && EXPLICIT_TAB_ID) {
  return { ok: false, stage: "explicit_tab_not_in_group", error: "this session has no tab group yet, so the explicit inputs.tabId cannot be a member tab of it; nothing was created, navigated or sent — omit tabId to open a new tab, or re-run after the group exists", tabId: EXPLICIT_TAB_ID, browser: BROWSER };
}
const groupCreatedByThisRun = noGroupYet;
const gs = groupCreatedByThisRun ? await mb("group_status")({ task: GROUP_TASK, autoCreate: true }) : gsProbe;
if (!gs || gs.isError) {
  const msg = String((gs && (gs.output || (gs.error && gs.error.message))) || "group_status failed");
  return { ok: false, stage: "group", error: "group_status failed", detail: msg.slice(0, 400), needsHuman: /NEEDS_HUMAN|need_human|human handoff/i.test(msg), browser: BROWSER };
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
    const h = tl ? null : (/tab group/i.test(ln) ? ln.match(/groupId\s+(\d+)/) : null);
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
      if (url === null || url === "" || /^about:blank$/i.test(url)) cur.unownedTabIds.push(id);
      continue;
    }
    cur = null;
  }
}
const gmFallback = gsText.match(/groupId[":\s]+(\d+)/);
const groupId = gsBlocks.length ? gsBlocks[0].groupId : (gmFallback ? Number(gmFallback[1]) : undefined);
// After asking for autoCreate:true the reply must be a single freshly created group holding exactly one about:blank tab
// (the tab this run owns and that tab_open will reuse). Never skip the ownership check on the strength of the first
// text match alone: anything else means ownership is unclear, so stop before creating, navigating or typing anything.
if (groupCreatedByThisRun && (gsBlocks.length !== 1 || gsBlocks[0].tabIds.length !== 1 || gsBlocks[0].unownedTabIds.length !== 1)) {
  return { ok: false, stage: "group_create_unverified", error: "group_status(autoCreate:true) did not return one freshly created group with exactly one about:blank tab, so ownership is unclear; nothing was opened, navigated, typed or sent — re-run or pass an explicit inputs.tabId you have confirmed", groupId, tabIds: gsBlocks.length ? gsBlocks[0].tabIds : [], browser: BROWSER };
}
const preExistingTabIds = groupCreatedByThisRun ? [] : gsBlocks.reduce((acc, b) => acc.concat(b.tabIds), []);
// Only reuse caller-explicit tabId; never infer ownership from Gemini URLs, and never accept a tab outside this session's own group block
let tabId = EXPLICIT_TAB_ID;
if (tabId) {
  if (gsBlocks.length !== 1 || !gsBlocks[0].tabIds.includes(tabId)) return { ok: false, stage: "explicit_tab_not_in_group", error: "inputs.tabId is not a member tab of this session's own group block (group_status parsed " + gsBlocks.length + " group block(s)); refusing to navigate", tabId, browser: BROWSER };
  const g = await mb("goto")({ tabId, url: WORKBENCH_URL });
  if (!g || g.isError) return { ok: false, stage: "reuse_goto", error: "failed to navigate explicit inputs.tabId to Gemini workbench", detail: String((g && (g.output || (g.error && g.error.message))) || "").slice(0, 300), tabId, browser: BROWSER };
} else {
  // Settle ownership BEFORE tab_open: it reuses the first unreserved blank tab in the group and navigates it in the same call,
  // so once it has run the tab is already gone. Stop here, with nothing opened or navigated, whenever ownership is unclear.
  const unownedTabIds = groupCreatedByThisRun ? [] : (gsBlocks.length ? gsBlocks[0].unownedTabIds : null);
  if (unownedTabIds === null || unownedTabIds.length) {
    return { ok: false, stage: "open_blank_tab_in_group", error: unownedTabIds === null
      ? "group_status did not yield a parsable group block, so this run cannot tell which tab tab_open might reuse; nothing was opened, navigated, typed or sent — re-run, or pass an explicit inputs.tabId you have confirmed"
      : "this session's tab group already holds a blank tab (or a tab whose URL could not be read), so tab_open could hand that tab back and navigate it instead of creating a new one; nothing was opened, navigated, typed or sent — close that tab, or confirm it is free and pass it as inputs.tabId, then re-run",
      tabIds: unownedTabIds || [], groupId, browser: BROWSER };
  }
  const opened = await mb("tab_open")({ url: WORKBENCH_URL, task: GROUP_TASK });
  const m = (String((opened && opened.output) || "") + " " + JSON.stringify((opened && opened.data) || {})).match(/tabId[":\s]+(\d+)/);
  tabId = opened && !opened.isError && m ? Number(m[1]) : null;
  if (!tabId) return { ok: false, stage: "open", error: "tab_open returned no usable tabId", detail: String((opened && (opened.output || (opened.error && opened.error.message))) || "").slice(0, 300), browser: BROWSER };
  // Last-resort guard for a blank tab that appeared after the group_status snapshot: tab_open has already navigated it.
  if (preExistingTabIds.includes(tabId)) {
    return { ok: false, stage: "open_reused_tab", error: "tab_open handed back a tabId that was already listed in this group before the call; tab_open has already navigated that tab to the workbench address, but nothing was typed or sent — confirm the tab is free before passing it as inputs.tabId", tabId, groupId, browser: BROWSER };
  }
}
const sleepInPage = async (ms) => { await mb("evaluate")({ tabId, expression: `new Promise(r => setTimeout(() => r(true), ${ms}))`, maxChars: 50 }); };
await sleepInPage(1500);
// Strict prompt editor: only the Gemini prompt box (aria-label 为 Gemini 输入提示 / Enter a prompt for Gemini). Never fall back to an arbitrary text box.
const PICK_EDITOR_JS = "(() => { const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }; const all = [...document.querySelectorAll('[contenteditable=\"true\"],[role=\"textbox\"]')].filter(vis); const aria = (e) => (e.getAttribute ? (e.getAttribute('aria-label') || '') : ''); return all.find(e => /为 Gemini 输入提示|Enter a prompt for Gemini/i.test(aria(e))) || null; })()";
// Single prompt read-back definition, re-executed (never cached) inside the write, prepare, send and recheck expressions.
const READ_PROMPT_EXPR = `(() => {
  const norm = (s) => String(s == null ? '' : s).replace(/[\\u200b\\u200c\\ufeff]/g, '').replace(/\\u00a0/g, ' ').replace(/\\r\\n/g, '\\n').replace(/\\n+/g, '\\n').trim();
  const el = ${PICK_EDITOR_JS};
  const raw = el ? (el.tagName === 'TEXTAREA' ? el.value : (el.innerText !== undefined && el.innerText !== null ? el.innerText : (el.textContent || ''))) : '';
  return { ok: !!el && norm(raw) === norm(${JSON.stringify(PROMPT)}), found: !!el, actualLen: norm(raw).length, expectedLen: norm(${JSON.stringify(PROMPT)}).length };
})()`;
// Origin check + editor selection + text write + read-back inside ONE page expression, so a navigation between check and write cannot leak the prompt.
const WRITE_PROMPT_EXPR = `(() => {
  if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin', origin: location.origin };
  const el = ${PICK_EDITOR_JS};
  if (!el) return { ok: false, code: 'editor_missing', origin: location.origin };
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
const saveBaseline = async () => {
  try {
    const r = await mb("evaluate")({
      tabId, maxChars: 1000,
      expression: `(() => { const imgs = [...document.querySelectorAll('img')]; const respSel = ${JSON.stringify(RESP_SEL)}; window.__geminiBaseResponses = new Set([...document.querySelectorAll(respSel)]); window.__geminiBaseSrcs = new Set(imgs.map(i => i.src)); window.__geminiBaseImgs = new Set(imgs); window.__geminiCoverPng = null; window.__geminiCoverGenId = null; window.__geminiGenId = ${JSON.stringify(GEN_ID)}; return { ok: window.__geminiBaseSrcs instanceof Set && window.__geminiBaseResponses instanceof Set && window.__geminiGenId === ${JSON.stringify(GEN_ID)}, count: window.__geminiBaseSrcs.size, responses: window.__geminiBaseResponses.size, genId: window.__geminiGenId }; })()`,
    });
    const v = unwrap(r);
    return !!(r && !r.isError && v && v.ok === true && v.genId === GEN_ID && typeof v.responses === "number");
  } catch (e) {
    return false;
  }
};
const wr = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: WRITE_PROMPT_EXPR }));
if (!wr || typeof wr !== "object" || wr.err || wr.ok !== true) {
  if (wr && wr.code === "origin") return { ok: false, stage: "origin", error: "tab is not on https://gemini.google.com before prompt input", origin: wr.origin, tabId, browser: BROWSER };
  if (wr && wr.code === "editor_missing") return { ok: false, stage: "editor_missing", error: "the Gemini prompt box (aria-label 为 Gemini 输入提示 / Enter a prompt for Gemini) was not found; refusing to write into an arbitrary text box", origin: wr.origin, tabId, browser: BROWSER };
  const baselineReady = await saveBaseline();
  const baseMsg = (wr && wr.err) ? "prompt write expression failed (nothing was sent)" : "prompt input read-back mismatch after in-page write; refusing to click send";
  return { ok: false, stage: "type", baselineReady, error: baselineReady ? baseMsg + " (stage-2 baseline pre-saved and verified; after manual send run stage 2 then stage 3 with genId)" : baseMsg + " (stage-2 baseline pre-save FAILED; do not assume stage 2 can run yet — check page/connection and existing images first)", genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: (wr && typeof wr === "object") ? { code: wr.code || null, wrote: !!wr.wrote, toolError: !!wr.err } : null };
}
// Prepare: save the pre-send baseline + genId, pick the aspect ratio, re-read the prompt. No send happens here.
const PREPARE_EXPR = `(async () => {
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin', origin: location.origin };
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const want = ${JSON.stringify(ASPECT)};
  const imgs = [...document.querySelectorAll('img')];
  // Baseline the response containers too: an image that a LATER turn inserts into an OLDER model reply (lazy loading)
  // must never count as this run's result, so Stage 2 only accepts images inside a model-response container that did not
  // exist when this baseline was saved (a container the page rebuilds is a new node; its already-loaded old images are
  // still excluded by the source baseline below).
const respSel = ${JSON.stringify(RESP_SEL)};
  window.__geminiBaseResponses = new Set([...document.querySelectorAll(respSel)]);
  window.__preSetupSrcs = new Set(imgs.map(i => i.src));
  window.__geminiBaseSrcs = new Set(imgs.map(i => i.src));
  window.__geminiBaseImgs = new Set(imgs);
  window.__geminiCoverPng = null;
  window.__geminiCoverGenId = null;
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
  const rp = (${READ_PROMPT_EXPR});
  return { ok: true, ratioOk, promptReady: rp.ok === true, origin: location.origin, genId: window.__geminiGenId };
})()`;
const prep = unwrap(await mb("evaluate")({ tabId, maxChars: 1500, expression: PREPARE_EXPR }));
if (!prep || typeof prep !== "object" || prep.err || prep.ok !== true) {
  if (prep && prep.code === "origin") return { ok: false, stage: "origin", error: "tab left https://gemini.google.com before the prompt was prepared", origin: prep.origin, tabId, browser: BROWSER };
  return { ok: false, stage: "prepare_unknown", error: "the prepare expression failed or returned an unparsable result; nothing was sent and the stage-2 baseline may not be saved", detail: String((prep && (prep.err || prep.code)) || "unexpected prepare result").slice(0, 300), genId: GEN_ID, tabId, groupId, browser: BROWSER };
}
if (prep.promptReady !== true) {
  return { ok: false, stage: "type", baselineReady: true, promptReady: false, error: "prompt read-back failed right before sending (the editor content changed); the send button was NOT clicked", genId: GEN_ID, tabId, groupId, browser: BROWSER };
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
  const rp = (${READ_PROMPT_EXPR});
  const generating = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
  const pre = window.__preSetupSrcs;
  const baseImgs = window.__geminiBaseImgs instanceof Set ? window.__geminiBaseImgs : null;
  const newSincePre = pre ? [...document.querySelectorAll('img')].filter(i => i.src && !pre.has(i.src) && !(baseImgs && baseImgs.has(i)) && !/预览图|preview/i.test(i.alt || '')).length : -1;
  const promptOk = rp.ok === true;
  const healthy = promptOk && !generating && newSincePre === 0;
  return { ok: true, healthy, promptOk, generating, newSincePre, origin: location.origin };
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
  const baseImgs = window.__geminiBaseImgs instanceof Set ? window.__geminiBaseImgs : null;
  const baseSrcs = window.__geminiBaseSrcs instanceof Set ? window.__geminiBaseSrcs : null;
  const baseResp = window.__geminiBaseResponses instanceof Set ? window.__geminiBaseResponses : null;
  const replyAncestors = (el) => { const out = []; let n = el && el.parentElement ? el.parentElement : null; while (n) { if (typeof n.matches === 'function') { try { if (n.matches(respSel)) out.push(n); } catch (e) {} } n = n.parentElement || null; } return out; };
  const newReplyImage = () => [...document.querySelectorAll('img')].some(i => {
    if (!i || !i.isConnected || !i.src) return false;
    if ((i.naturalWidth || 0) < 100) return false;
    if (/预览图|preview/i.test(i.alt || '')) return false;
    if (baseSrcs && baseSrcs.has(i.src)) return false;
    if (baseImgs && baseImgs.has(i)) return false;
    const anc = replyAncestors(i);
    if (!anc.length) return false;
    if (!baseResp) return false;
    if (anc.some(n => baseResp.has(n))) return false;
    return true;
  });
  const check = () => {
    const rp = (${READ_PROMPT_EXPR});
  const generating = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
    const newReply = newReplyImage();
    return { landed: (rp.found && !rp.ok) || generating || newReply, promptStillThere: rp.ok === true, generating, newReply };
  };
  const deadline = Date.now() + 8000;
  let cur = check();
  while (!cur.landed && Date.now() < deadline) { await sleep(300); if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin }; const g = window.__geminiGenId; if (g !== ${JSON.stringify(GEN_ID)}) return { ok: false, code: 'genid', genId: g || null }; cur = check(); }
  if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin };
  const gf = window.__geminiGenId;
  if (gf !== ${JSON.stringify(GEN_ID)}) return { ok: false, code: 'genid', genId: gf || null };
  return { ok: true, landed: cur.landed, promptStillThere: cur.promptStillThere, generating: cur.generating, newReply: cur.newReply, origin: location.origin };
})()`;
const SEND_EXPR = `(async () => {
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const onGemini = () => location.protocol === 'https:' && location.hostname === 'gemini.google.com';
  if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin };
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const findBtn = (pred) => [...document.querySelectorAll('button, [role=button]')].find(b => vis(b) && pred(b));
  const findSend = () => findBtn(b => { const a = ((b.getAttribute('aria-label') || '').trim() || (b.innerText || '').trim()); if (/反馈|feedback/i.test(a)) return false; return a === '发送' || a === '发送消息' || /^Send(\\s+message\\b|$)/i.test(a); });
  let sendBtn = findSend();
  for (let i = 0; i < 20 && (!sendBtn || sendBtn.disabled || sendBtn.getAttribute('aria-disabled') === 'true'); i++) { await sleep(200); sendBtn = findSend(); }
  // Re-check origin and re-read the prompt AFTER the wait loop, immediately before the click.
  if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin };
  const g = window.__geminiGenId;
  if (g !== ${JSON.stringify(GEN_ID)}) return { ok: false, code: 'genid', genId: g || null };
  const rp = (${READ_PROMPT_EXPR});
  const clickable = !!(sendBtn && !sendBtn.disabled && sendBtn.getAttribute('aria-disabled') !== 'true');
  if (!clickable || rp.ok !== true) return { ok: true, sent: false, promptReady: rp.ok === true, clickable, origin: location.origin };
  sendBtn.click();
  return { ok: true, sent: true, promptReady: true, origin: location.origin };
})()`;
const snd = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: SEND_EXPR }));
// Receipt validation: an explicit origin refusal is safe to report as "not sent". Anything else must be a COMPLETE receipt
// (ok === true with a boolean sent); an empty object, a missing or non-boolean sent, or an unparsable result says NOTHING
// about whether the click happened, so it is send_unknown and the fallback must NOT run (a second click could double-spend).
const sndIsObject = !!snd && typeof snd === "object" && !Array.isArray(snd);
if (!sndIsObject || snd.err) {
  return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the send expression failed or returned an unparsable result: it is unknown whether the send button was clicked; the pre-send baseline and genId are preserved and nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: String((snd && snd.err) || "unexpected send result").slice(0, 300) };
}
if (snd.code === "origin") return { ok: false, stage: "origin", error: "tab left https://gemini.google.com before sending; nothing was sent", origin: snd.origin, tabId, browser: BROWSER };
if (snd.code === "genid") return { ok: false, stage: "genid", error: "the page generation id changed before the send button was clicked: another run may own this page now; nothing was clicked and no fallback was run", genId: GEN_ID, actualGenId: snd.genId || null, baselineReady: true, tabId, groupId, browser: BROWSER };
if (snd.ok !== true || typeof snd.sent !== "boolean") {
  return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the send expression returned an incomplete receipt (ok or sent missing, or sent not boolean): it is unknown whether the send button was clicked; nothing was clicked again and the fallback was not run", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: JSON.stringify(snd).slice(0, 300) };
}
let submitted = false;
let fallbackClicked = false;
let fallbackBlocked = null;
let promptReady = snd.promptReady === true;
if (snd.sent === true) {
  // Direct in-page click: confirm the submission with the same bounded post-click check used by the snapshot fallback.
  const ver = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: SUBMIT_VERIFY_EXPR }));
  const verObj = !!ver && typeof ver === "object" && !Array.isArray(ver) ? ver : null;
  if (!verObj || verObj.err || verObj.ok !== true || typeof verObj.landed !== "boolean") {
    return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the send button was clicked in-page but the post-click check failed or returned an incomplete receipt: it is unknown whether the prompt went out; nothing was clicked again and the fallback was not run", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: JSON.stringify(verObj || ver).slice(0, 300) };
  }
  if (verObj.code === "origin") return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the tab left https://gemini.google.com right after the in-page click; treat the submission state as unknown and verify the page before doing anything else", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER };
  if (verObj.code === "genid") return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the page generation id changed right after the in-page click: another run may own this page now; nothing was clicked again; verify the page before doing anything else", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: String(verObj.genId || "") };
  if (verObj.landed !== true) return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the send button was clicked in-page but the page shows no sign that this prompt was sent (prompt still in the editor, not generating, no new image in a new reply): it is unknown whether the click landed; nothing was clicked again and the fallback was not run", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: JSON.stringify(verObj).slice(0, 300) };
  submitted = true;
}
if (!submitted) {
  // Explicit sent:false — the page expression ran and did not click. The fallback re-verifies origin, genId, prompt,
  // generation state and baseline AND clicks, all inside ONE page expression, so no navigation can slip in between.
  // Fallback = check (page expr) → snapshot ref → re-check (page expr) → click(ref) → verify (page expr). The pre-click check alone is never
  // trusted for a later ref: the click only counts if the post-click page shows this prompt actually went out.
  const chk = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: FALLBACK_CHECK_EXPR }));
  const chkObj = !!chk && typeof chk === "object" && !Array.isArray(chk) ? chk : null;
  if (!chkObj || chk.err) {
    return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-fallback check failed or returned an unparsable result; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: String((chk && chk.err) || "unexpected check result").slice(0, 300) };
  }
  if (chkObj.code === "origin") return { ok: false, stage: "origin", error: "tab left https://gemini.google.com before the fallback could click; nothing was sent", origin: chkObj.origin, tabId, browser: BROWSER };
  if (chkObj.code === "genid") return { ok: false, stage: "genid", error: "the page generation id changed before the fallback could click: another run may own this page now; nothing was clicked", baselineReady: true, genId: GEN_ID, actualGenId: String(chkObj.genId || ""), tabId, groupId, browser: BROWSER };
  if (chkObj.ok !== true || typeof chkObj.healthy !== "boolean") {
    return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-fallback check returned an incomplete receipt; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: JSON.stringify(chkObj).slice(0, 300) };
  }
  promptReady = chkObj.promptOk === true;
  if (chkObj.healthy !== true) {
    fallbackBlocked = { promptOk: chkObj.promptOk === true, generating: chkObj.generating, newSincePre: chkObj.newSincePre, code: chkObj.code || "recheck_failed" };
  } else {
    const snap2 = await mb("snapshot")({ tabId, filter: "interactive", maxChars: 25000 });
    const s2 = String((snap2 && snap2.output) || "");
    const sendLine = s2.split("\n").find((l) => /\[(e\d+)\][^\n]*button[^\n]*"(?:发送消息|发送|Send(?:\s+message)?)"/i.test(l) && !/\bdisabled\b/.test(l) && !/反馈|feedback/i.test(l));
    const sendRef = sendLine ? (sendLine.match(/^\[(e\d+)\]/) || [])[1] : undefined;
    if (!sendRef) {
      fallbackBlocked = { promptOk: chkObj.promptOk === true, generating: chkObj.generating, newSincePre: chkObj.newSincePre, code: "no_send_button_in_snapshot" };
    } else {
      // Pre-click re-check: the snapshot took time, so origin, genId, prompt read-back and generation state are verified
      // once more right before the click; a navigation or a drift in that window is caught BEFORE anything is clicked
      // (the post-click verify still has the final say over whether the click counts).
      const chk2 = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: FALLBACK_CHECK_EXPR }));
      const chk2Obj = !!chk2 && typeof chk2 === "object" && !Array.isArray(chk2) ? chk2 : null;
      if (!chk2Obj || chk2Obj.err) {
        return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-click re-check failed or returned an unparsable result; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: JSON.stringify(chk2Obj || chk2).slice(0, 300) };
      }
      if (chk2Obj.code === "origin") return { ok: false, stage: "origin", error: "tab left https://gemini.google.com between the fallback check and the click; nothing was sent and nothing was clicked", origin: chk2Obj.origin, tabId, groupId, browser: BROWSER };
      if (chk2Obj.code === "genid") return { ok: false, stage: "genid", error: "the page generation id changed between the fallback check and the click: another run may own this page now; nothing was clicked", baselineReady: true, genId: GEN_ID, actualGenId: String(chk2Obj.genId || ""), tabId, groupId, browser: BROWSER };
      if (chk2Obj.ok !== true || typeof chk2Obj.healthy !== "boolean") {
        return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-click re-check returned an incomplete receipt; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: JSON.stringify(chk2Obj).slice(0, 300) };
      }
      promptReady = chk2Obj.promptOk === true;
      if (chk2Obj.healthy !== true) {
        fallbackBlocked = { promptOk: chk2Obj.promptOk === true, generating: chk2Obj.generating, newSincePre: chk2Obj.newSincePre, code: "pre_click_recheck_failed" };
      } else {
        const fc = await mb("click")({ tabId, ref: sendRef });
        if (!fc || fc.isError) {
          return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback click returned an error: it is unknown whether the click landed; nothing was clicked again and the pre-send baseline and genId are preserved", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: String((fc && (fc.output || (fc.error && fc.error.message))) || "").slice(0, 300) };
        }
        const ver = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: SUBMIT_VERIFY_EXPR }));
        const verObj = !!ver && typeof ver === "object" && !Array.isArray(ver) ? ver : null;
        if (!verObj || verObj.err || verObj.ok !== true || typeof verObj.landed !== "boolean") {
          return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback click was dispatched but the post-click check failed or returned an incomplete receipt: it is unknown whether the prompt went out; nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: JSON.stringify(verObj || ver).slice(0, 300) };
        }
        if (verObj.code === "origin") {
          return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the tab left https://gemini.google.com right after the fallback click; treat the submission state as unknown and verify the page before doing anything else", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER };
        }
        if (verObj.code === "genid") {
          return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the page generation id changed right after the fallback click: another run may own this page now; nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: String(verObj.genId || "") };
        }
        if (verObj.landed !== true) {
          return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback click was dispatched but the page shows no sign that this prompt was sent (prompt still in the editor, not generating, no new image): it is unknown whether the click landed; nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, groupId, browser: BROWSER, detail: JSON.stringify(verObj).slice(0, 300) };
        }
        fallbackClicked = true;
      }
    }
  }
}
submitted = submitted || fallbackClicked;
const ratioOk = !!prep.ratioOk;
return {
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
};
```

返回状态口径与处置：
- `ok` 只有在 `submitted && ratioOk` 时才为 `true`。
- **若返回 `ok: false` 且带 `stage`（`validate` / `group` / `open` / `open_blank_tab_in_group` / `open_reused_tab` / `reuse_goto` / `origin` / `editor_missing` / `type` / `prepare_unknown` / `genid` / `await_send_confirm` / `send_unknown` / `explicit_tab_not_in_group` / `group_create_unverified` / `fallback_blocked`）**：先看 stage 再决定动作。**`validate`** 在任何浏览器调用之前返回（`prompt` 缺失/非字符串、`aspectRatio` 不是 `宽:高` 格式、`browser` 不是 `"chrome"`／`"edge"`、显式 `tabId` 不是正整数，或 `workbenchUrl` 不是 `https://gemini.google.com` 同域地址或含空白字符），没有打开标签也没有发送，改正 `inputs` 后重跑即可。**`await_send_confirm`** 同样在**任何浏览器调用之前**返回：没有开标签、没有往页面写提示词、也没有发送。未授权运行因此**不做任何页面检查**——无法得知工作台是否可达、提示框是否存在、目标宽高比是否可选；若需要在请求确认前确认这些，请用只读方式（例如请用户自行打开页面）确认，**绝不要为了预检而带 `inputs.sendConfirmed: true` 试跑**。把目标站点、提示词摘要与「将消耗一次生图额度」告诉用户，**用户明确确认后**再带 `inputs.sendConfirmed: true` 当作一次普通首跑重跑本段（被拦下的那一轮什么都没留下，没有可续跑的 `tabId`）。**`group`** 会把浏览器工具自己的错误文本保留在 `detail` 里，并在工具要求人工接手（扩展未安装／未启用／未连接）时置 `needsHuman: true`——按该原因交接用户，不要盲目重试。**`open`** 表示 `tab_open` 没返回可用 tabId。**`open_blank_tab_in_group`** 表示该组早已存在且里面有空白标签（或 URL 读不出来的标签），或 `group_status` 没解析出任何分组块，因此 `tab_open` 可能把那个标签交回来并导航它：第 1 段在**调用 `tab_open` 之前**就停下了，没有开标签、没有导航、没有写提示词、也没有发送——关掉那个标签，或确认它空闲后显式传 `inputs.tabId`，再重跑。**`open_reused_tab`** 是快照之后才冒出空白标签时的兜底：此时 `tab_open` **已经**把该标签导航到工作台地址，但没有写提示词也没有发送，只有确认该标签空闲后才能显式传该 `tabId` 继续。**`reuse_goto`／`origin`／`explicit_tab_not_in_group`** 不要盲目重跑：保留显式 `tabId` 的重试只会再调一次 `group_status` + `goto`、**不会**新开标签；不传 `tabId` 的重试才会再开一个标签。若 `explicit_tab_not_in_group` 是因为 `group_status` 解析出多个分组块（只有别的组标题形似 `tab group … groupId N` 时才会出现），改为**不传 `tabId`** 重跑（新开一个标签），不要在同一个 id 上反复重试；`origin` 只回 `location.origin`，绝不回完整网址，因此查询参数与片段不会泄露回模型。**`editor_missing`** 表示没找到 Gemini 提示输入框、脚本拒绝写入任意文本框。**`type`** 表示页面内写入后读回不一致、或发送前复查发现内容被改动，**发送按钮未被点击**——该分支只可能出现在本轮已带 `inputs.sendConfirmed: true` 的运行里，即本次生成已获授权：`baselineReady: true` 时可手动补输正确提示词并发送，再跑第 2 段（传返回的 `tabId`）与第 3 段（传返回的 `genId`）；`baselineReady: false` 时不要假定第 2 段能跑。**任何进一步的新一轮生成仍需重新取得明确确认。****`prepare_unknown`** 表示准备表达式失败或结果无法解析：未发送，且第 2 段基线可能没存上。**`genid`** 表示发送或补点点击前页面生成标识已不是本轮 `genId`：页面可能已被另一轮接管，本轮未点击、也未进入补点——先核实标签归属，不要用返回的 `genId` 继续。**`group_create_unverified`** 表示本轮请求新建的标签组返回不符合「恰好 1 个组块且恰好 1 个 `about:blank` 标签」：归属不清，此时未打开、未导航、未写入也未发送——先用 `group_status` 查看或去掉 `tabId` 重跑。**`send_unknown`** 表示发送表达式失败、页面内直接点击的有界提交确认（8 秒内既无输入框清空、无生成状态、也无新回复内新图）未通过或快照兜底点击失败/结果无法解析，**点击是否生效未知**：发送前基线与 `genId` 已保留、**没有再点第二次**、也**不得声称未扣额度**——先核实页面（输入框是否清空、是否出现停止按钮、是否已有新图）再决定；若提示词确实已发出，就用这个 `genId` 续跑第 2 段；状态未知期间绝不重跑第 1 段。**`fallback_blocked`** 表示快照兜底拒绝点击（提示词已不在输入框、页面已在生成中、预置基线之后已出现新图，或基线无法核验）：本轮未点击任何发送，但要先核实页面是否已有生成在跑，绝不盲目重跑第 1 段。**`fallback_blocked` 与 `send_unknown` 之后，在确认页面上是哪一次生成之前，不要用返回的 `genId`／`baselineReady` 续跑第 2 段或第 3 段。**
- 若返回 `submitted: false` 且未带 `stage`（页面表达式已明确回报**没有点击**，快照兜底也没找到可用发送行）：本轮未点击任何发送；先 `snapshot` 核实提示词仍在输入框、页面没有正在跑的生成，再决定后续——**不要原样重跑第 1 段以免重复提交**。若返回里带 `promptReady: false`，按上面 `type` 分支处理。
- 若 `submitted: true` 但 `ratioOk: false`：提示词**已经发出**，不要重跑第 1 段（会重复扣生图额度）。用 `snapshot`/`locate` 手动在页面上补选目标宽高比（若图已按错误比例生成，先看图比例是否仍满足裁切安全带再决定是否重抽）。
- **多轮并行/交错运行与复用边界**：默认每轮第 1 段各自 `tab_open` 新建独立标签页，互不覆盖页面 `window` 基线（`tab_open` 会在同一次调用里把返回的标签导航掉，因此另一轮已经导航过的标签不是空白标签、不会被再次交回）；调用方需分别记录每轮的 `tabId`／`genId`／`groupId` **以及 `browser`**，并只传给对应轮次的第 2／3 段——每个阶段的所有浏览器调用都带本轮 `browser` 绑定，因此 Chrome 与 Edge 交错的两轮不会串到对方浏览器。只有显式传 `inputs.tabId` 复用标签时才会 `goto` 该页并清空其 `window` 基线与未取回的图——传 `tabId` 前必须确认该标签归属明确且上面没有正在跑的上一轮任务。第 2 段与第 3 段只接受本轮记录或用户明确指定的 `tabId`、**必须传本轮 `genId`**，并在读取前校验当前页面仍在 `https://gemini.google.com`。

## 第 2 段 `run_code`：等图并转 dataURL（幂等可续等；务必给 `run_code` 传 `timeout_ms: 360000`）

传入 `inputs: { tabId: 第1段返回的tabId, genId: 第1段返回的genId, browser: 本轮browser（缺省 "chrome"） }`。**`genId` 必传**：不传直接拒绝执行；每次轮询开始与写回画布前都会核对页面 `window.__geminiGenId` 与它一致，且**绝不用页面现读出的值顶替预期值**——因此同一标签页上另一轮生成的图不会被存成本轮结果。每次 `evaluate` 只轮询 18 秒（远低于 90s 工具超时），累计最多等约 280 秒。传入的 `tabId` 必须是本轮第 1 段返回记录（或局部改图记录）或用户明确指定的标签页 id，不凭 Gemini URL 从共享组里挑标签。返回 `pending: true` 时**原样再运行一次本段**即可继续等（`__geminiBaseSrcs` 与 `__geminiBaseImgs` 基线已在提交前保存，不会误拿旧图，也不会重复发提示词）。候选图必须同时满足：是基线之后新出现的、不是上传预览缩略图（`alt` 含 `预览图`／`preview`）、**长边**不小于 800 像素（因此 756×1344 竖版生成图可被取回）、不在输入区内、且位于**本轮提交前基线之后新出现**的模型回复容器内（基线记录了提交前的全部回复容器，因此延迟加载插进旧回复里的图绝不算；基线按容器元素记录，页面重建出来的回复容器会被视为新容器，但其中已加载过的旧图仍会被来源基线排除；会沿父链收集全部匹配的祖先：任一匹配祖先在基线内即拒（旧回复里新插入的 `generated` 包装层不算新回复），且图片还须有一个落在稳定回复选择器（`message-content, [data-message-author-role="model"], [class*="model-response"], [class*="response-container"]`，不含 `[class*="generated"]`）里的祖先，因为单独的 `generated` 包装层不是回复容器；图片自身 class 恰好匹配选择器时不会被当成自己的容器；仅带生成图 `alt` 只是信号，不足以单独成立）；若只有无法归属的大图，则继续等待并最终返回 `attribution: "unverified"`——按「需要人工核对」处理，绝不当成本轮结果。带 `transient: true` 的 `pending: true` 间隔几秒后重跑；连续 3 次则先 `snapshot`。`stage: "genid_mismatch"` 表示页面生成标识不是本轮的：停止并检查标签页，不要读取任何图。若报 `baseline __geminiBaseSrcs missing`（页面刷新/整页跳转导致基线丢失），不要继续等，先 `snapshot`：**只要提示词可能已经发出（含第 1 段报错后手动补输发出的），绝不要重跑第 1 段**（会重复发送扣费；应核实是否已出图并请用户确认）；只有在确认提示词从未发出**且用户已确认新一轮生成**时，才考虑重跑第 1 段。

```js
const tabId = inputs.tabId;
const GEN_ID = inputs.genId;
const BROWSER = inputs.browser || "chrome";
const MAX_WAIT_MS = inputs.maxWaitMs || 280000;
if (!tabId) return { ok: false, stage: "validate", error: "inputs.tabId is required" };
if (!GEN_ID || typeof GEN_ID !== "string") return { ok: false, stage: "validate", error: "inputs.genId is required (use the genId Stage 1 or the local-edit script returned for this run)" };
const mb = (n) => (args) => tools["mcp__mcode-browser__" + n]({ ...(args || {}), browser: BROWSER });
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
  last = unwrap(await mb("evaluate")({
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
      const inNewResponse = (el) => {
        const c = respChain(el);
        if (!c.length) return false;
        if (baseResponses && c.some((a) => baseResponses.has(a))) return false;
        const sr = stableOf(el);
        if (!sr) return false;
        return !(baseResponses && baseResponses.has(sr));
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
        if (cands.length) {
          const target = cands[cands.length - 1];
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
        unattributed = all.filter(i => isNew(i) && !/预览图|preview/i.test(i.alt || '') && bigEnough(i)).length;
        await sleep(1000);
      }
      // Re-check attribution before reading diagnostics: never return page text, only fixed codes/states.
      if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, fatal: true, code: 'origin', origin: location.origin, error: "tab left https://gemini.google.com before the wait timed out; refusing to read a non-Gemini page" };
      if (window.__geminiGenId !== EXPECTED) return { ok: false, fatal: true, code: 'genid', expected: EXPECTED, actual: window.__geminiGenId || null, error: "the page generation id changed before the wait timed out; refusing to read another run's image" };
      const stillRunning = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
      return { ok: false, timedOut: true, code: 'timeout', stillRunning, attribution: unattributed ? 'unverified' : 'none' };
    })()`,
  }));
  if (last && typeof last === "object" && last.ok) return { ok: true, w: last.w, h: last.h, len: last.len, genId: last.genId, attribution: last.attribution, waitedMs: Date.now() - t0, tabId, browser: BROWSER };
  if (last && typeof last === "object" && last.fatal) {
    return { ok: false, stage: last.code === 'genid' ? 'genid_mismatch' : (last.code === 'origin' ? 'origin' : 'baseline'), error: last.error, expectedGenId: last.expected, actualGenId: last.actual, origin: last.origin, tabId, browser: BROWSER };
  }
  if (!last || typeof last !== "object" || last.err) {
    return { ok: false, pending: true, transient: true, error: (last && last.err) || "unexpected evaluate result", waitedMs: Date.now() - t0, tabId, browser: BROWSER };
  }
}
return { ok: false, pending: true, code: "timeout", stillRunning: !!(last && last.stillRunning), attribution: (last && last.attribution) || "none", waitedMs: Date.now() - t0, tabId, browser: BROWSER };
```

若 `stillRunning: false` 且连续两次返回都没有新图（结果只带固定 `code: "timeout"` 与固定 `attribution`，不回传页面文本）：先 `snapshot` 判断是审核拒图还是页面异常。**任何新一轮生成都必须先取得用户明确确认**（说明目标站点、新提示词与额外额度消耗），不要自行重跑第 1 段。

## 第 3 段 `run_code`：循环取回分片 → 解码落盘并裁剪

建议给 `run_code` 传 `timeout_ms: 360000`（2K/4K 大图 PNG 分片可能有几百片，默认 120 秒超时偏紧）。传入 `inputs: { tabId: 上面同一个tabId, outDir: 目标图片目录绝对路径, mode: "wechat", scriptPath: cover_tools.py 的绝对路径, genId: 第1段或第2段返回的genId, browser: 本轮browser（缺省 "chrome"） }`（`scriptPath` 从本 `SKILL.md` 所在目录拼出；`mode` 缺省 `"wechat"` 生成 `cover.png`、`cover.jpg`、`cover_900x383.jpg`；普通配图传 `"raw"` 只落 `cover.png`，可用 `prefix` 改文件名前缀——支持以连字符开头的 `prefix`（如 `"-poster"`）；**只有显式传 `overwrite: true` 才会覆盖已有输出**，默认遇到同名会让整组输出改用 `-N` 后缀，**实际路径以返回的 `result.files` 为准**，后续插图流程必须用这些实际路径）。**`genId` 必传**，读取元数据时校验一次、每读一片再校验一次，因此属于另一轮的图绝不会被落盘。工具失败一律返回 `ok: false` 并带上失败偏移与原因，**不再抛未捕获异常**；任何校验失败都不写盘。代码原样运行：

第 3 段是跨平台的：它把一个短命的包装脚本 `.__gemini_cover_run_<id>.py`、一份 JSON 配置与一个小状态文件写进工作区根目录，包装脚本用 `subprocess` 以 **argv 数组**调用 `cover_tools.py`，因此完全不经过 shell 引号、任何值都不会被 shell 展开或执行。它需要 Python 3 + Pillow，以及可写的工作区根目录；先试 `python3`，只要 `--init` 失败（起不来、没装 Pillow 等）就自动回退 `python`。**对包装脚本与子进程会 import 的模块，工作区不参与模块查找**：包装脚本只用内置的 `sys` 模块，就把自己所在目录（`sys.path[0]`）、`sys.path` 里的空项／相对项、以及**按 inode 判定为同一目录的其它项**（例如 `PYTHONPATH=<工作区根>`，经符号链接解析到该目录、或在大小写不敏感文件系统上仅大小写不同的等价路径同样剔除）全部剔除，子进程则拿到一份已剔除工作区根目录的 `PYTHONPATH`，因此工作区里的 `json.py`、`PIL.py` 之类同名模块不可能遮蔽标准库或 Pillow（**故意不用 `python3 -I`**：它会连用户 site-packages 一起禁用，而本机 Pillow 可能就装在那里）。**不覆盖**解释器启动阶段、在我们的代码运行之前就由 `site` 导入的文件——当 `PYTHONPATH` 显式包含工作区根时，工作区里的 `sitecustomize.py`／`usercustomize.py` 仍会被执行。**同样不覆盖**：`PYTHONPATH` 指向**工作区的子目录**或**工作区内的 zip 文件**——那里的同名模块仍会被导入；包装脚本只按 inode 剔除「就是工作区根本身」的项，扩展到后代目录会误剔装在工作区子目录里的第三方依赖。base64 数据写进 `tempfile.mkdtemp()` 建的 **0700 私有目录**，不再用可预测的共享文件名；该目录在工作区之外，因此在 restrictive 权限模式下，往里写的那次 `tools.write` 可能需要你批准——被拒时本段返回 `write temp b64 failed`，批准后用同一 inputs 重跑即可；`--init` 若没能记录该目录会立即把它删掉（删不掉时输出 `residual` 行并以 `cleanupFailed: true` 上浮）；**所有早退路径**（临时文件写入失败、配置写入失败、包装脚本起不来）都会调用包装脚本的 `--cleanup` 模式，删除该私有目录、状态文件、配置与包装脚本自身。清理只信能核验的句柄：包装脚本只删「系统临时目录的直接子目录、带 `gemini_cover_` 前缀、且持有 `--init` 写入的 `.owner.json` 标记（token 与状态文件一致）」的目录；状态文件被替换、无法解析或不完整（缺 `tmpDir`）时 `--cleanup` 以 6 退出并输出 `residual` 提示、绝不删除任何无法核验的目录（状态文件、配置与包装脚本仍会移除；连目录都定位不到时提示会写明去系统临时目录下找 `gemini_cover_*`），本段随后返回 `cleanupFailed: true` 与该提示（按提示手动删除残留目录即可）。包装脚本以 `0600` 创建状态文件与 owner 标记（不依赖 umask），并在 `--run` 开始时把配置与包装脚本自身也收紧为 `0600`（文件系统支持时生效；目前只有 macOS 实测过），共享机器上的其它用户因此读不到 owner token。**同样不覆盖**：能改写本轮工作区 state 文件的攻击者（同一用户，或本就拥有该写权限的人）可以把句柄指向同一临时目录下他轮的 `gemini_cover_*` 目录——上面三项校验不区分轮次，那个目录会被删除。`--run` 自己清理时输出的 `residual` 行同样以 `cleanupFailed: true` 上浮。清理会用每一个能启动包装脚本的解释器依次尝试，因此没装 Pillow 的 `python3` 回退到 `python` 后同样能清理干净。**仍可能残留的情况**：`tools.bash` 调用本身抛异常、整个 `run_code` 被超时杀掉，或 `--run` 已输出 `residual` 行但在删除自身文件之前被强杀（此时没有任何代码能跑清理）——工作区根目录可能残留包装脚本、配置与状态文件，系统临时目录里可能残留含 base64 的私有目录，手动删除后重跑即可。`--run` 读不到配置（JSON 损坏或缺键）已不再属于这种情况：它会在自己的 `finally` 里清理干净并以 5 退出；`--run` 非零退出**且没有**输出 `residual` 行时 JS 才会再调一次 `--cleanup`（已输出的 residual 是最终结论、原样上浮，且此时包装脚本已自删，不再补调）。由于全程不依赖任何 shell 语法，它不绑定特定 shell，设计上在 macOS / Linux / Windows 上行为一致；目前只有 macOS 做过端到端实测。**中途失败可能留下半组输出**：若三张图中某一张写入失败（磁盘满／权限变化），已写成功的文件会留在盘上，下一轮在同目录就会整组改用 `-N` 后缀——删掉这批不完整文件后重跑即可。第 3 段不发送任何内容、不扣生图额度，因此第 3 段任何 `ok: false`（包装脚本／配置／临时文件写入失败、拿不到临时路径、`genId` 不符、非 Gemini 来源、分片读取失败）修好原因后用同一 inputs 重跑即可。

```js
const tabId = inputs.tabId;
const outDir = inputs.outDir;
const mode = inputs.mode || "wechat";
const prefix = inputs.prefix === undefined ? "cover" : inputs.prefix;
if (typeof prefix !== "string" || !prefix) return { ok: false, error: 'inputs.prefix must be a non-empty string when provided (omit it to use the default cover)' };
const scriptPath = inputs.scriptPath;
const GEN_ID = inputs.genId;
const BROWSER = inputs.browser || "chrome";
if (!tabId || !outDir) return { ok: false, error: "inputs.tabId and inputs.outDir are required" };
if (!scriptPath) return { ok: false, error: "inputs.scriptPath is required" };
if (!GEN_ID || typeof GEN_ID !== "string") return { ok: false, error: "inputs.genId is required (use the genId Stage 1 or the local-edit script returned for this run)" };
const mb = (n) => (args) => tools["mcp__mcode-browser__" + n]({ ...(args || {}), browser: BROWSER });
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
const metaRaw = unwrap(await mb("evaluate")({ tabId, expression: "JSON.stringify({ hostOk: location.protocol === 'https:' && location.hostname === 'gemini.google.com', origin: location.origin, len: (window.__geminiCoverPng || '').length, genId: window.__geminiCoverGenId || null })", maxChars: 500 }));
if (metaRaw && metaRaw.__toolError) return { ok: false, error: "reading page metadata failed", reason: String(metaRaw.reason).slice(0, 300), tabId, browser: BROWSER };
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
  const chunkRaw = unwrap(await mb("evaluate")({ tabId, expression: `JSON.stringify({ s: window.__geminiCoverPng.slice(${off}, ${off + STEP}), g: window.__geminiCoverGenId || null })`, maxChars: 60000 }));
  if (chunkRaw && chunkRaw.__toolError) return { ok: false, error: "reading an image slice failed", offset: off, reason: String(chunkRaw.reason).slice(0, 300), tabId, browser: BROWSER };
  const chunkObj = typeof chunkRaw === "string" ? (() => { try { return JSON.parse(chunkRaw); } catch (e) { return null; } })() : chunkRaw;
  if (!chunkObj || typeof chunkObj.s !== "string") return { ok: false, error: "image slice result was not parsable", offset: off, tabId, browser: BROWSER };
  if (chunkObj.g !== GEN_ID) return { ok: false, error: "genId changed while reading slices", offset: off, expectedGenId: GEN_ID, actualGenId: chunkObj.g, tabId, browser: BROWSER };
  const s = chunkObj.s;
  if (s.length !== Math.min(STEP, total - off)) {
    return { ok: false, error: `chunk length mismatch at ${off}`, offset: off, got: s.length, expected: Math.min(STEP, total - off), tabId, browser: BROWSER };
  }
  parts.push(s);
}
const full = parts.join("");
if (full.length !== total || !full.startsWith("data:image")) return { ok: false, error: "assembled dataURL invalid", length: full.length, expected: total, tabId, browser: BROWSER };
// Cross-platform decode: no /tmp, no shell quoting, no rm, no python3-only assumption (falls back to python).
// A tiny runner is written to a relative path in the workspace root; every path and option travels through a JSON config,
// and the runner calls cover_tools.py with an argv array via subprocess, so no shell ever sees the values.
const RUN_ID = Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
const RUNNER_REL = ".__gemini_cover_run_" + RUN_ID + ".py";
const CFG_REL = ".__gemini_cover_run_" + RUN_ID + ".json";
const STATE_REL = ".__gemini_cover_run_" + RUN_ID + ".state.json";
const RUNNER_SRC = [
  "import sys",
  "# Isolate from the workspace before importing anything that a workspace file could shadow.",
  "# sys.modules['os'] is the interpreter's own stdlib os (imported by site at start-up), so using it here",
  "# cannot be redirected by a workspace os.py. Drop the script directory (sys.path[0]), every empty or",
  "# relative entry, and any other entry that is the same directory by inode (realpath for symlinks,",
  "# samefile for case variants), for example PYTHONPATH=<workspace root>. A workspace sitecustomize.py /",
  "# usercustomize.py is imported by the interpreter before this code runs and is therefore out of scope.",
  "_os = sys.modules.get('os')",
  "_here = None",
  "try:",
  "    if _os is not None:",
  "        _here = _os.path.realpath(_os.path.dirname(_os.path.abspath(__file__)))",
  "except Exception:",
  "    _here = None",
  "def _drop(p):",
  "    if p in ('', '.'):",
  "        return True",
  "    if _here is not None:",
  "        try:",
  "            if _os.path.realpath(p) == _here:",
  "                return True",
  "        except Exception:",
  "            pass",
  "        try:",
  "            if _os.path.samefile(p, _here):",
  "                return True",
  "        except Exception:",
  "            pass",
  "    elif sys.path and p == sys.path[0]:",
  "        return True",
  "    return False",
  "sys.path[:] = [p for p in sys.path if not _drop(p)]",
  "import json, os, secrets, shutil, subprocess, tempfile",
  "",
  "def _clean_path_entries(value, here):",
  "    out = []",
  "    for p in (value or '').split(os.pathsep):",
  "        if not p or p == '.':",
  "            continue",
  "        try:",
  "            if os.path.realpath(p) == os.path.realpath(here):",
  "                continue",
  "        except Exception:",
  "            pass",
  "        try:",
  "            if os.path.samefile(p, here):",
  "                continue",
  "        except Exception:",
  "            pass",
  "        out.append(p)",
  "    return os.pathsep.join(out)",
  "",
  "def main():",
  "    here = os.path.dirname(os.path.abspath(__file__))",
  "    cfg_path = os.path.join(here, " + JSON.stringify(CFG_REL) + ")",
  "    state_path = os.path.join(here, " + JSON.stringify(STATE_REL) + ")",
  "    mode = sys.argv[1] if len(sys.argv) > 1 else ''",
  "    def _trusted_rmtree(handle):",
  "        # Never rmtree a path that merely came from a workspace-writable JSON file. A directory is ours only if it is a",
  "        # direct child of the system temp dir, carries our prefix, and holds an owner marker whose token matches the",
  "        # handle. Anything else is reported and left alone.",
  "        try:",
  "            d = handle.get('tmpDir')",
  "            tok = handle.get('token')",
  "            if not d:",
  "                return None",
  "            if not tok:",
  "                return 'owner token missing in the state file, so the private directory cannot be verified: ' + str(d)",
  "            d = os.path.realpath(d)",
  "            parent = os.path.realpath(tempfile.gettempdir())",
  "            if os.path.dirname(d) != parent or not os.path.basename(d).startswith('gemini_cover_'):",
  "                return 'not a private temp dir: ' + d",
  "            if not os.path.isdir(d):",
  "                return None",
  "            marker = os.path.join(d, '.owner.json')",
  "            if not os.path.isfile(marker):",
  "                return 'owner marker missing: ' + d",
  "            with open(marker, encoding='utf-8') as f:",
  "                own = json.load(f)",
  "            if own.get('token') != tok:",
  "                return 'owner token mismatch: ' + d",
  "            try:",
  "                shutil.rmtree(d)",
  "            except Exception as e:",
  "                return 'cleanup failed for ' + d + ': ' + str(e)",
  "            if os.path.exists(d):",
  "                return 'cleanup incomplete, directory still exists: ' + d",
  "            return None",
  "        except Exception as e:",
  "            return 'cleanup error: ' + str(e)",
  "    if mode == '--init':",
  "        try:",
  "            import PIL  # noqa: F401",
  "        except Exception as e:",
  "            sys.stderr.write('Pillow is required by this runner: ' + str(e) + '\\n')",
  "            return 3",
  "        d = None",
  "        try:",
  "            d = tempfile.mkdtemp(prefix='gemini_cover_')",
  "            tok = secrets.token_hex(16)",
  "            # Workspace-writable files are created 0600 (never umask-dependent): the state file carries the owner token.",
  "            fd = os.open(os.path.join(d, '.owner.json'), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)",
  "            with os.fdopen(fd, 'w', encoding='utf-8') as f:",
  "                json.dump({'token': tok, 'pid': os.getpid()}, f)",
  "            path = os.path.join(d, 'cover_b64.txt')",
  "            fd = os.open(state_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)",
  "            with os.fdopen(fd, 'w', encoding='utf-8') as f:",
  "                json.dump({'tmpB64': path, 'tmpDir': d, 'token': tok}, f)",
  "            # Tighten a state file left behind by an earlier run and the runner itself too (best effort).",
  "            for p3 in (os.path.join(d, '.owner.json'), state_path, os.path.abspath(__file__)):",
  "                try:",
  "                    os.chmod(p3, 0o600)",
  "                except OSError:",
  "                    pass",
  "        except Exception as e:",
  "            left = ''",
  "            if d:",
  "                try:",
  "                    shutil.rmtree(d)",
  "                except Exception:",
  "                    pass",
  "                if os.path.exists(d):",
  "                    left = d",
  "            if left:",
  "                sys.stderr.write(\'residual: private directory left behind after a failed --init: \' + left + \'\\n\')",
  "            sys.stderr.write('could not prepare the private temp directory: ' + str(e) + ('; residual directory left behind: ' + left if left else '') + '\\n')",
  "            return 4",
  "        print(json.dumps({'ok': True, 'tmpB64': path, 'tmpDir': d}))",
  "        return 0",
  "    def _load_state():",
  "        # Returns (handle, problem). A state file that exists but cannot be parsed, is not an object, or has no tmpDir is a",
  "        # residual in its own right: the private directory cannot even be located, so the caller must hear about it (exit 6)",
  "        # instead of a silent success.",
  "        if not os.path.exists(state_path):",
  "            return None, None",
  "        try:",
  "            with open(state_path, encoding='utf-8') as f:",
  "                handle = json.load(f)",
  "        except Exception as e:",
  "            return None, 'state file unreadable (' + str(e) + '); the private directory cannot be located: check ' + tempfile.gettempdir() + ' for gemini_cover_* and remove it manually'",
  "        if not isinstance(handle, dict):",
  "            return None, 'state file is not a JSON object; the private directory cannot be located: check ' + tempfile.gettempdir() + ' for gemini_cover_* and remove it manually'",
  "        if not handle.get('tmpDir'):",
  "            return None, 'state file has no tmpDir; the private directory cannot be located: check ' + tempfile.gettempdir() + ' for gemini_cover_* and remove it manually'",
  "        return handle, None",
  "    if mode == '--cleanup':",
  "        residual = []",
  "        handle, problem = _load_state()",
  "        if problem:",
  "            residual.append(problem)",
  "        if handle:",
  "            err = _trusted_rmtree(handle)",
  "            if err and not err.startswith('missing handle'):",
  "                residual.append(err)",
  "        for p in (state_path, cfg_path):",
  "            try:",
  "                if os.path.exists(p):",
  "                    os.remove(p)",
  "            except OSError:",
  "                pass",
  "        try:",
  "            os.remove(os.path.abspath(__file__))",
  "        except OSError:",
  "            pass",
  "        if residual:",
  "            sys.stderr.write('residual: ' + '; '.join(residual) + '\\n')",
  "            return 6",
  "        return 0",
  "    if mode != '--run':",
  "        sys.stderr.write('usage: --init | --run | --cleanup' + '\\n')",
  "        return 2",
  "    # The host wrote the config and the runner with the umask: tighten both before anything is read (best effort).",
  "    for p3 in (cfg_path, os.path.abspath(__file__)):",
  "        try:",
  "            os.chmod(p3, 0o600)",
  "        except OSError:",
  "            pass",
  "    try:",
  "        with open(cfg_path, encoding='utf-8') as f:",
  "            cfg = json.load(f)",
  "        env = dict(os.environ)",
  "        env['PYTHONPATH'] = _clean_path_entries(env.get('PYTHONPATH'), here)",
  "        argv = [sys.executable, cfg['scriptPath'], '--b64=' + cfg['tmpB64'], '--out-dir=' + cfg['outDir'], '--mode=' + cfg['mode'], '--prefix=' + cfg['prefix']]",
  "        if cfg.get('overwrite'):",
  "            argv.append('--overwrite')",
  "        p = subprocess.run(argv, capture_output=True, env=env)",
  "        sys.stdout.buffer.write(p.stdout)",
  "        sys.stderr.buffer.write(p.stderr)",
  "        sys.stdout.buffer.flush()",
  "        return p.returncode",
  "    except Exception as e:",
  "        sys.stderr.write('runner --run failed before the decode started: ' + str(e) + '\\n')",
  "        return 5",
  "    finally:",
  "        handle, problem = _load_state()",
  "        if problem:",
  "            sys.stderr.write('residual: ' + problem + '\\n')",
  "        if handle:",
  "            err = _trusted_rmtree(handle)",
  "            if err and not err.startswith('missing handle'):",
  "                sys.stderr.write('residual: ' + err + '\\n')",
  "        for p2 in (state_path, cfg_path):",
  "            try:",
  "                if os.path.exists(p2):",
  "                    os.remove(p2)",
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
if (wrRunner && wrRunner.isError) return { ok: false, error: "write runner failed (the workspace root must be writable)", detail: String(wrRunner.output || "").slice(0, 300), tabId, browser: BROWSER };
// The command strings below contain no quotes and no shell metacharacters, so bash / PowerShell / cmd behave identically.
// Interpreter fallback with a cleanup-capable list: an interpreter that can START the runner (any exit code) can also run
// --cleanup later, so remember every such interpreter, not just the last one tried. Only an interpreter that cannot even be
// launched (command not found / cannot execute) is dropped from the cleanup list.
let py = "python3";
const cleanupInterpreters = [];
const interpreterStarted = (r) => {
  if (!r) return false;
  const text = String((r.output || (r.error && r.error.message)) || "");
  const notFound = /not found|No such file|cannot execute|is not recognized|ENOENT/i.test(text);
  const code = r.data && typeof r.data.exitCode === "number" ? r.data.exitCode : null;
  // 127 (POSIX) and 9009 (cmd.exe) mean the command could not be launched at all; tools.bash reports a non-zero exit as
  // isError:false + data.exitCode, so isError === false alone says nothing about whether the interpreter started.
  return !(code === 127 || code === 9009) && !notFound;
};
let init = await tools.bash({ command: py + " " + RUNNER_REL + " --init" });
if (interpreterStarted(init)) cleanupInterpreters.push(py);
if (!init || init.isError || (init.data && init.data.exitCode !== 0)) {
  py = "python";
  init = await tools.bash({ command: py + " " + RUNNER_REL + " --init" });
  if (interpreterStarted(init)) cleanupInterpreters.push(py);
}
const initLine = String((init && init.output) || "").split("\n").filter((l) => l.trim().startsWith("{")).pop() || "{}";
let initObj = null;
try { initObj = JSON.parse(initLine); } catch (e) { initObj = null; }
const tmpB64 = initObj && initObj.tmpB64 ? initObj.tmpB64 : null;
const tmpDir = initObj && initObj.tmpDir ? initObj.tmpDir : null;
// Cleanup tries every interpreter that could start the runner, in order, until one returns exit 0.
let lastCleanupError = null;
// One parser for both cleanup paths: every segment that starts with "residual: " is collected (the runner writes one
// residual line per problem; the real tools.bash can glue stderr right after stdout with no newline), joined, and truncated.
const residualText = (text) => String(text || "").split(/\r?\n|(?=residual: )/).filter((l) => l.startsWith("residual: ")).join("; ").slice(0, 300);
const cleanup = async () => {
  for (const c of cleanupInterpreters) {
    try {
      const r = await tools.bash({ command: c + " " + RUNNER_REL + " --cleanup" });
      if (r && !r.isError && !(r.data && r.data.exitCode !== 0)) { lastCleanupError = null; return true; }
      const msg = String((r && (r.output || (r.error && r.error.message))) || "").slice(0, 300);
      // A residual is final: the runner has already removed itself, so a later interpreter can only fail with "can't open file"
      // and must not overwrite the residual message the user needs.
      const resid = residualText(msg);
      if (resid) { lastCleanupError = resid; return false; }
      // --run and --cleanup both remove the runner itself, so "No such file" naming OUR runner means the cleanup already
      // happened; reporting it as a failed cleanup would be a false alarm.
      if (msg.includes(RUNNER_REL) && /No such file|can't open file|Errno 2|cannot find the file/i.test(msg)) { lastCleanupError = null; return true; }
      lastCleanupError = msg;
    } catch (e) { lastCleanupError = String(e).slice(0, 300); }
  }
  return false;
};
// Attached to every result that ran cleanup(), so a cleanup that could not verify or remove the private directory is reported
// (cleanupFailed: true + the runner's residual message) instead of being silently treated as success.
const cleanupNote = () => (lastCleanupError ? { cleanupFailed: true, cleanupError: lastCleanupError } : {});
if (!tmpB64) {
  await cleanup();
  const r0 = residualText(String((init && init.output) || ""));
  if (r0) lastCleanupError = r0;
  return { ok: false, error: "could not obtain a temp path from the runner (needs python3 or python with Pillow)", detail: String((init && init.output) || "").slice(0, 300), ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
}
const wrB64 = await tools.write({ path: tmpB64, content: full });
if (wrB64 && wrB64.isError) {
  await cleanup();
  return { ok: false, error: "write temp b64 failed", detail: String(wrB64.output || "").slice(0, 300), ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
}
const wrCfg = await tools.write({ path: CFG_REL, content: JSON.stringify({ scriptPath, tmpB64, tmpDir, outDir, mode, prefix, overwrite: inputs.overwrite === true }) });
if (wrCfg && wrCfg.isError) {
  await cleanup();
  return { ok: false, error: "write runner config failed", detail: String(wrCfg.output || "").slice(0, 300), ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
}
const run = await tools.bash({ command: py + " " + RUNNER_REL + " --run" });
if (!run || run.isError) {
  await cleanup();
  return { ok: false, error: "the decode runner could not be started", detail: String((run && (run.output || (run.error && run.error.message))) || "").slice(0, 300), ...cleanupNote(), interpreter: py, tabId, browser: BROWSER };
}
const out = (run && run.output) || "";
const jsonLines = out.split(String.fromCharCode(10)).filter((l) => l.trim().startsWith("{"));
let parsed = null;
for (let i = jsonLines.length - 1; i >= 0 && parsed === null; i--) {
  try { const v = JSON.parse(jsonLines[i]); if (v && typeof v === "object" && !Array.isArray(v)) parsed = v; } catch (e) {}
}
if (parsed === null) parsed = { ok: false, error: "the decode runner returned no JSON receipt", raw: String(out).slice(0, 500) };
const runOk = !!(parsed.ok === true && run.data?.exitCode === 0);
// Belt and braces: the runner removes everything in its own finally block, but if it was killed before that ran, clean up here.
// --run cleans up in its own finally block and removes itself: a residual line it printed means the private directory is still
// there, so it is surfaced exactly like a failed --cleanup (on success as well as on failure) instead of hiding behind the exit
// code; after a failed --run the JS cleanup still runs as belt and braces for the case where the runner was killed mid-way.
const residualRun = residualText(out);
let runCleanupNote = {};
if (residualRun) { lastCleanupError = residualRun; }
if (!runOk && !residualRun) { await cleanup(); }
runCleanupNote = cleanupNote();
return { ok: runOk, result: parsed, charCount: full.length, ...runCleanupNote, interpreter: py, tabId, browser: BROWSER };
```

## 视觉核对（必做）与写入文章

1. **核对文字与裁切**：
   - **要核对的文件只能从本轮第 3 段返回的 `result.files` 里取，绝不按 `prefix` 重建路径。** 第 3 段遇到同名会把整组改成 `-1`、`-2`…后缀，所以 `<outDir>/<prefix>.jpg` 可能指向上一轮的图。取 `file` 字段是本轮实际输出的那条记录：`mode:"raw"` 取 `.png` 记录；`mode:"wechat"` 取 `w` 为 `2400`（封面大图）或 `900`（小图）的 `.jpg` 记录。`read`、下面经授权的临时上传、以及后续局部改图的参考图，都用**同一个 `file` 值**；找不到对应记录就停下来如实报告，不要猜路径。主模型能直接看图：用 `read` 读该 `file`，逐字核对标题、每张卡片数字与价格、以及裁切安全区。**先确认隐私要求**：若用户要求图片仅本地处理 / 明确不要外发（例如「不要上传」「本地隐私」「local only」），则**不要用 `read` 读这张图**（`read` 会把图片作为多模态输入发给当前模型提供方），也不要走下面的临时上传外发路径，改为请用户自己在本地看图核对，绝不静默读取或上传。
   - 主模型不能内联读图（`read` 提示不支持该模态）：**默认不上传，必须先取得用户明确同意**——先向用户说明下面的路径会把图片临时外发到可访问的外部 URL（用完即失效），并询问是否同意；**只有用户明确同意后**，才**先加载 `mcode-tools-master` skill**（凡跑 `mcode-tools` 命令前必须先加载），再对**上面选定的同一条 `result.files` 记录**执行 `mcode-tools upload_temp_url <图片路径>` 拿 `temp_url`，然后 `mcode-tools connector call connector__matrix__describe_images --args-file <json>`（参数结构 `{"image_info":[{"url":"<temp_url>","prompt":"逐字核对标题/副标题/每张卡片名称与数字/价格是否有错别字，2.35:1 裁切后是否有文字被切"}]}`）核对。若用户拒绝、未明确同意，或要求图片仅本地处理 / 明确不要外发（例如「不要上传」「本地隐私」「local only」），**必须跳过下面的临时上传外发路径**，改为请用户自己看图核对（或只用本地方式），绝不静默上传。
   - 核对不通过：**不要自行重抽**——先把具体问题告诉用户（哪个数字／哪段文字错了、裁切后是否切到内容），并询问用户是要用下面「局部改图」只改错的那处，还是改提示词重新生成。**任何新一轮生成或参考图上传都要先取得用户明确确认**（会向 Gemini 发送内容并额外消耗订阅额度）；只有只读的等待与取图阶段不需要新的确认。
2. **公众号封面写入 `article.md`（仅在写公众号文章且工作区有 `article.md` 时做）**：
   - 以第 3 段返回的 `result.files` 中**实际生成的封面大图 JPG**（即 `files` 里扩展名为 `.jpg` 且 `w` 为 `2400`（封面大图固定宽 2400，小图宽为 900）的那条记录）的 `file` 字段为准，**逐字使用，绝不按 `prefix` 重建文件名**（第 3 段可能给整组加了 `-N` 后缀）。用**第 3 段返回的同一个 `interpreter`**（Windows 上 `python` 回退在这里同样生效）只依赖标准库（`os.path.relpath`）计算它相对 `article.md` 所在目录的 `relCover`，路径统一正斜杠，并**必须带 `-I`**，这样工作区里的 `pathlib.py`、`os.py` 之类同名文件不可能被当成标准库导入：`<interpreter> -I -c "import os,sys;print(os.path.relpath(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])).replace(os.sep, '/'))" <封面大图绝对路径> <article.md所在目录>`（两个路径分别作为独立的 argv 参数传入，绝不拼进代码字符串）。建议第 3 段 `outDir` 直接传 `article.md` 同级目录下的 `images/`；若命令因封面与 `article.md` 不在同一盘符而失败（如 Windows 上 `ValueError` "path is on mount ..."），**不要**改写成绝对路径或反斜杠路径，而是提示用户把封面生成到文章目录内的位置（例如 `images/`）后重新计算相对路径。
   - 在 `# 一级标题` **下一行**插入独立成行的 `![封面：<内容概括>](<relCover>)`：默认前缀 `cover` 且 `outDir` 为同级 `images/` 时即 `![封面：<内容概括>](images/cover.jpg)`；自定义前缀（如 `poster`）时写 `![封面：<内容概括>](images/poster.jpg)`，**不要写死 `images/cover.jpg`**，也不要用 HTML 注释。
   - 转换脚本属于另一个独立的 `wechat-publish` 技能，**不在本插件包内**：仅当 `test -f ~/.agents/skills/wechat-publish/scripts/transform.py` 且目标存在 `articles/<slug>/article.md` 时，才运行 `<interpreter> ~/.agents/skills/wechat-publish/scripts/transform.py articles/<slug> --author <作者>`（若用户自定义过摘要/作者参数沿用原参数），并核对 `report.json` 的 `cover` 为 `images/cover.jpg`（注意：`transform.py` 会把封面统一重命名为 `cover` 存进它自己的输出目录 `<article>/wechat/images/` 下，`report.json` 里的 `cover` 是相对其 `wechat` 输出目录的路径，与源封面文件名无关，因此这里核对固定值即可，不要和相对 `article.md` 的 `relCover` 比较相等）、`warnings` 为空；脚本不存在时直接跳过此步（封面图片本身已生成完毕，不算失败，可提示用户手动发布）。
3. **收尾与结果页保留（区分 `tab_close` 与 `group_done keep=true`）**：先确认用户意图（确认看完要清理 / 默认不动 / 明确要求保留结果页）。只针对本轮第 1 段返回并记录的 `tabId`（局部改图则为已核对的同一 `tabId`）与第 1 段返回的 `groupId` 操作，`browser` 用本轮绑定值（默认 `"chrome"`，下例写 `chrome` 时可替换）：
   - **用户确认看完、需要清理（默认清理路径）**：调用 `mcp__mcode-browser__tab_close({ tabId, browser })`（`run_code` 内写 `await tools["mcp__mcode-browser__tab_close"]({ tabId, browser })`）只关闭本轮这一个标签。**绝不**给 `tab_close` 传 `groupId`，也**绝不**在关闭清理场景调用 `group_done`（不带 `keep: true` 的 `group_done` 会关闭整组标签）。用户既没让清理也没要求保留时默认不动标签；但注意扩展对未 `keep` 的标签组有约 30 分钟闲置自动回收机制（见下条），如实告知用户即可，不擅自关闭。
   - **用户明确要求保留结果页**：**只「不调用 `tab_close`」不够**——`mcode-browser` 扩展每分钟跑 `reapIdle()`，会把闲置约 30 分钟且未标记 `kept` 的标签组整组自动关闭。必须接入官方非关闭保留路径：调用 `mcp__mcode-browser__group_done({ groupId: Number(groupId), keep: true, browser })`（`run_code` 内写 `await tools["mcp__mcode-browser__group_done"]({ groupId: Number(groupId), keep: true, browser })`）。**只传 `groupId`、`keep: true`、`browser`，不要传 `task`**（传 `task` 或 `sessionTitle` 会在 `resolveGroup` 中触发重命名并把已有 `meta.kept` 重置为 `false`）。按官方 `finishGroup` 源码语义：`keep: true` **关闭 0 个标签**，只设置组级 `meta.kept = true`、组折叠并加 `✓` 前缀、排除闲置自动清理（扩展没有单标签粒度的 `kept` 开关）。**保留是否成功必须核对返回文本**：官方成功文案为 `Kept N tab(s) in group "…" (collapsed, excluded from auto-cleanup).`——必须确认返回文本含 `Kept ` 且含 `tab(s) in group` 才算生效（不要只看没报错：组已被回收或接管时官方 `group_done` 会返回**非错误**文本 `Group N is not available any more … nothing to clean up`，这种文案也按未生效处理）。若该组是与其它任务共享的组，这会把**整组**标为保留（同样不关闭组内任何标签，只是之后该共享组不会被闲置自动回收），执行前/回复里向用户说明标签组名（`✓` 开头）与影响。
   - **跨轮保留会被重置的机制与恢复规则**：官方 `resolveGroup` 只要匹配到组且调用带 `task` 或 `sessionTitle`（桌面端本地桥接会自动注入 `sessionTitle`），就会把该组 `meta.kept` 重置为 `false`；桌面端带 `session` 时还会优先匹配到本会话的第一个组，所以**新一轮第 1 段的 `group_status`/`tab_open` 可能把上一轮已保留的结果组悄悄重置回未保留状态**。因此：主会话应记录本对话内曾为哪些 `groupId` 按用户要求设置过 `keep=true`；在后续任何一轮跑完浏览器操作、执行收尾时，若用户仍希望那些上一轮结果页保留，必须在**本轮所有 `group_status`/`tab_open` 都结束之后**，对每个仍需保留的 `groupId` 重新调用一次 `group_done({ groupId, keep: true, browser })` 并逐个核对返回含 `Kept`（若用户表示上一轮的图不用保留了，则不再补 `keep` 并在回复里说明上一轮保留已随新操作失效）。收尾做完后不要再对同一组发起**任何** `group_status`/`tab_open`（含不带 `task` 的——桌面端桥接会自动注入 `sessionTitle`，不带 `task` 同样会把 `meta.kept` 重置回 `false`）。
   - **保留失败/归属受限时的诚实降级**：若按上述参数调用 `group_done` 出现 `isError`（例如跨会话共享组报 `belongs to another conversation`），**或返回文本不含 `Kept ` / 含 `nothing to clean up` / `not available any more` 等非保留成功文案**（包括组已被用户改名接管、过期 `groupId` 等情况），一律视为未生效，**不要**改试关闭命令，也**不要**谎称已防闲置回收。如实告诉用户结果所在 `tabId` 和组名/`groupId`，说明「因标签组归属其它会话/已不归本对话管理，未能设置 `keep=true`，闲置约 30 分钟仍可能被自动清理；如需长期保留，请把该标签拖出 MiniMax 标签组或手动重命名该标签组后继续查看」。另外，若保留未生效且用户在等结果页，可在诚实说明的同时建议用户手动把标签拖出 MiniMax 标签组（用户改名/移出的标签组不受 `reapIdle` 管理），不要反复自动重试 `group_done`。

## 局部改图（基于已有封面改字/换色，避免整张重抽）

实测结论（2026-12-26）：
- 页面上「上传照片 / Upload a photo」按钮（`<button class="start-card-upload-button">`）**不能**直接传给 `attach_files`（会报 `not an <input type="file"> and has no associated file input`）。真正收图片的是隐藏的 `input[type=file][accept*="image"]`，外层 `.hidden-uploader` 带 `aria-hidden="true"` 导致它拿不到快照 ref。正确做法是先临时去掉该父容器的 `aria-hidden` 并展开尺寸，`snapshot` 拿到 `file` ref 挂载后**立即恢复**，再轮询确认参考图缩略图出现。
- 发送后参考图在消息气泡里复用同一 `blob:` URL（已在 `__geminiBaseSrcs` 基线内，不会被第 2 段误当新图）；第 2 段也额外排除了 `alt` 含「预览图」或 `preview` 的图（2026-12-29 英文界面实测：发送前输入框里的缩略图 `alt` 为空、宽 256；发送后消息气泡里的参考图 `alt` 为 `Uploaded image preview`、宽 1024，会被尺寸条件放行，所以这条 `alt` 规则在英文界面同样必要；生成图 `alt` 为 `, AI generated`，不会被误排）。局部改图脚本沿用当前会话比例（要改比例请在改图提示词里写明）。

流程：在归属明确的 Chrome Gemini 会话标签页里跑。`inputs.tabId` 只能是：当前图片流程第 1 段返回并记录的 `tabId`、调用方已记录的工作台 `tabId`、或用户明确指定要修改的标签页 id——**不要**仅凭「组内某标签 URL 属于 Gemini」从共享组里挑标签改图（没有归属证据时如需新工作台，**不要**直接 `tab_open`，也不要在用户确认发送之前开页：先带本轮 `browser` 复用第 1 段的归属探测——`group_status({ task: <与第 1 段相同的 groupTask，默认 "Gemini cover">, autoCreate: false, browser })`；该任务没有组 → `group_status({ task: <同上>, autoCreate: true, browser })` 并使用它自带的 `about:blank` 标签；已有组且里面有空白标签或 URL 读不出来的标签 → 停下，请用户关掉或确认空闲后再显式作为 `inputs.tabId` 传入；探测通过后才 `tab_open` `https://gemini.google.com/image`——**绝不把 `tab_open` 成功当作新建了标签**：它会复用组内第一个未预留的空白标签并在同一次调用里导航它，这正是上面探测要排除的情况。把返回的 `tabId` 记为本轮标签，只传它。注意全新 `/image` 会话没有上一轮上下文，局部改字通常应沿用原会话标签）。脚本在改图准备开始与挂载参考图前一刻都会校验 `location.hostname === 'gemini.google.com'`，并在挂载前核对带本轮唯一标记的图片 `input` 控件仍存在；任一不符即中止、不调用 `attach_files`。改图脚本本身不新建标签组或标签页，依次跑：

1. **改图准备与提交** `run_code`：传入 `inputs: { tabId: 目标标签页id, refImagePath: 参考图绝对路径, prompt: "改图指令（如：保持这张封面版式、配色和其它文字完全不变，只把第 3 张卡片的数字 X 改为 Y，输出 16:9 图片）", browser: 本轮browser（缺省 "chrome"）, sendConfirmed: true }`。**`sendConfirmed: true` 必传**：不传时脚本会在上传参考图、触碰页面之前就停在 `stage: "await_send_confirm"`，并回传参考图路径、提示词摘要与额度消耗说明——把这些告诉用户，**用户明确确认后**再重跑。代码原样运行：

```js
const tabId = inputs.tabId;
const refImagePath = inputs.refImagePath;
const PROMPT = inputs.prompt;
const BROWSER = inputs.browser || "chrome";
const SEND_CONFIRMED = inputs.sendConfirmed === true;
if (!tabId || !refImagePath || typeof PROMPT !== "string" || !PROMPT) {
  return { ok: false, stage: "validate", error: "inputs.tabId, inputs.refImagePath, inputs.prompt are all required" };
}
if (!Number.isSafeInteger(Number(tabId)) || Number(tabId) <= 0) {
  return { ok: false, stage: "validate", error: "inputs.tabId must be a positive integer tab id" };
}
if (BROWSER !== "chrome" && BROWSER !== "edge") {
  return { ok: false, stage: "validate", error: 'inputs.browser must be "chrome" or "edge"' };
}
// Send authorization gate: nothing is uploaded, attached or sent before an explicit inputs.sendConfirmed === true.
if (SEND_CONFIRMED !== true) {
  return {
    ok: false,
    stage: "await_send_confirm",
    error: "send not authorized: no reference image was uploaded and no prompt was sent; re-run with inputs.sendConfirmed === true only after the user explicitly confirms",
    tabId,
    refImagePath,
    promptSummary: PROMPT.slice(0, 200),
    promptLength: PROMPT.length,
    target: "https://gemini.google.com/image",
    quotaNote: "one reference-image upload plus one image generation from the signed-in Google account's subscription quota",
    browser: BROWSER,
  };
}
const mb = (n) => (args) => tools["mcp__mcode-browser__" + n]({ ...(args || {}), browser: BROWSER });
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
const GEN_ID = "edit_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
const UP_TOKEN = "geu_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
const UP_LABEL = "gemini-edit-upload-" + UP_TOKEN;
const RESP_SEL = 'message-content, [data-message-author-role="model"], [class*="model-response"], [class*="response-container"], [class*="generated"]';
const PREVIEW_FINDER_FN_JS = `() => {
  const respSel = ${JSON.stringify(RESP_SEL)};
  const preImgs = window.__preUploadImgs instanceof Set ? window.__preUploadImgs : null;
  const preSrcs = window.__preUploadSrcs instanceof Set ? window.__preUploadSrcs : null;
  const inp = window.__geminiEditUploadInput || null;
  const vis = (e) => { const r = e.getBoundingClientRect(); return !!(r && r.width > 0 && r.height > 0); };
  const allEd = [...document.querySelectorAll('[contenteditable="true"],[role="textbox"]')].filter(vis);
  const aria = (e) => (e && e.getAttribute ? (e.getAttribute('aria-label') || '') : '');
  const ed = allEd.find(e => /为 Gemini 输入提示|Enter a prompt for Gemini/i.test(aria(e))) || null;
  let area = null;
  if (ed) { let n = ed.parentElement || null; while (n && !area) { try { if (inp && typeof n.contains === 'function' && n.contains(inp)) area = n; } catch (e) {} n = n.parentElement || null; } }
  if (!area) { const cands = [...document.querySelectorAll('form, [class*="composer"], [class*="input-area"]')]; area = cands.find(n => { try { return !!(inp && typeof n.contains === 'function' && n.contains(inp)); } catch (e) { return false; } }) || null; }
  if (!area) return null;
  const within = (el) => { try { if (typeof area.contains === 'function' && area.contains(el)) return true; } catch (e) {} let n = el; while (n) { if (n === area) return true; n = n.parentElement || null; } return false; };
  const inReply = (el) => { let n = el && el.parentElement ? el.parentElement : null; while (n) { if (typeof n.matches === 'function') { try { if (n.matches(respSel)) return true; } catch (e) {} } n = n.parentElement || null; } return false; };
  return [...document.querySelectorAll('img')].find(i => {
    if (!i || !i.isConnected || !i.src || !i.src.startsWith('blob:') || (i.naturalWidth || 0) < 100) return false;
    if (preSrcs && preSrcs.has(i.src)) return false;
    if (preImgs && preImgs.has(i)) return false;
    if (inReply(i)) return false;
    return within(i);
  }) || null;
}`;

const un = unwrap(await mb("evaluate")({
  tabId, maxChars: 500,
  expression: `(() => {
    if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, originMismatch: true, origin: location.origin };
    const inp = [...document.querySelectorAll('input[type=file]')].find(e => (e.accept || '').includes('image/'));
    if (!inp) return { ok: false, code: 'no_image_input', origin: location.origin };
    const wrap = inp.closest('.hidden-uploader') || inp.parentElement;
    const imgs = [...document.querySelectorAll('img')];
    window.__preUploadSrcs = new Set(imgs.map(i => i.src));
    window.__preUploadImgs = new Set(imgs);
    window.__geminiEditUploadInput = inp;
    window.__tmpUploadEls = [inp, wrap].map(el => ({ el, css: el.style.cssText, ah: el.getAttribute('aria-hidden'), al: el.getAttribute('aria-label') }));
    inp.setAttribute('data-gemini-upload-token', ${JSON.stringify(UP_TOKEN)});
    inp.setAttribute('aria-label', ${JSON.stringify(UP_LABEL)});
    wrap.removeAttribute('aria-hidden');
    wrap.style.cssText = 'display:block !important; visibility:visible !important; opacity:1 !important; width:220px !important; height:44px !important; position:fixed !important; left:12px !important; top:12px !important; z-index:2147483647 !important;';
    inp.style.cssText = 'display:block !important; visibility:visible !important; opacity:1 !important; width:200px !important; height:36px !important; position:relative !important; z-index:2147483647 !important;';
    return { ok: true, origin: location.origin };
  })()`,
}));
const restoreUpload = async () => {
  await mb("evaluate")({
    tabId, maxChars: 200,
    expression: `(() => { (window.__tmpUploadEls || []).forEach(({ el, css, ah, al }) => { if (!el || !el.isConnected) return; el.style.cssText = css; if (ah === null) el.removeAttribute('aria-hidden'); else el.setAttribute('aria-hidden', ah); if (al === null || al === undefined) el.removeAttribute('aria-label'); else el.setAttribute('aria-label', al); if (el.hasAttribute && el.hasAttribute('data-gemini-upload-token')) el.removeAttribute('data-gemini-upload-token'); }); window.__tmpUploadEls = null; return true; })()`,
  });
};
if (!un || un.ok !== true) {
  if (!un || !un.originMismatch) await restoreUpload();
  return { ok: false, stage: (un && un.originMismatch) ? "origin" : "unhide", referenceAttached: false, error: (un && un.originMismatch) ? "current tab origin is not https://gemini.google.com; nothing was uploaded or sent" : ((un && (un.err || un.code)) || "unhide failed"), origin: un && un.origin, tabId, browser: BROWSER };
}

const ATTACH_UNKNOWN_RE = /unconfirmed|timed?\s*out|timeout|abort|cancel|disconnect|not connected|closed|navigat|blocked|interrupt|socket|econn|target closed|detached|no receipt|missing receipt/i;
const ATTACH_REFUSAL_RE = /not an <input|has no associated file input|requires at least one file path|accepts at most|requires absolute local file paths|local file not found|not a regular file|exceeds 64 MiB|exceeds 128 MiB|unknown ref|no element|not found|cannot find|invalid ref|refused|denied|permission|not a file input/i;
const isDefiniteAttachRefusal = (t) => { const s = String(t || ""); if (!s) return false; if (ATTACH_UNKNOWN_RE.test(s)) return false; return ATTACH_REFUSAL_RE.test(s); };
let attachState = "refused", attachErr = "", attachStage = "attach";
try {
  const snap = await mb("snapshot")({ tabId, filter: "interactive", maxChars: 25000 });
  // Match only the uniquely tagged file input by its per-run aria-label, never an arbitrary file input
  const fileLine = String((snap && snap.output) || "").split("\n").find((l) => /\[(e\d+)\]\s+file\b/.test(l) && l.includes(UP_LABEL));
  const fileRef = fileLine ? (fileLine.match(/^\[(e\d+)\]/) || [])[1] : null;
  if (!fileRef) {
    attachStage = "pre_attach_check";
    attachErr = "tagged file input ref not found in snapshot; refusing to attach to an untagged file input";
  } else {
    // Re-check origin and tagged image file input immediately before attach_files
    const preAttach = unwrap(await mb("evaluate")({
      tabId, maxChars: 500,
      expression: `(() => {
        const onGemini = location.protocol === 'https:' && location.hostname === 'gemini.google.com';
        const inp = document.querySelector('input[data-gemini-upload-token="' + ${JSON.stringify(UP_TOKEN)} + '"]');
        const box = inp ? inp.getBoundingClientRect() : null;
        return { ok: onGemini && !!inp && inp.isConnected && (inp.getAttribute('type') || '').toLowerCase() === 'file' && !!box && box.width > 0 && box.height > 0, origin: location.origin, hasTaggedInput: !!inp, onGemini };
      })()`,
    }));
    if (!preAttach || preAttach.ok !== true) {
      attachStage = "pre_attach_check";
      attachErr = "pre-attach check failed (expected https://gemini.google.com and a visible tagged image file input); upload aborted";
    } else {
      const at = await mb("attach_files")({ tabId, ref: fileRef, paths: [refImagePath] });
      const atOut = String((at && at.output) || "");
      const atErrText = String((at && at.error && at.error.message) || atOut || "");
      if (at && !at.isError) {
        const headOk = /(^|\n)Attached 1 file\(s\) to [^\n]+:/.test(atOut);
        const pathListed = atOut.indexOf("- " + refImagePath) >= 0 || atOut.indexOf(refImagePath) >= 0;
        const unconfirmed = /unconfirmed/i.test(atOut) || /Page navigated while committing/i.test(atOut);
        if (headOk && pathListed && !unconfirmed) attachState = "attached";
        else if (isDefiniteAttachRefusal(atOut)) { attachState = "refused"; attachErr = atOut; }
        else attachState = "unknown";
      } else if (isDefiniteAttachRefusal(atErrText)) {
        attachState = "refused";
        attachErr = atErrText;
      } else {
        attachState = "unknown";
      }
      attachErr = attachErr || atErrText;
    }
  }
} catch (e) {
  attachState = "unknown";
  attachErr = String((e && e.message) || e);
} finally {
  await restoreUpload();
}
if (attachState === "refused") return { ok: false, stage: attachStage, referenceAttached: false, error: attachErr.slice(0, 400), tabId, browser: BROWSER };
if (attachState !== "attached") return { ok: false, stage: "attach_unknown", error: "attach_files returned no confirmed receipt for the reference image (timeout, disconnect, navigation, cancellation, blocked or missing/unconfirmed receipt): the upload outcome is UNKNOWN; nothing was written or sent — snapshot the tab and verify whether the reference image is attached before deciding anything (never assume it was not uploaded)", detail: attachErr.slice(0, 300), tabId, browser: BROWSER };
// From here on the reference image IS attached with a confirmed receipt (Attached 1 file(s) to <ref> listing refImagePath).
// Every later result carries referenceAttached: true, and an origin loss after this point is reported as origin_after_attach —
// never as "reference image not uploaded": the prompt was not sent yet.

// Upload proof: the attach counts only when a new blob: image element of at least 100px appears inside the prompt box's
// input area (the ancestor container holding both the aria-labelled prompt editor and the tagged upload input, with a
// composer/input-area/form fallback) AND outside every model-reply container checked along its ancestor chain with the
// full RESP_SEL selector shared with the baseline. A historical reply or user-message image that lazy-loads never passes.
const thumbOk = unwrap(await mb("evaluate")({
  tabId, maxChars: 200,
  expression: `new Promise(res => { const t0 = Date.now(); const findPreview = ${PREVIEW_FINDER_FN_JS}; const iv = setInterval(() => { const t = findPreview(); if (t) { window.__geminiEditThumb = t; clearInterval(iv); res({ ok: true }); } else if (Date.now() - t0 > 15000) { clearInterval(iv); res({ ok: false }); } }, 400); })`,
}));
if (!thumbOk || thumbOk.ok !== true) return { ok: false, stage: "thumb", referenceAttached: true, error: "no new reference preview appeared in the prompt box's input area within 15s (only a new blob: image element of at least 100px inside that input area and outside every model-reply container — checked along the parent chain with the full reply selector — counts; a historical reply or user-message image that lazy-loads never does); the reference image was confirmed attached but nothing was written or sent — snapshot the tab before any re-run", tabId, browser: BROWSER };

// Strict prompt editor: only the Gemini prompt box (aria-label 为 Gemini 输入提示 / Enter a prompt for Gemini).
const PICK_EDITOR_JS = "(() => { const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; }; const all = [...document.querySelectorAll('[contenteditable=\"true\"],[role=\"textbox\"]')].filter(vis); const aria = (e) => (e.getAttribute ? (e.getAttribute('aria-label') || '') : ''); return all.find(e => /为 Gemini 输入提示|Enter a prompt for Gemini/i.test(aria(e))) || null; })()";
const READ_PROMPT_EXPR = `(() => {
  const norm = (s) => String(s == null ? '' : s).replace(/[\\u200b\\u200c\\ufeff]/g, '').replace(/\\u00a0/g, ' ').replace(/\\r\\n/g, '\\n').replace(/\\n+/g, '\\n').trim();
  const el = ${PICK_EDITOR_JS};
  const raw = el ? (el.tagName === 'TEXTAREA' ? el.value : (el.innerText !== undefined && el.innerText !== null ? el.innerText : (el.textContent || ''))) : '';
  return { ok: !!el && norm(raw) === norm(${JSON.stringify(PROMPT)}), found: !!el, actualLen: norm(raw).length, expectedLen: norm(${JSON.stringify(PROMPT)}).length };
})()`;
const WRITE_PROMPT_EXPR = `(() => {
  if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin', origin: location.origin };
  const el = ${PICK_EDITOR_JS};
  if (!el) return { ok: false, code: 'editor_missing', origin: location.origin };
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
const saveBaseline = async () => {
  try {
    const r = await mb("evaluate")({
      tabId, maxChars: 1000,
      expression: `(() => { const imgs = [...document.querySelectorAll('img')]; const respSel = ${JSON.stringify(RESP_SEL)}; window.__geminiBaseResponses = new Set([...document.querySelectorAll(respSel)]); window.__geminiBaseSrcs = new Set(imgs.map(i => i.src)); window.__geminiBaseImgs = new Set(imgs); window.__geminiCoverPng = null; window.__geminiCoverGenId = null; window.__geminiGenId = ${JSON.stringify(GEN_ID)}; return { ok: window.__geminiBaseSrcs instanceof Set && window.__geminiBaseResponses instanceof Set && window.__geminiGenId === ${JSON.stringify(GEN_ID)}, count: window.__geminiBaseSrcs.size, responses: window.__geminiBaseResponses.size, genId: window.__geminiGenId }; })()`,
    });
    const v = unwrap(r);
    return !!(r && !r.isError && v && v.ok === true && v.genId === GEN_ID && typeof v.responses === "number");
  } catch (e) {
    return false;
  }
};
const wr = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: WRITE_PROMPT_EXPR }));
if (!wr || typeof wr !== "object" || wr.err || wr.ok !== true) {
  if (wr && wr.code === "origin") return { ok: false, stage: "origin_after_attach", error: "tab left https://gemini.google.com AFTER the reference image was attached and before the edit prompt was written; the file is in the page (remote upload state unknown) and the prompt was NOT sent", origin: wr.origin, tabId, browser: BROWSER, referenceAttached: true };
  if (wr && wr.code === "editor_missing") return { ok: false, stage: "editor_missing", error: "the Gemini prompt box (aria-label 为 Gemini 输入提示 / Enter a prompt for Gemini) was not found; refusing to write into an arbitrary text box", origin: wr.origin, tabId, browser: BROWSER, referenceAttached: true };
  const baselineReady = await saveBaseline();
  const baseMsg = (wr && wr.err) ? "edit prompt write expression failed (nothing was sent)" : "edit prompt input read-back mismatch after in-page write (reference image may already be attached; do not re-run blindly); refusing to click send";
  return { ok: false, stage: "type", tabId, genId: GEN_ID, baselineReady, browser: BROWSER, error: baselineReady ? baseMsg + " (stage-2 baseline pre-saved and verified; after manual send run stage 2 then stage 3 with genId)" : baseMsg + " (stage-2 baseline pre-save FAILED; do not assume stage 2 can run yet — check page/connection and existing images first)", detail: (wr && typeof wr === "object") ? { code: wr.code || null, wrote: !!wr.wrote, toolError: !!wr.err } : null, referenceAttached: true };
}
const PREPARE_EXPR = `(async () => {
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  if (!(location.protocol === 'https:' && location.hostname === 'gemini.google.com')) return { ok: false, code: 'origin', origin: location.origin };
  const imgs = [...document.querySelectorAll('img')];
  // Baseline the response containers too: an image that a LATER turn inserts into an OLDER model reply (lazy loading)
  // must never count as this run's result, so Stage 2 only accepts images inside a model-response container that did not
  // exist when this baseline was saved (a container the page rebuilds is a new node; its already-loaded old images are
  // still excluded by the source baseline below).
const respSel = ${JSON.stringify(RESP_SEL)};
  window.__geminiBaseResponses = new Set([...document.querySelectorAll(respSel)]);
  window.__preSetupSrcs = new Set(imgs.map(i => i.src));
  window.__geminiBaseSrcs = new Set(imgs.map(i => i.src));
  window.__geminiBaseImgs = new Set(imgs);
  window.__geminiCoverPng = null;
  window.__geminiCoverGenId = null;
  window.__geminiGenId = ${JSON.stringify(GEN_ID)};
  await sleep(300);
  const rp = (${READ_PROMPT_EXPR});
  const previewOk = !!(${PREVIEW_FINDER_FN_JS})();
  return { ok: true, promptReady: rp.ok === true, previewOk, origin: location.origin, genId: window.__geminiGenId };
})()`;
const prep = unwrap(await mb("evaluate")({ tabId, maxChars: 1500, expression: PREPARE_EXPR }));
if (!prep || typeof prep !== "object" || prep.err || prep.ok !== true) {
  if (prep && prep.code === "origin") return { ok: false, stage: "origin_after_attach", error: "tab left https://gemini.google.com AFTER the reference image was attached and before the edit prompt was prepared; the file is in the page (remote upload state unknown) and the prompt was NOT sent", origin: prep.origin, tabId, browser: BROWSER, referenceAttached: true };
  return { ok: false, stage: "prepare_unknown", error: "the prepare expression failed or returned an unparsable result; nothing was sent and the stage-2 baseline may not be saved", detail: String((prep && (prep.err || prep.code)) || "unexpected prepare result").slice(0, 300), tabId, genId: GEN_ID, browser: BROWSER, referenceAttached: true };
}
if (prep.previewOk !== true) return { ok: false, stage: "preview_lost", error: "the reference preview is no longer in the prompt box's input area right before sending; the edit prompt was written to the editor but the send button was NOT clicked — verify the page and whether the reference image is still attached before any re-run", tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER, referenceAttached: true };
if (prep.promptReady !== true) {
  return { ok: false, stage: "type", tabId, genId: GEN_ID, baselineReady: true, promptReady: false, browser: BROWSER, error: "edit prompt read-back failed right before sending (the editor content changed); the send button was NOT clicked", referenceAttached: true };
}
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
  const rp = (${READ_PROMPT_EXPR});
  const generating = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
  const pre = window.__preSetupSrcs;
  const baseImgs = window.__geminiBaseImgs instanceof Set ? window.__geminiBaseImgs : null;
  const newSincePre = pre ? [...document.querySelectorAll('img')].filter(i => i.src && !pre.has(i.src) && !(baseImgs && baseImgs.has(i)) && !/预览图|preview/i.test(i.alt || '')).length : -1;
  const previewOk = !!(${PREVIEW_FINDER_FN_JS})();
  const promptOk = rp.ok === true;
  const healthy = promptOk && !generating && newSincePre === 0 && previewOk;
  return { ok: true, healthy, promptOk, generating, newSincePre, previewOk, origin: location.origin };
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
  const baseImgs = window.__geminiBaseImgs instanceof Set ? window.__geminiBaseImgs : null;
  const baseSrcs = window.__geminiBaseSrcs instanceof Set ? window.__geminiBaseSrcs : null;
  const baseResp = window.__geminiBaseResponses instanceof Set ? window.__geminiBaseResponses : null;
  const replyAncestors = (el) => { const out = []; let n = el && el.parentElement ? el.parentElement : null; while (n) { if (typeof n.matches === 'function') { try { if (n.matches(respSel)) out.push(n); } catch (e) {} } n = n.parentElement || null; } return out; };
  const newReplyImage = () => [...document.querySelectorAll('img')].some(i => {
    if (!i || !i.isConnected || !i.src) return false;
    if ((i.naturalWidth || 0) < 100) return false;
    if (/预览图|preview/i.test(i.alt || '')) return false;
    if (baseSrcs && baseSrcs.has(i.src)) return false;
    if (baseImgs && baseImgs.has(i)) return false;
    const anc = replyAncestors(i);
    if (!anc.length) return false;
    if (!baseResp) return false;
    if (anc.some(n => baseResp.has(n))) return false;
    return true;
  });
  const check = () => {
    const rp = (${READ_PROMPT_EXPR});
  const generating = [...document.querySelectorAll('button')].some(b => { const a = (b.getAttribute('aria-label') || '').trim(); return b.offsetParent && (a.includes('停止回答') || /^Stop\\b/i.test(a)); });
    const newReply = newReplyImage();
    return { landed: (rp.found && !rp.ok) || generating || newReply, promptStillThere: rp.ok === true, generating, newReply };
  };
  const deadline = Date.now() + 8000;
  let cur = check();
  while (!cur.landed && Date.now() < deadline) { await sleep(300); if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin }; const g = window.__geminiGenId; if (g !== ${JSON.stringify(GEN_ID)}) return { ok: false, code: 'genid', genId: g || null }; cur = check(); }
  if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin };
  const gf = window.__geminiGenId;
  if (gf !== ${JSON.stringify(GEN_ID)}) return { ok: false, code: 'genid', genId: gf || null };
  return { ok: true, landed: cur.landed, promptStillThere: cur.promptStillThere, generating: cur.generating, newReply: cur.newReply, origin: location.origin };
})()`;
const SEND_EXPR = `(async () => {
  const sleep = (ms) => new Promise(r => setTimeout(r, ms));
  const onGemini = () => location.protocol === 'https:' && location.hostname === 'gemini.google.com';
  if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin };
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const findBtn = (pred) => [...document.querySelectorAll('button, [role=button]')].find(b => vis(b) && pred(b));
  const findSend = () => findBtn(b => { const a = ((b.getAttribute('aria-label') || '').trim() || (b.innerText || '').trim()); if (/反馈|feedback/i.test(a)) return false; return a === '发送' || a === '发送消息' || /^Send(\\s+message\\b|$)/i.test(a); });
  let sendBtn = findSend();
  for (let i = 0; i < 20 && (!sendBtn || sendBtn.disabled || sendBtn.getAttribute('aria-disabled') === 'true'); i++) { await sleep(200); sendBtn = findSend(); }
  // Re-check origin and re-read the prompt AFTER the wait loop, immediately before the click.
  if (!onGemini()) return { ok: false, code: 'origin', origin: location.origin };
  const g = window.__geminiGenId;
  if (g !== ${JSON.stringify(GEN_ID)}) return { ok: false, code: 'genid', genId: g || null };
  const previewOk = !!(${PREVIEW_FINDER_FN_JS})();
  if (!previewOk) return { ok: false, code: 'preview_lost' };
  const rp = (${READ_PROMPT_EXPR});
  const clickable = !!(sendBtn && !sendBtn.disabled && sendBtn.getAttribute('aria-disabled') !== 'true');
  if (!clickable || rp.ok !== true) return { ok: true, sent: false, promptReady: rp.ok === true, clickable, origin: location.origin };
  sendBtn.click();
  return { ok: true, sent: true, promptReady: true, origin: location.origin };
})()`;
const snd = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: SEND_EXPR }));
// Same receipt rule as Stage 1: only an explicit origin refusal is a definite "not sent"; anything short of a complete
// ok/sent receipt is send_unknown and never triggers a second click.
const sndIsObject = !!snd && typeof snd === "object" && !Array.isArray(snd);
if (!sndIsObject || snd.err) {
  return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the send expression failed or returned an unparsable result: it is unknown whether the send button was clicked; the pre-send baseline and genId are preserved and nothing was clicked again", baselineReady: true, tabId, genId: GEN_ID, browser: BROWSER, referenceAttached: true };
}
if (snd.code === "origin") return { ok: false, stage: "origin_after_attach", error: "tab left https://gemini.google.com AFTER the reference image was attached and before the send button was clicked; the file is in the page (remote upload state unknown) and the prompt was NOT sent", origin: snd.origin, tabId, browser: BROWSER, referenceAttached: true };
if (snd.code === "preview_lost") return { ok: false, stage: "preview_lost", error: "the reference preview disappeared from the prompt box's input area right before the send button could be clicked; the prompt was NOT sent and nothing was clicked", tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER, referenceAttached: true };
if (snd.code === "genid") return { ok: false, stage: "genid", error: "the page generation id changed before the send button was clicked: another run may own this page now; nothing was clicked and no fallback was run", genId: GEN_ID, actualGenId: snd.genId || null, baselineReady: true, tabId, browser: BROWSER, referenceAttached: true };
if (snd.ok !== true || typeof snd.sent !== "boolean") {
  return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the send expression returned an incomplete receipt (ok or sent missing, or sent not boolean): it is unknown whether the send button was clicked; nothing was clicked again and the fallback was not run", baselineReady: true, tabId, genId: GEN_ID, browser: BROWSER, detail: JSON.stringify(snd).slice(0, 300), referenceAttached: true };
}
let submitted = false;
let fallbackClicked = false;
let fallbackBlocked = null;
let promptReady = snd.promptReady === true;
if (snd.sent === true) {
  // Direct in-page click: confirm the submission with the same bounded post-click check used by the snapshot fallback.
  const ver = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: SUBMIT_VERIFY_EXPR }));
  const verObj = !!ver && typeof ver === "object" && !Array.isArray(ver) ? ver : null;
  if (!verObj || verObj.err || verObj.ok !== true || typeof verObj.landed !== "boolean") {
    return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the send button was clicked in-page but the post-click check failed or returned an incomplete receipt: it is unknown whether the prompt went out; nothing was clicked again and the fallback was not run", baselineReady: true, tabId, genId: GEN_ID, browser: BROWSER, detail: JSON.stringify(verObj || ver).slice(0, 300), referenceAttached: true };
  }
  if (verObj.code === "origin") return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the tab left https://gemini.google.com right after the in-page click; treat the submission state as unknown and verify the page before doing anything else", baselineReady: true, tabId, genId: GEN_ID, browser: BROWSER, referenceAttached: true };
  if (verObj.code === "genid") return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the page generation id changed right after the in-page click: another run may own this page now; nothing was clicked again; verify the page before doing anything else", baselineReady: true, tabId, genId: GEN_ID, browser: BROWSER, detail: String(verObj.genId || ""), referenceAttached: true };
  if (verObj.landed !== true) return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the send button was clicked in-page but the page shows no sign that this prompt was sent (prompt still in the editor, not generating, no new image in a new reply): it is unknown whether the click landed; nothing was clicked again and the fallback was not run", baselineReady: true, tabId, genId: GEN_ID, browser: BROWSER, detail: JSON.stringify(verObj).slice(0, 300), referenceAttached: true };
  submitted = true;
}
if (!submitted) {
  // Fallback = check (page expr) → snapshot ref → re-check (page expr) → click(ref) → verify (page expr). The pre-click check alone is never
  // trusted for a later ref: the click only counts if the post-click page shows this prompt actually went out.
  const chk = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: FALLBACK_CHECK_EXPR }));
  const chkObj = !!chk && typeof chk === "object" && !Array.isArray(chk) ? chk : null;
  if (!chkObj || chk.err) {
    return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-fallback check failed or returned an unparsable result; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, browser: BROWSER, detail: String((chk && chk.err) || "unexpected check result").slice(0, 300), referenceAttached: true };
  }
  if (chkObj.code === "origin") return { ok: false, stage: "origin_after_attach", error: "tab left https://gemini.google.com AFTER the reference image was attached and before the fallback could click; the file is in the page (remote upload state unknown) and the prompt was NOT sent", origin: chkObj.origin, tabId, browser: BROWSER, referenceAttached: true };
  if (chkObj.code === "genid") return { ok: false, stage: "genid", error: "the page generation id changed before the fallback could click: another run may own this page now; nothing was clicked", baselineReady: true, genId: GEN_ID, actualGenId: String(chkObj.genId || ""), tabId, browser: BROWSER, referenceAttached: true };
  if (chkObj.ok !== true || typeof chkObj.healthy !== "boolean") {
    return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-fallback check returned an incomplete receipt; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, browser: BROWSER, detail: JSON.stringify(chkObj).slice(0, 300), referenceAttached: true };
  }
  promptReady = chkObj.promptOk === true;
  if (chkObj.previewOk === false) return { ok: false, stage: "preview_lost", error: "the reference preview disappeared from the prompt box's input area before the fallback could click; nothing was clicked", tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER, referenceAttached: true };
  if (chkObj.healthy !== true) {
    fallbackBlocked = { promptOk: chkObj.promptOk === true, generating: chkObj.generating, newSincePre: chkObj.newSincePre, code: chkObj.code || "recheck_failed" };
  } else {
    const snap2 = await mb("snapshot")({ tabId, filter: "interactive", maxChars: 25000 });
    const s2 = String((snap2 && snap2.output) || "");
    const sendLine = s2.split("\n").find((l) => /\[(e\d+)\][^\n]*button[^\n]*"(?:发送消息|发送|Send(?:\s+message)?)"/i.test(l) && !/\bdisabled\b/.test(l) && !/反馈|feedback/i.test(l));
    const sendRef = sendLine ? (sendLine.match(/^\[(e\d+)\]/) || [])[1] : undefined;
    if (!sendRef) {
      fallbackBlocked = { promptOk: chkObj.promptOk === true, generating: chkObj.generating, newSincePre: chkObj.newSincePre, code: "no_send_button_in_snapshot" };
    } else {
      // Pre-click re-check: the snapshot took time, so origin, genId, prompt read-back and generation state are verified
      // once more right before the click; a navigation or a drift in that window is caught BEFORE anything is clicked
      // (the post-click verify still has the final say over whether the click counts).
      const chk2 = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: FALLBACK_CHECK_EXPR }));
      const chk2Obj = !!chk2 && typeof chk2 === "object" && !Array.isArray(chk2) ? chk2 : null;
      if (!chk2Obj || chk2Obj.err) {
        return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-click re-check failed or returned an unparsable result; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, browser: BROWSER, detail: JSON.stringify(chk2Obj || chk2).slice(0, 300), referenceAttached: true };
      }
      if (chk2Obj.code === "origin") return { ok: false, stage: "origin_after_attach", error: "tab left https://gemini.google.com between the fallback check and the click (after the reference image was attached): the remote upload state is unknown and the prompt was NOT sent; nothing was clicked", origin: chk2Obj.origin, tabId, browser: BROWSER, referenceAttached: true };
      if (chk2Obj.code === "genid") return { ok: false, stage: "genid", error: "the page generation id changed between the fallback check and the click: another run may own this page now; nothing was clicked", baselineReady: true, genId: GEN_ID, actualGenId: String(chk2Obj.genId || ""), tabId, browser: BROWSER, referenceAttached: true };
      if (chk2Obj.ok !== true || typeof chk2Obj.healthy !== "boolean") {
        return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the pre-click re-check returned an incomplete receipt; nothing was clicked", baselineReady: true, genId: GEN_ID, tabId, browser: BROWSER, detail: JSON.stringify(chk2Obj).slice(0, 300), referenceAttached: true };
      }
      promptReady = chk2Obj.promptOk === true;
      if (chk2Obj.previewOk === false) return { ok: false, stage: "preview_lost", error: "the reference preview disappeared from the prompt box's input area before the fallback could click; nothing was clicked", tabId, genId: GEN_ID, baselineReady: true, browser: BROWSER, referenceAttached: true };
      if (chk2Obj.healthy !== true) {
        fallbackBlocked = { promptOk: chk2Obj.promptOk === true, generating: chk2Obj.generating, newSincePre: chk2Obj.newSincePre, code: "pre_click_recheck_failed" };
      } else {
        const fc = await mb("click")({ tabId, ref: sendRef });
        if (!fc || fc.isError) {
          return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback click returned an error: it is unknown whether the click landed; nothing was clicked again and the pre-send baseline and genId are preserved", baselineReady: true, genId: GEN_ID, tabId, browser: BROWSER, detail: String((fc && (fc.output || (fc.error && fc.error.message))) || "").slice(0, 300), referenceAttached: true };
        }
        const ver = unwrap(await mb("evaluate")({ tabId, maxChars: 1200, expression: SUBMIT_VERIFY_EXPR }));
        const verObj = !!ver && typeof ver === "object" && !Array.isArray(ver) ? ver : null;
        if (!verObj || verObj.err || verObj.ok !== true || typeof verObj.landed !== "boolean") {
          return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback click was dispatched but the post-click check failed or returned an incomplete receipt: it is unknown whether the prompt went out; nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, browser: BROWSER, detail: JSON.stringify(verObj || ver).slice(0, 300), referenceAttached: true };
        }
        if (verObj.code === "origin") {
          return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the tab left https://gemini.google.com right after the fallback click; treat the submission state as unknown and verify the page before doing anything else", baselineReady: true, genId: GEN_ID, tabId, browser: BROWSER, referenceAttached: true };
        }
        if (verObj.code === "genid") {
          return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the page generation id changed right after the fallback click: another run may own this page now; nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, browser: BROWSER, detail: String(verObj.genId || ""), referenceAttached: true };
        }
        if (verObj.landed !== true) {
          return { ok: false, stage: "send_unknown", submitState: "unknown", error: "the fallback click was dispatched but the page shows no sign that this prompt was sent (prompt still in the editor, not generating, no new image): it is unknown whether the click landed; nothing was clicked again", baselineReady: true, genId: GEN_ID, tabId, browser: BROWSER, detail: JSON.stringify(verObj).slice(0, 300), referenceAttached: true };
        }
        fallbackClicked = true;
      }
    }
  }
}
submitted = submitted || fallbackClicked;
return { ok: submitted, submitted, baselineReady: true, promptReady, ...(fallbackBlocked ? { stage: "fallback_blocked", fallbackCheck: fallbackBlocked } : {}), genId: GEN_ID, tabId, browser: BROWSER, referenceAttached: true };
```

若返回 `ok: false`：先看 `stage`——`validate` 为 `inputs.tabId`（必须是正整数）／`refImagePath`／`prompt`／`browser` 缺失或非法（未触碰任何页面，补齐后重跑）；`await_send_confirm` 表示**参考图未上传、提示词未发送**：把参考图路径、提示词摘要与额度消耗告诉用户，用户明确确认后再用 `inputs.sendConfirmed: true` 重跑；`origin`／`unhide`／`pre_attach_check`／明确拒绝的 `attach` 表示目标标签当前不在 `https://gemini.google.com`（或挂载前来源／带标记文件控件丢失），或 `attach_files` 明确拒绝上传（例如 ref 错误、路径非法、本地文件不存在），**参考图未上传、提示词未发送**（`referenceAttached: false`）：不要盲目重跑，先确认该 `tabId` 是否仍是用户指定的工作台，必要时提示用户在浏览器里恢复 `https://gemini.google.com/image` 后重试，或改用用户明确指定的正确 `tabId`（这些结果只回 `location.origin`，不回完整网址）；只有确认回执 `Attached 1 file(s) to <ref>:` 且列出本轮 `refImagePath` 且不含 `unconfirmed` 才算已挂载；`attach_unknown` 表示上传结果**未知**（超时、断连、提交期间跳转、取消、阻塞或回执缺失/未确认）：不返回 `referenceAttached` 布尔值，脚本停在写提示词与点击发送之前，必须先 `snapshot` 核实参考图是否已挂上——绝不能对用户说「参考图未上传」，绝不盲目重跑；确认挂载之后的所有结果都带 `referenceAttached: true`——文件**已挂载**，绝不能对用户说「参考图未上传」、绝不盲目重跑（再跑一次会再挂一张图并重复扣费）；`thumb` 表示 15 秒内没出现新的参考图预览——只有**位于提示框所属输入区内**（同时包含带 aria-label 的提示编辑器与带标记上传控件的祖先容器，退回 composer／input-area／form 选择器）、**位于所有模型回复容器之外**（沿祖先链用完整回复选择器判定）、至少 100px 的新 `blob:` 图片元素才算数，历史回复或历史用户消息里延迟加载的图都不算；此时未写入也未发送，先 `snapshot` 核对文件格式再决定；`preview_lost` 表示发送前参考图预览已不在该输入区内（准备之后或兜底点击之前）：提示词**未发送**、未点击任何按钮——先核实页面以及参考图是否仍在，再决定是否重跑；`origin_after_attach` 表示参考图挂载**之后**、点击发送之前标签离开了 `https://gemini.google.com`：文件已在页面里、远端上传状态未知、提示词**未发送**——先核实页面（以及标签是否已回到空白输入框的 Gemini 页）再决定是否重跑；`editor_missing` 表示没找到 Gemini 提示输入框、脚本拒绝写入任意文本框；`type` 阶段参考图已挂但提示词读回不一致，脚本已拦截、**发送按钮未点击**——该分支只可能出现在本轮已带 `inputs.sendConfirmed: true` 的运行里，即本次改图已获授权：先 `snapshot` 再手动补输正确改图指令并发送，手动发送成功后若 `baselineReady: true` 则直接跑第 2 段（传返回的 `tabId`）与第 3 段（传返回的 `genId`），若 `baselineReady: false` 则先恢复页面／连接并核实是否已出图；**任何进一步的新一轮改图仍需重新取得明确确认。**`prepare_unknown` 表示准备表达式失败或结果无法解析：未发送，且第 2 段基线可能没存上；`send_unknown`（`referenceAttached: true`）表示发送表达式失败、页面内直接点击的有界提交确认（8 秒内既无输入框清空、无生成状态、也无新回复内新图）未通过或兜底点击失败，**点击是否生效未知**：发送前基线与 `genId` 已保留、没有再点第二次、也不得声称未扣额度，先核实页面；`genid` 表示发送或补点点击前页面生成标识已变：另一轮可能已接管该页，本轮未点击、也未进入补点——先核实标签归属再动作；`fallback_blocked` 表示快照兜底拒绝点击，本轮未点击任何发送，但要先核实页面是否已有生成在跑。任何情况下都不要盲目重跑本改图脚本以免重复挂图或重复扣费。

2. **等图与落盘**：本脚本返回 `ok: true` 后，直接跑**第 2 段**（传同一个 `tabId`、本脚本返回的 `genId` 与本轮 `browser`；若返回 `pending:true` 原样续跑）→ **第 3 段**（传 `tabId`、`outDir`、`scriptPath`、`genId: 本脚本返回的genId` 与本轮 `browser`）。
3. **防覆盖、核对与收尾**：第 3 段默认**不会覆盖**已有同名输出（会整组改用 `-N` 后缀并返回实际路径），想保留上一版对比时既可换 `prefix`（如 `cover_v2`）也可依赖默认改名；只有确实要覆盖时才显式传 `overwrite: true`。落盘后按上面「视觉核对」逐字核对目标数字确实已改、其它文字未被误改，最后按上面「视觉核对」第 3 条「收尾与结果页保留」规则处理：用户确认看完需清理时只用 `mcp__mcode-browser__tab_close({ tabId, browser })` 关该 `tabId`；用户明确要求保留结果页时在本轮所有浏览器查询/操作结束后调用 `mcp__mcode-browser__group_done({ groupId: Number(groupId), keep: true, browser })`（不传 `task`，关闭 0 个标签、防闲置回收；**必须核对返回文本含 `Kept ` 与 `tab(s) in group`** 才算成功，非错误但未 `Kept` 或报错的均按第 3 条诚实降级处理；`groupId` 优先取本轮第 1 段返回值，手头只有 `tabId` 时可先用 `group_status` 查本任务标签组确认并核对归属、随后立即执行 `group_done` 恢复保留，查不到或归属不明不要猜 `groupId`、直接诚实降级）；绝不调用不带 `keep: true` 的 `group_done` 或给 `tab_close` 传 `groupId`。
