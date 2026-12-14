import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app import database, main, tracker


class TestWatchlistFeature(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "test_watchlist.db"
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

        # Seed a minimal save with 2 teams (team 10 = my team, team 20 = other team)
        # and 3 players (101 on my team, 201 & 202 on other team)
        with database.get_conn() as conn:
            conn.execute(
                "INSERT INTO saves (id, name, path, is_active, focus_team_id) VALUES (1, 'TEST.lg', 'C:/fake', 1, 10)"
            )
            conn.execute(
                "INSERT INTO leagues (save_id, league_id, name, abbr, tracked) VALUES (1, 100, 'MLB', 'MLB', 1)"
            )
            conn.execute(
                "INSERT INTO teams (save_id, team_id, league_id, name, abbr) VALUES (1, 10, 100, 'Seoul Yukis', 'SY')"
            )
            conn.execute(
                "INSERT INTO teams (save_id, team_id, league_id, name, abbr) VALUES (1, 20, 100, 'New York Yankees', 'NYY')"
            )
            conn.execute(
                "INSERT INTO players (save_id, player_id, name, position, current_team_id, league_id, is_retired) VALUES (1, 101, 'My Batter', 'LF', 10, 100, 0)"
            )
            conn.execute(
                "INSERT INTO players (save_id, player_id, name, position, current_team_id, league_id, is_retired) VALUES (1, 201, 'Other Star', 'RF', 20, 100, 0)"
            )
            conn.execute(
                "INSERT INTO players (save_id, player_id, name, position, current_team_id, league_id, is_retired) VALUES (1, 202, 'Other Bench', 'C', 20, 100, 0)"
            )
            # Games in 2046 so cur_season = 2046
            conn.execute(
                "INSERT INTO games (save_id, game_id, league_id, season, game_date, away_team_id, home_team_id, away_score, home_score, away_hits, home_hits, away_errors, home_errors, innings, is_postseason) "
                "VALUES (1, 1001, 100, 2046, '2046-06-01', 10, 20, 4, 3, 8, 7, 0, 1, 9, 0)"
            )
            # Season batting for 201 (approaching 300 career HR: baseline 270 + season 26 = 296)
            conn.execute(
                "INSERT INTO career_baseline_batting (save_id, player_id, league_id, max_season, g, ab, r, h, doubles, triples, hr, rbi, bb, k, sb) "
                "VALUES (1, 201, 100, 2045, 1000, 3800, 500, 1100, 200, 10, 270, 750, 400, 900, 50)"
            )
            conn.execute(
                "INSERT INTO player_season_batting (save_id, player_id, league_id, season, g, ab, r, h, doubles, triples, hr, rbi, bb, hbp, sf, k, sb) "
                "VALUES (1, 201, 100, 2046, 60, 220, 45, 70, 14, 1, 26, 65, 30, 2, 2, 50, 5)"
            )
            conn.execute(
                "INSERT INTO player_season_batting (save_id, player_id, league_id, season, g, ab, r, h, doubles, triples, hr, rbi, bb, hbp, sf, k, sb) "
                "VALUES (1, 101, 100, 2046, 55, 200, 30, 60, 10, 1, 10, 35, 20, 1, 1, 40, 3)"
            )
            # Milestone achieved by other-team player 201
            rule_row = conn.execute(
                "SELECT id FROM milestone_rules WHERE stat_type = 'batting' AND scope = 'career' AND stat_key = 'hr' AND threshold = 250 LIMIT 1"
            ).fetchone()
            if rule_row:
                conn.execute(
                    "INSERT INTO milestones_achieved (save_id, rule_id, player_id, team_id, league_id, season, game_id, achieved_date, value_before, value_after) "
                    "VALUES (1, ?, 201, 20, 100, 2046, 1001, '2046-06-01', 249, 250)",
                    (rule_row["id"],),
                )
            # League event for other-team player 201 and non-watched 202
            conn.execute(
                "INSERT INTO league_events (save_id, message_id, event_type, title, body, event_date, season, league_id, primary_player_id, primary_team_id, player_ids_json, team_ids_json) "
                "VALUES (1, 5001, 'signing', 'Other Star signs extension', 'Other Star signed with New York Yankees', '2046-06-02', 2046, 100, 201, 20, '[201]', '[20]')"
            )
            conn.execute(
                "INSERT INTO league_events (save_id, message_id, event_type, title, body, event_date, season, league_id, primary_player_id, primary_team_id, player_ids_json, team_ids_json) "
                "VALUES (1, 5002, 'signing', 'Other Bench signs deal', 'Other Bench signed with New York Yankees', '2046-06-02', 2046, 100, 202, 20, '[202]', '[20]')"
            )

        self.client = TestClient(main.app)

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self._tmp.cleanup()

    def test_watchlist_toggle_and_dashboard(self):
        # Initially empty
        r = self.client.get("/api/watchlist")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"player_ids": [], "count": 0})

        # Add other-team player 201
        r = self.client.post("/api/watchlist/toggle", json={"player_id": 201})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["is_watched"])
        self.assertEqual(r.json()["count"], 1)

        # Ensure org_player_favorites remains independent (empty)
        with database.get_conn() as conn:
            fav_cnt = conn.execute("SELECT COUNT(*) FROM org_player_favorites").fetchone()[0]
        self.assertEqual(fav_cnt, 0)

        # Player detail shows is_watched=True
        r = self.client.get("/api/players/201")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["player"]["is_watched"])

        # Dashboard watchlist includes other-team player with imminent 300 HR milestone & season summary
        r = self.client.get("/api/dashboard/watchlist")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["count"], 1)
        p = data["players"][0]
        self.assertEqual(p["player_id"], 201)
        self.assertTrue(p["is_other_team"])
        self.assertIsNotNone(p["imminent"])
        self.assertTrue(p["imminent"]["is_near"])
        self.assertEqual(p["imminent"]["remaining"], 4)
        self.assertIn("26HR", p["season_summary"])

        # Toggle off
        r = self.client.post("/api/watchlist/toggle", json={"player_id": 201})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["is_watched"])
        self.assertEqual(r.json()["count"], 0)

    def test_other_team_watched_included_in_team_scope_milestones_and_events(self):
        self.client.post("/api/watchlist/toggle", json={"player_id": 201})

        # Team-scoped unified milestones (team_id=10) still includes watched other-team player 201
        r = self.client.get("/api/milestones/unified", params={"team_id": 10})
        self.assertEqual(r.status_code, 200)
        items = r.json()["items"]
        pids = [it["player_id"] for it in items]
        self.assertIn(201, pids)
        for it in items:
            if it["player_id"] == 201:
                self.assertTrue(it["is_watched"])

        # Team-scoped countdowns includes watched other-team player 201
        r = self.client.get("/api/countdowns", params={"team_id": 10})
        self.assertEqual(r.status_code, 200)
        cds = r.json()["countdowns"]
        self.assertTrue(any(c["player_id"] == 201 and c["is_watched"] for c in cds))

        # Team-scoped events includes watched player 201's event (5001) but NOT unwatched other-team 202 (5002)
        r = self.client.get("/api/events", params={"team_id": 10})
        self.assertEqual(r.status_code, 200)
        evs = r.json()["events"]
        msg_ids = [e["message_id"] for e in evs]
        self.assertIn(5001, msg_ids)
        self.assertNotIn(5002, msg_ids)
        ev_5001 = next(e for e in evs if e["message_id"] == 5001)
        self.assertTrue(ev_5001["is_watched"])

        # watched_only=true in players returns only 201 even when team_id=10
        r = self.client.get("/api/players", params={"team_id": 10, "watched_only": "true"})
        self.assertEqual(r.status_code, 200)
        pls = r.json()["players"]
        self.assertEqual([p["player_id"] for p in pls], [201])
        self.assertTrue(pls[0]["is_watched"])

    def test_frontend_assets_contain_watchlist_ui(self):
        r_html = self.client.get("/")
        self.assertEqual(r_html.status_code, 200)
        self.assertIn("dashWatchlistPanel", r_html.text)
        self.assertIn("msWatchedOnlyCheck", r_html.text)
        self.assertIn("watchedOnlyCheck", r_html.text)
        self.assertIn("evWatchedOnlyCheck", r_html.text)

        r_js = self.client.get("/static/app.js")
        self.assertEqual(r_js.status_code, 200)
        self.assertIn("toggleWatchlistPlayer", r_js.text)
        self.assertIn("renderDashboardWatchlist", r_js.text)

        r_css = self.client.get("/static/styles.css")
        self.assertEqual(r_css.status_code, 200)
        self.assertIn(".row-watched", r_css.text)
        self.assertIn(".watchlist-panel", r_css.text)


if __name__ == "__main__":
    unittest.main()
