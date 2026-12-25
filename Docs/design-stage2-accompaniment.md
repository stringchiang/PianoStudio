# 階段 2 設計規格:伴奏實現 v1(規則式 voicing → MIDI → music21 → 譜 PDF)

> 日期:2026-12-25|狀態:**v1 已實作 + 獨立驗收 12/12 PASS(2026-12-25)**;結果見 README「階段 2 驗收記錄」
> 上游:README「階段 2」與 `Docs/project-state.md` 待辦 7;技術依據 `research/accompaniment-chord-survey.md` D.1(規則式起點)、E.3 [6][7](管線)、G.4(分層原則)、I 章階段 2(里程碑)。
> 實作檔:`stage2_arrange.py`(新檔,單檔 CLI,沿用 stage1 系列慣例;**不得修改任何既有管線檔**,紅線見 §11)。

## 1. 目標與動機

把 A2 平滑路徑(stage1_smooth HMM+snap,產品路徑已定案)的和弦序列 + beat grid,
變成「可彈奏的鋼琴伴奏譜」:**MIDI + MusicXML + PDF + 人工校訂清单**。

定位(survey G.2):伴奏實現是**純推測**(規範性產物)——原錄音可能沒有鋼琴聲部;
同一和弦進行有多種「正確」voicing。本工用**慣例先驗**(規則式,survey D.1)做 v1:
deterministic、可控、易除錯,interface 保留「style slot → 具體音符」兩段式空間(v2, survey D.3)。

**里程碑**(survey I 章階段 2):端到端「音訊→和弦譜 PDF」對 **10 首歌**稳定可用;
產出**人工校訂清单**。本規格把 10 首定為:**熟悉的 7 首 + RWC 3 首(P041/P062/P079)**
(使用者拍板 2026-12-25;RWC 三首選自 A2 分數表高分區,P041 兼測試七和弦/複雜標籤處理)。

**使用者決定(2026-12-25 拍板)**:
1. PDF 工具鏈 = **winget 裝 MuseScore 4**(Musescore.Musescore 4.7.8);管線 = music21 → MusicXML → `MuseScore4.exe -o out.pdf in.musicxml`(Windows converter mode,已查證官方 handbook 支持純 CLI、不需 GUI)。
2. 測試曲 = 熟悉的 7 首(先補跑 A2 平滑)+ RWC 3 首。

**不做**(明確排除):旋律抽取/lead sheet(階段 3)、學習式伴奏 AccoMontage2(階段 4)、
低信心段落 harmonization 補完(待辦 10,依赖偵測層證據輸出設計)、可编辑 UI(後期)、
WAV 音訊預渲染(使用者音痴、不以耳朵驗收;timing-faithful 聽驗仍可用既有 `stage0_render.py`)。

## 2. 輸入 / 輸出

### 輸入

A2 平滑 JSON(`stage1_smooth.py` snap 臂輸出,schema 同 stage0 + `smoothing` 區塊):

- **熟悉的 7 首**(`audio/` + `results/` baseline):需先補跑平滑——
  `stage1_smooth.py --audio-dir audio --baseline-dir results --only <7 stems> --snap-out-dir results\test-smooth-snap`
  (7 首 stem:adele-someone-like-you、beethoven-sonata-28-op101-mvt1、beethoven-sonata-28-op101-mvt2-march、
  kevin_macleod-carefree、kevin_macleod-heartbreaking、kevin_macleod-sneaky-snitch、rihanna-stay;
  音檔檔名與 JSON stem 吻合,`find_audio` 支援 .mp3/.ogg;--only 的精確配對語意實作時驗證)。
  **实测註(2026-12-25)**:stage1_smooth 的 `--only` 只收 RWC 形 id(`RE_SONG_ID=^(?:RWC_)?P\d{1,4}$`),
  上面指令照跑会报错——實際做法是 scratch wrapper(import 後 monkey-patch `normalize_song_id` 放行非 RWC stem,
  其餘邏輯全沿用;stage1_smooth.py 本体零更動,凍結快照佐證)。`--only` 支援非 RWC stem 属未来 CLI 擴充
  (階段 1 邊界、需另行授權)。
