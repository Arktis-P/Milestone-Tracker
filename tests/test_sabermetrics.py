import struct
import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch

from app.database import get_conn, init_db
from app.parsers.exports import parse_batting_export, parse_pitching_export
from app.parsers.parks import compute_composite_run_pf, parse_parks_dat
from app.sabermetrics import (
    calc_batting_advanced,
    calc_pitching_advanced,
    compute_and_store_league_contexts,
    get_player_season_park_factors,
    get_sabermetrics_status,
    load_league_contexts,
    sync_season_park_factors,
)
from app.tracker import backfill_export_war_and_ibb


def _build_synthetic_parks_dat(path: Path, parks: list[tuple[str, tuple[float, ...]]]) -> None:
    """Builds a minimal valid OOTP parks.dat binary file for testing."""
    buf = bytearray(b"\x00OOTP\x1b\x00\x00\x00" + b"\x00" * 16 + b"parks.dat" + b"\x00" * 110)
    for name, pfs in parks:
        buf.extend(struct.pack("<8d", *pfs))
        buf.extend(b"\x00" * 52)  # weather/temp padding
        # 7 pairs of (distance, wall_height)
        for dist, h in [(330, 10), (365, 10), (390, 10), (405, 12), (390, 10), (365, 10), (330, 10)]:
            buf.extend(struct.pack("<2h", dist, h))
        nb = name.encode("utf-8")
        buf.extend(struct.pack("<I", len(nb)) + nb)
        buf.extend(b"\x00" * 32)
    path.write_bytes(bytes(buf))


