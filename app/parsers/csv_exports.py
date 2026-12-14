import csv
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .exports import _format_player_name

POS_ID_TO_LABEL: Dict[int, str] = {
    1: "P",
    2: "C",
    3: "1B",
    4: "2B",
    5: "3B",
    6: "SS",
    7: "LF",
    8: "CF",
    9: "RF",
    10: "DH",
}

FIELDING_POS_COLS: List[Tuple[str, str]] = [
    ("fielding_rating_pos2", "C"),
    ("fielding_rating_pos3", "1B"),
    ("fielding_rating_pos4", "2B"),
    ("fielding_rating_pos5", "3B"),
    ("fielding_rating_pos6", "SS"),
    ("fielding_rating_pos7", "LF"),
    ("fielding_rating_pos8", "CF"),
    ("fielding_rating_pos9", "RF"),
]

HAND_MAP: Dict[int, str] = {
    1: "R",
    2: "L",
    3: "S",
}

# OOTP 27 exports both High-A and Single-A with league_level=4.
HIGH_A_ABBRS: Set[str] = {"NWL", "SAL", "MWL", "HIA", "A+"}
SINGLE_A_ABBRS: Set[str] = {"CAL", "CAR", "FSL", "LOA", "A"}


def _to_int(val: Any, default: int = 0) -> int:
    if val is None:
        return default
    s = str(val).strip()
    if not s:
        return default
    try:
        return int(s)
    except ValueError:
        try:
            return int(float(s))
        except ValueError:
            return default


def _to_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    s = str(val).strip()
    if not s:
        return default
    try:
        return float(s)
    except ValueError:
        return default


def _classify_level(league_level: int, league_abbr: str, league_name: str = "") -> Tuple[str, int]:
    """
    Returns (level_code, level_rank) where lower rank = higher level.
      1: MLB, 2: AAA, 3: AA, 4: A+, 5: A, 6: R, 7: INT, 8: OTHER
    """
    abbr_u = (league_abbr or "").strip().upper()
    name_u = (league_name or "").strip().upper()

    if league_level == 1:
        return ("MLB", 1)
    if league_level == 2:
        return ("AAA", 2)
    if league_level == 3:
        return ("AA", 3)
    if league_level == 4:
        if abbr_u in HIGH_A_ABBRS or "HIGH-A" in name_u or "HIGH A" in name_u:
            return ("A+", 4)
        if abbr_u in SINGLE_A_ABBRS:
            return ("A", 5)
        return ("A+", 4)
    if league_level == 5:
        return ("A", 5)
    if league_level == 6:
        if "DSL" in abbr_u or "DOMINICAN" in name_u:
            return ("R", 6)
        return ("R", 6)
    if league_level in (7, 8):
        return (abbr_u or "INT", 7)
    return (abbr_u or f"L{league_level}", 8)


def _resolve_pos_label(position: int, role: int) -> str:
    if position == 1:
        if role == 11:
            return "SP"
        if role == 13:
            return "CL"
        return "RP"
    return POS_ID_TO_LABEL.get(position, "UTL")


def _read_csv_header_idx(reader) -> Dict[str, int]:
    try:
        header = next(reader)
    except StopIteration:
        return {}
    return {col.strip().lstrip("\ufeff"): idx for idx, col in enumerate(header)}


def find_csv_dir(save_path: Path) -> Optional[Path]:
    csv_dir = save_path / "import_export" / "csv"
    if csv_dir.is_dir() and (csv_dir / "players.csv").exists() and (csv_dir / "teams.csv").exists():
        return csv_dir
    return None


