import csv
import json
import re
import shutil
import sqlite3
import struct
import sys
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from .config import APP_DATA_DIR, DEFAULT_OOTP_SAVES_DIR
from .database import get_conn
from .localization import CURATED_TEAMS, contains_hangul, sync_localization_from_db
from .parsers.box_score import ParsedBoxScore, parse_box_score_file
from .parsers.event_details import is_fluff_event, parse_signing_event, parse_trade_events
from .parsers.exports import parse_batting_export, parse_pitching_export, parse_roster_names
from .parsers.game_log import extract_milestone_play_context, parse_game_log_summary
from .parsers.messages import (
    _clean_ootp_tags,
    extract_date_from_text,
    parse_message_file,
    resolve_message_date,
    scan_message_date_anchors,
)
from .sabermetrics import (
    calc_batting_advanced,
    calc_pitching_advanced,
    compute_and_store_league_contexts,
    get_player_season_park_factors,
    load_league_contexts,
    sync_season_park_factors,
)

# Traditional 30 MLB franchise names (used only to flag expansion teams automatically)
CLASSIC_MLB_TEAMS = {
    "Arizona Diamondbacks", "Atlanta Braves", "Baltimore Orioles", "Boston Red Sox",
    "Chicago Cubs", "Chicago White Sox", "Cincinnati Reds", "Cleveland Guardians",
    "Colorado Rockies", "Detroit Tigers", "Houston Astros", "Kansas City Royals",
    "Los Angeles Angels", "Los Angeles Dodgers", "Miami Marlins", "Milwaukee Brewers",
    "Minnesota Twins", "New York Mets", "New York Yankees", "Athletics",
    "Oakland Athletics", "Sacramento Athletics", "Las Vegas Athletics",
    "Philadelphia Phillies", "Pittsburgh Pirates", "San Diego Padres",
    "San Francisco Giants", "Seattle Mariners", "St. Louis Cardinals",
    "Tampa Bay Rays", "Texas Rangers", "Toronto Blue Jays", "Washington Nationals",
}
CLASSIC_MLB_TEAMS_KO = {
    CURATED_TEAMS[en] for en in CLASSIC_MLB_TEAMS if en in CURATED_TEAMS
} | {
    "로스앤젤레스 에인절스", "로스앤젤레스 다저스", "탬파베이 레이즈",
}

DEFAULT_TRACKED_LEAGUE_KEYWORDS = ("MAJOR LEAGUE BASEBALL", "메이저리그", "KBO")
_RE_ABBR_EN = re.compile(r"^[A-Z]\.\s+")
_RE_OFFSEASON_SIGNAL_TITLE = re.compile(
    r"The\s+Offseason\s+Begins|오프시즌\s*시작|Winter\s+Meetings|윈터\s*미팅",
    re.IGNORECASE,
)

# In-process file mtime caches to skip re-opening unchanged untracked box scores and processed messages
_SKIPPED_BOX_MTIME_CACHE: Dict[Tuple[int, str, bool], float] = {}
_SKIPPED_MSG_MTIME_CACHE: Dict[Tuple[int, str], float] = {}


def _invalidate_scan_caches(save_id: Optional[int] = None) -> None:
    if save_id is None:
        _SKIPPED_BOX_MTIME_CACHE.clear()
        _SKIPPED_MSG_MTIME_CACHE.clear()
        return
    for k in [k for k in _SKIPPED_BOX_MTIME_CACHE if k[0] == save_id]:
        _SKIPPED_BOX_MTIME_CACHE.pop(k, None)
    for k in [k for k in _SKIPPED_MSG_MTIME_CACHE if k[0] == save_id]:
        _SKIPPED_MSG_MTIME_CACHE.pop(k, None)


def _should_keep_existing_en_name(existing: Optional[str], incoming: str) -> bool:
    """
    When an English save transitions to Korean play, preserve existing full English names
    in DB (so EN mode & curated EN->KO localization keep working cleanly), while allowing
    Korean names for newly debuted players or abbreviated English names ('A. Smith').
    """
    if not existing or not incoming:
        return False
    ex = existing.strip()
    inc = incoming.strip()
    if contains_hangul(inc) and not contains_hangul(ex) and not _RE_ABBR_EN.match(ex):
        return True
    return False


def get_saves_dir() -> Path:
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM app_settings WHERE key = 'ootp_saves_dir'").fetchone()
        if row and row["value"].strip():
            return Path(row["value"].strip())
    return DEFAULT_OOTP_SAVES_DIR


def discover_ootp_saves(saves_dir: Optional[Path] = None) -> List[Dict[str, str]]:
    target = saves_dir if saves_dir is not None else get_saves_dir()
    try:
        if not target.exists():
            return []
        found = []
        for p in sorted(target.iterdir()):
            if p.is_dir() and p.name.endswith(".lg"):
                found.append({"name": p.name, "path": str(p)})
        return found
    except OSError:
        return []


def register_or_activate_save(save_path: str) -> Dict[str, Any]:
    p = Path(save_path)
    if not p.exists():
        raise FileNotFoundError(f"Save folder not found: {save_path}")
    name = p.name
    with get_conn() as conn:
        conn.execute("UPDATE saves SET is_active = 0")
        row = conn.execute("SELECT * FROM saves WHERE path = ?", (str(p),)).fetchone()
        if row:
            conn.execute("UPDATE saves SET is_active = 1 WHERE id = ?", (row["id"],))
            save_id = row["id"]
        else:
            cur = conn.execute(
                "INSERT INTO saves (name, path, is_active) VALUES (?, ?, 1)",
                (name, str(p)),
            )
            save_id = cur.lastrowid
        row = conn.execute("SELECT * FROM saves WHERE id = ?", (save_id,)).fetchone()
        return dict(row)


