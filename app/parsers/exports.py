import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, Optional, Set, Tuple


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


def _safe_float(val: str) -> Optional[float]:
    s = val.strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


RE_BAT_TEAM_MAP = re.compile(r"^//(\d+)\s*=>\s*.+\(.+=>\s*(\d+)\)\s*$")
RE_PIT_TEAM_MAP = re.compile(r"^//.+=>\s*(\d+)\s*\(.+=>\s*(\d+)\)\s*$")
_RE_HANGUL_ONLY = re.compile(r"^[가-힣]+$")
_KR_SURNAMES = {
    # Common 1-char Korean surnames (excludes Western 1-char surnames like '콴', '콜', '홀', '벨', '힐', '영', '리', '킴' handled carefully)
    "김", "이", "박", "최", "정", "강", "조", "윤", "장", "임", "한", "오", "서", "신",
    "권", "황", "안", "송", "류", "유", "전", "홍", "고", "문", "양", "손", "배", "백",
    "허", "남", "심", "노", "하", "곽", "성", "차", "주", "우", "구", "나", "민", "진",
    "지", "엄", "채", "원", "천", "방", "공", "현", "함", "변", "염", "여", "추", "도",
    "소", "석", "선", "설", "마", "길", "연", "위", "표", "명", "기", "반", "라", "왕",
    "금", "옥", "육", "인", "맹", "제", "모", "탁", "국", "어", "은", "편", "용", "예",
    "경", "봉", "사", "부", "가", "복", "태", "목", "형", "계", "피", "두", "감", "음",
    "빈", "동", "온", "호", "범", "좌", "팽", "승", "간", "상", "시", "갈", "단", "견",
    # Compound 2-char Korean surnames
    "남궁", "선우", "제갈", "황보", "사공", "독고", "서문",
}


def _format_player_name(first_name: str, last_name: str) -> str:
    """
    Formats (first_name, last_name) from OOTP import_export files.
    - Korean player names (e.g. last='김', first='휘집') -> '김휘집'
    - English & localized Western names (e.g. last='로메로', first='호세', last='콴', first='스티븐') -> '호세 로메로', '스티븐 콴'
    """
    fn = (first_name or "").strip()
    ln = (last_name or "").strip()
    if not fn:
        return ln
    if not ln:
        return fn
    if (
        ln in _KR_SURNAMES
        and _RE_HANGUL_ONLY.match(fn)
        and 1 <= len(fn) <= 2
    ):
        return f"{ln}{fn}"
    return f"{fn} {ln}"


