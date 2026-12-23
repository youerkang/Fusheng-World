"""Validate the tracked documents and fixtures without third-party packages."""

import argparse
import hashlib
import json
from pathlib import Path
import posixpath
import re
import subprocess
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "SHA256SUMS.txt"
TEXT_SUFFIXES = {".md", ".txt", ".json", ".py"}
TEXT_FILENAMES = {"LICENSE", ".gitattributes", ".gitignore"}


def tracked_files():
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    return sorted(set(output.decode("utf-8").split("\0")) - {""})


def read_files(paths):
    files = {}
    for path in paths:
        data = (ROOT / path).read_bytes()
        if Path(path).suffix in TEXT_SUFFIXES or path in TEXT_FILENAMES:
            data = data.replace(b"\r\n", b"\n")
            data.decode("utf-8")
        files[path] = data
    return files


def check_content(files):
    errors = []
    json_count = link_count = section_count = 0
    for path, data in files.items():
        if path.endswith(".json"):
            json_count += 1
            try:
                json.loads(data)
            except json.JSONDecodeError as exc:
                errors.append(f"{path}: {exc}")
        if path.endswith(".md"):
            # This repository uses inline relative file links without titles.
            for link in re.findall(r"\]\(([^\s)]+)\)", data.decode("utf-8")):
                url = urlsplit(link)
                if url.scheme or url.netloc or not url.path:
                    continue
                target = posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(url.path)))
                link_count += 1
                if target not in files and not any(name.startswith(target + "/") for name in files):
                    errors.append(f"{path}: missing local target {url.path}")

    book = files["FUSHENG.md"].decode("utf-8")
    host_rules = files["AGENTS.md"].decode("utf-8").partition("\n## 本地开发约定\n")[0]
    sections = {"AGENTS.md": host_rules}
    sections.update(
        (path, data.decode("utf-8"))
        for path, data in files.items()
        if path == "design/01-rebuild.md" or (path.startswith(("world/", "play/")) and path.endswith(".md"))
    )
    for path, text in sections.items():
        section_count += 1
        if text.strip() not in book:
            errors.append(f"FUSHENG.md: section differs from {path}")

    checks_title = files["design/02-checks.md"].decode("utf-8").splitlines()[0]
    if checks_title in book:
        errors.append("FUSHENG.md: keep acceptance scenarios in design/02-checks.md")
    for path in ("FUSHENG.md", "PROMPT.md"):
        content = files[path].decode("utf-8")
        if re.search(r"^\s*(?:〔例〕|!\[.*?\]\(art/)", content, re.MULTILINE):
            errors.append(f"{path}: keep worked examples and reference images outside play instructions")

    prompts = re.findall(r"```text(.*?)```", files["PROMPT.md"].decode("utf-8"), re.DOTALL)
    marker = "一、规则的优先级"
    if len(prompts) != 2 or any(marker not in p for p in prompts) or (
        prompts[0].partition(marker)[2] != prompts[1].partition(marker)[2]
    ):
        errors.append("PROMPT.md: upload and link versions must agree after the loading instructions")

    if "demos/DEMOS.md" in files:
        demos = files["demos/DEMOS.md"].decode("utf-8")
        for path, data in files.items():
            if re.fullmatch(r"demos/[A-D]-[^/]+\.md", path):
                section_count += 1
                if data.decode("utf-8").strip() not in demos:
                    errors.append(f"demos/DEMOS.md: section differs from {path}")
    print(f"Checked {json_count} JSON files, {link_count} local links, {section_count} compiled sections.")
    return errors


def checksums(files):
    return {
        path: hashlib.sha256(data).hexdigest()
        for path, data in files.items()
        if path != MANIFEST
    }


def verify_checksums(files, actual):
    expected = {}
    errors = []
    for line in files[MANIFEST].decode("utf-8").splitlines():
        match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
        if not match:
            errors.append(f"{MANIFEST}: invalid entry {line!r}")
            continue
        digest, path = match.groups()
        if path in expected:
            errors.append(f"{MANIFEST}: duplicate entry for {path}")
        expected[path] = digest
    errors.extend(f"{MANIFEST}: missing entry for {path}" for path in sorted(actual.keys() - expected.keys()))
    errors.extend(f"{MANIFEST}: extra entry for {path}" for path in sorted(expected.keys() - actual.keys()))
    errors.extend(
        f"{MANIFEST}: SHA-256 mismatch for {path}"
        for path in sorted(expected.keys() & actual.keys())
        if expected[path] != actual[path]
    )
    print(f"Checked {len(actual)} SHA-256 entries.")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-sums", action="store_true", help="also verify SHA256SUMS.txt")
    mode.add_argument("--write-sums", action="store_true", help="refresh SHA256SUMS.txt after validation")
    args = parser.parse_args()
    try:
        files = read_files(tracked_files())
        errors = check_content(files)
        if args.check_sums:
            errors.extend(verify_checksums(files, checksums(files)))
        if args.write_sums and not errors:
            entries = "".join(f"{digest}  {path}\n" for path, digest in checksums(files).items())
            (ROOT / MANIFEST).write_bytes(entries.encode("utf-8"))
            print(f"Updated {MANIFEST}.")
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Error: {exc}\n")
    if errors:
        parser.exit(1, "\n".join(errors) + "\n")


if __name__ == "__main__":
    main()
