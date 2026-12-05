import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple


@dataclass
class ParsedMessage:
    message_id: int
    event_type: str
    title: str
    body: str
    clean_body: str
    players: List[Tuple[int, str]] = field(default_factory=list)
    teams: List[Tuple[int, str]] = field(default_factory=list)
    event_date: Optional[str] = None
    season: Optional[int] = None


RE_MSG_ID = re.compile(r"message(\d+)\.txt$", re.IGNORECASE)
RE_PLAYER_TAG = re.compile(r"<([^:>]+):player#(\d+)>")
RE_TEAM_TAG = re.compile(r"<([^:>]+):team#(\d+)>")
RE_YEAR = re.compile(r"\b(20\d{2}|19\d{2})\b")

_MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

RE_DATE_MDY = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})/(20\d{2}|19\d{2})(?!\d)")
RE_DATE_NAMED = re.compile(
    r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+"
    r"(\d{1,2})(?:st|nd|rd|th)?\s*,?\s*(20\d{2}|19\d{2})\b",
    re.IGNORECASE,
)
RE_DATE_KO_YMD = re.compile(r"(20\d{2}|19\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일")
RE_DATE_KO_MDY = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일\s*,\s*(20\d{2}|19\d{2})")


def extract_date_from_text(text: str) -> Optional[str]:
    """Extracts the first valid in-game date (YYYY-MM-DD) from an OOTP message body."""
    if not text:
        return None
    head = text[:900]
    m1 = RE_DATE_MDY.search(head)
    m2 = RE_DATE_NAMED.search(head)
    m3 = RE_DATE_KO_YMD.search(head)
    m4 = RE_DATE_KO_MDY.search(head)
    # Pick whichever appears earliest in the message (avoids picking future dates mentioned later)
    candidates = []
    if m1:
        candidates.append((m1.start(), "mdy", m1))
    if m2:
        candidates.append((m2.start(), "named", m2))
    if m3:
        candidates.append((m3.start(), "ko_ymd", m3))
    if m4:
        candidates.append((m4.start(), "ko_mdy", m4))
    candidates.sort(key=lambda x: x[0])

    for _, kind, m in candidates:
        try:
            if kind == "mdy":
                mm, dd, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
            elif kind == "ko_ymd":
                yy, mm, dd = int(m.group(1)), int(m.group(2)), int(m.group(3))
            elif kind == "ko_mdy":
                mm, dd, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
            else:
                mm = _MONTH_MAP.get(m.group(1).lower().rstrip("."))
                dd = int(m.group(2))
                yy = int(m.group(3))
            if mm and 1 <= mm <= 12 and 1 <= dd <= 31:
                return date(yy, mm, dd).isoformat()
        except ValueError:
            continue
    return None


_RE_FUTURE_EVENT_TEXT = re.compile(
    r"scheduled\s+for|will\s+be\s+held|voting\s+begins|fan\s+voting\s+update|"
    r"international\s+amateur\s+free\s+agents?\s+screen|annual\s+international\s+showcase|"
    r"예정된|진행될|투표가\s*시작됩니다|투표\s*업데이트|국제\s*아마추어\s*FA\s*공개|발표되기\s*전|발표될\s*예정",
    re.IGNORECASE,
)


