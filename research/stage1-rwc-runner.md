# 階段 1 RWC-Pop 端到端評估回路:轉換器 + runner 報告

日期:2026-12-22|任務:json2lab 轉換器 + RWC 批次 runner + smoke test|狀態:✅ 驗收 6 條全數通過,無阻斷問題

## 0. 結論速覽

1. **`tools\json2lab.py` 建成**:stage0 JSON → MIREX .lab(縫隙填 N、重疊修剪、標籤驗證、寫入前自我檢查)。自我測試 18/18;`results\` 全部 7 首 JSON 實測 **7/7 成功产出且過 harness 驗證**(load_lab + `--identity` 端對端)。
2. **BTC 170 類記法合法性結論(prep §6-Q3 結案)**:7 首 JSON 共 1205 事件、74 unique 標籤,**0 個被 `validate_chord_label` 拒绝**。BTC 用純根音(`F`、`A#`)表大三和弦——mir_eval 原生把無 quality 標籤解析為 major(`CHORD_RE` quality 部可選;`split()` 文件 `'C' -> ['C','maj',{},'1']`;實測 `F ≡ F:maj` 五詞彙成立)。**不需要映射表**。
3. **`stage1_rwc.py` 建成**:盤點→配對→stage0(單次批次 subprocess)→json2lab(subprocess)→GT 四詞彙 staging→計分→逐曲表+corpus WCSR。自我測試 31/31。**呼叫模式實測確認:每曲 1 次 harness 呼叫(4 個 staged GT 檔)→ 五詞彙分數;100 曲 = 100 次呼叫,不是 400 次**(prep §5 Step 6 的 400 次配方升級為 100 次)。
4. **smoke test 全過**(§4,15 項):dry-run 盤點/配對/规划/錯誤回報、2 曲 plumbing 端對端(exit 0、表、summary.json、WCSR 獨立複核一致)、resume/--force/--limit/--shift-seconds 行為、stage0 呼叫鏈路失敗路徑。`results\` 顶层與 `Datasets\` 未污染。
5. 音檔到位後只剩機械步驟:解压 → `--dry-run` → 首曲對齊驗證 → 完整跑(§5 指令序列)。

---

## 1. 呼叫模式確認过程(任務要求:以實測為準)

**原始碼依據**(`stage1_evaluate.py`,唯讀):
- `--pred` 模式對每個 GT 檔独立推斷詞彙(`:482` `vocab = infer_vocabulary(gt_path)`);
- root 分數附帶機制(`:485-491`):`if vocab in ("majmin", "sevenths") and not any(root 已算) → evaluate_lab_file(gt_path, "root", ...)`;
- `expand_inputs` 接受多個 GT 檔(`:357-377`),`--json` 的 `files` 列含全部結果(`:505-528`)。
→ 解讀:單次呼叫傳 `majmin.lab majmin7.lab majmininv.lab majmin7inv.lab` 四檔 + 同一個 `--pred`,應得 root/majmin/sevenths/majmin_inv/sevenths_inv 五列。

**實測**(`C:\Temp\opencode\check_harness_call_pattern.py`):N001 GT staging 成四檔名 + handcrafted pred(含純根音 `F`、七和弦、N)+ `--lenient-gt --json` → **exit 0;JSON `files` 5 列、五詞彙齐全;corpus.wcsr 五詞彙**;stderr 4 則 lenient 警告(OOV GT 標籤,預期內)。

**結論:每曲 1 次呼叫即可。** runner 的計分步即採此模式(100 曲 = 100 次 harness 呼叫,每次 ~2-3s)。

**附帶實測**(pure-root 語意,`check_bare_root_semantics.py`,11/11 符合預期):
`majmin(F:maj, F)=1.0`、`sevenths(F:maj7, F)=0.0`(七和弦以內精確)、`majmin(F:maj6, F)=1.0`(maj6 摺 maj 核心)、預測端 `X`=mismatch(0.0)。

---

## 2. BTC 記法合法性結論(prep §6-Q3 結案)

`C:\Temp\opencode\scan_btc_labels.py` 掃描 `results\` 全部 7 首 JSON:

| 項目 | 結果 |
|---|---|
| 事件總數 | 1205(adele 165 / beethoven×2 235+368 / carefree 139 / heartbreaking 36 / sneaky 145 / rihanna 117) |
| unique 標籤 | 74(12 個純根音 + `:maj6/:maj7/:min/:min6/:min7/:7/:dim/:dim7/:sus4/:aug` + `N`) |
| `validate_chord_label` 拒绝 | **0** |
| 縫隙/重疊/退化/負時間 | **0/0/0/0**(stage0 输出本身連續且單調) |

- BTC large_voca 對大三和弦輸出**純根音**(`F`、`A#`),無 `:maj` 後綴;mir_eval 解析為 major(見 §1),與 GT 的 `F:maj` 直接可比。
- RWC 特有記法(`Gb:maj6`、`C:sus4(b7)`、`A:maj(*3)`)也在 json2lab 自我測試中實測通過。
- **處置:json2lab 只做合法性驗證(非法 → 明確報錯不吞、不寫檔),不做映射。** 若未来某批 BTC 輸出出现非法記法,報錯清單(索引+時間+標籤)就是映射表的輸入。
- 縫隙/重疊處理是防御性路徑(實測 BTC 输出 0 縫隙 0 重疊);邏輯由合成 case 驗證(§4-1)。

