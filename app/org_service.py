from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .database import get_conn
from .parsers.csv_exports import find_csv_dir, parse_org_roster_from_csv


def _format_ip(outs: int) -> str:
    return f"{outs // 3}.{outs % 3}"


def _calc_batting_line(row: Dict[str, Any]) -> Dict[str, Any]:
    ab = int(row.get("ab") or 0)
    h = int(row.get("h") or 0)
    d = int(row.get("doubles") or 0)
    t = int(row.get("triples") or 0)
    hr = int(row.get("hr") or 0)
    bb = int(row.get("bb") or 0)
    hbp = int(row.get("hbp") or 0)
    sf = int(row.get("sf") or 0)
    pa = int(row.get("pa") or 0)
    if pa <= 0:
        pa = ab + bb + hbp + sf
    avg = (h / ab) if ab > 0 else 0.0
    obp_den = ab + bb + hbp + sf
    obp = ((h + bb + hbp) / obp_den) if obp_den > 0 else 0.0
    tb = (h - d - t - hr) + 2 * d + 3 * t + 4 * hr
    slg = (tb / ab) if ab > 0 else 0.0
    ops = obp + slg
    return {
        "stat_type": "batting",
        "season_year": int(row.get("season_year") or 0),
        "level_code": row.get("level_code") or "",
        "source": row.get("source") or "csv",
        "g": int(row.get("g") or 0),
        "pa": pa,
        "ab": ab,
        "h": h,
        "doubles": d,
        "triples": t,
        "hr": hr,
        "r": int(row.get("r") or 0),
        "rbi": int(row.get("rbi") or 0),
        "bb": bb,
        "k": int(row.get("k") or 0),
        "sb": int(row.get("sb") or 0),
        "avg": round(avg, 3),
        "obp": round(obp, 3),
        "slg": round(slg, 3),
        "ops": round(ops, 3),
        "war": row.get("war"),
    }


def _calc_pitching_line(row: Dict[str, Any]) -> Dict[str, Any]:
    outs = int(row.get("outs") or 0)
    er = int(row.get("er") or 0)
    ha = int(row.get("ha") or 0)
    bb = int(row.get("bb") or 0)
    k = int(row.get("k") or 0)
    ip = outs / 3.0
    era = (er * 9.0 / ip) if ip > 0 else 0.0
    whip = ((ha + bb) / ip) if ip > 0 else 0.0
    k9 = (k * 9.0 / ip) if ip > 0 else 0.0
    bb9 = (bb * 9.0 / ip) if ip > 0 else 0.0
    return {
        "stat_type": "pitching",
        "season_year": int(row.get("season_year") or 0),
        "level_code": row.get("level_code") or "",
        "source": row.get("source") or "csv",
        "g": int(row.get("g") or 0),
        "gs": int(row.get("gs") or 0),
        "outs": outs,
        "ip_display": _format_ip(outs),
        "w": int(row.get("w") or 0),
        "l": int(row.get("l") or 0),
        "sv": int(row.get("sv") or 0),
        "hld": int(row.get("hld") or 0),
        "er": er,
        "ha": ha,
        "hra": int(row.get("hra") or 0),
        "bb": bb,
        "k": k,
        "era": round(era, 2),
        "whip": round(whip, 2),
        "k9": round(k9, 1),
        "bb9": round(bb9, 1),
        "war": row.get("war"),
    }


def _pick_primary_stat(
    stats_list: List[Dict[str, Any]],
    is_pitcher: bool,
    season_year: Optional[int],
) -> Optional[Dict[str, Any]]:
    want_type = "pitching" if is_pitcher else "batting"
    cands = [s for s in stats_list if s["stat_type"] == want_type]
    if not cands:
        return None
    # Prefer current season_year if player has any games/PA/outs in it, else most recent year
    cur_cands = [s for s in cands if season_year and s["season_year"] == season_year]
    pool = cur_cands if cur_cands else cands
    max_yr = max(s["season_year"] for s in pool)
    pool = [s for s in pool if s["season_year"] == max_yr]
    if len(pool) == 1:
        return pool[0]
    # Combine multi-level stints within the same season, tagging highest level reached
    level_order = {"MLB": 1, "AAA": 2, "AA": 3, "A+": 4, "A": 5, "R": 6, "INT": 7}
    pool.sort(key=lambda x: level_order.get(x["level_code"], 9))
    top_lvl = pool[0]["level_code"]
    src = "live_boxscore" if any(s.get("source") == "live_boxscore" for s in pool) else "csv"
    if is_pitcher:
        merged = {
            "season_year": max_yr,
            "level_code": top_lvl,
            "source": src,
            "g": sum(s["g"] for s in pool),
            "gs": sum(s["gs"] for s in pool),
            "outs": sum(s["outs"] for s in pool),
            "w": sum(s["w"] for s in pool),
            "l": sum(s["l"] for s in pool),
            "sv": sum(s["sv"] for s in pool),
            "hld": sum(s["hld"] for s in pool),
            "er": sum(s["er"] for s in pool),
            "ha": sum(s["ha"] for s in pool),
            "hra": sum(s["hra"] for s in pool),
            "bb": sum(s["bb"] for s in pool),
            "k": sum(s["k"] for s in pool),
            "war": round(sum((s.get("war") or 0.0) for s in pool), 2),
        }
        return _calc_pitching_line(merged)
    else:
        merged = {
            "season_year": max_yr,
            "level_code": top_lvl,
            "source": src,
            "g": sum(s["g"] for s in pool),
            "pa": sum(s["pa"] for s in pool),
            "ab": sum(s["ab"] for s in pool),
            "h": sum(s["h"] for s in pool),
            "doubles": sum(s["doubles"] for s in pool),
            "triples": sum(s["triples"] for s in pool),
            "hr": sum(s["hr"] for s in pool),
            "r": sum(s["r"] for s in pool),
            "rbi": sum(s["rbi"] for s in pool),
            "bb": sum(s["bb"] for s in pool),
            "hbp": 0,
            "sf": 0,
            "k": sum(s["k"] for s in pool),
            "sb": sum(s["sb"] for s in pool),
            "war": round(sum((s.get("war") or 0.0) for s in pool), 2),
        }
        return _calc_batting_line(merged)


