"""Native desktop shell (pywebview + Edge WebView2) for portable PianoStudio.

Launch via:
    pythonw.exe -m pianosheet.desktop [--portable-root PATH] [--ready-event NAME]
    python.exe -m pianosheet.desktop --portable-root PATH --headless-smoke
"""
from __future__ import annotations

import argparse
import ctypes
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import traceback
import urllib.request
import uuid
import webbrowser

from werkzeug.serving import make_server

from pianosheet.common import APP_VERSION, probe_hardware_subprocess

if sys.platform == "win32":
    from ctypes import wintypes

DEFAULT_MUTEX_NAME = "Local\\PianoStudio_SingleInstance"
_LOG_MAX_BYTES = 2 * 1024 * 1024
_SEED_SONG_GROUPS = ("v2-track-a", "v2-track-b", "v2-variants", "v2-lyrics")
_ERROR_ALREADY_EXISTS = 183
_EVENT_MODIFY_STATE = 0x0002
_JOB_OBJECT_EXTENDED_LIMIT_INFO = 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_MB_ICONERROR = 0x10

# Retained for process lifetime in GUI mode so Windows closes the self-assigned
# KILL_ON_JOB_CLOSE handle during OS teardown (killing child orphans while
# preserving Python's exit code and atexit handlers).
_OWNED_JOB_HANDLE: int | None = None


@dataclass(frozen=True)
class RuntimeRoots:
    """Resolved application and writable runtime directories."""

    portable_root: Path
    app_dir: Path
    data_dir: Path
    webview_dir: Path
    logs_dir: Path
    cache_dir: Path
    fallback_to_localappdata: bool


def _is_dir_writable(directory: Path) -> bool:
    """Return True if a temporary file can be created and removed in directory."""
    probe = directory / f".pianosheet_write_probe_{os.getpid()}_{uuid.uuid4().hex}"
    fd: int | None = None
    try:
        directory.mkdir(parents=True, exist_ok=True)
        # Avoid tempfile.NamedTemporaryFile: on Windows, CPython loops TMP_MAX
        # times when NTFS ACL denies write because os.access ignores ACLs.
        fd = os.open(str(probe), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, b"ok")
        return True
    except OSError:
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass


def resolve_runtime_roots(portable_root: Path) -> RuntimeRoots:
    """Resolve portable runtime paths, falling back to %LOCALAPPDATA% if read-only."""
    resolved = Path(portable_root).resolve()
    app_dir = resolved / "app"
    if _is_dir_writable(resolved):
        return RuntimeRoots(
            portable_root=resolved,
            app_dir=app_dir,
            data_dir=resolved / "Data",
            webview_dir=resolved / "WebView2",
            logs_dir=resolved / "logs",
            cache_dir=resolved / "cache",
            fallback_to_localappdata=False,
        )

    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    local_root = (
        Path(local_appdata) if local_appdata else Path.home() / "AppData" / "Local"
    ) / "PianoStudio"
    return RuntimeRoots(
        portable_root=resolved,
        app_dir=app_dir,
        data_dir=local_root / "Data",
        webview_dir=local_root / "WebView2",
        logs_dir=local_root / "logs",
        cache_dir=local_root / "cache",
        fallback_to_localappdata=True,
    )


def configure_offline_env(roots: RuntimeRoots) -> dict[str, str]:
    """Configure offline portable environment variables and prepend ffmpeg to PATH."""
    hf_modules_cache = roots.cache_dir / "hf_modules"
    hf_modules_cache.mkdir(parents=True, exist_ok=True)

    bundled_hf = roots.app_dir / "models" / "hf_cache"
    if roots.fallback_to_localappdata and not bundled_hf.exists():
        hf_home = roots.cache_dir / "hf_cache"
        hf_home.mkdir(parents=True, exist_ok=True)
    else:
        hf_home = bundled_hf

    bundled_torch = roots.app_dir / "models" / "torch_cache"
    if roots.fallback_to_localappdata and not bundled_torch.exists():
        torch_home = roots.cache_dir / "torch_cache"
        torch_home.mkdir(parents=True, exist_ok=True)
    else:
        torch_home = bundled_torch

    ffmpeg_dir = roots.app_dir / "runtime" / "ffmpeg"
    ffmpeg_dir_str = str(ffmpeg_dir)
    current_path = os.environ.get("PATH", "")
    existing_parts = [p for p in current_path.split(os.pathsep) if p]
    norm_ffmpeg = ffmpeg_dir_str.lower() if sys.platform == "win32" else ffmpeg_dir_str
    filtered_parts = [
        p
        for p in existing_parts
        if (p.lower() if sys.platform == "win32" else p) != norm_ffmpeg
    ]
    new_path = os.pathsep.join([ffmpeg_dir_str, *filtered_parts])

    env_map = {
        "PIANOSHEET_APP_DIR": str(roots.app_dir),
        "PIANOSHEET_DATA_DIR": str(roots.data_dir),
        "PIANOSHEET_PYTHON_EXE": str(roots.app_dir / "runtime" / "python" / "python.exe"),
        "PIANOSHEET_MUSESCORE_EXE": str(
            roots.app_dir / "runtime" / "musescore" / "bin" / "MuseScore4.exe"
        ),
        "PIANOSHEET_SS2_DIR": str(roots.app_dir / "models" / "sheetsage2"),
        "PIANOSHEET_TRACK_A_MODELS_DIR": str(roots.app_dir / "models" / "track_a"),
        "PIANOSHEET_GUIDE_DIR": str(roots.app_dir / "guide"),
        "PIANOSHEET_FFMPEG_EXE": str(ffmpeg_dir / "ffmpeg.exe"),
        "HF_HOME": str(hf_home),
        "HF_MODULES_CACHE": str(hf_modules_cache),
        "TORCH_HOME": str(torch_home),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PATH": new_path,
    }
    os.environ.update(env_map)
    return env_map


