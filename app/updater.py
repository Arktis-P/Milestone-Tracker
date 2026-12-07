from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import (
    APP_DATA_DIR,
    BACKUP_DIR as CONFIG_BACKUP_DIR,
    BUNDLE_DIR,
    INSTALL_DIR,
    IS_FROZEN,
)

logger = logging.getLogger("tracker.updater")

ROOT_DIR = BUNDLE_DIR
VERSION_FILE = ROOT_DIR / "VERSION"
DATA_DIR = APP_DATA_DIR
BACKUP_DIR = CONFIG_BACKUP_DIR

GITHUB_OWNER = "Arktis-P"
GITHUB_REPO = "Milestone-Tracker"
TARGET_BRANCH = "main"
GITHUB_RELEASES_LATEST_URL = (
    f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
)
GITHUB_REPO_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}"

# Env var that a future console-less native .exe launcher can set so restarts
# re-invoke the native launcher instead of raw python.exe.
LAUNCHER_EXE_ENV = "OOTP_TRACKER_LAUNCHER_EXE"

# Files that hold local runtime state / caches and must never block a git pull
# or be overwritten by an update.
RUNTIME_DATA_PRESERVE = (
    "data/milestone_tracker.db",
    "data/tracker.db",
    "data/tracker.log",
    "data/bat_boot.log",
    "data/unlocalized_names.csv",
    "data/unlocalized_names.json",
)

# Directories/files copied when applying a zipball/release archive update (non-git).
ZIP_UPDATE_TARGETS = (
    "app",
    "web",
    "scripts",
    "assets",
    "run.py",
    "launcher.pyw",
    "requirements.txt",
    "VERSION",
    "readme.md",
    "start_tracker.bat",
)

_check_lock = threading.Lock()
_apply_lock = threading.Lock()
_cached_check: Optional[Dict[str, Any]] = None
_cached_check_ts: float = 0.0
_CACHE_TTL_SECONDS = 300.0

_apply_state: Dict[str, Any] = {
    "status": "idle",  # idle | checking | backing_up | updating | installing_deps | restarting | error
    "message": "",
    "error": None,
    "started_at": None,
}

_shutdown_hook: Optional[Callable[[], None]] = None
_relaunch_args: List[str] = []


def register_shutdown_hook(hook: Callable[[], None], relaunch_args: Optional[List[str]] = None) -> None:
    """Register a graceful shutdown callback from run.py so restarts close Qt/Uvicorn cleanly."""
    global _shutdown_hook, _relaunch_args
    _shutdown_hook = hook
    if relaunch_args is not None:
        _relaunch_args = list(relaunch_args)


def get_apply_state() -> Dict[str, Any]:
    return dict(_apply_state)


def _set_apply_state(status: str, message: str = "", error: Optional[str] = None) -> None:
    _apply_state["status"] = status
    _apply_state["message"] = message
    _apply_state["error"] = error
    if status in ("checking", "backing_up", "updating"):
        if not _apply_state.get("started_at"):
            _apply_state["started_at"] = datetime.now().isoformat(timespec="seconds")
    elif status in ("idle", "error"):
        _apply_state["started_at"] = None


