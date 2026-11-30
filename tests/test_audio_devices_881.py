"""#881: audio devices (Alexa, Sonos, Google, HomePod) are their own kind, "Audio (spoken)".
They never get a notification whose point is a button (critical alerts, Release / Keep,
the test alert); the trigger notifications they are chosen for still reach them."""
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import actionable, notify_buttons, notify_engine

from test_notify_buttons import running, sent, store  # noqa: F401

PKG = Path(notify_engine.__file__).parent


@pytest.fixture
def audio(store):  # noqa: F811
    store.create_notify_device(dev_id="a1", alias="Kitchen Echo", instance_id="home",
                               service="notify.alexa_media_kitchen", enabled=True,
                               kind="speaker")
    return store


@pytest.mark.parametrize("service,name", [
    ("notify.alexa_media_kitchen", ""),
    ("notify.sonos_lounge", ""),
    ("notify.google_home_mini", ""),
    ("notify.homepod_study", ""),
    ("notify.lounge", "Nest Audio"),
])
def test_audio_devices_are_recognised(service, name):
    assert notify_engine.kind_of(service, name) == "speaker"


def test_targets_can_leave_audio_out(audio):
    every = [t.service for t in actionable.targets(audio)]
    assert "alexa_media_kitchen" in every
    assert "alexa_media_kitchen" not in [t.service for t in actionable.targets(audio, audio=False)]


def test_release_keep_never_goes_to_an_audio_device(running, sent, audio):  # noqa: F811
    assert notify_buttons.ask_release(audio, "192.0.2.10", "t", "m")
    assert "alexa_media_kitchen" not in sent[-1]["targets"]


def test_release_keep_chosen_audio_device_is_left_out(running, sent, audio):  # noqa: F811
    notify_engine.set_config(audio, {"asks": {"force_running": {
        "target": {"type": "device", "ids": ["a1"]}}}})
    assert not notify_buttons.ask_release(audio, "192.0.2.10", "t", "m")


def test_a_trigger_still_reaches_an_audio_device(running, sent, audio):  # noqa: F811
    assert notify_buttons.ask_trigger(audio, "mode_change", "mode_change", None,
                                      mode="Self-Consumption", was="Time-of-Use")
    assert "alexa_media_kitchen" in sent[-1]["targets"]


def test_settings_label_badge_and_send_to():
    html = (PKG / "templates/tabs/settings.html").read_text()
    assert '<option value="speaker">Audio (spoken)</option>' in html
    assert 'data-testid="device-audio-badge"' in html
    # The Send to of notifications with buttons lists no audio device, and says so.
    asks = html[html.index('data-testid="ask-targets"'):]
    asks = asks[:asks.index("triggers-save-error")]
    assert "notif.devices.filter(x => x.kind !== 'speaker')" in asks
    assert 'data-testid="ask-targets-audio-note"' in asks