def scan_message_date_anchors(
    msg_dir: Path,
    anchor_mtimes: Optional[Dict[int, float]] = None,
) -> List[Tuple[int, str]]:
    """
    Scans all message*.txt files in msg_dir to build a monotonic list of
    (message_id, 'YYYY-MM-DD') date anchors for resolving undated OOTP messages.
    If anchor_mtimes is provided, records file mtime per anchor message_id so
    ring-buffer wrap-around boundaries can disambiguate new vs. old-season files.
    """
    if not msg_dir.exists():
        return []
    raw_anchors: List[Tuple[int, str, float]] = []
    for entry in msg_dir.iterdir():
        m_id = RE_MSG_ID.match(entry.name)
        if not m_id:
            continue
        mid = int(m_id.group(1))
        try:
            with entry.open("r", encoding="utf-8", errors="ignore") as f:
                head = f.read(900)
            mt = entry.stat().st_mtime if anchor_mtimes is not None else 0.0
        except OSError:
            continue
        first_line = head.splitlines()[0].strip() if head else ""
        if RE_IGNORE_TITLE.search(first_line) or _RE_FUTURE_EVENT_TEXT.search(head):
            continue
        dt = extract_date_from_text(head)
        if dt:
            raw_anchors.append((mid, dt, mt))
    raw_anchors.sort(key=lambda x: x[0])

    # Build anchors while tolerating OOTP ring-buffer wrap-around (where low message IDs
    # are overwritten by newer seasons, causing a large backward date jump > 30 days).
    # Only drop minor backward blips (e.g. an injury report mentioning a date 1-14 days earlier).
    monotonic: List[Tuple[int, str]] = []
    last_dt = ""
    for mid, dt, mt in raw_anchors:
        if not last_dt or dt >= last_dt:
            monotonic.append((mid, dt))
            if anchor_mtimes is not None:
                anchor_mtimes[mid] = mt
            last_dt = dt
        else:
            try:
                gap_days = (date.fromisoformat(last_dt) - date.fromisoformat(dt)).days
            except ValueError:
                gap_days = 0
            if gap_days > 30:
                # Ring-buffer boundary: newer messages wrapped around to lower IDs
                monotonic.append((mid, dt))
                if anchor_mtimes is not None:
                    anchor_mtimes[mid] = mt
                last_dt = dt
    return monotonic


def resolve_message_date(
    message_id: int,
    anchors: List[Tuple[int, str]],
    entry_mtime: Optional[float] = None,
    anchor_mtimes: Optional[Dict[int, float]] = None,
) -> Optional[str]:
    """Interpolates an ISO date for message_id from sorted date anchors (ring-buffer aware)."""
    if not anchors:
        return None
    # Binary search for insertion point
    lo, hi = 0, len(anchors)
    while lo < hi:
        mid = (lo + hi) // 2
        if anchors[mid][0] < message_id:
            lo = mid + 1
        else:
            hi = mid
    if lo < len(anchors) and anchors[lo][0] == message_id:
        return anchors[lo][1]

    def _closest_by_mtime() -> Optional[str]:
        if not (entry_mtime and anchor_mtimes):
            return None
        best_dt = None
        best_diff = float("inf")
        for aid, adt in anchors:
            amt = anchor_mtimes.get(aid)
            if amt is None:
                continue
            diff = abs(entry_mtime - amt)
            if diff < best_diff:
                best_diff = diff
                best_dt = adt
        return best_dt

    if lo == 0:
        if entry_mtime and anchor_mtimes:
            a0_mt = anchor_mtimes.get(anchors[0][0])
            if a0_mt is not None and abs(entry_mtime - a0_mt) > 3600:
                mt_dt = _closest_by_mtime()
                if mt_dt:
                    return mt_dt
        return anchors[0][1]
    if lo >= len(anchors):
        if entry_mtime and anchor_mtimes:
            al_mt = anchor_mtimes.get(anchors[-1][0])
            if al_mt is not None and abs(entry_mtime - al_mt) > 3600:
                mt_dt = _closest_by_mtime()
                if mt_dt:
                    return mt_dt
        return anchors[-1][1]
    prev_id, prev_dt = anchors[lo - 1]
    next_id, next_dt = anchors[lo]
    if entry_mtime and anchor_mtimes:
        prev_mt = anchor_mtimes.get(prev_id)
        next_mt = anchor_mtimes.get(next_id)
        if prev_mt is not None and next_mt is not None:
            # If both bracketing ID-anchors are from a much older/different session (>1h away),
            # trust the anchor closest in file modification time (ring-buffer overwrite safety).
            if min(abs(entry_mtime - prev_mt), abs(entry_mtime - next_mt)) > 3600:
                mt_dt = _closest_by_mtime()
                if mt_dt:
                    return mt_dt
    if prev_dt == next_dt:
        return prev_dt
    # If spanning a ring-buffer wrap-around boundary (prev_dt > next_dt), prev_id is the newer
    # season behind the write head and next_id is an older un-overwritten file ahead of it.
    # Use file mtime when available to pick the true season side instead of raw ID distance.
    if prev_dt > next_dt:
        if entry_mtime and anchor_mtimes and prev_id in anchor_mtimes and next_id in anchor_mtimes:
            prev_mt = anchor_mtimes[prev_id]
            next_mt = anchor_mtimes[next_id]
            if abs(prev_mt - next_mt) > 2.0:
                return prev_dt if abs(entry_mtime - prev_mt) <= abs(entry_mtime - next_mt) else next_dt
        return prev_dt if (message_id - prev_id) <= (next_id - message_id) else next_dt
    try:
        d0 = date.fromisoformat(prev_dt)
        d1 = date.fromisoformat(next_dt)
        span_ids = max(1, next_id - prev_id)
        ratio = (message_id - prev_id) / span_ids
        delta_days = round((d1 - d0).days * ratio)
        return (d0 + timedelta(days=delta_days)).isoformat()
    except ValueError:
        return prev_dt

