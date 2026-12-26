[中文](README.md) | English

# Gemini Web Image Generation (MiniMax Code Plugin)

Generate WeChat article covers, posters, and infographics through the Gemini web image workspace (`gemini.google.com/image`, Nano Banana 3) in your own logged-in Google Chrome. **Uses your Google account's Gemini quota — no paid Gemini API calls, no API key required.**

> Unofficial community plugin, not affiliated with Google. Gemini is a trademark of Google LLC; please follow Google's terms of service and account quota rules.

## Why this plugin

Technical article covers often need exact Chinese titles, plan names, and specific numbers, which text-to-image prompts frequently get wrong. This plugin turns "generate in Gemini on the web → retrieve the high-res image → center-crop to WeChat's 2.35:1 ratio → verify text with vision → fix typos locally or insert into the article" into **three `run_code` script templates** (plus a ready-to-run local-edit template). The main generation flow takes just 3 script calls (plus text verification and cleanup), instead of twenty-plus manual tool round trips.

## Copy-and-paste prompts

- "Generate a WeChat cover for this article with Gemini: main title 'Weekly Quota Test', subtitle '3 AI Coding Plans Compared', four cards for MPlan Build 1.85B, M4 0.45–0.5B, OpenCode Go 5.3B (highlighted), and Kimi 155M; insert it at the top of article.md"
- "Use Gemini to draw a dark tech-style infographic about three pitfalls: cache hits, multi-account attribution, and off-peak discounts"
- Right after generating a cover in the same conversation: "Keep everything else in the previous cover unchanged and only change the number 5.3B on card 3 to 3.7B."
- To edit an existing local image file, give its absolute path (the agent reuses a current Gemini tab or opens `/image` via `tab_open`; the edit script keeps the page's current aspect ratio, so state it explicitly if needed): "Edit `/path/to/cover.jpg` with Gemini: keep the layout unchanged, change the bottom-right number to 37, and output a 16:9 image."

**Expected output** (with default `prefix` of `"cover"`, changeable via custom `prefix`):

| Mode | Files written to `outDir` | Description |
|---|---|---|
| `wechat` (default, for WeChat covers) | `cover.png`, `cover.jpg`, `cover_900x383.jpg` | `cover.png` is the lossless original from Gemini (typically 1344×756); `cover.jpg` is center-cropped to 2.35:1 at width 2400 (typically 2400×1021) for WeChat cover injection; `cover_900x383.jpg` is 900×383. |
| `raw` (general illustrations/posters) | `cover.png` only | Original image, no 2.35:1 cropping. |

Passing a custom `prefix` changes the base filename accordingly. After the files are written, the agent verifies the text and crop safety via vision before using or editing the image.

## Prerequisites

- **Platform & OS**: MiniMax Code **desktop local session on macOS**. The scripts rely on a local Chrome extension, `bash`, and `/tmp` for temporary files; cloud sandboxes, non-desktop CLI sessions, and native Windows environments are not supported.
- **Browser & account**: Your own Google Chrome logged into `https://gemini.google.com` (a free Google account or Google AI Plus/Pro subscription works, subject to Google's own image-generation quota rules), with MiniMax Code's browser extension `mcode-browser` installed and connected. For a first run, confirm manually in Chrome that `https://gemini.google.com/image` opens and can generate an image.
- **Gemini UI language**: **Chinese is recommended.** The script selectors primarily match Chinese button labels; under a non-Chinese UI they may degrade to prompting you to click Send manually (`submitted: false` or `pending`).
- **Python 3 with Pillow**: Only used locally to decode and crop images; no npm packages needed. Verify that the `python3` visible to the agent has Pillow:

  ```bash
  python3 -c "import sys, PIL; print(sys.executable, PIL.__version__)"
  # If ModuleNotFoundError is raised, install into that same interpreter:
  python3 -m pip install Pillow
  ```

  If pip reports `externally-managed-environment` (e.g., Homebrew Python protected by PEP 668), create a virtual environment with `python3 -m venv /tmp/cover-venv && /tmp/cover-venv/bin/python3 -m pip install Pillow` and give the agent `/tmp/cover-venv/bin/python3` as the interpreter path (or use a python.org installer build).

  Note: macOS often has multiple `python3` binaries (`/usr/bin/python3` vs Homebrew / python.org builds). If Pillow imports in your terminal but fails inside MiniMax Code, the agent is resolving a different `python3` — tell the agent which interpreter path to use.
- **Article layout for WeChat insertion**: To have the cover inserted into `article.md`, keep images in an `images/` folder next to that `article.md`. The plugin only calls `transform.py` from the separate `wechat-publish` skill if that script exists on your machine and the workspace matches the `articles/<slug>/article.md` layout; not having `wechat-publish` never blocks cover generation.

## Install and enable

- **Option 1 · Import from Git repository**: In MiniMax Code, go to Plugin Marketplace →「创建」(Create) →「从 Git 仓库导入」(Import from Git repository), and paste `https://github.com/yujuntea/mcode-gemini-image-plugin` (the plugin package is at the repository root).
- **Option 2 · Install from local folder**: Clone or download this repository, then copy the folder containing `.minimax-plugin/plugin.json` to `~/.minimax/plugins/gemini/` so that the manifest lands at `~/.minimax/plugins/gemini/.minimax-plugin/plugin.json` (do not nest an extra directory level). MiniMax Code scans and enables it by default (source shows as local/personal). If the `gemini:gemini-image` skill does not appear in your current conversation right away, open a new conversation or check that `gemini` is enabled in the plugin management panel.
- Once imported or copied locally in the desktop client, the plugin is enabled by default with no extra toggle. It relies on your local Chrome browser and works only in desktop local sessions (not cloud sessions); no App connection or API key setup is needed.

## How it works

`skills/gemini-image/SKILL.md` contains ready-to-run script templates that the agent executes via `run_code`:

1. **Submit**: Open `/image` in a dedicated browser tab group → type the prompt → in the page script, save the existing-image baseline first, then select `16:9` and click Send → return immediately (typically ~10–20s).
2. **Wait (idempotent, resumable)**: Poll inside the page in short bursts (≤18s per `evaluate`, well below the ~90s tool timeout) and convert the new image to a PNG dataURL via `<canvas>`. If Gemini queues for several minutes, the agent simply re-runs Stage 2 to resume waiting — **it never re-sends the prompt or double-spends your quota**.
3. **Fetch, decode, and crop**: Read the base64 string back in ~58,000-character chunks, save it to a local temp file, and run the bundled `skills/gemini-image/scripts/cover_tools.py` to decode, crop to 2.35:1 (in WeChat mode), and write the outputs. Temp files are cleaned up automatically.
4. **Local image editing** (for fixing a typo or changing a number/color): Run the dedicated local-edit template to attach your reference image and submit the edit prompt on the target tab, then run Stages 2 and 3 with the returned `genId`. You can change `prefix` (or back up the old files) to keep the previous version for comparison.

Built-in guardrails: if ratio selection fails after a successful submit, it reports `ratioOk: false` with instructions not to resubmit blindly; fallback clicks skip disabled Send buttons; if the page reloads and loses the baseline or `genId` does not match the current run, it fails explicitly instead of grabbing a stale image.

## Troubleshooting

- **Slow queue / `pending: true`**: Gemini generation can queue for several minutes at peak times. Stage 2 waits up to ~280s per run and returns `pending: true` when still running; the agent re-runs Stage 2 to continue. Do **not** manually re-run Stage 1 just because it is slow.
- **Wrong number or Chinese typo in the cover**: Send a local-edit prompt in the same conversation (e.g., "only change card 3's number from X to Y, keep the rest identical") — more reliable than regenerating from scratch.
- **`baseline __geminiBaseSrcs missing` or `genId mismatch`**: The page was refreshed/navigated mid-run or reused by another task. Restart the flow cleanly with the agent based on the actual page state; the script will not pass off an old image from the page as the new one.
- **Rejected prompts or quota exhaustion**: The plugin follows Google's own quota and content moderation rules. If Gemini shows a refusal or quota notice in the page, adjust the prompt wording or check your Google account quota.
- **Closing tabs**: By default the plugin closes only its own tab group after finishing (`group_done`), leaving your other Chrome tabs untouched. Tell the agent to keep the tab group open if you want to continue manually in Chrome.

## Privacy and network behavior

- **Browser network destinations**: Only `https://gemini.google.com` and the Google static asset/CDN domains loaded by that page itself (Chrome's existing session automatically carries your own cookies). Scripts **never read or export** cookies, passwords, or login tokens.
- **Local Python script**: `cover_tools.py` uses only the Python standard library and Pillow on local files; it makes **no network requests**.
- **Image transfer path**: Images are converted to base64 via `<canvas>` in the page, read back into local memory, and written to the local directory you specify. The plugin does **not** click the page's Download button and does **not** route your images through third-party image hosts or relay servers.
- **Where images go during vision verification (important)**: Verifying cover text with a model means the image leaves local storage and enters a model step. If your active model supports image input, the agent reads the local file via `read` — **the image is sent as multimodal input in the model request to your active model provider**, without an extra upload to a temporary image host. If your model cannot view images inline, the skill instructs the agent to load `mcode-tools-master`, call `mcode-tools upload_temp_url` (uploading the cover to MiniMax Matrix temporary storage for a temporary URL), and use the `describe_images` connector — **this path uploads the cover to MiniMax temporary storage and passes it to the vision model service**. If you do not want images sent out, the safest option is to inspect the local image file yourself and tell the agent to skip both image reading and uploading.
- The plugin operates only inside its own created/reused browser tab group, does not change your Gemini settings or clear cookies, and closes its tab group when you want it closed.

## License

Apache-2.0
