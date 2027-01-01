"""Portable Windows folder builder for PianoStudio (offline GPU+CPU bundle).

Usage:
    python tools/windows_pkg/build_portable.py --self-test
    python tools/windows_pkg/build_portable.py --dry-run
    python tools/windows_pkg/build_portable.py [--out-dir dist/PianoStudio] [--zip]
        [--skip-python] [--skip-models] [--skip-seed]
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pianosheet.common import APP_VERSION, subprocess_text_kwargs  # noqa: E402

PKG_DIR = Path(__file__).resolve().parent
BUILD_CACHE_DIR = PKG_DIR / "build"
REQUIREMENTS_FILE = PKG_DIR / "requirements-unified.txt"
LAUNCHER_CS = PKG_DIR / "launcher" / "PianoStudioLauncher.cs"
ICON_SCRIPT = PKG_DIR / "launcher" / "make_icon.py"
README_TEMPLATE = PKG_DIR / "README-template.txt"
README_OUTPUT_NAME = "使用前請先看我.txt"

DEFAULT_OUT_DIR = REPO_ROOT / "dist" / "PianoStudio"
PYTORCH_INDEX_URL = "https://download.pytorch.org/whl/cu128"
PYTORCH_SPECS = ("torch==2.11.0", "torchaudio==2.11.0", "torchvision==0.26.0")

CSC_EXE = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
MUSESCORE_SRC_DIR = Path(r"C:\Program Files\MuseScore 4")
MSVC_RUNTIME_DLLS = (
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "msvcp140_atomic_wait.dll",
    "msvcp140_codecvt_ids.dll",
    "concrt140.dll",
)
REQUIRED_GUIDE_FILES = (
    "index.html",
    "01-feature-overview.mp4",
    "02-step-by-step-tutorial.mp4",
    "PianoStudio-User-Guide.pdf",
)

SAMPLE_SONG_ID = "kevin_macleod-heartbreaking"
SAMPLE_SONG_TITLE = "Heartbreaking (Kevin MacLeod)"
SAMPLE_AUDIO_SRC = REPO_ROOT / "audio" / f"{SAMPLE_SONG_ID}.mp3"

TRACK_A_MODELS_SRC = REPO_ROOT / "Datasets" / "track-a-models"
SS2_MODELS_SRC = REPO_ROOT / "Datasets" / "sheetsage2" / "SheetSage2"
MERT_CACHE_SRC = (
    Path.home() / ".cache" / "huggingface" / "hub" / "models--m-a-p--MERT-v2-FullSong"
)
TORCH_CHECKPOINTS_SRC = Path.home() / ".cache" / "torch" / "hub" / "checkpoints"

ROFORMER_INST_CKPT = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"
ROFORMER_INST_YAML = "model_bs_roformer_ep_317_sdr_12.9755.yaml"
ROFORMER_INST_SHA256 = {
    ROFORMER_INST_CKPT: "5b84f37e8d444c8cb30c79d77f613a41c05868ff9c9ac6c7049c00aefae115aa",
    ROFORMER_INST_YAML: "2bfdd16c656bd9519aba757cc4f8834b7ede675eb1e00ec4772d74ae1c41af7f",
}
ROFORMER_INST_FALLBACK_URLS = {
    ROFORMER_INST_CKPT: (
        "https://github.com/TRvlvr/model_repo/releases/download/"
        "all_public_uvr_models/model_bs_roformer_ep_317_sdr_12.9755.ckpt"
    ),
    ROFORMER_INST_YAML: (
        "https://raw.githubusercontent.com/TRvlvr/application_data/main/"
        "mdx_model_data/mdx_c_configs/model_bs_roformer_ep_317_sdr_12.9755.yaml"
    ),
}

WEBVIEW2_BOOTSTRAPPER_NAME = "MicrosoftEdgeWebview2Setup.exe"
WEBVIEW2_BOOTSTRAPPER_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"

MERT_SNAPSHOT_GLOB = (
    "app/models/hf_cache/hub/models--m-a-p--MERT-v2-FullSong/snapshots/*/model.safetensors"
)
REQUIRED_MODEL_REL_PATHS = (
    "app/models/track_a/BS-Roformer-SW.ckpt",
    "app/models/track_a/BS-Roformer-SW.yaml",
    f"app/models/track_a/{ROFORMER_INST_CKPT}",
    f"app/models/track_a/{ROFORMER_INST_YAML}",
    "app/models/torch_cache/hub/checkpoints/model.pt",
    "app/models/torch_cache/hub/checkpoints/beat_this-final0.ckpt",
    "app/models/sheetsage2/infer.py",
    "app/models/sheetsage2/model.safetensors",
)
VERIFIED_MODEL_SPECS = (
    ("BS-Roformer-SW", "app/models/track_a/BS-Roformer-SW.ckpt"),
    ("BS-Roformer-Viperx-1297", f"app/models/track_a/{ROFORMER_INST_CKPT}"),
    ("MMS_FA", "app/models/torch_cache/hub/checkpoints/model.pt"),
    ("Beat This!", "app/models/torch_cache/hub/checkpoints/beat_this-final0.ckpt"),
    ("SheetSage2", "app/models/sheetsage2/model.safetensors"),
)
REQUIRED_RUNTIME_REL_PATHS = (
    "PianoStudio.exe",
    README_OUTPUT_NAME,
    "app/runtime/python/python.exe",
    "app/runtime/python/pythonw.exe",
    *(f"app/runtime/python/{dll}" for dll in MSVC_RUNTIME_DLLS),
    "app/runtime/musescore/bin/MuseScore4.exe",
    "app/runtime/ffmpeg/ffmpeg.exe",
    "app/pianosheet/desktop.py",
    *(f"app/guide/{name}" for name in REQUIRED_GUIDE_FILES),
    f"app/seed_data/ui-uploads/{SAMPLE_SONG_ID}.mp3",
    f"app/seed_data/v2-track-a/{SAMPLE_SONG_ID}/report.json",
)
COMPONENT_REL_PATHS = (
    "app/runtime/python",
    "app/runtime/musescore",
    "app/runtime/ffmpeg",
    "app/models/hf_cache",
    "app/models/torch_cache",
    "app/models/sheetsage2",
    "app/models/track_a",
    "app/pianosheet",
    "app/guide",
    "app/seed_data",
    "app/redist",
)
_SITE_PACKAGES_SCAN_SUFFIXES = {".pth", ".cfg", ".egg-link"}
_SITE_PACKAGES_SCAN_NAMES = {"direct_url.json", "pyvenv.cfg"}
_TEXT_SCAN_SUFFIXES = {
    ".pth",
    ".cfg",
    ".egg-link",
    ".ini",
    ".json",
    ".md",
    ".txt",
    ".py",
    ".bat",
    ".cmd",
    ".ps1",
    ".sh",
    ".html",
    ".js",
    ".css",
    ".musicxml",
    ".yaml",
    ".yml",
}


def default_forbidden_tokens(include_musescore: bool = False) -> tuple[str, ...]:
    """Build dev-machine path tokens that must not leak into portable outputs."""
    raw_paths = [
        REPO_ROOT,
        Path.home() / ".cache",
        Path.home() / "AppData" / "Roaming" / "uv",
        Path.home(),
    ]
    if include_musescore:
        raw_paths.append(MUSESCORE_SRC_DIR)

    tokens: list[str] = []
    seen: set[str] = set()
    for p in raw_paths:
        s = str(p)
        for variant in (s, s.replace("\\", "/")):
            low = variant.lower()
            if variant and low not in seen:
                seen.add(low)
                tokens.append(variant)
    return tuple(tokens)


def _normalize_token_variants(forbidden_tokens: tuple[str, ...]) -> list[str]:
    variants: list[str] = []
    seen: set[str] = set()
    for tok in forbidden_tokens:
        if not tok:
            continue
        for cand in (
            tok,
            tok.replace("\\", "/"),
            tok.replace("/", "\\"),
            tok.replace("/", "\\").replace("\\", "\\\\"),
        ):
            low = cand.lower()
            if low not in seen:
                seen.add(low)
                variants.append(cand)
    return variants


def scan_for_dev_paths(root: Path, forbidden_tokens: tuple[str, ...]) -> list[str]:
    """Scan portable directories for leaked dev-machine paths and Scripts/*.exe remnants."""
    if not root.exists():
        return []

    findings: list[str] = []
    variants = _normalize_token_variants(forbidden_tokens)
    variants_low = [(v, v.lower()) for v in variants]
    byte_patterns = [
        (v, v.lower().encode("utf-8", errors="ignore"), v.lower().encode("utf-16le", errors="ignore"))
        for v in variants
    ]

    for path in sorted(root.rglob("*"), key=lambda p: str(p)):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part == "__pycache__" for part in rel.parts):
            continue

        in_site_packages = root.name.lower() == "site-packages" or any(
            part.lower() == "site-packages" for part in rel.parts[:-1]
        )
        in_scripts = (not in_site_packages) and (
            root.name.lower() == "scripts"
            or any(part.lower() == "scripts" for part in rel.parts[:-1])
        )
        suffix = path.suffix.lower()
        name_low = path.name.lower()

        if in_scripts and suffix == ".exe":
            matched_tok: str | None = None
            try:
                raw_bytes = path.read_bytes()
                raw_low = raw_bytes.lower()
                for tok, pat_utf8, pat_utf16 in byte_patterns:
                    if (pat_utf8 and pat_utf8 in raw_low) or (pat_utf16 and pat_utf16 in raw_low):
                        matched_tok = tok
                        break
            except OSError as exc:
                findings.append(f"Unreadable Scripts executable {path}: {exc}")
                continue
            if matched_tok:
                findings.append(
                    f"Scripts executable remnant containing {matched_tok!r}: {path}"
                )
            else:
                findings.append(f"Scripts executable remnant: {path}")
            continue

        if in_scripts:
            should_scan_text = True
        elif in_site_packages:
            should_scan_text = (
                suffix in _SITE_PACKAGES_SCAN_SUFFIXES or name_low in _SITE_PACKAGES_SCAN_NAMES
            )
        else:
            should_scan_text = suffix in _TEXT_SCAN_SUFFIXES or name_low == "pyvenv.cfg"

        if not should_scan_text:
            continue

        try:
            text_low = path.read_text(encoding="utf-8", errors="ignore").lower()
        except OSError as exc:
            findings.append(f"Unreadable file {path}: {exc}")
            continue

        for tok, tok_low in variants_low:
            if tok_low in text_low:
                findings.append(f"Forbidden dev path token {tok!r} in {path}")
                break

    return findings


def validate_manifest(dist_root: Path) -> list[str]:
    """Validate app/build_manifest.json and confirm all required files and models exist."""
    errors: list[str] = []
    manifest_path = dist_root / "app" / "build_manifest.json"
    if not manifest_path.is_file():
        return [f"Missing build manifest: {manifest_path}"]

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"Invalid build manifest JSON ({manifest_path}): {exc}"]

    if not isinstance(manifest, dict):
        return ["Build manifest root must be a JSON object"]

    for key in ("version", "built_at", "component_sizes_bytes", "required_files", "verified_models"):
        if key not in manifest:
            errors.append(f"Manifest missing key: {key}")

    dist_resolved = dist_root.resolve()

    def _safe_dist_rel(rel_str: str) -> Path | None:
        norm_s = rel_str.replace("\\", "/")
        if norm_s.startswith("/") or ".." in norm_s.split("/"):
            return None
        p_rel = Path(*norm_s.split("/"))
        if p_rel.is_absolute() or p_rel.drive:
            return None
        resolved_fp = (dist_resolved / p_rel).resolve()
        return resolved_fp if resolved_fp.is_relative_to(dist_resolved) else None

    req_files = manifest.get("required_files")
    listed_paths: set[str] = set()
    if not isinstance(req_files, list) or not req_files:
        errors.append("Manifest 'required_files' must be a non-empty list")
    else:
        for rel in req_files:
            if not isinstance(rel, str) or not rel.strip():
                errors.append(f"Invalid required_files entry: {rel!r}")
                continue
            norm = rel.replace("\\", "/")
            fp = _safe_dist_rel(norm)
            if fp is None:
                errors.append(f"Path escapes dist_root: {rel!r}")
                continue
            listed_paths.add(norm)
            if not fp.is_file() or fp.stat().st_size <= 0:
                errors.append(f"Missing or empty required file: {norm}")

    verified_models = manifest.get("verified_models")
    verified_paths: set[str] = set()
    if not isinstance(verified_models, list) or not verified_models:
        errors.append("Manifest 'verified_models' must be a non-empty list")
    else:
        for entry in verified_models:
            if not isinstance(entry, dict):
                errors.append(f"Invalid verified_models entry: {entry!r}")
                continue
            rel = entry.get("rel_path")
            recorded_size = entry.get("size_bytes")
            if not isinstance(rel, str) or not rel.strip():
                errors.append(f"verified_models entry missing rel_path: {entry!r}")
                continue
            norm = rel.replace("\\", "/")
            fp = _safe_dist_rel(norm)
            if fp is None:
                errors.append(f"Path escapes dist_root: {rel!r}")
                continue
            verified_paths.add(norm)
            if not fp.is_file():
                errors.append(f"Missing verified model file: {norm}")
                continue
            actual_size = fp.stat().st_size
            if actual_size <= 0:
                errors.append(f"Empty verified model file: {norm}")
            elif not isinstance(recorded_size, int) or recorded_size != actual_size:
                errors.append(
                    f"Model size mismatch for {norm}: manifest={recorded_size}, actual={actual_size}"
                )

    for rel in REQUIRED_RUNTIME_REL_PATHS:
        fp = _safe_dist_rel(rel)
        if fp is None or not fp.is_file() or fp.stat().st_size <= 0:
            msg = f"Missing required runtime file: {rel}"
            if msg not in errors:
                errors.append(msg)
        if rel not in listed_paths:
            errors.append(f"Manifest does not list required runtime file: {rel}")

    for rel in REQUIRED_MODEL_REL_PATHS:
        fp = dist_root / Path(*rel.split("/"))
        if not fp.is_file() or fp.stat().st_size <= 0:
            msg = f"Missing required model file: {rel}"
            if msg not in errors:
                errors.append(msg)
        if rel not in listed_paths and rel not in verified_paths:
            errors.append(f"Manifest does not list required model file: {rel}")

    mert_hits = [
        p for p in sorted(dist_root.glob(MERT_SNAPSHOT_GLOB)) if p.is_file() and p.stat().st_size > 0
    ]
    if not mert_hits:
        errors.append(f"Missing MERT-v2-FullSong snapshot matching {MERT_SNAPSHOT_GLOB}")
    else:
        mert_rels = [p.relative_to(dist_root).as_posix() for p in mert_hits]
        if not any(r in verified_paths for r in mert_rels):
            errors.append(f"Manifest verified_models missing MERT snapshot ({mert_rels[0]})")

    return errors


def _dir_size_bytes(directory: Path) -> int:
    if not directory.exists():
        return 0
    total = 0
    for p in directory.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                continue
    return total


def _is_valid_standalone_python(exe_path: Path) -> bool:
    if not exe_path.is_file():
        return False
    resolved_exe = exe_path.resolve()
    py_dir = resolved_exe.parent
    try:
        if py_dir.is_relative_to(REPO_ROOT.resolve()):
            return False
    except ValueError:
        pass
    if (py_dir / "pyvenv.cfg").exists():
        return False
    if not (py_dir / "python.exe").is_file() or not (py_dir / "pythonw.exe").is_file():
        return False
    return True


def locate_standalone_python(uv_exe: str | None = None) -> tuple[Path, str]:
    """Locate uv-managed standalone CPython 3.11 directory (never repo .venv)."""
    uv = uv_exe or shutil.which("uv")
    if not uv:
        raise RuntimeError("uv executable not found in PATH")

    clean_env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    find_proc = subprocess.run(
        [uv, "python", "find", "3.11", "--managed-python", "--no-project"],
        cwd=tempfile.gettempdir(),
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
        **subprocess_text_kwargs(),
    )
    if find_proc.returncode == 0 and (find_proc.stdout or "").strip():
        cand = Path((find_proc.stdout or "").strip().splitlines()[-1].strip())
        if _is_valid_standalone_python(cand):
            py_dir = cand.resolve().parent
            ver_proc = subprocess.run(
                [str(py_dir / "python.exe"), "-c", "import platform; print(platform.python_version())"],
                capture_output=True,
                text=True,
                check=False,
                **subprocess_text_kwargs(),
            )
            ver = (ver_proc.stdout or "").strip() if ver_proc.returncode == 0 else "3.11"
            return py_dir, ver

    list_proc = subprocess.run(
        [uv, "python", "list", "--only-installed", "--managed-python", "--output-format", "json"],
        cwd=tempfile.gettempdir(),
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
        **subprocess_text_kwargs(),
    )
    if list_proc.returncode != 0:
        raise RuntimeError(
            f"uv python list failed (exit={list_proc.returncode}): {(list_proc.stderr or '').strip()}"
        )

    entries = json.loads(list_proc.stdout or "[]")
    candidates: list[tuple[tuple[int, int, int], Path, str]] = []
    for entry in entries:
        if entry.get("implementation") != "cpython":
            continue
        vp = entry.get("version_parts") or {}
        if vp.get("major") != 3 or vp.get("minor") != 11:
            continue
        raw_path = entry.get("path")
        if not raw_path:
            continue
        exe_path = Path(raw_path)
        if not _is_valid_standalone_python(exe_path):
            continue
        patch = int(vp.get("patch") or 0)
        pref = 1 if patch == 17 else 0
        candidates.append(((pref, patch, 0), exe_path.resolve().parent, str(entry.get("version") or "3.11")))

    if not candidates:
        raise RuntimeError(
            "No standalone uv-managed CPython 3.11 found outside repo .venv. "
            "Run: uv python install 3.11.17"
        )
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, py_dir, ver = candidates[0]
    return py_dir, ver


def _read_roformer_inst_urls() -> dict[str, str]:
    urls = dict(ROFORMER_INST_FALLBACK_URLS)
    checks_path = TRACK_A_MODELS_SRC / "download_checks.json"
    if not checks_path.is_file():
        return urls
    try:
        data = json.loads(checks_path.read_text(encoding="utf-8"))
        dl_section = data.get("other_network_list", {})
        for _model_label, mapping in dl_section.items():
            if not isinstance(mapping, dict):
                continue
            for key in (ROFORMER_INST_CKPT, ROFORMER_INST_YAML):
                val = mapping.get(key)
                if isinstance(val, str) and val.startswith("https://"):
                    urls[key] = val
    except (OSError, json.JSONDecodeError):
        pass
    return urls


def _find_roformer_inst_local(filename: str) -> Path | None:
    for base in (TRACK_A_MODELS_SRC, BUILD_CACHE_DIR / "models"):
        cand = base / filename
        if cand.is_file() and cand.stat().st_size > 0:
            return cand
    return None


def _download_file(
    url: str,
    dest: Path,
    timeout_s: int = 120,
    *,
    expected_sha256: str | None = None,
    min_bytes: int = 1,
    allow_http: bool = False,
) -> Path:
    if not allow_http and not str(url).lower().startswith("https://"):
        raise ValueError(f"Refusing non-HTTPS download URL: {url}")
    import hashlib
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "PianoStudio-Builder/2.0"})
    try:
        hasher = hashlib.sha256()
        total = 0
        with urllib.request.urlopen(req, timeout=timeout_s) as resp, tmp_path.open("wb") as out:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
                total += len(chunk)
                out.write(chunk)
        if total < max(1, min_bytes):
            raise RuntimeError(f"Downloaded file too small ({total} < {min_bytes} bytes): {url}")
        if expected_sha256 is not None:
            got = hasher.hexdigest().lower()
            want = expected_sha256.strip().lower()
            if got != want:
                raise RuntimeError(f"SHA-256 mismatch for {url}: got {got}, expected {want}")
        tmp_path.replace(dest)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return dest


def _verify_authenticode_microsoft(exe_path: Path) -> None:
    """Verify Authenticode signature is Valid and issued to Microsoft on Windows."""
    if sys.platform != "win32":
        return
    ps_cmd = (
        "$sig = Get-AuthenticodeSignature -LiteralPath '"
        + str(exe_path).replace("'", "''")
        + "'; "
        "if ($sig.Status -ne 'Valid' -or -not ($sig.SignerCertificate.Subject -match 'Microsoft')) "
        "{ exit 1 }"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        timeout=30,
        **subprocess_text_kwargs(),
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Authenticode Microsoft signature verification failed for {exe_path}")


def resolve_sources(
    skip_python: bool = False,
    skip_models: bool = False,
    skip_seed: bool = False,
) -> dict[str, object]:
    """Resolve and validate all local build inputs before copying or building."""
    checks: list[tuple[str, str, bool, str]] = []
    missing: list[str] = []

    def record(label: str, path_desc: str, ok: bool, note: str = "", required: bool = True) -> None:
        checks.append((label, path_desc, ok, note))
        if required and not ok:
            missing.append(f"{label}: {path_desc}" + (f" ({note})" if note else ""))

    uv_exe = shutil.which("uv")
    record("uv", uv_exe or "NOT FOUND", bool(uv_exe), required=not skip_python)

    py_dir: Path | None = None
    py_ver = ""
    if not skip_python:
        try:
            py_dir, py_ver = locate_standalone_python(uv_exe)
            record(
                "Standalone CPython 3.11",
                str(py_dir),
                True,
                f"v{py_ver}, no pyvenv.cfg",
            )
        except Exception as exc:
            record("Standalone CPython 3.11", str(exc), False)
    else:
        record("Standalone CPython 3.11", "(skipped)", True, "via --skip-python", required=False)

    record("requirements-unified.txt", str(REQUIREMENTS_FILE), REQUIREMENTS_FILE.is_file(), required=not skip_python)
    record("pianosheet/", str(REPO_ROOT / "pianosheet"), (REPO_ROOT / "pianosheet" / "desktop.py").is_file())

    guide_dir = REPO_ROOT / "Docs" / "guide"
    record("Docs/guide/", str(guide_dir), guide_dir.is_dir())
    for gf in REQUIRED_GUIDE_FILES:
        gp = guide_dir / gf
        ok = gp.is_file() and gp.stat().st_size > 0
        note = f"{gp.stat().st_size:,} B" if ok else "missing (gitignored artifact)"
        record(f"Guide: {gf}", str(gp), ok, note)

    ms_exe = MUSESCORE_SRC_DIR / "bin" / "MuseScore4.exe"
    record("MuseScore 4", str(ms_exe), ms_exe.is_file())
    ms_bin = MUSESCORE_SRC_DIR / "bin"
    missing_dlls = [d for d in MSVC_RUNTIME_DLLS if not (ms_bin / d).is_file()]
    record(
        "MSVC 14.x DLLs (8)",
        str(ms_bin),
        len(missing_dlls) == 0,
        "all 8 found" if not missing_dlls else f"missing: {', '.join(missing_dlls)}",
    )

    ffmpeg_exe = shutil.which("ffmpeg")
    record("ffmpeg.exe", ffmpeg_exe or "NOT FOUND", bool(ffmpeg_exe))

    if not skip_models:
        mert_snaps = sorted(MERT_CACHE_SRC.glob("snapshots/*/model.safetensors"))
        record(
            "MERT-v2-FullSong cache",
            str(MERT_CACHE_SRC),
            bool(mert_snaps) and mert_snaps[0].stat().st_size > 0,
            mert_snaps[0].parent.name if mert_snaps else "snapshots/*/model.safetensors missing",
        )
        record(
            "SheetSage2 snapshot",
            str(SS2_MODELS_SRC),
            (SS2_MODELS_SRC / "infer.py").is_file() and (SS2_MODELS_SRC / "model.safetensors").is_file(),
        )
        for fname in ("BS-Roformer-SW.ckpt", "BS-Roformer-SW.yaml", "download_checks.json"):
            fp = TRACK_A_MODELS_SRC / fname
            record(f"Track A: {fname}", str(fp), fp.is_file() and fp.stat().st_size > 0)
        for fname in (ROFORMER_INST_CKPT, ROFORMER_INST_YAML):
            local_fp = _find_roformer_inst_local(fname)
            note = "cached locally" if local_fp else "will download during build"
            record(f"Track A: {fname}", str(local_fp or _read_roformer_inst_urls()[fname]), True, note, required=False)
        for fname in ("model.pt", "beat_this-final0.ckpt"):
            fp = TORCH_CHECKPOINTS_SRC / fname
            record(f"Torch ckpt: {fname}", str(fp), fp.is_file() and fp.stat().st_size > 0)
    else:
        record("Offline models", "(skipped)", True, "via --skip-models", required=False)

    record(
        f"Sample audio ({SAMPLE_SONG_ID})",
        str(SAMPLE_AUDIO_SRC),
        SAMPLE_AUDIO_SRC.is_file() and SAMPLE_AUDIO_SRC.stat().st_size > 0,
        required=not skip_seed,
    )
    record("csc.exe", str(CSC_EXE), CSC_EXE.is_file())
    record("PianoStudioLauncher.cs", str(LAUNCHER_CS), LAUNCHER_CS.is_file())
    record("make_icon.py", str(ICON_SCRIPT), ICON_SCRIPT.is_file())
    record("README-template.txt", str(README_TEMPLATE), README_TEMPLATE.is_file())

    wv2_cache = BUILD_CACHE_DIR / "redist" / WEBVIEW2_BOOTSTRAPPER_NAME
    record(
        WEBVIEW2_BOOTSTRAPPER_NAME,
        str(wv2_cache if wv2_cache.is_file() else WEBVIEW2_BOOTSTRAPPER_URL),
        True,
        "cached locally" if wv2_cache.is_file() else "optional download during build",
        required=False,
    )

    return {
        "uv_exe": uv_exe,
        "python_src_dir": py_dir,
        "python_version": py_ver,
        "ffmpeg_exe": ffmpeg_exe,
        "checks": checks,
        "missing": missing,
    }


