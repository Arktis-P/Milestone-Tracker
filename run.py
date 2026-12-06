import argparse
import logging
import os
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

import uvicorn

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

LOG_DIR = ROOT_DIR / "data"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "tracker.log"

_log_handlers: list[logging.Handler] = [logging.FileHandler(LOG_FILE, encoding="utf-8")]
if sys.stdout is not None:
    _log_handlers.append(logging.StreamHandler(sys.stdout))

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


def launch_desktop_window() -> bool:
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
        from PyQt6.QtCore import QEvent, QObject, Qt, QUrl
        from PyQt6.QtGui import QColor, QIcon
        from PyQt6.QtWidgets import QApplication, QMainWindow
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

        icon_path = ROOT_DIR / "assets" / "app" / "milestone_tracker_icon.ico"
        if icon_path.exists():
            app_icon = QIcon(str(icon_path))
            qt_app.setWindowIcon(app_icon)

        win = QMainWindow()
        win.setWindowTitle("OOTP 27 Milestone Tracker")
        if icon_path.exists():
            win.setWindowIcon(QIcon(str(icon_path)))
        win.resize(1380, 880)

        view = QWebEngineView()
        view.page().setBackgroundColor(QColor("#0d1117"))
        view.setUrl(QUrl(URL))
        win.setCentralWidget(view)

        nav_filter = _NavEventFilter(view)
        qt_app.installEventFilter(nav_filter)
        win._nav_filter = nav_filter

        win.show()
        win.raise_()
        win.activateWindow()
        try:
            from app.launcher_ready import signal_launcher_ready
            signal_launcher_ready(LOG_DIR)
        except Exception:
            pass
        logger.info("Desktop window launched.")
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
    args = parser.parse_args()

    from app.updater import register_shutdown_hook

    relaunch_args = [a for a in sys.argv[1:] if a != "--restarted"]
    register_shutdown_hook(_graceful_shutdown, relaunch_args=relaunch_args)

    logger.info("=== Launching OOTP 27 Milestone Tracker ===")

    if args.server_only:
        global _uvicorn_server
        from app.main import app as fastapi_app
        logger.info("Running in server-only mode at %s", URL)
        config = uvicorn.Config(fastapi_app, host=HOST, port=PORT, log_level="info")
        server = uvicorn.Server(config)
        _uvicorn_server = server
        server.run()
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

    if not launch_desktop_window():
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
