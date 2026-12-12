import argparse
import logging
import os
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

if getattr(sys, "frozen", False):
    ROOT_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent)).resolve()
else:
    ROOT_DIR = Path(__file__).resolve().parent
    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))

from app.config import APP_DATA_DIR, ASSETS_DIR, BUNDLE_DIR, BUNDLED_DATA_DIR, IS_FROZEN, WEB_DIR

# In PyInstaller console=False (windowed) builds, sys.stdout/stderr are None.
# Provide safe devnull streams so libraries calling .isatty() or .write() never crash.
_has_real_stdout = sys.stdout is not None
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

def _resolve_log_setup(preferred_dir: Path) -> tuple[Path, Path, list[logging.Handler]]:
    handlers: list[logging.Handler] = []
    candidates = [preferred_dir, Path(tempfile.gettempdir()) / "MilestoneTracker"]
    chosen_dir = preferred_dir
    chosen_file = preferred_dir / "tracker.log"
    for cand in candidates:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            log_file = cand / "tracker.log"
            handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
            chosen_dir = cand
            chosen_file = log_file
            break
        except OSError:
            continue
    if _has_real_stdout:
        handlers.append(logging.StreamHandler(sys.stdout))
    if not handlers:
        handlers.append(logging.NullHandler())
    return chosen_dir, chosen_file, handlers


LOG_DIR, LOG_FILE, _log_handlers = _resolve_log_setup(APP_DATA_DIR)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=_log_handlers,
)
logger = logging.getLogger("tracker")

HOST = "127.0.0.1"
PORT = 8765
URL = f"http://{HOST}:{PORT}"

_uvicorn_server = None
_qt_app_ref = None
_shutdown_event = threading.Event()


def _graceful_shutdown() -> None:
    """Close Qt desktop window, watcher, and Uvicorn server cleanly for restart."""
    logger.info("Graceful shutdown requested (app restart).")
    _shutdown_event.set()
    try:
        from app.main import watcher as save_watcher
        save_watcher.stop()
    except Exception:
        pass
    if _uvicorn_server is not None:
        try:
            _uvicorn_server.should_exit = True
        except Exception:
            pass
    if _qt_app_ref is not None:
        try:
            from PyQt6.QtCore import QTimer
            QTimer.singleShot(0, _qt_app_ref.quit)
        except Exception:
            pass