---

## 3. 设计决策

### 3.1 json2lab:縫隙/重疊/邊界
- **縫隙填 `N`**(不 hold 前和弦——hold 會偏置分數;prep §6-Q4 定案)。
- **<1ms 縫隙吸附邊界**、不插 N 段:3 位小數格式化空間裡長度 <0.001 的 N 段可能退化(end<=start)被 `load_lab` 拒绝;BTC 邊界在毫秒格點上,<1ms 縫隙本質是浮點噪聲。≥1ms 才插 N。
- **重疊**:前段 end 修剪至後段 start(後者佔勝);修剪後退化則丢弃前段(continues 往前检查,處理多重吞沒)。
- **負時間/退化段**:丢弃並計數;`--shift-seconds S` 先做全局平移 `t → t − S`,平移後完全 ≤0 的段丢弃、部分低於 0 的钳到 0。
- **頭尾不補丁**:harness `adjust_intervals` 會裁剪到 GT 範圍並在範圍外補 N(`stage1_evaluate.py:251-255`),轉換器不需要也不應該知道 GT。
- **寫入前自我檢查**:對格式化後的行驗證(三欄、end>start、相鄰邊界在 3 位小數空間精確相等);不過 → 報錯不寫檔。時間格式 `%.3f`(與 GT 慣例一致);相鄰邊界來自同一 float 值 → 格式化字串必然一致。
- 非法標籤:**先全部驗證再寫檔**;報錯含索引/時間/標籤/最多 20 例,exit 1,不產出任何檔案。

### 3.2 對齊(首曲檢查 + --shift-seconds)
- runner 對**第一首有預測的曲**自動做「首曲對齊檢查」(資訊性,不阻擋計分):GT 前 3 列 vs pred 前 3 列、span 對比、偏移估计 = GT 前 5 個非 N 和弦在 pred ±10s 内同標籤段的 `pred_start − gt_start` 中位數。
- **正值 = 預測比 GT 晚** → 建議 `--shift-seconds S`(平移定義 `t → t − S`)。**不自動修改**(任務要求);找不到可比和弦 → 明確報「無法估计偏移」。
- 實測:合成 +0.25s 平移正確回报 `+0.250s` 與建議指令;不同歌曲(carefree pred vs N001 GT)正確回報「無法估计偏移」。
- **真實偏移待音檔實測**(prep §6-Q2;§5 Step 2 就是為它設計的)。

