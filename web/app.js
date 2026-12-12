const state = {
  leagueId: "",
  leagueInitialized: false,
  focusTeamId: "",
  scopeMode: "league", // "team" | "league"
  activeTab: "dashboard",
  msScope: "",    // "" | career | season | game | history
  msSeason: "",   // "" | "2027" | "2026" ...
  msSubject: "",  // "" | batting | pitching | team
  msTier: "",     // "" | legendary | epic | rare | common
  ruleScope: "",  // "" | career | season | game
  locType: "",    // "" | team | player
  locSource: "",  // "" | mapped | auto | curated | manual
  locPage: 1,
  locTotalPages: 1,
  eventType: "",
  useKorean: true,
  status: null,
  teams: [],
  eventsCache: [],
  rulesCache: [],
  unifiedCache: [],
  focusedCell: null, // { td, recordId, field }
  selectedPlayerId: null,
  selectedEventId: null,
  lastSyncSignature: "",
  expandedRuleGroups: new Set(),
};

const SCOPE_LABELS = {
  game: "경기",
  season: "시즌",
  career: "통산",
  streak: "연속",
  ps_game: "PS 경기",
  ps_season: "단일 PS",
  ps_career: "PS 통산",
  ps_streak: "PS 연속",
  postseason: "포스트시즌",
  history: "이력",
};

const STAT_KEY_KO = {
  __debut__: "데뷔 첫 기록",
  g: "경기수", h: "안타", hr: "홈런", rbi: "타점", r: "득점", sb: "도루", bb: "볼넷",
  avg: "타율", obp: "출루율", ops: "OPS", gs: "선발등판", ip: "이닝", w: "승리",
  hld: "홀드", sv: "세이브", k: "탈삼진", era: "ERA", fip: "FIP",
  first_start_w: "데뷔 선발승", first_relief_w: "데뷔 구원승",
  club_hr_sb: "홈런-도루 클럽", triple_crown_batting: "타자 트리플크라운", triple_crown_pitching: "투수 트리플크라운",
  ps_berth: "포스트시즌 진출", ps_win_wc: "와일드카드 승리", ps_win_ds: "디비전 시리즈 승리",
  ps_win_cs: "리그챔피언십 승리", ps_win_ws: "월드시리즈 우승",
  title_avg: "타격왕", title_hr: "홈런왕", title_rbi: "타점왕", title_h: "안타왕", title_r: "득점왕", title_obp: "출루왕", title_sb: "도루왕", title_ops: "OPS 1위",
  title_era: "ERA 1위", title_fip: "FIP 1위", title_w: "다승왕", title_sv: "구원왕(세이브)", title_hld: "홀드왕", title_k: "탈삼진왕", title_ip: "최다이닝 1위", title_wpct: "승률왕",
  award_bat_wm: "이주의/이달의 타자상", award_bat_pos: "포지션별 타격상",
  award_pit_wm: "이주의/이달의 투수상", award_reliever: "구원투수상", award_cy: "사이영상",
  award_allstar: "올스타 출전/선정", award_rookie_wm: "이주의/이달의 신인상", award_roy: "신인왕",
  award_defense: "포지션별 수비상", award_mvp: "리그 MVP",
  cycle: "사이클링히트", cg: "완투", sho: "완봉", maddux: "매덕스", no_hitter: "노히트노런", perfect_game: "퍼펙트게임",
  team_no_hitter: "팀 노히트노런", team_perfect_game: "팀 퍼펙트게임",
  all_starters_hit: "선발 전원 안타", all_starters_run: "선발 전원 득점", all_starters_rbi: "선발 전원 타점",
  all_batters_hit: "출장 전원 안타", all_batters_run: "출장 전원 득점", all_batters_rbi: "출장 전원 타점",
  grand_slam: "만루홈런", walkoff_hr: "끝내기 홈런", walkoff_hit: "끝내기 안타", walkoff_other: "끝내기 타점",
  immaculate_inning: "무결점 이닝", b2b_hr: "연속 타자 홈런",
  streak_h: "연속 경기 안타", streak_hr: "연속 경기 홈런", streak_r: "연속 경기 득점", streak_rbi: "연속 경기 타점",
  streak_ob: "연속 경기 출루", streak_sb: "연속 경기 도루", streak_g: "연속 경기 출장",
  consec_ab_h: "연타석 안타", consec_ab_hr: "연타석 홈런", consec_ab_k: "연타석 삼진",
  streak_scoreless_ip: "연속 무실점 이닝", streak_nohit_ip: "연속 노히트 이닝", streak_perfect_ip: "연속 퍼펙트 이닝",
  streak_w: "연속 경기 승리", streak_sv: "연속 경기 세이브", streak_hld: "연속 경기 홀드",
  streak_qs: "연속 경기 QS", streak_qs_plus: "연속 경기 QS+",
};

const SUBJECT_LABELS = {
  batting: "타자",
  pitching: "투수",
  team: "팀",
  common: "공통",
};

const TIER_LABELS = {
  legendary: "LEGENDARY",
  epic: "EPIC",
  rare: "RARE",
  common: "COMMON",
};

const EVENT_LABELS = {
  trade: "트레이드",
  signing: "FA / 계약",
  award: "수상",
  championship: "우승 / PS",
  injury: "부상",
  retirement: "은퇴",
  milestone: "마일스톤",
};

const EVENT_TAGS = {
  trade: "tag-accent",
  signing: "tag-green",
  award: "tag-gold",
  championship: "tag-gold",
  injury: "tag-red",
  retirement: "tag-neutral",
  milestone: "tag-accent",
};

/* ---------- Custom Dropdown Enhancer (Eliminates Windows Chromium native <select> popup bug) ---------- */
function closeAllCustomSelects(except = null) {
  document.querySelectorAll(".cselect.open").forEach((el) => {
    if (el !== except) el.classList.remove("open");
  });
}

function syncCustomSelect(sel) {
  if (!sel || !sel._cselect) return;
  const { btn, menu } = sel._cselect;
  const selectedOpt = sel.options[sel.selectedIndex];
  btn.textContent = selectedOpt ? selectedOpt.textContent : "";
  btn.title = sel.title || btn.textContent;
  menu.innerHTML = "";
  for (const opt of sel.options) {
    const item = document.createElement("div");
    item.className = "cselect-item" + (opt.value === sel.value ? " selected" : "");
    item.textContent = opt.textContent;
    item.dataset.value = opt.value;
    item.addEventListener("click", (e) => {
      e.stopPropagation();
      const changed = sel.value !== opt.value;
      sel.value = opt.value;
      syncCustomSelect(sel);
      sel._cselect.wrap.classList.remove("open");
      if (changed) sel.dispatchEvent(new Event("change", { bubbles: true }));
    });
    menu.appendChild(item);
  }
}

function enhanceSelect(sel) {
  if (!sel || sel._cselect) return;
  const wrap = document.createElement("div");
  wrap.className = "cselect";
  sel.parentNode.insertBefore(wrap, sel);
  sel.classList.add("cselect-native");
  wrap.appendChild(sel);

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "cselect-btn";
  const menu = document.createElement("div");
  menu.className = "cselect-menu";

  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const isOpen = wrap.classList.contains("open");
    closeAllCustomSelects(wrap);
    if (!isOpen) {
      syncCustomSelect(sel);
      wrap.classList.add("open");
      const activeItem = menu.querySelector(".cselect-item.selected");
      if (activeItem) activeItem.scrollIntoView({ block: "nearest" });
    } else {
      wrap.classList.remove("open");
    }
  });

  wrap.appendChild(btn);
  wrap.appendChild(menu);
  sel._cselect = { wrap, btn, menu };
  syncCustomSelect(sel);
}

document.addEventListener("click", () => closeAllCustomSelects());
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeAllCustomSelects();
});

/* ---------- Theme (Persisted in both localStorage & SQLite) ---------- */
function applyTheme(theme, persistBackend = false) {
  const t = theme === "dark" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", t);
  try { localStorage.setItem("ootp_tracker_theme", t); } catch (e) {}
  const sun = document.getElementById("themeIconSun");
  const moon = document.getElementById("themeIconMoon");
  const lbl = document.getElementById("themeLabel");
  if (t === "dark") {
    sun.style.display = "inline";
    moon.style.display = "none";
    lbl.textContent = "라이트";
  } else {
    sun.style.display = "none";
    moon.style.display = "inline";
    lbl.textContent = "다크";
  }
  if (persistBackend) {
    api("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: "theme", value: t }),
    }).catch(() => {});
  }
}

async function initSettingsAndTheme() {
  const localTheme = localStorage.getItem("ootp_tracker_theme");
  if (localTheme) applyTheme(localTheme, false);
  try {
    const res = await api("/api/settings");
    const s = res.settings || {};
    if (s.theme && s.theme !== localTheme) {
      applyTheme(s.theme, false);
    } else if (!localTheme) {
      applyTheme(s.theme || "light", false);
    }
    state.useKorean = (s.use_korean_names ?? "1") === "1";
    const chk = document.getElementById("useKoreanNamesCheck");
    if (chk) chk.checked = state.useKorean;
    document.getElementById("metaLang").textContent = state.useKorean ? "한글" : "영문";
  } catch (e) {
    applyTheme(localTheme || "light", false);
  }
}

/* ---------- Utilities ---------- */
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function tierBadge(tier) {
  const t = tier || "common";
  return `<span class="tier-badge tier-${esc(t)}">${TIER_LABELS[t] || t.toUpperCase()}</span>`;
}

function showToast(msg, ms = 3200) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add("hidden"), ms);
}

async function api(url, opts = {}) {
  const res = await fetch(url, opts);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "API 오류");
  }
  return res.json();
}

function qParams(obj) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(obj)) {
    if (v !== "" && v !== null && v !== undefined) p.set(k, v);
  }
  const s = p.toString();
  return s ? "?" + s : "";
}

function activeScopeParams(extra = {}) {
  const teamId = state.scopeMode === "team" && state.focusTeamId ? state.focusTeamId : "";
  return qParams({ league_id: state.leagueId, team_id: teamId, ...extra });
}

function formatSyncClock(isoStr, withSeconds = true) {
  if (!isoStr) return "-";
  const m = String(isoStr).match(/T(\d{2}:\d{2})(?::(\d{2}))?/);
  if (!m) return String(isoStr).slice(-8);
  return withSeconds && m[2] ? `${m[1]}:${m[2]}` : m[1];
}

function historyLabelTagClass(label) {
  const s = String(label || "");
  if (s.includes("우승") || s.includes("수상") || s.includes("MVP") || s.includes("사이영") || s.includes("신인왕") || s.includes("골드") || s.includes("실버") || s.includes("이달") || s.includes("이주")) return "tag-gold";
  if (s.includes("트레이드")) return "tag-accent";
  if (s.includes("계약") || s.includes("FA") || s.includes("웨이버") || s.includes("구매")) return "tag-green";
  if (s.includes("부상")) return "tag-red";
  return "tag-neutral";
}

function formatIP(outs) {
  const n = Number(outs || 0);
  return `${Math.floor(n / 3)}.${n % 3}`;
}

function updateScopeUI() {
  const hasTeam = Boolean(state.focusTeamId);
  const btnTeam = document.getElementById("scopeMyTeamBtn");
  const btnLeague = document.getElementById("scopeLeagueBtn");
  btnTeam.disabled = !hasTeam;
  if (!hasTeam && state.scopeMode === "team") state.scopeMode = "league";
  btnTeam.classList.toggle("active", state.scopeMode === "team");
  btnLeague.classList.toggle("active", state.scopeMode === "league");

  const metaScope = document.getElementById("metaScope");
  if (state.scopeMode === "team" && hasTeam) {
    const t = state.teams.find((x) => String(x.team_id) === String(state.focusTeamId));
    metaScope.textContent = t ? t.name : "내 팀";
  } else {
    const lf = document.getElementById("leagueFilter");
    const opt = lf.options[lf.selectedIndex];
    metaScope.textContent = opt ? opt.textContent.replace(/\s*\(\d+G\)/, "") : "전체";
  }
}

/* ---------- Saves & Status ---------- */
async function initSaves() {
  const data = await api("/api/saves/discover");
  const sel = document.getElementById("saveSelect");
  sel.innerHTML = "";

  const allPaths = new Map();
  for (const s of data.registered) allPaths.set(s.path, s.name);
  for (const s of data.discovered) if (!allPaths.has(s.path)) allPaths.set(s.path, s.name);

  if (allPaths.size === 0) {
    sel.innerHTML = `<option value="">세이브 없음</option>`;
    syncCustomSelect(sel);
    return;
  }

  for (const [path, name] of allPaths.entries()) {
    const opt = document.createElement("option");
    opt.value = path;
    opt.textContent = name;
    sel.appendChild(opt);
  }

  const st = await api("/api/status");
  let prefetched = null;
  if (st.active_save) {
    sel.value = st.active_save.path;
    prefetched = st;
  } else {
    const firstPath = sel.options[0].value;
    if (firstPath) {
      await api("/api/saves/select", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: firstPath }),
      });
    }
  }
  syncCustomSelect(sel);
  return prefetched;
}

async function loadTeamOptions() {
  const td = await api("/api/teams" + qParams({ league_id: state.leagueId }));
  state.teams = td.teams || [];
  const sel = document.getElementById("myTeamSelect");
  sel.innerHTML = `<option value="">내 팀 미지정</option>`;
  for (const t of state.teams) {
    const up = (t.english_name || t.name || "").toUpperCase();
    if (up.includes("ALL-STARS") || up.includes("FUTURE STARS")) continue;
    const opt = document.createElement("option");
    opt.value = t.team_id;
    opt.textContent = t.is_expansion ? `${t.name} [신생]` : t.name;
    sel.appendChild(opt);
  }
  if (state.focusTeamId && [...sel.options].some((o) => o.value === String(state.focusTeamId))) {
    sel.value = String(state.focusTeamId);
  } else {
    sel.value = "";
  }
  syncCustomSelect(sel);
  updateScopeUI();
}

async function refreshStatus(prefetchedStatus = null) {
  const initialSt = prefetchedStatus || (await api("/api/status"));
  const trackedLeagues = (initialSt.leagues || []).filter((x) => x.tracked);

  const lf = document.getElementById("leagueFilter");
  const prev = lf.value;
  lf.innerHTML = `<option value="">전체 리그</option>`;
  for (const l of trackedLeagues) {
    const opt = document.createElement("option");
    opt.value = l.league_id;
    opt.textContent = `${l.abbr || l.name} (${l.game_count}G)`;
    lf.appendChild(opt);
  }

  if (!state.leagueInitialized) {
    state.leagueInitialized = true;
    const mlb = trackedLeagues.find((l) => (l.abbr || "").toUpperCase() === "MLB" || l.name.toUpperCase().includes("MAJOR LEAGUE"));
    if (mlb) {
      state.leagueId = String(mlb.league_id);
      lf.value = state.leagueId;
    }
    if (initialSt.active_save && initialSt.active_save.focus_team_id) {
      state.focusTeamId = String(initialSt.active_save.focus_team_id);
      state.scopeMode = "team";
    }
  } else if ([...lf.options].some((o) => o.value === prev)) {
    lf.value = prev;
    state.leagueId = lf.value;
  }
  syncCustomSelect(lf);

  const scopeQs = activeScopeParams();
  const [, st] = await Promise.all([
    loadTeamOptions(),
    scopeQs ? api("/api/status" + scopeQs) : Promise.resolve(initialSt),
  ]);
  state.status = st;
  const c = st.counts || {};

  const badge = document.getElementById("watchBadge");
  const badgeText = document.getElementById("watchBadgeText");
  const lastSyncedIso = c.last_synced_at || (st.active_save ? st.active_save.last_synced_at : "");
  const syncHHMM = formatSyncClock(lastSyncedIso, false);
  const syncHHMMSS = formatSyncClock(lastSyncedIso, true);
  if (st.watching) {
    badge.className = "watch-pill on";
    badgeText.textContent = lastSyncedIso ? `감시 중 · ${syncHHMM}` : "감시 중";
    badge.title = lastSyncedIso ? `자동 감시 활성 · 마지막 동기화: ${lastSyncedIso.replace("T", " ")}` : "자동 감시 활성";
  } else {
    badge.className = "watch-pill";
    badgeText.textContent = "대기";
    badge.title = "자동 감시 대기";
  }

  document.getElementById("navCntMilestones").textContent = (c.unified_milestones ?? 0).toLocaleString();
  const unlocActive = c.unlocalized_active ?? 0;
  const navUnloc = document.getElementById("navCntUnloc");
  if (navUnloc) {
    navUnloc.textContent = unlocActive.toLocaleString();
    navUnloc.style.display = unlocActive > 0 ? "inline-flex" : "none";
  }
  const subBadge = document.getElementById("locUnlocSubBadge");
  if (subBadge) {
    subBadge.textContent = unlocActive.toLocaleString();
    subBadge.classList.toggle("hidden", unlocActive <= 0);
  }
  document.getElementById("navCntPlayers").textContent = (c.players ?? 0).toLocaleString();
  document.getElementById("navCntEvents").textContent = (c.events ?? 0).toLocaleString();

  document.getElementById("metaSaveName").textContent = st.active_save ? st.active_save.name : "-";
  const worldEl = document.getElementById("metaWorldDate");
  if (worldEl) {
    const rb = st.rollback_status;
    worldEl.textContent = rb && rb.world_date ? rb.world_date : "-";
    worldEl.title = rb && rb.saved_at ? `마지막 정상 저장: ${rb.saved_at}` : "world.dat 저장일";
  }
  const actEl = document.getElementById("metaLatestActivity");
  if (actEl) {
    const actDate = c.global_latest_activity_date || c.latest_activity_date || "-";
    actEl.textContent = actDate;
    actEl.title = `최근 경기: ${c.latest_game_date || "-"} / 최근 소식: ${c.latest_event_date || "-"}`;
  }
  document.getElementById("metaLatestDate").textContent = c.latest_game_date || "-";
  const syncEl = document.getElementById("metaLastSynced");
  if (syncEl) {
    syncEl.textContent = syncHHMMSS;
    syncEl.title = lastSyncedIso ? lastSyncedIso.replace("T", " ") : "";
  }
  document.getElementById("metaBaseline").textContent = c.has_baseline ? "적용됨" : "박스스코어만";
  document.getElementById("metaLang").textContent = state.useKorean ? "한글" : "영문";
  state.lastSyncSignature = `${lastSyncedIso || ""}|${c.games || 0}|${c.events || 0}|${c.milestones || 0}|${c.feats || 0}`;
  renderRollbackUI(st.rollback_status);
  renderExportBanner(st);
  renderSabermetricsBanner(st);
  updateScopeUI();
}

async function setFocusTeam(teamId) {
  const tid = teamId ? Number(teamId) : null;
  await api("/api/saves/focus-team", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ team_id: tid }),
  });
  state.focusTeamId = tid ? String(tid) : "";
  state.scopeMode = tid ? "team" : "league";
  updateScopeUI();
  await refreshStatus();
  await loadCurrentTab();
  if (tid) {
    const t = state.teams.find((x) => String(x.team_id) === String(tid));
    showToast(`내 팀: ${t ? t.name : tid}`);
  } else {
    showToast("리그 전체 보기로 전환했습니다.");
  }
}

/* ---------- 1. Dashboard ---------- */
function _renderSteppedBarCell(bar, statLabel) {
  if (!bar) {
    return `<td class="mono muted">-</td>`;
  }
  const isZero = !bar.value || bar.value <= 0;
  const pct = Math.max(0, Math.min(100, Number(bar.pct || 0)));
  const isImminent = !bar.maxed && !isZero && pct >= 85;
  const chipHtml =
    bar.achieved !== null && bar.achieved !== undefined
      ? `<span class="ms-bar-chip tier-${esc(bar.achieved_tier || "common")}">${bar.achieved}✓</span>`
      : "";
  const targetTxt = bar.maxed ? "MAX" : `/${bar.target}`;
  const tooltip = bar.maxed
    ? `${statLabel}: ${bar.display} (최고 기준 ${bar.achieved} 돌파)`
    : bar.achieved !== null && bar.achieved !== undefined
      ? `${statLabel}: ${bar.display} (${bar.achieved} 달성 → 다음 목표 ${bar.target}, 구간 ${Math.round(pct)}%)`
      : `${statLabel}: ${bar.display} / 목표 ${bar.target} (${Math.round(pct)}%)`;
  const fillCls = `ms-bar-fill tier-${esc(bar.target_tier || "common")}${bar.maxed ? " is-maxed" : ""}`;
  const cellCls = `ms-bar-cell${isZero ? " is-zero" : ""}${isImminent ? " is-imminent" : ""}${bar.maxed ? " is-maxed" : ""}`;
  return `
    <td>
      <div class="${cellCls}" title="${esc(tooltip)}">
        <div class="ms-bar-track">
          <div class="${fillCls}" style="width:${pct}%"></div>
          <div class="ms-bar-overlay">
            <span class="ms-bar-left"><span class="ms-bar-val">${esc(bar.display)}</span>${chipHtml}</span>
            <span class="ms-bar-target">${esc(targetTxt)}</span>
          </div>
        </div>
      </div>
    </td>`;
}

