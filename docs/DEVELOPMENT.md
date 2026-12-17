# Development guide

How to set up, test, and change MEGA CONTENT STUDIO NEO without breaking the render pipeline. For the full technical reference see [ARCHITECTURE.md](ARCHITECTURE.md).

## 1. Setup

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt   # runtime deps + pytest
pip install -r requirements-optional.txt   # optional: pypdf, playwright, pyttsx3, edge-tts, opencv-python
# after installing playwright:
playwright install firefox
```

System requirements: `ffmpeg` and `ffprobe` on `PATH` with `libass` enabled. Tests do not need `NANOGPT_API_KEY` (AI calls are mocked), and `faster_whisper` is imported lazily in `core.load_whisper()` so the modules import and tests run without loading a Whisper model.

## 2. Repository layout and ownership

```text
main.py  core.py  modes.py  studio.py     application code (dependency order main -> modes -> studio -> core)
requirements.txt  requirements-optional.txt  requirements-dev.txt
LICENSE  README.md  Credits Template.txt
.github/workflows/ci.yml
docs/ARCHITECTURE.md  docs/DEVELOPMENT.md
tests/                                  pytest / unittest suite
data/README.md  data/.gitkeep           media folders are created locally and gitignored
presets/.gitkeep  projects/.gitkeep     local user data, gitignored
```

**File ownership rule (multi-agent / parallel edits).** When several agents or people work at once, assign each one a single owned file. Only the owner edits that file; concurrent edits to the same module corrupt it. Read any file you need, but do not touch files outside your ownership. This includes tests: one owner per test file. Do not run `git` commands that rewrite history or discard work.

Docs and code changes that cross modules should be coordinated by the orchestrator, not applied by one agent into another agent's file. If ownership is not assigned, edit serially and re-read the file before every edit.

## 3. Tests and CI

```bash
# either runner works
python -m unittest discover -s tests -v
python -m pytest -q

# syntax check used by CI
python -m compileall -q main.py core.py modes.py studio.py

