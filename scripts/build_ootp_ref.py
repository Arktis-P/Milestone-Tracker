"""
Builds compact JSON lookup tables in data/ootp_ref/ from OOTP 27 reference files.
Reads OOTP 27 installation database/names.xml strictly read-only.
"""
import csv
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REF_DIR = PROJECT_ROOT / "data" / "ootp_ref"
OOTP_NAMES_XML = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Out of the Park Baseball 27\data\database\names.xml"
)


def build_injuries_map() -> Dict:
    en_path = REF_DIR / "injuries_english.txt"
    ko_path = REF_DIR / "injuries_korean.txt"
    off_en_path = REF_DIR / "off_field_injuries_english.txt"
    off_ko_path = REF_DIR / "off_field_injuries_korean.txt"

    with en_path.open("r", encoding="utf-8-sig", errors="replace") as f:
        en_rows = list(csv.reader(f))
    with ko_path.open("r", encoding="utf-8-sig", errors="replace") as f:
        ko_rows = list(csv.reader(f))

    diagnosis_map: Dict[str, str] = {}
    phrase_map: Dict[str, str] = {}
    entries = []

    # Skip header row
    for er, kr in zip(en_rows[1:], ko_rows[1:]):
        if len(er) < 12 or len(kr) < 12:
            continue
        diag_en = er[10].strip()
        phrase_en = er[11].strip()
        diag_ko = kr[10].strip()
        phrase_ko = kr[11].strip()
        if not diag_en or not diag_ko:
            continue
        diagnosis_map[diag_en.lower()] = diag_ko
        if phrase_en and phrase_ko:
            phrase_map[phrase_en.lower()] = phrase_ko
            # Also store without leading article ("a ", "an ", "the ")
            for art in ("a ", "an ", "the "):
                if phrase_en.lower().startswith(art):
                    bare = phrase_en[len(art):].strip().lower()
                    if bare and bare not in phrase_map:
                        phrase_map[bare] = phrase_ko
        entries.append({
            "diagnosis_en": diag_en,
            "diagnosis_ko": diag_ko,
            "phrase_en": phrase_en,
            "phrase_ko": phrase_ko,
            "min_days": int(er[0]) if er[0].isdigit() else 0,
            "max_days": int(er[1]) if er[1].isdigit() else 0,
            "career_ending": er[3] == "1",
            "requires_surgery": int(er[16]) if len(er) > 16 and er[16].isdigit() else 0,
        })

    # Off-field injury events
    off_en_lines = [
        ln.strip() for ln in off_en_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        if ln.strip() and not ln.strip().startswith("//")
    ]
    off_ko_lines = [
        ln.strip() for ln in off_ko_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        if ln.strip() and not ln.strip().startswith("//")
    ]
    off_field_map: Dict[str, str] = {}
    for el, kl in zip(off_en_lines, off_ko_lines):
        ep = [p.strip() for p in el.split(",")]
        kp = [p.strip() for p in kl.split(",")]
        if len(ep) >= 4 and len(kp) >= 4:
            ev_en = ep[3].strip()
            ev_ko = kp[3].strip()
            if ev_en and ev_ko:
                off_field_map[ev_en.lower()] = ev_ko

    result = {
        "diagnosis": diagnosis_map,
        "phrase": phrase_map,
        "off_field": off_field_map,
        "entries_count": len(entries),
    }
    out = REF_DIR / "injuries_kr.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[injuries_kr.json] diagnosis={len(diagnosis_map)}, phrase={len(phrase_map)}, off_field={len(off_field_map)}")
    return result


# Fix a few literal mistranslations in OOTP's team_nick_names.xml
NICKNAME_OVERRIDES = {
    "Bats": "배츠",
    "Cats": "캐츠",
    "Big Stick": "빅스틱",
    "Big Train": "빅트레인",
    "Buzz": "버즈",
    "Catfish": "캣피시",
    "Dynamo": "다이나모",
    "Express": "익스프레스",
    "Music": "뮤직",
    "Snake Eyes": "스네이크아이스",
    "Storm": "스톰",
    "Thunder": "선더",
}


def build_team_nicknames_map() -> Dict[str, str]:
    xml_path = REF_DIR / "team_nick_names.xml"
    tree = ET.parse(xml_path)
    root = tree.getroot()
    nick_map: Dict[str, str] = {}
    for tnn in root.findall("TNN"):
        so = (tnn.findtext("SO") or "").strip()
        kr = (tnn.findtext("ST_KR") or "").strip()
        if not so or not kr:
            continue
        if so in NICKNAME_OVERRIDES:
            kr = NICKNAME_OVERRIDES[so]
        nick_map[so.lower()] = kr
    out = REF_DIR / "team_nicknames_kr.json"
    out.write_text(json.dumps(nick_map, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[team_nicknames_kr.json] count={len(nick_map)}")
    return nick_map


def build_names_map() -> Dict[str, Dict[str, str]]:
    if not OOTP_NAMES_XML.exists():
        print(f"[names_kr.json] SKIPPED: {OOTP_NAMES_XML} not found")
        return {}
    first_names: Dict[str, str] = {}
    last_names: Dict[str, str] = {}
    section = None

    # Stream-parse 37MB XML cleanly
    for event, elem in ET.iterparse(str(OOTP_NAMES_XML), events=("start", "end")):
        tag = elem.tag
        if event == "start":
            if tag == "FIRST_NAMES":
                section = "first"
            elif tag == "LAST_NAMES":
                section = "last"
        elif event == "end":
            if tag == "N" and section in ("first", "last"):
                en = (elem.findtext("EN") or "").strip()
                kr = (elem.findtext("KR") or "").strip()
                if en and kr and en.lower() != kr.lower():
                    target = first_names if section == "first" else last_names
                    key = en.lower()
                    if key not in target:
                        target[key] = kr
                elem.clear()
            elif tag in ("FIRST_NAMES", "LAST_NAMES"):
                section = None
                elem.clear()

    out = REF_DIR / "names_kr.json"
    out.write_text(
        json.dumps({"first": first_names, "last": last_names}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    size_kb = out.stat().st_size / 1024
    print(f"[names_kr.json] first={len(first_names)}, last={len(last_names)}, size={size_kb:.1f} KB")
    return {"first": first_names, "last": last_names}


if __name__ == "__main__":
    build_injuries_map()
    build_team_nicknames_map()
    build_names_map()