def _no_window_flags() -> int:
    if sys.platform == "win32":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _detached_flags() -> int:
    if sys.platform == "win32":
        return (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    return 0


def get_current_version(root: Path = ROOT_DIR) -> str:
    vf = root / "VERSION"
    if vf.exists():
        try:
            text = vf.read_text(encoding="utf-8").strip()
            if text:
                return text
        except OSError:
            pass
    return "0.1.0.0"


def parse_semver(version_str: str) -> Tuple[int, ...]:
    """Parse a version/tag string like 'v1.2.3' or '0.1.0.4' into a 4-int tuple."""
    cleaned = (version_str or "").strip()
    if cleaned.lower().startswith("v"):
        cleaned = cleaned[1:]
    # Strip prerelease/build metadata for primary numeric comparison
    core = re.split(r"[-+]", cleaned, maxsplit=1)[0]
    parts = [p for p in core.split(".") if p.isdigit()]
    if not parts:
        return (0, 0, 0, 0)
    nums = [int(p) for p in parts[:4]]
    while len(nums) < 4:
        nums.append(0)
    return tuple(nums)


def is_newer_version(candidate: str, current: str) -> bool:
    return parse_semver(candidate) > parse_semver(current)


def _run_subprocess(
    cmd: List[str],
    cwd: Path = ROOT_DIR,
    timeout: float = 20.0,
    strip_output: bool = True,
) -> Tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_no_window_flags(),
            check=False,
        )
        out = proc.stdout.strip() if strip_output else proc.stdout.rstrip("\r\n")
        err = proc.stderr.strip() if strip_output else proc.stderr.rstrip("\r\n")
        return proc.returncode, out, err
    except FileNotFoundError as exc:
        return 127, "", str(exc)
    except subprocess.TimeoutExpired:
        return 124, "", f"Command timed out after {timeout}s: {' '.join(cmd)}"
    except OSError as exc:
        return 1, "", str(exc)


def _is_git_repo(root: Path = ROOT_DIR) -> bool:
    return (root / ".git").exists() and shutil.which("git") is not None


def _is_runtime_or_cache_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/").lstrip("./")
    if "/__pycache__/" in f"/{norm}" or norm.endswith(".pyc") or norm.endswith(".pyo"):
        return True
    if norm in RUNTIME_DATA_PRESERVE:
        return True
    if norm.startswith("data/") and (norm.endswith(".log") or norm.endswith(".db-wal") or norm.endswith(".db-shm")):
        return True
    return False


def _get_git_status_files(root: Path = ROOT_DIR) -> Tuple[List[str], List[str]]:
    """Return (runtime_dirty_files, source_dirty_files) from tracked modified files."""
    rc, out, _ = _run_subprocess(["git", "status", "--porcelain"], cwd=root, timeout=10.0, strip_output=False)
    if rc != 0:
        return [], []
    runtime_dirty: List[str] = []
    source_dirty: List[str] = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        xy = line[:2]
        # Untracked files ('??') won't block ff-only unless colliding; only track modified/staged/deleted
        if xy == "??":
            continue
        path_part = line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip()
        path_part = path_part.strip('"')
        if _is_runtime_or_cache_path(path_part):
            runtime_dirty.append(path_part)
        else:
            source_dirty.append(path_part)
    return runtime_dirty, source_dirty


def _get_git_info(root: Path = ROOT_DIR) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "is_git_repo": False,
        "branch": "",
        "current_commit": "",
        "current_commit_full": "",
        "remote_url": "",
    }
    if not _is_git_repo(root):
        return info
    info["is_git_repo"] = True
    rc, branch, _ = _run_subprocess(["git", "branch", "--show-current"], cwd=root, timeout=5.0)
    if rc == 0:
        info["branch"] = branch
    rc, short_sha, _ = _run_subprocess(["git", "rev-parse", "--short", "HEAD"], cwd=root, timeout=5.0)
    if rc == 0:
        info["current_commit"] = short_sha
    rc, full_sha, _ = _run_subprocess(["git", "rev-parse", "HEAD"], cwd=root, timeout=5.0)
    if rc == 0:
        info["current_commit_full"] = full_sha
    rc, remote_url, _ = _run_subprocess(["git", "remote", "get-url", "origin"], cwd=root, timeout=5.0)
    if rc == 0:
        info["remote_url"] = remote_url
    return info


