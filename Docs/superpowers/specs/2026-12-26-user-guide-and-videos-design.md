# PianoStudio 使用者說明書與自動化教學影片設計規格

- **Date**: 2026-12-26
- **Status**: Proposed (builder-checked, awaiting user approval)
- **Scope**: 自動化教學影片（2 支 1080p MP4，本機聲音複製旁白＋真實分軌混音）、自動化標註截圖、單一來源詳細使用者說明書（網頁內建 `/guide`＋離線單檔 HTML＋可列印 PDF），以及 `pianosheet/ui.py` `/guide` 整合

---

## 1. Intent & Why

PianoStudio 的核心網頁介面已涵蓋雙軌轉譜（上傳音檔／YouTube 連結）、5 種難度簡化、白鍵轉調（C/Am）、指法標示（1–5）、曲譜與瀑布流鋼琴同步跟彈、3 軌練習混音、雙語 KTV 歌詞對齊與微調，以及 PDF/MIDI 下載。

本次工作旨在為**家人與朋友**（非技術背景的鋼琴學習者與音樂愛好者）製作一套親切、易懂且可長期維護的教學教材：

1. **入口策略**：完全跳過安裝、環境與指令步驟（未來另行評估是否移植至 iPad 以便放上鋼琴譜架）；所有教學直接從「已打開 PianoStudio 網頁」開始。
2. **三個互補產出**（皆為**繁體中文／台灣國語**）：
   - **重要功能介紹影片**（約 95–120 秒）：快速展示最亮眼的功能與真實分軌對比，讓親友一眼明白這套工具能幫什麼忙。
   - **Step-by-step 新手操作教學影片**（約 4–4:45 分鐘，嚴格控制在 4 分 45 秒內以避開 LINE 5 分鐘影片限制）：帶著真實滑鼠游標光點與重點標示，一步步示範從選歌到下載樂譜的完整流程。
   - **詳細使用者說明書**：雙軌並存——平時可直接從網頁右上角 `📖 使用說明` 開啟（內嵌兩支影片播放），同時產出以 **PDF 為主**（方便傳 LINE，內嵌截圖壓縮至 ~1280px）與離線單檔 HTML（電腦備存用）。
3. **旁白特色**：採用**本機零樣本聲音複製**（Qwen3-TTS），由作者提供一段約 10–15 秒的錄音，自動生成具有作者本人聲音與台灣國語語調的旁白，兼顧親切感與未來重跑更新的自動化能力。

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **可重跑的純 Python 建置管線**：建立 `tools/guide_builder/` 與獨立隔離環境 `.venv-guide/`（透過 `tools/setup_guide_venv.ps1` 安裝），完全不更動既有 `.venv/` 或凍結的 `stage0..3` 腳本。
- **本機作者聲音複製旁白**：
  - 使用 `Qwen/Qwen3-TTS-12Hz-1.7B-Base` 在本機 RTX 5070 Ti（16 GB VRAM、`torch==2.11.0` `cu128`、`torch.bfloat16`、`attn_implementation="sdpa"`）執行完全離線的聲音複製。
  - 內建 `--preview-voice` 強制試聽機制：正式算兩支影片前先產出 1 句短試音供作者確認音質與像真度。
  - 保留 `--tts edge`（`zh-TW-HsiaoChenNeural`，**需連網**）作為錄音前 dry-run 備援引擎，在作者尚未錄音前也能完整驗證整套錄影、混音、字幕與手冊產線。
