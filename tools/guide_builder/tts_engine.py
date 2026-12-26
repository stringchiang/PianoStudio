"""Local Qwen3-TTS voice cloning engine with edge-tts dry-run fallback."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import subprocess
from pathlib import Path
from typing import Iterable

import soundfile as sf

from tools.guide_builder import BUILD_DIR, VOICE_SAMPLE_DIR

QWEN_TTS_MODEL_ID = "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
EDGE_TTS_VOICE = "zh-TW-HsiaoChenNeural"
DEFAULT_PREVIEW_TEXT = (
    "嗨，現在你聽到的是用我自己聲音複製出來的 PianoStudio 教學旁白。"
    "接下來我們就可以輕鬆跟著樂譜跟瀑布流一起練琴囉！"
)
REF_AUDIO_EXTS = (".wav", ".m4a", ".mp3", ".ogg", ".flac")


@dataclass(frozen=True)
class CueSpec:
    cue_id: str
    text: str
    pause_after_s: float = 0.25
    is_demo: bool = False


@dataclass(frozen=True)
class CueAudio:
    cue_id: str
    text: str
    wav_path: Path | None
    duration_s: float
    pause_after_s: float
    is_demo: bool


def make_cache_key(engine: str, ref_hash: str, text: str) -> str:
    payload = f"{engine}\n{ref_hash}\n{text.strip()}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_ffmpeg(args: list[str]) -> None:
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({res.returncode}): {res.stderr.strip()}")


def preprocess_reference_audio(src: Path, dst: Path) -> Path:
    """Convert any reference recording into a clean 24 kHz mono -16 LUFS WAV."""
    if not src.is_file():
        raise FileNotFoundError(f"Reference audio not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    af = (
        "highpass=f=80,"
        "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.1,"
        "areverse,"
        "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.1,"
        "areverse,"
        "loudnorm=I=-16:TP=-1.5:LRA=11"
    )
    _run_ffmpeg(["-i", str(src), "-ac", "1", "-ar", "24000", "-af", af, "-c:a", "pcm_s16le", str(dst)])
    return dst


def normalize_cue_wav(src: Path, dst: Path) -> Path:
    """Normalize a synthesized cue WAV to 24 kHz mono -16 LUFS with trimmed edges."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    af = (
        "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.04,"
        "areverse,"
        "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.08,"
        "areverse,"
        "loudnorm=I=-16:TP=-1.5:LRA=11"
    )
    _run_ffmpeg(["-i", str(src), "-ac", "1", "-ar", "24000", "-af", af, "-c:a", "pcm_s16le", str(dst)])
    return dst


def measure_wav_duration(path: Path) -> float:
    info = sf.info(str(path))
    return float(info.duration)


def find_reference_sample(voice_dir: Path) -> tuple[Path, Path]:
    """Locate ref.{wav,m4a,mp3,ogg,flac} and ref.txt inside voice_dir."""
    if not voice_dir.is_dir():
        raise FileNotFoundError(
            f"Voice sample directory not found: {voice_dir}. "
            "Place ref.m4a (or ref.wav) and ref.txt inside it."
        )
    ref_txt = voice_dir / "ref.txt"
    if not ref_txt.is_file():
        raise FileNotFoundError(
            f"Missing ref.txt in {voice_dir}. "
            "Provide the exact verbatim transcript of your voice recording in ref.txt."
        )
    ref_audio: Path | None = None
    for ext in REF_AUDIO_EXTS:
        cand = voice_dir / f"ref{ext}"
        if cand.is_file():
            ref_audio = cand
            break
    if ref_audio is None:
        raise FileNotFoundError(
            f"Missing ref audio (ref.wav/ref.m4a/ref.mp3) in {voice_dir}."
        )
    return ref_audio, ref_txt