- **RWC 3 首**:`results/rwc-smooth-snap/RWC_P041.json`、`RWC_P062.json`、`RWC_P079.json`(已存在,唯讀)。

用到的欄位:`chords`(start/end/chord)、`beats`、`downbeats`、`tempo_bpm_estimate`、`n_measures`、`smoothing`(校訂清单引用)。

### 輸出(每首一個目錄)

```
results\stage2-v1\<song_id>\
    <song_id>.mid            # pretty_midi/music21 匯出,quantized 網格(見 §8)
    <song_id>.musicxml       # music21 匯出(可匯入 MuseScore 人工校訂)
    <song_id>.pdf            # MuseScore 4 CLI 轉換
    proofread.md             # 人工校訂清单(§10)
    arrangement.json         # 中間決策 + 約束檢查 + round-trip 狀態(機器可讀,验收用)
```

`song_id` = JSON stem(RWC_P041 / adele-someone-like-you / ...)。

## 3. 管線總覽

```
A2 JSON(chords + beats + downbeats)
  → [A] 標籤解析(Harte → root pc + 音程集合;inventory + fallback,§4)
  → [B] 小節構造(downbeat → 小節邊界;拍號估計;§5)
  → [C] 和弦→小節分配與跨線切割(§5)
  → [D] voicing engine:候選生成(可彈性約束)→ voice-leading DP(§6)
  → [E] 節奏音型(pattern:stab 預設 / arp;§7)
  → [F] music21 Score(大譜表、拍號、調號、tempo)→ MIDI + MusicXML(§8)
  → [G] MuseScore 4 CLI → PDF;校訂清单 + arrangement.json(§9/§10)
```

[A]–[E] 是純資料变换(無外部工具依赖);[F] 只靠 music21;[G] 靠 MuseScore 4(外部 app)。

## 4. 標籤解析與詞彙涵蓋

- **記法**:BTC Harte(170 類詞彙,`Root:quality`;裸 root = major;`X`/`N` = 無和弦)。
  解析器吃 `root[:quality]`,root 對照表沿用 `stage0_render.py` 的 17 個升/降名(不 import——
  stage2 保持自足,stage0_render 定位是 v0 預覽;fallback 慣例一致)。
- **inventory 先行**(實作 step 1):對 10 首輸入 JSON 輸出 unique 標籤清單 + 計數,
  確認 voicing engine 的品質表**實際涵蓋全部出現過的標籤**;缺哪個補哪個(數據驅動,不猜)。
- **品質表**:至少 maj/min/7/maj7/min7/dim/dim7/aug/sus4/sus2/6/min6(對照 stage0_render QUALITIES +
  inventory 結果);9 類以上若出現見 §6 省略政策。
- **未知品質 fallback**:根音+[0,3,7](與 stage0_render 同慣例)+ **記帳**(proofread.md 標籤清單標記,
  arrangement.json `fallbacks` 欄)。**禁止**無聲吞掉。
- **N/X 段**:預設 **rest**(譜面留白——忠於證據;N 多見於 intro/outro/breakdown)。
  CLI `--n-policy {rest,hold}`;`hold` = 延續前一個和弦 voicing 並在 proofread.md 標 `inferred`
  (G.4 信心驅動原則:hold 是推測,必须標記)。

## 5. 節拍網格與小節構造

- **小節 = 相鄰 downbeat 之間**(小節數 = len(downbeats),與 `n_measures` 一致;P001 實測 115=115)。
  不用 `n_measures` 反推邊界——downbeat 陣列本身就是邊界。
- **拍號估計**:相鄰 downbeat 的 beat 數(由 `beats` 陣列索引差)取中位数,吸附到 {2,3,4,5,6};
  無法吸附(如半速锁定的 8)→ 用 4/4 並把逐小節實際 beat 數異常全數記帳(proofread.md)。
  **已知壓力案例**:Beethoven mvt1(beat grid 锁半速 83≈161÷2,stage0 記錄)——不修正 grid,
  異常如實進校訂清单(譜是規範產物,但輸入 grid 的病要誠實標註)。
