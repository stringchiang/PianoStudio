"""Self-tests for PianoSheet Windows portable desktop utilities."""
from __future__ import annotations

import builtins
import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pianosheet.common as common_mod
from pianosheet.common import (
    APP_VERSION,
    LYRICS_VENV_PYTHON,
    MUSESCORE_EXE,
    REPO_ROOT,
    SS2_SNAPSHOT_DIR,
    SS2_VENV_PYTHON,
    TRACK_A_MODELS_DIR,
    TRACK_A_VENV_PYTHON,
    UNIFIED_VENV_PYTHON,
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
    "TRANSFORMERS_OFFLINE",
    "HF_HOME",
    "HF_MODULES_CACHE",
    "TORCH_HOME",
    "PYTHONUTF8",
    "PYTHONIOENCODING",
)


@contextlib.contextmanager
def _saved_full_env(extra_keys: tuple[str, ...] = ("PATH", "LOCALAPPDATA")):
    """Save and restore PIANOSHEET_*/HF_*/TORCH_*/PYTHON* plus extra env keys."""
    keys = _PIANOSHEET_ENV_KEYS + extra_keys
    saved = {k: os.environ.get(k) for k in keys}
    try:
        yield
    finally:
        for k in keys:
            os.environ.pop(k, None)
            if saved[k] is not None:
                os.environ[k] = saved[k]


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
        for role, role_default in (
            ("track_a", TRACK_A_VENV_PYTHON),
            ("sheetsage2", SS2_VENV_PYTHON),
            ("lyrics", LYRICS_VENV_PYTHON),
        ):
            expected = (
                role_default
                if role_default.is_file()
                else (UNIFIED_VENV_PYTHON if UNIFIED_VENV_PYTHON.is_file() else role_default)
            )
            assert get_python_exe(role) == expected, (role, get_python_exe(role), expected)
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
            assert kwargs.get("timeout") == 45, kwargs
            assert kwargs.get("encoding") == "utf-8", kwargs
            assert kwargs.get("errors") == "replace", kwargs
            if sys.platform == "win32":
                assert kwargs.get("creationflags") == subprocess.CREATE_NO_WINDOW, kwargs

        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf), patch(
            "pianosheet.common.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd="python.exe", timeout=1),
        ):
            res_to = probe_hardware_subprocess(timeout_s=1)
            assert res_to == {"device": "cpu", "gpu_name": None, "offline_mode": True}, res_to
        assert "[warn] hardware probe failed:" in err_buf.getvalue()
        assert "timed out after 1s" in err_buf.getvalue()

        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf), patch(
            "pianosheet.common.subprocess.run",
            side_effect=FileNotFoundError("no such python"),
        ):
            res_missing = probe_hardware_subprocess(python_exe=Path("missing_python.exe"))
            assert res_missing == {"device": "cpu", "gpu_name": None, "offline_mode": True}, res_missing
        assert "[warn] hardware probe failed: executable not found" in err_buf.getvalue()

        err_buf = io.StringIO()
        bad_exit = subprocess.CompletedProcess(
            args=["python.exe", "-c", "..."], returncode=1, stdout="", stderr="boom\n"
        )
        with contextlib.redirect_stderr(err_buf), patch(
            "pianosheet.common.subprocess.run", return_value=bad_exit
        ):
            res_rc = probe_hardware_subprocess()
            assert res_rc == {"device": "cpu", "gpu_name": None, "offline_mode": True}, res_rc
        assert "exit code 1 (boom)" in err_buf.getvalue()

        err_buf = io.StringIO()
        bad_json = subprocess.CompletedProcess(
            args=["python.exe", "-c", "..."], returncode=0, stdout="not-json", stderr=""
        )
        with contextlib.redirect_stderr(err_buf), patch(
            "pianosheet.common.subprocess.run", return_value=bad_json
        ):
            res_json = probe_hardware_subprocess()
            assert res_json == {"device": "cpu", "gpu_name": None, "offline_mode": True}, res_json
        assert "could not parse JSON" in err_buf.getvalue()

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


def _assert_subprocess_text_kwargs(kwargs: dict) -> None:
    assert kwargs.get("encoding") == "utf-8", kwargs
    assert kwargs.get("errors") == "replace", kwargs
    if sys.platform == "win32":
        assert kwargs.get("creationflags") == subprocess.CREATE_NO_WINDOW, kwargs


def _make_bad_cuda_torch():
    def _zeros(*args, **kwargs):
        raise RuntimeError("CUDA kernel image invalid (old driver)")

    return SimpleNamespace(
        zeros=_zeros,
        cuda=SimpleNamespace(is_available=lambda: True),
    )


