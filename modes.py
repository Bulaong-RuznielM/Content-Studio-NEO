#!/usr/bin/env python3
"""modes.py — the two pipelines plus their interactive question flows.

Mode 1  run_viral_mode : the AI finds complete story arcs in a long-form video.
Mode 2  run_short_mode : reformat the whole source into one short-form edit.
Shared : preset-first design flow, dead-air cutting, resume state, clip review,
         and the extras engine (B-roll, music, SFX, meme sounds, TTS).

Flow (post-refactor):
    select_source_video
    → prompt_preset_or_custom  (preset → summary → Enter / e / a / x / p / q)
    → [render]

The summary IS the confirmation. Enter on the summary renders immediately.
Every old question is still reachable via [e] (preset edits) or [a] (advanced).

Dependency order:  main -> modes -> studio -> core
"""

import copy
import hashlib

from core import *    # noqa: F401,F403
from studio import *  # noqa: F401,F403

# `import *` deliberately skips underscore-prefixed names, so the helpers this
# module genuinely needs are imported explicitly rather than silently missing at
# call time (this is what made the D1 scene guard raise NameError).
from core import (_fmt_eta, _project_assets_dir, _scene_in_span,
                  _GPU_PROBE_CACHE)
from studio import (_add_sfx_cues, _cam_box, _divider_drawbox, _enable_expr,
                    _pre_ass_chain, _smooth_zoompan_chain, _vf_onto_label,
                    _zoom_xy_exprs)

# ================= 11. SHARED: SETTINGS SUMMARY & CONFIRMATION =================
def summarize_settings(title, *dicts):
    print(f"\n{'=' * 56}\n📋 {title} — SETTINGS SUMMARY\n{'=' * 56}")
    for d in dicts:
        for k, v in d.items():
            print(f"  {k:<22}: {v}")
    print("=" * 56)


def confirm_settings():
    return not input("Proceed with these settings? [Y/n]: ").strip().lower().startswith("n")


# ============ 11A. PREMIUM POST-PRODUCTION EXPANSION DASHBOARD ============
def prompt_premium_expansion(design):
    """Part 3 dashboard. Kept for backward compat with the legacy campaign
    pipeline. The primary flow (preset-first) exposes the same settings
    through _pick_polish / _pick_audio / _pick_editor_fx."""
    design.setdefault("zoom_style", "hard")
    design.setdefault("audio_edit", "none")
    design.setdefault("audio_mastering", "raw")
    design.setdefault("blur_method", "classic")
    design.setdefault("matte_mode", "off")
    design.setdefault("asset_motion", "none")
    design.setdefault("asset_slide", 0.5)

    print("\n==========================================================")
    print("🎬 PREMIUM POST-PRODUCTION EXPANSION 🎬")
    print("==========================================================")

    print("\n1. Caption Typography Design Choice:")
    print("  [1] Smooth Paragraph-Paced Karaoke (Progressive sentence tracking)")
    print("  [2] Minimalist Drop-Shadow Layout (White font with soft feathering)")
    print("  [3] Retain pre-existing script presentation settings (Thick outlines/fast pop)")
    t = input("Select typography [Enter for 3]: ").strip()
    if t == "1":
        design["caption_mode"] = "5"
    elif t == "2":
        design["caption_mode"] = "6"

    print("\n2. Geometric Visual Framing Options:")
    print("  [1] Golden-Ratio Stacking (65/35 focal vertical arrangement)")
    print("  [2] Cinematic Widescreen Letterboxing (Theatrical 2.39:1 mattes)")
    print("  [3] Retain pre-existing full-bleed layout configurations")
    fr = input("Select framing [Enter for 3]: ").strip()
    if fr == "1":
        if design.get("fx_mode") not in ("split_full", "split_dynamic"):
            print(f"\n  ⚠️ Golden-Ratio stacking needs a split-screen mode; Editor FX is "
                  f"'{design.get('fx_mode', 'none')}'.")
            g = input("  [1] Enable Full-Time Split Screen with the 65/35 division   "
                      "[2] Skip golden-ratio framing [Enter for 2]: ").strip()
            if g != "1":
                print("  ⏭️ Golden-ratio framing skipped (existing FX kept).")
            else:
                design["fx_mode"] = "split_full"
                design.setdefault("fx_autodetect", True)
        if design.get("fx_mode") in ("split_full", "split_dynamic"):
            design["split_ratio"] = "35"  # cam 35% / main 65%
            print("  ✅ Golden-Ratio 65/35 division armed for the split layout.")
            if input("  Anchor the division with a custom gray boundary axis line? "
                     "[y/N]: ").strip().lower() == "y":
                try:
                    thick = max(1, int(input("    Boundary line thickness in px "
                                             "[Enter for 6]: ").strip() or "6"))
                except ValueError:
                    thick = 6
                shade = input("    Gray shade as RRGGBB hex [Enter for 808080]: ").strip()
                if not (len(shade) == 6 and all(c in "0123456789abcdefABCDEF" for c in shade)):
                    shade = "808080"
                design["split_divider"] = {"thickness": thick, "color": shade.lower()}
    elif fr == "2":
        design["letterbox"] = "2.39"
        if design.get("fx_mode") == "split_full":
            c = input("  ⚠️ Letterbox matte conflicts with the full-time split panel. "
                      "[1] Apply matte over everything   [2] Skip letterbox "
                      "[Enter for 2]: ").strip()
            design["matte_mode"] = "all" if c == "1" else "off"
        elif design.get("fx_mode") == "split_dynamic":
            c = input("  [1] Apply matte over everything   [2] Skip letterbox   "
                      "[3] Apply matte only outside split-screen moments "
                      "[Enter for 2]: ").strip()
            design["matte_mode"] = {"1": "all", "2": "off", "3": "gated"}.get(c, "off")
        else:
            design["matte_mode"] = "all"
        if design["matte_mode"] != "off":
            print("  ✅ Theatrical 2.39:1 mattes armed (drawn over the layout, under subs).")

    print("\n3. Animation & Transition Mechanics:")
    print("  [1] Interpolated Ease-In Zooms (Smooth movement tracking)")
    print("  [2] Vector Sliding Asset Ingests (Assets drift into view with momentum)")
    print("  [3] Retain hard jump-cut changes only")
    an = input("Select animation [Enter for 3]: ").strip()
    if an == "1":
        if design.get("fx_mode") != "zoom":
            c = input("  ⚠️ Smooth zooms need the AI Context Zooms FX (currently "
                      f"'{design.get('fx_mode', 'none')}'). Enable it with smooth "
                      "motion? [Y/n]: ").strip().lower()
            if c.startswith("n"):
                print("  ⏭️ Smooth zooms skipped (hard cuts retained).")
            else:
                design["fx_mode"] = "zoom"
                design.setdefault("zoom_level", 1.35)
                design.setdefault("zoom_vision", True)
                design["zoom_style"] = "smooth"
                print("  ✅ AI Context Zooms armed with interpolated ease-in motion.")
        else:
            design["zoom_style"] = "smooth"
            print("  ✅ Interpolated ease-in zooms armed.")
    elif an == "2":
        print("  ℹ️ Sliding ingests apply to overlay assets in the project's assets/ folder.")
        d = input("  Glide assets in from: [1] Right [2] Left [3] Top [4] Bottom "
                  "[Enter to skip]: ").strip()
        design["asset_motion"] = {"1": "right", "2": "left", "3": "top",
                                  "4": "bottom"}.get(d, "none")
        if design["asset_motion"] != "none":
            try:
                design["asset_slide"] = max(0.1, float(
                    input("  Glide duration in seconds [Enter for 0.5]: ").strip() or "0.5"))
            except ValueError:
                design["asset_slide"] = 0.5

    print("\n4. Audio Track Shifting (scene-change offsets):")
    print("  [1] J-Cut (vocal audio leads scene changes by 0.5s)")
    print("  [2] L-Cut (vocal track lags 0.5s under the new backdrop)")
    print("  [3] None (keep audio hard-locked to the visuals)")
    ae = input("Select audio shifting [Enter for 3]: ").strip()
    design["audio_edit"] = {"1": "jcut", "2": "lcut"}.get(ae, "none")

    print("\n5. Vocal Engineering Master Configuration:")
    print("  [1] Integrated Broadcast Normalization (Loudness leveler + soft room tone bed)")
    print("  [2] Retain raw source master mix profiles")
    am = input("Select vocal engineering [Enter for 2]: ").strip()
    design["audio_mastering"] = "broadcast" if am == "1" else "raw"

    print("\n6. Background Canvas Blur Method:")
    print("  [1] Optimized Multi-Pass Processing (5x-8x faster render times)")
    print("  [2] Classic Full-Canvas Resolution Blur (Heavy CPU load)")
    bm = input("Select blur method [Enter for 2]: ").strip()
    design["blur_method"] = "optimized" if bm == "1" else "classic"
    return design


def maybe_ask_sharpen(video_path, design):
    """Runtime conflict override: sub-1080p sources get a sharpening offer."""
    if design.get("sharpen") is not None:
        return
    w, h = get_video_resolution(video_path)
    if not w or not h or min(w, h) >= 1080:
        design["sharpen"] = False
        return
    print(f"\n⚠️ Source file resolution {w}x{h} falls short of 1080p standards.")
    a = input("Apply non-destructive video sharpening filters to optimize scaled "
              "layout assets? [Y/n]: ").strip().lower()
    design["sharpen"] = not a.startswith("n")


def resolve_caption_asset_conflict(design, assets_plan):
    """Runtime conflict override: asset block vs subtitle field collision."""
    if not assets_plan or design.get("caption_pos") not in ("1", "3"):
        return
    print("\n⚠️ AI layout diagnostics indicate an asset block bounds conflict with "
          "current subtitle fields.")
    c = input("  [1] Shift subtitle position upward by 150px   "
              "[2] Dynamically downscale the target asset [Enter for 1]: ").strip()
    if c == "2":
        design["asset_scale"] = 420
    else:
        design["caption_shift"] = 150


def prompt_editor_fx(whop=False):
    """Asks the streamer-style editor FX questions. All FX modes use the TIMECODED
    720p screenshots (1 per 2s) of the video as the AI's visual context.
    KEPT FOR BACKWARD COMPAT — the primary flow uses _pick_editor_fx()."""
    print("\n🎭 --- STREAMER-STYLE EDITOR FX --- 🎭")
    print("  [1] None (classic single-framing)")
    print("  [2] Full-Time Split Screen (main content + facecam, reference style)")
    print("  [3] Dynamic Split Screen (AI switches: full frame <-> split view)")
    print("  [4] AI Context Zooms (punch-ins that follow the action being described)")
    choice = input("Select editor FX [Enter for 1]: ").strip()
    fx = {"fx_mode": {"1": "none", "2": "split_full", "3": "split_dynamic",
                      "4": "zoom"}.get(choice, "none")}

    if fx["fx_mode"] != "none":
        print("  ℹ️ The AI reads TIMECODED 720p screenshots of the video (1 per 2s, each "
              "stamped with its exact timestamp) as visual context.")

    if fx["fx_mode"] in ("split_full", "split_dynamic"):
        print("\n  📍 Facecam location source (works with webcam rects, circle cams, "
              "overlays AND VTuber models — the AI boxes the avatar precisely and "
              "blows it up into the bottom half):")
        print("   [1] Auto-detect via AI Vision on the screenshots [DEFAULT]")
        print("   [2] Manual (you tell me the corner + size)")
        det = input("  Select [Enter for 1]: ").strip()
        if det == "2":
            corner = input("  Corner (1: top-left, 2: top-right, 3: bottom-left, "
                           "4: bottom-right): ").strip()
            fx["cam_corner"] = {"1": "top_left", "2": "top_right", "3": "bottom_left",
                                "4": "bottom_right"}.get(corner, "bottom_left")
            size = input("  Size (1: small, 2: medium, 3: large) [Enter for 2]: ").strip() or "2"
            fx["cam_size"] = {"1": "small", "2": "medium", "3": "large"}.get(size, "medium")
            fx["fx_autodetect"] = False
        else:
            fx["fx_autodetect"] = True

        print("\n  📐 Split proportions (cam's share of the frame, reference-style "
              "full-bleed layout):")
        print("   [1] Auto — AI adapts to the cam type/size (VTuber models get more room) [DEFAULT]")
        print("   [2] 50/50 like the reference layout")
        print("   [3] Cam 45%   [4] Cam 55%   [5] Cam 40%   [6] Cam 60%")
        pr = input("  Select [Enter for 1]: ").strip()
        fx["split_ratio"] = {"1": "auto", "2": "50", "3": "45", "4": "55",
                             "5": "40", "6": "60"}.get(pr, "auto")

    elif fx["fx_mode"] == "zoom":
        z = input("  Zoom intensity (1: Light 1.20x, 2: Medium 1.35x, 3: Spicy 1.50x) "
                  "[Enter for 2]: ").strip() or "2"
        fx["zoom_level"] = ZOOM_LEVELS.get(z, 1.35)
        scan = input("  Plan zooms using the timecoded screenshots (AI vision sees WHAT "
                     "is on screen and WHEN)? [Y/n]: ").strip().lower()
        fx["zoom_vision"] = not scan.startswith("n")
        assist = input("  Extra pass: re-aim each zoom at its exact frame? (more API "
                       "calls) [y/N]: ").strip().lower()
        fx["zoom_vision_assist"] = assist == "y"

    if whop and fx["fx_mode"] != "none":
        frames = input("  Extract the 720p timecoded screenshots (1 per 2s) of the chosen "
                       "video into the project folder? [Y/n]: ").strip().lower()
        fx["want_frames"] = not frames.startswith("n")
        if fx["want_frames"]:
            keep = input("  Keep those screenshots cached in the project folder for "
                         "future runs? [Y/n]: ").strip().lower()
            fx["keep_frames"] = not keep.startswith("n")
    return fx


def confirm_detected_layout(layout, frames_dir=None):
    """Shows what vision found and lets the user override before rendering."""
    if not layout:
        return layout
    if layout.get("detection_error"):
        print("\n⚠️ Vision layout detection failed — continuing without a "
              "detected facecam. It will retry on a fresh run.")
        return layout
    if not layout.get("has_facecam"):
        return layout
    box = layout.get("cam_box")
    box_txt = (f"box [x={box[0]:.2f}, y={box[1]:.2f}, w={box[2]:.2f}, h={box[3]:.2f}] "
               "of the frame" if box else
               f"{layout['corner'].replace('_', '-')} corner, size '{layout['size']}'")
    print(f"\n🔍 Vision detected: facecam "
          f"({layout.get('cam_type', 'webcam_rect')}) — {box_txt}.")
    c = input("   [1] Looks right   [2] Override corner/size   [3] There is no facecam "
              "[Enter for 1]: ").strip()
    if c == "2":
        layout["cam_box"] = None  # corner+size presets take over
        corner = input("   Corner (1: top-left, 2: top-right, 3: bottom-left, "
                       "4: bottom-right): ").strip()
        layout["corner"] = {"1": "top_left", "2": "top_right", "3": "bottom_left",
                            "4": "bottom_right"}.get(corner, layout["corner"])
        size = input("   Size (1: small, 2: medium, 3: large) [Enter for 2]: ").strip() or "2"
        layout["size"] = {"1": "small", "2": "medium", "3": "large"}.get(size, "medium")
    elif c == "3":
        layout["has_facecam"] = False
    if frames_dir:
        try:
            with open(os.path.join(frames_dir, "Vision_Layout.json"), "w",
                      encoding="utf-8") as f:
                json.dump(layout, f, indent=2)
        except OSError:
            pass
    return layout

# ================= 12. MODE 1 — VIRAL REELS / TIKTOK CLIPS =================
def _select_source_video_path(project=None):
    """Pick a source video from the OPEN PROJECT's clips/ folder, or import one."""
    project = project or Project(PROJECTS_DIR)
    ensure_project_dirs(project)
    while True:
        raw_videos = project.clips()
        print("\n" + "=" * 60)
        print(f"📂 PROJECT CLIPS: {project.clips_dir}")
        if raw_videos:
            for idx, fname in enumerate(raw_videos, 1):
                full = os.path.join(project.clips_dir, fname)
                size_mb = os.path.getsize(full) / (1024 * 1024)
                dur = get_video_duration(full)
                dur_txt = f", {dur / 60:.1f} min" if dur else ""
                print(f"  [{idx}] {fname} ({size_mb:.1f} MB{dur_txt})")
        else:
            print("  (no videos yet in this project's clips/ folder)")
        print("  [i] IMPORT a video file into this project")
        print("=" * 60)

        choice = input("Enter a video number, [i]mport, drag & drop a path,\n"
                       "or press Enter to refresh: ").strip()
        if not choice:
            continue
        if choice.lower() == "i":
            raw = input("  Path to the video to import: ").strip()
            src = clean_user_path(raw)
            if not os.path.isfile(src):
                print(f"  ❌ Not a file: {src}")
                continue
            if not src.lower().endswith(SUPPORTED_EXTS):
                print("  ⚠️ Non-standard video extension, trying anyway...")
            dest = os.path.join(project.clips_dir, os.path.basename(src))
            same_file = os.path.abspath(src) == os.path.abspath(dest)
            if not same_file and os.path.exists(dest):
                try:
                    same_file = os.path.samefile(src, dest)
                except OSError:
                    same_file = False
            if same_file:
                print(f"  ✅ Already in the project: {os.path.basename(dest)}")
                return dest
            if os.path.exists(dest):
                print(f"  ⚠️ A file with that name already exists in the project: "
                      f"{os.path.basename(dest)}")
                pick = input("  [1] Keep existing  [2] Overwrite  "
                             "[3] Choose another [Enter for 1]: ").strip()
                if pick in ("", "1"):
                    print(f"  ✅ Keeping existing: {os.path.basename(dest)}")
                    return dest
                if pick != "2":
                    continue
            try:
                print(f"  📥 Copying into the project: {os.path.basename(src)} ...")
                shutil.copy2(src, dest)
                print("  ✅ Imported (source file left untouched).")
                return dest
            except (OSError, shutil.Error) as e:
                print(f"  ❌ Import failed: {e}")
                continue
        if choice.isdigit() and raw_videos:
            idx = int(choice) - 1
            if 0 <= idx < len(raw_videos):
                selected = os.path.join(project.clips_dir, raw_videos[idx])
                print(f"✅ Selected: {raw_videos[idx]}")
                return selected
            print(f"❌ Invalid number. Pick between 1 and {len(raw_videos)}.")
            continue

        candidate = os.path.join(project.clips_dir, choice)
        if os.path.isfile(candidate):
            print(f"✅ Selected: {os.path.basename(candidate)}")
            return os.path.abspath(candidate)

        cleaned_path = clean_user_path(choice)
        if os.path.isfile(cleaned_path):
            if not cleaned_path.lower().endswith(SUPPORTED_EXTS):
                print("⚠️ Warning: non-standard video extension, attempting anyway...")
            print(f"✅ Selected: {os.path.basename(cleaned_path)}")
            return os.path.abspath(cleaned_path)
        print(f"❌ Could not find video file: '{choice}'. Try again.")


def ask_ingest_trim(video_path, project=None):
    """B1: ALWAYS ask whether to transcribe the whole file or just a window.

    The original only asked for sources longer than 15 minutes, so a 12-minute
    video was silently transcribed end-to-end and a 2-hour one was silently
    dumped wholesale. Both are now an explicit choice, and the answer is
    remembered per project so re-runs don't nag.

    Returns {"trim_start": float, "trim_end": float|None}."""
    full = {"trim_start": 0.0, "trim_end": None}
    dur = get_video_duration(video_path)
    if not dur:
        return full

    mins = dur / 60.0
    remember = bool(project) and bool(project.load_state().get("ingest_full"))
    print(f"\n⏱️ Source length: {dur:.0f}s ({mins:.1f} min).")
    print("What should the program read?")
    print("  [1] Transcribe the ENTIRE video (best clip choices)"
          + ("  ← last used" if remember else "  [DEFAULT]"))
    print("  [2] Only process a SEGMENT (faster, good for a known good part)")
    print("  [3] Quick TEST: first 5 minutes (cheap preview run)")

    choice = input("Select [Enter for 1]: ").strip() or "1"

    if choice == "3":
        end = min(dur, 300.0)
        print(f"  ✅ Will ingest 0.0s → {end:.0f}s (5-minute test window).")
        return {"trim_start": 0.0, "trim_end": end}
    if choice != "2":
        if project:
            project.save_state({"ingest_full": True,
                                "updated": time.strftime("%Y-%m-%d %H:%M:%S")})
        return full

    while True:
        s_t = parse_timecode(input("  Start time (HH:MM:SS / MM:SS / seconds): ").strip())
        e_t = parse_timecode(input("  End time   (HH:MM:SS / MM:SS / seconds): ").strip())
        if s_t is not None and e_t is not None and 0 <= s_t < e_t <= dur:
            print(f"  ✅ Will ingest {s_t:.1f}s → {e_t:.1f}s ({e_t - s_t:.1f}s).")
            return {"trim_start": s_t, "trim_end": e_t}
        print(f"  ❌ Invalid range (must be 0 to {dur:.1f}s with start < end). Try again.")


def select_source_video(project=None):
    """Picks the video from the open project AND asks the ingest intent
    (full file vs pre-trimmed segment) for long sources."""
    path = _select_source_video_path(project)
    return path, ask_ingest_trim(path, project)


def prompt_ai_settings(mode="viral"):
    """AI/whisper settings. `mode="short"` drops the questions that only
    matter when the AI is choosing moments (clip count / length bounds),
    because Mode 2 keeps the whole span and picks nothing."""
    print("\n⚙️ --- AI PROCESSING SETTINGS --- ⚙️")

    print("\n1. Spoken language in this video?")
    print("  [1] English\n  [2] Tagalog\n  [3] Other (Auto-Detect)")
    lang_choice = input("Select language [Enter for 1]: ").strip()
    language = "tl" if lang_choice == "2" else (None if lang_choice == "3" else "en")

    print("\n2. Local Whisper Model Size:")
    print("  [1] Ultra-Light ('tiny' - Fastest, lowest accuracy)")
    print("  [2] Lightweight ('base' - Fast & reliable) [DEFAULT]")
    print("  [3] Medium ('small' - Slower, high accuracy)")
    whisper_size = {"1": "tiny", "2": "base", "3": "small"}.get(
        input("Select model size [Enter for 2]: ").strip(), "base")

    print("\n3. Hardware Acceleration:")
    print("  [1] CPU (Safe, works on all computers) [DEFAULT]")
    print("  [2] GPU / CUDA (Requires NVIDIA Graphics Card)")
    device = "cuda" if input("Select processing hardware [Enter for 1]: ").strip() == "2" else "cpu"

    print("\n4. Top Hook Perspective:")
    print("  [1] 1st Person (e.g., 'MY SECRET TO...')")
    print("  [2] 3rd Person / General (e.g., 'THE HIDDEN SECRET TO...')")
    perspective = "1st person" if input("Select perspective [Enter for 2]: ").strip() == "1" else "3rd person"

    print("\n5. Nano-GPT Model Strategy:")
    print("  [1] Fast & Default (DeepSeek Flash - Standard) [DEFAULT]")
    print("  [2] Reasoning / Thinking (DeepSeek R1/Pro - Slower, deeper analysis)")
    model_strategy = "reasoning" if input("Select strategy [Enter for 1]: ").strip() == "2" else "flash"

    print("\n6. Whisper Typo & Context Correction:")
    print("  [1] Yes - AI corrects raw typos based on video context (Recommended)")
    print("  [2] No - Keep raw Whisper output exactly as is")
    ai_correct_captions = input("Select option [Enter for 1]: ").strip() != "2"

    if mode == "short":
        # Mode 2 renders the WHOLE span as one edit, so there is no clip count
        # and no length window to choose. Skipping them removes two questions
        # that could never affect the output.
        print("\n7. Clip count / length: not applicable — Mode 2 keeps the "
              "entire span as one edit.")
        clip_count, min_len, max_len, strictness = 1, 0, 0, "lenient"
        return {"language": language, "whisper_size": whisper_size, "device": device,
                "perspective": perspective, "model_strategy": model_strategy,
                "ai_correct_captions": ai_correct_captions, "clip_count": clip_count,
                "min_len": min_len, "max_len": max_len, "strictness": strictness}

    while True:
        raw_count = input("\n7. How many clips do you want to make? (1 to 10) [Enter for 3]: ").strip() or "3"
        if raw_count.isdigit() and 1 <= int(raw_count) <= 10:
            clip_count = int(raw_count)
            break
        print("❌ Please enter a valid number between 1 and 10.")

    print("\n8. Clip Length Constraints:")
    print("  [1] Auto (AI decides based on best context) [DEFAULT]")
    print("  [2] Custom Min/Max boundaries")
    print("  [3] Story preset — room for setup AND payoff (45-90s)")
    print("  [4] Long-form story preset (60-150s)")
    print("  [5] Punchy preset (15-30s)")
    length_mode = input("Select mode [Enter for 1]: ").strip()

    min_len, max_len, strictness = 20, 60, "lenient"
    if length_mode == "3":
        min_len, max_len = LENGTH_PRESETS["3"]["min_len"], LENGTH_PRESETS["3"]["max_len"]
        strictness = "lenient"
        print(f"  ✅ Story preset: {min_len}-{max_len}s")
    elif length_mode == "4":
        min_len, max_len = LENGTH_PRESETS["4"]["min_len"], LENGTH_PRESETS["4"]["max_len"]
        strictness = "lenient"
        print(f"  ✅ Long-form preset: {min_len}-{max_len}s")
    elif length_mode == "5":
        min_len, max_len = LENGTH_PRESETS["5"]["min_len"], LENGTH_PRESETS["5"]["max_len"]
        strictness = "lenient"
        print(f"  ✅ Punchy preset: {min_len}-{max_len}s")
    elif length_mode == "2":
        try:
            min_len = int(input("  Minimum length in seconds (e.g., 15): ").strip() or "15")
            max_len = int(input("  Maximum length in seconds (e.g., 60): ").strip() or "60")
            strict_input = input("  Adherence: [1] Strict Cutoffs [2] Lenient "
                                 "[Enter for 2]: ")
            strictness = "strict" if strict_input.strip() == "1" else "lenient"
        except ValueError:
            print("⚠️ Invalid bounds, falling back to Auto (20-60s).")
            min_len, max_len, strictness = 20, 60, "lenient"

    return {"language": language, "whisper_size": whisper_size, "device": device,
            "perspective": perspective, "model_strategy": model_strategy,
            "ai_correct_captions": ai_correct_captions, "clip_count": clip_count,
            "min_len": min_len, "max_len": max_len, "strictness": strictness}