- **全真實 1080p 瀏覽器實錄**：透過 Playwright（`channel="msedge"`、`device_scale_factor=1`、`record_video_size={"width": 1920, "height": 960}`，視窗模式）逐場操作真實的 PianoStudio 網頁，動態注入平滑游標光點、點擊漣漪與繁體中文重點標註框；下方保留 **120px 專用深色字幕底帶** 合成為 `1920×1080`，完全避免字幕遮擋樂譜、KTV 歌詞列、下落音條或琴鍵。
- **真實分軌音效精準混音**：使用 `ffmpeg` 依據 `scene_timeline.json` 的精準音源與事件（播放／暫停／換模式／拖曳滑桿／方向鍵 ±5 秒／換版本／調速度）重建真實琴聲與分軌切換。網頁 `app.js` 已改為混合式變速不變調分軌播放（`1.0x` 走 Web Audio `AudioBufferSourceNode`、非 `1.0x` 走 `<audio>` `preservesPitch = true`），因此 `ffmpeg` 的 `atempo=0.75` 與網頁實聽完全一致。實作自動音量閃避（旁白講話時 `-20 dB`，純試聽示範段落平滑拉升至 `-6 dB`），並燒錄繁中 ASS 字幕＋匯出獨立 `.srt`。
- **單一來源、三格式手冊輸出**：以 `manual_content.yaml` 為唯一文字來源，搭配自動拍攝並以 Pillow 標註編號的截圖，同步產出：
  1. 網頁內建 `/guide/`（`Docs/guide/index.html` + `screenshots/*.png` + 內嵌 `<video controls>` 播放兩支 MP4 + 截圖點擊放大燈箱；若 MP4/PDF 尚未建置則自動隱藏對應播放器與下載鈕）。
  2. 可列印＆傳 LINE 的 **PDF**（**主要外傳格式**，`Docs/guide/PianoStudio-User-Guide.pdf`：以 Playwright `page.pdf(format="A4", print_background=True, display_header_footer=False)` 輸出，內嵌圖片縮至 ~1280px 並壓縮以控制檔大小，影片區採封面圖與文字指引）。
  3. 離線單檔 HTML（電腦備存用，`Docs/guide/PianoStudio-User-Guide.html`，截圖壓縮後轉 base64 內嵌；**影片區改顯示封面圖與友善提示卡**，提醒讀者另開同傳的 MP4 或回 `/guide/` 觀看，避免出現破圖／無法播放的播放器）。
- **最小化 UI 整合**：在 `pianosheet/ui_static/index.html` 頂部列新增 `📖 使用說明` 按鈕（新分頁開啟 `/guide`），於 `pianosheet/ui.py` 新增 `GET /guide`（302 導向 `/guide/`）與 `GET|HEAD /guide/<subpath>` 路由，沿用 `_serve_file` 支援 HTTP `Range` (`206 Partial Content`) 影片拖曳播放。

### Non-Goals
- 不包含安裝教學（Python、CUDA、venv、MuseScore 等環境建置）。
- 不在本階段進行 iPad 移植或響應式觸控重構。
- 不使用付費雲端 TTS API，也不引入 Node.js / Remotion 前端影片框架。
- 錄製過程中不執行破壞性操作（不實際送出 YouTube 下載、不刪除 `results/` 中的真實歌曲）。
- 不修改既有的轉譜、簡化、歌詞對齊或音訊分軌演算法。

### Anti-Goals
- 對家人朋友暴露未翻譯的工程術語（例如直接丟出 `BS-RoFormer`、`Transkun`、`OSMD`、`Track A/B` 而不加白話說明）。
- 聲音與瀑布流／樂譜游標不同步、或影片無聲。
- 字幕壓住底部鋼琴琴鍵亮燈區域，或字幕在白底樂譜上看不清楚。
- 將使用者的原始個人錄音或數十 MB 的 MP4/PDF 成品提交進 Git 版本庫。

---

## 3. Constraints

