"""#1149 (owner, 2026-12-10): "Too much verse in mobile … (?) for hover text or click for
mobile will save space … In generally too long text in many fields describing useless info."

A long description becomes a short lead plus a (?) that holds the full text: hover opens it
where there is a mouse, a tap on a phone. Nothing is removed. Warnings and confirmations
stay visible."""
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
TPL = ROOT / "templates"
MACRO = (TPL / "partials/help.html").read_text()
SETTINGS = (TPL / "tabs/settings.html").read_text()
CSS = (ROOT / "static/css/design-system.css").read_text()


def test_the_macro_opens_on_hover_with_a_mouse_and_on_a_tap():
    assert "{% macro help(" in MACRO and "{{ caller() }}" in MACRO
    assert "matchMedia('(hover: hover)').matches" in MACRO       # a tap is not a hover
    assert '@click.stop="hov ? (hov = false) : (tip = !tip)"' in MACRO
    assert '@click.outside="tip = false"' in MACRO


def test_on_a_phone_the_text_opens_on_screen():
    assert "@media (max-width: 640px)" in CSS
    i = CSS.index("@media (max-width: 640px)")
    assert ".help-pop { position: fixed;" in CSS[i:i + 200]


def test_settings_renders_and_its_descriptions_are_behind_help():
    env = Environment(loader=FileSystemLoader(str(TPL)))
    out = env.get_template("tabs/settings.html").render(request=None)
    assert out.count('class="help-tip"') == 13
    assert SETTINGS.startswith('{% from "partials/help.html" import help %}')
    # the full text is still there, behind the (?)
    assert "{% call help() %}A <strong>mock</strong> is an in-process emulated aGate" in SETTINGS
    assert "An emulated aGate, for trying the bridge without hardware. {% call help() %}" in SETTINGS


def test_warnings_and_confirmations_stay_visible():
    for keep in ("Security is off (quick start", "Turn off local history?"):
        i = SETTINGS.index(keep)
        assert "{% call help() %}" not in SETTINGS[i - 200:i], keep


SCHED = (TPL / "tabs/scheduler.html").read_text()


def test_scheduler_renders_and_its_descriptions_are_behind_help():
    env = Environment(loader=FileSystemLoader(str(TPL)))
    out = env.get_template("tabs/scheduler.html").render(request=None)
    assert out.count('class="help-tip"') == 6
    assert SCHED.startswith('{% from "partials/help.html" import help %}')
    # the full text is still there, behind the (?)
    for full in ("TOU's one advantage is that the", "Blocks run end to end from 00:00 to 24:00.",
                 "On early\n          exit the force is released", "An unreadable value renders as"):
        i = SCHED.index(full)
        assert "{% call help() %}" in SCHED[i - 300:i], full


def test_scheduler_warnings_stay_visible():
    # saving overwrites the cloud schedule: that stays in the lead, not behind the (?)
    i = SCHED.index("Saving replaces the schedule in the FranklinWH cloud.")
    assert SCHED[i:].index("{% call help() %}") < 80
    assert "{% call help() %}" not in SCHED[i - 120:i]
    assert "Bridge schedules are recommended instead of FranklinWH TOU. {% call help() %}" in SCHED


SOLAR = (TPL / "tabs/solar.html").read_text()


def test_solar_renders_and_its_descriptions_are_behind_help():
    env = Environment(loader=FileSystemLoader(str(TPL)))
    out = env.get_template("tabs/solar.html").render(request=None)
    assert out.count('class="help-tip"') == 4
    assert SOLAR.startswith('{% from "partials/help.html" import help %}')
    for full in ("estimated from the bridge's power samples", "so these are most likely",
                 "FranklinWH inverts the usual electrical convention", "Left undecoded rather than"):
        i = SOLAR.index(full)
        assert "{% call help() %}" in SOLAR[i - 400:i], full


def test_a_help_is_never_inside_a_faded_paragraph():
    # opacity is inherited: a (?) inside an opacity-70 paragraph opens see-through
    import re
    for f in (TPL / "tabs").glob("*.html"):
        for m in re.finditer(r'<p\b([^>]*)>((?:(?!</p>).)*?\{% call help\(\) %\})', f.read_text(), re.S):
            assert "opacity-" not in m.group(1), f.name


