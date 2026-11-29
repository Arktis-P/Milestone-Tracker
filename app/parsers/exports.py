import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, Set, Tuple


def _ip_str_to_outs(ip_str: str) -> int:
    ip_str = ip_str.strip()
    if not ip_str:
        return 0
    if "." in ip_str:
        p = ip_str.split(".")
        try:
            return int(p[0]) * 3 + int(p[1])
        except ValueError:
            return 0
    try:
        return int(ip_str) * 3
    except ValueError:
        return 0


def _safe_int(val: str) -> int:
    try:
        return int(val.strip())
    except ValueError:
        return 0


RE_BAT_TEAM_MAP = re.compile(r"^//(\d+)\s*=>\s*.+\(.+=>\s*(\d+)\)\s*$")
RE_PIT_TEAM_MAP = re.compile(r"^//.+=>\s*(\d+)\s*\(.+=>\s*(\d+)\)\s*$")


def parse_batting_export(
    path: Path,
    target_league_ids: Set[int],
    baseline_before_season: int,
) -> Tuple[
    Dict[Tuple[int, int], dict],  # (player_id, league_id) -> baseline totals (< baseline_before_season)
    Dict[Tuple[int, int, int], dict],  # (player_id, league_id, season) -> per-season totals
    Dict[int, str],  # player_id -> full name
]:
    """
    Parse OOTP import_export/player_batting_stats.txt.
    Columns:
      0:player_id, 1:lastname, 2:firstname, 3:year, 4:team_id,
      5:g, 6:gs, 7:pa, 8:ab, 9:h, 10:2b, 11:3b, 12:hr, 13:rbi, 14:r, 15:sb, 16:cs, 17:bb, 18:hp, 19:k,
      ..., 27:split_id
    """
    team_to_league: Dict[int, int] = {}
    baselines: Dict[Tuple[int, int], dict] = {}
    seasons: Dict[Tuple[int, int, int], dict] = {}
    names: Dict[int, str] = {}

    if not path.exists():
        return baselines, seasons, names

    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("//"):
                m = RE_BAT_TEAM_MAP.match(line.strip())
                if m:
                    team_to_league[int(m.group(1))] = int(m.group(2))
                continue
            line = line.strip()
            if not line:
                continue
            parts = line.split(",")
            if len(parts) < 30:
                continue
            # Only regular season overall (split_id == 1)
            if parts[27].strip() != "1":
                continue

            team_id = _safe_int(parts[4])
            league_id = team_to_league.get(team_id)
            if league_id not in target_league_ids:
                continue

            pid = _safe_int(parts[0])
            year = _safe_int(parts[3])
            full_name = f"{parts[2].strip()} {parts[1].strip()}".strip()
            if full_name:
                names[pid] = full_name

            g = _safe_int(parts[5])
            pa = _safe_int(parts[7])
            ab = _safe_int(parts[8])
            h = _safe_int(parts[9])
            d2 = _safe_int(parts[10])
            d3 = _safe_int(parts[11])
            hr = _safe_int(parts[12])
            rbi = _safe_int(parts[13])
            r = _safe_int(parts[14])
            sb = _safe_int(parts[15])
            bb = _safe_int(parts[17])
            hbp = _safe_int(parts[18])
            k = _safe_int(parts[19])
            sf = _safe_int(parts[22]) if len(parts) > 22 else 0

            skey = (pid, league_id, year)
            if skey not in seasons:
                seasons[skey] = {
                    "team_id": team_id,
                    "g": 0, "pa": 0, "ab": 0, "r": 0, "h": 0,
                    "doubles": 0, "triples": 0, "hr": 0,
                    "rbi": 0, "bb": 0, "hbp": 0, "sf": 0, "k": 0, "sb": 0,
                }
            srec = seasons[skey]
            srec["team_id"] = team_id
            srec["g"] += g
            srec["pa"] += pa
            srec["ab"] += ab
            srec["r"] += r
            srec["h"] += h
            srec["doubles"] += d2
            srec["triples"] += d3
            srec["hr"] += hr
            srec["rbi"] += rbi
            srec["bb"] += bb
            srec["hbp"] += hbp
            srec["sf"] += sf
            srec["k"] += k
            srec["sb"] += sb

            if year < baseline_before_season:
                bkey = (pid, league_id)
                if bkey not in baselines:
                    baselines[bkey] = {
                        "max_season": year,
                        "g": 0, "ab": 0, "r": 0, "h": 0,
                        "doubles": 0, "triples": 0, "hr": 0,
                        "rbi": 0, "bb": 0, "k": 0, "sb": 0,
                    }
                brec = baselines[bkey]
                if year > brec["max_season"]:
                    brec["max_season"] = year
                brec["g"] += g
                brec["ab"] += ab
                brec["r"] += r
                brec["h"] += h
                brec["doubles"] += d2
                brec["triples"] += d3
                brec["hr"] += hr
                brec["rbi"] += rbi
                brec["bb"] += bb
                brec["k"] += k
                brec["sb"] += sb

    return baselines, seasons, names