def parse_org_roster_from_csv(
    csv_dir: Path,
    org_team_id: int,
) -> Dict[str, Any]:
    """
    Fast-streams OOTP 27 `import_export/csv/` files for a single organization (`org_team_id`)
    and returns:
      {
        "as_of_date": "YYYY-MM-DD",
        "season_year": int,
        "affiliates": [dict, ...],
        "players": [dict, ...],
      }
    """
    leagues_path = csv_dir / "leagues.csv"
    teams_path = csv_dir / "teams.csv"
    players_path = csv_dir / "players.csv"

    if not (leagues_path.exists() and teams_path.exists() and players_path.exists()):
        raise FileNotFoundError(
            f"OOTP CSV 파일(leagues.csv, teams.csv, players.csv)을 찾을 수 없습니다: {csv_dir}"
        )

    # 1. Parse leagues.csv
    leagues: Dict[int, Dict[str, Any]] = {}
    with leagues_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.reader(f)
        h = _read_csv_header_idx(reader)
        i_lid = h.get("league_id")
        i_name = h.get("name")
        i_abbr = h.get("abbr")
        i_lvl = h.get("league_level")
        i_year = h.get("season_year")
        i_date = h.get("current_date")
        for row in reader:
            if not row or i_lid is None or len(row) <= i_lid:
                continue
            lid = _to_int(row[i_lid])
            leagues[lid] = {
                "league_id": lid,
                "name": row[i_name].strip() if i_name is not None and len(row) > i_name else "",
                "abbr": row[i_abbr].strip() if i_abbr is not None and len(row) > i_abbr else "",
                "league_level": _to_int(row[i_lvl]) if i_lvl is not None and len(row) > i_lvl else 0,
                "season_year": _to_int(row[i_year]) if i_year is not None and len(row) > i_year else 0,
                "current_date": row[i_date].strip() if i_date is not None and len(row) > i_date else "",
            }

    # 2. Parse teams.csv -> org parent + all minor league affiliates (+ all team abbrs)
    affiliates: List[Dict[str, Any]] = []
    team_level_map: Dict[int, Tuple[str, int, int]] = {}  # team_id -> (level_code, level_rank, league_id)
    all_team_abbrs: Dict[int, str] = {}
    as_of_date = ""
    season_year = 0

    with teams_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.reader(f)
        h = _read_csv_header_idx(reader)
        i_tid = h.get("team_id")
        i_name = h.get("name")
        i_nick = h.get("nickname")
        i_abbr = h.get("abbr")
        i_lid = h.get("league_id")
        i_parent = h.get("parent_team_id")
        i_lvl = h.get("level")

        for row in reader:
            if not row or i_tid is None or len(row) <= i_tid:
                continue
            tid = _to_int(row[i_tid])
            abbr = row[i_abbr].strip() if i_abbr is not None and len(row) > i_abbr else ""
            if tid and abbr:
                all_team_abbrs[tid] = abbr
            parent_tid = _to_int(row[i_parent]) if i_parent is not None and len(row) > i_parent else 0
            if tid != org_team_id and parent_tid != org_team_id:
                continue

            lid = _to_int(row[i_lid]) if i_lid is not None and len(row) > i_lid else 0
            lg = leagues.get(lid, {})
            t_lvl = _to_int(row[i_lvl]) if i_lvl is not None and len(row) > i_lvl else lg.get("league_level", 0)
            lvl_code, lvl_rank = _classify_level(t_lvl or lg.get("league_level", 0), lg.get("abbr", ""), lg.get("name", ""))
            if tid == org_team_id:
                # Parent club is always top level in its organization
                lvl_rank = 1
                if lg.get("league_level") == 1:
                    lvl_code = "MLB"
                elif lg.get("abbr"):
                    lvl_code = lg["abbr"]
                if lg.get("current_date"):
                    as_of_date = lg["current_date"]
                if lg.get("season_year"):
                    season_year = lg["season_year"]

            city_name = row[i_name].strip() if i_name is not None and len(row) > i_name else ""
            nick = row[i_nick].strip() if i_nick is not None and len(row) > i_nick else ""
            full_team_name = f"{city_name} {nick}".strip() if nick and nick not in city_name else city_name

            affiliates.append({
                "team_id": tid,
                "league_id": lid,
                "team_name": full_team_name,
                "team_abbr": abbr,
                "league_name": lg.get("name", ""),
                "league_abbr": lg.get("abbr", ""),
                "level_code": lvl_code,
                "level_rank": lvl_rank,
            })
            team_level_map[tid] = (lvl_code, lvl_rank, lid)

    affiliates.sort(key=lambda x: (x["level_rank"], x["team_id"]))

    # Normalize as_of_date to YYYY-MM-DD if like 2047-3-26
    if as_of_date and "-" in as_of_date:
        parts = as_of_date.split("-")
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            as_of_date = f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"

    # 3. Stream players.csv -> filter immediately by organization_id == org_team_id and retired == 0
    org_id_str = str(org_team_id)
    players_by_id: Dict[int, Dict[str, Any]] = {}

    with players_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.reader(f)
        h = _read_csv_header_idx(reader)
        i_pid = h["player_id"]
        i_org = h["organization_id"]
        i_ret = h["retired"]
        i_tid = h["team_id"]
        i_lid = h["league_id"]
        i_pos = h["position"]
        i_role = h["role"]
        i_fn = h["first_name"]
        i_ln = h["last_name"]
        i_age = h["age"]
        i_bats = h.get("bats")
        i_throws = h.get("throws")
        i_inj_left = h.get("injury_left")
        i_dl_left = h.get("injury_dl_left")
        i_inj_flag = h.get("injury_is_injured")
        i_draft_yr = h.get("draft_year")
        i_draft_rd = h.get("draft_round")
        i_draft_pk = h.get("draft_overall_pick")

        for row in reader:
            if not row or len(row) <= i_org:
                continue
            if row[i_org] != org_id_str:
                continue
            if row[i_ret] != "0":
                continue

            pid = _to_int(row[i_pid])
            tid = _to_int(row[i_tid])
            lid = _to_int(row[i_lid])
            pos = _to_int(row[i_pos])
            role = _to_int(row[i_role])
            fn = row[i_fn].strip()
            ln = row[i_ln].strip()
            full_name = _format_player_name(fn, ln)

            is_int_complex = 0
            if lid < 0 or tid == 0:
                # OOTP stores International Complex players with team_id == org_team_id
                # and negative league_id (e.g. -203 = -parent_league_id).
                lvl_code, lvl_rank = ("INT", 7)
                is_int_complex = 1
            elif tid in team_level_map:
                lvl_code, lvl_rank, _ = team_level_map[tid]
            else:
                lg = leagues.get(lid, {})
                lvl_code, lvl_rank = _classify_level(lg.get("league_level", 0), lg.get("abbr", ""), lg.get("name", ""))

            inj_days = 0
            if i_inj_flag is not None and len(row) > i_inj_flag and row[i_inj_flag] == "1":
                d1 = _to_int(row[i_inj_left]) if i_inj_left is not None and len(row) > i_inj_left else 0
                d2 = _to_int(row[i_dl_left]) if i_dl_left is not None and len(row) > i_dl_left else 0
                inj_days = max(d1, d2)

            players_by_id[pid] = {
                "player_id": pid,
                "team_id": tid,
                "league_id": lid,
                "level_code": lvl_code,
                "level_rank": lvl_rank,
                "name": full_name,
                "first_name": fn,
                "last_name": ln,
                "age": _to_int(row[i_age]),
                "bats": HAND_MAP.get(_to_int(row[i_bats]) if i_bats is not None else 0, "R"),
                "throws": HAND_MAP.get(_to_int(row[i_throws]) if i_throws is not None else 0, "R"),
                "position": pos,
                "pos_label": _resolve_pos_label(pos, role),
                "role": role,
                "ovr": 0,
                "pot": 0,
                "secondary_positions": "",
                "is_active": 0,
                "is_40man": 0,
                "is_il": 0,
                "is_il60": 0,
                "injury_days_left": inj_days,
                "is_int_complex": is_int_complex,
                "is_dfa": 0,
                "dfa_days_left": 0,
                "is_waivers": 0,
                "waivers_days_left": 0,
                "rule5_years_protected": 0,
                "options_used": 0,
                "mlb_service_years": 0,
                "mlb_service_days": 0,
                "pro_service_years": 0,
                "contract_years": 0,
                "contract_current_year": 0,
                "contract_salary": 0,
                "fa_years_left": 0,
                "is_major_contract": 0,
                "draft_year": _to_int(row[i_draft_yr]) if i_draft_yr is not None and len(row) > i_draft_yr else 0,
                "draft_round": _to_int(row[i_draft_rd]) if i_draft_rd is not None and len(row) > i_draft_rd else 0,
                "draft_pick": _to_int(row[i_draft_pk]) if i_draft_pk is not None and len(row) > i_draft_pk else 0,
            }

    target_pids: Set[int] = set(players_by_id.keys())
    if not target_pids:
        return {
            "as_of_date": as_of_date,
            "season_year": season_year,
            "affiliates": affiliates,
            "players": [],
        }

    # 4. players_value.csv -> OVR / POT (20-80 scale)
    val_path = csv_dir / "players_value.csv"
    if val_path.exists():
        with val_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.reader(f)
            h = _read_csv_header_idx(reader)
            i_pid = h.get("player_id")
            i_oa = h.get("oa_rating") if "oa_rating" in h else h.get("oa")
            i_pot = h.get("pot_rating") if "pot_rating" in h else h.get("pot")
            if i_pid is not None and i_oa is not None and i_pot is not None:
                for row in reader:
                    if not row or len(row) <= i_pid:
                        continue
                    pid = _to_int(row[i_pid])
                    rec = players_by_id.get(pid)
                    if rec is None:
                        continue
                    rec["ovr"] = _to_int(row[i_oa])
                    rec["pot"] = _to_int(row[i_pot])

    # 5. players_roster_status.csv -> 40-man, IL, DFA, Waivers, Rule 5, Options, Service Time
    status_path = csv_dir / "players_roster_status.csv"
    if status_path.exists():
        with status_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.reader(f)
            h = _read_csv_header_idx(reader)
            i_pid = h.get("player_id")
            if i_pid is not None:
                i_act = h.get("is_active")
                i_sec = h.get("is_on_secondary")
                i_dl = h.get("is_on_dl")
                i_dl60 = h.get("is_on_dl60")
                i_r5 = h.get("years_protected_from_rule_5")
                i_dfa = h.get("designated_for_assignment")
                i_dfa_l = h.get("days_on_dfa_left")
                i_wav = h.get("is_on_waivers")
                i_wav_l = h.get("days_on_waivers_left")
                i_opt = h.get("options_used")
                i_mlb_y = h.get("mlb_service_years")
                i_mlb_d = h.get("mlb_service_days")
                i_pro_y = h.get("pro_service_years")

                for row in reader:
                    if not row or len(row) <= i_pid:
                        continue
                    pid = _to_int(row[i_pid])
                    rec = players_by_id.get(pid)
                    if rec is None:
                        continue
                    if i_act is not None and len(row) > i_act:
                        rec["is_active"] = _to_int(row[i_act])
                    if i_sec is not None and len(row) > i_sec:
                        rec["is_40man"] = _to_int(row[i_sec])
                    if i_dl is not None and len(row) > i_dl:
                        rec["is_il"] = _to_int(row[i_dl])
                    if i_dl60 is not None and len(row) > i_dl60:
                        rec["is_il60"] = _to_int(row[i_dl60])
                        if rec["is_il60"]:
                            rec["is_il"] = 1
                    if i_r5 is not None and len(row) > i_r5:
                        rec["rule5_years_protected"] = _to_int(row[i_r5])
                    if i_dfa is not None and len(row) > i_dfa:
                        rec["is_dfa"] = _to_int(row[i_dfa])
                    if i_dfa_l is not None and len(row) > i_dfa_l:
                        rec["dfa_days_left"] = _to_int(row[i_dfa_l])
                    if i_wav is not None and len(row) > i_wav:
                        rec["is_waivers"] = _to_int(row[i_wav])
                    if i_wav_l is not None and len(row) > i_wav_l:
                        rec["waivers_days_left"] = _to_int(row[i_wav_l])
                    if i_opt is not None and len(row) > i_opt:
                        rec["options_used"] = _to_int(row[i_opt])
                    if i_mlb_y is not None and len(row) > i_mlb_y:
                        rec["mlb_service_years"] = _to_int(row[i_mlb_y])
                    if i_mlb_d is not None and len(row) > i_mlb_d:
                        rec["mlb_service_days"] = _to_int(row[i_mlb_d])
                    if i_pro_y is not None and len(row) > i_pro_y:
                        rec["pro_service_years"] = _to_int(row[i_pro_y])

    # 6. players_contract.csv -> Contract & FA remaining years
    contract_path = csv_dir / "players_contract.csv"
    if contract_path.exists():
        with contract_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.reader(f)
            h = _read_csv_header_idx(reader)
            i_pid = h.get("player_id")
            if i_pid is not None:
                i_maj = h.get("is_major")
                i_yrs = h.get("years")
                i_cur = h.get("current_year")
                sal_indices = [h.get(f"salary{k}") for k in range(15)]
                for row in reader:
                    if not row or len(row) <= i_pid:
                        continue
                    pid = _to_int(row[i_pid])
                    rec = players_by_id.get(pid)
                    if rec is None:
                        continue
                    is_maj = _to_int(row[i_maj]) if i_maj is not None and len(row) > i_maj else 0
                    yrs = _to_int(row[i_yrs]) if i_yrs is not None and len(row) > i_yrs else 0
                    cur = _to_int(row[i_cur]) if i_cur is not None and len(row) > i_cur else 0
                    sal = 0
                    sal_slot = max(0, cur - 1) if cur > 0 else 0
                    if sal_slot < len(sal_indices) and sal_indices[sal_slot] is not None:
                        idx = sal_indices[sal_slot]
                        if len(row) > idx:
                            sal = _to_int(row[idx])

                    rec["is_major_contract"] = is_maj
                    rec["contract_years"] = yrs
                    rec["contract_current_year"] = cur
                    rec["contract_salary"] = sal

                    # Compute remaining years until FA (after current season)
                    if yrs > 1:
                        rec["fa_years_left"] = max(0, yrs - max(cur, 1))
                    elif is_maj or rec["is_40man"]:
                        rec["fa_years_left"] = max(0, 6 - rec["mlb_service_years"])
                    else:
                        rec["fa_years_left"] = max(0, 6 - rec["pro_service_years"])

    # 7. players_fielding.csv -> secondary playable positions (rating >= 35 on 20-80 or >= 60 on 1-200)
    fielding_path = csv_dir / "players_fielding.csv"
    if fielding_path.exists():
        with fielding_path.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.reader(f)
            h = _read_csv_header_idx(reader)
            i_pid = h.get("player_id")
            col_pairs = [(h[col], lbl) for col, lbl in FIELDING_POS_COLS if col in h]
            if i_pid is not None and col_pairs:
                for row in reader:
                    if not row or len(row) <= i_pid:
                        continue
                    pid = _to_int(row[i_pid])
                    rec = players_by_id.get(pid)
                    if rec is None or rec["position"] == 1:
                        continue
                    sec = []
                    for idx, lbl in col_pairs:
                        if lbl == rec["pos_label"]:
                            continue
                        if len(row) > idx and _to_int(row[idx]) >= 35:
                            sec.append(lbl)
                    if sec:
                        rec["secondary_positions"] = ",".join(sec)

    # 8 & 9. players_career_batting_stats.csv & players_career_pitching_stats.csv
    # Fast-stream filtering by string player_id + split_id=="1" + target years (current & previous season)
    target_pid_strs: Set[str] = {str(pid) for pid in players_by_id}
    target_year_strs: Optional[Set[str]] = (
        {str(season_year), str(season_year - 1)} if season_year and season_year > 1900 else None
    )

    def _resolve_stat_level(lid: int, raw_level_id: int) -> str:
        linfo = leagues.get(lid)
        if linfo:
            return _classify_level(linfo["league_level"], linfo["abbr"], linfo["name"])[0]
        return _classify_level(raw_level_id, "", "")[0]

    batting_agg: Dict[Tuple[int, int, str], Dict[str, Any]] = {}
    bat_csv = csv_dir / "players_career_batting_stats.csv"
    if bat_csv.exists() and target_pid_strs:
        with bat_csv.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.reader(f)
            h = _read_csv_header_idx(reader)
            i_pid = h.get("player_id")
            i_yr = h.get("year")
            i_sp = h.get("split_id")
            if i_pid is not None and i_yr is not None:
                i_lid = h.get("league_id")
                i_lvl = h.get("level_id")
                i_g = h.get("g")
                i_gs = h.get("gs")
                i_pa = h.get("pa")
                i_ab = h.get("ab")
                i_h = h.get("h")
                i_2b = h.get("d")
                i_3b = h.get("t")
                i_hr = h.get("hr")
                i_r = h.get("r")
                i_rbi = h.get("rbi")
                i_bb = h.get("bb")
                i_hp = h.get("hp")
                i_sf = h.get("sf")
                i_k = h.get("k")
                i_sb = h.get("sb")
                i_war = h.get("war")
                for row in reader:
                    if not row or len(row) <= i_pid:
                        continue
                    pid_s = row[i_pid]
                    if pid_s not in target_pid_strs:
                        continue
                    if i_sp is not None and len(row) > i_sp and row[i_sp] != "1":
                        continue
                    yr_s = row[i_yr] if len(row) > i_yr else ""
                    if target_year_strs is not None and yr_s not in target_year_strs:
                        continue
                    pid = _to_int(pid_s)
                    yr = _to_int(yr_s)
                    if yr <= 0:
                        continue
                    lid = _to_int(row[i_lid]) if i_lid is not None and len(row) > i_lid else 0
                    raw_lvl = _to_int(row[i_lvl]) if i_lvl is not None and len(row) > i_lvl else 0
                    lcode = _resolve_stat_level(lid, raw_lvl)
                    key = (pid, yr, lcode)
                    agg = batting_agg.get(key)
                    if agg is None:
                        agg = {
                            "player_id": pid,
                            "season_year": yr,
                            "stat_type": "batting",
                            "level_code": lcode,
                            "g": 0, "gs": 0, "pa": 0, "ab": 0, "h": 0,
                            "doubles": 0, "triples": 0, "hr": 0, "r": 0, "rbi": 0,
                            "bb": 0, "hbp": 0, "sf": 0, "k": 0, "sb": 0,
                            "outs": 0, "w": 0, "l": 0, "sv": 0, "hld": 0,
                            "er": 0, "ha": 0, "hra": 0, "war": 0.0,
                            "source": "csv",
                        }
                        batting_agg[key] = agg
                    if i_g is not None and len(row) > i_g: agg["g"] += _to_int(row[i_g])
                    if i_gs is not None and len(row) > i_gs: agg["gs"] += _to_int(row[i_gs])
                    if i_pa is not None and len(row) > i_pa: agg["pa"] += _to_int(row[i_pa])
                    if i_ab is not None and len(row) > i_ab: agg["ab"] += _to_int(row[i_ab])
                    if i_h is not None and len(row) > i_h: agg["h"] += _to_int(row[i_h])
                    if i_2b is not None and len(row) > i_2b: agg["doubles"] += _to_int(row[i_2b])
                    if i_3b is not None and len(row) > i_3b: agg["triples"] += _to_int(row[i_3b])
                    if i_hr is not None and len(row) > i_hr: agg["hr"] += _to_int(row[i_hr])
                    if i_r is not None and len(row) > i_r: agg["r"] += _to_int(row[i_r])
                    if i_rbi is not None and len(row) > i_rbi: agg["rbi"] += _to_int(row[i_rbi])
                    if i_bb is not None and len(row) > i_bb: agg["bb"] += _to_int(row[i_bb])
                    if i_hp is not None and len(row) > i_hp: agg["hbp"] += _to_int(row[i_hp])
                    if i_sf is not None and len(row) > i_sf: agg["sf"] += _to_int(row[i_sf])
                    if i_k is not None and len(row) > i_k: agg["k"] += _to_int(row[i_k])
                    if i_sb is not None and len(row) > i_sb: agg["sb"] += _to_int(row[i_sb])
                    if i_war is not None and len(row) > i_war: agg["war"] += _to_float(row[i_war])

    pitching_agg: Dict[Tuple[int, int, str], Dict[str, Any]] = {}
    pit_csv = csv_dir / "players_career_pitching_stats.csv"
    if pit_csv.exists() and target_pid_strs:
        with pit_csv.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.reader(f)
            h = _read_csv_header_idx(reader)
            i_pid = h.get("player_id")
            i_yr = h.get("year")
            i_sp = h.get("split_id")
            if i_pid is not None and i_yr is not None:
                i_lid = h.get("league_id")
                i_lvl = h.get("level_id")
                i_g = h.get("g")
                i_gs = h.get("gs")
                i_outs = h.get("outs")
                i_ip = h.get("ip")
                i_ipf = h.get("ipf")
                i_w = h.get("w")
                i_l = h.get("l")
                i_s = h.get("s")
                i_hld = h.get("hld")
                i_er = h.get("er")
                i_ha = h.get("ha")
                i_hra = h.get("hra")
                i_bb = h.get("bb")
                i_k = h.get("k")
                i_war = h.get("war")
                for row in reader:
                    if not row or len(row) <= i_pid:
                        continue
                    pid_s = row[i_pid]
                    if pid_s not in target_pid_strs:
                        continue
                    if i_sp is not None and len(row) > i_sp and row[i_sp] != "1":
                        continue
                    yr_s = row[i_yr] if len(row) > i_yr else ""
                    if target_year_strs is not None and yr_s not in target_year_strs:
                        continue
                    pid = _to_int(pid_s)
                    yr = _to_int(yr_s)
                    if yr <= 0:
                        continue
                    lid = _to_int(row[i_lid]) if i_lid is not None and len(row) > i_lid else 0
                    raw_lvl = _to_int(row[i_lvl]) if i_lvl is not None and len(row) > i_lvl else 0
                    lcode = _resolve_stat_level(lid, raw_lvl)
                    key = (pid, yr, lcode)
                    agg = pitching_agg.get(key)
                    if agg is None:
                        agg = {
                            "player_id": pid,
                            "season_year": yr,
                            "stat_type": "pitching",
                            "level_code": lcode,
                            "g": 0, "gs": 0, "pa": 0, "ab": 0, "h": 0,
                            "doubles": 0, "triples": 0, "hr": 0, "r": 0, "rbi": 0,
                            "bb": 0, "hbp": 0, "sf": 0, "k": 0, "sb": 0,
                            "outs": 0, "w": 0, "l": 0, "sv": 0, "hld": 0,
                            "er": 0, "ha": 0, "hra": 0, "war": 0.0,
                            "source": "csv",
                        }
                        pitching_agg[key] = agg
                    if i_g is not None and len(row) > i_g: agg["g"] += _to_int(row[i_g])
                    if i_gs is not None and len(row) > i_gs: agg["gs"] += _to_int(row[i_gs])
                    if i_outs is not None and len(row) > i_outs:
                        outs_val = _to_int(row[i_outs])
                    else:
                        ip_w = _to_int(row[i_ip]) if i_ip is not None and len(row) > i_ip else 0
                        ip_f = _to_int(row[i_ipf]) if i_ipf is not None and len(row) > i_ipf else 0
                        outs_val = ip_w * 3 + ip_f
                    agg["outs"] += outs_val
                    if i_w is not None and len(row) > i_w: agg["w"] += _to_int(row[i_w])
                    if i_l is not None and len(row) > i_l: agg["l"] += _to_int(row[i_l])
                    if i_s is not None and len(row) > i_s: agg["sv"] += _to_int(row[i_s])
                    if i_hld is not None and len(row) > i_hld: agg["hld"] += _to_int(row[i_hld])
                    if i_er is not None and len(row) > i_er: agg["er"] += _to_int(row[i_er])
                    if i_ha is not None and len(row) > i_ha: agg["ha"] += _to_int(row[i_ha])
                    if i_hra is not None and len(row) > i_hra: agg["hra"] += _to_int(row[i_hra])
                    if i_bb is not None and len(row) > i_bb: agg["bb"] += _to_int(row[i_bb])
                    if i_k is not None and len(row) > i_k: agg["k"] += _to_int(row[i_k])
                    if i_war is not None and len(row) > i_war: agg["war"] += _to_float(row[i_war])

    player_stats_list: List[Dict[str, Any]] = []
    for rec in batting_agg.values():
        if rec["g"] > 0 or rec["pa"] > 0 or rec["ab"] > 0:
            rec["war"] = round(rec["war"], 2)
            player_stats_list.append(rec)
    for rec in pitching_agg.values():
        if rec["g"] > 0 or rec["outs"] > 0:
            rec["war"] = round(rec["war"], 2)
            player_stats_list.append(rec)

    now_iso = datetime.now().isoformat(timespec="seconds")
    players_list = list(players_by_id.values())
    for p in players_list:
        p["updated_at"] = now_iso

    players_list.sort(key=lambda x: (x["level_rank"], -x["ovr"], -x["pot"], x["name"]))

    return {
        "as_of_date": as_of_date,
        "season_year": season_year,
        "affiliates": affiliates,
        "players": players_list,
        "player_stats": player_stats_list,
        "all_team_abbrs": all_team_abbrs,
    }
