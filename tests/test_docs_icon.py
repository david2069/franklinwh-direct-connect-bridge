"""Docs no longer uses a house icon like HA (owner's screenshot, 2026-12-06: the More sheet
showed HA and Docs with the same house). Docs gets a document icon in the sidebar and the
phone's More sheet."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge" / "templates" / "partials"
HOUSE = 'd="M3 12l9-8 9 8M5 10v10h5v-6h4v6h5V10"'
DOC = 'd="M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6"'


def _docs_block(html: str) -> str:
    i = html.index("Docs and User Guide")
    return html[i:html.index("Docs</span>", i)]


def test_docs_uses_a_document_icon_not_a_house():
    for name in ("sidebar.html", "bottom-nav.html"):
        block = _docs_block((ROOT / name).read_text())
        assert DOC in block and HOUSE not in block, name
