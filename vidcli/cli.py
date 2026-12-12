"""Command-line interface."""

import argparse
import json
import sys

from . import __version__, extract
from .core import (
    UsageError,
    import_all,
    import_video,
    list_videos,
    remove_records,
    resolve_record,
    rescan,
)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="vidcli",
        description="Import videos, cache thumbnails, and resolve video records.",
    )
    parser.add_argument("--version", action="version", version=f"vidcli {__version__}")
    sub = parser.add_subparsers(
        dest="command",
        required=True,
        metavar="{import,list,resolve,remove,rescan,pipe}",
    )

    def common(sp):
        sp.add_argument("--cache-dir", default=None,
                        help="thumbnail cache directory (default: XDG cache)")
        sp.add_argument("--json", action="store_true", help="JSON Lines output")

    # --- import -----------------------------------------------------
    p_import = sub.add_parser(
        "import", help="import a video: record + thumbnail (optional content)"
    )
    p_import.add_argument("inputs", nargs="*", help="URL, local video, thumbnail, or key")
    p_import.add_argument("--url", default=None, help="extra URL when the input is local")
    p_import.add_argument("--source", choices=["original", "frame"], default=None,
                          help="original: URL cover image; frame: video frame")
    p_import.add_argument("--time", default=None,
                          help="frame second: seconds, HH:MM:SS or percentage (e.g. 30%%)")
    p_import.add_argument("--width", type=int, default=480, help="thumbnail width")
    p_import.add_argument("--format", dest="fmt", choices=["jpeg", "webp"], default="jpeg")
    p_import.add_argument("--max-height", type=int, default=None, metavar="P",
                          help="cap downloaded video height in pixels (e.g. 480)")
    p_import.add_argument("--download", default=None, metavar="DIR",
                          help="also save the content into DIR")
    p_import.add_argument("--force", action="store_true",
                          help="re-import even if cached (thumbnail and, with --download, content)")
    p_import.add_argument("--all", action="store_true",
                          help="re-import every existing record (requires --force)")
    p_import.add_argument("--stdin", action="store_true", help="read inputs from stdin")
    common(p_import)

    # --- list -------------------------------------------------------
    p_list = sub.add_parser("list", help="list registered video records")
    p_list.add_argument("--query", default=None, help="match title/url/key")
    p_list.add_argument("--has-path", action="store_true", help="only records with a local file")
    p_list.add_argument("--has-url", action="store_true", help="only records with a URL")
    p_list.add_argument("--source", choices=["original", "frame"], default=None)
    p_list.add_argument("--missing", action="store_true",
                        help="only records whose local file is missing")
    p_list.add_argument("--in", dest="in_dir", default=None, metavar="DIR",
                        help="only records with a local path inside DIR")
    p_list.add_argument("--limit", type=int, default=None)
    common(p_list)

    # --- resolve ----------------------------------------------------
    p_resolve = sub.add_parser("resolve", help="map url/thumb/path/key between each other")
    p_resolve.add_argument("inputs", nargs="*", help="URL, thumbnail, local video, or key")
    p_resolve.add_argument("--to", choices=["path", "url", "thumb", "key", "record"],
                           default="path", help="value to return (default: path)")
    p_resolve.add_argument("--all", dest="all_paths", action="store_true",
                           help="return all local paths")
    p_resolve.add_argument("--strict", action="store_true",
                           help="error instead of falling back to the URL")
    p_resolve.add_argument("--stdin", action="store_true", help="read inputs from stdin")
    common(p_resolve)

    # --- rescan -----------------------------------------------------
    p_rescan = sub.add_parser("rescan", help="rescan a folder and update moved paths")
    p_rescan.add_argument("directory")
    p_rescan.add_argument("--generate", action="store_true", help="generate missing thumbnails")
    p_rescan.add_argument("--full-hash", action="store_true", help="fingerprint with full hash")
    p_rescan.add_argument("--width", type=int, default=480)
    p_rescan.add_argument("--format", dest="fmt", choices=["jpeg", "webp"], default="jpeg")
    common(p_rescan)

    # --- remove -----------------------------------------------------
    p_remove = sub.add_parser("remove", help="remove records, thumbnails, or video files")
    p_remove.add_argument("inputs", nargs="*", help="URL, thumbnail, local video, or key")
    p_remove.add_argument("--metadata", action="store_true",
                          help="remove the record and its thumbnail (default)")
    p_remove.add_argument("--content", action="store_true",
                          help="remove the registered video files")
    p_remove.add_argument("--all", action="store_true",
                          help="remove every record (requires --yes)")
    p_remove.add_argument("--yes", action="store_true", help="confirm --all")
    p_remove.add_argument("--dry-run", action="store_true",
                          help="show what would be removed without changing anything")
    p_remove.add_argument("--stdin", action="store_true", help="read inputs from stdin")
    common(p_remove)

    # --- pipe -------------------------------------------------------
    p_pipe = sub.add_parser("pipe", help="JSON Lines protocol over stdin/stdout")
    common(p_pipe)

    # --- hidden backward-compatible aliases -------------------------
    p_thumb = sub.add_parser("thumb", help=argparse.SUPPRESS)
    p_thumb.add_argument("input")
    p_thumb.add_argument("--url", default=None)
    p_thumb.add_argument("--source", choices=["original", "frame"], default=None)
    p_thumb.add_argument("--time", default=None)
    p_thumb.add_argument("--width", type=int, default=480)
    p_thumb.add_argument("--format", dest="fmt", choices=["jpeg", "webp"], default="jpeg")
    p_thumb.add_argument("--refresh", action="store_true")
    common(p_thumb)

    p_dl = sub.add_parser("download", help=argparse.SUPPRESS)
    p_dl.add_argument("input")
    p_dl.add_argument("-o", "--output", required=True)
    p_dl.add_argument("--url", default=None)
    p_dl.add_argument("--source", choices=["original", "frame"], default=None)
    p_dl.add_argument("--time", default=None)
    p_dl.add_argument("--width", type=int, default=480)
    p_dl.add_argument("--format", dest="fmt", choices=["jpeg", "webp"], default="jpeg")
    p_dl.add_argument("--max-height", type=int, default=None)
    p_dl.add_argument("--force", action="store_true")
    common(p_dl)

    p_video = sub.add_parser("video", help=argparse.SUPPRESS)
    p_video.add_argument("thumbnail")
    common(p_video)

    return _hide_aliases(parser)


