"""Single-source user manual renderer: /guide/ web HTML, offline HTML, and A4 PDF."""

from __future__ import annotations

import base64
import html
import io
from pathlib import Path
from typing import Any

import yaml
from PIL import Image

from tools.guide_builder import BUILDER_ROOT

TEMPLATES_DIR = BUILDER_ROOT / "templates"


def _esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def _image_to_data_uri(img_path: Path, max_width: int = 1280, quality: int = 80) -> str:
    img = Image.open(str(img_path)).convert("RGB")
    if img.width > max_width:
        nh = int(round(img.height * (max_width / float(img.width))))
        img = img.resize((max_width, nh), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _render_chapters(
    chapters: list[dict[str, Any]],
    screenshots_dir: Path,
    inline_images: bool,
) -> tuple[str, str]:
    toc_parts: list[str] = []
    ch_parts: list[str] = []
    for ch in chapters:
        num = int(ch["number"])
        cid = _esc(ch["id"])
        title = _esc(ch["title"])
        toc_parts.append(f'<a href="#{cid}">{num}. {title}</a>')

        body: list[str] = [f'<p class="summary">{_esc(ch.get("summary", ""))}</p>']
        if ch.get("steps"):
            items = "".join(
                f'<li><strong>{_esc(s["title"])}</strong>：{_esc(s["detail"])}</li>'
                for s in ch["steps"]
            )
            body.append(f'<ol class="steps">{items}</ol>')
        if ch.get("bullets"):
            items = "".join(
                f'<li><strong>{_esc(b["label"])}</strong>：{_esc(b["text"])}</li>'
                for b in ch["bullets"]
            )
            body.append(f'<ul class="bullets">{items}</ul>')
        if ch.get("table"):
            t = ch["table"]
            ths = "".join(f"<th>{_esc(h)}</th>" for h in t.get("headers", []))
            trs = "".join(
                "<tr>" + "".join(f"<td>{_esc(cell)}</td>" for cell in row) + "</tr>"
                for row in t.get("rows", [])
            )
            body.append(f"<table><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table>")
        if ch.get("faqs"):
            fq = "".join(
                f'<div class="faq-item"><div class="faq-q">Q：{_esc(f["q"])}</div>'
                f'<div class="faq-a">A：{_esc(f["a"])}</div></div>'
                for f in ch["faqs"]
            )
            body.append(fq)
        if ch.get("tip"):
            body.append(f'<div class="tip">💡 小撇步：{_esc(ch["tip"])}</div>')
        for img_spec in ch.get("images", []):
            fname = img_spec["file"]
            img_path = screenshots_dir / fname
            if not img_path.is_file():
                continue
            src = (
                _image_to_data_uri(img_path)
                if inline_images
                else f"screenshots/{_esc(fname)}"
            )
            cap = _esc(img_spec.get("caption", ""))
            body.append(f'<figure><img src="{src}" alt="{cap}" /><figcaption>{cap}</figcaption></figure>')

        ch_parts.append(
            f'<section id="{cid}" class="chapter">'
            f'<div class="chapter-head"><span class="ch-num">{num}</span><h2>{title}</h2></div>'
            + "\n".join(body)
            + "</section>"
        )
    return "\n".join(toc_parts), "\n".join(ch_parts)


def _render_videos(
    videos: list[dict[str, Any]],
    screenshots_dir: Path,
    interactive: bool,
) -> str:
    cards: list[str] = []
    for v in videos:
        title = _esc(v["title"])
        desc = _esc(v["description"])
        fname = _esc(v["filename"])
        poster_name = v.get("poster", "")
        poster_path = screenshots_dir / poster_name
        if interactive:
            poster_attr = f' poster="screenshots/{_esc(poster_name)}"' if poster_path.is_file() else ""
            cards.append(
                f'<article class="video-card" data-check-asset="{fname}">'
                f"<h3>🎬 {title}</h3><p>{desc}</p>"
                f'<video controls preload="metadata"{poster_attr} src="{fname}"></video>'
                f"</article>"
            )
        else:
            img_html = ""
            if poster_path.is_file():
                img_html = f'<img src="{_image_to_data_uri(poster_path)}" alt="{title}" />'
            cards.append(
                f'<article class="video-card">'
                f"<h3>🎬 {title}</h3><p>{desc}</p>"
                f'<div class="poster-note">{img_html}'
                f'<p class="poster-caption">此版本為靜態說明書，請播放同傳的 {fname} 或回網頁版 /guide/ 觀看影片。</p>'
                f"</div></article>"
            )
    return "\n".join(cards)


def build_manual(
    content_yaml: Path,
    screenshots_dir: Path,
    out_dir: Path,
) -> dict[str, Path]:
    """Render /guide/index.html, offline PianoStudio-User-Guide.html, and A4 PDF."""
    from playwright.sync_api import sync_playwright

    data = yaml.safe_load(Path(content_yaml).read_text(encoding="utf-8"))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    screenshots_dir = Path(screenshots_dir)

    web_tpl = (TEMPLATES_DIR / "guide_web.html").read_text(encoding="utf-8")
    print_tpl = (TEMPLATES_DIR / "guide_print.html").read_text(encoding="utf-8")

    # 1. Interactive /guide/index.html
    toc_web, ch_web = _render_chapters(data["chapters"], screenshots_dir, inline_images=False)
    vid_web = _render_videos(data.get("videos", []), screenshots_dir, interactive=True)
    dl_box = (
        '<div class="dl-box">'
        '<a class="btn btn-primary" data-check-asset="PianoStudio-User-Guide.pdf" href="PianoStudio-User-Guide.pdf" download>📄 下載 PDF 說明書</a>'
        '<a class="btn" data-check-asset="PianoStudio-User-Guide.html" href="PianoStudio-User-Guide.html" download>💾 下載離線 HTML</a>'
        '<a class="btn" href="/">← 回到 PianoStudio</a>'
        "</div>"
    )
    web_html = (
        web_tpl.replace("{{TITLE}}", _esc(data["title"]))
        .replace("{{SUBTITLE}}", _esc(data["subtitle"]))
        .replace("{{INTRO}}", _esc(data["intro"]))
        .replace("{{TOC_ITEMS}}", toc_web)
        .replace("{{DOWNLOAD_BOX}}", dl_box)
        .replace("{{VIDEO_CARDS}}", vid_web)
        .replace("{{CHAPTERS_HTML}}", ch_web)
    )
    web_path = out_dir / "index.html"
    web_path.write_text(web_html, encoding="utf-8")

    # 2. Standalone offline single-file HTML (compressed base64 images, no <video>)
    toc_off, ch_off = _render_chapters(data["chapters"], screenshots_dir, inline_images=True)
    vid_off = _render_videos(data.get("videos", []), screenshots_dir, interactive=False)
    offline_html = (
        web_tpl.replace("{{TITLE}}", _esc(data["title"]))
        .replace("{{SUBTITLE}}", _esc(data["subtitle"]))
        .replace("{{INTRO}}", _esc(data["intro"]))
        .replace("{{TOC_ITEMS}}", toc_off)
        .replace("{{DOWNLOAD_BOX}}", "")
        .replace("{{VIDEO_CARDS}}", vid_off)
        .replace("{{CHAPTERS_HTML}}", ch_off)
    )
    offline_path = out_dir / "PianoStudio-User-Guide.html"
    offline_path.write_text(offline_html, encoding="utf-8")

    # 3. Printable / LINE-ready A4 PDF via Playwright
    vid_print = _render_videos(data.get("videos", []), screenshots_dir, interactive=False)
    print_html = (
        print_tpl.replace("{{TITLE}}", _esc(data["title"]))
        .replace("{{SUBTITLE}}", _esc(data["subtitle"]))
        .replace("{{INTRO}}", _esc(data["intro"]))
        .replace("{{VIDEO_CARDS}}", vid_print)
        .replace("{{CHAPTERS_HTML}}", ch_off)
    )
    tmp_print_html = out_dir / "._print_source.html"
    tmp_print_html.write_text(print_html, encoding="utf-8")
    pdf_path = out_dir / "PianoStudio-User-Guide.pdf"
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page()
            page.goto(tmp_print_html.resolve().as_uri(), wait_until="load")
            page.pdf(
                path=str(pdf_path),
                format="A4",
                print_background=True,
                display_header_footer=False,
                margin={"top": "12mm", "right": "12mm", "bottom": "14mm", "left": "12mm"},
            )
            browser.close()
    finally:
        if tmp_print_html.exists():
            tmp_print_html.unlink()

    return {
        "web_html": web_path,
        "offline_html": offline_path,
        "pdf": pdf_path,
    }
