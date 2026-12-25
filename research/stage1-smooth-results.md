# 階段 1 和弦平滑(HMM/Viterbi + beat snapping)— RWC-Pop 100 首 A/B 結果報告

日期:2026-12-23|狀態:✅ 三臂 A/B 完成、100/100 計分、0 失敗、**独立验收 7/7 PASS**(WCSR 重算 Δ=0)|产品路径定為 **A2(HMM+snap)**
上游:設計規格 [`Docs/design-stage1-smooth.md`](../Docs/design-stage1-smooth.md);baseline 見 [`stage1-rwc-results.md`](stage1-rwc-results.md)。

## 0. 結論速覽

1. **A2(HMM+beat snapping)corpus WCSR majmin 82.78%**(+1.32pp vs baseline 81.46%);五詞彙全數提升、corpus 层單調 **A2 ≥ A1 ≥ A0** 成立(root +1.06 / majmin +1.32 / sevenths +1.24 / majmin_inv +1.23 / sevenths_inv +1.16 pp)。
2. **snapping 的邊際效益大於 HMM 本身**(A2−A1:majmin +1.02pp):邊界吸附到節拍格同時改善對齊與分數。
3. **分段數 −32.3%**(Σ17,904→12,114)、**flicker(<0.6s 段)29.46%→3.85%**(5,274→466)——stage0 雨驗記錄的兩类缺陷(轉場碎片、過度分段)如設計預期被对治。
4. **獨立验收 7/7 PASS**:三臂五詞彙 WCSR 經逐曲独立重算 15 格 **max|Δ|=0.000e+00**;P031/P092 鏈路重跑評分逐位一致;baseline/GT/冻结脚本 hash 級零改動;recon 200/200 独立扫查全 `true`。
5. **产品路径选 A2**:beat 對齊是**先验产品决策**(和弦變更應對齊節拍格,見設計 §5),分數提升为佐证而非选择依据——超參(p_stay=0.95、tol=0.5×IBI)全程先验、**未在評估集上扫參**(設計 §9 紀律)。
6. **界線如實**:平滑修「分段/flicker/對齊」,**修不了系統性 maj→min 品質混淆**(P031 majmin 僅 32.31→33.31,發射本身錯);chord-dense 曲(P092)因强驻留先验转为**欠分段**而退步(−5.81pp)——両者見 §7。

---

## 1. 方法

**工具**:`stage1_smooth.py`(985 行,新檔;冻结管線零修改)。規格與演算法细节見 [`Docs/design-stage1-smooth.md`](../Docs/design-stage1-smooth.md),此处只摘核心:

- **發射**:重跑 BTC 取 frame-level posteriors(`output_layer.output_projection` → softmax;模型 `predict()` 只回 argmax,故需自取)。么率 ≈10.8 Hz(108 幀/10s instance),padding 幀排除。
- **HMM**:狀態 K=170(BTC 全詞彙,含 X/N);轉移 self-loop `p_stay=0.95`(幾何期望段長 20 幀 ≈1.85s,對應典型 pop 和弦率 1–2s)＋離对角均匀;log-space Viterbi(numpy 自实,无 hmmlearn)。
- **beat snapping**(A2 臂):内部邊界吸附到最近 beat,容差 `0.5×median(IBI)`(本地自我校準;120 BPM 時 ≈0.25s);吸附後合并相鄰同段。
- **recon check**(faithfulness proof):argmax(posteriors) 用與 `predict()` 同逻辑重建分段,must 復現 baseline JSON(标签全同、邊界差 ≤1 幀)。失败即停,不輸出「平滑結果」充數。
- **超参紀律**:p_stay/tol 先验決定;§9 紅線禁止在 RWC 100 曲上网格搜索選分數。

**三臂设计**(§11):A0 baseline(既有 `results/rwc-scores/`,唯讀)、A1 HMM、A2 HMM+snap。A1/A2 計分**直接复用冻结 runner**(`stage1_rwc.py` 指新 `--json-dir/--pred-dir/--score-dir`,staging 共用),零修改;shift=0(baseline 已判定)。

## 2. 三臂 corpus WCSR(曲長加權,Σ(CSR×dur)/Σdur,n=100,ΣGT 24405.0s)

| 詞彙 | A0 baseline | A1 HMM | **A2 HMM+snap** | Δ(A2−A0) |
|---|---:|---:|---:|---:|
| root | 82.96% | 82.96%(+0.00) | **84.02%** | **+1.06** |
| **majmin** | **81.46%** | 81.76%(+0.30) | **82.78%** | **+1.32** |
| sevenths | 68.40% | 68.85%(+0.45) | **69.64%** | +1.24 |
| majmin_inv | 75.48% | 75.80%(+0.32) | **76.71%** | +1.23 |
| sevenths_inv | 63.26% | 63.72%(+0.46) | **64.41%** | +1.16 |

