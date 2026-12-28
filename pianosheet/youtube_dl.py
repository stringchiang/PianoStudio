"""Safe single-video YouTube audio downloader via yt-dlp + ffmpeg."""
from __future__ import annotations

import math
import re
import urllib.parse
from pathlib import Path
from typing import Callable

from pianosheet.common import PianoSheetError, get_ffmpeg_exe

MAX_DURATION_S = 900  # 15 minutes cap to avoid stalling GPU on long compilations
ALLOWED_YT_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
    }
)
_FALLBACK_AUDIO_EXTS = (".mp3", ".m4a", ".webm", ".opus", ".ogg", ".wav", ".flac")
_UNSAFE_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_NETWORK_ERROR_KEYWORDS = (
    "getaddrinfo",
    "ConnectionError",
    "NameResolutionError",
    "timed out",
    "Network is unreachable",
    "Failed to establish",
)


def _translate_yt_error(exc: Exception) -> PianoSheetError:
    detail = f"{type(exc).__name__}: {exc}"
    if any(kw.lower() in detail.lower() for kw in _NETWORK_ERROR_KEYWORDS):
        return PianoSheetError(
            "下載 YouTube 需連接網路，請確認網路連線後再試（本機 MP3/WAV 音檔轉譜可完全離線使用）。"
        )
    return PianoSheetError(
        f"YouTube 下載失敗（可能為私人／受限影片或需要驗證）：{exc}"
    )


def _sanitize_song_id(name: str) -> str:
    stem = (name or "").strip()
    stem = _UNSAFE_CHARS_RE.sub("_", stem)
    stem = re.sub(r"[\s_]+", "_", stem).strip("._- ")
    return stem[:80] if stem else "song"


def validate_youtube_url(url: str) -> str:
    """Validate that url points to a single public YouTube video."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise PianoSheetError("請輸入 YouTube 網址")
    if len(cleaned) > 512:
        raise PianoSheetError("YouTube 網址過長")
    if any(ch in cleaned for ch in ("\r", "\n", "\x00")):
        raise PianoSheetError("YouTube 網址包含不合法字元")

    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise PianoSheetError("YouTube 網址必須以 http:// 或 https:// 開頭")

    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_YT_HOSTS:
        raise PianoSheetError(f"不支援的網址網域：{host or '(空白)'}（僅支援 YouTube）")

    path = (parsed.path or "").strip()
    if path.lower().startswith("/playlist"):
        raise PianoSheetError("不支援播放清單連結，請貼上單支影片網址")

    if host == "youtu.be":
        seg = path.strip("/").split("/", 1)[0]
        if len(seg) < 4:
            raise PianoSheetError("無效的 youtu.be 影片網址")
        return cleaned

    qs = urllib.parse.parse_qs(parsed.query)
    if path == "/watch":
        vid = (qs.get("v") or [""])[0].strip()
        if not vid:
            raise PianoSheetError("YouTube watch 網址缺少影片 ID (v=)")
        return cleaned
    for prefix in ("/shorts/", "/embed/"):
        if path.startswith(prefix):
            vid = path[len(prefix) :].split("/", 1)[0].strip()
            if len(vid) >= 4:
                return cleaned
    raise PianoSheetError("請貼上有效的單支 YouTube 影片網址（watch?v=、youtu.be/、shorts/ 或 embed/）")


def download_youtube_audio(
    url: str,
    uploads_root: Path,
    custom_title: str = "",
    max_duration_s: int = MAX_DURATION_S,
    log_cb: Callable[[str], None] | None = None,
) -> tuple[str, str, Path]:
    """Download a single public YouTube video's audio track as MP3 via yt-dlp + ffmpeg.

    Returns (song_id, display_title, audio_path).
    """
    valid_url = validate_youtube_url(url)
    uploads_root.mkdir(parents=True, exist_ok=True)

    try:
        import yt_dlp
    except ImportError as exc:
        raise PianoSheetError(f"環境尚未安裝 yt-dlp：{exc}") from exc

    # Step A: probe metadata first (reject live streams / overly long compilations)
    probe_opts = {
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 30,
        "retries": 2,
    }
    try:
        with yt_dlp.YoutubeDL(probe_opts) as ydl:
            info = ydl.extract_info(valid_url, download=False)
    except Exception as exc:
        raise _translate_yt_error(exc) from exc

    if not isinstance(info, dict):
        raise PianoSheetError("無法取得 YouTube 影片資訊")
    if info.get("is_live"):
        raise PianoSheetError("不支援 YouTube 直播串流")
    raw_dur = info.get("duration")
    if raw_dur is None:
        raise PianoSheetError("無法確認影片長度，為避免超長音訊已拒絕下載")
    try:
        duration = float(raw_dur)
    except (TypeError, ValueError) as exc:
        raise PianoSheetError("無法解析影片長度，已拒絕下載") from exc
    if not math.isfinite(duration) or duration <= 0:
        raise PianoSheetError("影片長度異常，已拒絕下載")
    if duration > max_duration_s:
        raise PianoSheetError(
            f"影片長度超過 {max_duration_s // 60} 分鐘上限，請改用單曲影片"
        )

    video_id = str(info.get("id") or "").strip()
    video_title = str(info.get("title") or video_id or "youtube_song").strip()
    display_title = (custom_title or "").strip() or video_title
    base_id = _sanitize_song_id(display_title)
    vid_clean = _sanitize_song_id(video_id)[:16] if video_id else ""
    if vid_clean and vid_clean != "song":
        if base_id == "song":
            song_id = f"yt_{vid_clean}"
        elif base_id.endswith(f"_{vid_clean}"):
            song_id = base_id
        else:
            song_id = f"{base_id[:63]}_{vid_clean}"
    else:
        song_id = base_id

    if log_cb is not None:
        log_cb(f"YouTube 標題：{video_title}（{int(duration)}s），開始下載音軌...")

    # Step B: download best audio and convert to MP3 192kbps
    dl_opts = {
        "format": "bestaudio/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 30,
        "retries": 2,
        "outtmpl": str(uploads_root / f"{song_id}.%(ext)s"),
        "overwrites": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }
    ffmpeg_exe = get_ffmpeg_exe()
    if ffmpeg_exe != "ffmpeg":
        dl_opts["ffmpeg_location"] = str(Path(ffmpeg_exe).parent)
    try:
        with yt_dlp.YoutubeDL(dl_opts) as ydl:
            ydl.download([valid_url])
    except Exception as exc:
        raise _translate_yt_error(exc) from exc

    out_path = uploads_root / f"{song_id}.mp3"
    if not out_path.is_file() or out_path.stat().st_size == 0:
        for ext in _FALLBACK_AUDIO_EXTS:
            cand = uploads_root / f"{song_id}{ext}"
            if cand.is_file() and cand.stat().st_size > 0:
                out_path = cand
                break
    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise PianoSheetError("YouTube 音軌下載完成但找不到輸出音檔")

    return song_id, display_title, out_path
