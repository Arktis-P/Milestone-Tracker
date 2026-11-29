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

RE_DATE_MDY = re.compile(r"\b(\d{1,2})/(\d{1,2})/(20\d{2}|19\d{2})\b")
RE_DATE_NAMED = re.compile(
    r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
    r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+"
    r"(\d{1,2})(?:st|nd|rd|th)?\s*,?\s*(20\d{2}|19\d{2})\b",
    re.IGNORECASE,
)


def extract_date_from_text(text: str) -> Optional[str]:
    """Extracts the first valid in-game date (YYYY-MM-DD) from an OOTP message body."""
    if not text:
        return None
    head = text[:900]
    m1 = RE_DATE_MDY.search(head)
    m2 = RE_DATE_NAMED.search(head)
    # Pick whichever appears earliest in the message (avoids picking future dates mentioned later)
    candidates = []
    if m1:
        candidates.append((m1.start(), "mdy", m1))
    if m2:
        candidates.append((m2.start(), "named", m2))
    candidates.sort(key=lambda x: x[0])

    for _, kind, m in candidates:
        try:
            if kind == "mdy":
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


def scan_message_date_anchors(msg_dir: Path) -> List[Tuple[int, str]]:
    """
    Scans all message*.txt files in msg_dir to build a monotonic list of
    (message_id, 'YYYY-MM-DD') date anchors for resolving undated OOTP messages.
    """
    if not msg_dir.exists():
        return []
    raw_anchors: List[Tuple[int, str]] = []
    for entry in msg_dir.iterdir():
        m_id = RE_MSG_ID.match(entry.name)
        if not m_id:
            continue
        mid = int(m_id.group(1))
        try:
            with entry.open("r", encoding="utf-8", errors="ignore") as f:
                head = f.read(900)
        except OSError:
            continue
        dt = extract_date_from_text(head)
        if dt:
            raw_anchors.append((mid, dt))
    raw_anchors.sort(key=lambda x: x[0])

    # Build anchors while tolerating OOTP ring-buffer wrap-around (where low message IDs
    # are overwritten by newer seasons, causing a large backward date jump > 30 days).
    # Only drop minor backward blips (e.g. an injury report mentioning a date 1-14 days earlier).
    monotonic: List[Tuple[int, str]] = []
    last_dt = ""
    for mid, dt in raw_anchors:
        if not last_dt or dt >= last_dt:
            monotonic.append((mid, dt))
            last_dt = dt
        else:
            try:
                gap_days = (date.fromisoformat(last_dt) - date.fromisoformat(dt)).days
            except ValueError:
                gap_days = 0
            if gap_days > 30:
                # Ring-buffer boundary: newer messages wrapped around to lower IDs
                monotonic.append((mid, dt))
                last_dt = dt
    return monotonic


def resolve_message_date(message_id: int, anchors: List[Tuple[int, str]]) -> Optional[str]:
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
    if lo == 0:
        return anchors[0][1]
    if lo >= len(anchors):
        return anchors[-1][1]
    prev_id, prev_dt = anchors[lo - 1]
    next_id, next_dt = anchors[lo]
    if prev_dt == next_dt:
        return prev_dt
    # If spanning a ring-buffer wrap-around boundary (prev_dt > next_dt), pick nearer anchor
    if prev_dt > next_dt:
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

# Ordered classification rules (most specific first)
CATEGORY_PATTERNS: List[Tuple[str, re.Pattern]] = [
    (
        "trade",
        re.compile(
            r"\b(Trade|Trades|Traded|Swap|Blockbuster|Deal Complete|Confirm Trade|Acquired|Sends .* to .* for)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "signing",
        re.compile(
            r"\b(Signs|Signed|Signing|Extension|Contract|Re-Signs|Agrees to|Agreement Reached|Deal Worth|Waiver Claim)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "championship",
        re.compile(
            r"\b(Win World Series|Wins World Series|Korean Series|League Championship Series|Division Series|Clinches|Pennant|Move on to World Series|Sweep Playoff)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "award",
        re.compile(
            r"\b(Most Valuable Player|\bMVP\b|Cy Young|Rookie of the Year|Newcomer of the Year|Great Glove|Glove Wizard|Gold Glove|Platinum Stick|Silver Slugger|Player of the Week|Batter of the Month|Pitcher of the Month|Reliever of the Year|Pitcher of the Year|Outstanding Pitcher|Hall of Fame|All-Star Fan Voting Final Results|All-Star Game|All-Stars)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "injury",
        re.compile(
            r"\b(Injury|Injured|Season-Ending|Day-to-Day|Out \d|IL|Disabled List|Surgery|Torn|Fracture|Sprain|Strain|Concussion)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "retirement",
        re.compile(r"\b(Retire|Retiring|Retires|Retirement)\b", re.IGNORECASE),
    ),
    (
        "milestone",
        re.compile(
            r"\b(Milestone|Hits for Cycle|Cycle|No-Hitter|Perfect Game|Shutout|3,000|2,000|500th|400th|300th|200th|100th)\b",
            re.IGNORECASE,
        ),
    ),
]

# Skip noisy routine messages that clutter the chronicle
RE_IGNORE_TITLE = re.compile(
    r"^(Weekly Team Power Rankings|BNN Top 100 Prospects|BNN Stats:|Minor League|Owner Goals|Scouting|Draft Pool)|"
    r"(Hall of Fame Voting Begins|Visit White House|Winter Meetings End|The Offseason Begins|Enters Free Agency Market|"
    r"Tournament Round ends|All-Star Fan Voting Update|All-Star Game Voting Begins|All-Star Game Rosters Have Been Announced|"
    r"All-Star Prospects Game|Midseason Classic)",
    re.IGNORECASE,
)


def classify_message(title: str, body: str) -> Optional[str]:
    if RE_IGNORE_TITLE.search(title):
        return None
    # Check title first for high precision
    for cat, pat in CATEGORY_PATTERNS:
        if pat.search(title):
            # Ignore trade rumors ("Talking Trade")
            if cat == "trade" and re.search(r"Talking Trade|Rumor|Shopping|Interested", title, re.IGNORECASE):
                return None
            return cat
    # Fallback to first 300 chars of body for championships / trades / signings / awards
    snippet = body[:350]
    for cat, pat in CATEGORY_PATTERNS[:6]:
        if pat.search(snippet):
            if cat == "trade" and re.search(r"rumor|talking|interested|shopping", snippet, re.IGNORECASE):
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
