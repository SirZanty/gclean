#!/usr/bin/env python3
import argparse
import fnmatch
import json
import logging
import os
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = SCRIPT_DIR / "config.json"


class Style:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"


USE_COLOR = os.environ.get("FORCE_COLOR") == "1" or ("NO_COLOR" not in os.environ and sys.stdout.isatty())


def color(text, *styles):
    if not USE_COLOR:
        return str(text)
    return "".join(styles) + str(text) + Style.RESET


def print_header(title, subtitle=None):
    print()
    print(color("gclean", Style.BOLD, Style.CYAN), color(title, Style.BOLD))
    if subtitle:
        print(color(subtitle, Style.DIM))
    print(color("-" * 72, Style.DIM))


def print_status(label, value, style=Style.CYAN):
    print(f"{color((label + ':').ljust(18), Style.BOLD)} {color(value, style)}")


def parse_args():
    parser = argparse.ArgumentParser(
        prog="gclean",
        description="Move build and cache directories to /tmp instead of deleting them.",
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Directory to scan recursively. Defaults to the current directory.",
    )
    parser.add_argument(
        "--config",
        default=str(DEFAULT_CONFIG),
        help=f"Path to config file. Defaults to {DEFAULT_CONFIG}.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List matching directories without moving them.",
    )
    parser.add_argument(
        "-y",
        "--yes",
        action="store_true",
        help="Skip confirmation and move matched directories.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print detailed progress to stdout.",
    )
    parser.add_argument(
        "--log-dir",
        action="store_true",
        help="Print the configured log directory and exit.",
    )
    return parser.parse_args()


def load_config(config_path):
    path = Path(config_path).expanduser().resolve()
    with path.open("r", encoding="utf-8") as config_file:
        config = json.load(config_file)

    required = ["tmp_root", "log_dir", "log_retention_days", "clean_patterns"]
    missing = [key for key in required if key not in config]
    if missing:
        raise ValueError(f"Missing config keys: {', '.join(missing)}")

    config.setdefault("exclude_dirs", [])
    config["_config_path"] = str(path)
    return config


def setup_logger(log_dir, verbose):
    log_path = Path(log_dir).expanduser().resolve()
    log_path.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    log_file = log_path / f"gclean-{today}.log"

    logger = logging.getLogger("gclean")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    if verbose:
        stream_handler = logging.StreamHandler(sys.stdout)
        stream_handler.setFormatter(formatter)
        logger.addHandler(stream_handler)

    return logger, log_file


def prune_old_logs(log_dir, retention_days, logger):
    cutoff = datetime.now() - timedelta(days=int(retention_days))
    removed = 0

    for log_file in Path(log_dir).expanduser().resolve().glob("gclean-*.log"):
        try:
            modified_at = datetime.fromtimestamp(log_file.stat().st_mtime)
            if modified_at < cutoff:
                log_file.unlink()
                removed += 1
        except OSError as exc:
            logger.warning("Could not remove old log %s: %s", log_file, exc)

    if removed:
        logger.info("Removed %s old log file(s)", removed)


def normalize_excludes(exclude_dirs, base_path):
    normalized = set()
    names = set()

    for entry in exclude_dirs:
        entry_path = Path(entry).expanduser()
        if entry_path.is_absolute():
            normalized.add(entry_path.resolve())
        else:
            names.add(entry)
            normalized.add((base_path / entry_path).resolve())

    return normalized, names


def is_relative_to(path, parent):
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def should_exclude(path, dir_name, absolute_excludes, name_excludes):
    if dir_name in name_excludes:
        return True

    resolved = path.resolve()
    return any(resolved == excluded or is_relative_to(resolved, excluded) for excluded in absolute_excludes)


def matches_clean_pattern(dir_name, patterns):
    return any(fnmatch.fnmatchcase(dir_name, pattern) for pattern in patterns)


def discover_targets(base_path, patterns, exclude_dirs):
    absolute_excludes, name_excludes = normalize_excludes(exclude_dirs, base_path)
    targets = []

    for current_root, dir_names, _ in os.walk(base_path, topdown=True):
        current_root = Path(current_root)
        kept_dirs = []
        for dir_name in dir_names:
            full_path = current_root / dir_name
            if should_exclude(full_path, dir_name, absolute_excludes, name_excludes):
                continue
            if matches_clean_pattern(dir_name, patterns):
                targets.append(full_path)
                continue
            kept_dirs.append(dir_name)
        dir_names[:] = kept_dirs

    return targets


def unique_destination(path):
    if not path.exists():
        return path

    counter = 1
    while True:
        candidate = path.with_name(f"{path.name}-{counter}")
        if not candidate.exists():
            return candidate
        counter += 1


def directory_size(path):
    total = 0

    for current_root, _, file_names in os.walk(path):
        current_root = Path(current_root)
        for file_name in file_names:
            try:
                total += (current_root / file_name).stat().st_size
            except OSError:
                continue

    return total


def format_size(size):
    value = float(size)
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if value < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.2f} {unit}"
        value /= 1024


def build_move_plan(targets, base_path, tmp_root, run_id):
    run_root = Path(tmp_root).expanduser().resolve() / run_id
    planned = []

    for target in targets:
        relative = target.resolve().relative_to(base_path)
        destination = unique_destination(run_root / relative)
        planned.append(
            {
                "source": target,
                "destination": destination,
                "size": directory_size(target),
            }
        )

    return planned, run_root


