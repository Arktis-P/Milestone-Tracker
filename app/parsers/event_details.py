import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from .messages import extract_date_from_text
from ..localization import extract_and_localize_injury, localize_injury_phrase


def _call_loc_p(loc_p: Callable[..., str], name: str, player_id: Optional[int] = None) -> str:
    """Invoke loc_p(name, player_id) when supported, gracefully falling back to 1-arg loc_p(name)."""
    if player_id is not None:
        try:
            return loc_p(name, player_id)
        except TypeError:
            pass
    return loc_p(name)

RE_FLUFF_TITLE = re.compile(
    r"(^Speculation:|Visit White House|Hall of Fame Voting Begins|BNN Stats:|Winter Meetings (?:Start|Begin|End)|"
    r"The Offseason Begins|Enters Free Agency Market|Free Agents File|Tournament Round ends|"
    r"Power Rankings|Top 100 Prospects|Owner Goals|Scouting|Draft Pool|Preseason Predictions|"
    r"Talking Trade|Trade Rumor|Trade Talks|Trade Chatter|Seeking Trade|Discussing Trade|Shopping|Interested in|"
    r"Negotiations Ramping Up|in Negotiations with|Proposes Deal|Looking for a Deal|"
    r"Mum on Contract Rumors|No Comment on .+? Rumors|Silence Deafening on .+? Talks|Talking Contract|"
    r"Working on Contract|Close to Signing|Discussing Terms|"
    r"All-Star Fan Voting Update|All-Star Game Voting Begins|"
    r"All-Star Game Rosters Have Been Announced|"
    r"Hope(?:s)? to Make Deal|Looking to Deal|\bin Talks\b|"
    r"Won't Make Playoffs|Won't Get Playoff Berth|Season Won't Continue in Playoffs|"
    r"Playoff Hopes Officially Zero|Playoffs Won't Happen|Playoffs\?\s*No Chance|"
    r"No Playoff Berth Coming|Come up Short of Playoffs|Postseason Bid Ends for|"
    r"BNN\s*톱\s*100\s*유망주|BNN\s*스탯:|트레이드\s*논의|트레이드\s*협상|트레이드\s*회담|트레이드\s*분위기|트레이드\s*준비중|"
    r"계약\s*임박\?|대화\s*중이라는\s*소문|FA\s*선수\s*파일|자유\s*계약\s*선수\s*공시|Hoping\s+for\s+New\s+Contract|파워\s*랭킹|"
    r"구단주\s*목표|스카우팅|드래프트\s*풀|뉴스:\s*개막일|프리시즌\s*시작|오프시즌\s*시작|윈터\s*미팅)",
    re.IGNORECASE,
)

RE_SIGNING_RUMOR_BODY = re.compile(
    r"reportedly begun talking contract|if the deal comes to fruition|reportedly seeking a contract|"
    r"put a lid on the rumors|rumors about .{1,60} moving to .{1,60} persist|"
    r"would entertain playing at|implicated in contract talks|whispers of a deal between|"
    r"news of a potential contract deal|told a small gathering of reporters|"
    r"free agency period|file their paperwork to become free agents|"
    r"계약\s*협상\s*중이라는\s*보도|계약을\s*추진\s*중이라는\s*보도|현재\s*계약\s*협상\s*중이며|"
    r"계약이\s*성사되면|소문에\s*대해\s*말을\s*아꼈|제안을\s*수락하기를\s*바라고",
    re.IGNORECASE,
)

RE_TRADE_RUMOR_BODY = re.compile(
    r"potential trade|serious trade offer|discussed a trade|mulling over a trade|"
    r"preliminary discussions about possibly trading|placed .{1,50} on the trade block|"
    r"engaged in discussions .{1,80} about making a trade|"
    r"잠재적\s*트레이드|대화\s*가열",
    re.IGNORECASE,
)

RE_MINOR_LEAGUE_BODY = re.compile(
    r"\b(Arizona Fall League|Florida State League|Pioneer League|Northwest League|"
    r"Midwest League|South Atlantic League|Carolina League|California League|"
    r"Texas League|Eastern League|Southern League|International League|Pacific Coast League)\b|"
    r"(?:애리조나\s*폴\s*리그|플로리다\s*스테이트\s*리그|파이오니어\s*리그|노스웨스트\s*리그|"
    r"미드웨스트\s*리그|사우스\s*애틀랜틱\s*리그|캐롤라이나\s*리그|캘리포니아\s*리그|"
    r"텍사스\s*리그|이스턴\s*리그|서던\s*리그|남부\s*리그|인터내셔널\s*리그|퍼시픽\s*코스트\s*리그)",
    re.IGNORECASE,
)

POS_NAME_TO_ABBR = {
    "pitcher": "P",
    "catcher": "C",
    "first baseman": "1B",
    "second baseman": "2B",
    "third baseman": "3B",
    "shortstop": "SS",
    "left fielder": "LF",
    "center fielder": "CF",
    "right fielder": "RF",
    "designated hitter": "DH",
    "우투수": "RHP",
    "좌투수": "LHP",
    "선발 투수": "SP",
    "구원 투수": "RP",
    "투수": "P",
    "포수": "C",
    "1루수": "1B",
    "2루수": "2B",
    "3루수": "3B",
    "유격수": "SS",
    "좌익수": "LF",
    "중견수": "CF",
    "우익수": "RF",
    "지명타자": "DH",
    "지명 타자": "DH",
}

PITCHER_POS = {"RHP", "LHP", "SP", "RP", "CL", "P"}

RE_PLAYER_DESC = re.compile(
    r"\d+-year old(?:\s+minor league)?\s+(RHP|LHP|SP|RP|CL|C|1B|2B|3B|SS|LF|CF|RF|DH|OF|IF|UT)\s+([A-Z][A-Za-z'.-]+(?:\s+[A-Za-z'.-]+){1,3})"
)
RE_PLAYER_DESC_KO = re.compile(
    r"\d+세의\s+(?:마이너리그\s+)?(우투수|좌투수|선발\s*투수|구원\s*투수|투수|포수|1루수|2루수|3루수|유격수|좌익수|중견수|우익수|지명타자|RHP|LHP|SP|RP|CL|C|1B|2B|3B|SS|LF|CF|RF|DH|OF|IF|UT)\s+([가-힣A-Za-z'.-]+(?:\s+[가-힣A-Za-z'.-]+){0,3})"
)
RE_CASH = re.compile(r"\$[\d,]+(?:\s+in\s+cash)?", re.IGNORECASE)

MONTH_MAP = {
    "january": "01", "february": "02", "march": "03", "april": "04",
    "may": "05", "june": "06", "july": "07", "august": "08",
    "september": "09", "october": "10", "november": "11", "december": "12",
}
RE_DATE_TEXT = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})(?:st|nd|rd|th)?\s*,\s*(20\d{2}|19\d{2})\b",
    re.IGNORECASE,
)


def is_fluff_event(title: str, body: str, event_type: str = "") -> bool:
    t = title or ""
    b = body or ""
    if RE_FLUFF_TITLE.search(t):
        return True
    if event_type in ("signing", "trade") and "?" in t:
        return True
    if event_type == "signing" and RE_SIGNING_RUMOR_BODY.search(b[:600]):
        return True
    if event_type == "trade" and RE_TRADE_RUMOR_BODY.search(b[:600]):
        return True
    if RE_MINOR_LEAGUE_BODY.search(t + " " + b[:400]):
        return True
    return False


def infer_event_date(ev: Dict[str, Any], default_date: str = "") -> Tuple[str, str]:
    """
    Returns (display_date, sortable_iso_date) as YYYY-MM-DD so history events always
    show a real calendar date and sort chronologically in the unified [전체] view.
    """
    if ev.get("event_date"):
        d = ev["event_date"]
        return d, d
    body = ev.get("body") or ""
    dt = extract_date_from_text(body)
    if dt:
        return dt, dt
    if default_date:
        return default_date, default_date
    season = ev.get("season")
    if season:
        iso = f"{season}-11-15"
        return iso, iso
    return "2026-10-31", "2026-10-31"


def _detect_subleague(title: str, body: str, league_abbr: str) -> str:
    txt = f"{title} {body[:500]}"
    if re.search(r"\bNational League\b|\bNL\b|내셔널\s*리그", txt):
        return "NL"
    if re.search(r"\bAmerican League\b|\bAL\b|아메리칸\s*리그", txt):
        return "AL"
    if re.search(r"\bKBO\b", txt, re.IGNORECASE) or (league_abbr or "").upper() == "KBO":
        return "KBO"
    return league_abbr or ""


def _extract_assets_detailed(
    clause: str, loc_p: Callable[[str], str]
) -> Tuple[List[Tuple[str, str, str]], Optional[str]]:
    """
    Extracts [(raw_en_name, localized_name, pos_code), ...] and optional cash string.
    Supports both English and Korean OOTP player descriptions.
    """
    players: List[Tuple[str, str, str]] = []
    seen = set()
    for m in RE_PLAYER_DESC.finditer(clause):
        pos = m.group(1).upper()
        raw_name = m.group(2).strip().rstrip(".,;")
        raw_name = re.sub(r"\s+(?:to|for|with|and|from|in|today|earlier)(?:\s+the)?$", "", raw_name, flags=re.IGNORECASE).strip()
        if raw_name and raw_name.lower() not in seen:
            seen.add(raw_name.lower())
            players.append((raw_name, loc_p(raw_name), pos))
    if not players:
        for m in RE_PLAYER_DESC_KO.finditer(clause):
            pos_raw = re.sub(r"\s+", " ", m.group(1).strip())
            pos = POS_NAME_TO_ABBR.get(pos_raw, pos_raw.upper())
            raw_name = m.group(2).strip().rstrip(".,;")
            # Trim trailing Korean connectors/particles (e.g. "및", "의 대가로", "선수가", "의 이동이")
            raw_name = re.split(r"\s+(?:및|와|과|선수|의\s+대가|의\s+이동|을|를|이|가)\b", raw_name)[0].strip()
            raw_name = re.sub(r"(?:의|을|를|와|과|은|는)$", "", raw_name).strip()
            if raw_name and raw_name.lower() not in seen:
                seen.add(raw_name.lower())
                players.append((raw_name, loc_p(raw_name), pos))
    cash_m = RE_CASH.search(clause)
    cash = None
    if cash_m:
        amt = re.search(r"\$[\d,]+", cash_m.group(0))
        if amt:
            cash = f"현금 {amt.group(0)}"
    return players, cash