def _fetch_latest_github_release(timeout: float = 8.0) -> Optional[Dict[str, Any]]:
    """Fetch latest GitHub Release metadata via REST API, with `gh` CLI fallback for private repos."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{GITHUB_REPO}-Updater",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(GITHUB_RELEASES_LATEST_URL, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code not in (401, 403, 404):
            logger.debug("GitHub releases API HTTP error: %s", exc.code)
    except Exception as exc:
        logger.debug("GitHub releases API request failed: %s", exc)

    # Fallback for private repositories when the user has GitHub CLI authenticated
    if shutil.which("gh"):
        rc, out, _ = _run_subprocess(
            ["gh", "api", f"repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"],
            timeout=timeout,
        )
        if rc == 0 and out:
            try:
                data = json.loads(out)
                if isinstance(data, dict) and data.get("tag_name"):
                    return data
            except json.JSONDecodeError:
                pass
    return None


def _check_git_origin_main(root: Path = ROOT_DIR) -> Dict[str, Any]:
    """Fetch origin/main and inspect whether remote main is ahead of HEAD."""
    result: Dict[str, Any] = {
        "ok": False,
        "behind_count": 0,
        "ahead_count": 0,
        "remote_commit": "",
        "remote_commit_full": "",
        "commit_summary": "",
        "commit_date": "",
        "latest_tag": "",
        "error": None,
    }
    rc, _, err = _run_subprocess(
        ["git", "fetch", "origin", TARGET_BRANCH, "--tags", "--quiet"],
        cwd=root,
        timeout=20.0,
    )
    if rc != 0:
        result["error"] = err or "git fetch origin main 실패"
        return result

    rc, remote_full, err = _run_subprocess(
        ["git", "rev-parse", f"origin/{TARGET_BRANCH}"],
        cwd=root,
        timeout=5.0,
    )
    if rc != 0:
        result["error"] = err or f"origin/{TARGET_BRANCH} 참조를 찾을 수 없습니다."
        return result

    result["ok"] = True
    result["remote_commit_full"] = remote_full
    result["remote_commit"] = remote_full[:7]

    rc, counts, _ = _run_subprocess(
        ["git", "rev-list", "--left-right", "--count", f"HEAD...origin/{TARGET_BRANCH}"],
        cwd=root,
        timeout=5.0,
    )
    if rc == 0 and counts:
        parts = counts.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            result["ahead_count"] = int(parts[0])
            result["behind_count"] = int(parts[1])

    rc, msg, _ = _run_subprocess(
        ["git", "log", "-1", "--pretty=%s", f"origin/{TARGET_BRANCH}"],
        cwd=root,
        timeout=5.0,
    )
    if rc == 0:
        result["commit_summary"] = msg

    rc, dt, _ = _run_subprocess(
        ["git", "log", "-1", "--pretty=%cI", f"origin/{TARGET_BRANCH}"],
        cwd=root,
        timeout=5.0,
    )
    if rc == 0:
        result["commit_date"] = dt

    # Check if origin/main has any version tag
    rc, tag_out, _ = _run_subprocess(
        ["git", "tag", "--merged", f"origin/{TARGET_BRANCH}", "--sort=-v:refname"],
        cwd=root,
        timeout=5.0,
    )
    if rc == 0 and tag_out:
        tags = [t.strip() for t in tag_out.splitlines() if t.strip()]
        if tags:
            result["latest_tag"] = tags[0]

    return result


def check_for_updates(force: bool = False, root: Path = ROOT_DIR) -> Dict[str, Any]:
    """Check GitHub Releases and origin/main for updates. Thread-safe with short cache."""
    global _cached_check, _cached_check_ts

    with _check_lock:
        now = time.time()
        if not force and _cached_check is not None and (now - _cached_check_ts) < _CACHE_TTL_SECONDS:
            res = dict(_cached_check)
            res["apply_state"] = get_apply_state()
            return res

        current_version = get_current_version(root)
        git_info = _get_git_info(root)
        is_git = bool(git_info["is_git_repo"])

        status: Dict[str, Any] = {
            "checked_at": datetime.now().isoformat(timespec="seconds"),
            "repo": f"{GITHUB_OWNER}/{GITHUB_REPO}",
            "repo_url": GITHUB_REPO_URL,
            "target_branch": TARGET_BRANCH,
            "current_version": current_version,
            "current_commit": git_info["current_commit"],
            "branch": git_info["branch"],
            "is_git_repo": is_git,
            "update_available": False,
            "latest_version": current_version,
            "latest_commit": git_info["current_commit"],
            "behind_count": 0,
            "ahead_count": 0,
            "source": "none",
            "release_name": "",
            "release_notes": "",
            "release_url": "",
            "published_at": "",
            "commit_summary": "",
            "can_auto_update": True,
            "cannot_update_reason": "",
            "error": None,
            "apply_state": get_apply_state(),
        }

        release = _fetch_latest_github_release()
        git_remote = _check_git_origin_main(root) if is_git else None

        if release:
            tag = str(release.get("tag_name") or "").strip()
            target_commitish = str(release.get("target_commitish") or "").strip()
            # Accept releases targeting main or unspecified
            if tag and (not target_commitish or target_commitish == TARGET_BRANCH or len(target_commitish) == 40):
                status["latest_version"] = tag.lstrip("v") or tag
                status["release_name"] = str(release.get("name") or tag)
                status["release_notes"] = str(release.get("body") or "").strip()
                status["release_url"] = str(release.get("html_url") or "")
                status["published_at"] = str(release.get("published_at") or "")
                if is_newer_version(tag, current_version):
                    status["update_available"] = True
                    status["source"] = "github_release"

        if git_remote is not None:
            if git_remote.get("ok"):
                status["latest_commit"] = git_remote["remote_commit"]
                status["behind_count"] = git_remote["behind_count"]
                status["ahead_count"] = git_remote["ahead_count"]
                status["commit_summary"] = git_remote["commit_summary"]
                if not status["published_at"] and git_remote["commit_date"]:
                    status["published_at"] = git_remote["commit_date"]

                if git_remote["latest_tag"] and not release:
                    tag = git_remote["latest_tag"]
                    if is_newer_version(tag, current_version):
                        status["latest_version"] = tag.lstrip("v") or tag
                        status["release_name"] = tag
                        status["update_available"] = True
                        status["source"] = "git_main"

                if git_remote["behind_count"] > 0:
                    status["update_available"] = True
                    if status["source"] == "none":
                        status["source"] = "git_main"
            else:
                if not release:
                    status["error"] = git_remote.get("error")

        if IS_FROZEN and not is_git:
            if not release:
                status["can_auto_update"] = False
                status["cannot_update_reason"] = "GitHub 릴리즈 정보를 불러올 수 없습니다."
            elif status["update_available"] and not _find_setup_installer_asset(release):
                status["can_auto_update"] = False
                status["cannot_update_reason"] = "최신 릴리즈에 Windows 설치 파일(Setup.exe)이 첨부되어 있지 않습니다."
        elif not is_git and not release:
            status["can_auto_update"] = False
            status["cannot_update_reason"] = "Git 저장소가 아니며 GitHub 릴리즈 정보를 불러올 수 없습니다."
        elif is_git and git_info["branch"] and git_info["branch"] != TARGET_BRANCH:
            status["can_auto_update"] = False
            status["cannot_update_reason"] = (
                f"현재 브랜치가 '{git_info['branch']}'입니다. '{TARGET_BRANCH}' 브랜치에서만 자동 업데이트할 수 있습니다."
            )

        _cached_check = dict(status)
        _cached_check_ts = now
        return status


def _file_sha256(path: Path) -> str:
    if not path.exists():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _backup_user_databases(root: Path = ROOT_DIR) -> Tuple[Optional[Path], Dict[str, Path]]:
    """
    Create a permanent pre-update DB backup in backup/ and temporary snapshots
    of runtime DB files so git checkout/merge can never overwrite user data.
    """
    data_dir = APP_DATA_DIR if (IS_FROZEN and root == ROOT_DIR) else (root / "data")
    backup_dir = CONFIG_BACKUP_DIR if (IS_FROZEN and root == ROOT_DIR) else (root / "backup")
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    db_path = data_dir / "milestone_tracker.db"
    perm_backup: Optional[Path] = None
    if db_path.exists():
        perm_backup = backup_dir / f"pre_update_{ts}_milestone_tracker.db"
        shutil.copy2(db_path, perm_backup)

    snapshots: Dict[str, Path] = {}
    if not (IS_FROZEN and root == ROOT_DIR):
        temp_dir = Path(tempfile.mkdtemp(prefix="ootp_update_preserve_"))
        for rel in RUNTIME_DATA_PRESERVE:
            src = root / rel
            if src.exists() and src.is_file():
                dst = temp_dir / rel.replace("/", "__")
                try:
                    shutil.copy2(src, dst)
                    snapshots[rel] = dst
                except OSError:
                    pass
    return perm_backup, snapshots


def _restore_preserved_files(snapshots: Dict[str, Path], root: Path = ROOT_DIR) -> None:
    temp_dirs = set()
    for rel, snap in snapshots.items():
        temp_dirs.add(snap.parent)
        dst = root / rel
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(snap, dst)
        except OSError as exc:
            logger.warning("Failed to restore preserved file %s: %s", rel, exc)
    for td in temp_dirs:
        shutil.rmtree(td, ignore_errors=True)


def _apply_git_update(root: Path = ROOT_DIR) -> Tuple[bool, str]:
    runtime_dirty, source_dirty = _get_git_status_files(root)
    if source_dirty:
        preview = ", ".join(source_dirty[:5])
        if len(source_dirty) > 5:
            preview += f" 외 {len(source_dirty) - 5}개"
        return False, f"로컬 소스 파일에 커밋되지 않은 변경 사항이 있어 업데이트를 중단했습니다: {preview}"

    rc, _, err = _run_subprocess(
        ["git", "fetch", "origin", TARGET_BRANCH, "--tags", "--quiet"],
        cwd=root,
        timeout=30.0,
    )
    if rc != 0:
        return False, f"원격 저장소 조회(git fetch) 실패: {err}"

    # Clear tracked runtime/pycache modifications so ff-only merge cannot be blocked by them.
    # User DB files were already snapshotted and will be restored immediately after merge.
    if runtime_dirty:
        _run_subprocess(["git", "checkout", "--", *runtime_dirty], cwd=root, timeout=15.0)

    rc, out, err = _run_subprocess(
        ["git", "merge", "--ff-only", f"origin/{TARGET_BRANCH}"],
        cwd=root,
        timeout=30.0,
    )
    if rc != 0:
        return False, f"업데이트 병합(git merge --ff-only) 실패: {err or out}"

    return True, out or "Updated via git merge --ff-only"


def _apply_zip_release_update(release: Dict[str, Any], root: Path = ROOT_DIR) -> Tuple[bool, str]:
    zip_url = ""
    for asset in release.get("assets") or []:
        name = str(asset.get("name") or "").lower()
        if name.endswith(".zip"):
            zip_url = str(asset.get("browser_download_url") or "")
            break
    if not zip_url:
        zip_url = str(release.get("zipball_url") or "")
    if not zip_url:
        return False, "릴리즈에서 다운로드 가능한 ZIP 패키지를 찾지 못했습니다."

    headers = {"User-Agent": f"{GITHUB_REPO}-Updater"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if token:
        headers["Authorization"] = f"Bearer {token}"

    tmp_dir = Path(tempfile.mkdtemp(prefix="ootp_release_zip_"))
    try:
        zip_path = tmp_dir / "release.zip"
        req = urllib.request.Request(zip_url, headers=headers)
        with urllib.request.urlopen(req, timeout=60.0) as resp, zip_path.open("wb") as out_f:
            shutil.copyfileobj(resp, out_f)

        extract_dir = tmp_dir / "extracted"
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract_dir)

        # GitHub zipball wraps contents in a single top-level folder
        children = [p for p in extract_dir.iterdir()]
        src_root = children[0] if len(children) == 1 and children[0].is_dir() else extract_dir

        for target in ZIP_UPDATE_TARGETS:
            src_item = src_root / target
            if not src_item.exists():
                continue
            dst_item = root / target
            if src_item.is_dir():
                shutil.copytree(src_item, dst_item, dirs_exist_ok=True)
            else:
                shutil.copy2(src_item, dst_item)

        # Also update runtime localization dictionaries if present in release
        curated_src = src_root / "data" / "curated_localization.json"
        if curated_src.exists():
            (root / "data").mkdir(parents=True, exist_ok=True)
            shutil.copy2(curated_src, root / "data" / "curated_localization.json")

        ootp_ref_src = src_root / "data" / "ootp_ref"
        if ootp_ref_src.is_dir():
            ootp_ref_dst = root / "data" / "ootp_ref"
            ootp_ref_dst.mkdir(parents=True, exist_ok=True)
            for ref_file in ootp_ref_src.glob("*.json"):
                shutil.copy2(ref_file, ootp_ref_dst / ref_file.name)

        return True, f"Release {release.get('tag_name', '')} extracted"
    except Exception as exc:
        return False, f"릴리즈 패키지 적용 실패: {exc}"
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _find_setup_installer_asset(release: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Find a Windows Setup .exe asset in a GitHub release payload."""
    assets = release.get("assets") or []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").lower()
        if name.endswith(".exe") and ("setup" in name or "installer" in name):
            return asset
    return None