def _copytree_replace(
    src: Path,
    dst: Path,
    *,
    symlinks: bool = False,
    ignore=None,
) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dst, symlinks=symlinks, ignore=ignore)


def _prune_python_bytecode(py_root: Path) -> tuple[int, int]:
    removed_dirs = 0
    removed_files = 0
    for path in sorted(py_root.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if path.is_dir() and path.name == "__pycache__":
            shutil.rmtree(path, ignore_errors=True)
            removed_dirs += 1
        elif path.is_file() and path.suffix.lower() in (".pyc", ".pyo"):
            path.unlink(missing_ok=True)
            removed_files += 1
    return removed_dirs, removed_files


def stage_python_and_packages(dist_root: Path, python_src_dir: Path, uv_exe: str) -> Path:
    """Stage standalone CPython 3.11 and install unified CUDA PyTorch + requirements."""
    py_dst = dist_root / "app" / "runtime" / "python"
    print(f"[Stage 1] Copying standalone CPython from {python_src_dir} -> {py_dst}", flush=True)
    _copytree_replace(python_src_dir, py_dst, symlinks=False)

    if (py_dst / "pyvenv.cfg").exists():
        raise RuntimeError(f"Refusing venv copy containing pyvenv.cfg: {py_dst / 'pyvenv.cfg'}")

    stage_python = py_dst / "python.exe"
    if not stage_python.is_file() or not (py_dst / "pythonw.exe").is_file():
        raise RuntimeError(f"Staged Python executables missing under {py_dst}")

    print("[Stage 2] Installing PyTorch CUDA 12.8 stack ...", flush=True)
    subprocess.run(
        [
            uv_exe,
            "pip",
            "install",
            "--python",
            str(stage_python),
            "--break-system-packages",
            "--index-url",
            PYTORCH_INDEX_URL,
            *PYTORCH_SPECS,
        ],
        check=True,
    )

    print(f"[Stage 2] Installing unified packages from {REQUIREMENTS_FILE.name} ...", flush=True)
    subprocess.run(
        [
            uv_exe,
            "pip",
            "install",
            "--python",
            str(stage_python),
            "--break-system-packages",
            "-r",
            str(REQUIREMENTS_FILE),
        ],
        check=True,
    )

    scripts_dir = py_dst / "Scripts"
    removed_exes = 0
    removed_scripts = 0
    if scripts_dir.is_dir():
        for entry in sorted(scripts_dir.iterdir(), key=lambda p: p.name):
            if entry.is_file() and entry.name != ".empty":
                if entry.suffix.lower() == ".exe":
                    removed_exes += 1
                else:
                    removed_scripts += 1
                entry.unlink(missing_ok=True)
    pruned_dirs, pruned_files = _prune_python_bytecode(py_dst)
    print(
        f"[Stage 2] Removed {removed_exes} Scripts/*.exe launchers, "
        f"{removed_scripts} Scripts/* wrapper files, "
        f"{pruned_dirs} __pycache__ dirs, {pruned_files} .pyc/.pyo files",
        flush=True,
    )
    return stage_python


def _ignore_pianosheet(_dir: str, names: list[str]) -> set[str]:
    ignored: set[str] = set()
    for name in names:
        if name == "__pycache__":
            ignored.add(name)
        elif name.endswith((".pyc", ".pyo")):
            ignored.add(name)
        elif name.startswith("selftest") and name.endswith(".py"):
            ignored.add(name)
    return ignored


def _ignore_ss2(_dir: str, names: list[str]) -> set[str]:
    return {n for n in names if n in (".cache", "__pycache__") or n.endswith((".pyc", ".pyo"))}


def stage_app_and_runtimes(dist_root: Path, ffmpeg_exe: Path) -> None:
    """Copy pianosheet source, user guide, portable MuseScore 4, ffmpeg, and MSVC DLLs."""
    app_dir = dist_root / "app"
    print("[Stage 3] Copying pianosheet/, guide/, MuseScore 4, ffmpeg, and MSVC 14.x DLLs ...", flush=True)
    _copytree_replace(REPO_ROOT / "pianosheet", app_dir / "pianosheet", symlinks=False, ignore=_ignore_pianosheet)
    _copytree_replace(REPO_ROOT / "Docs" / "guide", app_dir / "guide", symlinks=False)
    _copytree_replace(MUSESCORE_SRC_DIR, app_dir / "runtime" / "musescore", symlinks=False)

    ffmpeg_dst = app_dir / "runtime" / "ffmpeg" / "ffmpeg.exe"
    ffmpeg_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ffmpeg_exe, ffmpeg_dst)

    py_dst = app_dir / "runtime" / "python"
    ms_bin = app_dir / "runtime" / "musescore" / "bin"
    if py_dst.is_dir():
        for dll in MSVC_RUNTIME_DLLS:
            src_dll = ms_bin / dll
            if not src_dll.is_file():
                raise RuntimeError(f"Missing MSVC runtime DLL in MuseScore bin: {src_dll}")
            shutil.copy2(src_dll, py_dst / dll)
    else:
        print(f"[Stage 3] [warn] {py_dst} missing (--skip-python); skipped copying 8 MSVC DLLs", flush=True)