def get_active_save() -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM saves WHERE is_active = 1 LIMIT 1").fetchone()
        if not row:
            row = conn.execute("SELECT * FROM saves ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None


EXCLUDED_MINOR_KEYWORDS = (
    "FUTURES", "MINOR", "ROOKIE", "SPRING", "FALL", "ARIZONA", "COMPLEX",
    "퓨처스", "마이너", "루키", "시범경기", "애리조나", "콤플렉스",
)


def _is_default_tracked_league(league_name: str) -> int:
    up = league_name.upper()
    if any(ex in up for ex in EXCLUDED_MINOR_KEYWORDS):
        return 0
    return 1 if any(k in up for k in DEFAULT_TRACKED_LEAGUE_KEYWORDS) else 0


def _detect_expansion_flag(league_name: str, team_name: str) -> int:
    up_t = team_name.upper()
    if "ALL-STARS" in up_t or "FUTURE STARS" in up_t or "올스타" in team_name or "퓨처스" in team_name:
        return 0
    if "MAJOR LEAGUE BASEBALL" in league_name.upper() or "메이저리그" in league_name:
        return 0 if (team_name in CLASSIC_MLB_TEAMS or team_name in CLASSIC_MLB_TEAMS_KO) else 1
    return 0


def _detect_special_feats_for_game(
    box: ParsedBoxScore,
) -> List[Tuple[str, str, int, int, Optional[int], str, str, dict]]:
    """
    Returns list of tuples:
      (feat_type, feat_label, team_id, opponent_team_id, player_id, player_name, summary, details_dict)
    """
    feats: List[Tuple[str, str, int, int, Optional[int], str, str, dict]] = []

    sides = [
        (box.away_team_id, box.away_team_name, box.home_team_id, box.home_team_name,
         box.away_batting, box.away_pitching, box.home_hits, box.away_score, box.home_score),
        (box.home_team_id, box.home_team_name, box.away_team_id, box.away_team_name,
         box.home_batting, box.home_pitching, box.away_hits, box.home_score, box.away_score),
    ]

    for (
        tid, tname, opp_id, opp_name,
        batters, pitchers, opp_hits, team_runs, opp_runs
    ) in sides:
        # 1. Individual batting feats
        starters = [b for b in batters if b.is_starter]
        for b in batters:
            singles = b.h - (b.doubles + b.triples + b.hr)
            if singles >= 1 and b.doubles >= 1 and b.triples >= 1 and b.hr >= 1:
                feats.append((
                    "cycle",
                    "사이클링 히트",
                    tid, opp_id, b.player_id, b.name,
                    f"{b.name} ({tname}) 사이클링 히트! {b.ab}타수 {b.h}안타 (2루타 {b.doubles}, 3루타 {b.triples}, 홈런 {b.hr}, {b.rbi}타점)",
                    {"ab": b.ab, "h": b.h, "2b": b.doubles, "3b": b.triples, "hr": b.hr, "rbi": b.rbi, "r": b.r},
                ))
            if b.hr >= 3:
                feats.append((
                    "multi_hr_3plus",
                    f"1경기 {b.hr}홈런",
                    tid, opp_id, b.player_id, b.name,
                    f"{b.name} ({tname}) 1경기 {b.hr}홈런! ({b.ab}타수 {b.h}안타 {b.rbi}타점)",
                    {"ab": b.ab, "h": b.h, "hr": b.hr, "rbi": b.rbi},
                ))
            if b.h >= 5:
                feats.append((
                    "five_hit_game",
                    f"1경기 {b.h}안타",
                    tid, opp_id, b.player_id, b.name,
                    f"{b.name} ({tname}) 1경기 {b.h}안타 맹타! ({b.ab}타수 {b.h}안타 {b.rbi}타점)",
                    {"ab": b.ab, "h": b.h, "hr": b.hr, "rbi": b.rbi},
                ))

        # 2. Team batting feats (All Starters Hit / Run / RBI)
        if len(starters) >= 9:
            if all(b.h >= 1 for b in starters):
                feats.append((
                    "all_starters_hit",
                    "선발 전원 안타",
                    tid, opp_id, 0, tname,
                    f"{tname} 선발 타자 {len(starters)}명 전원 안타 달성! (vs {opp_name}, {team_runs}-{opp_runs})",
                    {"starters": [{"player_id": b.player_id, "name": b.name, "h": b.h, "ab": b.ab} for b in starters]},
                ))
            if all(b.r >= 1 for b in starters):
                feats.append((
                    "all_starters_run",
                    "선발 전원 득점",
                    tid, opp_id, 0, tname,
                    f"{tname} 선발 타자 {len(starters)}명 전원 득점 달성! (vs {opp_name}, {team_runs}-{opp_runs})",
                    {"starters": [{"player_id": b.player_id, "name": b.name, "r": b.r} for b in starters]},
                ))
            if all(b.rbi >= 1 for b in starters):
                feats.append((
                    "all_starters_rbi",
                    "선발 전원 타점",
                    tid, opp_id, 0, tname,
                    f"{tname} 선발 타자 {len(starters)}명 전원 타점 달성! (vs {opp_name}, {team_runs}-{opp_runs})",
                    {"starters": [{"player_id": b.player_id, "name": b.name, "rbi": b.rbi} for b in starters]},
                ))

        # 3. Pitching feats (No-Hitter, Perfect Game, Team No-Hitter, Maddux, 14+ K)
        total_outs = sum(p.outs for p in pitchers)
        if opp_hits == 0 and total_outs >= 27 and len(pitchers) >= 1:
            if len(pitchers) == 1:
                p = pitchers[0]
                if p.bf == p.outs and p.bb == 0 and opp_runs == 0:
                    feats.append((
                        "perfect_game",
                        "퍼펙트게임",
                        tid, opp_id, p.player_id, p.name,
                        f"{p.name} ({tname}) 퍼펙트게임 달성! ({p.outs//3}이닝 {p.k}탈삼진 {p.pitches}구, vs {opp_name})",
                        {"outs": p.outs, "k": p.k, "bb": p.bb, "pitches": p.pitches},
                    ))
                else:
                    feats.append((
                        "no_hitter",
                        "노히트노런",
                        tid, opp_id, p.player_id, p.name,
                        f"{p.name} ({tname}) 노히트노런 달성! ({p.outs//3}이닝 {p.bb}볼넷 {p.k}탈삼진 {p.pitches}구, vs {opp_name})",
                        {"outs": p.outs, "k": p.k, "bb": p.bb, "pitches": p.pitches},
                    ))
            else:
                names_str = ", ".join(p.name for p in pitchers)
                feats.append((
                    "team_no_hitter",
                    "팀 노히트노런",
                    tid, opp_id, 0, tname,
                    f"{tname} 팀 노히트노런 달성! ({len(pitchers)}명 합작: {names_str}, vs {opp_name})",
                    {"pitchers": [{"player_id": p.player_id, "name": p.name, "outs": p.outs, "k": p.k, "bb": p.bb} for p in pitchers]},
                ))

        # Individual pitching: Maddux & 14+ K
        if len(pitchers) == 1:
            p = pitchers[0]
            if p.outs >= 27 and p.r == 0 and 0 < p.pitches < 100 and opp_hits > 0:
                feats.append((
                    "maddux",
                    "매덕스 (100구 미만 완봉)",
                    tid, opp_id, p.player_id, p.name,
                    f"{p.name} ({tname}) 매덕스 달성! ({p.outs//3}이닝 {p.h}피안타 무실점 {p.pitches}구, vs {opp_name})",
                    {"outs": p.outs, "h": p.h, "k": p.k, "bb": p.bb, "pitches": p.pitches},
                ))
        for p in pitchers:
            if p.k >= 14:
                feats.append((
                    "high_k_14plus",
                    f"1경기 {p.k}탈삼진",
                    tid, opp_id, p.player_id, p.name,
                    f"{p.name} ({tname}) 1경기 {p.k}탈삼진! ({p.outs//3}.{p.outs%3}이닝 {p.h}피안타 {p.er}자책, vs {opp_name})",
                    {"outs": p.outs, "k": p.k, "h": p.h, "er": p.er, "pitches": p.pitches},
                ))

    return feats


def _parse_world_dat_header(world_dat_path: Path) -> Optional[Dict[str, Any]]:
    """
    Reads the current in-game date and real-world save timestamp from OOTP's world.dat header.
    Verified layout (OOTP 27):
      offset 0..4   : b'\\x00OOTP'
      offset 25..34 : b'world.dat'
      offset 75..86 : int32 LE (game_day, game_month, game_year)
      offset 87..110: int32 LE (real_day, real_month, real_year, real_hour, real_min, real_sec)
    """
    if not world_dat_path.exists():
        return None
    try:
        with world_dat_path.open("rb") as f:
            raw = f.read(128)
        if len(raw) < 112 or raw[:5] != b"\x00OOTP" or b"world.dat" not in raw[:64]:
            return None
        g_day, g_month, g_year = struct.unpack_from("<3i", raw, 75)
        if not (1900 <= g_year <= 2200 and 1 <= g_month <= 12 and 1 <= g_day <= 31):
            return None
        game_dt = date(g_year, g_month, g_day).isoformat()

        r_day, r_month, r_year, r_hour, r_min, r_sec = struct.unpack_from("<6i", raw, 87)
        saved_at = None
        if 2000 <= r_year <= 2200 and 1 <= r_month <= 12 and 1 <= r_day <= 31 and 0 <= r_hour <= 23 and 0 <= r_min <= 59 and 0 <= r_sec <= 59:
            saved_at = f"{r_year:04d}-{r_month:02d}-{r_day:02d} {r_hour:02d}:{r_min:02d}:{r_sec:02d}"
        return {
            "world_date": game_dt,
            "saved_at": saved_at,
            "world_mtime": world_dat_path.stat().st_mtime,
        }
    except Exception:
        return None


def read_save_world_info(save_path: Path) -> Optional[Dict[str, Any]]:
    """Returns parsed world.dat date/timestamp info plus auto-save info if available."""
    info = _parse_world_dat_header(save_path / "world.dat")
    if not info:
        return None
    flag_path = save_path / "flag_save_completed.dat"
    save_mtime = info["world_mtime"]
    if flag_path.exists():
        try:
            save_mtime = max(save_mtime, flag_path.stat().st_mtime)
        except OSError:
            pass
    info["save_mtime"] = save_mtime

    auto_info = _parse_world_dat_header(save_path / "auto-save" / "world.dat")
    info["autosave_date"] = auto_info["world_date"] if auto_info else None
    info["autosave_saved_at"] = auto_info["saved_at"] if auto_info else None
    return info


def _is_blocked_by_rollback_cutoff(
    file_date: Optional[str],
    file_mtime: float,
    cutoff_date: Optional[str],
    cutoff_inclusive: bool,
    cutoff_mtime: Optional[float],
) -> bool:
    """
    Returns True if a box score or message file is an orphan leftover from a pre-crash timeline
    that falls within the rolled-back date range and has not been overwritten since the rollback.
    """
    if not cutoff_date or cutoff_mtime is None or not file_date:
        return False
    in_range = (file_date >= cutoff_date) if cutoff_inclusive else (file_date > cutoff_date)
    return in_range and (file_mtime <= cutoff_mtime)


def _get_running_ootp_process_info() -> Dict[str, Any]:
    """
    Fast (<2ms) Windows API check for a running OOTP process (`ootp*.exe`) and its start time.
    Used to distinguish normal unsaved play (same OOTP session) from crash/restart rollbacks.
    """
    if sys.platform != "win32":
        return {"running": None, "pid": None, "name": None, "start_time": None}
    try:
        import ctypes
        from ctypes import wintypes

        TH32CS_SNAPPROCESS = 0x00000002
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        k32 = ctypes.windll.kernel32
        k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        k32.OpenProcess.restype = wintypes.HANDLE

        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == INVALID_HANDLE_VALUE:
            return {"running": None, "pid": None, "name": None, "start_time": None}

        found_pid = None
        found_name = None
        found_start = None
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            ok = k32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                exe = (entry.szExeFile or "").lower()
                if exe.startswith("ootp") and exe.endswith(".exe"):
                    pid = int(entry.th32ProcessID)
                    start_ts = None
                    hproc = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                    if hproc:
                        try:
                            ft_c, ft_e, ft_k, ft_u = FILETIME(), FILETIME(), FILETIME(), FILETIME()
                            if k32.GetProcessTimes(
                                hproc,
                                ctypes.byref(ft_c),
                                ctypes.byref(ft_e),
                                ctypes.byref(ft_k),
                                ctypes.byref(ft_u),
                            ):
                                ticks = (ft_c.dwHighDateTime << 32) | ft_c.dwLowDateTime
                                start_ts = (ticks - 116444736000000000) / 10_000_000.0
                        finally:
                            k32.CloseHandle(hproc)
                    if found_start is None or (start_ts is not None and start_ts > found_start):
                        found_pid = pid
                        found_name = entry.szExeFile
                        found_start = start_ts
                ok = k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            k32.CloseHandle(snap)

        return {
            "running": found_pid is not None,
            "pid": found_pid,
            "name": found_name,
            "start_time": found_start,
        }
    except Exception:
        return {"running": None, "pid": None, "name": None, "start_time": None}


def get_save_rollback_status(save_id: int) -> Dict[str, Any]:
    """
    Compares OOTP's saved world.dat date against the tracker DB to detect unsaved/post-crash
    future records and preview exact rollback counts.
    """
    with get_conn() as conn:
        save_row = conn.execute("SELECT * FROM saves WHERE id = ?", (save_id,)).fetchone()
        if not save_row:
            raise ValueError(f"Save {save_id} not found")
        save_path = Path(save_row["path"])

        db_max_game_date = conn.execute(
            "SELECT MAX(game_date) FROM games WHERE save_id = ?", (save_id,)
        ).fetchone()[0]
        db_max_event_date = conn.execute(
            "SELECT MAX(event_date) FROM league_events WHERE save_id = ?", (save_id,)
        ).fetchone()[0]

        world_info = read_save_world_info(save_path)
        world_date = world_info["world_date"] if world_info else None
        save_mtime = world_info["save_mtime"] if world_info else None

        # Check whether games on world_date itself were played AFTER the save completed
        # (OOTP auto-save runs on the morning of world_date before that day's games are simulated)
        include_world_date_recommended = False
        world_date_games_count = 0
        if world_date and save_mtime is not None:
            box_dir = save_path / "news" / "html" / "box_scores"
            wd_rows = conn.execute(
                "SELECT box_file, box_mtime FROM games WHERE save_id = ? AND game_date = ?",
                (save_id, world_date),
            ).fetchall()
            world_date_games_count = len(wd_rows)
            for r in wd_rows:
                mt = r["box_mtime"]
                if mt is None and r["box_file"]:
                    p = box_dir / r["box_file"]
                    if p.exists():
                        try:
                            mt = p.stat().st_mtime
                        except OSError:
                            mt = None
                if mt is not None and mt > save_mtime + 0.05:
                    include_world_date_recommended = True
                    break

        def _count_impact(target_dt: str, inclusive: bool) -> Dict[str, int]:
            op = ">=" if inclusive else ">"
            g_cnt = conn.execute(
                f"SELECT COUNT(*) FROM games WHERE save_id = ? AND game_date {op} ?",
                (save_id, target_dt),
            ).fetchone()[0]
            f_cnt = conn.execute(
                f"SELECT COUNT(*) FROM special_feats WHERE save_id = ? AND game_date {op} ?",
                (save_id, target_dt),
            ).fetchone()[0]
            m_cnt = conn.execute(
                f"SELECT COUNT(*) FROM milestones_achieved WHERE save_id = ? AND achieved_date {op} ?",
                (save_id, target_dt),
            ).fetchone()[0]
            e_cnt = conn.execute(
                f"SELECT COUNT(*) FROM league_events WHERE save_id = ? AND event_date {op} ?",
                (save_id, target_dt),
            ).fetchone()[0]
            t_season = int(target_dt[:4])
            exp_cnt = conn.execute(
                "SELECT COUNT(*) FROM export_season_batting WHERE save_id = ? AND season >= ?",
                (save_id, t_season),
            ).fetchone()[0] + conn.execute(
                "SELECT COUNT(*) FROM export_season_pitching WHERE save_id = ? AND season >= ?",
                (save_id, t_season),
            ).fetchone()[0]
            return {
                "games": g_cnt,
                "feats": f_cnt,
                "milestones": m_cnt,
                "events": e_cnt,
                "export_season_rows": exp_cnt,
            }

        impact_after = _count_impact(world_date, False) if world_date else None
        impact_inclusive = _count_impact(world_date, True) if world_date else None

        has_unsaved_future = False
        if world_date and db_max_game_date:
            if db_max_game_date > world_date:
                has_unsaved_future = True
            elif db_max_game_date == world_date and include_world_date_recommended and world_date_games_count > 0:
                has_unsaved_future = True

        # Distinguish normal unsaved play (between monthly auto-saves) from actual crash/rollback:
        # 1. Date regression: a game on [world_date, db_max_game_date) was written AFTER db_max_game_date
        #    (proves OOTP reloaded at world_date and re-simulated forward).
        # 2. OOTP restarted: ootp*.exe is running, but its process StartTime is AFTER the latest
        #    unsaved box score mtime (proves those unsaved games came from a prior crashed session).
        # 3. OOTP not running: ootp*.exe is closed yet DB has games ahead of world.dat
        #    (normal exit always saves world.dat, so this indicates a crash or unsaved exit).
        # 4. Otherwise (OOTP running in the same session, no date regression): normal unsaved play!
        ootp_proc = _get_running_ootp_process_info() if has_unsaved_future else {
            "running": None, "pid": None, "name": None, "start_time": None
        }
        date_regression = False
        max_unsaved_mtime = None
        if has_unsaved_future and world_date and db_max_game_date:
            op_unsaved = ">=" if include_world_date_recommended else ">"
            max_unsaved_mtime = conn.execute(
                f"SELECT MAX(box_mtime) FROM games WHERE save_id = ? AND game_date {op_unsaved} ?",
                (save_id, world_date),
            ).fetchone()[0]
            if db_max_game_date > world_date:
                max_dt_mtime = conn.execute(
                    "SELECT MAX(box_mtime) FROM games WHERE save_id = ? AND game_date = ?",
                    (save_id, db_max_game_date),
                ).fetchone()[0]
                if max_dt_mtime is not None:
                    reg_row = conn.execute(
                        """SELECT 1 FROM games
                           WHERE save_id = ? AND game_date >= ? AND game_date < ?
                             AND box_mtime IS NOT NULL AND box_mtime > ?
                           LIMIT 1""",
                        (save_id, world_date, db_max_game_date, max_dt_mtime + 5.0),
                    ).fetchone()
                    date_regression = reg_row is not None

        rollback_reason = "clean"
        needs_attention = False
        if has_unsaved_future:
            if date_regression:
                rollback_reason = "date_regression"
                needs_attention = True
            elif ootp_proc["running"] is False:
                rollback_reason = "ootp_not_running"
                needs_attention = True
            elif (
                ootp_proc["running"] is True
                and ootp_proc["start_time"] is not None
                and max_unsaved_mtime is not None
                and ootp_proc["start_time"] > max_unsaved_mtime + 2.0
            ):
                rollback_reason = "ootp_restarted"
                needs_attention = True
            else:
                rollback_reason = "normal_unsaved"
                needs_attention = False

        return {
            "save_id": save_id,
            "save_name": save_row["name"],
            "world_date": world_date,
            "saved_at": world_info["saved_at"] if world_info else None,
            "save_mtime": save_mtime,
            "autosave_date": world_info["autosave_date"] if world_info else None,
            "autosave_saved_at": world_info["autosave_saved_at"] if world_info else None,
            "db_max_game_date": db_max_game_date,
            "db_max_event_date": db_max_event_date,
            "world_date_games_count": world_date_games_count,
            "include_world_date_recommended": include_world_date_recommended,
            "has_unsaved_future": has_unsaved_future,
            "rollback_reason": rollback_reason,
            "ootp_running": ootp_proc["running"],
            "ootp_start_time": ootp_proc["start_time"],
            "needs_attention": needs_attention,
            "impact_after": impact_after,
            "impact_inclusive": impact_inclusive,
            "active_cutoff": {
                "date": save_row["rollback_cutoff_date"],
                "inclusive": bool(save_row["rollback_cutoff_inclusive"]),
                "mtime": save_row["rollback_cutoff_mtime"],
            }
            if save_row["rollback_cutoff_date"]
            else None,
        }


def rollback_save_to_date(
    save_id: int,
    target_date: str,
    include_target_date: bool = False,
    quarantine_files: bool = False,
) -> Dict[str, Any]:
    """
    Rolls back tracker DB records after (or on and after) `target_date` to recover from an OOTP crash/reload.
    Sets a rollback mtime cutoff on the save so leftover pre-crash orphan files in the OOTP folder
    are automatically ignored by future syncs until newly overwritten by re-simulation.
    Optionally moves those orphan files into a local quarantine backup directory.
    """
    # Validate ISO date format
    try:
        parsed_dt = date.fromisoformat(target_date.strip())
        target_date = parsed_dt.isoformat()
    except ValueError as exc:
        raise ValueError(f"유효하지 않은 날짜 형식입니다 (YYYY-MM-DD 필요): {target_date}") from exc

    op = ">=" if include_target_date else ">"
    target_season = parsed_dt.year

    with get_conn() as conn:
        save_row = conn.execute("SELECT * FROM saves WHERE id = ?", (save_id,)).fetchone()
        if not save_row:
            raise ValueError(f"Save {save_id} not found")
        save_path = Path(save_row["path"])
        save_name = save_row["name"]

        game_rows = conn.execute(
            f"SELECT game_id, box_file FROM games WHERE save_id = ? AND game_date {op} ?",
            (save_id, target_date),
        ).fetchall()
        del_gids = [r["game_id"] for r in game_rows]

        deleted_games = len(del_gids)
        deleted_batting = 0
        deleted_pitching = 0
        deleted_pbp = 0
        deleted_feats = 0

        if del_gids:
            # Batch deletes in chunks of 500 to stay well within SQLite variable limits
            for i in range(0, len(del_gids), 500):
                chunk = del_gids[i : i + 500]
                ph = ",".join("?" for _ in chunk)
                params = [save_id] + chunk
                deleted_batting += conn.execute(
                    f"DELETE FROM game_batting WHERE save_id = ? AND game_id IN ({ph})", params
                ).rowcount
                deleted_pitching += conn.execute(
                    f"DELETE FROM game_pitching WHERE save_id = ? AND game_id IN ({ph})", params
                ).rowcount
                deleted_pbp += conn.execute(
                    f"DELETE FROM game_pbp_summary WHERE save_id = ? AND game_id IN ({ph})", params
                ).rowcount
                deleted_feats += conn.execute(
                    f"DELETE FROM special_feats WHERE save_id = ? AND game_id IN ({ph})", params
                ).rowcount
                conn.execute(
                    f"DELETE FROM games WHERE save_id = ? AND game_id IN ({ph})", params
                )

        # Also clean any stray rows by date
        deleted_feats += conn.execute(
            f"DELETE FROM special_feats WHERE save_id = ? AND game_date {op} ?",
            (save_id, target_date),
        ).rowcount
        deleted_events = conn.execute(
            f"DELETE FROM league_events WHERE save_id = ? AND event_date {op} ?",
            (save_id, target_date),
        ).rowcount

        # Revert player retirements recorded after the rollback date
        reverted_retirements = conn.execute(
            f"UPDATE players SET is_retired = 0, retired_date = NULL "
            f"WHERE save_id = ? AND is_retired = 1 AND retired_date {op} ?",
            (save_id, target_date),
        ).rowcount

        # Clear mid-season export snapshots for target_season+ (preserve completed prior seasons & career baselines)
        deleted_export_rows = conn.execute(
            "DELETE FROM export_season_batting WHERE save_id = ? AND season >= ?",
            (save_id, target_season),
        ).rowcount
        deleted_export_rows += conn.execute(
            "DELETE FROM export_season_pitching WHERE save_id = ? AND season >= ?",
            (save_id, target_season),
        ).rowcount

        # Compute safe cutoff mtime covering all currently-present orphan files
        cutoff_mtime = time.time()
        box_dir = save_path / "news" / "html" / "box_scores"
        log_dir = save_path / "news" / "txt" / "leagues"
        re_box_gid = re.compile(r"game_box_(\d+)\.html$", re.IGNORECASE)
        re_title_date = re.compile(r"<title>[^<]*?(\d{2})/(\d{2})/(\d{4})[^<]*</title>", re.IGNORECASE)

        quarantined_boxes = 0
        quarantined_logs = 0
        quarantine_dir_str: Optional[str] = None
        if box_dir.exists():
            q_root: Optional[Path] = None
            if quarantine_files:
                ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
                safe_sname = re.sub(r"[^A-Za-z0-9._-]+", "_", save_name)
                q_root = APP_DATA_DIR / "rollback_quarantine" / f"{safe_sname}_{target_date}_{ts_tag}"
                quarantine_dir_str = str(q_root)

            for entry in list(box_dir.iterdir()):
                m = re_box_gid.match(entry.name)
                if not m:
                    continue
                try:
                    st_mtime = entry.stat().st_mtime
                    head = entry.open("r", encoding="utf-8", errors="ignore").read(2800)
                except OSError:
                    continue
                m_td = re_title_date.search(head)
                if not m_td:
                    continue
                f_date = f"{m_td.group(3)}-{m_td.group(1)}-{m_td.group(2)}"
                in_range = (f_date >= target_date) if include_target_date else (f_date > target_date)
                if not in_range:
                    continue
                if st_mtime > cutoff_mtime:
                    cutoff_mtime = st_mtime
                if q_root is not None:
                    try:
                        (q_root / "box_scores").mkdir(parents=True, exist_ok=True)
                        shutil.move(str(entry), str(q_root / "box_scores" / entry.name))
                        quarantined_boxes += 1
                        raw_gid = m.group(1)
                        log_file = log_dir / f"log_{raw_gid}.txt"
                        if log_file.exists():
                            (q_root / "logs").mkdir(parents=True, exist_ok=True)
                            shutil.move(str(log_file), str(q_root / "logs" / log_file.name))
                            quarantined_logs += 1
                    except OSError:
                        pass

        conn.execute(
            """UPDATE saves
               SET rollback_cutoff_date = ?,
                   rollback_cutoff_inclusive = ?,
                   rollback_cutoff_mtime = ?,
                   last_synced_at = ?
               WHERE id = ?""",
            (
                target_date,
                1 if include_target_date else 0,
                cutoff_mtime,
                datetime.now().isoformat(timespec="seconds"),
                save_id,
            ),
        )
        reconcile_player_teams(conn, save_id)

    # Invalidate scan mtime caches and recompute all milestones & game feats cleanly
    _invalidate_scan_caches(save_id)
    milestones_total = recalculate_milestones(save_id)

    return {
        "save_id": save_id,
        "target_date": target_date,
        "include_target_date": include_target_date,
        "deleted_games": deleted_games,
        "deleted_batting": deleted_batting,
        "deleted_pitching": deleted_pitching,
        "deleted_pbp": deleted_pbp,
        "deleted_feats": deleted_feats,
        "deleted_events": deleted_events,
        "reverted_retirements": reverted_retirements,
        "deleted_export_rows": deleted_export_rows,
        "quarantined_boxes": quarantined_boxes,
        "quarantined_logs": quarantined_logs,
        "quarantine_dir": quarantine_dir_str if (quarantined_boxes or quarantined_logs) else None,
        "cutoff_mtime": cutoff_mtime,
        "milestones_total": milestones_total,
    }


def clear_rollback_cutoff(save_id: int) -> Dict[str, Any]:
    """Clears an active rollback mtime cutoff on a save."""
    with get_conn() as conn:
        conn.execute(
            "UPDATE saves SET rollback_cutoff_date = NULL, rollback_cutoff_inclusive = 0, rollback_cutoff_mtime = NULL WHERE id = ?",
            (save_id,),
        )
    _invalidate_scan_caches(save_id)
    return {"save_id": save_id, "cleared": True}


def reconcile_player_teams(
    conn: sqlite3.Connection,
    save_id: int,
    player_ids: Optional[Set[int]] = None,
) -> int:
    """
    Reconciles each player's `current_team_id` (and `league_id`) chronologically across:
      1. Latest box-score appearance (`game_batting` / `game_pitching`)
      2. Newer export season stats (`export_season_batting` / `export_season_pitching`) when
         the export has strictly more games in the latest season than box scores
      3. Confirmed trade & FA/waiver signing news (`league_events`) whose `event_date` is on
         or after the player's latest box-score/export date.
    Never clears a player's team on release/DFA (released players keep their most recent team).
    Returns the number of player rows updated.
    """
    team_league: Dict[int, int] = {}
    team_name_to_id: Dict[str, int] = {}
    known_teams: Dict[str, str] = {}
    for r in conn.execute("SELECT team_id, league_id, name FROM teams WHERE save_id = ? AND team_id > 0", (save_id,)):
        tid = int(r["team_id"])
        lid = r["league_id"]
        nm = (r["name"] or "").strip()
        if lid is not None:
            team_league[tid] = int(lid)
        if nm:
            team_name_to_id[nm.lower()] = tid
            known_teams[nm.lower()] = nm

    if not team_league:
        return 0

    # Also map localized Korean team names -> canonical team name/id so Korean trade news matches reliably
    for r in conn.execute("SELECT english_name, korean_name FROM localization_names WHERE entity_type = 'team'"):
        en = (r["english_name"] or "").strip()
        ko = (r["korean_name"] or "").strip()
        if en.lower() in team_name_to_id and ko:
            tid = team_name_to_id[en.lower()]
            team_name_to_id[ko.lower()] = tid
            known_teams[ko.lower()] = en

    # Current players state & name lookup (EN + localized KO)
    cur_players: Dict[int, Tuple[Optional[int], Optional[int], str, str]] = {}
    player_name_to_id: Dict[str, int] = {}
    for r in conn.execute(
        "SELECT player_id, current_team_id, league_id, name, position FROM players WHERE save_id = ?",
        (save_id,),
    ):
        pid = int(r["player_id"])
        nm = (r["name"] or "").strip()
        cur_players[pid] = (r["current_team_id"], r["league_id"], nm, r["position"] or "")
        if nm:
            player_name_to_id[nm.lower()] = pid

    if not cur_players:
        return 0

    for r in conn.execute("SELECT english_name, korean_name FROM localization_names WHERE entity_type = 'player'"):
        en = (r["english_name"] or "").strip()
        ko = (r["korean_name"] or "").strip()
        pid = player_name_to_id.get(en.lower())
        if pid is not None and ko and ko.lower() not in player_name_to_id:
            player_name_to_id[ko.lower()] = pid

    # 1. Latest box-score appearance per player: pid -> (game_date, game_id, team_id, league_id)
    best: Dict[int, Tuple[str, int, int, int]] = {}
    target_pids_list = sorted(player_ids) if player_ids is not None else None
    if target_pids_list is not None and not target_pids_list:
        return 0
    for tbl in ("game_batting", "game_pitching"):
        if target_pids_list is not None:
            for i in range(0, len(target_pids_list), 500):
                chunk = target_pids_list[i : i + 500]
                ph = ",".join("?" for _ in chunk)
                for r in conn.execute(
                    f"""SELECT player_id, game_date, game_id, team_id, league_id
                        FROM {tbl}
                        WHERE save_id = ? AND player_id IN ({ph})""",
                    [save_id, *chunk],
                ):
                    pid = int(r["player_id"])
                    tid = int(r["team_id"])
                    if tid not in team_league:
                        continue
                    dt = r["game_date"] or ""
                    gid = int(r["game_id"])
                    lid = int(r["league_id"]) if r["league_id"] is not None else team_league[tid]
                    prev = best.get(pid)
                    if prev is None or (dt, gid) > (prev[0], prev[1]):
                        best[pid] = (dt, gid, tid, lid)
        else:
            for r in conn.execute(
                f"""SELECT player_id, game_date, game_id, team_id, league_id
                    FROM {tbl}
                    WHERE save_id = ?""",
                (save_id,),
            ):
                pid = int(r["player_id"])
                tid = int(r["team_id"])
                if tid not in team_league:
                    continue
                dt = r["game_date"] or ""
                gid = int(r["game_id"])
                lid = int(r["league_id"]) if r["league_id"] is not None else team_league[tid]
                prev = best.get(pid)
                if prev is None or (dt, gid) > (prev[0], prev[1]):
                    best[pid] = (dt, gid, tid, lid)

    # 2. Export season stats (only when latest season export has strictly more games than box scores,
    #    proving the player appeared for a newer team after our latest box score)
    latest_box_season_by_lid: Dict[int, int] = {}
    latest_box_date_by_lid: Dict[int, str] = {}
    for r in conn.execute(
        "SELECT league_id, MAX(season) AS ms, MAX(game_date) AS mdt FROM games WHERE save_id = ? GROUP BY league_id",
        (save_id,),
    ):
        if r["league_id"] is not None:
            lid = int(r["league_id"])
            if r["ms"]:
                latest_box_season_by_lid[lid] = int(r["ms"])
            if r["mdt"]:
                latest_box_date_by_lid[lid] = r["mdt"]

    box_g_bat: Dict[Tuple[int, int, int], int] = {
        (int(r["player_id"]), int(r["league_id"]), int(r["season"])): int(r["g"] or 0)
        for r in conn.execute(
            "SELECT player_id, league_id, season, g FROM player_season_batting WHERE save_id = ?",
            (save_id,),
        )
    }
    box_g_pit: Dict[Tuple[int, int, int], int] = {
        (int(r["player_id"]), int(r["league_id"]), int(r["season"])): int(r["g"] or 0)
        for r in conn.execute(
            "SELECT player_id, league_id, season, g FROM player_season_pitching WHERE save_id = ?",
            (save_id,),
        )
    }

    for exp_tbl, box_g_map in (
        ("export_season_batting", box_g_bat),
        ("export_season_pitching", box_g_pit),
    ):
        for r in conn.execute(
            f"""SELECT player_id, league_id, season, team_id, g
                FROM {exp_tbl}
                WHERE save_id = ? AND team_id > 0""",
            (save_id,),
        ):
            pid = int(r["player_id"])
            if pid not in cur_players:
                continue
            lid = int(r["league_id"])
            yr = int(r["season"])
            tid = int(r["team_id"])
            if tid not in team_league:
                continue
            min_yr = latest_box_season_by_lid.get(lid, 0)
            if yr < min_yr:
                continue
            exp_g = int(r["g"] or 0)
            bg = box_g_map.get((pid, lid, yr), 0)
            if exp_g > bg:
                eff_dt = latest_box_date_by_lid.get(lid, f"{yr}-12-31")
                prev = best.get(pid)
                if prev is None or eff_dt >= prev[0]:
                    best[pid] = (eff_dt, 999_999_999, tid, team_league[tid])

    # 3. Confirmed trade & FA/waiver signing news (chronological)
    def _id_p(name: str, _pid: Optional[int] = None) -> str:
        return name

    def _id_t(name: Optional[str]) -> str:
        return name or ""

    ev_rows = conn.execute(
        """SELECT e.message_id, e.event_type, e.title, e.body, e.event_date, e.season,
                  e.primary_player_id, e.primary_team_id,
                  t.name AS team_name, p.name AS player_name, p.position AS player_pos, p.is_retired
           FROM league_events e
           LEFT JOIN teams t ON t.save_id = e.save_id AND t.team_id = e.primary_team_id
           LEFT JOIN players p ON p.save_id = e.save_id AND p.player_id = e.primary_player_id
           WHERE e.save_id = ? AND e.event_type IN ('trade', 'signing') AND e.event_date IS NOT NULL
           ORDER BY e.event_date ASC, e.message_id ASC""",
        (save_id,),
    ).fetchall()

    # Track latest confirmed transaction per player: pid -> (event_date, message_id, dest_team_id, league_id)
    latest_tx: Dict[int, Tuple[str, int, int, int]] = {}
    for er in ev_rows:
        et = er["event_type"]
        dt = (er["event_date"] or "").strip()
        if not dt or is_fluff_event(er["title"] or "", er["body"] or "", et):
            continue
        mid = int(er["message_id"])
        ev_dict = dict(er)

        if et == "signing":
            pid = er["primary_player_id"]
            tid = er["primary_team_id"]
            if pid is None or tid is None:
                continue
            pid_i, tid_i = int(pid), int(tid)
            if pid_i not in cur_players or tid_i not in team_league:
                continue
            parsed = parse_signing_event(ev_dict, _id_p, _id_t, default_date=dt)
            if parsed:
                prev_tx = latest_tx.get(pid_i)
                if prev_tx is None or (dt, mid) >= (prev_tx[0], prev_tx[1]):
                    latest_tx[pid_i] = (dt, mid, tid_i, team_league[tid_i])

        elif et == "trade":
            recs = parse_trade_events(ev_dict, known_teams, player_name_to_id, _id_p, _id_t, default_date=dt)
            for rec in recs:
                pid = rec.get("player_id")
                dest_en = (rec.get("dest_team_en") or "").strip()
                if pid is None or not dest_en:
                    continue
                pid_i = int(pid)
                dest_tid = team_name_to_id.get(dest_en.lower())
                if pid_i not in cur_players or dest_tid is None or dest_tid not in team_league:
                    continue
                prev_tx = latest_tx.get(pid_i)
                if prev_tx is None or (dt, mid) >= (prev_tx[0], prev_tx[1]):
                    latest_tx[pid_i] = (dt, mid, dest_tid, team_league[dest_tid])

    # Apply transaction if its date is on or after the player's latest box-score/export date
    for pid, (tx_dt, tx_mid, tx_tid, tx_lid) in latest_tx.items():
        if player_ids is not None and pid not in player_ids:
            continue
        prev = best.get(pid)
        if prev is None or tx_dt >= prev[0]:
            best[pid] = (tx_dt, tx_mid, tx_tid, tx_lid)

    updates = []
    for pid, (_, _, new_tid, new_lid) in best.items():
        cur_tid, cur_lid, _, _ = cur_players[pid]
        if cur_tid != new_tid or cur_lid != new_lid:
            updates.append((new_tid, new_lid, save_id, pid))

    if updates:
        conn.executemany(
            "UPDATE players SET current_team_id = ?, league_id = ? WHERE save_id = ? AND player_id = ?",
            updates,
        )
    return len(updates)


def sync_save(save_id: int, include_all_leagues: bool = False) -> Dict[str, Any]:
    """
    Incrementally syncs new box scores and messages from the OOTP .lg folder into SQLite,
    detects special feats and milestones, and returns a summary.
    """
    with get_conn() as conn:
        save_row = conn.execute("SELECT * FROM saves WHERE id = ?", (save_id,)).fetchone()
        if not save_row:
            raise ValueError(f"Save {save_id} not found")
        save_path = Path(save_row["path"])

        # Purge any previously-ingested Spring Training or All-Star exhibition games
        ex_gids = [
            r[0]
            for r in conn.execute(
                """SELECT g.game_id FROM games g
                   LEFT JOIN teams ta ON ta.save_id = g.save_id AND ta.team_id = g.away_team_id
                   LEFT JOIN teams th ON th.save_id = g.save_id AND th.team_id = g.home_team_id
                   WHERE g.save_id = ?
                     AND (LOWER(COALESCE(g.ballpark, '')) LIKE '%spring%'
                          OR COALESCE(g.ballpark, '') LIKE '%시범경기%'
                          OR COALESCE(g.ballpark, '') LIKE '%스프링%'
                          OR LOWER(COALESCE(ta.name, '')) LIKE '%all-stars%'
                          OR LOWER(COALESCE(th.name, '')) LIKE '%all-stars%'
                          OR LOWER(COALESCE(ta.name, '')) LIKE '%future stars%'
                          OR LOWER(COALESCE(th.name, '')) LIKE '%future stars%'
                          OR COALESCE(ta.name, '') LIKE '%올스타%'
                          OR COALESCE(th.name, '') LIKE '%올스타%'
                          OR COALESCE(ta.name, '') LIKE '%퓨처스%'
                          OR COALESCE(th.name, '') LIKE '%퓨처스%'
                          OR COALESCE(ta.name, '') LIKE '%미래의 스타%'
                          OR COALESCE(th.name, '') LIKE '%미래의 스타%'
                          OR COALESCE(ta.name, '') LIKE '%미래의 별%'
                          OR COALESCE(th.name, '') LIKE '%미래의 별%')""",
                (save_id,),
            )
        ]
        if ex_gids:
            ph = ",".join("?" for _ in ex_gids)
            conn.execute(f"DELETE FROM game_batting WHERE save_id = ? AND game_id IN ({ph})", [save_id] + ex_gids)
            conn.execute(f"DELETE FROM game_pitching WHERE save_id = ? AND game_id IN ({ph})", [save_id] + ex_gids)
            conn.execute(f"DELETE FROM special_feats WHERE save_id = ? AND game_id IN ({ph})", [save_id] + ex_gids)
            conn.execute(f"DELETE FROM games WHERE save_id = ? AND game_id IN ({ph})", [save_id] + ex_gids)

        # Load rollback cutoff & existing (box_file, game_date) -> (game_id, box_mtime)
        cutoff_date = save_row["rollback_cutoff_date"]
        cutoff_inclusive = bool(save_row["rollback_cutoff_inclusive"])
        cutoff_mtime = save_row["rollback_cutoff_mtime"]

        existing_box_info: Dict[Tuple[str, str], Tuple[int, Optional[float]]] = {}
        existing_box_mtime_by_file: Dict[str, float] = {}
        for r in conn.execute("SELECT box_file, game_date, game_id, box_mtime FROM games WHERE save_id = ?", (save_id,)):
            bf = r["box_file"]
            bm = r["box_mtime"]
            existing_box_info[(bf, r["game_date"])] = (r["game_id"], bm)
            if bf and bm is not None:
                prev_bm = existing_box_mtime_by_file.get(bf)
                if prev_bm is None or bm > prev_bm:
                    existing_box_mtime_by_file[bf] = bm
        existing_gid_season = {
            r["game_id"]: r["season"]
            for r in conn.execute("SELECT game_id, season FROM games WHERE save_id = ?", (save_id,))
        }
        # Clean up any legacy duplicate league_events rows before loading signatures
        deduplicate_league_events(conn, save_id=save_id)

        existing_msg_ids: Set[int] = set()
        existing_sigs_by_raw_mid: Dict[int, Set[Tuple[str, str]]] = defaultdict(set)
        existing_event_sigs: Set[Tuple[str, str, str, str]] = set()
        existing_season_tb_sigs: Set[Tuple[int, str, str]] = set()
        for r in conn.execute(
            "SELECT message_id, event_type, event_date, season, title, substr(COALESCE(body, ''), 1, 120) AS bhead FROM league_events WHERE save_id = ?",
            (save_id,),
        ):
            mid_val = int(r["message_id"])
            title_s = r["title"] or ""
            bhead_s = r["bhead"] or ""
            ev_dt_s = r["event_date"] or ""
            season_v = int(r["season"]) if r["season"] else (int(ev_dt_s[:4]) if len(ev_dt_s) >= 4 and ev_dt_s[:4].isdigit() else 0)
            sig_tb = (title_s, bhead_s)
            existing_msg_ids.add(mid_val)
            # Index by exact message_id (handles raw_mid >= 100,000 directly!)
            existing_sigs_by_raw_mid[mid_val].add(sig_tb)
            # Also index synthetic year-prefixed IDs back to their raw file number
            if mid_val >= 1_900_000_000:
                existing_sigs_by_raw_mid[mid_val % 1_000_000].add(sig_tb)
            elif mid_val >= 190_000_000:
                existing_sigs_by_raw_mid[mid_val % 100_000].add(sig_tb)
            existing_event_sigs.add((r["event_type"] or "", ev_dt_s, title_s, bhead_s))
            existing_season_tb_sigs.add((season_v, title_s, bhead_s if bhead_s else ev_dt_s))
        tracked_leagues_map = {
            r["league_id"]: r["tracked"]
            for r in conn.execute("SELECT league_id, tracked FROM leagues WHERE save_id = ?", (save_id,))
        }
        ms_row = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'minor_stats_mode'"
        ).fetchone()
        live_minor_box = bool(ms_row and ms_row["value"] == "live_boxscore")
        org_minor_league_ids: Set[int] = set()
        org_minor_team_ids: Set[int] = set()
        existing_minor_box_info: Dict[Tuple[str, str], Tuple[int, Optional[float]]] = {}
        existing_minor_mtime_by_file: Dict[str, float] = {}
        existing_minor_gid_season: Dict[int, int] = {}
        if live_minor_box:
            for r in conn.execute(
                "SELECT league_id, team_id FROM org_affiliates WHERE save_id = ? AND level_code != 'MLB'",
                (save_id,),
            ):
                if r["league_id"]:
                    org_minor_league_ids.add(int(r["league_id"]))
                if r["team_id"]:
                    org_minor_team_ids.add(int(r["team_id"]))
            if org_minor_team_ids:
                for r in conn.execute(
                    "SELECT box_file, game_date, game_id, box_mtime FROM org_minor_games WHERE save_id = ?",
                    (save_id,),
                ):
                    bf = r["box_file"]
                    bm = r["box_mtime"]
                    existing_minor_box_info[(bf, r["game_date"])] = (r["game_id"], bm)
                    if bf and bm is not None:
                        prev_bm = existing_minor_mtime_by_file.get(bf)
                        if prev_bm is None or bm > prev_bm:
                            existing_minor_mtime_by_file[bf] = bm
                existing_minor_gid_season = {
                    r["game_id"]: r["season"]
                    for r in conn.execute(
                        "SELECT game_id, season FROM org_minor_games WHERE save_id = ?",
                        (save_id,),
                    )
                }

    box_dir = save_path / "news" / "html" / "box_scores"
    new_games_count = 0
    updated_games_count = 0
    new_minor_games_count = 0
    new_feats_count = 0
    skipped_untracked = 0
    skipped_cutoff_boxes = 0

    re_box_gid = re.compile(r"game_box_(\d+)\.html$", re.IGNORECASE)
    re_title_date = re.compile(r"<title>[^<]*?(\d{2})/(\d{2})/(\d{4})[^<]*</title>", re.IGNORECASE)

    parsed_boxes: List[Tuple[ParsedBoxScore, float, Optional[int]]] = []
    parsed_minor_boxes: List[Tuple[ParsedBoxScore, float, Optional[int]]] = []
    if box_dir.exists():
        for entry in box_dir.iterdir():
            m = re_box_gid.match(entry.name)
            if not m:
                continue
            try:
                entry_mtime = entry.stat().st_mtime
            except OSError:
                continue
            # Fast stat-only skip: unchanged files already ingested or previously identified as untracked
            if not include_all_leagues:
                if _SKIPPED_BOX_MTIME_CACHE.get((save_id, entry.name, live_minor_box)) == entry_mtime:
                    skipped_untracked += 1
                    continue
            ex_file_mtime = existing_box_mtime_by_file.get(entry.name)
            if ex_file_mtime is not None and entry_mtime <= ex_file_mtime + 1.5:
                continue
            if live_minor_box:
                ex_minor_mtime = existing_minor_mtime_by_file.get(entry.name)
                if ex_minor_mtime is not None and entry_mtime <= ex_minor_mtime + 1.5:
                    continue
            try:
                with entry.open("r", encoding="utf-8", errors="ignore") as f:
                    head = f.read(2800)
            except OSError:
                continue
            m_td = re_title_date.search(head)
            f_date: Optional[str] = None
            replace_gid: Optional[int] = None
            if m_td:
                f_date = f"{m_td.group(3)}-{m_td.group(1)}-{m_td.group(2)}"
                if _is_blocked_by_rollback_cutoff(f_date, entry_mtime, cutoff_date, cutoff_inclusive, cutoff_mtime):
                    skipped_cutoff_boxes += 1
                    continue
                existing_info = existing_box_info.get((entry.name, f_date))
                if existing_info is not None:
                    ex_gid, ex_mtime = existing_info
                    # Re-parse only if the box score file was overwritten after it was ingested (e.g. re-simulated after crash)
                    if ex_mtime is not None and entry_mtime > ex_mtime + 1.5:
                        replace_gid = ex_gid
                    else:
                        continue
            if not include_all_leagues:
                m_lid = re.search(r"league_(\d+)_home\.html", head)
                m_lname = re.search(r'<div class="reptitle">([^<]+)</div>', head)
                if m_lid and m_lname:
                    lid = int(m_lid.group(1))
                    lname = m_lname.group(1).strip()
                    if lid not in tracked_leagues_map:
                        tracked_leagues_map[lid] = _is_default_tracked_league(lname)
                        with get_conn() as conn:
                            conn.execute(
                                "INSERT OR IGNORE INTO leagues (save_id, league_id, name, tracked) VALUES (?, ?, ?, ?)",
                                (save_id, lid, lname, tracked_leagues_map[lid]),
                            )
                    if not tracked_leagues_map[lid]:
                        if live_minor_box and lid in org_minor_league_ids:
                            minor_replace_gid: Optional[int] = None
                            if f_date is not None:
                                m_ex = existing_minor_box_info.get((entry.name, f_date))
                                if m_ex is not None:
                                    ex_mgid, ex_mmtime = m_ex
                                    if ex_mmtime is not None and entry_mtime > ex_mmtime + 1.5:
                                        minor_replace_gid = ex_mgid
                                    else:
                                        continue
                            mbox = parse_box_score_file(entry)
                            if (
                                mbox
                                and not mbox.is_exhibition
                                and (mbox.away_team_id in org_minor_team_ids or mbox.home_team_id in org_minor_team_ids)
                                and not _is_blocked_by_rollback_cutoff(mbox.game_date, entry_mtime, cutoff_date, cutoff_inclusive, cutoff_mtime)
                            ):
                                if minor_replace_gid is not None:
                                    mbox.game_id = minor_replace_gid
                                elif mbox.game_id in existing_minor_gid_season and existing_minor_gid_season[mbox.game_id] != mbox.season:
                                    mbox.game_id = mbox.season * 100000 + mbox.game_id
                                parsed_minor_boxes.append((mbox, entry_mtime, minor_replace_gid))
                        else:
                            _SKIPPED_BOX_MTIME_CACHE[(save_id, entry.name, live_minor_box)] = entry_mtime
                            skipped_untracked += 1
                        continue

            box = parse_box_score_file(entry)
            if not box or box.is_exhibition:
                if not include_all_leagues:
                    _SKIPPED_BOX_MTIME_CACHE[(save_id, entry.name, live_minor_box)] = entry_mtime
                continue
            if _is_blocked_by_rollback_cutoff(box.game_date, entry_mtime, cutoff_date, cutoff_inclusive, cutoff_mtime):
                skipped_cutoff_boxes += 1
                continue
            if replace_gid is not None:
                box.game_id = replace_gid
            elif box.game_id in existing_gid_season and existing_gid_season[box.game_id] != box.season:
                # Handle OOTP game_id reuse across different seasons
                box.game_id = box.season * 100000 + box.game_id
            parsed_boxes.append((box, entry_mtime, replace_gid))

    # Sort chronologically by game_date, game_id
    parsed_boxes.sort(key=lambda item: (item[0].game_date, item[0].game_id))

    if parsed_boxes:
        with get_conn() as conn:
            existing_league_names = {
                r["league_id"]: r["name"]
                for r in conn.execute("SELECT league_id, name FROM leagues WHERE save_id = ?", (save_id,))
            }
            existing_team_names = {
                r["team_id"]: r["name"]
                for r in conn.execute("SELECT team_id, name FROM teams WHERE save_id = ?", (save_id,))
            }
            existing_player_names = {
                r["player_id"]: r["name"]
                for r in conn.execute("SELECT player_id, name FROM players WHERE save_id = ?", (save_id,))
            }
            for box, entry_mtime, replace_gid in parsed_boxes:
                if replace_gid is not None:
                    conn.execute("DELETE FROM game_batting WHERE save_id = ? AND game_id = ?", (save_id, replace_gid))
                    conn.execute("DELETE FROM game_pitching WHERE save_id = ? AND game_id = ?", (save_id, replace_gid))
                    conn.execute("DELETE FROM game_pbp_summary WHERE save_id = ? AND game_id = ?", (save_id, replace_gid))
                    conn.execute("DELETE FROM special_feats WHERE save_id = ? AND game_id = ?", (save_id, replace_gid))

                tracked_flag = tracked_leagues_map.get(
                    box.league_id, _is_default_tracked_league(box.league_name)
                )
                l_name_to_store = (
                    existing_league_names[box.league_id]
                    if _should_keep_existing_en_name(existing_league_names.get(box.league_id), box.league_name)
                    else box.league_name
                )
                existing_league_names[box.league_id] = l_name_to_store
                conn.execute(
                    """INSERT INTO leagues (save_id, league_id, name, abbr, tracked)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(save_id, league_id) DO UPDATE SET
                         name = excluded.name,
                         abbr = COALESCE(excluded.abbr, leagues.abbr)""",
                    (save_id, box.league_id, l_name_to_store, box.league_abbr, tracked_flag),
                )

                for tid, tname in (
                    (box.away_team_id, box.away_team_name),
                    (box.home_team_id, box.home_team_name),
                ):
                    is_exp = _detect_expansion_flag(box.league_name, tname)
                    t_name_to_store = (
                        existing_team_names[tid]
                        if _should_keep_existing_en_name(existing_team_names.get(tid), tname)
                        else tname
                    )
                    existing_team_names[tid] = t_name_to_store
                    # Auto-match & merge any manually pre-registered expansion team (negative team_id)
                    manual_row = conn.execute(
                        "SELECT team_id FROM teams WHERE save_id = ? AND team_id < 0 AND LOWER(name) = LOWER(?)",
                        (save_id, t_name_to_store),
                    ).fetchone()
                    if manual_row:
                        old_tid = manual_row["team_id"]
                        conn.execute(
                            "UPDATE saves SET focus_team_id = ? WHERE id = ? AND focus_team_id = ?",
                            (tid, save_id, old_tid),
                        )
                        conn.execute(
                            "DELETE FROM teams WHERE save_id = ? AND team_id = ?",
                            (save_id, old_tid),
                        )
                    conn.execute(
                        """INSERT INTO teams (save_id, team_id, league_id, name, first_seen_date, is_expansion)
                           VALUES (?, ?, ?, ?, ?, ?)
                           ON CONFLICT(save_id, team_id) DO UPDATE SET
                             name = excluded.name,
                             league_id = excluded.league_id""",
                        (save_id, tid, box.league_id, t_name_to_store, box.game_date, is_exp),
                    )

                conn.execute(
                    """INSERT OR REPLACE INTO games (
                         save_id, game_id, league_id, game_date, season,
                         away_team_id, home_team_id, away_score, home_score,
                         away_hits, home_hits, away_errors, home_errors,
                         innings, ballpark, attendance, potg_player_id, potg_name,
                         box_file, box_mtime, box_record_games, box_is_playoff
                       ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        save_id, box.game_id, box.league_id, box.game_date, box.season,
                        box.away_team_id, box.home_team_id, box.away_score, box.home_score,
                        box.away_hits, box.home_hits, box.away_errors, box.home_errors,
                        box.innings, box.ballpark, box.attendance, box.potg_player_id,
                        box.potg_name, box.box_file, entry_mtime,
                        box.box_record_games, box.box_is_playoff,
                    ),
                )
                if replace_gid is not None:
                    updated_games_count += 1
                else:
                    new_games_count += 1

                # Upsert players & insert batting rows
                for tid, batters in ((box.away_team_id, box.away_batting), (box.home_team_id, box.home_batting)):
                    for b in batters:
                        conn.execute(
                            """INSERT INTO players (save_id, player_id, name, short_name, current_team_id, league_id, position)
                               VALUES (?, ?, ?, ?, ?, ?, ?)
                               ON CONFLICT(save_id, player_id) DO UPDATE SET
                                 short_name = excluded.short_name,
                                 current_team_id = excluded.current_team_id,
                                 league_id = excluded.league_id,
                                 position = COALESCE(NULLIF(excluded.position, ''), players.position)""",
                            (save_id, b.player_id, b.name, b.name, tid, box.league_id, b.position),
                        )
                        conn.execute(
                            """INSERT OR REPLACE INTO game_batting (
                                 save_id, game_id, player_id, team_id, league_id, season, game_date,
                                 is_starter, batting_order, position,
                                 ab, r, h, doubles, triples, hr, rbi, bb, k, sb, hbp, sf
                               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                save_id, box.game_id, b.player_id, tid, box.league_id, box.season, box.game_date,
                                1 if b.is_starter else 0, b.batting_order, b.position,
                                b.ab, b.r, b.h, b.doubles, b.triples, b.hr, b.rbi, b.bb, b.k, b.sb, b.hbp, b.sf,
                            ),
                        )

                # Upsert players & insert pitching rows
                for tid, pitchers in ((box.away_team_id, box.away_pitching), (box.home_team_id, box.home_pitching)):
                    for p in pitchers:
                        pos = "SP" if p.is_starter else "RP"
                        conn.execute(
                            """INSERT INTO players (save_id, player_id, name, short_name, current_team_id, league_id, position)
                               VALUES (?, ?, ?, ?, ?, ?, ?)
                               ON CONFLICT(save_id, player_id) DO UPDATE SET
                                 short_name = excluded.short_name,
                                 current_team_id = excluded.current_team_id,
                                 league_id = excluded.league_id,
                                 position = COALESCE(players.position, excluded.position)""",
                            (save_id, p.player_id, p.name, p.name, tid, box.league_id, pos),
                        )
                        conn.execute(
                            """INSERT OR REPLACE INTO game_pitching (
                                 save_id, game_id, player_id, team_id, league_id, season, game_date,
                                 is_starter, pitch_order, outs, h, r, er, bb, k, hr, bf, pitches,
                                 decision, w, l, sv, hld
                               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                save_id, box.game_id, p.player_id, tid, box.league_id, box.season, box.game_date,
                                1 if p.is_starter else 0, p.pitch_order, p.outs, p.h, p.r, p.er, p.bb, p.k, p.hr,
                                p.bf, p.pitches, p.decision, p.w, p.l, p.sv, p.hld,
                            ),
                        )

                # POTG full name upgrade! (POTG in GAME NOTES has full "First Last" name!)
                if box.potg_player_id and box.potg_name:
                    if not _should_keep_existing_en_name(existing_player_names.get(box.potg_player_id), box.potg_name):
                        conn.execute(
                            "UPDATE players SET name = ? WHERE save_id = ? AND player_id = ?",
                            (box.potg_name, save_id, box.potg_player_id),
                        )
                        existing_player_names[box.potg_player_id] = box.potg_name

                # Detect special feats
                feats = _detect_special_feats_for_game(box)
                for ftype, flabel, tid, opp_id, pid, pname, summary, details in feats:
                    cur = conn.execute(
                        """INSERT OR IGNORE INTO special_feats (
                             save_id, feat_type, feat_label, league_id, season, game_id, game_date,
                             team_id, opponent_team_id, player_id, player_name, summary, details_json
                           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            save_id, ftype, flabel, box.league_id, box.season, box.game_id, box.game_date,
                            tid, opp_id, pid, pname, summary, json.dumps(details, ensure_ascii=False),
                        ),
                    )
                    if cur.rowcount > 0:
                        new_feats_count += 1

    # Track affected entities for fast incremental post-processing
    affected_seasons: Set[int] = set()
    affected_game_ids: Set[int] = set()
    affected_player_ids: Set[int] = set()
    has_retirement_msg = False
    if parsed_boxes:
        for box, _, _ in parsed_boxes:
            if box.season:
                affected_seasons.add(int(box.season))
            affected_game_ids.add(int(box.game_id))
            for b in box.away_batting:
                affected_player_ids.add(int(b.player_id))
            for b in box.home_batting:
                affected_player_ids.add(int(b.player_id))
            for p in box.away_pitching:
                affected_player_ids.add(int(p.player_id))
            for p in box.home_pitching:
                affected_player_ids.add(int(p.player_id))

    # Sync messages (trades, FA signings, injuries, awards, championships, retirements)
    msg_dir = save_path / "messages"
    new_events_count = 0
    new_event_row_ids: List[int] = []
    re_mid = re.compile(r"message(\d+)\.txt$", re.IGNORECASE)
    if msg_dir.exists():
        # Fast stat-only pre-filter: skip unchanged message files already processed in this session
        candidate_msg_entries: List[Tuple[Path, int, float]] = []
        for entry in msg_dir.iterdir():
            m = re_mid.match(entry.name)
            if not m:
                continue
            try:
                msg_mtime = entry.stat().st_mtime
            except OSError:
                continue
            if _SKIPPED_MSG_MTIME_CACHE.get((save_id, entry.name)) == msg_mtime:
                continue
            candidate_msg_entries.append((entry, int(m.group(1)), msg_mtime))

        if candidate_msg_entries:
            # Load known team -> league map to filter/tag messages with league_id
            with get_conn() as conn:
                team_league = {
                    r["team_id"]: r["league_id"]
                    for r in conn.execute("SELECT team_id, league_id FROM teams WHERE save_id = ?", (save_id,))
                }
                player_league = {
                    r["player_id"]: r["league_id"]
                    for r in conn.execute("SELECT player_id, league_id FROM players WHERE save_id = ?", (save_id,))
                }
                known_players = set(player_league.keys())
                league_by_key: Dict[str, int] = {}
                for r in conn.execute("SELECT league_id, name, abbr FROM leagues WHERE save_id = ?", (save_id,)):
                    ab = (r["abbr"] or "").strip().upper()
                    nm = (r["name"] or "").strip().upper()
                    if ab == "MLB" or "MAJOR LEAGUE" in nm:
                        league_by_key["MLB"] = r["league_id"]
                    elif ab == "KBO" or "KBO" in nm:
                        league_by_key["KBO"] = r["league_id"]

            anchor_mtimes: Dict[int, float] = {}
            date_anchors: Optional[List[Tuple[int, str]]] = None
            parsed_msgs = []
            detected_offseason_seasons: Set[int] = set()
            for entry, raw_mid, msg_mtime in candidate_msg_entries:
                known_sigs = existing_sigs_by_raw_mid.get(raw_mid)
                if known_sigs:
                    # Fast peek: skip if identical (title, body prefix) was already ingested;
                    # read 2000 chars so long OOTP tags don't truncate body below 120 clean chars.
                    try:
                        with entry.open("r", encoding="utf-8", errors="ignore") as f:
                            peek = f.read(2000).strip()
                    except OSError:
                        continue
                    peek_lines = peek.splitlines()
                    if not peek_lines:
                        _SKIPPED_MSG_MTIME_CACHE[(save_id, entry.name)] = msg_mtime
                        continue
                    peek_title = _clean_ootp_tags(peek_lines[0].strip())
                    peek_body = _clean_ootp_tags("\n".join(peek_lines[1:]).strip())[:120]
                    if (peek_title, peek_body) in known_sigs:
                        _SKIPPED_MSG_MTIME_CACHE[(save_id, entry.name)] = msg_mtime
                        continue
                pm = parse_message_file(entry)
                if not pm:
                    # Even though routine offseason announcements are excluded from league_events,
                    # detect them to trigger the season-end Export reminder immediately.
                    try:
                        with entry.open("r", encoding="utf-8", errors="ignore") as f:
                            raw_head = f.read(600)
                        first_ln = raw_head.splitlines()[0].strip() if raw_head else ""
                        if first_ln and _RE_OFFSEASON_SIGNAL_TITLE.search(first_ln):
                            off_dt = extract_date_from_text(raw_head)
                            if not off_dt:
                                if date_anchors is None:
                                    date_anchors = scan_message_date_anchors(msg_dir, anchor_mtimes=anchor_mtimes)
                                off_dt = resolve_message_date(
                                    raw_mid,
                                    date_anchors,
                                    entry_mtime=msg_mtime,
                                    anchor_mtimes=anchor_mtimes,
                                )
                            if off_dt and len(off_dt) >= 4 and off_dt[:4].isdigit():
                                off_yr = int(off_dt[:4])
                                off_mo = int(off_dt[5:7]) if len(off_dt) >= 7 and off_dt[5:7].isdigit() else 11
                                detected_offseason_seasons.add(off_yr - 1 if off_mo <= 2 else off_yr)
                    except OSError:
                        pass
                    _SKIPPED_MSG_MTIME_CACHE[(save_id, entry.name)] = msg_mtime
                    continue
                if not pm.event_date:
                    if date_anchors is None:
                        date_anchors = scan_message_date_anchors(msg_dir, anchor_mtimes=anchor_mtimes)
                    pm.event_date = resolve_message_date(
                        raw_mid,
                        date_anchors,
                        entry_mtime=msg_mtime,
                        anchor_mtimes=anchor_mtimes,
                    )
                    # Guard against ring-buffer / offseason anchor mis-stamping award season years
                    if pm.event_date and pm.event_type in ("award", "championship"):
                        is_hof = bool(re.search(r"Hall of Fame|명예의\s*전당", pm.title, re.IGNORECASE))
                        m_yr = re.search(
                            r"(?:^|[\s\"'(\[「『]|for\s+|in\s+|the\s+|of\s+)(20[2-9]\d)(?:년|\b)",
                            f"{pm.title} {pm.clean_body[:350]}",
                            re.IGNORECASE,
                        )
                        interp_yr = int(pm.event_date[:4])
                        interp_mo = int(pm.event_date[5:7]) if len(pm.event_date) >= 7 and pm.event_date[5:7].isdigit() else 0
                        if is_hof and interp_mo in (9, 10, 11, 12):
                            pm.event_date = f"{interp_yr + 1}-01-15"
                        elif m_yr:
                            explicit_yr = int(m_yr.group(1))
                            if explicit_yr != interp_yr and abs(explicit_yr - interp_yr) <= 5:
                                if not is_hof and interp_mo in (1, 2) and explicit_yr == interp_yr - 1:
                                    pm.event_date = f"{explicit_yr}-11-15"
                                else:
                                    pm.event_date = f"{explicit_yr}{pm.event_date[4:]}"
                        elif not is_hof and interp_mo in (1, 2) and (
                            "Total Points:value_bold#" in pm.body
                            or re.search(r"수상|Award|사이영상|신인상|신인왕|구원\s*투수|글러브|스틱", pm.title, re.IGNORECASE)
                        ):
                            pm.event_date = f"{interp_yr - 1}-11-15"
                if pm.event_date and not pm.season:
                    pm.season = int(pm.event_date[:4])
                if _is_blocked_by_rollback_cutoff(pm.event_date, msg_mtime, cutoff_date, cutoff_inclusive, cutoff_mtime):
                    continue
                # Post-parse content-based deduplication: prevents duplicates even when
                # raw_mid >= 100,000, peek text differed, interpolated event_date shifted,
                # event_type was normalized after insert, or OOTP wrote duplicate news files.
                pm_bhead = pm.clean_body[:120]
                pm_ev_dt = pm.event_date or ""
                pm_season_v = int(pm.season) if pm.season else (int(pm_ev_dt[:4]) if len(pm_ev_dt) >= 4 and pm_ev_dt[:4].isdigit() else 0)
                pm_tb_sig = (pm.title, pm_bhead)
                pm_ev_sig = (pm.event_type, pm_ev_dt, pm.title, pm_bhead)
                pm_season_tb_sig = (pm_season_v, pm.title, pm_bhead if pm_bhead else pm_ev_dt)
                if (
                    (known_sigs and pm_tb_sig in known_sigs)
                    or (pm_ev_sig in existing_event_sigs)
                    or (pm_season_tb_sig in existing_season_tb_sigs)
                ):
                    _SKIPPED_MSG_MTIME_CACHE[(save_id, entry.name)] = msg_mtime
                    continue
                # Avoid colliding with an older season's event that used the same file number
                stored_mid = raw_mid
                if stored_mid in existing_msg_ids:
                    base_yr = pm.season or 2026
                    stride = 1_000_000
                    stored_mid = base_yr * stride + raw_mid
                    while stored_mid in existing_msg_ids:
                        stored_mid += stride
                pm.message_id = stored_mid
                existing_msg_ids.add(stored_mid)
                existing_sigs_by_raw_mid[raw_mid].add(pm_tb_sig)
                existing_event_sigs.add(pm_ev_sig)
                existing_season_tb_sigs.add(pm_season_tb_sig)
                _SKIPPED_MSG_MTIME_CACHE[(save_id, entry.name)] = msg_mtime
                parsed_msgs.append(pm)

            if detected_offseason_seasons:
                with get_conn() as conn:
                    for off_yr in detected_offseason_seasons:
                        conn.execute(
                            "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, '1')",
                            (f"offseason_detected_{save_id}_{off_yr}",),
                        )

            if parsed_msgs:
                with get_conn() as conn:
                    msg_player_names = {
                        r["player_id"]: r["name"]
                        for r in conn.execute("SELECT player_id, name FROM players WHERE save_id = ?", (save_id,))
                    }
                    for pm in parsed_msgs:
                        # Upgrade player full names whenever a tracked player appears in a message!
                        for pid, pname in pm.players:
                            if pid in known_players and (" " in pname or contains_hangul(pname)):
                                if not _should_keep_existing_en_name(msg_player_names.get(pid), pname):
                                    conn.execute(
                                        "UPDATE players SET name = ? WHERE save_id = ? AND player_id = ?",
                                        (pname, save_id, pid),
                                    )
                                    msg_player_names[pid] = pname
                            if pm.event_type == "retirement" and pid in known_players:
                                has_retirement_msg = True
                                conn.execute(
                                    "UPDATE players SET is_retired = 1, retired_date = COALESCE(retired_date, ?) WHERE save_id = ? AND player_id = ?",
                                    (pm.event_date, save_id, pid),
                                )
                            if pm.event_type in ("trade", "signing"):
                                affected_player_ids.add(int(pid))

                        # Auto-match any manually pre-registered expansion team from message team tags
                        for tid, tname in pm.teams:
                            m_row = conn.execute(
                                "SELECT team_id, league_id FROM teams WHERE save_id = ? AND team_id < 0 AND LOWER(name) = LOWER(?)",
                                (save_id, tname),
                            ).fetchone()
                            if m_row:
                                old_tid = m_row["team_id"]
                                m_lid = m_row["league_id"]
                                conn.execute(
                                    """INSERT OR IGNORE INTO teams (save_id, team_id, league_id, name, is_expansion)
                                       VALUES (?, ?, ?, ?, 1)""",
                                    (save_id, tid, m_lid, tname),
                                )
                                conn.execute(
                                    "UPDATE saves SET focus_team_id = ? WHERE id = ? AND focus_team_id = ?",
                                    (tid, save_id, old_tid),
                                )
                                conn.execute("DELETE FROM teams WHERE save_id = ? AND team_id = ?", (save_id, old_tid))
                                team_league[tid] = m_lid

                        # Determine league_id from tagged teams, then HOF/award text, then primary player
                        lid = None
                        for tid, _ in pm.teams:
                            if tid in team_league:
                                lid = team_league[tid]
                                break

                        primary_pid = pm.players[0][0] if pm.players else None
                        primary_tid = pm.teams[0][0] if pm.teams else None

                        if lid is None:
                            head_txt = f"{pm.title} {(pm.clean_body or '')[:500]}"
                            if re.search(r"Major\s+League\s+Baseball\s+Hall\s+of\s+Fame|\bMLB\s*(?:Hall\s+of\s+Fame|명예의\s*전당)|메이저리그\s*명예의\s*전당", head_txt, re.IGNORECASE):
                                lid = league_by_key.get("MLB")
                            elif re.search(r"KBO(?:\s+League)?\s*(?:Hall\s+of\s+Fame|명예의\s*전당)", head_txt, re.IGNORECASE):
                                lid = league_by_key.get("KBO")
                            elif re.search(
                                r"Honkbal|혼크발|Pioneer|파이오니아|American\s+Association|아메리칸\s*어소시에이션|"
                                r"Atlantic\s+League|애틀랜틱\s*리그|Frontier\s+League|프런티어\s*리그|"
                                r"British\s+National|영국\s*내셔널|\b(?:HH|PIO|AA|ALPB|FL)\s+(?:명예의\s*전당|선수|이주의\s*선수)",
                                head_txt,
                                re.IGNORECASE,
                            ):
                                lid = None
                            elif re.search(r"All-Star|올스타", head_txt, re.IGNORECASE):
                                if (
                                    (re.search(r"American\s+League", head_txt, re.IGNORECASE) and re.search(r"National\s+League", head_txt, re.IGNORECASE))
                                    or (re.search(r"아메리칸\s*리그", head_txt) and re.search(r"내셔널\s*리그", head_txt))
                                    or re.search(r"(?:American|National)\s+League\s+All-Stars|(?:아메리칸|내셔널)\s*리그\s*올스타|\bMLB\b|Major\s+League\s+Baseball", head_txt, re.IGNORECASE)
                                ):
                                    lid = league_by_key.get("MLB")
                                elif (
                                    (re.search(r"\bDream\b", head_txt, re.IGNORECASE) and re.search(r"\bNanum\b", head_txt, re.IGNORECASE))
                                    or (re.search(r"드림", head_txt) and re.search(r"나눔", head_txt))
                                    or re.search(r"\bKBO\b", head_txt, re.IGNORECASE)
                                ):
                                    lid = league_by_key.get("KBO")
                            elif not pm.teams and primary_pid and primary_pid in player_league:
                                lid = player_league[primary_pid]

                        cur = conn.execute(
                            """INSERT OR IGNORE INTO league_events (
                                 save_id, message_id, event_type, title, body, event_date, season,
                                 league_id, primary_player_id, primary_team_id, player_ids_json, team_ids_json
                               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                save_id, pm.message_id, pm.event_type, pm.title, pm.clean_body,
                                pm.event_date, pm.season, lid, primary_pid, primary_tid,
                                json.dumps([p[0] for p in pm.players]),
                                json.dumps([t[0] for t in pm.teams]),
                            ),
                        )
                        if cur.rowcount > 0:
                            new_events_count += 1
                            if cur.lastrowid:
                                new_event_row_ids.append(int(cur.lastrowid))

                    # Normalize only newly inserted events (and any rows still missing event_date)
                    if new_event_row_ids:
                        fluff_ids = []
                        date_updates = []
                        type_updates = []
                        league_updates = []
                        ph_ev = ",".join("?" for _ in new_event_row_ids)
                        ev_rows = conn.execute(
                            f"""SELECT id, message_id, event_type, title, body, event_date, season, league_id
                                FROM league_events
                                WHERE save_id = ? AND (id IN ({ph_ev}) OR event_date IS NULL OR event_date = '')""",
                            [save_id, *new_event_row_ids],
                        ).fetchall()
                        for er in ev_rows:
                            if is_fluff_event(er["title"], er["body"], er["event_type"]):
                                fluff_ids.append((er["id"],))
                                continue
                            if er["league_id"] is None and er["event_type"] == "award":
                                head_txt = f"{er['title'] or ''} {(er['body'] or '')[:500]}"
                                if re.search(r"All-Star|올스타", head_txt, re.IGNORECASE):
                                    inferred_lid = None
                                    if (
                                        (re.search(r"American\s+League", head_txt, re.IGNORECASE) and re.search(r"National\s+League", head_txt, re.IGNORECASE))
                                        or (re.search(r"아메리칸\s*리그", head_txt) and re.search(r"내셔널\s*리그", head_txt))
                                        or re.search(r"(?:American|National)\s+League\s+All-Stars|(?:아메리칸|내셔널)\s*리그\s*올스타|\bMLB\b|Major\s+League\s+Baseball", head_txt, re.IGNORECASE)
                                    ):
                                        inferred_lid = league_by_key.get("MLB")
                                    elif (
                                        (re.search(r"\bDream\b", head_txt, re.IGNORECASE) and re.search(r"\bNanum\b", head_txt, re.IGNORECASE))
                                        or (re.search(r"드림", head_txt) and re.search(r"나눔", head_txt))
                                        or re.search(r"\bKBO\b", head_txt, re.IGNORECASE)
                                    ):
                                        inferred_lid = league_by_key.get("KBO")
                                    if inferred_lid is not None:
                                        league_updates.append((inferred_lid, er["id"]))
                            dt = er["event_date"] or extract_date_from_text(er["body"])
                            if not dt:
                                if date_anchors is None:
                                    date_anchors = scan_message_date_anchors(msg_dir, anchor_mtimes=anchor_mtimes)
                                dt = resolve_message_date(er["message_id"], date_anchors)
                            if dt:
                                yr = int(dt[:4])
                                mo = int(dt[5:7]) if len(dt) >= 7 and dt[5:7].isdigit() else 0
                                if (
                                    er["event_type"] == "award"
                                    and mo in (9, 10, 11, 12)
                                    and re.search(r"Hall of Fame|명예의\s*전당", er["title"] or "", re.IGNORECASE)
                                    and not re.search(r"입성할까|Will\s+.+?\s+Be\s+Elected", er["title"] or "", re.IGNORECASE)
                                ):
                                    yr = yr + 1
                                    dt = f"{yr}-01-15"
                                if er["event_date"] != dt or er["season"] != yr:
                                    date_updates.append((dt, yr, er["id"]))
                            if er["event_type"] == "championship":
                                t_low = (er["title"] or "").lower()
                                if "agreement reached" in t_low or "signs" in t_low or "signed" in t_low:
                                    type_updates.append(("signing", er["id"]))
                                elif any(k in t_low for k in (
                                    "elimination", "out of playoff race",
                                    "플레이오프 진출 실패", "플레이오프 진출 경쟁에서 탈락", "플레이오프 좌절", "플레이오프 탈락",
                                    "포스트시즌 진출 실패", "포스트시즌 진출 경쟁에서 탈락", "포스트시즌 탈락", "포스트시즌 좌절",
                                    "가을야구 탈락", "가을야구 좌절",
                                )):
                                    fluff_ids.append((er["id"],))
                                elif re.search(r"\d[\d,]*\s*(?:번째\s*)?(?:안타|홈런|타점|득점|도루|승|탈삼진|삼진|세이브|이닝|경기)?\s*달성", t_low):
                                    type_updates.append(("milestone", er["id"]))
                                elif any(k in t_low for k in ("top gloves", "best gloves", "best glovemen", "top glovemen", "best fielders", "platinum stick", "silver slugger", "great glove", "gold glove")):
                                    type_updates.append(("award", er["id"]))
                            elif er["event_type"] == "injury":
                                t_low = (er["title"] or "").lower()
                                if any(k in t_low for k in ("와일드카드 우승", "플레이오프 시작", "플레이오프 우승")):
                                    type_updates.append(("championship", er["id"]))
                        if fluff_ids:
                            conn.executemany("DELETE FROM league_events WHERE id = ?", fluff_ids)
                        if date_updates:
                            conn.executemany(
                                "UPDATE league_events SET event_date = ?, season = ? WHERE id = ?",
                                date_updates,
                            )
                        if type_updates:
                            conn.executemany(
                                "UPDATE league_events SET event_type = ? WHERE id = ?",
                                type_updates,
                            )
                        if league_updates:
                            conn.executemany(
                                "UPDATE league_events SET league_id = ? WHERE id = ?",
                                league_updates,
                            )

    # Persist live minor league box scores for org affiliates (isolated from MLB milestones)
    if parsed_minor_boxes:
        parsed_minor_boxes.sort(key=lambda item: (item[0].game_date, item[0].game_id))
        with get_conn() as conn:
            for mbox, entry_mtime, minor_replace_gid in parsed_minor_boxes:
                if minor_replace_gid is not None:
                    conn.execute("DELETE FROM org_minor_game_batting WHERE save_id = ? AND game_id = ?", (save_id, minor_replace_gid))
                    conn.execute("DELETE FROM org_minor_game_pitching WHERE save_id = ? AND game_id = ?", (save_id, minor_replace_gid))
                conn.execute(
                    """INSERT OR REPLACE INTO org_minor_games
                       (save_id, game_id, league_id, game_date, season, away_team_id, home_team_id, box_file, box_mtime)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        save_id, mbox.game_id, mbox.league_id, mbox.game_date, mbox.season,
                        mbox.away_team_id, mbox.home_team_id, mbox.box_file, entry_mtime,
                    ),
                )
                for tid, batters, pitchers in (
                    (mbox.away_team_id, mbox.away_batting, mbox.away_pitching),
                    (mbox.home_team_id, mbox.home_batting, mbox.home_pitching),
                ):
                    if tid not in org_minor_team_ids:
                        continue
                    for b in batters:
                        conn.execute(
                            """INSERT OR REPLACE INTO org_minor_game_batting
                               (save_id, game_id, player_id, team_id, league_id, season, game_date,
                                ab, r, h, doubles, triples, hr, rbi, bb, hbp, sf, k, sb)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                save_id, mbox.game_id, b.player_id, tid, mbox.league_id, mbox.season, mbox.game_date,
                                b.ab, b.r, b.h, b.doubles, b.triples, b.hr, b.rbi, b.bb, b.hbp, b.sf, b.k, b.sb,
                            ),
                        )
                    for p in pitchers:
                        conn.execute(
                            """INSERT OR REPLACE INTO org_minor_game_pitching
                               (save_id, game_id, player_id, team_id, league_id, season, game_date,
                                is_starter, outs, h, r, er, bb, k, hr, w, l, sv, hld)
                               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                            (
                                save_id, mbox.game_id, p.player_id, tid, mbox.league_id, mbox.season, mbox.game_date,
                                1 if p.is_starter else 0, p.outs, p.h, p.r, p.er, p.bb, p.k, p.hr, p.w, p.l, p.sv, p.hld,
                            ),
                        )
                if minor_replace_gid is None:
                    new_minor_games_count += 1

    has_box_changes = bool(parsed_boxes or ex_gids)
    has_msg_changes = bool(new_events_count > 0)
    has_minor_changes = bool(parsed_minor_boxes)
    now_iso = datetime.now().isoformat(timespec="seconds")

    # One-time automatic repair for saves upgraded from the old hardcoded 144/162 postseason rule
    recheck_changed_seasons: Set[int] = set()
    with get_conn() as conn:
        recheck_key = f"postseason_recheck_v1_{save_id}"
        if not conn.execute("SELECT 1 FROM app_settings WHERE key = ?", (recheck_key,)).fetchone():
            _mark_postseason_games(
                conn,
                save_id,
                save_path=save_path,
                changed_seasons_out=recheck_changed_seasons,
            )
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, '1')",
                (recheck_key,),
            )

    if recheck_changed_seasons:
        affected_seasons.update(recheck_changed_seasons)

    # Fast early exit when no new/updated games, messages, minor games, or postseason fixes occurred
    if not has_box_changes and not has_msg_changes and not has_minor_changes and not recheck_changed_seasons:
        with get_conn() as conn:
            new_milestones = conn.execute(
                "SELECT COUNT(*) FROM milestones_achieved WHERE save_id = ?", (save_id,)
            ).fetchone()[0]
            conn.execute("UPDATE saves SET last_synced_at = ? WHERE id = ?", (now_iso, save_id))
        return {
            "save_id": save_id,
            "new_games": 0,
            "updated_games": 0,
            "new_minor_games": 0,
            "skipped_untracked_games": skipped_untracked,
            "skipped_cutoff_boxes": skipped_cutoff_boxes,
            "new_feats": 0,
            "new_events": 0,
            "milestones_total": new_milestones,
            "new_unlocalized": 0,
            "total_unlocalized": 0,
            "active_save_unlocalized": 0,
            "synced_at": now_iso,
        }

    # Resolve any abbreviated ('A. Kelly') or surname-only box-score names via import_export/*_rosters.txt
    if has_box_changes:
        with get_conn() as conn:
            roster_names = parse_roster_names(save_path / "import_export")
            if roster_names:
                cand_rows = conn.execute(
                    "SELECT player_id, name FROM players WHERE save_id = ? AND name IS NOT NULL AND name != ''",
                    (save_id,),
                ).fetchall()
                _re_abbr = re.compile(r"^[A-Z]\.\s+")
                _re_partial_suffix = re.compile(r"^[A-Za-z'’-]+\s+(?:Jr\.|Sr\.|II|III|IV)$")
                _re_partial_prefix = re.compile(r"^(?:De|La|Del|Dos|Van|Von|bin)\s+", re.IGNORECASE)
                for ar in cand_rows:
                    cur_nm = (ar["name"] or "").strip()
                    if not (
                        _re_abbr.match(cur_nm)
                        or _re_partial_suffix.match(cur_nm)
                        or (_re_partial_prefix.match(cur_nm) and len(cur_nm.split()) <= 3)
                    ):
                        continue
                    full = roster_names.get(ar["player_id"])
                    if full and full != cur_nm and not _re_abbr.match(full):
                        conn.execute(
                            "UPDATE players SET name = ?, short_name = COALESCE(short_name, ?) WHERE save_id = ? AND player_id = ?",
                            (full, cur_nm, save_id, ar["player_id"]),
                        )
                        conn.execute(
                            "UPDATE special_feats SET player_name = ? WHERE save_id = ? AND player_id = ? AND player_name = ?",
                            (full, save_id, ar["player_id"], cur_nm),
                        )

    # Reconcile player current_team_id (incrementally for affected players when possible)
    if has_box_changes or has_msg_changes:
        with get_conn() as conn:
            target_pids = affected_player_ids if (not ex_gids and affected_player_ids) else None
            reconcile_player_teams(conn, save_id, player_ids=target_pids)
            if has_box_changes:
                world_info = read_save_world_info(save_path)
                world_season: Optional[int] = None
                if world_info and world_info.get("world_date"):
                    try:
                        world_season = int(str(world_info["world_date"])[:4])
                    except ValueError:
                        world_season = None
                sync_season_park_factors(conn, save_id, save_path, current_season_hint=world_season)
                compute_and_store_league_contexts(conn, save_id)

    # Recompute milestones (incremental for affected seasons/games during routine sync; full on purge/retirement)
    if ex_gids or has_retirement_msg:
        new_milestones = recalculate_milestones(save_id)
    elif (parsed_boxes or recheck_changed_seasons) and affected_seasons:
        new_milestones = recalculate_milestones(
            save_id,
            incremental_seasons=affected_seasons,
            incremental_game_ids=affected_game_ids if not recheck_changed_seasons else None,
        )
    else:
        with get_conn() as conn:
            new_milestones = conn.execute(
                "SELECT COUNT(*) FROM milestones_achieved WHERE save_id = ?", (save_id,)
            ).fetchone()[0]

    with get_conn() as conn:
        loc_res = sync_localization_from_db(conn) if (has_box_changes or has_msg_changes) else {}
        conn.execute("UPDATE saves SET last_synced_at = ? WHERE id = ?", (now_iso, save_id))

    return {
        "save_id": save_id,
        "new_games": new_games_count,
        "updated_games": updated_games_count,
        "new_minor_games": new_minor_games_count,
        "skipped_untracked_games": skipped_untracked,
        "skipped_cutoff_boxes": skipped_cutoff_boxes,
        "new_feats": new_feats_count,
        "new_events": new_events_count,
        "milestones_total": new_milestones,
        "new_unlocalized": loc_res.get("added_unlocalized", 0),
        "total_unlocalized": loc_res.get("total_unlocalized", 0),
        "active_save_unlocalized": loc_res.get("active_save_unlocalized", 0),
        "synced_at": now_iso,
    }


