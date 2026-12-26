"""Automated Playwright screenshot capture + Pillow callout annotations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from tools.guide_builder import PRIMARY_DEMO_SONG

WIN_FONT_BOLD = Path(r"C:\Windows\Fonts\msjhbd.ttc")


def _draw_annotations(img_path: Path, annotations: list[dict[str, Any]]) -> None:
    """Draw numbered circular badges (①②③) and rounded highlight rectangles on a PNG."""
    if not annotations:
        return
    img = Image.open(str(img_path)).convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = ImageFont.truetype(str(WIN_FONT_BOLD), 26)
    digits = "①②③④⑤⑥⑦⑧⑨⑩"

    for idx, ann in enumerate(annotations, start=1):
        box = ann.get("box")
        if not box:
            continue
        pad = 6
        x0 = max(2, int(box["x"] - pad))
        y0 = max(2, int(box["y"] - pad))
        x1 = min(img.width - 2, int(box["x"] + box["width"] + pad))
        y1 = min(img.height - 2, int(box["y"] + box["height"] + pad))
        draw.rounded_rectangle([x0, y0, x1, y1], radius=10, outline=(56, 189, 248, 245), width=4)
        draw.rounded_rectangle([x0, y0, x1, y1], radius=10, fill=(56, 189, 248, 28))

        bx = max(22, x0)
        by = max(22, y0 - 8)
        r = 18
        draw.ellipse([bx - r, by - r, bx + r, by + r], fill=(14, 165, 233, 250), outline=(248, 250, 252, 255), width=2)
        sym = digits[idx - 1] if idx <= len(digits) else str(idx)
        draw.text((bx, by), sym, fill=(255, 255, 255, 255), font=font, anchor="mm")

    merged = Image.alpha_composite(img, overlay).convert("RGB")
    merged.save(str(img_path), optimize=True)


def _shot(page: Any, out_dir: Path, filename: str, selectors: list[str] | None = None) -> Path:
    dest = out_dir / filename
    page.wait_for_timeout(350)
    page.screenshot(path=str(dest), full_page=False)
    anns: list[dict[str, Any]] = []
    for sel in selectors or []:
        loc = page.locator(sel).first
        try:
            if loc.is_visible():
                box = loc.bounding_box()
                if box:
                    anns.append({"box": box})
        except Exception:
            continue
    _draw_annotations(dest, anns)
    return dest


def _select_demo_song(page: Any, song_id: str = PRIMARY_DEMO_SONG) -> None:
    page.locator("#toggle-library-btn").click()
    sel = f'button.song-card-main[data-id="{song_id}"]'
    page.wait_for_selector(sel, timeout=15000)
    page.locator(sel).click()
    page.wait_for_timeout(2000)


def _close_drawers(page: Any) -> None:
    page.evaluate("() => document.querySelectorAll('.drawer').forEach(d => d.classList.add('hidden'))")
    page.wait_for_timeout(150)


def _make_video_poster(src_png: Path, dst_png: Path, title: str, subtitle: str) -> Path:
    base = Image.open(str(src_png)).convert("RGBA").resize((1280, 720), Image.Resampling.LANCZOS)
    scrim = Image.new("RGBA", base.size, (15, 23, 42, 165))
    img = Image.alpha_composite(base, scrim)
    draw = ImageDraw.Draw(img)
    cx, cy = 640, 360
    # Play circle button
    draw.ellipse([cx - 56, cy - 110, cx + 56, cy + 2], fill=(14, 165, 233, 235), outline=(255, 255, 255, 240), width=4)
    draw.polygon([(cx - 18, cy - 82), (cx - 18, cy - 26), (cx + 26, cy - 54)], fill=(255, 255, 255, 255))
    f_t = ImageFont.truetype(str(WIN_FONT_BOLD), 44)
    f_s = ImageFont.truetype(str(WIN_FONT_BOLD), 24)
    draw.text((cx, cy + 56), title, fill=(248, 250, 252, 255), font=f_t, anchor="mm")
    draw.text((cx, cy + 112), subtitle, fill=(186, 230, 253, 255), font=f_s, anchor="mm")
    img.convert("RGB").save(str(dst_png), optimize=True)
    return dst_png


def capture_all_screenshots(base_url: str, out_dir: Path) -> dict[str, Path]:
    """Capture ~13 annotated screenshots plus 2 video poster frames from live PianoStudio."""
    from playwright.sync_api import sync_playwright

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="msedge",
            headless=False,
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        context = browser.new_context(
            viewport={"width": 1600, "height": 900},
            device_scale_factor=1,
        )
        page = context.new_page()
        page.goto(base_url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_selector("#toggle-library-btn", timeout=20000)
        page.wait_for_timeout(800)
        _select_demo_song(page, PRIMARY_DEMO_SONG)

        paths["01_home_overview.png"] = _shot(page, out_dir, "01_home_overview.png")
        paths["06_layout_split.png"] = _shot(
            page,
            out_dir,
            "06_layout_split.png",
            [".topbar-actions", "#song-header-card", "#stem-mixer-card", ".preview-mode-bar", "#stage-workspace"],
        )

        # Library drawer
        page.locator("#toggle-library-btn").click()
        paths["02_library_drawer.png"] = _shot(page, out_dir, "02_library_drawer.png", ["#song-strip"])
        _close_drawers(page)

        # Upload / YouTube drawer
        page.locator("#toggle-upload-btn").click()
        paths["03_upload_youtube.png"] = _shot(
            page, out_dir, "03_upload_youtube.png", ["#drop-zone", "#youtube-url-input", "#sep-mode"]
        )
        _close_drawers(page)

        # Queue drawer
        page.locator("#queue-badge").click()
        paths["04_queue_drawer.png"] = _shot(page, out_dir, "04_queue_drawer.png", ["#jobs-container"])
        _close_drawers(page)

        # Difficulty & white-key bar
        paths["05_difficulty_bar.png"] = _shot(
            page,
            out_dir,
            "05_difficulty_bar.png",
            ["#profile-pills", ".vk-btn[data-key='c_am']", "#fingering-check"],
        )

        # Stem mixer sliders
        page.locator("#toggle-sliders-btn").click()
        paths["09_stem_mixer.png"] = _shot(
            page, out_dir, "09_stem_mixer.png", ["#stem-presets", "#stem-sliders-panel", "#speed-select"]
        )
        page.locator("#toggle-sliders-btn").click()

        # Dark theme + solfege
        page.locator("#sheet-dark-btn").click()
        paths["07_dark_theme_solfege.png"] = _shot(
            page, out_dir, "07_dark_theme_solfege.png", ["#sheet-dark-btn", "#piano-bar-label-select", "#osmd-wrap"]
        )
        page.locator("#sheet-light-btn").click()

        # Piano-only layout
        page.locator("#layout-piano-btn").click()
        paths["08_piano_only_ktv.png"] = _shot(page, out_dir, "08_piano_only_ktv.png", ["#layout-piano-btn", "#piano-pane"])
        page.locator("#layout-split-btn").click()

        # Lyrics editor drawer
        page.locator("#toggle-lyrics-panel-btn").click()
        paths["10_lyrics_editor.png"] = _shot(
            page, out_dir, "10_lyrics_editor.png", ["#lyrics-drop-zone", "#lyrics-bilingual-select", "#lyrics-align-btn"]
        )
        _close_drawers(page)

        # Inline lyric popover: switch to Track B Lead Sheet where melody lyrics are editable
        leadsheet_tab = page.locator('#view-tabs button:has-text("主旋律簡譜")').first
        if leadsheet_tab.count() > 0 and leadsheet_tab.is_visible():
            leadsheet_tab.click()
            page.wait_for_timeout(1600)
        syll = page.locator(".osmd-lyric-editable").first
        try:
            syll.wait_for(state="visible", timeout=8000)
            syll.click()
            page.wait_for_selector("#lyric-popover:not(.hidden)", timeout=4000)
            page.wait_for_timeout(250)
        except Exception:
            pass
        paths["11_lyric_popover.png"] = _shot(page, out_dir, "11_lyric_popover.png", ["#lyric-popover"])
        page.evaluate("() => document.getElementById('lyric-popover')?.classList.add('hidden')")
        piano_tab = page.locator('#view-tabs button:has-text("鋼琴譜")').first
        if piano_tab.count() > 0 and piano_tab.is_visible():
            piano_tab.click()
            page.wait_for_timeout(1000)

        # Download menu
        page.locator("#download-menu-btn").click()
        paths["12_download_menu.png"] = _shot(page, out_dir, "12_download_menu.png", ["#download-menu"])
        page.locator("#download-menu-btn").click()

        # Verify panel
        page.locator("#toggle-verify-btn").click()
        paths["13_verify_panel.png"] = _shot(page, out_dir, "13_verify_panel.png", ["#verify-panel"])
        page.locator("#toggle-verify-btn").click()

        context.close()
        browser.close()

    paths["poster_overview.png"] = _make_video_poster(
        paths["01_home_overview.png"],
        out_dir / "poster_overview.png",
        "重要功能介紹",
        "雙軌轉譜 · 5 種難度 · 去鋼琴分軌實測（約 2 分鐘）",
    )
    paths["poster_tutorial.png"] = _make_video_poster(
        paths["07_dark_theme_solfege.png"],
        out_dir / "poster_tutorial.png",
        "新手一步步教學",
        "從選歌、調難度到雙語歌詞與下載 PDF（約 4 分半）",
    )
    return paths
