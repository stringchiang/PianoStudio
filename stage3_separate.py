"""[D] 人聲分離域:Demucs htdemucs_ft → vocals.wav + no-vocal gate(§4)。

實據(spike 批次 A,`C:\\Temp\\opencode\\stage3-spike\\spike-report.md`):
- API:`demucs.separate.main(["-n", <model>, "-o", <outdir>, <audio>])`;device=cuda 默認。
- 輸出路徑**兩層巢狀** `<outdir>/<model>/<track_stem>/vocals.wav`(track_stem = 音檔 stem)。
- 權重已 cache(HF `adefossez/HTDemucs-ft`);不會產生 model.pt。
- 只保留 vocals.wav:drums/bass/other 寫入暫存目錄、取走 vocals 後整個刪除(§4「不落盤」)。
- gate:vocals RMS / 全曲 RMS < 0.01 → 「疑無人聲」警告記帳、**不阻斷**(§4)。
"""
from __future__ import annotations

import random
import shutil
from pathlib import Path

from stage3_common import NO_VOCAL_GATE, LeadSheetError

DEMUCS_DEFAULT_MODEL = "htdemucs_ft"    # §4 變體先驗(4 模型 bag、品質優先)
# 确定性錨(§15.5/§8.2 byte-identical):demucs 推理默认带随机 time-shift 增强
# (CLI --shifts 默认 1;demucs/apply.py `offset = random.randint(0, max_shift)`
# ——Python 标准库 RNG)。实據链:iso1 同音檔兩跑 vocals.wav SHA 不同;
# probe14(cudnn.deterministic)/probe15(use_deterministic_algorithms)皆無效;
# probe16①② sphn 解碼與 convert_audio 前處理逐位相同 → 随机性仅在 shift 层。
# 修法:呼叫前 local 播种、呼叫後还原原 RNG 状态(不改 demucs 参数、
# 不污染下游 BP/music21 的 random 状态)。
DEMUCS_RANDOM_SEED = 0


def _rms_mono(path: Path) -> float:
    """全信号 RMS(stereo 展平;soundfile + numpy,spike 實據「gate 計算簡單可靠」)。"""
    import numpy as np
    import soundfile as sf
    data, _sr = sf.read(str(path), always_2d=True)
    if data.size == 0:
        return 0.0
    mono = data.mean(axis=1)
    return float(np.sqrt(np.mean(mono ** 2)))


def separate_vocals(audio_path: Path, song_out: Path,
                    model: str = DEMUCS_DEFAULT_MODEL) -> dict:
    """跑 demucs 分離 → 只保留 vocals.wav 到 song_out;回傳 §5.4 demucs 記帳 dict。

    產物:<song_out>/vocals.wav;暫存巢狀目錄取走後刪除(§4)。
    gate:vocals/原曲 RMS 比 < NO_VOCAL_GATE → warnings 記「疑無人聲」(不阻斷)。
    """
    import demucs.separate  # 延遲 import:--self-test 路徑不需要(§14.7 不跑 demucs)

    if not audio_path.is_file():
        raise LeadSheetError(f"音檔不存在:{audio_path}")
    song_out.mkdir(parents=True, exist_ok=True)
    vocals_path = song_out / "vocals.wav"

    tmp_dir = song_out / "_demucs_tmp"
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    _rng_state = random.getstate()      # 确定性錨:見 DEMUCS_RANDOM_SEED 註解
    random.seed(DEMUCS_RANDOM_SEED)
    try:
        # spike 實據形态:list argument;權重已 cache;device 默認 cuda
        demucs.separate.main(["-n", model, "-o", str(tmp_dir), str(audio_path)])
        found = sorted(tmp_dir.rglob("vocals.wav"))
        if not found:
            raise LeadSheetError(
                f"demucs 產物缺失:{tmp_dir} 下找不到 vocals.wav(巢狀 "
                f"<out>/<model>/<track>/ 路徑约定見 spike 報告)")
        if len(found) > 1:
            raise LeadSheetError(f"demucs 產物異常:多个 vocals.wav:{found}")
        shutil.move(str(found[0]), str(vocals_path))
    finally:
        random.setstate(_rng_state)
        shutil.rmtree(tmp_dir, ignore_errors=True)

    # no-vocal gate(§4):stem RMS / 全曲 RMS
    try:
        orig_rms = _rms_mono(audio_path)
        voc_rms = _rms_mono(vocals_path)
    except Exception as exc:   # soundfile 讀檔失敗 → 如實記帳、不偽造比值
        ratio = None
        rms_err = f"{type(exc).__name__}: {exc}"
    else:
        ratio = (voc_rms / orig_rms) if orig_rms > 0 else 0.0
        rms_err = None
    warnings: list[str] = []
    if rms_err:
        warnings.append(f"no-vocal gate 無法計算:{rms_err}")
    elif ratio is not None and ratio < NO_VOCAL_GATE:
        warnings.append(
            f"疑無人聲:vocals/全曲 RMS = {ratio:.4f} < {NO_VOCAL_GATE}"
            "(器樂曲 OOD 案例;警告不阻斷,§4)")
    return {"model": model,
            "stem_rms_ratio": round(ratio, 4) if ratio is not None else None,
            "warnings": warnings,
            "vocals_path": str(vocals_path)}