def prompt_design_options():
    """LEGACY — the old design questionnaire. Kept for backward compat with
    prompt_whop_design_options. The primary flow uses the preset + edit groups."""
    print("\n🎨 --- TIKTOK / REELS DESIGN STANDARDS --- 🎨")

    print("\n1. Choose 9:16 Vertical Layout:")
    print("  [1] Full-Screen Center Crop (Fills screen, cuts off sides)")
    print("  [2] Blurred Background Canvas")
    print("  [3] Darkened Cinema Canvas")
    print("  [4] Mid-Zoom 4:3 Framing")
    crop_mode = input("Select layout [Enter for 1]: ").strip()
    if crop_mode not in ("1", "2", "3", "4"):
        crop_mode = "1"

    print("\n2. Choose Color Theme Preset:")
    for key, val in COLOR_THEMES.items():
        print(f"  [{key}] {val['name']}")
    color_theme = input("Select color theme [Enter for 1]: ").strip()
    if color_theme not in COLOR_THEMES:
        color_theme = "1"

    print("\n3. Choose Caption Animation Style (TikTok Standard):")
    print("  [1] 3-Word Karaoke Highlight (Smooth flow, active word scales up)")
    print("  [2] Single-Word Fast Pop (Aggressive 1-word Hormozi style)")
    print("  [3] 2-Word Punchy Duo (Readable chunks, great for fast talkers)")
    print("  [4] Boxed Subtitle Pill (Text inside a dark, rounded background box)")
    print("  [5] Smooth Paragraph Karaoke (Static lines, word-by-word color fill)")
    print("  [6] Minimalist Drop-Shadow (White font, soft feathered shadow)")
    caption_mode = input("Select caption style [Enter for 1]: ").strip()
    if caption_mode not in ("1", "2", "3", "4", "5", "6"):
        caption_mode = "1"

    print("\n4. Choose Top Hook Banner Style:")
    print("  [1] Two-Tone Outlined Text (Line 1 Accent, Line 2 White)")
    print("  [2] Solid Dark Banner Box (High contrast)")
    print("  [3] Clean White Minimalist")
    print("  [4] None (Hide top hook banner)")
    hook_style = input("Select top hook style [Enter for 1]: ").strip()
    if hook_style not in ("1", "2", "3", "4"):
        hook_style = "1"

    print("\n5. Choose Spoken Caption Vertical Position:")
    print("  [1] Lower-Third Safe Zone (Avoids TikTok/Reels UI buttons)")
    print("  [2] Dead Center Screen")
    print("  [3] Below Center Frame (Ideal for Blurred Canvas layouts)")
    default_pos = "3" if crop_mode in ("2", "3", "4") else "1"
    caption_pos = input(f"Select caption position [Enter for {default_pos}]: ").strip()
    if caption_pos not in ("1", "2", "3"):
        caption_pos = default_pos

    print("\n6. Non-Obstructing Watermark (Optional):")
    wm_text = input("  Enter watermark text (e.g., @YourHandle) OR Enter to skip: ").strip()
    wm_pos = "1"
    if wm_text:
        print("  [1] Hidden / Translucent Floating (Top Right)")
        print("  [2] Middle Right Edge\n  [3] Middle Left Edge\n  [4] Bottom Center")
        wm_pos = input("  Select position [Enter for 1]: ").strip()
        if wm_pos not in ("1", "2", "3", "4"):
            wm_pos = "1"

    print("\n🚀 --- OPTIONAL ENHANCEMENTS --- 🚀")
    web_trends = input("Use live web search for trending hashtags in post captions? [y/N]: ").strip().lower() == "y"
    color_grade = input("Apply color grade (eq=saturation=1.15:contrast=1.05)? [y/N]: ").strip().lower() == "y"
    # NOTE: there is deliberately no 16:9 option. Every preset and every
    # questionnaire path produces a 9:16 vertical video; crop_mode "5" (the
    # landscape branch in studio.py) stays dormant and unreachable from the UI.

    design = {"crop_mode": crop_mode, "color_theme": color_theme, "caption_mode": caption_mode,
              "hook_style": hook_style, "caption_pos": caption_pos, "wm_text": wm_text,
              "wm_pos": wm_pos, "web_trends": web_trends, "color_grade": color_grade}
    design.update(prompt_editor_fx(whop=False))
    design = prompt_premium_expansion(design)
    return design


# ---- A8: clip-length presets ------------------------------------------------
LENGTH_PRESETS = {
    "1": {"name": "Punchy", "min_len": 15, "max_len": 30},
    "2": {"name": "Standard", "min_len": 20, "max_len": 60},
    "3": {"name": "Story (room for setup to payoff)", "min_len": 45, "max_len": 90},
    "4": {"name": "Long-form story", "min_len": 60, "max_len": 150},
    "5": {"name": "Punchy", "min_len": 15, "max_len": 30},
}


def _clip_story_prompt(perspective, min_l, max_l, strictness, strict_hook=False):
    """A1: the courtesy that was missing — the model must return a COMPLETE
    story, not a fragment that stops just before the point lands.

    strict_hook adds the 3-second hook rule: the clip must OPEN on the claim,
    not on the wind-up. This is the "in-media-res slicing" real clippers do by
    hand — the AI otherwise always captures the complete thought INCLUDING its
    boring setup, which is the single most reliable way to lose a viewer."""
    hook_rule = ""
    if strict_hook:
        hook_rule = (
            "\n\nTHE 3-SECOND HOOK RULE — NON-NEGOTIABLE, OVERRIDES 'SETUP':\n"
            "- \"start_time\" MUST land exactly on a high-stakes word or a bold "
            "claim. The FIRST spoken word of the clip must already be the hook.\n"
            "- NEVER start on filler, wind-up, greeting or throat-clearing: "
            "'so', 'um', 'uh', 'well', 'anyway', 'like', 'you know', 'I mean', "
            "'okay so', 'right', 'alright', 'hey guys', or any slow setup.\n"
            "- Slice the setup OFF. 'So, I think the biggest secret to wealth "
            "is...' MUST become 'The biggest secret to wealth is...'. Start on "
            "the claim, not the sentence that introduces it.\n"
            "- If the strongest claim sits mid-sentence, start MID-SENTENCE on "
            "that claim. A missing filler word is acceptable; a missing hook is "
            "not.\n"
            "- Still obey COMPLETENESS: cut the setup, never the payoff.\n"
        )
    start_rule = (
        "- NEVER start mid-sentence or mid-story. Start where the setup is "
        "intelligible on its own.\n"
        if not strict_hook else
        "- Do NOT start mid-WORD, but starting mid-sentence IS required when "
        "the setup precedes the claim — obey the 3-SECOND HOOK RULE below.\n"
    )
    return (
        "You are an expert TikTok / Reels / Shorts editor who CUTS FOR "
        "COMPREHENSION, not just for 'viral moments'.\n"
        "Return ONLY raw, valid JSON (no markdown fences) shaped exactly like:\n"
        "{\n  \"clips\": [\n    {\n"
        "      \"start_time\": 12.5,\n      \"end_time\": 48.0,\n"
        "      \"payoff_time\": 44.0,\n      \"setup_time\": 14.0,\n"
        "      \"context_note\": \"one line on why this clip stands alone\",\n"
        "      \"completeness\": 0.9,\n"
        "      \"top_hook_title\": \"SHORT CATCHY TOP HOOK (MAX 8 WORDS)\",\n"
        "      \"post_caption\": \"Engaging caption with 4-5 relevant #hashtags\"\n"
        "    }\n  ]\n}\n\n"
        "THE NON-NEGOTIABLE RULE — COMPLETENESS:\n"
        "- Every clip MUST contain the COMPLETE thought it starts. A viewer who "
        "watches only this clip must understand the story, action or claim.\n"
        "- \"payoff_time\" is the moment the clip's point actually lands (the "
        "reveal, the result, the punchline, the resolution). It MUST be strictly "
        "less than end_time, with at least 1 second of room after it.\n"
        "- NEVER end a clip while the speaker is still building up. If the "
        "interesting thing is explained in 5 more seconds, include those 5 "
        "seconds.\n"
        "- END_TIME MUST BE THE END OF A SPOKEN SENTENCE. The clip must never "
        "stop mid-sentence: put end_time on the last word that closes the "
        "thought (the word before a full stop or question mark).\n"
        "- END ON THE PAYOFF, NOT AFTER IT. Do not run past the payoff into the "
        "next subject - an ending about a new topic is as bad as no ending.\n"
        "- START_TIME MUST BE THE START OF A SPOKEN WORD, ideally the start of "
        "a sentence.\n"
        + start_rule
        + "- If a clip would need more than the maximum length to make sense, "
        "choose a DIFFERENT moment that does fit rather than cutting it short.\n"
        + hook_rule + "\n"
        f"Clip 'top_hook_title' MUST be written in the {perspective} perspective.\n"
        f"Clip length must be between {min_l} and {max_l} seconds. "
        f"Adherence is {strictness.upper()}.\n"
        "Spoken content beats visual description: cut on what is SAID."
    )


def _scan_chunks_for_candidates(transcript, total_duration, text_model,
                                clip_count, min_l, max_l):
    """A2: long sources were truncated to the first ~35k characters, so the last
    third of a 2-hour video was invisible to the model. Scan the transcript in
    overlapping windows and collect the best candidate moments from each."""
    CHUNK = 24000          # characters per scan window
    OVERLAP = 2000         # shared tail so cuts across the seam still work
    if len(transcript) <= 35000:
        return []          # single-pass path is already complete
    windows, pos = [], 0
    while pos < len(transcript):
        windows.append(transcript[pos:pos + CHUNK])
        if pos + CHUNK >= len(transcript):
            break
        pos += CHUNK - OVERLAP

    print(f"  🔎 Long transcript ({len(transcript):,} chars) — scanning "
          f"{len(windows)} window(s) so the whole video gets considered.")
    candidates = []
    for n, win in enumerate(windows, 1):
        prompt = (
            "Read this slice of a stream/VOD transcript. Find AT MOST "
            f"{max(2, clip_count)} moments that would survive as a self-contained "
            f"short ({min_l}-{max_l}s) WITH their payoff included.\n"
            "Return ONLY JSON: {\"moments\":[{\"start_time\":<sec>,\"end_time\":<sec>,"
            "\"payoff_time\":<sec>,\"why\":\"<max 12 words>\"}]}. "
            "Timestamps are already absolute seconds. Return an empty list if "
            "this slice has nothing complete.\n\n"
            f"TRANSCRIPT SLICE {n}/{len(windows)}:\n{win}"
        )
        try:
            raw = nano_gpt_chat([{"role": "user", "content": prompt}],
                                text_model, temperature=0.3, timeout=150)
            data = extract_json(raw, "object")
            if not isinstance(data, dict):
                continue
            moments = data.get("moments")
            if not isinstance(moments, list):
                continue
            for mo in moments:
                if not isinstance(mo, dict):
                    continue
                try:
                    st = float(mo.get("start_time"))
                    et = float(mo.get("end_time"))
                except (TypeError, ValueError):
                    continue
                if et > st and st < total_duration:
                    candidates.append({"start_time": st,
                                       "end_time": min(et, total_duration),
                                       "why": str(mo.get("why", ""))[:120]})
        except (RuntimeError, TypeError, ValueError, KeyError, AttributeError) as e:
            print(f"    ⚠️ Window {n} scan failed ({e}); continuing.")
    print(f"  ✅ Scan collected {len(candidates)} candidate moment(s).")
    return candidates


def find_viral_clips(transcript, ai_settings, total_duration, text_model, fact_context="",
                     all_words=None, pauses=None, project=None, strict_hook=False):
    """A1+A2+A5: pick clips that are COMPLETE stories, not fragments.

    `fact_context` is optional WEB FACT-CHECK CONTEXT from headless_web_search()
    (used to correct factual claims the AI puts in the hook/caption text)."""
    clip_count = ai_settings["clip_count"]
    perspective = ai_settings["perspective"]
    min_l, max_l = float(ai_settings["min_len"]), float(ai_settings["max_len"])
    strictness = ai_settings["strictness"]

    print(f"\n[3/4] ☁️ Asking Nano-GPT ('{text_model}') to find {clip_count} complete clip(s)...")
    if "reasoning" in text_model.lower() or "r1" in text_model.lower():
        print("  -> (Deep-thinking model: may take 60-90 seconds. Please wait...)")

    system_prompt = _clip_story_prompt(perspective, int(min_l), int(max_l), strictness,
                                       strict_hook=strict_hook)
    fact_block = ""
    if fact_context:
        fact_block = ("\nWEB FACT-CHECK CONTEXT (use this to VERIFY or CORRECT any "
                      "factual claims in hook/caption text; do NOT invent facts "
                      "that are not supported here):\n"
                      f"{fact_context[:1500]}\n")

    candidate_block = ""
    candidates = _scan_chunks_for_candidates(transcript, total_duration, text_model,
                                             clip_count, min_l, max_l)
    if candidates:
        lines = [f"  - {c['start_time']:.1f}s → {c['end_time']:.1f}s  ({c['why']})"
                 for c in candidates]
        candidate_block = (
            "\nCANDIDATE MOMENTS FOUND BY A FULL-VIDEO SCAN (prefer these, but "
            "widen them so each contains its payoff):\n" + "\n".join(lines) + "\n")

    user_prompt = (
        f"Total video duration: {total_duration:.1f} seconds.\n"
        f"Select up to {clip_count} distinct, high-retention but COMPLETE clips.\n"
        f"All timestamps must be numbers between 0.0 and {total_duration:.1f}.\n"
        f"{candidate_block}{fact_block}\nTRANSCRIPT:\n{transcript[:35000]}"
    )

    clips = []
    try:
        raw_text = nano_gpt_chat(
            [{"role": "system", "content": system_prompt},
             {"role": "user", "content": user_prompt}],
            text_model, temperature=0.5, timeout=180)
        data = extract_json(raw_text, "object")
        raw_clips = data.get("clips") if isinstance(data, dict) else None
        if isinstance(raw_clips, list):
            clips = [c for c in raw_clips if isinstance(c, dict)]
        else:
            clips = []
    except (RuntimeError, TypeError, ValueError, KeyError, AttributeError) as e:
        print(f"❌ Nano-GPT clip-finding failed ({e}). Creating fallback clip from video start...")
        clips = []

    if not clips and candidates:
        clips = [{"start_time": c["start_time"], "end_time": c["end_time"],
                  "top_hook_title": "WAIT FOR THIS MOMENT",
                  "post_caption": "Check this out! #fyp #viral #reels #shorts"}
                 for c in candidates[:clip_count]]

    if not clips:
        clips = [{"start_time": 0.0, "end_time": min(max_l, total_duration),
                  "top_hook_title": "WAIT FOR THIS MOMENT",
                  "post_caption": "Check this out! #fyp #viral #reels #shorts"}]

    valid = []
    for c in clips[:clip_count]:
        try:
            st = max(0.0, float(c.get("start_time", 0.0)))
            et = min(float(total_duration), float(c.get("end_time", st + max_l)))
        except (ValueError, TypeError):
            st, et = 0.0, min(max_l, total_duration)
        if st >= total_duration - 2.0:
            st = max(0.0, total_duration - min(max_l, total_duration))
        if et - st < min_l and strictness == "strict":
            et = min(float(total_duration), st + min_l)
        if et - st < 1.5:
            continue
        try:
            payoff = float(c.get("payoff_time")) if c.get("payoff_time") is not None else None
        except (TypeError, ValueError):
            payoff = None
        valid.append({
            "start_time": st, "end_time": et,
            "payoff_time": payoff,
            "setup_time": c.get("setup_time"),
            "context_note": str(c.get("context_note", "") or "")[:200],
            "completeness": c.get("completeness"),
            "top_hook_title": str(c.get("top_hook_title", "WATCH THIS")).strip(),
            "post_caption": str(c.get("post_caption", "#viral #fyp #reels")).strip(),
        })

    if not valid:
        valid.append({"start_time": 0.0, "end_time": min(max_l, total_duration),
                      "payoff_time": None, "context_note": "",
                      "top_hook_title": "MUST WATCH HIGHLIGHT",
                      "post_caption": "#viral #fyp #reels"})

    if all_words:
        for i, c in enumerate(valid, 1):
            c = repair_clip_boundaries(c, all_words, pauses or [], min_l, max_l,
                                       total_duration, text_model, i,
                                       strict_hook=strict_hook)
            valid[i - 1] = c

    return valid


SENTENCE_OVERRUN_GRACE = 2.5


def _sentence_ends(all_words):
    """Every time a sentence actually finishes, in order."""
    return [w["end"] for w in all_words if _is_sentence_end(w["word"])]


def snap_end_to_sentence(all_words, et, st, max_l, payoff=None, min_len=1.0):
    """Choose where a clip ENDS so the speaker finishes their thought.

    The rule: end on a sentence boundary. When the payoff is known, end at the
    EARLIEST boundary that closes the payoff sentence. When it is not, take the
    boundary nearest the requested end.

    max_l is a budget, not a guillotine: a small SENTENCE_OVERRUN_GRACE lets a
    sentence finish rather than be chopped.

    Returns the chosen end time."""
    ends = _sentence_ends(all_words)
    if not ends:
        return et
    hi = st + max_l + SENTENCE_OVERRUN_GRACE

    eligible = [e for e in ends if e > st + 0.5 and e <= hi]
    if not eligible:
        return et

    fitting = [e for e in eligible if e - st >= min_len - 1e-6] or eligible
    if payoff is not None:
        try:
            pay = float(payoff)
        except (TypeError, ValueError):
            pay = None
        if pay is not None:
            want = max(pay, st + 1.0)
            after = [e for e in fitting if e >= want - 0.05]
            if after:
                return after[0]
            return min(fitting, key=lambda e: abs(e - et))
    return min(fitting, key=lambda e: abs(e - et))


def pad_end_without_bleed(all_words, se, pad, total_duration):
    """Add `pad` seconds of tail air after a sentence end, but never bleed into
    the next word."""
    if pad <= 0:
        return se
    nxt = None
    for w in all_words:
        if w["start"] >= se - 1e-6:
            nxt = w["start"]
            break
    room = (nxt - se) if nxt is not None else pad
    room = max(0.0, room - 0.05)
    return min(float(total_duration), se + min(pad, room))


def pad_start_without_bleed(all_words, st, pad):
    """Add `pad` seconds of head air before a clip start, but never into speech."""
    anchor = float(st)
    for w in all_words:
        if w["start"] + 1e-6 < anchor < w["end"] - 1e-6:
            anchor = w["start"]
            break
        if w["start"] >= anchor:
            break

    if pad <= 0:
        return anchor
    prev_end = None
    for w in all_words:
        if w["end"] <= anchor + 1e-6:
            prev_end = w["end"]
        else:
            break
    if prev_end is None:
        return max(0.0, anchor - pad)
    room = max(0.0, anchor - prev_end - 0.05)
    return max(0.0, anchor - min(pad, room))


def repair_clip_boundaries(clip, all_words, pauses, min_l, max_l, total_duration,
                           text_model, index=1, strict_hook=False):
    """A5 → A3 → A4, in that order."""
    st, et = float(clip["start_time"]), float(clip["end_time"])
    orig_st, orig_et = st, et
    notes = []

    payoff = clip.get("payoff_time")
    if not last_word_ends_sentence(all_words, et):
        nxt = next_sentence_end(all_words, et, max_extra=8.0)
        if nxt is not None and (nxt - st) <= max_l + SENTENCE_OVERRUN_GRACE:
            notes.append(f"extended end {et:.1f}s→{nxt:.1f}s to finish the thought")
            et = nxt

    if payoff is not None and et - float(payoff) < 1.0:
        target = min(float(payoff) + 2.0, st + max_l + SENTENCE_OVERRUN_GRACE)
        if target > et:
            notes.append(f"extended past payoff to {target:.1f}s")
            et = target

    if pauses:
        # Prefer the speech-onset side (pause end) for every start snap: the
        # strict and non-strict paths used to disagree, and snap_to_pause could
        # land mid-word.
        resume_pts = [en for _ps, en in pauses if abs(en - st) <= 1.2]
        if resume_pts:
            snapped_st = min(resume_pts, key=lambda v: abs(v - st))
            if abs(snapped_st - st) > 1e-3:
                notes.append(f"start -> {snapped_st:.1f}s (first word)")
                st = snapped_st

    pad_head = 0.0 if strict_hook else float(clip.get("_pad_head", 0.4))
    pad_tail = (min(0.2, float(clip.get("_pad_tail", 0.5))) if strict_hook
                else float(clip.get("_pad_tail", 0.5)))
    # Always run the anchor pass: even with pad_head == 0 it pulls a mid-word
    # start back to the word's start.
    st = pad_start_without_bleed(all_words, st, pad_head)

    st = max(0.0, min(st, total_duration - 1.0))

    et = snap_end_to_sentence(all_words, et, st, max_l, payoff=payoff,
                              min_len=min_l)

    if pad_tail > 0:
        et = pad_end_without_bleed(all_words, et, pad_tail, total_duration)
        et = min(et, st + max_l + SENTENCE_OVERRUN_GRACE)
    et = min(float(total_duration), max(et, st + 1.5))
    if et - st < min_l:
        et = min(float(total_duration), st + min_l)
        et = snap_end_to_sentence(all_words, et, st,
                                  max(max_l, et - st), payoff=payoff,
                                  min_len=min_l)
    if not last_word_ends_sentence(all_words, et):
        nxt = next_sentence_end(all_words, et,
                                max_extra=SENTENCE_OVERRUN_GRACE + 1.5)
        if nxt is not None and nxt <= st + max_l + SENTENCE_OVERRUN_GRACE:
            notes.append(f"end -> {nxt:.1f}s (finished the thought)")
            et = min(float(total_duration), nxt)
    et = min(float(total_duration), max(et, st + 1.5),
             st + max_l + SENTENCE_OVERRUN_GRACE)

    clip = dict(clip)
    clip["start_time"], clip["end_time"] = st, et
    if notes:
        print(f"    🔧 Clip {index} repaired: " + "; ".join(notes))
    if abs(st - orig_st) < 0.05 and abs(et - orig_et) < 0.05 and not notes:
        pass
    return clip


def clip_overlap_seconds(a, b):
    """C4: how much two clips share, in seconds."""
    return max(0.0, min(a["end_time"], b["end_time"]) - max(a["start_time"], b["start_time"]))


def dedupe_clips(clips, max_overlap_ratio=0.35):
    """C4: drop a clip that mostly repeats an earlier, better one."""
    kept = []
    for c in clips:
        drop = False
        for k in kept:
            shortest = min(c["end_time"] - c["start_time"],
                           k["end_time"] - k["start_time"])
            if shortest <= 0:
                continue
            ratio = clip_overlap_seconds(c, k) / shortest
            if ratio >= max_overlap_ratio:
                print(f"    ⚠️ Clip {c['start_time']:.0f}-{c['end_time']:.0f}s repeats "
                      f"clip {k['start_time']:.0f}-{k['end_time']:.0f}s "
                      f"({ratio * 100:.0f}% overlap) — dropped.")
                drop = True
                break
        if not drop:
            kept.append(c)
    return kept


