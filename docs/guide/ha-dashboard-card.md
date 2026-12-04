# Dashboard card

[Back to the guide index](index.md) · [Home Assistant and MQTT](home-assistant.md) ·
[Home Assistant entities](ha-entities.md) · [Energy dashboard](ha-energy-dashboard.md)

The bridge builds a ready-made Home Assistant card with this gateway's entities, for you
to paste into a dashboard. It uses only Home Assistant's own cards (no custom cards to
install) and the entity ids Home Assistant gave the entities, never a guessed id.

Sidebar: **Home Assistant → Dashboard card**. It opens **Published by bridge** at the card.

The Home Assistant screenshots on this page were taken on 2026-12-05 on a test Home
Assistant OS (2026.10.1), with the card the bridge builds for an emulated aGate (the
FranklinWH Gateway Emulator), so no real serial number shows. The emulator has no cloud
and no Modbus client (this bridge) set up, so the TOU, reserve and Battery Command rows are
not in it.

![Published by bridge → Dashboard card, after Build](../images/home-assistant/16-dashboard-card.png)

---

## Add the card in Home Assistant

1. In the bridge, choose **Grouped** or **Single card**, and whether to include the
   **Diagnostics**.
2. Select **Build**, then **Copy**.
3. In Home Assistant, open a dashboard → **⋮** (top right) → **Edit dashboard**.
4. **+ Add card** → **Manual**.
5. Replace the example with the copied card → **Save**, then **Done**.

![The bridge's card on a Home Assistant dashboard, Grouped (mock gateway: FranklinWH Gateway Emulator)](../images/home-assistant/24-dashboard-card-ha.png)

![The same card on a phone (mock gateway: FranklinWH Gateway Emulator)](../images/home-assistant/24-dashboard-card-ha-390.png){ width="320" }

The card needs an enabled Home Assistant under **Home Assistant → Instances**: the bridge
reads that Home Assistant to find the entity ids
([Instances](home-assistant.md#instances)).

---

## Grouped or Single card

| Layout | What you get | Use it when |
|---|---|---|
| **Grouped** | A vertical stack of entities cards, one per group: **Core**, **Power**, **Energy**, **Controls**, then **Diagnostics** if you include them. Each title is *FranklinWH Direct Connect — &lt;group&gt;*. A group with no entities is left out. | You want the readings sorted by kind. On a phone the long titles are cut short. |
| **Single card** | One entities card titled *FranklinWH Direct Connect*, with every row in the same order. | You want one compact card. |

**Diagnostics** are left out unless you include them: the network links, relays, firmware,
alarms and the gateway's **Bridge problem**, which is in the Diagnostics part.

---

## What each part shows

The parts follow the bridge's [entity groups](home-assistant.md#entity-groups); only the
groups that are on, on the **MQTT** tab, are in the card.

| Part | What it holds |
|---|---|
| **Core** | State of charge, operating mode, grid status, the active reserve, VPP and off-grid state, and the TOU entities when the cloud is set up |
| **Power** | Grid, solar, battery, home and generator power, battery state, grid voltage and frequency, and the smart circuits' and V2L power |
| **Energy** | The daily kWh counters, the smart circuits' energy today and V2L energy |
| **Controls** | Operating Mode, the Smart Circuit switches, Go Off-Grid, and the reserve and Battery Command controls when their source is on |
| **Diagnostics** | The aGate's network, relays, firmware, run status, latency, alarms and **Bridge problem** |

Every entity is listed in [Home Assistant entities](ha-entities.md).

Each row has its own short name, the entity's name such as *State of Charge*, so Home Assistant doesn't put
the device name in front of every row; the card's title names the device once (#851).
The card uses `state_color: true`, so switches and binary sensors that are on are shown in
colour.

---

## How the card finds each entity

Home Assistant gives an entity its id from the device name and the entity name, adds `_2`
when that id is taken, and lets you change any id by hand. So the bridge doesn't work the
id out: it looks each entity up by the **unique id** it publishes, which Home Assistant
never changes, in Home Assistant's entity registry (#1028). The card then has the entity
id Home Assistant uses, even after you renamed it, and two entities whose names make the
same id, such as **Command Power** and **Command Power %**, each get their own row.

If the registry can't be read, the bridge falls back to matching this gateway's entities
by name. Then an entity whose id you changed by hand is listed as not found.

The card lists only the aPowers the gateway reports, as publishing does, so a site with one
aPower has no rows for aPower 2–15. Each aPower's entities are on its own device
([Each aPower's device](ha-entities.md#each-apowers-device)), and are looked up there.

Entities this gateway publishes that Home Assistant doesn't have are listed by name under
the card and left out of it, never guessed into it. If none are found, the card says so:
check that publishing is on (**MQTT** tab) and that the Home Assistant under
**Home Assistant → Instances** is the one that uses this bridge's MQTT broker.

Build the card again after you turn a group or a source on or off, or add an aGate: the
card is a copy, and doesn't change by itself.
