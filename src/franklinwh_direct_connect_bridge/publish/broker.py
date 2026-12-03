"""TLS to the MQTT broker (#995), applied to every paho client before it connects."""

from __future__ import annotations

import ssl

from .. import tls
from ..config import Settings


def _path(name: str) -> str | None:
    # A bare file name on the add-on is looked up in Home Assistant's /ssl folder, as for
    # the HTTPS certificate.
    return str(tls._resolve(name)) if name else None


def apply_tls(client, settings: Settings) -> None:
    """Turn on TLS for ``client`` when ``mqtt_tls`` is set. No CA file = the system's CAs;
    a client certificate and key = mutual TLS with the broker. Raises ValueError when only
    one of the certificate and key is set."""
    if not settings.mqtt_tls:
        return
    if bool(settings.mqtt_certfile) != bool(settings.mqtt_keyfile):
        raise ValueError("set both mqtt_certfile and mqtt_keyfile, or neither")
    client.tls_set(ca_certs=_path(settings.mqtt_ca_certfile),
                   certfile=_path(settings.mqtt_certfile),
                   keyfile=_path(settings.mqtt_keyfile),
                   cert_reqs=ssl.CERT_NONE if settings.mqtt_tls_insecure else ssl.CERT_REQUIRED)
    if settings.mqtt_tls_insecure:
        client.tls_insecure_set(True)
