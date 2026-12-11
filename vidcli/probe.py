"""Video metadata via ffprobe (subprocess)."""

import json
import subprocess


class ProbeError(RuntimeError):
    pass


def ffprobe_meta(path):
    """Return a dict with duration, width, height, vcodec. Empty on failure."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        "-select_streams", "v:0",
        str(path),
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return {}
    if out.returncode != 0:
        return {}
    try:
        data = json.loads(out.stdout)
    except ValueError:
        return {}

    fmt = data.get("format") or {}
    streams = data.get("streams") or []
    st = streams[0] if streams else {}

    duration = _to_float(fmt.get("duration")) or _to_float(st.get("duration"))
    return {
        "duration": duration or 0.0,
        "width": int(st.get("width") or 0),
        "height": int(st.get("height") or 0),
        "vcodec": st.get("codec_name") or "",
    }


def probe_duration(path):
    return ffprobe_meta(path).get("duration", 0.0) or 0.0


def _to_float(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