def total_planned_size(planned):
    return sum(item["size"] for item in planned)


def print_move_plan(planned, dry_run):
    action = "Preview" if dry_run else "Ready to clean"
    total_size = total_planned_size(planned)
    title = f"{action}: {len(planned)} directorie(s), {format_size(total_size)}"
    subtitle = "No files will be moved." if dry_run else "These directories will be moved to /tmp after confirmation."
    print_header(title, subtitle)
    print(f"{color('SIZE'.rjust(10), Style.BOLD)}  {color('SOURCE', Style.BOLD)}")
    for item in planned:
        size = color(f"{format_size(item['size']):>10}", Style.GREEN)
        source = color(item["source"], Style.YELLOW)
        destination = color(item["destination"], Style.DIM)
        print(f"{size}  {source}")
        print(f"{'':>10}  {color('->', Style.DIM)} {destination}")
    print(color("-" * 72, Style.DIM))
    print_status("Total space", format_size(total_size), Style.GREEN)


def confirm_move(planned):
    if not planned:
        return False

    try:
        prompt = color("\nMove these directories to /tmp? [y/N]: ", Style.BOLD, Style.YELLOW)
        answer = input(prompt).strip().lower()
    except EOFError:
        return False

    return answer in {"y", "yes", "s", "si", "sí"}


def move_targets(planned, run_root, dry_run, logger):
    moved = 0
    errors = 0

    if not dry_run:
        run_root.mkdir(parents=True, exist_ok=True)

    for item in planned:
        target = item["source"]
        destination = item["destination"]
        size = item["size"]
        try:
            if dry_run:
                logger.info("DRY-RUN would move %s -> %s size=%s", target, destination, format_size(size))
                continue

            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(target), str(destination))
            logger.info("Moved %s -> %s size=%s", target, destination, format_size(size))
            moved += 1
        except OSError as exc:
            errors += 1
            logger.error("Could not move %s: %s", target, exc)

    return moved, errors, run_root


def main():
    args = parse_args()

    try:
        config = load_config(args.config)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"gclean: could not load config: {exc}", file=sys.stderr)
        return 2

    if args.log_dir:
        print(Path(config["log_dir"]).expanduser().resolve())
        return 0

    logger, log_file = setup_logger(config["log_dir"], args.verbose)
    prune_old_logs(config["log_dir"], config["log_retention_days"], logger)

    base_path = Path(args.path).expanduser().resolve()
    if not base_path.exists() or not base_path.is_dir():
        logger.error("Scan path does not exist or is not a directory: %s", base_path)
        print(color(f"gclean: invalid directory: {base_path}", Style.RED), file=sys.stderr)
        return 2

    run_id = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"

    logger.info("Starting gclean")
    logger.info("Config: %s", config["_config_path"])
    logger.info("Scan path: %s", base_path)
    logger.info("Dry run: %s", args.dry_run)

    targets = discover_targets(base_path, config["clean_patterns"], config["exclude_dirs"])
    logger.info("Found %s matching directorie(s)", len(targets))
    planned, run_root = build_move_plan(targets, base_path, config["tmp_root"], run_id)
    planned_size = total_planned_size(planned)
    logger.info("Planned size: %s (%s bytes)", format_size(planned_size), planned_size)

    if not planned:
        print_header("Nothing to clean", str(base_path))
        print_status("Freeable space", "0 B", Style.GREEN)
        print_status("Log", log_file, Style.CYAN)
        logger.info("Finished gclean: found=0 moved=0 errors=0 freed=0 B destination=%s", run_root)
        return 0

    print_move_plan(planned, args.dry_run)

    if args.dry_run:
        for item in planned:
            logger.info(
                "DRY-RUN would move %s -> %s size=%s",
                item["source"],
                item["destination"],
                format_size(item["size"]),
            )
        print()
        print_status("Result", "dry-run complete", Style.BLUE)
        print_status("Freeable space", format_size(planned_size), Style.GREEN)
        print_status("Log", log_file, Style.CYAN)
        logger.info(
            "Finished gclean: found=%s moved=0 errors=0 freed=%s destination=%s",
            len(planned),
            format_size(planned_size),
            run_root,
        )
        return 0

    if not args.yes and not confirm_move(planned):
        logger.info("Aborted by user before moving directories")
        print()
        print_status("Result", "aborted", Style.YELLOW)
        print_status("Moved", "0 directories", Style.YELLOW)
        print_status("Freeable space", format_size(planned_size), Style.GREEN)
        print_status("Log", log_file, Style.CYAN)
        return 0

    moved, errors, run_root = move_targets(
        planned=planned,
        run_root=run_root,
        dry_run=args.dry_run,
        logger=logger,
    )

    print()
    print_header("Clean complete", str(base_path))
    print_status("Moved", f"{moved} directorie(s)", Style.GREEN)
    print_status("Freed", format_size(planned_size), Style.GREEN)
    print_status("Destination", run_root, Style.CYAN)
    print_status("Errors", errors, Style.RED if errors else Style.GREEN)
    print_status("Log", log_file, Style.CYAN)

    logger.info(
        "Finished gclean: found=%s moved=%s errors=%s freed=%s destination=%s",
        len(targets),
        moved,
        errors,
        format_size(planned_size),
        run_root,
    )
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
