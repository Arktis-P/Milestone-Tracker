from __future__ import annotations

import ctypes
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

APP_NAME = "OOTP 27 Milestone Tracker"
APP_USER_MODEL_ID = "ArktisP.OOTP27MilestoneTracker"
READY_FILE_ENV = "OOTP_TRACKER_READY_FILE"
HEALTH_URL = "http://127.0.0.1:8765/api/health"

WINDOW_WIDTH = 540
WINDOW_HEIGHT = 412
WINDOW_HEIGHT_ERROR = 472

BG_NAVY = "#0c1c33"
BG_TRACK = "#1b304d"
FG_CREAM = "#f4f1ea"
FG_MUTED = "#9db1cc"
ACCENT_RED = "#d93b48"
ACCENT_GREEN = "#3fb97a"

CORE_IMPORT_CHECK = "import fastapi, uvicorn, watchdog"


class LauncherError(RuntimeError):
    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


def repo_root() -> Path:
    return Path(__file__).resolve().parent


def data_dir() -> Path:
    path = repo_root() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def launcher_log_path() -> Path:
    return data_dir() / "launcher.log"


def configure_logging() -> tuple[logging.Logger, Path]:
    path = launcher_log_path()
    run_id = uuid.uuid4().hex[:10]
    logger = logging.getLogger("milestone_tracker.launcher")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    for old in tuple(logger.handlers):
        logger.removeHandler(old)
        try:
            old.close()
        except Exception:
            pass

    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")

    class _RunFilter(logging.Filter):
        def filter(self, record: logging.LogRecord) -> bool:
            record.run_id = run_id
            return True

    handler.addFilter(_RunFilter())
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s [%(levelname)s] run=%(run_id)s %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
    )
    logger.addHandler(handler)
    return logger, path


def enable_windows_desktop_polish(logger: logging.Logger) -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception as exc:
        logger.debug("DPI awareness setup skipped: %s", exc)
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception as exc:
        logger.debug("AppUserModelID setup skipped: %s", exc)


def native_error(title: str, message: str) -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.MessageBoxW(None, message, title, 0x10)
    except Exception:
        pass


