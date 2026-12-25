# 階段 3 設計規格:旋律抽取 + lead sheet(Demucs → Basic Pitch → 量化/拼譜 → music21 → 譜;SheetSage2 A/B)

> 日期:2026-12-25|狀態:**設計稿(待使用者确认后實作)**
> 上游:README 路線图階段 3;`research/accompaniment-chord-survey.md` B 章(旋律抽取)、C 章(lead sheet/胶水層)、G.2/G.4(分層原則)、I 章階段 3 里程碑(L432–435);階段 2 設計稿(刻譜鏈/記帳慣例复用)。
> 工具可行性實據:`C:\Temp\opencode\stage3-research\tools-feasibility.md`(2026-12-25 研究報告,含全部來源 URL 與「查不到」清單;本稿引用記為「研究 §n」)。
> 實作檔:`stage3_leadsheet.py` + 8 模組 + `stage3_ab.py`(新檔;**不得修改任何既有管線檔**,紅線見 §13)。

## 1. 目標與動機

把「任意歌」的**旋律**從音訊抽出來,與既有的 A2 和弦序列組裝成 **lead sheet**(旋律單譜＋和弦符號):
**MIDI + MusicXML + PDF + melody.json + 人工校訂清单**,並與 SheetSage2 的輸出做 A/B 對比。

定位(survey G.2,L383–384):旋律抽取＝**偵測層**(困難來自複音與非和弦音,不是「無正解」);
lead sheet＝偵測＋編排——「用哪個八度記、怎麼拼譜(spelling)」是**推測**。
因此本工遵守 G.4 原則(L398–401):譜上每個音符/和弦符號可追溯 `detected` 或 `inferred`(§7.3;
survey L329 只對和弦定義過 source 接口,**音符級標記由本規格定義**)。

**里程碑**(survey I 章 L432–435):「音訊→lead sheet(旋律＋和弦)」輸出,並與 SheetSage2 的輸出做 A/B。

**使用者決定(2026-12-25 拍板)**:
1. 工具鏈＝**一次做齊**:核心管線(Demucs vocals → Basic Pitch)＋ SheetSage2 A/B 同期完成。
2. 測試曲＝**5 首**:RWC P041/P062/P079(階段 2 原班)＋ Adele/Rihanna(全曲、有流傳谱可對照)。
3. 評估＝**三層客觀評估**:①自我一致性/round-trip ②流傳谱對照抽验(Adele)③SheetSage2 A/B 相對對比(§10)。

**預設(未反駁即照做,可改)**:
- **不做 lyrics** align——survey 對本專案無 lyrics 規劃(研究輸入報告 §1.6 確認);列未來工作(§17)。
- lead sheet 形态＝**旋律單譜＋和弦符號叠譜上**(survey L308 商業參照形态)。

**不做**(明確排除):lyrics、旋律絕對 GT(本地無來源,§17)、器樂曲支援(只設 no-vocal gate 警告)、
可编辑 UI、WAV 預渲染(使用者音痴、不以耳朵驗收)、和弦側 A/B(stage1 已有獨立評估回路,A/B 只比旋律)。

## 2. 輸入 / 輸出

### 輸入(2026-12-25 實測存在)

A2 平滑 JSON(schema 同 stage0 + `smoothing` 區塊;與階段 2 同源——`design-stage2` §2 定案「和弦序列輸入 = A2 smooth-snap JSON」):

| song_id | JSON | 音檔 |
|---|---|---|
| RWC_P041 | `results\rwc-smooth-snap\RWC_P041.json` | `Datasets\rwc\RWC-P\RWC_P041.wav` |
| RWC_P062 | `results\rwc-smooth-snap\RWC_P062.json` | `Datasets\rwc\RWC-P\RWC_P062.wav` |
| RWC_P079 | `results\rwc-smooth-snap\RWC_P079.json` | `Datasets\rwc\RWC-P\RWC_P079.wav` |
| adele-someone-like-you | `results\test-smooth-snap\adele-someone-like-you.json` | `audio\adele-someone-like-you.mp3` |
| rihanna-stay | `results\test-smooth-snap\rihanna-stay.json` | `audio\rihanna-stay.mp3` |

用到的欄位:`chords`(start/end/chord)、`beats`、`downbeats`、`tempo_bpm_estimate`、`n_measures`、`smoothing`(校訂清单引用)。

### 輸出

```
results\stage3-v1\<song_id>\
    vocals.wav                    # Demucs vocals stem(44.1kHz;唯一保留的 stem,§4)
    melody.json                   # note events + 參數 + 來源(§5.4 schema)
    <song_id>.leadsheet.mid       # music21 匯出(量化網格時值,§8)
    <song_id>.leadsheet.musicxml  # 人工校訂入口(可匯入 MuseScore)
    <song_id>.leadsheet.pdf       # MuseScore 4 CLI 轉換(階段 2 已驗證鏈)
    leadsheet.json                # 決策記錄:key/spelling/violations/roundtrip/量化統計(§8.3)
    proofread.md                  # 人工校訂清单(§12)

results\stage3-v1-ab\
    <song_id>\ss2\...             # SheetSage2 原始輸出(melody_vocal.mid/score.abc/events.json,§9)
    ab-report.md                  # 5 首 A/B 匯總報告(§10③)
    crosscheck-adele.md           # Adele 流傳谱對照報告(§10②)
```

