"""Clean-room 5-gate verification suite for portable Windows PianoStudio package.

Usage:
    python tools/windows_pkg/verify_package.py --pkg-dir dist/PianoStudio [--skip-live-gui]
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pianosheet.common import APP_VERSION, subprocess_text_kwargs  # noqa: E402
from tools.windows_pkg.build_portable import (  # noqa: E402
    MERT_SNAPSHOT_GLOB,
    MSVC_RUNTIME_DLLS,
    REQUIRED_GUIDE_FILES,
    ROFORMER_INST_CKPT,
    ROFORMER_INST_YAML,
    SAMPLE_SONG_ID,
    default_forbidden_tokens,
    scan_for_dev_paths,
    validate_manifest,
)

if sys.platform == "win32":
    from ctypes import wintypes

_RUNTIME_SUBDIRS = ("Data", "WebView2", "logs", "cache")
_TH32CS_SNAPPROCESS = 0x00000002
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_WM_CLOSE = 0x0010


def _build_isolated_env(
    pkg_root: Path,
    iso_tmp: Path,
    *,
    cuda_visible_devices: str | None = None,
) -> dict[str, str]:
    """Construct a strictly isolated offline environment matching desktop.py."""
    app_dir = pkg_root / "app"
    user_profile = iso_tmp / "userprofile"
    local_appdata = iso_tmp / "localappdata"
    appdata = iso_tmp / "appdata"
    temp_dir = iso_tmp / "temp"
    cache_dir = iso_tmp / "cache"
    hf_modules = cache_dir / "hf_modules"
    data_dir = iso_tmp / "data"

    for d in (user_profile, local_appdata, appdata, temp_dir, hf_modules, data_dir):
        d.mkdir(parents=True, exist_ok=True)

    ffmpeg_dir = app_dir / "runtime" / "ffmpeg"
    py_exe = app_dir / "runtime" / "python" / "python.exe"
    sys_root = r"C:\Windows"
    drive, home_path = os.path.splitdrive(str(user_profile))

    env: dict[str, str] = {
        "SYSTEMROOT": sys_root,
        "WINDIR": sys_root,
        "SYSTEMDRIVE": "C:",
        "COMSPEC": os.path.join(sys_root, "System32", "cmd.exe"),
        "PATHEXT": ".COM;.EXE;.BAT;.CMD",
        "NUMBER_OF_PROCESSORS": os.environ.get("NUMBER_OF_PROCESSORS", "4"),
        "PROCESSOR_ARCHITECTURE": os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64"),
        "USERNAME": os.environ.get("USERNAME", "CleanRoomUser"),
        "USERPROFILE": str(user_profile),
        "HOME": str(user_profile),
        "HOMEDRIVE": drive or "C:",
        "HOMEPATH": home_path or str(user_profile),
        "LOCALAPPDATA": str(local_appdata),
        "APPDATA": str(appdata),
        "TEMP": str(temp_dir),
        "TMP": str(temp_dir),
        "PATH": os.pathsep.join([str(ffmpeg_dir), r"C:\Windows\System32", r"C:\Windows"]),
        "PYTHONPATH": str(app_dir),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PIANOSHEET_APP_DIR": str(app_dir),
        "PIANOSHEET_DATA_DIR": str(data_dir),
        "PIANOSHEET_PYTHON_EXE": str(py_exe),
        "PIANOSHEET_MUSESCORE_EXE": str(
            app_dir / "runtime" / "musescore" / "bin" / "MuseScore4.exe"
        ),
        "PIANOSHEET_SS2_DIR": str(app_dir / "models" / "sheetsage2"),
        "PIANOSHEET_TRACK_A_MODELS_DIR": str(app_dir / "models" / "track_a"),
        "PIANOSHEET_GUIDE_DIR": str(app_dir / "guide"),
        "PIANOSHEET_FFMPEG_EXE": str(ffmpeg_dir / "ffmpeg.exe"),
        "HF_HOME": str(app_dir / "models" / "hf_cache"),
        "HF_MODULES_CACHE": str(hf_modules),
        "TORCH_HOME": str(app_dir / "models" / "torch_cache"),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    }
    if cuda_visible_devices is not None:
        env["CUDA_VISIBLE_DEVICES"] = cuda_visible_devices
    return env


def _run_pkg_python(
    pkg_root: Path,
    env: dict[str, str],
    code: str,
    *,
    timeout_s: int = 300,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    py_exe = pkg_root / "app" / "runtime" / "python" / "python.exe"
    return subprocess.run(
        [str(py_exe), "-c", code],
        cwd=str(cwd or pkg_root),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
        **subprocess_text_kwargs(),
    )


def _extract_last_json(stdout: str) -> dict[str, object]:
    for line in reversed((stdout or "").splitlines()):
        stripped = line.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            return json.loads(stripped)
    raise AssertionError(f"No JSON line found in stdout:\n{(stdout or '')[-1500:]}")


def _assert_proc_ok(proc: subprocess.CompletedProcess[str], label: str) -> None:
    if proc.returncode != 0:
        out_tail = (proc.stdout or "").strip()[-1500:]
        err_tail = (proc.stderr or "").strip()[-1500:]
        raise AssertionError(
            f"{label} failed (exit={proc.returncode})\n"
            f"--- stdout tail ---\n{out_tail}\n"
            f"--- stderr tail ---\n{err_tail}"
        )


def _mirror_package_to_unicode_root(pkg_dir: Path, dst_root: Path) -> str:
    """Mirror pkg_dir/app + top-level launcher into dst_root using hardlinks when possible."""
    dst_root.mkdir(parents=True, exist_ok=True)
    src_drive = os.path.splitdrive(str(pkg_dir.resolve()))[0].lower()
    dst_drive = os.path.splitdrive(str(dst_root.resolve()))[0].lower()
    use_hardlink = src_drive == dst_drive
    mode = "hardlink" if use_hardlink else "copy"

    for entry in sorted(pkg_dir.iterdir(), key=lambda p: p.name):
        if entry.name in _RUNTIME_SUBDIRS:
            continue
        dst_entry = dst_root / entry.name
        if entry.is_file():
            if use_hardlink:
                try:
                    os.link(entry, dst_entry)
                    continue
                except OSError:
                    mode = "copy"
            shutil.copy2(entry, dst_entry)
        elif entry.is_dir():
            for root, dirs, files in os.walk(entry):
                rel = Path(root).relative_to(pkg_dir)
                target_dir = dst_root / rel
                target_dir.mkdir(parents=True, exist_ok=True)
                dirs.sort()
                for fname in sorted(files):
                    src_fp = Path(root) / fname
                    dst_fp = target_dir / fname
                    if use_hardlink:
                        try:
                            os.link(src_fp, dst_fp)
                            continue
                        except OSError:
                            mode = "copy"
                    shutil.copy2(src_fp, dst_fp)
    return mode


def _cut_audio_clip(ffmpeg_exe: Path, src_audio: Path, dst_wav: Path, start_s: int, duration_s: int) -> None:
    dst_wav.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            str(ffmpeg_exe),
            "-y",
            "-loglevel",
            "error",
            "-ss",
            str(start_s),
            "-t",
            str(duration_s),
            "-i",
            str(src_audio),
            "-ac",
            "2",
            "-ar",
            "44100",
            str(dst_wav),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        **subprocess_text_kwargs(),
    )
    _assert_proc_ok(proc, f"ffmpeg cut {duration_s}s clip")
    if not dst_wav.is_file() or dst_wav.stat().st_size <= 4096:
        raise AssertionError(f"Cut clip invalid: {dst_wav}")


def _remove_dir_retry(path: Path, retries: int = 10, delay_s: float = 0.5) -> None:
    if not path.exists():
        return
    for attempt in range(retries):
        try:
            shutil.rmtree(path)
            return
        except OSError:
            if attempt == retries - 1:
                shutil.rmtree(path, ignore_errors=True)
                return
            time.sleep(delay_s)


def _list_pkg_python_processes(pkg_dir: Path) -> list[tuple[int, str, str]]:
    """Return [(pid, name, exe_path)] for pythonw.exe/python.exe located under pkg_dir."""
    if sys.platform != "win32":
        return []

    class _ProcessEntry32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    k32.Process32FirstW.restype = wintypes.BOOL
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32W)]
    k32.Process32NextW.restype = wintypes.BOOL
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    norm_root = os.path.normcase(os.path.abspath(str(pkg_dir)))
    if not norm_root.endswith(os.sep):
        norm_root += os.sep

    snap = k32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snap == wintypes.HANDLE(-1).value or not snap:
        return []

    matches: list[tuple[int, str, str]] = []
    try:
        pe = _ProcessEntry32W()
        pe.dwSize = ctypes.sizeof(_ProcessEntry32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(pe))
        while ok:
            name_low = pe.szExeFile.lower()
            if name_low in ("pythonw.exe", "python.exe", "pianostudio.exe"):
                pid = int(pe.th32ProcessID)
                proc = k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                if proc:
                    try:
                        buf = ctypes.create_unicode_buffer(32768)
                        size = wintypes.DWORD(len(buf))
                        if k32.QueryFullProcessImageNameW(proc, 0, buf, ctypes.byref(size)):
                            exe_path = buf.value
                            norm_exe = os.path.normcase(os.path.abspath(exe_path))
                            if norm_exe.startswith(norm_root):
                                matches.append((pid, name_low, exe_path))
                    finally:
                        k32.CloseHandle(proc)
            ok = k32.Process32NextW(snap, ctypes.byref(pe))
    finally:
        k32.CloseHandle(snap)
    return matches


def _find_visible_windows_for_pids(target_pids: set[int]) -> list[tuple[int, int, str, str]]:
    """Return [(hwnd, pid, class_name, title)] for visible top-level windows of target_pids."""
    if sys.platform != "win32" or not target_pids:
        return []

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_proc_type, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int

    found: list[tuple[int, int, str, str]] = []

    def _callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) not in target_pids:
            return True
        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, len(cls_buf))
        tlen = user32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(max(1, tlen + 1))
        user32.GetWindowTextW(hwnd, title_buf, len(title_buf))
        found.append((int(hwnd), int(pid.value), cls_buf.value, title_buf.value))
        return True

    user32.EnumWindows(enum_proc_type(_callback), 0)
    return found


def _post_wm_close(hwnd: int) -> None:
    if sys.platform != "win32":
        return
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.PostMessageW(wintypes.HWND(hwnd), _WM_CLOSE, 0, 0)


def _terminate_pid(pid: int) -> None:
    if sys.platform != "win32":
        return
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    handle = k32.OpenProcess(0x0001, False, pid)
    if handle:
        try:
            k32.TerminateProcess(handle, 1)
        finally:
            k32.CloseHandle(handle)


def _has_cuda_gpu(pkg_dir: Path) -> tuple[bool, str | None]:
    with tempfile.TemporaryDirectory(prefix="ps_vgpu_") as td:
        env = _build_isolated_env(pkg_dir, Path(td))
        code = (
            "import json\n"
            "from pianosheet.common import probe_hardware_subprocess\n"
            "print(json.dumps(probe_hardware_subprocess()))\n"
        )
        proc = _run_pkg_python(pkg_dir, env, code, timeout_s=60)
        if proc.returncode != 0:
            err_tail = (proc.stderr or proc.stdout or "").strip()[-400:]
            raise AssertionError(
                f"CUDA GPU probe subprocess failed (rc={proc.returncode}): {err_tail}"
            )
        info = _extract_last_json(proc.stdout)
        return info.get("device") == "cuda", info.get("gpu_name")  # type: ignore[return-value]


def gate1_static_manifest_and_leaks(pkg_dir: Path) -> str:
    """Gate 1: manifest, 8 models/binaries, 8 VC++ DLLs, guide, seed, and leak scan."""
    manifest_errs = validate_manifest(pkg_dir)
    if manifest_errs:
        raise AssertionError(f"validate_manifest failed: {manifest_errs[:10]}")

    py_dir = pkg_dir / "app" / "runtime" / "python"
    pyvenv_hits = list(py_dir.rglob("pyvenv.cfg"))
    if pyvenv_hits:
        raise AssertionError(f"Found forbidden pyvenv.cfg: {pyvenv_hits}")

    scripts_dir = py_dir / "Scripts"
    if scripts_dir.is_dir():
        exe_hits = list(scripts_dir.glob("*.exe"))
        if exe_hits:
            raise AssertionError(f"Found forbidden Scripts/*.exe: {exe_hits}")

    base_tokens = default_forbidden_tokens(include_musescore=False)
    strict_tokens = default_forbidden_tokens(include_musescore=True)
    scan_targets = (
        ("site-packages", py_dir / "Lib" / "site-packages", strict_tokens),
        ("Scripts", scripts_dir, strict_tokens),
        ("pianosheet", pkg_dir / "app" / "pianosheet", base_tokens),
        ("seed_data", pkg_dir / "app" / "seed_data", strict_tokens),
    )
    all_leaks: list[str] = []
    for label, target, tokens in scan_targets:
        if target.exists():
            hits = scan_for_dev_paths(target, tokens)
            if hits:
                all_leaks.extend(f"[{label}] {h}" for h in hits[:10])
    if all_leaks:
        raise AssertionError(f"Dev-path leak(s) found: {all_leaks[:10]}")

    mert_hits = [p for p in pkg_dir.glob(MERT_SNAPSHOT_GLOB) if p.is_file() and p.stat().st_size > 0]
    if not mert_hits:
        raise AssertionError("Missing non-empty MERT-v2-FullSong model.safetensors")

    components_8 = (
        ("MERT-v2-FullSong", mert_hits[0]),
        ("SheetSage2", pkg_dir / "app" / "models" / "sheetsage2" / "model.safetensors"),
        ("BS-Roformer-SW.ckpt", pkg_dir / "app" / "models" / "track_a" / "BS-Roformer-SW.ckpt"),
        (ROFORMER_INST_CKPT, pkg_dir / "app" / "models" / "track_a" / ROFORMER_INST_CKPT),
        ("model.pt", pkg_dir / "app" / "models" / "torch_cache" / "hub" / "checkpoints" / "model.pt"),
        (
            "beat_this-final0.ckpt",
            pkg_dir / "app" / "models" / "torch_cache" / "hub" / "checkpoints" / "beat_this-final0.ckpt",
        ),
        ("MuseScore4.exe", pkg_dir / "app" / "runtime" / "musescore" / "bin" / "MuseScore4.exe"),
        ("ffmpeg.exe", pkg_dir / "app" / "runtime" / "ffmpeg" / "ffmpeg.exe"),
    )
    for label, fp in components_8:
        if not fp.is_file() or fp.stat().st_size <= 0:
            raise AssertionError(f"Missing or empty component {label}: {fp}")

    inst_yaml = pkg_dir / "app" / "models" / "track_a" / ROFORMER_INST_YAML
    if not inst_yaml.is_file() or inst_yaml.stat().st_size <= 0:
        raise AssertionError(f"Missing or empty {ROFORMER_INST_YAML}: {inst_yaml}")

    for dll in MSVC_RUNTIME_DLLS:
        dll_path = py_dir / dll
        if not dll_path.is_file() or dll_path.stat().st_size <= 0:
            raise AssertionError(f"Missing or empty VC++ runtime DLL: {dll_path}")

    guide_dir = pkg_dir / "app" / "guide"
    for gf in REQUIRED_GUIDE_FILES:
        gp = guide_dir / gf
        if not gp.is_file() or gp.stat().st_size <= 0:
            raise AssertionError(f"Missing or empty guide artifact: {gp}")

    seed_mp3 = pkg_dir / "app" / "seed_data" / "ui-uploads" / f"{SAMPLE_SONG_ID}.mp3"
    if not seed_mp3.is_file() or seed_mp3.stat().st_size <= 0:
        raise AssertionError(f"Missing or empty seed audio: {seed_mp3}")

    seed_rep = pkg_dir / "app" / "seed_data" / "v2-track-a" / SAMPLE_SONG_ID / "report.json"
    rep_data = json.loads(seed_rep.read_text(encoding="utf-8"))
    if rep_data.get("audio_path") is not None:
        raise AssertionError(f"Seed report.json audio_path not normalized: {rep_data.get('audio_path')!r}")
    if isinstance(rep_data.get("separation"), dict) and rep_data["separation"].get("piano_path") is not None:
        raise AssertionError(
            f"Seed report.json separation.piano_path not normalized: {rep_data['separation'].get('piano_path')!r}"
        )

    launcher_exe = pkg_dir / "PianoStudio.exe"
    with tempfile.TemporaryDirectory(prefix="ps_v1_") as td:
        env = _build_isolated_env(pkg_dir, Path(td))
        chk = subprocess.run(
            [str(launcher_exe), "--check-only"],
            cwd=str(pkg_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            **subprocess_text_kwargs(),
        )
        _assert_proc_ok(chk, "PianoStudio.exe --check-only")

    return (
        f"manifest OK, 0 leaks, 0 pyvenv.cfg, 0 Scripts/*.exe, "
        f"8/8 models+binaries, {len(MSVC_RUNTIME_DLLS)}/8 VC++ DLLs, "
        f"{len(REQUIRED_GUIDE_FILES)}/{len(REQUIRED_GUIDE_FILES)} guide files, seed MP3+normalized report, --check-only OK"
    )


def gate2_headless_seeding_simplify_guide_readonly(pkg_dir: Path) -> str:
    """Gate 2: Unicode+spaces root, --headless-smoke, /guide Range 206, seeding, simplify, read-only fallback."""
    unicode_base = Path(tempfile.mkdtemp(prefix="ps_v2_", dir=str(pkg_dir.parent)))
    unicode_root = unicode_base / "鋼琴譜 PianoStudio"
    ro_dir = Path(tempfile.mkdtemp(prefix="ps_v2_ro_"))
    deny_principal = "*S-1-1-0"
    try:
        mirror_mode = _mirror_package_to_unicode_root(pkg_dir, unicode_root)
        with tempfile.TemporaryDirectory(prefix="ps_v2_iso_") as td:
            iso_tmp = Path(td)
            env = _build_isolated_env(unicode_root, iso_tmp)
            py_exe = unicode_root / "app" / "runtime" / "python" / "python.exe"

            # 1) First --headless-smoke run (triggers seeding)
            smoke1 = subprocess.run(
                [str(py_exe), "-m", "pianosheet.desktop", "--portable-root", str(unicode_root), "--headless-smoke"],
                cwd=str(unicode_root),
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
                **subprocess_text_kwargs(),
            )
            _assert_proc_ok(smoke1, "desktop.py --headless-smoke (run 1)")
            s1 = _extract_last_json(smoke1.stdout)
            if not s1.get("ok") or s1.get("fallback_to_localappdata"):
                raise AssertionError(f"Unexpected headless-smoke summary: {s1}")
            health = s1.get("health") or {}
            if not isinstance(health, dict) or not health.get("ok") or not health.get("offline_mode"):
                raise AssertionError(f"Unexpected /api/health payload: {health}")
            if health.get("version") != APP_VERSION:
                raise AssertionError(f"Version mismatch: {health.get('version')} != {APP_VERSION}")

            # 2) Verify /api/health and /guide/ HTTP Range 206 on live WSGI server
            guide_code = r"""
