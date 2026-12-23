import struct
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from app import database, tracker
from app.parsers.box_score import parse_box_score_file


def _write_fake_world_dat(path: Path, g_year: int, g_month: int, g_day: int) -> None:
    buf = bytearray(128)
    buf[0:5] = b"\x00OOTP"
    buf[25:34] = b"world.dat"
    struct.pack_into("<3i", buf, 75, g_day, g_month, g_year)
    struct.pack_into("<6i", buf, 87, 17, 12, 2026, 1, 0, 0)
    path.write_bytes(bytes(buf))


def _make_box_html(
    *,
    title: str,
    league_id: int = 100,
    league_name: str = "KBO League",
    game_id: int = 1,
    away_id: int = 1,
    home_id: int = 2,
    away_label: str = "키움 히어로즈 (80-64-2)",
    home_label: str = "두산 베어스 (78-66-2)",
    ballpark: str = "고척 스카이돔",
    extra_header: str = "",
) -> str:
    bat_tbl = (
        '<table class="data sortable">'
        "<tr><th>Player</th><th>AB</th><th>R</th><th>H</th><th>RBI</th><th>BB</th><th>K</th></tr>"
        '<tr><td><a href="../players/player_1001.html">원연우</a> CF</td><td>4</td><td>1</td><td>2</td><td>1</td><td>0</td><td>1</td></tr>'
        "</table><table><tr><td></td></tr></table>"
    )
    pit_tbl = (
        '<table class="data sortable">'
        "<tr><th>Pitcher</th><th>IP</th><th>H</th><th>R</th><th>ER</th><th>BB</th><th>K</th><th>HR</th><th>BF</th><th>PI</th></tr>"
        '<tr><td><a href="../players/player_2001.html">김수경</a> W (10-5)</td><td>7.0</td><td>5</td><td>2</td><td>2</td><td>1</td><td>7</td><td>0</td><td>27</td><td>98</td></tr>'
        "</table>"
    )
    return (
        f"<html><head><title>{title}</title></head><body>"
        f'<a href="../leagues/league_{league_id}_home.html">{league_name}</a>'
        f'<div class="reptitle">{league_name}</div>'
        f"{extra_header}"
        f'<a href="../teams/team_{away_id}.html">Away</a>'
        f'<a href="../teams/team_{home_id}.html">Home</a>'
        f'<table class="data" width="630px">'
        f"<tr><th>Team</th><th>1</th><th>2</th><th>3</th><th>4</th><th>5</th><th>6</th><th>7</th><th>8</th><th>9</th><th>R</th><th>H</th><th>E</th></tr>"
        f"<tr><td>{away_label}</td><td>0</td><td>1</td><td>0</td><td>0</td><td>2</td><td>0</td><td>0</td><td>0</td><td>0</td><td>3</td><td>8</td><td>0</td></tr>"
        f"<tr><td>{home_label}</td><td>0</td><td>0</td><td>1</td><td>0</td><td>0</td><td>1</td><td>0</td><td>0</td><td>0</td><td>2</td><td>6</td><td>1</td></tr>"
        f"</table>"
        f"{bat_tbl}{bat_tbl}{pit_tbl}{pit_tbl}"
        f"<b>Ballpark: </b>{ballpark}<br>"
        f"<b>Attendance: </b>15,000<br>"
        f"GAME ID: {game_id}"
        f"</body></html>"
    )


