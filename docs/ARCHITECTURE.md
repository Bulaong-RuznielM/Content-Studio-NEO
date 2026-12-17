# Architecture

Technical reference for MEGA CONTENT STUDIO NEO. It replaces the earlier root `PROGRAM_CONTEXT.md` and reflects the code as it stands now. Where an older note was wrong or has been fixed since, this document says so rather than repeating it.

## 0. What this program is

A terminal-driven, project-based short-form video engine written in Python 3. It takes a long source video (stream VOD, podcast, gameplay recording), uses Whisper + an LLM (Nano-GPT) to find complete story arcs, cuts them into clips, reframes them to 9:16 vertical, burns in animated captions, and can add editor FX (punch-in zooms, split-screen facecam, face-tracked panning), B-roll overlays, music, SFX, and more — while optionally adding TTS voiceover (currently only in the dormant campaign engine; see §14).

Two workflows are reachable from `main.py`:

- **Mode 1 — FIND VIRAL MOMENTS**: the AI picks complete, self-contained moments from a long video.
- **Mode 2 — SHORT-FORM REFORMAT**: the whole chosen span becomes one 9:16 short-form edit, with no moment picking.

The former Campaign / Whop engine (PDF brief, live web search and fact-checking, vision-catalogued asset overlays, TTS, multi-clip sequences) still exists in `modes.py` as `run_whop_mode()` and `run_extras_mode()`, but it is **not reachable from `main.py`** and is treated as dormant/experimental. Its reusable capabilities are offered as optional extras inside both modes (B-roll/overlays, music bed, SFX, meme sounds; TTS is selectable but inert in Modes 1/2).

Design rules that must not be broken:

- **Zero deletions of behaviour**: existing behaviour is preserved; new behaviour is opt-in and user-gated where possible.
- **Every NEO option has a documented default** in `core.NEO_DEFAULTS`; read it with `core.neo(design, key)`.
- **The summary screen IS the confirmation.** Pressing Enter on the summary renders immediately.
- **Never ship a desynced render.** See the fallback ladder in §5.7.
- The primary user is a content creator: clips must not break, hooks must land, cuts must not split sentences, renders must not crash.

## 1. Environment

| Item | Value |
|---|---|
| OS | Developed and tested on Zorin OS (Ubuntu-based); Python code also runs on Windows |
| Python | 3.x; CI tests 3.12 and 3.13 |
| ffmpeg | 6.1.1 system build on the original machine, libass enabled; ffmpeg and ffprobe must be on `PATH` |
| LLM | Nano-GPT, OpenAI-compatible subscription API |
| Default text model | `deepseek/deepseek-v4.1-flash-1017` (`core.DEFAULT_TEXT_MODEL`) |
| Default vision model | `deepseek/deepseek-v4.1-flash-1017` (`core.VISION_MODEL`, same ID) |
| API key | env var `NANOGPT_API_KEY`; no hardcoded fallback (`core.API_KEY`) |
| Python deps | `requests`, `numpy`, `faster-whisper` (`requirements.txt`) |
| Optional deps | `pypdf`, `playwright` (+ `playwright install firefox`), `pyttsx3`, `edge-tts`, `opencv-python` (`requirements-optional.txt`) |
| Typical source | 1280x720 @ 60fps h264; delivery 1080x1920 |

`core.get_subscription_text_model("flash"|"reasoning")` queries the model list and falls back to `DEFAULT_TEXT_MODEL`. `core.probe_gpu_capabilities()` runs at startup and reports the verified hardware encoder plus CUDA device count; it never assumes a GPU exists because a version string says so. `core.load_whisper()` imports `faster_whisper` lazily, so the modules import and tests run without loading Whisper.

Agent/testing note: `NANOGPT_API_KEY` is normally unset in CI or agent environments, so real LLM calls cannot be made there; fake `core.nano_gpt_chat` (or the planner wrapper) to exercise AI paths in tests.

## 2. File map and folder layout

| File | Top-level size (~) | Responsibility |
|---|---|---|
| `main.py` | 3 functions | CLI, menu, project switching, dispatch to Modes 1/2 |
| `core.py` | 1 class, ~100 functions | Config, `Project` system, Nano-GPT client, ffmpeg/Whisper helpers, caches, pause/scene detection, face detection and tracking, PDF/web/TTS, loudness/QA, NEO defaults, preset files |
| `modes.py` | ~103 functions | Both modes, question flows, preset library and summary loop, clip finding, boundary repair, dead air, cold open, review/resume, render orchestration, deliverables, dormant campaign engine |
| `studio.py` | ~47 functions | ASS caption engine, layouts/crop chains, vision frames and planners, split screen, zoom/FX planning, overlays, audio filter graphs, SRT writer |
| `Credits Template.txt` | 5 lines | Watermark credit text; only line 1 is used |

Dependency order: `main -> modes -> studio -> core`. `core` imports no sibling. `modes.py` and `studio.py` use `from core import *` plus explicit imports for underscore-prefixed names, because `import *` skips them.

Project folder layout:

```text
projects/<Project Name>/
    project.json          saved state; merged on every save (atomic write)
    clips/                source videos
    assets/               logos, stickers, B-roll images, GIFs, clips
    assets/<kind>/        per-project overrides for sfx, meme, music, voices, broll
    brief/                optional PDFs, notes.txt, *.md
    analysis/             cache: transcripts/, facecam/, frames, blueprints,
                          asset_descriptions/
    renders/<tag>/        Clip_XX_<hook>.mp4, .srt, post copy, clip_manifest.json,
                          render_settings.json, _render_progress.json, Vision_Frames/
    presets/              optional per-project preset overrides
```

Global folders:

```text
data/luts/         data/music/       data/sfx/        data/meme/
data/voices/       data/broll/       data/models/     (YuNet + Haar model cache)
presets/           user-saved preset JSON files (gitignored, .gitkeep tracked)
```

`ensure_directories()` creates `projects/`, `presets/` and the seven `data/` sub-folders on startup. All media under `data/` is gitignored; only `data/README.md` and `data/.gitkeep` are tracked. Constants: `P_CLIPS`, `P_ASSETS`, `P_BRIEF`, `P_ANALYSIS`, `P_RENDERS`, `P_STATE` (all in `core.py`).

`BASE_DIR` is the directory containing the program, not the current working directory. Temp files, ASS files, and `run_ffmpeg(cwd=BASE_DIR)` all resolve against `BASE_DIR`.

## 3. The two modes

### Mode 1 — FIND VIRAL MOMENTS (`modes.run_viral_mode`)

The AI picks the best complete story arcs from a long video. Each clip is repaired to start on a spoken word and end on a finished sentence, then rendered as a standalone vertical clip. After the preset flow the mode transcribes, detects pauses and (if dead air is on) visual transitions, optionally detects layout/frames for FX, runs web fact-check when enabled, finds and dedupes clips, runs the review screen, sentence-snaps, renders, and emits deliverables.

### Mode 2 — SHORT-FORM REFORMAT (`modes.run_short_mode`)

The whole chosen span is converted to 9:16. No moment selection, no clip search. Captions, hook, reframing, dead-air trimming, and FX are identical to Mode 1 because the render is delegated to `render_viral_clips()` with a single synthetic clip whose `start_time`/`end_time` are the local span (`0.0` to `total_duration`, or a user-trimmed shorter section when the edit exceeds 3 minutes and the user picks a shorter section).

Critical constraint: **Mode 2 must stay a 9:16 reformat of the whole video regardless of source aspect ratio.** Do not turn Mode 2 into a moment finder, do not letterbox a landscape source into 9:16 with bars, and do not skip it for landscape input.

Both modes share `emit_deliverables()` and the render layer. The campaign engine is dormant but intact; see §14.

## 4. Preset-first flow (the UI contract)

