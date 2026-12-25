# PianoSheet — 從任一首歌到可彈奏鋼琴伴奏譜

> **狀態:v2 雙軌架構(Track A + Track B)完成(2026-12-25)**——以「能彈、譜面乾淨、可聽 WAV 驗證」為核心重組為 `pianosheet/` 套件(Git 已初始化、舊 `stage0..3` 凍結保留):
> - **Track A(原曲鋼琴還原)**:隔離 `.venv-track-a`(`BS-Roformer-SW.ckpt` 6-stem 分離 → `Transkun V2` → 逐拍對齊量化 → DP 兩手分譜 → `homophonize_per_hand`)→ 4/4 首(Heartbreaking / Beethoven Op.101 Mvt.1 / Adele / Rihanna)self-test **5/5**、`violations=0`、round-trip 全過、PDF 視覺複驗通過 + `piano.wav` / 同步 `compare.wav`。
> - **Track B(Lead Sheet + 段落感知 Piano-Vocal)**:SheetSage2 骨幹 → 自動八度校正 + 段落/轉位低音感知伴奏 → 5/5 首(Adele / Rihanna / RWC P041, P062, P079)self-test **6/6**、`violations=0`、round-trip 全過、PDF 視覺複驗通過 + `piano.wav` / 同步 `compare.wav`。
>
> ```powershell
> # 推薦: 啟動本機 Web UI (雙擊 start_ui.bat 或執行下指令，自動開啟瀏覽器)
> .\start_ui.bat
> # .\.venv\Scripts\python.exe -m pianosheet.ui
>
> # Track A: 原曲鋼琴還原 (獨奏 / 混音)
> .\.venv\Scripts\python.exe -m pianosheet.track_a --batch-default --out-dir results\v2-track-a
> .\.venv\Scripts\python.exe -m pianosheet.track_a --audio audio\你的歌.mp3 --sep-mode piano
> # Track B: Lead Sheet + Piano-Vocal 總譜
> .\.venv\Scripts\python.exe -m pianosheet.track_b --batch-default --out-dir results\v2-track-b
> ```
>
> *(歷史基線:階段 2 v1 完成 2026-12-25、階段 1 收口 2026-12-24、階段 0 驗收 2026-12-21。詳細交接見 [`Docs/project-state.md`](Docs/project-state.md) 與 [`Docs/design-v2-dual-track.md`](Docs/design-v2-dual-track.md)。)*
> 最後更新:2026-12-25

## 專案目標

- **主要目標**:輸入「任一首歌」(任意多樂器音樂)→ 輸出「**鋼琴伴奏譜**」(chord-based piano part,要能彈奏)。
- **Stretch 目標**:獨奏譜(完整兩手鋼琴編曲)。技術上可行,但建議**延後**到伴奏譜穩定再做(前端管線可复用 70–80%)。
- 環境假設:Windows + Python。

## 核心認知(最重要,先讀這個)

**「偵測(detetection)」與「推測(inference)」是兩層,伴奏譜兩者都需要:**

1. **和弦偵測本身就是推測**——現代模型(BTC、ChordFormer)是序列模型,用前後和弦 + 調性来歧義消解「現在這個和弦是什麼」。不是逐幀獨立分類。
2. **伴奏實現是純推測**——原錄音可能根本沒有鋼琴聲部;伴奏譜是「**規範性產物**」(推理应该怎麼弹),不是「描述性記錄」。
3. **架構原則**:偵測層輸出「證據 + 信心分數」;推測層在證據上做規範性決策;譜上每个和弦/音符標記來源 `detected` 或 `inferred`。低信心段落用 automatic harmonization(旋律→推和弦)補完。

詳見 `research/accompaniment-chord-survey.md` 的 **G 章**。

## 目前狀態(階段 0)

| 交付物 | 說明 |
|---|---|
| `.venv/` + `requirements.txt` | Python 3.11.17、torch 2.11.0+cu128(RTX 5070 Ti)、123 套件;**numpy 釘 <2**(basic-pitch 的 tensorflow 依赖) |
| `stage0_analyze.py` | 階段 0 CLI:任意音訊 → 和弦序列 + beat grid(BTC + Beat This!) |
| `stage0_render.py` | 驗證工具:JSON → MIDI + 合成 WAV(听覺验证,与原曲 A/B 对照) |
| `audio/` | 測試素材;授權查證見 `audio/licenses.md` |
| `results/` | 每首歌的分析 JSON:和弦時間線 + beats + downbeats + BPM 粗估 |