# import smoke check
python -c "import core, studio, modes, main"
```

CI (`.github/workflows/ci.yml`) runs on `ubuntu-latest` for Python **3.12** and **3.13**:

1. checkout, set up Python (pip cache keyed on `requirements-dev.txt`)
2. `sudo apt-get update && sudo apt-get install -y ffmpeg`
3. `pip install -r requirements-dev.txt`
4. `python -m compileall -q main.py core.py modes.py studio.py`
5. `python -m pytest -q`

Keep tests fast and deterministic:

- Fake `core.nano_gpt_chat` / planner wrappers instead of calling Nano-GPT. Never require `NANOGPT_API_KEY`.
- Keep any generated video fixtures at 20 seconds or less (synthetic `lavfi` sources are fine and fast).
- Do not depend on files under `data/` or `projects/` existing; create temp projects via `Project` / `create_project()` in a temp directory.
- Prefer testing pure helpers (plan builders, graph builders, progress read/write, preset save/load, ASS builders, `extract_json`, `as_float`) directly; ffmpeg integration tests should skip cleanly if `ffmpeg`/`ffprobe` is missing if they are not part of the required CI scope.

## 4. Coding conventions

- **Section banners.** Each module is split by comment banners such as `# ================= 15. MODE 1 — VIRAL REELS / TIKTOK CLIPS =================`. Put new functions under the relevant banner and keep banner numbering sensible.
- **No hardcoded secrets.** The API key comes only from `os.getenv("NANOGPT_API_KEY", "")`. Error messages point the user to setting the env var; never embed a key or a fallback.
- **UTF-8 everywhere.** Every text `open(...)` passes `encoding="utf-8"`; JSON writes use `ensure_ascii=False` where user text may be non-ASCII. Keep dependency/setup error messages safe for Windows consoles (plain ASCII wording for errors is safest; don't rely on a terminal that can render emoji for critical diagnostics).
- **Never trust `import *` for underscore names.** `modes.py` and `studio.py` use `from core import *` plus explicit imports of underscore-prefixed helpers they call (e.g. `_fmt_eta`, `_project_assets_dir`, `_scene_in_span`, `_GPU_PROBE_CACHE`). Add an explicit import when you start using a new private helper from another module.
- **`BASE_DIR` for program-relative paths.** `core.BASE_DIR` is the directory containing the program. Temp files (`temp_subs_*.ass`, temp audio), ffmpeg `cwd`, and `T.ass` relative paths resolve there, not against the caller's working directory. Use `core.temp_path(pattern)` for temporary files.
- **Output seeking when measuring.** When sampling a rendered frame at time `t`, put `-ss` **after** `-i` (output seeking). Input seeking resets filter-internal `t`/`in_time` to 0 and makes time-dependent filters look frozen. This is the single most common source of wrong conclusions in this repo.
- **Input-index counting.** Compute ffmpeg input indices with `extra.count("-i")`, never by list position. Extra inputs are appended as separate arg lists (`audio_extra`, `ov_inputs`, `hook_input`); the cold-open teaser input is appended last so earlier indices stay valid.
- **Do not delete behaviour to make a test pass.** Existing paths are kept (often opt-in) to preserve compatibility with saved presets, project state, and user workflows. Keep new defaults in `core.NEO_DEFAULTS` and fill them with `apply_neo_defaults()`.
- **Defensive parsing of model output.** Every number from the model goes through `core.as_float(...)` (with `lo`/`hi` bounds) before it reaches a filter graph. Prompt contracts end with `core.JSON_CONTRACT` and replies are parsed with `core.extract_json(text, kind)`.
- **Format graphs from non-empty parts.** Build filter chains as lists of non-empty strings joined with commas rather than concatenating commas by hand; a stray `,,` makes ffmpeg fail with `No such filter: ''`.
- **No in-app git assumptions.** The app itself never calls git; generated projects, presets and media are gitignored.

## 5. Key contracts

| Contract | Where | Rule |
|---|---|---|
| `extract_json(text, kind="object")` | `core.py` | Enforces `kind`: `"object"` returns only a dict, `"array"` only a list, anything else accepts either. Handles `</` reasoning-tag endings, case-insensitive markdown fences (prefers the last complete block, tolerates an unclosed fence), and brace/bracket splicing. Returns `None` if nothing matches. |
| `nano_gpt_chat(...)` | `core.py` | Retries transient HTTP (429/500/502/503/504), network errors, and malformed HTTP-200 bodies (non-dict, missing/empty `choices`, missing/empty `content`). Strips reasoning tags. |
| `run_ffmpeg(cmd, cwd, label, timeout, total_duration)` | `core.py` | Adds `-nostdin`, progress via `-progress pipe:2` when `total_duration > 0.5` and not `VERBOSE`, enforces timeout on both branches (plain `subprocess.run` timeout, progress `threading.Timer` + `proc.kill()`), reports exit `-9`/`137` as OOM. |
| Design defaults | `core.NEO_DEFAULTS`, `core.neo(design, key)`, `core.apply_neo_defaults(design)` | Every NEO option has one documented default (57 keys, including `_sfx_ceiling: 0.70`). `apply_neo_defaults()` uses `copy.deepcopy` for mutable values. Loaded presets merge over preset 1's design, then `apply_neo_defaults()`. |
| `cold_open_engine(design)` | `core.py` | True when either `cold_open` or `strict_hook` is set. The UI sets both together; `load_preset_file()` normalises presets that carry only one. |
| ASS style guard | `studio.py` | `build_ass_subtitles()` writes styles `TopHook`, `WordCaptions`, `ParaCaptions`, `Watermark` (`ASS_KNOWN_STYLES`); `_assert_ass_styles_defined()` raises before writing if any event references an unknown style. Events pass `_clamp_caption_overlaps()` and `_dedupe_caption_events()` first. Keyword starts (`design["_keyword_starts"]`) are shifted by `time_offset`; paragraph-mode keyword pops reset colour/scale/`\bord1`. |
| Progress schema | `modes.py` | `_render_progress.json` = `{"done": {idx: filename}, "failed": {idx: true}, "total": int|null, "signatures": {idx: sha1}}` with stringified integer keys. `_read_progress()` validates and returns defaults on corruption; `_write_progress()` writes atomically (temp + `os.replace`). Signature = `sha1(f"{st:.3f}|{et:.3f}|{hook_title}")`. `find_resumable_render()` ignores finished batches and filters by source tag; `_already_rendered()` returns a path relative to `out_dir`. |
| Rendered clip metadata | `modes.py` | Successful renders tag `_render_total`, `_hook_local`, `_final_words`, `_srt_offset`, `_render_mode` (`"normal"`/`"plain"`). `emit_deliverables()` writes SRT/manifest from `_final_words` + `_srt_offset` + `_render_total` verbatim; legacy re-derivation only when `_final_words` is absent. |
| Pause/scene timebase | `core.py` | Caches carry `"timebase": "trim_local_v2"`; detections run on the full source then shift into trim-local time. Transcript cache keys include the 2-decimal trim window `_{start:.2f}-{end:.2f}`. Renderer seeks at `trim_start + st`; cold-open teaser seek adds `trim_start`. |
| Face cache key | `core.py` | `analysis/facecam/<safe>__full.json` or `<safe>__trim_<start:.2f>-<end:.2f>.json`, validated by `file_signature` + trim metadata. `detect_face_centres()` has no sample cap (`max_samples=None`). Face crop only applies to `crop_mode == "1"` and is retimed through dead-air/cold-open via `_retime_face_track_for_edits()`. |
| `_add_sfx_cues(..., first_input_idx=1)` | `studio.py` | Counts inputs via `extra.count("-i")` relative to `first_input_idx`; clamps cue volume to `[0, _sfx_ceiling]` and honours explicit `0`; returns inputs/chains unchanged when there are no cues. The campaign renderer passes `base_inputs.count("-i")`. |
| Project state | `core.py` | `Project.save_state()` merges partial updates, drops keys set to `None`, never writes `root`, writes atomically (temp + `fsync` + `os.replace`); `load_state()` moves corrupt `project.json` to `project.json.corrupt`. |
| Vision layout cache | `studio.py` | `Vision_Layout.json` is written only on a successful parse/validation; a vision failure sets `layout["detection_error"] = True` and is not cached. |

## 6. How to add things

### Add a built-in preset

1. Add an entry to `modes._PRESET_DESIGNS` (key → `(name, blurb, design_overrides)`) and to `modes._PRESET_ORDER`.
2. Keep the design override to public keys; omit keys that should inherit from defaults. All presets are 9:16 vertical.
3. Use only values the UI and renderer already understand (crop modes 1-4, caption modes 1-6, hook styles 1-4, fx modes `none`/`zoom`/`split_full`/`split_dynamic`). Nested dicts such as `split_divider` are deep-copied by `_preset_design()` and `save_preset_file()`.
4. Update the preset table in `README.md` and `docs/ARCHITECTURE.md` §4.1.

### Add a NEO default

1. Add the key and a short comment to `core.NEO_DEFAULTS` (do not reuse a private `_` name unless it must never be saved into a preset).
2. Read it with `neo(design, key)` rather than `design.get(key, ...)`.
3. If the value is mutable (list/dict), rely on `apply_neo_defaults()` deep-copying it; never share a mutating default.
4. If the setting should be user-editable, wire it into the relevant `_pick_*` edit group or the advanced menu in `modes.py`, and add it to `_print_preset_summary()` if it matters to the confirmation screen.
5. Add a test for the default value and for `apply_neo_defaults()` isolation.

### Add a caption mode

1. Extend `studio.build_ass_subtitles()` with a new branch keyed by `caption_mode`; declare any new ASS style in the Styles header and in `ASS_KNOWN_STYLES` so `_assert_ass_styles_defined()` accepts it.
2. Emit events through the normal path so `_clamp_caption_overlaps()` and `_dedupe_caption_events()` still run.
3. Keep paragraph-style modes consistent: base text `primary`, active word `accent`, and keyword pops (`design["_keyword_starts"]`, shifted by `time_offset`) reset colour/scale/`\bord1` after the token.
4. Add the choice to the caption edit group prompt and to `prompt_design_options()` if it should stay compatible with the legacy flow.
5. Test: build an ASS file with a few words, assert every `Dialogue:` style name is in the header, no two spoken events overlap, and keywords land on the expected times with an L-Cut `time_offset`.

## 7. Known limitations not covered by tests

- **Smooth zoom** falls back to hard zoom with a warning; the `zoompan` branch is not verified to produce a visible punch-in.
- **Campaign engine** (`run_whop_mode`, `run_extras_mode`) is unreachable from `main.py`, its inline overlay graph ignores blur/transition/direction styling, and it lacks the full viral deliverables suite. Extras selection and campaign plumbing are largely untested.
- **TTS extra** sets `design["_use_tts"]` but Modes 1/2 never consume it.
- **crop_mode `"5"`** (landscape) is unreachable from the UI and not exercised by presets.
- **Vision zoom `point` fractions** are measured on full-frame screenshots and applied to the already-layouted canvas; precise target accuracy is not tested.
- **Real LLM / vision responses** are external and are mocked in tests; behaviour against Nano-GPT can only be verified manually with a key.
- **Long renders and OOM behaviour** (7.6 GB-class CPU-only machines) cannot be unit tested; verify manually with short fixtures and watch for exit `-9`/`137`.
- **Windows console encoding** for emoji-heavy progress output is not exercised by CI (Ubuntu only).

## 8. Release / publish checklist

1. `python -m compileall -q main.py core.py modes.py studio.py` passes.
2. `python -m unittest discover -s tests -v` and `python -m pytest -q` pass locally; CI is green on Python 3.12 and 3.13.
3. `python -c "import core, studio, modes, main"` succeeds without `faster_whisper` loading and without `NANOGPT_API_KEY` set.
4. Confirm no secrets, no `.env`, no `neo_config.json`, and no media files are staged: `data/**`, `projects/*`, `presets/*` (except `.gitkeep` and `data/README.md`) remain ignored.
5. Confirm `LICENSE` (MIT) is present and the README disclaimer says the repo ships no third-party media.
6. Smoke-test the CLI: `python main.py --list-projects`, `python main.py --new "Smoke Test"` (then delete `projects/Smoke Test`), and `python main.py` menu with a real key if available (create project → Mode 2 on a short clip → accept preset → Enter).
7. Verify the verification checklist in [ARCHITECTURE.md](ARCHITECTURE.md) §16 for any FX/render change in the release.
8. Update `README.md`, `docs/ARCHITECTURE.md`, and `docs/DEVELOPMENT.md` for any changed flags, presets, defaults, or limitations; check Markdown fences are balanced and files are UTF-8.
9. Do not publish generated renders, project folders, or user media.