def sanity_clip_count(requested, total_duration, min_len):
    """C3: asking for 10 clips from a 3-minute video guarantees overlap."""
    if not total_duration or min_len <= 0:
        return requested
    most = max(1, int(total_duration // max(1.0, min_len * 1.2)))
    if requested > most:
        print(f"    ⚠️ {requested} clips are not possible in {total_duration:.0f}s "
              f"without overlap — capping at {most}.")
        return most
    return requested


# ---- A7: dead-air micro-cuts -------------------------------------------------
def build_dead_air_plan(words, pauses, clip_start, clip_end, min_gap=0.45,
                        edge_keep=0.15, max_cuts=40, scenes=None, keep_head=0.30,
                        keep_tail=0.30, min_original=1.10, explain=False,
                        strict=False):
    """Plan removal of EXCESS silence inside a clip — never the creator's intent.

    D1 design rules (creators pause on purpose, and pauses carry transitions):
      1. A pause is only a candidate if the ORIGINAL pause is at least
         `min_original` seconds — short beats are pacing and are left alone.
      2. We never remove a whole pause. `keep_head`/`keep_tail` of natural
         silence survive on each side, so the edit still breathes.
      3. Any pause containing (or adjacent to) a detected VISUAL TRANSITION is
         skipped entirely — that is a deliberate cut point, not dead air.
      4. Speech is never destroyed: whisper sometimes hallucinates a word
         inside a silence, so we SHRINK the cut to stop before that word.
      5. Never cut at the very start/end of the clip (`edge_keep`).
    Returns [[cut_start, cut_end], ...] in absolute source time.

    STRICT mode (Q7 revision): guarantees any surviving silence sits in the
    [0.5s, 9s] window:
      * pauses <0.5s  → natural rhythm, left alone
      * pauses 0.5-9s → cut down to a 0.5s residual (0.25s each side)
      * pauses >9s    → ALWAYS cut, even at clip edges (a silent screen
                        recording with 20s of dead time must not survive).
      * exception: the hallucinated-word protection (Rule 4) still wins — a
        cut that would destroy a word is shrunk before the word (or dropped
        if nothing safe remains), even in strict mode."""
    if not pauses:
        return []
    force_pause_threshold = float("inf")
    if strict:
        min_original = 0.5
        keep_head = keep_tail = 0.25        # 0.5s total residual per cut
        edge_keep = 0.04
        min_gap = 0.05
        max_cuts = 200
        # Pauses >9s are always cut, bypassing edge_keep and min_gap.
        force_pause_threshold = 9.0
    plan = []
    for p_start, p_end in sorted(pauses):
        if p_end <= clip_start or p_start >= clip_end:
            continue
        original = p_end - p_start
        force = original > force_pause_threshold
        if original < min_original and not force:
            if explain:
                print(f"      · {p_start:.2f}-{p_end:.2f}s kept (only "
                      f"{original:.2f}s — natural pacing)")
            continue

        # Rule 3: transition in or near the pause → deliberate edit, leave it.
        if _scene_in_span(scenes, p_start, p_end) and not force:
            if explain:
                print(f"      · {p_start:.2f}-{p_end:.2f}s kept (transition here)")
            continue

        # Rule 2: keep natural breathing room on BOTH sides. Force-cut pauses
        # ignore edge_keep so a 20s silent stretch at the very edge cannot
        # survive.
        eff_edge = 0.0 if force else edge_keep
        cut_s = max(p_start + keep_head, clip_start + eff_edge)
        cut_e = min(p_end - keep_tail, clip_end - eff_edge)
        cut_s = max(clip_start, min(cut_s, clip_end))
        cut_e = max(clip_start, min(cut_e, clip_end))
        if cut_e <= cut_s:
            continue

        # Rule 4: shrink (never skip) around any word starting inside the gap.
        inside = sorted((w for w in words if cut_s + 0.05 < w["start"] < cut_e - 0.05),
                        key=lambda w: w["start"])
        if inside:
            cut_e = max(cut_s, min(cut_e, inside[0]["start"] - 0.15))
            if explain:
                print(f"      · {p_start:.2f}-{p_end:.2f}s shrunk to avoid "
                      f"'{inside[0]['word']}' at {inside[0]['start']:.2f}s")

        cut_s = max(clip_start, min(cut_s, clip_end))
        cut_e = max(clip_start, min(cut_e, clip_end))
        if cut_e <= cut_s:
            continue
        # Never remove the whole clip — that would leave nothing to render.
        if cut_s <= clip_start + 1e-6 and cut_e >= clip_end - 1e-6:
            if explain:
                print(f"      · {p_start:.2f}-{p_end:.2f}s kept "
                      f"(would remove the whole clip)")
            continue

        if cut_e - cut_s < min_gap and not force:
            if explain:
                print(f"      · {p_start:.2f}-{p_end:.2f}s kept (nothing safe to remove)")
            continue

        if plan and cut_s <= plan[-1][1]:
            continue
        plan.append([cut_s, cut_e])
        if explain:
            print(f"      · {p_start:.2f}-{p_end:.2f}s CUT {cut_s:.2f}-{cut_e:.2f}s "
                  f"({cut_e - cut_s:.2f}s removed)")
        if len(plan) >= max_cuts:
            break
    return plan


def removed_before(t, plan):
    """Seconds of media removed strictly before absolute time t."""
    return sum(max(0.0, min(e, t) - s) for s, e in plan if e <= t or (s < t < e))


def retime_words_after_cuts(clip_words, plan, clip_start):
    """Re-time clip-local caption words onto the CUT timeline (A7)."""
    if not plan:
        return clip_words
    out = []
    for w in clip_words:
        abs_start = w["start"] + clip_start
        abs_end = w["end"] + clip_start
        if any(s <= abs_start and abs_end <= e for s, e in plan):
            continue
        new_start = max(0.0, w["start"] - removed_before(abs_start, plan))
        new_end = max(new_start + 0.02, w["end"] - removed_before(abs_end, plan))
        out.append({"word": w["word"], "start": new_start, "end": new_end})
    return out


_ENCODE_FLAGS = frozenset({
    "-c:v", "-c:a", "-c", "-vcodec", "-acodec", "-preset", "-crf",
    "-pix_fmt", "-b:v", "-b:a", "-movflags", "-profile:v", "-level", "-r",
    "-g", "-tune", "-threads", "-x264-params", "-gpu", "-rc", "-cq",
    "-global_quality", "-an", "-vn", "-shortest",
})


def _strip_encode_args(cmd):
    """Drop the output path and trailing encoder/mux args from an ffmpeg cmd."""
    out = list(cmd)
    if not out:
        return out
    out = out[:-1]
    while len(out) >= 2 and out[-2] in _ENCODE_FLAGS:
        out = out[:-2]
    while out and out[-1] in _ENCODE_FLAGS:
        out = out[:-1]
    return out


def build_dead_air_filter(plan, clip_start, fps=30.0, prepend=None,
                          prepend_idx=None):
    """FFmpeg trim/concat expression for the video and a matching atrim for the
    audio. Returns None when there is nothing to cut."""
    if not plan and not prepend:
        return None
    keep, cursor = [], clip_start
    for s, e in plan:
        if s > cursor:
            keep.append((cursor, s))
        cursor = e
    keep.append((cursor, None))

    teaser_v = teaser_a = teaser_span = None
    if prepend:
        hs, he = max(0.0, float(prepend[0])), float(prepend[1])
        if prepend_idx is None:
            teaser_v, teaser_a = "[0:v]", "[0:a]"
            teaser_span = (hs - clip_start, he - clip_start)
        else:
            teaser_v = f"[{int(prepend_idx)}:v]"
            teaser_a = f"[{int(prepend_idx)}:a]"
            teaser_span = (0.0, max(0.05, he - hs))

    def _vseg(idx, src, a, b):
        seg = f"trim=start={a:.3f}"
        if b is not None:
            seg += f":end={max(a, b):.3f}"
        return f"{src}{seg},setpts=PTS-STARTPTS[vseg{idx}]"

    def _aseg(idx, src, a, b):
        seg = f"atrim=start={a:.3f}"
        if b is not None:
            seg += f":end={max(a, b):.3f}"
        return f"{src}{seg},asetpts=PTS-STARTPTS[aseg{idx}]"

    n_total = len(keep) + (1 if teaser_span else 0)
    v_parts, a_parts = [], []
    if teaser_span:
        ta, tb = teaser_span
        v_parts.append(_vseg(0, teaser_v, max(0.0, ta), tb))
        a_parts.append(_aseg(0, teaser_a, max(0.0, ta), tb))
    offset = len(v_parts)
    for i, (a, b) in enumerate(keep):
        local_a = max(0.0, a - clip_start)
        local_b = None if b is None else max(local_a, b - clip_start)
        v_parts.append(_vseg(i + offset, "[0:v]", local_a, local_b))
        a_parts.append(_aseg(i + offset, "[0:a]", local_a, local_b))

    vlabels = "".join(f"[vseg{i}]" for i in range(n_total))
    graph = (";".join(v_parts)
             + f";{vlabels}concat=n={n_total}:v=1:a=0[vdcut]")
    alabels = "".join(f"[aseg{i}]" for i in range(n_total))
    graph += (";" + ";".join(a_parts)
              + f";{alabels}concat=n={n_total}:v=0:a=1[adcut]")
    return graph


COLD_OPEN_MIN_SEPARATION = 8.0
COLD_OPEN_MIN = 1.0
COLD_OPEN_MAX = 12.0
COLD_OPEN_PREFERRED_MAX = 8.0
COLD_OPEN_SCAN_MAX = 30.0
COLD_OPEN_FALLBACK_SCAN = 45.0


def _is_sentence_end(word):
    """True when this word closes a thought."""
    return word.strip().endswith((".", "!", "?", '"', "…"))


def _cold_open_separation(clip_duration):
    """How far ahead the teaser must replay, scaled to the clip."""
    dur = float(clip_duration or 0.0)
    return max(COLD_OPEN_MIN_SEPARATION, min(15.0, dur * 0.20))


def _cold_open_out_pos(local_t, dead_plan, clip_start):
    """Where a clip-local source time lands on the EDITED timeline."""
    return max(0.0, local_t - removed_before(clip_start + local_t, dead_plan or []))


def _cold_open_ok(start, dead_plan, clip_start, separation=None):
    """True when a teaser starting here replays far enough after itself."""
    sep = COLD_OPEN_MIN_SEPARATION if separation is None else float(separation)
    return _cold_open_out_pos(start, dead_plan, clip_start) >= sep


def _sentence_spans(words):
    """Group words into spoken sentences, as (first_idx, last_idx) pairs."""
    spans, start = [], None
    for i, w in enumerate(words):
        if start is None:
            start = i
        if _is_sentence_end(w["word"]):
            spans.append((start, i))
            start = None
    if start is not None and len(words) - start >= 2:
        spans.append((start, len(words) - 1))
    return spans


def _complete_hook_window(words, hs, he, hard_max=COLD_OPEN_MAX):
    """Grow [hs, he] outward until it covers whole sentences."""
    inside = [i for i, w in enumerate(words)
              if w["end"] > hs + 1e-6 and w["start"] < he - 1e-6]
    if not inside:
        return None
    first, last = inside[0], inside[-1]
    spans = _sentence_spans(words)
    if not spans:
        return None

    start_idx = first
    for a, b in spans:
        if a <= first <= b:
            start_idx = a
            break
    end_idx = last
    for a, b in spans:
        if a <= last <= b:
            end_idx = b
            break

    start = words[start_idx]["start"]
    end = words[end_idx]["end"]

    if end - start > hard_max:
        best = None
        for a, b in spans:
            cand_end = words[b]["end"]
            if a >= start_idx and cand_end - start <= hard_max:
                best = cand_end
            elif a > start_idx:
                break
        if best is None:
            return None
        end = best

    if end - start < COLD_OPEN_MIN:
        return None
    return (round(max(0.0, start), 2), round(end, 2))


def _snap_hook_to_words(words, hs, he):
    """Sentence-complete version of the old word snapping (kept for callers)."""
    return _complete_hook_window(words, hs, he)


_HOOK_STOPWORDS = {
    "so", "um", "uh", "well", "anyway", "like", "okay", "ok", "right",
    "alright", "hey", "guys", "and", "but", "then", "yeah", "oh", "hmm",
}


def _hook_quality(text):
    """Rough score for how much a sentence ENTICES. Higher is better."""
    low = " " + text.lower().strip() + " "
    words = [w for w in text.split() if w]
    if not words:
        return -1e9
    score = min(len(words), 18) * 0.35
    if any(ch.isdigit() for ch in text):
        score += 2.0
    for cue in ("never", "everyone", "nobody", "actually", "the truth",
                "secret", "banned", "lost", "worst", "best", "biggest",
                "mistake", "problem", "money", "why", "because", "how",
                "removed", "broke", "fake", "scam", "warned", "shouldn't",
                "can't", "won't", "stopped"):
        if cue in low:
            score += 1.2
    if "?" in text:
        score += 0.8
    first = words[0].lower().strip(".,!?")
    if first in _HOOK_STOPWORDS:
        score -= 2.5
    return score


def _heuristic_cold_open(window, dead_plan=None, clip_start=0.0, separation=None,
                         full_words=None):
    """Fallback picker when no model is available."""
    words = full_words if full_words is not None else window
    if not words or len(words) < 3:
        return None
    spans = _sentence_spans(words)
    if not spans:
        return None
    lo = window[0]["start"] if window else words[0]["start"]
    hi = window[-1]["end"] if window else words[-1]["end"]

    best, best_score = None, -1e9
    for a, b in spans:
        cand_start = words[a]["start"]
        cand_end = words[b]["end"]
        if cand_start < lo - 1e-6 or cand_end > hi + 1e-6:
            continue
        span = cand_end - cand_start
        if span < COLD_OPEN_MIN or span > COLD_OPEN_MAX:
            continue
        if not _cold_open_ok(cand_start, dead_plan, clip_start, separation):
            continue
        text = " ".join(w["word"] for w in words[a:b + 1])
        score = _hook_quality(text)
        if span > COLD_OPEN_PREFERRED_MAX:
            score -= 1.5
        if score > best_score + 1e-6:
            best_score, best = score, (cand_start, cand_end)
    if not best:
        return None
    return (round(best[0], 2), round(best[1], 2))


def _hook_candidates_for_ai(words, dead_plan, clip_start, separation, limit=120):
    """Build the menu of sentence-complete hook candidates handed to the AI."""
    spans = _sentence_spans(words)
    out = []
    for a, b in spans:
        start, end = words[a]["start"], words[b]["end"]
        if not _cold_open_ok(start, dead_plan, clip_start, separation):
            continue
        span = end - start
        if span < COLD_OPEN_MIN or span > COLD_OPEN_MAX:
            continue
        text = " ".join(w["word"] for w in words[a:b + 1]).strip()
        if len(text.split()) < 3:
            continue
        out.append({"start": round(start, 2), "end": round(end, 2),
                    "text": text})
    if len(out) > limit:
        step = len(out) / float(limit)
        out = [out[int(i * step)] for i in range(limit)]
    return out


def pick_cold_open_hook(clip_words, clip_duration, text_model, max_scan=None,
                        dead_plan=None, clip_start=0.0, payoff_local=None,
                        payoff_sentence=None):
    """Choose a cold-open teaser that is a COMPLETE THOUGHT and entices."""
    if not clip_words:
        return None
    scan_end = float(max_scan if max_scan is not None else clip_duration)
    scan_end = min(scan_end, float(clip_duration))
    separation = _cold_open_separation(clip_duration)
    fallback_window = [w for w in clip_words
                       if w["start"] < min(scan_end, COLD_OPEN_FALLBACK_SCAN)]

    candidates = _hook_candidates_for_ai(clip_words, dead_plan, clip_start,
                                         separation)
    if not candidates:
        return None

    def fallback(why=None):
        if why:
            print(f"      ↳ cold open: {why}; using local picker")
        return _heuristic_cold_open(fallback_window or clip_words, dead_plan,
                                    clip_start, separation,
                                    full_words=clip_words)

    if not text_model:
        return fallback()

    menu = "\n".join(
        f"[{n}] {c['text']}   ({c['start']:.2f}s -> {c['end']:.2f}s, "
        f"{c['end'] - c['start']:.1f}s)"
        for n, c in enumerate(candidates, 1))

    payoff_line = ""
    if payoff_local is not None:
        payoff_line = (
            f"\nTHE PAYOFF of this clip lands at {float(payoff_local):.2f}s"
        )
        if payoff_sentence:
            payoff_line += f': "{payoff_sentence}"'
        payoff_line += ("\nThat moment is the reason the clip exists. If it is a "
                        "strong standalone line, it is usually the BEST hook: "
                        "showing the payoff first and letting the clip explain "
                        "how it happened is exactly what keeps viewers watching.\n")

    sys_prompt = (
        "You are a top short-form editor choosing the COLD OPEN for one clip.\n"
        "The cold open is the first 1-3 seconds that decides whether a viewer "
        "keeps watching.\n\n"
        "Pick the MOST ENTICING option from this numbered menu. Every option is "
        "a COMPLETE spoken sentence, so you cannot break one.\n\n"
        "What makes an option enticing:\n"
        "- It makes a bold claim, a confession, a warning, a reversal, or a "
        "surprising number/outcome.\n"
        "- It opens a question the viewer needs answered.\n"
        "- It works completely alone, with no setup and no unexplained names.\n"
        "- It is the payoff itself - the result, the reveal, the punishment, "
        "the ending - shown up front so the clip becomes the explanation.\n\n"
        "What makes an option BAD:\n"
        "- It starts with filler or wind-up: so, um, well, anyway, and then, "
        "like, you know.\n"
        "- It is pure setup that only becomes interesting after more context.\n"
        "- It is a greeting, a thanks, a sponsor read, or housekeeping.\n"
        "- It repeats the clip first sentence (the viewer would hear it twice).\n\n"
        "Prefer something SHORT and PUNCHY, but never trade away a complete "
        "thought for brevity. 1 to 3 seconds is ideal; a longer complete line "
        "beats a truncated one."
        + payoff_line +
        "\nReturn ONLY raw JSON with EXACTLY these keys and numeric seconds:\n"
        '{"hook_start": 0.00, "hook_end": 2.40, "why": "max 10 words"}\n'
        "hook_start and hook_end MUST exactly match one menu option. "
        "No prose, no markdown, no extra keys.")
    try:
        raw = nano_gpt_chat([{"role": "system", "content": sys_prompt},
                             {"role": "user", "content":
                              "Clip-local sentences, in order:\n" + menu}],
                            text_model, temperature=0.2, timeout=60)
        data = extract_json(raw, "object")
        if not isinstance(data, dict):
            raise ValueError("AI reply was not a JSON object")
        hs = float(data["hook_start"])
        he = float(data["hook_end"])
        why = str(data.get("why", "") or "")[:80]
    except (RuntimeError, KeyError, TypeError, ValueError, AttributeError) as e:
        return fallback(f"AI unavailable ({type(e).__name__})")

    near = min(candidates, key=lambda c: abs(c["start"] - hs) + abs(c["end"] - he))
    if abs(near["start"] - hs) > 2.5 or abs(near["end"] - he) > 2.5:
        return fallback(f"AI window {hs:.1f}-{he:.1f}s matched no menu option")
    snapped = _complete_hook_window(clip_words, near["start"], near["end"])
    if not snapped:
        return fallback("AI pick was not a usable sentence")
    if not _cold_open_ok(snapped[0], dead_plan, clip_start, separation):
        return fallback(f"AI pick at {snapped[0]:.1f}s would replay too soon")

    print(f"      ↳ cold open: AI chose {snapped[0]:.1f}-{snapped[1]:.1f}s "
          f"({snapped[1] - snapped[0]:.1f}s)")
    if why:
        print(f"         why: {why}")
    return snapped


def retime_words_for_cold_open(clip_words, hook_local, dead_plan, clip_start):
    """Caption words for the EDITED timeline: teaser first, then the clip."""
    if not hook_local:
        return retime_words_after_cuts(clip_words, dead_plan, clip_start)
    hs, he = hook_local
    hook_dur = max(0.0, he - hs)
    hook_words = []
    for w in clip_words:
        if w["start"] >= hs - 0.02 and w["end"] <= he + 0.02:
            hook_words.append({"word": w["word"],
                               "start": max(0.0, w["start"] - hs),
                               "end": max(0.02, w["end"] - hs)})
    main = retime_words_after_cuts(clip_words, dead_plan, clip_start)
    main = [{"word": w["word"], "start": w["start"] + hook_dur,
             "end": w["end"] + hook_dur} for w in main]
    return hook_words + main


def output_duration_after_cuts(clip_start, clip_end, plan):
    total = clip_end - clip_start
    for s, e in plan:
        lo, hi = max(s, clip_start), min(e, clip_end)
        if hi > lo:
            total -= (hi - lo)
    return max(0.5, total)


# ---- A6: review the AI's clip choices before rendering ----------------------
def review_clips(clips, all_words, pauses, ai_settings, text_model,
                 min_l=None, max_l=None, total_duration=None):
    """Show every planned clip with its transcript, and let the user edit,
    re-pick, or accept. Nothing renders until they are happy."""
    if not clips:
        return clips
    if total_duration:
        total_end = float(total_duration)
    elif all_words:
        total_end = max(w["end"] for w in all_words)
    else:
        total_end = max(c["end_time"] for c in clips)
    if min_l is not None:
        try:
            min_l = float(min_l)
        except (TypeError, ValueError):
            min_l = None
    if max_l is not None:
        try:
            max_l = float(max_l)
        except (TypeError, ValueError):
            max_l = None
    print("\n" + "=" * 68)
    print("📝 REVIEW THE CUTS BEFORE RENDERING")
    print("=" * 68)
    for i, c in enumerate(clips, 1):
        dur = c["end_time"] - c["start_time"]
        print(f"\n  [{i}] {fmt_timecode(c['start_time'])} → {fmt_timecode(c['end_time'])} "
              f"({dur:.1f}s)")
        print(f"      HOOK: {c['top_hook_title']}")
        if c.get("context_note"):
            print(f"      WHY : {c['context_note']}")
        print(f"      SAYS: {transcript_window(all_words, c['start_time'], c['end_time'], 45)}")
    print("\n" + "-" * 68)
    print("  [Enter] Accept all and render")
    print("  [e]     Edit a clip's times / hook")
    print("  [p]     Play/read the full transcript around a clip")
    print("  [r]     Ask the AI to re-pick one clip")
    print("  [d]     Delete a clip")
    print("-" * 68)

    while True:
        cmd = input("Choice [Enter to accept]: ").strip().lower()
        if not cmd:
            return clips

        if cmd == "e":
            n = _ask_clip_index(len(clips))
            if n is None:
                continue
            c = clips[n]
            s_raw = input(f"  New start [{fmt_timecode(c['start_time'])}] "
                          f"(Enter to keep): ").strip()
            e_raw = input(f"  New end   [{fmt_timecode(c['end_time'])}] "
                          f"(Enter to keep): ").strip()
            s_t = parse_timecode(s_raw) if s_raw else None
            e_t = parse_timecode(e_raw) if e_raw else None
            if s_t is None:
                s_t = c["start_time"]
            if e_t is None:
                e_t = c["end_time"]
            try:
                s_t, e_t = float(s_t), float(e_t)
            except (TypeError, ValueError):
                print("  ❌ Invalid start/end time.")
                continue
            new_len = e_t - s_t
            err = None
            if not (0 <= s_t < e_t <= total_end + 1e-6):
                err = (f"  ❌ Window must satisfy 0 ≤ start < end ≤ "
                       f"{total_end:.1f}s.")
            elif min_l is not None and min_l > 0 and new_len < min_l - 1e-6:
                err = (f"  ❌ Clip is too short: {new_len:.1f}s "
                       f"(minimum {min_l:.1f}s).")
            elif max_l is not None and max_l > 0 and new_len > max_l + 1e-6:
                err = (f"  ❌ Clip is too long: {new_len:.1f}s "
                       f"(maximum {max_l:.1f}s).")
            if err:
                print(err)
                continue
            c["start_time"], c["end_time"] = s_t, min(e_t, total_end)
            pay = c.get("payoff_time")
            if pay is not None:
                try:
                    pay_f = float(pay)
                except (TypeError, ValueError):
                    pay_f = None
                if pay_f is None or not (s_t <= pay_f <= e_t):
                    c["payoff_time"] = None
            nh = input(f"  New hook [{c['top_hook_title']}] (Enter to keep): ").strip()
            if nh:
                c["top_hook_title"] = nh
            print(f"  ✅ Clip {n + 1} updated.")
            _print_clip_line(n, clips[n], all_words)

        elif cmd == "p":
            n = _ask_clip_index(len(clips))
            if n is None:
                continue
            c = clips[n]
            lo = max(0.0, c["start_time"] - 20)
            hi = c["end_time"] + 20
            print(f"\n  --- transcript {fmt_timecode(lo)} → {fmt_timecode(hi)} ---")
            for w in words_between(all_words, lo, hi):
                print(f"   {fmt_timecode(w['start'])} {w['word']}")

        elif cmd == "r":
            n = _ask_clip_index(len(clips))
            if n is None:
                continue
            note = input("  What should the new clip do instead? (Enter to skip): ").strip()
            new = _re_pick_one_clip(clips[n], all_words, ai_settings, text_model,
                                    note, total_duration=total_end)
            if new:
                clips[n] = new
                print("  ✅ Re-picked.")
                _print_clip_line(n, clips[n], all_words)

        elif cmd == "d":
            n = _ask_clip_index(len(clips))
            if n is None:
                continue
            if len(clips) == 1:
                print("  ❌ Keeping at least one clip.")
                continue
            clips.pop(n)
            print(f"  ✅ Deleted. {len(clips)} clip(s) remain.")

        elif cmd.isdigit():
            n = int(cmd) - 1
            if 0 <= n < len(clips):
                _print_clip_line(n, clips[n], all_words)
        else:
            print("  ❓ Unknown option.")

        print("\n  [Enter] Accept all   [e]dit  [p]transcript  [r]e-pick  [d]elete")


def _ask_clip_index(count):
    raw = input(f"  Which clip number (1-{count})? ").strip()
    if raw.isdigit() and 1 <= int(raw) <= count:
        return int(raw) - 1
    print("  ❌ Invalid clip number.")
    return None


def _print_clip_line(n, c, all_words):
    dur = c["end_time"] - c["start_time"]
    print(f"  [{n + 1}] {fmt_timecode(c['start_time'])} → {fmt_timecode(c['end_time'])} "
          f"({dur:.1f}s)  {c['top_hook_title']}")
    print(f"      SAYS: {transcript_window(all_words, c['start_time'], c['end_time'], 40)}")


def _re_pick_one_clip(old_clip, all_words, ai_settings, text_model, note="",
                      total_duration=None):
    """A6: ask the model for a better complete moment near the rejected one."""
    lo = max(0.0, old_clip["start_time"] - 120)
    hi = old_clip["end_time"] + 120
    if total_duration is not None:
        hi = min(hi, float(total_duration))
    words = words_between(all_words, lo, hi)
    if not words:
        print("  ❌ No transcript near that clip.")
        return None
    lines = []
    for w in words:
        lines.append(f"[{w['start']:.1f}] {w['word']}")
    prompt = (
        "A short-form editor rejected this clip because it cuts off the point or "
        f"starts mid-story.\nRejected window: {old_clip['start_time']:.1f}s - "
        f"{old_clip['end_time']:.1f}s.\nEditor note: {note or 'must be complete and self-contained'}\n\n"
        f"Pick ONE replacement window ({ai_settings['min_len']}-{ai_settings['max_len']}s) "
        "from the transcript below that contains a COMPLETE thought, including its "
        "payoff.\nReturn ONLY JSON: {\"start_time\":<sec>,\"end_time\":<sec>,"
        "\"payoff_time\":<sec>,\"context_note\":\"<why it is complete>\","
        "\"top_hook_title\":\"<max 8 words>\",\"post_caption\":\"<caption + hashtags>\"}\n\n"
        f"TRANSCRIPT:\n" + "\n".join(lines)
    )
    try:
        raw = nano_gpt_chat([{"role": "user", "content": prompt}], text_model,
                            temperature=0.7, timeout=120)
        d = extract_json(raw, "object")
        if not isinstance(d, dict):
            raise ValueError("AI reply was not a JSON object")
        st, et = float(d["start_time"]), float(d["end_time"])
        if et <= st:
            raise ValueError("bad window")
        if total_duration is not None:
            total_end = float(total_duration)
        else:
            total_end = max((float(w["end"]) for w in all_words), default=0.0)
        if total_end <= 0:
            raise ValueError("unknown total duration")
        try:
            min_l = float(ai_settings.get("min_len", 0) or 0)
            max_l = float(ai_settings.get("max_len", 0) or 0)
        except (TypeError, ValueError):
            min_l = max_l = 0.0
        # Clamp into the video bounds where possible.
        st = max(0.0, min(st, total_end))
        et = max(0.0, min(et, total_end))
        if et <= st:
            raise ValueError("window outside video bounds")
        if min_l > 0 and et - st < min_l - 1e-6:
            et = min(total_end, st + min_l)
            if et - st < min_l - 1e-6:
                st = max(0.0, et - min_l)
        if max_l > 0 and et - st > max_l + 1e-6:
            et = st + max_l
        if not (0.0 <= st < et <= total_end + 1e-6):
            raise ValueError("window outside video bounds")
        if min_l > 0 and et - st < min_l - 1e-6:
            raise ValueError(f"window shorter than minimum {min_l:g}s")
        if max_l > 0 and et - st > max_l + 1e-6:
            raise ValueError(f"window longer than maximum {max_l:g}s")
        et = min(et, total_end)
        payoff = d.get("payoff_time")
        if payoff is not None:
            try:
                payoff = float(payoff)
            except (TypeError, ValueError):
                payoff = None
            if payoff is not None and not (st <= payoff <= et):
                payoff = None
        return {"start_time": st, "end_time": et,
                "payoff_time": payoff,
                "context_note": str(d.get("context_note", ""))[:200],
                "top_hook_title": str(d.get("top_hook_title", old_clip["top_hook_title"])),
                "post_caption": str(d.get("post_caption", old_clip["post_caption"]))}
    except (RuntimeError, KeyError, TypeError, ValueError, AttributeError) as e:
        print(f"  ❌ Re-pick failed ({e}).")
        return None


def _progress_path(out_dir):
    return os.path.join(out_dir, "_render_progress.json")


def _read_progress(out_dir):
    """Read + validate _render_progress.json.

    Returns {"done": dict, "failed": dict, "total": int|None,
    "signatures": dict}. A missing file yields fresh defaults; an unreadable,
    corrupt or wrongly-shaped file prints one short warning and also yields
    defaults. Never raises."""
    default = {"done": {}, "failed": {}, "total": None, "signatures": {}}
    p = _progress_path(out_dir)
    if not os.path.exists(p):
        return default
    try:
        with open(p, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, json.JSONDecodeError, ValueError):
        print(f"    ⚠️ Ignoring unreadable render progress file: "
              f"{os.path.basename(p)}")
        return default
    if not isinstance(raw, dict):
        print(f"    ⚠️ Ignoring malformed render progress file: "
              f"{os.path.basename(p)}")
        return default
    done = raw.get("done", {})
    failed = raw.get("failed", {})
    signatures = raw.get("signatures", {})
    total = raw.get("total")
    ok = isinstance(done, dict) and isinstance(failed, dict)
    if signatures is None:
        signatures = {}
    if not isinstance(signatures, dict):
        ok = False
    if total is not None and (isinstance(total, bool)
                              or not isinstance(total, int) or total < 0):
        ok = False
    if ok:
        for k in (list(done.keys()) + list(failed.keys())
                  + list(signatures.keys())):
            try:
                int(k)
            except (TypeError, ValueError):
                ok = False
                break
    if ok and not all(isinstance(v, str) for v in done.values()):
        ok = False
    if not ok:
        print(f"    ⚠️ Ignoring malformed render progress file: "
              f"{os.path.basename(p)}")
        return default
    return {"done": dict(done), "failed": dict(failed), "total": total,
            "signatures": dict(signatures)}


def _write_progress(out_dir, data):
    """Atomically write the progress JSON (temp file in out_dir + os.replace).
    OSError-safe: never raises."""
    tmp = None
    try:
        os.makedirs(out_dir, exist_ok=True)
        p = _progress_path(out_dir)
        tmp = f"{p}.{uuid4().hex[:8]}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, p)
        return True
    except (OSError, TypeError, ValueError):
        if tmp and os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        return False


def _mark_clip_done(out_dir, index, filename, sig=None):
    """E2: record a finished clip so an interrupted batch can resume."""
    data = _read_progress(out_dir)
    data["done"][str(index)] = filename
    data["failed"].pop(str(index), None)
    if sig is not None:
        data["signatures"][str(index)] = sig
    _write_progress(out_dir, data)


def _mark_clip_failed(out_dir, index):
    data = _read_progress(out_dir)
    data["failed"][str(index)] = True
    _write_progress(out_dir, data)


def resume_render_state(out_dir):
    """E2: what has already been rendered in this folder, and what failed."""
    data = _read_progress(out_dir)
    done = {}
    for k, v in data["done"].items():
        try:
            done[int(k)] = v
        except (TypeError, ValueError):
            continue
    failed = set()
    for k in data["failed"]:
        try:
            failed.add(int(k))
        except (TypeError, ValueError):
            continue
    return done, failed


def _resume_signatures(out_dir):
    """Map of clip index -> saved render signature (empty when unavailable)."""
    data = _read_progress(out_dir)
    out = {}
    for k, v in data["signatures"].items():
        try:
            out[int(k)] = v
        except (TypeError, ValueError):
            continue
    return out


def _set_progress_total(out_dir, total):
    """Record how many clips this batch expects, so resume can tell finished
    batches apart from interrupted ones."""
    if isinstance(total, bool):
        return
    try:
        total = int(total)
    except (TypeError, ValueError):
        return
    data = _read_progress(out_dir)
    data["total"] = total
    _write_progress(out_dir, data)


def find_resumable_render(project, source_tag=None):
    """E2: newest render folder that has completed clips but is not finished.

    When source_tag is given, only folders named source_tag or starting with
    source_tag + "-" are considered. A batch is resumable only when it has
    completed clips AND (has failed clips OR has a total and is not complete).
    Finished batches and legacy folders with no total/failed entries are
    skipped. Returns (folder, done_map, failed_set) or None."""
    try:
        folders = sorted((d for d in os.listdir(project.renders_dir)
                          if os.path.isdir(os.path.join(project.renders_dir, d))),
                         key=lambda d: os.path.getmtime(
                             os.path.join(project.renders_dir, d)), reverse=True)
    except OSError:
        return None
    for d in folders:
        if source_tag and not (d == source_tag or d.startswith(source_tag + "-")):
            continue
        folder = os.path.join(project.renders_dir, d)
        prog = _read_progress(folder)
        done = {}
        for k, v in prog["done"].items():
            try:
                done[int(k)] = v
            except (TypeError, ValueError):
                continue
        failed = set()
        for k in prog["failed"]:
            try:
                failed.add(int(k))
            except (TypeError, ValueError):
                continue
        if not done:
            continue
        total = prog.get("total")
        unfinished = bool(failed) or (isinstance(total, int)
                                      and not isinstance(total, bool)
                                      and len(done) < total)
        if unfinished:
            return folder, done, failed
    return None


def _already_rendered(out_dir, filename):
    """C7: the exact filename, or the same clip in an earlier render folder
    (as a path relative to out_dir so join(out_dir, result) finds it)."""
    if os.path.exists(os.path.join(out_dir, filename)):
        return filename
    parent = os.path.dirname(out_dir.rstrip(os.sep))
    if os.path.isdir(parent):
        for d in sorted(os.listdir(parent)):
            cand = os.path.join(parent, d, filename)
            if os.path.exists(cand) and os.path.abspath(cand) != os.path.abspath(
                    os.path.join(out_dir, filename)):
                return os.path.relpath(cand, out_dir)
    return None


def _retime_face_track_for_edits(track, st, et, dead_plan, hook_local,
                                 trim_start, total_out):
    """Map absolute-source face-track samples onto the EDITED output timeline.

    The contiguous clip face crop assumes output time == clip-local time. With
    a cold-open teaser and/or dead-air cuts the video is re-timed:
      * teaser window (st+h0 .. st+h1) plays at 0 .. hook_dur;
      * body [st, et] plays after the teaser, compacted by removed cuts;
      * samples strictly inside a dead_plan cut are dropped.
    Returns sorted, deduped [(t_out, cx, cy), ...]. Empty means "no usable
    samples" so callers fall back to the contiguous crop."""
    st, et = float(st), float(et)
    trim_start = float(trim_start or 0.0)
    plan = []
    for s, e in (dead_plan or []):
        try:
            plan.append((float(s), float(e)))
        except (TypeError, ValueError):
            continue
    hook_dur = 0.0
    hook_window = None
    if hook_local:
        try:
            hs, he = float(hook_local[0]), float(hook_local[1])
        except (TypeError, ValueError, IndexError):
            hs = he = 0.0
        hook_window = (st + hs, st + he)
        hook_dur = max(0.0, he - hs)
    limit = None
    if total_out is not None:
        try:
            limit = float(total_out)
        except (TypeError, ValueError):
            limit = None

    out = []
    for s in (track or []):
        try:
            t_src = float(s[0])
            cx = float(s[1])
            cy = float(s[2]) if len(s) > 2 else 0.5
        except (TypeError, ValueError, IndexError):
            continue
        if not (t_src == t_src and cx == cx and cy == cy):
            continue
        local_abs = t_src - trim_start
        in_teaser = (hook_window is not None
                     and hook_window[0] - 1e-6 <= local_abs <= hook_window[1] + 1e-6)
        in_body = st - 1e-6 <= local_abs <= et + 1e-6
        if not in_teaser and not in_body:
            continue
        candidates = []
        if in_teaser:
            # The teaser replays the hook window at output time 0.
            candidates.append(local_abs - hook_window[0])
        if in_body:
            # The body keeps every sample that is not inside a removed cut;
            # a sample inside the teaser window still belongs to the body too.
            if not any(s_cut < local_abs < e_cut for s_cut, e_cut in plan):
                candidates.append(hook_dur + (local_abs - st)
                                  - removed_before(local_abs, plan))
        for t_out in candidates:
            if t_out < -1e-6:
                continue
            t_out = max(0.0, t_out)
            if limit is not None and t_out > limit + 1e-6:
                continue
            out.append((t_out, cx, cy))
    out.sort(key=lambda x: x[0])
    deduped = []
    for item in out:
        if deduped and abs(item[0] - deduped[-1][0]) < 1e-6:
            deduped[-1] = item
        else:
            deduped.append(item)
    return deduped


def render_viral_clips(video_path, clips, all_words, out_dir, design, ai_settings, text_model,
                       layout=None, frames_dir=None, frame_files=None, manifest=None,
                       ingest=None, pauses=None, resume_done=None, scenes=None):
    print(f"\n[4/4] ✂️ Rendering {len(clips)} vertical/widescreen clip(s)...")
    batch_started = time.time()
    ass_name = f"temp_subs_{uuid4().hex[:10]}.ass"
    ass_path = os.path.join(BASE_DIR, ass_name)
    landscape = design["crop_mode"] == "5"
    rendered_files = []
    t0 = float((ingest or {}).get("trim_start") or 0.0)
    src_fps = get_video_fps(video_path)
    _set_progress_total(out_dir, len(clips))
    resume_sigs = _resume_signatures(out_dir) if resume_done else {}

    try:
        for i, clip in enumerate(clips, 1):
            st, et = clip["start_time"], clip["end_time"]
            duration = max(1.5, et - st)
            seek = t0 + st
            total = duration + audio_edit_pad(design)
            hook_title = clip["top_hook_title"]
            safe_hook = safe_name(hook_title, 28) or f"Clip_{i}"
            out_video_name = f"Clip_{i:02d}_{safe_hook}.mp4"
            sig = hashlib.sha1(
                f"{st:.3f}|{et:.3f}|{hook_title}".encode("utf-8")).hexdigest()
            out_video_path = os.path.join(out_dir, out_video_name)

            # Resume / skip checks happen BEFORE any planning or temp-file work
            # so a skipped clip costs nothing.
            if resume_done and i in resume_done:
                prev = resume_done[i]
                if (isinstance(prev, str)
                        and os.path.exists(os.path.join(out_dir, prev))):
                    saved_sig = resume_sigs.get(i)
                    if saved_sig is None or saved_sig == sig:
                        print(f"  ⏭️ [{i}/{len(clips)}] Already completed earlier: {prev}")
                        rendered_files.append((prev, clip))
                        continue
                    print(f"  ♻️ [{i}/{len(clips)}] Saved clip '{prev}' does not "
                          f"match the current edit — re-rendering.")
            if neo(design, "skip_rendered"):
                prior = _already_rendered(out_dir, out_video_name)
                if prior:
                    print(f"  ⏭️ [{i}/{len(clips)}] Already rendered, skipping: {prior}")
                    rendered_files.append((prior, clip))
                    continue

            clip_words = slice_words(all_words, st, et, duration)

            dc_graph = None
            hook_input = None
            dead_plan = []
            hook_local = None
            # Cold Open engine (single concept — drives BOTH strict_hook and
            # cold_open internally; cold_open_engine() is the source of truth).
            strict = cold_open_engine(design)
            if (neo(design, "dead_air") or strict) and pauses:
                dead_plan = build_dead_air_plan(all_words, pauses, st, et,
                                                scenes=scenes, strict=strict)
            if cold_open_engine(design) and clip_words:
                _pay_abs = clip.get("payoff_time")
                _pay_local = None
                _pay_sent = None
                if _pay_abs is not None:
                    try:
                        _pay_local = float(_pay_abs) - st
                    except (TypeError, ValueError):
                        _pay_local = None
                    if _pay_local is not None and not (
                            0.0 <= _pay_local <= (et - st)):
                        _pay_local = None
                if _pay_local is not None:
                    _pw = [w for w in clip_words
                           if w["end"] > _pay_local - 1.5
                           and w["start"] < _pay_local + 6.0]
                    if _pw:
                        _pay_sent = " ".join(w["word"] for w in _pw)[:180]
                hook_local = pick_cold_open_hook(
                    clip_words, et - st, text_model,
                    dead_plan=dead_plan, clip_start=st,
                    payoff_local=_pay_local, payoff_sentence=_pay_sent)
            hook_dur = (hook_local[1] - hook_local[0]) if hook_local else 0.0

            if dead_plan or hook_local:
                saved = sum(e - s for s, e in dead_plan)
                dur_in = et - st
                clip_words = retime_words_for_cold_open(clip_words, hook_local,
                                                        dead_plan, st)
                prepend = ((st + hook_local[0], st + hook_local[1])
                           if hook_local else None)
                total = (hook_dur + output_duration_after_cuts(st, et, dead_plan)
                         + audio_edit_pad(design))
                duration = max(0.5, total - audio_edit_pad(design))
                if dead_plan:
                    print(f"    ⏱️ Dead air: removing {len(dead_plan)} pause(s) "
                          f"({saved:.1f}s of {dur_in:.1f}s) — payoff arrives sooner.")
                if hook_local:
                    print(f"    🎯 Cold open: replaying {hook_dur:.1f}s from "
                          f"{hook_local[0]:.1f}s at 0:00 as the hook.")

            if ai_settings["ai_correct_captions"] and clip_words:
                print(f"  -> Double-checking AI context/typos for Clip {i}...")
                clip_words = correct_clip_captions(clip_words, text_model)

            # Keep the exact caption words that drive the burned-in ASS; the
            # SRT sidecar and QA metadata reuse them so they can never drift.
            final_words = clip_words
            eff_offset = audio_edit_offset(design)

            plan = {"cam_windows": [], "zooms": []}
            if design.get("fx_mode", "none") != "none" and clip_words:
                vision_ok = bool(frames_dir and manifest and manifest.get("frames"))
                planned = None
                if vision_ok and want_vision_plan(design, design["fx_mode"]):
                    print(f"  -> [{i}/{len(clips)}] Planning editor FX from the "
                          f"timecoded screenshots...")
                    planned = vision_fx_plan(
                        design["fx_mode"], st, et, frames_dir, manifest, text_model,
                        transcript_lines=words_to_timed_lines(all_words, st, et),
                        layout=layout or {})
                if planned is None:
                    planned = plan_editor_fx(" ".join(w["word"] for w in clip_words),
                                             duration, design, layout or {}, text_model)
                    if (design["fx_mode"] == "zoom" and planned["zooms"]
                            and design.get("zoom_vision_assist") and vision_ok):
                        planned["zooms"] = refine_zoom_points_with_vision(
                            planned["zooms"], st, frames_dir, manifest, clip_words,
                            layout or {})
                plan = planned
            plan = ensure_hook_zoom(plan, design, duration)

            if design.get("_face_track") and design.get("_face_src"):
                fw, fh = design["_face_src"]
                _face_filter = None
                if dead_plan or hook_local:
                    _retimed_track = _retime_face_track_for_edits(
                        design["_face_track"], st, et, dead_plan, hook_local,
                        t0, total)
                    if _retimed_track:
                        _face_filter = build_face_track_filter(
                            _retimed_track, fw, fh, clip_start=0.0,
                            clip_end=total)
                if _face_filter is None:
                    _face_filter = build_face_track_filter(
                        design["_face_track"], fw, fh,
                        clip_start=seek, clip_end=seek + (et - st))
                design["_face_crop"] = _face_filter

            design["_overlays"] = []
            if manifest and manifest.get("frames"):
                _frames = manifest["frames"]
                _items = (_frames.items() if isinstance(_frames, dict)
                          else ((f.get("file", "?"), f) for f in _frames))
                _lines = []
                for _fn, _meta in list(_items)[:40]:
                    if isinstance(_meta, dict):
                        _t = _meta.get("t", _meta.get("time", "?"))
                        _desc = _meta.get("desc", "")
                    else:
                        _t, _desc = _meta, ""
                    if _desc:
                        _lines.append(f"  {_t}s: {_desc}")
                design["_vision_context"] = "\n".join(_lines)
            if design.get("_use_assets"):
                _proj_root_ov = os.path.abspath(
                    os.path.join(out_dir, os.pardir, os.pardir))
                ov_lib = list_broll_library(_proj_root_ov)
                if ov_lib:
                    ov_text = " ".join(w["word"] for w in clip_words)
                    planned_ov = plan_broll_overlays(
                        ov_text, total, ov_lib, design, text_model, _proj_root_ov)
                    if planned_ov:
                        design["_overlays"] = confirm_overlay_settings(
                            planned_ov, design)
                        print(f"    🎞️ {len(design['_overlays'])} overlay(s) queued.")

            design["sfx_cues"] = []
            if neo(design, "sfx_enabled"):
                _proj_root = os.path.abspath(
                    os.path.join(out_dir, os.pardir, os.pardir))
                _kinds = design.get("_sfx_kinds") or ()
                sfx_lib = list_library("sfx", _proj_root) if "sfx" in _kinds else []
                meme_lib = list_library("meme", _proj_root) if "meme" in _kinds else []
                cue_text = " ".join(w["word"] for w in clip_words)
                cues = plan_sfx_cues(cue_text, total, sfx_lib, meme_lib,
                                     design, text_model)
                if cues:
                    design["sfx_cues"] = cues
                    print(f"    🔊 {len(cues)} sound cue(s) placed: "
                          + ", ".join(f"{c['name']}@{c['at']}s" for c in cues))

            audio_chains, audio_label, audio_extra = build_viral_audio_chain(
                design, total)
            ov_first = 1 + audio_extra.count("-i")

            if design.get("_overlays"):
                vf_filter, ov_inputs = compose_viral_vf_with_overlays(
                    design["crop_mode"], ass_name,
                    design.get("color_grade", False), design, layout or {}, plan,
                    design["_overlays"], fps=src_fps, total=total,
                    first_idx=ov_first)
            else:
                vf_filter = compose_viral_vf(design["crop_mode"], ass_name,
                                             design.get("color_grade", False),
                                             design, layout or {}, plan, fps=src_fps)
                ov_inputs = []

            hook_input = []
            if dead_plan or hook_local:
                hook_idx = 1 + audio_extra.count("-i") + ov_inputs.count("-i")
                if prepend:
                    # prepend is transcript-local; the extra input seeks the
                    # source file directly, so add the trim offset t0.
                    hook_input = ["-ss", f"{t0 + prepend[0]:.2f}",
                                  "-t", f"{max(0.1, prepend[1] - prepend[0]):.3f}",
                                  "-i", video_path]
                dc_graph = build_dead_air_filter(dead_plan, st, fps=src_fps,
                                                 prepend=prepend,
                                                 prepend_idx=(hook_idx if prepend
                                                              else None))

            try:
                design["_keyword_starts"] = pick_keyword_words(final_words, design,
                                                               text_model)
            except (RuntimeError, TypeError, ValueError):
                design["_keyword_starts"] = set()

            build_ass_subtitles(ass_path, final_words, total, hook_title, design,
                                landscape, time_offset=eff_offset)

            eta = ""
            if i > 1:
                elapsed = time.time() - batch_started
                per = elapsed / max(1, i - 1)
                eta = f"  ~{_fmt_eta(per * (len(clips) - i + 1))} left"
            print(f"  -> [{i}/{len(clips)}] Rendering '{out_video_name}' "
                  f"({st:.1f}s to {et:.1f}s)...{eta}")

            if audio_chains and dc_graph:
                audio_chains = [c.replace("[0:a]", "[adcut]") for c in audio_chains]
                body = _vf_onto_label(vf_filter, "vdcut")
                fc = (dc_graph + ";" + body + ";" + ";".join(audio_chains))
                cmd = (["ffmpeg", "-y", "-ss", f"{seek:.2f}", "-i", video_path]
                       + audio_extra + ov_inputs + hook_input
                       + ["-t", f"{total:.2f}", "-filter_complex", fc,
                          "-map", "[vout]", "-map", audio_label]
                       + video_encode_args(design)
                       + ["-c:a", "aac", "-b:a", "192k",
                          "-movflags", "+faststart", out_video_path])
            elif dc_graph:
                body = _vf_onto_label(vf_filter, "vdcut")
                fc = dc_graph + ";" + body
                cmd = (["ffmpeg", "-y", "-ss", f"{seek:.2f}", "-i", video_path]
                        + ov_inputs + hook_input
                        + ["-t", f"{total:.2f}", "-filter_complex", fc,
                        "-map", "[vout]", "-map", "[adcut]"]
                       + video_encode_args(design)
                       + ["-c:a", "aac", "-b:a", "192k",
                          "-movflags", "+faststart", out_video_path])
            elif audio_chains:
                fc = _vf_onto_label(vf_filter, "0:v") + ";" + ";".join(audio_chains)
                cmd = (["ffmpeg", "-y", "-ss", f"{seek:.2f}", "-i", video_path]
                       + audio_extra + ov_inputs
                       + ["-t", f"{total:.2f}", "-filter_complex", fc,
                          "-map", "[vout]", "-map", audio_label]
                       + video_encode_args(design)
                       + ["-c:a", "aac", "-b:a", "192k",
                          "-movflags", "+faststart", out_video_path])
            elif ov_inputs:
                fc = _vf_onto_label(vf_filter, "0:v")
                cmd = (["ffmpeg", "-y", "-ss", f"{seek:.2f}", "-i", video_path]
                       + ov_inputs
                       + ["-t", f"{total:.2f}", "-filter_complex", fc,
                          "-map", "[vout]", "-map", "0:a?"]
                       + video_encode_args(design)
                       + ["-c:a", "aac", "-b:a", "192k",
                          "-movflags", "+faststart", out_video_path])
            else:
                cmd = (["ffmpeg", "-y", "-ss", f"{seek:.2f}", "-i", video_path,
                        "-t", f"{total:.2f}", "-vf", vf_filter]
                       + video_encode_args(design)
                       + ["-c:a", "aac", "-b:a", "192k",
                          "-movflags", "+faststart", out_video_path])
            if run_ffmpeg(cmd, cwd=BASE_DIR, label=f"Clip {i} render",
                          total_duration=total):
                clip["_render_total"] = round(total, 3)
                clip["_hook_local"] = tuple(hook_local) if hook_local else None
                clip["_final_words"] = [dict(w) for w in final_words]
                clip["_srt_offset"] = float(eff_offset)
                clip["_render_mode"] = "normal"
                rendered_files.append((out_video_name, clip))
                _mark_clip_done(out_dir, i, out_video_name, sig)
            else:
                print(f"  🔁 Clip {i} failed — retrying with the same edit, "
                      f"lower encoder load...")
                soft_args = (["-c:v", "libx264", "-preset", "veryfast",
                              "-crf", "23", "-pix_fmt", "yuv420p",
                              "-c:a", "aac", "-b:a", "192k",
                              "-movflags", "+faststart", out_video_path])
                head = _strip_encode_args(cmd)
                ok = run_ffmpeg(head + soft_args, cwd=BASE_DIR,
                                label=f"Clip {i} retry (safe mode)",
                                total_duration=total)
                plain_used = False
                if not ok:
                    print(f"  🔁 Clip {i} retry 2: dropping the cut graph and "
                          f"re-timing captions to the uncut clip...")
                    print(f"     (hook, dead-air cuts and audio edit are dropped "
                          f"for this clip — plain cut, captions in sync.)")
                    plain_design = dict(design)
                    plain_design["audio_edit"] = "none"
                    plain_total = max(1.0, et - st)
                    plain_words = slice_words(all_words, st, et, et - st)
                    if ai_settings["ai_correct_captions"] and plain_words:
                        plain_words = correct_clip_captions(plain_words, text_model)
                    if (plain_design.get("_face_track")
                            and plain_design.get("_face_src")):
                        pfw, pfh = plain_design["_face_src"]
                        plain_design["_face_crop"] = build_face_track_filter(
                            plain_design["_face_track"], pfw, pfh,
                            clip_start=seek, clip_end=seek + (et - st))
                    build_ass_subtitles(ass_path, plain_words, plain_total,
                                        hook_title, plain_design, landscape,
                                        time_offset=0.0)
                    plain_vf = compose_viral_vf(plain_design["crop_mode"], ass_name,
                                                plain_design.get("color_grade", False),
                                                plain_design, layout or {}, plan,
                                                fps=src_fps)
                    plain_cmd = (["ffmpeg", "-y", "-ss", f"{seek:.2f}",
                                  "-i", video_path,
                                  "-t", f"{plain_total:.2f}", "-vf", plain_vf]
                                 + soft_args)
                    ok = run_ffmpeg(plain_cmd, cwd=BASE_DIR,
                                    label=f"Clip {i} retry (plain)",
                                    total_duration=plain_total)
                    if ok:
                        print(f"  ✅ Clip {i} recovered as a plain cut "
                              f"(cold-open/dead-air edits not applied), "
                              f"captions in sync.")
                        total = plain_total
                        plain_used = True
                if ok:
                    clip["_render_total"] = round(total, 3)
                    if plain_used:
                        clip["_hook_local"] = None
                        clip["_final_words"] = [dict(w) for w in plain_words]
                        clip["_srt_offset"] = 0.0
                        clip["_render_mode"] = "plain"
                    else:
                        clip["_hook_local"] = (tuple(hook_local)
                                               if hook_local else None)
                        clip["_final_words"] = [dict(w) for w in final_words]
                        clip["_srt_offset"] = float(eff_offset)
                        clip["_render_mode"] = "normal"
                    rendered_files.append((out_video_name, clip))
                    _mark_clip_done(out_dir, i, out_video_name, sig)
                else:
                    if os.path.exists(out_video_path):
                        try:
                            os.remove(out_video_path)
                        except OSError:
                            pass
                    print(f"  ⚠️ Skipping Clip {i}; continuing with remaining clips.")
                    _mark_clip_failed(out_dir, i)
    finally:
        if os.path.exists(ass_path):
            os.remove(ass_path)
    return rendered_files


def emit_deliverables(rendered, all_words, pauses, design, video_out_dir,
                      video_path, scenes=None):
    """QA gate + .srt sidecars + clip_manifest.json for a finished render batch."""
    strict = cold_open_engine(design)
    wants_cuts = bool(neo(design, "dead_air") or strict)

    def _expected(c):
        """Predicted output length for one clip, teaser included."""
        if c.get("_render_total"):
            return float(c["_render_total"]), []
        st, et = c["start_time"], c["end_time"]
        dur = max(0.5, et - st)
        plan = []
        if wants_cuts and pauses:
            plan = build_dead_air_plan(all_words, pauses, st, et,
                                       scenes=scenes, strict=strict)
        body = output_duration_after_cuts(st, et, plan) if plan else dur
        hook_dur = 0.0
        return body + hook_dur + audio_edit_pad(design), plan

    if neo(design, "qa_gate") and rendered:
        print("  🔎 QA pass:")
        for fname, c in rendered:
            fpath = os.path.join(video_out_dir, os.path.basename(fname))
            expect, _ = _expected(c)
            if os.path.exists(fpath):
                qa_check_render(fpath, expect)
                qa_loudness(fpath)

    if not (neo(design, "srt_sidecar") or neo(design, "clip_manifest")):
        return
    manifest_entries = []
    for fname, c in rendered:
        st, et = c["start_time"], c["end_time"]
        dur = max(1.5, et - st)
        final_words = c.get("_final_words")
        if isinstance(final_words, list):
            # The rendered clip already carries the exact re-timed (and
            # caption-corrected) words that drove the burned-in captions.
            # Reuse them verbatim — never re-derive dead-air/hook cuts here.
            clip_words = [dict(w) for w in final_words if isinstance(w, dict)]
            base_dur = c.get("_render_total") or (dur + audio_edit_pad(design))
            srt_offset = c.get("_srt_offset")
            if srt_offset is None:
                srt_offset = audio_edit_offset(design)
        else:
            clip_words = slice_words(all_words, st, et, dur)
            plan = []
            if wants_cuts and pauses:
                plan = build_dead_air_plan(all_words, pauses, st, et,
                                           scenes=scenes, strict=strict)
            hook_local = c.get("_hook_local")
            if plan or hook_local:
                clip_words = retime_words_for_cold_open(clip_words, hook_local,
                                                        plan, st)
                dur = (output_duration_after_cuts(st, et, plan)
                       + ((hook_local[1] - hook_local[0]) if hook_local else 0.0))
            base_dur = dur + audio_edit_pad(design)
            srt_offset = audio_edit_offset(design)
        if neo(design, "srt_sidecar"):
            srt_out = os.path.splitext(
                os.path.join(video_out_dir, fname))[0] + ".srt"
            words_out = clip_words
            try:
                off = float(srt_offset or 0.0)
            except (TypeError, ValueError):
                off = 0.0
            if off:
                words_out = [{"word": w["word"], "start": w["start"] + off,
                              "end": w["end"] + off} for w in clip_words]
            n_cues = write_srt_from_words(
                srt_out, words_out, base_duration=base_dur)
            if n_cues:
                print(f"    📄 SRT: {os.path.basename(srt_out)} ({n_cues} cues, "
                      f"word-accurate)")
        if neo(design, "clip_manifest"):
            manifest_entries.append({
                "file": fname,
                "start": round(c["start_time"], 2),
                "end": round(c["end_time"], 2),
                "duration": round(c.get("_render_total")
                                  or (c["end_time"] - c["start_time"]), 2),
                "source_duration": round(c["end_time"] - c["start_time"], 2),
                "cold_open": bool(c.get("_hook_local")),
                "hook": c["top_hook_title"],
                "caption": c.get("post_caption", ""),
            })
    if neo(design, "clip_manifest"):
        write_clip_manifest(video_out_dir, manifest_entries,
                            source_label=os.path.basename(video_path))


# ============ 14A. PRESET-FIRST FLOW (Q1/Q2/Q5/Q6/Q7/Q9) ============
# The summary IS the confirmation. Enter on the summary renders immediately.
# Every old question is reachable via [e] (preset edits) or [a] (advanced).
# No question is ever asked that a preset already answers, and no setting is
# asked twice.

def _default_ai_settings(mode="viral"):
    """The values prompt_ai_settings would return if every question were
    answered with the default. Used when the user accepts the preset summary
    without opening [a]→[1]."""
    if mode == "short":
        return {
            "language": "en", "whisper_size": "base", "device": "cpu",
            "perspective": "3rd person", "model_strategy": "flash",
            "ai_correct_captions": True, "clip_count": 1,
            "min_len": 0, "max_len": 0, "strictness": "lenient",
        }
    return {
        "language": "en", "whisper_size": "base", "device": "cpu",
        "perspective": "3rd person", "model_strategy": "flash",
        "ai_correct_captions": True, "clip_count": 3,
        "min_len": 20, "max_len": 60, "strictness": "lenient",
    }


def _ask_preset_choice(project=None):
    """Pick a preset from the menu, or load one from a file.

    Returns (design, loaded_ai): `design` is the design dict with defaults
    applied (or None if the user cancelled the file load), and `loaded_ai` is
    the AI-settings dict saved in the loaded preset file, or None when a
    built-in preset was chosen."""
    _print_preset_menu()
    print("  [f] Load preset from FILE (JSON)")
    choice = input("Select preset, or [f] for file [Enter for 1]: ").strip().lower()

    if choice == "f":
        design, loaded_ai = _load_preset_from_user(project)
        if design is not None:
            # Merge the loaded preset over preset 1's complete design so keys
            # the file doesn't mention still have sane values.
            base = _preset_design("1")
            base.update(design)
            design = base
            apply_neo_defaults(design)
            if not design.get("_preset_name"):
                design["_preset_name"] = "Loaded preset"
            return design, (loaded_ai if isinstance(loaded_ai, dict) else None)
        print("  ↩️ No preset loaded — using default preset 1.")
        choice = "1"

    if choice not in _PRESET_DESIGNS:
        choice = "1"
    name, _b, _d = _PRESET_DESIGNS[choice]
    design = _preset_design(choice)
    design["_preset_name"] = name
    apply_neo_defaults(design)
    return design, None


def _load_preset_from_user(project=None):
    """Let the user pick a preset file from the discovered library, or paste /
    drag-drop a JSON path. Returns (design, ai_settings) or (None, None)."""
    files = list_preset_files(project.root if project else None)
    print("\n  📁 PRESET FILES")
    if files:
        for i, (path, name) in enumerate(files, 1):
            print(f"    [{i}] {name}")
    else:
        print("    (no preset files found)")
    print("    [p] Paste or drag-drop a JSON path")
    print("    [Enter] cancel")

    raw = input("  Select: ").strip()
    if not raw:
        return None, None

    if raw.isdigit() and 1 <= int(raw) <= len(files):
        path = files[int(raw) - 1][0]
    elif raw.lower() == "p":
        raw = input("  Path: ").strip()
        path = world_ready_path(raw)
    else:
        path = world_ready_path(raw)

    if not path or not os.path.isfile(path):
        print(f"  ❌ Not a file: {raw}")
        return None, None

    design, ai_settings, meta = load_preset_file(path)
    if design is None:
        return None, None
    design["_preset_name"] = meta.get("name", "Loaded preset")
    print(f"\n  ✅ Loaded preset: {meta.get('name', '?')}")
    if meta.get("description"):
        print(f"     {meta['description']}")
    return design, ai_settings


def _print_preset_summary(design, ai_settings, mode="viral", extras=None):
    """Human-readable summary of the current design. This IS the confirm step:
    Enter on this screen renders. Every line here reflects a real setting."""
    name = design.get("_preset_name", "Custom")
    extras = extras or set()

    layout_name = {
        "1": "full-screen crop", "2": "blurred canvas",
        "3": "darkened cinema", "4": "mid-zoom 4:3", "5": "landscape pad",
    }.get(design.get("crop_mode", "1"), "?")

    cap_mode = {
        "1": "3-word karaoke", "2": "1-word pop", "3": "2-word duo",
        "4": "boxed pill", "5": "paragraph karaoke", "6": "minimal shadow",
    }.get(design.get("caption_mode", "1"), "?")

    theme = COLOR_THEMES.get(design.get("color_theme", "1"), {"name": "?"})["name"]
    hook_style = design.get("hook_style", "1")
    hook_label = "hook banner" if hook_style != "4" else "no hook banner"
    wm = design.get("wm_text", "")

    fx_mode = design.get("fx_mode", "none")
    fx_name = {
        "none": "none", "zoom": "AI context zooms",
        "split_full": "full-time split", "split_dynamic": "AI split windows",
    }.get(fx_mode, "?")
    if fx_mode == "split_dynamic" and design.get("split_divider"):
        fx_name += " + divider"
    if fx_mode == "zoom" and design.get("zoom_style") == "smooth":
        fx_name += " (smooth requested — falls back to hard)"

    audio_master = "broadcast master" if design.get("audio_mastering") == "broadcast" else "raw mix"
    audio_edit = design.get("audio_edit", "none")
    music = "music bed" if design.get("music_path") else "no music"

    face_mode = design.get("facecam_mode", "no_face")
    if not design.get("face_track"):
        face_label = "static crop" if face_mode != "no_face" else "none"
    else:
        face_label = {
            "facecam": "face-tracked", "podcast": "podcast multi-face",
            "gameplay": "split facecam",
        }.get(face_mode, face_mode)

    cold = "on" if cold_open_engine(design) else "off"
    dead = "on (0.5-9s allowed)" if neo(design, "dead_air") else "off"

    kw = design.get("keyword_style", "off")
    kw_label = f"{kw} (AI picks)" if kw != "off" and design.get("keyword_ai") else kw

    deliv = []
    if neo(design, "srt_sidecar"): deliv.append("SRT")
    if neo(design, "clip_manifest"): deliv.append("manifest")
    if neo(design, "qa_gate"): deliv.append("QA")
    deliv_txt = ", ".join(deliv) if deliv else "none"

    hw = neo(design, "hw_encoder")
    if hw == "cpu":
        gpu_info = _GPU_PROBE_CACHE if _GPU_PROBE_CACHE else {}
        if gpu_info.get("has_gpu"):
            enc = "CPU (safe)  ← GPU available, [a]→[2] to use it"
        else:
            enc = "CPU (safe)"
    else:
        enc = f"GPU ({hw})"

    fact = "on" if (design.get("web_fact_check") or design.get("web_trends")) else "off"

    whisper = ai_settings.get("whisper_size", "base")
    lang = ai_settings.get("language") or "auto"
    device = ai_settings.get("device", "cpu").upper()
    typo = "on" if ai_settings.get("ai_correct_captions") else "off"

    if mode == "viral":
        clips = ai_settings.get("clip_count", 3)
        min_l = ai_settings.get("min_len", 20)
        max_l = ai_settings.get("max_len", 60)
        review = "on" if neo(design, "review_clips") else "off"
        clips_line = f"up to {clips} clip(s)  ·  {min_l}-{max_l}s  ·  review: {review}"
    else:
        clips_line = "whole-span reformat (no moment picking)"

    print("\n" + "═" * 64)
    print(f"  PRESET  : {name}")
    if mode == "short":
        print("  WORKFLOW: Long-form → 9:16 short-form reformat")
        print("            (whole source span kept, no moment picking)")
    print("─" * 64)
    print(f"  Layout     : {layout_name}  ·  {theme}")
    print(f"  Captions   : {cap_mode}  ·  {hook_label}")
    print(f"  Editor FX  : {fx_name}")
    print(f"  Face       : {face_label}")
    print(f"  Audio      : {audio_master}  ·  {audio_edit}  ·  {music}")
    print(f"  Cold Open  : {cold}  ·  dead air: {dead}")
    print(f"  Keywords   : {kw_label}")
    print(f"  Watermark  : {wm if wm else 'none'}")
    print(f"  Deliver    : {deliv_txt}")
    print(f"  Encoder    : {enc}")
    print(f"  Fact-check : {fact}")
    if extras:
        print(f"  Extras     : {', '.join(sorted(extras))}")
    print("─" * 64)
    print(f"  AI         : {whisper} on {device}  ·  lang: {lang}  ·  typo: {typo}")
    print(f"  Clips      : {clips_line}")
    print("═" * 64)


def _prompt_edit_groups(design):
    """The [e] submenu — grouped edits. Deliverables live in [a]→[4],
    web fact-check in [a]→[7]."""
    print("\n  Edit which group?")
    print("    [1] Layout (crop mode)")
    print("    [2] Captions (mode, position, hook banner)")
    print("    [3] Colour & finish (theme, grade, blur, LUT, grain)")
    print("    [4] Audio (mastering, J/L-cut, music)")
    print("    [5] Editor FX (zoom / split / facecam)")
    print("    [6] Watermark")
    groups = input("  Select (comma-separated, Enter to go back): ").strip()
    if not groups:
        return
    picks = {p.strip() for p in groups.replace(" ", "").split(",") if p.strip()}
    if "1" in picks: _pick_layout(design)
    if "2" in picks: _pick_captions(design)
    if "3" in picks: _pick_polish(design)
    if "4" in picks: _pick_audio(design)
    if "5" in picks: _pick_editor_fx(design)
    if "6" in picks: prompt_watermark(design)


def _ask_encoder(design):
    print("\n  Rendering hardware:")
    print("    [1] CPU / libx264 (maximum compatibility) [DEFAULT]")
    print("    [2] Auto-detect GPU (falls back to CPU automatically)")
    if _GPU_PROBE_CACHE.get("has_gpu"):
        print(f"    ℹ️  Detected: {_GPU_PROBE_CACHE.get('encoder') or 'no encoder'} "
              f"+ {_GPU_PROBE_CACHE.get('cuda_devices', 0)} CUDA device(s)")
    hw = input("  Select [Enter for 1]: ").strip()
    if hw == "2":
        design["hw_encoder"] = "auto"
        probe = detect_hw_encoder("auto")
        if probe:
            print(f"  ✅ Verified GPU encoder: {probe['name']}")
        else:
            print("  ℹ️ No working GPU encoder found — this run will use libx264.")
    else:
        design["hw_encoder"] = "cpu"


def _ask_visual_polish(design):
    print("\n  Cinematic 3D LUT (.cube) color grade:")
    lut = input("    LUT path (Enter to skip): ").strip()
    lp = world_ready_path(lut)
    if lut and not lp:
        print("    ⚠️ File not found — skipping LUT.")
    design["lut_path"] = lp

    print("\n  Film Grain (analog texture):")
    g = input("    Strength 0-20 (0 = off) [Enter for 0]: ").strip() or "0"
    try:
        design["film_grain"] = max(0, min(20, int(g)))
    except ValueError:
        design["film_grain"] = 0


def _ask_deliverables_toggle_screen(design):
    """One toggle screen (Q10 = B): press a letter to flip, Enter to return."""
    while True:
        srt = "[x]" if neo(design, "srt_sidecar") else "[ ]"
        man = "[x]" if neo(design, "clip_manifest") else "[ ]"
        qa  = "[x]" if neo(design, "qa_gate") else "[ ]"
        da  = "[x]" if neo(design, "dead_air") else "[ ]"
        snap = "[x]" if neo(design, "snap_sentences") else "[ ]"
        rev = "[x]" if neo(design, "review_clips") else "[ ]"
        reuse = "[x]" if neo(design, "reuse_transcript") else "[ ]"
        skip = "[x]" if neo(design, "skip_rendered") else "[ ]"
        print("\n  DELIVERABLES & WORKFLOW  (press a letter, Enter to return)")
        print(f"    [s] {srt} Export .srt subtitle sidecar")
        print(f"    [m] {man} Write clip_manifest.json")
        print(f"    [q] {qa} Verify render duration / streams (QA gate)")
        print(f"    [d] {da} Aggressive dead-air removal (0.5-9s allowed)")
        print(f"    [n] {snap} Snap clip cuts onto silence")
        print(f"    [v] {rev} Review clip choices before rendering")
        print(f"    [c] {reuse} Reuse cached transcript on re-runs")
        print(f"    [k] {skip} Skip already-rendered clips")
        c = input("  Toggle or Enter to return: ").strip().lower()
        if not c:
            return
        if c == "s": design["srt_sidecar"] = not neo(design, "srt_sidecar")
        elif c == "m": design["clip_manifest"] = not neo(design, "clip_manifest")
        elif c == "q": design["qa_gate"] = not neo(design, "qa_gate")
        elif c == "d": design["dead_air"] = not neo(design, "dead_air")
        elif c == "n": design["snap_sentences"] = not neo(design, "snap_sentences")
        elif c == "v": design["review_clips"] = not neo(design, "review_clips")
        elif c == "c": design["reuse_transcript"] = not neo(design, "reuse_transcript")
        elif c == "k": design["skip_rendered"] = not neo(design, "skip_rendered")
        else: print(f"  ❓ Unknown option '{c}'.")


def _ask_cold_open_and_keywords(design):
    print("\n  COLD OPEN (a.k.a. Hook)")
    print("  Plays the clip's strongest 1-2s line at 0:00, then the full clip.")
    print("  Enables: punchy AI timestamps, frame-1 zoom, impact sound,")
    print("           aggressive dead-air cut.")
    current = "ON" if cold_open_engine(design) else "OFF"
    print(f"\n  Currently: {current}")
    v = input("  Enable Cold Open? [y/N]: ").strip().lower()
    on = v == "y"
    # ONE toggle drives BOTH flags (cold_open + strict_hook) so the two
    # internal keys never drift apart.
    design["cold_open"] = on
    design["strict_hook"] = on
    if on:
        print("  🔥 Cold Open ON")
        if not design.get("fx_mode") or design.get("fx_mode") == "none":
            print("     ⚠️ Editor FX is 'none' — the frame-1 zoom has no effect.")
            print("        Pick 'AI Context Zooms' in [e]→[5] editor FX.")
        if not design.get("sfx_enabled"):
            print("     ⚠️ Sound effects are off — the frame-1 impact sound has no effect.")
            print("        Add [x]→[3] Sound effects in the extras picker.")

    print("\n  CAPTION KEYWORD HIGHLIGHTING (makes the IMPORTANT word pop)")
    print("    [1] Off [DEFAULT]   [2] Scale   [3] Colour   [4] Box")
    ksel = input("  Select [Enter for 1]: ").strip()
    design["keyword_style"] = {"2": "scale", "3": "color", "4": "box"}.get(ksel, "off")
    if design["keyword_style"] != "off":
        design["keyword_ai"] = input(
            "    Let the AI choose the words? [Y/n]: "
        ).strip().lower() != "n"


def _ask_face_tracking(design):
    print("\n  Does this video show a HUMAN FACE the crop should follow?")
    print("    [1] No — gameplay / screen recording [DEFAULT]")
    print("    [2] Yes — facecam or full-face recording (track the face)")
    print("    [3] Podcast / talk-show with 2+ people on screen")
    print("    [4] Yes, but keep the crop static (no tracking)")
    fsel = input("  Select [Enter for 1]: ").strip()
    if fsel == "2":
        design["facecam_mode"] = "facecam"
        design["face_track"] = True
    elif fsel == "3":
        design["facecam_mode"] = "podcast"
        design["face_track"] = True
    elif fsel == "4":
        design["facecam_mode"] = "facecam"
        design["face_track"] = False
    else:
        design["facecam_mode"] = "no_face"
        design["face_track"] = False

    design["save_frames"] = input(
        "\n  Save 720p timestamped screenshots for review? [y/N]: "
    ).strip().lower() == "y"


def _ask_web_fact_check(design):
    print("\n  WEB FACT-CHECK")
    print("  Uses live web search to double-check facts and correct info in")
    print("  clip hooks/captions. Catches misheard words (e.g. 'band' → 'banned')")
    print("  and verifies factual claims before they reach your captions.")
    current = "on" if (design.get("web_fact_check") or design.get("web_trends")) else "off"
    print(f"\n  Currently: {current}")
    design["web_fact_check"] = input(
        "  Enable web fact-check? [y/N]: "
    ).strip().lower() == "y"


def prompt_advanced_settings(design, ai_settings, mode="viral"):
    """The [a] advanced menu. Every option that used to be asked
    unconditionally is now reachable here. Returns (design, ai_settings)."""
    while True:
        print("\n" + "=" * 60)
        print("🔧 ADVANCED SETTINGS")
        print("=" * 60)
        print("  [1] AI settings (language, whisper, perspective, clip count, length)")
        print("  [2] Encoder (CPU / auto-GPU)")
        print("  [3] Visual polish (LUT, film grain)")
        print("  [4] Deliverables & workflow (SRT, manifest, QA, dead-air, caching)")
        print("  [5] Cold Open + keyword highlighting")
        print("  [6] Face tracking")
        print("  [7] Web fact-check")
        print("  [8] Back to summary")
        print("=" * 60)
        c = input("Select [Enter for 8]: ").strip()

        if c == "1":
            ai_settings = prompt_ai_settings(mode=mode)
        elif c == "2":
            _ask_encoder(design)
        elif c == "3":
            _ask_visual_polish(design)
        elif c == "4":
            _ask_deliverables_toggle_screen(design)
        elif c == "5":
            _ask_cold_open_and_keywords(design)
        elif c == "6":
            _ask_face_tracking(design)
        elif c == "7":
            _ask_web_fact_check(design)
        elif c in ("", "8"):
            return design, ai_settings
        else:
            print(f"  ❓ Unknown option '{c}'.")


def prompt_preset_or_custom(mode_label, project=None, mode="viral", initial_ai=None):
    """Preset-first design selection with a summary + edit loop.

    Returns (design, ai_settings, extras) on accept, or (None, None, None) on
    cancel. Enter on the summary renders immediately (Q1). [e] opens edit
    groups, [a] opens advanced, [x] chooses extras, [p] repicks the preset,
    [q] quits without rendering."""
    ai_settings = dict(initial_ai) if initial_ai else _default_ai_settings(mode)
    extras = set()

    design, loaded_ai = _ask_preset_choice(project)
    if design is None:
        return None, None, None
    if isinstance(loaded_ai, dict):
        for _k, _v in loaded_ai.items():
            if _v is not None:
                ai_settings[_k] = _v

    # Watermark is asked once, after preset, before the summary loop.
    prompt_watermark(design)

    while True:
        _print_preset_summary(design, ai_settings, mode, extras)
        print("\n  [Enter] accept and render")
        print("  [e] edit a group    [a] advanced settings")
        print("  [x] choose extras (B-roll, music, SFX, meme, TTS)")
        print("  [p] pick another preset    [q] quit without rendering")
        print("  [s] save this preset to a file")
        g = input("  Choice [Enter to render]: ").strip().lower()

        if g == "":
            return design, ai_settings, extras
        if g == "p":
            design, loaded_ai = _ask_preset_choice(project)
            if design is None:
                return None, None, None
            if isinstance(loaded_ai, dict):
                for _k, _v in loaded_ai.items():
                    if _v is not None:
                        ai_settings[_k] = _v
            if extras:
                extras = set()
                print("  ↩️ Extras were reset — pick them again with [x] "
                      "if you still want them.")
            prompt_watermark(design)
            continue
        if g == "q":
            return None, None, None
        if g == "e":
            _prompt_edit_groups(design)
            continue
        if g == "a":
            design, ai_settings = prompt_advanced_settings(design, ai_settings, mode)
            continue
        if g == "x":
            new_extras = prompt_extras_picker(project, "edit")
            if new_extras != extras:
                design = apply_extras_choices(project, new_extras, design, ai_settings)
                extras = new_extras
            continue
        if g == "s":
            default_name = design.get("_preset_name") or "My Preset"
            name = input(f"  Preset name [{default_name}]: ").strip() or default_name
            fname = (safe_name(name, 50) or "preset") + ".json"
            path = os.path.join(PRESETS_DIR, fname)
            if os.path.exists(path):
                ow = input(f"  '{fname}' already exists. Overwrite? [y/N]: "
                           ).strip().lower()
                if ow != "y":
                    print("  ↩️ Not saved.")
                    continue
            ok_saved = save_preset_file(
                path, design, ai_settings, name=name,
                description=f"Saved from the preset summary ({mode})")
            if ok_saved:
                print(f"  💾 Preset saved to: {path}")
            else:
                print(f"  ❌ Could not save preset to: {path}")
            continue
        print(f"  ❓ Unknown option '{g}'.")


# ================= 15. MODE 1 — VIRAL REELS / TIKTOK CLIPS =================
def run_viral_mode(project=None):
    """MODE 1 — Viral Reels / TikTok / Shorts clips, rendered INSIDE a project.
    Source comes from <project>/clips/, caches go to <project>/analysis/, and
    every render lands in its own <project>/renders/<tag>/ directory."""
    project = ensure_project_dirs(project or select_project())
    print_project_dashboard(project)
    ok, warns = project_checklist(project)
    for w in warns:
        print(f"   ℹ️ {w}")
    if not ok:
        print("\n❌ This project cannot render yet — fix the item(s) above.")
        return

    video_path, ingest = select_source_video(project)

    # Preset-first flow (summary IS the confirm; Enter renders).
    result = prompt_preset_or_custom("MODE 1 — VIRAL MOMENTS", project, mode="viral")
    if not result or result[0] is None:
        print("\n↩️ Cancelled — nothing was rendered.")
        return
    design, ai_settings, extras = result

    maybe_ask_sharpen(video_path, design)

    video_basename = os.path.splitext(os.path.basename(video_path))[0]
    safe_video_name = safe_name(video_basename, 40) or "Video"

    # --- E2: offer to resume an interrupted batch -------------------------
    video_out_dir = None
    render_tag = ""
    resume_done, resume_failed = {}, set()
    resumable = find_resumable_render(project, source_tag=safe_video_name)
    if resumable:
        folder, done_map, failed_set = resumable
        print(f"\n⏸️ Found an unfinished render from earlier:")
        print(f"   {os.path.basename(folder)}  ({len(done_map)} clip(s) completed)")
        pick = input("  [1] Start a fresh render   [2] Resume that one "
                     "[Enter for 1]: ").strip()
        if pick == "2":
            video_out_dir = folder
            render_tag = os.path.basename(folder)
            resume_done, resume_failed = done_map, failed_set
            print(f"  ▶️ Resuming — {len(resume_done)} clip(s) will be skipped.")
            try:
                with open(os.path.join(folder, "render_settings.json"),
                          "r", encoding="utf-8") as f:
                    saved = json.load(f)
                design.update({k: v for k, v in (saved.get("design") or {}).items()
                               if v is not None})
                ai_settings.update({k: v for k, v in (saved.get("ai") or {}).items()
                                    if v is not None})
                print("  ♻️ Restored the design settings saved with that batch.")
            except (OSError, json.JSONDecodeError):
                pass
    if not video_out_dir:
        video_out_dir, render_tag = project.new_render_dir(safe_video_name)
    print(f"\n📦 Render output: {video_out_dir}")
    try:
        with open(os.path.join(video_out_dir, "render_settings.json"),
                  "w", encoding="utf-8") as f:
            json.dump({"design": design, "ai": ai_settings}, f, indent=2, default=str)
    except (OSError, TypeError):
        pass

    trim = ingest if (ingest and ingest.get("trim_end")) else None
    in_args = (["-ss", f"{trim['trim_start']:.2f}"] if trim else []) + ["-i", video_path]
    limit = (trim["trim_end"] - trim["trim_start"]) if trim else None

    temp_audio = temp_path("temp_audio_*.wav")
    try:
        transcript, all_words, total_duration = transcribe_cached(
            project, video_path, temp_audio, ai_settings, trim, in_args, limit,
            force=not neo(design, "reuse_transcript"))
    finally:
        if os.path.exists(temp_audio):
            os.remove(temp_audio)

    pauses, scenes = [], []
    if (neo(design, "snap_sentences") or neo(design, "dead_air")
            or cold_open_engine(design)):
        print("\n🔇 Analysing speech pauses (for clean cut points)...")
        pauses = load_pauses(project, video_path, ai_settings, trim)
        print(f"    ✅ Found {len(pauses)} pause(s).")
    if neo(design, "dead_air"):
        print("    🎞️ Detecting visual transitions (so cuts never slice one)...")
        scenes = load_scenes(project, video_path, ai_settings, trim)
        print(f"    ✅ Found {len(scenes)} transition(s).")

    frame_seek = (["-ss", f"{trim['trim_start']:.2f}",
                   "-t", f"{trim['trim_end'] - trim['trim_start']:.2f}"] if trim else None)
    layout = None
    frames_dir = frame_files = manifest = None
    if design.get("fx_mode", "none") != "none":
        needs_frames = not (design["fx_mode"] == "split_full"
                            and not design.get("fx_autodetect", True))
        if needs_frames:
            frames_dir = os.path.join(video_out_dir, "Vision_Frames")
            frame_files, manifest = extract_vision_frames(video_path, frames_dir,
                                                           seek_args=frame_seek)
        if frame_files:
            layout = detect_video_layout(frames_dir, frame_files, manifest)
            layout = confirm_detected_layout(layout, frames_dir)
        else:
            layout = {"has_facecam": False, "cam_box": None, "cam_type": "none",
                      "corner": None, "size": "medium", "roi_hints": ""}
        if not design.get("fx_autodetect", True) and design["fx_mode"].startswith("split"):
            layout = {"has_facecam": True, "cam_box": None, "cam_type": "webcam_rect",
                      "corner": design.get("cam_corner", "bottom_left"),
                      "size": design.get("cam_size", "medium"),
                      "roi_hints": (layout or {}).get("roi_hints", "")}
        if design["fx_mode"].startswith("split") and not layout.get("has_facecam"):
            print("\n⚠️ No facecam detected in this video.")
            fb = input("  [1] Continue WITHOUT split screen   [2] Switch to AI Context "
                       "Zooms [Enter for 1]: ").strip()
            if fb == "2":
                design["fx_mode"] = "zoom"
                design.setdefault("zoom_level", 1.35)
                if not frames_dir:
                    frames_dir = project.analysis("frames", safe_video_name)
                    frame_files, manifest = extract_vision_frames(video_path, frames_dir,
                                                                   seek_args=frame_seek)
            else:
                design["fx_mode"] = "none"

    if neo(design, "face_track") and design.get("facecam_mode", "no_face") != "no_face":
        prepare_face_tracking(video_path, design, project, safe_video_name, trim)

    if neo(design, "save_frames") and not frame_files:
        print("\n📸 Saving 720p timestamped screenshots for your review (1 per "
              f"{neo(design, 'frame_interval'):g}s)...")
        shots_dir = os.path.join(video_out_dir, "Vision_Frames")
        shots, shot_manifest = extract_vision_frames(
            video_path, shots_dir, interval=float(neo(design, "frame_interval")),
            seek_args=frame_seek)
        if shots:
            print(f"    ✅ {len(shots)} screenshot(s) saved to:")
            print(f"       {shots_dir}")

    text_model = get_subscription_text_model(ai_settings["model_strategy"])

    # Web fact-check (Q6): search once based on the transcript, then feed the
    # results into the clip-finding prompt so the AI can correct claims.
    fact_context = ""
    if design.get("web_fact_check") or design.get("web_trends"):
        print("\n🌐 Web fact-check: searching for information to verify claims...")
        _query_words = " ".join(transcript.split()[:20]) if transcript else ""
        if _query_words:
            fact_context = headless_web_search(_query_words, max_results=5)
        else:
            fact_context = headless_web_search(
                safe_video_name.replace('_', ' '), max_results=5)

    ai_settings = dict(ai_settings)
    ai_settings["clip_count"] = sanity_clip_count(
        ai_settings["clip_count"], total_duration, float(ai_settings["min_len"]))

    clips = find_viral_clips(transcript, ai_settings, total_duration, text_model,
                             fact_context, all_words=all_words, pauses=pauses,
                             project=project,
                             strict_hook=cold_open_engine(design))
    if clips:
        clips = dedupe_clips(clips)
    if neo(design, "review_clips") and clips:
        clips = review_clips(
            clips, all_words, pauses, ai_settings, text_model,
            min_l=float(ai_settings["min_len"]),
            max_l=float(ai_settings["max_len"]),
            total_duration=total_duration)
    if neo(design, "snap_sentences") and clips:
        before = [(c["start_time"], c["end_time"]) for c in clips]
        clips = snap_clips_to_sentences(clips, all_words,
                                        float(ai_settings.get("min_len", 1.5) or 1.5))
        nudged = sum(1 for a, c in zip(before, clips) if (a[0], a[1]) != (c["start_time"], c["end_time"]))
        print(f"    ✂️ Snapped {nudged}/{len(clips)} clip boundary set(s) to word edges.")
    rendered = render_viral_clips(video_path, clips, all_words, video_out_dir,
                                  design, ai_settings, text_model,
                                  layout, frames_dir, frame_files, manifest, ingest,
                                  pauses=pauses, resume_done=resume_done,
                                  scenes=scenes)
    emit_deliverables(rendered, all_words, pauses, design,
                      video_out_dir, video_path, scenes=scenes)

    info_path = os.path.join(video_out_dir, "TikTok_Reels_Post_Copy.txt")
    with open(info_path, "w", encoding="utf-8") as f:
        f.write(f"SOURCE VIDEO : {os.path.basename(video_path)}\n")
        f.write(f"COLOR THEME  : {COLOR_THEMES[design['color_theme']]['name']}\n")
        if trim:
            f.write(f"TRIM WINDOW  : {trim['trim_start']:.1f}s - {trim['trim_end']:.1f}s "
                    f"(pre-ingestion trim)\n")
        if design.get("web_fact_check") or design.get("web_trends"):
            f.write("FACT-CHECK   : enabled (web search)\n")
        if design.get("fx_mode", "none") != "none":
            f.write(f"EDITOR FX    : {design['fx_mode']}\n")
        if design.get("zoom_style") == "smooth":
            f.write("ZOOM MOTION   : interpolated ease-in (whip zoom)\n")
        if design.get("audio_edit", "none") != "none":
            f.write(f"AUDIO EDIT   : {design['audio_edit']} ({JCUT_LAG}s offset)\n")
        if design.get("audio_mastering") == "broadcast":
            f.write("AUDIO MASTER : broadcast loudnorm + room bed\n")
        f.write("\n")
        for fname, c in rendered:
            f.write(f"=== FILE: {fname} ===\n")
            f.write(f"Timestamp : {c['start_time']:.1f}s - {c['end_time']:.1f}s\n")
            f.write(f"Top Hook  : {c['top_hook_title']}\n")
            f.write(f"Post Copy : {c['post_caption']}\n\n")

    project.save_state({"schema": 1, "last_mode": "viral",
                        "last_clip": os.path.relpath(video_path, project.root),
                        "last_render": render_tag,
                        "last_design": {k: v for k, v in design.items()
                                        if isinstance(v, (str, int, float, bool))},
                        "updated": time.strftime("%Y-%m-%d %H:%M:%S")})

    print("\n" + "=" * 56)
    print(f"✅ DONE! Generated {len(rendered)} clip(s) inside:\n   {video_out_dir}")
    print("=" * 56)
    for fname, _ in rendered:
        print(f"  🎬 {fname}")
    print(f"  📝 Social Copy & Hooks: {os.path.basename(info_path)}")


def select_whop_project(project=None):
    """CAMPAIGN mode now runs inside the SAME project system as viral mode.
    Kept for backwards compatibility — returns the project root path."""
    proj = ensure_project_dirs(project or select_project())
    print_project_dashboard(proj)
    return proj.root


def prompt_whop_settings():
    print("\n🎯 --- CAMPAIGN VIDEO STRATEGY --- 🎯")
    video_intent = input("What kind of video are we making? (e.g., 'UGC Ad', "
                         "'Top 5 Features', 'Fast-paced hook'): ").strip() or "UGC Ad"

    print("\n🎙️ --- AUDIO PIPELINE --- 🎙️")
    audio_mode = input("Audio Source (1: AI Voiceover + Local TTS, 2: Original Video "
                       "Spoken Audio) [Default 1]: ").strip() or "1"

    tts_voice = "en-US-AndrewNeural"
    if audio_mode == "1":
        print("\n🗣️ --- TTS VOICE SELECTION --- 🗣️")
        v_choice = input("TTS Voice (1: Andrew/Natural Male, 2: Aria/Engaging Female, "
                         "3: Brian/Deep Storyteller, 4: Emma/Upbeat Female) [Default 1]: ").strip() or "1"
        tts_voice = {"1": "en-US-AndrewNeural", "2": "en-US-AriaNeural",
                     "3": "en-US-BrianNeural", "4": "en-US-EmmaNeural"}.get(
                         v_choice, "en-US-AndrewNeural")

    print("\n⚙️ --- AI PROCESSING SETTINGS --- ⚙️")
    lang_choice = input("Spoken language (1: English, 2: Tagalog, 3: Auto) [Default 1]: ").strip() or "1"
    language = "tl" if lang_choice == "2" else (None if lang_choice == "3" else "en")

    whisp_choice = input("Local Whisper Size (1: tiny, 2: base, 3: small) [Default 2]: ").strip() or "2"
    whisper_size = {"1": "tiny", "2": "base", "3": "small"}.get(whisp_choice, "base")

    device = "cuda" if input("Hardware (1: CPU, 2: GPU/CUDA) [Default 1]: ").strip() == "2" else "cpu"
    perspective = "1st person" if input("Top Hook Perspective (1: 1st Person, 2: 3rd Person) "
                                        "[Default 2]: ").strip() == "1" else "3rd person"
    model_strategy = "reasoning" if input("AI Model Strategy (1: Flash/Fast, 2: Reasoning/Thinking) "
                                          "[Default 1]: ").strip() == "2" else "flash"
    ai_correct_captions = input("AI Typo Correction (1: Yes, 2: No) [Default 1]: ").strip() != "2"

    return {"video_intent": video_intent, "audio_mode": audio_mode, "language": language,
            "whisper_size": whisper_size, "device": device, "perspective": perspective,
            "model_strategy": model_strategy, "ai_correct_captions": ai_correct_captions,
            "clip_count": 1, "min_len": 20, "max_len": 60, "strictness": "lenient",
            "tts_voice": tts_voice}


def prompt_whop_design_options():
    """LEGACY campaign design questionnaire. KEPT for backward compat with
    run_whop_mode's direct-call path (which is never invoked from main.py).
    The primary Extras path uses prompt_preset_or_custom() instead."""
    print("\n🎨 --- VIDEO DESIGN LAYOUTS (full design engine) --- 🎨")
    crop_mode = input("Layout (1: 9:16 Full-Screen, 2: 9:16 Blurred Canvas, 3: 9:16 Dark "
                      "Cinema, 4: 9:16 Mid-Zoom 4:3) [Default 1]: ").strip() or "1"
    if crop_mode not in ("1", "2", "3", "4"):
        crop_mode = "1"

    color_theme = input("Color Theme (1: Hormozi Gold, 2: MrBeast Blue, 3: Matrix Lime, "
                        "4: Fiery Coral, 5: Hot Magenta) [Default 1]: ").strip() or "1"
    if color_theme not in COLOR_THEMES:
        color_theme = "1"

    print("\n📝 --- CAPTION & HOOK STYLES --- 📝")
    caption_mode = input("Caption Style (1: 3-Word Karaoke, 2: 1-Word Pop, 3: 2-Word Duo, "
                         "4: Boxed, 5: Paragraph Karaoke, 6: Minimalist Drop-Shadow) "
                         "[Default 1]: ").strip() or "1"
    if caption_mode not in ("1", "2", "3", "4", "5", "6"):
        caption_mode = "1"
    hook_style = input("Hook Style (1: Two-Tone, 2: Dark Banner, 3: Minimalist, 4: None) "
                       "[Default 1]: ").strip() or "1"
    if hook_style not in ("1", "2", "3", "4"):
        hook_style = "1"
    caption_pos = input("Caption Position (1: Lower-Third, 2: Center, 3: Below Center) "
                       "[Default 1]: ").strip() or "1"
    if caption_pos not in ("1", "2", "3"):
        caption_pos = "1"

    print("\n💧 --- WATERMARK --- 💧")
    wm_text = input("Watermark text (Enter to skip): ").strip()
    wm_pos = "1"
    if wm_text:
        wm_pos = input("Watermark Pos (1: Top-Right Hidden, 2: Mid-Right, 3: Mid-Left, "
                       "4: Bottom) [Default 1]: ").strip() or "1"
        if wm_pos not in ("1", "2", "3", "4"):
            wm_pos = "1"

    color_grade = input("\nApply color grade (eq=saturation=1.15:contrast=1.05)? [Y/n]: "
                        ).strip().lower() != "n"

    design = {"crop_mode": crop_mode, "color_theme": color_theme, "caption_mode": caption_mode,
              "hook_style": hook_style, "caption_pos": caption_pos, "wm_text": wm_text,
              "wm_pos": wm_pos, "color_grade": color_grade}
    design.update(prompt_editor_fx(whop=True))
    design = prompt_premium_expansion(design)
    return design


def prompt_whop_context_options(project_path):
    print("\n🧩 --- CONTEXT, ASSETS & START POINT --- 🧩")
    regenerate = False
    if (os.path.exists(os.path.join(project_path, P_ANALYSIS, "blueprint.txt"))
            or os.path.exists(os.path.join(project_path, "Whop_Guidelines_Context.txt"))):
        c = input("Found cached blueprint. (1: Reuse, 2: Regenerate fresh PDF + web search) "
                  "[Default 1]: ").strip()
        regenerate = c == "2"

    asset_mode = input("Asset Mode (1: Auto AI Placement, 2: Natural Language Instructions, "
                       "3: None) [Default 3]: ").strip() or "3"
    if asset_mode not in ("1", "2", "3"):
        asset_mode = "3"

    nl_instructions = ""
    if asset_mode == "2":
        nl_instructions = input("Enter placement rules (e.g., 'Flash the logo when I mention "
                                "sales'): ").strip()

    start_mode = "1"
    start_time = 0.0
    if input("B-roll start point (1: Random, 2: Specific time) [Default 1]: ").strip() == "2":
        start_mode = "2"
        try:
            start_time = max(0.0, float(input("  Start time in seconds: ").strip() or "0"))
        except ValueError:
            print("  ⚠️ Invalid number; using random start.")
            start_mode = "1"

    return {"regenerate": regenerate, "asset_mode": asset_mode,
            "nl_instructions": nl_instructions, "start_mode": start_mode,
            "start_time": start_time}


def generate_ai_voiceover_scripts(whop_context, ai_settings, text_model):
    print(f"\n☁️ Asking AI ('{text_model}') to write an Anti-Slop Voiceover Script...")
    sys_prompt = (
        "You are an elite, raw TikTok/Reels creator writing voiceover scripts.\n"
        "STRICT ANTI-AI-SLOP RULES:\n"
        "1. Must sound 100% human, casual, punchy, conversational, and direct.\n"
        "2. NO CRINGE BUZZWORDS allowed (do NOT use: 'delve', 'revolutionize', "
        "'game-changer', 'tapestry').\n"
        "3. Speak off-the-cuff. Use short sentences.\n\n"
        "Return ONLY raw JSON in this format:\n"
        '{"scripts": [{"title": "HOOK TITLE", "text": "Yo, stop scrolling right now, because..."}]}'
        + JSON_CONTRACT
    )
    user_prompt = (f"Context:\n{whop_context}\n\nVideo Intent: {ai_settings['video_intent']}\n"
                   f"Perspective: {ai_settings['perspective']}\n"
                   "Write exactly 1 highly optimized script.")
    try:
        raw = nano_gpt_chat([{"role": "system", "content": sys_prompt},
                             {"role": "user", "content": user_prompt}],
                            text_model, temperature=0.7, timeout=180)
        data = extract_json(raw, "object")
        raw_scripts = data.get("scripts") if isinstance(data, dict) else None
        if not isinstance(raw_scripts, list):
            return []
        return [s for s in raw_scripts if isinstance(s, dict)]
    except (RuntimeError, TypeError, ValueError, KeyError, AttributeError) as e:
        print(f"❌ AI Script Gen Error: {e}")
        return [{"title": "WATCH THIS",
                 "text": "Hey guys, check out this awesome offer right now."}]


def find_whop_clips(transcript, whop_context, ai_settings, total_duration, text_model):
    print(f"\n☁️ Asking AI ('{text_model}') to extract the best clip from the original audio...")
    sys_prompt = ("You are an expert video editor. Extract the single best clip. Return ONLY "
                  "raw JSON:\n"
                  '{"clips": [{"start_time": 0.0, "end_time": 30.0, "top_hook_title": "TITLE"}]}')
    user_prompt = (f"Context:\n{whop_context}\n\nLength Rules: {ai_settings['min_len']}s to "
                   f"{ai_settings['max_len']}s.\nTranscript ({total_duration:.1f}s):\n"
                   f"{transcript[:30000]}")
    try:
        raw = nano_gpt_chat([{"role": "system", "content": sys_prompt},
                             {"role": "user", "content": user_prompt}],
                            text_model, temperature=0.4, timeout=180)
        data = extract_json(raw, "object")
        raw_clips = data.get("clips") if isinstance(data, dict) else None
        if not isinstance(raw_clips, list):
            return []
        return [c for c in raw_clips if isinstance(c, dict)]
    except (RuntimeError, TypeError, ValueError, KeyError, AttributeError):
        return [{"start_time": 0, "end_time": min(ai_settings["max_len"], total_duration),
                 "top_hook_title": "WATCH THIS"}]


def plan_clip_assets(transcript_text, duration, available_assets, design, text_model):
    """LLM-scheduled overlays with clamping + validity filtering."""
    if design.get("asset_mode", "3") == "3" or not available_assets:
        return []
    print(f"    -> AI intelligently placing {len(available_assets)} assets over timeline...")
    mode_instructions = ("Auto-pick best moments to show assets based on their visual "
                         "descriptions." if design["asset_mode"] == "1"
                         else f"Follow strict instructions: '{design['nl_instructions']}'")
    assets_context = "\n".join(f"- Filename: {a['filename']} | Visual Content: {a['description']}"
                               for a in available_assets)
    sys_prompt = ("You are a video editor overlaying visual assets based on the spoken "
                  "transcript. Return ONLY raw JSON:\n"
                  '{"assets": [{"filename": "logo.png", "start": 2.5, "end": 6.0}]}')
    user_prompt = (f"Assets:\n{assets_context}\n\nRules: {mode_instructions}\n"
                   f"Total Duration: {duration}s\nTranscript:\n{transcript_text}")
    try:
        raw = nano_gpt_chat([{"role": "system", "content": sys_prompt},
                             {"role": "user", "content": user_prompt}],
                            text_model, temperature=0.3, timeout=90)
        data = extract_json(raw, "object")
    except (RuntimeError, TypeError, ValueError, KeyError, AttributeError):
        return []

    if not isinstance(data, dict):
        return []
    raw_assets = data.get("assets")
    if not isinstance(raw_assets, list):
        return []

    valid_names = {a["filename"] for a in available_assets}
    planned = []
    for a in raw_assets:
        if not isinstance(a, dict):
            continue
        fn = a.get("filename")
        if not isinstance(fn, str) or fn not in valid_names:
            continue
        st = as_float(a.get("start"), 0.0, lo=0.0, hi=duration)
        en = as_float(a.get("end"), 0.0, lo=0.0, hi=duration)
        if st is None or en is None:
            continue
        en = max(st + 0.5, en)
        if en - st < 0.5:
            continue
        planned.append({"filename": fn, "start": st, "end": en})
    return planned


def _ask_sfx_ceiling():
    """Confirm how loud sound effects may ever get."""
    print("\n    How loud may sound effects / meme sounds get?")
    print("      [1] Subtle — sits under the voice          (max 0.50)")
    print("      [2] Punchy but safe — audible, never harsh  (max 0.70) [DEFAULT]")
    print("      [3] Loud — comedic impact, can still sting  (max 0.90)")
    c = input("  Select [Enter for 2]: ").strip()
    ceiling = {"1": 0.50, "3": 0.90}.get(c, 0.70)
    if c == "3":
        print("    ⚠️ At 0.90 a loud meme sound can be uncomfortable on "
              "headphones.")
    print(f"    ✅ Sound effects capped at {ceiling:.2f}")
    return ceiling


def plan_sfx_cues(transcript_text, duration, sfx_lib, meme_lib, design, text_model):
    """LLM-scheduled SFX / meme sounds, mirroring plan_clip_assets()."""
    libs = []
    if "sfx" in design.get("_sfx_kinds", ("sfx", "meme")):
        libs += [("sfx", p, n) for p, n in sfx_lib]
    if "meme" in design.get("_sfx_kinds", ("sfx", "meme")):
        libs += [("meme", p, n) for p, n in meme_lib]
    if not libs:
        return []

    by_name = {n: (p, kind) for kind, p, n in libs}
    listing = "\n".join(f"- {n}  [{kind}]" for kind, _p, n in libs)

    # Cold Open engine (single concept — covers both strict_hook and cold_open).
    _is_cold = cold_open_engine(design)

    anchor = None
    if _is_cold:
        wanted = ("boom", "impact", "whoosh", "hit", "bass", "slam", "punch")
        for word in wanted:
            for kind, p, n in libs:
                if word in str(n).lower():
                    ceil = float(design.get("_sfx_ceiling", 0.70) or 0.70)
                    anchor = {"path": p, "name": n, "at": 0.0,
                              "volume": round(min(0.85, ceil), 2)}
                    break
            if anchor:
                break
        if anchor:
            print(f"    ⚡ Cold Open: anchoring {anchor['name']} at 0.0s "
                  f"({anchor['volume']:.2f}).")
    _max_cues = min(int(design.get("_sfx_max", 6) or 6), 3) if _is_cold \
        else int(design.get("_sfx_max", 6) or 6)
    _no_early = 0.8 if _is_cold else 0.0
    sys_prompt = (
        "You are a professional short-form sound designer. You place sound "
        "effects ONLY where they punctuate something specific.\n"
        "Return ONLY raw JSON with EXACTLY these keys, numbers unquoted:\n"
        '{"sfx": [{"filename": "vine-boom.mp3", "at": 3.5, "volume": 0.8}]}\n'
        "No prose, no markdown, no comments, no extra keys. "
        'Return {"sfx": []} when nothing genuinely fits.' + JSON_CONTRACT)
    user_prompt = (
        f"Available sounds (filename [kind]):\n{listing}\n\n"
        f"Clip duration: {duration:.1f}s\n\n"
        "HARD RULES:\n"
        f"- At most {_max_cues} cues. Fewer is better. ZERO is the correct "
        "answer for most clips.\n"
        "- NEVER place a sound on every word or on a fixed interval. Do not "
        "spread sounds evenly through the clip.\n"
        "- Only trigger a sound when it does ONE of these:\n"
        "    * lands exactly on the punchline / the moment a joke resolves\n"
        "    * accents a visual beat (a reveal, a hard cut, an object shown)\n"
        "    * marks a narrative turn (a reversal, a number, a consequence)\n"
        "- Do NOT add sounds for ordinary narration, greetings, setup, or "
        "transitions that are already punctuated.\n"
        "- 'at' is SECONDS from the start of this clip, 0.0 to "
        f"{max(0.0, duration - 0.3):.1f}. 'volume' is 0.0 to 1.0.\n"
        f"- Never place a cue earlier than {_no_early:.1f}s"
        + (" (the frame-1 hook anchor already owns 0.0)." if _no_early else ".") + "\n"
        f"- Never place two cues within 0.8s of each other.\n"
        "- Match the sound's character to the moment: a boom for a reveal, a "
        "whoosh for a transition, a pop for a small accent.\n\n"
        f"Timestamped transcript:\n{transcript_text[:6000]}")
    try:
        raw = nano_gpt_chat([{"role": "system", "content": sys_prompt},
                             {"role": "user", "content": user_prompt}],
                            text_model, temperature=0.3, timeout=90)
        data = extract_json(raw, "object")
    except (RuntimeError, TypeError, ValueError, KeyError, AttributeError):
        data = None

    raw_cues = data.get("sfx") if isinstance(data, dict) else None
    if not isinstance(raw_cues, list):
        raw_cues = []

    planned = [dict(anchor)] if anchor else []
    used_at = [0.0] if anchor else []
    max_cues = _max_cues
    for cue in raw_cues:
        if len(planned) >= max_cues:
            break
        if not isinstance(cue, dict):
            continue
        name = cue.get("filename")
        if not isinstance(name, str) or name not in by_name:
            continue
        at = as_float(cue.get("at"), 0.0, lo=0.0, hi=max(0.0, duration - 0.3))
        vol = as_float(cue.get("volume"), 0.85, lo=0.0, hi=1.0)
        if at is None or vol is None:
            continue
        if _no_early and at < _no_early - 1e-6:
            continue
        if any(abs(at - prev) < 0.8 for prev in used_at):
            continue
        used_at.append(at)
        path, _kind = by_name[name]
        ceiling = float(design.get("_sfx_ceiling", 0.70) or 0.70)
        planned.append({"path": path, "name": name, "at": round(at, 2),
                        "volume": max(0.0, min(ceiling, vol))})
        if len(planned) >= max_cues:
            break
    return planned


def plan_broll_overlays(clip_text, total, library, design, text_model, project_root):
    """AI plans B-roll/overlay windows from ALL available context."""
    if not library:
        return []
    context, used = build_broll_context(project_root, clip_text, design)
    if used:
        print(f"    🧠 Overlay context: {', '.join(used)}")

    listing = "\n".join(f"- {name}  [{src}]" for _p, name, src in library)
    sys_prompt = (
        "You are a video editor placing B-roll/overlay assets over a short-form "
        "vertical video. Return ONLY raw JSON:\n"
        '{"overlays": [{"filename": "logo.png", "start": 2.5, "end": 6.0}]}\n'
        "Rules: use ONLY the listed filenames; windows must lie inside the clip; "
        "each window 0.8-5s; never overlap two overlays; do not cover the whole "
        "clip with assets." + JSON_CONTRACT)
    user_prompt = (f"Available assets:\n{listing}\n\nClip duration: {total:.1f}s\n"
                   f"\n{context}")
    try:
        raw = nano_gpt_chat([{"role": "system", "content": sys_prompt},
                             {"role": "user", "content": user_prompt}],
                            text_model, temperature=0.3, timeout=120)
        data = extract_json(raw, "object")
    except (RuntimeError, TypeError, ValueError, KeyError, AttributeError):
        return []

    if not isinstance(data, dict):
        return []
    raw_overlays = data.get("overlays")
    if not isinstance(raw_overlays, list):
        return []

    by_name = {n: p for p, n, _s in library}
    planned = []
    for a in raw_overlays:
        if not isinstance(a, dict):
            continue
        name = a.get("filename")
        if not isinstance(name, str) or name not in by_name:
            continue
        try:
            st = float(a.get("start", 0.0))
            en = float(a.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        st = min(max(0.0, st), max(0.0, total - 0.5))
        en = min(max(st + 0.8, en), total)
        planned.append({"filename": name, "path": by_name[name],
                        "start": round(st, 2), "end": round(en, 2)})
    planned.sort(key=lambda x: x["start"])
    cleaned, last_end = [], -1.0
    for a in planned:
        if a["start"] < last_end:
            continue
        cleaned.append(a)
        last_end = a["end"]
    return cleaned


def confirm_overlay_settings(overlays, design):
    """Per-overlay: blur behind it? and how does it enter?"""
    if not overlays:
        return []
    print("\n   🎞️ Planned B-roll / overlays:")
    for i, a in enumerate(overlays, 1):
        print(f"     [{i}] {a['filename']}  {a['start']:.1f}s → {a['end']:.1f}s")

    for i, a in enumerate(overlays, 1):
        print(f"\n   --- Overlay {i} of {len(overlays)}: {a['filename']} ---")
        b = input("   Blur the video behind it? [y/N]: ").strip().lower()
        a["blur"] = b in ("y", "yes")
        print("   How does it enter/leave?  [1] hard cut  [2] smooth fade + slide")
        t = input("   Select [Enter for 1]: ").strip()
        if t == "2":
            a["transition"] = "smooth"
            d = input("     Slide in from (l/r/t/b) [Enter for centre]: "
                      ).strip().lower()
            a["direction"] = {"l": "left", "r": "right", "t": "top",
                              "b": "bottom"}.get(d, "center")
        else:
            a["transition"] = "flat"

    print("\n   Summary:")
    for i, a in enumerate(overlays, 1):
        bl = "blurred background" if a["blur"] else "sharp background"
        tr = ("smooth slide from %s" % a.get("direction", "centre")
              if a.get("transition") == "smooth" else "hard cut")
        print(f"     [{i}] {a['filename']} · {bl} · {tr}")
    return overlays


def check_short_video_assets(assets, project_dir, design):
    """Part 1.1 user gate: for each asset shorter than its scheduled window, ask
    freeze / loop / cut and remember the decision for the renderer."""
    design.setdefault("_asset_behavior", {})
    for a in assets:
        if not a["filename"].lower().endswith((".mp4", ".mov", ".gif")):
            continue
        p = os.path.join(_project_assets_dir(project_dir), a["filename"])
        ad = get_video_duration(p)
        if ad is None or ad >= (a["end"] - a["start"]) - 0.05:
            continue
        warn_short_video_assets([a], project_dir)
        print(f"     Asset '{a['filename']}' is shorter than its scheduled time window. "
              "How should it behave?")
        print("     [1] Freeze it gracefully on the final frame")
        print("     [2] Loop the asset continuously for the full duration")
        print("     [3] Cut the display window early when the asset ends")
        c = input("     Select [Enter for 1]: ").strip()
        design["_asset_behavior"][a["filename"]] = {"2": "loop", "3": "cut"}.get(c, "freeze")


def execute_whop_render(vid_input_args, out_path, start_t, dur, words, title, design,
                        assets, project_dir, audio_path=None, loop_video=False,
                        layout=None, fx_plan=None):
    """Multi-input complex-graph render (campaign engine, kept for extras)."""
    ass_name = f"temp_subs_{uuid4().hex[:10]}.ass"
    ass_path = os.path.join(BASE_DIR, ass_name)
    landscape = design["crop_mode"] == "5"
    total = dur + audio_edit_pad(design)
    build_ass_subtitles(ass_path, words, total, title, design, landscape,
                        time_offset=audio_edit_offset(design))

    bed = design.get("audio_mastering") == "broadcast"
    bed_idx = 1 + (1 if audio_path else 0)
    _music = neo(design, "music_path")
    music_active = bool(_music and os.path.exists(_music))
    music_idx = (bed_idx + (1 if bed else 0)) if music_active else None
    next_asset_idx = (music_idx + 1) if music_active else (bed_idx + (1 if bed else 0))

    inputs = []
    if audio_path:
        loop_entry = ["-stream_loop", "-1"] if loop_video else []
        inputs.extend(loop_entry + ["-ss", f"{start_t:.2f}", "-t", f"{total:.2f}"] + vid_input_args)
        inputs.extend(["-i", audio_path])
    else:
        inputs.extend(["-ss", f"{start_t:.2f}", "-t", f"{total:.2f}"] + vid_input_args)
    if bed:
        inputs.extend(["-f", "lavfi", "-t", f"{total:.2f}", "-i", NOISE_SRC])
    if music_active:
        inputs.extend(["-stream_loop", "-1", "-i", _music])

    grade = design.get("color_grade", False)
    blur = design.get("blur_method", "classic")
    sharpen = design.get("sharpen", False)
    fx_mode = design.get("fx_mode", "none")
    filters = []
    last_v = "base"
    applied_fx = False

    chains = split_screen_chains(layout, landscape, grade, resolve_cam_frac(design, layout)) \
        if fx_mode in ("split_full", "split_dynamic") else None

    if fx_mode in ("split_full", "split_dynamic") and chains:
        main, cam, ov, seam = chains
        windows = (fx_plan or {}).get("cam_windows", [])
        win_expr = _enable_expr(windows)
        div_gate = win_expr if (fx_mode == "split_dynamic" and windows) else ""
        divider = _divider_drawbox(design, landscape, seam, div_gate)
        if fx_mode == "split_full" or not windows:
            if fx_mode == "split_dynamic" and not windows:
                print("    ⚠️ No facecam windows planned — using full-time split screen.")
            tail = f"[splitbase][camv]{ov}" + (f",{divider}" if divider else "") + "[base];"
            filters += ["[0:v]split=2[sm][sc];",
                        f"[sm]{main}[splitbase];",
                        f"[sc]{cam}[camv];",
                        tail]
            applied_fx = True
        else:
            out_lbl = "spvd" if divider else "base"
            filters += ["[0:v]split=3[fa][fb][fc];",
                        layout_chain(design["crop_mode"], grade, "fa", "basefull",
                                     blur, sharpen) + ";",
                        f"[fb]{main}[splitbase];",
                        f"[fc]{cam}[camv];",
                        f"[splitbase][camv]{ov}[splitv];",
                        f"[basefull][splitv]overlay=0:0:enable='{win_expr}'[{out_lbl}];"]
            if divider:
                filters += [f"[spvd]{divider}[base];"]
            applied_fx = True
    elif fx_mode == "zoom":
        zooms = (fx_plan or {}).get("zooms", [])
        if zooms:
            cw, ch = (1920, 1080) if landscape else (1080, 1920)
            lvl = float(design.get("zoom_level", 1.35))
            fps = design.get("_master_fps", 30.0)
            filters += [layout_chain(design["crop_mode"], grade, "0:v", "base",
                                      blur, sharpen) + ";"]
            if design.get("zoom_style") == "smooth":
                zp = _smooth_zoompan_chain(zooms, lvl, cw, ch, _cam_box(layout), fps)
                filters += [f"[base]{zp},setsar=1[vfx];"]
            else:
                x_expr, y_expr = _zoom_xy_exprs(zooms, _cam_box(layout))
                filters += ["[base]split=2[bza][bzb];",
                            f"[bzb]crop=w='iw/{lvl:g}':h='ih/{lvl:g}':x='{x_expr}':y='{y_expr}',"
                            f"scale={cw}:{ch},setsar=1[zoomv];",
                            f"[bza][zoomv]overlay=0:0:enable='{_enable_expr(zooms)}'[vfx];"]
            last_v = "vfx"
            applied_fx = True

    if not applied_fx:
        filters.append(layout_chain(design["crop_mode"], grade, "0:v", "base",
                                    blur, sharpen) + ";")

    asset_inputs = []
    assets_dir = _project_assets_dir(project_dir)
    scale_w = int(design.get("asset_scale", 600))
    motion = design.get("asset_motion", "none")
    slide = max(0.1, float(design.get("asset_slide", 0.5)))
    behaviors = design.get("_asset_behavior", {}) or {}
    try:
        added_inputs = 0
        for i, a in enumerate(assets):
            ast_path = os.path.join(assets_dir, a["filename"])
            if not os.path.exists(ast_path):
                print(f"    ⚠️ Asset missing from the Assets folder, skipping: {a['filename']}")
                continue
            st, en = float(a["start"]), float(a["end"])
            is_img = ast_path.lower().endswith((".png", ".jpg", ".jpeg"))
            is_gif = ast_path.lower().endswith(".gif")
            ad = None if is_img else get_video_duration(ast_path)
            behavior = behaviors.get(a["filename"])
            if is_img:
                asset_inputs.extend(["-loop", "1", "-t", f"{total:.2f}", "-i", ast_path])
            else:
                entry = []
                if is_gif:
                    entry += ["-ignore_loop", "0"]
                if behavior == "loop":
                    entry += ["-stream_loop", "-1"]
                entry += ["-i", ast_path]
                asset_inputs.extend(entry)
                if behavior == "cut" and ad is not None:
                    en = min(en, st + max(0.5, ad))

            idx = next_asset_idx + added_inputs
            added_inputs += 1
            fade_out_st = max(st + 0.4, en - 0.3)
            pad_s = max(0.0, (en - st) - (ad if ad is not None else (en - st)))
            if behavior == "freeze" and pad_s > 0.05:
                chain = (f"[{idx}:v]setpts=PTS-STARTPTS+{st:.2f}/TB,"
                         f"scale={scale_w}:-2,format=rgba,"
                         f"tpad=stop_mode=clone:stop_duration={pad_s:.2f},"
                         f"fade=t=in:st={st:.2f}:d=0.3:alpha=1,"
                         f"fade=t=out:st={fade_out_st:.2f}:d=0.3:alpha=1[a{i}];")
            else:
                chain = (f"[{idx}:v]setpts=PTS-STARTPTS+{st:.2f}/TB,"
                         f"scale={scale_w}:-2,format=rgba,"
                         f"fade=t=in:st={st:.2f}:d=0.3:alpha=1,"
                         f"fade=t=out:st={fade_out_st:.2f}:d=0.3:alpha=1[a{i}];")
            filters.append(chain)

            if motion in ("left", "right", "top", "bottom"):
                u = f"clip((t-{st:.2f})/{slide:.2f},0,1)"
                if motion == "right":
                    x_e = f"(W-w)/2+(W+10-(W-w)/2)*pow(1-{u},3)"
                    y_e = "(H-h)/2"
                elif motion == "left":
                    x_e = f"(W-w)/2+(-w-10-(W-w)/2)*pow(1-{u},3)"
                    y_e = "(H-h)/2"
                elif motion == "bottom":
                    x_e = "(W-w)/2"
                    y_e = f"(H-h)/2+(H+10-(H-h)/2)*pow(1-{u},3)"
                else:
                    x_e = "(W-w)/2"
                    y_e = f"(H-h)/2+(-h-10-(H-h)/2)*pow(1-{u},3)"
                filters.append(f"[{last_v}][a{i}]overlay=x='{x_e}':y='{y_e}':"
                               f"enable='between(t,{st:.2f},{en:.2f})'[v{i}];")
            else:
                filters.append(f"[{last_v}][a{i}]overlay=x=(W-w)/2:y=(H-h)/2:"
                               f"enable='between(t,{st:.2f},{en:.2f})'[v{i}];")
            last_v = f"v{i}"

        matte_gate = ""
        if (fx_mode == "split_dynamic" and applied_fx
                and design.get("matte_mode") == "gated"):
            matte_gate = f"lt({_enable_expr((fx_plan or {}).get('cam_windows', []))},1)"
        pre = _pre_ass_chain(design, landscape, matte_gate)
        filters.append(f"[{last_v}]" + (f"{pre}," if pre else "") + f"ass={ass_name}[vout]")

        audio_chains, audio_label = build_whop_audio_chain(design, audio_path, bed_idx,
                                                           total, music_idx=music_idx)
        base_inputs = inputs + asset_inputs
        first_sfx_idx = base_inputs.count("-i")
        audio_chains, audio_label, sfx_extra = _add_sfx_cues(
            design, audio_chains, audio_label, [], total,
            first_input_idx=first_sfx_idx)
        video_graph = "".join(filters)
        if audio_chains:
            full_graph = video_graph.rstrip(";") + ";" + ";".join(audio_chains)
        else:
            full_graph = video_graph
        cmd = (["ffmpeg", "-y"] + base_inputs + sfx_extra +
               ["-filter_complex", full_graph, "-map", "[vout]"])
        if audio_chains:
            cmd.extend(["-map", audio_label])
        elif audio_path:
            cmd.extend(["-map", "1:a"])
        else:
            cmd.extend(["-map", "0:a?"])
        cmd.extend(video_encode_args(design))
        cmd.extend(["-movflags", "+faststart",
                    "-c:a", "aac", "-b:a", "192k", out_path])
        ok = run_ffmpeg(cmd, cwd=BASE_DIR, label="Campaign render",
                        total_duration=total)
        if ok:
            if neo(design, "srt_sidecar"):
                srt_out = os.path.splitext(out_path)[0] + ".srt"
                off = audio_edit_offset(design)
                words_out = [{"word": w["word"], "start": w["start"] + off,
                              "end": w["end"] + off} for w in (words or [])]
                n_cues = write_srt_from_words(srt_out, words_out,
                                              base_duration=total)
                if n_cues:
                    print(f"    📄 SRT: {os.path.basename(srt_out)} "
                          f"({n_cues} cues, word-accurate)")
            if neo(design, "qa_gate"):
                qa_check_render(out_path, total)
                qa_loudness(out_path)
        return ok
    finally:
        if os.path.exists(ass_path):
            os.remove(ass_path)


def warn_short_video_assets(assets, project_dir):
    for a in assets:
        if a["filename"].lower().endswith((".mp4", ".mov", ".gif")):
            p = os.path.join(_project_assets_dir(project_dir), a["filename"])
            ad = get_video_duration(p)
            if ad is not None and ad < (a["end"] - a["start"]):
                print(f"    ⚠️ Asset '{a['filename']}' is {ad:.1f}s but scheduled for "
                      f"{a['end'] - a['start']:.1f}s — it will end early.")


# ---- Smart sentence-boundary snapping (uses real word timings) ----
_SENT_END = (".", "!", "?", ",", ";", ":")


def snap_clips_to_sentences(clips, all_words, min_len=1.5):
    """Nudge AI-chosen clip in/out points onto word boundaries so renders never
    start or stop mid-word. Only ever EXPANDS within a small window (<=1.2s) and
    never breaks the clip's minimum length."""
    if not all_words:
        return clips
    starts = [w["start"] for w in all_words]
    ends = [w["end"] for w in all_words]
    for c in clips:
        st, et = float(c["start_time"]), float(c["end_time"])
        for i, w in enumerate(all_words):
            if w["end"] > st:
                if 0 <= st - starts[i] <= 1.2:
                    st = max(0.0, starts[i])
                break
        for i, w in enumerate(all_words):
            if ends[i] >= et:
                if 0 <= ends[i] - et <= 1.2:
                    et = ends[i]
                if not w["word"].endswith(_SENT_END):
                    for j in range(i + 1, min(i + 6, len(all_words))):
                        if all_words[j]["word"].endswith(_SENT_END):
                            if all_words[j]["end"] - et <= 1.2:
                                et = all_words[j]["end"]
                            break
                        if all_words[j]["end"] - et > 1.2:
                            break
                break
        if et - st >= max(min_len, 1.5):
            c["start_time"], c["end_time"] = st, et
    return clips


# ================= 15. MODE 2 — SHORT-FORM REFORMAT (no AI clip picking) =====
def _hook_for_whole_edit(transcript, text_model, perspective="third"):
    """One hook title + one post caption for a whole-length reformat."""
    words = [w for w in (transcript or "").split() if w.strip()]
    fallback_title = " ".join(words[:8]).strip() or "WATCH THIS"
    prompt = (
        "You are naming a short-form video that keeps the WHOLE topic below.\n"
        "Return ONLY raw JSON: {\"top_hook_title\": \"<max 8 words, "
        f"{perspective} person>\", \"post_caption\": \"<1-2 sentences + 4-5 "
        "relevant #hashtags>\"}\n"
        "Rules: the title must be a HOOK, not a summary. No emoji spam. "
        "No quotes inside the strings." + JSON_CONTRACT + "\n\n"
        f"TRANSCRIPT:\n{(transcript or '')[:6000]}"
    )
    try:
        data = extract_json(nano_gpt_chat(
            [{"role": "system", "content": "You name short-form videos. JSON only."},
             {"role": "user", "content": prompt}], text_model, max_tokens=400))
        if isinstance(data, list) and data:
            data = data[0]
        if isinstance(data, dict):
            title = str(data.get("top_hook_title") or "").strip()
            caption = str(data.get("post_caption") or "").strip()
            return (title or fallback_title), (caption or "#shorts #reels #viral")
    except (RuntimeError, TypeError, ValueError, KeyError, AttributeError):
        pass
    return fallback_title, "#shorts #reels #viral"


def run_short_mode(project=None):
    """MODE 2 — reformat the whole source into ONE short-form edit.

    No moment picking and no clip search: the entire chosen span (or the whole
    file) becomes a single 9:16 short-form video. Captions, hook, reframing,
    dead-air trimming and FX are identical to Mode 1 because the render is
    delegated to the same renderer with a single synthetic clip."""
    project = ensure_project_dirs(project or select_project())
    print_project_dashboard(project)
    ok, warns = project_checklist(project)
    for w in warns:
        print(f"   ℹ️ {w}")
    if not ok:
        print("\n❌ This project cannot render yet — fix the item(s) above.")
        return

    video_path, ingest = select_source_video(project)

    # Preset-first flow (Mode 2 summary is optimised for its workflow — Q9).
    result = prompt_preset_or_custom("SHORT-FORM REFORMAT", project, mode="short")
    if not result or result[0] is None:
        print("\n↩️ Cancelled — nothing was rendered.")
        return
    design, ai_settings, extras = result

    maybe_ask_sharpen(video_path, design)

    video_basename = os.path.splitext(os.path.basename(video_path))[0]
    safe_video_name = safe_name(video_basename, 40) or "Video"
    video_out_dir, render_tag = project.new_render_dir(f"{safe_video_name}_short")
    print(f"\n📁 Output folder: {video_out_dir}")
    with open(os.path.join(video_out_dir, "render_settings.json"), "w",
              encoding="utf-8") as f:
        json.dump({"mode": "short_reformat", "preset": design.get("_preset_name", ""),
                   "design": {k: v for k, v in design.items()
                              if isinstance(v, (str, int, float, bool))},
                   "ai": ai_settings,
                   "created": time.strftime("%Y-%m-%d %H:%M:%S")}, f, indent=2)

    trim = ingest if (ingest and ingest.get("trim_end")) else None
    in_args = (["-ss", f"{trim['trim_start']:.2f}"] if trim else []) + ["-i", video_path]
    limit = (trim["trim_end"] - trim["trim_start"]) if trim else None

    temp_audio = temp_path("temp_audio_*.wav")
    try:
        transcript, all_words, total_duration = transcribe_cached(
            project, video_path, temp_audio, ai_settings, trim, in_args, limit,
            force=not neo(design, "reuse_transcript"))
    finally:
        if os.path.exists(temp_audio):
            os.remove(temp_audio)

    if not all_words:
        print("\n❌ No speech found — a short-form edit needs captions or audio. "
              "Nothing to render.")
        return

    pauses, scenes = [], []
    # Mode 2 has no sentence-snapping pass, so pauses are only needed for
    # dead-air cutting or the cold-open engine.
    if neo(design, "dead_air") or cold_open_engine(design):
        print("\n🔇 Analysing speech pauses (for clean dead-air cuts)...")
        pauses = load_pauses(project, video_path, ai_settings, trim)
        print(f"    ✅ Found {len(pauses)} pause(s).")
    if neo(design, "dead_air"):
        print("    🎞️ Detecting visual transitions (so cuts never slice one)...")
        scenes = load_scenes(project, video_path, ai_settings, trim)
        print(f"    ✅ Found {len(scenes)} transition(s).")

    layout = None
    frames_dir = frame_files = manifest = None
    frame_seek = (["-ss", f"{trim['trim_start']:.2f}",
                   "-t", f"{trim['trim_end'] - trim['trim_start']:.2f}"] if trim else None)
    if design.get("fx_mode", "none") != "none":
        frames_dir = os.path.join(video_out_dir, "Vision_Frames")
        frame_files, manifest = extract_vision_frames(video_path, frames_dir,
                                                      seek_args=frame_seek)
        if frame_files:
            layout = detect_video_layout(frames_dir, frame_files, manifest)
            layout = confirm_detected_layout(layout, frames_dir)
        else:
            layout = {"has_facecam": False, "cam_box": None, "cam_type": "none",
                      "corner": None, "size": "medium", "roi_hints": ""}
        if not design.get("fx_autodetect", True) and design["fx_mode"].startswith("split"):
            layout = {"has_facecam": True, "cam_box": None, "cam_type": "webcam_rect",
                      "corner": design.get("cam_corner", "bottom_left"),
                      "size": design.get("cam_size", "medium"),
                      "roi_hints": (layout or {}).get("roi_hints", "")}
        if design["fx_mode"].startswith("split") and not layout.get("has_facecam"):
            print("\n⚠️ No facecam detected — continuing without split screen.")
            design["fx_mode"] = "none"

    if neo(design, "face_track") and design.get("facecam_mode", "no_face") != "no_face":
        prepare_face_tracking(video_path, design, project, safe_video_name, trim)

    text_model = get_subscription_text_model(ai_settings["model_strategy"])

    # Short-form length advisory (advisory ONLY: you can always proceed).
    # transcribe_cached returns the trimmed LOCAL duration and all_words are
    # local too, so clip/span timestamps must stay local. t0 is only added for
    # display and by render_viral_clips when seeking the source file.
    t0 = float((trim or {}).get("trim_start") or 0.0)
    span_start = 0.0
    span_end = float(total_duration)
    span_len = max(0.0, span_end - span_start)
    if span_len > 180.0:
        print(f"\n  ⚠️ This edit is {span_len / 60:.1f} min. Short-form "
              f"performs best under 3:00.")
        print("     [1] Keep it as is")
        print("     [2] Pick a shorter section (recommended)")
        if input("  Select [Enter for 1]: ").strip() == "2":
            a = input(f"  Start (0-{span_len / 60:.1f} min, Enter for 0): ").strip()
            try:
                a_off = float(a or 0.0) * 60.0
            except ValueError:
                a_off = 0.0
            b = input("  End (Enter for start+2.5 min): ").strip()
            try:
                b_off = float(b) * 60.0 if b else a_off + 150.0
            except ValueError:
                b_off = a_off + 150.0
            new_start = max(0.0, a_off)
            new_end = min(span_len, new_start + (b_off - a_off))
            if (0.0 <= new_start < new_end <= span_len
                    and new_end - new_start >= 1.0):
                span_start = new_start
                span_end = new_end
                print(f"  ✅ Using {new_end - new_start:.0f}s of the edit "
                      f"(source {t0 + span_start:.1f}s → "
                      f"{t0 + span_end:.1f}s, kept "
                      f"{span_end - span_start:.1f}s).")
            else:
                print("  ⚠️ Invalid section — keeping the full span.")
    print(f"  🎬 Edit span: source {t0 + span_start:.1f}s → "
          f"{t0 + span_end:.1f}s (kept {span_end - span_start:.1f}s).")

    title, caption = _hook_for_whole_edit(transcript, text_model)
    print(f"\n  🪝 AI hook: {title}")
    edit = input("  Enter to accept, or type your own hook: ").strip()
    if edit:
        title = edit
        print(f"  ✅ Hook set to: {title}")

    clip = {"start_time": span_start, "end_time": span_end,
            "top_hook_title": title, "post_caption": caption,
            "context_note": "whole-length reformat (Mode 2)"}
    rendered = render_viral_clips(video_path, [clip], all_words, video_out_dir,
                                  design, ai_settings, text_model,
                                  layout=layout, frames_dir=frames_dir,
                                  frame_files=frame_files, manifest=manifest,
                                  ingest=trim, pauses=pauses, scenes=scenes)

    emit_deliverables(rendered, all_words, pauses, design, video_out_dir,
                      video_path, scenes=scenes)

    if rendered:
        info_path = os.path.join(video_out_dir, "Short_Form_Post_Copy.txt")
        with open(info_path, "w", encoding="utf-8") as f:
            f.write("MODE      : 2 — short-form reformat (whole span kept)\n")
            f.write(f"SOURCE    : {os.path.basename(video_path)}\n")
            f.write(f"PRESET    : {design.get('_preset_name', 'custom')}\n")
            f.write(f"SPAN      : {t0 + span_start:.1f}s → "
                    f"{t0 + span_end:.1f}s "
                    f"(source; kept {span_end - span_start:.1f}s)\n")
            f.write(f"HOOK      : {title}\n")
            f.write(f"CAPTION   : {caption}\n")
        print(f"\n📝 Post copy: {info_path}")

    project.save_state({"schema": 1, "last_mode": "short",
                        "last_clip": os.path.relpath(video_path, project.root),
                        "last_render": render_tag,
                        "last_design": {k: v for k, v in design.items()
                                        if isinstance(v, (str, int, float, bool))},
                        "updated": time.strftime("%Y-%m-%d %H:%M:%S")})

    print("\n" + "=" * 56)
    print(f"✅ DONE! {len(rendered)} short-form edit(s) inside:\n   {video_out_dir}")
    print("=" * 56)


# ================= 16. PRESET LIBRARY ========================================
_PRESET_DESIGNS = {
    "1": ("TikTok / Reels / Shorts",
          "The default. Centre crop, 3-word karaoke captions, hook banner.",
          {"crop_mode": "1", "color_theme": "1", "caption_mode": "1",
           "caption_pos": "1", "hook_style": "1", "fx_mode": "none",
           "color_grade": True, "face_track": False, "facecam_mode": "no_face",
           "audio_mastering": "broadcast", "audio_edit": "none",
           "blur_method": "optimized", "matte_mode": "off"}),
    "2": ("Commentary",
          "Talking-head friendly: blurred canvas, clean captions, loud master.",
          {"crop_mode": "2", "color_theme": "1", "caption_mode": "3",
           "caption_pos": "3", "hook_style": "3", "fx_mode": "none",
           "color_grade": True, "face_track": False, "facecam_mode": "no_face",
           "audio_mastering": "broadcast", "audio_edit": "none",
           "blur_method": "optimized", "matte_mode": "off"}),
    "3": ("Podcast",
          "Audio-first clip: two-word captions, no hook banner, dead-air cut.",
          {"crop_mode": "2", "color_theme": "1", "caption_mode": "3",
           "caption_pos": "3", "hook_style": "4", "fx_mode": "none",
           "color_grade": True, "face_track": False, "facecam_mode": "no_face",
           "audio_mastering": "broadcast", "audio_edit": "none",
           "blur_method": "optimized", "matte_mode": "off", "dead_air": True}),
    "4": ("Podcast multi-cam",
          "Split-screen panels, AI-planned cam windows, divider line.",
          {"crop_mode": "1", "color_theme": "1", "caption_mode": "3",
           "caption_pos": "3", "hook_style": "4", "fx_mode": "split_dynamic",
           "split_divider": {"thickness": 6, "color": "808080"},
           "color_grade": True, "face_track": False, "facecam_mode": "podcast",
           "audio_mastering": "broadcast", "audio_edit": "none",
           "blur_method": "optimized", "matte_mode": "off", "dead_air": True}),
    "5": ("Commentary with Face",
          "Face-tracked reframe so the speaker stays centred while cutting.",
          {"crop_mode": "1", "color_theme": "1", "caption_mode": "1",
           "caption_pos": "1", "hook_style": "1", "fx_mode": "none",
           "color_grade": True, "face_track": True, "facecam_mode": "facecam",
           "audio_mastering": "broadcast", "audio_edit": "none",
           "blur_method": "optimized", "matte_mode": "off"}),
    "6": ("Commentary with Face Cam",
          "Face-tracked reframe plus the corner webcam box.",
          {"crop_mode": "1", "color_theme": "1", "caption_mode": "1",
           "caption_pos": "1", "hook_style": "1", "fx_mode": "split_dynamic",
           "color_grade": True, "face_track": True, "facecam_mode": "gameplay",
           "audio_mastering": "broadcast", "audio_edit": "none",
           "blur_method": "optimized", "matte_mode": "off"}),
    "7": ("Commentary no Face",
          "No face tracking, no webcam box: straight crop with captions.",
          {"crop_mode": "1", "color_theme": "1", "caption_mode": "1",
           "caption_pos": "1", "hook_style": "3", "fx_mode": "none",
           "color_grade": True, "face_track": False, "facecam_mode": "no_face",
           "audio_mastering": "broadcast", "audio_edit": "none",
           "blur_method": "optimized", "matte_mode": "off"}),
}
_PRESET_ORDER = ("1", "2", "3", "4", "5", "6", "7")


def _print_preset_menu():
    print("\n" + "=" * 60)
    print("   CHOOSE A STYLE PRESET   (all presets are 9:16 vertical)")
    print("=" * 60)
    for key in _PRESET_ORDER:
        name, blurb, _ = _PRESET_DESIGNS[key]
        print(f"  [{key}] {name}")
        print(f"      {blurb}")
    print("=" * 60)


def _preset_design(key):
    """Deep copy of a preset's design so a render can never mutate it."""
    src = _PRESET_DESIGNS[str(key)][2]
    return copy.deepcopy(src)


def _pick_layout(design):
    print("\n  LAYOUT (still 9:16):")
    print("    [1] Full-screen centre crop")
    print("    [2] Blurred background canvas")
    print("    [3] Darkened cinema canvas")
    print("    [4] Mid-zoom 4:3 framing")
    v = input("  Select layout [Enter to keep]: ").strip()
    if v in ("1", "2", "3", "4"):
        design["crop_mode"] = v


def _pick_captions(design):
    print("\n  CAPTIONS:")
    print("    [1] 3-word karaoke   [2] Single-word pop   [3] 2-word duo")
    print("    [4] Boxed pill       [5] Paragraph karaoke  [6] Minimal shadow")
    v = input("  Style [Enter to keep]: ").strip()
    if v in ("1", "2", "3", "4", "5", "6"):
        design["caption_mode"] = v
    print("    Position: [1] lower third  [2] centre  [3] below centre")
    p = input("  Position [Enter to keep]: ").strip()
    if p in ("1", "2", "3"):
        design["caption_pos"] = p
    print("\n  HOOK BANNER: [1] two-tone  [2] dark banner  [3] clean white  [4] none")
    h = input("  Hook style [Enter to keep]: ").strip()
    if h in ("1", "2", "3", "4"):
        design["hook_style"] = h


def _pick_polish(design):
    print("\n  COLOUR & FINISH:")
    for key, val in COLOR_THEMES.items():
        print(f"    [{key}] {val['name']}")
    t = input("  Colour theme [Enter to keep]: ").strip()
    if t in COLOR_THEMES:
        design["color_theme"] = t
    design["color_grade"] = not input(
        "  Apply colour grade (eq saturation/contrast)? [Y/n]: "
    ).strip().lower().startswith("n")
    print("    Blur method: [1] optimised (fast)  [2] classic (heavy)")
    b = input("  Blur [Enter to keep]: ").strip()
    if b in ("1", "2"):
        design["blur_method"] = "optimized" if b == "1" else "classic"
    lut = input("  3D LUT (.cube) path, Enter to skip: ").strip()
    if lut:
        design["lut_path"] = world_ready_path(lut) or ""
    grain = input("  Film grain 0-20 [Enter to keep]: ").strip()
    if grain.isdigit():
        design["film_grain"] = max(0, min(20, int(grain)))


def _ask_music_level():
    """Pick a music bed level in plain language instead of a raw 0.0-1.0 decimal.
    Returns (volume, duck)."""
    print("    How loud should the music be under the voice?")
    print("      [1] Background — voice always on top        (0.10, ducked)")
    print("      [2] Balanced — clearly present, still clear  (0.18, ducked)")
    print("      [3] Prominent — music-forward, voice may fight it (0.30)")
    print("    Ducking automatically lowers the music whenever someone speaks,")
    print("    so the voice never has to compete with it.")
    c = input("  Select [Enter for 1]: ").strip()
    if c == "3":
        vol, duck = 0.30, False
        print("    ⚠️ At 0.30 the music can overpower speech on quiet microphones.")
    elif c == "2":
        vol, duck = 0.18, True
    else:
        vol, duck = 0.10, True
    print(f"    ✅ Music level {vol:.2f}"
          + ("" if duck else "  (no ducking — music stays constant)"))
    return vol, duck


def _pick_audio(design):
    print("\n  AUDIO:")
    print("    Vocal master: [1] broadcast loudnorm + room bed   [2] raw source mix")
    a = input("  Mastering [Enter to keep]: ").strip()
    if a in ("1", "2"):
        design["audio_mastering"] = "broadcast" if a == "1" else "raw"
    print("    Edit: [1] J-Cut  [2] L-Cut  [3] none")
    e = input("  Audio edit [Enter to keep]: ").strip()
    if e in ("1", "2", "3"):
        design["audio_edit"] = {"1": "jcut", "2": "lcut", "3": "none"}[e]
    mus = input("  Background music path (Enter to skip): ").strip()
    if mus:
        design["music_path"] = world_ready_path(mus) or ""
        if design["music_path"]:
            vol = input("    Music volume 0.0-1.0 [Enter for 0.12]: ").strip()
            try:
                design["music_volume"] = min(1.0, max(0.0, float(vol or "0.12")))
            except ValueError:
                design["music_volume"] = 0.12


def _pick_editor_fx(design):
    """Every editor-FX knob from the old questionnaire, grouped so that choosing
    one FX mode asks only the follow-ups that mode actually uses."""
    print("\n  EDITOR FX:")
    print("    [1] None   [2] Split screen (always)   [3] Split (AI windows)"
          "   [4] AI context zooms")
    v = input("  FX mode [Enter to keep]: ").strip()
    design["fx_mode"] = {"1": "none", "2": "split_full",
                         "3": "split_dynamic", "4": "zoom"}.get(
                             v, design.get("fx_mode", "none"))
    fx = design["fx_mode"]

    if fx == "zoom":
        print("    Zoom style: [1] hard punch   [2] smooth whip (ease-in)"
              "   ⚠️ NOT WORKING")
        print("      ⚠️  SMOOTH is currently BROKEN — it renders, but the punch-in")
        print("          does not fire inside the planned zoom moments, so you get a")
        print("          plain clip with no zooms. Use [1] HARD, which is fully")
        print("          working and verified. Choosing [2] still renders safely")
        print("          (nothing crashes), you just won't get the zoom effect.")
        zs = input("  Style [Enter for HARD]: ").strip()
        if zs == "2":
            print("      ⚠️  You selected SMOOTH, which is not working. Falling back to")
            print("          HARD so you actually get the zooms you asked for.")
            design["zoom_style"] = "hard"
        elif zs == "1":
            design["zoom_style"] = "hard"
        else:
            design.setdefault("zoom_style", "hard")
        if design.get("zoom_style") == "smooth":
            print("      ⚠️  Your saved setting was SMOOTH (not working). Using HARD.")
            design["zoom_style"] = "hard"
        print("    Zoom level: [1] 1.20  [2] 1.35  [3] 1.50")
        zl = input("  Level [Enter to keep]: ").strip()
        if zl in ZOOM_LEVELS:
            design["zoom_level"] = ZOOM_LEVELS[zl]
        design["zoom_vision"] = not input(
            "    Plan zooms from the timecoded screenshots (AI vision)? [Y/n]: "
        ).strip().lower().startswith("n")
        design["zoom_vision_assist"] = input(
            "    Extra pass to re-aim each zoom at its exact frame? (more API "
            "calls) [y/N]: ").strip().lower() == "y"

    if fx in ("split_full", "split_dynamic"):
        print("    Facecam source: [1] AI vision auto-detect  [2] manual corner+size")
        det = input("  Select [Enter to keep]: ").strip()
        if det == "2":
            c = input("    Corner (1 TL, 2 TR, 3 BL, 4 BR): ").strip()
            design["cam_corner"] = {"1": "top_left", "2": "top_right",
                                    "3": "bottom_left", "4": "bottom_right"}.get(
                                        c, design.get("cam_corner", "bottom_left"))
            sz = input("    Size (1 small, 2 medium, 3 large): ").strip()
            if sz in ("1", "2", "3"):
                design["cam_size"] = {"1": "small", "2": "medium",
                                      "3": "large"}[sz]
            design["fx_autodetect"] = False
        elif det == "1":
            design["fx_autodetect"] = True
        print("    Split proportions (cam share):")
        print("      [1] auto  [2] 50/50  [3] cam 45%  [4] cam 55%  "
              "[5] cam 40%  [6] cam 60%  [7] golden 65/35 (cam 35%)")
        pr = input("  Select [Enter to keep]: ").strip()
        ratio = {"1": "auto", "2": "50", "3": "45", "4": "55",
                 "5": "40", "6": "60", "7": "35"}.get(pr)
        if ratio:
            design["split_ratio"] = ratio
        print("    Grey divider line: [1] no  [2] yes (default 6px 808080)")
        d = input("  Select [Enter to keep]: ").strip()
        if d == "2":
            try:
                thick = max(1, int(input("    Thickness px [Enter for 6]: "
                                         ).strip() or "6"))
            except ValueError:
                thick = 6
            shade = input("    Shade RRGGBB [Enter for 808080]: ").strip()
            if not (len(shade) == 6 and all(ch in "0123456789abcdefABCDEF"
                                            for ch in shade)):
                shade = "808080"
            design["split_divider"] = {"thickness": thick, "color": shade.lower()}
        elif d == "1":
            design.pop("split_divider", None)

    if fx != "none":
        print("    Cinematic 2.39:1 letterbox mattes: [1] off  [2] over everything"
              + ("  [3] only outside split moments" if fx == "split_dynamic" else ""))
        m = input("  Select [Enter to keep]: ").strip()
        if m == "2":
            design["matte_mode"] = "all"
            design["letterbox"] = "2.39"
        elif m == "3" and fx == "split_dynamic":
            design["matte_mode"] = "gated"
            design["letterbox"] = "2.39"
        elif m == "1":
            design["matte_mode"] = "off"

    print("    Vector sliding asset ingests (project assets/ folder):")
    print("      [1] off  [2] from right  [3] from left  [4] from top  [5] from bottom")
    am = input("  Select [Enter to keep]: ").strip()
    motion = {"1": "none", "2": "right", "3": "left", "4": "top",
              "5": "bottom"}.get(am)
    if motion:
        design["asset_motion"] = motion
        if motion != "none":
            try:
                design["asset_slide"] = max(0.1, float(input(
                    "    Glide duration seconds [Enter for 0.5]: ").strip() or "0.5"))
            except ValueError:
                design["asset_slide"] = 0.5


def prompt_watermark(design):
    """Ask ONCE, right after the preset, in every mode.

    This used to live only inside _pick_captions, which is reachable solely via
    the [e]dit specifics submenu — so anyone who accepted a preset never saw it
    and every clip shipped without a watermark. Asking here means both modes
    are covered by the same code path.
    """
    design["wm_text"] = ""
    design["wm_pos"] = "1"
    design["_source_owner"] = "none"

    print("\n  WATERMARK & CREDITS:")
    print("    [1] My own content - watermark my @handle")
    print("    [2] Another creator's content - add the OG creator credit")
    print("    [3] No watermark")
    v = input("  Select [Enter for 3]: ").strip()

    if v == "1":
        design["_source_owner"] = "own"
        txt = input("  Your @handle (the @ is added for you): ").strip()
        if not txt:
            return design
        design["wm_text"] = "@" + txt.lstrip("@")
    elif v == "2":
        design["_source_owner"] = "other"
        name = input("  Original creator's name (the @ is added for you): "
                     ).strip()
        if not name:
            print("  WARNING: no name given - skipping the watermark.")
            return design
        design["wm_text"] = build_credits_text(name)
        if not design["wm_text"]:
            print("  WARNING: Credits Template.txt is missing - "
                  "skipping the watermark.")
            return design
        print(f"  Credit: {design['wm_text']}")
    else:
        return design
    print("    Position: [1] top-right  [2] mid-right  [3] mid-left  [4] bottom")
    pos = input("  Select position [Enter for 1]: ").strip()
    design["wm_pos"] = pos if pos in ("1", "2", "3", "4") else "1"
    print("    Style: [1] subtle / translucent [DEFAULT]")
    print("           [2] solid white")
    print("           [3] boxed pill (text on a dark plate)")
    print("           [4] bold outline (readable over busy footage)")
    st = input("  Select style [Enter for 1]: ").strip()
    design["wm_style"] = st if st in ("1", "2", "3", "4") else "1"
    return design


# ================= 17. EXTRAS: branded build (former campaign engine) ========
# The "Whop mode" menu entry is gone, but its ENGINE is intentionally kept and
# reachable: PDF brief, live web search + fact-checking, vision-catalogued asset
# overlays, TTS voiceover and multi-clip sequences. It is offered as an optional
# extra rather than a separate top-level mode.
#
# NOTE: run_extras_mode() is not currently reachable from main.py. It is kept
# for future use (see Q8) so adding a menu entry later doesn't require
# re-fixing the double-ask bug that used to overwrite the preset design with
# prompt_whop_design_options().

_EXTRAS_CATEGORIES = (
    ("1", "broll",    "B-roll / Overlays (images, clips, logos, stickers)"),
    ("2", "music",    "Music bed"),
    ("3", "sfx",      "Sound effects"),
    ("4", "meme",     "Meme sounds"),
    ("5", "tts",      "TTS voiceover"),
)


def prompt_extras_picker(project, mode_label):
    """ONE question replacing the old 'branded/extras video?' prompt.

    Enter = nothing, 'a' = all six, or a list like 1,3,4. Returns a set of the
    chosen category keys (possibly empty)."""
    print(f"\n✨ What should this {mode_label} include?  (Enter = none, 'a' = all)")
    for key, _slug, label in _EXTRAS_CATEGORIES:
        print(f"   [{key}] {label}")
    raw = input("   Select (e.g. 1,3,4): ").strip().lower()

    if not raw:
        return set()
    if raw in ("a", "all"):
        return {slug for _k, slug, _l in _EXTRAS_CATEGORIES}

    picks = {p.strip() for p in raw.replace(" ", ",").split(",") if p.strip()}
    return {slug for key, slug, _l in _EXTRAS_CATEGORIES if key in picks}


def apply_extras_choices(project, choices, design, ai_settings):
    """Turn the picker answer into concrete design settings.

    Resets all extras-derived keys FIRST so that re-opening the picker and
    removing an extra really removes it (a bug in the previous version left
    stale _sfx_kinds / music_path behind when the user toggled off an extra).
    Then applies the current choices, prompting only for what each extra needs."""
    design = dict(design)
    # Reset all extras-derived keys — an extra only counts as "on" when its
    # specific keys were set by the branch below.
    for k in ("_sfx_kinds", "_sfx_max", "_sfx_ceiling", "music_path",
              "music_volume", "music_duck", "_use_assets", "nl_instructions",
              "_use_tts"):
        design.pop(k, None)
    design["sfx_enabled"] = False
    design["asset_mode"] = "3"

    design["_extras"] = sorted(choices)

    if "music" in choices:
        _pick_library_music(project, design)
    if "sfx" in choices or "meme" in choices:
        design["_sfx_ceiling"] = _ask_sfx_ceiling()
        kinds = tuple(k for k in ("sfx", "meme") if k in choices)
        design["_sfx_kinds"] = kinds
        design["sfx_enabled"] = True
        sfx_lib = list_library("sfx", project.root) if "sfx" in kinds else []
        meme_lib = list_library("meme", project.root) if "meme" in kinds else []
        total = len(sfx_lib) + len(meme_lib)
        if total:
            print(f"   🔊 {total} sound(s) available "
                  f"({len(sfx_lib)} SFX, {len(meme_lib)} meme).")
            design["_sfx_max"] = 6
        else:
            print("   ⚠️ No sound files found in data/sfx, data/meme, or the "
                  "project's assets/sfx — skipping sound effects.")
    if "broll" in choices:
        library = list_broll_library(project.root)
        if library:
            print(f"   🎞️ {len(library)} B-roll/overlay asset(s) available.")
            design["asset_mode"] = "1"
            design["_use_assets"] = True
            print("   Tell the AI where assets should go, in your own words")
            nl = input("   (Enter to let it decide from the transcript): ").strip()
            if nl:
                design["nl_instructions"] = nl
        else:
            print("   ⚠️ No visual assets found in data/broll or the project's "
                  "assets/ — skipping B-roll. Drop images/clips there and re-run.")
    if "tts" in choices:
        design["_use_tts"] = True
        print("   🗣️ TTS voiceover selected (uses the existing campaign engine).")
    return design


def _pick_library_music(project, design):
    """Let the user choose a music bed from the library, or give a path."""
    lib = list_library("music", project.root)
    if not lib:
        print("   ⚠️ No music in data/music — skipping the music bed.")
        return
    print("\n   🎵 Music bed:")
    for i, (_p, name) in enumerate(lib, 1):
        print(f"     [{i}] {name}")
    print("     [0] none    [p] type a file path")
    pick = input("   Select [Enter for 0]: ").strip().lower()
    if pick == "p":
        raw = input("   Path: ").strip()
        resolved = world_ready_path(raw)
        if resolved:
            design["music_path"] = resolved
        else:
            print("   ⚠️ File not found — no music.")
            return
    elif pick.isdigit() and 1 <= int(pick) <= len(lib):
        design["music_path"] = lib[int(pick) - 1][0]
    else:
        return
    if design.get("music_path"):
        design["music_volume"], design["music_duck"] = _ask_music_level()


def run_extras_mode(project=None):
    """The former campaign pipeline, kept intact and reachable.

    Behavior is the original campaign engine: PDF brief + web search build a
    blueprint, assets are vision-catalogued, and the render places timed
    overlays under either a TTS voiceover or the source's own audio.

    FIX (Q8): this used to call prompt_preset_or_custom() AND
    prompt_whop_design_options(), which OVERWROTE every design key the preset
    flow had collected. The double-ask is gone: design comes from the preset
    flow only, and the campaign-specific AI settings (video_intent, audio_mode,
    tts_voice) are merged into the AI settings dict before the render.

    NOTE: not currently reachable from main.py — kept for future use."""
    project = ensure_project_dirs(project or select_project())
    print_project_dashboard(project)
    ok, warns = project_checklist(project)
    for w in warns:
        print(f"   ℹ️ {w}")
    if not ok:
        print("\n❌ This project cannot render yet — fix the item(s) above.")
        return

    # Campaign-specific AI settings (video_intent, audio_mode, tts_voice)
    base_ai = prompt_whop_settings()

    # Preset-first flow (design + extras) — this is the ONLY design source.
    result = prompt_preset_or_custom(
        "EXTRAS / BRANDED BUILD", project, mode="viral", initial_ai=base_ai)
    if not result or result[0] is None:
        print("\n↩️ Cancelled — nothing was rendered.")
        return
    design, ai_settings, extras = result

    # Preserve the campaign-specific fields — prompt_preset_or_custom may have
    # overwritten ai_settings if the user opened [a]→[1].
    for k in ("video_intent", "audio_mode", "tts_voice"):
        if k in base_ai:
            ai_settings[k] = base_ai[k]

    ctx = prompt_whop_context_options(project.root)
    run_whop_mode(project, ai_settings=ai_settings, design=design, ctx=ctx)


def run_whop_mode(project=None, ai_settings=None, design=None, ctx=None):
    """The branded/extras engine (formerly "Whop mode").

    Kept intact and reachable via the extras gate. When called directly it asks
    everything itself; when called from run_extras_mode() it receives the answers
    already collected so no question is asked twice."""
    proj = ensure_project_dirs(project or select_project())
    project_dir = proj.root
    project_name = proj.name
    if not proj.clips():
        print(f"\n❌ No source video in {proj.clips_dir}")
        print("   Add an .mp4 to clips/ (or use Mode 1's [i]mport) and try again.")
        return

    if ai_settings is None or design is None:
        while True:
            ai_settings = prompt_whop_settings()
            design = prompt_whop_design_options()
            # prompt_neo_features no longer exists; its options live in the
            # [a] advanced menu inside prompt_preset_or_custom. When this
            # legacy path is used (never from main.py), only the neo defaults
            # apply — that is intentional.
            apply_neo_defaults(design)
            ctx = prompt_whop_context_options(project_dir)
            summarize_settings(f"CAMPAIGN — {project_name}", ai_settings, design, ctx)
            if confirm_settings():
                break
            print("\n🔁 Re-asking all questions...\n")
    if ctx is None:
        ctx = prompt_whop_context_options(project_dir)

    text_model = get_subscription_text_model(ai_settings["model_strategy"])

    whop_context = extract_pdf_context(project_dir, text_model, project_name,
                                       ai_settings["video_intent"], ctx["regenerate"])
    available_assets = get_available_assets_with_descriptions(project_dir)
    if available_assets:
        print(f"\n📦 Found & Assessed {len(available_assets)} items via AI in the 'Assets' folder.")

    videos = proj.clips()
    if not videos:
        print(f"❌ No videos found inside {proj.clips_dir}")
        return

    print("\n🎬 --- VIDEO SEQUENCING SELECTION --- 🎬")
    for idx, v in enumerate(videos, 1):
        print(f"  [{idx}] {v}")
    vid_choice = input("\nSelect Videos ('all', '1,3', or '2') [Default all]: ").strip().lower()

    selected_videos = []
    if not vid_choice or vid_choice == "all":
        selected_videos = videos
    else:
        for p in vid_choice.replace(" ", ",").split(","):
            if p.isdigit():
                idx = int(p) - 1
                if 0 <= idx < len(videos):
                    selected_videos.append(videos[idx])
        if not selected_videos:
            print("⚠️ Invalid selection. Defaulting to all videos.")
            selected_videos = videos

    print(f"\n🎥 ASSEMBLED SEQUENCE: {', '.join(selected_videos)}")

    out_folder = proj.renders_dir
    vid_out_dir, render_tag = proj.new_render_dir("campaign")
    print(f"\n📦 Render output: {vid_out_dir}")

    concat_path = temp_path("temp_concat_*.txt")
    single_file = len(selected_videos) == 1
    master_vid_path = os.path.join(proj.clips_dir, selected_videos[0])
    if single_file:
        vid_input_args = ["-i", master_vid_path]
    else:
        write_concat_file(concat_path,
                          [os.path.join(proj.clips_dir, v) for v in selected_videos])
        vid_input_args = ["-f", "concat", "-safe", "0", "-i", concat_path]

    maybe_ask_sharpen(master_vid_path, design)
    design["_master_fps"] = get_video_fps(master_vid_path)

    layout = None
    frames_dir = frame_files = manifest = None
    if design.get("fx_mode", "none") != "none":
        if design.get("want_frames", True):
            frames_dir = proj.analysis("vision", safe_name(
                os.path.splitext(selected_videos[0])[0], 40))
            frame_files, manifest = extract_vision_frames(master_vid_path, frames_dir)
            if frame_files:
                layout = detect_video_layout(frames_dir, frame_files, manifest)
                layout = confirm_detected_layout(layout, frames_dir)
                if len(selected_videos) > 1:
                    print("    ⚠️ Screenshots/framing come from the FIRST video only; "
                          "later sequence parts may differ.")
            else:
                layout = {"has_facecam": False, "cam_box": None, "cam_type": "none",
                          "corner": None, "size": "medium", "roi_hints": ""}
        else:
            print("    ℹ️ Skipping 720p screenshots — FX will plan from transcript only.")
            layout = {"has_facecam": False, "cam_box": None, "cam_type": "none",
                      "corner": None, "size": "medium", "roi_hints": ""}
        if (not design.get("fx_autodetect", True)) and design["fx_mode"].startswith("split"):
            layout = {"has_facecam": True, "cam_box": None, "cam_type": "webcam_rect",
                      "corner": design.get("cam_corner", "bottom_left"),
                      "size": design.get("cam_size", "medium"),
                      "roi_hints": (layout or {}).get("roi_hints", "")}
        if design["fx_mode"].startswith("split") and not (layout or {}).get("has_facecam"):
            print("\n⚠️ No facecam detected in the video sequence.")
            fb = input("  [1] Continue WITHOUT split screen   [2] Switch to AI Context "
                       "Zooms [Enter for 1]: ").strip()
            if fb == "2":
                design["fx_mode"] = "zoom"
                design.setdefault("zoom_level", 1.35)
                if not frames_dir:
                    ex = input("    Extract the 720p timecoded screenshots now for zoom "
                               "planning? [Y/n]: ").strip().lower()
                    if not ex.startswith("n"):
                        frames_dir = proj.analysis("vision", safe_name(
                            os.path.splitext(selected_videos[0])[0], 40))
                        frame_files, manifest = extract_vision_frames(master_vid_path,
                                                                     frames_dir)
            else:
                design["fx_mode"] = "none"

    try:
        if ai_settings["audio_mode"] == "1":
            audio_mode = "1"
        else:
            audio_mode = "2"

        # ---- PIPELINE 1: AI VOICEOVER + LOCAL TTS ----
        if audio_mode == "1":
            print("\n🎙️ Initializing AI Voiceover Pipeline over Video Sequence...")
            scripts = generate_ai_voiceover_scripts(whop_context, ai_settings, text_model)
            script_obj = scripts[0] if scripts else {"title": "HOOK", "text": "Hello."}
            out_path = os.path.join(vid_out_dir, "Campaign_TTS.mp4")
            temp_wav = temp_path("temp_tts_*.wav")
            try:
                if not generate_local_tts(script_obj.get("text", "Hello."), temp_wav,
                                          ai_settings["tts_voice"]):
                    fb = input("❌ Both TTS engines failed. Fall back to the Original Audio "
                               "pipeline? [Y/n]: ").strip().lower()
                    if fb.startswith("n"):
                        print("⏭️ Skipping render entirely.")
                        return
                    audio_mode = "2"
                else:
                    transcript, words, dur = transcribe_audio(temp_wav, ai_settings)
                    if ai_settings["ai_correct_captions"]:
                        print("    -> Running AI typo correction on captions...")
                        words = correct_clip_captions(words, text_model)

                    assets_plan = plan_clip_assets(transcript, dur, available_assets,
                                                   {**ctx, **design}, text_model)
                    if assets_plan:
                        print(f"    ✨ AI strategically placed {len(assets_plan)} overlays.")
                        check_short_video_assets(assets_plan, project_dir, design)
                        resolve_caption_asset_conflict(design, assets_plan)

                    vid_total = (get_total_duration(selected_videos, proj.clips_dir)
                                 if not single_file else get_video_duration(master_vid_path))

                    start_t = 0.0
                    if vid_total is None:
                        print("    ⚠️ Sequence duration unknown; starting B-roll at 0s.")
                    elif ctx["start_mode"] == "2":
                        start_t = min(ctx["start_time"], max(0.0, vid_total - dur))
                    elif vid_total > dur:
                        start_t = random.uniform(0, vid_total - dur)

                    if not single_file and vid_total:
                        repeats = max(1, math.ceil((start_t + dur) / vid_total))
                        write_concat_file(concat_path,
                                          [os.path.join(proj.clips_dir, v) for v in selected_videos],
                                          repeats=repeats)

                    fx_plan = {"cam_windows": [], "zooms": []}
                    if design.get("fx_mode", "none") != "none":
                        vo_text = " ".join(w["word"] for w in words)
                        vision_ok = bool(frames_dir and manifest and manifest.get("frames"))
                        planned = None
                        if vision_ok and want_vision_plan(design, design["fx_mode"]):
                            print("    -> Planning editor FX from the timecoded "
                                  "screenshots...")
                            planned = vision_fx_plan(
                                design["fx_mode"], start_t, start_t + dur,
                                frames_dir, manifest, text_model,
                                transcript_lines="",
                                extra_context=("Voiceover script narrated over this "
                                               f"B-roll: {vo_text[:1500]}"),
                                layout=layout or {})
                        if planned is None:
                            planned = plan_editor_fx(vo_text, dur, design,
                                                     layout or {}, text_model)
                            if (design["fx_mode"] == "zoom" and planned["zooms"]
                                    and design.get("zoom_vision_assist") and vision_ok):
                                planned["zooms"] = refine_zoom_points_with_vision(
                                    planned["zooms"], start_t, frames_dir, manifest,
                                    words, layout or {})
                        fx_plan = planned

                    print(f"    -> Rendering Campaign_TTS.mp4 ({dur:.1f}s)...")
                    ok = execute_whop_render(vid_input_args, out_path, start_t, dur, words,
                                             script_obj.get("title", ""), design, assets_plan,
                                             project_dir, audio_path=temp_wav,
                                             loop_video=single_file,
                                             layout=layout, fx_plan=fx_plan)
                    if ok:
                        print(f"✅ Rendered: {out_path}")
                        post_copy = os.path.join(vid_out_dir, "Post_Copy.txt")
                        with open(post_copy, "w", encoding="utf-8") as f:
                            f.write(f"SOURCE PROJECT : {project_name}\n")
                            f.write(f"AUDIO PIPELINE : AI Voiceover "
                                    f"({ai_settings['tts_voice']})\n")
                            f.write(f"COLOR THEME    : "
                                    f"{COLOR_THEMES[design['color_theme']]['name']}\n")
                            if design.get("fx_mode", "none") != "none":
                                f.write(f"EDITOR FX      : {design['fx_mode']}\n")
                            if design.get("zoom_style") == "smooth":
                                f.write("ZOOM MOTION   : interpolated ease-in (whip zoom)\n")
                            if design.get("audio_edit", "none") != "none":
                                f.write(f"AUDIO EDIT    : {design['audio_edit']} "
                                        f"({JCUT_LAG}s offset)\n")
                            if design.get("audio_mastering") == "broadcast":
                                f.write("AUDIO MASTER  : broadcast loudnorm + room bed\n")
                            f.write("\n=== FINAL RENDER ===\n")
                            f.write(f"File      : {os.path.basename(out_path)}\n")
                            f.write(f"Hook Title: {script_obj.get('title', '')}\n")
                            f.write(f"B-Roll Win: {start_t:.1f}s - {start_t + dur:.1f}s\n")
                            f.write(f"Script    : {script_obj.get('text', '')}\n")
                            if assets_plan:
                                f.write(f"Assets    : {len(assets_plan)} overlay(s)\n")
                        print(f"  📝 Post copy: {post_copy}")
            finally:
                if os.path.exists(temp_wav):
                    os.remove(temp_wav)

        # ---- PIPELINE 2: ORIGINAL SPOKEN AUDIO ----
        if audio_mode == "2":
            print("\n🎵 Initializing Original Audio Pipeline over Video Sequence...")
            temp_audio = temp_path("temp_orig_*.wav")
            try:
                extract_audio(vid_input_args, temp_audio)
                transcript, words, dur = transcribe_audio(temp_audio, ai_settings)

                clips = find_whop_clips(transcript, whop_context, ai_settings, dur, text_model)
                c = clips[0] if clips else {"start_time": 0, "end_time": min(dur, 60),
                                            "top_hook_title": "WATCH THIS"}
                st = max(0.0, min(float(c.get("start_time", 0)), max(0.0, dur - 1.5)))
                et = min(float(dur), float(c.get("end_time", st + 60)))
                clip_dur = max(1.5, et - st)

                cw = slice_words(words, st, et, clip_dur)
                if ai_settings["ai_correct_captions"] and cw:
                    print("    -> Running AI typo correction on captions...")
                    cw = correct_clip_captions(cw, text_model)
                clip_transcript = " ".join(w["word"] for w in cw)

                assets_plan = plan_clip_assets(clip_transcript, clip_dur, available_assets,
                                               {**ctx, **design}, text_model)
                if assets_plan:
                    print(f"    ✨ AI strategically placed {len(assets_plan)} overlays.")
                    check_short_video_assets(assets_plan, project_dir, design)
                    resolve_caption_asset_conflict(design, assets_plan)

                fx_plan = {"cam_windows": [], "zooms": []}
                if design.get("fx_mode", "none") != "none":
                    vision_ok = bool(frames_dir and manifest and manifest.get("frames"))
                    planned = None
                    if vision_ok and want_vision_plan(design, design["fx_mode"]):
                        print("    -> Planning editor FX from the timecoded screenshots...")
                        planned = vision_fx_plan(
                            design["fx_mode"], st, st + clip_dur, frames_dir, manifest,
                            text_model,
                            transcript_lines=words_to_timed_lines(words, st, st + clip_dur),
                            layout=layout or {})
                    if planned is None:
                        planned = plan_editor_fx(clip_transcript, clip_dur, design,
                                                 layout or {}, text_model)
                        if (design["fx_mode"] == "zoom" and planned["zooms"]
                                and design.get("zoom_vision_assist") and vision_ok):
                            planned["zooms"] = refine_zoom_points_with_vision(
                                planned["zooms"], st, frames_dir, manifest, cw,
                                layout or {})
                    fx_plan = planned

                out_path = os.path.join(vid_out_dir, "Campaign_OriginalAudio.mp4")
                print(f"\n▶️ Rendering Master Video: {c.get('top_hook_title', 'Hook')}")
                print(f"    -> Rendering Campaign_OriginalAudio.mp4 "
                      f"({clip_dur:.1f}s)...")
                ok = execute_whop_render(vid_input_args, out_path, st, clip_dur, cw,
                                         c.get("top_hook_title", ""), design, assets_plan,
                                         project_dir, audio_path=None,
                                         layout=layout, fx_plan=fx_plan)
                if ok:
                    print(f"✅ Rendered: {out_path}")
                    post_copy = os.path.join(vid_out_dir, "Post_Copy.txt")
                    with open(post_copy, "w", encoding="utf-8") as f:
                        f.write(f"SOURCE PROJECT : {project_name}\n")
                        f.write("AUDIO PIPELINE : Original Spoken Audio\n")
                        f.write(f"COLOR THEME    : "
                                f"{COLOR_THEMES[design['color_theme']]['name']}\n")
                        if design.get("fx_mode", "none") != "none":
                            f.write(f"EDITOR FX      : {design['fx_mode']}\n")
                        if design.get("zoom_style") == "smooth":
                            f.write("ZOOM MOTION   : interpolated ease-in (whip zoom)\n")
                        if design.get("audio_edit", "none") != "none":
                            f.write(f"AUDIO EDIT    : {design['audio_edit']} "
                                    f"({JCUT_LAG}s offset)\n")
                        if design.get("audio_mastering") == "broadcast":
                            f.write("AUDIO MASTER  : broadcast loudnorm + room bed\n")
                        f.write("\n=== FINAL RENDER ===\n")
                        f.write(f"File      : {os.path.basename(out_path)}\n")
                        f.write(f"Hook Title: {c.get('top_hook_title', '')}\n")
                        f.write(f"Timestamp : {st:.1f}s - {et:.1f}s\n")
                        f.write(f"Transcript: {clip_transcript[:2000]}\n")
                        if assets_plan:
                            f.write(f"Assets    : {len(assets_plan)} overlay(s)\n")
                    print(f"  📝 Post copy: {post_copy}")
            finally:
                if os.path.exists(temp_audio):
                    os.remove(temp_audio)
    finally:
        if os.path.exists(concat_path):
            os.remove(concat_path)
        if frames_dir and not design.get("keep_frames", True):
            shutil.rmtree(frames_dir, ignore_errors=True)

    proj.save_state({"schema": 1, "last_mode": "campaign",
                     "last_render": render_tag,
                     "last_clips": selected_videos,
                     "last_design": {k: v for k, v in design.items()
                                     if isinstance(v, (str, int, float, bool))},
                     "updated": time.strftime("%Y-%m-%d %H:%M:%S")})
    print(f"\n✅ All Done! Sequence saved to: {vid_out_dir}")

    if neo(design, "clip_manifest"):
        entries = []
        for f in sorted(os.listdir(vid_out_dir)):
            if f.lower().endswith(".mp4"):
                entries.append({"file": f,
                                "duration": round(get_video_duration(
                                    os.path.join(vid_out_dir, f)) or 0, 2)})
        write_clip_manifest(vid_out_dir, entries,
                            source_label=", ".join(selected_videos))