### 怎么跑(⚠️ 必須用 venv 的 Python,系統 Python 沒裝依賴)

```powershell
.\.venv\Scripts\Activate.ps1                      # 啟動 venv(或直接用 .\.venv\Scripts\python.exe)
python .\stage0_analyze.py audio\你的歌.mp3        # 输出到 results/ + stdout 預覽
python .\stage0_analyze.py audio\*.mp3 -o results --preview 20   # 批次 + 減少預覽筆數
python .\stage0_analyze.py song.mp3 --majmin      # 改用 25 類 maj/min 詞彙
python .\stage0_render.py results\*.json          # JSON → MIDI + WAV(听驗:与原曲 A/B 对照)
```

- 两支 CLI 都支援目录與萬用字串(PowerShell 不展開 glob,由脚本自行處理)。

- 首次執行會自動下載並快取:Beat This checkpoint(~78MB)、BTC 權重。
- GPU 每首约 1–4 秒;無 GPU 用 `--device cpu` 也可跑。

### 階段 0 觀察 → 階段 1 待辦

- **Flicker 碎片**:轉場處常出現 0.1–0.6s 短和弦段(所有歌曲皆有)→ HMM/Viterbi 平滑 + beat snapping
- **N 缺口**:稀疏織度(獨奏鋼琴等)输出 `N` → 留給推測層/harmonization(後期)
- **古典 rubato**:全局 BPM 仅粗估(中位数與平均可差很多);小節数可能因 downbeat 碎裂偏高 → 区域 tempo 追蹤
- 合理性正面例子:Sneaky Snitch → D 小調+和声小調特征(C#、A:7);貝多芬 Op.101 Mvt1 → A 大調音階内;Rihanna – Stay → Am–C–Dm 循環、後半 F/G

## 階段 0 驗收記錄(2026-12-21)

**驗收方法**:不靠單一訊號源,三層獨立交叉驗證——① librosa 獨立 beat/tempo 交叉核對(不經 Beat This)② chroma 模板擬合 + 高分辨率 FFT 頻帶能量(不經 BTC)③ 譜對照 + 多譜源交叉比對。听覺驗證用 `stage0_render.py`(JSON → MIDI + 合成 WAV;stabs/半速/持續三种織度)。

### 測試歌曲結果(根音符合率 = BTC 标签 vs chroma 獨立擬合)

| 歌曲 | 根音符合率 | tempo比 / beat一致率 | 备注 |
|---|---|---|---|
| Rihanna – Stay | 89% | 0.99 / 92% | 譜標 ♩=112 印證;原曲 piano 每拍 stab → stabs 織度吻合 |
| Adele – Someone Like You | 87% | 1.00 / 61% | 譜標 ♩=67 → 我們偵測 136 正好**倍速**(锁到左手八分音符 arpeggio 的 pulse);譜前 6 小節 5 節吻合 |
| MacLeod – Heartbreaking | **46%** ❌ | 0.96 / 77% | 稀疏獨奏鋼琴 = BTC 訓練分布外(OOD),大/小词彙皆失敗 → 定位為壓力測試素材 |
| MacLeod – Carefree | 78% | 1.01 / **18%** | tempo 吻合但 beat **相位**几乎全不重合(IBI 相同、起點錯開)→ 相位對齊問題留階段 1 |
| MacLeod – Sneaky Snitch | 60% ⚠ | 1.02 / 99% | beat grid 完美但根音 60%、**和弦性質僅 47%** → 稀疏撥弦織度,第二個 OOD 案例 |
| Beethoven Op.101 Mvt1 | 81% | 0.52 / 58% | BT 锁到**半速** pulse(83 vs librosa 161)→ 與 Adele 同型的倍速歧義;擬合分數高(0.40–0.54),古典實際可聽 |
| Beethoven Op.101 Mvt2(March) | 76% | 0.94 / 60% | 擬合分數偏低(0.22–0.48)但根音尚可 → 古典壓力測試,通過線邊緣 |

### 案例研究:Adele m3 —— F#?F♯m?還是 F♯5?

三方說法不一:使用者譜記 **F♯m**、BTC 輸出 **F#(大調)**、低分辨率 chroma 偏向 F#:maj——但三個都不是錄音的真相。

- **FFT 裁決**:m3 的 A 與 A♯ 頻帶能量都弱(A3 僅為 m1 對照組的 1/18)→ **三度音根本不在場**;強分量恰好是 C#+F# → 錄音实际是 **F♯5(開放五度 F♯-C♯-F♯,無三度)**
- **12 個譜源交叉比對**:官方譜血統(Hooktheory「vi(no3)」/GuitarScribble/SuperSimplePiano/Nathaniel School/Simply Music)= **F♯5**;群众转谱简化 = F♯m;**零個來源寫 F# 大調**(有教學来源特別警告避免 F# major)
- **判定**:BTC 的「F#」= 對裸五度的預設猜測(**沒有證據的推測**);谱的「F♯m」= 常见简化。這是上方「核心認知」的活教材——偵測與推測必须分层,證據不足的段落該標記、不該硬标签。

### 由此衍生的設計輸入(→ 階段 1)

1. **信心標記**:三度能量弱/模糊的段落 → 低信心 → 標 `inferred`,不硬給 major/minor
2. **評估基準**:McGill Billboard verified 標注 + 明确標注約定;單一譜(甚至 12 份譜)不是 ground truth——同一個聲音,12 個來源的「記譜」都会分歧(F♯5 vs F♯m)
3. **裸五度(power chord)**是已知歧義类,纳入評估約定
4. **OOD 素材定位**:稀疏獨奏鋼琴/古典当壓力測試,非主要驗收標準;主要驗收用和聲清晰的 pop
5. **可修正性**:「F# → F♯5」这类人工修正属階段 2+ 的可编辑 UI / human-in-the-loop
6. **beat 層級與相位**:Beat This 在兩首歌锁到倍速/半速層(Adele 136=67×2、Op.101 mvt1 83≈161÷2),Carefree 则 tempo 對但相位全錯(一致率 18%)→ 階段 1 需要 pulse 層級選擇 + 相位對齊,不能盲信單一 tracker 的 beat grid

**階段 0 狀態**:功能目標达成(CLI + 7 首输出 + 三层验证);正式「和弦忠实度」驗收留给階段 1 的評估回路。

## 階段 1 驗收記錄(B2012 里程碑,2026-12-24)

**方法**:高信心 89 首切 4 批×21(YouTube rip → §2.8 五步驗證(z-scored margin)→ **A2 平滑路径**(stage0 BTC → stage1_smooth HMM+snap → json2lab)→ ±2s/0.25s 平移掃描計分);聚合主口徑＝**去重 84 曲**(5 組同曲重複 id、分數逐位 identical、使用者拍板);獨立驗收 **10/10 PASS**(WCSR 獨立重算 max|Δ|=0.0000pp、corpus 89 曲全量重跑 byte-identical 重現、89 列 master table 對帳 0 mismatch)。

| 口徑 | n | 逐曲均值 | corpus WCSR | 逐曲 ≥75 |
|---|---|---|---|---|
| **去重(主口徑)** | 84 | **78.11 ✅** | **78.15 ✅** | 73.81 ❌(−1.19pp) |
| raw | 89 | 77.91 | 78.03 | 73.03 |
| 排除例外 | 81 | 82.59 | 82.36 | 80.25 ✅ |
| 去重＋排除 | 76 | 83.12 | 82.77 | 81.58 ✅ |

- **里程碑判定(混合結果、如實)**:分數級(校準錨層級:Chordino 72.11 / MuQ-BTC 79.81)**達標**;逐曲 ≥75 比例主口徑**未達**——22 曲 <75 中 8 曲為已診斷資料例外(分數不 representative)、1 曲(1011)為平移邊界下限值(寬掃描真實峰 83.3%@+3.0s 在政策窗外);排除例外後兩套比例口徑皆達標。vs RWC A2(82.78)的差距完全由 8 例外貢獻。
- **8 例外**:版本不符 1071/1094/1151/1193/1220/1265、版本/剪輯不符 1091、模型 OOD 1087(稀疏民謠織度、系統性 +1 半音轉置)。**5 組重複**:1024/1263、1113/1123、1133/1162、1102/1150、1116/1297。
- **Power chord audit:假設不成立**——89 曲 GT 零裸五度記法(子集含 '5' 的 297 個標籤全為 `/5` bass 轉位);「2,906 個 `:5` events」為全 890 曲口徑(源 `research\stage1-billboard-eval.md`、驗收精確重現),純口徑差異非矛盾;跨批 +5/+7 offset 線索為批次診斷用 shift0 pred 錯位偽象(best-shift 後 28.14→17.10%、z=8.21)。殘留 root 混淆(1102/1150、1113/1123、1227、1273)列為模型側問題、其 GT 同樣無 bare-fifth。
- **chroma gate**:四批被擋 35 曲、補計分 23 曲 ≥75(65.7%)——same-floor 0.6 為主瓶頸但 true/false block 在 same 軸無乾淨 separation → 維持「gate＋第二輪兜底」(零漏計分),重校屬可選(需授權)。
- 產物:`results\b2012-full\aggregation-report.md`(12 節)、`power-chord-audit.md`、`aggregate-summary.json`、`aggregation-acceptance.md`(驗收報告)、`batch{1..4}-{report,provenance}.md`＋`batch{1..4}-progress.json`;逐曲 wav `Datasets\b2012-audio\{id}\`、verify `results\b2012-verify\`。

## 階段 2 驗收記錄(v1 里程碑,2026-12-25)

**交付物**:`stage2_arrange.py`(CLI 入口)+ 8 個 domain 模組(`stage2_common/chords/grid/voicing/pattern/score/pipeline/selftest.py`;9 檔共 1534 行、每檔 <800 行)——A2 平滑 JSON → 小節構造 → voicing engine(可彈性約束 + voice-leading DP)→ pattern → music21 大譜表 → **MIDI + MusicXML + PDF**(MuseScore 4.7.8 CLI)+ **proofread.md**(人工校訂清单,九節)+ **arrangement.json**(決策記錄 + violations/round-trip 狀態)。設計規格:`Docs/design-stage2-accompaniment.md`(含 music21 10 API 陷阱 5 條 + 產出非确定性範圍 1 條,§8.1)。

**里程碑 10 首**(使用者拍板 2026-12-25:熟悉 7 首 + RWC 3 首):①熟悉 7 首補跑 A2 平滑(`results\test-smooth-snap\`,recon 7/7 ok;stage1_smooth `--only` 不收非 RWC stem → scratch wrapper 過、冻结檔零更動)②RWC **P041/P062/P079**(A2 分數表高分區揀選;P041 兼測七和弦/複雜標籤)③產物 `results\stage2-v1\`(10 首 × 5 檔 + label-inventory.md)+ `results\stage2-v1-arp\`(arp 抽驗 2 首)。

**獨立驗收 12/12 PASS**(fresh-context、一切實測不信任回報):self-test 9/9;12 份 PDF 有效(48–155KB、%PDF 開頭);**violations=0**、round-trip 全過(抽 3 首 pretty_midi 重讀 note 數/pc_set 一致);确定性 rihanna-stay **3-run**(arrangement.json/.mid/proofread byte-identical;.musicxml/.pdf 差異 = music21 随机 UUID / MuseScore 時戳+XMP+字型物件輪換,**內容等價已證**——頁面 content stream inflate 後 byte-identical);凍結檔 **522 檔 SHA256 零差異** + 快照未涵蓋目錄(b2012* 等)**mtime 补查零觸碰**;**突變 teeth 复验**(scratch 副本改 min 間隔表 → self-test 變紅、還原變綠);音樂内容抽验 rihanna-stay **全量 128 slices**——非 N slices 全數 RH pc ⊆ 和弦音、LH 根音正確,唯一 N slice 三重記帳屬實。

**關鍵事實**:63 unique 標籤全涵蓋(fallback 0 次);Beethoven mvt1 半速锁定病況比設計稿記載更重(輸入小節 beat 中位数 **1**、176/178 小節異常)→ 譜面 4/4 + 異常全記帳、**不修 grid**(階段 1 產品路径問題);mvt2 估計 2/4、heartbreaking OOD(根音 46%)如實進譜 + proofread 標註——上游品質問題與 arranger 職責區隔恰当。

**非阻斷發現(→ `Docs/project-state.md` 待辦 12–14)**:`source_json` 記 CLI 原樣路徑(byte-identical 依赖呼叫路徑寫法一致,正規化小修);pdf 欄未記頁數(驗收自計 1–7 頁達標);>50 行函式 6 個 + 巢狀 ≥4 層 11 個列級未動(风险重構);stage1_smooth `--only` 非 RWC 支援需另行授權;mvt1 型 grid 病況修復属階段 1 產品路徑。

**目視抽验(非阻塞、使用者職責)**:12 份 PDF 可目視,例 `results\stage2-v1\rihanna-stay\rihanna-stay.pdf`。

## 研究資料(`research/`)

| 檔案 | 內容 | 何时讀 |
|---|---|---|
| `piano-audio-survey.md` | 全景:first survey——分離、轉錄、編曲、記譜渲染(偏獨奏譜/全貌) | 想了解整體脈絡、背景時 |
| `accompaniment-chord-survey.md` | **伴奏譜深挖**:和弦偵測、旋律抽取、lead sheet、伴奏實現、harmonization、detection vs inference、Windows 工具、路線图(**主要参考**) | 主要工作時讀这份 |

## Windows 上可用的工具链(摘要)

| 步驟 | 工具 | 授權 |
|---|---|---|
| 和弦偵測 | **BTC**(HF 包裝 `puar-playground/btc-chord`)、ChordFormer | MIT |
| 節拍 | **Beat This!** | MIT |
| 分離 | Demucs | 碼 MIT(權重授權不明,商用需評估) |
| 旋律 | Basic Pitch | Apache-2.0 |
| 製譜 | music21 + pretty_midi | 開源 |
| 和聲補完(推測層) | MelodyT5 / AutoHarmonizer / DeepChoir | MIT |

⚠️ **避開** madmom、Essentia(Windows 安裝 + 授權双重問題)。工具細節與替代方案見 survey 的 A.5 節。

## 路線图(詳見 `accompaniment-chord-survey.md` 的 I 章)

- **階段 0**:環境搭建 + 跑通 BTC / Beat This! → 對一首歌输出「和弦序列 + beat grid」。
- **階段 1**:✅ 完成(2026-12-24)——評估回路(RWC-Pop＋B2012 89 曲、mir_eval)＋和弦平滑(HMM+snap 产品路径);B2012 里程碑收口、見下方「階段 1 驗收記錄」。
- **階段 2**:✅ 完成(2026-12-25)——伴奏實現 v1:規則式 voicing engine(可彈性約束 + voice-leading DP;stab/arp)→ MIDI/MusicXML/PDF + 人工校訂清单;10 首里程碑、獨立驗收 **12/12 PASS**;見上方「階段 2 驗收記錄」。
- **階段 3**:旋律抽取 + lead sheet。
- **階段 4**:升級與 stretch(ChordFormer / AccoMontage2 / 獨奏譜 / 推測層 harmonization)。

## 下一步(MVP)

最小闭环:**節拍 → 和弦 → 伴奏實現 → 出譜**。

- [x] 1. Python 3.11 venv + 依賴安裝(見 `requirements.txt`;ffmpeg 已在 PATH)
- [x] 2. BTC 和弦序列 + 肉眼检查(`stage0_analyze.py`;结果在 `results/`)
- [x] 3. Beat This! beat grid(已整合進同一支 CLI)
- [x] **階段 1**:McGill Billboard 評估回路(mir_eval)✅;和弦平滑(HMM/Viterbi＋beat snapping)✅(RWC-Pop majmin 81.46→**82.78**、獨立驗收 7/7);B2012 正式里程碑 ✅ 收口(89 首四批＋聚合:主口徑去重 84 **corpus 78.15 / 均值 78.11 分數級達標**、逐曲比例 73.81% 未達、排除例外後皆達標;獨立驗收 **10/10 PASS**;見「階段 1 驗收記錄」)
- [x] **階段 2**:✅(2026-12-25)伴奏實現 v1(規則式 voicing → MIDI → music21 → 譜 PDF;前端用 A2 平滑路径的和弦序列;獨立驗收 12/12 PASS)
- [ ] **階段 3**:旋律抽取 + lead sheet(vocals stem → Basic Pitch;未開始)

## 已知的坑(詳見 `accompaniment-chord-survey.md` 的 J 章,共 12 項)

- 所有和弦資料集**不含音檔**(copyright);評估要自行取得音訊,自負版權責任。
- **推測層没有客觀標準**——harmonization 指標被論文自己承認主觀,最終靠人工聆聽 + 可编辑 UI 把關。
- MIREX 分數是 pop/rock 條件(大小三和弦 ~80%);**爵士/古典會明显下滑**(風格外推風險)。
- Demucs 權重授權不明;商用需法務評估。
- 很多 SOTA 論文(D3PIA、Structure-Aware、STAGE)**只有論文没有開源碼**。

## 資料來源

兩份 survey 均由 AI subagent 调查、附來源 URL,並區分「文件明說 / 推論 / 未查到」。不確定與查不到的項目已在報告内如實標註(J 章)。