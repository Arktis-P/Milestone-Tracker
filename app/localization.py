import csv
import io
import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import APP_DATA_DIR, BUNDLED_DATA_DIR

CURATED_JSON_PATH = APP_DATA_DIR / "curated_localization.json"
UNLOCALIZED_JSON_PATH = APP_DATA_DIR / "unlocalized_names.json"
UNLOCALIZED_CSV_PATH = APP_DATA_DIR / "unlocalized_names.csv"
OOTP_REF_DIR = APP_DATA_DIR / "ootp_ref"
BUNDLED_OOTP_REF_DIR = BUNDLED_DATA_DIR / "ootp_ref"


def _ensure_curated_seeded() -> None:
    """In frozen/AppData installs, copy bundled curated_localization.json on first run."""
    if CURATED_JSON_PATH.exists():
        return
    bundled = BUNDLED_DATA_DIR / "curated_localization.json"
    if bundled.exists() and bundled.resolve() != CURATED_JSON_PATH.resolve():
        try:
            CURATED_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bundled, CURATED_JSON_PATH)
        except Exception:
            pass


def _resolve_ootp_ref_file(filename: str) -> Path:
    """Prefer user-overridden ref file in APP_DATA_DIR, else fall back to bundled ref file."""
    user_path = OOTP_REF_DIR / filename
    if user_path.exists():
        return user_path
    return BUNDLED_OOTP_REF_DIR / filename


_ensure_curated_seeded()
_CURATED_CACHE: Optional[Dict[str, Dict[str, str]]] = None
_CURATED_RAW_CACHE: Optional[Dict[str, Dict[str, str]]] = None
_OOTP_INJURIES_CACHE: Optional[Dict[str, Any]] = None
_OOTP_INJURY_TERMS_SORTED: Optional[List[Tuple[str, str]]] = None
_OOTP_OFF_FIELD_SORTED: Optional[List[Tuple[str, str]]] = None
_OOTP_NICKNAMES_CACHE: Optional[Dict[str, str]] = None
_OOTP_NAMES_CACHE: Optional[Dict[str, Dict[str, str]]] = None
_RE_HANGUL = re.compile(r"[가-힣]")


def _load_ootp_injuries() -> Dict[str, Any]:
    global _OOTP_INJURIES_CACHE, _OOTP_INJURY_TERMS_SORTED, _OOTP_OFF_FIELD_SORTED
    if _OOTP_INJURIES_CACHE is not None:
        return _OOTP_INJURIES_CACHE
    path = _resolve_ootp_ref_file("injuries_kr.json")
    data: Dict[str, Any] = {"diagnosis": {}, "phrase": {}, "off_field": {}}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    _OOTP_INJURIES_CACHE = data
    # Combine diagnosis + phrase terms sorted longest-first for high-precision body matching
    merged: Dict[str, str] = {}
    for k, v in (data.get("phrase") or {}).items():
        if k and v:
            merged[k.lower()] = v
    for k, v in (data.get("diagnosis") or {}).items():
        if k and v:
            merged[k.lower()] = v
    _OOTP_INJURY_TERMS_SORTED = sorted(merged.items(), key=lambda kv: -len(kv[0]))
    _OOTP_OFF_FIELD_SORTED = sorted(
        ((k.lower(), v) for k, v in (data.get("off_field") or {}).items() if k and v),
        key=lambda kv: -len(kv[0]),
    )
    return data


def localize_injury_phrase(text: str) -> Optional[str]:
    """Maps an English OOTP injury diagnosis or descriptive phrase to official Korean."""
    s = re.sub(r"\s+", " ", (text or "").strip()).rstrip(".,;!?")
    if not s:
        return None
    if contains_hangul(s):
        return s
    data = _load_ootp_injuries()
    low = s.lower()
    diag_map = data.get("diagnosis") or {}
    phrase_map = data.get("phrase") or {}
    if low in diag_map:
        return diag_map[low]
    if low in phrase_map:
        return phrase_map[low]
    for art in ("a ", "an ", "the ", "his "):
        if low.startswith(art):
            bare = low[len(art):].strip()
            if bare in diag_map:
                return diag_map[bare]
            if bare in phrase_map:
                return phrase_map[bare]
    # Substring longest-match fallback inside extracted clause
    for en_term, ko_term in (_OOTP_INJURY_TERMS_SORTED or []):
        if len(en_term) >= 4 and re.search(rf"(?<![a-z]){re.escape(en_term)}(?![a-z])", low):
            return ko_term
    return None


