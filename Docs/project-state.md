# PianoSheet 專案狀態(Session 交接記錄)

> 最後更新:2027-01-01(**新增互動「數字簡譜 (Jianpu)」渲染引擎與列印、修復中文/日文/英文歌詞在 `.venv` 靜默退回 `"a"` 錯位、UI 瘦身改版與播放接續/單手切換/音量對齊修復＋2026-12-31 程式碼審查修復全數驗證並推至 `origin/main`**)
> 專案目標、驗收記錄、路線图見 [README](../README.md)(權威文件);本檔只記「接手一個新 session 需要知道的事」。

## 現位置

- **Git 狀態(2027-01-01)**:已推至 `origin/main`（涵蓋 2026-12-31 程式碼審查修復與 2027-01-01 數字簡譜／歌詞對齊／UI 改版與播放體驗修復）。
- **數字簡譜、歌詞對齊與 UI／播放體驗升級(2027-01-01)**:
  - **互動數字簡譜 (`pianosheet/ui_static/jianpu_renderer.js`)**：新增零依賴 UMD 簡譜解析與 SVG 渲染引擎（支援 1 行主旋律譜、2 行大括號鋼琴譜含同聲部多音疊排與跨聲部對齊、3 行彈唱總譜），支援首調 (`1=主音`)／固定調 (`1=C`) 切換、高低八度點、按拍分組連續減時線、延音線、連音線、倚音、三連音、和弦、歌詞（含 `ps-lyric-cue-`）、指法、淺／深色原生配色、跟譜游標與瞬間跳轉定位、點小節跳轉／A–B 循環（`practice_tools.js` `getCustomMeasureBoxes`）、以及 `@media print` 列印／存 PDF。已加入 `pianosheet/ui.py` `STATIC_ALLOWED_FILES`，並新增 `tools/pwa_builder/test_jianpu_renderer.js` 與 `selftest_ui` 測試 26。
  - **歌詞對齊根因修復 (`lyrics_align.py` + `lyrics_worker.py`)**：修復主環境 `.venv` 缺 `pypinyin`/`pykakasi`/`pyphen` 導致中文字全部退回 `align_token="a"`、MMS_FA 段落錯亂的根本問題；改由 `lyrics_align.py` 傳遞 `raw_text`/`source_format`/`bilingual_mode` 至 `.venv-lyrics`，由 `lyrics_worker._retokenize_stanzas_from_request()` 在 `.venv-lyrics` 內以真實拼音／假名／音節重新分詞（並保留 legacy fallback）。實曲《我愛的是愛我的你》重跑 10/10 段落依序對齊（0 unmatched、0 bad_a），新增 `selftest_lyrics` 測試 12（12/12 PASS）。
  - **UI 命名、瘦身排版與播放體驗修復 (`index.html` / `style.css` / `app.js` / `piano_roll.js` / `piano_sampler.js`)**：
    - 命名統一：「主旋律簡譜」→「主旋律譜」、「去鋼琴練琴」→「去鋼琴聲」、「唱歌去人聲」→「去人聲」、「合成琴譜」→「合成音色」、「白鍵 (C/Am)」→「自動移調」。
    - 難度分頁過濾與精簡：`鋼琴譜` 顯示 `入門 / 普通 / 原汁原味`（由淺入深）；`鋼琴獨奏譜` 精簡為 3 階 `入門 / 標準 / 進階`（移除 `solo_beginner` 介面按鈕並自動遷移舊偏好）；`彈唱總譜` 與 `主旋律譜` 隱藏難度列。
    - 介面瘦身改版：將 `五線譜 / 數字簡譜 / PDF` 移至上排譜別旁、`驗證對照` 收進 `⋯`、低頻顯示設定收進 `⚙ 顯示設定 ▾` 彈窗、未接 USB-MIDI 自動隱藏模式選單、曲庫未勾選時 `QR 傳送到 iPad (0)` 停用。
    - 播放與跟練修復：①手動切換原曲分軌 ↔ 合成音色與切換難度／調性／譜別時自動保留拍子位置 `wn` 無縫接續播放；②`主旋律譜`＋`合成音色` 改走 `pianoSampler` 只播單行主旋律（不播 3 行伴奏）；③修復快速連切 `雙手 / 只聽左手 / 只聽右手` 的 `audioPiano` 非同步 `pause`/`play`/`AbortError` 競態卡死；④`piano_sampler.js` `masterGain` 由 `0.85` 調為 `0.38` 對齊 `piano.wav` 響度；⑤單手跟練時靜音手按鍵與擊鍵光暈不再變色；⑥五線譜 ↔ 數字簡譜切換改為瞬間定位捲動。
  - **驗證**：`test_jianpu_renderer.js` / `test_piano_roll.js` / `test_piano_sampler.js` / `test_practice_tools.js` / `test_midi_practice.js` 全過、`selftest_lyrics` 12/12 PASS、`selftest_ui` 26/26 PASS、`build_pwa.py --verify` PASS。
- **程式碼審查與安全／穩定性修復(2026-12-31)**：完成唯讀審查報告 `Docs/code-review-2026-12-31.md`，並同步修復路徑越界防護、PWA builder 刪除 guard、MIDI round-trip 判定、Track B leadsheet staff 標記、resume 快取驗證、離線曲包 XSS 與 LAN Host header 防護等項目。
- **USB-MIDI Wait/Follow 單手狀態同步加固(2026-12-31)**:
  - 已排查 iPad PWA 回報「Wait Mode + 只聽左/右手仍需按雙手」:實測 `G-DRAGON_-_Untitled_9kaCAbIXuyg.pianosheet.zip` 內全部鋼琴譜皆為標準雙譜表(`canSplitHands === true`),且 `midi_practice.js` 的 `buildPracticeSteps` / `createWaitEngine` 單手過濾邏輯正常。
  - 補上 `pianosheet/ui_static/app.js` 狀態同步缺口:新增 `midiEngineConfigKey` + `getMidiEngineConfigKey()` + `ensureMidiPracticeEnginesSynced()`(涵蓋 `currentXmlKey` / `handPracticeMode` / `canUseSingleHandSplit()` / `getActiveBpm()`),於 `setMidiPracticeMode`、`prepareActiveTransportForCountIn`、`playActiveTransport` 確保引擎設定一致;在 `syncHandPracticeUi`、`stemPresets` 點擊與 `audioPiano` `play` 事件強制退回 `"both"` 時補呼叫 `rebuildMidiPracticeEngines()`;在 `setHandPracticeMode` 的 `stems` 分支納入 `waitPlaying` 並先呼叫 `stopMidiWait(false)`。
  - 驗證:`node --check pianosheet\ui_static\app.js` 通過、`test_midi_practice.js` PASS、`selftest_ui` 25/25 PASS。待重新建置/更新 iPad PWA 後實機複測(若仍復現,需確認黃點亮燈手別、版本/按鈕狀態與有無伴奏聲)。
