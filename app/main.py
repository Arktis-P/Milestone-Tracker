import csv
import io
import json
import re
import threading
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import DEFAULT_OOTP_SAVES_DIR
from .database import get_conn, init_db, reset_milestone_rules_to_defaults
from .org_service import (
    create_gm_board,
    delete_gm_board,
    fetch_org_roster,
    import_org_roster_from_save,
    list_gm_boards,
    rename_gm_board,
    reset_gm_board_slots,
    save_gm_board_slots,
    toggle_org_player_favorite,
)
from .localization import (
    UNLOCALIZED_CSV_PATH,
    UNLOCALIZED_JSON_PATH,
    auto_localize_name,
    auto_localize_name_ex,
    build_unlocalized_csv,
    export_unlocalized_queue,
    load_curated_raw_dict,
    load_localization_maps,
    merge_into_curated_json,
    reload_curated_cache,
    sync_localization_from_db,
)
from .parsers.event_details import (
    infer_event_date,
    is_fluff_event,
    parse_all_star_event,
    parse_award_events,
    parse_championship_event,
    parse_injury_event,
    parse_signing_event,
    parse_trade_events,
)
from .sabermetrics import (
    calc_batting_advanced,
    calc_pitching_advanced,
    compute_and_store_league_contexts,
    get_sabermetrics_status,
    get_single_player_park_factors,
    load_league_contexts,
    sync_season_park_factors,
)
from .tracker import (
    MLB_AL_TEAMS,
    MLB_NL_TEAMS,
    backfill_export_war_and_ibb,
    clear_rollback_cutoff,
    discover_ootp_saves,
    get_active_save,
    get_active_streaks,
    get_countdowns,
    get_preseason_preview,
    get_save_rollback_status,
    get_saves_dir,
    import_and_verify_exports,
    recalculate_milestones,
    register_or_activate_save,
    rollback_save_to_date,
    sync_save,
)
from .updater import (
    apply_update_and_restart,
    check_for_updates,
    get_apply_state,
    get_current_version,
)
from .watcher import SaveWatcher

from .config import WEB_DIR

app = FastAPI(title="OOTP 27 Milestone Tracker")


@app.middleware("http")
async def _no_cache_static(request: Request, call_next):
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp

_sync_lock = threading.Lock()
_sync_pending_lock = threading.Lock()
_sync_pending = False

NOTABLE_EVENT_TYPES = ("award", "championship", "trade", "signing", "retirement")
HISTORY_MILESTONE_TYPES = ("award", "championship", "trade", "signing", "injury", "retirement")
EVENT_TIER_MAP = {
    "championship": "legendary",
    "award": "epic",
    "retirement": "rare",
    "trade": "common",
    "signing": "common",
    "injury": "common",
}
EVENT_KO_LABEL = {
    "championship": "우승 / 포스트시즌",
    "award": "수상",
    "trade": "트레이드",
    "signing": "FA / 계약",
    "injury": "부상",
    "retirement": "은퇴",
    "milestone": "마일스톤",
}


def _background_sync_active() -> None:
    global _sync_pending
    with _sync_pending_lock:
        _sync_pending = True

    while True:
        if not _sync_lock.acquire(blocking=False):
            return
        try:
            while True:
                with _sync_pending_lock:
                    if not _sync_pending:
                        break
                    _sync_pending = False
                active = get_active_save()
                if active:
                    sync_save(active["id"])
        except Exception as e:
            print(f"[AutoSync] error: {e}")
        finally:
            _sync_lock.release()

        # Re-check in case another file event arrived right before lock release
        with _sync_pending_lock:
            if not _sync_pending:
                return


watcher = SaveWatcher(on_change=_background_sync_active)


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    with get_conn() as conn:
        sync_localization_from_db(conn)
    active = get_active_save()
    if active and Path(active["path"]).exists():
        watcher.start(Path(active["path"]))
        # One-shot non-blocking WAR/IBB backfill from existing import_export files after app upgrade
        _sid = active["id"]
        threading.Thread(
            target=lambda: backfill_export_war_and_ibb(_sid),
            daemon=True,
            name="startup-war-backfill",
        ).start()
    # Kick off non-blocking startup update check against origin/main & GitHub Releases
    threading.Thread(
        target=lambda: check_for_updates(force=True),
        daemon=True,
        name="startup-update-check",
    ).start()


@app.on_event("shutdown")
def on_shutdown() -> None:
    watcher.stop()


# ---------- Request Schemas ----------
class SaveSelectReq(BaseModel):
    path: str


class RuleCreateReq(BaseModel):
    stat_type: str  # batting | pitching | team
    scope: str      # career | season | game
    stat_key: str
    threshold: int
    label: str
    tier: str = "common"
    countdown_start: Optional[int] = None
    group_key: Optional[str] = None


class RuleUpdateReq(BaseModel):
    enabled: Optional[bool] = None
    visible: Optional[bool] = None
    tier: Optional[str] = None
    countdown_start: Optional[int] = None
    clear_countdown_start: bool = False
    label: Optional[str] = None
    threshold: Optional[int] = None


class RuleBulkVisibilityReq(BaseModel):
    rule_ids: List[int]
    visible: bool


class RuleGenerateReq(BaseModel):
    stat_type: str
    scope: str
    stat_key: str
    start_val: int
    step_val: int
    max_val: int
    label_prefix: str = ""
    label_suffix: str = ""
    countdown_margin: Optional[int] = None
    tiers: List[str] = ["common", "rare", "epic", "legendary"]
    group_key: Optional[str] = None


class SavesDirReq(BaseModel):
    path: str = ""
    reset_default: bool = False


class LeagueToggleReq(BaseModel):
    tracked: bool


class FocusTeamReq(BaseModel):
    team_id: Optional[int] = None


class SettingUpdateReq(BaseModel):
    key: str
    value: str


class LocalizationUpdateReq(BaseModel):
    entity_type: str  # player | team
    english_name: str
    korean_name: str
    save_to_curated: bool = True


class LocalizationBulkReq(BaseModel):
    entity_type: str = "player"  # default entity_type for 2-col CSV or JSON
    mappings: Optional[Dict[str, str]] = None
    csv_text: Optional[str] = None
    save_to_curated: bool = True


class ManualTeamReq(BaseModel):
    name: str
    league_id: int
    set_as_focus: bool = True


class MilestoneOverrideReq(BaseModel):
    record_id: str
    date: Optional[str] = None
    tier: Optional[str] = None
    label: Optional[str] = None
    context: Optional[str] = None
    is_hidden: Optional[bool] = None


class ManualMilestoneCreateReq(BaseModel):
    league_id: Optional[int] = None
    team_id: Optional[int] = None
    player_id: Optional[int] = None
    record_date: str
    scope: str = "career"    # career | season | game | history
    subject: str = "batting" # batting | pitching | team
    tier: str = "common"
    player_name: str
    team_name: str = ""
    label: str
    opponent_name: str = ""
    context: str = ""


class WatchlistToggleReq(BaseModel):
    player_id: int


def _get_watchlist_ids(conn, save_id: int) -> set:
    return {
        int(r[0])
        for r in conn.execute(
            "SELECT player_id FROM watchlist_players WHERE save_id = ?", (save_id,)
        )
    }


def _event_matches_watchlist(ev_dict: Dict[str, Any], watch_ids: set) -> bool:
    if not watch_ids:
        return False
    ppid = ev_dict.get("primary_player_id")
    if ppid and int(ppid) in watch_ids:
        return True
    pjson = ev_dict.get("player_ids_json")
    if pjson:
        try:
            pids = json.loads(pjson)
            if isinstance(pids, list) and any(int(x) in watch_ids for x in pids if x is not None):
                return True
        except Exception:
            pass
    return False


def _event_matches_team(
    ev_dict: Dict[str, Any],
    team_id: int,
    filter_team_en: Optional[str] = None,
) -> bool:
    if not team_id:
        return True
    ptid = ev_dict.get("primary_team_id")
    if ptid is not None and int(ptid) == int(team_id):
        return True
    tjson = ev_dict.get("team_ids_json")
    if tjson:
        try:
            tids = json.loads(tjson)
            if isinstance(tids, list) and any(int(x) == int(team_id) for x in tids if x is not None):
                return True
        except Exception:
            pass
    if filter_team_en and filter_team_en.lower() in (ev_dict.get("body") or "").lower():
        return True
    return False


def _event_watch_sql(watch_ids: List[int], prefix: str = "e.") -> tuple[str, List[Any]]:
    """Builds an OR-able SQL clause matching league_events for any watched player_id."""
    if not watch_ids:
        return "0=1", []
    ph = ",".join("?" for _ in watch_ids)
    like_parts = " OR ".join(f"{prefix}player_ids_json LIKE ?" for _ in watch_ids)
    sql = f"({prefix}primary_player_id IN ({ph}) OR {like_parts})"
    params: List[Any] = list(watch_ids) + [f"%{pid}%" for pid in watch_ids]
    return sql, params


def _require_active_save():
    active = get_active_save()
    if not active:
        raise HTTPException(status_code=404, detail="활성화된 OOTP 세이브가 없습니다.")
    return active


def _get_settings_dict(conn) -> Dict[str, str]:
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM app_settings")}


def _loc_helpers(conn, save_id: Optional[int] = None):
    settings = _get_settings_dict(conn)
    use_ko = settings.get("use_korean_names", "1") == "1"

    # Load localization maps (distinguishing manual user edits from game/curated/auto)
    p_map: Dict[str, str] = {}
    manual_p_map: Dict[str, str] = {}
    t_map: Dict[str, str] = {}
    for r in conn.execute(
        "SELECT entity_type, english_name, korean_name, is_manual FROM localization_names "
        "WHERE korean_name IS NOT NULL AND korean_name != ''"
    ):
        ko = (r["korean_name"] or "").strip()
        if not ko:
            continue
        et = r["entity_type"]
        en = r["english_name"]
        if et == "player":
            p_map[en] = ko
            if r["is_manual"]:
                manual_p_map[en] = ko
        elif et == "team":
            t_map[en] = ko

    # Build PID-based canonical display name maps for the active save:
    # Korean mode priority: 1) manual edit, 2) in-game Korean name (short_name / name), 3) curated/auto, 4) raw name
    # English mode priority: players.name (English full name)
    sid = save_id
    if sid is None:
        srow = conn.execute("SELECT id FROM saves WHERE is_active = 1 LIMIT 1").fetchone()
        if srow:
            sid = srow["id"]

    pid_to_ko: Dict[int, str] = {}
    pid_to_en: Dict[int, str] = {}
    ko_to_en: Dict[str, str] = {}
    ko_to_disp: Dict[str, str] = {}
    _re_ko = re.compile(r"[가-힣]")

    if sid is not None:
        for r in conn.execute("SELECT player_id, name, short_name FROM players WHERE save_id = ?", (sid,)):
            pid = r["player_id"]
            en = (r["name"] or "").strip()
            sn = (r["short_name"] or "").strip()
            if not en and not sn:
                continue
            pid_to_en[pid] = en or sn
            if en in manual_p_map:
                ko_disp = manual_p_map[en]
            elif sn and _re_ko.search(sn):
                ko_disp = sn
            elif en and _re_ko.search(en):
                ko_disp = en
            else:
                ko_disp = p_map.get(en, en)
            pid_to_ko[pid] = ko_disp

            if en and not _re_ko.search(en):
                # Ensure string-only lookup also prefers in-game Korean name unless manually overridden
                if en not in manual_p_map and sn and _re_ko.search(sn):
                    p_map[en] = sn
                if sn and _re_ko.search(sn):
                    ko_to_en.setdefault(sn, en)
                    ko_to_disp.setdefault(sn, ko_disp)
                mapped_ko = p_map.get(en)
                if mapped_ko:
                    ko_to_en.setdefault(mapped_ko, en)
                    ko_to_disp.setdefault(mapped_ko, ko_disp)

    def loc_p(name: Optional[str], player_id: Optional[int] = None) -> str:
        if player_id is not None:
            if use_ko and player_id in pid_to_ko:
                return pid_to_ko[player_id]
            if not use_ko and player_id in pid_to_en:
                return pid_to_en[player_id]
        if not name:
            return ""
        if use_ko:
            if name in p_map:
                return p_map[name]
            return ko_to_disp.get(name, name)
        return ko_to_en.get(name, name)

    def loc_t(name: Optional[str]) -> str:
        if not name:
            return ""
        return t_map.get(name, name) if use_ko else name

    return use_ko, loc_p, loc_t


def _build_player_name_to_id(conn, sid: int) -> Dict[str, int]:
    """Build case-insensitive name -> player_id map covering English names, in-game Korean short_names, and localized names."""
    mapping: Dict[str, int] = {}
    for r in conn.execute("SELECT player_id, name, short_name FROM players WHERE save_id = ?", (sid,)):
        pid = r["player_id"]
        if r["name"]:
            mapping[r["name"].strip().lower()] = pid
        if r["short_name"]:
            mapping.setdefault(r["short_name"].strip().lower(), pid)
    for lr in conn.execute(
        "SELECT english_name, korean_name FROM localization_names "
        "WHERE entity_type = 'player' AND korean_name IS NOT NULL AND korean_name != ''"
    ):
        en_k = (lr["english_name"] or "").strip().lower()
        ko_k = (lr["korean_name"] or "").strip().lower()
        if en_k in mapping and ko_k:
            mapping.setdefault(ko_k, mapping[en_k])
    return mapping


# ---------- App Settings & Localization ----------
@app.get("/api/settings")
def api_get_settings():
    with get_conn() as conn:
        return {"settings": _get_settings_dict(conn)}


@app.post("/api/settings")
def api_set_setting(req: SettingUpdateReq):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (req.key, req.value),
        )
        return {"settings": _get_settings_dict(conn)}


@app.get("/api/settings/saves-dir")
def api_get_saves_dir():
    cur = get_saves_dir()
    try:
        exists = cur.exists()
    except OSError:
        exists = False
    return {
        "path": str(cur),
        "default_path": str(DEFAULT_OOTP_SAVES_DIR),
        "is_default": str(cur) == str(DEFAULT_OOTP_SAVES_DIR),
        "exists": exists,
        "discovered": discover_ootp_saves(cur),
    }


@app.post("/api/settings/saves-dir")
def api_set_saves_dir(req: SavesDirReq):
    if req.reset_default or not req.path.strip():
        with get_conn() as conn:
            conn.execute("DELETE FROM app_settings WHERE key = 'ootp_saves_dir'")
        target = DEFAULT_OOTP_SAVES_DIR
    else:
        target = Path(req.path.strip())
        if not target.exists() or not target.is_dir():
            raise HTTPException(status_code=400, detail=f"폴더를 찾을 수 없습니다: {target}")
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES ('ootp_saves_dir', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(target),),
            )
    return {
        "status": "ok",
        "path": str(target),
        "default_path": str(DEFAULT_OOTP_SAVES_DIR),
        "is_default": str(target) == str(DEFAULT_OOTP_SAVES_DIR),
        "discovered": discover_ootp_saves(target),
    }


@app.post("/api/settings/browse-folder")
def api_browse_folder():
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        initial = str(get_saves_dir()) if get_saves_dir().exists() else str(Path.home())
        chosen = filedialog.askdirectory(title="OOTP 세이브 폴더(.lg 파일들이 있는 위치) 선택", initialdir=initial)
        root.destroy()
        return {"path": chosen or ""}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"폴더 선택 창을 열 수 없습니다: {e}")


GUIDE_SCREENSHOT_KEYS = (
    "guide_1_game_menu",
    "guide_2_game_settings",
    "guide_3_league_menu",
    "guide_4_export_stats",
)
GUIDE_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


@app.get("/api/guide/status")
def api_guide_status():
    """Returns available guide screenshots under web/assets/guide/ and active-save diagnostics."""
    guide_dir = WEB_DIR / "assets" / "guide"
    screenshots: Dict[str, Optional[str]] = {}
    for key in GUIDE_SCREENSHOT_KEYS:
        found_url: Optional[str] = None
        if guide_dir.exists():
            for ext in GUIDE_IMAGE_EXTS:
                candidate = guide_dir / f"{key}{ext}"
                if candidate.exists() and candidate.is_file():
                    mtime = int(candidate.stat().st_mtime)
                    found_url = f"/static/assets/guide/{candidate.name}?v={mtime}"
                    break
        screenshots[key] = found_url

    active = get_active_save()
    diag: Dict[str, Any] = {
        "has_active_save": False,
        "save_name": None,
        "save_path": None,
        "box_scores_ok": False,
        "box_scores_count": 0,
        "game_logs_ok": False,
        "game_logs_count": 0,
        "messages_ok": False,
        "messages_count": 0,
        "exports_ok": False,
        "has_batting_export": False,
        "has_pitching_export": False,
        "has_roster_export": False,
    }
    if active and active.get("path"):
        sp = Path(active["path"])
        try:
            sp_exists = sp.exists()
        except OSError:
            sp_exists = False
        diag["has_active_save"] = sp_exists
        diag["save_name"] = active.get("name")
        diag["save_path"] = str(sp)
        if sp_exists:
            box_dir = sp / "news" / "html" / "box_scores"
            log_dir = sp / "news" / "txt" / "leagues"
            msg_dir = sp / "messages"
            exp_dir = sp / "import_export"
            try:
                if box_dir.exists():
                    cnt = sum(1 for p in box_dir.iterdir() if p.is_file() and p.suffix.lower() == ".html")
                    diag["box_scores_count"] = cnt
                    diag["box_scores_ok"] = cnt > 0
            except OSError:
                pass
            try:
                if log_dir.exists():
                    cnt = sum(1 for p in log_dir.iterdir() if p.is_file() and p.name.lower().startswith("log_") and p.suffix.lower() == ".txt")
                    diag["game_logs_count"] = cnt
                    diag["game_logs_ok"] = cnt > 0
            except OSError:
                pass
            try:
                if msg_dir.exists():
                    cnt = sum(1 for p in msg_dir.iterdir() if p.is_file() and p.suffix.lower() == ".txt")
                    diag["messages_count"] = cnt
                    diag["messages_ok"] = cnt > 0
            except OSError:
                pass
            try:
                if exp_dir.exists():
                    has_bat = (exp_dir / "player_batting_stats.txt").exists()
                    has_pit = (exp_dir / "player_pitching_stats.txt").exists()
                    has_ros = any(exp_dir.glob("*_rosters.txt"))
                    diag["has_batting_export"] = has_bat
                    diag["has_pitching_export"] = has_pit
                    diag["has_roster_export"] = has_ros
                    diag["exports_ok"] = has_bat and has_pit
            except OSError:
                pass

    return {
        "guide_dir": str(guide_dir),
        "screenshots": screenshots,
        "diagnostics": diag,
    }


