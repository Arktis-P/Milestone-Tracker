import sqlite3
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.database import init_db
from app.main import _compute_step_milestone_bar
from app.tracker import reconcile_player_teams


class TestTeamSyncAndSeasonBars(unittest.TestCase):
    def _setup_test_db(self, tmp_dir: Path) -> sqlite3.Connection:
        db_path = tmp_dir / "test_tracker.db"
        init_db(db_path)
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        conn.execute(
            "INSERT INTO saves (id, name, path, is_active, focus_team_id) VALUES (1, 'test.lg', 'C:/test.lg', 1, 10)"
        )
        conn.execute(
            "INSERT INTO leagues (save_id, league_id, name, abbr, tracked) VALUES (1, 100, 'Major League Baseball', 'MLB', 1)"
        )
        conn.execute("INSERT INTO teams (save_id, team_id, league_id, name) VALUES (1, 10, 100, 'Los Angeles Dodgers')")
        conn.execute("INSERT INTO teams (save_id, team_id, league_id, name) VALUES (1, 20, 100, 'New York Yankees')")
        conn.execute("INSERT INTO teams (save_id, team_id, league_id, name) VALUES (1, 30, 100, 'Boston Red Sox')")
        return conn

    def test_reconcile_player_teams_trade_signing_box_and_export(self):
        with TemporaryDirectory() as tmp:
            conn = self._setup_test_db(Path(tmp))
            try:
                for pid, name, tid in (
                    (1, "John Doe", 10),
                    (2, "Mike Smith", 20),
                    (3, "Alex Lee", 30),
                    (4, "Chris Park", 10),
                    (5, "Sam Kim", 10),
                ):
                    conn.execute(
                        "INSERT INTO players (save_id, player_id, name, current_team_id, league_id, position) VALUES (1, ?, ?, ?, 100, 'RF')",
                        (pid, name, tid),
                    )

                conn.execute(
                    """INSERT INTO games (save_id, game_id, league_id, game_date, season, away_team_id, home_team_id,
                       away_score, home_score, away_hits, home_hits, away_errors, home_errors, innings)
                       VALUES (1, 101, 100, '2026-07-01', 2026, 10, 20, 3, 2, 7, 5, 0, 0, 9)"""
                )
                conn.execute(
                    """INSERT INTO games (save_id, game_id, league_id, game_date, season, away_team_id, home_team_id,
                       away_score, home_score, away_hits, home_hits, away_errors, home_errors, innings)
                       VALUES (1, 102, 100, '2026-07-10', 2026, 10, 30, 4, 1, 8, 4, 0, 0, 9)"""
                )
                conn.execute(
                    "INSERT INTO game_batting (save_id, game_id, player_id, team_id, league_id, season, game_date, ab, h) VALUES (1, 101, 1, 10, 100, 2026, '2026-07-01', 4, 1)"
                )
                conn.execute(
                    "INSERT INTO game_batting (save_id, game_id, player_id, team_id, league_id, season, game_date, ab, h) VALUES (1, 101, 2, 20, 100, 2026, '2026-07-01', 4, 2)"
                )
                conn.execute(
                    "INSERT INTO game_batting (save_id, game_id, player_id, team_id, league_id, season, game_date, ab, h) VALUES (1, 102, 3, 10, 100, 2026, '2026-07-10', 3, 1)"
                )
                conn.execute(
                    "INSERT INTO game_batting (save_id, game_id, player_id, team_id, league_id, season, game_date, ab, h) VALUES (1, 101, 4, 10, 100, 2026, '2026-05-01', 2, 0)"
                )
                conn.execute(
                    "INSERT INTO game_batting (save_id, game_id, player_id, team_id, league_id, season, game_date, ab, h) VALUES (1, 101, 5, 10, 100, 2026, '2026-07-01', 4, 1)"
                )
                conn.execute(
                    "INSERT INTO player_season_batting (save_id, player_id, league_id, season, g, ab, h) VALUES (1, 5, 100, 2026, 5, 20, 6)"
                )
                conn.execute(
                    "INSERT INTO export_season_batting (save_id, player_id, league_id, season, team_id, g, pa, ab, h) VALUES (1, 5, 100, 2026, 30, 8, 32, 30, 9)"
                )

                # Trade on 2026-07-15: Dodgers send John Doe -> Yankees, Yankees send Mike Smith -> Dodgers
                conn.execute(
                    """INSERT INTO league_events
                       (save_id, message_id, event_type, title, body, event_date, season, league_id, primary_player_id, primary_team_id)
                       VALUES (1, 500, 'trade', 'Dodgers, Yankees Complete Trade',
                               'The Los Angeles Dodgers have sent 28-year old RF John Doe to the New York Yankees in exchange for 27-year old RF Mike Smith.',
                               '2026-07-15', 2026, 100, 1, 10)"""
                )
                # Older signing on 2026-06-01 -> Red Sox (must not override 2026-07-10 box score for Dodgers)
                conn.execute(
                    """INSERT INTO league_events
                       (save_id, message_id, event_type, title, body, event_date, season, league_id, primary_player_id, primary_team_id)
                       VALUES (1, 400, 'signing', 'Red Sox Sign Alex Lee',
                               'The Boston Red Sox have signed Alex Lee to a 1-year contract worth $5,000,000.',
                               '2026-06-01', 2026, 100, 3, 30)"""
                )

                updated = reconcile_player_teams(conn, 1)
                self.assertGreaterEqual(updated, 3)

                teams = {
                    r["player_id"]: r["current_team_id"]
                    for r in conn.execute("SELECT player_id, current_team_id FROM players WHERE save_id = 1")
                }
                self.assertEqual(teams[1], 20)  # traded Dodgers -> Yankees
                self.assertEqual(teams[2], 10)  # traded Yankees -> Dodgers
                self.assertEqual(teams[3], 10)  # newer box score beats older signing
                self.assertEqual(teams[4], 10)  # keeps most recent team
                self.assertEqual(teams[5], 30)  # newer export with more games updates team
            finally:
                conn.close()

    def test_step_milestone_bar_progression(self):
        rules = [
            (150, "common", "시즌 150안타"),
            (200, "epic", "시즌 200안타"),
            (250, "legendary", "시즌 250안타"),
            (300, "legendary", "시즌 300+안타"),
        ]

        b1 = _compute_step_milestone_bar(120.0, 120, rules, "120")
        self.assertEqual(b1["floor"], 0)
        self.assertEqual(b1["target"], 150)
        self.assertEqual(b1["pct"], 80.0)
        self.assertIsNone(b1["achieved"])

        b2 = _compute_step_milestone_bar(150.0, 150, rules, "150")
        self.assertEqual(b2["floor"], 150)
        self.assertEqual(b2["target"], 200)
        self.assertEqual(b2["pct"], 0.0)
        self.assertEqual(b2["achieved"], 150)

        b3 = _compute_step_milestone_bar(165.0, 165, rules, "165")
        self.assertEqual(b3["floor"], 150)
        self.assertEqual(b3["target"], 200)
        self.assertEqual(b3["pct"], 30.0)
        self.assertEqual(b3["achieved"], 150)
        self.assertEqual(b3["target_tier"], "epic")
        self.assertFalse(b3["maxed"])

        b4 = _compute_step_milestone_bar(310.0, 310, rules, "310")
        self.assertEqual(b4["achieved"], 300)
        self.assertEqual(b4["pct"], 100.0)
        self.assertTrue(b4["maxed"])


if __name__ == "__main__":
    unittest.main()