- **Route A + Route B 最新狀態(2026-12-29)**:
  - **Route A 獨奏鋼琴編曲引擎(`2cfc1eb`)**:零新模型雙軌融合(Track A + Track B)+ 多層規則式獨奏編曲(`solo_standard`、`solo_concert`),修復所有 `solo_*` 前奏/間奏空白小節、快取版本控制、Fail-Closed staging 原子發布、錨點鎖定歌詞注入、`score_assets.py` 統一歌詞 PDF 快取指紋、`song_pack.py` 預熱驗證與雙軌 `variant_solo` Web UI 路由。新增 `pianosheet/solo_features.py`、`solo_arrange.py`、`solo_metrics.py`、`selftest_solo.py`(13/13 PASS)。5 首實曲 11 個 variant 零 fallback、4 項 Hard Gates 全過。
  - **Route B Track A 轉錄與雕刻升級(`2e8c7a1`)**:新增 `pianosheet/piano_denoise.py`(諧波+節拍感知 Ghost-Note Denoiser、主旋律/經過音豁免;合成 GT `P=1.00 / R=1.00 / FDR=0.000`)、`pianosheet/engrave_markup.py`(踏板正規化、力度推導、單一 `<part>` `<staff>2</staff>` `<pedal>` XML 游標注入、CC64 MIDI 注入、`verify_route_b_xml_integrity`),升級 `common.py`(`ScoreNote` 精確 `Fraction` 屬性與滾奏/三連音欄位)、`arrange.py`(`check_playability` 精確 `Fraction` 區間)、`piano_quantize.py`(多線索 `6/8`、速度正規化滾奏折疊、拍內局部三連音與跨拍保護)、`hand_split.py`(exact-`Fraction` Bounded-Beam Search 持續音記憶、滾奏同聲部與單音清除、三連音凍結)、`engrave.py`(全程 `Fraction` 雕刻、`<arpeggiate>`、`<dynamics>`、staff-aware 多速度 `verify_roundtrip`)、`track_a.py`(`TRACK_A_ALGO_VERSION = 2`、`--min-velocity` 預設 `None`)、`selftest_route_b.py`。5/5 首實曲 Track A 基準全部 `viol=0, rt=True, xml_ok=True, warns=0`(`trimmed_cross`: Adele 26→0、G-Dragon 8→0、Good_Without 2→0、Taeyang 12→0)。
  - **Route B 接入 `simplify.py`(`8f460af`)**:於 `engrave_markup.py` 新增 `derive_chord_pedal_events`;升級 `SOLO_ALGO_VERSION = 3`、`ACCOMP_ALGO_VERSION = 2`(舊快取自動失效重算)。`original`/`accomp_*` 接入 denoiser、多線索 `6/8` 與 Bounded-Beam 分手(`original` 另含滾奏/三連音/CC64 `<pedal>`/力度記號);`solo_*` 的 `track_a_hand` 接入 denoiser 與 Bounded-Beam 分手(維持純 16 分網格確保 `solo_arrange.py`/`lyrics_xml.py` 相容),`solo_standard`/`solo_concert` 自動注入和弦換踏板 `<pedal>`(`staff=2`)+ CC64 MIDI 與段落/力度 `<dynamics>`(`solo_novice`/`solo_beginner` 維持零踏板)。
  - **目前驗證基線**:8/8 套自測全過(`selftest_route_b` 21/21、`selftest_a`、`selftest`、`selftest_simplify` 8/8、`selftest_solo` 13/13、`selftest_lyrics` 11/11、`selftest_pack` 16/16、`selftest_ui`);`adele-someone-like-you` 與 `rihanna-stay` 的 `solo_standard`/`solo_concert` 實曲驗證全數零 fallback、零 `MusicXMLWarning`、Hard Gates 全過;PDF 視覺抽檢確認 `Ped.` 踏板線、`<mp>` 力度與 `<arpeggiate>` 記號清晰無重疊。
  - **已知非阻斷項目**:①`hand_split.py`(912L)與 `engrave.py`(1031L)超過 800L 軟上限(展開格式化所致),待後續有需要再拆分;②`music21 10.5.2` 讀取含 `<pedal type="change"/>` 的 MusicXML 時會發出已知警告 `'Could not import pedal: Error in getting PedalMark'`,已單獨歸類於 `known_pedal_warnings`(其餘未知警告仍嚴格判 fail)。
