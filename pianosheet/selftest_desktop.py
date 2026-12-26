"""Self-tests for PianoSheet Windows portable desktop utilities."""
from __future__ import annotations

import builtins
import contextlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pianosheet.common import (
    APP_VERSION,
    LYRICS_VENV_PYTHON,
    MUSESCORE_EXE,
    REPO_ROOT,
    SS2_SNAPSHOT_DIR,
    SS2_VENV_PYTHON,
    TRACK_A_MODELS_DIR,
    TRACK_A_VENV_PYTHON,
    detect_torch_device,
    get_app_dir,
    get_data_dir,
    get_ffmpeg_exe,
    get_guide_dir,
    get_hardware_info,
    get_musescore_exe,
    get_python_exe,
    get_ss2_snapshot_dir,
    get_track_a_models_dir,
    probe_hardware_subprocess,
    subprocess_text_kwargs,
    subprocess_windowless_kwargs,
)

_PIANOSHEET_ENV_KEYS = (
    "PIANOSHEET_APP_DIR",
    "PIANOSHEET_DATA_DIR",
    "PIANOSHEET_GUIDE_DIR",
    "PIANOSHEET_PYTHON_EXE",
    "PIANOSHEET_MUSESCORE_EXE",
    "PIANOSHEET_SS2_DIR",
    "PIANOSHEET_TRACK_A_MODELS_DIR",
    "PIANOSHEET_FFMPEG_EXE",
    "PIANOSHEET_RESOLVED_DEVICE",
    "PIANOSHEET_GPU_NAME",
    "HF_HUB_OFFLINE",
)


@contextlib.contextmanager
def _clean_pianosheet_env(overrides: dict[str, str] | None = None):
    """Temporarily clear all PIANOSHEET_* / HF_HUB_OFFLINE vars and apply overrides."""
    saved = {k: os.environ.get(k) for k in _PIANOSHEET_ENV_KEYS}
    try:
        for k in _PIANOSHEET_ENV_KEYS:
            os.environ.pop(k, None)
        if overrides:
            os.environ.update(overrides)
        yield
    finally:
        for k in _PIANOSHEET_ENV_KEYS:
            os.environ.pop(k, None)
            if saved[k] is not None:
                os.environ[k] = saved[k]


@contextlib.contextmanager
def _forbid_torch_import():
    """Fail immediately if code attempts to import torch."""
    real_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "torch" or name.startswith("torch."):
            raise AssertionError(f"Unexpected import of {name!r} in UI/cached path")
        return real_import(name, globals, locals, fromlist, level)

    with patch("builtins.__import__", side_effect=guarded_import):
        yield


def test_dev_defaults_when_env_unset() -> str:
    with _clean_pianosheet_env():
        assert APP_VERSION == "2.0.0", APP_VERSION
        assert get_app_dir() == REPO_ROOT, get_app_dir()
        assert get_data_dir() == REPO_ROOT / "results", get_data_dir()
        assert get_guide_dir() == REPO_ROOT / "Docs" / "guide", get_guide_dir()
        assert get_python_exe("track_a") == TRACK_A_VENV_PYTHON
        assert get_python_exe("sheetsage2") == SS2_VENV_PYTHON
        assert get_python_exe("lyrics") == LYRICS_VENV_PYTHON
        assert get_musescore_exe() == MUSESCORE_EXE
        assert get_ss2_snapshot_dir() == SS2_SNAPSHOT_DIR
        assert get_track_a_models_dir() == TRACK_A_MODELS_DIR
        assert get_ffmpeg_exe() == "ffmpeg", get_ffmpeg_exe()
    return "all dev defaults preserved when env vars unset"


def test_env_overrides_and_invalid_role() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "媽媽的 鋼琴譜 PianoStudio"
        app_dir = root / "app"
        data_dir = root / "Data"
        guide_dir = root / "app" / "Docs" / "guide"
        py_exe = root / "app" / "runtime" / "python" / "python.exe"
        ms_exe = root / "app" / "runtime" / "musescore" / "bin" / "MuseScore4.exe"
        ss2_dir = root / "app" / "models" / "SheetSage2"
        ta_dir = root / "app" / "models" / "track-a-models"
        ffmpeg_exe = root / "app" / "runtime" / "ffmpeg" / "ffmpeg.exe"

        overrides = {
            "PIANOSHEET_APP_DIR": str(app_dir),
            "PIANOSHEET_DATA_DIR": str(data_dir),
            "PIANOSHEET_GUIDE_DIR": str(guide_dir),
            "PIANOSHEET_PYTHON_EXE": str(py_exe),
            "PIANOSHEET_MUSESCORE_EXE": str(ms_exe),
            "PIANOSHEET_SS2_DIR": str(ss2_dir),
            "PIANOSHEET_TRACK_A_MODELS_DIR": str(ta_dir),
            "PIANOSHEET_FFMPEG_EXE": str(ffmpeg_exe),
        }
        with _clean_pianosheet_env(overrides):
            assert get_app_dir() == app_dir
            assert get_data_dir() == data_dir
            assert get_guide_dir() == guide_dir
            for role in ("track_a", "sheetsage2", "lyrics"):
                assert get_python_exe(role) == py_exe, (role, get_python_exe(role))
            assert get_musescore_exe() == ms_exe
            assert get_ss2_snapshot_dir() == ss2_dir
            assert get_track_a_models_dir() == ta_dir
            assert get_ffmpeg_exe() == str(ffmpeg_exe)

            try:
                get_python_exe("unknown")
                raise AssertionError("Expected ValueError for invalid role")
            except ValueError:
                pass

        # Bundled runtime/ffmpeg/ffmpeg.exe detection when PIANOSHEET_FFMPEG_EXE is unset
        ffmpeg_exe.parent.mkdir(parents=True, exist_ok=True)
        ffmpeg_exe.write_bytes(b"")
        with _clean_pianosheet_env({"PIANOSHEET_APP_DIR": str(app_dir)}):
            assert get_ffmpeg_exe() == str(ffmpeg_exe)
            try:
                get_python_exe("unknown")
                raise AssertionError("Expected ValueError for invalid role without env override")
            except ValueError:
                pass

    return "CJK/space env overrides, bundled ffmpeg discovery, and invalid role rejection PASS"


