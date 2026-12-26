"""Unit tests for tools.guide_builder."""

from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf


class TestTtsEngine(unittest.TestCase):
    def test_cache_key_deterministic_and_sensitive(self) -> None:
        from tools.guide_builder.tts_engine import make_cache_key

        k1 = make_cache_key("clone", "abc123", "嗨大家好")
        k2 = make_cache_key("clone", "abc123", "嗨大家好")
        self.assertEqual(k1, k2)
        self.assertNotEqual(k1, make_cache_key("edge", "abc123", "嗨大家好"))
        self.assertNotEqual(k1, make_cache_key("clone", "xyz789", "嗨大家好"))
        self.assertNotEqual(k1, make_cache_key("clone", "abc123", "你好"))

    def test_preprocess_reference_audio_creates_24k_mono(self) -> None:
        from tools.guide_builder.tts_engine import preprocess_reference_audio

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src.wav"
            dst = Path(tmp) / "dst.wav"
            sr = 48000
            t = np.linspace(0, 1.5, int(sr * 1.5), endpoint=False)
            sig = 0.25 * np.sin(2 * math.pi * 220.0 * t).astype(np.float32)
            stereo = np.stack([sig, sig], axis=1)
            sf.write(str(src), stereo, sr)

            out = preprocess_reference_audio(src, dst)
            self.assertEqual(out, dst)
            self.assertTrue(dst.is_file())
            data, out_sr = sf.read(str(dst))
            self.assertEqual(out_sr, 24000)
            self.assertEqual(data.ndim, 1)
            self.assertGreater(len(data), 0)

    def test_missing_ref_txt_raises_clear_error(self) -> None:
        from tools.guide_builder.tts_engine import CueSpec, VoiceEngine

        with tempfile.TemporaryDirectory() as tmp:
            vdir = Path(tmp) / "voice"
            vdir.mkdir()
            (vdir / "ref.wav").write_bytes(b"dummy")
            engine = VoiceEngine(engine="clone", voice_dir=vdir, cache_dir=Path(tmp) / "cache")
            with self.assertRaises(FileNotFoundError) as ctx:
                engine.synthesize_cues([CueSpec("c1", "測試句子")])
            self.assertIn("ref.txt", str(ctx.exception))


class TestRecorderAndPrewarm(unittest.TestCase):
    def test_find_missing_variants_detects_gaps(self) -> None:
        from tools.guide_builder import REQUIRED_DEMO_VARIANTS
        from tools.guide_builder.recorder import find_missing_variants

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "v2-variants" / "taeyang-nun-ko-ib"
            for key in ("original__original__f1", "accomp_novice__original__f1"):
                d = base / key
                d.mkdir(parents=True)
                (d / "taeyang-nun-ko-ib.piano.musicxml").write_text("<score/>", encoding="utf-8")
            missing = find_missing_variants("taeyang-nun-ko-ib", REQUIRED_DEMO_VARIANTS, Path(tmp))
            self.assertEqual(len(missing), 6)
            self.assertNotIn("original__original__f1", missing)
            self.assertIn("solo_novice__c_am__f1", missing)

    def test_scene_timeline_schema_records_all_event_types(self) -> None:
        from tools.guide_builder.recorder import SceneTimeline

        tl = SceneTimeline(scene_id="s1")
        tl.add_cue(cue_id="c1", text="你好", start_s=0.0, end_s=1.5, wav_path=None, is_demo=False)
        for kind in ("play", "pause", "stop", "preset", "gain", "speed", "seek", "source_change"):
            tl.log_audio_event(kind, t=0.5, note=f"ev-{kind}")
        data = tl.to_dict()
        self.assertEqual(data["scene_id"], "s1")
        self.assertEqual(len(data["cues"]), 1)
        recorded_kinds = {e["kind"] for e in data["audio_events"]}
        self.assertEqual(
            recorded_kinds,
            {"play", "pause", "stop", "preset", "gain", "speed", "seek", "source_change"},
        )