def _resolve_team_en_and_disp(
    raw_team: str, known_teams: Dict[str, str], loc_t: Callable[[str], str]
) -> Tuple[str, str]:
    t = raw_team.strip().strip(".,;")
    if "." in t:
        t = t.rsplit(".", 1)[-1].strip()
    t = re.sub(r"^(?:the|after the|that the|where the)\s+", "", t, flags=re.IGNORECASE).strip()
    t = re.sub(r"\s+(?:organization|has|have|had)$", "", t, flags=re.IGNORECASE).strip()
    low = t.lower()
    if low in known_teams:
        full = known_teams[low]
        return full, loc_t(full)
    sorted_known = sorted(known_teams.items(), key=lambda kv: -len(kv[0]))
    for k_low, full_name in sorted_known:
        if low == k_low or low.endswith(k_low):
            return full_name, loc_t(full_name)
    for k_low, full_name in sorted_known:
        parts = k_low.split()
        if parts[-1] == low or low.endswith(" " + parts[-1]) or parts[0] == low or low.endswith(" " + parts[0]):
            return full_name, loc_t(full_name)
    # Fallback: search for a known team name or unique city/nickname inside noisy clauses
    # e.g. "Dodgers announced today that they" -> "Los Angeles Dodgers"
    for k_low, full_name in sorted_known:
        if re.search(rf"\b{re.escape(k_low)}\b", low):
            return full_name, loc_t(full_name)
    # Check multi-word city/nickname prefixes/suffixes (e.g. "san diego", "white sox", "blue jays", "red sox", "dodgers")
    token_candidates: List[Tuple[int, str, str]] = []
    for k_low, full_name in sorted_known:
        parts = k_low.split()
        if len(parts) >= 2:
            # Last 2 words (e.g. "blue jays", "white sox"), first 2 words (e.g. "san diego", "los angeles")
            for sub in (" ".join(parts[-2:]), " ".join(parts[:2]), parts[-1], parts[0]):
                if len(sub) >= 4 and sub not in ("new", "los", "san", "st.", "city", "bay", "club", "team"):
                    token_candidates.append((len(sub), sub, full_name))
    token_candidates.sort(key=lambda x: -x[0])
    for _, sub, full_name in token_candidates:
        if re.search(rf"\b{re.escape(sub)}\b", low):
            return full_name, loc_t(full_name)
    return t, loc_t(t)


def _find_mentioned_teams(text: str, known_teams: Dict[str, str]) -> List[str]:
    """Finds known full team names mentioned in text, ordered by first appearance."""
    low = (text or "").lower()
    hits: List[Tuple[int, str]] = []
    seen: set = set()
    sorted_known = sorted(known_teams.items(), key=lambda kv: -len(kv[0]))
    for k_low, full_name in sorted_known:
        if full_name in seen:
            continue
        m = re.search(rf"\b{re.escape(k_low)}\b", low)
        if m:
            seen.add(full_name)
            hits.append((m.start(), full_name))
    if len(hits) < 2:
        for k_low, full_name in sorted_known:
            if full_name in seen:
                continue
            parts = k_low.split()
            for sub in (parts[-1], " ".join(parts[:2]) if len(parts) >= 2 else ""):
                if len(sub) >= 4 and sub not in ("new", "los", "san", "st.", "city", "bay"):
                    m = re.search(rf"\b{re.escape(sub)}\b", low)
                    if m:
                        seen.add(full_name)
                        hits.append((m.start(), full_name))
                        break
    hits.sort(key=lambda x: x[0])
    return [fn for _, fn in hits]


