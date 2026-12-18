"""Single-instance IPC coordinator for FoldPDF.

When Windows Explorer invokes the context menu on N selected files, it may launch
N separate FoldPDF processes almost simultaneously. This module elects a single
primary instance and forwards file paths from secondary processes to the primary
instance's local HTTP endpoint, so all selected files land in one merge list
without spawning multiple windows.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional, Sequence


def get_runtime_dir() -> Path:
    """Return user-local runtime directory for instance state and logs."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        d = base / "FoldPDF"
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / "FoldPDF"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
        d = base / "foldpdf"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_instance_file(runtime_dir: Optional[Path] = None) -> Path:
    return (runtime_dir or get_runtime_dir()) / "instance.json"


def get_lock_file(runtime_dir: Optional[Path] = None) -> Path:
    return (runtime_dir or get_runtime_dir()) / "startup.lock"


def write_instance_info(port: int, token: str, runtime_dir: Optional[Path] = None) -> Path:
    path = get_instance_file(runtime_dir)
    payload = {
        "pid": os.getpid(),
        "port": int(port),
        "token": token,
        "started_at": time.time(),
    }
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(path)
    return path


def read_instance_info(runtime_dir: Optional[Path] = None) -> Optional[dict]:
    path = get_instance_file(runtime_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "port" in data and "token" in data:
            return data
    except Exception:
        return None
    return None


def clear_instance_info(expected_pid: Optional[int] = None, runtime_dir: Optional[Path] = None) -> None:
    path = get_instance_file(runtime_dir)
    if not path.is_file():
        return
    try:
        if expected_pid is not None:
            info = read_instance_info(runtime_dir)
            if info and info.get("pid") != expected_pid:
                return
        path.unlink(missing_ok=True)
    except Exception:
        pass


def send_to_running_instance(
    mode: str,
    paths: Sequence[str],
    *,
    runtime_dir: Optional[Path] = None,
    timeout: float = 2.0,
) -> bool:
    """Try forwarding paths ('open' or 'merge') to an already-running FoldPDF instance."""
    info = read_instance_info(runtime_dir)
    if not info:
        return False

    url = f"http://127.0.0.1:{info['port']}/api/ipc/enqueue"
    body = json.dumps({"mode": mode, "paths": [str(Path(p).resolve()) for p in paths]}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-FoldPDF-Token": str(info["token"]),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def try_forward_with_retry(
    mode: str,
    paths: Sequence[str],
    *,
    runtime_dir: Optional[Path] = None,
    wait_seconds: float = 1.8,
) -> bool:
    """Attempt forwarding to an existing or concurrently-starting primary instance."""
    if send_to_running_instance(mode, paths, runtime_dir=runtime_dir, timeout=1.0):
        return True

    # If another instance holds the startup lock, wait briefly for it to expose its port
    lock_path = get_lock_file(runtime_dir)
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if send_to_running_instance(mode, paths, runtime_dir=runtime_dir, timeout=0.8):
            return True
        if not lock_path.exists():
            break
        time.sleep(0.12)
    return False


class StartupElectionLock:
    """Lightweight cross-platform lock to elect one primary process during burst multi-select launches."""

    def __init__(self, runtime_dir: Optional[Path] = None) -> None:
        self.lock_path = get_lock_file(runtime_dir)
        self._acquired = False

    def acquire(self) -> bool:
        # Clean stale lock older than 15 seconds (e.g., hard power loss)
        try:
            if self.lock_path.exists():
                age = time.time() - self.lock_path.stat().st_mtime
                if age > 15.0:
                    self.lock_path.unlink(missing_ok=True)
        except OSError:
            pass

        try:
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(str(os.getpid()))
            self._acquired = True
            return True
        except FileExistsError:
            return False
        except OSError:
            return True  # Degrade gracefully rather than blocking launch

    def release(self) -> None:
        if self._acquired:
            try:
                self.lock_path.unlink(missing_ok=True)
            except OSError:
                pass
            self._acquired = False
