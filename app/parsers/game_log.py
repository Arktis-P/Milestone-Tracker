import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

RE_INNING_EN = re.compile(r"(Top|Bottom) of the (\d+)(?:st|nd|rd|th)", re.IGNORECASE)
RE_INNING_KO = re.compile(r"(\d+)회\s*(초|말)")
RE_PITCHING = re.compile(
    r'(?:Pitching(?:\s+for[^:]+)?|투구)\s*:\s*(?:[RL]HP|우투수|좌투수)\s*<a[^>]*player_(\d+)\.html"[^>]*>([^<]+)</a>',
    re.IGNORECASE,
)
RE_BATTING = re.compile(
    r'(?:Batting|Pinch Hitting|타격|대타\s*출전)\s*:\s*(?:[RLS]HB|우타자|좌타자|양타자)\s*<a[^>]*player_(\d+)\.html"[^>]*>([^<]+)</a>',
    re.IGNORECASE,
)
RE_PITCHING_SUB = re.compile(
    r'(?:Pitching|피칭)\s*:\s*(?:[RL]HP|우투수|좌투수)\s*<a[^>]*player_(\d+)\.html"[^>]*>([^<]+)</a>',
    re.IGNORECASE,
)

RE_HR = re.compile(r"\bHOME RUN\b|홈런", re.IGNORECASE)
RE_TRIPLE = re.compile(r"\bTRIPLE\b|3루타", re.IGNORECASE)
RE_DOUBLE = re.compile(r"\bDOUBLE\b|2루타", re.IGNORECASE)
RE_SINGLE = re.compile(
    r"\bSINGLE\b|1루타|희생\s*번트[^\n]*(?:타자\s*세이프|세이프!)|\bSac(?:rifice)?\s+Bunt[^\n]*batter\s+SAFE",
    re.IGNORECASE,
)
RE_WALK = re.compile(r"\bBase on Balls\b|\bIntentional Walk\b|볼넷|고의사구", re.IGNORECASE)
RE_HBP = re.compile(r"\bHit by Pitch\b|몸에\s*맞는\s*공", re.IGNORECASE)
RE_SAC = re.compile(
    r"\bSac(?:rifice)?\s+(?:Fly|Bunt)\b|\bSac\s+Fly\b|\bSac\s+Bunt\b|희생\s*(?:번트|플라이|타)",
    re.IGNORECASE,
)
RE_CI = re.compile(r"Catchers? interference|타격\s*방해", re.IGNORECASE)
RE_STRIKEOUT = re.compile(r"\bStrikes out\b|삼진", re.IGNORECASE)
RE_STEAL = re.compile(
    r"\bsteals\s+(?:2nd|3rd|home)\b|(?:2루|3루|홈)\s*도루합니다|(?:2루|3루|홈)\s*도루\s*\(",
    re.IGNORECASE,
)
RE_SCORES = re.compile(r"\bscores\b|득점", re.IGNORECASE)
RE_PITCH_LINE = re.compile(r"^\[%N\]\s*(\d+-\d+):\s*(.+)$")
RE_PA_OUT = re.compile(
    r"\b(?:Strikes out|Fly out|Ground out|Line out|Pop out|Grounds into|Reaches on|Fielder's choice|Bunt groundout|Bunt popout|Out on)\b|"
    r"(?:땅볼\s*아웃|플라이\s*아웃|플라이아웃|라인\s*아웃|팝\s*아웃|병살타|야수\s*선택|실책\s*출루|번트\s*(?:땅볼|팝|플라이)?\s*아웃)",
    re.IGNORECASE,
)


def _parse_inning(line: str) -> Optional[Tuple[str, int, str]]:
    """Returns (half_en, inning_num, inning_ko) from English or Korean [%T] line."""
    m_en = RE_INNING_EN.search(line)
    if m_en:
        half = m_en.group(1).lower()
        num = int(m_en.group(2))
        return half, num, f"{num}회{'초' if half == 'top' else '말'}"
    m_ko = RE_INNING_KO.search(line)
    if m_ko:
        num = int(m_ko.group(1))
        half_ko = m_ko.group(2)
        half = "top" if half_ko == "초" else "bottom"
        return half, num, f"{num}회{half_ko}"
    return None