def _download_release_asset(asset: Dict[str, Any], dest_path: Path) -> None:
    """Download a GitHub release asset (supports both public and token-authenticated private repos)."""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if token and asset.get("url"):
        url = str(asset["url"])
        headers = {
            "Accept": "application/octet-stream",
            "User-Agent": "OOTP27-Milestone-Tracker",
            "Authorization": f"Bearer {token}",
        }
    else:
        url = str(asset.get("browser_download_url") or asset.get("url") or "")
        headers = {
            "Accept": "application/octet-stream",
            "User-Agent": "OOTP27-Milestone-Tracker",
        }
    if not url:
        raise RuntimeError("릴리즈 설치 파일 다운로드 URL을 찾을 수 없습니다.")

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=180) as resp:
        with open(dest_path, "wb") as out_f:
            shutil.copyfileobj(resp, out_f)


def _spawn_installer_update_helper(
    parent_pid: int,
    installer_path: Path,
    install_dir: Path,
    exe_name: str = "Milestone Tracker.exe",
) -> None:
    """Spawn a detached .cmd script that waits for exit, runs Inno Setup silently, and relaunches."""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    cmd_path = Path(tempfile.gettempdir()) / f"ootp_tracker_update_{ts}.cmd"
    exe_path = install_dir / exe_name
    script = (
        "@echo off\r\n"
        "setlocal\r\n"
        ":waitloop\r\n"
        f'tasklist /FI "PID eq {parent_pid}" 2>NUL | find /I "{parent_pid}" >NUL\r\n'
        "if not errorlevel 1 (\r\n"
        "  timeout /t 1 /nobreak >NUL\r\n"
        "  goto waitloop\r\n"
        ")\r\n"
        "timeout /t 1 /nobreak >NUL\r\n"
        f'"{installer_path}" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /FORCECLOSEAPPLICATIONS /DIR="{install_dir}"\r\n'
        f'if exist "{exe_path}" start "" "{exe_path}"\r\n'
        f'del /q "{installer_path}" 2>NUL\r\n'
        'del /q "%~f0" 2>NUL\r\n'
    )
    cmd_path.write_text(script, encoding="mbcs", errors="replace")
    subprocess.Popen(
        ["cmd.exe", "/c", str(cmd_path)],
        cwd=str(tempfile.gettempdir()),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=_detached_flags(),
        close_fds=True,
    )