`modes.prompt_preset_or_custom(mode_label, project, mode, initial_ai)` is the primary design flow. It returns `(design, ai_settings, extras)` on accept, or `(None, None, None)` on cancel.

### 4.1 Built-in presets

`modes._PRESET_DESIGNS` contains seven presets, all 9:16 vertical:

| Key | Name | Summary |
|---|---|---|
| 1 | TikTok / Reels / Shorts | Full-screen centre crop (mode 1), 3-word karaoke captions, outlined two-tone hook banner, broadcast master |
| 2 | Commentary | Blurred canvas (mode 2), 2-word duo captions, position 3, clean white hook, broadcast master |
| 3 | Podcast | Blurred canvas, 2-word captions, no hook banner, dead air on, broadcast master |
| 4 | Podcast multi-cam | Centre crop, 2-word captions, no hook banner, `split_dynamic` with AI cam windows, podcast facecam mode, divider line, dead air on |
| 5 | Commentary with Face | Centre crop, 3-word captions, hook banner, `face_track=True`, facecam mode |
| 6 | Commentary with Face Cam | Centre crop, 3-word captions, hook banner, `split_dynamic`, `face_track=True`, gameplay facecam mode |
| 7 | Commentary no Face | Centre crop, 3-word captions, clean white hook, no face tracking, no webcam box |

`_preset_design(key)` returns a deep copy so a render cannot mutate the library. `apply_neo_defaults()` fills the missing NEO keys with deep-copied defaults.

### 4.2 Flow keys

After choosing a preset, `prompt_watermark()` runs once (and again if the preset is changed with `[p]`). Then the summary loop accepts:

- `Enter` — accept and render.
- `e` — edit a group: 1 Layout, 2 Captions, 3 Colour and finish (theme, grade, blur, LUT, grain), 4 Audio, 5 Editor FX, 6 Watermark.
- `a` — advanced settings: 1 AI settings, 2 Encoder, 3 Visual polish, 4 Deliverables and workflow, 5 Cold Open and keyword highlighting, 6 Face tracking, 7 Web fact-check, 8 Back.
- `x` — extras picker: 1 B-roll/overlays, 2 Music bed, 3 Sound effects, 4 Meme sounds, 5 TTS voiceover. Enter means none, `a` means all, or a list like `1,3,4`.
- `p` — pick another preset. Extras are reset (with a notice) and the watermark prompt runs again. If the newly chosen preset is a file with saved `ai_settings`, those are applied over the current AI settings.
- `s` — save the current design + AI settings to `presets/<safe_name>.json`; prompts for a name (defaults to the current preset name) and asks before overwriting. `save_preset_file()` drops `_`-prefixed keys and non-JSON-serialisable values.
- `q` — quit without rendering.

When a preset is loaded from a file (`[f]` in the preset menu), `_ask_preset_choice()` merges the loaded design **over preset 1's complete design** (`base = _preset_design("1"); base.update(design)`), applies `apply_neo_defaults()`, and returns its saved `ai_settings`. `prompt_preset_or_custom()` then overlays non-`None` values from those loaded AI settings onto the default AI settings for the mode.

### 4.3 Preset files

`core.list_preset_files(project_root)` searches `<project>/presets/` first, then the global `presets/`; a project file with the same filename shadows the global one. Files are plain JSON; sub-directories and hidden files are not scanned.

`core.save_preset_file(path, design, ai_settings, name, description)` writes:

```json
{
  "preset_name": "TikTok",
  "description": "Centre crop, 3-word karaoke captions, hook banner.",
  "saved": "<PII type="DATE" id="28"/> 14:23:11",
  "design": { "...": "..." },
  "ai_settings": { "...": "..." }
}
```

`core.load_preset_file(path)` accepts both the wrapper shape and a legacy raw config whose top-level keys are design keys. It normalises the `cold_open` / `strict_hook` aliases so a preset saved before the merge still activates the whole hook engine: if one is true and the other key is absent, the other is set to true.

## 5. Render pipeline

```mermaid
flowchart LR
    A[source video + seek] --> B[layout / crop]
    B --> C[dead-air cut + cold-open prepend]
    C --> D[editor FX: zoom / split]
    D --> E[overlays]
    E --> F[_pre_ass_chain: J-Cut tpad, mattes, LUT, grain]
    F --> G[ass captions]
    G --> H[encode + audio mux]
```

Captions are burned after layout, editor FX, overlays and the pre-ASS chain (J-Cut tpad, mattes, LUT/grain), so they can never be blurred or covered by an overlay.

### 5.1 Graph and label conventions

- `studio.compose_viral_vf()` returns a plain `-vf` chain for `fx_mode: none`. For `split_full`, `split_dynamic` and `zoom`, it returns a labelled graph ending in `[fxv]` feeding `ass=`.
- `studio.compose_viral_vf_with_overlays()` re-labels the base as `[vbase]`, appends the overlay chains, and ends with the base's `ass=` pass producing `[vout]`. When there is nothing to overlay it returns the base graph verbatim, so the no-overlay path stays byte-identical.
- `studio.build_overlay_chains()` hands off as `[vov]`, not `[vout]`, because the ASS pass still has to run. Naming it `[vout]` here creates two producers for one label and ffmpeg rejects the graph.
- `studio._vf_onto_label(vf_filter, label)` replaces `[0:v]` with a new label, or prepends one, and appends an output label when the graph does not already end with one; the renderer uses it to feed the ASS graph from the dead-air cut label `[vdcut]` or from `[0:v]`.
- The dead-air graph `build_dead_air_filter()` produces `[vdcut]` and `[adcut]`; when present the audio chain's `[0:a]` is rewritten to `[adcut]`.
- `split_screen_chains()` inside `compose_viral_vf()` uses local labels; for `split_dynamic` without planned windows it falls back to a full-time split and prints a warning.
- Every extra ffmpeg input is appended with its own args list (`audio_extra`, `ov_inputs`, `hook_input`); input indices are computed by counting `-i` occurrences.

### 5.2 crop_mode (layout)

| Value | Name | Notes |
|---|---|---|
| `"1"` | Full-screen centre crop | The only mode where face tracking applies |
| `"2"` | Blurred background canvas | Source fitted, blurred fill behind |
| `"3"` | Darkened cinema canvas | Source fitted, dark/desaturated fill behind |
| `"4"` | Mid-zoom 4:3 framing | Blurred canvas plus centre crop |
| `"5"` | Landscape 1920x1080 | UNREACHABLE from the UI: `_pick_layout()` accepts only 1-4 |

### 5.3 fx_mode (editor FX)

| Value | Meaning |
|---|---|
| `none` | No editor FX (baseline) |
| `zoom` | Punch-in zooms at planned moments |
| `split_full` | Facecam split-screen for the entire clip |
| `split_dynamic` | Facecam split-screen only inside planned `cam_windows` (falls back to full-time split if no windows are planned) |

`split_full` showing the split at all times is intended, not a bug. With no planned windows the log says: "No facecam windows planned — using full-time split screen."

### 5.4 Zoom styles

- `hard` — instant punch-in and punch-out. Implemented as a `crop` with time-dependent `x`/`y` on the layouted canvas plus an `overlay` gated by `enable='between(t,a,b)+...'`. Verified working.
- `smooth` — **CURRENTLY BROKEN.** The `zoompan`-based branch (`_smooth_zoompan_chain`) renders without error but the punch-in never becomes visible inside the planned zoom moments. `compose_viral_vf()` detects `zoom_style == "smooth"`, prints a loud warning, and falls back to the HARD path. `_pick_editor_fx()` also forces HARD and tells the user. Nothing crashes; the user gets hard zooms.

