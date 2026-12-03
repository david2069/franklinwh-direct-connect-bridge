# Multi-gateway and sites

[Back to the guide index](index.md)

A single aGate needs none of this: with one gateway registered, the gateway selector in the
top bar just names it, and everything behaves as though it were the only thing the bridge
knows about. Read this when you have two, or when you want to model a property properly.

---

## Registering gateways

![Settings → Gateways with two mock gateways (mock bridge)](../images/multi-gateway/01-registering-gateways-1280.png)

Three ways, and they coexist:

1. **Configuration** — `FWH_HOSTS`, a comma-separated list where each entry is either
   `host` or `host=Label`, for example
   `FWH_HOSTS=192.0.2.10=Home,192.0.2.11=Shed`. When set, it wins over the
   single-gateway `FWH_HOST`.
2. **Settings → Gateways → + Add Gateway** — host and a label, from the UI.
3. **Settings → Gateways → Discover gateways** — probe a subnet for aGates. The subnet comes from
   `FWH_SUBNET`, or is derived as the host's `/24` when that is blank. The search uses
   TCP 9000, where every real aGate listens. To find emulators, give a port, a list or a
   range in the port box (`9020`, `9000,9020` or `9020-9030`). Each open port is confirmed
   with a Direct Connect login and listed once per address and port, and **Add** keeps
   that port; the bridge then reaches that gateway on it (#364). A gateway left on 9000
   uses the `FWH_PORT` setting. A result or gateway on any port but 9000, or with a serial starting `MOCK`,
   is labelled **Emulator**. Hosts × ports is capped at 1024 probes; a bigger search asks
   you to narrow it. The Modbus TCP Server (aGate :502) is never probed.
   [Testing with the Gateway Emulator](testing-with-the-emulator.md) walks through adding
   several emulated gateways, and how to add a second one on the same address.

![Settings → Gateways → Discover gateways: a search with a port range (mock bridge)](../images/multi-gateway/07-discover-1280.png)

Each gateway can be enabled or disabled, edited, given a description, and removed, all
from its **Edit** dialog. All of those are writes. Two rules protect the default gateway
(below):

- **The default gateway can't be disabled.** Make another gateway the default first.
- **A gateway is removed only once it is disabled.** Remove Gateway is greyed out while it
  is enabled.

**Disabling a gateway releases a force** this bridge holds on it first, because once its
poller stops nothing else would. The dialog shows the release result. If the release fails,
the gateway stays enabled and the dialog says why. As of 0.5.2, `allow_writes` no longer blocks them (see
[Control](control.md#1-allow_writes-no-longer-blocks-writes)).

**Disabling or removing a gateway removes its entities from Home Assistant.** Once its
poller has stopped, the bridge removes the gateway's retained topics from the broker, as
[Unpublish](home-assistant.md#republish-and-unpublish) does, and Home Assistant drops its
entities. If the broker can't be reached, the gateway is still disabled or removed and the
log says so. A restart of the bridge or of the gateway leaves its entities in place.

### Gateway identity

The bridge gives each gateway its own ID when the gateway is added. You never type it, and it never changes. The name is only a label.

The first time a gateway's aGate reports its serial number, that serial is locked to the gateway. A serial belongs to one gateway only (#381). If a gateway later reports a different serial, or a serial another gateway already has, the bridge stops that gateway. It logs the reason and sends a **FranklinWH gateway stopped** notice. The gateway's readings are not recorded or published, and the API refuses requests for it with 409. Settings → Gateways shows the reason. Restarting the gateway checks it again.

If an aGate is replaced, remove its gateway and add it again. A locked serial is never changed in place, with one exception: a **mock** gateway re-locks when its built-in emulator reports a new mock serial (`MOCK…` to `MOCKL…` after franklinwh-direct-connect-api 0.8.0).

### The default gateway

![The gateway selector in the top bar, open (mock bridge)](../images/multi-gateway/03-default-gateway-1280.png)
![The gateway selector on a phone (mock bridge)](../images/multi-gateway/03-default-gateway-390.png){ width="260" }

**One gateway is marked as the default**, shown with a **default** badge in Settings →
Gateways. The first gateway you add becomes the default, with one exception: **a real
aGate added while a mock is the default becomes the default**, and the page moves to it.
Real gateways are listed before mocks. Otherwise the only way to change it is
**Make default** in another gateway's Edit dialog. Editing, restarting or republishing a
gateway never moves it. (Before 0.5.18 the default was whichever gateway had been
registered first, and editing the default gateway quietly made another one the default;
#182.) On update, the gateway that was the default at start-up is marked, so nothing
changes.

Saving a gateway's Edit restarts its poller: the old one finishes the read it is in, then
the new one starts, and the log says "still winding down" once. If the bridge shuts down
before that, the new one isn't started. (Before 0.5.48 a shutdown at that moment could
repeat that log line hundreds of thousands of times and stop the bridge; #681.)

The default is a designation and nothing more (#383). It is always listed first, and the
page opens with it on screen. Any gateway can be removed; if the default is removed, the
next gateway becomes the default straight away.

The gateway on screen is the **active gateway**: everything the page shows and controls is
for it. The top bar always names it, even when it's the only one. The default becomes the
active gateway when the page opens, and again whenever the active one is disabled, removed,
offline (its link is down) or stopped for its identity. Disabled gateways aren't offered in
the selector.

**Every schedule names the gateway it runs on** (#379). The schedule form starts on the
active gateway and has no "Default gateway" choice. On update, a schedule saved with no
gateway is bound to the default gateway at start-up, and billing and System Setup data
saved under "default" move to that gateway. With no gateway yet, they go to the first
gateway you add.

**Every API call that acts on an aGate must name it** (#379): `?gateway=<id>` (or
`gateway` in the request body, `gateway_id` for `/api/dispatch`), where the value is the
gateway's ID or its locked aGate serial (#381). Nothing falls back to the default gateway,
even with only one gateway. Each refusal comes before any device I/O:

| Request | Answer |
|---|---|
| No gateway | **400** "gateway is required" |
| Not a valid ID or serial | **422** |
| No gateway with that ID or locked serial | **404** |
| The gateway is stopped for its identity (#381) | **409**, with the reason |

A few routes treat "no gateway" as *every* gateway rather than an error: the setup
status and Home Assistant checks, link diagnostics, the control log and the metrics
export. A schedule's **Run now** and **Test** use the schedule's own gateway when you
name none.

### What is scoped per gateway

![The Dashboard scoped to the second mock gateway (mock bridge)](../images/multi-gateway/04-scoped-per-gateway-1280.png)

The selector at the top of the screen scopes **every tab**: Dashboard, Battery, Analytics,
Billing & Utilities, Smart Dispatch, Prices, Solar, Smart Circuits, Generator, Control,
Grid & Inverter, Health, Network, MQTT. The Scheduler shows every gateway's schedules; its
forms start on the active gateway, and its **Timeline** has a lane per gateway (below).
System view draws a site with several gateways as one diagram
([Tour → System view](tour.md#the-top-bar)). Also per gateway:

- its own poll loop, last state and health;
- `publish_ha` — whether *this* gateway is published to MQTT/HA. A mock gateway is
  **never** published (#711): it has no switch, the API refuses to turn it on, and
  anything a mock published before is removed from Home Assistant when it starts;
- its MQTT node id, which is that gateway's serial, lower-cased — so two gateways are two
  HA devices, as they should be;
- `POST /api/gateways/{id}/restart` restarts just that gateway's workers.

When you switch gateway, each tab drops what it showed and reads the new gateway, so a
form or toggle read from one gateway is never saved to another.

The page always shows and controls **one gateway**, the one named in the top bar.
**All gateways…** in the gateway selector opens a read-only view of every gateway (#383):
counts (Registered, Polling active, Unavailable, Stopped), one row per gateway (name and
serial, model, health, grid, mode or command, SoC, poll status, last poll, and battery,
grid, solar and load power) and a site total. The site total's SoC is weighted by each
gateway's battery capacity (aPower count × usable kWh); until a gateway's aPowers have been
read it is the plain average, marked *avg* (#358). Click a row to show that gateway. It has no
controls. (It replaces Site view, *Site · All Gateways*.)

![All gateways…: every gateway at a glance, with the site total (mock bridge)](../images/multi-gateway/08-all-gateways-1280.png)
![All gateways… on a phone (mock bridge)](../images/multi-gateway/08-all-gateways-390.png){ width="260" }

The **reserve SoC** is set through the FranklinWH cloud on the serial of the gateway on
screen. It's refused for a mock gateway, and for a gateway other than the one in the
cloud settings. The grid-limit cloud check reads the same way: that gateway's own serial,
or nothing.

The **aGate serial in the cloud settings** must be one of this bridge's gateways, locked
when it first connected (#381). An unknown serial is refused with 404 and a malformed one
with 422, before any sign-in. If the account has one aGate and no serial is typed, that
aGate must also be one of this bridge's gateways, or nothing is saved (#379).

---

## Mock gateways

![Settings → Gateways → Add a mock gateway (testing) (mock bridge)](../images/multi-gateway/02-add-mock-gateway-1280.png)

**Settings → Gateways → Add a mock gateway (testing) → Add mock.** A mock runs the Direct Connect library's threaded
`Emulator` inside the bridge process on `127.0.0.1` at an ephemeral port, with a seed
and an aPower count you choose. The seed is stable — derived from the gateway id when you
do not set one — so the synthetic site and its serial are reproducible.

This is the right way to explore the UI with no hardware, and to try a schedule you would
not want to run against a real battery.

**What a mock actually serves — and a documented conflict.** The source comment in
`mockgw.py` says `energy_history` and `smart_circuits` "are not synthesised, so those
views stay empty for a mock". A read-only check against the running bridge on
**2026-10-15** disagreed:

- `GET /api/circuits?gateway=<mock>` returned three named smart circuits with state,
  mode, SoC-cutoff and detection evidence. **Not empty.**
- `GET /api/energy/flow?gateway=<mock>` returned a full directional flow set with
  `coverage: 0.999` over 729 samples. This one is not really a contradiction: the
  energy-flow Sankey is *reconstructed from the bridge's own power samples*, not read
  from the gateway's energy history, so it fills in for a mock simply because the bridge
  has been polling it.
- `GET /api/generator?gateway=<mock>` returned `installed: false`. The **Generator tab**
  is still there for a mock, as for every gateway; it says the generator is not
  installed and shows its settings read-only.

Recording the conflict rather than picking a side: the comment is at least stale about
smart circuits. The earlier `docs/USER_GUIDE.md` repeated the comment's claim, which is
how a stale comment becomes stale documentation.

---

## Sites, meters, utilities and tariffs

![Billing & Utilities → Plans & meters (mock bridge)](../images/multi-gateway/05-sites-meters-tariffs-1280.png)

Above the gateway there is a small normalised model, managed from
**Billing & Utilities → Plans & meters**:

```
Site  →  Meter  →  (Utility  →  Tariff)
            ↑
         Gateway
```

- A **site** is a property.
- A **meter** is a billing point at that site. A gateway is attached to a meter
  (`meter_id`), and more than one gateway can share one.
- A **utility** is the retailer; a **tariff** is the plan, which belongs to a utility and
  prices one meter, with **Effective from / to** dates. A meter has one tariff in force
  per day; its card shows that tariff and its other plans.

This is what makes costs meaningful on a site with two gateways behind one meter: the
tariff is a property of the meter, not of the gateway, so the cost is computed once for
the billing point rather than twice: one set of fixed charges, the demand charge from the
meter's combined peak, and one history (Billing & Utilities shows the same bill on each of its
gateways). Tariffs can be exported, imported and validated individually.

**The meter's readings.** Each aGate's grid CT is built in and measures its own part of
the meter, so the gateways' readings are added up, and an export on one nets against an
import on another, as the meter does. A gateway that stops reporting for 5 minutes is
left out until it reports again.

The model is enforced rather than advisory: deleting a meter that gateways are still
attached to is refused with **409** and a count — *"N gateway(s) connect to this meter —
reassign them first"* — instead of leaving them orphaned.

See [History, costs and tariffs](energy-and-costs.md) for what the tariff actually drives.

---

## Schedules across gateways

![A schedule's gateway binding: one gateway, or All gateways for a rule that moves no battery (mock bridge)](../images/multi-gateway/06-schedules-across-gateways-1280.png)

The rule is worth stating precisely, because the wrong guess is expensive:

| Rule's gateway setting | When it runs |
|---|---|
| **Bound** to a gateway | Only on **that** gateway's tick. |
| **Unbound** (no gateway) | Nowhere. Saving needs a gateway, and one left from before #379 is bound at start-up. |
| **All gateways** (scope "all") | Every gateway evaluates it on its own tick, producing one run **and one resource claim** per gateway. Offered only for a rule that moves no battery (#578): each gateway runs it with its own values. |

That last row is the subtle one. An "all"-scope rule claims the resource on *the gateway
whose tick it is running on*, not the gateway it is nominally bound to. Without that,
every gateway would contend for a single resource and all but one would be deferred
against a battery they were never driving. Each gateway also fires an "all"-scope rule once
per occurrence on its own (#270).

**Scheduler → Timeline** has a lane per gateway: its SoC line, work-mode band and fire
markers, then its planned windows. All gateways rules sit once, on the **Site · All
gateways** row (#579). The **Gateway** picker above it shows one gateway or All gateways.

![Scheduler → Timeline, with the Gateway picker above the lanes (mock bridge)](../images/multi-gateway/09-timeline-lanes-1280.png)

### Battery forces on several gateways

Each gateway's force is supervised on its own: its time limit, target SoC and SoC reading
never affect another gateway's (#194). **Stop**, **Pause**, the window-end release, a
graceful shutdown and the start-up reconcile all act on the gateway the force was sent to
(#192). **Run now** on a schedule bound to a gateway runs there, whatever the top bar shows
(#193).

**Battery Control** (Control tab) and the top bar's **Release** act on the gateway shown
in the top bar (#349); `/api/battery/command` requires `?gateway=` (#379).

The Modbus client's **host override** (Settings → Integrations → Modbus client) applies only to the
**default gateway**. Every other gateway connects to its own IP (#354). `FWH_MODBUS_HOST`
is no longer read: each gateway's Modbus client connects to that gateway's own host (#379).

The Modbus **Unit id** (Settings → Integrations → Modbus client) is set per gateway: blank uses 2, the
FranklinWH default. The connection line says whether it is the default or set.

If you import a schedule that names no gateway, or one this bridge does not have, it is
bound to the gateway you import into (the active gateway). Validation raises a **warning**
(not an error) for an unknown gateway, so a bundle from another install still loads and you
can change the binding afterwards.