### 3.3 resume / stale / manifest
- 四段產物各自「存在且完整」判斷:stage0 JSON(可解析+chords 非空)、pred .lab(存在)、staging(4 檔且大小 == 來源 GT)、計分 JSON(可解析+files 非空)。
- `--force`:**全部作廢含 stage0**(昂貴;只重計分請刪 score-dir,只改平移用 `--shift-seconds`)。
- `--shift-seconds` 改变 → `score-dir\pipeline_state.json`(manifest)记录的平移量不符 → **强制重转换+重计分**(stage0 JSON 不受平移影響,仍复用)。實測:0→0.25 觸發重做;同值重跑全复用。
- 無 manifest(首次執行)= 不 stale:既有完整結果照樣复用(符合「預設跳過」)。
- Ctrl+C → exit 130,提示「resume 状態在磁盤上,直接重跑即可续跑」。
- stage0 批次部分失败 → 已产出 JSON 由下次 resume 识别;仍缺 JSON 的曲记入失败、其他曲继续、exit 1。

### 3.4 stage0 呼叫
- **單次批次 subprocess**(所有缺 JSON 的曲一次呼叫,模型只載入一次;`--preview 0` 減噪;`--device` 轉發;stdout/stderr 继承讓進度直接可見)。
- 100 音檔路徑 ~7KB 指令列,遠低於 Windows 32KB 限制。
- JSON 檔名兼容:先找正規化 `RWC_P###.json`,再找音檔 stem `.json`(stage0 以 stem 命名)。

### 3.5 計分呼叫
- 每曲:`stage1_evaluate.py <4 個 staged GT> --pred <pred.lab> --lenient-gt --json <score-dir\RWC_P###.json>` → 五詞彙。
- `--lenient-gt` **必加**(RWC GT 詞彙外時長 majmin 7.39%/sevenths 10.11%,strict 必 exit 2;prep §4.2)。
- harness 输出 capture:成功只印簡潔逐曲行(五詞彙分數 + majmin 排除時長 + lenient 警告數,實測每曲 4 則警告=4 個 GT 檔各一則,預期內);失败印 stderr/stdout 末行。
- staging 完整性(4 檔+大小比對)取代 prep §5 Step 6 的 identity 門檢——harness 每次呼叫自己也会 `load_lab` 驗證 GT,雙重保護。

### 3.6 corpus WCSR 聚合
- runner `aggregate_wcsr` 複製 harness 公式(`stage1_evaluate.py:337-351`):**逐詞彙 Σ(CSR_i×dur_i)/Σdur_i,csr=None 的曲跳过**(不進分母)。
- dur 用 `gt_duration_s`(與 harness 同欄位);注意 harness 單次呼叫内的 WCSR 欄只聚合該呼叫的檔,逐曲呼叫後**必須**由 runner 聚合——這就是本設計存在的原因。
- 雙重驗證:合成(10s@100%+10s@50% → 75%,self-test)＋真實數據(plumbing 2 曲計分 JSON 獨立重算,與 summary.json 一致到 1e-12,§4-8)。