def stage_models(dist_root: Path) -> None:
    """Copy offline HuggingFace, SheetSage2, Track A (including Viperx-1297), and Torch models."""
    models_dir = dist_root / "app" / "models"
    print("[Stage 4] Copying offline models (dereferencing symlinks) ...", flush=True)

    mert_dst = models_dir / "hf_cache" / "hub" / "models--m-a-p--MERT-v2-FullSong"
    _copytree_replace(MERT_CACHE_SRC, mert_dst, symlinks=False)

    ss2_dst = models_dir / "sheetsage2"
    _copytree_replace(SS2_MODELS_SRC, ss2_dst, symlinks=False, ignore=_ignore_ss2)

    track_a_dst = models_dir / "track_a"
    if track_a_dst.exists():
        shutil.rmtree(track_a_dst)
    track_a_dst.mkdir(parents=True, exist_ok=True)
    for item in sorted(TRACK_A_MODELS_SRC.iterdir(), key=lambda p: p.name):
        dst_item = track_a_dst / item.name
        if item.is_file():
            shutil.copy2(item, dst_item)
        elif item.is_dir():
            shutil.copytree(item, dst_item, symlinks=False)

    inst_urls = _read_roformer_inst_urls()
    for fname in (ROFORMER_INST_CKPT, ROFORMER_INST_YAML):
        dst_fp = track_a_dst / fname
        if dst_fp.is_file() and dst_fp.stat().st_size > 0:
            continue
        local_fp = _find_roformer_inst_local(fname)
        if local_fp is None:
            cache_fp = BUILD_CACHE_DIR / "models" / fname
            print(f"[Stage 4] Downloading {fname} from {inst_urls[fname]} ...", flush=True)
            local_fp = _download_file(
                inst_urls[fname],
                cache_fp,
                timeout_s=600,
                expected_sha256=ROFORMER_INST_SHA256.get(fname),
            )
        shutil.copy2(local_fp, dst_fp)

    torch_dst = models_dir / "torch_cache" / "hub" / "checkpoints"
    torch_dst.mkdir(parents=True, exist_ok=True)
    for fname in ("model.pt", "beat_this-final0.ckpt"):
        shutil.copy2(TORCH_CHECKPOINTS_SRC / fname, torch_dst / fname)


