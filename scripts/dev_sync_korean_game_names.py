#!/usr/bin/env python3
"""
[DEV-ONLY] OOTP 27 한국어 플레이 게임 표기 ↔ 영문 선수명 PID 기반 매핑 동기화 도구

목적:
  OOTP 27을 한국어로 플레이할 때 게임이 출력하는 공식 한글 선수 표기를
  동일한 player_id(PID) 기준으로 영문 선수명과 매칭하여,
  일반적인 한글 표기와 다른 경우에도 게임의 표기를 기본값(curated_localization.json)으로
  동기화하기 위한 개발 전용 스크립트입니다.

사용 예시:
  1) 미리보기 (Dry-run, 차이점 CSV 출력: data/dev_kr_game_diff.csv)
     python scripts/dev_sync_korean_game_names.py --kr-save "C:\\...\\saved_games\\MyKoreanSave.lg"

  2) 영문 기준 세이브를 직접 지정하여 미리보기
     python scripts/dev_sync_korean_game_names.py ^
       --kr-save "C:\\...\\saved_games\\MyKoreanSave.lg" ^
       --en-save "C:\\...\\saved_games\\MyEnglishSave.lg"

  3) 실제 반영 (curated_localization.json 업데이트 + 선택적 DB 동기화)
     python scripts/dev_sync_korean_game_names.py ^
       --kr-save "C:\\...\\saved_games\\MyKoreanSave.lg" ^
       --apply --sync-db
"""

import argparse
import csv
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import APP_DATA_DIR, DB_PATH  # noqa: E402
from app.localization import (  # noqa: E402
    CURATED_JSON_PATH,
    contains_hangul,
    merge_into_curated_json,
    reload_curated_cache,
    sync_localization_from_db,
)

RE_PLAYER_LINK = re.compile(
    r'href="\.\./players/player_(\d+)\.html"[^>]*>([^<]+)</a>',
    re.IGNORECASE,
)
RE_ABBR_EN = re.compile(r"^[A-Z]\.\s+")


def _is_full_english_name(name: str) -> bool:
    s = (name or "").strip()
    if not s or contains_hangul(s):
        return False
    if RE_ABBR_EN.match(s):
        return False
    return " " in s


def _format_kr_export_name(first_name: str, last_name: str, order: str = "auto") -> str:
    fn = (first_name or "").strip()
    ln = (last_name or "").strip()
    if not fn:
        return ln
    if not ln:
        return fn
    if order == "first_last":
        return f"{fn} {ln}"
    if order == "last_first":
        return f"{ln} {fn}"
    if order == "last_first_nospace":
        return f"{ln}{fn}"

    # auto heuristic:
    # - 1-char Hangul surname + 1~3-char Hangul given name -> "김하성" (no space)
    if (
        len(ln) == 1
        and 1 <= len(fn) <= 3
        and contains_hangul(ln)
        and contains_hangul(fn)
        and " " not in fn
    ):
        return f"{ln}{fn}"
    return f"{fn} {ln}"


def _extract_names_from_export_dir(
    exp_dir: Path,
    is_korean: bool,
    kr_order: str = "auto",
) -> Dict[int, str]:
    """Extracts {player_id: full_name} from import_export/*_rosters.txt & player_*_stats.txt."""
    names: Dict[int, str] = {}
    if not exp_dir.exists():
        return names

    def _fmt(fn: str, ln: str) -> str:
        if is_korean:
            return _format_kr_export_name(fn, ln, order=kr_order)
        return f"{fn.strip()} {ln.strip()}".strip()

    # 1) player_batting_stats.txt & player_pitching_stats.txt (0:pid, 1:last, 2:first)
    for fname in ("player_batting_stats.txt", "player_pitching_stats.txt"):
        p = exp_dir / fname
        if not p.exists():
            continue
        with p.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("//"):
                    continue
                parts = s.split(",")
                if len(parts) < 4 or not parts[0].strip().isdigit():
                    continue
                pid = int(parts[0].strip())
                full = _fmt(parts[2], parts[1])
                if full and (not is_korean or contains_hangul(full)):
                    names[pid] = full

    # 2) *_rosters.txt (0:pid, 5:last, 6:first) — overwrites with most complete roster names
    for p in sorted(exp_dir.glob("*_rosters.txt")):
        with p.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("//"):
                    continue
                parts = s.split(",")
                if len(parts) < 7 or not parts[0].strip().isdigit():
                    continue
                pid = int(parts[0].strip())
                full = _fmt(parts[6], parts[5])
                if full and (not is_korean or contains_hangul(full)):
                    names[pid] = full

    return names