def _describe_hr(line: str) -> str:
    low = line.lower()
    if "grand slam" in low or "만루" in line:
        return "만루 홈런"
    if "3-run" in low or "three-run" in low or "쓰리런" in line or "3점" in line:
        return "3점 홈런"
    if "2-run" in low or "two-run" in low or "투런" in line or "2점" in line:
        return "2점 홈런"
    if "solo" in low or "솔로" in line:
        return "솔로 홈런"
    return "홈런"


def extract_milestone_play_context(
    save_path: Path,
    game_id: int,
    player_id: int,
    stat_type: str,
    stat_key: str,
    nth_in_game: int = 1,
) -> Tuple[Optional[int], Optional[str], Optional[str]]:
    """
    Parses `news/txt/leagues/log_<game_id>.txt` to pinpoint the exact play where a
    milestone was crossed, returning:
      (opponent_player_id, opponent_player_name, play_context_template)
    where `play_context_template` uses `{opp}` placeholder so the API can render
    either Korean or English opponent names dynamically (e.g., "4회초 {opp} 상대로 3점 홈런").
    """
    raw_gid = game_id % 100000 if game_id >= 200000000 else game_id
    log_file = save_path / "news" / "txt" / "leagues" / f"log_{raw_gid}.txt"
    try:
        if not log_file.exists():
            return None, None, None
        lines = log_file.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None, None, None

    inning_ko = ""
    cur_pitcher_id: Optional[int] = None
    cur_pitcher_name: Optional[str] = None
    cur_batter_id: Optional[int] = None
    cur_batter_name: Optional[str] = None

    count = 0
    nth = max(1, nth_in_game)

    for idx, line in enumerate(lines):
        if line.startswith("[%T]"):
            inn_info = _parse_inning(line)
            if inn_info:
                inning_ko = inn_info[2]
            m_p = RE_PITCHING.search(line)
            if m_p:
                cur_pitcher_id = int(m_p.group(1))
                cur_pitcher_name = m_p.group(2).strip()
            continue

        if line.startswith("[%B]"):
            m_ps = RE_PITCHING_SUB.search(line)
            if m_ps:
                cur_pitcher_id = int(m_ps.group(1))
                cur_pitcher_name = m_ps.group(2).strip()
                continue
            m_b = RE_BATTING.search(line)
            if m_b:
                cur_batter_id = int(m_b.group(1))
                cur_batter_name = m_b.group(2).strip()
                continue

        if not line.startswith("[%N]"):
            continue

        # --- Batting events ---
        if stat_type == "batting" and cur_batter_id == player_id:
            desc = None
            if stat_key == "hr" and RE_HR.search(line):
                # Peek next [%N] lines to count runners scoring if not explicitly stated
                next_block = " ".join(l for l in lines[idx : idx + 6] if l.startswith("[%N]"))
                scores_cnt = len(RE_SCORES.findall(next_block))
                if scores_cnt >= 3:
                    desc = "만루 홈런"
                elif scores_cnt == 2:
                    desc = "3점 홈런"
                elif scores_cnt == 1:
                    desc = "2점 홈런"
                else:
                    desc = _describe_hr(line)
            elif stat_key == "h":
                if RE_HR.search(line):
                    desc = "홈런"
                elif RE_TRIPLE.search(line):
                    desc = "3루타"
                elif RE_DOUBLE.search(line):
                    desc = "2루타"
                elif RE_SINGLE.search(line):
                    desc = "안타"
            elif stat_key == "bb" and RE_WALK.search(line):
                desc = "볼넷"
            elif stat_key == "rbi":
                if RE_HR.search(line):
                    desc = "홈런 타점"
                elif RE_SCORES.search(line):
                    desc = "적시타/타점"

            if desc:
                count += 1
                if count >= nth:
                    ctx = f"{inning_ko} {{opp}} 상대로 {desc}".strip() if cur_pitcher_name else f"{inning_ko} {desc}".strip()
                    return cur_pitcher_id, cur_pitcher_name, ctx

        # Stolen base can happen while another batter is up
        if stat_type == "batting" and stat_key == "sb" and RE_STEAL.search(line) and f"player_{player_id}.html" in line:
            count += 1
            if count >= nth:
                ctx = f"{inning_ko} {{opp}} 상대로 도루".strip() if cur_pitcher_name else f"{inning_ko} 도루".strip()
                return cur_pitcher_id, cur_pitcher_name, ctx

        # --- Pitching events ---
        if stat_type == "pitching" and cur_pitcher_id == player_id:
            if stat_key == "k" and RE_STRIKEOUT.search(line):
                count += 1
                if count >= nth:
                    kind = "루킹 삼진" if ("looking" in line.lower() or "루킹" in line) else "헛스윙 삼진"
                    ctx = f"{inning_ko} {{opp}} 상대로 {kind}".strip() if cur_batter_name else f"{inning_ko} {kind}".strip()
                    return cur_batter_id, cur_batter_name, ctx

    return None, None, None


