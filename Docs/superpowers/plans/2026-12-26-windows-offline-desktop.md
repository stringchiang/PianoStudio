# PianoStudio Windows 離線可攜桌面版 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 將 PianoStudio 打包為單一離線可攜 Windows 10/11 64-bit 資料夾（`dist\PianoStudio\`，可選 ZIP64 壓縮），內建 4 合 1 可搬遷 Python 3.11 + PyTorch CUDA/CPU、完整雙分離模型與全套離線 AI 權重、可攜式 MuseScore 4、ffmpeg、1 首免版權範例曲、離線使用說明書，以及 `pywebview` + C# 無黑窗原生視窗外殼。

**Architecture:** 在 `pianosheet/common.py` 新增統一的環境變數路徑解析、無 CUDA context 殘留的 `detect_torch_device()` / `probe_hardware_subprocess()` 與 UTF-8 安全 `subprocess_text_kwargs()`；所有既有管線 adapter 在打包模式下皆改走同一個可攜式 `app\runtime\python\python.exe`（保留 subprocess 隔離以確保每首歌結束後完整釋放 VRAM/RAM），在開發模式下未設定環境變數時 100% 回退至既有 `.venv-*`。外殼由 Windows 內建 `csc.exe` 編譯的 `PianoStudio.exe`（檢查單實例 Mutex、未解壓與 WebView2、Splash）啟動 `pianosheet/desktop.py`（持有單實例 Mutex 與 Windows Job Object `KILL_ON_JOB_CLOSE`、Werkzeug `127.0.0.1:0` + `pywebview` Edge WebView2）。

**Tech Stack:** Python 3.11.17 standalone、PyTorch 2.11.0+cu128、Werkzeug、pywebview 6.2.1 (Edge WebView2)、MuseScore 4 portable、ffmpeg、C# (.NET Framework 4.x `csc.exe`)、`uv`。

**Spec:** [Docs/superpowers/specs/2026-12-26-windows-offline-desktop-design.md](../../specs/2026-12-26-windows-offline-desktop-design.md)

## Global Constraints

