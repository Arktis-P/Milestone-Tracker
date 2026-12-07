import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import updater


class TestUpdaterLogic(unittest.TestCase):
    def setUp(self):
        updater._cached_check = None
        updater._cached_check_ts = 0.0
        updater._set_apply_state("idle", "", None)

    def test_semver_parsing_and_comparison(self):
        self.assertEqual(updater.parse_semver("0.1.0"), (0, 1, 0, 0))
        self.assertEqual(updater.parse_semver("0.1.0.2"), (0, 1, 0, 2))
        self.assertEqual(updater.parse_semver("v1.2.3"), (1, 2, 3, 0))
        self.assertEqual(updater.parse_semver("v2.0"), (2, 0, 0, 0))
        self.assertTrue(updater.is_newer_version("v0.2.0", "0.1.0.99"))
        self.assertTrue(updater.is_newer_version("0.1.0.2", "0.1.0.1"))
        self.assertTrue(updater.is_newer_version("0.1.0.1", "0.1.0"))
        self.assertTrue(updater.is_newer_version("1.0.0", "0.9.9.9"))
        self.assertFalse(updater.is_newer_version("0.1.0.1", "0.1.0.1"))
        self.assertFalse(updater.is_newer_version("0.1.0.0", "0.1.0.1"))

    def test_bump_version_rules(self):
        from tools import bump_version

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "VERSION").write_text("0.1.0\n", encoding="utf-8")
            old_v, new_v = bump_version.bump_version_file("build", root=root, sync=False)
            self.assertEqual(old_v, "0.1.0.0")
            self.assertEqual(new_v, "0.1.0.1")

            old_v, new_v = bump_version.bump_version_file("build", root=root, sync=False)
            self.assertEqual(old_v, "0.1.0.1")
            self.assertEqual(new_v, "0.1.0.2")

            old_v, new_v = bump_version.bump_version_file("patch", root=root, sync=False)
            self.assertEqual(old_v, "0.1.0.2")
            self.assertEqual(new_v, "0.1.1.1")

            old_v, new_v = bump_version.bump_version_file("minor", root=root, sync=False)
            self.assertEqual(old_v, "0.1.1.1")
            self.assertEqual(new_v, "0.2.0.1")

            old_v, new_v = bump_version.bump_version_file("major", root=root, sync=False)
            self.assertEqual(old_v, "0.2.0.1")
            self.assertEqual(new_v, "1.0.0.1")

    def test_runtime_vs_source_path_classification(self):
        self.assertTrue(updater._is_runtime_or_cache_path("__pycache__/run.cpython-310.pyc"))
        self.assertTrue(updater._is_runtime_or_cache_path("app/__pycache__/main.cpython-310.pyc"))
        self.assertTrue(updater._is_runtime_or_cache_path("data/milestone_tracker.db"))
        self.assertTrue(updater._is_runtime_or_cache_path("data/tracker.log"))
        self.assertTrue(updater._is_runtime_or_cache_path("data/unlocalized_names.csv"))
        self.assertFalse(updater._is_runtime_or_cache_path("app/main.py"))
        self.assertFalse(updater._is_runtime_or_cache_path("web/app.js"))
        self.assertFalse(updater._is_runtime_or_cache_path("run.py"))

    def test_check_for_updates_detects_github_release(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "VERSION").write_text("0.1.0\n", encoding="utf-8")
            fake_release = {
                "tag_name": "v0.2.0",
                "target_commitish": "main",
                "name": "v0.2.0 Release",
                "body": "Added auto-update support",
                "html_url": "https://github.com/Arktis-P/Milestone-Tracker/releases/tag/v0.2.0",
                "published_at": "2026-12-06T12:00:00Z",
            }
            with patch.object(updater, "_is_git_repo", return_value=False), patch.object(
                updater, "_fetch_latest_github_release", return_value=fake_release
            ):
                res = updater.check_for_updates(force=True, root=root)
                self.assertTrue(res["update_available"])
                self.assertEqual(res["latest_version"], "0.2.0")
                self.assertEqual(res["source"], "github_release")
                self.assertTrue(res["can_auto_update"])

    def test_check_for_updates_detects_git_origin_main_behind(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "VERSION").write_text("0.1.0\n", encoding="utf-8")
            fake_git_info = {
                "is_git_repo": True,
                "branch": "main",
                "current_commit": "aaaa111",
                "current_commit_full": "aaaa111" * 5,
                "remote_url": "https://github.com/Arktis-P/Milestone-Tracker.git",
            }
            fake_remote = {
                "ok": True,
                "behind_count": 2,
                "ahead_count": 0,
                "remote_commit": "bbbb222",
                "remote_commit_full": "bbbb222" * 5,
                "commit_summary": "feat: new feature",
                "commit_date": "2026-12-06T13:00:00+09:00",
                "latest_tag": "",
                "error": None,
            }
            with patch.object(updater, "_get_git_info", return_value=fake_git_info), patch.object(
                updater, "_fetch_latest_github_release", return_value=None
            ), patch.object(updater, "_check_git_origin_main", return_value=fake_remote):
                res = updater.check_for_updates(force=True, root=root)
                self.assertTrue(res["update_available"])
                self.assertEqual(res["behind_count"], 2)
                self.assertEqual(res["latest_commit"], "bbbb222")
                self.assertEqual(res["source"], "git_main")
                self.assertTrue(res["can_auto_update"])

    def test_build_relaunch_command_prefers_native_launcher_env(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_exe = root / "Milestone Tracker.exe"
            fake_exe.write_bytes(b"MZ")
            with patch.dict(os.environ, {updater.LAUNCHER_EXE_ENV: str(fake_exe)}):
                cmd = updater.build_relaunch_command(root=root)
                self.assertEqual(cmd, [str(fake_exe)])

    def test_build_relaunch_command_browser_mode_adds_restarted_flag(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_args = list(updater._relaunch_args)
            try:
                updater._relaunch_args = ["--browser"]
                with patch.dict(os.environ, {updater.LAUNCHER_EXE_ENV: ""}):
                    cmd = updater.build_relaunch_command(root=root)
                    self.assertIn("--browser", cmd)
                    self.assertIn("--restarted", cmd)
            finally:
                updater._relaunch_args = old_args

    def test_git_update_preserves_user_sqlite_db(self):
        """End-to-end local git repo test: origin/main advances while user DB is preserved."""
        with TemporaryDirectory() as tmp:
            work = Path(tmp) / "repo"
            work.mkdir()

            def git(*args: str):
                proc = subprocess.run(
                    ["git", *args],
                    cwd=str(work),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    check=False,
                )
                if proc.returncode != 0:
                    raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr}")
                return proc.stdout.strip()

            git("init", "-b", "main")
            git("config", "user.email", "test@example.com")
            git("config", "user.name", "Test")

            # Initial commit v0.1.0
            (work / "VERSION").write_text("0.1.0\n", encoding="utf-8")
            (work / "data").mkdir()
            (work / "data" / "milestone_tracker.db").write_bytes(b"INITIAL_DB")
            git("add", ".")
            git("commit", "-m", "initial")
            initial_sha = git("rev-parse", "HEAD")

            # Create a "remote" v0.2.0 commit on refs/remotes/origin/main, then reset HEAD back to v0.1.0
            (work / "VERSION").write_text("0.2.0\n", encoding="utf-8")
            (work / "data" / "milestone_tracker.db").write_bytes(b"REMOTE_EMPTY_DB")
            git("add", ".")
            git("commit", "-m", "release v0.2.0")
            remote_sha = git("rev-parse", "HEAD")
            git("update-ref", "refs/remotes/origin/main", remote_sha)
            git("reset", "--hard", initial_sha)

            # User plays games -> local DB is modified
            (work / "data" / "milestone_tracker.db").write_bytes(b"USER_SAVED_PROGRESS_2027")

            real_run = updater._run_subprocess

            def fake_run(cmd, cwd=updater.ROOT_DIR, timeout=20.0, **kwargs):
                if cmd[:2] == ["git", "fetch"]:
                    return 0, "", ""
                return real_run(cmd, cwd=cwd, timeout=timeout, **kwargs)

            with patch.object(updater, "_fetch_latest_github_release", return_value=None), patch.object(
                updater, "_run_subprocess", side_effect=fake_run
            ):
                res = updater.apply_update_and_restart(root=work, restart=False)

            self.assertTrue(res["ok"], msg=res)
            self.assertTrue(res["updated"])
            self.assertEqual(res["previous_version"], "0.1.0")
            self.assertEqual(res["new_version"], "0.2.0")
            self.assertEqual((work / "VERSION").read_text(encoding="utf-8").strip(), "0.2.0")
            # User DB must be 100% preserved!
            self.assertEqual((work / "data" / "milestone_tracker.db").read_bytes(), b"USER_SAVED_PROGRESS_2027")
            # Pre-update backup file should exist in backup/
            self.assertTrue(Path(res["backup_path"]).exists())

    def test_find_setup_installer_asset(self):
        rel = {
            "assets": [
                {"name": "README.txt", "browser_download_url": "https://example.com/README.txt"},
                {"name": "Milestone-Tracker-Setup.exe", "browser_download_url": "https://example.com/Setup.exe"},
            ]
        }
        asset = updater._find_setup_installer_asset(rel)
        self.assertIsNotNone(asset)
        self.assertEqual(asset["name"], "Milestone-Tracker-Setup.exe")
        self.assertIsNone(updater._find_setup_installer_asset({"assets": [{"name": "source.zip"}]}))


if __name__ == "__main__":
    unittest.main()
