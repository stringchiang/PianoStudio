# 階段 1 RWC-Pop 評估回路:GT 端準備報告

日期:2026-12-22|任務:RWC-Pop 前置準備(不碰音檔下載)|狀態:✅ 驗收 5 條全數通過,無阻斷問題

## 0. 結論速覽

1. **GT 就緒**:`Datasets\rwc-gt\` 有 MIREX 官方 100 個 .lab(100% 通過 harness `load_lab`),另收 rwc-annotations 官方 100 個 CSV 於 `Datasets\rwc-gt\rwc-csv\` 供交叉驗證。
2. **對應律成立**:`N###-M##-T##.lab ↔ RWC_P###.csv` 以序號對應,100 組全數驗證:99 組逐值完全吻合、時間差全為 0.000000 s;唯一例外 N089 是一處**記法差異**(`(#9)` vs `(b10)`),mir_eval 五詞彙實測兩者等價(cross=1.0),**不影響計分**。下一工前提安全。
3. **旗標結論**:`--identity` 對 RWC .lab 直接可用(不需改名、不需任何旗標,實測全 corpus 500/500 列 100%);**實際評分(`--pred`)必須 (a) 把 GT 複製成 `majmin/majmin7/majmininv/majmin7inv.lab` 四種檔名、(b) 加 `--lenient-gt`**——strict 模式實測會因詞彙外標籤直接 exit 2(RWC GT 的 majmin 詞彙外時長 7.39%、sevenths 10.11%,無可避免)。
4. 詞彙統計、Top20 標籤、確定性掃描工具(`tools\scan_rwc_gt.py`)、下一工 run recipe 見下文。

---

## 1. GT 盤點(`Datasets\rwc-gt\`)

### 1.1 來源與取得方式(溯源)