- 可搬遷 standalone CPython `3.11.17`（**禁止**使用 `uv venv`，避免 `pyvenv.cfg` 殘留開發機絕對路徑）。
- 核心套件版本釘死：`torch==2.11.0+cu128`、`torchaudio==2.11.0+cu128`、`torchvision==0.26.0+cu128`、`numpy==2.4.6`、`transformers==4.45.2`、`huggingface-hub==0.36.0`、`audio-separator==0.49.2`、`onnxruntime==1.32.0`、`transkun==2.0.1`、`beat-this==1.1.0`、`music21==10.5.2`、`librosa==0.11.0`、`soundfile==0.14.0`、`pywebview==6.2.1`、`pythonnet==3.2.1`、`setuptools==78.1.0`。
- 100% 開發環境向後相容：環境變數未設定時，既有 5 個開發 venv（`.venv`、`.venv-track-a`、`.venv-sheetsage2`、`.venv-lyrics`、`.venv-guide`）、`start_ui.bat` 與全部 `selftest*.py` 行為不變。
- Windows 所有背景子程序統一加上 `CREATE_NO_WINDOW` 與 `encoding="utf-8", errors="replace"`，杜絕 CMD 黑窗閃爍與繁中 Windows cp950 `UnicodeDecodeError`。
- 長駐 UI / `desktop.py` 程序**不得** `import torch` 或建立 CUDA context（避免常駐佔用 300–500 MB VRAM 與拖慢啟動）；硬體偵測由啟動時的短命子程序執行並寫入 `PIANOSHEET_RESOLVED_DEVICE` / `PIANOSHEET_GPU_NAME`。
- 從 `app\runtime\musescore\bin\` 複製 8 支 MSVC 14.x Runtime DLL（`vcruntime140.dll`、`vcruntime140_1.dll`、`msvcp140.dll`、`msvcp140_1.dll`、`msvcp140_2.dll`、`msvcp140_atomic_wait.dll`、`msvcp140_codecvt_ids.dll`、`concrt140.dll`）至 `app\runtime\python\`，確保未裝 VC++ Redistributable 的乾淨電腦也能載入 `torch` 與 `onnxruntime`。
- 啟動器使用 Windows 內建 `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /target:winexe` 編譯（不裝 Rust、MSVC 或 PyInstaller）。
- 完整離線模型全數內嵌：`m-a-p/MERT-v2-FullSong`、`SheetSage2`、`BS-Roformer-SW.ckpt`、`model_bs_roformer_ep_317_sdr_12.9755.ckpt`、`Transkun V2`、`MMS_FA` (`model.pt`)、`beat_this-final0.ckpt`、可攜式 `MuseScore 4`、`ffmpeg.exe`、`Docs/guide/` 及 CC BY 4.0 範例曲 `kevin_macleod-heartbreaking`（含原始 mp3 供簡化變體使用）。
- 單一可攜資料夾 `dist\PianoStudio\`（可選 `--zip` ZIP64），無 `.exe` 安裝精靈、無登錄檔、無解除安裝程式。
- 所有面向使用者的 UI、啟動器、錯誤視窗與說明文字皆使用**繁體中文（zh-TW）**。
- `dist/` 與 `tools/windows_pkg/build/` 必須加入 `.gitignore`。

## Review Focus

1. **解壓路徑含中文或空白**（例如 `C:\Users\媽媽\桌面\鋼琴譜 PianoStudio\`）及 cp950 主控台解碼 → 子程序參數引用、UTF-8 路徑處理與 `encoding="utf-8", errors="replace"` 不得亂碼、拆字或拋出 `UnicodeDecodeError`（對應測試：Task 1、Task 2、Task 4、Task 5、Task 7）。
2. **有 NVIDIA 顯卡但驅動過舊（<570，不相容 CUDA 12.8）**導致 `cuda.is_available()` 為 True 卻在實際運算時失敗 → `detect_torch_device()` 須透過零張量煙霧運算捕捉例外並平滑降級 `"cpu"`，且 `ss2_adapter.py` 與 `lyrics_worker.py` 都必須經過煙霧保護（對應測試：Task 1、Task 2）。
3. **親人直接從 ZIP 預覽窗雙擊 `PianoStudio.exe`（未解壓）或將資料夾移入唯讀目錄（如 `C:\Program Files\`）** → 啟動器缺少 `app\runtime\python\pythonw.exe` 時跳出友善繁中提示（含 `--check-only` CLI 實測）；唯讀目錄時 `desktop.py` 自動將 `Data\` / `WebView2\` / `logs\` / `cache\hf_modules` 回退至 `%LOCALAPPDATA%\PianoStudio\`（對應測試：Task 4、Task 5、Task 7）。
4. **背景轉譜（`python.exe`）或獨立 `/guide` 視窗仍開啟時關閉主視窗** → `desktop.py` 持有 Windows Job Object（`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`）並執行 Werkzeug `server.shutdown()`，確保關閉主視窗後零殘留 `pythonw.exe` **與** `python.exe`（對應測試：Task 4、Task 7）。
5. **離線獨奏鋼琴 Track A（`sep_mode="none"` 且無 `ss2_dir`）與範例曲簡化變體** → `_run_beat_this_fallback` 走 `detect_torch_device("auto")` 讀取內嵌 `beat_this-final0.ckpt`；範例曲原始 mp3 同步 seed 至 `Data\ui-uploads\` 且 `report.json` 路徑已正規化（對應測試：Task 2、Task 4、Task 6、Task 7）。

---

## File Structure

- **Modify:** `pianosheet/common.py` — 動態環境變數路徑解析（含 `get_ss2_snapshot_dir`、`get_ffmpeg_exe`）、`detect_torch_device()`、`probe_hardware_subprocess()`、`get_hardware_info()`、`subprocess_windowless_kwargs()`、`subprocess_text_kwargs()`、`APP_VERSION`。
- **Modify:** `pianosheet/audio_render.py`、`pianosheet/piano_sep.py`、`pianosheet/transkun_adapter.py`、`pianosheet/piano_quantize.py`、`pianosheet/track_a.py`、`pianosheet/ss2_adapter.py`、`pianosheet/lyrics_align.py`、`pianosheet/lyrics_worker.py`、`pianosheet/youtube_dl.py` — 改接動態路徑（含 `get_ffmpeg_exe` / `get_ss2_snapshot_dir`）、`device="auto"`、`subprocess_text_kwargs()`、離線 `--local-files-only` 與斷網友善提示。
- **Modify:** `pianosheet/ui.py`、`pianosheet/ui_static/index.html`、`pianosheet/ui_static/app.js`、`pianosheet/ui_static/style.css` — `_default_pipeline_runner` 改用 `device="auto"`、`create_app` 改讀動態資料與說明書目錄、新增非阻塞 `GET /api/health`（不 import `torch`）與頂部列硬體模式徽章 `#hw-badge`。
- **Create:** `pianosheet/desktop.py` — 原生桌面外殼入口（持有單實例 Mutex + Windows Job Object + `pywebview` + Werkzeug `127.0.0.1:0` + 離線環境與可寫 `HF_MODULES_CACHE` + 背景硬體偵測 + 可寫性回退 + 範例曲與原始 mp3 seeding + readiness event + 獨立說明視窗）。
- **Create:** `pianosheet/selftest_desktop.py` — 覆蓋 Task 1–4 全部核心邏輯的自測套件（可於開發 `.venv` 離線秒跑）。
- **Modify:** `pianosheet/selftest_ui.py` — 新增 `GET /api/health`（確認不 import `torch`）與 `#hw-badge` 驗證。
- **Create:** `tools/windows_pkg/launcher/make_icon.py` — 產生多尺寸鋼琴鍵盤圖示 `PianoStudio.ico`。
- **Create:** `tools/windows_pkg/launcher/PianoStudioLauncher.cs` — C# 無黑窗啟動器（單實例檢查與短命啟動鎖、未解壓檢查與 `--check-only`、WebView2 檢查、Splash 表單、60s 逾時非破壞性退出、ready event）。
- **Create:** `tools/windows_pkg/README-template.txt` — 根目錄 `使用前請先看我.txt` 範本。
- **Create:** `tools/windows_pkg/requirements-unified.txt` — 釘死 4 合 1 統一執行環境套件清單（含 `numpy==2.4.6`）。
- **Create:** `tools/windows_pkg/build_portable.py` — 可攜資料夾端到端組裝與可選 ZIP64 壓縮腳本（含 VC++ DLL 複製、刪除 `Scripts\*.exe`、路徑洩漏掃描、範例曲 `report.json` 正規化與 manifest 驗證）。
- **Create:** `tools/windows_pkg/verify_package.py` — 淨空隔離環境端到端驗收腳本（5 個 Gates）。
- **Modify:** `.gitignore` — 忽略 `dist/` 與 `tools/windows_pkg/build/`。

---

### Task 1: Dynamic Path Resolution, Safe GPU/CPU Auto-Detection & UTF-8 Windowless Subprocess Utilities

**Files:**
- Modify: `pianosheet/common.py`
- Create: `pianosheet/selftest_desktop.py`

