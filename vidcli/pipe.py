"""Pipe mode: JSON Lines over stdin/stdout, persistent process."""

import json
import sys

from .core import (
    UsageError,
    import_video,
    list_videos,
    resolve_record,
)


def run_pipe(cache_dir=None):
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            response = _handle(request, cache_dir)
        except Exception as exc:  # noqa: BLE001 - one line must not bring down the pipe
            response = {"ok": False, "error": str(exc)}
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


def _handle(request, cache_dir):
    if not isinstance(request, dict):
        raise UsageError("the request must be a JSON object")
    op = request.get("op")

    if op in ("import", "thumb", "thumbnail"):
        max_height = request.get("max_height")
        if max_height is not None:
            max_height = int(max_height)
        rec = import_video(
            request["input"],
            url=request.get("url"),
            source=request.get("source"),
            time_spec=request.get("time"),
            width=int(request.get("width", 480)),
            fmt=request.get("format", "jpeg"),
            max_height=max_height,
            download_dir=request.get("download"),
            force=bool(request.get("force", request.get("refresh", False))),
            cache_dir=cache_dir,
        )
        return {"ok": True, **rec}

    if op == "resolve" or op == "video":
        rec = resolve_record(
            request.get("input") or request["thumbnail"], cache_dir=cache_dir
        )
        return {"ok": True, **rec}

    if op == "list":
        records = list_videos(
            query=request.get("query"),
            has_path=bool(request.get("has_path", False)),
            has_url=bool(request.get("has_url", False)),
            source=request.get("source"),
            missing=bool(request.get("missing", False)),
            limit=request.get("limit"),
            cache_dir=cache_dir,
        )
        return {"ok": True, "videos": records}

    raise UsageError(f"unknown operation: {op!r}")
