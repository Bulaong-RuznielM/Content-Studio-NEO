import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path: sys.path.insert(0, ROOT)

import contextlib
import io
import json
import tempfile
import time
import unittest
from unittest import mock

import core


class ExtractJsonTests(unittest.TestCase):
    def test_fences_lower_upper_bare(self):
        self.assertEqual(core.extract_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(core.extract_json('```JSON\n{"a": 2}\n```'), {"a": 2})
        self.assertEqual(core.extract_json('```\n[1, 2]\n```', kind="array"), [1, 2])

    def test_reasoning_prefix(self):
        close = "</" + "think>"
        self.assertEqual(
            core.extract_json("thinking..." + close + '\n```json\n{"ok": true}\n```'),
            {"ok": True})
        self.assertEqual(core.extract_json("hmm" + close + ' {"b": 2}'), {"b": 2})

    def test_kind_enforcement(self):
        self.assertIsNone(core.extract_json("[1, 2]", kind="object"))
        self.assertIsNone(core.extract_json('{"a": 1}', kind="array"))
        self.assertEqual(core.extract_json('{"a": 1}', kind="any"), {"a": 1})
        self.assertEqual(core.extract_json("[1, 2]", kind="any"), [1, 2])

    def test_prose_wrapped_splice(self):
        self.assertEqual(
            core.extract_json('Sure, here it is: {"x": 5} hope that helps'), {"x": 5})
        self.assertEqual(core.extract_json('prefix [3, 4] suffix', kind="array"), [3, 4])

    def test_garbage_empty_none(self):
        self.assertIsNone(core.extract_json("not json at all"))
        self.assertIsNone(core.extract_json(""))
        self.assertIsNone(core.extract_json(None))
        self.assertIsNone(core.extract_json("{{{"))


class NeoDefaultsTests(unittest.TestCase):
    def test_defaults_shape(self):
        d = core.NEO_DEFAULTS
        self.assertEqual(len(d), 57)
        for key in ("crop_mode", "caption_mode", "caption_pos", "hook_style", "fx_mode",
                    "srt_sidecar", "dead_air", "face_track", "keyword_style", "split_divider"):
            self.assertIn(key, d)
        self.assertEqual(d["_sfx_ceiling"], 0.70)
        self.assertEqual(d["crop_mode"], "1")

    def test_apply_neo_defaults_isolation(self):
        d1 = core.apply_neo_defaults({})
        d2 = core.apply_neo_defaults({})
        d1["split_divider"]["thickness"] = 99
        d1["split_divider"]["color"] = "ff0000"
        d1["crop_mode"] = "5"
        self.assertEqual(d2["split_divider"], {"thickness": 6, "color": "808080"})
        self.assertEqual(core.NEO_DEFAULTS["split_divider"],
                         {"thickness": 6, "color": "808080"})
        self.assertEqual(d2["crop_mode"], "1")
        self.assertEqual(core.NEO_DEFAULTS["crop_mode"], "1")

    def test_apply_neo_defaults_preserves_existing(self):
        design = {"crop_mode": "7", "custom_key": "keep"}
        out = core.apply_neo_defaults(design)
        self.assertIs(out, design)
        self.assertEqual(out["crop_mode"], "7")
        self.assertEqual(out["custom_key"], "keep")
        self.assertEqual(out["caption_mode"], "1")
        self.assertEqual(out["split_divider"], {"thickness": 6, "color": "808080"})


class ProjectSaveStateTests(unittest.TestCase):
    def test_merge_delete_root_name_updated_no_tmp(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = core.Project(tmp, "MyProj")
            self.assertTrue(proj.save_state({"a": 1, "b": 2}))
            st = proj.load_state()
            self.assertEqual(st["a"], 1)
            self.assertEqual(st["b"], 2)
            self.assertEqual(st["name"], "MyProj")
            self.assertIn("updated", st)
            self.assertTrue(st["updated"])

            self.assertTrue(proj.save_state({"b": None, "c": 3}))
            st = proj.load_state()
            self.assertEqual(st["a"], 1)
            self.assertNotIn("b", st)
            self.assertEqual(st["c"], 3)
            self.assertEqual(st["name"], "MyProj")

            self.assertTrue(proj.save_state({"root": os.path.abspath(tmp), "d": 4}))
            st = proj.load_state()
            self.assertNotIn("root", st)
            self.assertEqual(st["d"], 4)
            self.assertEqual(st["a"], 1)
            self.assertEqual(st["c"], 3)
            self.assertEqual(st["name"], "MyProj")

            self.assertTrue(proj.save_state({"updated": '<PII type="DATE" id="22"/> 03:04:05', "e": 5}))
            st = proj.load_state()
            self.assertEqual(st["updated"], '<PII type="DATE" id="22"/> 03:04:05')
            self.assertEqual(st["e"], 5)

            self.assertFalse(os.path.exists(proj.state_path + ".tmp"))
            leftovers = [f for f in os.listdir(tmp) if f.endswith(".tmp")]
            self.assertEqual(leftovers, [])


class ProjectLoadStateTests(unittest.TestCase):
    def test_corrupt_json_quarantined(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = core.Project(tmp)
            with open(proj.state_path, "w", encoding="utf-8") as f:
                f.write("{not valid json")
            with contextlib.redirect_stdout(io.StringIO()):
                st = proj.load_state()
            self.assertEqual(st, {})
            corrupt = proj.state_path + ".corrupt"
            self.assertTrue(os.path.exists(corrupt))
            self.assertFalse(os.path.exists(proj.state_path))
            with open(corrupt, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "{not valid json")

    def test_non_dict_json_quarantined(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = core.Project(tmp)
            with open(proj.state_path, "w", encoding="utf-8") as f:
                json.dump([1, 2, 3], f)
            with contextlib.redirect_stdout(io.StringIO()):
                st = proj.load_state()
            self.assertEqual(st, {})
            corrupt = proj.state_path + ".corrupt"
            self.assertTrue(os.path.exists(corrupt))
            self.assertFalse(os.path.exists(proj.state_path))
            with open(corrupt, "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f), [1, 2, 3])


class CreateProjectTests(unittest.TestCase):
    def test_create_project_unique_suffixes_and_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(core, "PROJECTS_DIR", tmp):
                with contextlib.redirect_stdout(io.StringIO()):
                    p1 = core.create_project("Demo")
                    p2 = core.create_project("Demo")
                    p3 = core.create_project("Demo")
                self.assertEqual(
                    [os.path.basename(p.root) for p in (p1, p2, p3)],
                    ["Demo", "Demo-2", "Demo-3"])
                for p in (p1, p2, p3):
                    self.assertTrue(os.path.isdir(p.root))
                    self.assertTrue(os.path.isfile(p.state_path))
                    for d in (p.clips_dir, p.assets_dir, p.brief_dir,
                              p.analysis_dir, p.renders_dir):
                        self.assertTrue(os.path.isdir(d))
                listed = core.list_projects()
                self.assertEqual(
                    [os.path.basename(p.root) for p in listed],
                    ["Demo", "Demo-2", "Demo-3"])


class EnsureDirectoriesTests(unittest.TestCase):
    def test_creates_roots_and_data_subdirs_idempotent(self):
        subs = ("luts", "music", "sfx", "meme", "voices", "broll", "models")
        with tempfile.TemporaryDirectory() as tmp:
            pdir = os.path.join(tmp, "projects")
            prdir = os.path.join(tmp, "presets")
            ddir = os.path.join(tmp, "data")
            with (
                mock.patch.object(core, "PROJECTS_DIR", pdir),
                mock.patch.object(core, "PRESETS_DIR", prdir),
                mock.patch.object(core, "DATA_DIR", ddir),
            ):
                for _ in range(2):
                    core.ensure_directories()
                    self.assertTrue(os.path.isdir(pdir))
                    self.assertTrue(os.path.isdir(prdir))
                    for sub in subs:
                        self.assertTrue(os.path.isdir(os.path.join(ddir, sub)),
                                        msg=f"missing data/{sub}")


class PauseSceneCacheTests(unittest.TestCase):
    def test_load_pauses_and_scenes_trim_local_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj_root = os.path.join(tmp, "proj")
            proj = core.Project(proj_root)
            video = os.path.join(tmp, "clip.mp4")
            with open(video, "wb") as f:
                f.write(b"\x00" * 64)
            ai = {"whisper_size": "base", "language": "en"}
            trim = {"trim_start": 120.0, "trim_end": 150.0}
            with (
                mock.patch.object(core, "detect_pauses",
                                  return_value=[[115, 117], [131, 133], [200, 210]]) as m_pauses,
                mock.patch.object(core, "detect_scene_changes",
                                  return_value=[122, 140, 160]) as m_scenes,
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    pauses = core.load_pauses(proj, video, ai, trim)
                    scenes = core.load_scenes(proj, video, ai, trim)
                    pauses_cached = core.load_pauses(proj, video, ai, trim)
                    scenes_cached = core.load_scenes(proj, video, ai, trim)
                self.assertEqual(pauses, [[11.0, 13.0]])
                self.assertEqual(scenes, [2.0, 20.0])
                self.assertEqual(pauses_cached, pauses)
                self.assertEqual(scenes_cached, scenes)
                self.assertEqual(m_pauses.call_count, 1)
                self.assertEqual(m_scenes.call_count, 1)

                tdir = os.path.join(proj.analysis_dir, "transcripts")
                files = sorted(os.listdir(tdir))
                pause_files = [f for f in files if f.endswith("__pauses.json")]
                scene_files = [f for f in files if f.endswith("__scenes.json")]
                self.assertEqual(len(pause_files), 1)
                self.assertEqual(len(scene_files), 1)
                for fn, key in ((pause_files[0], "pauses"), (scene_files[0], "scenes")):
                    path = os.path.join(tdir, fn)
                    with open(path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    self.assertEqual(data.get("timebase"), "trim_local_v2")
                    self.assertIn(key, data)
                    data.pop("timebase", None)
                    with open(path, "w", encoding="utf-8") as f:
                        json.dump(data, f)

                with contextlib.redirect_stdout(io.StringIO()):
                    pauses_redetected = core.load_pauses(proj, video, ai, trim)
                    scenes_redetected = core.load_scenes(proj, video, ai, trim)
                self.assertEqual(pauses_redetected, pauses)
                self.assertEqual(scenes_redetected, scenes)
                self.assertEqual(m_pauses.call_count, 2)
                self.assertEqual(m_scenes.call_count, 2)


class FfmpegProgressTimeoutTests(unittest.TestCase):
    def test_timeout_kills_and_reports(self):
        buf = io.StringIO()
        t0 = time.time()
        with contextlib.redirect_stdout(buf):
            ok = core._run_ffmpeg_with_progress(
                [sys.executable, "-c", "import time; time.sleep(5)"],
                None, "sleep-test", 10.0, timeout=0.3)
        elapsed = time.time() - t0
        self.assertFalse(ok)
        self.assertLess(elapsed, 4.0)
        self.assertIn("timed out", buf.getvalue())


class FaceTrackingCacheTests(unittest.TestCase):
    def test_trim_specific_cache_and_args(self):
        raw = [(i * 0.5, 0.5, 0.5, 0.2, 0.2) for i in range(20)]
        with tempfile.TemporaryDirectory() as tmp:
            proj_root = os.path.join(tmp, "proj")
            proj = core.Project(proj_root)
            video = os.path.join(tmp, "clip.mp4")
            with open(video, "wb") as f:
                f.write(b"\x00" * 64)
            design = core.apply_neo_defaults({"face_track": True, "facecam_mode": "facecam"})
            with (
                mock.patch.object(core, "detect_face_centres",
                                  side_effect=lambda *a, **k: list(raw)) as m_detect,
                mock.patch.object(core, "probe_dimensions",
                                  return_value=(1920, 1080)),
                mock.patch.object(core, "build_face_track_filter",
                                  return_value="crop=608:1080:100:0") as m_build,
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    r_full = core.prepare_face_tracking(video, design, proj, "clip", trim=None)
                    r_10_20 = core.prepare_face_tracking(
                        video, design, proj, "clip",
                        trim={"trim_start": 10.0, "trim_end": 20.0})
                    r_30_45 = core.prepare_face_tracking(
                        video, design, proj, "clip",
                        trim={"trim_start": 30.0, "trim_end": 45.0})
                    r_10_20_again = core.prepare_face_tracking(
                        video, design, proj, "clip",
                        trim={"trim_start": 10.0, "trim_end": 20.0})
                for r in (r_full, r_10_20, r_30_45, r_10_20_again):
                    self.assertEqual(r, "crop=608:1080:100:0")
                self.assertEqual(m_detect.call_count, 3)
                self.assertEqual(m_detect.call_args_list, [
                    mock.call(video, start=0.0, end=None),
                    mock.call(video, start=10.0, end=20.0),
                    mock.call(video, start=30.0, end=45.0),
                ])
                clip_starts = [c.kwargs.get("clip_start") for c in m_build.call_args_list]
                self.assertIn(10.0, clip_starts)
                self.assertEqual(clip_starts, [0.0, 10.0, 30.0, 10.0])
                facecam = os.path.join(proj.analysis_dir, "facecam")
                for fn in ("clip__full.json", "clip__trim_10.00-20.00.json",
                           "clip__trim_30.00-45.00.json"):
                    self.assertTrue(os.path.isfile(os.path.join(facecam, fn)), msg=fn)
                self.assertEqual(design.get("_face_crop"), "crop=608:1080:100:0")
                self.assertEqual(design.get("_face_src"), (1920, 1080))
                self.assertEqual(len(design.get("_face_track") or []), 20)


if __name__ == "__main__":
    unittest.main()
