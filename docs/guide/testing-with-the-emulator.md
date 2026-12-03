# Testing with the Gateway Emulator

[Back to the guide index](index.md)

The [FranklinWH Gateway Emulator](https://github.com/david2069/franklinwh-gateway-emulator)
pretends to be one or more aGates. It answers Direct Connect and Modbus TCP like an aGate,
and it can also serve a simulated FranklinWH cloud. This page connects a **test** bridge to
it, so you can try schedules, force dispatch and several gateways without touching a real
battery.

!!! warning "Use a separate test bridge"
    Never point your everyday bridge at the emulator. It would mix emulated readings into your
    history and Home Assistant. Run a second bridge with its own ports and its own data
    folder, as below, and throw it away afterwards.

!!! note "What an emulator run proves"
    The emulator copies what has been seen on real aGates where that is known, and guesses
    the rest. A result on the emulator is not proof that a real aGate behaves the same way.
    The emulator's [What is emulated](https://github.com/david2069/franklinwh-gateway-emulator/blob/main/docs/emulated.md)
    page lists what it copies and what it guesses.

**Checked on 2026-12-03** with emulator 0.3.3 (the newest on PyPI) and bridge 0.5.65, on
macOS, all on one machine. Each section says what was run and what was not. On 2026-12-04
the page was read again against bridge 0.5.70 (the labels and the cloud warning); the runs
were not repeated.

---

## Which port is which

| Service | Emulator default | Used on this page | A real aGate |
|---|---|---|---|
| Direct Connect | a free port, or the fleet file's `directconnect: {port}` | `9020`, `9021` | `9000` |
| Modbus TCP Server | the fleet file's `modbus: {port}`, or `--port` | `5020`, `5021` | `502` |
| Emulator web UI and control API | `8502` | `8502` | — |
| Simulated FranklinWH cloud (Cloud API) | off; on with `--cloud-port` | `8503` | — |
| Test bridge (HTTP, HTTPS) | `8101`, `8102` | `18701`, `18702` | — |

**Direct Connect on 9000 or 9020?** Every real aGate listens on 9000. The Gateway Emulator
is the official emulator, so it may use 9000 too. Use 9000 only when the emulator has an
address of its own and you want to test the bridge's defaults, such as a plain search with
an empty **Ports** box. Use 9020 and up everywhere else: it never clashes with a real aGate,
and the bridge keeps the port with the gateway. The bridge labels every emulated gateway
**Emulator**: any port but 9000, or a serial that starts with `MOCK`, as the emulator's do.

The Direct Connect library's own `emulate` mode, and the bridge's built-in mock gateways,
must not use 9000.

---

## 1. Install and start the emulator

The emulator needs Python 3.10 or later. (On a Mac, the system `python3` may be 3.9; use a
newer one, such as `python3.12` from Homebrew.)

```bash
mkdir emulator && cd emulator
python3 -m venv .venv
.venv/bin/pip install franklinwh-gateway-emulator
```

Describe the gateways in a fleet file. This one has two aGates, one in the US
(split phase) and one in Australia, each with its own Direct Connect and Modbus TCP port.
Save it as `test-fleet.yaml`:

```yaml
defaults:
  host: 127.0.0.1       # this machine only
  setup: in-service     # Modbus TCP Server on from the start
gateways:
  - id: home
    seed: 7
    ac_type: 1          # US split phase
    location: {latitude: 33.45, longitude: -112.07, timezone: America/Phoenix}
    directconnect: {port: 9020}
    modbus: {port: 5020}
  - id: shed
    seed: 42            # single phase (AU)
    directconnect: {port: 9021}
    modbus: {port: 5021}
```

Check it, then start it with the web UI and the simulated cloud:

```bash
.venv/bin/franklinwh-emulator validate test-fleet.yaml
.venv/bin/franklinwh-emulator ui test-fleet.yaml --port 8502 --cloud-port 8503
```

The first lines it prints list each gateway's serial and ports:

```text
home: Modbus TCP on 127.0.0.1:5020  serial=MOCK00073B1612DD272D  profile=agate-v12r02b60d00-candidate ...
home: Direct Connect on 127.0.0.1:9020  dc_max_connections=None
shed: Modbus TCP on 127.0.0.1:5021  serial=MOCK004232D1026706D7  ...
shed: Direct Connect on 127.0.0.1:9021  dc_max_connections=None
UI on http://127.0.0.1:8502/
FranklinWH Cloud API on http://127.0.0.1:8503/  account=owner@example.com ...
```

Leave it running. The emulator's web UI is at `http://127.0.0.1:8502/`.

For one gateway without a fleet file:

```bash
.venv/bin/franklinwh-emulator serve --port 5020 --dc-port 9020 --setup in-service
```

**Modbus TCP starts off on a factory aGate, and on the emulator too.** Without
`setup: in-service` (or `--setup in-service`), the emulator serves only Direct Connect until
something turns its Modbus TCP Server on. That is what a new aGate does. The emulator's own
[Getting started](https://github.com/david2069/franklinwh-gateway-emulator/blob/main/docs/getting-started.md)
and [Configuration](https://github.com/david2069/franklinwh-gateway-emulator/blob/main/docs/configuration.md)
pages cover the rest.

*Verified:* install from PyPI, `validate`, `ui` with two gateways and the Cloud API. (The
check used ports 9320, 9321, 5320 and 5321, because 9020 was in use on that machine.)

---

## 2. Start a test bridge

Give the test bridge a folder of its own. With a Python install, the bridge keeps its data
in `./data` under the folder it is started from, so a new folder means a new, empty bridge.

```bash
mkdir bridge-test && cd bridge-test
python3 -m venv .venv
.venv/bin/pip install "franklinwh-direct-connect-bridge[cloud]"
```

Start it on ports that don't clash with a bridge you already run, with MQTT off and no
gateway set:

```bash
HTTP_HOST=127.0.0.1 HTTP_PORT=18701 HTTPS_PORT=18702 \
ADMIN_USERNAME=admin ADMIN_PASSWORD='choose-a-password' \
MQTT_ENABLED=false \
.venv/bin/fwh-dcb run
```

`fwh-dcb` is the short name from 0.5.65; before that, use `franklinwh-direct-connect-bridge
run`. Leave `FWH_HOST` and `FWH_HOSTS` unset, so the setup wizard opens and nothing else is
added. Make sure they aren't set in your shell.

| Setting | Why |
|---|---|
| `HTTP_PORT`, `HTTPS_PORT` | Keep clear of your everyday bridge (8101, 8102). |
| `HTTP_HOST=127.0.0.1` | Only this machine can open the test bridge. |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | The first admin, made on the first start. |
| `MQTT_ENABLED=false` | An emulated gateway publishes to Home Assistant like a real one. Keep it out of your Home Assistant. |

**In a container,** give it its own data volume (a new `./data`) and the same settings.
Inside a container, `127.0.0.1` is the container itself: reach the emulator at the host's
address instead, such as `host.docker.internal` on Docker Desktop, and start the emulator on
an address the container can reach (see [Troubleshooting](#troubleshooting)). *Not verified
here.*

### Sign in and run the wizard

Open `https://127.0.0.1:18702/`. The browser warns once about the bridge's own certificate.
Sign in with the admin account, read and accept the disclaimer, and the setup wizard opens.

!!! warning "The Find step searches straight away"
    When the wizard reaches **Find it**, it searches this machine's network for aGates on
    9000 at once, before you can change anything. On a network with a real aGate, that
    search finds it and logs in to it, and **Add** next to it would add your real aGate to
    the test bridge. Don't add it. If you'd rather it isn't contacted at all, choose
    **I'll set it up myself** and add the emulator from Settings instead
    ([below](#add-it-from-settings-gateways)).

1. **Connect my FranklinWH aGate**.
2. **How much hardware**: two aGates for the fleet above. **Continue**.
3. **Where the site is**: **Continue**.
4. **Find it**: in **Subnet(s) to search**, type `127.0.0.1` (the emulator's address). In
   **Ports**, type `9020` or a range such as `9020-9030`. Select **Search**. Each emulated
   gateway is listed once, with its port and an **Emulator** label.

    ![The wizard's Find step: two emulated gateways found on 127.0.0.1](../images/emulator/01-wizard-search.png)

5. Select **Add** next to the first one. **Add by address** takes the address with its
   port, such as `127.0.0.1:9020`.
6. **FranklinWH app account**: **Skip for now**. See [the simulated cloud](#4-the-simulated-franklinwh-cloud)
   for why.
7. Finish the wizard, or close it.

The Dashboard now shows the emulated gateway live: state of charge, mode, power flow.

### Add it from Settings → Gateways

**Settings → Gateways → + Add Gateway** has the same two ways in:

- **Discover gateways**: type `127.0.0.1` in the subnet box and `9020-9030` in the ports box.
  An emulator you have already added shows **Added**.
- **Add a gateway manually**: a name, the host and the port.

![Settings → Gateways: two emulated gateways, found with Discover, both live](../images/emulator/02-settings-gateways.png)

!!! warning "Several emulated gateways on one address"
    Type the second and later gateways on the same address as `address:port` in the
    **Host** box, for example `127.0.0.1:9021`, and leave **Port** as it is. In 0.5.65, a
    second gateway on the same address with its port in the **Port** box is read through
    the first gateway's port. The bridge then sees the first gateway's serial and stops the
    second: "aGate … already belongs to gateway …".

*Verified:* sign-in, the wizard's search with a port range, **Add**, live readings on the
Dashboard; **Discover gateways** with a port range; a manual add as `127.0.0.1:9021`. The
problem in the warning above was seen in the same run.

---

## 3. Modbus TCP: battery ratings and force dispatch

Force dispatch (Battery Control and the Scheduler's force action) goes through the
**Modbus client (this bridge)**. On an aGate it connects to the **Modbus TCP Server (aGate
:502)**. On the emulator, point it at the emulated gateway's Modbus TCP port.

It is under **Settings → Integrations → Modbus client**, or **Control → Modbus client (this
bridge)** on releases before that move (0.5.66 and earlier).

1. Turn the Modbus client on. It starts off on a new install.
2. Under **Connection**, type the emulator's address in **Host override** (`127.0.0.1`) and
   its Modbus TCP port in **Port** (`5020`). A port with an empty host is not saved.
3. **Save**, then **Test**. It answers with the battery ratings, such as
   `reachable at 127.0.0.1:5020 · 5000/5000 W`.

**Unit id** (from 0.5.67) is set per gateway; blank uses 2, the FranklinWH default. The
connection line says whether it is the default or set. *Not tried on the emulator.*

![The Modbus client (this bridge) connected to an emulated gateway, Test answered](../images/emulator/03-modbus-client-test.png)

The setup wizard's **Modbus TCP** step (in the setup list) does the same.

**The override applies only to the default gateway.** Every other gateway's Modbus client
connects to that gateway's own address on the Modbus port (`MODBUS_PORT`, 502). With
several emulated gateways on one machine, force dispatch reaches only the default gateway.
To test another one, make it the default (its **Edit** dialog → **Make default**) and set
the override to its Modbus TCP port.

What happened on the emulator's default profile (`agate-v12r02b60d00-candidate`):

| Action | US gateway (`home`) | AU gateway (`shed`) |
|---|---|---|
| Test | answered, 5000/5000 W | answered, 5000/5000 W |
| Force Discharge, 2000 W | accepted, VPP Mode on; the battery covered the home only (about 450 W), nothing exported | accepted; battery 2000 W, about 1570 W exported |
| Force Charge | "Rejected by the aGate (Modbus exception: 3)" | not tried |
| Release | released; back to Self-Consumption | released; back to Self-Consumption |

Both differences come from the emulator, not the bridge:

- North American aGates ship import-only, so the emulated US gateway's battery serves only
  the home. A fleet file's `utility: {battery_export: true}` changes that (the emulator's
  [site model](https://github.com/david2069/franklinwh-gateway-emulator/blob/main/docs/site-model.md)).
  *Not tried here.*
- The default profile refuses every charge setpoint, as measured on one aGate with firmware
  V12R02B60D00. To test Force Charge, use `profile: agate-v10r01b04d00` (the emulator's
  [What is emulated](https://github.com/david2069/franklinwh-gateway-emulator/blob/main/docs/emulated.md)).
  *Not tried here.*

Each emulated gateway takes one Modbus client at a time, as the aGate does. If another
Modbus client (the Modbus Bridge, a script) is connected to the same emulated gateway,
**Test** fails.

*Verified:* everything in the table above.

---

## 4. The simulated FranklinWH cloud

With `--cloud-port`, the emulator also serves the FranklinWH Cloud API: the REST API the
FranklinWH app uses. It serves the same gateways, so the cloud, Modbus TCP and Direct
Connect all show one site. It never contacts the real cloud.

- Address: `http://127.0.0.1:8503/` (this machine only, unless `--cloud-host` says otherwise).
- Test account: `owner@example.com`, password `emulator`, unless the fleet file's `cloud:`
  sets another.
- Every gateway in the fleet belongs to that account.

Details: the emulator's [FranklinWH Cloud API](https://github.com/david2069/franklinwh-gateway-emulator/blob/main/docs/cloud-api.md)
and [Cloud API clients](https://github.com/david2069/franklinwh-gateway-emulator/blob/main/docs/cloud-clients.md)
pages.

!!! danger "Don't use the bridge's cloud features against the emulator yet"
    The bridge (0.5.65 to 0.5.70) uses franklinwh-cloud 0.6.5. In that version, sign-in ignores the
    cloud address it is given and always goes to the **real FranklinWH cloud**
    ([franklinwh-cloud#39](https://github.com/david2069/franklinwh-cloud/issues/39)). It is
    fixed on franklinwh-cloud's main branch, but not released yet (checked 2026-12-04); this page
    will name the version once it is. The bridge also has no setting for the cloud
    address yet.

    So on a test bridge, leave **FranklinWH app account** empty (**Skip for now** in the
    wizard, nothing under Settings → Integrations). Typing the emulator's test account
    there would send it to the real cloud.

*Verified:* the emulator's Cloud API answered a login with the test account and listed both
gateways, using `curl` on the same machine. *Not verified:* any bridge cloud feature against
the emulator. It was deliberately not tried with franklinwh-cloud 0.6.5.

---

## 5. A test bridge on the HAOS virtual machine

To test the Home Assistant add-on, run it in a Home Assistant OS virtual machine (QEMU) and
the emulator on the computer that runs the virtual machine. Never use your everyday Home
Assistant for this.

With QEMU's usual user-mode networking, the virtual machine reaches the host computer's own
`127.0.0.1` at **`10.0.2.2`**. The emulator can stay on `127.0.0.1`.

- Gateways: **Discover gateways** with `10.0.2.2` and `9020-9030`, or add `10.0.2.2:9020`
  manually. Leave the add-on's `fwh_host` option empty.
- Modbus client: **Host override** `10.0.2.2`, **Port** `5020`.
- Publishing to Home Assistant: an emulated gateway publishes, unlike a mock gateway, so it
  can be used to test the MQTT entities in the virtual machine's own Home Assistant.

*Not run for this page.*

---

## 6. Several emulated gateways

One fleet file can hold many gateways, each with its own Direct Connect and Modbus TCP port
(the fleet above has two). The emulator's
[`examples/fleet.yaml`](https://github.com/david2069/franklinwh-gateway-emulator/blob/main/examples/fleet.yaml)
has ten. Nine are aGates, on Direct Connect ports 9020 to 9032, including a three-phase site
with one aGate per phase.

In the bridge:

1. **Discover gateways** with the range (`9020-9032`) and **Add** the first one.
2. Add the others as `127.0.0.1:<port>` in the **Host** box (see the warning in
   [section 2](#add-it-from-settings-gateways)).
3. Switch between them with the gateway selector in the top bar.
4. For force dispatch, remember that only the default gateway uses the Modbus client's
   override ([section 3](#3-modbus-tcp-battery-ratings-and-force-dispatch)).

[Multi-gateway and sites](multi-gateway.md) covers the default gateway, sites and meters.

*Verified:* two gateways, as above.

---

## Troubleshooting

**The emulator won't start: address already in use.** Another program, often another
emulator, has the port. Find it with `lsof -nP -iTCP:9020 -sTCP:LISTEN` (macOS and Linux)
and pick free ports. `franklinwh-emulator validate` finds ports used twice in one fleet file.

**Search finds nothing.**

- Check the subnet: the emulator's address (`127.0.0.1` on the same machine, `10.0.2.2`
  from the QEMU virtual machine), not your home network.
- Check the ports: the Direct Connect ports, not the Modbus TCP ones. An empty **Ports** box
  searches 9000 only.
- Is the emulator still running? Its terminal prints a line for each listener.

**Another machine or a container can't reach the emulator.** It listens on `127.0.0.1`
by default. Set `host: 0.0.0.0` (or the machine's address) under `defaults:` in the fleet
file, or `--host` with `serve`. The Cloud API has its own `--cloud-host`. Allow Python
through the computer's firewall if it asks. Anyone on that network can then reach the
emulated gateways.

**The gateway shows "already belongs to gateway …" and is stopped.** Two gateways on one
address, the second added with its port in the **Port** box. Remove it and add it again
as `address:port` in **Host** ([section 2](#add-it-from-settings-gateways)).

**Modbus client Test: "could not connect … :502".** The override is empty or only the port
was typed, so the bridge used the Modbus port 502. Type the host and the port, then
**Save**. For a gateway that is not the default, see
[section 3](#3-modbus-tcp-battery-ratings-and-force-dispatch).

**Modbus client Test fails, but the address is right.** The emulated gateway's Modbus TCP
Server may be off (started without `setup: in-service`), or another Modbus client holds it.
The emulator's web UI shows each gateway's listeners and clients.

**Mock or emulator?**

| | Mock gateway | Gateway Emulator |
|---|---|---|
| Where it runs | inside the bridge (Settings → Gateways → Add mock) | its own program |
| Direct Connect | yes | yes |
| Modbus TCP Server | no: no force dispatch | yes |
| Simulated FranklinWH cloud | no | yes, with `--cloud-port` |
| Publishes to Home Assistant | never | yes, like a real aGate |
| Good for | a first look at the UI | schedules, force dispatch, several gateways, Home Assistant entities |