(单位 %;完整逐曲对比:`results/rwc-ab/ab-compare.json` 的 `per_song_delta`。)

**MIREX 2026 RWC-Pop MajMin 校準語境**:A2 majmin **82.78%** 仍落於 Chordino(77.78)與 MuQ-BTC(86.65)之間——與 baseline 同區間、小幅上移;sanity 窗口 [50,95] 內。與 MuQ-BTC 的 ~4pt 差距解讀同 baseline 報告 §8(計分器/模型配置差异),平滑未改變此格局。

**交叉核對**:summary corpus_wcsr vs 逐曲 JSON 复算 max|Δ|=0(runner 内部);独立验收再自算一遍,15 格 Δ=0(§9)。

## 3. 分段數與 flicker 統計(100 曲)

| | mean 段長數 | median | Σ段數 | flicker <0.6s 段 |
|---|---:|---:|---:|---:|
| before(baseline) | 179.04 | 174.5 | 17,904 | **5,274(29.46%)** |
| after HMM(A1) | 121.28 | 119.5 | 12,128(−32.3%) | **306(2.52%)** |
| after snap(A2) | 121.14 | 119.5 | 12,114 | 466(3.85%) |

- HMM 把分段压到接近 GT 量級(GT majmin 全 corpus ≈13,467 events,但含大量被排除标签;可比分段與平滑後同数量級)。
- **snap 臂 flicker 微升(306→466)**:吸附把邊界移到節拍格時,個別曲(如 P025 7→16)制造了少量短段——仍遠低於 baseline 5,274,且換来節拍對齊與 +1.02pp majmin。如實記錄,不掩蓋。
- 吸附總次數 **11,831**(A2;100 曲 `results/rwc-smooth-snap/*.json` 的 `smoothing.beats_used_for_snap` 加總,可重算)。

## 4. 特写曲(段數 before→hmm→snap;五詞彙 A0/A1/A2 %)

### 4.1 RWC_P031(全 corpus 最低 majmin;过度分段典型)
- 段 **200→106→106**、flicker **74→3→3**(GT majmin 119 段)。
- root 70.32/68.97/69.75、**majmin 32.31/32.42/33.31**、7ths 28.68/29.83/30.65(m-inv 同 majmin、7-inv 同 7ths)。
- 解读:段數与 flicker 大幅修复,但 majmin 僅 +0.1/+1.0pp——**系统性 maj→min 品質混淆是發射层錯誤,平滑修不了**(設計 §12 預言的「平滑修复的 vs 修不了的」 precisely 此例)。root 在 A1 反降 1.36pp(逐曲波动,corpus 层仍单调)。

### 4.2 RWC_P025(第二低 majmin;稀疏織度 OOD)
- 段 219→120→120、flicker 80→7→**16**。
- root 44.65/45.04/46.23、majmin 41.56/41.53/42.69、7ths 43.52/43.70/44.86。
- 解读:低分主因是 OOD 織度(stage0 已定位為壓力測試素材),非分段問題;平滑对根音/分數帮助有限,符合预期。

### 4.3 RWC_P041(排除極端曲;majmin 96.84% 但 66.2% 時長被排除)
- 段 80→79→79、flicker 1→0→0。
- root 94.97/94.97/96.68、majmin 96.84/**96.84**/97.53(其餘三詞彙與 majmin 同值)。
- 解读:baseline 僅 80 段、几乎無碎片 → 平滑空間小,A1 對 majmin 完全持平(Δ=0.000pp)印證「平滑只在有碎片時发挥作用」。 snaps 臂 +0.69pp 来自節拍對齊。

### 4.4 RWC_P092(全 corpus 最大退步;欠分段案例)
- 段 **206→119→119**(GT majmin 178 段/220.4s,含 41.7s sus2/sus4 等詞彙外标签被排除)。
- root 72.61/67.31/68.62、**majmin 75.66/69.50/69.85**(A1 −6.16pp、A2 −5.81pp vs A0)。
- 归因(独立验收者观察,与設計 §12 精神一致):此曲和弦變化密集＋大量 suspended 和弦,baseline 的 206 碎段**恰好贴合其频繁真实转折**;`p_stay=0.95` 的强驻留先验(期望段長 ≈1.85s)把本應保留的相鄰异和弦合并成 119 段,相对 GT 178 段转为**欠分段**、邊界偏离真实转折点,逐幀命中率下降;snapping 僅找回 +0.35pp。→ 这是 dwell prior 对 chord-dense 曲过强的真实局限,见 §7。

## 5. 逐曲 majmin delta 分布(|Δ|≤0.5pp 視同持平)