def _format_batter_line(row) -> str:
    parts = [f"{row['ab']}타수 {row['h']}안타"]
    if row["hr"] > 0:
        parts.append(f"{row['hr']}홈런")
    if row["rbi"] > 0:
        parts.append(f"{row['rbi']}타점")
    if row["r"] > 0:
        parts.append(f"{row['r']}득점")
    if row["bb"] > 0:
        parts.append(f"{row['bb']}볼넷")
    if row["sb"] > 0:
        parts.append(f"{row['sb']}도루")
    return " ".join(parts)


def _format_pitcher_line(row) -> str:
    outs = row["outs"] or 0
    ip = f"{outs // 3}.{outs % 3}"
    parts = [f"{ip}이닝", f"{row['h']}피안타", f"{row['er']}자책", f"{row['k']}탈삼진"]
    if row["bb"] > 0:
        parts.append(f"{row['bb']}볼넷")
    if row["pitches"] > 0:
        parts.append(f"{row['pitches']}구")
    return " ".join(parts)


def recalculate_game_feats(
    save_id: int,
    conn: sqlite3.Connection,
    game_ids: Optional[Set[int]] = None,
) -> int:
    """
    Recalculates single-game milestones & special feats from game_batting / game_pitching / games
    strictly according to enabled `milestone_rules` where scope IN ('game', 'ps_game').
    Supports exclusive groups (e.g., game_hits: 4/5/6/7+안타 -> only highest matched tier recorded).
    When `game_ids` is provided, recalculates only those games incrementally.
    """
    game_rules = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM milestone_rules WHERE enabled = 1 AND scope IN ('game', 'ps_game') ORDER BY threshold DESC"
        )
    ]
    target_gids = sorted(game_ids) if game_ids is not None else None
    if target_gids is not None:
        if not target_gids:
            return 0
        for i in range(0, len(target_gids), 500):
            chunk = target_gids[i : i + 500]
            ph = ",".join("?" for _ in chunk)
            conn.execute(
                f"DELETE FROM special_feats WHERE save_id = ? AND game_id IN ({ph})",
                [save_id, *chunk],
            )
    else:
        conn.execute("DELETE FROM special_feats WHERE save_id = ?", (save_id,))
    if not game_rules:
        return 0

    def _iter_by_gids(sql_base: str, suffix: str = ""):
        if target_gids is None:
            yield from conn.execute(f"{sql_base} {suffix}", (save_id,))
        else:
            for i in range(0, len(target_gids), 500):
                chunk = target_gids[i : i + 500]
                ph = ",".join("?" for _ in chunk)
                yield from conn.execute(f"{sql_base} AND game_id IN ({ph}) {suffix}", [save_id, *chunk])

    games_map = {
        r["game_id"]: dict(r)
        for r in _iter_by_gids(
            "SELECT game_id, league_id, season, game_date, away_team_id, home_team_id, away_score, home_score, away_hits, home_hits, COALESCE(is_postseason, 0) AS is_postseason FROM games WHERE save_id = ?"
        )
    }
    players_name = {
        r["player_id"]: r["name"]
        for r in conn.execute("SELECT player_id, name FROM players WHERE save_id = ?", (save_id,))
    }
    teams_name = {
        r["team_id"]: r["name"]
        for r in conn.execute("SELECT team_id, name FROM teams WHERE save_id = ?", (save_id,))
    }

    # Organize game rules separated by scope ('game' vs 'ps_game') for numeric groups
    bat_numeric_by_scope: Dict[str, Dict[str, List[dict]]] = {"game": defaultdict(list), "ps_game": defaultdict(list)}
    pit_numeric_by_scope: Dict[str, Dict[str, List[dict]]] = {"game": defaultdict(list), "ps_game": defaultdict(list)}
    special_rule_map: Dict[str, dict] = {}
    for r in game_rules:
        sk = r["stat_key"]
        sc = r["scope"]
        if r["stat_type"] == "batting" and sk in ("h", "hr", "rbi", "r", "sb", "bb"):
            grp = r["group_key"] or f"{sc}_bat_{sk}"
            bat_numeric_by_scope[sc][grp].append(r)
        elif r["stat_type"] == "pitching" and sk in ("k", "outs", "ip"):
            grp = r["group_key"] or f"{sc}_pit_{sk}"
            pit_numeric_by_scope[sc][grp].append(r)
        elif sc == "game":
            special_rule_map[sk] = r

    # Sort each exclusive group descending by threshold so first match is the highest tier
    for sc in ("game", "ps_game"):
        for grp in bat_numeric_by_scope[sc]:
            bat_numeric_by_scope[sc][grp].sort(key=lambda x: x["threshold"], reverse=True)
        for grp in pit_numeric_by_scope[sc]:
            pit_numeric_by_scope[sc][grp].sort(key=lambda x: x["threshold"], reverse=True)

    rows_to_insert: List[tuple] = []

    # 1. Batting game records + Cycle + Team all-starters / all-batters feats
    game_team_starters: Dict[Tuple[int, int], List[sqlite3.Row]] = defaultdict(list)
    game_team_all_batters: Dict[Tuple[int, int], List[sqlite3.Row]] = defaultdict(list)
    for b in _iter_by_gids("SELECT * FROM game_batting WHERE save_id = ?"):
        gid = b["game_id"]
        g = games_map.get(gid)
        if not g:
            continue
        tid = b["team_id"]
        opp_id = g["home_team_id"] if tid == g["away_team_id"] else g["away_team_id"]
        pid = b["player_id"]
        pname = players_name.get(pid, str(pid))
        line_str = _format_batter_line(b)
        sc_key = "ps_game" if g["is_postseason"] else "game"

        game_team_all_batters[(gid, tid)].append(b)
        if b["is_starter"]:
            game_team_starters[(gid, tid)].append(b)

        # Exclusive numeric batting groups (e.g. 4/5/6/7+ hits, 2/3/4/5+ HR, 5..10+ RBI)
        for grp, grp_rules in bat_numeric_by_scope[sc_key].items():
            sk = grp_rules[0]["stat_key"]
            val = b[sk] or 0
            if val <= 0:
                continue
            max_thresh = grp_rules[0]["threshold"]
            for idx, r in enumerate(grp_rules):
                if val >= r["threshold"]:
                    remark = f" ({val}{sk_unit(sk)})" if (idx == 0 and val > max_thresh) else ""
                    summary = f"{r['label']}{remark} | {line_str}"
                    rows_to_insert.append((
                        save_id, f"rule_{r['id']}", r["label"], b["league_id"], b["season"],
                        gid, b["game_date"], tid, opp_id, pid, pname, summary,
                        json.dumps({"val": val, "line": line_str, "ab": b["ab"], "h": b["h"], "hr": b["hr"], "rbi": b["rbi"], "r": b["r"]}, ensure_ascii=False),
                        r["id"], r["tier"], "batting",
                    ))
                    break  # Exclusive: only record highest matched rule in this group!

        # Cycle
        if "cycle" in special_rule_map:
            singles = b["h"] - (b["doubles"] + b["triples"] + b["hr"])
            if singles >= 1 and b["doubles"] >= 1 and b["triples"] >= 1 and b["hr"] >= 1:
                r = special_rule_map["cycle"]
                summary = f"사이클링 히트 | {line_str} (2루타 {b['doubles']}, 3루타 {b['triples']}, 홈런 {b['hr']})"
                rows_to_insert.append((
                    save_id, "cycle", r["label"], b["league_id"], b["season"],
                    gid, b["game_date"], tid, opp_id, pid, pname, summary,
                    json.dumps({"line": line_str, "2b": b["doubles"], "3b": b["triples"], "hr": b["hr"]}, ensure_ascii=False),
                    r["id"], r["tier"], "batting",
                ))

    # Team batting feats (All Starters & All Batters Hit / Run / RBI)
    for (gid, tid), starters in game_team_starters.items():
        if len(starters) < 9:
            continue
        g = games_map.get(gid)
        if not g:
            continue
        opp_id = g["home_team_id"] if tid == g["away_team_id"] else g["away_team_id"]
        tname = teams_name.get(tid, str(tid))
        score_str = f"{g['away_score']}-{g['home_score']}" if tid == g["away_team_id"] else f"{g['home_score']}-{g['away_score']}"
        for key, field_name, ko_word in (
            ("all_starters_hit", "h", "안타"),
            ("all_starters_run", "r", "득점"),
            ("all_starters_rbi", "rbi", "타점"),
        ):
            if key in special_rule_map and all(s[field_name] >= 1 for s in starters):
                r = special_rule_map[key]
                summary = f"선발 {len(starters)}명 전원 {ko_word} ({score_str})"
                rows_to_insert.append((
                    save_id, key, r["label"], g["league_id"], g["season"],
                    gid, g["game_date"], tid, opp_id, 0, tname, summary,
                    json.dumps({"starters_count": len(starters), "score": score_str}, ensure_ascii=False),
                    r["id"], r["tier"], "team",
                ))
        all_batters = game_team_all_batters.get((gid, tid), [])
        if len(all_batters) >= 9:
            for key, field_name, ko_word in (
                ("all_batters_hit", "h", "안타"),
                ("all_batters_run", "r", "득점"),
                ("all_batters_rbi", "rbi", "타점"),
            ):
                if key in special_rule_map and all(s[field_name] >= 1 for s in all_batters):
                    r = special_rule_map[key]
                    summary = f"출장 타자 {len(all_batters)}명 전원 {ko_word} ({score_str})"
                    rows_to_insert.append((
                        save_id, key, r["label"], g["league_id"], g["season"],
                        gid, g["game_date"], tid, opp_id, 0, tname, summary,
                        json.dumps({"batters_count": len(all_batters), "score": score_str}, ensure_ascii=False),
                        r["id"], r["tier"], "team",
                    ))

    # 2. Pitching game records + No-Hitter / Perfect Game / Team No-Hitter / Maddux
    game_team_pitchers: Dict[Tuple[int, int], List[sqlite3.Row]] = defaultdict(list)
    for p in _iter_by_gids("SELECT * FROM game_pitching WHERE save_id = ?", "ORDER BY pitch_order ASC"):
        gid = p["game_id"]
        g = games_map.get(gid)
        if not g:
            continue
        tid = p["team_id"]
        opp_id = g["home_team_id"] if tid == g["away_team_id"] else g["away_team_id"]
        pid = p["player_id"]
        pname = players_name.get(pid, str(pid))
        line_str = _format_pitcher_line(p)
        game_team_pitchers[(gid, tid)].append(p)
        sc_key = "ps_game" if g["is_postseason"] else "game"

        # Exclusive numeric pitching groups (e.g. 10/15/20/25+ K, PS 7/8/9+ IP)
        for grp, grp_rules in pit_numeric_by_scope[sc_key].items():
            sk = grp_rules[0]["stat_key"]
            val = ((p["outs"] or 0) // 3) if sk == "ip" else (p[sk] or 0)
            if val <= 0:
                continue
            max_thresh = grp_rules[0]["threshold"]
            for idx, r in enumerate(grp_rules):
                if val >= r["threshold"]:
                    remark = f" ({val}{sk_unit(sk)})" if (idx == 0 and val > max_thresh) else ""
                    summary = f"{r['label']}{remark} | {line_str}"
                    rows_to_insert.append((
                        save_id, f"rule_{r['id']}", r["label"], p["league_id"], p["season"],
                        gid, p["game_date"], tid, opp_id, pid, pname, summary,
                        json.dumps({"val": val, "line": line_str}, ensure_ascii=False),
                        r["id"], r["tier"], "pitching",
                    ))
                    break

    for (gid, tid), pitchers in game_team_pitchers.items():
        g = games_map.get(gid)
        if not g:
            continue
        opp_id = g["home_team_id"] if tid == g["away_team_id"] else g["away_team_id"]
        opp_hits = g["home_hits"] if tid == g["away_team_id"] else g["away_hits"]
        opp_runs = g["home_score"] if tid == g["away_team_id"] else g["away_score"]
        total_outs = sum(p["outs"] for p in pitchers)

        # Individual complete-game hierarchy (exclusive: perfect_game > no_hitter > maddux > sho > cg)
        if len(pitchers) == 1:
            p = pitchers[0]
            if p["outs"] >= 27:
                line_str = _format_pitcher_line(p)
                pname = players_name.get(p["player_id"], str(p["player_id"]))
                is_perfect = (opp_hits == 0 and opp_runs == 0 and p["bb"] == 0 and p["bf"] == p["outs"])
                is_nh = (opp_hits == 0)
                is_sho = (p["r"] == 0 and opp_runs == 0)
                is_maddux = (is_sho and 0 < p["pitches"] < 100)

                chosen_key = None
                if is_perfect and "perfect_game" in special_rule_map:
                    chosen_key = "perfect_game"
                elif is_nh and "no_hitter" in special_rule_map:
                    chosen_key = "no_hitter"
                elif is_maddux and "maddux" in special_rule_map:
                    chosen_key = "maddux"
                elif is_sho and "sho" in special_rule_map:
                    chosen_key = "sho"
                elif "cg" in special_rule_map:
                    chosen_key = "cg"

                if chosen_key:
                    r = special_rule_map[chosen_key]
                    rows_to_insert.append((
                        save_id, chosen_key, r["label"], g["league_id"], g["season"],
                        gid, g["game_date"], tid, opp_id, p["player_id"], pname,
                        f"{r['label']} | {line_str}",
                        json.dumps({"line": line_str}, ensure_ascii=False),
                        r["id"], r["tier"], "pitching",
                    ))
        elif len(pitchers) > 1 and opp_hits == 0 and total_outs >= 27:
            # Combined team perfect game or team no-hitter
            total_bb = sum(p["bb"] for p in pitchers)
            total_bf = sum(p["bf"] for p in pitchers)
            tname = teams_name.get(tid, str(tid))
            pnames = ", ".join(players_name.get(p["player_id"], str(p["player_id"])) for p in pitchers)
            if opp_runs == 0 and total_bb == 0 and total_bf == total_outs and "team_perfect_game" in special_rule_map:
                r = special_rule_map["team_perfect_game"]
                rows_to_insert.append((
                    save_id, "team_perfect_game", r["label"], g["league_id"], g["season"],
                    gid, g["game_date"], tid, opp_id, 0, tname,
                    f"팀 퍼펙트게임 ({len(pitchers)}명 합작: {pnames})",
                    json.dumps({"pitcher_count": len(pitchers)}, ensure_ascii=False),
                    r["id"], r["tier"], "team",
                ))
            elif "team_no_hitter" in special_rule_map:
                r = special_rule_map["team_no_hitter"]
                rows_to_insert.append((
                    save_id, "team_no_hitter", r["label"], g["league_id"], g["season"],
                    gid, g["game_date"], tid, opp_id, 0, tname,
                    f"팀 노히트노런 ({len(pitchers)}명 합작: {pnames})",
                    json.dumps({"pitcher_count": len(pitchers)}, ensure_ascii=False),
                    r["id"], r["tier"], "team",
                ))

    # 3. PBP-derived game feats (Grand Slam, Walk-off, Immaculate Inning, Back-to-Back HRs)
    pbp_keys = {"grand_slam", "walkoff_hr", "walkoff_hit", "walkoff_other", "immaculate_inning", "b2b_hr"}
    b2b_rules = sorted(
        [r for r in game_rules if r["stat_type"] == "team" and r["stat_key"] == "b2b_hr"],
        key=lambda x: x["threshold"],
        reverse=True,
    )
    if any(k in special_rule_map for k in pbp_keys) or b2b_rules:
        for pr in _iter_by_gids("SELECT game_id, pbp_json FROM game_pbp_summary WHERE save_id = ?"):
            gid = pr["game_id"]
            g = games_map.get(gid)
            if not g or not pr["pbp_json"] or pr["pbp_json"] == "{}":
                continue
            try:
                pbp = json.loads(pr["pbp_json"])
            except Exception:
                continue

            # Grand Slams
            if "grand_slam" in special_rule_map:
                r_gs = special_rule_map["grand_slam"]
                for gs in pbp.get("grand_slams") or []:
                    tid = gs["team_id"]
                    opp_id = g["home_team_id"] if tid == g["away_team_id"] else g["away_team_id"]
                    pid = gs["player_id"]
                    pname = players_name.get(pid, gs.get("player_name") or str(pid))
                    pit_name = gs.get("pitcher_name") or ""
                    inn = gs.get("inning") or ""
                    ctx = f"{inn} {pit_name} 상대로 만루 홈런".strip() if pit_name else f"{inn} 만루 홈런".strip()
                    rows_to_insert.append((
                        save_id, "grand_slam", r_gs["label"], g["league_id"], g["season"],
                        gid, g["game_date"], tid, opp_id, pid, pname, ctx,
                        json.dumps(gs, ensure_ascii=False), r_gs["id"], r_gs["tier"], "batting",
                    ))

            # Walk-off
            wo = pbp.get("walkoff")
            if wo:
                wkey = "walkoff_hr" if wo.get("kind") == "hr" else ("walkoff_hit" if wo.get("kind") == "hit" else "walkoff_other")
                if wkey in special_rule_map:
                    r_wo = special_rule_map[wkey]
                    tid = wo["team_id"]
                    opp_id = g["home_team_id"] if tid == g["away_team_id"] else g["away_team_id"]
                    pid = wo["player_id"]
                    pname = players_name.get(pid, wo.get("player_name") or str(pid))
                    pit_name = wo.get("pitcher_name") or ""
                    desc = wo.get("desc") or r_wo["label"]
                    ctx = f"{desc} (상대 투수: {pit_name})" if pit_name else desc
                    rows_to_insert.append((
                        save_id, wkey, r_wo["label"], g["league_id"], g["season"],
                        gid, g["game_date"], tid, opp_id, pid, pname, ctx,
                        json.dumps(wo, ensure_ascii=False), r_wo["id"], r_wo["tier"], "batting",
                    ))

            # Immaculate Inning
            if "immaculate_inning" in special_rule_map:
                r_im = special_rule_map["immaculate_inning"]
                for im in pbp.get("immaculate_innings") or []:
                    tid = im["team_id"]
                    opp_id = g["home_team_id"] if tid == g["away_team_id"] else g["away_team_id"]
                    pid = im["pitcher_id"]
                    pname = players_name.get(pid, im.get("pitcher_name") or str(pid))
                    batters_txt = ", ".join(im.get("batters") or [])
                    ctx = f"{im.get('inning', '')} 9구 3탈삼진 ({batters_txt})".strip()
                    rows_to_insert.append((
                        save_id, "immaculate_inning", r_im["label"], g["league_id"], g["season"],
                        gid, g["game_date"], tid, opp_id, pid, pname, ctx,
                        json.dumps(im, ensure_ascii=False), r_im["id"], r_im["tier"], "pitching",
                    ))

            # Back-to-Back (2/3/4+) Team HRs
            if b2b_rules:
                for b2b in pbp.get("b2b_hrs") or []:
                    cnt = b2b.get("count", 0)
                    tid = b2b["team_id"]
                    opp_id = g["home_team_id"] if tid == g["away_team_id"] else g["away_team_id"]
                    tname = teams_name.get(tid, str(tid))
                    bnames = ", ".join(players_name.get(x["player_id"], x["name"]) for x in (b2b.get("batters") or []))
                    for r_b2b in b2b_rules:
                        if cnt >= r_b2b["threshold"]:
                            ctx = f"{b2b.get('inning', '')} {bnames} ({cnt}연속 홈런)".strip()
                            rows_to_insert.append((
                                save_id, f"b2b_hr_{r_b2b['threshold']}", r_b2b["label"], g["league_id"], g["season"],
                                gid, g["game_date"], tid, opp_id, 0, tname, ctx,
                                json.dumps(b2b, ensure_ascii=False), r_b2b["id"], r_b2b["tier"], "team",
                            ))
                            break

    conn.executemany(
        """INSERT OR IGNORE INTO special_feats (
             save_id, feat_type, feat_label, league_id, season, game_id, game_date,
             team_id, opponent_team_id, player_id, player_name, summary, details_json,
             rule_id, tier, subject_type
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows_to_insert,
    )
    return len(rows_to_insert)


def sk_unit(stat_key: str) -> str:
    return {"h": "안타", "hr": "홈런", "rbi": "타점", "r": "득점", "sb": "도루", "bb": "볼넷", "k": "탈삼진", "ip": "이닝"}.get(stat_key, "")


MLB_AL_TEAMS = {
    "Baltimore Orioles", "Boston Red Sox", "Chicago White Sox", "Cleveland Guardians",
    "Detroit Tigers", "Houston Astros", "Kansas City Royals", "Los Angeles Angels",
    "Minnesota Twins", "New York Yankees", "Athletics", "Oakland Athletics",
    "Sacramento Athletics", "Las Vegas Athletics", "Seattle Mariners",
    "Tampa Bay Rays", "Texas Rangers", "Toronto Blue Jays",
}
MLB_NL_TEAMS = {
    "Arizona Diamondbacks", "Atlanta Braves", "Chicago Cubs", "Cincinnati Reds",
    "Colorado Rockies", "Los Angeles Dodgers", "Miami Marlins", "Milwaukee Brewers",
    "New York Mets", "Philadelphia Phillies", "Pittsburgh Pirates", "San Diego Padres",
    "San Francisco Giants", "St. Louis Cardinals", "Washington Nationals",
}

RATE_STAT_KEYS = {"avg", "obp", "ops", "wrc_plus", "era", "fip", "era_minus", "fip_minus"}
TITLE_STAT_KEYS = {
    "title_avg", "title_hr", "title_rbi", "title_h", "title_r", "title_obp", "title_sb", "title_ops", "title_wrc_plus",
    "title_era", "title_fip", "title_era_minus", "title_fip_minus", "title_w", "title_sv", "title_hld", "title_k", "title_ip", "title_wpct",
}
COMBO_STAT_KEYS = {"club_hr_sb", "triple_crown_batting", "triple_crown_pitching"}
EVENT_RULE_KEYS = {
    "ps_berth", "ps_win_wc", "ps_win_ds", "ps_win_cs", "ps_win_ws",
    "award_bat_wm", "award_bat_pos", "award_pit_wm", "award_reliever", "award_cy",
    "award_allstar", "award_rookie_wm", "award_roy", "award_defense", "award_mvp",
}
NON_CUMULATIVE_KEYS = RATE_STAT_KEYS | TITLE_STAT_KEYS | COMBO_STAT_KEYS | EVENT_RULE_KEYS
FIP_CONSTANT = 3.10


def deduplicate_league_events(conn: sqlite3.Connection, save_id: Optional[int] = None) -> int:
    """
    Removes duplicate rows in `league_events` sharing the same
    (save_id, season, title, body[:120] or event_date when body is empty),
    keeping the earliest row (MIN(id)). This also cleans duplicates whose
    interpolated `event_date` shifted slightly or whose `event_type` was
    normalized after insertion.
    Returns the number of deleted duplicate rows.
    """
    if save_id is not None:
        cur = conn.execute(
            """DELETE FROM league_events
               WHERE save_id = ?
                 AND id NOT IN (
                     SELECT MIN(id)
                     FROM league_events
                     WHERE save_id = ?
                     GROUP BY save_id,
                              COALESCE(season, CAST(substr(COALESCE(event_date, ''), 1, 4) AS INTEGER), 0),
                              COALESCE(title, ''),
                              CASE WHEN COALESCE(body, '') = '' THEN COALESCE(event_date, '') ELSE substr(body, 1, 120) END
                 )""",
            (save_id, save_id),
        )
    else:
        cur = conn.execute(
            """DELETE FROM league_events
               WHERE id NOT IN (
                   SELECT MIN(id)
                   FROM league_events
                   GROUP BY save_id,
                            COALESCE(season, CAST(substr(COALESCE(event_date, ''), 1, 4) AS INTEGER), 0),
                            COALESCE(title, ''),
                            CASE WHEN COALESCE(body, '') = '' THEN COALESCE(event_date, '') ELSE substr(body, 1, 120) END
               )"""
        )
    return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0


def _read_csv_schedule_lengths(save_path: Optional[Path]) -> Dict[int, Tuple[int, int]]:
    """
    Reads optional OOTP `import_export/csv/leagues.csv` if present.
    Returns {league_id: (season_year, schedule_length)}.
    """
    if not save_path:
        return {}
    leagues_csv = Path(save_path) / "import_export" / "csv" / "leagues.csv"
    if not leagues_csv.exists():
        return {}
    out: Dict[int, Tuple[int, int]] = {}
    try:
        with leagues_csv.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if not header:
                return {}
            h = {col.strip().lstrip("\ufeff"): idx for idx, col in enumerate(header)}
            i_lid = h.get("league_id")
            i_yr = h.get("season_year")
            i_sched = h.get("schedule_length")
            if i_sched is None:
                i_sched = h.get("games_per_team")
            if i_lid is None or i_sched is None:
                return {}
            for row in reader:
                if not row or len(row) <= max(i_lid, i_sched):
                    continue
                try:
                    lid = int(float(row[i_lid].strip()))
                    sched = int(float(row[i_sched].strip()))
                    yr = int(float(row[i_yr].strip())) if (i_yr is not None and len(row) > i_yr and row[i_yr].strip()) else 0
                except ValueError:
                    continue
                if sched >= 40:
                    out[lid] = (yr, sched)
    except OSError:
        return {}
    return out


def _safe_iso_gap_days(later_iso: str, earlier_iso: str) -> int:
    try:
        return (date.fromisoformat(later_iso[:10]) - date.fromisoformat(earlier_iso[:10])).days
    except (ValueError, TypeError):
        return 0


def _infer_league_season_schedules(
    conn: sqlite3.Connection,
    save_id: int,
    seasons: Optional[Set[int]] = None,
    save_path: Optional[Path] = None,
) -> Dict[Tuple[int, int], Dict[str, Any]]:
    """
    Dynamically infers regular-season schedule length (`sched`) and mid-season status
    for each (league_id, season) using multiple signals:
      1) Optional `import_export/csv/leagues.csv` (`schedule_length`) for the matching season year
      2) Box-score linescore cumulative W-L(-T) records (`box_record_games`) & explicit playoff headers
      3) League-wide team game-count & last-game-date distribution (handles League Evolution
         such as KBO 12-team 154-game, shortened 133-game, or expanded MLB schedules even on
         already-ingested DB rows without CSV exports)
      4) Fallback default (144 for KBO, 162 for MLB) for small/synthetic datasets
    """
    if save_path is None:
        srow = conn.execute("SELECT path FROM saves WHERE id = ?", (save_id,)).fetchone()
        if srow and srow["path"]:
            save_path = Path(srow["path"])

    league_abbrs = {
        r["league_id"]: (r["abbr"] or r["name"] or "").upper()
        for r in conn.execute("SELECT league_id, name, abbr FROM leagues WHERE save_id = ?", (save_id,))
    }
    csv_scheds = _read_csv_schedule_lengths(save_path)

    if seasons is not None:
        s_list = sorted(int(s) for s in seasons)
        if not s_list:
            return {}
        ph = ",".join("?" for _ in s_list)
        rows = conn.execute(
            f"""SELECT league_id, season, game_date, away_team_id, home_team_id,
                       box_record_games, box_is_playoff
                FROM games WHERE save_id = ? AND season IN ({ph})""",
            [save_id, *s_list],
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT league_id, season, game_date, away_team_id, home_team_id,
                      box_record_games, box_is_playoff
               FROM games WHERE save_id = ?""",
            (save_id,),
        ).fetchall()

    # Aggregate per (league_id, season)
    team_g: Dict[Tuple[int, int], Dict[int, int]] = defaultdict(lambda: defaultdict(int))
    team_last_dt: Dict[Tuple[int, int], Dict[int, str]] = defaultdict(dict)
    max_box_reg_g: Dict[Tuple[int, int], int] = defaultdict(int)
    has_box_po: Dict[Tuple[int, int], bool] = defaultdict(bool)

    for r in rows:
        k = (int(r["league_id"]), int(r["season"]))
        dt = r["game_date"] or ""
        at = int(r["away_team_id"])
        ht = int(r["home_team_id"])
        team_g[k][at] += 1
        team_g[k][ht] += 1
        if dt > team_last_dt[k].get(at, ""):
            team_last_dt[k][at] = dt
        if dt > team_last_dt[k].get(ht, ""):
            team_last_dt[k][ht] = dt
        bpo = r["box_is_playoff"]
        brg = r["box_record_games"]
        if bpo == 1:
            has_box_po[k] = True
        elif brg is not None and brg >= 20:
            if brg > max_box_reg_g[k]:
                max_box_reg_g[k] = int(brg)

    result: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for k, tg_map in team_g.items():
        lid, season = k
        abbr = league_abbrs.get(lid, "")
        default_sched = 144 if "KBO" in abbr else 162
        # Filter out stray exhibition/All-Star teams (e.g. 1-game teams) when real teams played 40+ games
        if any(g >= 40 for g in tg_map.values()):
            real_tg = {t: g for t, g in tg_map.items() if g >= 20}
            if len(real_tg) >= 4:
                tg_map = real_tg

        n_teams = len(tg_map)
        counts = sorted(tg_map.values())
        max_g = counts[-1] if counts else 0
        min_g = counts[0] if counts else 0
        box_reg = max_box_reg_g.get(k, 0)

        csv_yr, csv_len = csv_scheds.get(lid, (0, 0))
        csv_confirmed = bool(csv_len >= 40 and (csv_yr == season or csv_yr == 0))
        csv_sched = csv_len if csv_confirmed else 0

        if n_teams < 4:
            sched = max(csv_sched or default_sched, box_reg)
            result[k] = {
                "sched": sched,
                "is_in_progress": False,
                "csv_confirmed": csv_confirmed,
                "n_teams": n_teams,
                "has_box_playoff_signal": has_box_po.get(k, False),
            }
            continue

        last_dts = {t: team_last_dt[k][t] for t in tg_map}
        season_max_dt = max(last_dts.values()) if last_dts else ""
        bottom_half = counts[: max(1, n_teams // 2)]
        bottom_max_g = bottom_half[-1]

        active_within_4d = sum(1 for dt in last_dts.values() if _safe_iso_gap_days(season_max_dt, dt) <= 4)
        active_on_max_dt = sum(1 for dt in last_dts.values() if dt == season_max_dt)
        stopped_2d = [tg_map[t] for t in tg_map if _safe_iso_gap_days(season_max_dt, last_dts[t]) >= 2]
        stopped_1d = [tg_map[t] for t in tg_map if _safe_iso_gap_days(season_max_dt, last_dts[t]) >= 1]
        min_stopped_teams = max(2, int(n_teams * 0.4 + 0.999))  # ceil(0.4 * n_teams)

        def _pick_stopped_sched(vals: List[int]) -> int:
            freq = Counter(vals)
            # Pick the most frequent game count (the non-playoff cluster);
            # break ties by smaller game count (non-playoff < eliminated playoff teams).
            return min(freq.items(), key=lambda kv: (-kv[1], kv[0]))[0]

        # 1. Explicit CSV schedule_length for this season year
        if csv_confirmed:
            sched = max(csv_sched, box_reg)
            is_in_progress = bool(
                active_within_4d > n_teams // 2 and max_g < sched and not has_box_po.get(k, False)
            )
            result[k] = {
                "sched": sched,
                "is_in_progress": is_in_progress,
                "csv_confirmed": True,
                "n_teams": n_teams,
                "has_box_playoff_signal": has_box_po.get(k, False),
            }
            continue

        # 2. Detect clear postseason split (non-playoff teams stopped at S, only <= half continued)
        split_sched: Optional[int] = None
        if bottom_max_g >= 60:
            if (
                len(stopped_2d) >= min_stopped_teams
                and active_within_4d <= max(2, n_teams // 2)
                and max_g > _pick_stopped_sched(stopped_2d)
            ):
                split_sched = _pick_stopped_sched(stopped_2d)
            elif (
                len(stopped_1d) >= min_stopped_teams
                and active_on_max_dt <= max(2, n_teams // 2)
                and max_g > _pick_stopped_sched(stopped_1d)
                and len(season_max_dt) >= 7
                and season_max_dt[5:7] in ("09", "10", "11")
            ):
                split_sched = _pick_stopped_sched(stopped_1d)
            elif (
                bottom_max_g >= 80
                and max_g >= bottom_max_g + 2
                and sum(1 for g in counts if g > bottom_max_g) <= max(2, n_teams // 2)
                and sum(1 for g in counts if abs(g - bottom_max_g) <= 2) >= min_stopped_teams
            ):
                split_sched = bottom_max_g

        if split_sched is not None:
            sched = max(split_sched, box_reg)
            result[k] = {
                "sched": sched,
                "is_in_progress": False,
                "csv_confirmed": False,
                "n_teams": n_teams,
                "has_box_playoff_signal": has_box_po.get(k, False),
            }
            continue

        # 3. Active regular season past default_sched (e.g. KBO 12-team 154-game league at game 148)
        if active_within_4d > n_teams // 2 and (max_g > default_sched or box_reg > default_sched):
            sched = max(default_sched, max_g, box_reg)
            result[k] = {
                "sched": sched,
                "is_in_progress": True,
                "csv_confirmed": False,
                "n_teams": n_teams,
                "has_box_playoff_signal": has_box_po.get(k, False),
            }
            continue

        # 4. Default regular season (in progress <= default_sched, or ended right at default_sched)
        sched = max(default_sched, box_reg)
        result[k] = {
            "sched": sched,
            "is_in_progress": False,
            "csv_confirmed": False,
            "n_teams": n_teams,
            "has_box_playoff_signal": has_box_po.get(k, False),
        }

    return result


def _mark_postseason_games(
    conn: sqlite3.Connection,
    save_id: int,
    seasons: Optional[Set[int]] = None,
    save_path: Optional[Path] = None,
    changed_seasons_out: Optional[Set[int]] = None,
) -> int:
    """
    Separates Postseason games from Regular Season games using multi-signal detection:
      1) Explicit box-score playoff header (`box_is_playoff = 1`)
      2) Box-score linescore W-L(-T) cumulative record (`box_record_games >= 20` -> regular;
         reset to 0..7 in late season after 60+ team games -> postseason)
      3) Dynamically inferred per-(league_id, season) schedule length from CSV & team game-count
         distribution (handles League Evolution such as KBO 154-game or shortened seasons)
      4) Fallback schedule length (144 for KBO, 162 for MLB)
    When `seasons` is provided, only evaluates games in those seasons.
    """
    sched_info = _infer_league_season_schedules(
        conn, save_id, seasons=seasons, save_path=save_path
    )
    league_abbrs = {
        r["league_id"]: (r["abbr"] or r["name"] or "").upper()
        for r in conn.execute("SELECT league_id, name, abbr FROM leagues WHERE save_id = ?", (save_id,))
    }
    team_counts: Dict[Tuple[int, int, int], int] = defaultdict(int)
    updates: List[Tuple[int, int, int]] = []
    ps_count = 0

    if seasons is not None:
        s_list = sorted(int(s) for s in seasons)
        if not s_list:
            return 0
        ph = ",".join("?" for _ in s_list)
        g_cur = conn.execute(
            f"""SELECT game_id, league_id, season, game_date, away_team_id, home_team_id,
                       is_postseason, box_record_games, box_is_playoff
                FROM games WHERE save_id = ? AND season IN ({ph})
                ORDER BY season ASC, game_date ASC, game_id ASC""",
            [save_id, *s_list],
        )
    else:
        g_cur = conn.execute(
            """SELECT game_id, league_id, season, game_date, away_team_id, home_team_id,
                      is_postseason, box_record_games, box_is_playoff
               FROM games WHERE save_id = ?
               ORDER BY season ASC, game_date ASC, game_id ASC""",
            (save_id,),
        )

    for g in g_cur:
        lid = g["league_id"]
        season = g["season"]
        abbr = league_abbrs.get(lid, "")
        info = sched_info.get((lid, season))
        sched = info["sched"] if info else (144 if "KBO" in abbr else 162)
        in_progress = bool(info["is_in_progress"]) if info else False
        ka = (lid, season, g["away_team_id"])
        kh = (lid, season, g["home_team_id"])
        box_is_po = g["box_is_playoff"]
        box_rec_g = g["box_record_games"]
        g_md = (g["game_date"] or "")[5:10]

        if box_is_po == 1:
            is_ps = 1
        elif (
            box_rec_g is not None
            and box_rec_g <= 7
            and (team_counts[ka] >= 60 or team_counts[kh] >= 60)
            and g_md >= "08-15"
        ):
            is_ps = 1
        elif in_progress:
            is_ps = 0
        else:
            is_ps = 1 if (team_counts[ka] >= sched or team_counts[kh] >= sched) else 0

        if not is_ps:
            team_counts[ka] += 1
            team_counts[kh] += 1
        else:
            ps_count += 1
        if (g["is_postseason"] or 0) != is_ps:
            updates.append((is_ps, save_id, g["game_id"]))
            if changed_seasons_out is not None:
                changed_seasons_out.add(int(season))

    if updates:
        conn.executemany(
            "UPDATE games SET is_postseason = ? WHERE save_id = ? AND game_id = ?",
            updates,
        )
    return ps_count


def _sync_team_subleagues(conn: sqlite3.Connection, save_id: int) -> Dict[int, str]:
    """
    Assigns subleague ('AL', 'NL', or 'KBO') to every tracked team.
    Standard MLB teams use known AL/NL sets; expansion MLB teams are inferred
    automatically from which subleague they play most often in regular season games.
    """
    league_abbrs = {
        r["league_id"]: (r["abbr"] or r["name"] or "").upper()
        for r in conn.execute("SELECT league_id, name, abbr FROM leagues WHERE save_id = ?", (save_id,))
    }
    sub_map: Dict[int, str] = {}
    unknown_mlb: List[int] = []
    for t in conn.execute("SELECT team_id, league_id, name, subleague FROM teams WHERE save_id = ?", (save_id,)):
        tid = t["team_id"]
        lid = t["league_id"]
        abbr = league_abbrs.get(lid, "")
        nm = (t["name"] or "").strip()
        if "KBO" in abbr:
            sub_map[tid] = "KBO"
        elif nm in MLB_AL_TEAMS:
            sub_map[tid] = "AL"
        elif nm in MLB_NL_TEAMS:
            sub_map[tid] = "NL"
        elif t["subleague"] in ("AL", "NL"):
            sub_map[tid] = t["subleague"]
        elif "MLB" in abbr or lid == 203:
            unknown_mlb.append(tid)

    # Infer expansion team subleague from regular-season opponent frequency
    if unknown_mlb:
        opp_votes: Dict[int, Dict[str, int]] = {tid: {"AL": 0, "NL": 0} for tid in unknown_mlb}
        for g in conn.execute(
            "SELECT away_team_id, home_team_id FROM games WHERE save_id = ? AND is_postseason = 0",
            (save_id,),
        ):
            a, h = g["away_team_id"], g["home_team_id"]
            if a in opp_votes and h in sub_map and sub_map[h] in ("AL", "NL"):
                opp_votes[a][sub_map[h]] += 1
            if h in opp_votes and a in sub_map and sub_map[a] in ("AL", "NL"):
                opp_votes[h][sub_map[a]] += 1
        for tid, votes in opp_votes.items():
            if votes["AL"] > votes["NL"]:
                sub_map[tid] = "AL"
            elif votes["NL"] > votes["AL"]:
                sub_map[tid] = "NL"

    if sub_map:
        conn.executemany(
            "UPDATE teams SET subleague = ? WHERE save_id = ? AND team_id = ?",
            [(sub, save_id, tid) for tid, sub in sub_map.items()],
        )
    return sub_map


def _get_completed_seasons(
    conn: sqlite3.Connection,
    save_id: int,
    save_path: Optional[Path] = None,
) -> Dict[Tuple[int, int], Tuple[str, int]]:
    """
    Determines which (league_id, season) pairs have finished their regular season.
    Returns {(league_id, season): (end_date, scheduled_games)}.
    Uses multiple signals:
      1) A newer season exists in `games` for that league
      2) Postseason games (`is_postseason = 1`) exist for that (league_id, season)
      3) Championship / Playoff / Season-end Award / Offseason events exist for that season
      4) All teams reached the dynamically inferred schedule length (`sched`) and the league
         is not actively playing past `default_sched` (with late-Sept date guard or CSV confirmation)
      5) `world.dat` in-game date has advanced 4+ days past the last regular-season game in late Sept/Oct
    """
    if save_path is None:
        srow = conn.execute("SELECT path FROM saves WHERE id = ?", (save_id,)).fetchone()
        if srow and srow["path"]:
            save_path = Path(srow["path"])

    league_abbrs = {
        r["league_id"]: (r["abbr"] or r["name"] or "").upper()
        for r in conn.execute("SELECT league_id, name, abbr FROM leagues WHERE save_id = ?", (save_id,))
    }
    sched_info = _infer_league_season_schedules(conn, save_id, save_path=save_path)
    world_info = read_save_world_info(save_path) if save_path else None
    world_date = (world_info or {}).get("world_date") or ""

    seasons_by_league: Dict[int, List[int]] = defaultdict(list)
    season_meta: Dict[Tuple[int, int], Tuple[str, int]] = {}
    for r in conn.execute(
        """SELECT league_id, season, MAX(game_date) AS max_dt
           FROM games WHERE save_id = ? AND is_postseason = 0 GROUP BY league_id, season""",
        (save_id,),
    ):
        seasons_by_league[r["league_id"]].append(r["season"])
        season_meta[(r["league_id"], r["season"])] = (r["max_dt"], 0)

    # Compute min & max regular-season team games per (league_id, season)
    team_g_max: Dict[Tuple[int, int], int] = defaultdict(int)
    team_g_min: Dict[Tuple[int, int], int] = {}
    for r in conn.execute(
        """SELECT league_id, season, team_id, COUNT(*) AS g FROM (
             SELECT league_id, season, away_team_id AS team_id FROM games WHERE save_id = ? AND is_postseason = 0
             UNION ALL
             SELECT league_id, season, home_team_id AS team_id FROM games WHERE save_id = ? AND is_postseason = 0
           ) GROUP BY league_id, season, team_id""",
        (save_id, save_id),
    ):
        k = (r["league_id"], r["season"])
        g_cnt = r["g"]
        if g_cnt > team_g_max[k]:
            team_g_max[k] = g_cnt
        if k not in team_g_min or g_cnt < team_g_min[k]:
            team_g_min[k] = g_cnt

    # Check postseason games, championship/playoff/award events, and offseason flags
    event_done: Set[Tuple[int, int]] = set()
    for r in conn.execute(
        "SELECT DISTINCT league_id, season FROM games WHERE save_id = ? AND is_postseason = 1",
        (save_id,),
    ):
        event_done.add((r["league_id"], r["season"]))
    for r in conn.execute(
        """SELECT league_id, season, event_type, event_date FROM league_events
           WHERE save_id = ? AND league_id IS NOT NULL AND season IS NOT NULL
             AND (
               (event_type = 'championship' AND (
                   title LIKE '%World Series%' OR title LIKE '%Korean Series%'
                   OR title LIKE '%Playoff%' OR title LIKE '%Wild Card%'
                   OR title LIKE '%Division Series%' OR title LIKE '%Championship Series%'
                   OR title LIKE '%월드시리즈%' OR title LIKE '%월드 시리즈%'
                   OR title LIKE '%한국시리즈%' OR title LIKE '%한국 시리즈%'
                   OR title LIKE '%플레이오프%' OR title LIKE '%와일드카드%'
                   OR title LIKE '%포스트시즌%' OR title LIKE '%우승%'
               ))
               OR (event_type = 'award' AND (
                   title LIKE '%MVP%' OR body LIKE '%Most Valuable Player%'
                   OR title LIKE '%Cy Young%' OR title LIKE '%사이영상%'
                   OR title LIKE '%최우수 선수%' OR title LIKE '%신인왕%'
                   OR title LIKE '%골든글러브%' OR title LIKE '%골든 글러브%'
               ))
             )""",
        (save_id,),
    ):
        dt = r["event_date"] or ""
        cutoff = f"{r['season']}-09-20" if r["event_type"] == "championship" else f"{r['season']}-10-01"
        if not dt or dt >= cutoff:
            event_done.add((r["league_id"], r["season"]))

    offseason_seasons: Set[int] = set()
    off_prefix = f"offseason_detected_{save_id}_"
    for r in conn.execute(
        "SELECT key, value FROM app_settings WHERE key LIKE ? AND value = '1'",
        (f"{off_prefix}%",),
    ):
        suf = r["key"][len(off_prefix):]
        if suf.isdigit():
            offseason_seasons.add(int(suf))

    completed: Dict[Tuple[int, int], Tuple[str, int]] = {}
    for (lid, season), (max_dt, _) in season_meta.items():
        abbr = league_abbrs.get(lid, "")
        info = sched_info.get((lid, season))
        sched = info["sched"] if info else (144 if "KBO" in abbr else 162)
        in_progress = bool(info["is_in_progress"]) if info else False
        csv_confirmed = bool(info["csv_confirmed"]) if info else False
        n_teams = int(info["n_teams"]) if info else 0

        max_g = team_g_max.get((lid, season), 0)
        min_g = team_g_min.get((lid, season), 0)
        has_newer = any(s > season for s in seasons_by_league[lid])

        reached_sched = (
            (not in_progress)
            and min_g >= sched
            and max_g >= sched
            and (csv_confirmed or n_teams < 4 or (max_dt or "") >= f"{season}-09-20")
        )
        world_advanced_past_end = (
            bool(world_date)
            and (not in_progress)
            and max_g >= 80
            and min_g >= max_g - 2
            and (max_dt or "") >= f"{season}-09-15"
            and _safe_iso_gap_days(world_date, max_dt) >= 4
        )

        is_done = (
            has_newer
            or (lid, season) in event_done
            or season in offseason_seasons
            or reached_sched
            or world_advanced_past_end
        )
        if is_done:
            eff_sched = max_g if (world_advanced_past_end and max_g > sched) else sched
            completed[(lid, season)] = (max_dt, eff_sched)
    return completed


def _evaluate_rate_and_team_milestones(
    conn: sqlite3.Connection,
    save_id: int,
    rules: List[dict],
    target_seasons: Optional[Set[int]] = None,
    include_team_wins: bool = False,
) -> List[tuple]:
    """
    Evaluates:
      1) Team season win milestones (e.g., 팀 시즌 90승/100승/110승)
      2) Season-end batting & pitching rate milestones (AVG/OBP/OPS, ERA/FIP) for completed seasons
         using official MLB qualification (PA >= 3.1 * G_team, IP >= 1.0 * G_team)
      3) Retired career rate milestones (Career PA >= 3,000, Career IP >= 1,000.0)
      4) Season-end League Titles & Triple Crowns
    When `target_seasons` is provided, restricts season-end rate & title evaluation to those seasons only
    and skips retired career rates (team wins are evaluated for `target_seasons` if `include_team_wins=True`).
    Returns list of tuples ready for `milestones_achieved`.
    """
    rows_out: List[tuple] = []

    # --- 1. Team Season Wins ---
    team_win_rules = (
        [r for r in rules if r["stat_type"] == "team" and r["scope"] == "season" and r["stat_key"] == "w"]
        if (target_seasons is None or include_team_wins) else []
    )
    if team_win_rules:
        team_wins: Dict[Tuple[int, int, int], int] = defaultdict(int)
        if target_seasons is not None:
            ts_list = sorted(int(s) for s in target_seasons)
            ph_ts = ",".join("?" for _ in ts_list)
            tw_cur = conn.execute(
                f"""SELECT game_id, league_id, season, game_date, away_team_id, home_team_id, away_score, home_score
                    FROM games WHERE save_id = ? AND is_postseason = 0 AND season IN ({ph_ts})
                    ORDER BY game_date ASC, game_id ASC""",
                [save_id, *ts_list],
            )
        else:
            tw_cur = conn.execute(
                """SELECT game_id, league_id, season, game_date, away_team_id, home_team_id, away_score, home_score
                   FROM games WHERE save_id = ? AND is_postseason = 0 ORDER BY game_date ASC, game_id ASC""",
                (save_id,),
            )
        for g in tw_cur:
            if g["away_score"] == g["home_score"]:
                continue
            win_tid = g["away_team_id"] if g["away_score"] > g["home_score"] else g["home_team_id"]
            opp_tid = g["home_team_id"] if win_tid == g["away_team_id"] else g["away_team_id"]
            key = (win_tid, g["league_id"], g["season"])
            before = team_wins[key]
            after = before + 1
            team_wins[key] = after
            for r in team_win_rules:
                if before < r["threshold"] <= after:
                    score_str = f"{g['away_score']}-{g['home_score']}" if win_tid == g["away_team_id"] else f"{g['home_score']}-{g['away_score']}"
                    rows_out.append((
                        save_id, r["id"], 0, win_tid, g["league_id"], g["season"], g["game_id"],
                        g["game_date"], before, after, opp_tid, None, None,
                        f"시즌 {after}승 달성 ({score_str})",
                    ))

    completed_seasons = _get_completed_seasons(conn, save_id)
    if target_seasons is not None:
        completed_seasons = {
            ls: info for ls, info in completed_seasons.items() if ls[1] in target_seasons
        }

    def _next_day(iso_dt: str) -> str:
        try:
            return (date.fromisoformat(iso_dt) + timedelta(days=1)).isoformat()
        except ValueError:
            return iso_dt

    # Preload final regular-season team per player & optional official Export season stats
    # When Export stats exist for a completed (league_id, season), they calibrate both
    # Season-End Rate Milestones and Season-End League Titles; otherwise box-score sums are used.
    bat_last_team: Dict[Tuple[int, int, int], int] = {}
    pit_last_team: Dict[Tuple[int, int, int], int] = {}
    bat_season_pool: Dict[Tuple[int, int], List[dict]] = defaultdict(list)
    pit_season_pool: Dict[Tuple[int, int], List[dict]] = defaultdict(list)
    bat_export_calibrated: Set[Tuple[int, int]] = set()
    pit_export_calibrated: Set[Tuple[int, int]] = set()

    if completed_seasons:
        target_season_list = sorted({s for (_, s) in completed_seasons.keys()})
        ts_ph = ",".join("?" for _ in target_season_list)

        if target_seasons is not None:
            bat_lt_sql = (
                f"""SELECT gb.player_id, gb.league_id, gb.season, gb.team_id
                    FROM game_batting gb
                    JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
                    WHERE gb.save_id = ? AND gb.season IN ({ts_ph})
                    ORDER BY gb.game_date ASC, gb.game_id ASC"""
            )
            bat_lt_params = [save_id, *target_season_list]
            pit_lt_sql = (
                f"""SELECT gp.player_id, gp.league_id, gp.season, gp.team_id
                    FROM game_pitching gp
                    JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
                    WHERE gp.save_id = ? AND gp.season IN ({ts_ph})
                    ORDER BY gp.game_date ASC, gp.game_id ASC"""
            )
            pit_lt_params = [save_id, *target_season_list]
            exp_bat_sql = (
                f"""SELECT player_id, league_id, season, team_id, pa, ab, r, h, doubles AS d2, triples AS d3,
                           hr, rbi, sb, bb, COALESCE(ibb, 0) AS ibb, hbp, sf
                    FROM export_season_batting WHERE save_id = ? AND season IN ({ts_ph})"""
            )
            exp_bat_params = [save_id, *target_season_list]
            exp_pit_sql = (
                f"""SELECT player_id, league_id, season, team_id, outs, er, hr, bb, hbp, k, w, l, sv, hld
                    FROM export_season_pitching WHERE save_id = ? AND season IN ({ts_ph})"""
            )
            exp_pit_params = [save_id, *target_season_list]
        else:
            bat_lt_sql = """SELECT gb.player_id, gb.league_id, gb.season, gb.team_id
                            FROM game_batting gb
                            JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
                            WHERE gb.save_id = ?
                            ORDER BY gb.game_date ASC, gb.game_id ASC"""
            bat_lt_params = [save_id]
            pit_lt_sql = """SELECT gp.player_id, gp.league_id, gp.season, gp.team_id
                            FROM game_pitching gp
                            JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
                            WHERE gp.save_id = ?
                            ORDER BY gp.game_date ASC, gp.game_id ASC"""
            pit_lt_params = [save_id]
            exp_bat_sql = """SELECT player_id, league_id, season, team_id, pa, ab, r, h, doubles AS d2, triples AS d3,
                                    hr, rbi, sb, bb, COALESCE(ibb, 0) AS ibb, hbp, sf
                             FROM export_season_batting WHERE save_id = ?"""
            exp_bat_params = [save_id]
            exp_pit_sql = """SELECT player_id, league_id, season, team_id, outs, er, hr, bb, hbp, k, w, l, sv, hld
                             FROM export_season_pitching WHERE save_id = ?"""
            exp_pit_params = [save_id]

        for r in conn.execute(bat_lt_sql, bat_lt_params):
            bat_last_team[(r["player_id"], r["league_id"], r["season"])] = r["team_id"]

        for r in conn.execute(pit_lt_sql, pit_lt_params):
            pit_last_team[(r["player_id"], r["league_id"], r["season"])] = r["team_id"]

        # 1) Load Export-calibrated regular-season stats first
        for row in conn.execute(exp_bat_sql, exp_bat_params):
            ls = (row["league_id"], row["season"])
            if ls not in completed_seasons:
                continue
            bat_export_calibrated.add(ls)
            tid = bat_last_team.get((row["player_id"], ls[0], ls[1])) or row["team_id"] or 0
            ab, h, bb, hbp, sf = row["ab"], row["h"], row["bb"], row["hbp"], row["sf"]
            pa = row["pa"] if (row["pa"] or 0) > 0 else (ab + bb + hbp + sf)
            bat_season_pool[ls].append({
                "player_id": row["player_id"], "league_id": ls[0], "season": ls[1], "team_id": tid,
                "pa": pa, "ab": ab, "r": row["r"], "h": h, "d2": row["d2"], "d3": row["d3"],
                "hr": row["hr"], "rbi": row["rbi"], "sb": row["sb"], "bb": bb, "ibb": row["ibb"], "hbp": hbp, "sf": sf,
            })

        for row in conn.execute(exp_pit_sql, exp_pit_params):
            ls = (row["league_id"], row["season"])
            if ls not in completed_seasons:
                continue
            pit_export_calibrated.add(ls)
            tid = pit_last_team.get((row["player_id"], ls[0], ls[1])) or row["team_id"] or 0
            pit_season_pool[ls].append({
                "player_id": row["player_id"], "league_id": ls[0], "season": ls[1], "team_id": tid,
                "outs": row["outs"] or 0, "er": row["er"], "hr": row["hr"], "bb": row["bb"],
                "hbp": row["hbp"], "k": row["k"], "w": row["w"], "l": row["l"], "sv": row["sv"], "hld": row["hld"],
            })

        # 2) Fallback to box-score sums ONLY for completed seasons without Export stats
        missing_bat_seasons = sorted({s for ls, (_, _) in completed_seasons.items() if ls not in bat_export_calibrated for s in (ls[1],)})
        if missing_bat_seasons:
            mb_ph = ",".join("?" for _ in missing_bat_seasons)
            for row in conn.execute(
                f"""SELECT gb.player_id, gb.league_id, gb.season, MAX(gb.team_id) AS team_id,
                           SUM(gb.ab) AS ab, SUM(gb.r) AS r, SUM(gb.h) AS h, SUM(gb.doubles) AS d2, SUM(gb.triples) AS d3,
                           SUM(gb.hr) AS hr, SUM(gb.rbi) AS rbi, SUM(gb.sb) AS sb,
                           SUM(gb.bb) AS bb, SUM(gb.hbp) AS hbp, SUM(gb.sf) AS sf
                    FROM game_batting gb
                    JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
                    WHERE gb.save_id = ? AND gb.season IN ({mb_ph})
                    GROUP BY gb.player_id, gb.league_id, gb.season""",
                [save_id, *missing_bat_seasons],
            ):
                ls = (row["league_id"], row["season"])
                if ls not in completed_seasons or ls in bat_export_calibrated:
                    continue
                tid = bat_last_team.get((row["player_id"], ls[0], ls[1])) or row["team_id"] or 0
                ab, h, bb, hbp, sf = row["ab"], row["h"], row["bb"], row["hbp"], row["sf"]
                pa = ab + bb + hbp + sf
                bat_season_pool[ls].append({
                    "player_id": row["player_id"], "league_id": ls[0], "season": ls[1], "team_id": tid,
                    "pa": pa, "ab": ab, "r": row["r"], "h": h, "d2": row["d2"], "d3": row["d3"],
                    "hr": row["hr"], "rbi": row["rbi"], "sb": row["sb"], "bb": bb, "hbp": hbp, "sf": sf,
                })

        missing_pit_seasons = sorted({s for ls, (_, _) in completed_seasons.items() if ls not in pit_export_calibrated for s in (ls[1],)})
        if missing_pit_seasons:
            mp_ph = ",".join("?" for _ in missing_pit_seasons)
            for row in conn.execute(
                f"""SELECT gp.player_id, gp.league_id, gp.season, MAX(gp.team_id) AS team_id,
                           SUM(gp.outs) AS outs, SUM(gp.er) AS er, SUM(gp.hr) AS hr,
                           SUM(gp.bb) AS bb, SUM(gp.hbp) AS hbp, SUM(gp.k) AS k,
                           SUM(gp.w) AS w, SUM(gp.l) AS l, SUM(gp.sv) AS sv, SUM(gp.hld) AS hld
                    FROM game_pitching gp
                    JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
                    WHERE gp.save_id = ? AND gp.season IN ({mp_ph})
                    GROUP BY gp.player_id, gp.league_id, gp.season""",
                [save_id, *missing_pit_seasons],
            ):
                ls = (row["league_id"], row["season"])
                if ls not in completed_seasons or ls in pit_export_calibrated:
                    continue
                tid = pit_last_team.get((row["player_id"], ls[0], ls[1])) or row["team_id"] or 0
                pit_season_pool[ls].append({
                    "player_id": row["player_id"], "league_id": ls[0], "season": ls[1], "team_id": tid,
                    "outs": row["outs"] or 0, "er": row["er"], "hr": row["hr"], "bb": row["bb"],
                    "hbp": row["hbp"], "k": row["k"], "w": row["w"], "l": row["l"], "sv": row["sv"], "hld": row["hld"],
                })

    # Load league-wide sabermetric contexts (dynamic cFIP, lgERA, lgwOBA, wOBA scale, lgR/PA)
    league_contexts = load_league_contexts(conn, save_id)
    bat_pf_cache: Dict[Tuple[int, int], Dict[int, float]] = {}
    pit_pf_cache: Dict[Tuple[int, int], Dict[int, float]] = {}

    def _get_bat_pfs(lid: int, season: int) -> Dict[int, float]:
        key = (lid, season)
        if key not in bat_pf_cache:
            bat_pf_cache[key] = get_player_season_park_factors(conn, save_id, lid, season, is_pitching=False)
        return bat_pf_cache[key]

    def _get_pit_pfs(lid: int, season: int) -> Dict[int, float]:
        key = (lid, season)
        if key not in pit_pf_cache:
            pit_pf_cache[key] = get_player_season_park_factors(conn, save_id, lid, season, is_pitching=True)
        return pit_pf_cache[key]

    # --- 2. Season-End Rate Stats (recorded day after last regular-season game) ---
    bat_season_rate = [r for r in rules if r["stat_type"] == "batting" and r["scope"] == "season" and r["stat_key"] in ("avg", "obp", "ops", "wrc_plus")]
    if bat_season_rate and completed_seasons:
        by_key: Dict[str, List[dict]] = defaultdict(list)
        for r in bat_season_rate:
            by_key[r["stat_key"]].append(r)
        for k in by_key:
            by_key[k].sort(key=lambda x: x["threshold"], reverse=True)

        for (lid, season), plist in bat_season_pool.items():
            end_dt, sched_g = completed_seasons[(lid, season)]
            eval_dt = _next_day(end_dt)
            min_pa = int(round(3.1 * sched_g))
            cal_tag = " · 공식보정" if (lid, season) in bat_export_calibrated else ""
            ctx = league_contexts.get((lid, season))
            pfs = _get_bat_pfs(lid, season)
            for row in plist:
                ab, h, bb, hbp, sf, pa = row["ab"], row["h"], row["bb"], row["hbp"], row["sf"], row["pa"]
                if ab <= 0 or pa < min_pa:
                    continue
                obp_den = ab + bb + hbp + sf
                avg_v = h / ab
                obp_v = (h + bb + hbp) / obp_den if obp_den > 0 else 0.0
                tb = h + row["d2"] + 2 * row["d3"] + 3 * row["hr"]
                ops_v = obp_v + (tb / ab)
                adv = calc_batting_advanced(row, ctx, park_pf=pfs.get(row["player_id"], 1.0))
                wrc_plus_v = int(round(adv["wrc_plus"])) if adv["wrc_plus"] is not None else 0

                metrics = {"avg": (int(round(avg_v * 1000)), f"타율 {avg_v:.3f}"),
                           "obp": (int(round(obp_v * 1000)), f"출루율 {obp_v:.3f}"),
                           "ops": (int(round(ops_v * 1000)), f"OPS {ops_v:.3f}"),
                           "wrc_plus": (wrc_plus_v, f"wRC+ {wrc_plus_v}")}
                for sk, grp_rules in by_key.items():
                    m_int, m_txt = metrics[sk]
                    for r in grp_rules:
                        if m_int >= r["threshold"]:
                            rows_out.append((
                                save_id, r["id"], row["player_id"], row["team_id"], lid,
                                season, 0, eval_dt, 0, m_int, None, None, None,
                                f"{m_txt} ({pa}타석 {h}안타 · 규정타석 {min_pa}+{cal_tag})",
                            ))
                            break

    pit_season_rate = [r for r in rules if r["stat_type"] == "pitching" and r["scope"] == "season" and r["stat_key"] in ("era", "fip", "era_minus", "fip_minus")]
    if pit_season_rate and completed_seasons:
        by_key = defaultdict(list)
        for r in pit_season_rate:
            by_key[r["stat_key"]].append(r)
        # Pitching ERA/FIP/ERA-/FIP-: LOWER is better -> sort ascending so strictest threshold matches first!
        for k in by_key:
            by_key[k].sort(key=lambda x: x["threshold"])

        for (lid, season), plist in pit_season_pool.items():
            end_dt, sched_g = completed_seasons[(lid, season)]
            eval_dt = _next_day(end_dt)
            min_outs = sched_g * 3
            cal_tag = " · 공식보정" if (lid, season) in pit_export_calibrated else ""
            ctx = league_contexts.get((lid, season))
            pfs = _get_pit_pfs(lid, season)
            for row in plist:
                outs = row["outs"] or 0
                if outs < min_outs:
                    continue
                ip = outs / 3.0
                era_v = (row["er"] * 9.0) / ip
                adv = calc_pitching_advanced(row, ctx, park_pf=pfs.get(row["player_id"], 1.0))
                fip_v = adv["fip"] if adv["fip"] is not None else (((13 * row["hr"] + 3 * (row["bb"] + row["hbp"]) - 2 * row["k"]) / ip) + FIP_CONSTANT)
                era_minus_v = int(round(adv["era_minus"])) if adv["era_minus"] is not None else 999
                fip_minus_v = int(round(adv["fip_minus"])) if adv["fip_minus"] is not None else 999
                ip_str = f"{outs // 3}.{outs % 3}"

                metrics = {"era": (int(round(era_v * 100)), f"ERA {era_v:.2f}"),
                           "fip": (int(round(fip_v * 100)), f"FIP {fip_v:.2f}"),
                           "era_minus": (era_minus_v, f"ERA- {era_minus_v}"),
                           "fip_minus": (fip_minus_v, f"FIP- {fip_minus_v}")}
                for sk, grp_rules in by_key.items():
                    m_int, m_txt = metrics[sk]
                    for r in grp_rules:
                        if m_int <= r["threshold"]:
                            rows_out.append((
                                save_id, r["id"], row["player_id"], row["team_id"], lid,
                                season, 0, eval_dt, 0, m_int, None, None, None,
                                f"{m_txt} ({ip_str}이닝 {row['er']}자책 · 규정이닝 {sched_g}+{cal_tag})",
                            ))
                            break

    # --- 3. Retired Career Rate Stats (MLB official: PA >= 3,000 / IP >= 1,000.0) ---
    bat_career_rate = (
        [r for r in rules if r["stat_type"] == "batting" and r["scope"] == "career" and r["stat_key"] in ("avg", "obp", "ops", "wrc_plus")]
        if target_seasons is None else []
    )
    if bat_career_rate:
        by_key = defaultdict(list)
        for r in bat_career_rate:
            by_key[r["stat_key"]].append(r)
        for k in by_key:
            by_key[k].sort(key=lambda x: x["threshold"], reverse=True)

        # Precompute PA-weighted career wRC+ for retired batters when wrc_plus rules are active
        retired_bat_wrc_plus: Dict[Tuple[int, int], int] = {}
        if "wrc_plus" in by_key:
            ret_bat_seasons: Dict[Tuple[int, int, int], dict] = {}
            for srow in conn.execute(
                """SELECT esb.player_id, esb.league_id, esb.season,
                          esb.pa, esb.ab, esb.h, esb.doubles AS d2, esb.triples AS d3,
                          esb.hr, esb.bb, COALESCE(esb.ibb, 0) AS ibb, esb.hbp, esb.sf
                   FROM export_season_batting esb
                   JOIN players p ON p.save_id = esb.save_id AND p.player_id = esb.player_id
                   WHERE esb.save_id = ? AND p.is_retired = 1""",
                (save_id,),
            ):
                ret_bat_seasons[(srow["player_id"], srow["league_id"], srow["season"])] = dict(srow)
            for srow in conn.execute(
                """SELECT gb.player_id, gb.league_id, gb.season,
                          SUM(gb.ab) AS ab, SUM(gb.h) AS h, SUM(gb.doubles) AS d2, SUM(gb.triples) AS d3,
                          SUM(gb.hr) AS hr, SUM(gb.bb) AS bb, SUM(gb.hbp) AS hbp, SUM(gb.sf) AS sf
                   FROM game_batting gb
                   JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
                   JOIN players p ON p.save_id = gb.save_id AND p.player_id = gb.player_id
                   WHERE gb.save_id = ? AND p.is_retired = 1
                   GROUP BY gb.player_id, gb.league_id, gb.season""",
                (save_id,),
            ):
                k3 = (srow["player_id"], srow["league_id"], srow["season"])
                if k3 not in ret_bat_seasons:
                    d = dict(srow)
                    d["pa"] = (d["ab"] or 0) + (d["bb"] or 0) + (d["hbp"] or 0) + (d["sf"] or 0)
                    d["ibb"] = 0
                    ret_bat_seasons[k3] = d

            w_acc: Dict[Tuple[int, int], List[float]] = defaultdict(lambda: [0.0, 0.0])
            for (pid, lid, season), sdict in ret_bat_seasons.items():
                spa = sdict.get("pa") or ((sdict.get("ab") or 0) + (sdict.get("bb") or 0) + (sdict.get("hbp") or 0) + (sdict.get("sf") or 0))
                if spa <= 0:
                    continue
                ctx = league_contexts.get((lid, season))
                pf = _get_bat_pfs(lid, season).get(pid, 1.0)
                adv = calc_batting_advanced(sdict, ctx, park_pf=pf)
                if adv["wrc_plus"] is not None:
                    w_acc[(pid, lid)][0] += adv["wrc_plus"] * spa
                    w_acc[(pid, lid)][1] += spa

            for cbrow in conn.execute(
                """SELECT cb.player_id, cb.league_id, cb.ab, cb.h, cb.doubles AS d2, cb.triples AS d3,
                          cb.hr, cb.bb, cb.hbp, cb.sf
                   FROM career_baseline_batting cb
                   JOIN players p ON p.save_id = cb.save_id AND p.player_id = cb.player_id
                   WHERE cb.save_id = ? AND p.is_retired = 1""",
                (save_id,),
            ):
                cb_pa = (cbrow["ab"] or 0) + (cbrow["bb"] or 0) + (cbrow["hbp"] or 0) + (cbrow["sf"] or 0)
                if cb_pa <= 0:
                    continue
                adv = calc_batting_advanced(dict(cbrow), None, park_pf=1.0)
                if adv["wrc_plus"] is not None:
                    w_acc[(cbrow["player_id"], cbrow["league_id"])][0] += adv["wrc_plus"] * cb_pa
                    w_acc[(cbrow["player_id"], cbrow["league_id"])][1] += cb_pa

            for k2, (w_sum, pa_sum) in w_acc.items():
                if pa_sum > 0:
                    retired_bat_wrc_plus[k2] = int(round(w_sum / pa_sum))

        for row in conn.execute(
            """SELECT p.player_id, p.league_id, p.current_team_id, COALESCE(p.retired_date, MAX(gb.game_date), '은퇴') AS rdate,
                      COALESCE(MAX(gb.season), 2026) AS rseason,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gb.ab ELSE 0 END), 0) + COALESCE(cb.ab, 0) AS ab,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gb.h ELSE 0 END), 0) + COALESCE(cb.h, 0) AS h,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gb.doubles ELSE 0 END), 0) + COALESCE(cb.doubles, 0) AS d2,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gb.triples ELSE 0 END), 0) + COALESCE(cb.triples, 0) AS d3,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gb.hr ELSE 0 END), 0) + COALESCE(cb.hr, 0) AS hr,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gb.bb ELSE 0 END), 0) + COALESCE(cb.bb, 0) AS bb,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gb.hbp ELSE 0 END), 0) + COALESCE(cb.hbp, 0) AS hbp,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gb.sf ELSE 0 END), 0) + COALESCE(cb.sf, 0) AS sf
               FROM players p
               LEFT JOIN game_batting gb ON gb.save_id = p.save_id AND gb.player_id = p.player_id AND gb.league_id = p.league_id
               LEFT JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id
               LEFT JOIN career_baseline_batting cb ON cb.save_id = p.save_id AND cb.player_id = p.player_id AND cb.league_id = p.league_id
               WHERE p.save_id = ? AND p.is_retired = 1
               GROUP BY p.player_id, p.league_id""",
            (save_id,),
        ):
            ab, h, bb, hbp, sf = row["ab"], row["h"], row["bb"], row["hbp"], row["sf"]
            pa = ab + bb + hbp + sf
            if ab <= 0 or pa < 3000:
                continue
            avg_v = h / ab
            obp_v = (h + bb + hbp) / pa
            tb = h + row["d2"] + 2 * row["d3"] + 3 * row["hr"]
            ops_v = obp_v + (tb / ab)
            metrics = {"avg": (int(round(avg_v * 1000)), f"통산 타율 {avg_v:.3f}"),
                       "obp": (int(round(obp_v * 1000)), f"통산 출루율 {obp_v:.3f}"),
                       "ops": (int(round(ops_v * 1000)), f"통산 OPS {ops_v:.3f}")}
            wrc_p = retired_bat_wrc_plus.get((row["player_id"], row["league_id"]))
            if wrc_p is not None:
                metrics["wrc_plus"] = (wrc_p, f"통산 wRC+ {wrc_p}")
            for sk, grp_rules in by_key.items():
                if sk not in metrics:
                    continue
                m_int, m_txt = metrics[sk]
                for r in grp_rules:
                    if m_int >= r["threshold"]:
                        rows_out.append((
                            save_id, r["id"], row["player_id"], row["current_team_id"], row["league_id"],
                            row["rseason"], 0, row["rdate"], 0, m_int, None, None, None,
                            f"{m_txt} (통산 {pa:,}타석 {h:,}안타 · 3,000타석+)",
                        ))
                        break

    pit_career_rate = (
        [r for r in rules if r["stat_type"] == "pitching" and r["scope"] == "career" and r["stat_key"] in ("era", "fip", "era_minus", "fip_minus")]
        if target_seasons is None else []
    )
    if pit_career_rate:
        by_key = defaultdict(list)
        for r in pit_career_rate:
            by_key[r["stat_key"]].append(r)
        for k in by_key:
            by_key[k].sort(key=lambda x: x["threshold"])

        # Precompute outs-weighted career ERA- / FIP- for retired pitchers when active
        retired_pit_minus: Dict[Tuple[int, int], Tuple[int, int]] = {}
        if "era_minus" in by_key or "fip_minus" in by_key:
            ret_pit_seasons: Dict[Tuple[int, int, int], dict] = {}
            for srow in conn.execute(
                """SELECT esp.player_id, esp.league_id, esp.season,
                          esp.outs, esp.er, esp.hr, esp.bb, esp.hbp, esp.k
                   FROM export_season_pitching esp
                   JOIN players p ON p.save_id = esp.save_id AND p.player_id = esp.player_id
                   WHERE esp.save_id = ? AND p.is_retired = 1""",
                (save_id,),
            ):
                ret_pit_seasons[(srow["player_id"], srow["league_id"], srow["season"])] = dict(srow)
            for srow in conn.execute(
                """SELECT gp.player_id, gp.league_id, gp.season,
                          SUM(gp.outs) AS outs, SUM(gp.er) AS er, SUM(gp.hr) AS hr,
                          SUM(gp.bb) AS bb, SUM(gp.hbp) AS hbp, SUM(gp.k) AS k
                   FROM game_pitching gp
                   JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
                   JOIN players p ON p.save_id = gp.save_id AND p.player_id = gp.player_id
                   WHERE gp.save_id = ? AND p.is_retired = 1
                   GROUP BY gp.player_id, gp.league_id, gp.season""",
                (save_id,),
            ):
                k3 = (srow["player_id"], srow["league_id"], srow["season"])
                if k3 not in ret_pit_seasons:
                    ret_pit_seasons[k3] = dict(srow)

            p_acc: Dict[Tuple[int, int], List[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
            for (pid, lid, season), sdict in ret_pit_seasons.items():
                souts = sdict.get("outs") or 0
                if souts <= 0:
                    continue
                ctx = league_contexts.get((lid, season))
                pf = _get_pit_pfs(lid, season).get(pid, 1.0)
                adv = calc_pitching_advanced(sdict, ctx, park_pf=pf)
                if adv["era_minus"] is not None and adv["fip_minus"] is not None:
                    p_acc[(pid, lid)][0] += adv["era_minus"] * souts
                    p_acc[(pid, lid)][1] += adv["fip_minus"] * souts
                    p_acc[(pid, lid)][2] += souts

            for cprow in conn.execute(
                """SELECT cp.player_id, cp.league_id, cp.outs, cp.er, cp.hr, cp.bb, 0 AS hbp, cp.k
                   FROM career_baseline_pitching cp
                   JOIN players p ON p.save_id = cp.save_id AND p.player_id = cp.player_id
                   WHERE cp.save_id = ? AND p.is_retired = 1""",
                (save_id,),
            ):
                cp_outs = cprow["outs"] or 0
                if cp_outs <= 0:
                    continue
                adv = calc_pitching_advanced(dict(cprow), None, park_pf=1.0)
                if adv["era_minus"] is not None and adv["fip_minus"] is not None:
                    p_acc[(cprow["player_id"], cprow["league_id"])][0] += adv["era_minus"] * cp_outs
                    p_acc[(cprow["player_id"], cprow["league_id"])][1] += adv["fip_minus"] * cp_outs
                    p_acc[(cprow["player_id"], cprow["league_id"])][2] += cp_outs

            for k2, (em_sum, fm_sum, outs_sum) in p_acc.items():
                if outs_sum > 0:
                    retired_pit_minus[k2] = (int(round(em_sum / outs_sum)), int(round(fm_sum / outs_sum)))

        for row in conn.execute(
            """SELECT p.player_id, p.league_id, p.current_team_id, COALESCE(p.retired_date, MAX(gp.game_date), '은퇴') AS rdate,
                      COALESCE(MAX(gp.season), 2026) AS rseason,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gp.outs ELSE 0 END), 0) + COALESCE(cp.outs, 0) AS outs,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gp.er ELSE 0 END), 0) + COALESCE(cp.er, 0) AS er,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gp.hr ELSE 0 END), 0) + COALESCE(cp.hr, 0) AS hr,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gp.bb ELSE 0 END), 0) + COALESCE(cp.bb, 0) AS bb,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gp.hbp ELSE 0 END), 0) AS hbp,
                      COALESCE(SUM(CASE WHEN g.is_postseason = 0 THEN gp.k ELSE 0 END), 0) + COALESCE(cp.k, 0) AS k
               FROM players p
               LEFT JOIN game_pitching gp ON gp.save_id = p.save_id AND gp.player_id = p.player_id AND gp.league_id = p.league_id
               LEFT JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id
               LEFT JOIN career_baseline_pitching cp ON cp.save_id = p.save_id AND cp.player_id = p.player_id AND cp.league_id = p.league_id
               WHERE p.save_id = ? AND p.is_retired = 1
               GROUP BY p.player_id, p.league_id""",
            (save_id,),
        ):
            outs = row["outs"] or 0
            if outs < 3000:  # 1,000.0 IP
                continue
            ip = outs / 3.0
            era_v = (row["er"] * 9.0) / ip
            fip_v = ((13 * row["hr"] + 3 * (row["bb"] + row["hbp"]) - 2 * row["k"]) / ip) + FIP_CONSTANT
            ip_str = f"{outs // 3}.{outs % 3}"
            metrics = {"era": (int(round(era_v * 100)), f"통산 ERA {era_v:.2f}"),
                       "fip": (int(round(fip_v * 100)), f"통산 FIP {fip_v:.2f}")}
            pm = retired_pit_minus.get((row["player_id"], row["league_id"]))
            if pm is not None:
                metrics["era_minus"] = (pm[0], f"통산 ERA- {pm[0]}")
                metrics["fip_minus"] = (pm[1], f"통산 FIP- {pm[1]}")
            for sk, grp_rules in by_key.items():
                if sk not in metrics:
                    continue
                m_int, m_txt = metrics[sk]
                for r in grp_rules:
                    if m_int <= r["threshold"]:
                        rows_out.append((
                            save_id, r["id"], row["player_id"], row["current_team_id"], row["league_id"],
                            row["rseason"], 0, row["rdate"], 0, m_int, None, None, None,
                            f"{m_txt} (통산 {ip_str}이닝 · 1,000이닝+)",
                        ))
                        break

    # --- 4. Season-End League Titles & Triple Crowns (AL / NL / KBO, day after last regular-season game) ---
    title_rules_by_key = {
        r["stat_key"]: r for r in rules if r["scope"] == "season" and r["stat_key"] in (TITLE_STAT_KEYS | {"triple_crown_batting", "triple_crown_pitching"})
    }
    if title_rules_by_key and completed_seasons:
        team_sub = {
            r["team_id"]: r["subleague"]
            for r in conn.execute("SELECT team_id, subleague FROM teams WHERE save_id = ?", (save_id,))
        }
        league_abbrs = {
            r["league_id"]: (r["abbr"] or r["name"] or "").upper()
            for r in conn.execute("SELECT league_id, name, abbr FROM leagues WHERE save_id = ?", (save_id,))
        }

        # Aggregate Batting per (league_id, season, subleague) from unified pool (Export-calibrated or Box-score)
        bat_groups: Dict[Tuple[int, int, str], List[dict]] = defaultdict(list)
        for (lid, season), plist in bat_season_pool.items():
            ctx = league_contexts.get((lid, season))
            pfs = _get_bat_pfs(lid, season)
            for row in plist:
                tid = row["team_id"]
                sub = team_sub.get(tid) or league_abbrs.get(lid, "")
                if not sub:
                    continue
                ab, h, bb, hbp, sf, pa = row["ab"], row["h"], row["bb"], row["hbp"], row["sf"], row["pa"]
                obp_den = ab + bb + hbp + sf
                avg_v = (h / ab) if ab > 0 else 0.0
                obp_v = ((h + bb + hbp) / obp_den) if obp_den > 0 else 0.0
                tb = h + row["d2"] + 2 * row["d3"] + 3 * row["hr"]
                ops_v = obp_v + ((tb / ab) if ab > 0 else 0.0)
                adv = calc_batting_advanced(row, ctx, park_pf=pfs.get(row["player_id"], 1.0))
                wrc_plus_v = adv["wrc_plus"] if adv["wrc_plus"] is not None else 0.0
                bat_groups[(lid, season, sub)].append({
                    "player_id": row["player_id"], "team_id": tid, "pa": pa, "ab": ab,
                    "r": row["r"], "h": h, "hr": row["hr"], "rbi": row["rbi"], "sb": row["sb"],
                    "avg": avg_v, "obp": obp_v, "ops": ops_v, "wrc_plus": wrc_plus_v,
                })

        for (lid, season, sub), plist in bat_groups.items():
            end_dt, sched_g = completed_seasons[(lid, season)]
            title_dt = _next_day(end_dt)
            min_pa = int(round(3.1 * sched_g))
            qual = [p for p in plist if p["ab"] > 0 and p["pa"] >= min_pa]
            cal_tag = " · 공식보정" if (lid, season) in bat_export_calibrated else ""

            bat_specs = [
                ("title_avg", qual, lambda p: round(p["avg"], 4), lambda p: (int(round(p["avg"] * 1000)), f"[{sub}] 타율 {p['avg']:.3f} ({p['pa']}타석 {p['h']}안타{cal_tag})")),
                ("title_hr", plist, lambda p: p["hr"], lambda p: (p["hr"], f"[{sub}] {p['hr']}홈런{cal_tag}")),
                ("title_rbi", plist, lambda p: p["rbi"], lambda p: (p["rbi"], f"[{sub}] {p['rbi']}타점{cal_tag}")),
                ("title_h", plist, lambda p: p["h"], lambda p: (p["h"], f"[{sub}] {p['h']}안타{cal_tag}")),
                ("title_r", plist, lambda p: p["r"], lambda p: (p["r"], f"[{sub}] {p['r']}득점{cal_tag}")),
                ("title_obp", qual, lambda p: round(p["obp"], 4), lambda p: (int(round(p["obp"] * 1000)), f"[{sub}] 출루율 {p['obp']:.3f} ({p['pa']}타석{cal_tag})")),
                ("title_sb", plist, lambda p: p["sb"], lambda p: (p["sb"], f"[{sub}] {p['sb']}도루{cal_tag}")),
                ("title_ops", qual, lambda p: round(p["ops"], 4), lambda p: (int(round(p["ops"] * 1000)), f"[{sub}] OPS {p['ops']:.3f} ({p['pa']}타석{cal_tag})")),
                ("title_wrc_plus", qual, lambda p: int(round(p["wrc_plus"])), lambda p: (int(round(p["wrc_plus"])), f"[{sub}] wRC+ {int(round(p['wrc_plus']))} ({p['pa']}타석{cal_tag})")),
            ]
            title_winners_bat: Dict[str, Set[int]] = defaultdict(set)
            for sk, pool, key_fn, fmt_fn in bat_specs:
                rule = title_rules_by_key.get(sk)
                if not pool:
                    continue
                best = max(key_fn(p) for p in pool)
                if best <= 0:
                    continue
                for w in pool:
                    if key_fn(w) == best:
                        title_winners_bat[sk].add(w["player_id"])
                        if rule:
                            val_i, ctx = fmt_fn(w)
                            rows_out.append((
                                save_id, rule["id"], w["player_id"], w["team_id"], lid,
                                season, 0, title_dt, 0, val_i, None, None, None, ctx,
                            ))
            # Batting Triple Crown (AVG + HR + RBI leader in same subleague/league)
            tc_bat_rule = title_rules_by_key.get("triple_crown_batting")
            if tc_bat_rule:
                tc_pids = title_winners_bat["title_avg"] & title_winners_bat["title_hr"] & title_winners_bat["title_rbi"]
                for p in plist:
                    if p["player_id"] in tc_pids:
                        ctx = f"[{sub}] 타율 {p['avg']:.3f} · {p['hr']}홈런 · {p['rbi']}타점 3관왕{cal_tag}"
                        rows_out.append((
                            save_id, tc_bat_rule["id"], p["player_id"], p["team_id"], lid,
                            season, 0, title_dt, 0, 1, None, None, None, ctx,
                        ))

        # Aggregate Pitching per (league_id, season, subleague) from unified pool (Export-calibrated or Box-score)
        pit_groups: Dict[Tuple[int, int, str], List[dict]] = defaultdict(list)
        for (lid, season), plist in pit_season_pool.items():
            ctx = league_contexts.get((lid, season))
            pfs = _get_pit_pfs(lid, season)
            for row in plist:
                tid = row["team_id"]
                sub = team_sub.get(tid) or league_abbrs.get(lid, "")
                if not sub:
                    continue
                outs = row["outs"] or 0
                ip = outs / 3.0 if outs > 0 else 0.0
                era_v = ((row["er"] * 9.0) / ip) if ip > 0 else 99.99
                adv = calc_pitching_advanced(row, ctx, park_pf=pfs.get(row["player_id"], 1.0)) if ip > 0 else {"fip": 99.99, "era_minus": 999, "fip_minus": 999}
                fip_v = adv["fip"] if adv["fip"] is not None else 99.99
                era_minus_v = int(round(adv["era_minus"])) if adv["era_minus"] is not None else 999
                fip_minus_v = int(round(adv["fip_minus"])) if adv["fip_minus"] is not None else 999
                dec = row["w"] + row["l"]
                wpct_v = (row["w"] / dec) if dec > 0 else 0.0
                pit_groups[(lid, season, sub)].append({
                    "player_id": row["player_id"], "team_id": tid, "outs": outs,
                    "ip_str": f"{outs // 3}.{outs % 3}", "er": row["er"],
                    "w": row["w"], "l": row["l"], "dec": dec, "sv": row["sv"],
                    "hld": row["hld"], "k": row["k"],
                    "era": era_v, "fip": fip_v, "era_minus": era_minus_v, "fip_minus": fip_minus_v, "wpct": wpct_v,
                })

        for (lid, season, sub), plist in pit_groups.items():
            end_dt, sched_g = completed_seasons[(lid, season)]
            title_dt = _next_day(end_dt)
            min_outs = sched_g * 3
            qual = [p for p in plist if p["outs"] >= min_outs]
            # Official MLB W-L% qual: >= 15 decisions (KBO: >= 10 wins)
            wpct_qual = [p for p in plist if (p["w"] >= 10 if sub == "KBO" else p["dec"] >= 15)]
            cal_tag = " · 공식보정" if (lid, season) in pit_export_calibrated else ""

            pit_specs = [
                ("title_era", qual, True, lambda p: round(p["era"], 3), lambda p: (int(round(p["era"] * 100)), f"[{sub}] ERA {p['era']:.2f} ({p['ip_str']}이닝 {p['er']}자책{cal_tag})")),
                ("title_fip", qual, True, lambda p: round(p["fip"], 3), lambda p: (int(round(p["fip"] * 100)), f"[{sub}] FIP {p['fip']:.2f} ({p['ip_str']}이닝{cal_tag})")),
                ("title_era_minus", qual, True, lambda p: p["era_minus"], lambda p: (p["era_minus"], f"[{sub}] ERA- {p['era_minus']} ({p['ip_str']}이닝{cal_tag})")),
                ("title_fip_minus", qual, True, lambda p: p["fip_minus"], lambda p: (p["fip_minus"], f"[{sub}] FIP- {p['fip_minus']} ({p['ip_str']}이닝{cal_tag})")),
                ("title_w", plist, False, lambda p: p["w"], lambda p: (p["w"], f"[{sub}] {p['w']}승 ({p['w']}승 {p['l']}패{cal_tag})")),
                ("title_sv", plist, False, lambda p: p["sv"], lambda p: (p["sv"], f"[{sub}] {p['sv']}세이브{cal_tag}")),
                ("title_hld", plist, False, lambda p: p["hld"], lambda p: (p["hld"], f"[{sub}] {p['hld']}홀드{cal_tag}")),
                ("title_k", plist, False, lambda p: p["k"], lambda p: (p["k"], f"[{sub}] {p['k']}탈삼진 ({p['ip_str']}이닝{cal_tag})")),
                ("title_ip", plist, False, lambda p: p["outs"], lambda p: (p["outs"] // 3, f"[{sub}] {p['ip_str']}이닝{cal_tag}")),
                ("title_wpct", wpct_qual, False, lambda p: round(p["wpct"], 4), lambda p: (int(round(p["wpct"] * 1000)), f"[{sub}] 승률 {p['wpct']:.3f} ({p['w']}승 {p['l']}패{cal_tag})")),
            ]
            title_winners_pit: Dict[str, Set[int]] = defaultdict(set)
            for sk, pool, lower_better, key_fn, fmt_fn in pit_specs:
                rule = title_rules_by_key.get(sk)
                if not pool:
                    continue
                best = min(key_fn(p) for p in pool) if lower_better else max(key_fn(p) for p in pool)
                if not lower_better and best <= 0:
                    continue
                for w in pool:
                    if key_fn(w) == best:
                        title_winners_pit[sk].add(w["player_id"])
                        if rule:
                            val_i, ctx = fmt_fn(w)
                            rows_out.append((
                                save_id, rule["id"], w["player_id"], w["team_id"], lid,
                                season, 0, title_dt, 0, val_i, None, None, None, ctx,
                            ))
            # Pitching Triple Crown (W + ERA + K leader in same subleague/league)
            tc_pit_rule = title_rules_by_key.get("triple_crown_pitching")
            if tc_pit_rule:
                tc_pids = title_winners_pit["title_w"] & title_winners_pit["title_era"] & title_winners_pit["title_k"]
                for p in plist:
                    if p["player_id"] in tc_pids:
                        ctx = f"[{sub}] {p['w']}승 · ERA {p['era']:.2f} · {p['k']}탈삼진 3관왕{cal_tag}"
                        rows_out.append((
                            save_id, tc_pit_rule["id"], p["player_id"], p["team_id"], lid,
                            season, 0, title_dt, 0, 1, None, None, None, ctx,
                        ))

    return rows_out


def backfill_export_war_and_ibb(save_id: int) -> Dict[str, Any]:
    """
    One-shot lightweight backfill for existing saves upgraded from older versions
    where `export_season_*` / `historical_seasons_*` / `career_baseline_*` rows exist
    but `war` (and `ibb`) were not yet populated.
    Reads existing `import_export/player_*_stats.txt` files directly and updates
    ONLY `war` and `ibb` columns + refreshes `league_season_context` (no heavy milestone recalc).
    """
    with get_conn() as conn:
        save_row = conn.execute("SELECT id, path FROM saves WHERE id = ?", (save_id,)).fetchone()
        if not save_row or not save_row["path"]:
            return {"status": "no_save"}
        save_path = Path(save_row["path"])

        has_any_export = (
            conn.execute("SELECT 1 FROM export_season_batting WHERE save_id = ? LIMIT 1", (save_id,)).fetchone() is not None
            or conn.execute("SELECT 1 FROM historical_seasons_batting WHERE save_id = ? LIMIT 1", (save_id,)).fetchone() is not None
            or conn.execute("SELECT 1 FROM export_season_pitching WHERE save_id = ? LIMIT 1", (save_id,)).fetchone() is not None
            or conn.execute("SELECT 1 FROM historical_seasons_pitching WHERE save_id = ? LIMIT 1", (save_id,)).fetchone() is not None
        )
        if not has_any_export:
            return {"status": "no_export_rows"}

        already_has_war = (
            conn.execute("SELECT 1 FROM export_season_batting WHERE save_id = ? AND war IS NOT NULL LIMIT 1", (save_id,)).fetchone() is not None
            or conn.execute("SELECT 1 FROM historical_seasons_batting WHERE save_id = ? AND war IS NOT NULL LIMIT 1", (save_id,)).fetchone() is not None
            or conn.execute("SELECT 1 FROM export_season_pitching WHERE save_id = ? AND war IS NOT NULL LIMIT 1", (save_id,)).fetchone() is not None
            or conn.execute("SELECT 1 FROM historical_seasons_pitching WHERE save_id = ? AND war IS NOT NULL LIMIT 1", (save_id,)).fetchone() is not None
        )
        if already_has_war:
            return {"status": "already_populated"}

        tracked_lids = {
            r[0]
            for r in conn.execute("SELECT league_id FROM leagues WHERE save_id = ? AND tracked = 1", (save_id,))
        }
        if not tracked_lids:
            tracked_lids = {
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT league_id FROM export_season_batting WHERE save_id = ? "
                    "UNION SELECT DISTINCT league_id FROM historical_seasons_batting WHERE save_id = ?",
                    (save_id, save_id),
                )
            }
        min_box_row = conn.execute(
            "SELECT MIN(season) FROM games WHERE save_id = ? AND is_postseason = 0",
            (save_id,),
        ).fetchone()
        min_box_season = int(min_box_row[0]) if (min_box_row and min_box_row[0]) else 9999

    exp_dir = save_path / "import_export"
    bat_file = exp_dir / "player_batting_stats.txt"
    pit_file = exp_dir / "player_pitching_stats.txt"
    if not bat_file.exists() and not pit_file.exists():
        return {"status": "no_export_files"}

    bat_base, bat_seasons, _ = parse_batting_export(bat_file, tracked_lids, min_box_season)
    pit_base, pit_seasons, _ = parse_pitching_export(pit_file, tracked_lids, min_box_season)

    with get_conn() as conn:
        if bat_seasons:
            conn.executemany(
                "UPDATE export_season_batting SET ibb = ?, war = ? WHERE save_id = ? AND player_id = ? AND league_id = ? AND season = ?",
                [
                    (d.get("ibb", 0), d.get("war"), save_id, pid, lid, yr)
                    for (pid, lid, yr), d in bat_seasons.items()
                    if yr >= min_box_season
                ],
            )
            conn.executemany(
                "UPDATE historical_seasons_batting SET ibb = ?, war = ? WHERE save_id = ? AND player_id = ? AND league_id = ? AND season = ?",
                [
                    (d.get("ibb", 0), d.get("war"), save_id, pid, lid, yr)
                    for (pid, lid, yr), d in bat_seasons.items()
                    if yr < min_box_season
                ],
            )
        if bat_base:
            conn.executemany(
                "UPDATE career_baseline_batting SET ibb = ?, war = ? WHERE save_id = ? AND player_id = ? AND league_id = ?",
                [
                    (d.get("ibb", 0), d.get("war"), save_id, pid, lid)
                    for (pid, lid), d in bat_base.items()
                ],
            )
        if pit_seasons:
            conn.executemany(
                "UPDATE export_season_pitching SET war = ? WHERE save_id = ? AND player_id = ? AND league_id = ? AND season = ?",
                [
                    (d.get("war"), save_id, pid, lid, yr)
                    for (pid, lid, yr), d in pit_seasons.items()
                    if yr >= min_box_season
                ],
            )
            conn.executemany(
                "UPDATE historical_seasons_pitching SET war = ? WHERE save_id = ? AND player_id = ? AND league_id = ? AND season = ?",
                [
                    (d.get("war"), save_id, pid, lid, yr)
                    for (pid, lid, yr), d in pit_seasons.items()
                    if yr < min_box_season
                ],
            )
        if pit_base:
            conn.executemany(
                "UPDATE career_baseline_pitching SET war = ? WHERE save_id = ? AND player_id = ? AND league_id = ?",
                [
                    (d.get("war"), save_id, pid, lid)
                    for (pid, lid), d in pit_base.items()
                ],
            )
        compute_and_store_league_contexts(conn, save_id)

    return {
        "status": "backfilled",
        "bat_seasons": len(bat_seasons),
        "pit_seasons": len(pit_seasons),
    }


def _sync_pbp_summaries(conn: sqlite3.Connection, save_id: int, save_path: Optional[Path]) -> int:
    """
    Incrementally parses `news/txt/leagues/log_<raw_gid>.txt` once per game and caches
    structured PBP feats & batter PA sequences in `game_pbp_summary`.
    """
    try:
        if not save_path or not (save_path / "news" / "txt" / "leagues").exists():
            return 0
    except OSError:
        return 0

    missing_games = conn.execute(
        """SELECT g.game_id, g.away_team_id, g.home_team_id, g.away_score, g.home_score
           FROM games g
           LEFT JOIN game_pbp_summary p ON p.save_id = g.save_id AND p.game_id = g.game_id
           WHERE g.save_id = ? AND p.game_id IS NULL""",
        (save_id,),
    ).fetchall()
    if not missing_games:
        return 0

    # Preload expected player_ids per missing game (chunked IN query instead of full table scan)
    missing_gids_list = sorted({r["game_id"] for r in missing_games})
    game_pids: Dict[int, Set[int]] = defaultdict(set)
    for i in range(0, len(missing_gids_list), 500):
        chunk = missing_gids_list[i : i + 500]
        ph = ",".join("?" for _ in chunk)
        for r in conn.execute(
            f"SELECT game_id, player_id FROM game_batting WHERE save_id = ? AND game_id IN ({ph})",
            [save_id, *chunk],
        ):
            game_pids[r["game_id"]].add(r["player_id"])

    to_insert: List[Tuple[int, int, str]] = []
    parsed_ok = 0
    for g in missing_games:
        gid = g["game_id"]
        summary = parse_game_log_summary(
            save_path, gid, g["away_team_id"], g["home_team_id"],
            g["away_score"], g["home_score"],
            expected_player_ids=game_pids.get(gid),
        )
        if summary is not None:
            parsed_ok += 1
            to_insert.append((save_id, gid, json.dumps(summary, ensure_ascii=False)))
        else:
            to_insert.append((save_id, gid, "{}"))

    if to_insert:
        conn.executemany(
            "INSERT OR IGNORE INTO game_pbp_summary (save_id, game_id, pbp_json) VALUES (?, ?, ?)",
            to_insert,
        )
    return parsed_ok


def _process_streaks(
    conn: sqlite3.Connection,
    save_id: int,
    rules: List[dict],
    game_opps: Dict[int, Tuple[int, int]],
    is_postseason: int,
    target_seasons: Optional[Set[int]] = None,
) -> List[tuple]:
    """
    Computes regular-season (`scope='streak'`) or postseason (`scope='ps_streak'`)
    consecutive-game, consecutive-AB, and consecutive-inning streak milestones.
    Records ONCE when a streak BREAKS, matching the highest enabled tier rule (threshold <= final_len):
      - Batting: streak_h, streak_hr, streak_r, streak_rbi, streak_ob, streak_sb, streak_g, consec_ab_h, consec_ab_hr
      - Pitching: consec_ab_k, streak_scoreless_ip, streak_nohit_ip, streak_perfect_ip,
                  streak_w (no L), streak_sv (no BS), streak_hld (no BS/L), streak_qs, streak_qs_plus
    When `target_seasons` is provided, scans from `min(target_seasons) - 1` (to preserve cross-season streaks)
    and emits only streaks broken in `target_seasons`.
    """
    target_scope = "ps_streak" if is_postseason else "streak"
    s_rules = [r for r in rules if r["scope"] == target_scope]
    if not s_rules:
        return []

    min_scan_season: Optional[int] = (min(target_seasons) - 1) if target_seasons else None
    season_clause_gb = " AND gb.season >= ?" if min_scan_season is not None else ""
    season_clause_gp = " AND gp.season >= ?" if min_scan_season is not None else ""
    season_clause_g = " AND g.season >= ?" if min_scan_season is not None else ""
    season_clause_plain = " AND season >= ?" if min_scan_season is not None else ""
    season_param = (min_scan_season,) if min_scan_season is not None else ()

    bat_rules_by_key: Dict[str, List[dict]] = defaultdict(list)
    pit_rules_by_key: Dict[str, List[dict]] = defaultdict(list)
    for r in s_rules:
        if r["stat_type"] == "batting":
            bat_rules_by_key[r["stat_key"]].append(r)
        elif r["stat_type"] == "pitching":
            pit_rules_by_key[r["stat_key"]].append(r)
    # Sort descending by threshold so first match is always the highest tier
    for k in bat_rules_by_key:
        bat_rules_by_key[k].sort(key=lambda x: x["threshold"], reverse=True)
    for k in pit_rules_by_key:
        pit_rules_by_key[k].sort(key=lambda x: x["threshold"], reverse=True)

    ps_tag = "PS " if is_postseason else ""
    out_rows: List[tuple] = []

    def _emit_broken(
        rules_desc: List[dict],
        final_len: int,
        meta: Optional[Tuple[int, int, int, int, int, str, int]],
        ko_unit: str,
    ) -> None:
        if not rules_desc or final_len <= 0 or meta is None:
            return
        pid, tid, lid, season, gid, gdate, opp_tid = meta
        if target_seasons is not None and season not in target_seasons:
            return
        for r in rules_desc:
            if final_len >= r["threshold"]:
                out_rows.append((
                    save_id, r["id"], pid, tid, lid, season, gid, gdate,
                    final_len - 1, final_len, opp_tid, None, None,
                    f"{ps_tag}{final_len}{ko_unit} (기록 종료)",
                ))
                break

    # ---- 1. Batting Game Streaks (h, hr, r, rbi, ob, sb) ----
    bat_game_keys = {"streak_h", "streak_hr", "streak_r", "streak_rbi", "streak_ob", "streak_sb"}
    if any(k in bat_rules_by_key for k in bat_game_keys):
        cur_streak: Dict[Tuple[int, int, str], int] = defaultdict(int)
        cur_meta: Dict[Tuple[int, int, str], Tuple[int, int, int, int, int, str, int]] = {}
        for row in conn.execute(
            f"""SELECT gb.game_id, gb.player_id, gb.team_id, gb.league_id, gb.season, gb.game_date,
                      gb.ab, gb.r, gb.h, gb.hr, gb.rbi, gb.bb, gb.hbp, gb.sf, gb.sb
               FROM game_batting gb
               JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = ?
               WHERE gb.save_id = ?{season_clause_gb}
               ORDER BY gb.game_date ASC, gb.game_id ASC""",
            (is_postseason, save_id, *season_param),
        ):
            pid, lid, season, tid, gid, gdate = (
                row["player_id"], row["league_id"], row["season"],
                row["team_id"], row["game_id"], row["game_date"],
            )
            away_tid, home_tid = game_opps.get(gid, (0, 0))
            opp_tid = home_tid if tid == away_tid else away_tid
            pa = (row["ab"] or 0) + (row["bb"] or 0) + (row["hbp"] or 0) + (row["sf"] or 0)
            meta = (pid, tid, lid, season, gid, gdate, opp_tid)

            checks = [
                ("streak_h", (row["h"] or 0) >= 1, pa > 0, "경기 연속 안타"),
                ("streak_hr", (row["hr"] or 0) >= 1, pa > 0, "경기 연속 홈런"),
                ("streak_r", (row["r"] or 0) >= 1, True, "경기 연속 득점"),
                ("streak_rbi", (row["rbi"] or 0) >= 1, pa > 0, "경기 연속 타점"),
                ("streak_ob", ((row["h"] or 0) + (row["bb"] or 0) + (row["hbp"] or 0)) >= 1, pa > 0, "경기 연속 출루"),
                ("streak_sb", (row["sb"] or 0) >= 1, True, "경기 연속 도루"),
            ]
            for sk, hit_cond, counts_as_game, ko_unit in checks:
                if sk not in bat_rules_by_key:
                    continue
                skey = (pid, lid, sk)
                if hit_cond:
                    cur_streak[skey] += 1
                    cur_meta[skey] = meta
                elif counts_as_game:
                    if cur_streak[skey] > 0:
                        _emit_broken(bat_rules_by_key[sk], cur_streak[skey], cur_meta.get(skey), ko_unit)
                        cur_streak[skey] = 0
                        cur_meta.pop(skey, None)

    # ---- 2. Batting Consecutive Games Played (streak_g, per team schedule) ----
    if "streak_g" in bat_rules_by_key:
        team_games: Dict[Tuple[int, int], List[Tuple[int, int, str, int]]] = defaultdict(list)
        for g in conn.execute(
            f"""SELECT game_id, league_id, season, game_date, away_team_id, home_team_id
               FROM games WHERE save_id = ? AND is_postseason = ?{season_clause_plain}
               ORDER BY game_date ASC, game_id ASC""",
            (save_id, is_postseason, *season_param),
        ):
            team_games[(g["league_id"], g["away_team_id"])].append((g["game_id"], g["season"], g["game_date"], g["home_team_id"]))
            team_games[(g["league_id"], g["home_team_id"])].append((g["game_id"], g["season"], g["game_date"], g["away_team_id"]))

        team_game_idx: Dict[Tuple[int, int, int], int] = {}
        team_last_idx: Dict[Tuple[int, int], int] = {}
        for (lid, tid), glist in team_games.items():
            for idx, (gid, _, _, _) in enumerate(glist):
                team_game_idx[(lid, tid, gid)] = idx
            if glist:
                team_last_idx[(lid, tid)] = len(glist) - 1

        # (pid, lid) -> (last_tid, last_idx, streak_len, last_meta)
        p_last_state: Dict[Tuple[int, int], Tuple[int, int, int, Tuple[int, int, int, int, int, str, int]]] = {}
        for row in conn.execute(
            f"""SELECT gb.game_id, gb.player_id, gb.team_id, gb.league_id, gb.season, gb.game_date
               FROM game_batting gb
               JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = ?
               WHERE gb.save_id = ?{season_clause_gb}
               ORDER BY gb.game_date ASC, gb.game_id ASC""",
            (is_postseason, save_id, *season_param),
        ):
            pid, lid, tid, gid, season, gdate = (
                row["player_id"], row["league_id"], row["team_id"],
                row["game_id"], row["season"], row["game_date"],
            )
            gidx = team_game_idx.get((lid, tid, gid))
            if gidx is None:
                continue
            away_tid, home_tid = game_opps.get(gid, (0, 0))
            opp_tid = home_tid if tid == away_tid else away_tid
            meta = (pid, tid, lid, season, gid, gdate, opp_tid)
            prev = p_last_state.get((pid, lid))
            if prev and prev[0] == tid and gidx == prev[1] + 1:
                after = prev[2] + 1
            else:
                if prev and prev[2] > 0:
                    _emit_broken(bat_rules_by_key["streak_g"], prev[2], prev[3], "경기 연속 출장")
                after = 1
            p_last_state[(pid, lid)] = (tid, gidx, after, meta)

        # If a player's team has already played a later game that the player missed, their streak broke!
        for (pid, lid), (last_tid, last_idx, slen, last_meta) in p_last_state.items():
            if slen > 0 and team_last_idx.get((lid, last_tid), last_idx) > last_idx:
                _emit_broken(bat_rules_by_key["streak_g"], slen, last_meta, "경기 연속 출장")

    # ---- 3. Consecutive AB Hits, HRs & Pitcher Consecutive Ks (from cached PBP) ----
    need_bat_pbp = ("consec_ab_h" in bat_rules_by_key or "consec_ab_hr" in bat_rules_by_key)
    need_pit_pbp = ("consec_ab_k" in pit_rules_by_key)
    if need_bat_pbp or need_pit_pbp:
        ab_h_streak: Dict[Tuple[int, int], int] = defaultdict(int)
        ab_h_meta: Dict[Tuple[int, int], Tuple[int, int, int, int, int, str, int]] = {}
        ab_hr_streak: Dict[Tuple[int, int], int] = defaultdict(int)
        ab_hr_meta: Dict[Tuple[int, int], Tuple[int, int, int, int, int, str, int]] = {}
        ab_k_streak: Dict[Tuple[int, int], int] = defaultdict(int)
        ab_k_meta: Dict[Tuple[int, int], Tuple[int, int, int, int, int, str, int]] = {}

        gb_team_map: Dict[Tuple[int, int], int] = {}
        if need_bat_pbp:
            gb_team_map = {
                (r["game_id"], r["player_id"]): r["team_id"]
                for r in conn.execute(
                    f"""SELECT gb.game_id, gb.player_id, gb.team_id
                       FROM game_batting gb
                       JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = ?
                       WHERE gb.save_id = ?{season_clause_gb}""",
                    (is_postseason, save_id, *season_param),
                )
            }
        gp_team_map: Dict[Tuple[int, int], int] = {}
        if need_pit_pbp:
            gp_team_map = {
                (r["game_id"], r["player_id"]): r["team_id"]
                for r in conn.execute(
                    f"""SELECT gp.game_id, gp.player_id, gp.team_id
                       FROM game_pitching gp
                       JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = ?
                       WHERE gp.save_id = ?{season_clause_gp}""",
                    (is_postseason, save_id, *season_param),
                )
            }

        for row in conn.execute(
            f"""SELECT g.game_id, g.league_id, g.season, g.game_date, p.pbp_json
               FROM game_pbp_summary p
               JOIN games g ON g.save_id = p.save_id AND g.game_id = p.game_id AND g.is_postseason = ?
               WHERE p.save_id = ? AND p.pbp_json != '{{}}'{season_clause_g}
               ORDER BY g.game_date ASC, g.game_id ASC""",
            (is_postseason, save_id, *season_param),
        ):
            try:
                pbp = json.loads(row["pbp_json"])
            except Exception:
                continue
            gid, lid, season, gdate = row["game_id"], row["league_id"], row["season"], row["game_date"]
            away_tid, home_tid = game_opps.get(gid, (0, 0))

            if need_bat_pbp:
                bpa = pbp.get("batter_pa") or {}
                for pid_str, seq_str in bpa.items():
                    pid = int(pid_str)
                    tid = gb_team_map.get((gid, pid), away_tid)
                    opp_tid = home_tid if tid == away_tid else away_tid
                    meta = (pid, tid, lid, season, gid, gdate, opp_tid)
                    for code in seq_str.split(","):
                        if code == "W" or not code:
                            continue  # Walks/HBP/Sac do not break consecutive-AB streaks
                        if code in ("H", "HR"):
                            ab_h_streak[(pid, lid)] += 1
                            ab_h_meta[(pid, lid)] = meta
                        else:
                            if ab_h_streak[(pid, lid)] > 0:
                                _emit_broken(bat_rules_by_key.get("consec_ab_h", []), ab_h_streak[(pid, lid)], ab_h_meta.get((pid, lid)), "연타석 안타")
                                ab_h_streak[(pid, lid)] = 0
                                ab_h_meta.pop((pid, lid), None)

                        if code == "HR":
                            ab_hr_streak[(pid, lid)] += 1
                            ab_hr_meta[(pid, lid)] = meta
                        else:
                            if ab_hr_streak[(pid, lid)] > 0:
                                _emit_broken(bat_rules_by_key.get("consec_ab_hr", []), ab_hr_streak[(pid, lid)], ab_hr_meta.get((pid, lid)), "연타석 홈런")
                                ab_hr_streak[(pid, lid)] = 0
                                ab_hr_meta.pop((pid, lid), None)

            if need_pit_pbp:
                ppa = pbp.get("pitcher_pa") or {}
                for pid_str, seq_str in ppa.items():
                    pid = int(pid_str)
                    tid = gp_team_map.get((gid, pid), away_tid)
                    opp_tid = home_tid if tid == away_tid else away_tid
                    meta = (pid, tid, lid, season, gid, gdate, opp_tid)
                    for code in seq_str.split(","):
                        if not code:
                            continue
                        if code == "K":
                            ab_k_streak[(pid, lid)] += 1
                            ab_k_meta[(pid, lid)] = meta
                        else:
                            if ab_k_streak[(pid, lid)] > 0:
                                _emit_broken(pit_rules_by_key.get("consec_ab_k", []), ab_k_streak[(pid, lid)], ab_k_meta.get((pid, lid)), "연타석 삼진")
                                ab_k_streak[(pid, lid)] = 0
                                ab_k_meta.pop((pid, lid), None)

    # ---- 4. Pitching Game & Inning Streaks (W, SV, HLD, QS, QS+, Scoreless/NoHit/Perfect IP) ----
    pit_game_keys = {
        "streak_w", "streak_sv", "streak_hld", "streak_qs", "streak_qs_plus",
        "streak_scoreless_ip", "streak_nohit_ip", "streak_perfect_ip",
    }
    if any(k in pit_rules_by_key for k in pit_game_keys):
        p_streak: Dict[Tuple[int, int, str], int] = defaultdict(int)
        p_meta: Dict[Tuple[int, int, str], Tuple[int, int, int, int, int, str, int]] = {}
        for row in conn.execute(
            f"""SELECT gp.game_id, gp.player_id, gp.team_id, gp.league_id, gp.season, gp.game_date,
                      gp.is_starter, gp.outs, gp.h, gp.r, gp.er, gp.bb, gp.hbp, gp.bf,
                      gp.decision, gp.w, gp.l, gp.sv, gp.hld
               FROM game_pitching gp
               JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = ?
               WHERE gp.save_id = ?{season_clause_gp}
               ORDER BY gp.game_date ASC, gp.game_id ASC""",
            (is_postseason, save_id, *season_param),
        ):
            pid, lid, season, tid, gid, gdate = (
                row["player_id"], row["league_id"], row["season"],
                row["team_id"], row["game_id"], row["game_date"],
            )
            away_tid, home_tid = game_opps.get(gid, (0, 0))
            opp_tid = home_tid if tid == away_tid else away_tid
            dec = (row["decision"] or "").upper()
            meta = (pid, tid, lid, season, gid, gdate, opp_tid)
            outs = row["outs"] or 0

            # Consecutive Scoreless Innings (stored in outs, emitted as full innings when run allowed)
            if "streak_scoreless_ip" in pit_rules_by_key:
                sk = (pid, lid, "streak_scoreless_ip")
                if (row["r"] or 0) == 0:
                    p_streak[sk] += outs
                    p_meta[sk] = meta
                else:
                    if p_streak[sk] > 0:
                        _emit_broken(pit_rules_by_key["streak_scoreless_ip"], p_streak[sk] // 3, p_meta.get(sk), "이닝 연속 무실점")
                        p_streak[sk] = 0
                        p_meta.pop(sk, None)

            # Consecutive No-Hit Innings (stored in outs, emitted as full innings when hit allowed)
            if "streak_nohit_ip" in pit_rules_by_key:
                sk = (pid, lid, "streak_nohit_ip")
                if (row["h"] or 0) == 0:
                    p_streak[sk] += outs
                    p_meta[sk] = meta
                else:
                    if p_streak[sk] > 0:
                        _emit_broken(pit_rules_by_key["streak_nohit_ip"], p_streak[sk] // 3, p_meta.get(sk), "이닝 연속 노히트")
                        p_streak[sk] = 0
                        p_meta.pop(sk, None)

            # Consecutive Perfect Innings (stored in outs, emitted as full innings when baserunner allowed)
            if "streak_perfect_ip" in pit_rules_by_key:
                sk = (pid, lid, "streak_perfect_ip")
                is_perf_app = (
                    (row["h"] or 0) == 0 and (row["bb"] or 0) == 0 and (row["hbp"] or 0) == 0
                    and (row["r"] or 0) == 0 and (row["bf"] or 0) == outs
                )
                if is_perf_app:
                    p_streak[sk] += outs
                    p_meta[sk] = meta
                else:
                    if p_streak[sk] > 0:
                        _emit_broken(pit_rules_by_key["streak_perfect_ip"], p_streak[sk] // 3, p_meta.get(sk), "이닝 연속 퍼펙트")
                        p_streak[sk] = 0
                        p_meta.pop(sk, None)

            # Consecutive Wins (only broken by a Loss; ND preserves streak)
            if "streak_w" in pit_rules_by_key:
                sk = (pid, lid, "streak_w")
                if (row["w"] or 0) > 0:
                    p_streak[sk] += 1
                    p_meta[sk] = meta
                elif (row["l"] or 0) > 0:
                    if p_streak[sk] > 0:
                        _emit_broken(pit_rules_by_key["streak_w"], p_streak[sk], p_meta.get(sk), "연승")
                        p_streak[sk] = 0
                        p_meta.pop(sk, None)

            # Consecutive Saves (only broken by Blown Save 'BS'; non-save appearances preserve streak)
            if "streak_sv" in pit_rules_by_key:
                sk = (pid, lid, "streak_sv")
                if (row["sv"] or 0) > 0:
                    p_streak[sk] += 1
                    p_meta[sk] = meta
                elif dec == "BS":
                    if p_streak[sk] > 0:
                        _emit_broken(pit_rules_by_key["streak_sv"], p_streak[sk], p_meta.get(sk), "연속 세이브")
                        p_streak[sk] = 0
                        p_meta.pop(sk, None)

            # Consecutive Holds (only broken by Blown Save 'BS' or Loss)
            if "streak_hld" in pit_rules_by_key:
                sk = (pid, lid, "streak_hld")
                if (row["hld"] or 0) > 0:
                    p_streak[sk] += 1
                    p_meta[sk] = meta
                elif dec == "BS" or (row["l"] or 0) > 0:
                    if p_streak[sk] > 0:
                        _emit_broken(pit_rules_by_key["streak_hld"], p_streak[sk], p_meta.get(sk), "연속 홀드")
                        p_streak[sk] = 0
                        p_meta.pop(sk, None)

            # Consecutive Quality Starts (QS: starter, >= 6.0 IP, <= 3 ER) & QS+ (>= 7.0 IP, <= 3 ER)
            if row["is_starter"]:
                er = row["er"] or 0
                if "streak_qs" in pit_rules_by_key:
                    sk = (pid, lid, "streak_qs")
                    if outs >= 18 and er <= 3:
                        p_streak[sk] += 1
                        p_meta[sk] = meta
                    else:
                        if p_streak[sk] > 0:
                            _emit_broken(pit_rules_by_key["streak_qs"], p_streak[sk], p_meta.get(sk), "경기 연속 QS")
                            p_streak[sk] = 0
                            p_meta.pop(sk, None)

                if "streak_qs_plus" in pit_rules_by_key:
                    sk = (pid, lid, "streak_qs_plus")
                    if outs >= 21 and er <= 3:
                        p_streak[sk] += 1
                        p_meta[sk] = meta
                    else:
                        if p_streak[sk] > 0:
                            _emit_broken(pit_rules_by_key["streak_qs_plus"], p_streak[sk], p_meta.get(sk), "경기 연속 QS+")
                            p_streak[sk] = 0
                            p_meta.pop(sk, None)

    return out_rows


def recalculate_milestones(
    save_id: int,
    incremental_seasons: Optional[Set[int]] = None,
    incremental_game_ids: Optional[Set[int]] = None,
) -> int:
    """
    Scans career_baseline + chronological game_batting / game_pitching / games to detect exact
    dates, games, and play-by-play opponent context where players/teams cross enabled milestone rules.
    Also evaluates season-end & retired rate stats and recalculates rule-driven single-game feats.
    When `incremental_seasons` covers the latest contiguous season(s) and materialized season
    summaries already exist, recomputes only those seasons incrementally for fast live sync.
    """
    with get_conn() as conn:
        save_row = conn.execute("SELECT path FROM saves WHERE id = ?", (save_id,)).fetchone()
        save_path = Path(save_row["path"]) if save_row else None

        rules = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM milestone_rules WHERE enabled = 1 AND scope IN ('career', 'season', 'ps_career', 'ps_season', 'streak', 'ps_streak')"
            )
        ]
        # Clean out achievements for disabled rules
        enabled_ids = [r["id"] for r in rules]
        if enabled_ids:
            ph = ",".join("?" for _ in enabled_ids)
            conn.execute(
                f"DELETE FROM milestones_achieved WHERE save_id = ? AND rule_id NOT IN ({ph})",
                [save_id] + enabled_ids,
            )
        else:
            conn.execute("DELETE FROM milestones_achieved WHERE save_id = ?", (save_id,))

        # Determine whether incremental mode is safe and applicable
        inc_seasons: Optional[List[int]] = None
        if incremental_seasons:
            cand_seasons = sorted({int(s) for s in incremental_seasons if s})
            if cand_seasons:
                is_contiguous = (cand_seasons[-1] - cand_seasons[0] + 1) == len(cand_seasons)
                db_max_s = conn.execute(
                    "SELECT MAX(season) FROM games WHERE save_id = ?", (save_id,)
                ).fetchone()[0]
                has_summaries = (
                    conn.execute(
                        "SELECT 1 FROM player_season_batting WHERE save_id = ? LIMIT 1", (save_id,)
                    ).fetchone() is not None
                    or conn.execute(
                        "SELECT 1 FROM player_season_pitching WHERE save_id = ? LIMIT 1", (save_id,)
                    ).fetchone() is not None
                )
                if is_contiguous and has_summaries and (db_max_s is None or cand_seasons[-1] >= int(db_max_s)):
                    inc_seasons = cand_seasons
        inc_seasons_set: Optional[Set[int]] = set(inc_seasons) if inc_seasons else None

        if inc_seasons:
            ph_inc = ",".join("?" for _ in inc_seasons)
            existing_ctx = {
                (r["rule_id"], r["player_id"], r["season"]): (
                    r["opponent_player_id"], r["opponent_player_name"], r["play_context"]
                )
                for r in conn.execute(
                    f"SELECT rule_id, player_id, season, opponent_player_id, opponent_player_name, play_context "
                    f"FROM milestones_achieved WHERE save_id = ? AND season IN ({ph_inc}) AND opponent_player_id IS NOT NULL",
                    [save_id, *inc_seasons],
                )
            }
            conn.execute(
                f"DELETE FROM milestones_achieved WHERE save_id = ? AND season IN ({ph_inc})",
                [save_id, *inc_seasons],
            )
        else:
            existing_ctx = {
                (r["rule_id"], r["player_id"], r["season"]): (
                    r["opponent_player_id"], r["opponent_player_name"], r["play_context"]
                )
                for r in conn.execute(
                    "SELECT rule_id, player_id, season, opponent_player_id, opponent_player_name, play_context "
                    "FROM milestones_achieved WHERE save_id = ? AND opponent_player_id IS NOT NULL",
                    (save_id,),
                )
            }
            # Clear before full recompute (preserves PBP context via existing_ctx; removes stale/purged games)
            conn.execute("DELETE FROM milestones_achieved WHERE save_id = ?", (save_id,))

        # Ensure postseason flags, team subleagues (AL/NL/KBO), and PBP summaries are up to date
        _mark_postseason_games(conn, save_id, seasons=inc_seasons_set, save_path=save_path)
        _sync_team_subleagues(conn, save_id)
        _sync_pbp_summaries(conn, save_id, save_path)

        if inc_seasons:
            min_opps_season = inc_seasons[0] - 1
            game_opps = {
                r["game_id"]: (r["away_team_id"], r["home_team_id"])
                for r in conn.execute(
                    "SELECT game_id, away_team_id, home_team_id FROM games WHERE save_id = ? AND season >= ?",
                    (save_id, min_opps_season),
                )
            }
        else:
            game_opps = {
                r["game_id"]: (r["away_team_id"], r["home_team_id"])
                for r in conn.execute("SELECT game_id, away_team_id, home_team_id FROM games WHERE save_id = ?", (save_id,))
            }

        bat_rules = [r for r in rules if r["stat_type"] == "batting" and r["scope"] in ("career", "season") and (r["stat_key"] not in NON_CUMULATIVE_KEYS or r["stat_key"] == "club_hr_sb")]
        pit_rules = [r for r in rules if r["stat_type"] == "pitching" and r["scope"] in ("career", "season") and r["stat_key"] not in NON_CUMULATIVE_KEYS]
        ps_bat_rules = [r for r in rules if r["stat_type"] == "batting" and r["scope"] in ("ps_career", "ps_season") and r["stat_key"] not in NON_CUMULATIVE_KEYS]
        ps_pit_rules = [r for r in rules if r["stat_type"] == "pitching" and r["scope"] in ("ps_career", "ps_season") and r["stat_key"] not in NON_CUMULATIVE_KEYS]

        has_bat_baseline = conn.execute(
            "SELECT COUNT(*) FROM career_baseline_batting WHERE save_id = ?", (save_id,)
        ).fetchone()[0] > 0
        has_pit_baseline = conn.execute(
            "SELECT COUNT(*) FROM career_baseline_pitching WHERE save_id = ?", (save_id,)
        ).fetchone()[0] > 0

        def _process_side(
            stat_type: str,
            side_rules: List[dict],
            baseline_table: str,
            game_table: str,
            stat_keys: List[str],
            has_baseline: bool,
        ) -> List[tuple]:
            if not side_rules:
                return []
            baselines: Dict[Tuple[int, int], Dict[str, int]] = defaultdict(lambda: defaultdict(int))
            base_cols = [c for c in stat_keys if c != "ip"]
            if "ip" in stat_keys and "outs" not in base_cols:
                base_cols.append("outs")
            cols_sql = ", ".join(base_cols)
            for row in conn.execute(
                f"SELECT player_id, league_id, {cols_sql} FROM {baseline_table} WHERE save_id = ?",
                (save_id,),
            ):
                b = baselines[(row["player_id"], row["league_id"])]
                for k in base_cols:
                    b[k] = row[k] or 0

            # In incremental mode, fold all completed prior seasons (< inc_seasons[0]) from
            # materialized player_season_* tables into baselines so we only scan inc_seasons rows.
            if inc_seasons:
                min_inc = inc_seasons[0]
                summary_tbl = "player_season_batting" if stat_type == "batting" else "player_season_pitching"
                sum_sql = ", ".join(f"SUM({c}) AS {c}" for c in base_cols)
                for row in conn.execute(
                    f"SELECT player_id, league_id, {sum_sql} FROM {summary_tbl} WHERE save_id = ? AND season < ? GROUP BY player_id, league_id",
                    (save_id, min_inc),
                ):
                    b = baselines[(row["player_id"], row["league_id"])]
                    for k in base_cols:
                        b[k] = b[k] + (row[k] or 0)

            career_totals: Dict[Tuple[int, int], Dict[str, int]] = defaultdict(lambda: defaultdict(int))
            career_start_w: Dict[Tuple[int, int], int] = defaultdict(int)
            for key, bdict in baselines.items():
                for k, v in bdict.items():
                    career_totals[key][k] = v
                if stat_type == "pitching" and bdict.get("gs", 0) > 0 and bdict.get("w", 0) > 0:
                    career_start_w[key] = bdict["w"]
            season_totals: Dict[Tuple[int, int, int], Dict[str, int]] = defaultdict(lambda: defaultdict(int))

            career_rules_by_key: Dict[str, List[dict]] = defaultdict(list)
            season_rules_by_key: Dict[str, List[dict]] = defaultdict(list)
            for r in side_rules:
                if r["scope"] == "career":
                    career_rules_by_key[r["stat_key"]].append(r)
                else:
                    season_rules_by_key[r["stat_key"]].append(r)

            achieved_rows: List[tuple] = []
            if stat_type == "batting":
                if inc_seasons:
                    ph_s = ",".join("?" for _ in inc_seasons)
                    cur = conn.execute(
                        f"""SELECT gb.game_id, gb.player_id, gb.team_id, gb.league_id, gb.season, gb.game_date,
                                   1 AS g, gb.ab, gb.r, gb.h, gb.doubles, gb.triples, gb.hr, gb.rbi, gb.bb, gb.sb
                            FROM game_batting gb
                            JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
                            WHERE gb.save_id = ? AND gb.season IN ({ph_s})
                            ORDER BY gb.game_date ASC, gb.game_id ASC""",
                        [save_id, *inc_seasons],
                    )
                else:
                    cur = conn.execute(
                        """SELECT gb.game_id, gb.player_id, gb.team_id, gb.league_id, gb.season, gb.game_date,
                                  1 AS g, gb.ab, gb.r, gb.h, gb.doubles, gb.triples, gb.hr, gb.rbi, gb.bb, gb.sb
                           FROM game_batting gb
                           JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
                           WHERE gb.save_id = ?
                           ORDER BY gb.game_date ASC, gb.game_id ASC""",
                        (save_id,),
                    )
            else:
                if inc_seasons:
                    ph_s = ",".join("?" for _ in inc_seasons)
                    cur = conn.execute(
                        f"""SELECT gp.game_id, gp.player_id, gp.team_id, gp.league_id, gp.season, gp.game_date,
                                   1 AS g, gp.is_starter AS gs, gp.outs, gp.h, gp.er, gp.bb, gp.k, gp.pitches, gp.w, gp.sv, gp.hld
                            FROM game_pitching gp
                            JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
                            WHERE gp.save_id = ? AND gp.season IN ({ph_s})
                            ORDER BY gp.game_date ASC, gp.game_id ASC""",
                        [save_id, *inc_seasons],
                    )
                else:
                    cur = conn.execute(
                        """SELECT gp.game_id, gp.player_id, gp.team_id, gp.league_id, gp.season, gp.game_date,
                                  1 AS g, gp.is_starter AS gs, gp.outs, gp.h, gp.er, gp.bb, gp.k, gp.pitches, gp.w, gp.sv, gp.hld
                           FROM game_pitching gp
                           JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
                           WHERE gp.save_id = ?
                           ORDER BY gp.game_date ASC, gp.game_id ASC""",
                        (save_id,),
                    )

            for row in cur:
                pid = row["player_id"]
                lid = row["league_id"]
                season = row["season"]
                tid = row["team_id"]
                gid = row["game_id"]
                gdate = row["game_date"]
                away_tid, home_tid = game_opps.get(gid, (0, 0))
                opp_tid = home_tid if tid == away_tid else away_tid

                ctot = career_totals[(pid, lid)]
                stot = season_totals[(pid, lid, season)]

                # Special debut win tracking: first starter win vs first relief win
                if stat_type == "pitching" and (row["w"] or 0) > 0:
                    w_before = ctot["w"]
                    sw_before = career_start_w[(pid, lid)]
                    if row["gs"] == 1:
                        if has_baseline and sw_before == 0:
                            for r in career_rules_by_key.get("first_start_w", ()):
                                achieved_rows.append((
                                    save_id, r["id"], pid, tid, lid, season, gid, gdate,
                                    0, 1, opp_tid, None, None, _format_pitcher_line(row),
                                ))
                        career_start_w[(pid, lid)] = sw_before + row["w"]
                    else:
                        if has_baseline and w_before == 0:
                            for r in career_rules_by_key.get("first_relief_w", ()):
                                achieved_rows.append((
                                    save_id, r["id"], pid, tid, lid, season, gid, gdate,
                                    0, 1, opp_tid, None, None, _format_pitcher_line(row),
                                ))

                # Track HR-SB combo clubs (20-20, 30-30, 40-40, 50-50) on exact crossing game
                hr_before_club = stot["hr"] if stat_type == "batting" else 0
                sb_before_club = stot["sb"] if stat_type == "batting" else 0

                for k in stat_keys:
                    # 'ip' uses outs internally (threshold in full innings -> * 3 outs)
                    src_col = "outs" if k == "ip" else k
                    delta = row[src_col] or 0
                    if delta <= 0:
                        continue
                    c_before = ctot[src_col]
                    c_after = c_before + delta
                    if k != "ip":
                        ctot[src_col] = c_after
                    elif "outs" not in stat_keys:
                        ctot["outs"] = c_after

                    for r in career_rules_by_key.get(k, ()):
                        # Debut first-record rules (threshold == 1) require career baseline
                        if r["threshold"] == 1:
                            if not has_baseline:
                                continue
                            # Do not track debut first hold if pitcher already has a career save
                            if stat_type == "pitching" and k == "hld" and ctot["sv"] > 0:
                                continue
                        target = r["threshold"] * 3 if k == "ip" else r["threshold"]
                        if c_before < target <= c_after:
                            val_b = c_before // 3 if k == "ip" else c_before
                            val_a = c_after // 3 if k == "ip" else c_after
                            opp_pid, opp_pname, pctx = _resolve_context(
                                existing_ctx, save_path, r["id"], pid, season, gid,
                                stat_type, k, r["threshold"] - val_b, row,
                            )
                            achieved_rows.append((
                                save_id, r["id"], pid, tid, lid, season, gid, gdate,
                                val_b, val_a, opp_tid, opp_pid, opp_pname, pctx,
                            ))

                    s_before = stot[src_col]
                    s_after = s_before + delta
                    if k != "ip":
                        stot[src_col] = s_after
                    elif "outs" not in stat_keys:
                        stot["outs"] = s_after

                    for r in season_rules_by_key.get(k, ()):
                        target = r["threshold"] * 3 if k == "ip" else r["threshold"]
                        if s_before < target <= s_after:
                            val_b = s_before // 3 if k == "ip" else s_before
                            val_a = s_after // 3 if k == "ip" else s_after
                            opp_pid, opp_pname, pctx = _resolve_context(
                                existing_ctx, save_path, r["id"], pid, season, gid,
                                stat_type, k, r["threshold"] - val_b, row,
                            )
                            achieved_rows.append((
                                save_id, r["id"], pid, tid, lid, season, gid, gdate,
                                val_b, val_a, opp_tid, opp_pid, opp_pname, pctx,
                            ))

                if stat_type == "batting" and "club_hr_sb" in season_rules_by_key:
                    min_before = min(hr_before_club, sb_before_club)
                    min_after = min(stot["hr"], stot["sb"])
                    if min_after > min_before:
                        for r in season_rules_by_key["club_hr_sb"]:
                            if min_before < r["threshold"] <= min_after:
                                achieved_rows.append((
                                    save_id, r["id"], pid, tid, lid, season, gid, gdate,
                                    min_before, min_after, opp_tid, None, None,
                                    f"시즌 {stot['hr']}홈런 · {stot['sb']}도루 달성",
                                ))
            return achieved_rows

        def _process_postseason_side(
            stat_type: str,
            side_rules: List[dict],
            stat_keys: List[str],
        ) -> List[tuple]:
            """Accumulates Postseason-only (games.is_postseason = 1) career & single-PS totals."""
            if not side_rules:
                return []
            ps_career_totals: Dict[Tuple[int, int], Dict[str, int]] = defaultdict(lambda: defaultdict(int))
            ps_start_w: Dict[Tuple[int, int], int] = defaultdict(int)
            ps_season_totals: Dict[Tuple[int, int, int], Dict[str, int]] = defaultdict(lambda: defaultdict(int))
            ps_career_rules: Dict[str, List[dict]] = defaultdict(list)
            ps_season_rules: Dict[str, List[dict]] = defaultdict(list)
            for r in side_rules:
                if r["scope"] == "ps_career":
                    ps_career_rules[r["stat_key"]].append(r)
                else:
                    ps_season_rules[r["stat_key"]].append(r)

            if stat_type == "batting":
                cur = conn.execute(
                    """SELECT gb.game_id, gb.player_id, gb.team_id, gb.league_id, gb.season, gb.game_date,
                              1 AS g, gb.ab, gb.r, gb.h, gb.doubles, gb.triples, gb.hr, gb.rbi, gb.bb, gb.sb
                       FROM game_batting gb
                       JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 1
                       WHERE gb.save_id = ?
                       ORDER BY gb.game_date ASC, gb.game_id ASC""",
                    (save_id,),
                )
            else:
                cur = conn.execute(
                    """SELECT gp.game_id, gp.player_id, gp.team_id, gp.league_id, gp.season, gp.game_date,
                              1 AS g, gp.is_starter AS gs, gp.outs, gp.h, gp.er, gp.bb, gp.k, gp.pitches, gp.w, gp.sv, gp.hld
                       FROM game_pitching gp
                       JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 1
                       WHERE gp.save_id = ?
                       ORDER BY gp.game_date ASC, gp.game_id ASC""",
                    (save_id,),
                )

            out_rows: List[tuple] = []
            for row in cur:
                pid = row["player_id"]
                lid = row["league_id"]
                season = row["season"]
                tid = row["team_id"]
                gid = row["game_id"]
                gdate = row["game_date"]
                away_tid, home_tid = game_opps.get(gid, (0, 0))
                opp_tid = home_tid if tid == away_tid else away_tid

                ctot = ps_career_totals[(pid, lid)]
                stot = ps_season_totals[(pid, lid, season)]

                # PS debut first starter win / first relief win
                if stat_type == "pitching" and (row["w"] or 0) > 0:
                    w_before = ctot["w"]
                    sw_before = ps_start_w[(pid, lid)]
                    if row["gs"] == 1:
                        if sw_before == 0:
                            for r in ps_career_rules.get("first_start_w", ()):
                                out_rows.append((
                                    save_id, r["id"], pid, tid, lid, season, gid, gdate,
                                    0, 1, opp_tid, None, None, _format_pitcher_line(row),
                                ))
                        ps_start_w[(pid, lid)] = sw_before + row["w"]
                    else:
                        if w_before == 0:
                            for r in ps_career_rules.get("first_relief_w", ()):
                                out_rows.append((
                                    save_id, r["id"], pid, tid, lid, season, gid, gdate,
                                    0, 1, opp_tid, None, None, _format_pitcher_line(row),
                                ))

                for k in stat_keys:
                    src_col = "outs" if k == "ip" else k
                    delta = row[src_col] or 0
                    if delta <= 0:
                        continue
                    c_before = ctot[src_col]
                    c_after = c_before + delta
                    if k != "ip":
                        ctot[src_col] = c_after
                    elif "outs" not in stat_keys:
                        ctot["outs"] = c_after

                    for r in ps_career_rules.get(k, ()):
                        target = r["threshold"] * 3 if k == "ip" else r["threshold"]
                        if c_before < target <= c_after:
                            val_b = c_before // 3 if k == "ip" else c_before
                            val_a = c_after // 3 if k == "ip" else c_after
                            opp_pid, opp_pname, pctx = _resolve_context(
                                existing_ctx, save_path, r["id"], pid, season, gid,
                                stat_type, k, r["threshold"] - val_b, row,
                            )
                            out_rows.append((
                                save_id, r["id"], pid, tid, lid, season, gid, gdate,
                                val_b, val_a, opp_tid, opp_pid, opp_pname, pctx,
                            ))

                    s_before = stot[src_col]
                    s_after = s_before + delta
                    if k != "ip":
                        stot[src_col] = s_after
                    elif "outs" not in stat_keys:
                        stot["outs"] = s_after

                    for r in ps_season_rules.get(k, ()):
                        target = r["threshold"] * 3 if k == "ip" else r["threshold"]
                        if s_before < target <= s_after:
                            val_b = s_before // 3 if k == "ip" else s_before
                            val_a = s_after // 3 if k == "ip" else s_after
                            opp_pid, opp_pname, pctx = _resolve_context(
                                existing_ctx, save_path, r["id"], pid, season, gid,
                                stat_type, k, r["threshold"] - val_b, row,
                            )
                            out_rows.append((
                                save_id, r["id"], pid, tid, lid, season, gid, gdate,
                                val_b, val_a, opp_tid, opp_pid, opp_pname, pctx,
                            ))
            return out_rows

        has_inc_ps_games = True
        if inc_seasons:
            ph_ps = ",".join("?" for _ in inc_seasons)
            has_inc_ps_games = (
                conn.execute(
                    f"SELECT 1 FROM games WHERE save_id = ? AND is_postseason = 1 AND season IN ({ph_ps}) LIMIT 1",
                    [save_id, *inc_seasons],
                ).fetchone() is not None
            )

        bat_achieved = _process_side(
            "batting", bat_rules, "career_baseline_batting", "game_batting",
            ["g", "h", "hr", "rbi", "r", "sb", "bb", "doubles", "triples"],
            has_bat_baseline,
        )
        pit_achieved = _process_side(
            "pitching", pit_rules, "career_baseline_pitching", "game_pitching",
            ["g", "gs", "w", "sv", "hld", "k", "ip"],
            has_pit_baseline,
        )
        if has_inc_ps_games:
            ps_bat_achieved = _process_postseason_side(
                "batting", ps_bat_rules,
                ["g", "h", "hr", "rbi", "r", "sb", "bb", "doubles", "triples"],
            )
            ps_pit_achieved = _process_postseason_side(
                "pitching", ps_pit_rules,
                ["g", "gs", "w", "sv", "hld", "k", "ip"],
            )
            if inc_seasons_set is not None:
                ps_bat_achieved = [r for r in ps_bat_achieved if r[5] in inc_seasons_set]
                ps_pit_achieved = [r for r in ps_pit_achieved if r[5] in inc_seasons_set]
        else:
            ps_bat_achieved = []
            ps_pit_achieved = []

        extra_achieved = _evaluate_rate_and_team_milestones(
            conn, save_id, rules,
            target_seasons=inc_seasons_set,
            include_team_wins=(inc_seasons_set is not None),
        )
        reg_streaks = _process_streaks(conn, save_id, rules, game_opps, is_postseason=0, target_seasons=inc_seasons_set)
        ps_streaks = (
            _process_streaks(conn, save_id, rules, game_opps, is_postseason=1, target_seasons=inc_seasons_set)
            if has_inc_ps_games else []
        )

        conn.executemany(
            """INSERT INTO milestones_achieved (
                 save_id, rule_id, player_id, team_id, league_id, season, game_id,
                 achieved_date, value_before, value_after, opponent_team_id,
                 opponent_player_id, opponent_player_name, play_context
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(save_id, rule_id, player_id, season) DO UPDATE SET
                 achieved_date = CASE WHEN excluded.value_after > milestones_achieved.value_after THEN excluded.achieved_date ELSE milestones_achieved.achieved_date END,
                 game_id = CASE WHEN excluded.value_after > milestones_achieved.value_after THEN excluded.game_id ELSE milestones_achieved.game_id END,
                 value_before = CASE WHEN excluded.value_after > milestones_achieved.value_after THEN excluded.value_before ELSE milestones_achieved.value_before END,
                 value_after = MAX(milestones_achieved.value_after, excluded.value_after),
                 opponent_player_id = COALESCE(excluded.opponent_player_id, milestones_achieved.opponent_player_id),
                 opponent_player_name = COALESCE(excluded.opponent_player_name, milestones_achieved.opponent_player_name),
                 play_context = CASE WHEN excluded.value_after > milestones_achieved.value_after THEN excluded.play_context ELSE COALESCE(excluded.play_context, milestones_achieved.play_context) END""",
            bat_achieved + pit_achieved + ps_bat_achieved + ps_pit_achieved + extra_achieved + reg_streaks + ps_streaks,
        )

        # Also recalculate rule-driven single-game feats (incrementally when game_ids provided)
        recalculate_game_feats(save_id, conn, game_ids=incremental_game_ids if inc_seasons else None)

        # Refresh materialized season summaries and active streaks cache
        refresh_player_season_summaries(conn, save_id, seasons=inc_seasons)
        refresh_active_streaks_cache(conn, save_id)

        total = conn.execute(
            "SELECT COUNT(*) FROM milestones_achieved WHERE save_id = ?", (save_id,)
        ).fetchone()[0]
        return total


def _resolve_context(
    existing_ctx: dict,
    save_path: Optional[Path],
    rule_id: int,
    player_id: int,
    season: int,
    game_id: int,
    stat_type: str,
    stat_key: str,
    nth_in_game: int,
    row,
) -> Tuple[Optional[int], Optional[str], Optional[str]]:
    cached = existing_ctx.get((rule_id, player_id, season))
    if cached and cached[2]:
        return cached

    opp_pid, opp_pname, ctx = (None, None, None)
    if save_path and stat_key in ("h", "hr", "rbi", "sb", "bb", "k"):
        opp_pid, opp_pname, ctx = extract_milestone_play_context(
            save_path, game_id, player_id, stat_type, stat_key, nth_in_game
        )
    if not ctx:
        if stat_type == "batting":
            ctx = _format_batter_line(row)
        else:
            ctx = _format_pitcher_line(row)
    return opp_pid, opp_pname, ctx


def recalculate_export_season_milestones(
    save_id: int,
    target_seasons: Set[int],
) -> int:
    """
    Fast incremental recalculation for Export-calibrated seasons ONLY.
    Export season stats (`export_season_batting`, `export_season_pitching`) only affect
    season-end rate milestones (AVG/OBP/OPS, ERA/FIP) and season-end league titles / triple crowns.
    Instead of rescanning all career games, streaks, and single-game feats, this recomputes
    only those season-end rate/title milestones for `target_seasons`.
    """
    with get_conn() as conn:
        if target_seasons:
            _sync_team_subleagues(conn, save_id)

            export_affected_keys = RATE_STAT_KEYS | TITLE_STAT_KEYS | {"triple_crown_batting", "triple_crown_pitching"}
            all_season_rate_title_rules = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM milestone_rules WHERE scope = 'season'"
                )
                if r["stat_key"] in export_affected_keys
            ]
            all_rule_ids = [r["id"] for r in all_season_rate_title_rules]
            enabled_rules = [r for r in all_season_rate_title_rules if r["enabled"] == 1]

            season_list = sorted({int(s) for s in target_seasons})
            if all_rule_ids and season_list:
                s_ph = ",".join("?" for _ in season_list)
                r_ph = ",".join("?" for _ in all_rule_ids)
                conn.execute(
                    f"DELETE FROM milestones_achieved WHERE save_id = ? AND season IN ({s_ph}) AND rule_id IN ({r_ph})",
                    [save_id, *season_list, *all_rule_ids],
                )

            if enabled_rules and season_list:
                new_rows = _evaluate_rate_and_team_milestones(
                    conn, save_id, enabled_rules, target_seasons=set(season_list)
                )
                if new_rows:
                    conn.executemany(
                        """INSERT INTO milestones_achieved (
                             save_id, rule_id, player_id, team_id, league_id, season, game_id,
                             achieved_date, value_before, value_after, opponent_team_id,
                             opponent_player_id, opponent_player_name, play_context
                           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT(save_id, rule_id, player_id, season) DO UPDATE SET
                             achieved_date = CASE WHEN excluded.value_after > milestones_achieved.value_after THEN excluded.achieved_date ELSE milestones_achieved.achieved_date END,
                             game_id = CASE WHEN excluded.value_after > milestones_achieved.value_after THEN excluded.game_id ELSE milestones_achieved.game_id END,
                             value_before = CASE WHEN excluded.value_after > milestones_achieved.value_after THEN excluded.value_before ELSE milestones_achieved.value_before END,
                             value_after = MAX(milestones_achieved.value_after, excluded.value_after),
                             opponent_player_id = COALESCE(excluded.opponent_player_id, milestones_achieved.opponent_player_id),
                             opponent_player_name = COALESCE(excluded.opponent_player_name, milestones_achieved.opponent_player_name),
                             play_context = CASE WHEN excluded.value_after > milestones_achieved.value_after THEN excluded.play_context ELSE COALESCE(excluded.play_context, milestones_achieved.play_context) END""",
                        new_rows,
                    )

        return conn.execute(
            "SELECT COUNT(*) FROM milestones_achieved WHERE save_id = ?", (save_id,)
        ).fetchone()[0]


def import_and_verify_exports(save_id: int, force_full: bool = False) -> Dict[str, Any]:
    """
    Optional: reads import_export/player_batting_stats.txt & player_pitching_stats.txt
    1. Imports historical career baselines (for seasons prior to tracked box scores)
    2. Upgrades player full names
    3. Calibrates completed regular-season stats and verifies against box scores

    Incremental mode (automatic after initial baseline import, unless `force_full=True`):
      - Skips all historical seasons (< inc_min_season) during text parsing
      - Preserves immutable `career_baseline_*` and `historical_seasons_*` tables
      - Replaces only `export_season_*` rows for `season >= inc_min_season`
      - Recomputes only season-end rate & title milestones for the updated seasons
    """
    t0 = time.perf_counter()
    with get_conn() as conn:
        save_row = conn.execute("SELECT * FROM saves WHERE id = ?", (save_id,)).fetchone()
        if not save_row:
            raise ValueError("Save not found")
        save_path = Path(save_row["path"])
        tracked_lids = {
            r["league_id"]
            for r in conn.execute("SELECT league_id FROM leagues WHERE save_id = ? AND tracked = 1", (save_id,))
        }
        min_season_row = conn.execute(
            "SELECT MIN(season) AS ms FROM games WHERE save_id = ?", (save_id,)
        ).fetchone()
        if min_season_row and min_season_row["ms"]:
            min_box_season = int(min_season_row["ms"])
        else:
            world_info = read_save_world_info(save_path)
            wd = world_info.get("world_date") if world_info else None
            if wd and len(wd) >= 4 and wd[:4].isdigit():
                min_box_season = int(wd[:4])
            else:
                min_box_season = 2026

        if not tracked_lids:
            tracked_lids = {203, 221}

        existing_bat_base_cnt = conn.execute(
            "SELECT COUNT(*) FROM career_baseline_batting WHERE save_id = ?", (save_id,)
        ).fetchone()[0]
        existing_pit_base_cnt = conn.execute(
            "SELECT COUNT(*) FROM career_baseline_pitching WHERE save_id = ?", (save_id,)
        ).fetchone()[0]
        has_baseline = (existing_bat_base_cnt > 0) or (existing_pit_base_cnt > 0)

        meta_key = f"export_baseline_meta_{save_id}"
        expected_meta = f"{min_box_season}:{','.join(str(x) for x in sorted(tracked_lids))}"
        meta_row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (meta_key,)).fetchone()
        stored_meta = meta_row["value"] if meta_row else None

        # Determine already-imported max season per tracked league (checking both settings & actual DB rows)
        db_max_exp_by_lid: Dict[int, int] = {}
        for r in conn.execute(
            "SELECT league_id, MAX(season) AS ms FROM export_season_batting WHERE save_id = ? GROUP BY league_id",
            (save_id,),
        ):
            if r["ms"]:
                db_max_exp_by_lid[int(r["league_id"])] = int(r["ms"])
        for r in conn.execute(
            "SELECT league_id, MAX(season) AS ms FROM export_season_pitching WHERE save_id = ? GROUP BY league_id",
            (save_id,),
        ):
            if r["ms"]:
                lid = int(r["league_id"])
                db_max_exp_by_lid[lid] = max(db_max_exp_by_lid.get(lid, 0), int(r["ms"]))

        prev_max_by_lid: Dict[int, int] = {}
        for lid in tracked_lids:
            srow = conn.execute(
                "SELECT value FROM app_settings WHERE key = ?", (f"export_max_season_{save_id}_{lid}",)
            ).fetchone()
            setting_max = int(srow["value"]) if (srow and str(srow["value"]).isdigit()) else 0
            db_max = db_max_exp_by_lid.get(lid, 0)
            if setting_max > 0 and db_max > 0:
                prev_max_by_lid[lid] = min(setting_max, db_max)
            elif db_max > 0:
                prev_max_by_lid[lid] = db_max

        has_war_populated = (
            conn.execute(
                "SELECT 1 FROM export_season_batting WHERE save_id = ? AND war IS NOT NULL LIMIT 1",
                (save_id,),
            ).fetchone()
            is not None
            or conn.execute(
                "SELECT 1 FROM historical_seasons_batting WHERE save_id = ? AND war IS NOT NULL LIMIT 1",
                (save_id,),
            ).fetchone()
            is not None
        )

    exp_dir = save_path / "import_export"
    bat_file = exp_dir / "player_batting_stats.txt"
    pit_file = exp_dir / "player_pitching_stats.txt"

    if not bat_file.exists() and not pit_file.exists():
        return {"status": "no_export_files", "message": "import_export 폴더에 스탯 파일이 없습니다."}

    can_incremental = (
        not force_full
        and has_baseline
        and has_war_populated
        and (stored_meta is None or stored_meta == expected_meta)
        and len(prev_max_by_lid) == len(tracked_lids)
        and min(prev_max_by_lid.values()) >= min_box_season
    )
    inc_min_season: Optional[int] = min(prev_max_by_lid.values()) if can_incremental else None

    bat_team_splits: Dict[Tuple[int, int, int, int], dict] = {}
    pit_team_splits: Dict[Tuple[int, int, int, int], dict] = {}
    bat_base, bat_seasons, bat_names = parse_batting_export(
        bat_file, tracked_lids, min_box_season, min_year=inc_min_season, collect_team_splits=bat_team_splits
    )
    pit_base, pit_seasons, pit_names = parse_pitching_export(
        pit_file, tracked_lids, min_box_season, min_year=inc_min_season, collect_team_splits=pit_team_splits
    )
    roster_names = parse_roster_names(exp_dir)

    all_names = {**roster_names, **bat_names, **pit_names}

    with get_conn() as conn:
        if inc_min_season is not None:
            # Incremental mode: preserve immutable baselines & historical seasons; replace only season >= inc_min_season
            conn.execute(
                "DELETE FROM export_season_batting WHERE save_id = ? AND season >= ?",
                (save_id, inc_min_season),
            )
            conn.execute(
                "DELETE FROM export_season_pitching WHERE save_id = ? AND season >= ?",
                (save_id, inc_min_season),
            )
            conn.executemany(
                """INSERT INTO export_season_batting
                   (save_id, player_id, league_id, season, team_id, g, pa, ab, r, h, doubles, triples, hr, rbi, bb, ibb, hbp, sf, k, sb, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, yr, d.get("team_id", 0), d["g"], d.get("pa", 0), d["ab"],
                        d["r"], d["h"], d["doubles"], d["triples"], d["hr"], d["rbi"],
                        d["bb"], d.get("ibb", 0), d.get("hbp", 0), d.get("sf", 0), d["k"], d["sb"], d.get("war"),
                    )
                    for (pid, lid, yr), d in bat_seasons.items()
                    if yr >= inc_min_season
                ],
            )
            conn.executemany(
                """INSERT INTO export_season_pitching
                   (save_id, player_id, league_id, season, team_id, g, gs, w, l, sv, hld, outs, h, r, er, bb, hbp, k, hr, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, yr, d.get("team_id", 0), d["g"], d["gs"], d["w"], d["l"],
                        d["sv"], d.get("hld", 0), d["outs"], d["h"], d.get("r", 0), d["er"],
                        d["bb"], d.get("hbp", 0), d["k"], d["hr"], d.get("war"),
                    )
                    for (pid, lid, yr), d in pit_seasons.items()
                    if yr >= inc_min_season
                ],
            )
            conn.execute(
                "DELETE FROM season_team_batting WHERE save_id = ? AND season >= ?",
                (save_id, inc_min_season),
            )
            conn.execute(
                "DELETE FROM season_team_pitching WHERE save_id = ? AND season >= ?",
                (save_id, inc_min_season),
            )
            conn.executemany(
                """INSERT OR REPLACE INTO season_team_batting
                   (save_id, player_id, league_id, season, team_id, stint_order,
                    g, ab, r, h, doubles, triples, hr, rbi, bb, ibb, hbp, sf, k, sb, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, yr, tid, d["stint_order"],
                        d["g"], d["ab"], d["r"], d["h"], d["doubles"], d["triples"], d["hr"],
                        d["rbi"], d["bb"], d.get("ibb", 0), d.get("hbp", 0), d.get("sf", 0),
                        d["k"], d["sb"], d.get("war"),
                    )
                    for (pid, lid, yr, tid), d in bat_team_splits.items()
                    if yr >= inc_min_season
                ],
            )
            conn.executemany(
                """INSERT OR REPLACE INTO season_team_pitching
                   (save_id, player_id, league_id, season, team_id, stint_order,
                    g, gs, w, l, sv, outs, h, r, er, bb, hbp, k, hr, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, yr, tid, d["stint_order"],
                        d["g"], d["gs"], d["w"], d["l"], d["sv"], d["outs"],
                        d["h"], d.get("r", 0), d["er"], d["bb"], d.get("hbp", 0),
                        d["k"], d["hr"], d.get("war"),
                    )
                    for (pid, lid, yr, tid), d in pit_team_splits.items()
                    if yr >= inc_min_season
                ],
            )
        else:
            # Full mode: clear and reload baselines, historical seasons & export season calibration tables
            conn.execute("DELETE FROM career_baseline_batting WHERE save_id = ?", (save_id,))
            conn.execute("DELETE FROM career_baseline_pitching WHERE save_id = ?", (save_id,))
            conn.execute("DELETE FROM historical_seasons_batting WHERE save_id = ?", (save_id,))
            conn.execute("DELETE FROM historical_seasons_pitching WHERE save_id = ?", (save_id,))
            conn.execute("DELETE FROM export_season_batting WHERE save_id = ?", (save_id,))
            conn.execute("DELETE FROM export_season_pitching WHERE save_id = ?", (save_id,))
            conn.execute("DELETE FROM season_team_batting WHERE save_id = ?", (save_id,))
            conn.execute("DELETE FROM season_team_pitching WHERE save_id = ?", (save_id,))

            conn.executemany(
                """INSERT OR REPLACE INTO season_team_batting
                   (save_id, player_id, league_id, season, team_id, stint_order,
                    g, ab, r, h, doubles, triples, hr, rbi, bb, ibb, hbp, sf, k, sb, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, yr, tid, d["stint_order"],
                        d["g"], d["ab"], d["r"], d["h"], d["doubles"], d["triples"], d["hr"],
                        d["rbi"], d["bb"], d.get("ibb", 0), d.get("hbp", 0), d.get("sf", 0),
                        d["k"], d["sb"], d.get("war"),
                    )
                    for (pid, lid, yr, tid), d in bat_team_splits.items()
                ],
            )
            conn.executemany(
                """INSERT OR REPLACE INTO season_team_pitching
                   (save_id, player_id, league_id, season, team_id, stint_order,
                    g, gs, w, l, sv, outs, h, r, er, bb, hbp, k, hr, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, yr, tid, d["stint_order"],
                        d["g"], d["gs"], d["w"], d["l"], d["sv"], d["outs"],
                        d["h"], d.get("r", 0), d["er"], d["bb"], d.get("hbp", 0),
                        d["k"], d["hr"], d.get("war"),
                    )
                    for (pid, lid, yr, tid), d in pit_team_splits.items()
                ],
            )

            conn.executemany(
                """INSERT INTO career_baseline_batting
                   (save_id, player_id, league_id, max_season, g, ab, r, h, doubles, triples, hr, rbi, bb, ibb, hbp, sf, k, sb, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, d["max_season"], d["g"], d["ab"], d["r"], d["h"],
                        d["doubles"], d["triples"], d["hr"], d["rbi"], d["bb"], d.get("ibb", 0), d.get("hbp", 0), d.get("sf", 0),
                        d["k"], d["sb"], d.get("war"),
                    )
                    for (pid, lid), d in bat_base.items()
                ],
            )
            conn.executemany(
                """INSERT INTO career_baseline_pitching
                   (save_id, player_id, league_id, max_season, g, gs, w, l, sv, hld, outs, h, r, er, bb, k, hr, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, d["max_season"], d["g"], d["gs"], d["w"], d["l"],
                        d["sv"], d.get("hld", 0), d["outs"], d["h"], d.get("r", 0), d["er"], d["bb"], d["k"], d["hr"], d.get("war"),
                    )
                    for (pid, lid), d in pit_base.items()
                ],
            )
            conn.executemany(
                """INSERT INTO historical_seasons_batting
                   (save_id, player_id, league_id, season, g, ab, r, h, doubles, triples, hr, rbi, bb, ibb, hbp, sf, k, sb, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, yr, d["g"], d["ab"], d["r"], d["h"],
                        d["doubles"], d["triples"], d["hr"], d["rbi"], d["bb"], d.get("ibb", 0), d.get("hbp", 0), d.get("sf", 0),
                        d["k"], d["sb"], d.get("war"),
                    )
                    for (pid, lid, yr), d in bat_seasons.items()
                    if yr < min_box_season
                ],
            )
            conn.executemany(
                """INSERT INTO historical_seasons_pitching
                   (save_id, player_id, league_id, season, g, gs, w, l, sv, outs, h, r, er, bb, k, hr, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, yr, d["g"], d["gs"], d["w"], d["l"],
                        d["sv"], d["outs"], d["h"], d.get("r", 0), d["er"], d["bb"], d["k"], d["hr"], d.get("war"),
                    )
                    for (pid, lid, yr), d in pit_seasons.items()
                    if yr < min_box_season
                ],
            )
            conn.executemany(
                """INSERT INTO export_season_batting
                   (save_id, player_id, league_id, season, team_id, g, pa, ab, r, h, doubles, triples, hr, rbi, bb, ibb, hbp, sf, k, sb, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, yr, d.get("team_id", 0), d["g"], d.get("pa", 0), d["ab"],
                        d["r"], d["h"], d["doubles"], d["triples"], d["hr"], d["rbi"],
                        d["bb"], d.get("ibb", 0), d.get("hbp", 0), d.get("sf", 0), d["k"], d["sb"], d.get("war"),
                    )
                    for (pid, lid, yr), d in bat_seasons.items()
                    if yr >= min_box_season
                ],
            )
            conn.executemany(
                """INSERT INTO export_season_pitching
                   (save_id, player_id, league_id, season, team_id, g, gs, w, l, sv, hld, outs, h, r, er, bb, hbp, k, hr, war)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, pid, lid, yr, d.get("team_id", 0), d["g"], d["gs"], d["w"], d["l"],
                        d["sv"], d.get("hld", 0), d["outs"], d["h"], d.get("r", 0), d["er"],
                        d["bb"], d.get("hbp", 0), d["k"], d["hr"], d.get("war"),
                    )
                    for (pid, lid, yr), d in pit_seasons.items()
                    if yr >= min_box_season
                ],
            )

        # Refresh league sabermetric contexts with newly imported export/historical stats
        compute_and_store_league_contexts(conn, save_id)

        # Upgrade full names on tracked players (only update rows whose name actually changed)
        tracked_player_names = {
            r[0]: r[1]
            for r in conn.execute("SELECT player_id, name FROM players WHERE save_id = ?", (save_id,))
        }
        name_updates = [
            (all_names[pid], save_id, pid)
            for pid, cur_name in tracked_player_names.items()
            if pid in all_names
            and all_names[pid] != cur_name
            and not _should_keep_existing_en_name(cur_name, all_names[pid])
        ]
        if name_updates:
            conn.executemany(
                "UPDATE players SET name = ? WHERE save_id = ? AND player_id = ?",
                name_updates,
            )

        # Verification: compare regular-season box-score totals vs export totals
        # Use materialized `player_season_batting` when available (milliseconds vs full game_batting scan)
        verify_min_season = inc_min_season if inc_min_season is not None else min_box_season
        box_bat = conn.execute(
            """SELECT player_id, league_id, season, h, hr, rbi
               FROM player_season_batting
               WHERE save_id = ? AND season >= ?""",
            (save_id, verify_min_season),
        ).fetchall()
        if not box_bat:
            box_bat = conn.execute(
                """SELECT gb.player_id, gb.league_id, gb.season, SUM(gb.h) AS h, SUM(gb.hr) AS hr, SUM(gb.rbi) AS rbi
                   FROM game_batting gb
                   JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
                   WHERE gb.save_id = ? AND gb.season >= ?
                   GROUP BY gb.player_id, gb.league_id, gb.season""",
                (save_id, verify_min_season),
            ).fetchall()

        matched = 0
        diff_samples = []
        for r in box_bat:
            key = (r["player_id"], r["league_id"], r["season"])
            exp = bat_seasons.get(key)
            if not exp:
                continue
            if exp["h"] == r["h"] and exp["hr"] == r["hr"]:
                matched += 1
            elif len(diff_samples) < 15:
                diff_samples.append({
                    "player_id": r["player_id"],
                    "name": all_names.get(r["player_id"], str(r["player_id"])),
                    "season": r["season"],
                    "box_h": r["h"], "export_h": exp["h"],
                    "box_hr": r["hr"], "export_hr": exp["hr"],
                })

        now_iso = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            "UPDATE saves SET last_export_verified_at = ? WHERE id = ?", (now_iso, save_id)
        )
        # Record highest season present in the exported stats per league (for season-end verification reminders)
        max_exp_by_lid: Dict[int, int] = dict(prev_max_by_lid) if inc_min_season is not None else {}
        for (_, lid, yr) in bat_seasons.keys():
            if yr > max_exp_by_lid.get(lid, 0):
                max_exp_by_lid[lid] = yr
        for (_, lid, yr) in pit_seasons.keys():
            if yr > max_exp_by_lid.get(lid, 0):
                max_exp_by_lid[lid] = yr
        for lid, max_yr in max_exp_by_lid.items():
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (f"export_max_season_{save_id}_{lid}", str(max_yr)),
            )
        conn.execute(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (meta_key, expected_meta),
        )
        reconcile_player_teams(conn, save_id)
        sync_localization_from_db(conn)

    updated_seasons = sorted(
        {yr for (_, _, yr) in bat_seasons.keys() if yr >= (inc_min_season or min_box_season)}
        | {yr for (_, _, yr) in pit_seasons.keys() if yr >= (inc_min_season or min_box_season)}
    )

    if inc_min_season is not None:
        milestones_total = recalculate_export_season_milestones(save_id, set(updated_seasons))
        out_bat_base = existing_bat_base_cnt
        out_pit_base = existing_pit_base_cnt
        mode = "incremental"
    else:
        milestones_total = recalculate_milestones(save_id)
        out_bat_base = len(bat_base)
        out_pit_base = len(pit_base)
        mode = "full"

    elapsed_sec = round(time.perf_counter() - t0, 2)
    return {
        "status": "ok",
        "mode": mode,
        "updated_seasons": updated_seasons,
        "elapsed_sec": elapsed_sec,
        "baseline_batters": out_bat_base,
        "baseline_pitchers": out_pit_base,
        "verified_exact_matches": matched,
        "diff_samples": diff_samples,
        "milestones_total": milestones_total,
        "max_seasons_by_league": {str(k): v for k, v in max_exp_by_lid.items()},
        "verified_at": now_iso,
    }


