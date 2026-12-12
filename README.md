# vidcli

Local video library helper: import videos, generate cached thumbnails, and keep
a SQLite index of URLs, local paths, metadata, and thumbnails.

## Requirements

- Python 3 (tested with 3.14)
- `ffmpeg` and `ffprobe` on `PATH`
- `yt-dlp` (Python package) for URL imports

## Usage

Run from the repository root:

```sh
./bin/vidcli --help
# or
python3 -m vidcli --help
```

Import a file or URL and print the thumbnail path:

```sh
./bin/vidcli import video.mp4
./bin/vidcli import "https://example.com/video"
```

Inspect and modify the index:

```sh
./bin/vidcli list
./bin/vidcli list --json
./bin/vidcli resolve --to key /path/to/thumbnail.jpg
./bin/vidcli remove <key> --metadata
./bin/vidcli remove <key> --content
```

Regenerate everything (with `--download`, also re-download content):

```sh
./bin/vidcli import --force --all
```

### Commands

| Command | Description |
| --- | --- |
| `import` | Import a video: record + thumbnail (optional downloaded content) |
| `list` | List indexed records (text or `--json` JSON Lines) |
| `resolve` | Map URL, thumbnail, path, or key between each other |
| `rescan` | Rescan a folder and update moved paths |
| `remove` | Remove records, thumbnails, or registered video files |
| `pipe` | JSON Lines protocol over stdin/stdout |

The SQLite index lives in `$XDG_DATA_HOME/vidcli` (`~/.local/share/vidcli` by
default). Thumbnails live in `$XDG_CACHE_HOME/vidcli` (`~/.cache/vidcli` by
default) and can be overridden with `--cache-dir`.
