import html as html_lib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple


@dataclass
class BatterLine:
    player_id: int
    name: str
    position: str
    is_starter: bool
    batting_order: int
    ab: int
    r: int
    h: int
    rbi: int
    bb: int
    k: int
    doubles: int = 0
    triples: int = 0
    hr: int = 0
    sb: int = 0
    hbp: int = 0
    sf: int = 0


@dataclass
class PitcherLine:
    player_id: int
    name: str
    is_starter: bool
    pitch_order: int
    outs: int
    h: int
    r: int
    er: int
    bb: int
    k: int
    hr: int
    bf: int
    pitches: int
    decision: str = ""
    w: int = 0
    l: int = 0
    sv: int = 0
    hld: int = 0


@dataclass
class ParsedBoxScore:
    game_id: int
    league_id: int
    league_name: str
    league_abbr: str
    game_date: str  # YYYY-MM-DD
    season: int
    away_team_id: int
    away_team_name: str
    home_team_id: int
    home_team_name: str
    away_score: int
    home_score: int
    away_hits: int
    home_hits: int
    away_errors: int
    home_errors: int
    innings: int
    ballpark: str = ""
    attendance: int = 0
    potg_player_id: Optional[int] = None
    potg_name: str = ""
    box_file: str = ""
    is_exhibition: bool = False
    box_record_games: Optional[int] = None
    box_is_playoff: Optional[int] = None
    away_batting: List[BatterLine] = field(default_factory=list)
    home_batting: List[BatterLine] = field(default_factory=list)
    away_pitching: List[PitcherLine] = field(default_factory=list)
    home_pitching: List[PitcherLine] = field(default_factory=list)


RE_TITLE = re.compile(r"<title>([^<]+)</title>", re.IGNORECASE)
RE_LEAGUE_ID = re.compile(r"league_(\d+)_home\.html")
RE_LEAGUE_NAME = re.compile(r'<div class="reptitle">([^<]+)</div>')
RE_GAME_ID = re.compile(r"(?:GAME ID|게임 ID):\s*(\d+)")
RE_DATE_SLASH = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
RE_TEAM_LINK = re.compile(r'href="\.\./teams/team_(\d+)\.html"')
RE_DATA_TABLE = re.compile(
    r'<table[^>]*class="data sortable"[^>]*>(.*?)</table>', re.DOTALL | re.IGNORECASE
)
RE_TR = re.compile(r"<tr[^>]*>(.*?)</tr>", re.DOTALL | re.IGNORECASE)
RE_TD = re.compile(r"<td[^>]*>(.*?)</td>", re.DOTALL | re.IGNORECASE)
RE_TH = re.compile(r"<th[^>]*>(.*?)</th>", re.DOTALL | re.IGNORECASE)
RE_PLAYER_LINK = re.compile(
    r'href="\.\./players/player_(\d+)\.html"[^>]*>([^<]+)</a>'
)
RE_NOTES_AFTER_TABLE = re.compile(
    r'<table[^>]*class="data sortable"[^>]*>.*?</table>\s*<table[^>]*>\s*<tr>\s*<td[^>]*>(.*?)</td>',
    re.DOTALL | re.IGNORECASE,
)
RE_POTG = re.compile(
    r'<b>(?:Player of the Game|이번 경기 최우수 선수):\s*</b>\s*<a[^>]*player_(\d+)\.html"[^>]*>([^<]+)</a>',
    re.IGNORECASE,
)
RE_BALLPARK = re.compile(r"<b>(?:Ballpark|구장):\s*</b>\s*([^<\r\n]+)", re.IGNORECASE)
RE_ATTENDANCE = re.compile(r"<b>(?:Attendance|관중):\s*</b>\s*([\d,]+)", re.IGNORECASE)
RE_TAG = re.compile(r"<[^>]+>")


def _clean_text(s: str) -> str:
    return html_lib.unescape(RE_TAG.sub("", s)).strip()


def _safe_int(s: str) -> int:
    s = _clean_text(s).replace(",", "").strip()
    try:
        return int(s)
    except ValueError:
        return 0


