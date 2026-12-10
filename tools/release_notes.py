#!/usr/bin/env python3
"""Notes for a GitHub Release page, from the release's docs/changelog/X.Y.Z.md.

The changelog page stays the one source of the notes: this only turns its docs-site pills
(HTML spans GitHub doesn't style) into plain Markdown and adds links to the docs page and
PyPI. Used by .github/workflows/release.yml on a v* tag.

usage: release_notes.py X.Y.Z [repo-root]
"""
import pathlib
import re
import sys

SITE = "https://david2069.github.io/franklinwh-direct-connect-bridge"
PYPI = "https://pypi.org/project/franklinwh-direct-connect-bridge"

_VERSION_PILL = re.compile(r'^\s*<span class="fwh-pill fwh-pill--version">[^<]*</span>\s*$')
_PILL = re.compile(r'<span class="fwh-pill fwh-pill--[a-z]+">([^<]*)</span>')


def notes(version: str, root: pathlib.Path) -> str:
    src = root / "docs" / "changelog" / f"{version}.md"
    lines = src.read_text(encoding="utf-8").splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]                       # the Release page has its own title
    out = [_PILL.sub(r"**\1**", ln) for ln in lines if not _VERSION_PILL.match(ln)]
    body = "\n".join(out).strip()
    return (f"{body}\n\n---\n\n"
            f"Full notes: [{SITE}/changelog/{version}/]({SITE}/changelog/{version}/) · "
            f"PyPI: [{version}]({PYPI}/{version}/)\n")


if __name__ == "__main__":
    root = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else pathlib.Path(__file__).parent.parent
    sys.stdout.write(notes(sys.argv[1], root))
