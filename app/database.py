import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import APP_DATA_DIR, DB_PATH, DEFAULT_MILESTONE_RULES, RULES_PRESET_VERSION

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS localization_names (
    entity_type TEXT NOT NULL,
    english_name TEXT NOT NULL,
    korean_name TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT 'western',
    is_manual INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'auto',
    first_seen_at TEXT,
    updated_at TEXT,
    PRIMARY KEY (entity_type, english_name)
);

CREATE TABLE IF NOT EXISTS saves (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    path TEXT NOT NULL UNIQUE,
    last_synced_at TEXT,
    last_export_verified_at TEXT,
    is_active INTEGER NOT NULL DEFAULT 0,
    focus_team_id INTEGER
);

CREATE TABLE IF NOT EXISTS leagues (
    save_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    abbr TEXT,
    tracked INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (save_id, league_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS teams (
    save_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    league_id INTEGER,
    name TEXT NOT NULL,
    abbr TEXT,
    subleague TEXT,
    first_seen_date TEXT,
    is_expansion INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, team_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS players (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    short_name TEXT,
    current_team_id INTEGER,
    league_id INTEGER,
    position TEXT,
    is_retired INTEGER NOT NULL DEFAULT 0,
    retired_date TEXT,
    PRIMARY KEY (save_id, player_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS games (
    save_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    game_date TEXT NOT NULL,
    season INTEGER NOT NULL,
    away_team_id INTEGER NOT NULL,
    home_team_id INTEGER NOT NULL,
    away_score INTEGER NOT NULL,
    home_score INTEGER NOT NULL,
    away_hits INTEGER NOT NULL,
    home_hits INTEGER NOT NULL,
    away_errors INTEGER NOT NULL,
    home_errors INTEGER NOT NULL,
    innings INTEGER NOT NULL,
    ballpark TEXT,
    attendance INTEGER,
    potg_player_id INTEGER,
    potg_name TEXT,
    box_file TEXT,
    is_postseason INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, game_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS game_batting (
    save_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    game_date TEXT NOT NULL,
    is_starter INTEGER NOT NULL DEFAULT 0,
    batting_order INTEGER NOT NULL DEFAULT 0,
    position TEXT,
    ab INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    doubles INTEGER NOT NULL DEFAULT 0,
    triples INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    rbi INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    sb INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, game_id, player_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS game_pitching (
    save_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    game_date TEXT NOT NULL,
    is_starter INTEGER NOT NULL DEFAULT 0,
    pitch_order INTEGER NOT NULL DEFAULT 0,
    outs INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    er INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    bf INTEGER NOT NULL DEFAULT 0,
    pitches INTEGER NOT NULL DEFAULT 0,
    decision TEXT,
    w INTEGER NOT NULL DEFAULT 0,
    l INTEGER NOT NULL DEFAULT 0,
    sv INTEGER NOT NULL DEFAULT 0,
    hld INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, game_id, player_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS career_baseline_batting (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    max_season INTEGER NOT NULL,
    g INTEGER NOT NULL DEFAULT 0,
    ab INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    doubles INTEGER NOT NULL DEFAULT 0,
    triples INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    rbi INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    hbp INTEGER NOT NULL DEFAULT 0,
    sf INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    sb INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, player_id, league_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS career_baseline_pitching (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    max_season INTEGER NOT NULL,
    g INTEGER NOT NULL DEFAULT 0,
    gs INTEGER NOT NULL DEFAULT 0,
    w INTEGER NOT NULL DEFAULT 0,
    l INTEGER NOT NULL DEFAULT 0,
    sv INTEGER NOT NULL DEFAULT 0,
    outs INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    er INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, player_id, league_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS historical_seasons_batting (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    g INTEGER NOT NULL DEFAULT 0,
    ab INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    doubles INTEGER NOT NULL DEFAULT 0,
    triples INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    rbi INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    hbp INTEGER NOT NULL DEFAULT 0,
    sf INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    sb INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, player_id, league_id, season),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS historical_seasons_pitching (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    g INTEGER NOT NULL DEFAULT 0,
    gs INTEGER NOT NULL DEFAULT 0,
    w INTEGER NOT NULL DEFAULT 0,
    l INTEGER NOT NULL DEFAULT 0,
    sv INTEGER NOT NULL DEFAULT 0,
    outs INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    er INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, player_id, league_id, season),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS export_season_batting (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    team_id INTEGER NOT NULL DEFAULT 0,
    g INTEGER NOT NULL DEFAULT 0,
    pa INTEGER NOT NULL DEFAULT 0,
    ab INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    doubles INTEGER NOT NULL DEFAULT 0,
    triples INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    rbi INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    hbp INTEGER NOT NULL DEFAULT 0,
    sf INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    sb INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, player_id, league_id, season),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS export_season_pitching (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    team_id INTEGER NOT NULL DEFAULT 0,
    g INTEGER NOT NULL DEFAULT 0,
    gs INTEGER NOT NULL DEFAULT 0,
    w INTEGER NOT NULL DEFAULT 0,
    l INTEGER NOT NULL DEFAULT 0,
    sv INTEGER NOT NULL DEFAULT 0,
    hld INTEGER NOT NULL DEFAULT 0,
    outs INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    er INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    hbp INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, player_id, league_id, season),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS milestone_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stat_type TEXT NOT NULL,
    scope TEXT NOT NULL,
    stat_key TEXT NOT NULL,
    threshold INTEGER NOT NULL,
    label TEXT NOT NULL,
    tier TEXT NOT NULL DEFAULT 'common',
    countdown_start INTEGER,
    group_key TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    visible INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 9999,
    UNIQUE(stat_type, scope, stat_key, threshold)
);

CREATE TABLE IF NOT EXISTS milestones_achieved (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    save_id INTEGER NOT NULL,
    rule_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    team_id INTEGER,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    game_id INTEGER,
    achieved_date TEXT NOT NULL,
    value_before INTEGER,
    value_after INTEGER NOT NULL,
    opponent_team_id INTEGER,
    opponent_player_id INTEGER,
    opponent_player_name TEXT,
    play_context TEXT,
    UNIQUE(save_id, rule_id, player_id, season),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE,
    FOREIGN KEY (rule_id) REFERENCES milestone_rules(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS special_feats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    save_id INTEGER NOT NULL,
    feat_type TEXT NOT NULL,
    feat_label TEXT NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    game_date TEXT NOT NULL,
    team_id INTEGER NOT NULL,
    opponent_team_id INTEGER NOT NULL,
    player_id INTEGER,
    player_name TEXT,
    summary TEXT NOT NULL,
    details_json TEXT,
    rule_id INTEGER,
    tier TEXT NOT NULL DEFAULT 'rare',
    subject_type TEXT NOT NULL DEFAULT 'batting',
    UNIQUE(save_id, feat_type, game_id, team_id, player_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS league_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    save_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    event_date TEXT,
    season INTEGER,
    league_id INTEGER,
    primary_player_id INTEGER,
    primary_team_id INTEGER,
    player_ids_json TEXT,
    team_ids_json TEXT,
    UNIQUE(save_id, message_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS milestone_overrides (
    save_id INTEGER NOT NULL,
    record_id TEXT NOT NULL,
    custom_date TEXT,
    custom_tier TEXT,
    custom_label TEXT,
    custom_context TEXT,
    is_hidden INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT,
    PRIMARY KEY (save_id, record_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS manual_milestones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    save_id INTEGER NOT NULL,
    league_id INTEGER,
    team_id INTEGER,
    player_id INTEGER,
    record_date TEXT NOT NULL,
    scope TEXT NOT NULL,
    subject TEXT NOT NULL,
    tier TEXT NOT NULL DEFAULT 'common',
    player_name TEXT NOT NULL,
    team_name TEXT,
    label TEXT NOT NULL,
    opponent_name TEXT,
    context TEXT,
    created_at TEXT,
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS game_pbp_summary (
    save_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    pbp_json TEXT NOT NULL,
    PRIMARY KEY (save_id, game_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS player_season_batting (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    g INTEGER NOT NULL DEFAULT 0,
    ab INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    doubles INTEGER NOT NULL DEFAULT 0,
    triples INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    rbi INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    hbp INTEGER NOT NULL DEFAULT 0,
    sf INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    sb INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, player_id, league_id, season),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS player_season_pitching (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    g INTEGER NOT NULL DEFAULT 0,
    gs INTEGER NOT NULL DEFAULT 0,
    w INTEGER NOT NULL DEFAULT 0,
    l INTEGER NOT NULL DEFAULT 0,
    sv INTEGER NOT NULL DEFAULT 0,
    hld INTEGER NOT NULL DEFAULT 0,
    outs INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    er INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    hbp INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, player_id, league_id, season),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS player_active_streaks (
    save_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    team_id INTEGER,
    subject TEXT NOT NULL,
    stat_key TEXT NOT NULL,
    current_val INTEGER NOT NULL,
    last_date TEXT NOT NULL,
    PRIMARY KEY (save_id, league_id, player_id, subject, stat_key),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS season_park_factors (
    save_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    park_name TEXT NOT NULL,
    park_id INTEGER,
    avg_pf REAL NOT NULL DEFAULT 1.0,
    avg_l_pf REAL NOT NULL DEFAULT 1.0,
    avg_r_pf REAL NOT NULL DEFAULT 1.0,
    d_pf REAL NOT NULL DEFAULT 1.0,
    t_pf REAL NOT NULL DEFAULT 1.0,
    hr_pf REAL NOT NULL DEFAULT 1.0,
    hr_r_pf REAL NOT NULL DEFAULT 1.0,
    hr_l_pf REAL NOT NULL DEFAULT 1.0,
    run_pf REAL NOT NULL DEFAULT 1.0,
    source TEXT NOT NULL DEFAULT 'parks_dat',
    updated_at TEXT,
    PRIMARY KEY (save_id, season, park_name),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS league_season_context (
    save_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    games_count INTEGER NOT NULL DEFAULT 0,
    lg_pa INTEGER NOT NULL DEFAULT 0,
    lg_r INTEGER NOT NULL DEFAULT 0,
    lg_r_per_pa REAL NOT NULL DEFAULT 0.115,
    lg_woba REAL NOT NULL DEFAULT 0.315,
    woba_scale REAL NOT NULL DEFAULT 1.20,
    lg_outs INTEGER NOT NULL DEFAULT 0,
    lg_er INTEGER NOT NULL DEFAULT 0,
    lg_era REAL NOT NULL DEFAULT 4.00,
    fip_constant REAL NOT NULL DEFAULT 3.10,
    lg_fip REAL NOT NULL DEFAULT 4.00,
    pf_source TEXT NOT NULL DEFAULT 'none',
    source TEXT NOT NULL DEFAULT 'box',
    updated_at TEXT,
    PRIMARY KEY (save_id, league_id, season),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_games_save_league_date ON games(save_id, league_id, game_date);
CREATE INDEX IF NOT EXISTS idx_games_save_season ON games(save_id, league_id, season, is_postseason);
CREATE INDEX IF NOT EXISTS idx_games_save_away ON games(save_id, away_team_id);
CREATE INDEX IF NOT EXISTS idx_games_save_home ON games(save_id, home_team_id);
CREATE INDEX IF NOT EXISTS idx_gb_save_player ON game_batting(save_id, player_id, league_id, game_date);
CREATE INDEX IF NOT EXISTS idx_gb_save_season ON game_batting(save_id, league_id, season);
CREATE INDEX IF NOT EXISTS idx_gb_save_season_only ON game_batting(save_id, season);
CREATE INDEX IF NOT EXISTS idx_gp_save_player ON game_pitching(save_id, player_id, league_id, game_date);
CREATE INDEX IF NOT EXISTS idx_gp_save_season ON game_pitching(save_id, league_id, season);
CREATE INDEX IF NOT EXISTS idx_gp_save_season_only ON game_pitching(save_id, season);
CREATE INDEX IF NOT EXISTS idx_esb_save_season ON export_season_batting(save_id, season);
CREATE INDEX IF NOT EXISTS idx_esp_save_season ON export_season_pitching(save_id, season);
CREATE INDEX IF NOT EXISTS idx_psb_save_league_season ON player_season_batting(save_id, league_id, season);
CREATE INDEX IF NOT EXISTS idx_psp_save_league_season ON player_season_pitching(save_id, league_id, season);
CREATE INDEX IF NOT EXISTS idx_streaks_save_league_team ON player_active_streaks(save_id, league_id, team_id);
CREATE INDEX IF NOT EXISTS idx_feats_save_type ON special_feats(save_id, feat_type, game_date);
CREATE INDEX IF NOT EXISTS idx_feats_save_player ON special_feats(save_id, player_id, league_id);
CREATE INDEX IF NOT EXISTS idx_feats_save_league_team ON special_feats(save_id, league_id, team_id);
CREATE INDEX IF NOT EXISTS idx_events_save_type ON league_events(save_id, event_type, message_id);
CREATE INDEX IF NOT EXISTS idx_events_save_league_date ON league_events(save_id, league_id, event_date);
CREATE INDEX IF NOT EXISTS idx_milestones_save ON milestones_achieved(save_id, achieved_date);
CREATE INDEX IF NOT EXISTS idx_milestones_save_player ON milestones_achieved(save_id, player_id, league_id);
CREATE INDEX IF NOT EXISTS idx_milestones_save_league_team ON milestones_achieved(save_id, league_id, team_id);
CREATE INDEX IF NOT EXISTS idx_milestones_save_season_rule ON milestones_achieved(save_id, season, rule_id);
CREATE INDEX IF NOT EXISTS idx_players_save_league_team ON players(save_id, league_id, current_team_id);
CREATE INDEX IF NOT EXISTS idx_loc_type ON localization_names(entity_type, korean_name);
CREATE INDEX IF NOT EXISTS idx_spf_save_season ON season_park_factors(save_id, season);
CREATE INDEX IF NOT EXISTS idx_lsc_save_league_season ON league_season_context(save_id, league_id, season);

CREATE TABLE IF NOT EXISTS org_csv_imports (
    save_id INTEGER NOT NULL,
    org_team_id INTEGER NOT NULL,
    as_of_date TEXT,
    season_year INTEGER,
    imported_at TEXT NOT NULL,
    affiliate_count INTEGER NOT NULL DEFAULT 0,
    player_count INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, org_team_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS org_affiliates (
    save_id INTEGER NOT NULL,
    org_team_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    team_name TEXT NOT NULL,
    team_abbr TEXT,
    league_name TEXT,
    league_abbr TEXT,
    level_code TEXT NOT NULL,
    level_rank INTEGER NOT NULL DEFAULT 9,
    PRIMARY KEY (save_id, org_team_id, team_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS org_roster_players (
    save_id INTEGER NOT NULL,
    org_team_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL DEFAULT 0,
    level_code TEXT NOT NULL,
    level_rank INTEGER NOT NULL DEFAULT 9,
    name TEXT NOT NULL,
    first_name TEXT,
    last_name TEXT,
    age INTEGER NOT NULL DEFAULT 0,
    bats TEXT,
    throws TEXT,
    position INTEGER NOT NULL DEFAULT 0,
    pos_label TEXT NOT NULL,
    role INTEGER NOT NULL DEFAULT 0,
    ovr INTEGER NOT NULL DEFAULT 0,
    pot INTEGER NOT NULL DEFAULT 0,
    secondary_positions TEXT,
    is_active INTEGER NOT NULL DEFAULT 0,
    is_40man INTEGER NOT NULL DEFAULT 0,
    is_il INTEGER NOT NULL DEFAULT 0,
    is_il60 INTEGER NOT NULL DEFAULT 0,
    injury_days_left INTEGER NOT NULL DEFAULT 0,
    is_int_complex INTEGER NOT NULL DEFAULT 0,
    is_dfa INTEGER NOT NULL DEFAULT 0,
    dfa_days_left INTEGER NOT NULL DEFAULT 0,
    is_waivers INTEGER NOT NULL DEFAULT 0,
    waivers_days_left INTEGER NOT NULL DEFAULT 0,
    rule5_years_protected INTEGER NOT NULL DEFAULT 0,
    options_used INTEGER NOT NULL DEFAULT 0,
    mlb_service_years INTEGER NOT NULL DEFAULT 0,
    mlb_service_days INTEGER NOT NULL DEFAULT 0,
    pro_service_years INTEGER NOT NULL DEFAULT 0,
    contract_years INTEGER NOT NULL DEFAULT 0,
    contract_current_year INTEGER NOT NULL DEFAULT 0,
    contract_salary INTEGER NOT NULL DEFAULT 0,
    fa_years_left INTEGER NOT NULL DEFAULT 0,
    is_major_contract INTEGER NOT NULL DEFAULT 0,
    draft_year INTEGER NOT NULL DEFAULT 0,
    draft_round INTEGER NOT NULL DEFAULT 0,
    draft_pick INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT,
    PRIMARY KEY (save_id, org_team_id, player_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_org_affiliates_org ON org_affiliates(save_id, org_team_id, level_rank);
CREATE INDEX IF NOT EXISTS idx_org_roster_org_lvl ON org_roster_players(save_id, org_team_id, level_rank, ovr DESC);
CREATE INDEX IF NOT EXISTS idx_org_roster_org_pos ON org_roster_players(save_id, org_team_id, pos_label, level_rank);

CREATE TABLE IF NOT EXISTS org_player_favorites (
    save_id INTEGER NOT NULL,
    org_team_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (save_id, org_team_id, player_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_org_fav_org ON org_player_favorites(save_id, org_team_id);

CREATE TABLE IF NOT EXISTS watchlist_players (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (save_id, player_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_watchlist_save ON watchlist_players(save_id);

CREATE TABLE IF NOT EXISTS org_gm_boards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    save_id INTEGER NOT NULL,
    org_team_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_org_gm_boards_org ON org_gm_boards(save_id, org_team_id);

CREATE TABLE IF NOT EXISTS org_gm_board_slots (
    board_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    pos_box TEXT NOT NULL,
    slot_key TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (board_id, player_id),
    FOREIGN KEY (board_id) REFERENCES org_gm_boards(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_org_gm_slots_board ON org_gm_board_slots(board_id, pos_box, slot_key, sort_order);

CREATE TABLE IF NOT EXISTS season_team_batting (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    stint_order INTEGER NOT NULL DEFAULT 1,
    g INTEGER NOT NULL DEFAULT 0,
    ab INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    doubles INTEGER NOT NULL DEFAULT 0,
    triples INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    rbi INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    ibb INTEGER NOT NULL DEFAULT 0,
    hbp INTEGER NOT NULL DEFAULT 0,
    sf INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    sb INTEGER NOT NULL DEFAULT 0,
    war REAL,
    PRIMARY KEY (save_id, player_id, league_id, season, team_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS season_team_pitching (
    save_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    stint_order INTEGER NOT NULL DEFAULT 1,
    g INTEGER NOT NULL DEFAULT 0,
    gs INTEGER NOT NULL DEFAULT 0,
    w INTEGER NOT NULL DEFAULT 0,
    l INTEGER NOT NULL DEFAULT 0,
    sv INTEGER NOT NULL DEFAULT 0,
    outs INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    er INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    hbp INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    war REAL,
    PRIMARY KEY (save_id, player_id, league_id, season, team_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_stb_player ON season_team_batting(save_id, player_id, league_id, season);
CREATE INDEX IF NOT EXISTS idx_stp_player ON season_team_pitching(save_id, player_id, league_id, season);

CREATE TABLE IF NOT EXISTS org_player_stats (
    save_id INTEGER NOT NULL,
    org_team_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    season_year INTEGER NOT NULL,
    stat_type TEXT NOT NULL,
    level_code TEXT NOT NULL,
    g INTEGER NOT NULL DEFAULT 0,
    gs INTEGER NOT NULL DEFAULT 0,
    pa INTEGER NOT NULL DEFAULT 0,
    ab INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    doubles INTEGER NOT NULL DEFAULT 0,
    triples INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    rbi INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    hbp INTEGER NOT NULL DEFAULT 0,
    sf INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    sb INTEGER NOT NULL DEFAULT 0,
    outs INTEGER NOT NULL DEFAULT 0,
    w INTEGER NOT NULL DEFAULT 0,
    l INTEGER NOT NULL DEFAULT 0,
    sv INTEGER NOT NULL DEFAULT 0,
    hld INTEGER NOT NULL DEFAULT 0,
    er INTEGER NOT NULL DEFAULT 0,
    ha INTEGER NOT NULL DEFAULT 0,
    hra INTEGER NOT NULL DEFAULT 0,
    war REAL,
    source TEXT NOT NULL DEFAULT 'csv',
    PRIMARY KEY (save_id, org_team_id, player_id, season_year, stat_type, level_code),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS org_player_snapshots (
    save_id INTEGER NOT NULL,
    org_team_id INTEGER NOT NULL,
    as_of_date TEXT NOT NULL,
    player_id INTEGER NOT NULL,
    level_code TEXT NOT NULL,
    level_rank INTEGER NOT NULL DEFAULT 9,
    ovr INTEGER NOT NULL DEFAULT 0,
    pot INTEGER NOT NULL DEFAULT 0,
    ops REAL,
    era REAL,
    pa INTEGER NOT NULL DEFAULT 0,
    outs INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, org_team_id, as_of_date, player_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS org_minor_games (
    save_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    game_date TEXT NOT NULL,
    season INTEGER NOT NULL,
    away_team_id INTEGER NOT NULL,
    home_team_id INTEGER NOT NULL,
    box_file TEXT NOT NULL,
    box_mtime REAL,
    PRIMARY KEY (save_id, game_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS org_minor_game_batting (
    save_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    game_date TEXT NOT NULL,
    ab INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    doubles INTEGER NOT NULL DEFAULT 0,
    triples INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    rbi INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    hbp INTEGER NOT NULL DEFAULT 0,
    sf INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    sb INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, game_id, player_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS org_minor_game_pitching (
    save_id INTEGER NOT NULL,
    game_id INTEGER NOT NULL,
    player_id INTEGER NOT NULL,
    team_id INTEGER NOT NULL,
    league_id INTEGER NOT NULL,
    season INTEGER NOT NULL,
    game_date TEXT NOT NULL,
    is_starter INTEGER NOT NULL DEFAULT 0,
    outs INTEGER NOT NULL DEFAULT 0,
    h INTEGER NOT NULL DEFAULT 0,
    r INTEGER NOT NULL DEFAULT 0,
    er INTEGER NOT NULL DEFAULT 0,
    bb INTEGER NOT NULL DEFAULT 0,
    k INTEGER NOT NULL DEFAULT 0,
    hr INTEGER NOT NULL DEFAULT 0,
    w INTEGER NOT NULL DEFAULT 0,
    l INTEGER NOT NULL DEFAULT 0,
    sv INTEGER NOT NULL DEFAULT 0,
    hld INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (save_id, game_id, player_id),
    FOREIGN KEY (save_id) REFERENCES saves(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_org_stats_org ON org_player_stats(save_id, org_team_id, season_year);
CREATE INDEX IF NOT EXISTS idx_org_snap_org_date ON org_player_snapshots(save_id, org_team_id, as_of_date);
CREATE INDEX IF NOT EXISTS idx_org_minor_gb_season ON org_minor_game_batting(save_id, season, player_id);
CREATE INDEX IF NOT EXISTS idx_org_minor_gp_season ON org_minor_game_pitching(save_id, season, player_id);
"""


def _ensure_column(conn: sqlite3.Connection, table: str, col: str, col_def: str) -> None:
    existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if col not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


def reset_milestone_rules_to_defaults(conn: sqlite3.Connection) -> int:
    """Replaces milestone_rules with DEFAULT_MILESTONE_RULES in exact sort_order."""
    conn.execute("DELETE FROM milestones_achieved")
    conn.execute("DELETE FROM special_feats")
    conn.execute("DELETE FROM milestone_rules")
    for idx, (st, sc, sk, th, lbl, tier, cd_start, grp) in enumerate(DEFAULT_MILESTONE_RULES):
        so = (idx + 1) * 10
        conn.execute(
            """INSERT INTO milestone_rules
               (stat_type, scope, stat_key, threshold, label, tier, countdown_start, group_key, enabled, visible, sort_order)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?)""",
            (st, sc, sk, th, lbl, tier, cd_start, grp, so),
        )
    return len(DEFAULT_MILESTONE_RULES)


def init_db(db_path: Path = DB_PATH) -> None:
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(SCHEMA_SQL)

        # Safe migrations for existing databases
        _ensure_column(conn, "saves", "focus_team_id", "INTEGER")
        _ensure_column(conn, "saves", "rollback_cutoff_date", "TEXT")
        _ensure_column(conn, "saves", "rollback_cutoff_inclusive", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "saves", "rollback_cutoff_mtime", "REAL")
        _ensure_column(conn, "games", "box_mtime", "REAL")
        _ensure_column(conn, "milestone_rules", "tier", "TEXT NOT NULL DEFAULT 'common'")
        _ensure_column(conn, "milestone_rules", "countdown_start", "INTEGER")
        _ensure_column(conn, "milestone_rules", "group_key", "TEXT")
        _ensure_column(conn, "milestone_rules", "visible", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(conn, "milestone_rules", "sort_order", "INTEGER NOT NULL DEFAULT 9999")
        _ensure_column(conn, "milestones_achieved", "opponent_player_id", "INTEGER")
        _ensure_column(conn, "milestones_achieved", "opponent_player_name", "TEXT")
        _ensure_column(conn, "milestones_achieved", "play_context", "TEXT")
        _ensure_column(conn, "special_feats", "rule_id", "INTEGER")
        _ensure_column(conn, "special_feats", "tier", "TEXT NOT NULL DEFAULT 'rare'")
        _ensure_column(conn, "special_feats", "subject_type", "TEXT NOT NULL DEFAULT 'batting'")
        _ensure_column(conn, "game_batting", "hbp", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "game_batting", "sf", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "game_pitching", "hbp", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "career_baseline_batting", "hbp", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "career_baseline_batting", "sf", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "career_baseline_pitching", "hld", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "career_baseline_pitching", "r", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_batting", "doubles", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_batting", "triples", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_batting", "hbp", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_batting", "sf", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_batting", "k", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_pitching", "gs", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_pitching", "l", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_pitching", "h", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_pitching", "r", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_pitching", "er", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_pitching", "bb", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "export_season_pitching", "r", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "games", "is_postseason", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "games", "box_record_games", "INTEGER")
        _ensure_column(conn, "games", "box_is_playoff", "INTEGER")
        _ensure_column(conn, "teams", "subleague", "TEXT")
        _ensure_column(conn, "historical_seasons_pitching", "hr", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "export_season_batting", "ibb", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "export_season_batting", "war", "REAL")
        _ensure_column(conn, "historical_seasons_batting", "ibb", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "historical_seasons_batting", "war", "REAL")
        _ensure_column(conn, "career_baseline_batting", "ibb", "INTEGER NOT NULL DEFAULT 0")
        _ensure_column(conn, "career_baseline_batting", "war", "REAL")
        _ensure_column(conn, "export_season_pitching", "war", "REAL")
        _ensure_column(conn, "historical_seasons_pitching", "war", "REAL")
        _ensure_column(conn, "career_baseline_pitching", "war", "REAL")
        _ensure_column(conn, "localization_names", "source", "TEXT NOT NULL DEFAULT 'auto'")
        _ensure_column(conn, "localization_names", "first_seen_at", "TEXT")
        conn.execute("UPDATE localization_names SET source = 'manual' WHERE is_manual = 1 AND source != 'manual'")
        conn.execute("UPDATE localization_names SET first_seen_at = updated_at WHERE first_seen_at IS NULL AND updated_at IS NOT NULL")

        # Clean up any duplicate league_events rows (handles message_id >= 100000,
        # interpolated event_date drift, and post-insert event_type normalization)
        conn.execute(
            """DELETE FROM league_events
               WHERE id NOT IN (
                   SELECT MIN(id)
                   FROM league_events
                   GROUP BY save_id,
                            COALESCE(season, CAST(substr(COALESCE(event_date, ''), 1, 4) AS INTEGER), 0),
                            COALESCE(title, ''),
                            CASE WHEN COALESCE(body, '') = '' THEN COALESCE(event_date, '') ELSE substr(body, 1, 120) END
               )"""
        )

        # Seed / migrate default milestone rules
        preset_row = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'rules_preset_version'"
        ).fetchone()
        if not preset_row or preset_row[0] != RULES_PRESET_VERSION:
            reset_milestone_rules_to_defaults(conn)
            conn.execute(
                "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('rules_preset_version', ?)",
                (RULES_PRESET_VERSION,),
            )
        else:
            # Preserve user edits on existing rows, backfill any missing defaults & sort_order
            for idx, (st, sc, sk, th, lbl, tier, cd_start, grp) in enumerate(DEFAULT_MILESTONE_RULES):
                so = (idx + 1) * 10
                row = conn.execute(
                    "SELECT id, tier, countdown_start, group_key, sort_order FROM milestone_rules "
                    "WHERE stat_type=? AND scope=? AND stat_key=? AND threshold=?",
                    (st, sc, sk, th),
                ).fetchone()
                if not row:
                    conn.execute(
                        """INSERT INTO milestone_rules
                           (stat_type, scope, stat_key, threshold, label, tier, countdown_start, group_key, enabled, visible, sort_order)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?)""",
                        (st, sc, sk, th, lbl, tier, cd_start, grp, so),
                    )
                else:
                    if row[4] != so:
                        conn.execute("UPDATE milestone_rules SET sort_order=? WHERE id=?", (so, row[0]))
                    if row[2] is None and cd_start is not None:
                        conn.execute(
                            "UPDATE milestone_rules SET tier=?, countdown_start=?, group_key=? WHERE id=?",
                            (tier, cd_start, grp, row[0]),
                        )

        # Default app settings
        conn.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('theme', 'light')")
        conn.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('use_korean_names', '1')")
        conn.commit()


@contextmanager
def get_conn(db_path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA cache_size=-32000;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
