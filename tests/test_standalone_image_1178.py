"""#1178 (owner, 2026-12-11: "can build a prebuilt docker standalone container?").

Each release publishes the standalone Docker image as one multi-arch tag (amd64, arm64),
ghcr.io/david2069/franklinwh-direct-connect-bridge:<version>, built by the same pre-tag
dispatch as the add-on images and never overwritten. docker-compose.yml runs it; developers
run their own build through docker-compose.build.yml (tools/dev.sh). No `latest` tag: an
update is a deliberate change of the version in compose. Shared with the Modbus Bridge
(its PR #574).
"""
import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
IMAGE = "ghcr.io/david2069/franklinwh-direct-connect-bridge"
VERSION = re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
WF = yaml.safe_load((ROOT / ".github/workflows/publish-image.yml").read_text())


def test_compose_runs_the_published_image_of_this_release():
    svc = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    assert svc["franklinwh-direct-connect-bridge"]["image"] == f"{IMAGE}:{VERSION}"
    assert "build" not in svc["franklinwh-direct-connect-bridge"]


def test_developers_still_run_their_own_build():
    over = yaml.safe_load((ROOT / "docker-compose.build.yml").read_text())["services"]
    assert over["franklinwh-direct-connect-bridge"]["image"] == "franklinwh-direct-connect-bridge:dev"
    dev = (ROOT / "tools/dev.sh").read_text()
    assert "-f docker-compose.yml -f docker-compose.build.yml up -d --force-recreate" in dev


def test_the_release_workflow_builds_the_standalone_image():
    job = WF["jobs"]["standalone"]
    steps = {s.get("name") or s.get("uses"): s for s in job["steps"]}
    build = steps["docker/build-push-action@v6"]["with"]
    assert build["platforms"] == "linux/amd64,linux/arm64"
    assert build["tags"] == "${{ steps.meta.outputs.image }}:${{ steps.meta.outputs.version }}"
    assert "BUILD_FROM" not in build["build-args"]            # python:3.12-slim, the default
    assert "Refuse to overwrite a published version" in steps
    check = steps["Pull the pushed image and check its version"]["run"]
    assert "__version__" in check and "docker pull" in check
    assert IMAGE in steps["Read version"]["run"]
    assert "config.yaml" in steps["Read version"]["run"]       # both images share the version


def test_no_latest_tag_anywhere():
    text = (ROOT / ".github/workflows/publish-image.yml").read_text()
    assert ":latest" not in text and "latest" not in str(WF["jobs"]["standalone"]["steps"])


def test_the_release_check_pulls_the_standalone_image():
    acc = (ROOT / "tools/standalone_acceptance.py").read_text()
    assert f'IMAGE = "{IMAGE}:{{version}}"' in acc


def test_the_install_guide_shows_the_prebuilt_image():
    guide = (ROOT / "docs/guide/installing.md").read_text()
    users = guide[guide.index("## Docker"):guide.index("### Build the image yourself")]
    assert IMAGE in users and "docker build" not in users     # the path users follow
    assert "docker-compose.build.yml" in guide                 # developers' build still there


def test_ci_smoke_still_tests_the_source_build():
    smoke = (ROOT / ".github/workflows/install-smoke.yml").read_text()
    assert "docker build -t franklinwh-direct-connect-bridge:dev ." in smoke
    assert "-f docker-compose.yml -f docker-compose.build.yml -f docker-compose.override.yml up -d" in smoke
