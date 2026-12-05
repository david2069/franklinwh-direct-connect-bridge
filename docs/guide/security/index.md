# Security and access

!!! note "From 0.5.32 (#457)"
    Everything in this section is in the bridge from 0.5.32
    ([#457](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/457)).
    Client certificates and other ways to sign in are [later](#later-not-in-457).

The bridge's optional security
([#457](https://github.com/david2069/franklinwh-direct-connect-bridge/issues/457)) follows
the Modbus Bridge's users and roles, and adds an HTTPS port, trusted networks and
long-lived API tokens. In the web UI it is **Settings → Admin → Security**. On a wide
screen each of its cards is one click away in the sidebar, under **Settings → Admin →
Security** (a phone has no sidebar: open **Settings → Admin** and scroll).

![Settings → Admin → Security in the sidebar, with the section's cards (mock bridge)](../../images/security/07-sidebar-security-1280.png)

[Back to the guide index](../index.md)

## Pages in this section

| Page | What it covers |
|---|---|
| **Overview and model** (this page) | Who gets in and as what, the three gates (trusted networks, the Security switch, roles), Home Assistant users, roles and custom roles, how a request is decided. **Start here.** |
| [Sign-in by install](sign-in-by-install.md) | The add-on, Docker and pip, each with Security off and on: which port, which sign-in, what is redirected. The first admin, accounts, upgrading vs new installs. |
| [Sign-in by device](sign-in-by-device.md) | The Companion app, a desktop, tablet or phone browser, and API clients: the address at home and away. Signing in and out, and two-step sign-in. |
| [TLS and certificates](tls-and-certificates.md) | 8101 vs 8102, what plain HTTP exposes, the self-signed certificate vs your own, trusting it on iOS and Android. |
| [API access](api-access.md) | The api role, the token lifecycle, curl and Home Assistant REST sensor examples. |
| [Best practices](best-practices.md) | A short checklist. |

## In short

- **Upgrading?** Nothing changes. Security stays off, port 8101 works as it does today,
  and every network is trusted. You can turn Security on when you want it.
- **New install?** Security is on. Home Assistant's sidebar panel works without a bridge
  login. Everything else (a browser on your network, a phone, an API caller) uses the
  HTTPS port and signs in.
- **Security can always be turned off.**

## Who gets in, and as what

There are three ways in. Each one ends up with a **role**, and the role decides what the
request may do.

| Who | How they arrive | Signs in with | Role |
|---|---|---|---|
| **Home Assistant users** (add-on only) | The sidebar panel or **Open Web UI**, through HA ingress; also in the Companion app | Nothing more: Home Assistant has already signed them in | Their Home Assistant group's: admin, user or viewer |
| **Bridge accounts** | A browser on the HTTPS port (8102) | Username and password on the sign-in page | The account's: admin, user, viewer or a custom role |
| **API clients** | A script or another system on the HTTPS port | An API token: `Authorization: Bearer fwhdc_…` | The token's account's (usually **api**) |

Three gates decide whether a request gets through:

1. **Trusted networks:** a request from an address outside them gets **403**. HA ingress
   and `/api/live` always pass.
2. **The Security switch:** off, nobody signs in and every request from a trusted network
   may do everything (HA ingress users still get their group's role). On, port 8101 sends
   everyone but HA ingress to the HTTPS port, and there you sign in or send a token.
3. **Roles:** with a sign-in, the role decides what the request may do.

```mermaid
flowchart LR
    HA["Home Assistant user<br/>sidebar panel or Companion app"] -->|"HA ingress (port 8123)"| T
    BR["Browser<br/>bridge account"] -->|"HTTPS port 8102<br/>(or 8101)"| T
    API["API client<br/>token"] -->|"HTTPS port 8102<br/>(or 8101)"| T
    T{"Trusted network?<br/>ingress always passes"} -->|No| X["403 not trusted"]
    T -->|Yes| S{"Security on?"}
    S -->|"Off"| OFF["No sign-in: everything<br/>HA users: their HA group's role"]
    S -->|"On, HA ingress"| HAR["HA group's role<br/>admin, user or viewer"]
    S -->|"On, 8101"| RD["307 to the HTTPS port"]
    S -->|"On, HTTPS port"| SI{"Session or token?"}
    SI -->|No| SG["Sign-in page, or 401"]
    SI -->|Yes| RL["The account's role<br/>admin, user, viewer, api or custom"]
```

### Home Assistant users (the sidebar panel)

Opening the bridge through Home Assistant's sidebar or **Open Web UI** goes through HA
ingress. Home Assistant has already signed you in, so the bridge doesn't ask again.

- Left in the background in the Home Assistant app, the panel's ingress session can end.
  The bridge never sends an ingress page to its sign-in page: Home Assistant renews the
  session when the panel is shown again, and the page carries on (a poll or two may fail
  first).

- The bridge trusts ingress only when three checks pass: it is running as an add-on, the
  request comes from the Supervisor's ingress address (`172.30.32.2`), and HA's ingress
  header (`X-Ingress-Path`) is present.
- Every Home Assistant user can open the panel (the add-on sets `panel_admin: false`),
  and gets the role of their **Home Assistant group**:

    | Home Assistant group | Bridge role |
    |---|---|
    | Administrators (owners too) | **admin** |
    | Users | **user**: view everything, send battery commands, manage schedules, not change settings |
    | Read-only | **viewer** |

  This applies whether Security is on or off. See [Roles](#roles).
- The Supervisor sends the group (`X-Remote-User-Groups`) from **Supervisor 2026.10.4**.
  An older one sends none. Then the user is an **admin** while Security is off, as
  before, and a **user** while it is on, and Settings says so: update Home Assistant, or
  sign in with an admin account on the HTTPS port. (From the Supervisor's source code;
  the group header is checked on the HAOS test VM at release.)
- The user is named from HA's `X-Remote-User-*` headers, so logs and the audit trail
  show which HA user did what.
- **No bridge account is created or stored for HA users.** The name is read on each
  request and used only for display and logging.

Who is an admin of the bridge is therefore decided by Home Assistant's own users: make
someone an HA administrator, or not.

## Trusted networks

**Settings → Admin → Security → Trusted networks** lists the networks that may reach the
bridge. A request from anywhere else gets **403** "Your network is not trusted by this
bridge (Settings → Admin → Security).", for pages and the API alike, and the bridge
writes one log line per address every 10 minutes.

- **An upgraded install** starts with **Any network** ticked: nothing changes.
- **A new install** starts with the private ranges and loopback: `10.0.0.0/8`,
  `172.16.0.0/12`, `192.168.0.0/16`, `127.0.0.0/8`, and for IPv6 `fc00::/7`, `fe80::/10`
  and `::1`. A phone on your home Wi-Fi gets in; an address on the internet, or a VPN
  range such as Tailscale's `100.64.0.0/10`, does not until you add it.
- **Always allowed:** Home Assistant's sidebar panel (on the add-on, requests from the
  ingress proxy with HA's ingress header) and `/api/live`, the health check.

To change the list, untick **Any network**, enter one network (`192.168.1.0/24`) or
address (`10.0.0.5`) per line, and **Save**. The section shows your address as the bridge
sees it. A list that doesn't include it is refused ("saving it would shut you out"),
unless you are in Home Assistant's sidebar panel, which always gets in.

If you shut a browser out anyway, open the bridge from Home Assistant's sidebar, or from
a machine on a trusted network, and add its network.

![Settings → Admin → Security: Trusted networks and the HTTPS port (mock bridge)](../../images/security/08-cards-trusted-https-1280.png)
![Trusted networks on a phone (mock bridge)](../../images/security/12-trusted-networks-390.png){ width="300" }

## Roles

| Role | Web UI | Reads | Writes (battery, mode, schedules, settings) | Manages users and tokens | Signs in with |
|---|---|---|---|---|---|
| **admin** | Full | Yes | Yes | Yes | Password (HTTPS port), or HA ingress |
| **user** | Full, with Settings read-only | Yes | Battery commands and schedules | No | Password, or HA ingress (non-admin HA users) |
| **viewer** | Read-only | Yes | No | No | Password, or HA ingress (read-only HA users) |
| **api** | None (REST only; reads the API schema at `/openapi.json`, not the `/docs` pages) | Yes | Battery commands | No | Token |

Battery commands are force charge or discharge, release, mode, reserve, off-grid, and
acknowledging or dismissing an alert. Everything else that changes something (settings,
users, tokens, HA instances, notification devices, smart circuits, the generator) needs
**admin**. A request a role can't make gets 403 "Your role (viewer) can't do this." The
web UI doesn't grey those controls out yet; it shows that message.

Every role can read its own session (`/api/auth/me`), change its own password and
acknowledge the disclaimer. The answers to a Companion app notification's buttons come
over Home Assistant's own connection, not the bridge's REST API, so roles don't apply to
them.

The rules are in `security.required()`, one place for every route.

### Custom roles (standalone)

On Docker and pip installs an admin can make roles of their own under **Settings → Admin
→ Security → Custom roles**, for example *Dashboard only* with the Dashboard and System
view ticked. A custom role sets:

- **the tabs it can open:** any of the web UI's tabs, and System view. The other tabs
  don't appear for it, and the bridge refuses their data (403 "Your role (…) can't do
  this."), so hiding them is not the only protection;
- **what it can change:** nothing (read-only), battery commands, schedules, or both.
  Settings stay read-only for every custom role, and it gets no access to accounts,
  tokens, backups or exports.

![Settings → Admin → Security → Custom roles, adding a "Dashboard only" role](../../images/security/01-custom-roles-1280.png)

![Signed in with the "Dashboard only" role: only Dashboard and System view](../../images/security/02-dashboard-only-account.png)

Every custom role can still read what every page needs (the top bar, alerts and the
Open alerts list's Recent notifications, the gateway list and status) and change its own password. Pick the role when you add or edit an
account. A role can't be deleted while an account uses it, and the setup wizard isn't
offered to a role without the Settings tab. The built-in roles above don't change. The
Home Assistant add-on has no custom roles: Home Assistant users get their role from their
HA group.

## How a request is decided

One middleware (`_security` in `app.py`) decides every request, in this order:

```mermaid
flowchart TD
    A[Request arrives] --> T{"Trusted network,<br/>HA ingress or /api/live?"}
    T -- No --> X1["403 untrusted network"]
    T -- Yes --> L{"/api/live?"}
    L -- Yes --> OK0[Allowed]
    L -- No --> I{"HA ingress?"}
    I -- Yes --> R0{"HA group's role allows it?"}
    R0 -- No --> X4["403 role"]
    R0 -- Yes --> OK1[Allowed]
    I -- No --> F{Security on?}
    F -- No --> OK2["Allowed - no login, either port"]
    F -- Yes --> P{"HTTPS port?"}
    P -- "No (8101)" --> H{"HTTPS port running?"}
    H -- Yes --> X2["307 to the HTTPS port"]
    H -- No --> X5["503 and the reason"]
    P -- Yes --> B{"Authorization: Bearer?"}
    B -- Yes --> BT{"Token valid?"}
    BT -- No --> X6["401 Invalid or expired API token."]
    BT -- Yes --> R
    B -- No --> C{"Session cookie valid?"}
    C -- Yes --> R{Role allows this route?}
    C -- No --> O{"Sign-in page, its assets<br/>or /api/auth/me?"}
    O -- Yes --> OK4[Allowed]
    O -- "No, a page" --> X3["303 to the sign-in page"]
    O -- "No, /api/..." --> X7["401 Sign in first."]
    R -- No --> X4
    R -- Yes --> OK3[Allowed]
```

A disabled, expired or deleted account counts as no login, and so do its sessions and
tokens. A locked account can't sign in again until the lock ends.

## Later, not in #457

- Client certificates (mTLS) mapped to a user, for signing in to the bridge. The
  bridge's own connection to an MQTT broker can already use TLS and a client
  certificate: see [MQTT over TLS](../home-assistant.md#mqtt-over-tls).
- Other ways to sign in.

## Where the old sections went

Security used to be one page. Its sections now live here:

| Old section | New place |
|---|---|
| In short | [above](#in-short) |
| <span id="home-assistant-add-on-or-standalone-two-separate-ways"></span>Home Assistant add-on or standalone: two separate ways | [Sign-in by install → Home Assistant add-on or standalone](sign-in-by-install.md#home-assistant-add-on-or-standalone-two-separate-ways) |
| <span id="trusted-networks-available-now"></span>Trusted networks: available now | [Trusted networks](#trusted-networks) |
| <span id="the-https-port-available-now"></span>The HTTPS port: available now | [TLS and certificates → The HTTPS port](tls-and-certificates.md#the-https-port) |
| <span id="upgrading-install-vs-new-install"></span>Upgrading install vs new install | [Sign-in by install → Upgrading install vs new install](sign-in-by-install.md#upgrading-install-vs-new-install) |
| <span id="turning-security-on-upgrading-install"></span>Turning Security on (upgrading install) | [Sign-in by install → Turning Security on](sign-in-by-install.md#turning-security-on-upgrading-install) |
| <span id="turning-security-off-new-install"></span>Turning Security off (new install) | [Sign-in by install → Turning Security off](sign-in-by-install.md#turning-security-off-new-install) |
| Who gets in, and as what | [above](#who-gets-in-and-as-what) |
| Home Assistant users (the sidebar panel) | [above](#home-assistant-users-the-sidebar-panel) |
| <span id="the-first-admin"></span>The first admin | [Sign-in by install → The first admin](sign-in-by-install.md#the-first-admin) |
| <span id="accounts-while-security-is-off"></span>Accounts while Security is off | [Sign-in by install → Accounts while Security is off](sign-in-by-install.md#accounts-while-security-is-off) |
| <span id="signing-in"></span>Signing in | [Sign-in by device → Signing in](sign-in-by-device.md#signing-in) |
| Roles | [above](#roles) |
| Custom roles (standalone) | [above](#custom-roles-standalone) |
| <span id="api-access-tokens"></span>API access: tokens | [API access](api-access.md) |
| <span id="docker-and-python-pip-installs"></span>Docker and Python (pip) installs | [Sign-in by install → Docker and Python (pip) installs](sign-in-by-install.md#docker-and-python-pip-installs) |
| <span id="https-certificate"></span>HTTPS certificate | [TLS and certificates → The certificate](tls-and-certificates.md#https-certificate) |
| <span id="trusting-the-self-signed-certificate-on-a-phone"></span>Trusting the self-signed certificate on a phone | [TLS and certificates → Trusting the self-signed certificate on a phone](tls-and-certificates.md#trusting-the-self-signed-certificate-on-a-phone) |
| How a request is decided | [above](#how-a-request-is-decided) |
| <span id="first-start-of-a-new-install"></span>First start of a new install | [Sign-in by install → First start of a new install](sign-in-by-install.md#first-start-of-a-new-install) |
| <span id="upgrading-an-existing-install"></span>Upgrading an existing install | [Sign-in by install → Upgrading an existing install](sign-in-by-install.md#upgrading-an-existing-install) |
| Later, not in #457 | [above](#later-not-in-457) |
