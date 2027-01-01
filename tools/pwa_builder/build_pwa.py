#!/usr/bin/env python3
"""Pure-Python builder and verifier for the PianoStudio offline PWA shell."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parents[2]
UI_STATIC_DIR = REPO_ROOT / "pianosheet" / "ui_static"
BUILDER_DIR = Path(__file__).resolve().parent
MANIFEST_SRC = BUILDER_DIR / "manifest.webmanifest"
SW_TEMPLATE_SRC = BUILDER_DIR / "sw_template.js"

ICON_SIZES = (180, 192, 512)
SCAN_SUFFIXES = {".html", ".js", ".css", ".webmanifest"}
FORBIDDEN_SUFFIXES = {".mp3", ".wav", ".ckpt", ".pt", ".zip"}

HEAD_INJECTION = """  <meta name="theme-color" content="#0f172a" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />
  <meta name="apple-mobile-web-app-title" content="PianoStudio" />
  <link rel="manifest" href="./manifest.webmanifest" />
  <link rel="icon" type="image/png" href="./icons/icon-192.png" />
  <link rel="apple-touch-icon" sizes="180x180" href="./icons/icon-180.png" />
"""

PWA_FLAG_SNIPPET = """  <script>window.PIANOSTUDIO_OFFLINE_PWA = true;</script>
"""

SW_REGISTER_SNIPPET = """  <script>
    (function () {
      if (!("serviceWorker" in navigator)) return;

      function showUpdateBanner(worker) {
        if (document.getElementById("pwa-update-banner")) return;
        const banner = document.createElement("button");
        banner.id = "pwa-update-banner";
        banner.type = "button";
        banner.textContent = "發現新版本，點此更新";
        banner.style.cssText = [
          "position:fixed",
          "right:16px",
          "bottom:16px",
          "z-index:9999",
          "padding:10px 16px",
          "border:1px solid rgba(148,163,184,0.35)",
          "border-radius:999px",
          "background:#0f172a",
          "color:#f8fafc",
          "font-size:14px",
          "font-weight:600",
          "box-shadow:0 8px 24px rgba(15,23,42,0.45)",
          "cursor:pointer"
        ].join(";");
        banner.addEventListener("click", function () {
          banner.disabled = true;
          banner.textContent = "更新中...";
          worker.postMessage({ type: "SKIP_WAITING" });
        });
        document.body.appendChild(banner);
      }

      let refreshing = false;
      const hadController = Boolean(navigator.serviceWorker.controller);
      navigator.serviceWorker.addEventListener("controllerchange", function () {
        if (!hadController || refreshing) return;
        refreshing = true;
        window.location.reload();
      });

      window.addEventListener("load", function () {
        navigator.serviceWorker
          .register("./sw.js", { scope: "./" })
          .then(function (reg) {
            if (reg.waiting && navigator.serviceWorker.controller) {
              showUpdateBanner(reg.waiting);
            }
            reg.addEventListener("updatefound", function () {
              const newWorker = reg.installing;
              if (!newWorker) return;
              newWorker.addEventListener("statechange", function () {
                if (newWorker.state === "installed" && navigator.serviceWorker.controller) {
                  showUpdateBanner(newWorker);
                }
              });
            });
          })
          .catch(function (err) {
            console.warn("SW registration failed:", err);
          });
      });
    })();
  </script>
