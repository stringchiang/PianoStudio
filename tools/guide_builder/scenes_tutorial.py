"""Video 2: 新手一步步操作教學 (7 chapters, strictly <= 4:45 for LINE)."""

from __future__ import annotations

from typing import Any

from tools.guide_builder import PRIMARY_DEMO_SONG, SECONDARY_DEMO_SONG
from tools.guide_builder.recorder import SceneContext
from tools.guide_builder.tts_engine import CueSpec


def _select_song(sc: SceneContext, song_id: str = PRIMARY_DEMO_SONG) -> None:
    sc.page.locator("#toggle-library-btn").click()
    sel = f'button.song-card-main[data-id="{song_id}"]'
    sc.page.wait_for_selector(sel, timeout=15000)
    sc.page.locator(sel).click()
    sc.page.wait_for_timeout(1600)


def _close_drawers(sc: SceneContext) -> None:
    sc.page.evaluate("() => document.querySelectorAll('.drawer').forEach(d => d.classList.add('hidden'))")
    sc.page.wait_for_timeout(120)


def _t1_library(sc: SceneContext) -> None:
    sc.set_chapter_badge("第 1 章 / 認識畫面與選歌")
    _select_song(sc, PRIMARY_DEMO_SONG)
    sc.wait_cue("t1_1")
    _select_song(sc, SECONDARY_DEMO_SONG)
    sc.wait_cue("t1_2")
    _select_song(sc, PRIMARY_DEMO_SONG)
    sc.move_and_click("#collapse-song-header-btn", "收折上方欄位省空間")
    sc.wait_cue("t1_3")
    sc.move_and_click("#toggle-song-header-btn", "再次展開")


def _t2_upload(sc: SceneContext) -> None:
    sc.set_chapter_badge("第 2 章 / 加入新歌")
    _select_song(sc)
    sc.move_and_click("#toggle-upload-btn", "展開轉新歌抽屜")
    sc.highlight("#drop-zone", "拖曳本機音檔")
    sc.wait_cue("t2_1")
    sc.highlight("#sep-mode", "選擇聲音分離方式")
    sc.wait_cue("t2_2")
    _close_drawers(sc)
    sc.move_and_click("#queue-badge", "查看轉譜進度")
    sc.wait_cue("t2_3")
    _close_drawers(sc)


def _t3_difficulty(sc: SceneContext) -> None:
    sc.set_chapter_badge("第 3 章 / 難度、白鍵與指法")
    _select_song(sc)
    for prof, label in (
        ("original", "原汁原味"),
        ("accomp_novice", "伴奏・入門"),
        ("accomp_beginner", "伴奏・普通"),
        ("solo_novice", "獨奏・入門"),
        ("solo_beginner", "獨奏・普通"),
    ):
        sc.move_and_click(f'.vp-btn[data-profile="{prof}"]', label, settle_ms=260)
    sc.wait_cue("t3_1")
    sc.move_and_click('.vp-btn[data-profile="accomp_novice"]', "伴奏・入門", settle_ms=240)
    sc.move_and_click('.vk-btn[data-key="c_am"]', "白鍵 (C/Am)")
    sc.wait_cue("t3_2")
    sc.move_and_click("#fingering-check", "切換指法 1–5")
    sc.wait_cue("t3_3")


def _t4_display(sc: SceneContext) -> None:
    sc.set_chapter_badge("第 4 章 / 客製練琴畫面")
    _select_song(sc)
    sc.move_and_click("#layout-sheet-btn", "純曲譜", settle_ms=260)
    sc.move_and_click("#layout-piano-btn", "純鋼琴", settle_ms=260)
    sc.move_and_click("#layout-split-btn", "曲譜+鋼琴", settle_ms=260)
    sc.wait_cue("t4_1")
    sc.move_and_click("#sheet-dark-btn", "護眼黑底白音符")
    sc.wait_cue("t4_2")
    sc.highlight("#piano-bar-label-select", "音條／琴鍵標示")
    sc.wait_cue("t4_3")
    sc.clear_highlight()