class TestSubtitlesAndAudioMixer(unittest.TestCase):
    def test_resolve_audio_source_never_uses_raw_stem_piano_wav(self) -> None:
        from tools.guide_builder.audio_mixer import resolve_audio_source

        root = Path(r"D:\Code\PianoSheet\results")
        stems = resolve_audio_source(
            {"source": "stems", "song_id": "taeyang-nun-ko-ib"}, root
        )
        self.assertEqual(stems["kind"], "stems")
        self.assertEqual(stems["paths"]["piano"].name, "piano.mp3")

        synth_a = resolve_audio_source(
            {"source": "piano", "track": "track-a", "song_id": "taeyang-nun-ko-ib"}, root
        )
        self.assertEqual(synth_a["kind"], "file")
        self.assertEqual(synth_a["path"].name, "taeyang-nun-ko-ib.piano.wav")
        self.assertNotEqual(synth_a["path"].name, "piano.wav")

        synth_b = resolve_audio_source(
            {"source": "piano", "track": "track-b", "song_id": "taeyang-nun-ko-ib"}, root
        )
        self.assertIn("v2-track-b", str(synth_b["path"]))
        self.assertEqual(synth_b["path"].name, "taeyang-nun-ko-ib.piano.wav")

        synth_var = resolve_audio_source(
            {
                "source": "piano",
                "track": "variants",
                "variant_key": "accomp_novice__c_am__f1",
                "song_id": "taeyang-nun-ko-ib",
            },
            root,
        )
        self.assertIn("v2-variants", str(synth_var["path"]))
        self.assertIn("accomp_novice__c_am__f1", str(synth_var["path"]))
        self.assertEqual(synth_var["path"].name, "taeyang-nun-ko-ib.piano.wav")

        cmp_src = resolve_audio_source(
            {"source": "compare", "track": "track-a", "song_id": "taeyang-nun-ko-ib"}, root
        )
        self.assertEqual(cmp_src["path"].name, "taeyang-nun-ko-ib.compare.wav")

    def test_escape_ffmpeg_filter_path_windows(self) -> None:
        from tools.guide_builder.subtitles import escape_ffmpeg_filter_path

        self.assertEqual(
            escape_ffmpeg_filter_path(Path(r"D:\Code\PianoSheet\sub.ass")),
            r"D\:/Code/PianoSheet/sub.ass",
        )

    def test_write_ass_and_srt_positions_in_bottom_strip(self) -> None:
        from tools.guide_builder.subtitles import write_ass_and_srt

        with tempfile.TemporaryDirectory() as tmp:
            ass_p = Path(tmp) / "sub.ass"
            srt_p = Path(tmp) / "sub.srt"
            cues = [
                {"start_s": 0.5, "end_s": 2.5, "text": "嗨大家好，歡迎來到 PianoStudio", "is_demo": False},
                {"start_s": 2.5, "end_s": 5.0, "text": "", "is_demo": True},
            ]
            write_ass_and_srt(cues, ass_p, srt_p)
            ass_txt = ass_p.read_text(encoding="utf-8")
            self.assertIn("PlayResX: 1920", ass_txt)
            self.assertIn("PlayResY: 1080", ass_txt)
            self.assertIn("Microsoft JhengHei", ass_txt)
            # Bottom alignment (2) with MarginV inside 120 px strip (960..1080)
            self.assertIn(",2,80,80,26,1", ass_txt)
            srt_txt = srt_p.read_text(encoding="utf-8")
            self.assertIn("00:00:00,500 --> 00:00:02,500", srt_txt)
            self.assertIn("PianoStudio", srt_txt)

    def test_mix_scene_synthetic_smoke(self) -> None:
        import json, subprocess
        from tools.guide_builder.audio_mixer import mix_scene

        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "s_smoke"
            sdir.mkdir()
            raw_mp4 = sdir / "raw.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=0x1e293b:s=1920x960:d=3:r=24",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(raw_mp4),
                ],
                check=True,
            )
            cue_wav = sdir / "cue1.wav"
            sr = 24000
            t = np.linspace(0, 1.5, int(sr * 1.5), endpoint=False)
            sig = 0.25 * np.sin(2 * math.pi * 440.0 * t).astype(np.float32)
            sf.write(str(cue_wav), sig, sr)
            tl = {
                "scene_id": "s_smoke",
                "cues": [
                    {
                        "cue_id": "c1",
                        "text": "測試字幕顯示在底部黑帶",
                        "start_s": 0.3,
                        "end_s": 1.8,
                        "wav_path": str(cue_wav),
                        "is_demo": False,
                    }
                ],
                "audio_events": [],
                "metadata": {"raw_video": str(raw_mp4), "duration_s": 3.0},
            }
            (sdir / "scene_timeline.json").write_text(json.dumps(tl, ensure_ascii=False), encoding="utf-8")
            out_mp4 = sdir / "mixed.mp4"
            mix_scene(sdir, Path(tmp), out_mp4)
            self.assertTrue(out_mp4.is_file())
            probe = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-show_entries",
                    "stream=codec_type,codec_name,width,height,pix_fmt",
                    "-of", "json", str(out_mp4),
                ],
                capture_output=True, text=True, check=True,
            )
            info = json.loads(probe.stdout)
            v = [s for s in info["streams"] if s["codec_type"] == "video"][0]
            a = [s for s in info["streams"] if s["codec_type"] == "audio"][0]
            self.assertEqual((v["width"], v["height"], v["codec_name"], v["pix_fmt"]), (1920, 1080, "h264", "yuv420p"))
            self.assertEqual(a["codec_name"], "aac")
            vol = subprocess.run(
                ["ffmpeg", "-i", str(out_mp4), "-af", "volumedetect", "-f", "null", "NUL"],
                capture_output=True, text=True,
            )
            self.assertIn("mean_volume:", vol.stderr)
            mean_db = float(vol.stderr.split("mean_volume:")[1].split("dB")[0].strip())
            self.assertGreater(mean_db, -60.0)