def _ip_to_outs(ip_str: str) -> int:
    ip_str = _clean_text(ip_str).strip()
    if not ip_str:
        return 0
    if "." in ip_str:
        parts = ip_str.split(".")
        try:
            return int(parts[0]) * 3 + int(parts[1])
        except ValueError:
            return 0
    try:
        return int(ip_str) * 3
    except ValueError:
        return 0


def _parse_stat_note_counts(notes_html: str, labels: Tuple[str, ...]) -> Dict[int, int]:
    """
    Parse OOTP batting note sections (English & Korean) like:
      <b>Doubles: </b><a href="../players/player_52301.html">R. Anthony</a> (1, ...)
      <b>2루타: </b><a href="../players/player_140665.html">켄리 헌터</a> (3, ...)
      <b>Home Runs: </b> / <b>홈런: </b>
      <b>SB: </b><a href="../players/player_47036.html">M. Mayer</a> 2 (5)
    Returns {player_id: count_in_this_game}.
    """
    counts: Dict[int, int] = {}
    alt = "|".join(re.escape(lbl) for lbl in labels)
    m = re.search(
        rf"<b>(?:{alt}):\s*</b>(.*?)(?:<br>|$)",
        notes_html,
        re.DOTALL | re.IGNORECASE,
    )
    if not m:
        return counts
    section = m.group(1)
    # Find each player link and inspect the text immediately following </a> up to '(' or ','
    for pm in re.finditer(
        r'player_(\d+)\.html"[^>]*>[^<]+</a>([^,<(]*)', section
    ):
        pid = int(pm.group(1))
        trailing = _clean_text(pm.group(2)).strip()
        # If trailing is a standalone integer like "2", that's the game count
        num_m = re.match(r"^(\d+)$", trailing)
        qty = int(num_m.group(1)) if num_m else 1
        counts[pid] = counts.get(pid, 0) + qty
    return counts


def _parse_linescore(
    raw: str,
) -> Tuple[str, str, int, int, int, int, int, int, int, bool, Optional[int]]:
    """
    Extract away/home team names, R, H, E, innings, whether W-L(-T) records are present,
    and max team record games (W+L+T) parsed from linescore labels.
    """
    m = re.search(
        r'<table class="data" width="630px"[^>]*>(.*?)</table>',
        raw,
        re.DOTALL | re.IGNORECASE,
    )
    if not m:
        return "", "", 0, 0, 0, 0, 0, 0, 9, False, None
    rows = RE_TR.findall(m.group(1))
    if len(rows) < 3:
        return "", "", 0, 0, 0, 0, 0, 0, 9, False, None

    header_cells = [_clean_text(h) for h in RE_TH.findall(rows[0])]
    # Inning columns are between team name (idx 0) and R, H, E (last 3)
    innings = max(1, len(header_cells) - 4)

    def parse_row(row_html: str) -> Tuple[str, int, int, int, bool, Optional[int]]:
        tds = [_clean_text(td) for td in RE_TD.findall(row_html)]
        if len(tds) < 4:
            return "", 0, 0, 0, False, None
        m_wl = re.search(r"\((\d+)-(\d+)(?:-(\d+))?\)\s*$", tds[0])
        has_wl = bool(m_wl)
        rec_g: Optional[int] = None
        if m_wl:
            rec_g = int(m_wl.group(1)) + int(m_wl.group(2)) + (int(m_wl.group(3)) if m_wl.group(3) else 0)
        # Strip record like "Boston Red Sox (1-0)" or KBO "LG Twins (70-62-2)"
        tname = re.sub(r"\s*\(\d+-\d+(?:-\d+)?\)\s*$", "", tds[0]).strip()
        r = _safe_int(tds[-3])
        h = _safe_int(tds[-2])
        e = _safe_int(tds[-1])
        return tname, r, h, e, has_wl, rec_g

    away_name, away_r, away_h, away_e, away_wl, away_rg = parse_row(rows[1])
    home_name, home_r, home_h, home_e, home_wl, home_rg = parse_row(rows[2])
    has_wl = away_wl or home_wl
    rec_vals = [v for v in (away_rg, home_rg) if v is not None]
    box_rec_games: Optional[int] = max(rec_vals) if rec_vals else 0
    return (
        away_name,
        home_name,
        away_r,
        home_r,
        away_h,
        home_h,
        away_e,
        home_e,
        innings,
        has_wl,
        box_rec_games,
    )