def _trigger_shutdown_after_delay(delay_seconds: float = 0.7) -> None:
    def _shutdown() -> None:
        time.sleep(delay_seconds)
        try:
            if _shutdown_hook is not None:
                _shutdown_hook()
        except Exception as exc:
            logger.error("Shutdown hook error during restart: %s", exc)
        time.sleep(3.5)
        os._exit(0)

    threading.Thread(target=_shutdown, daemon=True, name="updater-restart").start()


def build_relaunch_command(root: Path = ROOT_DIR) -> List[str]:
    """Determine the command used to start the app again after update."""
    launcher_exe = os.environ.get(LAUNCHER_EXE_ENV, "").strip()
    if launcher_exe and Path(launcher_exe).exists():
        return [launcher_exe]

    if getattr(sys, "frozen", False):
        return [sys.executable, *_relaunch_args]

    args = list(_relaunch_args)
    if "--browser" in args and "--restarted" not in args:
        args.append("--restarted")
    return [sys.executable, str(root / "run.py"), *args]


def _spawn_restart_helper(parent_pid: int, relaunch_cmd: List[str], root: Path = ROOT_DIR) -> None:
    """
    Spawn a detached Python helper that waits for `parent_pid` to exit
    (freeing port 8765 and SQLite locks) and then launches the updated app.
    """
    helper_code = r"""
import json, os, subprocess, sys, time

parent_pid = int(sys.argv[1])
cwd = sys.argv[2]
cmd = json.loads(sys.argv[3])

def is_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return False
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False

deadline = time.time() + 15.0
while time.time() < deadline:
    if not is_alive(parent_pid):
        break
    time.sleep(0.2)

time.sleep(0.5)

flags = 0
if sys.platform == "win32":
    flags = (
        getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    )
    if cmd and str(cmd[0]).lower().endswith(("pythonw.exe", ".exe")):
        flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)

subprocess.Popen(
    cmd,
    cwd=cwd,
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    creationflags=flags,
    close_fds=True,
)
"""
    subprocess.Popen(
        [sys.executable, "-c", helper_code, str(parent_pid), str(root), json.dumps(relaunch_cmd)],
        cwd=str(root),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=_detached_flags(),
        close_fds=True,
    )


