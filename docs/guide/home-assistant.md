# Home Assistant and MQTT

[Back to the guide index](index.md) · [Home Assistant showcase](ha-showcase.md): everything
the bridge does with Home Assistant, on one page

The bridge publishes your aGate to Home Assistant over **MQTT discovery**, so the gateway
arrives as a native HA device with sensors and a few controls. There is no custom
integration to install.

The screenshots on this page were taken on 2026-12-04 with release 0.5.70 in the Home
Assistant add-on, on a test Home Assistant OS, with an emulated aGate (the FranklinWH
Gateway Emulator) so that no real serial number shows. The local history screenshot is
from a bridge reading a real aGate.

Two tabs are involved, and they point in opposite directions:

- **MQTT** — what *this bridge publishes outward*: the broker connection, the entity list
  with live values and topics, which groups are enabled, and a scan for other FranklinWH
  publishers on the same broker.
- **Home Assistant** — what the bridge *reads inward from HA*, in three views:
  **Instances** (your Home Assistants), **Browse entities** (which HA entities to expose to
  the Scheduler) and **Published by bridge** (what this bridge publishes, and a
  dashboard-card generator).

Your notification devices are in **Settings → Integrations → Notifications**.

---

## Setting up the broker

![Settings → Integrations → MQTT: the broker settings, read-only, with the TLS row and the Connected chip](../images/home-assistant/01-broker-settings.png)