def normalize_seed_report(report_path: Path) -> None:
    """Clear build-time absolute paths inside the seeded sample report.json."""
    data = json.loads(report_path.read_text(encoding="utf-8"))
    data["audio_path"] = None
    if isinstance(data.get("separation"), dict):
        data["separation"]["piano_path"] = None
    report_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def stage_seed_song(dist_root: Path) -> None:
    """Run Track A offline using staged Python and normalize report.json paths."""
    print(f"[Stage 5] Generating seeded sample song: {SAMPLE_SONG_ID} ...", flush=True)
    app_dir = dist_root / "app"
    stage_python = app_dir / "runtime" / "python" / "python.exe"
    if not stage_python.is_file():
        raise RuntimeError(f"Staged Python missing for sample seeding: {stage_python}")

    upload_dst = app_dir / "seed_data" / "ui-uploads" / f"{SAMPLE_SONG_ID}.mp3"
    upload_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SAMPLE_AUDIO_SRC, upload_dst)

    rel_audio = f"app/seed_data/ui-uploads/{SAMPLE_SONG_ID}.mp3"
    rel_out = "app/seed_data/v2-track-a"
    hf_modules_tmp = BUILD_CACHE_DIR / "hf_modules"
    hf_modules_tmp.mkdir(parents=True, exist_ok=True)

    sys_root = os.environ.get("SystemRoot", r"C:\Windows")
    ffmpeg_dir = app_dir / "runtime" / "ffmpeg"
    seed_env = {
        **os.environ,
        "PYTHONPATH": str(app_dir),
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PIANOSHEET_APP_DIR": str(app_dir),
        "PIANOSHEET_DATA_DIR": str(app_dir / "seed_data"),
        "PIANOSHEET_PYTHON_EXE": str(stage_python),
        "PIANOSHEET_MUSESCORE_EXE": str(app_dir / "runtime" / "musescore" / "bin" / "MuseScore4.exe"),
        "PIANOSHEET_SS2_DIR": str(app_dir / "models" / "sheetsage2"),
        "PIANOSHEET_TRACK_A_MODELS_DIR": str(app_dir / "models" / "track_a"),
        "PIANOSHEET_GUIDE_DIR": str(app_dir / "guide"),
        "PIANOSHEET_FFMPEG_EXE": str(ffmpeg_dir / "ffmpeg.exe"),
        "HF_HOME": str(app_dir / "models" / "hf_cache"),
        "HF_MODULES_CACHE": str(hf_modules_tmp),
        "TORCH_HOME": str(app_dir / "models" / "torch_cache"),
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "PATH": os.pathsep.join([str(ffmpeg_dir), str(Path(sys_root) / "System32"), sys_root]),
    }

    subprocess.run(
        [
            str(stage_python),
            "-m",
            "pianosheet.track_a",
            "--audio",
            rel_audio,
            "--song-id",
            SAMPLE_SONG_ID,
            "--title",
            SAMPLE_SONG_TITLE,
            "--sep-mode",
            "none",
            "--out-dir",
            rel_out,
            "--device",
            "auto",
        ],
        cwd=str(dist_root),
        env=seed_env,
        check=True,
    )

    report_path = app_dir / "seed_data" / "v2-track-a" / SAMPLE_SONG_ID / "report.json"
    if not report_path.is_file():
        raise RuntimeError(f"Track A seeding did not produce report.json: {report_path}")
    normalize_seed_report(report_path)
    print(f"[Stage 5] Normalized {report_path}", flush=True)


