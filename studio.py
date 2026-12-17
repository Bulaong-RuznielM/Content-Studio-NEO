#!/usr/bin/env python3
"""studio.py — captions, layouts and the ffmpeg filter-graph builders.

The ASS subtitle engine (every caption mode, hook style, watermark and keyword
pop), the five layout chains, background-blur chains, editor FX (split screen,
zooms/zoompan, mattes, divider, LUT/grain), vision-frame extraction with the
vision/FX planners, and all audio filter-graph builders.

Dependency order:  main -> modes -> studio -> core
"""

import math

from core import *  # noqa: F401,F403
# Explicit import: `from core import *` skips underscore names and can be
# brittle if core ever defines __all__. cold_open_engine() is the single
# source of truth for "is the Cold Open / hook engine on?", so pull it in
# by name and use it by name rather than reaching into raw design keys.
from core import cold_open_engine  # noqa: F401

# ================= 7. SHARED CORE: ASS SUBTITLE ENGINE =================
def sanitize_ass_text(text):
    """Prevents special characters from breaking ASS override tags."""
    return (str(text).replace("\\", "/").replace("{", "(")
            .replace("}", ")").replace("\n", " ").strip())


def format_ass_time(seconds):
    """Float seconds → ASS H:MM:SS.cc (rounding, negative clamp, cs cap 99)."""
    seconds = max(0.0, float(seconds))
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    if cs >= 100:
        cs = 99
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def format_top_hook_text(title, accent_color, primary_color, hook_style, max_chars_per_line=22):
    clean = sanitize_ass_text(title).upper()
    words = clean.split()
    lines, current = [], []
    for w in words:
        if current and len(" ".join(current + [w])) > max_chars_per_line:
            lines.append(" ".join(current))
            current = [w]
        else:
            current.append(w)
    if current:
        lines.append(" ".join(current))

    if hook_style == "3":
        return f"{{\\c{primary_color}&}}" + "\\N".join(lines)
    if len(lines) >= 2:
        first_line = lines[0]
        rest = "\\N".join(lines[1:])
        return f"{{\\c{accent_color}&}}{first_line}\\N{{\\c{primary_color}&}}{rest}"
    return f"{{\\c{accent_color}&}}{clean}"


def _paragraph_groups(clip_words, max_words=14, gap=1.0):
    """Splits words into paragraph chunks for the static paragraph-karaoke modes."""
    groups, cur = [], []
    for w in clip_words:
        if cur and (len(cur) >= max_words
                    or w["start"] - cur[-1]["end"] > gap
                    or cur[-1]["word"].endswith((".", "!", "?"))):
            groups.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        groups.append(cur)
    return groups


STOPWORDS = set("""
a an the and or but if then than that this these those there here is are was were be
been being am do does did doing have has had having i me my we our you your he him his
she her it its they them their to of in on at for with from by as so not no yes just
really very about into over after before because while what when where who how why all
some any can could would should will shall may might must gonna wanna got get go going
""".split())


def _clamp_caption_overlaps(events):
    """Prevent two spoken-caption lines being visible at the same instant.

    Whisper word timings are not perfectly contiguous, so the end of one
    karaoke line can run past the start of the next. ASS happily draws both,
    which looks like "extra captions" doubled at the bottom of the frame.
    Any spoken event whose end passes the following event's start is trimmed to
    that start. Hook / watermark / other layers (Layer != 0) are untouched.

    ASS event layout:
      Dialogue: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
    so the Text field is everything after the 9th comma — it may contain commas
    itself, which is why the line is split positionally and only 9 times."""
    def split_event(ev):
        if not ev.startswith("Dialogue:"):
            return None
        body = ev[len("Dialogue:"):].lstrip()
        fields = body.split(",", 9)
        return fields if len(fields) == 10 else None

    spoken = []
    for idx, ev in enumerate(events):
        fields = split_event(ev)
        if not fields or fields[0].strip() != "0":
            continue
        try:
            start = _ass_time_to_float(fields[1].strip())
            end = _ass_time_to_float(fields[2].strip())
        except (ValueError, IndexError):
            continue
        spoken.append((start, end, idx, fields))
    if len(spoken) < 2:
        return events

    spoken.sort(key=lambda t: (t[0], t[1]))
    out = list(events)
    for i in range(len(spoken) - 1):
        start, end, idx, fields = spoken[i]
        nxt_start = spoken[i + 1][0]
        if end > nxt_start - 0.001:
            new_end = nxt_start - 0.001
            if new_end - start <= 0.005:
                # Two words share (nearly) the same timestamp — whisper emits
                # zero-length words like 'you' 40.70->40.70. This line would
                # flash for ~0s and stack on top of the next one, so drop it
                # rather than draw two subtitles in the same instant.
                out[idx] = None
            else:
                fields = list(fields)
                fields[2] = format_ass_time(new_end)
                out[idx] = "Dialogue: " + ",".join(fields)
    return [ev for ev in out if ev is not None]


def _ass_time_to_float(ts):
    """'0:00:12.34' -> 12.34"""
    h, m, sec = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(sec)


def pick_keyword_words(clip_words, design, text_model=None):
    """E10: choose which spoken words deserve emphasis in the captions.

    Returns a set of word_start times (floats, clip-local) to pop.
    Strategy: an AI pass over the transcript picks the meaningful words; if the
    model is unavailable we fall back to a deterministic heuristic (long,
    non-stopword, capitalised or numeric tokens) so the feature never fails."""
    if not clip_words:
        return set()
    style = design.get("keyword_style", "off")
    if style == "off":
        return set()

    if design.get("keyword_ai", True) and text_model:
        text = " ".join(w["word"] for w in clip_words)[:4000]
        prompt = (
            "You choose which words in a short-form caption should be visually "
            "emphasised so the clip lands harder. Pick at most 4 words — the "
            "names, numbers, verbs and emotional words that carry the story. "
            "Ignore filler.\n"
            "Return ONLY JSON: {\"keywords\": [\"word\", ...]} using the exact "
            "words from the transcript, lowercase, no punctuation.\n\n"
            f"TRANSCRIPT:\n{text}"
        )
        try:
            raw = nano_gpt_chat([{"role": "user", "content": prompt}], text_model,
                                temperature=0.2, timeout=60)
            data = extract_json(raw, "object") or {}
            if isinstance(data, dict):
                kws_raw = data.get("keywords")
                if not isinstance(kws_raw, (list, tuple)):
                    kws_raw = []
                wanted = set()
                for k in kws_raw[:6]:
                    wanted.add(str(k).strip().lower().strip(".,!?;:\"'"))
                if wanted:
                    picked = set()
                    for w in clip_words:
                        core = w["word"].lower().strip(".,!?;:\"'")
                        if core in wanted:
                            picked.add(round(float(w["start"]), 3))
                    if picked:
                        print(f"    🔆 Highlighting {len(picked)} keyword(s): "
                              f"{', '.join(sorted(wanted)[:6])}")
                        return picked
        except (RuntimeError, TypeError, ValueError, AttributeError, KeyError):
            pass

    # Deterministic fallback.
    picked, longest = set(), []
    for w in clip_words:
        core = w["word"].strip(".,!?;:\"'")
        if len(core) < 4 or core.lower() in STOPWORDS:
            continue
        longest.append((len(core), w, core))
    for _, w, _c in sorted(longest, reverse=True)[:3]:
        picked.add(round(float(w["start"]), 3))
    if picked:
        print(f"    🔆 Highlighting {len(picked)} keyword(s) (heuristic).")
    return picked


def _dedupe_caption_events(events):
    """Drop spoken-caption lines that would draw the SAME text twice at once.

    Reported symptom: with face-tracked reframing the viewer saw the correct
    caption where it was asked for AND a duplicate at the bottom of the frame.
    A second, identical spoken event is one way that happens (two styles are
    stacked, or the same words are emitted twice on different layers). Identical
    (style, text) spoken events whose times overlap are collapsed to the first;
    Layer != 0 (hook / watermark) is never touched, and events with different
    text are always kept because they are legitimate consecutive captions."""
    seen = {}
    out = []
    for ev in events:
        if not ev.startswith("Dialogue:"):
            out.append(ev)
            continue
        fields = ev[len("Dialogue:"):].lstrip().split(",", 9)
        if len(fields) != 10 or fields[0].strip() != "0":
            out.append(ev)                      # hook / watermark layers
            continue
        try:
            start = _ass_time_to_float(fields[1].strip())
            end = _ass_time_to_float(fields[2].strip())
        except (ValueError, IndexError):
            out.append(ev)
            continue
        key = (fields[3].strip(), fields[9].strip())
        clash = False
        for (s0, e0) in seen.get(key, []):
            if start < e0 - 0.001 and s0 < end - 0.001:   # real overlap
                clash = True
                break
        if clash:
            continue
        seen.setdefault(key, []).append((start, end))
        out.append(ev)
    return out


# Every style build_ass_subtitles is allowed to reference. Anything outside this
# set means libass will silently fall back to its DEFAULT style, which draws at
# bottom-centre — exactly the "extra caption at the bottom" users report.
ASS_KNOWN_STYLES = ("TopHook", "WordCaptions", "ParaCaptions", "Watermark")


def _assert_ass_styles_defined(ass_header, events, ass_path):
    """Fail loudly instead of rendering a mystery caption at the bottom.

    libass does NOT error on an unknown style name: it substitutes its built-in
    Default style (bottom-centre, white). A typo or a mode that forgot to emit a
    style therefore shows up as a second caption in the wrong place, which is
    very hard to trace from the finished video. Validate before writing."""
    declared = set()
    for line in ass_header.splitlines():
        if line.startswith("Style:"):
            declared.add(line[len("Style:"):].split(",", 1)[0].strip())
    problems = []
    for ev in events:
        if not ev.startswith("Dialogue:"):
            continue
        fields = ev[len("Dialogue:"):].lstrip().split(",", 9)
        if len(fields) != 10:
            continue
        style = fields[3].strip()
        if style and style not in declared:
            problems.append(style)
    if problems:
        raise ValueError(
            f"ASS style not defined in header: {sorted(set(problems))} "
            f"(would render at the default bottom-centre position) — {ass_path}")


