"""Video 1: 重要功能介紹 (6 scenes, ~95-120 seconds)."""

from __future__ import annotations

from typing import Any

from tools.guide_builder import PRIMARY_DEMO_SONG
from tools.guide_builder.recorder import SceneContext
from tools.guide_builder.tts_engine import CueSpec


def _select_song(sc: SceneContext, song_id: str = PRIMARY_DEMO_SONG) -> None:
    sc.page.locator("#toggle-library-btn").click()
    sel = f'button.song-card-main[data-id="{song_id}"]'
    sc.page.wait_for_selector(sel, timeout=15000)
    sc.page.locator(sel).click()
    sc.page.wait_for_timeout(1800)


def _close_drawers(sc: SceneContext) -> None:
    sc.page.evaluate("() => document.querySelectorAll('.drawer').forEach(d => d.classList.add('hidden'))")
    sc.page.wait_for_timeout(150)


def _s1_intro(sc: SceneContext) -> None:
    sc.set_chapter_badge("01 / 亮點總覽")
    _select_song(sc)
    sc.log_audio_event("source_change", song_id=PRIMARY_DEMO_SONG, track="track-a", source="stems", offset_s=0.0)
    sc.log_audio_event("preset", source="stems", v=100, p=100, b=100)
    sc.move_and_click("#btn-play", "同步互動跟譜")
    sc.log_audio_event("play", offset_s=0.0)
    sc.wait_cue("ov1_1")
    sc.wait_cue("ov1_2")
    sc.page.locator("#btn-stop").click()
    sc.log_audio_event("stop")


def _s2_upload(sc: SceneContext) -> None:
    sc.set_chapter_badge("02 / 一鍵轉新歌")
    _select_song(sc)
    sc.move_and_click("#toggle-upload-btn", "加入新歌 / YouTube")
    sc.page.wait_for_timeout(300)
    sc.highlight("#drop-zone", "拖曳音檔進來")
    sc.wait_cue("ov2_1")
    sc.highlight("#youtube-url-input", "或貼上 YouTube 連結")
    sc.wait_cue("ov2_2")
    sc.clear_highlight()
    _close_drawers(sc)


def _s3_difficulty(sc: SceneContext) -> None:
    sc.set_chapter_badge("03 / 初學者救星")
    _select_song(sc)
    sc.move_and_click('.vp-btn[data-profile="accomp_novice"]', "伴奏・入門")
    sc.wait_cue("ov3_1")
    sc.move_and_click('.vp-btn[data-profile="solo_novice"]', "獨奏・入門")
    sc.page.wait_for_timeout(400)
    sc.move_and_click('.vk-btn[data-key="c_am"]', "一鍵換成全白鍵")
    sc.wait_cue("ov3_2")
    sc.highlight("#fingering-check", "顯示指法 1–5")
    sc.page.wait_for_timeout(300)
    sc.clear_highlight()


def _s4_visuals(sc: SceneContext) -> None:
    sc.set_chapter_badge("04 / 護眼黑底＋簡譜")
    _select_song(sc)
    sc.move_and_click("#sheet-dark-btn", "護眼黑底白音符")
    sc.wait_cue("ov4_1")
    sc.highlight("#piano-bar-label-select", "音條／琴鍵：數字 1-7")
    sc.wait_cue("ov4_2")
    sc.clear_highlight()


def _s5_audio_compare(sc: SceneContext) -> None:
    sc.set_chapter_badge("05 / 聽覺實測對比")
    _select_song(sc)
    actual_off = sc.seek_to_seconds(36.0)
    sc.log_audio_event("source_change", song_id=PRIMARY_DEMO_SONG, track="track-a", source="stems", offset_s=actual_off)
    sc.wait_cue("ov5_1")
    # Real stem contrast: 4s full original -> 5s no-piano -> 4s slow 0.75x
    sc.page.locator('.vp-btn[data-v="100"][data-p="100"][data-b="100"]').click()
    sc.set_mode_badge("🔊 原曲全開")
    sc.log_audio_event("preset", source="stems", v=100, p=100, b=100)
    sc.page.locator("#btn-play").click()
    sc.log_audio_event("play", offset_s=actual_off)
    sc.wait_demo(4.0, cue_id="ov5_demo_full", text="原曲全開試聽")

    sc.page.locator('.vp-btn[data-v="100"][data-p="0"][data-b="100"]').click()
    sc.set_mode_badge("🎹 去鋼琴練琴")
    sc.log_audio_event("preset", source="stems", v=100, p=0, b=100)
    sc.wait_demo(5.0, cue_id="ov5_demo_nopiano", text="去鋼琴練琴試聽")

    sc.page.locator("#speed-select").select_option("0.75")
    sc.set_mode_badge("🐢 0.75x 慢速不變調")
    sc.log_audio_event("speed", speed=0.75)
    sc.wait_demo(4.0, cue_id="ov5_demo_slow", text="0.75x 慢速不變調試聽")

    sc.page.locator("#btn-stop").click()
    sc.log_audio_event("stop")
    sc.set_mode_badge("")
    sc.wait_cue("ov5_2")


