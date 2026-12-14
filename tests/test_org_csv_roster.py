import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.database import get_conn, init_db
from app.org_service import (
    create_gm_board,
    delete_gm_board,
    fetch_org_roster,
    list_gm_boards,
    rename_gm_board,
    reset_gm_board_slots,
    save_gm_board_slots,
    toggle_org_player_favorite,
)
from app.parsers.csv_exports import parse_org_roster_from_csv
from app.parsers.exports import parse_batting_export, parse_pitching_export


def _write_csv(path: Path, header: str, rows: list[str]) -> None:
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")


class TestOrgCsvRoster(unittest.TestCase):
    def test_parse_org_roster_from_csv_and_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_dir = tmp_path / "csv"
            csv_dir.mkdir()

            _write_csv(
                csv_dir / "leagues.csv",
                "league_id,name,abbr,league_level,season_year,current_date",
                [
                    "203,Major League Baseball,MLB,1,2047,2047-3-26",
                    "205,Pacific Coast League,PCL,2,2047,2047-3-26",
                    "207,Southern League,SL,3,2047,2047-3-26",
                    "209,Northwest League,NWL,4,2047,2047-3-26",
                    "212,California League,CAL,4,2047,2047-3-26",
                    "217,Arizona Complex League,ACL,6,2046,2047-3-26",
                ],
            )
            _write_csv(
                csv_dir / "teams.csv",
                "team_id,name,abbr,nickname,league_id,parent_team_id,level",
                [
                    "402,Seoul,SY,Yukies,203,0,1",
                    "404,Indianapolis,IND,Green Dragons,205,402,2",
                    "405,Oklahoma City,OC,Owls,207,402,3",
                    "406,Memphis,MEM,Greyhounds,209,402,4",
                    "407,Tucson,TUC,Outlaws,212,402,4",
                    "408,El Paso,EP,Highlanders,217,402,6",
                    "999,Other,OTH,Team,203,0,1",
                ],
            )
            _write_csv(
                csv_dir / "players.csv",
                "player_id,team_id,league_id,position,role,first_name,last_name,age,retired,organization_id,bats,throws,injury_is_injured,injury_left,injury_dl_left,draft_year,draft_round,draft_overall_pick",
                [
                    "101,402,203,7,0,Arturo,Arroyo,24,0,402,2,2,0,0,0,2042,1,12",
                    "102,404,205,1,11,Minjun,Kim,21,0,402,1,1,0,0,0,2044,1,20",
                    "103,406,209,6,0,Danny,Short,19,0,402,3,1,1,14,15,2045,2,55",
                    "104,407,212,1,12,Reliever,SingleA,20,0,402,1,2,0,0,0,2045,5,140",
                    "105,408,217,2,0,Rookie,Catcher,18,0,402,1,1,0,0,0,2046,3,88",
                    "106,402,203,3,0,Old,Retired,42,1,402,1,1,0,0,0,2025,1,1",
                    "107,402,-203,1,11,Pedro,Alvarez,16,0,402,1,1,0,0,0,0,0,0",
                    "201,999,203,8,0,Other,Org,26,0,999,1,1,0,0,0,2040,1,5",
                ],
            )
            _write_csv(
                csv_dir / "players_value.csv",
                "player_id,oa,pot,oa_rating,pot_rating",
                [
                    "101,72,72,72,72",
                    "102,45,65,45,65",
                    "103,35,60,35,60",
                    "104,30,45,30,45",
                    "105,25,55,25,55",
                    "107,20,40,20,40",
                ],
            )
            _write_csv(
                csv_dir / "players_roster_status.csv",
                "player_id,is_active,is_on_secondary,is_on_dl,is_on_dl60,years_protected_from_rule_5,designated_for_assignment,days_on_dfa_left,is_on_waivers,days_on_waivers_left,options_used,mlb_service_years,mlb_service_days,pro_service_years",
                [
                    "101,1,1,0,0,4,0,0,0,0,0,2,350,5",
                    "102,0,0,0,0,0,0,0,0,0,0,0,0,4",
                    "103,0,0,1,0,2,0,0,0,0,0,0,0,2",
                    "104,0,1,0,0,0,1,5,1,2,2,0,30,3",
                    "105,0,0,0,0,4,0,0,0,0,0,0,0,1",
                    "107,0,0,0,0,5,0,0,0,0,0,0,0,0",
                ],
            )
            _write_csv(
                csv_dir / "players_contract.csv",
                "player_id,is_major,years,current_year,salary0,salary1",
                [
                    "101,1,5,2,5000000,7500000",
                    "102,0,1,1,0,0",
                    "104,1,1,1,760000,0",
                ],
            )
            _write_csv(
                csv_dir / "players_fielding.csv",
                "player_id,fielding_rating_pos2,fielding_rating_pos3,fielding_rating_pos4,fielding_rating_pos5,fielding_rating_pos6,fielding_rating_pos7,fielding_rating_pos8,fielding_rating_pos9",
                [
                    "101,0,0,0,0,0,60,40,55",
                    "103,0,0,50,45,60,0,0,0",
                ],
            )

            parsed = parse_org_roster_from_csv(csv_dir, 402)
            self.assertEqual(parsed["as_of_date"], "2047-03-26")
            self.assertEqual(parsed["season_year"], 2047)
            self.assertEqual(len(parsed["affiliates"]), 6)
            self.assertEqual(len(parsed["players"]), 6)  # excludes retired (106) and other org (201)

            by_pid = {p["player_id"]: p for p in parsed["players"]}
            self.assertEqual(by_pid[101]["level_code"], "MLB")
            self.assertEqual(by_pid[107]["level_code"], "INT")
            self.assertEqual(by_pid[107]["is_int_complex"], 1)
            self.assertEqual(by_pid[101]["secondary_positions"], "CF,RF")
            self.assertEqual(by_pid[101]["contract_salary"], 7500000)
            self.assertEqual(by_pid[101]["fa_years_left"], 3)
            self.assertEqual(by_pid[102]["level_code"], "AAA")
            self.assertEqual(by_pid[102]["pos_label"], "SP")
            self.assertEqual(by_pid[103]["level_code"], "A+")
            self.assertEqual(by_pid[103]["secondary_positions"], "2B,3B")
            self.assertEqual(by_pid[104]["level_code"], "A")
            self.assertEqual(by_pid[104]["is_dfa"], 1)
            self.assertEqual(by_pid[104]["dfa_days_left"], 5)
            self.assertEqual(by_pid[105]["level_code"], "R")

            # Verify DB persistence & fetch_org_roster filtering
            db_path = tmp_path / "test.db"
            init_db(db_path)
            with get_conn(db_path) as conn:
                conn.execute(
                    "INSERT INTO saves (id, name, path, is_active, focus_team_id) VALUES (1, 'TEST.lg', ?, 1, 402)",
                    (str(tmp_path),),
                )
                for a in parsed["affiliates"]:
                    conn.execute(
                        """INSERT INTO org_affiliates
                           (save_id, org_team_id, team_id, league_id, team_name, team_abbr, league_name, league_abbr, level_code, level_rank)
                           VALUES (1, 402, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (a["team_id"], a["league_id"], a["team_name"], a["team_abbr"], a["league_name"], a["league_abbr"], a["level_code"], a["level_rank"]),
                    )
                for p in parsed["players"]:
                    conn.execute(
                        """INSERT INTO org_roster_players
                           (save_id, org_team_id, player_id, team_id, league_id, level_code, level_rank,
                            name, first_name, last_name, age, bats, throws, position, pos_label, role,
                            ovr, pot, secondary_positions, is_active, is_40man, is_il, is_il60,
                            injury_days_left, is_int_complex, is_dfa, dfa_days_left, is_waivers,
                            waivers_days_left, rule5_years_protected, options_used,
                            mlb_service_years, mlb_service_days, pro_service_years,
                            contract_years, contract_current_year, contract_salary, fa_years_left,
                            is_major_contract, draft_year, draft_round, draft_pick, updated_at)
                           VALUES (1, 402, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            p["player_id"], p["team_id"], p["league_id"], p["level_code"], p["level_rank"],
                            p["name"], p["first_name"], p["last_name"], p["age"], p["bats"], p["throws"],
                            p["position"], p["pos_label"], p["role"], p["ovr"], p["pot"], p["secondary_positions"],
                            p["is_active"], p["is_40man"], p["is_il"], p["is_il60"], p["injury_days_left"],
                            p["is_int_complex"], p["is_dfa"], p["dfa_days_left"], p["is_waivers"], p["waivers_days_left"],
                            p["rule5_years_protected"], p["options_used"], p["mlb_service_years"], p["mlb_service_days"],
                            p["pro_service_years"], p["contract_years"], p["contract_current_year"], p["contract_salary"],
                            p["fa_years_left"], p["is_major_contract"], p["draft_year"], p["draft_round"], p["draft_pick"],
                            p["updated_at"],
                        ),
                    )
                conn.execute(
                    "INSERT INTO org_csv_imports (save_id, org_team_id, as_of_date, season_year, imported_at, affiliate_count, player_count) VALUES (1, 402, '2047-03-26', 2047, '2047-03-26T00:00:00', 6, 6)"
                )

                all_res = fetch_org_roster(conn, 1, 402)
                self.assertTrue(all_res["imported"])
                self.assertEqual(all_res["total_org_players"], 6)
                self.assertEqual(all_res["filtered_count"], 6)
                mlb_aff = [a for a in all_res["affiliates"] if a["level_code"] == "MLB"][0]
                self.assertEqual(mlb_aff["player_count"], 1)
                self.assertEqual(all_res["level_counts"].get("INT"), 1)
                int_res = fetch_org_roster(conn, 1, 402, level="INT")
                self.assertEqual(int_res["filtered_count"], 1)
                self.assertEqual(int_res["players"][0]["team_name"], "국제 콤플렉스")
                self.assertEqual(int_res["players"][0]["team_abbr"], "INT")

                aaa_res = fetch_org_roster(conn, 1, 402, level="AAA")
                self.assertEqual(aaa_res["filtered_count"], 1)
                self.assertTrue(aaa_res["players"][0]["is_rule5_eligible"])

                pros_res = fetch_org_roster(conn, 1, 402, only_prospects=True, exclude_il=True)
                self.assertEqual(pros_res["filtered_count"], 4)  # 102, 104, 105, 107 (101 has 350 MLB days, 103 is on IL)

    def test_multi_team_season_splits_in_exports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bat_path = tmp_path / "player_batting_stats.txt"
            # Columns: 0:pid, 1:last, 2:first, 3:year, 4:team_id, 5:g, 6:gs, 7:pa, 8:ab, 9:h, 10:2b, 11:3b, 12:hr,
            # 13:rbi, 14:r, 15:sb, 16:cs, 17:bb, 18:hp, 19:k, 20:gdp, 21:sf, 22:sh, 23:ibb, 24:x, 25:y, 26:war, 27:split_id, 28:z, 29:w
            bat_path.write_text(
                "\n".join([
                    "//10 => Team A (MLB => 203)",
                    "//20 => Team B (MLB => 203)",
                    "//30 => Team C (MLB => 203)",
                    "500,Smith,Alex,2045,10,50,50,200,180,50,10,1,8,25,30,5,1,15,2,40,3,2,0,1,0,0,1.5,1,0,0",
                    "500,Smith,Alex,2045,20,40,40,160,140,40,8,0,6,20,22,3,0,16,1,30,2,1,0,0,0,0,1.2,1,0,0",
                    "500,Smith,Alex,2045,30,10,10,40,35,10,2,0,1,5,5,0,0,4,0,8,0,0,0,0,0,0,0.3,1,0,0",
                ]) + "\n",
                encoding="utf-8",
            )
            splits: dict = {}
            _, seasons, _ = parse_batting_export(bat_path, {203}, 2046, collect_team_splits=splits)
            self.assertEqual(seasons[(500, 203, 2045)]["g"], 100)
            self.assertEqual(seasons[(500, 203, 2045)]["h"], 100)
            self.assertEqual(splits[(500, 203, 2045, 10)]["stint_order"], 1)
            self.assertEqual(splits[(500, 203, 2045, 20)]["stint_order"], 2)
            self.assertEqual(splits[(500, 203, 2045, 30)]["stint_order"], 3)
            self.assertEqual(splits[(500, 203, 2045, 10)]["g"], 50)
            self.assertEqual(splits[(500, 203, 2045, 20)]["g"], 40)
            self.assertEqual(splits[(500, 203, 2045, 30)]["g"], 10)

    def test_org_stats_snapshots_readiness_and_live_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_dir = Path(tmp) / "csv"
            csv_dir.mkdir()
            _write_csv(
                csv_dir / "leagues.csv",
                "league_id,name,abbr,league_level,season_year,current_date",
                [
                    "203,Major League Baseball,MLB,1,2047,2047-3-26",
                    "204,Pacific Coast League,PCL,2,2047,2047-3-26",
                    "206,Northwest League,NWL,4,2047,2047-3-26",
                    "207,California League,CAL,4,2047,2047-3-26",
                ],
            )
            _write_csv(
                csv_dir / "teams.csv",
                "team_id,name,abbr,nickname,league_id,level,parent_team_id",
                [
                    "402,Seoul,SY,Yukies,203,1,0",
                    "502,Incheon,INC,Dragons,204,2,402",
                    "504,Suwon,SWN,Hawks,206,4,402",
                    "505,Busan,BSN,Cubs,207,4,402",
                ],
            )
            _write_csv(
                csv_dir / "players.csv",
                "player_id,position,role,first_name,last_name,age,bats,throws,organization_id,team_id,league_id,retired,injury_is_injured,injury_dl_left,draft_year,draft_round,draft_pick",
                [
                    "102,5,0,AAA,Slugger,23,R,R,402,502,204,0,0,0,2043,1,10",
                    "104,7,0,HighA,Bat,21,L,R,402,504,206,0,0,0,2044,2,45",
                    "105,1,11,SingleA,Ace,20,R,R,402,505,207,0,0,0,2045,3,80",
                ],
            )
            _write_csv(
                csv_dir / "players_value.csv",
                "player_id,oa,pot",
                [
                    "102,48,60",
                    "104,36,55",
                    "105,35,58",
                ],
            )
            _write_csv(
                csv_dir / "players_roster_status.csv",
                "player_id,is_active,is_on_secondary,is_on_dl,is_on_dl60,rule5_years_protected,is_on_dfa,dfa_days_left,is_on_waivers,waivers_days_left,options_used,mlb_service_years,mlb_service_days,pro_service_years",
                [
                    "102,1,0,0,0,0,0,0,0,0,0,0,0,4",
                    "104,1,0,0,0,2,0,0,0,0,0,0,0,2",
                    "105,1,0,0,0,3,0,0,0,0,0,0,0,1",
                ],
            )
            _write_csv(csv_dir / "players_contract.csv", "player_id,is_major,years,current_year,salary0", [])
            _write_csv(csv_dir / "players_fielding.csv", "player_id,fielding_rating_pos2", [])

            # Add current & previous season career batting/pitching CSVs
            (csv_dir / "players_career_batting_stats.csv").write_text(
                "\n".join([
                    "player_id,year,team_id,game_id,league_id,level_id,split_id,position,ab,h,k,pa,pitches_seen,g,gs,d,t,hr,r,rbi,sb,cs,bb,ibb,gdp,sh,sf,hp,ci,wpa,stint,ubr,war",
                    "102,2047,502,0,204,2,1,5,100,34,15,115,0,28,28,8,1,7,20,22,4,1,12,0,1,0,1,2,0,0,1,0,1.4",
                    "102,2047,502,0,204,2,2,5,30,10,5,33,0,10,10,2,0,2,5,6,1,0,3,0,0,0,0,0,0,0,1,0,0.4",
                    "104,2047,504,0,206,4,1,7,80,28,12,92,0,22,22,6,1,5,15,18,6,1,10,0,0,0,1,1,0,0,1,0,1.1",
                ]) + "\n",
                encoding="utf-8",
            )
            (csv_dir / "players_career_pitching_stats.csv").write_text(
                "\n".join([
                    "player_id,year,team_id,game_id,league_id,level_id,split_id,ip,ab,tb,ha,k,bf,rs,bb,r,er,gb,fb,pi,ipf,g,gs,w,l,s,sa,da,sh,sf,ta,hra,bk,ci,iw,wp,hp,gf,dp,qs,svo,bs,ra,cg,sho,sb,cs,hld,ir,irs,wpa,li,stint,outs,sd,md,war,ra9war",
                    "105,2047,505,0,207,4,1,20,70,20,14,26,80,0,5,6,5,0,0,0,0,4,4,3,0,0,0,0,0,0,0,1,0,0,0,0,0,0,0,3,0,0,0,0,0,0,0,0,0,0,0,0,1,60,0,0,0.9,0.9",
                ]) + "\n",
                encoding="utf-8",
            )

            parsed = parse_org_roster_from_csv(csv_dir, 402)
            self.assertEqual(len(parsed["player_stats"]), 3)  # split_id=2 ignored!

            db_path = Path(tmp) / "test_step3.db"
            init_db(db_path)
            with get_conn(db_path) as conn:
                conn.execute("INSERT INTO saves (id, name, path, is_active, focus_team_id) VALUES (1, 'TEST.lg', '/tmp', 1, 402)")
                for a in parsed["affiliates"]:
                    conn.execute(
                        """INSERT INTO org_affiliates
                           (save_id, org_team_id, team_id, league_id, team_name, team_abbr, league_name, league_abbr, level_code, level_rank)
                           VALUES (1, 402, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (a["team_id"], a["league_id"], a["team_name"], a["team_abbr"], a["league_name"], a["league_abbr"], a["level_code"], a["level_rank"]),
                    )
                for p in parsed["players"]:
                    conn.execute(
                        """INSERT INTO org_roster_players
                           (save_id, org_team_id, player_id, team_id, league_id, level_code, level_rank,
                            name, first_name, last_name, age, bats, throws, position, pos_label, role,
                            ovr, pot, secondary_positions, is_active, is_40man, is_il, is_il60,
                            injury_days_left, is_int_complex, is_dfa, dfa_days_left, is_waivers,
                            waivers_days_left, rule5_years_protected, options_used,
                            mlb_service_years, mlb_service_days, pro_service_years,
                            contract_years, contract_current_year, contract_salary, fa_years_left,
                            is_major_contract, draft_year, draft_round, draft_pick, updated_at)
                           VALUES (1, 402, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            p["player_id"], p["team_id"], p["league_id"], p["level_code"], p["level_rank"],
                            p["name"], p["first_name"], p["last_name"], p["age"], p["bats"], p["throws"],
                            p["position"], p["pos_label"], p["role"], p["ovr"], p["pot"], p["secondary_positions"],
                            p["is_active"], p["is_40man"], p["is_il"], p["is_il60"], p["injury_days_left"],
                            p["is_int_complex"], p["is_dfa"], p["dfa_days_left"], p["is_waivers"], p["waivers_days_left"],
                            p["rule5_years_protected"], p["options_used"], p["mlb_service_years"], p["mlb_service_days"],
                            p["pro_service_years"], p["contract_years"], p["contract_current_year"], p["contract_salary"],
                            p["fa_years_left"], p["is_major_contract"], p["draft_year"], p["draft_round"], p["draft_pick"],
                            p["updated_at"],
                        ),
                    )
                for s in parsed["player_stats"]:
                    conn.execute(
                        """INSERT INTO org_player_stats
                           (save_id, org_team_id, player_id, season_year, stat_type, level_code,
                            g, gs, pa, ab, h, doubles, triples, hr, r, rbi, bb, hbp, sf, k, sb,
                            outs, w, l, sv, hld, er, ha, hra, war, source)
                           VALUES (1, 402, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            s["player_id"], s["season_year"], s["stat_type"], s["level_code"],
                            s["g"], s["gs"], s["pa"], s["ab"], s["h"], s["doubles"], s["triples"], s["hr"],
                            s["r"], s["rbi"], s["bb"], s["hbp"], s["sf"], s["k"], s["sb"],
                            s["outs"], s["w"], s["l"], s["sv"], s["hld"], s["er"], s["ha"], s["hra"],
                            s["war"], s["source"],
                        ),
                    )
                # Insert an older snapshot for player 102 (OVR jumped from 42 -> 48)
                conn.execute(
                    """INSERT INTO org_player_snapshots
                       (save_id, org_team_id, as_of_date, player_id, level_code, level_rank, ovr, pot)
                       VALUES (1, 402, '2047-03-01', 102, 'AA', 3, 42, 60)"""
                )
                conn.execute(
                    "INSERT INTO org_csv_imports (save_id, org_team_id, as_of_date, season_year, imported_at, affiliate_count, player_count) VALUES (1, 402, '2047-03-26', 2047, '2047-03-26T00:00:00', 6, 5)"
                )

                res = fetch_org_roster(conn, 1, 402)
                by_pid = {p["player_id"]: p for p in res["players"]}
                self.assertEqual(res["farm_summary"]["minor_stats_mode"], "stats_file")
                self.assertEqual(res["farm_summary"]["prev_snapshot_date"], "2047-03-01")

                # Player 102: AAA, OVR 48 (+6 delta), strong OPS -> callup + stock_up
                p102 = by_pid[102]
                self.assertEqual(p102["ovr_delta"], 6)
                self.assertEqual(p102["readiness_tag"], "callup")
                self.assertEqual(p102["trend_tag"], "stock_up")
                self.assertIsNotNone(p102["season_stat"])
                self.assertEqual(p102["season_stat"]["source"], "csv")
                self.assertGreater(p102["season_stat"]["ops"], 1.0)

                # Player 105: A pitcher, 20 IP, 5 ER -> ERA 2.25 -> promote
                p105 = by_pid[105]
                self.assertEqual(p105["readiness_tag"], "promote")
                self.assertAlmostEqual(p105["season_stat"]["era"], 2.25, places=2)

                # Switch to live_boxscore mode and add 30 minor games for player 102
                conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES ('minor_stats_mode', 'live_boxscore')")
                for gid in range(1, 31):
                    conn.execute(
                        "INSERT INTO org_minor_games (save_id, game_id, league_id, game_date, season, away_team_id, home_team_id, box_file) VALUES (1, ?, 204, '2047-04-10', 2047, 502, 999, ?)",
                        (gid, f"game_box_{gid}.html"),
                    )
                    conn.execute(
                        "INSERT INTO org_minor_game_batting (save_id, game_id, player_id, team_id, league_id, season, game_date, ab, r, h, doubles, triples, hr, rbi, bb, hbp, sf, k, sb) VALUES (1, ?, 102, 502, 204, 2047, '2047-04-10', 4, 1, 2, 0, 0, 1, 2, 0, 0, 0, 1, 0)",
                        (gid,),
                    )
                res_live = fetch_org_roster(conn, 1, 402)
                p102_live = {p["player_id"]: p for p in res_live["players"]}[102]
                self.assertEqual(res_live["farm_summary"]["minor_stats_mode"], "live_boxscore")
                self.assertEqual(res_live["farm_summary"]["live_minor_games_count"], 30)
                self.assertEqual(p102_live["season_stat"]["source"], "live_boxscore")
                self.assertEqual(p102_live["season_stat"]["g"], 30)
                self.assertEqual(p102_live["season_stat"]["hr"], 30)

                # Favorite toggle & persistence in fetch_org_roster
                self.assertEqual(res_live["favorite_count"], 0)
                self.assertFalse(p102_live["is_favorite"])

                fav_on = toggle_org_player_favorite(conn, 1, 402, 102)
                self.assertTrue(fav_on["is_favorite"])
                self.assertEqual(fav_on["favorite_count"], 1)

                res_fav = fetch_org_roster(conn, 1, 402)
                self.assertEqual(res_fav["favorite_count"], 1)
                self.assertTrue({p["player_id"]: p for p in res_fav["players"]}[102]["is_favorite"])

                fav_off = toggle_org_player_favorite(conn, 1, 402, 102)
                self.assertFalse(fav_off["is_favorite"])
                self.assertEqual(fav_off["favorite_count"], 0)

                # GM Planning Boards CRUD & slot persistence
                boards_res = list_gm_boards(conn, 1, 402)
                self.assertEqual(len(boards_res["boards"]), 1)
                default_board = boards_res["boards"][0]
                self.assertEqual(default_board["name"], "기본 시즌 구상")
                self.assertTrue(default_board["is_default"])

                saved = save_gm_board_slots(
                    conn,
                    1,
                    402,
                    default_board["id"],
                    [
                        {"player_id": 101, "pos_box": "LF", "slot_key": "starter", "sort_order": 0},
                        {"player_id": 102, "pos_box": "DH", "slot_key": "starter", "sort_order": 0},
                        {"player_id": 105, "pos_box": "SP", "slot_key": "sp1", "sort_order": 0},
                    ],
                )
                self.assertEqual(len(saved["slots"]), 3)

                # Clone board & rename
                cloned = create_gm_board(conn, 1, 402, "개막전 구상", clone_board_id=default_board["id"])
                self.assertEqual(len(cloned["slots"]), 3)
                renamed = rename_gm_board(conn, 1, 402, cloned["id"], "2047 개막전 구상")
                self.assertEqual(renamed["name"], "2047 개막전 구상")

                # Reset slots & delete cloned board
                reset_res = reset_gm_board_slots(conn, 1, 402, cloned["id"])
                self.assertEqual(len(reset_res["slots"]), 0)
                del_res = delete_gm_board(conn, 1, 402, cloned["id"])
                self.assertEqual(del_res["deleted_id"], cloned["id"])

                # Cannot delete the last remaining board
                with self.assertRaises(ValueError):
                    delete_gm_board(conn, 1, 402, default_board["id"])


if __name__ == "__main__":
    unittest.main()