function renderTeamSeasonMilestones(data) {
  const emptyEl = document.getElementById("dashTeamSeasonEmpty");
  const batPanel = document.getElementById("dashTeamSeasonBatPanel");
  const pitPanel = document.getElementById("dashTeamSeasonPitPanel");
  if (!emptyEl || !batPanel || !pitPanel) return;

  if (!data || !data.has_team) {
    emptyEl.style.display = "";
    batPanel.style.display = "none";
    pitPanel.style.display = "none";
    return;
  }

  emptyEl.style.display = "none";
  batPanel.style.display = "";
  pitPanel.style.display = "";

  const teamLabel = data.team_name ? `${data.team_name} ` : "우리 팀 ";
  const seasonTxt = data.season ? `${data.season} 시즌` : "현재 시즌";
  const batCols = data.bat_cols || [];
  const pitCols = data.pit_cols || [];
  const batters = data.batters || [];
  const pitchers = data.pitchers || [];

  const batNearCnt = batters.filter((p) => Number(p.max_pct || 0) >= 85).length;
  const pitNearCnt = pitchers.filter((p) => Number(p.max_pct || 0) >= 85).length;

  const batTitle = document.getElementById("dashTeamBatTitle");
  const batMeta = document.getElementById("dashTeamBatMeta");
  const batHead = document.getElementById("dashTeamBatHead");
  const batBody = document.getElementById("dashTeamBatBody");
  if (batTitle) batTitle.textContent = `${teamLabel}시즌 누적 마일스톤 · 타자`;
  if (batMeta) {
    batMeta.textContent = `${seasonTxt} · 타자 ${batters.length}명${batNearCnt ? ` · 임박(85%+) ${batNearCnt}명` : ""} · 임박 순`;
  }
  if (batHead) {
    batHead.innerHTML = `
      <tr>
        <th style="width:154px;">선수</th>
        <th style="width:36px;text-align:center;">G</th>
        <th style="width:45px;text-align:right;">AVG</th>
        <th style="width:45px;text-align:right;">OBP</th>
        <th style="width:47px;text-align:right;">OPS</th>
        ${batCols.map((c) => `<th>${esc(c.label)}</th>`).join("")}
      </tr>`;
  }
  if (batBody) {
    batBody.innerHTML = batters.length
      ? batters.map((p) => `
          <tr>
            <td class="team-ms-player-td">
              <div class="team-ms-player-cell">
                <span class="team-ms-pos">${esc(p.position)}</span>
                <span class="player-link ellipsis" onclick="openPlayer(${p.player_id})" title="${esc(p.player_name)}">${esc(p.player_name)}</span>
              </div>
            </td>
            <td class="mono muted" style="text-align:center;">${p.g}</td>
            <td class="team-ms-rate" style="text-align:right;">${esc(p.avg)}</td>
            <td class="team-ms-rate" style="text-align:right;">${esc(p.obp || ".000")}</td>
            <td class="team-ms-rate" style="text-align:right;">${esc(p.ops)}</td>
            ${batCols.map((c) => _renderSteppedBarCell((p.bars || {})[c.key], c.label)).join("")}
          </tr>`).join("")
      : `<tr><td colspan="${5 + batCols.length}" class="empty-state">현재 시즌 기록이 있는 타자가 없습니다.</td></tr>`;
  }

  const pitTitle = document.getElementById("dashTeamPitTitle");
  const pitMeta = document.getElementById("dashTeamPitMeta");
  const pitHead = document.getElementById("dashTeamPitHead");
  const pitBody = document.getElementById("dashTeamPitBody");
  if (pitTitle) pitTitle.textContent = `${teamLabel}시즌 누적 마일스톤 · 투수`;
  if (pitMeta) {
    pitMeta.textContent = `${seasonTxt} · 투수 ${pitchers.length}명${pitNearCnt ? ` · 임박(85%+) ${pitNearCnt}명` : ""} · 임박 순`;
  }
  if (pitHead) {
    pitHead.innerHTML = `
      <tr>
        <th style="width:154px;">선수</th>
        <th style="width:52px;text-align:center;">G(GS)</th>
        <th style="width:46px;text-align:right;">ERA</th>
        <th style="width:48px;text-align:right;">WHIP</th>
        ${pitCols.map((c) => `<th>${esc(c.label)}</th>`).join("")}
      </tr>`;
  }
  if (pitBody) {
    pitBody.innerHTML = pitchers.length
      ? pitchers.map((p) => {
          const posCls = p.position === "SP" ? " pos-sp" : p.position === "CL" ? " pos-cl" : "";
          return `
          <tr>
            <td class="team-ms-player-td">
              <div class="team-ms-player-cell">
                <span class="team-ms-pos${posCls}">${esc(p.position)}</span>
                <span class="player-link ellipsis" onclick="openPlayer(${p.player_id})" title="${esc(p.player_name)}">${esc(p.player_name)}</span>
              </div>
            </td>
            <td class="mono muted" style="text-align:center;">${p.g}${p.gs ? `(${p.gs})` : ""}</td>
            <td class="team-ms-rate" style="text-align:right;">${esc(p.era)}</td>
            <td class="team-ms-rate" style="text-align:right;">${esc(p.whip || "-")}</td>
            ${pitCols.map((c) => _renderSteppedBarCell((p.bars || {})[c.key], c.label)).join("")}
          </tr>`;
        }).join("")
      : `<tr><td colspan="${4 + pitCols.length}" class="empty-state">현재 시즌 기록이 있는 투수가 없습니다.</td></tr>`;
  }
}

async function loadDashboard() {
  const st = state.status;
  if (!st || !st.active_save) return;
  const c = st.counts;

  const evSub = c.latest_event_date ? `최근 ${c.latest_event_date}` : "수상 · 이적 · 부상";
  document.getElementById("kpiGrid").innerHTML = `
    <div class="kpi-cell"><span class="kpi-label">추적 경기</span><div class="kpi-right"><div class="kpi-val">${(c.games || 0).toLocaleString()}</div><div class="kpi-sub">최근 ${esc(c.latest_game_date || "-")}</div></div></div>
    <div class="kpi-cell"><span class="kpi-label">통산·시즌 기록</span><div class="kpi-right"><div class="kpi-val">${(c.milestones || 0).toLocaleString()}</div><div class="kpi-sub">마일스톤 달성</div></div></div>
    <div class="kpi-cell"><span class="kpi-label">경기 진기록</span><div class="kpi-right"><div class="kpi-val">${(c.feats || 0).toLocaleString()}</div><div class="kpi-sub">개인 · 팀</div></div></div>
    <div class="kpi-cell"><span class="kpi-label">리그 연대기</span><div class="kpi-right"><div class="kpi-val">${(c.events || 0).toLocaleString()}</div><div class="kpi-sub">${esc(evSub)}</div></div></div>
    <div class="kpi-cell"><span class="kpi-label">등록 선수</span><div class="kpi-right"><div class="kpi-val">${(c.players || 0).toLocaleString()}</div><div class="kpi-sub">은퇴 ${c.retired_players || 0} · 신생팀 ${c.expansion_teams || 0}</div></div></div>
  `;

  // Season-End / Initial Export Reminder Banner
  renderExportBanner(st);
  renderSabermetricsBanner(st);

  const [uni, hist, hl, teamSeason] = await Promise.all([
    api("/api/milestones/unified" + activeScopeParams({ limit: 40 })),
    api("/api/milestones/unified" + activeScopeParams({ scope: "history", limit: 60 })),
    api("/api/dashboard/highlights" + activeScopeParams()),
    api("/api/dashboard/team-season-milestones" + activeScopeParams()),
  ]);

  renderTeamSeasonMilestones(teamSeason);

  const showTeamOnCard = state.scopeMode !== "team";
  const raceEl = document.getElementById("dashUnifiedRace");
  const raceList = hl.race_cards || [];
  if (raceEl) {
    raceEl.innerHTML = raceList.length
      ? raceList.map((x) => {
          const tagCls = x.scope === "career" ? "tag-gold" : "tag-accent";
          const pct = Math.max(0, Math.min(100, Number(x.progress_pct || 0)));
          const teamHtml = showTeamOnCard && x.team_name
            ? `<span class="race-team">${esc(x.team_name)}</span>`
            : "";
          return `
        <div class="race-card tier-${esc(x.tier)}" onclick="openPlayer(${x.player_id})">
          <div class="race-top">
            <div class="race-who">
              <span class="race-player" title="${esc(x.player_name)}">${esc(x.player_name)}</span>
              ${teamHtml}
            </div>
            <span class="race-rem">-${x.remaining.toLocaleString()}</span>
          </div>
          <div class="race-tag-row">
            <span class="tag ${tagCls}" title="${esc(x.label)}">${esc(x.label)}</span>
            <span class="race-eta">${esc(x.pace_text || "")}</span>
          </div>
          <div class="race-prog-wrap">
            <div class="race-prog-fill ${pct >= 95 ? "high" : ""}" style="width:${pct}%"></div>
            <div class="race-prog-overlay">
              <span class="race-prog-val">${x.current.toLocaleString()} / ${x.threshold.toLocaleString()}</span>
              <span class="race-prog-pct">${Math.round(pct)}%</span>
            </div>
          </div>
        </div>`;
        }).join("")
      : `<div class="empty-state" style="grid-column:1/-1;padding:18px;">임박한 마일스톤이 없습니다.</div>`;
  }

  const streakEl = document.getElementById("dashActiveStreaks");
  const streakList = hl.active_streaks || [];
  if (streakEl) {
    streakEl.innerHTML = streakList.length
      ? streakList.map((x) => {
          const tagCls = x.subject === "pitching" ? "tag-accent" : "tag-green";
          const pct = Math.max(0, Math.min(100, Number(x.progress_pct || 0)));
          const teamHtml = showTeamOnCard && x.team_name
            ? `<span class="race-team">${esc(x.team_name)}</span>`
            : "";
          const shortLabel = (x.label || "").replace(/\s*진행\s*중$/, "");
          return `
        <div class="race-card tier-${esc(x.tier)}" onclick="openPlayer(${x.player_id})">
          <div class="race-top">
            <div class="race-who">
              <span class="race-player" title="${esc(x.player_name)}">${esc(x.player_name)}</span>
              ${teamHtml}
            </div>
            <span class="race-rem">${x.remaining > 0 ? `-${x.remaining}` : "HOT"}</span>
          </div>
          <div class="race-tag-row">
            <span class="tag ${tagCls}" title="${esc(x.label)}">${esc(shortLabel)}</span>
            <span class="race-eta">${esc(x.last_date || "")}</span>
          </div>
          <div class="race-prog-wrap" title="${esc(x.target_label)}">
            <div class="race-prog-fill ${pct >= 85 ? "high" : ""}" style="width:${pct}%"></div>
            <div class="race-prog-overlay">
              <span class="race-prog-val">${esc((x.target_label || "").replace(/^다음 목표\s*/, "목표 "))}</span>
              <span class="race-prog-pct">${Math.round(pct)}%</span>
            </div>
          </div>
        </div>`;
        }).join("")
      : `<div class="empty-state" style="grid-column:1/-1;padding:14px;">현재 진행 중인 주요 연속 기록이 없습니다.</div>`;
  }

  const recentRecs = (uni.items || []).filter((it) => it.scope !== "history").slice(0, 15);
  document.getElementById("dashMilestonesBody").innerHTML = recentRecs.length
    ? recentRecs.map((it) => {
        const whoHtml = it.player_id
          ? `<span class="player-link" onclick="openPlayer(${it.player_id})">${esc(it.player_name)}</span>`
          : `<b>${esc(it.player_name)}</b>`;
        const detailTxt = `${it.opponent_name ? `${it.opponent_name} · ` : ""}${it.context || ""}`;
        const detailHtml = it.game_id
          ? `<span class="player-link" onclick="openBoxScore(${it.game_id})" title="클릭하여 박스스코어 보기">${esc(detailTxt)}</span>`
          : esc(detailTxt);
        const scopeCls = it.scope === "game" ? "tag-green" : "tag-neutral";
        return `
      <tr class="row-tier-${esc(it.tier)}">
        <td class="mono muted">${esc(it.date)}</td>
        <td>${tierBadge(it.tier)}</td>
        <td><span class="tag ${scopeCls}">${esc(SCOPE_LABELS[it.scope] || it.scope)}</span></td>
        <td>${whoHtml}</td>
        <td><b>${esc(it.label)}</b></td>
        <td class="ellipsis muted" title="${esc(detailTxt)}">${detailHtml}</td>
      </tr>`;
      }).join("")
    : `<tr><td colspan="6" class="empty-state">달성 마일스톤이 없습니다.</td></tr>`;

  // Deduplicate same message_id trades/awards in dashboard summary & exclude routine injuries
  const seenMsg = new Set();
  const recentHist = [];
  for (const h of hist.items || []) {
    if ((h.label || "").startsWith("부상")) continue;
    const dedupKey = h.message_id ? `m_${h.message_id}_${h.player_name}` : h.record_id;
    if (seenMsg.has(dedupKey)) continue;
    seenMsg.add(dedupKey);
    recentHist.push(h);
    if (recentHist.length >= 15) break;
  }

  document.getElementById("dashEventsBody").innerHTML = recentHist.length
    ? recentHist.map((h) => {
        const whoHtml = h.player_id
          ? `<span class="player-link" onclick="openPlayer(${h.player_id})">${esc(h.player_name)}</span>`
          : `<b>${esc(h.player_name || h.team_name || "-")}</b>`;
        const ctxText = h.context || h.label || "";
        const ctxHtml = h.message_id
          ? `<span class="player-link" onclick="jumpToEvent(${h.message_id})" title="클릭하여 원문 소식 보기">${esc(ctxText)}</span>`
          : esc(ctxText);
        return `
      <tr class="row-tier-${esc(h.tier || "common")}">
        <td class="mono muted">${esc(h.date || "-")}</td>
        <td class="dash-tag-td"><span class="tag ${historyLabelTagClass(h.label)}" title="${esc(h.label || "이력")}">${esc(h.label || "이력")}</span></td>
        <td class="ellipsis" title="${esc(h.player_name || "")}">${whoHtml}</td>
        <td class="ellipsis muted" title="${esc(ctxText)}">${ctxHtml}</td>
      </tr>`;
      }).join("")
    : `<tr><td colspan="4" class="empty-state">최근 주요 구단·리그 이력이 없습니다.</td></tr>`;
}

/* ---------- 2. Unified Milestones Page ---------- */
async function loadMilestones() {
  const q = document.getElementById("msSearch").value.trim();

  const [uni, cd, pre] = await Promise.all([
    api("/api/milestones/unified" + activeScopeParams({
      season: state.msSeason,
      scope: state.msScope,
      subject: state.msSubject,
      tier: state.msTier,
      q,
      limit: 300,
    })),
    api("/api/countdowns" + activeScopeParams({ limit: 120 })),
    api("/api/preseason-preview" + activeScopeParams({ limit: 100 })),
  ]);

  // Populate scalable Season Filter dropdown (supports 100+ seasons cleanly)
  const sSel = document.getElementById("msSeasonFilter");
  if (sSel && Array.isArray(uni.seasons)) {
    const curVal = state.msSeason;
    const desiredOpts = ["", ...uni.seasons.map(String)];
    const existingOpts = [...sSel.options].map((o) => o.value);
    if (desiredOpts.join(",") !== existingOpts.join(",")) {
      sSel.innerHTML = `<option value="">전체 시즌</option>` + uni.seasons.map((yr) => `<option value="${yr}">${yr} 시즌</option>`).join("");
      sSel.value = desiredOpts.includes(curVal) ? curVal : "";
      state.msSeason = sSel.value;
      syncCustomSelect(sSel);
    }
  }

  state.unifiedCache = uni.items || [];
  document.getElementById("msRowCount").textContent = `${state.unifiedCache.length} / ${uni.total} records · ${cd.countdowns.length} countdown`;

  document.getElementById("msUnifiedBody").innerHTML = state.unifiedCache.length
    ? state.unifiedCache.map((it) => {
        const whoHtml = it.player_id
          ? `<span class="player-link" onclick="openPlayer(${it.player_id})">${esc(it.player_name)}</span>${it.is_retired ? ' <span class="tag tag-neutral">은퇴</span>' : ""}`
          : `<b>${esc(it.player_name)}</b>`;
        const ctxHtml = it.message_id
          ? `<span class="player-link" onclick="jumpToEvent(${it.message_id})">${esc(it.context)}</span>`
          : it.game_id
            ? `<span class="player-link" onclick="openBoxScore(${it.game_id})" title="클릭하여 경기 박스스코어 보기">${esc(it.context || "경기 기록 보기")}</span>`
            : esc(it.context || "");
        const rid = esc(it.record_id);
        return `
          <tr class="row-tier-${esc(it.tier)}" data-rid="${rid}">
            <td class="mono muted editable" data-field="date" data-val="${esc(it.date)}">${esc(it.date)}</td>
            <td class="editable" data-field="tier" data-val="${esc(it.tier)}">${tierBadge(it.tier)}</td>
            <td><span class="tag tag-neutral">${esc(SCOPE_LABELS[it.scope] || it.scope)}</span></td>
            <td class="muted">${esc(SUBJECT_LABELS[it.subject] || it.subject)}</td>
            <td>${whoHtml}</td>
            <td class="muted">${esc(it.team_name || "")}</td>
            <td class="editable" data-field="label" data-val="${esc(it.label)}"><b>${esc(it.label)}</b></td>
            <td class="muted">${esc(it.opponent_name || "")}</td>
            <td class="ellipsis-lg editable" data-field="context" data-val="${esc(it.context || "")}" title="${esc(it.context || "")}">${ctxHtml}</td>
            <td><button class="btn btn-xs btn-secondary" onclick="openMsEditModal('${rid}')">수정</button></td>
          </tr>`;
      }).join("")
    : `<tr><td colspan="10" class="empty-state">조건에 맞는 마일스톤 기록이 없습니다.</td></tr>`;

  document.getElementById("msCountdownBody").innerHTML = cd.countdowns.length
    ? cd.countdowns.map((x) => `
      <tr class="row-tier-${esc(x.tier)}">
        <td>${tierBadge(x.tier)}</td>
        <td><span class="tag tag-neutral">${esc(x.league_abbr)}</span></td>
        <td><span class="player-link" onclick="openPlayer(${x.player_id})">${esc(x.player_name)}</span></td>
        <td>${esc(x.team_name)}</td>
        <td><b>${esc(x.label)}</b></td>
        <td class="num">${x.current.toLocaleString()} / ${x.threshold.toLocaleString()}</td>
        <td class="num"><b>-${x.remaining.toLocaleString()}</b></td>
        <td>
          <div class="prog-inline">
            <div class="prog-wrap"><div class="prog-fill ${x.progress_pct >= 95 ? "high" : ""}" style="width:${x.progress_pct}%"></div></div>
            <span class="mono muted" style="width:36px;text-align:right;">${x.progress_pct}%</span>
          </div>
        </td>
        <td class="mono muted">${esc(x.pace_text || "-")}</td>
      </tr>`).join("")
    : `<tr><td colspan="9" class="empty-state">임박한 마일스톤 카운트다운이 없습니다.</td></tr>`;

  document.getElementById("msPreseasonBody").innerHTML = pre.previews.length
    ? pre.previews.map((p) => `
      <tr class="row-tier-${esc(p.tier)}">
        <td>${tierBadge(p.tier)}</td>
        <td><span class="tag tag-neutral">${esc(p.league_abbr)}</span></td>
        <td><span class="player-link" onclick="openPlayer(${p.player_id})">${esc(p.player_name)}</span></td>
        <td>${esc(p.team_name)}</td>
        <td><b>${esc(p.label)}</b></td>
        <td class="num">${p.current.toLocaleString()}</td>
        <td class="num"><b>-${p.remaining.toLocaleString()}</b></td>
        <td class="num">연 ${p.projected_annual_pace}</td>
        <td class="num"><span class="tag ${p.likelihood_pct >= 75 ? "tag-green" : "tag-accent"}">${p.likelihood_pct}%</span></td>
      </tr>`).join("")
    : `<tr><td colspan="9" class="empty-state">프리시즌 예측 대상 선수가 없습니다.</td></tr>`;
}

/* ---------- 3. Players DB ---------- */
let _playersReqSeq = 0;
async function loadPlayers() {
  const reqSeq = ++_playersReqSeq;
  const q = document.getElementById("playerSearch").value.trim();
  const retiredOnly = document.getElementById("retiredOnlyCheck").checked;
  const countEl = document.getElementById("playersRowCount");
  if (countEl) countEl.textContent = "검색 중...";
  const data = await api("/api/players" + activeScopeParams({ q, retired_only: retiredOnly ? "true" : "", limit: 200 }));
  if (reqSeq !== _playersReqSeq) return;

  if (countEl) countEl.textContent = `${data.players.length} rows`;

  document.getElementById("playersBody").innerHTML = data.players.length
    ? data.players.map((p) => `
      <tr class="${state.selectedPlayerId === p.player_id ? "selected-row" : ""}" style="cursor:pointer;" onclick="openPlayer(${p.player_id})">
        <td class="num muted">${p.player_id}</td>
        <td>
          <span class="player-link">${esc(p.name)}</span>
          ${state.useKorean && p.english_name && p.english_name !== p.name ? `<span class="sub-en">${esc(p.english_name)}</span>` : ""}
        </td>
        <td class="muted">${esc(p.team_name || "")}</td>
        <td>${p.is_retired ? '<span class="tag tag-neutral">은퇴</span>' : '<span class="tag tag-green">현역</span>'}</td>
        <td class="num">${p.career_h.toLocaleString()} / ${p.career_hr.toLocaleString()}</td>
        <td class="num">${p.career_w.toLocaleString()} / ${p.career_k.toLocaleString()}</td>
        <td>
          ${p.milestones_cnt ? `<span class="tag tag-gold">M${p.milestones_cnt}</span> ` : ""}
          ${p.feats_cnt ? `<span class="tag tag-green">G${p.feats_cnt}</span>` : ""}
        </td>
      </tr>`).join("")
    : `<tr><td colspan="7" class="empty-state">선수가 없습니다.</td></tr>`;
}