`song_id` = JSON stem(與 stage2 同慣例)。

## 3. 管線總覽

```
歌曲音檔 ──→ [D] Demucs htdemucs_ft → vocals.wav(§4)
                                  │
A2 JSON ───→ [G] 網格/小節構造(reuse stage2_grid,§6)   [E] Basic Pitch → note events(§5)
                                  │                            │
                                  └────→ [Q] 節奏量化(16分網格,§6)←──┘
                                             │
                                [K] key 估計(K-S)＋ spelling ＋ source 標記(§7)
                                             │
                                [S] music21 lead sheet(melody＋ChordSymbol)
                                     → MIDI + MusicXML → MuseScore PDF(§8)
                                             │
                                [R] round-trip ＋ 記帳(melody.json/leadsheet.json/proofread.md)

平行(独立 venv):歌曲音檔 → SheetSage2 infer.py → melody_vocal.mid
                                     → [AB] A/B 對比(mir_eval 五指標,§9/§10③)
```

[D][E] 靠外部模型(demucs/TF);[G]–[R] 是純資料变换＋music21;[AB] 靠 `.venv-sheetsage2`(獨立環境,§9)。

## 4. 人聲分離(Demucs)

- **變體先驗:`htdemucs_ft`**(4 模型 bag、~336MB、fine-tuned 品質優先;研究 §6.1)。CLI `--demucs-model` 可切 `htdemucs`(單模型 84MB、較快)。
- **下載路徑**:demucs 4.1.0 先試 HF hub(`adefossez/HTDemucs-ft`)→ 快取在 `~/.cache/huggingface`;fallback 才走 AWS `.th`。**不會產生 `model.pt`**(研究 §6.2)。
- **本地 `model.pt`(1.26GB)判讀**:實測非 demucs checkpoint(315M 參數、MERT-v1-330M 系架構、大小差 0.016%;來源無法判定,研究 §6.3)。**不刪、不动**(刪除需授權;§13)。
- **輸出**:只保留 `vocals.wav`;drums/bass/other 不落盤(待辦 9 的三路对比是另一件事、不夾帶)。
- **執行**:主 venv 內 Python API(`demucs.separate`),GPU(torch 2.11.0+cu128;VRAM 默認 ~7GB、16GB 綽綽有餘,研究 §6.4)。Windows 無已知 GPU 問題。
- **确定性锚(實作反馈、2026-12-25)**:demucs `apply.py:245` 推理内建 `random.randint` 随机 time-shift(默认 shifts=1)——不播種則同曲每次 stem 不同;`stage3_separate.py` 於呼叫前設 `DEMUCS_RANDOM_SEED=0`(local 播種＋狀態還原、不改 demucs 参数)。证据鏈:`C:\Temp\opencode\stage3-impl\report-stage3-impl.md` ④(隔离定位 iso1–probe17)。
- **no-vocal gate**:stem RMS / 全曲 RMS < 0.01 → 「疑無人聲」警告記帳(leadsheet.json `warnings` + proofread.md),**不阻斷**(器樂曲是未來 OOD 案例,5 首測試曲皆有人聲)。

## 5. 旋律抽取(Basic Pitch)

### 5.1 工具實況(本地源碼實讀,研究 §5)

