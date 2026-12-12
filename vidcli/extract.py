"""Thumbnail generation: yt-dlp (library) and ffmpeg (subprocess)."""

import glob
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .probe import ffprobe_meta


class ExtractionError(RuntimeError):
    pass


VIDEO_EXTS = {
    ".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".flv",
    ".wmv", ".mpg", ".mpeg", ".ts", ".3gp", ".ogv",
}


def ensure_tools():
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            raise ExtractionError(f"'{tool}' was not found in PATH")


def have_ytdlp():
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        return False
    return True


def parse_time(spec, duration):
    """Convert --time (seconds, 'HH:MM:SS' or 'N%') to seconds.

    Without a spec it returns 10% of the duration (representative frame).
    """
    duration = float(duration or 0.0)
    if spec is None:
        return max(0.0, duration * 0.10)
    s = str(spec).strip()
    if not s:
        return max(0.0, duration * 0.10)
    if s.endswith("%"):
        try:
            return max(0.0, duration * float(s[:-1]) / 100.0)
        except ValueError as exc:
            raise ExtractionError(f"invalid --time: {spec!r}") from exc
    if ":" in s:
        try:
            total = 0.0
            for part in s.split(":"):
                total = total * 60.0 + float(part)
            return max(0.0, total)
        except ValueError as exc:
            raise ExtractionError(f"invalid --time: {spec!r}") from exc
    try:
        return max(0.0, float(s))
    except ValueError as exc:
        raise ExtractionError(f"invalid --time: {spec!r}") from exc


def extract_frame(video_path, dst, time_spec=None, width=480, fmt="jpeg", duration=None):
    """Extract a representative frame from a local video. Returns the second used."""
    ensure_tools()
    if duration is None:
        duration = ffprobe_meta(video_path).get("duration", 0.0) or 0.0
    seconds = parse_time(time_spec, duration)
    if duration > 0:
        seconds = min(seconds, max(0.0, duration - 0.05))

    tmp = str(dst) + ".tmp.jpg"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{seconds:.3f}",
        "-i", str(video_path),
        "-vf", f"thumbnail,scale={int(width)}:-2",
        "-frames:v", "1",
        *_encode_args("jpeg"),
        tmp,
    ]
    try:
        _run(cmd)
        normalize_image(tmp, dst, width, fmt)
    finally:
        _remove(tmp)
    return round(seconds, 3)


def normalize_image(src, dst, width=480, fmt="jpeg"):
    """Scale/convert an image into the final thumbnail."""
    ensure_tools()
    dst = Path(dst)
    tmp = str(dst.with_name(dst.stem + ".tmp" + dst.suffix))
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-vf", f"scale={int(width)}:-2",
        "-frames:v", "1",
        *_encode_args(fmt),
        tmp,
    ]
    _run(cmd)
    os.replace(tmp, dst)


def fetch_info(url):
    """Metadata for a URL without downloading the video."""
    ydl = _ytdlp()
    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    with ydl.YoutubeDL(opts) as obj:
        return obj.extract_info(url, download=False)


def fetch_original_thumbnail(url):
    """Download the URL's original thumbnail. Returns (info, temp_path, tmpdir)."""
    ydl = _ytdlp()
    tmpdir = tempfile.mkdtemp(prefix="vidcli-url-")
    template = os.path.join(tmpdir, "thumb.%(ext)s")
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "writethumbnail": True,
        "outtmpl": template,
    }
    try:
        with ydl.YoutubeDL(opts) as obj:
            info = obj.extract_info(url, download=True)
        files = [p for p in glob.glob(os.path.join(tmpdir, "thumb.*")) if os.path.isfile(p)]
        if not files:
            raise ExtractionError(
                "yt-dlp could not get an original thumbnail for this URL; try --source frame"
            )
        files.sort(key=os.path.getmtime, reverse=True)
        return info, files[0], tmpdir
    except Exception:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise


