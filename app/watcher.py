import threading
import time
from pathlib import Path
from typing import Callable, Optional

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer


class _OOTPEventHandler(FileSystemEventHandler):
    def __init__(self, on_change: Callable[[], None], debounce_sec: float = 2.0):
        self.on_change = on_change
        self.debounce_sec = debounce_sec
        self._lock = threading.Lock()
        self._timer: Optional[threading.Timer] = None

    def _schedule(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self.debounce_sec, self._fire)
            self._timer.daemon = True
            self._timer.start()

    def _fire(self) -> None:
        try:
            self.on_change()
        except Exception as e:
            print(f"[Watcher] sync callback error: {e}")

    def on_created(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        src = str(event.src_path).lower()
        if src.endswith(".html") or src.endswith(".txt"):
            self._schedule()

    def on_modified(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        src = str(event.src_path).lower()
        if src.endswith(".html") or src.endswith(".txt"):
            self._schedule()


class SaveWatcher:
    """Watches an OOTP .lg folder's box_scores and messages directories for live updates."""

    def __init__(self, on_change: Callable[[], None]):
        self.on_change = on_change
        self._observer: Optional[Observer] = None
        self.watched_path: Optional[Path] = None

    @property
    def is_running(self) -> bool:
        return self._observer is not None and self._observer.is_alive()

    def start(self, save_path: Path) -> bool:
        self.stop()
        box_dir = save_path / "news" / "html" / "box_scores"
        msg_dir = save_path / "messages"
        targets = [d for d in (box_dir, msg_dir) if d.exists()]
        if not targets:
            return False

        handler = _OOTPEventHandler(self.on_change, debounce_sec=2.5)
        observer = Observer()
        for t in targets:
            observer.schedule(handler, str(t), recursive=False)
        observer.daemon = True
        observer.start()
        self._observer = observer
        self.watched_path = save_path
        return True

    def stop(self) -> None:
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout=3.0)
            except Exception:
                pass
            self._observer = None
            self.watched_path = None
