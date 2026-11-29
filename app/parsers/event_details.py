import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from .messages import extract_date_from_text

RE_FLUFF_TITLE = re.compile(
    r"(Visit White House|Hall of Fame Voting Begins|BNN Stats:|Winter Meetings (?:Begin|End)|"
    r"The Offseason Begins|Enters Free Agency Market|Tournament Round ends|"
    r"Power Rankings|Top 100 Prospects|Owner Goals|Scouting|Draft Pool|Preseason Predictions|"
    r"Talking Trade|Trade Rumor|Trade Talks|Seeking Trade|Discussing Trade|Shopping|Interested in|"
    r"Negotiations Ramping Up|in Negotiations with|Proposes Deal|Looking for a Deal|"
    r"All-Star Fan Voting Update|All-Star Game Voting Begins|"
    r"All-Star Game Rosters Have Been Announced|Midseason Classic)",
    re.IGNORECASE,
)

RE_MINOR_LEAGUE_BODY = re.compile(
    r"\b(Arizona Fall League|Florida State League|Pioneer League|Northwest League|"
    r"Midwest League|South Atlantic League|Carolina League|California League|"
    r"Texas League|Eastern League|Southern League|International League|Pacific Coast League)\b",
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
}

PITCHER_POS = {"RHP", "LHP", "SP", "RP", "CL", "P"}

