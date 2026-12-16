# Home Assistant setup and notifications

[Back to the guide index](index.md) · [Home Assistant and MQTT](home-assistant.md) ·
[Home Assistant entities](ha-entities.md) · [Energy dashboard](ha-energy-dashboard.md) ·
[Dashboard card](ha-dashboard-card.md)

This page covers the bridge's link **into** Home Assistant: how to connect it, how to
add your phone as a notification device, what the bridge notifies you about, and the
notifications with buttons that let you answer from your phone. Publishing the aGate's
entities **to** Home Assistant over MQTT is a separate thing, covered in
[Home Assistant and MQTT](home-assistant.md), including
[MQTT over TLS](home-assistant.md#mqtt-over-tls) to the broker (0.5.69).

The screenshots on this page were taken on 2026-12-04 with release 0.5.70 in the Home
Assistant add-on, on a test Home Assistant OS with no phones set up, except where a
caption says otherwise.

---

## Before you start: what you need

Home Assistant calls notifications with buttons
**[actionable notifications](https://companion.home-assistant.io/docs/notifications/actionable-notifications/)**.
They are a feature of the **Home Assistant Companion app**. Only a phone or tablet with
the Companion app, whose service is `notify.mobile_app_<device>` (for example
`notify.mobile_app_my_phone`), shows the buttons. Every other `notify.*` service, such as
an email or a TV, gets the same title and message as plain text, without buttons.

To get notifications on your phone, with or without buttons, you need two things:

1. **A Home Assistant instance in the bridge's list**: its URL and a token. See
   [step 1](#1-link-the-bridge-to-home-assistant).
2. **The Companion app on your phone**, signed in to that Home Assistant, with
   notifications allowed. See [Your phone, notifications and access from
   away](phone-and-remote-access.md#1-alerts-on-your-phone-the-home-assistant-companion-app).

You do **not** need to run the bridge as a Home Assistant add-on. The add-on only saves
you step 1: it adds **Home Assistant (this add-on)** to the list by itself. In Docker or
a pip install you add your Home Assistant yourself, with a long-lived access token. After
that, notifications and buttons work the same way.

### Does Home Assistant need to reach the bridge?

No. Every connection goes **from the bridge to Home Assistant**:

- A notification is a call from the bridge to Home Assistant's REST API.
- A tap on a button comes back over Home Assistant's **WebSocket API**. The bridge opens
  the WebSocket itself, signs in with the instance's token, and listens for the Companion
  app's button taps.

Home Assistant never calls the bridge. You don't need a webhook, YAML in Home Assistant,
an open port, or a URL for the bridge that Home Assistant can reach. The bridge must
reach Home Assistant at the instance's URL; your phone reaches Home Assistant the usual
way, at home or from away.

So buttons add no setup over plain notifications. An instance you add, edit or remove
takes effect at once, for sending and for taps; no restart is needed.

| Install | Steps |
|---|---|
| Home Assistant add-on | Install the Companion app on your phone. In the bridge: **Settings → Integrations → Notifications → Companion Devices → + Add device**, pick your phone, **Save**, then **Test with buttons**. |
| Docker or pip | Create a long-lived access token in Home Assistant. In the bridge: **Home Assistant** tab → **Instances** → **Add instance** (name, URL, token), tick **Default**, **Save**. Then add your phone as for the add-on. |

```mermaid
flowchart TD
    A{"How is the bridge installed?"}
    A -->|"Home Assistant add-on"| B["'Home Assistant (this add-on)' is added for you"]
    A -->|"Docker or pip"| C["Create a long-lived token in Home Assistant"]
    C --> D["Home Assistant tab → Instances → Add instance, Default"]
    B --> E["Install the Companion app on the phone, allow notifications"]
    D --> E
    E --> F["Companion Devices → + Add device → Discover → notify.mobile_app_my_phone"]
    F --> G["Save, and leave the device switched on"]
    G --> H["Push notifications switch on"]
    H --> I["Notifications check: every line Pass"]
    I --> J["Test with buttons → tap Yes or No"]
```

---

## 1. Link the bridge to Home Assistant

The bridge keeps a list of **Home Assistant instances**. Each one is a base URL and a
token. The bridge uses an instance to read entity states for the Scheduler, to find
notification services, to send notifications, to receive button taps, and to call
services from schedules. The **default** instance also receives Home Assistant's own
persistent notifications, including critical alerts.

### As a Home Assistant add-on: automatic

When the add-on starts with an empty instance list, it adds one for you:

- named **Home Assistant (this add-on)**;
- at `http://supervisor/core`, the Supervisor's proxy to Home Assistant;
- with the token the Supervisor gives the add-on;
- marked as the default.

You do not need a long-lived token. After an add-on update the Supervisor issues a new
token, and the bridge copies it into that instance on start-up. It never changes
instances you added yourself. Settings shows it as **auto-detected**, at "This Home
Assistant (Supervisor)".

You can still add other Home Assistant instances, to reach phones that are signed in to
another Home Assistant.

### Docker or standalone: URL and token

1. In Home Assistant, open your profile, then **Security → Long-lived access tokens →
   Create token**. Copy it.
2. In the bridge, open the **Home Assistant** tab → **Instances** → **Add instance**.
   (**Settings → Integrations → Notifications → HA Instances** lists them too; its **Manage in Home
   Assistant** button opens this tab, where they are added, edited, disabled and removed,
   #845. The setup list's **Connect to Home Assistant** opens it as well.)
3. Fill in **Name**, **Base URL** (for example `http://192.0.2.20:8123`) and
   **Long-lived token**. Tick **Default** if this is your main Home Assistant,
   and leave **Enabled** ticked.
4. Press **Test**. It reports "token rejected" when Home Assistant refuses the token.
5. Press **Save**. The bridge starts listening for button taps on it straight away.

![The Add Home Assistant form: Name, Base URL, Long-lived token, Default and Enabled, with Test](../images/ha-setup-and-notifications/02-add-instance.png)

**Disable** on an instance (Home Assistant tab) keeps it, and its devices, but sends
nothing through it and stops listening on it.

The token is **write-only**. The bridge never sends it back to the browser: the list
shows **Token set** or **No token — reads will fail**, and an edit form shows the token
field as unchanged. It is stored in the bridge's database in plain text.

![Settings → Integrations → Notifications → HA Instances: the list, with Manage in Home Assistant](../images/ha-setup-and-notifications/01-ha-instances.png)

---

## 2. Check the connection

### The four setup checks

The **setup wizard**, at its **Home Assistant** step, checks the four things that decide
whether the bridge works with Home Assistant. They fail independently, and each has a
different fix. Each check is **pass**, **fail**, or **could not be determined**; the last
is not shown as a failure.

The checks are steps in order: below the first one that fails, the others read **Waiting
for the step above** until it passes. While the step is open they run again every 5
seconds, so they tick through as you fix each one; **Check again** runs them at once.

| Check | What it tests | Fix when it fails |
|---|---|---|
| MQTT broker connected | Publishing is on, and at least one gateway that publishes is connected to the broker. With no publishing gateway yet: "No gateway publishing yet", undetermined. | **Add-on with no broker:** "Install the Mosquitto broker app. The Bridge connects on its own once it is running." **Install Mosquitto** opens its page in Home Assistant in a new tab: press **Install**, then **Start**, and come back; the checks tick through on their own. <span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">From 0.5.89</span> The Bridge connects within about a minute, with no restart; before 0.5.89 a restart of the Bridge app was needed (#1192). With a broker but publishing off: turn it on from the **MQTT** tab. **pip or Docker:** set the broker on the **MQTT** tab, and run one (Mosquitto) if you have none. |
| Home Assistant connected to the bridge | The first enabled instance answers with its token. Shows "This Home Assistant" for the add-on's own instance. | Add one under **Home Assistant → Instances**. |
| Home Assistant's MQTT integration set up | Home Assistant has the MQTT integration loaded. | **Add-on, after Yes:** the Bridge adds it. Once the Mosquitto broker app runs, Home Assistant discovers MQTT and the Bridge confirms that discovery ("Added Home Assistant's MQTT integration for the Mosquitto broker."), only while Home Assistant has no MQTT integration; it is in the Audit Trail. If it can't: **Settings → Devices & services → Discovered → MQTT → Add**. **Otherwise:** **Settings → Devices & services → Add integration → MQTT**. |
| Bridge entities in Home Assistant | How many of this bridge's entities Home Assistant has, plus any left over from removed gateways. Counted per device, so it works however many leftovers there are. | Remove leftover devices in Home Assistant. |

![The setup wizard's Home Assistant step: the publish question and the four setup checks. Here no gateway publishes yet, and this test Home Assistant still holds entities from removed gateways](../images/ha-setup-and-notifications/03-wizard-ha-checks.png)

### The Notifications check

For notifications, use the **Notifications check** under **Settings → Integrations →
Notifications**. It answers "would a critical alert reach me?" See
[Troubleshooting notifications](#troubleshooting-notifications).

![The Notifications check on a Home Assistant with no phone yet: Phones and Last Test with buttons are Not set up, and Where critical alerts go fails until a phone is added](../images/ha-setup-and-notifications/04-notifications-check.png)

---

## 3. Add a notification device

A **notification device** is a name for one of Home Assistant's `notify` services on
one instance. A phone with the
[Home Assistant Companion app](https://companion.home-assistant.io/) has a service
called `notify.mobile_app_<device>`. That is the usual choice, and the only one that
shows buttons. Step by step, and how to reach it away from home: [Your phone,
notifications and access from away](phone-and-remote-access.md).

1. Open **Settings → Integrations → Notifications** (the **Notifications** tab), then **Companion Devices**.
2. Press **+ Add device**. It is disabled until you have an instance ("Add an HA
   instance first").
3. Fill in an **Alias**, such as "Phone".
4. Pick the **HA instance**.
5. Press **Discover** next to **Notify service**. The bridge lists every `notify.*`
   service on that Home Assistant, with its friendly name and when Home Assistant last
   saw it. A `_2` service that duplicates another is marked "duplicate of …"; pick the
   one without the suffix unless you know you need it. Use **filter services…** to find
   yours.
6. Press **Send test** to check that the phone receives it.
7. Press **Save**.

![The Add companion device form after Discover: the notify services this Home Assistant offers](../images/ha-setup-and-notifications/06-add-device-discover.png)

Each saved device has an on/off switch, an icon for its kind (phone, tablet, TV,
**Audio (spoken)** or other, guessed from the service name), **Edit**, **Test**, and remove. In **Edit**,
**Account** says whose device it is: one of the bridge's sign-in accounts (Settings →
Admin → Security), shown on the row as "name (role)". It is what **Send to → A role** uses; an
admin sets it. A device on an
instance that is switched off is marked **instance disabled**, and receives nothing.

**Audio (spoken)** devices are smart speakers: Alexa Media (`notify.alexa_media_*`),
Sonos, Google / Nest and HomePod. The row shows an **audio** badge; change **Type** in
**Edit** if the guess is wrong. A speaker can't show buttons, so it is never sent a
notification with buttons: critical alerts, Release / Keep and the test alert leave it
out, and their **Send to** doesn't list it. The auto-notify triggers you choose it for
still reach it. The text is sent as it is for a phone; shorter spoken text waits on the
shared notifications package
([franklinwh-ha-notify#12](https://github.com/david2069/franklinwh-ha-notify/issues/12)).

- **Test** sends one plain message straight to that service. It goes out even while the
  **Push notifications** switch is off.
- **Test with buttons** appears only on a `mobile_app_*` device. It sends "FranklinWH
  test" with **Yes** and **No**, then waits up to 2 minutes for your tap. The row then
  shows "Round trip works: you tapped Yes", or "No reply within 120 s". It goes the same
  way as every other notification, so it needs the **Push notifications** switch on. A
  pass proves the whole round trip: the bridge reaches Home Assistant, the phone shows
  the buttons, and the tap comes back. The last result is kept, and shown in the
  Notifications check.

![Companion Devices (taken on 2026-11-06 on a mock-only bridge): Phone and Tablet, each with Edit, Test and Test with buttons; Phone shows "Round trip works: you tapped Yes"](../images/ha-setup-and-notifications/05-companion-devices.png)

**Broadcast** sends one message to every enabled device.

---

## 4. What the bridge notifies you about

There are **two channels**: pushes to your notification devices, and Home Assistant's
own persistent notifications. One switch, **Push notifications** at the top of
**Settings → Integrations → Notifications**, covers both.

### What works where: support matrix

This matrix covers notifications. What the bridge publishes into Home Assistant over MQTT
is in [Home Assistant entities](ha-entities.md), with
[Energy dashboard](ha-energy-dashboard.md) for the Energy dashboard's slots and
[Dashboard card](ha-dashboard-card.md) for the ready-made card.

Each notification the bridge sends, and what it carries:

| Notification | Push to Companion app | HA persistent notification | Answer buttons | Text reply | Tap opens the bridge | "Open bridge" button | Critical (sound through silent) |
|---|---|---|---|---|---|---|---|
| aGate offline / online | Yes | Yes | — | — | Yes | — | — |
| aGate rebooted / back | Yes | Yes | — | — | Yes | — | — |
| Modbus TCP Server (aGate :502) down / up | — | Yes | — | — | — | — | — |
| Off-grid started / ended | Yes | — | — | — | Yes | — | — |
| Still off-grid: remind every | Yes | — | Stop reminders | — | — (a tap shows the buttons) | Open bridge | — |
| Battery dispatch (VPP / force) started / ended | Yes | — | — | — | Yes | — | — |
| Release / Keep a running force | Yes | — | Release, Keep | — | — (a tap shows the buttons) | Open bridge | — |
| Scheduled dispatch, after a restart | Yes | — | — | — | Yes | — | — |
| Battery SoC drops below / reaches | Yes | — | — | — | Yes | — | — |
| Bridge started / restarted / stopped | Yes | — | — | — | Yes | — | — |
| Daily health report | Amber or red | Every report | — | — | Yes | — | — |
| Weekly battery report | — | Yes | — | — | — | — | — |
| Today's solar won't fill the battery | Yes | — | — | — | Yes | — | — |
| Operating mode changed | Yes | — | Turn off | — | — (a tap shows the buttons) | Open bridge | — |
| aGate on 4G mobile / off 4G | Yes | — | Turn off | — | — (a tap shows the buttons) | Open bridge | — |
| Automatic Wi-Fi tries: still on 4G | Yes | — | Reconnect now, Not today | — | — (a tap shows the buttons) | Open bridge | — |
| Automatic Wi-Fi tries: paused | Yes | — | — | — | Yes | — | — |
| Critical alert | Yes | Yes | Acknowledge; Re-discover when the aGate is unreachable | — | — (a tap shows the buttons) | Open bridge | — |
| Scheduler: Run failed | Yes | Yes | Acknowledge | — | — (a tap shows the buttons) | Open bridge | — |
| Scheduler: Run missed, Run aborted, No reply to an actionable notification | Yes | — | — | — | Yes | — | — |
| Smart Dispatch task started / ended early | Yes | — | — | — | Yes | — | — |
| Actionable notification (a schedule's question) | Companion app only | — | Yes, No, or 2 to 4 of your own | One of your own buttons | — (a tap shows the buttons) | **Open bridge** by default; its **Add an Open button** | — |
| A schedule's notify action | Yes | — | — | — | Its **On tap, open**: the bridge by default | Its **Add an Open button**; none by default | — |
| Broadcast | Yes | — | — | — | Yes | — | — |
| Send test (Auto-notify triggers) | Yes | — | — | — | Yes | — | — |
| Test (a device's row) | Yes | — | — | — | — | — | — |
| Test with buttons | Yes | — | Yes, No | — | — (a tap shows the buttons) | Open bridge | — |
| Test critical alert | Yes | Yes | Acknowledge | — | — (a tap shows the buttons) | Open bridge | — |
| Cloud credentials rejected | — | Yes | — | — | — | — | — |
| Firmware updated, aGate moved | — | Yes | — | — | — | — | — |
| Gateway stopped (its aGate belongs to another gateway) | — | Yes | — | — | — | — | — |

- **Push to Companion app:** "Yes" also reaches other `notify.*` services, as text only.
  Speakers are left out of Release / Keep, critical alerts, Automatic Wi-Fi tries and the
  Settings tests. A **Test** on a device's row is sent straight to that device, so it has no
  tap target.
- **Tap opens the bridge** and **"Open bridge" button** are on the Home Assistant add-on
  only, and go only to phones on **This Home Assistant** (the one the add-on runs in).
  Phones on your other Home Assistant instances get the notification without them. Both
  open the bridge on its start page, never on a tab: Home Assistant doesn't pass the tab
  on. A notification with answer buttons has no tap target, so that a tap can show its
  buttons; see [Opening the bridge from a notification](#opening-the-bridge-from-a-notification).
- **A schedule's notification** chooses its own with **On tap, open**: the bridge (This
  Home Assistant only), a Home Assistant page (every instance) or none. See
  [A schedule's notification: On tap, open](#a-schedules-notification-on-tap-open).
- **Critical (sound through silent):** none. Every push is an ordinary one; it does not
  get past silent mode or Do Not Disturb.
- Warnings in the alert list are not pushed and make no Home Assistant notification; the
  triggers above (aGate on 4G mobile, Run missed) are separate from them.

Where each feature works:

| Feature | Companion iOS | Companion Android | Other `notify.*` services | HA persistent notification |
|---|---|---|---|---|
| Plain message | ✅ | ○ | ○ text only | ○ |
| Answer buttons | ○ | ○ | — | — |
| Text reply | ○ | ○ | — | — |
| Tap target, add-on, This Home Assistant (notifications without answer buttons) | ✅ opens the bridge on its start page, never a tab | ○ | — | — |
| Tap target on a notification with answer buttons | — none: a tap shows the buttons with **Show actions when tapped** ✅ | — none | — | — |
| Link button ("Open bridge"), add-on, This Home Assistant | ✅ opens the bridge on its start page, never a tab | ○ | — | — |
| Tap target and link button to the bridge, another HA instance | — not sent | — not sent | — | — |
| Tap target and link button to the bridge, pip or Docker | — | — | — | — |
| A schedule's **On tap, open**: a Home Assistant page (and its **Open in Home Assistant** button), any instance, any install | ○ | ○ | — | — |
| Critical alert (sound through silent) | — | — | — | — |
| Button limit | ○ the bridge sends at most 5 | ○ at most 3 shown | — | — |

✅ tested on a phone, and recorded · ○ supported, not phone-tested · — not supported.

- **Tested** on 2026-12-04 with an iPhone and the Companion app, on a test Home Assistant
  ([results](https://github.com/david2069/franklinwh-ha-notify/pull/16#issuecomment-7402303648)):
  a tap target of `/app/<slug>` opened the bridge. Measured again the same day on
  Home Assistant 2026.x: Home Assistant loads the add-on at its root for every form of
  `/app/<slug>` (`#control`, `/tab/control`, `?tab=control`), so the tab never reaches the
  bridge, and `/hassio/ingress/<slug>…` didn't load the add-on at all. With the Companion
  app's **Show actions when tapped** on, a tap shows a notification's buttons only when
  it has no tap target. Nothing has been tested on Android.
- **Install type:** with pip or Docker there is no setting for the bridge's own address,
  so there is no tap target and no link button to the bridge. A schedule's Home Assistant
  page works with any install.
- **Other HA instances:** the bridge's page, `/app/<slug>`, exists only on the Home
  Assistant the add-on runs in, so the tap target and link button to it are not sent to
  phones on any other instance.
- **Button limit:** Android shows at most 3 buttons. On a question with 3 of its own the
  **Open bridge** button is left off; with 4, the fourth is left off too.

### The Push notifications switch

It is off until there is a Home Assistant to send to. Adding the first HA instance that
connects turns it on; removing (or disabling) the last one turns it off. While one is set
up, the switch stays where you put it. On the add-on it is on from the start, because the
add-on adds its own Home Assistant.

**Off — no notifications are sent** means:

- nothing goes to your notification devices: the triggers, schedules, broadcasts, the
  scheduled-dispatch report, and every notification with buttons;
- no Home Assistant persistent notifications;
- critical alerts reach only the bridge's own window. Settings then shows **Critical
  alerts reach only the bridge UI**.

The per-device **Test** button is the one exception: it sends directly, to check a
device before or after saving it.

### Send to

Every notification that goes to your devices has a **Send to** choice:

- **All devices**, the default: every enabled device on an enabled instance.
- **Chosen devices**: tick one or more. A chosen device that is switched off, or on a
  switched-off instance, gets nothing.
- **A role** (Admins, Users or Viewers): the enabled devices whose **Account** has that
  role. Set each device's Account under Companion Devices first; a role no enabled device
  belongs to says so, and sends to no one.

You set it on each Auto-notify trigger, on **Critical alerts** and **Release / Keep a
running force** (the two rows under the triggers), and on a schedule's **Ask before
continuing** step. Devices that show buttons are marked **buttons**. **A role** is not
available on a schedule's step yet, and there is no Send to a single user.

![Auto-notify triggers with their defaults: Operating mode changed is on, aGate on 4G mobile and Still off-grid are off, then the Scheduler triggers and who notifications with buttons go to](../images/ha-setup-and-notifications/07-triggers-send-to.png)

### Opening the bridge from a notification

<span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.73</span>

Which notifications have a tap target and a link button, and on which phones it has
been tested: [What works where](#what-works-where-support-matrix).

On the **Home Assistant add-on**, tapping a notification with the Companion app opens
the bridge in Home Assistant, on its start page. A notification with answer buttons has
no tap target; it gets one more button, last: **Open bridge**.

| Notification | A tap | Last button |
|---|---|---|
| Without answer buttons: aGate offline / online, off-grid, SoC, dispatch, schedules, Smart Dispatch, bridge and health report, solar, broadcast, Send test | opens the bridge | none |
| With answer buttons: critical alerts, Release / Keep, Operating mode changed, aGate on 4G mobile / off 4G, Automatic Wi-Fi tries, Still off-grid, Run failed, Test with buttons, Test critical alert | shows the buttons (with **Show actions when tapped**, below) | **Open bridge** |
| A schedule's Actionable notification | shows the buttons | **Open bridge** by default; its **On tap, open** |
| A schedule's notify action | its **On tap, open**: the bridge by default | none by default |

**The tab is not passed on.** Home Assistant loads an add-on at its start page whatever
follows `/app/<slug>`, so the bridge can't open on the tab a notification is about. The
critical alert's own link (Troubleshoot, Open Network and so on) is in the bridge's alert
bar once it opens.

**Show actions when tapped (recommended, iPhone).** In the Companion app, open
**Settings → Notifications** and turn on **Show actions when tapped**. A tap on a
notification with buttons then shows its buttons (Acknowledge, Release, Yes, …) instead
of opening the app, so you can answer in one tap. This is why those notifications have no
tap target: the setting doesn't show the buttons on a notification that has one. Without
the setting, press and hold the notification to see its buttons.

**Several servers in the Companion app.** The app opens the bridge's page, a path like
`/app/<slug>`, on the server currently selected in the app, not on the one that sent the
notification. If your Companion app has more than one Home Assistant server, select the
one the add-on runs in before tapping **Open bridge** or a notification, or the page won't
be found.

Both go only to phones on **This Home Assistant**, the one the add-on runs in (Settings
shows it as "This Home Assistant"). The bridge's page exists only there, so a phone on
another Home Assistant instance gets the notification, with its answer buttons, but no
tap target and no **Open bridge** button. Without the add-on's own instance in the
bridge's list, no phone gets them.

The link button opens the page and sends nothing back; it is not an answer. Android shows
at most three buttons, so on a question with three or more of its own the link button is
the one left off.

With **pip or a container** there is no setting for the bridge's own address, so these
notifications have no tap target and no link button, as before. Speakers and other
`notify.*` services get the text only, and Home Assistant's persistent notifications are
unchanged.

#### A schedule's notification: On tap, open

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.73</span>

A schedule's notify action and its Actionable notification each have **On tap, open**,
under the message in the schedule editor:

| Choice | A tap opens | Sent to | Open button title |
|---|---|---|---|
| **Default (Scheduler)** | the bridge, on its start page | phones on This Home Assistant (add-on only) | **Open bridge** |
| **A bridge tab** | the bridge, on its start page: Home Assistant doesn't pass the **Tab** on | phones on This Home Assistant (add-on only) | **Open bridge** |
| **A Home Assistant page** | the **Page** you give, in Home Assistant, e.g. `/energy` or `/lovelace/0` | phones on every Home Assistant instance, with any install | **Open in Home Assistant** |
| **None** | the Companion app only | — | — |

An Actionable notification has answer buttons, so it has no tap target whatever the
choice: a tap shows its buttons. Its choice sets the Open button only.

**Add an Open button** adds the link button with that title. It is ticked on an
Actionable notification and unticked on a notify action, as before the choice existed;
a schedule saved without the choice keeps that. A Home Assistant page is a path in Home
Assistant: it starts with `/`, has no address (`https://…` or `//…`), no spaces and no
`javascript:`, and is at most 200 characters. Anything else is refused when you save,
with the reason in the editor, for example *HA action 1: on tap, open: a Home Assistant
page must start with /*. Export and Import carry the choice.

![On tap, open on a schedule's notification: A bridge tab, Battery, with Add an Open button (Open bridge) and the note that the tab is not passed on](../images/ha-setup-and-notifications/12-on-tap-open.png)

### Push to your notification devices

Every notification's title starts with **FWH Direct Bridge**, so you can tell it from
the Modbus Bridge's, and so does a title you write yourself (a schedule's **Notify**,
**Broadcast**).

Set these under **Settings → Integrations → Notifications → Auto-notify triggers**. Each
has a switch and a **Send to**; the two SoC triggers also have a threshold, and the
off-grid reminder an interval in minutes.

| Trigger | Default | Sent when | Message |
|---|---|---|---|
| aGate offline / online | on | The gateway stops or starts answering polls. A poll the aGate refuses (its login or power-flow read answers `result 1`) counts as not answering, and the log gives the reason. | "aGate is UNREACHABLE [gateway] — check network / WiFi / power." / "aGate is reachable again [gateway]." |
| aGate rebooted / back <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.79</span> | on | A reboot you asked for (Control → Gateway → **Reboot**): "aGate is rebooting … requested by &lt;user&gt; at HH:MM" when the aGate accepts it, then "aGate is back after 1 min 35 s" when it reads real values again, or "not back 10 min after a reboot". While it runs, **aGate offline / online** is not sent for it, and the top bar's connection pill says **Rebooting**. A tap opens Control (Network when it isn't back). | as described |
| Off-grid started / ended | on | The off-grid flag changes. The message says why, in the top bar's words: **user requested** (someone asked for off-grid) or **grid outage** (no request was made); **reason unknown** when that wasn't read. It also gives the SoC, stored kWh, home load and solar, and how long the battery will last at the **current** usage: SoC × **Battery capacity** (Automation constants) ÷ (home − solar − generator). An off-grid you requested runs only to the **Reconnect SoC**, when the aGate returns to the grid, so its time is to that. The FranklinWH app estimates from historical usage instead. Without a Battery capacity there is no estimate; when solar covers the home it says so. A grid outage also opens the `OFF_GRID_OUTAGE` alert (see [Alerts](#alerts)). | "Gateway went OFF-GRID [gateway] (grid outage) — running on battery: SoC 80%, stored 10.9 kWh, home 2.0 kW — about 5 h 26 min left at current usage." / "Gateway is back ON-GRID [gateway]." |
| Battery dispatch (VPP / force) started / ended | on | A dispatch is found active at start-up, one starts (from a VPP programme, the app, the Modbus Bridge, or a force from this bridge), or one ends. The message names the source and gives the site's power; "ended" says how long it ran when its start was seen (#173), and <span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.89</span> how it ended when this bridge ended it: "stopped by &lt;user&gt; from the Scheduler", "released by &lt;user&gt; (Battery)", "ran to the end (duration …)", "released by the watchdog: target reached …", "released from Home Assistant" or "released from a notification". When another controller ended it, nothing is added (#1181). | "FWH Direct Bridge · VPP dispatch active at startup" / "FWH Direct Bridge · Battery dispatch started (VPP)" / "FWH Direct Bridge · Battery dispatch ended" |
| Battery SoC drops below | off, 20 % | SoC crosses the threshold downward. | "Battery SoC dropped below 20% [gateway] (now N%)." |
| Battery SoC reaches | off, 100 % | SoC crosses the threshold upward. | "Battery SoC reached 100% [gateway] (now N%)." |
| Bridge started / restarted / stopped | on | The bridge starts or stops. A start after a clean stop is a **restart**: it says how long the bridge was down and, after an update, the version it came from. A start with no clean stop before it (first run, or a crash or power cut) is **started**. | "Bridge started (v0.5.36)." / "Bridge restarted (v0.5.36, updated from 0.5.35) after 1 min 35 s down." / "Bridge stopping (v0.5.36) — no polling or notifications until it starts again." |
| Daily health report amber or red | on | The 07:00 [health report](health-report.md) is amber or red. | "FWH Direct Bridge · Health amber" and the reasons. |
| Today's solar won't fill the battery | on | While solar is still forecast today, the solar left won't take the battery to 100 % ([Solar forecast](energy-and-costs.md#solar-forecast)). Once a day per gateway. | "Today's solar won't fill the battery [Home]: about 3.5 kWh left, and it needs 10.9 kWh to reach 100% (now 20%)." |
| Operating mode changed | on | The operating mode read from the aGate (its mode list) changes, between two readings that both name a mode — the mode itself, not only its name, including modes beyond the classic three such as Smart Energy Dispatch (the app's Energy Optimiser). From 0.5.86 a change made while the aGate was unreachable is notified once it is back (#1144). Button: **Turn off**. | "Operating mode changed [gateway]: Self-Consumption → Time-of-Use." |
| aGate on 4G mobile / off 4G | off | The **aGate is using 4G** alert opens or clears (both held 5 minutes, see [Alerts](#alerts)). Button: **Turn off**. | "aGate is using 4G mobile [gateway]: Wi-Fi is on standby." / "aGate is no longer on 4G [gateway]." |
| Automatic Wi-Fi tries: still on 4G, paused | on | The first [automatic Wi-Fi try](#automatic-wi-fi-tries) of a run, while the aGate is still on 4G. Buttons: **Reconnect now** (one try at once) and **Not today** (no more tries until midnight). Then once when the tries pause, with the reason. | "aGate still on 4G: On 4G for 30 min [gateway]. Trying to reconnect to Wi-Fi Home-2G now, …" / "Wi-Fi tries paused: Automatic Wi-Fi tries paused: Home-2G not seen in 3 scans [gateway]. …" |
| FranklinWH app messages | on | A new message appears in the FranklinWH app (Emergency Backup activated or deactivated, storm events and the rest), read from the FranklinWH cloud. Shown only while the FranklinWH cloud is signed in. See [FranklinWH app messages and Storm Hedge](#franklinwh-app-messages-and-storm-hedge). | "FWH Direct Bridge · App: Emergency Backup Activated" and the app's text. |
| Battery charging from the grid in Self-Consumption | on | The `GRID_CHARGE_SELF_CONSUMPTION` alert opens (see [Alerts](#alerts)). Once per episode. | "FWH Direct Bridge · Battery charging from the grid in Self-Consumption": "The battery is charging at 5.0 kW with 5.47 kW from the grid in Self-Consumption, and no TOU charge window, force, VPP or bridge schedule explains it. This is possibly Storm Hedge or a remote command. [gateway]" |
| Still off-grid: remind every | off, 15 min | While off-grid, every interval after **Off-grid started** (5 minutes to a day). It says why, as Off-grid started does: **user requested** (simulated off-grid you asked for) or **grid outage**, how long so far, and the same figures. Button: **Stop reminders**: none for that gateway until it is back on-grid. A restart keeps the count. | "Still OFF-GRID [gateway] (user requested) for 30 min — running on battery: SoC 80%, …" |

**Operating mode changed** is on by default from 0.5.69 (it was off). An install that
had already saved its notification settings keeps its choice.

**Turn off** switches that trigger off; its row then says "Turned off from a notification"
and when, until you turn it on again. On a phone that doesn't show buttons the message
comes without one.

A trigger fires on a **change** between one poll and the next, not on every poll. There
is no other rate limit; the off-grid reminder repeats at its interval.

#### Scheduler

Under the same triggers, the **Scheduler** group tells you about runs that didn't go as
planned (#581). Each has its own switch and **Send to**, and every message names the
gateway. Each also writes a warning to the bridge log (Logs) in the same words, whether or
not the push is on, and the schedule's activity has its own row.

| Trigger | Default | Sent when | Message |
|---|---|---|---|
| Run failed | on | A scheduled action fails. It is the `SCHEDULE_FAILED` critical alert's push, with **Acknowledge**: this switch and Send to steer that push; the alert window and the Home Assistant notification stay. | "Schedule 'Evening peak' failed on House (attempt 1): …" |
| Run missed | on | A schedule's window closes with no successful run. Also a `SCHEDULE_MISSED` warning in the alert list. | "Schedule 'Evening peak' missed its window [House]: 3 attempt(s), none succeeded." |
| Run aborted (stopped, deferred or ended early) | off | **Stop** on a schedule with a running dispatch; a run deferred to a higher-priority rule or a busy battery; a window ended early by its exit condition. | "Schedule 'Evening peak' did not finish [House]: stopped by hand." |
| Smart Dispatch task started / ended early | on | A [Smart Dispatch](hems/smart-dispatch.md) task starts (with the plan's reason), or ends early because its basis no longer holds. These end-early runs aren't also sent as Run aborted. | "'Smart Dispatch: Hold 07:00–15:00' ended early [House]: solar is more than the home uses, so the battery can store it." |
| No reply to an actionable notification | on | An [actionable notification](#actionable-notifications) got no reply in time, couldn't be delivered, or was lost in a restart. It goes to the devices the question went to (its Send to), else to this trigger's Send to. | "Schedule 'Evening peak' got no reply [House]: no reply in 10 min: skipped this run (if no reply: skip)." |

**Send test** at the top of the triggers sends a test to all enabled devices or to the
ones you choose. It says how many devices it reached, and when none, why: "No devices
are on", "No device chosen" or "Push notifications are off".

Also sent to every enabled device: after a restart that interrupted a **scheduled
dispatch**, when the restart policy is **notify** (the default is **release**), a message
titled "FWH Direct Bridge · Scheduled dispatch …". See
[Control → After a bridge restart mid-dispatch](control.md#after-a-bridge-restart-mid-dispatch).

**Recent notifications**, on the same page, shows the latest deliveries in a short list
that scrolls; **All in Logs** opens **Logs → Notifications** with every delivery, newest
first (#845). Deliveries are kept for 30 days.

![Recent notifications: time, message, and where it went (here no devices yet)](../images/ha-setup-and-notifications/08-recent-notifications.png)

![Logs → Notifications: every delivery, newest first](../images/ha-setup-and-notifications/11-logs-notifications.png)

### Home Assistant persistent notifications

These appear in Home Assistant's own notification panel, not on your phone. They go to
the **default** enabled instance (else the first enabled one); on the add-on that is
"Home Assistant (this add-on)". Only when no instance is set up do they fall back to the
add-on's Supervisor or, outside the add-on, to the `HA_URL` and `HA_TOKEN` settings.

| Event | Title | Message |
|---|---|---|
| The aGate stops or starts answering | FWH Direct Bridge · aGate | "aGate is UNREACHABLE (check network / WiFi / power)." / "aGate is reachable again." |
| The Modbus TCP Server (aGate :502) stops or starts answering this bridge's probe | FWH Direct Bridge · Modbus | "Modbus :502 is DOWN." / "Modbus :502 is back up." |
| Cloud credentials become invalid or locked | FWH Direct Bridge · Cloud credentials rejected | — |
| The firmware version changes | FWH Direct Bridge · Firmware updated | old → new |
| The aGate is found again at a new address | FWH Direct Bridge · aGate moved | "<gateway name> re-discovered on the LAN at <address>." Only an aGate with this gateway's own serial is adopted, never one another gateway uses. |

There is no per-event switch for these.

### Alerts

Alerts are the bridge's record of faults. They follow one spec shared with the Modbus
Bridge, so an automation that reads one bridge's codes works on the other. Each alert is
stored in the bridge's database and survives a restart. Every alert is also a line in
**Logs** (WARNING when raised, INFO when it clears or is acknowledged), whether or not it
reached anyone.

There are two kinds:

- an **event**, such as a command that was refused, stays open until it is acknowledged;
- a **condition**, such as the aGate being unreachable, is active while the fault lasts and
  is marked resolved when it clears. Acknowledging a condition stops the alert window,
  not the red bar; **Dismiss** hides the bar until it clears.

What raises one today:

| Code | Kind | Severity | Raised when | Clears when |
|---|---|---|---|---|
| `GATEWAY_UNREACHABLE` | condition | critical | Polls of the aGate have failed for 5 minutes | Polls have succeeded for 2 minutes |
| `AGATE_ON_4G` | condition | warning | The aGate answers locally, but reaches the internet over 4G (its own report, or the FranklinWH cloud's), for 5 minutes. The message names the aGate and points to Network | It is back on Wi-Fi or Ethernet for 2 minutes, or the LAN is down (that is `GATEWAY_UNREACHABLE`) |
| `AGATE_STILL_ON_4G` | condition | warning | Still on 4G after the gateway's threshold (Network → Link history, default 30 min). The message says whether Wi-Fi or Ethernet is available and the Wi-Fi signal. Not on a site set as 4G only | It leaves 4G for 2 minutes |
| `AGATE_4G_DOWN` | condition | critical | On a site set as **This site uses 4G only**, its 4G isn't active for 5 minutes | 4G is active for 2 minutes |
| `LIVE_DATA_MISSING` | condition | critical | No live power reading for 2 minutes | Readings for 1 minute |
| `MQTT_DOWN` | condition | warning | The MQTT broker has been disconnected for 5 minutes, on a gateway that publishes | Connected for 2 minutes |
| `HA_UNREACHABLE` | condition | warning | Home Assistant has failed to take an alert notification for 5 minutes | One goes through and 2 minutes pass |
| `WORKER_STALLED` | condition | critical | A background worker stops responding or crashes (Health → Workers). A worker that is deliberately backing off, such as the cloud status check while the FranklinWH cloud link fails, is not stalled until it misses the beat it announced | Every worker for that gateway is beating again |
| `COMMAND_REFUSED` | event | critical | The Audit Trail records a control as failed or refused. Cloud sign-ins are not counted. <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.94</span> When nothing answered, its title is **Command timed out (outcome unknown)**, since the aGate may still have applied it; the code stays `COMMAND_REFUSED` (#1105) | Acknowledged |
| `SCHEDULE_FAILED` | event | critical | A scheduled action fails | Acknowledged |
| `SCHEDULE_MISSED` | event | warning | A schedule's window closes without a successful run (#581) | Acknowledged |
| `GRID_CHARGE_SELF_CONSUMPTION` | condition | warning | For 10 minutes the mode is Self-Consumption and the battery charges at more than 1 kW while more than 1 kW comes from the grid, and no TOU charge window, force from this bridge, VPP (1707 programme 9) or bridge schedule explains it. The message gives both figures and says this is possibly Storm Hedge or a remote command; when the FranklinWH cloud reports an active storm it says so instead. Works without the cloud | It stops for 2 minutes |
| `OFF_GRID_OUTAGE` | condition | critical | The aGate is off-grid with no off-grid request (the top bar's `OFF-GRID · OUTAGE`, the same reading the off-grid notification words as **grid outage**). Opens at once. An off-grid you requested is not an alert, only the notification; nor is one whose reason wasn't read | The grid is back, or the off-grid is one you requested, for 2 minutes |
| `FIRMWARE_CHANGED` | event | critical | The aGate's firmware version differs from the last one seen on this gateway, including an update while the bridge was stopped or restarting. The message gives both versions. | Acknowledged |

The same event again within 10 minutes is added to the open alert (its count goes up)
rather than raising a new one. The other codes in the shared list (`COMMAND_UNCONFIRMED`,
`WRITE_IGNORED`, `RESTART_DURING_COMMAND`, `EXTERNAL_SETPOINT`, `DATA_MISSING_PARTIAL`,
`INTERNAL_ERROR`) are defined, but nothing in this bridge raises them yet.

**In the bridge.** A critical alert opens a window that stays until it is acknowledged.
It shows what happened, when (in the site's time), what it means and what to do. When your
device is in a different time zone from the site, alert and Troubleshoot times carry the
site's zone, for example "12:29 pm UTC+11" (the aGate reports an offset, so that is usually
how it is named); in the same zone they show no label. Tick
**I understand** for each alert, then **OK**. Escape and clicking outside do not close it. Until every box is ticked, the line next to **OK** says how many are left ("1 left to tick: show"); clicking it scrolls to the first one, which may be out of view.
An alert raised while no browser was open, by a schedule for example, is shown on the next
visit, and a condition that came and went shows as "09:54–13:27, resolved". While an
acknowledged condition is still active, a bar stays under the top bar, naming the gateway
and giving the full message. Its **×** dismisses it for everyone until the condition clears;
a new occurrence shows again. **Dismiss** in the list does the same and also acknowledges
the alert, which stays in the list until it resolves. A badge in the
top bar counts open alerts and opens the list, where warnings are acknowledged. The
acknowledgement applies for everyone. Each alert in the list starts with a line giving its
severity, a short time (for example `15 Nov 2:30–3:32 PM`) and its state (resolved,
ongoing, or how many times it fired), with **Acknowledge**. The title and the message
follow on their own lines.

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.94</span>
**Several at once** (#1230). Above the list, the total and a count for each severity
(Critical, Warning), then a **Severity** drop-down: untick a severity to hide its alerts.
Each alert has a checkbox, and **Select all** ticks every alert shown. **Acknowledge
selected** and **Dismiss selected** act on the ticked alerts that are shown, each by the
same rules as its own buttons: a critical alert is acknowledged only in its window
(**I understand**), and only an ongoing condition can be dismissed. The number on each
button is how many of the ticked alerts it will act on. The result stays at the top of the
list, for example "Acknowledged 4. Skipped 1: already acknowledged (1)."

Once the fault has cleared but has not yet held for its "Clears when" time, the bar turns
amber and says so: "Reconnecting — confirming (resolves in 95 s)" for an unreachable aGate.
When the link dropped more than once during the alert, the bar adds the count, for example
"dropped 2× in 25 min". Tapping the bar for `GATEWAY_UNREACHABLE` or `AGATE_ON_4G` opens
[Troubleshoot](#troubleshoot); the alert window and the list have a **Troubleshoot** link too.

**In Home Assistant.** Each critical alert creates a persistent notification with the id
`fwh_dc_alert_<id>`, whether or not a notification device is set up. It needs a Home
Assistant instance (step 1) and the **Push notifications** switch on. If Home Assistant
does not answer, the bridge keeps retrying, waiting longer each time up to 10 minutes.
Acknowledging the alert in the bridge dismisses the notification. **Dismissing it in Home
Assistant does not acknowledge the alert**: the bridge stays the record.

**On your devices.** The alert is also sent, with **Acknowledge**, to the devices chosen
under **Critical alerts → Send to**. On `GATEWAY_UNREACHABLE` there is also
**Re-discover**, which asks that gateway to search the LAN for the aGate again. It is
sent once, even when the Home Assistant notification fails or has nowhere to go; retries
of that notification do not send it again. The buttons work for an hour. When none of the
chosen devices can show buttons, the alert reaches Home Assistant only. It is an ordinary
push notification, not a critical one: it does not get past silent mode or Do Not
Disturb. Warnings are not
sent to devices.

With the switch **off**, no Home Assistant notification is made, and each one skipped is
recorded as "skipped: HA channel off". The bridge's alert window still opens; it never
depends on the switch.

Each gateway's device in Home Assistant also gets **Bridge problem**, a diagnostic
`problem` binary sensor that is on while any alert for that gateway, or for the bridge
itself, is open. Its attributes list the open alerts. It stays readable while the aGate
is offline.

A separate device, **FranklinWH Direct Connect Bridge**, has one **Bridge heartbeat**
timestamp, sent every minute while MQTT publishing is on and connected. If the bridge
itself stops, the heartbeat stops moving, which an automation can watch for (for
example, "heartbeat older than 5 minutes → notify").
Its **Bridge Version** sensor gives this bridge's version, with the install type,
platform, integrations in use and library versions as attributes
([the bridge's own device](home-assistant.md#the-bridges-own-device)).

Closed alerts are kept 90 days; open ones are never removed.

#### Recent notifications

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

Alerts are faults that stay open; notifications are things that happened. The **Open
alerts** list ends with **Recent notifications**: what the bridge sent in the last 24 hours,
newest first, from the delivery log. Each send is one row, however many devices it went
to: the time (the site's time), **Sent**, **Failed** (or **Failed on** the devices it
missed) or **Not sent** when it reached no device, then the title and the message. With
none it says "No notifications in the last 24 hours." **All in Logs** opens **Logs →
Notifications**, the full log. It is read-only, and the badge still counts open alerts
only.

### FranklinWH app messages and Storm Hedge

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.74</span>

Storm Hedge can put the aGate into Emergency Backup charging while its operating mode
still reads Self-Consumption: on 2026-12-04 a site charged at about 5 kW from the grid for
over two hours, and only the FranklinWH app said why (#420, #1047). Two things cover it:

- **With the FranklinWH cloud signed in** (Settings → Integrations → FranklinWH Cloud API),
  the bridge reads the app's message log and the storms in progress with each cloud status
  check (every 5 minutes by default), on the same sign-in and with the same back-off. A new
  message is sent as **FranklinWH app messages** (title "FWH Direct Bridge · App: …"
  and the app's text) and listed in **Logs → FranklinWH app messages**, newest first,
  with times on the aGate's clock (the cloud gives them in UTC) <span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>.
  Messages are kept by the app's message id, so a restart never sends one again; the
  first read only records the messages already in the app. A storm in progress turns on
  **Storm Hedge Active** in Home Assistant ([entities](ha-entities.md#storm-hedge-and-franklinwh-app-messages)).
  A read FranklinWH answers with 400 is not tried again until the bridge restarts.
- **Without the cloud**, the `GRID_CHARGE_SELF_CONSUMPTION` alert above notices the grid
  charge itself, and **Battery charging from the grid in Self-Consumption** sends it once
  per episode. It names Storm Hedge or a remote command as possible causes, not as fact.

Both triggers are on by default; turn either off under **Auto-notify triggers**. The
switch stops the notification; the alert and the Logs list stay.

#### Message categories

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

Each message has the FranklinWH app's category, shown in **Logs → FranklinWH app messages**
and as the `category` attribute of **Last FranklinWH Message**. The names are the app's own,
from its notification settings (franklinwh-cloud `get_notification_settings`): for example
*Grid outage*, *Generator*, *Storm* and *High load*, each with its event codes. The bridge
finds each message's event code with `get_messages_by_type`, whose message ids are the same
as the app's message log:

- When the cloud is signed in, and then daily, it reads the category list and asks for the
  messages of event codes 1 to 60, newest first, 20 a page, until a page holds only
  messages it already knows. Usually one or two requests each.
- In between, only a new message it doesn't know yet is looked up (one request).
- A message with no gateway (a promotion) is a **FranklinWH announcement**; a message the
  cloud doesn't place in a category is **Other**. The message's `type` is kept too.

Both lists are kept in the bridge's database, so a restart doesn't read them again until
the next sign-in or day. The messages are only ever read.

#### The aPower model table

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.76</span>

On the same sign-in, and then daily, the bridge reads the FranklinWH cloud's aPower model
table (`get_power_cap_config_list`): each model code (`peHwVersion`) with the model's name,
rated capacity and charge and discharge power. It names each aPower from its model code and
sets the battery capacity and limits from it; see
[System Setup](tour.md#settings-by-sub-tab) for how the model is chosen without the cloud.

From 0.5.75 a schedule can use them too: `storm.active`, `app_message.last`,
`app_message.last_time`, `app_message.age_min`, `app_messages.new` and `alert.grid_charge_self` (see
[Scheduler values](scheduler/conditions.md#franklinwh-cloud)), and the **Storm Hedge:
notify** template.

### Troubleshoot

Troubleshoot opens from the bar and from a `GATEWAY_UNREACHABLE` or `AGATE_ON_4G` alert. A
check of the LAN alone cannot see an aGate on 4G: on 2026-11-13 one kept answering on the LAN
while its internet went over 4G (its Wi-Fi had no route out). So the panel puts two views
together:

- **Connection** — the bridge's own link to the aGate on the LAN, and, when a FranklinWH
  cloud account is set up (Settings → Integrations), what the cloud says the aGate is
  connected through: Wi-Fi, Ethernet or 4G, or offline. The verdict reads, for example,
  "aGate is using 4G — Wi-Fi is on standby" (4G is the aGate's active link; it does not
  say why it left Wi-Fi), "aGate is online via 4G (cloud) but not on
  your LAN — it has left Wi-Fi" or "aGate is offline everywhere". The cloud is asked when the
  panel opens and on **Check again**, never in the background. Only the connection type
  and status are read, plus the name of the Wi-Fi network the aGate stores. On the cloud
  route its password is never read into the bridge; on the LAN route the Direct Connect
  library reads it and sends it straight back (see
  [Getting the aGate back on Wi-Fi](#getting-the-agate-back-on-wi-fi)). Under the verdict it says whose reading it rests on: the
  FranklinWH cloud just now, or, when the cloud is not set up or didn't answer, the aGate's
  own report (1118 `currentNetType`, read every 10 minutes) with the time it was read. An
  aGate report older than two reads is not used. The LAN line says "not answering lately"
  as soon as there has been no good poll for three poll intervals (at least 2 minutes),
  the same rule as the Health check's last good poll, even before the link is marked down.
  A cloud call that failed reads "asked, no answer".
- **Health check** — LAN reachability (ping), the local API on :9000, the aGate's own cloud
  link (1118 `awsStatus`) and the last good poll, each pass or fail. It does not touch the
  Modbus TCP Server (aGate :502).
- **Open Network** — the Network tab, for the full picture.
- **Reconnect to Wi-Fi** — shown when the aGate is on 4G. Admins only; it runs when pressed
  (before 0.5.50 it asked you to type `RECONNECT`). **Route** says which way it goes:
  - **Your LAN (Direct Connect)** when the aGate answers on your LAN, the usual 4G case. It
    needs no cloud account, and **Choose another network…** is there too. See
    [Getting the aGate back on Wi-Fi](#getting-the-agate-back-on-wi-fi).
  - **FranklinWH cloud** when it doesn't, as before: the cloud puts the aGate back on the Wi-Fi
    network it already stores, with the password it already stores (franklinwh-cloud
    `switch_to_wifi(ssid, password=None)`). It refuses first when no other connection would
    remain, then waits up to 3 minutes for the link and is not retried. The result stays in
    the panel.

  Each attempt is in the Audit trail.
- **Use the FranklinWH app** — shown when neither route is possible (no cloud account and the
  aGate isn't answering on your LAN), or when a reconnect is refused, not confirmed, or the
  stored network has changed. The steps are for iOS or
  Android, one at a time: Settings → Network → Wifi → Configure, choose your network, enter
  the password, and wait up to 5 minutes.
- **Steps** — only those that fit what the bridge sees: **power** only when the aGate
  answers nowhere (not on your LAN and not via the cloud); **router** when it has no
  internet; **Wi-Fi** when it is on 4G. With the aGate
  online there are none, and the section isn't shown.

The bridge also watches for 4G by itself: every 10 minutes its network read asks the aGate
which link it uses (1118 `currentNetType`), and raises `AGATE_ON_4G` when that is 4G while
the LAN works.

#### When the 4G alerts clear

<span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.75</span>

`AGATE_ON_4G` and `AGATE_STILL_ON_4G` follow the aGate's own report of the link it uses
(1118 `currentNetType`). Besides the 10-minute read, the bridge takes that report:

- whenever **Network** reads the aGate's interfaces (when the tab opens, **Run probes**, **Re-run probes**);
- about 45 seconds after a reconnect reports *connected*: **Reconnect to Wi-Fi** (either
  route), an [automatic Wi-Fi try](#automatic-wi-fi-tries), or **Choose another network**.
  The reconnect's own result never clears an alert; only this reading does.

When the reading says Wi-Fi or Ethernet, the alerts are held for their usual 2 minutes from
that reading, then clear, and **Link history** stops showing "On 4G since". A reading that
still says 4G keeps them open, timed from the start of the 4G run. The bridge never decides
the link from the aGate's cloud, network or router status flags. Before 0.5.75 only the
10-minute read counted, so the alerts could stay open about 12 minutes after the aGate was
back on Wi-Fi.

### Getting the aGate back on Wi-Fi

When the aGate falls back to 4G it often still answers on your LAN: its Wi-Fi is joined but
has no route out. The bridge can then put it back on Wi-Fi over the LAN itself, through the
Direct Connect library (franklinwh-direct-connect-api 0.10.0 `network`), with no FranklinWH
cloud account. This is on **Network → Gateway to cloud**, and in Troubleshoot when its Route is **Your LAN
(Direct Connect)**.

- **The strip** — aGate → the link in use (Wi-Fi, Ethernet or 4G, from the aGate's 1118
  `currentNetType`) → Internet. The left tick or cross is the aGate's own side (its link to
  the router or mobile network); the right one is the internet past it.
- **Ethernet, Wi-Fi and 4G** — each coloured by state: green active, blue available
  (standby), red down (switched on, no link), grey off. These are the states the Topology
  and the Home Assistant `net_if_*` entities use. A row opens **Interfaces**.
- **Saved network** — the name of the network the aGate stores, its signal in the last scan,
  and what takes over if Wi-Fi fails (the library's check: another link must stay available).
  <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">From 0.5.89</span>
  After a Wi-Fi change it shows **Joining &lt;network&gt;** until the aGate has joined, then the
  new name, without refreshing the page. The **Wi-Fi** row reads **Active · &lt;network&gt;**
  while Wi-Fi is the link in use, as does the Wi-Fi chip on **Overview**. The aGate keeps one
  Wi-Fi network, so the network it is on is the saved one. The bridge reads the name every
  10 minutes with its other network reads, and after a change; it keeps the name only, never
  the password the aGate sends with it.
- **Reconnect to &lt;network&gt;** (admins) — sends the saved network back to the aGate, as the
  FranklinWH app's Confirm does. The dialog shows each step: the check, the network sent,
  the aGate joined with an address, then up to 3 minutes for its internet to move off 4G.
  The result stays in the dialog until you close it. If it isn't confirmed in 3 minutes it
  says so and is not resent; **Try again** sends it once more, only when you press it.
- **Choose another network…** (admins) — the aGate scans (about 15 seconds; **Scan again**
  repeats it), so the list is what the aGate hears, not what your phone hears. Each network
  shows its signal and a lock when it needs a password; one under 30 % is shown as too weak
  and can't be chosen. **Type its name** is for a hidden network: it is never in a scan, so the check
  doesn't pass and **Connect** stays off. Below the password is **Check before sending**:
  another link takes over if this fails, and the signal is at least 30 %. **Connect** stays
  off until both pass. The progress and the result show in the same dialog as Reconnect.
  <span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.81</span>
  **Connect** also stays off, with a line saying why, while the password can never work:
  Wi-Fi passwords are 8 to 63 characters, or a 64-character hex key (#1106).

**Passwords.** To reconnect, the library reads the saved password from the aGate (1111) and
sends it straight back. A password you type in Choose another network is sent to the aGate
once. Either is held in memory for that one call: it is never stored, logged, put in the
Audit trail, returned to the browser or shown in an error. A send is never repeated by
itself.

#### Automatic Wi-Fi tries

**Reconnect automatically** on Network → Gateway to cloud is on for each real gateway (off for a mock).
When **aGate still on 4G** holds (the threshold under Network → Interfaces → Link history, 30
minutes by default) and the aGate answers on your LAN, the bridge tries to put it back on
its saved network:

- **Every try scans first.** Nothing is sent when the scan finds no Wi-Fi networks, the saved
  network isn't in it, or it is under 30 %, and the library's check runs before any send.
  A send is the same as **Reconnect to &lt;network&gt;**: once, never repeated.
- **Connected is checked, not taken on trust** <span class="fwh-pill fwh-pill--changed">Changed</span> <span class="fwh-pill fwh-pill--version">0.5.79</span>:
  a send that connects shows **Checking** ("Connected in 21 s · checking it stays on Wi-Fi
  for 5 min"). After 5 minutes one network read asks the aGate which link it uses. Still
  Wi-Fi: "Stayed on Wi-Fi for 5 min: reconnected", and the run starts over. Back on 4G
  (then, or any time in the 5 minutes): "Back on 4G N min after connecting: counted as a
  failed try", so the back-off and the pause below apply. No answer to the read within 10
  minutes: "Couldn't confirm it stayed on Wi-Fi", counted neither way.
- **Back-off:** 30 minutes, then 1 hour, 2 hours and 4 hours between tries, and at most 4
  tries a day. **Next try** shows when, and how many today.
- **Pause:** after 3 tries in a row whose scan failed, or 2 sends in a row that didn't
  connect, the tries stop until someone acts. They don't start again at midnight. One
  notification says why, and the card shows **Paused** with the reason:
  "Home-2G not seen in 3 scans", "Home-2G too weak in 3 scans", "the aGate's scan found no
  Wi-Fi networks 3 times. Is the router on?", "Home-2G didn't connect twice" or "Home-2G
  didn't stay connected twice".
  **Resume automatic tries** (admins) starts again from the first step.
- **Starts over** from the first step when the aGate is back on Wi-Fi by any route, a
  Reconnect or Choose you press succeeds, you press Resume, or the saved network changes.
- **Notifications:** the first try of a run sends "aGate still on 4G" with **Reconnect now**
  and **Not today** (no more tries until midnight), through
  [Actionable Notifications](#actionable-notifications); a pause sends one more. Both
  follow the **Automatic Wi-Fi tries** trigger.
- **Never** on a site set as **This site uses 4G only** (no scans, tries or notifications;
  the card says so and links to the setting), and not when the aGate has no saved Wi-Fi
  network. **Reconnect** and **Choose another network…** stay there for admins.
- **Recent** lists the last tries: the scan, whether anything was sent, and how it ended.
  Each try is also in the Audit trail as **Automatic Wi-Fi try**.

### Release or Keep a running force

When the bridge finds a battery force running that it did not start, it asks whether to
release it:

- a VPP or force dispatch **active at start-up**, while the **Battery dispatch** trigger
  is on;
- a **scheduled dispatch** interrupted by a restart and left running, with the restart
  policy set to **notify**.

**Release** releases the force on that aGate, as the top-bar Release does. **Keep** leaves
it running. The buttons work for 15 minutes. The question goes to the devices chosen
under **Release / Keep a running force → Send to**. When none of them can show buttons,
the bridge sends the plain message instead.

**Release** acts only on what was asked about. If this bridge has started a force on that
aGate since the question was sent (a schedule, say), the tap leaves it running and the
answer is "not released: a different force is running". A VPP found at start-up is checked
on the local channel, as it was found: if it has ended, the answer is "already released";
if it is still running but is not a Modbus force (the aGate's WSet is off), the bridge
writes nothing and answers "not released: the VPP is not a Modbus force this bridge can
release". The answer is in **Recent notifications** and the bridge log.

---

## 5. Notifications from a schedule

A schedule can send to a notification device, either as its main action or as one of its
**Home Assistant actions**. Home Assistant actions run on entry, on exit, or both, and
each can have its own condition (**guard**). See
[Scheduler → Home Assistant actions](scheduler/actions.md#home-assistant-actions).

In the schedule editor: **Home Assistant actions (optional) → + notify**, then pick the
device, and set a title and a message. `%sensor.id%` in the text is replaced with the
live value, or `?` when there is none. Write `%%` for a literal `%`.

You don't need to remember the codes. The **{x}** button beside every such field (the
notify title and message (an **Actionable notification**'s question too), and a raw service's
entity and data) opens a searchable list of the same sensors as the condition picker,
with each one's value now. Tap a row to put its code where the cursor was. Some useful
ones: `%battery.soc_pct%`, `%grid.power_w%`, `%schedule.name%`, `%run.phase%` (`fire` or
`exit`) and `%run.at%`.

### Worked example: tell me about the evening peak

The built-in template **Peak window — notify start & end** sends a message at 16:00 and
another at 21:00: "fire: SoC 74.2%, grid -350W", then "exit: …". It has no battery
action, so it never competes with another schedule for the gateway. To be told only
when the battery is low at the start of the peak, add a guard to the notify action:
**Battery SoC < 50**.

A notify step that cannot be sent is skipped, and the schedule's log says why: "device
no longer exists", "'Phone' is switched off", or "has no HA instance".

### Actionable notifications

Which phones show buttons and a text reply: [What works where](#what-works-where-support-matrix).

A schedule can ask you on your phone before its action runs. In the schedule editor, add
a notification under **Home Assistant actions** (**+ notify**) and tick **Actionable
notification**. It goes **On entry**, and the action waits for your answer. A schedule
has one; its other notifications stay plain messages.

| Field | What it does |
|---|---|
| **Message** | The question, with **{x}** values filled in when it is sent, for example `SoC is %battery.soc_pct%%. Charge now?`. The title is the schedule's name and the gateway. " (reply within N min)" is added at the end. |
| **Buttons** | **Yes** (runs the action) and **No** (skips this run), unless you press **Use my own buttons**. Then give 2 to 4 buttons, each with its own label, and set each to **Runs the action** or **Skips this run**. |
| **Text reply** | At most one of your buttons can take a text reply: the phone asks for text when it is tapped. What you type becomes the answer. |
| **Wait for a reply (minutes)** | 5 in a new schedule. It must fit the schedule's window: a reply after the window closes could not run the action. A schedule with no duration has a 1-minute window; **Always** has no window and takes any wait. |
| **If no reply** | **Skip this run** (the default) or **Continue**. |
| **Send to** | **All enabled phones**, or **Chosen phones**. Only Companion apps (`mobile_app`) show the buttons, so only they are asked and listed; a switched-off one shows "(off)", and one removed since it was chosen shows "(removed)" so you can untick it. A removed device never stops the schedule from saving; it is just not asked. |

Under Send to, **Asks:** names the phones the question goes to, and the schedule's other
notifications are named below it. The
schedule list and **Explain** name the asked devices too, and the schedule's log says
`asked "…" on Phone, Tablet`. Home Assistant doesn't say which phone a tap came from, so
the log records the answer, not who gave it.

With the schedule's notify actions (section 5), there are no double messages:

- the **On entry** messages go once the answer runs the action, once per run, even when
  a failed action is retried;
- a run the answer (or **If no reply: Skip**) skipped sends neither its On entry nor its
  On exit messages; the log says `On exit actions not sent: Ask skipped this run`.

Schedules saved with the old **Ask before continuing** step, or with **Notify (Home
Assistant)** as their battery action, are moved over when the bridge starts: the Ask
becomes the Actionable notification and the Notify action an **On entry** notification.
An import or an API call in the old shape is moved over the same way.

Here it is filled in by the **Off-grid (user requested) for 30 min — ask** template, sent to the Phone only:

![A notify row ticked Actionable notification: the question, two own buttons, wait 5 minutes, skip if no reply, Send to Phone](../images/ha-setup-and-notifications/09-schedule-ask.png)

The question is sent once per run, when the schedule's window opens. While it waits, the
schedule shows **holding**, and other schedules carry on. Then:

- a tap on a button that **runs the action**: the action runs, and the log says
  `answered Yes`;
- a tap on a button that **skips this run**: the run is recorded as skipped;
- no tap in time: **If no reply** decides.

A tap made while the bridge is restarting, or while its connection to Home Assistant is
dropped, never reaches it (see [How buttons work](#6-how-buttons-work)), and counts as no
reply. With **Continue**, a **No** tapped then lets the action run. For a question
before an action that changes the battery or the operating mode, choose **If no reply:
Skip this run**.

**If no reply** also decides, at once, when nobody could be asked: no device in **Send
to** shows buttons, the send failed, or the **Push notifications** switch is off. The
schedule's log says which.

**The answer.** The label of the button tapped, or the text typed for a text reply, is
the **Ask: answer** sensor (`%ask.answer%`) for the rest of that run. Use it in exit
conditions and Home Assistant action guards, and in notify messages. See
[Scheduler → Conditions](scheduler/conditions.md).

```mermaid
sequenceDiagram
    participant S as Scheduler
    participant B as Bridge
    participant H as Home Assistant
    participant P as Phone (Companion app)
    S->>B: Window opens: ask the question
    B->>H: Notification with buttons, to each Send to device
    H->>P: Push notification
    Note over S: Schedule shows "holding"
    alt You tap a button
        P->>H: Tap
        H-->>B: The tap, over the bridge's WebSocket
        B->>S: The answer
        S->>S: Runs the action, or skips this run
    else No tap within the wait
        B->>S: No reply
        S->>S: "If no reply": continue or skip
    end
```

### Ask templates

**Templates** on the Scheduler tab has eight that ask before acting. Each watches its
conditions all the time and asks once when they become true, waits 5 minutes, and skips
when there is no reply. Change the thresholds, buttons and Send to as you like.

![The Scheduler's Templates dialog showing the Ask templates; on a site without the Modbus client the charge and export ones are greyed](../images/ha-setup-and-notifications/10-ask-templates.png)

| Template | Asks when | Buttons | Action |
|---|---|---|---|
| Off-grid (user requested) for 30 min — ask | You put the system off-grid 30 minutes ago | Go back on-grid / Stay off-grid | Back on-grid |
| Off-grid (grid outage) for 30 min — notify | The grid has been out for 30 minutes | Acknowledge / Dismiss | None |
| Cheap wholesale price — ask to charge | Wholesale price ≤ 5 c/kWh | Charge / Not now | Charge from the grid to 90 % |
| Cheap tariff import rate — ask to charge | Import rate ≤ $0.05/kWh | Charge / Not now | Charge from the grid to 90 % |
| Price spike — ask to export | A price spike (Billing & Utilities → Dynamic tariff), battery at or above the min discharge SoC | Export / Hold | Discharge, down to 20 % |
| High tariff feed-in rate — ask to export | Feed-in rate ≥ $0.50/kWh, battery at or above the min discharge SoC | Export / Hold | Discharge, down to 20 % |
| Demand charge window — ask to self-consume | The demand window opens, battery at or above the demand-charge min SoC | Self-consume / Leave it | Self-Consumption for the window, then the previous mode back |
| Battery export bonus — ask to export | The bonus window opens | Export / Hold | Discharge, down to 30 % |

The off-grid templates use two sensors: **Off-grid reason** (`%grid.offgrid_reason%`:
"user requested", "grid outage" or "unknown") and **Off-grid for**
(`%grid.offgrid_min%`). The templates that charge or discharge need Modbus.

---

## 6. How buttons work

Which notifications have buttons, and where they work: [What works where](#what-works-where-support-matrix).

Every notification with buttons works the same way:

- Each send is one question with its own id. The buttons carry that id, so the tap is
  matched to the question on iOS and on Android.
- A question has a time limit: 2 minutes for **Test with buttons**, 5 minutes for **Test
  critical alert**, 15 minutes for **Release / Keep**, 1 hour for an alert, and the wait
  you set for an **Actionable notification**. A tap after that is recorded as expired and does
  nothing.
- A question takes one answer. A second tap, on the same phone or another, does nothing.
- **Open questions survive a bridge restart.** A tap within the time limit after a
  restart works as it would have before. A schedule waiting for a reply waits only for
  the time left, uses a reply given before the restart, and never asks twice.
  Releasing a force that has already ended, or acknowledging an alert someone already
  acknowledged, does nothing and is logged.
- **A tap made while the bridge is down, or while its connection to Home Assistant is
  dropped, is lost.** Home Assistant does not resend it. The question stays open, so tap
  again once the bridge is back; if nobody does, it is treated as no reply.
- Each send and each tap is recorded in the bridge's database, whether or not it went
  through.
- If the connection to Home Assistant drops, the bridge reconnects, waiting 2, 5, 10, 30,
  then 60 seconds between tries.

```mermaid
flowchart LR
    T["Trigger: alert, running force, schedule, or test"] --> Q["Bridge makes a question with an id"]
    Q --> D{"Send to devices that show buttons?"}
    D -->|"none"| X["Plain message, or no push"]
    D -->|"yes"| N["Notification with buttons, via the instance's Home Assistant"]
    N --> P["Phone shows the buttons"]
    P -->|"tap within the time limit"| W["Tap returns over the bridge's WebSocket"]
    W --> A["Bridge acts: Release, Acknowledge, run or skip"]
    P -->|"no tap"| E["Expired: the default applies"]
```

---

## Troubleshooting notifications

**Settings → Integrations → Notifications check** answers "would a critical alert reach
me?" Each line shows **Pass**, **Fail** or **Not set up**, and its fix. **Check again**
runs it again.

| Line | Passes when |
|---|---|
| Push notifications switch | The switch is on. |
| Default HA instance | The instance persistent notifications go to answers and accepts its token. It names where they go: the default instance, the add-on's Supervisor, or `HA_URL` / `HA_TOKEN` when no instance is set up. |
| Button taps listener: *name* | That enabled instance's WebSocket is connected, so taps reach the bridge. One line per instance. |
| Phones (mobile_app_*) | At least one enabled `notify.mobile_app_*` device is on an enabled instance. Only these show buttons. |
| Last Test with buttons | The last **Test with buttons** was tapped. It shows the result and when. |
| Where critical alerts go | Push notifications is on and at least one phone among **Critical alerts → Send to** can show Acknowledge. It names the Home Assistant target too. |

**Test critical alert** runs a critical alert's path and shows each step in its window:
the Home Assistant notification created (`fwh_dc_alert_test`), sent to the devices
(Critical alerts' Send to, with **Acknowledge**), and Acknowledge tapped (it waits 5
minutes). Tapping Acknowledge dismisses the test notification in Home Assistant. No alert
is recorded in the bridge, so no alert window opens.

| Symptom | Check line | Fix |
|---|---|---|
| Nothing anywhere | Push notifications switch: Fail | Switch on Push notifications. |
| No notification in Home Assistant | Default HA instance: Not set up | Add an instance (step 1) and make it the default. |
| No notification in Home Assistant | Default HA instance: Fail, "token rejected" | Create a new long-lived token and Edit the instance. |
| No notification in Home Assistant | Default HA instance: Fail, a connection error | Check the Base URL from the bridge's network, and that Home Assistant runs. |
| The phone gets nothing | Phones: Not set up or Fail | Install the Companion app, then **+ Add device** and pick its `notify.mobile_app_*` service. |
| The phone gets nothing | Where critical alerts go: Fail, "no phone" | Under **Critical alerts → Send to**, choose a phone that is on, or All devices. |
| The phone gets plain text, no buttons | — | The device is not a `notify.mobile_app_*` service. Pick the Companion app's service. |
| Tapping a button does nothing | Button taps listener: Fail | Check that instance's URL and token (**Edit → Test**); the error shown is the WebSocket's. |
| Tapping a button does nothing, listener Pass | — | The question expired. See the time limits in [How buttons work](#6-how-buttons-work). |
| A schedule never asks | — | Its log says why: no device in Send to shows buttons, the switch is off, or the send failed. |
| Unsure whether buttons work | Last Test with buttons: Not set up or Fail | Press **Test with buttons** on a phone's row and tap Yes or No. |

**Support info** (Settings → Admin) includes these lines, redacted: each line's status
and, where it helps, its detail, with no instance or device names, URLs, addresses or
tokens.

---

## Not yet available

- **No push for** the Modbus TCP Server (aGate :502) going down, a firmware change, the
  aGate moving, or rejected cloud credentials. These are persistent notifications only,
  with no switch.
- **No quiet hours, cooldown or rate limit.**
- **No filter for phones.** The service list shows every `notify.*` service, not only
  `mobile_app_*`.
- **Buttons on these only:** Release / Keep, alerts (Acknowledge, Re-discover), **Actionable
  notification**, **Test with buttons** and **Test critical alert**, and **Turn off** /
  **Stop reminders** on the mode-change, 4G and off-grid-reminder triggers. Other
  auto-notify triggers and schedule notify steps are plain.

---

## For developers: code and API

| Topic | Code | API |
|---|---|---|
| HA instances | `ha_instances.py`; `_seed_self_ha_instance()` in `app.py` | `POST /api/ha/instances`, `PATCH`/`DELETE /api/ha/instances/{id}`, `POST /api/ha/test` |
| Setup checks | `api_setup_ha_checks()` in `app.py`; `setup_wizard.js` | `GET /api/setup/ha-checks` |
| Notification devices | `ha_instances.notify_targets()`, `send_notification()` | `GET`/`POST /api/ha/notify-devices`, `PATCH`/`DELETE /api/ha/notify-devices/{id}`, `POST …/test`, `POST …/test-buttons`, `GET …/test-buttons/{request_id}`, `POST …/broadcast`, `GET /api/ha/notify-targets` |
| Push notifications switch | `ha_notify` setting; `actionable.build()` | — |
| Triggers and Send to | `notify_engine.py`; `actionable.targets()` | `PUT /api/notify/triggers` (`target`, and `asks` for alerts and Release / Keep), `POST /api/notify/triggers/test`, `GET /api/notify/log`, `GET /api/notify/recent` (`hours`, default 24: the Open alerts list's Recent notifications, one row per send) |
| Persistent notifications | `Notifier` in `notify.py`; `poller.py` | `POST /api/notify/test` |
| Alerts | `alerts.py` (`alerts` table; `off_grid_outage()` publishes `OFF_GRID_OUTAGE` from the poll's `off_grid_kind`) | `GET /api/alerts` (`open=1`, `kind=event\|condition`, `since=<epoch>`), `POST /api/alerts/{id}/ack` (`source`: `ui`, `api`, `ha`), `POST /api/alerts/{id}/dismiss` (same `source`; also acknowledges), `POST /api/alerts/bulk` (`ids`, `action`: `ack` or `dismiss`, `source`; each alert by the single-alert rules, the rest listed in `skipped` with the reason, #1230), `GET /api/status` (`alerts`) |
| Buttons | `notify_buttons.py` (`ask_alert()`, `ask_release()`), `actionable.py`; `franklinwh-ha-notify` (`send.py`, `listener.py`, `notify_requests` and `notify_ledger` tables) | — |
| Tap targets and link buttons | `notify_links.py` (`url_kw()`: none with answer buttons; `LINK_LABEL`); `addon_slug()` in `ha_supervisor.py`; `openFromHash()` in `app.js` (a page opened directly) | `/app/<slug>` |
| Running force at start-up | `vpp_monitor.py`; `reconcile_interrupted()` in `battery_control.py` (`dispatch_interrupt_policy`) | — |
| Schedules | `_ask_step()` and the templates in `scheduler.py` | `ask` on the schedule: `question`, `timeout_min`, `if_no_reply` (`skip`/`continue`), `choices` (`label`, `then`: `run`/`skip`, `reply`), `send_to` |
| Notifications check | `notify_checks` in `app.py` | `GET /api/notify/checks`, `POST /api/notify/test-alert`, `GET /api/notify/test-alert/{id}` |

The Companion app's tap event is `mobile_app_notification_action`. Notifications are sent
with `POST /api/services/notify/<service>`. See also
[Reading Home Assistant](../developers/reading-home-assistant.md).

An `ask` example:

```json
"ask": {
  "question": "SoC is %battery.soc_pct%%. Charge from the grid now?",
  "timeout_min": 5,
  "if_no_reply": "skip",
  "choices": [
    {"label": "Charge", "then": "run"},
    {"label": "Not today", "then": "skip"},
    {"label": "Other", "then": "skip", "reply": true}
  ],
  "send_to": {"type": "device", "ids": ["<notify-device-id>"]}
}
```

Leave out `choices` for Yes and No, and `send_to` for all enabled devices.