**Interfaces:**
- Consumes: existing constants `REPO_ROOT`, `MUSESCORE_EXE`, `SS2_VENV_PYTHON`, `SS2_SNAPSHOT_DIR`, `TRACK_A_VENV_PYTHON`, `TRACK_A_MODELS_DIR`, `LYRICS_VENV_PYTHON` (kept intact for backward compatibility).
- Produces:
  - `APP_VERSION: str` (`"2.0.0"`)
  - `get_app_dir() -> Path` (env `PIANOSHEET_APP_DIR` else `REPO_ROOT`)
  - `get_data_dir() -> Path` (env `PIANOSHEET_DATA_DIR` else `REPO_ROOT / "results"`)
  - `get_guide_dir() -> Path` (env `PIANOSHEET_GUIDE_DIR` else `REPO_ROOT / "Docs" / "guide"`)
  - `get_python_exe(role: str) -> Path` (env `PIANOSHEET_PYTHON_EXE` else role map: `"track_a"` → `TRACK_A_VENV_PYTHON`, `"sheetsage2"` → `SS2_VENV_PYTHON`, `"lyrics"` → `LYRICS_VENV_PYTHON`; invalid role raises `ValueError`)
  - `get_musescore_exe() -> Path` (env `PIANOSHEET_MUSESCORE_EXE` else `MUSESCORE_EXE`)
  - `get_ss2_snapshot_dir() -> Path` (env `PIANOSHEET_SS2_DIR` else `SS2_SNAPSHOT_DIR`)
  - `get_track_a_models_dir() -> Path` (env `PIANOSHEET_TRACK_A_MODELS_DIR` else `TRACK_A_MODELS_DIR`)
  - `get_ffmpeg_exe() -> str` (env `PIANOSHEET_FFMPEG_EXE`, else `<get_app_dir()>\runtime\ffmpeg\ffmpeg.exe` if exists, else `"ffmpeg"`)
  - `detect_torch_device(requested: str = "auto", torch_mod=None) -> str`
  - `probe_hardware_subprocess(python_exe: Path | None = None, timeout_s: int = 20) -> dict[str, object]` (`{"device": "cuda"|"cpu", "gpu_name": str|None, "offline_mode": bool}`)
  - `get_hardware_info(torch_mod=None) -> dict[str, object]` (reads cached `PIANOSHEET_RESOLVED_DEVICE` / `PIANOSHEET_GPU_NAME` without importing `torch` when set)
  - `subprocess_windowless_kwargs() -> dict[str, int]`
  - `subprocess_text_kwargs() -> dict[str, object]` (`{"encoding": "utf-8", "errors": "replace", **subprocess_windowless_kwargs()}`)

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_desktop.py`**

Include tests covering:
- `test_dev_defaults_when_env_unset`: clears `PIANOSHEET_*` env vars, asserts all getters return existing dev defaults (`get_ss2_snapshot_dir() == SS2_SNAPSHOT_DIR`, `get_ffmpeg_exe() == "ffmpeg"`).
- `test_env_overrides_and_invalid_role`: sets all `PIANOSHEET_*` env vars to temp paths (including CJK/space chars), asserts getters return those values; asserts `get_python_exe("unknown")` raises `ValueError`.
- `test_detect_torch_device_cache_and_smoke_fallback`:
  - When `PIANOSHEET_RESOLVED_DEVICE="cpu"` and `torch_mod is None`, returns `"cpu"` without importing `torch`.
  - With fake `torch_mod`: `requested="cpu"` returns `"cpu"`; `cuda.is_available() == False` returns `"cpu"`; `cuda.is_available() == True` with working `zeros(1, device="cuda")` returns `"cuda"`; `zeros(1, device="cuda")` raising `RuntimeError("CUDA kernel image invalid")` falls back to `"cpu"`.
- `test_probe_hardware_subprocess_and_get_hardware_info`: mocks `subprocess.run` returning JSON `{"device": "cuda", "gpu_name": "Test GPU"}`, verifies `probe_hardware_subprocess` uses `subprocess_text_kwargs()` and parses result; verifies `get_hardware_info()` reads `PIANOSHEET_RESOLVED_DEVICE` / `PIANOSHEET_GPU_NAME` and `offline_mode == (HF_HUB_OFFLINE == "1")` without importing `torch`.
- `test_subprocess_kwargs`: on Windows asserts `subprocess_windowless_kwargs()["creationflags"] == subprocess.CREATE_NO_WINDOW` and `subprocess_text_kwargs()` contains `encoding="utf-8"`, `errors="replace"`.
- Expose `run_self_test() -> int` and `if __name__ == "__main__":` CLI runner matching `selftest_*.py` convention.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_desktop`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Implement constants and helpers in `pianosheet/common.py`**

Implement `APP_VERSION` and all getters/helpers listed in Interfaces. In `detect_torch_device`:
1. If `requested == "cpu"`, return `"cpu"`.
2. If `requested == "auto"` and `torch_mod is None`, check `os.environ.get("PIANOSHEET_RESOLVED_DEVICE", "").strip().lower()` — if `"cuda"` or `"cpu"`, return it immediately (never imports `torch`).
3. Otherwise lazily import `torch` (when `torch_mod is None`), check `torch_mod.cuda.is_available()`, run `torch_mod.zeros(1, device="cuda")` inside `try/except Exception` (warning to `sys.stderr` on failure), and return `"cuda"` or `"cpu"`.
Keep all existing constants untouched for backward compatibility.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_desktop`
Expected: PASS (exit 0).

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/common.py pianosheet/selftest_desktop.py
git commit -m "feat(common): add portable path resolution, subprocess-safe GPU/CPU auto-detect, and UTF-8 windowless helpers"
```

---

### Task 2: Pipeline Adapters Dynamic Paths, Auto Device Fallback, Windowless UTF-8 Subprocess & Offline YouTube Notice

**Files:**
- Modify: `pianosheet/audio_render.py`
- Modify: `pianosheet/piano_sep.py`
- Modify: `pianosheet/transkun_adapter.py`
- Modify: `pianosheet/piano_quantize.py`
- Modify: `pianosheet/track_a.py`
- Modify: `pianosheet/ss2_adapter.py`
- Modify: `pianosheet/lyrics_align.py`
- Modify: `pianosheet/lyrics_worker.py`
- Modify: `pianosheet/youtube_dl.py`
- Modify: `pianosheet/selftest_desktop.py`

**Interfaces:**
- Consumes: `get_app_dir`, `get_python_exe`, `get_musescore_exe`, `get_ss2_snapshot_dir`, `get_track_a_models_dir`, `get_ffmpeg_exe`, `detect_torch_device`, `subprocess_text_kwargs` from `pianosheet/common.py`.
- Produces:
  - `track_a.main`: `--device` choices `["auto", "cuda", "cpu"]`, default `"auto"`.
  - `transkun_adapter.run_transkun`: accepts `device: str = "auto"` and resolves via `detect_torch_device(device)`.
  - `ss2_adapter.run_sheetsage2`: uses `get_ss2_snapshot_dir()`, explicitly passes `--device <detected>` (reading `PIANOSHEET_RESOLVED_DEVICE` if cached, never creating a CUDA context in the UI process), and adds `--local-files-only` when `os.environ.get("HF_HUB_OFFLINE") == "1"`.
  - `piano_sep.py`, `lyrics_worker.py`, `youtube_dl.py`: invoke `get_ffmpeg_exe()` explicitly (no bare `"ffmpeg"` PATH dependency).
  - `youtube_dl.download_youtube_audio`: translates network/DNS/connection errors into a clear zh-TW message reminding users that local audio conversion works offline.

- [ ] **Step 1: Add failing adapter tests in `pianosheet/selftest_desktop.py`**

