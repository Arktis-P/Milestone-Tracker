"""
Sabermetric engine for league-adjusted and park-adjusted rate stats:
  - Batting:  wOBA, wRC, wRC+
  - Pitching: dynamic FIP (season-calibrated cFIP), ERA-, FIP-
  - Park Factors: parks.dat seasonal snapshots + games-based empirical fallback
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .parsers.parks import load_save_park_factors

# Standard FanGraphs-style linear wOBA weights
WOBA_W_BB = 0.690
WOBA_W_HBP = 0.722
WOBA_W_1B = 0.888
WOBA_W_2B = 1.271
WOBA_W_3B = 1.616
WOBA_W_HR = 2.101

DEFAULT_LG_WOBA = 0.315
DEFAULT_WOBA_SCALE = 1.20
DEFAULT_LG_R_PER_PA = 0.115
DEFAULT_LG_ERA = 4.00
DEFAULT_FIP_CONSTANT = 3.10

DEFAULT_LEAGUE_CONTEXT: Dict[str, Any] = {
    "games_count": 0,
    "lg_pa": 0,
    "lg_r": 0,
    "lg_r_per_pa": DEFAULT_LG_R_PER_PA,
    "lg_woba": DEFAULT_LG_WOBA,
    "woba_scale": DEFAULT_WOBA_SCALE,
    "lg_outs": 0,
    "lg_er": 0,
    "lg_era": DEFAULT_LG_ERA,
    "fip_constant": DEFAULT_FIP_CONSTANT,
    "lg_fip": DEFAULT_LG_ERA,
    "pf_source": "none",
    "source": "default",
}


def _compute_raw_woba(
    ab: int,
    h: int,
    d2: int,
    d3: int,
    hr: int,
    bb: int,
    ibb: int,
    hbp: int,
    sf: int,
) -> Optional[float]:
    ubb = max(0, bb - ibb)
    denom = ab + ubb + sf + hbp
    if denom <= 0:
        return None
    singles = max(0, h - d2 - d3 - hr)
    num = (
        WOBA_W_BB * ubb
        + WOBA_W_HBP * hbp
        + WOBA_W_1B * singles
        + WOBA_W_2B * d2
        + WOBA_W_3B * d3
        + WOBA_W_HR * hr
    )
    return num / denom


def _compute_empirical_park_factors(
    conn: sqlite3.Connection,
    save_id: int,
    season: int,
    baseline_by_name: Dict[str, float],
) -> List[Dict[str, Any]]:
    """
    Computes empirical Run Park Factors for a season directly from `games`
    using each team's (home runs/game) / (away runs/game), shrunk smoothly
    toward `baseline_by_name` (from parks.dat) or 1.000 to avoid small-sample noise.
    """
    rows = conn.execute(
        """SELECT home_team_id, away_team_id, home_score, away_score, ballpark
           FROM games
           WHERE save_id = ? AND season = ? AND is_postseason = 0
             AND ballpark IS NOT NULL AND ballpark != ''""",
        (save_id, season),
    ).fetchall()
    if not rows:
        return []

    team_home_runs: Dict[int, int] = defaultdict(int)
    team_home_g: Dict[int, int] = defaultdict(int)
    team_away_runs: Dict[int, int] = defaultdict(int)
    team_away_g: Dict[int, int] = defaultdict(int)
    park_team_counts: Dict[str, Dict[int, int]] = defaultdict(lambda: defaultdict(int))

    for r in rows:
        ht, at = r["home_team_id"], r["away_team_id"]
        tot = (r["home_score"] or 0) + (r["away_score"] or 0)
        bp = (r["ballpark"] or "").strip()
        if not bp:
            continue
        team_home_runs[ht] += tot
        team_home_g[ht] += 1
        team_away_runs[at] += tot
        team_away_g[at] += 1
        park_team_counts[bp][ht] += 1

    out: List[Dict[str, Any]] = []
    for bp, tcounts in park_team_counts.items():
        primary_tid = max(tcounts.items(), key=lambda kv: kv[1])[0]
        hg = team_home_g[primary_tid]
        ag = team_away_g[primary_tid]
        base_pf = baseline_by_name.get(bp, 1.0)
        if hg >= 10 and ag >= 10 and team_away_runs[primary_tid] > 0:
            home_rpg = team_home_runs[primary_tid] / hg
            away_rpg = team_away_runs[primary_tid] / ag
            raw_pf = home_rpg / away_rpg
            # Shrinkage toward baseline (weight = hg / (hg + 60))
            w = hg / (hg + 60.0)
            shrunk_pf = round(max(0.75, min(1.35, w * raw_pf + (1.0 - w) * base_pf)), 4)
            src = "empirical_blended" if bp in baseline_by_name else "empirical"
        else:
            shrunk_pf = round(base_pf, 4)
            src = "parks_dat_backfill" if bp in baseline_by_name else "empirical"
        out.append(
            {
                "park_id": None,
                "park_name": bp,
                "avg_pf": shrunk_pf,
                "avg_l_pf": shrunk_pf,
                "avg_r_pf": shrunk_pf,
                "d_pf": shrunk_pf,
                "t_pf": shrunk_pf,
                "hr_pf": shrunk_pf,
                "hr_r_pf": shrunk_pf,
                "hr_l_pf": shrunk_pf,
                "run_pf": shrunk_pf,
                "source": src,
            }
        )
    return out


def sync_season_park_factors(
    conn: sqlite3.Connection,
    save_id: int,
    save_path: Optional[Path],
    current_season_hint: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Snapshots configured park factors from `parks.dat` (or `parks.csv` fallback)
    for the active/current season, and backfills any earlier box-score seasons
    that lack a snapshot using empirical game data blended with `parks.dat`.
    Existing past-season `parks_dat` snapshots are preserved immutably.
    """
    now_iso = datetime.now().isoformat(timespec="seconds")
    parks_list: List[Dict[str, Any]] = []
    pf_source = "none"
    if save_path and save_path.exists():
        parks_list, pf_source = load_save_park_factors(save_path)

    baseline_by_name = {p["park_name"]: p["run_pf"] for p in parks_list}

    game_seasons = sorted(
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT season FROM games WHERE save_id = ? AND is_postseason = 0",
            (save_id,),
        )
        if r[0] is not None
    )

    latest_season: Optional[int] = None
    if current_season_hint is not None:
        latest_season = current_season_hint
    if game_seasons:
        latest_season = max(latest_season or 0, game_seasons[-1])

    existing_sources: Dict[int, str] = {
        r["season"]: r["source"]
        for r in conn.execute(
            "SELECT season, MAX(source) AS source FROM season_park_factors WHERE save_id = ? GROUP BY season",
            (save_id,),
        )
    }

    snapshots_written = 0

    # 1. Always keep the current/latest season synced with live parks.dat (even at 0 games!)
    if latest_season is not None and parks_list:
        conn.executemany(
            """INSERT INTO season_park_factors
               (save_id, season, park_name, park_id, avg_pf, avg_l_pf, avg_r_pf, d_pf, t_pf, hr_pf, hr_r_pf, hr_l_pf, run_pf, source, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(save_id, season, park_name) DO UPDATE SET
                 park_id = COALESCE(excluded.park_id, season_park_factors.park_id),
                 avg_pf = excluded.avg_pf, avg_l_pf = excluded.avg_l_pf, avg_r_pf = excluded.avg_r_pf,
                 d_pf = excluded.d_pf, t_pf = excluded.t_pf,
                 hr_pf = excluded.hr_pf, hr_r_pf = excluded.hr_r_pf, hr_l_pf = excluded.hr_l_pf,
                 run_pf = excluded.run_pf, source = excluded.source, updated_at = excluded.updated_at""",
            [
                (
                    save_id, latest_season, p["park_name"], p.get("park_id"),
                    p["avg_pf"], p["avg_l_pf"], p["avg_r_pf"], p["d_pf"], p["t_pf"],
                    p["hr_pf"], p["hr_r_pf"], p["hr_l_pf"], p["run_pf"], pf_source, now_iso,
                )
                for p in parks_list
            ],
        )
        snapshots_written += len(parks_list)

    # 2. For any box-score season without a `parks_dat` / `parks_csv` snapshot
    #    (e.g., earlier seasons from a mid-career app update, or if parks.dat is unavailable),
    #    compute empirical park factors from `games` (blended with parks.dat baseline if present).
    for yr in game_seasons:
        if yr == latest_season and parks_list:
            continue
        if existing_sources.get(yr) in ("parks_dat", "parks_csv"):
            continue
        emp = _compute_empirical_park_factors(conn, save_id, yr, baseline_by_name)
        if emp:
            conn.executemany(
                """INSERT INTO season_park_factors
                   (save_id, season, park_name, park_id, avg_pf, avg_l_pf, avg_r_pf, d_pf, t_pf, hr_pf, hr_r_pf, hr_l_pf, run_pf, source, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(save_id, season, park_name) DO UPDATE SET
                     avg_pf = excluded.avg_pf, avg_l_pf = excluded.avg_l_pf, avg_r_pf = excluded.avg_r_pf,
                     d_pf = excluded.d_pf, t_pf = excluded.t_pf,
                     hr_pf = excluded.hr_pf, hr_r_pf = excluded.hr_r_pf, hr_l_pf = excluded.hr_l_pf,
                     run_pf = excluded.run_pf, source = excluded.source, updated_at = excluded.updated_at""",
                [
                    (
                        save_id, yr, p["park_name"], p.get("park_id"),
                        p["avg_pf"], p["avg_l_pf"], p["avg_r_pf"], p["d_pf"], p["t_pf"],
                        p["hr_pf"], p["hr_r_pf"], p["hr_l_pf"], p["run_pf"], p["source"], now_iso,
                    )
                    for p in emp
                ],
            )
            snapshots_written += len(emp)

    return {
        "pf_source": pf_source,
        "parks_count": len(parks_list),
        "latest_season": latest_season,
        "snapshots_written": snapshots_written,
    }


