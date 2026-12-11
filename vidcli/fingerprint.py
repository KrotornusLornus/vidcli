"""Stable video fingerprint: partial hash (head/tail) + ffprobe metadata.

The fingerprint does not depend on the path, so it survives renames and
moves. The full hash (``full=True``) is slower but exact.
"""

import hashlib
import os

from .probe import ffprobe_meta

FP_VERSION = "v1"
CHUNK = 1024 * 1024


def sha256_file(path, chunk=CHUNK):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def video_fingerprint(path, full=False):
    """Compute the fingerprint of a local video.

    Returns a dict with: fingerprint, size, duration, width, height, vcodec.
    """
    path = os.fspath(path)
    size = os.path.getsize(path)
    meta = ffprobe_meta(path)

    h = hashlib.sha256()
    h.update(FP_VERSION.encode())
    h.update(b"|")
    h.update(str(size).encode())
    h.update(b"|")
    h.update(_meta_token(meta).encode())
    h.update(b"|")

    with open(path, "rb") as f:
        if full:
            for block in iter(lambda: f.read(CHUNK), b""):
                h.update(block)
        else:
            h.update(f.read(CHUNK))
            if size > CHUNK:
                f.seek(-CHUNK, os.SEEK_END)
                h.update(f.read(CHUNK))

    return {
        "fingerprint": h.hexdigest(),
        "size": size,
        "duration": meta.get("duration", 0.0),
        "width": meta.get("width", 0),
        "height": meta.get("height", 0),
        "vcodec": meta.get("vcodec", ""),
    }


def _meta_token(meta):
    duration = meta.get("duration", 0.0) or 0.0
    width = meta.get("width", 0) or 0
    height = meta.get("height", 0) or 0
    vcodec = meta.get("vcodec", "") or ""
    return f"{duration:.3f}|{width}x{height}|{vcodec}"


def local_key(fingerprint):
    return "local:" + fingerprint


def url_key(extractor, video_id):
    return f"url:{extractor}:{video_id}"