# Ordered classification rules (most specific first, EN + KO)
CATEGORY_PATTERNS: List[Tuple[str, re.Pattern]] = [
    (
        "trade",
        re.compile(
            r"\b(Trade|Trades|Traded|Swap|Swaps|Swapped|Deal Complete|Confirm Trade|Acquired|"
            r"Sends? .+ to .+|Ships? .+ to .+|Deals? .+ to .+ for|"
            r"Agree to Deal|Confirm Deal|Make (?:Major )?Deal|Close Deal|Deal Confirmed|"
            r"Announce (?:Major )?Deal|Deal Made|Done Deal|(?:Blockbuster|Big|Major|Huge) Deal|"
            r"Switch Teams|Big Switch|in Blockbuster|Dealt|in exchange for|in return for|"
            r"Gets? .+ for .+)\b|"
            r"(?:트레이드|거래\s*확정|거래를\s*마무리|트레이드에\s*합의|맞교환)",
            re.IGNORECASE,
        ),
    ),
    (
        "signing",
        re.compile(
            r"\b(Signs|Signed|Signing|Inks|Inked|Extension|Contract|Re-Signs|Agrees to|Agreement Reached|Deal Worth|Waiver Claim)\b|"
            r"(?:계약\s*(?:체결|합의|연장|완료|서명|선택|협상)|계약에\s*(?:서명|합의|공격적\s*투자)|규모\s*계약|"
            r"구단과(?:의)?\s*계약|연장\s*계약|재계약|FA\s*계약|FA\s*영입|자유\s*계약\s*선수\s*영입|"
            r"영입\s*(?:성공|완료|발표)|웨이버\s*클레임|(?:에|팀에)\s*잔류|계약으로\s*.+?\s*(?:잔류|영입)|승부수\s*던지다)",
            re.IGNORECASE,
        ),
    ),
    (
        "championship",
        re.compile(
            r"\b(Win World Series|Wins World Series|won the (?:\d{4}\s+)?World Series|capture(?:d)? the (?:\d{4}\s+)?World Series|"
            r"World Series (?:championship|trophy|title|crown|champs|champions)|"
            r"Korean Series|won the (?:\d{4}\s+)?Korean Series|capture(?:d)? the (?:\d{4}\s+)?Korean Series|"
            r"Korean Series (?:championship|trophy|title|crown|champs|champions)|"
            r"Are Champs|Wins it All|Crowned Champions|title in club history|winning their \d+(?:st|nd|rd|th) championship|"
            r"League Championship Series|Division Series|Clinches|Pennant|Move on to World Series|Sweep Playoff)\b|"
            r"(?:월드\s*시리즈|한국\s*시리즈|시리즈\s*(?:우승|제패|전승|스윕|MVP)|챔피언십\s*시리즈|디비전\s*시리즈|페넌트|"
            r"와일드카드\s*(?:우승|제패|전승|스윕|승리)|플레이오프\s*(?:우승|제패|전승|스윕|시작)|"
            r"우승을\s*(?:차지|달성|거두|확정|일궈)|우승\s*(?:타이틀|트로피|에\s*성공)|정상에\s*올랐|왕좌|챔피언\s*(?:등극|에\s*올랐|이\s*되었|차지|탄생))",
            re.IGNORECASE,
        ),
    ),
    (
        "award",
        re.compile(
            r"\b(Most Valuable Player|\bMVP\b|Cy Young|Rookie of the Year|Newcomer of the Year|Great Glove|Glove Wizard|Gold Glove|Platinum Stick|Silver Slugger|Player of the Week|Batter of the Month|Pitcher of the Month|Reliever of the Year|Pitcher of the Year|Outstanding Pitcher|Hall of Fame|All-Star Fan Voting Final Results|All-Star Game|All-Stars|Midseason Classic)\b|"
            r"(?:최우수\s*선수|사이영상|신인왕|신인상|올해의\s*신인|올해의\s*구원\s*투수|최고\s*구원\s*투수|그레이트\s*글러브|골드\s*글러브|골든\s*글러브|최고\s*수비수|플래티넘\s*스틱|실버\s*슬러거|이주의\s*선수|이달의\s*타자|이달의\s*투수|이달의\s*신인|명예의\s*전당|올스타전|올스타\s*선정|올스타\s*팬\s*투표\s*최종\s*결과|올스타의\s*빛나는|올스타\s*팀|올스타\s*MVP|최고의\s*(?:선수|신인|타자|투수|수비수)(?:으로|로|는|\s*발표|\s*선정))",
            re.IGNORECASE,
        ),
    ),
    (
        "injury",
        re.compile(
            r"\b(Injury|Injured|Season-Ending|Day-to-Day|Out \d|Disabled List|Surgery|Torn|Fracture|Sprain|Strain|Concussion)\b|"
            r"\b(?:placed\s+on|on\s+the|to\s+the|10-day|15-day|60-day)\s+IL\b|"
            r"(?:부상|시즌\s*마감|시즌\s*아웃|시즌이\s*끝나|동안\s*이탈|경기에\s*출전하지\s*못|결장|수술|인대\s*손상|골절|염좌|뇌진탕|부상자\s*명단|회복에\s*차질|회복\s*중이었지만)",
            re.IGNORECASE,
        ),
    ),
    (
        "retirement",
        re.compile(r"\b(Retire|Retiring|Retires|Retirement)\b|(?:은퇴)", re.IGNORECASE),
    ),
    (
        "milestone",
        re.compile(
            r"\b(Milestone|Hits for Cycle|Cycle|No-Hitter|Perfect Game|Shutout|3,000|2,000|500th|400th|300th|200th|100th)\b|"
            r"(?:노히터|노히트|퍼펙트\s*게임|사이클링\s*히트|완봉|마일스톤|"
            r"\d[\d,]*\s*(?:번째\s*)?(?:안타|홈런|타점|득점|도루|승|탈삼진|삼진|세이브|이닝|경기)?\s*달성)",
            re.IGNORECASE,
        ),
    ),
]