def compute_and_store_league_contexts(conn: sqlite3.Connection, save_id: int) -> int:
    """
    Aggregates league-wide batting & pitching totals per (league_id, season)
    across export_season_*, game_* (regular season), and historical_seasons_*
    and stores dynamic league constants (lg_woba, woba_scale, lg_r_per_pa,
    lg_era, dynamic fip_constant, lg_fip) in `league_season_context`.
    """
    now_iso = datetime.now().isoformat(timespec="seconds")

    # Games count per (league_id, season)
    games_cnt: Dict[Tuple[int, int], int] = {
        (r["league_id"], r["season"]): r["cnt"]
        for r in conn.execute(
            "SELECT league_id, season, COUNT(*) AS cnt FROM games WHERE save_id = ? AND is_postseason = 0 GROUP BY league_id, season",
            (save_id,),
        )
    }

    # Available PF source per season
    pf_src_by_season: Dict[int, str] = {
        r["season"]: r["source"]
        for r in conn.execute(
            "SELECT season, MAX(source) AS source FROM season_park_factors WHERE save_id = ? GROUP BY season",
            (save_id,),
        )
    }

    bat_agg: Dict[Tuple[int, int], Dict[str, Any]] = {}
    pit_agg: Dict[Tuple[int, int], Dict[str, Any]] = {}

    # Priority 1: export_season_batting / pitching (only if season has significant data)
    for r in conn.execute(
        """SELECT league_id, season,
                  SUM(pa) AS pa, SUM(ab) AS ab, SUM(r) AS r, SUM(h) AS h,
                  SUM(doubles) AS d2, SUM(triples) AS d3, SUM(hr) AS hr,
                  SUM(bb) AS bb, SUM(COALESCE(ibb, 0)) AS ibb, SUM(hbp) AS hbp, SUM(sf) AS sf
           FROM export_season_batting
           WHERE save_id = ?
           GROUP BY league_id, season""",
        (save_id,),
    ):
        if (r["ab"] or 0) > 0:
            bat_agg[(r["league_id"], r["season"])] = {**dict(r), "source": "export"}

    for r in conn.execute(
        """SELECT league_id, season,
                  SUM(outs) AS outs, SUM(er) AS er, SUM(hr) AS hr,
                  SUM(bb) AS bb, SUM(hbp) AS hbp, SUM(k) AS k
           FROM export_season_pitching
           WHERE save_id = ?
           GROUP BY league_id, season""",
        (save_id,),
    ):
        if (r["outs"] or 0) > 0:
            pit_agg[(r["league_id"], r["season"])] = {**dict(r), "source": "export"}

    # Priority 2: game_batting / game_pitching (live/in-progress or uncalibrated seasons)
    for r in conn.execute(
        """SELECT gb.league_id, gb.season,
                  SUM(gb.ab + gb.bb + gb.hbp + gb.sf) AS pa,
                  SUM(gb.ab) AS ab, SUM(gb.r) AS r, SUM(gb.h) AS h,
                  SUM(gb.doubles) AS d2, SUM(gb.triples) AS d3, SUM(gb.hr) AS hr,
                  SUM(gb.bb) AS bb, 0 AS ibb, SUM(gb.hbp) AS hbp, SUM(gb.sf) AS sf
           FROM game_batting gb
           JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
           WHERE gb.save_id = ?
           GROUP BY gb.league_id, gb.season""",
        (save_id,),
    ):
        key = (r["league_id"], r["season"])
        # Use box-score totals if no export OR if box scores are ahead of export (in-progress season!)
        if key not in bat_agg or (r["ab"] or 0) > (bat_agg[key]["ab"] or 0):
            if (r["ab"] or 0) > 0:
                bat_agg[key] = {**dict(r), "source": "box"}

    for r in conn.execute(
        """SELECT gp.league_id, gp.season,
                  SUM(gp.outs) AS outs, SUM(gp.er) AS er, SUM(gp.hr) AS hr,
                  SUM(gp.bb) AS bb, SUM(gp.hbp) AS hbp, SUM(gp.k) AS k
           FROM game_pitching gp
           JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
           WHERE gp.save_id = ?
           GROUP BY gp.league_id, gp.season""",
        (save_id,),
    ):
        key = (r["league_id"], r["season"])
        if key not in pit_agg or (r["outs"] or 0) > (pit_agg[key]["outs"] or 0):
            if (r["outs"] or 0) > 0:
                pit_agg[key] = {**dict(r), "source": "box"}

    # Priority 3: historical_seasons_* (pre-save history imported via export)
    for r in conn.execute(
        """SELECT league_id, season,
                  SUM(ab + bb + hbp + sf) AS pa,
                  SUM(ab) AS ab, SUM(r) AS r, SUM(h) AS h,
                  SUM(doubles) AS d2, SUM(triples) AS d3, SUM(hr) AS hr,
                  SUM(bb) AS bb, SUM(COALESCE(ibb, 0)) AS ibb, SUM(hbp) AS hbp, SUM(sf) AS sf
           FROM historical_seasons_batting
           WHERE save_id = ?
           GROUP BY league_id, season""",
        (save_id,),
    ):
        key = (r["league_id"], r["season"])
        if key not in bat_agg and (r["ab"] or 0) > 0:
            bat_agg[key] = {**dict(r), "source": "history"}

    for r in conn.execute(
        """SELECT league_id, season,
                  SUM(outs) AS outs, SUM(er) AS er, SUM(hr) AS hr,
                  SUM(bb) AS bb, 0 AS hbp, SUM(k) AS k
           FROM historical_seasons_pitching
           WHERE save_id = ?
           GROUP BY league_id, season""",
        (save_id,),
    ):
        key = (r["league_id"], r["season"])
        if key not in pit_agg and (r["outs"] or 0) > 0:
            pit_agg[key] = {**dict(r), "source": "history"}

    all_keys = sorted(set(bat_agg.keys()) | set(pit_agg.keys()))
    rows_to_upsert: List[tuple] = []

    for lid, season in all_keys:
        b = bat_agg.get((lid, season))
        p = pit_agg.get((lid, season))
        gcnt = games_cnt.get((lid, season), 0)

        # Batting environment
        lg_pa = 0
        lg_r = 0
        lg_r_per_pa = DEFAULT_LG_R_PER_PA
        lg_woba = DEFAULT_LG_WOBA
        woba_scale = DEFAULT_WOBA_SCALE
        src = "box"

        if b:
            src = b["source"]
            ab = b["ab"] or 0
            bb = b["bb"] or 0
            ibb = b["ibb"] or 0
            hbp = b["hbp"] or 0
            sf = b["sf"] or 0
            h = b["h"] or 0
            d2 = b["d2"] or 0
            d3 = b["d3"] or 0
            hr = b["hr"] or 0
            lg_r = b["r"] or 0
            lg_pa = (b["pa"] or 0) if (b["pa"] or 0) > 0 else (ab + bb + hbp + sf)

            if lg_pa >= 50:
                lg_r_per_pa = max(0.05, min(0.25, lg_r / lg_pa))
                raw_woba = _compute_raw_woba(ab, h, d2, d3, hr, bb, ibb, hbp, sf)
                if raw_woba and raw_woba > 0.15:
                    lg_woba = raw_woba
                    obp_den = ab + bb + hbp + sf
                    lg_obp = ((h + bb + hbp) / obp_den) if obp_den > 0 else lg_woba
                    if lg_pa >= 200 and lg_obp > 0.15:
                        woba_scale = max(1.05, min(1.35, DEFAULT_WOBA_SCALE * (lg_obp / lg_woba)))

        # Pitching environment
        lg_outs = 0
        lg_er = 0
        lg_era = DEFAULT_LG_ERA
        fip_constant = DEFAULT_FIP_CONSTANT
        lg_fip = DEFAULT_LG_ERA

        if p:
            if not b:
                src = p["source"]
            lg_outs = p["outs"] or 0
            lg_er = p["er"] or 0
            if lg_outs >= 90:  # >= 30.0 league innings
                lg_ip = lg_outs / 3.0
                lg_era = max(1.0, (lg_er * 9.0) / lg_ip)
                raw_fip_core = (13.0 * (p["hr"] or 0) + 3.0 * ((p["bb"] or 0) + (p["hbp"] or 0)) - 2.0 * (p["k"] or 0)) / lg_ip
                fip_constant = max(2.0, min(4.5, lg_era - raw_fip_core))
                lg_fip = raw_fip_core + fip_constant

        pf_src = pf_src_by_season.get(season, "none") if src != "history" else "none"
        rows_to_upsert.append(
            (
                save_id, lid, season, gcnt,
                lg_pa, lg_r, round(lg_r_per_pa, 5), round(lg_woba, 5), round(woba_scale, 4),
                lg_outs, lg_er, round(lg_era, 4), round(fip_constant, 4), round(lg_fip, 4),
                pf_src, src, now_iso,
            )
        )

    if rows_to_upsert:
        conn.executemany(
            """INSERT INTO league_season_context
               (save_id, league_id, season, games_count,
                lg_pa, lg_r, lg_r_per_pa, lg_woba, woba_scale,
                lg_outs, lg_er, lg_era, fip_constant, lg_fip,
                pf_source, source, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(save_id, league_id, season) DO UPDATE SET
                 games_count = excluded.games_count,
                 lg_pa = excluded.lg_pa, lg_r = excluded.lg_r,
                 lg_r_per_pa = excluded.lg_r_per_pa, lg_woba = excluded.lg_woba, woba_scale = excluded.woba_scale,
                 lg_outs = excluded.lg_outs, lg_er = excluded.lg_er,
                 lg_era = excluded.lg_era, fip_constant = excluded.fip_constant, lg_fip = excluded.lg_fip,
                 pf_source = excluded.pf_source, source = excluded.source, updated_at = excluded.updated_at""",
            rows_to_upsert,
        )

    return len(rows_to_upsert)