def _format_selector(max_height=None):
    if max_height:
        height = int(max_height)
        return (
            f"bestvideo[height<={height}]+bestaudio/"
            f"best[height<={height}]/best"
        )
    return "bestvideo*+bestaudio/best"


def download_video(url, max_height=None):
    """Download the video to a temp dir (to extract a frame from a URL). Returns (info, path, tmpdir)."""
    ydl = _ytdlp()
    tmpdir = tempfile.mkdtemp(prefix="vidcli-dl-")
    template = os.path.join(tmpdir, "video.%(ext)s")
    opts = {
        "quiet": True,
        "no_warnings": True,
        "outtmpl": template,
        "format": _format_selector(max_height),
    }
    try:
        with ydl.YoutubeDL(opts) as obj:
            info = obj.extract_info(url, download=True)
            prepared = obj.prepare_filename(info)
        path = prepared if os.path.isfile(prepared) else None
        if path is None:
            files = [p for p in glob.glob(os.path.join(tmpdir, "video.*")) if os.path.isfile(p)]
            if not files:
                raise ExtractionError("could not download the video from the URL")
            files.sort(key=os.path.getmtime, reverse=True)
            path = files[0]
        return info, path, tmpdir
    except Exception:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise


def download_to(url, out_dir, fmt=None, name=None, max_height=None):
    """Download a video into ``out_dir`` using the metadata name.

    Returns (info, final_path). Use ``name`` only to force a template.
    """
    ensure_tools()
    ydl = _ytdlp()
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    start = time.time() - 2

    opts = {
        "quiet": True,
        "no_warnings": True,
        "format": fmt or _format_selector(max_height),
    }
    if name:
        opts["outtmpl"] = os.path.join(out_dir, name)
    else:
        opts["paths"] = {"home": out_dir}

    with ydl.YoutubeDL(opts) as obj:
        info = obj.extract_info(url, download=True)
        candidates = _recent_videos(out_dir, start)
        if not candidates:
            prepared = obj.prepare_filename(info)
            if os.path.isfile(prepared):
                candidates = [prepared]
        for entry in info.get("requested_downloads") or []:
            filepath = entry.get("filepath") or entry.get("_filename")
            if filepath and os.path.isfile(filepath):
                candidates.append(filepath)

    candidates = [p for p in candidates if os.path.isfile(p)]
    if not candidates:
        raise ExtractionError("yt-dlp finished but the downloaded file was not found")
    candidates.sort(key=os.path.getmtime, reverse=True)
    return info, candidates[0]


def _recent_videos(directory, since):
    found = []
    for root, _dirs, names in os.walk(directory):
        for name in names:
            path = os.path.join(root, name)
            if os.path.splitext(name)[1].lower() not in VIDEO_EXTS:
                continue
            try:
                if os.path.getmtime(path) >= since:
                    found.append(path)
            except OSError:
                pass
    return found


def info_url(info, fallback=None):
    return (info or {}).get("webpage_url") or fallback


def info_key(info):
    info = info or {}
    extractor = info.get("extractor_key") or info.get("extractor") or "url"
    video_id = info.get("id") or "unknown"
    return f"url:{extractor}:{video_id}"


def _ytdlp():
    if not have_ytdlp():
        raise ExtractionError(
            "the 'yt-dlp' package is not importable with this Python; "
            "is it installed on the system? (python3 -c 'import yt_dlp')"
        )
    import yt_dlp
    return yt_dlp


def _encode_args(fmt):
    if fmt == "webp":
        return ["-c:v", "libwebp", "-quality", "80"]
    return ["-q:v", "2"]


def _run(cmd):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True)
    except OSError as exc:
        raise ExtractionError(f"could not run {cmd[0]}: {exc}") from exc
    if out.returncode != 0:
        err = (out.stderr or "").strip().splitlines()
        detail = err[-1] if err else f"code {out.returncode}"
        raise ExtractionError(f"ffmpeg failed: {detail}")


def _remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
