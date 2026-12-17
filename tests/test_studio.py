import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path: sys.path.insert(0, ROOT)

import contextlib
import io
import json
import tempfile
import unittest
from unittest import mock

import core
import studio

BS = chr(92)
ALL_STYLES = ("TopHook", "WordCaptions", "ParaCaptions", "Watermark")


def _header(styles):
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
    ]
    for s in styles:
        lines.append(
            f"Style: {s},Sans,60,&H00000000,&H00000000,&H00000000,"
            "&H00000000,-1,0,0,0,100,100,0,0,1,2,0,2,20,20,20,1")
    lines += [
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text",
    ]
    return "\n".join(lines)


def _dlg(layer, start, end, style, text):
    return (f"Dialogue: {layer},{start},{end},{style},,0,0,0,,{text}")


def _mk(layer, start, end, style, text):
    return _dlg(layer, studio.format_ass_time(start),
                studio.format_ass_time(end), style, text)


def _fields(ev):
    return ev[len("Dialogue:"):].lstrip().split(",", 9)


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


SAMPLE_WORDS = [
    {"word": "Hello", "start": 0.0, "end": 0.6},
    {"word": "world.", "start": 0.7, "end": 1.2},
]


class AssStyleTests(unittest.TestCase):
    def test_assert_ass_styles_defined(self):
        header = _header(ALL_STYLES)
        events = [
            _dlg(0, "0:00:00.00", "0:00:01.00", "WordCaptions", "HI"),
            _dlg(0, "0:00:00.00", "0:00:01.00", "ParaCaptions", "HI"),
            _dlg(1, "0:00:00.00", "0:00:01.00", "TopHook", "HOOK"),
            _dlg(2, "0:00:00.00", "0:00:01.00", "Watermark", "@neo"),
        ]
        studio._assert_ass_styles_defined(header, events, "ok.ass")

        ghost = [_dlg(0, "0:00:00.00", "0:00:01.00", "GhostStyle", "BOO")]
        with self.assertRaises(ValueError):
            studio._assert_ass_styles_defined(header, ghost, "ghost.ass")

        header_missing = _header(("TopHook", "ParaCaptions", "Watermark"))
        bad = [_dlg(0, "0:00:00.00", "0:00:01.00", "WordCaptions", "HI")]
        with self.assertRaises(ValueError):
            studio._assert_ass_styles_defined(header_missing, bad, "missing.ass")

    def test_build_ass_subtitles_sparse_and_all_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            p_sparse = os.path.join(tmp, "sparse.ass")
            studio.build_ass_subtitles(p_sparse, SAMPLE_WORDS, 3.0, "Hook", {})
            text = _read(p_sparse)
            for name in ALL_STYLES:
                self.assertIn(f"Style: {name},", text)

            for mode in ("1", "2", "3", "4", "5", "6"):
                with self.subTest(caption_mode=mode):
                    p = os.path.join(tmp, f"mode_{mode}.ass")
                    design = {"caption_mode": mode, "wm_text": "@neo"}
                    studio.build_ass_subtitles(p, SAMPLE_WORDS, 3.0, "Hook",
                                               design)
                    text = _read(p)
                    events = [l for l in text.splitlines()
                              if l.startswith("Dialogue:")]
                    layer0 = [e for e in events
                              if e.startswith("Dialogue: 0,")]
                    self.assertTrue(layer0)
                    expected_style = ("ParaCaptions" if mode in ("5", "6")
                                      else "WordCaptions")
                    other_style = ("WordCaptions" if expected_style == "ParaCaptions"
                                   else "ParaCaptions")
                    for ev in layer0:
                        self.assertEqual(_fields(ev)[3], expected_style)
                        self.assertNotEqual(_fields(ev)[3], other_style)
                    self.assertTrue(any(
                        e.startswith("Dialogue: 1,") and "TopHook" in _fields(e)[3]
                        for e in events))
                    self.assertTrue(any(
                        e.startswith("Dialogue: 2,") and "Watermark" in _fields(e)[3]
                        for e in events))
                    studio._assert_ass_styles_defined(text, events, p)

            p_land = os.path.join(tmp, "land1.ass")
            studio.build_ass_subtitles(p_land, SAMPLE_WORDS, 3.0, "Hook",
                                       {"caption_mode": "1"}, landscape=True)
            self.assertIn("PlayResX: 1920", _read(p_land))

    def test_keyword_pop_shifted_with_time_offset(self):
        words = [
            {"word": "secret", "start": 0.0, "end": 0.4},
            {"word": "plan", "start": 0.5, "end": 0.9},
        ]
        kw_tag = BS + "fscx124"
        bord_tag = BS + "bord1}"
        with tempfile.TemporaryDirectory() as tmp:
            for mode in ("5", "6"):
                for offset in (0.0, 0.5):
                    with self.subTest(caption_mode=mode, time_offset=offset):
                        p = os.path.join(tmp, f"kw_{mode}_{offset}.ass")
                        design = {
                            "caption_mode": mode,
                            "keyword_style": "scale",
                            "_keyword_starts": {0.0},
                        }
                        studio.build_ass_subtitles(
                            p, words, 2.0, "", design, time_offset=offset)
                        text = _read(p)
                        layer0 = [l for l in text.splitlines()
                                  if l.startswith("Dialogue: 0,")]
                        self.assertTrue(layer0)
                        kw_lines = [l for l in layer0 if kw_tag in l]
                        self.assertTrue(
                            kw_lines,
                            f"no keyword pop found for mode={mode} "
                            f"offset={offset}")
                        for l in kw_lines:
                            self.assertIn(bord_tag, l)


