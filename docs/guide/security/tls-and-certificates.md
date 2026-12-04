# TLS and certificates

The bridge answers on two ports: **8101** (plain HTTP) and **8102** (HTTPS).
[Back to Security and access](index.md)

## 8101 vs 8102

| | Port 8101 (HTTP) | Port 8102 (HTTPS) |
|---|---|---|
| **Encryption** | None | TLS |
| **Security off** | Web UI and REST API, no sign-in | The same, encrypted, no sign-in |
| **Security on** | HA ingress (the sidebar panel) and `/api/live`; everything else is redirected (**307**) to 8102 | The sign-in page, the web UI with a session, the REST API with a token |
| **Home Assistant ingress** | Yes: the sidebar panel uses this port inside Home Assistant | No |
| **Sign-in** | Refused ("Sign in on the HTTPS port.") | Yes |

## What plain HTTP exposes

Anything sent to port 8101 crosses the network as readable text. Anyone who can watch
that network (shared Wi-Fi, a compromised device, a router you don't control) can read it:

- **Security off:** every page and every answer (battery state, settings, schedules), and
  whatever you type into Settings, such as a Home Assistant token or an MQTT password as
  you save it. The bridge never sends those back, but the request that saves them is in
  clear.
- **Security on:** the bridge redirects, but only after the request has arrived. A script
  that still calls `http://…:8101` with `Authorization: Bearer fwhdc_…` has already sent
  its token in clear before the redirect, and most clients send it again to the HTTPS
  port. Move API clients to `https://…:8102` and revoke any token that was used on 8101.
- **Not exposed:** a password on the sign-in page (sign-in works on the HTTPS port only)
  and the session cookie (the browser sends it over HTTPS only).

Home Assistant's sidebar panel uses port 8101 between Home Assistant and the add-on, inside
the host. Your browser's connection to Home Assistant is protected by Home Assistant's own
HTTPS, when it has it.

**Never expose port 8101 to the internet.**

## The HTTPS port

The bridge serves the same web UI and REST API over HTTPS on port **8102**, next to
8101, on every install. Trusted networks apply to it the same way. With Security on, it
asks for a sign-in (or an API token). With Security off, it adds encryption only.

- **Home Assistant add-on:** the add-on publishes 8102. Change the host port, or turn
  it off, in the add-on's **Configuration → Network** section.
- **Docker:** publish it with `- "8102:8102"` in `docker-compose.yml`. `HTTPS_PORT`
  sets another number inside the container; `HTTPS_PORT=0` turns it off.
- **pip:** `HTTPS_PORT` as above.

**Settings → Admin → Security → HTTPS port** shows whether it is running, the
certificate in use, the names it is made for, its SHA-256 fingerprint and when it runs
out, and has **Download certificate**. If the port can't start (a certificate that can't
be read, or the port already taken), the reason shows there and port 8101 carries on.

![Settings → Admin → Security → HTTPS port (mock bridge)](../../images/security/09-https-card-390.png){ width="300" }

Security can't be turned on while the HTTPS port isn't running.

## HTTPS certificate

The HTTPS port serves HTTPS only. It uses one of two certificates.

### Your own certificate

Set `ssl_certfile` and `ssl_keyfile` (PEM files), for example a Let's Encrypt
`fullchain.pem` and `privkey.pem`.

- **Add-on:** options in its **Configuration** tab. A bare file name is looked up in Home
  Assistant's `/ssl` folder, so the add-on can use the certificate Home Assistant uses.
- **Docker and pip:** `SSL_CERTFILE` and `SSL_KEYFILE`, full paths.

Set both or neither. A certificate from a public authority is trusted by every browser and
phone already, so nothing needs installing, as long as you open the bridge by a name the
certificate is for.

### The self-signed certificate

Without your own, the bridge makes a self-signed certificate in `tls/` in its data
directory.

- It is made for the host name the bridge sees, `localhost`, loopback and the address of
  its default route. **Settings → Admin → Security → HTTPS port** lists these names.
- It is valid for 825 days, the longest iPhones accept, and is made again 30 days
  before it runs out or when those names change. A new certificate has a new fingerprint,
  so a phone that trusted the old one must trust the new one.
- It is its own certificate authority, so a phone can install it and trust it.
- **Settings → Admin → Security** shows its fingerprint, so you can check that the
  certificate your browser warns about is the bridge's own.

!!! warning "In a container, the names are the container's"
    The add-on and the Docker image run in their own container network, so the bridge sees
    the container's host name and internal address, not `homeassistant.local` or your
    host's LAN address. A browser that opens it by the host's name or address then warns
    that the name doesn't match, even after you trust the certificate. A pip install runs
    on the host and gets the host's own name and address. On the add-on and Docker, use
    your own certificate for a name you open it by, or accept the warning after checking
    the fingerprint.

| | Self-signed | Your own |
|---|---|---|
| **Set-up** | None | A certificate and key for a name you own, renewed before it runs out |
| **Browsers and phones** | Warn until you trust it (and, in a container, warn about the name) | Trusted, when opened by the certificate's name |
| **API clients** | Pass the certificate (`curl --cacert`) or turn checking off | Nothing to pass |
| **Renewal** | Automatic; a new fingerprint each time | Yours (restart the bridge after replacing the files) |

## Trusting the self-signed certificate on a phone

So a phone stops warning, install the bridge's certificate and trust it. Download it
from **Settings → Admin → Security → Download certificate** on the phone, then:

=== "iPhone and iPad"

    1. Open the downloaded profile in **Settings → General → VPN & Device Management**
       and install it.
    2. Turn it on under **Settings → General → About → Certificate Trust Settings**.

=== "Android"

    1. **Settings → Security → Encryption & credentials → Install a certificate → CA
       certificate**, and pick the file. Menu names vary by maker.

Check the fingerprint shown on the phone against the one in Settings before you trust
it. Remove it the same way if you replace the certificate.