- **作業系統與硬體**：Windows、NVIDIA RTX 5070 Ti（16 GB VRAM、CUDA 12.8）、Microsoft Edge（`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`）、系統 PATH 中的 `ffmpeg 9.0`、Windows 內建繁中字型（`Microsoft JhengHei` / `msjhbd.ttc` / `msjh.ttc`）。
- **環境隔離**：`.venv/` 釘住 `numpy<2`，嚴禁更動；所有教學產線依賴必須裝在獨立 `.venv-guide/`，並比照 `tools/setup_lyrics_venv.ps1` 釘死 **Python 3.11 + `torch==2.11.0`（`https://download.pytorch.org/whl/cu128`）** 以支援 RTX 5070 Ti（Blackwell `sm_120`），再安裝 `playwright`、`qwen-tts`、`soundfile`、`edge-tts`、`pyyaml`、`pillow`。
- **隱私與 Git 清潔**（與既有 Git 追蹤的 `Docs/` 大寫 `D` 目錄一致）：將所有建置產物加入 `.gitignore`（只版控 `tools/guide_builder/` 原始腳本、`manual_content.yaml` 與樣板，避免重拍截圖造成 Git 歷史膨脹）：
  - `.venv-guide/`
  - `tools/guide_builder/voice_sample/`
  - `tools/guide_builder/build/`
  - `Docs/guide/index.html`
  - `Docs/guide/screenshots/`
  - `Docs/guide/*.mp4`
  - `Docs/guide/*.pdf`
  - `Docs/guide/*.srt`
  - `Docs/guide/PianoStudio-User-Guide.html`
- **WSGI 伺服器與檔名規範**：`pianosheet/ui.py` 的 `_serve_file` 已支援 HTTP `Range`，需在 `MIME_OVERRIDES` 補上 `.mp4`、`.vtt`、`.srt`，並確認 `Content-Disposition` 標頭安全。磁碟上的輸出檔名統一使用純 ASCII（`01-feature-overview.mp4`、`02-step-by-step-tutorial.mp4`、`PianoStudio-User-Guide.html`、`PianoStudio-User-Guide.pdf`），介面顯示友善的中文標題。
- **示範曲與預熱變體清單**（註：自動補算僅寫入標準快取目錄 `results/v2-variants/`，不執行任何刪除或 YouTube 下載）：
  - 主示範曲 `taeyang-nun-ko-ib`（同時具備雙軌譜、5 檔練習分軌 `stems/`、雙語歌詞）。錄影前自動檢查並補齊以下完整三段式鍵名（`<profile>__<key_mode>__f<0|1>`）：
    - `original__original__f1`
    - `accomp_novice__original__f1`
    - `accomp_beginner__original__f1`
    - `solo_novice__original__f1`
    - `solo_beginner__original__f1`
    - `accomp_novice__c_am__f1`
    - `accomp_novice__c_am__f0`
    - `solo_novice__c_am__f1`
  - 輔助示範曲 `adele-someone-like-you`（具備完整 5 檔 `stems/`，無歌詞）：用於教學影片第 1 章示範「從曲庫切換不同歌曲」。

---

## 4. Approaches Considered

### 4.1 影片與說明書製作方案

| 方案 | 說明 | 取捨 | 決定 |
|---|---|---|---|
| **A. 劇本驅動全真實操作實錄＋真實分軌混音＋單一來源手冊** | 以純 Python＋Playwright 驅動本機 Edge 逐場實錄，動態疊加游標與高亮標註；用 `ffmpeg` 精準混入真實 `stems/` 分軌音檔；同一支腳本同步拍出標註截圖，由 `manual_content.yaml` 產出 `/guide`、離線 HTML 與 PDF。 | 首次建置需建立 `.venv-guide/` 與時間軸對齊腳本，但操作流暢真實、零失誤，日後介面改版重跑即可全套更新。 | **採用** — 親友最容易照著動態游標學會，真實分軌對比說服力最強。 |
| **B. 截圖簡報動畫為主＋少數片段真錄** | 大部分教學改用靜態截圖配箭頭／放大效果，僅播放段落真錄。 | 腳本較簡單，但缺乏「點開抽屜、展開選單、拖曳分隔線」的連貫感，不熟電腦的親友較容易迷路。 | 捨棄。 |
| **C. Playwright 實錄＋Remotion (React) 後製** | 先錄短片再用 Node.js / Remotion 模板製作轉場與動態字卡。 | 視覺效果最華麗，但會為純 Python 專案引入整套 Node.js / Remotion 依賴，維護成本過高。 | 捨棄。 |

### 4.2 旁白語音方案