def _parse_batting_table(table_html: str, notes_html: str) -> List[BatterLine]:
    doubles_map = _parse_stat_note_counts(notes_html, ("Doubles", "2루타"))
    triples_map = _parse_stat_note_counts(notes_html, ("Triples", "3루타"))
    hr_map = _parse_stat_note_counts(notes_html, ("Home Runs", "홈런"))
    sb_map = _parse_stat_note_counts(notes_html, ("SB", "도루"))
    hbp_map = _parse_stat_note_counts(notes_html, ("HBP", "몸에 맞는 공", "사구"))
    sf_map = _parse_stat_note_counts(notes_html, ("SF", "Sac Fly", "희생 플라이", "희생플라이"))

    batters: List[BatterLine] = []
    starter_order = 0
    for row_html in RE_TR.findall(table_html):
        if "sortbottom" in row_html or "<th" in row_html:
            continue
        tds = RE_TD.findall(row_html)
        if len(tds) < 7:
            continue
        name_cell = tds[0]
        pm = RE_PLAYER_LINK.search(name_cell)
        if not pm:
            continue
        pid = int(pm.group(1))
        pname = html_lib.unescape(pm.group(2)).strip()

        # Substitutes in OOTP box scores are prefixed with &#160;&#160; a- (or &nbsp;)
        is_sub = bool(re.search(r"(?:&#160;|&nbsp;|\xa0)\s*[a-z]-", name_cell))
        is_starter = not is_sub
        if is_starter:
            starter_order += 1

        # Position appears after </a>
        after_link = _clean_text(name_cell[pm.end() :]).strip()
        pos = after_link

        ab = _safe_int(tds[1])
        r = _safe_int(tds[2])
        h = _safe_int(tds[3])
        rbi = _safe_int(tds[4])
        bb = _safe_int(tds[5])
        k = _safe_int(tds[6])

        batters.append(
            BatterLine(
                player_id=pid,
                name=pname,
                position=pos,
                is_starter=is_starter,
                batting_order=starter_order if is_starter else 0,
                ab=ab,
                r=r,
                h=h,
                rbi=rbi,
                bb=bb,
                k=k,
                doubles=doubles_map.get(pid, 0),
                triples=triples_map.get(pid, 0),
                hr=hr_map.get(pid, 0),
                sb=sb_map.get(pid, 0),
                hbp=hbp_map.get(pid, 0),
                sf=sf_map.get(pid, 0),
            )
        )
    return batters


def _parse_pitching_table(table_html: str) -> List[PitcherLine]:
    pitchers: List[PitcherLine] = []
    order = 0
    for row_html in RE_TR.findall(table_html):
        if "sortbottom" in row_html or "<th" in row_html:
            continue
        tds = RE_TD.findall(row_html)
        if len(tds) < 10:
            continue
        name_cell = tds[0]
        pm = RE_PLAYER_LINK.search(name_cell)
        if not pm:
            continue
        order += 1
        pid = int(pm.group(1))
        pname = html_lib.unescape(pm.group(2)).strip()
        after_link = _clean_text(name_cell[pm.end() :]).strip()

        decision = ""
        w = l = sv = hld = 0
        if re.search(r"\bW\b|승\s*\(", after_link):
            decision = "W"
            w = 1
        elif re.search(r"\bL\b|패\s*\(", after_link):
            decision = "L"
            l = 1
        elif re.search(r"\b(?:SV|S)\b|세이브\s*\(", after_link):
            decision = "SV"
            sv = 1
        elif re.search(r"\bH\b|홀드\s*\(", after_link):
            decision = "H"
            hld = 1
        elif re.search(r"\bBS\b|블론세이브", after_link):
            decision = "BS"

        pitchers.append(
            PitcherLine(
                player_id=pid,
                name=pname,
                is_starter=(order == 1),
                pitch_order=order,
                outs=_ip_to_outs(tds[1]),
                h=_safe_int(tds[2]),
                r=_safe_int(tds[3]),
                er=_safe_int(tds[4]),
                bb=_safe_int(tds[5]),
                k=_safe_int(tds[6]),
                hr=_safe_int(tds[7]),
                bf=_safe_int(tds[8]),
                pitches=_safe_int(tds[9]),
                decision=decision,
                w=w,
                l=l,
                sv=sv,
                hld=hld,
            )
        )
    return pitchers


