"""Orchestration: input detection, cache, and high-level operations."""

import os
import re
import shutil

from . import extract
from .fingerprint import local_key, sha256_file, video_fingerprint
from .store import Store

URL_RE = re.compile(r"^https?://", re.IGNORECASE)
IMAGE_EXTS = {".jpg", ".jpeg", ".webp", ".png"}


class UsageError(RuntimeError):
    pass


def is_url(value):
    return bool(URL_RE.match(value or ""))


def import_video(input_value, *, url=None, source=None, time_spec=None, width=480,
                 fmt="jpeg", max_height=None, download_dir=None, force=False,
                 cache_dir=None):
    """Create or update a video record, optionally downloading its content."""
    store = Store(cache_dir)
    tmpdirs = []
    try:
        ctx = _resolve_context(store, input_value, url)
        local_path = ctx["local_path"]
        remote_url = ctx["remote_url"]
        record = ctx["record"]
        fp = ctx["fp"]
        info = None

        if download_dir is not None:
            store_dir = os.path.abspath(download_dir)
            if os.path.exists(store_dir) and not os.path.isdir(store_dir):
                raise UsageError(f"not a directory: {store_dir}")

            if local_path and os.path.isfile(local_path) and not force:
                content_path = local_path
            elif remote_url:
                info, content_path = extract.download_to(
                    remote_url, store_dir, max_height=max_height
                )
            elif local_path and os.path.isfile(local_path):
                os.makedirs(store_dir, exist_ok=True)
                content_path = os.path.join(store_dir, os.path.basename(local_path))
                if os.path.abspath(content_path) != os.path.abspath(local_path):
                    shutil.copyfile(local_path, content_path)
            else:
                raise UsageError("no URL or local video available to download")

            if content_path:
                local_path = content_path
                fp = video_fingerprint(local_path)
                record = _index_content(store, local_path, remote_url, info, fp, record)

        if source is None:
            if remote_url:
                source = "original"
            elif local_path:
                source = "frame"
        source = source or ""
        if source not in ("original", "frame"):
            raise UsageError(
                "could not determine the source: pass a URL or a local video, "
                "or specify --source original|frame"
            )
        if source == "original" and not remote_url:
            raise UsageError("--source original requires a URL (input or --url)")
        if source == "frame" and not local_path and not remote_url:
            raise UsageError("--source frame requires a local video or a URL")

        if (not force and record and record.get("source") == source
                and _thumb_ok(record)):
            return record

        if source == "original":
            try:
                info2, thumb_src, tmpdir = extract.fetch_original_thumbnail(remote_url)
            except extract.ExtractionError:
                if not local_path:
                    raise
                source = "frame"
            else:
                tmpdirs.append(tmpdir)
                info = info2
                if record:
                    key = record["video_key"]
                elif fp:
                    key = local_key(fp["fingerprint"])
                else:
                    key = extract.info_key(info)
                dst = store.thumb_path_for(key, fmt)
                extract.normalize_image(thumb_src, dst, width, fmt)
                store.upsert_video(
                    key,
                    url=remote_url,
                    fingerprint=fp["fingerprint"] if fp else None,
                    title=_or_none((info or {}).get("title")),
                    ext=_or_none((info or {}).get("ext")),
                    format_id=_or_none((info or {}).get("format_id")),
                    thumb_path=str(dst),
                    thumb_sha=sha256_file(dst),
                    source="original",
                    duration=_or_none((info or {}).get("duration")),
                    width=_or_none((info or {}).get("width")),
                    height=_or_none((info or {}).get("height")),
                    size=fp["size"] if fp else None,
                )
                if fp:
                    store.add_location(key, local_path)
                return store.get_video(key)

        if local_path:
            key = record["video_key"] if record else local_key(fp["fingerprint"])
            dst = store.thumb_path_for(key, fmt)
            seconds = extract.extract_frame(
                local_path, dst, time_spec, width, fmt, duration=fp["duration"]
            )
            store.upsert_video(
                key,
                url=remote_url,
                fingerprint=fp["fingerprint"],
                thumb_path=str(dst),
                thumb_sha=sha256_file(dst),
                source="frame",
                frame_time=seconds,
                duration=fp["duration"],
                width=fp["width"],
                height=fp["height"],
                vcodec=fp["vcodec"],
                size=fp["size"],
            )
            store.add_location(key, local_path)
            return store.get_video(key)

        info, vid_path, tmpdir = extract.download_video(
            remote_url, max_height=max_height
        )
        tmpdirs.append(tmpdir)
        key = record["video_key"] if record else extract.info_key(info)
        dst = store.thumb_path_for(key, fmt)
        duration = _or_none((info or {}).get("duration"))
        seconds = extract.extract_frame(
            vid_path, dst, time_spec, width, fmt, duration=duration
        )
        store.upsert_video(
            key,
            url=remote_url,
            title=_or_none((info or {}).get("title")),
            ext=_or_none((info or {}).get("ext")),
            thumb_path=str(dst),
            thumb_sha=sha256_file(dst),
            source="frame",
            frame_time=seconds,
            duration=duration,
            width=_or_none((info or {}).get("width")),
            height=_or_none((info or {}).get("height")),
        )
        return store.get_video(key)
    finally:
        for d in tmpdirs:
            shutil.rmtree(d, ignore_errors=True)
        store.close()