async function openPlayer(playerId, opts = {}) {
  const pushHist = opts.pushHistory !== false;
  state.selectedPlayerId = playerId;
  if (state.activeTab !== "players") {
    switchTab("players", false, { pushHistory: false });
    loadPlayers();
  } else {
    document.querySelectorAll("#playersBody tr").forEach((tr) => tr.classList.remove("selected-row"));
  }
  if (pushHist) pushNavState();
  const panel = document.getElementById("playerDetailPanel");
  document.getElementById("playerDetailMeta").textContent = `ID #${playerId}`;
  panel.innerHTML = `<div class="empty-state">불러오는 중...</div>`;

  try {
    const d = await api(`/api/players/${playerId}` + qParams({ league_id: state.leagueId }));
    const p = d.player;
    const baseBat = d.batting_baseline[0];
    const basePit = d.pitching_baseline[0];

    let html = `
      <div class="player-hero">
        <div>
          <h3>
            ${esc(p.name)}
            ${state.useKorean && p.english_name && p.english_name !== p.name ? `<span class="sub-en" style="font-size:12px;">${esc(p.english_name)}</span>` : ""}
            ${p.is_retired ? '<span class="tag tag-neutral">은퇴</span>' : '<span class="tag tag-green">현역</span>'}
          </h3>
          <div class="muted">${esc(p.team_name || "무소속")} · ${esc(p.league_abbr || p.league_name || "")} · ${esc(p.position || "-")}</div>
        </div>
        <span class="mono muted">#${p.player_id}</span>
      </div>
    `;

    const fmtRate3 = (v) => {
      if (v === null || v === undefined || Number.isNaN(v)) return "-";
      const s = v.toFixed(3);
      return v >= 0 && v < 1 ? s.slice(1) : s;
    };
    const fmtRate2 = (v) => {
      if (v === null || v === undefined || Number.isNaN(v)) return "-";
      if (!Number.isFinite(v)) return "∞";
      return v.toFixed(2);
    };
    const calcBatRates = (r) => {
      const ab = r.ab || 0, h = r.h || 0, d2 = r.doubles || 0, d3 = r.triples || 0, hr = r.hr || 0;
      const bb = r.bb || 0, hbp = r.hbp || 0, sf = r.sf || 0;
      const avg = ab > 0 ? h / ab : null;
      const obpDen = ab + bb + hbp + sf;
      const obp = obpDen > 0 ? (h + bb + hbp) / obpDen : null;
      const tb = h + d2 + 2 * d3 + 3 * hr;
      const slg = ab > 0 ? tb / ab : null;
      const ops = obp !== null && slg !== null ? obp + slg : null;
      return { avg, obp, slg, ops, hbp, sf };
    };
    const calcPitRates = (r) => {
      const outs = r.outs || 0, h = r.h || 0, er = r.er || 0, bb = r.bb || 0, k = r.k || 0;
      const era = outs > 0 ? (er * 27) / outs : (er > 0 ? Infinity : null);
      const whip = outs > 0 ? ((h + bb) * 3) / outs : ((h + bb) > 0 ? Infinity : null);
      const k9 = outs > 0 ? (k * 27) / outs : null;
      const kbb = bb > 0 ? k / bb : (k > 0 ? Infinity : null);
      return { era, whip, k9, kbb };
    };
    const fmtInt = (v) => (v === null || v === undefined || Number.isNaN(v)) ? "-" : String(Math.round(v));
    const fmtOne = (v) => (v === null || v === undefined || Number.isNaN(v)) ? "-" : Number(v).toFixed(1);
    const renderBatRow = (labelHtml, r, cls = "", includeAdv = true) => {
      const rt = calcBatRates(r);
      const obpTip = `HBP ${rt.hbp} · SF ${rt.sf}`;
      const pfTip = r.park_pf ? `구장 PF ${Number(r.park_pf).toFixed(3)}` : "리그 기준";
      const advCols = includeAdv
        ? `<td class="num">${fmtRate3(r.woba)}</td><td class="num">${fmtOne(r.wrc)}</td><td class="num" title="${pfTip}"><b>${fmtInt(r.wrc_plus)}</b></td><td class="num">${fmtOne(r.war)}</td>`
        : "";
      return `<tr${cls}><td class="mono">${labelHtml}</td><td class="num">${r.g ?? 0}</td><td class="num">${r.ab ?? 0}</td><td class="num">${r.h ?? 0}</td><td class="num">${r.doubles ?? 0}</td><td class="num">${r.triples ?? 0}</td><td class="num">${r.hr ?? 0}</td><td class="num">${r.rbi ?? 0}</td><td class="num">${r.r ?? 0}</td><td class="num">${r.bb ?? 0}</td><td class="num">${r.k ?? 0}</td><td class="num">${r.sb ?? 0}</td><td class="num">${fmtRate3(rt.avg)}</td><td class="num" title="${obpTip}">${fmtRate3(rt.obp)}</td><td class="num">${fmtRate3(rt.slg)}</td><td class="num"><b>${fmtRate3(rt.ops)}</b></td>${advCols}</tr>`;
    };
    const renderPitRow = (labelHtml, r, cls = "", includeAdv = true) => {
      const rt = calcPitRates(r);
      const pfTip = r.park_pf ? `구장 PF ${Number(r.park_pf).toFixed(3)}` : "리그 기준";
      const advCols = includeAdv
        ? `<td class="num">${fmtRate2(r.fip)}</td><td class="num" title="${pfTip}"><b>${fmtInt(r.era_minus)}</b></td><td class="num" title="${pfTip}">${fmtInt(r.fip_minus)}</td><td class="num">${fmtOne(r.war)}</td>`
        : "";
      return `<tr${cls}><td class="mono">${labelHtml}</td><td class="num">${r.g ?? 0}</td><td class="num">${r.gs ?? 0}</td><td class="num">${r.w ?? 0}</td><td class="num">${r.l ?? 0}</td><td class="num">${r.sv ?? 0}</td><td class="num">${formatIP(r.outs ?? 0)}</td><td class="num">${r.h ?? 0}</td><td class="num">${r.r ?? 0}</td><td class="num">${r.er ?? 0}</td><td class="num">${r.hr ?? 0}</td><td class="num">${r.bb ?? 0}</td><td class="num">${r.k ?? 0}</td><td class="num"><b>${fmtRate2(rt.era)}</b></td><td class="num">${fmtRate2(rt.whip)}</td><td class="num">${fmtRate2(rt.k9)}</td><td class="num">${fmtRate2(rt.kbb)}</td>${advCols}</tr>`;
    };
    const sumObj = (rows, keys) => {
      const out = {};
      for (const k of keys) out[k] = rows.reduce((a, r) => a + (r[k] || 0), 0);
      return out;
    };
    const BAT_THEAD = `<thead><tr><th>시즌</th><th class="num">G</th><th class="num">AB</th><th class="num">H</th><th class="num">2B</th><th class="num">3B</th><th class="num">HR</th><th class="num">RBI</th><th class="num">R</th><th class="num">BB</th><th class="num">K</th><th class="num">SB</th><th class="num">AVG</th><th class="num">OBP</th><th class="num">SLG</th><th class="num">OPS</th><th class="num">wOBA</th><th class="num">wRC</th><th class="num">wRC+</th><th class="num">WAR</th></tr></thead>`;
    const PS_BAT_THEAD = `<thead><tr><th>시즌</th><th class="num">G</th><th class="num">AB</th><th class="num">H</th><th class="num">2B</th><th class="num">3B</th><th class="num">HR</th><th class="num">RBI</th><th class="num">R</th><th class="num">BB</th><th class="num">K</th><th class="num">SB</th><th class="num">AVG</th><th class="num">OBP</th><th class="num">SLG</th><th class="num">OPS</th></tr></thead>`;
    const PIT_THEAD = `<thead><tr><th>시즌</th><th class="num">G</th><th class="num">GS</th><th class="num">W</th><th class="num">L</th><th class="num">SV</th><th class="num">IP</th><th class="num">H</th><th class="num">R</th><th class="num">ER</th><th class="num">HR</th><th class="num">BB</th><th class="num">K</th><th class="num">ERA</th><th class="num">WHIP</th><th class="num">K/9</th><th class="num">K/BB</th><th class="num">FIP</th><th class="num">ERA-</th><th class="num">FIP-</th><th class="num">WAR</th></tr></thead>`;
    const PS_PIT_THEAD = `<thead><tr><th>시즌</th><th class="num">G</th><th class="num">GS</th><th class="num">W</th><th class="num">L</th><th class="num">SV</th><th class="num">IP</th><th class="num">H</th><th class="num">R</th><th class="num">ER</th><th class="num">HR</th><th class="num">BB</th><th class="num">K</th><th class="num">ERA</th><th class="num">WHIP</th><th class="num">K/9</th><th class="num">K/BB</th></tr></thead>`;
    const BAT_KEYS = ["g", "ab", "h", "doubles", "triples", "hr", "rbi", "r", "bb", "hbp", "sf", "k", "sb"];
    const PIT_KEYS = ["g", "gs", "w", "l", "sv", "outs", "h", "r", "er", "hr", "bb", "k"];

    if (d.batting_seasons.length || baseBat) {
      const hasHistBat = d.batting_seasons.some((s) => s.source === "history");
      html += `<div class="detail-section"><h4>타격 기록 (${esc(p.league_abbr || "")})</h4><div class="table-scroll bordered"><table class="data-table">${BAT_THEAD}<tbody>`;
      for (const s of d.batting_seasons) {
        const cls = s.source === "history" ? ' class="hist-row"' : "";
        html += renderBatRow(s.source === "history" ? s.season : `<b>${s.season}</b>`, s, cls, true);
      }
      if (!hasHistBat && baseBat) {
        html += renderBatRow(`~${baseBat.max_season}`, baseBat, ' class="baseline-row"', true);
      }
      if (d.batting_seasons.length > 1 || (!hasHistBat && baseBat && d.batting_seasons.length)) {
        const rowsForSum = hasHistBat ? d.batting_seasons : [...d.batting_seasons, ...(baseBat ? [baseBat] : [])];
        const sumBat = { ...sumObj(rowsForSum, BAT_KEYS), ...(d.batting_career_adv || {}) };
        html += renderBatRow("<b>통산</b>", sumBat, ' class="total-row"', true);
      }
      html += `</tbody></table></div></div>`;
    }

    if (d.pitching_seasons.length || basePit) {
      const hasHistPit = d.pitching_seasons.some((s) => s.source === "history");
      html += `<div class="detail-section"><h4>투구 기록 (${esc(p.league_abbr || "")})</h4><div class="table-scroll bordered"><table class="data-table">${PIT_THEAD}<tbody>`;
      for (const s of d.pitching_seasons) {
        const cls = s.source === "history" ? ' class="hist-row"' : "";
        html += renderPitRow(s.source === "history" ? s.season : `<b>${s.season}</b>`, s, cls, true);
      }
      if (!hasHistPit && basePit) {
        html += renderPitRow(`~${basePit.max_season}`, basePit, ' class="baseline-row"', true);
      }
      if (d.pitching_seasons.length > 1 || (!hasHistPit && basePit && d.pitching_seasons.length)) {
        const rowsForSum = hasHistPit ? d.pitching_seasons : [...d.pitching_seasons, ...(basePit ? [basePit] : [])];
        const sumPit = { ...sumObj(rowsForSum, PIT_KEYS), ...(d.pitching_career_adv || {}) };
        html += renderPitRow("<b>통산</b>", sumPit, ' class="total-row"', true);
      }
      html += `</tbody></table></div></div>`;
    }

    if (d.ps_batting_seasons && d.ps_batting_seasons.length) {
      const psBat = d.ps_batting_seasons;
      html += `<div class="detail-section"><h4>포스트시즌 타격 기록 (${esc(p.league_abbr || "")} PS)</h4><div class="table-scroll bordered"><table class="data-table">${PS_BAT_THEAD}<tbody>`;
      for (const s of psBat) {
        html += renderBatRow(`<b>${s.season}</b>`, s, "", false);
      }
      if (psBat.length > 1) {
        html += renderBatRow("<b>PS 통산</b>", sumObj(psBat, BAT_KEYS), ' class="total-row"', false);
      }
      html += `</tbody></table></div></div>`;
    }

    if (d.ps_pitching_seasons && d.ps_pitching_seasons.length) {
      const psPit = d.ps_pitching_seasons;
      html += `<div class="detail-section"><h4>포스트시즌 투구 기록 (${esc(p.league_abbr || "")} PS)</h4><div class="table-scroll bordered"><table class="data-table">${PS_PIT_THEAD}<tbody>`;
      for (const s of psPit) {
        html += renderPitRow(`<b>${s.season}</b>`, s, "", false);
      }
      if (psPit.length > 1) {
        html += renderPitRow("<b>PS 통산</b>", sumObj(psPit, PIT_KEYS), ' class="total-row"', false);
      }
      html += `</tbody></table></div></div>`;
    }

    if (d.milestones.length) {
      html += `<div class="detail-section"><h4>달성 마일스톤 (${d.milestones.length})</h4><div class="table-scroll bordered"><table class="data-table"><thead><tr><th>날짜</th><th>등급</th><th>마일스톤</th><th>상대 / 상세</th></tr></thead><tbody>` +
        d.milestones.map((m) => {
          const detail = [m.opponent_name, m.play_context].filter(Boolean).join(" · ");
          return `<tr><td class="mono muted">${esc(m.achieved_date)}</td><td>${tierBadge(m.tier)}</td><td><b>${esc(m.label)}</b></td><td class="muted" title="${esc(detail)}">${esc(detail)}</td></tr>`;
        }).join("") +
        `</tbody></table></div></div>`;
    }

    if (d.feats.length) {
      html += `<div class="detail-section"><h4>경기 진기록 (${d.feats.length})</h4><div class="table-scroll bordered"><table class="data-table"><thead><tr><th>날짜</th><th>등급</th><th>유형</th><th>요약</th></tr></thead><tbody>` +
        d.feats.map((f) => `<tr><td class="mono muted">${esc(f.game_date)}</td><td>${tierBadge(f.tier)}</td><td><span class="tag tag-green">${esc(f.feat_label)}</span></td><td title="${esc(f.summary)}">${esc(f.summary)}</td></tr>`).join("") +
        `</tbody></table></div></div>`;
    }

    if (d.events.length) {
      html += `<div class="detail-section"><h4>커리어 이벤트 (${d.events.length})</h4><div class="table-scroll bordered"><table class="data-table"><thead><tr><th>날짜</th><th>분류</th><th>내용</th></tr></thead><tbody>` +
        d.events.map((e) => `<tr style="cursor:pointer;" onclick="jumpToEvent(${e.message_id})"><td class="mono muted">${esc(e.event_date || "")}</td><td><span class="tag ${EVENT_TAGS[e.event_type] || "tag-neutral"}">${esc(EVENT_LABELS[e.event_type] || e.event_type)}</span></td><td title="${esc(e.title)}">${esc(e.title)}</td></tr>`).join("") +
        `</tbody></table></div></div>`;
    }

    panel.innerHTML = html;
  } catch (err) {
    panel.innerHTML = `<div class="empty-state">${esc(err.message)}</div>`;
  }
}

/* ---------- 4. League Chronicle ---------- */
async function loadEvents() {
  const q = document.getElementById("eventSearch").value.trim();
  const data = await api("/api/events" + activeScopeParams({ event_type: state.eventType, q, limit: 250 }));
  state.eventsCache = data.events || [];

  const chipsEl = document.getElementById("eventChips");
  const total = data.type_counts.reduce((a, b) => a + b.cnt, 0);
  chipsEl.innerHTML = `<button class="chip ${state.eventType === "" ? "active" : ""}" onclick="setEventType('')">전체 (${total})</button>` +
    data.type_counts.map((tc) => `
      <button class="chip ${state.eventType === tc.event_type ? "active" : ""}" onclick="setEventType('${tc.event_type}')">
        ${esc(EVENT_LABELS[tc.event_type] || tc.event_type)} (${tc.cnt})
      </button>`).join("");

  document.getElementById("eventsRowCount").textContent = `${state.eventsCache.length} rows`;

  document.getElementById("eventsBody").innerHTML = state.eventsCache.length
    ? state.eventsCache.map((e) => `
      <tr class="${state.selectedEventId === e.message_id ? "selected-row" : ""}" style="cursor:pointer;" onclick="openEvent(${e.message_id})">
        <td class="num muted">${e.message_id}</td>
        <td><span class="tag ${EVENT_TAGS[e.event_type] || "tag-neutral"}">${esc(EVENT_LABELS[e.event_type] || e.event_type)}</span></td>
        <td class="mono muted">${esc(e.league_abbr || "-")}</td>
        <td class="wrap">${esc(e.title)}</td>
      </tr>`).join("")
    : `<tr><td colspan="4" class="empty-state">조건에 맞는 리그 소식이 없습니다.</td></tr>`;

  if (state.selectedEventId) openEvent(state.selectedEventId, false);
  else if (state.eventsCache.length) openEvent(state.eventsCache[0].message_id, false);
}

async function openEvent(msgId, rerenderSelection = true) {
  state.selectedEventId = msgId;
  let ev = state.eventsCache.find((x) => x.message_id === msgId);
  if (rerenderSelection) {
    document.querySelectorAll("#eventsBody tr").forEach((tr) => {
      const firstCell = tr.querySelector("td");
      tr.classList.toggle("selected-row", firstCell && Number(firstCell.textContent) === msgId);
    });
  }
  const panel = document.getElementById("eventDetailPanel");
  const meta = document.getElementById("eventDetailMeta");
  if (!ev && msgId) {
    try {
      const res = await api(`/api/events/${msgId}`);
      ev = res.event;
    } catch (_) {
      ev = null;
    }
  }
  if (!ev) {
    meta.textContent = "선택 대기";
    panel.innerHTML = `<div class="empty-state">좌측 로그에서 항목을 선택하세요.</div>`;
    return;
  }
  meta.textContent = `MSG #${ev.message_id}${ev.event_date ? ` · ${ev.event_date}` : ""}`;
  panel.innerHTML = `
    <div style="display:flex;align-items:center;gap:6px;">
      <span class="tag ${EVENT_TAGS[ev.event_type] || "tag-neutral"}">${esc(EVENT_LABELS[ev.event_type] || ev.event_type)}</span>
      <span class="mono muted">${esc(ev.league_abbr || "")}</span>
      ${ev.event_date ? `<span class="mono muted">· ${esc(ev.event_date)}</span>` : ""}
      ${ev.team_name ? `<span class="muted">· ${esc(ev.team_name)}</span>` : ""}
    </div>
    <div class="event-detail-title">${esc(ev.title)}</div>
    <div class="event-detail-body">${esc(ev.body)}</div>
  `;
}

async function jumpToEvent(msgId) {
  state.selectedEventId = msgId;
  switchTab("events", true);
}

function setEventType(et) {
  state.eventType = et;
  state.selectedEventId = null;
  loadEvents();
}

/* ---------- 5. Settings (Rules, Localization, Saves/Teams/Leagues, Guide) ---------- */
async function loadSettings() {
  await Promise.all([loadRulesTable(), loadLocalizationTable(), loadTeamsAndLeagues(), loadSavesDirSettings(), loadSetupGuide("settingsGuideBody")]);
}

async function loadSavesDirSettings() {
  const inp = document.getElementById("savesDirInput");
  const st = document.getElementById("savesDirStatus");
  if (!inp) return;
  try {
    const data = await api("/api/settings/saves-dir");
    inp.value = data.path || "";
    const cnt = (data.discovered || []).length;
    st.textContent = `${data.is_default ? "기본 위치" : "사용자 지정"} · 감지된 세이브 ${cnt}개`;
  } catch (e) {
    if (st) st.textContent = "경로 확인 실패";
  }
}

function toggleRuleGroup(gkey) {
  if (state.expandedRuleGroups.has(gkey)) state.expandedRuleGroups.delete(gkey);
  else state.expandedRuleGroups.add(gkey);
  renderGroupedRules();
}

function expandAllRuleGroups(open) {
  state.expandedRuleGroups.clear();
  if (open) {
    for (const r of state.rulesCache) {
      const isDebut = (r.scope === "career" || r.scope === "ps_career") && (r.threshold === 1 || r.stat_key === "first_start_w" || r.stat_key === "first_relief_w");
      state.expandedRuleGroups.add(isDebut ? `${r.scope}|${r.stat_type}|__debut__` : `${r.scope}|${r.stat_type}|${r.stat_key}`);
    }
  }
  renderGroupedRules();
}

