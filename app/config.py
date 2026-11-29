from pathlib import Path

DEFAULT_OOTP_SAVES_DIR = Path.home() / "Documents" / "Out of the Park Developments" / "OOTP Baseball 27" / "saved_games"
APP_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = APP_DATA_DIR / "milestone_tracker.db"

# Default milestone rules (editable in Settings -> 마일스톤 기준 · 등급)
# Tuple format:
#   (stat_type, scope, stat_key, threshold, label, tier, countdown_start, group_key)
# Notes on rate stats:
#   - Batting rate keys: 'avg', 'obp', 'ops' -> threshold stored as int * 1000 (e.g., 300 = .300, 1000 = 1.000)
#   - Pitching rate keys: 'era', 'fip' -> threshold stored as int * 100 (e.g., 250 = 2.50, LOWER is better!)
#   - Pitching innings key: 'ip' -> threshold in full innings (e.g., 200 = 200.0 IP = 600 outs)
DEFAULT_MILESTONE_RULES = [
    # ---- Batting - Debut First Records (Career) ----
    ("batting", "career", "h", 1, "데뷔 첫 안타", "common", None, None),
    ("batting", "career", "hr", 1, "데뷔 첫 홈런", "rare", None, None),
    ("batting", "career", "rbi", 1, "데뷔 첫 타점", "common", None, None),
    ("batting", "career", "sb", 1, "데뷔 첫 도루", "common", None, None),

    # ---- Batting - Career (Cumulative) ----
    ("batting", "career", "g", 1000, "통산 1,000경기", "common", 950, None),
    ("batting", "career", "g", 1500, "통산 1,500경기", "rare", 1450, None),
    ("batting", "career", "g", 2000, "통산 2,000경기", "epic", 1940, None),
    ("batting", "career", "g", 2500, "통산 2,500경기", "legendary", 2430, None),

    ("batting", "career", "h", 1000, "통산 1,000안타", "common", 950, None),
    ("batting", "career", "h", 1500, "통산 1,500안타", "common", 1450, None),
    ("batting", "career", "h", 2000, "통산 2,000안타", "rare", 1920, None),
    ("batting", "career", "h", 2500, "통산 2,500안타", "epic", 2420, None),
    ("batting", "career", "h", 3000, "통산 3,000안타", "legendary", 2900, None),

    ("batting", "career", "hr", 100, "통산 100홈런", "common", 90, None),
    ("batting", "career", "hr", 200, "통산 200홈런", "common", 185, None),
    ("batting", "career", "hr", 300, "통산 300홈런", "rare", 285, None),
    ("batting", "career", "hr", 400, "통산 400홈런", "epic", 385, None),
    ("batting", "career", "hr", 500, "통산 500홈런", "legendary", 480, None),
    ("batting", "career", "hr", 600, "통산 600홈런", "legendary", 580, None),

    ("batting", "career", "rbi", 500, "통산 500타점", "common", 470, None),
    ("batting", "career", "rbi", 1000, "통산 1,000타점", "rare", 960, None),
    ("batting", "career", "rbi", 1500, "통산 1,500타점", "epic", 1450, None),

    ("batting", "career", "r", 1000, "통산 1,000득점", "rare", 960, None),
    ("batting", "career", "r", 1500, "통산 1,500득점", "epic", 1450, None),

    ("batting", "career", "sb", 200, "통산 200도루", "common", 185, None),
    ("batting", "career", "sb", 300, "통산 300도루", "rare", 285, None),
    ("batting", "career", "sb", 500, "통산 500도루", "legendary", 480, None),

    ("batting", "career", "bb", 1000, "통산 1,000볼넷", "rare", 960, None),
    ("batting", "career", "bb", 1500, "통산 1,500볼넷", "epic", 1450, None),

    # Batting - Career Rate Stats (Evaluated after retirement, MLB qual: PA >= 3,000)
    ("batting", "career", "avg", 300, "통산 타율 .300+ (은퇴)", "epic", None, "career_avg"),
    ("batting", "career", "obp", 400, "통산 출루율 .400+ (은퇴)", "epic", None, "career_obp"),
    ("batting", "career", "ops", 900, "통산 OPS .900+ (은퇴)", "rare", None, "career_ops"),
    ("batting", "career", "ops", 1000, "통산 OPS 1.000+ (은퇴)", "legendary", None, "career_ops"),

    # ---- Batting - Season ----
    ("batting", "season", "h", 200, "시즌 200안타", "epic", 180, None),
    ("batting", "season", "hr", 30, "시즌 30홈런", "common", 25, None),
    ("batting", "season", "hr", 40, "시즌 40홈런", "rare", 35, None),
    ("batting", "season", "hr", 50, "시즌 50홈런", "epic", 45, None),
    ("batting", "season", "hr", 60, "시즌 60홈런", "legendary", 54, None),
    ("batting", "season", "rbi", 100, "시즌 100타점", "common", 88, None),
    ("batting", "season", "rbi", 120, "시즌 120타점", "rare", 108, None),
    ("batting", "season", "r", 100, "시즌 100득점", "common", 88, None),
    ("batting", "season", "r", 120, "시즌 120득점", "rare", 108, None),
    ("batting", "season", "bb", 100, "시즌 100볼넷", "common", 88, None),
    ("batting", "season", "bb", 120, "시즌 120볼넷", "rare", 108, None),
    ("batting", "season", "sb", 40, "시즌 40도루", "rare", 34, None),
    ("batting", "season", "sb", 60, "시즌 60도루", "epic", 52, None),

    # Batting - Season Rate Stats (Evaluated after season ends, MLB qual: PA >= 3.1 * G_team)
    ("batting", "season", "avg", 300, "시즌 타율 .300+", "common", None, "season_avg"),
    ("batting", "season", "avg", 330, "시즌 타율 .330+", "rare", None, "season_avg"),
    ("batting", "season", "avg", 350, "시즌 타율 .350+", "epic", None, "season_avg"),
    ("batting", "season", "obp", 400, "시즌 출루율 .400+", "rare", None, "season_obp"),
    ("batting", "season", "obp", 450, "시즌 출루율 .450+", "epic", None, "season_obp"),
    ("batting", "season", "ops", 900, "시즌 OPS .900+", "common", None, "season_ops"),
    ("batting", "season", "ops", 1000, "시즌 OPS 1.000+", "epic", None, "season_ops"),
    ("batting", "season", "ops", 1100, "시즌 OPS 1.100+", "legendary", None, "season_ops"),

    # ---- Pitching - Debut First Records (Career) ----
    ("pitching", "career", "k", 1, "데뷔 첫 탈삼진", "common", None, None),
    ("pitching", "career", "first_start_w", 1, "데뷔 첫 선발승", "rare", None, None),
    ("pitching", "career", "first_relief_w", 1, "데뷔 첫 구원승", "common", None, None),
    ("pitching", "career", "sv", 1, "데뷔 첫 세이브", "rare", None, None),
    ("pitching", "career", "hld", 1, "데뷔 첫 홀드", "common", None, None),

    # ---- Pitching - Career (Cumulative) ----
    ("pitching", "career", "g", 500, "통산 500등판", "common", 470, None),
    ("pitching", "career", "g", 700, "통산 700등판", "rare", 670, None),
    ("pitching", "career", "g", 1000, "통산 1,000등판", "legendary", 960, None),

    ("pitching", "career", "gs", 300, "통산 300선발", "common", 285, None),
    ("pitching", "career", "gs", 400, "통산 400선발", "rare", 385, None),
    ("pitching", "career", "gs", 500, "통산 500선발", "epic", 485, None),

    ("pitching", "career", "ip", 1500, "통산 1,500이닝", "common", 1420, None),
    ("pitching", "career", "ip", 2000, "통산 2,000이닝", "rare", 1920, None),
    ("pitching", "career", "ip", 2500, "통산 2,500이닝", "epic", 2420, None),
    ("pitching", "career", "ip", 3000, "통산 3,000이닝", "legendary", 2900, None),

    ("pitching", "career", "w", 100, "통산 100승", "common", 92, None),
    ("pitching", "career", "w", 150, "통산 150승", "rare", 142, None),
    ("pitching", "career", "w", 200, "통산 200승", "epic", 190, None),
    ("pitching", "career", "w", 250, "통산 250승", "legendary", 240, None),
    ("pitching", "career", "w", 300, "통산 300승", "legendary", 290, None),

    ("pitching", "career", "hld", 100, "통산 100홀드", "common", 90, None),
    ("pitching", "career", "hld", 150, "통산 150홀드", "rare", 140, None),
    ("pitching", "career", "hld", 200, "통산 200홀드", "epic", 188, None),

    ("pitching", "career", "sv", 100, "통산 100세이브", "common", 90, None),
    ("pitching", "career", "sv", 200, "통산 200세이브", "rare", 188, None),
    ("pitching", "career", "sv", 300, "통산 300세이브", "epic", 285, None),
    ("pitching", "career", "sv", 400, "통산 400세이브", "legendary", 385, None),

    ("pitching", "career", "k", 1000, "통산 1,000탈삼진", "common", 950, None),
    ("pitching", "career", "k", 1500, "통산 1,500탈삼진", "common", 1440, None),
    ("pitching", "career", "k", 2000, "통산 2,000탈삼진", "rare", 1930, None),
    ("pitching", "career", "k", 2500, "통산 2,500탈삼진", "epic", 2430, None),
    ("pitching", "career", "k", 3000, "통산 3,000탈삼진", "legendary", 2920, None),

    # Pitching - Career Rate Stats (Evaluated after retirement, MLB qual: IP >= 1,000)
    ("pitching", "career", "era", 300, "통산 ERA 3.00 이하 (은퇴)", "epic", None, "career_era"),
    ("pitching", "career", "fip", 300, "통산 FIP 3.00 이하 (은퇴)", "epic", None, "career_fip"),

    # ---- Pitching - Season ----
    ("pitching", "season", "ip", 180, "시즌 180이닝", "common", 160, None),
    ("pitching", "season", "ip", 200, "시즌 200이닝", "rare", 180, None),
    ("pitching", "season", "ip", 220, "시즌 220이닝", "epic", 200, None),
    ("pitching", "season", "w", 15, "시즌 15승", "common", 12, None),
    ("pitching", "season", "w", 20, "시즌 20승", "epic", 17, None),
    ("pitching", "season", "hld", 20, "시즌 20홀드", "common", 16, None),
    ("pitching", "season", "hld", 30, "시즌 30홀드", "rare", 25, None),
    ("pitching", "season", "sv", 30, "시즌 30세이브", "common", 25, None),
    ("pitching", "season", "sv", 40, "시즌 40세이브", "rare", 35, None),
    ("pitching", "season", "k", 200, "시즌 200탈삼진", "common", 180, None),
    ("pitching", "season", "k", 250, "시즌 250탈삼진", "rare", 230, None),
    ("pitching", "season", "k", 300, "시즌 300탈삼진", "legendary", 275, None),

    # Pitching - Season Rate Stats (Evaluated after season ends, MLB qual: IP >= 1.0 * G_team)
    ("pitching", "season", "era", 300, "시즌 ERA 3.00 이하", "common", None, "season_era"),
    ("pitching", "season", "era", 250, "시즌 ERA 2.50 이하", "rare", None, "season_era"),
    ("pitching", "season", "era", 200, "시즌 ERA 2.00 이하", "epic", None, "season_era"),
    ("pitching", "season", "fip", 300, "시즌 FIP 3.00 이하", "common", None, "season_fip"),
    ("pitching", "season", "fip", 250, "시즌 FIP 2.50 이하", "rare", None, "season_fip"),

    # ---- Game - Batting (Exclusive groups: highest matched tier only) ----
    ("batting", "game", "h", 4, "경기 4안타", "common", None, "game_hits"),
    ("batting", "game", "h", 5, "경기 5안타", "rare", None, "game_hits"),
    ("batting", "game", "h", 6, "경기 6안타", "epic", None, "game_hits"),
    ("batting", "game", "h", 7, "경기 7+안타", "legendary", None, "game_hits"),

    ("batting", "game", "hr", 2, "경기 2홈런", "common", None, "game_hr"),
    ("batting", "game", "hr", 3, "경기 3홈런", "epic", None, "game_hr"),
    ("batting", "game", "hr", 4, "경기 4홈런", "legendary", None, "game_hr"),
    ("batting", "game", "hr", 5, "경기 5홈런", "legendary", None, "game_hr"),
    ("batting", "game", "hr", 6, "경기 6+홈런", "legendary", None, "game_hr"),

    ("batting", "game", "rbi", 5, "경기 5타점", "common", None, "game_rbi"),
    ("batting", "game", "rbi", 6, "경기 6타점", "rare", None, "game_rbi"),
    ("batting", "game", "rbi", 8, "경기 8+타점", "epic", None, "game_rbi"),

    ("batting", "game", "sb", 3, "경기 3도루", "common", None, "game_sb"),
    ("batting", "game", "sb", 4, "경기 4도루", "rare", None, "game_sb"),
    ("batting", "game", "sb", 5, "경기 5도루", "epic", None, "game_sb"),
    ("batting", "game", "sb", 6, "경기 6도루", "legendary", None, "game_sb"),
    ("batting", "game", "sb", 7, "경기 7+도루", "legendary", None, "game_sb"),

    ("batting", "game", "cycle", 1, "사이클링 히트", "legendary", None, None),

    # ---- Game - Pitching ----
    ("pitching", "game", "k", 12, "경기 12탈삼진", "common", None, "game_k"),
    ("pitching", "game", "k", 14, "경기 14탈삼진", "rare", None, "game_k"),
    ("pitching", "game", "k", 16, "경기 16+탈삼진", "epic", None, "game_k"),

    ("pitching", "game", "cg", 1, "완투", "common", None, "game_cg"),
    ("pitching", "game", "sho", 1, "완봉", "rare", None, "game_cg"),
    ("pitching", "game", "maddux", 1, "매덕스 (100구 미만 완봉)", "epic", None, "game_cg"),
    ("pitching", "game", "no_hitter", 1, "노히트노런", "legendary", None, "game_cg"),
    ("pitching", "game", "perfect_game", 1, "퍼펙트게임", "legendary", None, "game_cg"),

    # ---- Game & Season - Team ----
    ("team", "game", "team_no_hitter", 1, "팀 노히트노런", "legendary", None, "team_nh"),
    ("team", "game", "team_perfect_game", 1, "팀 퍼펙트게임", "legendary", None, "team_nh"),
    ("team", "game", "all_starters_hit", 1, "선발 전원 안타", "rare", None, None),
    ("team", "game", "all_starters_run", 1, "선발 전원 득점", "epic", None, None),
    ("team", "game", "all_starters_rbi", 1, "선발 전원 타점", "epic", None, None),

    ("team", "season", "w", 90, "팀 시즌 90승", "common", 80, None),
    ("team", "season", "w", 100, "팀 시즌 100승", "epic", 90, None),
    ("team", "season", "w", 110, "팀 시즌 110승", "legendary", 100, None),

    # ---- Season-End League Titles (Evaluated day after last regular season game, per AL/NL/KBO) ----
    ("batting", "season", "title_avg", 1, "타격왕", "rare", None, None),
    ("batting", "season", "title_hr", 1, "홈런왕", "rare", None, None),
    ("batting", "season", "title_rbi", 1, "타점왕", "rare", None, None),
    ("batting", "season", "title_h", 1, "안타왕", "rare", None, None),
    ("batting", "season", "title_obp", 1, "출루왕", "rare", None, None),
    ("batting", "season", "title_sb", 1, "도루왕", "rare", None, None),
    ("batting", "season", "title_ops", 1, "OPS 1위", "rare", None, None),

    ("pitching", "season", "title_era", 1, "ERA 1위", "rare", None, None),
    ("pitching", "season", "title_fip", 1, "FIP 1위", "rare", None, None),
    ("pitching", "season", "title_w", 1, "다승왕", "rare", None, None),
    ("pitching", "season", "title_sv", 1, "구원왕", "rare", None, None),
    ("pitching", "season", "title_hld", 1, "홀드왕", "rare", None, None),
    ("pitching", "season", "title_k", 1, "탈삼진왕", "rare", None, None),
    ("pitching", "season", "title_ip", 1, "최다이닝 1위", "rare", None, None),
    ("pitching", "season", "title_wpct", 1, "승률왕", "rare", None, None),

    # ---- Postseason - Batting Career (ps_career) ----
    ("batting", "ps_career", "h", 1, "PS 데뷔 첫 안타", "common", None, None),
    ("batting", "ps_career", "hr", 1, "PS 데뷔 첫 홈런", "common", None, None),
    ("batting", "ps_career", "g", 25, "PS 통산 25경기", "common", None, None),
    ("batting", "ps_career", "g", 50, "PS 통산 50경기", "rare", None, None),
    ("batting", "ps_career", "g", 75, "PS 통산 75경기", "epic", None, None),
    ("batting", "ps_career", "g", 100, "PS 통산 100경기", "legendary", None, None),
    ("batting", "ps_career", "h", 25, "PS 통산 25안타", "common", None, None),
    ("batting", "ps_career", "h", 50, "PS 통산 50안타", "rare", None, None),
    ("batting", "ps_career", "h", 100, "PS 통산 100안타", "legendary", None, None),
    ("batting", "ps_career", "hr", 5, "PS 통산 5홈런", "common", None, None),
    ("batting", "ps_career", "hr", 10, "PS 통산 10홈런", "rare", None, None),
    ("batting", "ps_career", "hr", 15, "PS 통산 15홈런", "epic", None, None),
    ("batting", "ps_career", "hr", 20, "PS 통산 20홈런", "legendary", None, None),
    ("batting", "ps_career", "rbi", 15, "PS 통산 15타점", "common", None, None),
    ("batting", "ps_career", "rbi", 30, "PS 통산 30타점", "rare", None, None),
    ("batting", "ps_career", "rbi", 50, "PS 통산 50타점", "epic", None, None),
    ("batting", "ps_career", "rbi", 75, "PS 통산 75타점", "legendary", None, None),
    ("batting", "ps_career", "sb", 10, "PS 통산 10도루", "rare", None, None),
    ("batting", "ps_career", "sb", 20, "PS 통산 20도루", "epic", None, None),

    # ---- Postseason - Batting Single PS (ps_season) ----
    ("batting", "ps_season", "h", 15, "단일 PS 15안타", "rare", None, None),
    ("batting", "ps_season", "h", 20, "단일 PS 20안타", "epic", None, None),
    ("batting", "ps_season", "h", 25, "단일 PS 25안타", "legendary", None, None),
    ("batting", "ps_season", "hr", 5, "단일 PS 5홈런", "rare", None, None),
    ("batting", "ps_season", "hr", 7, "단일 PS 7홈런", "epic", None, None),
    ("batting", "ps_season", "hr", 10, "단일 PS 10홈런", "legendary", None, None),
    ("batting", "ps_season", "rbi", 12, "단일 PS 12타점", "rare", None, None),
    ("batting", "ps_season", "rbi", 18, "단일 PS 18타점", "epic", None, None),

    # ---- Postseason - Pitching Career (ps_career) ----
    ("pitching", "ps_career", "w", 1, "PS 데뷔 첫 승", "common", None, None),
    ("pitching", "ps_career", "sv", 1, "PS 데뷔 첫 세이브", "common", None, None),
    ("pitching", "ps_career", "g", 25, "PS 통산 25등판", "common", None, None),
    ("pitching", "ps_career", "g", 50, "PS 통산 50등판", "epic", None, None),
    ("pitching", "ps_career", "ip", 50, "PS 통산 50이닝", "common", None, None),
    ("pitching", "ps_career", "ip", 100, "PS 통산 100이닝", "rare", None, None),
    ("pitching", "ps_career", "ip", 150, "PS 통산 150이닝", "epic", None, None),
    ("pitching", "ps_career", "w", 5, "PS 통산 5승", "common", None, None),
    ("pitching", "ps_career", "w", 10, "PS 통산 10승", "epic", None, None),
    ("pitching", "ps_career", "w", 15, "PS 통산 15승", "legendary", None, None),
    ("pitching", "ps_career", "sv", 5, "PS 통산 5세이브", "common", None, None),
    ("pitching", "ps_career", "sv", 10, "PS 통산 10세이브", "rare", None, None),
    ("pitching", "ps_career", "sv", 15, "PS 통산 15세이브", "epic", None, None),
    ("pitching", "ps_career", "sv", 20, "PS 통산 20세이브", "legendary", None, None),
    ("pitching", "ps_career", "k", 50, "PS 통산 50탈삼진", "common", None, None),
    ("pitching", "ps_career", "k", 100, "PS 통산 100탈삼진", "rare", None, None),
    ("pitching", "ps_career", "k", 150, "PS 통산 150탈삼진", "epic", None, None),
    ("pitching", "ps_career", "k", 200, "PS 통산 200탈삼진", "legendary", None, None),

    # ---- Postseason - Pitching Single PS (ps_season) ----
    ("pitching", "ps_season", "w", 3, "단일 PS 3승", "rare", None, None),
    ("pitching", "ps_season", "w", 4, "단일 PS 4승", "epic", None, None),
    ("pitching", "ps_season", "w", 5, "단일 PS 5승", "legendary", None, None),
    ("pitching", "ps_season", "sv", 4, "단일 PS 4세이브", "rare", None, None),
    ("pitching", "ps_season", "sv", 6, "단일 PS 6세이브", "epic", None, None),
    ("pitching", "ps_season", "k", 25, "단일 PS 25탈삼진", "rare", None, None),
    ("pitching", "ps_season", "k", 35, "단일 PS 35탈삼진", "epic", None, None),
    ("pitching", "ps_season", "k", 45, "단일 PS 45탈삼진", "legendary", None, None),

    # ---- Combo Clubs & Triple Crowns (Season) ----
    ("batting", "season", "club_hr_sb", 20, "20-20 클럽", "rare", None, None),
    ("batting", "season", "club_hr_sb", 30, "30-30 클럽", "epic", None, None),
    ("batting", "season", "club_hr_sb", 40, "40-40 클럽", "legendary", None, None),
    ("batting", "season", "club_hr_sb", 50, "50-50 클럽", "legendary", None, None),
    ("batting", "season", "triple_crown_batting", 1, "타자 트리플 크라운", "legendary", None, None),
    ("pitching", "season", "triple_crown_pitching", 1, "투수 트리플 크라운", "legendary", None, None),

    # ---- Game PBP Feats (Grand Slam, Walk-off, Immaculate Inning, Back-to-Back HR) ----
    ("batting", "game", "grand_slam", 1, "만루 홈런", "rare", None, None),
    ("batting", "game", "walkoff_hr", 1, "끝내기 홈런", "rare", None, "game_walkoff"),
    ("batting", "game", "walkoff_hit", 1, "끝내기 안타", "common", None, "game_walkoff"),
    ("batting", "game", "walkoff_other", 1, "끝내기 결승점", "common", None, "game_walkoff"),
    ("pitching", "game", "immaculate_inning", 1, "무결점 이닝", "epic", None, None),
    ("team", "game", "b2b_hr", 2, "백투백 홈런", "common", None, "team_b2b_hr"),
    ("team", "game", "b2b_hr", 3, "백투백투백 홈런", "epic", None, "team_b2b_hr"),
    ("team", "game", "b2b_hr", 4, "4연속 타자 홈런", "legendary", None, "team_b2b_hr"),

    # ---- Regular Season Streaks (streak) ----
    ("batting", "streak", "streak_h", 15, "15경기 연속 안타", "common", None, None),
    ("batting", "streak", "streak_h", 20, "20경기 연속 안타", "rare", None, None),
    ("batting", "streak", "streak_h", 25, "25경기 연속 안타", "epic", None, None),
    ("batting", "streak", "streak_h", 30, "30경기 연속 안타", "legendary", None, None),
    ("batting", "streak", "streak_h", 40, "40경기 연속 안타", "legendary", None, None),

    ("batting", "streak", "streak_hr", 4, "4경기 연속 홈런", "common", None, None),
    ("batting", "streak", "streak_hr", 5, "5경기 연속 홈런", "rare", None, None),
    ("batting", "streak", "streak_hr", 6, "6경기 연속 홈런", "epic", None, None),
    ("batting", "streak", "streak_hr", 7, "7경기 연속 홈런", "legendary", None, None),
    ("batting", "streak", "streak_hr", 8, "8경기 연속 홈런", "legendary", None, None),

    ("batting", "streak", "streak_rbi", 7, "7경기 연속 타점", "common", None, None),
    ("batting", "streak", "streak_rbi", 10, "10경기 연속 타점", "rare", None, None),
    ("batting", "streak", "streak_rbi", 12, "12경기 연속 타점", "epic", None, None),

    ("batting", "streak", "streak_ob", 20, "20경기 연속 출루", "common", None, None),
    ("batting", "streak", "streak_ob", 30, "30경기 연속 출루", "rare", None, None),
    ("batting", "streak", "streak_ob", 40, "40경기 연속 출루", "epic", None, None),
    ("batting", "streak", "streak_ob", 50, "50경기 연속 출루", "legendary", None, None),

    ("batting", "streak", "streak_sb", 5, "5경기 연속 도루", "common", None, None),
    ("batting", "streak", "streak_sb", 7, "7경기 연속 도루", "rare", None, None),
    ("batting", "streak", "streak_sb", 10, "10경기 연속 도루", "epic", None, None),

    ("batting", "streak", "streak_g", 100, "100경기 연속 출장", "common", None, None),
    ("batting", "streak", "streak_g", 162, "162경기 연속 출장", "rare", None, None),
    ("batting", "streak", "streak_g", 300, "300경기 연속 출장", "epic", None, None),
    ("batting", "streak", "streak_g", 500, "500경기 연속 출장", "legendary", None, None),

    ("batting", "streak", "consec_ab_h", 5, "5연타석 안타", "common", None, None),
    ("batting", "streak", "consec_ab_h", 6, "6연타석 안타", "common", None, None),
    ("batting", "streak", "consec_ab_h", 7, "7연타석 안타", "rare", None, None),
    ("batting", "streak", "consec_ab_h", 8, "8연타석 안타", "epic", None, None),
    ("batting", "streak", "consec_ab_h", 9, "9연타석 안타", "epic", None, None),
    ("batting", "streak", "consec_ab_h", 10, "10연타석 안타", "legendary", None, None),

    ("batting", "streak", "consec_ab_hr", 2, "연타석 홈런", "common", None, None),
    ("batting", "streak", "consec_ab_hr", 3, "3연타석 홈런", "epic", None, None),
    ("batting", "streak", "consec_ab_hr", 4, "4연타석 홈런", "legendary", None, None),

    ("pitching", "streak", "streak_w", 8, "8연승", "common", None, None),
    ("pitching", "streak", "streak_w", 10, "10연승", "rare", None, None),
    ("pitching", "streak", "streak_w", 12, "12연승", "epic", None, None),
    ("pitching", "streak", "streak_w", 15, "15연승", "legendary", None, None),

    ("pitching", "streak", "streak_sv", 15, "15연속 세이브", "common", None, None),
    ("pitching", "streak", "streak_sv", 20, "20연속 세이브", "rare", None, None),
    ("pitching", "streak", "streak_sv", 25, "25연속 세이브", "epic", None, None),
    ("pitching", "streak", "streak_sv", 30, "30연속 세이브", "legendary", None, None),
    ("pitching", "streak", "streak_sv", 40, "40연속 세이브", "legendary", None, None),

    ("pitching", "streak", "streak_hld", 10, "10연속 홀드", "common", None, None),
    ("pitching", "streak", "streak_hld", 15, "15연속 홀드", "rare", None, None),
    ("pitching", "streak", "streak_hld", 20, "20연속 홀드", "epic", None, None),

    ("pitching", "streak", "streak_qs", 8, "8경기 연속 QS", "common", None, None),
    ("pitching", "streak", "streak_qs", 10, "10경기 연속 QS", "rare", None, None),
    ("pitching", "streak", "streak_qs", 12, "12경기 연속 QS", "epic", None, None),
    ("pitching", "streak", "streak_qs", 15, "15경기 연속 QS", "legendary", None, None),

    ("pitching", "streak", "streak_qs_plus", 5, "5경기 연속 QS+", "common", None, None),
    ("pitching", "streak", "streak_qs_plus", 7, "7경기 연속 QS+", "rare", None, None),
    ("pitching", "streak", "streak_qs_plus", 10, "10경기 연속 QS+", "epic", None, None),

    # ---- Postseason Streaks (ps_streak) ----
    ("batting", "ps_streak", "streak_h", 10, "PS 10경기 연속 안타", "rare", None, None),
    ("batting", "ps_streak", "streak_h", 15, "PS 15경기 연속 안타", "legendary", None, None),
    ("batting", "ps_streak", "streak_hr", 3, "PS 3경기 연속 홈런", "rare", None, None),
    ("batting", "ps_streak", "streak_hr", 4, "PS 4경기 연속 홈런", "epic", None, None),
    ("batting", "ps_streak", "streak_hr", 5, "PS 5경기 연속 홈런", "legendary", None, None),
    ("batting", "ps_streak", "streak_rbi", 5, "PS 5경기 연속 타점", "rare", None, None),
    ("batting", "ps_streak", "streak_rbi", 7, "PS 7경기 연속 타점", "epic", None, None),
    ("batting", "ps_streak", "streak_ob", 12, "PS 12경기 연속 출루", "rare", None, None),
    ("batting", "ps_streak", "streak_ob", 18, "PS 18경기 연속 출루", "epic", None, None),
    ("batting", "ps_streak", "streak_sb", 3, "PS 3경기 연속 도루", "rare", None, None),
    ("batting", "ps_streak", "streak_sb", 5, "PS 5경기 연속 도루", "epic", None, None),
    ("batting", "ps_streak", "streak_g", 20, "PS 20경기 연속 출장", "rare", None, None),
    ("batting", "ps_streak", "streak_g", 30, "PS 30경기 연속 출장", "epic", None, None),
    ("batting", "ps_streak", "consec_ab_h", 5, "PS 5연타석 안타", "rare", None, None),
    ("batting", "ps_streak", "consec_ab_h", 6, "PS 6연타석 안타", "epic", None, None),
    ("batting", "ps_streak", "consec_ab_h", 7, "PS 7연타석 안타", "legendary", None, None),
    ("batting", "ps_streak", "consec_ab_hr", 2, "PS 연타석 홈런", "rare", None, None),
    ("batting", "ps_streak", "consec_ab_hr", 3, "PS 3연타석 홈런", "legendary", None, None),

    ("pitching", "ps_streak", "streak_w", 4, "PS 4연승", "rare", None, None),
    ("pitching", "ps_streak", "streak_w", 6, "PS 6연승", "epic", None, None),
    ("pitching", "ps_streak", "streak_w", 8, "PS 8연승", "legendary", None, None),
    ("pitching", "ps_streak", "streak_sv", 5, "PS 5연속 세이브", "rare", None, None),
    ("pitching", "ps_streak", "streak_sv", 8, "PS 8연속 세이브", "epic", None, None),
    ("pitching", "ps_streak", "streak_sv", 10, "PS 10연속 세이브", "legendary", None, None),
    ("pitching", "ps_streak", "streak_hld", 4, "PS 4연속 홀드", "rare", None, None),
    ("pitching", "ps_streak", "streak_hld", 6, "PS 6연속 홀드", "epic", None, None),
    ("pitching", "ps_streak", "streak_qs", 3, "PS 3경기 연속 QS", "rare", None, None),
    ("pitching", "ps_streak", "streak_qs", 5, "PS 5경기 연속 QS", "epic", None, None),
    ("pitching", "ps_streak", "streak_qs_plus", 3, "PS 3경기 연속 QS+", "epic", None, None),
    ("pitching", "ps_streak", "streak_qs_plus", 4, "PS 4경기 연속 QS+", "legendary", None, None),
]
