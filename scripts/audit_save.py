"""
OOTP 27 Milestone Tracker — Reusable Save & Data Integrity Audit Script.

Usage:
    python scripts/audit_save.py
    python scripts/audit_save.py --save-id 2 --league-id 203
    python scripts/audit_save.py --season 2031
    python scripts/audit_save.py --sync-first

Checks:
  1. Save & Sync Status (unsynced boxscores, season game/event/milestone counts)
  2. Almanac Completeness per season (WS/KS champs, All-Star result/MVP/rosters,
     Major awards, Positional awards, Batting/Pitching titles, Bracket consistency)
  3. Message Parsing Audit (potential missed important messages in OOTP save folder,
     plus suspected misclassifications in league_events: FA rumors, playoff eliminations, etc.)
  4. Boxscore vs Special Feats Cross-Check (no-hitter, shutout, 12+ K, cycle, 3+ HR, 5+ H, 6+ RBI)
  5. Milestone Integrity & Official Export Stat Coverage
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.database import get_conn
from app.main import api_almanac
from app.parsers.event_details import is_fluff_event
from app.parsers.messages import parse_message_file


# ── Audit Result Collector ──────────────────────────────────────────────────

class AuditReport:
    def __init__(self) -> None:
        self.errors: List[str] = []
        self.warnings: List[str] = []
        self.infos: List[str] = []

    def error(self, section: str, msg: str) -> None:
        self.errors.append(f"[{section}] {msg}")

    def warn(self, section: str, msg: str) -> None:
        self.warnings.append(f"[{section}] {msg}")

    def info(self, section: str, msg: str) -> None:
        self.infos.append(f"[{section}] {msg}")


# ── Helpers ─────────────────────────────────────────────────────────────────

def _get_save(conn: sqlite3.Connection, save_id: Optional[int]) -> sqlite3.Row:
    if save_id is not None:
        row = conn.execute("SELECT * FROM saves WHERE id = ?", (save_id,)).fetchone()
    else:
        row = conn.execute("SELECT * FROM saves WHERE is_active = 1").fetchone()
        if not row:
            row = conn.execute("SELECT * FROM saves ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        raise SystemExit("No saves found in database.")
    return row


def _get_primary_league(conn: sqlite3.Connection, save_id: int, league_id: Optional[int]) -> Tuple[int, str]:
    if league_id is not None:
        row = conn.execute(
            "SELECT league_id, abbr FROM leagues WHERE save_id = ? AND league_id = ?",
            (save_id, league_id),
        ).fetchone()
        return (league_id, (row["abbr"] if row and row["abbr"] else str(league_id)))
    row = conn.execute(
        """SELECT g.league_id, COALESCE(l.abbr, CAST(g.league_id AS TEXT)) AS abbr, COUNT(*) AS cnt
           FROM games g
           LEFT JOIN leagues l ON l.save_id = g.save_id AND l.league_id = g.league_id
           WHERE g.save_id = ?
           GROUP BY g.league_id
           ORDER BY cnt DESC LIMIT 1""",
        (save_id,),
    ).fetchone()
    if not row:
        raise SystemExit(f"No games found for save_id={save_id}.")
    return int(row["league_id"]), str(row["abbr"])


# ── Section 1: Save & Sync Status ───────────────────────────────────────────

def audit_save_status(
    conn: sqlite3.Connection,
    save: sqlite3.Row,
    league_id: int,
    report: AuditReport,
) -> List[int]:
    sid = save["id"]
    save_path = Path(save["path"])
    print("=" * 72)
    print(f"[1] SAVE & SYNC STATUS — {save['name']} (save_id={sid}, league_id={league_id})")
    print("=" * 72)
    print(f"  Path          : {save_path}")
    print(f"  Last Synced   : {save['last_synced_at']}")
    print(f"  Export Verif. : {save['last_export_verified_at']}")

    try:
        save_exists = save_path.exists()
    except PermissionError:
        save_exists = False
        report.warn("SYNC", f"Permission denied accessing save folder (disk scan skipped): {save_path}")

    if not save_exists:
        if not any("Permission denied" in w for w in report.warnings):
            report.error("SYNC", f"Save folder does not exist: {save_path}")
    else:
        box_dir = save_path / "news" / "html" / "box_scores"
        if box_dir.exists():
            box_files = list(box_dir.glob("game_box_*.html"))
            db_games = conn.execute("SELECT COUNT(*) FROM games WHERE save_id = ?", (sid,)).fetchone()[0]
            print(f"  Boxscore HTML : {len(box_files)} files on disk / {db_games} games in DB")
            if len(box_files) > db_games + 5:
                report.warn("SYNC", f"Disk has {len(box_files)} boxscores vs {db_games} in DB (may need sync or includes other leagues)")

    rows = conn.execute(
        """SELECT season, COUNT(*) AS g_cnt, MIN(game_date) AS min_d, MAX(game_date) AS max_d
           FROM games WHERE save_id = ? AND league_id = ?
           GROUP BY season ORDER BY season""",
        (sid, league_id),
    ).fetchall()
    ev_by_yr = {
        r["season"]: r["cnt"]
        for r in conn.execute(
            "SELECT season, COUNT(*) AS cnt FROM league_events WHERE save_id = ? GROUP BY season",
            (sid,),
        )
    }
    ms_by_yr = {
        r["season"]: r["cnt"]
        for r in conn.execute(
            "SELECT season, COUNT(*) AS cnt FROM milestones_achieved WHERE save_id = ? AND league_id = ? GROUP BY season",
            (sid, league_id),
        )
    }
    ft_by_yr = {
        r["season"]: r["cnt"]
        for r in conn.execute(
            "SELECT season, COUNT(*) AS cnt FROM special_feats WHERE save_id = ? AND league_id = ? GROUP BY season",
            (sid, league_id),
        )
    }
    exp_bat_by_yr = {
        r["season"]: r["cnt"]
        for r in conn.execute(
            "SELECT season, COUNT(*) AS cnt FROM export_season_batting WHERE save_id = ? AND league_id = ? GROUP BY season",
            (sid, league_id),
        )
    }

    print("\n  Season | Games | Date Range               | Events | Milestones | Feats | ExportBat")
    print("  -------+-------+--------------------------+--------+------------+-------+----------")
    seasons: List[int] = []
    for r in rows:
        yr = int(r["season"])
        seasons.append(yr)
        print(
            f"  {yr:6d} | {r['g_cnt']:5d} | {r['min_d']} ~ {r['max_d']} | "
            f"{ev_by_yr.get(yr, 0):6d} | {ms_by_yr.get(yr, 0):10d} | "
            f"{ft_by_yr.get(yr, 0):5d} | {exp_bat_by_yr.get(yr, 0):9d}"
        )
    print()
    return seasons


# ── Section 2: Almanac Completeness ─────────────────────────────────────────

def audit_almanac(
    conn: sqlite3.Connection,
    save_id: int,
    league_id: int,
    league_abbr: str,
    target_seasons: List[int],
    report: AuditReport,
) -> None:
    print("=" * 72)
    print(f"[2] ALMANAC COMPLETENESS ({league_abbr}, league_id={league_id})")
    print("=" * 72)
    data = api_almanac(league_id=league_id)
    cats = data.get("categories", {})
    is_kbo = "KBO" in league_abbr.upper()
    is_mlb = "MLB" in league_abbr.upper()

    max_ev_by_yr = {
        r["season"]: r["mx"]
        for r in conn.execute(
            "SELECT season, MAX(event_date) AS mx FROM league_events WHERE save_id = ? GROUP BY season",
            (save_id,),
        )
    }

    for yr in sorted(target_seasons, reverse=True):
        ys = str(yr)
        champs = cats.get("champions", {}).get(ys, [])
        bracket = cats.get("brackets", {}).get(ys, {}) or {}
        as_info = cats.get("all_star", {}).get(ys, {}) or {}
        majors = cats.get("major_awards", {}).get(ys, [])
        pos_aw = cats.get("pos_awards", {}).get(ys, [])
        bat_t = cats.get("titles_batting", {}).get(ys, [])
        pit_t = cats.get("titles_pitching", {}).get(ys, [])
        max_ev_dt = max_ev_by_yr.get(yr) or ""
        offseason_synced = bool(max_ev_dt >= f"{yr}-11-15") or (yr < max(target_seasons))

        # Champions check
        finals = [
            c for c in champs
            if ("월드시리즈" in (c.get("label") or "") or "한국시리즈" in (c.get("label") or ""))
        ]
        champ_str = ", ".join(f"{c.get('team_name')} ({c.get('context')})" for c in finals) or "MISSING"
        br_champ = bracket.get("champion")
        if len(finals) == 0:
            report.error("ALMANAC", f"{yr}: Missing World/Korean Series champion (bracket champion={br_champ})")
        elif len(finals) > 1:
            report.warn("ALMANAC", f"{yr}: Multiple WS/KS champion entries ({len(finals)}): {champ_str}")
        elif br_champ and finals[0].get("team_name") and finals[0]["team_name"] != br_champ:
            report.error("ALMANAC", f"{yr}: Champion mismatch — event='{finals[0]['team_name']}' vs bracket='{br_champ}'")

        # All-Star check (structure: {'games': [...], 'rosters': {'AL': [...], 'NL': [...]}})
        as_games = as_info.get("games") or []
        as_rosters = as_info.get("rosters") or {}
        if len(as_games) == 0:
            report.error("ALMANAC", f"{yr}: Missing All-Star Game result")
            as_win, as_score, as_mvp = "", "", ""
        else:
            if len(as_games) > 1:
                report.warn("ALMANAC", f"{yr}: Multiple All-Star Game entries ({len(as_games)}): {[(g.get('date'), g.get('winner'), g.get('mvp_name')) for g in as_games]}")
            g0 = as_games[0]
            as_win = g0.get("winner") or ""
            as_score = g0.get("score") or ""
            as_mvp = g0.get("mvp_name") or ""
            if not as_win or as_win == "올스타전":
                report.error("ALMANAC", f"{yr}: Missing All-Star Game winner")
            if not as_score:
                report.warn("ALMANAC", f"{yr}: Missing All-Star Game score")
            if not as_mvp:
                report.warn("ALMANAC", f"{yr}: Missing All-Star Game MVP")

        al_cnt = 0
        nl_cnt = 0
        if isinstance(as_rosters, list):
            for ros in as_rosters:
                sub = (ros.get("subleague") or "").upper()
                cnt = len(ros.get("starters") or [])
                if sub == "AL":
                    al_cnt += cnt
                elif sub == "NL":
                    nl_cnt += cnt
        elif isinstance(as_rosters, dict):
            al_cnt = len(as_rosters.get("AL") or [])
            nl_cnt = len(as_rosters.get("NL") or [])
        if is_mlb and (al_cnt < 9 or nl_cnt < 9):
            report.warn("ALMANAC", f"{yr}: Sparse All-Star roster (AL={al_cnt}, NL={nl_cnt})")

        # Major / Positional / Titles check
        min_majors = 6 if is_mlb else (2 if is_kbo else 2)
        if len(majors) < min_majors:
            if offseason_synced:
                report.error("ALMANAC", f"{yr}: Too few Major Awards ({len(majors)} < {min_majors})")
            else:
                report.info("ALMANAC", f"{yr}: Offseason awards not yet synced (max event_date={max_ev_dt or 'none'})")
        if is_mlb and len(pos_aw) < 20:
            if offseason_synced:
                report.warn("ALMANAC", f"{yr}: Fewer Positional Awards than expected ({len(pos_aw)})")
        if len(bat_t) < 3:
            report.error("ALMANAC", f"{yr}: Too few Batting Titles ({len(bat_t)})")
        if len(pit_t) < 3:
            report.error("ALMANAC", f"{yr}: Too few Pitching Titles ({len(pit_t)})")

        note = "" if offseason_synced else f" [events up to {max_ev_dt}]"
        print(
            f"  {yr}: WS=[{champ_str}]{note}\n"
            f"        AS=[{as_win or '-'} | {as_score or '-'} | MVP:{as_mvp or '-'} | AL:{al_cnt}/NL:{nl_cnt} | games:{len(as_games)}]\n"
            f"        Awards=[Major:{len(majors)}, Pos:{len(pos_aw)}, BatTitle:{len(bat_t)}, PitTitle:{len(pit_t)}]"
        )
    print()


# ── Section 3: Message Parsing Audit ────────────────────────────────────────

RE_IMPORTANT_CANDIDATE = re.compile(
    r"\b("
    r"World Series|Korean Series|Are Champs|Series MVP|"
    r"All-Star Game|Midseason Classic|All-Star Showcase|All-Star MVP|"
    r"No-Hitter|Perfect Game|Hits for the Cycle|Hit for the Cycle|Four Home Runs|20 Strikeouts|"
    r"Cy Young|Rookie of the Year|Reliever of the Year|Most Valuable Player|Gold Glove|Silver Slugger|"
    r"Hall of Fame|Triple Crown"
    r")\b",
    re.I,
)
RE_BENIGN_IGNORE = re.compile(
    r"(Power Rankings|Preseason Predictions|Draft Pool|Top Prospects|Spring Training|"
    r"Mock Draft|Watch List|Trade Block|Rumors|Shopping|Eyeing|Interested|"
    r"Out of Playoffs|Won't Get Playoff Berth|Miss(?:es|ed)? the Playoffs|"
    r"Player of the Week|Player of the Month|Pitcher of the Month|Rookie of the Month|"
    r"All-Star Voting|All-Star Fan Vote|All-Star Ballot|All-Star Roster|All-Star Game Selection|"
    r"Voting Begins|Rosters Have Been Announced|Selection Announcement Coming|"
    r"Finalists|Award Voting|Odds|Preview|Recap|Standings|Power Poll)",
    re.I,
)
RE_RUMOR_IN_FA = re.compile(
    r"(rumor|rumors|eyeing|interested in|pursuing|targeting|shopping|trade talk|linked to|could sign|expected to sign|might sign|likely to sign|close to|downplays|turns aside)",
    re.I,
)
RE_RUMOR_IN_TRADE = re.compile(
    r"(hope(?:s)? to make deal|\bin talks\b|talking trade|trade rumor|trade chatter|discussing a deal|ready to deal)",
    re.I,
)
RE_ELIM_IN_CHAMP = re.compile(
    r"(out of playoffs|eliminated from (?:playoff|postseason)|won't get playoff|miss(?:es|ed)? the playoffs|will miss the postseason|"
    r"season won't continue in playoffs|playoff hopes officially zero|playoffs won't happen|no chance for|no playoff berth coming|come up short of playoffs)",
    re.I,
)


def audit_messages(
    conn: sqlite3.Connection,
    save: sqlite3.Row,
    target_seasons: List[int],
    report: AuditReport,
) -> None:
    sid = save["id"]
    save_path = Path(save["path"])
    msg_dir = save_path / "messages"
    print("=" * 72)
    print("[3] MESSAGE PARSING & MISCLASSIFICATION AUDIT")
    print("=" * 72)

    # 3A. Scan disk messages for potentially missed important events
    db_mids = {
        r[0] for r in conn.execute("SELECT message_id FROM league_events WHERE save_id = ?", (sid,))
    }
    missed_candidates: List[Tuple[int, str, str]] = []
    parse_mismatch: List[Tuple[int, str, str]] = []
    try:
        msg_dir_exists = msg_dir.exists()
    except PermissionError:
        msg_dir_exists = False
    if msg_dir_exists:
        for p in msg_dir.glob("message*.txt"):
            m = re.match(r"message(\d+)\.txt$", p.name)
            if not m:
                continue
            mid = int(m.group(1))
            if mid in db_mids:
                continue
            try:
                raw = p.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
            if not lines:
                continue
            title = lines[0]
            body = "\n".join(lines[1:])
            # Check if parser WOULD parse it (meaning unsynced!)
            parsed = parse_message_file(p)
            if parsed is not None:
                if is_fluff_event(parsed.title, parsed.clean_body, parsed.event_type):
                    continue
                parse_mismatch.append((mid, parsed.event_type, title[:80]))
                continue
            # Otherwise parser returned None — check if title looks important
            if RE_IMPORTANT_CANDIDATE.search(title) and not RE_BENIGN_IGNORE.search(title):
                # Extra filter: ignore simple news articles about someone "chasing" or "discussing"
                missed_candidates.append((mid, title[:90], body[:100].replace("\n", " ")))

    print(f"  Unsynced parseable messages on disk : {len(parse_mismatch)}")
    for mid, etype, title in parse_mismatch[:15]:
        print(f"    [UNSYNCED] mid={mid} ({etype}): {title}")
    if parse_mismatch:
        report.warn("MESSAGES", f"{len(parse_mismatch)} parseable messages on disk not yet in DB (run sync)")

    print(f"  Ignored important-looking messages  : {len(missed_candidates)}")
    for mid, title, snippet in missed_candidates[:20]:
        print(f"    [IGNORED?] mid={mid}: {title}")
    if missed_candidates:
        report.warn("MESSAGES", f"{len(missed_candidates)} ignored messages matched important keywords (review manually)")

    # 3B. Check DB league_events for misclassifications
    season_filter = ""
    params: List[Any] = [sid]
    if target_seasons:
        placeholders = ",".join("?" for _ in target_seasons)
        season_filter = f" AND season IN ({placeholders})"
        params.extend(target_seasons)

    fa_suspects = []
    trade_suspects = []
    champ_suspects = []
    award_ws_suspects = []

    for r in conn.execute(
        f"SELECT message_id, season, event_date, event_type, title, body FROM league_events WHERE save_id = ?{season_filter}",
        params,
    ):
        et = r["event_type"]
        title = r["title"] or ""
        body = r["body"] or ""
        if et == "signing" and RE_RUMOR_IN_FA.search(title):
            fa_suspects.append((r["message_id"], r["season"], r["event_date"], title))
        if et == "trade" and RE_RUMOR_IN_TRADE.search(title):
            trade_suspects.append((r["message_id"], r["season"], r["event_date"], title))
        if et == "championship" and (RE_ELIM_IN_CHAMP.search(title) or RE_ELIM_IN_CHAMP.search(body[:400])):
            champ_suspects.append((r["message_id"], r["season"], r["event_date"], title))
        if et == "award" and re.search(r"(World Series|Korean Series|Are Champs)", title, re.I):
            if not re.search(r"(MVP|Cy Young|Rookie|Reliever|Gold Glove|Silver Slugger)", title, re.I):
                award_ws_suspects.append((r["message_id"], r["season"], r["event_date"], title))

    print(f"  Suspected FA rumors in DB           : {len(fa_suspects)}")
    for x in fa_suspects[:10]:
        print(f"    [FA-RUMOR?] mid={x[0]} ({x[1]} {x[2]}): {x[3]}")
        report.error("EVENTS", f"Suspected FA rumor mid={x[0]}: {x[3]}")

    print(f"  Suspected Trade rumors in DB        : {len(trade_suspects)}")
    for x in trade_suspects[:10]:
        print(f"    [TRADE-RUMOR?] mid={x[0]} ({x[1]} {x[2]}): {x[3]}")
        report.error("EVENTS", f"Suspected Trade rumor mid={x[0]}: {x[3]}")

    print(f"  Suspected elim msgs in championship : {len(champ_suspects)}")
    for x in champ_suspects[:10]:
        print(f"    [CHAMP-ELIM?] mid={x[0]} ({x[1]} {x[2]}): {x[3]}")
        report.error("EVENTS", f"Playoff elimination misclassified as championship mid={x[0]}: {x[3]}")

    print(f"  Suspected WS/AS msgs in award       : {len(award_ws_suspects)}")
    for x in award_ws_suspects[:10]:
        print(f"    [AWARD-MISCLASS?] mid={x[0]} ({x[1]} {x[2]}): {x[3]}")
        report.warn("EVENTS", f"Possible WS/All-Star misclassified as award mid={x[0]}: {x[3]}")
    print()


# ── Section 4: Boxscore vs Special Feats Cross-Check ────────────────────────

def audit_boxscore_feats(
    conn: sqlite3.Connection,
    save_id: int,
    league_id: int,
    target_seasons: List[int],
    report: AuditReport,
) -> None:
    print("=" * 72)
    print("[4] BOXSCORE vs SPECIAL FEATS CROSS-CHECK")
    print("=" * 72)
    placeholders = ",".join("?" for _ in target_seasons)
    params = [save_id, league_id] + target_seasons

    existing_feats = set()
    for r in conn.execute(
        f"SELECT feat_type, game_id, COALESCE(player_id, 0) AS pid FROM special_feats "
        f"WHERE save_id = ? AND league_id = ? AND season IN ({placeholders})",
        params,
    ):
        existing_feats.add((r["feat_type"], r["game_id"], r["pid"]))

    # Map existing feat_types in DB for reference
    feat_types = {ft for ft, _, _ in existing_feats}
    print(f"  Active feat_types in target seasons : {sorted(feat_types)}")

    # Map rule_id -> (stat_type, stat_key, threshold) for game-level special_feats
    rule_meta: Dict[int, Tuple[str, str, int]] = {}
    for r in conn.execute("SELECT id, stat_type, stat_key, threshold FROM milestone_rules WHERE scope = 'game'"):
        rule_meta[int(r["id"])] = (r["stat_type"], r["stat_key"], int(r["threshold"]))

    by_gp: Dict[Tuple[int, int], List[Tuple[str, Optional[str], Optional[int]]]] = {}
    team_feats_by_game: Dict[int, set] = {}
    for r in conn.execute(
        f"SELECT feat_type, game_id, COALESCE(player_id, 0) AS pid, rule_id FROM special_feats "
        f"WHERE save_id = ? AND league_id = ? AND season IN ({placeholders})",
        params,
    ):
        ft = r["feat_type"]
        gid = int(r["game_id"])
        pid = int(r["pid"])
        rid = r["rule_id"]
        sk, th = (rule_meta[rid][1], rule_meta[rid][2]) if (rid and rid in rule_meta) else (None, None)
        by_gp.setdefault((gid, pid), []).append((ft, sk, th))
        if pid == 0:
            team_feats_by_game.setdefault(gid, set()).add(ft)

    checks = [
        (
            "Single-pitcher No-Hitter (outs>=27, h=0, starter)",
            f"""SELECT gp.season, gp.game_date, gp.game_id, gp.player_id, p.name, gp.outs, gp.h, gp.bb, gp.k
                FROM game_pitching gp
                LEFT JOIN players p ON p.save_id = gp.save_id AND p.player_id = gp.player_id
                WHERE gp.save_id = ? AND gp.league_id = ? AND gp.season IN ({placeholders})
                  AND gp.is_starter = 1 AND gp.outs >= 27 AND gp.h = 0""",
            lambda gid, pid: any(ft in ("no_hitter", "perfect_game") for ft, _, _ in by_gp.get((gid, pid), []))
            or ("team_no_hitter" in team_feats_by_game.get(gid, set())),
        ),
        (
            "Hitting for the Cycle",
            f"""SELECT gb.season, gb.game_date, gb.game_id, gb.player_id, p.name, gb.h, gb.doubles, gb.triples, gb.hr
                FROM game_batting gb
                LEFT JOIN players p ON p.save_id = gb.save_id AND p.player_id = gb.player_id
                WHERE gb.save_id = ? AND gb.league_id = ? AND gb.season IN ({placeholders})
                  AND (gb.h - gb.doubles - gb.triples - gb.hr) >= 1
                  AND gb.doubles >= 1 AND gb.triples >= 1 AND gb.hr >= 1""",
            lambda gid, pid: any(ft == "cycle" for ft, _, _ in by_gp.get((gid, pid), [])),
        ),
        (
            "3+ HR Game",
            f"""SELECT gb.season, gb.game_date, gb.game_id, gb.player_id, p.name, gb.hr
                FROM game_batting gb
                LEFT JOIN players p ON p.save_id = gb.save_id AND p.player_id = gb.player_id
                WHERE gb.save_id = ? AND gb.league_id = ? AND gb.season IN ({placeholders})
                  AND gb.hr >= 3""",
            lambda gid, pid: any(sk == "hr" and (th or 0) >= 3 for _, sk, th in by_gp.get((gid, pid), [])),
        ),
        (
            "12+ Strikeout Game",
            f"""SELECT gp.season, gp.game_date, gp.game_id, gp.player_id, p.name, gp.k
                FROM game_pitching gp
                LEFT JOIN players p ON p.save_id = gp.save_id AND p.player_id = gp.player_id
                WHERE gp.save_id = ? AND gp.league_id = ? AND gp.season IN ({placeholders})
                  AND gp.k >= 12""",
            lambda gid, pid: any(sk == "k" and (th or 0) >= 12 for _, sk, th in by_gp.get((gid, pid), [])),
        ),
        (
            "5+ Hit Game",
            f"""SELECT gb.season, gb.game_date, gb.game_id, gb.player_id, p.name, gb.h
                FROM game_batting gb
                LEFT JOIN players p ON p.save_id = gb.save_id AND p.player_id = gb.player_id
                WHERE gb.save_id = ? AND gb.league_id = ? AND gb.season IN ({placeholders})
                  AND gb.h >= 5""",
            lambda gid, pid: any(sk == "h" and (th or 0) >= 5 for _, sk, th in by_gp.get((gid, pid), [])),
        ),
    ]

    for label, sql, matcher in checks:
        rows = conn.execute(sql, params).fetchall()
        missing = [dict(r) for r in rows if not matcher(int(r["game_id"]), int(r["player_id"]))]
        status = "OK" if not missing else f"MISSING {len(missing)}/{len(rows)}"
        print(f"  {label:50s}: {len(rows):4d} found | {status}")
        if missing:
            report.error("FEATS", f"{label}: {len(missing)} boxscore performances missing from special_feats")
            for m in missing[:5]:
                print(f"    -> {m}")
    print()


# ── Section 5: Milestone Integrity & Export Stat Coverage ───────────────────

def audit_milestones(
    conn: sqlite3.Connection,
    save_id: int,
    league_id: int,
    target_seasons: List[int],
    report: AuditReport,
) -> None:
    print("=" * 72)
    print("[5] MILESTONE INTEGRITY & EXPORT STAT COVERAGE")
    print("=" * 72)
    placeholders = ",".join("?" for _ in target_seasons)
    params = [save_id, league_id] + target_seasons

    # Orphan player_ids (exclude player_id = 0 which represents team milestones)
    orphans = conn.execute(
        f"""SELECT COUNT(*) FROM milestones_achieved m
            LEFT JOIN players p ON p.save_id = m.save_id AND p.player_id = m.player_id
            WHERE m.save_id = ? AND m.league_id = ? AND m.season IN ({placeholders})
              AND m.player_id IS NOT NULL AND m.player_id > 0 AND p.player_id IS NULL""",
        params,
    ).fetchone()[0]
    print(f"  Orphan player_id in milestones      : {orphans}")
    if orphans:
        report.warn("MILESTONES", f"{orphans} milestones reference missing player_id")

    # Empty achieved_date
    empty_dt = conn.execute(
        f"""SELECT COUNT(*) FROM milestones_achieved
            WHERE save_id = ? AND league_id = ? AND season IN ({placeholders})
              AND (achieved_date IS NULL OR achieved_date = '')""",
        params,
    ).fetchone()[0]
    print(f"  Empty achieved_date in milestones   : {empty_dt}")
    if empty_dt:
        report.error("MILESTONES", f"{empty_dt} milestones have empty achieved_date")

    # Export stat coverage per season (important for official-corrected season milestones & titles)
    for yr in sorted(target_seasons, reverse=True):
        eb = conn.execute(
            "SELECT COUNT(*) FROM export_season_batting WHERE save_id = ? AND league_id = ? AND season = ?",
            (save_id, league_id, yr),
        ).fetchone()[0]
        ep = conn.execute(
            "SELECT COUNT(*) FROM export_season_pitching WHERE save_id = ? AND league_id = ? AND season = ?",
            (save_id, league_id, yr),
        ).fetchone()[0]
        g_cnt = conn.execute(
            "SELECT COUNT(*) FROM games WHERE save_id = ? AND league_id = ? AND season = ?",
            (save_id, league_id, yr),
        ).fetchone()[0]
        # Completed season check: if > 2000 games (MLB) or > 600 games (KBO), expect export stats
        note = "OK" if (eb > 0 and ep > 0) else "NO EXPORT STATS (using boxscore sum)"
        print(f"  {yr} Official Export Stats         : bat={eb:4d}, pit={ep:4d} (games={g_cnt}) -> {note}")
        if g_cnt >= 600 and (eb == 0 or ep == 0):
            report.warn("EXPORT", f"{yr}: Completed season has no official export stats (bat={eb}, pit={ep})")

    # Breakdown of milestones by scope for latest target season
    latest_yr = max(target_seasons)
    scope_rows = conn.execute(
        """SELECT r.scope, r.stat_type, COUNT(*) AS cnt
           FROM milestones_achieved m
           JOIN milestone_rules r ON r.id = m.rule_id
           WHERE m.save_id = ? AND m.league_id = ? AND m.season = ?
           GROUP BY r.scope, r.stat_type ORDER BY r.scope, r.stat_type""",
        (save_id, league_id, latest_yr),
    ).fetchall()
    print(f"\n  {latest_yr} Milestones by scope/type:")
    for r in scope_rows:
        print(f"    {r['scope']:10s} / {r['stat_type']:10s} : {r['cnt']}")
    print()


# ── Main ────────────────────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(description="Audit OOTP Milestone Tracker save data integrity.")
    parser.add_argument("--save-id", type=int, default=None, help="Target save_id (default: active save)")
    parser.add_argument("--league-id", type=int, default=None, help="Target league_id (default: league with most games)")
    parser.add_argument("--season", type=int, default=None, help="Audit only a specific season")
    parser.add_argument("--sync-first", action="store_true", help="Run sync_save before auditing")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if any errors are found")
    args = parser.parse_args()

    if args.sync_first:
        from app.tracker import sync_save
        with get_conn() as conn:
            save = _get_save(conn, args.save_id)
            sid = save["id"]
        print(f"Running sync_save({sid})...")
        res = sync_save(sid)
        print(f"Sync complete: {res}\n")

    report = AuditReport()
    with get_conn() as conn:
        save = _get_save(conn, args.save_id)
        sid = save["id"]
        league_id, league_abbr = _get_primary_league(conn, sid, args.league_id)
        all_seasons = audit_save_status(conn, save, league_id, report)
        target_seasons = [args.season] if args.season else all_seasons
        if not target_seasons:
            print("No seasons to audit.")
            return 0

        audit_almanac(conn, sid, league_id, league_abbr, target_seasons, report)
        audit_messages(conn, save, target_seasons, report)
        audit_boxscore_feats(conn, sid, league_id, target_seasons, report)
        audit_milestones(conn, sid, league_id, target_seasons, report)

    print("=" * 72)
    print(f"AUDIT SUMMARY: {len(report.errors)} ERROR(s), {len(report.warnings)} WARNING(s)")
    print("=" * 72)
    for e in report.errors:
        print(f"  [ERROR] {e}")
    for w in report.warnings:
        print(f"  [WARN]  {w}")
    if not report.errors and not report.warnings:
        print("  ALL CHECKS PASSED CLEANLY!")

    if args.strict and report.errors:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