def _t5_mixer(sc: SceneContext) -> None:
    sc.set_chapter_badge("第 5 章 / 分軌混音與慢速練習")
    _select_song(sc)
    actual_off = sc.seek_to_seconds(28.0)
    sc.log_audio_event("source_change", song_id=PRIMARY_DEMO_SONG, track="track-a", source="stems", offset_s=actual_off)
    sc.highlight(".transport-row", "播放控制與速度")
    sc.wait_cue("t5_1")
    sc.page.locator("#speed-select").select_option("0.75")
    sc.log_audio_event("speed", speed=0.75)
    sc.set_mode_badge("🐢 0.75x + 去鋼琴練琴")
    sc.page.locator('.vp-btn[data-v="100"][data-p="0"][data-b="100"]').click()
    sc.log_audio_event("preset", source="stems", v=100, p=0, b=100)
    sc.page.locator("#btn-play").click()
    sc.log_audio_event("play", offset_s=actual_off)
    sc.wait_demo(5.0, cue_id="t5_demo", text="0.75x 去鋼琴慢速示範")
    sc.page.locator("#btn-stop").click()
    sc.log_audio_event("stop")
    sc.set_mode_badge("")
    sc.move_and_click("#toggle-sliders-btn", "展開 3 軌滑桿")
    sc.wait_cue("t5_2")
    sc.move_and_click("#toggle-sliders-btn", "收起滑桿")


def _t6_lyrics(sc: SceneContext) -> None:
    sc.set_chapter_badge("第 6 章 / 雙語歌詞與 KTV 字幕")
    _select_song(sc)
    sc.move_and_click("#toggle-lyrics-panel-btn", "打開歌詞編輯器")
    sc.highlight("#lyrics-raw-textarea", "貼上歌詞或匯入 .lrc")
    sc.wait_cue("t6_1")
    sc.highlight("#lyrics-bilingual-select", "雙語模式設定")
    sc.wait_cue("t6_2")
    _close_drawers(sc)
    sc.highlight("#ktv-font-size-select", "調整 KTV 字幕大小")
    sc.wait_cue("t6_3")
    sc.clear_highlight()


def _t7_download_verify(sc: SceneContext) -> None:
    sc.set_chapter_badge("第 7 章 / 下載 PDF 與驗證對照")
    _select_song(sc)
    sc.move_and_click("#mode-pdf-btn", "PDF 預覽")
    sc.wait_cue("t7_1")
    sc.move_and_click("#download-menu-btn", "下載所有檔案")
    sc.wait_cue("t7_2")
    sc.page.locator("#download-menu-btn").click()
    sc.move_and_click("#toggle-verify-btn", "驗證對照面板")
    sc.wait_cue("t7_3")
    sc.move_and_click("#toggle-verify-btn", "收起驗證面板")
    sc.highlight("#open-guide-btn", "📖 隨時開啟使用說明")
    sc.wait_cue("t7_4")
    sc.clear_highlight()