class CaptionEventTests(unittest.TestCase):
    def test_clamp_caption_overlaps(self):
        events = [
            _mk(1, 0.5, 9.0, "TopHook", "HOOK"),
            _mk(2, 0.5, 9.0, "Watermark", "@neo"),
            _mk(0, 1.0, 3.0, "WordCaptions", "ONE"),
            _mk(0, 2.0, 4.0, "WordCaptions", "TWO"),
            _mk(0, 5.0, 5.0, "WordCaptions", "ZERO"),
            _mk(0, 5.0, 6.0, "WordCaptions", "NEXT"),
        ]
        out = studio._clamp_caption_overlaps(events)
        self.assertIn(events[0], out)
        self.assertIn(events[1], out)
        self.assertEqual(out[0], events[0])
        self.assertEqual(out[1], events[1])

        self.assertFalse(any(_fields(e)[9] == "ZERO" for e in out))
        next_lines = [e for e in out if _fields(e)[9] == "NEXT"]
        self.assertEqual(len(next_lines), 1)
        self.assertEqual(_fields(next_lines[0])[1], "0:00:05.00")
        self.assertEqual(_fields(next_lines[0])[2], "0:00:06.00")
        self.assertEqual(
            sum(1 for e in out if _fields(e)[9] in ("ZERO", "NEXT")), 1)

        one = [e for e in out if _fields(e)[9] == "ONE"][0]
        one_end = studio._ass_time_to_float(_fields(one)[2])
        self.assertAlmostEqual(one_end, 1.999, delta=0.01)
        self.assertLess(one_end, 2.0)

        two = [e for e in out if _fields(e)[9] == "TWO"][0]
        self.assertAlmostEqual(studio._ass_time_to_float(_fields(two)[2]), 4.0)

    def test_dedupe_caption_events(self):
        hello_a = _mk(0, 1.0, 3.0, "WordCaptions", "HELLO")
        hello_dup = _mk(0, 2.0, 4.0, "WordCaptions", "HELLO")
        world = _mk(0, 2.0, 4.0, "WordCaptions", "WORLD")
        hook_a = _mk(1, 0.0, 5.0, "TopHook", "HOOK")
        hook_dup = _mk(1, 0.0, 5.0, "TopHook", "HOOK")
        wm_a = _mk(2, 0.0, 5.0, "Watermark", "@neo")
        wm_dup = _mk(2, 0.0, 5.0, "Watermark", "@neo")
        hello_later = _mk(0, 5.0, 6.0, "WordCaptions", "HELLO")
        comment = "Comment: keep this line"

        events = [hello_a, hello_dup, world, hook_a, hook_dup, wm_a, wm_dup,
                  hello_later, comment]
        out = studio._dedupe_caption_events(events)

        self.assertIn(hello_a, out)
        self.assertNotIn(hello_dup, out)
        self.assertIn(world, out)
        self.assertIn(hook_a, out)
        self.assertIn(hook_dup, out)
        self.assertIn(wm_a, out)
        self.assertIn(wm_dup, out)
        self.assertIn(hello_later, out)
        self.assertIn(comment, out)
        self.assertEqual(len(out), 8)
        hello_lines = [e for e in out if e.startswith("Dialogue:")
                       and _fields(e)[9] == "HELLO"]
        self.assertEqual(len(hello_lines), 2)


