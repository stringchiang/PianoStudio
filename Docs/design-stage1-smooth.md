# 階段 1 設計規格:和弦平滑(HMM/Viterbi)+ beat snapping

> 日期:2026-12-23|狀態:設計定稿,待實作
> 上游:README「階段 1」與 `Docs/project-state.md` 待辦 7;baseline 見 `research/stage1-rwc-results.md`。
> 實作檔:`stage1_smooth.py`(新檔;**不得修改任何既有管線檔**,紅線見 §10)。

## 1. 目標與動機

stage0 BTC 輸出有兩類已知缺陷(stage0 驗收記錄 + RWC 報告 §9.3):

1. **Flicker 碎片**:轉場處 0.1–0.6 s 短和弦段(所有歌曲皆有)。
2. **過度分段**:RWC_P031 輸出 200 段 vs GT 119 段,邊界碎裂使逐幀 CSR 雙重受罰。

本工用 **HMM/Viterbi 序列平滑**對治两者,並加 **beat snapping** 對齊節拍格。
不動偵測模型本身;平滑是偵測層之上的時序正則化。

**不做**(明確排除):調和補完/harmonization(推測層,後期)、信心標記產品化(待辦 9)、
脈絡感知的和弦轉移學習(需要额外資料,本期用先驗矩阵)。

## 2. 輸入 / 輸出