def stage_launcher_and_redist(dist_root: Path) -> None:
    """Generate icon, compile C# launcher, copy readme, and optionally fetch WebView2 setup."""
    print("[Stage 6] Building PianoStudio.ico, PianoStudio.exe, readme, and optional WebView2 setup ...", flush=True)
    BUILD_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    ico_path = BUILD_CACHE_DIR / "PianoStudio.ico"
    subprocess.run([sys.executable, str(ICON_SCRIPT), str(ico_path)], check=True)

    exe_path = dist_root / "PianoStudio.exe"
    exe_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            str(CSC_EXE),
            "/codepage:65001",
            "/target:winexe",
            f"/win32icon:{ico_path}",
            "/reference:System.Windows.Forms.dll",
            "/reference:System.Drawing.dll",
            f"/out:{exe_path}",
            str(LAUNCHER_CS),
        ],
        check=True,
    )

    shutil.copy2(README_TEMPLATE, dist_root / README_OUTPUT_NAME)

    redist_dir = dist_root / "app" / "redist"
    redist_dir.mkdir(parents=True, exist_ok=True)
    cached_wv2 = BUILD_CACHE_DIR / "redist" / WEBVIEW2_BOOTSTRAPPER_NAME
    if not cached_wv2.is_file() or cached_wv2.stat().st_size <= 0:
        try:
            print(f"[Stage 6] Downloading optional {WEBVIEW2_BOOTSTRAPPER_NAME} ...", flush=True)
            _download_file(
                WEBVIEW2_BOOTSTRAPPER_URL,
                cached_wv2,
                timeout_s=60,
                expected_sha256=os.environ.get("PIANOSHEET_WEBVIEW2_SHA256") or None,
            )
            try:
                _verify_authenticode_microsoft(cached_wv2)
            except Exception:
                cached_wv2.unlink(missing_ok=True)
                raise
        except (urllib.error.URLError, OSError, RuntimeError) as exc:
            print(f"[Stage 6] [warn] Skipping optional WebView2 bootstrapper ({exc})", flush=True)
            return
    shutil.copy2(cached_wv2, redist_dir / WEBVIEW2_BOOTSTRAPPER_NAME)