Add tests using `unittest.mock.patch` on `subprocess.run` and temp directories with **CJK + spaces** (e.g. `鋼琴譜 test dir`):
- `test_ss2_adapter_explicit_device_and_offline_flag`: sets `HF_HUB_OFFLINE=1` and `PIANOSHEET_SS2_DIR` / `PIANOSHEET_PYTHON_EXE`, mocks `detect_torch_device -> "cpu"` and `subprocess.run`, asserts command contains `"--device"`, `"cpu"`, `"--local-files-only"`, `encoding == "utf-8"`, `errors == "replace"`, and `creationflags == subprocess.CREATE_NO_WINDOW`.
- `test_transkun_adapter_uses_dynamic_python_and_auto_device`: asserts `subprocess.run` uses `get_python_exe("track_a")`, resolved `--device`, and `subprocess_text_kwargs()`.
- `test_piano_quantize_beat_this_uses_detect_device`: mocks `File2Beats` and `detect_torch_device -> "cpu"`, asserts `File2Beats` receives `device="cpu"`.
- `test_audio_render_uses_dynamic_musescore_and_windowless`: sets `PIANOSHEET_MUSESCORE_EXE` to a fake path with spaces & CJK, asserts `render_pdf` invokes that exact path with `subprocess_text_kwargs()`.
- `test_piano_sep_uses_dynamic_models_dir_ffmpeg_and_windowless`: asserts `_run_audio_separator` passes `get_track_a_models_dir()` and `subprocess_text_kwargs()`, and `_encode_wav_array_to_mp3` uses `get_ffmpeg_exe()` and `subprocess_text_kwargs()`.
- `test_lyrics_align_uses_dynamic_python_and_app_dir_cwd`: asserts `_run_worker_subprocess` uses `get_python_exe("lyrics")`, `cwd=str(get_app_dir())`, and `subprocess_text_kwargs()`.
- `test_lyrics_worker_select_device_and_ffmpeg_exe`: asserts `_select_device("auto", bad_cuda_torch)` returns `"cpu"` and `_decode_audio_ffmpeg` invokes `get_ffmpeg_exe()` with `subprocess_text_kwargs()`.
- `test_youtube_dl_offline_error_message`: mocks `YoutubeDL.extract_info` raising `OSError("getaddrinfo failed")`, asserts raised `PianoSheetError` message contains `"需連接網路"` and `"離線"`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_desktop`
Expected: FAIL on the new adapter tests.

- [ ] **Step 3: Update all 9 pipeline modules**

- `audio_render.py`: replace `MUSESCORE_EXE` with `get_musescore_exe()`, replace `text=True` with `text=True, **subprocess_text_kwargs()` on all `subprocess.run` calls.
- `piano_sep.py`: replace `TRACK_A_VENV_PYTHON` / `TRACK_A_MODELS_DIR` with `get_python_exe("track_a")` / `get_track_a_models_dir()`, replace `"ffmpeg"` with `get_ffmpeg_exe()`, pass `**subprocess_text_kwargs()`.
- `transkun_adapter.py`: replace `TRACK_A_VENV_PYTHON` with `get_python_exe("track_a")`, resolve `device = detect_torch_device(device)` (default `"auto"`), pass `**subprocess_text_kwargs()`.
- `piano_quantize.py`: in `_run_beat_this_fallback`, use `device=detect_torch_device("auto")` instead of `"cuda"`.
- `track_a.py`: change `--device` choices to `["auto", "cuda", "cpu"]` with `default="auto"`.
- `ss2_adapter.py`: replace `SS2_VENV_PYTHON` / `SS2_SNAPSHOT_DIR` with `get_python_exe("sheetsage2")` / `get_ss2_snapshot_dir()`, append `["--device", detect_torch_device("auto")]`, append `"--local-files-only"` when `os.environ.get("HF_HUB_OFFLINE") == "1"`, pass `**subprocess_text_kwargs()`.
- `lyrics_align.py`: replace `LYRICS_VENV_PYTHON` with `get_python_exe("lyrics")` and `REPO_ROOT` cwd with `get_app_dir()`, pass `**subprocess_text_kwargs()`.
- `lyrics_worker.py`: delegate `_select_device` to `detect_torch_device(requested, torch_mod=torch_mod)`, replace `"ffmpeg"` with `get_ffmpeg_exe()`, pass `**subprocess_text_kwargs()`.
- `youtube_dl.py`: when `get_ffmpeg_exe() != "ffmpeg"`, pass `"ffmpeg_location": str(Path(get_ffmpeg_exe()).parent)` in `dl_opts`; in both `except Exception` blocks, detect connection/DNS keywords (`getaddrinfo`, `ConnectionError`, `NameResolutionError`, `timed out`, `Network is unreachable`, `Failed to establish`) and raise `PianoSheetError("下載 YouTube 需連接網路，請確認網路連線後再試（本機 MP3/WAV 音檔轉譜可完全離線使用）。")`.

- [ ] **Step 4: Run all desktop + existing pipeline self-tests**

Run:
```powershell
.\.venv\Scripts\python.exe -m pianosheet.selftest_desktop
.\.venv\Scripts\python.exe -m pianosheet.track_b --self-test
.\.venv\Scripts\python.exe -m pianosheet.track_a --self-test
.\.venv\Scripts\python.exe -m pianosheet.selftest_simplify
.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics
```
Expected: All 5 suites PASS (exit 0).

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/audio_render.py pianosheet/piano_sep.py pianosheet/transkun_adapter.py pianosheet/piano_quantize.py pianosheet/track_a.py pianosheet/ss2_adapter.py pianosheet/lyrics_align.py pianosheet/lyrics_worker.py pianosheet/youtube_dl.py pianosheet/selftest_desktop.py
git commit -m "feat(pipeline): wire dynamic portable paths, ffmpeg helper, safe GPU/CPU auto-detect, and UTF-8 windowless subprocesses"
```

---

### Task 3: UI Health Endpoint (Non-Blocking), Dynamic Data/Guide Roots & Hardware Mode Badge

**Files:**
- Modify: `pianosheet/ui.py`
- Modify: `pianosheet/ui_static/index.html`
- Modify: `pianosheet/ui_static/app.js`
- Modify: `pianosheet/ui_static/style.css`
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes: `APP_VERSION`, `get_data_dir()`, `get_guide_dir()`, `get_hardware_info()` from `pianosheet/common.py`.
- Produces:
  - `GET /api/health` → `200 OK` JSON `{"ok": true, "version": str, "device": "cuda"|"cpu"|"probing", "gpu_name": str|None, "offline_mode": bool}` (never imports `torch` or blocks).
  - Topbar badge element `<span id="hw-badge" ...>` displaying `"GPU 加速"` (with `title` showing `gpu_name`), `"CPU 模式"`, or hidden while `"probing"`.

- [ ] **Step 1: Write failing UI self-test in `pianosheet/selftest_ui.py`**