@app.get("/api/localization")
def api_list_localization(
    entity_type: Optional[str] = None,
    origin: Optional[str] = None,
    source: Optional[str] = None,  # "" (all) | auto | curated | manual | mapped
    active_only: bool = False,
    manual_only: bool = False,
    q: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=20, le=500),
    limit: Optional[int] = Query(None, le=1000),
):
    if limit is not None and page == 1:
        page_size = min(max(limit, 20), 500)
    active = get_active_save()
    sid = active["id"] if active else None
    with get_conn() as conn:
        _, _, loc_t = _loc_helpers(conn)
        # Build active-save context maps (both exact and lowercase for matching)
        p_ctx: Dict[str, Dict[str, Any]] = {}
        t_ctx: Dict[str, Dict[str, Any]] = {}
        if sid is not None:
            for r in conn.execute(
                """SELECT p.player_id, p.name, p.position, l.abbr AS league_abbr, t.name AS team_name
                   FROM players p
                   LEFT JOIN leagues l ON l.save_id = p.save_id AND l.league_id = p.league_id
                   LEFT JOIN teams t ON t.save_id = p.save_id AND t.team_id = p.current_team_id
                   WHERE p.save_id = ? AND p.name IS NOT NULL AND p.name != ''""",
                (sid,),
            ):
                en = r["name"].strip()
                low = en.lower()
                if low not in p_ctx:
                    p_ctx[low] = {
                        "player_id": r["player_id"],
                        "league_abbr": r["league_abbr"] or "",
                        "team_name": loc_t(r["team_name"]) if r["team_name"] else "",
                        "position": r["position"] or "",
                    }
            for r in conn.execute(
                """SELECT t.team_id, t.name, l.abbr AS league_abbr
                   FROM teams t
                   LEFT JOIN leagues l ON l.save_id = t.save_id AND l.league_id = t.league_id
                   WHERE t.save_id = ? AND t.name IS NOT NULL AND t.name != ''""",
                (sid,),
            ):
                en = r["name"].strip()
                low = en.lower()
                if low not in t_ctx:
                    t_ctx[low] = {
                        "team_id": r["team_id"],
                        "league_abbr": r["league_abbr"] or "",
                    }

        # 1. Load all DB rows (player & team)
        merged: Dict[tuple, Dict[str, Any]] = {}
        for r in conn.execute(
            "SELECT * FROM localization_names WHERE entity_type IN ('player', 'team')"
        ):
            d = dict(r)
            et = d["entity_type"]
            en = (d["english_name"] or "").strip()
            if not en:
                continue
            d["english_name"] = en
            d["korean_name"] = (d.get("korean_name") or "").strip()
            d["in_curated_only"] = False
            merged[(et, en.lower())] = d

        # 2. Merge ALL entries from curated_localization.json + built-in curated dicts
        curated_raw = load_curated_raw_dict()
        for et in ("team", "player"):
            for en, ko in curated_raw.get(et, {}).items():
                key = (et, en.lower())
                if key in merged:
                    continue
                if et == "team":
                    orig = "team"
                elif " " not in ko and 2 <= len(ko) <= 4:
                    orig = "kr"
                else:
                    orig = "western"
                merged[key] = {
                    "entity_type": et,
                    "english_name": en,
                    "korean_name": ko,
                    "origin": orig,
                    "is_manual": 0,
                    "source": "curated",
                    "first_seen_at": "",
                    "updated_at": "",
                    "in_curated_only": True,
                }

        # 3. Enrich with active-save context & compute global summary counts
        counts = {"player": 0, "team": 0}
        src_counts = {"auto": 0, "curated": 0, "game": 0, "ootp_ref": 0, "manual": 0, "mapped": 0, "all": 0}
        active_unloc = 0
        q_low = (q or "").strip().lower()
        filtered: List[Dict[str, Any]] = []
        mapped_sources = ("curated", "game", "ootp_ref")

        for d in merged.values():
            et = d["entity_type"]
            en = d["english_name"]
            low = en.lower()
            ctx = p_ctx.get(low) if et == "player" else t_ctx.get(low)
            d["in_active_save"] = ctx is not None
            if ctx:
                d.update(ctx)

            counts[et] = counts.get(et, 0) + 1
            src_counts["all"] += 1
            if d["is_manual"]:
                src_counts["manual"] += 1
                src_counts["mapped"] += 1
            elif d["source"] in mapped_sources:
                src_counts[d["source"]] = src_counts.get(d["source"], 0) + 1
                src_counts["mapped"] += 1
            else:
                src_counts["auto"] += 1
                if d["in_active_save"]:
                    active_unloc += 1

            # Apply filters
            if entity_type and et != entity_type:
                continue
            if origin and d.get("origin") != origin:
                continue
            if manual_only or source == "manual":
                if not d["is_manual"]:
                    continue
            elif source == "auto":
                if d["is_manual"] or d["source"] != "auto":
                    continue
            elif source == "curated":
                if d["is_manual"] or d["source"] != "curated":
                    continue
            elif source == "mapped":
                if not d["is_manual"] and d["source"] not in mapped_sources:
                    continue
            if active_only and not d["in_active_save"]:
                continue
            if q_low:
                ko_low = (d.get("korean_name") or "").lower()
                if q_low not in low and q_low not in ko_low:
                    continue
            filtered.append(d)

        # 4. Sort cleanly
        if source == "auto":
            filtered.sort(
                key=lambda x: (
                    0 if x["in_active_save"] else 1,
                    "" if not (x.get("first_seen_at") or x.get("updated_at")) else "0",
                    0 if x["entity_type"] == "team" else 1,
                    x["english_name"].lower(),
                )
            )
        else:
            filtered.sort(
                key=lambda x: (
                    0 if x["in_active_save"] else 1,
                    0 if x["is_manual"] else (1 if x["source"] == "auto" else 2),
                    0 if x["entity_type"] == "team" else 1,
                    x["english_name"].lower(),
                )
            )

        total_matched = len(filtered)
        total_pages = max(1, (total_matched + page_size - 1) // page_size)
        safe_page = min(page, total_pages)
        start = (safe_page - 1) * page_size
        page_items = filtered[start : start + page_size]

    return {
        "items": page_items,
        "total_matched": total_matched,
        "page": safe_page,
        "page_size": page_size,
        "total_pages": total_pages,
        "counts": counts,
        "source_counts": src_counts,
        "active_unlocalized_count": active_unloc,
        "unlocalized_file": str(UNLOCALIZED_JSON_PATH),
    }


@app.put("/api/localization")
def api_update_localization(req: LocalizationUpdateReq):
    now_iso = datetime.now().isoformat(timespec="seconds")
    en = req.english_name.strip()
    ko = req.korean_name.strip()
    if not ko:
        raise HTTPException(status_code=400, detail="한글 표기명을 입력하세요.")
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO localization_names
               (entity_type, english_name, korean_name, origin, is_manual, source, first_seen_at, updated_at)
               VALUES (?, ?, ?, 'manual', 1, 'manual', ?, ?)
               ON CONFLICT(entity_type, english_name) DO UPDATE SET
                 korean_name = excluded.korean_name,
                 is_manual = 1,
                 source = 'manual',
                 updated_at = excluded.updated_at""",
            (req.entity_type, en, ko, now_iso, now_iso),
        )
        if req.save_to_curated:
            merge_into_curated_json(req.entity_type, {en: ko})
        qinfo = export_unlocalized_queue(conn)
    return {
        "status": "ok",
        "english_name": en,
        "korean_name": ko,
        "active_save_unlocalized": qinfo.get("active_save_unlocalized", 0),
    }


@app.get("/api/localization/unlocalized")
def api_get_unlocalized(active_only: bool = True, entity_type: Optional[str] = None):
    active = get_active_save()
    sid = active["id"] if active else None
    with get_conn() as conn:
        payload = export_unlocalized_queue(conn, save_id=sid)
    players = payload.get("players", [])
    teams = payload.get("teams", [])
    if active_only:
        players = [p for p in players if p.get("in_active_save")]
        teams = [t for t in teams if t.get("in_active_save")]
    if entity_type == "player":
        teams = []
    elif entity_type == "team":
        players = []
    return {
        "updated_at": payload.get("updated_at"),
        "file_path": str(UNLOCALIZED_JSON_PATH),
        "csv_path": str(UNLOCALIZED_CSV_PATH),
        "players": players,
        "teams": teams,
        "counts": {
            "players": len(players),
            "teams": len(teams),
            "total_all": payload.get("total_unlocalized", 0),
            "active_all": payload.get("active_save_unlocalized", 0),
        },
    }


@app.get("/api/localization/unlocalized.csv")
def api_download_unlocalized_csv(active_only: bool = True, entity_type: Optional[str] = None):
    active = get_active_save()
    sid = active["id"] if active else None
    with get_conn() as conn:
        payload = export_unlocalized_queue(conn, save_id=sid)
    players = payload.get("players", [])
    teams = payload.get("teams", [])
    if active_only:
        players = [p for p in players if p.get("in_active_save")]
        teams = [t for t in teams if t.get("in_active_save")]
    if entity_type == "player":
        teams = []
    elif entity_type == "team":
        players = []
    csv_text = build_unlocalized_csv(teams, players)
    return Response(
        content=("\ufeff" + csv_text).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="unlocalized_names.csv"'},
    )


@app.post("/api/localization/bulk")
def api_bulk_localization(req: LocalizationBulkReq):
    now_iso = datetime.now().isoformat(timespec="seconds")
    default_etype = req.entity_type if req.entity_type in ("player", "team", "league") else "player"
    # Collect (entity_type, en, ko) entries from either JSON mappings or CSV/TSV text
    grouped: Dict[str, Dict[str, str]] = {"player": {}, "team": {}, "league": {}}

    if req.mappings:
        for en, ko in req.mappings.items():
            if isinstance(en, str) and isinstance(ko, str) and en.strip() and ko.strip():
                grouped[default_etype][en.strip()] = ko.strip()

    if req.csv_text and req.csv_text.strip():
        raw_txt = req.csv_text.lstrip("\ufeff").strip()
        first_line = raw_txt.splitlines()[0] if raw_txt.splitlines() else ""
        delim = "\t" if ("\t" in first_line and "," not in first_line) else ","
        reader = csv.reader(io.StringIO(raw_txt), delimiter=delim)
        rows = [r for r in reader if any(cell.strip() for cell in r)]
        if rows:
            hdr = [c.strip().lower() for c in rows[0]]
            if "english_name" in hdr and "korean_name" in hdr:
                en_idx = hdr.index("english_name")
                ko_idx = hdr.index("korean_name")
                et_idx = hdr.index("entity_type") if "entity_type" in hdr else -1
                for r in rows[1:]:
                    if len(r) <= max(en_idx, ko_idx):
                        continue
                    en = r[en_idx].strip()
                    ko = r[ko_idx].strip()
                    if not en or not ko:
                        continue
                    et = r[et_idx].strip().lower() if (et_idx >= 0 and len(r) > et_idx and r[et_idx].strip().lower() in ("player", "team", "league")) else default_etype
                    grouped[et][en] = ko
            else:
                # Simple 2-column (english_name, korean_name) or 3-column (entity_type, english_name, korean_name)
                for r in rows:
                    if len(r) >= 3 and r[0].strip().lower() in ("player", "team", "league"):
                        et, en, ko = r[0].strip().lower(), r[1].strip(), r[2].strip()
                    elif len(r) >= 2:
                        et, en, ko = default_etype, r[0].strip(), r[1].strip()
                    else:
                        continue
                    if en and ko and en.lower() != "english_name":
                        grouped[et][en] = ko

    total_entries = sum(len(d) for d in grouped.values())
    if total_entries == 0:
        raise HTTPException(status_code=400, detail="적용할 매핑 데이터가 비어 있습니다. (korean_name이 비어 있는 행은 제외됩니다)")

    applied = 0
    curated_added = 0
    with get_conn() as conn:
        for et, items in grouped.items():
            if not items:
                continue
            for en, ko in items.items():
                conn.execute(
                    """INSERT INTO localization_names
                       (entity_type, english_name, korean_name, origin, is_manual, source, first_seen_at, updated_at)
                       VALUES (?, ?, ?, 'manual', 1, 'manual', ?, ?)
                       ON CONFLICT(entity_type, english_name) DO UPDATE SET
                         korean_name = excluded.korean_name,
                         is_manual = 1,
                         source = 'manual',
                         updated_at = excluded.updated_at""",
                    (et, en, ko, now_iso, now_iso),
                )
                applied += 1
            if req.save_to_curated:
                curated_added += merge_into_curated_json(et, items)
        qinfo = export_unlocalized_queue(conn)
    return {
        "status": "ok",
        "applied": applied,
        "curated_added": curated_added,
        "remaining_active": qinfo.get("active_save_unlocalized", 0),
        "remaining_total": qinfo.get("total_unlocalized", 0),
    }


@app.post("/api/localization/rebuild")
def api_rebuild_localization(reset_auto: bool = False):
    reload_curated_cache()
    with get_conn() as conn:
        if reset_auto:
            conn.execute("DELETE FROM localization_names WHERE is_manual = 0")
        added = sync_localization_from_db(conn)
        qinfo = export_unlocalized_queue(conn)
    return {
        "status": "ok",
        **added,
        "updated": added.get("promoted_game", 0) + added.get("promoted_curated", 0),
        "total_unlocalized": qinfo.get("total_unlocalized", 0),
        "active_save_unlocalized": qinfo.get("active_save_unlocalized", 0),
    }


# ---------- Saves & Sync ----------
@app.get("/api/saves/discover")
def api_discover_saves():
    discovered = discover_ootp_saves()
    with get_conn() as conn:
        registered = [dict(r) for r in conn.execute("SELECT * FROM saves ORDER BY is_active DESC, id DESC")]
    return {"discovered": discovered, "registered": registered}


@app.post("/api/saves/select")
def api_select_save(req: SaveSelectReq):
    try:
        save = register_or_activate_save(req.path)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    watcher.start(Path(save["path"]))
    return {"save": save, "watching": watcher.is_running}


@app.post("/api/saves/focus-team")
def api_set_focus_team(req: FocusTeamReq):
    active = _require_active_save()
    with get_conn() as conn:
        conn.execute(
            "UPDATE saves SET focus_team_id = ? WHERE id = ?",
            (req.team_id, active["id"]),
        )
        _, _, loc_t = _loc_helpers(conn)
        team = None
        if req.team_id:
            row = conn.execute(
                "SELECT team_id, name, league_id FROM teams WHERE save_id = ? AND team_id = ?",
                (active["id"], req.team_id),
            ).fetchone()
            if row:
                team = dict(row)
                team["display_name"] = loc_t(team["name"])
    return {"focus_team_id": req.team_id, "team": team}


def _flush_pending_sync_async() -> None:
    with _sync_pending_lock:
        if not _sync_pending:
            return
    threading.Thread(target=_background_sync_active, daemon=True).start()


@app.post("/api/sync")
def api_sync(include_all_leagues: bool = False):
    active = _require_active_save()
    with _sync_lock:
        result = sync_save(active["id"], include_all_leagues=include_all_leagues)
    _flush_pending_sync_async()
    return result


class RollbackReq(BaseModel):
    target_date: str
    include_target_date: bool = False
    quarantine_files: bool = False


@app.get("/api/rollback/status")
def api_rollback_status():
    active = _require_active_save()
    return get_save_rollback_status(active["id"])


@app.post("/api/rollback")
def api_rollback(req: RollbackReq):
    active = _require_active_save()
    with _sync_lock:
        try:
            result = rollback_save_to_date(
                active["id"],
                target_date=req.target_date,
                include_target_date=req.include_target_date,
                quarantine_files=req.quarantine_files,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    return result


@app.post("/api/rollback/clear-cutoff")
def api_clear_rollback_cutoff():
    active = _require_active_save()
    with _sync_lock:
        result = clear_rollback_cutoff(active["id"])
    return result


@app.post("/api/verify-exports")
def api_verify_exports(force_full: bool = Query(False)):
    active = _require_active_save()
    with _sync_lock:
        result = import_and_verify_exports(active["id"], force_full=force_full)
    _flush_pending_sync_async()
    return result


# ---------- Status & Teams ----------
@app.get("/api/health")
def api_health():
    """Ultra-lightweight liveness probe that does not touch the SQLite DB."""
    return {"ok": True, "version": get_current_version()}


@app.get("/api/update/status")
def api_update_status(force: bool = Query(False)):
    return check_for_updates(force=force)


@app.post("/api/update/check")
def api_update_check():
    return check_for_updates(force=True)


@app.get("/api/update/progress")
def api_update_progress():
    return get_apply_state()


@app.post("/api/update/apply")
def api_update_apply():
    res = apply_update_and_restart(restart=True)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("message") or "업데이트 적용 실패")
    return res


@app.get("/api/sync-check")
def api_sync_check():
    """Lightweight polling endpoint for auto-refresh checks (avoids heavy status queries)."""
    active = get_active_save()
    if not active:
        return {"active_save_id": None, "signature": "", "last_synced_at": None}
    sid = active["id"]
    with get_conn() as conn:
        g_max = conn.execute("SELECT MAX(game_id) FROM games WHERE save_id = ?", (sid,)).fetchone()[0] or 0
        e_max = conn.execute("SELECT MAX(id) FROM league_events WHERE save_id = ?", (sid,)).fetchone()[0] or 0
        m_max = conn.execute("SELECT MAX(id) FROM milestones_achieved WHERE save_id = ?", (sid,)).fetchone()[0] or 0
        f_max = conn.execute("SELECT MAX(id) FROM special_feats WHERE save_id = ?", (sid,)).fetchone()[0] or 0
    last_synced = active.get("last_synced_at") or ""
    return {
        "active_save_id": sid,
        "last_synced_at": last_synced,
        "signature": f"{last_synced}|{g_max}|{e_max}|{m_max}|{f_max}",
    }


@app.get("/api/status")
def api_status(league_id: Optional[int] = None, team_id: Optional[int] = None):
    active = get_active_save()
    if not active:
        return {"active_save": None, "watching": False, "leagues": [], "counts": {}, "settings": {}}
    sid = active["id"]
    with get_conn() as conn:
        settings = _get_settings_dict(conn)
        leagues = [
            dict(r)
            for r in conn.execute(
                """SELECT l.*,
                          (SELECT COUNT(*) FROM games g WHERE g.save_id = l.save_id AND g.league_id = l.league_id) AS game_count,
                          (SELECT COUNT(*) FROM teams t WHERE t.save_id = l.save_id AND t.league_id = l.league_id) AS team_count
                   FROM leagues l WHERE l.save_id = ?
                   ORDER BY l.tracked DESC, game_count DESC""",
                (sid,),
            )
        ]

        g_where, g_params = "save_id = ?", [sid]
        t_where, t_params = "save_id = ?", [sid]
        p_where, p_params = "save_id = ?", [sid]
        m_where, m_params = "save_id = ?", [sid]
        f_where, f_params = "save_id = ?", [sid]
        e_where, e_params = "save_id = ?", [sid]

        if league_id:
            g_where += " AND league_id = ?"; g_params.append(league_id)
            t_where += " AND league_id = ?"; t_params.append(league_id)
            p_where += " AND league_id = ?"; p_params.append(league_id)
            m_where += " AND league_id = ?"; m_params.append(league_id)
            f_where += " AND league_id = ?"; f_params.append(league_id)
            e_where += " AND league_id = ?"; e_params.append(league_id)
        if team_id:
            g_where += " AND (away_team_id = ? OR home_team_id = ?)"; g_params.extend([team_id, team_id])
            p_where += " AND current_team_id = ?"; p_params.append(team_id)
            m_where += " AND team_id = ?"; m_params.append(team_id)
            f_where += " AND team_id = ?"; f_params.append(team_id)
            e_where += " AND (primary_team_id = ? OR team_ids_json LIKE ?)"; e_params.extend([team_id, f"%{team_id}%"])

        ms_cnt = conn.execute(f"SELECT COUNT(*) FROM milestones_achieved WHERE {m_where}", m_params).fetchone()[0]
        feat_cnt = conn.execute(f"SELECT COUNT(*) FROM special_feats WHERE {f_where}", f_params).fetchone()[0]
        ev_cnt = conn.execute(f"SELECT COUNT(*) FROM league_events WHERE {e_where}", e_params).fetchone()[0]

        # Detect completed regular seasons not yet covered by Export stats
        # Prompt once postseason is finished / offseason has arrived (via world.dat date >= Nov 1,
        # latest DB activity >= Nov 1, or championship/offseason/major-award news in EN or KO)
        # and hide once the next season's games have started!
        from .tracker import _get_completed_seasons, read_save_world_info
        comp_seasons = _get_completed_seasons(conn, sid)
        latest_by_lid = {
            r["league_id"]: r["ms"]
            for r in conn.execute("SELECT league_id, MAX(season) AS ms FROM games WHERE save_id = ? GROUP BY league_id", (sid,))
        }
        g_all_game = conn.execute("SELECT MAX(game_date) FROM games WHERE save_id = ?", (sid,)).fetchone()[0]
        g_all_ev = conn.execute(
            "SELECT MAX(event_date) FROM league_events WHERE save_id = ? AND event_date IS NOT NULL AND event_date != ''",
            (sid,),
        ).fetchone()[0]
        world_date_str = None
        if active.get("path"):
            try:
                wi = read_save_world_info(Path(active["path"]))
                if wi and wi.get("world_date"):
                    world_date_str = wi["world_date"]
            except Exception:
                world_date_str = None
        global_dates = [d for d in (g_all_game, g_all_ev, world_date_str) if d]
        global_latest_activity_date = max(global_dates) if global_dates else None

        # Detect explicit postseason-end / offseason signals (English & Korean, including spaced '월드 시리즈'/'한국 시리즈')
        offseason_global_seasons: set = set()
        offseason_league_seasons: set = set()
        for r in conn.execute(
            """SELECT league_id, season, event_type, event_date, title, body
               FROM league_events
               WHERE save_id = ? AND season IS NOT NULL
                 AND (event_date IS NULL OR event_date = '' OR substr(event_date, 6, 2) >= '09')
                 AND (
                   title LIKE '%Offseason%' OR title LIKE '%오프시즌%'
                   OR title LIKE '%Winter Meetings%' OR title LIKE '%윈터 미팅%'
                   OR title LIKE '%Free Agency%' OR title LIKE '%자유계약%'
                   OR (event_type = 'championship' AND (
                       title LIKE '%World Series%' OR title LIKE '%Korean Series%'
                       OR title LIKE '%월드시리즈%' OR title LIKE '%월드 시리즈%'
                       OR title LIKE '%한국시리즈%' OR title LIKE '%한국 시리즈%'
                   ))
                   OR (event_type = 'award' AND (
                       title LIKE '%MVP%' OR body LIKE '%Most Valuable Player%'
                       OR title LIKE '%Cy Young%' OR title LIKE '%사이영상%'
                       OR title LIKE '%최우수 선수%'
                   ))
                 )""",
            (sid,),
        ):
            ev_s = int(r["season"])
            t_txt = r["title"] or ""
            if any(k in t_txt for k in ("Offseason", "오프시즌", "Winter Meetings", "윈터 미팅", "Free Agency", "자유계약")):
                offseason_global_seasons.add(ev_s)
            elif r["league_id"] is not None:
                # Ignore "advances to World Series / 월드 시리즈 진출" — only count actual finals completion or major awards
                if r["event_type"] == "championship" and any(k in t_txt for k in ("진출", "향합니다", "Move on to", "Advance to")):
                    continue
                offseason_league_seasons.add((int(r["league_id"]), ev_s))

        # Precompute latest game date & max team games for latest season per league
        # (allows late-Oct finals completion to trigger even before Nov 1 or before OOTP saves messages)
        latest_season_max_dt: Dict[Tuple[int, int], str] = {}
        latest_season_max_team_g: Dict[Tuple[int, int], int] = {}
        if latest_by_lid:
            for r in conn.execute(
                """SELECT league_id, season, MAX(game_date) AS mdt
                   FROM games WHERE save_id = ?
                   GROUP BY league_id, season""",
                (sid,),
            ):
                if r["season"] == latest_by_lid.get(r["league_id"]):
                    latest_season_max_dt[(r["league_id"], r["season"])] = r["mdt"] or ""
            for r in conn.execute(
                """SELECT league_id, season, MAX(g) AS mg FROM (
                     SELECT league_id, season, team_id, COUNT(*) AS g FROM (
                       SELECT league_id, season, away_team_id AS team_id FROM games WHERE save_id = ?
                       UNION ALL
                       SELECT league_id, season, home_team_id AS team_id FROM games WHERE save_id = ?
                     ) GROUP BY league_id, season, team_id
                   ) GROUP BY league_id, season""",
                (sid, sid),
            ):
                if r["season"] == latest_by_lid.get(r["league_id"]):
                    latest_season_max_team_g[(r["league_id"], r["season"])] = int(r["mg"] or 0)

        unverified_seasons = []
        lid_to_abbr = {l["league_id"]: (l["abbr"] or l["name"]) for l in leagues}
        for (c_lid, c_yr), (end_dt, sched_g) in sorted(comp_seasons.items(), key=lambda x: (-x[0][1], x[0][0])):
            if league_id and c_lid != league_id:
                continue
            if c_yr < latest_by_lid.get(c_lid, c_yr):
                continue
            # Check late-Oct postseason finals completion (e.g. Oct 25+ with finals-level game counts)
            ps_finals_threshold = (sched_g + 6) if sched_g <= 144 else (sched_g + 11)
            late_oct_finals_done = (
                latest_season_max_dt.get((c_lid, c_yr), "") >= f"{c_yr}-10-25"
                and latest_season_max_team_g.get((c_lid, c_yr), 0) >= ps_finals_threshold
            )
            in_offseason = (
                (global_latest_activity_date is not None and global_latest_activity_date >= f"{c_yr}-11-01")
                or (settings.get(f"offseason_detected_{sid}_{c_yr}") == "1")
                or (c_yr in offseason_global_seasons)
                or ((c_lid, c_yr) in offseason_league_seasons)
                or late_oct_finals_done
            )
            if not in_offseason:
                continue
            max_ver = int(settings.get(f"export_max_season_{sid}_{c_lid}", "0") or 0)
            if c_yr > max_ver:
                unverified_seasons.append({
                    "league_id": c_lid,
                    "league_abbr": lid_to_abbr.get(c_lid, str(c_lid)),
                    "season": c_yr,
                    "end_date": end_dt,
                    "export_max_season": max_ver,
                })

        unloc_active = conn.execute(
            """SELECT COUNT(*) FROM localization_names ln
               WHERE ln.is_manual = 0 AND ln.source = 'auto' AND (
                 (ln.entity_type = 'player' AND EXISTS (SELECT 1 FROM players p WHERE p.save_id = ? AND p.name = ln.english_name))
                 OR (ln.entity_type = 'team' AND EXISTS (SELECT 1 FROM teams t WHERE t.save_id = ? AND t.name = ln.english_name))
               )""",
            (sid, sid),
        ).fetchone()[0]

        latest_game_date = conn.execute(f"SELECT MAX(game_date) FROM games WHERE {g_where}", g_params).fetchone()[0]
        latest_event_date = conn.execute(
            f"SELECT MAX(event_date) FROM league_events WHERE {e_where} AND event_date IS NOT NULL AND event_date != ''",
            e_params,
        ).fetchone()[0]
        latest_ms_date = conn.execute(
            f"SELECT MAX(achieved_date) FROM milestones_achieved WHERE {m_where} AND achieved_date IS NOT NULL AND achieved_date != ''",
            m_params,
        ).fetchone()[0]
        scope_dates = [d for d in (latest_game_date, latest_event_date, latest_ms_date) if d]
        latest_activity_date = max(scope_dates) if scope_dates else None

        has_baseline = (
            conn.execute("SELECT 1 FROM career_baseline_batting WHERE save_id = ? LIMIT 1", (sid,)).fetchone() is not None
            or conn.execute("SELECT 1 FROM career_baseline_pitching WHERE save_id = ? LIMIT 1", (sid,)).fetchone() is not None
        )
        needs_initial_export = (not has_baseline) and (not active.get("last_export_verified_at"))
        export_files_present = False
        if needs_initial_export and active.get("path"):
            try:
                exp_dir = Path(active["path"]) / "import_export"
                export_files_present = (
                    (exp_dir / "player_batting_stats.txt").exists()
                    or (exp_dir / "player_pitching_stats.txt").exists()
                )
            except OSError:
                export_files_present = False

        # Auto-bootstrap league contexts & park factors once on existing saves after an app update
        saber_status = get_sabermetrics_status(conn, sid)
        if not saber_status["ready"]:
            try:
                sp = Path(active["path"]) if active.get("path") else None
                sync_season_park_factors(conn, sid, sp)
                compute_and_store_league_contexts(conn, sid)
                saber_status = get_sabermetrics_status(conn, sid)
            except Exception:
                pass

        counts = {
            "games": conn.execute(f"SELECT COUNT(*) FROM games WHERE {g_where}", g_params).fetchone()[0],
            "teams": conn.execute(f"SELECT COUNT(*) FROM teams WHERE {t_where}", t_params).fetchone()[0],
            "expansion_teams": conn.execute(f"SELECT COUNT(*) FROM teams WHERE {t_where} AND is_expansion = 1", t_params).fetchone()[0],
            "players": conn.execute(f"SELECT COUNT(*) FROM players WHERE {p_where}", p_params).fetchone()[0],
            "retired_players": conn.execute(f"SELECT COUNT(*) FROM players WHERE {p_where} AND is_retired = 1", p_params).fetchone()[0],
            "milestones": ms_cnt,
            "feats": feat_cnt,
            "unified_milestones": ms_cnt + feat_cnt,
            "events": ev_cnt,
            "has_baseline": has_baseline,
            "needs_initial_export": needs_initial_export,
            "export_files_present": export_files_present,
            "latest_game_date": latest_game_date,
            "latest_event_date": latest_event_date,
            "latest_activity_date": latest_activity_date,
            "global_latest_activity_date": global_latest_activity_date,
            "last_synced_at": active.get("last_synced_at"),
            "unverified_completed_seasons": unverified_seasons,
            "unlocalized_active": unloc_active,
        }
    try:
        rollback_status = get_save_rollback_status(sid)
    except Exception:
        rollback_status = None
    return {
        "active_save": active,
        "watching": watcher.is_running,
        "leagues": leagues,
        "counts": counts,
        "settings": settings,
        "rollback_status": rollback_status,
        "sabermetrics": saber_status,
    }


@app.post("/api/leagues/{league_id}/toggle")
def api_toggle_league(league_id: int, req: LeagueToggleReq):
    active = _require_active_save()
    with get_conn() as conn:
        conn.execute(
            "UPDATE leagues SET tracked = ? WHERE save_id = ? AND league_id = ?",
            (1 if req.tracked else 0, active["id"], league_id),
        )
    return {"league_id": league_id, "tracked": req.tracked}


@app.get("/api/teams")
def api_teams(league_id: Optional[int] = None):
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        _, _, loc_t = _loc_helpers(conn)
        games_by_team: Dict[int, int] = {}
        for r in conn.execute(
            "SELECT away_team_id AS tid, COUNT(*) AS cnt FROM games WHERE save_id = ? GROUP BY away_team_id",
            (sid,),
        ):
            games_by_team[r["tid"]] = games_by_team.get(r["tid"], 0) + r["cnt"]
        for r in conn.execute(
            "SELECT home_team_id AS tid, COUNT(*) AS cnt FROM games WHERE save_id = ? GROUP BY home_team_id",
            (sid,),
        ):
            games_by_team[r["tid"]] = games_by_team.get(r["tid"], 0) + r["cnt"]
        feats_by_team: Dict[int, int] = {
            r["team_id"]: r["cnt"]
            for r in conn.execute(
                "SELECT team_id, COUNT(*) AS cnt FROM special_feats WHERE save_id = ? GROUP BY team_id",
                (sid,),
            )
        }
        sql = """
            SELECT t.*, l.name AS league_name, l.abbr AS league_abbr
            FROM teams t
            LEFT JOIN leagues l ON l.save_id = t.save_id AND l.league_id = t.league_id
            WHERE t.save_id = ?
        """
        params: List[Any] = [sid]
        if league_id:
            sql += " AND t.league_id = ?"
            params.append(league_id)
        sql += " ORDER BY t.is_expansion DESC, l.name ASC, t.name ASC"
        rows = []
        for r in conn.execute(sql, params):
            d = dict(r)
            d["games_played"] = games_by_team.get(d["team_id"], 0)
            d["feats_count"] = feats_by_team.get(d["team_id"], 0)
            d["english_name"] = d["name"]
            d["name"] = loc_t(d["name"])
            rows.append(d)
    return {"teams": rows}


@app.post("/api/teams/manual")
def api_add_manual_team(req: ManualTeamReq):
    """
    Pre-registers an expansion team before its first box score exists (using a temporary
    negative team_id). Automatically merges into the real OOTP team_id on sync when a
    matching team name appears in box scores or messages.
    """
    active = _require_active_save()
    sid = active["id"]
    tname = req.name.strip()
    if not tname:
        raise HTTPException(status_code=400, detail="팀 영문명을 입력하세요.")
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT team_id FROM teams WHERE save_id = ? AND LOWER(name) = LOWER(?)",
            (sid, tname),
        ).fetchone()
        if existing:
            tid = existing["team_id"]
        else:
            min_row = conn.execute("SELECT MIN(team_id) FROM teams WHERE save_id = ?", (sid,)).fetchone()
            min_tid = min_row[0] if (min_row and min_row[0] is not None and min_row[0] < 0) else 0
            tid = min_tid - 1
            conn.execute(
                """INSERT INTO teams (save_id, team_id, league_id, name, first_seen_date, is_expansion)
                   VALUES (?, ?, ?, ?, '사전등록', 1)""",
                (sid, tid, req.league_id, tname),
            )
            sync_localization_from_db(conn)
        if req.set_as_focus:
            conn.execute("UPDATE saves SET focus_team_id = ? WHERE id = ?", (tid, sid))
    return {"status": "ok", "team_id": tid, "name": tname}


# ---------- Unified Milestones Endpoint (Career + Season + Game + History) ----------
@app.get("/api/milestones/unified")
def api_milestones_unified(
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
    season: Optional[int] = None,    # None (all) or YYYY
    scope: Optional[str] = None,     # "" | career | season | game | history
    subject: Optional[str] = None,   # "" | batting | pitching | team
    tier: Optional[str] = None,      # "" | legendary | epic | rare | common
    q: Optional[str] = None,
    watched_only: bool = False,
    limit: int = Query(250, le=600),
):
    active = _require_active_save()
    sid = active["id"]
    items: List[Dict[str, Any]] = []
    available_seasons: List[int] = []

    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        watch_ids = _get_watchlist_ids(conn, sid)
        watch_list = sorted(watch_ids)
        q_low = (q or "").strip().lower()

        s_sql = "SELECT DISTINCT season FROM games WHERE save_id = ?"
        s_params: List[Any] = [sid]
        if league_id:
            s_sql += " AND league_id = ?"; s_params.append(league_id)
        s_sql += " ORDER BY season DESC"
        available_seasons = [r[0] for r in conn.execute(s_sql, s_params) if r[0]]

        # 1. Career, Season, Streak & Postseason Milestones (including Team Season Wins & League Titles!)
        if scope in (None, "", "career", "season", "streak", "postseason", "ps_career", "ps_season", "ps_streak"):
            sql = """
                SELECT m.*, r.label, r.stat_type, r.scope, r.stat_key, r.threshold, r.tier,
                       p.name AS player_name, p.is_retired,
                       t.name AS team_name, opp.name AS opponent_name,
                       l.abbr AS league_abbr
                FROM milestones_achieved m
                JOIN milestone_rules r ON r.id = m.rule_id
                LEFT JOIN players p ON p.save_id = m.save_id AND p.player_id = m.player_id
                LEFT JOIN teams t ON t.save_id = m.save_id AND t.team_id = m.team_id
                LEFT JOIN teams opp ON opp.save_id = m.save_id AND opp.team_id = m.opponent_team_id
                LEFT JOIN leagues l ON l.save_id = m.save_id AND l.league_id = m.league_id
                WHERE m.save_id = ? AND r.visible = 1
            """
            params: List[Any] = [sid]
            if league_id:
                sql += " AND m.league_id = ?"; params.append(league_id)
            if watched_only:
                if not watch_list:
                    sql += " AND 0=1"
                else:
                    ph = ",".join("?" for _ in watch_list)
                    sql += f" AND m.player_id IN ({ph})"; params.extend(watch_list)
            elif team_id:
                if watch_list:
                    ph = ",".join("?" for _ in watch_list)
                    sql += f" AND (m.team_id = ? OR m.player_id IN ({ph}))"
                    params.append(team_id); params.extend(watch_list)
                else:
                    sql += " AND m.team_id = ?"; params.append(team_id)
            if season:
                sql += " AND m.season = ?"; params.append(season)
            if scope in ("career", "season", "streak", "ps_career", "ps_season", "ps_streak"):
                sql += " AND r.scope = ?"; params.append(scope)
            elif scope == "postseason":
                sql += " AND r.scope IN ('ps_career', 'ps_season', 'ps_streak')"
            if subject in ("batting", "pitching", "team"):
                sql += " AND r.stat_type = ?"; params.append(subject)
            if tier:
                sql += " AND r.tier = ?"; params.append(tier)
            sql += " ORDER BY m.achieved_date DESC, m.id DESC LIMIT ?"
            params.append(limit)
            for r in conn.execute(sql, params):
                d = dict(r)
                is_team_ms = (d["stat_type"] == "team" or not d["player_id"])
                tname_disp = loc_t(d["team_name"])
                pname_disp = tname_disp if is_team_ms else loc_p(d["player_name"], d["player_id"])
                opp_disp = loc_t(d["opponent_name"])
                opp_p_disp = loc_p(d.get("opponent_player_name"), d.get("opponent_player_id"))
                ctx = d.get("play_context") or ""
                if "{opp}" in ctx:
                    ctx = ctx.replace("{opp}", opp_p_disp or d.get("opponent_player_name") or "")
                lbl = d["label"]
                if (d.get("stat_key") or "").startswith("title_") and ctx.startswith("["):
                    m_sub = re.match(r"^\[(AL|NL|KBO)\]\s*(.*)$", ctx)
                    if m_sub:
                        lbl = f"{m_sub.group(1)} {lbl}"
                        ctx = m_sub.group(2)
                items.append({
                    "record_id": f"ms_{d['id']}",
                    "date": d["achieved_date"],
                    "sort_key": (d["achieved_date"], 2, d["id"]),
                    "league_abbr": d["league_abbr"] or "",
                    "scope": d["scope"],
                    "subject": d["stat_type"],
                    "tier": d["tier"] or "common",
                    "label": lbl,
                    "player_id": None if is_team_ms else d["player_id"],
                    "player_name": pname_disp,
                    "player_name_en": d["team_name"] if is_team_ms else (d["player_name"] or ""),
                    "is_retired": False if is_team_ms else bool(d["is_retired"]),
                    "team_name": tname_disp,
                    "opponent_name": opp_disp,
                    "opponent_player_name": opp_p_disp,
                    "value_text": f"{d['value_after']:,}",
                    "context": ctx,
                    "message_id": None,
                    "game_id": d["game_id"] if d.get("game_id") else None,
                })

        # 2. Single-Game Milestones & Special Feats (also shown in postseason filter if is_postseason=1)
        if scope in (None, "", "game", "postseason", "ps_game"):
            sql = """
                SELECT f.*, t.name AS team_name, opp.name AS opponent_name,
                       l.abbr AS league_abbr, p.name AS full_player_name, p.is_retired,
                       COALESCE(g.is_postseason, 0) AS is_postseason,
                       r.scope AS rule_scope
                FROM special_feats f
                LEFT JOIN milestone_rules r ON r.id = f.rule_id
                LEFT JOIN games g ON g.save_id = f.save_id AND g.game_id = f.game_id
                LEFT JOIN teams t ON t.save_id = f.save_id AND t.team_id = f.team_id
                LEFT JOIN teams opp ON opp.save_id = f.save_id AND opp.team_id = f.opponent_team_id
                LEFT JOIN leagues l ON l.save_id = f.save_id AND l.league_id = f.league_id
                LEFT JOIN players p ON p.save_id = f.save_id AND p.player_id = f.player_id
                WHERE f.save_id = ? AND COALESCE(r.visible, 1) = 1
            """
            params = [sid]
            if scope in ("postseason", "ps_game"):
                sql += " AND COALESCE(g.is_postseason, 0) = 1"
            elif scope == "game":
                sql += " AND COALESCE(g.is_postseason, 0) = 0"
            if league_id:
                sql += " AND f.league_id = ?"; params.append(league_id)
            if watched_only:
                if not watch_list:
                    sql += " AND 0=1"
                else:
                    ph = ",".join("?" for _ in watch_list)
                    sql += f" AND f.player_id IN ({ph})"; params.extend(watch_list)
            elif team_id:
                if watch_list:
                    ph = ",".join("?" for _ in watch_list)
                    sql += f" AND (f.team_id = ? OR f.player_id IN ({ph}))"
                    params.append(team_id); params.extend(watch_list)
                else:
                    sql += " AND f.team_id = ?"; params.append(team_id)
            if season:
                sql += " AND f.season = ?"; params.append(season)
            if subject in ("batting", "pitching", "team"):
                sql += " AND f.subject_type = ?"; params.append(subject)
            if tier:
                sql += " AND f.tier = ?"; params.append(tier)
            sql += " ORDER BY f.game_date DESC, f.game_id DESC LIMIT ?"
            params.append(limit)
            for r in conn.execute(sql, params):
                d = dict(r)
                raw_pname = d["full_player_name"] or d["player_name"] or ""
                is_team_feat = not d["player_id"]
                pname_disp = loc_t(d["team_name"]) if is_team_feat else loc_p(raw_pname, d["player_id"])
                tname_disp = loc_t(d["team_name"])
                opp_disp = loc_t(d["opponent_name"])
                ctx = d["summary"] or ""
                if (d.get("feat_type") or "").startswith("b2b_hr") and d.get("details_json"):
                    try:
                        dj = json.loads(d["details_json"])
                        bnames_ko = ", ".join(loc_p(x.get("name") or "", x.get("player_id")) for x in (dj.get("batters") or []))
                        if bnames_ko:
                            ctx = f"{dj.get('inning', '')} {bnames_ko} ({dj.get('count', 2)}연속 홈런)".strip()
                    except Exception:
                        pass
                if " | " in ctx:
                    left, right = ctx.split(" | ", 1)
                    extra = left.replace(d["feat_label"], "").strip()
                    ctx = f"{extra} {right}".strip() if extra else right
                if d.get("is_postseason"):
                    ctx = f"[PS] {ctx}".strip()
                items.append({
                    "record_id": f"ft_{d['id']}",
                    "date": d["game_date"],
                    "sort_key": (d["game_date"], 1, d["id"]),
                    "league_abbr": d["league_abbr"] or "",
                    "scope": "ps_game" if d.get("rule_scope") == "ps_game" else "game",
                    "subject": d.get("subject_type") or ("team" if is_team_feat else "batting"),
                    "tier": d.get("tier") or "rare",
                    "label": d["feat_label"],
                    "player_id": d["player_id"] if d["player_id"] else None,
                    "player_name": pname_disp,
                    "player_name_en": raw_pname,
                    "is_retired": bool(d.get("is_retired")),
                    "team_name": tname_disp,
                    "opponent_name": opp_disp,
                    "opponent_player_name": "",
                    "value_text": "-",
                    "context": ctx,
                    "message_id": None,
                    "game_id": d["game_id"] if d.get("game_id") else None,
                })

        # 3. History Milestones (Awards, Championships, Trades, FA, Injuries, Retirements)
        if scope in (None, "", "history"):
            known_teams = {
                r["name"].lower(): r["name"]
                for r in conn.execute("SELECT name FROM teams WHERE save_id = ?", (sid,))
            }
            player_name_to_id = _build_player_name_to_id(conn, sid)
            filter_team_en = None
            if team_id:
                trow = conn.execute(
                    "SELECT name FROM teams WHERE save_id = ? AND team_id = ?", (sid, team_id)
                ).fetchone()
                if trow:
                    filter_team_en = trow["name"]

            latest_gdate_row = conn.execute(
                "SELECT MAX(game_date) FROM games WHERE save_id = ?", (sid,)
            ).fetchone()
            default_ev_date = (latest_gdate_row[0] if (latest_gdate_row and latest_gdate_row[0]) else "2026-10-31")

            sql = """
                SELECT e.*, t.name AS team_name, p.name AS player_name, p.position AS player_pos,
                       p.is_retired, l.abbr AS league_abbr
                FROM league_events e
                LEFT JOIN teams t ON t.save_id = e.save_id AND t.team_id = e.primary_team_id
                LEFT JOIN players p ON p.save_id = e.save_id AND p.player_id = e.primary_player_id
                LEFT JOIN leagues l ON l.save_id = e.save_id AND l.league_id = e.league_id
                WHERE e.save_id = ? AND e.event_type IN ('award','championship','trade','signing','injury','retirement')
            """
            params = [sid]
            if league_id:
                sql += " AND e.league_id = ?"; params.append(league_id)
            if season:
                sql += " AND (e.season = ? OR substr(COALESCE(e.event_date, ''), 1, 4) = ?)"
                params.extend([season, str(season)])
            if watched_only:
                if not watch_list:
                    sql += " AND 0=1"
                else:
                    w_sql, w_params = _event_watch_sql(watch_list, "e.")
                    sql += f" AND {w_sql}"
                    params.extend(w_params)
            elif team_id:
                if filter_team_en:
                    t_clause = "(e.primary_team_id = ? OR e.team_ids_json LIKE ? OR e.body LIKE ?)"
                    t_params: List[Any] = [team_id, f"%{team_id}%", f"%{filter_team_en}%"]
                else:
                    t_clause = "(e.primary_team_id = ? OR e.team_ids_json LIKE ?)"
                    t_params = [team_id, f"%{team_id}%"]
                if watch_list:
                    w_sql, w_params = _event_watch_sql(watch_list, "e.")
                    sql += f" AND ({t_clause} OR {w_sql})"
                    params.extend(t_params); params.extend(w_params)
                else:
                    sql += f" AND {t_clause}"
                    params.extend(t_params)
            ev_limit = 8000 if (q_low or season or tier == "legendary" or scope == "history") else min(limit, 300)
            sql += " ORDER BY COALESCE(e.event_date, '') DESC, e.message_id DESC LIMIT ?"
            params.append(ev_limit)

            event_rules_map = {
                r["stat_key"]: dict(r)
                for r in conn.execute(
                    "SELECT stat_key, enabled, visible, tier FROM milestone_rules WHERE scope = 'season' AND (stat_key LIKE 'award_%' OR stat_key LIKE 'ps_%')"
                )
            }

            def _match_event_rule_key(ev_type: str, lbl: str, ctx_txt: str) -> Optional[str]:
                hay = f"{lbl} {ctx_txt}".lower()
                if ev_type == "championship":
                    if any(k in hay for k in ("월드 시리즈", "월드시리즈", "한국시리즈", "한국 시리즈", "world series", "korean series", "우승")):
                        if not any(k in hay for k in ("지구 우승", "디비전", "와일드카드", "챔피언십", "페넌트")):
                            return "ps_win_ws"
                    if any(k in hay for k in ("챔피언십", "페넌트", "플레이오프", "championship series", "pennant")):
                        return "ps_win_cs"
                    if any(k in hay for k in ("디비전", "준플레이오프", "division series")):
                        return "ps_win_ds"
                    if any(k in hay for k in ("와일드카드", "wild card")):
                        return "ps_win_wc"
                    if any(k in hay for k in ("포스트시즌", "진출", "지구 우승", "clinch", "playoff")):
                        return "ps_berth"
                    return None
                if ev_type == "award":
                    if any(k in hay for k in ("사이영", "cy young")):
                        return "award_cy"
                    if any(k in hay for k in ("mvp", "최우수")):
                        return "award_mvp"
                    if any(k in hay for k in ("이주의 신인", "이달의 신인", "rookie of the month", "rookie of the week")):
                        return "award_rookie_wm"
                    if any(k in hay for k in ("신인왕", "올해의 신인", "신인상", "rookie of the year", "newcomer")):
                        return "award_roy"
                    if any(k in hay for k in ("구원", "reliever")):
                        return "award_reliever"
                    if any(k in hay for k in ("올스타", "all-star", "all star")):
                        return "award_allstar"
                    if any(k in hay for k in ("수비", "글러브", "glove")):
                        return "award_defense"
                    if any(k in hay for k in ("타격상", "슬러거", "slugger", "포지션별 타격")):
                        return "award_bat_pos"
                    if any(k in hay for k in ("이주의 투수", "이달의 투수", "pitcher of the week", "pitcher of the month")):
                        return "award_pit_wm"
                    if any(k in hay for k in ("이주의", "이달의", "player of the week", "player of the month", "batter of the")):
                        return "award_bat_wm"
                return None

            for r in conn.execute(sql, params):
                d = dict(r)
                et = d["event_type"]
                if is_fluff_event(d.get("title", ""), d.get("body", "")):
                    continue
                if team_id and not watched_only:
                    ev_has_watch_pre = _event_matches_watchlist(d, watch_ids)
                    if not ev_has_watch_pre and not _event_matches_team(d, team_id, filter_team_en):
                        continue

                parsed_list: List[Dict[str, Any]] = []
                if et == "trade":
                    parsed_list.extend(
                        parse_trade_events(d, known_teams, player_name_to_id, loc_p, loc_t, default_date=default_ev_date)
                    )
                elif et == "award":
                    ev_has_watch = _event_matches_watchlist(d, watch_ids)
                    parsed_list.extend(
                        parse_award_events(
                            d, player_name_to_id, loc_p, loc_t,
                            filter_team_name_en=None if (watched_only or ev_has_watch) else filter_team_en,
                            default_date=default_ev_date,
                        )
                    )
                elif et == "championship":
                    one = parse_championship_event(d, known_teams, loc_p, loc_t, default_date=default_ev_date)
                    if one:
                        parsed_list.append(one)
                elif et == "signing":
                    one = parse_signing_event(d, loc_p, loc_t, default_date=default_ev_date)
                    if one:
                        parsed_list.append(one)
                elif et == "injury":
                    one = parse_injury_event(d, loc_p, loc_t, default_date=default_ev_date)
                    if one:
                        parsed_list.append(one)
                else:
                    # retirement
                    pos = (d.get("player_pos") or "").upper()
                    has_player = bool(d.get("primary_player_id") and d.get("player_name"))
                    if has_player:
                        ev_subj = "pitching" if pos in ("SP", "RP", "CL", "P") else "batting"
                        disp_dt, sort_dt = infer_event_date(d, default_ev_date)
                        p_disp = loc_p(d["player_name"], d["primary_player_id"])
                        t_disp = loc_t(d["team_name"])
                        ret_ctx = f"{t_disp} {p_disp} 은퇴 선언".strip()
                        parsed_list.append({
                            "record_id": f"ev_{d['message_id']}",
                            "date": disp_dt,
                            "sort_key": (sort_dt, 0, d["message_id"]),
                            "league_abbr": d["league_abbr"] or "",
                            "scope": "history",
                            "subject": ev_subj,
                            "tier": "rare",
                            "label": "은퇴",
                            "player_id": d["primary_player_id"],
                            "player_name": p_disp,
                            "player_name_en": d["player_name"],
                            "is_retired": True,
                            "team_name": t_disp,
                            "opponent_name": "",
                            "opponent_player_name": "",
                            "value_text": f"MSG#{d['message_id']}",
                            "context": ret_ctx,
                            "message_id": d["message_id"],
                        })

                for pit in parsed_list:
                    rk = _match_event_rule_key(et, pit.get("label", ""), pit.get("context", ""))
                    if rk and rk in event_rules_map:
                        er = event_rules_map[rk]
                        if not er["enabled"] or not er["visible"]:
                            continue
                        pit["tier"] = er["tier"]
                    if tier and pit["tier"] != tier:
                        continue
                    if subject and pit["subject"] != subject:
                        continue
                    pit_pid = pit.get("player_id")
                    pit_watched = bool(pit_pid and int(pit_pid) in watch_ids)
                    if watched_only and not pit_watched:
                        continue
                    if team_id and not watched_only and et == "award" and not pit_watched and filter_team_en:
                        # Keep award item only if it belongs to our team or a watched player
                        t_disp_filter = loc_t(filter_team_en)
                        if (pit.get("team_name") or "") != t_disp_filter and filter_team_en.lower() not in (pit.get("context") or "").lower():
                            continue
                    items.append(pit)

        # 4. Manual Milestones (User-added)
        m_sql = "SELECT * FROM manual_milestones WHERE save_id = ?"
        m_params: List[Any] = [sid]
        if league_id:
            m_sql += " AND (league_id IS NULL OR league_id = ?)"; m_params.append(league_id)
        if team_id and not watched_only:
            if watch_list:
                ph = ",".join("?" for _ in watch_list)
                m_sql += f" AND (team_id IS NULL OR team_id = ? OR player_id IN ({ph}))"
                m_params.append(team_id); m_params.extend(watch_list)
            else:
                m_sql += " AND (team_id IS NULL OR team_id = ?)"; m_params.append(team_id)
        elif watched_only:
            if not watch_list:
                m_sql += " AND 0=1"
            else:
                ph = ",".join("?" for _ in watch_list)
                m_sql += f" AND player_id IN ({ph})"; m_params.extend(watch_list)
        if scope:
            m_sql += " AND scope = ?"; m_params.append(scope)
        if subject:
            m_sql += " AND subject = ?"; m_params.append(subject)
        if tier:
            m_sql += " AND tier = ?"; m_params.append(tier)
        for mr in conn.execute(m_sql, m_params):
            d = dict(mr)
            items.append({
                "record_id": f"man_{d['id']}",
                "date": d["record_date"],
                "sort_key": (d["record_date"], 3, d["id"]),
                "league_abbr": "",
                "scope": d["scope"],
                "subject": d["subject"],
                "tier": d["tier"] or "common",
                "label": d["label"],
                "player_id": d["player_id"],
                "player_name": d["player_name"],
                "player_name_en": d["player_name"],
                "is_retired": False,
                "team_name": d["team_name"] or "",
                "opponent_name": d["opponent_name"] or "",
                "opponent_player_name": "",
                "value_text": "수동",
                "context": d["context"] or "",
                "message_id": None,
                "is_manual": True,
            })

        # 5. Apply User Inline Overrides (preserves edits across re-syncs!)
        overrides = {
            r["record_id"]: dict(r)
            for r in conn.execute("SELECT * FROM milestone_overrides WHERE save_id = ?", (sid,))
        }

    filtered_items: List[Dict[str, Any]] = []
    for it in items:
        ov = overrides.get(it["record_id"])
        if ov:
            if ov.get("is_hidden"):
                continue
            if ov.get("custom_date"):
                it["date"] = ov["custom_date"]
            if ov.get("custom_tier"):
                it["tier"] = ov["custom_tier"]
            if ov.get("custom_label"):
                it["label"] = ov["custom_label"]
            if ov.get("custom_context") is not None:
                it["context"] = ov["custom_context"]
            it["is_edited"] = True
        pid = it.get("player_id")
        it["is_watched"] = bool(pid and int(pid) in watch_ids)
        filtered_items.append(it)
    items = filtered_items

    if q_low:
        items = [
            it for it in items
            if q_low in (it["player_name"] or "").lower()
            or q_low in (it["player_name_en"] or "").lower()
            or q_low in (it["team_name"] or "").lower()
            or q_low in (it["label"] or "").lower()
            or q_low in (it["context"] or "").lower()
            or q_low in (it["opponent_name"] or "").lower()
        ]

    if season:
        season_prefix = f"{season}-"
        items = [it for it in items if (it.get("date") or "").startswith(season_prefix)]

    items.sort(key=lambda x: x["sort_key"], reverse=True)
    for it in items:
        it.pop("sort_key", None)
    return {"items": items[:limit], "total": len(items), "seasons": available_seasons}


@app.put("/api/milestones/override")
def api_override_milestone(req: MilestoneOverrideReq):
    active = _require_active_save()
    sid = active["id"]
    now_iso = datetime.now().isoformat(timespec="seconds")
    with get_conn() as conn:
        if req.record_id.startswith("man_"):
            mid = int(req.record_id.split("_", 1)[1])
            row = conn.execute("SELECT * FROM manual_milestones WHERE id = ? AND save_id = ?", (mid, sid)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="수동 기록을 찾을 수 없습니다.")
            conn.execute(
                """UPDATE manual_milestones
                   SET record_date = COALESCE(?, record_date),
                       tier = COALESCE(?, tier),
                       label = COALESCE(?, label),
                       context = COALESCE(?, context)
                   WHERE id = ? AND save_id = ?""",
                (req.date, req.tier, req.label, req.context, mid, sid),
            )
            return {"status": "ok", "record_id": req.record_id}

        existing = conn.execute(
            "SELECT * FROM milestone_overrides WHERE save_id = ? AND record_id = ?",
            (sid, req.record_id),
        ).fetchone()
        c_date = req.date if req.date is not None else (existing["custom_date"] if existing else None)
        c_tier = req.tier if req.tier is not None else (existing["custom_tier"] if existing else None)
        c_label = req.label if req.label is not None else (existing["custom_label"] if existing else None)
        c_ctx = req.context if req.context is not None else (existing["custom_context"] if existing else None)
        c_hid = (1 if req.is_hidden else 0) if req.is_hidden is not None else (existing["is_hidden"] if existing else 0)
        conn.execute(
            """INSERT INTO milestone_overrides
               (save_id, record_id, custom_date, custom_tier, custom_label, custom_context, is_hidden, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(save_id, record_id) DO UPDATE SET
                 custom_date = excluded.custom_date,
                 custom_tier = excluded.custom_tier,
                 custom_label = excluded.custom_label,
                 custom_context = excluded.custom_context,
                 is_hidden = excluded.is_hidden,
                 updated_at = excluded.updated_at""",
            (sid, req.record_id, c_date, c_tier, c_label, c_ctx, c_hid, now_iso),
        )
    return {"status": "ok", "record_id": req.record_id}


@app.post("/api/milestones/manual")
def api_create_manual_milestone(req: ManualMilestoneCreateReq):
    active = _require_active_save()
    sid = active["id"]
    now_iso = datetime.now().isoformat(timespec="seconds")
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO manual_milestones
               (save_id, league_id, team_id, player_id, record_date, scope, subject, tier,
                player_name, team_name, label, opponent_name, context, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                sid, req.league_id, req.team_id, req.player_id, req.record_date.strip(),
                req.scope, req.subject, req.tier, req.player_name.strip(),
                req.team_name.strip(), req.label.strip(), req.opponent_name.strip(),
                req.context.strip(), now_iso,
            ),
        )
        new_id = cur.lastrowid
    return {"status": "ok", "record_id": f"man_{new_id}"}


@app.delete("/api/milestones/record/{record_id}")
def api_delete_or_hide_milestone(record_id: str):
    active = _require_active_save()
    sid = active["id"]
    now_iso = datetime.now().isoformat(timespec="seconds")
    with get_conn() as conn:
        if record_id.startswith("man_"):
            mid = int(record_id.split("_", 1)[1])
            conn.execute("DELETE FROM manual_milestones WHERE id = ? AND save_id = ?", (mid, sid))
            return {"status": "deleted"}
        conn.execute(
            """INSERT INTO milestone_overrides (save_id, record_id, is_hidden, updated_at)
               VALUES (?, ?, 1, ?)
               ON CONFLICT(save_id, record_id) DO UPDATE SET is_hidden = 1, updated_at = excluded.updated_at""",
            (sid, record_id, now_iso),
        )
    return {"status": "hidden"}


@app.get("/api/milestones")
def api_milestones(
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
    scope: Optional[str] = None,
    stat_type: Optional[str] = None,
    q: Optional[str] = None,
    limit: int = Query(150, le=500),
):
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        sql = """
            SELECT m.*, r.label, r.stat_type, r.scope, r.stat_key, r.threshold, r.tier,
                   p.name AS player_name, p.is_retired,
                   t.name AS team_name, opp.name AS opponent_name,
                   l.abbr AS league_abbr
            FROM milestones_achieved m
            JOIN milestone_rules r ON r.id = m.rule_id
            LEFT JOIN players p ON p.save_id = m.save_id AND p.player_id = m.player_id
            LEFT JOIN teams t ON t.save_id = m.save_id AND t.team_id = m.team_id
            LEFT JOIN teams opp ON opp.save_id = m.save_id AND opp.team_id = m.opponent_team_id
            LEFT JOIN leagues l ON l.save_id = m.save_id AND l.league_id = m.league_id
            WHERE m.save_id = ?
        """
        params: List[Any] = [sid]
        if league_id:
            sql += " AND m.league_id = ?"; params.append(league_id)
        if team_id:
            sql += " AND m.team_id = ?"; params.append(team_id)
        if scope:
            sql += " AND r.scope = ?"; params.append(scope)
        if stat_type:
            sql += " AND r.stat_type = ?"; params.append(stat_type)
        if q:
            sql += " AND (p.name LIKE ? OR r.label LIKE ? OR t.name LIKE ?)"
            like = f"%{q}%"
            params.extend([like, like, like])
        sql += " ORDER BY m.achieved_date DESC, m.id DESC LIMIT ?"
        params.append(limit)
        rows = []
        for r in conn.execute(sql, params):
            d = dict(r)
            d["player_name"] = loc_p(d["player_name"])
            d["team_name"] = loc_t(d["team_name"])
            d["opponent_name"] = loc_t(d["opponent_name"])
            opp_p = loc_p(d.get("opponent_player_name"))
            if d.get("play_context") and "{opp}" in d["play_context"]:
                d["play_context"] = d["play_context"].replace("{opp}", opp_p or d.get("opponent_player_name") or "")
            rows.append(d)
    return {"milestones": rows}


# ---------- Milestone Rules CRUD ----------
@app.get("/api/milestones/rules")
def api_get_rules():
    with get_conn() as conn:
        rules = [
            dict(r)
            for r in conn.execute(
                """SELECT * FROM milestone_rules
                   ORDER BY sort_order ASC,
                            CASE scope
                              WHEN 'game' THEN 1
                              WHEN 'season' THEN 2
                              WHEN 'career' THEN 3
                              WHEN 'streak' THEN 4
                              WHEN 'ps_game' THEN 5
                              WHEN 'ps_season' THEN 6
                              WHEN 'ps_career' THEN 7
                              WHEN 'ps_streak' THEN 8
                              ELSE 9
                            END,
                            stat_type, stat_key, threshold, id"""
            )
        ]
    return {"rules": rules}


@app.post("/api/milestones/rules/reset-defaults")
def api_reset_rules_defaults():
    with get_conn() as conn:
        count = reset_milestone_rules_to_defaults(conn)
    active = get_active_save()
    if active:
        recalculate_milestones(active["id"])
    return {"status": "ok", "count": count}


@app.post("/api/milestones/rules")
def api_add_rule(req: RuleCreateReq):
    with get_conn() as conn:
        cur = conn.execute(
            """INSERT OR REPLACE INTO milestone_rules
               (stat_type, scope, stat_key, threshold, label, tier, countdown_start, group_key, enabled, visible)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1)""",
            (req.stat_type, req.scope, req.stat_key, req.threshold, req.label, req.tier, req.countdown_start, req.group_key),
        )
        rid = cur.lastrowid
    active = get_active_save()
    if active:
        recalculate_milestones(active["id"])
    return {"id": rid, "status": "ok"}


@app.post("/api/milestones/rules/bulk-visibility")
def api_bulk_rule_visibility(req: RuleBulkVisibilityReq):
    if not req.rule_ids:
        return {"status": "ok", "updated": 0}
    vis = 1 if req.visible else 0
    with get_conn() as conn:
        ph = ",".join("?" for _ in req.rule_ids)
        cur = conn.execute(
            f"UPDATE milestone_rules SET visible = ? WHERE id IN ({ph})",
            [vis] + req.rule_ids,
        )
    return {"status": "ok", "updated": cur.rowcount}


@app.post("/api/milestones/rules/generate")
def api_generate_rules(req: RuleGenerateReq):
    if req.step_val <= 0 or req.max_val < req.start_val:
        raise HTTPException(status_code=400, detail="시작값, 간격, 최대값을 올바르게 입력하세요.")
    thresholds = list(range(req.start_val, req.max_val + 1, req.step_val))
    if len(thresholds) > 30:
        raise HTTPException(status_code=400, detail="한 번에 최대 30개 단계까지만 생성할 수 있습니다.")
    tier_palette = req.tiers if req.tiers else ["common", "rare", "epic", "legendary"]
    created = 0
    with get_conn() as conn:
        n = len(thresholds)
        for idx, th in enumerate(thresholds):
            tier_idx = min(len(tier_palette) - 1, int(idx * len(tier_palette) / max(1, n)))
            tier = tier_palette[tier_idx]
            cd_start = max(1, th - req.countdown_margin) if (req.countdown_margin and req.scope in ("career", "season")) else None
            lbl = f"{req.label_prefix}{th:,}{req.label_suffix}".strip()
            conn.execute(
                """INSERT INTO milestone_rules
                   (stat_type, scope, stat_key, threshold, label, tier, countdown_start, group_key, enabled, visible)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1)
                   ON CONFLICT(stat_type, scope, stat_key, threshold) DO UPDATE SET
                     label = excluded.label,
                     tier = excluded.tier,
                     countdown_start = excluded.countdown_start,
                     enabled = 1,
                     visible = 1""",
                (req.stat_type, req.scope, req.stat_key, th, lbl, tier, cd_start, req.group_key),
            )
            created += 1
    active = get_active_save()
    if active:
        recalculate_milestones(active["id"])
    return {"status": "ok", "created": created}


@app.put("/api/milestones/rules/{rule_id}")
def api_update_rule(rule_id: int, req: RuleUpdateReq):
    need_recalc = False
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM milestone_rules WHERE id = ?", (rule_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="규칙을 찾을 수 없습니다.")
        enabled = (1 if req.enabled else 0) if req.enabled is not None else row["enabled"]
        visible = (1 if req.visible else 0) if req.visible is not None else row["visible"]
        tier = req.tier if req.tier is not None else row["tier"]
        cd_start = None if req.clear_countdown_start else (req.countdown_start if req.countdown_start is not None else row["countdown_start"])
        label = req.label if req.label is not None else row["label"]
        threshold = req.threshold if req.threshold is not None else row["threshold"]
        if enabled != row["enabled"] or threshold != row["threshold"] or tier != row["tier"] or label != row["label"]:
            need_recalc = True
        conn.execute(
            "UPDATE milestone_rules SET enabled=?, visible=?, tier=?, countdown_start=?, label=?, threshold=? WHERE id=?",
            (enabled, visible, tier, cd_start, label, threshold, rule_id),
        )
    if need_recalc:
        active = get_active_save()
        if active:
            recalculate_milestones(active["id"])
    return {"status": "ok", "id": rule_id}


@app.delete("/api/milestones/rules/{rule_id}")
def api_delete_rule(rule_id: int):
    with get_conn() as conn:
        conn.execute("DELETE FROM milestone_rules WHERE id = ?", (rule_id,))
    active = get_active_save()
    if active:
        recalculate_milestones(active["id"])
    return {"status": "deleted"}


# ---------- Countdowns & Preseason ----------
@app.get("/api/countdowns")
def api_countdowns(
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
    watched_only: bool = False,
    limit: int = Query(50, le=200),
):
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        watch_ids = _get_watchlist_ids(conn, sid)
    watch_list = sorted(watch_ids)
    if watched_only:
        rows = get_countdowns(sid, player_ids=watch_list, limit=limit) if watch_list else []
    else:
        rows = get_countdowns(
            sid,
            league_id=league_id,
            team_id=team_id,
            limit=limit,
            include_player_ids=watch_list if team_id else None,
        )
    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        for r in rows:
            r["player_name"] = loc_p(r["player_name"], r.get("player_id"))
            r["team_name"] = loc_t(r["team_name"])
            r["is_watched"] = bool(r.get("player_id") and int(r["player_id"]) in watch_ids)
    return {"countdowns": rows}


@app.get("/api/preseason-preview")
def api_preseason_preview(
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
    watched_only: bool = False,
    limit: int = Query(40, le=200),
):
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        watch_ids = _get_watchlist_ids(conn, sid)
    watch_list = sorted(watch_ids)
    rows = get_preseason_preview(
        sid,
        league_id=league_id,
        team_id=team_id,
        limit=limit * 2 if watched_only else limit,
        include_player_ids=watch_list if team_id else None,
    )
    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        out = []
        for r in rows:
            is_w = bool(r.get("player_id") and int(r["player_id"]) in watch_ids)
            if watched_only and not is_w:
                continue
            r["player_name"] = loc_p(r["player_name"], r.get("player_id"))
            r["team_name"] = loc_t(r["team_name"])
            r["is_watched"] = is_w
            out.append(r)
            if len(out) >= limit:
                break
    return {"previews": out}


@app.get("/api/feats")
def api_feats(
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
    feat_type: Optional[str] = None,
    q: Optional[str] = None,
    limit: int = Query(150, le=500),
):
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        sql = """
            SELECT f.*, t.name AS team_name, opp.name AS opponent_name,
                   l.abbr AS league_abbr, p.name AS full_player_name, p.is_retired
            FROM special_feats f
            LEFT JOIN teams t ON t.save_id = f.save_id AND t.team_id = f.team_id
            LEFT JOIN teams opp ON opp.save_id = f.save_id AND opp.team_id = f.opponent_team_id
            LEFT JOIN leagues l ON l.save_id = f.save_id AND l.league_id = f.league_id
            LEFT JOIN players p ON p.save_id = f.save_id AND p.player_id = f.player_id
            WHERE f.save_id = ?
        """
        params: List[Any] = [sid]
        if league_id:
            sql += " AND f.league_id = ?"; params.append(league_id)
        if team_id:
            sql += " AND f.team_id = ?"; params.append(team_id)
        if feat_type:
            sql += " AND f.feat_type = ?"; params.append(feat_type)
        if q:
            sql += " AND (f.summary LIKE ? OR f.player_name LIKE ? OR t.name LIKE ? OR p.name LIKE ?)"
            like = f"%{q}%"
            params.extend([like, like, like, like])
        sql += " ORDER BY f.game_date DESC, f.game_id DESC LIMIT ?"
        params.append(limit)
        rows = []
        for r in conn.execute(sql, params):
            d = dict(r)
            d["team_name"] = loc_t(d["team_name"])
            d["opponent_name"] = loc_t(d["opponent_name"])
            d["full_player_name"] = loc_p(d["full_player_name"] or d["player_name"])
            d["player_name"] = loc_p(d["player_name"])
            rows.append(d)
    return {"feats": rows}


@app.get("/api/events")
def api_events(
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
    event_type: Optional[str] = None,
    notable_only: bool = False,
    watched_only: bool = False,
    q: Optional[str] = None,
    limit: int = Query(120, le=500),
):
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        watch_ids = _get_watchlist_ids(conn, sid)
        watch_list = sorted(watch_ids)
        sql = """
            SELECT e.*, t.name AS team_name, p.name AS player_name, l.abbr AS league_abbr
            FROM league_events e
            LEFT JOIN teams t ON t.save_id = e.save_id AND t.team_id = e.primary_team_id
            LEFT JOIN players p ON p.save_id = e.save_id AND p.player_id = e.primary_player_id
            LEFT JOIN leagues l ON l.save_id = e.save_id AND l.league_id = e.league_id
            WHERE e.save_id = ?
        """
        params: List[Any] = [sid]
        if league_id:
            sql += " AND e.league_id = ?"; params.append(league_id)
        if watched_only:
            if not watch_list:
                sql += " AND 0=1"
            else:
                w_sql, w_params = _event_watch_sql(watch_list, "e.")
                sql += f" AND {w_sql}"; params.extend(w_params)
        elif team_id:
            if watch_list:
                w_sql, w_params = _event_watch_sql(watch_list, "e.")
                sql += f" AND (e.primary_team_id = ? OR e.team_ids_json LIKE ? OR {w_sql})"
                params.extend([team_id, f"%{team_id}%"]); params.extend(w_params)
            else:
                sql += " AND (e.primary_team_id = ? OR e.team_ids_json LIKE ?)"
                params.extend([team_id, f"%{team_id}%"])
        if notable_only:
            sql += " AND e.event_type IN ('award','championship','trade','signing','retirement')"
        if event_type:
            sql += " AND e.event_type = ?"; params.append(event_type)
        if q:
            sql += " AND (e.title LIKE ? OR e.body LIKE ?)"
            like = f"%{q}%"
            params.extend([like, like])
        sql += " ORDER BY COALESCE(e.event_date, '') DESC, e.message_id DESC LIMIT ?"
        params.append(limit * 3 if (notable_only or watched_only or team_id) else limit)
        rows = []
        for r in conn.execute(sql, params):
            d = dict(r)
            if notable_only and is_fluff_event(d.get("title", ""), d.get("body", "")):
                continue
            is_w = _event_matches_watchlist(d, watch_ids)
            if watched_only and not is_w:
                continue
            if team_id and not watched_only and not is_w and not _event_matches_team(d, team_id):
                continue
            d["is_watched"] = is_w
            d["team_name"] = loc_t(d["team_name"])
            d["player_name"] = loc_p(d["player_name"], d.get("primary_player_id"))
            rows.append(d)
            if len(rows) >= limit:
                break

        if watched_only or team_id:
            tc_sql = "SELECT event_type, primary_player_id, primary_team_id, player_ids_json, team_ids_json FROM league_events WHERE save_id = ?"
            tc_params: List[Any] = [sid]
            if league_id:
                tc_sql += " AND league_id = ?"; tc_params.append(league_id)
            if watched_only:
                if not watch_list:
                    tc_sql += " AND 0=1"
                else:
                    w_sql, w_params = _event_watch_sql(watch_list, "")
                    tc_sql += f" AND {w_sql}"; tc_params.extend(w_params)
            elif team_id:
                if watch_list:
                    w_sql, w_params = _event_watch_sql(watch_list, "")
                    tc_sql += f" AND (primary_team_id = ? OR team_ids_json LIKE ? OR {w_sql})"
                    tc_params.extend([team_id, f"%{team_id}%"]); tc_params.extend(w_params)
                else:
                    tc_sql += " AND (primary_team_id = ? OR team_ids_json LIKE ?)"
                    tc_params.extend([team_id, f"%{team_id}%"])
            tc_map: Dict[str, int] = {}
            for tr in conn.execute(tc_sql, tc_params):
                td = dict(tr)
                is_w = _event_matches_watchlist(td, watch_ids)
                if watched_only and not is_w:
                    continue
                if team_id and not watched_only and not is_w and not _event_matches_team(td, team_id):
                    continue
                et_k = td["event_type"]
                tc_map[et_k] = tc_map.get(et_k, 0) + 1
            type_counts = [
                {"event_type": k, "cnt": v}
                for k, v in sorted(tc_map.items(), key=lambda x: -x[1])
            ]
        else:
            tc_sql = "SELECT event_type, COUNT(*) AS cnt FROM league_events WHERE save_id = ?"
            tc_params = [sid]
            if league_id:
                tc_sql += " AND league_id = ?"; tc_params.append(league_id)
            tc_sql += " GROUP BY event_type ORDER BY cnt DESC"
            type_counts = [dict(r) for r in conn.execute(tc_sql, tc_params)]
    return {"events": rows, "type_counts": type_counts}


@app.get("/api/games/{game_id}")
def api_game_boxscore(game_id: int):
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        g = conn.execute(
            """SELECT g.*, ta.name AS away_team, th.name AS home_team,
                      l.abbr AS league_abbr, p.name AS potg_name
               FROM games g
               LEFT JOIN teams ta ON ta.save_id = g.save_id AND ta.team_id = g.away_team_id
               LEFT JOIN teams th ON th.save_id = g.save_id AND th.team_id = g.home_team_id
               LEFT JOIN leagues l ON l.save_id = g.save_id AND l.league_id = g.league_id
               LEFT JOIN players p ON p.save_id = g.save_id AND p.player_id = g.potg_player_id
               WHERE g.save_id = ? AND g.game_id = ?""",
            (sid, game_id),
        ).fetchone()
        if not g:
            raise HTTPException(status_code=404, detail="경기 기록을 찾을 수 없습니다.")
        gd = dict(g)
        gd["away_team"] = loc_t(gd["away_team"])
        gd["home_team"] = loc_t(gd["home_team"])
        gd["potg_name"] = loc_p(gd["potg_name"], gd.get("potg_player_id")) if gd.get("potg_name") else ""

        bat_rows = [
            {**dict(r), "player_name": loc_p(r["player_name"], r["player_id"])}
            for r in conn.execute(
                """SELECT gb.*, p.name AS player_name
                   FROM game_batting gb
                   LEFT JOIN players p ON p.save_id = gb.save_id AND p.player_id = gb.player_id
                   WHERE gb.save_id = ? AND gb.game_id = ?
                   ORDER BY gb.batting_order ASC, gb.is_starter DESC, gb.player_id ASC""",
                (sid, game_id),
            )
        ]
        pit_rows = [
            {**dict(r), "player_name": loc_p(r["player_name"], r["player_id"])}
            for r in conn.execute(
                """SELECT gp.*, p.name AS player_name
                   FROM game_pitching gp
                   LEFT JOIN players p ON p.save_id = gp.save_id AND p.player_id = gp.player_id
                   WHERE gp.save_id = ? AND gp.game_id = ?
                   ORDER BY gp.pitch_order ASC, gp.is_starter DESC, gp.player_id ASC""",
                (sid, game_id),
            )
        ]

        away_tid = g["away_team_id"]
        home_tid = g["home_team_id"]
        return {
            "game": gd,
            "away_batting": [r for r in bat_rows if r["team_id"] == away_tid],
            "home_batting": [r for r in bat_rows if r["team_id"] == home_tid],
            "away_pitching": [r for r in pit_rows if r["team_id"] == away_tid],
            "home_pitching": [r for r in pit_rows if r["team_id"] == home_tid],
        }


@app.get("/api/dashboard/highlights")
def api_dashboard_highlights(
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
):
    """Returns imminent career milestones, major season race counters, and recent notable highlights."""
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        watch_ids = _get_watchlist_ids(conn, sid)
    watch_list = sorted(watch_ids)
    all_cd = get_countdowns(
        sid,
        league_id=league_id,
        team_id=team_id,
        limit=80,
        include_player_ids=watch_list if team_id else None,
    )
    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        for c in all_cd:
            c["player_name"] = loc_p(c["player_name"], c.get("player_id"))
            c["team_name"] = loc_t(c["team_name"])
            c["is_watched"] = bool(c.get("player_id") and int(c["player_id"]) in watch_ids)

        imminent_career = [c for c in all_cd if c["scope"] == "career"][:9]
        # Major season milestones (200H, 30/40/50HR, 100RBI, 100R, 40SB, 180/200IP, 200K, 15/20W, 30/40SV)
        major_season = [
            c for c in all_cd
            if c["scope"] == "season" and (
                (c["stat_key"] == "h" and c["threshold"] >= 180)
                or (c["stat_key"] == "hr" and c["threshold"] >= 30)
                or (c["stat_key"] in ("rbi", "r") and c["threshold"] >= 100)
                or (c["stat_key"] == "sb" and c["threshold"] >= 40)
                or (c["stat_key"] == "ip" and c["threshold"] >= 180)
                or (c["stat_key"] == "k" and c["threshold"] >= 200)
                or (c["stat_key"] == "w" and c["threshold"] >= 15)
                or (c["stat_key"] == "sv" and c["threshold"] >= 30)
            )
        ][:6]

        # Check if the latest regular season is already completed (postseason/offseason)
        from .tracker import _get_completed_seasons
        comp_seasons = _get_completed_seasons(conn, sid)
        if league_id:
            cur_s_row = conn.execute(
                "SELECT MAX(season) AS ms FROM games WHERE save_id = ? AND league_id = ? AND is_postseason = 0",
                (sid, league_id),
            ).fetchone()
            cur_s = cur_s_row["ms"] if (cur_s_row and cur_s_row["ms"]) else 2026
            season_ended = (league_id, cur_s) in comp_seasons
        else:
            cur_s_row = conn.execute(
                "SELECT MAX(season) AS ms FROM games WHERE save_id = ? AND is_postseason = 0", (sid,)
            ).fetchone()
            cur_s = cur_s_row["ms"] if (cur_s_row and cur_s_row["ms"]) else 2026
            tracked_lids = [
                r[0] for r in conn.execute("SELECT league_id FROM leagues WHERE save_id = ? AND tracked = 1", (sid,))
            ]
            season_ended = bool(tracked_lids) and all((lid, cur_s) in comp_seasons for lid in tracked_lids)

        if season_ended:
            major_season = []

        # Mid-season fallback: only while regular season is still active
        if not season_ended and len(major_season) < 6:
            lid_f = "AND psb.league_id = ?" if league_id else ""
            tid_f = "AND p.current_team_id = ?" if team_id else ""
            params_b: List[Any] = [sid, cur_s] + ([league_id] if league_id else []) + ([team_id] if team_id else [])
            seen_keys = {(c["player_id"], c["label"]) for c in major_season}
            # Batting leaders chasing 40HR / 200H / 100RBI / 40SB
            candidates: List[Dict[str, Any]] = []
            for r in conn.execute(
                f"""SELECT psb.player_id, p.name AS pname, t.name AS tname,
                           SUM(psb.h) AS h, SUM(psb.hr) AS hr, SUM(psb.rbi) AS rbi, SUM(psb.sb) AS sb
                    FROM player_season_batting psb
                    LEFT JOIN players p ON p.save_id = psb.save_id AND p.player_id = psb.player_id
                    LEFT JOIN teams t ON t.save_id = psb.save_id AND t.team_id = p.current_team_id
                    WHERE psb.save_id = ? AND psb.season = ? AND COALESCE(p.is_retired, 0) = 0 {lid_f} {tid_f}
                    GROUP BY psb.player_id""",
                params_b,
            ):
                for sk, target, lbl, tier in (
                    ("hr", 40, "시즌 40홈런", "rare"),
                    ("h", 200, "시즌 200안타", "epic"),
                    ("rbi", 100, "시즌 100타점", "common"),
                    ("sb", 40, "시즌 40도루", "common"),
                ):
                    v = r[sk] or 0
                    if 0 < v < target and (v / target) >= 0.55 and (r["player_id"], lbl) not in seen_keys:
                        pct = round((v / target) * 100, 1)
                        candidates.append({
                            "player_id": r["player_id"], "player_name": loc_p(r["pname"]),
                            "team_name": loc_t(r["tname"]), "label": lbl, "tier": tier,
                            "current": v, "threshold": target, "remaining": target - v,
                            "progress_pct": pct, "pace_text": f"진행 {round(pct)}%",
                        })
            lid_fp = "AND psp.league_id = ?" if league_id else ""
            params_p: List[Any] = [sid, cur_s] + ([league_id] if league_id else []) + ([team_id] if team_id else [])
            for r in conn.execute(
                f"""SELECT psp.player_id, p.name AS pname, t.name AS tname,
                           SUM(psp.outs) / 3 AS ip, SUM(psp.k) AS k, SUM(psp.w) AS w, SUM(psp.sv) AS sv
                    FROM player_season_pitching psp
                    LEFT JOIN players p ON p.save_id = psp.save_id AND p.player_id = psp.player_id
                    LEFT JOIN teams t ON t.save_id = psp.save_id AND t.team_id = p.current_team_id
                    WHERE psp.save_id = ? AND psp.season = ? AND COALESCE(p.is_retired, 0) = 0 {lid_fp} {tid_f}
                    GROUP BY psp.player_id""",
                params_p,
            ):
                for sk, target, lbl, tier in (
                    ("w", 20, "시즌 20승", "epic"),
                    ("k", 200, "시즌 200탈삼진", "common"),
                    ("ip", 200, "시즌 200이닝", "rare"),
                    ("sv", 30, "시즌 30세이브", "common"),
                ):
                    v = r[sk] or 0
                    if 0 < v < target and (v / target) >= 0.55 and (r["player_id"], lbl) not in seen_keys:
                        pct = round((v / target) * 100, 1)
                        candidates.append({
                            "player_id": r["player_id"], "player_name": loc_p(r["pname"]),
                            "team_name": loc_t(r["tname"]), "label": lbl, "tier": tier,
                            "current": v, "threshold": target, "remaining": target - v,
                            "progress_pct": pct, "pace_text": f"진행 {round(pct)}%",
                        })
            candidates.sort(key=lambda x: (-x["progress_pct"], x["remaining"]))
            major_season.extend(candidates[: 6 - len(major_season)])

        active_streaks = get_active_streaks(
            sid,
            league_id=league_id,
            team_id=team_id,
            limit=9,
            include_player_ids=watch_list if team_id else None,
        )
        for s in active_streaks:
            s["player_name"] = loc_p(s["player_name"], s.get("player_id"))
            s["team_name"] = loc_t(s["team_name"])
            s["is_watched"] = bool(s.get("player_id") and int(s["player_id"]) in watch_ids)

    # Prioritize career milestone cards first (up to 9); only pad remaining slots with major season cards if needed
    career_cards = []
    seen_c = set()
    for item in imminent_career:
        k = (item["player_id"], item["label"])
        if k not in seen_c:
            seen_c.add(k)
            career_cards.append(item)
    career_cards.sort(key=lambda x: (-x["progress_pct"], x["remaining"]))

    season_fallback = []
    for item in major_season:
        k = (item["player_id"], item["label"])
        if k not in seen_c:
            seen_c.add(k)
            if "scope" not in item:
                item["scope"] = "season"
            season_fallback.append(item)
    season_fallback.sort(key=lambda x: (-x["progress_pct"], x["remaining"]))

    race_cards = (career_cards[:9] + season_fallback[: max(0, 9 - len(career_cards[:9]))])[:9]

    return {
        "imminent_career": imminent_career,
        "major_season": major_season,
        "race_cards": race_cards,
        "active_streaks": active_streaks,
    }


# ---------- Watchlist (관심선수) ----------
@app.get("/api/watchlist")
def api_get_watchlist():
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        ids = [
            int(r[0])
            for r in conn.execute(
                "SELECT player_id FROM watchlist_players WHERE save_id = ? ORDER BY created_at ASC",
                (sid,),
            )
        ]
    return {"player_ids": ids, "count": len(ids)}


@app.post("/api/watchlist/toggle")
def api_toggle_watchlist(req: WatchlistToggleReq):
    active = _require_active_save()
    sid = active["id"]
    pid = int(req.player_id)
    now_iso = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with get_conn() as conn:
        exists = conn.execute(
            "SELECT 1 FROM watchlist_players WHERE save_id = ? AND player_id = ?",
            (sid, pid),
        ).fetchone()
        if exists:
            conn.execute(
                "DELETE FROM watchlist_players WHERE save_id = ? AND player_id = ?",
                (sid, pid),
            )
            is_watched = False
        else:
            conn.execute(
                "INSERT INTO watchlist_players (save_id, player_id, created_at) VALUES (?, ?, ?)",
                (sid, pid, now_iso),
            )
            is_watched = True
        cnt = conn.execute(
            "SELECT COUNT(*) FROM watchlist_players WHERE save_id = ?",
            (sid,),
        ).fetchone()[0]
    return {"player_id": pid, "is_watched": is_watched, "count": int(cnt)}


@app.get("/api/dashboard/watchlist")
def api_dashboard_watchlist():
    """Returns dedicated dashboard summary for watched players (including other teams),
    prioritizing players closest to milestones."""
    active = _require_active_save()
    sid = active["id"]
    focus_tid = active.get("focus_team_id")

    with get_conn() as conn:
        watch_rows = conn.execute(
            "SELECT player_id, created_at FROM watchlist_players WHERE save_id = ? ORDER BY created_at ASC",
            (sid,),
        ).fetchall()
        watch_ids = [int(r["player_id"]) for r in watch_rows]
        if not watch_ids:
            return {"count": 0, "players": []}

        _, loc_p, loc_t = _loc_helpers(conn)
        ph = ",".join("?" for _ in watch_ids)

        # Player basic info
        p_meta: Dict[int, Dict[str, Any]] = {}
        for r in conn.execute(
            f"""SELECT p.player_id, p.name, p.position, p.is_retired, p.current_team_id, p.league_id,
                       t.name AS team_name, l.abbr AS league_abbr
                FROM players p
                LEFT JOIN teams t ON t.save_id = p.save_id AND t.team_id = p.current_team_id
                LEFT JOIN leagues l ON l.save_id = p.save_id AND l.league_id = p.league_id
                WHERE p.save_id = ? AND p.player_id IN ({ph})""",
            [sid] + watch_ids,
        ):
            d = dict(r)
            d["player_name"] = loc_p(d["name"], d["player_id"])
            d["team_name"] = loc_t(d["team_name"])
            p_meta[int(d["player_id"])] = d

        # Latest season batting & pitching stats per watched player
        bat_latest: Dict[int, Dict[str, Any]] = {}
        for r in conn.execute(
            f"""SELECT player_id, season,
                       SUM(g) AS g, SUM(ab) AS ab, SUM(h) AS h, SUM(doubles) AS doubles,
                       SUM(triples) AS triples, SUM(hr) AS hr, SUM(rbi) AS rbi,
                       SUM(r) AS r, SUM(bb) AS bb, SUM(hbp) AS hbp, SUM(sf) AS sf, SUM(sb) AS sb
                FROM player_season_batting
                WHERE save_id = ? AND player_id IN ({ph}) AND g > 0
                GROUP BY player_id, season
                ORDER BY season DESC""",
            [sid] + watch_ids,
        ):
            pid = int(r["player_id"])
            if pid not in bat_latest:
                bat_latest[pid] = dict(r)

        pit_latest: Dict[int, Dict[str, Any]] = {}
        for r in conn.execute(
            f"""SELECT player_id, season,
                       SUM(g) AS g, SUM(gs) AS gs, SUM(w) AS w, SUM(l) AS l,
                       SUM(sv) AS sv, SUM(hld) AS hld, SUM(outs) AS outs,
                       SUM(h) AS h, SUM(er) AS er, SUM(bb) AS bb, SUM(k) AS k
                FROM player_season_pitching
                WHERE save_id = ? AND player_id IN ({ph}) AND g > 0
                GROUP BY player_id, season
                ORDER BY season DESC""",
            [sid] + watch_ids,
        ):
            pid = int(r["player_id"])
            if pid not in pit_latest:
                pit_latest[pid] = dict(r)

        # Career totals (season summaries + baselines)
        bat_career: Dict[int, Dict[str, int]] = {}
        for r in conn.execute(
            f"""SELECT psb.player_id,
                       SUM(psb.h) + COALESCE(MAX(cb.h), 0) AS h,
                       SUM(psb.hr) + COALESCE(MAX(cb.hr), 0) AS hr,
                       SUM(psb.rbi) + COALESCE(MAX(cb.rbi), 0) AS rbi
                FROM player_season_batting psb
                LEFT JOIN career_baseline_batting cb
                  ON cb.save_id = psb.save_id AND cb.player_id = psb.player_id AND cb.league_id = psb.league_id
                WHERE psb.save_id = ? AND psb.player_id IN ({ph})
                GROUP BY psb.player_id""",
            [sid] + watch_ids,
        ):
            bat_career[int(r["player_id"])] = {"h": r["h"] or 0, "hr": r["hr"] or 0, "rbi": r["rbi"] or 0}

        pit_career: Dict[int, Dict[str, int]] = {}
        for r in conn.execute(
            f"""SELECT psp.player_id,
                       SUM(psp.w) + COALESCE(MAX(cp.w), 0) AS w,
                       SUM(psp.sv) + COALESCE(MAX(cp.sv), 0) AS sv,
                       SUM(psp.k) + COALESCE(MAX(cp.k), 0) AS k
                FROM player_season_pitching psp
                LEFT JOIN career_baseline_pitching cp
                  ON cp.save_id = psp.save_id AND cp.player_id = psp.player_id AND cp.league_id = psp.league_id
                WHERE psp.save_id = ? AND psp.player_id IN ({ph})
                GROUP BY psp.player_id""",
            [sid] + watch_ids,
        ):
            pit_career[int(r["player_id"])] = {"w": r["w"] or 0, "sv": r["sv"] or 0, "k": r["k"] or 0}

    # Imminent countdowns (single relaxed pass using is_near flag) and active streaks for watched players
    all_watch_cds = get_countdowns(sid, player_ids=watch_ids, limit=160, relax_threshold=True)
    streaks = get_active_streaks(sid, limit=40, include_player_ids=watch_ids)

    strict_by_pid: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    relaxed_by_pid: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for c in all_watch_cds:
        pid_c = int(c["player_id"])
        if c.get("is_near"):
            strict_by_pid[pid_c].append(c)
        elif c.get("scope") == "career":
            relaxed_by_pid[pid_c].append(c)
    streak_by_pid: Dict[int, Dict[str, Any]] = {}
    for s in streaks:
        pid = int(s["player_id"])
        if pid in p_meta and pid not in streak_by_pid:
            streak_by_pid[pid] = s

    def _fmt_rate3(v: Optional[float]) -> str:
        if v is None:
            return "-"
        s = f"{v:.3f}"
        return s[1:] if 0 <= v < 1 else s

    cards: List[Dict[str, Any]] = []
    for pid in watch_ids:
        meta = p_meta.get(pid)
        if not meta:
            continue
        pos = (meta.get("position") or "").upper()
        is_pitcher_pos = pos in ("SP", "RP", "CL", "P")
        bl = bat_latest.get(pid)
        pl = pit_latest.get(pid)
        use_pit = (is_pitcher_pos and pl is not None) or (pl is not None and bl is None)

        season_year = None
        season_summary = ""
        career_summary = ""
        if use_pit and pl:
            season_year = pl["season"]
            outs = pl["outs"] or 0
            ip_str = f"{outs // 3}.{outs % 3}"
            era = (pl["er"] * 27.0 / outs) if outs > 0 else 0.0
            parts = []
            if (pl["sv"] or 0) >= 3 and (pl["gs"] or 0) == 0:
                parts.append(f"{pl['sv']}SV")
            else:
                parts.append(f"{pl['w']}승 {pl['l']}패")
            parts.append(f"ERA {era:.2f}")
            parts.append(f"{ip_str}IP")
            parts.append(f"{pl['k']}K")
            season_summary = " · ".join(parts)
            pc = pit_career.get(pid, {})
            if pc:
                if (pc.get("sv") or 0) >= 20 and (pc.get("w") or 0) < 50:
                    career_summary = f"통산 {pc['sv']:,}SV · {pc['k']:,}K"
                else:
                    career_summary = f"통산 {pc['w']:,}승 · {pc['k']:,}K"
        elif bl:
            season_year = bl["season"]
            ab = bl["ab"] or 0
            h = bl["h"] or 0
            avg = h / ab if ab > 0 else None
            obp_den = ab + (bl["bb"] or 0) + (bl["hbp"] or 0) + (bl["sf"] or 0)
            obp = (h + (bl["bb"] or 0) + (bl["hbp"] or 0)) / obp_den if obp_den > 0 else None
            tb = h + (bl["doubles"] or 0) + 2 * (bl["triples"] or 0) + 3 * (bl["hr"] or 0)
            slg = tb / ab if ab > 0 else None
            ops = (obp + slg) if (obp is not None and slg is not None) else None
            season_summary = f"{_fmt_rate3(avg)} · {bl['hr']}HR · {bl['rbi']}RBI · OPS {_fmt_rate3(ops)}"
            bc = bat_career.get(pid, {})
            if bc:
                career_summary = f"통산 {bc['h']:,}H · {bc['hr']:,}HR · {bc['rbi']:,}RBI"

        s_list = strict_by_pid.get(pid, [])
        r_list = relaxed_by_pid.get(pid, [])
        best_ms = None
        is_near = False
        if s_list:
            # Prefer career imminent first, then highest progress_pct
            s_list.sort(key=lambda x: (0 if x.get("scope") == "career" else 1, -x["progress_pct"], x["remaining"]))
            best_ms = s_list[0]
            is_near = True
        elif r_list:
            r_list.sort(key=lambda x: (-x["progress_pct"], x["remaining"]))
            best_ms = r_list[0]
            is_near = False

        st_obj = streak_by_pid.get(pid)
        cur_tid = meta.get("current_team_id")
        is_other_team = bool(focus_tid and cur_tid and int(cur_tid) != int(focus_tid))

        cards.append({
            "player_id": pid,
            "player_name": meta["player_name"],
            "team_id": cur_tid,
            "team_name": meta["team_name"] or "",
            "is_other_team": is_other_team,
            "league_abbr": meta["league_abbr"] or "",
            "position": meta["position"] or "",
            "is_retired": bool(meta["is_retired"]),
            "season_year": season_year,
            "season_summary": season_summary,
            "career_summary": career_summary,
            "imminent": {
                "label": best_ms["label"],
                "scope": best_ms["scope"],
                "tier": best_ms["tier"],
                "current": best_ms["current"],
                "threshold": best_ms["threshold"],
                "remaining": best_ms["remaining"],
                "progress_pct": best_ms["progress_pct"],
                "pace_text": best_ms.get("pace_text") or "",
                "is_near": is_near,
            } if best_ms else None,
            "active_streak": {
                "label": st_obj["label"],
                "tier": st_obj["tier"],
            } if st_obj else None,
        })

    # Sort: active with near milestone first (highest progress), then active streak, then closest career goal, then retired
    def _sort_key(c: Dict[str, Any]):
        ret = 1 if c["is_retired"] else 0
        im = c["imminent"]
        has_near = 0 if (im and im["is_near"]) else 1
        has_streak = 0 if c["active_streak"] else 1
        pct = -(im["progress_pct"] if im else 0.0)
        rem = im["remaining"] if im else 999999
        return (ret, has_near, has_streak if has_near else 0, pct, rem, c["player_name"])

    cards.sort(key=_sort_key)
    return {"count": len(cards), "players": cards}


def _compute_step_milestone_bar(
    val: float,
    cmp_val: int,
    rules_list: List[tuple],
    display_val: str,
) -> Optional[Dict[str, Any]]:
    """
    Computes stepped progress for a cumulative season milestone stat.
    Example: thresholds [150, 200, 250, 300]
      - val=120 -> floor=0, ceil=150, pct=80.0, achieved=None, target=150
      - val=165 -> floor=150, ceil=200, pct=30.0, achieved=150, target=200
      - val=310 -> floor=300, ceil=300, pct=100.0, achieved=300, target=300, maxed=True
    """
    if not rules_list:
        return None
    achieved = [r for r in rules_list if cmp_val >= r[0]]
    next_rule = next((r for r in rules_list if cmp_val < r[0]), None)

    if not achieved:
        t_val, t_tier, t_lbl = next_rule
        pct = round(min(100.0, max(0.0, (val / max(1, t_val)) * 100.0)), 1)
        return {
            "value": val,
            "display": display_val,
            "floor": 0,
            "target": t_val,
            "target_tier": t_tier,
            "target_label": t_lbl,
            "achieved": None,
            "achieved_tier": None,
            "achieved_count": 0,
            "pct": pct,
            "maxed": False,
        }

    last_val, last_tier, last_lbl = achieved[-1]
    if next_rule is None:
        return {
            "value": val,
            "display": display_val,
            "floor": last_val,
            "target": last_val,
            "target_tier": last_tier,
            "target_label": last_lbl,
            "achieved": last_val,
            "achieved_tier": last_tier,
            "achieved_count": len(achieved),
            "pct": 100.0,
            "maxed": True,
        }

    t_val, t_tier, t_lbl = next_rule
    span = max(1, t_val - last_val)
    pct = round(min(100.0, max(0.0, ((val - last_val) / span) * 100.0)), 1)
    return {
        "value": val,
        "display": display_val,
        "floor": last_val,
        "target": t_val,
        "target_tier": t_tier,
        "target_label": t_lbl,
        "achieved": last_val,
        "achieved_tier": last_tier,
        "achieved_count": len(achieved),
        "pct": pct,
        "maxed": False,
    }


@app.get("/api/dashboard/team-season-milestones")
def api_dashboard_team_season_milestones(
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
):
    """
    Returns all active players on our team (`team_id` or `saves.focus_team_id`) with their
    current-season cumulative stats and stepped milestone bar metadata (split into batters & pitchers).
    """
    active = _require_active_save()
    sid = active["id"]
    target_tid = team_id or active.get("focus_team_id")

    bat_stat_defs = [
        {"key": "h", "label": "안타"},
        {"key": "hr", "label": "홈런"},
        {"key": "rbi", "label": "타점"},
        {"key": "r", "label": "득점"},
        {"key": "sb", "label": "도루"},
        {"key": "bb", "label": "볼넷"},
    ]
    pit_stat_defs = [
        {"key": "w", "label": "승"},
        {"key": "ip", "label": "이닝"},
        {"key": "k", "label": "탈삼진"},
        {"key": "sv", "label": "세이브"},
        {"key": "hld", "label": "홀드"},
    ]

    if not target_tid:
        return {
            "has_team": False,
            "team_id": None,
            "team_name": "",
            "season": None,
            "bat_cols": bat_stat_defs,
            "pit_cols": pit_stat_defs,
            "batters": [],
            "pitchers": [],
        }

    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        trow = conn.execute(
            "SELECT team_id, league_id, name FROM teams WHERE save_id = ? AND team_id = ?",
            (sid, target_tid),
        ).fetchone()
        team_name = loc_t(trow["name"]) if trow else ""
        team_lid = trow["league_id"] if (trow and trow["league_id"]) else league_id

        if team_lid:
            srow = conn.execute(
                "SELECT MAX(season) AS ms FROM games WHERE save_id = ? AND league_id = ? AND is_postseason = 0",
                (sid, team_lid),
            ).fetchone()
        else:
            srow = conn.execute(
                "SELECT MAX(season) AS ms FROM games WHERE save_id = ? AND is_postseason = 0",
                (sid,),
            ).fetchone()
        if not srow or not srow["ms"]:
            srow = conn.execute("SELECT MAX(season) AS ms FROM games WHERE save_id = ?", (sid,)).fetchone()
        cur_season = int(srow["ms"]) if (srow and srow["ms"]) else 2026

        # Load enabled season cumulative milestone rules grouped by (stat_type, stat_key)
        rules_map: Dict[tuple, List[tuple]] = defaultdict(list)
        for r in conn.execute(
            """SELECT stat_type, stat_key, threshold, tier, label
               FROM milestone_rules
               WHERE enabled = 1 AND scope = 'season'
               ORDER BY threshold ASC"""
        ):
            rules_map[(r["stat_type"], r["stat_key"])].append(
                (int(r["threshold"]), r["tier"] or "common", r["label"] or "")
            )

        active_bat_cols = [c for c in bat_stat_defs if rules_map.get(("batting", c["key"]))]
        active_pit_cols = [c for c in pit_stat_defs if rules_map.get(("pitching", c["key"]))]
        if not active_bat_cols:
            active_bat_cols = bat_stat_defs
        if not active_pit_cols:
            active_pit_cols = pit_stat_defs

        pitcher_pos = {"SP", "RP", "CL", "P", "LHP", "RHP"}

        # Batters currently on target_tid with current-season appearances
        bat_rows = conn.execute(
            """SELECT p.player_id, p.name, p.position,
                      SUM(psb.g) AS g, SUM(psb.ab) AS ab, SUM(psb.h) AS h,
                      SUM(psb.doubles) AS doubles, SUM(psb.triples) AS triples,
                      SUM(psb.hr) AS hr, SUM(psb.rbi) AS rbi, SUM(psb.r) AS r,
                      SUM(psb.sb) AS sb, SUM(psb.bb) AS bb,
                      SUM(psb.hbp) AS hbp, SUM(psb.sf) AS sf
               FROM players p
               JOIN player_season_batting psb
                 ON psb.save_id = p.save_id AND psb.player_id = p.player_id AND psb.season = ?
               WHERE p.save_id = ? AND p.current_team_id = ? AND COALESCE(p.is_retired, 0) = 0
               GROUP BY p.player_id""",
            (cur_season, sid, target_tid),
        ).fetchall()

        batters = []
        for r in bat_rows:
            pos = (r["position"] or "").upper()
            ab = int(r["ab"] or 0)
            g = int(r["g"] or 0)
            if pos in pitcher_pos and ab < 10:
                continue
            h = int(r["h"] or 0)
            d2 = int(r["doubles"] or 0)
            d3 = int(r["triples"] or 0)
            hr = int(r["hr"] or 0)
            rbi = int(r["rbi"] or 0)
            runs = int(r["r"] or 0)
            sb = int(r["sb"] or 0)
            bb = int(r["bb"] or 0)
            hbp = int(r["hbp"] or 0)
            sf = int(r["sf"] or 0)
            pa = ab + bb + hbp + sf
            if g <= 0 and pa <= 0:
                continue

            avg = (h / ab) if ab > 0 else 0.0
            obp_den = ab + bb + hbp + sf
            obp = ((h + bb + hbp) / obp_den) if obp_den > 0 else 0.0
            tb = h + d2 + 2 * d3 + 3 * hr
            slg = (tb / ab) if ab > 0 else 0.0
            ops = obp + slg

            vals = {"h": h, "hr": hr, "rbi": rbi, "r": runs, "sb": sb, "bb": bb}
            bars = {}
            for col in active_bat_cols:
                k = col["key"]
                v = vals[k]
                bars[k] = _compute_step_milestone_bar(
                    float(v), v, rules_map.get(("batting", k), []), str(v)
                )

            non_max = [b for b in bars.values() if b and not b["maxed"] and b["value"] > 0]
            max_pct = max((b["pct"] for b in non_max), default=-1.0)
            near_cnt = sum(1 for b in non_max if b["pct"] >= 80.0)
            ach_cnt = sum(int(b.get("achieved_count", 0)) for b in bars.values() if b)

            batters.append({
                "player_id": int(r["player_id"]),
                "player_name": loc_p(r["name"], int(r["player_id"])),
                "position": r["position"] or "-",
                "g": g,
                "pa": pa,
                "avg": f"{avg:.3f}".lstrip("0") if ab > 0 else ".000",
                "obp": f"{obp:.3f}".lstrip("0") if obp_den > 0 else ".000",
                "ops": f"{ops:.3f}".lstrip("0") if (ab > 0 or obp_den > 0) else ".000",
                "max_pct": max_pct,
                "near_cnt": near_cnt,
                "ach_cnt": ach_cnt,
                "bars": bars,
            })

        batters.sort(key=lambda x: (-x["max_pct"], -x["near_cnt"], -x["ach_cnt"], -x["pa"], -x["g"]))

        # Pitchers currently on target_tid with current-season appearances
        pit_rows = conn.execute(
            """SELECT p.player_id, p.name, p.position,
                      SUM(psp.g) AS g, SUM(psp.gs) AS gs, SUM(psp.w) AS w, SUM(psp.l) AS l,
                      SUM(psp.sv) AS sv, SUM(psp.hld) AS hld,
                      SUM(psp.outs) AS outs, SUM(psp.h) AS h, SUM(psp.bb) AS bb,
                      SUM(psp.er) AS er, SUM(psp.k) AS k
               FROM players p
               JOIN player_season_pitching psp
                 ON psp.save_id = p.save_id AND psp.player_id = p.player_id AND psp.season = ?
               WHERE p.save_id = ? AND p.current_team_id = ? AND COALESCE(p.is_retired, 0) = 0
               GROUP BY p.player_id""",
            (cur_season, sid, target_tid),
        ).fetchall()

        pitchers = []
        for r in pit_rows:
            pos = (r["position"] or "").upper()
            outs = int(r["outs"] or 0)
            g = int(r["g"] or 0)
            gs = int(r["gs"] or 0)
            if pos not in pitcher_pos and outs < 9:
                continue
            if g <= 0 and outs <= 0:
                continue
            w = int(r["w"] or 0)
            l = int(r["l"] or 0)
            sv = int(r["sv"] or 0)
            hld = int(r["hld"] or 0)
            k = int(r["k"] or 0)
            er = int(r["er"] or 0)
            ph = int(r["h"] or 0)
            pbb = int(r["bb"] or 0)
            ip_float = outs / 3.0
            ip_whole = outs // 3
            ip_rem = outs % 3
            ip_disp = f"{ip_whole}.{ip_rem}"
            era = (er * 27.0 / outs) if outs > 0 else 0.0
            whip = ((ph + pbb) * 3.0 / outs) if outs > 0 else 0.0
            role = "SP" if (gs >= max(1, (g + 1) // 2)) else ("CL" if sv >= 5 and gs == 0 else "RP")

            bars = {}
            for col in active_pit_cols:
                ck = col["key"]
                if ck == "ip":
                    bars[ck] = _compute_step_milestone_bar(
                        ip_float, ip_whole, rules_map.get(("pitching", "ip"), []), ip_disp
                    )
                else:
                    v = {"w": w, "k": k, "sv": sv, "hld": hld}[ck]
                    bars[ck] = _compute_step_milestone_bar(
                        float(v), v, rules_map.get(("pitching", ck), []), str(v)
                    )

            non_max = [b for b in bars.values() if b and not b["maxed"] and b["value"] > 0]
            max_pct = max((b["pct"] for b in non_max), default=-1.0)
            near_cnt = sum(1 for b in non_max if b["pct"] >= 80.0)
            ach_cnt = sum(int(b.get("achieved_count", 0)) for b in bars.values() if b)

            pitchers.append({
                "player_id": int(r["player_id"]),
                "player_name": loc_p(r["name"], int(r["player_id"])),
                "position": role,
                "g": g,
                "gs": gs,
                "outs": outs,
                "wl": f"{w}-{l}",
                "era": f"{era:.2f}" if outs > 0 else "-",
                "whip": f"{whip:.2f}" if outs > 0 else "-",
                "max_pct": max_pct,
                "near_cnt": near_cnt,
                "ach_cnt": ach_cnt,
                "bars": bars,
            })

        pitchers.sort(key=lambda x: (-x["max_pct"], -x["near_cnt"], -x["ach_cnt"], -x["outs"], -x["gs"], -x["g"]))

    return {
        "has_team": True,
        "team_id": int(target_tid),
        "team_name": team_name,
        "season": cur_season,
        "bat_cols": active_bat_cols,
        "pit_cols": active_pit_cols,
        "batters": batters,
        "pitchers": pitchers,
    }


def _build_postseason_bracket(
    conn, save_id: int, league_id: Optional[int], season: int, is_kbo: bool, loc_t
) -> Optional[Dict[str, Any]]:
    """Deterministically reconstructs MLB AL/NL tree bracket or KBO stepladder bracket from games(is_postseason=1)."""
    sql = """
        SELECT game_id, game_date, away_team_id, home_team_id, away_score, home_score
        FROM games
        WHERE save_id = ? AND season = ? AND is_postseason = 1
    """
    params: List[Any] = [save_id, season]
    if league_id:
        sql += " AND league_id = ?"; params.append(league_id)
    sql += " ORDER BY game_date ASC, game_id ASC"
    rows = conn.execute(sql, params).fetchall()
    if not rows:
        return None

    teams_en = {
        r["team_id"]: r["name"]
        for r in conn.execute("SELECT team_id, name FROM teams WHERE save_id = ?", (save_id,))
    }

    series_map: Dict[tuple, Dict[str, Any]] = {}
    for r in rows:
        a, h = r["away_team_id"], r["home_team_id"]
        pair = (min(a, h), max(a, h))
        if pair not in series_map:
            series_map[pair] = {
                "t1": pair[0], "t2": pair[1],
                "w1": 0, "w2": 0,
                "start": r["game_date"], "end": r["game_date"],
                "games": 0,
            }
        s = series_map[pair]
        s["games"] += 1
        if r["game_date"] < s["start"]:
            s["start"] = r["game_date"]
        if r["game_date"] > s["end"]:
            s["end"] = r["game_date"]
        if (r["away_score"] or 0) > (r["home_score"] or 0):
            if a == s["t1"]:
                s["w1"] += 1
            else:
                s["w2"] += 1
        elif (r["home_score"] or 0) > (r["away_score"] or 0):
            if h == s["t1"]:
                s["w1"] += 1
            else:
                s["w2"] += 1

    all_series = []
    for s in series_map.values():
        t1_en = teams_en.get(s["t1"], str(s["t1"]))
        t2_en = teams_en.get(s["t2"], str(s["t2"]))
        winner_id = s["t1"] if s["w1"] >= s["w2"] else s["t2"]
        loser_id = s["t2"] if winner_id == s["t1"] else s["t1"]
        all_series.append({
            "t1": s["t1"], "t2": s["t2"],
            "t1_en": t1_en, "t2_en": t2_en,
            "t1_name": loc_t(t1_en), "t2_name": loc_t(t2_en),
            "w1": s["w1"], "w2": s["w2"],
            "winner_id": winner_id,
            "winner_name": loc_t(teams_en.get(winner_id, str(winner_id))),
            "loser_name": loc_t(teams_en.get(loser_id, str(loser_id))),
            "score": f"{max(s['w1'], s['w2'])}-{min(s['w1'], s['w2'])}",
            "start": s["start"], "end": s["end"],
            "games": s["games"],
        })
    all_series.sort(key=lambda x: (x["start"], x["end"]))

    # KBO stepladder format (4 rounds: WC -> Semi-PO -> PO -> KS)
    if is_kbo or len(all_series) <= 5:
        round_names_map = {
            4: ["와일드카드 결정전", "준플레이오프", "플레이오프", "한국시리즈"],
            3: ["준플레이오프", "플레이오프", "한국시리즈"],
            2: ["플레이오프", "한국시리즈"],
            1: ["한국시리즈"],
        }
        rnames = round_names_map.get(len(all_series), [f"{i+1}라운드" for i in range(len(all_series))])
        steps = []
        for idx, ser in enumerate(all_series):
            steps.append({**ser, "round": rnames[idx] if idx < len(rnames) else f"라운드 {idx+1}"})
        final = steps[-1]
        return {
            "format": "kbo_ladder",
            "season": season,
            "champion": final["winner_name"],
            "runner_up": final["loser_name"],
            "final_score": final["score"],
            "steps": steps,
        }

    # MLB symmetric AL / NL tree bracket (WC -> DS -> LCS -> WS)
    al_set = {x.lower() for x in MLB_AL_TEAMS}
    nl_set = {x.lower() for x in MLB_NL_TEAMS}

    def _team_sub(en_name: str) -> str:
        low = (en_name or "").lower()
        if low in al_set:
            return "AL"
        if low in nl_set:
            return "NL"
        return ""

    # Identify World Series (latest series where teams are from opposite subleagues, or latest overall)
    ws = None
    for ser in reversed(all_series):
        s1, s2 = _team_sub(ser["t1_en"]), _team_sub(ser["t2_en"])
        if s1 and s2 and s1 != s2:
            ws = ser
            break
    if not ws:
        ws = all_series[-1]

    used = {id(ws)}

    def _find_prev_won_by(tid: int, before_start: str) -> Optional[Dict[str, Any]]:
        cands = [
            ser for ser in all_series
            if id(ser) not in used and ser["winner_id"] == tid and ser["start"] <= before_start
        ]
        if not cands:
            return None
        chosen = cands[-1]
        used.add(id(chosen))
        return chosen

    # Split WS teams into AL and NL
    ws_s1 = _team_sub(ws["t1_en"])
    if ws_s1 == "NL":
        al_ws_tid, nl_ws_tid = ws["t2"], ws["t1"]
    else:
        al_ws_tid, nl_ws_tid = ws["t1"], ws["t2"]

    def _build_side(champ_tid: int) -> Dict[str, Any]:
        lcs = _find_prev_won_by(champ_tid, ws["start"])
        ds_list: List[Optional[Dict[str, Any]]] = []
        wc_list: List[Optional[Dict[str, Any]]] = []
        if lcs:
            for tid in (lcs["t1"], lcs["t2"]):
                ds = _find_prev_won_by(tid, lcs["start"])
                ds_list.append(ds)
                if ds:
                    wc = _find_prev_won_by(ds["t1"], ds["start"]) or _find_prev_won_by(ds["t2"], ds["start"])
                    wc_list.append(wc)
                else:
                    wc_list.append(None)
        return {"lcs": lcs, "ds": ds_list, "wc": wc_list}

    al_side = _build_side(al_ws_tid)
    nl_side = _build_side(nl_ws_tid)

    return {
        "format": "mlb_tree",
        "season": season,
        "champion": ws["winner_name"],
        "runner_up": ws["loser_name"],
        "final_score": ws["score"],
        "ws": ws,
        "al": al_side,
        "nl": nl_side,
    }


@app.get("/api/almanac")
def api_almanac(
    league_id: Optional[int] = None,
):
    """Returns Category-based Multi-Season Almanac archive: champions, major awards, all-star, batting/pitching titles, position awards, and highlights across all seasons."""
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)

        s_sql = "SELECT DISTINCT season FROM games WHERE save_id = ?"
        s_params: List[Any] = [sid]
        if league_id:
            s_sql += " AND league_id = ?"; s_params.append(league_id)
        s_sql += " ORDER BY season DESC"
        seasons = [r[0] for r in conn.execute(s_sql, s_params) if r[0]]
        if not seasons:
            return {"seasons": [], "league_abbr": "", "categories": {}}

        league_abbr = ""
        if league_id:
            lr = conn.execute(
                "SELECT abbr, name FROM leagues WHERE save_id = ? AND league_id = ?", (sid, league_id)
            ).fetchone()
            if lr:
                league_abbr = lr["abbr"] or lr["name"] or ""

        known_teams = {
            r["name"].lower(): r["name"]
            for r in conn.execute("SELECT name FROM teams WHERE save_id = ?", (sid,))
            if r["name"]
        }
        player_name_to_id = _build_player_name_to_id(conn, sid)

        champions_by_yr: Dict[int, List[Dict[str, Any]]] = {yr: [] for yr in seasons}
        major_by_yr: Dict[int, List[Dict[str, Any]]] = {yr: [] for yr in seasons}
        pos_by_yr: Dict[int, List[Dict[str, Any]]] = {yr: [] for yr in seasons}
        allstar_by_yr: Dict[int, Dict[str, Any]] = {yr: {"games": [], "rosters": []} for yr in seasons}
        titles_bat_by_yr: Dict[int, List[Dict[str, Any]]] = {yr: [] for yr in seasons}
        titles_pit_by_yr: Dict[int, List[Dict[str, Any]]] = {yr: [] for yr in seasons}
        highlights_by_yr: Dict[int, List[Dict[str, Any]]] = {yr: [] for yr in seasons}

        # 1. Champions, Major Awards, Position Awards, All-Star — STRICTLY filtered to tracked league_id (NO NULL leak!)
        ev_sql = """
            SELECT e.*, p.name AS player_name, p.position AS player_pos, p.is_retired,
                   t.name AS team_name, l.abbr AS league_abbr
            FROM league_events e
            LEFT JOIN players p ON p.save_id = e.save_id AND p.player_id = e.primary_player_id
            LEFT JOIN teams t ON t.save_id = e.save_id AND t.team_id = e.primary_team_id
            LEFT JOIN leagues l ON l.save_id = e.save_id AND l.league_id = e.league_id
            WHERE e.save_id = ? AND e.event_type IN ('championship', 'award')
        """
        ev_params: List[Any] = [sid]
        if league_id:
            ev_sql += " AND e.league_id = ?"; ev_params.append(league_id)
        else:
            ev_sql += " AND e.league_id IN (SELECT league_id FROM leagues WHERE save_id = ? AND tracked = 1)"
            ev_params.append(sid)
        ev_sql += " ORDER BY COALESCE(e.event_date, '') DESC, e.message_id DESC"

        seen_ch = set()
        seen_aw = set()
        seen_as_game = set()
        seen_as_roster = set()
        detected_award_names: Dict[str, Dict[str, str]] = {}

        for r in conn.execute(ev_sql, ev_params):
            ev = dict(r)
            yr = ev.get("season")
            if yr not in champions_by_yr:
                continue

            if ev["event_type"] == "championship":
                parsed = parse_championship_event(ev, known_teams, loc_p, loc_t)
                if parsed:
                    dk = (yr, parsed["label"], parsed["team_name"])
                    if dk not in seen_ch:
                        seen_ch.add(dk)
                        champions_by_yr[yr].append(parsed)
            elif ev["event_type"] == "award":
                # Check All-Star events first
                as_item = parse_all_star_event(ev, player_name_to_id, loc_p, loc_t)
                if as_item:
                    if as_item["kind"] == "game":
                        gk = (yr, as_item["winner"], as_item["score"], as_item["mvp_name"])
                        if gk not in seen_as_game:
                            seen_as_game.add(gk)
                            allstar_by_yr[yr]["games"].append(as_item)
                    elif as_item["kind"] == "roster":
                        rk = (yr, as_item["subleague"])
                        if rk not in seen_as_roster:
                            seen_as_roster.add(rk)
                            allstar_by_yr[yr]["rosters"].append(as_item)
                    continue

                t_low = (ev.get("title") or "").lower()
                if "player of the week" in t_low or "of the month" in t_low:
                    continue
                for a in parse_award_events(ev, player_name_to_id, loc_p, loc_t):
                    lbl = a["label"]
                    if "이주의 선수" in lbl or "이달의" in lbl or "올스타전" in lbl:
                        continue
                    dk = (yr, lbl, a["player_name"])
                    if dk in seen_aw:
                        continue
                    aw_sub = a.get("subleague") or (league_abbr if "KBO" in league_abbr.upper() else "")
                    aw_slot = a.get("award_slot") or ""
                    aw_disp = a.get("award_display_name") or ""
                    if "글러브" in lbl or "스틱" in lbl or aw_slot in ("pos_defense", "pos_offense"):
                        seen_aw.add(dk)
                        pos_by_yr[yr].append(a)
                        if aw_sub and aw_slot and aw_disp:
                            detected_award_names.setdefault(aw_sub, {}).setdefault(aw_slot, aw_disp)
                    elif any(k in lbl for k in ("MVP", "사이영", "신인왕", "최고 구원", "최고 투수", "명예의 전당")):
                        ctx_txt = a.get("context") or ""
                        # Season-end major awards carry voting results (1위표/만장일치/포인트) or HOF
                        if "명예의 전당" in lbl or any(v in ctx_txt for v in ("1위표", "만장일치", "포인트")):
                            seen_aw.add(dk)
                            major_by_yr[yr].append(a)
                            if aw_sub and aw_slot and aw_disp:
                                detected_award_names.setdefault(aw_sub, {}).setdefault(aw_slot, aw_disp)

        # Sort champions inside each season: WS/KS first, then LCS, then DS/PO
        def _champ_rank(lbl: str) -> int:
            if "월드시리즈" in lbl or "한국시리즈" in lbl:
                return 0
            if "챔피언십" in lbl:
                return 1
            if "디비전" in lbl:
                return 2
            return 3
        for yr in seasons:
            champions_by_yr[yr].sort(key=lambda c: (_champ_rank(c["label"]), c["team_name"]))

        # Sort major awards cleanly: MVP -> Cy Young / Top Pitcher -> ROY -> Reliever -> HOF
        def _aw_rank(lbl: str) -> int:
            if "MVP" in lbl:
                return 0
            if "사이영" in lbl or "최고 투수" in lbl:
                return 1
            if "신인왕" in lbl:
                return 2
            if "구원" in lbl:
                return 3
            return 4
        for yr in seasons:
            major_by_yr[yr].sort(key=lambda a: (_aw_rank(a["label"]), a["label"]))

        # 2. Season League Titles, Triple Crowns, and HR-SB Clubs across all seasons
        t_sql = """
            SELECT m.*, r.label, r.stat_type, r.stat_key, r.tier,
                   p.name AS player_name, t.name AS team_name
            FROM milestones_achieved m
            JOIN milestone_rules r ON r.id = m.rule_id
            LEFT JOIN players p ON p.save_id = m.save_id AND p.player_id = m.player_id
            LEFT JOIN teams t ON t.save_id = m.save_id AND t.team_id = m.team_id
            WHERE m.save_id = ?
              AND (r.stat_key LIKE 'title_%' OR r.stat_key LIKE 'triple_crown_%' OR r.stat_key = 'club_hr_sb')
        """
        t_params: List[Any] = [sid]
        if league_id:
            t_sql += " AND m.league_id = ?"; t_params.append(league_id)
        t_sql += " ORDER BY m.season DESC, r.stat_type ASC, r.id ASC"

        for r in conn.execute(t_sql, t_params):
            d = dict(r)
            yr = d["season"]
            if yr not in titles_bat_by_yr:
                continue
            ctx = d.get("play_context") or ""
            lbl = d["label"]
            m_sub = re.match(r"^\[(AL|NL|KBO)\]\s*(.*)$", ctx)
            sub = ""
            if m_sub:
                sub = m_sub.group(1)
                ctx = m_sub.group(2)
                lbl = f"{sub} {lbl}"
            entry = {
                "season": yr,
                "date": d.get("achieved_date") or "",
                "player_id": d["player_id"],
                "player_name": loc_p(d["player_name"], d["player_id"]),
                "team_name": loc_t(d["team_name"]),
                "label": lbl,
                "base_label": d["label"],
                "stat_key": d["stat_key"],
                "subleague": sub,
                "tier": d["tier"],
                "context": ctx,
            }
            if d["stat_key"] == "club_hr_sb" or d["stat_key"].startswith("triple_crown_"):
                highlights_by_yr[yr].append(entry)
                if d["stat_key"] == "triple_crown_batting":
                    titles_bat_by_yr[yr].append(entry)
                elif d["stat_key"] == "triple_crown_pitching":
                    titles_pit_by_yr[yr].append(entry)
            elif d["stat_type"] == "batting":
                titles_bat_by_yr[yr].append(entry)
            else:
                titles_pit_by_yr[yr].append(entry)

        # 3. Legendary & Epic Highlights (Milestones + Special Feats) across all seasons
        hl_sql = """
            SELECT m.season, m.achieved_date AS dt, r.tier, r.scope, r.label, m.player_id,
                   p.name AS player_name, t.name AS team_name, m.play_context AS ctx, m.game_id
            FROM milestones_achieved m
            JOIN milestone_rules r ON r.id = m.rule_id
            LEFT JOIN players p ON p.save_id = m.save_id AND p.player_id = m.player_id
            LEFT JOIN teams t ON t.save_id = m.save_id AND t.team_id = m.team_id
            WHERE m.save_id = ? AND r.tier IN ('legendary', 'epic')
              AND r.stat_key NOT LIKE 'title_%' AND r.stat_key NOT LIKE 'triple_crown_%' AND r.stat_key != 'club_hr_sb'
              AND r.visible = 1
        """
        hl_params: List[Any] = [sid]
        if league_id:
            hl_sql += " AND m.league_id = ?"; hl_params.append(league_id)
        hl_sql += " ORDER BY m.season DESC, CASE r.tier WHEN 'legendary' THEN 0 ELSE 1 END, m.achieved_date DESC"
        for r in conn.execute(hl_sql, hl_params):
            d = dict(r)
            yr = d["season"]
            if yr not in highlights_by_yr or len(highlights_by_yr[yr]) >= 20:
                continue
            highlights_by_yr[yr].append({
                "season": yr,
                "date": d["dt"],
                "tier": d["tier"],
                "scope": d["scope"],
                "label": d["label"],
                "player_id": d["player_id"],
                "player_name": loc_p(d["player_name"], d["player_id"]) if d["player_id"] else loc_t(d["team_name"]),
                "team_name": loc_t(d["team_name"]),
                "context": d["ctx"] or "",
                "game_id": d["game_id"],
            })

        ft_sql = """
            SELECT f.season, f.game_date AS dt, f.tier, f.feat_label AS label, f.player_id,
                   COALESCE(p.name, f.player_name) AS player_name, t.name AS team_name, f.summary AS ctx, f.game_id
            FROM special_feats f
            LEFT JOIN milestone_rules r ON r.id = f.rule_id
            LEFT JOIN players p ON p.save_id = f.save_id AND p.player_id = f.player_id
            LEFT JOIN teams t ON t.save_id = f.save_id AND t.team_id = f.team_id
            WHERE f.save_id = ? AND f.tier IN ('legendary', 'epic') AND COALESCE(r.visible, 1) = 1
        """
        ft_params: List[Any] = [sid]
        if league_id:
            ft_sql += " AND f.league_id = ?"; ft_params.append(league_id)
        ft_sql += " ORDER BY f.season DESC, CASE f.tier WHEN 'legendary' THEN 0 ELSE 1 END, f.game_date DESC"
        for r in conn.execute(ft_sql, ft_params):
            d = dict(r)
            yr = d["season"]
            if yr not in highlights_by_yr or len(highlights_by_yr[yr]) >= 30:
                continue
            highlights_by_yr[yr].append({
                "season": yr,
                "date": d["dt"],
                "tier": d["tier"],
                "scope": "game",
                "label": d["label"],
                "player_id": d["player_id"] or None,
                "player_name": loc_p(d["player_name"], d["player_id"]) if d["player_id"] else loc_t(d["team_name"]),
                "team_name": loc_t(d["team_name"]),
                "context": d["ctx"] or "",
                "game_id": d["game_id"],
            })

        for yr in seasons:
            highlights_by_yr[yr].sort(key=lambda x: (0 if x.get("tier") == "legendary" else 1, x.get("date") or ""))

        is_kbo = "KBO" in league_abbr.upper()
        brackets_by_yr = {
            str(yr): _build_postseason_bracket(conn, sid, league_id, yr, is_kbo, loc_t)
            for yr in seasons
        }
        # Fallback: if a past season's WS/KS championship message was missed or overwritten in OOTP's
        # message ring buffer, synthesize the champion entry from the postseason bracket game results.
        final_label = "한국시리즈 우승" if is_kbo else "월드시리즈 우승"
        for yr in seasons:
            has_final = any(
                ("월드시리즈" in (c.get("label") or "") or "한국시리즈" in (c.get("label") or ""))
                for c in champions_by_yr[yr]
            )
            if not has_final:
                br = brackets_by_yr.get(str(yr)) or {}
                br_champ = br.get("champion")
                if br_champ:
                    br_score = br.get("final_score") or ""
                    br_ru = br.get("runner_up") or ""
                    ctx_parts = [final_label]
                    if br_score:
                        ctx_parts.append(f"시리즈 {br_score}")
                    if br_ru:
                        ctx_parts.append(f"상대: {br_ru}")
                    ws_info = br.get("ws") or {}
                    champions_by_yr[yr].insert(0, {
                        "record_id": f"br_champ_{yr}",
                        "date": ws_info.get("end") or f"{yr}-10-31",
                        "league_abbr": league_abbr,
                        "scope": "history",
                        "subject": "team",
                        "tier": "legendary",
                        "label": final_label,
                        "player_id": None,
                        "player_name": br_champ,
                        "team_name": br_champ,
                        "context": " · ".join(ctx_parts),
                        "message_id": None,
                    })

    return {
        "seasons": seasons,
        "league_abbr": league_abbr,
        "award_names": detected_award_names,
        "categories": {
            "champions": {str(yr): champions_by_yr[yr] for yr in seasons},
            "brackets": brackets_by_yr,
            "major_awards": {str(yr): major_by_yr[yr] for yr in seasons},
            "all_star": {str(yr): allstar_by_yr[yr] for yr in seasons},
            "titles_batting": {str(yr): titles_bat_by_yr[yr] for yr in seasons},
            "titles_pitching": {str(yr): titles_pit_by_yr[yr] for yr in seasons},
            "pos_awards": {str(yr): pos_by_yr[yr] for yr in seasons},
            "highlights": {str(yr): highlights_by_yr[yr] for yr in seasons},
        },
    }


@app.get("/api/events/{message_id}")
def api_event_detail(message_id: int):
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        r = conn.execute(
            """SELECT e.*, t.name AS team_name, p.name AS player_name, l.abbr AS league_abbr
               FROM league_events e
               LEFT JOIN teams t ON t.save_id = e.save_id AND t.team_id = e.primary_team_id
               LEFT JOIN players p ON p.save_id = e.save_id AND p.player_id = e.primary_player_id
               LEFT JOIN leagues l ON l.save_id = e.save_id AND l.league_id = e.league_id
               WHERE e.save_id = ? AND e.message_id = ?""",
            (sid, message_id),
        ).fetchone()
        if not r:
            raise HTTPException(status_code=404, detail="소식을 찾을 수 없습니다.")
        d = dict(r)
        d["team_name"] = loc_t(d["team_name"])
        d["player_name"] = loc_p(d["player_name"])
    return {"event": d}


# ---------- Players DB ----------
@app.get("/api/players")
def api_players(
    league_id: Optional[int] = None,
    team_id: Optional[int] = None,
    q: Optional[str] = None,
    retired_only: bool = False,
    watched_only: bool = False,
    limit: int = Query(150, le=300),
):
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        watch_ids = _get_watchlist_ids(conn, sid)
        sql = """
            SELECT p.*, t.name AS team_name, l.abbr AS league_abbr
            FROM players p
            LEFT JOIN teams t ON t.save_id = p.save_id AND t.team_id = p.current_team_id
            LEFT JOIN leagues l ON l.save_id = p.save_id AND l.league_id = p.league_id
            WHERE p.save_id = ?
        """
        params: List[Any] = [sid]
        if watched_only:
            if not watch_ids:
                return {"players": []}
            ph = ",".join("?" for _ in watch_ids)
            sql += f" AND p.player_id IN ({ph})"
            params.extend(sorted(watch_ids))
        else:
            if league_id:
                sql += " AND p.league_id = ?"; params.append(league_id)
            if team_id:
                sql += " AND p.current_team_id = ?"; params.append(team_id)
        if retired_only:
            sql += " AND p.is_retired = 1"

        q_low = (q or "").strip().lower()
        candidates: List[Dict[str, Any]] = []
        for r in conn.execute(sql, params):
            d = dict(r)
            raw_team = d["team_name"] or ""
            d["english_name"] = d["name"] or ""
            d["name"] = loc_p(d["english_name"], d["player_id"])
            d["team_name"] = loc_t(raw_team)
            if q_low:
                if (
                    q_low not in d["name"].lower()
                    and q_low not in d["english_name"].lower()
                    and q_low not in (d["team_name"] or "").lower()
                    and q_low not in raw_team.lower()
                    and q_low != str(d["player_id"])
                ):
                    continue
            candidates.append(d)

        if not candidates:
            return {"players": []}

        # Batch-aggregate stats using materialized player_season_* tables (100x faster than scanning game_batting)
        from .tracker import _ensure_season_summaries
        _ensure_season_summaries(conn, sid)

        use_pid_filter = len(candidates) <= 400
        pid_list = list({int(c["player_id"]) for c in candidates}) if use_pid_filter else []
        lid_clause = " AND league_id = ?" if (league_id and not watched_only) else ""
        lid_params: List[Any] = [league_id] if (league_id and not watched_only) else []

        def _in_clause(col: str) -> tuple[str, List[Any]]:
            if not use_pid_filter:
                return "", []
            ph = ",".join("?" for _ in pid_list)
            return f" AND {col} IN ({ph})", pid_list

        bat_map: Dict[tuple[int, int], tuple[int, int]] = {}
        in_c, in_p = _in_clause("player_id")
        for r in conn.execute(
            f"""
            SELECT player_id, league_id, SUM(h) AS h, SUM(hr) AS hr
            FROM player_season_batting
            WHERE save_id = ?{lid_clause}{in_c}
            GROUP BY player_id, league_id
            """,
            [sid] + lid_params + in_p,
        ):
            bat_map[(r["player_id"], r["league_id"])] = (r["h"] or 0, r["hr"] or 0)

        for r in conn.execute(
            f"""
            SELECT player_id, league_id, SUM(h) AS h, SUM(hr) AS hr
            FROM career_baseline_batting
            WHERE save_id = ?{lid_clause}{in_c}
            GROUP BY player_id, league_id
            """,
            [sid] + lid_params + in_p,
        ):
            k = (r["player_id"], r["league_id"])
            ph, phr = bat_map.get(k, (0, 0))
            bat_map[k] = (ph + (r["h"] or 0), phr + (r["hr"] or 0))

        pit_map: Dict[tuple[int, int], tuple[int, int]] = {}
        for r in conn.execute(
            f"""
            SELECT player_id, league_id, SUM(w) AS w, SUM(k) AS k
            FROM player_season_pitching
            WHERE save_id = ?{lid_clause}{in_c}
            GROUP BY player_id, league_id
            """,
            [sid] + lid_params + in_p,
        ):
            pit_map[(r["player_id"], r["league_id"])] = (r["w"] or 0, r["k"] or 0)

        in_c, in_p = _in_clause("player_id")
        for r in conn.execute(
            f"""
            SELECT player_id, league_id, SUM(w) AS w, SUM(k) AS k
            FROM career_baseline_pitching
            WHERE save_id = ?{lid_clause}{in_c}
            GROUP BY player_id, league_id
            """,
            [sid] + lid_params + in_p,
        ):
            k = (r["player_id"], r["league_id"])
            pw, pk = pit_map.get(k, (0, 0))
            pit_map[k] = (pw + (r["w"] or 0), pk + (r["k"] or 0))

        ms_map: Dict[tuple[int, int], int] = {}
        for r in conn.execute(
            f"""
            SELECT player_id, league_id, COUNT(*) AS cnt
            FROM milestones_achieved
            WHERE save_id = ?{lid_clause}{in_c}
            GROUP BY player_id, league_id
            """,
            [sid] + lid_params + in_p,
        ):
            ms_map[(r["player_id"], r["league_id"])] = r["cnt"] or 0

        feat_map: Dict[tuple[int, int], int] = {}
        for r in conn.execute(
            f"""
            SELECT player_id, league_id, COUNT(*) AS cnt
            FROM special_feats
            WHERE save_id = ?{lid_clause}{in_c}
            GROUP BY player_id, league_id
            """,
            [sid] + lid_params + in_p,
        ):
            feat_map[(r["player_id"], r["league_id"])] = r["cnt"] or 0

        for d in candidates:
            key = (d["player_id"], d["league_id"])
            bh, bhr = bat_map.get(key, (0, 0))
            pw, pk = pit_map.get(key, (0, 0))
            d["career_h"] = bh
            d["career_hr"] = bhr
            d["career_w"] = pw
            d["career_k"] = pk
            d["milestones_cnt"] = ms_map.get(key, 0)
            d["feats_cnt"] = feat_map.get(key, 0)
            d["is_watched"] = int(d["player_id"]) in watch_ids

        candidates.sort(
            key=lambda x: (1 if x["is_watched"] else 0, x["milestones_cnt"] + x["feats_cnt"], x["career_h"] + x["career_k"]),
            reverse=True,
        )
        rows = candidates[:limit]
    return {"players": rows}


@app.get("/api/players/{player_id}")
def api_player_detail(player_id: int, league_id: Optional[int] = None):
    active = _require_active_save()
    sid = active["id"]
    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn)
        player = conn.execute(
            """SELECT p.*, t.name AS team_name, l.name AS league_name, l.abbr AS league_abbr
               FROM players p
               LEFT JOIN teams t ON t.save_id = p.save_id AND t.team_id = p.current_team_id
               LEFT JOIN leagues l ON l.save_id = p.save_id AND l.league_id = p.league_id
               WHERE p.save_id = ? AND p.player_id = ?""",
            (sid, player_id),
        ).fetchone()
        if not player:
            raise HTTPException(status_code=404, detail="선수를 찾을 수 없습니다.")

        p_dict = dict(player)
        p_dict["english_name"] = p_dict["name"]
        p_dict["name"] = loc_p(p_dict["name"], p_dict["player_id"])
        p_dict["team_name"] = loc_t(p_dict["team_name"])
        p_dict["is_watched"] = bool(
            conn.execute(
                "SELECT 1 FROM watchlist_players WHERE save_id = ? AND player_id = ?",
                (sid, player_id),
            ).fetchone()
        )
        target_lid = league_id or player["league_id"]

        # Optional 1-line Front Office profile summary from CSV org roster (if available)
        focus_tid = active.get("focus_team_id")
        org_row = None
        if focus_tid:
            org_row = conn.execute(
                """SELECT * FROM org_roster_players
                   WHERE save_id = ? AND org_team_id = ? AND player_id = ? LIMIT 1""",
                (sid, focus_tid, player_id),
            ).fetchone()
        if org_row is None:
            org_row = conn.execute(
                """SELECT * FROM org_roster_players
                   WHERE save_id = ? AND player_id = ? LIMIT 1""",
                (sid, player_id),
            ).fetchone()
        org_profile = None
        if org_row is not None:
            is_r5 = (
                not org_row["is_40man"]
                and org_row["rule5_years_protected"] == 0
                and org_row["pro_service_years"] >= 3
            )
            org_profile = {
                "level_code": org_row["level_code"],
                "age": org_row["age"],
                "bats": org_row["bats"] or "R",
                "throws": org_row["throws"] or "R",
                "pos_label": org_row["pos_label"],
                "secondary_positions": [x for x in (org_row["secondary_positions"] or "").split(",") if x],
                "ovr": org_row["ovr"],
                "pot": org_row["pot"],
                "is_active": bool(org_row["is_active"]),
                "is_40man": bool(org_row["is_40man"]),
                "is_il": bool(org_row["is_il"]),
                "is_il60": bool(org_row["is_il60"]),
                "injury_days_left": org_row["injury_days_left"],
                "is_dfa": bool(org_row["is_dfa"]),
                "dfa_days_left": org_row["dfa_days_left"],
                "is_waivers": bool(org_row["is_waivers"]),
                "waivers_days_left": org_row["waivers_days_left"],
                "is_rule5_eligible": bool(is_r5),
                "options_left": max(0, 3 - org_row["options_used"]),
                "contract_salary": org_row["contract_salary"],
                "is_major_contract": bool(org_row["is_major_contract"]),
                "contract_years": org_row["contract_years"],
                "fa_years_left": org_row["fa_years_left"],
                "draft_year": org_row["draft_year"],
                "draft_round": org_row["draft_round"],
                "draft_pick": org_row["draft_pick"],
            }

        # Build team lookup map for season/stint display
        _DEFAULT_TEAM_ABBR = {
            "Arizona Diamondbacks": "ARI", "Atlanta Braves": "ATL", "Baltimore Orioles": "BAL",
            "Boston Red Sox": "BOS", "Chicago Cubs": "CHC", "Chicago White Sox": "CWS",
            "Cincinnati Reds": "CIN", "Cleveland Guardians": "CLE", "Colorado Rockies": "COL",
            "Detroit Tigers": "DET", "Houston Astros": "HOU", "Kansas City Royals": "KC",
            "Los Angeles Angels": "LAA", "Los Angeles Dodgers": "LAD", "Miami Marlins": "MIA",
            "Milwaukee Brewers": "MIL", "Minnesota Twins": "MIN", "New York Mets": "NYM",
            "New York Yankees": "NYY", "Athletics": "ATH", "Oakland Athletics": "OAK",
            "Sacramento Athletics": "ATH", "Las Vegas Athletics": "ATH",
            "Philadelphia Phillies": "PHI", "Pittsburgh Pirates": "PIT", "San Diego Padres": "SD",
            "San Francisco Giants": "SF", "Seattle Mariners": "SEA", "St. Louis Cardinals": "STL",
            "Tampa Bay Rays": "TB", "Texas Rangers": "TEX", "Toronto Blue Jays": "TOR",
            "Washington Nationals": "WSH",
        }
        team_info_map: Dict[int, tuple] = {}
        for tr in conn.execute(
            "SELECT team_id, name, abbr FROM teams WHERE save_id = ?", (sid,)
        ):
            raw_nm = (tr["name"] or "").strip()
            disp_nm = loc_t(raw_nm) or raw_nm
            ab = (tr["abbr"] or "").strip()
            if not ab:
                ab = _DEFAULT_TEAM_ABBR.get(raw_nm, "")
            if not ab and raw_nm:
                words = [w for w in raw_nm.split() if w]
                if len(words) >= 2 and all(w[0].isascii() for w in words):
                    ab = "".join(w[0].upper() for w in words[:3])
                else:
                    ab = raw_nm[:3].upper()
            team_info_map[tr["team_id"]] = (disp_nm, ab)

        def _team_disp(tid: Optional[int]) -> tuple:
            if not tid:
                return ("-", "-")
            nm, ab = team_info_map.get(tid, ("", ""))
            return (nm or ab or f"#{tid}", ab or nm or f"#{tid}")

        # Tracked per-team batting splits (chronological stint order within season)
        tracked_bat_splits: Dict[int, List[dict]] = defaultdict(list)
        for r in conn.execute(
            """SELECT gb.season, gb.team_id, MIN(gb.game_date) AS first_date,
                      COUNT(*) AS g, SUM(gb.ab) AS ab, SUM(gb.r) AS r, SUM(gb.h) AS h,
                      SUM(gb.doubles) AS doubles, SUM(gb.triples) AS triples, SUM(gb.hr) AS hr,
                      SUM(gb.rbi) AS rbi, SUM(gb.bb) AS bb, SUM(gb.hbp) AS hbp, SUM(gb.sf) AS sf,
                      SUM(gb.k) AS k, SUM(gb.sb) AS sb
               FROM game_batting gb
               JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
               WHERE gb.save_id = ? AND gb.player_id = ? AND gb.league_id = ?
               GROUP BY gb.season, gb.team_id
               ORDER BY gb.season DESC, first_date ASC""",
            (sid, player_id, target_lid),
        ):
            d = dict(r)
            tn, ta = _team_disp(d["team_id"])
            d["team_name"] = tn
            d["team_abbr"] = ta
            d["ibb"] = 0
            d["war"] = None
            tracked_bat_splits[d["season"]].append(d)

        # Export per-team batting splits (for historical seasons & WAR per stint)
        hist_bat_splits: Dict[int, List[dict]] = defaultdict(list)
        for r in conn.execute(
            """SELECT season, team_id, stint_order, g, ab, r, h, doubles, triples, hr, rbi,
                      bb, ibb, hbp, sf, k, sb, war
               FROM season_team_batting
               WHERE save_id = ? AND player_id = ? AND league_id = ?
               ORDER BY season DESC, stint_order ASC""",
            (sid, player_id, target_lid),
        ):
            d = dict(r)
            tn, ta = _team_disp(d["team_id"])
            d["team_name"] = tn
            d["team_abbr"] = ta
            hist_bat_splits[d["season"]].append(d)

        # Fallback team_id map from export_season_batting
        exp_bat_tid_by_season = {
            r["season"]: r["team_id"]
            for r in conn.execute(
                """SELECT season, team_id FROM export_season_batting
                   WHERE save_id = ? AND player_id = ? AND league_id = ? AND team_id > 0""",
                (sid, player_id, target_lid),
            )
        }

        bat_seasons = [
            {**dict(r), "source": "tracked"}
            for r in conn.execute(
                """SELECT gb.season, COUNT(*) AS g, SUM(gb.ab) AS ab, SUM(gb.r) AS r, SUM(gb.h) AS h,
                          SUM(gb.doubles) AS doubles, SUM(gb.triples) AS triples, SUM(gb.hr) AS hr,
                          SUM(gb.rbi) AS rbi, SUM(gb.bb) AS bb, SUM(gb.hbp) AS hbp, SUM(gb.sf) AS sf,
                          SUM(gb.k) AS k, SUM(gb.sb) AS sb
                   FROM game_batting gb
                   JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
                   WHERE gb.save_id = ? AND gb.player_id = ? AND gb.league_id = ?
                   GROUP BY gb.season ORDER BY gb.season DESC""",
                (sid, player_id, target_lid),
            )
        ]
        # Supplement hbp/sf/ibb/war from export_season_batting for tracked seasons
        exp_bat_extra = {
            r["season"]: (r["hbp"] or 0, r["sf"] or 0, r["ibb"] or 0, r["war"])
            for r in conn.execute(
                """SELECT season, hbp, sf, COALESCE(ibb, 0) AS ibb, war FROM export_season_batting
                   WHERE save_id = ? AND player_id = ? AND league_id = ?""",
                (sid, player_id, target_lid),
            )
        }
        for s in bat_seasons:
            if s["season"] in exp_bat_extra:
                ehbp, esf, eibb, ewar = exp_bat_extra[s["season"]]
                if (s.get("hbp") or 0) == 0 and (s.get("sf") or 0) == 0:
                    s["hbp"] = ehbp
                    s["sf"] = esf
                s["ibb"] = eibb
                s["war"] = ewar
            else:
                s["ibb"] = 0
                s["war"] = None

        tracked_bat_yrs = {s["season"] for s in bat_seasons}
        hist_bat_seasons = [
            {**dict(r), "source": "history"}
            for r in conn.execute(
                """SELECT season, g, ab, r, h, doubles, triples, hr, rbi, bb, COALESCE(ibb, 0) AS ibb, hbp, sf, k, sb, war
                   FROM historical_seasons_batting
                   WHERE save_id = ? AND player_id = ? AND league_id = ?
                   ORDER BY season DESC""",
                (sid, player_id, target_lid),
            )
            if r["season"] not in tracked_bat_yrs
        ]
        bat_seasons = sorted(bat_seasons + hist_bat_seasons, key=lambda x: x["season"], reverse=True)

        # Tracked per-team pitching splits
        tracked_pit_splits: Dict[int, List[dict]] = defaultdict(list)
        for r in conn.execute(
            """SELECT gp.season, gp.team_id, MIN(gp.game_date) AS first_date,
                      COUNT(*) AS g, SUM(gp.is_starter) AS gs, SUM(gp.w) AS w, SUM(gp.l) AS l,
                      SUM(gp.sv) AS sv, SUM(gp.outs) AS outs, SUM(gp.h) AS h, SUM(gp.r) AS r,
                      SUM(gp.er) AS er, SUM(gp.bb) AS bb, SUM(gp.hbp) AS hbp, SUM(gp.k) AS k, SUM(gp.hr) AS hr
               FROM game_pitching gp
               JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
               WHERE gp.save_id = ? AND gp.player_id = ? AND gp.league_id = ?
               GROUP BY gp.season, gp.team_id
               ORDER BY gp.season DESC, first_date ASC""",
            (sid, player_id, target_lid),
        ):
            d = dict(r)
            tn, ta = _team_disp(d["team_id"])
            d["team_name"] = tn
            d["team_abbr"] = ta
            d["war"] = None
            tracked_pit_splits[d["season"]].append(d)

        hist_pit_splits: Dict[int, List[dict]] = defaultdict(list)
        for r in conn.execute(
            """SELECT season, team_id, stint_order, g, gs, w, l, sv, outs, h, r, er, bb, hbp, k, hr, war
               FROM season_team_pitching
               WHERE save_id = ? AND player_id = ? AND league_id = ?
               ORDER BY season DESC, stint_order ASC""",
            (sid, player_id, target_lid),
        ):
            d = dict(r)
            tn, ta = _team_disp(d["team_id"])
            d["team_name"] = tn
            d["team_abbr"] = ta
            hist_pit_splits[d["season"]].append(d)

        exp_pit_tid_by_season = {
            r["season"]: r["team_id"]
            for r in conn.execute(
                """SELECT season, team_id FROM export_season_pitching
                   WHERE save_id = ? AND player_id = ? AND league_id = ? AND team_id > 0""",
                (sid, player_id, target_lid),
            )
        }

        pit_seasons = [
            {**dict(r), "source": "tracked"}
            for r in conn.execute(
                """SELECT gp.season, COUNT(*) AS g, SUM(gp.is_starter) AS gs, SUM(gp.w) AS w, SUM(gp.l) AS l,
                          SUM(gp.sv) AS sv, SUM(gp.outs) AS outs, SUM(gp.h) AS h, SUM(gp.r) AS r,
                          SUM(gp.er) AS er, SUM(gp.bb) AS bb, SUM(gp.hbp) AS hbp, SUM(gp.k) AS k, SUM(gp.hr) AS hr
                   FROM game_pitching gp
                   JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
                   WHERE gp.save_id = ? AND gp.player_id = ? AND gp.league_id = ?
                   GROUP BY gp.season ORDER BY gp.season DESC""",
                (sid, player_id, target_lid),
            )
        ]
        exp_pit_extra = {
            r["season"]: (r["hbp"] or 0, r["war"])
            for r in conn.execute(
                """SELECT season, hbp, war FROM export_season_pitching
                   WHERE save_id = ? AND player_id = ? AND league_id = ?""",
                (sid, player_id, target_lid),
            )
        }
        for s in pit_seasons:
            if s["season"] in exp_pit_extra:
                ehbp, ewar = exp_pit_extra[s["season"]]
                if (s.get("hbp") or 0) == 0:
                    s["hbp"] = ehbp
                s["war"] = ewar
            else:
                s["war"] = None

        tracked_pit_yrs = {s["season"] for s in pit_seasons}
        hist_pit_seasons = [
            {**dict(r), "source": "history", "hbp": 0}
            for r in conn.execute(
                """SELECT season, g, gs, w, l, sv, outs, h, r, er, bb, k, hr, war
                   FROM historical_seasons_pitching
                   WHERE save_id = ? AND player_id = ? AND league_id = ?
                   ORDER BY season DESC""",
                (sid, player_id, target_lid),
            )
            if r["season"] not in tracked_pit_yrs
        ]
        pit_seasons = sorted(pit_seasons + hist_pit_seasons, key=lambda x: x["season"], reverse=True)

        # Enrich batting & pitching seasons with league-adjusted sabermetrics (wOBA, wRC, wRC+, FIP, ERA-, FIP-)
        league_contexts = load_league_contexts(conn, sid)
        if not league_contexts and (bat_seasons or pit_seasons):
            try:
                sp = Path(active["path"]) if active.get("path") else None
                sync_season_park_factors(conn, sid, sp)
                compute_and_store_league_contexts(conn, sid)
                league_contexts = load_league_contexts(conn, sid)
            except Exception:
                pass

        bat_pfs = get_single_player_park_factors(conn, sid, player_id, target_lid, is_pitching=False)
        pit_pfs = get_single_player_park_factors(conn, sid, player_id, target_lid, is_pitching=True)

        bat_w_pa = 0
        bat_w_woba = 0.0
        bat_w_wrc = 0.0
        bat_w_wrc_plus = 0.0
        bat_war_sum = 0.0
        bat_war_has = False
        for s in bat_seasons:
            ctx = league_contexts.get((target_lid, s["season"]))
            pf = bat_pfs.get(s["season"], 1.0) if s["source"] == "tracked" else 1.0
            adv = calc_batting_advanced(s, ctx, park_pf=pf)
            s["woba"] = adv["woba"]
            s["wrc"] = adv["wrc"]
            s["wrc_plus"] = adv["wrc_plus"]
            s["park_pf"] = adv["park_pf"]
            pa = (s.get("ab") or 0) + (s.get("bb") or 0) + (s.get("hbp") or 0) + (s.get("sf") or 0)
            if pa > 0 and adv["woba"] is not None and adv["wrc_plus"] is not None:
                bat_w_pa += pa
                bat_w_woba += adv["woba"] * pa
                bat_w_wrc += adv["wrc"] or 0.0
                bat_w_wrc_plus += adv["wrc_plus"] * pa
            if s.get("war") is not None:
                bat_war_sum += float(s["war"])
                bat_war_has = True

            # Attach per-season team name & multi-team splits
            stints = tracked_bat_splits.get(s["season"]) if s["source"] == "tracked" else hist_bat_splits.get(s["season"])
            if stints and len(stints) == 1:
                s["team_name"] = stints[0]["team_name"]
                s["team_abbr"] = stints[0]["team_abbr"]
                s["is_multi_team"] = False
                s["team_splits"] = []
            elif stints and len(stints) >= 2:
                # Supplement per-stint WAR from export splits if tracked
                exp_war_by_tid = {x["team_id"]: x.get("war") for x in hist_bat_splits.get(s["season"], [])}
                enriched_splits = []
                for sp_row in stints:
                    if sp_row.get("war") is None and sp_row["team_id"] in exp_war_by_tid:
                        sp_row["war"] = exp_war_by_tid[sp_row["team_id"]]
                    sp_adv = calc_batting_advanced(sp_row, ctx, park_pf=1.0)
                    sp_row["woba"] = sp_adv["woba"]
                    sp_row["wrc"] = sp_adv["wrc"]
                    sp_row["wrc_plus"] = sp_adv["wrc_plus"]
                    enriched_splits.append(sp_row)
                s["team_name"] = "시즌 종합"
                s["team_abbr"] = "시즌 종합"
                s["is_multi_team"] = True
                s["team_splits"] = enriched_splits
            else:
                fb_tid = exp_bat_tid_by_season.get(s["season"])
                tn, ta = _team_disp(fb_tid)
                s["team_name"] = tn
                s["team_abbr"] = ta
                s["is_multi_team"] = False
                s["team_splits"] = []

        batting_career_adv = {
            "woba": round(bat_w_woba / bat_w_pa, 3) if bat_w_pa > 0 else None,
            "wrc": round(bat_w_wrc, 1) if bat_w_pa > 0 else None,
            "wrc_plus": round(bat_w_wrc_plus / bat_w_pa, 0) if bat_w_pa > 0 else None,
            "war": round(bat_war_sum, 1) if bat_war_has else None,
        }

        pit_w_outs = 0
        pit_w_fip = 0.0
        pit_w_era_m = 0.0
        pit_w_fip_m = 0.0
        pit_war_sum = 0.0
        pit_war_has = False
        for s in pit_seasons:
            ctx = league_contexts.get((target_lid, s["season"]))
            pf = pit_pfs.get(s["season"], 1.0) if s["source"] == "tracked" else 1.0
            adv = calc_pitching_advanced(s, ctx, park_pf=pf)
            s["fip"] = adv["fip"]
            s["era_minus"] = adv["era_minus"]
            s["fip_minus"] = adv["fip_minus"]
            s["park_pf"] = adv["park_pf"]
            outs = s.get("outs") or 0
            if outs > 0 and adv["fip"] is not None and adv["era_minus"] is not None and adv["fip_minus"] is not None:
                pit_w_outs += outs
                pit_w_fip += adv["fip"] * outs
                pit_w_era_m += adv["era_minus"] * outs
                pit_w_fip_m += adv["fip_minus"] * outs
            if s.get("war") is not None:
                pit_war_sum += float(s["war"])
                pit_war_has = True

            # Attach per-season team name & multi-team splits
            stints = tracked_pit_splits.get(s["season"]) if s["source"] == "tracked" else hist_pit_splits.get(s["season"])
            if stints and len(stints) == 1:
                s["team_name"] = stints[0]["team_name"]
                s["team_abbr"] = stints[0]["team_abbr"]
                s["is_multi_team"] = False
                s["team_splits"] = []
            elif stints and len(stints) >= 2:
                exp_war_by_tid = {x["team_id"]: x.get("war") for x in hist_pit_splits.get(s["season"], [])}
                enriched_splits = []
                for sp_row in stints:
                    if sp_row.get("war") is None and sp_row["team_id"] in exp_war_by_tid:
                        sp_row["war"] = exp_war_by_tid[sp_row["team_id"]]
                    sp_adv = calc_pitching_advanced(sp_row, ctx, park_pf=1.0)
                    sp_row["fip"] = sp_adv["fip"]
                    sp_row["era_minus"] = sp_adv["era_minus"]
                    sp_row["fip_minus"] = sp_adv["fip_minus"]
                    enriched_splits.append(sp_row)
                s["team_name"] = "시즌 종합"
                s["team_abbr"] = "시즌 종합"
                s["is_multi_team"] = True
                s["team_splits"] = enriched_splits
            else:
                fb_tid = exp_pit_tid_by_season.get(s["season"])
                tn, ta = _team_disp(fb_tid)
                s["team_name"] = tn
                s["team_abbr"] = ta
                s["is_multi_team"] = False
                s["team_splits"] = []

        pitching_career_adv = {
            "fip": round(pit_w_fip / pit_w_outs, 2) if pit_w_outs > 0 else None,
            "era_minus": round(pit_w_era_m / pit_w_outs, 0) if pit_w_outs > 0 else None,
            "fip_minus": round(pit_w_fip_m / pit_w_outs, 0) if pit_w_outs > 0 else None,
            "war": round(pit_war_sum, 1) if pit_war_has else None,
        }
        bat_baseline = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM career_baseline_batting WHERE save_id = ? AND player_id = ? AND league_id = ?",
                (sid, player_id, target_lid),
            )
        ]
        pit_baseline = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM career_baseline_pitching WHERE save_id = ? AND player_id = ? AND league_id = ?",
                (sid, player_id, target_lid),
            )
        ]
        milestones = []
        for r in conn.execute(
            """SELECT m.*, r.label, r.scope, r.stat_type, r.tier, t.name AS team_name, opp.name AS opponent_name
               FROM milestones_achieved m
               JOIN milestone_rules r ON r.id = m.rule_id
               LEFT JOIN teams t ON t.save_id = m.save_id AND t.team_id = m.team_id
               LEFT JOIN teams opp ON opp.save_id = m.save_id AND opp.team_id = m.opponent_team_id
               WHERE m.save_id = ? AND m.player_id = ? AND m.league_id = ?
               ORDER BY m.achieved_date DESC""",
            (sid, player_id, target_lid),
        ):
            d = dict(r)
            d["team_name"] = loc_t(d["team_name"])
            d["opponent_name"] = loc_t(d["opponent_name"])
            opp_p = loc_p(d.get("opponent_player_name"))
            if d.get("play_context") and "{opp}" in d["play_context"]:
                d["play_context"] = d["play_context"].replace("{opp}", opp_p or d.get("opponent_player_name") or "")
            milestones.append(d)

        feats = []
        for r in conn.execute(
            """SELECT f.*, t.name AS team_name, opp.name AS opponent_name
               FROM special_feats f
               LEFT JOIN teams t ON t.save_id = f.save_id AND t.team_id = f.team_id
               LEFT JOIN teams opp ON opp.save_id = f.save_id AND opp.team_id = f.opponent_team_id
               WHERE f.save_id = ? AND f.player_id = ? AND f.league_id = ?
               ORDER BY f.game_date DESC""",
            (sid, player_id, target_lid),
        ):
            d = dict(r)
            d["team_name"] = loc_t(d["team_name"])
            d["opponent_name"] = loc_t(d["opponent_name"])
            feats.append(d)

        events = []
        seen_ev_sigs = set()
        for r in conn.execute(
            """SELECT * FROM league_events
               WHERE save_id = ? AND (primary_player_id = ? OR player_ids_json LIKE ?)
               ORDER BY COALESCE(event_date, '') DESC, message_id DESC LIMIT 120""",
            (sid, player_id, f"%{player_id}%"),
        ):
            if r["primary_player_id"] != player_id:
                try:
                    pids = json.loads(r["player_ids_json"] or "[]")
                    if player_id not in pids:
                        continue
                except (ValueError, TypeError):
                    continue
            ev_sig = (
                r["event_type"] or "",
                r["event_date"] or "",
                r["title"] or "",
                (r["body"] or "")[:120],
            )
            if ev_sig in seen_ev_sigs:
                continue
            seen_ev_sigs.add(ev_sig)
            events.append(dict(r))
            if len(events) >= 60:
                break

        ps_bat_seasons = []
        for r in conn.execute(
            """SELECT gb.season, gb.team_id, COUNT(*) AS g, SUM(gb.ab) AS ab, SUM(gb.r) AS r, SUM(gb.h) AS h,
                      SUM(gb.doubles) AS doubles, SUM(gb.triples) AS triples, SUM(gb.hr) AS hr,
                      SUM(gb.rbi) AS rbi, SUM(gb.bb) AS bb, SUM(gb.hbp) AS hbp, SUM(gb.sf) AS sf,
                      SUM(gb.k) AS k, SUM(gb.sb) AS sb
               FROM game_batting gb
               JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 1
               WHERE gb.save_id = ? AND gb.player_id = ? AND gb.league_id = ?
               GROUP BY gb.season, gb.team_id ORDER BY gb.season DESC""",
            (sid, player_id, target_lid),
        ):
            d = dict(r)
            tn, ta = _team_disp(d["team_id"])
            d["team_name"] = tn
            d["team_abbr"] = ta
            ps_bat_seasons.append(d)

        ps_pit_seasons = []
        for r in conn.execute(
            """SELECT gp.season, gp.team_id, COUNT(*) AS g, SUM(gp.is_starter) AS gs, SUM(gp.w) AS w, SUM(gp.l) AS l,
                      SUM(gp.sv) AS sv, SUM(gp.outs) AS outs, SUM(gp.h) AS h, SUM(gp.r) AS r,
                      SUM(gp.er) AS er, SUM(gp.bb) AS bb, SUM(gp.k) AS k, SUM(gp.hr) AS hr
               FROM game_pitching gp
               JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 1
               WHERE gp.save_id = ? AND gp.player_id = ? AND gp.league_id = ?
               GROUP BY gp.season, gp.team_id ORDER BY gp.season DESC""",
            (sid, player_id, target_lid),
        ):
            d = dict(r)
            tn, ta = _team_disp(d["team_id"])
            d["team_name"] = tn
            d["team_abbr"] = ta
            ps_pit_seasons.append(d)

    return {
        "player": p_dict,
        "org_profile": org_profile,
        "batting_seasons": bat_seasons,
        "pitching_seasons": pit_seasons,
        "batting_career_adv": batting_career_adv,
        "pitching_career_adv": pitching_career_adv,
        "ps_batting_seasons": ps_bat_seasons,
        "ps_pitching_seasons": ps_pit_seasons,
        "batting_baseline": bat_baseline,
        "pitching_baseline": pit_baseline,
        "milestones": milestones,
        "feats": feats,
        "events": events,
    }


@app.post("/api/org/import-csv")
def api_org_import_csv(team_id: Optional[int] = None):
    save = get_active_save()
    if not save:
        raise HTTPException(status_code=400, detail="활성화된 OOTP 세이브가 없습니다.")
    org_tid = team_id or save.get("focus_team_id")
    if not org_tid:
        raise HTTPException(status_code=400, detail="상단 바에서 '내 팀'을 먼저 선택해주세요.")
    try:
        return import_org_roster_from_save(save["id"], int(org_tid))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"CSV 로스터 불러오기 실패: {exc}")


@app.get("/api/org/roster")
def api_org_roster(
    team_id: Optional[int] = None,
    level: Optional[str] = None,
    pos: Optional[str] = None,
    q: Optional[str] = None,
    only_40man: bool = False,
    only_prospects: bool = False,
    exclude_il: bool = False,
):
    save = get_active_save()
    if not save:
        return {"imported": False, "meta": None, "org_team_id": None, "affiliates": [], "players": []}
    org_tid = team_id or save.get("focus_team_id")
    if not org_tid:
        return {"imported": False, "meta": None, "org_team_id": None, "affiliates": [], "players": []}

    with get_conn() as conn:
        _, loc_p, loc_t = _loc_helpers(conn, save["id"])
        return fetch_org_roster(
            conn=conn,
            save_id=save["id"],
            org_team_id=int(org_tid),
            level=level,
            pos=pos,
            q=q,
            only_40man=only_40man,
            only_prospects=only_prospects,
            exclude_il=exclude_il,
            loc_player=loc_p,
            loc_team=loc_t,
        )


@app.post("/api/org/favorites/toggle")
def api_org_toggle_favorite(
    player_id: int = Query(...),
    team_id: Optional[int] = None,
    is_favorite: Optional[bool] = None,
):
    save = get_active_save()
    if not save:
        raise HTTPException(status_code=400, detail="활성화된 OOTP 세이브가 없습니다.")
    org_tid = team_id or save.get("focus_team_id")
    if not org_tid:
        raise HTTPException(status_code=400, detail="상단 바에서 '내 팀'을 먼저 선택해주세요.")
    with get_conn() as conn:
        res = toggle_org_player_favorite(
            conn=conn,
            save_id=save["id"],
            org_team_id=int(org_tid),
            player_id=int(player_id),
            is_favorite=is_favorite,
        )
        conn.commit()
        return res


class GmBoardCreateReq(BaseModel):
    name: str
    clone_board_id: Optional[int] = None


class GmBoardRenameReq(BaseModel):
    name: str


class GmBoardSlotItem(BaseModel):
    player_id: int
    pos_box: str
    slot_key: str
    sort_order: int = 0
    note: str = ""


class GmBoardSlotsSaveReq(BaseModel):
    slots: List[GmBoardSlotItem] = []


def _resolve_active_org(team_id: Optional[int]) -> tuple[int, int]:
    save = get_active_save()
    if not save:
        raise HTTPException(status_code=400, detail="활성화된 OOTP 세이브가 없습니다.")
    org_tid = team_id or save.get("focus_team_id")
    if not org_tid:
        raise HTTPException(status_code=400, detail="상단 바에서 '내 팀'을 먼저 선택해주세요.")
    return int(save["id"]), int(org_tid)


@app.get("/api/org/gm-boards")
def api_org_list_gm_boards(team_id: Optional[int] = None):
    save_id, org_tid = _resolve_active_org(team_id)
    with get_conn() as conn:
        res = list_gm_boards(conn, save_id, org_tid)
        conn.commit()
        return res


@app.post("/api/org/gm-boards")
def api_org_create_gm_board(body: GmBoardCreateReq, team_id: Optional[int] = None):
    save_id, org_tid = _resolve_active_org(team_id)
    with get_conn() as conn:
        try:
            res = create_gm_board(conn, save_id, org_tid, body.name, body.clone_board_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        conn.commit()
        return res


@app.put("/api/org/gm-boards/{board_id}")
def api_org_rename_gm_board(board_id: int, body: GmBoardRenameReq, team_id: Optional[int] = None):
    save_id, org_tid = _resolve_active_org(team_id)
    with get_conn() as conn:
        try:
            res = rename_gm_board(conn, save_id, org_tid, board_id, body.name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        conn.commit()
        return res


@app.delete("/api/org/gm-boards/{board_id}")
def api_org_delete_gm_board(board_id: int, team_id: Optional[int] = None):
    save_id, org_tid = _resolve_active_org(team_id)
    with get_conn() as conn:
        try:
            res = delete_gm_board(conn, save_id, org_tid, board_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        conn.commit()
        return res


@app.put("/api/org/gm-boards/{board_id}/slots")
def api_org_save_gm_board_slots(board_id: int, body: GmBoardSlotsSaveReq, team_id: Optional[int] = None):
    save_id, org_tid = _resolve_active_org(team_id)
    with get_conn() as conn:
        try:
            res = save_gm_board_slots(
                conn,
                save_id,
                org_tid,
                board_id,
                [s.model_dump() for s in body.slots],
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        conn.commit()
        return res


@app.post("/api/org/gm-boards/{board_id}/reset")
def api_org_reset_gm_board(board_id: int, team_id: Optional[int] = None):
    save_id, org_tid = _resolve_active_org(team_id)
    with get_conn() as conn:
        try:
            res = reset_gm_board_slots(conn, save_id, org_tid, board_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        conn.commit()
        return res


app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
def serve_index():
    return FileResponse(str(WEB_DIR / "index.html"))
