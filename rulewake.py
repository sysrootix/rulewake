#!/usr/bin/env python3
"""RuleWake: session-specific reminders to reread project rules."""

import argparse
import hashlib
import json
import os
import re
import secrets
import stat
import sys
from contextlib import ExitStack, contextmanager


VERSION = "0.1.0"

DEFAULT_PATHS = ("AGENTS.md", "CLAUDE.md")
STATE_DIR = ".rulewake"

MAX_FILES = 64
MAX_FILE_BYTES = 1024 * 1024
MAX_STATE_BYTES = 128 * 1024

LABEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
COMPONENT_RE = re.compile(r"[A-Za-z0-9_. -]{1,100}")
HASH_RE = re.compile(r"[0-9a-f]{64}")


class RuleWakeError(Exception):
    pass


def validate_label(label):
    if not isinstance(label, str) or not LABEL_RE.fullmatch(label):
        raise RuleWakeError(
            "session must be 1-64 characters: letters, digits, "
            "dots, underscores or hyphens; start with a letter or digit"
        )
    return label


def validate_path(path):
    if not isinstance(path, str) or not 1 <= len(path) <= 240:
        raise RuleWakeError("invalid rule path length")

    parts = path.split("/")

    if any(
        part in ("", ".", "..")
        or not COMPONENT_RE.fullmatch(part)
        for part in parts
    ):
        raise RuleWakeError(
            "rule paths must be safe, project-relative paths"
        )

    if parts[0].casefold() == STATE_DIR.casefold():
        raise RuleWakeError("the RuleWake state directory cannot be tracked")

    if not parts[-1].lower().endswith(".md"):
        raise RuleWakeError("only Markdown (.md) files can be tracked")

    return path


def validate_paths(paths):
    if not isinstance(paths, (list, tuple)):
        raise RuleWakeError("invalid tracked paths")

    if not 1 <= len(paths) <= MAX_FILES:
        raise RuleWakeError(
            f"select between 1 and {MAX_FILES} rule files"
        )

    return sorted(set(validate_path(path) for path in paths))


def require_supported_platform():
    required = ("O_NOFOLLOW", "O_DIRECTORY", "O_NONBLOCK")

    if os.name != "posix" or not all(
        hasattr(os, flag) for flag in required
    ):
        raise RuleWakeError(
            "this version requires a POSIX system with O_NOFOLLOW "
            "and directory-relative file operations"
        )


def directory_flags():
    return os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


@contextmanager
def open_project(project):
    require_supported_platform()
    fd = os.open(os.path.abspath(project), directory_flags())
    try:
        yield fd
    finally:
        os.close(fd)


def root_identity(root_fd):
    info = os.fstat(root_fd)
    return [info.st_dev, info.st_ino]


def read_regular_at(directory_fd, name, limit):
    """Read a bounded regular file without following symlinks."""

    try:
        before = os.stat(
            name,
            dir_fd=directory_fd,
            follow_symlinks=False,
        )
    except FileNotFoundError:
        return None

    if not stat.S_ISREG(before.st_mode):
        raise RuleWakeError(
            "refusing a symlink or non-regular file"
        )

    if before.st_nlink != 1:
        raise RuleWakeError(
            "refusing a file with multiple hard links"
        )

    if before.st_size > limit:
        raise RuleWakeError(f"file exceeds {limit} bytes")

    try:
        fd = os.open(
            name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=directory_fd,
        )
    except FileNotFoundError:
        return None

    try:
        after = os.fstat(fd)

        if (
            not stat.S_ISREG(after.st_mode)
            or after.st_nlink != 1
            or (before.st_dev, before.st_ino)
            != (after.st_dev, after.st_ino)
        ):
            raise RuleWakeError(
                "file changed identity while being opened"
            )

        if after.st_size > limit:
            raise RuleWakeError(f"file exceeds {limit} bytes")

        chunks = []
        remaining = limit + 1

        while remaining:
            chunk = os.read(fd, min(remaining, 65536))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)

        data = b"".join(chunks)

        if len(data) > limit:
            raise RuleWakeError(f"file exceeds {limit} bytes")

        return data

    finally:
        os.close(fd)


def read_rule(root_fd, path):
    """Walk explicitly selected relative components, without symlinks."""

    parts = validate_path(path).split("/")

    try:
        with ExitStack() as stack:
            current_fd = root_fd

            for component in parts[:-1]:
                try:
                    current_fd = os.open(
                        component,
                        directory_flags(),
                        dir_fd=current_fd,
                    )
                except FileNotFoundError:
                    return None

                stack.callback(os.close, current_fd)

            return read_regular_at(
                current_fd,
                parts[-1],
                MAX_FILE_BYTES,
            )

    except RuleWakeError as exc:
        raise RuleWakeError(f"{path}: {exc}") from None
    except OSError as exc:
        raise RuleWakeError(f"{path}: {exc.strerror}") from None


def snapshot(root_fd, paths):
    fingerprints = {}

    for path in paths:
        data = read_rule(root_fd, path)

        if data is not None:
            fingerprints[path] = hashlib.sha256(data).hexdigest()

    return fingerprints


def baseline_filename(label):
    # Hashing the label also avoids case-insensitive filename collisions.
    digest = hashlib.sha256(label.encode("ascii")).hexdigest()
    return digest + ".json"


@contextmanager
def open_state_dir(root_fd, create=False):
    if create:
        try:
            os.mkdir(STATE_DIR, mode=0o700, dir_fd=root_fd)
        except FileExistsError:
            pass

    try:
        fd = os.open(
            STATE_DIR,
            directory_flags(),
            dir_fd=root_fd,
        )
    except FileNotFoundError:
        raise RuleWakeError(
            "no baseline; run ack for this session first"
        ) from None

    try:
        yield fd
    finally:
        os.close(fd)