- **和弦→小節分配**:每个 chord 段依 beat 索引落點分配到小節;
  **跨小節線→在線處切割**(後段重新觸發;切割點進 arrangement.json);
  段內無 beat(理論上 A2 已 snap,邊界殘量)→ 就近吸附到最近 beat,無 beat 可用→段首量化,記帳。
- **BPM/tempo**:median(beat diff)→ 60/median IBI;寫進 music21 MetronomeMark(§8)。
  `tempo_bpm_estimate` 欄位僅交叉核對(已知粗估,stage0 記錄)。

## 6. Voicing engine(核心)

**LH(左手)**:根音 @ [C2, B2](midi 36–47),每小節根音發音(拍見 §7);v1 不做 LH 轉位/根音省略
(bass 清晰優先;survey D.1「LH=根音(或根+五度)」取根音)。

**RH(右手)候選生成**:對每个和弦的音程集合,生成所有满足約束的 voicing:
- 音數 ≤ **5**;span ≤ **12** 半音(八度內);最低音 ∈ [C4, B5](midi 60–83);
- 全部和弦音在場(不任意省略);**音數 >5 時省略政策**:先丟 9/11 類延伸音、再丟五度,記帳;
- 候選池 = close position × 三個八度窗口 × 轉位排列(列舉後過濾,確定性排序)。

**Voice-leading DP**(對 RH 序列,與 stage1 平滑同精神——log-space、deterministic):
- 狀態 = 各和弦的合法 voicing;轉移代價 = 聲部對齊後 Σ|Δmidi|(排序後逐聲部配對)
  + 單聲部跳進 >7 半音每条 +2 惩罚;共同音保留由 Σ|Δ| 自然 rewarded。
- 首和弦:無转移代價(候選內部确定性 tie-break:cost 字典序 → voicing 數值元組字典序)。
- numpy 矩阵广播即可(候選/曲 ≤ 數百,DP 成本可忽略);**先驗參數(跳進惩罚等)写死並註解依据,
  不得在 10 首上扫参**(stage1 §9 紀律延伸)。

**可彈性檢查器**(獨立於生成器,生成後逐和弦驗證;principle:檢查器不與生成器共用實作):
- 每手音數 ≤5(LH ≤2)、RH span ≤12、LH span ≤12、
- **不 cross hands**:min(RH) > max(LH);
- 任一違反 → 該曲 exit code 非零 + arrangement.json `violations` 明細(**不 silently 修**)。
- 依据:survey D.1(pianoize:每手鍵數/span/不 cross;Statistical Piano Reduction:每手 ≤5 音、span<14;
  本規格收紧為 ≤12,先驗)。

## 7. 節奏音型(pattern)

v1 兩個 pattern(共用 voicing engine;interface 即 v2「style slot」的雛形,survey D.3):

- **`stab`(預設)**:LH 根音每小節拍 1 發音(持續至小節尾);RH voicing 在段內**每 beat 重新發音**
  (對齊 beat grid;近似 stage0_render stabs 織度但 voicing/時值正確)。和弦段短於一個 beat 的殘量
  → 併入下一拍或不發音(記帳)。
- **`arp`**:LH 根音拍 1、拍 3 各發音一次;RH voicing 以**八分音符上行分解**(根→三→五→七循环,
  小節尾若遇和弦切換則停在切換點)。分解音高取自 §6 的 voicing(同八度內排列)。