| | 改善 | 恶化 | 持平 | 最大改善 | 最大恶化 |
|---|---:|---:|---:|---|---|
| A1−A0 | 46 | 15 | 39 | P004 +3.35pp | P092 −6.16pp |
| **A2−A0** | **80** | **11** | **9** | P015 +5.10pp | P092 −5.81pp |

- A2 的改善面(80 曲)遠大于恶化面(11 曲),且恶化幅度集中於 P092 一首(欠分段型);corpus 加權後净提升 +1.32pp。
- root delta(A1−A0):改善 31/恶化 22/持平 47(最大 P023 +3.28、P026 −5.55)——根音對分段碎裂不敏感,A1 持平合理;A2 靠 snapping 對齊才拉動 root +1.06。

## 6. 与 stage0 发现的连接

| stage0/RWC 報告的發現 | 本工处理 | 结果 |
|---|---|---|
| Flicker 碎片(轉場 0.1–0.6s 短段,所有歌曲) | HMM 强驻留先验吸收 | 5,274→466 段(−91%) |
| 過度分段(P031 200 vs GT 119) | Viterbi 全局解码合并碎段 | P031 200→106 |
| beat 相位/層級不穩(Carefree 一致率 18% 等) | **本工未处理**——snapping 只吸附已偵测到的 beat grid,pulse 層級选择/相位對齊仍待 | 留待未来(非本工范围) |
| detection vs inference 分层(README 核心認知) | 平滑定位為**偵測层的時序正則化**,不是推測层 harmonization | 輸出仍標偵測来源;信心標記(待辦 9)另行 |
| Adele m3 F♯5 裸五度案例 | 不涉及(本工不动标签语义,只动時序) | — |

## 7. 局限与未来工作(如實,不掩蓋)

1. **修不了發射层系統錯誤**:P031 的 maj→min 混淆、P025 的 OOD 織度——平滑只改善時序/對齊,品質混淆需模型层改进(更好的訓練、ChordFormer 升級、或推測层信心標記)。
2. **dwell prior 對 chord-dense 曲过强**(P092 型欠分段):`p_stay=0.95` 是全局先验,对和弦快速轉折的曲会合并真实转折。潜在改进(**未来工作,非本期**):beat-aware 轉移(節拍點提高轉移概率)、自適應 p_stay(由偵测到的和弦变化率驱动)、或二阶 HMM/segmental model。本期守紀律不调參,故如實記錄退步曲。
3. **snap 臂 flicker 微升**(306→466):吸附制造少量短段;净效益为正(+1.02pp majmin)但机制上值得未来优化(吸附时合并 <阈值 的段)。
4. **平滑器重跑 BTC**:`stage1_smooth.py` 独立重跑 BTC 取 posteriors(与 stage0 的 argmax 输出重复计算)。产品化时应与 stage0 共享 posteriors(避免双跑)——見 §8 下一步。
5. **待辦 10(等音感知对齐估计器小修)**仍未併入:runner 对齐估计器字串匹配 artifact(baseline 報告 §11)属语义变更、需另行授權,本工未动。

## 8. 下一步(接續 project-state 待辦)

- **B2012 正式里程碑**(待辦 8):yt-dlp 取得 188 首 → §2.8 五步驗證 → MajMin ≥ 75%。**前端應改用 A2 平滑路径**(HMM+snap 已證 +1.32pp);B2012 計分仍用同一冻结 harness。
- **平滑产品化**:把 `stage1_smooth.py` 整合進主鏈路(stage0 → smooth → render),或讓 stage0 直接輸出 posteriors 供平滑复用(消除 §7.4 的雙跑)。這决定伴奏譜管線用哪条和弦序列。
- **待辦 9**(信心標記产品化)、**待辦 10**(等音感知对齐)仍开放。
- **P092 型欠分段**若要在 B2012 前处理,候選方案見 §7.2——但需正當化資料与紀律审查(不得在 B2012 評估集上调參)。

## 9. 獨立验收記錄(7/7 PASS;fresh-context subagent,与实作者无关)

| # | 验收项 | 结果 |
|---|---|---|
| 1 | self-test 重跑 | ✅ exit 0、**28/28 PASS**;含「3 幀尖峰必消失/30 幀尖峰必存活」双向 mutation 测试(非恒过) |
| 2 | 独立 WCSR 重算 | ✅ 自建脚本**只读逐曲计分 JSON**(不读 summary)重算,三臂×五词彙 **15 格 max\|Δ\|=0.000e+00**;A0 vs baseline summary Δ=0 |
| 3 | 鏈路抽验 P031/P092 | ✅ json2lab＋harness 重跑,五词彙 CSR 与 stored **逐位一致(\|Δ\|=0)** |
| 4 | 不变量复核 | ✅ baseline summary SHA256、`results/rwc/` 100 檔、`Datasets/rwc-gt/` 100 .lab、4 支冻结脚本 **hash 级全数 MATCH** |
| 5 | 红线/檔案清册 | ✅ 12-23 写入档全落白名单;`results/` 顶层 7 首＋`_smoke` 完好(mtime 早于工作窗口);无可疑新档 |
| 6 | ab-compare.json 完整性 | ✅ 必要栏位全齐;`gates.all_pass=true`;recon 独立扫查 **200/200 `btc_recon_ok:true`** |
| 7 | 单调性核查 | ✅ corpus 层 **A2≥A1≥A0 五词彙全成立**;逐曲波动(P031 root A1<A0 等)不构成 corpus 违反 |

