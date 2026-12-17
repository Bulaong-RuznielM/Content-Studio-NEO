import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path: sys.path.insert(0, ROOT)

import subprocess
import unittest


class SmokeTests(unittest.TestCase):
    def _env(self):
        return dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONPATH=ROOT)

    def test_import_core_studio_modes(self):
        res = subprocess.run(
            [sys.executable, "-c", "import core, studio, modes; print(chr(79) + chr(75))"],
            cwd=ROOT, env=self._env(), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertIn("OK", res.stdout)

    def test_main_help(self):
        res = subprocess.run(
            [sys.executable, "main.py", "--help"],
            cwd=ROOT, env=self._env(), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        self.assertIn("usage", res.stdout.lower())


if __name__ == "__main__":
    unittest.main()
