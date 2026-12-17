import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path: sys.path.insert(0, ROOT)

import contextlib
import copy
import io
import json
import tempfile
import unittest
from unittest import mock

import core
import modes

BS = chr(92)


def _quiet_call(fn, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


class SnapAndRepairTests(unittest.TestCase):
    def test_snap_end_to_sentence(self):
        # (a) early payoff with min_len must not stop at the pre-min_len end
        words_a = [
            {"word": "first.", "start": 10.0, "end": 10.7},
            {"word": "second.", "start": 11.4, "end": 12.0},
        ]
        self.assertAlmostEqual(
            modes.snap_end_to_sentence(words_a, 11.5, 10.0, 30, payoff=10.6,
                                       min_len=2.0),
            12.0)

        # (b) no sentence end inside st + max_l + grace -> requested et
        words_b = [
            {"word": "early.", "start": 9.8, "end": 10.3},
            {"word": "late.", "start": 29.0, "end": 30.0},
        ]
        self.assertAlmostEqual(
            modes.snap_end_to_sentence(words_b, 15.0, 10.0, 10, payoff=None,
                                       min_len=1.0),
            15.0)

        # (c) nearest sentence end, and payoff boundary
        words_c = [
            {"word": "a.", "start": 4.5, "end": 5.0},
            {"word": "b.", "start": 11.0, "end": 11.8},
            {"word": "c.", "start": 13.5, "end": 14.0},
            {"word": "d.", "start": 29.0, "end": 30.0},
        ]
        self.assertAlmostEqual(
            modes.snap_end_to_sentence(words_c, 12.0, 0.0, 20), 11.8)
        self.assertAlmostEqual(
            modes.snap_end_to_sentence(words_c, 12.0, 0.0, 20, payoff=13.9),
            14.0)

    def test_repair_clip_boundaries(self):
        words = [
            {"word": "Hello", "start": 9.0, "end": 9.4},
            {"word": "world", "start": 9.5, "end": 10.5},
            {"word": "more", "start": 11.0, "end": 12.0},
            {"word": "talk", "start": 12.5, "end": 13.5},
            {"word": "end.", "start": 29.4, "end": 30.0},
        ]
        base_clip = {
            "start_time": 9.2,
            "end_time": 19.0,
            "_pad_head": 0.0,
            "top_hook_title": "Hook",
        }
        snapshot = copy.deepcopy(base_clip)
        for strict in (True, False):
            with self.subTest(strict_hook=strict):
                clip = copy.deepcopy(base_clip)
                out = _quiet_call(
                    modes.repair_clip_boundaries, clip, words, [], 1.0, 5.0,
                    60.0, "m", index=1, strict_hook=strict)
                self.assertIsNot(out, clip)
                self.assertEqual(clip, snapshot)
                self.assertAlmostEqual(out["start_time"], 9.0)
                self.assertLessEqual(
                    out["end_time"],
                    9.0 + 5.0 + modes.SENTENCE_OVERRUN_GRACE + 1e-9)


class DeadAirPlanTests(unittest.TestCase):
    def _check_plan(self, plan, cs, ce):
        for s, e in plan:
            self.assertGreaterEqual(s, cs)
            self.assertLessEqual(e, ce)
            self.assertLess(s, e)

    def test_strict_and_normal_plans(self):
        # Strict: out-of-clip >9s pauses are ignored
        p = modes.build_dead_air_plan([], [[30, 45], [0, 9]], 10, 20, strict=True)
        self.assertEqual(p, [])
        self._check_plan(p, 10, 20)

        # Strict: pause covering the whole clip -> never remove whole clip
        p = modes.build_dead_air_plan([], [[0, 30]], 10, 20, strict=True)
        self.assertEqual(p, [])
        self._check_plan(p, 10, 20)

        # Strict: normal 0.6s pause -> 0.5s residual (0.25 each side)
        p = modes.build_dead_air_plan([], [[15.0, 15.6]], 10, 30, strict=True)
        self.assertEqual(p, [[15.25, 15.35]])
        self._check_plan(p, 10, 30)

        # Strict: >9s pause at clip edge is force-cut without edge_keep
        p = modes.build_dead_air_plan([], [[10, 22]], 10, 30, strict=True)
        self.assertEqual(p, [[10.25, 21.75]])
        self._check_plan(p, 10, 30)

        # Normal: scene guard skips a pause containing a transition
        p = modes.build_dead_air_plan([], [[14, 16]], 10, 30, scenes=[15.0])
        self.assertEqual(p, [])
        self._check_plan(p, 10, 30)

        # Normal: short pause is natural pacing
        p = modes.build_dead_air_plan([], [[20, 20.6]], 10, 30)
        self.assertEqual(p, [])
        self._check_plan(p, 10, 30)

        # Normal: long pause cut with 0.15 edge keep / 0.30 head+tail keep
        p = modes.build_dead_air_plan([], [[14, 17]], 10, 30, scenes=None)
        self.assertEqual(p, [[14.3, 16.7]])
        self._check_plan(p, 10, 30)


class ProgressHelpersTests(unittest.TestCase):
    def test_corrupt_progress_files_return_defaults(self):
        defaults = {"done": {}, "failed": {}, "total": None, "signatures": {}}
        variants = [
            "[1,2,3]",
            '{"done": {',
            '{"done": []}',
        ]
        for raw in variants:
            with self.subTest(raw=raw):
                with tempfile.TemporaryDirectory() as tmp:
                    p = modes._progress_path(tmp)
                    with open(p, "w", encoding="utf-8") as f:
                        f.write(raw)
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(modes._read_progress(tmp), defaults)
                        self.assertEqual(modes.resume_render_state(tmp),
                                         ({}, set()))
                        self.assertEqual(modes._resume_signatures(tmp), {})

    def test_write_and_mark_helpers(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = {"done": {}, "failed": {}, "total": None, "signatures": {}}
            self.assertTrue(modes._write_progress(tmp, data))
            files = os.listdir(tmp)
            self.assertIn("_render_progress.json", files)
            self.assertFalse(any(f.endswith(".tmp") for f in files))
            with open(modes._progress_path(tmp), "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f), data)

            modes._mark_clip_failed(tmp, 1)
            self.assertEqual(modes.resume_render_state(tmp), ({}, {1}))
            modes._mark_clip_done(tmp, 1, "Clip_01.mp4", sig="abc")
            self.assertEqual(modes.resume_render_state(tmp),
                             ({1: "Clip_01.mp4"}, set()))
            self.assertEqual(modes._read_progress(tmp)["failed"], {})
            self.assertEqual(modes._resume_signatures(tmp), {1: "abc"})

            modes._set_progress_total(tmp, 3)
            self.assertEqual(modes._read_progress(tmp)["total"], 3)
            modes._set_progress_total(tmp, True)
            self.assertEqual(modes._read_progress(tmp)["total"], 3)
            modes._set_progress_total(tmp, "abc")
            self.assertEqual(modes._read_progress(tmp)["total"], 3)


class ResumeAndRenderedTests(unittest.TestCase):
    def test_find_resumable_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = core.Project(os.path.join(tmp, "proj"), "proj")
            core.ensure_project_dirs(project)
            a_dir = os.path.join(project.renders_dir, "videoA")
            b_dir = os.path.join(project.renders_dir, "videoB")
            os.makedirs(a_dir, exist_ok=True)
            os.makedirs(b_dir, exist_ok=True)
            modes._write_progress(a_dir, {
                "done": {"1": "Clip_01.mp4"}, "failed": {}, "total": 1,
                "signatures": {}})
            modes._write_progress(b_dir, {
                "done": {"1": "Clip_01.mp4"}, "failed": {}, "total": 2,
                "signatures": {}})

            res = modes.find_resumable_render(project)
            self.assertIsNotNone(res)
            self.assertEqual(res[0], b_dir)
            self.assertEqual(res[1], {1: "Clip_01.mp4"})
            self.assertEqual(res[2], set())

            res_tag = modes.find_resumable_render(project, source_tag="videoB")
            self.assertIsNotNone(res_tag)
            self.assertEqual(res_tag[0], b_dir)

            self.assertIsNone(modes.find_resumable_render(project,
                                                          source_tag="videoA"))
            self.assertIsNone(modes.find_resumable_render(project,
                                                          source_tag="nope"))

        with tempfile.TemporaryDirectory() as tmp:
            project = core.Project(os.path.join(tmp, "proj2"), "proj2")
            core.ensure_project_dirs(project)
            legacy_dir = os.path.join(project.renders_dir, "legacy")
            os.makedirs(legacy_dir, exist_ok=True)
            modes._write_progress(legacy_dir, {
                "done": {"1": "Clip_01.mp4"}})
            self.assertIsNone(modes.find_resumable_render(project))

    def test_already_rendered(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = core.Project(os.path.join(tmp, "proj"), "proj")
            core.ensure_project_dirs(project)
            a_dir = os.path.join(project.renders_dir, "videoA")
            b_dir = os.path.join(project.renders_dir, "videoB")
            os.makedirs(a_dir, exist_ok=True)
            os.makedirs(b_dir, exist_ok=True)
            fname = "Clip_01_Hook.mp4"
            with open(os.path.join(a_dir, fname), "w", encoding="utf-8") as f:
                f.write("x")

            p = modes._already_rendered(b_dir, fname)
            self.assertIsNotNone(p)
            self.assertTrue(os.path.exists(os.path.join(b_dir, p)))

            with open(os.path.join(b_dir, fname), "w", encoding="utf-8") as f:
                f.write("x")
            self.assertEqual(modes._already_rendered(b_dir, fname), fname)
            self.assertIsNone(modes._already_rendered(b_dir, "Nope.mp4"))


class RetimeFaceTrackTests(unittest.TestCase):
    def _track(self):
        # entries are absolute-source: t_src = trim_start(100) + local_abs
        locals_ = [(12.0, 12.0), (13.0, 13.0), (16.0, 16.0),
                   (22.0, 22.0), (40.0, 40.0)]
        return [(100.0 + la, cx, 0.5) for la, cx in locals_]

    def test_retime_without_and_with_total_out(self):
        out = modes._retime_face_track_for_edits(
            self._track(), 10, 30, [[15, 20]], (2, 4), 100, None)
        simplified = [(round(t, 3), round(cx, 3)) for t, cx, _cy in out]
        self.assertEqual(simplified, [
            (0.0, 12.0), (1.0, 13.0), (4.0, 12.0), (5.0, 13.0), (9.0, 22.0)])
        self.assertTrue(all(abs(cy - 0.5) < 1e-9 for _t, _cx, cy in out))

        out_limited = modes._retime_face_track_for_edits(
            self._track(), 10, 30, [[15, 20]], (2, 4), 100, 8.0)
        simplified_limited = [(round(t, 3), round(cx, 3))
                              for t, cx, _cy in out_limited]
        self.assertEqual(simplified_limited, [
            (0.0, 12.0), (1.0, 13.0), (4.0, 12.0), (5.0, 13.0)])


class EmitDeliverablesTests(unittest.TestCase):
    def test_final_words_used_verbatim(self):
        with tempfile.TemporaryDirectory() as tmp:
            design = core.apply_neo_defaults(
                {"srt_sidecar": True, "dead_air": True})
            clip = {
                "start_time": 10.0,
                "end_time": 20.0,
                "top_hook_title": "Hook",
                "post_caption": "cap",
                "_final_words": [
                    {"word": "CORRECTED", "start": 0.2, "end": 0.6},
                    {"word": "final.", "start": 0.7, "end": 1.0},
                ],
                "_srt_offset": 0.5,
                "_render_total": 8.0,
            }
            all_words = [
                {"word": "WRONG", "start": 10.5, "end": 11.0},
                {"word": "WORDS.", "start": 11.1, "end": 11.5},
            ]
            rendered = [("Clip_01_Hook.mp4", clip)]
            _quiet_call(modes.emit_deliverables, rendered, all_words,
                        [[10.5, 14.0]], design, tmp, "v.mp4")
            srt_path = os.path.join(tmp, "Clip_01_Hook.srt")
            self.assertTrue(os.path.exists(srt_path))
            with open(srt_path, "r", encoding="utf-8") as f:
                text = f.read()
            self.assertIn("CORRECTED final.", text)
            self.assertNotIn("WRONG", text)
            self.assertIn("00:00:00,700 --> 00:00:01,500", text)

    def test_legacy_clip_without_final_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            design = core.apply_neo_defaults({"srt_sidecar": True})
            all_words = [
                {"word": "Hello", "start": 10.2, "end": 10.6},
                {"word": "legacy.", "start": 10.8, "end": 11.2},
            ]
            clip = {
                "start_time": 10.0,
                "end_time": 15.0,
                "top_hook_title": "H",
                "post_caption": "",
            }
            rendered = [("Clip_02_Hook.mp4", clip)]
            _quiet_call(modes.emit_deliverables, rendered, all_words, [],
                        design, tmp, "v.mp4")
            srt_path = os.path.join(tmp, "Clip_02_Hook.srt")
            self.assertTrue(os.path.exists(srt_path))
            with open(srt_path, "r", encoding="utf-8") as f:
                text = f.read()
            self.assertIn("Hello legacy.", text)
            self.assertIn("00:00:00,200 --> 00:00:01,200", text)


def _simple_words(count=60, step=1.0):
    return [{"word": f"word{i}", "start": i * step,
             "end": i * step + 0.5} for i in range(count)]


class ReviewClipsTests(unittest.TestCase):
    def _base_clip(self):
        return {
            "start_time": 10.0,
            "end_time": 25.0,
            "top_hook_title": "Old hook",
            "payoff_time": 12.0,
            "post_caption": "c",
            "context_note": "",
        }

    def _run_review(self, clip, inputs):
        words = _simple_words(60)
        with mock.patch("builtins.input", side_effect=inputs):
            with contextlib.redirect_stdout(io.StringIO()):
                return modes.review_clips(
                    [clip], words, [], {}, None,
                    min_l=5.0, max_l=20.0, total_duration=60.0)

    def test_short_and_long_edits_rejected(self):
        clip = self._base_clip()
        self._run_review(clip, ["e", "1", "30", "32", "e", "1", "10", "40", ""])
        self.assertEqual(clip["start_time"], 10.0)
        self.assertEqual(clip["end_time"], 25.0)
        self.assertEqual(clip["top_hook_title"], "Old hook")
        self.assertEqual(clip["payoff_time"], 12.0)

    def test_out_of_bounds_edit_rejected(self):
        clip = self._base_clip()
        self._run_review(clip, ["e", "1", "50", "70", ""])
        self.assertEqual(clip["start_time"], 10.0)
        self.assertEqual(clip["end_time"], 25.0)
        self.assertEqual(clip["payoff_time"], 12.0)

    def test_valid_edit_updates_clip(self):
        clip = self._base_clip()
        self._run_review(clip, ["e", "1", "20", "30", "New Hook", ""])
        self.assertEqual(clip["start_time"], 20.0)
        self.assertEqual(clip["end_time"], 30.0)
        self.assertEqual(clip["top_hook_title"], "New Hook")
        self.assertIsNone(clip["payoff_time"])


class RePickClipTests(unittest.TestCase):
    def test_re_pick_one_clip_cases(self):
        old_clip = {
            "start_time": 10.0,
            "end_time": 25.0,
            "top_hook_title": "Old",
            "post_caption": "cap",
        }
        words = _simple_words(60)
        ai_settings = {"min_len": 10, "max_len": 30}

        replies = [
            json.dumps({
                "start_time": -5, "end_time": 100, "payoff_time": 50,
                "context_note": "x", "top_hook_title": "T",
                "post_caption": "P",
            }),
            json.dumps({
                "start_time": 50, "end_time": 52, "payoff_time": 51,
            }),
            json.dumps({"start_time": 70, "end_time": 80}),
            "[]",
            RuntimeError("nano down"),
        ]
        with mock.patch("modes.nano_gpt_chat", side_effect=replies):
            with contextlib.redirect_stdout(io.StringIO()):
                r_a = modes._re_pick_one_clip(
                    old_clip, words, ai_settings, "m",
                    total_duration=60.0)
                r_b = modes._re_pick_one_clip(
                    old_clip, words, ai_settings, "m",
                    total_duration=60.0)
                r_c = modes._re_pick_one_clip(
                    old_clip, words, ai_settings, "m",
                    total_duration=60.0)
                r_d = modes._re_pick_one_clip(
                    old_clip, words, ai_settings, "m",
                    total_duration=60.0)
                r_e = modes._re_pick_one_clip(
                    old_clip, words, ai_settings, "m",
                    total_duration=60.0)

        self.assertIsNotNone(r_a)
        self.assertEqual(r_a["start_time"], 0.0)
        self.assertEqual(r_a["end_time"], 30.0)
        self.assertIsNone(r_a["payoff_time"])

        self.assertIsNotNone(r_b)
        self.assertEqual(r_b["start_time"], 50.0)
        self.assertEqual(r_b["end_time"], 60.0)
        self.assertEqual(r_b["payoff_time"], 51.0)

        self.assertIsNone(r_c)
        self.assertIsNone(r_d)
        self.assertIsNone(r_e)


class RunShortModeTests(unittest.TestCase):
    def test_trimmed_ingest_uses_local_span(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = core.Project(os.path.join(tmp, "proj"), "proj")
            core.ensure_project_dirs(project)
            video_path = os.path.join(project.clips_dir, "v.mp4")
            with open(video_path, "w", encoding="utf-8") as f:
                f.write("dummy")

            design = modes._preset_design("1")
            core.apply_neo_defaults(design)
            design["_preset_name"] = "Test"
            ai = modes._default_ai_settings("short")
            transcript = "hello world"
            words = [
                {"word": "hello", "start": 0.0, "end": 0.4},
                {"word": "world", "start": 0.5, "end": 1.0},
            ]
            ingest = {"trim_start": 120.0, "trim_end": 150.0}

            with mock.patch("modes.select_source_video",
                            return_value=(video_path, ingest)), \
                    mock.patch("modes.prompt_preset_or_custom",
                               return_value=(design, ai, set())), \
                    mock.patch("modes.maybe_ask_sharpen", return_value=None), \
                    mock.patch("modes.transcribe_cached",
                               return_value=(transcript, words, 30.0)), \
                    mock.patch("modes.get_subscription_text_model",
                               return_value=None), \
                    mock.patch("modes._hook_for_whole_edit",
                               return_value=("Hook", "Cap")), \
                    mock.patch("builtins.input", return_value=""), \
                    mock.patch("modes.emit_deliverables") as emit_mock, \
                    mock.patch("core.get_video_duration", return_value=30.0), \
                    mock.patch("modes.render_viral_clips",
                               return_value=[]) as render_mock:
                with contextlib.redirect_stdout(io.StringIO()):
                    modes.run_short_mode(project)

            self.assertTrue(render_mock.called)
            call = render_mock.call_args
            clips = call.args[1]
            self.assertEqual(len(clips), 1)
            clip = clips[0]
            self.assertEqual(clip["start_time"], 0.0)
            self.assertEqual(clip["end_time"], 30.0)
            self.assertEqual(call.kwargs.get("ingest"), ingest)
            self.assertEqual(project.load_state().get("last_mode"), "short")
            self.assertTrue(emit_mock.called)


class PresetChoiceTests(unittest.TestCase):
    def test_ask_preset_choice_loaded_ai(self):
        loaded_design = {"caption_mode": "6", "wm_text": "@x"}
        loaded_ai = {"whisper_size": "small"}
        with mock.patch("modes._print_preset_menu"), \
                mock.patch("modes._load_preset_from_user",
                           return_value=(loaded_design, loaded_ai)), \
                mock.patch("builtins.input", side_effect=["f", "1"]):
            with contextlib.redirect_stdout(io.StringIO()):
                design, ai = modes._ask_preset_choice(None)
                design2, ai2 = modes._ask_preset_choice(None)

        self.assertEqual(ai, {"whisper_size": "small"})
        self.assertEqual(design.get("caption_mode"), "6")
        self.assertEqual(design.get("wm_text"), "@x")
        self.assertEqual(design.get("crop_mode"), "1")
        self.assertAlmostEqual(design.get("_sfx_ceiling"), 0.70)

        self.assertIsNone(ai2)
        self.assertEqual(design2.get("crop_mode"), "1")

    def test_prompt_preset_or_custom_merges_and_resets_extras(self):
        design_a = modes._preset_design("1")
        design_b = modes._preset_design("2")
        self.assertIsNot(design_a, design_b)
        self.assertNotEqual(design_a, design_b)

        summary_mock = mock.MagicMock()
        apply_mock = mock.MagicMock(
            side_effect=lambda project, choices, design, ai_settings: design)
        ask_mock = mock.MagicMock(
            side_effect=[(design_a, {"whisper_size": "small"}),
                         (design_b, None)])
        picker_mock = mock.MagicMock(return_value={"music", "sfx"})

        with mock.patch("modes._ask_preset_choice", ask_mock), \
                mock.patch("modes.prompt_watermark") as wm_mock, \
                mock.patch("modes._print_preset_summary", summary_mock), \
                mock.patch("modes.prompt_extras_picker", picker_mock), \
                mock.patch("modes.apply_extras_choices", apply_mock), \
                mock.patch("builtins.input", side_effect=["x", "p", ""]):
            with contextlib.redirect_stdout(io.StringIO()):
                design, ai_settings, extras = modes.prompt_preset_or_custom(
                    "TEST", None, mode="viral")

        self.assertEqual(extras, set())
        self.assertEqual(ai_settings.get("whisper_size"), "small")
        self.assertIs(design, design_b)
        self.assertEqual(ask_mock.call_count, 2)
        self.assertEqual(summary_mock.call_count, 3)
        seen_extras = [set(c.args[3]) if len(c.args) > 3 and c.args[3]
                       else set() for c in summary_mock.call_args_list]
        self.assertEqual(seen_extras, [set(), {"music", "sfx"}, set()])
        self.assertTrue(picker_mock.called)
        self.assertTrue(apply_mock.called)
        self.assertTrue(wm_mock.called)


if __name__ == "__main__":
    unittest.main()