# Skip noisy routine messages that clutter the chronicle (EN + KO)
RE_IGNORE_TITLE = re.compile(
    r"^(Weekly Team Power Rankings|BNN Top 100 Prospects|BNN Stats:|Minor League|Owner Goals|Scouting|Draft Pool|"
    r"Speculation:|"
    r"주간\s*팀\s*파워\s*랭킹|BNN\s*톱\s*100\s*유망주|BNN\s*스탯:|마이너\s*리그|구단주\s*목표|스카우팅|드래프트\s*풀)|"
    r"(Hall of Fame Voting Begins|Visit White House|Winter Meetings (?:Start|Begin|End)|The Offseason Begins|"
    r"Enters Free Agency Market|Free Agents File|"
    r"Tournament Round ends|All-Star Fan Voting Update|All-Star Game Voting Begins|All-Star Game Rosters Have Been Announced|"
    r"All-Star Prospects Game|"
    r"Mum on Contract Rumors|No Comment on .+? Rumors|Silence Deafening on .+? Talks|Talking Contract|"
    r"Working on Contract|Close to Signing|Discussing Terms|Increasing Trade Chatter|"
    r"뉴스:\s*개막일|프리시즌\s*시작|오프시즌\s*시작|윈터\s*미팅|명예의\s*전당\s*투표\s*시작|"
    r"올스타\s*팬\s*투표\s*(?:중간|업데이트)|올스타(?:전|\s*게임)\s*투표(?:가)?\s*시작|올스타\s*로스터|올스타\s*유망주|"
    r"플레이오프\s*(?:진출\s*(?:실패|경쟁에서\s*탈락)|좌절|탈락)|포스트시즌\s*(?:진출\s*(?:실패|경쟁에서\s*탈락)|좌절|탈락)|가을야구\s*(?:탈락|좌절)|"
    r"Out of Playoff(?:s| Race)|Eliminated from Playoff|Won't Get Playoff Berth|Won't Make Playoffs|Miss(?:es|ed)? the Playoffs|"
    r"Season Won't Continue in Playoffs|Playoff Hopes Officially Zero|Playoffs Won't Happen|"
    r"Playoffs\?\s*No Chance|No Playoff Berth Coming|Come up Short of Playoffs|Postseason Bid Ends for|"
    r"Playoff Hopes Dashed|Devastated by Playoff Elimination|"
    r"Playoffs begin|Regular Season ends|Spring Training Begins|"
    r"Hall of Fame Selection Announcement Coming|"
    r"간\s*대화\s*가열|트레이드가\s*임박했나|대화\s*중이라는\s*소문|FA\s*선수\s*파일|자유\s*계약\s*선수\s*공시)",
    re.IGNORECASE,
)

