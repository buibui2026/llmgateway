#!/usr/bin/env python3
"""Check local references, JSON/SVG syntax, and the untouched import archive."""

import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in {"href", "src"} and value:
                self.links.append(value)
            if key == "id" and value:
                self.ids.add(value)


def check():
    errors = []
    documents = sorted(ROOT.rglob("*.md")) + sorted(ROOT.rglob("*.html"))
    documents = [p for p in documents if not any(
        part in {".git", ".venv", "venv", "node_modules"}
        for part in p.relative_to(ROOT).parts
    )]
    html = {}
    for path in documents:
        if path.suffix == ".html":
            parsed = References()
            parsed.feed(path.read_text(encoding="utf-8"))
            html[path.resolve()] = parsed

    link_count = 0
    for path in documents:
        links = (html[path.resolve()].links if path.suffix == ".html" else
                 re.findall(r"!?\[[^\]\n]*\]\(([^)\n]+)\)",
                            path.read_text(encoding="utf-8")))
        for link in links:
            parsed = urlsplit(link)
            if parsed.scheme or parsed.netloc:
                continue
            link_count += 1
            target = ((path.parent / unquote(parsed.path)).resolve()
                      if parsed.path else path.resolve())
            if not target.exists():
                errors.append(f"{path.relative_to(ROOT)}: missing link {link}")
            elif parsed.fragment and target in html:
                if unquote(parsed.fragment) not in html[target].ids:
                    errors.append(f"{path.relative_to(ROOT)}: missing anchor {link}")

    data_count = 0
    for directory in (ROOT / "examples", ROOT / "docs", ROOT / "archive"):
        for path in sorted(directory.rglob("*")):
            try:
                if path.suffix == ".json":
                    json.loads(path.read_text(encoding="utf-8"))
                    data_count += 1
                elif path.suffix == ".svg":
                    ET.parse(path)
                    data_count += 1
            except (ValueError, ET.ParseError) as exc:
                errors.append(f"{path.relative_to(ROOT)}: {exc}")

    manifest = json.loads((ROOT / "archive/import-manifest.json").read_text(
        encoding="utf-8"))
    archive = ROOT / manifest["archive_directory"]
    expected = {entry["path"] for entry in manifest["files"]}
    actual = {p.relative_to(archive).as_posix() for p in archive.rglob("*")
              if p.is_file() and p.name != ".DS_Store"}
    if expected != actual:
        errors.append(f"Archive file set changed: missing={sorted(expected - actual)}, "
                      f"extra={sorted(actual - expected)}")
    for entry in manifest["files"]:
        path = archive / entry["path"]
        if not path.is_file():
            continue
        content = path.read_bytes()
        if (len(content) != entry["bytes"] or
                hashlib.sha256(content).hexdigest() != entry["sha256"]):
            errors.append(f"Archive content changed: {entry['path']}")

    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"OK: {len(documents)} documents, {link_count} local references, "
          f"{data_count} JSON/SVG files, {len(expected)} archived files unchanged.")
    print("Scope: local references and syntax only; no network or business validation.")
    return 0


if __name__ == "__main__":
    sys.exit(check())
