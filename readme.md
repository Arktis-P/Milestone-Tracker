<p align="center">
  <img src="assets/launcher/img_title.png" alt="OOTP 27 Milestone Tracker" width="540" />
</p>

<h1 align="center">OOTP 27 Milestone Tracker</h1>

<p align="center">
  Out of the Park Baseball (OOTP) 27 세이브 폴더(<code>.lg</code>)를 실시간 감시하여<br />
  <b>커스텀 마일스톤 · 경기 진기록 · 카운트다운 · 시즌 연감 · 리그 연대기</b>를 로컬 SQLite DB에 영구 아카이빙하는 데스크톱 트래커입니다.
</p>

---

## 목차

1. [주요 특징](#주요-특징)
2. [설치 및 실행 방법](#설치-및-실행-방법)
3. [OOTP 27 게임 설정 가이드 (최초 1회)](#ootp-27-게임-설정-가이드-최초-1회)
4. [화면별 사용 안내](#화면별-사용-안내)
   - [대시보드](#1-대시보드)
   - [마일스톤 · 카운트다운 · 프리시즌 예측](#2-마일스톤--카운트다운--프리시즌-예측)
   - [선수 DB](#3-선수-db)
   - [시즌 연감](#4-시즌-연감)
   - [리그 연대기](#5-리그-연대기)
   - [설정 (마일스톤 기준 · 한글 표기 · 세이브/리그/팀 · 자동 업데이트)](#6-설정)
5. [자동 업데이트 사용법](#자동-업데이트-사용법)
6. [Windows 빌드 및 버전 규칙 (개발자용)](#windows-빌드-및-버전-규칙-개발자용)
7. [데이터 보존 및 문제 해결](#데이터-보존-및-문제-해결)

---

## 주요 특징

- **실시간 자동 추적**: OOTP가 경기 진행 시 생성하는 `news/html/box_scores/`와 `messages/` 폴더를 실시간 감시(`watchdog`)하여 별도 Export 없이도 증분 파싱합니다.
- **통산 기준선 · 시즌 스탯 검증**: 게임 내 `import_export` 스탯 파일을 불러와 과거 커리어 통산 스탯을 기준선으로 반영하고 시즌 기록을 교차 검증합니다.
- **신생팀(Expansion Team) · 다중 리그 지원**: MLB·KBO 등 세이브의 리그와 팀을 동적으로 인식하며, 신생팀도 자동 추적하거나 개막 전 사전 등록할 수 있습니다.
- **은퇴 후에도 유지되는 영구 아카이브**: 트레이드, FA/계약, 부상, 수상, 우승, 은퇴 및 시즌·포스트시즌 커리어 기록을 로컬 SQLite DB에 영구 보관합니다.
- **한글 표기(로컬라이제이션) 지원**: 선수명·팀명 한글 표기 사전을 내장하며, 앱 내에서 직접 수정하거나 CSV/JSON으로 일괄 등록할 수 있습니다.
- **콘솔창 없는 Windows 런처 & 원클릭 자동 업데이트**: `Milestone Tracker.exe` 더블클릭만으로 스플래시 화면을 거쳐 데스크톱 앱이 실행되며, `main` 브랜치 최신 버전 확인 및 자동 재시작 업데이트를 지원합니다.

---

## 설치 및 실행 방법

### 방법 A. 일반 사용자 (Python 설치 불필요 · 권장)

1. GitHub Releases에서 **`Milestone-Tracker-Setup.exe`** 파일을 내려받아 실행합니다.
2. 설치 마법사 안내에 따라 설치하면 바탕화면과 시작 메뉴에 **`Milestone Tracker`** 아이콘이 생성됩니다. (관리자 권한 불필요)
3. **`Milestone Tracker`**를 실행하면 콘솔창 없이 스플래시 화면을 거쳐 데스크톱 앱이 바로 열립니다.
   - 사용자 DB(`milestone_tracker.db`)와 백업은 `%LOCALAPPDATA%\MilestoneTracker\`에 분리 보관되어, 새 버전으로 업데이트하거나 재설치해도 데이터가 안전하게 유지됩니다.

### 방법 B. 개발자 / 소스 코드로 직접 실행

- **요구 사항**: Windows 10/11 (64-bit), Python 3.10+

```powershell
git clone https://github.com/Arktis-P/Milestone-Tracker.git
cd Milestone-Tracker

# 필수 패키지 및 데스크톱 앱 엔진 설치
pip install -r requirements.txt
pip install PyQt6 PyQt6-WebEngine
```

- **실행**:
  - 프로젝트 폴더의 **`Milestone Tracker.exe`** 더블클릭 (콘솔창 없이 스플래시 → 앱 실행)
  - 또는 터미널 실행: `python run.py` (데스크톱 창) / `python run.py --browser` (웹 브라우저)

> **Tip**: 실행 후 상단 바에서 **세이브(`.lg`) → 리그 → 내 팀**을 선택하고, 조회 범위(`내 팀` / `리그 전체`)와 테마(`다크` / `라이트`)를 취향에 맞게 전환할 수 있습니다.

---

## OOTP 27 게임 설정 가이드 (최초 1회)

앱 상단의 **`ⓘ 안내`** 버튼 또는 **`설정 → 안내 (게임 설정 가이드)`** 탭에서도 언제든 동일한 가이드를 확인할 수 있습니다.

### 1단계. 박스스코어 및 게임 로그 자동 저장 켜기

트래커가 경기 기록과 리그 뉴스를 실시간으로 읽어오려면 OOTP 27에서 박스스코어와 로그 저장 옵션이 활성화되어 있어야 합니다.

1. OOTP 27 상단 **`GAME`** 메뉴에서 **`Game Settings`**를 엽니다.
2. **`AUTO-SAVE & LOG SETTINGS`** 항목에서 박스스코어(`Box Scores`) 및 게임 로그 저장을 활성화합니다.

| 1. GAME 메뉴 → Game Settings | 2. AUTO-SAVE & LOG SETTINGS |
| :---: | :---: |
| ![GAME 메뉴](web/assets/guide/guide_1_game_menu.png) | ![Game Settings](web/assets/guide/guide_2_game_settings.png) |

### 2단계. 통산 기준선 및 시즌 스탯 Export (권장)

이미 진행 중인 세이브의 과거 통산 기록을 정확히 반영하거나 시즌 종료 후 최종 기록을 검증하려면 OOTP에서 스탯 파일을 Export한 뒤 앱 상단의 **`스탯 파일 갱신`** 버튼을 누르세요.

1. 리그 메뉴에서 **`League Settings`**를 엽니다.
2. **`IMPORT / EXPORT FUNCTIONS`**에서 **`EXPORT MLB ROSTERS`** 및 **`EXPORT PLAYER STATS`**를 실행합니다.
3. 트래커 앱 상단의 **`스탯 파일 갱신`** 버튼을 클릭하면 `import_export` 폴더의 최신 `.txt` 파일이 자동으로 반영됩니다.

| 3. 리그 메뉴 → League Settings | 4. IMPORT / EXPORT FUNCTIONS |
| :---: | :---: |
| ![League Settings](web/assets/guide/guide_3_league_menu.png) | ![Export Stats](web/assets/guide/guide_4_export_stats.png) |

---

## 화면별 사용 안내

### 1. 대시보드

세이브의 핵심 지표와 임박한 기록을 한눈에 확인하는 메인 화면입니다.

![대시보드](docs/screenshots/01_dashboard.png)

- **상단 유틸리티 바**: 세이브·리그·내 팀 선택, 조회 범위(`내 팀` / `리그 전체`), 실시간 감시 상태(`감시 중`), 수동 `동기화`, `스탯 파일 갱신`, `안내`, `다크/라이트` 테마 전환을 제공합니다.
- **KPI 스트립**: 추적 경기 수, 통산·시즌 마일스톤 수, 경기 진기록 수, 리그 연대기, 등록 선수 현황을 요약합니다.
- **임박한 마일스톤 레이스**: 현재 페이스 기준으로 달성이 임박한 통산·주요 시즌 마일스톤 TOP 9과 예상 달성 시점을 표시합니다.
- **현재 진행 중인 연속 기록 (HOT STREAKS)**: 연속 경기 안타, 연속 세이브, 연속 홀드 등 현재 진행 중인 스트릭을 추적합니다.
- **최근 달성 마일스톤 / 최근 구단·리그 이력**: 최근 달성된 기록과 수상·트레이드·FA·은퇴 소식을 최신순으로 보여줍니다.

---

### 2. 마일스톤 · 카운트다운 · 프리시즌 예측

달성 완료된 모든 마일스톤을 필터링·편집하고, 앞으로 달성할 기록을 추적합니다.

![마일스톤 목록](docs/screenshots/02_milestones.png)

- **다중 필터**: 시즌, 구분(`통산` / `시즌` / `연속` / `포스트시즌` / `경기` / `이력`), 대상(`타자` / `투수` / `팀`), 등급(`Legendary` / `Epic` / `Rare` / `Common`) 조합과 키워드 검색을 지원합니다.
- **인라인 편집 & 수동 기록 추가**: 테이블 셀을 더블클릭하거나 `F2` / `Enter`로 바로 수정할 수 있으며, `+ 기록 추가` 버튼으로 누락된 기록을 직접 추가할 수 있습니다.
- **카운트다운 & 프리시즌 예측**: 목표 마일스톤별 현재치·잔여치·진행률 바와 페이스 기반 예상 달성일을 제공합니다.

![카운트다운](docs/screenshots/03_countdown.png)

---

### 3. 선수 DB

현역·은퇴 선수의 커리어 통산 기록과 타임라인을 영구 열람합니다.

![선수 DB](docs/screenshots/04_players.png)

- 한글/영문 선수명 및 팀명 통합 검색과 **`은퇴 선수만`** 필터를 지원합니다.
- 좌측 목록에서 선수를 선택하면 우측 패널에 **정규시즌 / 포스트시즌 연도별 스탯**, 달성 마일스톤, 커리어 이력(수상·트레이드·FA·은퇴 등)이 표시됩니다.

---

### 4. 시즌 연감

여러 시즌에 걸친 리그의 주요 역사를 카테고리별 매트릭스 표로 한눈에 정리합니다.

![시즌 연감](docs/screenshots/05_almanac.png)

- **카테고리**: `주요 개인상 (MVP·사이영·신인왕)` · `우승 · 포스트시즌` · `올스타` · `타격 타이틀` · `투수 타이틀` · `포지션별 수상` · `진기록 · 클럽`
- 명예의 전당(HOF) 헌액자까지 시즌별로 함께 정리되며, 선수 이름을 클릭하면 해당 선수의 상세 레코드로 바로 이동합니다.

---

### 5. 리그 연대기

OOTP가 생성한 전체 리그 뉴스와 이벤트 원문을 분류별로 검색하고 열람합니다.

![리그 연대기](docs/screenshots/06_events.png)

- `트레이드` · `수상` · `부상` · `FA / 계약` · `우승 / PS` · `마일스톤` · `은퇴` 칩 필터와 키워드 검색을 지원합니다.
- 좌측 목록에서 항목을 클릭하면 우측 패널에서 전체 기사 원문을 확인할 수 있습니다.

---

### 6. 설정

#### 6-1. 마일스톤 기준 · 표시

![마일스톤 기준 설정](docs/screenshots/07_settings_rules.png)

- **구간 일괄 생성기**: 시작값·간격·최대값을 입력하면 `Common → Rare → Epic → Legendary` 등급이 자동 배정된 규칙을 한 번에 생성합니다.
- **표시 / 숨김 토글**: 각 항목의 체크박스로 화면 표시 여부를 즉시 전환할 수 있습니다. 숨김 처리해도 내부 DB에는 계속 기록되므로 언제든 다시 켤 수 있습니다.

#### 6-2. 한글 표기 (로컬라이제이션)

- `앱 전체 한글 표기` 토글로 한글/영문 표기를 즉시 전환합니다.
- 공식 사전(`data/curated_localization.json`)과 세이브 내 미등록 신규 이름을 조회·수정할 수 있으며, `미등록 CSV 내보내기` 및 `CSV · JSON 일괄 등록` 기능을 제공합니다.

#### 6-3. 세이브 · 리그 · 팀 관리 · 크래시 복구

![세이브 리그 팀 및 업데이트 설정](docs/screenshots/08_settings_update.png)

- **앱 버전 · 자동 업데이트 (`main`)**: 현재 버전 확인, 수동 업데이트 확인, 원클릭 업데이트 및 재시작을 실행합니다.
- **OOTP 세이브 폴더 위치**: 기본 경로 외 다른 위치에 세이브가 있는 경우 폴더를 지정할 수 있습니다.
- **크래시 · 롤백 시점 복구**: OOTP 강제 종료 등으로 세이브가 이전 날짜로 되돌아간 경우, `world.dat` 기준일에 맞춰 미래 경기·마일스톤을 정리하고 이전 타임라인의 유령 파일 재유입을 차단합니다.
- **추적 리그 / 감지된 팀 DB**: 마이너·퓨처스 등 불필요한 리그를 제외하거나, 개막 전 신생팀을 사전 등록해 `내 팀`으로 지정할 수 있습니다.

---

## 자동 업데이트 사용법

1. **자동 확인**: 앱을 실행하면 백그라운드에서 GitHub `main` 브랜치의 최신 릴리즈 및 커밋을 자동으로 확인합니다.
2. **새 버전 알림**: 업데이트가 감지되면 **상단 우측 `↑ 업데이트` 버튼**과 **대시보드 상단 업데이트 배너**가 자동으로 나타납니다.
3. **수동 확인 위치**: 평소에는 **`SYSTEM → 설정 → 세이브 · 리그 · 팀 관리 → 앱 버전 · 자동 업데이트`** 패널의 **`업데이트 확인`** 버튼을 사용하거나, 좌측 사이드바 최하단의 **`앱 버전`**을 클릭해 바로 이동할 수 있습니다.
4. **원클릭 업데이트 & 안전 백업**: **`지금 업데이트 및 재시작`**을 누르면
   - 로컬 DB(`data/milestone_tracker.db`)를 `backup/` 폴더에 자동 백업한 뒤 안전하게 보존하며,
   - 최신 코드를 적용하고 필요한 패키지를 갱신한 뒤,
   - 앱을 자동으로 재시작하고 화면을 다시 연결합니다.

---

## Windows 빌드 및 버전 규칙 (개발자용)

### 빌드 명령어

```cmd
:: 1) Python 미설치 PC용 설치 파일 빌드 (release\Milestone-Tracker-Setup.exe)
build-installer.cmd          :: BUILD 번호 자동 +1 (예: 0.1.0.1 → 0.1.0.2)
build-installer.cmd --patch  :: PATCH +1 (예: 0.1.0.2 → 0.1.1.1)
build-installer.cmd --minor  :: MINOR +1 (예: 0.1.1.1 → 0.2.0.1)
build-installer.cmd --major  :: MAJOR +1 (예: 0.2.0.1 → 1.0.0.1)

:: 2) 개발 환경용 경량 네이티브 런처만 빌드 (Milestone Tracker.exe)
build-windows.cmd
```

### 버전 규칙

- 버전 형식은 **`MAJOR.MINOR.PATCH.BUILD`** (`VERSION` 파일 기준)이며, 빌드 스크립트를 실행할 때마다 빌드 숫자가 자동으로 증가합니다.
- 새 버전은 앱 내부(`VERSION`, 스플래시 화면, 사이드바/설정 버전 표시, `/api/health`)와 EXE/Setup 파일의 속성 메타데이터(`FileVersion`, `ProductVersion`)에만 반영되며, **외부 실행 파일명은 항상 `Milestone Tracker.exe`, 설치 파일명은 `Milestone-Tracker-Setup.exe`로 고정**됩니다.
- `build-installer.cmd`는 `버전 증가 → 단위 테스트 → PyInstaller 독립 번들 빌드 → 번들 EXE 스모크 테스트 → Inno Setup 설치 파일 생성`의 5단계를 자동으로 검증합니다.

---

## 데이터 보존 및 문제 해결

- **사용자 데이터 위치**:
  - 설치판(`Setup.exe` 설치): `%LOCALAPPDATA%\MilestoneTracker\data\milestone_tracker.db` (백업: `%LOCALAPPDATA%\MilestoneTracker\backup\`)
  - 소스 직접 실행: 프로젝트 폴더 내 `data\milestone_tracker.db` (백업: `backup\`)
- **실행 로그 확인**:
  - 백엔드/앱 로그: `data\tracker.log` (설치판은 `%LOCALAPPDATA%\MilestoneTracker\data\tracker.log`)
  - 개발 런처 로그: `data\launcher.log`
- **세이브가 꼬였을 때**: OOTP 크래시로 세이브 날짜가 과거로 돌아갔다면 **`설정 → 세이브 · 리그 · 팀 관리 → 크래시 · 롤백 시점 복구`**에서 `world.dat` 저장일 기준으로 DB를 안전하게 정리할 수 있습니다.
