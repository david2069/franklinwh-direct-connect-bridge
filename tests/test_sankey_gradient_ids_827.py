"""#827: Analytics → Flow drew the nodes but no links for the current period. Each ribbon's
gradient id was built from its index and value only, so the Dashboard's Energy Flow card,
hidden on another tab with the same current-period figures, held the same ids first; the
browser resolved url(#id) to the hidden copy and painted nothing. Ids are now unique per
drawing."""
import re
from pathlib import Path

JS = (Path(__file__).resolve().parents[1]
      / "src/franklinwh_direct_connect_bridge/static/js/sankey.js").read_text()


def test_gradient_ids_are_unique_per_drawing():
    gid = re.search(r"const gid = `([^`]*)`", JS).group(1)
    assert "${seq}" in gid or "${run}" in gid, gid
    assert re.search(r"let (seq|drawings) = 0", JS)