Add test asserting:
- `GET /api/health` returns `200`, `data["ok"] is True`, `data["version"] == APP_VERSION`, `data["device"] in {"cuda", "cpu", "probing"}`, `"offline_mode"` bool, and **`"torch"` is not imported into `sys.modules` solely by calling `create_app()` + `GET /api/health`**.
- `create_app()` with no explicit `results_root`/`guide_root` respects `PIANOSHEET_DATA_DIR` and `PIANOSHEET_GUIDE_DIR`.
- `index.html` contains `id="hw-badge"` and `app.js` fetches `/api/health`.
- `_default_pipeline_runner` no longer passes hardcoded `device="cuda"` (passes `device="auto"`).

- [ ] **Step 2: Run UI self-test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: FAIL on `/api/health` 404.

- [ ] **Step 3: Update `ui.py` and `ui_static/`**

- `pianosheet/ui.py`:
  - Change line 686 `device="cuda"` → `device="auto"`.
  - In `create_app`, default `r_root = (results_root or get_data_dir()).resolve()` and `g_root = (guide_root or get_guide_dir()).resolve()`.
  - Add route `if method == "GET" and path == "/api/health":` returning non-blocking `_json_response({"ok": True, "version": APP_VERSION, **get_hardware_info()})` (when `PIANOSHEET_RESOLVED_DEVICE` is unset, return `"device": "probing"` immediately without importing `torch`).
- `pianosheet/ui_static/index.html`: add subtle `<span id="hw-badge" class="badge badge-idle hidden"></span>` inside `.topbar-actions`.
- `pianosheet/ui_static/app.js`: on startup fetch `/api/health` (if `"probing"`, retry once after 3s), set badge text to `"GPU 加速"` (with `title` set to `gpu_name`) or `"CPU 模式"` (with tooltip explaining CPU mode works offline), and unhide it. Also if clicking `#open-guide-btn` when `window.pywebview?.api?.open_guide` exists, invoke it instead of navigating away.
- `pianosheet/ui_static/style.css`: keep minimal badge styling matching existing `.badge`.

- [ ] **Step 4: Run UI self-test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
Expected: PASS (exit 0).

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/ui.py pianosheet/ui_static/index.html pianosheet/ui_static/app.js pianosheet/ui_static/style.css pianosheet/selftest_ui.py
git commit -m "feat(ui): add non-blocking /api/health endpoint, dynamic portable roots, and hardware mode badge"
```

---

### Task 4: Native Desktop Shell (`pianosheet/desktop.py`)

**Files:**
- Create: `pianosheet/desktop.py`
- Modify: `pianosheet/selftest_desktop.py`

**Interfaces:**
- Consumes: `APP_VERSION`, `probe_hardware_subprocess` (`pianosheet/common.py`), `create_app` (`pianosheet/ui.py`).
- Produces:
  - `@dataclass(frozen=True) class RuntimeRoots`: `portable_root`, `app_dir`, `data_dir`, `webview_dir`, `logs_dir`, `cache_dir`, `fallback_to_localappdata: bool`
  - `resolve_runtime_roots(portable_root: Path) -> RuntimeRoots`
  - `configure_offline_env(roots: RuntimeRoots) -> dict[str, str]`
  - `seed_sample_songs(seed_dir: Path, data_dir: Path) -> bool`
  - `acquire_single_instance_mutex(name: str = "Local\\PianoStudio_SingleInstance") -> tuple[int | None, bool]`
  - `create_kill_on_close_job() -> int | None`
  - `signal_ready_event(event_name: str | None) -> None`
  - `class DesktopApi`: `open_guide(self) -> None`
  - `main(argv: list[str] | None = None) -> int` (`--portable-root`, `--ready-event`, `--headless-smoke`)

- [ ] **Step 1: Add failing desktop shell tests in `pianosheet/selftest_desktop.py`**

- `test_resolve_runtime_roots_writable_and_unicode`: passes a temp path containing CJK + spaces; asserts `data_dir == portable_root / "Data"`, `cache_dir == portable_root / "cache"`, `fallback_to_localappdata is False`.
- `test_resolve_runtime_roots_readonly_fallback`: simulates write failure on `portable_root` (mocking writability probe); asserts `data_dir == Path(os.environ["LOCALAPPDATA"]) / "PianoStudio" / "Data"`, `cache_dir == Path(os.environ["LOCALAPPDATA"]) / "PianoStudio" / "cache"`, and `fallback_to_localappdata is True`.
- `test_configure_offline_env`: asserts all required env vars are set (`PIANOSHEET_APP_DIR`, `PIANOSHEET_DATA_DIR`, `PIANOSHEET_PYTHON_EXE`, `PIANOSHEET_MUSESCORE_EXE`, `PIANOSHEET_SS2_DIR`, `PIANOSHEET_TRACK_A_MODELS_DIR`, `PIANOSHEET_GUIDE_DIR`, `PIANOSHEET_FFMPEG_EXE`, `HF_HOME`, `HF_MODULES_CACHE` pointing inside writable `roots.cache_dir / "hf_modules"`, `TORCH_HOME`, `HF_HUB_OFFLINE="1"`, `TRANSFORMERS_OFFLINE="1"`, `PYTHONUTF8="1"`, `PYTHONIOENCODING="utf-8"`) and `app\runtime\ffmpeg` is prepended to `PATH`.
- `test_seed_sample_songs_once_and_no_reseed_after_delete`: creates fake `seed_dir/v2-track-a/sample-song/report.json` AND `seed_dir/ui-uploads/sample-song.mp3`; asserts first call returns `True`, copies BOTH into `Data\`, creates `Data\.seeded`; deleting `Data/v2-track-a/sample-song` and calling again returns `False` and does NOT re-copy it. Also asserts existing user song in `Data` is never overwritten.
- `test_single_instance_mutex_and_job_object`: acquires a uniquely named test mutex twice and asserts first returns `acquired=True`, second returns `acquired=False`; verifies `create_kill_on_close_job()` returns a valid non-null handle on Windows (closed cleanly in `finally`).
- `test_desktop_headless_smoke`: runs `desktop.main(["--portable-root", tmp_portable, "--headless-smoke"])`; asserts exit 0, `/api/health` returned `ok: True`, `offline_mode: True`, and server closed cleanly without importing `torch`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_desktop`
Expected: FAIL (`ModuleNotFoundError: No module named 'pianosheet.desktop'`).

- [ ] **Step 3: Implement `pianosheet/desktop.py`**