def parse_box_score_file(path: Path) -> Optional[ParsedBoxScore]:
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None

    m_lid = RE_LEAGUE_ID.search(raw)
    m_lname = RE_LEAGUE_NAME.search(raw)
    m_gid = RE_GAME_ID.search(raw)
    if not (m_lid and m_lname and m_gid):
        return None

    league_id = int(m_lid.group(1))
    league_name = html_lib.unescape(m_lname.group(1)).strip()
    game_id = int(m_gid.group(1))

    # Extract league abbreviation & date from <title>
    league_abbr = ""
    game_date = ""
    season = 0
    m_title = RE_TITLE.search(raw)
    if m_title:
        title = html_lib.unescape(m_title.group(1)).strip()
        m_abbr = re.match(r"^([A-Za-z0-9]+)\s+(?:Box Score|박스 스코어)", title)
        if m_abbr:
            league_abbr = m_abbr.group(1)
        m_date = RE_DATE_SLASH.search(title)
        if m_date:
            mm, dd, yyyy = m_date.group(1), m_date.group(2), m_date.group(3)
            game_date = f"{yyyy}-{mm}-{dd}"
            season = int(yyyy)
    if not game_date:
        m_date = RE_DATE_SLASH.search(raw[:4000])
        if m_date:
            mm, dd, yyyy = m_date.group(1), m_date.group(2), m_date.group(3)
            game_date = f"{yyyy}-{mm}-{dd}"
            season = int(yyyy)

    # Away & Home team IDs appear in the head_bg table as the first two ../teams/team_XX.html links
    team_ids = [int(x) for x in RE_TEAM_LINK.findall(raw)]
    if len(team_ids) < 2:
        return None
    away_team_id, home_team_id = team_ids[0], team_ids[1]

    (
        away_name,
        home_name,
        away_r,
        home_r,
        away_h,
        home_h,
        away_e,
        home_e,
        innings,
        has_wl,
        box_record_games,
    ) = _parse_linescore(raw)

    sortable_tables = RE_DATA_TABLE.findall(raw)
    notes_blocks = RE_NOTES_AFTER_TABLE.findall(raw)
    if len(sortable_tables) < 4:
        return None

    away_notes = notes_blocks[0] if len(notes_blocks) > 0 else ""
    home_notes = notes_blocks[1] if len(notes_blocks) > 1 else ""

    away_batting = _parse_batting_table(sortable_tables[0], away_notes)
    home_batting = _parse_batting_table(sortable_tables[1], home_notes)
    away_pitching = _parse_pitching_table(sortable_tables[2])
    home_pitching = _parse_pitching_table(sortable_tables[3])

    potg_id = None
    potg_name = ""
    m_potg = RE_POTG.search(raw)
    if m_potg:
        potg_id = int(m_potg.group(1))
        potg_name = html_lib.unescape(m_potg.group(2)).strip()

    ballpark = ""
    m_bp = RE_BALLPARK.search(raw)
    if m_bp:
        ballpark = _clean_text(m_bp.group(1))

    attendance = 0
    m_att = RE_ATTENDANCE.search(raw)
    if m_att:
        attendance = _safe_int(m_att.group(1))

    # Detect Spring Training / Preseason / All-Star / Future Stars exhibition games
    # using multiple signals: ballpark, team names, title/header text, and linescore W-L record.
    bp_low = ballpark.lower()
    teams_low = f"{away_name} {home_name}".lower()
    header_text = _clean_text(raw[:4000])
    header_low = header_text.lower()
    league_tag = f"{league_abbr} {league_name}".upper()
    is_mlb_or_kbo = ("MLB" in league_tag) or ("MAJOR LEAGUE" in league_tag) or ("KBO" in league_tag)
    month_str = game_date[5:7] if len(game_date) >= 7 else ""

    has_exhibition_header = bool(
        re.search(
            r"\b(?:spring\s*training|pre-?season|exhibition|all-?star\s*game|futures?\s*game|cactus\s*league|grapefruit\s*league)\b|"
            r"시범경기|스프링\s*트레이닝|프리시즌|연습경기|평가전|친선경기|올스타전|올스타\s*게임|퓨처스\s*올스타",
            header_low,
            re.IGNORECASE,
        )
    )
    has_exhibition_ballpark = any(
        kw in bp_low
        for kw in ("spring", "시범경기", "스프링", "exhibition", "cactus", "grapefruit", "훈련장", "캠프")
    )
    has_exhibition_team = any(
        kw in teams_low
        for kw in (
            "all-star",
            "all star",
            "future star",
            "futures",
            "올스타",
            "퓨처스",
            "미래의 스타",
            "미래의 별",
        )
    )
    # In MLB/KBO, February games are always Spring Training / exhibition;
    # Jan-Mar games without a regular-season W-L record are also Spring Training / exhibition;
    # July games without W-L between non-standard All-Star squads (e.g. Dream vs Nanum / AL vs NL) are All-Star exhibitions.
    is_allstar_squad_pair = (
        not has_wl
        and month_str == "07"
        and (
            ("dream" in teams_low and "nanum" in teams_low)
            or ("드림" in teams_low and "나눔" in teams_low)
            or ("american" in teams_low and "national" in teams_low)
            or ("아메리칸" in teams_low and "내셔널" in teams_low)
        )
    )
    is_exhibition = (
        has_exhibition_header
        or has_exhibition_ballpark
        or has_exhibition_team
        or is_allstar_squad_pair
        or ((not has_wl) and month_str in ("01", "02", "03"))
        or (is_mlb_or_kbo and month_str == "02")
    )

    # Detect explicit Postseason / Playoff markers in box score title or header
    box_is_playoff = (
        1
        if (
            not is_exhibition
            and re.search(
                r"\b(?:postseason|playoffs?|wild\s*card|division\s*series|championship\s*series|"
                r"world\s*series|korean\s*series|alds|nlds|alcs|nlcs|alwc|nlwc)\b|"
                r"포스트시즌|플레이오프|준플레이오프|와일드카드|한국\s*시리즈|월드\s*시리즈|디비전\s*시리즈|챔피언십\s*시리즈",
                header_low,
                re.IGNORECASE,
            )
        )
        else 0
    )

    return ParsedBoxScore(
        game_id=game_id,
        league_id=league_id,
        league_name=league_name,
        league_abbr=league_abbr or league_name[:6],
        game_date=game_date,
        season=season,
        away_team_id=away_team_id,
        away_team_name=away_name,
        home_team_id=home_team_id,
        home_team_name=home_name,
        away_score=away_r,
        home_score=home_r,
        away_hits=away_h,
        home_hits=home_h,
        away_errors=away_e,
        home_errors=home_e,
        innings=innings,
        ballpark=ballpark,
        attendance=attendance,
        potg_player_id=potg_id,
        potg_name=potg_name,
        box_file=path.name,
        is_exhibition=is_exhibition,
        box_record_games=box_record_games,
        box_is_playoff=box_is_playoff,
        away_batting=away_batting,
        home_batting=home_batting,
        away_pitching=away_pitching,
        home_pitching=home_pitching,
    )