def parse_trade_events(
    ev: Dict[str, Any],
    known_teams: Dict[str, str],
    player_name_to_id: Dict[str, int],
    loc_p: Callable[[str], str],
    loc_t: Callable[[str], str],
    default_date: str = "",
) -> List[Dict[str, Any]]:
    """
    Parses OOTP trade news and returns 1 record PER TRADED PLAYER (not team-to-team),
    with full trade package (both sides' players & cash) in `context`.
    """
    body = (ev.get("body") or "").strip()
    title = (ev.get("title") or "").strip()
    if is_fluff_event(title, body, "trade"):
        return []

    disp_dt, sort_dt = infer_event_date(ev, default_date)
    first_block = " ".join(body.split("\n\n")[:2]).replace("\n", " ")

    team_a = team_b = ""
    clause_a = clause_b = ""

    # Pattern 0: explicit "send <clause_a> from (the) <TeamA> to (the) <TeamB> in exchange for <clause_b>"
    m0 = re.search(
        r"(?:will\s+send|has\s+sent|have\s+sent|sent|agreed\s+to\s+send|to\s+send)\s+(.+?)\s+from\s+(?:the\s+)?([A-Z][A-Za-z ']{2,35}?)\s+to\s+(?:the\s+)?([A-Z][A-Za-z ']{2,35}?)\s+(?:in\s+exchange\s+for|in\s+return\s+for|for)\s+(.+?)(?:\.\s|earlier\s+today|\.\s*$|$)",
        first_block,
    )
    if m0:
        clause_a, team_a, team_b, clause_b = m0.group(1), m0.group(2), m0.group(3), m0.group(4)

    if not team_a:
        m1 = re.search(
            r"(?:the\s+)?([A-Z][A-Za-z ']{2,45}?)\s+(?:will\s+send|has\s+worked\s+out\s+terms\s+of\s+a\s+deal\s+to\s+send|worked\s+out\s+terms\s+of\s+a\s+deal\s+to\s+send|has\s+agreed\s+(?:in\s+principle\s+)?to\s+(?:send|deal)|have\s+agreed\s+(?:in\s+principle\s+)?to\s+(?:send|deal)|agreed\s+(?:in\s+principle\s+)?to\s+(?:send|deal)|came\s+to\s+an\s+agreement\s+to\s+(?:send|deal)|have\s+sent|has\s+sent|sent)\s+(.+?)\s+to\s+(?:the\s+)?([A-Z][A-Za-z ']{2,40}?)\s+(?:in\s+exchange\s+for|in\s+return\s+for|for)\s+(.+?)(?:\.\s|earlier\s+today|\.\s*$|$)",
            first_block,
        )
        if m1:
            team_a, clause_a, team_b, clause_b = m1.group(1), m1.group(2), m1.group(3), m1.group(4)

    if not team_a:
        m2 = re.search(
            r"(?:as\s+)?(.+?)\s+left\s+(?:the\s+)?([A-Z][A-Za-z ']{2,40}?)\s+today\s+en\s+route\s+to\s+joining\s+(?:the\s+)?([A-Z][A-Za-z ']{2,40}?)(?:\s+organization)?\.\s+(.+?)\s+will\s+be\s+(?:traveling|heading)\s+to",
            first_block,
        )
        if m2:
            clause_a, team_a, team_b, clause_b = m2.group(1), m2.group(2), m2.group(3), m2.group(4)

    if not team_a:
        m3 = re.search(
            r"where\s+(.+?)\s+will\s+be\s+(?:swapped|sent|traded)\s+to\s+(?:the\s+)?([A-Z][A-Za-z ']{2,40}?)\s+with\s+(.+?)\s+(?:heading|going|moving)\s+to\s+(?:the\s+)?([A-Z][A-Za-z ']{2,40}?)(?:\.|$)",
            first_block,
        )
        if m3:
            clause_a, team_b, clause_b, team_a = m3.group(1), m3.group(2), m3.group(3), m3.group(4)

    if not team_a:
        m4 = re.search(
            r"([A-Z][A-Za-z ']{2,40}?)\s+will\s+(?:receive|get|acquire)\s+(.+?)\s+with\s+([A-Z][A-Za-z ']{2,40}?)\s+(?:receiving|getting|acquiring)\s+(.+?)(?:\s+in\s+return)?(?:\.|$)",
            first_block,
        )
        if m4:
            team_b, clause_a, team_a, clause_b = m4.group(1), m4.group(2), m4.group(3), m4.group(4)

    if not team_a:
        m5 = re.search(
            r"([A-Z][A-Za-z ']{2,40}?)\s+will\s+(?:receive|get|acquire)\s+(.+?)\s+in\s+a\s+(?:swap|deal|trade)\s+for\s+(.+?)(?:\.|$)",
            first_block,
        )
        if m5:
            team_b, clause_a, clause_b = m5.group(1), m5.group(2), m5.group(3)
            m_pair = re.search(r"that\s+the\s+([A-Z][A-Za-z ']{2,30}?)\s+and\s+(?:the\s+)?([A-Z][A-Za-z ']{2,30}?)\s+have", first_block)
            if not m_pair:
                m_pair = re.search(r"the\s+([A-Z][A-Za-z ']{2,30}?)\s+and\s+(?:the\s+)?([A-Z][A-Za-z ']{2,30}?)\s+have", first_block)
            if m_pair:
                t1, t2 = m_pair.group(1).strip(), m_pair.group(2).strip()
                _, tb_l = _resolve_team_en_and_disp(team_b, known_teams, loc_t)
                _, t1_l = _resolve_team_en_and_disp(t1, known_teams, loc_t)
                team_a = t2 if t1_l == tb_l else t1

    # Korean trade patterns
    ko_combined_assets = ""
    if not team_a:
        # K0: "<TeamA>에서는 <clause_a>, <TeamB>에서는 <clause_b>의 이동이 이루어집니다"
        mk1 = re.search(
            r"([가-힣A-Za-z0-9\s]{2,25}?)에서는\s+(.+?),\s*([가-힣A-Za-z0-9\s]{2,25}?)에서는\s+(.+?)(?:의\s*이동|을\s*보냅|를\s*보냅|\.|$)",
            first_block,
        )
        if mk1:
            team_a, clause_a, team_b, clause_b = mk1.group(1).strip(), mk1.group(2), mk1.group(3).strip(), mk1.group(4)

    if not team_a:
        # K1: "<TeamA> 구단과 <TeamB> 구단은 트레이드에 합의했으며, <clause_a>의 <T2>행과 <clause_b>의 <T1>행이 각각 결정되었습니다"
        mk_dest = re.search(
            r"([가-힣A-Za-z0-9\s]{2,25}?)\s*구단과\s+([가-힣A-Za-z0-9\s]{2,25}?)\s*구단은\s*트레이드에\s*합의했으며,\s*(.+?)의\s*[가-힣A-Za-z0-9\s]{1,20}?행과\s+(.+?)의\s*[가-힣A-Za-z0-9\s]{1,20}?행이",
            first_block,
        )
        if mk_dest:
            team_a, team_b, clause_a, clause_b = mk_dest.group(1).strip(), mk_dest.group(2).strip(), mk_dest.group(3), mk_dest.group(4)

    if not team_a:
        # K2: "<TeamA>의 팬들은 오늘 아침 <TeamB> 구단과의 <clause_a> 트레이드 소식을 접했습니다. 그 대가로 <TeamA> 구단이 받는 것은 <clause_b>입니다."
        mk_fans = re.search(
            r"([가-힣A-Za-z0-9\s]{2,25}?)의\s*팬들은\s*오늘\s*아침\s+([가-힣A-Za-z0-9\s]{2,25}?)\s*구단과의\s+(.+?)\s*트레이드\s*소식을\s*접했습니다\.\s*그\s*대가로\s*[가-힣A-Za-z0-9\s]{1,25}?\s*구단이\s*받는\s*것은\s+(.+?)(?:입니다|\.|$)",
            first_block,
        )
        if mk_fans:
            team_a, team_b, clause_a, clause_b = mk_fans.group(1).strip(), mk_fans.group(2).strip(), mk_fans.group(3), mk_fans.group(4)

    if not team_a:
        # K3: "<TeamA>의 ... 단장이 <TeamB>의 <clause_b> 트레이드 영입을 확정 지었습니다. 거래 완료를 위해 <T1>에서 <T2> 구단으로 <clause_a>의 이동이 이루어집니다."
        mk_gm = re.search(
            r"([가-힣A-Za-z0-9\s]{2,25}?)의\s+.{1,40}?단장이\s+([가-힣A-Za-z0-9\s]{2,25}?)의\s+(.+?)\s*트레이드\s*영입을\s*확정\s*지었습니다\.\s*거래\s*완료를\s*위해\s+.{1,35}?구단으로\s+(.+?)(?:의\s*이동|\.|$)",
            first_block,
        )
        if mk_gm:
            team_a, team_b, clause_b, clause_a = mk_gm.group(1).strip(), mk_gm.group(2).strip(), mk_gm.group(3), mk_gm.group(4)

    if not team_a:
        # K4: "<TeamA> 구단과 <TeamB> 구단이 ... <clause_a>의 대가로 <clause_b>"
        mk2 = re.search(r"(.+?)의\s*대가로\s+(.+?)(?:\.|$)", first_block)
        if mk2:
            clause_a, clause_b = mk2.group(1), mk2.group(2)
            m_tpair = re.search(r"([가-힣A-Za-z0-9\s]{2,25}?)\s*구단과\s+([가-힣A-Za-z0-9\s]{2,25}?)\s*구단", first_block)
            if m_tpair:
                team_a, team_b = m_tpair.group(1).strip(), m_tpair.group(2).strip()

    if not team_a:
        # K5: "<TeamA>에서 <TeamB> 구단으로 <clause_a>의 이동이 결정됨에 따라 작별의 인사가 이루어졌습니다. 반대급부로 <clause_b>"
        mk_farewell = re.search(
            r"([가-힣A-Za-z0-9\s]{2,25}?)에서\s+([가-힣A-Za-z0-9\s]{2,25}?)\s*구단으로\s+(.+?)의\s*이동이\s*결정됨에\s*따라\s*작별의\s*인사가\s*이루어졌습니다\.\s*반대급부로\s+(.+?)(?:이\s*이동|가\s*이동|을\s*받|를\s*받|이\s*합류|가\s*합류|\.|$)",
            first_block,
        )
        if mk_farewell:
            team_a, team_b, clause_a, clause_b = (
                mk_farewell.group(1).strip(),
                mk_farewell.group(2).strip(),
                mk_farewell.group(3),
                mk_farewell.group(4),
            )

    if not team_a:
        # K6: combined Korean swap/acquire templates where OOTP joins both sides with "및":
        #   "... <TeamA> 구단은 <TeamB> 구단과 서로 <assets>의 교환을 하게 됩니다."
        #   "이번 트레이드를 통해 <TeamA> 구단과 <TeamB> 구단은 각각 <assets> 영입에 성공합니다."
        #   "<TeamA> 구단과 <TeamB> 구단에서 각각 <assets>..."
        mk_swap = re.search(
            r"([가-힣A-Za-z0-9\s]{2,25}?)\s*구단[은과]\s+([가-힣A-Za-z0-9\s]{2,25}?)\s*구단(?:에서|[과은])\s*(?:서로|각각)\s+(.+?)(?:의\s*교환을\s*하게|영입에\s*성공|의\s*이동|\.|$)",
            first_block,
        )
        if mk_swap:
            team_a, team_b, ko_combined_assets = mk_swap.group(1).strip(), mk_swap.group(2).strip(), mk_swap.group(3)

    if team_a and team_b and ko_combined_assets:
        ta_en, ta_disp = _resolve_team_en_and_disp(team_a, known_teams, loc_t)
        tb_en, tb_disp = _resolve_team_en_and_disp(team_b, known_teams, loc_t)
        all_p, all_c = _extract_assets_detailed(ko_combined_assets, loc_p)
        resolved_all = []
        for raw_en, _disp, pos in all_p:
            pid = player_name_to_id.get(raw_en.lower())
            resolved_all.append((raw_en, pid, _call_loc_p(loc_p, raw_en, pid), pos))
        names = [x[2] for x in resolved_all] + ([all_c] if all_c else [])
        summary = f"{ta_disp} ↔ {tb_disp} 트레이드 ({', '.join(names)})" if names else f"{ta_disp} ↔ {tb_disp} 트레이드"
        results_k5: List[Dict[str, Any]] = []
        for idx, (raw_en, pid, disp_name, pos) in enumerate(resolved_all, 1):
            results_k5.append({
                "record_id": f"ev_{ev['message_id']}_{idx}",
                "date": disp_dt,
                "sort_key": (sort_dt, 0, ev["message_id"] * 100 + idx),
                "league_abbr": ev.get("league_abbr") or "",
                "scope": "history",
                "subject": "pitching" if pos in PITCHER_POS else "batting",
                "tier": "common",
                "label": "트레이드",
                "player_id": pid,
                "player_name": disp_name,
                "player_name_en": raw_en,
                "is_retired": False,
                "team_name": ta_disp,
                "opponent_name": tb_disp,
                "opponent_player_name": "",
                "value_text": f"MSG#{ev['message_id']}",
                "context": summary,
                "message_id": ev["message_id"],
            })
        if results_k5:
            return results_k5

    if team_a and team_b:
        ta_en, ta_disp = _resolve_team_en_and_disp(team_a, known_teams, loc_t)
        tb_en, tb_disp = _resolve_team_en_and_disp(team_b, known_teams, loc_t)
        known_full_set = set(known_teams.values())
        if ta_en not in known_full_set or tb_en not in known_full_set:
            mentioned = _find_mentioned_teams(first_block + " " + title, known_teams)
            if ta_en not in known_full_set:
                alt = next((t for t in mentioned if t != tb_en), None)
                if alt:
                    ta_en, ta_disp = alt, loc_t(alt)
            if tb_en not in known_full_set:
                alt = next((t for t in mentioned if t != ta_en), None)
                if alt:
                    tb_en, tb_disp = alt, loc_t(alt)
        pa, ca = _extract_assets_detailed(clause_a, loc_p)
        pb, cb = _extract_assets_detailed(clause_b, loc_p)
        pa_res = []
        for raw_en, _disp, pos in pa:
            pid = player_name_to_id.get(raw_en.lower())
            pa_res.append((raw_en, pid, _call_loc_p(loc_p, raw_en, pid), pos))
        pb_res = []
        for raw_en, _disp, pos in pb:
            pid = player_name_to_id.get(raw_en.lower())
            pb_res.append((raw_en, pid, _call_loc_p(loc_p, raw_en, pid), pos))

        side_a_names = [x[2] for x in pa_res] + ([ca] if ca else [])
        side_b_names = [x[2] for x in pb_res] + ([cb] if cb else [])
        a_txt = ", ".join(side_a_names) if side_a_names else "지명권/기타"
        b_txt = ", ".join(side_b_names) if side_b_names else "지명권/기타"
        summary = f"{ta_disp}({a_txt}) ↔ {tb_disp}({b_txt})"

        results: List[Dict[str, Any]] = []
        idx = 0
        # Players sent by Team A -> Team B
        for raw_en, pid, disp_name, pos in pa_res:
            idx += 1
            results.append({
                "record_id": f"ev_{ev['message_id']}_{idx}",
                "date": disp_dt,
                "sort_key": (sort_dt, 0, ev["message_id"] * 100 + idx),
                "league_abbr": ev.get("league_abbr") or "",
                "scope": "history",
                "subject": "pitching" if pos in PITCHER_POS else "batting",
                "tier": "common",
                "label": "트레이드",
                "player_id": pid,
                "player_name": disp_name,
                "player_name_en": raw_en,
                "is_retired": False,
                "team_name": ta_disp,
                "opponent_name": tb_disp,
                "dest_team_en": tb_en,
                "opponent_player_name": "",
                "value_text": f"MSG#{ev['message_id']}",
                "context": summary,
                "message_id": ev["message_id"],
            })
        # Players sent by Team B -> Team A
        for raw_en, pid, disp_name, pos in pb_res:
            idx += 1
            results.append({
                "record_id": f"ev_{ev['message_id']}_{idx}",
                "date": disp_dt,
                "sort_key": (sort_dt, 0, ev["message_id"] * 100 + idx),
                "league_abbr": ev.get("league_abbr") or "",
                "scope": "history",
                "subject": "pitching" if pos in PITCHER_POS else "batting",
                "tier": "common",
                "label": "트레이드",
                "player_id": pid,
                "player_name": disp_name,
                "player_name_en": raw_en,
                "is_retired": False,
                "team_name": tb_disp,
                "opponent_name": ta_disp,
                "dest_team_en": ta_en,
                "opponent_player_name": "",
                "value_text": f"MSG#{ev['message_id']}",
                "context": summary,
                "message_id": ev["message_id"],
            })
        if results:
            return results

    # Fallback if no players parsed — localize mentioned teams instead of raw English title
    mentioned_teams = _find_mentioned_teams(first_block + " " + title, known_teams)
    if ev.get("primary_player_id") and ev.get("player_name"):
        pname = _call_loc_p(loc_p, ev["player_name"], ev["primary_player_id"])
        if len(mentioned_teams) >= 2:
            ctx = f"{loc_t(mentioned_teams[0])} ↔ {loc_t(mentioned_teams[1])} 트레이드"
        else:
            ctx = f"{loc_t(ev.get('team_name'))} · {pname} 트레이드".strip(" ·")
        return [{
            "record_id": f"ev_{ev['message_id']}",
            "date": disp_dt,
            "sort_key": (sort_dt, 0, ev["message_id"]),
            "league_abbr": ev.get("league_abbr") or "",
            "scope": "history",
            "subject": "batting",
            "tier": "common",
            "label": "트레이드",
            "player_id": ev["primary_player_id"],
            "player_name": pname,
            "player_name_en": ev["player_name"],
            "is_retired": False,
            "team_name": loc_t(ev.get("team_name")),
            "opponent_name": loc_t(mentioned_teams[1]) if len(mentioned_teams) >= 2 else "",
            "opponent_player_name": "",
            "value_text": f"MSG#{ev['message_id']}",
            "context": ctx,
            "message_id": ev["message_id"],
        }]
    return []