TUTORIAL_SCENES: list[dict[str, Any]] = [
    {
        "id": "tut_01_library",
        "title": "第 1 章：認識畫面與選歌",
        "subtitle": "打開曲庫切換歌曲、收折上方欄位",
        "fn": _t1_library,
        "demo_duration_s": 0.0,
        "variants_used": (),
        "cues": [
            CueSpec("t1_1", "哈囉，這支影片會一步步帶你學會 PianoStudio。首先點右上角曲庫就能選歌。", 0.2),
            CueSpec("t1_2", "想換別首也只要點一下歌名，樂譜和底部鍵盤就會馬上切過去。", 0.2),
            CueSpec("t1_3", "覺得上方按鈕太多，點最右邊收折，整個螢幕就留給樂譜囉。", 0.2),
        ],
    },
    {
        "id": "tut_02_upload",
        "title": "第 2 章：加入新歌",
        "subtitle": "上傳本機音檔或貼上 YouTube 連結",
        "fn": _t2_upload,
        "demo_duration_s": 0.0,
        "variants_used": (),
        "cues": [
            CueSpec("t2_1", "點加號轉新歌，把音檔拖進來，或是貼上十五分鐘內的 YouTube 網址。", 0.2),
            CueSpec("t2_2", "一般流行歌選預設混音抽鋼琴就好，純鋼琴演奏則選不分離最快。", 0.2),
            CueSpec("t2_3", "送出後可以在右上角佇列看進度，轉好就會自動出現在曲庫裡。", 0.2),
        ],
    },
    {
        "id": "tut_03_difficulty",
        "title": "第 3 章：難度、白鍵與指法",
        "subtitle": "找到最適合自己的練習版本",
        "fn": _t3_difficulty,
        "demo_duration_s": 0.0,
        "variants_used": (
            "original__original__f1",
            "accomp_novice__original__f1",
            "accomp_beginner__original__f1",
            "solo_novice__original__f1",
            "solo_beginner__original__f1",
            "accomp_novice__c_am__f1",
            "accomp_novice__c_am__f0",
        ),
        "cues": [
            CueSpec("t3_1", "這裡有五種難度，新手推薦從伴奏入門或獨奏入門開始，聽得懂又彈得順。", 0.2),
            CueSpec("t3_2", "黑鍵太多就點白鍵按鈕，整首歌會自動換成最好彈的調。", 0.2),
            CueSpec("t3_3", "再勾選顯示指法，每個音都會標出建議手指，練起來省力超多。", 0.2),
        ],
    },
    {
        "id": "tut_04_display",
        "title": "第 4 章：客製練琴畫面",
        "subtitle": "三種版面、護眼黑底與簡譜數字",
        "fn": _t4_display,
        "demo_duration_s": 0.0,
        "variants_used": (),
        "cues": [
            CueSpec("t4_1", "版面可以切換純曲譜、純鋼琴，或是上下並排，中間橫條也能拖曳比例。", 0.2),
            CueSpec("t4_2", "晚上練琴可以開黑底白音符，眼睛比較不會累。", 0.2),
            CueSpec("t4_3", "音條跟琴鍵都可以改成數字一到七或英文音名，照著自己習慣設就好。", 0.2),
        ],
    },
    {
        "id": "tut_05_mixer",
        "title": "第 5 章：分軌混音與慢速練習",
        "subtitle": "去鋼琴練琴 · 0.75x 不變調慢練",
        "fn": _t5_mixer,
        "demo_duration_s": 5.0,
        "variants_used": (),
        "cues": [
            CueSpec("t5_1", "播放列可以用空白鍵暫停、方向鍵快轉，也能調零點六到一倍速不變調。", 0.2),
            CueSpec("t5_2", "點滑桿還能自己微調人聲、原曲鋼琴跟其他樂器的音量比例喔。", 0.2),
        ],
    },
    {
        "id": "tut_06_lyrics",
        "title": "第 6 章：雙語歌詞與 KTV 字幕",
        "subtitle": "貼上歌詞自動對拍、點字微調",
        "fn": _t6_lyrics,
        "demo_duration_s": 0.0,
        "variants_used": (),
        "cues": [
            CueSpec("t6_1", "想邊彈邊唱，點歌詞按鈕貼上文字或匯入歌詞檔。", 0.2),
            CueSpec("t6_2", "選好語言和雙語模式再按開始對齊，翻譯會整齊排在字幕列。", 0.2),
            CueSpec("t6_3", "字幕太小可以調成特大，對歪了也能直接點譜上的字微調鎖定。", 0.2),
        ],
    },
    {
        "id": "tut_07_download",
        "title": "第 7 章：下載 PDF 與驗證對照",
        "subtitle": "列印樂譜、左右耳試聽比較",
        "fn": _t7_download_verify,
        "demo_duration_s": 0.0,
        "variants_used": (),
        "cues": [
            CueSpec("t7_1", "要印出來練琴，先切到 PDF 預覽看看排版。", 0.2),
            CueSpec("t7_2", "下載選單裡有 PDF、MIDI、樂譜原檔跟合成試聽音檔。", 0.2),
            CueSpec("t7_3", "打開驗證對照可以用左右耳比較原曲和轉出來的譜。", 0.2),
            CueSpec("t7_4", "右上角隨時都能打開圖文說明書，祝你練琴愉快！", 0.2),
        ],
    },
]