class TestSabermetrics(unittest.TestCase):
    def test_parse_parks_dat_and_composite_pf(self):
        with tempfile.TemporaryDirectory() as td:
            pdat = Path(td) / "parks.dat"
            _build_synthetic_parks_dat(
                pdat,
                [
                    ("Coors Field", (1.0735, 1.08, 1.07, 1.08, 1.35, 1.0725, 1.09, 1.04)),
                    ("Neutral Park", (1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0)),
                ],
            )
            parsed = parse_parks_dat(pdat)
            by_name = {p["park_name"]: p for p in parsed}
            self.assertIn("Coors Field", by_name)
            self.assertIn("Neutral Park", by_name)
            self.assertAlmostEqual(by_name["Coors Field"]["avg_pf"], 1.0735, places=4)
            self.assertAlmostEqual(by_name["Coors Field"]["hr_pf"], 1.0725, places=4)
            self.assertAlmostEqual(by_name["Neutral Park"]["run_pf"], 1.0, places=4)
            self.assertGreater(by_name["Coors Field"]["run_pf"], 1.05)
            self.assertAlmostEqual(compute_composite_run_pf(1.0, 1.0, 1.0, 1.0), 1.0, places=4)

    def test_day0_new_save_and_midseason_tracking(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            db_path = tmp / "test.db"
            save_dir = tmp / "TestSave.lg"
            save_dir.mkdir()
            _build_synthetic_parks_dat(
                save_dir / "parks.dat",
                [
                    ("Hitter Haven", (1.12, 1.12, 1.12, 1.15, 1.10, 1.25, 1.25, 1.25)),
                    ("Pitcher Dome", (0.92, 0.92, 0.92, 0.90, 0.90, 0.85, 0.85, 0.85)),
                ],
            )

            init_db(db_path)
            with get_conn(db_path) as conn:
                sid = conn.execute(
                    "INSERT INTO saves (name, path, is_active) VALUES ('TestSave.lg', ?, 1)",
                    (str(save_dir),),
                ).lastrowid
                conn.execute("INSERT INTO leagues (save_id, league_id, name, abbr, tracked) VALUES (?, 203, 'MLB', 'MLB', 1)", (sid,))

                # Day 0 (0 games): parks.dat snapshot should still be written for current season
                res0 = sync_season_park_factors(conn, sid, save_dir, current_season_hint=2026)
                self.assertEqual(res0["pf_source"], "parks_dat")
                self.assertEqual(res0["parks_count"], 2)

                # Simulate mid-season games across two ballparks
                for gid in range(1, 21):
                    bp = "Hitter Haven" if gid <= 10 else "Pitcher Dome"
                    conn.execute(
                        """INSERT INTO games
                           (save_id, game_id, league_id, game_date, season, away_team_id, home_team_id,
                            away_score, home_score, away_hits, home_hits, away_errors, home_errors, innings, ballpark, is_postseason)
                           VALUES (?, ?, 203, ?, 2026, 1, 2, 4, 5, 8, 9, 0, 0, 9, ?, 0)""",
                        (sid, gid, f"2026-04-{gid:02d}", bp),
                    )
                    # Player 101: elite hitter playing at Hitter Haven (gid 1..10)
                    # Player 102: league-average hitter playing at Pitcher Dome (gid 11..20)
                    if gid <= 10:
                        conn.execute(
                            """INSERT INTO game_batting
                               (save_id, game_id, player_id, team_id, league_id, season, game_date, ab, r, h, doubles, triples, hr, rbi, bb, hbp, sf, k, sb)
                               VALUES (?, ?, 101, 2, 203, 2026, ?, 4, 2, 2, 1, 0, 1, 2, 1, 0, 0, 1, 0)""",
                            (sid, gid, f"2026-04-{gid:02d}"),
                        )
                        conn.execute(
                            """INSERT INTO game_pitching
                               (save_id, game_id, player_id, team_id, league_id, season, game_date, outs, h, r, er, bb, hbp, k, hr)
                               VALUES (?, ?, 201, 2, 203, 2026, ?, 18, 5, 2, 2, 1, 0, 7, 0)""",
                            (sid, gid, f"2026-04-{gid:02d}"),
                        )
                    else:
                        conn.execute(
                            """INSERT INTO game_batting
                               (save_id, game_id, player_id, team_id, league_id, season, game_date, ab, r, h, doubles, triples, hr, rbi, bb, hbp, sf, k, sb)
                               VALUES (?, ?, 102, 1, 203, 2026, ?, 4, 0, 1, 0, 0, 0, 0, 0, 0, 0, 2, 0)""",
                            (sid, gid, f"2026-04-{gid:02d}"),
                        )
                        conn.execute(
                            """INSERT INTO game_pitching
                               (save_id, game_id, player_id, team_id, league_id, season, game_date, outs, h, r, er, bb, hbp, k, hr)
                               VALUES (?, ?, 202, 1, 203, 2026, ?, 18, 9, 5, 5, 3, 0, 3, 2)""",
                            (sid, gid, f"2026-04-{gid:02d}"),
                        )

                n_ctx = compute_and_store_league_contexts(conn, sid)
                self.assertEqual(n_ctx, 1)

                ctxs = load_league_contexts(conn, sid)
                ctx = ctxs[(203, 2026)]
                # Dynamic FIP constant should align lg_fip with lg_era
                self.assertAlmostEqual(ctx["lg_fip"], ctx["lg_era"], places=2)

                bat_pfs = get_player_season_park_factors(conn, sid, 203, 2026, is_pitching=False)
                self.assertGreater(bat_pfs[101], 1.10)
                self.assertLess(bat_pfs[102], 0.95)

                adv101 = calc_batting_advanced(
                    {"ab": 40, "h": 20, "doubles": 10, "triples": 0, "hr": 10, "bb": 10, "hbp": 0, "sf": 0, "pa": 50},
                    ctx,
                    park_pf=bat_pfs[101],
                )
                adv102 = calc_batting_advanced(
                    {"ab": 40, "h": 10, "doubles": 0, "triples": 0, "hr": 0, "bb": 0, "hbp": 0, "sf": 0, "pa": 40},
                    ctx,
                    park_pf=bat_pfs[102],
                )
                self.assertGreater(adv101["wrc_plus"], 150)
                self.assertLess(adv102["wrc_plus"], 100)

                # Pitcher 201 (3.00 ERA in Hitter Haven) should have much lower ERA- and FIP- than 202
                pit_pfs = get_player_season_park_factors(conn, sid, 203, 2026, is_pitching=True)
                p201 = calc_pitching_advanced({"outs": 180, "er": 20, "hr": 0, "bb": 10, "hbp": 0, "k": 70}, ctx, park_pf=pit_pfs[201])
                p202 = calc_pitching_advanced({"outs": 180, "er": 50, "hr": 20, "bb": 30, "hbp": 0, "k": 30}, ctx, park_pf=pit_pfs[202])
                self.assertLess(p201["era_minus"], 70)
                self.assertGreater(p202["era_minus"], 120)
                self.assertLess(p201["fip_minus"], p202["fip_minus"])

                st = get_sabermetrics_status(conn, sid)
                self.assertTrue(st["ready"])
                self.assertIsNone(st["notice"])

    def test_export_war_and_ibb_parsing(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            bat_p = tmp / "player_batting_stats.txt"
            bat_p.write_text(
                "//18 => New York Yankees (Major League Baseball => 203)\n"
                "33567,Judge,Aaron,2024,18,158,117,704,559,180,36,1,58,144,122,10,0,133,9,171,0,2,22,20,1,0,11.7,1,NYY,MLB,New York,Major League Baseball,1,NYY,,judgeaa01,33567,eol\n",
                encoding="utf-8",
            )
            _, b_seasons, _ = parse_batting_export(bat_p, {203}, 2025)
            rec = b_seasons[(33567, 203, 2024)]
            self.assertEqual(rec["ibb"], 20)
            self.assertAlmostEqual(rec["war"], 11.7, places=2)

            pit_p = tmp / "player_pitching_stats.txt"
            pit_p.write_text(
                "//San Francisco Giants => 25 (Major League Baseball => 203)\n"
                "17978,Aardsma,David,2024,25,11,0,1,0,0,10.2,20,8,8,10,2,5,61,49,0,0,0,1,23,0,0,0,0,0,0,1,0,1,1,11,0,0,0,0,0,0,0,231,0,-0.3,.442,1,SF,MLB,San Francisco,Major League Baseball,1,SF,aardsda01,aardsm001dav,17978,eol\n",
                encoding="utf-8",
            )
            _, p_seasons, _ = parse_pitching_export(pit_p, {203}, 2025)
            prec = p_seasons[(17978, 203, 2024)]
            self.assertAlmostEqual(prec["war"], -0.3, places=2)

    def test_backfill_export_war_and_ibb_oneshot(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            db_path = tmp / "test.db"
            save_dir = tmp / "UpgradeSave.lg"
            exp_dir = save_dir / "import_export"
            exp_dir.mkdir(parents=True)

            (exp_dir / "player_batting_stats.txt").write_text(
                "//18 => New York Yankees (Major League Baseball => 203)\n"
                "33567,Judge,Aaron,2024,18,158,117,704,559,180,36,1,58,144,122,10,0,133,9,171,0,2,22,20,1,0,11.7,1,NYY,MLB,New York,Major League Baseball,1,NYY,,judgeaa01,33567,eol\n"
                "33567,Judge,Aaron,2026,18,152,151,679,541,179,30,2,53,114,137,12,5,124,7,160,0,7,16,36,0,0,9.4,1,NYY,MLB,New York,Major League Baseball,1,NYY,,judgeaa01,33567,eol\n",
                encoding="utf-8",
            )
            (exp_dir / "player_pitching_stats.txt").write_text(
                "//San Francisco Giants => 25 (Major League Baseball => 203)\n"
                "17978,Aardsma,David,2024,25,11,0,1,0,0,10.2,20,8,8,10,2,5,61,49,0,0,0,1,23,0,0,0,0,0,0,1,0,1,1,11,0,0,0,0,0,0,0,231,0,-0.3,.442,1,SF,MLB,San Francisco,Major League Baseball,1,SF,aardsda01,aardsm001dav,17978,eol\n",
                encoding="utf-8",
            )

            init_db(db_path)
            with get_conn(db_path) as conn:
                sid = conn.execute(
                    "INSERT INTO saves (name, path, is_active) VALUES ('UpgradeSave.lg', ?, 1)",
                    (str(save_dir),),
                ).lastrowid
                conn.execute("INSERT INTO leagues (save_id, league_id, name, abbr, tracked) VALUES (?, 203, 'MLB', 'MLB', 1)", (sid,))
                conn.execute(
                    """INSERT INTO games
                       (save_id, game_id, league_id, game_date, season, away_team_id, home_team_id,
                        away_score, home_score, away_hits, home_hits, away_errors, home_errors, innings, ballpark, is_postseason)
                       VALUES (?, 1, 203, '2026-04-01', 2026, 1, 18, 2, 5, 5, 9, 0, 0, 9, 'Yankee Stadium', 0)""",
                    (sid,),
                )
                # Pre-upgrade rows with war = NULL
                conn.execute(
                    "INSERT INTO historical_seasons_batting (save_id, player_id, league_id, season, g, ab, r, h, doubles, triples, hr, rbi, bb, hbp, sf, k, sb) VALUES (?, 33567, 203, 2024, 158, 559, 122, 180, 36, 1, 58, 144, 133, 9, 2, 171, 10)",
                    (sid,),
                )
                conn.execute(
                    "INSERT INTO export_season_batting (save_id, player_id, league_id, season, team_id, g, pa, ab, r, h, doubles, triples, hr, rbi, bb, hbp, sf, k, sb) VALUES (?, 33567, 203, 2026, 18, 152, 679, 541, 137, 179, 30, 2, 53, 114, 124, 7, 7, 160, 12)",
                    (sid,),
                )
                conn.execute(
                    "INSERT INTO historical_seasons_pitching (save_id, player_id, league_id, season, g, gs, w, l, sv, outs, h, r, er, bb, k, hr) VALUES (?, 17978, 203, 2024, 11, 0, 1, 0, 0, 32, 20, 8, 8, 10, 5, 1)",
                    (sid,),
                )

            with patch("app.tracker.get_conn", side_effect=lambda: get_conn(db_path)):
                r1 = backfill_export_war_and_ibb(sid)
                self.assertEqual(r1["status"], "backfilled")
                # Second call should be an instant no-op
                r2 = backfill_export_war_and_ibb(sid)
                self.assertEqual(r2["status"], "already_populated")

            with get_conn(db_path) as conn:
                h_bat = conn.execute("SELECT ibb, war FROM historical_seasons_batting WHERE save_id=? AND player_id=33567 AND season=2024", (sid,)).fetchone()
                e_bat = conn.execute("SELECT ibb, war FROM export_season_batting WHERE save_id=? AND player_id=33567 AND season=2026", (sid,)).fetchone()
                h_pit = conn.execute("SELECT war FROM historical_seasons_pitching WHERE save_id=? AND player_id=17978 AND season=2024", (sid,)).fetchone()
                self.assertEqual(h_bat["ibb"], 20)
                self.assertAlmostEqual(h_bat["war"], 11.7, places=2)
                self.assertEqual(e_bat["ibb"], 36)
                self.assertAlmostEqual(e_bat["war"], 9.4, places=2)
                self.assertAlmostEqual(h_pit["war"], -0.3, places=2)

    def test_retired_career_sabermetric_milestones_and_top_tier_rules(self):
        from app.tracker import _evaluate_rate_and_team_milestones

        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "test.db"
            init_db(db_path)
            with get_conn(db_path) as conn:
                # Verify new top-tier season rules and career retired rules exist
                keys = {
                    (r["stat_type"], r["scope"], r["stat_key"], r["threshold"])
                    for r in conn.execute("SELECT stat_type, scope, stat_key, threshold FROM milestone_rules")
                }
                self.assertIn(("batting", "season", "wrc_plus", 220), keys)
                self.assertIn(("pitching", "season", "era_minus", 40), keys)
                self.assertIn(("pitching", "season", "fip_minus", 40), keys)
                for th in (120, 140, 160, 180, 200):
                    self.assertIn(("batting", "career", "wrc_plus", th), keys)
                for th in (80, 70, 60, 50):
                    self.assertIn(("pitching", "career", "era_minus", th), keys)
                    self.assertIn(("pitching", "career", "fip_minus", th), keys)

                sid = conn.execute("INSERT INTO saves (name, path, is_active) VALUES ('CareerTest.lg', 'C:/tmp', 1)").lastrowid
                conn.execute("INSERT INTO leagues (save_id, league_id, name, abbr, tracked) VALUES (?, 203, 'MLB', 'MLB', 1)", (sid,))
                conn.execute("INSERT INTO teams (save_id, team_id, league_id, name, abbr, subleague) VALUES (?, 1, 203, 'Test Team', 'TST', 'AL')", (sid,))
                # Retired batter with elite career stats (PA = 3500)
                conn.execute(
                    "INSERT INTO players (save_id, player_id, league_id, name, position, current_team_id, is_retired, retired_date) VALUES (?, 101, 203, 'Legend Batter', 'RF', 1, 1, '2035-11-01')",
                    (sid,),
                )
                conn.execute(
                    """INSERT INTO career_baseline_batting
                       (save_id, player_id, league_id, max_season, g, ab, r, h, doubles, triples, hr, rbi, bb, hbp, sf, k, sb)
                       VALUES (?, 101, 203, 2034, 900, 2800, 700, 950, 200, 10, 320, 850, 650, 30, 20, 500, 20)""",
                    (sid,),
                )
                # Retired pitcher with elite career stats (IP = 1200.0 -> 3600 outs, ERA = 2.00, very low FIP)
                conn.execute(
                    "INSERT INTO players (save_id, player_id, league_id, name, position, current_team_id, is_retired, retired_date) VALUES (?, 202, 203, 'Legend Pitcher', 'SP', 1, 1, '2035-11-01')",
                    (sid,),
                )
                conn.execute(
                    """INSERT INTO career_baseline_pitching
                       (save_id, player_id, league_id, max_season, g, gs, w, l, sv, hld, outs, h, r, er, bb, k, hr)
                       VALUES (?, 202, 203, 2034, 180, 180, 110, 30, 0, 0, 3600, 850, 290, 267, 220, 1600, 60)""",
                    (sid,),
                )

                rules = [dict(r) for r in conn.execute("SELECT * FROM milestone_rules WHERE enabled = 1")]
                achieved = _evaluate_rate_and_team_milestones(conn, sid, rules)
                rule_by_id = {r["id"]: r for r in rules}
                hit_map = {(rule_by_id[row[1]]["scope"], rule_by_id[row[1]]["stat_key"]): (rule_by_id[row[1]]["threshold"], row[9]) for row in achieved}

                self.assertIn(("career", "wrc_plus"), hit_map)
                self.assertGreaterEqual(hit_map[("career", "wrc_plus")][0], 160)
                self.assertIn(("career", "era_minus"), hit_map)
                self.assertLessEqual(hit_map[("career", "era_minus")][0], 60)
                self.assertIn(("career", "fip_minus"), hit_map)
                self.assertLessEqual(hit_map[("career", "fip_minus")][0], 60)


if __name__ == "__main__":
    unittest.main()