def resolve_record(input_value, cache_dir=None):
    """Return the record for a URL, thumbnail, local video, or key."""
    store = Store(cache_dir)
    try:
        ctx = _resolve_context(store, input_value, None)
        if not ctx["record"]:
            raise LookupError(f"no record found for: {input_value}")
        rec = store.get_video(ctx["record"]["video_key"])
        _attach_paths(store, rec)
        return rec
    finally:
        store.close()


def list_videos(query=None, has_path=False, has_url=False, source=None,
                missing=False, limit=None, cache_dir=None, in_dir=None):
    """List registered video records, including URL-only ones."""
    store = Store(cache_dir)
    try:
        out = []
        needle = query.lower() if query else None
        root = os.path.abspath(in_dir) if in_dir else None
        for rec in store.all_videos():
            _attach_paths(store, rec)
            existing = rec["existing_paths"]
            if root and not any(_is_within(p, root) for p in rec["paths"]):
                continue
            if has_path and not existing:
                continue
            if has_url and not rec.get("url"):
                continue
            if source and rec.get("source") != source:
                continue
            if missing and existing:
                continue
            if needle:
                hay = " ".join(
                    str(rec.get(k) or "") for k in ("title", "url", "video_key")
                ).lower()
                if needle not in hay:
                    continue
            out.append(rec)
        if limit:
            out = out[:limit]
        return out
    finally:
        store.close()


def import_all(width=480, fmt="jpeg", max_height=None, cache_dir=None):
    """Re-import every existing record using its stored source."""
    store = Store(cache_dir)
    try:
        records = [dict(r) for r in store.all_videos()]
    finally:
        store.close()

    results = []
    for rec in records:
        key = rec["video_key"]
        source = rec.get("source") or ("original" if rec.get("url") else "frame")
        try:
            new = import_video(
                key,
                source=source,
                width=width,
                fmt=fmt,
                max_height=max_height,
                force=True,
                cache_dir=cache_dir,
            )
            results.append(
                {"ok": True, "video_key": key, "thumb_path": new.get("thumb_path")}
            )
        except Exception as exc:  # noqa: BLE001 - one record must not stop the rest
            results.append({"ok": False, "video_key": key, "error": str(exc)})
    return results


def remove_records(inputs=None, all_records=False, metadata=True, content=False,
                   dry_run=False, cache_dir=None):
    """Remove records and/or their video files.

    ``metadata`` deletes the database row and its cached thumbnail and never
    touches video files. ``content`` deletes the registered local video files.
    """
    store = Store(cache_dir)
    try:
        if all_records:
            values = [r["video_key"] for r in store.all_videos()]
        else:
            values = list(inputs or [])
        if not values and not all_records:
            raise UsageError("no inputs provided (pass inputs, --stdin, or --all)")

        results = []
        for value in values:
            try:
                ctx = _resolve_context(store, value, None)
                rec = ctx["record"]
                if not rec:
                    raise LookupError(f"no record found for: {value}")
                results.append(
                    _remove_one(store, value, rec, metadata, content, dry_run)
                )
            except (UsageError, LookupError, FileNotFoundError, OSError) as exc:
                results.append({"ok": False, "input": value, "error": str(exc)})
        return results
    finally:
        store.close()


def _remove_one(store, value, rec, metadata, content, dry_run):
    key = rec["video_key"]
    removed = {"metadata": False, "thumb": None, "content": []}

    if content:
        for path in store.paths_for(key):
            if os.path.isfile(path):
                if not dry_run:
                    os.remove(path)
                removed["content"].append(path)
            if not dry_run:
                store.remove_location(path)

    if metadata:
        thumb = rec.get("thumb_path")
        thumbs_dir = os.path.abspath(str(store.thumbs_dir))
        if thumb and _is_within(thumb, thumbs_dir) and os.path.isfile(thumb):
            if not dry_run:
                try:
                    os.remove(thumb)
                except OSError:
                    pass
            removed["thumb"] = thumb
        if not dry_run:
            store.delete_video(key)
        removed["metadata"] = True

    return {
        "ok": True,
        "input": value,
        "video_key": key,
        "removed": removed,
        "dry_run": dry_run,
    }


def find_video(input_value, cache_dir=None):
    """Backward-compatible alias for resolve_record."""
    return resolve_record(input_value, cache_dir=cache_dir)