"""


def generate_piano_icon(size: int) -> Image.Image:
    """Render a self-contained dark-slate PianoStudio app icon with white/black keys."""
    img = Image.new("RGBA", (size, size), (15, 23, 42, 255))
    draw = ImageDraw.Draw(img)

    # Subtle outer rounded badge highlight
    pad = max(2, int(size * 0.08))
    radius = int(size * 0.20)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(30, 41, 59, 255),
        outline=(56, 189, 248, 220),
        width=max(2, int(size * 0.02)),
    )

    # Keyboard frame
    kb_left = int(size * 0.17)
    kb_right = int(size * 0.83)
    kb_top = int(size * 0.24)
    kb_bottom = int(size * 0.78)
    kb_w = kb_right - kb_left
    kb_h = kb_bottom - kb_top

    # Accent bar above keys
    bar_h = max(4, int(size * 0.045))
    draw.rounded_rectangle(
        [kb_left, kb_top - bar_h - max(2, int(size * 0.015)), kb_right, kb_top - max(2, int(size * 0.015))],
        radius=max(2, bar_h // 2),
        fill=(56, 189, 248, 255),
    )

    # 5 white keys
    white_count = 5
    gap = max(2, int(size * 0.018))
    key_w = (kb_w - gap * (white_count - 1)) / white_count
    key_r = max(2, int(size * 0.028))

    for i in range(white_count):
        x0 = int(round(kb_left + i * (key_w + gap)))
        x1 = int(round(x0 + key_w))
        draw.rounded_rectangle(
            [x0, kb_top, x1, kb_bottom],
            radius=key_r,
            fill=(248, 250, 252, 255),
        )

    # 3 black keys (C#, D#, skip E-F, F#)
    black_w = int(round(key_w * 0.62))
    black_h = int(round(kb_h * 0.58))
    black_r = max(2, int(size * 0.02))
    for boundary in (1, 2, 4):
        cx = kb_left + boundary * (key_w + gap) - gap / 2
        bx0 = int(round(cx - black_w / 2))
        bx1 = bx0 + black_w
        draw.rounded_rectangle(
            [bx0, kb_top, bx1, kb_top + black_h],
            radius=black_r,
            fill=(15, 23, 42, 255),
        )

    return img


def rewrite_index_html(html: str) -> str:
    """Rewrite /static/ URLs to ./ and inject PWA metadata, flag, and SW registration."""
    out = html.replace("/static/", "./")

    if "</head>" not in out:
        raise ValueError("index.html is missing </head>")
    out = out.replace("</head>", f"{HEAD_INJECTION}</head>", 1)

    # Ensure window.PIANOSTUDIO_OFFLINE_PWA = true; runs before storage_adapter.js & app.js
    marker = '<script src="./storage_adapter.js"></script>'
    if marker not in out:
        raise ValueError(f"index.html is missing expected marker: {marker}")
    out = out.replace(marker, f"{PWA_FLAG_SNIPPET}  {marker}", 1)

    if "</body>" not in out:
        raise ValueError("index.html is missing </body>")
    out = out.replace("</body>", f"{SW_REGISTER_SNIPPET}</body>", 1)

    return out


def iter_output_files(out_dir: Path) -> list[Path]:
    """Return sorted list of all regular files under out_dir."""
    return sorted(
        (p for p in out_dir.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(out_dir).as_posix(),
    )


def compute_build_hash(files: Iterable[Path], out_dir: Path) -> str:
    """Compute deterministic 8-char SHA-256 hex digest over sorted files excluding sw.js."""
    hasher = hashlib.sha256()
    for path in files:
        rel = path.relative_to(out_dir).as_posix()
        if rel == "sw.js":
            continue
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(path.read_bytes())
        hasher.update(b"\0")
    return hasher.hexdigest()[:8]


def build_pwa(out_dir: Path, *, force: bool = False) -> str:
    """Build the pure static PWA shell into out_dir and return the generated cache name."""
    if not UI_STATIC_DIR.is_dir():
        raise FileNotFoundError(f"UI static directory not found: {UI_STATIC_DIR}")
    if not MANIFEST_SRC.is_file():
        raise FileNotFoundError(f"Manifest template not found: {MANIFEST_SRC}")
    if not SW_TEMPLATE_SRC.is_file():
        raise FileNotFoundError(f"SW template not found: {SW_TEMPLATE_SRC}")

    if out_dir.exists():
        has_entries = any(out_dir.iterdir())
        looks_like_pwa = (out_dir / "sw.js").is_file() and (out_dir / "manifest.webmanifest").is_file()
        allowed_top = {p.name for p in UI_STATIC_DIR.iterdir()} | {
            "sw.js",
            "manifest.webmanifest",
            "icons",
            "samples",
        }
        unexpected = [p.name for p in out_dir.iterdir() if p.name not in allowed_top]
        if has_entries and (not looks_like_pwa or unexpected) and not force:
            raise RuntimeError(
                f"Refusing to delete non-empty directory with non-PWA contents: {out_dir} (pass --force to override)"
            )
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Copy static assets
    for src in UI_STATIC_DIR.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(UI_STATIC_DIR)
        dst = out_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if rel.as_posix() == "index.html":
            rewritten = rewrite_index_html(src.read_text(encoding="utf-8"))
            dst.write_text(rewritten, encoding="utf-8", newline="\n")
        else:
            shutil.copy2(src, dst)

    # Copy manifest
    shutil.copy2(MANIFEST_SRC, out_dir / "manifest.webmanifest")

    # Generate icons
    icons_dir = out_dir / "icons"
    icons_dir.mkdir(parents=True, exist_ok=True)
    for size in ICON_SIZES:
        icon_img = generate_piano_icon(size)
        icon_img.save(icons_dir / f"icon-{size}.png", format="PNG")

    # Compute asset hash first to cache-bust local JS/CSS references in index.html
    # so Safari HTTP cache can never pair a freshly fetched index.html with a stale app.js.
    asset_hash = compute_build_hash(iter_output_files(out_dir), out_dir)
    index_out = out_dir / "index.html"
    if index_out.is_file():
        idx_html = index_out.read_text(encoding="utf-8")
        idx_html = re.sub(
            r'((?:src|href)="\./[^"#?]+\.(?:js|css))"',
            rf'\1?v={asset_hash}"',
            idx_html,
        )
        index_out.write_text(idx_html, encoding="utf-8", newline="\n")

    # Hash all final sorted files excluding sw.js for exact CACHE_NAME verification
    all_files = iter_output_files(out_dir)
    build_hash = compute_build_hash(all_files, out_dir)
    cache_name = f"pianostudio-pwa-{build_hash}"

    precache_urls = ["./"] + [
        f"./{p.relative_to(out_dir).as_posix()}"
        for p in all_files
        if p.relative_to(out_dir).as_posix() != "sw.js"
    ]

    sw_template = SW_TEMPLATE_SRC.read_text(encoding="utf-8")
    sw_rendered = (
        sw_template
        .replace("__CACHE_NAME__", json.dumps(cache_name))
        .replace("__PRECACHE_URLS__", json.dumps(precache_urls, indent=2))
    )
    (out_dir / "sw.js").write_text(sw_rendered, encoding="utf-8", newline="\n")
    return cache_name


def parse_sw_file(sw_path: Path) -> tuple[str, list[str]]:
    """Extract CACHE_NAME and PRECACHE_URLS from generated sw.js."""
    text = sw_path.read_text(encoding="utf-8")
    cache_match = re.search(r'const\s+CACHE_NAME\s*=\s*("[^"]+")\s*;', text)
    if not cache_match:
        raise ValueError("sw.js missing valid CACHE_NAME constant")
    cache_name = json.loads(cache_match.group(1))

    precache_match = re.search(r"const\s+PRECACHE_URLS\s*=\s*(\[[\s\S]*?\])\s*;", text)
    if not precache_match:
        raise ValueError("sw.js missing valid PRECACHE_URLS array")
    precache_urls = json.loads(precache_match.group(1))
    if not isinstance(precache_urls, list) or not all(isinstance(x, str) for x in precache_urls):
        raise ValueError("sw.js PRECACHE_URLS must be a JSON array of strings")
    return cache_name, precache_urls


def verify_dist(out_dir: Path) -> list[str]:
    """Verify all PWA invariants in out_dir. Returns list of error messages (empty = pass)."""
    errors: list[str] = []

    if not out_dir.is_dir():
        return [f"Output directory does not exist: {out_dir}"]

    all_files = iter_output_files(out_dir)

    # 1. Zero forbidden media/model/archive files
    for path in all_files:
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            errors.append(f"Forbidden file extension in dist: {path.relative_to(out_dir).as_posix()}")

    # 1b. Validate bundled 30-key piano sample bank (samples/piano/manifest.json + piano_bank.bin)
    sample_manifest_path = out_dir / "samples" / "piano" / "manifest.json"
    sample_bank_path = out_dir / "samples" / "piano" / "piano_bank.bin"
    if not sample_manifest_path.is_file():
        errors.append("Missing samples/piano/manifest.json")
    if not sample_bank_path.is_file():
        errors.append("Missing samples/piano/piano_bank.bin")
    if sample_manifest_path.is_file() and sample_bank_path.is_file():
        bin_size = sample_bank_path.stat().st_size
        max_bank_bytes = int(2.5 * 1024 * 1024)
        if bin_size <= 0 or bin_size > max_bank_bytes:
            errors.append(
                f"samples/piano/piano_bank.bin size out of bounds: {bin_size} B (limit {max_bank_bytes} B)"
            )
        try:
            sm = json.loads(sample_manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid samples/piano/manifest.json: {exc}")
        else:
            expected_midis = list(range(21, 109, 3))
            if sm.get("version") != 1:
                errors.append(f"Unexpected sample manifest version: {sm.get('version')!r}")
            if sm.get("format") != "audio/mpeg":
                errors.append(f"Unexpected sample manifest format: {sm.get('format')!r}")
            if sm.get("bank") != "piano_bank.bin":
                errors.append(f"Unexpected sample manifest bank: {sm.get('bank')!r}")
            notes = sm.get("notes")
            if not isinstance(notes, list) or len(notes) != len(expected_midis):
                errors.append(
                    f"Sample manifest must list {len(expected_midis)} anchor notes, got {len(notes) if isinstance(notes, list) else type(notes).__name__}"
                )
            else:
                got_midis = [n.get("midi") for n in notes if isinstance(n, dict)]
                if got_midis != expected_midis:
                    errors.append(f"Sample manifest anchor MIDIs mismatch: got {got_midis}")
                bank_bytes = sample_bank_path.read_bytes()
                expected_off = 0
                for idx, n in enumerate(notes):
                    if not isinstance(n, dict):
                        errors.append(f"Sample manifest note[{idx}] is not an object")
                        continue
                    off = n.get("offset")
                    length = n.get("length")
                    if (
                        not isinstance(off, int)
                        or not isinstance(length, int)
                        or off < 0
                        or length <= 0
                        or off + length > bin_size
                    ):
                        errors.append(
                            f"Sample manifest note[{idx}] slice out of bounds: offset={off}, length={length}, bin_size={bin_size}"
                        )
                        continue
                    if off != expected_off:
                        errors.append(
                            f"Sample manifest note[{idx}] non-contiguous/overlapping slice: expected offset={expected_off}, got {off}"
                        )
                    expected_off = off + length
                    sl = bank_bytes[off : off + length]
                    fpos = 0
                    if sl.startswith(b"ID3"):
                        if len(sl) < 10:
                            errors.append(f"Sample manifest note[{idx}] truncated ID3v2 header")
                            continue
                        tsize = (
                            ((sl[6] & 0x7F) << 21)
                            | ((sl[7] & 0x7F) << 14)
                            | ((sl[8] & 0x7F) << 7)
                            | (sl[9] & 0x7F)
                        )
                        fpos = 10 + tsize
                    valid_frame = False
                    if fpos + 4 <= len(sl):
                        b0, b1, b2 = sl[fpos], sl[fpos + 1], sl[fpos + 2]
                        valid_frame = (
                            b0 == 0xFF
                            and (b1 & 0xE0) == 0xE0
                            and ((b1 >> 3) & 0x03) != 1
                            and ((b1 >> 1) & 0x03) != 0
                            and ((b2 >> 4) & 0x0F) not in (0, 15)
                            and ((b2 >> 2) & 0x03) != 3
                        )
                    if not valid_frame:
                        errors.append(f"Sample manifest note[{idx}] lacks valid MPEG audio frame header")
                    elif not any(sl[fpos + 4 :]):
                        errors.append(f"Sample manifest note[{idx}] has zeroed MPEG payload")
                if not errors and expected_off != bin_size:
                    errors.append(f"Sample bank trailing/uncovered bytes: covered {expected_off} of {bin_size}")

    # 2. Scan ALL .html, .js, .css, .webmanifest files for forbidden /static/ references
    for path in all_files:
        if path.suffix.lower() not in SCAN_SUFFIXES:
            continue
        content = path.read_text(encoding="utf-8", errors="ignore")
        if "/static/" in content:
            errors.append(f"Forbidden '/static/' reference found in: {path.relative_to(out_dir).as_posix()}")

    # 3. Validate index.html references and required injections
    index_path = out_dir / "index.html"
    if not index_path.is_file():
        errors.append("Missing index.html")
    else:
        index_html = index_path.read_text(encoding="utf-8")
        if "window.PIANOSTUDIO_OFFLINE_PWA = true;" not in index_html:
            errors.append("index.html missing window.PIANOSTUDIO_OFFLINE_PWA = true;")
        else:
            flag_pos = index_html.find("window.PIANOSTUDIO_OFFLINE_PWA = true;")
            adapter_pos = index_html.find("./storage_adapter.js")
            app_pos = index_html.find("./app.js")
            if adapter_pos != -1 and flag_pos > adapter_pos:
                errors.append("window.PIANOSTUDIO_OFFLINE_PWA must be set before storage_adapter.js")
            if app_pos != -1 and flag_pos > app_pos:
                errors.append("window.PIANOSTUDIO_OFFLINE_PWA must be set before app.js")

        if 'href="./icons/icon-192.png"' not in index_html:
            errors.append('index.html missing favicon link href="./icons/icon-192.png"')
        if 'href="./manifest.webmanifest"' not in index_html:
            errors.append('index.html missing manifest link href="./manifest.webmanifest"')
        if "apple-touch-icon" not in index_html:
            errors.append("index.html missing apple-touch-icon link")
        if "發現新版本，點此更新" not in index_html:
            errors.append("index.html missing zh-TW SW update banner text")

        out_resolved = out_dir.resolve()
        for match in re.finditer(r'(?:src|href)="(\./[^"#?]+)"', index_html):
            ref = match.group(1)
            if ref in ("./", "./sw.js"):
                continue
            target = (out_dir / ref[2:]).resolve()
            if not target.is_relative_to(out_resolved):
                errors.append(f"index.html references path outside dist: {ref}")
                continue
            if not target.is_file():
                errors.append(f"index.html references missing asset: {ref}")

    # 4. Validate manifest.webmanifest
    manifest_path = out_dir / "manifest.webmanifest"
    if not manifest_path.is_file():
        errors.append("Missing manifest.webmanifest")
    else:
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"Invalid manifest.webmanifest JSON: {exc}")
        else:
            if manifest.get("start_url") != "./":
                errors.append(f"manifest.start_url must be './', got {manifest.get('start_url')!r}")
            if manifest.get("scope") != "./":
                errors.append(f"manifest.scope must be './', got {manifest.get('scope')!r}")
            out_resolved = out_dir.resolve()
            for icon in manifest.get("icons", []):
                src = icon.get("src", "")
                if not src.startswith("./"):
                    errors.append(f"manifest icon src must be relative './...', got {src!r}")
                else:
                    icon_target = (out_dir / src[2:]).resolve()
                    if not icon_target.is_relative_to(out_resolved):
                        errors.append(f"manifest icon escapes dist: {src}")
                    elif not icon_target.is_file():
                        errors.append(f"manifest icon missing on disk: {src}")

    # 5. Validate sw.js precache parity
    sw_path = out_dir / "sw.js"
    if not sw_path.is_file():
        errors.append("Missing sw.js")
    else:
        try:
            cache_name, precache_urls = parse_sw_file(sw_path)
        except ValueError as exc:
            errors.append(str(exc))
        else:
            if not re.fullmatch(r"pianostudio-pwa-[0-9a-f]{8}", cache_name):
                errors.append(f"Unexpected CACHE_NAME format: {cache_name!r}")
            else:
                expected_cache = f"pianostudio-pwa-{compute_build_hash(all_files, out_dir)}"
                if cache_name != expected_cache:
                    errors.append(
                        f"sw.js CACHE_NAME hash mismatch: sw.js has {cache_name!r}, disk content hashes to {expected_cache!r}"
                    )
            if "./" not in precache_urls:
                errors.append("sw.js PRECACHE_URLS must include './'")
            if "./sw.js" in precache_urls:
                errors.append("sw.js PRECACHE_URLS must NOT include './sw.js'")

            disk_urls = {
                f"./{p.relative_to(out_dir).as_posix()}"
                for p in all_files
                if p.relative_to(out_dir).as_posix() != "sw.js"
            }
            expected_urls = disk_urls | {"./"}
            precache_set = set(precache_urls)

            missing_in_sw = sorted(expected_urls - precache_set)
            extra_in_sw = sorted(precache_set - expected_urls)
            if missing_in_sw:
                errors.append(f"sw.js precache missing disk files: {missing_in_sw}")
            if extra_in_sw:
                errors.append(f"sw.js precache lists nonexistent files: {extra_in_sw}")
            if len(precache_urls) != len(precache_set):
                errors.append("sw.js PRECACHE_URLS contains duplicate entries")

    return errors


def directory_size_bytes(out_dir: Path) -> int:
    return sum(p.stat().st_size for p in iter_output_files(out_dir))


def run_self_test() -> int:
    """Test build + verify + tamper detection in an isolated temp directory."""
    with tempfile.TemporaryDirectory(prefix="pianostudio_pwa_test_") as tmp:
        tmp_dir = Path(tmp) / "pwa"
        cache_name = build_pwa(tmp_dir)
        errors = verify_dist(tmp_dir)
        if errors:
            print("SELF-TEST FAIL: clean build failed verification:", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            return 1

        # Tamper 1: inject /static/ leak inside a .js file
        app_js = tmp_dir / "app.js"
        original_app_js = app_js.read_text(encoding="utf-8")
        app_js.write_text(original_app_js + '\n// leak /static/should_fail.js\n', encoding="utf-8")
        leak_errors = verify_dist(tmp_dir)
        if not any("/static/" in e and "app.js" in e for e in leak_errors):
            print("SELF-TEST FAIL: tamper check did not catch /static/ leak in app.js", file=sys.stderr)
            return 1
        app_js.write_text(original_app_js, encoding="utf-8")

        # Tamper 2: delete a precached asset
        icon_192 = tmp_dir / "icons" / "icon-192.png"
        icon_bytes = icon_192.read_bytes()
        icon_192.unlink()
        missing_errors = verify_dist(tmp_dir)
        if not any("icon-192.png" in e for e in missing_errors):
            print("SELF-TEST FAIL: tamper check did not catch missing precache asset", file=sys.stderr)
            return 1
        icon_192.write_bytes(icon_bytes)

        # Tamper 3: drop forbidden .mp3 file
        dummy_mp3 = tmp_dir / "dummy.mp3"
        dummy_mp3.write_bytes(b"ID3")
        mp3_errors = verify_dist(tmp_dir)
        if not any("dummy.mp3" in e for e in mp3_errors):
            print("SELF-TEST FAIL: tamper check did not catch forbidden .mp3 file", file=sys.stderr)
            return 1
        dummy_mp3.unlink()

        size_mb = directory_size_bytes(tmp_dir) / (1024 * 1024)
        print(f"SELF-TEST PASS: {cache_name} ({size_mb:.2f} MB) — clean build + 3 tamper checks passed.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Build and verify the PianoStudio offline PWA shell.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=REPO_ROOT / "dist" / "pwa",
        help="Target output directory (default: dist/pwa)",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify output directory invariants after build (fail on error).",
    )
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run isolated build + verify + tamper-detection self-test.",
    )
    args = parser.parse_args()

    if args.self_test:
        return run_self_test()

    out_dir = args.out_dir.resolve()
    cache_name = build_pwa(out_dir)
    total_bytes = directory_size_bytes(out_dir)
    print(f"Built PWA shell -> {out_dir} (cache={cache_name}, size={total_bytes:,} bytes / {total_bytes / (1024 * 1024):.2f} MB)")

    if args.verify:
        errors = verify_dist(out_dir)
        if errors:
            print("VERIFY FAIL:", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            return 1
        print(f"VERIFY PASS: all checks passed for {out_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