def extract_and_localize_injury(body: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Scans an English OOTP injury news body against the official OOTP 27 injury dictionary.
    Returns (korean_diagnosis, korean_off_field_cause).
    """
    if not body:
        return None, None
    _load_ootp_injuries()
    head = body[:1200].lower()
    diag_ko: Optional[str] = None
    for en_term, ko_term in (_OOTP_INJURY_TERMS_SORTED or []):
        if len(en_term) < 4:
            continue
        if en_term in head and re.search(rf"(?<![a-z]){re.escape(en_term)}(?![a-z])", head):
            diag_ko = ko_term
            break
    off_ko: Optional[str] = None
    for en_ev, ko_ev in (_OOTP_OFF_FIELD_SORTED or []):
        if en_ev in head:
            off_ko = ko_ev
            break
    return diag_ko, off_ko


def _load_ootp_nicknames() -> Dict[str, str]:
    global _OOTP_NICKNAMES_CACHE
    if _OOTP_NICKNAMES_CACHE is not None:
        return _OOTP_NICKNAMES_CACHE
    path = _resolve_ootp_ref_file("team_nicknames_kr.json")
    data: Dict[str, str] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    _OOTP_NICKNAMES_CACHE = data
    return data


def _load_ootp_names() -> Dict[str, Dict[str, str]]:
    global _OOTP_NAMES_CACHE
    if _OOTP_NAMES_CACHE is not None:
        return _OOTP_NAMES_CACHE
    path = _resolve_ootp_ref_file("names_kr.json")
    data: Dict[str, Dict[str, str]] = {"first": {}, "last": {}}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
    _OOTP_NAMES_CACHE = data
    return data


_RE_SINGLE_INITIAL = re.compile(r"^[A-Za-z]\.$")
_RE_DOUBLE_INITIAL_DOT = re.compile(r"^[A-Za-z]\.[A-Za-z]\.$")
_RE_DOUBLE_INITIAL_CAPS = re.compile(r"^[A-Z]{2}$")


def _clean_player_name_for_lookup(name: str) -> str:
    """Strips OOTP special markers like '^' and normalizes whitespace."""
    cleaned = (name or "").replace("^", "")
    return re.sub(r"\s+", " ", cleaned).strip()


def _localize_player_via_ootp_names(english_name: str) -> Optional[str]:
    """Translates an unregistered player name using OOTP 27's official names.xml KR dictionary."""
    names = _load_ootp_names()
    first_map = names.get("first") or {}
    last_map = names.get("last") or {}
    if not first_map or not last_map:
        return None
    cleaned = _clean_player_name_for_lookup(english_name)
    parts = cleaned.split()
    if len(parts) < 2 or len(parts) > 4:
        return None
    suffix_ko = ""
    if parts[-1].rstrip(".").lower() in ("jr", "sr", "ii", "iii", "iv"):
        suf = parts.pop().rstrip(".")
        suffix_ko = " 주니어" if suf.lower() == "jr" else (" 시니어" if suf.lower() == "sr" else f" {suf.upper()}")
    if len(parts) < 2:
        return None

    first_raw = parts[0]
    first_en = first_raw.lower()
    last_en = " ".join(parts[1:]).lower()

    ko_last = last_map.get(last_en)
    if not ko_last and len(parts) == 3:
        # Handle 2-part surname or middle name (e.g. "De La Cruz" or "Jose Luis Acevedo")
        ko_mid = first_map.get(parts[1].lower()) or last_map.get(parts[1].lower())
        ko_l2 = last_map.get(parts[2].lower())
        if ko_mid and ko_l2:
            ko_last = f"{ko_mid} {ko_l2}"

    if not ko_last or not contains_hangul(ko_last):
        return None

    # 1) Single-letter abbreviation (e.g. "K. Garwood", "A. Rodriguez"):
    #    Never map "k." -> "케이."; preserve clean initial "K." + Korean surname.
    if _RE_SINGLE_INITIAL.match(first_raw):
        return f"{first_raw[0].upper()}. {ko_last}{suffix_ko}".strip()

    # 2) Two-letter initial given names (e.g. "A.J. Block", "C.J. Graham", "AJ Colarusso", "LJ Mercurius"):
    #    Preserve uppercase initials + Korean surname.
    if _RE_DOUBLE_INITIAL_DOT.match(first_raw):
        init_norm = f"{first_raw[0].upper()}.{first_raw[2].upper()}."
        return f"{init_norm} {ko_last}{suffix_ko}".strip()
    if _RE_DOUBLE_INITIAL_CAPS.match(first_raw):
        return f"{first_raw} {ko_last}{suffix_ko}".strip()

    ko_first = first_map.get(first_en)
    if ko_first and contains_hangul(ko_first):
        return f"{ko_first} {ko_last}{suffix_ko}".strip()
    return None


def _localize_team_via_ootp_nicknames(english_name: str) -> Optional[str]:
    """Translates an unregistered team name if its nickname is in OOTP's team_nick_names.xml."""
    nicks = _load_ootp_nicknames()
    if not nicks:
        return None
    low = english_name.strip().lower()
    if low in nicks:
        return nicks[low]
    return None


def contains_hangul(text: str) -> bool:
    return bool(text and _RE_HANGUL.search(text))


def reload_curated_cache() -> Dict[str, Dict[str, str]]:
    global _CURATED_CACHE, _CURATED_RAW_CACHE
    _CURATED_CACHE = None
    _CURATED_RAW_CACHE = None
    return _load_curated_json()


def _load_curated_json() -> Dict[str, Dict[str, str]]:
    global _CURATED_CACHE
    if _CURATED_CACHE is not None:
        return _CURATED_CACHE
    result: Dict[str, Dict[str, str]] = {"league": {}, "team": {}, "ballpark": {}, "player": {}}
    if CURATED_JSON_PATH.exists():
        try:
            raw = json.loads(CURATED_JSON_PATH.read_text(encoding="utf-8"))
            for key, etype in (("leagues", "league"), ("teams", "team"), ("ballparks", "ballpark"), ("players", "player")):
                for en, ko in (raw.get(key) or {}).items():
                    if en and ko:
                        result[etype][en.strip().lower()] = ko.strip()
        except Exception:
            pass
    _CURATED_CACHE = result
    return result


def load_curated_raw_dict() -> Dict[str, Dict[str, str]]:
    """
    Returns original-case English -> Korean mapping dicts across curated_localization.json
    and built-in curated dictionaries, keyed by entity_type ('league', 'team', 'ballpark', 'player').
    """
    global _CURATED_RAW_CACHE
    if _CURATED_RAW_CACHE is not None:
        return _CURATED_RAW_CACHE

    result: Dict[str, Dict[str, str]] = {"league": {}, "team": {}, "ballpark": {}, "player": {}}
    seen_lower: Dict[str, Dict[str, str]] = {"league": {}, "team": {}, "ballpark": {}, "player": {}}

    def _put(etype: str, en: str, ko: str, overwrite: bool = False) -> None:
        en_s = (en or "").strip()
        ko_s = (ko or "").strip()
        if not en_s or not ko_s:
            return
        low = en_s.lower()
        existing_key = seen_lower[etype].get(low)
        if existing_key is not None:
            if overwrite:
                result[etype][existing_key] = ko_s
            return
        seen_lower[etype][low] = en_s
        result[etype][en_s] = ko_s

    # 1. Load curated_localization.json first (preserves proper English casing)
    if CURATED_JSON_PATH.exists():
        try:
            raw = json.loads(CURATED_JSON_PATH.read_text(encoding="utf-8"))
            for key, etype in (("leagues", "league"), ("teams", "team"), ("ballparks", "ballpark"), ("players", "player")):
                for en, ko in (raw.get(key) or {}).items():
                    _put(etype, en, ko, overwrite=True)
        except Exception:
            pass

    # 2. Fill in any built-in curated entries not already in JSON
    for en, ko in CURATED_TEAMS.items():
        _put("team", en, ko, overwrite=False)
    for src_dict in (CURATED_KR_PLAYERS, CURATED_JP_PLAYERS, CURATED_WESTERN_PLAYERS):
        for en, ko in src_dict.items():
            title_en = " ".join(w.capitalize() if not w.endswith(".") else w.capitalize() for w in en.split())
            _put("player", title_en, ko, overwrite=False)

    _CURATED_RAW_CACHE = result
    return result

# ---------- Curated Team Names (MLB + KBO + Expansion) ----------
CURATED_TEAMS: Dict[str, str] = {
    # MLB 30
    "Arizona Diamondbacks": "애리조나 다이아몬드백스",
    "Atlanta Braves": "애틀랜타 브레이브스",
    "Baltimore Orioles": "볼티모어 오리올스",
    "Boston Red Sox": "보스턴 레드삭스",
    "Chicago Cubs": "시카고 컵스",
    "Chicago White Sox": "시카고 화이트삭스",
    "Cincinnati Reds": "신시내티 레즈",
    "Cleveland Guardians": "클리블랜드 가디언스",
    "Colorado Rockies": "콜로라도 로키스",
    "Detroit Tigers": "디트로이트 타이거스",
    "Houston Astros": "휴스턴 애스트로스",
    "Kansas City Royals": "캔자스시티 로열스",
    "Los Angeles Angels": "LA 에인절스",
    "Los Angeles Dodgers": "LA 다저스",
    "Miami Marlins": "마이애미 말린스",
    "Milwaukee Brewers": "밀워키 브루어스",
    "Minnesota Twins": "미네소타 트윈스",
    "New York Mets": "뉴욕 메츠",
    "New York Yankees": "뉴욕 양키스",
    "Athletics": "애슬레틱스",
    "Oakland Athletics": "오클랜드 애슬레틱스",
    "Sacramento Athletics": "새크라멘토 애슬레틱스",
    "Las Vegas Athletics": "라스베이거스 애슬레틱스",
    "Philadelphia Phillies": "필라델피아 필리스",
    "Pittsburgh Pirates": "피츠버그 파이리츠",
    "San Diego Padres": "샌디에이고 파드리스",
    "San Francisco Giants": "샌프란시스코 자이언츠",
    "Seattle Mariners": "시애틀 매리너스",
    "St. Louis Cardinals": "세인트루이스 카디널스",
    "Tampa Bay Rays": "탬파베이 레이스",
    "Texas Rangers": "텍사스 레인저스",
    "Toronto Blue Jays": "토론토 블루제이스",
    "Washington Nationals": "워싱턴 내셔널스",
    # Common Expansion Teams
    "Charlotte River Bats": "샬럿 리버 배츠",
    "Columbus Crosscutters": "콜럼버스 크로스커터스",
    "Nashville Stars": "내슈빌 스타스",
    "Portland Mavericks": "포틀랜드 매버릭스",
    "Montreal Expos": "몬트리올 엑스포스",
    "Salt Lake Bees": "솔트레이크 비스",
    # KBO 10
    "LG Twins": "LG 트윈스",
    "KIA Tigers": "KIA 타이거즈",
    "Samsung Lions": "삼성 라이온즈",
    "Doosan Bears": "두산 베어스",
    "KT Wiz": "KT 위즈",
    "SSG Landers": "SSG 랜더스",
    "Lotte Giants": "롯데 자이언츠",
    "Hanwha Eagles": "한화 이글스",
    "NC Dinos": "NC 다이노스",
    "Kiwoom Heroes": "키움 히어로즈",
}

# ---------- Curated Korean Players (Surname-first, no space) ----------
CURATED_KR_PLAYERS: Dict[str, str] = {
    "ha-seong kim": "김하성",
    "jung hoo lee": "이정후",
    "jung-hoo lee": "이정후",
    "hye-seong kim": "김혜성",
    "hyeseong kim": "김혜성",
    "ji-hwan bae": "배지환",
    "jihwan bae": "배지환",
    "hyun jin ryu": "류현진",
    "hyun-jin ryu": "류현진",
    "shin-soo choo": "추신수",
    "ji-man choi": "최지만",
    "chan ho park": "박찬호",
    "byung-hyun kim": "김병현",
    "kwang hyun kim": "김광현",
    "kwang-hyun kim": "김광현",
    "seung-hwan oh": "오승환",
    "dae-ho lee": "이대호",
    "hyo-joon park": "박효준",
    "hoy park": "박효준",
    "woo-suk go": "고우석",
    "jun-seok shim": "심준석",
    "hyun-soo kim": "김현수",
    "jung ho kang": "강정호",
    "byung ho park": "박병호",
    "jae-gyun hwang": "황재균",
    "do-yeong kim": "김도영",
    "baek-ho kang": "강백호",
    "eui-ji yang": "양의지",
    "jeong choi": "최정",
    "tae-in won": "원태인",
    "dong-ju moon": "문동주",
    "seo-hyeon kim": "김서현",
    "hyeon-jong yang": "양현종",
    "won-jun choi": "최원준",
}

# ---------- Curated Japanese Players (Surname-first, with space) ----------
CURATED_JP_PLAYERS: Dict[str, str] = {
    "shohei ohtani": "오타니 쇼헤이",
    "shohei otani": "오타니 쇼헤이",
    "yoshinobu yamamoto": "야마모토 요시노부",
    "shota imanaga": "이마나가 쇼타",
    "yu darvish": "다르빗슈 유",
    "seiya suzuki": "스즈키 세이야",
    "masataka yoshida": "요시다 마사타카",
    "kodai senga": "센가 코다이",
    "yusei kikuchi": "기쿠치 유세이",
    "roki sasaki": "사사키 로키",
    "kenta maeda": "마에다 겐타",
    "yuki matsui": "마쓰이 유키",
    "munetaka murakami": "무라카미 무네타카",
    "kazuma okamoto": "오카모토 가즈마",
    "tatsuya imai": "이마이 다쓰야",
    "tomoyuki sugano": "스가노 도모유키",
    "shinnosuke ogasawara": "오가사와라 신노스케",
    "ichiro suzuki": "스즈키 이치로",
    "hideki matsui": "마쓰이 히데키",
    "masahiro tanaka": "다나카 마사히로",
    "hisashi iwakuma": "이와쿠마 히사시",
    "koji uehara": "우에하라 고지",
    "hiroki kuroda": "구로다 히로키",
    "shun yamaguchi": "야마구치 슌",
    "shintaro fujinami": "후지나미 신타로",
    "naoyuki uwasawa": "우와사와 나오유키",
}

# ---------- Curated Notable Western MLB Players ----------
CURATED_WESTERN_PLAYERS: Dict[str, str] = {
    "aaron judge": "애런 저지",
    "juan soto": "후안 소토",
    "mike trout": "마이크 트라우트",
    "mookie betts": "무키 베츠",
    "freddie freeman": "프레디 프리먼",
    "bryce harper": "브라이스 하퍼",
    "ronald acuna jr.": "로날드 아쿠냐 주니어",
    "bobby witt jr.": "바비 위트 주니어",
    "gunnar henderson": "거너 헨더슨",
    "paul skenes": "폴 스킨스",
    "tarik skubal": "타릭 스쿠발",
    "gerrit cole": "게릿 콜",
    "zack wheeler": "잭 휠러",
    "chris sale": "크리스 세일",
    "corbin burnes": "코빈 번스",
    "jacob degrom": "제이콥 디그롬",
    "jazz chisholm jr.": "재즈 치좀 주니어",
    "cody bellinger": "코디 벨린저",
    "will smith": "윌 스미스",
    "carlos rodon": "카를로스 로돈",
    "yordan alvarez": "요르단 알바레스",
    "jose ramirez": "호세 라미레스",
    "francisco lindor": "프란시스코 린도어",
    "corey seager": "코리 시거",
    "fernando tatis jr.": "페르난도 타티스 주니어",
    "manny machado": "매니 마차도",
    "vladimir guerrero jr.": "블라디미르 게레로 주니어",
    "kyle tucker": "카일 터커",
    "julio rodriguez": "훌리오 로드리게스",
    "elly de la cruz": "엘리 데 라 크루즈",
    "jackson chourio": "잭슨 츄리오",
    "corbin carroll": "코빈 캐롤",
    "rafael devers": "라파엘 데버스",
    "pete alonso": "피트 알론소",
    "matt olson": "맷 올슨",
    "austin riley": "오스틴 라일리",
    "trea turner": "트레이 터너",
    "kyle schwarber": "카일 슈와버",
    "jose altuve": "호세 알투베",
    "alex bregman": "알렉스 브레그먼",
    "marcus semien": "마커스 세미엔",
    "adley rutschman": "애들리 러치맨",
    "garrett crochet": "개럿 크로셰",
    "spencer strider": "스펜서 스트라이더",
    "logan webb": "로건 웹",
    "dylan cease": "딜런 시즈",
    "blake snell": "블레이크 스넬",
    "max fried": "맥스 프리드",
    "hunter brown": "헌터 브라운",
    "bryan woo": "브라이언 우",
    "ben rice": "벤 라이스",
    "roman anthony": "로만 앤서니",
    "jarren duran": "재런 듀란",
    "luis gil": "루이스 힐",
    "john smoltz": "존 스몰츠",
}

# ---------- Korean Surname & Syllable Tables ----------
KR_SURNAMES: Dict[str, str] = {
    "kim": "김", "lee": "이", "yi": "이", "rhee": "이", "park": "박", "bak": "박",
    "choi": "최", "choe": "최", "jung": "정", "jeong": "정", "chung": "정",
    "kang": "강", "gang": "강", "cho": "조", "jo": "조", "yoon": "윤", "yun": "윤",
    "jang": "장", "chang": "장", "lim": "임", "im": "임", "han": "한", "oh": "오",
    "seo": "서", "suh": "서", "shin": "신", "sin": "신", "kwon": "권", "gwon": "권",
    "hwang": "황", "ahn": "안", "an": "안", "song": "송", "ryu": "류", "yoo": "유",
    "yu": "유", "hong": "홍", "jeon": "전", "jun": "전", "go": "고", "ko": "고",
    "moon": "문", "mun": "문", "yang": "양", "son": "손", "bae": "배", "baek": "백",
    "heo": "허", "hur": "허", "nam": "남", "sim": "심", "shim": "심", "noh": "노",
    "no": "노", "ha": "하", "kwak": "곽", "gwak": "곽", "sung": "성", "seong": "성",
    "cha": "차", "joo": "주", "ju": "주", "woo": "우", "koo": "구", "gu": "구",
    "min": "민", "jin": "진", "won": "원", "eom": "엄", "chae": "채", "byun": "변",
    "choo": "추", "chu": "추",
}

KR_SYLLABLE_MAP: Dict[str, str] = {
    "ha": "하", "seong": "성", "sung": "성", "jung": "정", "jeong": "정", "hoo": "후", "hu": "후",
    "hye": "혜", "ji": "지", "hwan": "환", "hyun": "현", "hyeon": "현", "jin": "진",
    "shin": "신", "soo": "수", "su": "수", "man": "만", "chan": "찬", "ho": "호",
    "byung": "병", "byeong": "병", "kwang": "광", "seung": "승", "dae": "대",
    "hyo": "효", "joon": "준", "jun": "준", "woo": "우", "suk": "석", "seok": "석",
    "min": "민", "jae": "재", "gyun": "균", "do": "도", "yeong": "영", "young": "영",
    "baek": "백", "eui": "의", "tae": "태", "in": "인", "dong": "동", "ju": "주", "joo": "주",
    "seo": "서", "jong": "종", "won": "원", "kyu": "규", "gyu": "규", "bin": "빈",
    "hoon": "훈", "hun": "훈", "hee": "희", "sang": "상", "kyung": "경", "gyeong": "경",
    "chul": "철", "cheol": "철", "sik": "식", "shik": "식", "ki": "기", "gi": "기",
    "yong": "용", "beom": "범", "bum": "범", "il": "일", "wook": "욱", "uk": "욱",
    "geun": "근", "gun": "근", "han": "한", "yeol": "열", "yul": "율", "eun": "은",
    "a": "아", "yeon": "연", "yun": "윤", "yoon": "윤", "sol": "솔", "rim": "림",
    "na": "나", "ra": "라", "ri": "리", "mi": "미", "bo": "보", "so": "소", "yo": "요",
}

# ---------- Japanese Surname & Romaji Tables ----------
JP_SURNAMES = {
    "ohtani", "otani", "yamamoto", "imanaga", "suzuki", "yoshida", "senga", "kikuchi",
    "sasaki", "maeda", "matsui", "murakami", "okamoto", "tanaka", "sato", "takahashi",
    "watanabe", "ito", "nakamura", "kobayashi", "kato", "yamada", "yamaguchi", "matsumoto",
    "inoue", "kimura", "hayashi", "shimizu", "yamazaki", "mori", "abe", "ikeda",
    "hashimoto", "ishikawa", "ogawa", "fujita", "okada", "hasegawa", "murata", "kondo",
    "sakamoto", "endo", "aoki", "fujii", "nishimura", "fukuda", "ota", "miura",
    "fujiwara", "matsuda", "nakagawa", "nakano", "harada", "ono", "tamura", "takeuchi",
    "kaneko", "wada", "nakayama", "ishida", "ueda", "morita", "hara", "shibata",
    "sakai", "kudo", "yokoyama", "miyazaki", "miyamoto", "uchida", "takagi", "ando",
    "taniguchi", "ohno", "maruyama", "imai", "takada", "fujimoto", "takeda", "sugano",
    "ogasawara", "fujinami", "uwasawa", "iwakuma", "uehara", "kuroda", "darvish",
}

ROMAJI_KANA: Dict[str, str] = {
    "sha": "샤", "shu": "슈", "sho": "쇼", "cha": "차", "chu": "추", "cho": "초",
    "ja": "자", "ju": "주", "jo": "조", "kya": "캬", "kyu": "큐", "kyo": "쿄",
    "gya": "갸", "gyu": "규", "gyo": "교", "nya": "냐", "nyu": "뉴", "nyo": "뇨",
    "hya": "햐", "hyu": "휴", "hyo": "효", "bya": "뱌", "byu": "뷰", "byo": "뵤",
    "pya": "퍄", "pyu": "퓨", "pyo": "표", "mya": "먀", "myu": "뮤", "myo": "묘",
    "rya": "랴", "ryu": "류", "ryo": "료", "tsu": "쓰", "shi": "시", "chi": "치",
    "ka": "카", "ki": "키", "ku": "쿠", "ke": "케", "ko": "코",
    "ga": "가", "gi": "기", "gu": "구", "ge": "게", "go": "고",
    "sa": "사", "su": "스", "se": "세", "so": "소",
    "za": "자", "zi": "지", "ji": "지", "zu": "즈", "ze": "제", "zo": "조",
    "ta": "타", "ti": "티", "tu": "투", "te": "테", "to": "토",
    "da": "다", "di": "디", "du": "두", "de": "데", "do": "도",
    "na": "나", "ni": "니", "nu": "누", "ne": "네", "no": "노",
    "ha": "하", "hi": "히", "fu": "후", "hu": "후", "he": "헤", "ho": "호",
    "ba": "바", "bi": "비", "bu": "부", "be": "베", "bo": "보",
    "pa": "파", "pi": "피", "pu": "푸", "pe": "페", "po": "포",
    "ma": "마", "mi": "미", "mu": "무", "me": "메", "mo": "모",
    "ya": "야", "yu": "유", "yo": "요",
    "ra": "라", "ri": "리", "ru": "루", "re": "레", "ro": "로",
    "wa": "와", "wo": "오",
    "a": "아", "i": "이", "u": "우", "e": "에", "o": "오",
}


def _romaji_to_hangul(word: str) -> str:
    w = word.lower().replace("oh", "o").replace("ou", "o")
    out = []
    i = 0
    n = len(w)
    while i < n:
        # Handle 'n' coda before consonant or end
        if w[i] == "n" and (i + 1 == n or w[i + 1] not in "aeiouy"):
            if out:
                # Attach ㄴ batchim if possible
                code = ord(out[-1]) - 0xAC00
                if 0 <= code < 11172 and code % 28 == 0:
                    out[-1] = chr(0xAC00 + code + 4)
                    i += 1
                    continue
            out.append("은")
            i += 1
            continue
        # Double consonant (sokuon)
        if i + 1 < n and w[i] == w[i + 1] and w[i] not in "aeiou":
            i += 1
            continue
        matched = False
        for length in (3, 2, 1):
            chunk = w[i : i + length]
            if chunk in ROMAJI_KANA:
                out.append(ROMAJI_KANA[chunk])
                i += length
                matched = True
                break
        if not matched:
            i += 1
    return "".join(out) or word


# ---------- Simple Phonetic English -> Hangul Fallback ----------
COMMON_EN_WORDS: Dict[str, str] = {
    "jr.": "주니어", "jr": "주니어", "sr.": "시니어", "sr": "시니어",
    "ii": "2세", "iii": "3세", "iv": "4세",
    "john": "존", "james": "제임스", "michael": "마이클", "mike": "마이크",
    "david": "데이비드", "chris": "크리스", "christopher": "크리스토퍼",
    "matt": "맷", "matthew": "매튜", "josh": "조시", "joshua": "조슈아",
    "ryan": "라이언", "tyler": "타일러", "brandon": "브랜든", "justin": "저스틴",
    "kevin": "케빈", "brian": "브라이언", "bryan": "브라이언", "jason": "제이슨",
    "andrew": "앤드류", "daniel": "대니얼", "joseph": "조셉", "joe": "조",
    "jose": "호세", "carlos": "카를로스", "luis": "루이스", "juan": "후안",
    "miguel": "미겔", "rafael": "라파엘", "eduardo": "에두아르도", "antonio": "안토니오",
    "fernando": "페르난도", "pedro": "페드로", "jorge": "호르헤", "angel": "앙헬",
    "victor": "빅터", "hector": "헥터", "oscar": "오스카", "jesus": "헤수스",
    "ramon": "라몬", "francisco": "프란시스코", "javier": "하비에르", "diego": "디에고",
    "alex": "알렉스", "alexander": "알렉산더", "nick": "닉", "nicholas": "니콜라스",
    "kyle": "카일", "eric": "에릭", "adam": "애덤", "aaron": "애런",
    "sean": "션", "shane": "셰인", "ben": "벤", "benjamin": "벤저민",
    "sam": "샘", "samuel": "새뮤얼", "max": "맥스", "luke": "루크",
    "lucas": "루카스", "logan": "로건", "hunter": "헌터", "cole": "콜",
    "jake": "제이크", "jacob": "제이콥", "zach": "잭", "zack": "잭", "jack": "잭",
    "jackson": "잭슨", "will": "윌", "william": "윌리엄", "austin": "오스틴",
    "dylan": "딜런", "jordan": "조던", "trevor": "트레버", "cody": "코디",
    "spencer": "스펜서", "blake": "블레이크", "tanner": "태너", "garrett": "개럿",
    "grant": "그랜트", "drew": "드류", "chad": "채드", "paul": "폴",
    "mark": "마크", "scott": "스콧", "steve": "스티브", "steven": "스티븐",
    "jeff": "제프", "greg": "그렉", "tim": "팀", "tom": "톰", "tommy": "토미",
    "tony": "토니", "dan": "댄", "danny": "대니", "bobby": "바비", "bob": "밥",
    "billy": "빌리", "bill": "빌", "eddie": "에디", "frank": "프랭크",
    "george": "조지", "henry": "헨리", "charlie": "찰리", "charles": "찰스",
    "smith": "스미스", "johnson": "존슨", "williams": "윌리엄스", "brown": "브라운",
    "jones": "존스", "garcia": "가르시아", "miller": "밀러", "davis": "데이비스",
    "rodriguez": "로드리게스", "martinez": "마르티네스", "hernandez": "에르난데스",
    "lopez": "로페스", "gonzalez": "곤살레스", "wilson": "윌슨", "anderson": "앤더슨",
    "thomas": "토마스", "taylor": "테일러", "moore": "무어", "martin": "마틴",
    "perez": "페레스", "thompson": "톰슨", "white": "화이트", "harris": "해리스",
    "sanchez": "산체스", "clark": "클라크", "ramirez": "라미레스", "lewis": "루이스",
    "robinson": "로빈슨", "walker": "워커", "young": "영", "allen": "앨런",
    "king": "킹", "wright": "라이트", "torres": "토레스", "hill": "힐",
    "flores": "플로레스", "green": "그린", "adams": "애덤스", "nelson": "넬슨",
    "baker": "베이커", "hall": "홀", "rivera": "리베라", "campbell": "캠벨",
    "mitchell": "미첼", "carter": "카터", "roberts": "로버츠", "gomez": "고메스",
    "diaz": "디아스", "cruz": "크루즈", "reyes": "레예스", "morales": "모랄레스",
    "ortiz": "오르티스", "castillo": "카스티요", "vargas": "바르가스", "jimenez": "히메네스",
    "mendoza": "멘도사", "alvarez": "알바레스", "romero": "로메로", "herrera": "에레라",
    "medina": "메디나", "aguilar": "아길라르", "guerrero": "게레로", "contreras": "콘트레라스",
    "de": "데", "la": "라", "del": "델", "van": "반", "mc": "맥",
}

_CHO = ["ㄱ", "ㄲ", "ㄴ", "ㄷ", "ㄸ", "ㄹ", "ㅁ", "ㅂ", "ㅃ", "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅉ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"]
_JUNG = ["ㅏ", "ㅐ", "ㅑ", "ㅒ", "ㅓ", "ㅔ", "ㅕ", "ㅖ", "ㅗ", "ㅘ", "ㅙ", "ㅚ", "ㅛ", "ㅜ", "ㅝ", "ㅞ", "ㅟ", "ㅠ", "ㅡ", "ㅢ", "ㅣ"]
_JONG = ["", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ", "ㄻ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅀ", "ㅁ", "ㅂ", "ㅄ", "ㅅ", "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ"]


def _compose(cho: str, jung: str, jong: str = "") -> str:
    return chr(0xAC00 + _CHO.index(cho) * 588 + _JUNG.index(jung) * 28 + _JONG.index(jong))


def _transliterate_en_word(word: str) -> str:
    clean = re.sub(r"[^a-zA-Z.]", "", word).lower()
    if not clean:
        return word
    if clean in COMMON_EN_WORDS:
        return COMMON_EN_WORDS[clean]
    if len(clean) == 2 and clean.endswith("."):
        return clean.upper()

    w = re.sub(r"[^a-z]", "", clean)
    if not w:
        return word
    # Quick digraph normalizations
    w = re.sub(r"tion$", "shun", w)
    w = re.sub(r"ck", "k", w)
    w = re.sub(r"ph", "f", w)
    w = re.sub(r"qu", "kw", w)
    if len(w) > 3 and w.endswith("e") and w[-2] not in "aeiou":
        w = w[:-1]

    onset_map = {
        "ch": "ㅊ", "sh": "ㅅ", "th": "ㅅ", "zh": "ㅈ",
        "b": "ㅂ", "c": "ㅋ", "d": "ㄷ", "f": "ㅍ", "g": "ㄱ",
        "h": "ㅎ", "j": "ㅈ", "k": "ㅋ", "l": "ㄹ", "m": "ㅁ",
        "n": "ㄴ", "p": "ㅍ", "r": "ㄹ", "s": "ㅅ", "t": "ㅌ",
        "v": "ㅂ", "w": "ㅇ", "x": "ㅋ", "y": "ㅇ", "z": "ㅈ",
    }
    vowel_map = {
        "oo": "ㅜ", "ee": "ㅣ", "ea": "ㅣ", "ai": "ㅔ", "ay": "ㅔ",
        "au": "ㅗ", "aw": "ㅗ", "ou": "ㅏ", "ow": "ㅗ", "oi": "ㅗ",
        "oy": "ㅗ", "ie": "ㅣ", "ei": "ㅔ", "eu": "ㅡ",
        "a": "ㅏ", "e": "ㅔ", "i": "ㅣ", "o": "ㅗ", "u": "ㅜ", "y": "ㅣ",
    }
    coda_map = {"n": "ㄴ", "m": "ㅁ", "l": "ㄹ", "k": "ㄱ", "t": "ㅅ", "p": "ㅂ", "ng": "ㅇ"}

    res = []
    i = 0
    n = len(w)
    while i < n:
        start_i = i
        # Read onset consonant
        cho = "ㅇ"
        if i + 2 <= n and w[i : i + 2] in ("ch", "sh", "th", "zh"):
            cho = onset_map[w[i : i + 2]]
            i += 2
        elif w[i] in onset_map:
            ch = w[i]
            # 'c' before e/i/y -> ㅅ
            if ch == "c" and i + 1 < n and w[i + 1] in "eiy":
                cho = "ㅅ"
            else:
                cho = onset_map[ch]
            i += 1

        # Read vowel
        jung = None
        if i + 2 <= n and w[i : i + 2] in vowel_map:
            jung = vowel_map[w[i : i + 2]]
            i += 2
        elif i < n and w[i] in vowel_map:
            jung = vowel_map[w[i]]
            i += 1

        if jung is None:
            if cho != "ㅇ":
                res.append(_compose(cho, "ㅡ"))
            if i == start_i:
                i += 1
            continue

        # Check coda consonant (if followed by another consonant or end of word)
        jong = ""
        if i + 2 <= n and w[i : i + 2] == "ng" and (i + 2 == n or w[i + 2] not in "aeiouy"):
            jong = "ㅇ"
            i += 2
        elif i < n and w[i] in coda_map and (i + 1 == n or w[i + 1] not in "aeiouy"):
            jong = coda_map[w[i]]
            i += 1

        res.append(_compose(cho, jung, jong))

    return "".join(res) or word


def _try_korean_player(english_name: str) -> Optional[str]:
    parts = english_name.strip().split()
    if len(parts) < 2:
        return None
    surname_en = parts[-1].lower().strip(".")
    if surname_en not in KR_SURNAMES:
        return None
    given_raw = " ".join(parts[:-1]).lower()
    # Require hyphenated given name (Ha-Seong) OR two short Korean syllables (Jung Hoo)
    if "-" in given_raw:
        syls = [s for s in given_raw.split("-") if s]
    elif len(parts) == 3:
        syls = [parts[0].lower(), parts[1].lower()]
    else:
        return None
    if not (1 <= len(syls) <= 2):
        return None
    if all(s in KR_SYLLABLE_MAP for s in syls):
        return KR_SURNAMES[surname_en] + "".join(KR_SYLLABLE_MAP[s] for s in syls)
    return None


def _try_japanese_player(english_name: str) -> Optional[str]:
    parts = english_name.strip().split()
    if len(parts) != 2:
        return None
    first_en, last_en = parts[0].lower(), parts[1].lower()
    if last_en in JP_SURNAMES:
        return f"{_romaji_to_hangul(last_en)} {_romaji_to_hangul(first_en)}"
    return None


def _lookup_curated_key(d: Dict[str, str], low: str) -> Optional[str]:
    candidates = [low]
    if "^" in low:
        clean = _clean_player_name_for_lookup(low)
        if clean and clean not in candidates:
            candidates.append(clean)
    for cand in candidates:
        if cand in d:
            return d[cand]
        # Defensive Jr/Sr period normalization (e.g. "ronald acuna jr" <-> "ronald acuna jr.")
        if cand.endswith(" jr") and (cand + ".") in d:
            return d[cand + "."]
        if cand.endswith(" jr.") and cand[:-1] in d:
            return d[cand[:-1]]
        if cand.endswith(" sr") and (cand + ".") in d:
            return d[cand + "."]
        if cand.endswith(" sr.") and cand[:-1] in d:
            return d[cand[:-1]]
    return None


def auto_localize_name_ex(entity_type: str, english_name: str) -> Tuple[str, str, str]:
    """
    Returns (korean_name, origin, source) where:
      - origin is 'league' | 'team' | 'ballpark' | 'kr' | 'jp' | 'western' | 'unregistered'
      - source is 'curated' (matched official dictionary) | 'auto' (unregistered; NO machine transliteration)
    Unregistered names return korean_name = '' so the app displays the original English name.
    """
    name = (english_name or "").strip()
    if not name:
        return "", "unregistered", "auto"

    # If the game itself already supplies a Korean name (Korean-language OOTP save),
    # treat the game's Korean spelling as default and never queue it as unlocalized.
    if contains_hangul(name):
        return name, "game_kr", "curated"

    low = name.lower()
    curated = _load_curated_json()
    ko_cur = _lookup_curated_key(curated.get(entity_type, {}), low)
    if ko_cur:
        if entity_type in ("league", "team", "ballpark"):
            return ko_cur, entity_type, "curated"
        # Infer player origin from Korean name formatting
        if " " not in ko_cur and 2 <= len(ko_cur) <= 4:
            return ko_cur, "kr", "curated"
        if low in CURATED_JP_PLAYERS or (len(name.split()) == 2 and name.split()[-1].lower() in JP_SURNAMES):
            return ko_cur, "jp", "curated"
        return ko_cur, "western", "curated"

    if entity_type == "league":
        return "", "unregistered", "auto"

    if entity_type == "team":
        if name in CURATED_TEAMS:
            return CURATED_TEAMS[name], "team", "curated"
        ko_nick = _localize_team_via_ootp_nicknames(name)
        if ko_nick:
            return ko_nick, "ootp_ref", "ootp_ref"
        return "", "unregistered", "auto"

    ko_kr = _lookup_curated_key(CURATED_KR_PLAYERS, low)
    if ko_kr:
        return ko_kr, "kr", "curated"
    ko_jp = _lookup_curated_key(CURATED_JP_PLAYERS, low)
    if ko_jp:
        return ko_jp, "jp", "curated"
    ko_w = _lookup_curated_key(CURATED_WESTERN_PLAYERS, low)
    if ko_w:
        return ko_w, "western", "curated"

    ko_ootp = _localize_player_via_ootp_names(name)
    if ko_ootp:
        return ko_ootp, "ootp_ref", "ootp_ref"

    # Never use mechanical transliteration; leave blank so English original name is shown
    return "", "unregistered", "auto"


def auto_localize_name(entity_type: str, english_name: str) -> Tuple[str, str]:
    """
    Returns (korean_name, origin). Unregistered names return ('', 'unregistered').
    """
    ko, origin, _ = auto_localize_name_ex(entity_type, english_name)
    return ko, origin


def build_unlocalized_csv(teams_list: List[Dict[str, Any]], players_list: List[Dict[str, Any]]) -> str:
    """Builds UTF-8 CSV text (with blank korean_name column) ready for Excel / text editing."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["entity_type", "english_name", "korean_name", "league", "team", "position", "player_id", "in_active_save"])
    for t in teams_list:
        writer.writerow([
            "team",
            t["english_name"],
            "",
            t.get("league", ""),
            "",
            "",
            t.get("team_id", ""),
            "1" if t.get("in_active_save") else "0",
        ])
    for p in players_list:
        writer.writerow([
            "player",
            p["english_name"],
            "",
            p.get("league", ""),
            p.get("team", ""),
            p.get("position", ""),
            p.get("player_id", ""),
            "1" if p.get("in_active_save") else "0",
        ])
    return buf.getvalue()


def export_unlocalized_queue(conn, save_id: Optional[int] = None) -> Dict[str, Any]:
    """
    Writes all unverified ('auto', non-manual) names into both:
      - `data/unlocalized_names.json`
      - `data/unlocalized_names.csv` (UTF-8 with BOM for Excel compatibility)
    """
    now_iso = datetime.now().isoformat(timespec="seconds")
    if save_id is None:
        row = conn.execute("SELECT id FROM saves WHERE is_active = 1 LIMIT 1").fetchone()
        save_id = row["id"] if row else None

    # Build active-save context maps for players & teams
    player_ctx: Dict[str, Dict[str, Any]] = {}
    team_ctx: Dict[str, Dict[str, Any]] = {}
    if save_id is not None:
        for r in conn.execute(
            """SELECT p.player_id, p.name, p.position, l.abbr AS league_abbr, t.name AS team_name
               FROM players p
               LEFT JOIN leagues l ON l.save_id = p.save_id AND l.league_id = p.league_id
               LEFT JOIN teams t ON t.save_id = p.save_id AND t.team_id = p.current_team_id
               WHERE p.save_id = ? AND p.name IS NOT NULL AND p.name != ''""",
            (save_id,),
        ):
            en = r["name"].strip()
            if en not in player_ctx:
                player_ctx[en] = {
                    "player_id": r["player_id"],
                    "league": r["league_abbr"] or "",
                    "team": r["team_name"] or "",
                    "position": r["position"] or "",
                }
        for r in conn.execute(
            """SELECT t.team_id, t.name, l.abbr AS league_abbr
               FROM teams t
               LEFT JOIN leagues l ON l.save_id = t.save_id AND l.league_id = t.league_id
               WHERE t.save_id = ? AND t.name IS NOT NULL AND t.name != ''""",
            (save_id,),
        ):
            en = r["name"].strip()
            if en not in team_ctx:
                team_ctx[en] = {
                    "team_id": r["team_id"],
                    "league": r["league_abbr"] or "",
                }

    teams_list: List[Dict[str, Any]] = []
    players_list: List[Dict[str, Any]] = []
    leagues_list: List[Dict[str, Any]] = []

    for r in conn.execute(
        """SELECT entity_type, english_name, korean_name, origin, first_seen_at, updated_at
           FROM localization_names
           WHERE is_manual = 0 AND source = 'auto'
           ORDER BY COALESCE(first_seen_at, updated_at) DESC, english_name ASC"""
    ):
        et = r["entity_type"]
        en = r["english_name"]
        entry: Dict[str, Any] = {
            "english_name": en,
            "korean_name": "",
            "first_seen_at": r["first_seen_at"] or r["updated_at"] or "",
        }
        if et == "player":
            ctx = player_ctx.get(en)
            entry["in_active_save"] = ctx is not None
            if ctx:
                entry.update(ctx)
            players_list.append(entry)
        elif et == "team":
            ctx = team_ctx.get(en)
            entry["in_active_save"] = ctx is not None
            if ctx:
                entry.update(ctx)
            teams_list.append(entry)
        elif et == "league":
            leagues_list.append(entry)

    # Sort active-save entries first
    players_list.sort(key=lambda x: (0 if x.get("in_active_save") else 1, x.get("league", ""), x["english_name"]))
    teams_list.sort(key=lambda x: (0 if x.get("in_active_save") else 1, x["english_name"]))

    active_players_cnt = sum(1 for x in players_list if x.get("in_active_save"))
    active_teams_cnt = sum(1 for x in teams_list if x.get("in_active_save"))

    payload = {
        "updated_at": now_iso,
        "total_unlocalized": len(players_list) + len(teams_list) + len(leagues_list),
        "active_save_unlocalized": active_players_cnt + active_teams_cnt,
        "counts": {
            "player": len(players_list),
            "player_active": active_players_cnt,
            "team": len(teams_list),
            "team_active": active_teams_cnt,
            "league": len(leagues_list),
        },
        "teams": teams_list,
        "players": players_list,
        "leagues": leagues_list,
    }
    try:
        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
        UNLOCALIZED_JSON_PATH.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        # Write UTF-8 with BOM CSV for active-save & all unlocalized entries
        csv_text = build_unlocalized_csv(teams_list, players_list)
        UNLOCALIZED_CSV_PATH.write_text(csv_text, encoding="utf-8-sig")
    except Exception:
        pass
    return payload


def merge_into_curated_json(entity_type: str, mappings: Dict[str, str]) -> int:
    """Merges verified English->Korean mappings into `data/curated_localization.json` and reloads cache."""
    key_map = {"league": "leagues", "team": "teams", "ballpark": "ballparks", "player": "players"}
    sec_key = key_map.get(entity_type)
    if not sec_key:
        return 0
    raw: Dict[str, Any] = {"updated_at": "", "leagues": {}, "teams": {}, "ballparks": {}, "players": {}}
    if CURATED_JSON_PATH.exists():
        try:
            raw = json.loads(CURATED_JSON_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    sec = raw.setdefault(sec_key, {})
    lower_to_key = {k.strip().lower(): k for k in sec.keys()}
    added = 0
    for en, ko in mappings.items():
        en_s = (en or "").strip()
        ko_s = (ko or "").strip()
        if en_s and ko_s:
            existing_k = lower_to_key.get(en_s.lower())
            target_k = existing_k if existing_k is not None else en_s
            if sec.get(target_k) != ko_s:
                sec[target_k] = ko_s
                lower_to_key[en_s.lower()] = target_k
                added += 1
    raw["updated_at"] = datetime.now().isoformat(timespec="seconds")
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    CURATED_JSON_PATH.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    reload_curated_cache()
    return added


def _has_hangul(s: str) -> bool:
    return bool(s and re.search(r"[가-힣]", s))


def _load_game_korean_player_names(conn) -> Dict[str, str]:
    """
    Build {english_name: game_korean_name} from players where the game itself
    recorded a Korean name in `short_name` (from Korean box scores).
    If multiple rows share the same English name, prefer the most recently synced
    / non-Latin-mixed Korean spelling.
    """
    game_ko: Dict[str, str] = {}
    for r in conn.execute(
        """SELECT name, short_name FROM players
           WHERE name IS NOT NULL AND name != ''
             AND short_name IS NOT NULL AND short_name != ''"""
    ):
        en = (r["name"] or "").strip()
        sn = (r["short_name"] or "").strip()
        if not en or not sn or _has_hangul(en) or not _has_hangul(sn):
            continue
        prev = game_ko.get(en)
        if not prev:
            game_ko[en] = sn
        elif re.search(r"[A-Za-z]", prev) and not re.search(r"[A-Za-z]", sn):
            # Prefer pure Hangul over partially-translated Latin+Hangul
            game_ko[en] = sn
    return game_ko


def sync_localization_from_db(conn) -> Dict[str, int]:
    """
    Collects all distinct team & player names across all saves into the global
    `localization_names` table, skipping rows already manually edited (`is_manual = 1`).
    Priority for Korean display names:
      1. manual (`is_manual = 1`) — user edits in Settings
      2. game (`source = 'game'`) — in-game Korean name observed in Korean box scores (`players.short_name`)
      3. curated (`source = 'curated'`) — bundled curated dictionary
      4. auto (`source = 'auto'`) — automatic fallback / unlocalized queue
    Updates `data/unlocalized_names.json`.
    """
    now_iso = datetime.now().isoformat(timespec="seconds")
    existing = {
        (r["entity_type"], r["english_name"]): (r["is_manual"], r["source"], r["korean_name"])
        for r in conn.execute("SELECT entity_type, english_name, is_manual, source, korean_name FROM localization_names")
    }
    game_ko_players = _load_game_korean_player_names(conn)

    added_leagues = 0
    added_teams = 0
    added_players = 0
    added_unlocalized = 0
    promoted_curated = 0
    promoted_game = 0

    def _resolve_auto(etype: str, en: str) -> Tuple[str, str, str]:
        if etype == "player" and en in game_ko_players:
            return game_ko_players[en], "game", "game"
        return auto_localize_name_ex(etype, en)

    def _upsert(etype: str, en: str) -> None:
        nonlocal added_leagues, added_teams, added_players, added_unlocalized, promoted_curated, promoted_game
        ko, origin, src = _resolve_auto(etype, en)
        if (etype, en) in existing:
            is_man, old_src, old_ko = existing[(etype, en)]
            if is_man:
                return
            if src != old_src or ko != old_ko:
                conn.execute(
                    """UPDATE localization_names
                       SET korean_name = ?, origin = ?, source = ?, updated_at = ?
                       WHERE entity_type = ? AND english_name = ? AND is_manual = 0""",
                    (ko, origin, src, now_iso, etype, en),
                )
                existing[(etype, en)] = (0, src, ko)
                if src == "game" and old_src != "game":
                    promoted_game += 1
                elif src == "curated" and old_src != "curated":
                    promoted_curated += 1
            return

        conn.execute(
            """INSERT OR IGNORE INTO localization_names
               (entity_type, english_name, korean_name, origin, is_manual, source, first_seen_at, updated_at)
               VALUES (?, ?, ?, ?, 0, ?, ?, ?)""",
            (etype, en, ko, origin, src, now_iso, now_iso),
        )
        existing[(etype, en)] = (0, src, ko)
        if etype == "league":
            added_leagues += 1
        elif etype == "team":
            added_teams += 1
        elif etype == "player":
            added_players += 1
        if src == "auto":
            added_unlocalized += 1
        elif src == "game":
            promoted_game += 1

    active_leagues = {
        r["name"].strip()
        for r in conn.execute("SELECT DISTINCT name FROM leagues WHERE name IS NOT NULL AND name != ''")
    }
    active_teams = {
        r["name"].strip()
        for r in conn.execute("SELECT DISTINCT name FROM teams WHERE name IS NOT NULL AND name != ''")
    }
    active_players = {
        r["name"].strip()
        for r in conn.execute("SELECT DISTINCT name FROM players WHERE name IS NOT NULL AND name != ''")
    }

    for nm in active_leagues:
        _upsert("league", nm)

    for nm in active_teams:
        _upsert("team", nm)

    for nm in active_players:
        _upsert("player", nm)

    # Prune stale unlocalized ('auto', non-manual) orphan rows that no longer exist in any save
    # (e.g., old abbreviated 'A. Smith' or partial 'Acuna Jr.' names already resolved to full names)
    active_by_type = {
        "league": active_leagues,
        "team": active_teams,
        "player": active_players,
    }
    pruned_stale = 0
    for (et, en), (is_man, old_src, old_ko) in list(existing.items()):
        if is_man:
            continue
        if old_src == "auto" and et in active_by_type and en not in active_by_type[et]:
            conn.execute(
                "DELETE FROM localization_names WHERE entity_type = ? AND english_name = ? AND is_manual = 0 AND source = 'auto'",
                (et, en),
            )
            existing.pop((et, en), None)
            pruned_stale += 1
            continue
        ko, origin, src = _resolve_auto(et, en)
        if src != old_src or ko != old_ko:
            conn.execute(
                """UPDATE localization_names
                   SET korean_name = ?, origin = ?, source = ?, updated_at = ?
                   WHERE entity_type = ? AND english_name = ? AND is_manual = 0""",
                (ko, origin, src, now_iso, et, en),
            )
            if src == "game" and old_src != "game":
                promoted_game += 1
            elif src == "curated" and old_src != "curated":
                promoted_curated += 1

    queue_info = export_unlocalized_queue(conn)
    return {
        "added_leagues": added_leagues,
        "added_teams": added_teams,
        "added_players": added_players,
        "added_unlocalized": added_unlocalized,
        "promoted_game": promoted_game,
        "promoted_curated": promoted_curated,
        "pruned_stale": pruned_stale,
        "total_unlocalized": queue_info.get("total_unlocalized", 0),
        "active_save_unlocalized": queue_info.get("active_save_unlocalized", 0),
    }


def load_localization_maps(conn) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Returns (player_en_to_ko, team_en_to_ko), skipping blank/unregistered entries so English names are preserved."""
    players: Dict[str, str] = {}
    teams: Dict[str, str] = {}
    for r in conn.execute("SELECT entity_type, english_name, korean_name FROM localization_names WHERE korean_name IS NOT NULL AND korean_name != ''"):
        ko = (r["korean_name"] or "").strip()
        if not ko:
            continue
        if r["entity_type"] == "player":
            players[r["english_name"]] = ko
        elif r["entity_type"] == "team":
            teams[r["english_name"]] = ko
    return players, teams
