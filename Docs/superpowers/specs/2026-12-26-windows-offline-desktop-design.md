# PianoStudio Windows 離線可攜桌面版設計規格

- **Date**: 2026-12-26
- **Status**: Approved
- **Scope**: Windows 10/11 64-bit **單一全離線可攜資料夾（`PianoStudio\`）**，作者直接壓縮成 `.zip` 分享，親友解壓至任意資料夾後雙擊 `PianoStudio.exe` 即可啟動原生桌面視窗；內含 4 合 1 統一可搬遷 Python 3.11 + PyTorch CUDA/CPU 執行環境、完整雙分離模型（`BS-Roformer-SW.ckpt` + `model_bs_roformer_ep_317_sdr_12.9755.ckpt`）與全套離線 AI 權重、可攜式 MuseScore 4、ffmpeg、`pywebview` 原生視窗外殼、C# 無黑窗啟動器、1 首免版權範例曲，以及內建離線使用說明書與教學影片。
- **Project Order**: **專案 1（本文件）**完成後，**專案 2** 為 `.pianosheet` 輕量曲包格式＋iPad 離線 PWA（方案 I1）。本設計在資料目錄與 API 層預留對接接縫。

---

## 1. Intent & Why

目前 PianoStudio 在開發機上需要 4 套隔離的 Python 虛擬環境（`.venv`、`.venv-track-a`、`.venv-sheetsage2`、`.venv-lyrics`，合計約 22 GB）、系統安裝的 MuseScore 4、ffmpeg，並透過 `start_ui.bat` 開啟命令列黑窗與外部瀏覽器分頁運作。這樣的形態不適合分享給非技術背景的親人。

本次工作的目標是將 PianoStudio 打包成一個**解壓即用、零依賴的 Windows 離線可攜資料夾（`PianoStudio\`）**：

1. **零環境門檻**：作者將 `PianoStudio\` 壓縮為 `.zip` 交給親人；親人解壓後雙擊 `PianoStudio.exe` 即開啟獨立桌面視窗，**完全看不到黑窗終端機、不會開 Chrome/Edge 網址列、不需安裝 Python / CUDA / MuseScore / ffmpeg、不需額外聯網下載 AI 模型**，也不會觸發 UAC 管理員權限或 >4 GB 單檔 `.exe` SFX 防毒掃描問題。
2. **GPU 與 CPU 全自動適配**：無論親人電腦有無 NVIDIA 獨立顯卡，都只需要同一個壓縮包。偵測到相容 NVIDIA GPU 時自動啟用 CUDA 加速；無獨顯或驅動過舊時，自動平滑降級至純 CPU 模式運作。
   - **開發機純 CPU 實測基準**（Intel Core Ultra 7 265K / 20 核 / 96 GB RAM，`rihanna-stay.mp3` 4 分 08 秒，`CUDA_VISIBLE_DEVICES=-1`）：
     - Track B（SheetSage2 69.0s + 製譜渲染 18.5s）：**87.6 秒（~1.5 分）**
     - Track A（BS-RoFormer-SW 6-stem 分離 307.3s + Transkun V2 29.2s + 製譜渲染 17.2s）：**353.7 秒（~5.9 分）**
     - 完整雙軌合計：**441.3 秒（~7.4 分）**
3. **100% 開發環境向後相容**：開發機原本的 4 個 `.venv*` 與 `start_ui.bat` 完全維持原有行為，不受打包改造影響。

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **單一可攜資料夾（解壓即用）**：產出 `dist\PianoStudio\`（及可選 `--zip` 透過 Python ZIP64 壓縮為 `dist\PianoStudio-Windows.zip`），全部執行檔、模型、工具與教學集中於同一資料夾，解壓後展開約 **10.9–11.3 GB**、壓縮約 **7.6–8.2 GB**。
- **4 合 1 可搬遷 Python 3.11 執行環境**：使用完全可搬遷的 standalone CPython 3.11.17（非綁定絕對路徑的本機 `venv`），整合所有 v2 核心套件（已於拋棄式 Spike 實測 6/6 全數 PASS）：
  - `torch==2.11.0+cu128`、`torchaudio==2.11.0+cu128`、`torchvision==0.26.0+cu128`
  - `numpy==2.4.6`、`transformers==4.45.2`、`huggingface-hub==0.36.0`、`safetensors`
  - `audio-separator==0.49.2`、`onnxruntime==1.32.0`、`transkun==2.0.1`、`beat-this==1.1.0`
  - `music21==10.5.2`、`pretty-midi`、`mido`、`librosa==0.11.0`、`soundfile==0.14.0`、`scipy`、`werkzeug`、`yt-dlp`
  - `pykakasi`、`pypinyin`、`pywebview==6.2.1`、`pythonnet==3.2.1`、`setuptools==78.1.0`（保留 `pkg_resources` 供 `transkun` 使用）
- **100% 離線 AI 模型與完整雙分離模型**：內嵌全部模型權重（含 `BS-Roformer-SW.ckpt` 6-stem 與 `model_bs_roformer_ep_317_sdr_12.9755.ckpt` 去人聲抒情歌模型），強制重導 `HF_HOME` / `TORCH_HOME` 並開啟離線旗標，完全不依賴開發機 `%USERPROFILE%\.cache` 或網際網路。
- **保留 MuseScore 4 專業製譜與鋼琴音色**：將驗證可攜的 MuseScore 4（434 MB，Spike 實測 PDF 2.0s / WAV 6.0s 通過）完整打包進 `app\runtime\musescore\`。
- **原生桌面視窗體驗**：
  - 以 Windows 內建 `csc.exe` 編譯無黑窗啟動器 `PianoStudio.exe`（<0.2s 啟動 Splash 畫面、單實例 Mutex 防多開並喚起既有視窗、檢測 WebView2 Runtime）。
  - 底層以 `pywebview` 呼叫 Windows 內建 Edge WebView2 原生視窗，保留 `localStorage` 偏好設定與原生檔案下載（PDF / MIDI / MusicXML / WAV）。
  - 所有背景子程序（MuseScore、ffmpeg、AI 轉錄）統一加上 `CREATE_NO_WINDOW`，徹底杜絕 CMD 黑窗閃爍。
- **程式與資料分離（免安裝好升級）**：程式本體放在 `app\`，使用者曲庫／上傳／簡化變體／歌詞資料獨立放在 `Data\`。日後升級只需覆蓋 `app\` 與 `PianoStudio.exe`，`Data\` 與 `WebView2\` 偏好設定自動保留。
- **預載 1 首免版權範例曲**：於建置階段以 Track A（`sep_mode="none"`）轉錄 CC BY 4.0 授權的 `kevin_macleod-heartbreaking` 並置入 `app\seed_data\`，親人首次打開即可立即按播放試玩。
- **自動 GPU/CPU 偵測與容錯降級**：移除現有程式碼中寫死的 `device="cuda"`（[ui.py](file:///d:/Code/PianoSheet/pianosheet/ui.py#L686)、[piano_quantize.py](file:///d:/Code/PianoSheet/pianosheet/piano_quantize.py#L142) 等），統一改為經煙霧測試驗證的自動偵測函式，避免舊版驅動引發崩潰。
- **內建離線使用說明書與教學影片**：完整打包 `Docs/guide/`（22.6 MB，含 `/guide/` 網頁、2 支教學 MP4、PDF 與 HTML 說明書）。

### Non-Goals
- 不產出 `.exe` 安裝精靈、不寫入 Windows 登錄檔、不做自動桌面捷徑註冊或解除安裝程式（使用者拍板：單一可攜資料夾、zip 解壓即用、刪除資料夾即移除）。
- 不在本階段實作 iPad 離線 PWA（方案 I1）或 `.pianosheet` 曲包匯出格式（留待專案 2）。
- 不申請商業程式碼簽章憑證（Code Signing Certificate）；親人首次開啟 `PianoStudio.exe` 若遇 Windows SmartScreen 提醒，於 `使用前請先看我.txt` 說明點擊「其他資訊 → 仍要執行」。
- 不實作線上自動更新器。
- 不打包舊版凍結的 `stage0..3`、`tensorflow` 或 `basic-pitch`。
- 不支援 32-bit Windows、macOS 或 Linux。

### Anti-Goals
- **不使用 PyInstaller one-file 單檔解壓模式**：每次雙擊需將數 GB 檔案解壓至暫存資料夾，開啟一次程式耗時 1–2 分鐘。
- **不使用 NSIS / MSI / 7zSD.sfx 單一大型 `.exe`**：受限於 2 GB 上限或 >4 GB 單檔 `.exe` 防毒/SmartScreen 風險。
- **不閃黑窗**：啟動軟體、轉譜、匯出 PDF/WAV、對齊歌詞等任何操作均不得跳出 CMD 視窗。
- **不洩漏開發機絕對路徑**：任何環境不可殘留 `D:\Code\PianoSheet`、`C:\Program Files\MuseScore 4` 或開發機 `%USERPROFILE%\.cache` 的硬編碼依賴。
- **不破壞開發環境**：開發機的 4 個 `.venv*` 與 `start_ui.bat` 在改造後必須維持原本行為。

---

## 3. Constraints & Footprint Budget

### 3.1 實測體積帳本（100% 離線全功能可攜資料夾）

| 元件 | 來源 / 內容 | 展開大小 | 壓縮估算 (ZIP64 / 7z) |
|---|---|---:|---:|
| 統一可搬遷 Python 3.11 + 全套件 | 含 `torch 2.11.0+cu128`（Spike 實測） | 4.96 GB | ~2.60 GB |
| SheetSage2 底座模型 | `HF_HOME`: `m-a-p/MERT-v2-FullSong` | 2.41 GB | ~2.20 GB |
| SheetSage2 Adapter 快照 | `Datasets/sheetsage2/SheetSage2` | 0.22 GB | ~0.20 GB |
| BS-RoFormer-SW 6-stem 分離 | `BS-Roformer-SW.ckpt` + `.yaml` | 0.65 GB | ~0.60 GB |
| BS-RoFormer 去人聲伴奏模型 | `model_bs_roformer_ep_317_sdr_12.9755.ckpt`（建置時預抓） | ~0.64 GB | ~0.58 GB |
| Transkun V2 鋼琴轉錄 | 內建於 `site-packages/transkun` | (含於上方 Python) | — |
| MMS_FA 歌詞對齊模型 | `TORCH_HOME`: `model.pt` | 1.18 GB | ~1.08 GB |
| Beat This! 節拍模型 | `TORCH_HOME`: `beat_this-final0.ckpt` | 0.08 GB | ~0.07 GB |
| 可攜式 MuseScore 4 | `C:\Program Files\MuseScore 4`（Spike 實測） | 0.42 GB | ~0.18 GB |
| `ffmpeg.exe` | 單一執行檔（含 mp3/wav 解碼編碼） | 0.21 GB | ~0.08 GB |
| 免版權範例曲 seed_data | `kevin_macleod-heartbreaking`（CC BY 4.0，建置時轉錄） | ~0.05 GB | ~0.03 GB |
| 內建使用說明書與影片 | `Docs/guide/`（含 2 支 1080p MP4） | 0.02 GB | ~0.02 GB |
| `pianosheet/` + 啟動器 + 說明檔 | 原始碼、`ui_static/`、C# exe、txt | <0.01 GB | <0.01 GB |
| **合計** | **全功能離線 GPU+CPU 可攜資料夾** | **~10.9–11.3 GB** | **~7.6–8.2 GB** |

*(註：上表 `Transkun` 權重已包含在統一 Python 環境 4.96 GB 內；若保留 Microsoft Edge WebView2 Evergreen Bootstrapper 備援執行檔另加 ~2 MB。)*

### 3.2 目標電腦系統需求與限制
- **作業系統**：Windows 10（1903 以上）或 Windows 11 64-bit。
- **硬碟空間**：建議預留 **20 GB** 可用空間（下載 `.zip` ~8 GB + 解壓 ~11.3 GB + 曲庫暫存）。
- **記憶體（RAM）**：建議 **16 GB 以上**（8 GB 跑 Track B 可行，但純 CPU 跑 Track A `BS-RoFormer-SW` 較吃緊）。
- **GPU（選用）**：具備 NVIDIA 獨立顯卡且驅動版本 **>= 570**（支援 CUDA 12.8）時自動啟用 CUDA 加速；無獨顯或驅動過舊時自動平滑降級至 CPU。
- **傳輸媒介限制**：壓縮檔超過 4 GB，若使用隨身碟分享，**隨身碟必須格式化為 exFAT 或 NTFS**（不可使用 FAT32）；透過 Google Drive / OneDrive / 區網共用則無此限制。解壓建議使用 Windows 11 內建或 7-Zip / WinRAR（支援 ZIP64）。
- **授權聲明**：內含 MuseScore 4（GPL-3.0）、ffmpeg（GPL）、SheetSage2 權重（CC BY-NC 4.0）及範例曲 Kevin MacLeod（CC BY 4.0，需保留署名），僅定位於**個人與親友間非商業分享**。

### 3.3 開發機建置工具需求
- **`uv`**：已安裝於系統 PATH，用於取得 standalone Python 3.11 與安裝套件。
- **`csc.exe`**：Windows 內建 .NET Framework 4.x 編譯器（已確認存在：`C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe`），用於編譯零依賴啟動器。
- **不需要**安裝 7-Zip SFX、Rust、Visual Studio C++ Build Tools 或任何前端打包工具（壓縮可使用 Python 內建 ZIP64 `zipfile` 或作者偏好的壓縮工具）。

---

## 4. Approaches Considered

| 決策維度 | 採用方案 | 捨棄方案與原因 |
|---|---|---|
| **視窗外殼** | **`pywebview`（Edge WebView2）＋ C# 輕量啟動器**（零額外編譯鏈、與內嵌 Python 同程序生命週期、畫面與瀏覽器 100% 一致） | `Tauri`（Rust，需在開發機裝 Rust + MSVC、需額外管理 Python sidecar 程序）；`Electron`（多打包 ~150 MB Chromium，與 Windows 內建 WebView2 重複）。 |
| **分發形態** | **單一可攜資料夾（`PianoStudio\`，zip 解壓即用）**（作者拍板：零安裝精靈複雜度、避開 >4 GB `.exe` 防毒/SmartScreen 問題、本機標準 7-Zip 不附 `7zSD.sfx`、刪除資料夾即乾淨移除） | 7-Zip SFX 單一 `.exe` 安裝檔（>4 GB 單檔 `.exe` 風險與工具限制）；NSIS / MSI（受限 2 GB 上限）；PyInstaller one-file（啟動解壓過慢）。 |
| **去人聲伴奏模型** | **一併內建 `model_bs_roformer_ep_317_sdr_12.9755.ckpt`**（作者拍板：+~580 MB 換取兩種分離模式皆 100% 離線原品質運作） | 僅用 6-stem `BS-Roformer-SW.ckpt` 混音替代（省空間但抒情歌分離品質略遜於專用模型）。 |
| **製譜與音訊渲染** | **保留並內嵌可攜式 MuseScore 4**（Spike 實測獨立目錄 2s 產 PDF / 6s 產 WAV，零改動既有排版品質與鋼琴音色） | 改用 FluidSynth + SoundFont（省 ~400 MB 但喪失 MuseScore 專業 PDF 排版與既有音色）。 |
| **Python 執行環境** | **4 合 1 可搬遷 standalone CPython 3.11**（Spike 實測 6/6 PASS、僅 4.96 GB） | 保留 4 個獨立虛擬環境（合計 22 GB，大量重複 PyTorch CUDA 函式庫）。 |

---

## 5. Detailed Architecture & Directory Layout

### 5.1 可攜資料夾目錄結構

解壓至任意可寫路徑（例如 `D:\PianoStudio\` 或桌面 `PianoStudio\`）：

```text
PianoStudio\
├── PianoStudio.exe                  # C# 原生啟動器（Splash + 單實例 Mutex + 無黑窗 + 檢測 WebView2）
├── 使用前請先看我.txt                # 簡短繁中說明（SmartScreen 提示、建立桌面捷徑、備份/升級 Data\、範例曲署名）
├── app\                             # 程式本體（未來升級時覆蓋 app\ 與 PianoStudio.exe 即可）
│   ├── pianosheet\                  # Python 套件 + ui_static\ + lyrics_cjk.mss
│   ├── guide\                       # Docs\guide\（離線手冊、PDF、HTML、2 支教學 MP4）
│   ├── seed_data\                   # 首次啟動自動複製至 Data\ 的免版權範例曲（含原始音檔供簡化變體使用）
│   │   ├── ui-uploads\
│   │   │   └── kevin_macleod-heartbreaking.mp3
│   │   └── v2-track-a\
│   │       └── kevin_macleod-heartbreaking\
│   ├── runtime\
│   │   ├── python\                  # 可搬遷 standalone CPython 3.11.17 + 4 合 1 site-packages + 8 支 VC++ 14.x DLL (~4.96 GB)
│   │   ├── musescore\               # 可攜式 MuseScore 4（bin\MuseScore4.exe 等，~434 MB）
│   │   └── ffmpeg\                  # ffmpeg.exe (~217 MB)
│   ├── models\
│   │   ├── hf_cache\                # HF_HOME（m-a-p/MERT-v2-FullSong，~2.41 GB）
│   │   ├── torch_cache\             # TORCH_HOME（MMS_FA model.pt + beat_this-final0.ckpt，~1.26 GB）
│   │   ├── sheetsage2\              # SheetSage2 LoRA adapter 與程式快照 (~223 MB)
│   │   └── track_a\                 # BS-Roformer-SW.ckpt + model_bs_roformer_ep_317_sdr_12.9755.ckpt + .yaml + download_checks.json (~1.29 GB)
│   └── redist\
│       └── MicrosoftEdgeWebview2Setup.exe   # 僅當舊版 Win10 缺少 WebView2 時由啟動器提示執行
├── Data\                            # 首次啟動建立；使用者曲庫與輸出（重裝升級保留）
│   ├── .seeded                      # 首次匯入範例曲後的標記檔（避免刪除後重出）
│   ├── v2-track-a\
│   ├── v2-track-b\
│   ├── v2-variants\
│   ├── v2-lyrics\
│   └── ui-uploads\
├── cache\                           # 首次啟動建立；可寫快取（含 HF_MODULES_CACHE 供 trust_remote_code 寫入）
├── WebView2\                        # 首次啟動建立；WebView2 user data folder（保存 localStorage 偏好設定）
└── logs\                            # 首次啟動建立；desktop.log / startup.log（錯誤診斷日誌）
```

**（預設決定）資料目錄可寫性回退**：
- 預設將 `Data\`、`WebView2\`、`logs\` 建立在可攜資料夾 `<PianoStudio>\` 內部，達成 100% 自給自足（搬移或刪除資料夾零殘留）。
- 若親友手動將資料夾移入唯讀系統目錄（例如 `C:\Program Files\PianoStudio\`），`desktop.py` 偵測無法寫入時自動回退改用 `%LOCALAPPDATA%\PianoStudio\`，確保程式不會因權限錯誤崩潰。

### 5.2 環境變數與路徑解析契約（`pianosheet/common.py`）

新增統一的路徑解析與硬體偵測輔助函式。**規則：有設定環境變數時走可攜桌面模式；未設定時 100% 沿用既有開發模式預設值。**

| 環境變數 | 可攜模式（由 `desktop.py` 設定） | 開發模式回退（未設定時） |
|---|---|---|
| `PIANOSHEET_APP_DIR` | `<PianoStudio>\app` | `REPO_ROOT` |
| `PIANOSHEET_DATA_DIR` | `<PianoStudio>\Data`（唯讀時 `%LOCALAPPDATA%\PianoStudio\Data`） | `REPO_ROOT / "results"` |
| `PIANOSHEET_PYTHON_EXE` | `app\runtime\python\python.exe` | 各 adapter 既有 `.venv-*` 路徑 |
| `PIANOSHEET_MUSESCORE_EXE` | `app\runtime\musescore\bin\MuseScore4.exe` | `C:\Program Files\MuseScore 4\bin\MuseScore4.exe` |
| `PIANOSHEET_SS2_DIR` | `app\models\sheetsage2` | `REPO_ROOT / "Datasets" / "sheetsage2" / "SheetSage2"` |
| `PIANOSHEET_TRACK_A_MODELS_DIR` | `app\models\track_a` | `REPO_ROOT / "Datasets" / "track-a-models"` |
| `PIANOSHEET_GUIDE_DIR` | `app\guide` | `REPO_ROOT / "Docs" / "guide"` |
| `PIANOSHEET_FFMPEG_EXE` | `app\runtime\ffmpeg\ffmpeg.exe` | `"ffmpeg"` |
| `PIANOSHEET_RESOLVED_DEVICE` | 由啟動時短命子程序偵測寫入（`"cuda"` / `"cpu"`） | 未設定 |
| `HF_HOME` | `app\models\hf_cache` | 系統預設 |
| `HF_MODULES_CACHE` | `<可寫根目錄>\cache\hf_modules`（避免唯讀目錄下 `trust_remote_code=True` 失敗） | 系統預設 |
| `TORCH_HOME` | `app\models\torch_cache` | 系統預設 |
| `HF_HUB_OFFLINE` | `1`（強制離線，不向 HuggingFace 連網檢查更新） | 未設定 |
| `TRANSFORMERS_OFFLINE` | `1` | 未設定 |

並於 `pianosheet/common.py` 新增共用工具函式：
1. **`detect_torch_device(requested: str = "auto") -> str`**：
   - 當 `requested == "cpu"` 時回傳 `"cpu"`。
   - 當 `requested == "auto"` 且 `PIANOSHEET_RESOLVED_DEVICE` 已設定時，直接回傳快取值（**不在長駐 UI 程序 import `torch` 或建立 CUDA context**）。
   - 其餘情況檢查 `torch.cuda.is_available()`，並做一次極小張量煙霧運算（`torch.zeros(1, device="cuda")`）；若失敗（例如舊版 NVIDIA 驅動不支援 CUDA 12.8）或不可用，記錄警告並優雅回傳 `"cpu"`（絕不 crash）。
2. **`subprocess_windowless_kwargs()` / `subprocess_text_kwargs()`**：
   - 在 Windows（`os.name == "nt"`）附帶 `{"creationflags": subprocess.CREATE_NO_WINDOW}`，文字輸出統一加上 `encoding="utf-8", errors="replace"`，杜絕 CMD 黑窗閃爍與繁中 cp950 `UnicodeDecodeError`。

### 5.3 既有 `pianosheet/` 模組最小改造清單

| 檔案 | 改造內容 |
|---|---|
| `pianosheet/common.py` | 動態環境變數路徑解析、`detect_torch_device()`、`subprocess_windowless_kwargs()`、版本常數 `APP_VERSION`。 |
| `pianosheet/ui.py` | `_default_pipeline_runner` 的 Track A 改傳 `device="auto"`（修正 L686 硬編碼 `"cuda"`）；`create_app` 預設讀取 `PIANOSHEET_DATA_DIR` 與 `PIANOSHEET_GUIDE_DIR`；新增 `GET /api/health` 回傳 `{ok, version, device, gpu_name, offline_mode}`。 |
| `pianosheet/track_a.py` | `--device` 選項擴充支援 `"auto"`（預設改為 `"auto"`，向後相容 `"cuda"` / `"cpu"`）。 |
| `pianosheet/transkun_adapter.py` | 使用動態 `get_python_exe("track_a")`、`detect_torch_device(device)`、`subprocess_windowless_kwargs()`。 |
| `pianosheet/piano_quantize.py` | `_run_beat_this_fallback`（L142）改用 `detect_torch_device("auto")`（修正硬編碼 `"cuda"`）。 |
| `pianosheet/piano_sep.py` | 使用動態 `get_python_exe("track_a")` 與 `get_track_a_models_dir()`、套用 `subprocess_windowless_kwargs()`。因打包已內附 `BS-Roformer-SW.ckpt` 與 `model_bs_roformer_ep_317_sdr_12.9755.ckpt`，兩種分離模式皆原品質離線運作。 |
| `pianosheet/ss2_adapter.py` | 使用動態 `get_python_exe("sheetsage2")` 與 `get_ss2_snapshot_dir()`（避免與輸出參數 `ss2_dir` 混淆）、套用 `subprocess_text_kwargs()`；於此層呼叫 `detect_torch_device("auto")`（優先讀快取環境變數，不在主程序載入 `torch`）並顯式傳入 `--device <device>`；當 `HF_HUB_OFFLINE == "1"` 時自動加傳 `--local-files-only`。 |
| `pianosheet/audio_render.py` | 使用動態 `get_musescore_exe()`，所有 `subprocess.run` 套用 `subprocess_windowless_kwargs()`。 |
| `pianosheet/lyrics_align.py` | 使用動態 `get_python_exe("lyrics")`，套用 `subprocess_windowless_kwargs()`。 |
| `pianosheet/lyrics_worker.py` | `_decode_audio_ffmpeg` 套用 `subprocess_windowless_kwargs()`；保留既有 `_select_device("auto")` 邏輯並加上小張量煙霧保護。 |
| `pianosheet/ui_static/app.js` / `index.html` | 僅做最小增強：啟動時讀取 `/api/health` 在介面低調顯示運算模式（如「GPU 加速」／「CPU 模式」）；YouTube 失敗訊息在無網路時友善提示「下載 YouTube 需連接網路，本機音檔轉譜可完全離線使用」。 |

*(註：所有 adapter 仍保留原本的 subprocess 隔離執行呼叫方式，但在可攜模式下會指向同一個 `app\runtime\python\python.exe`。這樣的好處是既不需重寫任何管線邏輯，又能確保每次重型 AI 任務結束後 **100% 釋放 PyTorch VRAM 與系統記憶體**，避免連續轉多首歌導致 OOM。)*

### 5.4 原生桌面外殼與啟動流程（`pianosheet/desktop.py` + C# Launcher）

```mermaid
sequenceDiagram
    actor User as 親人
    participant EXE as PianoStudio.exe (C#)
    participant PY as desktop.py (pythonw.exe)
    participant SRV as Werkzeug Server (127.0.0.1:0)
    participant WV as Edge WebView2 Window

    User->>EXE: 雙擊 PianoStudio.exe
    EXE->>EXE: 檢查 Named Mutex（單實例）& WebView2 Runtime
    alt 已開啟
        EXE-->>User: 喚起並置前既有視窗後結束
    else 首次開啟
        EXE->>User: 顯示無框 Splash 啟動畫面 (<0.2s)
        EXE->>PY: 啟動 app\runtime\python\pythonw.exe -m pianosheet.desktop (附帶 readiness event 名稱)
        PY->>PY: 設定離線環境變數 (HF_HOME/TORCH_HOME/HF_HUB_OFFLINE=1/PATH)
        PY->>PY: 若無 Data\.seeded 且有 app\seed_data\ → 複製範例曲並寫入 Data\.seeded
        PY->>SRV: 背景執行緒啟動 Werkzeug on 127.0.0.1:0
        PY->>WV: 建立 pywebview 主視窗 (ALLOW_DOWNLOADS=True, private_mode=False)
        WV-->>PY: 視窗 loaded
        PY->>EXE: Signal ready event
        EXE->>EXE: 關閉 Splash 並退出啟動器
        User->>WV: 操作練琴、轉譜、下載 PDF/MIDI
        User->>WV: 點擊右上角 × 關閉視窗
        WV->>PY: closing/closed 事件
        PY->>SRV: server.shutdown() & 清理子程序
        PY-->>User: 乾淨結束（零殘留 pythonw.exe）
    end
```

- **單實例與子程序清理（預設決定）**：主單實例 Mutex（`Local\PianoStudio_SingleInstance`）由長駐的 `desktop.py` 持有（C# 啟動器僅檢查並持短命啟動鎖後退出）；`desktop.py` 啟動時建立 Windows Job Object（`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`），確保關閉主視窗時所有背景 `python.exe` / `MuseScore4.exe` / `ffmpeg.exe` 子程序一併乾淨終止。啟動器等待 ready event 逾時上限 60 秒；若逾時但 `pythonw.exe` 仍在執行（例如防毒初次掃描 DLL），僅關閉 Splash 而不終止程式。
- **首次啟動範例曲 Seeding 規則（預設決定）**：
  - 當 `Data\.seeded` 不存在且 `app\seed_data\` 存在時，將 `app\seed_data\` 內尚未存在於 `Data\` 的歌曲目錄與 `ui-uploads\` 原始音檔複製過去（且 `report.json` 內相對/建置路徑已正規化），最後寫入 `Data\.seeded`（UTF-8 時間戳與版本）。
  - 確保：① 第一次開啟馬上有一首可播放的免版權鋼琴曲；② 親人刪除範例曲後不會在下次啟動被加回來；③ 日後升級覆蓋 `app\` 時不會覆蓋 `Data\` 內既有曲庫。
- **日誌與錯誤診斷**：`desktop.py` 將 `sys.stdout` / `sys.stderr` 與未捕捉例外寫入 `logs\desktop.log`；若啟動失敗或缺少元件，透過 Windows 原生 `MessageBox` 顯示繁體中文錯誤訊息與日誌路徑，方便親人截圖回報。
- **WebView2 資料持久化**：指定 `storage_path = <data_root>\WebView2` 且 `private_mode=False`，確保主題配色、唱名顯示、KTV 字體大小、捲動偏好與上次開啟歌曲皆可跨重啟保留。
- **WebView2 檔案下載**：開啟 `webview.settings["ALLOW_DOWNLOADS"] = True`，讓下載選單（PDF / MIDI / MusicXML / WAV / 含歌詞 PDF）無縫觸發 Edge WebView2 原生下載。
- **「使用說明」開啟方式（預設決定）**：在桌面版點擊 `/guide` 連結時，於獨立視窗（或呼叫系統預設瀏覽器開啟本機 `/guide/` URL）開啟，避免覆蓋正在練琴的主視窗，且 MP4 教學影片支援完整 `Range` 拖曳播放。
- **YouTube 下載 (`yt-dlp`)**：屬於明確需要連網的功能，保留完整功能；斷網時友善提示本機 MP3/WAV 轉譜可離線使用。

---

## 6. Build & Packaging Pipeline (`tools/windows_pkg/`)

新增打包工具目錄 `tools/windows_pkg/`（全部建置暫存與成品列入 `.gitignore`）：

| 檔案 | 職責 |
|---|---|
| `tools/windows_pkg/requirements-unified.txt` | 釘死經 Spike 驗證的 4 合 1 套件版本（含 `onnxruntime==1.32.0`、`setuptools==78.1.0`、`pywebview==6.2.1`）。 |
| `tools/windows_pkg/launcher/PianoStudioLauncher.cs` | C# 啟動器原始碼（`csc.exe /target:winexe`）：Named Mutex 單實例、檢測 WebView2（缺失時提示執行 `app\redist\MicrosoftEdgeWebview2Setup.exe`）、Splash 表單、啟動 `pythonw.exe -m pianosheet.desktop`、錯誤提示。 |
| `tools/windows_pkg/README-template.txt` | 打包時複製為根目錄 `使用前請先看我.txt`（繁中：SmartScreen 首次放行步驟、建立桌面捷徑方法、升級保留 `Data\` 方法、免版權範例曲 CC BY 4.0 署名）。 |
| `tools/windows_pkg/build_portable.py` | 端到端建置腳本：建立 `dist\PianoStudio\` → 可搬遷 Python 3.11 建置與瘦身 → 複製/預抓全部離線模型（含 `model_bs_roformer_ep_317_sdr_12.9755.ckpt`）→ 轉錄 `kevin_macleod-heartbreaking` 寫入 `app\seed_data\` → 複製 MuseScore/ffmpeg/guide → 編譯 `PianoStudio.exe` →（可選 `--zip` 使用 Python ZIP64 壓縮為 `dist\PianoStudio-Windows.zip`）。 |
| `tools/windows_pkg/verify_package.py` | 淨空隔離環境端到端驗收腳本（見 §7）。 |

**可搬遷 Python 3.11 建置關鍵步驟**：
- 使用 `uv python install 3.11` 取得 python-build-standalone 的 CPython 3.11.17 完整目錄並複製到 `dist\PianoStudio\app\runtime\python\`（**不可**使用 `uv venv`，因為 venv 的 `pyvenv.cfg` 會硬編碼指向開發機的 base python 路徑）。
- 直接對該 standalone `python.exe` 以 `uv pip install --python <stage_python> --break-system-packages` 安裝 `torch cu128` 堆疊與 `requirements-unified.txt`。
- 建置後剔除 `site-packages` 內的 `__pycache__` 與不必要的 `tests/` 目錄，並掃描確認沒有任何 `.pth` 或 `.cfg` 殘留開發機絕對路徑。

---

## 7. Verification Strategy

1. **開發機單元與回歸測試（零回歸）**：
   - 在既有 `.venv` 中執行：`selftest`、`selftest_a`、`selftest_simplify`、`selftest_lyrics`、`selftest_ui` 必須全數 PASS。
   - 新增針對 `detect_torch_device()`（模擬 CUDA 不可用 / 初始化失敗）、動態路徑解析、`subprocess_windowless_kwargs()`、首次範例曲 seeding 與刪除不重出，以及 `GET /api/health` 的測試案例。
2. **淨空隔離環境端到端驗證（`verify_package.py`）**：
   - 將 `USERPROFILE`、`LOCALAPPDATA`、`TEMP` 重導向至全新的空白暫存目錄，並將系統 `PATH` 淨空（移除開發機 Python、ffmpeg、MuseScore、uv），確認完全不會偷讀開發機任何快取或程式：
     1. 啟動 `pianosheet.desktop` 並驗證 `GET /api/health` 正常回報版本、`offline_mode: true` 與裝置資訊。
     2. 驗證首次啟動自動從 `app\seed_data\` 匯入 `kevin_macleod-heartbreaking` 並產生 `Data\.seeded`；刪除該曲後重啟不會重新出現。
     3. **GPU 模式**與 **CPU 模式（`CUDA_VISIBLE_DEVICES=-1`）** 皆在強制離線（`HF_HUB_OFFLINE=1`）下跑通：Track B、Track A（`sep_mode="piano"` 與 `sep_mode="instrumental"`）、簡化變體、歌詞對齊、MuseScore PDF/WAV 渲染。
     4. 雙擊 `PianoStudio.exe` 實際確認無 CMD 黑窗、Splash 正常關閉、WebView2 視窗正常載入介面與 `/guide/` 影片、再次雙擊不會多開視窗、關閉視窗後無殘留 `pythonw.exe`。
     5. 驗證唯讀目錄寫入回退（`Data\` 無法寫入時自動改用 `%LOCALAPPDATA%\PianoStudio\`）。

---

## 8. What's Left to the Builder & Project 2 Seam

### 交由實作者自行決定的細項
- Splash 啟動畫面的配色、字體與進度動畫細節（維持繁體中文、與 PianoStudio 主視覺一致即可）。
- `desktop.log` 的檔案大小上限與簡易輪替策略。
- 應用程式 `.ico` 圖示製作（繪製簡易鋼琴鍵盤多尺寸 ICO 內嵌至 `PianoStudio.exe`）。
- `--zip` 壓縮等級（Python `zipfile.ZIP_DEFLATED` compresslevel 或建議作者手動用 7-Zip / WinRAR 壓縮以取得最佳速度與壓縮率）。

### 預留給專案 2（iPad 離線 PWA）的接縫
- 所有使用者轉譜成品均集中存放於 `Data\`（結構與開發機 `results/` 完全一致）。
- 未來專案 2 新增 `.pianosheet` 輕量曲包匯出（將 WAV 壓成 MP3 並打包曲譜／同步表／歌詞 JSON）與 iPad 離線 PWA（方案 I1）時，可直接沿用同一套 `ui_static/` 與資料目錄結構，無需改動本專案的可攜桌面打包架構。
