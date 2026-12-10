"""Owner, 2026-12-11: add a GitHub Release page to the release process.

A v* tag now also creates the GitHub Release, after PyPI has the version. Its notes come from
docs/changelog/X.Y.Z.md, so the changelog page stays the one source of the notes."""
import importlib.util
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows" / "release.yml"


def _tool():
    spec = importlib.util.spec_from_file_location("release_notes", ROOT / "tools" / "release_notes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _jobs():
    return yaml.safe_load(WF.read_text())["jobs"]


def test_a_tag_creates_the_github_release_after_pypi():
    job = _jobs()["github-release"]
    assert job["needs"] == "publish"                      # only once PyPI has the version
    assert job["if"] == "startsWith(github.ref, 'refs/tags/v')"
    assert job["permissions"] == {"contents": "write"}
    run = job["steps"][-1]["run"]
    assert "tools/release_notes.py" in run
    assert 'gh release create "$GITHUB_REF_NAME" dist/* --verify-tag' in run


def test_pull_requests_never_create_one():
    # the workflow also runs on PRs (build check); the Release job must not
    for name, job in _jobs().items():
        steps = " ".join(s.get("run", "") for s in job.get("steps", []))
        if "gh release create" in steps:
            assert job.get("if", "").startswith("startsWith(github.ref, 'refs/tags/v')"), name


def test_notes_come_from_the_changelog_page(tmp_path):
    d = tmp_path / "docs" / "changelog"
    d.mkdir(parents=True)
    (d / "9.9.9.md").write_text(
        "# 9.9.9 — 2026-12-11\n\n"
        '<span class="fwh-pill fwh-pill--version">9.9.9</span>\n\n'
        "Summary line.\n\n"
        '- <span class="fwh-pill fwh-pill--changed">Changed</span> One thing\n'
        '- <span class="fwh-pill fwh-pill--fixed">Fixed</span> Another\n\n'
        "### Added\n\n- **Item** (#1).\n", encoding="utf-8")
    out = _tool().notes("9.9.9", tmp_path)
    assert out.startswith("Summary line.")                 # no duplicate title, no version pill
    assert "<span" not in out
    assert "- **Changed** One thing" in out and "- **Fixed** Another" in out
    assert "### Added\n\n- **Item** (#1)." in out
    assert "/changelog/9.9.9/" in out and "pypi.org/project/franklinwh-direct-connect-bridge/9.9.9/" in out


def test_the_real_released_notes_convert():
    out = _tool().notes("0.5.86", ROOT)
    assert "<span" not in out and "Smart Energy Dispatch" in out