def _s6_lyrics_and_dl(sc: SceneContext) -> None:
    sc.set_chapter_badge("06 / 雙語歌詞與下載")
    _select_song(sc)
    sc.move_and_click("#toggle-lyrics-panel-btn", "雙語歌詞編輯器")
    sc.wait_cue("ov6_1")
    _close_drawers(sc)
    sc.move_and_click("#download-menu-btn", "下載 PDF / MIDI")
    sc.wait_cue("ov6_2")
    sc.page.locator("#download-menu-btn").click()
    sc.highlight("#open-guide-btn", "隨時點這看說明書")
    sc.wait_cue("ov6_3")
    sc.clear_highlight()


OVERVIEW_SCENES: list[dict[str, Any]] = [
    {
        "id": "ov_01_intro",
        "title": "PianoStudio 重要功能介紹",
        "subtitle": "把喜歡的歌，變成看得懂又彈得起來的互動鋼琴譜",
        "fn": _s1_intro,
        "demo_duration_s": 0.0,
        "variants_used": (),
        "cues": [
            CueSpec("ov1_1", "嗨大家好！歡迎來到 PianoStudio，這是我做給家人和朋友的鋼琴練習小工具。"),
            CueSpec("ov1_2", "打開網頁就能邊看樂譜、邊跟瀑布流一起彈，還有雙語歌詞同步跑出來喔。"),
        ],
    },
    {
        "id": "ov_02_upload",
        "title": "一鍵轉新歌",
        "subtitle": "本機音檔或 YouTube 單曲連結都支援",
        "fn": _s2_upload,
        "demo_duration_s": 0.0,
        "variants_used": (),
        "cues": [
            CueSpec("ov2_1", "想練自己的愛歌，只要點開右上角，把音檔拖進來就行。"),
            CueSpec("ov2_2", "也可以直接貼上 YouTube 網址，系統會自動幫你轉成可彈的鋼琴譜。"),
        ],
    },
    {
        "id": "ov_03_difficulty",
        "title": "初學者救星",
        "subtitle": "5 種難度 · 一鍵白鍵 (C/Am) · 指法標示",
        "fn": _s3_difficulty,
        "demo_duration_s": 0.0,
        "variants_used": ("accomp_novice__original__f1", "solo_novice__original__f1", "solo_novice__c_am__f1"),
        "cues": [
            CueSpec("ov3_1", "原曲太難也沒關係，隨時都能切換五種難度，從伴奏入門到獨奏都能慢慢練。"),
            CueSpec("ov3_2", "黑鍵太多就點一下白鍵按鈕，再打開手指編號，初學者也能立刻上手。"),
        ],
    },
    {
        "id": "ov_04_visuals",
        "title": "護眼黑底＋簡譜數字",
        "subtitle": "看不懂五線譜也能輕鬆跟著彈",
        "fn": _s4_visuals,
        "demo_duration_s": 0.0,
        "variants_used": (),
        "cues": [
            CueSpec("ov4_1", "晚上練琴怕太刺眼，可以切換成護眼的黑底白音符模式。"),
            CueSpec("ov4_2", "下落音條跟琴鍵還能顯示數字一到七，就算不太會看五線譜也沒問題。"),
        ],
    },
    {
        "id": "ov_05_audio",
        "title": "真實分軌聽覺對比",
        "subtitle": "原曲全開 vs 去鋼琴練琴 vs 0.75x 慢速不變調",
        "fn": _s5_audio_compare,
        "demo_duration_s": 13.0,
        "variants_used": (),
        "cues": [
            CueSpec("ov5_1", "現在戴上耳機聽聽看，原曲全開跟去鋼琴練琴的差別。"),
            CueSpec("ov5_2", "降到零點七五倍速一樣保持原本音高不走音，就像真人樂隊陪你慢慢練。"),
        ],
    },
    {
        "id": "ov_06_lyrics_dl",
        "title": "雙語歌詞與下載 PDF",
        "subtitle": "隨時印出樂譜，放上鋼琴就能彈",
        "fn": _s6_lyrics_and_dl,
        "demo_duration_s": 0.0,
        "variants_used": (),
        "cues": [
            CueSpec("ov6_1", "貼上歌詞就能自動對拍，還能支援雙語字幕顯示。"),
            CueSpec("ov6_2", "練完想印出來，點下載選單就有乾淨的 PDF、MIDI 跟音檔。"),
            CueSpec("ov6_3", "忘記某個功能怎麼用，隨時點右上角的使用說明就行囉！"),
        ],
    },
]