def test_ss2_adapter_explicit_device_and_offline_flag() -> str:
    from pianosheet import ss2_adapter

    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "鋼琴譜 test dir"
        py_exe = base / "python" / "python.exe"
        ss2_snap = base / "models" / "SheetSage2"
        ss2_out = base / "out" / "ss2"
        audio = base / "song 測試.mp3"
        py_exe.parent.mkdir(parents=True, exist_ok=True)
        py_exe.write_bytes(b"")
        ss2_snap.mkdir(parents=True, exist_ok=True)
        (ss2_snap / "infer.py").write_text("", encoding="utf-8")
        audio.write_bytes(b"fake")

        def _fake_run(cmd, **kwargs):
            ss2_out.mkdir(parents=True, exist_ok=True)
            (ss2_out / "events.json").write_text("{}", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        overrides = {
            "HF_HUB_OFFLINE": "1",
            "PIANOSHEET_SS2_DIR": str(ss2_snap),
            "PIANOSHEET_PYTHON_EXE": str(py_exe),
        }
        with _clean_pianosheet_env(overrides):
            with (
                patch("pianosheet.ss2_adapter.detect_torch_device", return_value="cpu") as mock_dev,
                patch("pianosheet.ss2_adapter.subprocess.run", side_effect=_fake_run) as mock_run,
            ):
                res = ss2_adapter.run_sheetsage2(audio, ss2_out)
                assert res == ss2_out
                mock_dev.assert_called_once_with("auto")
                cmd = mock_run.call_args.args[0]
                kwargs = mock_run.call_args.kwargs
                assert cmd[0] == str(py_exe), cmd
                assert "--device" in cmd and cmd[cmd.index("--device") + 1] == "cpu", cmd
                assert "--local-files-only" in cmd, cmd
                assert kwargs.get("cwd") == str(ss2_snap), kwargs
                _assert_subprocess_text_kwargs(kwargs)

        # Online mode omits --local-files-only
        ss2_out_online = base / "out" / "ss2_online"

        def _fake_run_online(cmd, **kwargs):
            ss2_out_online.mkdir(parents=True, exist_ok=True)
            (ss2_out_online / "events.json").write_text("{}", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with _clean_pianosheet_env(
            {"PIANOSHEET_SS2_DIR": str(ss2_snap), "PIANOSHEET_PYTHON_EXE": str(py_exe)}
        ):
            with (
                patch("pianosheet.ss2_adapter.detect_torch_device", return_value="cuda"),
                patch("pianosheet.ss2_adapter.subprocess.run", side_effect=_fake_run_online) as mock_run,
            ):
                ss2_adapter.run_sheetsage2(audio, ss2_out_online)
                cmd = mock_run.call_args.args[0]
                assert "--device" in cmd and cmd[cmd.index("--device") + 1] == "cuda", cmd
                assert "--local-files-only" not in cmd, cmd

    return "ss2_adapter uses dynamic paths, explicit --device, --local-files-only, and UTF-8 windowless kwargs"


def test_transkun_adapter_uses_dynamic_python_and_auto_device() -> str:
    from pianosheet import transkun_adapter

    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "鋼琴譜 test dir"
        py_exe = base / "python" / "python.exe"
        audio = base / "piano 測試.wav"
        out_mid = base / "out" / "raw_transkun.mid"
        py_exe.parent.mkdir(parents=True, exist_ok=True)
        py_exe.write_bytes(b"")
        audio.write_bytes(b"RIFF")

        def _fake_run(cmd, **kwargs):
            out_mid.parent.mkdir(parents=True, exist_ok=True)
            out_mid.write_bytes(b"MThd")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with _clean_pianosheet_env({"PIANOSHEET_PYTHON_EXE": str(py_exe)}):
            with (
                patch("pianosheet.transkun_adapter.detect_torch_device", return_value="cpu") as mock_dev,
                patch("pianosheet.transkun_adapter.subprocess.run", side_effect=_fake_run) as mock_run,
            ):
                res = transkun_adapter.run_transkun(audio, out_mid)
                assert res == out_mid
                mock_dev.assert_called_once_with("auto")
                cmd = mock_run.call_args.args[0]
                kwargs = mock_run.call_args.kwargs
                assert cmd[0] == str(py_exe), cmd
                assert "--device" in cmd and cmd[cmd.index("--device") + 1] == "cpu", cmd
                _assert_subprocess_text_kwargs(kwargs)

    return "transkun_adapter uses dynamic python, auto->detect_torch_device, and UTF-8 windowless kwargs"


def test_piano_quantize_beat_this_uses_detect_device() -> str:
    from pianosheet import piano_quantize

    captured: dict[str, object] = {}

    class _FakeFile2Beats:
        def __init__(self, checkpoint_path=None, device=None, dbn=None):
            captured["checkpoint_path"] = checkpoint_path
            captured["device"] = device
            captured["dbn"] = dbn

        def __call__(self, audio_path):
            return ([0.5, 1.0], [0.5])

    fake_beat_this = SimpleNamespace()
    fake_inference = SimpleNamespace(File2Beats=_FakeFile2Beats)
    with patch.dict(
        sys.modules,
        {"beat_this": fake_beat_this, "beat_this.inference": fake_inference},
    ):
        with patch("pianosheet.piano_quantize.detect_torch_device", return_value="cpu") as mock_dev:
            beats, downbeats = piano_quantize._run_beat_this_fallback(Path("鋼琴譜 test dir/a.wav"))
            assert beats == [0.5, 1.0] and downbeats == [0.5]
            mock_dev.assert_called_once_with("auto")
            assert captured.get("device") == "cpu", captured

    return "piano_quantize _run_beat_this_fallback delegates device selection to detect_torch_device('auto')"


def test_audio_render_uses_dynamic_musescore_and_windowless() -> str:
    from pianosheet import audio_render

    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "鋼琴譜 test dir"
        ms_exe = base / "musescore" / "MuseScore4.exe"
        xml_path = base / "score.musicxml"
        pdf_path = base / "out" / "score.pdf"
        wav_path = base / "out" / "score.wav"
        ms_exe.parent.mkdir(parents=True, exist_ok=True)
        ms_exe.write_bytes(b"")
        xml_path.write_text("<score-partwise/>", encoding="utf-8")

        def _fake_pdf(cmd, **kwargs):
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            pdf_path.write_bytes(b"%PDF-1.4\n/Type /Page\n" + b"0" * 12000)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        def _fake_wav(cmd, **kwargs):
            wav_path.parent.mkdir(parents=True, exist_ok=True)
            wav_path.write_bytes(b"RIFF" + b"0" * 2048)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with _clean_pianosheet_env({"PIANOSHEET_MUSESCORE_EXE": str(ms_exe)}):
            with patch("pianosheet.audio_render.subprocess.run", side_effect=_fake_pdf) as mock_run:
                res = audio_render.render_pdf(xml_path, pdf_path)
                assert res.get("ok") is True, res
                cmd = mock_run.call_args.args[0]
                kwargs = mock_run.call_args.kwargs
                assert cmd[0] == str(ms_exe), cmd
                _assert_subprocess_text_kwargs(kwargs)

            with patch("pianosheet.audio_render.subprocess.run", side_effect=_fake_wav) as mock_run:
                ok, code, _err = audio_render._render_raw_wav(xml_path, wav_path)
                assert ok is True and code == 0
                cmd = mock_run.call_args.args[0]
                kwargs = mock_run.call_args.kwargs
                assert cmd[0] == str(ms_exe), cmd
                _assert_subprocess_text_kwargs(kwargs)

    return "audio_render uses dynamic PIANOSHEET_MUSESCORE_EXE with CJK/space path and windowless UTF-8 kwargs"


def test_piano_sep_uses_dynamic_models_dir_ffmpeg_and_windowless() -> str:
    import numpy as np
    from pianosheet import piano_sep

    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "鋼琴譜 test dir"
        py_exe = base / "python" / "python.exe"
        models_dir = base / "models" / "track-a-models"
        ffmpeg_exe = base / "ffmpeg" / "ffmpeg.exe"
        audio = base / "input 測試.mp3"
        tmp_out = base / "sep_out"
        out_mp3 = base / "stems" / "piano.mp3"
        py_exe.parent.mkdir(parents=True, exist_ok=True)
        py_exe.write_bytes(b"")
        ffmpeg_exe.parent.mkdir(parents=True, exist_ok=True)
        ffmpeg_exe.write_bytes(b"")
        audio.write_bytes(b"fake")

        def _fake_sep(cmd, **kwargs):
            tmp_out.mkdir(parents=True, exist_ok=True)
            (tmp_out / "song_(Piano).wav").write_bytes(b"RIFF")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        def _fake_ffmpeg(cmd, **kwargs):
            target = Path(cmd[-1])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"ID3fake")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        overrides = {
            "PIANOSHEET_PYTHON_EXE": str(py_exe),
            "PIANOSHEET_TRACK_A_MODELS_DIR": str(models_dir),
            "PIANOSHEET_FFMPEG_EXE": str(ffmpeg_exe),
        }
        with _clean_pianosheet_env(overrides):
            with patch("pianosheet.piano_sep.subprocess.run", side_effect=_fake_sep) as mock_run:
                stem = piano_sep._run_audio_separator(
                    audio, tmp_out, "BS-Roformer-SW.ckpt", ("piano",)
                )
                assert stem.name == "song_(Piano).wav"
                cmd = mock_run.call_args.args[0]
                kwargs = mock_run.call_args.kwargs
                assert cmd[0] == str(py_exe), cmd
                assert str(models_dir.resolve()) in cmd, cmd
                _assert_subprocess_text_kwargs(kwargs)

            with patch("pianosheet.piano_sep.subprocess.run", side_effect=_fake_ffmpeg) as mock_run:
                arr = np.zeros((100, 2), dtype=np.float32)
                res_mp3 = piano_sep._encode_wav_array_to_mp3(arr, 44100, out_mp3)
                assert res_mp3 == out_mp3
                cmd = mock_run.call_args.args[0]
                kwargs = mock_run.call_args.kwargs
                assert cmd[0] == str(ffmpeg_exe), cmd
                _assert_subprocess_text_kwargs(kwargs)

    return "piano_sep uses dynamic python, models_dir, ffmpeg_exe, and UTF-8 windowless kwargs"


def test_lyrics_align_uses_dynamic_python_and_app_dir_cwd() -> str:
    from pianosheet import lyrics_align

    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "鋼琴譜 test dir"
        app_dir = base / "app"
        py_exe = base / "python" / "python.exe"
        app_dir.mkdir(parents=True, exist_ok=True)
        py_exe.parent.mkdir(parents=True, exist_ok=True)
        py_exe.write_bytes(b"")

        def _fake_worker(cmd, **kwargs):
            resp_path = Path(cmd[cmd.index("--response") + 1])
            resp_path.write_text(json.dumps({"device_used": "cpu", "spans": [], "syllables": []}), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        overrides = {
            "PIANOSHEET_PYTHON_EXE": str(py_exe),
            "PIANOSHEET_APP_DIR": str(app_dir),
        }
        with _clean_pianosheet_env(overrides):
            with patch("pianosheet.lyrics_align.subprocess.run", side_effect=_fake_worker) as mock_run:
                out = lyrics_align._run_worker_subprocess({"song_id": "demo"})
                assert out.get("device_used") == "cpu", out
                cmd = mock_run.call_args.args[0]
                kwargs = mock_run.call_args.kwargs
                assert cmd[0] == str(py_exe), cmd
                assert kwargs.get("cwd") == str(app_dir), kwargs
                _assert_subprocess_text_kwargs(kwargs)

    return "lyrics_align uses dynamic python, app_dir cwd, and UTF-8 windowless kwargs"


def test_lyrics_worker_select_device_and_ffmpeg_exe() -> str:
    import wave
    from pianosheet import lyrics_worker

    bad_cuda = _make_bad_cuda_torch()
    assert lyrics_worker._select_device("auto", bad_cuda) == "cpu"

    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "鋼琴譜 test dir"
        ffmpeg_exe = base / "ffmpeg" / "ffmpeg.exe"
        audio = base / "vocal 測試.mp3"
        ffmpeg_exe.parent.mkdir(parents=True, exist_ok=True)
        ffmpeg_exe.write_bytes(b"")
        audio.write_bytes(b"fake")

        def _fake_ffmpeg(cmd, **kwargs):
            out_wav = Path(cmd[-1])
            with wave.open(str(out_wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(lyrics_worker.SAMPLE_RATE)
                wf.writeframes(b"\x00\x00" * 160)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        with _clean_pianosheet_env({"PIANOSHEET_FFMPEG_EXE": str(ffmpeg_exe)}):
            with patch("pianosheet.lyrics_worker.subprocess.run", side_effect=_fake_ffmpeg) as mock_run:
                wav = lyrics_worker._decode_audio_ffmpeg(audio)
                assert wav.shape == (160,), wav.shape
                cmd = mock_run.call_args.args[0]
                kwargs = mock_run.call_args.kwargs
                assert cmd[0] == str(ffmpeg_exe), cmd
                _assert_subprocess_text_kwargs(kwargs)

    return "lyrics_worker falls back to cpu on bad CUDA and invokes get_ffmpeg_exe() windowless"


def test_youtube_dl_offline_error_message() -> str:
    from pianosheet.common import PianoSheetError
    from pianosheet import youtube_dl

    url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    captured_opts: list[dict] = []

    class _FakeProbeFailYDL:
        def __init__(self, opts):
            captured_opts.append(dict(opts))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def extract_info(self, target_url, download=False):
            raise OSError("getaddrinfo failed")

    class _FakeDlFailYDL:
        def __init__(self, opts):
            captured_opts.append(dict(opts))

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def extract_info(self, target_url, download=False):
            return {"id": "dQw4w9WgXcQ", "title": "Test Song", "duration": 60, "is_live": False}

        def download(self, urls):
            raise ConnectionError("Failed to establish a new connection")

    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "鋼琴譜 test dir"
        ffmpeg_exe = base / "ffmpeg" / "ffmpeg.exe"
        uploads = base / "uploads"

        with patch.dict(sys.modules, {"yt_dlp": SimpleNamespace(YoutubeDL=_FakeProbeFailYDL)}):
            try:
                youtube_dl.download_youtube_audio(url, uploads)
                raise AssertionError("Expected PianoSheetError on offline DNS failure")
            except PianoSheetError as exc:
                msg = str(exc)
                assert "需連接網路" in msg and "離線" in msg, msg

        captured_opts.clear()
        with _clean_pianosheet_env({"PIANOSHEET_FFMPEG_EXE": str(ffmpeg_exe)}):
            with patch.dict(sys.modules, {"yt_dlp": SimpleNamespace(YoutubeDL=_FakeDlFailYDL)}):
                try:
                    youtube_dl.download_youtube_audio(url, uploads)
                    raise AssertionError("Expected PianoSheetError on download connection failure")
                except PianoSheetError as exc:
                    msg = str(exc)
                    assert "需連接網路" in msg and "離線" in msg, msg
        assert len(captured_opts) >= 2, captured_opts
        assert captured_opts[1].get("ffmpeg_location") == str(ffmpeg_exe.parent), captured_opts[1]

    return "youtube_dl translates network errors to zh-TW offline notice and sets ffmpeg_location"


def test_track_a_cli_device_default_auto() -> str:
    import argparse
    from pianosheet import track_a

    recorded: dict[str, dict] = {}
    orig_add = argparse.ArgumentParser.add_argument

    def _spy_add(self, *args, **kwargs):
        if "--device" in args:
            recorded["device"] = dict(kwargs)
        return orig_add(self, *args, **kwargs)

    with patch.object(argparse.ArgumentParser, "add_argument", _spy_add):
        try:
            track_a.main(["--help"])
        except SystemExit:
            pass

    dev_opts = recorded.get("device")
    assert dev_opts is not None, "track_a parser missing --device"
    assert dev_opts.get("choices") == ["auto", "cuda", "cpu"], dev_opts
    assert dev_opts.get("default") == "auto", dev_opts
    return "track_a CLI --device choices=['auto', 'cuda', 'cpu'], default='auto'"


def test_resolve_runtime_roots_writable_and_unicode() -> str:
    from pianosheet.desktop import resolve_runtime_roots

    with tempfile.TemporaryDirectory() as td:
        portable = Path(td) / "媽媽的 鋼琴譜 PianoStudio"
        portable.mkdir(parents=True, exist_ok=True)
        roots = resolve_runtime_roots(portable)
        resolved = portable.resolve()
        assert roots.portable_root == resolved, roots
        assert roots.app_dir == resolved / "app", roots
        assert roots.data_dir == resolved / "Data", roots
        assert roots.webview_dir == resolved / "WebView2", roots
        assert roots.logs_dir == resolved / "logs", roots
        assert roots.cache_dir == resolved / "cache", roots
        assert roots.fallback_to_localappdata is False, roots
    return "writable CJK/space portable root resolves Data/WebView2/logs/cache inside portable_root"


def test_resolve_runtime_roots_readonly_fallback() -> str:
    from pianosheet import desktop

    with tempfile.TemporaryDirectory() as td:
        portable = Path(td) / "唯讀目錄 Program Files PianoStudio"
        portable.mkdir(parents=True, exist_ok=True)
        fake_local = Path(td) / "使用者 LocalAppData"
        with _saved_full_env(("LOCALAPPDATA",)):
            os.environ["LOCALAPPDATA"] = str(fake_local)
            with patch.object(desktop, "_is_dir_writable", return_value=False):
                roots = desktop.resolve_runtime_roots(portable)
        expected_base = fake_local / "PianoStudio"
        assert roots.portable_root == portable.resolve(), roots
        assert roots.app_dir == portable.resolve() / "app", roots
        assert roots.data_dir == expected_base / "Data", roots
        assert roots.webview_dir == expected_base / "WebView2", roots
        assert roots.logs_dir == expected_base / "logs", roots
        assert roots.cache_dir == expected_base / "cache", roots
        assert roots.fallback_to_localappdata is True, roots
    return "read-only portable root falls back to %LOCALAPPDATA%/PianoStudio/{Data,WebView2,logs,cache}"


def test_configure_offline_env() -> str:
    from pianosheet.desktop import configure_offline_env, resolve_runtime_roots

    with tempfile.TemporaryDirectory() as td:
        portable = Path(td) / "媽媽的 鋼琴譜 PianoStudio"
        portable.mkdir(parents=True, exist_ok=True)
        roots = resolve_runtime_roots(portable)
        with _saved_full_env(("PATH",)):
            configured = configure_offline_env(roots)
            expected = {
                "PIANOSHEET_APP_DIR": str(roots.app_dir),
                "PIANOSHEET_DATA_DIR": str(roots.data_dir),
                "PIANOSHEET_PYTHON_EXE": str(roots.app_dir / "runtime" / "python" / "python.exe"),
                "PIANOSHEET_MUSESCORE_EXE": str(
                    roots.app_dir / "runtime" / "musescore" / "bin" / "MuseScore4.exe"
                ),
                "PIANOSHEET_SS2_DIR": str(roots.app_dir / "models" / "sheetsage2"),
                "PIANOSHEET_TRACK_A_MODELS_DIR": str(roots.app_dir / "models" / "track_a"),
                "PIANOSHEET_GUIDE_DIR": str(roots.app_dir / "guide"),
                "PIANOSHEET_FFMPEG_EXE": str(roots.app_dir / "runtime" / "ffmpeg" / "ffmpeg.exe"),
                "HF_HOME": str(roots.app_dir / "models" / "hf_cache"),
                "HF_MODULES_CACHE": str(roots.cache_dir / "hf_modules"),
                "TORCH_HOME": str(roots.app_dir / "models" / "torch_cache"),
                "HF_HUB_OFFLINE": "1",
                "TRANSFORMERS_OFFLINE": "1",
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
            }
            for key, value in expected.items():
                assert configured.get(key) == value, (key, configured.get(key), value)
                assert os.environ.get(key) == value, (key, os.environ.get(key), value)
            expected_ffmpeg_dir = str(roots.app_dir / "runtime" / "ffmpeg")
            path_parts = os.environ.get("PATH", "").split(os.pathsep)
            assert path_parts and path_parts[0] == expected_ffmpeg_dir, path_parts[:3]
            assert (roots.cache_dir / "hf_modules").is_dir()
    return "all offline env vars set, writable HF_MODULES_CACHE created, and ffmpeg prepended to PATH"


def test_seed_sample_songs_once_and_no_reseed_after_delete() -> str:
    from pianosheet.desktop import seed_sample_songs

    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "種子 測試目錄"
        seed_dir = base / "seed_data"
        data_dir = base / "Data"

        # Sample song + raw mp3
        sample_report = seed_dir / "v2-track-a" / "sample-song" / "report.json"
        sample_report.parent.mkdir(parents=True, exist_ok=True)
        sample_report.write_text('{"song_id": "sample-song"}', encoding="utf-8")
        sample_mp3 = seed_dir / "ui-uploads" / "sample-song.mp3"
        sample_mp3.parent.mkdir(parents=True, exist_ok=True)
        sample_mp3.write_bytes(b"ID3sample")

        # Existing user song & upload must never be overwritten
        seed_existing = seed_dir / "v2-track-a" / "existing-song" / "report.json"
        seed_existing.parent.mkdir(parents=True, exist_ok=True)
        seed_existing.write_text('{"owner": "seed"}', encoding="utf-8")
        user_existing = data_dir / "v2-track-a" / "existing-song" / "report.json"
        user_existing.parent.mkdir(parents=True, exist_ok=True)
        user_existing.write_text('{"owner": "user"}', encoding="utf-8")

        seed_existing_mp3 = seed_dir / "ui-uploads" / "existing.mp3"
        seed_existing_mp3.write_bytes(b"SEED_MP3")
        user_existing_mp3 = data_dir / "ui-uploads" / "existing.mp3"
        user_existing_mp3.parent.mkdir(parents=True, exist_ok=True)
        user_existing_mp3.write_bytes(b"USER_MP3")

        assert seed_sample_songs(seed_dir, data_dir) is True
        dst_report = data_dir / "v2-track-a" / "sample-song" / "report.json"
        dst_mp3 = data_dir / "ui-uploads" / "sample-song.mp3"
        marker = data_dir / ".seeded"
        assert dst_report.is_file() and json.loads(dst_report.read_text(encoding="utf-8"))["song_id"] == "sample-song"
        assert dst_mp3.is_file() and dst_mp3.read_bytes() == b"ID3sample"
        assert marker.is_file()
        assert json.loads(user_existing.read_text(encoding="utf-8"))["owner"] == "user"
        assert user_existing_mp3.read_bytes() == b"USER_MP3"

        # Deleting seeded song and re-calling must NOT re-copy
        shutil.rmtree(data_dir / "v2-track-a" / "sample-song")
        dst_mp3.unlink()
        assert seed_sample_songs(seed_dir, data_dir) is False
        assert not dst_report.exists()
        assert not dst_mp3.exists()
    return "first-run seeding copies song + raw mp3 once, respects .seeded, never overwrites user files"


def test_single_instance_mutex_and_job_object() -> str:
    from pianosheet.desktop import (
        _close_win_handle,
        acquire_single_instance_mutex,
        create_kill_on_close_job,
    )

    mutex_name = f"Local\\PianoStudio_Selftest_{uuid.uuid4().hex}"
    h1, acq1 = acquire_single_instance_mutex(mutex_name)
    h2: int | None = None
    try:
        assert acq1 is True, (h1, acq1)
        if sys.platform == "win32":
            assert isinstance(h1, int) and h1 > 0, h1
            h2, acq2 = acquire_single_instance_mutex(mutex_name)
            assert acq2 is False, (h2, acq2)
            assert h2 is None, h2
    finally:
        _close_win_handle(h2)
        _close_win_handle(h1)

    if sys.platform == "win32":
        job = create_kill_on_close_job(assign_self=False)
        try:
            assert isinstance(job, int) and job > 0, job
        finally:
            _close_win_handle(job)

        # Verify default assign_self=True succeeds in an isolated child process
        # (closing a self-assigned KILL_ON_JOB_CLOSE job kills its process, so test in subprocess).
        probe_code = (
            "from pianosheet.desktop import create_kill_on_close_job\n"
            "job = create_kill_on_close_job()\n"
            "assert isinstance(job, int) and job > 0, job\n"
            "print('JOB_OK')\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", probe_code],
            capture_output=True,
            timeout=10,
            check=False,
            cwd=str(REPO_ROOT),
            **subprocess_text_kwargs(),
        )
        assert proc.returncode == 0 and "JOB_OK" in (proc.stdout or ""), (proc.returncode, proc.stdout, proc.stderr)
    return "mutex enforces single instance and kill-on-close Job Object returns valid handle"


def test_desktop_headless_smoke() -> str:
    from pianosheet import desktop

    with tempfile.TemporaryDirectory() as td:
        portable = Path(td) / "媽媽的 鋼琴譜 PianoStudio"
        seed_report = portable / "app" / "seed_data" / "v2-track-a" / "demo" / "report.json"
        seed_report.parent.mkdir(parents=True, exist_ok=True)
        seed_report.write_text('{"song_id": "demo"}', encoding="utf-8")
        seed_mp3 = portable / "app" / "seed_data" / "ui-uploads" / "demo.mp3"
        seed_mp3.parent.mkdir(parents=True, exist_ok=True)
        seed_mp3.write_bytes(b"ID3demo")

        buf = io.StringIO()
        with _saved_full_env(("PATH", "LOCALAPPDATA")):
            with _clean_pianosheet_env():
                with _forbid_torch_import():
                    with contextlib.redirect_stdout(buf):
                        rc = desktop.main(["--portable-root", str(portable), "--headless-smoke"])
        assert rc == 0, (rc, buf.getvalue())
        payload = json.loads(buf.getvalue().strip().splitlines()[-1])
        health = payload["health"]
        assert health.get("ok") is True, payload
        assert health.get("offline_mode") is True, payload
        assert (portable / "Data" / ".seeded").is_file()

        port = int(payload["port"])
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                raise AssertionError(f"Server still listening on port {port} after headless smoke exit")
        except OSError:
            pass
    return "headless smoke exited 0, /api/health ok+offline, seeded Data, shut down cleanly without torch"


def test_unified_venv_fallback() -> str:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        unified_py = root / ".venv" / "Scripts" / "python.exe"
        unified_py.parent.mkdir(parents=True, exist_ok=True)
        unified_py.write_bytes(b"")

        legacy_py = root / ".venv-track-a" / "Scripts" / "python.exe"
        legacy_py.parent.mkdir(parents=True, exist_ok=True)
        legacy_py.write_bytes(b"")

        override_py = root / "override" / "python.exe"
        missing_py = root / "missing" / "python.exe"
        missing_unified = root / "no-venv" / "python.exe"

        # 1. Role venv missing + UNIFIED_VENV_PYTHON exists -> all roles resolve to unified_py
        with (
            patch.object(common_mod, "TRACK_A_VENV_PYTHON", missing_py),
            patch.object(common_mod, "SS2_VENV_PYTHON", missing_py),
            patch.object(common_mod, "LYRICS_VENV_PYTHON", missing_py),
            patch.object(common_mod, "UNIFIED_VENV_PYTHON", unified_py),
            _clean_pianosheet_env(),
        ):
            for role in ("track_a", "sheetsage2", "lyrics"):
                assert get_python_exe(role) == unified_py, (role, get_python_exe(role))

        # 2. Legacy role venv exists -> legacy wins for that role, others fall back to unified_py
        with (
            patch.object(common_mod, "TRACK_A_VENV_PYTHON", legacy_py),
            patch.object(common_mod, "SS2_VENV_PYTHON", missing_py),
            patch.object(common_mod, "LYRICS_VENV_PYTHON", missing_py),
            patch.object(common_mod, "UNIFIED_VENV_PYTHON", unified_py),
            _clean_pianosheet_env(),
        ):
            assert get_python_exe("track_a") == legacy_py
            assert get_python_exe("sheetsage2") == unified_py
            assert get_python_exe("lyrics") == unified_py

        # 3. PIANOSHEET_PYTHON_EXE env override wins over both legacy and unified
        with (
            patch.object(common_mod, "TRACK_A_VENV_PYTHON", legacy_py),
            patch.object(common_mod, "SS2_VENV_PYTHON", missing_py),
            patch.object(common_mod, "LYRICS_VENV_PYTHON", missing_py),
            patch.object(common_mod, "UNIFIED_VENV_PYTHON", unified_py),
            _clean_pianosheet_env({"PIANOSHEET_PYTHON_EXE": str(override_py)}),
        ):
            for role in ("track_a", "sheetsage2", "lyrics"):
                assert get_python_exe(role) == override_py, (role, get_python_exe(role))

        # 4. Both role venv and UNIFIED_VENV_PYTHON missing -> returns role default
        with (
            patch.object(common_mod, "TRACK_A_VENV_PYTHON", missing_py),
            patch.object(common_mod, "SS2_VENV_PYTHON", missing_py),
            patch.object(common_mod, "LYRICS_VENV_PYTHON", missing_py),
            patch.object(common_mod, "UNIFIED_VENV_PYTHON", missing_unified),
            _clean_pianosheet_env(),
        ):
            for role in ("track_a", "sheetsage2", "lyrics"):
                assert get_python_exe(role) == missing_py, (role, get_python_exe(role))

    return "env override > legacy role venv > unified .venv > role default PASS"


def run_self_test() -> int:
    tests = [
        ("1 Dev defaults when env unset", test_dev_defaults_when_env_unset),
        ("2 Env overrides & invalid role", test_env_overrides_and_invalid_role),
        ("3 detect_torch_device cache & smoke fallback", test_detect_torch_device_cache_and_smoke_fallback),
        ("4 probe_hardware_subprocess & get_hardware_info", test_probe_hardware_subprocess_and_get_hardware_info),
        ("5 subprocess kwargs", test_subprocess_kwargs),
        ("6 ss2_adapter explicit device & offline flag", test_ss2_adapter_explicit_device_and_offline_flag),
        ("7 transkun_adapter dynamic python & auto device", test_transkun_adapter_uses_dynamic_python_and_auto_device),
        ("8 piano_quantize Beat This detect_torch_device", test_piano_quantize_beat_this_uses_detect_device),
        ("9 audio_render dynamic MuseScore & windowless", test_audio_render_uses_dynamic_musescore_and_windowless),
        ("10 piano_sep dynamic models_dir, ffmpeg & windowless", test_piano_sep_uses_dynamic_models_dir_ffmpeg_and_windowless),
        ("11 lyrics_align dynamic python & app_dir cwd", test_lyrics_align_uses_dynamic_python_and_app_dir_cwd),
        ("12 lyrics_worker select_device & ffmpeg_exe", test_lyrics_worker_select_device_and_ffmpeg_exe),
        ("13 youtube_dl offline error & ffmpeg_location", test_youtube_dl_offline_error_message),
        ("14 track_a CLI --device default auto", test_track_a_cli_device_default_auto),
        ("15 resolve_runtime_roots writable & unicode", test_resolve_runtime_roots_writable_and_unicode),
        ("16 resolve_runtime_roots read-only fallback", test_resolve_runtime_roots_readonly_fallback),
        ("17 configure_offline_env", test_configure_offline_env),
        ("18 seed_sample_songs once & no reseed", test_seed_sample_songs_once_and_no_reseed_after_delete),
        ("19 single-instance mutex & Job Object", test_single_instance_mutex_and_job_object),
        ("20 desktop headless smoke", test_desktop_headless_smoke),
        ("21 Unified .venv fallback precedence", test_unified_venv_fallback),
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