`ZOOM_LEVELS = {"1": 1.20, "2": 1.35, "3": 1.50}`, default 1.35. `HOOK_ZOOM_SECONDS = 3.0`; `ensure_hook_zoom()` injects a zoom window at 0.0 when the cold-open engine is on, `fx_mode` is `zoom`, and nothing already covers the first 3 seconds.

### 5.5 Overlays and audio

- B-roll overlays are planned by `plan_broll_overlays()` from transcript, brief, user instruction and vision context when the B-roll/overlays extra is active (`design["_use_assets"]`). `confirm_overlay_settings()` asks per asset whether to blur behind it and whether it enters hard or smooth.
- The audio graph is `build_viral_audio_chain()` → `_build_base_audio_chain()` + `_add_music_bed()` + `_add_sfx_cues()`. See §9. When nothing audio-processing is enabled it returns `([], None, [])` and the renderer uses the plain `-vf` path.
- ASS captions are written to a temporary `temp_subs_<uuid>.ass` in `BASE_DIR` and removed in a `finally` block.

### 5.6 Header and temp files

`render_settings.json` is written into the render folder before rendering (Mode 1 stores `design` with `default=str`, `ai`; Mode 2 stores scalar design keys, `ai`, `mode`, `preset`). Mode 1 writes `TikTok_Reels_Post_Copy.txt`; Mode 2 writes `Short_Form_Post_Copy.txt`.

### 5.7 Render fallback ladder

For each clip the renderer tries:

1. The planned command (cuts, hook, audio chain, overlays, captions).
2. Same graph with safer encode args (libx264 veryfast, crf 23, yuv420p, aac 192k).
3. **Plain cut fallback**: drops the cut graph and audio edit. `plain_design["audio_edit"] = "none"`, `plain_total = max(1.0, et - st)`, captions rebuilt from `slice_words(all_words, st, et, et - st)` with `time_offset=0.0`, face crop rebuilt contiguous for `[seek, seek + (et - st)]`, rendered with `-vf`. Recovered clips are tagged `_render_mode = "plain"`, `_hook_local = None`, `_srt_offset = 0.0`, and `_final_words` set to the plain words.
4. Delete the output file, mark the clip failed, and continue with remaining clips. The batch reports failures; it never ships a desynced file silently.

Exit codes `-9`/`137` are reported consistently as "killed by the system (out of memory)".

## 6. Trim timebase

Trimmed ingests (a pre-ingest trim window chosen before transcription) use a single consistent **local transcript timebase**:

- Transcript, `all_words`, pause spans, scene-change times, clip `start_time`/`end_time`, and Mode 2's synthetic clip span (`span_start = 0.0`, `span_end = total_duration`) are all local to the trimmed window.
- Transcript cache path: `<project>/analysis/transcripts/<name>__<whisper>_<lang>_<start:.2f>-<end:.2f>.json` (the 2-decimal trim key avoids collisions between nearby windows).
- `load_pauses()` / `load_scenes()` detect on the full source video, then shift spans into trim-local time and clip them to `[0, limit]`. Cached entries carry `"timebase": "trim_local_v2"`; caches without that marker are recomputed. `load_scenes()` is what makes the dead-air "never cut through a transition" rule reachable.
- `render_viral_clips()` seeks the source at `t0 + st` where `t0 = ingest.trim_start`. The cold-open teaser input gets its own input seek and adds `trim_start` to the local `prepend` window: `-ss (t0 + prepend[0]) -t (prepend[1] - prepend[0])`.
- `extract_vision_frames()` receives `seek_args` (`-ss trim_start -t span`) so frame timestamps and the manifest use the same local timebase.
- Face-tracking cache filename includes the trim window and detection runs on `[trim_start, trim_end]`. Pause/scene frame extraction and vision frames follow the same rule.

## 7. Face tracking

- `core.detect_face_centres(media_path, sample_fps=2.0, max_samples=None, start=0.0, end=None, ...)` uses OpenCV YuNet `FaceDetectorYN` at about 2 samples/sec. `max_samples` defaults to `None` — every sampled frame in the span is processed; there is **no 450-second sample cap**. It returns 5-tuples `(t, cx, cy, w, h)` in normalised 0-1 source coordinates. `multi_face_ok=True` keeps every face for podcast mode; otherwise only the largest.
- Models download on demand into `data/models/` (`YUNET_URL`/`YUNET_FILE`, Haar fallback `HAAR_URL`); without `opencv-python` face tracking is skipped.
- `core.smooth_face_track(samples, window=7, deadzone_frac=0.035)` turns raw detections into calm `(t, cx, cy)` triples: median filter (not a mean) so detector wobble disappears without smearing a real move, then a deadzone that holds the frame still while the speaker is still.
- `core.build_face_track_filter(track, src_w, src_h, out_w=1080, out_h=1920, clip_start=..., clip_end=...)` turns the track into an ffmpeg `crop` expression. It returns `None` when there is nothing to follow; the caller then keeps the static crop. The expression is a flat sum of ramps, so nesting depth is O(1) regardless of track length. `MAX_TRACK_POINTS = 80` is the point budget; `MAX_EXPR_TERMS = 900` and `MAX_EXPR_DEPTH = 20` are structural ceilings re-checked before returning. It accepts 5-, 3- and 2-tuples via `_track_triples()`, rebases absolute source times to clip-local time, re-pins the first and last positions to the real targets after smoothing, and returns a plain static `crop=w:h:x:0` for a single usable sample.
- `core.prepare_face_tracking(video_path, design, project, safe_video_name, trim=None)` caches the track at `analysis/facecam/<safe>__full.json` or `<safe>__trim_<start:.2f>-<end:.2f>.json`, keyed by file signature + trim metadata, and stores `_face_track`, `_face_src` and `_face_crop` on the design. Progress is kept as the track, not one frozen expression, because each clip has a different timestamp.
- **Gating**: panning must follow the face only in crop_mode `"1"`. Canvas styles 2/3/4 must never pan. Enforced in `studio.compose_viral_vf()`:

  ```python
  face_crop = fx.get("_face_crop") if crop_mode == "1" else None
  ```

  Verified empirically: modes 2/3/4 produce identical output with and without a face crop; mode 1 changes.

- **Retiming through edits**: in `render_viral_clips()`, when dead-air cuts and/or a cold-open teaser are active, `modes._retime_face_track_for_edits(track, st, et, dead_plan, hook_local, trim_start, total_out)` maps absolute-source face-track samples onto the edited output timeline: teaser samples play at output 0..hook_dur, body samples play after the teaser compacted by removed cuts, samples strictly inside a removed cut are dropped, and samples outside the clip are ignored. If the retimed list is empty, the renderer falls back to the contiguous clip crop (`build_face_track_filter(..., clip_start=seek, clip_end=seek + (et - st))`). The plain fallback rebuilds the contiguous crop with `audio_edit="none"` and `time_offset=0`.

## 8. Clip finding, boundaries, cold open, dead air, resume

### 8.1 Clip finding

- `find_viral_clips()` uses `_clip_story_prompt()`, which demands complete stories, `payoff_time`, `end_time` on a spoken sentence, and `start_time` on a spoken word. `strict_hook=True` adds the 3-second hook rule: start on the claim, not the wind-up. Prompts end with `core.JSON_CONTRACT`.
- Long transcripts are scanned in overlapping windows by `_scan_chunks_for_candidates()`: 24,000-character chunks with a 2,000-character overlap. The single-pass path still truncates to 35,000 characters, which is why the chunk scan exists.
- `repair_clip_boundaries(clip, all_words, pauses, min_l, max_l, total_duration, text_model, index, strict_hook)` runs A5 → A3 → A4:
  - extend a non-sentence end to the next sentence end within `max_l + SENTENCE_OVERRUN_GRACE`;
  - if the payoff is within 1s of the end, extend to `payoff + 2.0` capped at `st + max_l + grace`;
  - anchors the start to the nearest speech onset (pause end within 1.2s);
  - `pad_start_without_bleed()` always runs: it pulls a mid-word start back to the word's start and pads head air (0 in strict mode, default 0.4s otherwise) without bleeding into the previous word;
  - `snap_end_to_sentence()` picks a sentence-ending boundary with `hi = st + max_l + SENTENCE_OVERRUN_GRACE`, preferring boundaries that give at least `min_len`; when `payoff` is set it picks the first fitting boundary at/after the payoff;
  - tail pad (default 0.5s, capped to 0.2s in strict mode) never bleeds into the next word and is clamped to `st + max_l + grace`;
  - if the clip is still shorter than `min_l`, it is extended to `min_l` and re-snapped; a final `next_sentence_end` check extends within the same room budget and absolute end is clamped to `total_duration` and `st + max_l + grace`.