def parse_signing_event(
    ev: Dict[str, Any],
    loc_p: Callable[[str], str],
    loc_t: Callable[[str], str],
    default_date: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Parses FA signings, contract extensions, and waiver claims/purchases into
    standard format: 'n년 총액 $x FA 계약' / 'n년 총액 $x 연장 계약' / '웨이버 클레임(구매)'.
    """
    title = (ev.get("title") or "").strip()
    body = (ev.get("body") or "").strip()
    if is_fluff_event(title, body, "signing"):
        return None
    if not ev.get("primary_player_id") or not ev.get("player_name"):
        return None

    disp_dt, sort_dt = infer_event_date(ev, default_date)
    text = title + " " + body[:500]
    pos = (ev.get("player_pos") or "").upper()
    subj = "pitching" if pos in PITCHER_POS else "batting"

    is_ext = bool(re.search(r"extension|re-signs|agrees to extend|contract extension|연장\s*계약|재계약|계약\s*연장|잔류합니다|(?:에|팀에)\s*잔류", text, re.IGNORECASE))
    is_purchase = bool(re.search(r"waiver claim|purchased|selected off waivers|claims|웨이버\s*클레임|웨이버\s*영입", text, re.IGNORECASE))

    if is_purchase:
        label = "구매 / 웨이버"
        t_disp = loc_t(ev.get("team_name"))
        p_disp = _call_loc_p(loc_p, ev["player_name"], ev["primary_player_id"])
        ctx = f"{t_disp} {p_disp} 웨이버 클레임(영입)".strip()
    else:
        label = "연장 계약" if is_ext else "FA 계약"
        m_yr = re.search(
            r"(?:over|for|to\s+a)\s+(\d+)(?:-|\s+)years?|\b(\d+)-year\s+(?:deal|contract|extension|offer|pact)\b|(\d+)\s*년",
            body,
            re.IGNORECASE,
        )
        m_amt = re.search(r"\$[\d,]+", body)
        yrs = (m_yr.group(1) or m_yr.group(2) or m_yr.group(3)) if m_yr else None
        amt = m_amt.group(0).rstrip(",") if m_amt else None
        is_aav = bool(m_amt and re.match(r"\s*연봉", body[m_amt.end():m_amt.end() + 8]))
        amt_prefix = "연봉" if is_aav else "총액"
        if yrs and amt:
            ctx = f"{yrs}년 {amt_prefix} {amt} {label}"
        elif amt:
            ctx = f"{amt_prefix} {amt} {label}"
        elif yrs:
            ctx = f"{yrs}년 {label}"
        else:
            t_disp = loc_t(ev.get("team_name"))
            ctx = f"{t_disp} {label}".strip()

    return {
        "record_id": f"ev_{ev['message_id']}",
        "date": disp_dt,
        "sort_key": (sort_dt, 0, ev["message_id"]),
        "league_abbr": ev.get("league_abbr") or "",
        "scope": "history",
        "subject": subj,
        "tier": "common",
        "label": label,
        "player_id": ev["primary_player_id"],
        "player_name": _call_loc_p(loc_p, ev["player_name"], ev["primary_player_id"]),
        "player_name_en": ev["player_name"],
        "is_retired": bool(ev.get("is_retired")),
        "team_name": loc_t(ev.get("team_name")),
        "opponent_name": "",
        "opponent_player_name": "",
        "value_text": f"MSG#{ev['message_id']}",
        "context": ctx,
        "message_id": ev["message_id"],
    }


def parse_injury_event(
    ev: Dict[str, Any],
    loc_p: Callable[[str], str],
    loc_t: Callable[[str], str],
    default_date: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Parses injury news to extract diagnosis/body part + expected recovery duration.
    """
    title = (ev.get("title") or "").strip()
    body = (ev.get("body") or "").strip()
    if is_fluff_event(title, body, "injury"):
        return None
    if not ev.get("primary_player_id") or not ev.get("player_name"):
        return None

    disp_dt, sort_dt = infer_event_date(ev, default_date)
    pos = (ev.get("player_pos") or "").upper()
    subj = "pitching" if pos in PITCHER_POS else "batting"

    # Try to extract injury name & duration from body (EN + KO + official OOTP 27 injury map)
    diag_ko_ref, off_field_ko = extract_and_localize_injury(body)
    m_diag = re.search(r"diagnosed with (?:a |an )?([^.,\n]{4,55})", body, re.IGNORECASE)
    if not m_diag:
        m_diag = re.search(r"suffered (?:a |an )?([^.,\n]{4,55})", body, re.IGNORECASE)
    if not m_diag:
        m_diag = re.search(r"당한\s+([가-힣A-Za-z0-9\s]{2,40}?)\s*(?:으로|로\s+남은|부상)", body)
    if not m_diag:
        m_diag = re.search(r"오후\s+([가-힣A-Za-z0-9\s]{2,40}?)\s+부상으로", body)
    m_dur = re.search(
        r"(?:miss|out|sidelined|shelved|recover)(?:\s+for)?(?:\s+about|\s+approximately|\s+at least|\s+up to)?\s+(\d+(?:-\d+)?\s+(?:days?|weeks?|months?))",
        body,
        re.IGNORECASE,
    )
    m_dur_ko = re.search(r"(\d+(?:-\d+)?\s*(?:일|주|개월))", body)
    is_season_ending = bool(
        re.search(r"season-ending|rest of the season|out for the season|남은\s*시즌|시즌\s*마감|시즌\s*아웃", title + " " + body, re.IGNORECASE)
    )
    is_dtd = bool(re.search(r"day-to-day|일일\s*관찰", title + " " + body, re.IGNORECASE))

    parts = []
    if diag_ko_ref:
        parts.append(diag_ko_ref)
    elif m_diag:
        raw_diag = re.sub(r"\s+", " ", m_diag.group(1)).strip()
        parts.append(localize_injury_phrase(raw_diag) or raw_diag)
    if off_field_ko:
        parts.append(re.sub(r"\s*발생한$", "", off_field_ko).strip())
    if is_season_ending:
        parts.append("시즌 아웃")
    elif m_dur:
        dur_ko = (
            m_dur.group(1)
            .replace("months", "개월").replace("month", "개월")
            .replace("weeks", "주").replace("week", "주")
            .replace("days", "일").replace("day", "일")
        )
        parts.append(f"{dur_ko} 진단")
    elif m_dur_ko:
        parts.append(f"{m_dur_ko.group(1).strip()} 이탈")
    elif is_dtd:
        parts.append("일일 관찰(DTD)")

    ctx = " · ".join(parts) if parts else title

    return {
        "record_id": f"ev_{ev['message_id']}",
        "date": disp_dt,
        "sort_key": (sort_dt, 0, ev["message_id"]),
        "league_abbr": ev.get("league_abbr") or "",
        "scope": "history",
        "subject": subj,
        "tier": "rare" if is_season_ending else "common",
        "label": "부상 (시즌아웃)" if is_season_ending else "부상",
        "player_id": ev["primary_player_id"],
        "player_name": _call_loc_p(loc_p, ev["player_name"], ev["primary_player_id"]),
        "player_name_en": ev["player_name"],
        "is_retired": bool(ev.get("is_retired")),
        "team_name": loc_t(ev.get("team_name")),
        "opponent_name": "",
        "opponent_player_name": "",
        "value_text": f"MSG#{ev['message_id']}",
        "context": ctx,
        "message_id": ev["message_id"],
    }


def _extract_award_display_name(title: str, body: str, default_name: str, is_positional: bool = False) -> str:
    """
    Extracts the actual in-game award display name from OOTP news text (EN/KO/custom),
    falling back to `default_name` when no clean award title can be isolated.
    """
    head = f"{title}\n{body[:380]}"
    # Well-known explicit Korean/English names first for clean UI labels
    known_patterns = [
        (r"골든\s*글러브", "골든 글러브"),
        (r"그레이트\s*글러브", "그레이트 글러브"),
        (r"골드\s*글러브|Gold\s+Glove", "골드 글러브"),
        (r"Glove\s+Wizard|글러브\s*위저드", "글러브 위저드"),
        (r"Great\s+Glove", "그레이트 글러브"),
        (r"플래티넘\s*스틱|Platinum\s+Stick", "플래티넘 스틱"),
        (r"실버\s*슬러거|Silver\s+Slugger", "실버 슬러거"),
        (r"사이영상|Cy\s+Young", "사이영상"),
        (r"올해의\s*구원\s*투수|Reliever\s+of\s+the\s+Year", "최고 구원투수상"),
        (r"최우수\s*선수|Most\s+Valuable\s+Player", "MVP"),
        (r"올해의\s*신인|신인왕|신인상|Rookie\s+of\s+the\s+Year|Newcomer\s+of\s+the\s+Year", "신인왕"),
        (r"Outstanding\s+Pitcher|Pitcher\s+of\s+the\s+Year|최고\s*투수상", "최고 투수상"),
    ]
    for pat, label in known_patterns:
        if re.search(pat, head, re.IGNORECASE):
            return label

    # Generic custom award name extraction (e.g. "2034년 아메리칸 리그 최동원상 수상자" or "2034 ... Custom Award")
    m_ko = re.search(
        r"(?:20\d{2}\s*년\s+)?(?:아메리칸\s*리그|내셔널\s*리그|KBO\s*League|KBO|AL|NL)\s+([가-힣A-Za-z0-9\s'-]{2,28}?(?:어워드|상|트로피|Award|Trophy))",
        head,
    )
    if m_ko:
        cand = re.sub(r"\s+", " ", m_ko.group(1)).strip()
        cand = re.sub(r"(?:\s*어워드|\s*트로피|\s*Award|\s*Trophy)$", "", cand, flags=re.IGNORECASE).strip()
        if 2 <= len(cand) <= 24 and not re.search(r"최고의\s*수비팀|최고의\s*선수", cand):
            return cand

    return default_name


def parse_award_events(
    ev: Dict[str, Any],
    player_name_to_id: Dict[str, int],
    loc_p: Callable[[str], str],
    loc_t: Callable[[str], str],
    filter_team_name_en: Optional[str] = None,
    default_date: str = "",
) -> List[Dict[str, Any]]:
    title = (ev.get("title") or "").strip()
    body = (ev.get("body") or "").strip()
    if is_fluff_event(title, body):
        return []
    if "fan voting final results" in title.lower() or "팬 투표 최종 결과" in title:
        return []

    sub = _detect_subleague(title, body, ev.get("league_abbr") or "")
    sub_prefix = f"{sub} " if sub else ""
    disp_dt, sort_dt = infer_event_date(ev, default_date)

    # 1. Multi-winner Position Awards (keyword OR structural detection for custom award names)
    head_pos = title + " " + body[:350]
    is_glove = bool(
        re.search(
            r"Great Glove|Glove Wizard|Gold Glove|Golden Glove|Top Gloves|Best Gloves|Best Fielders|"
            r"그레이트\s*글러브|골드\s*글러브|골든\s*글러브|글러브\s*위저드|최고\s*수비수|수비상",
            head_pos,
            re.IGNORECASE,
        )
    )
    is_stick = bool(
        re.search(
            r"Platinum Stick|Silver Slugger|플래티넘\s*스틱|실버\s*슬러거",
            head_pos,
            re.IGNORECASE,
        )
    )
    pos_matches = list(
        re.finditer(
            r"<([^:>]+):value_bold#\d+>\s*\n\s*([^\n(]+?)\s*\(([^)]+)\)(?:\s*\n([^\n<]+))?",
            body,
        )
    )
    is_structural_pos = (
        len(pos_matches) >= 5
        and not re.search(r"All-Star|올스타", title, re.IGNORECASE)
    )

    if is_glove or is_stick or is_structural_pos:
        if not is_glove and not is_stick:
            # Structural disambiguation: Defense awards include Pitcher (P) and omit batting slash lines;
            # Offense awards include DH or batting slash lines (e.g. .310/.376/.505 ... WAR).
            parsed_pos_set = {
                POS_NAME_TO_ABBR.get(m.group(1).strip().lower(), m.group(1).strip().upper())
                for m in pos_matches
            }
            has_bat_stats = any(
                m.group(4) and ("." in m.group(4) or "WAR" in m.group(4) or "HR" in m.group(4))
                for m in pos_matches
            )
            if "P" in parsed_pos_set or ("DH" not in parsed_pos_set and not has_bat_stats):
                is_glove = True
            else:
                is_stick = True

        award_ko = "그레이트 글러브" if is_glove else "플래티넘 스틱"
        award_slot = "pos_defense" if is_glove else "pos_offense"
        award_display_name = _extract_award_display_name(title, body, award_ko, is_positional=True)
        tier = "rare"
        results: List[Dict[str, Any]] = []
        idx = 0
        for m in pos_matches:
            pos_raw = m.group(1).strip().lower()
            pos_abbr = POS_NAME_TO_ABBR.get(pos_raw, m.group(1).strip())
            pname_en = m.group(2).strip()
            tname_en = m.group(3).strip()
            stat_line = (m.group(4) or "").strip()

            if filter_team_name_en and tname_en.lower() != filter_team_name_en.lower():
                continue

            idx += 1
            pid = player_name_to_id.get(pname_en.lower())
            subj = "pitching" if pos_abbr == "P" else "batting"
            label = f"{sub_prefix}{award_ko} ({pos_abbr}) 수상"
            disp_label = f"{sub_prefix}{award_display_name} ({pos_abbr}) 수상"
            ctx = f"{disp_label} · {stat_line}" if (stat_line and ("." in stat_line or "WAR" in stat_line)) else disp_label

            results.append({
                "record_id": f"ev_{ev['message_id']}_{idx}",
                "date": disp_dt,
                "sort_key": (sort_dt, 0, ev["message_id"] * 100 + idx),
                "league_abbr": ev.get("league_abbr") or "",
                "scope": "history",
                "subject": subj,
                "tier": tier,
                "label": label,
                "award_slot": award_slot,
                "award_display_name": award_display_name,
                "subleague": sub,
                "player_id": pid,
                "player_name": _call_loc_p(loc_p, pname_en, pid),
                "player_name_en": pname_en,
                "is_retired": False,
                "team_name": loc_t(tname_en),
                "opponent_name": "",
                "opponent_player_name": "",
                "value_text": pos_abbr,
                "context": ctx,
                "message_id": ev["message_id"],
            })
        if results or filter_team_name_en:
            return results

    # 2. Single-winner Major Awards
    award_name = None
    award_slot = ""
    award_tier = "epic"
    award_subj = None
    text_head = title + " " + body[:500]
    has_vote_table = "Total Points:value_bold#" in body

    # Triple Crown articles often mention "NL Cy Young favorite" / "MVP candidate" in passing — skip them here
    if not has_vote_table and re.search(r"Triple\s+Crown|트리플\s*크라운", title, re.IGNORECASE):
        return []

    # Hall of Fame preview / voting results table articles are NOT individual induction milestones
    if re.search(
        r"(?:명예의\s*전당\s*투표\s*결과|명예의\s*전당에\s*입성할까\??|"
        r"Hall\s+of\s+Fame\s+(?:Voting\s+Results|Selection\s+Announcement|Inductees\s+to\s+be\s+Announced)|"
        r"Will\s+.+?\s+Be\s+Elected\s+to\s+the\s+.+?\s+Hall\s+of\s+Fame)",
        title,
        re.IGNORECASE,
    ):
        return []

    if re.search(r"all-star|올스타", text_head, re.IGNORECASE) and re.search(r"Most Valuable Player|\bMVP\b|최우수\s*선수", text_head, re.IGNORECASE):
        award_name = "올스타전 MVP"
        award_slot = "allstar_mvp"
        award_tier = "epic"
    elif re.search(r"Batter of the Month|(?:April|May|June|July|August|September)'s\s+(?:#1|Best|Top|Premier)\s+(?:Hitter|Batter)|이달의\s*타자", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}이달의 타자"
        award_tier = "rare"
        award_subj = "batting"
    elif re.search(r"Pitcher of the Month|(?:April|May|June|July|August|September)'s\s+(?:#1|Best|Top|Premier)\s+(?:Pitcher|Starter|Hurler)|이달의\s*투수", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}이달의 투수"
        award_tier = "rare"
        award_subj = "pitching"
    elif re.search(r"Rookie of the Month|(?:April|May|June|July|August|September)'s\s+(?:#1|Best|Top|Premier)\s+(?:AL\s+|NL\s+|KBO\s+)?(?:Rookie|Newcomer)|이달의\s*신인", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}이달의 신인"
        award_tier = "rare"
    elif re.search(r"Player of the Week|Week's\s+(?:#1|Best|Top|Star)\s+Player|Weekly Award|이주의\s*선수", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}이주의 선수"
        award_tier = "common"
    elif re.search(r"Most Valuable Player|\bMVP\b|최우수\s*선수", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}MVP 수상"
        award_slot = "mvp"
        award_tier = "legendary"
    elif re.search(r"Cy Young|사이영상", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}사이영상 수상"
        award_slot = "pitcher"
        award_tier = "legendary"
        award_subj = "pitching"
    elif re.search(r"Rookie of the Year|Newcomer of the Year|신인왕|신인상|올해의\s*신인", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}신인왕 수상"
        award_slot = "rookie"
        award_tier = "epic"
    elif re.search(r"Reliever of the Year|최고\s*구원\s*투수|올해의\s*구원\s*투수", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}최고 구원투수상 수상"
        award_slot = "reliever"
        award_tier = "epic"
        award_subj = "pitching"
    elif re.search(r"Pitcher of the Year|Outstanding Pitcher|최고\s*투수상|최고의\s*투수", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}최고 투수상 수상"
        award_slot = "pitcher"
        award_tier = "epic"
        award_subj = "pitching"
    elif not has_vote_table and re.search(r"Hall of Fame|명예의\s*전당", title, re.IGNORECASE):
        hof_text = title + " " + body[:500]
        hof_lg = ""
        if re.search(r"Major\s+League\s+Baseball\s+Hall\s+of\s+Fame|\bMLB\s*(?:Hall\s+of\s+Fame|명예의\s*전당)|메이저리그\s*명예의\s*전당", hof_text, re.IGNORECASE):
            hof_lg = "MLB"
        elif re.search(r"KBO(?:\s+League)?\s*(?:Hall\s+of\s+Fame|명예의\s*전당)", hof_text, re.IGNORECASE):
            hof_lg = "KBO"
        elif ev.get("league_abbr"):
            hof_lg = str(ev.get("league_abbr")).upper()
        award_name = f"{hof_lg} 명예의 전당 헌액".strip()
        award_slot = "hof"
        award_tier = "legendary"
    elif has_vote_table:
        # Structural fallback for ANY custom-named season-end major award (e.g. "최동원상", custom MVP/Reliever/ROY)
        if re.search(r"구원\s*출전|불펜\s*에이스|세이브|마무리|relief\s+appearances|\bsaves?\b|bullpen|closer", body[:700], re.IGNORECASE):
            award_name = f"{sub_prefix}최고 구원투수상 수상"
            award_slot = "reliever"
            award_tier = "epic"
            award_subj = "pitching"
        elif re.search(r"신인|rookie|newcomer", text_head, re.IGNORECASE):
            award_name = f"{sub_prefix}신인왕 수상"
            award_slot = "rookie"
            award_tier = "epic"
        elif re.search(r"평균자책점|이닝|탈삼진|선발\s*등판|선발로\s*(?:등판|나서)|선발\s*투수|피안타율|\bERA\b|innings\s+pitched|strikeouts|starting\s+pitcher|\bstarts\b", body[:700], re.IGNORECASE):
            award_name = f"{sub_prefix}사이영상 수상" if sub in ("AL", "NL") else f"{sub_prefix}최고 투수상 수상"
            award_slot = "pitcher"
            award_tier = "legendary"
            award_subj = "pitching"
        else:
            award_name = f"{sub_prefix}MVP 수상"
            award_slot = "mvp"
            award_tier = "legendary"
    else:
        award_name = f"{sub_prefix}수상"
        award_tier = "rare"

    award_display_name = _extract_award_display_name(
        title,
        body,
        award_name.replace(sub_prefix, "").replace(" 수상", "").strip(),
    )

    winner_en = ev.get("player_name") or ""
    winner_team_en = ev.get("team_name") or ""
    vote_ctx = ""

    m_vtable = re.search(
        r"Total Points:value_bold#\d+>\s*\n\s*(.+?)\s+-\s+(.+?)\s+-\s+(\d+)\s+-\s+(\d+)",
        body,
    )
    if m_vtable:
        winner_en = m_vtable.group(1).strip()
        winner_team_en = m_vtable.group(2).strip()
        fp_votes = m_vtable.group(3).strip()
        total_pts = m_vtable.group(4).strip()
        short_aw = award_name.replace(" 수상", "")
        if "unanimous" in body.lower() or "만장일치" in body:
            vote_ctx = f"만장일치(1위표 {fp_votes}표 · {total_pts}포인트)로 {short_aw} 투표 1위"
        else:
            vote_ctx = f"1위표 {fp_votes}표 · {total_pts}포인트로 {short_aw} 투표 1위"
    else:
        m_fp = re.search(r"received\s+(\d+)\s+first\s+place\s+votes(?:\s+out\s+of\s+a\s+possible\s+(\d+))?", body, re.IGNORECASE)
        m_fp_ko = re.search(r"받음\s*(\d+)\s*1위\s*투표(?:\s*가능한\s*한\s*(\d+))?", body)
        if m_fp or m_fp_ko:
            m_use = m_fp or m_fp_ko
            short_aw = award_name.replace(" 수상", "")
            if "unanimous" in body.lower() or "만장일치" in body:
                vote_ctx = f"만장일치({m_use.group(1)}표)로 {short_aw} 수상"
            elif m_use.group(2):
                vote_ctx = f"1위표 {m_use.group(1)}/{m_use.group(2)}표로 {short_aw} 투표 1위"
            else:
                vote_ctx = f"1위표 {m_use.group(1)}표로 {short_aw} 투표 1위"

    if not winner_en and award_slot == "hof":
        # Retired legends inducted into HOF may not be in active `players` table — extract from KO/EN title or body
        for pat in (
            r"^(.+?),\s*(?:MLB\s+|KBO\s+|HH\s+)?명예의\s*전당에\s*(?:입성|헌액|가입)",
            r"명예의\s*전당\s*주인공이\s*된\s*(.+?)\s*$",
            r"명예의\s*전당\s*전설들이\s*(.+?)\s*선수를\s*반기다",
        ):
            mh = re.search(pat, title)
            if mh:
                winner_en = mh.group(1).strip()
                break
        if not winner_en:
            mh = re.search(r"^(.+?)\s+(?:Joins|Enters)\s+(?:the\s+)?Hall\s+[Oo]f\s+Fame", title, re.IGNORECASE)
            if mh and not re.search(r"\bLegend\b|Baseman|Shortstop|Outfielder|Pitcher|Catcher", mh.group(1), re.IGNORECASE):
                winner_en = mh.group(1).strip()
        if not winner_en:
            for bpat in (
                r"([가-힣A-Za-z0-9.\- ]{2,25}?)\s*선수가\s*오늘.*명예의\s*전당",
                r"contacted\s+([A-Z][A-Za-z'.\-]+\s+[A-Z][A-Za-z'.\-]+(?:\s+(?:Jr\.|Sr\.|II|III))?)\s+and\s+gave",
                r"beckoned\s+for\s+([A-Z][A-Za-z'.\-]+\s+[A-Z][A-Za-z'.\-]+(?:\s+(?:Jr\.|Sr\.|II|III))?),",
                r"latest\s+legend,\s+([A-Z][A-Za-z'.\-]+\s+[A-Z][A-Za-z'.\-]+(?:\s+(?:Jr\.|Sr\.|II|III))?),",
                r"^([A-Z][A-Za-z'.\-]+\s+[A-Z][A-Za-z'.\-]+(?:\s+(?:Jr\.|Sr\.|II|III))?)(?:,\s+the\s+[^,]+,)?\s+(?:was\s+inducted|played\s+baseball)",
            ):
                mb = re.search(bpat, body[:450])
                if mb:
                    winner_en = mb.group(1).strip()
                    break

    if not winner_en:
        return []

    pid = ev.get("primary_player_id") or player_name_to_id.get(winner_en.lower())
    if not award_subj:
        pos = (ev.get("player_pos") or "").upper()
        if pos:
            award_subj = "pitching" if pos in PITCHER_POS else "batting"
        elif award_slot == "hof" and re.search(r"구원\s*투수|선발\s*투수|평균자책점|탈삼진|세이브|pitching\s+star|starting\s+pitcher|shutout|\bERA\b", body[:600], re.IGNORECASE):
            award_subj = "pitching"
        else:
            award_subj = "batting"

    if not vote_ctx:
        # Build clean Korean summary for weekly/monthly/other awards instead of leaking raw English title
        w_disp = _call_loc_p(loc_p, winner_en, pid)
        t_disp = loc_t(winner_team_en)
        if award_slot == "hof":
            m_pct = re.search(r"(\d+(?:\.\d+)?)%\s*(?:의\s*득표율|of\s+(?:the\s+)?(?:ballots|votes))", body[:700], re.IGNORECASE)
            if m_pct:
                vote_ctx = f"{award_name} (득표율 {m_pct.group(1)}%)"
            else:
                vote_ctx = f"{w_disp}, {award_name}"
        else:
            m_bat = re.search(r"hit\s+(\.\d{3})[^.\n]*?(\d+)\s+home runs?[^.\n]*?(\d+)\s+RBI", body, re.IGNORECASE)
            m_pit = re.search(r"(\d+-\d+)[^.\n]*?(\d+\.\d{2})\s+ERA", body, re.IGNORECASE)
            if m_bat:
                vote_ctx = f"{t_disp} {w_disp} · 주간/월간 타율 {m_bat.group(1)}, {m_bat.group(2)}홈런 {m_bat.group(3)}타점".strip()
            elif m_pit:
                vote_ctx = f"{t_disp} {w_disp} · {m_pit.group(1)}, ERA {m_pit.group(2)}".strip()
            else:
                vote_ctx = f"{t_disp} {w_disp}, {award_name} 선정".strip()

    return [{
        "record_id": f"ev_{ev['message_id']}",
        "date": disp_dt,
        "sort_key": (sort_dt, 0, ev["message_id"]),
        "league_abbr": ev.get("league_abbr") or "",
        "scope": "history",
        "subject": award_subj,
        "tier": award_tier,
        "label": award_name,
        "award_slot": award_slot,
        "award_display_name": award_display_name,
        "subleague": sub,
        "player_id": pid,
        "player_name": _call_loc_p(loc_p, winner_en, pid),
        "player_name_en": winner_en,
        "is_retired": bool(ev.get("is_retired")) or award_slot == "hof",
        "team_name": loc_t(winner_team_en),
        "opponent_name": "",
        "opponent_player_name": "",
        "value_text": f"MSG#{ev['message_id']}",
        "context": vote_ctx,
        "message_id": ev["message_id"],
    }]


def parse_championship_event(
    ev: Dict[str, Any],
    known_teams: Dict[str, str],
    loc_p: Callable[[str], str],
    loc_t: Callable[[str], str],
    default_date: str = "",
) -> Optional[Dict[str, Any]]:
    title = (ev.get("title") or "").strip()
    body = (ev.get("body") or "").strip()
    if is_fluff_event(title, body, "championship"):
        return None
    if re.search(r"Agreement Reached|Signs with|Signed|pocket \$", title + " " + body[:300], re.IGNORECASE):
        return None

    if re.search(
        r"Out of Playoff(?:s| Race)|Eliminated from Playoff|Won't Get Playoff Berth|Won't Make Playoffs|"
        r"Season Won't Continue in Playoffs|Playoff Hopes Officially Zero|Playoffs Won't Happen|"
        r"Playoffs\?\s*No Chance|No Playoff Berth Coming|Come up Short of Playoffs|Postseason Bid Ends for|"
        r"eliminated from (?:playoff|postseason) contention|eliminated from the race|will miss the postseason|"
        r"Playoffs begin|Regular Season ends|Spring Training Begins",
        title + " " + body[:350],
        re.IGNORECASE,
    ):
        return None

    text = title + " " + body[:700]
    league_abbr = (ev.get("league_abbr") or "").upper()
    is_non_final_en = bool(
        re.search(
            r"\b(Wild Card|Wildcard|Division Series|League Championship Series|Playoff Spot|Playoff Berth|"
            r"Playoff Ticket|Punch(?:es)? Playoff Ticket|Playoff Appearance|Postseason Appearance|Playoff Clinch|Off to the Playoffs|"
            r"Clinches|Clinch|Secures Top Spot|Advances? to|Heading to|Move(?:s)? on to|"
            r"Sits? Atop|Division Crown|Division Title|(?:East|West|Central|North|South)\s+Division|"
            r"ALDS|NLDS|ALCS|NLCS)\b",
            title,
            re.IGNORECASE,
        )
    )
    is_non_final_ko = bool(
        re.search(
            r"디비전|플레이오프\s*진출|포스트시즌\s*진출|지구\s*우승|와일드카드|챔피언십\s*시리즈|월드\s*시리즈\s*진출|한국\s*시리즈\s*진출|진출합니다",
            title,
        )
        or re.search(r"지구\s*우승을\s*확정|플레이오프에서\s*한\s*자리를\s*차지|지구\s*우승을\s*달성", body[:450])
    )
    is_ko_final_body = bool(
        re.search(
            r"(?:사상|역사상)\s*\d+번째(?:번째)?\s*(?:리그\s*챔피언십\s*)?(?:정상|우승)|리그\s*챔피언에\s*올랐|우승을\s*차지한\s*후|챔피언으로\s*역사에",
            body[:500],
        )
    )
    if (
        not is_non_final_en
        and re.search(
            r"Win(?:s)?\s+World Series|World Series\s+(?:Crown|Champs|Champions)|"
            r"won\s+the\s+(?:\d{4}\s+)?World Series|meant\s+the\s+.{0,40}World Series\s+trophy|"
            r"(?:earned|claimed|captured|won)\s+(?:their\s+\d+(?:st|nd|rd|th)\s+)?World Series\s+(?:title|crown|championship|trophy)|"
            r"became\s+the\s+Major League Baseball\s+champion|"
            r"capture\s+the.{0,30}World Series|winning\s+their\s+\d+(?:st|nd|rd|th)\s+championship",
            text,
            re.IGNORECASE,
        )
    ) or (
        not is_non_final_ko
        and not is_non_final_en
        and (
            re.search(r"월드\s*시리즈.*(?:우승|제패|챔피언|제압|정상|왕좌|전승|스윕)", title)
            or re.search(r"월드\s*시리즈\s*(?:트로피|우승을\s*(?:달성|확정|차지)|정상에\s*올랐|왕좌에\s*올랐)", body[:450])
            or (is_ko_final_body and (league_abbr == "MLB" or ("월드" in text and "한국" not in text)))
        )
    ):
        label = "월드시리즈 우승"
        tier = "legendary"
    elif (
        not is_non_final_en
        and re.search(
            r"Win(?:s)?\s+Korean Series|Korean Series\s+(?:Crown|Champs|Champions)|"
            r"won\s+the\s+(?:\d{4}\s+)?Korean Series|meant\s+the\s+.{0,40}Korean Series\s+trophy|"
            r"(?:earned|claimed|captured|won)\s+(?:their\s+\d+(?:st|nd|rd|th)\s+)?Korean Series\s+(?:title|crown|championship|trophy)|"
            r"became\s+the\s+KBO League\s+champion|"
            r"capture\s+the.{0,30}Korean Series",
            text,
            re.IGNORECASE,
        )
    ) or (
        not is_non_final_ko
        and not is_non_final_en
        and (
            re.search(r"한국\s*시리즈.*(?:우승|제패|챔피언|제압|정상|왕좌|전승|스윕)", title)
            or re.search(r"한국\s*시리즈\s*(?:트로피|우승을\s*(?:달성|확정|차지)|정상에\s*올랐|왕좌에\s*올랐)", body[:450])
            or (is_ko_final_body and (league_abbr == "KBO" or "KBO" in body[:500] or "한국시리즈" in body[:500] or "한국 시리즈" in body[:500]))
        )
    ):
        label = "한국시리즈 우승"
        tier = "legendary"
    elif re.search(r"(?:Move on to|Advances? to|Heading to)\s+League Championship Series|Division Series|ALDS|NLDS|디비전\s*시리즈", text, re.IGNORECASE):
        label = "디비전 시리즈 우승"
        tier = "rare"
    elif re.search(r"League Championship Series|ALCS|NLCS|Move on to World Series|Advances? to World Series|챔피언십\s*시리즈|월드\s*시리즈(?:에|\([으ㅇ]\)로|로)\s*진출", text, re.IGNORECASE):
        label = "리그 챔피언십 시리즈 우승"
        tier = "epic"
    elif re.search(r"Playoff|Pennant|Clinch|플레이오프|페넌트|시리즈\s*우승|디비전\s*우승|지구\s*우승", text, re.IGNORECASE):
        label = "플레이오프 시리즈 우승"
        tier = "epic"
    else:
        return None

    win_team_en = ev.get("team_name") or ""
    # In Korean WS/KS messages like "휴스턴 애스트로스 팀을 상대로 9-2 승리를 거두면서 뉴욕 메츠 팀이 사상 3번째 정상에 올랐습니다",
    # the loser appears first so primary_team_id may point to the loser; extract the actual winner team if present.
    m_ko_win = re.search(r"거두면서\s+([^\n]+?)\s+팀이\s+사상", body[:350])
    if m_ko_win:
        cand_team = m_ko_win.group(1).strip()
        if cand_team:
            win_team_en = cand_team
    win_team_disp = loc_t(win_team_en) or "-"
    score_m = (
        re.search(
            r"(?:taking\s+the\s+series|took\s+the\s+series|wrap\s+up\s+the\s+series|capture\s+the\s+series|concluding\s+the\s+series\s+at|series\s+(?:score\s+)?(?:at\s+)?|capture\s+it|won\s+it\s+in\s+a)\s+([34]-[0-3])(?!\d)",
            body,
            re.IGNORECASE,
        )
        or re.search(r"(?<!\d)([34]-[0-3])\s+series\s+win", body, re.IGNORECASE)
        or re.search(r"(?<!\d)([34]-[0-3])(?!\d)", body)
    )
    is_sweep = bool(re.search(r"\bsweep\b|전승으로", text, re.IGNORECASE))

    mvp_name = ""
    m_mvp1 = re.search(
        r"Hauling in the MVP trophy was [A-Za-z .']+?\b(?:pitcher|catcher|baseman|shortstop|fielder|hitter|outfielder|infielder|reliever|starter|closer)\s+([A-Z][A-Za-z'-]+(?:\s+[A-Z][A-Za-z'-]+)+)",
        body,
    )
    if m_mvp1:
        mvp_name = m_mvp1.group(1).strip()
    else:
        m_mvp2 = re.search(
            r"([A-Z][A-Za-z'.-]+\s+[A-Z][A-Za-z'.-]+)(?:,\s+who)?\s+(?:was named|won)\s+(?:the\s+)?(?:series\s+)?MVP(?:\s+of\s+the\s+series)?",
            body,
            re.IGNORECASE,
        )
        if m_mvp2 and m_mvp2.group(1).lower() not in known_teams:
            mvp_name = m_mvp2.group(1).strip()
        else:
            m_mvp_ko = re.search(
                r"(?:포수|투수|1루수|2루수|3루수|유격수|좌익수|중견수|우익수|외야수|내야수|지명\s*타자),?\s+([가-힣A-Za-z .'-]{2,30}?)\s+선수(?:가\s+시리즈\s+MVP|의\s+소감|였습니다)",
                body,
            )
            if m_mvp_ko and "MVP" in body:
                mvp_name = m_mvp_ko.group(1).strip()

    ctx_parts = [label]
    if score_m:
        ctx_parts.append(f"시리즈 {score_m.group(1)}")
    elif is_sweep:
        ctx_parts.append("시리즈 스윕")
    if mvp_name:
        ctx_parts.append(f"시리즈 MVP: {loc_p(mvp_name)}")

    disp_dt, sort_dt = infer_event_date(ev, default_date)
    return {
        "record_id": f"ev_{ev['message_id']}",
        "date": disp_dt,
        "sort_key": (sort_dt, 0, ev["message_id"]),
        "league_abbr": ev.get("league_abbr") or "",
        "scope": "history",
        "subject": "team",
        "tier": tier,
        "label": label,
        "player_id": None,
        "player_name": win_team_disp,
        "player_name_en": ev.get("team_name") or "",
        "is_retired": False,
        "team_name": win_team_disp,
        "opponent_name": "",
        "opponent_player_name": "",
        "value_text": f"MSG#{ev['message_id']}",
        "context": " · ".join(ctx_parts),
        "message_id": ev["message_id"],
    }


ALLSTAR_POS_MAP = {
    "catcher": "C",
    "first base": "1B",
    "second base": "2B",
    "third base": "3B",
    "shortstop": "SS",
    "left field": "LF",
    "center field": "CF",
    "right field": "RF",
    "designated hitter": "DH",
    "starting pitcher": "SP",
    "relief pitcher": "RP",
    "reliever": "RP",
    "closer": "RP",
    "포수": "C",
    "1루수": "1B",
    "2루수": "2B",
    "3루수": "3B",
    "유격수": "SS",
    "좌익수": "LF",
    "중견수": "CF",
    "우익수": "RF",
    "지명타자": "DH",
    "지명 타자": "DH",
    "선발 투수": "SP",
    "선발투수": "SP",
    "구원 투수": "RP",
    "구원투수": "RP",
    "마무리 투수": "RP",
}


def parse_all_star_event(
    ev: Dict[str, Any],
    player_name_to_id: Dict[str, int],
    loc_p: Callable[[str], str],
    loc_t: Callable[[str], str],
) -> Optional[Dict[str, Any]]:
    """Parses All-Star Game result/MVP or All-Star Fan Voting Final Results for Almanac (EN + KO)."""
    title = (ev.get("title") or "").strip()
    body = (ev.get("body") or "").strip()
    tl = title.lower()
    bl = body.lower()

    has_allstar = (
        "all-star" in tl
        or "all-star" in bl[:600]
        or "올스타" in title
        or "올스타" in body[:600]
    )
    if not has_allstar:
        return None
    if (
        "hall of fame" in tl
        or "명예의 전당" in title
        or "prospects game" in tl
        or "voting begins" in tl
        or "voting update" in tl
        or "유망주" in title
        or "투표가 시작" in title
        or "팬 투표 업데이트" in title
        or "팬 투표 중간" in title
        or "로스터가 발표" in title
    ):
        return None

    # 1. All-Star Fan Voting Final Results -> extract starters (#1 per pos, top 3 SP/RP)
    if "fan voting final results" in tl or "팬 투표 최종 결과" in title:
        sub = _detect_subleague(title, body, ev.get("league_abbr") or "")
        starters: List[Dict[str, Any]] = []
        sections = re.split(r"<([^:>]+):value_bold#\d+>", body)
        # sections: [intro, pos1, block1, pos2, block2, ...]
        for i in range(1, len(sections) - 1, 2):
            pos_raw = sections[i].strip().lower()
            pos_abbr = ALLSTAR_POS_MAP.get(pos_raw, sections[i].strip())
            block = sections[i + 1]
            take_n = 3 if pos_abbr in ("SP", "RP") else 1
            count = 0
            for line in block.splitlines():
                m = re.match(r"^\s*(\d+)\.\s+([^,\n]+),\s+([^:\n]+):\s*([\d,]+)", line.strip())
                if not m:
                    continue
                pname_en = m.group(2).strip()
                tname_en = m.group(3).strip()
                votes = m.group(4).strip()
                as_pid = player_name_to_id.get(pname_en.lower())
                starters.append({
                    "pos": pos_abbr,
                    "player_id": as_pid,
                    "player_name": _call_loc_p(loc_p, pname_en, as_pid),
                    "team_name": loc_t(tname_en),
                    "votes": votes,
                })
                count += 1
                if count >= take_n:
                    break
        if not starters:
            return None
        return {
            "kind": "roster",
            "subleague": sub or (ev.get("league_abbr") or ""),
            "date": ev.get("event_date") or "",
            "starters": starters,
        }

    # 2. All-Star Game Result / MVP
    head_txt = title + " " + body[:700]
    is_as_game = (
        (
            "all-star" in tl
            or "midseason classic" in tl
            or "all-star game" in bl[:600]
            or "all-star showcase" in bl[:600]
            or "midseason classic" in bl[:600]
            or "all-stars" in bl[:600]
        )
        and (
            bool(
                re.search(
                    r"\b(defeats?|defeated|bested|tops|beats|reigned|edges|downs?|downed|blanks|shuts\s+out|triumph|mvp|stars\s+shine)\b|"
                    r"(?:leads|helps?\s+propel)\s+.{1,60}\s+to\s+(?:win|victory)|"
                    r"came\s+out\s+(?:on\s+top\s+)?over|"
                    r"(?:win|victory)\s+over|"
                    r"by\s+a\s+score\s+of\s+\d{1,2}-\d{1,2}|"
                    r"all-star\s+showcase|annual\s+all-star\s+game",
                    head_txt,
                    re.IGNORECASE,
                )
            )
        )
    ) or (
        ("올스타" in title or "올스타전" in body[:500] or "올스타 팀" in body[:500])
        and (
            "빛나는 스타" in title
            or "스타 선수들이" in title
            or "승리를 이끌" in title
            or "압도하다" in title
            or "MVP" in title
            or "올스타 팀을 꺾" in body[:500]
            or "올스타 팀에 패" in body[:500]
            or ("올스타전" in body[:500] and ("MVP" in body[:500] or "최우수" in body[:500] or "꺾" in body[:500] or "승리" in body[:500]))
        )
    )
    if is_as_game:
        score_m = re.search(r"(?<!\d)(\d{1,2}-\d{1,2})(?!\d)", head_txt)
        score_txt = score_m.group(1) if score_m else ""
        winner_sub = ""
        if re.search(
            r"American League(?:'s)?\s+(?:All-Stars\s+)?(?:defeats?|defeated|bested|tops|beats|reigned|edges|downs?|downed|blanks|shuts\s+out|came\s+out\s+(?:on\s+top\s+)?over|victory\s+over|\d+-\d+\s+win|Stars\s+Shine)|"
            r"(?:leads|led|helping|helps?\s+propel)\s+(?:the\s+)?American League(?:\s+All-Stars)?\s+to\s+(?:win|victory)|"
            r"(?:win|victory)\s+over\s+(?:the\s+)?National League|"
            r"National League\s+(?:All-Stars\s+)?fell\s+to\s+(?:the\s+)?American League|"
            r"아메리칸\s*리그\s*올스타\s*팀이\s*[^\n]*?내셔널\s*리그\s*올스타\s*팀을\s*(?:꺾|제압|누르|이겼)|"
            r"내셔널\s*리그\s*올스타\s*팀이\s*[^\n]*?아메리칸\s*리그\s*올스타\s*팀에\s*패|"
            r"아메리칸\s*리그\s*올스타의\s*빛나는",
            head_txt,
            re.IGNORECASE,
        ):
            winner_sub = "AL 승리"
        elif re.search(
            r"National League(?:'s)?\s+(?:All-Stars\s+)?(?:defeats?|defeated|bested|tops|beats|reigned|edges|downs?|downed|blanks|shuts\s+out|came\s+out\s+(?:on\s+top\s+)?over|victory\s+over|\d+-\d+\s+win|Stars\s+Shine)|"
            r"(?:leads|led|helping|helps?\s+propel)\s+(?:the\s+)?National League(?:\s+All-Stars)?\s+to\s+(?:win|victory)|"
            r"(?:win|victory)\s+over\s+(?:the\s+)?American League|"
            r"American League\s+(?:All-Stars\s+)?fell\s+to\s+(?:the\s+)?National League|"
            r"내셔널\s*리그\s*올스타\s*팀이\s*[^\n]*?아메리칸\s*리그\s*올스타\s*팀을\s*(?:꺾|제압|누르|이겼)|"
            r"아메리칸\s*리그\s*올스타\s*팀이\s*[^\n]*?내셔널\s*리그\s*올스타\s*팀에\s*패|"
            r"내셔널\s*리그\s*올스타의\s*빛나는",
            head_txt,
            re.IGNORECASE,
        ):
            winner_sub = "NL 승리"
        elif re.search(r"National League Loss to American League", title, re.IGNORECASE):
            winner_sub = "AL 승리"
        elif re.search(r"American League Loss to National League", title, re.IGNORECASE):
            winner_sub = "NL 승리"

        mvp_en = ev.get("player_name") or ""
        if not mvp_en:
            m_mvp_star = re.search(
                r"(?:Chief among the stars was|Helping the (?:American|National) League(?: All-Stars)? to victory was)\s+"
                r"([A-Z][A-Za-z'.-]+\s+[A-Z][A-Za-z'.-]+(?:\s+(?:Jr\.|Sr\.|II|III))?)",
                body,
            )
            if m_mvp_star:
                mvp_en = m_mvp_star.group(1).strip()
        if not mvp_en:
            m_mvp = re.search(
                r"^([A-Z][A-Za-z'.-]+\s+[A-Z][A-Za-z'.-]+(?:\s+(?:Jr\.|Sr\.|II|III))?)\s+(?:shined|Wins MVP|was named|led|cemented|delivered|powered|starred)",
                body,
            )
            if m_mvp:
                mvp_en = m_mvp.group(1).strip()
        if not mvp_en:
            m_mvp2 = re.search(r"([A-Z][A-Za-z'.-]+\s+[A-Z][A-Za-z'.-]+)\s+(?:was named|named|won)\s+(?:the\s+)?(?:all-star\s+)?MVP", body, re.IGNORECASE)
            if m_mvp2:
                mvp_en = m_mvp2.group(1).strip()
        if not mvp_en:
            m_mvp_ko = re.search(r"([가-힣A-Za-z'.-]+(?:\s+[가-힣A-Za-z'.-]+){0,3})\s*선수는\s*[^\n]*(?:승리를\s*견인|MVP|최우수)", body)
            if m_mvp_ko:
                mvp_en = m_mvp_ko.group(1).strip()

        if not winner_sub and not score_txt:
            return None
        mvp_pid = ev.get("primary_player_id") or (player_name_to_id.get(mvp_en.lower()) if mvp_en else None)
        return {
            "kind": "game",
            "date": ev.get("event_date") or "",
            "winner": winner_sub or "올스타전",
            "score": score_txt,
            "mvp_player_id": mvp_pid,
            "mvp_name": _call_loc_p(loc_p, mvp_en, mvp_pid) if mvp_en else "",
            "mvp_team": loc_t(ev.get("team_name") or ""),
        }

    return None
