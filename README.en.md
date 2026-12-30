[中文](README.md) | English

# Gemini Web Image Generation (MiniMax Code Plugin)

Generate posters, illustrations, article illustrations, banners, infographics, and more through the Gemini web image workspace (`gemini.google.com/image`, Nano Banana 3) in your own logged-in Google Chrome — or edit an existing image with a reference. **Uses your Google account's Gemini image quota — no paid Gemini API calls, no API key required.**

> Unofficial community plugin, not affiliated with Google. Gemini is a trademark of Google LLC; please follow Google's terms of service and account quota rules.

## What it can do

Use cases: event and campaign posters, article and slide illustrations, cover banners, concept/knowledge infographics, or refining text, numbers, and details on an existing image.

Instead of driving Gemini step by step with dozens of manual browser tool calls, the plugin packages the core flow — **open the workspace → submit with a target aspect ratio → poll and resume across queues → retrieve the lossless original image** — into **three `run_code` script templates**, plus a ready-to-run local-edit script template. It also includes an optional crop/output mode for WeChat Official Account covers (`mode: "wechat"`).

## Copy-and-paste prompts

- "Use Gemini to draw a warm-toned autumn camping poster, illustration style, main title 'Into the Wild', subtitle 'Weekend Camping Plan', landscape layout, save the raw original image with filename prefix `poster`"
- "Use Gemini to create a clean, light-background infographic titled '3 Steps to Pour-over Coffee', with three steps each having one short Chinese heading and a simple icon, clear layout and accurate Chinese text, output raw original image (no cropping)"
- "Use Gemini to generate a 16:9 cinematic banner illustration for an article about urban cycling, dramatic lighting, no text in the image, output the raw original image and save it to the `images/` folder"
- Right after generating an image in the same conversation: "Keep the layout and colors of the previous poster unchanged and only change the subtitle to 'Spring Sale'."
- To edit an existing local image file, give its absolute path (the agent only uses a Gemini workbench tab `tabId` recorded by this image flow or explicitly specified by you — it never picks an arbitrary Gemini tab from a shared group by URL; the edit reuses the same Stage 1 code block with `inputs.refImagePath`; before preparing and again right before attaching the reference file it verifies the page is on `https://gemini.google.com` and the tagged file input is present, aborting without uploading on mismatch. Reference-image edit mode keeps the page's current aspect ratio, so state it explicitly if needed): "Edit `/path/to/poster.png` with Gemini: change the date in the top-right corner from June to July, keep everything else the same, and save the raw original image."

## Output modes and files

All modes write a **lossless PNG original** from Gemini (typically 1344×756 in our tests). By default the filename prefix is `cover` (a historical name from the WeChat cover use case); for general images, just tell the agent to pass a `prefix` like `poster`: the original PNG will be saved as `<prefix>.png` (plus `<prefix>.jpg` JPEGs only in `wechat` mode). **Output files are never silently overwritten**: when a name is already taken in the target directory, the whole group falls back to a `-N` suffix (for example `cover-1.png`, `cover-1.jpg`, `cover-1_900x383.jpg`) and the **actual paths** are returned in Stage 3's `result.files`, which is what downstream steps must use; only when you explicitly ask to overwrite does the agent pass `overwrite: true`, and the script refuses to replace symlinks or non-regular files.

| `mode` value | Files written to `outDir` (with `prefix = "cover"`) | When to use |
|---|---|---|
| `raw` | Only `cover.png` | General posters, illustrations, banners, and infographics — original image as-is, no cropping. |
| `wechat` (**script default**, for WeChat Official Account covers) | `cover.png`, `cover.jpg`, `cover_900x383.jpg` | Additionally center-crops to WeChat's 2.35:1 ratio: `cover.jpg` at width 2400 (typically 2400×1021) for cover upload and `cover_900x383.jpg` (900×383). |

**Important about the default**: because the script's `mode` parameter defaults to `"wechat"`, **say "raw original image" or "output as raw" in your prompt** when you only want the uncropped original for general images; the agent will pass `mode: "raw"`. After saving, the agent verifies text and layout/crop safety via vision before using or editing the image, and can fix typos locally.

## Dependencies at a glance (read before installing)

This plugin is a **Skill-script plugin**: it does not bundle or auto-install its own browser tools. Its scripts call `mcp__mcode-browser__*`, which are provided by MiniMax Code's official plugin **「浏览器扩展」（`mcode-browser`）**. If that official plugin or its companion Chrome extension is missing or disconnected, this plugin's scripts **cannot run**.

| Dependency | Required? | What it is used for | How to prepare |
|---|---|---|---|
| MCode official plugin **「浏览器扩展」（`mcode-browser`）** | **Required** | Provides `mcp__mcode-browser__*` tools (tab groups, navigation, typing, clicking, evaluate, `attach_files`, etc.) | See Step 1 below |
| **Google Chrome (≥ 116)** + **MiniMax Code Chrome extension** + logged-in **Gemini** | **Required** | Actually opens `gemini.google.com/image` in your own logged-in browser | See Step 2 below |
| **MiniMax Code desktop local session** (macOS / Linux / Windows; needs a local terminal that can run Python and a writable workspace) | **Required** | Runtime environment for the scripts and temp files | Use a local desktop chat (cloud sandbox and non-desktop CLI are unsupported); Stage 3 uses no shell-specific syntax, so it is designed to behave identically on macOS, Linux and Windows (only macOS has been verified end to end) |
| **Python 3 (`python3` or `python`) with Pillow** | **Required** | Local image decoding and optional cropping (no npm packages needed) | See Step 3 below |
| Model vision or `mcode-tools` `describe_images` connector | Optional (verification only) | Checks whether text inside the generated image is drawn correctly | Covered by your model reading the image, or by the connector (or manual check); does not affect image generation itself |

## Setup guide: install dependencies first

### Step 1: Install the official MCode plugin 「浏览器扩展」（`mcode-browser`）

1. In MiniMax Code, open **插件市场 (Plugin Marketplace)**, search for **「浏览器扩展」** (plugin name `mcode-browser`, official source), and click Install / Enable. Note: this step installs the MCode plugin itself; the **设置 → 浏览器 → 浏览器扩展** page manages the Chrome extension in Step 2.
2. After installation, MCode offers an **「打开浏览器设置」** (Open browser settings) entry (the official plugin's `postInstall` prompt). Click it (or open **设置 → 浏览器 → 浏览器扩展** manually) to continue with Step 2.
3. Confirm in the plugin management list that **「浏览器扩展」** is **enabled**. If you also have a local development copy of `mcode-browser` installed, disable it and keep only the official marketplace one enabled — otherwise the official tools may be registered under a `_2`-suffixed alias prefix while this plugin's scripts call `mcp__mcode-browser__` by default.

### Step 2: Install and connect the MiniMax Code extension in Chrome

The official「浏览器扩展」plugin is the local bridge; the actual browser actions are performed by the **MiniMax Code** extension inside your Chrome:

1. **Install the Chrome extension**: In MCode **设置 → 浏览器 → 浏览器扩展**, follow the page instructions to install the matching Chrome extension. You can also install **MiniMax Code** directly from the Chrome Web Store: `https://chromewebstore.google.com/detail/minimax-code/dikdibhbmegbieeigjacifcjdockofko` (requires Chrome **116** or newer).
   - **If the Chrome Web Store won't load** (e.g., network restrictions): click **「手动安装」** (Manual install) on the same MCode **设置 → 浏览器 → 浏览器扩展** page and follow the offline-package instructions.
   - **If it is installed but turned off**: open `chrome://extensions` in Chrome and turn the MiniMax Code toggle ON (or use the「去开启」entry in MCode's browser settings page).
2. **Confirm it is connected**: Look at the MiniMax Code extension icon in Chrome's toolbar — it must show a green **`ON`** badge. Right after installing, wait about 30 seconds for it to connect to the local program.
3. **Direct local connection**: In a desktop local session, this plugin drives Chrome via the local bridge rather than the cloud approval path — the first visit to `gemini.google.com` does not show a domain-approval popup. Once the extension icon shows a green **`ON`** badge, proceed straight to the next step.
4. **Log in to Gemini**: In this Chrome, open `https://gemini.google.com` and log into your own Google account (free account or Google AI Plus/Pro subscription, subject to Google's quota rules). Gemini's UI language may be **Chinese or English** (the script matches the prompt box, aspect ratio, send, stop and reference-image `alt` labels in both languages; the full three-stage flow and the local edit flow were verified on the English UI on 2026-12-29). Confirm manually that `https://gemini.google.com/image` opens and can generate an image.

### Step 3: Prepare Python 3 with Pillow

Only used locally to decode images and optionally crop them; no npm packages needed. Check that the Python 3 interpreter visible to the agent (`python3`, or `python` on Windows) has Pillow:

`-I` makes the interpreter ignore the current directory, `PYTHONPATH` and the user site-packages, so a same-named `PIL.py` / `json.py` in the workspace cannot be mistaken for the dependency — and no directory (not even a shared `/tmp`) has to be treated as trusted: run the commands from any directory. If Pillow lives in the user site-packages (so `-I` hides it too), append that path explicitly while staying isolated: `python3 -I -c "import site,sys; sys.path.append(site.getusersitepackages()); import PIL; print(sys.executable, PIL.__version__)"`. Never drop `-I` and run from the workspace root.

```bash
python3 -I -c "import sys, PIL; print(sys.executable, PIL.__version__)"
# If ModuleNotFoundError is raised, install into that same interpreter (`-I` excludes the current directory here too; run it from any directory):
python3 -I -m pip install Pillow
```

On Windows, replace `python3` with `python` in both commands above; both carry `-I`, so the current directory, `PYTHONPATH` and the user site-packages are never searched — there is no need to `cd` to `/tmp` or `%TEMP%` (do not treat a shared temp directory as a trusted directory).

- **If pip reports `externally-managed-environment`** (e.g., Homebrew Python protected by PEP 668): create a virtual environment with `python3 -m venv <dir>` and `pip install Pillow` inside it, then put that environment's `bin` directory (on Windows: `Scripts`) on the agent's `PATH`, or switch to a python.org installer build. Stage 3 tries `python3` first and falls back to `python` whenever `--init` fails (cannot start, no Pillow, and so on).
- **Multiple Python interpreters**: macOS often has both `/usr/bin/python3` and Homebrew/python.org builds; Windows usually only has `python`. If Pillow imports in your terminal but fails inside MiniMax Code, the agent is resolving a different interpreter — tell the agent which interpreter path to use.

### Step 4: One-line readiness self-check (optional)

Send this to the agent in a desktop conversation — it checks the MCode plugin, the Chrome connection, and Pillow without generating any image:

> "Check that the official MiniMax Code plugin 「浏览器扩展」 (`mcode-browser`) is installed and enabled, that my Chrome MiniMax Code extension is connected, and that `python3 -I -c 'import PIL'` works (on Windows: `python -I -c "import PIL"`; run it from any directory, `-I` keeps the current directory out of the import path). Only check readiness — do not generate any image."

## Install this plugin (Gemini image)

Make sure Steps 1–2 above (the「浏览器扩展」plugin and connected Chrome extension) are already working:

- **Option 1 · Import from Git repository**: In MiniMax Code, go to Plugin Marketplace →「创建」(Create) →「从 Git 仓库导入」(Import from Git repository), and paste `https://github.com/yujuntea/mcode-gemini-image-plugin` (the plugin package is at the repository root).
- **Option 2 · Install from local folder**: Clone or download this repository, then copy the folder containing `.minimax-plugin/plugin.json` to `~/.minimax/plugins/gemini-image/` so that the manifest lands at `~/.minimax/plugins/gemini-image/.minimax-plugin/plugin.json` (do not nest an extra directory level). MiniMax Code scans and enables it by default (source shows as local/personal). If the `gemini-image:gemini-image` skill does not appear in your current conversation right away, open a new conversation or check that `gemini-image` is enabled in the plugin management panel.
- Once imported or copied locally in the desktop client, this plugin is enabled by default with no extra toggle. It works only in desktop local sessions (macOS / Linux / Windows; only macOS has been verified end to end), with no App connection or API key setup needed.

## How it works

`skills/gemini-image/SKILL.md` contains ready-to-run script templates that the agent executes via `run_code` (calling `mcp__mcode-browser__*` tools through bracket access like `tools["mcp__mcode-browser__evaluate"]`):

1. **Submit**: **Running requires your explicit authorization first** (`sendConfirmed: true`); without it the script stops at `await_send_confirm` **before any browser call** (no tab, no prompt written into the page, nothing sent), reporting only the target site, the prompt summary and that one image generation will be spent, so the agent can tell you and get your confirmation before anything runs. Once authorized: open a **new dedicated tab for this run** via `tab_open` with `/image` inside a browser tab group named by task (Chrome by default; group names may be shared — existing Gemini tabs are not reused by default, only a `tabId` explicitly supplied and confirmed reusable by you/the caller is reused; the script first asks `group_status` without creating, so a group it creates itself comes with its own blank tab and is used normally, while a pre-existing group holding a blank tab stops at `open_blank_tab_in_group` **before** `tab_open` — nothing opened, navigated or sent) → after confirming the page is on `gemini.google.com`, verify the origin, locate the Gemini prompt box and write the prompt **inside one page expression** (aborting instead of writing into an arbitrary text box when the read-back does not match) → save the existing-image baseline and select the target aspect ratio (default `16:9`) → return immediately (typically ~10–20s). `aspectRatio` accepts strings like `1:1`; apart from `16:9` (end-to-end tested), other menu ratios depend on the labels exposed by the current Gemini UI and are best confirmed in the output size.
2. **Wait (idempotent, resumable)**: Poll inside the page in short bursts (≤18s per `evaluate`, well below the ~90s tool timeout) and convert the new image to a PNG dataURL via `<canvas>`. If Gemini queues for several minutes, the agent simply re-runs Stage 2 to resume waiting — **it never re-sends the prompt or double-spends your quota**.
3. **Fetch and save**: Read the base64 string back in ~58,000-character chunks (each chunk re-checks this run's `genId`, and a changed id refuses to write anything) into a **private 0700 directory** created with `tempfile.mkdtemp()`, then run the bundled `skills/gemini-image/scripts/cover_tools.py` to decode and save the lossless PNG (and only in `wechat` mode, additionally crop 2.35:1 JPEGs). The runner uses only the builtin `sys` module to drop its own script directory, every empty/relative `sys.path` entry and any other entry that is the same directory by inode (for example `PYTHONPATH=<workspace root>`, including a symlinked path or a case-variant spelling on a case-insensitive filesystem) before importing anything else, and the child process gets a `PYTHONPATH` with the workspace root removed, so **a same-named module in the workspace (`json.py`, `PIL.py`, …) is never executed** (files the interpreter imports at start-up through `site` — `sitecustomize.py` / `usercustomize.py` — are not covered and still run when `PYTHONPATH` explicitly contains the workspace root; a `PYTHONPATH` entry pointing at a workspace **sub-directory** or at a **zip inside** the workspace is not covered either, because the runner only drops entries that are the workspace root itself by inode); every early return calls `--cleanup`, which removes the private directory, the state file, the config and the runner itself. If the `tools.bash` call itself throws or the whole `run_code` is killed by its timeout, those files can still be left behind — delete them manually and re-run.
4. **Local image editing**: On a target tab whose ownership is known, reuse the same Stage 1 code block with `inputs.refImagePath` (there is no separate edit code block): it verifies the page is on `https://gemini.google.com` and tags the target image `input` with a unique per-run token/label, finds the file control by that label in the snapshot, and re-verifies origin plus tagged control visibility immediately before `attach_files` (aborting on mismatch); it accepts only the official line-structured receipt (the header names this run's `fileRef`, the `- <path>` line is exactly the full `refImagePath`, and the status lines carry no `unconfirmed`), proves a new reference preview inside an explicit input-area container, then attaches the reference image and sends the edit instruction. Run Stages 2 and 3 with the returned `genId` (Stages 2–3 also verify the tab is still on Gemini). Pass a new `prefix` (leading-hyphen prefixes like `-poster` are supported) or back up old files to keep previous versions.

Built-in guardrails: **without explicit authorization not even a tab is opened** (`await_send_confirm` is returned before any browser call); the submit result has three states — confirmed sent, explicitly not clicked (only then may one verified fallback click happen), and **unknown** (`send_unknown`: on timeout, disconnect or an unparsable result the pre-send baseline and `genId` are preserved, nothing is clicked again, and no claim is made that quota was not spent — verify the page first); a blank tab reused from the group is refused; every browser call carries this run's `browser` binding so interleaved Chrome/Edge runs cannot cross-route; Stages 2 and 3 **require this run's `genId`**, check the page id at the start of every poll and again right before the canvas write, and accept a candidate only when it carries a generated-image signal (`alt` containing `AI generated` / `AI 生成`) or sits inside a model-response container, is at least 800 px on its longer side (a 756×1344 portrait result is accepted), and otherwise keep waiting and return `attribution: "unverified"` for a human look; if ratio selection fails after a successful submit, it reports `ratioOk: false` with instructions not to resubmit blindly; fallback clicks skip disabled Send buttons and match `发送` / `发送消息` / `Send` / `Send message`; source mismatches return only `location.origin`, never the full URL. `SKILL.md` also includes a sample prompt template for WeChat covers as a reference — for other image types, just describe your own scene directly.

### Optional: WeChat Official Account cover mode (`mode: "wechat"`)

Only relevant if you publish on WeChat:

- `wechat` mode produces a 2.35:1 center-cropped JPEG alongside the original PNG, so prompts are written with a horizontal safe band in mind (the `SKILL.md` sample prompt template includes a card-style layout suggestion that you can freely adapt or ignore).
- To insert into an `article.md`, keep images in an `images/` folder next to that `article.md`; the agent computes the link relative to that `article.md` from the actual cover JPG path produced by Stage 3 and inserts it right below the `#` H1 (`images/cover.jpg` for the default prefix `cover`, or `images/poster.jpg` for a custom prefix like `poster` — never a hard-coded filename).

## Troubleshooting

- **`mcp__mcode-browser__*` tools missing, `NEEDS_HUMAN`, or "extension installed but not connected yet"**: Check that the official MCode「浏览器扩展」plugin is enabled (if a second copy with a `_2` suffix also appears, disable the local dev copy), Chrome is open, and the MiniMax Code extension is toggled on at `chrome://extensions` with a green **`ON`** toolbar badge. Wait ~30 seconds after installing or enabling before retrying. `NEEDS_HUMAN (install_extension)` means the Chrome extension is not installed yet; `NEEDS_HUMAN (enable_extension)` means its toggle is switched off.
- **Slow queue / `pending: true`**: Gemini generation can queue for several minutes at peak times. Stage 2 waits up to ~280s per run and returns `pending: true` when still running; the agent re-runs Stage 2 to continue. Do **not** manually re-run Stage 1 just because it is slow.
- **Text or numbers drawn incorrectly in the image**: Send a local-edit prompt in the same conversation (e.g., "only change the date from June to July, keep everything else identical") — more reliable than regenerating from scratch.
- **`baseline __geminiBaseSrcs missing` or `genId mismatch`**: The page was refreshed/navigated mid-run or reused by another task. Restart the flow cleanly with the agent based on the actual page state; the script will not pass off an old image from the page as the new one.
- **`await_send_confirm` or `send_unknown` returned**: `await_send_confirm` means the script stopped **before any browser call** — nothing was opened, typed, ratio-selected or baselined, so nothing was left behind — confirm the target and the quota cost, and the agent re-runs the submit stage from scratch with `sendConfirmed: true`; `send_unknown` means it is **unknown** whether the click landed (timeout, disconnect or an unparsable result): the script preserves the pre-send baseline and `genId`, never clicks a second time and **never claims that no quota was spent** — check the page (is the prompt box empty, is there a stop button, is there a new image) before deciding, and if the prompt really was sent, continue Stage 2 with that `genId`.
- **Verification failed and you want a new image**: any new generation or reference-image upload sends content to Gemini and spends additional subscription quota, so the agent explains it and asks for your explicit confirmation instead of regenerating on its own.
- **Rejected prompts or quota exhaustion**: The plugin follows Google's own quota and content moderation rules. If Gemini shows a refusal or quota notice in the page, adjust the prompt wording or check your Google account quota.
- **Closing tabs and keeping result pages**: When you confirm you are done and want cleanup, the agent closes only the single tab recorded for this run via `tab_close({ tabId, browser })` — never a whole group. When you **explicitly ask to keep the result page(s) open**, the agent calls `group_done({ groupId: Number(groupId), keep: true, browser })`: in the official extension this closes **0 tabs** and only collapses the group marked `✓` while excluding it from the ~30-minute idle auto-reaper (merely skipping `tab_close` does not survive idle reaping; for a shared group, the whole group is marked kept without closing any tab, and the agent tells you the group name). If `keep: true` is rejected because the group belongs to another conversation, the agent honestly reports where the tab is and that idle auto-cleanup may still close it.

## Privacy and network behavior

- **Browser control channel**: Browser actions are driven through the official MCode「浏览器扩展」(`mcode-browser`) plugin's local service and its Chrome extension. Scripts **never read or export** cookies, passwords, or login tokens (Chrome's existing session carries cookies itself).
- **Browser network destinations**: Only `https://gemini.google.com` and the Google static asset/CDN domains loaded by that page itself.
- **Local Python script**: `cover_tools.py` uses only the Python standard library and Pillow on local files; it makes **no network requests**.
- **Image transfer path**: Images are converted to base64 via `<canvas>` in the page, read back into local memory, and written to the local directory you specify. The plugin does **not** click the page's Download button and does **not** route your images through third-party image hosts or relay servers.
- **Where images go during vision verification (important)**: Verifying image text with a model means the image leaves local storage and enters a model step. If your active model supports image input, the agent reads the local file via `read` — **the image is sent as multimodal input in the model request to your active model provider**, without an extra upload to a temporary image host. If your model cannot view images inline, the skill instructs the agent to load `mcode-tools-master`, call `mcode-tools upload_temp_url` (uploading the image to MiniMax Matrix temporary storage for a temporary URL), and use the `describe_images` connector — **this path uploads the image to MiniMax temporary storage and passes it to the vision model service**. If you do not want images sent out, the safest option is to inspect the local image file yourself and tell the agent to skip both image reading and uploading.
- The plugin operates only on tabs created by Stage 1 or explicitly supplied/specified by you (`tabId`) — it never takes over other tasks' tabs in a shared group just because their URL is Gemini, and never changes your Gemini settings or clears cookies. Cleanup closes only this run's `tabId`; keeping result pages you explicitly asked to keep uses `group_done(keep=true)` (0 tabs closed, protected from idle auto-cleanup), never `group_done` without `keep=true`.

## License

Apache-2.0