- `SENTENCE_OVERRUN_GRACE = 2.5` lets a sentence finish rather than be guillotined while keeping `max_l` a budget — the end never runs past `st + max_l + grace`.
- `dedupe_clips()` drops a clip that overlaps an earlier, better one by at least 35% of the shorter clip.
- `sanity_clip_count()` caps an impossible request (`total_duration // (min_len * 1.2)`).
- `snap_clips_to_sentences()` nudges AI-chosen boundaries onto word edges within 1.2 seconds, expanding only, never breaking the minimum length (`min_len`, floored at 1.5s).

### 8.2 Review before rendering

`review_clips()` shows every planned clip with its transcript and hook, then accepts:

- Enter — accept all and render.
- `e` — edit a clip's times or hook. Times are validated (`0 <= start < end <= total_duration`, and `min_len <= length <= max_len` when set); an invalid entry is rejected with a message. A `payoff_time` that falls outside the new window is cleared.
- `p` — print the transcript around a clip.
- `r` — ask the AI to re-pick one clip (`_re_pick_one_clip()` validates the returned bounds and min/max length; a rejected re-pick leaves the old clip).
- `d` — delete a clip (at least one clip is kept).

### 8.3 Cold open / hook

- `core.cold_open_engine(design)` is the single source of truth. It returns True when either `cold_open` or `strict_hook` is set. The UI asks once and sets both keys to the same value.
- `pick_cold_open_hook()` builds a menu of sentence-complete candidates from `_sentence_spans()`, filters them by `_cold_open_ok()` separation, and asks the AI to pick the most enticing one. It falls back to `_heuristic_cold_open()`, which scores candidates with `_hook_quality()`.
- The payoff itself is often the best hook. `pick_cold_open_hook()` receives `payoff_local` and `payoff_sentence` so the AI knows which line is the reason the clip exists.
- `retime_words_for_cold_open()` builds the caption word list for the edited timeline: teaser first, then the clip body, compacted by dead-air cuts.
- The teaser is fed from its own seeked input appended last, so peak memory drops and every precomputed input index stays valid. Its `-ss` adds the ingest `trim_start`.

Constants: `COLD_OPEN_MIN = 1.0`, `COLD_OPEN_MAX = 12.0`, `COLD_OPEN_PREFERRED_MAX = 8.0`, `COLD_OPEN_SCAN_MAX = 30.0`, `COLD_OPEN_FALLBACK_SCAN = 45.0`, `COLD_OPEN_MIN_SEPARATION = 8.0`.

### 8.4 Dead air

`build_dead_air_plan()` never removes the creator's intentional pauses:

1. A pause is a candidate only if the original pause is at least `min_original` (default 1.10s).
2. It never removes the whole pause; `keep_head` and `keep_tail` (default 0.30s each) survive.
3. A pause containing or adjacent to (`guard=0.35s`) a detected visual transition is skipped, unless the pause exceeds 9s in strict mode.
4. Speech is never destroyed: a cut that would cover a word starting inside the gap is shrunk to stop 0.15s before that word (or dropped if nothing safe remains), even in strict mode.
5. Never cut at the very start/end of the clip (`edge_keep=0.15`), and cut entries are always clamped inside `[clip_start, clip_end]`.
6. A cut that would remove the entire clip is skipped. Overlapping cuts are skipped. `max_cuts=40`, `min_gap=0.45`.

Strict mode (used when the cold-open engine is on) guarantees surviving silence sits in the 0.5s-9s window: `min_original=0.5`, `keep_head=keep_tail=0.25` (0.5s residual), `edge_keep=0.04`, `min_gap=0.05`, `max_cuts=200`; pauses over 9s are force-cut regardless of edges, transitions, or `min_gap`.

`build_dead_air_filter(plan, clip_start, fps, prepend, prepend_idx)` emits the matching video `trim`/`concat` (label `[vdcut]`) and audio `atrim`/`concat` (label `[adcut]`) graph. `output_duration_after_cuts()` predicts the edited length; `removed_before()` and `retime_words_after_cuts()` support caption retiming.

### 8.5 Resume, skip, and progress schema

`_render_progress.json` in each render folder records:

```json
{
  "done": { "1": "Clip_01_Hook.mp4" },
  "failed": { "2": true },
  "total": 3,
  "signatures": { "1": "<sha1 of st|et|hook>" }
}
```

- `_read_progress()` validates shape and key types; missing, unreadable or malformed files print one short warning and yield fresh defaults. Never raises.
- `_write_progress()` writes atomically (temp file in the output folder + `os.replace`), OSError-safe.
- `_set_progress_total(out_dir, total)` records how many clips the batch expects so finished batches can be told apart from interrupted ones.
- Per-clip signature is `sha1(f"{st:.3f}|{et:.3f}|{hook_title}")`. On resume a completed clip is skipped only if the file exists and either no signature was recorded (legacy) or the signature matches the current edit; otherwise it is re-rendered.
- Skip/resume checks run **before** any planning, frame extraction, or temp-file work, so a skipped clip costs nothing.
- `find_resumable_render(project, source_tag)` picks the newest render folder that has completed clips and is unfinished (has failed clips, or has an integer `total` greater than completed count). Finished batches and legacy folders without `total`/`failed` are not offered. When `source_tag` is given, only folders named `source_tag` or starting with `source_tag + "-"` are considered.
- `_already_rendered(out_dir, filename)` checks the current folder and earlier sibling render folders for the exact filename and returns a path **relative to `out_dir`** (so `join(out_dir, result)` finds it).
- On resume, Mode 1 restores the design/ai settings saved in that batch's `render_settings.json`; `project.save_state({"last_render": render_tag})` keeps the resumed folder as the project's last render (atomic merge, see §8.6).

### 8.6 Project state

`Project.save_state()` **merges** partial updates into `project.json`. A key explicitly set to `None` is removed; `root` is never serialised; `updated` is refreshed unless supplied. Writes are atomic (temp file + `fsync` + `os.replace`). `load_state()` quarantines a corrupt/non-object `project.json` to `project.json.corrupt` and continues with empty state. `create_project()` suffixes an existing folder with `-2`, `-3`, … so `--new` always creates a fresh project. Importing a source video into a project prompts before overwriting an existing same-named clip.

## 9. Captions, layouts, vision and editor FX

### 9.1 Caption modes

| Value | Name | Behaviour |
|---|---|---|
| 1 | 3-word karaoke | Grouped 3-word lines, active word scales and colours |
| 2 | 1-word pop | One word at a time, aggressive |
| 3 | 2-word duo | Grouped 2-word lines |
| 4 | Boxed pill | Grouped lines in an opaque box |
| 5 | Paragraph karaoke | Static 1-2 lines, base text white, spoken word turns accent gold |
| 6 | Minimal shadow | White text, soft shadow, active word gold |

Hook styles: 1 two-tone outlined, 2 dark banner, 3 clean white, 4 none.

Caption positions: 1 lower third, 2 centre, 3 below centre.