def seed_sample_songs(seed_dir: Path, data_dir: Path) -> bool:
    """Copy bundled sample songs and raw uploads once without overwriting user data."""
    marker = data_dir / ".seeded"
    if marker.is_file() or not seed_dir.is_dir():
        return False

    data_dir.mkdir(parents=True, exist_ok=True)
    copied_any = False

    for child in sorted(seed_dir.iterdir(), key=lambda p: p.name):
        if child.is_dir() and child.name in _SEED_SONG_GROUPS:
            dst_group = data_dir / child.name
            dst_group.mkdir(parents=True, exist_ok=True)
            for item in sorted(child.iterdir(), key=lambda p: p.name):
                dst_item = dst_group / item.name
                if dst_item.exists():
                    continue
                if item.is_dir():
                    shutil.copytree(item, dst_item)
                    copied_any = True
                elif item.is_file():
                    shutil.copy2(item, dst_item)
                    copied_any = True
        elif child.is_dir():
            dst_group = data_dir / child.name
            dst_group.mkdir(parents=True, exist_ok=True)
            for src in sorted(child.rglob("*"), key=lambda p: str(p)):
                dst = dst_group / src.relative_to(child)
                if src.is_dir():
                    dst.mkdir(parents=True, exist_ok=True)
                elif src.is_file() and not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    copied_any = True
        elif child.is_file():
            dst = data_dir / child.name
            if not dst.exists():
                shutil.copy2(child, dst)
                copied_any = True

    marker_payload = {
        "version": APP_VERSION,
        "seeded_at": datetime.now(timezone.utc).isoformat(),
    }
    marker.write_text(
        json.dumps(marker_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return copied_any


def _kernel32():
    return ctypes.WinDLL("kernel32", use_last_error=True)


def _close_win_handle(handle: int | None) -> None:
    """Close a Windows kernel handle if non-null."""
    if sys.platform != "win32" or not handle:
        return
    k32 = _kernel32()
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.CloseHandle(wintypes.HANDLE(handle))


def acquire_single_instance_mutex(
    name: str = DEFAULT_MUTEX_NAME,
) -> tuple[int | None, bool]:
    """Acquire a named Windows Mutex for the lifetime of the desktop shell."""
    if sys.platform != "win32":
        return (None, True)
    k32 = _kernel32()
    k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CreateMutexW.restype = wintypes.HANDLE
    handle = k32.CreateMutexW(None, False, name)
    last_error = ctypes.get_last_error()
    if not handle:
        return (None, False)
    if last_error == _ERROR_ALREADY_EXISTS:
        _close_win_handle(int(handle))
        return (None, False)
    return (int(handle), True)


def create_kill_on_close_job(assign_self: bool = True) -> int | None:
    """Create a Windows Job Object configured with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE.

    When assign_self is True, assigns the current process so closing/killing the
    desktop shell atomically terminates every descendant process (python.exe,
    MuseScore4.exe, ffmpeg.exe). Note: closing the last handle of a self-assigned
    KILL_ON_JOB_CLOSE job terminates the calling process immediately.
    """
    if sys.platform != "win32":
        return None

    class _JobObjectBasicLimitInformation(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
            ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JobObjectExtendedLimitInformation(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JobObjectBasicLimitInformation),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    k32 = _kernel32()
    k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    k32.SetInformationJobObject.restype = wintypes.BOOL
    k32.GetCurrentProcess.argtypes = []
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.AssignProcessToJobObject.restype = wintypes.BOOL

    job = k32.CreateJobObjectW(None, None)
    if not job:
        return None

    info = _JobObjectExtendedLimitInformation()
    info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    ok = k32.SetInformationJobObject(
        job,
        _JOB_OBJECT_EXTENDED_LIMIT_INFO,
        ctypes.byref(info),
        ctypes.sizeof(info),
    )
    if not ok:
        err = ctypes.get_last_error()
        _close_win_handle(int(job))
        print(f"[warn] SetInformationJobObject failed (err={err})", file=sys.stderr)
        return None

    if assign_self:
        assigned = k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())
        if not assigned:
            err = ctypes.get_last_error()
            _close_win_handle(int(job))
            print(f"[warn] AssignProcessToJobObject failed (err={err})", file=sys.stderr)
            return None

    return int(job)


def signal_ready_event(event_name: str | None) -> None:
    """Signal the named launcher readiness event if provided."""
    if not event_name or sys.platform != "win32":
        return
    try:
        k32 = _kernel32()
        k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k32.OpenEventW.restype = wintypes.HANDLE
        k32.SetEvent.argtypes = [wintypes.HANDLE]
        k32.SetEvent.restype = wintypes.BOOL
        handle = k32.OpenEventW(_EVENT_MODIFY_STATE, False, event_name)
        if not handle:
            return
        try:
            k32.SetEvent(handle)
        finally:
            _close_win_handle(int(handle))
    except Exception as exc:
        print(f"[warn] signal_ready_event failed: {exc}", file=sys.stderr)


class DesktopApi:
    """JavaScript bridge exposed to the pywebview frontend."""

    def __init__(self, base_url: str) -> None:
        self._base_url = base_url.rstrip("/")

    def open_guide(self) -> None:
        """Open the offline user guide in the system default browser."""
        webbrowser.open(f"{self._base_url}/guide/")


def _rotate_log_if_needed(log_path: Path) -> None:
    try:
        if log_path.exists() and log_path.stat().st_size >= _LOG_MAX_BYTES:
            bak_path = log_path.with_suffix(log_path.suffix + ".bak")
            os.replace(log_path, bak_path)
    except OSError:
        pass


def _setup_logging(logs_dir: Path) -> tuple[Path, object | None]:
    """Configure desktop.log with 2 MB rotation and pythonw stdout/stderr capture."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "desktop.log"
    _rotate_log_if_needed(log_path)

    is_pythonw = Path(sys.executable).name.lower() == "pythonw.exe"
    if not (is_pythonw or sys.stdout is None or sys.stderr is None):
        return (log_path, None)

    stream = open(log_path, "a", encoding="utf-8", errors="replace", buffering=1)
    if is_pythonw or sys.stdout is None:
        sys.stdout = stream
    if is_pythonw or sys.stderr is None:
        sys.stderr = stream
    return (log_path, stream)


def _append_log_text(log_path: Path, text: str) -> None:
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        _rotate_log_if_needed(log_path)
        with open(log_path, "a", encoding="utf-8", errors="replace") as fh:
            fh.write(text)
    except OSError:
        pass


def _show_error_dialog(title: str, message: str) -> None:
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MessageBoxW.argtypes = [
            wintypes.HWND,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.UINT,
        ]
        user32.MessageBoxW.restype = ctypes.c_int
        user32.MessageBoxW(None, message, title, _MB_ICONERROR)
    except Exception:
        pass


def _start_hardware_probe(python_exe: Path) -> threading.Thread:
    """Probe CUDA/CPU in a short-lived child process without importing torch here."""

    def _probe_worker() -> None:
        try:
            target = python_exe if python_exe.is_file() else None
            info = probe_hardware_subprocess(target)
            dev = str(info.get("device") or "cpu")
            raw_name = info.get("gpu_name")
            # Write GPU name before resolved device so /api/health never sees
            # device="cuda" paired with a missing PIANOSHEET_GPU_NAME.
            if dev == "cuda" and isinstance(raw_name, str) and raw_name.strip():
                os.environ["PIANOSHEET_GPU_NAME"] = raw_name.strip()
            else:
                os.environ.pop("PIANOSHEET_GPU_NAME", None)
            os.environ["PIANOSHEET_RESOLVED_DEVICE"] = dev
        except Exception as exc:
            print(f"[warn] hardware probe failed: {exc}", file=sys.stderr)

    thread = threading.Thread(target=_probe_worker, name="hardware-probe", daemon=True)
    thread.start()
    return thread


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    default_root = Path(__file__).resolve().parent.parent.parent
    parser = argparse.ArgumentParser(description="PianoStudio native desktop shell")
    parser.add_argument(
        "--portable-root",
        default=str(default_root),
        help="Root directory of the portable PianoStudio folder",
    )
    parser.add_argument(
        "--ready-event",
        default=None,
        help="Optional Windows named Event to signal when the window is loaded",
    )
    parser.add_argument(
        "--headless-smoke",
        action="store_true",
        help="Start server, verify /api/health, and exit without opening a GUI window",
    )
    return parser.parse_args(argv)


def _fetch_health(base_url: str, timeout_s: float = 5.0) -> dict[str, object]:
    with urllib.request.urlopen(f"{base_url}/api/health", timeout=timeout_s) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    """Entry point for the PianoStudio native desktop shell."""
    global _OWNED_JOB_HANDLE

    args = _parse_args(argv)
    portable_root = Path(args.portable_root).resolve()
    headless_smoke = bool(args.headless_smoke)

    orig_stdout = sys.stdout
    orig_stderr = sys.stderr
    log_path = portable_root / "logs" / "desktop.log"
    log_stream: object | None = None
    mutex_handle: int | None = None
    job_handle: int | None = None
    app = None
    server = None
    server_thread: threading.Thread | None = None
    probe_thread: threading.Thread | None = None

    try:
        roots = resolve_runtime_roots(portable_root)
        log_path, log_stream = _setup_logging(roots.logs_dir)

        if not headless_smoke:
            mutex_handle, acquired = acquire_single_instance_mutex(DEFAULT_MUTEX_NAME)
            if not acquired:
                signal_ready_event(args.ready_event)
                return 0

        job_handle = create_kill_on_close_job(assign_self=not headless_smoke)
        if not headless_smoke and job_handle is not None:
            _OWNED_JOB_HANDLE = job_handle

        env_map = configure_offline_env(roots)
        roots.data_dir.mkdir(parents=True, exist_ok=True)
        roots.webview_dir.mkdir(parents=True, exist_ok=True)
        roots.logs_dir.mkdir(parents=True, exist_ok=True)

        seed_sample_songs(roots.app_dir / "seed_data", roots.data_dir)
        probe_thread = _start_hardware_probe(Path(env_map["PIANOSHEET_PYTHON_EXE"]))

        from pianosheet.ui import create_app

        app = create_app(
            results_root=roots.data_dir,
            guide_root=roots.app_dir / "guide",
        )
        server = make_server("127.0.0.1", 0, app, threaded=True)
        port = int(server.server_port)
        base_url = f"http://127.0.0.1:{port}"
        server_thread = threading.Thread(
            target=server.serve_forever,
            name="pianosheet-wsgi",
            daemon=True,
        )
        server_thread.start()

        if headless_smoke:
            health = _fetch_health(base_url)
            signal_ready_event(args.ready_event)
            summary = {
                "ok": bool(health.get("ok")),
                "port": port,
                "health": health,
                "fallback_to_localappdata": roots.fallback_to_localappdata,
            }
            print(json.dumps(summary, ensure_ascii=False))
            return 0 if summary["ok"] else 1

        import webview  # Lazy import: dev venv does not ship pywebview

        webview.settings["ALLOW_DOWNLOADS"] = True
        api = DesktopApi(base_url)
        window = webview.create_window(
            title="PianoStudio",
            url=base_url,
            width=1366,
            height=860,
            min_size=(960, 640),
            js_api=api,
        )
        window.events.loaded += lambda *_args: signal_ready_event(args.ready_event)
        webview.start(
            gui="edgechromium",
            private_mode=False,
            storage_path=str(roots.webview_dir),
        )
        return 0
    except Exception as exc:
        signal_ready_event(args.ready_event)
        tb = traceback.format_exc()
        stamp = datetime.now(timezone.utc).isoformat()
        _append_log_text(log_path, f"\n[{stamp}] UNHANDLED EXCEPTION\n{tb}\n")
        if log_stream is None and sys.stderr is not None:
            print(tb, file=sys.stderr)
        if not headless_smoke:
            _show_error_dialog(
                "PianoStudio 啟動錯誤",
                (
                    "PianoStudio 發生未預期的錯誤，無法繼續執行。\n\n"
                    f"詳細錯誤資訊已記錄至：\n{log_path}\n\n"
                    f"錯誤摘要：{exc}"
                ),
            )
        return 1
    finally:
        if app is not None and hasattr(app, "close_lan_share"):
            try:
                app.close_lan_share()
            except Exception:
                pass
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass
        if server_thread is not None:
            server_thread.join(timeout=5.0)
        if headless_smoke and probe_thread is not None:
            probe_thread.join(timeout=5.0)
        _close_win_handle(mutex_handle)
        if headless_smoke and job_handle is not None:
            _close_win_handle(job_handle)
        if log_stream is not None:
            try:
                log_stream.flush()
                log_stream.close()
            except Exception:
                pass
            sys.stdout = orig_stdout
            sys.stderr = orig_stderr


if __name__ == "__main__":
    sys.exit(main())