CLI `--pattern {stab,arp}`(預設 stab);10 首里程碑預設全用 stab,arp 抽 2 首驗證即可。arp 驗證跑採獨立 `--out-dir`(如 `results\stage2-v1-arp\`),不覆盖主跑的 stab 產物。

## 8. 譜面與匯出(music21)

- **Score 結構**:Piano(大譜表);RH → treble staff、LH → bass staff;每小節一個 Voice(per staff)。
- **時值**:以拍為單位(beat = 四分音符);小節總拍數 = §5 拍號;切割/殘量對齊到 beat 或八分(arp)。
- **調號**:簡單估計——時長加權最常見 root = 主音;minor 品質時長 >50% → 小調,否則大調;
  `music21.key.Key(tonic, mode)` 寫調號;**音符拼法沿用 BTC 升降名**(v1 不做 key-aware enharmonic
  重拼——列為已知限制/未來工作)。CLI `--key-signature` 可手動覆蓋;估計結果進 proofread.md。
- **MIDI**:music21 `score.write('midi')`(quantized 網格時值,**非**原 beat 時間軸——譜是規範產物;
  A2 已 snap,量化损失極小;timing-faithful 聽驗走既有 stage0_render,不重做)。
- **MusicXML**:`score.write('music/xml')`(人工校訂入口:可匯入 MuseScore 編輯,呼應 survey E.2
  「可编辑格式」原則)。
- **PDF**:MuseScore 4 CLI:`& "C:\Program Files\MuseScore 4\bin\MuseScore4.exe" -o <out.pdf> <in.musicxml>`
  (converter mode;MuseScore 未安裝時 `--no-pdf` 或警告跳過、不阻塞 MIDI/MusicXML 產出)。

### 8.1 Spike 已驗證(2026-12-25,`C:\Temp\opencode\stage2-spike\spike.py` → PASS)

- MuseScore 4.7.8 已裝(winget Musescore.Musescore);exe = `C:\Program Files\MuseScore 4\bin\MuseScore4.exe`;
  `MuseScore4.exe -o spike.pdf spike.musicxml` → exit 0、17.8KB 有效 PDF(`%PDF-1.4`),純 CLI 不需 GUI。
- **music21 10 API 陷阱(实测)**:
  1. 寫出用 `score.write("musicxml", fp=path)`——**沒有** `music21.converter.write`(10.5.2 会 AttributeError)。
  2. `note.pitch = 60`(int)**不會**自動轉 Pitch,deepcopy 时炸 `'int' object has no attribute '_client'`;
     必须 `note.Note(pitch=pitch.Pitch(midi=60))` 或字串 `'C4'`。
  3. **静默陷阱(最陰險,實作期抓到)**:`Pitch(step=, alter=, octave=)` 的 `alter` 被 `**keywords`
     **静默吞掉**——音高掉半音、零報錯;正確參數是 `accidental=`(`.alter` 也無 setter)。
     self-test #7 已加 canary 钉死此行為。
  4. `note.Chord` 不存在——是 `music21.chord.Chord`。
  5. Score→Part→PartStaff 構造在 MusicXML 寫出的 makeNotation 會崩;正确構造 = Score 直接含
     PartStaff×2 + StaffGroup(實測 staves=2 + MuseScore PDF PASS)。
  6. **產出非确定性範圍(驗收期钉死,修正早期口語描述)**:music21 每次導出 MusicXML 随机生成
     part/instrument UUID(4 行差異);MuseScore PDF 差異 = /CreationDate+/ModDate 時戳 + XMP 日期/
     DocumentID UUID + **字型子集物件編號輪換**(26KB 級)——**渲染內容等價**(頁面 content stream
     inflate 後 byte-identical,驗收實證)。驗收口徑:.musicxml/.pdf 不要求 byte-identical(差異僅限
     上列欄位);.mid/arrangement.json/proofread.md 要求 byte-identical(且依赖呼叫路徑寫法一致,見 §15)。

## 9. CLI 規格(`stage2_arrange.py`)

```
python stage2_arrange.py --json-dir results\rwc-smooth-snap --json-dir results\test-smooth-snap `
    --out-dir results\stage2-v1 [--only RWC_P041,P062,adele-someone-like-you]
    [--pattern stab] [--n-policy rest] [--key-signature G#m] [--no-pdf]
    [--limit N] [--self-test] [--force]
```

- `--json-dir` 可重複(10 首來自兩個目錄);`--only` 逗號分隔 song_id(JSON stem 精確配對)。
- resume:輸出目錄已存在且通過 §12 schema 檢查 → 跳過(同 runner 慣例);`--force` 重跑。
- `--self-test`:合成測試(不需 MuseScore/音檔),見 §12。
- stdout 摘要:每首 小節數/和弦段數/notes 數/violations/PDF ok;結尾 aggregate。
- 慣例(沿 stage1 系列):開頭 `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`;
  argparse + Path + type hints;中文註解;PowerShell 不展開 glob(自行展開);
  **行數上限:`rules/common/core.md` 每檔上限 800 行 → 拆多個模組、每檔 <800 行
  (原「單檔 ≤900 行」目標作廢;拆分後不变量 = 10+2 首全部產物 byte-identical)**。

## 10. 人工校訂清单(`proofread.md`,每首一份)

內容(全部數據驅動,不手動填):
1. 輸入:source JSON 路徑、smoothing 區塊摘要(n_segments before/after、snap、recon)。
2. 網格:估計 BPM、拍號、小節數、異常清單(非整數拍/小節、無 beat 和弦段、切割點)。
3. 詞彙:unique 標籤數、**fallback 使用清單**(哪個標籤用了什麼替代)。
4. N/X:段數與總時長(rest 或 hold 政策)。
5. 約束檢查:violations(應為 0;非 0 則此曲验收失敗)。
6. Round-trip:MIDI/MusicXML 重解析結果(§12)。
7. 調號估計結果 + 是否被覆蓋。
8. **輸入品質註記**(常量對照表,来源標注 README 階段 0 驗收記錄):
   heartbreaking(根音符合率 46%、OOD)、sneaky-snitch(60%、OOD)——和弦輸入本身可疑,
   譜面忠实反映輸入、但彈起來「不像」時先怀疑輸入而非 arranger。
9. 目視检查建議:頁數、首尾系統、特殊記號(跨線切割、hold 段)。

## 11. 紅線(不得修改)

`stage0_analyze.py`、`stage0_render.py`、`stage1_rwc.py`、`stage1_evaluate.py`、`stage1_smooth.py`、
`tools/**`、`Datasets/**`、`results/` 下**所有既有檔案**(含 rwc*、b2012*、_smoke)。
新增只限:`stage2_arrange.py`、`results\test-smooth-snap\`(stage1_smooth 新輸出)、`results\stage2-v1\`。
**不新增 pip 套件**(music21 10.5.2 / pretty-midi 0.2.11 已裝);MuseScore 4 = 外部 app,
使用者已核准 winget 安裝(2026-12-25)。凍結檔跑前/跑後 SHA256 比對(驗收項)。

## 12. 自我測試清單(`--self-test`;「測試有牙齒」文化,每項附突變對照)

1. 解析器:裸 root/min/maj7/7/dim/aug/sus4/6/min7/X/N/未知品質→fallback+記帳;壞 root → 報錯。
   突變:把某品質間隔表改錯 → 測試必紅。
2. 候選生成:所有候選满足 §6 約束(span/音數/音域);七和弦候選恰含 4 音。
   突變:放寬約束 → 生成器產出違規候選、檢查器測試變紅。
3. DP:常数和弦序列 → 全曲同一 voicing;C→F→G 序列 → 移動量 ≤ 全根音位置基線;
   同輸入跑兩次 → 輸出 identical(tie-break 确定性)。
4. 可彈性檢查器:合成違規 voicing(span 13、cross hands、6 音)→ 全部抓出。
   突變:檢查器恒 pass → 測試變紅。
5. 小節切割:跨線和弦 → 兩段、總時長守恆、線處重新發音;單小節內和弦 → 不变換。
6. 拍號估計:合成 downbeat 每 4 拍 → 4/4;每 3 拍 → 3/4; irregular → 中位数+旗標。
7. Round-trip:小 Score → 寫 .mid → pretty_midi 重讀 → 音高/時值集合相等;
   寫 .musicxml → music21 重解析 → 相等。
8. 端到端合成:2 小節合成輸入 → 全部產物存在、violations=0、arrangement.json schema 過檢查。
9. 确定性:同輸入重跑 → arrangement.json byte-identical(時間戳欄除外——不寫時間戳)。

## 13. 驗收標準(客觀;使用者音痴,**不依賴耳朵**)

1. `--self-test` 全綠(含突變項,证明測試有牙齒)。
2. **10/10 首**產物齊(mid + musicxml + pdf + proofread.md + arrangement.json)。
3. **0 violations**(可彈性檢查器全數通過;任何一曲非 0 → 该曲验收失敗、如實回報)。
4. Round-trip:MIDI 重讀與 MusicXML 重解析 == arrangement.json 記錄(逐首)。
5. 确定性:全部重跑一次 → arrangement.json 全數 byte-identical。
6. PDF:MuseScore exit 0 + 檔案 >10KB + 頁數 ≥1(頁數以 MuseScore 輸出或 music21 計;實作時定)。
7. 凍結檔 SHA256 跑前/跑後不变(§11 清單)。
8. **獨立驗收**:fresh-context subagent 重跑 + 逐條覆核(階段 1 文化;驗收條件清單式,
   不是「看看做得好不好」)。
9. 使用者目視抽验 1–2 份 PDF(非阻塞;音癡不構成阻塞項,2026-12-21 已明确)。

## 14. 執行順序(實作工單)

0. **工具鏈 spike**:MuseScore 4 安裝完成後,對合成 MusicXML 跑通 `-o out.pdf`(路徑/旗標實測)。
1. **補跑 7 首平滑**:`stage1_smooth.py --audio-dir audio --baseline-dir results --only <7> --snap-out-dir results\test-smooth-snap`(GPU;recon 全過才继续,§6 紀律)。
2. **inventory**:10 首輸入 JSON 的 unique 標籤盤點 → 補齊品質表(§4)。
3. **實作** `stage2_arrange.py` + `--self-test` 全綠。
4. **煙霧**:1 首 RWC + 1 首熟悉曲 → 產物 + proofread.md 肉眼 review。
5. **全量 10 首** stab(arp 抽 2 首)。
6. **獨立驗收**(fresh agent,§13 清單)。
7. **收口**:README「階段 2 驗收記錄」+ `Docs/project-state.md` 更新(主對話做)。

## 15. 已知限制與未來工作(如實)

- 調號/拼法:简单主音估計、不做 key-aware enharmonic 重拼(升記號多的曲風可能偏醜;v1.1 候選)。
- 和弦輸入品質不在本工管轄:heartbreaking/sneaky-snitch 型 OOD 失敗會忠實進譜(校訂清单標註)。
- 拍號/小節异常(半速锁定、phase 錯)如實標註、不修 grid(修 grid 属階段 1 邊界/产品路径問題)。
- v1.1+:key-aware spelling、更多 pattern(harmonic rhythm 可變,survey D.3)、WAV 預渲染、
  hold 政策产品化。v2:style slot 兩段式(survey D.3)、AccoMontage2(階段 4)。
- 待辦 7 的「單一口徑 CLI 整合/posteriors 复用消除双跑 BTC」**不在本工**(可選優化);
  本工定案:**伴奏譜管線的和弦序列輸入 = A2 smooth-snap JSON**(階段 1 产品路徑决定的延续)。
- arrangement.json/proofread.md 的 `source_json` 記錄 CLI 原樣路徑(相對/絕對寫法產生不同字串)
  → byte-identical 依赖呼叫路徑寫法一致;正規化(resolve)属未来小修(專案待辦 12①)。
- arrangement.json `pdf` 欄未記頁數(驗收以頁物件自計 1–7 頁 ≥1 達標);補 pages 欄属未来小修(待辦 12②)。
- 凍結 hash 快照未涵蓋 results 下所有既有目錄(b2012*、_smoke、rwc-pred 等漏網)→ 2026-12-25
  以 mtime 补查:全部凍結目錄零檔案当日觸碰,缺口已閉;未来里程碑快照應納入全部既有目錄。
