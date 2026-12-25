"""用譜的精确小節邊界(♩=67 → 3.582s/小節)對 Adele 音檔做逐小節 chroma 驗證。

譜的前 6 小節:A | C#m/G# | F#m | D | A | C#m/G#
重点:第 3 小節譜写 F#m,但 BTC+chroma 都说 F# 大調 → 看 A(pc9) vs A#(pc10) 能量裁决。
"""

import sys

import numpy as np
import librosa

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SR = 22050
PC = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

AUDIO = r"D:\Code\PianoSheet\audio\adele-someone-like-you.mp3"

# 譜:♩=67,4/4 → 每小節 4*60/67 = 3.582s;前奏從 0 起算
BAR = 4 * 60 / 67.0
SCORE_CHORDS = {1: "A", 2: "C#m/G#", 3: "F#m", 4: "D", 5: "A", 6: "C#m/G#"}
# 每小節譜预期音高(取根音三和弦核心;G#  bass 不影響 chroma 集合)
EXPECT = {1: ["A", "C#", "E"], 2: ["C#", "E", "G#"], 3: ["F#", "A", "C#"],
          4: ["D", "F#", "A"], 5: ["A", "C#", "E"], 6: ["C#", "E", "G#"]}

y, sr = librosa.load(AUDIO, sr=SR, mono=True)
chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
times = librosa.times_like(chroma, sr=sr, hop_length=512)

print(f"BAR = {BAR:.3f}s (♩=67)\n")
for bar in range(1, 7):
    s, e = (bar - 1) * BAR, bar * BAR
    mask = (times >= s) & (times < e)
    c = chroma[:, mask].mean(axis=1)
    top = np.argsort(c)[::-1][:5]
    top_str = " ".join(f"{PC[i]}={c[i]:.2f}" for i in top)
    a, asharp = c[9], c[10]
    expect_str = "/".join(EXPECT[bar])
    verdict = ""
    if bar == 3:
        verdict = f"  ← 裁决: A={a:.2f} vs A#={asharp:.2f} → {'F# 大調(譜可能有誤或錄音變體)' if asharp > a else 'F# 小調(譜對)'}"
    print(f"m{bar} [{s:6.2f}-{e:6.2f}] 譜={SCORE_CHORDS[bar]:<8} 實際top5: {top_str}{verdict}")