"""Portable GUI launcher with single-instance lock, isolated --app window, and cleanup."""

from __future__ import annotations

import contextlib
import http.client
import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import BinaryIO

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
        if sock.connect_ex(("127.0.0.1", preferred)) != 0:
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
    port: int, server_proc: subprocess.Popen[bytes], timeout: float = 20.0
) -> None:
    """Poll ``127.0.0.1:<port>`` until the GUI server responds or exits."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if server_proc.poll() is not None:
            msg = f"GUI server exited unexpectedly with code {server_proc.returncode}"
            raise RuntimeError(msg)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.0)
        try:
            conn.request("GET", "/", headers={"Host": f"127.0.0.1:{port}"})
            resp = conn.getresponse()
            if resp.status < 400:
                return
        except OSError:
            time.sleep(0.2)
        finally:
            conn.close()
    msg = f"GUI server did not respond at http://127.0.0.1:{port} within {timeout}s"
    raise TimeoutError(msg)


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
    """Run the portable GUI lifecycle (single-instance lock, server, and app window)."""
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

    port = _pick_free_port(8000)
    url = f"http://127.0.0.1:{port}"
    url_path.write_text(url, encoding="utf-8")

    server_code = (
        "import uvicorn; "
        "from pytoolbox_gui.server import create_app; "
        f"uvicorn.run(create_app(port={port}), host='127.0.0.1', port={port}, log_level='warning')"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    headless = sys.stdout is None
    log_handle = log_path.open("a", encoding="utf-8") if headless else None
    server_proc = subprocess.Popen(  # noqa: S603 - fixed sys.executable and internal server snippet
        [sys.executable, "-c", server_code],
        stdin=subprocess.DEVNULL if headless else None,
        stdout=log_handle,
        stderr=subprocess.STDOUT if headless else None,
        creationflags=creationflags,
    )

    try:
        _wait_for_server(port, server_proc)
        _write_line(f"pytoolbox Web GUI running at {url}")
        browser_proc = _launch_app_window(_find_browser(), url, profile_dir)
        if browser_proc is not None:
            _write_line("Close the app window to stop pytoolbox.")
            browser_proc.wait()
        else:
            _write_line("Press Ctrl+C in this window to stop pytoolbox.")
            server_proc.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if server_proc.poll() is None:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server_proc.kill()
        if log_handle is not None:
            log_handle.close()
        url_path.unlink(missing_ok=True)
        _unlock(lock_file)
        lock_file.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