def _extract_names_from_box_scores(save_dir: Path, is_korean: bool) -> Dict[int, str]:
    """Fallback/supplement: reads literal player link text from news/html/box_scores/*.html."""
    box_dir = save_dir / "news" / "html" / "box_scores"
    names: Dict[int, str] = {}
    if not box_dir.exists():
        return names
    for html_file in sorted(box_dir.glob("*.html")):
        try:
            text = html_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in RE_PLAYER_LINK.finditer(text):
            pid = int(m.group(1))
            label = m.group(2).strip()
            if not label or "." in label[:3]:
                continue
            if is_korean:
                if contains_hangul(label):
                    names[pid] = label
            else:
                if _is_full_english_name(label):
                    names[pid] = label
    return names


def _load_en_names_from_db(db_path: Path) -> Dict[int, str]:
    """Loads {player_id: english_full_name} from existing Milestone Tracker SQLite DB."""
    names: Dict[int, str] = {}
    if not db_path.exists():
        return names
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        for r in conn.execute(
            "SELECT player_id, name FROM players WHERE name IS NOT NULL AND name != ''"
        ):
            pid = int(r["player_id"])
            en = (r["name"] or "").strip()
            if _is_full_english_name(en):
                # Prefer longer full name if multiple saves exist
                if pid not in names or len(en) > len(names[pid]):
                    names[pid] = en
    finally:
        conn.close()
    return names


def _load_current_curated_players() -> Tuple[Dict[str, str], Dict[str, str]]:
    """Returns (lower_en -> ko, lower_en -> canonical_en) from curated_localization.json."""
    by_lower: Dict[str, str] = {}
    canonical: Dict[str, str] = {}
    if CURATED_JSON_PATH.exists():
        raw = json.loads(CURATED_JSON_PATH.read_text(encoding="utf-8"))
        for en, ko in (raw.get("players") or {}).items():
            en_s = (en or "").strip()
            ko_s = (ko or "").strip()
            if en_s and ko_s:
                by_lower[en_s.lower()] = ko_s
                canonical[en_s.lower()] = en_s
    return by_lower, canonical