The broker settings are **not live-editable**. They come from the environment (or the
add-on's options) and need a restart to change, unlike the log level.
Settings → Integrations → MQTT shows them read-only, with a Connected chip.

| Setting | Default |
|---|---|
| `MQTT_ENABLED` | `false` |
| `MQTT_HOST` | `core-mosquitto` |
| `MQTT_PORT` | `1883` |
| `MQTT_USERNAME` / `MQTT_PASSWORD` | empty |
| `MQTT_TLS` | `false` |
| `MQTT_CA_CERTFILE` | empty (the system's certificate authorities) |
| `MQTT_CERTFILE` / `MQTT_KEYFILE` | empty |
| `MQTT_TLS_INSECURE` | `false` |
| `MQTT_PREFIX` | `franklinwh-local` (`fwh_dc` on an install 0.5.59 moved, #855) |
| `HA_DISCOVERY_PREFIX` | `homeassistant` |

As a Home Assistant add-on, set these in the add-on's configuration; the default host
assumes the official Mosquitto add-on.

### MQTT over TLS

Set `MQTT_TLS` to `true` and `MQTT_PORT` to the broker's TLS port (usually `8883`). The
bridge then checks the broker's certificate:

- **A broker with a public certificate:** nothing else to set.
- **A broker with its own or a self-signed certificate:** set `MQTT_CA_CERTFILE` to the
  certificate authority (PEM) that signed it.
- **A broker that asks for a client certificate (mutual TLS):** also set
  `MQTT_CERTFILE` and `MQTT_KEYFILE` (PEM). Set both or neither.
- `MQTT_TLS_INSECURE=true` skips the certificate check. The link is still encrypted, but
  anyone in the middle could pose as the broker; use it only to get started.

As an add-on, a bare file name such as `ca.pem` is looked up in Home Assistant's `/ssl`
folder. When the bridge takes its broker from the Mosquitto add-on, it turns TLS on when
Mosquitto reports it. Settings → Integrations → MQTT shows **TLS** with what is in use.

### One side effect worth knowing

![Settings → Admin → Local history: Record local history on, and how long it is kept](../images/home-assistant/02-local-history-auto.png)

The bridge's own SQLite history is **on** unless you turn it off, add-on or not, MQTT
or not. It used to switch itself off for an add-on with MQTT enabled, on the reasoning
that Home Assistant's recorder keeps the published entities. But the bridge's own
charts read only the local store, so they went empty; since #136 an unset value means on
(`metrics_active()` in `config.py`). Set `METRICS_ENABLED=false` to opt out.

---

## Topics

![The MQTT tab with an entity's topics expanded](../images/home-assistant/03-topics.png)

The bridge uses one JSON state topic per device. With the defaults, and writing `<node>`
for the node id (an install that 0.5.59 moved uses `fwh_dc/` and `fwh_dc_<node>` instead; see
[below](#the-fwh_dc-ids-252)):

| Purpose | Topic |
|---|---|
| State (all values, one JSON object) | `franklinwh-local/<node>/state` |
| Availability | `franklinwh-local/<node>/availability` |
| TOU entities (#421) | `franklinwh-local/<node>/tou` |
| Commands in | `franklinwh-local/<node>/control/<key>/set` |
| Discovery configs | `homeassistant/<sensor\|binary_sensor\|select\|switch>/franklinwh_<node>/<key>/config` |

**The node id is your gateway's serial number, lower-cased.** Each discovery config pulls
its own field out of the shared state JSON with a `value_template`, and availability is a
separate topic driven by the health round-trip and the MQTT last-will, so an offline
gateway shows as unavailable in HA rather than as stale numbers. A failed poll publishes
only *offline*, never a state: the last good values stay retained until a poll
succeeds (#176).

In Home Assistant the device appears as **"FranklinWH Direct &lt;last 8 characters of the
serial&gt;"**, so several gateways are told apart (`device_name()` in
`publish/entities.py`). The name is only a label. The device's identity is its
`identifiers`, `franklinwh_<node>` (`fwh_dc_<node>` once moved); changing those would create a
second device and orphan every entity already discovered (the move below is the one planned change). `sw_version` reads "Direct Connect Bridge v" and
this bridge's version, and that prefix is how the bridge recognises its *own* entities
on a broker shared with other FranklinWH publishers. The aGate's firmware is shown as
the hardware version when known. Developer detail:
[Sending data to Home Assistant over MQTT](../developers/mqtt.md#identity).


### The `fwh_dc` ids (#252)

!!! warning "Field test only (#855)"
    **This release keeps the original ids** (`franklinwh_<node>`, `franklinwh-local/`) and never
    moves on its own. 0.5.59 moved existing installs automatically on their first start; it
    has been withdrawn, and an install it already moved **stays on `fwh_dc`** (moving back
    would break it again). The move described here is being field-tested in a separate
    pre-release, run only after a Home Assistant backup and your confirmation.

The `fwh_dc` ids are device `fwh_dc_<node>`, entities `fwh_dc_<node>_<key>` and topics under
`fwh_dc/`, replacing `franklinwh_<node>` and `franklinwh-local/`, names the Modbus Bridge and
FWHAI use too. **Entity ids and device names don't change.**

Where the move runs (0.5.59, or the field-test build), it runs once per gateway:

1. The new entities are published on the **same device** (it carries both identifiers
   while it moves), so Home Assistant adds them with `_2` ids.
2. The old discovery configs are removed (QoS 1, read back), and Home Assistant drops the
   old entities.
3. Each new entity is renamed into the old entity's id, and what you set on it is copied
   across: name, icon, area, labels, aliases, hidden or disabled by you, and its display
   options. History and long-term statistics follow the entity id.
4. The old retained topics under `franklinwh-local/` are removed.

The **MQTT** tab shows the ids and what the move did (entities moved, how many kept your
settings, and any problem). The values published while the move runs (about a minute)
land under the `_2` ids, not in the main history.

**Automations that pick an entity through its device** (a *Device* trigger, condition or
action, which names the entity by its registry row) don't follow: the rows are new, and
Home Assistant turns those automations off on its next restart ("Unknown entity").
The MQTT tab and the log name each one; open it and choose the entity again. Automations
that use the entity id (*Entity* or *State* triggers, templates) keep working.

It needs Home Assistant's API to rename entities: the add-on has it; in Docker, add your
Home Assistant under **Home Assistant → Instances** with an administrator's token. **Without
it, or while another bridge still publishes the old topics, nothing moves**: the old ids
stay, the MQTT tab says why, and the move is tried again on the next start.

On a moved install, if you read the topics yourself (Node-RED, your own MQTT automations),
change `franklinwh-local/` to `fwh_dc/`. A prefix you set yourself (`MQTT_PREFIX`) is kept.

---

## The entities

The bridge publishes each gateway as a Home Assistant device with **Controls**,
**Sensors** and **Diagnostic** entities, plus a separate device for the bridge itself.
Which ones appear depends on the [entity groups](#entity-groups) that are on and on each
entity's source (the aGate, the FranklinWH cloud, or the Modbus client (this bridge)).

Every entity, with its entity id, unit, where its value comes from and how often it is
read, is in **[Home Assistant entities](ha-entities.md)**. Which daily counters go in Home
Assistant's Energy dashboard: **[Energy dashboard](ha-energy-dashboard.md)**.

**Load Forecast** (`load_forecast`, #713) is the home load the bridge expects this hour,
with the next 48 hours for HAEO and similar optimisers:
[HEMS → Load forecast](hems/load-forecast.md).

### Sensors

Moved to [Home Assistant entities → Sensors](ha-entities.md#sensors) and
[Diagnostic](ha-entities.md#diagnostic).

### Controls (writable)

Moved to [Home Assistant entities → Controls](ha-entities.md#controls).

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

The **Control Lock** switches keep a tap from going off-grid (locked by default), switching
the operating mode or dispatching the battery: [Control Locks](ha-entities.md#control-locks),
with how to unlock. **Last Command Result** answers every command:
[Answers, once per tap](ha-entities.md#answers-once-per-tap).

### Source

Moved to [Home Assistant entities → Source](ha-entities.md#source).

### Entity groups

![The published-groups switches at the top of the MQTT tab](../images/home-assistant/07-entity-groups.png)

Publishing is opt-in per group, from the MQTT tab. All five were enabled on the bridge
read live, and all five are on by default:

| Group | Label |
|---|---|
| `core` | Core (SoC / mode) |
| `power` | Power flows |
| `energy` | Energy (today, kWh) |
| `diagnostic` | Diagnostic |
| `controls` | Controls (writable) |

Turning a group off reduces both MQTT traffic and the number of HA entities. Each change is
a line in the app log (**Logs**) with the groups switched on and off and who changed them.

### The bridge's own device

Its **Bridge heartbeat**, **Bridge problem** and **Bridge Version** are listed in
[Home Assistant entities → The bridge's own device](ha-entities.md#the-bridges-own-device).

The devices nest as the system does: **Bridge → aGate → aPower**. Each gateway's device is
connected via the bridge's own device, and each aPower has a device of its own,
**aPower &lt;last 4 of its serial&gt;**, connected via its gateway's device, with its SoH,
cell temperatures, voltage and current
([Each aPower's device](ha-entities.md#each-apowers-device)). Device and entity ids that
were already in Home Assistant don't change.

### MQTT actions

![The MQTT actions menu on the MQTT tab](../images/home-assistant/08-republish-clear-ha.png)

**Detect broker**, **Scan conflicts**, **Republish**, **Unpublish** and **QoS** are in the
**MQTT actions** menu on the MQTT tab; **Refresh** stays beside it. Each one opens a dialog
that says what it does, when you need it, its impact, and its downsides and warnings, with a
button to run it. The result stays in the dialog.

Each run is a line in the app log (**Logs**) with who ran it and the result; Republish,
Unpublish and the QoS also go in **Logs → Audit trail**.

### Republish and Unpublish

Both act on the **gateway selected at the top**, not on every gateway.

| Action | What it does |
|---|---|
| **Republish** | Sends this gateway's discovery configs again, using the groups that are switched on. If the gateway was unpublished, it turns publishing **back on** (saved) and its entities return within a poll. |
| **Unpublish** | Removes this gateway from Home Assistant **and keeps it removed**. It turns the gateway's publishing off (saved, so it survives restarts) and waits for its poller to stop. It then removes every retained topic this bridge can publish for it: discovery configs of all groups, state and availability. Finally it reads the broker back and reports how many topics were removed, and any it could not remove. Before you confirm, it shows how many topics it will remove. History already in Home Assistant stays. The gateway keeps polling, and recording if history is on. |

Nothing outside this bridge is touched. The topic list comes from the bridge's own entities
for that gateway, never from a wildcard, so other gateways and other FranklinWH software
(Modbus Bridge, FWHAI) are left alone. Every Unpublish is recorded in **Logs → Audit trail**.

Disabling or removing a gateway in Settings → Gateways removes its entities the same way
([Multiple gateways](multi-gateway.md)).

### QoS

![MQTT actions → QoS: the three levels with their pros and cons](../images/home-assistant/21-mqtt-qos.png){ width="480" }

**MQTT actions → QoS** (or the **QoS** chip beside the menu) sets the MQTT delivery level
for everything this bridge publishes (values, discovery, availability, alerts, the bridge's
own device) and for the Home Assistant commands it receives, on every gateway. It starts at
**0**. Home Assistant is told the level in each entity's discovery, so it subscribes at it
too.

| QoS | Pros | Cons |
|---|---|---|
| **0**, at most once | The lightest: one packet per message. Values are retained and sent again every poll, so a lost one is replaced at the next poll | A message can be lost, including a command from Home Assistant (the switch flips back) |
| **1**, at least once | Every message is acknowledged and sent again until it arrives: commands are not lost | A message can arrive twice (a command then sets the same value twice); about twice the packets |
| **2**, exactly once | Never lost, never duplicated | Four packets per message: the slowest and the most broker load |

Try **1** when commands from Home Assistant get lost, for example on Wi-Fi or with the
broker on another network.

Switching saves the level; each gateway's publisher then reconnects and sends everything
again at it, so its entities are unavailable for a few seconds. A broker set to a lower
maximum QoS delivers at its own maximum. The change is a line in the app log, with the old
and new level and who changed it.

### Why Operating Mode appears twice

![Searching the MQTT tab for Operating Mode: one sensor and one select](../images/home-assistant/09-operating-mode-twice.png)

There is an **Operating Mode** sensor (read-only) and an **Operating Mode** select (the control).
Both show the same value. The sensor is redundant. Removing it removes a Home Assistant entity,
so it will go with the planned clean-up work, not in a quick fix.

---

## Sharing a broker with other FranklinWH software

![MQTT actions → Scan conflicts: what it does, when you need it and its impact, before Scan](../images/home-assistant/10-sharing-a-broker.png)

If you also run the FranklinWH Modbus Bridge or FWHAI against the same aGate and the same
broker, each publishes the gateway under **its own node id** — so the same physical device
shows up in Home Assistant as *duplicate devices*. That is the real failure mode, and it
is not a topic collision.

**MQTT actions → Scan conflicts** fills the MQTT tab's **Broker producers** panel: it scans the broker (a read-only sniff of a couple
of seconds) and lists any other FranklinWH publishers it finds, saying plainly "No other
FranklinWH producers on this broker — clean" when there are none. There is also an
**orphans** purge for discovery configs left behind by a node this bridge no longer
publishes; it is computed against *every* registered gateway, so on a multi-gateway
install one gateway's purge cannot delete another's entities.

---

## Shorter names in Home Assistant

![Before: every history row starts with the full device name](../images/home-assistant/17-names-history-before.png)

Home Assistant builds each entity's friendly name from **the device name + the entity
name**: *FranklinWH Direct 0A1B2C3D* + *Battery State*. On a phone, or in a history graph
with many rows, the device part fills the space. Every row is cut to the same
"FranklinWH Dir…", and you can't tell the rows apart.

You can shorten the device name in Home Assistant yourself. It takes a minute, and
nothing else changes.

**Steps**

1. In Home Assistant, open **Settings → Devices & services → Devices** and select the
   bridge's device (*FranklinWH Direct …*).
2. Select the **pencil** (Edit settings) at the top right.

   ![The device's Edit settings dialog in Home Assistant](../images/home-assistant/18-names-edit-device.png)

3. Type a short **Name**. Keep part of the serial (for example the last 4 characters,
   `aGate 2C3D`) so that two aGates never share a name.
4. Select **Update**.

   ![The device after renaming: the page title shows the new name, aGate 2C3D](../images/home-assistant/19-names-device-renamed.png)

Every entity's friendly name now starts with the new name:

![After: the history rows read "aGate 2C3D ▸ Battery State"](../images/home-assistant/20-names-history-after.png)

**What stays the same**

- **Entity IDs** (`sensor.franklinwh_direct_…`), so automations, dashboards and scripts
  keep working.
- **History and long-term statistics**, which follow the entity ID.
- **Your name survives republishing.** When the bridge republishes its devices (for
  example **Republish** on the MQTT tab), Home Assistant keeps a name you set yourself.
  The bridge's own name doesn't override it. To go back, open the dialog again and clear
  the name.

If Home Assistant offers to rename the **entity IDs** as well, choose **no**, unless you're
ready to update every automation and dashboard that uses them.

A setting in the bridge to choose this name before publishing, with a preview, is planned
([#320](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/320)).

---

## Reinstalling, and keeping your history

![Home Assistant's Settings → Entities page, where an entity id is changed](../images/home-assistant/11-reinstalling-entity-ids.png)

An **upgrade** keeps your entities. A **remove-and-reinstall** is the case that costs
people history: Home Assistant still holds the old entity under its id, the newly
discovered one lands as `_2`, and its history starts at zero — usually noticed weeks later
in the Energy dashboard.

The fix is Home Assistant's own and copies no data: free the old entity id, then rename the
new entity to it. History and long-term statistics follow the id.

- [INSTALL.md → Reinstalling](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/INSTALL.md#reinstalling-read-this-before-you-remove-anything)
  — the steps.
- [HA_HISTORY.md](../HA_HISTORY.md) — the whole question, including why merging an old
  series into a new one by hand is **discouraged**, and what has to match before two series
  may be joined at all. The trap: this bridge's energy sensors are **daily** counters, so
  matching units do not make them the same series as a lifetime counter.

---

## The Home Assistant tab

![The Home Assistant tab: Instances, Browse entities and Published by bridge](../images/home-assistant/12-ha-tab.png)

![The Home Assistant tab on a phone](../images/home-assistant/12-ha-tab-390.png){ width="320" }

### In the sidebar

**Home Assistant** in the sidebar opens into the tab's parts, one click each, like
Settings, Scheduler, Network, Solar and Control. Click the arrow beside it to open or close
the list; with the sidebar collapsed, hover the icon. A phone has no sidebar: open
**More** → **HA**, then use the tabs at the top of the page.

| Sidebar entry | What it does | Use it when |
|---|---|---|
| **Instances** | The Home Assistants the bridge reads from and sends notifications through. | You add a Home Assistant, change its token, or one stops answering. [Instances](#instances) |
| **Browse entities** | Lists a Home Assistant's entities, and exposes the ones the Scheduler may use. | A schedule should read or control a Home Assistant entity. [Exposing entities](#exposing-entities) |
| **Published by bridge** | What the bridge publishes into Home Assistant over MQTT, with the Dashboard card on top. | You want to see which entities the bridge sends, and under which prefix. [Published by bridge](#published-by-bridge) |
| **Dashboard card** | Opens **Published by bridge** at the Dashboard card. | You want a ready-made Home Assistant card for this gateway. [Dashboard card](#dashboard-card) |

![Sidebar: Home Assistant opened into Instances, Browse entities, Published by bridge and Dashboard card (mock gateway)](../images/home-assistant/17-sidebar-group.png)

![On a phone: More, then HA (mock gateway)](../images/home-assistant/17-sidebar-group-390.png){ width="320" }

Which notifications work on which phone and Home Assistant setup:
[What works where](ha-setup-and-notifications.md#what-works-where-support-matrix).

### Instances

![Add instance: Name, Base URL, Long-lived token, Default and Enabled, with Test](../images/home-assistant/13-instances.png)

**Add instance** adds a Home Assistant with a name, a base URL and a long-lived token.
Tick **Default** for the one the bridge uses first, and **Enabled** to use it. **Test**
checks the connection before you **Save**. Each instance card has **Edit**, **Disable**
(or **Enable**) and **Remove**. **Disable** keeps the instance, its notification device aliases and its
delivery history, and stops using it until you enable it again. In the HA add-on the
Supervisor provides the token and URL automatically, so notifications work without
configuring anything.

Use it first: Browse entities, the Scheduler's Home Assistant values and actions, the
Dashboard card and notifications all need an enabled instance.

When that Home Assistant also runs richo's FranklinWH integration (`franklin_wh`), the
setup wizard's Home Assistant check says so and how to turn it off when you're ready:
[The FranklinWH integration (richo)](tour.md#the-franklinwh-integration-richo).

### Exposing entities

![Browse entities, with sun.sun exposed to the scheduler](../images/home-assistant/14-exposing-entities.png)

Browse an instance's entities (filterable by instance and domain) and **expose** the ones
you want. Exposing is what makes an entity available to the Scheduler as
`ha:<instance>:<entity_id>` — see
[Scheduler → Conditions](scheduler/conditions.md#home-assistant-entities). Only exposed
entities are offered and evaluated. (Each scheduler tick still fetches the instance's state
list and keeps the exposed ones.)

Sidebar: **Home Assistant → Browse entities**. What exposing an entity gives the Scheduler:

- **Conditions:** the entity is a value in the condition picker (entry, exit and **Only
  if** guard rows), in a group named after the instance. See
  [Home Assistant entities](scheduler/conditions.md#home-assistant-entities).
- **{x} values in messages:** the **Insert a value** dialog offers it, as
  `%ha:<instance>:<entity_id>%`, with the same formats as the bridge's values. See
  [Placeholders in notifications](scheduler/actions.md#placeholders-in-notifications).
- **Entity actions:** **+ entity** lists the exposed entities that can be controlled
  (switch, input_boolean, light, select, input_select, number, input_number, button,
  scene, script). See [Home Assistant actions](scheduler/actions.md#home-assistant-actions).

An entity that isn't exposed is in none of these pickers. With nothing exposed, the
pickers link here.

### Notification devices

![Settings → Integrations → Notifications: Push notifications, the Notifications check and the triggers](../images/home-assistant/15-notification-devices.png)

Notification devices are not on the Home Assistant tab: they are in
**Settings → Integrations → Notifications**. Register notification targets, test one, or broadcast to all of them. These are what a
schedule's notify rows and the bridge's own alerts (an interrupted dispatch, for
instance) send to.

A separate set of **notification triggers** — the bridge's own standing alerts, as
opposed to a schedule's notify action — lives under
**Settings → Integrations → Notifications**, with a test button and its own log.

Step by step, with what each event sends and what is not yet available:
[Home Assistant setup and notifications](ha-setup-and-notifications.md).

### Published by bridge

Sidebar: **Home Assistant → Published by bridge**. The entities this bridge publishes into
Home Assistant over MQTT: each one's name, key and unit, and whether MQTT is on, with its
prefix and discovery prefix. The [Dashboard card](#dashboard-card) is at the top. Use it to
check what the bridge sends before you look for an entity in Home Assistant. Turning
publishing and entity groups on or off is on the **MQTT** tab:
[Entity groups](#entity-groups).

### Dashboard card

<span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.73</span>

Sidebar: **Home Assistant → Dashboard card**: opens **Published by bridge** at this card. A
ready-made Home Assistant card with this gateway's entities. How to add it, Grouped or
Single card, and how it finds each entity: [Dashboard card](ha-dashboard-card.md).