async function toggleGroupVisibility(ruleIds, visible) {
  await api("/api/milestones/rules/bulk-visibility", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rule_ids: ruleIds, visible }),
  });
  for (const r of state.rulesCache) {
    if (ruleIds.includes(r.id)) r.visible = visible ? 1 : 0;
  }
  renderGroupedRules();
  showToast(visible ? "해당 항목을 화면에 표시합니다." : "해당 항목을 화면에서 숨겼습니다. (DB 기록은 유지)");
}

function renderGroupedRules() {
  const wrap = document.getElementById("msRulesGrouped");
  if (!wrap) return;
  const q = (document.getElementById("ruleSearch")?.value || "").trim().toLowerCase();
  const filtered = state.rulesCache.filter((r) => {
    if (state.ruleScope) {
      if (state.ruleScope === "postseason") {
        if (!["ps_game", "ps_career", "ps_season", "ps_streak"].includes(r.scope)) return false;
      } else if (r.scope !== state.ruleScope) {
        return false;
      }
    }
    if (q) {
      const skKo = (STAT_KEY_KO[r.stat_key] || r.stat_key).toLowerCase();
      const hay = `${r.label} ${r.stat_key} ${skKo} ${SCOPE_LABELS[r.scope] || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const visibleCnt = filtered.filter((r) => r.visible !== 0).length;
  document.getElementById("rulesRowCount").textContent = `${filtered.length} rules (표시 ${visibleCnt})`;

  // Group by scope | stat_type | stat_key (keeping debut first-records in their own group)
  const groups = new Map();
  for (const r of filtered) {
    const isDebut = (r.scope === "career" || r.scope === "ps_career") && (r.threshold === 1 || r.stat_key === "first_start_w" || r.stat_key === "first_relief_w");
    const gk = isDebut ? `${r.scope}|${r.stat_type}|__debut__` : `${r.scope}|${r.stat_type}|${r.stat_key}`;
    if (!groups.has(gk)) groups.set(gk, []);
    groups.get(gk).push(r);
  }

  if (groups.size === 0) {
    wrap.innerHTML = `<div class="empty-state">조건에 맞는 마일스톤 항목이 없습니다.</div>`;
    return;
  }

  const cardsHtml = [];
  for (const [gk, list] of groups.entries()) {
    const first = list[0];
    const isDebutGroup = gk.endsWith("|__debut__");
    const isOpen = state.expandedRuleGroups.has(gk);
    const visCount = list.filter((x) => x.visible !== 0).length;
    const allVis = visCount === list.length;
    const idsJson = JSON.stringify(list.map((x) => x.id));
    const skKo = isDebutGroup ? "데뷔 첫 기록" : (STAT_KEY_KO[first.stat_key] || first.stat_key.toUpperCase());
    const safeGk = gk.replace(/'/g, "\\'");

    const pills = list.map((x) => {
      const lbl = (x.threshold === 1 && (list.length === 1 || isDebutGroup)) ? x.label.replace(/^(PS )?데뷔 첫 /, "") : x.threshold.toLocaleString();
      return `<span class="rule-pill-mini ${x.visible === 0 ? "is-hidden" : ""}" title="${esc(x.label)} (${x.tier})">${esc(lbl)}</span>`;
    }).join("");

    const rowsHtml = isOpen
      ? `<table class="data-table">
          <thead>
            <tr>
              <th style="width:52px;text-align:center;" title="화면 표시 여부 (숨겨도 DB에는 기록 유지)">표시</th>
              <th style="width:52px;text-align:center;" title="DB 계산 활성화">계산</th>
              <th class="num" style="width:82px;">기준값</th>
              <th>라벨</th>
              <th style="width:110px;">등급</th>
              <th style="width:110px;">카운트다운</th>
              <th style="width:70px;">관리</th>
            </tr>
          </thead>
          <tbody>
            ${list.map((r) => `
              <tr>
                <td style="text-align:center;">
                  <input type="checkbox" ${r.visible !== 0 ? "checked" : ""} onchange="updateRuleField(${r.id}, {visible: this.checked})" />
                </td>
                <td style="text-align:center;">
                  <input type="checkbox" ${r.enabled ? "checked" : ""} onchange="updateRuleField(${r.id}, {enabled: this.checked})" />
                </td>
                <td class="num">
                  <input type="number" class="inline-input" style="width:74px;text-align:right;font-family:var(--mono);font-weight:700;" value="${r.threshold}"
                    onchange="if(this.value !== '' && Number(this.value) > 0) updateRuleField(${r.id}, {threshold: Number(this.value)})" />
                </td>
                <td>
                  <input type="text" class="inline-input" style="width:100%;min-width:120px;" value="${esc(r.label)}"
                    onchange="if(this.value.trim()) updateRuleField(${r.id}, {label: this.value.trim()})" />
                </td>
                <td>
                  <select class="ctrl-select" style="height:22px;font-size:11px;" onchange="updateRuleField(${r.id}, {tier: this.value})">
                    <option value="common" ${r.tier === "common" ? "selected" : ""}>Common</option>
                    <option value="rare" ${r.tier === "rare" ? "selected" : ""}>Rare</option>
                    <option value="epic" ${r.tier === "epic" ? "selected" : ""}>Epic</option>
                    <option value="legendary" ${r.tier === "legendary" ? "selected" : ""}>Legendary</option>
                  </select>
                </td>
                <td>
                  ${(r.scope === "career" || r.scope === "season")
                    ? `<input type="number" class="inline-input" style="width:76px;text-align:right;font-family:var(--mono);" value="${r.countdown_start ?? ""}" placeholder="자동"
                         onchange="updateRuleField(${r.id}, this.value === '' ? {clear_countdown_start: true} : {countdown_start: Number(this.value)})" />`
                    : `<span class="muted">-</span>`
                  }
                </td>
                <td><button class="btn btn-danger" onclick="deleteRule(${r.id})">삭제</button></td>
              </tr>
            `).join("")}
          </tbody>
        </table>`
      : "";

    cardsHtml.push(`
      <div class="rule-group-card">
        <div class="rule-group-head" onclick="toggleRuleGroup('${safeGk}')">
          <div class="rule-group-left">
            <input type="checkbox" ${allVis ? "checked" : ""} onclick="event.stopPropagation(); toggleGroupVisibility(${idsJson}, this.checked)" title="이 항목 전체 화면 표시/숨김" />
            <span class="tag tag-neutral">${esc(SCOPE_LABELS[first.scope] || first.scope)}</span>
            <span class="muted" style="font-size:11px;">${esc(SUBJECT_LABELS[first.stat_type] || first.stat_type)}</span>
            <span class="rule-group-title">${esc(skKo)}</span>
            <div class="rule-group-pills">${pills}</div>
          </div>
          <div class="rule-group-right">
            <span class="mono muted" style="font-size:11px;">표시 ${visCount}/${list.length}</span>
            <span class="muted" style="font-size:11px;">${isOpen ? "▲ 접기" : "▼ 편집"}</span>
          </div>
        </div>
        <div class="rule-group-body ${isOpen ? "" : "collapsed"}">${rowsHtml}</div>
      </div>
    `);
  }
  wrap.innerHTML = cardsHtml.join("");
}

async function loadRulesTable() {
  const data = await api("/api/milestones/rules");
  state.rulesCache = data.rules || [];
  renderGroupedRules();
}

async function updateRuleField(ruleId, payload) {
  const isVisOnly = Object.keys(payload).length === 1 && "visible" in payload;
  await api(`/api/milestones/rules/${ruleId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (isVisOnly) {
    const r = state.rulesCache.find((x) => x.id === ruleId);
    if (r) r.visible = payload.visible ? 1 : 0;
    renderGroupedRules();
    showToast(payload.visible ? "화면에 표시합니다." : "화면에서 숨겼습니다. (DB 기록 유지)");
  } else {
    showToast("규칙을 저장하고 기록을 재계산했습니다.");
    await refreshStatus();
    loadRulesTable();
  }
}

async function deleteRule(id) {
  await api(`/api/milestones/rules/${id}`, { method: "DELETE" });
  showToast("규칙을 삭제했습니다.");
  await refreshStatus();
  loadRulesTable();
}

async function resetDefaultRules() {
  if (!confirm("모든 마일스톤 기준을 기본 프리셋으로 복원하고 기록을 재계산할까요?")) return;
  await api("/api/milestones/rules/reset-defaults", { method: "POST" });
  showToast("기본 마일스톤 기준을 복원하고 재계산했습니다.");
  await refreshStatus();
  loadRulesTable();
}

async function loadLocalizationTable() {
  const q = document.getElementById("locSearch").value.trim();
  const activeOnly = document.getElementById("locActiveOnlyCheck").checked;
  const data = await api("/api/localization" + qParams({
    entity_type: state.locType,
    source: state.locSource,
    active_only: activeOnly ? "true" : "",
    q,
    page: state.locPage,
    page_size: 100,
  }));

  const items = data.items || [];
  const cnts = data.counts || {};
  const srcCnts = data.source_counts || {};
  const activeUnloc = data.active_unlocalized_count ?? 0;
  const totalMatched = data.total_matched ?? items.length;
  state.locPage = data.page || 1;
  state.locTotalPages = data.total_pages || 1;

  document.getElementById("locRowCount").textContent = `검색 ${totalMatched.toLocaleString()}건 · 전체 팀 ${(cnts.team || 0).toLocaleString()} · 선수 ${(cnts.player || 0).toLocaleString()}`;

  const chipAll = document.getElementById("locChipAllCnt");
  if (chipAll) chipAll.textContent = srcCnts.all ? `(${srcCnts.all.toLocaleString()})` : "";
  const chipMapped = document.getElementById("locChipMappedCnt");
  if (chipMapped) chipMapped.textContent = srcCnts.mapped ? `(${srcCnts.mapped.toLocaleString()})` : "";
  const chipManual = document.getElementById("locChipManualCnt");
  if (chipManual) chipManual.textContent = srcCnts.manual > 0 ? `(${srcCnts.manual.toLocaleString()})` : "";
  const chipCnt = document.getElementById("locChipAutoCnt");
  if (chipCnt) {
    const showCnt = activeOnly ? activeUnloc : (srcCnts.auto || 0);
    chipCnt.textContent = showCnt > 0 ? `(${showCnt.toLocaleString()})` : "";
  }
  const subBadge = document.getElementById("locUnlocSubBadge");
  if (subBadge) {
    subBadge.textContent = activeUnloc.toLocaleString();
    subBadge.classList.toggle("hidden", activeUnloc <= 0);
  }
  const navUnloc = document.getElementById("navCntUnloc");
  if (navUnloc) {
    navUnloc.textContent = activeUnloc.toLocaleString();
    navUnloc.style.display = activeUnloc > 0 ? "inline-flex" : "none";
  }

  const pagerInfo = document.getElementById("locPagerInfo");
  const pageInd = document.getElementById("locPageIndicator");
  const btnPrev = document.getElementById("btnLocPrev");
  const btnNext = document.getElementById("btnLocNext");
  if (pagerInfo) {
    const startIdx = totalMatched === 0 ? 0 : (state.locPage - 1) * (data.page_size || 100) + 1;
    const endIdx = Math.min(totalMatched, startIdx + items.length - 1);
    pagerInfo.textContent = totalMatched > 0
      ? `총 ${totalMatched.toLocaleString()}건 중 ${startIdx.toLocaleString()}–${endIdx.toLocaleString()} 표시`
      : "표시할 항목이 없습니다.";
  }
  if (pageInd) pageInd.textContent = `${state.locPage} / ${state.locTotalPages}`;
  if (btnPrev) btnPrev.disabled = state.locPage <= 1;
  if (btnNext) btnNext.disabled = state.locPage >= state.locTotalPages;

  const originLabel = { kr: "한국어", jp: "일본어", western: "영문", team: "팀명", manual: "수동", game: "게임 표기", game_kr: "게임 한글", ootp_ref: "OOTP 사전", unregistered: "미등록" };
  document.getElementById("locTableBody").innerHTML = items.length
    ? items.map((it, idx) => {
      const ctxParts = [];
      if (it.league_abbr) ctxParts.push(it.league_abbr);
      if (it.team_name) ctxParts.push(it.team_name);
      if (it.position) ctxParts.push(it.position);
      const ctxText = ctxParts.length
        ? `${ctxParts.join(" · ")}${it.player_id ? ` (#${it.player_id})` : ""}`
        : (it.in_active_save ? "현재 세이브" : (it.in_curated_only ? "공식 사전 (미출전)" : "타 세이브/과거"));
      const statusBadge = it.is_manual
        ? '<span class="tag tag-accent">수동 확정</span>'
        : (it.source === "curated"
          ? '<span class="tag tag-green">사전 등록</span>'
          : (it.source === "game"
            ? '<span class="tag tag-green">게임 표기</span>'
            : (it.source === "ootp_ref"
              ? '<span class="tag tag-green">OOTP 사전</span>'
              : '<span class="tag tag-gold">미등록</span>')));
      const safeType = esc(it.entity_type);
      const safeEn = esc(it.english_name).replace(/'/g, "\\'");
      return `
      <tr>
        <td><span class="tag ${it.entity_type === "team" ? "tag-accent" : "tag-neutral"}">${it.entity_type === "team" ? "팀" : "선수"}</span></td>
        <td class="mono">${esc(it.english_name)}</td>
        <td class="muted" style="font-size:11.5px;">${esc(ctxText)}</td>
        <td class="muted">${esc(originLabel[it.origin] || it.origin)}</td>
        <td>
          <input id="locInput_${idx}" class="inline-input" style="width:230px;" value="${esc(it.korean_name || "")}"
            placeholder="미등록 (영문 원명 유지)"
            onkeydown="if(event.key==='Enter'){event.preventDefault();saveLocRow(${idx}, '${safeType}', '${safeEn}');}" />
        </td>
        <td>${statusBadge}</td>
        <td>
          <button class="btn btn-xs btn-secondary" onclick="saveLocRow(${idx}, '${safeType}', '${safeEn}')">저장</button>
        </td>
      </tr>`;
    }).join("")
    : `<tr><td colspan="7" class="empty-state">조건에 맞는 매칭 항목이 없습니다.</td></tr>`;
}

async function saveLocRow(idx, entityType, englishName) {
  const inp = document.getElementById(`locInput_${idx}`);
  const koreanName = inp ? inp.value.trim() : "";
  if (!koreanName) return;
  const saveCuratedEl = document.getElementById("locSaveToCuratedCheck");
  const saveToCurated = saveCuratedEl ? saveCuratedEl.checked : true;
  await api("/api/localization", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      entity_type: entityType,
      english_name: englishName,
      korean_name: koreanName,
      save_to_curated: saveToCurated,
    }),
  });
  showToast(`표기 확정: ${englishName} → ${koreanName}${saveToCurated ? " (공식 사전 반영)" : ""}`);
  await loadTeamOptions();
  loadLocalizationTable();
}

async function loadTeamsAndLeagues() {
  const st = state.status;
  if (!st) return;

  document.getElementById("leaguesManageBody").innerHTML = st.leagues.map((l) => `
    <tr>
      <td class="num muted">${l.league_id}</td>
      <td><b>${esc(l.name)}</b></td>
      <td class="mono">${esc(l.abbr || "-")}</td>
      <td class="num">${l.team_count}</td>
      <td class="num">${l.game_count.toLocaleString()}</td>
      <td>
        <button class="btn btn-xs ${l.tracked ? "btn-primary" : "btn-secondary"}"
          onclick="toggleLeague(${l.league_id}, ${!l.tracked})">
          ${l.tracked ? "추적 중" : "제외"}
        </button>
      </td>
    </tr>
  `).join("");

  const td = await api("/api/teams" + qParams({ league_id: state.leagueId }));
  document.getElementById("teamsRowCount").textContent = `${td.teams.length} rows`;
  document.getElementById("teamsBody").innerHTML = td.teams.map((t) => {
    const isMine = String(t.team_id) === String(state.focusTeamId);
    return `
      <tr class="${isMine ? "selected-row" : ""}">
        <td class="num muted">${t.team_id}</td>
        <td><span class="tag tag-neutral">${esc(t.league_abbr || t.league_name || "")}</span></td>
        <td>
          <b>${esc(t.name)}</b>
          ${state.useKorean && t.english_name && t.english_name !== t.name ? `<span class="sub-en">${esc(t.english_name)}</span>` : ""}
        </td>
        <td>${t.is_expansion ? '<span class="tag tag-accent">신생</span>' : '<span class="muted">기존</span>'}</td>
        <td class="num">${t.games_played}</td>
        <td class="num">${t.feats_count}</td>
        <td>
          <button class="btn btn-xs ${isMine ? "btn-primary" : "btn-secondary"}"
            onclick="setFocusTeam(${isMine ? "null" : t.team_id})">
            ${isMine ? "내 팀" : "선택"}
          </button>
        </td>
      </tr>
    `;
  }).join("");
}

async function toggleLeague(leagueId, tracked) {
  await api(`/api/leagues/${leagueId}/toggle`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tracked }),
  });
  showToast(tracked ? "리그 추적을 켰습니다. 동기화를 실행하세요." : "리그 추적을 껐습니다.");
  await refreshStatus();
  loadTeamsAndLeagues();
}

/* ---------- Navigation & Browser History ---------- */
const _navHistory = {
  idx: 0,
  maxIdx: 0,
  restoring: false,
};

function _currentNavSnapshot() {
  return {
    tab: state.activeTab || "dashboard",
    almanacCategory: state.almanacCategory || "major_awards",
    selectedPlayerId: state.activeTab === "players" ? (state.selectedPlayerId || null) : null,
  };
}

function _sameNavSnapshot(a, b) {
  if (!a || !b) return false;
  return (
    a.tab === b.tab &&
    (a.tab !== "almanac" || a.almanacCategory === b.almanacCategory) &&
    (a.tab !== "players" || (a.selectedPlayerId || null) === (b.selectedPlayerId || null))
  );
}

function _updateNavButtons() {
  const btnBack = document.getElementById("btnNavBack");
  const btnFwd = document.getElementById("btnNavForward");
  if (btnBack) btnBack.disabled = _navHistory.idx <= 0;
  if (btnFwd) btnFwd.disabled = _navHistory.idx >= _navHistory.maxIdx;
}

function pushNavState() {
  if (_navHistory.restoring) return;
  const snap = _currentNavSnapshot();
  const cur = window.history.state;
  if (cur && cur.__nav && _sameNavSnapshot(cur.__nav, snap)) {
    _updateNavButtons();
    return;
  }
  _navHistory.idx += 1;
  _navHistory.maxIdx = _navHistory.idx;
  try {
    window.history.pushState({ __nav: snap, __idx: _navHistory.idx }, "", window.location.pathname + window.location.search);
  } catch (e) {}
  _updateNavButtons();
}

function initNavHistory() {
  const snap = _currentNavSnapshot();
  _navHistory.idx = 0;
  _navHistory.maxIdx = 0;
  try {
    window.history.replaceState({ __nav: snap, __idx: 0 }, "", window.location.pathname + window.location.search);
  } catch (e) {}
  _updateNavButtons();
}

async function _applyNavSnapshot(snap) {
  if (!snap || !snap.tab) return;
  // Close any open modal when navigating via history
  document.querySelectorAll(".modal-backdrop:not(.hidden)").forEach((el) => el.classList.add("hidden"));

  _navHistory.restoring = true;
  try {
    if (snap.tab === "almanac") {
      state.almanacCategory = snap.almanacCategory || "major_awards";
      document.querySelectorAll("#almanacCategoryChips .chip").forEach((c) => {
        c.classList.toggle("active", c.dataset.cat === state.almanacCategory);
      });
      const needReload = state.activeTab !== "almanac" || !state.almanacData;
      switchTab("almanac", needReload, { pushHistory: false });
      if (!needReload) {
        renderAlmanacCategory(state.almanacCategory);
      }
    } else if (snap.tab === "players") {
      if (snap.selectedPlayerId) {
        await openPlayer(snap.selectedPlayerId, { pushHistory: false });
      } else {
        state.selectedPlayerId = null;
        switchTab("players", true, { pushHistory: false });
        const panel = document.getElementById("playerDetailPanel");
        const meta = document.getElementById("playerDetailMeta");
        if (meta) meta.textContent = "선수를 선택하세요";
        if (panel) panel.innerHTML = `<div class="empty-state">왼쪽 목록에서 선수를 클릭하면 통산·시즌 스탯과 마일스톤을 확인할 수 있습니다.</div>`;
      }
    } else {
      switchTab(snap.tab, true, { pushHistory: false });
    }
  } finally {
    _navHistory.restoring = false;
    _updateNavButtons();
  }
}

window.addEventListener("popstate", (e) => {
  const st = e.state;
  if (!st || !st.__nav) return;
  if (typeof st.__idx === "number") {
    _navHistory.idx = st.__idx;
    if (_navHistory.idx > _navHistory.maxIdx) _navHistory.maxIdx = _navHistory.idx;
  }
  _applyNavSnapshot(st.__nav);
});

const _btnNavBack = document.getElementById("btnNavBack");
if (_btnNavBack) _btnNavBack.addEventListener("click", () => window.history.back());
const _btnNavFwd = document.getElementById("btnNavForward");
if (_btnNavFwd) _btnNavFwd.addEventListener("click", () => window.history.forward());

