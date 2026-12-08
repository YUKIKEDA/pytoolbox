"""Portable GUI launcher with single-instance lock, in-process server, and --app window."""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import BinaryIO, TextIO

import uvicorn

from pytoolbox_gui.server import create_app

if sys.platform == "win32":
    import msvcrt

    def _try_lock(handle: BinaryIO) -> bool:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(handle: BinaryIO) -> None:
        handle.seek(0)
        with contextlib.suppress(OSError):
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(handle: BinaryIO) -> bool:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(handle: BinaryIO) -> None:
        with contextlib.suppress(OSError):
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _write_line(text: str) -> None:
    if sys.stdout is not None:
        sys.stdout.write(f"{text}\n")
        sys.stdout.flush()


def _find_browser() -> Path | None:
    """Return the path to Edge or Chrome if installed, otherwise ``None``."""
    pf = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        Path(pf) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(pf86) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(pf) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(pf86) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(local) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _pick_free_port(preferred: int = 8000) -> int:
    """Return ``preferred`` if available on localhost, otherwise an ephemeral free port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", preferred))
        except OSError:
            pass
        else:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(
    server: uvicorn.Server, server_thread: threading.Thread, port: int, timeout: float = 20.0
) -> None:
    """Wait until the in-process Uvicorn server is listening or fails."""
    deadline = time.monotonic() + timeout
    while not server.started:
        if not server_thread.is_alive():
            msg = "GUI server exited before starting."
            raise RuntimeError(msg)
        if time.monotonic() >= deadline:
            msg = f"GUI server did not start at http://127.0.0.1:{port} within {timeout}s"
            raise TimeoutError(msg)
        time.sleep(0.05)


def _launch_app_window(
    browser: Path | None,
    url: str,
    profile_dir: Path,
) -> subprocess.Popen[bytes] | None:
    """Open ``url`` in an isolated ``--app`` browser window, or fall back to default browser."""
    if browser is None:
        webbrowser.open(url)
        return None
    profile_dir.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(  # noqa: S603 - fixed local browser executable and localhost URL
        [
            str(browser),
            f"--app={url}",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-sync",
        ]
    )


def main() -> int:
    """Run the portable GUI lifecycle in a single Python process."""
    t_main = time.perf_counter()
    app_root = Path(__file__).resolve().parent.parent
    state_root = Path(os.environ.get("PYTOOLBOX_STATE_DIR") or (app_root / "state"))
    state_root.mkdir(parents=True, exist_ok=True)

    lock_path = state_root / "gui.lock"
    url_path = state_root / "gui.url"
    log_path = state_root / "gui.log"
    profile_dir = state_root / "browser-profile"

    lock_file = lock_path.open("a+b")
    if not _try_lock(lock_file):
        lock_file.close()
        existing_url = url_path.read_text(encoding="utf-8").strip() if url_path.is_file() else ""
        if existing_url:
            _write_line(f"pytoolbox is already running at {existing_url}. Opening window...")
            _launch_app_window(_find_browser(), existing_url, profile_dir)
            return 0
        _write_line("pytoolbox appears to be already running.")
        return 1

    saved_stdout = sys.stdout
    saved_stderr = sys.stderr
    log_handle: TextIO | None = None
    server: uvicorn.Server | None = None
    server_thread: threading.Thread | None = None
    url_written = False

    try:
        port = _pick_free_port(8000)
        url = f"http://127.0.0.1:{port}"
        url_path.write_text(url, encoding="utf-8")
        url_written = True

        if sys.stdout is None:
            log_handle = log_path.open("a", encoding="utf-8")
            sys.stdout = log_handle
            sys.stderr = log_handle

        t_before_app = time.perf_counter()
        app = create_app(port=port)
        t_after_app = time.perf_counter()

        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
        )
        server = uvicorn.Server(config)
        server_thread = threading.Thread(target=server.run, daemon=True)
        server_thread.start()

        _wait_for_server(server, server_thread, port)
        t_server_ready = time.perf_counter()
        browser_proc = _launch_app_window(_find_browser(), url, profile_dir)
        t_browser_spawn = time.perf_counter()

        timing_msg = (
            f"[timing] pre_app={(t_before_app - t_main) * 1000:.0f}ms "
            f"create_app={(t_after_app - t_before_app) * 1000:.0f}ms "
            f"server_listen={(t_server_ready - t_after_app) * 1000:.0f}ms "
            f"browser_spawn={(t_browser_spawn - t_server_ready) * 1000:.0f}ms "
            f"total_in_main={(t_browser_spawn - t_main) * 1000:.0f}ms"
        )
        _write_line(f"pytoolbox Web GUI running at {url}")
        _write_line(timing_msg)
        if log_handle is None:
            with log_path.open("a", encoding="utf-8") as dbg_log:
                dbg_log.write(f"{timing_msg}\n")

        if browser_proc is not None:
            _write_line("Close the app window to stop pytoolbox.")
            browser_proc.wait()
        else:
            _write_line("Press Ctrl+C in this window to stop pytoolbox.")
            while server_thread.is_alive():
                server_thread.join(timeout=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        if server is not None:
            server.should_exit = True
        if server_thread is not None:
            server_thread.join(timeout=5)
        sys.stdout = saved_stdout
        sys.stderr = saved_stderr
        if log_handle is not None:
            log_handle.close()
        if url_written:
            url_path.unlink(missing_ok=True)
        _unlock(lock_file)
        lock_file.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