import json, threading, urllib.request
from pathlib import Path
from werkzeug.serving import make_server
from pianosheet.desktop import resolve_runtime_roots, configure_offline_env
from pianosheet.ui import create_app

root = Path(r"__ROOT__")
roots = resolve_runtime_roots(root)
configure_offline_env(roots)
app = create_app(results_root=roots.data_dir, guide_root=roots.app_dir / "guide")
server = make_server("127.0.0.1", 0, app, threaded=True)
t = threading.Thread(target=server.serve_forever, daemon=True)
t.start()
base = f"http://127.0.0.1:{server.server_port}"
try:
    with urllib.request.urlopen(f"{base}/api/health", timeout=10) as r:
        h_status = r.status
        h_body = json.loads(r.read().decode("utf-8"))
    with urllib.request.urlopen(f"{base}/guide/", timeout=10) as r:
        g_status = r.status
        g_len = len(r.read())
    req = urllib.request.Request(
        f"{base}/guide/01-feature-overview.mp4",
        headers={"Range": "bytes=0-1023"},
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        mp4_status = r.status
        mp4_cr = r.headers.get("Content-Range", "")
        mp4_len = len(r.read())
    with urllib.request.urlopen(f"{base}/guide/PianoStudio-User-Guide.pdf", timeout=10) as r:
        pdf_status = r.status
        pdf_head = r.read(5)
    print(json.dumps({
        "h_status": h_status, "h_ok": bool(h_body.get("ok")),
        "h_offline": bool(h_body.get("offline_mode")),
        "g_status": g_status, "g_len": g_len,
        "mp4_status": mp4_status, "mp4_cr": mp4_cr, "mp4_len": mp4_len,
        "pdf_status": pdf_status, "pdf_sig": pdf_head.decode("ascii", errors="replace"),
    }))
finally:
    server.shutdown()
    server.server_close()
    t.join(timeout=5)
""".replace("__ROOT__", str(unicode_root))
            g_proc = _run_pkg_python(unicode_root, env, guide_code, timeout_s=60)
            _assert_proc_ok(g_proc, "/api/health + /guide Range check")
            g_res = _extract_last_json(g_proc.stdout)
            if g_res.get("h_status") != 200 or not g_res.get("h_ok") or not g_res.get("h_offline"):
                raise AssertionError(f"/api/health failed: {g_res}")
            if g_res.get("g_status") != 200 or int(g_res.get("g_len") or 0) <= 0:
                raise AssertionError(f"/guide/ failed: {g_res}")
            if (
                g_res.get("mp4_status") != 206
                or not str(g_res.get("mp4_cr", "")).startswith("bytes 0-1023/")
                or g_res.get("mp4_len") != 1024
            ):
                raise AssertionError(f"/guide/*.mp4 Range 206 failed: {g_res}")
            if g_res.get("pdf_status") != 200 or g_res.get("pdf_sig") != "%PDF-":
                raise AssertionError(f"/guide PDF failed: {g_res}")

            # 3) Verify seeding files
            seeded_marker = unicode_root / "Data" / ".seeded"
            seeded_song_dir = unicode_root / "Data" / "v2-track-a" / SAMPLE_SONG_ID
            seeded_mp3 = unicode_root / "Data" / "ui-uploads" / f"{SAMPLE_SONG_ID}.mp3"
            if not seeded_marker.is_file():
                raise AssertionError(f"Missing {seeded_marker}")
            if not seeded_song_dir.is_dir() or not (seeded_song_dir / "report.json").is_file():
                raise AssertionError(f"Missing seeded song dir: {seeded_song_dir}")
            if not seeded_mp3.is_file() or seeded_mp3.stat().st_size <= 0:
                raise AssertionError(f"Missing seeded upload mp3: {seeded_mp3}")

            # 4) Run real simplify.generate_variant on seeded song
            simplify_code = r"""
import json
from pathlib import Path
from pianosheet.desktop import resolve_runtime_roots, configure_offline_env
from pianosheet.simplify import generate_variant

root = Path(r"__ROOT__")
roots = resolve_runtime_roots(root)
configure_offline_env(roots)
rep = generate_variant(
    song_id="__SID__",
    profile="accomp_novice",
    key_mode="original",
    fingering=True,
    results_root=roots.data_dir,
    force=True,
)
out_dir = Path(rep["out_dir"])
print(json.dumps({
    "aliased": bool(rep.get("aliased_track_a")),
    "audio_path": rep.get("audio_path"),
    "pdf_ok": bool(rep.get("outputs", {}).get("piano_pdf", {}).get("ok")),
    "pdf_pages": rep.get("outputs", {}).get("piano_pdf", {}).get("pages"),
    "wav_ok": bool(rep.get("outputs", {}).get("piano_wav", {}).get("ok")),
    "wav_dur": rep.get("outputs", {}).get("piano_wav", {}).get("duration_s"),
    "cmp_ok": bool(rep.get("outputs", {}).get("compare_wav", {}).get("ok")),
    "rt_ok": bool(rep.get("roundtrip", {}).get("piano", {}).get("ok")),
    "pdf_exists": (out_dir / "__SID__.piano.pdf").is_file(),
    "wav_exists": (out_dir / "__SID__.piano.wav").is_file(),
}))
""".replace("__ROOT__", str(unicode_root)).replace("__SID__", SAMPLE_SONG_ID)
            simp_proc = _run_pkg_python(unicode_root, env, simplify_code, timeout_s=300)
            _assert_proc_ok(simp_proc, "simplify.generate_variant")
            sr = _extract_last_json(simp_proc.stdout)
            if sr.get("aliased"):
                raise AssertionError(f"Expected non-aliased variant, got: {sr}")
            resolved_audio = sr.get("audio_path")
            if not resolved_audio or Path(str(resolved_audio)).resolve() != seeded_mp3.resolve():
                raise AssertionError(f"Audio path resolution mismatch: {resolved_audio!r} vs {seeded_mp3}")
            if not (sr.get("pdf_ok") and sr.get("pdf_exists") and sr.get("wav_ok") and sr.get("wav_exists")):
                raise AssertionError(f"Simplify PDF/WAV failed: {sr}")
            if not sr.get("cmp_ok") or not sr.get("rt_ok"):
                raise AssertionError(f"Simplify compare/roundtrip failed: {sr}")

            # 5) Delete sample song and verify re-run does NOT re-seed
            shutil.rmtree(seeded_song_dir)
            seeded_mp3.unlink()
            smoke2 = subprocess.run(
                [str(py_exe), "-m", "pianosheet.desktop", "--portable-root", str(unicode_root), "--headless-smoke"],
                cwd=str(unicode_root),
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
                **subprocess_text_kwargs(),
            )
            _assert_proc_ok(smoke2, "desktop.py --headless-smoke (run 2)")
            if not seeded_marker.is_file():
                raise AssertionError("Data/.seeded marker disappeared after re-run")
            if seeded_song_dir.exists() or seeded_mp3.exists():
                raise AssertionError("Deleted sample song was unexpectedly re-seeded!")

            # 6) Read-only directory fallback via icacls
            icacls_deny = subprocess.run(
                ["icacls", str(ro_dir), "/deny", f"{deny_principal}:(OI)(CI)(W)"],
                capture_output=True,
                text=True,
                check=False,
                **subprocess_text_kwargs(),
            )
            _assert_proc_ok(icacls_deny, "icacls /deny write")
            ro_code = r"""
import json, tempfile
from pathlib import Path
from pianosheet.desktop import resolve_runtime_roots, configure_offline_env

ro = Path(r"__RO__")
roots = resolve_runtime_roots(ro)
env_map = configure_offline_env(roots)
hf_mod = Path(env_map["HF_MODULES_CACHE"])
with tempfile.NamedTemporaryFile(dir=hf_mod, prefix="probe_", delete=True) as tf:
    tf.write(b"ok")
    tf.flush()
print(json.dumps({
    "fallback": roots.fallback_to_localappdata,
    "data_dir": str(roots.data_dir),
    "cache_dir": str(roots.cache_dir),
    "hf_modules_cache": str(hf_mod),
}))
""".replace("__RO__", str(ro_dir))
            ro_proc = _run_pkg_python(unicode_root, env, ro_code, timeout_s=60)
            _assert_proc_ok(ro_proc, "read-only fallback check")
            ro_res = _extract_last_json(ro_proc.stdout)
            expected_base = iso_tmp / "localappdata" / "PianoStudio"
            if not ro_res.get("fallback"):
                raise AssertionError(f"Expected fallback_to_localappdata=True, got: {ro_res}")
            if Path(str(ro_res["data_dir"])).resolve() != (expected_base / "Data").resolve():
                raise AssertionError(f"Unexpected fallback data_dir: {ro_res}")
            if Path(str(ro_res["hf_modules_cache"])).resolve() != (
                expected_base / "cache" / "hf_modules"
            ).resolve():
                raise AssertionError(f"Unexpected fallback HF_MODULES_CACHE: {ro_res}")

        return (
            f"Unicode+spaces ({mirror_mode}), /api/health OK, /guide Range 206 OK, "
            f"seeded+no-reseed OK, simplify PDF={sr['pdf_pages']}p WAV={sr['wav_dur']}s cmp=OK, "
            f"icacls read-only fallback OK"
        )
    finally:
        subprocess.run(
            ["icacls", str(ro_dir), "/remove:d", deny_principal],
            capture_output=True,
            text=True,
            check=False,
            **subprocess_text_kwargs(),
        )
        _remove_dir_retry(ro_dir)
        _remove_dir_retry(unicode_base)


def gate3_gpu_pipeline_smoke(pkg_dir: Path) -> tuple[str, str]:
    """Gate 3: Offline GPU pipeline smoke (auto-SKIP when host has no CUDA GPU)."""
    has_cuda, gpu_name = _has_cuda_gpu(pkg_dir)
    if not has_cuda:
        return "SKIP", "no CUDA GPU detected in isolated runtime"

    with tempfile.TemporaryDirectory(prefix="ps_v3_") as td:
        iso_tmp = Path(td)
        env = _build_isolated_env(pkg_dir, iso_tmp)
        ffmpeg_exe = pkg_dir / "app" / "runtime" / "ffmpeg" / "ffmpeg.exe"
        src_mp3 = pkg_dir / "app" / "seed_data" / "ui-uploads" / f"{SAMPLE_SONG_ID}.mp3"
        clip_15 = iso_tmp / "clip_15s.wav"
        clip_10 = iso_tmp / "clip_10s.wav"
        _cut_audio_clip(ffmpeg_exe, src_mp3, clip_15, start_s=15, duration_s=15)
        _cut_audio_clip(ffmpeg_exe, src_mp3, clip_10, start_s=15, duration_s=10)

        code = r"""
import json
from pathlib import Path
from pianosheet.common import detect_torch_device
from pianosheet.lyrics_worker import run_worker_request
from pianosheet.piano_quantize import _run_beat_this_fallback
from pianosheet.track_a import process_song as track_a_process
from pianosheet.track_b import process_song as track_b_process

work = Path(r"__WORK__")
clip15 = Path(r"__CLIP15__")
clip10 = Path(r"__CLIP10__")

dev = detect_torch_device("auto")
assert dev == "cuda", f"Expected cuda, got {dev}"

# 1) Track B (15s) including MuseScore PDF/WAV
tb_rep = track_b_process(
    song_id="smoke_tb_gpu",
    title="Smoke Track B GPU",
    audio_path=clip15,
    ss2_dir=work / "tb_ss2",
    out_dir=work / "tb_out",
    vocal_octave_shift="auto",
    no_pdf=False,
    no_wav=False,
)
assert tb_rep["roundtrip"]["piano"]["ok"], tb_rep["roundtrip"]
assert tb_rep["outputs"]["piano_pdf"]["ok"], tb_rep["outputs"]["piano_pdf"]
assert tb_rep["outputs"]["piano_wav"]["ok"], tb_rep["outputs"]["piano_wav"]

# 2) Track A sep_mode="piano" (10s) -> BS-Roformer-SW + Transkun + Beat This! + MuseScore PDF/WAV
ta_p = track_a_process(
    song_id="smoke_ta_piano_gpu",
    title="Smoke Track A Piano GPU",
    audio_path=clip10,
    sep_mode="piano",
    ss2_dir=None,
    stage0_json=None,
    out_dir=work / "ta_out",
    min_velocity=20,
    device="cuda",
    no_pdf=False,
    no_wav=False,
    force=True,
)
assert ta_p["roundtrip"]["piano"]["ok"], ta_p["roundtrip"]
assert ta_p["outputs"]["piano_pdf"]["ok"], ta_p["outputs"]["piano_pdf"]
assert ta_p["outputs"]["piano_wav"]["ok"], ta_p["outputs"]["piano_wav"]
assert ta_p["grid_source"].startswith("beat_this:"), ta_p["grid_source"]

# 3) Track A sep_mode="instrumental" (10s) -> Viperx ep_317 + Transkun + Beat This! + MuseScore PDF/WAV
ta_i = track_a_process(
    song_id="smoke_ta_inst_gpu",
    title="Smoke Track A Inst GPU",
    audio_path=clip10,
    sep_mode="instrumental",
    ss2_dir=None,
    stage0_json=None,
    out_dir=work / "ta_out",
    min_velocity=20,
    device="cuda",
    no_pdf=False,
    no_wav=False,
    force=True,
)
assert ta_i["roundtrip"]["piano"]["ok"], ta_i["roundtrip"]
assert ta_i["outputs"]["piano_pdf"]["ok"], ta_i["outputs"]["piano_pdf"]
assert ta_i["outputs"]["piano_wav"]["ok"], ta_i["outputs"]["piano_wav"]
assert "ep_317" in str(ta_i["separation"].get("model")), ta_i["separation"]

# 4) Explicit Beat This! solo fallback
beats, downbeats = _run_beat_this_fallback(clip10)
assert len(beats) >= 2, f"Too few beats: {beats}"

# 5) MMS_FA lyrics alignment on GPU
stanzas = [{
    "source_idx": 0,
    "lines": [
        {"id": "l0", "tokens": [
            {"surface": "hello", "align_token": "hello"},
            {"surface": "world", "align_token": "world"},
        ]},
        {"id": "l1", "tokens": [
            {"surface": "piano", "align_token": "piano"},
            {"surface": "music", "align_token": "music"},
        ]},
    ],
}]
lyr = run_worker_request({"vocals_path": str(clip10), "stanzas": stanzas, "device": "auto"})
assert lyr["device_used"] == "cuda", lyr
assert len(lyr["syllables"]) == 4, lyr

print(json.dumps({
    "device": dev,
    "tb_pdf_pages": tb_rep["outputs"]["piano_pdf"]["pages"],
    "tb_wav_dur": tb_rep["outputs"]["piano_wav"]["duration_s"],
    "ta_piano_notes": ta_p["hand_split"]["lh_notes"] + ta_p["hand_split"]["rh_notes"],
    "ta_piano_rms": ta_p["separation"].get("rms_ratio"),
    "ta_inst_notes": ta_i["hand_split"]["lh_notes"] + ta_i["hand_split"]["rh_notes"],
    "ta_inst_model": ta_i["separation"].get("model"),
    "beats": len(beats),
    "downbeats": len(downbeats),
    "lyrics_device": lyr["device_used"],
    "lyrics_syls": len(lyr["syllables"]),
}))
""".replace("__WORK__", str(iso_tmp / "work")).replace("__CLIP15__", str(clip_15)).replace("__CLIP10__", str(clip_10))
        proc = _run_pkg_python(pkg_dir, env, code, timeout_s=900)
        _assert_proc_ok(proc, "Gate 3 GPU offline pipeline")
        res = _extract_last_json(proc.stdout)
        return (
            "PASS",
            f"GPU={gpu_name or 'cuda'}, TrackB(15s)={res['tb_pdf_pages']}p/{res['tb_wav_dur']}s, "
            f"TrackA piano={res['ta_piano_notes']}n (rms={res['ta_piano_rms']}), "
            f"inst(ep_317)={res['ta_inst_notes']}n, BeatThis={res['beats']}b/{res['downbeats']}db, "
            f"MMS_FA={res['lyrics_syls']}syl({res['lyrics_device']})",
        )


def gate4_cpu_pipeline_smoke(pkg_dir: Path) -> str:
    """Gate 4: Offline CPU pipeline smoke (CUDA_VISIBLE_DEVICES=-1)."""
    with tempfile.TemporaryDirectory(prefix="ps_v4_") as td:
        iso_tmp = Path(td)
        env = _build_isolated_env(pkg_dir, iso_tmp, cuda_visible_devices="-1")
        ffmpeg_exe = pkg_dir / "app" / "runtime" / "ffmpeg" / "ffmpeg.exe"
        src_mp3 = pkg_dir / "app" / "seed_data" / "ui-uploads" / f"{SAMPLE_SONG_ID}.mp3"
        clip_15 = iso_tmp / "clip_15s.wav"
        clip_10 = iso_tmp / "clip_10s.wav"
        _cut_audio_clip(ffmpeg_exe, src_mp3, clip_15, start_s=15, duration_s=15)
        _cut_audio_clip(ffmpeg_exe, src_mp3, clip_10, start_s=15, duration_s=10)

        code = r"""
import json
from pathlib import Path
from pianosheet.common import detect_torch_device
from pianosheet.lyrics_worker import run_worker_request
from pianosheet.piano_quantize import _run_beat_this_fallback
from pianosheet.track_b import process_song as track_b_process
from pianosheet.transkun_adapter import load_transkun_notes, run_transkun

work = Path(r"__WORK__")
clip15 = Path(r"__CLIP15__")
clip10 = Path(r"__CLIP10__")

dev = detect_torch_device("auto")
assert dev == "cpu", f"Expected cpu under CUDA_VISIBLE_DEVICES=-1, got {dev}"

# 1) Track B (15s) on CPU (with PDF/WAV)
tb_rep = track_b_process(
    song_id="smoke_tb_cpu",
    title="Smoke Track B CPU",
    audio_path=clip15,
    ss2_dir=work / "tb_ss2",
    out_dir=work / "tb_out",
    vocal_octave_shift="auto",
    no_pdf=False,
    no_wav=False,
)
assert tb_rep["roundtrip"]["piano"]["ok"], tb_rep["roundtrip"]
assert tb_rep["outputs"]["piano_pdf"]["ok"], tb_rep["outputs"]["piano_pdf"]
assert tb_rep["outputs"]["piano_wav"]["ok"], tb_rep["outputs"]["piano_wav"]

# 2) Beat This! on CPU
beats, downbeats = _run_beat_this_fallback(clip10)
assert len(beats) >= 2, f"Too few beats on CPU: {beats}"

# 3) Transkun V2 on CPU (device="auto" must resolve to cpu)
mid_path = work / "tk_cpu.mid"
run_transkun(clip10, mid_path, device="auto", force=True, timeout_s=300)
notes, tk_stats = load_transkun_notes(mid_path)
assert len(notes) > 0, f"Transkun CPU produced 0 notes: {tk_stats}"

# 4) MMS_FA lyrics alignment on CPU
stanzas = [{
    "source_idx": 0,
    "lines": [
        {"id": "l0", "tokens": [
            {"surface": "hello", "align_token": "hello"},
            {"surface": "world", "align_token": "world"},
        ]},
        {"id": "l1", "tokens": [
            {"surface": "piano", "align_token": "piano"},
            {"surface": "music", "align_token": "music"},
        ]},
    ],
}]
lyr = run_worker_request({"vocals_path": str(clip10), "stanzas": stanzas, "device": "auto"})
assert lyr["device_used"] == "cpu", lyr
assert len(lyr["syllables"]) == 4, lyr

print(json.dumps({
    "device": dev,
    "tb_pdf_pages": tb_rep["outputs"]["piano_pdf"]["pages"],
    "tb_wav_dur": tb_rep["outputs"]["piano_wav"]["duration_s"],
    "beats": len(beats),
    "downbeats": len(downbeats),
    "tk_notes": len(notes),
    "lyrics_device": lyr["device_used"],
    "lyrics_syls": len(lyr["syllables"]),
}))
""".replace("__WORK__", str(iso_tmp / "work")).replace("__CLIP15__", str(clip_15)).replace("__CLIP10__", str(clip_10))
        proc = _run_pkg_python(pkg_dir, env, code, timeout_s=900)
        _assert_proc_ok(proc, "Gate 4 CPU offline pipeline")
        res = _extract_last_json(proc.stdout)
        return (
            f"device={res['device']}, TrackB(15s)={res['tb_pdf_pages']}p/{res['tb_wav_dur']}s, "
            f"BeatThis={res['beats']}b/{res['downbeats']}db, Transkun={res['tk_notes']}n, "
            f"MMS_FA={res['lyrics_syls']}syl({res['lyrics_device']})"
        )


def _build_bare_desktop_env(iso_tmp: Path) -> dict[str, str]:
    """Build a bare double-click OS env with isolated user dirs and offline flags only."""
    user_profile = iso_tmp / "user"
    local_appdata = iso_tmp / "localappdata"
    appdata = iso_tmp / "appdata"
    temp_dir = iso_tmp / "temp"
    for d in (user_profile, local_appdata, appdata, temp_dir):
        d.mkdir(parents=True, exist_ok=True)

    sys_root = r"C:\Windows"
    drive, home_path = os.path.splitdrive(str(user_profile))
    return {
        "SYSTEMROOT": sys_root,
        "SYSTEMDRIVE": "C:",
        "WINDIR": sys_root,
        "COMSPEC": os.path.join(sys_root, "System32", "cmd.exe"),
        "PATHEXT": ".COM;.EXE;.BAT;.CMD",
        "USERNAME": os.environ.get("USERNAME", "CleanRoomUser"),
        "PATH": os.pathsep.join([os.path.join(sys_root, "System32"), sys_root]),
        "USERPROFILE": str(user_profile),
        "HOME": str(user_profile),
        "HOMEDRIVE": drive or "C:",
        "HOMEPATH": home_path or str(user_profile),
        "LOCALAPPDATA": str(local_appdata),
        "APPDATA": str(appdata),
        "TEMP": str(temp_dir),
        "TMP": str(temp_dir),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
    }


def gate5_live_gui_check(pkg_dir: Path) -> str:
    """Gate 5: Launch PianoStudio.exe, verify no console + single-instance Mutex + clean WM_CLOSE teardown."""
    exe_path = pkg_dir / "PianoStudio.exe"
    if not exe_path.is_file():
        raise AssertionError(f"Missing launcher: {exe_path}")

    existing_procs = _list_pkg_python_processes(pkg_dir)
    if existing_procs:
        raise AssertionError(f"Pre-existing processes running under {pkg_dir}: {existing_procs}")

    preexisting_runtime = {name for name in _RUNTIME_SUBDIRS if (pkg_dir / name).exists()}
    launcher1: subprocess.Popen[bytes] | None = None
    launcher2: subprocess.Popen[bytes] | None = None
    log_tail = ""
    try:
        with tempfile.TemporaryDirectory(prefix="ps_v5_") as td:
            env = _build_bare_desktop_env(Path(td))
            launcher1 = subprocess.Popen(
                [str(exe_path)],
                cwd=str(pkg_dir),
                env=env,
            )

            # Wait up to 60s for visible "PianoStudio" window owned by pythonw.exe under pkg_dir
            deadline = time.monotonic() + 60.0
            main_hwnd: int | None = None
            main_pid: int | None = None
            while time.monotonic() < deadline:
                procs = _list_pkg_python_processes(pkg_dir)
                pyw_pids = {pid for pid, name, _ in procs if name == "pythonw.exe"}
                all_pids = {pid for pid, _, _ in procs}
                windows = _find_visible_windows_for_pids(all_pids)
                for _hwnd, pid, cls_name, title in windows:
                    if cls_name == "ConsoleWindowClass":
                        raise AssertionError(f"Unexpected console window detected: pid={pid} title={title!r}")
                for hwnd, pid, cls_name, title in windows:
                    if pid in pyw_pids and title == "PianoStudio":
                        main_hwnd = hwnd
                        main_pid = pid
                        break
                if main_hwnd is not None:
                    break
                time.sleep(0.25)

            if main_hwnd is None:
                procs_now = _list_pkg_python_processes(pkg_dir)
                raise AssertionError(f"Timed out waiting for 'PianoStudio' window; procs={procs_now}")

            # Launch second PianoStudio.exe and assert single-instance Mutex keeps exactly 1 pythonw.exe
            launcher2 = subprocess.Popen(
                [str(exe_path)],
                cwd=str(pkg_dir),
                env=env,
            )
            try:
                launcher2.wait(timeout=15)
            except subprocess.TimeoutExpired:
                launcher2.kill()
                raise AssertionError("Second PianoStudio.exe instance did not exit within 15s")
            if launcher2.returncode != 0:
                raise AssertionError(f"Second PianoStudio.exe exited with code {launcher2.returncode}")

            time.sleep(1.0)
            mid_procs = _list_pkg_python_processes(pkg_dir)
            mid_pyw = [p for p in mid_procs if p[1] == "pythonw.exe"]
            if len(mid_pyw) != 1:
                raise AssertionError(f"Expected exactly 1 pythonw.exe after 2nd launch, got: {mid_procs}")
            mid_windows = _find_visible_windows_for_pids({p[0] for p in mid_procs})
            for _hwnd, pid, cls_name, title in mid_windows:
                if cls_name == "ConsoleWindowClass":
                    raise AssertionError(f"Unexpected console window after 2nd launch: pid={pid} title={title!r}")

            # Send WM_CLOSE and assert BOTH zero pythonw.exe AND zero python.exe within 10s
            _post_wm_close(main_hwnd)
            close_deadline = time.monotonic() + 10.0
            remaining_py: list[tuple[int, str, str]] = []
            while time.monotonic() < close_deadline:
                procs = _list_pkg_python_processes(pkg_dir)
                remaining_py = [p for p in procs if p[1] in ("pythonw.exe", "python.exe")]
                if not remaining_py:
                    break
                time.sleep(0.2)

            if remaining_py:
                raise AssertionError(
                    f"Residual pythonw.exe/python.exe remained >10s after WM_CLOSE: {remaining_py}"
                )

            try:
                launcher1.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass

            return (
                f"window 'PianoStudio' opened (pid={main_pid}, 0 console windows), "
                f"2nd launch Mutex OK (1 pythonw.exe), WM_CLOSE teardown OK (0 pythonw.exe, 0 python.exe)"
            )
    except Exception:
        log_file = pkg_dir / "logs" / "desktop.log"
        if log_file.is_file():
            try:
                log_tail = log_file.read_text(encoding="utf-8", errors="replace")[-1200:]
            except OSError:
                log_tail = ""
        if log_tail:
            print(f"[Gate 5 desktop.log tail]\n{log_tail}", file=sys.stderr, flush=True)
        raise
    finally:
        for proc in _list_pkg_python_processes(pkg_dir):
            _terminate_pid(proc[0])
        for lp in (launcher1, launcher2):
            if lp is not None and lp.poll() is None:
                try:
                    lp.kill()
                except OSError:
                    pass
        # Keep dist/PianoStudio clean if it started without runtime folders
        time.sleep(0.5)
        for name in _RUNTIME_SUBDIRS:
            if name not in preexisting_runtime:
                _remove_dir_retry(pkg_dir / name)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="5-gate clean-room verifier for portable PianoStudio")
    parser.add_argument("--pkg-dir", type=Path, required=True, help="Path to built PianoStudio folder")
    parser.add_argument("--skip-live-gui", action="store_true", help="Skip Gate 5 live GUI test")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    pkg_dir = args.pkg_dir.resolve()
    if not pkg_dir.is_dir():
        print(f"ERROR: Package directory not found: {pkg_dir}", file=sys.stderr)
        return 2

    print(f"PianoStudio v{APP_VERSION} Clean-Room Verification Suite")
    print(f"Package dir: {pkg_dir}\n", flush=True)

    gates: list[tuple[str, Callable[[], tuple[str, str]]]] = [
        ("Gate 1 (Static manifest, DLLs & leaks)", lambda: ("PASS", gate1_static_manifest_and_leaks(pkg_dir))),
        (
            "Gate 2 (Headless, Unicode+spaces, seeding, simplify, /guide 206, read-only)",
            lambda: ("PASS", gate2_headless_seeding_simplify_guide_readonly(pkg_dir)),
        ),
        ("Gate 3 (Offline GPU pipeline smoke)", lambda: gate3_gpu_pipeline_smoke(pkg_dir)),
        ("Gate 4 (Offline CPU pipeline smoke)", lambda: ("PASS", gate4_cpu_pipeline_smoke(pkg_dir))),
    ]
    if args.skip_live_gui:
        gates.append(("Gate 5 (Live PianoStudio.exe GUI)", lambda: ("SKIP", "via --skip-live-gui")))
    else:
        gates.append(("Gate 5 (Live PianoStudio.exe GUI)", lambda: ("PASS", gate5_live_gui_check(pkg_dir))))

    failures = 0
    results: list[tuple[str, str, str, float]] = []
    for label, fn in gates:
        print(f"==> Running {label} ...", flush=True)
        t0 = time.monotonic()
        try:
            status, detail = fn()
        except Exception as exc:
            status = "FAIL"
            detail = f"{type(exc).__name__}: {exc}"
            failures += 1
        elapsed = time.monotonic() - t0
        results.append((label, status, detail, elapsed))
        print(f"[{status}] {label} ({elapsed:.1f}s)\n       {detail}\n", flush=True)

    print("=== Summary ===")
    for label, status, _detail, elapsed in results:
        print(f"  [{status}] {label} ({elapsed:.1f}s)")
    passed = sum(1 for _, s, _, _ in results if s == "PASS")
    skipped = sum(1 for _, s, _, _ in results if s == "SKIP")
    print(f"Result: {passed} PASS, {skipped} SKIP, {failures} FAIL")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