| 方案 | 說明 | 取捨 | 決定 |
|---|---|---|---|
| **1. 本機 `Qwen3-TTS-12Hz-1.7B-Base` 聲音複製（＋`edge-tts` dry-run 備援）** | 作者錄製 10–15 秒參考音檔，於本機 RTX 5070 Ti 離線合成所有旁白；另保留 `--tts edge` 供錄音前測試管線。 | 家人朋友能聽到作者本人聲音與台灣腔，Apache 2.0 授權、零 API 費用、完全離線隱私安全；首次需下載權重並在 GPU 上生成。 | **採用** — 完全符合使用者「用我自己的聲音」需求且支援全自動重跑。 |
| **2. 雲端付費 TTS 聲音複製 API** | 透過雲端服務上傳聲音樣本並呼叫 API 生成。 | 需申請與管理付費金鑰、有隱私外傳與配額考量。 | 捨棄。 |
| **3. 人工逐段錄音後剪輯** | 每次改稿都需重新人工錄音。 | 情感最自然，但無法在腳本修改時自動重新產出旁白。 | 捨棄。 |

---

## 5. Detailed System Architecture & Pipeline

### 5.1 目錄結構

```text
tools/
  setup_guide_venv.ps1                 # 建立隔離環境 .venv-guide/
  guide_builder/
    __init__.py
    cli.py                             # 統一入口：preview-voice / build-tts / capture / mix / screenshots / manual / all
    tts_engine.py                      # Qwen3-TTS 本機聲音複製 + edge-tts 備援 + 快取
    overlay.js                         # 注入瀏覽器的游標光點、點擊漣漪、高亮框與模式徽章
    recorder.py                        # 啟動測試埠 UI、Playwright 逐場錄影與 scene_timeline.json
    audio_mixer.py                     # 真實 stems/ 與 piano.wav 重建、自動閃避混音、片頭/章節字卡串接
    subtitles.py                       # 生成 ASS（燒錄用）與 SRT（外掛用）字幕
    screenshots.py                     # 拍攝並以 Pillow 繪製 ①②③ 編號標註截圖
    manual_builder.py                  # 讀取 manual_content.yaml 渲染 3 種格式說明書
    scenes_overview.py                 # 影片 1 劇本（6 場景）
    scenes_tutorial.py                 # 影片 2 劇本（7 章節）
    manual_content.yaml                # 9 章詳細說明書單一來源
    templates/
      guide_web.html                   # 網頁內建 /guide 與離線單檔 HTML 樣板
      guide_print.html                 # 淺色列印 PDF 樣板
    voice_sample/                      # (gitignored) 作者參考錄音 ref.{wav,m4a,mp3} + ref.txt
    build/                             # (gitignored) TTS 快取、各場景原始錄影、timeline、voice_preview.wav

Docs/
  guide/                               # (全部建置產物皆 gitignored)
    index.html                         # 網頁內建 /guide/ 入口
    screenshots/*.png                  # 自動生成的標註截圖
    01-feature-overview.mp4            # 重要功能介紹影片
    01-feature-overview.srt            # 字幕檔
    02-step-by-step-tutorial.mp4       # Step-by-step 教學影片（≤ 4:45）
    02-step-by-step-tutorial.srt       # 字幕檔
    PianoStudio-User-Guide.pdf         # 主要外傳格式（傳 LINE / 可列印 A4）
    PianoStudio-User-Guide.html        # 離線單檔 HTML（電腦備存）
```

### 5.2 聲音複製與 TTS 子系統（`tts_engine.py`）

- **作者參考錄音建議稿**（約 12–15 秒，自然語氣唸出，涵蓋鋼琴、中文、英文混合詞）：
  > 「嗨大家好，這是我做的鋼琴練琴小工具 PianoStudio。只要把喜歡的歌丟進去，不管是 YouTube 連結還是音檔，都能自動轉成可以跟著彈的互動樂譜，還可以調整難度跟下載 PDF 喔。」
