"""Windows system tray integration for the Mi Home Daozai plugin."""

from __future__ import annotations

import queue
import threading
from pathlib import Path
from typing import Optional


class Tray:
    """Run a pystray icon on a worker thread and expose UI requests via poll()."""

    def __init__(self, icon_path: str | Path):
        self._icon_path = Path(icon_path)
        self._events: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._icon = None
        self._ready = False
        self._stopping = False

    @property
    def ready(self) -> bool:
        with self._lock:
            return self._ready

    def start(self) -> None:
        """Start the tray loop asynchronously. Import or startup errors are contained."""
        with self._lock:
            if self._thread is not None or self._stopping:
                return

            thread = threading.Thread(
                target=self._run,
                name="mijia-bridge-tray",
                daemon=True,
            )
            self._thread = thread
            thread.start()

    def poll(self) -> Optional[str]:
        """Return one pending 'show'/'exit' request without blocking."""
        try:
            return self._events.get_nowait()
        except queue.Empty:
            return None

    def stop(self) -> None:
        """Stop the icon loop. Safe to call repeatedly, including after startup failure."""
        with self._lock:
            if self._stopping:
                return
            self._stopping = True
            self._ready = False
            icon = self._icon

        if icon is not None:
            try:
                icon.stop()
            except Exception:
                # The backend may already have stopped after an OS-level tray failure.
                pass

        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=1)

    def _request_show(self, *_args) -> None:
        if not self._stopping:
            self._events.put("show")

    def _request_exit(self, *_args) -> None:
        if not self._stopping:
            self._events.put("exit")

    def _run(self) -> None:
        try:
            import pystray
            from PIL import Image

            image = Image.open(self._icon_path).convert("RGBA")
            menu = pystray.Menu(
                pystray.MenuItem("显示窗口", self._request_show, default=True),
                pystray.MenuItem("退出桥接", self._request_exit),
            )

            icon = pystray.Icon(
                "mijia-daozai-plugin",
                image,
                title="米家岛仔插件",
                menu=menu,
            )
            with self._lock:
                if self._stopping:
                    return
                self._icon = icon

            def mark_ready(_icon) -> None:
                # A custom pystray setup replaces its default visibility handler.
                try:
                    _icon.visible = True
                    with self._lock:
                        if not self._stopping:
                            self._ready = _icon.visible
                            return
                finally:
                    if not self.ready:
                        _icon.stop()

            icon.run(setup=mark_ready)
        except Exception:
            # Optional tray dependencies and OS shell integration must not keep
            # the application from starting or shutting down.
            with self._lock:
                self._ready = False
        finally:
            with self._lock:
                self._ready = False
                self._icon = None