def _hide_aliases(parser):
    hidden = {"thumb", "download", "video"}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            action._choices_actions = [
                choice for choice in action._choices_actions
                if choice.dest not in hidden
            ]
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _dispatch(args)
    except (UsageError, extract.ExtractionError, LookupError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _dispatch(args):
    if args.command == "import":
        return _cmd_import(args)

    if args.command == "list":
        return _cmd_list(args)

    if args.command == "resolve":
        return _cmd_resolve(args)

    if args.command == "remove":
        return _cmd_remove(args)

    if args.command == "rescan":
        summary = rescan(
            args.directory,
            generate=args.generate,
            full_hash=args.full_hash,
            width=args.width,
            fmt=args.fmt,
            cache_dir=args.cache_dir,
        )
        if args.json:
            _print_jsonl(summary)
        else:
            _print_rescan(summary)
        return 0

    if args.command == "pipe":
        from .pipe import run_pipe
        return run_pipe(cache_dir=args.cache_dir)

    # hidden aliases
    if args.command == "thumb":
        rec = import_video(
            args.input, url=args.url, source=args.source, time_spec=args.time,
            width=args.width, fmt=args.fmt, force=args.refresh,
            cache_dir=args.cache_dir,
        )
        return _emit_value(rec.get("thumb_path"), rec, args.json)

    if args.command == "download":
        rec = import_video(
            args.input, url=args.url, source=args.source, time_spec=args.time,
            width=args.width, fmt=args.fmt, max_height=args.max_height,
            download_dir=args.output, force=args.force, cache_dir=args.cache_dir,
        )
        return _emit_value(rec.get("path") or rec.get("url"), rec, args.json)

    if args.command == "video":
        rec = resolve_record(args.thumbnail, cache_dir=args.cache_dir)
        return _emit_value(rec.get("path") or rec.get("url"), rec, args.json)

    raise UsageError(f"unknown command: {args.command}")


def _cmd_import(args):
    if args.all:
        if not args.force:
            raise UsageError("--all requires --force")
        if args.inputs or args.stdin or args.url or args.download:
            raise UsageError("--all cannot be combined with inputs, --url, or --download")
        results = import_all(
            width=args.width, fmt=args.fmt, max_height=args.max_height,
            cache_dir=args.cache_dir,
        )
        if args.json:
            for item in results:
                _print_jsonl(item)
        else:
            ok = sum(1 for item in results if item["ok"])
            print(f"imported: {ok}/{len(results)}")
            for item in results:
                if not item["ok"]:
                    print(f"  {item['video_key']}: {item['error']}", file=sys.stderr)
        return 0 if all(item["ok"] for item in results) else 1

    inputs = _collect_inputs(args)
    failed = 0
    for value in inputs:
        try:
            rec = import_video(
                value,
                url=args.url,
                source=args.source,
                time_spec=args.time,
                width=args.width,
                fmt=args.fmt,
                max_height=args.max_height,
                download_dir=args.download,
                force=args.force,
                cache_dir=args.cache_dir,
            )
            if args.json:
                _print_jsonl(rec)
            else:
                if args.download:
                    out = rec.get("path") or rec.get("url")
                else:
                    out = rec.get("thumb_path") or rec.get("url")
                print(out or "")
        except (UsageError, extract.ExtractionError, LookupError,
                FileNotFoundError, OSError) as exc:
            failed += 1
            _report_error(value, exc, args.json)
    return 1 if failed else 0


def _cmd_remove(args):
    if args.all and not args.yes:
        raise UsageError("--all requires --yes")
    if args.all and (args.inputs or args.stdin):
        raise UsageError("--all cannot be combined with inputs")
    inputs = [] if args.all else _collect_inputs(args)
    metadata = args.metadata or not args.content
    results = remove_records(
        inputs,
        all_records=args.all,
        metadata=metadata,
        content=args.content,
        dry_run=args.dry_run,
        cache_dir=args.cache_dir,
    )
    if args.all and not args.json:
        ok = sum(1 for item in results if item["ok"])
        print(f"removed: {ok}/{len(results)}")
        for item in results:
            if not item["ok"]:
                print(f"  {item['input']}: {item['error']}", file=sys.stderr)
        return 0 if all(item["ok"] for item in results) else 1

    failed = 0
    for item in results:
        if item.get("ok"):
            if args.json:
                _print_jsonl(item)
            else:
                _print_removed(item)
        else:
            failed += 1
            if args.json:
                _print_jsonl(item)
            else:
                print(f"error: {item.get('input')}: {item.get('error')}",
                      file=sys.stderr)
    return 1 if failed else 0


def _cmd_list(args):
    records = list_videos(
        query=args.query,
        has_path=args.has_path,
        has_url=args.has_url,
        source=args.source,
        missing=args.missing,
        limit=args.limit,
        cache_dir=args.cache_dir,
        in_dir=args.in_dir,
    )
    if args.json:
        for rec in records:
            _print_jsonl(rec)
    else:
        _print_list(records)
    return 0


def _cmd_resolve(args):
    inputs = _collect_inputs(args)
    failed = 0
    for value in inputs:
        try:
            rec = resolve_record(value, cache_dir=args.cache_dir)
            result = _to_value(rec, args.to, args.all_paths, args.strict)
            if args.json:
                _print_jsonl({"ok": True, "input": value, "to": args.to, "value": result})
            elif isinstance(result, list):
                for item in result:
                    print(item)
            else:
                print(result)
        except (UsageError, LookupError, FileNotFoundError) as exc:
            failed += 1
            _report_error(value, exc, args.json, op="resolve")
    return 1 if failed else 0


def _collect_inputs(args):
    inputs = list(getattr(args, "inputs", []) or [])
    if getattr(args, "stdin", False):
        for line in sys.stdin:
            line = line.strip()
            if line:
                inputs.append(line)
    if not inputs:
        raise UsageError("no inputs provided (pass inputs or --stdin)")
    return inputs


def _to_value(rec, to, all_paths, strict):
    if to == "record":
        return rec
    if to == "key":
        return rec["video_key"]
    if to == "url":
        if not rec.get("url"):
            raise LookupError("record has no URL")
        return rec["url"]
    if to == "thumb":
        if not rec.get("thumb_path"):
            raise LookupError("record has no thumbnail")
        return rec["thumb_path"]

    paths = rec.get("existing_paths") or []
    if all_paths:
        if not paths:
            raise LookupError("record has no local path")
        return paths
    if paths:
        return paths[0]
    if not strict and rec.get("url"):
        return rec["url"]
    raise LookupError("record has no local path (use --strict to error, or --to url)")


def _emit_value(value, rec, as_json):
    if as_json:
        _print_jsonl(rec)
        return 0
    if not value:
        print("error: no value available for this record", file=sys.stderr)
        return 1
    print(value)
    return 0


def _print_jsonl(obj):
    print(json.dumps(obj, ensure_ascii=False))


def _report_error(value, exc, as_json, op="import"):
    if as_json:
        _print_jsonl({"ok": False, "input": value, "op": op, "error": str(exc)})
    else:
        print(f"error: {value}: {exc}", file=sys.stderr)


def _print_removed(item):
    removed = item.get("removed") or {}
    parts = []
    if removed.get("metadata"):
        parts.append("record")
    if removed.get("thumb"):
        parts.append("thumb")
    n = len(removed.get("content") or [])
    if n:
        parts.append(f"content({n})")
    prefix = "would remove" if item.get("dry_run") else "removed"
    print(f"{prefix} {item.get('video_key')}: {', '.join(parts) or 'nothing'}")


def _print_list(records):
    print("KEY\tTITLE\tSOURCE\tDURATION\tWHERE\tTHUMB")
    for rec in records:
        where = rec.get("path") or rec.get("url") or ""
        print(
            "\t".join(
                str(x if x is not None else "")
                for x in (
                    rec.get("video_key"),
                    rec.get("title"),
                    rec.get("source"),
                    rec.get("duration"),
                    where,
                    rec.get("thumb_path"),
                )
            )
        )


def _print_rescan(summary):
    print(f"folder:     {summary['directory']}")
    print(f"scanned:    {summary['scanned']}")
    print(f"known:      {summary['known']}")
    print(f"generated:  {summary['generated']}")
    print(f"untracked:  {summary['untracked']}")
    if summary["moved"]:
        print(f"moved:      {len(summary['moved'])}")
        for item in summary["moved"]:
            print(f"  {item['from']} -> {item['to']}")
    if summary["duplicates"]:
        print(f"duplicates: {len(summary['duplicates'])}")
        for item in summary["duplicates"]:
            print(f"  {item['video_key']}")
            for path in item["paths"]:
                print(f"    {path}")
    if summary["missing"]:
        print(f"missing:    {len(summary['missing'])}")
        for path in summary["missing"]:
            print(f"  {path}")