class AudioChainTests(unittest.TestCase):
    def test_build_viral_audio_chain_variants(self):
        self.assertEqual(studio.build_viral_audio_chain({}, 10.0),
                         ([], None, []))
        self.assertEqual(
            studio.build_viral_audio_chain(core.apply_neo_defaults({}), 10.0),
            ([], None, []))

        with tempfile.TemporaryDirectory() as tmp:
            music = os.path.join(tmp, "music.mp3")
            with open(music, "wb") as f:
                f.write(b"fake-music")

            # L-cut only + music
            design = core.apply_neo_defaults(
                {"audio_edit": "lcut", "music_path": music})
            chains, label, extra = studio.build_viral_audio_chain(design, 10.0)
            self.assertEqual(label, "[aout_neo]")
            self.assertEqual(extra, ["-stream_loop", "-1", "-i", music])
            self.assertTrue(any(c == "[0:a]adelay=500:all=1[va]"
                                for c in chains))
            self.assertTrue(any("[1:a]atrim=0:10.00" in c for c in chains))
            self.assertTrue(any("volume=0.120" in c for c in chains))
            self.assertFalse(any("[aout]" in c for c in chains))

            # L-cut + broadcast + music
            design = core.apply_neo_defaults(
                {"audio_edit": "lcut", "audio_mastering": "broadcast",
                 "music_path": music})
            chains, label, extra = studio.build_viral_audio_chain(design, 10.0)
            self.assertEqual(label, "[aout_neo]")
            self.assertEqual(extra.count("-i"), 2)
            self.assertIn(core.NOISE_SRC, extra)
            self.assertTrue(any("[1:a]volume=" in c for c in chains))
            self.assertTrue(any("[2:a]atrim=0:10.00" in c for c in chains))
            self.assertTrue(any(core.MASTER_CHAIN in c for c in chains))
            self.assertIn("[aout]asplit=2[vneo][vsc]", chains)

            # Broadcast only (no music)
            design = core.apply_neo_defaults(
                {"audio_mastering": "broadcast"})
            chains, label, extra = studio.build_viral_audio_chain(design, 10.0)
            self.assertEqual(label, "[aout]")
            self.assertEqual(extra.count("-i"), 1)

    def test_add_sfx_cues(self):
        with tempfile.TemporaryDirectory() as tmp:
            sfx = os.path.join(tmp, "boom.wav")
            with open(sfx, "wb") as f:
                f.write(b"fake-sfx")

            design = core.apply_neo_defaults({
                "sfx_cues": [
                    {"path": sfx, "at": 1.0, "volume": 0.0},
                    {"path": sfx, "at": 2.5, "volume": 5.0},
                ]
            })
            chains, label, extra = studio._add_sfx_cues(
                design, [], None, [], 10.0, first_input_idx=5)
            self.assertEqual(extra, ["-i", sfx, "-i", sfx])
            self.assertEqual(label, "[aout_sfx]")
            self.assertEqual(len(chains), 3)
            self.assertTrue(chains[0].startswith("[5:a]atrim=0:9.00,"))
            self.assertIn("volume=0.000", chains[0])
            self.assertIn("adelay=1000:all=1[sfx0]", chains[0])
            self.assertTrue(chains[1].startswith("[6:a]atrim=0:7.50,"))
            self.assertIn("volume=0.700", chains[1])
            self.assertIn("adelay=2500:all=1[sfx1]", chains[1])
            self.assertEqual(
                chains[2],
                "[0:a][sfx0][sfx1]amix=inputs=3:duration=first:"
                "dropout_transition=0:normalize=0[aout_sfx]")

            # Default first_input_idx=1 with an empty extra list
            chains2, label2, extra2 = studio._add_sfx_cues(
                design, [], None, [], 10.0)
            self.assertEqual(label2, "[aout_sfx]")
            self.assertTrue(chains2[0].startswith("[1:a]"))
            self.assertTrue(chains2[1].startswith("[2:a]"))

            # Wrapping an existing broadcast base chain
            design_b = core.apply_neo_defaults({
                "audio_mastering": "broadcast",
                "sfx_cues": [{"path": sfx, "at": 0.5, "volume": 0.3}],
            })
            b_chains, b_src, b_extra = studio._build_base_audio_chain(
                design_b, 10.0)
            self.assertEqual(b_src, "[aout]")
            c2, l2, e2 = studio._add_sfx_cues(
                design_b, b_chains, b_src, b_extra, 10.0)
            self.assertEqual(l2, "[aout_sfx]")
            self.assertEqual(e2.count("-i"), 2)
            sfx_chain = c2[-2]
            self.assertTrue(sfx_chain.startswith("[2:a]atrim=0:9.50,"))
            self.assertIn("volume=0.300", sfx_chain)
            self.assertTrue(c2[-1].startswith("[aout][sfx0]amix=inputs=2:"))

            # Missing file / non-dict cues -> unchanged empty result
            design_bad = core.apply_neo_defaults({
                "sfx_cues": [
                    {"path": os.path.join(tmp, "missing.wav"),
                     "at": 1.0, "volume": 0.5},
                    "not-a-dict",
                    123,
                ]
            })
            self.assertEqual(
                studio._add_sfx_cues(design_bad, [], None, [], 10.0),
                ([], None, []))