| 來源 | repo@commit | 路徑 | 內容 |
|---|---|---|---|
| MIREX 官方(主要) | `ismir-mirex/mirex-evaluation`@`b9fa0b0b32e2145af31f35830f78fc9d09a4301b`(main, depth-1 clone) | `MIREX-public-datasets/audio-chord-estimation/Ground-Truth/RWC-Popular/` | 100 個 .lab → `Datasets\rwc-gt\` |
| RWC 官方標注(交叉驗證) | `rwc-music/rwc-annotations`@`0a1a6c31dbe73a7f5d44f7caef8cd0999402a4c2`(main, sparse checkout) | `01_annotations_preprocessed/chords/RWC-P/` | 100 個 .csv → `Datasets\rwc-gt\rwc-csv\` |

- 授權:rwc-annotations repo 根有 LICENSE = **CC BY-NC 4.0**(與音檔線一致);mirex-evaluation repo 根無 LICENSE 檔(從官方 repo 直接取用,授權隨 upstream)。
- clone 暫存於 `C:\Temp\opencode\{mirex-evaluation,rwc-annotations}`,GT 已複製進 repo,**暫存可刪**。
- 未碰 `Datasets\rwc\`(音檔線專屬)、未下載 RWC-P.zip、未安裝任何套件。

### 1.2 檔案計數與格式

- `.lab`:**100 檔**(`N001-M01-T01.lab` … `N100-M07-T10.lab`),tab 分隔三欄 `start end chord`(秒,≤3 位小數,Harte 記法)。
- `.csv`:**100 檔**(`RWC_P001.csv` … `RWC_P100.csv`),分號分隔,**首行為表頭** `t_start;t_end;chord`,時間 ≤3 位小數且去尾零(如 `16.080`→`16.08`)。
  - ⚠️ 更正先前研究筆記:CSV 解析度是 **≤1 ms(3 位小數)**,不是「10 ms」。
- harness `load_lab` 相容性:**100/100 通過**(無縫隙/重疊/非法標籤;445 個 unique 標籤全部通過 `mir_eval.chord.validate_chord_label`,含 `Gb:maj6`、`G:maj/3`、`A:maj(*3)` 等 RWC 特有記法)。

### 1.3 規模

| 指標 | 值 |
|---|---|
| 總時長 | 24405.0 s(6.78 h) |
| 總事件數 | 13467 |
| unique 標籤 | 445 |
| 每曲時長 | min 136.5 s(N073-M05-T09)/ max 367.4 s(N051-M04-T03) |
| 每曲事件數 | min 40(N062-M04-T14)/ max 216(N095-M07-T05) |

### 1.4 抽查 3 檔前 2 行(原始檔內容)

```
N001-M01-T01.lab:  0.000	0.104	N        | 0.104	1.858	Ab:min
N050-M04-T02.lab:  0.000	0.035	N        | 0.035	0.580	N
N100-M07-T10.lab:  0.000	0.048	N        | 0.048	0.987	G:maj
```

---

## 2. N###↔RWC_P### 對應驗證

**方法**(`tools\scan_rwc_gt.py` 第 [4] 節,全部 100 組而非抽查 3 組):兩側各自解析(CSV 跳表頭、utf-8-sig;lab 空白/tab 切欄)→ 時間標準化為 float(容差 1e-6 s,只吸收浮點誤差)→ 逐列比對 `start/end/chord`(和弦字串精確比對)→ 另驗證 100 組雙射(無未對應 CSV)。

**結果:序號對應律成立。**

| 項目 | 結果 |
|---|---|
| 配對 | 100 組(N### ↔ RWC_P###;M/T 段與配對無關) |
| 完全吻合 | **99 組** |
| 事件數差異 | 0 組(每組兩側列數相同) |
| 最大時間差(全 100 組) | **0.000000 s**(所有時間值 float 級精確相等) |
| 不吻合 | 1 組(N089,見下) |
| 雙射檢查 | 100 CSV 全數被對應,無剩餘 |

**抽查 3 組明細**(≥3 組要求):

| 配對 | 判定 | 列數 | 前 2 列(兩側相同) |
|---|---|---|---|
| N001-M01-T01.lab ↔ RWC_P001.csv | ✅ 吻合 | 134/134 | `0.0/0.104 N`、`0.104/1.858 Ab:min` |
| N050-M04-T02.lab ↔ RWC_P050.csv | ✅ 吻合 | 128/128 | `0.0/0.035 N`、`0.035/0.58 N` |
| N100-M07-T10.lab ↔ RWC_P100.csv | ✅ 吻合 | 154/154 | `0.0/0.048 N`、`0.048/0.987 G:maj` |

**唯一例外 — N089(記法差異,非內容不符)**:

- `N089-M06-T09.lab` 第 28 列(同曲共 5 列:28/30/32/86/88)作 `Bb:maj(#9)`;`RWC_P089.csv` 對應 5 列作 `Bb:maj(b10)`。時間完全相同。
- 這是全 corpus **唯一**一處兩側記法分歧:其餘所有 `#9`/`b9` 類標籤(如 `Db:7(#9)`、`E:7(b9)`、`C#:7(b9,#9)`)兩側字字相同;即 csv 側在這一曲用了孤立記法,MIREX lab 統一為 `(#9)`。
- **語意實測**:`mir_eval` 五詞彙 compare(`Bb:maj(#9)` vs `Bb:maj(b10)`)cross 全 = 1.0(兩self 亦 = 1.0)→ 在計分語意下**完全等價**,不影響任何分數。
- 處置:**以 MIREX .lab 為準**(harness 吃的就是它);CSV 僅供交叉驗證,無須動作。

**結論:下一工可安全用 `RWC_P(\d+)` → `N\1-*.lab` 的正則配對音檔與 GT。**

---

## 3. 詞彙統計(`tools\scan_rwc_gt.py`)

### 3.1 工具與確定性

- 路徑:`tools\scan_rwc_gt.py`(唯讀;重用 `stage1_evaluate.load_lab` 與五詞彙 compare,**統計口徑 = 計分口徑**;詞彙外判定與 harness `validate_gt_labels` 同法:N/X 恒允許,其余 `compare([L],[L]) < 0`)。
- 用法:`.venv\Scripts\python.exe tools\scan_rwc_gt.py`(可加 `--skip-verify`、`--gt-dir`、`--csv-dir`、`--top N`)。
- **確定性已驗**:連跑兩次輸出 SHA256 相同(`0ADD774012E41A5892CC0C3D175FAC8B800ED16A0BE8ED4BF7799C50F1D68770`)。
- Exit code:0 = 全解析通過且對應全吻合;**1 = 有結構性問題——現行預期為 1,僅因 N089 記法差異(見 §2),無其他問題**。

### 3.2 每詞彙統計(全 corpus 13467 events / 24405.0 s)

「詞彙外(OOV)」= 該詞彙下無法映射 → 計分時**排除、不進分母**(MIREX 規則)。

| 詞彙 | OOV events | OOV ev% | OOV 時長 | **OOV 時長%(=排除率)** | OOV unique 標籤 |
|---|---:|---:|---:|---:|---:|
| root | 0 | 0.00% | 0.0 s | **0.00%** | 0 |
| majmin | 1135 | 8.43% | 1804.1 s | **7.39%** | 166 |
| sevenths | 1542 | 11.45% | 2467.5 s | **10.11%** | 203 |
| majmin_inv | 1135 | 8.43% | 1804.1 s | **7.39%** | 166 |
| sevenths_inv | 1542 | 11.45% | 2467.5 s | **10.11%** | 203 |

- 可計分時長:majmin 系 22600.9 s(92.61%)、sevenths 系 21937.5 s(89.89%)、root 100%。
- `majmin_inv`/`sevenths_inv` 的 OOV 集與非 inv 版完全相同(slash 和弦 `/3`、`/5` 在兩個詞彙都可映射;inv 詞彙的差異只體現在「不同和弦間」的 bass 比對,不影響自我映射判定)。
- **majmin 詞彙外標籤 Top(按時長)**:`Bb:maj/2`(44ev/93.5s)、`G:maj/2`(29/80.9)、`G:sus4`(47/74.8)、`C:sus4(b7)`(31/64.6)、`G:sus4(b7)`(50/62.1)、`B:sus4`(30/58.7)、`A:maj(*3)`(28/51.9)、`A#:dim`(29/45.1)、`F#:sus4(b7)`(33/42.4)、`F#:sus2`(22/40.8)…(共 166 種)
- **sevenths 詞彙外另增**:`G:maj6`(50/87.6)、`Bb:maj6`(50/83.5)、`F:maj6`(33/68.1)…(共 203 種;`maj6` 在 majmin 下可摺成 maj 核心、不算 OOV)
- **逐曲警告**:排除率逐曲差異极大——如 N041-M03-T09 在 majmin 下 170.1 s 只有 57.6 s 可計分(**66% 排除**,因大量 `*3` 類標籤);corpus 級 WCSR 時長加權後無礙,但**單曲分數的證據基礎可能很薄**,解讀單曲分數時要看「可計分」欄。

### 3.3 全 GT unique 標籤 Top 20(共 445 種)

| # | 標籤 | events | ev% | dur_s | dur% |
|---:|---|---:|---:|---:|---:|
| 1 | G:maj | 834 | 6.19% | 1487.8 | 6.10% |
| 2 | C:maj | 692 | 5.14% | 1297.1 | 5.31% |
| 3 | F:maj | 657 | 4.88% | 1023.1 | 4.19% |
| 4 | D:maj | 560 | 4.16% | 1153.8 | 4.73% |
| 5 | A:maj | 489 | 3.63% | 922.8 | 3.78% |
| 6 | A:min | 377 | 2.80% | 734.0 | 3.01% |
| 7 | Eb:maj | 373 | 2.77% | 707.4 | 2.90% |
| 8 | Bb:maj | 322 | 2.39% | 627.9 | 2.57% |
| 9 | A:min7 | 313 | 2.32% | 487.1 | 2.00% |
| 10 | E:min7 | 300 | 2.23% | 565.4 | 2.32% |
| 11 | N | 263 | 1.95% | 606.7 | 2.49% |
| 12 | D:min7 | 240 | 1.78% | 400.4 | 1.64% |
| 13 | B:min | 229 | 1.70% | 450.8 | 1.85% |
| 14 | G:min7 | 221 | 1.64% | 422.7 | 1.73% |
| 15 | E:maj | 215 | 1.60% | 515.0 | 2.11% |
| 16 | B:min7 | 203 | 1.51% | 336.0 | 1.38% |
| 17 | E:min | 191 | 1.42% | 418.5 | 1.71% |
| 18 | Ab:maj | 191 | 1.42% | 339.5 | 1.39% |
| 19 | B:maj | 175 | 1.30% | 306.6 | 1.26% |
| 20 | F#:min7 | 168 | 1.25% | 272.2 | 1.12% |

(完整 445 種盤點與各詞彙 OOV 明細:重跑 `tools\scan_rwc_gt.py` 即得。)

---

## 4. harness 相容性實測(`stage1_evaluate.py`,唯讀、未改)

### 4.1 `--identity`(GT 自我一致性)

| 測試 | 指令 | 結果 |
|---|---|---|
| (a) strict(無 `--lenient-gt`) | `stage1_evaluate.py Datasets\rwc-gt\N041-M03-T09.lab Datasets\rwc-gt\N001-M01-T01.lab --identity` | **exit 0,不報錯**;兩檔 × 五詞彙 CSR/MeanSeg 全 100.00% |
| (b) `--lenient-gt` | 同上 +`--lenient-gt` | exit 0,輸出與 (a) 相同 |
| (c) 全 corpus | `stage1_evaluate.py Datasets\rwc-gt --identity --json …` | **exit 0;100 檔 × 5 詞彙 = 500/500 列 CSR=100%、MeanSeg=100%;corpus WCSR 五詞彙全 1.0** |

- **原始碼依據**:identity 分支(`stage1_evaluate.py:466-480`)直接 `load_lab` + `score_vocabulary`,**不調用 `validate_gt_labels`**→ strict/lenient 在 identity 模式下無差別;`--lenient-gt` 只影響 `--pred` 模式(`:481-491` → `evaluate_lab_file`)。
- 全 corpus identity 的排除時長(majmin 1804.1 s / sevenths 2467.5 s)與 §3.2 掃描獨立算出的 OOV 時長**完全一致**——兩套計算互為印證。
- 注意 N041 在 majmin 下「可計分 57.6 s / 排除 112.6 s」:identity 分數仍是 100%(排除區不進分母),但這是 §3.2 所說「單曲證據基礎薄」的實例。

### 4.2 `--pred`(實際評分路徑;本工加測,作為旗標結論依據)

以 N041(majmin OOV 事件最多:60 個)複製為 `majmin.lab` 測試:

| 測試 | 結果 |
|---|---|
| strict(無 `--lenient-gt`) | **exit 2**:`錯誤:…majmin.lab: 60 個 GT 標籤不在 majmin 詞彙內,例:A:maj(*3)(行2), …請確認 GT 檔與詞彙匹配(或加 --lenient-gt 改为排除計分)` |
| `--lenient-gt` | **exit 0**:警告降為 stderr,root+majmin CSR 全 100.00%(排除 112.6 s 不進分母) |
| 原始檔名 `N041-M03-T09.lab` + `--pred` | **exit 2**:`無法由檔名推斷詞彙;支援的 GT 檔名:majmin, majmin7, majmininv, majmin7inv(.lab)` → **RWC 原檔名不能直接餵 `--pred`,必須改名/複製成四個 vocab stem** |

### 4.3 旗標結論(下一工照此執行)

| 用途 | 指令組合 |
|---|---|
| GT 自我檢查/回歸門 | `stage1_evaluate.py Datasets\rwc-gt --identity`(不需改名、不需旗標;預期全 100%) |
| 實際評分 | GT 端先複製成 `majmin.lab`/`majmin7.lab`/`majmininv.lab`/`majmin7inv.lab` 四檔名(同內容),每曲每詞彙:`stage1_evaluate.py <vocab.lab> --pred <系統輸出.lab> --lenient-gt --json <out.json>`;**`--lenient-gt` 必加**(strict 必死);root 分數隨 majmin/majmin7 執行自動附帶 |

---

## 5. 下一工 run recipe(音檔解压後照跑)

> 前提:另一線已把 `Datasets\rwc\RWC-P.zip`(4.07 GB,CC BY-NC 4.0)解压完成。本工未碰該目錄。
> 環境:一律 `D:\Code\PianoSheet\.venv\Scripts\python.exe`;工作目錄 `D:\Code\PianoSheet`。
> 技巧:若要把含中文的輸出 redirect 到檔,先 `[Console]::OutputEncoding=[Text.Encoding]::UTF8`,否則 cp950 會亂碼。

**Step 1 — 音檔盤點(確認命名/副檔名)**

```powershell
Get-ChildItem Datasets\rwc\<解压目錄> -Recurse -Filter "RWC_P*" | Select-Object -First 5 Name, Length
# 預期 RWC_P001…RWC_P100;副檔名推測 .wav(未確認,見 §6-Q1)
```

**Step 2 — 配對規則(已驗證,§2)**

```
音檔 RWC_P(\d+)  ↔  GT: Datasets\rwc-gt\N$1-M*-T*.lab   (序號即對應;M/T 段與配對無關)
例:RWC_P001.wav ↔ N001-M01-T01.lab;RWC_P089 ↔ N089-M06-T09
```

**Step 3 — stage0 分析(BTC + Beat This)**

```powershell
# 單曲試跑(先做 Q2/Q3 驗證):
.venv\Scripts\python.exe stage0_analyze.py "<音檔目錄>\RWC_P001.wav" -o results\rwc
# 批次(expand_inputs 支援目錄;100 曲):
.venv\Scripts\python.exe stage0_analyze.py "<音檔目錄>" -o results\rwc
# 輸出:results\rwc\RWC_P001.json(…);預設 BTC 170 類 large_voca(不要加 --majmin,
# MIREX 校準值是完整詞彙系統輸出;五詞彙的分數由 GT 端映射產生)
```

**Step 4 — JSON → 預測 .lab(下一工需新寫小工具,如 `tools\rwc_json2lab.py`)**

stage0 只出 JSON(`chords: [{start, end, chord}, …]`,秒),**沒有 .lab 輸出**;且 harness `load_lab` 對預測檔同樣要求**無縫隙/無重疊/端點單調**。轉換器必須:

1. 讀 `results\rwc\RWC_P###.json` 的 `chords[]`,輸出 `start\tend\tchord`(Harte);
2. 排序 + 邊界正規化(相接);**縫隙填 `N`**(見 §6-Q4;不要 hold 前一個和弦);
3. 每個標籤過 `mir_eval.chord.validate_chord_label`;BTC 輸出具體記法**未實測**(§6-Q3),第一首先檢查,不合法則需要映射表;
4. 建議同時輸出對照摘要(段數、總時長、與 GT 時長差)供時間軸對齊檢查(§6-Q2)。

**Step 5 — GT 端四 vocab 複製(每曲 4 檔名、同內容)**

```powershell
# 以 N001 為例(其餘 99 曲同 pattern;可寫成迴圈):
New-Item -ItemType Directory -Force results\rwc-gt-vocab\N001 | Out-Null
Copy-Item Datasets\rwc-gt\N001-M01-T01.lab results\rwc-gt-vocab\N001\majmin.lab
Copy-Item Datasets\rwc-gt\N001-M01-T01.lab results\rwc-gt-vocab\N001\majmin7.lab
Copy-Item Datasets\rwc-gt\N001-M01-T01.lab results\rwc-gt-vocab\N001\majmininv.lab
Copy-Item Datasets\rwc-gt\N001-M01-T01.lab results\rwc-gt-vocab\N001\majmin7inv.lab
```

**Step 6 — 計分(每曲 × 4 詞彙;`--lenient-gt` 必加)**

```powershell
.venv\Scripts\python.exe stage1_evaluate.py results\rwc-gt-vocab\N001\majmin.lab    --pred results\rwc-pred\N001.lab --lenient-gt --json results\json\N001_majmin.json
.venv\Scripts\python.exe stage1_evaluate.py results\rwc-gt-vocab\N001\majmin7.lab    --pred results\rwc-pred\N001.lab --lenient-gt --json results\json\N001_sevenths.json
.venv\Scripts\python.exe stage1_evaluate.py results\rwc-gt-vocab\N001\majmininv.lab  --pred results\rwc-pred\N001.lab --lenient-gt --json results\json\N001_majmininv.json
.venv\Scripts\python.exe stage1_evaluate.py results\rwc-gt-vocab\N001\majmin7inv.lab --pred results\rwc-pred\N001.lab --lenient-gt --json results\json\N001_seventhsinv.json
# root 分數附在第一、二條的輸出裡(majmin/majmin7 皆自動計 root)
```

- 100 曲 × 4 = **400 次呼叫**(`--pred` 是單檔,無法多曲共用一次呼叫);建議下一工寫批次 runner(本工限制只新增 GT 目錄/掃描腳本/報告,未建 runner)。
- **corpus WCSR 彙總注意**:harness 的 WCSR 只在「單次呼叫內的檔案集合」聚合(`aggregate_wcsr`,`stage1_evaluate.py:337-351`)。逐曲呼叫後,corpus 級分數要自己從 100 個 JSON 聚合:`Σ(CSR_i × gt_duration_i) / Σ gt_duration_i`(與 harness 同公式;`csr=None` 的曲跳過)。
- 執行前先跑門檢:`stage1_evaluate.py results\rwc-gt-vocab\<曲>\majmin.lab --identity` 應全 100%(GT 複製過程未損壞)。

**Step 7 — 校準期待值(MIREX 2026,RWC-Popular MajMin,供對照非義務)**

Chordino 77.78 / MuQ-BTC 86.65 / ChordFormer 87.70(曾在那個集訓練)/ SLASH 89.02。
注意:官方計分用 MusOOEvaluator,本 harness 用 mir_eval 比較函數(harness docstring 主張語意對齊,但 RWC 的特異記法——`*3`、`maj/2`、`sus4(b7)`、`maj6` 等——的排除/映射行為若有分歧,分數會有系統性差異)。期待**近似可比**,不是逐小數點一致。

---

## 6. 未决問題與假設

| # | 問題 | 現況/建議 |
|---|---|---|
| Q1 | **音檔副檔名/目錄結構**:`RWC_P###` 命名来自 changelog,副檔名推測 `.wav`、未實測(zip 未到,本工未碰 `Datasets\rwc\`) | Step 1 確認;配對邏輯用 `RWC_P(\d+)` 正則,與副檔名無關 |
| Q2 | **時間軸對齊假設**:假設 GT `t=0.0` = 音檔起點(RWC 標注做在原始帶上;若 zip 內就是原始音檔,應成立) | 第一首驗證:比對 BTC 前幾段與 GT 前幾列(如 N001 GT 首個非 N 和弦在 0.104 s);若有系統性偏移 → 在 json2lab 做全局平移,並記錄偏移量 |
| Q3 | **BTC 170 類輸出的記法**:JSON `chords[].chord` 是否為合法 Harte(如 `C:maj` 而非其他写法)**未實測**(無音檔) | 第一首 json 出爐即抽驗;不合法 → 寫映射表(新工具),映射後仍需過 `validate_chord_label` |
| Q4 | **預測縫隙填充策略**:BTC 分段可能不連續;建議填 `N`(語意誠實:GT N 區間會 match、GT 和弦區間算 mismatch);**不要** hold 前和弦(偏置分數)。另一極端是裁剪預測範圍到 GT 範圍(harness `adjust_intervals` 也會做) | json2lab 實作時定案;第一首人工抽查填充量 |
| Q5 | **`*` 記法語意**(`A:maj(*3)`、`Ab:min(*b3,*5)` 等,RWC 特有):手邊文件無定義;實測 mir_eval 全部可解析,部分在 majmin/sevenths 下 OOV(排除) | 不影響本回路(照 MIREX 排除規則計分);若與官方分數對不上,這是候選原因之一 |
| Q6 | **N089 `(#9)`/`(b10)` 記法差異** | 已解:mir_eval 五詞彙實測等價(cross=1.0);以 MIREX lab 為準;無須動作 |
| Q7 | **單曲排除率極端案例**(N041 majmin 下 66% 時長被排除) | 解讀單曲分數必看「可計分」欄;corpus WCSR 時長加權後影響已被稀釋 |
| Q8 | clone 暫存 `C:\Temp\opencode\{mirex-evaluation,rwc-annotations}` 與探測腳本(`rwc_probe*.py` 等) | 全在 repo 外,可任意刪除;GT 本體已入 `Datasets\rwc-gt\` |

---

## 7. 本工新增/修改檔案清冊

**新增(僅此三類,符合限制)**:

1. `Datasets\rwc-gt\N001-M01-T01.lab` … `N100-M07-T10.lab`(100 檔,MIREX 官方 GT)
2. `Datasets\rwc-gt\rwc-csv\RWC_P001.csv` … `RWC_P100.csv`(100 檔,rwc-annotations 官方,交叉驗證用)
3. `tools\scan_rwc_gt.py`(掃描 + 對應驗證,確定性,唯讀)
4. `research\stage1-rwc-prep.md`(本報告)

**未動**:`stage1_evaluate.py`、`stage0_analyze.py`、`stage0_render.py`、`tools\` 既有三檔、`requirements.txt`、`Datasets\rwc\`(音檔線專屬)、`Datasets\mcgill-billboard\`。未安裝任何套件、未下載 RWC-P.zip。

**重現指令**:

```powershell
.venv\Scripts\python.exe tools\scan_rwc_gt.py                                   # 掃描+驗證(exit 1 屬預期:N089 記法差異)
.venv\Scripts\python.exe stage1_evaluate.py Datasets\rwc-gt --identity          # 全 corpus GT 自我檢查(預期全 100%)
```