Watermark positions: 1 top-right, 2 mid-right, 3 mid-left, 4 bottom. Watermark styles: 1 subtle/translucent, 2 solid white, 3 boxed pill, 4 bold outline.

### 9.2 ASS engine safety

`build_ass_subtitles(ass_path, clip_words, clip_duration, top_hook_title, design, landscape, time_offset=...)` applies safe defaults for missing design keys (`color_theme`, `caption_mode`, `hook_style`, `caption_pos` fall back to preset-1 values), so an empty `design` dict does not raise. It writes styles `TopHook`, `WordCaptions`, `ParaCaptions` and `Watermark` (`ASS_KNOWN_STYLES`).

Guards protecting the output:

- `_clamp_caption_overlaps()` prevents two spoken-caption lines from being visible at the same instant. It trims the earlier line to the next line's start and drops zero-length duplicates.
- `_dedupe_caption_events()` collapses identical `(style, text)` spoken events whose times overlap.
- `_assert_ass_styles_defined()` raises instead of letting libass fall back to its built-in Default style at bottom-centre. That fallback is what produces the "extra caption at the bottom" symptom.

Keyword emphasis: `pick_keyword_words()` chooses emphasis words with the AI (at most 4) or a deterministic longest-non-stopword fallback; `keyword_style` is `off`, `scale`, `color` or `box`. `HIGHLIGHT_COLOR` is the amber used for colour mode. In `build_ass_subtitles()`, keyword starts are shifted by the same `time_offset` as the caption timestamps, so L-Cut captions still match their keywords. In paragraph modes 5/6, a keyword pop resets colour, scale (`\fscx100\fscy100`) and border (`\bord1`) after the token so the pop never leaks onto following words.

Caption modes 5 and 6 keep the base text white (`primary`) and turn only the active word accent gold; this was previously inverted.

### 9.3 Layout chains

`build_vf_filter()` returns the single-input `-vf` chain; `layout_chain()` returns the labelled `-filter_complex` version of the same layouts.

`_bg_blur_chain(cinema, landscape, method)`:

- `optimized` — downscale to 180x320 (portrait) or 320x180 (landscape), `boxblur=10:2`, upscale bilinear.
- `classic` — full-canvas `boxblur=30:5` (cinema) or `boxblur=25:5`.

Both branches apply the cinema darkening/desaturation grade when `cinema=True` (previously the optimized branch ignored it, so crop mode 3 rendered identically to crop mode 2). The `face_crop` branch builds its chain as a list of non-empty parts (it used to concatenate a trailing comma and emit `...setsar=1,,ass=...`, which ffmpeg rejects with "No such filter: ''").

### 9.4 Vision frames and layout detection

- `extract_vision_frames(video_path, frames_dir, interval=2.0, height=720, seek_args=None)` saves 720p screenshots, one per 2 seconds by default. It burns a `T=<seconds>s` timecode with `drawtext` when available and writes `frames_manifest.json`. Existing frames and manifest are reused across runs.
- `select_frames_in_window()` picks up to 8 frames inside a clip window, evenly subsampled.
- `words_to_timed_lines()` produces `[12.4s-15.2s] word word ...` lines for prompts.
- `detect_video_layout()` asks vision for `has_facecam`, `cam_box` as `[x, y, w, h]` fractions, `cam_type`, `corner`, `size`, `shape` and `roi_hints`. It validates the box and clamps it into the frame. A successful result is cached as `Vision_Layout.json`; a vision/parse failure sets `layout["detection_error"] = True` and is **not** cached (so a transient failure is never remembered as "no facecam").
- `confirm_detected_layout()` lets the user accept, override corner/size, or declare there is no facecam.

### 9.5 Split screen

`split_screen_chains()` builds a full-bleed split with no black pillars:

- Portrait: main content cover-fills the top region; the facecam or avatar is cover-blown-up into the bottom region.
- Landscape: main content cover-fills the left region; the cam fills the right pillar.

`_main_box()` handles large side overlays (VTuber models, half-frame avatars) by showing the complementary side in the main panel so the avatar is not shown twice. Small corner cams keep the full frame in the main panel.

`auto_cam_frac()` returns 0.55 for a VTuber model or a large cam, 0.45 for a tiny cam, and 0.50 otherwise. `resolve_cam_frac()` honours `split_ratio`: `auto`, a percentage, or `35`. `FACECAM_SIZE_FRACS` defines small/medium/large fractions.

### 9.6 Zoom, mattes, divider, LUT and grain

- `_zoom_xy_exprs()` builds the hard-zoom crop x/y expressions. A zoom may carry a precise `point` `[x, y]` or a coarse `target` (`center`, `left`, `right`, `top`, `bottom`, `facecam`). Crop width and height are fixed; only x/y are per-frame. `point` offsets are evaluated against `iw`/`ih` of the input fed to the zoom crop — the already-layouted/cropped canvas — while the vision planner measured the point on a **full-frame** screenshot. That mismatch is a known limitation (§14).
- `_smooth_zoompan_chain()` exists and is used by the campaign engine, but the viral path bypasses it because smooth zoom is broken. See §5.4.
- `ensure_hook_zoom()` injects one zoom window starting at 0.0 when the cold-open engine is on, `fx_mode` is `zoom`, and nothing already covers the first 3 seconds.
- `_enable_expr()` joins windows into `between(t,a,b)+...`.
- `_divider_drawbox()` draws the adjustable gray boundary line between split panels.
- `_matte_drawboxes()` draws the 2.39:1 letterbox mattes. `matte_mode` is `off`, `all` or `gated` (gated to split windows).
- `_jcut_tpad()` delays video content by 0.5 seconds for a J-Cut.
- `_pre_ass_chain()` composes J-Cut tpad, mattes and `_neo_video_finish()` (LUT and film grain) immediately before the ASS burn. `_neo_video_finish()` returns an empty string when LUT and grain are off, so the graph is unchanged.

### 9.7 FX planning

- `want_vision_plan(design, fx_mode)` gates screenshot-based planning. `split_dynamic` always uses vision; `zoom` honours `design["zoom_vision"]`. Previously the user's "No" answer was stored but never read, so a vision request was still made per clip.
- `vision_fx_plan()` sends up to 8 timecoded frames plus the timestamped transcript, and asks for absolute-time `cam_windows` or `zooms`. It clamps results to the clip window and returns clip-local times. Zooms may carry a `point`.
- `plan_editor_fx()` is the transcript-only fallback. It plans cam windows or zoom targets from the words alone.
- `refine_zoom_points_with_vision()` is the optional assist pass (`zoom_vision_assist`): for each planned zoom, it opens the nearest timecoded frame and asks vision for the precise `[x, y]`.
- `as_float()` guards every model-supplied number before it reaches a filter graph.

## 10. Audio

`build_viral_audio_chain(design, total)` returns `(chains, out_label, extra_inputs)`. When nothing audio-processing is enabled it returns `([], None, [])` and the renderer uses the plain `-vf` path.

### 10.1 Base chain

`_build_base_audio_chain()` handles:

- **L-Cut**: `adelay=500:all=1` (`JCUT_LAG = 0.5`), so the voice lags the visual by 0.5 seconds.
- **Broadcast mastering**: a brown-noise room bed at `BED_VOLUME = 0.04`, `amix` with the voice, then `MASTER_CHAIN` (`compand` plus `loudnorm=I=-16:TP=-1.5:LRA=11`).
- **Music bed**: now layered on whenever a music file exists — **including L-Cut-only runs** (previously music was dropped on that early-return path). `_add_music_bed()` loops the file (`-stream_loop -1`), `atrim`s to the clip total, sets volume (`music_volume`, default 0.12) with fade in 0.6s / fade out 1.0s, and optionally ducks with `sidechaincompress` (threshold 0.05, ratio 8, attack 15, release 350) before `amix`. The music input index is `1 + extra.count("-i")`.