_RE_TRADE_RUMOR_TITLE = re.compile(
    r"Talking Trade|Trade Rumor|Trade Talks|Trade Chatter|Rumor|Shopping|Interested|"
    r"On the Market|On the Move|Ready to Deal|Fact or Fiction|Discussing a Deal|"
    r"Hope(?:s)? to Make Deal|Looking to Deal|\bin Talks\b|"
    r"논의|협상|루머|소문|관심|검토|대화\s*가열|거래할\s*수\s*있습니까",
    re.IGNORECASE,
)
_RE_TRADE_RUMOR_BODY = re.compile(
    r"trade\s+rumor|talking\s+trade|interested\s+in\s+(?:acquiring|trading|dealing)|"
    r"shopping\s+.{1,40}\s+(?:around|on\s+the\s+trade)|potential\s+trade|serious\s+trade\s+offer|discussed\s+a\s+trade|"
    r"mulling\s+over\s+a\s+trade|preliminary\s+discussions\s+about\s+possibly\s+trading|placed\s+.{1,50}\s+on\s+the\s+trade\s+block|"
    r"engaged\s+in\s+discussions\s+.{1,80}\s+about\s+making\s+a\s+trade|"
    r"initiating\s+trade\s+talks|reconsidering\s+how\s+much\s+to\s+demand|"
    r"논의|협상에\s*관여|루머|관심|소문|이야기하고\s*있다는|대화\s*가열|잠재적\s*트레이드",
    re.IGNORECASE,
)
_RE_SIGNING_RUMOR_TITLE = re.compile(
    r"^Speculation:|Mum on Contract Rumors|No Comment on .+? Rumors|Silence Deafening|"
    r"Downplays? .+? Rumors?|Turns? Aside .+? Rumors?|Dismiss(?:es)? .+? Rumors?|\bRumors?\b|"
    r"Talking Contract|Working on Contract|Close to Signing|Discussing Terms|"
    r"Hoping for New Contract|Free Agents File|Winter Meetings|"
    r"대화\s*중이라는\s*소문|계약\s*루머|계약\s*소문|계약\s*임박|FA\s*선수\s*파일",
    re.IGNORECASE,
)
_RE_SIGNING_RUMOR_BODY = re.compile(
    r"reportedly begun talking contract|if the deal comes to fruition|reportedly seeking a contract|"
    r"put a lid on the rumors|rumors about .{1,60} moving to .{1,60} persist|"
    r"would entertain playing at|implicated in contract talks|whispers of a deal between|"
    r"news of a potential contract deal|told a small gathering of reporters|"
    r"free agency period|file their paperwork to become free agents|"
    r"계약\s*협상\s*중이라는\s*보도|계약을\s*추진\s*중이라는\s*보도|현재\s*계약\s*협상\s*중이며|"
    r"계약이\s*성사되면|소문에\s*대해\s*말을\s*아꼈|제안을\s*수락하기를\s*바라고",
    re.IGNORECASE,
)


_RE_POS_AWARD_HEADER = re.compile(
    r"<(?:Pitcher|Catcher|First\s+Base|Second\s+Base|Third\s+Base|Shortstop|Left\s+Field|Center\s+Field|Right\s+Field|Designated\s+Hitter|"
    r"투수|포수|1루수|2루수|3루수|유격수|좌익수|중견수|우익수|지명\s*타자):value_bold#\d+>",
    re.IGNORECASE,
)


