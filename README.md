# MEGA CONTENT STUDIO NEO

A terminal-driven, project-based short-form video engine written in Python 3. Point it at a long source video (a stream VOD, podcast, or gameplay recording) and it finds complete story arcs with Whisper + an LLM, cuts them into 9:16 clips, reframes them, burns in animated captions, and optionally adds punch-in zooms, split-screen facecam, face-tracked panning, B-roll, music, SFX, and more. Or skip the moment search entirely and reformat a whole recording into one vertical short-form edit.

**Why:** clipping a long video by hand is slow and repetitive. The tedious parts — finding moments that actually land, cutting on sentence boundaries, placing captions, reframing to vertical, syncing sidecar subtitles — can be driven from a prompt-driven terminal flow that still lets you review and edit every cut before a long render starts.

## Features

- **Two modes**
  - **Find Viral Moments** — the AI picks complete, self-contained story arcs from a long video (using a word-level Whisper transcript and Nano-GPT). Boundaries are repaired to start on a spoken word and end on a finished sentence; you can review, edit, re-pick, or delete clips before rendering; each clip renders as a standalone vertical video.
  - **Short-Form Reformat** — the whole chosen span (or the whole file) becomes one 9:16 edit through the same renderer, with no moment picking and no letterboxing of landscape sources.
- **7 built-in presets** (TikTok / Reels / Shorts, Commentary, Podcast, Podcast multi-cam, Commentary with Face, Commentary with Face Cam, Commentary no Face), plus loading and saving preset JSON files.
- **Captions** — 6 caption modes (3-word karaoke, 1-word pop, 2-word duo, boxed pill, paragraph karaoke, minimal shadow), 4 hook banner styles, 3 caption positions, 4 watermark positions and styles, and optional AI/keyword emphasis (`off`, `scale`, `color`, `box`).
- **Layouts** — 4 reachable crop modes: full-screen 9:16 centre crop, blurred background canvas, darkened cinema canvas, and mid-zoom 4:3 framing.
- **Editor FX** — hard punch-in zooms planned from the transcript or from timecoded screenshots (vision), split-screen facecam for the whole clip or only in detected camera windows, adjustable divider, letterbox mattes, J-Cut/L-Cut, LUT and film grain.
  - Known limitation: smooth (eased) zooms do not work in the render path and fall back to hard zooms with a warning; the UI forces hard zooms.
