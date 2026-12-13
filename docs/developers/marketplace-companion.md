# Marketplace companion integration (design)

**Status: phase 1 built and released (#1186), 2026-12-13.** The integration is
[`david2069/franklinwh-direct-connect-ha`](https://github.com/david2069/franklinwh-direct-connect-ha)
0.1.0; it needs bridge app 0.5.88 or later, the first that announces itself. How to install
it: [Installing → From the Home Assistant Marketplace](../guide/installing.md#from-the-home-assistant-marketplace).
What was built and measured, and what wasn't: [Built: phase 1](#built-phase-1). The FWH
Modbus Bridge and the Modbus Connection Bridge follow the same design;
[Template for the other bridges](#template-for-the-other-bridges) lists what each one changes.

## Why

People look for FranklinWH in Home Assistant's **Marketplace** (Settings → Marketplace).
From Home Assistant 2026.11 that is HACS, built in; the catalog is still `hacs/default`
([HACS docs, Marketplace](https://hacs.xyz/docs/marketplace/), 2026-10-17). Apps (add-ons)
can't be listed there: only integrations, dashboards, themes and the like. So the bridge
can't be found where people look.

The companion is a small integration whose job is to be found, then to get the person to a
working bridge: install the app, or open it, or connect to a bridge running in Docker or
pip. It doesn't duplicate the bridge. Entities stay with the bridge's MQTT discovery, as
today.

## What the person sees

1. Settings → Marketplace → search "FranklinWH" → **FranklinWH Direct Connect** → Download,
   restart.
2. Then one of three paths:
   - **The app is already running:** Settings → Devices & services shows a **Discovered**
     card, "FranklinWH Direct Connect Bridge". **Add** → confirm → done.
   - **The app isn't installed (Home Assistant OS, or an unsupported Supervised install):** **Add integration** → FranklinWH Direct
     Connect. The flow explains the app, then **Install the app**: it adds the bridge's app
     repository, installs and starts the app (after a confirm), waits for it and finishes as
     above.
   - **No apps (Container or Core):** the flow asks for the bridge's address
     (`http://<host>:8101`), checks it answers, and finishes.
3. The result is one device, **FranklinWH Direct Connect Bridge**, with **Visit** opening the
   bridge's UI (`homeassistant://app/franklinwh_local_bridge` under ingress, or the address
   given). Under it: the bridge's version, whether it's reachable, and how many gateways it
   has. A Repairs issue appears if the app is stopped or the bridge stops answering.

The aGates, batteries and all control keep coming from the bridge over MQTT discovery,
unchanged.

## Parts

### 1. The bridge (this repository)

- `config.yaml`: `discovery: ["franklinwh_direct_connect"]`. `hassio_api: true` is already
  set.
- At start (app only), the bridge POSTs to `http://supervisor/discovery`:
  `{"service": "franklinwh_direct_connect", "config": {"host": "<app hostname>",
  "port": 8101, "version": "<version>"}}`. No secret goes in it.
- Supervisor accepts any service the app lists under `discovery:`. There is no allow-list
  (`supervisor/api/discovery.py`, `supervisor/apps/validate.py`, read 2026-12-12). Since
  Supervisor #7426 (2026-11-05), the message is pushed again after each app start.
- A read-only `GET /api/companion` for the companion: version, gateway count, and whether
  setup is complete. No token is needed from the Supervisor network; from anywhere else it
  needs the same token the API already uses.

### 2. The companion integration (new repository)

- **Repository:** `david2069/franklinwh-direct-connect-ha` (name to confirm). It holds one
  integration (the Marketplace manages only the first one in a repo) and is MIT licensed.
- **Domain:** `franklinwh_direct_connect` (to confirm). It must equal the discovery service
  name, because Home Assistant routes `async_step_hassio` by domain
  (`homeassistant/components/hassio/discovery.py`). It must not clash with a core domain or
  with this bridge's own identifiers (TEST_POLICY §5).
- **Files:**
  - `custom_components/franklinwh_direct_connect/`: `manifest.json` (with `config_flow`,
    `after_dependencies: ["hassio"]`, `iot_class: local_polling`), `config_flow.py`,
    `__init__.py`, `sensor.py`, `binary_sensor.py`, `strings.json`, `translations/en.json`.
  - `brand/icon.png` and `logo.png`, with their `dark_` and double-size variants. Home Assistant 2026.3 and later
    read these from the integration itself, so no PR to `home-assistant/brands` is needed
    ([developer blog](https://developers.home-assistant.io/blog/2026/02/24/brands-proxy-api/),
    2026-02-24).
  - `hacs.json`: `{"name": "FranklinWH Direct Connect", "homeassistant": "2026.3.0"}`.
- **Config flow steps:**
  - `async_step_hassio`: `unique_id` is the app's discovery uuid. An existing entry has its
    host and port updated, then `hassio_confirm`. This is the pattern in
    `timmo001/ha-integration-opencode` and `FaserF/ha-whatsapp`, both in the catalog.
  - `async_step_user`: under Supervisor, if the app is installed, it uses it; if not, it
    offers **Install the app**. Elsewhere it asks for the address.
  - `async_step_install_app`: adds the repository and installs and starts the app through the
    Supervisor (the hassio app manager core uses for Z-Wave JS and Matter), with progress, then
    continues as `hassio`. *To verify on the HAOS VM:* that a custom integration may add a
    repository and install from it.
- **Entities**, on one device whose identifier is `("franklinwh_direct_connect", "bridge")`,
  never the bridge's `franklinwh_<node>`:
  - Bridge version (sensor)
  - Gateways (sensor)
  - Bridge reachable (binary sensor, connectivity)
  They are polled every 60 s through `/api/companion`, which is a read of the bridge only.
  The companion never talks to an aGate.
- **Repairs:** "The FranklinWH Direct Connect Bridge app is stopped" with a link to it, and
  "The bridge isn't answering".

### 3. aGate discovery (phase 2)

The owner's idea (2026-12-12): show each aGate under **Discovered**, the way ESPHome devices
appear, and start from there.

- **What the aGate offers** (franklinwh-modbus `docs/AGATE_NETWORK_PROFILE.md`, 2026-10-09;
  one site, one firmware, so a hypothesis): mDNS `_ssh._tcp.local.` with hostname
  `imx6ull14x14evk`, and ports 22, 502 and 9000. Nothing advertises `_modbus._tcp`.
- **The matcher:** `zeroconf: [{"type": "_ssh._tcp.local.", "name": "imx6ull14x14evk*"}]`
  and `dhcp: [{"hostname": "imx6ull14x14evk*"}]`.
- **That hostname is NXP's evaluation-board default**, so other products may show it too.
  Before showing a card, the flow confirms the device with **one read-only Direct Connect
  login on :9000**, which returns the serial. The serial is the `unique_id`, so each aGate
  appears once and Ignore sticks. It **never touches :502**: the Modbus TCP Server (aGate :502)
  takes one client at a time.
- From an aGate card, the flow continues as `user`: install or open the app. Later it could
  pass the aGate's address to the bridge, so the bridge's setup starts with it.
- **Only this companion matches aGates.** The two Modbus companions don't add the matcher:
  three integrations matching the same name would show every aGate three times, and they
  can't confirm a device without opening :502.
- **To check first:** the mDNS name on a second site or firmware. The HAOS test VM can't see
  mDNS (QEMU user networking), and HA Live is never used for tests, so this needs a test HA on
  the LAN or a capture from another site.

### 4. Modbus companions: don't install without the Modbus TCP Server

Owner, 2026-12-12: the two Modbus companions must not install their app if the aGate's
Modbus TCP Server (aGate :502) isn't there.

- **Not by opening :502.** A check on :502 is itself a client. The Modbus TCP Server takes
  one client at a time, so a check could fail because another client is connected, or could
  disturb that client.
- **By reading the setting over Direct Connect instead:** 1205 `sunsMdEn` says whether the
  aGate's Modbus TCP Server is switched on. The bridge already reads and shows it (SunSpec
  Modbus card). It's one read-only login and read on :9000.
- In the install step: the person gives or picks the aGate (from phase 2's Discovered card,
  or an address). The companion reads `sunsMdEn`:
  - **on:** install;
  - **off:** don't install. Explain that this is an aGate setting, turned on by the installer
    or in the FranklinWH app. The companion never offers to change it;
  - **can't read** (no Direct Connect on this aGate or firmware): say so, and let the person
    confirm that the Modbus TCP Server is on before installing.
- *To verify on hardware:* that `sunsMdEn` = 1 matches :502 answering, on the reference aGate.
- **Demo mode is never blocked** (owner, 2026-12-12). The install step offers two choices:
  **A real aGate**, which runs the check above, and **Demo mode (no aGate)**, which installs
  with no check. Demo mode uses the bridge's built-in mock, and an emulator on another port
  (such as 5502) counts as demo mode too. The check is only about a real aGate.
- **On a real aGate the port is always 502:** the aGate's Modbus TCP Server listens on TCP 502
  only (owner, 2026-12-12: documented). The gate has no port setting. Ports other than 502
  belong to emulators, so they count as demo mode.

## Proof of concept (2026-12-12)

Run on the HAOS test VM (QEMU, aarch64, Home Assistant 2026.12.0), from a snapshot, with a
minimal integration (no entities) and, for step 4, this branch's bridge as a local app. Home
Assistant's API drove the flows; the screenshots are of the same dialogs in the browser.

**Step 2: install the app from the integration. Works.**
- With no bridge repository and no bridge app, the integration added
  `https://github.com/david2069/franklinwh-direct-connect-bridge`. Supervisor log, 21:50:43:
  "Cloning app … repository from https://github.com/david2069/franklinwh-direct-connect-bridge".
- It installed the published 0.5.87 app. Supervisor log: "Downloading docker image
  ghcr.io/david2069/aarch64-franklinwh-direct-connect-bridge with tag 0.5.87" at 21:50:52,
  "successfully installed" at 21:50:59. The image is 65.0 MB compressed (GHCR manifest).
- It started the app (state `started`, 21:51:02) and finished setup. The whole flow took
  30 s.
- These are Home Assistant's own Supervisor calls (`get_supervisor_client`:
  `store.add_repository`, `store.install_addon`, `addons.start_addon`). Core's Z-Wave JS and
  Matter flows install their apps with the same calls (`hassio/addon_manager.py`, core
  2026.12.0). No extra permission was needed.

![The Install dialog](img/companion-poc-install.png)

**Step 4: announce, discover, add an aGate. Works, with this branch's bridge.**
- At start, the app posted its discovery message (bridge log 22:10:29: "announced this bridge
  to the FranklinWH Direct Connect integration"). The message had the host
  (`local-franklinwh-local-bridge`), the ports 8101 and 8102, Security on, the certificate
  fingerprint and a token.
- Home Assistant showed a Discovered card for the integration (`source: hassio`).
- On confirm, the integration called the bridge over HTTPS with the token, pinned to the
  announced fingerprint. The bridge's scan of the VM's network (10.0.2.0/24) found the
  FranklinWH Gateway Emulator at 10.0.2.2:9000 in 2 s.
- The choices offered: **Add the aGate at 10.0.2.2:9000**, **Enter its address**, **Demo mode
  (no aGate)**, **Later, in the bridge**.
- **Add**: the bridge added the gateway (HTTP 201), polled it and started publishing. The
  device "FranklinWH Direct B6494384" (the emulator's serial, aGate X-01-AU) appeared in Home
  Assistant over MQTT about 20 s later. Mosquitto was already running on this VM.

![The Discovered card (no brand icon yet)](img/companion-poc-discovered.png)

**Second pass, same day: the findings folded in, plus step 3 and more choices.** Run from a
fresh snapshot with no Mosquitto broker app.
- **Discovered card → confirm → MQTT question.** With no broker installed, the dialog offers
  **Install the Mosquitto broker app too** and **Skip: no Home Assistant entities**.
  - Installing Mosquitto (`core_mosquitto` 7.1.3) took 16 s.
  - Then came the aGate choices, from a scan that found the emulator again.
- **Demo mode.** The bridge added its mock aGate ("Demo aGate (mock) → added"). Mocks never
  publish (#711), so there are no entities.
- **Manual setup (Add integration), with the app already installed.** The flow found the
  app, read its announcement and skipped the MQTT question (Mosquitto now present).
  **Enter its address** with 10.0.2.2:9000 added the emulator.
- **But no device reached Home Assistant until the app was restarted.**
  - The bridge reads the broker from the Supervisor only at start. Its own log promises
    "the Bridge connects on its own once it is running", and it didn't (#1192).
  - After a restart, "MQTT auto-configured from Supervisor: core-mosquitto:1883", and the
    device appeared.
  - Until #1192 is fixed, the integration restarts the app after installing Mosquitto.

![Confirm](img/companion-poc-3-confirm.png)
![The MQTT question](img/companion-poc-4-mqtt.png)
![Installing Mosquitto](img/companion-poc-4b-mqtt-progress.png)
![The aGate choices](img/companion-poc-5b-choices-open.png)

**Third pass, same day: the Discovered-card fixes, and several aGates.** Three FranklinWH
Gateway Emulators on one host (ports 9000, 9001, 9002, made-up serials ending 0001, 0002 and
0003). The real aGate wasn't involved. For this pass only, the PoC told the scan those three
ports; real aGates each have their own address on 9000.
1. **The Install menu, from no app:** the dialog now has an **Install the app** button
   (desktop and phone). Pass.
2. **Manual setup while a card waits:**
   - Home Assistant's own **Add integration** dialog now shows "Want to add these discovered
     devices?", with our card and "Set up another instance".
   - The manual path itself (through the API) went straight to the aGate step. It's no longer
     blocked. Pass.
3. **Several aGates:** the scan found all three, each once, by serial. All three are ticked by
   default. Adding two (…0001, …0002) put both in the bridge, and each got its own device in
   Home Assistant within 40 s. Pass. (The screenshot script couldn't untick Home Assistant's
   checkbox, so the two were submitted through the API on the same open dialog.)
4. **A second setup:** it offered only …0003, and said 2 were already in the bridge. Pass.
5. **A card whose app was uninstalled:**
   - First try: **HTTP 500**. The check ran when the card was created; nothing checked again
     when it was pressed, and the next call to the vanished bridge crashed.
   - Fixed: check again at confirm, and an unreachable bridge gives a clear message.
   - Retest: "The FranklinWH Direct Connect Bridge app that announced itself isn't installed
     any more." Pass.

![Install the app](img/companion-poc-install.png)
![Add integration while a card waits (Home Assistant's own dialog)](img/companion-poc-7a-card-waiting.png)
![Three aGates found](img/companion-poc-7-several.png)

**Found, to fix in the build:**
1. After the app was uninstalled, its Discovered card stayed. The confirm step must check that
   the app still exists.
2. A Discovered card that is waiting blocks **Add integration** ("This is already being
   configured"), because both use the same unique ID. Manual setup has to work while a card
   waits.
3. A form with no fields gets Home Assistant's **Submit** button. Use a menu step, so the
   choice reads **Install the app**. 1, 2 and 3 are fixed and tested in the third pass
   (1 needed a second fix: check again at confirm).
4. No brand icon ("icon not available"): the `brand/` folder is needed, as the Marketplace
   check requires anyway.
5. After installing Mosquitto, the bridge needs a restart to use it (#1192, above).
6. The published 0.5.87 doesn't announce itself, so the whole path from the Marketplace to an
   aGate needs a bridge release that includes the announcement.
7. The bridge's account for the integration (`home-assistant-integration`, admin) must not
   count as the install's admin, or a new install skips its first-admin step. Handled in the
   branch (`auth._active_admin`).
8. The test VM's Home Assistant discovers devices on the owner's home network, so every
   screenshot is cropped to our own card or dialog.

**Fourth check (2026-12-13): announce only when the integration is installed.**
- **Found first** (HAOS test VM, 2026-12-12 23:56): with the integration **not** installed, each
  announcement made Home Assistant log an **ERROR** with a traceback, twice per app start:
  "Cannot find integration franklinwh_direct_connect". Most people won't have the integration
  at first, so the app can't announce unconditionally.
- **Fixed in the bridge:**
  - The app asks Home Assistant first (websocket `manifest/get`). That answers for an
    integration on disk whether or not it is set up, and says "not found" without logging an
    error (core 2026.12.0 `websocket_api/commands.py`).
  - It announces only when the answer is yes, and asks again every 5 minutes until it is.
- **Measured on the second test VM:**
  - App with no integration: nothing announced, 0 errors in Core's log.
  - Integration installed, Home Assistant restarted at 02:21:07.
  - The app announced at 02:25:00 (3 min 53 s), the Discovered card appeared, and still
    0 errors.

**Not run yet:**
- The step-2 variants (repository already added, install failing).
- The other failure paths (a refused or expired token). "Bridge unreachable" is handled,
  but tested only through check 5.
- Unticking an aGate in the browser, the finished-dialog screenshot, and phone widths beyond
  the Install dialog.
- The Container path.
- aGate discovery (phase 2).

## Getting into the Marketplace

From [Include default repositories](https://hacs.xyz/docs/publish/include/) (2026-10-17) and
the [contributors guide](https://contributors.home-assistant.io/marketplace/guides/catalog/):

1. The repository is public, with a description, topics, issues on, a README, an OSI
   licence, `hacs.json` in the root, and at least one **full GitHub release** published
   after the checks passed.
2. `manifest.json` has `domain`, `documentation`, `issue_tracker`, `codeowners`, `name` and
   `version`.
3. GitHub Actions: `hacs/action` with `category: integration` and no `ignore`, and hassfest.
   Since `hacs/default` #13344 (2026-11-05), any hassfest `BRAND_IMAGES` warning fails a new
   integration, so the `brand/` folder must be complete.
4. A PR to `hacs/default` from **david2069's personal account**, not an organisation. It
   adds `david2069/franklinwh-direct-connect-ha` to `integration` in alphabetical order and
   fills in the template: links to the release, a passing HACS action run and a passing
   hassfest run. Don't request reviewers: that closes the PR.
5. Time to merge, measured on the last 1000 merged PRs (2026-12-12): median 2 days, 90 % within
   9 days. The docs still say "months".

## Tests

- Unit: `pytest-homeassistant-custom-component`, covering every flow step, including
  discovery for an existing entry, a refused install, an unreachable bridge, Container mode,
  an aGate that isn't a FranklinWH device (phase 2), and an aGate discovered twice.
- G1 on the HAOS VM:
  - The companion is copied to `/config/custom_components`, and the app is a local app.
  - Discovery appears after an app restart, Add finishes, Visit opens the ingress page,
    stopping the app raises the Repair, and Install the app works from nothing.
  - Screenshots at phone and desktop widths.
- G1s: the Container path against a pip bridge.
- Before the Marketplace PR: the HACS action and hassfest pass on the release.

## Template for the other bridges

The same repository layout, flows, entities, tests and Marketplace steps. Each bridge
changes only this:

| | Direct Connect | FWH Modbus Bridge | Modbus Connection Bridge |
|---|---|---|---|
| Repository | `franklinwh-direct-connect-ha` | that session's choice | that session's choice |
| Domain = discovery service | `franklinwh_direct_connect` | own; no shared prefix | own; no shared prefix |
| App slug | `franklinwh_local_bridge` | `franklinwh_modbus_bridge` | its own |
| Bridge port | 8101 | its own | its own |
| aGate discovery (phase 2) | yes, confirmed on :9000 | **no** | **no** |
| Install gate | none | `sunsMdEn` on (read over :9000) | `sunsMdEn` on (read over :9000) |

## Decisions (owner, 2026-12-12)

1. The repository and the domain: `franklinwh-direct-connect-ha`, `franklinwh_direct_connect`.
2. **Install the app** installs for the person after one confirm, rather than only linking to
   the app store.
3. Phase 2 (aGate discovery by mDNS) comes after phase 1 has shipped.

## Built: phase 1

Integration 0.1.0, bridge app 0.5.88, Home Assistant 2026.12.0 on Home Assistant OS
(generic-aarch64, the HAOS test VM), 2026-12-13. The aGate was the FranklinWH Gateway
Emulator on the Mac, port 9000, reached from the VM as `10.0.2.2`.

**Measured on the VM:**

| Path | Result |
|---|---|
| Add integration with no app: adds the repository, installs 0.5.88 from the store, starts it | The app announced itself as it started; the dialog reached Your aGates. 23 s with the image already downloaded |
| The scan | Found the emulator on `10.0.2.0/24`, port 9000 (the bridge's default; no test-only ports) |
| Add the ticked aGate | Added; the bridge polled it and started publishing; its sensors appeared in Home Assistant |
| Discovered card (app installed first) → confirm → aGates → add | Entry created; 91 entities for that aGate |
| Add integration with the app installed and the aGate already added | Went straight to Your aGates: "0 not yet added, 1 already in the bridge" |
| The store still offering 0.5.87 (before the release PR merged) | The app installed and started but never announced; the dialog said so after 90 s ("the app started but didn't announce itself"), no hang |
| Port 8101 taken by another copy of the bridge | The dialog showed Supervisor's reason (`AppPortConflictError`) |

**Tests:** 29 in the integration's repository (`pytest-homeassistant-custom-component`), on
CI with hassfest and the HACS action. They found one defect before release: Home Assistant
passes a menu choice on to the next step when a progress step finishes at once, and the aGate
step crashed on it.

**Not built or not tested yet:**

- Container and Core installs: the integration stops with a link to the bridge's Installing
  page. Connecting to a bridge run in Docker or pip is not built.
- Visit (open the app's page from the entry) and a Repair when the app stops: not built.
- A refused or expired token (the app renews it at each start): not tested on the VM.
- Phase 2, aGate discovery by mDNS.
