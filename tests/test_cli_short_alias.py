"""`fwh-dcb` is a short alias for `franklinwh-direct-connect-bridge`: the same entry point,
the long name kept. Not `dc`, which is the Unix calculator."""
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _scripts():
    return tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["scripts"]


def test_fwh_dcb_runs_the_same_cli_as_the_long_name():
    s = _scripts()
    assert s["franklinwh-direct-connect-bridge"] == "franklinwh_direct_connect_bridge.cli:main"
    assert s["fwh-dcb"] == s["franklinwh-direct-connect-bridge"]


def test_no_alias_clashes_with_a_system_tool():
    assert not {"dc", "fwh", "mod"} & set(_scripts())


def test_install_docs_name_the_alias():
    assert "fwh-dcb" in (ROOT / "INSTALL.md").read_text()
    assert "fwh-dcb" in (ROOT / "docs/guide/installing.md").read_text()