- **前處理**：透過 `ffmpeg` 將任意格式錄音（`.m4a` / `.mp3` / `.wav` / `.ogg`）轉為 24 kHz 單聲道 WAV，裁切首尾靜音、套用 80 Hz 高通濾波與 `-16 LUFS` 響度正規化，輸出至 `build/ref_clean.wav`。
- **模型載入與快取**：
  - 載入 `Qwen/Qwen3-TTS-12Hz-1.7B-Base`（`device_map="cuda:0"`、`dtype=torch.bfloat16`、`attn_implementation="sdpa"`）。
  - 單次執行僅建立一次 reusable voice clone prompt（`create_voice_clone_prompt`），逐句合成 `language="Chinese"` 的 WAV，再以 `ffmpeg` 正規化至 `-16 LUFS`。
  - 每句依 `sha256(engine + ref_hash + text)` 快取於 `build/tts_cache/`，修改單句口白時只需重算該句。
- **CLI 模式與執行順序依賴**：
  - **強制順序**：`build-tts` **必須在 `capture` 之前完成**，因為每個場景的等待與操作節奏直接由各句旁白的實際長度驅動。
  - `--preview-voice`：產出 1 句測試音檔至 `build/voice_preview.wav`，讓作者先試聽確認效果。
  - `--tts clone`：偵測到 `voice_sample/` 時的預設模式（完全離線）。
  - `--tts edge`：使用 `edge-tts` 的 `zh-TW-HsiaoChenNeural`（**需連網**）進行 dry-run；**建置交付策略**：第一輪先以 `--tts edge` 完整跑通並驗證整套管線（含兩支可用暫定 MP4 與三格式手冊），待作者錄妥 `voice_sample/` 並確認 `--preview-voice` 後，再執行 `--tts clone` 一鍵換回本人聲音。

### 5.3 逐場瀏覽器錄製（`recorder.py` + `overlay.js`）

- **動工前 10 秒畫質與時鐘試錄（Spike）**：正式錄製兩支影片前，先試錄 10 秒確認：① Playwright VP8 錄製下的五線譜小字與簡譜數字清晰度（若糊掉則將擷取後端改為 CDP `Page.startScreencast` 串接 `ffmpeg` 輸出高畫質 MP4）；② `audioCtx.currentTime` 在錄影模式下穩定推進（預設採用**有視窗模式**啟動 Edge，避免無頭環境缺少音訊裝置導致游標凍結）。
- **獨立本機伺服器**：啟動 PianoStudio 於專用本機埠（預設 `127.0.0.1:7891`，`--no-browser`），讀取真實 `results/`（唯讀展示，不觸發刪除或 YouTube 下載）。
- **逐場隔離與畫布尺寸**：每個場景／章節開啟全新 Playwright context（清空 `localStorage`，確保畫面狀態可控），指定 `channel="msedge"`、`viewport={"width": 1920, "height": 960}`、`record_video_size={"width": 1920, "height": 960}`、`device_scale_factor=1` 與 `--autoplay-policy=no-user-gesture-required`（預留底部 120px 給合成階段的專用字幕底帶，最終成片為 `1920×1080`）。支援 `--scene <id>` 單場重錄。
- **開頭同步閃光標記**：每場錄影開頭先插入 2 幀高對比同步標記（`sync_flash`），`audio_mixer.py` 偵測標記幀後裁掉，藉此精準歸零 `record_video` 啟動延遲、消除影音偏移。
- **視覺引導層（`overlay.js`）**：
  - 平滑移動的游標圓點與點擊擴散漣漪動畫。
  - 目標元件高亮外框與浮動繁中說明標籤。
  - 左上角低調章節膠囊標籤（例如 `02 / 加入新歌`）。
  - 聽覺示範期間顯示當前播放模式徽章（`🔊 原曲全開` / `🎹 去鋼琴練琴` / `🐢 0.75x 慢速練習`）。
- **事件時間軸（`scene_timeline.json`）**：精準記錄每場影片中每個旁白 cue 的起訖時間（`video_t`）與所有影響聽感的事件：`play`、`pause`、`stop`、`preset`、`gain`（3 軌滑桿音量）、`speed`、`seek`（含時間軸拖曳與方向鍵 ±5 秒）、`source_change`（切換簡化變體／Track A／Track B／compare 對照音源）。

### 5.4 真實分軌混音、字幕與成片合成（`audio_mixer.py`、`subtitles.py`）