def write_build_manifest(
    dist_root: Path,
    python_version: str,
    skipped_stages: list[str],
) -> Path:
    """Write app/build_manifest.json with component sizes, required files, and verified models."""
    component_sizes: dict[str, int] = {}
    for rel in COMPONENT_REL_PATHS:
        component_sizes[rel] = _dir_size_bytes(dist_root / Path(*rel.split("/")))
    component_sizes["total"] = _dir_size_bytes(dist_root)

    verified_models: list[dict[str, object]] = []
    for name, rel in VERIFIED_MODEL_SPECS:
        fp = dist_root / Path(*rel.split("/"))
        if fp.is_file():
            verified_models.append(
                {"name": name, "rel_path": rel, "size_bytes": fp.stat().st_size}
            )
    for mert_fp in sorted(dist_root.glob(MERT_SNAPSHOT_GLOB)):
        if mert_fp.is_file():
            verified_models.append(
                {
                    "name": "MERT-v2-FullSong",
                    "rel_path": mert_fp.relative_to(dist_root).as_posix(),
                    "size_bytes": mert_fp.stat().st_size,
                }
            )

    required_files = list(REQUIRED_RUNTIME_REL_PATHS)
    for rel in REQUIRED_MODEL_REL_PATHS:
        if rel not in required_files:
            required_files.append(rel)

    manifest = {
        "version": APP_VERSION,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "python_version": python_version or "skipped",
        "torch_index": PYTORCH_INDEX_URL,
        "torch_specs": list(PYTORCH_SPECS),
        "skipped_stages": list(skipped_stages),
        "component_sizes_bytes": component_sizes,
        "required_files": required_files,
        "verified_models": verified_models,
    }
    manifest_path = dist_root / "app" / "build_manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest_path


