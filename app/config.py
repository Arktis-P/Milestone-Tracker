import os
import sys
import tempfile
from pathlib import Path

IS_FROZEN = bool(getattr(sys, "frozen", False))

if IS_FROZEN:
    INSTALL_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", INSTALL_DIR)).resolve()
else:
    INSTALL_DIR = Path(__file__).resolve().parent.parent
    BUNDLE_DIR = INSTALL_DIR

_ENV_DATA_DIR = os.environ.get("OOTP_TRACKER_DATA_DIR", "").strip()
if _ENV_DATA_DIR:
    USER_ROOT_DIR = Path(_ENV_DATA_DIR).expanduser().resolve()
elif "--smoke-test" in sys.argv:
    USER_ROOT_DIR = Path(tempfile.gettempdir()) / "MilestoneTracker_smoke"
elif IS_FROZEN:
    _local_appdata = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    USER_ROOT_DIR = _local_appdata / "MilestoneTracker"
else:
    USER_ROOT_DIR = INSTALL_DIR

DEFAULT_OOTP_SAVES_DIR = Path.home() / "Documents" / "Out of the Park Developments" / "OOTP Baseball 27" / "saved_games"
APP_DATA_DIR = USER_ROOT_DIR / "data"
BACKUP_DIR = USER_ROOT_DIR / "backup"
BUNDLED_DATA_DIR = BUNDLE_DIR / "data"
WEB_DIR = BUNDLE_DIR / "web"
ASSETS_DIR = BUNDLE_DIR / "assets"
DB_PATH = APP_DATA_DIR / "milestone_tracker.db"

# Bump this when the curated default preset changes so existing DBs cleanly adopt the new preset once.
RULES_PRESET_VERSION = "v2_standard_2026"