def _evaluate_readiness(
    p: Dict[str, Any],
    stat: Optional[Dict[str, Any]],
    ovr_delta: Optional[int],
    pot_delta: Optional[int],
) -> Dict[str, Optional[str]]:
    """
    Computes promotion / call-up readiness tag, reason, and stock trend tag.
    """
    lvl = p["level_code"]
    ovr = p["ovr"]
    is_pitcher = p["position"] == 1
    is_il = bool(p["is_il"])

    trend_tag: Optional[str] = None
    if (ovr_delta is not None and ovr_delta >= 3) or (pot_delta is not None and pot_delta >= 5):
        trend_tag = "stock_up"
    elif (ovr_delta is not None and ovr_delta <= -3) or (pot_delta is not None and pot_delta <= -5):
        trend_tag = "stock_down"

    readiness_tag: Optional[str] = None
    readiness_reason: Optional[str] = None

    if not is_il and lvl != "MLB":
        # Check strong stat dominance
        stat_hot = False
        stat_cold = False
        stat_desc = ""
        if stat:
            if is_pitcher:
                if stat["outs"] >= 30:
                    if stat["era"] <= 3.10 and stat["whip"] <= 1.15:
                        stat_hot = True
                        stat_desc = f"ERA {stat['era']:.2f} ({stat['ip_display']}IP)"
                    elif stat["outs"] >= 45 and stat["era"] >= 5.80:
                        stat_cold = True
                        stat_desc = f"ERA {stat['era']:.2f} 부진"
            else:
                if stat["pa"] >= 40:
                    if stat["ops"] >= 0.860:
                        stat_hot = True
                        stat_desc = f"OPS {stat['ops']:.3f} ({stat['pa']}PA)"
                    elif stat["pa"] >= 60 and stat["ops"] < 0.600:
                        stat_cold = True
                        stat_desc = f"OPS {stat['ops']:.3f} 부진"

        # 1. MLB Call-up Ready (AAA / AA)
        if lvl in ("AAA", "AA"):
            if ovr >= 45:
                readiness_tag = "callup"
                readiness_reason = f"{lvl} · OVR {ovr}" + (f" · {stat_desc}" if stat_hot else " (빅리그 즉시전력)")
            elif ovr >= 40 and stat_hot:
                readiness_tag = "callup"
                readiness_reason = f"{lvl} · OVR {ovr} · {stat_desc}"

        # 2. Minor Level Promotion Ready
        if readiness_tag is None and lvl in ("AA", "A+", "A", "R"):
            ovr_bench = {"R": 30, "A": 35, "A+": 40, "AA": 43}.get(lvl, 99)
            if stat_hot:
                readiness_tag = "promote"
                readiness_reason = f"{lvl} 상위 성적 · {stat_desc}"
            elif ovr >= ovr_bench:
                readiness_tag = "promote"
                readiness_reason = f"{lvl} 대비 높은 OVR ({ovr})"

        if readiness_tag is None and stat_cold:
            readiness_tag = "slump"
            readiness_reason = f"{lvl} · {stat_desc}"
            if trend_tag is None:
                trend_tag = "stock_down"

    return {
        "readiness_tag": readiness_tag,
        "readiness_reason": readiness_reason,
        "trend_tag": trend_tag,
    }


