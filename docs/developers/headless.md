# Using the bridge without the web UI

[Developers Guide](index.md) · [REST API and OpenAPI](rest-api.md) ·
[Endpoint reference](api-endpoints.md) · [API examples](api-examples.md)

Everything the web UI does is a call to the bridge's REST API. This page takes you from
installing the bridge to reading and controlling your aGate with the API alone, on the
Home Assistant add-on, Docker or a pip install. It does not repeat the reference pages: it
links to them.

1. [Install](#1-install)
2. [The first admin, an api account and a token](#2-the-first-admin-an-api-account-and-a-token)
3. [Add a gateway, then the Cloud API and the Modbus client (this bridge)](#3-add-a-gateway)
4. [Read](#4-read)
5. [Control](#5-control)
6. [The cloud-shaped endpoints](#6-the-cloud-shaped-endpoints)
7. [One complete script, in curl and in Python](#7-one-complete-script)
8. [The same calls from Home Assistant](#8-the-same-calls-from-home-assistant)

!!! info "Where the output on this page came from"
    Every request marked with a response was run on 2026-12-11 against bridge **0.5.86**
    (commit `c55143e`), run from source with Python 3.12 on macOS. Run from source,
    `/api/version` reports `source_sha` `"unknown"`. The bridge had a fresh data folder,
    Security on (a new install), MQTT off, and one **mock gateway**: the Direct Connect
    library's in-process `Emulator`, which the bridge starts itself. **The values are
    synthetic.** The mock stores a write and reads it back, so a read-back here does not
    prove what a real aGate does.

    The run used other port numbers, and `https://localhost:<port>` as `$BRIDGE`. They are
    shown here as the defaults, **8101** and **8102**. The mock's serial is shown as
    `<SERIAL>`, its gateway id as `<gateway-id>`, and tokens as `fwhdc_…`.

    A request marked **Not run on the mock** was not sent, for the reason given with it.
    No real aGate, FranklinWH Cloud account or Home Assistant was contacted, and nothing
    connected to the Modbus TCP Server (aGate :502).

!!! warning "Unofficial software that writes to your battery"
    This bridge is not affiliated with or endorsed by FranklinWH. Read
    [Write safety](rest-api.md#write-safety) before you automate a write.

---

## 1. Install

Install as usual, then use the API on port **8101** (HTTP) or **8102** (HTTPS). The
install steps with screenshots are in [Quick install](../guide/quick-install.md) and
[Installing, in pictures](../guide/installing.md); the reference is
[INSTALL.md](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/INSTALL.md).
Here is only what matters for using the API.

**Which port.** A new install starts with **Security on**. Then port 8101 answers only
`/api/live` (and Home Assistant ingress) and redirects everything else, with **307**, to the
HTTPS port, 8102. API calls go to 8102 with a token. With Security off (an upgraded install,
or a quick start with `SECURITY=off`), port 8101 serves the whole API with no sign-in.
[Sign-in by install](../guide/security/sign-in-by-install.md) has the table.

```bash
curl -s -i http://bridge.example:8101/api/gateways | head -5
```

```text
HTTP/1.1 307 Temporary Redirect
content-length: 0
location: https://bridge.example:8102/api/gateways
```

`/api/live` stays on 8101 for health checks. It does no device I/O:

```bash
curl -s http://bridge.example:8101/api/live
```

```json
{"status":"ok","service":"franklinwh-direct-connect-bridge","version":"0.5.86"}
```

### Home Assistant add-on

1. Add the repository and install **FranklinWH Direct Connect Bridge**
   ([Quick install, route C](../guide/quick-install.md#c-existing-home-assistant-os)).
2. On the add-on's **Configuration** page, set the options. They come from the add-on's
   `config.yaml`; each becomes the environment variable of the same name in capitals:

    | Option | What it is |
    |---|---|
    | `fwh_host` | The aGate's address. Optional: you can add gateways over the API instead (step 3). |
    | `fwh_port`, `modbus_port` | The aGate's Direct Connect port (9000) and its Modbus TCP Server port (502). Leave them unset. |
    | `poll_interval` | Seconds between reads of the aGate (30). |
    | `mqtt_enabled`, `mqtt_host`, `mqtt_port`, `mqtt_username`, `mqtt_password`, `mqtt_tls`, … | Publishing to Home Assistant over MQTT. On by default. |
    | `metrics_enabled`, `metrics_retention_days` | The local history that `/api/metrics` reads. On unless set to false. |
    | `modbus_bridge_url`, `modbus_bridge_username`, `modbus_bridge_password`, `modbus_host`, `fwhai_url` | Providers for `POST /api/dispatch` ([step 5](#battery-force-through-the-modbus-client-this-bridge)). |
    | `ssl_certfile`, `ssl_keyfile` | Your own certificate for the HTTPS port, from Home Assistant's `/ssl` folder. |
    | `log_level`, `ha_notify`, `read_only`, `allow_writes` | Logging and notifications. `allow_writes` no longer blocks anything ([Write safety](rest-api.md#write-safety)). |

3. **Use port 8101 or 8102, not ingress.** The add-on publishes `8101/tcp` ("Web UI + REST
   API") and `8102/tcp` ("Web UI + REST API over HTTPS"). Ingress, the sidebar panel, needs
   a Home Assistant login session, which a script does not have
   ([REST API: under Home Assistant ingress](rest-api.md#under-home-assistant-ingress)).
   From another machine, call `https://homeassistant.local:8102`.

The add-on has no `ADMIN_USERNAME` or `ADMIN_PASSWORD` option, and ignores `SECURITY`.
How to make its first admin is in [step 2](#on-the-home-assistant-add-on).

**Not run on the mock:** the add-on was not installed for this page.

### Docker

Build the image first: `docker build -t franklinwh-direct-connect-bridge:dev .` in a clone
of the repository. `docker-compose.yml` has no `build:` section, so `docker compose up
--build` does not build it
([Installing → Docker](../guide/installing.md#docker)). Then set the variables in a `.env`
file next to `docker-compose.yml`, or in your shell, and start it:

```bash
# .env, read by docker compose
ADMIN_USERNAME=admin
ADMIN_PASSWORD=<a password of 8 characters or more>
FWH_HOST=192.0.2.10        # optional: the aGate; or add gateways over the API
```

```bash
docker compose up -d
```

The variables `docker-compose.yml` passes in:

| Variable | Default | What it does |
|---|---|---|
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | empty | The first admin, made on start while no admin exists. Left empty, the bridge makes `admin` with a generated password and prints it **once** in `docker logs`. |
| `SECURITY` | empty | `off` on the **first** start: a new install starts with Security off, and no admin is made. Read only on the first start. |
| `FWH_HOST`, `FWH_PORT` | empty, 9000 | The aGate. It seeds an empty gateway list only. |
| `POLL_INTERVAL`, `LOG_LEVEL` | 30, info | |
| `MQTT_ENABLED`, `MQTT_HOST`, `MQTT_PORT` | false, `host.docker.internal`, 1883 | Publishing to Home Assistant. |
| `METRICS_ENABLED`, `METRICS_RETENTION_DAYS` | true, 365 | Local history. |
| `FWH_CLOUD_EMAIL`, `FWH_CLOUD_PASSWORD`, `FWH_CLOUD_GATEWAY` | empty | FranklinWH Cloud credentials, for Reserve SoC. You can set them over the API instead ([step 3](#the-cloud-api-optional)). |
| `MODBUS_BRIDGE_URL`, `MODBUS_HOST`, `FWHAI_URL` | empty | Providers for `POST /api/dispatch`. |

The compose file maps 8101 and 8102. `HTTPS_PORT` changes the HTTPS port (`0` turns it off,
and Security needs it on). Any other setting in `config.py` can be added under
`environment:` the same way, by its name in capitals.

**Not run on the mock:** Docker was not used for this page. `ADMIN_USERNAME` and
`ADMIN_PASSWORD` were, with a pip install; the log said:

```text
WARNING franklinwh_direct_connect_bridge.auth: Security: first admin 'admin' created from ADMIN_USERNAME/ADMIN_PASSWORD.
```

### pip

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install "franklinwh-direct-connect-bridge[cloud]"
franklinwh-direct-connect-bridge setup
franklinwh-direct-connect-bridge run
```

`setup` (or the short `fwh-dcb setup`) asks four questions, with the bridge stopped: the
aGate's address, the ports, Security on or off, and the first admin. It saves the address
and ports in `data/bridge.env`; the password goes only into the bridge's accounts.
Environment variables win over that file. Run on the mock, pressing Enter for the address
and choosing a generated password (trimmed):

```text
Step 1 of 4: the aGate
   aGate address (IP or hostname) [none]:
Step 2 of 4: ports
   Web port (HTTP) [8101]:    HTTPS port, 0 = off [8102]:
Step 3 of 4: Security
   Ask to sign in? y/n [y]: y
Step 4 of 4: the admin account
   Choose the admin's username and password now? y/n [n]: y
   Admin username [admin]: admin
   Admin password (Enter = generate one):
   Admin made. Username: admin  Password: <shown once>  (shown once; change it under Settings → Admin → Security)

Setup saved 2026-12-11 13:23 AEDT
  aGate:     not set (add it in the web UI)
  Open:      https://localhost:8102 (once the bridge is running)
  Security:  on: sign in

Start the bridge now? y/n [y]: n
```

`ADMIN_USERNAME` and `ADMIN_PASSWORD` work for pip as for Docker, instead of `setup`.

---

## 2. The first admin, an api account and a token

Accounts and tokens are admin-only calls. Sign in as the admin once, make an **api**
account and a token for it, and use the token from then on. What the roles may do is in
[API access](../guide/security/api-access.md#the-api-role).

### On the Home Assistant add-on

The add-on has no admin until you make one. Two ways:

- In the sidebar panel, once: **Settings → Admin → Security → Accounts** (this is the web
  UI).
- In the add-on container's shell, `franklinwh-direct-connect-bridge reset-password <name>`.
  A name that doesn't exist yet is made an admin, and its password is printed once
  ([The first admin](../guide/security/sign-in-by-install.md#the-first-admin)).

The command was run on the mock's pip install (not on the add-on):

```text
$ franklinwh-direct-connect-bridge reset-password apiadmin
apiadmin: new password <shown once>
(shown once; sign in and change it)
```

### Sign in

Sign in on the **HTTPS** port. The answer sets a session cookie; keep it with `-c`:

```bash
export BRIDGE=https://bridge.example:8102
curl -s -k -c cookies.txt -H 'content-type: application/json' \
     -d '{"username":"admin","password":"<password>"}' "$BRIDGE/api/auth/login"
```

```json
{"user":{"id":1,"username":"admin","role":"admin","enabled":true,"expires_at":null,"expired":false,"locked":false,"created_at":1796955639.08,"last_login":1796955667.49,"has_password":true,"two_step":"password"},"two_step_setup":false}
```

A wrong password is **401** `{"detail":"wrong username or password"}`. Five failures in 15
minutes lock the account for 60 seconds. An admin with two-step sign-in gets
`{"code_required": true}` first: send the same request again with `"code"`.

`-k` skips the certificate check for this one call. Now download the bridge's certificate,
so later calls check it with `--cacert`:

```bash
curl -s -k -b cookies.txt -o franklinwh-bridge.crt "$BRIDGE/api/security/certificate"
export CA=franklinwh-bridge.crt
```

The self-signed certificate names the machine the bridge runs on, `localhost` and its
addresses. Call the bridge by one of those names, or use
[your own certificate](../guide/security/tls-and-certificates.md).

### Make an api account

```bash
curl -s --cacert "$CA" -b cookies.txt -H 'content-type: application/json' \
     -d '{"username":"ha-rest","role":"api"}' "$BRIDGE/api/security/users"
```

```json
{"id":2,"username":"ha-rest","role":"api","enabled":true,"expires_at":null,"expired":false,"locked":false,"created_at":1796955667.53,"last_login":null,"has_password":false,"two_step":"password"}
```

An api account has no password. One sent with it is ignored: the run sent one, and the
answer still said `"has_password": false`. The roles are `admin`, `user`, `viewer` and
`api`; `GET /api/security/users` lists the accounts.

### Make a token

`days` is 30, 90 or 365. The token is in this answer **only**; the bridge keeps a hash and
the last four characters (`hint`):

```bash
curl -s --cacert "$CA" -b cookies.txt -H 'content-type: application/json' \
     -d '{"user_id":2,"name":"Headless script","days":90}' "$BRIDGE/api/security/tokens"
```

```json
{"token":"fwhdc_…","id":1,"user_id":2,"username":"ha-rest","role":"api","name":"Headless script","hint":"<last 4>","created_at":1796955667.56,"expires_at":1804731667.56,"expired":false,"last_used":null}
```

Another number of days is **422** `{"detail":"a token lasts 30, 90, 365 days"}`.
`GET /api/security/tokens` lists them, with `last_used`; `DELETE /api/security/tokens/{id}`
revokes one at once (`{"ok":true}`).

### Use the token

Send it as `Authorization: Bearer`, on the **HTTPS port** only. Port 8101 ignores tokens
and redirects, and a token sent there travels in clear.

```bash
export TOKEN=fwhdc_…
curl -s --cacert "$CA" -H "Authorization: Bearer $TOKEN" "$BRIDGE/api/auth/me"
```

```json
{"security_enabled":true,"principal":{"username":"ha-rest","role":"api","via":"token"}}
```

| Request | Answer (all observed) |
|---|---|
| No credentials | **401** `{"detail":"Sign in first."}` |
| A wrong or revoked token | **401** `{"detail":"Invalid or expired API token."}` |
| An api token adding a gateway | **403** `{"detail":"Your role (api) can't do this."}` |

The steps below that change setup (gateways, the Cloud API, the Modbus client) are admin
calls: send them with the admin's cookie (`-b cookies.txt`), or with a token for an admin
account. The reads and battery commands work with the api token.

---

## 3. Add a gateway

### By address

```bash
curl -s --cacert "$CA" -b cookies.txt -H 'content-type: application/json' \
     -d '{"label":"Home","host":"192.0.2.10"}' "$BRIDGE/api/gateways"
```

**Not run on the mock:** it adds a real gateway, which the bridge then polls. The fields
are `label`, `host`, `port` (9000), `enabled`, `publish_ha`, `description`, and
`is_mock` with `mock_units` for a mock. The first gateway becomes the default. Without
`host`, a real gateway is refused:

```json
{"detail":"a gateway needs a host (the aGate's IP address)"}
```

That was **422**. The mock used on this page was added the same way, with
`{"label":"Mock aGate","is_mock":true}`. The answer, **201**, is the gateway's row (trimmed):

```json
{"id":"<gateway-id>","label":"Mock aGate","host":"127.0.0.1:<port>","enabled":true,"is_mock":true,"publish_ha":false,"is_default":true,"model":"aGate (mock)","running":true,"poll_status":"unavailable"}
```

`poll_status` turns `ok` after the first poll. Keep the `id`: most calls take it as
`?gateway=<gateway-id>` (the aGate's serial works too).

### By scanning

`POST /api/gateways/scan` sweeps a subnet for the Direct Connect port and confirms each
answer with a real sign-in. It returns candidates; it adds nothing.
`GET /api/gateways/scan/default` says which subnet it sweeps if you don't give one.

```bash
curl -s --cacert "$CA" -b cookies.txt -H 'content-type: application/json' \
     -d '{"subnet":"192.0.2.0/24"}' "$BRIDGE/api/gateways/scan"
```

The run swept only the loopback address and the mock's port,
`{"subnet":"127.0.0.1/32","ports":"<port>"}`, so that nothing on the network was probed:

```json
{"subnet":"127.0.0.1/32","ports":[<port>],"count":1,"candidates":[{"host":"127.0.0.1","port":<port>,"confirmed":true,"serial":"<SERIAL>","already_added":true,"emulator":true}]}
```

Add each `confirmed` candidate with `POST /api/gateways`. `ports` is blank (9000) by
default. More than 1024 probes, or port 502 alone, is refused with **400**: the scan never
probes the Modbus TCP Server (aGate :502). Those two refusals were read from the code
(`api_gateway_scan()` in `app.py`), not sent.

### The Cloud API, optional

The FranklinWH Cloud account adds what the aGate can't do locally, Reserve SoC among them.
Save the credentials, then check them. Two ways:

```bash
# Check by signing in, and save only if that works
curl -s --cacert "$CA" -b cookies.txt -H 'content-type: application/json' \
     -d '{"email":"you@example.com","password":"<password>","gateway":"<SERIAL>"}' \
     "$BRIDGE/api/setup/cloud"

# Or save them without a check, then check
curl -s --cacert "$CA" -b cookies.txt -X PUT -H 'content-type: application/json' \
     -d '{"fwh_cloud_email":"you@example.com","fwh_cloud_password":"<password>","fwh_cloud_gateway":"<SERIAL>"}' \
     "$BRIDGE/api/settings"
curl -s --cacert "$CA" -b cookies.txt -X POST "$BRIDGE/api/cloud/validate"
```

**Not run on the mock:** both sign in to the real FranklinWH Cloud. The credentials are
never returned by the API. `fwh_cloud_gateway` must be one of your gateways' serials.
Three failed checks in a row stop further attempts (`"state":"locked"`), so a wrong
password can't lock the account; saving new credentials clears it.

`POST /api/cloud/validate` with no credentials saved, as run:

```json
{"state":"unconfigured","fail_count":0,"error":null,"checked_at":0.0,"age_s":null,"stale":false,"max_fails":3}
```

`state` is `valid` once the check passes. `GET /api/capabilities` says which cloud features
that turns on (`cloud.reserve_soc`, `cloud.tou_schedule`).

### The Modbus client (this bridge), optional

The Modbus client (this bridge) is the bridge's own connection to the Modbus TCP Server
(aGate :502). Battery Control's Force Charge, Force Discharge and Force Standby use it.
It starts **off** on a new install. Turning it on or off affects only this bridge, never
the aGate's Modbus TCP Server ([Control → Battery force](../guide/control.md#battery-force-two-paths-and-which-one-you-are-on)).

```bash
curl -s --cacert "$CA" -b cookies.txt -X PUT -H 'content-type: application/json' \
     -d '{"enabled":true}' "$BRIDGE/api/modbus?gateway=$GW"
```

```json
{"enabled":true,"resolved_host":"127.0.0.1","resolved_port":502,"unit_id":2,"unit_id_set":false,"host_override":"","port_override":null,"auto":true}
```

`host_override`, `port_override` and `unit_id` are optional; leave them out to use the
gateway's address on port 502. Then test it. This opens one connection to the Modbus TCP
Server (aGate :502) and reads the battery ratings:

```bash
curl -s --cacert "$CA" -b cookies.txt -X POST "$BRIDGE/api/modbus/test?gateway=$GW"
```

On the mock, which has no Modbus TCP Server, the bridge refuses without connecting:

```json
{"ok":false,"target":"127.0.0.1:502","reason":"a mock gateway has no Modbus TCP Server to reach","max_charge_w":null,"max_discharge_w":null}
```

**Not run on the mock:** a test against a real aGate, which answers with `"ok": true` and
`max_charge_w`, `max_discharge_w`.

---

## 4. Read

Every read works with the api token. Name the gateway on each call:
without it the answer is **400**, and an unknown id is **404**:

```json
{"detail":"gateway is required: pass ?gateway=<gateway id or aGate serial>"}
{"detail":"unknown gateway 'nope'"}
```

```bash
export GW=<gateway-id>
H="Authorization: Bearer $TOKEN"
```

### Gateways

```bash
curl -s --cacert "$CA" -H "$H" "$BRIDGE/api/gateways"
```

One row per gateway (trimmed):

```json
[{"id":"<gateway-id>","label":"Mock aGate","serial":"<SERIAL>","firmware":"V12R02B30D06","ok":true,"soc":88.0,"mode":"Self-Consumption","run_status_desc":"Charging","off_grid":false,"power":{"battery_w":-2257.2,"grid_w":-752.4,"solar_w":3786.8,"load_w":777.2},"enabled":true,"is_default":true,"poll_status":"ok"}]
```

`GET /api/site/status` adds the gateways up: `totals` of the power fields, and the site's
`soc`.

### Summary

`/api/summary` is the poller's cached copy of the last read (`"cached": true`), so it costs
the aGate nothing. It is up to one poll (30 s) old.

```bash
curl -s --cacert "$CA" -H "$H" "$BRIDGE/api/summary?gateway=$GW" | jq '.power'
```

```json
{"soc":88.0,"grid_w":-752.4,"solar_w":3786.8,"battery_w":-2257.2,"load_w":777.2,"kwh_sun":5.53,"kwh_load":9.06,"kwh_uti_in":0.18,"kwh_uti_out":0.0,"kwh_fhp_chg":2.49,"kwh_fhp_di":3.17,"kwh_gen":0,"generator_w":0.0,"mode":"Self-Consumption","run_status":1,"run_status_desc":"Charging","off_grid":false,"vpp":false,"grid_voltage_v":242.9,"grid_freq_hz":60.01,"grid_present":true}
```

(Trimmed.) The top-level keys are `host`, `ok`, `latency_ms`, `power`, `battery`,
`energy_today`, `mode`, `der_comms`, `circuits_on`, `grid_limits`, `relay_status`,
`firmware`, `capabilities` and more. The operating modes and their Reserve SoC are in
`mode`:

```json
{"current_id":85232,"modes":[{"name":"Time-of-Use","tariff":null,"reserved_soc":15,"workmode":1,"active":false},{"name":"Self-Consumption","tariff":null,"reserved_soc":5,"workmode":2,"active":true},{"name":"Emergency Backup","tariff":null,"reserved_soc":100,"workmode":3,"active":false}],"read_age_s":0}
```

In the run, a negative `battery_w` was the battery charging, and a negative `grid_w` was
export: solar 3786.8 W covered the home's 777.2 W, charged the battery with 2257.2 W and
exported 752.4 W.

### Live values

`/api/power` reads the aGate now, in its own session. Use `/api/summary` for anything
that polls.

```bash
curl -s --cacert "$CA" -H "$H" "$BRIDGE/api/power?gateway=$GW"
```

```json
{"opt":0,"result":0,"mode":85232,"name":"Self-Consumption","run_status":1,"p_uti":-573.1,"p_sun":3067.4,"p_gen":0.0,"p_fhp":-1719.2,"p_load":775.1,"soc":88.2,"t_amb":27.8,"kwh_sun":5.54,"kwh_load":9.07,"kwh_fhp_chg":2.49,"kwh_fhp_di":3.17,"kwh_uti_out":0.0,"kwh_uti_in":0.18,"kwh_gen":0}
```

`GET /api/battery?gateway=…&id=1` is one aPower's full battery view, also a live read (not
run for this page).
`GET /api/health?gateway=…` checks the aGate's Direct Connect port:

```json
{"host":"127.0.0.1:<port>","ping":false,"sendmqtt_9000":true,"latency_ms":0.4,"modbus_502":null,"sunsMdEn":null,"ok":true}
```

`modbus_502` is the last real result of the Modbus client (this bridge); `null` means none
was made. The health check never connects to the Modbus TCP Server (aGate :502).

### History and metrics

The bridge records every poll in its own database. `/api/metrics` returns the power
history. `range` is one of `live` (15 minutes), `30m`, `1h`, `2h`, `4h`, `6h` (the default),
`8h`, `12h`, `18h`, `24h`, `3d`, `5d`, `7d` and `30d`; or give `start` and `end` in epoch
seconds:

```bash
curl -s --cacert "$CA" -H "$H" "$BRIDGE/api/metrics?gateway=$GW&range=1h"
```

```json
{"enabled":true,"range":"1h","start":1796952106,"end":1796955706,"bucket_s":60,"count":1,"series":[{"ts":1796955660,"soc":88.0,"grid_w":-752,"solar_w":3787,"battery_w":-2257,"load_w":777,"generator_w":0}],"first_ts":1796955680}
```

Energy per slot, in kWh: give the slot boundaries in `edges` (2 to 400 times, epoch
seconds, increasing). A slot with no samples is `null`, not 0:

```bash
curl -s --cacert "$CA" -H "$H" \
     "$BRIDGE/api/metrics/energy?gateway=$GW&edges=1796948595,1796952195,1796955795"
```

```json
{"unit":"kWh","starts":[1796948595,1796952195],"series":{"home":[null,0.027],"solar":[null,0.118],"battery_discharge":[null,0.0],"battery_charge":[null,0.068],"grid_import":[null,0.0],"grid_export":[null,0.023]},"soc":[null,88.4],"coverage":0.017,"first_ts":1796955680}
```

Bad `edges` is **400** `{"detail":"edges: 2 to 400 increasing times"}`. The amounts are
summed from the power samples, so they are an estimate, not a meter. `GET /api/energy/flow`
gives the same as Energy Flow, and `GET /api/metrics/info` the store's size and retention.

---

## 5. Control

Battery commands work with the api token: operating mode, off-grid, Reserve SoC and the
forces. Smart circuits and the cloud-shaped off-grid route are admin-only.
[Write safety](rest-api.md#write-safety) lists what asks for `confirm`, and
[Write outcomes](rest-api.md#write-outcomes) what `ok`, `confirmed` and `detail` mean.

### Confirm (HTTP 428)

A write that changes the gateway is refused with **428** until you send `"confirm": true`.
This is on purpose, so a script that sends one by mistake does nothing:

```bash
curl -s --cacert "$CA" -H "$H" -H 'content-type: application/json' \
     -d '{"mode":"Time-of-Use"}' "$BRIDGE/api/mode?gateway=$GW"
```

```text
HTTP 428  {"detail":"'set operating mode' changes the physical gateway — re-send with confirm=true."}
```

### Operating mode

```bash
curl -s --cacert "$CA" -H "$H" -H 'content-type: application/json' \
     -d '{"mode":"Time-of-Use","confirm":true}' "$BRIDGE/api/mode?gateway=$GW"
```

```text
HTTP 200  {"ok":true,"result":0,"current_id_before":85232,"current_id_after":29287,"confirmed":true,"detail":"Done: the aGate reads back the new value."}
```

`mode` takes the name or an alias (`tou`, `self`, `backup`). Asking for the mode it is
already in gives `"confirmed": null`:

```text
HTTP 200  {"ok":true,"result":0,"current_id_before":29287,"current_id_after":29287,"confirmed":null,"detail":"Sent; the mode reads back unchanged (it may already have been in that mode)."}
```

A mode the gateway doesn't have is refused, with the modes it has:

```text
HTTP 422  {"detail":"unknown mode 'Turbo'; available: ['Self-Consumption', 'Time-of-Use', 'Emergency Backup']"}
```

<span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.94</span>
This is a **422**: the value was wrong, nothing was written, and no "Command refused" alert
is raised (#1170). Up to 0.5.93 it was a 502 with that alert. A **502** now always means the
aGate didn't answer; a script should treat both as "not done".

The summary shows the new mode after the next poll.

### Reserve SoC (Cloud API)

The aGate accepts a local Reserve SoC write and discards it, so the bridge sends it
through the FranklinWH Cloud. `mode` is `self`, `tou`, `backup` or `sed`; there is no
`confirm`.

```bash
curl -s --cacert "$CA" -H "$H" -H 'content-type: application/json' \
     -d '{"mode":"self","soc":20}' "$BRIDGE/api/cloud/reserve?gateway=$GW"
```

**Not run on the mock with a Cloud account:** the write goes to the real FranklinWH Cloud.
When it is accepted, the bridge reads the reserve back from the aGate and answers with
`requested_soc`, `reads`, `confirmed` and a `note`. Without a Cloud account, as run:

```text
HTTP 503  {"detail":"Cloud not connected — no cloud credentials are configured."}
```

### Battery force, through the Modbus client (this bridge)

Force Charge, Force Discharge and Force Standby go through the Modbus client (this
bridge), which must be on ([step 3](#the-modbus-client-this-bridge-optional)). A command
is two kinds of call to `POST /api/battery/command`: first set its values, then run it.
There is no `confirm`.

| `slug` | `value` |
|---|---|
| `battery_command_power` | Watts |
| `battery_command_power_pct` | Percent of the rating (the last of these two you set wins) |
| `battery_command_duration` | Seconds; 0 = no limit |
| `battery_command_target_soc` | Stop at this SoC; 0 = none |
| `battery_command` | `Force Charge`, `Force Discharge`, `Force Standby` or `Release`: runs it |

```bash
api() { curl -s --cacert "$CA" -H "$H" -H 'content-type: application/json' -d "$1" \
          "$BRIDGE/api/battery/command?gateway=$GW"; echo; }
api '{"slug":"battery_command_power","value":"3000"}'
api '{"slug":"battery_command_duration","value":"1800"}'
api '{"slug":"battery_command","value":"Force Charge"}'
```

```json
{"ok":true,"result":"power set"}
{"ok":true,"result":"duration set"}
{"ok":false,"result":"a mock gateway has no Modbus TCP Server to reach","state":"not_configured","hint":"Set the gateway host, and switch the Modbus client on in Settings → Integrations."}
```

**Not run on the mock:** a force on a real aGate. The mock has no Modbus TCP Server, so
the bridge refused without connecting. Add `&dry=1` to work out the write without sending
it; on the mock it gave the same refusal. With the Modbus client off, the refusal is:

```json
{"ok":false,"result":"This bridge's Modbus client is off (Settings → Integrations → Modbus client); the aGate's Modbus TCP Server is not affected","state":"not_configured","hint":"Set the gateway host, and switch the Modbus client on in Settings → Integrations."}
```

A refusal is **HTTP 200** with `"ok": false`: check `ok`, not the status code. An unknown
slug is **422**. `GET /api/battery/command?gateway=…` shows the values set, what is
running (`active`, `remaining_s`), and whether a force is possible now (`available`,
`state`, `reason`). `Release` ends a force.

`POST /api/dispatch` is a different route: it hands the force to an installed Modbus
Bridge (`modbus_bridge_url`), not to this bridge's Modbus client. With none set up, as run
(even with the Modbus client on):

```text
HTTP 503  {"detail":"no dispatch provider — configure modbus_bridge_url (an installed Modbus Bridge) or the franklinwh-modbus library + modbus_host"}
```

### Off-grid

Off-grid takes `on`, `soc` (the SoC at which it reconnects, default 5) and `confirm`:

```bash
curl -s --cacert "$CA" -H "$H" -H 'content-type: application/json' \
     -d '{"on":true,"soc":20,"confirm":true}' "$BRIDGE/api/offgrid?gateway=$GW"
curl -s --cacert "$CA" -H "$H" -H 'content-type: application/json' \
     -d '{"on":false,"confirm":true}' "$BRIDGE/api/offgrid?gateway=$GW"
```

```json
{"ok":true,"result":0}
{"ok":true,"result":0}
```

Without `confirm`, **428** as above. The answer has no `confirmed`: read
`GET /api/offgrid/status` or the summary's `off_grid` afterwards. On the mock,
`/api/offgrid/status` still listed no off-grid gateway straight after the write.

### Smart circuits

```bash
curl -s --cacert "$CA" -H "$H" "$BRIDGE/api/circuits?gateway=$GW"          # read: any role
curl -s --cacert "$CA" -b cookies.txt -H 'content-type: application/json' \
     -d '{"on":false}' "$BRIDGE/api/circuits/2/power?gateway=$GW"          # switch: admin
```

```json
{"ok":true,"result":0,"circuit":2,"requested":0,"before":1,"after":0,"confirmed":true,"detail":"Done: the aGate reads back the new value."}
```

Switching a circuit is admin-only: the api token got **403** `"Your role (api) can't do
this."`. Circuit 4 was **422** `{"detail":"circuit must be 1, 2 or 3 (got 4)"}`. The read
lists each circuit's `name`, `on`, `watts` and whether it is `present`.

---

## 6. The cloud-shaped endpoints

The `/api/cloud/…` reads below answer in the shapes the FranklinWH Cloud API uses, so a
tool written for the Cloud API can read the bridge instead. **They read the aGate locally,
and need no Cloud account**: each was run on the mock with no credentials.

| Endpoint | Cloud shape |
|---|---|
| `GET /api/cloud/stats` | `{current, totals, is_stale}`: power, energy and SoC |
| `GET /api/cloud/mode` | The active mode (or `?requestedMode=1/2/3`) |
| `GET /api/cloud/reserves` | Each mode's Reserve SoC |
| `GET /api/cloud/tou` | The mode list envelope `{code, message, result}` |
| `GET /api/cloud/smart-circuits` | `{"1": {...}, "2": {...}, "3": {...}}` |
| `GET /api/cloud/power-info`, `/device-info`, `/network`, `/runtime` | Relays, device, network interfaces, run status |

```bash
curl -s --cacert "$CA" -H "$H" "$BRIDGE/api/cloud/reserves?gateway=$GW"
```

```json
[{"workMode":2,"name":"Self-Consumption","soc":5,"minSoc":0,"maxSoc":0,"editSocFlag":0,"active":false},{"workMode":1,"name":"Time-of-Use","soc":15,"minSoc":0,"maxSoc":0,"editSocFlag":0,"active":true},{"workMode":3,"name":"Emergency Backup","soc":100,"minSoc":0,"maxSoc":100,"editSocFlag":0,"active":false}]
```

```bash
curl -s --cacert "$CA" -H "$H" "$BRIDGE/api/cloud/mode?gateway=$GW"
```

```json
{"currendId":29287,"workMode":1,"modeName":"Time-of-Use","name":"Time-of-Use","tariffName":null,"soc":15,"minSoc":0,"maxSoc":0,"run_status":1,"run_desc":"Charging","electricityType":0,"offgridState":null,"deviceStatus":1,"valid":"1","unreadMsgCount":0,"alarmsCount":0,"currentAlarmVOList":null,"report_type":"","editSocFlag":0,"touAlertMessage":"","touSendStatus":""}
```

(`currendId` is spelled as the Cloud API spells it.)

The cloud-shaped **writes** also act locally, on the aGate:

- `POST /api/cloud/set-mode` (battery role, `confirm`): `requestedOperatingMode` is the
  cloud workMode (1 Time-of-Use, 2 Self-Consumption, 3 Emergency Backup) or a name.
  What only the Cloud can do is listed, not applied:

    ```bash
    curl -s --cacert "$CA" -H "$H" -H 'content-type: application/json' \
         -d '{"requestedOperatingMode":2,"requestedSOC":30,"confirm":true}' \
         "$BRIDGE/api/cloud/set-mode?gateway=$GW"
    ```

    ```json
    {"ok":true,"result":0,"current_id_before":29287,"current_id_after":85232,"confirmed":true,"detail":"Done: the aGate reads back the new value.","not_applied_locally":["requestedSOC"],"note":"Reserve SoC is cloud-owned (the local API silently discards it); backup-forever / next-mode / duration are cloud-only — set these via the Cloud API. The operating-mode switch above was applied locally."}
    ```

    For the Reserve SoC, use `POST /api/cloud/reserve` ([step 5](#reserve-soc-cloud-api)).

- `POST /api/cloud/grid-status` (admin, `confirm`): `status` is `NORMAL`, `DOWN` or `OFF`
  (or 0, 1, 2); anything but `NORMAL` goes off-grid. Run with `NORMAL`:

    ```json
    {"ok":true,"result":0,"confirmed":null,"detail":"Sent; the aGate switches over in a minute or two."}
    ```

    `"SIDEWAYS"` was **422** `{"detail":"unknown grid status 'SIDEWAYS'; expected NORMAL/DOWN/OFF (or 0/1/2)"}`.

- `POST /api/cloud/smart-circuit/state` (admin): `{"circuit": 1, "turn_on": false}`, the
  same write as `/api/circuits/{n}/power`.

The routes that do need the Cloud account are `POST /api/cloud/reserve`,
`POST /api/cloud/validate`, the TOU schedule (`/api/cloud/tou/schedule…`,
`/api/cloud/tou/tariff…`) and `GET /api/analytics/cloud`. They are listed in the
[endpoint reference](api-endpoints.md); none was run for this page.

---

## 7. One complete script

Both scripts find the default gateway, print its summary and, given a mode, set it. They
send the mode without `confirm` first, to show the **428**, then with it: in your own
script, send `"confirm": true` only for a change you mean.

### curl

Needs `curl` and `jq`.

```sh
#!/bin/sh
# Read the bridge and change the operating mode, with an API token (curl and jq).
#   BRIDGE=https://bridge.example:8102 TOKEN=fwhdc_... CA=franklinwh-bridge.crt \
#     sh fwh_headless.sh [mode]
set -eu
: "${CA:=franklinwh-bridge.crt}"

api() {   # api METHOD PATH [JSON]: prints the body, then "HTTP <code>" on its own line
  curl -s --cacert "$CA" -H "Authorization: Bearer $TOKEN" \
       -H 'content-type: application/json' -X "$1" ${3:+-d "$3"} \
       -w '\nHTTP %{http_code}\n' "$BRIDGE$2"
}

GW=$(api GET /api/gateways | sed '$d' | jq -r '.[] | select(.is_default) | .id')
echo "Gateway: $GW"

api GET "/api/summary?gateway=$GW" | sed '$d' \
  | jq -c '.power | {soc, solar_w, battery_w, grid_w, load_w, mode}'

if [ $# -gt 0 ]; then
  api POST "/api/mode?gateway=$GW" "{\"mode\":\"$1\"}"
  api POST "/api/mode?gateway=$GW" "{\"mode\":\"$1\",\"confirm\":true}"
fi
```

Run as `sh fwh_headless.sh "Emergency Backup"`:

```text
Gateway: <gateway-id>
{"soc":88.4,"solar_w":3095.7,"battery_w":-1714.3,"grid_w":-571.5,"load_w":809.9,"mode":"Self-Consumption"}
{"detail":"'set operating mode' changes the physical gateway — re-send with confirm=true."}
HTTP 428
{"ok":true,"result":0,"current_id_before":85232,"current_id_after":47522,"confirmed":true,"detail":"Done: the aGate reads back the new value."}
HTTP 200
```

### Python

Standard library only.

```python
"""Read the bridge and change the operating mode, with an API token (standard library only).

    BRIDGE=https://bridge.example:8102 BRIDGE_TOKEN=fwhdc_... BRIDGE_CA=franklinwh-bridge.crt \
        python fwh_headless.py                      # read only
    ... python fwh_headless.py Self-Consumption     # and set the operating mode
"""
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

BRIDGE = os.environ["BRIDGE"].rstrip("/")
TOKEN = os.environ["BRIDGE_TOKEN"]
CTX = ssl.create_default_context(cafile=os.environ.get("BRIDGE_CA", "franklinwh-bridge.crt"))


def call(method, path, body=None, **query):
    """One request. Returns (HTTP status, JSON body); never raises on an HTTP error."""
    url = BRIDGE + path + ("?" + urllib.parse.urlencode(query) if query else "")
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, context=CTX, timeout=60) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


status, gateways = call("GET", "/api/gateways")
if status != 200:
    sys.exit(f"HTTP {status}: {gateways.get('detail')}")
gw = next(g for g in gateways if g["is_default"])
print(f"Gateway {gw['label']} ({gw['id']}), polling: {gw['poll_status']}")

_, s = call("GET", "/api/summary", gateway=gw["id"])
p = s["power"]
print(f"SoC {p['soc']} %  solar {p['solar_w']} W  battery {p['battery_w']} W  "
      f"grid {p['grid_w']} W  home {p['load_w']} W  mode {p['mode']}")

if len(sys.argv) > 1:
    mode = sys.argv[1]
    status, out = call("POST", "/api/mode", {"mode": mode}, gateway=gw["id"])
    if status == 428:                      # the bridge asks for confirm: send it again
        print(f"HTTP 428: {out['detail']}")
        status, out = call("POST", "/api/mode", {"mode": mode, "confirm": True},
                           gateway=gw["id"])
    if status != 200 or not out.get("ok"):
        sys.exit(f"Not set (HTTP {status}): {out.get('detail') or out}")
    print(f"HTTP {status}: confirmed={out['confirmed']}  {out['detail']}")
```

Run three times: with `Self-Consumption`, with a mode that doesn't exist, and with a wrong
token:

```text
$ python fwh_headless.py Self-Consumption
Gateway Mock aGate (<gateway-id>), polling: ok
SoC 88.4 %  solar 3095.7 W  battery -1714.3 W  grid -571.5 W  home 809.9 W  mode Self-Consumption
HTTP 428: 'set operating mode' changes the physical gateway — re-send with confirm=true.
HTTP 200: confirmed=True  Done: the aGate reads back the new value.

$ python fwh_headless.py Turbo
...
Not set (HTTP 502): unknown mode 'Turbo'; available: ['Self-Consumption', 'Time-of-Use', 'Emergency Backup']

$ BRIDGE_TOKEN=fwhdc_wrong python fwh_headless.py
HTTP 401: Invalid or expired API token.
```

The first run printed `mode Self-Consumption` although the curl script had just set
Emergency Backup: the summary is the last poll's, and the next poll had not run yet.

---

## 8. The same calls from Home Assistant

From Home Assistant, call the add-on by its **internal hostname**, shown on the add-on's
**Info** page (for example `4a12892f-franklinwh-local-bridge`). A Docker or pip install
uses its own address. Most values are already Home Assistant entities over MQTT
([Home Assistant entities](../guide/ha-entities.md)); a REST sensor is for anything else.

With Security on, use port **8102** and a token. Keep the header in `secrets.yaml`:

```yaml
# secrets.yaml
fwh_bridge_auth: "Bearer fwhdc_…"
```

```yaml
# configuration.yaml
rest:
  - resource: "https://<addon-hostname>:8102/api/summary?gateway=<gateway-id>"
    headers:
      Authorization: !secret fwh_bridge_auth
    # The self-signed certificate can't be given to Home Assistant's REST integration;
    # with your own certificate, leave verify_ssl on.
    verify_ssl: false
    scan_interval: 30
    sensor:
      - name: "FWH Battery SoC"
        value_template: "{{ value_json.power.soc }}"
        unit_of_measurement: "%"
        device_class: battery
      - name: "FWH Operating Mode"
        value_template: "{{ value_json.power.mode }}"

rest_command:
  fwh_set_mode:                 # data: mode: "Self-Consumption"
    url: "https://<addon-hostname>:8102/api/mode?gateway=<gateway-id>"
    method: POST
    headers:
      Authorization: !secret fwh_bridge_auth
    content_type: "application/json"
    payload: '{"mode": "{{ mode }}", "confirm": true}'
    verify_ssl: false
  fwh_force_release:
    url: "https://<addon-hostname>:8102/api/battery/command?gateway=<gateway-id>"
    method: POST
    headers:
      Authorization: !secret fwh_bridge_auth
    content_type: "application/json"
    payload: '{"slug": "battery_command", "value": "Release"}'
    verify_ssl: false
```

Call it from an automation or script:

```yaml
action: rest_command.fwh_set_mode
data:
  mode: "Self-Consumption"
```

With Security off, use `http://<addon-hostname>:8101` and leave out `headers` and
`verify_ssl`. A `rest_command` that edits schedules needs a token for a **user** or
**admin** account
([Scheduler → Using schedules from Home Assistant](../guide/scheduler/index.md#using-schedules-from-home-assistant)).

**Not run on the mock:** no Home Assistant was used for this page. The request each one
sends is the same as the curl calls above, which were run. The `rest` and `rest_command`
options are Home Assistant's; their names were not checked against a running Home
Assistant here. A `rest_command` with `"confirm": true` changes the mode every time it is
called, with no prompt.

---

## Summary of what was run

| Section | Run on the mock | Not run, and why |
|---|---|---|
| 1. Install | pip `setup` and `run`; `ADMIN_USERNAME`/`ADMIN_PASSWORD`; the 307 redirect; `/api/live` | The add-on and Docker: not installed for this page |
| 2. Accounts and tokens | Sign-in, the certificate, an api account, a token, its use and revocation, `reset-password` | `reset-password` inside the add-on |
| 3. Gateways, Cloud, Modbus client | Adding a mock; a scan of the loopback address; `cloud/validate` with no account; the Modbus client switch and test (refused on the mock) | Adding a real gateway; a network scan; saving and checking Cloud credentials (real Cloud); a Modbus client test on a real aGate |
| 4. Read | All of it | — |
| 5. Control | Mode, off-grid, smart circuits, 428s and refusals; Reserve SoC without an account; a force (refused on the mock) | Reserve SoC with an account (real Cloud); a force on a real aGate (no Modbus TCP Server on the mock) |
| 6. Cloud-shaped | The reads, `set-mode`, `grid-status` | The routes that need a Cloud account |
| 7. Scripts | Both, as shown | — |
| 8. Home Assistant | — | No Home Assistant was contacted |