def parse_batting_export(
    path: Path,
    target_league_ids: Set[int],
    baseline_before_season: int,
    min_year: Optional[int] = None,
    collect_team_splits: Optional[Dict[Tuple[int, int, int, int], dict]] = None,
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
    When `min_year` is set, rows with `year < min_year` are skipped before full column parsing.
    """
    target_team_to_league: Dict[str, int] = {}
    baselines: Dict[Tuple[int, int], dict] = {}
    seasons: Dict[Tuple[int, int, int], dict] = {}
    names: Dict[int, str] = {}
    stint_counters: Dict[Tuple[int, int, int], int] = {}

    if not path.exists():
        return baselines, seasons, names

    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line or line == "\n":
                continue
            if line[0] == "/":
                if line.startswith("//"):
                    m = RE_BAT_TEAM_MAP.match(line.strip())
                    if m:
                        lid = int(m.group(2))
                        if lid in target_league_ids:
                            target_team_to_league[m.group(1)] = lid
                continue

            # Fast pre-filter on first 5 columns (pid, last, first, year, team_id)
            head = line.split(",", 5)
            if len(head) < 6:
                continue
            tid_str = head[4].strip()
            league_id = target_team_to_league.get(tid_str)
            if league_id is None:
                continue

            year = _safe_int(head[3])
            if min_year is not None and year < min_year:
                continue

            tail = head[5].split(",")
            # tail[0] corresponds to original parts[5]; split_id (parts[27]) is tail[22]
            if len(tail) < 25:
                continue
            if tail[22].strip() != "1":
                continue

            pid = _safe_int(head[0])
            team_id = int(tid_str)
            full_name = _format_player_name(head[2], head[1])
            if full_name:
                names[pid] = full_name

            g = _safe_int(tail[0])
            pa = _safe_int(tail[2])
            ab = _safe_int(tail[3])
            h = _safe_int(tail[4])
            d2 = _safe_int(tail[5])
            d3 = _safe_int(tail[6])
            hr = _safe_int(tail[7])
            rbi = _safe_int(tail[8])
            r = _safe_int(tail[9])
            sb = _safe_int(tail[10])
            bb = _safe_int(tail[12])
            hbp = _safe_int(tail[13])
            k = _safe_int(tail[14])
            sf = _safe_int(tail[16]) if len(tail) > 16 else 0
            ibb = _safe_int(tail[18]) if len(tail) > 18 else 0
            war = _safe_float(tail[21]) if len(tail) > 21 else None

            skey = (pid, league_id, year)
            srec = seasons.get(skey)
            if srec is None:
                seasons[skey] = {
                    "team_id": team_id,
                    "g": g, "pa": pa, "ab": ab, "r": r, "h": h,
                    "doubles": d2, "triples": d3, "hr": hr,
                    "rbi": rbi, "bb": bb, "ibb": ibb, "hbp": hbp, "sf": sf, "k": k, "sb": sb,
                    "war": war,
                }
            else:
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
                srec["ibb"] += ibb
                srec["hbp"] += hbp
                srec["sf"] += sf
                srec["k"] += k
                srec["sb"] += sb
                if war is not None:
                    srec["war"] = round((srec["war"] or 0.0) + war, 2)

            if collect_team_splits is not None:
                tkey = (pid, league_id, year, team_id)
                trec = collect_team_splits.get(tkey)
                if trec is None:
                    st_ord = stint_counters.get(skey, 0) + 1
                    stint_counters[skey] = st_ord
                    collect_team_splits[tkey] = {
                        "stint_order": st_ord,
                        "g": g, "ab": ab, "r": r, "h": h,
                        "doubles": d2, "triples": d3, "hr": hr,
                        "rbi": rbi, "bb": bb, "ibb": ibb, "hbp": hbp, "sf": sf, "k": k, "sb": sb,
                        "war": war,
                    }
                else:
                    trec["g"] += g
                    trec["ab"] += ab
                    trec["r"] += r
                    trec["h"] += h
                    trec["doubles"] += d2
                    trec["triples"] += d3
                    trec["hr"] += hr
                    trec["rbi"] += rbi
                    trec["bb"] += bb
                    trec["ibb"] += ibb
                    trec["hbp"] += hbp
                    trec["sf"] += sf
                    trec["k"] += k
                    trec["sb"] += sb
                    if war is not None:
                        trec["war"] = round((trec["war"] or 0.0) + war, 2)

            if year < baseline_before_season:
                bkey = (pid, league_id)
                brec = baselines.get(bkey)
                if brec is None:
                    baselines[bkey] = {
                        "max_season": year,
                        "g": g, "ab": ab, "r": r, "h": h,
                        "doubles": d2, "triples": d3, "hr": hr,
                        "rbi": rbi, "bb": bb, "ibb": ibb, "hbp": hbp, "sf": sf, "k": k, "sb": sb,
                        "war": war,
                    }
                else:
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
                    brec["ibb"] += ibb
                    brec["hbp"] += hbp
                    brec["sf"] += sf
                    brec["k"] += k
                    brec["sb"] += sb
                    if war is not None:
                        brec["war"] = round((brec["war"] or 0.0) + war, 2)

    return baselines, seasons, names


def parse_pitching_export(
    path: Path,
    target_league_ids: Set[int],
    baseline_before_season: int,
    min_year: Optional[int] = None,
    collect_team_splits: Optional[Dict[Tuple[int, int, int, int], dict]] = None,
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
      ..., 22:hr, ..., 37:hld, ..., 46:split_id
    When `min_year` is set, rows with `year < min_year` are skipped before full column parsing.
    """
    target_team_to_league: Dict[str, int] = {}
    baselines: Dict[Tuple[int, int], dict] = {}
    seasons: Dict[Tuple[int, int, int], dict] = {}
    names: Dict[int, str] = {}
    stint_counters: Dict[Tuple[int, int, int], int] = {}

    if not path.exists():
        return baselines, seasons, names

    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line or line == "\n":
                continue
            if line[0] == "/":
                if line.startswith("//"):
                    m = RE_PIT_TEAM_MAP.match(line.strip())
                    if m:
                        lid = int(m.group(2))
                        if lid in target_league_ids:
                            target_team_to_league[m.group(1)] = lid
                continue

            # Fast pre-filter on first 5 columns (pid, last, first, year, team_id)
            head = line.split(",", 5)
            if len(head) < 6:
                continue
            tid_str = head[4].strip()
            league_id = target_team_to_league.get(tid_str)
            if league_id is None:
                continue

            year = _safe_int(head[3])
            if min_year is not None and year < min_year:
                continue

            tail = head[5].split(",")
            # tail[0] corresponds to original parts[5]; split_id (parts[46]) is tail[41]
            if len(tail) < 44:
                continue
            if tail[41].strip() != "1":
                continue

            pid = _safe_int(head[0])
            team_id = int(tid_str)
            full_name = _format_player_name(head[2], head[1])
            if full_name:
                names[pid] = full_name

            g = _safe_int(tail[0])
            gs = _safe_int(tail[1])
            w = _safe_int(tail[2])
            l = _safe_int(tail[3])
            sv = _safe_int(tail[4])
            outs = _ip_str_to_outs(tail[5])
            h = _safe_int(tail[6])
            r = _safe_int(tail[7])
            er = _safe_int(tail[8])
            bb = _safe_int(tail[9])
            hbp = _safe_int(tail[10])
            k = _safe_int(tail[11])
            hr = _safe_int(tail[17])
            hld = _safe_int(tail[32]) if len(tail) > 32 else 0
            war = _safe_float(tail[39]) if len(tail) > 39 else None

            skey = (pid, league_id, year)
            srec = seasons.get(skey)
            if srec is None:
                seasons[skey] = {
                    "team_id": team_id,
                    "g": g, "gs": gs, "w": w, "l": l, "sv": sv, "hld": hld,
                    "outs": outs, "h": h, "r": r, "er": er, "bb": bb, "hbp": hbp, "k": k, "hr": hr,
                    "war": war,
                }
            else:
                srec["team_id"] = team_id
                srec["g"] += g
                srec["gs"] += gs
                srec["w"] += w
                srec["l"] += l
                srec["sv"] += sv
                srec["hld"] += hld
                srec["outs"] += outs
                srec["h"] += h
                srec["r"] += r
                srec["er"] += er
                srec["bb"] += bb
                srec["hbp"] += hbp
                srec["k"] += k
                srec["hr"] += hr
                if war is not None:
                    srec["war"] = round((srec["war"] or 0.0) + war, 2)

            if collect_team_splits is not None:
                tkey = (pid, league_id, year, team_id)
                trec = collect_team_splits.get(tkey)
                if trec is None:
                    st_ord = stint_counters.get(skey, 0) + 1
                    stint_counters[skey] = st_ord
                    collect_team_splits[tkey] = {
                        "stint_order": st_ord,
                        "g": g, "gs": gs, "w": w, "l": l, "sv": sv,
                        "outs": outs, "h": h, "r": r, "er": er, "bb": bb, "hbp": hbp, "k": k, "hr": hr,
                        "war": war,
                    }
                else:
                    trec["g"] += g
                    trec["gs"] += gs
                    trec["w"] += w
                    trec["l"] += l
                    trec["sv"] += sv
                    trec["outs"] += outs
                    trec["h"] += h
                    trec["r"] += r
                    trec["er"] += er
                    trec["bb"] += bb
                    trec["hbp"] += hbp
                    trec["k"] += k
                    trec["hr"] += hr
                    if war is not None:
                        trec["war"] = round((trec["war"] or 0.0) + war, 2)

            if year < baseline_before_season:
                bkey = (pid, league_id)
                brec = baselines.get(bkey)
                if brec is None:
                    baselines[bkey] = {
                        "max_season": year,
                        "g": g, "gs": gs, "w": w, "l": l, "sv": sv, "hld": hld,
                        "outs": outs, "h": h, "r": r, "er": er, "bb": bb, "k": k, "hr": hr,
                        "war": war,
                    }
                else:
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
                    brec["r"] += r
                    brec["er"] += er
                    brec["bb"] += bb
                    brec["k"] += k
                    brec["hr"] += hr
                    if war is not None:
                        brec["war"] = round((brec["war"] or 0.0) + war, 2)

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
                    full = _format_player_name(first_name, last_name)
                    if full:
                        names[pid] = full
        except OSError:
            continue
    return names
