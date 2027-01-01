"""Read-only single-IP LAN QR transfer server for PianoStudio."""
from __future__ import annotations

import atexit
import hmac
import html
import ipaddress
import json
import os
import secrets
import socket
import sys
import threading
import time
import urllib.parse
import uuid
import weakref
from pathlib import Path
from typing import Callable

from werkzeug.serving import ThreadedWSGIServer, WSGIRequestHandler
from werkzeug.utils import send_file
from werkzeug.wrappers import Request, Response

from pianosheet.qr_svg import render_qr_svg
from pianosheet.score_assets import _is_valid_segment, resolve_song_display_title
from pianosheet.song_pack import (
    MAX_BUNDLE_SONGS,
    build_song_bundle,
    normalize_prewarm_options,
    pack_zip_path,
    prewarm_and_pack_song,
)


DEFAULT_LAN_PORT = int(os.environ.get("PIANOSHEET_LAN_PORT", "7861"))
DEFAULT_LAN_TTL_S = 1800.0

_PRIVATE_NETWORKS = tuple(
    ipaddress.IPv4Network(network)
    for network in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")
)
_WSL_DOCKER_NETWORK = ipaddress.IPv4Network("172.16.0.0/12")


def _rank_and_filter_ipv4s(
    raw_ips: list[str], default_ip: str | None = None
) -> list[dict]:
    """Return sorted, deduplicated RFC1918 addresses suitable for LAN sharing."""
    addresses: list[str] = []
    seen: set[str] = set()

    for raw_ip in raw_ips:
        try:
            address = ipaddress.IPv4Address(str(raw_ip).strip())
        except (ValueError, TypeError, AttributeError):
            continue

        if not any(address in network for network in _PRIVATE_NETWORKS):
            continue

        ip = str(address)
        if ip not in seen:
            seen.add(ip)
            addresses.append(ip)

    ranked: list[dict] = []
    for ip in addresses:
        address = ipaddress.IPv4Address(ip)
        is_virtual = (
            ip.startswith("192.168.56.")
            or ip.startswith("192.168.137.")
            or address in _WSL_DOCKER_NETWORK
        )

        if ip == default_ip and not is_virtual:
            label = f"{ip} (預設區網)"
        elif is_virtual:
            label = f"{ip} (虛擬網卡)"
        else:
            label = ip

        ranked.append({"ip": ip, "label": label, "is_virtual": is_virtual})

    def sort_key(item: dict) -> tuple[int, int, int, str]:
        ip = item["ip"]
        is_virtual = item["is_virtual"]
        if ip.startswith("192.168."):
            network_rank = 0
        elif ip.startswith("10."):
            network_rank = 1
        else:
            network_rank = 2

        return (
            1 if is_virtual else 0,
            0 if (not is_virtual and ip == default_ip) else 1,
            network_rank,
            ip,
        )

    ranked.sort(key=sort_key)
    return ranked


def detect_lan_ipv4s() -> list[dict]:
    default_ip: str | None = None
    probe = None
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("192.0.2.1", 80))
        default_ip = probe.getsockname()[0]
    except OSError:
        pass
    finally:
        if probe is not None:
            try:
                probe.close()
            except OSError:
                pass

    host_ips: list[str] = []
    try:
        host_infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
        host_ips = [info[4][0] for info in host_infos if len(info) > 4]
    except OSError:
        pass

    return _rank_and_filter_ipv4s(
        [default_ip, *host_ips] if default_ip is not None else host_ips,
        default_ip=default_ip,
    )


class _QuietWSGIRequestHandler(WSGIRequestHandler):
    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        return None


class _ExclusiveThreadedWSGIServer(ThreadedWSGIServer):
    allow_reuse_address = False

    def __init__(self, host: str, port: int, app) -> None:
        super().__init__(host, port, app, handler=_QuietWSGIRequestHandler)

    def server_bind(self) -> None:
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def log(self, type, message, *args) -> None:
        return None


