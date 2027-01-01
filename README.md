# PianoStudio（PianoSheet v2）

把任一首歌（本機 **MP3 / WAV** 或 **YouTube 連結**）轉成可彈奏的鋼琴譜，並提供瀏覽器／iPad 離線練琴與 **USB-MIDI 電鋼琴互動練習**。

---

## 一、先選你的使用方式

| 你的需求 | 建議方式 | 需要安裝嗎？ |
|---|---|---|
| 只要看譜、聽伴奏、接電鋼琴練琴（iPad／手機／電腦瀏覽器） | 開啟離線 PWA：[https://stringchiang.github.io/PianoStudio/](https://stringchiang.github.io/PianoStudio/)，匯入 `.pianosheet.zip` 曲包即可離線使用（iPad 接 USB-MIDI 請用 **Web MIDI Browser**） | 完全免安裝 |
| 想在 Windows 電腦自己把新歌轉成鋼琴譜 | 交給 AI 助理照下方 [二、給 AI 助理的 Windows 自動安裝指南](#二給-ai-助理的-windows-自動安裝指南) 一鍵完成 | 由 AI 自動安裝 |
| 已經拿到打包好的 Windows 可攜版（含 `PianoStudio.exe`） | 解壓縮後直接雙擊 `PianoStudio.exe` 即可離線運作 | 免裝 Python／MuseScore／FFmpeg／模型 |

---

## 二、給 AI 助理的 Windows 自動安裝指南

適用工具：**Antigravity / Claude Code / Cursor / Codex** 等可執行 PowerShell 指令的 AI 助理。

> **你可以直接把這句話貼給 AI：**
> ```text
> 請閱讀這個專案的 README.md，照「給 AI 助理的 Windows 自動安裝指南」幫我完成環境檢查、安裝、模型下載、自檢，最後啟動 PianoStudio。
> ```

### 系統需求
- **作業系統**：Windows 10 / 11（64-bit）
- **磁碟空間**：約 10–12 GB 可用空間（Python 環境 + PyTorch + AI 模型快取）
- **顯示卡**：建議使用 NVIDIA GPU（自動走 CUDA 12.8 加速）；無獨顯也可純 CPU 執行

### Step 1：安裝系統前置工具（PowerShell）

```powershell
winget install -e --id astral-sh.uv
winget install -e --id MuseScore.MuseScore
winget install -e --id Gyan.FFmpeg
```

`winget` 安裝完成後，在同一個 PowerShell 視窗刷新 `PATH`：

```powershell
$env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
```

驗證三項工具皆已就緒：

```powershell
uv --version
Test-Path "C:\Program Files\MuseScore 4\bin\MuseScore4.exe"
ffmpeg -filters | Select-String rubberband
```

- 若 `ffmpeg -filters` 找不到 `rubberband`，代表不是含 `librubberband` 的完整版 FFmpeg，請安裝 `Gyan.FFmpeg` 完整版（白鍵變調 3 分軌需要它）。
- 若 `MuseScore4.exe` 安裝在其他路徑，請設定環境變數 `PIANOSHEET_MUSESCORE_EXE` 指向實際執行檔路徑。

### Step 2：建立單一 Python 3.11 虛擬環境（`.venv`）

在專案根目錄執行：

```powershell
uv venv .venv --python 3.11
```

> 說明：`pianosheet/common.py` 的 `get_python_exe()` 會自動以以下順序解析 Python：
> 1. `PIANOSHEET_PYTHON_EXE` 環境變數（可攜版／自訂環境）
> 2. 舊版角色獨立 venv（`.venv-track-a` / `.venv-sheetsage2` / `.venv-lyrics`，若存在）
> 3. 統一虛擬環境 `.venv\Scripts\python.exe`（GitHub 單一 venv 安裝）
>
> 因此新環境只需建立這一個 `.venv` 即可跑完整套功能。

### Step 3：偵測顯卡並安裝 PyTorch ＋ 統一相依套件

先檢查是否有 NVIDIA GPU：

```powershell
nvidia-smi
```

- **有 NVIDIA GPU（CUDA 12.8）**：

```powershell
uv pip install --python .\.venv\Scripts\python.exe --index-url https://download.pytorch.org/whl/cu128 torch==2.11.0 torchaudio==2.11.0 torchvision==0.26.0
```

- **無 NVIDIA GPU（純 CPU）**：

```powershell
uv pip install --python .\.venv\Scripts\python.exe --index-url https://download.pytorch.org/whl/cpu torch==2.11.0 torchaudio==2.11.0 torchvision==0.26.0
```

接著安裝所有專案相依套件：

```powershell
uv pip install --python .\.venv\Scripts\python.exe -r tools\windows_pkg\requirements-unified.txt
```

### Step 4：下載 SheetSage2 模型（必須）

```powershell
.\.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('m-a-p/SheetSage2', local_dir='Datasets/sheetsage2/SheetSage2')"
```

其餘公開模型會在**首次轉譜或歌詞對齊時自動下載**至本機快取（首次執行需保持網路連線，總計約 5 GB）：
- `m-a-p/MERT-v2-FullSong`（HuggingFace cache）
- `BS-Roformer-SW.ckpt`（6-stem 鋼琴分離）
- `model_bs_roformer_ep_317_sdr_129755.ckpt`（人聲／伴奏分離）
- `beat_this-final0.ckpt`（節拍偵測）
- `Transkun V2`（鋼琴轉錄）
- `MMS_FA`（歌詞強制對齊）

**可選**：若想在安裝階段就把 `MERT-v2-FullSong` 一併載完，可執行：

```powershell
.\.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('m-a-p/MERT-v2-FullSong')"
```

### Step 5：自動驗證安裝

```powershell
.\.venv\Scripts\python.exe -m pianosheet.ui --self-test
.\.venv\Scripts\python.exe -m pianosheet.selftest_desktop
```

兩項指令皆須回傳 `exit code 0`（`24/24` 與 `21/21` 通過）。

### Step 6：啟動 PianoStudio

雙擊 `start_ui.bat`（或在 PowerShell 執行 `.\start_ui.bat`），會啟動本機 Web UI 並自動開啟瀏覽器 `http://127.0.0.1:8765`。

- **建議瀏覽器**：Chrome 或 Edge（完整支援 USB-MIDI 電鋼琴連線）。
- **備註**：從 GitHub clone 啟動請使用 `start_ui.bat`（Web UI）；`pianosheet.desktop` 是給離線可攜版 `PianoStudio.exe` 專用，不建議直接從源碼目錄執行。
- **備註**：`/guide` 頁面的教學影片與 PDF 未包含在 GitHub repo 內，不影響任何轉譜、播放或練琴功能。

---

## 三、核心功能一覽

- **雙軌轉譜引擎**（支援本機音檔與 YouTube 連結）：
  - **Track A**：原曲鋼琴還原（BS-Roformer 6-stem 分離 → Transkun V2 → 逐拍對齊量化 → 雙手分譜）
  - **Track B**：Lead Sheet ＋ 段落感知 Piano-Vocal 總譜（SheetSage2 骨幹）
- **多難度簡化與移調**：入門／簡易／原譜等變體、白鍵調（C 大調 / A 小調）移調、原調與白鍵變調 3 分軌（人聲／伴奏／鋼琴）
- **歌詞與簡譜**：自動歌詞強制對齊（中／英／日）、首調／固定調簡譜顯示
- **練琴工具**：30 鍵鋼琴取樣單手靜音（雙手／只聽左手／只聽右手）、A–B 循環、預備拍（Count-in）、段落跳轉、譜架專注模式（Stand Focus）
- **USB-MIDI 電鋼琴互動**（如 Casio GP-310）：Wait Mode（等彈／單手伴奏）與 Live Follow（自由跟彈即時評分）；iPad 搭配 **Web MIDI Browser** 可離線使用
- **跨裝置傳譜**：匯出／匯入 `.pianosheet.zip` 曲包（支援多首打包 bundle）與同 Wi-Fi 區網 QR Code 一鍵傳送到 iPad

---

## 四、常用 CLI 與開發文件

```powershell
# Track A：原曲鋼琴還原
.\.venv\Scripts\python.exe -m pianosheet.track_a --audio audio\你的歌.mp3 --sep-mode piano --out-dir results\v2-track-a

# Track B：Lead Sheet + Piano-Vocal 總譜
.\.venv\Scripts\python.exe -m pianosheet.track_b --audio audio\你的歌.mp3 --ss2-dir results\ss2\你的歌 --out-dir results\v2-track-b
```

進階架構與歷史開發記錄請見：
- [`Docs/project-state.md`](Docs/project-state.md)
- [`Docs/design-v2-dual-track.md`](Docs/design-v2-dual-track.md)
- [`tools/windows_pkg/requirements-unified.txt`](tools/windows_pkg/requirements-unified.txt)