def main() -> int:
    parser = argparse.ArgumentParser(
        description="[DEV-ONLY] OOTP 한국어 게임 표기를 PID 기준으로 영문 선수명과 매칭하여 기본값으로 동기화합니다."
    )
    parser.add_argument(
        "--kr-save",
        type=Path,
        required=True,
        help="한국어 OOTP 세이브 폴더(.lg) 또는 import_export 폴더 경로",
    )
    parser.add_argument(
        "--en-save",
        type=Path,
        default=None,
        help="(선택) 영문 OOTP 세이브 폴더(.lg) 또는 import_export 폴더 경로. 생략 시 로컬 DB 사용",
    )
    parser.add_argument(
        "--en-db",
        type=Path,
        default=DB_PATH,
        help=f"영문 기준 SQLite DB 경로 (기본: {DB_PATH})",
    )
    parser.add_argument(
        "--kr-order",
        choices=("auto", "first_last", "last_first", "last_first_nospace"),
        default="auto",
        help="import_export의 한글 이름 조합 순서 (기본: auto)",
    )
    parser.add_argument(
        "--include-box-scores",
        action="store_true",
        help="import_export 외에 news/html/box_scores/*.html의 실제 표시 이름도 함께 수집",
    )
    parser.add_argument(
        "--diff-csv",
        type=Path,
        default=APP_DATA_DIR / "dev_kr_game_diff.csv",
        help="비교 결과 CSV 저장 경로 (기본: data/dev_kr_game_diff.csv)",
    )
    parser.add_argument(
        "--only-diff",
        action="store_true",
        help="기존 사전에 이미 있지만 게임 표기와 다른 항목만 반영",
    )
    parser.add_argument(
        "--only-new",
        action="store_true",
        help="기존 사전에 없는 신규 항목만 반영",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="실제로 data/curated_localization.json에 게임 한글 표기를 기본값으로 반영 (생략 시 dry-run)",
    )
    parser.add_argument(
        "--sync-db",
        action="store_true",
        help="--apply와 함께 사용 시 로컬 DB의 localization_names 테이블도 함께 갱신",
    )
    parser.add_argument(
        "--override-manual",
        action="store_true",
        help="--sync-db와 함께 사용 시 수동 확정(is_manual=1)된 DB 항목도 게임 표기로 덮어씀",
    )
    args = parser.parse_args()

    kr_root = args.kr_save
    if not kr_root.exists():
        print(f"[ERROR] 한국어 세이브/폴더를 찾을 수 없습니다: {kr_root}", file=sys.stderr)
        return 1

    # 1. Load Korean game names by PID
    kr_exp_dir = kr_root / "import_export" if (kr_root / "import_export").exists() else kr_root
    kr_names = _extract_names_from_export_dir(kr_exp_dir, is_korean=True, kr_order=args.kr_order)
    if args.include_box_scores:
        box_kr = _extract_names_from_box_scores(kr_root, is_korean=True)
        # Box-score literal display names take precedence if present
        kr_names.update(box_kr)

    if not kr_names:
        print(
            "[ERROR] 한국어 선수 이름을 추출하지 못했습니다. "
            "OOTP에서 Export Stats / Export Rosters를 실행했는지, 또는 --include-box-scores 옵션을 확인하세요.",
            file=sys.stderr,
        )
        return 1

    # 2. Load English reference names by PID
    en_names: Dict[int, str] = {}
    if args.en_db and args.en_db.exists():
        en_names.update(_load_en_names_from_db(args.en_db))
    if args.en_save:
        en_root = args.en_save
        en_exp_dir = en_root / "import_export" if (en_root / "import_export").exists() else en_root
        en_names.update(_extract_names_from_export_dir(en_exp_dir, is_korean=False))
        if args.include_box_scores:
            for pid, nm in _extract_names_from_box_scores(en_root, is_korean=False).items():
                en_names.setdefault(pid, nm)

    if not en_names:
        print("[ERROR] 영문 기준 선수(PID)를 찾지 못했습니다. --en-save 또는 --en-db를 확인하세요.", file=sys.stderr)
        return 1

    # 3. Match by PID & compare against curated_localization.json
    curated_by_low, canonical_en = _load_current_curated_players()
    rows_diff: List[Dict[str, str]] = []
    to_apply: Dict[str, str] = {}

    matched_cnt = 0
    same_cnt = 0
    diff_cnt = 0
    new_cnt = 0

    for pid, kr_name in sorted(kr_names.items()):
        en_raw = en_names.get(pid)
        if not en_raw or not _is_full_english_name(en_raw):
            continue
        matched_cnt += 1
        en_key = canonical_en.get(en_raw.lower(), en_raw)
        cur_ko = curated_by_low.get(en_raw.lower(), "")

        if not cur_ko:
            status = "NEW"
            new_cnt += 1
        elif cur_ko == kr_name:
            status = "SAME"
            same_cnt += 1
        else:
            status = "DIFF"
            diff_cnt += 1

        if status in ("NEW", "DIFF"):
            rows_diff.append(
                {
                    "player_id": str(pid),
                    "status": status,
                    "english_name": en_key,
                    "current_korean": cur_ko,
                    "game_korean": kr_name,
                }
            )
            if (status == "DIFF" and not args.only_new) or (status == "NEW" and not args.only_diff):
                to_apply[en_key] = kr_name

    # 4. Write diff CSV for inspection
    args.diff_csv.parent.mkdir(parents=True, exist_ok=True)
    with args.diff_csv.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["player_id", "status", "english_name", "current_korean", "game_korean"],
        )
        writer.writeheader()
        writer.writerows(rows_diff)

    print("=== [DEV] OOTP 한국어 게임 표기 PID 매칭 결과 ===")
    print(f"  한국어 PID 수집: {len(kr_names):,}명 | 영문 기준 PID: {len(en_names):,}명")
    print(f"  PID 매칭 성공 : {matched_cnt:,}명 (동일 {same_cnt:,} · 표기 차이 {diff_cnt:,} · 신규 {new_cnt:,})")
    print(f"  차이 리포트   : {args.diff_csv}")

    preview = [r for r in rows_diff if r["status"] == "DIFF"][:25]
    if preview:
        print("\n--- 표기 차이 미리보기 (최대 25건) ---")
        for r in preview:
            print(f"  [PID {r['player_id']}] {r['english_name']}: {r['current_korean']}  ==>  {r['game_korean']}")

    if not args.apply:
        print(f"\n[DRY-RUN] 반영 대상 {len(to_apply):,}건. 실제 적용하려면 --apply 옵션을 추가하세요.")
        return 0

    if not to_apply:
        print("\n[APPLY] 새로 반영할 변경 사항이 없습니다.")
        return 0

    updated = merge_into_curated_json("player", to_apply)
    reload_curated_cache()
    print(f"\n[APPLY] {CURATED_JSON_PATH} 에 게임 한글 표기 {updated:,}건을 기본값으로 반영했습니다.")

    if args.sync_db and args.en_db.exists():
        conn = sqlite3.connect(str(args.en_db))
        conn.row_factory = sqlite3.Row
        try:
            if args.override_manual:
                for en_k, ko_v in to_apply.items():
                    conn.execute(
                        """UPDATE localization_names
                           SET korean_name = ?, source = 'curated', is_manual = 0
                           WHERE entity_type = 'player' AND lower(english_name) = lower(?)""",
                        (ko_v, en_k),
                    )
            res = sync_localization_from_db(conn)
            conn.commit()
            print(f"[SYNC-DB] 로컬 DB 갱신 완료: {res}")
        finally:
            conn.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