class TestPostseasonAndEventDedup(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "test_tracker.db"
        self.save_dir = self.root / "KBO_2039.lg"
        (self.save_dir / "news" / "html" / "box_scores").mkdir(parents=True, exist_ok=True)
        (self.save_dir / "messages").mkdir(parents=True, exist_ok=True)
        database.init_db(self.db_path)

        orig_get_conn = database.get_conn
        db_p = self.db_path
        self._patches = [
            mock.patch.object(database, "get_conn", side_effect=lambda *a, **kw: orig_get_conn(db_p)),
            mock.patch.object(tracker, "get_conn", side_effect=lambda *a, **kw: orig_get_conn(db_p)),
        ]
        for p in self._patches:
            p.start()
        tracker._invalidate_scan_caches()

        with database.get_conn() as conn:
            conn.execute(
                "INSERT INTO saves (id, name, path, is_active) VALUES (1, 'KBO_2039.lg', ?, 1)",
                (str(self.save_dir),),
            )
            conn.execute(
                "INSERT INTO leagues (save_id, league_id, name, abbr, tracked) VALUES (1, 100, 'KBO League', 'KBO', 1)"
            )
            for tid in range(1, 13):
                conn.execute(
                    "INSERT INTO teams (save_id, team_id, league_id, name, abbr) VALUES (1, ?, 100, ?, ?)",
                    (tid, f"KBO Team {tid}", f"T{tid:02d}"),
                )

    def tearDown(self):
        for p in self._patches:
            p.stop()
        tracker._invalidate_scan_caches()
        self._tmp.cleanup()

    def _insert_round_robin_games(
        self,
        conn,
        *,
        n_teams: int,
        games_per_team: int,
        season: int = 2039,
        start_date: date = date(2039, 3, 28),
        force_ps_after: int = 999,
    ) -> int:
        gid = 1
        cur_dt = start_date
        for rnd in range(games_per_team):
            # Pair all n_teams (even) each round so every team plays 1 game per round
            for i in range(0, n_teams, 2):
                a = i + 1
                h = i + 2
                if rnd % 2 == 1:
                    a, h = h, a
                is_ps = 1 if rnd >= force_ps_after else 0
                conn.execute(
                    """INSERT INTO games (
                         save_id, game_id, league_id, game_date, season,
                         away_team_id, home_team_id, away_score, home_score,
                         away_hits, home_hits, away_errors, home_errors, innings, is_postseason
                       ) VALUES (1, ?, 100, ?, ?, ?, ?, 4, 2, 8, 6, 0, 0, 9, ?)""",
                    (gid, cur_dt.isoformat(), season, a, h, is_ps),
                )
                gid += 1
            cur_dt += timedelta(days=1)
        return gid

    def test_kbo_12team_154g_midseason_not_marked_postseason_and_repairs_legacy_rows(self):
        # Simulate KBO 12-team 154-game season currently at game 148 (Sept 7),
        # with games 145..148 previously misclassified as is_postseason=1 by old hardcoded 144 rule.
        with database.get_conn() as conn:
            self._insert_round_robin_games(
                conn,
                n_teams=12,
                games_per_team=148,
                season=2039,
                start_date=date(2039, 4, 13),  # ends ~2039-09-07
                force_ps_after=144,
            )
            bad_before = conn.execute(
                "SELECT COUNT(*) FROM games WHERE save_id = 1 AND is_postseason = 1"
            ).fetchone()[0]
            self.assertGreater(bad_before, 0)

        # sync_save one-time postseason_recheck_v1 must auto-repair all legacy rows
        tracker.sync_save(1)

        with database.get_conn() as conn:
            ps_after = conn.execute(
                "SELECT COUNT(*) FROM games WHERE save_id = 1 AND is_postseason = 1"
            ).fetchone()[0]
            self.assertEqual(ps_after, 0)

            comp = tracker._get_completed_seasons(conn, 1, save_path=self.save_dir)
            self.assertNotIn((100, 2039), comp)

    def test_kbo_12team_154g_postseason_split_inferred_accurately(self):
        with database.get_conn() as conn:
            next_gid = self._insert_round_robin_games(
                conn,
                n_teams=12,
                games_per_team=154,
                season=2039,
                start_date=date(2039, 4, 28),  # ends 2039-09-28
            )
            # Playoff series: 4 playoff teams play Oct 1..Oct 4
            for offset, (a, h) in enumerate([(1, 2), (2, 1), (3, 4), (4, 3), (1, 3)]):
                dt = (date(2039, 10, 1) + timedelta(days=offset)).isoformat()
                conn.execute(
                    """INSERT INTO games (
                         save_id, game_id, league_id, game_date, season,
                         away_team_id, home_team_id, away_score, home_score,
                         away_hits, home_hits, away_errors, home_errors, innings, is_postseason
                       ) VALUES (1, ?, 100, ?, 2039, ?, ?, 5, 3, 9, 7, 0, 0, 9, 0)""",
                    (next_gid + offset, dt, a, h),
                )

            ps_cnt = tracker._mark_postseason_games(conn, 1, save_path=self.save_dir)
            self.assertEqual(ps_cnt, 5)

            comp = tracker._get_completed_seasons(conn, 1, save_path=self.save_dir)
            self.assertIn((100, 2039), comp)
            _, sched_g = comp[(100, 2039)]
            self.assertEqual(sched_g, 154)

    def test_shortened_schedule_133g_postseason_and_csv_schedule_length(self):
        # 1) Shortened 133-game season with postseason split
        with database.get_conn() as conn:
            next_gid = self._insert_round_robin_games(
                conn,
                n_teams=10,
                games_per_team=133,
                season=2038,
                start_date=date(2038, 5, 1),
            )
            for offset, (a, h) in enumerate([(1, 2), (2, 1), (1, 2)]):
                dt = (date(2038, 9, 15) + timedelta(days=offset)).isoformat()
                conn.execute(
                    """INSERT INTO games (
                         save_id, game_id, league_id, game_date, season,
                         away_team_id, home_team_id, away_score, home_score,
                         away_hits, home_hits, away_errors, home_errors, innings, is_postseason
                       ) VALUES (1, ?, 100, ?, 2038, ?, ?, 3, 1, 7, 5, 0, 0, 9, 0)""",
                    (next_gid + offset, dt, a, h),
                )
            ps_cnt = tracker._mark_postseason_games(conn, 1, save_path=self.save_dir)
            self.assertEqual(ps_cnt, 3)

        # 2) CSV leagues.csv schedule_length=154 + world.dat 5 days after final game -> completed
        csv_dir = self.save_dir / "import_export" / "csv"
        csv_dir.mkdir(parents=True, exist_ok=True)
        (csv_dir / "leagues.csv").write_text(
            "league_id,name,abbr,league_level,season_year,schedule_length\n"
            "100,KBO League,KBO,1,2039,154\n",
            encoding="utf-8",
        )
        with database.get_conn() as conn:
            conn.execute("DELETE FROM games WHERE save_id = 1")
            self._insert_round_robin_games(
                conn,
                n_teams=12,
                games_per_team=154,
                season=2039,
                start_date=date(2039, 4, 28),  # ends 2039-09-28
            )
            _write_fake_world_dat(self.save_dir / "world.dat", 2039, 10, 3)
            comp = tracker._get_completed_seasons(conn, 1, save_path=self.save_dir)
            self.assertIn((100, 2039), comp)
            self.assertEqual(comp[(100, 2039)][1], 154)

    def test_box_score_exhibition_tie_record_and_playoff_signals(self):
        bdir = self.save_dir / "news" / "html" / "box_scores"

        # 1) Regular season KBO game 146 with tie in W-L-T record
        reg_p = bdir / "game_box_101.html"
        reg_p.write_text(
            _make_box_html(
                title="KBO Box Score 09/07/2039",
                game_id=101,
                away_label="키움 히어로즈 (80-64-2)",
                home_label="두산 베어스 (78-66-2)",
            ),
            encoding="utf-8",
        )
        reg = parse_box_score_file(reg_p)
        self.assertIsNotNone(reg)
        self.assertFalse(reg.is_exhibition)
        self.assertEqual(reg.box_record_games, 146)
        self.assertEqual(reg.box_is_playoff, 0)

        # 2) Opening day in late March WITH (1-0) record -> NOT exhibition
        od_p = bdir / "game_box_102.html"
        od_p.write_text(
            _make_box_html(
                title="KBO Box Score 03/28/2039",
                game_id=102,
                away_label="키움 히어로즈 (1-0)",
                home_label="두산 베어스 (0-1)",
            ),
            encoding="utf-8",
        )
        od = parse_box_score_file(od_p)
        self.assertIsNotNone(od)
        self.assertFalse(od.is_exhibition)
        self.assertEqual(od.box_record_games, 1)

        # 3) Spring Training in February (even if it has a W-L record) -> exhibition
        st_feb_p = bdir / "game_box_103.html"
        st_feb_p.write_text(
            _make_box_html(
                title="KBO Box Score 02/24/2039",
                game_id=103,
                away_label="키움 히어로즈 (2-1)",
                home_label="두산 베어스 (1-2)",
            ),
            encoding="utf-8",
        )
        st_feb = parse_box_score_file(st_feb_p)
        self.assertIsNotNone(st_feb)
        self.assertTrue(st_feb.is_exhibition)

        # 4) Spring Training in March without W-L or with 시범경기 header -> exhibition
        st_mar_p = bdir / "game_box_104.html"
        st_mar_p.write_text(
            _make_box_html(
                title="KBO 시범경기 박스 스코어 03/15/2039",
                game_id=104,
                away_label="키움 히어로즈",
                home_label="두산 베어스",
            ),
            encoding="utf-8",
        )
        st_mar = parse_box_score_file(st_mar_p)
        self.assertIsNotNone(st_mar)
        self.assertTrue(st_mar.is_exhibition)

        # 5) July All-Star game (Dream vs Nanum, no W-L) -> exhibition
        asg_p = bdir / "game_box_105.html"
        asg_p.write_text(
            _make_box_html(
                title="KBO Box Score 07/12/2039",
                game_id=105,
                away_label="드림",
                home_label="나눔",
            ),
            encoding="utf-8",
        )
        asg = parse_box_score_file(asg_p)
        self.assertIsNotNone(asg)
        self.assertTrue(asg.is_exhibition)

        # 6) Postseason box score with explicit Korean Series header -> box_is_playoff = 1
        po_p = bdir / "game_box_106.html"
        po_p.write_text(
            _make_box_html(
                title="KBO Box Score 10/20/2039",
                game_id=106,
                away_label="키움 히어로즈 (1-0)",
                home_label="두산 베어스 (0-1)",
                extra_header="<div>2039 한국시리즈 1차전</div>",
            ),
            encoding="utf-8",
        )
        po = parse_box_score_file(po_p)
        self.assertIsNotNone(po)
        self.assertFalse(po.is_exhibition)
        self.assertEqual(po.box_is_playoff, 1)

    def test_message_id_over_100k_no_duplicate_on_repeated_syncs_and_cleans_legacy_dups(self):
        msg_dir = self.save_dir / "messages"
        # Message ID >= 100,000 (the exact 2039 bug scenario!)
        msg_file = msg_dir / "message105432.txt"
        msg_file.write_text(
            "<원연우:player#1001>, 이번 주 최고의 KBO 선수\n"
            "2039년 9월 6일 - <키움 히어로즈:team#1>의 <원연우:player#1001> 선수가 KBO 이주의 선수로 선정되었습니다.\n",
            encoding="utf-8",
        )

        # First sync ingests the award once
        tracker.sync_save(1)
        with database.get_conn() as conn:
            cnt1 = conn.execute(
                "SELECT COUNT(*) FROM league_events WHERE save_id = 1 AND title LIKE '%이번 주 최고의 KBO 선수%'"
            ).fetchone()[0]
            self.assertEqual(cnt1, 1)

        # Simulate 3 app restarts (clearing in-memory mtime cache) and re-syncing
        for _ in range(3):
            tracker._invalidate_scan_caches()
            tracker.sync_save(1)

        with database.get_conn() as conn:
            cnt_after = conn.execute(
                "SELECT COUNT(*) FROM league_events WHERE save_id = 1 AND title LIKE '%이번 주 최고의 KBO 선수%'"
            ).fetchone()[0]
            self.assertEqual(cnt_after, 1)

            # Now inject 12 legacy duplicate rows with synthetic IDs and verify automatic cleanup
            for i in range(1, 13):
                conn.execute(
                    """INSERT INTO league_events (
                         save_id, message_id, event_type, title, body, event_date, season, league_id, primary_player_id
                       ) VALUES (1, ?, 'award', '원연우, 이번 주 최고의 KBO 선수',
                                 '2039년 9월 6일 - 키움 히어로즈의 원연우 선수가 KBO 이주의 선수로 선정되었습니다.',
                                 '2039-09-06', 2039, 100, 1001)""",
                    (203900000 + i * 100000 + 5432,),
                )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM league_events WHERE save_id = 1").fetchone()[0],
                13,
            )

        tracker._invalidate_scan_caches()
        tracker.sync_save(1)
        with database.get_conn() as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM league_events WHERE save_id = 1").fetchone()[0],
                1,
            )

    def test_dedup_handles_date_drift_type_normalization_team_exact_match_and_date_order(self):
        from fastapi.testclient import TestClient
        from app import main

        with mock.patch.object(main, "get_conn", side_effect=lambda *a, **kw: database.get_conn(self.db_path)):
            with database.get_conn() as conn:
                # 1) Same season/title/body duplicate with shifted interpolated date & normalized event_type
                conn.execute(
                    """INSERT INTO league_events (
                         save_id, message_id, event_type, title, body, event_date, season,
                         league_id, primary_player_id, primary_team_id, player_ids_json, team_ids_json
                       ) VALUES (1, 1001, 'award', 'KBO 최고 수비수 발표',
                                 '키움 히어로즈 원연우가 최고의 수비수로 선정되었습니다.', '2039-11-10', 2039,
                                 100, 1001, 1, '[1001]', '[1]')"""
                )
                conn.execute(
                    """INSERT INTO league_events (
                         save_id, message_id, event_type, title, body, event_date, season,
                         league_id, primary_player_id, primary_team_id, player_ids_json, team_ids_json
                       ) VALUES (1, 2039001001, 'championship', 'KBO 최고 수비수 발표',
                                 '키움 히어로즈 원연우가 최고의 수비수로 선정되었습니다.', '2039-11-12', 2039,
                                 100, 1001, 1, '[1001]', '[1]')"""
                )
                # 2) Older event with HUGE synthetic message_id vs newer event with normal message_id
                conn.execute(
                    """INSERT INTO league_events (
                         save_id, message_id, event_type, title, body, event_date, season,
                         league_id, primary_player_id, primary_team_id, player_ids_json, team_ids_json
                       ) VALUES (1, 2038999999, 'trade', '2038 트레이드',
                                 '2038년 트레이드 내용', '2038-07-01', 2038,
                                 100, 1001, 1, '[1001]', '[1]')"""
                )
                # 3) Event belonging to team 10 (must NOT match team_id=1 via LIKE '%1%')
                conn.execute(
                    """INSERT INTO league_events (
                         save_id, message_id, event_type, title, body, event_date, season,
                         league_id, primary_player_id, primary_team_id, player_ids_json, team_ids_json
                       ) VALUES (1, 1002, 'signing', 'Team 10 FA 영입',
                                 '10번 팀 FA 계약', '2039-12-01', 2039,
                                 100, 9999, 10, '[9999]', '[10]')"""
                )
                deleted = tracker.deduplicate_league_events(conn, save_id=1)
                self.assertEqual(deleted, 1)

            client = TestClient(main.app)
            resp = client.get("/api/events?team_id=1")
            self.assertEqual(resp.status_code, 200)
            payload = resp.json()
            titles = [e["title"] for e in payload["events"]]
            # Team 10 event must be excluded, and 2039-11-10 must appear BEFORE 2038-07-01 despite smaller message_id
            self.assertEqual(titles, ["KBO 최고 수비수 발표", "2038 트레이드"])
            tc_map = {tc["event_type"]: tc["cnt"] for tc in payload["type_counts"]}
            self.assertEqual(tc_map, {"award": 1, "trade": 1})


if __name__ == "__main__":
    unittest.main()