- **階段 0 完成**:`stage0_analyze.py`(BTC 和弦 + Beat This 節拍 → JSON)+ `stage0_render.py`(JSON → MIDI/WAV 聽驗;stabs/半速/持續三种織度),7 首真实歌曲交叉驗證過。
- 正式驗收記錄(三層交叉驗證方法、7 首符合率表、Adele m3 案例研究、階段 1 設計輸入)在 README「階段 0 驗收記錄」章节,已經獨立 subagent read-back 驗證(5/5 PASS)。
- **階段 1 完成(2026-12-24)**——評估回路建成＋和弦平滑落地(RWC majmin 82.78%、獨立驗收 7/7 PASS)＋**B2012 里程碑收口**:89 首四批＋聚合＋audit＋**獨立驗收 10/10 PASS**(WCSR 獨立重算 max|Δ|=0.0000pp、corpus 全量重跑 byte-identical、89 列 master table 對帳 0 mismatch)。**主口徑(去重 84 曲):逐曲均值 78.11 / corpus WCSR 78.15——分數級達標;逐曲 ≥75 比例 73.81% 未達(−1.19pp)、排除 8 例外後兩套比例口徑皆達標(80.25/81.58%)**。Power chord audit:不成立(89 首 GT 零裸五度;2,906 個 `:5` 為全 890 曲口徑、源 `research\stage1-billboard-eval.md` L345,純口徑差異非矛盾)。下一站:**階段 2 伴奏實現 v1**(規則式 voicing → MIDI → music21 → 譜 PDF;前端用 A2 平滑路徑)。細節見「已完成 15」、README「階段 1 驗收記錄」與 `results\b2012-full\aggregation-report.md`。使用者三項決定見下方「階段 1 決定」。
- **階段 2 v1 完成(2026-12-25)**:伴奏實現 v1——`stage2_arrange.py` + 8 個 domain 模組(9 檔 1534 行、每檔 <800;拆分重構見「已完成 16」):A2 JSON → 小節 → voicing(可彈性約束+DP)→ pattern(stab/arp)→ music21 大譜表 → MIDI/MusicXML/PDF(MuseScore 4.7.8,winget 裝)+ proofread.md + arrangement.json。10 首里程碑(熟悉 7 首 A2 平滑補跑 recon 7/7 + RWC P041/P062/P079)產物 `results\stage2-v1\`(+ `results\stage2-v1-arp\`)。**獨立驗收 12/12 PASS**(fresh context 一切實測:self-test 9/9、violations=0、round-trip、确定性 3-run、凍結 522 檔零差異+mtime 补查、突變 teeth 复验、rihanna 全量 128 slices 音樂抽验)。設計規格 `Docs\design-stage2-accompaniment.md`(music21 10 API 陷阱 5 條 + 非确定性範圍 1 條,§8.1)。細節見「已完成 16」、README「階段 2 驗收記錄」。
- **階段 3 進行中(2026-12-25 收工時點)**:旋律抽取 + lead sheet——設計定稿(獨立 read-back 驗收 7/7 PASS)＋spike 4/4 PASS＋選參 P1 定案＋核心管線實作完成(**5/5 首** `results\stage3-v1\`、self-test 9/9、violations=0、确定性重跑 byte-identical)＋**A/B 實跑完成(5/5、`results\stage3-v1-ab\ab-report.md`)**。**未完成**:Adele 流傳谱對照、獨立驗收、收口——交接細節見「進行中」。
- (歷史註記)階段 3 收工時點原非 git repo;現已初始化 Git 並完成 v2 雙軌 + UI + Route A + Route B 整合,以本檔上方「現位置」為準。

## 環境陷阱(已解决,别再踩)

- venv:`D:\Code\PianoSheet\.venv`(Python 3.11,uv 建);系統 Python 3.14 没裝依賴,跑任何腳本都用 venv python(`.\.venv\Scripts\python.exe`)。
- torch 2.11.0+**cu128**(RTX 5070 Ti Blackwell sm_120,預設 index 裝了不能用);numpy 钉 <2(basic-pitch 的 tensorflow 2.14 與 numpy 2.x 不相容)。
- **transformers 5.x 的 `AutoModel.from_pretrained` 會靜默丢弃 custom kwargs**(`large_voca` 没被轉發給 trust_remote_code 的 from_pretrained,大小词彙輸出 byte-identical,旗标形同 no-op)→ 已改為從 snapshot 直接 import `modeling_btc.BTCForChordRecognition`,`--majmin` 實測生效。将来換任何 HF custom model 都要警覺這個坑。
- Beat This:import 名是 `beat_this`;`File2Beats(checkpoint_path="final0", device="cuda", dbn=False)`,checkpoint(~78MB)自動下載快取。BTC 輸出 Harte 記法,"N" = 無和弦。
- PowerShell 不展開 native command 的 wildcard → 兩個 CLI 内部自己展開 glob/目錄。
- 主控台 cp950 會炸 Unicode → 腳本開頭 `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`。
- **階段 3 新增(2026-12-25)**:①**demucs 推理带随机 time-shift**(`apply.py:245` random.randint、默认 shifts=1)→ 不播種同曲每次 stem 不同;`stage3_separate.py` 已加 `DEMUCS_RANDOM_SEED=0` local 播種錨(不改 demucs 参数;证据鏈 `C:\Temp\opencode\stage3-impl\report-stage3-impl.md` ④)。②SheetSage2 = **独立 venv** `.venv-sheetsage2`(torch 2.8.0+**cu128**、sm_120 已驗證;官方 quickstart 的 cu126 **禁用**、会弄壞 5070 Ti);subprocess 跑 infer.py 必設 `PYTHONUTF8=1`+`PYTHONIOENCODING=utf-8`(cp950 会炸 emoji warning)。③music21 新陷阱三條:MetronomeMark 掛 Part/Score 層会被 MusicXML **無聲丢**(必须 `measure.insert(0, mm)`);`write('musicxml')` 不帶 `fp` 会寫到 CWD;ChordSymbol 会洩漏進 MIDI(10.5.2 bug)→ MIDI 寫純旋律线、MusicXML/PDF 保留 `<harmony>`。④`~\.cache\torch\hub\checkpoints\model.pt`(1.26GB)**不是 demucs**(實測 MERT-v1-330M 系、來源不明)——不刪不动、刪除需授權。

## 關鍵發現速查(完整表格與論述在 README 驗收記錄)

- 7 首根音符合率:Rihanna 89% / Adele 87% / Beethoven Op.101 mvt1 81% / Carefree 78% / mvt2 76% / Sneaky Snitch 60% / Heartbreaking 46%。
- **Adele m3 案例**(detection vs inference 活教材):錄音實際是 F♯5(開放五度、無三度);BTC 輸出 F# 是「没有證據的推測」;單一譜不是 ground truth(12 個譜源交叉比對,零家寫 F# 大調)。→ 偵測/推測分層 + 信心標記(`inferred`)是核心設計原則。
- **OOD**:稀疏獨奏鋼琴/拨弦織度(Heartbreaking、Sneaky Snitch)BTC 失败 → 定位為壓力測試素材;主要驗收用和聲清晰的 pop。
- **beat 層級/相位**:Adele 136 = 譜標 67 的兩倍(锁到八分音符 arpeggio pulse)、Op.101 mvt1 83 ≈ 161÷2(半速)、Carefree tempo 吻合但 beat 相位一致率僅 18% → 階段 1 需要 pulse 層級選擇 + 相位對齊,不能盲信單一 tracker。
- 其他已知:轉位看不出来(C♯m/G♯ 只給根音位置)→ 階段 2 voicing;BTC 邊界可落後實际和弦變更 ~1s → beat snapping;flicker 碎片 → HMM/Viterbi 平滑。

## 工具与素材

- `tools\`:`diagnose.py` = librosa 獨立交叉驗證(tempo 比、beat 一致率、chroma 三和弦模板根音/性質符合率),**階段 1 評估回路的雏形**,從專案根目錄跑、吃 `results\*.json` 當參數;`adele_fft_check.py` / `adele_score_check.py` = m3 裁決手法(高解析 FFT 頻帶能量、逐小節 chroma)。
- `audio\`:測試曲 + `licenses.md`(MacLeod CC BY 4.0、Beethoven PD;rihanna/adele 是使用者自帶档,未列入)。
- `results\`:7 首 JSON+MIDI+WAV(Adele 另有 `-halftime`/`-sustain` 織度变体)。
- `research\accompaniment-chord-survey.md`:主參考(階段細目約 L415–447、工具 A.5 約 L80+、管線 E.3 約 L311+、已知缺口 J 章)。

## 階段 1 決定(2026-12-22,使用者拍板)

- **授權性質＝個人、非商業** → RWC-Pop(CC BY-NC 4.0)等 NC 資料集可用;專案文件應標明非商業。
- **評估回路順序＝先 RWC-Pop**(唯一「音檔＋GT 皆合法公開」:master 級音訊、GT 對應 N###↔RWC_P### 已實測吻合、版本固定、零音訊取得歧義)→ 再 B2012。
- **B2012 音訊路線＝YouTube rip**(使用者接受 ToS/copyright 灰色風險,供個人研究);版本對應一律過報告 §2.8 五步驗證(時長＋A4 指紋＋chroma 相关),客觀数据、不用耳朵。
- **預設政策(未反駁即照做,可改)**:B2012 先做 89 首高信心子集(MIREX 時長＝標注時長);漂移曲(候選比標注短)採「重疊區計分＋標記」不直接排除;加 power chord 歧義類 audit(`:5`/`:1/1` 區間的 root 正確率,標準 MIREX 分數外另報——標準 maj-min 會把全部 2,906 個 `:5` events 排除、測不到 stage 0 F♯5 案例的教訓)(audit 已執行:89 首高信心子集 GT 零裸五度記法、假設判定不成立——見「已完成 14–15」);B2013 僅文獻對比、不本地重現(音檔 never released);Isophonics 暫緩(音檔合法取得難)。

## 階段 3 決定(2026-12-25,使用者拍板)

- **工具链**＝一次做齊:核心管線(Demucs vocals→Basic Pitch)＋ SheetSage2 A/B 同期完成(survey 里程碑原口徑)。
- **測試曲**＝5 首:RWC P041/P062/P079(階段 2 原班)＋ Adele/Rihanna(A2 JSON 已存在、直接复用)。
- **評估**＝三層客觀(使用者音痴、不用耳朵):①自我一致性/round-trip ②Adele 流傳谱對照(相對参考、**無硬 gate**、<50% 异常調查)③SheetSage2 A/B(「一致性、非正確率」口徑)。
- **預設(未反駁即照做)**:不做 lyrics;lead sheet＝旋律單譜＋和弦符號叠譜上(商業参照形态)、輸出 MusicXML＋PDF＋MIDI。
- **對照谱 reference**:預設只用免費源(MuseScore.com 使用者譜 MusicXML 首選;可能遇登入關卡→找使用者);Musicnotes 官方譜 $4.99 **預設不買**(要買再說)。
- **選參協定**(先註冊、跑实验前钉死):BP P0/P1 兩組候選、pooled 超範圍率主指標(差距<0.3pp 取 P1)→ **P1 當選**(0.73% vs 3.32%、逐曲 5/5 方向一致);参數写死、不扫参(階段 1/2 紀律延伸)。

## 下一步(階段 2 ✅ v1 完成 2026-12-25 → 階段 3 旋律抽取 + lead sheet)

**已完成**:
1. 評分 harness `stage1_evaluate.py`(mir_eval 0.8.2;五詞彙 CSR/WCSR＋分段指標、X 排除、WCSR 加權聚合、37 項合成自我測試)——獨立驗收 **8/8 PASS**(2026-12-22):自我測試 37/0、identity 全 100%、突變測試 9 FAIL 證明測試有牙齒、890 個 GT 目錄完整(3,560 檔)、既有檔零破壞。GT:`Datasets\mcgill-billboard\`(mirex tar,CC0)。

2. RWC-Pop 評估前置**完成**(2026-12-22):MIREX GT 100 檔入 `Datasets\rwc-gt\`(harness load_lab 100/100;24405 s/13467 events/445 unique 標籤);rwc-annotations CSV 交叉驗證組 `Datasets\rwc-gt\rwc-csv\`;N###↔RWC_P### 對應 100/100 組驗證(99 組逐值吻合、N089 記法差异在 mir_eval 下等价);`tools\scan_rwc_gt.py` 五詞彙統計(majmin 排除率 7.39%、sevenths 10.11%);報告 `research\stage1-rwc-prep.md`(含 run recipe)。

3. RWC 批次 runner `stage1_rwc.py`＋JSON→.lab 轉換器 `tools\json2lab.py`——**建成＋獨立驗收全過(含突變複驗 4/4 PASS)**:前驗收唯一 FAIL(self-test WCSR 案例全等長、算術平均突變存活)已修(新增不等長 case 10s@1.0+30s@0.5→0.625、交叉验证改 runner↔harness 雙邊比對;實作公式本體正確未動),self-test 32/32 綠;複驗確認算術平均突變現在會紅(30/2、exit 1)、原檔無殘留、json2lab 回归 18/18。BTC 170 類記法結案:7 首 1205 events、74 unique 標籤、0 個被拒;純根音＝major(mir_eval 原生語意)、不需要映射表。報告 `research\stage1-rwc-runner.md`。

4. `RWC-P.zip` 下载**完成**(4,071,840,278 bytes,與 Zenodo API 預期完全一致;2026-12-22)。

5. RWC-Pop 端到端回路**完成**(2026-12-22):corpus WCSR(n=100、0 失敗、Σ24405.0s)root 82.96 / **majmin 81.46** / sevenths 68.40 / majmin_inv 75.48 / sevenths_inv 63.26;majmin 落於 Chordino 77.78 與 MuQ-BTC 86.65 之間(sanity 通過);對齊 shift=0;等音五詞彙 45/45 probe＝1.0、計分路径無字串比對;P031(32.31%)真實模型失敗、P041 最高分但 66.2% 時長被排除(單曲分數必附排除欄);產物 `results\rwc-scores\summary.json`＋`research\stage1-rwc-results.md`。

6. RWC-Pop 結果獨立驗收 **9/9 PASS**(2026-12-22):WCSR 獨立重算 max|Δ|＝0.0027pp、抽曲(P031/P041)重計分 |Δ|＝0.00000pp、排除率同数(majmin 1804.1s/7.39%)、100 曲齊 0 失敗、管線三工具未动(self-test 32/32、18/18)、GT byte-identical、P031 真實失敗確認(pred 42% minor vs GT 97% major＝系統性 maj→min 混淆＋過度分段 200 vs 119 events)、報告齐備、產物未污染。

7. **和弦平滑落地**(2026-12-23):`stage1_smooth.py`(HMM/Viterbi + beat snapping;frame posteriors 重跑 BTC 取得、p_stay=0.95 先验、Viterbi numpy 自实、recon check 證 faithfulness)＋`tools/ab_compare.py`(可重現 A/B 產生器)。RWC 三臂 A/B(A0 baseline / A1 HMM / A2 HMM+snap):**A2 majmin 82.78%(+1.32pp)**、五詞彙單調 A2≥A1≥A0、分段 −32%(17,904→12,114)、flicker 29.5%→3.9%、recon 100/100。**獨立驗收 7/7 PASS**(WCSR 逐曲重算 15 格 Δ=0、P031/P092 鏈路逐位一致、baseline/GT/冻结脚本 hash 級零改動)。产品路径定為 **A2(HMM+snap)**(beat 對齊是先验产品决策、分數為佐证;超参全程先验未扫参)。界線如實:修不了系统 maj→min 混淆(P031)、chord-dense 曲欠分段退步(P092 −5.81pp)。報告 `research\stage1-smooth-results.md`、設計 `Docs\design-stage1-smooth.md`。

8. **B2012 驗證工具修正**(2026-12-23):`tools\b2012_verify.py`(632→997 行;原檔備份 `C:\Temp\opencode\b2012-verifyfix\b2012_verify.py.bak`)步驟 3 改 **z-scored same-vs-others margin**(復現 pilot `diag_chroma2.py`:unit_rows→逐維 zscore→切半→best-shift 內積均值)、**A4 降為警告**(`compose_verified(dur_ok, chroma_ok)` 結構性排除 A4)、時長閘門採宽松 ±2s。self-test **22/22**、mutation harness **6/6 全變紅**(有牙齒:移除 z-score/margin 符號反轉/A4 重新否決/時長改 strict/弃 same floor/z 軸用錯皆紅)。pilot 5 首重驗:**0/5(raw cosine artifact)→3/5 verified＋5/5 chroma 確認同曲**(1007/1011 verified=False 係時長閘門——同曲不同剪輯长度,chroma_ok=True)。**重要自我限制**(如實寫入文件):對稱搜索下殘餘 wrong-id FPR ~12%(7/60@margin0.10)→工具定位為**前置過濾、非最終仲裁**,靠 same floor＋§2.8 步驟 4 計分兜底。 froze 檔 24 路徑 sha256 byte-identical。

9. **B2012 全量範圍錨定**(2026-12-23):高信心 **89 首**(|mirex_dur_minus_mcgill_tuning_s|≤1;pilot 5 首 1006/1007/1011/1016/1018 全在集內——1007 的 −4.72s 是 rip 時長差、非 tracklist 欄位)、**剩 84 首**、切 **4 批×21**。批次清单 `results\b2012-full\remaining-highconf-ids.txt`。

10. **B2012 batch 1 完成**(2026-12-23):21 首**全數找到/下載/驗證/計分**(0 yield-miss、0 DRM-fail)。**里程碑形态:排除 2 個已診斷例外後 19/19 majmin ≥75%、均值 86.51%**(高於 RWC A2 的 82.78;best-shift;shift0 均值 82.01 同級)。例外:**1087＝模型 OOD 失敗**(稀疏民謠織度、BTC 系統性 +1 半音;chroma 1.55/0.85 確認同曲、非版本問題)、**1071＝版本不符**(官方 upload +16.66s、margin −0.29、非標注錄音,分數不 representative)。平移:13/21 需非零平移、全 ≤1.5s、7 正/6 負**無系統性方向**(±2s 掃描必要且充分;未現 segment 對齊案例)。**z-chroma 前置過濾偏保守**:8 曲時長+A4 全過但 chroma gate 未過、其中 7/8 補計分落 74–89% range(§2.8 步驟 4 支持同曲)→ margin 阈值 0.1 或偏嚴(工具 froze、重校需授權)。報告 `results\b2012-full\batch1-report.md`、進度 `batch1-progress.json`、血統 `batch1-provenance.md`。

11. **B2012 batch 2 完成**(2026-12-24):21/21 全找到/下載/計分(第一輪 9＋第二輪補 12,零 pending、零 pipeline-fail)。**verified 8 曲:8/8 ≥75%、均值 91.23**;排除 3 個診斷版本不符(1151:−7.57s/A4+6.8Hz/margin 負;1094:同演奏證據全批最強 chroma 0.958 但 +6.73s 無一候選匹配標注剪輯/A4 差 14.5Hz;1091:margin −0.14/pred 晚 +3.8s)後 18 曲均值 81.15、12/18 ≥75%。**真實失敗**:1102/1150(同影片同 GT、48.33、+5/+7 root offset 31%→power chord 歧義線索)、1113/1123(64.49、offset 46%)、1096(71.55、funk 綿密編制)。1087 型 +1 半音轉置 OOD 本批未出現。**三個重要觀察**:①20/21 需非零平移、3 曲頂 ±2.0s 邊界(1141 真實對齊可能 >+2s)→政策定為 **±2s 主掃描＋邊界/低分曲寬掃描診斷**(主分數口徑不變);②chroma gate 保守但方向正確(正確擋下 1091/1151、也誤擋實為 90–94% 的 1141/1136/1119;same-floor 0.6 疑為主瓶頸,工具未動);③**89 首集發現 5 組同曲重複 id(GT sha256 相同,含本批 2 組)→聚合時 raw 與去重兩套口徑都要報**。range 檢查启发式(74–89%)在 batch 2 判別力下降→低于 range 曲必須逐曲診斷(版本不符/OOD/真實失敗/中等分)。報告 `batch2-report.md`、進度 `batch2-progress.json`、血統 `batch2-provenance.md`。

12. **B2012 batch 3 完成**(2026-12-24):21/21 全找到/下載/計分(verified 8＋chroma-only 3＋第二輪補 10,零 pending)。全 21 曲 best-shift 均值 75.90、≥75 共 15/21;**排除 2 首版本不符(1193 Beatles Remastered 2009 +8.15s 確認、寬掃描全平坦 ≤2.4%;1220 無官方單曲剪輯候選、chroma 0.40 弱、A4 +7.09Hz、疑似)後 19 曲均值 80.72、15/19(78.9%)≥75%**。**1227(55.22%)＝真實模型失敗但驗證全完美**(same 0.96/A4 +0.02Hz/對齊 +0.06s,三批最乾淨案例);1174(67.74)/1178(72.25)/1190(73.21)＝真實中等分(對齊正確、無轉置;+5/+7 power chord 線索跨批再現:5 曲 18–30%);1197(75.39@+2.0s)＝真實 ≥75、邊界命中保留。**重大發現:chroma gate false-block 三批最強——被擋 10 首中 8 首補計分 ≥75(80%),same-floor 0.6 確認主瓶頸**(工具 froze 未動、證據已記錄供重校決策,重校需使用者授權)。**1162＝duplicate_of 1133**(GT sha256 相同、首個跨批配對;已記錄未去重)。19/21 需非零平移、3 曲頂 +2.0s 邊界(邊界命中率跨批持續)。報告 `batch3-report.md`、進度 `batch3-progress.json`、血統 `batch3-provenance.md`。

13. **B2012 batch 4 完成(最後一批)**(2026-12-24):21/21 全找到/下載/計分(第一輪 16＋第二輪補 5,零 pending);verified 13/21(均值 80.44、8/13 ≥75)、全集均值 80.84(15/21 ≥75);**排除 1265(版本不符確認:Bobby Darin 官方 −37.40s、標注 181.2s 遠長於任何可得單曲剪輯 ~144s、寬掃描平坦 ~51%)後 20 曲均值 82.59、15/20=75.0% ≥75**。1246＝同曲輕微剪輯差異(全超 gate −7.46s 但對齊證據決定性:PC +0 93%、寬掃描尖峰 85.9@0→保留,1157 先例);1232/1247/1273/1282/1290＝真實 <75(同曲確認＋對齊正確、representative)。OOD 轉置 0(連續第二批)。**補搜尋 7 次/56 候選、2 曲奏效**(1247 in-gate fan、verified same 1.11 全批最強;1285 官方 Single Version −3.7s→86.47)。**同曲重複 id 5 組定讞(1024/1263、1113/1123、1133/1162、1102/1150、1116/1297;分數逐位 identical＝同影片同 GT、3/5 組跨批→去重須在全量層)**。Gate false-block:本批被擋 5、補計分 4 曲 ≥75(80%)、首個乾淨 true-block＝1265;**重校新證據:true-block(0.48/−0.26)與 false-block(0.55/0.57)在 same 軸重疊無乾淨 separation→單閾值 lowering 有誤放風險,需多變量或維持「gate＋§2.8 步驟 4 兜底」**。四批累計:被擋 35、≥75 共 23(65.7%)、版本不符 true-block 5。報告 `batch4-report.md`(§9＝對全量聚合的含義)、進度 `batch4-progress.json`、血統 `batch4-provenance.md`。

14. **B2012 全量聚合＋power chord audit 完成**(2026-12-24):pilot 5 首 A2 口徑補齊(發現 1007/1011 缺 score 檔、舊分數為 baseline 口徑;pilot driver 一处 scratch bug 修復)。**主口徑＝去重 84 曲(使用者拍板 2026-12-24):逐曲均值 78.11%、corpus WCSR(majmin) 78.15%——分數級達標(+3.1pp vs ≥75 線);逐曲 ≥75 比例 62/84=73.81% 未達(−1.19pp)**;shift0 对照 68.41/51.19%。敏感度:raw 89(77.91/78.03/73.03%)、排除例外 81(82.59/82.36/**80.25% 達標**)、去重＋排除 76(83.12/82.77/**81.58% 達標**)。**里程碑判定＝混合結果如實**:分數級(校準錨層級:Chordino 72.11/MuQ-BTC 79.81)達標;逐曲比例口徑主口徑下未達——22 曲 <75 中 8 曲為已診斷例外(分數不 representative)、1011 為邊界下限值(63.67%@+2.0s、寬掃描真實峰 +3.0s:83.3% 在政策窗外、三份交付物均已標記);排除例外後比例口徑兩套皆達標。與 RWC A2(82.78)差距完全由 8 曲例外貢獻。**Power chord audit 判定:不成立(for B2012)**——89 曲 GT 零 `:5`/零 `:1/1`(盲區僅 1.864s=0.0109%);+5/+7 線索主因是批次診斷用 shift0 pred 錯位偽象(best-shift 修正後 pooled 28.14→17.10%、z=8.21),殘留(1102/1150、1113/1123、1227、1273)為模型側 root 混淆、其 GT 同樣無 bare-fifth 記法;「2,906 個 `:5` events」實為全 890 曲口徑(源 `research\stage1-billboard-eval.md` L345、非 README——收口時修正誤引),驗收釐清為純口徑差異非矛盾。交付物:`aggregation-report.md`(12 節、89 曲 master table、cross-check 6/6)、`power-chord-audit.md`、`aggregate-summary.json`;去重 5 組 sha256 全數實證(progress 僅標 3/5、剔除清单以 b4§9＋實證為準:keep-first 去 1263/1123/1162/1150/1297)。

15. **B2012 獨立驗收 10/10 PASS＋里程碑收口**(2026-12-24):fresh-context 驗收(`results\b2012-full\aggregation-acceptance.md`、原始在 scratch `C:\Temp\opencode\b2012-acceptance\`)——① WCSR 獨立重算 10 曲×shift0+best max|Δ|=0.0000pp;② corpus 89 曲全量重跑:lab byte-identical、去重 78.1486/78.1132/62/84 精確重現;③ master table 89 列逐格吻合;④ 重複 5 組 GT/score 組內 identical 實證;⑤ 例外 8 曲引文存在;⑥ power chord 判定維持:全 890 `:5` 系 2,906(94 曲、3,866.8s)/`:1/1` 2,319 精確重現、89 曲子集含 '5' 的 297 標籤全為 `/5` bass 轉位、+5/+7 偽象 z=8.21 逐數重現;⑦ 4 口徑×3 指標全部精確符合;⑧ pilot 12 新檔＋13 舊檔 identical、1011 寬掃描 +3.0s=83.34%;⑨ 凍結零變動(rwc* 1,307 檔獨立補驗);⑩ 交付物齊。**非阻斷發現**:實作者 freeze_check.py L67 bug(`d.name` 缺 `results\` 前綴→rwc 快照全空、其「rwc PASS」屬 vacuous——驗收方已 independently 補驗通過;工具修正留待下個里程碑);17 鍵 PC 映射跳過 1 個 `Cb:maj`(與 audit 同慣例、數字一致);progress duplicate_of 僅標 3/5 組(實作者已披露)。**里程碑收口成立;README「階段 1 驗收記錄」已更新。**

16. **階段 2 伴奏實現 v1 完成(2026-12-25)**:使用者拍板 ①winget 裝 MuseScore 4.7.8(CLI `MuseScore4.exe -o out.pdf in.musicxml` spike PASS、converter mode 不需 GUI)②測試曲=熟悉 7 首+A2 平滑補跑+RWC P041/P062/P079。實作:`stage2_arrange.py`+8 模組——voicing engine(可彈性約束:每手 ≤5 音/span ≤12 半音/不 cross hands;voice-leading DP;先驗写死未扫参)+ stab/arp 兩音型 + music21 大譜表 → MIDI/MusicXML/PDF + proofread.md 九節 + arrangement.json(violations/fallbacks/roundtrip/lh_policy/slices/cut_points 全記帳)。**拆分重構**:初版 1424 行超 core.md 800 上限 → 9 模組每檔 <800(最大 365)、byte-identical 不变量 37 檔零差異;.musicxml/.pdf 差異經基線對照實驗钉死為工具链非确定性(music21 随机 UUID;MuseScore 時戳+XMP+字型物件輪換;**內容等價已證**——頁面流 inflate 後 byte-identical)。**獨立驗收 12/12 PASS**(fresh context):确定性 rihanna 3-run;凍結 522 檔 SHA256 零差異+未涵蓋目錄 mtime 补查零觸碰;突變 teeth 复验(改 min 間隔表→紅、還原→綠);音樂抽验 rihanna **全量 128 slices**(RH pc ⊆ 和弦音、LH 根音正確、唯一 N slice 三重記帳)。63 unique 標籤 fallback 0。mvt1 病況(beat 中位数 1、176/178 小節異常)/mvt2 2/4/heartbreaking OOD 如實記帳不修 grid。music21 10 API 陷阱 5 條 + 產出非确定性範圍 1 條入設計稿 §8.1(含 `Pitch(alter=)` 静默吞→掉半音、`note.Chord` 不存在、PartStaff 正確構造)。细节 README「階段 2 驗收記錄」。

**進行中(階段 3:旋律抽取 + lead sheet——收工時點狀態与交接)**:

- **已完成部分**:設計稿 `Docs\design-stage3-melody-leadsheet.md`(17 節、獨立 read-back 驗收 7/7 PASS、含 spike/選參/确定性錨三次回填);spike 4/4 PASS(ChordSymbol canary、demucs、BP P0/P1、SheetSage2 smoke——報告 `C:\Temp\opencode\stage3-spike\`);選參 P1 定案(`sel5\selection-report.md`);**核心管線 10 檔**(stage3_leadsheet＋common/separate/melody/quantize/keyspelling/score/pipeline/selftest/ab、2,642 行、每檔<800;self-test 9/9＋突變 teeth 2 項實演;**5/5 首產物** `results\stage3-v1\`:violations=0、round-trip 三方一致、PDF 2–4 頁、proofread 九節;确定性錨修後全鏈重跑 byte-identical);實作報告 `C:\Temp\opencode\stage3-impl\report-stage3-impl.md`(含 **13 條偏離/解讀如實**、独立驗收要逐條看)。
- **收工時未結(交接後依序)**:
  1. ~~D2 A/B 實跑~~ **✅ 完成(收工後、5/5)**:`results\stage3-v1-ab\ab-report.md`(表 A 主口徑 ref=SS2 五指標＋事件重疊、表 B 反口徑、雙均值、用時、key 附錄、口徑警告、NC 声明;產物 136 檔)。**均值(主口徑)**:VR 0.758/VFA 0.230/**RPA 0.009**/RCA 0.585/OA 0.289;事件重疊 33–60%。**關鍵發現:RPA≪RCA＝系統性八度差異**——SS2 中位音高比我們高 10–14 半音(P079/rihanna 恰差 12);我們依設計 §5.3「保留偵測八度、無修正規則」、SS2 走記譜八度(SS2 P041=64–76 與 smoke 完全一致→其推理確定性 ✓)→ **D3 Adele 對照可裁決哪邊八度与流傳谱吻合**(公開谱有八度記譜)。key 交叉訊号 **4/5 一致**(rihanna:SS2 C:major vs 我們 K-S A minor＝關係調 mode 分歧、K-S 典型案例)。途中抓到**真 bug**:stage3_ab.py 相対路徑傳 subprocess(cwd=快照目錄)→第一跑 0/5、130 檔誤寫進快照 results\ tree;修為絶対路徑＋exit code 檢查＋stderr 記帳,誤寫 tree 已刪、快照還原(刪前驗證:全在 results\ 下、mtime≥09:59、非快照原檔;還原記帳 285 檔——**驗收需复验快照完整性**);stage3_ab.py 280→459 行(<800)、接口不变、self-test 修後 9/9 綠(含 teeth:平移 300ms→OA 0.1831)。第二跑 wall 218.7s(SS2 推理 15.6–74.4s/首、父模型已 cache)。自查:核心檔 SHA256 vs 跑前基準 UNCHANGED、`results\stage3-v1\` 35 檔 IDENTICAL、主 venv 零 pip。明細:`results\stage3-v1-ab\<song_id>\ab-metrics.json`×5、log `C:\Temp\opencode\stage3-ab\`(`run.log` 失敗跑、`run2.log` 成功跑、baseline 三件)。
  2. **D3 Adele 流傳谱對照**(§16 步驟 5):reference 免費源首選 MuseScore.com 使用者譜 MusicXML(G major 節錄、**可能遇登入→找使用者**);需新增 `tools\melody_reference_check.py`(移調 unify＋pc/onset 一致率、無硬 gate、<50% 异常調查)→ `results\stage3-v1-ab\crosscheck-adele.md`。**兼裁決任務(上条八度差異)**:流傳谱的八度記譜可客觀裁決「偵測八度 vs 記譜八度」——如實報數;若坐實系統性八度偏移 → 記設計 §5.3 先驗的已知限制＋v1.1 候選(**不扫参不改先驗**)。
  3. **獨立驗收**(fresh-context、§15 九條清单;注意:①D1 如实標記「跑前 SHA256 基準未拍」→ 用 mtime 審計佐證凍結檔(D1/D2 各做一轮)②D2 快照誤寫還原事件 → **复验 `Datasets\sheetsage2\` 完整性(285 檔記帳)** ③D1 的 13 條偏離逐條看)。
  4. **收口**:README「階段 3 驗收記錄」＋本檔＋README 工具表 **SheetSage2 授權更正(碼非 MIT——YuE repo Apache-2.0、快照未另標;權重 CC BY-NC 4.0)**。
- **key 一覽**(K-S 估計、已進譜):P041 E major(与 SheetSage2 K:E 交叉吻合、margin 0.2456)、P062 D major(0.0961)、P079 C major(0.1065)、adele A major(0.0525、剛過不確定線 0.05)、rihanna A minor(0.1607)。
- **使用者待辦(非阻塞)**:目視抽验 `results\stage3-v1\` 的 lead sheet PDF(重点:和弦符號有无畫在譜上;§15.9)。

**待辦**(建議優先序):
7. **平滑产品化**:把 `stage1_smooth.py` 整合進主鏈路(stage0 → smooth → render),或讓 stage0 輸出 posteriors 供平滑复用(消除双跑 BTC);决定伴奏譜管線用哪条和弦序列。B2012 前端應先走這條。
8. **B2012 正式里程碑 ✅ 收口(2026-12-24)**:獨立驗收 10/10 PASS(見「已完成 15」);收口更新完成(README「階段 1 驗收記錄」＋本檔)。**主口徑(去重 84):逐曲均值 78.11/corpus 78.15 分數級達標;逐曲 ≥75 比例 73.81% 未達、排除例外後皆達標**——混合結果如實入檔。power chord audit:不成立(2,906 個 `:5` 為全 890 曲口徑、源 `research\stage1-billboard-eval.md` L345)。**99 漂移曲作延伸**(重疊區計分＋標記、不直接排除)——階段 2 規劃時列為延伸項。
9. **三路对比实验**(原舊待辦 7 剩餘項;demucs 已裝好):full mix / other+bass / demucs 去鼓——验证哪种音源輸入 BTC 效果最好。 exploratory、非阻塞。
10. 信心標記產品化(m3 類案例輸出「低信心/inferred」而非硬标签)——依赖偵測層證據輸出設計。
11. 小修:runner 對齊估計器等音感知(字串匹配 artifact、不影響分數;修法記錄於 baseline 報告 §11)。需另行授權(语义变更)。
12. **階段 2 未來小修(低風險、未做)**:①`source_json` 正規化為 resolved 路徑(arrangement.json/proofread 的 byte-identical 現依赖呼叫路徑寫法一致,`stage2_pipeline.py:169`);②arrangement.json `pdf` 欄補 pages(頁物件計數;驗收自計 1–7 頁達標);③>50 行函式 6 個+巢狀 ≥4 層 11 個列級未動(`stage2_pipeline.arrange_song` 166 行等,I/O 交錯/参数串接深、风险重構);④凍結快照納入全部既有 results 目錄(本次 b2012*、_smoke、rwc-pred 等漏 hash 涵蓋 → 2026-12-25 mtime 补查零觸碰、缺口已閉)。
13. **stage1_smooth `--only` 支援非 RWC stem**(CLI 擴充、语义变更需另行授權——階段 2 以 scratch wrapper monkey-patch `normalize_song_id` 過、冻结檔零更動)。
14. **Beethoven mvt1 型 grid 病況修復**(半速锁定、輸入小節 beat 中位数 1、176/178 小節異常——pulse 層級選擇,屬階段 1 產品路徑問題;階段 2 如實記帳未修 grid)。

里程碑:Billboard 2012 子集 MajMin ≥ 75% + 可重現的評估腳本——**✅ 收口(2026-12-24、獨立驗收 10/10 PASS)**:評估腳本✅、和弦平滑✅(RWC majmin 81.46→**82.78**)、B2012 驗證工具✅(z-scored margin)、全量 89 首✅(**主口徑去重 84:逐曲均值 78.11/corpus 78.15 分數級達標;逐曲比例 73.81% 未達、排除 8 例外後皆達標(80.25/81.58%)**;power chord audit:不成立)。階段 2 伴奏實現 v1——**✅ v1 完成(2026-12-25、獨立驗收 12/12 PASS)**:10 首里程碑(熟悉 7+RWC 3)端到端 JSON→譜 PDF+人工校訂清单、voicing engine(可彈性約束+DP)、9 模組 <800 行、見「已完成 16」。階段 3 旋律抽取 + lead sheet——**進行中(2026-12-25 收工)**:設計定稿＋spike 4/4＋選參 P1＋核心管線 5/5 首完成＋**A/B 5/5 完成(ab-report.md;關鍵發現:RPA≪RCA 系統性八度差異、key 交叉 4/5)**;對照/獨立驗收/收口未結——交接見「進行中」。

**注意**:使用者自述音痴——和弦正確性靠客觀数据判断,别推進耳朵驗收(2026-12-21 已明确跳过最後 WAV 听验,不是阻塞項)。