RE_PLAYER_DESC = re.compile(
    r"\d+-year old(?:\s+minor league)?\s+(RHP|LHP|SP|RP|CL|C|1B|2B|3B|SS|LF|CF|RF|DH|OF|IF|UT)\s+([A-Z][A-Za-z'.-]+(?:\s+[A-Za-z'.-]+){1,3})"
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


def is_fluff_event(title: str, body: str) -> bool:
    if RE_FLUFF_TITLE.search(title or ""):
        return True
    if RE_MINOR_LEAGUE_BODY.search((title or "") + " " + (body or "")[:400]):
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
    if re.search(r"\bNational League\b|\bNL\b", txt):
        return "NL"
    if re.search(r"\bAmerican League\b|\bAL\b", txt):
        return "AL"
    if re.search(r"\bKBO\b", txt, re.IGNORECASE) or (league_abbr or "").upper() == "KBO":
        return "KBO"
    return league_abbr or ""


def _extract_assets_detailed(
    clause: str, loc_p: Callable[[str], str]
) -> Tuple[List[Tuple[str, str, str]], Optional[str]]:
    """
    Extracts [(raw_en_name, localized_name, pos_code), ...] and optional cash string.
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
    if is_fluff_event(title, body):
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

        side_a_names = [x[1] for x in pa] + ([ca] if ca else [])
        side_b_names = [x[1] for x in pb] + ([cb] if cb else [])
        a_txt = ", ".join(side_a_names) if side_a_names else "지명권/기타"
        b_txt = ", ".join(side_b_names) if side_b_names else "지명권/기타"
        summary = f"{ta_disp}({a_txt}) ↔ {tb_disp}({b_txt})"

        results: List[Dict[str, Any]] = []
        idx = 0
        # Players sent by Team A -> Team B
        for raw_en, disp_name, pos in pa:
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
                "player_id": player_name_to_id.get(raw_en.lower()),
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
        # Players sent by Team B -> Team A
        for raw_en, disp_name, pos in pb:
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
                "player_id": player_name_to_id.get(raw_en.lower()),
                "player_name": disp_name,
                "player_name_en": raw_en,
                "is_retired": False,
                "team_name": tb_disp,
                "opponent_name": ta_disp,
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
        pname = loc_p(ev["player_name"])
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
    if is_fluff_event(title, body):
        return None
    if not ev.get("primary_player_id") or not ev.get("player_name"):
        return None

    disp_dt, sort_dt = infer_event_date(ev, default_date)
    text = title + " " + body[:500]
    pos = (ev.get("player_pos") or "").upper()
    subj = "pitching" if pos in PITCHER_POS else "batting"

    is_ext = bool(re.search(r"extension|re-signs|agrees to extend|contract extension", text, re.IGNORECASE))
    is_purchase = bool(re.search(r"waiver claim|purchased|selected off waivers|claims", text, re.IGNORECASE))

    if is_purchase:
        label = "구매 / 웨이버"
        t_disp = loc_t(ev.get("team_name"))
        p_disp = loc_p(ev["player_name"])
        ctx = f"{t_disp} {p_disp} 웨이버 클레임(영입)".strip()
    else:
        label = "연장 계약" if is_ext else "FA 계약"
        m_yr = re.search(r"(?:over|for|to a)\s+(\d+)(?:-|\s+)years?", body, re.IGNORECASE)
        m_amt = re.search(r"\$[\d,]+", body)
        yrs = m_yr.group(1) if m_yr else None
        amt = m_amt.group(0).rstrip(",") if m_amt else None
        if yrs and amt:
            ctx = f"{yrs}년 총액 {amt} {label}"
        elif amt:
            ctx = f"총액 {amt} {label}"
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
        "player_name": loc_p(ev["player_name"]),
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
    if is_fluff_event(title, body):
        return None
    if not ev.get("primary_player_id") or not ev.get("player_name"):
        return None

    disp_dt, sort_dt = infer_event_date(ev, default_date)
    pos = (ev.get("player_pos") or "").upper()
    subj = "pitching" if pos in PITCHER_POS else "batting"

    # Try to extract injury name & duration from body
    m_diag = re.search(r"diagnosed with (?:a |an )?([^.,\n]{4,55})", body, re.IGNORECASE)
    if not m_diag:
        m_diag = re.search(r"suffered (?:a |an )?([^.,\n]{4,55})", body, re.IGNORECASE)
    m_dur = re.search(
        r"(?:miss|out|sidelined|shelved|recover)(?:\s+for)?(?:\s+about|\s+approximately|\s+at least|\s+up to)?\s+(\d+(?:-\d+)?\s+(?:days?|weeks?|months?))",
        body,
        re.IGNORECASE,
    )
    is_season_ending = bool(re.search(r"season-ending|rest of the season|out for the season", body, re.IGNORECASE))
    is_dtd = bool(re.search(r"day-to-day", body, re.IGNORECASE))

    parts = []
    if m_diag:
        parts.append(m_diag.group(1).strip())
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
        "player_name": loc_p(ev["player_name"]),
        "player_name_en": ev["player_name"],
        "is_retired": bool(ev.get("is_retired")),
        "team_name": loc_t(ev.get("team_name")),
        "opponent_name": "",
        "opponent_player_name": "",
        "value_text": f"MSG#{ev['message_id']}",
        "context": ctx,
        "message_id": ev["message_id"],
    }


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
    if "fan voting final results" in title.lower():
        return []

    sub = _detect_subleague(title, body, ev.get("league_abbr") or "")
    sub_prefix = f"{sub} " if sub else ""
    disp_dt, sort_dt = infer_event_date(ev, default_date)

    # 1. Multi-winner Position Awards
    is_glove = bool(re.search(r"Great Glove|Glove Wizard|Gold Glove", title + " " + body[:300], re.IGNORECASE))
    is_stick = bool(re.search(r"Platinum Stick|Silver Slugger", title + " " + body[:300], re.IGNORECASE))
    if is_glove or is_stick:
        award_ko = "그레이트 글러브" if is_glove else "플래티넘 스틱"
        tier = "rare"
        results: List[Dict[str, Any]] = []
        blocks = re.finditer(
            r"<([^:>]+):value_bold#\d+>\s*\n\s*([^\n(]+?)\s*\(([^)]+)\)(?:\s*\n([^\n<]+))?",
            body,
        )
        idx = 0
        for m in blocks:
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
            ctx = f"{label} · {stat_line}" if (stat_line and ("." in stat_line or "WAR" in stat_line)) else label

            results.append({
                "record_id": f"ev_{ev['message_id']}_{idx}",
                "date": disp_dt,
                "sort_key": (sort_dt, 0, ev["message_id"] * 100 + idx),
                "league_abbr": ev.get("league_abbr") or "",
                "scope": "history",
                "subject": subj,
                "tier": tier,
                "label": label,
                "player_id": pid,
                "player_name": loc_p(pname_en),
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
    award_tier = "epic"
    award_subj = None
    text_head = title + " " + body[:500]

    if re.search(r"all-star", text_head, re.IGNORECASE) and re.search(r"Most Valuable Player|\bMVP\b", text_head, re.IGNORECASE):
        award_name = "올스타전 MVP"
        award_tier = "epic"
    elif re.search(r"Batter of the Month|(?:April|May|June|July|August|September)'s\s+(?:#1|Best|Top|Premier)\s+(?:Hitter|Batter)", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}이달의 타자"
        award_tier = "rare"
        award_subj = "batting"
    elif re.search(r"Pitcher of the Month|(?:April|May|June|July|August|September)'s\s+(?:#1|Best|Top|Premier)\s+(?:Pitcher|Starter|Hurler)", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}이달의 투수"
        award_tier = "rare"
        award_subj = "pitching"
    elif re.search(r"Rookie of the Month|(?:April|May|June|July|August|September)'s\s+(?:#1|Best|Top|Premier)\s+(?:AL\s+|NL\s+|KBO\s+)?(?:Rookie|Newcomer)", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}이달의 신인"
        award_tier = "rare"
    elif re.search(r"Player of the Week|Week's\s+(?:#1|Best|Top|Star)\s+Player|Weekly Award", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}이주의 선수"
        award_tier = "common"
    elif re.search(r"Most Valuable Player|\bMVP\b", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}MVP 수상"
        award_tier = "legendary"
    elif re.search(r"Cy Young", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}사이영상 수상"
        award_tier = "legendary"
        award_subj = "pitching"
    elif re.search(r"Rookie of the Year|Newcomer of the Year", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}신인왕 수상"
        award_tier = "epic"
    elif re.search(r"Reliever of the Year", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}최고 구원투수상 수상"
        award_tier = "epic"
        award_subj = "pitching"
    elif re.search(r"Pitcher of the Year|Outstanding Pitcher", text_head, re.IGNORECASE):
        award_name = f"{sub_prefix}최고 투수상 수상"
        award_tier = "epic"
        award_subj = "pitching"
    elif re.search(r"Hall of Fame", text_head, re.IGNORECASE):
        award_name = "명예의 전당 헌액"
        award_tier = "legendary"
    else:
        award_name = f"{sub_prefix}수상"
        award_tier = "rare"

    winner_en = ev.get("player_name") or ""
    winner_team_en = ev.get("team_name") or ""
    vote_ctx = ""

    m_vtable = re.search(
        r"Total Points:value_bold#\d+>\s*\n\s*([^\n-]+?)\s*-\s*([^\n-]+?)\s*-\s*(\d+)\s*-\s*(\d+)",
        body,
    )
    if m_vtable:
        winner_en = m_vtable.group(1).strip()
        winner_team_en = m_vtable.group(2).strip()
        fp_votes = m_vtable.group(3).strip()
        total_pts = m_vtable.group(4).strip()
        short_aw = award_name.replace(" 수상", "")
        if "unanimous" in body.lower():
            vote_ctx = f"만장일치(1위표 {fp_votes}표 · {total_pts}포인트)로 {short_aw} 투표 1위"
        else:
            vote_ctx = f"1위표 {fp_votes}표 · {total_pts}포인트로 {short_aw} 투표 1위"
    else:
        m_fp = re.search(r"received\s+(\d+)\s+first\s+place\s+votes(?:\s+out\s+of\s+a\s+possible\s+(\d+))?", body, re.IGNORECASE)
        if m_fp:
            short_aw = award_name.replace(" 수상", "")
            if "unanimous" in body.lower():
                vote_ctx = f"만장일치({m_fp.group(1)}표)로 {short_aw} 수상"
            elif m_fp.group(2):
                vote_ctx = f"1위표 {m_fp.group(1)}/{m_fp.group(2)}표로 {short_aw} 투표 1위"
            else:
                vote_ctx = f"1위표 {m_fp.group(1)}표로 {short_aw} 투표 1위"

    if not winner_en:
        return []

    pid = ev.get("primary_player_id") or player_name_to_id.get(winner_en.lower())
    if not award_subj:
        pos = (ev.get("player_pos") or "").upper()
        award_subj = "pitching" if pos in PITCHER_POS else "batting"

    if not vote_ctx:
        # Build clean Korean summary for weekly/monthly/other awards instead of leaking raw English title
        w_disp = loc_p(winner_en)
        t_disp = loc_t(winner_team_en)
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
        "player_id": pid,
        "player_name": loc_p(winner_en),
        "player_name_en": winner_en,
        "is_retired": bool(ev.get("is_retired")),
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
    if is_fluff_event(title, body):
        return None
    if re.search(r"Agreement Reached|Signs with|Signed|pocket \$", title + " " + body[:300], re.IGNORECASE):
        return None

    text = title + " " + body[:700]
    if re.search(r"World Series championship|Win World Series|Wins World Series|capture the.*World Series", text, re.IGNORECASE):
        label = "월드시리즈 우승"
        tier = "legendary"
    elif re.search(r"capture the.*Korean Series|Win Korean Series|Wins Korean Series", text, re.IGNORECASE):
        label = "한국시리즈 우승"
        tier = "legendary"
    elif re.search(r"(?:Move on to|Advances? to|Heading to)\s+League Championship Series|Division Series|ALDS|NLDS", text, re.IGNORECASE):
        label = "디비전 시리즈 우승"
        tier = "rare"
    elif re.search(r"League Championship Series|ALCS|NLCS|Move on to World Series|Advances? to World Series", text, re.IGNORECASE):
        label = "리그 챔피언십 시리즈 우승"
        tier = "epic"
    elif re.search(r"Playoff|Pennant|Clinch", text, re.IGNORECASE):
        label = "플레이오프 시리즈 우승"
        tier = "epic"
    else:
        return None

    win_team_disp = loc_t(ev.get("team_name")) or "-"
    score_m = re.search(r"\b([34]-[0-3])\b", body)
    is_sweep = bool(re.search(r"\bsweep\b", text, re.IGNORECASE))

    mvp_name = ""
    m_mvp1 = re.search(
        r"Hauling in the MVP trophy was [A-Za-z .']+?\b(?:pitcher|catcher|baseman|shortstop|fielder|hitter|outfielder|infielder|reliever|starter|closer)\s+([A-Z][A-Za-z'-]+(?:\s+[A-Z][A-Za-z'-]+)+)",
        body,
    )
    if m_mvp1:
        mvp_name = m_mvp1.group(1).strip()
    else:
        m_mvp2 = re.search(r"([A-Z][A-Za-z'-]+\s+[A-Z][A-Za-z'-]+)\s+(?:was named|won)\s+(?:the\s+)?(?:series\s+)?MVP", body, re.IGNORECASE)
        if m_mvp2 and m_mvp2.group(1).lower() not in known_teams:
            mvp_name = m_mvp2.group(1).strip()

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
}


def parse_all_star_event(
    ev: Dict[str, Any],
    player_name_to_id: Dict[str, int],
    loc_p: Callable[[str], str],
    loc_t: Callable[[str], str],
) -> Optional[Dict[str, Any]]:
    """Parses All-Star Game result/MVP or All-Star Fan Voting Final Results for Almanac."""
    title = (ev.get("title") or "").strip()
    body = (ev.get("body") or "").strip()
    tl = title.lower()
    bl = body.lower()

    if "all-star" not in tl and "all-star" not in bl[:300]:
        return None
    if "prospects game" in tl or "voting begins" in tl or "voting update" in tl:
        return None

    # 1. All-Star Fan Voting Final Results -> extract starters (#1 per pos, top 3 SP/RP)
    if "fan voting final results" in tl:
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
                starters.append({
                    "pos": pos_abbr,
                    "player_id": player_name_to_id.get(pname_en.lower()),
                    "player_name": loc_p(pname_en),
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
    if ("all-star" in tl or "all-star game" in bl[:500] or "all-stars" in bl[:600]) and (
        "defeats" in tl
        or "mvp" in tl
        or "stars shine" in tl
        or "triumph" in bl[:400]
        or "named mvp" in bl[:500]
        or "mvp of the game" in bl[:500]
        or "rewarded as the mvp" in bl[:500]
    ):
        score_m = re.search(r"\b(\d+-\d+)\b", title + " " + body[:600])
        score_txt = score_m.group(1) if score_m else ""
        winner_sub = ""
        head_txt = title + " " + body[:600]
        if re.search(
            r"American League(?:'s)?\s+(?:Defeats|All-Stars\s+reigned|All-Stars\s+defeated|tops|beats|\d+-\d+\s+win)|win\s+over\s+(?:the\s+)?National League",
            head_txt,
            re.IGNORECASE,
        ):
            winner_sub = "AL 승리"
        elif re.search(
            r"National League(?:'s)?\s+(?:Defeats|All-Stars\s+reigned|All-Stars\s+defeated|tops|beats|\d+-\d+\s+win)|win\s+over\s+(?:the\s+)?American League",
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

        mvp_pid = ev.get("primary_player_id") or (player_name_to_id.get(mvp_en.lower()) if mvp_en else None)
        return {
            "kind": "game",
            "date": ev.get("event_date") or "",
            "winner": winner_sub or "올스타전",
            "score": score_txt,
            "mvp_player_id": mvp_pid,
            "mvp_name": loc_p(mvp_en) if mvp_en else "",
            "mvp_team": loc_t(ev.get("team_name") or ""),
        }

    return None