function switchTab(tab, reload = true, opts = {}) {
  const pushHist = opts.pushHistory !== false;
  state.activeTab = tab;
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tab}`));
  if (pushHist) pushNavState();
  if (reload) loadCurrentTab();
}

/* ---------- 3.5 Season Almanac (Category-based Multi-Season Archive) ---------- */
async function loadAlmanac() {
  const data = await api("/api/almanac" + qParams({ league_id: state.leagueId }));
  state.almanacData = data;
  if (!state.almanacCategory) state.almanacCategory = "major_awards";
  renderAlmanacCategory(state.almanacCategory);
}

function selectAlmanacCategory(cat, opts = {}) {
  const pushHist = opts.pushHistory !== false;
  state.almanacCategory = cat;
  document.querySelectorAll("#almanacCategoryChips .chip").forEach((c) => {
    c.classList.toggle("active", c.dataset.cat === cat);
  });
  if (pushHist) pushNavState();
  renderAlmanacCategory(cat);
}

function renderAlmanacCategory(cat) {
  const data = state.almanacData;
  const metaEl = document.getElementById("almanacMeta");
  const bodyEl = document.getElementById("almanacBody");
  if (!data || !(data.seasons || []).length) {
    if (metaEl) metaEl.textContent = "시즌 없음";
    if (bodyEl) bodyEl.innerHTML = `<div class="empty-state">기록된 시즌 데이터가 없습니다.</div>`;
    return;
  }

  const seasons = [...data.seasons].sort((a, b) => Number(b) - Number(a));
  const cats = data.categories || {};
  const leagueAbbr = (data.league_abbr || "").toUpperCase();
  const isKbo = leagueAbbr.includes("KBO");
  const isMlb = leagueAbbr.includes("MLB") || (!isKbo && !leagueAbbr);
  const subleagues = isKbo ? ["KBO"] : (isMlb ? ["AL", "NL"] : ["AL", "NL", "KBO"]);
  if (metaEl) metaEl.textContent = `${data.league_abbr ? data.league_abbr + " · " : ""}${seasons[seasons.length - 1]}~${seasons[0]} 시즌 (${seasons.length}개 시즌)`;

  // Compact name-only clickable link with hover tooltip for full details
  const nameLink = (pid, name, tip = "") => {
    if (!name) return `<span class="muted">-</span>`;
    const tAttr = tip ? ` title="${esc(tip)}"` : "";
    return pid
      ? `<span class="player-link"${tAttr} onclick="openPlayer(${pid})">${esc(name)}</span>`
      : `<span${tAttr}>${esc(name)}</span>`;
  };

  const renderCellList = (items) => {
    if (!items || !items.length) return `<span class="muted">-</span>`;
    if (items.length === 1) {
      const it = items[0];
      return nameLink(it.player_id, it.player_name, `${it.team_name || ""}${it.context ? " · " + it.context : ""}`.trim());
    }
    return `<div class="almanac-cell-stack">${items.map((it) =>
      nameLink(it.player_id, it.player_name, `${it.team_name || ""}${it.context ? " · " + it.context : ""}`.trim())
    ).join("")}</div>`;
  };

  // Transposed matrix builder: rows = [{ key, label }], cols = seasons (newest first), getter(yr, rowKey) -> items[]
  const buildMatrixSection = (title, rows, getter, cornerLabel = "구분") => {
    const thead = `<tr><th class="label-col">${esc(cornerLabel)}</th>${seasons.map((yr) => `<th class="yr-head">${yr}</th>`).join("")}</tr>`;
    const tbody = rows.map((r) => `
      <tr>
        <td class="label-col">${esc(r.label)}</td>
        ${seasons.map((yr) => `<td>${renderCellList(getter(yr, r.key))}</td>`).join("")}
      </tr>
    `).join("");
    return `
      <div class="almanac-year-section">
        <div class="almanac-year-head"><span>${esc(title)}</span><span class="muted" style="font-weight:500;">최신 시즌 우선 · 선수 이름 클릭 시 상세 이동</span></div>
        <div class="almanac-matrix-wrap">
          <table class="almanac-matrix">
            <thead>${thead}</thead>
            <tbody>${tbody}</tbody>
          </table>
        </div>
      </div>`;
  };

  const awardNames = data.award_names || {};

  /* 1. 주요 개인상 (MVP · 사이영상/최고투수상 · 신인왕 · 최고구원투수상) */
  if (cat === "major_awards") {
    const byYr = cats.major_awards || {};
    const html = subleagues.map((sub) => {
      const subNames = awardNames[sub] || {};
      const cols = sub === "KBO"
        ? [
            { key: "MVP", label: subNames.mvp || "MVP" },
            { key: "최고 투수", label: subNames.pitcher || "최고 투수상" },
            { key: "신인왕", label: subNames.rookie || "신인왕" },
            { key: "최고 구원", label: subNames.reliever || "최고 구원투수상" },
          ]
        : [
            { key: "MVP", label: subNames.mvp || "MVP" },
            { key: "사이영", label: subNames.pitcher || "사이영상" },
            { key: "신인왕", label: subNames.rookie || "신인왕" },
            { key: "최고 구원", label: subNames.reliever || "최고 구원투수상" },
          ];
      return buildMatrixSection(`${sub} 주요 개인상`, cols, (yr, key) => {
        const list = byYr[String(yr)] || [];
        return list.filter((a) => (a.label || "").startsWith(sub + " ") && (a.label || "").includes(key));
      }, "수상 부문");
    }).join("");
    const hofTitle = isKbo ? "KBO 명예의 전당" : (isMlb ? "MLB 명예의 전당" : "명예의 전당");
    const hofBlock = buildMatrixSection(
      `${hofTitle} 헌액`,
      [{ key: "명예의 전당", label: "헌액 선수" }],
      (yr, key) => (byYr[String(yr)] || []).filter((a) => (a.label || "").includes(key)),
      "구분"
    );
    bodyEl.innerHTML = html + hofBlock;
    return;
  }

  /* 2. 포지션별 수상 (플래티넘 스틱 / 그레이트 글러브·골든 글러브 등 자동 감지) */
  if (cat === "pos_awards") {
    const byYr = cats.pos_awards || {};
    const stickPositions = ["C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH"].map((p) => ({ key: p, label: p }));
    const glovePositions = ["P", "C", "1B", "2B", "3B", "SS", "LF", "CF", "RF"].map((p) => ({ key: p, label: p }));
    const blocks = [];
    for (const sub of subleagues) {
      const subNames = awardNames[sub] || {};
      const offTitle = subNames.pos_offense || "플래티넘 스틱";
      const defTitle = subNames.pos_defense || "그레이트 글러브";
      blocks.push(buildMatrixSection(`${sub} ${offTitle} (포지션별 타격상)`, stickPositions, (yr, pos) => {
        const list = byYr[String(yr)] || [];
        return list.filter((a) => (a.label || "").startsWith(sub + " 플래티넘 스틱") && (a.label || "").includes(`(${pos})`));
      }, "포지션"));
      blocks.push(buildMatrixSection(`${sub} ${defTitle} (포지션별 수비상)`, glovePositions, (yr, pos) => {
        const list = byYr[String(yr)] || [];
        return list.filter((a) => (a.label || "").startsWith(sub + " 그레이트 글러브") && (a.label || "").includes(`(${pos})`));
      }, "포지션"));
    }
    bodyEl.innerHTML = blocks.join("");
    return;
  }

  /* 3. 타격 타이틀 */
  if (cat === "titles_batting") {
    const byYr = cats.titles_batting || {};
    const cols = [
      { key: "title_avg", label: "타격왕" },
      { key: "title_hr", label: "홈런왕" },
      { key: "title_rbi", label: "타점왕" },
      { key: "title_h", label: "안타왕" },
      { key: "title_r", label: "득점왕" },
      { key: "title_sb", label: "도루왕" },
      { key: "title_obp", label: "출루왕" },
      { key: "title_ops", label: "OPS 1위" },
      { key: "title_wrc_plus", label: "wRC+ 1위" },
    ];
    bodyEl.innerHTML = subleagues.map((sub) =>
      buildMatrixSection(`${sub} 타격 타이틀`, cols, (yr, key) => {
        const list = byYr[String(yr)] || [];
        return list.filter((t) => (t.subleague || "") === sub && (t.stat_key || "") === key);
      }, "타이틀")
    ).join("");
    return;
  }

  /* 4. 투구 타이틀 */
  if (cat === "titles_pitching") {
    const byYr = cats.titles_pitching || {};
    const cols = [
      { key: "title_w", label: "다승왕" },
      { key: "title_era", label: "ERA 1위" },
      { key: "title_k", label: "탈삼진왕" },
      { key: "title_sv", label: "세이브왕" },
      { key: "title_hld", label: "홀드왕" },
      { key: "title_wpct", label: "승률왕" },
      { key: "title_ip", label: "최다이닝" },
      { key: "title_fip", label: "FIP 1위" },
      { key: "title_era_minus", label: "ERA- 1위" },
      { key: "title_fip_minus", label: "FIP- 1위" },
    ];
    bodyEl.innerHTML = subleagues.map((sub) =>
      buildMatrixSection(`${sub} 투구 타이틀`, cols, (yr, key) => {
        const list = byYr[String(yr)] || [];
        return list.filter((t) => (t.subleague || "") === sub && (t.stat_key || "") === key);
      }, "타이틀")
    ).join("");
    return;
  }

  /* 5. 올스타 (경기 결과 요약 + 포지션별 선발 매트릭스) */
  if (cat === "all_star") {
    const byYr = cats.all_star || {};
    const yrHeaders = seasons.map((yr) => `<th class="yr-head">${yr}</th>`).join("");
    const asGameAt = (yr) => ((byYr[String(yr)] || {}).games || [])[0] || null;
    const gameSummaryHtml = `
      <div class="almanac-year-section">
        <div class="almanac-year-head"><span>연도별 올스타전 결과 · MVP</span><span class="muted" style="font-weight:500;">최신 시즌 우선</span></div>
        <div class="almanac-matrix-wrap">
          <table class="almanac-matrix">
            <thead><tr><th class="label-col">구분</th>${yrHeaders}</tr></thead>
            <tbody>
              <tr>
                <td class="label-col">승리 리그</td>
                ${seasons.map((yr) => { const g = asGameAt(yr); return g ? `<td><b>${esc(g.winner)}</b></td>` : `<td class="muted">-</td>`; }).join("")}
              </tr>
              <tr>
                <td class="label-col">스코어</td>
                ${seasons.map((yr) => { const g = asGameAt(yr); return g ? `<td class="mono">${esc(g.score || "-")}</td>` : `<td class="muted">-</td>`; }).join("")}
              </tr>
              <tr>
                <td class="label-col">올스타전 MVP</td>
                ${seasons.map((yr) => { const g = asGameAt(yr); return g ? `<td>${nameLink(g.mvp_player_id, g.mvp_name, g.mvp_team || "")}</td>` : `<td class="muted">-</td>`; }).join("")}
              </tr>
            </tbody>
          </table>
        </div>
      </div>`;

    const asCols = ["C", "1B", "2B", "3B", "SS", "LF", "CF", "RF", "DH", "SP", "RP"].map((p) => ({ key: p, label: p }));
    const rosterTables = subleagues.map((sub) =>
      buildMatrixSection(`${sub} 올스타 포지션별 선발 명단`, asCols, (yr, pos) => {
        const rosters = (byYr[String(yr)] || {}).rosters || [];
        const match = rosters.find((r) => (r.subleague || "").toUpperCase() === sub);
        if (!match) return [];
        return (match.starters || [])
          .filter((st) => st.pos === pos)
          .map((st) => ({
            player_id: st.player_id,
            player_name: st.player_name,
            team_name: st.team_name,
            context: st.votes ? `${st.votes}표` : "",
          }));
      }, "포지션")
    ).join("");

    bodyEl.innerHTML = gameSummaryHtml + rosterTables;
    return;
  }

  /* 6. 우승 · 포스트시즌 (역대 우승 표 + 트리 형식 대진표) */
  if (cat === "champions") {
    const brackets = cats.brackets || {};
    const renderMatchBox = (ser, isFinal = false) => {
      if (!ser) return `<div class="bk-match"><div class="bk-team"><span class="muted">-</span></div></div>`;
      const w1Win = ser.winner_id === ser.t1;
      const w2Win = ser.winner_id === ser.t2;
      return `
        <div class="bk-match ${isFinal ? "bk-ws" : ""}">
          <div class="bk-team ${w1Win ? "bk-win" : ""}">
            <span>${esc(ser.t1_name)}</span>
            <span class="bk-score">${ser.w1}</span>
          </div>
          <div class="bk-team ${w2Win ? "bk-win" : ""}">
            <span>${esc(ser.t2_name)}</span>
            <span class="bk-score">${ser.w2}</span>
          </div>
        </div>`;
    };

    // Transposed summary table across years (newest season first)
    const yrHeaders = seasons.map((yr) => `<th class="yr-head">${yr}</th>`).join("");
    const sumHtml = `
      <div class="almanac-year-section">
        <div class="almanac-year-head"><span>연도별 우승 기록</span><span class="muted" style="font-weight:500;">최신 시즌 우선</span></div>
        <div class="almanac-matrix-wrap">
          <table class="almanac-matrix">
            <thead><tr><th class="label-col">구분</th>${yrHeaders}</tr></thead>
            <tbody>
              <tr>
                <td class="label-col">${isKbo ? "한국시리즈 우승" : "월드시리즈 우승"}</td>
                ${seasons.map((yr) => { const b = brackets[String(yr)]; return b ? `<td><b>🏆 ${esc(b.champion)}</b></td>` : `<td class="muted">진행 전</td>`; }).join("")}
              </tr>
              <tr>
                <td class="label-col">준우승</td>
                ${seasons.map((yr) => { const b = brackets[String(yr)]; return b ? `<td class="muted">${esc(b.runner_up)}</td>` : `<td class="muted">-</td>`; }).join("")}
              </tr>
              <tr>
                <td class="label-col">시리즈 스코어</td>
                ${seasons.map((yr) => { const b = brackets[String(yr)]; return b ? `<td class="mono">${esc(b.final_score)}</td>` : `<td class="muted">-</td>`; }).join("")}
              </tr>
            </tbody>
          </table>
        </div>
      </div>`;

    const bracketCards = seasons.map((yr) => {
      const b = brackets[String(yr)];
      if (!b) {
        return `
          <div class="almanac-year-section">
            <div class="almanac-year-head"><span>${yr} 포스트시즌 대진표</span><span class="muted" style="font-weight:500;">진행 전</span></div>
            <div class="almanac-year-body muted" style="font-size:11.5px;">아직 포스트시즌 경기 기록이 없습니다.</div>
          </div>`;
      }
      if (b.format === "kbo_ladder") {
        const steps = b.steps || [];
        const ladderHtml = steps.map((st, idx) => `
          <div class="bk-kbo-step">
            <div class="bracket-col-title">${esc(st.round)}</div>
            ${renderMatchBox(st, idx === steps.length - 1)}
          </div>
          ${idx < steps.length - 1 ? `<div class="bk-arrow">→</div>` : ""}
        `).join("");
        return `
          <div class="almanac-year-section">
            <div class="almanac-year-head"><span>${yr} KBO 포스트시즌 대진표</span><span>🏆 ${esc(b.champion)} 우승 (${esc(b.final_score)})</span></div>
            <div class="bracket-kbo">${ladderHtml}</div>
          </div>`;
      }
      // MLB AL / NL symmetric tree
      const al = b.al || {};
      const nl = b.nl || {};
      return `
        <div class="almanac-year-section">
          <div class="almanac-year-head"><span>${yr} MLB 포스트시즌 대진표 (AL / NL)</span><span>🏆 ${esc(b.champion)} 우승 (${esc(b.final_score)})</span></div>
          <div class="bracket-mlb">
            <div class="bracket-col">
              <div class="bracket-col-title">AL 와일드카드</div>
              <div class="bk-slot">${renderMatchBox((al.wc || [])[0])}</div>
              <div class="bk-slot">${renderMatchBox((al.wc || [])[1])}</div>
            </div>
            <div class="bracket-col">
              <div class="bracket-col-title">AL 디비전</div>
              <div class="bk-slot">${renderMatchBox((al.ds || [])[0])}</div>
              <div class="bk-slot">${renderMatchBox((al.ds || [])[1])}</div>
            </div>
            <div class="bracket-col">
              <div class="bracket-col-title">AL 챔피언십</div>
              <div class="bk-slot">${renderMatchBox(al.lcs)}</div>
            </div>
            <div class="bracket-col">
              <div class="bracket-col-title">🏆 월드시리즈</div>
              <div class="bk-slot">
                ${renderMatchBox(b.ws, true)}
                <div class="bk-champ-banner">🏆 ${esc(b.champion)}</div>
              </div>
            </div>
            <div class="bracket-col">
              <div class="bracket-col-title">NL 챔피언십</div>
              <div class="bk-slot">${renderMatchBox(nl.lcs)}</div>
            </div>
            <div class="bracket-col">
              <div class="bracket-col-title">NL 디비전</div>
              <div class="bk-slot">${renderMatchBox((nl.ds || [])[0])}</div>
              <div class="bk-slot">${renderMatchBox((nl.ds || [])[1])}</div>
            </div>
            <div class="bracket-col">
              <div class="bracket-col-title">NL 와일드카드</div>
              <div class="bk-slot">${renderMatchBox((nl.wc || [])[0])}</div>
              <div class="bk-slot">${renderMatchBox((nl.wc || [])[1])}</div>
            </div>
          </div>
        </div>`;
    }).join("");

    bodyEl.innerHTML = sumHtml + bracketCards;
    return;
  }

  /* 7. 진기록 · 호타준족 클럽 */
  const hlByYr = cats.highlights || {};
  bodyEl.innerHTML = seasons.map((yr) => {
    const items = hlByYr[String(yr)] || [];
    const rowsHtml = items.length
      ? `<table class="data-table">
          <thead><tr><th style="width:88px;">날짜</th><th style="width:82px;">등급</th><th style="width:150px;">선수 / 팀</th><th style="width:170px;">기록</th><th>상세</th></tr></thead>
          <tbody>
            ${items.map((h) => `
              <tr class="row-tier-${esc(h.tier || "epic")}">
                <td class="mono muted">${esc(h.date || "-")}</td>
                <td>${tierBadge(h.tier || "epic")}</td>
                <td>${nameLink(h.player_id, h.player_name, h.team_name || "")} <span class="muted" style="font-size:11px;">(${esc(h.team_name || "-")})</span></td>
                <td><b>${esc(h.label)}</b></td>
                <td class="muted" style="font-size:11.5px;">${h.game_id ? `<span class="player-link" onclick="openBoxScore(${h.game_id})">${esc(h.context)}</span>` : esc(h.context)}</td>
              </tr>`).join("")}
          </tbody>
        </table>`
      : `<div class="almanac-year-body muted" style="font-size:11.5px;">해당 시즌 주요 진기록이 없습니다.</div>`;
    return `
      <div class="almanac-year-section">
        <div class="almanac-year-head"><span>${yr} 시즌 진기록 · 호타준족 클럽</span><span class="muted" style="font-weight:500;">${items.length}건</span></div>
        ${rowsHtml}
      </div>`;
  }).join("");
}

async function loadCurrentTab() {
  if (state.activeTab === "dashboard") await loadDashboard();
  else if (state.activeTab === "milestones") await loadMilestones();
  else if (state.activeTab === "players") await loadPlayers();
  else if (state.activeTab === "almanac") await loadAlmanac();
  else if (state.activeTab === "events") await loadEvents();
  else if (state.activeTab === "settings") await loadSettings();
}

document.querySelectorAll(".nav-item").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

// Scoped subtabs (works independently for Milestones and Settings)
document.querySelectorAll(".subtab-group").forEach((grp) => {
  grp.querySelectorAll(".subtab-btn").forEach((b) => {
    b.addEventListener("click", () => {
      const parentSection = grp.closest(".tab-panel");
      grp.querySelectorAll(".subtab-btn").forEach((x) => x.classList.toggle("active", x === b));
      parentSection.querySelectorAll(".subtab-panel").forEach((p) => p.classList.toggle("active", p.id === `subtab-${b.dataset.subtab}`));
      if (grp.dataset.group === "milestones") {
        document.getElementById("msFilterBars").style.display = b.dataset.subtab === "ms-all" ? "flex" : "none";
      }
    });
  });
});

// Almanac category chips
document.querySelectorAll("#almanacCategoryChips .chip").forEach((c) => {
  c.addEventListener("click", () => selectAlmanacCategory(c.dataset.cat));
});

// Unified Milestone filter chips
document.querySelectorAll("#msScopeChips .chip").forEach((c) => {
  c.addEventListener("click", () => {
    state.msScope = c.dataset.scope;
    document.querySelectorAll("#msScopeChips .chip").forEach((x) => x.classList.toggle("active", x === c));
    loadMilestones();
  });
});
document.querySelectorAll("#msSubjectChips .chip").forEach((c) => {
  c.addEventListener("click", () => {
    state.msSubject = c.dataset.subject;
    document.querySelectorAll("#msSubjectChips .chip").forEach((x) => x.classList.toggle("active", x === c));
    loadMilestones();
  });
});
document.querySelectorAll("#msTierChips .chip").forEach((c) => {
  c.addEventListener("click", () => {
    state.msTier = c.dataset.tier;
    document.querySelectorAll("#msTierChips .chip").forEach((x) => x.classList.toggle("active", x === c));
    loadMilestones();
  });
});

// Settings filter chips
document.querySelectorAll("#ruleScopeChips .chip").forEach((c) => {
  c.addEventListener("click", () => {
    state.ruleScope = c.dataset.rscope;
    document.querySelectorAll("#ruleScopeChips .chip").forEach((x) => x.classList.toggle("active", x === c));
    loadRulesTable();
  });
});
document.querySelectorAll("#locSourceChips .chip").forEach((c) => {
  c.addEventListener("click", () => {
    state.locSource = c.dataset.lsource;
    state.locPage = 1;
    document.querySelectorAll("#locSourceChips .chip").forEach((x) => x.classList.toggle("active", x === c));
    loadLocalizationTable();
  });
});
document.querySelectorAll("#locTypeChips .chip").forEach((c) => {
  c.addEventListener("click", () => {
    state.locType = c.dataset.ltype;
    state.locPage = 1;
    document.querySelectorAll("#locTypeChips .chip").forEach((x) => x.classList.toggle("active", x === c));
    loadLocalizationTable();
  });
});
document.getElementById("btnLocPrev").addEventListener("click", () => {
  if (state.locPage > 1) {
    state.locPage -= 1;
    loadLocalizationTable();
  }
});
document.getElementById("btnLocNext").addEventListener("click", () => {
  if (state.locPage < state.locTotalPages) {
    state.locPage += 1;
    loadLocalizationTable();
  }
});

document.getElementById("btnDownloadUnlocCsv").addEventListener("click", () => {
  const activeOnly = document.getElementById("locActiveOnlyCheck").checked;
  const url = "/api/localization/unlocalized.csv" + qParams({
    active_only: activeOnly ? "true" : "false",
    entity_type: state.locType,
  });
  const a = document.createElement("a");
  a.href = url;
  a.download = "unlocalized_names.csv";
  document.body.appendChild(a);
  a.click();
  a.remove();
  showToast("unlocalized_names.csv 다운로드를 시작했습니다. (data/ 폴더에도 자동 저장됨)", 3800);
});

function closeBulkLocModal() {
  document.getElementById("bulkLocModal").classList.add("hidden");
}
document.getElementById("btnOpenBulkLocModal").addEventListener("click", () => {
  document.getElementById("bulkLocJsonInput").value = "";
  document.getElementById("bulkLocFile").value = "";
  syncCustomSelect(document.getElementById("bulkLocType"));
  document.getElementById("bulkLocModal").classList.remove("hidden");
  document.getElementById("bulkLocJsonInput").focus();
});
document.getElementById("bulkLocFile").addEventListener("change", (e) => {
  const f = e.target.files && e.target.files[0];
  if (!f) return;
  const reader = new FileReader();
  reader.onload = () => {
    document.getElementById("bulkLocJsonInput").value = String(reader.result || "");
    showToast(`파일 불러옴: ${f.name}`);
  };
  reader.readAsText(f, "utf-8");
});
document.getElementById("btnCloseBulkLoc").addEventListener("click", closeBulkLocModal);
document.getElementById("btnCancelBulkLoc").addEventListener("click", closeBulkLocModal);
document.getElementById("bulkLocModal").addEventListener("click", (e) => {
  if (e.target.id === "bulkLocModal") closeBulkLocModal();
});
document.getElementById("bulkLocForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const raw = document.getElementById("bulkLocJsonInput").value.trim();
  if (!raw) return;
  const etype = document.getElementById("bulkLocType").value;
  const saveCurated = document.getElementById("bulkLocSaveCurated").checked;
  const payload = { entity_type: etype, save_to_curated: saveCurated };
  if (raw.startsWith("{")) {
    try {
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("JSON 객체 형태여야 합니다.");
      }
      payload.mappings = parsed;
    } catch (err) {
      showToast("JSON 파싱 오류: " + err.message, 4000);
      return;
    }
  } else {
    payload.csv_text = raw;
  }
  const res = await api("/api/localization/bulk", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  closeBulkLocModal();
  showToast(`일괄 등록 완료 — ${res.applied}건 반영 (남은 미등록 ${res.remaining_active}건)`, 4200);
  await loadTeamOptions();
  await loadLocalizationTable();
});

document.getElementById("btnThemeToggle").addEventListener("click", () => {
  const cur = document.documentElement.getAttribute("data-theme") || "light";
  applyTheme(cur === "dark" ? "light" : "dark", true);
});

document.getElementById("useKoreanNamesCheck").addEventListener("change", async (e) => {
  state.useKorean = e.target.checked;
  await api("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ key: "use_korean_names", value: state.useKorean ? "1" : "0" }),
  });
  document.getElementById("metaLang").textContent = state.useKorean ? "한글" : "영문";
  await loadTeamOptions();
  await loadCurrentTab();
  showToast(state.useKorean ? "한글 표기 모드로 전환했습니다." : "영문 원명 모드로 전환했습니다.");
});

document.getElementById("btnRebuildLoc").addEventListener("click", async () => {
  const btn = document.getElementById("btnRebuildLoc");
  btn.disabled = true;
  try {
    const r = await api("/api/localization/rebuild", { method: "POST" });
    showToast(`한글 표기 갱신 — 신규 팀 ${r.added_teams} · 선수 ${r.added_players} · 업데이트 ${r.updated}`);
    await loadTeamOptions();
    await loadLocalizationTable();
  } finally {
    btn.disabled = false;
  }
});

document.getElementById("saveSelect").addEventListener("change", async (e) => {
  if (!e.target.value) return;
  await api("/api/saves/select", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: e.target.value }),
  });
  state.leagueInitialized = false;
  state.focusTeamId = "";
  await refreshStatus();
  await loadCurrentTab();
  showToast("세이브를 전환했습니다.");
});

document.getElementById("leagueFilter").addEventListener("change", async (e) => {
  state.leagueId = e.target.value;
  await refreshStatus();
  await loadCurrentTab();
});

document.getElementById("myTeamSelect").addEventListener("change", async (e) => {
  await setFocusTeam(e.target.value || null);
});

document.getElementById("scopeMyTeamBtn").addEventListener("click", async () => {
  if (!state.focusTeamId) return;
  state.scopeMode = "team";
  updateScopeUI();
  await refreshStatus();
  await loadCurrentTab();
});

document.getElementById("scopeLeagueBtn").addEventListener("click", async () => {
  state.scopeMode = "league";
  updateScopeUI();
  await refreshStatus();
  await loadCurrentTab();
});

document.getElementById("btnSync").addEventListener("click", async () => {
  const btn = document.getElementById("btnSync");
  const lbl = document.getElementById("btnSyncLabel");
  btn.disabled = true;
  lbl.textContent = "동기화 중...";
  try {
    const r = await api("/api/sync", { method: "POST" });
    const unlocMsg = r.new_unlocalized > 0 ? `, 미등록 신규 이름 +${r.new_unlocalized}명` : "";
    showToast(`동기화 완료 — 새 경기 ${r.new_games}건, 진기록 +${r.new_feats}건, 소식 +${r.new_events}건${unlocMsg}`, 4200);
    await refreshStatus();
    await loadCurrentTab();
  } catch (err) {
    showToast("동기화 오류: " + err.message);
  } finally {
    btn.disabled = false;
    lbl.textContent = "동기화";
  }
});

document.getElementById("btnVerifyExport").addEventListener("click", async (ev) => {
  const btn = document.getElementById("btnVerifyExport");
  const bannerBtn = document.getElementById("btnBannerVerifyExport");
  const forceFull = Boolean(ev && ev.shiftKey);
  btn.disabled = true;
  btn.textContent = forceFull ? "전체 재적재 중..." : "확인 · 갱신 중...";
  if (bannerBtn) {
    bannerBtn.disabled = true;
    bannerBtn.textContent = "확인 · 갱신 중...";
  }
  try {
    const url = forceFull ? "/api/verify-exports?force_full=true" : "/api/verify-exports";
    const r = await api(url, { method: "POST" });
    if (r.status === "no_export_files") {
      showToast(r.message, 5000);
    } else {
      const maxMap = r.max_seasons_by_league || {};
      const curLid = state.leagueId ? String(state.leagueId) : "";
      const maxYr = curLid && maxMap[curLid] ? maxMap[curLid] : Math.max(0, ...Object.values(maxMap).map(Number));
      const yrNote = maxYr ? ` (Export 최신: ${maxYr}시즌)` : "";
      await refreshStatus();
      await loadCurrentTab();
      const stillUnv = (state.status?.counts?.unverified_completed_seasons || []).find(
        (u) => !curLid || String(u.league_id) === curLid
      );
      if (stillUnv) {
        showToast(
          `스탯 파일 확인 완료${yrNote} — 아직 ${stillUnv.season}시즌 기록이 파일에 없습니다. OOTP에서 다시 Export 해주세요.`,
          6000
        );
      } else {
        const updSeasons = Array.isArray(r.updated_seasons) ? r.updated_seasons : [];
        const seasonRange = updSeasons.length === 1
          ? `${updSeasons[0]}시즌`
          : (updSeasons.length > 1 ? `${updSeasons[0]}~${updSeasons[updSeasons.length - 1]}시즌` : "");
        const timeTag = typeof r.elapsed_sec === "number" ? ` · ${r.elapsed_sec}초` : "";
        if (r.mode === "incremental") {
          showToast(
            `스탯 파일 증분 갱신 완료${yrNote} — ${seasonRange || "최신 시즌"} 반영${timeTag}`,
            4500
          );
        } else {
          showToast(
            `스탯 파일 전체 갱신 완료${yrNote} — 타자 ${r.baseline_batters}명 · 투수 ${r.baseline_pitchers}명 반영${timeTag}`,
            4500
          );
        }
      }
    }
  } catch (err) {
    showToast("검증 오류: " + err.message, 5000);
  } finally {
    btn.disabled = false;
    btn.textContent = "스탯 파일 갱신";
    const b2 = document.getElementById("btnBannerVerifyExport");
    if (b2) {
      b2.disabled = false;
      b2.textContent = b2.dataset.label || "새 스탯 파일 확인 · 갱신";
    }
  }
});

document.getElementById("ruleSearch")?.addEventListener("input", () => renderGroupedRules());

document.getElementById("ruleGenForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const cdMargin = document.getElementById("genCdMargin").value.trim();
  const payload = {
    scope: document.getElementById("genScope").value,
    stat_type: document.getElementById("genStatType").value,
    stat_key: document.getElementById("genStatKey").value,
    start_val: Number(document.getElementById("genStart").value),
    step_val: Number(document.getElementById("genStep").value),
    max_val: Number(document.getElementById("genMax").value),
    countdown_margin: cdMargin !== "" ? Number(cdMargin) : null,
    label_prefix: document.getElementById("genPrefix").value,
    label_suffix: document.getElementById("genSuffix").value,
  };
  try {
    const res = await api("/api/milestones/rules/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    showToast(`${res.created}개 단계 규칙을 생성하고 기록을 재계산했습니다.`);
    state.expandedRuleGroups.add(`${payload.scope}|${payload.stat_type}|${payload.stat_key}`);
    await refreshStatus();
    await loadRulesTable();
  } catch (err) {
    showToast("규칙 생성 오류: " + err.message);
  }
});

document.getElementById("btnBrowseSavesDir")?.addEventListener("click", async () => {
  try {
    const res = await api("/api/settings/browse-folder", { method: "POST" });
    if (res.path) {
      document.getElementById("savesDirInput").value = res.path;
      showToast("폴더를 선택했습니다. [경로 적용]을 눌러 저장하세요.");
    }
  } catch (err) {
    showToast("폴더 선택 오류: " + err.message);
  }
});

document.getElementById("btnApplySavesDir")?.addEventListener("click", async () => {
  const p = document.getElementById("savesDirInput").value.trim();
  if (!p) return;
  try {
    const res = await api("/api/settings/saves-dir", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: p, reset_default: false }),
    });
    showToast(`세이브 폴더 적용 완료 — .lg 세이브 ${(res.discovered || []).length}개 감지`);
    await loadSavesDirSettings();
    await initSaves();
  } catch (err) {
    showToast("경로 적용 오류: " + err.message);
  }
});

document.getElementById("btnResetSavesDir")?.addEventListener("click", async () => {
  try {
    const res = await api("/api/settings/saves-dir", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reset_default: true }),
    });
    showToast(`기본 세이브 폴더로 복원 — .lg 세이브 ${(res.discovered || []).length}개 감지`);
    await loadSavesDirSettings();
    await initSaves();
  } catch (err) {
    showToast("복원 오류: " + err.message);
  }
});

document.getElementById("ruleForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const cdVal = document.getElementById("ruleCountdownStart").value.trim();
  const grpVal = document.getElementById("ruleGroupKey").value.trim();
  const payload = {
    stat_type: document.getElementById("ruleStatType").value,
    scope: document.getElementById("ruleScope").value,
    stat_key: document.getElementById("ruleStatKey").value,
    threshold: Number(document.getElementById("ruleThreshold").value),
    label: document.getElementById("ruleLabel").value.trim(),
    tier: document.getElementById("ruleTier").value,
    countdown_start: cdVal !== "" ? Number(cdVal) : null,
    group_key: grpVal !== "" ? grpVal : null,
  };
  await api("/api/milestones/rules", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  document.getElementById("ruleThreshold").value = "";
  document.getElementById("ruleCountdownStart").value = "";
  document.getElementById("ruleLabel").value = "";
  document.getElementById("ruleGroupKey").value = "";
  showToast("새 규칙을 추가하고 기록을 재계산했습니다.");
  await refreshStatus();
  loadRulesTable();
});

document.getElementById("manualTeamForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = document.getElementById("manualTeamName").value.trim();
  const leagueId = Number(state.leagueId || 203);
  if (!name) return;
  const res = await api("/api/teams/manual", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, league_id: leagueId, set_as_focus: true }),
  });
  document.getElementById("manualTeamName").value = "";
  state.focusTeamId = String(res.team_id);
  state.scopeMode = "team";
  showToast(`신생팀 사전 등록 완료: ${res.name} (경기/뉴스 감지 시 실제 팀과 자동 병합)`);
  await refreshStatus();
  await loadTeamsAndLeagues();
});

/* ---------- Inline Cell Editing (Double-Click / F2 / Enter) & Manual Add/Edit Modal ---------- */
function startInlineEdit(td) {
  if (!td || td.querySelector(".cell-editor")) return;
  const tr = td.closest("tr");
  const rid = tr ? tr.dataset.rid : null;
  const field = td.dataset.field;
  if (!rid || !field) return;

  const origVal = td.dataset.val ?? td.textContent.trim();
  const origHtml = td.innerHTML;
  let editor;
  if (field === "tier") {
    editor = document.createElement("select");
    editor.className = "cell-editor";
    for (const t of ["common", "rare", "epic", "legendary"]) {
      const opt = document.createElement("option");
      opt.value = t;
      opt.textContent = t.toUpperCase();
      if (t === origVal) opt.selected = true;
      editor.appendChild(opt);
    }
  } else {
    editor = document.createElement("input");
    editor.type = "text";
    editor.className = "cell-editor";
    editor.value = origVal;
  }

  let done = false;
  async function commit() {
    if (done) return;
    done = true;
    const newVal = editor.value.trim();
    if (newVal === origVal) {
      td.innerHTML = origHtml;
      return;
    }
    try {
      await api("/api/milestones/override", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ record_id: rid, [field]: newVal }),
      });
      showToast("수정 사항을 저장했습니다.");
      await loadMilestones();
    } catch (err) {
      td.innerHTML = origHtml;
      showToast("저장 오류: " + err.message);
    }
  }

  function cancel() {
    if (done) return;
    done = true;
    td.innerHTML = origHtml;
  }

  editor.addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.key === "Enter") {
      e.preventDefault();
      commit();
    } else if (e.key === "Escape") {
      e.preventDefault();
      cancel();
    }
  });
  if (field === "tier") {
    editor.addEventListener("change", commit);
  }
  editor.addEventListener("blur", commit);

  td.innerHTML = "";
  td.appendChild(editor);
  editor.focus();
  if (editor.select) editor.select();
}

const msBodyEl = document.getElementById("msUnifiedBody");
msBodyEl.addEventListener("click", (e) => {
  const td = e.target.closest("td.editable");
  if (!td || e.target.closest(".player-link") || e.target.closest(".cell-editor")) return;
  msBodyEl.querySelectorAll("td.focused-cell").forEach((c) => c.classList.remove("focused-cell"));
  td.classList.add("focused-cell");
  state.focusedCell = td;
});

msBodyEl.addEventListener("dblclick", (e) => {
  const td = e.target.closest("td.editable");
  if (!td) return;
  e.preventDefault();
  startInlineEdit(td);
});

document.addEventListener("keydown", (e) => {
  if (state.activeTab !== "milestones") return;
  if (document.activeElement && ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
  if (!document.getElementById("msModal").classList.contains("hidden")) return;
  if ((e.key === "F2" || e.key === "Enter") && state.focusedCell && document.body.contains(state.focusedCell)) {
    e.preventDefault();
    startInlineEdit(state.focusedCell);
  }
});

function closeMsModal() {
  document.getElementById("msModal").classList.add("hidden");
}

function openMsAddModal() {
  document.getElementById("msModalTitle").textContent = "마일스톤 수동 추가";
  document.getElementById("msModalRecordId").value = "";
  document.getElementById("msModalDate").value = (state.status?.counts?.latest_game_date) || new Date().toISOString().slice(0, 10);
  document.getElementById("msModalTier").value = "rare";
  document.getElementById("msModalScope").value = "career";
  document.getElementById("msModalSubject").value = "batting";
  document.getElementById("msModalPlayer").value = "";
  document.getElementById("msModalTeam").value = "";
  document.getElementById("msModalLabel").value = "";
  document.getElementById("msModalOpp").value = "";
  document.getElementById("msModalContext").value = "";
  ["msModalScopeWrap", "msModalSubjectWrap", "msModalPlayerWrap", "msModalTeamWrap", "msModalOppWrap"].forEach((id) => {
    document.getElementById(id).style.display = "flex";
  });
  document.getElementById("btnDeleteMsRecord").style.display = "none";
  ["msModalTier", "msModalScope", "msModalSubject"].forEach((id) => syncCustomSelect(document.getElementById(id)));
  document.getElementById("msModal").classList.remove("hidden");
  document.getElementById("msModalPlayer").focus();
}

function openMsEditModal(recordId) {
  const it = state.unifiedCache.find((x) => x.record_id === recordId);
  if (!it) return;
  document.getElementById("msModalTitle").textContent = `마일스톤 편집 (${it.player_name})`;
  document.getElementById("msModalRecordId").value = recordId;
  document.getElementById("msModalDate").value = it.date || "";
  document.getElementById("msModalTier").value = it.tier || "common";
  document.getElementById("msModalLabel").value = it.label || "";
  document.getElementById("msModalContext").value = it.context || "";
  ["msModalScopeWrap", "msModalSubjectWrap", "msModalPlayerWrap", "msModalTeamWrap", "msModalOppWrap"].forEach((id) => {
    document.getElementById(id).style.display = "none";
  });
  document.getElementById("btnDeleteMsRecord").style.display = "inline-flex";
  document.getElementById("btnDeleteMsRecord").textContent = recordId.startsWith("man_") ? "삭제" : "목록에서 숨김";
  syncCustomSelect(document.getElementById("msModalTier"));
  document.getElementById("msModal").classList.remove("hidden");
  document.getElementById("msModalLabel").focus();
}

document.getElementById("btnAddManualMs").addEventListener("click", openMsAddModal);
document.getElementById("btnCloseMsModal").addEventListener("click", closeMsModal);
document.getElementById("btnCancelMsModal").addEventListener("click", closeMsModal);

document.getElementById("msModalForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const rid = document.getElementById("msModalRecordId").value.trim();
  if (rid) {
    await api("/api/milestones/override", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        record_id: rid,
        date: document.getElementById("msModalDate").value.trim(),
        tier: document.getElementById("msModalTier").value,
        label: document.getElementById("msModalLabel").value.trim(),
        context: document.getElementById("msModalContext").value.trim(),
      }),
    });
    showToast("항목을 수정했습니다.");
  } else {
    const pname = document.getElementById("msModalPlayer").value.trim();
    if (!pname) { showToast("선수/팀명을 입력하세요."); return; }
    await api("/api/milestones/manual", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        league_id: state.leagueId ? Number(state.leagueId) : null,
        team_id: state.scopeMode === "team" && state.focusTeamId ? Number(state.focusTeamId) : null,
        record_date: document.getElementById("msModalDate").value.trim(),
        scope: document.getElementById("msModalScope").value,
        subject: document.getElementById("msModalSubject").value,
        tier: document.getElementById("msModalTier").value,
        player_name: pname,
        team_name: document.getElementById("msModalTeam").value.trim(),
        label: document.getElementById("msModalLabel").value.trim(),
        opponent_name: document.getElementById("msModalOpp").value.trim(),
        context: document.getElementById("msModalContext").value.trim(),
      }),
    });
    showToast("수동 마일스톤을 추가했습니다.");
  }
  closeMsModal();
  await refreshStatus();
  await loadMilestones();
});

document.getElementById("btnDeleteMsRecord").addEventListener("click", async () => {
  const rid = document.getElementById("msModalRecordId").value.trim();
  if (!rid) return;
  await api(`/api/milestones/record/${encodeURIComponent(rid)}`, { method: "DELETE" });
  closeMsModal();
  showToast(rid.startsWith("man_") ? "수동 기록을 삭제했습니다." : "항목을 목록에서 숨겼습니다.");
  await loadMilestones();
});

/* ---------- Box Score Summary Popup ---------- */
async function openBoxScore(gameId) {
  if (!gameId) return;
  const modal = document.getElementById("boxScoreModal");
  const titleEl = document.getElementById("boxModalTitle");
  const bodyEl = document.getElementById("boxModalBody");
  titleEl.textContent = "경기 박스스코어 불러오는 중...";
  bodyEl.innerHTML = `<div class="empty-state">불러오는 중...</div>`;
  modal.classList.remove("hidden");

  try {
    const d = await api(`/api/games/${gameId}`);
    const g = d.game;
    const psTag = g.is_postseason ? `<span class="tag tag-gold" style="margin-left:6px;">포스트시즌</span>` : "";
    titleEl.innerHTML = `${esc(g.game_date)} · ${esc(g.away_team)} ${g.away_score} - ${g.home_score} ${esc(g.home_team)}${psTag}`;

    const z = (v) => (v ? `<b>${v}</b>` : `<span class="muted">0</span>`);
    const batTable = (teamName, rows) => `
      <div class="box-team-block">
        <h4>${esc(teamName)} 타선</h4>
        <div class="table-scroll bordered"><table class="data-table box-table">
          <thead><tr><th>선수</th><th>POS</th><th class="num">AB</th><th class="num">R</th><th class="num">H</th><th class="num">HR</th><th class="num">RBI</th><th class="num">BB</th><th class="num">K</th><th class="num">SB</th></tr></thead>
          <tbody>${rows.map((r) => `
            <tr>
              <td><span class="player-link" onclick="closeBoxModal();openPlayer(${r.player_id})">${esc(r.player_name)}</span></td>
              <td class="muted">${esc(r.position || "")}</td>
              <td class="num">${r.ab}</td><td class="num">${z(r.r)}</td><td class="num">${z(r.h)}</td>
              <td class="num">${z(r.hr)}</td><td class="num">${z(r.rbi)}</td><td class="num">${z(r.bb)}</td>
              <td class="num">${r.k}</td><td class="num">${z(r.sb)}</td>
            </tr>`).join("")}
          </tbody>
        </table></div>
      </div>`;

    const pitTable = (teamName, rows) => `
      <div class="box-team-block">
        <h4>${esc(teamName)} 투수진</h4>
        <div class="table-scroll bordered"><table class="data-table box-table">
          <thead><tr><th>선수</th><th>결과</th><th class="num">IP</th><th class="num">H</th><th class="num">R</th><th class="num">ER</th><th class="num">BB</th><th class="num">K</th><th class="num">HR</th><th class="num">투구</th></tr></thead>
          <tbody>${rows.map((r) => `
            <tr>
              <td><span class="player-link" onclick="closeBoxModal();openPlayer(${r.player_id})">${esc(r.player_name)}</span></td>
              <td class="mono muted">${esc(r.decision || "-")}</td>
              <td class="num">${formatIP(r.outs)}</td><td class="num">${r.h}</td><td class="num">${r.r}</td>
              <td class="num">${r.er}</td><td class="num">${r.bb}</td><td class="num">${z(r.k)}</td>
              <td class="num">${z(r.hr)}</td><td class="num muted">${r.pitches || "-"}</td>
            </tr>`).join("")}
          </tbody>
        </table></div>
      </div>`;

    bodyEl.innerHTML = `
      <div class="box-scoreboard">
        <table class="data-table" style="width:auto;min-width:340px;">
          <thead><tr><th>팀</th><th class="num">R</th><th class="num">H</th><th class="num">E</th></tr></thead>
          <tbody>
            <tr><td><b>${esc(g.away_team)}</b></td><td class="num"><b>${g.away_score}</b></td><td class="num">${g.away_hits}</td><td class="num">${g.away_errors}</td></tr>
            <tr><td><b>${esc(g.home_team)}</b></td><td class="num"><b>${g.home_score}</b></td><td class="num">${g.home_hits}</td><td class="num">${g.home_errors}</td></tr>
          </tbody>
        </table>
        <div class="box-meta">
          <div><b>구장</b>: ${esc(g.ballpark || "-")} (${g.innings}이닝)</div>
          ${g.potg_name ? `<div><b>수훈 선수</b>: ${esc(g.potg_name)}</div>` : ""}
        </div>
      </div>
      <div class="box-grid">
        ${batTable(g.away_team, d.away_batting)}
        ${batTable(g.home_team, d.home_batting)}
      </div>
      <div class="box-grid">
        ${pitTable(g.away_team, d.away_pitching)}
        ${pitTable(g.home_team, d.home_pitching)}
      </div>
    `;
  } catch (e) {
    bodyEl.innerHTML = `<div class="empty-state">박스스코어를 불러오지 못했습니다: ${esc(e.message)}</div>`;
  }
}

function closeBoxModal() {
  document.getElementById("boxScoreModal").classList.add("hidden");
}
document.getElementById("btnCloseBoxModal").addEventListener("click", closeBoxModal);
document.getElementById("boxScoreModal").addEventListener("click", (e) => {
  if (e.target.id === "boxScoreModal") closeBoxModal();
});

function renderSabermetricsBanner(st) {
  const banner = document.getElementById("sabermetricsBanner");
  if (!banner) return;
  const sm = st && st.sabermetrics;
  const saveId = st && st.active_save ? st.active_save.id : 0;
  const dismissKey = `saber_banner_dismissed_${saveId}`;
  if (!sm || !sm.notice || sessionStorage.getItem(dismissKey)) {
    banner.classList.add("hidden");
    banner.innerHTML = "";
    return;
  }
  banner.innerHTML = `
    <div class="banner-text">
      <b>📊 고급 스탯 안내</b> — ${esc(sm.notice)}
    </div>
    <div class="banner-actions">
      <button class="btn btn-secondary" onclick="sessionStorage.setItem('${dismissKey}','1'); document.getElementById('sabermetricsBanner').classList.add('hidden');">닫기</button>
    </div>
  `;
  banner.classList.remove("hidden");
}

function renderExportBanner(st) {
  const banner = document.getElementById("seasonEndBanner");
  if (!banner) return;
  if (!st || !st.active_save) {
    banner.classList.add("hidden");
    return;
  }
  const c = st.counts || {};
  const saveId = st.active_save.id;
  const saveName = st.active_save.name || "";

  // 1) Season-end export verification reminder
  const unv = (c.unverified_completed_seasons || []).filter((u) => {
    return localStorage.getItem(`dismiss_export_${u.league_id}_${u.season}`) !== "1";
  });
  if (unv.length > 0) {
    const top = unv[0];
    const btnLabel = "새 스탯 파일 확인 · 갱신";
    banner.innerHTML = `
      <div class="banner-text">
        <b>${esc(top.league_abbr)} ${top.season} 정규시즌 종료 감지 (${esc(top.end_date)})</b> —
        OOTP에서 새 스탯 파일을 Export한 뒤 아래 버튼을 눌러 시즌 기록과 통산 기준선을 확인·갱신하세요.
      </div>
      <div class="banner-actions">
        <button class="btn btn-secondary" onclick="openExportGuide()">Export 방법 안내</button>
        <button id="btnBannerVerifyExport" class="btn btn-primary" data-label="${btnLabel}" onclick="runExportVerify()">${btnLabel}</button>
        <button class="btn btn-secondary" onclick="dismissExportBanner(${top.league_id}, ${top.season})">닫기</button>
      </div>`;
    banner.classList.remove("hidden");
    return;
  }

  // 2) Initial save setup: prompt to import historical player stats baseline once
  if (c.needs_initial_export && localStorage.getItem(`dismiss_initial_export_${saveId}`) !== "1") {
    const btnLabel = c.export_files_present ? "스탯 파일 불러오기" : "스탯 파일 확인 · 갱신";
    const desc = c.export_files_present
      ? `<code>import_export</code> 폴더에서 스탯 파일이 감지되었습니다. 아래 버튼을 눌러 선수들의 지난 통산 기록과 초기 기준선을 불러오세요.`
      : `이 세이브의 과거 통산 기록이 아직 불러와지지 않았습니다. OOTP에서 스탯 파일을 Export한 뒤 아래 버튼을 눌러 초기 데이터를 세팅하세요.`;
    banner.innerHTML = `
      <div class="banner-text">
        <b>초기 스탯 세팅 안내 (${esc(saveName)})</b> — ${desc}
      </div>
      <div class="banner-actions">
        <button class="btn btn-secondary" onclick="openExportGuide()">Export 방법 안내</button>
        <button id="btnBannerVerifyExport" class="btn btn-primary" data-label="${btnLabel}" onclick="runExportVerify()">${btnLabel}</button>
        <button class="btn btn-secondary" onclick="dismissInitialExportBanner(${saveId})">닫기</button>
      </div>`;
    banner.classList.remove("hidden");
    return;
  }

  banner.classList.add("hidden");
}

function openExportGuide() {
  openSetupGuide("export");
}
function dismissExportBanner(lid, season) {
  localStorage.setItem(`dismiss_export_${lid}_${season}`, "1");
  document.getElementById("seasonEndBanner").classList.add("hidden");
}
function dismissInitialExportBanner(saveId) {
  localStorage.setItem(`dismiss_initial_export_${saveId}`, "1");
  document.getElementById("seasonEndBanner").classList.add("hidden");
}
function runExportVerify() {
  closeSetupGuide();
  const btn = document.getElementById("btnVerifyExport");
  if (btn) btn.click();
}
document.getElementById("btnRunExportFromGuide").addEventListener("click", runExportVerify);

/* ---------- OOTP Setup Guide (2-Column Text + Annotated Screenshots) ---------- */
function _renderGuideShot(url, caption, fallbackFile) {
  const safeCap = esc(caption).replace(/'/g, "\\'");
  if (url) {
    return `
      <div class="guide-shot-box">
        <img src="${esc(url)}" alt="${esc(caption)}" class="guide-shot-img"
          onclick="openGuideLightbox('${esc(url)}', '${safeCap}')" />
        <div class="guide-shot-caption">${esc(caption)} · 클릭 확대</div>
      </div>
    `;
  }
  return `
    <div class="guide-shot-box empty">
      <div class="guide-shot-caption">${esc(caption)}</div>
      <code>web/assets/guide/${esc(fallbackFile)}</code>
    </div>
  `;
}

function _renderGuideStepRow(num, titleHtml, descHtml) {
  return `
    <div class="guide-step-row">
      <span class="guide-num-badge">${num}</span>
      <div class="guide-step-row-text">
        <div class="guide-step-row-title">${titleHtml}</div>
        <div class="guide-step-row-desc">${descHtml}</div>
      </div>
    </div>
  `;
}

function buildSetupGuideHtml(data) {
  const shots = (data && data.screenshots) || {};
  const diag = (data && data.diagnostics) || {};

  let diagHtml = "";
  if (diag.has_active_save) {
    const pill = (label, ok, detail) =>
      `<span class="tag ${ok ? "tag-green" : "tag-gold"}" title="${esc(detail)}">${esc(label)} ${ok ? "✓" : "!"}</span>`;
    diagHtml = `
      <div class="guide-diag-strip">
        <div><b>현재 세이브</b> <span class="mono muted">${esc(diag.save_name || "")}</span></div>
        <div class="guide-diag-pills">
          ${pill("Box Scores", !!diag.box_scores_ok, `${diag.box_scores_count || 0}개`)}
          ${pill("Game Logs", !!diag.game_logs_ok, `${diag.game_logs_count || 0}개`)}
          ${pill("Messages", !!diag.messages_ok, `${diag.messages_count || 0}개`)}
          ${pill("스탯 Export", !!diag.exports_ok, diag.exports_ok ? "감지됨" : "미감지")}
        </div>
      </div>
    `;
  }

  return `
    ${diagHtml}
    <div class="guide-card">
      <div class="guide-card-head">
        <span>1. 트래커 사용을 위한 게임 세팅 (GAME → Game Settings)</span>
        <span class="tag tag-accent">필수 설정</span>
      </div>
      <div class="guide-card-body">
        <div class="guide-two-col">
          <div class="guide-steps-col">
            ${_renderGuideStepRow(1, "GAME → Game Settings 이동", "상단 <b>GAME</b> 메뉴 맨 아래의 <code>Game Settings</code>를 열어 <b>AUTO-SAVE &amp; LOG SETTINGS</b>로 이동합니다.")}
            ${_renderGuideStepRow(2, "Save Box Scores → <code>All Major Leagues</code>", "<b>필수.</b> 경기 결과·통산/시즌 마일스톤 및 진기록 집계의 핵심입니다.")}
            ${_renderGuideStepRow(3, "Save Game Logs → <code>All Major Leagues</code>", "<b>권장.</b> 마일스톤 달성 순간의 이닝·상대 투수·타구 상황을 추출합니다.")}
            ${_renderGuideStepRow(4, "Keep news / injury / transaction logs", "<code>From last 2 years</code> 이상 유지. 수상·트레이드·FA·부상·은퇴 연대기에 사용됩니다.")}
          </div>
          <div class="guide-shots-col">
            ${_renderGuideShot(shots.guide_1_game_menu, "① GAME → Game Settings", "guide_1_game_menu.png")}
            ${_renderGuideShot(shots.guide_2_game_settings, "②~④ AUTO-SAVE & LOG SETTINGS", "guide_2_game_settings.png")}
          </div>
        </div>
      </div>
    </div>

    <div class="guide-card" data-guide-section="export">
      <div class="guide-card-head">
        <span>2. 스탯 파일 내보내기 (과거 통산 기준선 · 비시즌 검증)</span>
        <span class="tag tag-neutral">최초 1회 · 비시즌</span>
      </div>
      <div class="guide-card-body">
        <div class="guide-two-col">
          <div class="guide-steps-col">
            ${_renderGuideStepRow(1, "리그 메뉴(MLB) → League Settings 이동", "상단 리그 드롭다운 맨 아래 <code>League Settings</code>의 <b>IMPORT / EXPORT FUNCTIONS</b>로 이동합니다.")}
            ${_renderGuideStepRow(2, "EXPORT MLB ROSTERS <span class='muted'>(권장)</span>", "신인·이적 선수의 약칭(예: A. Judge)을 정확한 풀네임으로 매칭합니다.")}
            ${_renderGuideStepRow(3, "EXPORT PLAYER STATS → [스탯 파일 갱신]", "과거 통산 스탯과 시즌 검증용 파일을 내보낸 뒤, 트래커 상단의 <b>[스탯 파일 갱신]</b> 버튼을 누르면 즉시 반영됩니다.")}
          </div>
          <div class="guide-shots-col">
            ${_renderGuideShot(shots.guide_3_league_menu, "① 리그 메뉴 → League Settings", "guide_3_league_menu.png")}
            ${_renderGuideShot(shots.guide_4_export_stats, "②~③ IMPORT / EXPORT FUNCTIONS", "guide_4_export_stats.png")}
          </div>
        </div>
      </div>
    </div>

    <div class="guide-card" data-guide-section="dashboard">
      <div class="guide-card-head">
        <span>3. 대시보드 활용 안내 (우리 팀 시즌 누적 마일스톤 · 레이스)</span>
        <span class="tag tag-accent">주요 기능</span>
      </div>
      <div class="guide-card-body">
        <div class="guide-steps-col">
          ${_renderGuideStepRow(1, "상단 바에서 [내 팀] 선택", "상단 드롭다운에서 <b>내 팀</b>을 지정하면 대시보드 중앙에 우리 팀 타자·투수의 <b>시즌 누적 마일스톤 현황판</b>이 자동으로 표시됩니다.")}
          ${_renderGuideStepRow(2, "단계형 프로그레스 바 읽는 법", "막대 안쪽에 <b>현재 수치 / 다음 목표</b>가 함께 표시되며, 이미 통과한 기준은 배지(<code>150✓</code>, <code>20✓</code> 등)로 표시됩니다. 막대에 마우스를 올리면 상세 달성·잔여 현황을 볼 수 있습니다.")}
          ${_renderGuideStepRow(3, "임박 항목 강조 (85%+) & 자동 정렬", "다음 시즌 마일스톤까지 <b>85% 이상</b> 도달한 항목은 강조 표시되며, 달성이 가장 임박한 선수부터 위쪽에 자동 정렬됩니다. (트레이드·FA 이적 시 소속팀 자동 반영)")}
          ${_renderGuideStepRow(4, "임박한 통산 레이스 & 연속 기록 (HOT STREAKS)", "상단 카드에서 통산 마일스톤 TOP 9의 페이스 기반 예상 달성일과 진행 중인 연속 안타·세이브·홀드 스트릭을 함께 추적할 수 있습니다.")}
        </div>
      </div>
    </div>
  `;
}

async function loadSetupGuide(targetId) {
  const el = document.getElementById(targetId);
  if (!el) return;
  try {
    const data = await api("/api/guide/status");
    el.innerHTML = buildSetupGuideHtml(data);
  } catch (e) {
    el.innerHTML = `<div class="empty-state">안내 정보를 불러오지 못했습니다: ${esc(e.message)}</div>`;
  }
}

async function openSetupGuide(focusSection = null) {
  const modal = document.getElementById("setupGuideModal");
  if (!modal) return;
  modal.classList.remove("hidden");
  await loadSetupGuide("setupGuideModalBody");
  if (focusSection) {
    const target = modal.querySelector(`[data-guide-section="${focusSection}"]`);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }
}

function closeSetupGuide() {
  const modal = document.getElementById("setupGuideModal");
  if (modal) modal.classList.add("hidden");
}

function openGuideLightbox(src, caption) {
  const modal = document.getElementById("guideLightboxModal");
  const img = document.getElementById("guideLightboxImg");
  const cap = document.getElementById("guideLightboxCaption");
  if (!modal || !img) return;
  img.src = src;
  if (cap) cap.textContent = caption || "스크린샷";
  modal.classList.remove("hidden");
}

function closeGuideLightbox() {
  const modal = document.getElementById("guideLightboxModal");
  if (modal) modal.classList.add("hidden");
}

/* ---------- Crash Rollback Recovery ---------- */
let _latestRollbackStatus = null;

function renderRollbackUI(rb) {
  _latestRollbackStatus = rb || null;
  const banner = document.getElementById("rollbackBanner");
  const metaEl = document.getElementById("settingsRollbackMeta");
  const sumEl = document.getElementById("settingsRollbackSummary");
  const clearBtn = document.getElementById("btnClearRollbackCutoff");

  if (!rb) {
    if (banner) banner.classList.add("hidden");
    return;
  }

  const recImp = rb.include_world_date_recommended ? rb.impact_inclusive : rb.impact_after;
  const aheadGames = recImp ? recImp.games : 0;

  if (banner) {
    if (rb.needs_attention && aheadGames > 0) {
      banner.classList.remove("hidden");
      const dayNote = rb.include_world_date_recommended
        ? ` (${esc(rb.world_date)} 당일 미저장 경기 포함)`
        : "";
      const reason = rb.rollback_reason || "";
      let badgeText = "크래시 / 롤백 감지";
      let badgeCls = "tag-warn";
      let detailMsg = `세이브 저장일 <b>${esc(rb.world_date)}</b>보다 앞선 기록이 DB에 있습니다: <b>${aheadGames.toLocaleString()}경기</b> (~${esc(rb.db_max_game_date)})${dayNote}.`;
      if (reason === "date_regression") {
        badgeText = "크래시 롤백 확정";
        badgeCls = "tag-danger";
        detailMsg = `세이브 저장일 <b>${esc(rb.world_date)}</b> 이후 날짜 역행이 감지되었습니다 (DB 최신 ~${esc(rb.db_max_game_date)}, <b>${aheadGames.toLocaleString()}경기</b>${dayNote}). 크래시 복구를 진행하세요.`;
      } else if (reason === "ootp_restarted") {
        badgeText = "크래시 후 재실행 감지";
        detailMsg = `현재 실행 중인 OOTP 이전 세션의 미저장 기록이 DB에 남아 있습니다: <b>${aheadGames.toLocaleString()}경기</b> (~${esc(rb.db_max_game_date)})${dayNote}. 크래시로 롤백됐다면 복구하세요.`;
      } else if (reason === "ootp_not_running") {
        badgeText = "미저장 종료 / 크래시 감지";
        detailMsg = `OOTP가 종료되었지만 세이브 저장일 <b>${esc(rb.world_date)}</b>보다 앞선 기록(<b>${aheadGames.toLocaleString()}경기</b>, ~${esc(rb.db_max_game_date)})${dayNote}이 남아 있습니다. 크래시로 종료됐다면 복구하세요.`;
      }
      banner.innerHTML = `
        <div class="rollback-banner-text">
          <span class="tag ${badgeCls}">${badgeText}</span>
          <span>${detailMsg}</span>
        </div>
        <div class="rollback-banner-actions">
          <button type="button" class="btn btn-xs btn-primary" id="btnBannerOpenRollback">크래시 복구...</button>
        </div>
      `;
      const bBtn = document.getElementById("btnBannerOpenRollback");
      if (bBtn) bBtn.addEventListener("click", openRollbackModal);
    } else {
      banner.classList.add("hidden");
    }
  }

  if (metaEl) {
    if (rb.world_date) {
      metaEl.textContent = `세이브 저장일: ${rb.world_date} · DB 최신: ${rb.db_max_game_date || "-"}`;
    } else {
      metaEl.textContent = "world.dat 미감지";
    }
  }
  if (sumEl) {
    const parts = [];
    if (rb.world_date) {
      parts.push(`마지막 정상 저장: <b>${esc(rb.world_date)}</b>${rb.saved_at ? ` (${esc(rb.saved_at)})` : ""}`);
    }
    if (rb.rollback_reason === "normal_unsaved" && aheadGames > 0) {
      parts.push(`<span class="tag tag-accent">정상 플레이 중 · 미저장 ${aheadGames.toLocaleString()}경기 (다음 자동저장 시 반영)</span>`);
    }
    if (rb.autosave_date) {
      parts.push(`자동저장 백업: <code>${esc(rb.autosave_date)}</code>`);
    }
    if (rb.active_cutoff && rb.active_cutoff.date) {
      const opLabel = rb.active_cutoff.inclusive ? "이후(당일 포함)" : "이후";
      parts.push(`<span class="tag tag-accent">유령 파일 차단 활성: ${esc(rb.active_cutoff.date)} ${opLabel}</span>`);
    }
    sumEl.innerHTML = parts.length
      ? parts.join(" · ")
      : "게임 크래시로 OOTP 세이브가 이전 날짜로 되돌아간 경우, 기준일에 맞춰 미래 경기·마일스톤을 정리합니다.";
  }
  if (clearBtn) {
    clearBtn.classList.toggle("hidden", !(rb.active_cutoff && rb.active_cutoff.date));
  }
}

function updateRollbackModalImpact() {
  const box = document.getElementById("rollbackImpactBox");
  const targetInput = document.getElementById("rollbackTargetDate");
  const incCheck = document.getElementById("rollbackIncludeDate");
  if (!box || !_latestRollbackStatus) return;

  const rb = _latestRollbackStatus;
  const targetDate = targetInput ? targetInput.value : "";
  const inclusive = incCheck ? incCheck.checked : false;
  const rangeLabel = inclusive ? `${targetDate} 포함 이후` : `${targetDate} 다음 날부터`;

  if (rb.world_date && targetDate === rb.world_date) {
    const imp = inclusive ? rb.impact_inclusive : rb.impact_after;
    if (imp) {
      box.innerHTML = `
        <b>삭제 예정 (${esc(rangeLabel)}):</b><br />
        경기 <b>${imp.games.toLocaleString()}건</b> · 진기록 <b>${imp.feats.toLocaleString()}건</b> ·
        마일스톤 <b>${imp.milestones.toLocaleString()}건</b> · 리그 소식 <b>${imp.events.toLocaleString()}건</b>
        ${imp.export_season_rows > 0 ? ` · 해당 시즌 스탯 스냅샷 <b>${imp.export_season_rows.toLocaleString()}행</b>` : ""}
      `;
      return;
    }
  }
  box.innerHTML = `<b>복구 범위:</b> <code>${esc(rangeLabel)}</code>의 경기·진기록·마일스톤·리그 소식을 정리하고 마일스톤을 재계산합니다.`;
}

async function openRollbackModal() {
  const modal = document.getElementById("rollbackModal");
  if (!modal) return;
  try {
    const rb = await api("/api/rollback/status");
    renderRollbackUI(rb);

    const infoBox = document.getElementById("rollbackInfoBox");
    if (infoBox) {
      infoBox.innerHTML = `
        <div class="rollback-info-item"><span>세이브 저장일 (world.dat)</span><strong>${esc(rb.world_date || "-")}</strong></div>
        <div class="rollback-info-item"><span>마지막 정상 저장 시각</span><strong>${esc(rb.saved_at || "-")}</strong></div>
        <div class="rollback-info-item"><span>트래커 DB 최신 경기일</span><strong>${esc(rb.db_max_game_date || "-")}</strong></div>
        <div class="rollback-info-item"><span>자동저장 백업일</span><strong>${esc(rb.autosave_date || "-")}</strong></div>
      `;
    }

    const targetInput = document.getElementById("rollbackTargetDate");
    const incCheck = document.getElementById("rollbackIncludeDate");
    const incHint = document.getElementById("rollbackIncludeHint");
    const qCheck = document.getElementById("rollbackQuarantineFiles");

    if (targetInput) targetInput.value = rb.world_date || rb.db_max_game_date || "";
    if (incCheck) incCheck.checked = Boolean(rb.include_world_date_recommended);
    if (incHint) {
      incHint.textContent = rb.include_world_date_recommended
        ? "(권장: 저장 시각 이후에 치러진 당일 경기 감지됨)"
        : "(저장 전 이미 완료된 당일 경기는 유지)";
    }
    if (qCheck) qCheck.checked = false;

    updateRollbackModalImpact();
    modal.classList.remove("hidden");
  } catch (e) {
    showToast("복구 상태 조회 실패: " + e.message, 4000);
  }
}

function closeRollbackModal() {
  const modal = document.getElementById("rollbackModal");
  if (modal) modal.classList.add("hidden");
}

document.getElementById("btnOpenRollbackModal").addEventListener("click", openRollbackModal);
document.getElementById("btnCloseRollbackModal").addEventListener("click", closeRollbackModal);
document.getElementById("btnCancelRollback").addEventListener("click", closeRollbackModal);
document.getElementById("rollbackModal").addEventListener("click", (e) => {
  if (e.target.id === "rollbackModal") closeRollbackModal();
});
document.getElementById("rollbackTargetDate").addEventListener("change", updateRollbackModalImpact);
document.getElementById("rollbackIncludeDate").addEventListener("change", updateRollbackModalImpact);
document.getElementById("btnUseWorldDate").addEventListener("click", () => {
  if (_latestRollbackStatus && _latestRollbackStatus.world_date) {
    document.getElementById("rollbackTargetDate").value = _latestRollbackStatus.world_date;
    document.getElementById("rollbackIncludeDate").checked = Boolean(_latestRollbackStatus.include_world_date_recommended);
    updateRollbackModalImpact();
  }
});
document.getElementById("btnClearRollbackCutoff").addEventListener("click", async () => {
  try {
    await api("/api/rollback/clear-cutoff", { method: "POST" });
    await refreshStatus();
    showToast("유령 파일 차단(컷오프)을 해제했습니다.");
  } catch (e) {
    showToast("차단 해제 실패: " + e.message, 4000);
  }
});
document.getElementById("rollbackForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const targetDate = document.getElementById("rollbackTargetDate").value;
  const includeTargetDate = document.getElementById("rollbackIncludeDate").checked;
  const quarantineFiles = document.getElementById("rollbackQuarantineFiles").checked;
  if (!targetDate) return;

  const btn = document.getElementById("btnExecuteRollback");
  btn.disabled = true;
  btn.textContent = "복구 중...";
  try {
    const res = await api("/api/rollback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        target_date: targetDate,
        include_target_date: includeTargetDate,
        quarantine_files: quarantineFiles,
      }),
    });
    closeRollbackModal();
    await refreshStatus();
    await loadCurrentTab();
    const qMsg = res.quarantined_boxes ? `, 유령 파일 ${res.quarantined_boxes}개 격리` : "";
    showToast(
      `복구 완료 (${res.target_date}${res.include_target_date ? " 포함" : " 이후"}): 경기 ${res.deleted_games}건·진기록 ${res.deleted_feats}건 정리${qMsg}`,
      5000
    );
  } catch (err) {
    showToast("복구 실패: " + err.message, 4500);
  } finally {
    btn.disabled = false;
    btn.textContent = "기준일로 복구 실행";
  }
});

document.getElementById("btnOpenSetupGuide").addEventListener("click", openSetupGuide);
document.getElementById("btnCloseSetupGuide").addEventListener("click", closeSetupGuide);
document.getElementById("btnCloseSetupGuideFoot").addEventListener("click", closeSetupGuide);
document.getElementById("btnRefreshSetupGuide").addEventListener("click", () => {
  loadSetupGuide("setupGuideModalBody");
  loadSetupGuide("settingsGuideBody");
});
document.getElementById("setupGuideModal").addEventListener("click", (e) => {
  if (e.target.id === "setupGuideModal") closeSetupGuide();
});
document.getElementById("btnCloseGuideLightbox").addEventListener("click", closeGuideLightbox);
document.getElementById("guideLightboxModal").addEventListener("click", (e) => {
  if (e.target.id === "guideLightboxModal") closeGuideLightbox();
});

document.getElementById("msSeasonFilter").addEventListener("change", (e) => {
  state.msSeason = e.target.value;
  loadMilestones();
});

let searchTimer;
function debounce(fn) {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(fn, 240);
}
document.getElementById("msSearch").addEventListener("input", () => debounce(loadMilestones));
document.getElementById("playerSearch").addEventListener("input", () => debounce(loadPlayers));
document.getElementById("retiredOnlyCheck").addEventListener("change", loadPlayers);
document.getElementById("eventSearch").addEventListener("input", () => debounce(loadEvents));
document.getElementById("locSearch").addEventListener("input", () => debounce(() => { state.locPage = 1; loadLocalizationTable(); }));
document.getElementById("locActiveOnlyCheck").addEventListener("change", () => { state.locPage = 1; loadLocalizationTable(); });

let _autoPollTimer = null;
let _updateInfo = null;
let _updateBannerDismissed = false;
let _updateInProgress = false;

function _formatUpdateLabel(info) {
  if (!info) return "";
  if (info.source === "github_release" && info.latest_version) {
    return `v${info.latest_version}`;
  }
  if (info.latest_version && info.latest_version !== info.current_version) {
    return `v${info.latest_version}`;
  }
  if (info.behind_count > 0) {
    return `main +${info.behind_count}`;
  }
  return info.latest_commit || "최신";
}

function renderUpdateUI(info) {
  _updateInfo = info;
  const topBtn = document.getElementById("btnTopbarUpdate");
  const topLabel = document.getElementById("btnTopbarUpdateLabel");
  const banner = document.getElementById("updateBanner");
  const metaVer = document.getElementById("metaAppVersion");
  const setMeta = document.getElementById("settingsUpdateMeta");
  const setSummary = document.getElementById("settingsUpdateSummary");
  const setApplyBtn = document.getElementById("btnApplyUpdate");

  const curVer = info ? `v${info.current_version || "0.1.0"}` : "-";
  const curCommit = info && info.current_commit ? ` (${info.current_commit})` : "";
  const avail = Boolean(info && info.update_available);
  const canAuto = Boolean(info && info.can_auto_update);
  const targetLabel = _formatUpdateLabel(info);

  if (metaVer) {
    if (avail) {
      metaVer.innerHTML = `<span class="update-meta-badge">${esc(curVer)} ↑</span>`;
      metaVer.title = `새 업데이트 가능 (${targetLabel}) · 클릭하여 설정 열기`;
    } else {
      metaVer.textContent = `${curVer}${curCommit}`;
      metaVer.title = "클릭하여 업데이트 설정 보기";
    }
  }

  if (topBtn && topLabel) {
    if (avail && canAuto) {
      topLabel.textContent = `업데이트 (${targetLabel})`;
      topBtn.classList.remove("hidden");
    } else {
      topBtn.classList.add("hidden");
    }
  }

  if (banner) {
    if (avail && !_updateBannerDismissed) {
      const detailText = info.release_name && info.release_name !== info.latest_version
        ? info.release_name
        : (info.commit_summary || "");
      const detailHtml = detailText
        ? `<span class="muted">· ${esc(detailText.slice(0, 80))}</span>`
        : "";
      const actionBtnHtml = canAuto
        ? `<button type="button" class="btn btn-xs btn-update" id="btnBannerApplyUpdate">지금 업데이트 및 재시작</button>`
        : `<span class="muted">${esc(info.cannot_update_reason || "수동 업데이트 필요")}</span>`;
      const relLinkHtml = info.release_url
        ? `<a href="${esc(info.release_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-xs btn-secondary">릴리즈 보기</a>`
        : "";

      banner.innerHTML = `
        <div class="update-banner-text">
          <span class="tag tag-green">새 업데이트</span>
          <span><b>${esc(targetLabel)}</b> 버전을 적용할 수 있습니다 (현재 ${esc(curVer)}${esc(curCommit)}).</span>
          ${detailHtml}
        </div>
        <div class="update-banner-actions">
          ${relLinkHtml}
          ${actionBtnHtml}
          <button type="button" class="btn btn-xs btn-secondary" id="btnDismissUpdateBanner">닫기</button>
        </div>
      `;
      banner.classList.remove("hidden");
      const applyEl = document.getElementById("btnBannerApplyUpdate");
      if (applyEl) applyEl.addEventListener("click", runOneClickUpdate);
      const dismissEl = document.getElementById("btnDismissUpdateBanner");
      if (dismissEl) {
        dismissEl.addEventListener("click", () => {
          _updateBannerDismissed = true;
          banner.classList.add("hidden");
        });
      }
    } else {
      banner.classList.add("hidden");
    }
  }

  if (setMeta && setSummary && setApplyBtn) {
    if (!info) {
      setMeta.textContent = "확인 대기";
      setApplyBtn.classList.add("hidden");
    } else if (info.error && !avail) {
      setMeta.textContent = "확인 오류";
      setSummary.innerHTML = `현재 버전: <b>${esc(curVer)}${esc(curCommit)}</b> · 확인 실패: <span style="color:var(--red);">${esc(info.error)}</span>`;
      setApplyBtn.classList.add("hidden");
    } else if (avail) {
      setMeta.textContent = `업데이트 가능 · ${targetLabel}`;
      const notes = info.release_notes || info.commit_summary || "";
      const notesHtml = notes ? `<br /><span class="muted">${esc(notes.slice(0, 140))}</span>` : "";
      const reasonHtml = !canAuto && info.cannot_update_reason
        ? `<br /><span style="color:var(--red);">${esc(info.cannot_update_reason)}</span>`
        : "";
      setSummary.innerHTML = `현재 <b>${esc(curVer)}${esc(curCommit)}</b> → 최신 <b>${esc(targetLabel)}</b> (<code>${esc(info.target_branch || "main")}</code>)${notesHtml}${reasonHtml}`;
      if (canAuto) {
        setApplyBtn.classList.remove("hidden");
        setApplyBtn.disabled = _updateInProgress;
      } else {
        setApplyBtn.classList.add("hidden");
      }
    } else {
      const checkedAt = info.checked_at ? info.checked_at.replace("T", " ").slice(0, 16) : "";
      setMeta.textContent = checkedAt ? `최신 상태 · ${checkedAt}` : "최신 상태";
      setSummary.innerHTML = `현재 최신 버전입니다: <b>${esc(curVer)}${esc(curCommit)}</b> (브랜치: <code>${esc(info.branch || "main")}</code>)`;
      setApplyBtn.classList.add("hidden");
    }
  }
}

async function checkAppUpdate(force = false, showResultToast = false) {
  const checkBtn = document.getElementById("btnCheckUpdate");
  if (checkBtn && force) {
    checkBtn.disabled = true;
    checkBtn.textContent = "확인 중...";
  }
  try {
    const info = force
      ? await api("/api/update/check", { method: "POST" })
      : await api("/api/update/status");
    if (force) _updateBannerDismissed = false;
    renderUpdateUI(info);
    if (showResultToast) {
      if (info.update_available) {
        showToast(`새 업데이트(${_formatUpdateLabel(info)})가 있습니다!`, 3500);
      } else if (info.error) {
        showToast("업데이트 확인 실패: " + info.error, 4000);
      } else {
        showToast("현재 최신 버전입니다.", 2400);
      }
    }
  } catch (e) {
    if (showResultToast) showToast("업데이트 확인 오류: " + e.message, 4000);
  } finally {
    if (checkBtn && force) {
      checkBtn.disabled = false;
      checkBtn.textContent = "업데이트 확인";
    }
  }
}

function _waitForServerAfterRestart() {
  const titleEl = document.getElementById("updateOverlayTitle");
  const msgEl = document.getElementById("updateOverlayMsg");
  if (titleEl) titleEl.textContent = "앱 재시작 중...";
  if (msgEl) msgEl.textContent = "업데이트가 완료되었습니다. 새 버전을 불러오는 중입니다...";

  let sawDown = false;
  let attempts = 0;
  const maxAttempts = 60;

  setTimeout(() => {
    const poll = setInterval(async () => {
      attempts += 1;
      try {
        const res = await fetch("/api/health", { cache: "no-store" });
        if (res.ok) {
          if (sawDown || attempts >= 4) {
            clearInterval(poll);
            window.location.reload();
          }
        } else {
          sawDown = true;
        }
      } catch (e) {
        sawDown = true;
      }
      if (attempts >= maxAttempts) {
        clearInterval(poll);
        if (msgEl) msgEl.textContent = "재시작에 시간이 걸리고 있습니다. 앱이 자동으로 열리지 않으면 직접 다시 실행해 주세요.";
      }
    }, 1000);
  }, 1500);
}

async function runOneClickUpdate() {
  if (_updateInProgress) return;
  _updateInProgress = true;

  const overlay = document.getElementById("updateOverlay");
  const titleEl = document.getElementById("updateOverlayTitle");
  const msgEl = document.getElementById("updateOverlayMsg");
  const topBtn = document.getElementById("btnTopbarUpdate");
  const setApplyBtn = document.getElementById("btnApplyUpdate");
  if (topBtn) topBtn.disabled = true;
  if (setApplyBtn) setApplyBtn.disabled = true;

  if (overlay) {
    if (titleEl) titleEl.textContent = "업데이트 적용 중";
    if (msgEl) msgEl.textContent = "사용자 DB를 백업하고 최신 버전을 적용하는 중입니다...";
    overlay.classList.remove("hidden");
  }

  try {
    const res = await api("/api/update/apply", { method: "POST" });
    if (res && res.restarting) {
      _waitForServerAfterRestart();
      return;
    }
    if (overlay) overlay.classList.add("hidden");
    _updateInProgress = false;
    if (topBtn) topBtn.disabled = false;
    if (setApplyBtn) setApplyBtn.disabled = false;
    showToast((res && res.message) || "이미 최신 버전입니다.", 3000);
    await checkAppUpdate(false, false);
  } catch (err) {
    if (overlay) overlay.classList.add("hidden");
    _updateInProgress = false;
    if (topBtn) topBtn.disabled = false;
    if (setApplyBtn) setApplyBtn.disabled = false;
    showToast("업데이트 실패: " + err.message, 5500);
  }
}

document.getElementById("btnTopbarUpdate").addEventListener("click", runOneClickUpdate);
document.getElementById("btnCheckUpdate").addEventListener("click", () => checkAppUpdate(true, true));
document.getElementById("btnApplyUpdate").addEventListener("click", runOneClickUpdate);
document.getElementById("metaAppVersion").addEventListener("click", () => {
  switchTab("settings");
  const teamsSubBtn = document.querySelector('#tab-settings .subtab-btn[data-subtab="set-teams"]');
  if (teamsSubBtn) teamsSubBtn.click();
});

function startAutoRefreshLoop() {
  if (_autoPollTimer) clearInterval(_autoPollTimer);
  _autoPollTimer = setInterval(async () => {
    try {
      // Do not interrupt active modals or text editing
      const modalOpen = document.querySelector(".modal-backdrop:not(.hidden)");
      const tag = (document.activeElement && document.activeElement.tagName || "").toUpperCase();
      if (modalOpen || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

      const chk = await api("/api/sync-check");
      if (!chk || !chk.active_save_id) return;
      const sig = chk.signature || "";
      if (!state.lastSyncCheckSig) {
        state.lastSyncCheckSig = sig;
        return;
      }
      if (sig !== state.lastSyncCheckSig) {
        state.lastSyncCheckSig = sig;
        await refreshStatus();
        await loadCurrentTab();
        const c = (state.status && state.status.counts) || {};
        const actDate = c.global_latest_activity_date || c.latest_activity_date || "";
        showToast(`자동 동기화 반영됨${actDate ? ` (인게임 최신: ${actDate})` : ""}`, 2600);
      }
    } catch (e) {
      // silent retry next tick
    }
  }, 10000);
}

async function boot() {
  document.querySelectorAll("select.ctrl-select").forEach(enhanceSelect);
  const [, prefetchedStatus] = await Promise.all([
    initSettingsAndTheme(),
    initSaves(),
  ]);
  await refreshStatus(prefetchedStatus);
  initNavHistory();
  await loadDashboard();
  startAutoRefreshLoop();
  // Non-blocking auto-update check (and periodic re-check every 30 min)
  checkAppUpdate(false, false);
  setInterval(() => checkAppUpdate(true, false), 30 * 60 * 1000);
}

boot().catch((e) => showToast("초기화 오류: " + e.message));