验收限制声明:顶层 7 首与 `_smoke` 的「未改」以 mtime＋计数为证(before 快照未含其 hash),非 hash 级。验收者另記 P092 归因(§4.4)与三条非阻断观察(本報告当时尚缺、README/project-state 非本阶段产物、逐曲 `corpus n_files=4` 系冻结 runner 批量写入行为)。

## 10. 重現指令

> 環境:`D:\Code\PianoSheet\.venv\Scripts\python.exe`;工作目錄 `D:\Code\PianoSheet`;中文輸出前 `[Console]::OutputEncoding=[Text.Encoding]::UTF8` 与 `$env:PYTHONIOENCODING='utf-8'`。

```powershell
# 0) 自我測試(合成,不需音檔/模型;預期 28/28、exit 0)
.venv\Scripts\python.exe stage1_smooth.py --self-test

# 1) 平滑 100 首(单次 BTC 载入;hmm 臂 + snap 臂;resume 跳过已有)
.venv\Scripts\python.exe stage1_smooth.py --audio-dir Datasets\rwc\RWC-P
#    → results\rwc-smooth\(A1) + results\rwc-smooth-snap\(A2);闸门:recon 须 100/100

# 2) A1 計分(冻结 runner,指新目录;staging 共用;shift=0)
.venv\Scripts\python.exe stage1_rwc.py --audio-dir Datasets\rwc\RWC-P `
  --json-dir results\rwc-smooth --pred-dir results\rwc-smooth-pred `
  --score-dir results\rwc-smooth-scores

# 3) A2 計分
.venv\Scripts\python.exe stage1_rwc.py --audio-dir Datasets\rwc\RWC-P `
  --json-dir results\rwc-smooth-snap --pred-dir results\rwc-smooth-snap-pred `
  --score-dir results\rwc-smooth-snap-scores

# 4) A/B 对比(可重現產生器;唯讀消费三 score-dir + 平滑 JSON)
.venv\Scripts\python.exe tools\ab_compare.py
#    → results\rwc-ab\ab-compare.json(gates.all_pass 否则 exit 1)
```

## 11. 本工新增/修改檔案清冊

**新增**:
1. `stage1_smooth.py`(985 行;HMM/Viterbi 平滑 + snapping CLI,self-test 28 项)
2. `tools/ab_compare.py`(413 行;A/B 对比可重現產生器,唯讀消费)
3. `Docs/design-stage1-smooth.md`(設計規格)
4. `research/stage1-smooth-results.md`(本報告)
5. `results/rwc-smooth/`(100 A1 JSON)、`results/rwc-smooth-snap/`(100 A2 JSON)
6. `results/rwc-smooth-pred/`、`results/rwc-smooth-snap-pred/`(各 100 .lab)
7. `results/rwc-smooth-scores/`、`results/rwc-smooth-snap-scores/`(各 102:100 計分 + summary + manifest)
8. `results/rwc-ab/ab-compare.json`(机器可讀对比;gates.all_pass=true)

**未动**(hash 级验证,§9):`stage0_analyze.py`、`stage0_render.py`、`stage1_rwc.py`、`stage1_evaluate.py`、`tools/json2lab.py`、`tools/diagnose.py`、`Datasets/**`、`results/rwc/`、`results/rwc-pred/`、`results/rwc-gt-vocab/`、`results/rwc-scores/`、`results/` 顶层既有 7 首档案。未安装套件。scratch 在 `C:\Temp\opencode\`(可刪)。

## 12. 授權與致謝(credit)

- **RWC Music Database**(Popular):Goto, Hashiguchi, Nishimura, Oka,「RWC Music Database: Popular, Classical, and Jazz Music Databases」,Proc. ISMIR 2003。音訊 **CC BY-NC 4.0**(Zenodo 18656623);GT 隨 MIREX upstream 授權。**僅供研究、不可再散布**;本 repo 產物(平滑 JSON、預測 .lab、分數、对比 JSON)源自由授權音檔衍生,散布時須遵守同一授權。
- 模型:BTC(large_voca 170 類,MIT)、Beat This!(final0, MIT;本工未重跑)。評分:mir_eval 0.8.2(BSAP)。
- 非商業声明:本專案屬個人、非商業研究(見 `Docs/project-state.md` 階段 1 決定)。