def schedule_app_restart(delay_seconds: float = 0.7, root: Path = ROOT_DIR) -> None:
    """Spawn the detached restart helper and gracefully shut down the current app."""
    relaunch_cmd = build_relaunch_command(root)
    parent_pid = os.getpid()
    logger.info("Scheduling app restart: pid=%s cmd=%s", parent_pid, relaunch_cmd)
    _spawn_restart_helper(parent_pid, relaunch_cmd, root=root)

    def _shutdown() -> None:
        time.sleep(delay_seconds)
        try:
            if _shutdown_hook is not None:
                _shutdown_hook()
        except Exception as exc:
            logger.error("Shutdown hook error during restart: %s", exc)
        # Hard fallback in case uvicorn or a background thread lingers
        time.sleep(3.5)
        os._exit(0)

    threading.Thread(target=_shutdown, daemon=True, name="updater-restart").start()


def apply_update_and_restart(root: Path = ROOT_DIR, restart: bool = True) -> Dict[str, Any]:
    """
    One-click update:
      1. Verify update availability
      2. Back up user SQLite DB and runtime files
      3. Pull latest origin/main (or extract GitHub release zip)
      4. Restore preserved user DB files
      5. Reinstall requirements.txt if changed
      6. Schedule detached app restart
    """
    global _cached_check, _cached_check_ts

    if not _apply_lock.acquire(blocking=False):
        return {
            "ok": False,
            "restarting": False,
            "message": "이미 업데이트가 진행 중입니다.",
            "apply_state": get_apply_state(),
        }

    snapshots: Dict[str, Path] = {}
    try:
        _set_apply_state("checking", "최신 릴리즈 확인 중...")
        prev_version = get_current_version(root)
        prev_commit = _get_git_info(root).get("current_commit", "")
        status = check_for_updates(force=True, root=root)

        if not status.get("can_auto_update"):
            reason = status.get("cannot_update_reason") or "자동 업데이트를 실행할 수 없는 환경입니다."
            _set_apply_state("error", reason, error=reason)
            return {"ok": False, "restarting": False, "message": reason, "apply_state": get_apply_state()}

        if not status.get("update_available"):
            _set_apply_state("idle", "이미 최신 버전입니다.")
            return {
                "ok": True,
                "restarting": False,
                "updated": False,
                "message": "이미 최신 버전입니다.",
                "current_version": prev_version,
                "apply_state": get_apply_state(),
            }

        _set_apply_state("backing_up", "사용자 데이터 백업 중...")
        perm_backup, snapshots = _backup_user_databases(root)
        req_path = root / "requirements.txt"
        req_hash_before = _file_sha256(req_path)

        _set_apply_state("updating", "최신 버전 내려받는 중...")
        if IS_FROZEN and not _is_git_repo(root):
            release = _fetch_latest_github_release()
            asset = _find_setup_installer_asset(release) if release else None
            if not release or not asset:
                msg = "최신 릴리즈에서 Windows 설치 파일(Setup.exe)을 찾을 수 없습니다."
                _set_apply_state("error", msg, error=msg)
                return {"ok": False, "restarting": False, "message": msg, "apply_state": get_apply_state()}

            dl_dir = Path(tempfile.mkdtemp(prefix="ootp_tracker_setup_"))
            installer_path = dl_dir / str(asset.get("name") or "Milestone-Tracker-Setup.exe")
            _download_release_asset(asset, installer_path)

            new_version = str(release.get("tag_name") or "").lstrip("v") or status.get("latest_version", "")
            _cached_check = None
            _cached_check_ts = 0.0

            if restart:
                _set_apply_state("restarting", "설치 패키지를 적용하고 앱을 재시작하는 중입니다...")
                _spawn_installer_update_helper(
                    parent_pid=os.getpid(),
                    installer_path=installer_path,
                    install_dir=INSTALL_DIR,
                )
                _trigger_shutdown_after_delay(delay_seconds=0.7)
            else:
                _set_apply_state("idle", "설치 파일 다운로드가 완료되었습니다.")

            return {
                "ok": True,
                "updated": True,
                "restarting": restart,
                "previous_version": prev_version,
                "new_version": new_version,
                "previous_commit": "",
                "new_commit": "",
                "backup_path": str(perm_backup) if perm_backup else "",
                "detail": f"Installer downloaded: {installer_path.name}",
                "message": "최신 설치 파일을 적용하고 앱을 재시작합니다." if restart else "설치 파일 다운로드 완료.",
                "apply_state": get_apply_state(),
            }

        if _is_git_repo(root):
            ok, detail = _apply_git_update(root)
        else:
            release = _fetch_latest_github_release()
            if not release:
                ok, detail = False, "GitHub 릴리즈 정보를 불러올 수 없습니다."
            else:
                ok, detail = _apply_zip_release_update(release, root)

        # Always restore preserved user DB files before returning or restarting
        if snapshots:
            _restore_preserved_files(snapshots, root)
            snapshots = {}

        if not ok:
            _set_apply_state("error", detail, error=detail)
            return {"ok": False, "restarting": False, "message": detail, "apply_state": get_apply_state()}

        req_hash_after = _file_sha256(req_path)
        if req_hash_after and req_hash_after != req_hash_before:
            _set_apply_state("installing_deps", "변경된 패키지 설치 중...")
            rc, _, err = _run_subprocess(
                [sys.executable, "-m", "pip", "install", "-r", str(req_path), "--quiet"],
                cwd=root,
                timeout=120.0,
            )
            if rc != 0:
                logger.warning("pip install warning after update: %s", err)

        new_version = get_current_version(root)
        new_commit = _get_git_info(root).get("current_commit", "")

        # Invalidate cache so next boot/check sees fresh state
        _cached_check = None
        _cached_check_ts = 0.0

        if restart:
            _set_apply_state("restarting", "업데이트 완료! 앱을 재시작하는 중입니다...")
            schedule_app_restart(delay_seconds=0.7, root=root)
        else:
            _set_apply_state("idle", "업데이트가 완료되었습니다.")

        return {
            "ok": True,
            "updated": True,
            "restarting": restart,
            "previous_version": prev_version,
            "new_version": new_version,
            "previous_commit": prev_commit,
            "new_commit": new_commit,
            "backup_path": str(perm_backup) if perm_backup else "",
            "detail": detail,
            "message": "업데이트가 완료되었습니다. 앱을 재시작합니다." if restart else "업데이트가 완료되었습니다.",
            "apply_state": get_apply_state(),
        }
    except Exception as exc:
        if snapshots:
            _restore_preserved_files(snapshots, root)
        msg = f"업데이트 중 예기치 않은 오류가 발생했습니다: {exc}"
        logger.exception("Auto-update failed")
        _set_apply_state("error", msg, error=str(exc))
        return {"ok": False, "restarting": False, "message": msg, "apply_state": get_apply_state()}
    finally:
        _apply_lock.release()
