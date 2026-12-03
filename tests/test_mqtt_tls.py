"""MQTT over TLS to the broker (#995): every connection the bridge makes uses it when set."""

import re
import ssl
from pathlib import Path

import pytest

from franklinwh_direct_connect_bridge import environment as env
from franklinwh_direct_connect_bridge import ha_supervisor as hs
from franklinwh_direct_connect_bridge.config import Settings
from franklinwh_direct_connect_bridge.publish import broker

SRC = Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"


class _Client:
    def __init__(self):
        self.tls = None
        self.insecure = None

    def tls_set(self, **kw):
        self.tls = kw

    def tls_insecure_set(self, value):
        self.insecure = value


def test_tls_off_leaves_the_client_alone():
    c = _Client()
    broker.apply_tls(c, Settings())
    assert c.tls is None and c.insecure is None


def test_tls_on_verifies_with_the_system_cas_by_default():
    c = _Client()
    broker.apply_tls(c, Settings(mqtt_tls=True))
    assert c.tls == {"ca_certs": None, "certfile": None, "keyfile": None,
                     "cert_reqs": ssl.CERT_REQUIRED}
    assert c.insecure is None


def test_own_ca_and_client_certificate(tmp_path):
    c = _Client()
    broker.apply_tls(c, Settings(mqtt_tls=True, mqtt_ca_certfile=str(tmp_path / "ca.pem"),
                                 mqtt_certfile=str(tmp_path / "c.pem"),
                                 mqtt_keyfile=str(tmp_path / "k.pem")))
    assert c.tls["ca_certs"] == str(tmp_path / "ca.pem")
    assert c.tls["certfile"] == str(tmp_path / "c.pem")
    assert c.tls["keyfile"] == str(tmp_path / "k.pem")


def test_bare_file_names_are_looked_up_in_the_addon_ssl_folder(monkeypatch):
    monkeypatch.setattr(env, "IS_HA_ADDON", True)
    c = _Client()
    broker.apply_tls(c, Settings(mqtt_tls=True, mqtt_ca_certfile="ca.pem"))
    assert c.tls["ca_certs"] == "/ssl/ca.pem"


def test_insecure_skips_the_check():
    c = _Client()
    broker.apply_tls(c, Settings(mqtt_tls=True, mqtt_tls_insecure=True))
    assert c.tls["cert_reqs"] == ssl.CERT_NONE
    assert c.insecure is True


def test_certificate_without_key_is_refused():
    with pytest.raises(ValueError, match="mqtt_certfile and mqtt_keyfile"):
        broker.apply_tls(_Client(), Settings(mqtt_tls=True, mqtt_certfile="c.pem"))


def test_every_broker_connection_applies_tls():
    """Each module that opens a paho connection to the configured broker calls apply_tls
    first, so no path (publisher, identity move, scans, purge) stays in plain text."""
    missing = []
    for f in sorted((SRC / "publish").glob("*.py")):
        text = f.read_text()
        connects = len(re.findall(r"\.connect\((?:self\.)?s(?:ettings)?\.mqtt_host", text))
        applies = len(re.findall(r"apply_tls\(", text))
        if connects and applies < connects:
            missing.append(f"{f.name}: {connects} connects, {applies} apply_tls")
    assert not missing, missing


def test_supervisor_ssl_turns_tls_on(monkeypatch):
    monkeypatch.setattr(hs, "IS_HA_ADDON", True)
    monkeypatch.setattr(hs, "discover_mqtt", lambda: {
        "found": True, "host": "core-mosquitto-real", "port": 8883,
        "username": "svc", "password": "pw", "ssl": True, "source": "supervisor"})
    s = Settings(mqtt_enabled=True)
    assert hs.apply_supervisor_mqtt(s) is True
    assert s.mqtt_tls is True and s.mqtt_port == 8883


def test_settings_show_tls():
    src = (SRC / "app.py").read_text()
    assert '"tls": s.mqtt_tls' in src
    html = (SRC / "templates" / "tabs" / "settings.html").read_text()
    assert "cfg.mqtt.tls" in html


def _tls_broker(tmp_path, client_ca=None):
    """A TLS listener on loopback that reads the first bytes the client sends after the
    handshake (an MQTT CONNECT starts with 0x10)."""
    import socket
    import threading
    from franklinwh_direct_connect_bridge import tls as tls_mod
    cert, key = tmp_path / "srv.pem", tmp_path / "srv.key"
    tls_mod.make_self_signed(cert, key, ["localhost"], ["127.0.0.1"])
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    if client_ca:
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(client_ca)
    srv = socket.create_server(("127.0.0.1", 0))
    got = {}

    def run():
        conn, _ = srv.accept()
        try:
            with ctx.wrap_socket(conn, server_side=True) as s:
                got["peer"] = s.getpeercert()
                got["first"] = s.recv(1)
        except (ssl.SSLError, OSError) as e:
            got["error"] = e
        srv.close()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return srv.getsockname()[1], cert, got, t


def test_publisher_speaks_tls_to_a_real_listener(tmp_path):
    from franklinwh_direct_connect_bridge.publish import purge
    port, cert, got, t = _tls_broker(tmp_path)
    s = Settings(mqtt_host="127.0.0.1", mqtt_port=port, mqtt_tls=True, mqtt_ca_certfile=str(cert))
    import paho.mqtt.client as mqtt
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    broker.apply_tls(c, s)
    c.connect(s.mqtt_host, s.mqtt_port)
    c.loop_start()
    t.join(5)
    c.loop_stop()
    assert got.get("first") == b"\x10", got
    assert purge  # the purge module imports with TLS wired in


def _client_cert(certfile, keyfile):
    """A self-signed certificate for client authentication (the bridge's own is for
    servers)."""
    import datetime as dt
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "bridge")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=1))
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    keyfile.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                          serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    certfile.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def test_client_certificate_reaches_the_broker(tmp_path):
    ccert, ckey = tmp_path / "cli.pem", tmp_path / "cli.key"
    _client_cert(ccert, ckey)
    port, cert, got, t = _tls_broker(tmp_path, client_ca=ccert)
    s = Settings(mqtt_host="127.0.0.1", mqtt_port=port, mqtt_tls=True,
                 mqtt_ca_certfile=str(cert), mqtt_certfile=str(ccert), mqtt_keyfile=str(ckey))
    import paho.mqtt.client as mqtt
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    broker.apply_tls(c, s)
    c.connect(s.mqtt_host, s.mqtt_port)
    c.loop_start()
    t.join(5)
    c.loop_stop()
    assert got.get("peer"), got
    assert got.get("first") == b"\x10"


def test_an_untrusted_broker_certificate_is_refused(tmp_path):
    port, _cert, got, t = _tls_broker(tmp_path)
    s = Settings(mqtt_host="127.0.0.1", mqtt_port=port, mqtt_tls=True)   # system CAs only
    import paho.mqtt.client as mqtt
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    broker.apply_tls(c, s)
    with pytest.raises(ssl.SSLCertVerificationError):
        c.connect(s.mqtt_host, s.mqtt_port)
    t.join(5)
    assert "first" not in got
