"""m3 裁决(加强版):高分辨率 FFT 频带能量,直接量 A vs A#  semitone。

背景:随机网络谱说 m3 = F#m,但 BTC + 低分辨率 chroma 说 F# 大调。
低分辨率 chroma 的 A/A# bin 可能互相渗染,且两个证据共享 CQT 前端(不独立)。
此脚本绕开 CQT:对窗口做 16384-point FFT(~1.35Hz 分辨率),量测:
    A2 (107-113 Hz)   vs Ab2 (113.5-119.5)
    A3 (216-224)      vs Ab3 (229-237)
    A4 (435-445)      vs Ab4 (461-471)
这些频带不会被 F# 的谐波污染(F#2 谐波: 92.5/185/277.5/370/462.5 — 只有 462.5
会碰到 Ab4,所以 Ab4 仅供参考,不作裁决依据)。

窗口:
    m1 (0-3.58)    谱=A 大调 → 对照组:预期 A >> Ab(证明方法抓得到 A natural)
    m3 (7.16-10.75) 争议区:谱=F#m vs 我们=F# → 裁决 A vs Ab
    m7 (22.22-25.65) BTC=F#m → 反差组:预期 A > Ab(若与 m3 相反,代表录音两处真的不同)
"""

import sys

import numpy as np
import librosa

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SR = 22050
AUDIO = r"D:\Code\PianoSheet\audio\adele-someone-like-you.mp3"

BANDS = {
    "A2": (107.0, 113.0), "Ab2": (113.5, 119.5),
    "A3": (216.0, 224.0), "Ab3": (229.0, 237.0),
    "A4": (435.0, 445.0), "Ab4": (461.0, 471.0),
}
N_FFT, HOP = 16384, 4096
freqs = np.fft.rfftfreq(N_FFT, 1.0 / SR)
win = np.hanning(N_FFT)

y, _ = librosa.load(AUDIO, sr=SR, mono=True)


def band_energies(s: float, e: float) -> dict[str, float]:
    seg = y[int(s * SR):int(e * SR)]
    frames = [seg[i:i + N_FFT] * win for i in range(0, max(1, len(seg) - N_FFT), HOP)]
    mags = np.mean([np.abs(np.fft.rfft(f)) for f in frames], axis=0)
    out = {}
    for name, (lo, hi) in BANDS.items():
        m = (freqs >= lo) & (freqs < hi)
        out[name] = float(mags[m].mean())
    return out


WINDOWS = [
    ("m1 (0.00-3.58)  谱=A 大调 [对照组]", 0.0, 3.58),
    ("m3 (7.16-10.75) 谱=F#m vs 我们=F#  [裁决]", 7.16, 10.75),
    ("m7 (22.22-25.65) 我们=F#m [反差组]", 22.22, 25.65),
]

print(f"FFT {N_FFT} pts @ {SR}Hz → {SR / N_FFT:.2f} Hz/bin\n")
for label, s, e in WINDOWS:
    r = band_energies(s, e)
    ratio2 = r["A2"] / max(r["Ab2"], 1e-12)
    ratio3 = r["A3"] / max(r["Ab3"], 1e-12)
    print(label)
    print("  能量: " + "  ".join(f"{k}={v:.3f}" for k, v in r.items()))
    print(f"  比值: A2:Ab2 = {ratio2:.2f}   A3:Ab3 = {ratio3:.2f}   "
          f"(Ab4 受 F# 谐波污染,仅列值 {r['Ab4']:.3f})\n")

print("判读:比值 >1 = A natural 占优(小调色彩);<1 = A# 占优(大调色彩)")
print("对照组 m1 应 >>1;若 m3 <1 且 m7 >1 → 录音两处的三度音真的不同")