- **輸入**:
  - RWC 音檔目錄 `Datasets/rwc/RWC-P/`(RWC_P###.wav ×100)。
  - baseline stage0 JSON 目錄 `results/rwc/`(取 beats/downbeats;`audio` 欄位僅交叉核對)。
- **輸出**:與 stage0 JSON **同 schema** 的平滑後 JSON,寫到全新目錄(預設
  `results/rwc-smooth/`(HMM 臂)與 `results/rwc-smooth-snap/`(HMM+snapping 臂))。
  下游客房(`tools/json2lab.py` 只讀 `data["chords"]`;`stage1_rwc.py` 的 `json_is_valid`
  只查可解析+chords 非空)零修改直接用。

## 3. BTC frame posteriors 抽取

`modeling_btc.BTCForChordRecognition.predict()` 只回 argmax 分段;HMM 需要逐幀後驗。
模型內部(`btc_src/transformer_modules.py::SoftmaxOutputLayer`):

```python
logits = output_layer.output_projection(attn_out)   # [B, T, num_chords]
probs  = softmax(logits, -1)
```

抽取 Procedure(複製 `predict()` 的 instance 迴圈結構,但取 logits):

- 模型載入:复用 `stage0_analyze.load_btc(device, large_voca=True)`(170 類;
  該函數已處理 snapshot_download + sys.path + transformers 5.x kwargs 坑)。
- 特徵:`features.audio_to_features(...)` 参数與 `predict()` 完全一致
  (song_hz=22050, inst_len=10.0, n_bins=144, bins_per_octave=24, hop_length=2048)。
- instance 大小 `n = _TIMESTEP = 108`;`time_unit = inst_len / _TIMESTEP = 10/108 s`。
- 每 instance:`attn_out, _ = model.self_attn_layers(x[:, n*t:n*(t+1), :])`,
  再 `logits = model.output_layer.output_projection(attn_out)` → `[1, 108, 170]`。
- **padding 幀排除**:`num_pad = n - (feat.shape[0] % n)`;只有前 `feat.shape[0]` 幀有效,
  padding 幀(補零特徵)不進 HMM。
- 幀時間:`frame_time(f) = time_unit * f`,f = 全域幀序號(0-based)。
- 後驗:`post[f, c] = softmax(logits[f])[c]`,c = 0…169(168='X', 169='N')。
- 全程 `torch.no_grad()`;模型 eval(載入時已 eval)。

**么率**:22050/2048 ≈ 10.77 Hz;模型約定 108 幀/10 s = 10.8 Hz。沿用模型約定(與 baseline 分段時間一致)。

## 4. HMM / Viterbi 規格

- **狀態**:K = 170(BTC 全詞彙,含 X 與 N)。
- **發射**:`b(c, f) = max(post[f, c], 1e-12)`;DP 用 `log b`。
  (直接用模型後驗作發射——naive-Bayes 式 HMM,和弦估計文獻標準做法;
  BTC 是序列模型,後驗已含 10 s 脈絡。)
- **轉移**:`A[c', c] = p_stay` 若 c'=c,否则 `(1 - p_stay) / (K - 1)`(均匀)。
  - **p_stay 預設 0.95**(幾何分布期望時長 = 1/(1−p) = 20 幀 ≈ 1.85 s,
    對應典型 pop 和弦率 1–2 s)。**先驗決定,不得在 RWC 評估集上做网格搜索**(§9)。
  - 均匀離对角 = 不假設計何進行偏好;Circle-of-fifths 等 music-theoretic prior
    列為未來工作(需要正當化資料来源,本期不引入)。
- **初始分布**:均匀 `log(1/K)`。
- **Decode**:log-space Viterbi。每幀:
  `delta[c] = max_{c'} (delta_prev[c'] + log A[c', c]) + log b(c, f)`,
  完整 170×170 矩阵广播即可(K 小、T ≈ 2×10³–4×10³,numpy 足够快)。
  背溯得狀態路徑 → run-length 編碼成分段(與 `predict()` 同一切段逻辑:
  相異幀即換段;段時間用 `frame_time`)。
- **數值**:log 域,float64;断言無 NaN/inf。

## 5. Beat snapping 規格(僅 snap 臂)

- 對每个**内部**邊界(首段 start、尾段 end 不动):
  - 在 beats 陣列找最近 beat;若 `|Δ| ≤ tol` 则平移該邊界到該 beat。
  - `tol` 預設 = `0.5 × median(beats diff)`(本地自我校準;120 BPM 時 ≈0.25 s)。
    CLI 可改 `--snap-tolerance-mode {half-ibi, fixed}` + `--snap-tolerance-seconds`。
  - 無 beats(空陣列)→ 不吸附(該曲 snap 臂等於 hmm 臂,记录在 metadata)。
- 吸附後:相鄰同和弦段合并;長度 ≤0 的段丢弃;时间單調性断言。
- **紀律**:snapping 是產品决策(和弦變更應對齊節拍格),不是分數工具;
  容差先驗決定,不调。

## 6. 重建驗證(recon check;抽取faithfulnessproof)

每曲:對抽出的 posteriors 取 argmax → 用與 `predict()` 相同的 run-length 逻辑分段
→ 與 baseline JSON 的 chords 比對:

- 標籤序列完全一致(允許 X/N 邊界么率抖動?——**不允許**:argmax 相同则分段必須相同;
  若 float 舍構 causes 么率抖動,容忍「單幀以內的邊界差异」但標籤不得不同)。
- 邊界時間差 ≤ 1 个 frame_time(≈0.093 s)。
- 不符 → 該曲标记 `btc_recon_ok: false` 并計入失敗(exit code 非零);
  **禁止**在 recon 失败時继续輸出「平滑結果」充數。

## 7. 輸出 schema(平滑 JSON)

stage0 原有欄位全保留(`audio`, `chords`, `beats`, `downbeats`, `tempo_bpm_estimate`,
`n_beats`, `n_measures`, `timing_sec`, `meta`),其中:

- `chords`:平滑(+吸附)後分段;`n_chord_segments` 更新。
- `beats`/`downbeats`/`tempo_bpm_estimate`/`n_beats`/`n_measures`:**自 baseline JSON 复制**
  (不重跑 Beat This;beat grid 不変,否則 A/B 混入節拍變因)。
- `meta`:原 meta + `smoothed_from`(baseline JSON 路徑)。
- 新增 `smoothing` 區塊:

```json
{"method": "hmm-viterbi", "p_stay": 0.95, "n_states": 170,
 "frame_duration_s": 0.09259, "n_frames": 2160, "n_segments_before": 200,
 "n_segments_after": 119, "snap": false, "snap_tolerance_s": null,
 "beats_used_for_snap": 0, "btc_recon_ok": true,
 "timing_sec": 0.42}
```

(snap 臂:`snap: true`、`snap_tolerance_s` 實際值、`beats_used_for_snap` = 實際吸附次數。)

## 8. CLI 規格(`stage1_smooth.py`)

```
python stage1_smooth.py --audio-dir Datasets\rwc\RWC-P [--baseline-dir results\rwc]
                        [--out-dir results\rwc-smooth] [--no-snap-arm]
                        [--snap-out-dir results\rwc-smooth-snap]
                        [--p-stay 0.95] [--device auto]
                        [--limit N] [--only P001,P031] [--self-test] [--force]
```

- `--only`:逗號分隔 song_id 清單(精確配對,跳过 --limit 的前 N 语义);
  供煙霧測試與除錯用(例:`--only P001,P031,P041`)。

- 单次 BTC 载入,批次处理所有曲;hmm 臂與 snap 臂共用同一份 posteriors(不重跑模型)。
- resume:輸出 JSON 已存在且通過 §7 schema 檢查 → 跳過(同 runner 慣例);`--force` 重跑。
- `--self-test`:合成測試(不需音檔/模型),見 §8.1。
- stdout 摘要:每曲 `n_segments before → after`、recon ok、耗時;結尾 aggregate。
- 慣例:開頭 `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`;
  argparse + Path + type hints;中文註解;Windows PowerShell 不展開 glob(自行展開)。

### 8.1 自我測試清單(synthesize;「測試有牙齒」文化)

1. 轉移矩阵列和 = 1(p_stay 任意值)。
2. 恒定後驗(單么持续全曲)→ Viterbi 輸出單一段、標籤正確。
3. **Flicker 去除**:長 C 段中嵌 3 幀(≈0.28 s)D 尖峰(後驗 0.9 D)→
   平滑後 D 消失(預設 p_stay 下)。突变測試:把尖峰加長到 30 幀(≈2.8 s,强證據)
   → 必须存活(證明測試不是恒過)。
4. 强證據交替(C 2 s ↔ D 2 s,後驗明確)→ 两段保留(不過度平滑)。
5. Snapping:合成 beats + 邊界距 beat 0.1 s → 吸附;距 0.4 s(tol=0.25)→ 不吸附;
   無 beats → 不变換;吸附後相鄰同段合并生效。
6. 数値穩定:随机後驗(含 0 值)→ DP 無 NaN/inf。
7. Schema:輸出 JSON 過 `chords` 非空/时间單調/start<end 檢查。
8. Recon 比對逻辑:構造完全相同分段 → ok;構造標籤不同 → FAIL。

## 9. 超參數決策紀律(紅線)

- `p_stay = 0.95`、snap tol = 0.5×median-IBI、均匀離对角——全部**先驗**,
  依据写在程式註解與本文件。
- **禁止**:在 RWC 100 曲上网格搜索 p_stay/tol 選「分數最好」的组合(違反
  `research/stage1-rwc-results.md` §4.1 紀律聲明:未以任何形式優化分數)。
- 若 A/B 結果不理想:如實報告 + 讨论,不在本期调參救分數。
  ( sensitivity 展示例如 p_stay ∈ {0.90, 0.95, 0.97} 在 2–3 曲上的行为差异
  可以作「 illustrations」报告,但必须明確標記不構成選擇依據。)

## 10. 紅線(不得修改)

`stage0_analyze.py`、`stage0_render.py`、`stage1_rwc.py`、`stage1_evaluate.py`、
`tools/json2lab.py`、`tools/diagnose.py`、`Datasets/**`、`results/rwc/`、
`results/rwc-pred/`、`results/rwc-gt-vocab/`、`results/rwc-scores/`、
`results/` 顶层既有档案。新增只限:`stage1_smooth.py` + `results/rwc-smooth*/`。
不安装新套件(Viterbi 自己写;hmmlearn 不引入)。

## 11. A/B 實驗設計(實作完成後執行;本工第二部分)

三臂对比,baseline 已立此(`results/rwc-scores/summary.json`,唯讀):

| 臂 | JSON 目錄 | 計分輸出 |
|---|---|---|
| A0 baseline | `results/rwc/`(既有) | `results/rwc-scores/`(既有,不動) |
| A1 HMM | `results/rwc-smooth/` | `results/rwc-smooth-scores/` |
| A2 HMM+snap | `results/rwc-smooth-snap/` | `results/rwc-smooth-snap-scores/` |

A1/A2 計分**直接复用冻结 runner**,零修改:

```powershell
.venv\Scripts\python.exe stage1_rwc.py --audio-dir Datasets\rwc\RWC-P `
  --json-dir results\rwc-smooth --pred-dir results\rwc-smooth-pred `
  --score-dir results\rwc-smooth-scores            # A1
# A2 同构,换 --json-dir/--pred-dir/--score-dir 到 -snap 系
# --staging-dir 預設共用 results\rwc-gt-vocab(已 complete → 自动复用)
```

- shift=0(baseline 已判定;不重新對齊)。
- **A/B 分析工具**:`tools/ab_compare.py`(新檔;唯讀消費三個 score-dir 的
  逐曲計分 JSON + 平滑 JSON 的 `smoothing` 區塊,輸出对比 JSON)。
  這是对比结果的**可重現產生器**,不是一次性腳本(專案重視 repro)。
- 產物:
  - `results/rwc-ab/ab-compare.json`(机器可讀:A0/A1/A2 五詞彙 corpus WCSR、
    逐曲 CSR 差值(A1−A0、A2−A0)、分段數統計(mean/median before/after 每臂)、
    flicker(<0.6s 段)計數 before/after、P031/P025/P041 特写、recon 通過數、
    `method` 欄位記算式)。
  - 報告 `research/stage1-smooth-results.md`(主對話寫)。
- 閘門:平滑後 100/100 JSON 且全 `btc_recon_ok:true` 才進計分;任一曲失敗
  → 停、回報、不計分。計分後 n_scored=100、n_failed=0。
- 不變量(跑前/跑後比對):`results/rwc-scores/summary.json` SHA256 不变、
  `results/rwc/*.json` 計數与內容 hash 不变、`Datasets/rwc-gt/*.lab` 計數不变、
  四个冻结腳本(stage0_analyze/stage1_rwc/stage1_evaluate/tools/json2lab)SHA256 不变。
- 驗收:100/100 計分、0 失敗;baseline 目錄 hash 前後不变;GT 唯讀。

## 12. 预期(假設,非目標)

- 分段數下降(flicker/过度分段被吸收);P031 型事件數 200 → 明显减少。
- majmin WCSR 持平或上升;**不設定分數目標**(避免間接調參)。
- P031 的系统性 maj→min 品質混淆**不在本工能解决范围内**(發射本身錯),
  報告如實区分「平滑修复的」與「平滑修不了的」。