- **真實音訊來源對照表**（依據 `scene_timeline.json` 精準選檔，嚴格區分分離鋼琴軌與合成琴譜）：
  - 分軌預設／滑桿模式：`results/v2-track-a/<song_id>/stems/{vocals,piano,band}.mp3`（**非** Track A 根目錄的 `piano.wav`）。
  - `🎵 合成琴譜`（Track A 原版）：`results/v2-track-a/<song_id>/<song_id>.piano.wav`。
  - `🎵 合成琴譜`（Track B）：`results/v2-track-b/<song_id>/<song_id>.piano.wav`。
  - `🎵 合成琴譜`（簡化變體）：`results/v2-variants/<song_id>/<variant_key>/<song_id>.piano.wav`。
  - `🛠 驗證對照` 左右耳對照（教學第 7 章）：對應軌道之 `<song_id>.compare.wav`。
  - 慢速練習（如 `0.75x`）：以 `ffmpeg` `atempo=0.75`（不變調）重建，與修正後的 `app.js` 混合式不變調播放器行為完全一致。
- **動態音量閃避（Ducking）**：
  - 旁白發聲期間：背景音樂相對原音量壓低至 `-20 dB`。
  - 專設的「聽覺對比／示範」無旁白視窗：以 `0.3s` 平滑淡入拉升至 `-6 dB`，讓親友清楚聽出「原曲全開 vs 去鋼琴練琴」的差異。
- **字幕設計與 Windows `ffmpeg` 跳脫**：
  - 透過 `pad=1920:1080:0:0:#0b1220` 將 `1920×960` 實錄畫面墊出下方 **120px 專用深色字幕底帶**，三種版面下字幕都完全不遮擋樂譜、KTV 歌詞列、下落音條或琴鍵高亮。
  - ASS 字幕使用 Windows 內建 `Microsoft JhengHei` 粗體，呼叫 `ffmpeg` `ass=` 濾鏡時必須指定 `fontsdir=C\:/Windows/Fonts` 並將磁碟路徑冒號與斜線跳脫（如 `C\:/.../sub.ass`）；同步匯出獨立 `.srt`。
- **字卡與壓製**：以 Pillow 繪製與 PianoStudio 主題色（`#0f172a` 背景、`#38bdf8` 主色）一致的 1920×1080 片頭、章節與片尾字卡；由 `ffmpeg` 以 0.35s 淡入淡出串接，輸出 `1920×1080`、H.264（`yuv420p`、`crf 20`、`+faststart`）＋ AAC 192 kbps MP4。

### 5.5 兩支影片分鏡規劃

#### 影片 1：`01-feature-overview.mp4`（重要功能介紹，約 95–120 秒，6 場景）
1. **開場與亮點總覽**：以 `taeyang-nun-ko-ib` 同步展示曲譜＋瀑布流鋼琴＋雙語 KTV 字幕演出。
2. **一鍵轉新歌**：展開「➕ 轉新歌 / YouTube」抽屜，示範拖曳音檔與貼上 YouTube 連結（不實際送出）。
3. **初學者救星**：切換 `原汁原味` → `伴奏・入門` → `獨奏・入門`，點選「白鍵 (C/Am)」與「顯示指法 (1–5)」。
4. **雙視圖＋簡譜數字**：展示「曲譜+鋼琴」、護眼「黑底白音符」與「音條／琴鍵：數字 1-7」標示。
5. **聽覺實測對比（無旁白示範）**：真實分軌播放「原曲全開（4 秒）」→ 瞬間切換「去鋼琴練琴（5 秒）」→「0.75x 慢速練習」。
6. **雙語歌詞與下載收尾**：展示歌詞編輯器／譜面單字微調氣泡框與「⬇ 下載檔案」選單，提醒右上角 `📖 使用說明` 隨時可查。