def classify_message(title: str, body: str) -> Optional[str]:
    if RE_IGNORE_TITLE.search(title):
        return None
    # Structural award detection (works even when the user customized award names in OOTP):
    # 1) Season-end voting table (<Player - Team - First Place - Total Points:value_bold#0>)
    if "Total Points:value_bold#" in body:
        return "award"
    # 2) Multi-position award roster (5+ positional headers, excluding All-Star fan voting updates)
    if len(_RE_POS_AWARD_HEADER.findall(body)) >= 5 and not re.search(r"All-Star|올스타", title, re.IGNORECASE):
        return "award"
    # Explicit positional/glove award titles must never fall through to body 'pennant' -> championship
    if re.search(
        r"\b(Top Gloves|Best Gloves|Best Glovemen|Top Glovemen|Best Fielders|Top Fielders|Top Defensive Players)\b|"
        r"(?:그레이트\s*글러브|골드\s*글러브|골든\s*글러브|최고\s*수비수|플래티넘\s*스틱|실버\s*슬러거)",
        title,
        re.IGNORECASE,
    ):
        return "award"
    # Check title first for high precision
    snippet = body[:600]
    for cat, pat in CATEGORY_PATTERNS:
        if pat.search(title):
            # Ignore trade & FA signing rumors/speculation (including question headlines ending in '?')
            if cat == "trade" and ("?" in title or _RE_TRADE_RUMOR_TITLE.search(title) or _RE_TRADE_RUMOR_BODY.search(snippet)):
                return None
            # Disambiguate neutral "Deal" headlines shared with FA/extension signings
            if cat == "trade" and not re.search(
                r"\b(Trade|Trades|Traded|Swap|Swaps|Swapped|Sends?|Ships?|Dealt|Switch Teams|Big Switch)\b",
                title,
                re.IGNORECASE,
            ):
                if re.search(
                    r"\b(Signs?|Signed|Contract|Extension|Re-Signs?|Keeps? .+ in|Will Play in)\b",
                    title + " " + snippet,
                    re.IGNORECASE,
                ) and not re.search(
                    r"\b(in exchange for|in return for|traded|trade)\b",
                    snippet,
                    re.IGNORECASE,
                ):
                    return "signing"
            if cat == "signing" and ("?" in title or _RE_SIGNING_RUMOR_TITLE.search(title) or _RE_SIGNING_RUMOR_BODY.search(snippet)):
                return None
            return cat
    # Fallback to first 600 chars of body for championships / trades / signings / awards
    for cat, pat in CATEGORY_PATTERNS[:6]:
        if pat.search(snippet):
            if cat == "trade" and ("?" in title or _RE_TRADE_RUMOR_TITLE.search(title) or _RE_TRADE_RUMOR_BODY.search(snippet)):
                return None
            if cat == "signing" and ("?" in title or _RE_SIGNING_RUMOR_TITLE.search(title) or _RE_SIGNING_RUMOR_BODY.search(snippet)):
                return None
            return cat
    return None


def _clean_ootp_tags(text: str) -> str:
    text = RE_PLAYER_TAG.sub(r"\1", text)
    text = RE_TEAM_TAG.sub(r"\1", text)
    return text.strip()


def parse_message_file(path: Path) -> Optional[ParsedMessage]:
    m_id = RE_MSG_ID.search(path.name)
    if not m_id:
        return None
    msg_id = int(m_id.group(1))
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return None
    if not raw:
        return None

    lines = raw.splitlines()
    title = _clean_ootp_tags(lines[0].strip())
    body = "\n".join(lines[1:]).strip()

    event_type = classify_message(title, body)
    if not event_type:
        return None

    players_seen: Dict[int, str] = {}
    for name, pid in RE_PLAYER_TAG.findall(raw):
        players_seen[int(pid)] = name.strip()

    teams_seen: Dict[int, str] = {}
    for name, tid in RE_TEAM_TAG.findall(raw):
        teams_seen[int(tid)] = name.strip()

    clean_body = _clean_ootp_tags(body)
    event_date = extract_date_from_text(clean_body)
    season = int(event_date[:4]) if event_date else None

    return ParsedMessage(
        message_id=msg_id,
        event_type=event_type,
        title=title,
        body=body,
        clean_body=clean_body,
        players=list(players_seen.items()),
        teams=list(teams_seen.items()),
        event_date=event_date,
        season=season,
    )