def build_ass_subtitles(ass_path, clip_words, clip_duration, top_hook_title, design,
                        landscape=False, time_offset=0.0):
    """Full caption engine (caption modes 1-4 preserved; 5 = Smooth Paragraph-Paced
    Karaoke, 6 = Minimalist Drop-Shadow), all hook styles, 3 positions, watermark.
    time_offset shifts caption word times (used by L-Cuts so captions stay synced
    to the delayed voice). design['caption_shift'] lifts captions (collision gate)."""
    theme = COLOR_THEMES.get(design.get("color_theme") or "1", COLOR_THEMES["1"])
    accent, primary = theme["accent"], theme["primary"]

    caption_mode = design.get("caption_mode") or "1"
    hook_style = design.get("hook_style") or "1"
    caption_pos = design.get("caption_pos") or "1"
    wm_text = design.get("wm_text", "")
    wm_pos = design.get("wm_pos", "1")

    if landscape:
        res_x, res_y, fk, vk = 1920, 1080, 0.85, 1080 / 1920
    else:
        res_x, res_y, fk, vk = 1080, 1920, 1.0, 1.0

    def F(x): return max(1, round(x * fk))
    def V(x): return max(0, round(x * vk))

    if caption_pos == "2":
        cap_align, cap_margin_v = 5, 0
    elif caption_pos == "3":
        cap_align, cap_margin_v = 2, V(520)
    else:
        cap_align, cap_margin_v = 2, V(420)
    # Runtime conflict gate result: lift captions out of an asset collision zone.
    cap_margin_v = max(0, cap_margin_v - int(design.get("caption_shift", 0)))

    hook_border_style = 3 if hook_style == "2" else 1
    hook_outline = F(16 if hook_style == "2" else 7)
    hook_shadow = 0 if hook_style == "2" else F(3)

    cap_border_style = 3 if caption_mode == "4" else 1
    cap_outline = F(14 if caption_mode == "4" else 8)
    cap_shadow = 0 if caption_mode == "4" else F(4)
    cap_fontsize = F(100 if caption_mode in ("2", "3") else 90)
    hook_fontsize, wm_fontsize = F(64), F(38)
    para_fontsize = F(64)

    wm_align, wm_margin_v, wm_margin_h = 6, V(20), F(40)
    if wm_pos == "1":
        wm_align, wm_margin_v = 9, V(150)
    elif wm_pos == "2":
        wm_align = 6
    elif wm_pos == "3":
        wm_align = 4
    elif wm_pos == "4":
        wm_align, wm_margin_v = 2, V(150)

    # Watermark appearance. Alpha is ASS &HAABBGGRR: 00 = opaque, FF = invisible.
    # 'boxed' switches BorderStyle 1 (outline) to 3 (opaque box) so the text sits
    # in a pill; its Outline value becomes the padding around the box.
    wm_style = str(design.get("wm_style", "1"))
    wm_box, wm_outline, wm_shadow = 1, 3, 0
    if wm_style == "2":                       # solid: fully opaque
        wm_alpha = "00"
    elif wm_style == "3":                     # boxed pill behind the text
        wm_alpha, wm_box, wm_outline = "10", 3, F(10)
    elif wm_style == "4":                     # bold outline for busy footage
        wm_alpha, wm_outline, wm_shadow = "00", F(6), F(2)
    else:                                     # 1 (default): subtle/translucent
        wm_alpha = "B4" if wm_pos == "1" else "70"

    ass_header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {res_x}
PlayResY: {res_y}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: TopHook,Sans,{hook_fontsize},{primary},{accent},&H00000000,&HB4000000,-1,0,0,0,100,100,1,0,{hook_border_style},{hook_outline},{hook_shadow},8,{F(70)},{F(70)},{V(210)},1
Style: WordCaptions,Sans,{cap_fontsize},{primary},{accent},&H00000000,&HB4000000,-1,0,0,0,100,100,1,0,{cap_border_style},{cap_outline},{cap_shadow},{cap_align},{F(70)},{F(70)},{cap_margin_v},1
Style: ParaCaptions,Sans,{para_fontsize},{primary},{accent},&H00000000,&HB4000000,-1,0,0,0,100,100,1,0,1,1,3,{cap_align},{F(70)},{F(70)},{cap_margin_v},1
Style: Watermark,Sans,{wm_fontsize},&H{wm_alpha}FFFFFF,&H0000FFFF,&H{wm_alpha}000000,&H{wm_alpha}000000,-1,0,0,0,100,100,0,0,{wm_box},{wm_outline},{wm_shadow},{wm_align},{wm_margin_h},{wm_margin_h},{wm_margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    end_ts = format_ass_time(clip_duration)
    hook_wrap = 30 if landscape else 22

    # L-Cut: shift caption word times so they ride the delayed voice track.
    off = max(0.0, float(time_offset or 0.0))
    cw = ([{"word": w["word"], "start": w["start"] + off, "end": w["end"] + off}
          for w in clip_words] if off else list(clip_words))

    if hook_style != "4" and top_hook_title:
        styled_hook = format_top_hook_text(top_hook_title, accent, primary, hook_style, hook_wrap)
        events.append(f"Dialogue: 1,0:00:00.00,{end_ts},TopHook,,0,0,0,,{styled_hook}")

    if wm_text:
        events.append(f"Dialogue: 2,0:00:00.00,{end_ts},Watermark,,0,0,0,,{sanitize_ass_text(wm_text)}")

    kws = design.get("_keyword_starts") or set()
    if off and kws:
        # Keyword starts come from the unshifted clip words; shift them with the
        # caption times so L-Cut captions still match their keywords.
        try:
            kws = {round(float(k) + off, 3) for k in kws}
        except (TypeError, ValueError):
            kws = set()

    def is_kw(w):
        """E10: is this caption word a chosen keyword?"""
        return kws and round(float(w["start"]), 3) in kws

    def kw_pop(w):
        """Extra ASS override tags that make a keyword visibly pop. Layered on
        top of whatever colours the current caption mode already applies."""
        style = design.get("keyword_style", "off")
        if style == "color":
            return f"{{\\c{HIGHLIGHT_COLOR}&\\fscx118\\fscy118}}"
        if style == "box":
            return "{\\bord12\\3c&H000000&\\fscx112\\fscy112}"
        return "{\\fscx124\\fscy124\\bord14}"      # "scale" (default)

    if caption_mode == "2":  # single-word fast pop
        for i, w in enumerate(cw):
            w_start, w_end = w["start"], w["end"]
            if i + 1 < len(cw) and (cw[i + 1]["start"] - w_end) < 0.22:
                w_end = cw[i + 1]["start"]  # anti-flicker stretch
            token = sanitize_ass_text(w["word"]).upper()
            extra = kw_pop(w) if is_kw(w) else f"{{\\c{accent}&\\fscx115\\fscy115}}"
            events.append(
                f"Dialogue: 0,{format_ass_time(w_start)},{format_ass_time(max(w_start + 0.08, w_end))},"
                f"WordCaptions,,0,0,0,,{extra}{token}"
            )
    elif caption_mode in ("5", "6"):
        # Premium typography: 1-2 static lines; color/scale shifts word-by-word.
        max_chars = 38 if landscape else 28
        for group in _paragraph_groups(cw):
            total_chars = sum(len(w["word"]) + 1 for w in group) - 1
            brk = len(group)
            if total_chars > max_chars:
                acc = 0
                for wi, w in enumerate(group):
                    acc += len(w["word"]) + (1 if wi else 0)
                    if acc > max_chars:
                        brk = max(1, wi)
                        break
            for ai, aw in enumerate(group):
                ws = aw["start"]
                we = (group[ai + 1]["start"] if ai + 1 < len(group)
                      else max(aw["end"], ws + 0.2))
                parts = []
                for wi, item in enumerate(group):
                    token = sanitize_ass_text(item["word"])
                    if caption_mode == "5":
                        # Base captions stay WHITE; only the word being
                        # spoken right now turns accent gold. This was
                        # inverted before (spoken=gold, active=white).
                        if wi == ai:
                            col = accent            # active → Hormozi gold
                        else:
                            col = primary           # the rest → white
                        if is_kw(item):
                            # E10: keyword keeps its pop regardless of state.
                            # Reset border/scale/colour after the token so the
                            # pop never leaks onto the following words.
                            parts.append(f"{{\\c{col}&}}{kw_pop(item)}{token}"
                                         f"{{\\c{col}&\\fscx100\\fscy100\\bord1}}")
                        else:
                            parts.append(f"{{\\c{col}&}}{token}")
                    else:  # 6: minimalist white, soft shadow, gold active word
                        if wi == ai:
                            extra = kw_pop(item) if is_kw(item) else ""
                            # Active word turns accent gold, then resets to
                            # white/scale 100/border 1 so the rest of the line
                            # stays the base colour and style.
                            parts.append(f"{extra}{{\\c{accent}&\\fscx107\\fscy107}}"
                                         f"{token}"
                                         f"{{\\c{primary}&\\fscx100\\fscy100\\bord1}}")
                        elif is_kw(item):
                            parts.append(f"{kw_pop(item)}{token}"
                                         f"{{\\c{primary}&\\fscx100\\fscy100\\bord1}}")
                        else:
                            parts.append(f"{{\\c{primary}&}}{token}")
                    if wi == brk - 1 and brk < len(group):
                        parts[-1] += "\\N"
                # Do not insert a space right after a hard line break (\N), or
                # the wrapped line starts with an unwanted leading space.
                rendered = " ".join(parts).replace("\\N ", "\\N")
                events.append(
                    f"Dialogue: 0,{format_ass_time(ws)},{format_ass_time(max(ws + 0.1, we))},"
                    f"ParaCaptions,,0,0,0,,{rendered}"
                )
    else:  # grouped karaoke (3-word / 2-word / boxed pill)
        max_w = 2 if caption_mode == "3" else 3
        groups, curr = [], []
        for w in cw:
            if curr:
                gap = w["start"] - curr[-1]["end"]
                ends_sent = curr[-1]["word"].endswith((".", "!", "?", ","))
                if len(curr) >= max_w or gap > 0.45 or ends_sent:
                    groups.append(curr)
                    curr = [w]
                else:
                    curr.append(w)
            else:
                curr.append(w)
        if curr:
            groups.append(curr)

        for group in groups:
            for act_idx, act_word in enumerate(group):
                w_start = act_word["start"]
                w_end = (group[act_idx + 1]["start"] if act_idx + 1 < len(group)
                         else max(act_word["end"], w_start + 0.15))
                parts = []
                for idx, item in enumerate(group):
                    token = sanitize_ass_text(item["word"]).upper()
                    if idx == act_idx:
                        if is_kw(item):
                            parts.append(f"{kw_pop(item)}{token}"
                                         f"{{\\c{primary}&\\fscx100\\fscy100\\bord{cap_outline}}}")
                        elif caption_mode == "4":
                            parts.append(f"{{\\c{accent}&}}{token}{{\\c{primary}&}}")
                        else:
                            parts.append(f"{{\\c{accent}&\\fscx114\\fscy114}}{token}"
                                         f"{{\\c{primary}&\\fscx100\\fscy100}}")
                    else:
                        parts.append(token)
                events.append(
                    f"Dialogue: 0,{format_ass_time(w_start)},{format_ass_time(max(w_start + 0.06, w_end))},"
                    f"WordCaptions,,0,0,0,,{' '.join(parts)}"
                )

    events = _clamp_caption_overlaps(events)
    events = _dedupe_caption_events(events)
    _assert_ass_styles_defined(ass_header, events, ass_path)

    with open(ass_path, "w", encoding="utf-8") as f:
        f.write(ass_header + "\n".join(events) + "\n")

# ================= 8. SHARED CORE: LAYOUT FILTER GRAPHS =================
def _bg_blur_chain(cinema, landscape, method):
    """Part 1.2: background blur. 'optimized' = downscale→blur→upscale multi-pass
    (much faster); 'classic' = the original full-canvas boxblur. Both available.

    FIX: the optimized branch used to ignore `cinema` entirely, so with the
    recommended optimized blur the 'Darkened Cinema Canvas' layout (crop mode 3)
    rendered IDENTICALLY to the plain 'Blurred Background Canvas' (mode 2).
    The darkening/desaturation grade is now applied in both branches, keeping
    each layout distinct as its menu entry promises."""
    grade = ",eq=brightness=-0.35:saturation=0.7" if cinema else ""
    if method == "optimized":
        tw, th = (320, 180) if landscape else (180, 320)
        W, H = (1920, 1080) if landscape else (1080, 1920)
        return (f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},"
                f"boxblur=10:2,scale={W}:{H}:flags=bilinear{grade}")
    return "boxblur=30:5" + grade if cinema else "boxblur=25:5"