`basic_pitch.inference.predict()`(0.4.0)參數:`onset_threshold=0.5`、`frame_threshold=0.3`、
`minimum_note_length=127.70`(ms)、`minimum/maximum_frequency=None`、`melodia_trick=True`、`midi_tempo=120`。
模型 ICASSP_2022 **隨套件自帶**(無需下載;spike 確認)。官方**無任何人聲調參文件**(研究 §5.2);
已知人聲弱項:假陽性高音、意外 staccato、碎片化(issue #42/#103,與論文 F-no-offset ~52% 一致)。

### 5.2 參數決策協定(先驗紀律,stage1 §9/stage2 §6 延伸:写死不扫参)

先驗候選**兩組**(非 grid search;候選與選擇準則先註冊):

| 組 | onset | frame | min_note_len | freq 範圍 | 依据 |
|---|---|---|---|---|---|
| **P0**(default) | 0.5 | 0.3 | 127.7ms | 不限 | 套件預設 |
| **P1**(vocal-tuned) | 0.35 | 0.2 | 250ms | 75–1200Hz | 研究 §5.3 對策(issue 觀察＋人聲 Range 先驗;【推論】需實測) |

- **選擇流程**:5 首 × P0/P1 各跑一次(BP CPU 推理、實測秒級/首——spike 批次 A)→ 計算**先註冊的客觀記帳指標**:
  ①超範圍率(note pitch 在 F2–C6[midi 41–84]外的占比)= **主指標** ②note 數/總發音時長健全度(次要)
  ③低頻假陽性數(pitch_midi<41 的 note 占比,佐證①)。
- **協定修訂(2026-12-25,spike 批次 A 實據)**:原指標「碎片率(<100ms note 占比)」**退出選參**——
  `minimum_note_length`(P0=127.7ms)已在源頭滤掉短 note、兩組恒為 0、無鑑別力;碎片率改列為
  后處理过滤的觀測項(記帳 melody.json、不用于選參)。
- **決策規則(先註冊、不得事后改)**:取 5 首 pooled 超範圍率較低的一组(**彙總口徑 = Σ超範圍 notes / Σ總 notes**,
  5 首合并計算;不用逐曲均值——對單曲小分母敏感);差距 <0.3pp → 取 P1
  (保守先验:vocal-tuned 方向)。Adele 流傳谱對照(§10②)只作**次要佐證**記帳、不用于調參——避免對單曲過擬合。
- 选定後 5 首全用同一組;參數與選擇指標全數記帳(melody.json + proofread.md)。
- **選定結果(2026-12-25,批次 C 實跑,`C:\Temp\opencode\stage3-spike\sel5\selection-report.md`)**:**P1**。
  pooled 超範圍率 P0=3.32%(85/2562)vs P1=0.73%(15/2052),差距 2.59pp ≥ 0.3pp → 触发「pooled 较低者勝」(保守条款未动用);
  逐曲方向一致 5/5(P1 全低:2.91/0.62/0.18/0.56/0.28% vs 6.23/3.31/4.55/1.45/2.73%)。10/10 runs 成功、零异常。
  正式跑 5 首全用 P1(onset 0.35 / frame 0.2 / min_note_len 250ms / 75–1200Hz)。

### 5.3 后處理(我們自己的設計,非工具功能;研究 §5.3【推論】)

- **假陽性過濾**:相鄰兩 note 皆 <80ms 且音程 >12 半音 → 剔除較短者＋記帳。
- **八度**:保留偵測八度(BP 對人聲八度通常正確);不做旋律八度修正規則(列 §17 未來工作)。
- **信心代理**:BP per-note amplitude → `confidence` 欄(0–1);**明標 heuristic、非校準機率**(survey 未定義旋律信心來源,研究輸入報告 §1.6「查不到」)。

### 5.4 melody.json schema(note events)

```json
{
  "song_id": "...", "source_audio": "...", "source_json": "...",
  "demucs": {"model": "htdemucs_ft", "stem_rms_ratio": 0.12, "warnings": []},
  "bp_params": {"set": "P1", "onset_threshold": 0.35, "...": "..."},
  "postprocess": {"filtered_notes": 0, "filter_rule": "adjacent<80ms & interval>12st"},
  "notes": [
    {"start_s": 0.0, "end_s": 0.42, "pitch_midi": 69, "velocity": 0.8,
     "amplitude": 0.61, "confidence": 0.61, "source": "detected", "reason": null}
  ],
  "selection_metrics": {"P0": {...}, "P1": {...}, "chosen": "P1"}
}
```

`velocity` = **derived 欄位**(BP 0.4.0 不輸出獨立 velocity——實測回傳 `(start_s, end_s, pitch_midi, amplitude, pitch_bends)` 元組,
`velocity = round(127 × amplitude)`;spike 批次 A)——記帳時標 `derived`、非 detected。`confidence` = amplitude proxy(§5.3)。

`source`/`reason` 語意見 §7.3(量化後會更新:量化移動的 note 仍 `detected`、但記 `quantized_dev_s`;
八度被規則改動或低信心(<0.3)者轉 `inferred`)。

## 6. 節拍網格與節奏量化

- **小節構造 reuse stage2**(小節=相鄰 downbeat 之間;拍號中位数吸附 {2,3,4,5,6};BPM=60/median IBI——
  `design-stage2` §5 規格原样)。實作:`import stage2_grid` 優先(紅線是「不得修改」非「不得 import」);
  若耦合不乾淨 → 复制邏輯入 `stage3_quantize.py`(附來源註解)。兩條路都要在 leadsheet.json 記 `grid_source`。
- **已知 grid 病況继承**:Adele 倍速锁(136=67×2,stage0 記錄)等如實沿用、不修 grid(屬階段 1 產品路徑;proofread.md 標註)。
- **subdivision 先驗:16 分音符網格**(survey L195「常用 8 或 16 分」;16 分量化失真最小、快歌人聲也容得下)。
- **Snap 規則**:onset/offset 吸到最近 16 分格點;容差=半個 16 分(note 時值);
  超過容差 → **仍 snap＋偏差記帳**(直方圖:mean/p95/max 進 leadsheet.json;超容差明細進 proofread.md)。
- **極短 note**:<1/16 note → 同音高相鄰者合併、否則剔除較短者＋記帳。
- **跨小節線**:切割＋記帳(切割點清單進 leadsheet.json)。
- **MIDI 匯出=量化後網格時值**(譜是規範產物,`design-stage2` §8 同精神;timing-faithful 聽驗走 stage0_render,不重做)。

## 7. Key 估計、拼譜與來源標記

### 7.1 Key 估計(先驗:Krumhansl-Schmuckler)

- 方法=survey L181(Sheet Sage 用 K-S)。**輸入 chroma** = A2 和弦(時長加權)＋旋律 notes(時長加權)合并。
- 輸出:key(tonic pc + mode)+ **top1/top2 margin**(信心記帳;margin < 0.05 → proofread.md 標「key 不確定」)。
- CLI `--key <tonic><mode>` 手動覆蓋(沿 stage2 `--key-signature` 慣例);覆蓋時 estimate 仍記帳。
- stage2 的「時長加權最常見 root」简单估計**不沿用**(那是無旋律時的妥協;本工有旋律 chroma、且 spelling 需要 key)。

### 7.2 Spelling(推測層;先驗規則表写死)

- **旋律音符**:調性內音級 → 該調自然拼法;非調性音級 → **固定升降規則**(先驗:升側拼法,例外表實作時全列、self-test 12 調全覆蓋)。每筆 override 記帳(proofread.md「拼譜覆蓋清單」)。
- **和弦符號**:A2 Harte 標籤多無歧义;僅當根音 pc 在估計調中為非調性、而其等音在調內為調性時 → 重拼(記 `inferred`);其餘原樣(`detected`)。
- **實作警鐘**:music21 `Pitch(alter=)` 静默吞陷阱(`design-stage2` §8.1.3)——拼譜實作用 `accidental=`/字串构造,self-test 加 canary(§14.6)。

### 7.3 source 標記(音符級接口,本規格定義)

- 每個 note/ChordSymbol 带 `source: "detected" | "inferred"` + `reason`(字串,例:"spelling_override"、"low_confidence"、"octave_adjusted"、"chord_respell")。
- 統計進 leadsheet.json(`source_counts`)與 proofread.md。G.4 原則④落地。

## 8. 譜面與匯出(music21)

### 8.1 Score 結構

- **單 Staff(treble)**:旋律 note 每小節一 Voice;**和弦符號** = `music21.harmony.ChordSymbol`(10.5.2 實測存在,`harmony.py`;2026-12-25 主對話實測 `ChordSymbol('Am7').figure == 'Am7'`),放在對應 note 位置。
- 調號=§7.1 估計;拍號=§6;MetronomeMark=BPM(§6)。
- **ChordSymbol → MusicXML 寫出與 MuseScore PDF 渲染 = spike 驗證項**(music21 有 10 陷阱前科;canary:写出之 MusicXML 含 chord symbol 元素＋PDF 目視。若 MuseScore 不渲染 chord symbol → 備援:和弦符號以文字 lyric 行呈現,spike 後定)。

### 8.2 匯出鏈(全复用階段 2 已驗證路徑)

- MIDI:`score.write('midi')`;MusicXML:`score.write('musicxml', fp=...)`(**沒有** `music21.converter.write`,陷阱#1)。
- PDF:MuseScore 4 CLI `& "C:\Program Files\MuseScore 4\bin\MuseScore4.exe" -o <out.pdf> <in.musicxml>`(converter mode、不需 GUI;未安裝時 `--no-pdf` 跳過、不阻塞)。
- 產出非确定性口徑沿 `design-stage2` §8.1.6:.mid/leadsheet.json/melody.json/proofread.md 要求 **byte-identical**;
  .musicxml/.pdf 只要求**內容等價**(UUID/時戳/字型輪換差異)。

### 8.3 leadsheet.json(決策記錄)

`grid_source`、拍號/BPM/小節數、量化統計(偏差直方圖/合併/剔除/切割點)、key(估計+margin+是否覆蓋)、
spelling override 清單、chord respell 清單、`source_counts`、`violations`(應為 0)、`roundtrip`(狀態)、`warnings`(no-vocal gate 等)、`bp_params`(引用 melody.json)。不寫時間戳(确定性要求)。

### 8.4 Spike 批次 A 已驗證(2026-12-25,`C:\Temp\opencode\stage3-spike\spike-report.md`)

- **ChordSymbol 渲染鏈 PASS**:`harmony.ChordSymbol` → MusicXML 以標準 `<harmony>` 元素寫出(root-step + kind),3/3 位置正確、**無需備援方案**;MuseScore 4 CLI exit 0、1.7s、PDF 有效(18.8KB)。chord symbol 視覺渲染 = 使用者目視項(§15.9)。
- **新陷阱⑦(静默类)**:MetronomeMark 掛 Part/Score 層時 MusicXML 匯出**無聲丟掉**——必须 `measure_1.insert(0, mm)` 才寫出 `<sound tempo>` + `<metronome>`。實作必讀;canary 見 §14.6。
- **新陷阱⑧**:`score.write('musicxml')` 不帶 `fp` 會把檔案寫到**CWD**並回傳 WindowsPath——實作永遠显式帶 `fp`。
- **BP 回傳结构(實測)**:`predict()` → `(model_output dict[note/onset/contour], PrettyMIDI, note_events)`;note_events = `(start_s, end_s, pitch_midi, amplitude, pitch_bends)` 元組;**無獨立 velocity**(§5.4 derived 欄位)。模型隨套件自帶、載入 1.0s、可跨 call 共用。
- **Demucs API 形态**:`demucs.separate.main(["-n","htdemucs_ft","-o",out,audio])` 跑通;device=cuda;輸出路徑**兩層巢狀** `<out>/<model>/<song>/vocals.wav`(實作路徑约定必讀);權重下載 21.2s＋推理 56.8s/168s 曲。
- **no-vocal gate 實測**:RWC_P041 vocals/原曲 RMS = **0.4674** >> 閾值 0.01(對照 drums 0.527/bass 0.514/other 0.253)——閾值余量充足,維持。

## 9. SheetSage2 A/B(獨立 venv;使用者拍板①「一次做齊」)

### 9.1 環境(研究 §1/§4 實據)

- **本體**:HF `m-a-p/SheetSage2` 快照(**無專屬 GitHub repo**;代碼內嵌快照、`trust_remote_code=True`)。
- **授權(更正既有認知)**:權重 **CC BY-NC 4.0**(LICENSE 實核);「碼 MIT」**未見佐證**——官方 code 連結指向 YuE repo(**Apache-2.0**),快照代碼未另標授權。個人非商業使用無虞(2026-12-22 決定);收口時更新 README 工具表。
- **獨立 venv**:`D:\Code\PianoSheet\.venv-sheetsage2`(Python 3.11)。
  `torch==2.8.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cu128`(**實測存在 cp311 win wheel**;
  **官方 quickstart 的 cu126 會弄壞 sm_120、禁止照做**,研究 §4.1)＋快照 requirements
  (transformers==4.45.2/numpy==1.24.3/mir_eval==0.8.2(與主 venv 同版)/pretty_midi==0.2.10/mido/scipy/safetensors/hf-hub==0.36.0)。
- **下載量 ≈2.76GB**(主模型 229MB＋父模型 MERT-v2-FullSong 2.53GB 自動入 HF cache;gated=false;若遇 HF 登入要求 → 找使用者)。
  快照本體落 `Datasets\sheetsage2\SheetSage2\`(~3MB 代碼;新子目錄、不动既有 Datasets)。
- **跨 venv 接口=檔案**:subprocess 跑 `infer.py <audio> --output <dir>`,主 venv 讀 `melody_vocal.mid`/`score.abc`/`events.json`。不同程序 import、天然隔離。
- **前置**:ffmpeg 在 PATH(實測 9.0.2 ✓);整首歌支援(300s 滑動窗口、一代 25s 限制已解除,研究 §3.1)。
- **速度/VRAM 無官方數字**(研究 §9.1)→ spike 實測一首;若單首超過數十分鐘 → 回報使用者再議(不擅自降級里程碑)。

### 9.2 對比規格(主 venv)

- 兩側皆轉 (time, freq) 序列:SheetSage2 `melody_vocal.mid`(pretty_midi)與我們 melody.json;
  **無聲區段必須填非正頻率**(mir_eval docstring 警告:缺值會被線性內插污染,研究 §7.3)。
- `mir_eval.melody.evaluate(ref=SheetSage2, est=ours)` → **VR/VFA/RPA/RCA/OA** 五指標(0.8.2 實測 API,研究 §7.1;
  **note-level COn/COnP/COnPOff 不在 0.8.2、不用**)＋事件級重疊統計(onset ±150ms 且同 pc 的比例)。
- **口徑警告(寫進 ab-report.md)**:這是「與 SheetSage2 的一致性」、**不是正確率**——兩邊都不是 GT;
  SheetSage2 自身限制(16 分網格、無延伸和弦、僅 pop/steady beat,survey L187)如實標註。
- 方向性:SheetSage2 当 ref 是任意的(先驗:它輸出記譜規範、我們的輸出带量化);report 兩方向都算、以 ref=SheetSage2 為主口徑。

### 9.3 Spike ④ 已驗證(2026-12-25,`C:\Temp\opencode\stage3-spike\ss2\ss2-smoke-report.md`)

- `.venv-sheetsage2`(uv、Python 3.11.17)＋ torch 2.8.0+cu128(3.2GiB):GPU capability **(12,0)**、sm_120 matmul 实測通过。
- 快照 `Datasets\sheetsage2\SheetSage2\`(142 檔、222.58MB、**無登入要求**);requirements 全 pin 吻合、torch 未被重拉。
- 推理实測(RWC_P041、168s):**exit 0、墙鐘 125.9s**(父模型 MERT-v2-FullSong 2.41GB 一次性下載 ≈79s＋推理本體 ~40s)——§9.1「數十分鐘再議」条款不会触發。
- 產物 sanity:26 檔＋notation\ 5 檔;`melody_vocal.mid` **231 notes(MIDI 64–76、155.9s)**;`score.abc` header 齐(M:4/4、L:1/16、Q:1/4=200、K:E);`events.json` 在。
- **實作注意**:hf-cli/infer.py 在 cp950 主控台會因 deprecation warning emoji 崩——`stage3_ab.py` 的 subprocess 環境必設 `PYTHONUTF8=1`＋`PYTHONIOENCODING=utf-8`;stderr 僅 2 條無害警告(Windows symlink 降級、hf_xet 未裝)。

## 10. 評估設計(三層;使用者拍板③;全部客觀、不依賴耳朵)

### ① 自我一致性 / round-trip(每首)

- melody.json ↔ leadsheet.mid ↔ leadsheet.musicxml **三方一致**:note 數、pc 集合、時值總和(重讀比對,pretty_midi + music21)。
- 量化偏差全記帳(§6);`violations`=0 gate(任何約束違反 → 該曲驗收失敗、如實回報,stage2 文化)。
- 确定性:同輸入重跑 → json/mid/md byte-identical。

### ② 流傳谱對照抽验(Adele《Someone Like You》;主對照 1 首)

- **Reference(先驗順序)**:①MuseScore.com 使用者譜 MusicXML(G major、28 小節節錄、4.5★;研究 §8 #5——
  music21 直接抽音高;下載若需帳號 → 使用者處理或换源)②Musicnotes 官方譜(MN0280456 Easy Piano C major、$4.99;
  **付費與否=使用者決定,預設不買**、只用免費源)③備援:Sheet Sage 一代訓練資料 sheetsage-data 是否收錄本曲【未驗證】。
- **方法**(`tools\melody_reference_check.py`,新檔):music21 抽 reference (onset, pitch) →
  **移調 unify 到同一 key**(reference 與我們的估計 key 可能不同;RCA 自帶 octave 忽略、RPA 需同 key)→
  對齊重疊區間(節錄 vs 全曲:只比 reference 時間窗內)→ 指標:**pc 一致率、onset 一致率(±200ms)、note 數比例**;
  對齊乾淨時加報移調後 mir_eval 五指標(選配)。
- **判定:無硬 gate、數字如實回報**(stage1 混合結果文化);**<50% = 異常需調查**(記帳 crosscheck-adele.md)。
- **定位警告(寫進報告)**:使用者譜有 arranger 自身簡化/移調/八度約定——**階段 0 十二譜源教訓:單一譜不是 GT**
  (README Adele m3 案例)。對照=相對参考,非絕對裁決;reference 版本(來源/調/節錄範圍)全記帳。

### ③ SheetSage2 A/B(5 首;§9.2 規格)

- 每首五指標＋事件重疊統計;彙總 ab-report.md(逐曲表＋均值＋口徑警告)。
- 定位:相對一致性訊号(補「無 GT」缺口的一層),**不当品質背書**。

### 未用到:mir_eval note-level(COn 系)

0.8.2 無實作(研究 §7.4);若未来引入 POP909/MIR-1K 旋律 GT(§17),frame-level 五指標可直吃本工 note event schema。

## 11. CLI 規格

```
python stage3_leadsheet.py --audio-dir audio --audio-dir Datasets\rwc\RWC-P `
    --json-dir results\test-smooth-snap --json-dir results\rwc-smooth-snap `
    --out-dir results\stage3-v1 [--only RWC_P041,RWC_P062,RWC_P079,adele-someone-like-you,rihanna-stay] `
    [--demucs-model htdemucs_ft] [--bp-params P0|P1] [--key <tonic><mode>] `
    [--limit N] [--self-test] [--force] [--no-pdf]

python stage3_ab.py --core-dir results\stage3-v1 --out-dir results\stage3-v1-ab `
    [--only ...] [--skip-ss2-run](# ss2 已跑過、只重做對比)
```

- 配對:audio stem == json stem(`find_audio` 支援 .mp3/.wav/.ogg,沿 stage1 慣例);`--only` 逗號分隔。
- resume:輸出目錄已存在且過 schema 檢查 → 跳過;`--force` 重跑(同 runner 慣例)。
- `stage3_ab.py` 職責:subprocess 呼叫 `.venv-sheetsage2` 跑 infer.py → 收錄輸出 → 對比 → ab-report.md。
- 慣例(沿 stage2 §9):開頭 `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`;argparse+Path+type hints;
  中文註解;PowerShell 不展開 glob(自行展開);**每檔 <800 行**(`rules/common/core.md`)。

### 模組拆分(stage2 前例:9 檔、每檔 <800)

```
stage3_leadsheet.py   # CLI 入口
stage3_common.py      # schema/記帳/常數(先驗參數表)
stage3_separate.py    # [D] demucs + no-vocal gate
stage3_melody.py      # [E] basic pitch + P0/P1 參數組 + 后處理
stage3_quantize.py    # [G][Q] 網格(reuse stage2_grid)+ 16分量化
stage3_keyspelling.py # [K] K-S key + spelling 規則表 + source 標記
stage3_score.py       # [S] music21 lead sheet + 匯出
stage3_pipeline.py    # [R] 编排 + round-trip + violations + 記帳
stage3_selftest.py    # §14
stage3_ab.py          # [AB] SheetSage2 编排 + 對比 + 報告(主 venv)
```

## 12. 人工校訂清单(`proofread.md`,每首一份;沿 stage2 九節慣例)

1. 輸入:source JSON/音檔路徑、smoothing 摘要(n_segments before/after、snap、recon)。
2. 網格:估計 BPM、拍號、小節數、異常清單(继承 stage2 記帳;Adele 倍速锁等已知病況標註)、`grid_source`。
3. 分離與抽取:demucs 變體、stem RMS ratio、no-vocal gate 結果、BP 參數組(P0/P1＋選擇指標摘要)、后處理過濾計數。
4. 量化:偏差直方圖(mean/p95/max)、超容差明細、合併/剔除清單、跨線切割點。
5. key 與拼譜:K-S key＋margin＋是否覆蓋;拼譜 override 清單(全 `inferred`);和弦 respell 清單。
6. source 統計:detected/inferred note 數與 chord 數。
7. violations(應為 0;非 0 則此曲驗收失敗)＋ round-trip 狀態。
8. A/B 摘要(SheetSage2 五指標一行;有跑才有)。
9. 輸入品質註記(常量對照表):RWC P041 和弦排除率 66.2%(stage1 記錄)、Adele 倍速锁歷史(stage0)——
   譜面忠实反映輸入、異常先怀疑輸入;目視检查建議(頁數、chord symbol 渲染、跨線切割處)。

## 13. 紅線(不得修改)

- **既有檔案零更動**:`stage0_*.py`、`stage1_*.py`、`stage2_*.py`、`tools/` 既有檔、`Datasets/` 既有檔、
  `results/` 下所有既有檔案(含 rwc*、b2012*、_smoke、stage2-v1*)。import reuse 允许、修改禁止。
- **新增只限**:`stage3_*.py`(10 檔)、`tools\melody_reference_check.py`、`results\stage3-v1\`、
  `results\stage3-v1-ab\`、`Datasets\sheetsage2\`(新子目錄)、`.venv-sheetsage2\`。
- **主 venv 不新增任何套件**(demucs/basic-pitch/music21/pretty_midi/librosa/mir_eval 全已裝);
  SheetSage2 依賴**只進独立 venv**。
- **主 venv torch 2.11.0+cu128 / transformers 5.27.1 / numpy<2 不动**(Blackwell 關鍵;stage1/2 依赖)。
- **先驗写死、不扫参**(BP P0/P1 先註冊候選;K-S/spelling/量化規則先驗;stage1 §9/stage2 §6 紀律延伸)。
- **`model.pt`(1.26GB)不刪**(来源不明、删除需授權)。
- **不以耳朵驗收**(使用者音痴,2026-12-21 已明确);所有驗收條目客觀可量。
- **NC 素材**:SheetSage2 權重 CC BY-NC 4.0、RWC CC BY-NC——專案文件維持非商業標明(2026-12-22 決定);
  對照譜(reference MusicXML/PDF)**僅供內部對照、不重新散布**。
- 凍結檔跑前/跑後 SHA256 比對(驗收項;快照應納入全部既有 results 目錄——stage2 待辦 12④ 已閉、维持)。

## 14. 自我測試清單(`--self-test`;「測試有牙齒」文化,每項附突變對照)

1. **K-S key**:合成時長加權 chroma(C–Am–F–G 進行)→ 還原 C major;12 調合成各還原自身。
   突變:換掉 K-S profile 表 → 測試必紅。
2. **spelling 表**:12 調 × 7 調性音級全覆蓋;非調性規則确定性(同輸入同輸出);每筆 override 有 reason。
   突變:改任一調的表 → 紅。
3. **量化**:格點上 onset → 不变;+10ms → snap 且偏差記帳;超容差 → snap+記帳;極短 note 合併/剔除;跨線切割時長守恆。
   突變:拿掉容差記帳 → 紅。
4. **source 標記**:所有 note 有 source+reason;respell/低信心 → inferred;`source_counts` 與實際一致。
   突變:恒 detected → 紅。
5. **Round-trip**:小 Score → leadsheet.mid → pretty_midi 重讀 == melody.json note 數/pc 集合;
   musicxml → music21 重解析 ==。
   突變:寫譜前對 melody.json 注入一支假 note(pitch+1)→ 重讀比對必紅。
6. **canary 兩枚**:①`ChordSymbol('Am7')` 寫出 MusicXML 含 `<harmony>` 元素(防 API 漂移)＋ MetronomeMark 以 `<sound tempo>`/`<metronome>` 出現(陷阱⑦ canary,spike 批次 A 新增);
   ②`Pitch(alter=)` 静默吞防再犯(沿 stage2 self-test #7 写法)。
   突變:刻意用錯誤方式构造 Pitch(alter 引數)→ canary② 必紅(證明抓得住静默吞)。
7. **端到端合成**:合成 note events(不跑 demucs/BP)→ 量化+拼譜+Score+匯出全鏈、產物齊、violations=0、schema 過。
   突變:跳掉其中一個步驟(如略過量化)→ note 數/網格斷言必紅。
8. **确定性**:同輸入重跑 → melody.json/leadsheet.json/proofread.md byte-identical(不寫時間戳)。
   突變:對任一產物注入 `time.time()` → byte 比對必紅。
9. **A/B 對比 teeth**:合成兩份 identical MIDI → 一致性 100%;一側平移 300ms → 指標显著下降。
   突變(內建對照):平移案例即突變——平移後指標未下降 = 對比脚本无牙、測試變紅。

## 15. 驗收標準(客觀;不依賴耳朵)

1. `--self-test` 全綠(含突變項,证明測試有牙齒)。
2. **5/5 首**產物齊(vocals.wav + melody.json + mid + musicxml + pdf + leadsheet.json + proofread.md)。
3. PDF:%PDF 開頭＋>10KB＋頁數 ≥1;MusicXML 可解析(music21 重讀)。
4. Round-trip 全過(§10① 三方一致);**violations=0**(非 0 → 該曲失敗、如實回報)。
5. 确定性:全量重跑一次 → json/md/mid byte-identical(.musicxml/.pdf 內容等價即可,§8.2 口徑)。
6. **三層評估報告齐備**:①自我一致性統計(5 首)②crosscheck-adele.md(數字如實、無硬 gate;<50% 附調查記帳)
   ③ab-report.md(5 首五指標＋均值＋口徑警告)。
7. 凍結檔 SHA256 跑前/跑後零差異(§13 清單)。
8. **獨立驗收**:fresh-context subagent 重跑＋逐條覆核(階段 1/2 文化;驗收條件清單式、一切實測不信任回報)。
9. 使用者目視抽验 1–2 份 PDF(非阻塞;重點看 chord symbol 是否渲染在譜上)。

## 16. 執行順序(實作工單)

0. **Spike(4 項,先決)**:
   ①music21 `harmony.ChordSymbol` → MusicXML → MuseScore 4 PDF 渲染 canary(§8.1;含備援方案評估)。
   ②demucs `htdemucs_ft` 跑 1 首(RWC_P041.wav):下載(336MB)、用時、stem RMS;no-vocal gate 計算。
   ③Basic Pitch:P0/P1 各跑 1 首＋TF CPU 速度實測(Windows TF≥2.11 無原生 GPU;預期分鐘級/首)。
   ④`.venv-sheetsage2` 建立＋1 首 infer.py smoke(2.76GB 下載;HF 登入問題如有 → 找使用者;速度實測)。
1. **參數組選定**:5 首 × P0/P1 全跑 → §5.2 先註冊指標計算 → 選定写死(melody.json 記帳)。
2. **實作** 10 檔 ＋ `--self-test` 全綠(§14)。
3. **煙霧**:1 首 RWC＋Adele 全鏈(產物+proofread.md review)。
4. **全量 5 首** 核心管線。
5. **Adele 對照**:reference 取得(§10② 先驗順序)＋ `tools\melody_reference_check.py` ＋ crosscheck-adele.md。
6. **A/B 5 首** ＋ ab-report.md。
7. **獨立驗收**(fresh agent,§15 清單)。
8. **收口**:README「階段 3 驗收記錄」＋`Docs/project-state.md` 更新＋README 工具表 SheetSage2 授權更正(§9.1)。

## 17. 已知限制與未來工作(如實)

- **無絕對旋律 GT**:對照谱是相對参考(單一譜非 GT,階段 0 教訓);**POP909(有旋律軌)/MIR-1K/iKala**
  是未来候選(survey L150–157)——引入後 note event schema 可直吃 mir_eval 五指標做絕對計分。
- **lyrics 不做**:SheetSage-A2LS 生態(melody+chords+syllable-aligned lyrics, survey L188/L446)為未来方向。
- **八度標記**=保留偵測八度＋低信心標記;無旋律八度修正規則(v1.1 候選)。
- **器樂曲 OOD**:no-vocal gate 只警告不阻斷;Beethoven/MacLeod 型素材未来跑會得到空/低質旋律 staff(如實記帳)。
- **BP 人聲分段弱**(論文 F-no-offset ~52%;issue #42 假陽性/碎片化):快密人聲段(饒舌/快速句)會碎片化;
  min_note_length＋后處理过滤可缓解、**不能根治**。
- **量化=固定 16 分網格**:三连音/swing 不支援(SheetSage2 同限制,survey L187)。
- **速度未測**:TF CPU(BP)、SheetSage2(無官方數字)——spike 實測;若 SheetSage2 單首過慢 → 回報再議。
- **reference 譜品質**:MuseScore 使用者譜有 arranger 簡化/移調;對照指標受 reference 品質影響(版本記帳)。
- **SheetSage2 授權認知更正**:碼非 MIT(YuE repo Apache-2.0、快照未另標)——收口時同步 README。
- 階段 2 待辦 12–14 小修**不在本工**(另行授權)。
- 待辦 7(平滑产品化/双跑 BTC)与待辦 9(三路对比)相鄰但**不夾帶**;本工只用 A2 產物。