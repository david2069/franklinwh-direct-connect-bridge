"""#847 (the rest): the generator and smart-circuit writes use the command dialog the mode
and off-grid switches use: it waits (with a time limit), shows the aGate's read-back from
the reply's {ok, confirmed, detail}, stays open, and offers Try again. No toasts."""
import re
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "src/franklinwh_direct_connect_bridge/static/js"


def _fn(src: str, head: str) -> str:
    i = src.index(head)
    return src[i:src.index("\n    },", i)]


def test_the_tracker_reads_the_reply_when_there_is_no_poll_check():
    body = _fn((JS / "app.js").read_text(), "async trackCommand(")
    assert "d.confirmed === false" in body and "d.detail" in body
    assert "AbortController" in body          # the send itself has a time limit


def test_generator_writes_go_through_the_tracker():
    body = _fn((JS / "generator_tab.js").read_text(), "async save(")
    assert "trackCommand(" in body and "toast(" not in body


def test_circuit_switch_and_schedule_go_through_the_tracker():
    js = (JS / "circuits_tab.js").read_text()
    for head in ("async toggle(", "async saveSchedule("):
        body = _fn(js, head)
        assert "trackCommand(" in body and "toast(" not in body, head