GRID = (TPL / "tabs/grid.html").read_text()


def test_grid_renders_and_its_descriptions_are_behind_help():
    env = Environment(loader=FileSystemLoader(str(TPL)))
    out = env.get_template("tabs/grid.html").render(request=None)
    assert out.count('class="help-tip"') == 2
    assert GRID.startswith('{% from "partials/help.html" import help %}')
    for full in ("= your actual supply/main amperage", "1701 stores these in W"):
        i = GRID.index(full)
        assert "{% call help() %}" in GRID[i - 200:i], full


def test_grid_limits_warning_stays_visible():
    i = GRID.index("Whether the aGate <strong>enforces</strong> them is not yet tested")
    j = GRID.index("{% call help() %}1701 stores")
    assert i < j and "{% call help() %}" not in GRID[i - 120:i]


GEN = (TPL / "tabs/generator.html").read_text()


def test_generator_renders_and_its_descriptions_are_behind_help():
    env = Environment(loader=FileSystemLoader(str(TPL)))
    out = env.get_template("tabs/generator.html").render(request=None)
    assert out.count('class="help-tip"') == 2
    assert GEN.startswith('{% from "partials/help.html" import help %}')
    for full in ("Installing or removing a\n        generator", "FranklinWH documents up to 3 non-overlapping"):
        i = GEN.index(full)
        assert "{% call help() %}" in GEN[i - 40:i], full
    # the state messages stay as they were
    assert "V2L is installed, so the generator is unavailable.</p>" in GEN


NET = (TPL / "tabs/network.html").read_text()


def test_network_renders_and_its_descriptions_are_behind_help():
    env = Environment(loader=FileSystemLoader(str(TPL)))
    out = env.get_template("tabs/network.html").render(request=None)
    assert out.count('class="help-tip"') == 4
    assert NET.startswith('{% from "partials/help.html" import help %}')
    for full in ("active = carrying traffic · available", "Direct Connect = the aGate's local API",
                 "The middle is the link in use", "The <span class=\"font-medium\">AWS IoT</span> block is the aGate's real"):
        i = NET.index(full)
        assert "{% call help() %}" in NET[i - 40:i], full
    # short leads stay visible
    assert "A red cross shows which side failed. {% call help() %}" in NET
    assert "Lines: <span style=\"color:#34d399\">green</span> connected" in NET


def test_network_self_report_warning_stays_visible():
    i = NET.index("The gateway's self-report (cmdType 339) says AWS/internet disconnected")
    assert "{% call help() %}" not in NET[i - 300:i + 300]


SD = (TPL / "tabs/smart_dispatch.html").read_text()


def test_smart_dispatch_renders_and_its_descriptions_are_behind_help():
    env = Environment(loader=FileSystemLoader(str(TPL)))
    out = env.get_template("tabs/smart_dispatch.html").render(request=None)
    assert out.count('class="help-tip"') == 4
    assert SD.startswith('{% from "partials/help.html" import help %}')
    for full in ("The plan comes from prices, solar, home load and SoC",
                 "Solar, home load, the battery and the grid, hour by hour, with what they cost",
                 "Export bonus: export pays more than its lowest rate",
                 "<b>Create schedules</b> adds them to the Scheduler; creating again"):
        i = SD.index(full)
        assert "{% call help() %}" in SD[i - 20:i], full
    # short leads, and the never-controls promises, stay visible
    assert "The tab never controls the battery. {% call help() %}" in SD
    assert "Modelled from now, hour by hour. Read-only. {% call help() %}" in SD
    assert "Your own schedules are never changed. {% call help() %}" in SD


def test_smart_dispatch_errors_stay_visible():
    for warn in ("Couldn\\'t model the next 48 hours: ", "aren\\'t in the cost."):
        before = SD[:SD.index(warn)]                    # not inside an open help call
        assert before.rfind("{% call help() %}") < before.rfind("{% endcall %}"), warn