class TestManualBuilder(unittest.TestCase):
    def test_manual_yaml_has_9_chapters(self) -> None:
        import yaml
        from tools.guide_builder import BUILDER_ROOT

        data = yaml.safe_load((BUILDER_ROOT / "manual_content.yaml").read_text(encoding="utf-8"))
        self.assertEqual(len(data["chapters"]), 9)
        nums = [ch["number"] for ch in data["chapters"]]
        self.assertEqual(nums, list(range(1, 10)))

    def test_build_manual_outputs_three_formats_safely(self) -> None:
        from PIL import Image
        from tools.guide_builder import BUILDER_ROOT
        from tools.guide_builder.manual_builder import build_manual

        with tempfile.TemporaryDirectory() as tmp:
            sdir = Path(tmp) / "shots"
            sdir.mkdir()
            for name in (
                "01_home_overview.png",
                "02_library_drawer.png",
                "03_upload_youtube.png",
                "04_queue_drawer.png",
                "05_difficulty_bar.png",
                "06_layout_split.png",
                "07_dark_theme_solfege.png",
                "08_piano_only_ktv.png",
                "09_stem_mixer.png",
                "10_lyrics_editor.png",
                "11_lyric_popover.png",
                "12_download_menu.png",
                "13_verify_panel.png",
                "poster_overview.png",
                "poster_tutorial.png",
            ):
                Image.new("RGB", (1280, 720), (30, 41, 59)).save(sdir / name)

            out_dir = Path(tmp) / "guide"
            outputs = build_manual(BUILDER_ROOT / "manual_content.yaml", sdir, out_dir)
            web_html = outputs["web_html"].read_text(encoding="utf-8")
            self.assertIn("<video", web_html)
            self.assertIn("01-feature-overview.mp4", web_html)

            off_path = outputs["offline_html"]
            off_html = off_path.read_text(encoding="utf-8")
            self.assertNotIn("<video", off_html)
            self.assertNotIn('src="screenshots/', off_html)
            self.assertIn("data:image/", off_html)
            self.assertLess(off_path.stat().st_size, 12 * 1024 * 1024)

            pdf_path = outputs["pdf"]
            pdf_bytes = pdf_path.read_bytes()
            self.assertTrue(pdf_bytes.startswith(b"%PDF"))
            self.assertGreater(len(pdf_bytes), 10_000)


class TestScenesAndCli(unittest.TestCase):
    def test_cli_refuses_capture_before_build_tts(self) -> None:
        from tools.guide_builder import cli

        with tempfile.TemporaryDirectory() as tmp:
            rc = cli.main(
                ["capture", "--video", "overview", "--tts", "edge", "--cache-dir", str(Path(tmp) / "empty_cache")]
            )
            self.assertNotEqual(rc, 0)

    def test_all_scene_variant_keys_are_prewarmed(self) -> None:
        from tools.guide_builder import REQUIRED_DEMO_VARIANTS
        from tools.guide_builder.scenes_overview import OVERVIEW_SCENES
        from tools.guide_builder.scenes_tutorial import TUTORIAL_SCENES

        req = set(REQUIRED_DEMO_VARIANTS)
        for scene in (*OVERVIEW_SCENES, *TUTORIAL_SCENES):
            for key in scene.get("variants_used", ()):
                self.assertIn(key, req, f"Scene {scene['id']} uses non-prewarmed variant {key}")

    def test_tutorial_script_fits_line_limit(self) -> None:
        from tools.guide_builder.scenes_tutorial import TUTORIAL_SCENES

        # Conservative speaking rate: ~4.0 CJK chars/sec
        total_s = 0.0
        for scene in TUTORIAL_SCENES:
            total_s += 2.5  # chapter title card
            total_s += float(scene.get("demo_duration_s", 0.0))
            for cue in scene["cues"]:
                total_s += len(cue.text) / 4.0 + cue.pause_after_s
        self.assertLessEqual(total_s, 275.0, f"Estimated tutorial length too long: {total_s:.1f}s")

    def test_scene_scripts_never_log_unseeked_nonzero_offset(self) -> None:
        import re
        from tools.guide_builder import BUILDER_ROOT

        for fname in ("scenes_overview.py", "scenes_tutorial.py"):
            src = (BUILDER_ROOT / fname).read_text(encoding="utf-8")
            for m in re.finditer(r'log_audio_event\("play",\s*offset_s=([0-9.]+)\)', src):
                off = float(m.group(1))
                self.assertEqual(
                    off,
                    0.0,
                    f"{fname} logs hardcoded play offset_s={off} without using seek_to_seconds()",
                )

    def test_screenshots_uses_real_lyric_popover_selector(self) -> None:
        from tools.guide_builder import BUILDER_ROOT

        src = (BUILDER_ROOT / "screenshots.py").read_text(encoding="utf-8")
        self.assertNotIn("data-syll-id", src)
        self.assertNotIn("ps-lyric-clickable", src)
        self.assertIn(".osmd-lyric-editable", src)


if __name__ == "__main__":
    unittest.main()