### 10.2 SFX cues

`_add_sfx_cues(design, chains, voice_lbl, extra, total, first_input_idx=1)` mixes timed SFX and meme sounds over the finished voice chain. Each cue is a real input, trimmed to its own length with `atrim`, volume-capped at `_sfx_ceiling` (default 0.70), delayed with `adelay`, and mixed with `amix`. An explicit `volume: 0.0` in a cue is honoured (only `None`/unparseable/NaN falls back to 0.85); the value is clamped to `[0, ceiling]`. Input indices are `first_input_idx + extra.count("-i")`, never list position. With no cues the inputs and chains are returned unchanged. `first_input_idx` exists so the campaign renderer can pass its own starting offset.

### 10.3 Campaign audio

`build_whop_audio_chain(design, audio_path, bed_idx, total, music_idx=None)` is the campaign-mode equivalent returning `(chains, out_label)`. In `execute_whop_render()`, SFX inputs are appended via `_add_sfx_cues(..., first_input_idx=base_inputs.count("-i"))`.

### 10.4 TTS and loudness/QA

- `generate_local_tts()` uses `edge-tts` at +5% rate, then normalises to 16kHz mono; if edge-tts fails it falls back to `pyttsx3`. Only the dormant campaign engine calls it.
- `measure_loudness()` uses `ebur128=peak=true` and parses the integrated LUFS line.
- `qa_loudness()` warns when a render is outside -16 to -13 LUFS.
- `qa_check_render()` verifies the file exists, is not suspiciously small, has a readable video stream, and is within 0.6 seconds of the expected duration.
- `emit_deliverables()` runs the QA gate and writes `.srt` sidecars and `clip_manifest.json` according to `srt_sidecar`, `clip_manifest`, and `qa_gate`.

## 11. Key constants

```python
# modes.py — clip boundaries
SENTENCE_OVERRUN_GRACE = 2.5

# modes.py — cold open / hook
COLD_OPEN_MIN = 1.0
COLD_OPEN_MAX = 12.0
COLD_OPEN_PREFERRED_MAX = 8.0
COLD_OPEN_SCAN_MAX = 30.0
COLD_OPEN_FALLBACK_SCAN = 45.0
COLD_OPEN_MIN_SEPARATION = 8.0

# core.py — face track expression
MAX_TRACK_POINTS = 80
MAX_EXPR_TERMS = 900
MAX_EXPR_DEPTH = 20

# studio.py
ZOOM_LEVELS = {"1": 1.20, "2": 1.35, "3": 1.50}
HOOK_ZOOM_SECONDS = 3.0
FACECAM_SIZE_FRACS = {
    "small": (0.22, 0.26),
    "medium": (0.30, 0.34),
    "large": (0.38, 0.42),
}

# core.py — audio / grade
JCUT_LAG = 0.5
BED_VOLUME = 0.04
GRADE_FILTER = "eq=saturation=1.15:contrast=1.05"
SHARPEN_FILTER = "unsharp=5:5:0.8:3:3:0.4"
HIGHLIGHT_COLOR = "&H0032E6FF"
OFFWHITE_ASS = "&H00D8D8D8"   # defined, unused by the caption engine
```

`core.NEO_DEFAULTS` has **57 keys** covering encoding, music/SFX, LUT/grain, deliverables, QA, dead-air, review, face tracking, cold-open flags (`strict_hook`/`cold_open`), and presentation keys (`crop_mode`, `caption_mode`, `hook_style`, `fx_mode`, `zoom_level`, `split_ratio`, `split_divider`, `asset_*`, etc.), including `_sfx_ceiling: 0.70`. Read them with `core.neo(design, key)`; `core.apply_neo_defaults(design)` fills missing keys with `copy.deepcopy` values. Add new options there, not as scattered `.get()` defaults. The `MAX_TRACK_POINTS = 80` cap is intentional; the old 450s detection sample cap was removed.

## 12. Key invariants

### 12.1 Deliverables / `_final_words` contract

When `render_viral_clips()` finishes a clip it attaches to the clip dict:

| Key | Meaning |
|---|---|
| `_render_total` | Exact rendered duration in seconds (rounded to 3 decimals) |
| `_hook_local` | `(start, end)` local hook window, or `None` |
| `_final_words` | The exact re-timed, AI-corrected words that drove the burned-in ASS captions |
| `_srt_offset` | Time offset applied to captions by `audio_edit_offset(design)` (0.0 for plain fallback) |
| `_render_mode` | `"normal"` or `"plain"` |

`emit_deliverables()` must use `_final_words` verbatim when present: it copies `_final_words`, uses `_render_total` as `base_duration`, uses `_srt_offset` (falling back to `audio_edit_offset(design)`), and applies that offset to SRT cue times. It must never re-derive dead-air cuts or hook retiming for a clip that carries `_final_words` — the words are the single source of truth shared with the burned captions. A legacy re-derivation path remains only for clips without `_final_words` (e.g. clips resumed from an older progress file where the clip was appended before being re-planned). `_expected()` for the QA gate likewise prefers `_render_total`.

### 12.2 Progress schema and resume

`_render_progress.json` = `{"done": {idx: filename}, "failed": {idx: true}, "total": int|null, "signatures": {idx: sha1}}`. All keys are strings of integer clip indexes. Writes are atomic; reads tolerate corruption with defaults. Resume skips only when the saved file exists and the signature matches (or is absent for legacy); finished batches are not offered; `find_resumable_render()` filters by source tag; skip checks run before planning; `_already_rendered()` returns a path relative to `out_dir`.

### 12.3 Preset loading

A loaded preset file is merged over preset 1's design, its saved `ai_settings` are applied, `apply_neo_defaults()` fills gaps, and loaded preset designs are deep-copied before merging. `[s]` saves `presets/<name>.json` skipping `_` keys; `[p]` resets extras. `cold_open`/`strict_hook` aliases are normalised on load.

### 12.4 Trim-local timebase

Mode 2 uses `span_start=0.0`, `span_end=total_duration`. Pauses/scenes are stored in local time with `"timebase": "trim_local_v2"` and shift full-video detections by `trim_start`; the trim cache key is 2-decimal; teaser input seek adds `trim_start`.

### 12.5 Face tracking

Cache key includes trim window (`__full.json` or `__trim_<start>-<end>.json`) and file signature; `detect_face_centres()` has no 450s sample cap; face crop applies to crop mode `"1"` only; retiming through dead-air/cold-open puts the teaser at 0 and compacts the body, with contiguous fallback on empty tracks.

### 12.6 Audio

L-Cut-only runs include the music bed; keyword starts are shifted by the caption `time_offset`; paragraph mode keyword pops reset colour/scale/border; `_add_sfx_cues(..., first_input_idx=...)` is used by the campaign renderer; explicit volume 0 is honoured.

### 12.7 Robustness contracts

- `extract_json(text, kind="object")` enforces the requested kind (`object` → dict, `array` → list), prefers the last complete fenced block, tolerates unclosed fences and case-insensitive info strings, and splices the outermost braces/brackets as a fallback.
- `nano_gpt_chat()` retries malformed HTTP-200 bodies (no choices/content) as well as transient 429/5xx and network errors, with linear backoff.
- `run_ffmpeg()` enforces `timeout` on both the plain (`subprocess.run(timeout=)`) and progress (`threading.Timer` + `proc.kill()`) branches; OOM exit codes -9/137 are reported with the same message in both.
- `main()` handles EOF/Ctrl+C at the menu and around mode runs.
- `create_project()` suffixes existing folders; `Project.save_state()` is atomic; corrupt state is quarantined to `project.json.corrupt`; source import into a project prompts before overwriting a same-named clip.

## 13. Testing recipes — read this before measuring anything

### 13.1 The ffmpeg time-seek trap