class VoiceEngine:
    """Synthesize narration cues with local Qwen3-TTS cloning or online edge-tts."""

    def __init__(
        self,
        engine: str = "clone",
        voice_dir: Path = VOICE_SAMPLE_DIR,
        cache_dir: Path = BUILD_DIR / "tts_cache",
        model_id: str = QWEN_TTS_MODEL_ID,
    ) -> None:
        if engine not in {"clone", "edge"}:
            raise ValueError(f"Unsupported TTS engine: {engine!r} (expected 'clone' or 'edge')")
        self.engine = engine
        self.voice_dir = Path(voice_dir)
        self.cache_dir = Path(cache_dir)
        self.model_id = model_id
        self._model = None
        self._clone_prompt = None
        self._ref_clean: Path | None = None
        self._ref_hash: str | None = None

    def _prepare_clone_state(self) -> tuple[str, Path, str]:
        ref_audio, ref_txt = find_reference_sample(self.voice_dir)
        ref_text = ref_txt.read_text(encoding="utf-8").strip()
        if not ref_text:
            raise ValueError(f"ref.txt is empty: {ref_txt}")
        raw_hash = hashlib.sha256(
            (_sha256_file(ref_audio) + "\n" + ref_text + "\n" + self.model_id).encode("utf-8")
        ).hexdigest()[:16]
        if self._ref_clean is None or self._ref_hash != raw_hash:
            clean_wav = self.cache_dir / f"ref_clean_{raw_hash}.wav"
            if not clean_wav.is_file():
                preprocess_reference_audio(ref_audio, clean_wav)
            self._ref_clean = clean_wav
            self._ref_hash = raw_hash
        return raw_hash, self._ref_clean, ref_text

    def _ensure_qwen_model(self, ref_clean: Path, ref_text: str) -> None:
        if self._model is not None and self._clone_prompt is not None:
            return
        import torch
        from qwen_tts import Qwen3TTSModel

        device_map = "cuda:0" if torch.cuda.is_available() else "cpu"
        dtype = torch.bfloat16 if torch.cuda.is_available() else torch.float32
        self._model = Qwen3TTSModel.from_pretrained(
            self.model_id,
            device_map=device_map,
            dtype=dtype,
            attn_implementation="sdpa",
        )
        self._clone_prompt = self._model.create_voice_clone_prompt(
            ref_audio=str(ref_clean),
            ref_text=ref_text,
        )

    def _synth_edge_one(self, text: str, out_wav: Path) -> None:
        import edge_tts

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp_mp3 = out_wav.with_suffix(".edge.mp3")

        async def _run() -> None:
            communicate = edge_tts.Communicate(text, EDGE_TTS_VOICE)
            await communicate.save(str(tmp_mp3))

        asyncio.run(_run())
        try:
            normalize_cue_wav(tmp_mp3, out_wav)
        finally:
            if tmp_mp3.exists():
                tmp_mp3.unlink()

    def _synth_clone_one(self, text: str, ref_clean: Path, ref_text: str, out_wav: Path) -> None:
        self._ensure_qwen_model(ref_clean, ref_text)
        wavs, sr = self._model.generate_voice_clone(
            text=text,
            language="Chinese",
            voice_clone_prompt=self._clone_prompt,
        )
        tmp_wav = out_wav.with_suffix(".raw.wav")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        sf.write(str(tmp_wav), wavs[0], sr)
        try:
            normalize_cue_wav(tmp_wav, out_wav)
        finally:
            if tmp_wav.exists():
                tmp_wav.unlink()

    def lookup_cached_cues(self, cues: Iterable[CueSpec]) -> dict[str, Path]:
        """Return cue_id -> cached WAV path for cues that already exist on disk."""
        ref_hash = EDGE_TTS_VOICE
        if self.engine == "clone":
            ref_hash, _, _ = self._prepare_clone_state()
        found: dict[str, Path] = {}
        for cue in cues:
            if cue.is_demo or not cue.text.strip():
                continue
            key = make_cache_key(self.engine, ref_hash, cue.text)
            wav_path = self.cache_dir / f"{key}.wav"
            if wav_path.is_file():
                found[cue.cue_id] = wav_path
        return found

    def synthesize_cues(self, cues: list[CueSpec]) -> list[CueAudio]:
        ref_hash = EDGE_TTS_VOICE
        ref_clean: Path | None = None
        ref_text = ""
        if self.engine == "clone":
            ref_hash, ref_clean, ref_text = self._prepare_clone_state()

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        results: list[CueAudio] = []
        for cue in cues:
            if cue.is_demo or not cue.text.strip():
                results.append(
                    CueAudio(
                        cue_id=cue.cue_id,
                        text=cue.text,
                        wav_path=None,
                        duration_s=0.0,
                        pause_after_s=cue.pause_after_s,
                        is_demo=cue.is_demo,
                    )
                )
                continue
            key = make_cache_key(self.engine, ref_hash, cue.text)
            wav_path = self.cache_dir / f"{key}.wav"
            if not wav_path.is_file():
                if self.engine == "clone":
                    assert ref_clean is not None
                    self._synth_clone_one(cue.text, ref_clean, ref_text, wav_path)
                else:
                    self._synth_edge_one(cue.text, wav_path)
            dur = measure_wav_duration(wav_path)
            results.append(
                CueAudio(
                    cue_id=cue.cue_id,
                    text=cue.text,
                    wav_path=wav_path,
                    duration_s=dur,
                    pause_after_s=cue.pause_after_s,
                    is_demo=False,
                )
            )
        return results


def generate_voice_preview(
    voice_dir: Path = VOICE_SAMPLE_DIR,
    out_wav: Path = BUILD_DIR / "voice_preview.wav",
    text: str | None = None,
) -> CueAudio:
    """Generate a single short voice-cloned test clip for user ear-check."""
    engine = VoiceEngine(engine="clone", voice_dir=voice_dir)
    cue = CueSpec(cue_id="voice_preview", text=text or DEFAULT_PREVIEW_TEXT, pause_after_s=0.0)
    out = engine.synthesize_cues([cue])[0]
    assert out.wav_path is not None
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    if out.wav_path.resolve() != out_wav.resolve():
        out_wav.write_bytes(out.wav_path.read_bytes())
    return CueAudio(
        cue_id=out.cue_id,
        text=out.text,
        wav_path=out_wav,
        duration_s=out.duration_s,
        pause_after_s=0.0,
        is_demo=False,
    )