def write_baseline(root_fd, label, baseline):
    payload = (
        json.dumps(baseline, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode("utf-8")

    if len(payload) > MAX_STATE_BYTES:
        raise RuleWakeError("baseline exceeds state size limit")

    name = baseline_filename(label)
    temporary = ".tmp-" + secrets.token_hex(16)

    with open_state_dir(root_fd, create=True) as state_fd:
        fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=state_fd,
        )

        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())

            # Readers see either the previous complete baseline
            # or the new complete baseline.
            os.replace(
                temporary,
                name,
                src_dir_fd=state_fd,
                dst_dir_fd=state_fd,
            )

        finally:
            try:
                os.unlink(temporary, dir_fd=state_fd)
            except FileNotFoundError:
                pass


def load_baseline(root_fd, label):
    with open_state_dir(root_fd) as state_fd:
        raw = read_regular_at(
            state_fd,
            baseline_filename(label),
            MAX_STATE_BYTES,
        )

    if raw is None:
        raise RuleWakeError(
            "no baseline for this session; run ack first"
        )

    try:
        baseline = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise RuleWakeError("invalid baseline JSON") from None

    if not isinstance(baseline, dict) or set(baseline) != {
        "version",
        "session",
        "root",
        "paths",
        "fingerprints",
    }:
        raise RuleWakeError("invalid baseline structure")

    if baseline["version"] != 1:
        raise RuleWakeError("unsupported baseline version")

    if baseline["session"] != label:
        raise RuleWakeError("baseline session mismatch")

    if baseline["root"] != root_identity(root_fd):
        raise RuleWakeError(
            "baseline belongs to a different project directory; run ack"
        )

    paths = validate_paths(baseline["paths"])

    if paths != baseline["paths"]:
        raise RuleWakeError("invalid baseline path list")

    fingerprints = baseline["fingerprints"]

    if not isinstance(fingerprints, dict):
        raise RuleWakeError("invalid baseline fingerprints")

    if any(
        path not in paths
        or not isinstance(digest, str)
        or not HASH_RE.fullmatch(digest)
        for path, digest in fingerprints.items()
    ):
        raise RuleWakeError("invalid baseline fingerprints")

    return baseline


def acknowledge(root_fd, label, paths):
    paths = validate_paths(paths)

    # Complete the scan before writing acknowledgment state.
    fingerprints = snapshot(root_fd, paths)

    baseline = {
        "version": 1,
        "session": label,
        "root": root_identity(root_fd),
        "paths": paths,
        "fingerprints": fingerprints,
    }

    write_baseline(root_fd, label, baseline)

    return {
        "session": label,
        "status": "acknowledged",
        "tracked": len(paths),
    }


def check(root_fd, label):
    baseline = load_baseline(root_fd, label)
    previous = baseline["fingerprints"]
    current = snapshot(root_fd, baseline["paths"])

    old_paths = set(previous)
    new_paths = set(current)

    # Intentionally no writes: check never acknowledges anything.
    return {
        "session": label,
        "added": sorted(new_paths - old_paths),
        "changed": sorted(
            path
            for path in old_paths & new_paths
            if previous[path] != current[path]
        ),
        "deleted": sorted(old_paths - new_paths),
    }


def print_ack(result, as_json):
    if as_json:
        print(json.dumps(result, sort_keys=True))
    else:
        print(
            f"ACK {result['session']}: "
            f"tracking {result['tracked']} rule paths"
        )


def print_check(result, as_json):
    kinds = ("added", "changed", "deleted")
    has_changes = any(result[kind] for kind in kinds)

    if as_json:
        print(json.dumps(result, sort_keys=True))
    elif not has_changes:
        print(f"OK {result['session']}: no rule changes")
    else:
        print(f"CHANGES {result['session']}: reread project rules")

        for kind in kinds:
            for path in result[kind]:
                print(f"{kind.upper()} {path}")

    return 1 if has_changes else 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="rulewake",
        description="Find rule files changed since an explicit acknowledgment.",
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {VERSION}",
    )

    commands = parser.add_subparsers(dest="command", required=True)

    for name, description in (
        ("ack", "Save an acknowledgment baseline."),
        ("check", "Report changes without modifying the baseline."),
    ):
        command = commands.add_parser(name, help=description)
        command.add_argument("--project", required=True)
        command.add_argument("--session", required=True)
        command.add_argument("--json", action="store_true")

        if name == "ack":
            command.add_argument(
                "--file",
                action="append",
                metavar="RELATIVE.md",
                help=(
                    "Track this path. Repeat to select multiple paths. "
                    "When omitted, track AGENTS.md and CLAUDE.md."
                ),
            )

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)

    try:
        label = validate_label(args.session)

        with open_project(args.project) as root_fd:
            if args.command == "ack":
                result = acknowledge(
                    root_fd,
                    label,
                    args.file if args.file is not None else DEFAULT_PATHS,
                )
                print_ack(result, args.json)
                return 0

            return print_check(check(root_fd, label), args.json)

    except (RuleWakeError, OSError) as exc:
        message = exc.strerror if isinstance(exc, OSError) else str(exc)

        if args.json:
            print(json.dumps({"error": message}), file=sys.stderr)
        else:
            print(f"ERROR: {message}", file=sys.stderr)

        return 2


if __name__ == "__main__":
    sys.exit(main())