This has produced wrong conclusions multiple times. To sample a frame at time `t`:

```bash
# CORRECT — -ss AFTER -i (output seeking). Filters see real timestamps.
ffmpeg -y -v error -i FILE -ss 13.5 -frames:v 1 out.png

# WRONG — -ss BEFORE -i resets filter-internal t/in_time to 0.
ffmpeg -y -v error -ss 13.5 -i FILE -frames:v 1 out.png
```

With the wrong form, every sample reads t approximately 0, so every time-dependent filter looks frozen. If a measurement says a zoom or pan is not working, re-check this first.

### 13.2 PSNR comparisons are untrustworthy alone

PSNR between frames of a moving video is dominated by content change, not by the effect under test. Compare output-vs-output at the same timestamp, never frame-vs-next-frame within one file.

A more reliable, noise-free proxy is PNG byte size of a decoded frame. A 1.35x zoom shows less source detail, so the PNG is smaller. Static crop versus tracked pan can be proven by comparing sizes; identical files give identical sizes.

### 13.3 Proving a crop or pan expression really animates

Build a synthetic source whose luma encodes X: 0 at the left edge, 255 at the right. Then the mean luma of a cropped frame maps directly to the crop's x.

```bash
ffmpeg -y -v error -f lavfi -i "color=c=black:s=720x1280:d=10,format=gray" \
  -vf "geq=lum='255*(X/W)'" -c:v libx264 -preset ultrafast -crf 12 grad.mp4
```

Render, then read mean luma at several times with output seeking. A monotonic rise proves panning; a flat line proves the crop is frozen.

### 13.4 Rendering an isolated FX test

You do not need a full pipeline run. Build the graph directly from a saved `render_settings.json` and a tiny clip:

```python
import json, glob, sys
sys.path.insert(0, r"<path-to-Content-Studio-NEO>")
import studio, modes

design = json.load(open(glob.glob(
    "projects/<Project>/renders/*/render_settings.json")[0], encoding="utf-8"))["design"]
# A saved design carries the intended styling; a sparse {} would use preset-1 defaults.

modes.build_ass_subtitles(
    "/tmp/fx/T.ass",
    [{"word": "hi", "start": 0.5, "end": 1.0}],
    20.0, "T", design, False,
)

layout = {"has_facecam": True, "cam_box": [0.03, 0.68, 0.30, 0.30],
          "cam_type": "webcam_rect"}
plan = {"zooms": [{"start": 2.0, "end": 5.0, "target": "center"}],
        "cam_windows": [{"start": 1.0, "end": 4.0}]}
fx = {"fx_mode": "zoom", "zoom_level": 1.35, "zoom_style": "hard",
      "blur_method": "optimized", "strict_hook": False}

g = studio.compose_viral_vf("1", "T.ass", False, fx, layout, plan, fps=30.0)
```

Then run with a short test source you cut yourself (keep tests at 20 seconds or less — full renders are slow):

```bash
# make a 20s test source from your own footage
ffmpeg -y -v error -ss 60 -i SOURCE.mp4 -t 20 -c copy /tmp/fx/clip20.mp4

ffmpeg -y -v error -i /tmp/fx/clip20.mp4 -t 20 -vf "<graph>" -c:v libx264 \
  -preset veryfast -crf 23 -pix_fmt yuv420p OUT.mp4
```

Gotchas:

- Run with `cwd` set to the folder holding `T.ass`, because the `ass=` path is relative.
- `compose_viral_vf()` returns a plain `-vf` chain for `fx_mode: none`. For `split_full`, `split_dynamic` and `zoom`, it returns a labelled graph ending in `[fxv]` feeding `ass=...`; use `-filter_complex`, append `[vout]` (or call `studio._vf_onto_label()`), and map it.
- `compose_viral_vf_with_overlays()` returns a `-filter_complex` graph ending `[vout]` when overlays exist, otherwise the base graph verbatim.
- Do not strip the subtitle filter with a regex like `replace(",ass=T.ass","")` on a labelled graph; the leading comma eats the label separator and ffmpeg fails with "Filter not found". Build a real `.ass` file instead.
- `build_ass_subtitles()` tolerates a sparse or empty `design` via `.get()` defaults, but pass a complete design (reuse a saved `render_settings.json`) when you want the intended styling.
- For cache/trim tests, `extract_vision_frames()` accepts `seek_args` so timestamps stay in the transcript-local timebase.

## 14. Known limitations, remaining bugs, and hard-won lessons

### 14.1 Remaining limitations / known issues

- **Smooth zoom is broken and falls back.** The `zoompan` branch renders without error but produces no visible punch-in inside the planned window. `compose_viral_vf()` detects `zoom_style == "smooth"`, warns, and uses the verified HARD path; `_pick_editor_fx()` forces HARD. Do not "fix" this by removing the warning without re-testing real frames.
- **crop_mode `"5"` is unreachable.** `_pick_layout()` accepts only `"1"`–`"4"`; the landscape branch in `studio.py` stays dormant. Do not assume a user can select it.
- **TTS extra is inert in Mode 1 and Mode 2.** `apply_extras_choices()` sets `design["_use_tts"] = True` and prints "TTS voiceover selected", but `render_viral_clips()` never reads `_use_tts`; only the dormant campaign engine implements TTS. Selecting TTS in the normal flow currently has no effect beyond the flag. This is a real gap, not a feature.
- **The campaign engine is dormant/experimental.** `run_extras_mode()` and `run_whop_mode()` exist in `modes.py` but `main.py` never calls them (`run_extras_mode()` says so in its docstring). The extras picker itself is reachable via `[x]`; music, SFX, meme sounds and B-roll are applied in the normal render. Known remaining campaign limitations: the campaign inline overlay graph ignores blur/transition/direction styling, and campaign renders do not get the full viral deliverables suite. The old `prompt_design_options()` chain is reachable only from the campaign flow and is effectively dead code from `main.py`.
- **Vision zoom `point` fractions come from full-frame screenshots.** The planner measures `[x, y]` on a full-frame 720p screenshot, but `_zoom_xy_exprs()` applies the fractions to `iw`/`ih` of the zoom crop input — the already-cropped/layouted 9:16 canvas. Off-centre targets can therefore land away from the object the vision model saw.
- **`_source_owner` is write-only.** `prompt_watermark()` sets it (`"none"`, `"own"`, `"other"`) and nothing reads it.
- **`OFFWHITE_ASS` is defined but unused.** Paragraph modes use `primary` white for non-active words. If you change the off-white colour, change the caption engine, not just the constant.

### 14.2 Fixed issues and historical lessons (do not regress)