class VisionTests(unittest.TestCase):
    def _frames(self, tmp, count=4):
        frames_dir = os.path.join(tmp, "frames")
        os.makedirs(frames_dir, exist_ok=True)
        files = []
        manifest_frames = {}
        for i in range(count):
            name = f"frame_{i:02d}.jpg"
            files.append(name)
            manifest_frames[name] = i * 5.0
            with open(os.path.join(frames_dir, name), "wb") as f:
                f.write(b"\xff\xd8\xff\xe0fake-jpeg")
        return frames_dir, files, {"frames": manifest_frames}

    def test_detect_video_layout_failures_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            frames_dir, files, manifest = self._frames(tmp, 4)
            cache = os.path.join(frames_dir, "Vision_Layout.json")

            with contextlib.redirect_stdout(io.StringIO()):
                with mock.patch("studio.nano_gpt_chat",
                                side_effect=RuntimeError("boom")):
                    layout = studio.detect_video_layout(
                        frames_dir, files, manifest)
                self.assertTrue(layout.get("detection_error"))
                self.assertFalse(layout.get("has_facecam"))
                self.assertFalse(os.path.exists(cache))

                with mock.patch("studio.nano_gpt_chat", return_value="[]"):
                    layout = studio.detect_video_layout(
                        frames_dir, files, manifest)
                self.assertTrue(layout.get("detection_error"))
                self.assertFalse(layout.get("has_facecam"))
                self.assertFalse(os.path.exists(cache))

                good = {
                    "has_facecam": True,
                    "cam_box": [0.05, 0.7, 0.30, 0.25],
                    "cam_type": "webcam_rect",
                    "corner": "bottom_left",
                    "size": "medium",
                    "shape": "rect",
                    "roi_hints": "minimap bottom_right",
                }
                with mock.patch("studio.nano_gpt_chat",
                                return_value=json.dumps(good)):
                    layout = studio.detect_video_layout(
                        frames_dir, files, manifest)
                self.assertTrue(layout.get("has_facecam"))
                self.assertEqual(layout.get("cam_box"), good["cam_box"])
                self.assertNotIn("detection_error", layout)
                self.assertTrue(os.path.exists(cache))
                with open(cache, "r", encoding="utf-8") as f:
                    cached = json.load(f)
                self.assertTrue(cached.get("has_facecam"))
                self.assertEqual(cached.get("cam_box"), good["cam_box"])

                with mock.patch(
                        "studio.nano_gpt_chat",
                        side_effect=AssertionError("API must not be called")
                ) as nano_mock:
                    layout4 = studio.detect_video_layout(
                        frames_dir, files, manifest)
                self.assertEqual(nano_mock.call_count, 0)
                self.assertTrue(layout4.get("has_facecam"))
                self.assertEqual(layout4.get("cam_box"), good["cam_box"])

    def test_ai_parse_hardening(self):
        words = [
            {"word": "extraordinary", "start": 0.0, "end": 0.4},
            {"word": "the", "start": 0.5, "end": 0.6},
            {"word": "rocket", "start": 0.7, "end": 1.1},
        ]
        design = {"keyword_style": "scale", "keyword_ai": True}
        replies = [
            "[]",
            "not json at all",
            json.dumps({"keywords": "rocket"}),
            json.dumps({"keywords": ["rocket"]}),
        ]
        results = []
        with mock.patch("studio.nano_gpt_chat", side_effect=replies):
            with contextlib.redirect_stdout(io.StringIO()):
                for _ in range(4):
                    results.append(studio.pick_keyword_words(
                        words, design, "m"))
        self.assertEqual(results[0], {0.0, 0.7})
        self.assertEqual(results[1], {0.0, 0.7})
        self.assertEqual(results[2], {0.0, 0.7})
        self.assertEqual(results[3], {0.7})

        with tempfile.TemporaryDirectory() as tmp:
            frames_dir = os.path.join(tmp, "frames")
            os.makedirs(frames_dir, exist_ok=True)
            files = ["f0.jpg", "f1.jpg"]
            manifest = {"frames": {"f0.jpg": 1.0, "f1.jpg": 2.0}}
            for name in files:
                with open(os.path.join(frames_dir, name), "wb") as f:
                    f.write(b"\xff\xd8\xff\xe0fake-jpeg")

            for reply in ("not json", "[]"):
                with self.subTest(vision_reply=reply):
                    with contextlib.redirect_stdout(io.StringIO()):
                        with mock.patch("studio.nano_gpt_chat",
                                        return_value=reply):
                            res = studio.vision_fx_plan(
                                "zoom", 0.0, 10.0, frames_dir, manifest,
                                "m", transcript_lines="", layout={})
                    self.assertIsNone(res)

            with contextlib.redirect_stdout(io.StringIO()):
                with mock.patch("studio.nano_gpt_chat", return_value="[]"):
                    res_zoom = studio.plan_editor_fx(
                        "hello world", 10.0, {"fx_mode": "zoom"}, {}, "m")
                self.assertIsInstance(res_zoom, dict)
                self.assertEqual(res_zoom.get("cam_windows"), [])
                self.assertEqual(res_zoom.get("zooms"), [])

                with mock.patch("studio.nano_gpt_chat",
                                return_value="not json"):
                    res_split = studio.plan_editor_fx(
                        "hello world", 10.0,
                        {"fx_mode": "split_dynamic"}, {}, "m")
                self.assertIsInstance(res_split, dict)
                self.assertEqual(res_split.get("cam_windows"), [])
                self.assertEqual(res_split.get("zooms"), [])


if __name__ == "__main__":
    unittest.main()