def rescan(directory, generate=False, full_hash=False, width=480, fmt="jpeg",
           cache_dir=None):
    directory = os.path.abspath(directory)
    if not os.path.isdir(directory):
        raise UsageError(f"not a directory: {directory}")

    store = Store(cache_dir)
    try:
        files = list(_iter_video_files(directory))
        scanned = known = generated = untracked = 0
        moved = []
        duplicates = []
        missing = []
        seen = {}
        seen_abs = set()

        for path in files:
            scanned += 1
            ap = os.path.abspath(path)
            seen_abs.add(ap)
            fp = video_fingerprint(path, full=full_hash)
            prev = _local_record(store, fp)
            key = prev["video_key"] if prev else local_key(fp["fingerprint"])
            prev_path = store.primary_path(key) if prev else None

            if prev:
                known += 1
                if (prev_path and os.path.abspath(prev_path) != ap
                        and not os.path.exists(prev_path)):
                    moved.append({"video_key": key, "from": prev_path, "to": ap})
                    store.remove_location(prev_path)
                store.add_location(key, ap)
                store.upsert_video(
                    key,
                    fingerprint=fp["fingerprint"],
                    duration=fp["duration"],
                    width=fp["width"],
                    height=fp["height"],
                    vcodec=fp["vcodec"],
                    size=fp["size"],
                )
            elif generate:
                dst = store.thumb_path_for(key, fmt)
                seconds = extract.extract_frame(
                    path, dst, None, width, fmt, duration=fp["duration"]
                )
                store.upsert_video(
                    key,
                    fingerprint=fp["fingerprint"],
                    thumb_path=str(dst),
                    thumb_sha=sha256_file(dst),
                    source="frame",
                    frame_time=seconds,
                    duration=fp["duration"],
                    width=fp["width"],
                    height=fp["height"],
                    vcodec=fp["vcodec"],
                    size=fp["size"],
                )
                store.add_location(key, ap)
                generated += 1
            else:
                untracked += 1

            seen.setdefault(key, []).append(ap)

        for key, paths in seen.items():
            if len(paths) > 1:
                duplicates.append({"video_key": key, "paths": paths})

        for loc in store.all_locations():
            lp = os.path.abspath(loc["path"])
            if _is_within(lp, directory) and lp not in seen_abs:
                missing.append(lp)

        return {
            "directory": directory,
            "scanned": scanned,
            "known": known,
            "generated": generated,
            "untracked": untracked,
            "moved": moved,
            "duplicates": duplicates,
            "missing": missing,
        }
    finally:
        store.close()


def _resolve_context(store, input_value, url):
    ctx = {"local_path": None, "remote_url": url, "record": None, "fp": None}

    if is_url(input_value):
        ctx["remote_url"] = url or input_value
        ctx["record"] = store.get_by_url(ctx["remote_url"])
        path = ctx["record"].get("path") if ctx["record"] else None
        if path and os.path.isfile(path):
            ctx["local_path"] = path
            ctx["fp"] = video_fingerprint(path)
        return ctx

    if os.path.isfile(input_value):
        ext = os.path.splitext(input_value)[1].lower()
        if ext in IMAGE_EXTS:
            ctx["record"] = store.get_by_thumb_sha(sha256_file(input_value))
            if not ctx["record"]:
                raise UsageError("the thumbnail is not registered in the vidcli cache")
        else:
            ctx["local_path"] = input_value
            ctx["fp"] = video_fingerprint(input_value)
            ctx["record"] = _local_record(store, ctx["fp"])
    else:
        ctx["record"] = store.get_video(input_value)
        if not ctx["record"]:
            raise UsageError(
                f"unrecognized input (not a URL, video, or thumbnail): {input_value}"
            )

    if ctx["record"]:
        ctx["remote_url"] = ctx["remote_url"] or ctx["record"].get("url")
        path = ctx["record"].get("path")
        if ctx["local_path"] is None and path and os.path.isfile(path):
            ctx["local_path"] = path
            ctx["fp"] = video_fingerprint(path)
    return ctx


def _index_content(store, path, url, info, fp, existing):
    prev = store.get_by_fingerprint(fp["fingerprint"])
    if prev is None and existing:
        prev = store.get_video(existing["video_key"])
    key = prev["video_key"] if prev else local_key(fp["fingerprint"])
    store.upsert_video(
        key,
        url=url,
        fingerprint=fp["fingerprint"],
        title=_or_none((info or {}).get("title")),
        ext=_or_none((info or {}).get("ext")),
        format_id=_or_none((info or {}).get("format_id")),
        duration=fp["duration"],
        width=fp["width"],
        height=fp["height"],
        vcodec=fp["vcodec"],
        size=fp["size"],
    )
    store.add_location(key, path)
    return store.get_video(key)


def _attach_paths(store, rec):
    paths = store.paths_for(rec["video_key"])
    rec["paths"] = paths
    rec["existing_paths"] = [p for p in paths if os.path.isfile(p)]
    return rec


def _local_record(store, fp):
    rec = store.get_by_fingerprint(fp["fingerprint"])
    if rec:
        return rec
    return store.get_video(local_key(fp["fingerprint"]))


def _iter_video_files(directory):
    for root, _dirs, names in os.walk(directory):
        for name in names:
            if os.path.splitext(name)[1].lower() in extract.VIDEO_EXTS:
                yield os.path.join(root, name)


def _is_within(path, directory):
    try:
        return os.path.commonpath([os.path.abspath(path), directory]) == directory
    except ValueError:
        return False


def _thumb_ok(rec):
    return bool(rec.get("thumb_path")) and os.path.isfile(rec["thumb_path"])


def _or_none(value):
    return value if value else None