- **OOM and the safe fallback.** Rendering used to peak at ~6.5 GB and get OOM-killed on a 7.6 GB machine, then fall back to a variant that dropped the cut graph but kept the cut-timeline `.ass`, producing a video whose captions were completely desynchronised. Fixed by feeding the cold-open teaser from its own seeked input (lower peak memory), the encode-retry ladder, and the plain fallback that rebuilds captions with `time_offset=0` and tags `_render_mode="plain"`. Never silently ship a desynced render.
- **Input index discipline.** Indices into ffmpeg inputs are computed by counting `-i` occurrences, never by position in an args list. The teaser input is appended last so every precomputed index stays valid. The SFX and music code uses `extra.count("-i")`; counting list elements instead broke the graph when a room-tone bed was enabled.
- **`save_state` must merge.** Callers save partial updates such as `{"ingest_full": True}`; replacing the file erased `last_mode`, `last_render` and `last_design`. It now merges and writes atomically, and quarantines corrupt state.
- **The hook is the cold open.** These were once two separate questions. Now the UI asks once and sets both `cold_open` and `strict_hook`; `core.cold_open_engine(design)` is the single source of truth, and preset files are normalised on load. The hook does not have to be 2-3 seconds: it must not cut a sentence off, must be short and enticing, and can be the payoff itself from the middle or end.
- **Clip boundaries.** Two real complaints drove the boundary repair: clips ending mid-sentence and clips starting too late. `repair_clip_boundaries()`, `snap_end_to_sentence()`, `pad_end_without_bleed()`, `pad_start_without_bleed()` handle it, with `SENTENCE_OVERRUN_GRACE` as a bounded budget (`st + max_l + grace`), payoff extension that respects `min_len`, and the story prompt phrases "END_TIME MUST BE THE END OF A SPOKEN SENTENCE", "END ON THE PAYOFF, NOT AFTER IT", "START_TIME MUST BE THE START OF A SPOKEN WORD".
- **Trim-local transcript timebase.** Trimmed ingests used to mix absolute and local times between transcript, pauses, scenes, teaser seek, and face caches. Now everything downstream of transcription is local; pauses/scenes shift full-video detections with the `trim_local_v2` cache marker, the trim cache key has 2 decimals, the teaser seek adds `trim_start`, and face cache names include the trim window.
- **Watermark and credits.** `Credits Template.txt` line 1 only: `OG Creator - @  |  Clipped by - Leons Clips`. The user types only the creator NAME; the `@` is already in the text. Do not add a second `@`, do not use lines 2-4 (those are the extra disclaimer lines). `prompt_watermark()` runs once after the preset in both modes. Options: own content (watermark my handle), another creator's content (add the OG creator credit), or no watermark. It used to be asked only inside `_pick_captions`, so anyone accepting a preset shipped without a watermark.
- **ASS style fallback and duplicate captions.** libass does not error on an unknown style name; it substitutes its built-in Default style at bottom-centre, white. `_assert_ass_styles_defined()` validates every referenced style before writing. Whisper word timings are not perfectly contiguous, so one karaoke line can run past the next line's start and both get drawn; `_clamp_caption_overlaps()` trims the earlier line and drops zero-length duplicates, and `_dedupe_caption_events()` collapses identical overlapping `(style, text)` events.
- **Caption modes 5 and 6 colour inversion.** These modes used to colour the spoken word gold and the active word white; they now keep the base text white and turn only the active word gold, with keyword pop layered on top and reset after the token.
- **Optimized blur ignored cinema, and the `face_crop` double-comma crash.** The optimized branch of `_bg_blur_chain()` now applies the cinema grade so crop mode 3 differs from crop mode 2. `build_vf_filter()` builds its chain from non-empty parts so no `...setsar=1,,ass=...` is emitted.
- **`get_video_resolution` always returned `(None, None)`.** It split ffprobe output on `x`, but `default=noprint_wrappers=1:nokey=1` prints width and height on separate lines, silently disabling the sub-1080p sharpening gate. It now parses both newline and `x`-joined forms.
- **Scene detection was never loaded.** `load_scenes()` now caches results and Mode 1/2 pass them into `build_dead_air_plan()`.
- **`zoom_vision` was stored but never read.** `want_vision_plan()` now honours it for `zoom`; `split_dynamic` always uses vision because there is no other signal for "is the facecam reacting".
- **`get_total_duration` was undefined.** It is now defined in `core.py` and called as `get_total_duration(video_names, proj.clips_dir)` in the campaign flow. In `execute_whop_render()`, SFX inputs are appended via `_add_sfx_cues(..., first_input_idx=...)` and optional SRT/QA is written on success. Campaign context merges as `{**ctx, **design}` so extras win.
- **Preset loading bugs fixed.** Loaded preset files merge over preset 1 defaults, their saved `ai_settings` are applied, and nested preset designs (e.g. `split_divider`) are deep-copied so a render cannot mutate the library.
- **Vision layout failure caching.** `detect_video_layout()` sets `detection_error=True` on vision/parse failure and does not write `Vision_Layout.json`.
- **Transcript quality.** The transcript is Whisper `base` (or `tiny`) and mis-transcribes (e.g. "band" for "banned"). `base` is recommended. Do not build logic that assumes transcript text is exactly what was said.
- **Preset save skips private keys.** `save_preset_file()` drops `_`-prefixed design keys and non-JSON-serialisable values so per-render state (plans, face tracks, temp paths) never leaks into a portable preset.
- **Stale notes removed from the old `PROGRAM_CONTEXT.md`.** The old notes said the program had "no git repo, no test suite", that the only rollback was a set of machine-specific attachment copies, and that `_already_rendered()` returned a full path (it now returns a path relative to `out_dir`). Those are no longer true or were wrong: the repository is git-tracked, CI runs compileall + pytest, and rollback is version control. The split-ratio option is `split_ratio`, resolved by `auto_cam_frac()` / `resolve_cam_frac()`; there is no separate `auto_frac` setting.

## 15. Editing this codebase safely

- Read a file before editing it. Use targeted edits, not whole-file rewrites.
- Run `python -m compileall -q main.py core.py modes.py studio.py` after any edit, then `python -c "import core, studio, modes"` from the project directory.
- Hard constraint: keep the program working and do not sacrifice features needlessly. When fixing something, verify neighbouring features still work. Prefer the smallest change that fully solves the problem.
- Do not delete or stub out existing behaviour to make a test pass.
- When multiple agents edit concurrently, give each one a single owned file. Concurrent edits to the same file corrupt it.
- When writing Python from a shell heredoc, prefer a separate `.py` file over nested quoting. The heavy quoting in ffmpeg filter graphs breaks easily.
- `from core import *` and `from studio import *` skip underscore-prefixed names. If you use `_fmt_eta`, `_project_assets_dir`, `_scene_in_span`, `_GPU_PROBE_CACHE`, `cold_open_engine`, `_cam_box`, `_divider_drawbox`, `_enable_expr`, `_pre_ass_chain`, `_smooth_zoompan_chain`, `_vf_onto_label` or `_zoom_xy_exprs`, import them explicitly.
- `core.BASE_DIR` is the program directory. Temp files, ASS files and `run_ffmpeg(cwd=BASE_DIR)` all resolve there, not against the caller's working directory.
- Do not trust line numbers in any document; use `grep -n` to locate a function, then read around it.
- Zero-deletion / check-scripts philosophy: verification scripts should measure the current behaviour (output seeking, output-vs-output, synthetic fixtures) without deleting or rewriting existing features. Keep test renders short (≤20s).

## 16. Verification checklist before declaring a render feature working

Rendering without an ffmpeg error is not proof the feature works. For any FX:

1. **It renders** — ffmpeg exit 0, output exists, duration matches.
2. **It changes pixels when it should** — compare output versus an `fx_mode: none` render at the same timestamp, inside the effect window.
3. **It changes nothing when it shouldn't** — the same comparison outside the window must be identical.
4. **Timing is right** — sample the boundaries, just inside and just outside.
5. **All crop modes render** — 1, 2, 3, 4.
6. **Gating holds** — face panning must affect crop mode `"1"` only.
7. **ASS styles are declared** — no unknown style, no fallback caption at bottom-centre.
8. **No duplicate captions** — check overlapping spoken events and identical text drawn twice.
9. **SRT matches burned captions** — the sidecar is written from `_final_words` / `_srt_offset` / `_render_total` (via `emit_deliverables`), not re-derived.
10. **Preset round-trip** — save a preset with `[s]`, load it, and confirm design + AI settings survive, including the `cold_open`/`strict_hook` alias and nested `split_divider`.
11. **Resume works** — interrupt a batch, re-open the project, choose resume, and confirm completed clips are skipped, edited clips are re-rendered, failed clips are retried, and a finished batch is not offered.
12. **No OOM** — watch for `returncode -9/137` and the "killed by the system" message.

Use output seeking for every frame sample. Use output-vs-output comparisons, not frame-vs-next-frame.