### 3.7 目錄配置(預設值;全在 `results\` 子目錄,顶层不污染)
| 產物 | 預設路徑 | 旗標 |
|---|---|---|
| stage0 JSON | `results\rwc\` | `--json-dir` |
| 預測 .lab | `results\rwc-pred\RWC_P###.lab` | `--pred-dir` |
| GT staging | `results\rwc-gt-vocab\RWC_P###\{majmin,majmin7,majmininv,majmin7inv}.lab` | `--staging-dir` |
| 計分 JSON/summary/manifest | `results\rwc-scores\` | `--score-dir` |
| GT 來源(唯讀) | `Datasets\rwc-gt\` | `--gt-dir` |

---

## 4. smoke test 證據(15 項全過;產物在 `results\_smoke\`,scratch 在 `C:\Temp\opencode\`)

| # | 測試 | 結果 |
|---|---|---|
| 1 | `json2lab --self-test`:縫隙填 N/重疊修剪/頭尾不補丁/平移钳截/空 chords/非法標籤(報錯+不寫檔)/RWC 特有記法+純根音/<1ms 吸附/CLI 端對端(成功+exit 1);所有成功輸出過 `load_lab` | **18/18 PASS** |
| 2 | `results\` 7 首 JSON → json2lab → `load_lab` + harness `--identity`(subprocess) | **7/7 OK**(165/235/368/139/36/145/117 段;產物 `results\_smoke\btc-labs\`) |
| 3 | `stage1_rwc --self-test`:WCSR 公式(75% 例+None 跳过+與 harness 交叉)/盤點(遞归/副档名/重複/零命中報錯)/配對(双射/正規化/缺 GT/limit)/指令构造/manifest stale/JSON 完整性/staging 完整性/對齊檢查(+0.25s 例) | **31/31 PASS** |
| 4 | dry-run 空目錄 | exit 2,錯誤含扫描數+副档名清單+「確認解压已完成」 |
| 5 | dry-run 不存在的目錄 | exit 2,「音檔目錄不存在」 |
| 6 | dry-run 假音檔×2+真 GT | exit 0;规划列出 stage0 批次指令/staging/計分指令範例/WCSR 计划 |
| 7 | dry-run + 無 GT 的 P999 | `[錯誤] 1 首音檔找不到對應 GT(P999)` + exit 2 |
| 8 | **2 曲 plumbing 端對端**(carefree/rihanna JSON 预置為 P001/P002 + 佔位音檔 + 真 N001/N002 GT;分數無意義只證管线) | **exit 0**;逐曲五詞彙;對齊檢查正確回報「無法估计偏移」(不同曲);表+corpus WCSR+summary.json;lenient 警告每曲 4 |
| 9 | WCSR 獨立複核(直接讀 2 個計分 JSON 重算 vs summary) | 五詞彙+dur **全部一致(1e-12)** |
| 10 | resume 重跑 | 转换/staging/计分全「复用」,exit 0,WCSR 不變 |
| 11 | `--shift-seconds 0.25` | manifest stale → 重转换+重计分;P001 首段平移後全負正确丢弃、第二段钳到 0(139→138 段) |
| 12 | 同 shift 重跑 | 全复用(manifest 已更新) |
| 13 | `--force` dry-run | stage0 也作廢(已有 0/2 → 需跑 2) |
| 14 | `--limit 1` dry-run | 只取 P001 |
| 15 | **stage0 呼叫鏈路實測**(佔位音檔→模型載入成功→stage0 讀檔失败 exit 1) | runner 明確回報「stage0 exit=1」+「仍缺 1 首 JSON:RWC_P001」+跳過該曲+失败摘要+exit 1(產物 `results\_smoke\stage0-wiring\`) |
| — | `results\` 顶层/`Datasets\rwc\` 檢查 | 未污染(顶层只多 `_smoke\`;`rwc\` 仍只有 changelog.txt+RWC-P.zip) |

---

## 5. 下一工:音檔到位後的完整指令序列

> 前提:另一線已完成 `Datasets\rwc\RWC-P.zip`(4.07 GB,CC BY-NC 4.0)解压。
> 環境:一律 `D:\Code\PianoSheet\.venv\Scripts\python.exe`;工作目錄 `D:\Code\PianoSheet`。
> redirect 含中文输出到檔前,先 `[Console]::OutputEncoding=[Text.Encoding]::UTF8`。

```powershell
# 1) 盤點 + 规划(唯讀;確認副档名/配對/指令计划)
#    --audio-dir 可直指 Datasets\rwc(遞归盘点,RWC-P.zip/changelog 会被自動忽略)
.venv\Scripts\python.exe stage1_rwc.py --audio-dir Datasets\rwc\<解压目錄> --dry-run
#    預期:找到 100 首;配對成功 100 首;無 [錯誤];exit 0
#    若副档名不在清單(.wav/.mp3/.flac/.ogg/.oga/.m4a/.aac/.aif/.aiff/.wma/.opus)
#    → 看「被忽略」警告清单,加进 stage1_rwc.py 的 AUDIO_EXTS

# 2) 首曲對齊驗證(只跑 P001;看「首曲對齊檢查」段的偏移估计)
.venv\Scripts\python.exe stage1_rwc.py --audio-dir Datasets\rwc\<解压目錄> --limit 1
#    偏移 ≈ 0 → 直接完整跑;系統性偏移 S → 完整跑時加 --shift-seconds S
#    (平移定義 t → t − S;S>0 = 預測整體比 GT 晚;檢查段会直接印出建议值)