#### 影片 2：`02-step-by-step-tutorial.mp4`（新手操作教學，目標 ≤ 4:45 以符合 LINE 限制，7 章節）
1. **認識主畫面與從曲庫選歌**：介紹頂部列各按鈕、打開曲庫在 `taeyang-nun-ko-ib` 與 `adele-someone-like-you` 間切換、收折曲目列釋放垂直空間。
2. **如何把新歌加入曲庫**：拖曳音檔或貼上 YouTube 網址、用白話解說「完整原曲鋼琴 vs 伴奏＋旋律」與 3 種聲音分離選項、說明佇列進度檢視（不實際送出）。
3. **挑選適合自己的難度、調性與指法**：逐一示範 5 種難度差異、白鍵 (C/Am) 的意義與指法 1–5 開關。
4. **客製化練琴畫面**：切換 3 種版面（純曲譜／曲譜+鋼琴／純鋼琴）、拖曳分隔線調整比例、亮／暗主題、縮放與自動捲動、音條／琴鍵標示（數字 1-7 / 英文 C-B / 指法 1-5）。
5. **分軌混音與降速練琴**：操作播放／暫停／停止與時間軸、快捷鍵 `Space`／`Esc`、調整速度 `0.6x–1.0x`、實聽常用播放模式與展開「🎚 滑桿」微調 3 軌音量。
6. **加上歌詞與雙語 KTV 字幕**：打開歌詞編輯器（貼文字或 `.lrc`、選擇雙語模式與語言）、調整 KTV 字幕大小、點擊譜面歌詞開啟氣泡框示範改字／鎖定／左右移格概念。
7. **下載 PDF/MIDI 與進階驗證工具**：切換「PDF 預覽」、展開「⬇ 下載檔案」、展開「🛠 驗證對照」說明左右耳對照試聽，最後指向右上角 `📖 使用說明`。

### 5.6 詳細使用者說明書與雙軌輸出（`screenshots.py`、`manual_builder.py`）

- **自動化標註截圖**：約 12–14 張高畫質 PNG，由 Playwright 拍出後以 Pillow 疊加一致風格的圓形編號徽章（`① ② ③`）與高亮框，涵蓋所有關鍵操作畫面。
- **9 章白話繁體中文架構（`manual_content.yaml`）**：
  1. 快速開始：3 分鐘彈第一首歌
  2. 主畫面各區全圖解
  3. 曲庫管理與加入新歌（音檔／YouTube、分離方式白話對照）
  4. 難度、白鍵轉調 (C/Am) 與指法詳解（含選用建議表）
  5. 畫面配置、樂譜主題與瀑布流設定
  6. 分軌混音、慢速練習與練琴秘訣
  7. 歌詞對齊與雙語 KTV 字幕微調
  8. 預覽、下載檔案與左右耳驗證對照
  9. 快捷鍵一覽與常見問題 FAQ
- **三格式輸出**：
  1. **網頁內建 `/guide/`**：`Docs/guide/index.html`＋側邊章節目錄＋內嵌兩支 `<video controls>`＋截圖點擊放大燈箱＋PDF／離線 HTML 下載鈕（若 MP4/PDF 尚未建置，前端與伺服器自動隱藏缺檔的播放器／下載按鈕）。
  2. **可列印＆傳 LINE 的 PDF（主要外傳格式）**：`Docs/guide/PianoStudio-User-Guide.pdf`（專為 A4 閱讀與列印最佳化的淺色樣式，內嵌截圖縮至 ~1280px 並壓縮以控制檔大小；由 Playwright `page.pdf(format="A4", print_background=True, display_header_footer=False)` 產出，避免 Edge CLI 多出網址與日期頁首頁尾）。
  3. **離線單檔 HTML（電腦備存）**：`Docs/guide/PianoStudio-User-Guide.html`（截圖縮圖壓縮後轉 base64 內嵌；影片區塊改放封面縮圖與說明卡，避免單獨打開時出現無法播放的 `<video>` 框）。

### 5.7 Web UI 最小化整合（`pianosheet/ui.py` & `pianosheet/ui_static/index.html`）

- **`index.html`**：於 `.topbar-actions` 新增：
  ```html
  <a id="open-guide-btn" class="btn btn-ghost small" href="/guide" target="_blank" rel="noopener">📖 使用說明</a>
  ```