def build_vf_filter(crop_mode, ass_name, grade=False, include_ass=True,
                    blur="classic", sharpen=False, pre_ass="", face_crop=None):
    """Single-input -vf graph for the Viral-Clips renderer. All 5 layouts real.
    include_ass=False returns the layout chain only (no ASS) so editor-FX
    overlays can be inserted before the subtitle burn-in.
    pre_ass = extra filters (J-Cut tpad / letterbox mattes) burned in just
    before the ASS subtitle filter."""
    g = f",{GRADE_FILTER}" if grade else ""
    sh = f"{SHARPEN_FILTER}," if sharpen else ""
    blur_c2 = _bg_blur_chain(False, False, blur)
    blur_c3 = _bg_blur_chain(True, False, blur)
    blur_c4 = _bg_blur_chain(False, False, blur)
    if include_ass:
        a = ("," + pre_ass + ",ass=" + ass_name) if pre_ass else ",ass=" + ass_name
    else:
        a = ""
    if crop_mode == "2":
        return ("split[bg][fg];"
                "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"{blur_c2},setsar=1[bb];"
                f"[fg]scale=1080:1920:force_original_aspect_ratio=decrease,{sh}setsar=1[fs];"
                f"[bb][fs]overlay=(W-w)/2:(H-h)/2{g}{a}")
    if crop_mode == "3":
        return ("split[bg][fg];"
                "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"{blur_c3},setsar=1[bd];"
                f"[fg]scale=1080:1920:force_original_aspect_ratio=decrease,{sh}setsar=1[fs];"
                f"[bd][fs]overlay=(W-w)/2:(H-h)/2{g}{a}")
    if crop_mode == "4":
        return ("split[bg][fg];"
                "[bg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"{blur_c4},setsar=1[bb];"
                f"[fg]crop=iw*0.72:ih,scale=1080:1920:force_original_aspect_ratio=decrease,"
                f"{sh}setsar=1[fz];"
                f"[bb][fz]overlay=(W-w)/2:(H-h)/2{g}{a}")
    if crop_mode == "5":
        return (f"scale=1920:1080:force_original_aspect_ratio=decrease,"
                f"{sh}pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1{g}{a}")
    # E9: when a face track exists, crop the ORIGINAL frame at the tracked X
    # (the expression is evaluated per-frame) and only then scale to 9:16.
    # Without a track this is byte-identical to the previous behaviour.
    if face_crop:
        # FIX: this branch used to hard-concatenate a trailing comma before the
        # grade, producing "...setsar=1,,ass=..." whenever grade was OFF and no
        # other filter filled the gap. ffmpeg treats the empty element as a
        # filter name and dies with "No such filter: ''" (verified on 6.1), so
        # face-tracked renders failed outright in that configuration. Build the
        # chain as a list of non-empty parts instead of gluing strings together.
        parts = [face_crop, "scale=1080:1920", f"{sh}setsar=1" if sh else "setsar=1"]
        if g:
            parts.append(g.lstrip(","))
        if a:
            parts.append(a.lstrip(","))
        return ",".join(p for p in parts if p)
    return (f"scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920,{sh}setsar=1{g}{a}")


def layout_chain(crop_mode, grade, in_lbl, out_lbl, blur="classic", sharpen=False):
    """Labeled [in]→[out] version of the same five layouts, for -filter_complex."""
    g = f",{GRADE_FILTER}" if grade else ""
    sh = f"{SHARPEN_FILTER}," if sharpen else ""
    blur_c2 = _bg_blur_chain(False, False, blur)
    blur_c3 = _bg_blur_chain(True, False, blur)
    blur_c4 = _bg_blur_chain(False, False, blur)
    if crop_mode == "2":
        return (f"[{in_lbl}]split[lbg][lfg];"
                f"[lbg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"{blur_c2},setsar=1[lbb];"
                f"[lfg]scale=1080:1920:force_original_aspect_ratio=decrease,{sh}setsar=1[lfs];"
                f"[lbb][lfs]overlay=(W-w)/2:(H-h)/2{g}[{out_lbl}]")
    if crop_mode == "3":
        return (f"[{in_lbl}]split[lbg][lfg];"
                f"[lbg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"{blur_c3},setsar=1[lbd];"
                f"[lfg]scale=1080:1920:force_original_aspect_ratio=decrease,{sh}setsar=1[lfs];"
                f"[lbd][lfs]overlay=(W-w)/2:(H-h)/2{g}[{out_lbl}]")
    if crop_mode == "4":
        return (f"[{in_lbl}]split[lbg][lfg];"
                f"[lbg]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                f"{blur_c4},setsar=1[lbb];"
                f"[lfg]crop=iw*0.72:ih,scale=1080:1920:force_original_aspect_ratio=decrease,"
                f"{sh}setsar=1[lfz];"
                f"[lbb][lfz]overlay=(W-w)/2:(H-h)/2{g}[{out_lbl}]")
    if crop_mode == "5":
        return (f"[{in_lbl}]scale=1920:1080:force_original_aspect_ratio=decrease,"
                f"{sh}pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1{g}[{out_lbl}]")
    return (f"[{in_lbl}]scale=1080:1920:force_original_aspect_ratio=increase,"
            f"crop=1080:1920,{sh}setsar=1{g}[{out_lbl}]")

# ============ 11B. EDITOR FX: TIMECODED SCREENSHOTS, SPLIT SCREEN, ZOOMS ============
FACECAM_SIZE_FRACS = {"small": (0.22, 0.26), "medium": (0.30, 0.34), "large": (0.38, 0.42)}
ZOOM_LEVELS = {"1": 1.20, "2": 1.35, "3": 1.50}


def extract_vision_frames(video_path, frames_dir, interval=2.0, height=720, seek_args=None):
    """Extracts 720p screenshots (1 per `interval` seconds), TIMECODED three ways:
    1) 'frames_manifest.json' maps every frame file to its exact timestamp (program use).
    2) A 'T=<seconds>s' stamp is burned into each image when ffmpeg drawtext is
       available (auto-fallback to plain frames otherwise).
    3) Every AI prompt labels each image with its manifest timestamp anyway.
    seek_args: optional input options (e.g. -ss/-t for pre-trimmed ingests) so the
    manifest timebase matches the transcription timebase.
    Cached: existing frames + manifest are reused across runs."""
    manifest_path = os.path.join(frames_dir, "frames_manifest.json")
    existing = (sorted(f for f in os.listdir(frames_dir)
                       if f.startswith("frame_") and f.lower().endswith(".jpg"))
                if os.path.isdir(frames_dir) else [])
    if existing and os.path.exists(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                manifest = json.load(f)
            if manifest.get("frames"):
                print(f"    📸 Reusing {len(existing)} cached timecoded frames in "
                      f"'{os.path.basename(frames_dir)}'.")
                return existing, manifest
        except (OSError, json.JSONDecodeError):
            pass
    # Legacy frames extracted without a manifest: rebuild timecodes from numbering
    if existing and not os.path.exists(manifest_path):
        manifest = {"interval": interval, "height": height, "timecode_burned": False,
                    "video": os.path.basename(video_path),
                    "frames": {fn: i * interval for i, fn in enumerate(existing)}}
        try:
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2)
        except OSError:
            pass
        print(f"    📸 Reusing {len(existing)} cached frames (timecodes rebuilt).")
        return existing, manifest

    os.makedirs(frames_dir, exist_ok=True)
    print(f"    📸 Extracting timecoded 720p frames (1 per {interval:g}s) for AI context...")
    out_pat = os.path.join(frames_dir, "frame_%05d.jpg")
    base_vf = f"fps=1/{interval},scale=-1:{height}"
    tc_vf = (base_vf +
             ",drawtext=text='T=%{eif\\:trunc(t)\\:d}s':x=12:y=12:fontsize=42:"
             "fontcolor=yellow:box=1:boxcolor=black@0.65:boxborderw=10:font=Sans")
    pre = list(seek_args or [])
    burned = run_ffmpeg(["ffmpeg", "-y"] + pre + ["-i", video_path, "-vf", tc_vf,
                         "-q:v", "5", out_pat], label="timecoded vision frames")
    if not burned:
        burned = False
        run_ffmpeg(["ffmpeg", "-y"] + pre + ["-i", video_path, "-vf", base_vf,
                    "-q:v", "5", out_pat], label="vision frames")
    files = sorted(f for f in os.listdir(frames_dir)
                   if f.startswith("frame_") and f.lower().endswith(".jpg"))
    if not files:
        print("    ⚠️ Frame extraction produced no images.")
        return [], None
    manifest = {"interval": interval, "height": height, "timecode_burned": burned,
                "video": os.path.basename(video_path),
                "frames": {fn: i * interval for i, fn in enumerate(files)}}
    try:
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)
    except OSError:
        pass
    print(f"    🕒 Timecoded {len(files)} frames (manifest: frames_manifest.json).")
    return files, manifest


def select_frames_in_window(manifest, st, et, max_frames=8):
    """[(timestamp, filename)] pairs whose timecodes fall inside [st, et],
    evenly subsampled down to max_frames. Sorted oldest first."""
    frames = (manifest or {}).get("frames", {})
    picks = sorted((ts, fn) for fn, ts in frames.items() if st <= ts <= et)
    if not picks:
        return []
    if len(picks) > max_frames:
        if max_frames <= 1:
            picks = picks[:1] if max_frames == 1 else []
        else:
            idxs = [round(i * (len(picks) - 1) / (max_frames - 1)) for i in range(max_frames)]
            seen, sub = set(), []
            for i in idxs:
                if i not in seen:
                    seen.add(i)
                    sub.append(picks[i])
            picks = sub
    return picks


def words_to_timed_lines(words, st, et, max_words_per_line=14):
    """Timestamped transcript lines ('[12.4s-15.2s] word word ...') for the words
    overlapping [st, et], in the words' OWN timebase (absolute video time in
    Viral mode / sequence time in Whop original-audio mode)."""
    ws = [w for w in words if w["end"] > st and w["start"] < et]
    lines, cur = [], []
    for w in ws:
        if cur and (len(cur) >= max_words_per_line or w["start"] - cur[-1]["end"] > 0.8):
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    return "\n".join(f"[{ln[0]['start']:.1f}s-{ln[-1]['end']:.1f}s] "
                     + " ".join(w["word"] for w in ln) for ln in lines)