def stage_verify(dist_root: Path, skipped_stages: list[str]) -> None:
    """Run dev-path leak scan and manifest validation on the staged portable bundle."""
    print("[Stage 7] Running leak scans and manifest validation ...", flush=True)
    base_tokens = default_forbidden_tokens(include_musescore=False)
    strict_tokens = default_forbidden_tokens(include_musescore=True)

    scan_targets = [
        ("site-packages", dist_root / "app" / "runtime" / "python" / "Lib" / "site-packages", strict_tokens),
        ("Scripts", dist_root / "app" / "runtime" / "python" / "Scripts", strict_tokens),
        ("pianosheet", dist_root / "app" / "pianosheet", base_tokens),
        ("seed_data", dist_root / "app" / "seed_data", strict_tokens),
    ]
    findings: list[str] = []
    for label, target, tokens in scan_targets:
        if not target.exists():
            continue
        hits = scan_for_dev_paths(target, tokens)
        if hits:
            print(f"  [FAIL] {label}: {len(hits)} finding(s)", flush=True)
            for h in hits[:20]:
                print(f"    - {h}", flush=True)
            findings.extend(hits)
        else:
            print(f"  [OK] {label}: clean", flush=True)

    if findings:
        raise RuntimeError(f"Dev-path leak scan failed with {len(findings)} finding(s)")

    manifest_errors = validate_manifest(dist_root)
    if skipped_stages:
        if manifest_errors:
            print(
                f"  [warn] Partial build (--skip={','.join(skipped_stages)}); "
                f"{len(manifest_errors)} manifest check(s) deferred to full build.",
                flush=True,
            )
    elif manifest_errors:
        for err in manifest_errors:
            print(f"  [FAIL] manifest: {err}", flush=True)
        raise RuntimeError(f"Manifest validation failed with {len(manifest_errors)} error(s)")
    else:
        print("  [OK] build_manifest.json verified", flush=True)


def create_zip_archive(dist_root: Path, zip_path: Path) -> Path:
    """Create a ZIP64 archive of dist_root."""
    print(f"[Stage 8] Creating ZIP64 archive: {zip_path} ...", flush=True)
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()
    base_name = dist_root.name
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
        for fp in sorted(dist_root.rglob("*"), key=lambda p: str(p)):
            if fp.is_file():
                arcname = f"{base_name}/{fp.relative_to(dist_root).as_posix()}"
                zf.write(fp, arcname=arcname)
    print(f"[Stage 8] Wrote {zip_path} ({zip_path.stat().st_size:,} bytes)", flush=True)
    return zip_path


def _create_stub_valid_dist(root: Path) -> None:
    """Create a minimal valid portable tree and manifest for --self-test."""
    for rel in (*REQUIRED_RUNTIME_REL_PATHS, *REQUIRED_MODEL_REL_PATHS):
        fp = root / Path(*rel.split("/"))
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_bytes(b"stub")
    mert_fp = (
        root
        / "app"
        / "models"
        / "hf_cache"
        / "hub"
        / "models--m-a-p--MERT-v2-FullSong"
        / "snapshots"
        / "0123456789abcdef"
        / "model.safetensors"
    )
    mert_fp.parent.mkdir(parents=True, exist_ok=True)
    mert_fp.write_bytes(b"mert-stub")
    write_build_manifest(root, python_version="3.11.17", skipped_stages=[])


def run_self_test() -> int:
    """Verify leak scanning, manifest validation, seed normalization, and python locator."""
    failures: list[str] = []

    def check(name: str, fn) -> None:
        try:
            detail = fn()
            print(f"[PASS] {name}: {detail}")
        except Exception as exc:
            print(f"[FAIL] {name}: {exc}")
            failures.append(f"{name}: {exc}")

    def test_scan_pth_leak() -> str:
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "app" / "runtime" / "python" / "Lib" / "site-packages"
            sp.mkdir(parents=True)
            (sp / "editable.pth").write_text(r"D:\Code\PianoSheet" + "\n", encoding="utf-8")
            hits = scan_for_dev_paths(sp, (r"D:\Code\PianoSheet",))
            assert hits and any("editable.pth" in h for h in hits), hits
            return f"caught {hits[0]}"

    def test_scan_scripts_exe() -> str:
        with tempfile.TemporaryDirectory() as td:
            scripts = Path(td) / "app" / "runtime" / "python" / "Scripts"
            scripts.mkdir(parents=True)
            (scripts / "pip.exe").write_bytes(b"MZstub" + rb"D:\Code\PianoSheet")
            (scripts / "empty_tool.exe").write_bytes(b"MZstub")
            hits = scan_for_dev_paths(scripts, (r"D:\Code\PianoSheet",))
            assert len(hits) == 2, hits
            return f"caught {len(hits)} Scripts/*.exe remnants"

    def test_scan_clean_and_common_fallback() -> str:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ps_dir = root / "app" / "pianosheet"
            ps_dir.mkdir(parents=True)
            (ps_dir / "common.py").write_text(
                'MUSESCORE_EXE = Path(r"C:\\Program Files\\MuseScore 4\\bin\\MuseScore4.exe")\n',
                encoding="utf-8",
            )
            seed_dir = root / "app" / "seed_data"
            seed_dir.mkdir(parents=True)
            (seed_dir / "report.json").write_text('{"audio_path": null}\n', encoding="utf-8")
            assert scan_for_dev_paths(ps_dir, default_forbidden_tokens(False)) == []
            assert scan_for_dev_paths(seed_dir, default_forbidden_tokens(True)) == []
            return "clean tree passes and common.py fallback allowed"

    def test_scan_seed_forward_slash_leak() -> str:
        with tempfile.TemporaryDirectory() as td:
            seed_dir = Path(td) / "app" / "seed_data"
            seed_dir.mkdir(parents=True)
            (seed_dir / "report.json").write_text(
                '{"audio_path": "d:/code/pianosheet/audio/x.mp3"}\n',
                encoding="utf-8",
            )
            hits = scan_for_dev_paths(seed_dir, (r"D:\Code\PianoSheet",))
            assert len(hits) == 1, hits
            return f"caught forward-slash leak: {hits[0]}"

    def test_scan_seed_json_escaped_leak() -> str:
        with tempfile.TemporaryDirectory() as td:
            seed_dir = Path(td) / "app" / "seed_data"
            seed_dir.mkdir(parents=True)
            (seed_dir / "report.json").write_text(
                json.dumps({"audio_path": r"D:\Code\PianoSheet\audio\x.mp3"}) + "\n",
                encoding="utf-8",
            )
            hits = scan_for_dev_paths(seed_dir, (r"D:\Code\PianoSheet",))
            assert len(hits) == 1, hits
            return f"caught JSON-escaped leak: {hits[0]}"

    def test_validate_manifest_ok_and_missing_model() -> str:
        with tempfile.TemporaryDirectory() as td:
            dist = Path(td) / "PianoStudio"
            _create_stub_valid_dist(dist)
            ok_errs = validate_manifest(dist)
            assert ok_errs == [], ok_errs

            ckpt = dist / "app" / "models" / "track_a" / "BS-Roformer-SW.ckpt"
            ckpt.unlink()
            miss_errs = validate_manifest(dist)
            assert any("BS-Roformer-SW.ckpt" in e for e in miss_errs), miss_errs

            # Also ensure deleting the MERT snapshot is caught
            for p in dist.glob(MERT_SNAPSHOT_GLOB):
                p.unlink()
            mert_errs = validate_manifest(dist)
            assert any("MERT" in e for e in mert_errs), mert_errs
            return "valid passes; missing BS-Roformer-SW.ckpt and MERT caught"

    def test_validate_manifest_omitted_model() -> str:
        with tempfile.TemporaryDirectory() as td:
            dist = Path(td) / "PianoStudio"
            _create_stub_valid_dist(dist)
            mp = dist / "app" / "build_manifest.json"
            data = json.loads(mp.read_text(encoding="utf-8"))
            target = "app/models/torch_cache/hub/checkpoints/beat_this-final0.ckpt"
            data["required_files"] = [r for r in data["required_files"] if r != target]
            data["verified_models"] = [m for m in data["verified_models"] if m["rel_path"] != target]
            mp.write_text(json.dumps(data), encoding="utf-8")
            errs = validate_manifest(dist)
            assert any("beat_this-final0.ckpt" in e for e in errs), errs
            return "manifest omitting required model caught"

    def test_normalize_seed_report() -> str:
        with tempfile.TemporaryDirectory() as td:
            rp = Path(td) / "report.json"
            rp.write_text(
                json.dumps(
                    {
                        "song_id": SAMPLE_SONG_ID,
                        "audio_path": r"D:\Code\PianoSheet\audio\kevin_macleod-heartbreaking.mp3",
                        "separation": {
                            "mode": "none",
                            "piano_path": r"D:\Code\PianoSheet\audio\kevin_macleod-heartbreaking.mp3",
                        },
                    }
                ),
                encoding="utf-8",
            )
            normalize_seed_report(rp)
            out = json.loads(rp.read_text(encoding="utf-8"))
            assert out["audio_path"] is None
            assert out["separation"]["piano_path"] is None
            assert out["separation"]["mode"] == "none"
            return "cleared audio_path and separation.piano_path"

    def test_locate_standalone_python() -> str:
        py_dir, py_ver = locate_standalone_python()
        assert not py_dir.resolve().is_relative_to(REPO_ROOT.resolve()), py_dir
        assert not (py_dir / "pyvenv.cfg").exists(), py_dir
        assert (py_dir / "python.exe").is_file(), py_dir
        assert (py_dir / "pythonw.exe").is_file(), py_dir
        return f"{py_dir} (v{py_ver})"

    check("scan_pth_leak", test_scan_pth_leak)
    check("scan_scripts_exe", test_scan_scripts_exe)
    check("scan_clean_and_common_fallback", test_scan_clean_and_common_fallback)
    check("scan_seed_forward_slash_leak", test_scan_seed_forward_slash_leak)
    check("scan_seed_json_escaped_leak", test_scan_seed_json_escaped_leak)
    check("validate_manifest_ok_and_missing_model", test_validate_manifest_ok_and_missing_model)
    check("validate_manifest_omitted_model", test_validate_manifest_omitted_model)
    check("normalize_seed_report", test_normalize_seed_report)
    check("locate_standalone_python", test_locate_standalone_python)

    print(f"\nbuild_portable self-test: {9 - len(failures)}/9 passed")
    return 1 if failures else 0