def test_detect_torch_device_cache_and_smoke_fallback() -> str:
    # 1. Cached resolved device avoids importing torch
    with _clean_pianosheet_env({"PIANOSHEET_RESOLVED_DEVICE": "cpu"}):
        with _forbid_torch_import():
            assert detect_torch_device("auto", torch_mod=None) == "cpu"

    with _clean_pianosheet_env({"PIANOSHEET_RESOLVED_DEVICE": "cuda"}):
        with _forbid_torch_import():
            assert detect_torch_device("auto", torch_mod=None) == "cuda"

    # 2. Fake torch_mod scenarios
    def _make_fake_torch(available: bool, zeros_exc: Exception | None = None):
        def _zeros(*args, **kwargs):
            if zeros_exc is not None:
                raise zeros_exc
            return [0]

        return SimpleNamespace(
            zeros=_zeros,
            cuda=SimpleNamespace(
                is_available=lambda: available,
                get_device_name=lambda idx=0: "Fake RTX 4070",
            ),
        )

    with _clean_pianosheet_env():
        fake_ok = _make_fake_torch(available=True)
        assert detect_torch_device("cpu", torch_mod=fake_ok) == "cpu"
        assert detect_torch_device("auto", torch_mod=fake_ok) == "cuda"

        fake_no_cuda = _make_fake_torch(available=False)
        assert detect_torch_device("auto", torch_mod=fake_no_cuda) == "cpu"

        fake_bad_driver = _make_fake_torch(
            available=True,
            zeros_exc=RuntimeError("CUDA kernel image invalid"),
        )
        assert detect_torch_device("auto", torch_mod=fake_bad_driver) == "cpu"

    return "cached device without torch import + smoke fallback on CUDA error PASS"


def test_probe_hardware_subprocess_and_get_hardware_info() -> str:
    fake_proc = subprocess.CompletedProcess(
        args=["python.exe", "-c", "..."],
        returncode=0,
        stdout=json.dumps({"device": "cuda", "gpu_name": "Test GPU"}),
        stderr="",
    )
    with _clean_pianosheet_env({"HF_HUB_OFFLINE": "1"}):
        with patch("pianosheet.common.subprocess.run", return_value=fake_proc) as mock_run:
            res = probe_hardware_subprocess()
            assert res == {"device": "cuda", "gpu_name": "Test GPU", "offline_mode": True}, res
            kwargs = mock_run.call_args.kwargs
            assert kwargs.get("encoding") == "utf-8", kwargs
            assert kwargs.get("errors") == "replace", kwargs
            if sys.platform == "win32":
                assert kwargs.get("creationflags") == subprocess.CREATE_NO_WINDOW, kwargs

        with patch(
            "pianosheet.common.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd="python.exe", timeout=1),
        ):
            res_to = probe_hardware_subprocess(timeout_s=1)
            assert res_to == {"device": "cpu", "gpu_name": None, "offline_mode": True}, res_to

    with _clean_pianosheet_env(
        {
            "PIANOSHEET_RESOLVED_DEVICE": "cuda",
            "PIANOSHEET_GPU_NAME": "Test GPU",
            "HF_HUB_OFFLINE": "1",
        }
    ):
        with _forbid_torch_import():
            info = get_hardware_info()
            assert info == {"device": "cuda", "gpu_name": "Test GPU", "offline_mode": True}, info

    with _clean_pianosheet_env({"PIANOSHEET_RESOLVED_DEVICE": "cpu"}):
        with _forbid_torch_import():
            info_cpu = get_hardware_info()
            assert info_cpu == {"device": "cpu", "gpu_name": None, "offline_mode": False}, info_cpu

    return "probe_hardware_subprocess + cached get_hardware_info without torch PASS"


def test_subprocess_kwargs() -> str:
    wl = subprocess_windowless_kwargs()
    tk = subprocess_text_kwargs()
    if sys.platform == "win32":
        assert wl.get("creationflags") == subprocess.CREATE_NO_WINDOW, wl
        assert tk.get("creationflags") == subprocess.CREATE_NO_WINDOW, tk
    assert tk.get("encoding") == "utf-8", tk
    assert tk.get("errors") == "replace", tk
    return f"windowless={wl}, text={tk}"


def run_self_test() -> int:
    tests = [
        ("1 Dev defaults when env unset", test_dev_defaults_when_env_unset),
        ("2 Env overrides & invalid role", test_env_overrides_and_invalid_role),
        ("3 detect_torch_device cache & smoke fallback", test_detect_torch_device_cache_and_smoke_fallback),
        ("4 probe_hardware_subprocess & get_hardware_info", test_probe_hardware_subprocess_and_get_hardware_info),
        ("5 subprocess kwargs", test_subprocess_kwargs),
    ]
    passed = 0
    for name, fn in tests:
        try:
            detail = fn()
            passed += 1
            print(f"  [PASS] {name}: {detail}")
        except Exception as exc:
            print(f"  [FAIL] {name}: {type(exc).__name__}: {exc}")
    print(f"\nself-test: {passed}/{len(tests)} passed")
    return 0 if passed == len(tests) else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(run_self_test())
