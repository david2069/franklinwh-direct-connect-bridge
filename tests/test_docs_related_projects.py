"""Owner, 2026-12-11: the Modbus Bridge is on PyPI (franklinwh-modbus-bridge); the docs home
said "not on PyPI". Every package in Related FranklinWH projects links to PyPI with its badge."""
import re
from pathlib import Path

INDEX = Path(__file__).resolve().parent.parent / "docs" / "index.md"


def _rows():
    rows = [l for l in INDEX.read_text(encoding="utf-8").splitlines()
            if l.startswith("| [franklinwh-") or l.startswith("| [hems]")]
    assert len(rows) >= 9
    return rows


def test_every_related_project_links_to_pypi_with_its_badge():
    for row in _rows():
        name = re.match(r"\| \[([\w-]+)\]", row).group(1)
        assert f"https://pypi.org/project/{name}/" in row, name
        assert f"https://img.shields.io/pypi/v/{name}" in row, name
        assert "not on PyPI" not in row, name
