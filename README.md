# gclean

`gclean` scans a directory recursively and moves common build/cache folders to
`/tmp/gclean` instead of deleting them.

## Usage

```bash
python "/media/Documentos/Sanjizy Projects/gclean/gclean.py"
python "/media/Documentos/Sanjizy Projects/gclean/gclean.py" /path/to/project
python "/media/Documentos/Sanjizy Projects/gclean/gclean.py" --dry-run /path/to/project
python "/media/Documentos/Sanjizy Projects/gclean/gclean.py" --yes /path/to/project
```

Recommended `.zshrc` alias:

```bash
alias gclean='python "/media/Documentos/Sanjizy Projects/gclean/gclean.py"'
```

Then use:

```bash
gclean
gclean /path/to/project
gclean --dry-run /path/to/project
gclean --yes /path/to/project
```

By default, `gclean` prints every directory it will move and asks for
confirmation before changing anything. `--dry-run` only previews the operation.
`--yes` skips the confirmation prompt.

The preview and final summary show the estimated space freed. Because files are
moved to `/tmp/gclean`, the original project path is cleaned immediately, but
the data still exists in `/tmp` until the system or user removes it.

Terminal output uses colors when supported. Set `NO_COLOR=1` to force plain
text output, or `FORCE_COLOR=1` to force colored output.

## Configuration

Edit `config.json` to change:

- `tmp_root`: where matched folders are moved.
- `log_dir`: where daily logs are written.
- `log_retention_days`: maximum age for log files.
- `clean_patterns`: folder names or glob patterns to move.
- `exclude_dirs`: folder names or absolute paths to skip.

## Logs

Logs are written daily to:

```text
/media/Documentos/Sanjizy Projects/gclean/logs/gclean-YYYY-MM-DD.log
```

Logs older than `log_retention_days` are removed when the script starts.