def load_league_contexts(conn: sqlite3.Connection, save_id: int) -> Dict[Tuple[int, int], Dict[str, Any]]:
    return {
        (r["league_id"], r["season"]): dict(r)
        for r in conn.execute(
            "SELECT * FROM league_season_context WHERE save_id = ?",
            (save_id,),
        )
    }


def get_player_season_park_factors(
    conn: sqlite3.Connection,
    save_id: int,
    league_id: int,
    season: int,
    is_pitching: bool = False,
) -> Dict[int, float]:
    """
    Returns {player_id: weighted_run_pf} for all players in (league_id, season),
    weighted by PA (batting) or outs (pitching) across the actual ballparks played.
    """
    if is_pitching:
        rows = conn.execute(
            """SELECT gp.player_id,
                      SUM(gp.outs * COALESCE(spf.run_pf, 1.0)) AS w_pf,
                      SUM(gp.outs) AS w_tot
               FROM game_pitching gp
               JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
               LEFT JOIN season_park_factors spf
                 ON spf.save_id = g.save_id AND spf.season = g.season AND spf.park_name = g.ballpark
               WHERE gp.save_id = ? AND gp.league_id = ? AND gp.season = ?
               GROUP BY gp.player_id""",
            (save_id, league_id, season),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT gb.player_id,
                      SUM((gb.ab + gb.bb + gb.hbp + gb.sf) * COALESCE(spf.run_pf, 1.0)) AS w_pf,
                      SUM(gb.ab + gb.bb + gb.hbp + gb.sf) AS w_tot
               FROM game_batting gb
               JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
               LEFT JOIN season_park_factors spf
                 ON spf.save_id = g.save_id AND spf.season = g.season AND spf.park_name = g.ballpark
               WHERE gb.save_id = ? AND gb.league_id = ? AND gb.season = ?
               GROUP BY gb.player_id""",
            (save_id, league_id, season),
        ).fetchall()

    out: Dict[int, float] = {}
    for r in rows:
        wt = r["w_tot"] or 0
        if wt > 0:
            out[r["player_id"]] = round(r["w_pf"] / wt, 4)
    return out


def get_single_player_park_factors(
    conn: sqlite3.Connection,
    save_id: int,
    player_id: int,
    league_id: int,
    is_pitching: bool = False,
) -> Dict[int, float]:
    """
    Returns {season: weighted_run_pf} for one player across all tracked seasons.
    """
    if is_pitching:
        rows = conn.execute(
            """SELECT gp.season,
                      SUM(gp.outs * COALESCE(spf.run_pf, 1.0)) AS w_pf,
                      SUM(gp.outs) AS w_tot
               FROM game_pitching gp
               JOIN games g ON g.save_id = gp.save_id AND g.game_id = gp.game_id AND g.is_postseason = 0
               LEFT JOIN season_park_factors spf
                 ON spf.save_id = g.save_id AND spf.season = g.season AND spf.park_name = g.ballpark
               WHERE gp.save_id = ? AND gp.player_id = ? AND gp.league_id = ?
               GROUP BY gp.season""",
            (save_id, player_id, league_id),
        ).fetchall()
    else:
        rows = conn.execute(
            """SELECT gb.season,
                      SUM((gb.ab + gb.bb + gb.hbp + gb.sf) * COALESCE(spf.run_pf, 1.0)) AS w_pf,
                      SUM(gb.ab + gb.bb + gb.hbp + gb.sf) AS w_tot
               FROM game_batting gb
               JOIN games g ON g.save_id = gb.save_id AND g.game_id = gb.game_id AND g.is_postseason = 0
               LEFT JOIN season_park_factors spf
                 ON spf.save_id = g.save_id AND spf.season = g.season AND spf.park_name = g.ballpark
               WHERE gb.save_id = ? AND gb.player_id = ? AND gb.league_id = ?
               GROUP BY gb.season""",
            (save_id, player_id, league_id),
        ).fetchall()

    out: Dict[int, float] = {}
    for r in rows:
        wt = r["w_tot"] or 0
        if wt > 0:
            out[r["season"]] = round(r["w_pf"] / wt, 4)
    return out


def calc_batting_advanced(
    row: Dict[str, Any],
    ctx: Optional[Dict[str, Any]],
    park_pf: float = 1.0,
) -> Dict[str, Optional[float]]:
    """
    Calculates wOBA, wRC, wRC+ for a batting stat line given league context and park factor.
    """
    c = ctx or DEFAULT_LEAGUE_CONTEXT
    ab = row.get("ab") or 0
    h = row.get("h") or 0
    d2 = row.get("doubles") if "doubles" in row else (row.get("d2") or 0)
    d3 = row.get("triples") if "triples" in row else (row.get("d3") or 0)
    hr = row.get("hr") or 0
    bb = row.get("bb") or 0
    ibb = row.get("ibb") or 0
    hbp = row.get("hbp") or 0
    sf = row.get("sf") or 0
    pa = row.get("pa") or (ab + bb + hbp + sf)

    woba = _compute_raw_woba(ab, h, d2, d3, hr, bb, ibb, hbp, sf)
    if woba is None or pa <= 0:
        return {"woba": None, "wrc": None, "wrc_plus": None, "park_pf": round(park_pf, 3)}

    lg_woba = c.get("lg_woba") or DEFAULT_LG_WOBA
    woba_scale = c.get("woba_scale") or DEFAULT_WOBA_SCALE
    lg_r_per_pa = c.get("lg_r_per_pa") or DEFAULT_LG_R_PER_PA

    wraa_per_pa = (woba - lg_woba) / woba_scale
    wrc = (wraa_per_pa + lg_r_per_pa) * pa
    # Park-adjusted wRC+ (FanGraphs formula)
    pf = park_pf if (park_pf and 0.70 <= park_pf <= 1.40) else 1.0
    park_adj = lg_r_per_pa - (pf * lg_r_per_pa)
    wrc_plus = 100.0 * ((wraa_per_pa + lg_r_per_pa + park_adj) / lg_r_per_pa) if lg_r_per_pa > 0 else 100.0

    return {
        "woba": round(woba, 3),
        "wrc": round(wrc, 1),
        "wrc_plus": round(wrc_plus, 0),
        "park_pf": round(pf, 3),
    }


def calc_pitching_advanced(
    row: Dict[str, Any],
    ctx: Optional[Dict[str, Any]],
    park_pf: float = 1.0,
) -> Dict[str, Optional[float]]:
    """
    Calculates dynamic FIP, ERA-, FIP- for a pitching stat line given league context and park factor.
    """
    c = ctx or DEFAULT_LEAGUE_CONTEXT
    outs = row.get("outs") or 0
    if outs <= 0:
        return {"fip": None, "era_minus": None, "fip_minus": None, "park_pf": round(park_pf, 3)}

    ip = outs / 3.0
    er = row.get("er") or 0
    hr = row.get("hr") or 0
    bb = row.get("bb") or 0
    hbp = row.get("hbp") or 0
    k = row.get("k") or 0

    era = (er * 9.0) / ip
    fip_const = c.get("fip_constant") or DEFAULT_FIP_CONSTANT
    fip = ((13.0 * hr + 3.0 * (bb + hbp) - 2.0 * k) / ip) + fip_const

    lg_era = c.get("lg_era") or DEFAULT_LG_ERA
    lg_fip = c.get("lg_fip") or lg_era
    pf = park_pf if (park_pf and 0.70 <= park_pf <= 1.40) else 1.0

    era_minus = 100.0 * ((era / pf) / lg_era) if lg_era > 0 else 100.0
    fip_minus = 100.0 * ((fip / pf) / lg_fip) if lg_fip > 0 else 100.0

    return {
        "fip": round(fip, 2),
        "era_minus": round(era_minus, 0),
        "fip_minus": round(fip_minus, 0),
        "park_pf": round(pf, 3),
    }


def get_sabermetrics_status(conn: sqlite3.Connection, save_id: int) -> Dict[str, Any]:
    """
    Returns tracking status of park factors and league contexts for the active save,
    including an optional user-facing notice when park factor data is missing/degraded.
    """
    pf_rows = conn.execute(
        "SELECT season, MAX(source) AS source, COUNT(*) AS cnt FROM season_park_factors WHERE save_id = ? GROUP BY season ORDER BY season DESC",
        (save_id,),
    ).fetchall()
    ctx_cnt = conn.execute(
        "SELECT COUNT(*) FROM league_season_context WHERE save_id = ?",
        (save_id,),
    ).fetchone()[0]
    games_cnt = conn.execute(
        "SELECT COUNT(*) FROM games WHERE save_id = ? AND is_postseason = 0",
        (save_id,),
    ).fetchone()[0]

    latest_pf_source = pf_rows[0]["source"] if pf_rows else "none"
    notice: Optional[str] = None
    if games_cnt > 0 and ctx_cnt == 0:
        notice = "고급 스탯(wRC+, ERA-, FIP-) 계산을 위해 한 번 동기화해 주세요."
    elif games_cnt > 0 and latest_pf_source == "none":
        notice = "세이브에서 구장 파크팩터(parks.dat)를 찾지 못해 리그 평균(PF 1.000) 기준으로 wRC+ · ERA- · FIP-가 계산됩니다."

    return {
        "pf_source": latest_pf_source,
        "pf_seasons": [{"season": r["season"], "source": r["source"], "parks": r["cnt"]} for r in pf_rows],
        "league_context_seasons": ctx_cnt,
        "ready": ctx_cnt > 0 or games_cnt == 0,
        "notice": notice,
    }