_BAT_STREAK_SPECS = [
    ("streak_h", 5, [15, 20, 25, 30, 40], "경기 연속 안타", "common"),
    ("streak_ob", 10, [20, 30, 40, 50], "경기 연속 출루", "common"),
    ("streak_hr", 2, [4, 5, 6, 7, 8], "경기 연속 홈런", "rare"),
    ("streak_rbi", 4, [7, 10, 12], "경기 연속 타점", "common"),
    ("streak_sb", 3, [5, 7, 10], "경기 연속 도루", "common"),
]
_PIT_STREAK_SPECS = [
    ("streak_w", 4, [8, 10, 12, 15], "연승", "rare"),
    ("streak_sv", 6, [15, 20, 25, 30, 40], "연속 세이브", "common"),
    ("streak_hld", 5, [10, 15, 20], "연속 홀드", "common"),
    ("streak_qs", 4, [8, 10, 12, 15], "경기 연속 QS", "common"),
    ("streak_qs_plus", 3, [5, 7, 10], "경기 연속 QS+", "rare"),
]
_BAT_STREAK_MIN = {s[0]: s[1] for s in _BAT_STREAK_SPECS}
_PIT_STREAK_MIN = {s[0]: s[1] for s in _PIT_STREAK_SPECS}


def refresh_player_season_summaries(
    conn: sqlite3.Connection,
    save_id: int,
    seasons: Optional[Iterable[int]] = None,
) -> None:
    """
    Rebuilds materialized regular-season per-player summary tables
    (`player_season_batting`, `player_season_pitching`).
    Pass `seasons` to refresh only specific seasons incrementally, or None for full rebuild.
    """
    if seasons is not None:
        season_list = sorted({int(s) for s in seasons})
        if not season_list:
            return
        ph = ",".join("?" for _ in season_list)
        conn.execute(
            f"DELETE FROM player_season_batting WHERE save_id = ? AND season IN ({ph})",
            [save_id, *season_list],
        )
        conn.execute(
            f"""INSERT INTO player_season_batting (
                    save_id, player_id, league_id, season,
                    g, ab, r, h, doubles, triples, hr, rbi, bb, hbp, sf, k, sb
                )
                SELECT gb.save_id, gb.player_id, gb.league_id, gb.season,
                       COUNT(*), SUM(gb.ab), SUM(gb.r), SUM(gb.h),
                       SUM(gb.doubles), SUM(gb.triples), SUM(gb.hr), SUM(gb.rbi),
                       SUM(gb.bb), SUM(gb.hbp), SUM(gb.sf), SUM(gb.k), SUM(gb.sb)
                FROM game_batting gb
                JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
                WHERE gb.save_id = ? AND gb.season IN ({ph})
                GROUP BY gb.save_id, gb.player_id, gb.league_id, gb.season""",
            [save_id, *season_list],
        )
        conn.execute(
            f"DELETE FROM player_season_pitching WHERE save_id = ? AND season IN ({ph})",
            [save_id, *season_list],
        )
        conn.execute(
            f"""INSERT INTO player_season_pitching (
                    save_id, player_id, league_id, season,
                    g, gs, w, l, sv, hld, outs, h, r, er, bb, hbp, k, hr
                )
                SELECT gp.save_id, gp.player_id, gp.league_id, gp.season,
                       COUNT(*), SUM(gp.is_starter), SUM(gp.w), SUM(gp.l),
                       SUM(gp.sv), SUM(gp.hld), SUM(gp.outs), SUM(gp.h),
                       SUM(gp.r), SUM(gp.er), SUM(gp.bb), SUM(gp.hbp), SUM(gp.k), SUM(gp.hr)
                FROM game_pitching gp
                JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
                WHERE gp.save_id = ? AND gp.season IN ({ph})
                GROUP BY gp.save_id, gp.player_id, gp.league_id, gp.season""",
            [save_id, *season_list],
        )
        return

    conn.execute("DELETE FROM player_season_batting WHERE save_id = ?", (save_id,))
    conn.execute(
        """INSERT INTO player_season_batting (
               save_id, player_id, league_id, season,
               g, ab, r, h, doubles, triples, hr, rbi, bb, hbp, sf, k, sb
           )
           SELECT gb.save_id, gb.player_id, gb.league_id, gb.season,
                  COUNT(*), SUM(gb.ab), SUM(gb.r), SUM(gb.h),
                  SUM(gb.doubles), SUM(gb.triples), SUM(gb.hr), SUM(gb.rbi),
                  SUM(gb.bb), SUM(gb.hbp), SUM(gb.sf), SUM(gb.k), SUM(gb.sb)
           FROM game_batting gb
           JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
           WHERE gb.save_id = ?
           GROUP BY gb.save_id, gb.player_id, gb.league_id, gb.season""",
        (save_id,),
    )
    conn.execute("DELETE FROM player_season_pitching WHERE save_id = ?", (save_id,))
    conn.execute(
        """INSERT INTO player_season_pitching (
               save_id, player_id, league_id, season,
               g, gs, w, l, sv, hld, outs, h, r, er, bb, hbp, k, hr
           )
           SELECT gp.save_id, gp.player_id, gp.league_id, gp.season,
                  COUNT(*), SUM(gp.is_starter), SUM(gp.w), SUM(gp.l),
                  SUM(gp.sv), SUM(gp.hld), SUM(gp.outs), SUM(gp.h),
                  SUM(gp.r), SUM(gp.er), SUM(gp.bb), SUM(gp.hbp), SUM(gp.k), SUM(gp.hr)
           FROM game_pitching gp
           JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
           WHERE gp.save_id = ?
           GROUP BY gp.save_id, gp.player_id, gp.league_id, gp.season""",
        (save_id,),
    )