def is_server_ready(timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(f"{URL}/api/health", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def wait_for_server(max_wait: float = 25.0) -> bool:
    deadline = time.time() + max_wait
    while time.time() < deadline:
        if is_server_ready():
            return True
        time.sleep(0.25)
    return False


def start_server_in_thread() -> threading.Thread:
    global _uvicorn_server
    from app.main import app as fastapi_app

    config = uvicorn.Config(
        fastapi_app,
        host=HOST,
        port=PORT,
        log_level="warning",
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(config)
    _uvicorn_server = server
    # Prevent Uvicorn from trying to install signal handlers in a non-main thread
    server.install_signal_handlers = lambda: None

    def _run() -> None:
        try:
            logger.info("Starting local server at %s", URL)
            server.run()
        except Exception:
            logger.error("Server thread crashed:\n%s", traceback.format_exc())

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    return t


def _run_smoke_test() -> int:
    """Verify bundled resources, version, localization dicts, and FastAPI app import."""
    from app.updater import get_current_version

    required = [
        BUNDLE_DIR / "VERSION",
        WEB_DIR / "index.html",
        ASSETS_DIR / "app" / "milestone_tracker_icon.ico",
        ASSETS_DIR / "launcher" / "img_title.png",
        BUNDLED_DATA_DIR / "curated_localization.json",
        BUNDLED_DATA_DIR / "ootp_ref" / "names_kr.json",
        BUNDLED_DATA_DIR / "ootp_ref" / "team_nicknames_kr.json",
        BUNDLED_DATA_DIR / "ootp_ref" / "injuries_kr.json",
    ]
    missing = [str(p) for p in required if not p.exists()]
    if missing:
        logger.error("Smoke test failed - missing bundled files: %s", missing)
        return 1
    from app.main import app as fastapi_app  # noqa: F401
    version = get_current_version()
    logger.info("Smoke test passed: version=%s frozen=%s data_dir=%s", version, IS_FROZEN, APP_DATA_DIR)
    return 0


def launch_desktop_window(show_splash: bool = False) -> bool:
    # Mitigate Windows Qt6/Chromium GPU compositor & DirectComposition flickering / blank text
    # when mouse leaves window or when running alongside 3D games (e.g. OOTP).
    chromium_flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "").strip()
    required_flags = [
        "--disable-gpu",
        "--disable-gpu-compositing",
        "--disable-direct-composition",
    ]
    for fl in required_flags:
        if fl not in chromium_flags:
            chromium_flags = f"{chromium_flags} {fl}".strip()
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = chromium_flags

    try:
        from PyQt6.QtCore import QEvent, QObject, Qt, QTimer, QUrl
        from PyQt6.QtGui import QColor, QIcon, QPixmap
        from PyQt6.QtWidgets import (
            QApplication,
            QFrame,
            QHBoxLayout,
            QLabel,
            QMainWindow,
            QProgressBar,
            QVBoxLayout,
            QWidget,
        )
        from PyQt6.QtWebEngineWidgets import QWebEngineView
    except Exception:
        logger.warning("PyQt6-WebEngine unavailable, falling back to browser:\n%s", traceback.format_exc())
        return False

    class _NavEventFilter(QObject):
        def __init__(self, web_view: QWebEngineView):
            super().__init__(web_view)
            self._view = web_view

        def eventFilter(self, obj, event):
            etype = event.type()
            if etype == QEvent.Type.MouseButtonPress:
                btn = event.button()
                if btn == Qt.MouseButton.BackButton:
                    self._view.page().runJavaScript("window.history.back();")
                    return True
                if btn == Qt.MouseButton.ForwardButton:
                    self._view.page().runJavaScript("window.history.forward();")
                    return True
            elif etype == QEvent.Type.KeyPress:
                mods = event.modifiers()
                if mods == Qt.KeyboardModifier.AltModifier:
                    if event.key() == Qt.Key.Key_Left:
                        self._view.page().runJavaScript("window.history.back();")
                        return True
                    if event.key() == Qt.Key.Key_Right:
                        self._view.page().runJavaScript("window.history.forward();")
                        return True
            return super().eventFilter(obj, event)

    class _SplashWindow(QWidget):
        def __init__(self, version_text: str):
            super().__init__(
                None,
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.SplashScreen,
            )
            self.setFixedSize(540, 396)
            self.setStyleSheet("background-color: #0c1c33; color: #e6edf3;")

            root_layout = QVBoxLayout(self)
            root_layout.setContentsMargins(0, 0, 0, 0)
            root_layout.setSpacing(0)

            banner_lbl = QLabel(self)
            banner_lbl.setFixedSize(540, 304)
            banner_path = ASSETS_DIR / "launcher" / "img_title.png"
            if banner_path.exists():
                pix = QPixmap(str(banner_path)).scaled(
                    540,
                    304,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                banner_lbl.setPixmap(pix)
            root_layout.addWidget(banner_lbl)

            body = QFrame(self)
            body.setStyleSheet("background-color: #0c1c33; border-top: 1px solid #1b3152;")
            body_layout = QVBoxLayout(body)
            body_layout.setContentsMargins(20, 14, 20, 16)
            body_layout.setSpacing(8)

            row = QHBoxLayout()
            self.status_label = QLabel("OOTP 27 Milestone Tracker 시작 중...", body)
            self.status_label.setStyleSheet("font-family: 'Segoe UI'; font-size: 13px; color: #e6edf3;")
            ver_label = QLabel(f"v{version_text}", body)
            ver_label.setStyleSheet(
                "font-family: 'Segoe UI'; font-size: 11px; color: #8fb4e8;"
                "background-color: #132847; border-radius: 4px; padding: 2px 7px;"
            )
            row.addWidget(self.status_label, 1)
            row.addWidget(ver_label, 0)
            body_layout.addLayout(row)

            self.progress = QProgressBar(body)
            self.progress.setRange(0, 0)
            self.progress.setFixedHeight(7)
            self.progress.setTextVisible(False)
            self.progress.setStyleSheet(
                "QProgressBar { background-color: #162b4a; border: none; border-radius: 3px; }"
                "QProgressBar::chunk { background-color: #3b82f6; border-radius: 3px; }"
            )
            body_layout.addWidget(self.progress)
            root_layout.addWidget(body, 1)

            screen = QApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                self.move(
                    geo.x() + (geo.width() - self.width()) // 2,
                    geo.y() + (geo.height() - self.height()) // 2,
                )

    try:
        global _qt_app_ref
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ArktisP.OOTP27MilestoneTracker")
            except Exception:
                pass

        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
        qt_app = QApplication(sys.argv)
        _qt_app_ref = qt_app

        icon_path = ASSETS_DIR / "app" / "milestone_tracker_icon.ico"
        if icon_path.exists():
            qt_app.setWindowIcon(QIcon(str(icon_path)))

        splash = None
        if show_splash:
            from app.updater import get_current_version
            splash = _SplashWindow(get_current_version())
            splash.show()
            qt_app.processEvents()

        win = QMainWindow()
        win.setWindowTitle("OOTP 27 Milestone Tracker")
        if icon_path.exists():
            win.setWindowIcon(QIcon(str(icon_path)))
        win.resize(1380, 880)

        view = QWebEngineView()
        view.page().setBackgroundColor(QColor("#0d1117"))
        win.setCentralWidget(view)

        nav_filter = _NavEventFilter(view)
        qt_app.installEventFilter(nav_filter)
        win._nav_filter = nav_filter

        shown_flag = {"done": False}

        def _reveal_main_window() -> None:
            if shown_flag["done"]:
                return
            shown_flag["done"] = True
            win.show()
            win.raise_()
            win.activateWindow()
            if splash is not None:
                splash.close()
            try:
                from app.launcher_ready import signal_launcher_ready
                signal_launcher_ready(LOG_DIR)
            except Exception:
                pass
            logger.info("Desktop window launched.")

        def _open_url_when_ready() -> None:
            view.loadFinished.connect(lambda _ok: _reveal_main_window())
            view.setUrl(QUrl(URL))
            # Safety fallback in case loadFinished fires late
            QTimer.singleShot(3500, _reveal_main_window)

        if show_splash:
            if not is_server_ready(timeout=0.5):
                if splash is not None:
                    splash.status_label.setText("로컬 트래커 엔진 시작 중...")
                start_server_in_thread()

            deadline = time.time() + 30.0
            poll_timer = QTimer(win)

            def _poll_server() -> None:
                if is_server_ready(timeout=0.4):
                    poll_timer.stop()
                    if splash is not None:
                        splash.status_label.setText("대시보드 화면 불러오는 중...")
                    _open_url_when_ready()
                elif time.time() > deadline:
                    poll_timer.stop()
                    logger.error("Timed out waiting for local server at %s. Check %s", URL, LOG_FILE)
                    if splash is not None:
                        splash.close()
                    qt_app.quit()

            poll_timer.timeout.connect(_poll_server)
            poll_timer.start(200)
            _poll_server()
        else:
            _open_url_when_ready()

        qt_app.exec()
        return True
    except Exception:
        logger.error("Desktop window failed:\n%s", traceback.format_exc())
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="OOTP 27 Milestone Tracker Launcher")
    parser.add_argument("--browser", action="store_true", help="Open in default web browser instead of desktop window")
    parser.add_argument("--server-only", action="store_true", help="Run API/UI server without opening a window")
    parser.add_argument("--restarted", action="store_true", help="Internal flag set after auto-update restart")
    parser.add_argument("--splash", action="store_true", help="Show built-in Qt splash screen while starting")
    parser.add_argument("--smoke-test", action="store_true", help="Verify bundled files and exit")
    args = parser.parse_args()

    if args.smoke_test:
        sys.exit(_run_smoke_test())

    from app.updater import register_shutdown_hook

    relaunch_args = [a for a in sys.argv[1:] if a != "--restarted"]
    register_shutdown_hook(_graceful_shutdown, relaunch_args=relaunch_args)

    logger.info("=== Launching OOTP 27 Milestone Tracker (frozen=%s) ===", IS_FROZEN)

    if args.server_only:
        global _uvicorn_server
        from app.main import app as fastapi_app
        logger.info("Running in server-only mode at %s", URL)
        config = uvicorn.Config(fastapi_app, host=HOST, port=PORT, log_level="info", log_config=None)
        server = uvicorn.Server(config)
        _uvicorn_server = server
        server.run()
        return

    # Frozen standalone EXE shows built-in Qt splash immediately and starts server asynchronously
    use_builtin_splash = (IS_FROZEN or args.splash) and (not args.browser)
    if use_builtin_splash:
        if launch_desktop_window(show_splash=True):
            return
        # Fallback if Qt failed in frozen mode
        if not is_server_ready():
            start_server_in_thread()
            if not wait_for_server(max_wait=25.0):
                sys.exit(1)
        if not args.restarted:
            webbrowser.open(URL)
        while not _shutdown_event.is_set():
            time.sleep(0.25)
        return

    if is_server_ready():
        logger.info("Existing server detected at %s; reusing it.", URL)
    else:
        start_server_in_thread()
        if not wait_for_server(max_wait=25.0):
            logger.error("Timed out waiting for local server at %s. Check %s", URL, LOG_FILE)
            sys.exit(1)
        logger.info("Local server is ready at %s", URL)

    if args.browser:
        if not args.restarted:
            webbrowser.open(URL)
            logger.info("Opened %s in browser. Press Ctrl+C to stop.", URL)
        else:
            logger.info("Restarted in browser mode at %s (reusing existing tab).", URL)
        try:
            while not _shutdown_event.is_set():
                time.sleep(0.25)
        except KeyboardInterrupt:
            return
        return

    if not launch_desktop_window(show_splash=False):
        try:
            from app.launcher_ready import signal_launcher_ready
            signal_launcher_ready(LOG_DIR)
        except Exception:
            pass
        if not args.restarted:
            logger.info("Falling back to default web browser at %s", URL)
            webbrowser.open(URL)
        try:
            while not _shutdown_event.is_set():
                time.sleep(0.25)
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logger.critical("Unhandled error:\n%s", traceback.format_exc())
        sys.exit(1)
