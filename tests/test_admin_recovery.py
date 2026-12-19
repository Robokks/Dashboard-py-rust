import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from desktop.configuration.data_layout import DataLayout
from desktop.security.auth import Accounts, ROLE_DEFAULTS
from desktop.security.project_lock import ProjectLock
from desktop.security import reset_admin as recovery


def reset(layout, password="new-test-password", confirmation="new-test-password"):
    with patch.object(recovery, "windows_admin", return_value=True), patch.object(
        recovery, "windows_identity", return_value="Windows:TestAdmin"
    ):
        return recovery.reset_existing_admin(layout.root, password, confirmation)


class RecoveryTests(unittest.TestCase):
    def project(self, mode):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "project"
        root.mkdir()
        layout = DataLayout.open(root, mode)
        with patch.dict("os.environ", {"DASHBOARD_BOOTSTRAP_PASSWORD": "old-test-password"}):
            users = Accounts(layout.folder("security"))
        users.put("operator", "operator-test-password", "Operator", sorted(ROLE_DEFAULTS["Operator"]))
        (layout.folder("security") / "initial-admin-password.txt").write_text("old-test-password")
        (layout.folder("database") / "reports.sqlite").write_bytes(b"existing report")
        return layout

    def test_reset_preserves_users_and_data(self):
        for mode in ("legacy", "organized"):
            with self.subTest(mode=mode):
                project = self.project(mode)
                store = project.folder("security") / "accounts.json"
                before = json.loads(store.read_text())
                existing = Accounts(project.folder("security"), bootstrap=False)
                session = existing.login("admin", "old-test-password")
                self.assertTrue(session)
                self.assertTrue(reset(project))
                after = json.loads(store.read_text())
                self.assertEqual(after["operator"], before["operator"])
                self.assertNotEqual(after["admin"]["hash"], before["admin"]["hash"])
                self.assertNotEqual(after["admin"]["salt"], before["admin"]["salt"])
                self.assertIsNone(existing.identify(session))
                self.assertIsNone(existing.login("admin", "old-test-password"))
                self.assertTrue(existing.login("admin", "new-test-password"))
                self.assertTrue(existing.login("operator", "operator-test-password"))
                self.assertEqual((project.folder("security") / "initial-admin-password.txt").read_text(), "old-test-password")
                self.assertEqual((project.folder("database") / "reports.sqlite").read_bytes(), b"existing report")
                audit = (project.folder("audit") / "audit.jsonl").read_text()
                self.assertIn("admin_password_reset_completed", audit)
                self.assertNotIn("new-test-password", audit)

    def test_denied_and_busy_do_not_change_store(self):
        for mode in ("legacy", "organized"):
            with self.subTest(mode=mode):
                project = self.project(mode)
                store = project.folder("security") / "accounts.json"
                before = store.read_bytes()
                with patch.object(recovery, "windows_admin", return_value=False):
                    with self.assertRaises(PermissionError):
                        recovery.reset_existing_admin(project.root, "new-test-password", "new-test-password")
                with self.assertRaisesRegex(ValueError, "Passwords do not match"):
                    reset(project, confirmation="different-password")
                lock = ProjectLock(project.root)
                lock.acquire()
                try:
                    with self.assertRaisesRegex(RuntimeError, "already open"):
                        reset(project)
                finally:
                    lock.close()
                self.assertEqual(store.read_bytes(), before)

    def test_refuse_missing_account_store(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaisesRegex(ValueError, "No existing accounts"):
                reset(DataLayout(root, False))
            self.assertFalse((root / "accounts.json").exists())

    def test_audit_failure_after_reset_is_reported(self):
        project = self.project("organized")
        from desktop.security.audit import Audit
        original = Audit.add
        def add(self, actor, action, detail):
            if action.endswith("_completed"):
                raise OSError("disk unavailable")
            original(self, actor, action, detail)
        with patch.object(Audit, "add", add):
            self.assertFalse(reset(project))
        self.assertTrue(Accounts(project.folder("security"), bootstrap=False).login("admin", "new-test-password"))


if __name__ == "__main__":
    unittest.main()
