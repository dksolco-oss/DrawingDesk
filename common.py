"""Shared local paths, hashes and serializations."""

import hashlib
import json
from pathlib import Path


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def signature(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def write_lines(path, rows):
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(canonical(row) + "\n")


def safe_local(path):
    path = Path(path).resolve()
    if str(path).startswith(("\\\\", "//")) or any(
        "onedrive" in p.lower() or "sharepoint" in p.lower() for p in path.parts
    ):
        raise ValueError("Use a local project folder outside OneDrive and SharePoint.")
    return path


def within(root, path):
    path = safe_local(path)
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Output path leaves the local job.")
    return path


def rows_from_file(path):
    return [
        json.loads(line)
        for line in Path(path).read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]


# Compatibility with the original JSONL reader name.
lines = rows_from_file


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
