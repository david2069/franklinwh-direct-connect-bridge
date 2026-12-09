"""#1141: tools/pii_check.py tells made-up serials from real ones, and the ``pii: allow``
marker no longer hides a serial. A real aGate serial sat in the tests for seven weeks, once
behind the marker ("documentation placeholder") and once among 17 findings that were all
made-up serials, so nobody looked."""
import importlib.util
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "pii_check", Path(__file__).resolve().parents[1] / "tools" / "pii_check.py")
pc = importlib.util.module_from_spec(_spec)
sys.modules["pii_check"] = pc        # its dataclass looks itself up there
_spec.loader.exec_module(pc)

# Shaped like a real serial, but not anyone's: the tail is not zero- or nine-filled. Built at
# run time, because this file is scanned too and the marker no longer excuses a serial.
REALISH = "10060006A02F" + "31415926"


def kinds(text):
    return [(f.kind, f.text) for f in pc.scan_text("x.py", text)]


@pytest.mark.parametrize("fake", ["10060006A02F00000001", "10060006A00X00000002",
                                  "10050013A00X00000012", "10060006A02F99999999"])
def test_a_made_up_serial_is_not_reported(fake):
    assert kinds(f'sn = "{fake}"') == []


def test_a_real_looking_serial_is_reported():
    assert kinds(f'sn = "{REALISH}"') == [("serial number", REALISH)]


def test_the_allow_marker_does_not_hide_a_serial():
    line = f'SERIAL = "{REALISH}"  # pii: allow — documentation placeholder'
    assert kinds(line) == [("serial number", REALISH)]


def test_the_allow_marker_still_covers_other_kinds():
    assert kinds("path = '/Users/someone/x'  # pii: allow") == []
    assert kinds("path = '/Users/someone/x'") == [("home path", "/Users/someone")]  # pii: allow


@pytest.mark.parametrize("text", [f"franklinwh_{REALISH.lower()}", f"poller:{REALISH.lower()}",
                                  f"sn={REALISH.lower()}"])
def test_lower_case_and_mqtt_ids_are_reported(text):
    assert [k for k, _ in kinds(text)] == ["serial number"]


def test_a_longer_token_is_not_a_serial():
    assert kinds(f"X{REALISH}") == [] and kinds(f"{REALISH}7") == []


def test_reserved_domains_and_placeholder_macs_are_not_reported():
    assert kinds("owner@example.invalid user@site.test a@b.example") == []
    assert kinds("mac aa:bb:cc:dd:ee:ff and 00:00:5E:00:53:01") == []
    assert kinds("someone@gmail.com") == [("email", "someone@gmail.com")]  # pii: allow
    assert kinds("mac 3c:22:fb:01:02:03") == [("MAC address", "3c:22:fb:01:02:03")]  # pii: allow


def test_ci_runs_it_on_every_pull_request():
    wf = (Path(__file__).resolve().parents[1] / ".github/workflows/pii-check.yml").read_text()
    assert "pull_request:" in wf and "python3 tools/pii_check.py" in wf
