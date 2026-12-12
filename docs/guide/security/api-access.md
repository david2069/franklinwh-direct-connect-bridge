# API access

How scripts, Home Assistant REST sensors and other tools call the bridge's REST API with
Security on. [Back to Security and access](index.md)

With Security off there is nothing to set up: call `http://<bridge>:8101/api/...` with no
token. Anything on a trusted network can then do everything, so turn Security on before
the API is reachable from anywhere you don't control.

## The api role

**No API account is created automatically.** An admin adds one under **Settings → Admin →
Security → Accounts** with the role **api**. Accounts can be added only while Security is on
([Accounts while Security is off](sign-in-by-install.md#accounts-while-security-is-off)).

An **api** account:

- has no password, so it can't sign in or open the web UI;
- reads every `/api/...` endpoint except the admin-only ones (accounts, sign-in activity,
  tokens, roles), and reads the API schema at `/openapi.json` (not the `/docs` and
  `/redoc` pages);
- sends battery commands: force charge or discharge, release, mode, reserve, off-grid,
  and acknowledging or dismissing an alert;
- can't change settings or schedules.

A token carries its **account's** role. To let a tool edit schedules, give it a token for a
**user** account; for settings, an **admin** account. Use the narrowest role that does the
job: most tools need only **api**, and a read-only dashboard needs only **viewer**.

## Token lifecycle

![Settings → Admin → Security → API tokens, with two tokens for an api account (mock bridge)](../../images/security/10-tokens-card-1280.png)
![API tokens on a phone (mock bridge)](../../images/security/11-tokens-card-390.png){ width="300" }

### Create

1. **Settings → Admin → Security → Accounts:** add the account (role **api**, no
   password).
2. **API tokens:** pick the account, name the token after what will use it (`HA REST
   sensor`, `backup script`), pick **30**, **90** or **365 days**, and press
   **+ New token**.
3. Copy the token (it starts `fwhdc_`). It is shown **once**: the bridge keeps only a
   SHA-256 hash and the last four characters, to tell tokens apart.

One token per tool: then you can see which tool last used it, and revoke one without
touching the others.

### Use

The caller sends it on every request, **on the HTTPS port only**:

```http
GET /api/summary?gateway=<gateway-id> HTTP/1.1
Host: bridge.example:8102
Authorization: Bearer fwhdc_…
```

- A wrong, expired or revoked token gets **401** "Invalid or expired API token.", even
  with a signed-in browser session.
- A request the role can't make gets **403** "Your role (api) can't do this."
- Port 8101 ignores tokens: with Security on it redirects to the HTTPS port, and with
  Security off it needs none. Don't send a token to 8101: it travels in clear
  ([What plain HTTP exposes](tls-and-certificates.md#what-plain-http-exposes)).

### Watch

Each token in the list shows its account and role, the last four characters, its expiry
date and when it was **last used** (updated at most once a minute). The **sign-in
activity** log records each token created and revoked.

### Rotate

A token can't be extended. Before it runs out, make a new one for the same account, put it
in the tool, check the new one shows as used, then revoke the old one.

### Revoke

**Revoke** next to the token stops it at once. Disabling or deleting its account stops all
its tokens too, and an account's expiry date ends them as well.

## The Home Assistant integration's account

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.88</span>
On the Home Assistant app, once the **FranklinWH Direct Connect** integration is installed in
Home Assistant (from the Marketplace), the bridge makes an account for it:
**home-assistant-integration**, role admin, with one token named **Home Assistant
integration**. It's in **Settings → Admin → Security → Accounts**.

- **What it's for:** the integration uses it to find the bridge and to add the aGates you
  choose during its setup. Adding a gateway is an admin call.
- **Nobody signs in with it.** It has a random password nobody is told. It never counts as
  your admin: a new install still asks for its first admin, and the last real admin still
  can't be removed.
- **How the token travels:** the bridge hands it to Home Assistant in its Supervisor discovery
  message. Only Home Assistant Core can read those messages; other apps can't. The bridge
  keeps only the token's hash.
- **Every app start makes a new token and revokes the one before.** Revoking it by hand, or
  deleting the account, stops the integration reaching the bridge until the app restarts.
- **Nothing is made until the integration is installed.** Before that, there's no account,
  no token and no announcement.

## Examples

### curl

Download the certificate (**Settings → Admin → Security → HTTPS port → Download
certificate**, saved as `franklinwh-bridge.crt`), so curl checks it rather than skipping
the check with `-k`.

```sh
export BRIDGE=https://bridge.example:8102
export TOKEN=fwhdc_…
export CA=franklinwh-bridge.crt

# the gateways, to find the id
curl -s --cacert "$CA" -H "Authorization: Bearer $TOKEN" "$BRIDGE/api/gateways"

# one gateway's live summary
curl -s --cacert "$CA" -H "Authorization: Bearer $TOKEN" \
     "$BRIDGE/api/summary?gateway=<gateway-id>"
```

`/api/summary` needs `?gateway=` (the id from `/api/gateways`, or the aGate's serial).
Without it the answer is **400**. With a self-signed certificate in a container,
the name in it may not match `bridge.example`
([In a container, the names are the container's](tls-and-certificates.md#the-self-signed-certificate)):
then use your own certificate, or the address the certificate lists.

More: [API examples](../../developers/api-examples.md) (schema, writes, Python) and the
[REST API reference](../../developers/rest-api.md).

### Home Assistant REST sensor

Keep the header in `secrets.yaml`:

```yaml
# secrets.yaml
fwh_bridge_auth: "Bearer fwhdc_…"
```

```yaml
# configuration.yaml
rest:
  - resource: "https://bridge.example:8102/api/summary?gateway=<gateway-id>"
    headers:
      Authorization: !secret fwh_bridge_auth
    # Your own certificate: leave verify_ssl on. With the self-signed one, Home
    # Assistant's REST integration can't be given the certificate, so it needs
    # verify_ssl: false.
    verify_ssl: true
    scan_interval: 30
    sensor:
      - name: "FWH battery SoC"
        value_template: "{{ value_json.power.soc }}"
        unit_of_measurement: "%"
        device_class: battery
```

On the add-on, Home Assistant can reach the bridge by the add-on's internal host name
(on its **Info** page) on port 8102. Most values are already Home Assistant entities over
MQTT ([Home Assistant entities](../ha-entities.md)); a REST sensor is for anything else.

A `rest_command` that edits schedules needs a token for a **user** or **admin** account
([Scheduler → Using schedules from Home Assistant](../scheduler/index.md#using-schedules-from-home-assistant)).
