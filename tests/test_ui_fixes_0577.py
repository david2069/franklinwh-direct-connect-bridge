"""UI fixes batched for 0.5.77 (#1008, #1011, #1013, #1029).

These read the templates, as the other template tests do. Each was also seen in a browser
against a throwaway bridge and a mock aGate, before and after the fix (see the PR).

- #1008: Edit on a force schedule showed "No gateway action (HA only)" and "— choose —"
  while the action underneath was right. The action select's options come from x-for, so
  x-model alone loses the value on open; the gateway select already sets it in x-init.
- #1011: the Dashboard's reserve note, and the "no cloud provider" message, named a
  Settings → Cloud page that no longer exists.
- #1013: Solar type and Solar size (kWp) are derived from the aGate but had no "derived"
  tag, unlike the toggles below them.
- #1029: adding a + entity row logged Alpine errors: the Actionable block was hidden with
  x-show, so its expressions (ha.choices, ha.send_to) still ran on an entity row.
"""
import re
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
SCHED = (PKG / "templates" / "tabs" / "scheduler.html").read_text()
SETTINGS = (PKG / "templates" / "tabs" / "settings.html").read_text()
DASH = (PKG / "templates" / "tabs" / "dashboard.html").read_text()
APP_JS = (PKG / "static" / "js" / "app.js").read_text()


def _select_tag(html: str, model: str) -> str:
    # "=>" inside an attribute (an arrow function) is not the end of the tag
    m = re.search(r'<select\b(?:=>|[^>])*?x-model="' + re.escape(model) + r'"(?:=>|[^>])*>',
                  html, re.S)
    assert m, f"no <select x-model={model!r}>"
    return m.group(0)


# ── #1008 ────────────────────────────────────────────────────────────────────

def test_1008_action_select_sets_its_value_after_options_render():
    tag = _select_tag(SCHED, "form.action.kind")
    assert "$nextTick" in tag and "$el.value = form.action.kind" in tag


def test_1008_param_choice_select_sets_its_value_after_options_render():
    tag = _select_tag(SCHED, "form.action[p]")
    assert "$nextTick" in tag and "$el.value = form.action[p]" in tag


# ── #1011 ────────────────────────────────────────────────────────────────────

def test_1011_no_reference_to_the_old_settings_cloud_page():
    old = re.compile(r"Settings → Cloud(?! API)")
    for name, text in (("dashboard.html", DASH), ("app.js", APP_JS)):
        assert not old.search(text), f"{name} still names Settings → Cloud"


def test_1011_reserve_note_names_the_integrations_page():
    assert "Reserve SoC editing needs a valid cloud connection " \
           "(Settings → Integrations → FranklinWH Cloud API)." in DASH


# ── #1013 ────────────────────────────────────────────────────────────────────

def test_1013_solar_fields_show_the_derived_tag():
    for label, key in (("Solar type", "solar_type"), ("Solar size (kWp)", "solar_kwp")):
        i = SETTINGS.index(label)
        head = SETTINGS[i:i + 400]
        assert f"sysDerived('{key}')" in head, f"{label} has no derived tag"
        assert "_sources" in head and ".solar" in head, f"{label}'s tag has no source hint"


def test_1013_solar_fields_are_derived_in_the_spec():
    from franklinwh_direct_connect_bridge import system_setup
    spec = system_setup.spec()
    assert spec["solar_type"]["derived"] and spec["solar_kwp"]["derived"]


# ── #1029 ────────────────────────────────────────────────────────────────────

def test_1029_actionable_block_is_not_rendered_for_entity_rows():
    """Every read of ha.choices / ha.send_to sits inside a template x-if that excludes
    entity (service) rows, so an entity row never evaluates them. #1129 added a second
    such block (the top-line Send to); every one is checked."""
    marker = "<template x-if=\"ha.ha_kind!=='service'\">"
    blocks, pos = [], 0
    while True:
        start = SCHED.find(marker, pos)
        if start < 0:
            break
        depth = 0
        for m in re.finditer(r"<template\b|</template>", SCHED[start:]):
            depth += 1 if m.group() == "<template" else -1
            if depth == 0:
                end = start + m.end()
                break
        blocks.append((start, end))
        pos = end
    assert len(blocks) >= 2
    inside = "".join(SCHED[a:b] for a, b in blocks)
    outside, last = "", 0
    for a, b in blocks:
        outside += SCHED[last:a]
        last = b
    outside += SCHED[last:]
    assert "ha.choices" in inside and "ha-send-to" in inside
    assert "ha.choices" not in outside and "ha.send_to" not in outside
    # the top-line Send to reads send_to only through functions guarded by ha.actionable
    js = (Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
          / "static" / "js" / "scheduler_tab.js").read_text()
    assert "ha.actionable ? this.askDeviceChoices(ha.send_to.ids)" in js