- **Audio** — loudness mastering, L-Cut, looping background music with optional sidechain ducking, and timed SFX / meme sounds.
- **Face tracking** — optional YuNet face detection that pans a full-screen crop to follow the speaker (crop mode 1 only), retimed correctly through cold-open and dead-air edits.
- **Vision** — 720p timecoded screenshots for VLMs; vision layout detection for facecam boxes and windows, with a confirmation step.
- **Cold open, dead-air, review, resume** — sentence-aware clip boundaries, a cold-open teaser hook, dead-air trimming that protects speech and visual transitions, a pre-render review screen, and resumable batches with per-clip edit signatures.
- **Extras** — optional B-roll/overlays, music bed, SFX, meme sounds, and a TTS selection (see [Known limitations](#known-limitations--status): TTS is not yet wired into Modes 1/2 renders).

## Requirements

- Python 3 (CI runs on Python 3.12 and 3.13)
- `ffmpeg` and `ffprobe` on `PATH` (the `ffmpeg` build must include `libass` for ASS captions)
- A [Nano-GPT](https://nano-gpt.com) subscription API key in the `NANOGPT_API_KEY` environment variable (there is no hardcoded key)
- Tested primarily on Linux (Zorin OS / Ubuntu); the code paths are cross-platform Python and run on Windows too

## Installation

```bash
# clone this repository, then from its folder:
cd Content-Studio-NEO

python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# Ubuntu / Zorin / Debian
sudo apt update && sudo apt install -y ffmpeg
# verify libass support (printing "ass" in the filter list is expected)
ffmpeg -hide_banner -filters | grep -w ass

pip install -r requirements.txt
```

Set your API key:

```bash
# Linux / macOS (current shell)
export NANOGPT_API_KEY="sk-nano-..."

# Windows (persistent, new terminals only)
setx NANOGPT_API_KEY "sk-nano-..."
```

### Optional dependencies

```bash
pip install -r requirements-optional.txt
```

| Package | Enables |
|---|---|
| `pypdf` | Reading PDF handouts/scripts from a project's `brief/` folder |
| `playwright` | Headless web search for fact-checking (after install run `playwright install firefox`) |
| `pyttsx3` | Offline TTS fallback |
| `edge-tts` | AI voiceover (also provides the `edge-tts` CLI) |
| `opencv-python` | Face tracking (YuNet/Haar); face tracking is skipped without it |

The app runs without the optional packages and degrades gracefully when one is missing.

## Quick start

```bash
python main.py                       # interactive menu
python main.py --list-projects       # list projects and exit
python main.py --new "My Stream"     # create a project and exit
python main.py --project "My Stream" # open a project directly (name or folder path)
python main.py --verbose             # print full ffmpeg commands and LLM traffic
```

### First run

1. Start `python main.py` and choose **[3] Switch / create project** (or create one with `--new`).
2. Drop your source video(s) into `projects/<Project Name>/clips/` (`.mp4`, `.mkv`, `.mov`, `.webm`, `.avi`, `.flv`, `.m4v`).
3. Choose **[1] FIND VIRAL MOMENTS** or **[2] SHORT-FORM REFORMAT**.
4. Pick one of the 7 presets (or `[f]` to load a preset JSON file). If the source is long you can also trim the ingest window.
5. Answer the watermark prompt once (own handle, OG-creator credit via `Credits Template.txt`, or none).
6. Review the summary screen — **the summary is the confirmation; pressing Enter renders immediately**:
   - `Enter` — accept and render
   - `e` — edit a group: layout, captions, colour & finish, audio, editor FX, watermark
   - `a` — advanced: AI settings, encoder, visual polish, deliverables & workflow, cold open & keywords, face tracking, web fact-check
   - `x` — extras picker: B-roll/overlays, music bed, SFX, meme sounds, TTS
   - `s` — save the current design and AI settings to `presets/<name>.json`
   - `p` — pick another preset (extras are reset)
   - `q` — quit without rendering
7. In Mode 1 the AI plans clips, then opens the review screen (`Enter` accept, `e` edit times/hook, `p` transcript around a clip, `r` AI re-pick, `d` delete).
8. Renders and sidecars land in `projects/<Project Name>/renders/<tag>/` (`Clip_XX_<hook>.mp4`, optional `.srt`, `clip_manifest.json`, `render_settings.json`, post copy).

Interrupted a batch? The next run offers to resume the unfinished render; finished clips are skipped, and clips whose edit changed (different start/end/hook) are re-rendered.

## Data folders

`data/` is where your own reusable media libraries live. **Nothing under `data/` is committed to git** (except `data/README.md` and `.gitkeep`): media files are excluded to avoid copyright problems and keep the repository small.

| Folder | Used for |
|---|---|
| `data/luts/` | Colour grading LUT files (`.cube`, etc.) |
| `data/music/` | Music beds |
| `data/sfx/` | Sound effects |
| `data/meme/` | Meme sound drops |
| `data/voices/` | Reusable voice clips / voiceover samples |
| `data/broll/` | Global B-roll and overlay visuals |
| `data/models/` | Face-detection models (downloaded on demand) |

`ensure_directories()` creates these folders on startup. Populate them locally with files you are allowed to use: plain files directly in each folder (sub-folders are not scanned). A project's `assets/<kind>/` folder overrides a global file with the same name. Audio formats: `.mp3 .wav .m4a .aac .ogg .flac .opus`. Visual formats: `.png .jpg .jpeg .gif .mp4 .mov .webm`.

The YuNet face-detection model (`face_detection_yunet_2023mar.onnx`) and the Haar fallback are **not** bundled; the app downloads them into `data/models/` the first time face tracking is used.

## Repository structure

```text
.
├── main.py                    # CLI, menu, project switching, dispatch
├── core.py                    # config, Project system, Nano-GPT client, ffmpeg/Whisper helpers,
│                              # caches, pause/scene detection, face tracking, PDF/web/TTS, QA,
│                              # NEO defaults, preset files
├── modes.py                   # Mode 1 / Mode 2 flows, presets, clip planning, boundary repair,
│                              # dead-air, cold open, review/resume, render orchestration,
│                              # deliverables, dormant campaign engine
├── studio.py                  # ASS captions, layouts/crop chains, vision frames/layout detection,
│                              # split screen, zoom/FX planning, overlays, audio chains, SRT writer
├── Credits Template.txt       # OG-creator attribution text (line 1 is used)
├── LICENSE                    # MIT
├── requirements.txt           # requests, numpy, faster-whisper
├── requirements-optional.txt  # pypdf, playwright, pyttsx3, edge-tts, opencv-python
├── requirements-dev.txt       # -r requirements.txt + pytest
├── .github/workflows/ci.yml   # compileall + pytest on Ubuntu (Python 3.12, 3.13)
├── docs/
│   ├── ARCHITECTURE.md        # technical reference
│   └── DEVELOPMENT.md         # developer guide and contracts
├── tests/                     # unit/integration tests (pytest / unittest)
├── data/
│   ├── README.md              # explains the optional local media folders
│   └── .gitkeep
├── presets/.gitkeep           # user presets saved here (gitignored)
└── projects/.gitkeep          # project folders created here (gitignored)
```

Dependency order: `main -> modes -> studio -> core` (`core` imports no sibling module).

## Configuration highlights

- **Defaults** live in `core.NEO_DEFAULTS` (57 keys: encoding, music/SFX, LUT/grain, deliverables, QA, dead-air, review, face tracking, cold-open flags, and presentation keys such as `crop_mode`, `caption_mode`, `hook_style`, `fx_mode`, `zoom_level`, `split_ratio`, `_sfx_ceiling`). Read them with `core.neo(design, key)`; `core.apply_neo_defaults()` fills a design dict with deep-copied defaults.
- **Presets** are plain JSON. `[s]` saves the current design + AI settings to `presets/<name>.json` (private `_`-prefixed keys are dropped). Preset files are discovered in `<project>/presets/` first, then the global `presets/`; a project file with the same filename shadows the global one. Writes of `presets/*.json` stay local (gitignored).
- **Environment**: only `NANOGPT_API_KEY` is required. Default text and vision model: `deepseek/deepseek-v4.1-flash-1017` (`core.DEFAULT_TEXT_MODEL`, `core.VISION_MODEL`).
- **Local state**: `<project>/project.json` stores merged project state (atomic writes, corrupt files are preserved as `project.json.corrupt`); render caches live under `<project>/analysis/`.
- **Debugging**: `--verbose` (sets `core.VERBOSE`) prints ffmpeg commands, stderr, and LLM traffic.

## Testing & CI

```bash
# unit tests (either runner)
python -m unittest discover -s tests -v
python -m pytest -q

# syntax check
python -m compileall -q main.py core.py modes.py studio.py
```

CI (`.github/workflows/ci.yml`) runs on `ubuntu-latest` for Python 3.12 and 3.13: installs `ffmpeg`, `pip install -r requirements-dev.txt`, `compileall`, then `python -m pytest -q`. `faster-whisper` is imported lazily inside `core.load_whisper()`, so the modules import and the test suite runs without loading Whisper.

See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for test layout, contracts, and conventions, and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full technical reference.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `'ffmpeg' is not installed or not in PATH` | Install ffmpeg/ffprobe (`sudo apt install -y ffmpeg`) and reopen the terminal. |
| Captions missing or "No such filter: ass" | Your ffmpeg build lacks libass. Install a build with `--enable-libass` (distribution packages have it). |
| `NANOGPT_API_KEY is not set` | Export it in the current shell, or `setx NANOGPT_API_KEY "..."` on Windows and open a new terminal. |
| `No speech found` | Whisper returned no words for the selected span. Check the audio track, the trim window, and the language setting. |
| `Smooth zoom is currently NOT WORKING` warning | Expected. Smooth zoom is broken and falls back to hard punch-in zooms; nothing is lost. |
| An extra caption appears at the bottom centre | libass substituted its built-in Default style for an undefined ASS style. `_assert_ass_styles_defined()` is meant to prevent this; if you see it, report the design/style combination. |
| Media/music/SFX missing after cloning | `data/` media is gitignored by design. Populate `data/music`, `data/sfx`, `data/meme`, `data/broll`, `data/luts` locally. |
| Face tracking does nothing | Install the optional `opencv-python`; the model downloads into `data/models/` on first use. Face panning only applies to crop mode 1. |
| Render killed with "out of memory" | Close other apps and resume; finished clips are kept in the render folder. |
| `playwright` web search fails | Run `playwright install firefox` after `pip install -r requirements-optional.txt`. |

## Known limitations & status

- **Dormant campaign engine.** The former Campaign / Whop flow (`modes.run_whop_mode`, `modes.run_extras_mode`) still exists in `modes.py` (PDF brief, web search, asset overlays, TTS, multi-clip sequences) but is **not reachable from `main.py`**. It is experimental; the campaign inline overlay graph ignores blur/transition/direction styling, and campaign renders do not get the full viral deliverables suite. Some of its capabilities are available as extras in Modes 1 and 2.
- **TTS is inert in Modes 1/2.** Selecting the TTS extra sets `design["_use_tts"] = True`, but the normal renderer never consumes it; only the dormant campaign engine implements TTS.
- **Smooth zoom is broken.** It renders without a visible punch-in and falls back to hard zoom with a warning; the UI forces hard.
- **Crop mode `"5"`** (1920x1080 landscape) exists in `studio.py` but is unreachable from the UI. All presets and layouts are 9:16 vertical.
- **Vision zoom points** come from full-frame screenshots but are applied as fractions of the already-cropped layout canvas, so off-centre zoom targets can be offset from the object seen in the screenshot.
- **Legacy/dead code**: the old `prompt_design_options()` chain is kept only for the dormant campaign engine; `_source_owner` is written and never read; `core.OFFWHITE_ASS` is unused by the caption engine.

## License

[MIT](LICENSE).

## Media and copyright disclaimer

This repository ships **no** music, meme sounds, voice clips, B-roll, LUTs, or other third-party media. `data/` contains only a README and placeholder. The face-detection models in `data/models/` are downloaded on demand at runtime from their upstream projects.

You are responsible for the media you add to `data/` and `projects/`, for any source footage you process, and for respecting the original creators. `Credits Template.txt` provides attribution text for crediting original creators (`OG Creator - @  |  Clipped by - Leons Clips`); supplying the creator's name fills the credit line. Only use footage and assets you have the right to edit and publish.