def _ensure_season_summaries(conn: sqlite3.Connection, save_id: int) -> None:
    """Auto-populates player_season_* summary tables once if missing on an existing DB."""
    has_psb = conn.execute(
        "SELECT 1 FROM player_season_batting WHERE save_id = ? LIMIT 1", (save_id,)
    ).fetchone()
    if has_psb:
        return
    has_gb = conn.execute(
        "SELECT 1 FROM game_batting WHERE save_id = ? LIMIT 1", (save_id,)
    ).fetchone()
    has_gp = conn.execute(
        "SELECT 1 FROM game_pitching WHERE save_id = ? LIMIT 1", (save_id,)
    ).fetchone()
    if has_gb or has_gp:
        refresh_player_season_summaries(conn, save_id)


def refresh_active_streaks_cache(conn: sqlite3.Connection, save_id: int) -> None:
    """
    Computes currently active regular-season streaks for all leagues in `save_id`
    using reverse-chronological early-exit scans per active player, and caches
    results in `player_active_streaks`.
    """
    conn.execute("DELETE FROM player_active_streaks WHERE save_id = ?", (save_id,))

    league_mx = {
        r["league_id"]: r["mx"]
        for r in conn.execute(
            "SELECT league_id, MAX(game_date) AS mx FROM games WHERE save_id = ? AND is_postseason = 0 GROUP BY league_id",
            (save_id,),
        )
        if r["mx"]
    }
    if not league_mx:
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, '1')",
            (f"streaks_cache_ready_{save_id}",),
        )
        return

    inserts: List[Tuple[Any, ...]] = []

    for lid, mx_dt in league_mx.items():
        try:
            cutoff_dt = (date.fromisoformat(mx_dt) - timedelta(days=45)).isoformat()
        except ValueError:
            cutoff_dt = "2000-01-01"

        # Active players in this league who played at least one regular-season game since cutoff_dt
        recent_bat_pids = [
            r[0]
            for r in conn.execute(
                """SELECT DISTINCT gb.player_id
                   FROM games g
                   JOIN game_batting gb ON gb.save_id = g.save_id AND gb.game_id = g.game_id
                   JOIN players p ON p.save_id = gb.save_id AND p.player_id = gb.player_id
                   WHERE g.save_id = ? AND g.league_id = ? AND g.is_postseason = 0
                     AND g.game_date >= ? AND p.is_retired = 0""",
                (save_id, lid, cutoff_dt),
            )
        ]

        for pid in recent_bat_pids:
            alive = {"streak_h", "streak_ob", "streak_hr", "streak_rbi", "streak_sb"}
            counts = {k: 0 for k in alive}
            last_dt = None
            last_tid = None
            cur = conn.execute(
                """SELECT gb.team_id, gb.game_date, gb.ab, gb.h, gb.hr, gb.rbi, gb.bb, gb.hbp, gb.sf, gb.sb
                   FROM game_batting gb
                   JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
                   WHERE gb.save_id = ? AND gb.player_id = ? AND gb.league_id = ?
                   ORDER BY gb.game_date DESC, gb.game_id DESC""",
                (save_id, pid, lid),
            )
            for row in cur:
                if last_dt is None:
                    last_dt = row["game_date"]
                    last_tid = row["team_id"]
                pa = (row["ab"] or 0) + (row["bb"] or 0) + (row["hbp"] or 0) + (row["sf"] or 0)
                if "streak_h" in alive:
                    if (row["h"] or 0) >= 1:
                        counts["streak_h"] += 1
                    elif pa > 0:
                        alive.discard("streak_h")
                if "streak_ob" in alive:
                    if ((row["h"] or 0) + (row["bb"] or 0) + (row["hbp"] or 0)) >= 1:
                        counts["streak_ob"] += 1
                    elif pa > 0:
                        alive.discard("streak_ob")
                if "streak_hr" in alive:
                    if (row["hr"] or 0) >= 1:
                        counts["streak_hr"] += 1
                    elif pa > 0:
                        alive.discard("streak_hr")
                if "streak_rbi" in alive:
                    if (row["rbi"] or 0) >= 1:
                        counts["streak_rbi"] += 1
                    elif pa > 0:
                        alive.discard("streak_rbi")
                if "streak_sb" in alive:
                    if (row["sb"] or 0) >= 1:
                        counts["streak_sb"] += 1
                    else:
                        alive.discard("streak_sb")
                if not alive:
                    break
            cur.close()
            if last_dt:
                for sk, val in counts.items():
                    if val >= _BAT_STREAK_MIN[sk]:
                        inserts.append((save_id, lid, pid, last_tid, "batting", sk, val, last_dt))

        recent_pit_pids = [
            r[0]
            for r in conn.execute(
                """SELECT DISTINCT gp.player_id
                   FROM games g
                   JOIN game_pitching gp ON gp.save_id = g.save_id AND gp.game_id = g.game_id
                   JOIN players p ON p.save_id = gp.save_id AND p.player_id = gp.player_id
                   WHERE g.save_id = ? AND g.league_id = ? AND g.is_postseason = 0
                     AND g.game_date >= ? AND p.is_retired = 0""",
                (save_id, lid, cutoff_dt),
            )
        ]

        for pid in recent_pit_pids:
            alive = {"streak_w", "streak_sv", "streak_hld", "streak_qs", "streak_qs_plus"}
            counts = {k: 0 for k in alive}
            last_dt = None
            last_tid = None
            cur = conn.execute(
                """SELECT gp.team_id, gp.game_date, gp.is_starter, gp.outs, gp.er, gp.decision, gp.w, gp.l, gp.sv, gp.hld
                   FROM game_pitching gp
                   JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
                   WHERE gp.save_id = ? AND gp.player_id = ? AND gp.league_id = ?
                   ORDER BY gp.game_date DESC, gp.game_id DESC""",
                (save_id, pid, lid),
            )
            for row in cur:
                if last_dt is None:
                    last_dt = row["game_date"]
                    last_tid = row["team_id"]
                dec = (row["decision"] or "").upper()
                if "streak_w" in alive:
                    if (row["w"] or 0) > 0:
                        counts["streak_w"] += 1
                    elif (row["l"] or 0) > 0:
                        alive.discard("streak_w")
                if "streak_sv" in alive:
                    if (row["sv"] or 0) > 0:
                        counts["streak_sv"] += 1
                    elif dec == "BS":
                        alive.discard("streak_sv")
                if "streak_hld" in alive:
                    if (row["hld"] or 0) > 0:
                        counts["streak_hld"] += 1
                    elif dec == "BS" or (row["l"] or 0) > 0:
                        alive.discard("streak_hld")
                if row["is_starter"]:
                    outs, er = row["outs"] or 0, row["er"] or 0
                    if "streak_qs" in alive:
                        if outs >= 18 and er <= 3:
                            counts["streak_qs"] += 1
                        else:
                            alive.discard("streak_qs")
                    if "streak_qs_plus" in alive:
                        if outs >= 21 and er <= 3:
                            counts["streak_qs_plus"] += 1
                        else:
                            alive.discard("streak_qs_plus")
                if not alive:
                    break
            cur.close()
            if last_dt:
                for sk, val in counts.items():
                    if val >= _PIT_STREAK_MIN[sk]:
                        inserts.append((save_id, lid, pid, last_tid, "pitching", sk, val, last_dt))

    if inserts:
        conn.executemany(
            """INSERT OR REPLACE INTO player_active_streaks
               (save_id, league_id, player_id, team_id, subject, stat_key, current_val, last_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            inserts,
        )
    conn.execute(
        "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, '1')",
        (f"streaks_cache_ready_{save_id}",),
    )


def _ensure_streaks_cache(conn: sqlite3.Connection, save_id: int) -> None:
    row = conn.execute(
        "SELECT value FROM app_settings WHERE key = ?",
        (f"streaks_cache_ready_{save_id}",),
    ).fetchone()
    if row and row["value"] == "1":
        return
    refresh_active_streaks_cache(conn, save_id)


def get_countdowns(
    save_id: int,
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
    limit: int = 40,
    player_ids: Optional[List[int]] = None,
    include_player_ids: Optional[List[int]] = None,
    relax_threshold: bool = False,
) -> List[Dict[str, Any]]:
    """
    Returns players closest to upcoming enabled career & season milestones.
    Uses pre-aggregated `player_season_batting` / `player_season_pitching` tables.
    """
    with get_conn() as conn:
        _ensure_season_summaries(conn, save_id)
        rules = [
            dict(r)
            for r in conn.execute("SELECT * FROM milestone_rules WHERE enabled = 1 AND visible = 1 AND scope IN ('career', 'season')")
        ]
        if league_id:
            latest_season_row = conn.execute(
                "SELECT MAX(season) AS ms FROM games WHERE save_id = ? AND league_id = ?", (save_id, league_id)
            ).fetchone()
        else:
            latest_season_row = conn.execute(
                "SELECT MAX(season) AS ms FROM games WHERE save_id = ?", (save_id,)
            ).fetchone()
        cur_season = latest_season_row["ms"] if (latest_season_row and latest_season_row["ms"]) else 2026
        comp_seasons = _get_completed_seasons(conn, save_id)

        p_sql = """SELECT p.player_id, p.name, p.position, p.is_retired, p.current_team_id, p.league_id,
                          t.name AS team_name, l.abbr AS league_abbr
                   FROM players p
                   LEFT JOIN teams t ON t.save_id = p.save_id AND t.team_id = p.current_team_id
                   LEFT JOIN leagues l ON l.save_id = p.save_id AND l.league_id = p.league_id
                   WHERE p.save_id = ? AND p.is_retired = 0"""
        p_params: List[Any] = [save_id]
        if player_ids is not None:
            if not player_ids:
                return []
            ph = ",".join("?" for _ in player_ids)
            p_sql += f" AND p.player_id IN ({ph})"
            p_params.extend(player_ids)
        else:
            if league_id:
                p_sql += " AND p.league_id = ?"; p_params.append(league_id)
            if team_id:
                if include_player_ids:
                    ph = ",".join("?" for _ in include_player_ids)
                    p_sql += f" AND (p.current_team_id = ? OR p.player_id IN ({ph}))"
                    p_params.append(team_id)
                    p_params.extend(include_player_ids)
                else:
                    p_sql += " AND p.current_team_id = ?"; p_params.append(team_id)
        players_map = {r["player_id"]: dict(r) for r in conn.execute(p_sql, p_params)}
        if not players_map:
            return []

        lid_filter = "AND psb.league_id = ?" if (league_id and player_ids is None) else ""
        pid_filter_b = ""
        pid_filter_p = ""
        bat_params: List[Any] = [save_id]
        pit_params: List[Any] = [save_id]
        if league_id and player_ids is None:
            bat_params.append(league_id)
            pit_params.append(league_id)
        if player_ids is not None:
            ph = ",".join("?" for _ in player_ids)
            pid_filter_b = f"AND psb.player_id IN ({ph})"
            pid_filter_p = f"AND psp.player_id IN ({ph})"
            bat_params.extend(player_ids)
            pit_params.extend(player_ids)

        # Batting career & current season totals (regular season only, from materialized summary)
        bat_rows = conn.execute(
            f"""SELECT psb.player_id, psb.league_id,
                       SUM(psb.g) + COALESCE(cb.g, 0) AS c_g,
                       SUM(psb.h) + COALESCE(cb.h, 0) AS c_h,
                       SUM(psb.hr) + COALESCE(cb.hr, 0) AS c_hr,
                       SUM(psb.rbi) + COALESCE(cb.rbi, 0) AS c_rbi,
                       SUM(psb.r) + COALESCE(cb.r, 0) AS c_r,
                       SUM(psb.sb) + COALESCE(cb.sb, 0) AS c_sb,
                       SUM(psb.bb) + COALESCE(cb.bb, 0) AS c_bb,
                       SUM(CASE WHEN psb.season = {cur_season} THEN psb.h ELSE 0 END) AS s_h,
                       SUM(CASE WHEN psb.season = {cur_season} THEN psb.hr ELSE 0 END) AS s_hr,
                       SUM(CASE WHEN psb.season = {cur_season} THEN psb.rbi ELSE 0 END) AS s_rbi,
                       SUM(CASE WHEN psb.season = {cur_season} THEN psb.r ELSE 0 END) AS s_r,
                       SUM(CASE WHEN psb.season = {cur_season} THEN psb.bb ELSE 0 END) AS s_bb,
                       SUM(CASE WHEN psb.season = {cur_season} THEN psb.sb ELSE 0 END) AS s_sb,
                       SUM(CASE WHEN psb.season = {cur_season} THEN psb.g ELSE 0 END) AS s_g
                FROM player_season_batting psb
                LEFT JOIN career_baseline_batting cb
                  ON cb.save_id = psb.save_id AND cb.player_id = psb.player_id AND cb.league_id = psb.league_id
                WHERE psb.save_id = ? {lid_filter} {pid_filter_b}
                GROUP BY psb.player_id, psb.league_id""",
            bat_params,
        ).fetchall()

        lid_filter_p = "AND psp.league_id = ?" if (league_id and player_ids is None) else ""
        pit_rows = conn.execute(
            f"""SELECT psp.player_id, psp.league_id,
                       SUM(psp.g) + COALESCE(cp.g, 0) AS c_g,
                       SUM(psp.gs) + COALESCE(cp.gs, 0) AS c_gs,
                       (SUM(psp.outs) + COALESCE(cp.outs, 0)) / 3 AS c_ip,
                       SUM(psp.w) + COALESCE(cp.w, 0) AS c_w,
                       SUM(psp.hld) + COALESCE(cp.hld, 0) AS c_hld,
                       SUM(psp.sv) + COALESCE(cp.sv, 0) AS c_sv,
                       SUM(psp.k) + COALESCE(cp.k, 0) AS c_k,
                       SUM(CASE WHEN psp.season = {cur_season} THEN psp.outs ELSE 0 END) / 3 AS s_ip,
                       SUM(CASE WHEN psp.season = {cur_season} THEN psp.w ELSE 0 END) AS s_w,
                       SUM(CASE WHEN psp.season = {cur_season} THEN psp.hld ELSE 0 END) AS s_hld,
                       SUM(CASE WHEN psp.season = {cur_season} THEN psp.sv ELSE 0 END) AS s_sv,
                       SUM(CASE WHEN psp.season = {cur_season} THEN psp.k ELSE 0 END) AS s_k,
                       SUM(CASE WHEN psp.season = {cur_season} THEN psp.g ELSE 0 END) AS s_g,
                       SUM(CASE WHEN psp.season = {cur_season} THEN psp.gs ELSE 0 END) AS s_gs
                FROM player_season_pitching psp
                LEFT JOIN career_baseline_pitching cp
                  ON cp.save_id = psp.save_id AND cp.player_id = psp.player_id AND cp.league_id = psp.league_id
                WHERE psp.save_id = ? {lid_filter_p} {pid_filter_p}
                GROUP BY psp.player_id, psp.league_id""",
            pit_params,
        ).fetchall()

        # Team games played & latest date in cur_season for deterministic Pace / ETA calculation
        team_games_cur: Dict[int, int] = defaultdict(int)
        league_max_dt: Dict[int, str] = {}
        for r in conn.execute(
            """SELECT league_id, MAX(game_date) AS mdt
               FROM games WHERE save_id = ? AND season = ? AND is_postseason = 0
               GROUP BY league_id""",
            (save_id, cur_season),
        ):
            league_max_dt[r["league_id"]] = r["mdt"]
        for r in conn.execute(
            """SELECT team_id, COUNT(*) AS g FROM (
                 SELECT away_team_id AS team_id FROM games WHERE save_id = ? AND season = ? AND is_postseason = 0
                 UNION ALL
                 SELECT home_team_id AS team_id FROM games WHERE save_id = ? AND season = ? AND is_postseason = 0
               ) GROUP BY team_id""",
            (save_id, cur_season, save_id, cur_season),
        ):
            team_games_cur[r["team_id"]] = r["g"]

    results: List[Dict[str, Any]] = []

    def _estimate_eta(row, pinfo, stat_key: str, scope: str, rem: int) -> Tuple[Optional[str], str]:
        """Pure deterministic pace estimator: refines daily as team_g grows and rem shrinks."""
        s_col = "s_" + stat_key
        s_val = row[s_col] if s_col in row.keys() else 0
        lid = row["league_id"]
        tid = pinfo.get("current_team_id")
        tg = team_games_cur.get(tid, 0) if tid else 0
        if tg < 5 or not s_val or s_val <= 0:
            return None, ""
        is_kbo = "KBO" in (pinfo.get("league_abbr") or "").upper()
        sched_g = 144 if is_kbo else 162
        days_per_game = 1.28 if is_kbo else 1.13
        rate = s_val / tg  # stat per team game
        if rate <= 0:
            return None, ""
        games_needed = rem / rate
        rem_team_g = max(0, sched_g - tg)
        if games_needed > rem_team_g:
            if scope == "season":
                return None, "현 페이스 시즌 내 어려움"
            return None, "다음 시즌 예상"
        max_dt_str = league_max_dt.get(lid)
        if not max_dt_str:
            return None, f"약 {int(round(games_needed))}경기 후"
        try:
            cal_days = max(1, int(round(games_needed * days_per_game)))
            est_dt = date.fromisoformat(max_dt_str) + timedelta(days=cal_days)
            return est_dt.isoformat(), f"{est_dt.month}/{est_dt.day} 예상 (약 {max(1, int(round(games_needed)))}G)"
        except ValueError:
            return None, f"약 {int(round(games_needed))}경기 후"

    max_league_team_g = max(team_games_cur.values()) if team_games_cur else 0

    def _eval_rows(rows, stat_type: str):
        side_rules = [r for r in rules if r["stat_type"] == stat_type and r["stat_key"] not in NON_CUMULATIVE_KEYS]
        for row in rows:
            pinfo = players_map.get(row["player_id"])
            if not pinfo or pinfo["is_retired"]:
                continue
            if player_ids is None:
                if league_id and pinfo.get("league_id") and pinfo["league_id"] != league_id:
                    continue
                if team_id and pinfo["current_team_id"] != team_id and (
                    not include_player_ids or row["player_id"] not in include_player_ids
                ):
                    continue
                # Exclude players who have not played a single game in cur_season once the season is underway (>= 20 team games)
                if max_league_team_g >= 20 and (row["s_g"] or 0) <= 0:
                    continue
            for r in side_rules:
                # Hide single-season milestone countdowns once that league's regular season has finished
                if r["scope"] == "season" and (row["league_id"], cur_season) in comp_seasons:
                    continue
                prefix = "c_" if r["scope"] == "career" else "s_"
                col = prefix + r["stat_key"]
                if col not in row.keys():
                    continue
                val = row[col] or 0
                thresh = r["threshold"]
                if val >= thresh or val <= 0:
                    continue
                pct = val / thresh
                cd_start = r.get("countdown_start")
                if cd_start is not None:
                    is_near = val >= cd_start
                else:
                    min_pct = 0.85 if r["scope"] == "career" else 0.75
                    is_near = pct >= min_pct
                if not relax_threshold and not is_near:
                    continue
                rem = thresh - val
                est_date, pace_text = _estimate_eta(row, pinfo, r["stat_key"], r["scope"], rem)
                results.append({
                    "player_id": row["player_id"],
                    "player_name": pinfo["name"],
                    "team_name": pinfo["team_name"] or "",
                    "league_abbr": pinfo["league_abbr"] or "",
                    "position": pinfo["position"] or "",
                    "stat_type": stat_type,
                    "scope": r["scope"],
                    "stat_key": r["stat_key"],
                    "label": r["label"],
                    "tier": r.get("tier") or "common",
                    "countdown_start": cd_start,
                    "current": val,
                    "threshold": thresh,
                    "remaining": rem,
                    "progress_pct": round(pct * 100, 1),
                    "est_date": est_date,
                    "pace_text": pace_text,
                    "is_near": is_near,
                })

    _eval_rows(bat_rows, "batting")
    _eval_rows(pit_rows, "pitching")

    results.sort(key=lambda x: (-x["progress_pct"], x["remaining"]))
    return results[:limit]


def get_preseason_preview(
    save_id: int,
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
    limit: int = 35,
    include_player_ids: Optional[List[int]] = None,
) -> List[Dict[str, Any]]:
    """
    Projects which active players are likely to reach career milestones in the upcoming/next season
    using recent season averages from materialized `player_season_*` tables.
    """
    with get_conn() as conn:
        _ensure_season_summaries(conn, save_id)
        rules = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM milestone_rules WHERE enabled = 1 AND visible = 1 AND scope = 'career'"
            )
        ]
        p_sql = """SELECT p.player_id, p.name, p.position, p.is_retired, p.current_team_id, p.league_id,
                          t.name AS team_name, l.abbr AS league_abbr
                   FROM players p
                   LEFT JOIN teams t ON t.save_id = p.save_id AND t.team_id = p.current_team_id
                   LEFT JOIN leagues l ON l.save_id = p.save_id AND l.league_id = p.league_id
                   WHERE p.save_id = ? AND p.is_retired = 0"""
        p_params: List[Any] = [save_id]
        if league_id:
            p_sql += " AND p.league_id = ?"; p_params.append(league_id)
        if team_id:
            if include_player_ids:
                ph = ",".join("?" for _ in include_player_ids)
                p_sql += f" AND (p.current_team_id = ? OR p.player_id IN ({ph}))"
                p_params.append(team_id)
                p_params.extend(include_player_ids)
            else:
                p_sql += " AND p.current_team_id = ?"; p_params.append(team_id)
        players_map = {r["player_id"]: dict(r) for r in conn.execute(p_sql, p_params)}
        if not players_map:
            return []

        lid_filter = "AND league_id = ?" if league_id else ""
        lid_params = (save_id, league_id) if league_id else (save_id,)

        # Batting career totals & recent season averages (regular season only, from materialized summary)
        bat_career = conn.execute(
            f"""SELECT psb.player_id, psb.league_id,
                       SUM(psb.h) + COALESCE(cb.h, 0) AS h,
                       SUM(psb.hr) + COALESCE(cb.hr, 0) AS hr,
                       SUM(psb.rbi) + COALESCE(cb.rbi, 0) AS rbi,
                       SUM(psb.r) + COALESCE(cb.r, 0) AS r,
                       SUM(psb.sb) + COALESCE(cb.sb, 0) AS sb,
                       SUM(psb.bb) + COALESCE(cb.bb, 0) AS bb,
                       COUNT(*) AS tracked_yrs,
                       SUM(psb.h) AS tracked_h, SUM(psb.hr) AS tracked_hr,
                       SUM(psb.rbi) AS tracked_rbi, SUM(psb.r) AS tracked_r,
                       SUM(psb.sb) AS tracked_sb, SUM(psb.bb) AS tracked_bb
                FROM player_season_batting psb
                LEFT JOIN career_baseline_batting cb
                  ON cb.save_id = psb.save_id AND cb.player_id = psb.player_id AND cb.league_id = psb.league_id
                WHERE psb.save_id = ? {lid_filter.replace('league_id', 'psb.league_id')}
                GROUP BY psb.player_id, psb.league_id""",
            lid_params,
        ).fetchall()

        pit_career = conn.execute(
            f"""SELECT psp.player_id, psp.league_id,
                       SUM(psp.w) + COALESCE(cp.w, 0) AS w,
                       SUM(psp.sv) + COALESCE(cp.sv, 0) AS sv,
                       SUM(psp.k) + COALESCE(cp.k, 0) AS k,
                       COUNT(*) AS tracked_yrs,
                       SUM(psp.w) AS tracked_w, SUM(psp.sv) AS tracked_sv, SUM(psp.k) AS tracked_k
                FROM player_season_pitching psp
                LEFT JOIN career_baseline_pitching cp
                  ON cp.save_id = psp.save_id AND cp.player_id = psp.player_id AND cp.league_id = psp.league_id
                WHERE psp.save_id = ? {lid_filter.replace('league_id', 'psp.league_id')}
                GROUP BY psp.player_id, psp.league_id""",
            lid_params,
        ).fetchall()

    previews: List[Dict[str, Any]] = []

    def _project(rows, stat_type: str):
        side_rules = [r for r in rules if r["stat_type"] == stat_type]
        for row in rows:
            pinfo = players_map.get(row["player_id"])
            if not pinfo or pinfo["is_retired"]:
                continue
            if league_id and pinfo.get("league_id") and pinfo["league_id"] != league_id:
                continue
            if team_id and pinfo["current_team_id"] != team_id:
                continue
            yrs = max(1, row["tracked_yrs"] or 1)
            for r in side_rules:
                k = r["stat_key"]
                if k not in row.keys():
                    continue
                cur_val = row[k] or 0
                thresh = r["threshold"]
                if cur_val >= thresh or cur_val <= 0:
                    continue
                pace = (row[f"tracked_{k}"] or 0) / yrs
                if pace <= 0:
                    continue
                rem = thresh - cur_val
                # Likely to reach next season if remaining <= 1.25 * annual pace
                if rem <= pace * 1.25:
                    likelihood = min(99, int((pace / max(rem, 1)) * 75))
                    previews.append({
                        "player_id": row["player_id"],
                        "player_name": pinfo["name"],
                        "team_name": pinfo["team_name"] or "",
                        "league_abbr": pinfo["league_abbr"] or "",
                        "position": pinfo["position"] or "",
                        "label": r["label"],
                        "tier": r.get("tier") or "common",
                        "stat_key": k,
                        "current": cur_val,
                        "threshold": thresh,
                        "remaining": rem,
                        "projected_annual_pace": round(pace, 1),
                        "likelihood_pct": likelihood,
                    })

    _project(bat_career, "batting")
    _project(pit_career, "pitching")

    previews.sort(key=lambda x: (-x["likelihood_pct"], x["remaining"]))
    return previews[:limit]


def get_active_streaks(
    save_id: int,
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
    limit: int = 8,
    include_player_ids: Optional[List[int]] = None,
) -> List[Dict[str, Any]]:
    """
    Returns currently active (unbroken) regular-season streaks for active players,
    served from the precomputed `player_active_streaks` cache table.
    """
    with get_conn() as conn:
        _ensure_streaks_cache(conn, save_id)

        l_sql = "SELECT MAX(game_date) AS mx FROM games WHERE save_id = ? AND is_postseason = 0"
        l_params: List[Any] = [save_id]
        if league_id:
            l_sql += " AND league_id = ?"; l_params.append(league_id)
        mx_row = conn.execute(l_sql, l_params).fetchone()
        if not mx_row or not mx_row["mx"]:
            return []
        try:
            cutoff_dt = (date.fromisoformat(mx_row["mx"]) - timedelta(days=45)).isoformat()
        except ValueError:
            cutoff_dt = "2000-01-01"

        sql = """
            SELECT s.player_id, s.subject, s.stat_key, s.current_val, s.last_date,
                   p.name AS player_name, t.name AS team_name
            FROM player_active_streaks s
            JOIN players p ON p.save_id = s.save_id AND p.player_id = s.player_id
            LEFT JOIN teams t ON t.save_id = p.save_id AND t.team_id = p.current_team_id
            WHERE s.save_id = ? AND s.last_date >= ? AND p.is_retired = 0
        """
        params: List[Any] = [save_id, cutoff_dt]
        if league_id:
            sql += " AND s.league_id = ? AND p.league_id = ?"
            params.extend([league_id, league_id])
        if team_id:
            if include_player_ids:
                ph = ",".join("?" for _ in include_player_ids)
                sql += f" AND ((s.team_id = ? AND p.current_team_id = ?) OR s.player_id IN ({ph}))"
                params.extend([team_id, team_id])
                params.extend(include_player_ids)
            else:
                sql += " AND s.team_id = ? AND p.current_team_id = ?"
                params.extend([team_id, team_id])

        rows = conn.execute(sql, params).fetchall()

    spec_map = {
        ("batting", s[0]): s for s in _BAT_STREAK_SPECS
    }
    spec_map.update({
        ("pitching", s[0]): s for s in _PIT_STREAK_SPECS
    })

    results: List[Dict[str, Any]] = []
    for r in rows:
        spec = spec_map.get((r["subject"], r["stat_key"]))
        if not spec:
            continue
        s_key, min_show, targets, unit_ko, base_tier = spec
        val = r["current_val"]
        if val < min_show:
            continue
        next_t = next((t for t in targets if t > val), targets[-1])
        if val >= targets[-1]:
            tier = "legendary"
            pct = 100.0
            rem = 0
        else:
            pct = round(min(99.0, (val / next_t) * 100), 1)
            rem = next_t - val
            tier = "epic" if val >= targets[1] else ("rare" if val >= targets[0] else base_tier)
        results.append({
            "player_id": r["player_id"],
            "player_name": r["player_name"],
            "team_name": r["team_name"] or "",
            "subject": r["subject"],
            "stat_key": s_key,
            "current": val,
            "next_target": next_t,
            "remaining": rem,
            "progress_pct": pct,
            "tier": tier,
            "label": f"{val}{unit_ko} 진행 중",
            "target_label": f"다음 목표 {next_t}{unit_ko}" if rem > 0 else f"{targets[-1]}+ 달성 유지 중",
            "last_date": r["last_date"],
        })

    tier_rank = {"legendary": 4, "epic": 3, "rare": 2, "common": 1}
    results.sort(key=lambda x: (-tier_rank.get(x["tier"], 1), -x["progress_pct"], -x["current"]))
    return results[:limit]