def run_dry_run(args: argparse.Namespace) -> int:
    """Print resolved source paths and confirm all local prerequisites exist."""
    info = resolve_sources(
        skip_python=args.skip_python,
        skip_models=args.skip_models,
        skip_seed=args.skip_seed,
    )
    print(f"Dry-run for PianoStudio v{APP_VERSION}")
    print(f"Target out-dir: {args.out_dir.resolve()}")
    if args.zip:
        print(f"Target zip: {(args.out_dir.resolve().parent / f'{args.out_dir.name}-Windows.zip')}")
    print("\nResolved sources:")
    for label, path_desc, ok, note in info["checks"]:
        status = "OK" if ok else "MISSING"
        suffix = f"  [{note}]" if note else ""
        print(f"  [{status}] {label}: {path_desc}{suffix}")

    missing = info["missing"]
    if missing:
        print(f"\nDry-run FAILED ({len(missing)} missing prerequisite(s)):", file=sys.stderr)
        for item in missing:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print("\nDry-run OK: all required local sources verified.")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build portable offline PianoStudio folder")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--zip", action="store_true", help="Also produce ZIP64 archive")
    parser.add_argument("--dry-run", action="store_true", help="Verify sources without building")
    parser.add_argument("--skip-python", action="store_true", help="Skip staging Python + pip install")
    parser.add_argument("--skip-models", action="store_true", help="Skip copying/downloading models")
    parser.add_argument("--skip-seed", action="store_true", help="Skip generating sample seed song")
    parser.add_argument("--self-test", action="store_true", help="Run builder self-tests")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.self_test:
        return run_self_test()
    if args.dry_run:
        return run_dry_run(args)

    info = resolve_sources(
        skip_python=args.skip_python,
        skip_models=args.skip_models,
        skip_seed=args.skip_seed,
    )
    if info["missing"]:
        print("Build aborted; missing prerequisite(s):", file=sys.stderr)
        for item in info["missing"]:
            print(f"  - {item}", file=sys.stderr)
        return 1

    dist_root = args.out_dir.resolve()
    dist_root.mkdir(parents=True, exist_ok=True)
    skipped_stages: list[str] = []

    if args.skip_python:
        skipped_stages.append("python")
        print("[Stage 1-2] Skipped (--skip-python)", flush=True)
    else:
        stage_python_and_packages(
            dist_root,
            info["python_src_dir"],  # type: ignore[arg-type]
            str(info["uv_exe"]),
        )

    stage_app_and_runtimes(dist_root, Path(str(info["ffmpeg_exe"])))

    if args.skip_models:
        skipped_stages.append("models")
        print("[Stage 4] Skipped (--skip-models)", flush=True)
    else:
        stage_models(dist_root)

    if args.skip_seed:
        skipped_stages.append("seed")
        print("[Stage 5] Skipped (--skip-seed)", flush=True)
    else:
        stage_seed_song(dist_root)

    stage_launcher_and_redist(dist_root)
    manifest_path = write_build_manifest(
        dist_root,
        python_version=str(info["python_version"]),
        skipped_stages=skipped_stages,
    )
    print(f"[Stage 7] Wrote {manifest_path}", flush=True)
    stage_verify(dist_root, skipped_stages=skipped_stages)

    if args.zip:
        zip_path = dist_root.parent / f"{dist_root.name}-Windows.zip"
        create_zip_archive(dist_root, zip_path)

    print(f"\nPortable build complete: {dist_root}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