Key implementation details:
- Hold single-instance Mutex (`Local\PianoStudio_SingleInstance`) via `ctypes.windll.kernel32.CreateMutexW` for the **entire lifetime** of `desktop.py` (skip mutex in `--headless-smoke`).
- Create Windows Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) via `CreateJobObjectW` + `SetInformationJobObject` + `AssignProcessToJobObject(job, GetCurrentProcess())` at startup so closing `desktop.py` atomically kills every child `python.exe` / `MuseScore4.exe` / `ffmpeg.exe` (zero GPU/VRAM orphans).
- Redirect `sys.stdout`/`sys.stderr` to `<logs_dir>\desktop.log` when running under `pythonw.exe` (with 2 MB rotation to `desktop.log.bak`).
- Run `probe_hardware_subprocess(python_exe)` in a short background daemon thread on startup to populate `PIANOSHEET_RESOLVED_DEVICE` and `PIANOSHEET_GPU_NAME` without importing `torch` in `desktop.py`.
- Set `HF_MODULES_CACHE = str(roots.cache_dir / "hf_modules")` (writable even when `app\` is under `C:\Program Files\`) and `PIANOSHEET_FFMPEG_EXE = str(roots.app_dir / "runtime" / "ffmpeg" / "ffmpeg.exe")`.
- Bind Werkzeug `make_server("127.0.0.1", 0, app, threaded=True)` in a daemon thread; read `server.server_port`.
- In GUI mode, configure `webview.settings["ALLOW_DOWNLOADS"] = True`, create main window (`title="PianoStudio"`, `width=1366`, `height=860`, `min_size=(960, 640)`, `js_api=DesktopApi(base_url)`), subscribe to `loaded` event to call `signal_ready_event`, call `webview.start(gui="edgechromium", private_mode=False, storage_path=str(roots.webview_dir))`, and in `finally:` call `server.shutdown()`, `server.server_close()`, and close the Job Object / Mutex handles.
- On uncaught exception, log traceback to `desktop.log` and show a Windows `MessageBoxW` in zh-TW pointing to the log path.

- [ ] **Step 4: Run test to verify it passes**

Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_desktop`
Expected: PASS (exit 0).

- [ ] **Step 5: Commit**

```powershell
git add pianosheet/desktop.py pianosheet/selftest_desktop.py
git commit -m "feat(desktop): add pywebview shell with owned mutex, kill-on-close Job Object, writable HF_MODULES_CACHE, and seeding"
```

---

### Task 5: Native C# Windows Launcher (`PianoStudio.exe`), Icon Generator & User Readme Template

**Files:**
- Create: `tools/windows_pkg/launcher/make_icon.py`
- Create: `tools/windows_pkg/launcher/PianoStudioLauncher.cs`
- Create: `tools/windows_pkg/README-template.txt`

**Interfaces:**
- Consumes: `pianosheet/desktop.py` CLI contract (`--portable-root "<dir>" --ready-event "<name>"`) and owned mutex `Local\PianoStudio_SingleInstance`.
- Produces:
  - `make_icon.py`: generates multi-resolution `.ico` (16/32/48/64/256 px piano key icon) using Pillow.
  - `PianoStudioLauncher.cs`: compiles with `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /target:winexe /win32icon:<ico> /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /out:<exe> PianoStudioLauncher.cs`.
  - `README-template.txt`: zh-TW `使用前請先看我.txt` covering SmartScreen first-run ("其他資訊 → 仍要執行"), creating a desktop shortcut, upgrading by overwriting `app\` + `PianoStudio.exe` while preserving `Data\`, and CC BY 4.0 attribution for Kevin MacLeod (`Heartbreaking`).

- [ ] **Step 1: Create `make_icon.py`, `PianoStudioLauncher.cs`, and `README-template.txt`**

Pin these exact launcher behaviors in `PianoStudioLauncher.cs`:
1. **`--check-only` CLI flag**: runs the unextracted-ZIP check (`app\runtime\python\pythonw.exe` exists) and WebView2 check without showing GUI dialogs; writes status to stdout/stderr and returns exit 1 (missing runtime) or 0 (OK).
2. **Single-instance check (Mutex owned by `desktop.py`)**: call `Mutex.TryOpenExisting("Local\\PianoStudio_SingleInstance", out _)` (or acquire short-lived startup guard `Local\PianoStudio_Starting` while Splash waits to prevent rapid double-click race). If already running, find the `"PianoStudio"` window, call `ShowWindow(SW_RESTORE)` + `SetForegroundWindow`, and exit 0.
3. **Unextracted-ZIP / incomplete-folder guard**: check `File.Exists(pythonwExe)` (`app\runtime\python\pythonw.exe`). If missing, show `MessageBox` in zh-TW: `"找不到程式檔案，請先將壓縮檔完整解壓縮到電腦資料夾後再執行 PianoStudio.exe。"` and exit 1.
4. **Edge WebView2 Runtime registry check** (`HKLM`/`HKCU` Client ID `{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}`). If missing and `app\redist\MicrosoftEdgeWebview2Setup.exe` exists, prompt user to install it (or show download link if missing).
5. Create named `EventWaitHandle` (`Local\PianoStudio_Ready_<pid>`), display borderless dark-slate WinForms Splash (`"🎹 PianoStudio 啟動中，請稍候..."`), spawn `pythonw.exe` with properly quoted `-m pianosheet.desktop --portable-root "<root>" --ready-event "<eventName>"` (`UseShellExecute = false`, `CreateNoWindow = true`, `WorkingDirectory = appDir`).
6. **Wait & 60s timeout behavior**: poll ready event and `proc.HasExited` every 100 ms up to 60 seconds:
   - If ready event fires → close Splash and exit launcher cleanly (`desktop.py` keeps holding `Local\PianoStudio_SingleInstance`).
   - If `proc.HasExited` early → close Splash and show zh-TW error dialog pointing to `logs\desktop.log`.
   - If 60s timeout expires while `proc` is still running (e.g., slow HDD + Defender scanning ~5 GB DLLs on first launch) → close Splash and exit launcher **without killing `pythonw.exe`**.

- [ ] **Step 2: Compile launcher & test `--check-only` guard**

Run in PowerShell:
- Run `.\.venv\Scripts\python.exe tools\windows_pkg\launcher\make_icon.py $env:TEMP\ps_icon_test\PianoStudio.ico` → verify file > 1 KB.
- Compile `PianoStudioLauncher.cs` with `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe` to `$env:TEMP\ps_icon_test\PianoStudio.exe` → verify exit 0.
- Run `$env:TEMP\ps_icon_test\PianoStudio.exe --check-only` in an empty temp folder → verify exit code `1` (unextracted-ZIP guard).
- Create `<temp>\鋼琴譜 Test\app\runtime\python\pythonw.exe` stub, copy `PianoStudio.exe` there, run `--check-only` → verify exit code `0`.
- Clean up `$env:TEMP\ps_icon_test` and temp folder.

- [ ] **Step 3: Commit**

```powershell
git add tools/windows_pkg/launcher/make_icon.py tools/windows_pkg/launcher/PianoStudioLauncher.cs tools/windows_pkg/README-template.txt
git commit -m "feat(pkg): add C# windowless launcher with --check-only, piano icon generator, and zh-TW readme template"
```

---

### Task 6: Portable Folder Builder & Unified Requirements

**Files:**
- Create: `tools/windows_pkg/requirements-unified.txt`
- Create: `tools/windows_pkg/build_portable.py`
- Modify: `.gitignore`

**Interfaces:**
- Consumes: Task 1–5 outputs; local model caches (`Datasets/track-a-models`, `Datasets/sheetsage2/SheetSage2`, `~/.cache/huggingface/hub/models--m-a-p--MERT-v2-FullSong`, `~/.cache/torch/hub/checkpoints/{model.pt,beat_this-final0.ckpt}`); installed `MuseScore 4`; `ffmpeg.exe`; `Docs/guide/`; `audio/kevin_macleod-heartbreaking.mp3`.
- Produces:
  - `dist\PianoStudio\` containing complete portable tree per spec §5.1 plus `app\build_manifest.json` (version, built_at, component sizes, verified models list).
  - Optional `dist\PianoStudio-Windows.zip` (ZIP64) when `--zip` is passed.
  - Reusable helpers in `build_portable.py`: `scan_for_dev_paths(root: Path, forbidden_tokens: tuple[str, ...]) -> list[str]` and `validate_manifest(dist_root: Path) -> list[str]`.
  - CLI flags: `--out-dir` (default `dist/PianoStudio`), `--zip`, `--dry-run`, `--skip-python`, `--skip-models`, `--skip-seed`, `--self-test`.

- [ ] **Step 1: Update `.gitignore` and create `requirements-unified.txt`**

- Add `dist/` and `tools/windows_pkg/build/` to `.gitignore`.
- Pin all Spike-verified packages in `tools/windows_pkg/requirements-unified.txt` (excluding `torch`/`torchaudio`/`torchvision` which are installed from `https://download.pytorch.org/whl/cu128` first): **`numpy==2.4.6`**, `transformers==4.45.2`, `huggingface-hub==0.36.0`, `safetensors`, `audio-separator==0.49.2`, `onnxruntime==1.32.0`, `transkun==2.0.1`, `beat-this==1.1.0`, `music21==10.5.2`, `pretty-midi`, `mido`, `librosa==0.11.0`, `soundfile==0.14.0`, `scipy`, `werkzeug`, `yt-dlp`, `pykakasi`, `pypinyin`, `pywebview==6.2.1`, `pythonnet==3.2.1`, `setuptools==78.1.0`.

- [ ] **Step 2: Write `tools/windows_pkg/build_portable.py` with `--self-test` and `--dry-run`**

Stages in `build_portable.py`:
1. Locate standalone CPython 3.11.17 via `uv python find 3.11 --managed-python --no-project` (or parsing `uv python list --only-installed --managed-python`, ensuring it NEVER picks repo `.venv`) and copy full directory to `dist\PianoStudio\app\runtime\python\`. Assert NO `pyvenv.cfg` exists.
2. Install `torch==2.11.0 torchaudio==2.11.0 torchvision==0.26.0` (`--index-url https://download.pytorch.org/whl/cu128`) and `-r requirements-unified.txt` using `uv pip install --python <stage_python> --break-system-packages`. Delete `app\runtime\python\Scripts\*.exe` (removes hardcoded dev-machine Python paths inside pip console launchers), and prune `__pycache__` / `*.pyc`.
3. Copy `pianosheet\` (excluding `__pycache__`, `selftest*.py`), `Docs\guide\` → `app\guide\`, `C:\Program Files\MuseScore 4` → `app\runtime\musescore\`, `ffmpeg.exe` → `app\runtime\ffmpeg\`. Copy the 8 MSVC 14.x runtime DLLs (`vcruntime140.dll`, `vcruntime140_1.dll`, `msvcp140.dll`, `msvcp140_1.dll`, `msvcp140_2.dll`, `msvcp140_atomic_wait.dll`, `msvcp140_codecvt_ids.dll`, `concrt140.dll`) from `app\runtime\musescore\bin\` into `app\runtime\python\`.
4. Copy offline models:
   - `MERT-v2-FullSong` cache → `app\models\hf_cache\hub\models--m-a-p--MERT-v2-FullSong` (dereference symlinks so portable copy has real files).
   - `SheetSage2` → `app\models\sheetsage2\`.
   - `Datasets\track-a-models\*` → `app\models\track_a\`.
   - Pre-download `model_bs_roformer_ep_317_sdr_12.9755.ckpt` into `app\models\track_a\` (caching in `Datasets/track-a-models` or `tools/windows_pkg/build/`) if not already present.
   - `model.pt` and `beat_this-final0.ckpt` → `app\models\torch_cache\hub\checkpoints\`.
5. Generate royalty-free sample song `kevin_macleod-heartbreaking`:
   - Copy `audio/kevin_macleod-heartbreaking.mp3` → `app\seed_data\ui-uploads\kevin_macleod-heartbreaking.mp3`.
   - Run Track A using staged `python.exe` (`-m pianosheet.track_a --audio app/seed_data/ui-uploads/kevin_macleod-heartbreaking.mp3 --song-id kevin_macleod-heartbreaking --title "Heartbreaking (Kevin MacLeod)" --sep-mode none --out-dir app/seed_data/v2-track-a --device auto`).
   - Normalize `app\seed_data\v2-track-a\kevin_macleod-heartbreaking\report.json` (`audio_path = None`, `separation["piano_path"] = None`) so zero build/dev paths leak into `Data\` when seeded (`simplify` resolves audio from `Data\ui-uploads\kevin_macleod-heartbreaking.mp3`).
6. Generate `PianoStudio.ico` and compile `PianoStudio.exe` into `dist\PianoStudio\`. Copy `README-template.txt` → `dist\PianoStudio\使用前請先看我.txt`. Attempt optional download of `MicrosoftEdgeWebview2Setup.exe` (~2 MB) into `app\redist\` (warn cleanly if offline).
7. Write `app\build_manifest.json`, run `scan_for_dev_paths` against `app\runtime\python\Lib\site-packages` (`.pth`/`.cfg`), `app\runtime\python\Scripts\`, `app\pianosheet`, and `app\seed_data`, and run `validate_manifest`.
8. If `--zip`: create `dist\PianoStudio-Windows.zip` using `zipfile.ZipFile(..., "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True)`.
- `--dry-run`: explicitly verify `Docs/guide/index.html`, `Docs/guide/01-feature-overview.mp4`, `Docs/guide/02-step-by-step-tutorial.mp4`, and `Docs/guide/PianoStudio-User-Guide.pdf` exist (since they are gitignored).
- `--self-test`: tests `scan_for_dev_paths` (catches fake `D:\Code\PianoSheet` inside `.pth` and `Scripts\*.exe` remnant) and `validate_manifest` (catches missing required model file) using temp dirs.

- [ ] **Step 3: Run `--self-test` and `--dry-run`**

Run:
```powershell
.\.venv\Scripts\python.exe tools\windows_pkg\build_portable.py --self-test
.\.venv\Scripts\python.exe tools\windows_pkg\build_portable.py --dry-run
```
Expected: Both exit 0; dry-run prints all resolved source paths and confirms every local source (including gitignored `Docs/guide/` artifacts) exists.

- [ ] **Step 4: Commit**

```powershell
git add .gitignore tools/windows_pkg/requirements-unified.txt tools/windows_pkg/build_portable.py
git commit -m "feat(pkg): add portable folder builder with VC++ DLLs, normalized sample seeding, and leak scanning"
```

---

### Task 7: Clean-Room End-to-End Verification Suite (`verify_package.py`)

**Files:**
- Create: `tools/windows_pkg/verify_package.py`

**Interfaces:**
- Consumes: built `dist\PianoStudio\` folder from Task 6.
- Produces:
  - `python tools/windows_pkg/verify_package.py --pkg-dir dist/PianoStudio [--skip-live-gui]` returning exit 0 iff all 5 clean-room gates PASS (Gate 3 auto-skips cleanly if host has no CUDA GPU).

- [ ] **Step 1: Implement `tools/windows_pkg/verify_package.py`**

Construct a strictly isolated subprocess environment for every gate:
- `USERPROFILE`, `LOCALAPPDATA`, `APPDATA`, `TEMP`, `TMP` redirected to a fresh temp directory.
- `PATH` stripped to `C:\Windows\System32;C:\Windows`.
- `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`.
- Apply `configure_offline_env` paths (`HF_HOME`, `HF_MODULES_CACHE`, `TORCH_HOME`, `PIANOSHEET_FFMPEG_EXE`, etc.) matching production.

Implement 5 verification gates:
1. **Static manifest, VC++ DLLs & dev-path leak check**: calls `validate_manifest` and `scan_for_dev_paths`; verifies no `pyvenv.cfg`, no `Scripts\*.exe`, all **8** model/binary components non-empty (`MERT-v2-FullSong`, `SheetSage2`, `BS-Roformer-SW.ckpt`, `model_bs_roformer_ep_317_sdr_12.9755.ckpt`, `model.pt`, `beat_this-final0.ckpt`, `MuseScore4.exe`, `ffmpeg.exe`), all **8** VC++ 14.x DLLs present in `app\runtime\python\`, `Docs/guide/` artifacts present, and `app\seed_data\ui-uploads\kevin_macleod-heartbreaking.mp3` present.
2. **Headless desktop startup, seeding, simplify, `/guide/` & read-only fallback**: copies/launches under Unicode + spaces root (`<tmp>\鋼琴譜 PianoStudio\`), runs `--headless-smoke`, checks `/api/health` and `/guide/` HTTP `Range` `206`, verifies `Data\.seeded`, `Data\v2-track-a\kevin_macleod-heartbreaking\`, and `Data\ui-uploads\kevin_macleod-heartbreaking.mp3`, runs real **`simplify.generate_variant`** on seeded song (verifies audio resolution + PDF/WAV), deletes sample song and verifies re-run does NOT re-seed. Also creates a read-only dir (via `icacls`) and verifies `resolve_runtime_roots` + `configure_offline_env` fall back to `%LOCALAPPDATA%\PianoStudio` with writable `HF_MODULES_CACHE`.
3. **Offline GPU pipeline smoke** (auto-skip with `SKIP` if host has no CUDA GPU): runs short-clip end-to-end **Track B** (15s), **Track A `sep_mode="piano"`** (10s), **Track A `sep_mode="instrumental"`** (10s, exercising `ep_317`), **Beat This! solo fallback**, **MMS_FA lyrics alignment**, and **MuseScore 4 PDF/WAV**.
4. **Offline CPU pipeline smoke** (`CUDA_VISIBLE_DEVICES=-1`): verifies `detect_torch_device("auto") == "cpu"`, runs short-clip end-to-end **Track B** (15s), **Beat This!**, **Transkun V2**, and **MMS_FA lyrics alignment** on CPU.
5. **Live `PianoStudio.exe` check** (unless `--skip-live-gui`): launches `PianoStudio.exe`, verifies window titled `"PianoStudio"` opens with no console window, launches a second `PianoStudio.exe` and asserts single-instance Mutex keeps exactly 1 `pythonw.exe` under `pkg_dir`, sends `WM_CLOSE`, waits up to 10s, asserts **BOTH zero `pythonw.exe` AND zero `python.exe`** remain under `pkg_dir`.

- [ ] **Step 2: Commit `verify_package.py`**

```powershell
git add tools/windows_pkg/verify_package.py
git commit -m "feat(pkg): add 5-gate clean-room isolated verification suite for portable Windows package"
```

- [ ] **Step 3: Execute full build and clean-room verification**

Run:
```powershell
.\.venv\Scripts\python.exe tools\windows_pkg\build_portable.py --out-dir dist\PianoStudio
.\.venv\Scripts\python.exe tools\windows_pkg\verify_package.py --pkg-dir dist\PianoStudio
```
Expected: Both exit 0; all 5 clean-room gates PASS (Gate 3 PASS on CUDA hosts or SKIP on CPU-only hosts); print final uncompressed size of `dist\PianoStudio\`. (Pass `--zip` when ready to produce `dist\PianoStudio-Windows.zip`.)