- **`pianosheet/ui.py`**：
  - `create_app(...)` 新增選用參數 `guide_root: Path | None = None`（預設指向 `REPO_ROOT / "Docs" / "guide"`）。
  - `MIME_OVERRIDES` 補齊 `.mp4`（`video/mp4`）、`.vtt`（`text/vtt; charset=utf-8`）、`.srt`（`text/plain; charset=utf-8`）。
  - 新增路由：
    - `GET /guide` → `302` 導向 `/guide/`（確保頁面內相對路徑如 `screenshots/x.png` 正確解析）。
    - `GET|HEAD /guide/` → 回傳 `Docs/guide/index.html`（若尚未建置則回傳友善繁中提示頁，說明執行建置指令即可啟用）。
    - `GET|HEAD /guide/<subpath>` → 嚴格防止路徑穿越（阻擋 `..`、`%2e%2e`、反斜線 `\` 與逃逸 `guide_root`），並複用 `_serve_file` 支援 HTTP `Range` `206 Partial Content`。
- **測試（`pianosheet/selftest_ui.py`）**：新增單元測試驗證：
  - 首頁包含 `open-guide-btn` 與 `/guide` 連結。
  - `GET /guide` 回傳 `302` 且 `Location: /guide/`；`/guide/` 在尚無建置檔時回傳提示頁、有建置檔時正確回傳 HTML。
  - `/guide/<asset>` 正確服務 PNG/MP4（含 `HEAD`），且 MP4 支援 `Range: bytes=0-9` 回傳 `206`。
  - 路徑穿越請求（含未正規化的 `%2e%2e` 與反斜線 `..\`）回傳 `400` 或 `404`。

---

## 6. Builder-Check Resolutions (Calls Made)

針對 builder check 與獨立審查提出的實作細節，已依專案慣例與使用者決策寫入本規格（請審閱時一併確認）：
1. **輸出路徑大小寫與 Git 追蹤**：沿用專案既有的大寫 `Docs/guide/`（與 `Docs/` 一致，避免 Windows NTFS 與 Git 大小寫衝突）；`Docs/guide/` 下所有建置產物（`index.html`、`screenshots/`、`*.mp4`、`*.pdf`、`*.srt`、`PianoStudio-User-Guide.html`）皆列入 `.gitignore`，只版控 `tools/guide_builder/` 原始腳本、`manual_content.yaml` 與樣板，避免重拍截圖造成 Git 歷史膨脹。
2. **錄音前先行驗證策略**：`tools/guide_builder/voice_sample/` 尚未建立前，實作計畫先以 `--tts edge`（`zh-TW-HsiaoChenNeural`，需連網）跑通並驗證全套管線（含兩支可用暫定 MP4 與三格式手冊）；等作者放進錄音並試聽核准 `--preview-voice` 後，再以 `--tts clone`（完全離線）重跑換回本人聲音。
3. **LINE 外傳與離線單檔 HTML 影片區塊**：傳 LINE 以壓縮圖片後的 **PDF** 為主、教學影片控制在 `≤ 4:45`；`PianoStudio-User-Guide.html`（及列印 PDF）將 `<video>` 改為靜態封面縮圖＋文字指引卡（提醒讀者搭配同傳的 MP4 檔或回網頁版 `/guide/` 播放），確保不會出現壞掉的播放器。

---

## 7. What's Left to the Builder

- `/guide` 閱讀頁與列印 PDF 樣式的細部 CSS 排版、響應式寬度與燈箱互動細節。
- `overlay.js` 游標移動緩動曲線、高亮框邊距與 Pillow 編號徽章的精確座標與字型大小。
- 依據 6 場景與 7 章節分鏡撰寫完整的逐句繁中口白（親切白話風格），並在試聽 TTS 後微調句間停頓時間。
- `tools/guide_builder/cli.py` 的精確命令列旗標設計與單場重跑流程。
- 視覺與聽覺抽驗：檢查產出截圖、PDF 頁面、兩支影片的關鍵幀（確認字幕未遮擋琴鍵高亮）與真實混音閃避是否自然。