def _can_exclusively_bind(host: str, port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        try:
            s.close()
        except OSError:
            pass


_ACTIVE_MANAGERS: weakref.WeakSet[LanShareManager] = weakref.WeakSet()
_atexit_registered = False
_atexit_guard = threading.Lock()


def _cleanup_all_managers() -> None:
    for mgr in list(_ACTIVE_MANAGERS):
        try:
            mgr.close()
        except Exception:
            pass


def _register_manager(mgr: LanShareManager) -> None:
    global _atexit_registered
    with _atexit_guard:
        _ACTIVE_MANAGERS.add(mgr)
        if not _atexit_registered:
            atexit.register(_cleanup_all_managers)
            _atexit_registered = True


def _json_bytes(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


def _html_response(body: str, status: str = "200 OK") -> Response:
    response = Response(
        body.encode("utf-8"),
        status=status,
        content_type="text/html; charset=utf-8",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def _error_html(message: str, status: str = "403 FORBIDDEN") -> Response:
    return _html_response(
        f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PianoStudio</title>
<style>
body{{margin:0;padding:32px 20px;background:#f5f6f8;color:#25282d;
font:17px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
main{{max-width:520px;margin:12vh auto;padding:28px;background:white;
border-radius:18px;box-shadow:0 8px 30px #0001}}
h1{{font-size:23px}}p{{color:#5b626c}}
</style></head><body><main><h1>PianoStudio 曲包分享</h1>
<p>{html.escape(message)}</p></main></body></html>""",
        status,
    )


def _page_url(token: str, suffix: str = "") -> str:
    return f"/s/{token}{suffix}"


DEFAULT_PWA_RETURN_URL = "https://stringchiang.github.io/PianoStudio/"


def _sanitize_return_url(raw: str | None) -> str:
    if isinstance(raw, str):
        trimmed = raw.strip()
        if trimmed:
            try:
                parsed = urllib.parse.urlparse(trimmed)
                if parsed.scheme in {"http", "https"} and parsed.netloc:
                    return trimmed
            except ValueError:
                pass
    return DEFAULT_PWA_RETURN_URL


def _mobile_page(
    token: str,
    *,
    status: str,
    progress: str,
    error: str | None,
    song_ids: list[str],
    titles: dict[str, str],
    total_bytes: int,
    ready_song_ids: list[str] | None = None,
    return_url: str | None = None,
) -> str:
    title = "PianoStudio 曲包分享"
    safe_return = html.escape(_sanitize_return_url(return_url), quote=True)
    ready_ids = list(ready_song_ids or [])

    if status == "preparing":
        n_total = max(1, len(song_ids))
        n_done = len(ready_ids)
        pct = min(99, int(round((n_done / n_total) * 100)))
        ready_items = []
        for sid in ready_ids:
            stitle = html.escape(titles.get(sid, sid))
            enc = urllib.parse.quote(sid, safe="")
            shref = html.escape(_page_url(token, f"/song/{enc}.pianosheet.zip"), quote=True)
            ready_items.append(f'<li><a href="{shref}">⬇ {stitle}</a></li>')
        ready_block = (
            f'<div id="ready-list-wrap" class="ready-list">'
            f'<p class="size">以下曲目已就緒，可先單首下載（無須等全部完成）：</p>'
            f'<ul id="ready-list">{"".join(ready_items)}</ul></div>'
            if ready_items
            else '<div id="ready-list-wrap" class="ready-list" style="display:none">'
            '<p class="size">以下曲目已就緒，可先單首下載（無須等全部完成）：</p>'
            '<ul id="ready-list"></ul></div>'
        )
        state = f"""
<h1>正在準備曲包（<span id="done-count">{n_done}</span> / {len(song_ids)} 首）</h1>
<div class="bar-wrap"><div id="bar-fill" class="bar-fill" style="width:{pct}%"></div></div>
<p class="progress">{html.escape(progress or '準備打包中...')}</p>
<p class="size">首次打包較多難度或自動移調時會較久，完成後會自動快取，下次只需幾秒。</p>
<div class="spinner" aria-hidden="true"></div>
{ready_block}
<script>
(() => {{
  const url = {json.dumps(_page_url(token, '/status'), ensure_ascii=False)};
  const progress = document.querySelector('.progress');
  const doneEl = document.getElementById('done-count');
  const barEl = document.getElementById('bar-fill');
  const wrapEl = document.getElementById('ready-list-wrap');
  const listEl = document.getElementById('ready-list');
  const total = {n_total};
  window.setInterval(async () => {{
    try {{
      const response = await fetch(url, {{cache: 'no-store'}});
      if (!response.ok) return;
      const data = await response.json();
      if (data.progress) progress.textContent = data.progress;
      if (typeof data.ready_count === 'number') {{
        if (doneEl) doneEl.textContent = String(data.ready_count);
        if (barEl) barEl.style.width = Math.min(99, Math.round((data.ready_count / total) * 100)) + '%';
      }}
      if (Array.isArray(data.ready_songs) && listEl && wrapEl) {{
        if (data.ready_songs.length > 0) {{
          wrapEl.style.display = '';
          listEl.innerHTML = '';
          for (const item of data.ready_songs) {{
            const li = document.createElement('li');
            const a = document.createElement('a');
            a.href = item.url;
            a.textContent = '⬇ ' + item.title;
            li.appendChild(a);
            listEl.appendChild(li);
          }}
        }}
      }}
      if (data.status !== 'preparing') window.location.reload();
    }} catch (_) {{}}
  }}, 1500);
}})();
</script>"""
    elif status == "ready":
        size_text = (
            f"<p class='size'>檔案大小：{total_bytes / (1024 * 1024):.1f} MB</p>"
            if total_bytes
            else ""
        )
        individual = ""
        if len(song_ids) >= 2:
            links = []
            for song_id in song_ids:
                safe_id = html.escape(song_id, quote=True)
                song_title = html.escape(titles.get(song_id, song_id))
                encoded_id = urllib.parse.quote(song_id, safe="")
                song_href = html.escape(_page_url(token, f"/song/{encoded_id}.pianosheet.zip"), quote=True)
                links.append(
                    "<li>"
                    f'<a href="{song_href}">'
                    f"{song_title}</a>"
                    f"<span class='song-id'>{safe_id}</span>"
                    "</li>"
                )
            individual = f"""
<details><summary>單曲下載備援（共 {len(song_ids)} 首）</summary>
<ul>{''.join(links)}</ul></details>"""
        dl_href = html.escape(_page_url(token, "/download"), quote=True)
        state = f"""
<h1>曲包已準備完成</h1>
<p>共 {len(song_ids)} 首歌曲，可一次下載並匯入。</p>
{size_text}
<a id="dl-main-btn" class="download" href="{dl_href}">
⬇ 一鍵下載曲包（{len(song_ids)} 首）</a>
<p id="dl-feedback" class="progress" style="display:none">✅ 已開始下載！下載完成後請點下方「返回 PianoStudio 主畫面」→ 點「📥 匯入曲包」。</p>
<a class="back-btn" href="{safe_return}">← 返回 PianoStudio 主畫面</a>
<ol class="steps">
<li>① 點擊上方藍色按鈕下載至 iPad「檔案 → 下載項目」</li>
<li>② 點「← 返回 PianoStudio 主畫面」後點「📥 匯入曲包」一次匯入全部歌曲</li>
</ol>
<p class="reminder">匯入完成後，可至 iPad「檔案 → 下載項目」刪除此壓縮檔以釋放空間</p>
{individual}
<script>
(() => {{
  const btn = document.getElementById('dl-main-btn');
  const fb = document.getElementById('dl-feedback');
  if (btn && fb) {{
    btn.addEventListener('click', () => {{
      fb.style.display = 'block';
    }});
  }}
}})();
</script>"""
    else:
        message = error or progress or "目前沒有可下載的曲包"
        state = (
            f"<h1>無法下載</h1><p>{html.escape(message)}</p>"
            f'<a class="back-btn" href="{safe_return}">← 返回 PianoStudio 主畫面</a>'
        )

    return f"""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#315efb">
<title>{title}</title>
<style>
*{{box-sizing:border-box}}
body{{margin:0;background:#f4f6fa;color:#20242b;
font:17px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang TC",sans-serif}}
main{{max-width:580px;margin:0 auto;padding:20px 20px 48px}}
.topbar{{display:flex;align-items:center;justify-content:space-between;margin-bottom:14px}}
.top-back{{display:inline-flex;align-items:center;gap:6px;padding:8px 14px;border-radius:12px;
background:#e8eefc;color:#1e40af;text-decoration:none;font-size:15px;font-weight:700}}
.card{{background:#fff;border-radius:22px;padding:24px 22px;
box-shadow:0 8px 32px #18345b12}}
h1{{margin:0 0 14px;font-size:25px;line-height:1.35}}
p{{margin:12px 0}}.progress{{color:#315efb;font-weight:600}}
.size,.reminder,.song-id{{color:#69717e;font-size:14px}}
.bar-wrap{{width:100%;height:10px;background:#e2e8f0;border-radius:999px;overflow:hidden;margin:12px 0}}
.bar-fill{{height:100%;background:#315efb;transition:width .35s ease}}
.download{{display:flex;align-items:center;justify-content:center;
min-height:60px;margin:20px 0 12px;padding:14px 18px;border-radius:16px;
background:#315efb;color:#fff;text-decoration:none;font-size:20px;
font-weight:800;text-align:center;box-shadow:0 5px 16px #315efb44}}
.download:active{{transform:scale(.985);background:#2449ce}}
.back-btn{{display:flex;align-items:center;justify-content:center;
min-height:48px;margin:12px 0 20px;padding:12px 16px;border-radius:14px;
background:#eef2ff;color:#1e3a8a;border:1px solid #c7d2fe;
text-decoration:none;font-size:17px;font-weight:700;text-align:center}}
.back-btn:active{{background:#dbeafe}}
.ready-list{{margin-top:16px;padding-top:12px;border-top:1px solid #e5e7eb}}
.steps{{margin:18px 0;padding-left:0;list-style:none}}
.steps li{{margin:10px 0}}.reminder{{padding:13px;background:#fff7df;
border-radius:10px}}details{{margin-top:20px}}summary{{cursor:pointer;
font-weight:700}}ul{{padding-left:22px}}li{{margin:10px 0}}
li a{{color:#315efb;text-decoration:none;display:block;font-weight:600}}
.song-id{{display:block;word-break:break-all}}
.spinner{{width:32px;height:32px;margin:20px auto;border:4px solid #dce3f5;
border-top-color:#315efb;border-radius:50%;animation:spin 1s linear infinite}}
@keyframes spin{{to{{transform:rotate(360deg)}}}}
</style></head><body><main>
<div class="topbar"><a class="top-back" href="{safe_return}">← 返回 PianoStudio</a></div>
<section class="card">{state}</section>
</main></body></html>"""


class LanShareManager:
    def __init__(
        self,
        results_root: Path,
        *,
        run_variant_fn=None,
        render_lyrics_pdf_fn=None,
        shift_stems_fn=None,
        pack_exporter=None,
        variant_lock=None,
        bind_host: str | None = None,
        default_port: int = DEFAULT_LAN_PORT,
        ttl_s: float = DEFAULT_LAN_TTL_S,
        ip_detector: Callable[[], list[dict]] | None = None,
    ):
        self.results_root = Path(results_root)
        self._run_variant_fn = run_variant_fn
        self._render_lyrics_pdf_fn = render_lyrics_pdf_fn
        self._shift_stems_fn = shift_stems_fn
        self._pack_exporter = pack_exporter
        self._variant_lock = variant_lock
        self._bind_host = bind_host
        self._default_port = default_port
        self._ttl_s = ttl_s
        self._ip_detector = ip_detector

        self._lock = threading.RLock()
        self._status = "idle"
        self._error: str | None = None
        self._progress = ""
        self._song_ids: list[str] = []
        self._song_titles: dict[str, str] = {}
        self._options: dict[str, bool] = normalize_prewarm_options(None)
        self._token: str | None = None
        self._session_id: str | None = None
        self._selected_ip: str | None = None
        self._port: int | None = None
        self._server = None
        self._server_thread = None
        self._bundle_path: Path | None = None
        self._owned_bundles: set[Path] = set()
        self._download_path: Path | None = None
        self._download_name: str | None = None
        self._total_bytes: int = 0
        self._expires_at: float | None = None
        self._active_downloads: int = 0
        self._ready_song_ids: list[str] = []
        self._cancel_event = threading.Event()
        self._worker_thread = None
        self._gen = 0
        _register_manager(self)

    def is_song_active(self, song_id: str) -> bool:
        with self._lock:
            return self._status == "preparing" and song_id in self._song_ids

    def _check_ttl_locked(self) -> None:
        if (
            self._status == "ready"
            and self._expires_at is not None
            and time.time() >= self._expires_at
        ):
            if self._active_downloads > 0:
                self._expires_at = time.time() + min(60.0, self._ttl_s)
            else:
                self._teardown_locked(delete_bundles=True)

    def _stop_server_locked(self) -> None:
        server = self._server
        self._server = None
        self._server_thread = None
        if server is None:
            return
        try:
            server.shutdown()
        except Exception:
            pass
        try:
            server.server_close()
        except Exception:
            pass

    def _start_http_server_locked(self, target_ip: str) -> int:
        bind_addr = self._bind_host if self._bind_host is not None else target_ip
        self._stop_server_locked()

        if self._default_port != 0 and _can_exclusively_bind(bind_addr, self._default_port):
            try:
                server = _ExclusiveThreadedWSGIServer(
                    bind_addr, self._default_port, self._lan_wsgi_app
                )
            except (OSError, SystemExit):
                server = _ExclusiveThreadedWSGIServer(bind_addr, 0, self._lan_wsgi_app)
        else:
            server = _ExclusiveThreadedWSGIServer(bind_addr, 0, self._lan_wsgi_app)

        thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.2},
            name="pianosheet-lan-share",
            daemon=True,
        )
        self._server = server
        self._server_thread = thread
        try:
            thread.start()
        except Exception:
            self._stop_server_locked()
            raise
        return int(server.server_address[1])

    def start(
        self,
        song_ids: list[str],
        options: dict | None = None,
        selected_ip: str | None = None,
    ) -> dict:
        if not isinstance(song_ids, (list, tuple)):
            raise ValueError("song_ids 必須是歌曲識別碼清單")

        clean_ids: list[str] = []
        seen: set[str] = set()
        for song_id in song_ids:
            if not isinstance(song_id, str) or not _is_valid_segment(song_id):
                raise ValueError(f"無效的歌曲識別碼：{song_id!r}")
            if song_id not in seen:
                seen.add(song_id)
                clean_ids.append(song_id)

        if not 1 <= len(clean_ids) <= MAX_BUNDLE_SONGS:
            raise ValueError(f"曲包歌曲數量必須介於 1 到 {MAX_BUNDLE_SONGS} 首")

        ips = (self._ip_detector or detect_lan_ipv4s)() or []
        detected_values = {item.get("ip") for item in ips if isinstance(item, dict)}
        if selected_ip is not None and (
            selected_ip in detected_values or self._bind_host is not None
        ):
            chosen_ip = selected_ip
        elif ips:
            chosen_ip = ips[0].get("ip")
        else:
            chosen_ip = None

        opts = normalize_prewarm_options(options)

        with self._lock:
            self._teardown_locked(delete_bundles=True)

            self._cancel_event = threading.Event()
            cancel_ev = self._cancel_event
            self._session_id = uuid.uuid4().hex[:8]
            session_id = self._session_id
            self._token = secrets.token_urlsafe(16)
            self._song_ids = list(clean_ids)
            self._song_titles = {}
            self._ready_song_ids = []
            self._options = opts
            self._status = "preparing"
            self._error = None
            self._progress = "準備打包中..."
            self._expires_at = None
            self._download_path = None
            self._download_name = None
            self._total_bytes = 0
            self._active_downloads = 0
            self._selected_ip = chosen_ip

            if chosen_ip is not None:
                self._port = self._start_http_server_locked(chosen_ip)

            gen = self._gen
            worker = threading.Thread(
                target=self._run_prepare,
                args=(gen, clean_ids, opts, cancel_ev, session_id),
                name="pianosheet-lan-prepare",
                daemon=True,
            )
            self._worker_thread = worker
            worker.start()
            return self._status_dict_locked(ips)

    def _resolve_title(self, song_id: str) -> str:
        ta_rep = None
        tb_rep = None
        for key, subdir in (("a", "v2-track-a"), ("b", "v2-track-b")):
            rp = self.results_root / subdir / song_id / "report.json"
            if rp.is_file():
                try:
                    data = json.loads(rp.read_text(encoding="utf-8"))
                    if key == "a":
                        ta_rep = data
                    else:
                        tb_rep = data
                except (OSError, json.JSONDecodeError):
                    pass
        return resolve_song_display_title(song_id, ta_rep, tb_rep)

    def _run_prepare(
        self,
        gen: int,
        song_ids: list[str],
        opts: dict[str, bool],
        cancel_ev: threading.Event,
        session_id: str,
    ) -> None:
        packed: list[dict] = []
        bundle_path: Path | None = None

        try:
            for idx, song_id in enumerate(song_ids, 1):
                if cancel_ev.is_set():
                    return

                title = self._resolve_title(song_id)

                with self._lock:
                    if self._gen != gen or cancel_ev.is_set():
                        return
                    self._progress = f"正在處理 ({idx}/{len(song_ids)})：{title}..."
                    self._song_titles[song_id] = title

                def log_cb(message: str, _t: str = title) -> None:
                    with self._lock:
                        if self._gen == gen and not cancel_ev.is_set():
                            self._progress = f"{_t}：{message}"

                result = prewarm_and_pack_song(
                    song_id,
                    self.results_root,
                    opts,
                    run_variant_fn=self._run_variant_fn,
                    render_lyrics_pdf_fn=self._render_lyrics_pdf_fn,
                    shift_stems_fn=self._shift_stems_fn,
                    pack_exporter=self._pack_exporter,
                    variant_lock=self._variant_lock,
                    audio_bitrate="160k",
                    log_cb=log_cb,
                )
                packed.append(
                    {
                        "song_id": song_id,
                        "title": title,
                        "zip_path": Path(result["zip_path"]),
                    }
                )
                with self._lock:
                    if self._gen == gen and not cancel_ev.is_set():
                        if song_id not in self._ready_song_ids:
                            self._ready_song_ids.append(song_id)
                        self._progress = f"已完成 {len(self._ready_song_ids)}/{len(song_ids)} 首：{title}"

            if cancel_ev.is_set():
                return

            if len(packed) == 1:
                download_path = packed[0]["zip_path"]
                download_name = f"{packed[0]['song_id']}.pianosheet.zip"
            else:
                with self._lock:
                    if self._gen != gen or cancel_ev.is_set():
                        return
                    self._progress = "正在封裝合輯曲包..."

                bundle_path = (
                    self.results_root
                    / "v2-packs"
                    / "_bundles"
                    / f"PianoStudio-{len(packed)}songs-{session_id}.pianosheet.zip"
                )
                build_song_bundle(packed, bundle_path)
                with self._lock:
                    if bundle_path is not None:
                        self._owned_bundles.add(bundle_path)
                download_path = bundle_path
                download_name = bundle_path.name

            with self._lock:
                if self._gen != gen or cancel_ev.is_set():
                    if bundle_path is not None:
                        try:
                            bundle_path.unlink()
                        except OSError:
                            pass
                    return

                self._bundle_path = bundle_path
                if bundle_path is not None:
                    self._owned_bundles.add(bundle_path)
                self._download_path = download_path
                self._download_name = download_name
                self._total_bytes = int(download_path.stat().st_size)
                self._status = "ready"
                self._progress = "就緒"
                self._error = None
                self._expires_at = time.time() + self._ttl_s

        except Exception as exc:
            with self._lock:
                if self._gen == gen:
                    self._status = "error"
                    self._error = str(exc)
                    self._progress = "打包失敗"

    def switch_ip(self, ip: str) -> dict:
        if not isinstance(ip, str) or not ip.strip():
            raise ValueError("IP 位址不可為空")

        with self._lock:
            self._check_ttl_locked()
            if self._status not in {"preparing", "ready"}:
                raise ValueError("目前沒有進行中的分享工作階段")
            self._selected_ip = ip.strip()
            self._port = self._start_http_server_locked(self._selected_ip)
            return self._status_dict_locked()

    def get_status(self) -> dict:
        with self._lock:
            self._check_ttl_locked()
            return self._status_dict_locked()

    def _status_dict_locked(self, ips=None) -> dict:
        share_url = None
        if (
            self._status in {"preparing", "ready"}
            and self._selected_ip
            and self._port
            and self._token
        ):
            share_url = f"http://{self._selected_ip}:{self._port}/s/{self._token}"

        detected_ips = ips if ips is not None else (self._ip_detector or detect_lan_ipv4s)()
        return {
            "status": self._status,
            "progress": self._progress,
            "error": self._error,
            "song_ids": list(self._song_ids),
            "song_count": len(self._song_ids),
            "active_downloads": self._active_downloads,
            "total_bytes": self._total_bytes,
            "local_download_url": "/api/lan-share/download" if self._status == "ready" else None,
            "ips": detected_ips,
            "selected_ip": self._selected_ip,
            "port": self._port,
            "share_url": share_url,
            "qr_svg": render_qr_svg(share_url) if share_url else None,
            "expires_at": self._expires_at if self._status == "ready" else None,
        }

    def get_download_info(self) -> tuple[Path, str] | None:
        with self._lock:
            self._check_ttl_locked()
            if (
                self._status == "ready"
                and self._download_path is not None
                and self._download_path.is_file()
            ):
                return (
                    self._download_path,
                    self._download_name or self._download_path.name,
                )
            return None

    def stop(self, *, force: bool = False) -> dict:
        with self._lock:
            if self._active_downloads > 0 and not force:
                return {
                    "stopped": False,
                    "active_downloads": self._active_downloads,
                    "warning": (
                        f"目前有 {self._active_downloads} 個 iPad 下載正在進行中，"
                        "確定要強制停止嗎？"
                    ),
                }
            self._teardown_locked(delete_bundles=True)
            return {"stopped": True, "active_downloads": 0}

    def close(self) -> None:
        with self._lock:
            self._teardown_locked(delete_bundles=True)

    def _teardown_locked(self, *, delete_bundles: bool = True) -> None:
        self._cancel_event.set()
        self._gen += 1
        self._status = "idle"
        self._token = None
        self._expires_at = None
        self._download_path = None
        self._download_name = None
        self._total_bytes = 0
        self._ready_song_ids = []
        self._port = None
        to_delete = set(self._owned_bundles)
        if self._bundle_path is not None:
            to_delete.add(self._bundle_path)
        self._bundle_path = None
        self._owned_bundles.clear()
        self._error = None
        self._progress = ""

        self._stop_server_locked()

        if delete_bundles:
            for path in to_delete:
                if path is None:
                    continue
                try:
                    if path.is_file():
                        path.unlink()
                except OSError:
                    pass

    def _lan_wsgi_app(self, environ, start_response):
        req = Request(environ)
        if req.method not in {"GET", "HEAD"}:
            response = _error_html("只允許 GET 或 HEAD 請求。", "405 METHOD NOT ALLOWED")
            response.headers["Allow"] = "GET, HEAD"
            return response(environ, start_response)

        path = req.path
        if not path.startswith("/s/"):
            return _error_html("找不到此頁面。", "404 NOT FOUND")(environ, start_response)

        remainder = path[len("/s/") :]
        parts = remainder.split("/")
        if not parts or not parts[0]:
            return _error_html("找不到此頁面。", "404 NOT FOUND")(environ, start_response)

        req_token = parts[0]
        route = parts[1] if len(parts) > 1 else ""
        song_id: str | None = None

        if len(parts) == 1:
            route = ""
        elif len(parts) == 2 and route in {"status", "download"}:
            pass
        elif len(parts) == 3 and route == "song" and parts[2].endswith(".pianosheet.zip"):
            song_id = parts[2][: -len(".pianosheet.zip")]
        else:
            return _error_html("找不到此頁面。", "404 NOT FOUND")(environ, start_response)

        file_path: Path | None = None
        download_name: str | None = None
        dec_active: Callable[[], None] | None = None

        with self._lock:
            self._check_ttl_locked()
            token = self._token
            if token is None or not hmac.compare_digest(req_token, token):
                resp = _error_html("連結已失效或過期，請在電腦端重新開啟 QR 傳送。")
                return resp(environ, start_response)

            current_status = self._status
            progress = self._progress
            error = self._error
            total_bytes = self._total_bytes
            song_ids = list(self._song_ids)
            titles = dict(self._song_titles)
            ready_ids = list(self._ready_song_ids)

            if route == "status":
                ready_songs = [
                    {
                        "id": sid,
                        "title": titles.get(sid, sid),
                        "url": _page_url(req_token, f"/song/{urllib.parse.quote(sid, safe='')}.pianosheet.zip"),
                    }
                    for sid in ready_ids
                ]
                resp = Response(
                    _json_bytes(
                        {
                            "status": current_status,
                            "progress": progress,
                            "error": error,
                            "song_count": len(song_ids),
                            "ready_count": len(ready_ids),
                            "ready_songs": ready_songs,
                            "total_bytes": total_bytes,
                            "download_url": (
                                _page_url(req_token, "/download")
                                if current_status == "ready"
                                else None
                            ),
                        }
                    ),
                    content_type="application/json; charset=utf-8",
                )
                resp.headers["Cache-Control"] = "no-store"
                return resp(environ, start_response)

            if route == "":
                page = _mobile_page(
                    req_token,
                    status=current_status,
                    progress=progress,
                    error=error,
                    song_ids=song_ids,
                    titles=titles,
                    total_bytes=total_bytes,
                    ready_song_ids=ready_ids,
                    return_url=req.args.get("return"),
                )
                return _html_response(page)(environ, start_response)

            if song_id is not None:
                song_is_ready = current_status == "ready" or (
                    current_status == "preparing" and song_id in ready_ids
                )
                if not song_is_ready:
                    return _error_html("此歌曲尚未打包完成，請稍候再試。")(environ, start_response)
                if song_id not in song_ids or not _is_valid_segment(song_id):
                    return _error_html("找不到此歌曲。", "404 NOT FOUND")(environ, start_response)
                file_path = pack_zip_path(song_id, self.results_root)
                download_name = f"{song_id}.pianosheet.zip"
            else:
                if current_status != "ready":
                    return _error_html("曲包尚未準備完成或已過期，請稍後再試。")(environ, start_response)
                file_path = self._download_path
                download_name = self._download_name

            if file_path is None or not file_path.is_file():
                return _error_html("曲包檔案不存在或已過期，請在電腦端重新開啟 QR 傳送。")(
                    environ, start_response
                )

            self._active_downloads += 1
            self._expires_at = time.time() + self._ttl_s
            decremented = False

            def _dec() -> None:
                nonlocal decremented
                if decremented:
                    return
                decremented = True
                with self._lock:
                    self._active_downloads = max(0, self._active_downloads - 1)

            dec_active = _dec

        # Stream outside self._lock so concurrent status polls & downloads never block!
        assert file_path is not None and dec_active is not None
        try:
            response = send_file(
                file_path,
                req.environ,
                mimetype="application/zip",
                as_attachment=True,
                download_name=download_name or file_path.name,
                conditional=True,
            )
        except Exception:
            dec_active()
            raise

        response.call_on_close(dec_active)
        return response(environ, start_response)