def parse_pitching_export(
    path: Path,
    target_league_ids: Set[int],
    baseline_before_season: int,
) -> Tuple[
    Dict[Tuple[int, int], dict],
    Dict[Tuple[int, int, int], dict],
    Dict[int, str],
]:
    """
    Parse OOTP import_export/player_pitching_stats.txt.
    Columns:
      0:player_id, 1:lastname, 2:firstname, 3:year, 4:team_id,
      5:g, 6:gs, 7:w, 8:l, 9:s, 10:ip, 11:ha, 12:r, 13:er, 14:bb, 15:hp, 16:k,
      ..., 22:hr, ..., 46:split_id
    """
    team_to_league: Dict[int, int] = {}
    baselines: Dict[Tuple[int, int], dict] = {}
    seasons: Dict[Tuple[int, int, int], dict] = {}
    names: Dict[int, str] = {}

    if not path.exists():
        return baselines, seasons, names

    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("//"):
                m = RE_PIT_TEAM_MAP.match(line.strip())
                if m:
                    team_to_league[int(m.group(1))] = int(m.group(2))
                continue
            line = line.strip()
            if not line:
                continue
            parts = line.split(",")
            if len(parts) < 49:
                continue
            if parts[46].strip() != "1":
                continue

            team_id = _safe_int(parts[4])
            league_id = team_to_league.get(team_id)
            if league_id not in target_league_ids:
                continue

            pid = _safe_int(parts[0])
            year = _safe_int(parts[3])
            full_name = f"{parts[2].strip()} {parts[1].strip()}".strip()
            if full_name:
                names[pid] = full_name

            g = _safe_int(parts[5])
            gs = _safe_int(parts[6])
            w = _safe_int(parts[7])
            l = _safe_int(parts[8])
            sv = _safe_int(parts[9])
            outs = _ip_str_to_outs(parts[10])
            h = _safe_int(parts[11])
            er = _safe_int(parts[13])
            bb = _safe_int(parts[14])
            hbp = _safe_int(parts[15])
            k = _safe_int(parts[16])
            hr = _safe_int(parts[22])
            hld = _safe_int(parts[37]) if len(parts) > 37 else 0

            skey = (pid, league_id, year)
            if skey not in seasons:
                seasons[skey] = {
                    "team_id": team_id,
                    "g": 0, "gs": 0, "w": 0, "l": 0, "sv": 0, "hld": 0,
                    "outs": 0, "h": 0, "er": 0, "bb": 0, "hbp": 0, "k": 0, "hr": 0,
                }
            srec = seasons[skey]
            srec["team_id"] = team_id
            srec["g"] += g
            srec["gs"] += gs
            srec["w"] += w
            srec["l"] += l
            srec["sv"] += sv
            srec["hld"] += hld
            srec["outs"] += outs
            srec["h"] += h
            srec["er"] += er
            srec["bb"] += bb
            srec["hbp"] += hbp
            srec["k"] += k
            srec["hr"] += hr

            if year < baseline_before_season:
                bkey = (pid, league_id)
                if bkey not in baselines:
                    baselines[bkey] = {
                        "max_season": year,
                        "g": 0, "gs": 0, "w": 0, "l": 0, "sv": 0, "hld": 0,
                        "outs": 0, "h": 0, "er": 0, "bb": 0, "k": 0, "hr": 0,
                    }
                brec = baselines[bkey]
                if year > brec["max_season"]:
                    brec["max_season"] = year
                brec["g"] += g
                brec["gs"] += gs
                brec["w"] += w
                brec["l"] += l
                brec["sv"] += sv
                brec["hld"] += hld
                brec["outs"] += outs
                brec["h"] += h
                brec["er"] += er
                brec["bb"] += bb
                brec["k"] += k
                brec["hr"] += hr

    return baselines, seasons, names


def parse_roster_names(exp_dir: Path) -> Dict[int, str]:
    """
    Reads all *_rosters.txt files in import_export/ and returns {player_id: 'First Last'}.
    Used to resolve abbreviated box-score names (e.g. 'A. Kelly', 'D. Kim') by PID.
    """
    names: Dict[int, str] = {}
    if not exp_dir.exists():
        return names
    for path in sorted(exp_dir.glob("*_rosters.txt")):
        try:
            with path.open("r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("//"):
                        continue
                    parts = s.split(",")
                    if len(parts) < 7 or not parts[0].strip().isdigit():
                        continue
                    pid = int(parts[0].strip())
                    last_name = parts[5].strip()
                    first_name = parts[6].strip()
                    full = f"{first_name} {last_name}".strip()
                    if full:
                        names[pid] = full
        except OSError:
            continue
    return names
