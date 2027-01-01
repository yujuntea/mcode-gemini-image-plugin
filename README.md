# mcode-gemini-image-plugin (branch `us`)

MiniMax Code plugin `gemini-image` — generate and edit images with the Gemini web app in your logged-in Chrome, using the Google subscription quota instead of an API key.

- **Plugin package**: [`plugin/`](plugin/) — import from `https://github.com/yujuntea/mcode-gemini-image-plugin/tree/us/plugin` (branch `us`, subdirectory `plugin`), or copy `plugin/.` into `~/.minimax/plugins/gemini-image/`.
- **Documentation**: [plugin/README.md](plugin/README.md) (中文) · [plugin/README.en.md](plugin/README.en.md) (English)
- **Upstream self-check (NOT shipped in the plugin package)**: `tests/regression_test.py`, run by `.github/workflows/regression.yml` — from this repository root run `python3 tests/regression_test.py`.

The default branch `main` holds the older v1.2.7 package; always install the `us` branch.