def detect_video_layout(frames_dir, frame_files, manifest=None):
    """Vision-detect the facecam/avatar with a PRECISE bounding box (cam_box) and
    cam_type (webcam / circle / overlay / VTuber model), using TIMECODED sample
    frames. Cached to Vision_Layout.json (old caches without cam_box still work —
    the corner+size presets take over)."""
    cache = os.path.join(frames_dir, "Vision_Layout.json")
    if os.path.exists(cache):
        try:
            with open(cache, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            pass
    data = {}
    failed = False
    if frame_files:
        if len(frame_files) >= 4:
            idxs = [0, len(frame_files) // 3, (2 * len(frame_files)) // 3,
                    len(frame_files) - 1]
            picks = [frame_files[i] for i in idxs]
        else:
            picks = frame_files[:4]
        frame_ts = (manifest or {}).get("frames", {})
        content = [{"type": "text", "text": (
            "These are TIMECODED screenshots sampled from one stream/VOD (oldest to "
            "newest; each is labeled with its exact video timestamp). Identify the "
            "creator's facecam or on-camera presence. A VTuber model / animated avatar "
            "COUNTS as the facecam — box the avatar. Reply ONLY with raw JSON:\n"
            '{"has_facecam": true, '
            '"cam_box": [0.03, 0.68, 0.30, 0.30], '
            '"cam_type": "webcam_rect|circle|vtuber_model|corner_overlay|full_screen|none", '
            '"corner": "top_left|top_right|bottom_left|bottom_right|none", '
            '"size": "small|medium|large", "shape": "rect|circle|full_screen", '
            '"roi_hints": "short list of interesting on-screen regions and their rough '
            'screen position (e.g. minimap bottom_right, chat left, dashboard top_right)"}\n'
            '"cam_box" is [x, y, w, h] as FRACTIONS (0.0-1.0) of the frame: the tight '
            "bounding box of the cam/avatar region (x, y = top-left corner). If the whole "
            "frame is a talking head or a full-screen avatar, set shape=full_screen and "
            "cam_type=full_screen. size is the cam's share of the frame "
            "(small<25%, medium~30%, large>38%).")}]
        for fn in picks:
            ts = frame_ts.get(fn)
            label = f"FRAME at t={ts:.1f}s:" if ts is not None else f"FRAME {fn}:"
            try:
                with open(os.path.join(frames_dir, fn), "rb") as im:
                    b64 = base64.b64encode(im.read()).decode("utf-8")
            except OSError:
                continue
            content.append({"type": "text", "text": label})
            content.append({"type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
        try:
            resp = nano_gpt_chat([{"role": "user", "content": content}],
                                 VISION_MODEL, temperature=0.1, timeout=90, max_tokens=200)
            parsed = extract_json(resp, "object")
            if isinstance(parsed, dict) and parsed:
                data = parsed
            else:
                failed = True
                print("    ⚠️ Vision layout detection returned no usable JSON; "
                      "assuming no facecam (result not cached).")
        except (RuntimeError, TypeError, ValueError) as e:
            failed = True
            print(f"    ⚠️ Vision layout detection failed ({e}); assuming no facecam.")

    corner = str(data.get("corner", "none")).lower()
    if corner not in ("top_left", "top_right", "bottom_left", "bottom_right"):
        corner = None
    size = str(data.get("size", "medium")).lower()
    if size not in FACECAM_SIZE_FRACS:
        size = "medium"
    cam_type = str(data.get("cam_type", "webcam_rect")).lower()
    if cam_type not in ("webcam_rect", "circle", "vtuber_model", "corner_overlay",
                        "full_screen", "none"):
        cam_type = "webcam_rect"
    cam_box = None
    box = data.get("cam_box")
    if isinstance(box, (list, tuple)) and len(box) == 4:
        try:
            bx, by, bw, bh = (float(v) for v in box)
        except (TypeError, ValueError):
            bx = by = bw = bh = -1.0
        if 0 < bw <= 1.0 and 0 < bh <= 1.0:
            cam_box = [min(max(bx, 0.0), max(0.0, 1.0 - bw)),
                       min(max(by, 0.0), max(0.0, 1.0 - bh)), bw, bh]
    shape = str(data.get("shape", "rect")).lower()
    has_cam = (bool(data.get("has_facecam"))
               and cam_type not in ("none", "full_screen")
               and shape != "full_screen"
               and (cam_box is not None or corner is not None))
    layout = {"has_facecam": has_cam, "cam_box": cam_box, "cam_type": cam_type,
              "corner": corner, "size": size,
              "roi_hints": str(data.get("roi_hints", ""))[:300]}
    if failed:
        # Never cache a transient vision/parse failure as "no facecam".
        layout["detection_error"] = True
        return layout
    try:
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(layout, f, indent=2)
    except OSError:
        pass
    return layout


def _cam_fracs(layout):
    """Corner+size preset → (x, y, w, h) fractions. Fallback when no cam_box."""
    if not layout or not layout.get("has_facecam") or not layout.get("corner"):
        return None
    wf, hf = FACECAM_SIZE_FRACS.get(layout.get("size", "medium"),
                                    FACECAM_SIZE_FRACS["medium"])
    m = 0.02
    xf = m if "left" in layout["corner"] else 1 - m - wf
    yf = m if "top" in layout["corner"] else 1 - m - hf
    return xf, yf, wf, hf


def _cam_box(layout):
    """Best-known (x, y, w, h) fractions of the facecam/avatar region: the
    vision-detected precise box if present, else the corner+size preset."""
    if not layout or not layout.get("has_facecam"):
        return None
    box = layout.get("cam_box")
    if isinstance(box, (list, tuple)) and len(box) == 4:
        try:
            x, y, w, h = (float(v) for v in box)
        except (TypeError, ValueError):
            x = y = w = h = -1.0
        if 0 < w <= 1.0 and 0 < h <= 1.0:
            x = min(max(x, 0.0), max(0.0, 1.0 - w))
            y = min(max(y, 0.0), max(0.0, 1.0 - h))
            return x, y, w, h
    return _cam_fracs(layout)


def _main_box(cam):
    """Region of the source shown in the MAIN (top) panel. Small corner cams:
    the full frame (the little cam staying visible in the gameplay is the
    standard clip look). Large side overlays (VTuber models / half-frame
    avatars): the complementary side region, so the avatar isn't shown twice."""
    if not cam:
        return None
    x, y, w, h = cam
    if w >= 0.45:  # large side overlay (VTuber model / half-frame avatar)
        if x + w / 2 < 0.5:   # cam sits left → main = right part
            mw = 1.0 - x - w
        else:                 # cam sits right → main = left part
            mw = x
        if mw < 0.25:
            return None     # avatar dominates the frame — keep the full frame
        return ((x + w, 0.0, mw, 1.0) if x + w / 2 < 0.5
                else (0.0, 0.0, mw, 1.0))
    return None


def auto_cam_frac(layout):
    """Auto split ratio from the detected cam type/size (cam share of the frame)."""
    cam = _cam_box(layout)
    cam_type = str((layout or {}).get("cam_type", "webcam_rect")).lower()
    if cam:
        area = cam[2] * cam[3]
        if cam_type == "vtuber_model" or area >= 0.30:
            return 0.55
        if area <= 0.06:
            return 0.45
    elif cam_type == "vtuber_model":
        return 0.55
    return 0.50


def resolve_cam_frac(design, layout):
    """User's split_ratio choice ('auto', a percent, or premium '35') → cam fraction."""
    r = design.get("split_ratio", "auto")
    if r == "auto":
        return auto_cam_frac(layout)
    try:
        f = float(r) / 100.0
    except (TypeError, ValueError):
        return 0.50
    return min(max(f, 0.25), 0.70)


def split_screen_chains(layout, landscape, grade=False, cam_frac=0.5):
    """Reference-style split screen — full-bleed, no black pillars:
    - 9:16 portrait: main content cover-fills the TOP region; the facecam
      (webcam OR VTuber avatar, cropped by its detected box) is cover-blown-up
      into the BOTTOM region (reference layout).
    - 16:9 landscape: main cover-fills the LEFT region, cam the RIGHT pillar.
    Both halves cover-fill (zoom-to-fill), so there are never black bars.
    Returns (main_chain, cam_chain, overlay_position, seam_px) or None if no cam box."""
    cam = _cam_box(layout)
    if not cam:
        return None
    x, y, w, h = cam
    cam_crop = (f"crop=w='iw*{w:.3f}':h='ih*{h:.3f}'"
                f":x='iw*{x:.3f}':y='ih*{y:.3f}'")
    main = _main_box(cam)
    if main:
        mx, my, mw, mh = main
        main_crop = (f"crop=w='iw*{mw:.3f}':h='ih*{mh:.3f}'"
                     f":x='iw*{mx:.3f}':y='ih*{my:.3f}'")
    else:
        main_crop = "crop=w=iw:h=ih"
    g = f",{GRADE_FILTER}" if grade else ""

    if landscape:
        frac = min(max(cam_frac, 0.22), 0.42)
        wc = max(round(1920 * frac), 300)
        wm = 1920 - wc
        main_chain = (f"{main_crop},scale={wm}:1080:force_original_aspect_ratio=increase,"
                      f"crop={wm}:1080,setsar=1{g},"
                      f"pad=1920:1080:0:0:color=black")
        cam_chain = (f"{cam_crop},scale={wc}:1080:force_original_aspect_ratio=increase,"
                     f"crop={wc}:1080,setsar=1{g}")
        return main_chain, cam_chain, f"overlay={wm}:0", wm

    hc = max(round(1920 * min(max(cam_frac, 0.25), 0.70)), 300)
    hm = 1920 - hc
    main_chain = (f"{main_crop},scale=1080:{hm}:force_original_aspect_ratio=increase,"
                  f"crop=1080:{hm},setsar=1{g},"
                  f"pad=1080:1920:0:0:color=black")
    cam_chain = (f"{cam_crop},scale=1080:{hc}:force_original_aspect_ratio=increase,"
                 f"crop=1080:{hc},setsar=1{g}")
    return main_chain, cam_chain, f"overlay=0:{hm}", hm


def _enable_expr(windows):
    if not windows:
        return "0"
    return "+".join(f"between(t,{w['start']:.2f},{w['end']:.2f})" for w in windows)


def _jcut_tpad(design):
    """J-Cut: video content is tpad-delayed so the vocal (and its captions, which
    ride the audio timeline) lead the visual scene change by 0.5s."""
    return (f"tpad=start_duration={JCUT_LAG:.2f}:start_mode=clone"
            if design.get("audio_edit") == "jcut" else "")


def _matte_drawboxes(design, landscape, gate=""):
    """2.39:1 theatrical mattes. matte_mode: 'all' (always), 'gated' (only when a
    gate expression is supplied, e.g. outside split moments), 'off'."""
    mode = design.get("matte_mode", "off")
    if mode == "off":
        return ""
    W, H = (1920, 1080) if landscape else (1080, 1920)
    bar = max(2, int(round((H - W / 2.39) / 2)))
    en = f":enable='{gate}'" if (mode == "gated" and gate) else ""
    return (f"drawbox=x=0:y=0:w={W}:h={bar}:color=black:t=fill{en},"
            f"drawbox=x=0:y={H - bar}:w={W}:h={bar}:color=black:t=fill{en}")


def _pre_ass_chain(design, landscape, matte_gate=""):
    """Filters burned in just before the ASS subtitle pass (J-Cut tpad + mattes
    + NEO LUT/grain finishing). Returns '' when nothing is enabled."""
    parts = [p for p in (_jcut_tpad(design), _matte_drawboxes(design, landscape, matte_gate),
                         _neo_video_finish(design))
             if p]
    return ",".join(parts)


def _divider_drawbox(design, landscape, seam, gate=""):
    """Golden-ratio gray boundary axis line between split panels (user-adjustable)."""
    d = design.get("split_divider")
    if not d:
        return ""
    try:
        thick = max(1, int(d.get("thickness", 6)))
    except (TypeError, ValueError):
        thick = 6
    col = str(d.get("color", "808080"))
    if not (len(col) == 6 and all(c in "0123456789abcdefABCDEF" for c in col)):
        col = "808080"
    en = f":enable='{gate}'" if gate else ""
    if landscape:
        return f"drawbox=x={seam}:y=0:w={thick}:h=1080:color=0x{col}:t=fill{en}"
    return f"drawbox=x=0:y={seam}:w=1080:h={thick}:color=0x{col}:t=fill{en}"


def _zoom_xy_exprs(zooms, cam=None):
    """crop w/h are fixed (evaluated once); x/y are per-frame, so ONE zoom branch
    can aim at a different target per window via nested if(between(t,...)).
    Targets may be precise 'point' fractions [x, y] (from the vision planner),
    coarse regions, or the facecam/avatar box center."""
    def offsets(z):
        pt = z.get("point")
        if isinstance(pt, (list, tuple)) and len(pt) == 2:
            try:
                px = min(max(float(pt[0]), 0.0), 1.0)
                py = min(max(float(pt[1]), 0.0), 1.0)
                return (f"clip(iw*{px:.3f}-ow/2,0,iw-ow)",
                        f"clip(ih*{py:.3f}-oh/2,0,ih-oh)")
            except (TypeError, ValueError):
                pass
        t = z.get("target", "center")
        if t == "left":
            return "0", "(ih-oh)/2"
        if t == "right":
            return "iw-ow", "(ih-oh)/2"
        if t == "top":
            return "(iw-ow)/2", "0"
        if t == "bottom":
            return "(iw-ow)/2", "ih-oh"
        if t == "facecam" and cam:
            cx, cy = cam[0] + cam[2] / 2, cam[1] + cam[3] / 2
            return (f"clip(iw*{cx:.3f}-ow/2,0,iw-ow)",
                    f"clip(ih*{cy:.3f}-oh/2,0,ih-oh)")
        return "(iw-ow)/2", "(ih-oh)/2"

    x_expr, y_expr = "(iw-ow)/2", "(ih-oh)/2"
    for z in reversed(zooms):
        tx, ty = offsets(z)
        cond = f"between(t,{z['start']:.2f},{z['end']:.2f})"
        x_expr = f"if({cond},{tx},{x_expr})"
        y_expr = f"if({cond},{ty},{y_expr})"
    return x_expr, y_expr


def _smooth_zoompan_chain(zooms, lvl, cw, ch, cam=None, fps=30.0):
    """Whip-zoom path (premium 'Interpolated Ease-In Zooms'): ONE zoompan branch
    whose zoom/x/y expressions ease in and out over ~6-10 frames per window,
    replacing hard punch-cuts with cubic polynomial motion."""
    fps = min(max(float(fps or 30.0), 5.0), 120.0)
    ramp = min(0.35, 10.0 / fps)  # ≈6-10 active frames at the source rate

    def tgt(z):
        pt = z.get("point")
        if isinstance(pt, (list, tuple)) and len(pt) == 2:
            try:
                return (min(max(float(pt[0]), 0.0), 1.0),
                        min(max(float(pt[1]), 0.0), 1.0))
            except (TypeError, ValueError):
                pass
        t = z.get("target", "center")
        if t == "left":
            return 0.0, 0.5
        if t == "right":
            return 1.0, 0.5
        if t == "top":
            return 0.5, 0.0
        if t == "bottom":
            return 0.5, 1.0
        if t == "facecam" and cam:
            return cam[0] + cam[2] / 2, cam[1] + cam[3] / 2
        return 0.5, 0.5

    zexpr, xexpr, yexpr = "1", "(in_w-in_w/zoom)*0.5", "(in_h-in_h/zoom)*0.5"
    L = float(lvl)
    for z in reversed(zooms):
        s, e = float(z["start"]), float(z["end"])
        r = min(ramp, (e - s) / 3.0)
        fx, fy = tgt(z)
        zexpr = (f"if(between(in_time,{s:.2f},{s + r:.2f}),"
                 f"1+{L - 1:.4f}*pow(clip((in_time-{s:.2f})/{r:.3f},0,1),3),"
                 f"if(between(in_time,{s + r:.2f},{e - r:.2f}),{L:.4f},"
                 f"if(between(in_time,{e - r:.2f},{e:.2f}),"
                 f"{L:.4f}-{L - 1:.4f}*pow(clip((in_time-{e - r:.2f})/{r:.3f},0,1),3),"
                 f"{zexpr})))")
        xexpr = (f"if(between(in_time,{s:.2f},{e:.2f}),"
                 f"(in_w-in_w/zoom)*{fx:.3f},{xexpr})")
        yexpr = (f"if(between(in_time,{s:.2f},{e:.2f}),"
                 f"(in_h-in_h/zoom)*{fy:.3f},{yexpr})")
    return (f"zoompan=z='{zexpr}':x='{xexpr}':y='{yexpr}'"
            f":d=1:s={cw}x{ch}:fps={fps:g}")


HOOK_ZOOM_SECONDS = 3.0


def ensure_hook_zoom(plan, fx, duration):
    """Guarantee visual movement on frame 1 when the Cold Open engine is on.

    A static opening frame is a retention killer, so if the planner did not
    already cover the first few seconds this injects ONE zoom window starting
    at exactly t=0.0. Real clippers do this by hand as a 10-15% whip-zoom.

    The trigger uses cold_open_engine() — the single source of truth that
    treats strict_hook and cold_open as ONE concept (the UI asks once and
    sets both flags, but hand-edited presets or saved state may carry only
    one of them; cold_open_engine() checks both). Deliberately a no-op
    unless the engine is on AND fx_mode=='zoom', so every existing render
    produces byte-identical filter graphs."""
    if not cold_open_engine(fx) or fx.get("fx_mode") != "zoom":
        return plan
    plan = dict(plan or {})
    zooms = list(plan.get("zooms") or [])
    # Only inject when nothing already starts inside the hook window.
    if any(float(z.get("start", 0.0)) < HOOK_ZOOM_SECONDS for z in zooms):
        return plan
    # A clip shorter than the hook window still gets motion; 1.2s is the
    # shortest window the zoom branches render cleanly.
    end = min(HOOK_ZOOM_SECONDS, max(1.2, float(duration or 0.0)))
    zooms.insert(0, {"start": 0.0, "end": round(end, 2), "target": "center"})
    plan["zooms"] = zooms
    print("    ⚡ Cold Open: forcing an opening zoom at 0.0s "
          "(frame-1 visual momentum).")
    return plan


def plan_editor_fx(transcript_text, duration, fx, layout, text_model):
    """TRANSCRIPT-ONLY fallback planner (used when screenshots are unavailable or
    vision planning fails). Decides WHEN to show the facecam panel / WHEN+WHERE
    to punch-zoom, strictly from the timestamped transcript."""
    fx_mode = fx.get("fx_mode", "none")
    empty = {"cam_windows": [], "zooms": []}
    if fx_mode in ("none", "split_full"):
        return empty
    if duration < 3 or not transcript_text.strip():
        # Nothing to plan from, but the Cold Open engine still needs frame-1 motion.
        return ensure_hook_zoom(empty, fx, duration)

    if fx_mode == "split_dynamic":
        key = "cam_windows"
        sys_prompt = ("You are a professional streamer-clip editor. Given a timestamped "
                      "transcript, pick the moments where the speaker REACTS, emotes, "
                      "laughs, or addresses the camera — the facecam deserves a big panel "
                      "there. Return ONLY raw JSON:\n"
                      '{"cam_windows": [{"start": 3.0, "end": 7.5}]}'
                      + JSON_CONTRACT)
        user_prompt = (f"Clip length: {duration:.1f}s. Pick 1-6 windows of 1.5-6s each, "
                       "non-overlapping, inside the clip.\n"
                       f"TRANSCRIPT:\n{transcript_text[:8000]}")
    else:  # zoom
        key = "zooms"
        targets = ["center", "left", "right", "top", "bottom"]
        if (layout or {}).get("has_facecam"):
            targets.append("facecam")
        sys_prompt = ("You are a professional streamer-clip editor. Given a timestamped "
                      "transcript, choose punch-in zoom moments that FOLLOW what is being "
                      "said: zoom when the speaker references something on screen ('look "
                      "at this', numbers, reveals, item names, map areas) or hits an "
                      "emphasized line. Return ONLY raw JSON:\n"
                      '{"zooms": [{"start": 4.0, "end": 6.5, "target": "center"}]}'
                      + JSON_CONTRACT)
        user_prompt = (f"Clip length: {duration:.1f}s. Allowed targets: "
                       f"{', '.join(targets)}. Pick 1-8 zooms, each 1.2-5s, non-overlapping, "
                       "inside the clip. Choose the target that matches what the words "
                       "point at.\n"
                       f"ON-SCREEN REGIONS: {(layout or {}).get('roi_hints') or 'unknown'}\n"
                       f"TRANSCRIPT:\n{transcript_text[:8000]}")
    try:
        raw = nano_gpt_chat([{"role": "system", "content": sys_prompt},
                             {"role": "user", "content": user_prompt}],
                            text_model, temperature=0.3, timeout=90)
        parsed = extract_json(raw, "object")
        data = parsed if isinstance(parsed, dict) else {}
    except (RuntimeError, TypeError, ValueError, AttributeError, KeyError) as e:
        print(f"    ⚠️ FX planning failed ({e}); rendering without editor FX windows.")
        return ensure_hook_zoom(empty, fx, duration)

    entries = data.get(key, [])
    if not isinstance(entries, list):
        entries = []
    out = []
    for w in entries[:10]:
        if not isinstance(w, dict):
            continue
        try:
            s, e = float(w.get("start", 0)), float(w.get("end", 0))
        except (TypeError, ValueError):
            continue
        s = min(max(0.0, s), duration)
        e = min(max(s + 1.2, e), duration)
        item = {"start": round(s, 2), "end": round(e, 2)}
        if key == "zooms":
            t = str(w.get("target", "center")).lower()
            if t == "facecam" and not (layout or {}).get("has_facecam"):
                t = "center"
            item["target"] = t if t in ("center", "left", "right", "top", "bottom",
                                        "facecam") else "center"
        if any(not (item["end"] <= p["start"] or item["start"] >= p["end"]) for p in out):
            continue  # drop overlaps
        out.append(item)
    result = ({"cam_windows": out, "zooms": []} if key == "cam_windows"
              else {"cam_windows": [], "zooms": out})
    return ensure_hook_zoom(result, fx, duration)


def want_vision_plan(design, fx_mode):
    """Gate for screenshot-based FX planning.

    FIX: `prompt_editor_fx()` asks 'Plan zooms using the timecoded screenshots?'
    and stores the answer as design['zoom_vision'], but NOTHING ever read it —
    all three call sites gated on the fx_mode alone. Choosing "No" (to save API
    calls / stay transcript-only) still burned a vision request per clip.
    split_dynamic always uses vision (there is no other signal for "is the
    facecam reacting"); zoom now honours the user's answer."""
    if fx_mode == "split_dynamic":
        return True
    if fx_mode == "zoom":
        return bool(design.get("zoom_vision", True))
    return False


def vision_fx_plan(fx_mode, clip_start, clip_end, frames_dir, manifest, text_model,
                   transcript_lines="", extra_context="", layout=None):
    """PRIMARY FX planner: sends the AI up to 8 TIMECODED screenshots from inside
    the clip window (each labeled with its exact timestamp) plus the timestamped
    transcript, and asks for absolute-time cam_windows / zooms. Zooms may carry
    'point' [x, y] fractions so the punch-in lands on the exact thing being
    discussed. Returns clip-LOCAL times, or None on failure (caller falls back
    to the transcript-only planner)."""
    if fx_mode not in ("split_dynamic", "zoom"):
        return {"cam_windows": [], "zooms": []}
    picks = select_frames_in_window(manifest, clip_start, clip_end, max_frames=8)
    if not picks:
        return None
    span = clip_end - clip_start
    layout = layout or {}

    if fx_mode == "split_dynamic":
        sys_prompt = ("You are a professional streamer-clip editor looking at TIMECODED "
                      "screenshots of a video plus its timestamped transcript. Decide the "
                      "moments when the speaker is visible reacting/emoting/laughing or "
                      "addressing the camera, where a facecam panel deserves screen space. "
                      "Timestamps in the frames and transcript are ABSOLUTE video seconds. "
                      "Return ONLY raw JSON:\n"
                      '{"cam_windows": [{"start": 3.0, "end": 7.5}]}')
        user_text = (f"Clip window: {clip_start:.1f}s to {clip_end:.1f}s "
                     f"(length {span:.1f}s). Pick 1-6 non-overlapping windows of 1.5-6s "
                     "each, fully inside the clip window. Use the frame timecodes to see "
                     "when the speaker is on camera.\n")
    else:
        sys_prompt = ("You are a professional streamer-clip editor looking at TIMECODED "
                      "screenshots of a video plus its timestamped transcript. Choose "
                      "punch-in zoom moments that FOLLOW what is being said and what is "
                      "happening on screen: zoom when the words reference something "
                      "visible (the facecam, UI, numbers, items, map areas) or when "
                      "something notable appears in the frames. Timestamps in the frames "
                      "and transcript are ABSOLUTE video seconds. Return ONLY raw JSON:\n"
                      '{"zooms": [{"start": 4.0, "end": 6.5, '
                      '"point": [0.62, 0.18], "reason": "dashboard graph"}]}\n'
                      '"point" is [x, y] as fractions (0.0-1.0) of the frame width/height '
                      "marking the exact thing to zoom toward. If unsure of a precise "
                      "spot, use the center [0.5, 0.5].")
        user_text = (f"Clip window: {clip_start:.1f}s to {clip_end:.1f}s "
                     f"(length {span:.1f}s). Pick 1-8 non-overlapping zooms of 1.2-5s "
                     "each, fully inside the clip window. Match each zoom to what the "
                     "timecoded frames and transcript show at that moment.\n")

    if layout.get("roi_hints"):
        user_text += f"KNOWN ON-SCREEN REGIONS: {layout['roi_hints']}\n"
    if transcript_lines:
        user_text += f"\nTRANSCRIPT (absolute times):\n{transcript_lines[:6000]}\n"
    if extra_context:
        user_text += f"\nADDITIONAL AUDIO CONTEXT:\n{extra_context[:1500]}\n"
    user_text += "\nTIMECODED SCREENSHOTS (oldest first):"

    content = [{"type": "text", "text": user_text}]
    for ts, fn in picks:
        try:
            with open(os.path.join(frames_dir, fn), "rb") as im:
                b64 = base64.b64encode(im.read()).decode("utf-8")
        except OSError:
            continue
        content.append({"type": "text", "text": f"FRAME at t={ts:.1f}s:"})
        content.append({"type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})

    try:
        raw = nano_gpt_chat([{"role": "system", "content": sys_prompt},
                             {"role": "user", "content": content}],
                            text_model, temperature=0.3, timeout=120)
        parsed = extract_json(raw, "object")
        if not isinstance(parsed, dict):
            print("    ⚠️ Vision FX planning returned no usable JSON; "
                  "falling back to transcript-only.")
            return None
        data = parsed
    except (RuntimeError, TypeError, ValueError, AttributeError, KeyError) as e:
        print(f"    ⚠️ Vision FX planning failed ({e}); falling back to transcript-only.")
        return None

    def clamp_local(s, e):
        s = min(max(clip_start, s), clip_end)
        e = min(max(s + 1.2, e), clip_end)
        return round(s - clip_start, 2), round(e - clip_start, 2)

    out_cam, out_zoom = [], []
    if fx_mode == "split_dynamic":
        raw_windows = data.get("cam_windows", [])
        if not isinstance(raw_windows, list):
            raw_windows = []
        for w in raw_windows[:10]:
            if not isinstance(w, dict):
                continue
            # Rule 4: coerce defensively — a null, a quoted number or a NaN
            # must never reach the filtergraph.
            s, e = as_float(w.get("start"), 0.0), as_float(w.get("end"), 0.0)
            if s is None or e is None:
                continue
            ls, le = clamp_local(s, e)
            if any(not (le <= p["start"] or ls >= p["end"]) for p in out_cam):
                continue
            out_cam.append({"start": ls, "end": le})
        return {"cam_windows": out_cam, "zooms": []}

    raw_zooms = data.get("zooms", [])
    if not isinstance(raw_zooms, list):
        raw_zooms = []
    for z in raw_zooms[:10]:
        if not isinstance(z, dict):
            continue
        s, e = as_float(z.get("start"), 0.0), as_float(z.get("end"), 0.0)
        if s is None or e is None:
            continue
        ls, le = clamp_local(s, e)
        item = {"start": ls, "end": le}
        pt = z.get("point")
        if isinstance(pt, (list, tuple)) and len(pt) == 2:
            px, py = as_float(pt[0], lo=0.0, hi=1.0), as_float(pt[1], lo=0.0, hi=1.0)
            if px is not None and py is not None:
                item["point"] = [px, py]
        t = str(z.get("target", "")).lower()
        if t == "facecam" and not layout.get("has_facecam"):
            t = "center"
        if t in ("center", "left", "right", "top", "bottom", "facecam"):
            item["target"] = t
        if "point" not in item and "target" not in item:
            item["target"] = "center"
        if any(not (le <= p["start"] or ls >= p["end"]) for p in out_zoom):
            continue
        out_zoom.append(item)
    return {"cam_windows": [], "zooms": out_zoom}


def refine_zoom_points_with_vision(zooms, clip_start, frames_dir, manifest, words, layout):
    """Optional assist pass: for each planned zoom, open the timecoded frame nearest
    that moment (via the manifest) and ask vision for the precise [x, y] point to
    aim at — so the punch-in follows exactly what's on screen at that timestamp."""
    frames = (manifest or {}).get("frames", {})
    if not frames:
        return zooms
    for z in zooms:
        abs_ts = clip_start + z["start"]
        fn = min(frames, key=lambda f: abs(frames[f] - abs_ts))  # nearest timecode
        path = os.path.join(frames_dir, fn)
        hint = " ".join(w["word"] for w in words
                        if w["start"] < z["end"] and w["end"] > z["start"])[:200]
        try:
            with open(path, "rb") as im:
                b64 = base64.b64encode(im.read()).decode("utf-8")
            content = [
                {"type": "text", "text": (
                    "This is a TIMECODED screenshot at t="
                    f"{frames[fn]:.1f}s of the video. The clip editor will punch-zoom "
                    "here to emphasize the thing the speaker is talking about. Give the "
                    "exact spot to zoom toward. Reply ONLY raw JSON: "
                    '{"point": [0.62, 0.18]} where point is [x, y] fractions '
                    "(0.0-1.0) of the frame.\n"
                    f"Spoken context: {hint}")},
                {"type": "image_url",
                 "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            ]
            resp = nano_gpt_chat([{"role": "user", "content": content}],
                                 VISION_MODEL, temperature=0.1, timeout=60, max_tokens=40)
            parsed = extract_json(resp, "object")
            data = parsed if isinstance(parsed, dict) else {}
            pt = data.get("point")
            if isinstance(pt, (list, tuple)) and len(pt) == 2:
                try:
                    px, py = float(pt[0]), float(pt[1])
                except (TypeError, ValueError):
                    px = py = None
                if px is not None and py is not None \
                        and math.isfinite(px) and math.isfinite(py):
                    z["point"] = [min(max(px, 0.0), 1.0),
                                  min(max(py, 0.0), 1.0)]
        except (RuntimeError, OSError, TypeError, ValueError, KeyError, AttributeError):
            continue
    return zooms


def build_viral_audio_chain(design, total):
    """Viral-renderer audio filtergraph (L-Cut adelay / broadcast mastering bed
    / NEO music bed with ducking / timed SFX + meme cues).
    Returns (chains, out_label, extra_inputs); empty chains → use the legacy -vf
    path (nothing audio-processing is enabled)."""
    chains, src, extra = _build_base_audio_chain(design, total)
    return _add_sfx_cues(design, chains, src, extra, total)


def _add_sfx_cues(design, chains, voice_lbl, extra, total, first_input_idx=1):
    """Mix timed SFX / meme sounds over the finished voice chain.

    Each cue is a real input file, trimmed to its own length, delayed to its
    timestamp, and amix'd in one pass. When there are no cues the inputs and
    chains are returned UNCHANGED, so a run without SFX produces byte-identical
    ffmpeg arguments to before this feature existed.
    first_input_idx is the ffmpeg input index where the extra_inputs list
    starts (1 in viral mode; the campaign renderer passes its own offset)."""
    cues = neo(design, "sfx_cues") or []
    if not cues:
        return chains, voice_lbl, extra

    chains = list(chains)
    extra = list(extra)
    labels = []
    for idx, cue in enumerate(cues):
        if not isinstance(cue, dict):
            continue
        path = cue.get("path")
        if not path or not os.path.exists(path):
            continue
        at = as_float(cue.get("at", 0.0), 0.0, lo=0.0)
        if at is None:
            at = 0.0
        # Belt-and-braces: enforce the user's ceiling here too, so a cue that
        # arrives from resume state or a stale manifest can never exceed it.
        _ceil = float(neo(design, "_sfx_ceiling") or 0.70)
        raw_vol = cue.get("volume")
        try:
            vol = 0.85 if raw_vol is None else float(raw_vol)
        except (TypeError, ValueError):
            vol = 0.85
        if vol != vol:                      # NaN -> default
            vol = 0.85
        vol = min(max(0.0, vol), _ceil)
        # count INPUTS, never list elements
        inp = first_input_idx + extra.count("-i")
        extra += ["-i", path]
        lbl = f"sfx{idx}"
        # atrim keeps a long sound from running past the clip; adelay shifts it.
        chains.append(f"[{inp}:a]atrim=0:{max(0.02, total - at):.2f},"
                      f"asetpts=PTS-STARTPTS,volume={vol:.3f},"
                      f"adelay={int(at * 1000)}:all=1[{lbl}]")
        labels.append(f"[{lbl}]")

    if not labels:
        return chains, voice_lbl, extra     # every cue was missing on disk

    # A None label means the base chain had nothing to do (no L-Cut, no
    # mastering, no music), so the source audio is still the raw input.
    voice = (voice_lbl or "[0:a]").strip("[]")
    # The voice stream is consumed once by amix, so pass all inputs together.
    chains.append(f"[{voice}]{''.join(labels)}amix=inputs={len(labels) + 1}:"
                  f"duration=first:dropout_transition=0:normalize=0[aout_sfx]")
    return chains, "[aout_sfx]", extra


def _build_base_audio_chain(design, total):
    """The pre-existing L-Cut / mastering / music chain, unchanged except that
    the music bed is now layered on whenever a music file exists — including
    L-Cut-only runs (previously music was dropped there).

    Split out purely so the SFX layer can wrap it without touching any of its
    early-return paths."""
    chains, src, extra = [], "[0:a]", []
    if design.get("audio_edit") == "lcut":
        chains.append(f"{src}adelay={int(JCUT_LAG * 1000)}:all=1[va]")
        src = "[va]"
    if design.get("audio_mastering") == "broadcast":
        chains.append(f"[1:a]volume={BED_VOLUME}[bed]")
        chains.append(f"{src}[bed]amix=inputs=2:duration=first:dropout_transition=0[amix]")
        chains.append(f"[amix]{MASTER_CHAIN}[aout]")
        extra = ["-f", "lavfi", "-t", f"{total:.2f}", "-i", NOISE_SRC]
        src = "[aout]"          # the mastering chain renamed the stream

    # Music is mixed on top of the voice (L-Cut, mastered, or raw) when
    # requested. Input index is derived from the already-collected extra inputs.
    mpath = neo(design, "music_path")
    if mpath and os.path.exists(mpath):
        chains, src, extra = _add_music_bed(design, chains, src, extra, total)
        return chains, src, extra
    if chains:
        return chains, src, extra
    # No L-Cut / no mastering / no music: the legacy path uses -vf (classic
    # runs stay untouched).
    return [], None, []


def _add_music_bed(design, chains, voice_lbl, extra, total):
    """Mix a looping music bed under the voice, optionally side-chain ducked so
    the music dips whenever the narrator speaks. Input index is computed from
    the already-collected extra inputs (never hardcoded)."""
    mpath = neo(design, "music_path")
    if not mpath or not os.path.exists(mpath):
        return chains, voice_lbl, extra
    # Count INPUTS, not arguments: the noise bed alone contributes 6 list
    # elements but only one "-i". Counting args produced [7:a] and broke the
    # graph when a room-tone bed was also enabled.
    music_idx = 1 + extra.count("-i")
    vol = float(neo(design, "music_volume") or 0.12)
    chains = list(chains)
    voice = voice_lbl.strip("[]")
    chains.append(f"[{music_idx}:a]atrim=0:{total:.2f},asetpts=PTS-STARTPTS,"
                  f"volume={vol:.3f},afade=t=in:st=0:d=0.6,"
                  f"afade=t=out:st={max(0.0, total - 1.0):.2f}:d=1.0[mus]")
    if neo(design, "music_duck"):
        # A stream label can only be consumed once — split the voice into the
        # sidechain key and the mix input.
        chains.append(f"[{voice}]asplit=2[vneo][vsc]")
        chains.append(f"[mus][vsc]sidechaincompress="
                      f"threshold=0.05:ratio=8:attack=15:release=350[ducked]")
        chains.append(f"[vneo][ducked]amix=inputs=2:duration=first:"
                      f"dropout_transition=0[aout_neo]")
    else:
        chains.append(f"[{voice}][mus]amix=inputs=2:duration=first:"
                      f"dropout_transition=0[aout_neo]")
    extra = list(extra) + ["-stream_loop", "-1", "-i", mpath]
    return chains, "[aout_neo]", extra


def compose_viral_vf(crop_mode, ass_name, grade, fx, layout, plan, fps=30.0):
    """Builds the Viral-mode -vf graph including editor FX, then the ASS burn-in.
    ZOOM FIX retained: the hard-zoom branch crops the LAYOUTED canvas (which
    already has the output aspect ratio) instead of the raw source.
    Premium additions: smooth whip-zoom branch, split divider line, letterbox
    mattes, J-Cut tpad — all read from the fx (design) dict."""
    mode = fx.get("fx_mode", "none")
    landscape = crop_mode == "5"
    blur = fx.get("blur_method", "classic")
    sharpen = fx.get("sharpen", False)
    face_crop = fx.get("_face_crop") if crop_mode == "1" else None
    if mode == "none":
        pre = _pre_ass_chain(fx, landscape)
        return build_vf_filter(crop_mode, ass_name, grade, True, blur, sharpen, pre,
                               face_crop=face_crop)
    base = build_vf_filter(crop_mode, ass_name, grade, False, blur, sharpen,
                           face_crop=face_crop)

    if mode in ("split_full", "split_dynamic"):
        chains = split_screen_chains(layout, landscape, grade, resolve_cam_frac(fx, layout))
        if not chains:
            print("    ⚠️ No facecam region — split screen skipped for this render.")
            return build_vf_filter(crop_mode, ass_name, grade, True, blur, sharpen,
                                   _pre_ass_chain(fx, landscape), face_crop=face_crop)
        main, cam, ov, seam = chains
        windows = (plan or {}).get("cam_windows", [])
        if mode == "split_full" or not windows:
            if mode == "split_dynamic" and not windows:
                print("    ⚠️ No facecam windows planned — using full-time split screen.")
            divider = _divider_drawbox(fx, landscape, seam)
            tail = f"[splitbase][camv]{ov}" + (f",{divider}" if divider else "") + "[fxv];"
            graph = f"split=2[sm][sc];[sm]{main}[splitbase];[sc]{cam}[camv];" + tail
            pre = _pre_ass_chain(fx, landscape)
            return graph + f"[fxv]{(pre + ',') if pre else ''}ass={ass_name}"
        win_expr = _enable_expr(windows)
        divider = _divider_drawbox(fx, landscape, seam, win_expr)
        pre = _pre_ass_chain(fx, landscape, f"lt({win_expr},1)")
        out_lbl = "fxd" if divider else "fxv"
        graph = (f"split=3[fa][fb][fc];[fa]{base}[fullv];"
                 f"[fb]{main}[splitbase];[fc]{cam}[camv];"
                 f"[splitbase][camv]{ov}[splitv];"
                 f"[fullv][splitv]overlay=0:0:enable='{win_expr}'[{out_lbl}];")
        if divider:
            graph += f"[fxd]{divider}[fxv];"
        return graph + f"[fxv]{(pre + ',') if pre else ''}ass={ass_name}"

    if mode == "zoom":
        zooms = (plan or {}).get("zooms", [])
        if not zooms:
            print("    ⚠️ No zoom moments planned — rendering without zooms.")
            return build_vf_filter(crop_mode, ass_name, grade, True, blur, sharpen,
                                   _pre_ass_chain(fx, landscape), face_crop=face_crop)
        cw, ch = (1920, 1080) if landscape else (1080, 1920)
        lvl = float(fx.get("zoom_level", 1.35))
        pre = _pre_ass_chain(fx, landscape)
        pre_seg = (pre + ",") if pre else ""
        # SMOOTH WHIP ZOOM IS CURRENTLY BROKEN.
        # The zoompan-based branch renders without error but the punch-in never
        # becomes visible inside the planned zoom moments (measured on
        # /tmp/fx/clip20.mp4: identical in detail to an unzoomed render at
        # t=3.5s while HARD is clearly magnified), so the user silently gets a
        # clip with no zooms at all. Rather than ship that, fall back to the
        # HARD path -- which is fully verified -- and say so out loud.
        # Remove this fallback once the zoompan branch is fixed and re-tested.
        if fx.get("zoom_style") == "smooth":
            print("    ⚠️ Smooth zoom is currently NOT WORKING — using HARD punch-in "
                  "instead so the zoom actually shows. (Nothing is broken; you just "
                  "get hard zooms rather than eased ones.)")
        x_expr, y_expr = _zoom_xy_exprs(zooms, _cam_box(layout))
        graph = (f"{base}[basev];"
                 f"[basev]split=2[bza][bzb];"
                 f"[bzb]crop=w='iw/{lvl:g}':h='ih/{lvl:g}':x='{x_expr}':y='{y_expr}',"
                 f"scale={cw}:{ch},setsar=1[zoomv];"
                 f"[bza][zoomv]overlay=0:0:enable='{_enable_expr(zooms)}'[fxv];")
        return graph + f"[fxv]{pre_seg}ass={ass_name}"

    return build_vf_filter(crop_mode, ass_name, grade, True, blur, sharpen,
                          _pre_ass_chain(fx, landscape))


def build_overlay_chains(overlays, design, first_idx, total, landscape=False):
    """Timed B-roll / overlay chains for the VIRAL renderer.

    Ported from the campaign renderer's proven overlay node, minus its
    single-renderer assumptions. Returns (chains, input_args) where chains
    consume `[vbase]` and produce `[vout]`.

    Ordering matters and is deliberate: this runs BEFORE the ASS burn, so the
    subtitles are drawn last and are therefore never blurred or covered by an
    asset. That is the whole reason the blur is safe.

    Each overlay dict may carry:
      filename, start, end, blur (bool), transition ("flat"/"smooth"),
      direction ("left"/"right"/"top"/"bottom")
    """
    assets_dir = design.get("_asset_dir") or ""
    scale_w = int(design.get("asset_scale", 600) or 600)
    behaviors = design.get("_asset_behavior", {}) or {}
    W, H = (1920, 1080) if landscape else (1080, 1920)

    input_args, chains, labels = [], [], []
    added = 0
    for i, a in enumerate(overlays):
        path = a.get("path") or os.path.join(assets_dir, a.get("filename", ""))
        if not path or not os.path.exists(path):
            print(f"    ⚠️ Asset missing, skipping: {a.get('filename')}")
            continue
        try:
            st = max(0.0, float(a.get("start", 0.0)))
            en = min(float(a.get("end", total)), max(total, 0.0))
        except (TypeError, ValueError):
            continue
        if en - st < 0.4:
            continue

        is_img = path.lower().endswith((".png", ".jpg", ".jpeg"))
        is_gif = path.lower().endswith(".gif")
        ad = None if is_img else get_video_duration(path)
        behavior = behaviors.get(a.get("filename"))
        if behavior == "cut" and ad is not None:
            en = min(en, st + max(0.5, ad))
        dur = max(0.4, en - st)

        if is_img:
            input_args += ["-loop", "1", "-t", f"{total:.2f}", "-i", path]
        else:
            entry = []
            if is_gif:
                entry += ["-ignore_loop", "0"]
            if behavior == "loop":
                entry += ["-stream_loop", "-1"]
            entry += ["-i", path]
            input_args += entry

        idx = first_idx + added
        added += 1
        lbl = f"ov{added}"

        smooth = str(a.get("transition", "flat")).lower() == "smooth"
        fade_in = f"fade=t=in:st=0:d=0.3:alpha=1,"
        fade_out = f"fade=t=out:st={max(0.0, dur - 0.3):.2f}:d=0.3:alpha=1,"
        # Chain runs on the asset's OWN timeline (reset to 0), so the fade
        # offsets above are relative to the overlay, not the clip.
        pre = f"[{idx}:v]setpts=PTS-STARTPTS,scale={scale_w}:-2,format=rgba,"
        if is_img:
            pre += f"loop=loop=-1:size=1:start=0,trim=duration={dur:.2f},"
        else:
            pad_s = max(0.0, dur - (ad if ad is not None else dur))
            if behavior == "freeze" and pad_s > 0.05:
                pre += f"tpad=stop_mode=clone:stop_duration={pad_s:.2f},"
            elif not is_gif:
                pre += f"trim=duration={dur:.2f},"
        body = (fade_in + fade_out) if smooth else ""
        chains.append(f"{pre}{body}setpts=PTS-STARTPTS+{st:.2f}/TB[{lbl}];")

        if smooth:
            d = str(a.get("direction", "center")).lower()
            u = f"clip((t-{st:.2f})/0.35,0,1)"
            cx, cy = "(W-w)/2", "(H-h)/2"
            if d == "right":
                xe, ye = f"{cx}+(W+10-{cx})*pow(1-{u},3)", cy
            elif d == "left":
                xe, ye = f"{cx}+(-w-10-{cx})*pow(1-{u},3)", cy
            elif d == "top":
                xe, ye = cx, f"{cy}+(-h-10-{cy})*pow(1-{u},3)"
            elif d == "bottom":
                xe, ye = cx, f"{cy}+(H+10-{cy})*pow(1-{u},3)"
            else:
                xe, ye = cx, cy
            pos = f"x='{xe}':y='{ye}'"
        else:
            pos = "x=(W-w)/2:y=(H-h)/2"
        labels.append((lbl, pos, st, en, bool(a.get("blur"))))

    if not labels:
        return [], input_args

    # Blur windows: one blurred copy of the base, enabled only where an overlay
    # marked blur=True is on screen. Captions are burned AFTER this, so they stay
    # crisp on top of the blurred frame.
    blur_windows = [(st, en) for (_l, _p, st, en, bl) in labels if bl]
    head = "vbase"
    if blur_windows:
        gate = "+".join(f"between(t,{st:.2f},{en:.2f})" for st, en in blur_windows)
        chains.append(f"[{head}]split=2[ovsharp][ovblur];")
        chains.append(f"[ovblur]{_bg_blur_chain(False, landscape, 'optimized')}[obl];")
        chains.append(f"[ovsharp][obl]overlay=0:0:enable='{gate}'[ovbg];")
        head = "ovbg"

    for k, (lbl, pos, st, en, _bl) in enumerate(labels):
        out = f"vov{k}"
        chains.append(f"[{head}][{lbl}]overlay={pos}:"
                      f"enable='between(t,{st:.2f},{en:.2f})'[{out}];")
        head = out
    # Hand off to the caller as [vov], NOT [vout]: the ASS pass still has to run
    # and it produces the real [vout]. Naming it [vout] here created two
    # producers for one label and ffmpeg refused the graph outright.
    chains.append(f"[{head}]null[vov];")
    return chains, input_args


def compose_viral_vf_with_overlays(crop_mode, ass_name, grade, fx, layout, plan,
                                   overlays, fps=30.0, total=0.0, first_idx=1):
    """compose_viral_vf() plus a B-roll/overlay stage, with the ASS burn LAST.

    The base graph comes from the untouched, heavily-tested compose_viral_vf(),
    then gets re-labelled: whatever it produced becomes [vbase], the overlays
    run on top of that, and finally the subtitles burn in. Because the ASS pass
    is genuinely last, captions can never be blurred or covered by an asset.

    Returns (graph, input_args). When there is nothing to overlay, the base
    string is returned VERBATIM so the no-overlay behaviour stays byte-identical.
    """
    landscape = crop_mode == "5"
    base = compose_viral_vf(crop_mode, ass_name, grade, fx, layout, plan, fps)

    clean = [o for o in (overlays or [])
             if o.get("path") or o.get("filename")]
    if not clean:
        return base, []

    marker = f"ass={ass_name}"
    if marker not in base:
        return base, []            # unexpected shape: never risk breaking it
    head, _sep, _tail = base.partition(marker)
    stripped = head.rstrip().rstrip(",")

    # Re-export whatever the base built as [vbase].
    if stripped.endswith("]") and stripped.rfind("[") > stripped.rfind(";"):
        open_idx = stripped.rfind("[")
        label = stripped[open_idx + 1:-1]
        video_graph = f"{stripped[:open_idx]}[{label}]null[vbase];"
    elif stripped.startswith("[0:v]"):
        video_graph = f"{stripped}[vbase];"
    else:
        video_graph = f"[0:v]{stripped}[vbase];"

    chains, input_args = build_overlay_chains(clean, fx, first_idx, total, landscape)
    if not chains:
        return base, []            # every asset was missing on disk
    graph = video_graph + "".join(chains) + f"[vov]ass={ass_name}[vout]"
    return graph, input_args


def _vf_onto_label(vf_filter, label):
    """Attach a composed -vf filter string to a different input label (A7).

    FX graphs reference the source as '[0:v]' possibly MANY times in one
    multi-stage string (e.g. 'split=3...;[0:v]...[0:v]...'). Every one of them
    must point at the dead-air-trimmed label, and a bare chain that starts
    without a label needs one prepended."""
    out = vf_filter.replace("[0:v]", f"[{label}]") if "[0:v]" in vf_filter \
        else f"[{label}]{vf_filter}"
    # compose_viral_vf returns a -vf style chain that ends WITHOUT an output
    # label (ffmpeg implies one for -vf). Inside -filter_complex we must name
    # the result so '-map [vout]' resolves.
    if not out.rstrip().endswith("[vout]"):
        out = out.rstrip() + "[vout]"
    return out


def build_whop_audio_chain(design, audio_path, bed_idx, total, music_idx=None):
    """Campaign-mode audio filtergraph (L-Cut adelay / broadcast mastering + bed
    / NEO music bed with ducking).
    Returns (chains, out_label); empty chains → legacy stream mapping."""
    chains, src = [], ("[1:a]" if audio_path else "[0:a]")
    if design.get("audio_edit") == "lcut":
        chains.append(f"{src}adelay={int(JCUT_LAG * 1000)}:all=1[va]")
        src = "[va]"
    if design.get("audio_mastering") == "broadcast":
        chains.append(f"[{bed_idx}:a]volume={BED_VOLUME}[bed]")
        chains.append(f"{src}[bed]amix=inputs=2:duration=first:dropout_transition=0[amix]")
        chains.append(f"[amix]{MASTER_CHAIN}[aout]")
        src = "[aout]"
    if music_idx is not None:
        vol = float(neo(design, "music_volume") or 0.12)
        voice = src.strip("[]")
        chains.append(f"[{music_idx}:a]atrim=0:{total:.2f},asetpts=PTS-STARTPTS,"
                      f"volume={vol:.3f},afade=t=in:st=0:d=0.6,"
                      f"afade=t=out:st={max(0.0, total - 1.0):.2f}:d=1.0[mus]")
        if neo(design, "music_duck"):
            # Split the voice: one branch keys the compressor, one stays audible.
            chains.append(f"[{voice}]asplit=2[vneo][vsc]")
            chains.append(f"[mus][vsc]sidechaincompress="
                          f"threshold=0.05:ratio=8:attack=15:release=350[ducked]")
            chains.append(f"[vneo][ducked]amix=inputs=2:duration=first:"
                          f"dropout_transition=0[aout_neo]")
        else:
            chains.append(f"[{voice}][mus]amix=inputs=2:duration=first:"
                          f"dropout_transition=0[aout_neo]")
        src = "[aout_neo]"
    return chains, src


# ---- Video finishing filters (LUT + grain), inserted before the subtitle burn ----
def _neo_video_finish(design):
    """LUT + grain filters. Returns '' when both are off (zero graph change)."""
    parts = []
    lut = neo(design, "lut_path")
    if lut and os.path.exists(lut):
        safe = lut.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
        parts.append(f"lut3d=file='{safe}'")
    grain = int(neo(design, "film_grain") or 0)
    if grain > 0:
        parts.append(f"noise=alls={grain}:allf=t+u")
    return ",".join(parts)


# ---- SRT sidecar ----
def _format_srt_time(seconds):
    seconds = max(0.0, float(seconds))
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


# ---- C5: SRT that matches the audio EXACTLY ----
def write_srt_from_words(srt_path, clip_words, base_duration=None,
                         max_chars_per_line=42, max_words=7):
    """Write a .srt from the SAME re-timed word list that drives the burned-in
    captions, so the sidecar and the audio always agree.

    C5 rules:
      - times come from the words (never estimated or interpolated)
      - monotonic, non-zero-length cues
      - a cue never extends past the clip, and never overlaps the next cue
      - text is word-for-word what was spoken (no AI rewriting here)
    Returns the number of cues written (0 on failure)."""
    if not clip_words:
        return 0
    limit = base_duration if base_duration else (clip_words[-1]["end"] + 0.001)
    groups, cur = [], []
    for w in clip_words:
        if cur:
            gap = w["start"] - cur[-1]["end"]
            too_long = len(" ".join(x["word"] for x in cur)) >= max_chars_per_line
            if gap > 0.7 or len(cur) >= max_words or too_long or \
                    cur[-1]["word"].strip().endswith((".", "!", "?")):
                groups.append(cur)
                cur = [w]
                continue
        cur.append(w)
    if cur:
        groups.append(cur)

    cues, prev_end = [], 0.0
    for i, g in enumerate(groups):
        start = max(prev_end, max(0.0, float(g[0]["start"])))
        end = max(0.0, float(g[-1]["end"]))
        if end <= start:
            end = start + 0.25
        # Don't run into the next cue.
        if i + 1 < len(groups):
            nxt = max(0.0, float(groups[i + 1][0]["start"]))
            if end > nxt:
                end = max(start + 0.12, nxt)
        if base_duration:
            end = min(end, float(base_duration))
        if end <= start:
            end = start + 0.12
        text = " ".join(w["word"] for w in g).strip()
        if not text:
            continue
        cues.append(f"{len(cues) + 1}\n"
                    f"{_format_srt_time(start)} --> {_format_srt_time(end)}\n"
                    f"{text}\n")
        prev_end = end
    if not cues:
        return 0
    try:
        with open(srt_path, "w", encoding="utf-8") as f:
            f.write("\n".join(cues))
        return len(cues)
    except OSError as e:
        print(f"    ⚠️ Could not write SRT sidecar ({e}).")
        return 0