def parse_game_log_summary(
    save_path: Path,
    game_id: int,
    away_team_id: int,
    home_team_id: int,
    away_score: int,
    home_score: int,
    expected_player_ids: Optional[Set[int]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Single-pass parser for `news/txt/leagues/log_<raw_gid>.txt`.
    Extracts structured PBP events for caching in `game_pbp_summary`:
      - grand_slams: list of grand slam HRs
      - walkoff: walk-off play dict if home team won in bottom 9th+
      - immaculate_innings: 3 batters, 9 pitches, 3 Ks by a single pitcher in one half-inning
      - b2b_hrs: 2/3/4+ consecutive HRs by same team in the same half-inning
      - batter_pa: {str(pid): "H,HR,O,W,..."} chronological plate appearance codes
    Returns None if log file doesn't exist or doesn't belong to this game (season overwrite guard).
    """
    raw_gid = game_id % 100000 if game_id >= 200000000 else game_id
    log_file = save_path / "news" / "txt" / "leagues" / f"log_{raw_gid}.txt"
    try:
        if not log_file.exists():
            return None
        lines = log_file.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    if not lines:
        return None

    # Verify log actually belongs to this game (protects against OOTP overwriting log_1.txt in a later season)
    if expected_player_ids:
        found_pids: Set[int] = set()
        for ln in lines[:120]:
            for pm in re.finditer(r"player_(\d+)\.html", ln):
                found_pids.add(int(pm.group(1)))
        if len(found_pids & expected_player_ids) < 2:
            return None

    grand_slams: List[Dict[str, Any]] = []
    immaculate_innings: List[Dict[str, Any]] = []
    b2b_hrs: List[Dict[str, Any]] = []
    batter_pa: Dict[str, List[str]] = {}
    pitcher_pa: Dict[str, List[str]] = {}
    walkoff: Optional[Dict[str, Any]] = None

    half = ""
    inning_num = 0
    inning_ko = ""
    bat_team_id = away_team_id
    pit_team_id = home_team_id
    cur_pitcher_id: Optional[int] = None
    cur_pitcher_name: str = ""
    cur_batter_id: Optional[int] = None
    cur_batter_name: str = ""

    # Per-half-inning trackers
    inn_pitchers: Set[int] = set()
    inn_pitches: int = 0
    inn_batters: List[str] = []
    inn_ks: int = 0
    hr_chain: List[Dict[str, Any]] = []
    cur_pa_recorded = False

    def _flush_hr_chain() -> None:
        nonlocal hr_chain
        if len(hr_chain) >= 2:
            b2b_hrs.append({
                "count": len(hr_chain),
                "team_id": bat_team_id,
                "inning": inning_ko,
                "batters": [{"player_id": x["pid"], "name": x["name"]} for x in hr_chain],
                "pitcher_name": hr_chain[-1].get("pitcher_name", ""),
            })
        hr_chain = []

    def _flush_half_inning() -> None:
        nonlocal inn_pitchers, inn_pitches, inn_batters, inn_ks
        _flush_hr_chain()
        if (
            len(inn_pitchers) == 1
            and inn_pitches == 9
            and len(inn_batters) == 3
            and inn_ks == 3
            and cur_pitcher_id is not None
        ):
            immaculate_innings.append({
                "pitcher_id": cur_pitcher_id,
                "pitcher_name": cur_pitcher_name,
                "team_id": pit_team_id,
                "inning": inning_ko,
                "batters": list(inn_batters),
            })
        inn_pitchers = set()
        inn_pitches = 0
        inn_batters = []
        inn_ks = 0

    # Track last scoring play in Bottom 9th+ for walk-off detection
    last_bot_score_play: Optional[Dict[str, Any]] = None

    for idx, line in enumerate(lines):
        if line.startswith("[%T]"):
            if inning_num > 0:
                _flush_half_inning()
            inn_info = _parse_inning(line)
            if inn_info:
                half, inning_num, inning_ko = inn_info
                bat_team_id = away_team_id if half == "top" else home_team_id
                pit_team_id = home_team_id if half == "top" else away_team_id
            m_p = RE_PITCHING.search(line)
            if m_p:
                cur_pitcher_id = int(m_p.group(1))
                cur_pitcher_name = m_p.group(2).strip()
                inn_pitchers.add(cur_pitcher_id)
            cur_batter_id = None
            cur_batter_name = ""
            cur_pa_recorded = False
            continue

        if line.startswith("[%F]"):
            _flush_half_inning()
            continue

        if line.startswith("[%B]"):
            m_ps = RE_PITCHING_SUB.search(line)
            if m_ps:
                cur_pitcher_id = int(m_ps.group(1))
                cur_pitcher_name = m_ps.group(2).strip()
                inn_pitchers.add(cur_pitcher_id)
                continue
            m_b = RE_BATTING.search(line)
            if m_b:
                cur_batter_id = int(m_b.group(1))
                cur_batter_name = m_b.group(2).strip()
                inn_batters.append(cur_batter_name)
                cur_pa_recorded = False
                continue

        if not line.startswith("[%N]"):
            continue

        mp = RE_PITCH_LINE.match(line)
        if mp:
            inn_pitches += 1
            body = mp.group(2)

            if RE_HR.search(body):
                next_block = " ".join(l for l in lines[idx : idx + 6] if l.startswith("[%N]"))
                scores_cnt = len(RE_SCORES.findall(next_block))
                is_gs = scores_cnt >= 3 or ("grand slam" in body.lower()) or ("만루" in body)
                if is_gs and cur_batter_id is not None:
                    grand_slams.append({
                        "player_id": cur_batter_id,
                        "player_name": cur_batter_name,
                        "team_id": bat_team_id,
                        "pitcher_id": cur_pitcher_id,
                        "pitcher_name": cur_pitcher_name,
                        "inning": inning_ko,
                    })
                if cur_batter_id is not None:
                    if not cur_pa_recorded:
                        batter_pa.setdefault(str(cur_batter_id), []).append("HR")
                        if cur_pitcher_id is not None:
                            pitcher_pa.setdefault(str(cur_pitcher_id), []).append("H")
                        cur_pa_recorded = True
                    hr_chain.append({
                        "pid": cur_batter_id,
                        "name": cur_batter_name,
                        "pitcher_name": cur_pitcher_name,
                    })
                    if half == "bottom" and inning_num >= 9:
                        hr_desc = "만루 홈런" if is_gs else (
                            "3점 홈런" if scores_cnt == 2 else ("2점 홈런" if scores_cnt == 1 else "솔로 홈런")
                        )
                        last_bot_score_play = {
                            "kind": "hr",
                            "player_id": cur_batter_id,
                            "player_name": cur_batter_name,
                            "team_id": home_team_id,
                            "pitcher_id": cur_pitcher_id,
                            "pitcher_name": cur_pitcher_name,
                            "inning": inning_ko,
                            "desc": f"{inning_ko} 끝내기 {hr_desc}",
                        }
                continue

            # Non-HR plate appearance outcomes break HR chain
            hit_kind = None
            if RE_TRIPLE.search(body):
                hit_kind = "3루타"
            elif RE_DOUBLE.search(body):
                hit_kind = "2루타"
            elif RE_SINGLE.search(body):
                hit_kind = "안타"

            if hit_kind:
                _flush_hr_chain()
                if cur_batter_id is not None and not cur_pa_recorded:
                    batter_pa.setdefault(str(cur_batter_id), []).append("H")
                    if cur_pitcher_id is not None:
                        pitcher_pa.setdefault(str(cur_pitcher_id), []).append("H")
                    cur_pa_recorded = True
                if half == "bottom" and inning_num >= 9 and cur_batter_id is not None:
                    next_block = " ".join(l for l in lines[idx : idx + 5] if l.startswith("[%N]"))
                    if RE_SCORES.search(next_block):
                        last_bot_score_play = {
                            "kind": "hit",
                            "player_id": cur_batter_id,
                            "player_name": cur_batter_name,
                            "team_id": home_team_id,
                            "pitcher_id": cur_pitcher_id,
                            "pitcher_name": cur_pitcher_name,
                            "inning": inning_ko,
                            "desc": f"{inning_ko} 끝내기 {hit_kind}",
                        }
                continue

            if RE_WALK.search(body) or RE_HBP.search(body) or RE_SAC.search(body) or RE_CI.search(body):
                _flush_hr_chain()
                if cur_batter_id is not None and not cur_pa_recorded:
                    batter_pa.setdefault(str(cur_batter_id), []).append("W")
                    if cur_pitcher_id is not None:
                        pitcher_pa.setdefault(str(cur_pitcher_id), []).append("W")
                    cur_pa_recorded = True
                if half == "bottom" and inning_num >= 9 and cur_batter_id is not None:
                    next_block = " ".join(l for l in lines[idx : idx + 5] if l.startswith("[%N]"))
                    if RE_SCORES.search(next_block):
                        wdesc = "밀어내기 볼넷" if RE_WALK.search(body) else (
                            "밀어내기 사구" if RE_HBP.search(body) else (
                                "희생플라이" if RE_SAC.search(body) else "결승 출루"
                            )
                        )
                        last_bot_score_play = {
                            "kind": "other",
                            "player_id": cur_batter_id,
                            "player_name": cur_batter_name,
                            "team_id": home_team_id,
                            "pitcher_id": cur_pitcher_id,
                            "pitcher_name": cur_pitcher_name,
                            "inning": inning_ko,
                            "desc": f"{inning_ko} 끝내기 {wdesc}",
                        }
                continue

            if RE_STRIKEOUT.search(body):
                _flush_hr_chain()
                inn_ks += 1
                if cur_batter_id is not None and not cur_pa_recorded:
                    batter_pa.setdefault(str(cur_batter_id), []).append("O")
                    if cur_pitcher_id is not None:
                        pitcher_pa.setdefault(str(cur_pitcher_id), []).append("K")
                    cur_pa_recorded = True
                continue

            if RE_PA_OUT.search(body):
                _flush_hr_chain()
                if cur_batter_id is not None and not cur_pa_recorded:
                    batter_pa.setdefault(str(cur_batter_id), []).append("O")
                    if cur_pitcher_id is not None:
                        pitcher_pa.setdefault(str(cur_pitcher_id), []).append("O")
                    cur_pa_recorded = True
                if half == "bottom" and inning_num >= 9 and cur_batter_id is not None:
                    next_block = " ".join(l for l in lines[idx : idx + 5] if l.startswith("[%N]"))
                    if RE_SCORES.search(next_block):
                        last_bot_score_play = {
                            "kind": "other",
                            "player_id": cur_batter_id,
                            "player_name": cur_batter_name,
                            "team_id": home_team_id,
                            "pitcher_id": cur_pitcher_id,
                            "pitcher_name": cur_pitcher_name,
                            "inning": inning_ko,
                            "desc": f"{inning_ko} 끝내기 결승점",
                        }
                continue

    _flush_half_inning()

    if home_score > away_score and last_bot_score_play:
        walkoff = last_bot_score_play

    return {
        "grand_slams": grand_slams,
        "walkoff": walkoff,
        "immaculate_innings": immaculate_innings,
        "b2b_hrs": b2b_hrs,
        "batter_pa": {k: ",".join(v) for k, v in batter_pa.items()},
        "pitcher_pa": {k: ",".join(v) for k, v in pitcher_pa.items()},
    }