def import_org_roster_from_save(save_id: int, org_team_id: int) -> Dict[str, Any]:
    """
    Imports MLB + all minor league affiliates and active players for `org_team_id`
    from `{save_path}/import_export/csv/` into SQLite.
    """
    with get_conn() as conn:
        save_row = conn.execute(
            "SELECT id, name, path FROM saves WHERE id = ?", (save_id,)
        ).fetchone()
        if not save_row:
            raise ValueError("활성 세이브를 찾을 수 없습니다.")
        save_path = Path(save_row["path"])

    csv_dir = find_csv_dir(save_path)
    if csv_dir is None:
        raise FileNotFoundError(
            f"OOTP CSV 내보내기 폴더를 찾을 수 없습니다: {save_path / 'import_export' / 'csv'}\n"
            "OOTP 게임 내에서 [Game Settings → Database → Database Tools → Export Data to CSV Files]를 먼저 실행해주세요."
        )

    parsed = parse_org_roster_from_csv(csv_dir, org_team_id)
    affiliates = parsed["affiliates"]
    players = parsed["players"]
    player_stats = parsed.get("player_stats") or []
    all_team_abbrs = parsed.get("all_team_abbrs") or {}
    as_of_date = parsed["as_of_date"]
    season_year = parsed["season_year"]
    now_iso = datetime.now().isoformat(timespec="seconds")
    snap_date = as_of_date or now_iso[:10]

    # Build quick stats lookup per player for snapshot storage
    stats_by_pid: Dict[int, List[Dict[str, Any]]] = {}
    for st in player_stats:
        calc = _calc_pitching_line(st) if st["stat_type"] == "pitching" else _calc_batting_line(st)
        stats_by_pid.setdefault(st["player_id"], []).append(calc)

    with get_conn() as conn:
        if all_team_abbrs:
            conn.executemany(
                "UPDATE teams SET abbr = ? WHERE save_id = ? AND team_id = ?",
                [(ab, save_id, tid) for tid, ab in all_team_abbrs.items()],
            )
        conn.execute(
            "DELETE FROM org_affiliates WHERE save_id = ? AND org_team_id = ?",
            (save_id, org_team_id),
        )
        conn.execute(
            "DELETE FROM org_roster_players WHERE save_id = ? AND org_team_id = ?",
            (save_id, org_team_id),
        )
        conn.execute(
            "DELETE FROM org_player_stats WHERE save_id = ? AND org_team_id = ?",
            (save_id, org_team_id),
        )

        conn.executemany(
            """INSERT INTO org_affiliates
               (save_id, org_team_id, team_id, league_id, team_name, team_abbr,
                league_name, league_abbr, level_code, level_rank)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    save_id,
                    org_team_id,
                    a["team_id"],
                    a["league_id"],
                    a["team_name"],
                    a["team_abbr"],
                    a["league_name"],
                    a["league_abbr"],
                    a["level_code"],
                    a["level_rank"],
                )
                for a in affiliates
            ],
        )

        conn.executemany(
            """INSERT INTO org_roster_players
               (save_id, org_team_id, player_id, team_id, league_id, level_code, level_rank,
                name, first_name, last_name, age, bats, throws, position, pos_label, role,
                ovr, pot, secondary_positions, is_active, is_40man, is_il, is_il60,
                injury_days_left, is_int_complex, is_dfa, dfa_days_left, is_waivers,
                waivers_days_left, rule5_years_protected, options_used,
                mlb_service_years, mlb_service_days, pro_service_years,
                contract_years, contract_current_year, contract_salary, fa_years_left,
                is_major_contract, draft_year, draft_round, draft_pick, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    save_id,
                    org_team_id,
                    p["player_id"],
                    p["team_id"],
                    p["league_id"],
                    p["level_code"],
                    p["level_rank"],
                    p["name"],
                    p["first_name"],
                    p["last_name"],
                    p["age"],
                    p["bats"],
                    p["throws"],
                    p["position"],
                    p["pos_label"],
                    p["role"],
                    p["ovr"],
                    p["pot"],
                    p["secondary_positions"],
                    p["is_active"],
                    p["is_40man"],
                    p["is_il"],
                    p["is_il60"],
                    p["injury_days_left"],
                    p["is_int_complex"],
                    p["is_dfa"],
                    p["dfa_days_left"],
                    p["is_waivers"],
                    p["waivers_days_left"],
                    p["rule5_years_protected"],
                    p["options_used"],
                    p["mlb_service_years"],
                    p["mlb_service_days"],
                    p["pro_service_years"],
                    p["contract_years"],
                    p["contract_current_year"],
                    p["contract_salary"],
                    p["fa_years_left"],
                    p["is_major_contract"],
                    p["draft_year"],
                    p["draft_round"],
                    p["draft_pick"],
                    p["updated_at"],
                )
                for p in players
            ],
        )

        if player_stats:
            conn.executemany(
                """INSERT OR REPLACE INTO org_player_stats
                   (save_id, org_team_id, player_id, season_year, stat_type, level_code,
                    g, gs, pa, ab, h, doubles, triples, hr, r, rbi, bb, hbp, sf, k, sb,
                    outs, w, l, sv, hld, er, ha, hra, war, source)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        save_id, org_team_id, s["player_id"], s["season_year"], s["stat_type"], s["level_code"],
                        s["g"], s["gs"], s["pa"], s["ab"], s["h"], s["doubles"], s["triples"], s["hr"],
                        s["r"], s["rbi"], s["bb"], s["hbp"], s["sf"], s["k"], s["sb"],
                        s["outs"], s["w"], s["l"], s["sv"], s["hld"], s["er"], s["ha"], s["hra"],
                        s["war"], s.get("source", "csv"),
                    )
                    for s in player_stats
                ],
            )

        # Save historical snapshot for Stock Up / Stock Down comparison
        snap_rows = []
        for p in players:
            is_pit = p["position"] == 1
            prim = _pick_primary_stat(stats_by_pid.get(p["player_id"], []), is_pit, season_year)
            snap_ops = prim["ops"] if (prim and not is_pit) else None
            snap_era = prim["era"] if (prim and is_pit) else None
            snap_pa = prim["pa"] if (prim and not is_pit) else 0
            snap_outs = prim["outs"] if (prim and is_pit) else 0
            snap_rows.append((
                save_id, org_team_id, snap_date, p["player_id"],
                p["level_code"], p["level_rank"], p["ovr"], p["pot"],
                snap_ops, snap_era, snap_pa, snap_outs,
            ))
        if snap_rows:
            conn.executemany(
                """INSERT OR REPLACE INTO org_player_snapshots
                   (save_id, org_team_id, as_of_date, player_id, level_code, level_rank,
                    ovr, pot, ops, era, pa, outs)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                snap_rows,
            )

        conn.execute(
            """INSERT OR REPLACE INTO org_csv_imports
               (save_id, org_team_id, as_of_date, season_year, imported_at, affiliate_count, player_count)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (save_id, org_team_id, as_of_date, season_year, now_iso, len(affiliates), len(players)),
        )

    level_counts: Dict[str, int] = {}
    for p in players:
        lc = p["level_code"]
        level_counts[lc] = level_counts.get(lc, 0) + 1

    return {
        "ok": True,
        "org_team_id": org_team_id,
        "as_of_date": as_of_date,
        "season_year": season_year,
        "imported_at": now_iso,
        "affiliate_count": len(affiliates),
        "player_count": len(players),
        "level_counts": level_counts,
    }


def fetch_org_roster(
    conn,
    save_id: int,
    org_team_id: int,
    level: Optional[str] = None,
    pos: Optional[str] = None,
    q: Optional[str] = None,
    only_40man: bool = False,
    only_prospects: bool = False,
    exclude_il: bool = False,
    loc_player: Optional[Callable[[str, Optional[int]], str]] = None,
    loc_team: Optional[Callable[[str], str]] = None,
) -> Dict[str, Any]:
    """
    Returns affiliates, import metadata, level summary, and filtered roster players.
    """
    imp_row = conn.execute(
        """SELECT as_of_date, season_year, imported_at, affiliate_count, player_count
           FROM org_csv_imports
           WHERE save_id = ? AND org_team_id = ?""",
        (save_id, org_team_id),
    ).fetchone()

    aff_rows = conn.execute(
        """SELECT team_id, league_id, team_name, team_abbr, league_name, league_abbr, level_code, level_rank
           FROM org_affiliates
           WHERE save_id = ? AND org_team_id = ?
           ORDER BY level_rank ASC, team_id ASC""",
        (save_id, org_team_id),
    ).fetchall()

    all_rows = conn.execute(
        """SELECT *
           FROM org_roster_players
           WHERE save_id = ? AND org_team_id = ?
           ORDER BY level_rank ASC, ovr DESC, pot DESC, name ASC""",
        (save_id, org_team_id),
    ).fetchall()

    ms_row = conn.execute(
        "SELECT value FROM app_settings WHERE key = 'minor_stats_mode'"
    ).fetchone()
    minor_stats_mode = ms_row["value"] if ms_row and ms_row["value"] in ("stats_file", "live_boxscore") else "stats_file"

    season_year = int(imp_row["season_year"]) if (imp_row and imp_row["season_year"]) else None
    cur_as_of = imp_row["as_of_date"] if imp_row else None

    # Load CSV stats from org_player_stats
    stats_by_pid: Dict[int, List[Dict[str, Any]]] = {}
    for sr in conn.execute(
        """SELECT * FROM org_player_stats
           WHERE save_id = ? AND org_team_id = ?""",
        (save_id, org_team_id),
    ):
        d = dict(sr)
        calc = _calc_pitching_line(d) if d["stat_type"] == "pitching" else _calc_batting_line(d)
        stats_by_pid.setdefault(int(d["player_id"]), []).append(calc)

    # Map affiliate team_id -> level_code for live boxscore stats
    team_level_by_id: Dict[int, str] = {int(a["team_id"]): a["level_code"] for a in aff_rows}
    live_minor_games_count = 0
    if season_year:
        live_minor_games_count = int(
            conn.execute(
                "SELECT COUNT(*) FROM org_minor_games WHERE save_id = ? AND season = ?",
                (save_id, season_year),
            ).fetchone()[0]
        )

    # If live_boxscore mode is enabled, merge current-season boxscore stats when newer/more games
    if minor_stats_mode == "live_boxscore" and season_year and team_level_by_id:
        aff_tids = list(team_level_by_id.keys())
        ph = ",".join("?" for _ in aff_tids)
        # Minor batting
        for lr in conn.execute(
            f"""SELECT player_id, team_id,
                       COUNT(*) AS g, SUM(ab) AS ab, SUM(r) AS r, SUM(h) AS h,
                       SUM(doubles) AS doubles, SUM(triples) AS triples, SUM(hr) AS hr,
                       SUM(rbi) AS rbi, SUM(bb) AS bb, SUM(hbp) AS hbp, SUM(sf) AS sf,
                       SUM(k) AS k, SUM(sb) AS sb
                FROM org_minor_game_batting
                WHERE save_id = ? AND season = ? AND team_id IN ({ph})
                GROUP BY player_id, team_id""",
            [save_id, season_year] + aff_tids,
        ):
            pid = int(lr["player_id"])
            lcode = team_level_by_id.get(int(lr["team_id"]), "MIN")
            line = _calc_batting_line({
                **dict(lr),
                "season_year": season_year,
                "level_code": lcode,
                "pa": 0,
                "source": "live_boxscore",
            })
            cur_list = stats_by_pid.setdefault(pid, [])
            replaced = False
            for idx, existing in enumerate(cur_list):
                if (
                    existing["stat_type"] == "batting"
                    and existing["season_year"] == season_year
                    and existing["level_code"] == lcode
                ):
                    if line["g"] >= existing["g"]:
                        cur_list[idx] = line
                    replaced = True
                    break
            if not replaced:
                cur_list.append(line)

        # Minor pitching
        for lr in conn.execute(
            f"""SELECT player_id, team_id,
                       COUNT(*) AS g, SUM(is_starter) AS gs, SUM(outs) AS outs,
                       SUM(w) AS w, SUM(l) AS l, SUM(sv) AS sv, SUM(hld) AS hld,
                       SUM(er) AS er, SUM(h) AS ha, SUM(hr) AS hra, SUM(bb) AS bb, SUM(k) AS k
                FROM org_minor_game_pitching
                WHERE save_id = ? AND season = ? AND team_id IN ({ph})
                GROUP BY player_id, team_id""",
            [save_id, season_year] + aff_tids,
        ):
            pid = int(lr["player_id"])
            lcode = team_level_by_id.get(int(lr["team_id"]), "MIN")
            line = _calc_pitching_line({
                **dict(lr),
                "season_year": season_year,
                "level_code": lcode,
                "source": "live_boxscore",
            })
            cur_list = stats_by_pid.setdefault(pid, [])
            replaced = False
            for idx, existing in enumerate(cur_list):
                if (
                    existing["stat_type"] == "pitching"
                    and existing["season_year"] == season_year
                    and existing["level_code"] == lcode
                ):
                    if line["g"] >= existing["g"]:
                        cur_list[idx] = line
                    replaced = True
                    break
            if not replaced:
                cur_list.append(line)

        # MLB live batting & pitching for focus team
        for lr in conn.execute(
            """SELECT player_id,
                      COUNT(*) AS g, SUM(ab) AS ab, SUM(r) AS r, SUM(h) AS h,
                      SUM(doubles) AS doubles, SUM(triples) AS triples, SUM(hr) AS hr,
                      SUM(rbi) AS rbi, SUM(bb) AS bb, SUM(hbp) AS hbp, SUM(sf) AS sf,
                      SUM(k) AS k, SUM(sb) AS sb
               FROM game_batting
               WHERE save_id = ? AND season = ? AND team_id = ?
               GROUP BY player_id""",
            (save_id, season_year, org_team_id),
        ):
            pid = int(lr["player_id"])
            line = _calc_batting_line({
                **dict(lr),
                "season_year": season_year,
                "level_code": "MLB",
                "pa": 0,
                "source": "live_boxscore",
            })
            cur_list = stats_by_pid.setdefault(pid, [])
            replaced = False
            for idx, existing in enumerate(cur_list):
                if (
                    existing["stat_type"] == "batting"
                    and existing["season_year"] == season_year
                    and existing["level_code"] == "MLB"
                ):
                    if line["g"] >= existing["g"]:
                        cur_list[idx] = line
                    replaced = True
                    break
            if not replaced:
                cur_list.append(line)

        for lr in conn.execute(
            """SELECT player_id,
                      COUNT(*) AS g, SUM(is_starter) AS gs, SUM(outs) AS outs,
                      SUM(w) AS w, SUM(l) AS l, SUM(sv) AS sv, SUM(hld) AS hld,
                      SUM(er) AS er, SUM(h) AS ha, SUM(hr) AS hra, SUM(bb) AS bb, SUM(k) AS k
               FROM game_pitching
               WHERE save_id = ? AND season = ? AND team_id = ?
               GROUP BY player_id""",
            (save_id, season_year, org_team_id),
        ):
            pid = int(lr["player_id"])
            line = _calc_pitching_line({
                **dict(lr),
                "season_year": season_year,
                "level_code": "MLB",
                "source": "live_boxscore",
            })
            cur_list = stats_by_pid.setdefault(pid, [])
            replaced = False
            for idx, existing in enumerate(cur_list):
                if (
                    existing["stat_type"] == "pitching"
                    and existing["season_year"] == season_year
                    and existing["level_code"] == "MLB"
                ):
                    if line["g"] >= existing["g"]:
                        cur_list[idx] = line
                    replaced = True
                    break
            if not replaced:
                cur_list.append(line)

    # Load previous snapshot for Stock Up / Stock Down deltas
    prev_snap_date: Optional[str] = None
    prev_snaps: Dict[int, Dict[str, Any]] = {}
    if cur_as_of:
        ps_row = conn.execute(
            """SELECT MAX(as_of_date) FROM org_player_snapshots
               WHERE save_id = ? AND org_team_id = ? AND as_of_date < ?""",
            (save_id, org_team_id, cur_as_of),
        ).fetchone()
        if ps_row and ps_row[0]:
            prev_snap_date = ps_row[0]
            for sr in conn.execute(
                """SELECT player_id, level_code, level_rank, ovr, pot
                   FROM org_player_snapshots
                   WHERE save_id = ? AND org_team_id = ? AND as_of_date = ?""",
                (save_id, org_team_id, prev_snap_date),
            ):
                prev_snaps[int(sr["player_id"])] = dict(sr)

    team_name_by_id: Dict[int, str] = {}
    team_abbr_by_id: Dict[int, str] = {}
    affiliates: List[Dict[str, Any]] = []
    team_counts: Dict[int, int] = {}
    level_counts: Dict[str, int] = {}
    pos_counts: Dict[str, int] = {}
    level_depth_acc: Dict[str, Dict[str, Any]] = {}
    alerts_counts = {
        "dfa_waivers": 0,
        "rule5": 0,
        "fa_expiring": 0,
        "no_options": 0,
        "il": 0,
    }

    for r in all_rows:
        tid = r["team_id"]
        if not r["is_int_complex"]:
            team_counts[tid] = team_counts.get(tid, 0) + 1
        lc = r["level_code"]
        level_counts[lc] = level_counts.get(lc, 0) + 1
        pl = r["pos_label"]
        pos_counts[pl] = pos_counts.get(pl, 0) + 1

    for a in aff_rows:
        tname = a["team_name"]
        disp_tname = loc_team(tname) if loc_team else tname
        team_name_by_id[a["team_id"]] = disp_tname
        team_abbr_by_id[a["team_id"]] = a["team_abbr"] or ""
        affiliates.append({
            "team_id": a["team_id"],
            "league_id": a["league_id"],
            "team_name": disp_tname,
            "raw_team_name": tname,
            "team_abbr": a["team_abbr"] or "",
            "league_name": a["league_name"] or "",
            "league_abbr": a["league_abbr"] or "",
            "level_code": a["level_code"],
            "level_rank": a["level_rank"],
            "player_count": team_counts.get(a["team_id"], 0),
        })

    q_norm = (q or "").strip().lower()
    lvl_norm = (level or "").strip().upper()
    pos_norm = (pos or "").strip().upper()

    fav_ids = {
        int(fr["player_id"])
        for fr in conn.execute(
            "SELECT player_id FROM org_player_favorites WHERE save_id = ? AND org_team_id = ?",
            (save_id, org_team_id),
        )
    }

    players: List[Dict[str, Any]] = []
    for r in all_rows:
        pid = int(r["player_id"])
        is_pitcher = r["position"] == 1
        prim_stat = _pick_primary_stat(stats_by_pid.get(pid, []), is_pitcher, season_year)

        ps = prev_snaps.get(pid)
        ovr_delta = (int(r["ovr"]) - int(ps["ovr"])) if ps is not None else None
        pot_delta = (int(r["pot"]) - int(ps["pot"])) if ps is not None else None
        prev_level_code = ps["level_code"] if ps is not None else None
        level_moved = (int(ps["level_rank"]) - int(r["level_rank"])) if ps is not None else 0

        # Rule 5 eligibility heuristic: not on 40-man and 0 years protected
        is_rule5_eligible = (
            1
            if (not r["is_40man"] and r["rule5_years_protected"] == 0 and r["pro_service_years"] >= 3)
            else 0
        )

        diag = _evaluate_readiness(r, prim_stat, ovr_delta, pot_delta)

        # Accumulate org-wide farm summary & alerts before client filters
        lc = r["level_code"]
        ld = level_depth_acc.get(lc)
        if ld is None:
            ld = {
                "level_code": lc,
                "level_rank": int(r["level_rank"]),
                "count": 0,
                "age_sum": 0,
                "ovr_sum": 0,
                "pot_sum": 0,
                "prospects": 0,
                "il_count": 0,
                "callup_count": 0,
                "promote_count": 0,
            }
            level_depth_acc[lc] = ld
        ld["count"] += 1
        ld["age_sum"] += int(r["age"] or 0)
        ld["ovr_sum"] += int(r["ovr"] or 0)
        ld["pot_sum"] += int(r["pot"] or 0)
        if r["mlb_service_days"] <= 75:
            ld["prospects"] += 1
        if r["is_il"]:
            ld["il_count"] += 1
        if diag["readiness_tag"] == "callup":
            ld["callup_count"] += 1
        elif diag["readiness_tag"] == "promote":
            ld["promote_count"] += 1

        if r["is_dfa"] or r["is_waivers"]:
            alerts_counts["dfa_waivers"] += 1
        if is_rule5_eligible:
            alerts_counts["rule5"] += 1
        if r["is_major_contract"] and r["fa_years_left"] == 0:
            alerts_counts["fa_expiring"] += 1
        if r["is_40man"] and r["options_used"] >= 3:
            alerts_counts["no_options"] += 1
        if r["is_il"]:
            alerts_counts["il"] += 1

        if lvl_norm and r["level_code"].upper() != lvl_norm:
            continue
        if pos_norm:
            if pos_norm == "P":
                if r["position"] != 1:
                    continue
            elif pos_norm == "RP":
                if r["pos_label"] not in ("RP", "CL"):
                    continue
            elif pos_norm == "OF":
                if r["pos_label"] not in ("LF", "CF", "RF"):
                    continue
            elif pos_norm == "IF":
                if r["pos_label"] not in ("1B", "2B", "3B", "SS"):
                    continue
            elif r["pos_label"].upper() != pos_norm:
                continue
        if only_40man and not r["is_40man"]:
            continue
        if only_prospects and r["mlb_service_days"] > 75:
            continue
        if exclude_il and r["is_il"]:
            continue

        raw_name = r["name"]
        disp_name = loc_player(raw_name, r["player_id"]) if loc_player else raw_name

        if q_norm:
            hay = f"{raw_name} {disp_name} {r['pos_label']} {r['secondary_positions'] or ''}".lower()
            if q_norm not in hay:
                continue

        players.append({
            "player_id": r["player_id"],
            "team_id": r["team_id"],
            "team_name": "국제 콤플렉스" if r["is_int_complex"] else team_name_by_id.get(r["team_id"], ""),
            "team_abbr": "INT" if r["is_int_complex"] else team_abbr_by_id.get(r["team_id"], ""),
            "league_id": r["league_id"],
            "level_code": r["level_code"],
            "level_rank": r["level_rank"],
            "name": disp_name,
            "raw_name": raw_name,
            "age": r["age"],
            "bats": r["bats"] or "R",
            "throws": r["throws"] or "R",
            "position": r["position"],
            "pos_label": r["pos_label"],
            "role": r["role"],
            "ovr": r["ovr"],
            "pot": r["pot"],
            "ovr_delta": ovr_delta,
            "pot_delta": pot_delta,
            "prev_level_code": prev_level_code,
            "level_moved": level_moved,
            "season_stat": prim_stat,
            "readiness_tag": diag["readiness_tag"],
            "readiness_reason": diag["readiness_reason"],
            "trend_tag": diag["trend_tag"],
            "secondary_positions": [x for x in (r["secondary_positions"] or "").split(",") if x],
            "is_active": bool(r["is_active"]),
            "is_40man": bool(r["is_40man"]),
            "is_il": bool(r["is_il"]),
            "is_il60": bool(r["is_il60"]),
            "injury_days_left": r["injury_days_left"],
            "is_int_complex": bool(r["is_int_complex"]),
            "is_dfa": bool(r["is_dfa"]),
            "dfa_days_left": r["dfa_days_left"],
            "is_waivers": bool(r["is_waivers"]),
            "waivers_days_left": r["waivers_days_left"],
            "rule5_years_protected": r["rule5_years_protected"],
            "is_rule5_eligible": bool(is_rule5_eligible),
            "options_used": r["options_used"],
            "options_left": max(0, 3 - r["options_used"]),
            "mlb_service_years": r["mlb_service_years"],
            "mlb_service_days": r["mlb_service_days"],
            "pro_service_years": r["pro_service_years"],
            "contract_years": r["contract_years"],
            "contract_current_year": r["contract_current_year"],
            "contract_salary": r["contract_salary"],
            "fa_years_left": r["fa_years_left"],
            "is_major_contract": bool(r["is_major_contract"]),
            "is_prospect": r["mlb_service_days"] <= 75,
            "is_favorite": pid in fav_ids,
            "draft_year": r["draft_year"],
            "draft_round": r["draft_round"],
            "draft_pick": r["draft_pick"],
        })

    aff_by_level = {a["level_code"]: a["team_name"] for a in affiliates}
    level_depth = []
    for lc, ld in sorted(level_depth_acc.items(), key=lambda kv: kv[1]["level_rank"]):
        cnt = max(1, ld["count"])
        level_depth.append({
            "level_code": lc,
            "level_rank": ld["level_rank"],
            "team_name": aff_by_level.get(lc, lc),
            "count": ld["count"],
            "avg_age": round(ld["age_sum"] / cnt, 1),
            "avg_ovr": round(ld["ovr_sum"] / cnt, 1),
            "avg_pot": round(ld["pot_sum"] / cnt, 1),
            "prospects": ld["prospects"],
            "il_count": ld["il_count"],
            "callup_count": ld["callup_count"],
            "promote_count": ld["promote_count"],
        })

    return {
        "imported": imp_row is not None,
        "meta": dict(imp_row) if imp_row else None,
        "org_team_id": org_team_id,
        "affiliates": affiliates,
        "level_counts": level_counts,
        "pos_counts": pos_counts,
        "total_org_players": len(all_rows),
        "filtered_count": len(players),
        "favorite_count": len(fav_ids),
        "farm_summary": {
            "minor_stats_mode": minor_stats_mode,
            "live_minor_games_count": live_minor_games_count,
            "prev_snapshot_date": prev_snap_date,
            "level_depth": level_depth,
            "alerts_counts": alerts_counts,
        },
        "players": players,
    }


def toggle_org_player_favorite(
    conn,
    save_id: int,
    org_team_id: int,
    player_id: int,
    is_favorite: Optional[bool] = None,
) -> Dict[str, Any]:
    """Toggle or set favorite flag for an organization player."""
    row = conn.execute(
        "SELECT 1 FROM org_player_favorites WHERE save_id = ? AND org_team_id = ? AND player_id = ?",
        (save_id, org_team_id, player_id),
    ).fetchone()
    currently_fav = row is not None
    target_fav = (not currently_fav) if is_favorite is None else bool(is_favorite)

    if target_fav and not currently_fav:
        now_iso = datetime.now().isoformat(timespec="seconds")
        conn.execute(
            """INSERT OR REPLACE INTO org_player_favorites
               (save_id, org_team_id, player_id, created_at)
               VALUES (?, ?, ?, ?)""",
            (save_id, org_team_id, player_id, now_iso),
        )
    elif (not target_fav) and currently_fav:
        conn.execute(
            "DELETE FROM org_player_favorites WHERE save_id = ? AND org_team_id = ? AND player_id = ?",
            (save_id, org_team_id, player_id),
        )

    cnt_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM org_player_favorites WHERE save_id = ? AND org_team_id = ?",
        (save_id, org_team_id),
    ).fetchone()
    return {
        "player_id": int(player_id),
        "is_favorite": target_fav,
        "favorite_count": int(cnt_row["cnt"]) if cnt_row else 0,
    }


def _fetch_board_slots(conn, board_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """SELECT player_id, pos_box, slot_key, sort_order, note
           FROM org_gm_board_slots
           WHERE board_id = ?
           ORDER BY pos_box, slot_key, sort_order, player_id""",
        (board_id,),
    ).fetchall()
    return [
        {
            "player_id": int(r["player_id"]),
            "pos_box": str(r["pos_box"]),
            "slot_key": str(r["slot_key"]),
            "sort_order": int(r["sort_order"]),
            "note": str(r["note"] or ""),
        }
        for r in rows
    ]


def list_gm_boards(conn, save_id: int, org_team_id: int) -> Dict[str, Any]:
    """List GM planning boards for a save+org, auto-creating a default board if none exist."""
    rows = conn.execute(
        """SELECT id, name, is_default, created_at, updated_at
           FROM org_gm_boards
           WHERE save_id = ? AND org_team_id = ?
           ORDER BY is_default DESC, id ASC""",
        (save_id, org_team_id),
    ).fetchall()

    if not rows:
        now_iso = datetime.now().isoformat(timespec="seconds")
        cur = conn.execute(
            """INSERT INTO org_gm_boards (save_id, org_team_id, name, is_default, created_at, updated_at)
               VALUES (?, ?, ?, 1, ?, ?)""",
            (save_id, org_team_id, "기본 시즌 구상", now_iso, now_iso),
        )
        new_id = int(cur.lastrowid)
        rows = conn.execute(
            "SELECT id, name, is_default, created_at, updated_at FROM org_gm_boards WHERE id = ?",
            (new_id,),
        ).fetchall()

    boards = []
    for r in rows:
        bid = int(r["id"])
        boards.append({
            "id": bid,
            "name": str(r["name"]),
            "is_default": bool(r["is_default"]),
            "created_at": str(r["created_at"]),
            "updated_at": str(r["updated_at"]),
            "slots": _fetch_board_slots(conn, bid),
        })
    return {"boards": boards}


def create_gm_board(
    conn,
    save_id: int,
    org_team_id: int,
    name: str,
    clone_board_id: Optional[int] = None,
) -> Dict[str, Any]:
    clean_name = (name or "").strip()[:60]
    if not clean_name:
        raise ValueError("보드 이름을 입력해주세요.")
    now_iso = datetime.now().isoformat(timespec="seconds")
    cur = conn.execute(
        """INSERT INTO org_gm_boards (save_id, org_team_id, name, is_default, created_at, updated_at)
           VALUES (?, ?, ?, 0, ?, ?)""",
        (save_id, org_team_id, clean_name, now_iso, now_iso),
    )
    new_id = int(cur.lastrowid)
    if clone_board_id is not None:
        src = conn.execute(
            "SELECT id FROM org_gm_boards WHERE id = ? AND save_id = ? AND org_team_id = ?",
            (int(clone_board_id), save_id, org_team_id),
        ).fetchone()
        if src:
            conn.execute(
                """INSERT INTO org_gm_board_slots (board_id, player_id, pos_box, slot_key, sort_order, note)
                   SELECT ?, player_id, pos_box, slot_key, sort_order, note
                   FROM org_gm_board_slots
                   WHERE board_id = ?""",
                (new_id, int(clone_board_id)),
            )
    return {
        "id": new_id,
        "name": clean_name,
        "is_default": False,
        "created_at": now_iso,
        "updated_at": now_iso,
        "slots": _fetch_board_slots(conn, new_id),
    }


def rename_gm_board(
    conn,
    save_id: int,
    org_team_id: int,
    board_id: int,
    name: str,
) -> Dict[str, Any]:
    clean_name = (name or "").strip()[:60]
    if not clean_name:
        raise ValueError("보드 이름을 입력해주세요.")
    row = conn.execute(
        "SELECT id, is_default, created_at FROM org_gm_boards WHERE id = ? AND save_id = ? AND org_team_id = ?",
        (int(board_id), save_id, org_team_id),
    ).fetchone()
    if not row:
        raise KeyError("해당 보드를 찾을 수 없습니다.")
    now_iso = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "UPDATE org_gm_boards SET name = ?, updated_at = ? WHERE id = ?",
        (clean_name, now_iso, int(board_id)),
    )
    return {
        "id": int(board_id),
        "name": clean_name,
        "is_default": bool(row["is_default"]),
        "created_at": str(row["created_at"]),
        "updated_at": now_iso,
        "slots": _fetch_board_slots(conn, int(board_id)),
    }


def delete_gm_board(
    conn,
    save_id: int,
    org_team_id: int,
    board_id: int,
) -> Dict[str, Any]:
    cnt_row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM org_gm_boards WHERE save_id = ? AND org_team_id = ?",
        (save_id, org_team_id),
    ).fetchone()
    if cnt_row and int(cnt_row["cnt"]) <= 1:
        raise ValueError("최소 1개의 단장 보드는 유지되어야 합니다.")
    cur = conn.execute(
        "DELETE FROM org_gm_boards WHERE id = ? AND save_id = ? AND org_team_id = ?",
        (int(board_id), save_id, org_team_id),
    )
    if cur.rowcount == 0:
        raise KeyError("해당 보드를 찾을 수 없습니다.")
    return {"deleted_id": int(board_id)}


def save_gm_board_slots(
    conn,
    save_id: int,
    org_team_id: int,
    board_id: int,
    slots: List[Dict[str, Any]],
) -> Dict[str, Any]:
    row = conn.execute(
        "SELECT id FROM org_gm_boards WHERE id = ? AND save_id = ? AND org_team_id = ?",
        (int(board_id), save_id, org_team_id),
    ).fetchone()
    if not row:
        raise KeyError("해당 보드를 찾을 수 없습니다.")

    conn.execute("DELETE FROM org_gm_board_slots WHERE board_id = ?", (int(board_id),))
    seen_pids = set()
    to_insert = []
    for idx, s in enumerate(slots or []):
        try:
            pid = int(s.get("player_id"))
        except (TypeError, ValueError):
            continue
        if pid <= 0 or pid in seen_pids:
            continue
        seen_pids.add(pid)
        pos_box = str(s.get("pos_box") or "").strip().upper()[:12]
        slot_key = str(s.get("slot_key") or "").strip().lower()[:24]
        if not pos_box or not slot_key:
            continue
        sort_order = int(s.get("sort_order") if s.get("sort_order") is not None else idx)
        note = str(s.get("note") or "").strip()[:120]
        to_insert.append((int(board_id), pid, pos_box, slot_key, sort_order, note))

    if to_insert:
        conn.executemany(
            """INSERT INTO org_gm_board_slots (board_id, player_id, pos_box, slot_key, sort_order, note)
               VALUES (?, ?, ?, ?, ?, ?)""",
            to_insert,
        )
    now_iso = datetime.now().isoformat(timespec="seconds")
    conn.execute("UPDATE org_gm_boards SET updated_at = ? WHERE id = ?", (now_iso, int(board_id)))
    return {
        "board_id": int(board_id),
        "updated_at": now_iso,
        "slots": _fetch_board_slots(conn, int(board_id)),
    }


def reset_gm_board_slots(
    conn,
    save_id: int,
    org_team_id: int,
    board_id: int,
) -> Dict[str, Any]:
    return save_gm_board_slots(conn, save_id, org_team_id, board_id, [])