# Default milestone rules (editable in Settings -> 마일스톤 기준 · 표시)
# Rule design guideline: docs/milestone-rules-guideline.md
# Ordered strictly in user-specified display order (sort_order = (idx + 1) * 10).
# Tuple format:
#   (stat_type, scope, stat_key, threshold, label, tier, countdown_start, group_key)
# Notes on rate stats:
#   - Batting rate keys: 'avg', 'obp', 'ops' -> threshold stored as int * 1000 (e.g., 300 = .300, 1000 = 1.000)
#   - Batting index key: 'wrc_plus' -> threshold stored as int (e.g., 140 = wRC+ 140+, HIGHER is better)
#   - Pitching rate keys: 'era', 'fip' -> threshold stored as int * 100 (e.g., 250 = 2.50, LOWER is better!)
#   - Pitching index keys: 'era_minus', 'fip_minus' -> threshold stored as int (e.g., 70 = 70 이하, LOWER is better!)
#   - Pitching innings key: 'ip' -> threshold in full innings (e.g., 200 = 200.0 IP = 600 outs)
DEFAULT_MILESTONE_RULES = [
    # =========================================================================
    # 1. 경기 기록 (game)
    # =========================================================================
    # ---- 경기 - 타자 ----
    ("batting", "game", "h", 4, "경기 4안타", "common", None, "game_hits"),
    ("batting", "game", "h", 5, "경기 5안타", "rare", None, "game_hits"),
    ("batting", "game", "h", 6, "경기 6안타", "epic", None, "game_hits"),
    ("batting", "game", "h", 7, "경기 7+안타", "legendary", None, "game_hits"),

    ("batting", "game", "hr", 2, "경기 2홈런", "common", None, "game_hr"),
    ("batting", "game", "hr", 3, "경기 3홈런", "epic", None, "game_hr"),
    ("batting", "game", "hr", 4, "경기 4홈런", "legendary", None, "game_hr"),
    ("batting", "game", "hr", 5, "경기 5+홈런", "legendary", None, "game_hr"),

    ("batting", "game", "rbi", 5, "경기 5타점", "common", None, "game_rbi"),
    ("batting", "game", "rbi", 6, "경기 6타점", "common", None, "game_rbi"),
    ("batting", "game", "rbi", 7, "경기 7타점", "rare", None, "game_rbi"),
    ("batting", "game", "rbi", 8, "경기 8타점", "epic", None, "game_rbi"),
    ("batting", "game", "rbi", 9, "경기 9타점", "epic", None, "game_rbi"),
    ("batting", "game", "rbi", 10, "경기 10+타점", "legendary", None, "game_rbi"),

    ("batting", "game", "sb", 3, "경기 3도루", "common", None, "game_sb"),
    ("batting", "game", "sb", 4, "경기 4도루", "rare", None, "game_sb"),
    ("batting", "game", "sb", 5, "경기 5도루", "epic", None, "game_sb"),
    ("batting", "game", "sb", 6, "경기 6도루", "legendary", None, "game_sb"),
    ("batting", "game", "sb", 7, "경기 7+도루", "legendary", None, "game_sb"),

    ("batting", "game", "walkoff_other", 1, "끝내기 타점", "common", None, "game_walkoff"),
    ("batting", "game", "walkoff_hit", 1, "끝내기 안타", "common", None, "game_walkoff"),
    ("batting", "game", "walkoff_hr", 1, "끝내기 홈런", "rare", None, "game_walkoff"),
    ("batting", "game", "grand_slam", 1, "만루홈런", "rare", None, None),
    ("batting", "game", "cycle", 1, "사이클링히트", "legendary", None, None),

    # ---- 경기 - 투수 ----
    ("pitching", "game", "k", 10, "경기 10탈삼진", "common", None, "game_k"),
    ("pitching", "game", "k", 15, "경기 15탈삼진", "epic", None, "game_k"),
    ("pitching", "game", "k", 20, "경기 20탈삼진", "legendary", None, "game_k"),
    ("pitching", "game", "k", 25, "경기 25+탈삼진", "legendary", None, "game_k"),

    ("pitching", "game", "cg", 1, "완투", "common", None, "game_cg"),
    ("pitching", "game", "sho", 1, "완봉", "rare", None, "game_cg"),
    ("pitching", "game", "maddux", 1, "매덕스 (100구 미만 완봉)", "epic", None, "game_cg"),
    ("pitching", "game", "no_hitter", 1, "노히트노런", "legendary", None, "game_cg"),
    ("pitching", "game", "perfect_game", 1, "퍼펙트게임", "legendary", None, "game_cg"),
    ("pitching", "game", "immaculate_inning", 1, "무결점 이닝", "epic", None, None),

    # ---- 경기 - 팀 ----
    ("team", "game", "all_starters_hit", 1, "선발 전원 안타", "rare", None, None),
    ("team", "game", "all_starters_run", 1, "선발 전원 득점", "epic", None, None),
    ("team", "game", "all_starters_rbi", 1, "선발 전원 타점", "epic", None, None),
    ("team", "game", "all_batters_hit", 1, "출장 전원 안타", "epic", None, None),
    ("team", "game", "all_batters_run", 1, "출장 전원 득점", "legendary", None, None),
    ("team", "game", "all_batters_rbi", 1, "출장 전원 타점", "legendary", None, None),
    ("team", "game", "team_no_hitter", 1, "팀 노히트노런", "legendary", None, "team_nh"),
    ("team", "game", "team_perfect_game", 1, "팀 퍼펙트게임", "legendary", None, "team_nh"),
    ("team", "game", "b2b_hr", 2, "2연속 타자 홈런", "common", None, "team_b2b_hr"),
    ("team", "game", "b2b_hr", 3, "3연속 타자 홈런", "epic", None, "team_b2b_hr"),
    ("team", "game", "b2b_hr", 4, "4연속 타자 홈런", "legendary", None, "team_b2b_hr"),
    ("team", "game", "b2b_hr", 5, "5+연속 타자 홈런", "legendary", None, "team_b2b_hr"),

    # =========================================================================
    # 2. 시즌 기록 (season)
    # =========================================================================
    # ---- 시즌 - 타자 ----
    ("batting", "season", "avg", 300, "시즌 타율 .300+", "common", None, "season_avg"),
    ("batting", "season", "avg", 325, "시즌 타율 .325+", "rare", None, "season_avg"),
    ("batting", "season", "avg", 350, "시즌 타율 .350+", "epic", None, "season_avg"),
    ("batting", "season", "avg", 375, "시즌 타율 .375+", "legendary", None, "season_avg"),
    ("batting", "season", "avg", 400, "시즌 타율 .400+", "legendary", None, "season_avg"),

    ("batting", "season", "obp", 350, "시즌 출루율 .350+", "common", None, "season_obp"),
    ("batting", "season", "obp", 400, "시즌 출루율 .400+", "rare", None, "season_obp"),
    ("batting", "season", "obp", 450, "시즌 출루율 .450+", "epic", None, "season_obp"),
    ("batting", "season", "obp", 500, "시즌 출루율 .500+", "legendary", None, "season_obp"),

    ("batting", "season", "ops", 900, "시즌 OPS 0.900+", "common", None, "season_ops"),
    ("batting", "season", "ops", 1000, "시즌 OPS 1.000+", "rare", None, "season_ops"),
    ("batting", "season", "ops", 1100, "시즌 OPS 1.100+", "epic", None, "season_ops"),
    ("batting", "season", "ops", 1200, "시즌 OPS 1.200+", "legendary", None, "season_ops"),
    ("batting", "season", "ops", 1300, "시즌 OPS 1.300+", "legendary", None, "season_ops"),

    ("batting", "season", "wrc_plus", 140, "시즌 wRC+ 140+", "common", None, "season_wrc_plus"),
    ("batting", "season", "wrc_plus", 160, "시즌 wRC+ 160+", "rare", None, "season_wrc_plus"),
    ("batting", "season", "wrc_plus", 180, "시즌 wRC+ 180+", "epic", None, "season_wrc_plus"),
    ("batting", "season", "wrc_plus", 200, "시즌 wRC+ 200+", "legendary", None, "season_wrc_plus"),
    ("batting", "season", "wrc_plus", 220, "시즌 wRC+ 220+", "legendary", None, "season_wrc_plus"),

    ("batting", "season", "h", 150, "시즌 150안타", "common", 135, None),
    ("batting", "season", "h", 200, "시즌 200안타", "epic", 180, None),
    ("batting", "season", "h", 250, "시즌 250안타", "legendary", 230, None),
    ("batting", "season", "h", 300, "시즌 300+안타", "legendary", 280, None),

    ("batting", "season", "bb", 75, "시즌 75볼넷", "common", 65, None),
    ("batting", "season", "bb", 100, "시즌 100볼넷", "rare", 88, None),
    ("batting", "season", "bb", 125, "시즌 125볼넷", "epic", 112, None),
    ("batting", "season", "bb", 150, "시즌 150볼넷", "legendary", 135, None),
    ("batting", "season", "bb", 175, "시즌 175볼넷", "legendary", 160, None),
    ("batting", "season", "bb", 200, "시즌 200+볼넷", "legendary", 185, None),

    ("batting", "season", "hr", 20, "시즌 20홈런", "common", 17, None),
    ("batting", "season", "hr", 30, "시즌 30홈런", "common", 26, None),
    ("batting", "season", "hr", 40, "시즌 40홈런", "rare", 35, None),
    ("batting", "season", "hr", 50, "시즌 50홈런", "epic", 45, None),
    ("batting", "season", "hr", 60, "시즌 60홈런", "legendary", 54, None),
    ("batting", "season", "hr", 70, "시즌 70홈런", "legendary", 64, None),
    ("batting", "season", "hr", 80, "시즌 80+홈런", "legendary", 74, None),

    ("batting", "season", "r", 100, "시즌 100득점", "common", 88, None),
    ("batting", "season", "r", 125, "시즌 125득점", "rare", 112, None),
    ("batting", "season", "r", 150, "시즌 150득점", "epic", 135, None),
    ("batting", "season", "r", 175, "시즌 175득점", "legendary", 160, None),
    ("batting", "season", "r", 200, "시즌 200+득점", "legendary", 185, None),

    ("batting", "season", "rbi", 100, "시즌 100타점", "common", 88, None),
    ("batting", "season", "rbi", 125, "시즌 125타점", "rare", 112, None),
    ("batting", "season", "rbi", 150, "시즌 150타점", "epic", 135, None),
    ("batting", "season", "rbi", 175, "시즌 175타점", "legendary", 160, None),
    ("batting", "season", "rbi", 200, "시즌 200+타점", "legendary", 185, None),

    ("batting", "season", "sb", 20, "시즌 20도루", "common", 17, None),
    ("batting", "season", "sb", 30, "시즌 30도루", "common", 25, None),
    ("batting", "season", "sb", 40, "시즌 40도루", "rare", 35, None),
    ("batting", "season", "sb", 50, "시즌 50도루", "rare", 44, None),
    ("batting", "season", "sb", 60, "시즌 60도루", "epic", 54, None),
    ("batting", "season", "sb", 70, "시즌 70도루", "epic", 64, None),
    ("batting", "season", "sb", 80, "시즌 80도루", "legendary", 74, None),
    ("batting", "season", "sb", 90, "시즌 90도루", "legendary", 84, None),
    ("batting", "season", "sb", 100, "시즌 100+도루", "legendary", 92, None),

    ("batting", "season", "club_hr_sb", 20, "20-20 클럽", "rare", None, None),
    ("batting", "season", "club_hr_sb", 30, "30-30 클럽", "epic", None, None),
    ("batting", "season", "club_hr_sb", 40, "40-40 클럽", "legendary", None, None),
    ("batting", "season", "club_hr_sb", 50, "50-50 클럽", "legendary", None, None),
    ("batting", "season", "club_hr_sb", 60, "60-60 클럽", "legendary", None, None),
    ("batting", "season", "club_hr_sb", 70, "70-70+ 클럽", "legendary", None, None),

    # ---- 시즌 - 투수 ----
    ("pitching", "season", "era", 300, "시즌 ERA 3.00 이하", "common", None, "season_era"),
    ("pitching", "season", "era", 250, "시즌 ERA 2.50 이하", "rare", None, "season_era"),
    ("pitching", "season", "era", 200, "시즌 ERA 2.00 이하", "epic", None, "season_era"),
    ("pitching", "season", "era", 150, "시즌 ERA 1.50 이하", "legendary", None, "season_era"),
    ("pitching", "season", "era", 100, "시즌 ERA 1.00 이하", "legendary", None, "season_era"),

    ("pitching", "season", "fip", 300, "시즌 FIP 3.00 이하", "common", None, "season_fip"),
    ("pitching", "season", "fip", 250, "시즌 FIP 2.50 이하", "rare", None, "season_fip"),
    ("pitching", "season", "fip", 200, "시즌 FIP 2.00 이하", "epic", None, "season_fip"),
    ("pitching", "season", "fip", 150, "시즌 FIP 1.50 이하", "legendary", None, "season_fip"),
    ("pitching", "season", "fip", 100, "시즌 FIP 1.00 이하", "legendary", None, "season_fip"),

    ("pitching", "season", "era_minus", 80, "시즌 ERA- 80 이하", "common", None, "season_era_minus"),
    ("pitching", "season", "era_minus", 70, "시즌 ERA- 70 이하", "rare", None, "season_era_minus"),
    ("pitching", "season", "era_minus", 60, "시즌 ERA- 60 이하", "epic", None, "season_era_minus"),
    ("pitching", "season", "era_minus", 50, "시즌 ERA- 50 이하", "legendary", None, "season_era_minus"),
    ("pitching", "season", "era_minus", 40, "시즌 ERA- 40 이하", "legendary", None, "season_era_minus"),

    ("pitching", "season", "fip_minus", 80, "시즌 FIP- 80 이하", "common", None, "season_fip_minus"),
    ("pitching", "season", "fip_minus", 70, "시즌 FIP- 70 이하", "rare", None, "season_fip_minus"),
    ("pitching", "season", "fip_minus", 60, "시즌 FIP- 60 이하", "epic", None, "season_fip_minus"),
    ("pitching", "season", "fip_minus", 50, "시즌 FIP- 50 이하", "legendary", None, "season_fip_minus"),
    ("pitching", "season", "fip_minus", 40, "시즌 FIP- 40 이하", "legendary", None, "season_fip_minus"),

    ("pitching", "season", "w", 10, "시즌 10승", "common", 8, None),
    ("pitching", "season", "w", 15, "시즌 15승", "rare", 13, None),
    ("pitching", "season", "w", 20, "시즌 20승", "epic", 17, None),
    ("pitching", "season", "w", 25, "시즌 25승", "legendary", 22, None),
    ("pitching", "season", "w", 30, "시즌 30+승", "legendary", 27, None),

    ("pitching", "season", "hld", 10, "시즌 10홀드", "common", 8, None),
    ("pitching", "season", "hld", 15, "시즌 15홀드", "common", 12, None),
    ("pitching", "season", "hld", 20, "시즌 20홀드", "rare", 17, None),
    ("pitching", "season", "hld", 25, "시즌 25홀드", "rare", 22, None),
    ("pitching", "season", "hld", 30, "시즌 30홀드", "epic", 26, None),
    ("pitching", "season", "hld", 35, "시즌 35홀드", "legendary", 31, None),
    ("pitching", "season", "hld", 40, "시즌 40+홀드", "legendary", 36, None),

    ("pitching", "season", "sv", 20, "시즌 20세이브", "common", 16, None),
    ("pitching", "season", "sv", 30, "시즌 30세이브", "common", 25, None),
    ("pitching", "season", "sv", 40, "시즌 40세이브", "rare", 35, None),
    ("pitching", "season", "sv", 50, "시즌 50세이브", "epic", 44, None),
    ("pitching", "season", "sv", 60, "시즌 60세이브", "legendary", 54, None),
    ("pitching", "season", "sv", 70, "시즌 70+세이브", "legendary", 64, None),

    ("pitching", "season", "ip", 150, "시즌 150이닝", "common", 135, None),
    ("pitching", "season", "ip", 200, "시즌 200이닝", "rare", 180, None),
    ("pitching", "season", "ip", 250, "시즌 250이닝", "epic", 230, None),
    ("pitching", "season", "ip", 300, "시즌 300+이닝", "legendary", 280, None),

    ("pitching", "season", "k", 100, "시즌 100탈삼진", "common", 88, None),
    ("pitching", "season", "k", 150, "시즌 150탈삼진", "common", 135, None),
    ("pitching", "season", "k", 200, "시즌 200탈삼진", "rare", 180, None),
    ("pitching", "season", "k", 250, "시즌 250탈삼진", "epic", 230, None),
    ("pitching", "season", "k", 300, "시즌 300탈삼진", "legendary", 275, None),
    ("pitching", "season", "k", 350, "시즌 350탈삼진", "legendary", 325, None),
    ("pitching", "season", "k", 400, "시즌 400+탈삼진", "legendary", 375, None),

    # ---- 시즌 - 팀 ----
    ("team", "season", "w", 90, "팀 시즌 90승", "common", 82, None),
    ("team", "season", "w", 100, "팀 시즌 100승", "epic", 92, None),
    ("team", "season", "w", 110, "팀 시즌 110승", "legendary", 102, None),
    ("team", "season", "w", 120, "팀 시즌 120+승", "legendary", 112, None),
    ("team", "season", "ps_berth", 1, "포스트시즌 진출", "rare", None, None),
    ("team", "season", "ps_win_wc", 1, "와일드카드 시리즈 승리", "rare", None, None),
    ("team", "season", "ps_win_ds", 1, "디비전 시리즈 승리", "rare", None, None),
    ("team", "season", "ps_win_cs", 1, "리그챔피언십 시리즈 승리", "epic", None, None),
    ("team", "season", "ps_win_ws", 1, "월드시리즈 우승", "legendary", None, None),

    # ---- 시즌 - 수상 (타자 / 투수 / 공통) ----
    ("batting", "season", "title_avg", 1, "타격왕", "rare", None, None),
    ("batting", "season", "title_hr", 1, "홈런왕", "rare", None, None),
    ("batting", "season", "title_rbi", 1, "타점왕", "rare", None, None),
    ("batting", "season", "title_sb", 1, "도루왕", "rare", None, None),
    ("batting", "season", "title_ops", 1, "OPS 1위", "rare", None, None),
    ("batting", "season", "title_wrc_plus", 1, "wRC+ 1위", "rare", None, None),
    ("batting", "season", "title_h", 1, "안타왕", "rare", None, None),
    ("batting", "season", "title_r", 1, "득점왕", "rare", None, None),
    ("batting", "season", "title_obp", 1, "출루왕", "rare", None, None),
    ("batting", "season", "triple_crown_batting", 1, "타자 트리플크라운", "legendary", None, None),
    ("batting", "season", "award_bat_wm", 1, "이주의/이달의 타자상", "common", None, None),
    ("batting", "season", "award_bat_pos", 1, "포지션별 타격상", "rare", None, None),

    ("pitching", "season", "title_era", 1, "ERA 1위", "rare", None, None),
    ("pitching", "season", "title_fip", 1, "FIP 1위", "rare", None, None),
    ("pitching", "season", "title_era_minus", 1, "ERA- 1위", "rare", None, None),
    ("pitching", "season", "title_fip_minus", 1, "FIP- 1위", "rare", None, None),
    ("pitching", "season", "title_w", 1, "다승왕", "rare", None, None),
    ("pitching", "season", "title_k", 1, "탈삼진왕", "rare", None, None),
    ("pitching", "season", "title_sv", 1, "구원왕(세이브)", "rare", None, None),
    ("pitching", "season", "title_hld", 1, "홀드왕", "rare", None, None),
    ("pitching", "season", "title_ip", 1, "최다이닝 1위", "rare", None, None),
    ("pitching", "season", "title_wpct", 1, "승률왕", "rare", None, None),
    ("pitching", "season", "triple_crown_pitching", 1, "투수 트리플크라운", "legendary", None, None),
    ("pitching", "season", "award_pit_wm", 1, "이주의/이달의 투수상", "common", None, None),
    ("pitching", "season", "award_reliever", 1, "구원투수상", "epic", None, None),
    ("pitching", "season", "award_cy", 1, "사이영상", "legendary", None, None),

    ("common", "season", "award_allstar", 1, "올스타 출전/선정", "rare", None, None),
    ("common", "season", "award_rookie_wm", 1, "이주의/이달의 신인상", "common", None, None),
    ("common", "season", "award_roy", 1, "신인왕", "epic", None, None),
    ("common", "season", "award_defense", 1, "포지션별 수비상", "rare", None, None),
    ("common", "season", "award_mvp", 1, "리그 MVP", "legendary", None, None),

    # =========================================================================
    # 3. 통산 기록 (career)
    # =========================================================================
    # ---- 통산 - 타자 데뷔 첫 기록 ----
    ("batting", "career", "h", 1, "데뷔 첫 안타", "common", None, None),
    ("batting", "career", "hr", 1, "데뷔 첫 홈런", "rare", None, None),
    ("batting", "career", "r", 1, "데뷔 첫 득점", "common", None, None),
    ("batting", "career", "rbi", 1, "데뷔 첫 타점", "common", None, None),
    ("batting", "career", "sb", 1, "데뷔 첫 도루", "common", None, None),

    # ---- 통산 - 타자 ----
    ("batting", "career", "g", 1000, "통산 1,000경기", "common", 950, None),
    ("batting", "career", "g", 1500, "통산 1,500경기", "rare", 1450, None),
    ("batting", "career", "g", 2000, "통산 2,000경기", "epic", 1940, None),
    ("batting", "career", "g", 2500, "통산 2,500경기", "legendary", 2430, None),
    ("batting", "career", "g", 3000, "통산 3,000경기", "legendary", 2930, None),
    ("batting", "career", "g", 3500, "통산 3,500경기", "legendary", 3430, None),
    ("batting", "career", "g", 4000, "통산 4,000+경기", "legendary", 3930, None),

    ("batting", "career", "avg", 275, "통산 타율 .275+ (은퇴)", "common", None, "career_avg"),
    ("batting", "career", "avg", 300, "통산 타율 .300+ (은퇴)", "epic", None, "career_avg"),
    ("batting", "career", "avg", 325, "통산 타율 .325+ (은퇴)", "legendary", None, "career_avg"),
    ("batting", "career", "avg", 350, "통산 타율 .350+ (은퇴)", "legendary", None, "career_avg"),

    ("batting", "career", "obp", 350, "통산 출루율 .350+ (은퇴)", "common", None, "career_obp"),
    ("batting", "career", "obp", 375, "통산 출루율 .375+ (은퇴)", "rare", None, "career_obp"),
    ("batting", "career", "obp", 400, "통산 출루율 .400+ (은퇴)", "epic", None, "career_obp"),
    ("batting", "career", "obp", 425, "통산 출루율 .425+ (은퇴)", "legendary", None, "career_obp"),
    ("batting", "career", "obp", 450, "통산 출루율 .450+ (은퇴)", "legendary", None, "career_obp"),

    ("batting", "career", "ops", 800, "통산 OPS 0.800+ (은퇴)", "common", None, "career_ops"),
    ("batting", "career", "ops", 900, "통산 OPS 0.900+ (은퇴)", "rare", None, "career_ops"),
    ("batting", "career", "ops", 1000, "통산 OPS 1.000+ (은퇴)", "epic", None, "career_ops"),
    ("batting", "career", "ops", 1100, "통산 OPS 1.100+ (은퇴)", "legendary", None, "career_ops"),
    ("batting", "career", "ops", 1200, "통산 OPS 1.200+ (은퇴)", "legendary", None, "career_ops"),

    ("batting", "career", "wrc_plus", 120, "통산 wRC+ 120+ (은퇴)", "common", None, "career_wrc_plus"),
    ("batting", "career", "wrc_plus", 140, "통산 wRC+ 140+ (은퇴)", "rare", None, "career_wrc_plus"),
    ("batting", "career", "wrc_plus", 160, "통산 wRC+ 160+ (은퇴)", "epic", None, "career_wrc_plus"),
    ("batting", "career", "wrc_plus", 180, "통산 wRC+ 180+ (은퇴)", "legendary", None, "career_wrc_plus"),
    ("batting", "career", "wrc_plus", 200, "통산 wRC+ 200+ (은퇴)", "legendary", None, "career_wrc_plus"),

    ("batting", "career", "h", 1000, "통산 1,000안타", "common", 950, None),
    ("batting", "career", "h", 1500, "통산 1,500안타", "common", 1450, None),
    ("batting", "career", "h", 2000, "통산 2,000안타", "rare", 1920, None),
    ("batting", "career", "h", 2500, "통산 2,500안타", "epic", 2420, None),
    ("batting", "career", "h", 3000, "통산 3,000안타", "legendary", 2900, None),
    ("batting", "career", "h", 3500, "통산 3,500안타", "legendary", 3400, None),
    ("batting", "career", "h", 4000, "통산 4,000+안타", "legendary", 3900, None),

    ("batting", "career", "bb", 750, "통산 750볼넷", "common", 710, None),
    ("batting", "career", "bb", 1000, "통산 1,000볼넷", "rare", 960, None),
    ("batting", "career", "bb", 1250, "통산 1,250볼넷", "rare", 1200, None),
    ("batting", "career", "bb", 1500, "통산 1,500볼넷", "epic", 1450, None),
    ("batting", "career", "bb", 1750, "통산 1,750볼넷", "epic", 1700, None),
    ("batting", "career", "bb", 2000, "통산 2,000볼넷", "legendary", 1950, None),
    ("batting", "career", "bb", 2500, "통산 2,500+볼넷", "legendary", 2430, None),

    ("batting", "career", "hr", 200, "통산 200홈런", "common", 185, None),
    ("batting", "career", "hr", 300, "통산 300홈런", "rare", 285, None),
    ("batting", "career", "hr", 400, "통산 400홈런", "epic", 385, None),
    ("batting", "career", "hr", 500, "통산 500홈런", "legendary", 480, None),
    ("batting", "career", "hr", 600, "통산 600홈런", "legendary", 580, None),
    ("batting", "career", "hr", 700, "통산 700홈런", "legendary", 680, None),
    ("batting", "career", "hr", 800, "통산 800+홈런", "legendary", 780, None),

    ("batting", "career", "r", 750, "통산 750득점", "common", 710, None),
    ("batting", "career", "r", 1000, "통산 1,000득점", "rare", 960, None),
    ("batting", "career", "r", 1250, "통산 1,250득점", "rare", 1200, None),
    ("batting", "career", "r", 1500, "통산 1,500득점", "epic", 1450, None),
    ("batting", "career", "r", 1750, "통산 1,750득점", "epic", 1700, None),
    ("batting", "career", "r", 2000, "통산 2,000득점", "legendary", 1950, None),
    ("batting", "career", "r", 2250, "통산 2,250+득점", "legendary", 2200, None),

    ("batting", "career", "rbi", 1000, "통산 1,000타점", "rare", 960, None),
    ("batting", "career", "rbi", 1250, "통산 1,250타점", "rare", 1200, None),
    ("batting", "career", "rbi", 1500, "통산 1,500타점", "epic", 1450, None),
    ("batting", "career", "rbi", 1750, "통산 1,750타점", "epic", 1700, None),
    ("batting", "career", "rbi", 2000, "통산 2,000타점", "legendary", 1950, None),
    ("batting", "career", "rbi", 2250, "통산 2,250타점", "legendary", 2200, None),
    ("batting", "career", "rbi", 2500, "통산 2,500+타점", "legendary", 2440, None),

    ("batting", "career", "sb", 200, "통산 200도루", "common", 185, None),
    ("batting", "career", "sb", 300, "통산 300도루", "rare", 285, None),
    ("batting", "career", "sb", 400, "통산 400도루", "rare", 385, None),
    ("batting", "career", "sb", 500, "통산 500도루", "epic", 480, None),
    ("batting", "career", "sb", 600, "통산 600도루", "epic", 580, None),
    ("batting", "career", "sb", 700, "통산 700도루", "legendary", 680, None),
    ("batting", "career", "sb", 800, "통산 800도루", "legendary", 780, None),
    ("batting", "career", "sb", 900, "통산 900도루", "legendary", 880, None),
    ("batting", "career", "sb", 1000, "통산 1,000+도루", "legendary", 980, None),

    # ---- 통산 - 투수 데뷔 첫 기록 ----
    ("pitching", "career", "k", 1, "데뷔 첫 탈삼진", "common", None, None),
    ("pitching", "career", "first_start_w", 1, "데뷔 첫 선발승", "rare", None, None),
    ("pitching", "career", "first_relief_w", 1, "데뷔 첫 구원승", "common", None, None),
    ("pitching", "career", "sv", 1, "데뷔 첫 세이브", "rare", None, None),
    ("pitching", "career", "hld", 1, "데뷔 첫 홀드", "common", None, None),

    # ---- 통산 - 투수 ----
    ("pitching", "career", "g", 500, "통산 500등판", "common", 470, None),
    ("pitching", "career", "g", 600, "통산 600등판", "common", 570, None),
    ("pitching", "career", "g", 700, "통산 700등판", "rare", 670, None),
    ("pitching", "career", "g", 800, "통산 800등판", "epic", 770, None),
    ("pitching", "career", "g", 900, "통산 900등판", "epic", 870, None),
    ("pitching", "career", "g", 1000, "통산 1,000+등판", "legendary", 960, None),

    ("pitching", "career", "gs", 200, "통산 200선발", "common", 185, None),
    ("pitching", "career", "gs", 250, "통산 250선발", "common", 235, None),
    ("pitching", "career", "gs", 300, "통산 300선발", "rare", 285, None),
    ("pitching", "career", "gs", 350, "통산 350선발", "rare", 335, None),
    ("pitching", "career", "gs", 400, "통산 400선발", "epic", 385, None),
    ("pitching", "career", "gs", 450, "통산 450선발", "epic", 435, None),
    ("pitching", "career", "gs", 500, "통산 500+선발", "legendary", 485, None),

    ("pitching", "career", "era", 300, "통산 ERA 3.00 이하 (은퇴)", "rare", None, "career_era"),
    ("pitching", "career", "era", 250, "통산 ERA 2.50 이하 (은퇴)", "epic", None, "career_era"),
    ("pitching", "career", "era", 200, "통산 ERA 2.00 이하 (은퇴)", "legendary", None, "career_era"),
    ("pitching", "career", "era", 150, "통산 ERA 1.50 이하 (은퇴)", "legendary", None, "career_era"),
    ("pitching", "career", "era", 100, "통산 ERA 1.00 이하 (은퇴)", "legendary", None, "career_era"),

    ("pitching", "career", "fip", 300, "통산 FIP 3.00 이하 (은퇴)", "rare", None, "career_fip"),
    ("pitching", "career", "fip", 250, "통산 FIP 2.50 이하 (은퇴)", "epic", None, "career_fip"),
    ("pitching", "career", "fip", 200, "통산 FIP 2.00 이하 (은퇴)", "legendary", None, "career_fip"),
    ("pitching", "career", "fip", 150, "통산 FIP 1.50 이하 (은퇴)", "legendary", None, "career_fip"),
    ("pitching", "career", "fip", 100, "통산 FIP 1.00 이하 (은퇴)", "legendary", None, "career_fip"),

    ("pitching", "career", "era_minus", 80, "통산 ERA- 80 이하 (은퇴)", "rare", None, "career_era_minus"),
    ("pitching", "career", "era_minus", 70, "통산 ERA- 70 이하 (은퇴)", "epic", None, "career_era_minus"),
    ("pitching", "career", "era_minus", 60, "통산 ERA- 60 이하 (은퇴)", "legendary", None, "career_era_minus"),
    ("pitching", "career", "era_minus", 50, "통산 ERA- 50 이하 (은퇴)", "legendary", None, "career_era_minus"),

    ("pitching", "career", "fip_minus", 80, "통산 FIP- 80 이하 (은퇴)", "rare", None, "career_fip_minus"),
    ("pitching", "career", "fip_minus", 70, "통산 FIP- 70 이하 (은퇴)", "epic", None, "career_fip_minus"),
    ("pitching", "career", "fip_minus", 60, "통산 FIP- 60 이하 (은퇴)", "legendary", None, "career_fip_minus"),
    ("pitching", "career", "fip_minus", 50, "통산 FIP- 50 이하 (은퇴)", "legendary", None, "career_fip_minus"),

    ("pitching", "career", "w", 100, "통산 100승", "common", 92, None),
    ("pitching", "career", "w", 150, "통산 150승", "rare", 142, None),
    ("pitching", "career", "w", 200, "통산 200승", "epic", 190, None),
    ("pitching", "career", "w", 250, "통산 250승", "legendary", 240, None),
    ("pitching", "career", "w", 300, "통산 300승", "legendary", 290, None),
    ("pitching", "career", "w", 350, "통산 350승", "legendary", 340, None),
    ("pitching", "career", "w", 400, "통산 400+승", "legendary", 390, None),

    ("pitching", "career", "hld", 100, "통산 100홀드", "common", 90, None),
    ("pitching", "career", "hld", 150, "통산 150홀드", "rare", 140, None),
    ("pitching", "career", "hld", 200, "통산 200홀드", "epic", 188, None),
    ("pitching", "career", "hld", 250, "통산 250홀드", "legendary", 238, None),
    ("pitching", "career", "hld", 300, "통산 300+홀드", "legendary", 288, None),

    ("pitching", "career", "sv", 200, "통산 200세이브", "rare", 188, None),
    ("pitching", "career", "sv", 300, "통산 300세이브", "epic", 285, None),
    ("pitching", "career", "sv", 400, "통산 400세이브", "legendary", 385, None),
    ("pitching", "career", "sv", 500, "통산 500세이브", "legendary", 485, None),
    ("pitching", "career", "sv", 600, "통산 600세이브", "legendary", 585, None),
    ("pitching", "career", "sv", 700, "통산 700+세이브", "legendary", 685, None),

    ("pitching", "career", "ip", 1500, "통산 1,500이닝", "common", 1420, None),
    ("pitching", "career", "ip", 2000, "통산 2,000이닝", "rare", 1920, None),
    ("pitching", "career", "ip", 2500, "통산 2,500이닝", "epic", 2420, None),
    ("pitching", "career", "ip", 3000, "통산 3,000이닝", "legendary", 2900, None),
    ("pitching", "career", "ip", 3500, "통산 3,500이닝", "legendary", 3400, None),
    ("pitching", "career", "ip", 4000, "통산 4,000+이닝", "legendary", 3900, None),

    ("pitching", "career", "k", 1500, "통산 1,500탈삼진", "common", 1440, None),
    ("pitching", "career", "k", 2000, "통산 2,000탈삼진", "rare", 1930, None),
    ("pitching", "career", "k", 2500, "통산 2,500탈삼진", "epic", 2430, None),
    ("pitching", "career", "k", 3000, "통산 3,000탈삼진", "legendary", 2920, None),
    ("pitching", "career", "k", 3500, "통산 3,500탈삼진", "legendary", 3420, None),
    ("pitching", "career", "k", 4000, "통산 4,000+탈삼진", "legendary", 3920, None),

    # =========================================================================
    # 4. 연속 기록 (streak) - 끊기는 순간 1회 기록 (등급 분기용)
    # =========================================================================
    # ---- 연속 - 타자 ----
    ("batting", "streak", "consec_ab_h", 5, "5연타석 안타", "common", None, "streak_consec_ab_h"),
    ("batting", "streak", "consec_ab_h", 6, "6연타석 안타", "common", None, "streak_consec_ab_h"),
    ("batting", "streak", "consec_ab_h", 7, "7연타석 안타", "rare", None, "streak_consec_ab_h"),
    ("batting", "streak", "consec_ab_h", 8, "8연타석 안타", "epic", None, "streak_consec_ab_h"),
    ("batting", "streak", "consec_ab_h", 9, "9연타석 안타", "epic", None, "streak_consec_ab_h"),
    ("batting", "streak", "consec_ab_h", 10, "10연타석 안타", "legendary", None, "streak_consec_ab_h"),
    ("batting", "streak", "consec_ab_h", 12, "12+연타석 안타", "legendary", None, "streak_consec_ab_h"),

    ("batting", "streak", "consec_ab_hr", 2, "2연타석 홈런", "common", None, "streak_consec_ab_hr"),
    ("batting", "streak", "consec_ab_hr", 3, "3연타석 홈런", "epic", None, "streak_consec_ab_hr"),
    ("batting", "streak", "consec_ab_hr", 4, "4연타석 홈런", "legendary", None, "streak_consec_ab_hr"),
    ("batting", "streak", "consec_ab_hr", 5, "5+연타석 홈런", "legendary", None, "streak_consec_ab_hr"),

    ("batting", "streak", "streak_g", 100, "100경기 연속 출장", "common", None, "streak_g"),
    ("batting", "streak", "streak_g", 162, "162경기 연속 출장", "rare", None, "streak_g"),
    ("batting", "streak", "streak_g", 300, "300경기 연속 출장", "epic", None, "streak_g"),
    ("batting", "streak", "streak_g", 500, "500경기 연속 출장", "epic", None, "streak_g"),
    ("batting", "streak", "streak_g", 1000, "1,000경기 연속 출장", "legendary", None, "streak_g"),
    ("batting", "streak", "streak_g", 1500, "1,500경기 연속 출장", "legendary", None, "streak_g"),
    ("batting", "streak", "streak_g", 2000, "2,000+경기 연속 출장", "legendary", None, "streak_g"),

    ("batting", "streak", "streak_ob", 20, "20경기 연속 출루", "common", None, "streak_ob"),
    ("batting", "streak", "streak_ob", 30, "30경기 연속 출루", "rare", None, "streak_ob"),
    ("batting", "streak", "streak_ob", 40, "40경기 연속 출루", "epic", None, "streak_ob"),
    ("batting", "streak", "streak_ob", 50, "50경기 연속 출루", "epic", None, "streak_ob"),
    ("batting", "streak", "streak_ob", 60, "60경기 연속 출루", "legendary", None, "streak_ob"),
    ("batting", "streak", "streak_ob", 70, "70경기 연속 출루", "legendary", None, "streak_ob"),
    ("batting", "streak", "streak_ob", 80, "80+경기 연속 출루", "legendary", None, "streak_ob"),

    ("batting", "streak", "streak_h", 15, "15경기 연속 안타", "common", None, "streak_h"),
    ("batting", "streak", "streak_h", 20, "20경기 연속 안타", "rare", None, "streak_h"),
    ("batting", "streak", "streak_h", 25, "25경기 연속 안타", "epic", None, "streak_h"),
    ("batting", "streak", "streak_h", 30, "30경기 연속 안타", "epic", None, "streak_h"),
    ("batting", "streak", "streak_h", 40, "40경기 연속 안타", "legendary", None, "streak_h"),
    ("batting", "streak", "streak_h", 50, "50경기 연속 안타", "legendary", None, "streak_h"),
    ("batting", "streak", "streak_h", 60, "60+경기 연속 안타", "legendary", None, "streak_h"),

    ("batting", "streak", "streak_r", 8, "8경기 연속 득점", "common", None, "streak_r"),
    ("batting", "streak", "streak_r", 10, "10경기 연속 득점", "rare", None, "streak_r"),
    ("batting", "streak", "streak_r", 12, "12경기 연속 득점", "epic", None, "streak_r"),
    ("batting", "streak", "streak_r", 15, "15경기 연속 득점", "legendary", None, "streak_r"),
    ("batting", "streak", "streak_r", 18, "18경기 연속 득점", "legendary", None, "streak_r"),
    ("batting", "streak", "streak_r", 20, "20+경기 연속 득점", "legendary", None, "streak_r"),

    ("batting", "streak", "streak_rbi", 6, "6경기 연속 타점", "common", None, "streak_rbi"),
    ("batting", "streak", "streak_rbi", 8, "8경기 연속 타점", "rare", None, "streak_rbi"),
    ("batting", "streak", "streak_rbi", 10, "10경기 연속 타점", "epic", None, "streak_rbi"),
    ("batting", "streak", "streak_rbi", 12, "12경기 연속 타점", "epic", None, "streak_rbi"),
    ("batting", "streak", "streak_rbi", 15, "15경기 연속 타점", "legendary", None, "streak_rbi"),
    ("batting", "streak", "streak_rbi", 18, "18+경기 연속 타점", "legendary", None, "streak_rbi"),

    ("batting", "streak", "streak_hr", 4, "4경기 연속 홈런", "common", None, "streak_hr"),
    ("batting", "streak", "streak_hr", 5, "5경기 연속 홈런", "rare", None, "streak_hr"),
    ("batting", "streak", "streak_hr", 6, "6경기 연속 홈런", "epic", None, "streak_hr"),
    ("batting", "streak", "streak_hr", 7, "7경기 연속 홈런", "legendary", None, "streak_hr"),
    ("batting", "streak", "streak_hr", 8, "8경기 연속 홈런", "legendary", None, "streak_hr"),
    ("batting", "streak", "streak_hr", 9, "9+경기 연속 홈런", "legendary", None, "streak_hr"),

    ("batting", "streak", "streak_sb", 5, "5경기 연속 도루", "common", None, "streak_sb"),
    ("batting", "streak", "streak_sb", 7, "7경기 연속 도루", "rare", None, "streak_sb"),
    ("batting", "streak", "streak_sb", 10, "10경기 연속 도루", "epic", None, "streak_sb"),
    ("batting", "streak", "streak_sb", 12, "12경기 연속 도루", "legendary", None, "streak_sb"),
    ("batting", "streak", "streak_sb", 15, "15+경기 연속 도루", "legendary", None, "streak_sb"),

    # ---- 연속 - 투수 ----
    ("pitching", "streak", "consec_ab_k", 6, "6연타석 삼진", "common", None, "streak_consec_ab_k"),
    ("pitching", "streak", "consec_ab_k", 8, "8연타석 삼진", "rare", None, "streak_consec_ab_k"),
    ("pitching", "streak", "consec_ab_k", 10, "10연타석 삼진", "legendary", None, "streak_consec_ab_k"),
    ("pitching", "streak", "consec_ab_k", 12, "12+연타석 삼진", "legendary", None, "streak_consec_ab_k"),

    ("pitching", "streak", "streak_scoreless_ip", 20, "20이닝 연속 무실점", "common", None, "streak_scoreless_ip"),
    ("pitching", "streak", "streak_scoreless_ip", 30, "30이닝 연속 무실점", "rare", None, "streak_scoreless_ip"),
    ("pitching", "streak", "streak_scoreless_ip", 40, "40이닝 연속 무실점", "epic", None, "streak_scoreless_ip"),
    ("pitching", "streak", "streak_scoreless_ip", 50, "50이닝 연속 무실점", "legendary", None, "streak_scoreless_ip"),
    ("pitching", "streak", "streak_scoreless_ip", 60, "60+이닝 연속 무실점", "legendary", None, "streak_scoreless_ip"),

    ("pitching", "streak", "streak_nohit_ip", 9, "9이닝 연속 노히트", "rare", None, "streak_nohit_ip"),
    ("pitching", "streak", "streak_nohit_ip", 12, "12이닝 연속 노히트", "epic", None, "streak_nohit_ip"),
    ("pitching", "streak", "streak_nohit_ip", 15, "15이닝 연속 노히트", "legendary", None, "streak_nohit_ip"),
    ("pitching", "streak", "streak_nohit_ip", 18, "18이닝 연속 노히트", "legendary", None, "streak_nohit_ip"),
    ("pitching", "streak", "streak_nohit_ip", 20, "20+이닝 연속 노히트", "legendary", None, "streak_nohit_ip"),

    ("pitching", "streak", "streak_perfect_ip", 9, "9이닝 연속 퍼펙트", "epic", None, "streak_perfect_ip"),
    ("pitching", "streak", "streak_perfect_ip", 12, "12이닝 연속 퍼펙트", "legendary", None, "streak_perfect_ip"),
    ("pitching", "streak", "streak_perfect_ip", 15, "15이닝 연속 퍼펙트", "legendary", None, "streak_perfect_ip"),
    ("pitching", "streak", "streak_perfect_ip", 18, "18+이닝 연속 퍼펙트", "legendary", None, "streak_perfect_ip"),

    ("pitching", "streak", "streak_w", 8, "8연승", "common", None, "streak_w"),
    ("pitching", "streak", "streak_w", 10, "10연승", "rare", None, "streak_w"),
    ("pitching", "streak", "streak_w", 12, "12연승", "epic", None, "streak_w"),
    ("pitching", "streak", "streak_w", 15, "15연승", "legendary", None, "streak_w"),
    ("pitching", "streak", "streak_w", 20, "20+연승", "legendary", None, "streak_w"),

    ("pitching", "streak", "streak_hld", 10, "10연속 홀드", "common", None, "streak_hld"),
    ("pitching", "streak", "streak_hld", 15, "15연속 홀드", "rare", None, "streak_hld"),
    ("pitching", "streak", "streak_hld", 20, "20연속 홀드", "epic", None, "streak_hld"),
    ("pitching", "streak", "streak_hld", 25, "25연속 홀드", "legendary", None, "streak_hld"),
    ("pitching", "streak", "streak_hld", 30, "30+연속 홀드", "legendary", None, "streak_hld"),

    ("pitching", "streak", "streak_sv", 15, "15연속 세이브", "common", None, "streak_sv"),
    ("pitching", "streak", "streak_sv", 20, "20연속 세이브", "rare", None, "streak_sv"),
    ("pitching", "streak", "streak_sv", 30, "30연속 세이브", "epic", None, "streak_sv"),
    ("pitching", "streak", "streak_sv", 40, "40연속 세이브", "epic", None, "streak_sv"),
    ("pitching", "streak", "streak_sv", 50, "50연속 세이브", "legendary", None, "streak_sv"),
    ("pitching", "streak", "streak_sv", 60, "60연속 세이브", "legendary", None, "streak_sv"),
    ("pitching", "streak", "streak_sv", 80, "80+연속 세이브", "legendary", None, "streak_sv"),

    ("pitching", "streak", "streak_qs", 8, "8경기 연속 QS", "common", None, "streak_qs"),
    ("pitching", "streak", "streak_qs", 10, "10경기 연속 QS", "rare", None, "streak_qs"),
    ("pitching", "streak", "streak_qs", 12, "12경기 연속 QS", "epic", None, "streak_qs"),
    ("pitching", "streak", "streak_qs", 15, "15경기 연속 QS", "legendary", None, "streak_qs"),
    ("pitching", "streak", "streak_qs", 20, "20경기 연속 QS", "legendary", None, "streak_qs"),
    ("pitching", "streak", "streak_qs", 25, "25+경기 연속 QS", "legendary", None, "streak_qs"),

    ("pitching", "streak", "streak_qs_plus", 5, "5경기 연속 QS+", "common", None, "streak_qs_plus"),
    ("pitching", "streak", "streak_qs_plus", 7, "7경기 연속 QS+", "rare", None, "streak_qs_plus"),
    ("pitching", "streak", "streak_qs_plus", 10, "10경기 연속 QS+", "epic", None, "streak_qs_plus"),
    ("pitching", "streak", "streak_qs_plus", 12, "12경기 연속 QS+", "legendary", None, "streak_qs_plus"),
    ("pitching", "streak", "streak_qs_plus", 15, "15+경기 연속 QS+", "legendary", None, "streak_qs_plus"),

    # =========================================================================
    # 5. 포스트시즌 기록 (ps_game / ps_season / ps_career / ps_streak)
    # =========================================================================
    # ---- PS 단일 경기 (ps_game) - 타자 ----
    ("batting", "ps_game", "h", 3, "PS 경기 3안타", "common", None, "ps_game_hits"),
    ("batting", "ps_game", "h", 4, "PS 경기 4안타", "rare", None, "ps_game_hits"),
    ("batting", "ps_game", "h", 5, "PS 경기 5+안타", "legendary", None, "ps_game_hits"),

    ("batting", "ps_game", "hr", 2, "PS 경기 2홈런", "rare", None, "ps_game_hr"),
    ("batting", "ps_game", "hr", 3, "PS 경기 3홈런", "legendary", None, "ps_game_hr"),
    ("batting", "ps_game", "hr", 4, "PS 경기 4+홈런", "legendary", None, "ps_game_hr"),

    ("batting", "ps_game", "r", 3, "PS 경기 3득점", "common", None, "ps_game_r"),
    ("batting", "ps_game", "r", 4, "PS 경기 4득점", "rare", None, "ps_game_r"),
    ("batting", "ps_game", "r", 5, "PS 경기 5+득점", "legendary", None, "ps_game_r"),

    ("batting", "ps_game", "rbi", 4, "PS 경기 4타점", "common", None, "ps_game_rbi"),
    ("batting", "ps_game", "rbi", 5, "PS 경기 5타점", "rare", None, "ps_game_rbi"),
    ("batting", "ps_game", "rbi", 6, "PS 경기 6타점", "epic", None, "ps_game_rbi"),
    ("batting", "ps_game", "rbi", 7, "PS 경기 7+타점", "legendary", None, "ps_game_rbi"),

    ("batting", "ps_game", "sb", 2, "PS 경기 2도루", "common", None, "ps_game_sb"),
    ("batting", "ps_game", "sb", 3, "PS 경기 3도루", "epic", None, "ps_game_sb"),
    ("batting", "ps_game", "sb", 4, "PS 경기 4+도루", "legendary", None, "ps_game_sb"),

    # ---- PS 단일 경기 (ps_game) - 투수 ----
    ("pitching", "ps_game", "ip", 7, "PS 경기 7이닝", "common", None, "ps_game_ip"),
    ("pitching", "ps_game", "ip", 8, "PS 경기 8이닝", "rare", None, "ps_game_ip"),
    ("pitching", "ps_game", "ip", 9, "PS 경기 9+이닝", "epic", None, "ps_game_ip"),

    ("pitching", "ps_game", "k", 10, "PS 경기 10탈삼진", "rare", None, "ps_game_k"),
    ("pitching", "ps_game", "k", 12, "PS 경기 12탈삼진", "epic", None, "ps_game_k"),
    ("pitching", "ps_game", "k", 15, "PS 경기 15탈삼진", "legendary", None, "ps_game_k"),
    ("pitching", "ps_game", "k", 18, "PS 경기 18+탈삼진", "legendary", None, "ps_game_k"),

    # ---- 단일 시즌 PS (ps_season) - 타자 ----
    ("batting", "ps_season", "h", 15, "단일 PS 15안타", "rare", None, None),
    ("batting", "ps_season", "h", 20, "단일 PS 20안타", "epic", None, None),
    ("batting", "ps_season", "h", 25, "단일 PS 25안타", "legendary", None, None),
    ("batting", "ps_season", "h", 30, "단일 PS 30+안타", "legendary", None, None),

    ("batting", "ps_season", "hr", 5, "단일 PS 5홈런", "rare", None, None),
    ("batting", "ps_season", "hr", 7, "단일 PS 7홈런", "epic", None, None),
    ("batting", "ps_season", "hr", 10, "단일 PS 10홈런", "legendary", None, None),
    ("batting", "ps_season", "hr", 12, "단일 PS 12+홈런", "legendary", None, None),

    ("batting", "ps_season", "r", 12, "단일 PS 12득점", "rare", None, None),
    ("batting", "ps_season", "r", 15, "단일 PS 15득점", "epic", None, None),
    ("batting", "ps_season", "r", 20, "단일 PS 20득점", "legendary", None, None),
    ("batting", "ps_season", "r", 25, "단일 PS 25+득점", "legendary", None, None),

    ("batting", "ps_season", "rbi", 12, "단일 PS 12타점", "rare", None, None),
    ("batting", "ps_season", "rbi", 15, "단일 PS 15타점", "epic", None, None),
    ("batting", "ps_season", "rbi", 20, "단일 PS 20타점", "legendary", None, None),
    ("batting", "ps_season", "rbi", 25, "단일 PS 25+타점", "legendary", None, None),

    ("batting", "ps_season", "sb", 5, "단일 PS 5도루", "rare", None, None),
    ("batting", "ps_season", "sb", 8, "단일 PS 8도루", "epic", None, None),
    ("batting", "ps_season", "sb", 10, "단일 PS 10도루", "legendary", None, None),
    ("batting", "ps_season", "sb", 15, "단일 PS 15+도루", "legendary", None, None),

    # ---- 단일 시즌 PS (ps_season) - 투수 ----
    ("pitching", "ps_season", "g", 10, "단일 PS 10등판", "rare", None, None),
    ("pitching", "ps_season", "g", 12, "단일 PS 12등판", "epic", None, None),
    ("pitching", "ps_season", "g", 15, "단일 PS 15+등판", "legendary", None, None),

    ("pitching", "ps_season", "w", 3, "단일 PS 3승", "rare", None, None),
    ("pitching", "ps_season", "w", 4, "단일 PS 4승", "epic", None, None),
    ("pitching", "ps_season", "w", 5, "단일 PS 5승", "legendary", None, None),
    ("pitching", "ps_season", "w", 6, "단일 PS 6+승", "legendary", None, None),

    ("pitching", "ps_season", "hld", 4, "단일 PS 4홀드", "rare", None, None),
    ("pitching", "ps_season", "hld", 6, "단일 PS 6홀드", "epic", None, None),
    ("pitching", "ps_season", "hld", 8, "단일 PS 8홀드", "legendary", None, None),
    ("pitching", "ps_season", "hld", 10, "단일 PS 10+홀드", "legendary", None, None),

    ("pitching", "ps_season", "sv", 4, "단일 PS 4세이브", "rare", None, None),
    ("pitching", "ps_season", "sv", 6, "단일 PS 6세이브", "epic", None, None),
    ("pitching", "ps_season", "sv", 8, "단일 PS 8세이브", "legendary", None, None),
    ("pitching", "ps_season", "sv", 10, "단일 PS 10+세이브", "legendary", None, None),

    ("pitching", "ps_season", "ip", 25, "단일 PS 25이닝", "rare", None, None),
    ("pitching", "ps_season", "ip", 35, "단일 PS 35이닝", "epic", None, None),
    ("pitching", "ps_season", "ip", 45, "단일 PS 45이닝", "legendary", None, None),
    ("pitching", "ps_season", "ip", 55, "단일 PS 55+이닝", "legendary", None, None),

    ("pitching", "ps_season", "k", 25, "단일 PS 25탈삼진", "rare", None, None),
    ("pitching", "ps_season", "k", 35, "단일 PS 35탈삼진", "epic", None, None),
    ("pitching", "ps_season", "k", 45, "단일 PS 45탈삼진", "legendary", None, None),
    ("pitching", "ps_season", "k", 55, "단일 PS 55탈삼진", "legendary", None, None),
    ("pitching", "ps_season", "k", 60, "단일 PS 60+탈삼진", "legendary", None, None),

    # ---- 통산 PS (ps_career) - 타자 ----
    ("batting", "ps_career", "h", 1, "PS 데뷔 첫 안타", "common", None, None),
    ("batting", "ps_career", "hr", 1, "PS 데뷔 첫 홈런", "rare", None, None),
    ("batting", "ps_career", "r", 1, "PS 데뷔 첫 득점", "common", None, None),
    ("batting", "ps_career", "rbi", 1, "PS 데뷔 첫 타점", "common", None, None),
    ("batting", "ps_career", "sb", 1, "PS 데뷔 첫 도루", "common", None, None),

    ("batting", "ps_career", "g", 25, "PS 통산 25경기", "common", None, None),
    ("batting", "ps_career", "g", 50, "PS 통산 50경기", "rare", None, None),
    ("batting", "ps_career", "g", 75, "PS 통산 75경기", "epic", None, None),
    ("batting", "ps_career", "g", 100, "PS 통산 100경기", "legendary", None, None),
    ("batting", "ps_career", "g", 125, "PS 통산 125경기", "legendary", None, None),
    ("batting", "ps_career", "g", 150, "PS 통산 150+경기", "legendary", None, None),

    ("batting", "ps_career", "h", 25, "PS 통산 25안타", "common", None, None),
    ("batting", "ps_career", "h", 50, "PS 통산 50안타", "rare", None, None),
    ("batting", "ps_career", "h", 75, "PS 통산 75안타", "epic", None, None),
    ("batting", "ps_career", "h", 100, "PS 통산 100안타", "legendary", None, None),
    ("batting", "ps_career", "h", 150, "PS 통산 150안타", "legendary", None, None),
    ("batting", "ps_career", "h", 200, "PS 통산 200+안타", "legendary", None, None),

    ("batting", "ps_career", "hr", 5, "PS 통산 5홈런", "common", None, None),
    ("batting", "ps_career", "hr", 10, "PS 통산 10홈런", "rare", None, None),
    ("batting", "ps_career", "hr", 15, "PS 통산 15홈런", "epic", None, None),
    ("batting", "ps_career", "hr", 20, "PS 통산 20홈런", "legendary", None, None),
    ("batting", "ps_career", "hr", 25, "PS 통산 25홈런", "legendary", None, None),
    ("batting", "ps_career", "hr", 30, "PS 통산 30+홈런", "legendary", None, None),

    ("batting", "ps_career", "r", 20, "PS 통산 20득점", "common", None, None),
    ("batting", "ps_career", "r", 40, "PS 통산 40득점", "rare", None, None),
    ("batting", "ps_career", "r", 60, "PS 통산 60득점", "epic", None, None),
    ("batting", "ps_career", "r", 80, "PS 통산 80득점", "legendary", None, None),
    ("batting", "ps_career", "r", 100, "PS 통산 100득점", "legendary", None, None),
    ("batting", "ps_career", "r", 120, "PS 통산 120+득점", "legendary", None, None),

    ("batting", "ps_career", "rbi", 20, "PS 통산 20타점", "common", None, None),
    ("batting", "ps_career", "rbi", 40, "PS 통산 40타점", "rare", None, None),
    ("batting", "ps_career", "rbi", 60, "PS 통산 60타점", "epic", None, None),
    ("batting", "ps_career", "rbi", 80, "PS 통산 80타점", "legendary", None, None),
    ("batting", "ps_career", "rbi", 100, "PS 통산 100+타점", "legendary", None, None),

    ("batting", "ps_career", "sb", 10, "PS 통산 10도루", "rare", None, None),
    ("batting", "ps_career", "sb", 15, "PS 통산 15도루", "epic", None, None),
    ("batting", "ps_career", "sb", 20, "PS 통산 20도루", "epic", None, None),
    ("batting", "ps_career", "sb", 30, "PS 통산 30도루", "legendary", None, None),
    ("batting", "ps_career", "sb", 40, "PS 통산 40+도루", "legendary", None, None),

    # ---- 통산 PS (ps_career) - 투수 ----
    ("pitching", "ps_career", "k", 1, "PS 데뷔 첫 탈삼진", "common", None, None),
    ("pitching", "ps_career", "first_start_w", 1, "PS 데뷔 첫 선발승", "rare", None, None),
    ("pitching", "ps_career", "first_relief_w", 1, "PS 데뷔 첫 구원승", "common", None, None),
    ("pitching", "ps_career", "sv", 1, "PS 데뷔 첫 세이브", "rare", None, None),
    ("pitching", "ps_career", "hld", 1, "PS 데뷔 첫 홀드", "common", None, None),

    ("pitching", "ps_career", "g", 20, "PS 통산 20등판", "common", None, None),
    ("pitching", "ps_career", "g", 40, "PS 통산 40등판", "rare", None, None),
    ("pitching", "ps_career", "g", 60, "PS 통산 60등판", "epic", None, None),
    ("pitching", "ps_career", "g", 80, "PS 통산 80등판", "legendary", None, None),
    ("pitching", "ps_career", "g", 100, "PS 통산 100+등판", "legendary", None, None),

    ("pitching", "ps_career", "w", 5, "PS 통산 5승", "common", None, None),
    ("pitching", "ps_career", "w", 10, "PS 통산 10승", "epic", None, None),
    ("pitching", "ps_career", "w", 15, "PS 통산 15승", "legendary", None, None),
    ("pitching", "ps_career", "w", 20, "PS 통산 20+승", "legendary", None, None),

    ("pitching", "ps_career", "hld", 10, "PS 통산 10홀드", "rare", None, None),
    ("pitching", "ps_career", "hld", 15, "PS 통산 15홀드", "epic", None, None),
    ("pitching", "ps_career", "hld", 20, "PS 통산 20홀드", "legendary", None, None),
    ("pitching", "ps_career", "hld", 25, "PS 통산 25홀드", "legendary", None, None),
    ("pitching", "ps_career", "hld", 30, "PS 통산 30+홀드", "legendary", None, None),

    ("pitching", "ps_career", "sv", 5, "PS 통산 5세이브", "common", None, None),
    ("pitching", "ps_career", "sv", 10, "PS 통산 10세이브", "rare", None, None),
    ("pitching", "ps_career", "sv", 15, "PS 통산 15세이브", "epic", None, None),
    ("pitching", "ps_career", "sv", 20, "PS 통산 20세이브", "legendary", None, None),
    ("pitching", "ps_career", "sv", 30, "PS 통산 30세이브", "legendary", None, None),
    ("pitching", "ps_career", "sv", 40, "PS 통산 40+세이브", "legendary", None, None),

    ("pitching", "ps_career", "ip", 50, "PS 통산 50이닝", "common", None, None),
    ("pitching", "ps_career", "ip", 100, "PS 통산 100이닝", "rare", None, None),
    ("pitching", "ps_career", "ip", 150, "PS 통산 150이닝", "epic", None, None),
    ("pitching", "ps_career", "ip", 200, "PS 통산 200이닝", "legendary", None, None),
    ("pitching", "ps_career", "ip", 250, "PS 통산 250이닝", "legendary", None, None),
    ("pitching", "ps_career", "ip", 300, "PS 통산 300+이닝", "legendary", None, None),

    ("pitching", "ps_career", "k", 50, "PS 통산 50탈삼진", "common", None, None),
    ("pitching", "ps_career", "k", 100, "PS 통산 100탈삼진", "rare", None, None),
    ("pitching", "ps_career", "k", 150, "PS 통산 150탈삼진", "epic", None, None),
    ("pitching", "ps_career", "k", 200, "PS 통산 200탈삼진", "legendary", None, None),
    ("pitching", "ps_career", "k", 250, "PS 통산 250탈삼진", "legendary", None, None),
    ("pitching", "ps_career", "k", 300, "PS 통산 300+탈삼진", "legendary", None, None),

    # ---- 연속 PS (ps_streak) - 타자 ----
    ("batting", "ps_streak", "streak_g", 20, "PS 20경기 연속 출장", "rare", None, "ps_streak_g"),
    ("batting", "ps_streak", "streak_g", 30, "PS 30경기 연속 출장", "epic", None, "ps_streak_g"),
    ("batting", "ps_streak", "streak_g", 50, "PS 50경기 연속 출장", "legendary", None, "ps_streak_g"),
    ("batting", "ps_streak", "streak_g", 75, "PS 75+경기 연속 출장", "legendary", None, "ps_streak_g"),

    ("batting", "ps_streak", "streak_h", 10, "PS 10경기 연속 안타", "rare", None, "ps_streak_h"),
    ("batting", "ps_streak", "streak_h", 12, "PS 12경기 연속 안타", "epic", None, "ps_streak_h"),
    ("batting", "ps_streak", "streak_h", 15, "PS 15경기 연속 안타", "legendary", None, "ps_streak_h"),
    ("batting", "ps_streak", "streak_h", 18, "PS 18경기 연속 안타", "legendary", None, "ps_streak_h"),
    ("batting", "ps_streak", "streak_h", 20, "PS 20+경기 연속 안타", "legendary", None, "ps_streak_h"),

    ("batting", "ps_streak", "streak_hr", 3, "PS 3경기 연속 홈런", "rare", None, "ps_streak_hr"),
    ("batting", "ps_streak", "streak_hr", 4, "PS 4경기 연속 홈런", "epic", None, "ps_streak_hr"),
    ("batting", "ps_streak", "streak_hr", 5, "PS 5경기 연속 홈런", "legendary", None, "ps_streak_hr"),
    ("batting", "ps_streak", "streak_hr", 6, "PS 6경기 연속 홈런", "legendary", None, "ps_streak_hr"),
    ("batting", "ps_streak", "streak_hr", 7, "PS 7+경기 연속 홈런", "legendary", None, "ps_streak_hr"),

    ("batting", "ps_streak", "streak_r", 5, "PS 5경기 연속 득점", "rare", None, "ps_streak_r"),
    ("batting", "ps_streak", "streak_r", 7, "PS 7경기 연속 득점", "epic", None, "ps_streak_r"),
    ("batting", "ps_streak", "streak_r", 10, "PS 10경기 연속 득점", "legendary", None, "ps_streak_r"),
    ("batting", "ps_streak", "streak_r", 12, "PS 12+경기 연속 득점", "legendary", None, "ps_streak_r"),

    ("batting", "ps_streak", "streak_rbi", 5, "PS 5경기 연속 타점", "rare", None, "ps_streak_rbi"),
    ("batting", "ps_streak", "streak_rbi", 7, "PS 7경기 연속 타점", "epic", None, "ps_streak_rbi"),
    ("batting", "ps_streak", "streak_rbi", 10, "PS 10경기 연속 타점", "legendary", None, "ps_streak_rbi"),
    ("batting", "ps_streak", "streak_rbi", 12, "PS 12+경기 연속 타점", "legendary", None, "ps_streak_rbi"),

    ("batting", "ps_streak", "streak_sb", 3, "PS 3경기 연속 도루", "rare", None, "ps_streak_sb"),
    ("batting", "ps_streak", "streak_sb", 5, "PS 5경기 연속 도루", "epic", None, "ps_streak_sb"),
    ("batting", "ps_streak", "streak_sb", 7, "PS 7+경기 연속 도루", "legendary", None, "ps_streak_sb"),

    # ---- 연속 PS (ps_streak) - 투수 ----
    ("pitching", "ps_streak", "streak_w", 4, "PS 4연승", "rare", None, "ps_streak_w"),
    ("pitching", "ps_streak", "streak_w", 6, "PS 6연승", "epic", None, "ps_streak_w"),
    ("pitching", "ps_streak", "streak_w", 8, "PS 8연승", "legendary", None, "ps_streak_w"),
    ("pitching", "ps_streak", "streak_w", 10, "PS 10+연승", "legendary", None, "ps_streak_w"),

    ("pitching", "ps_streak", "streak_hld", 4, "PS 4연속 홀드", "rare", None, "ps_streak_hld"),
    ("pitching", "ps_streak", "streak_hld", 6, "PS 6연속 홀드", "epic", None, "ps_streak_hld"),
    ("pitching", "ps_streak", "streak_hld", 8, "PS 8연속 홀드", "legendary", None, "ps_streak_hld"),
    ("pitching", "ps_streak", "streak_hld", 10, "PS 10+연속 홀드", "legendary", None, "ps_streak_hld"),

    ("pitching", "ps_streak", "streak_sv", 5, "PS 5연속 세이브", "rare", None, "ps_streak_sv"),
    ("pitching", "ps_streak", "streak_sv", 8, "PS 8연속 세이브", "epic", None, "ps_streak_sv"),
    ("pitching", "ps_streak", "streak_sv", 10, "PS 10연속 세이브", "legendary", None, "ps_streak_sv"),
    ("pitching", "ps_streak", "streak_sv", 15, "PS 15연속 세이브", "legendary", None, "ps_streak_sv"),
    ("pitching", "ps_streak", "streak_sv", 20, "PS 20+연속 세이브", "legendary", None, "ps_streak_sv"),

    ("pitching", "ps_streak", "streak_scoreless_ip", 15, "PS 15이닝 연속 무실점", "rare", None, "ps_streak_scoreless_ip"),
    ("pitching", "ps_streak", "streak_scoreless_ip", 20, "PS 20이닝 연속 무실점", "epic", None, "ps_streak_scoreless_ip"),
    ("pitching", "ps_streak", "streak_scoreless_ip", 30, "PS 30이닝 연속 무실점", "legendary", None, "ps_streak_scoreless_ip"),
    ("pitching", "ps_streak", "streak_scoreless_ip", 35, "PS 35+이닝 연속 무실점", "legendary", None, "ps_streak_scoreless_ip"),
]