def command_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def detached_app_flags() -> int:
    if sys.platform != "win32":
        return 0
    return (
        getattr(subprocess, "DETACHED_PROCESS", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    )


def resolve_python_executables(root: Path) -> tuple[str, str]:
    """Return (python_cli_exe, python_windowed_exe) preferring local .venv."""
    venv_cli = root / ".venv" / "Scripts" / "python.exe"
    venv_win = root / ".venv" / "Scripts" / "pythonw.exe"
    if venv_cli.exists():
        return str(venv_cli), str(venv_win if venv_win.exists() else venv_cli)

    cur = Path(sys.executable)
    if cur.name.lower() == "pythonw.exe":
        cli = cur.with_name("python.exe")
        return str(cli if cli.exists() else cur), str(cur)
    win = cur.with_name("pythonw.exe")
    return str(cur), str(win if win.exists() else cur)


def run_quiet_command(logger: logging.Logger, command: list[str], label: str) -> int:
    logger.info("command.start label=%s cmd=%s", label, subprocess.list2cmdline(command))
    try:
        result = subprocess.run(
            command,
            cwd=str(repo_root()),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=command_flags(),
            check=False,
        )
    except OSError as exc:
        logger.exception("command.spawn_failed label=%s", label)
        raise LauncherError(f"{label} 실행에 실패했습니다.", str(exc)) from exc

    for line in result.stdout.splitlines():
        if line.strip():
            logger.info("command.output label=%s %s", label, line.rstrip())
    logger.info("command.end label=%s rc=%s", label, result.returncode)
    return result.returncode


def is_server_ready(timeout: float = 0.8) -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def get_version_string(root: Path) -> str:
    vf = root / "VERSION"
    if vf.exists():
        try:
            ver = vf.read_text(encoding="utf-8").strip()
            if ver:
                return f"v{ver}"
        except OSError:
            pass
    return ""


class SplashLauncherWindow:
    def __init__(
        self,
        root,
        tk,
        ttk,
        logger: logging.Logger,
        log_path: Path,
        *,
        auto_start: bool = True,
    ) -> None:
        self.root = root
        self.tk = tk
        self.ttk = ttk
        self.logger = logger
        self.log_path = log_path
        self.events: queue.Queue[tuple] = queue.Queue()
        self.app_process: subprocess.Popen | None = None
        self.ready_path: Path | None = None
        self.can_close = False
        self.failed = False

        root.title(APP_NAME)
        root.configure(bg=BG_NAVY)
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.on_close_request)

        self.apply_icon()
        self.configure_style()
        self.build_ui()
        self.center(WINDOW_WIDTH, WINDOW_HEIGHT)
        self.set_status("실행 환경 확인 중...", 8)

        if auto_start:
            root.after(50, self.drain_events)
            root.after(120, self.start_worker)

    def apply_icon(self) -> None:
        ico = repo_root() / "assets" / "app" / "milestone_tracker_icon.ico"
        if ico.exists():
            try:
                self.root.iconbitmap(default=str(ico))
            except Exception as exc:
                self.logger.debug("iconbitmap skipped: %s", exc)

    def configure_style(self) -> None:
        style = self.ttk.Style(self.root)
        themes = set(style.theme_names())
        if "clam" in themes:
            style.theme_use("clam")
        elif "vista" in themes:
            style.theme_use("vista")

        style.configure(
            "Tracker.Horizontal.TProgressbar",
            troughcolor=BG_TRACK,
            background=ACCENT_RED,
            darkcolor=ACCENT_RED,
            lightcolor=ACCENT_RED,
            bordercolor=BG_NAVY,
            thickness=6,
        )
        style.configure(
            "Tracker.TButton",
            background="#1a3152",
            foreground=FG_CREAM,
            borderwidth=0,
            padding=(10, 5),
            font=("Segoe UI", 9),
        )
        style.map(
            "Tracker.TButton",
            background=[("active", "#24436e")],
            foreground=[("active", "#ffffff")],
        )

    def build_ui(self) -> None:
        tk = self.tk
        ttk = self.ttk

        outer = tk.Frame(self.root, bg=BG_NAVY, bd=0, highlightthickness=0)
        outer.pack(fill="both", expand=True)

        self.hero_image = None
        banner_path = repo_root() / "assets" / "launcher" / "img_title.png"
        if banner_path.exists():
            try:
                self.hero_image = tk.PhotoImage(file=str(banner_path), format="png")
                tk.Label(
                    outer,
                    image=self.hero_image,
                    bg=BG_NAVY,
                    bd=0,
                    highlightthickness=0,
                ).pack(fill="x", anchor="n")
            except Exception as exc:
                self.logger.warning("Failed to load banner image: %s", exc)

        body = tk.Frame(outer, bg=BG_NAVY, padx=26, pady=12)
        body.pack(fill="both", expand=True)

        header_row = tk.Frame(body, bg=BG_NAVY)
        header_row.pack(fill="x")

        self.status_var = tk.StringVar(value="시작 준비 중...")
        tk.Label(
            header_row,
            textvariable=self.status_var,
            bg=BG_NAVY,
            fg=FG_CREAM,
            font=("Segoe UI", 10),
            anchor="w",
        ).pack(side="left", fill="x", expand=True)

        ver = get_version_string(repo_root())
        if ver:
            tk.Label(
                header_row,
                text=ver,
                bg=BG_NAVY,
                fg=FG_MUTED,
                font=("Consolas", 9),
                anchor="e",
            ).pack(side="right")

        self.progress = ttk.Progressbar(
            body,
            style="Tracker.Horizontal.TProgressbar",
            mode="determinate",
            maximum=100,
        )
        self.progress.pack(fill="x", pady=(8, 0))

        # Hidden during normal startup; shown only if an error occurs
        self.detail_var = tk.StringVar(value="")
        self.error_label = tk.Label(
            body,
            textvariable=self.detail_var,
            bg=BG_NAVY,
            fg="#f5a5a5",
            font=("Segoe UI", 9),
            justify="center",
            wraplength=WINDOW_WIDTH - 52,
        )
        self.actions = tk.Frame(body, bg=BG_NAVY)
        ttk.Button(self.actions, text="로그 열기", style="Tracker.TButton", command=self.open_log).pack(
            side="left", padx=4
        )
        ttk.Button(self.actions, text="진단 실행", style="Tracker.TButton", command=self.run_diagnostic).pack(
            side="left", padx=4
        )
        ttk.Button(self.actions, text="닫기", style="Tracker.TButton", command=self.close).pack(
            side="left", padx=4
        )

    def center(self, width: int, height: int) -> None:
        self.root.update_idletasks()
        x = max(0, (self.root.winfo_screenwidth() - width) // 2)
        y = max(0, (self.root.winfo_screenheight() - height) // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def set_status(self, text: str, progress: int) -> None:
        self.status_var.set(text)
        self.progress["value"] = max(0, min(100, progress))
        self.logger.info("status=%r progress=%s", text, progress)

    def show_error(self, message: str, detail: str) -> None:
        self.failed = True
        self.can_close = True
        self.status_var.set(message)
        self.detail_var.set(detail)
        if not self.error_label.winfo_manager():
            self.error_label.pack(fill="x", pady=(10, 0))
        if not self.actions.winfo_manager():
            self.actions.pack(anchor="center", pady=(10, 0))
        self.center(WINDOW_WIDTH, WINDOW_HEIGHT_ERROR)
        self.logger.error("launcher.error message=%r detail=%r", message, detail)

    def open_log(self) -> None:
        target = data_dir() / "tracker.log"
        if not target.exists():
            target = self.log_path
        try:
            os.startfile(str(target))  # type: ignore[attr-defined]
        except Exception as exc:
            self.logger.debug("open_log failed: %s", exc)

    def run_diagnostic(self) -> None:
        bat = repo_root() / "start_tracker.bat"
        if bat.exists():
            try:
                subprocess.Popen(["cmd.exe", "/c", "start", "", str(bat)], cwd=str(repo_root()))
                return
            except Exception:
                pass
        self.open_log()

    def close(self) -> None:
        self._cleanup_ready_file()
        try:
            self.root.destroy()
        except Exception:
            pass

    def on_close_request(self) -> None:
        if self.can_close or self.failed:
            self.close()

    def _cleanup_ready_file(self) -> None:
        if self.ready_path is not None:
            try:
                self.ready_path.unlink(missing_ok=True)
            except OSError:
                pass
            self.ready_path = None

    def start_worker(self) -> None:
        threading.Thread(target=self._bootstrap_and_launch, daemon=True, name="launcher-worker").start()

    def drain_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "status":
                    text, pct = payload
                    self.set_status(text, pct)
                elif kind == "error":
                    msg, detail = payload
                    self.show_error(msg, detail)
                elif kind == "done":
                    self.set_status("실행 완료", 100)
                    self.can_close = True
                    self.root.after(180, self.close)
                    return
        except queue.Empty:
            pass
        if not self.failed:
            self.root.after(60, self.drain_events)

    def _emit(self, kind: str, payload) -> None:
        self.events.put((kind, payload))

    def _bootstrap_and_launch(self) -> None:
        root = repo_root()
        try:
            self._emit("status", ("Python 실행 환경 확인 중...", 15))
            python_cli, python_win = resolve_python_executables(root)
            self.logger.info("python_cli=%s python_win=%s", python_cli, python_win)

            self._emit("status", ("필수 모듈 확인 중...", 30))
            rc = run_quiet_command(self.logger, [python_cli, "-c", CORE_IMPORT_CHECK], "import-check")
            if rc != 0:
                req = root / "requirements.txt"
                if req.exists():
                    self._emit("status", ("필수 패키지 설치 중...", 42))
                    install_rc = run_quiet_command(
                        self.logger,
                        [python_cli, "-m", "pip", "install", "-r", str(req), "--quiet"],
                        "pip-install",
                    )
                    if install_rc != 0:
                        raise LauncherError(
                            "필수 패키지 설치에 실패했습니다.",
                            f"로그를 확인하거나 진단 실행을 눌러주세요. ({self.log_path})",
                        )
                else:
                    raise LauncherError(
                        "필수 Python 모듈을 찾을 수 없습니다.",
                        f"requirements.txt를 확인해주세요. ({self.log_path})",
                    )

            ready_dir = data_dir() / "launcher"
            ready_dir.mkdir(parents=True, exist_ok=True)
            ready_path = ready_dir / f"ready-{uuid.uuid4().hex}.flag"
            self.ready_path = ready_path

            env = os.environ.copy()
            env[READY_FILE_ENV] = str(ready_path)

            run_py = root / "run.py"
            if not run_py.exists():
                raise LauncherError("run.py 파일을 찾을 수 없습니다.", str(run_py))

            self._emit("status", ("로컬 데이터베이스 및 서버 시작 중...", 58))
            cmd = [python_win, str(run_py)]
            self.logger.info("app.spawn cmd=%s", subprocess.list2cmdline(cmd))
            proc = subprocess.Popen(
                cmd,
                cwd=str(root),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=detached_app_flags(),
                close_fds=True,
            )
            self.app_process = proc

            deadline = time.time() + 35.0
            server_seen = False
            while time.time() < deadline:
                if ready_path.exists():
                    self.logger.info("app.ready_signal received")
                    self._emit("done", None)
                    return

                exit_code = proc.poll()
                if exit_code is not None:
                    raise LauncherError(
                        "앱이 시작 도중 종료되었습니다.",
                        f"종료 코드: {exit_code} · tracker.log를 확인해 주세요.",
                    )

                if not server_seen and is_server_ready(timeout=0.5):
                    server_seen = True
                    self._emit("status", ("데스크톱 화면을 여는 중...", 84))
                elif not server_seen:
                    elapsed = 35.0 - max(0.0, deadline - time.time())
                    pct = min(78, 58 + int(elapsed * 2.5))
                    self._emit("status", ("로컬 서버 준비 중...", pct))

                time.sleep(0.2)

            if server_seen:
                self.logger.warning("Ready signal timed out after server became healthy; closing splash.")
                self._emit("done", None)
                return

            raise LauncherError(
                "앱 시작 시간이 초과되었습니다.",
                f"로컬 서버 응답이 없습니다. tracker.log를 확인해 주세요.",
            )
        except LauncherError as exc:
            self._emit("error", (exc.message, exc.detail))
        except Exception as exc:
            self.logger.exception("Unhandled launcher exception")
            self._emit("error", ("런처 실행 중 오류가 발생했습니다.", str(exc)))


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    smoke_test = "--smoke-test" in args

    logger, log_path = configure_logging()
    enable_windows_desktop_polish(logger)
    logger.info("=== Milestone Tracker Splash Launcher Start (smoke_test=%s) ===", smoke_test)

    try:
        import tkinter as tk
        from tkinter import ttk
    except Exception as exc:
        logger.exception("tkinter unavailable")
        if not smoke_test:
            native_error(APP_NAME, f"GUI 런처를 초기화할 수 없습니다.\n\n{exc}")
        return 1

    try:
        root = tk.Tk()
        if smoke_test:
            root.withdraw()
        window = SplashLauncherWindow(
            root, tk, ttk, logger, log_path, auto_start=not smoke_test
        )
        if smoke_test:
            root.update_idletasks()
            window.close()
            logger.info("Smoke test passed cleanly.")
            return 0
        root.mainloop()
        return 0
    except Exception as exc:
        logger.exception("Splash launcher UI initialization failed")
        if not smoke_test:
            native_error(
                APP_NAME,
                f"스플래시 런처 초기화 중 오류가 발생했습니다.\n\n{exc}\n\n로그: {log_path}",
            )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
