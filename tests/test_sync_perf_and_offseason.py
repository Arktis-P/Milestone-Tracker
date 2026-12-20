import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app import database, main, tracker


def _write_fake_world_dat(path: Path, g_year: int, g_month: int, g_day: int) -> None:
    buf = bytearray(128)
    buf[0:5] = b"\x00OOTP"
    buf[25:34] = b"world.dat"
    struct.pack_into("<3i", buf, 75, g_day, g_month, g_year)
    struct.pack_into("<6i", buf, 87, 17, 12, 2026, 1, 0, 0)
    path.write_bytes(bytes(buf))


class TestSyncPerfAndOffseason(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "test_sync.db"
        self.save_dir = self.root / "TEST_SAVE.lg"
        (self.save_dir / "news" / "html" / "box_scores").mkdir(parents=True, exist_ok=True)
        (self.save_dir / "messages").mkdir(parents=True, exist_ok=True)
        database.init_db(self.db_path)

        orig_get_conn = database.get_conn
        db_p = self.db_path
        self._patches = [
            mock.patch.object(database, "get_conn", side_effect=lambda *a, **kw: orig_get_conn(db_p)),
            mock.patch.object(main, "get_conn", side_effect=lambda *a, **kw: orig_get_conn(db_p)),
            mock.patch.object(tracker, "get_conn", side_effect=lambda *a, **kw: orig_get_conn(db_p)),
        ]
        for p in self._patches:
            p.start()

        tracker._invalidate_scan_caches()

        with database.get_conn() as conn:
            conn.execute(
                "INSERT INTO saves (id, name, path, is_active) VALUES (1, 'TEST_SAVE.lg', ?, 1)",
                (str(self.save_dir),),
            )
            conn.execute(
                "INSERT INTO leagues (save_id, league_id, name, abbr, tracked) VALUES (1, 203, 'MAJOR LEAGUE BASEBALL', 'MLB', 1)"
            )
            conn.execute(
                "INSERT INTO teams (save_id, team_id, league_id, name, abbr) VALUES (1, 10, 203, 'Boston Red Sox', 'BOS')"
            )
            conn.execute(
                "INSERT INTO teams (save_id, team_id, league_id, name, abbr) VALUES (1, 20, 203, 'New York Yankees', 'NYY')"
            )
            conn.execute(
                "INSERT INTO players (save_id, player_id, name, position, current_team_id, league_id, is_retired) "
                "VALUES (1, 101, 'Star Slugger', 'RF', 10, 203, 0)"
            )
            # Career baseline: 98 HR prior to 2052
            conn.execute(
                "INSERT INTO career_baseline_batting (save_id, player_id, league_id, max_season, g, ab, r, h, doubles, triples, hr, rbi, bb, k, sb) "
                "VALUES (1, 101, 203, 2051, 300, 1100, 150, 300, 60, 5, 98, 250, 100, 200, 10)"
            )
            # 2052 game: 1 HR (career 99)
            conn.execute(
                "INSERT INTO games (save_id, game_id, league_id, season, game_date, away_team_id, home_team_id, away_score, home_score, away_hits, home_hits, away_errors, home_errors, innings, is_postseason) "
                "VALUES (1, 1, 203, 2052, '2052-09-25', 10, 20, 5, 2, 10, 6, 0, 0, 9, 0)"
            )
            conn.execute(
                "INSERT INTO game_batting (save_id, game_id, player_id, team_id, league_id, season, game_date, is_starter, batting_order, position, ab, r, h, doubles, triples, hr, rbi, bb, k, sb, hbp, sf) "
                "VALUES (1, 1, 101, 10, 203, 2052, '2052-09-25', 1, 3, 'RF', 4, 1, 2, 0, 0, 1, 2, 0, 0, 0, 0, 0)"
            )
            # 2053 game: 2 HR + 4 H (career 101 -> crosses 100 HR career milestone & 4-hit game feat!)
            conn.execute(
                "INSERT INTO games (save_id, game_id, league_id, season, game_date, away_team_id, home_team_id, away_score, home_score, away_hits, home_hits, away_errors, home_errors, innings, is_postseason) "
                "VALUES (1, 2, 203, 2053, '2053-04-05', 10, 20, 8, 3, 12, 7, 0, 0, 9, 0)"
            )
            conn.execute(
                "INSERT INTO game_batting (save_id, game_id, player_id, team_id, league_id, season, game_date, is_starter, batting_order, position, ab, r, h, doubles, triples, hr, rbi, bb, k, sb, hbp, sf) "
                "VALUES (1, 2, 101, 10, 203, 2053, '2053-04-05', 1, 3, 'RF', 5, 2, 4, 0, 0, 2, 4, 0, 0, 0, 0, 0)"
            )

    def tearDown(self):
        for p in self._patches:
            p.stop()
        tracker._invalidate_scan_caches()
        self._tmp.cleanup()

    def test_incremental_milestone_recalc_matches_full_recalc(self):
        # 1. Full recalc baseline
        total_full = tracker.recalculate_milestones(1)
        self.assertGreater(total_full, 0)
        with database.get_conn() as conn:
            full_ms = sorted(
                tuple(r)
                for r in conn.execute(
                    "SELECT rule_id, player_id, season, game_id, value_before, value_after FROM milestones_achieved WHERE save_id = 1"
                )
            )
            full_feats = sorted(
                tuple(r)
                for r in conn.execute(
                    "SELECT feat_type, game_id, player_id FROM special_feats WHERE save_id = 1"
                )
            )

        # 2. Incremental recalc for season 2053 / game 2 only
        total_inc = tracker.recalculate_milestones(1, incremental_seasons={2053}, incremental_game_ids={2})
        self.assertEqual(total_inc, total_full)
        with database.get_conn() as conn:
            inc_ms = sorted(
                tuple(r)
                for r in conn.execute(
                    "SELECT rule_id, player_id, season, game_id, value_before, value_after FROM milestones_achieved WHERE save_id = 1"
                )
            )
            inc_feats = sorted(
                tuple(r)
                for r in conn.execute(
                    "SELECT feat_type, game_id, player_id FROM special_feats WHERE save_id = 1"
                )
            )
        self.assertEqual(inc_ms, full_ms)
        self.assertEqual(inc_feats, full_feats)

    def test_sync_save_skips_unchanged_untracked_boxes_and_early_exits(self):
        # Put a minor-league HTML box score in box_scores/
        minor_box = self.save_dir / "news" / "html" / "box_scores" / "game_box_999.html"
        minor_box.write_text(
            '<html><head><title>PCL Box Score 04/05/2053</title></head>'
            '<body><a href="../leagues/league_205_home.html"></a>'
            '<div class="reptitle">PACIFIC COAST LEAGUE</div></body></html>',
            encoding="utf-8",
        )
        # First sync classifies league 205 as untracked and caches its mtime
        r1 = tracker.sync_save(1)
        self.assertEqual(r1["new_games"], 0)
        self.assertEqual(r1["skipped_untracked_games"], 1)
        self.assertIn((1, "game_box_999.html", False), tracker._SKIPPED_BOX_MTIME_CACHE)

        # Second sync must skip opening the file and exit early without calling recalculate_milestones
        with mock.patch.object(tracker, "recalculate_milestones") as m_recalc:
            r2 = tracker.sync_save(1)
            self.assertEqual(r2["skipped_untracked_games"], 1)
            m_recalc.assert_not_called()

    def test_offseason_export_reminder_detected_via_korean_news_and_world_date(self):
        # Mark 2053 as having a postseason game on Oct 15 (still in playoffs, not yet finished)
        with database.get_conn() as conn:
            conn.execute(
                "INSERT INTO games (save_id, game_id, league_id, season, game_date, away_team_id, home_team_id, away_score, home_score, away_hits, home_hits, away_errors, home_errors, innings, is_postseason) "
                "VALUES (1, 3, 203, 2053, '2053-10-15', 10, 20, 4, 2, 8, 5, 0, 0, 9, 1)"
            )
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('export_max_season_1_203', '2052')"
            )
        _write_fake_world_dat(self.save_dir / "world.dat", 2053, 10, 15)

        client = TestClient(main.app)

        # Mid-playoffs (Oct 15, no WS championship / offseason event): should NOT prompt yet
        st_mid = client.get("/api/status").json()
        self.assertEqual(st_mid["counts"]["unverified_completed_seasons"], [])

        # Case A: Late-Oct Korean World Series championship event (Oct 22) -> SHOULD prompt immediately
        with database.get_conn() as conn:
            conn.execute(
                "INSERT INTO league_events (save_id, message_id, event_type, title, body, event_date, season, league_id) "
                "VALUES (1, 5001, 'championship', '보스턴 레드삭스, 2053 월드시리즈 우승!', '우승 확정', '2053-10-22', 2053, 203)"
            )
        st_ws = client.get("/api/status").json()
        unv_ws = st_ws["counts"]["unverified_completed_seasons"]
        self.assertEqual(len(unv_ws), 1)
        self.assertEqual(unv_ws[0]["season"], 2053)

        # Case B: Remove the event, but advance world.dat to Nov 3 -> SHOULD prompt via world_date
        with database.get_conn() as conn:
            conn.execute("DELETE FROM league_events WHERE save_id = 1")
        _write_fake_world_dat(self.save_dir / "world.dat", 2053, 11, 3)
        st_nov = client.get("/api/status").json()
        unv_nov = st_nov["counts"]["unverified_completed_seasons"]
        self.assertEqual(len(unv_nov), 1)
        self.assertEqual(unv_nov[0]["season"], 2053)

        # Case C: Ignored "오프시즌 시작" message in messages/ sets offseason_detected flag and prompts even before Nov 1
        _write_fake_world_dat(self.save_dir / "world.dat", 2053, 10, 26)
        (self.save_dir / "messages" / "message7001.txt").write_text(
            "MLB 뉴스: 오프시즌 시작\n2053년 10월 26일 오프시즌이 시작되었습니다.",
            encoding="utf-8",
        )
        tracker.sync_save(1)
        st_off_msg = client.get("/api/status").json()
        unv_off = st_off_msg["counts"]["unverified_completed_seasons"]
        self.assertEqual(len(unv_off), 1)
        self.assertEqual(unv_off[0]["season"], 2053)

    def test_frontend_export_verify_uses_direct_handler_and_syncs_state(self):
        js_src = (Path(__file__).resolve().parent.parent / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("async function executeExportVerify(", js_src)
        self.assertIn("function _syncExportVerifyButtons()", js_src)
        self.assertIn("isVerifyingExport: false", js_src)
        # Ensure runExportVerify no longer proxies through a potentially-disabled btn.click()
        start = js_src.index("function runExportVerify(")
        snippet = js_src[start : start + 180]
        self.assertIn("executeExportVerify(", snippet)
        self.assertNotIn(".click()", snippet)


if __name__ == "__main__":
    unittest.main()
