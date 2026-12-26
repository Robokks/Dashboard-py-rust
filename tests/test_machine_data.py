import os
import tempfile
import unittest
from pathlib import Path

from desktop.configuration.machine_data import apply_machine_data


class SharedProductionDataTests(unittest.TestCase):
    def test_admin_and_testing_use_same_machine_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "seal-press-demo").mkdir()
            machine = {"DASHBOARD_DATA": str(root)}
            for user in ("Admin", "TESTING"):
                env = {
                    "DASHBOARD_DATA": str(root / user),
                    "DASHBOARD_PROFILE": "private-project",
                    "DASHBOARD_DATA_LAYOUT": "legacy",
                    "DASHBOARD_PROFILE_DIR": str(root / user),
                    "OTHER_SETTING": "unchanged",
                }
                self.assertTrue(apply_machine_data(read=machine.get, environ=env))
                self.assertEqual(env["DASHBOARD_DATA"], str(root))
                self.assertEqual(env["DASHBOARD_PROFILE"], "seal-press-demo")
                self.assertEqual(env["DASHBOARD_DATA_LAYOUT"], "auto")
                self.assertNotIn("DASHBOARD_PROFILE_DIR", env)
                self.assertEqual(env["OTHER_SETTING"], "unchanged")

    def test_unconfigured_development_keeps_existing_root(self):
        env = {"DASHBOARD_DATA": "developer-data", "DASHBOARD_PROFILE": "demo"}
        before = env.copy()
        self.assertFalse(apply_machine_data(read={}.get, environ=env))
        self.assertEqual(env, before)

    def test_missing_project_fails_without_creating_or_switching(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {"DASHBOARD_DATA": "old-root"}
            with self.assertRaisesRegex(RuntimeError, "missing or inaccessible"):
                apply_machine_data(read={"DASHBOARD_DATA": str(root)}.get, environ=env)
            self.assertEqual(list(root.iterdir()), [])
            self.assertEqual(env["DASHBOARD_DATA"], "old-root")

    def test_configurable_machine_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "my-rig").mkdir()
            env = {}
            self.assertTrue(apply_machine_data(read={
                "DASHBOARD_DATA": str(root), "DASHBOARD_PROFILE": "my-rig"
            }.get, environ=env))
            self.assertEqual(env["DASHBOARD_PROFILE"], "my-rig")

    def test_invalid_or_user_relative_machine_root_rejected(self):
        for path in ("", "relative", "%USERPROFILE%/data"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                apply_machine_data(read={"DASHBOARD_DATA": path}.get, environ={})

    def test_bad_profile_cannot_escape_shared_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "DASHBOARD_PROFILE"):
                apply_machine_data(read={
                    "DASHBOARD_DATA": tmp, "DASHBOARD_PROFILE": "../outside"
                }.get, environ={})


if __name__ == "__main__":
    unittest.main()