# 3) 完整跑(100 曲;stage0 單次批次呼叫,GPU 上數小時;可中斷,重跑即 resume)
.venv\Scripts\python.exe stage1_rwc.py --audio-dir Datasets\rwc\<解压目錄>
#    (若 Step 2 有偏移,这里加 --shift-seconds S——会自动重转换+重计分,stage0 复用)
#    输出:逐曲表 + corpus WCSR(五詞彙)+ results\rwc-scores\summary.json
#    exit 0 = 全数计分;exit 1 = 部分失败(summary.json 的 failed 欄;修好重跑即 resume)

# 4) 常用維護指令
.venv\Scripts\python.exe stage1_rwc.py --audio-dir ... --dry-run        # 看规划(唯讀)
.venv\Scripts\python.exe stage1_rwc.py --audio-dir ... --force          # 全部重做含 stage0(昂貴)
Remove-Item results\rwc-scores -Recurse -Force                          # 只重計分(不重分析)
.venv\Scripts\python.exe tools\json2lab.py results\rwc\RWC_P001.json    # 手工转換單曲(除錯用)
```

---

## 6. 未决問題

| # | 問題 | 現況 |
|---|---|---|
| Q1 | **音檔副档名/目錄結構**(prep §6-Q1) | 待實測(推測 .wav)。runner 弹性 glob(11 種副档名)+ 副档名直方图回报;不支援的副档名會列「被忽略」警告;零命中明確報錯。配對律 `RWC_P(\d+)` 與副档名无关(已全數驗證,prep §2) |
| Q2 | **對齊偏移**(prep §6-Q2) | 待首曲實測;對齊檢查自動給建議值,`--shift-seconds` 修正(不自動改)。平移後全負段丢弃+钳 0 已實測 |
| Q3 | BTC 記法 | **結案**:74/74 合法、純根音 ≡ major、無映射需求(§2) |
| Q4 | 縫隙填充 | **結案**:填 N + <1ms 吸附;實測 stage0 输出已連續(0 縫隙),逻辑為防御性(合成 case 驗證) |
| Q5 | stage0 批次時長/中斷 | 單次呼叫 100 曲(模型載入一次);无 per-song timeout;中斷後重跑 resume(已实测失败路徑 §4-15) |
| Q6 | 單曲分數證據薄(prep §6-Q7) | 逐曲表含「mm排除」欄;summary.json 含 per-song `majmin_scorable_s`/`majmin_excluded_s`;corpus WCSR 時長加權後影響已稀釋 |
| Q7 | 與官方 MIREX 分數的系統性差異 | harness 用 mir_eval 比較函數、官方用 MusOOEvaluator;RWC 特異記法(`*3`、`maj/2`、`maj6`)的排除/映射行為若有分歧,分數會有系統性差異——校準時記著(prep §5 Step 7 同旨) |

---

## 7. 本工新增/修改檔案清冊

**新增(僅此,符合限制)**:
1. `tools\json2lab.py`(stage0 JSON → MIREX .lab 轉換器;--self-test 18 項)
2. `stage1_rwc.py`(RWC-Pop 端到端 runner;--self-test 31 項)
3. `research\stage1-rwc-runner.md`(本報告)
4. `results\_smoke\**`(smoke test 產物:btc-labs\ 7 組 .lab+identity JSON、plumbing\ 完整 2 曲跑、stage0-wiring\ 失败路徑)

**未動**:`stage1_evaluate.py`、`stage0_analyze.py`、`stage0_render.py`、`tools\` 既有四檔(adele_fft_check/adele_score_check/diagnose/scan_rwc_gt)、`requirements.txt`、`Datasets\` 全部(含 `rwc\`)。未安裝任何套件。scratch 腳本在 `C:\Temp\opencode\`(scan_btc_labels/check_bare_root_semantics/check_harness_call_pattern/smoke_real_jsons/verify_wcsr,可删)。

**重現指令**:

```powershell
.venv\Scripts\python.exe tools\json2lab.py --self-test    # 預期 18 過 / 0 掛
.venv\Scripts\python.exe stage1_rwc.py --self-test        # 預期 31 過 / 0 掛
```