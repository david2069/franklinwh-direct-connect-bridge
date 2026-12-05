"""Every template closes the tags it opens (hotfix 0.5.77).

0.5.76 shipped `partials/alerts.html` with one extra `</div></template>` (added with Recent
notifications, #1064). The browser closed the app's root element there, so everything
after it in the page sat outside Alpine: the phone bottom nav stayed hidden by `x-cloak`,
and the troubleshoot, Wi-Fi, Modbus pause and Status dialogs never started (owner,
2026-12-06: "Mobile bottom nav bar not present any more after update").

This counts `<div>` and `<template>` opens and closes per file, comments removed. A file
may open in one place and close in another only if it says so with a
`{# balance: +N div #}`-style note; none does today.
"""
import re
from pathlib import Path

import pytest

TEMPLATES = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge" / "templates"
FILES = sorted(p for p in TEMPLATES.rglob("*.html"))


def _balance(text: str, tag: str) -> int:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"\{#.*?#\}", "", text, flags=re.S)
    return len(re.findall(rf"<{tag}\b", text)) - len(re.findall(rf"</{tag}>", text))


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(TEMPLATES)))
@pytest.mark.parametrize("tag", ["div", "template"])
def test_template_closes_what_it_opens(path, tag):
    assert _balance(path.read_text(), tag) == 0, (
        f"{path.relative_to(TEMPLATES)}: {tag} opens minus closes = {_balance(path.read_text(), tag)}")


def test_bottom_nav_is_inside_the_alpine_root():
    """The nav is included after the alerts partial; with every file balanced, it stays
    inside the page's x-data root, so Alpine processes it and removes x-cloak."""
    index = (TEMPLATES / "index.html").read_text()
    assert index.index('include "partials/alerts.html"') < index.index('include "partials/bottom-nav.html"')
