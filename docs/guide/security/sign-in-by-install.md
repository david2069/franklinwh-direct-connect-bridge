# Sign-in by install

How you sign in depends on how the bridge is installed and whether **Security** is on.
[Back to Security and access](index.md)

## At a glance

| | Security off | Security on |
|---|---|---|
| **Home Assistant add-on** | Sidebar panel: HA users, with their HA group's role. Port 8101 and the HTTPS port (8102): the web UI and REST API with no sign-in. | Sidebar panel: HA users, with their HA group's role. Port 8101: answers the sidebar panel and `/api/live`, and redirects everything else (**307**) to the HTTPS port. HTTPS port: sign in with a bridge account, or send an API token. |
| **Docker** | Port 8101 and the HTTPS port: the web UI and REST API with no sign-in. | Port 8101: answers `/api/live` and redirects everything else (**307**) to the HTTPS port. HTTPS port: sign in, or send an API token. |
| **pip** | As Docker. | As Docker. |

With Security off, anything on a trusted network can use the bridge, including battery
control, without signing in. Trusted networks apply in every case.

If Security is on and the HTTPS port isn't running (a certificate that can't be read, or
the port already taken), port 8101 answers **503** and says why, instead of redirecting.

## Home Assistant add-on or standalone: two separate ways

Sign-in and accounts are set up one of two ways, decided by how the bridge is installed.
The two never mix: what one has, the other doesn't. **Settings → Admin → Security** says
which way yours is.

| | Home Assistant add-on | Standalone (Docker or pip) |
|---|---|---|
| Home Assistant users | Sign in through the sidebar; their HA group sets the role (admin, user or viewer) | None |
| First admin | Made under Settings → Admin → Security, from the sidebar | `ADMIN_USERNAME`/`ADMIN_PASSWORD`, the `setup` command, or a generated password |
| `setup` command and `bridge.env` | No: the add-on's options in Home Assistant | Yes |
| `SECURITY=off` on the first start | Ignored | Yes |
| Startup banner | No | Yes |
| [Custom roles](index.md#custom-roles-standalone) | No | Yes |

Accounts with a password, and API tokens, work the same way on both.

### Home Assistant add-on

- **Security off:** HA users open the bridge from the sidebar with their HA group's role.
  `http://homeassistant.local:8101` and `https://homeassistant.local:8102` serve the web
  UI and REST API to trusted networks with no sign-in.
- **Security on:** the sidebar panel works as before. A browser or API client outside
  Home Assistant uses `https://homeassistant.local:8102` and signs in with a bridge
  account (or sends a token). `http://homeassistant.local:8101` sends it there.
- Make the first bridge account (an admin) in the sidebar panel, under **Settings → Admin
  → Security → Accounts**. You only need one if you use the HTTPS port.

### Docker and Python (pip) installs

There is no Home Assistant ingress outside the add-on, so:

- **Security off** (an upgrade, or turned off): nothing changes. Port 8101 serves the web
  UI and REST API to trusted networks without a login.
- **Security on:** port 8101 serves `/api/live` (for a health check) and redirects
  every other request to the HTTPS port, so old bookmarks still land in the right place.
  The web UI and REST API are on the HTTPS port, 8102 by default, with a login or a
  token. Publish it in `docker-compose.yml`; set another number with `HTTPS_PORT`.

The new-install default (Security on) applies here too; a data directory that already
exists keeps Security off.

## Upgrading install vs new install

The bridge decides once, on its first start of the new version: an install that has
already run before (it has an install date in its data) is an upgrade.

| | Upgrading install | New install |
|---|---|---|
| **Security** | Off | On (off with `SECURITY=off` on Docker and pip) |
| **Port 8101** | Unchanged: web UI and REST API, no login | HA ingress and the Supervisor watchdog's `/api/live`; everything else is redirected to the HTTPS port |
| **HTTPS port** (8102) | Available, but you don't have to use it | The only way in from outside Home Assistant: web UI with a login, REST API with a token |
| **Trusted networks** | Any | Private ranges (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `fc00::/7`, `fe80::/10`) plus loopback |
| **HA ingress** (sidebar panel, **Open Web UI**) | Always allowed | Always allowed |
| **`/api/live`** (watchdog) | Always allowed | Always allowed |
| **Logins and tokens** | Not asked for | Required on the HTTPS port |

A request from a network that isn't trusted gets **403**, and the bridge writes a log line
(rate-limited, so a scan can't flood the log).

### Turning Security on (upgrading install)

The switch is under **Settings → Admin → Security**, with the accounts, roles, API tokens,
trusted networks and the certificate. Only an admin can use it. The steps:

1. Create an admin account for the HTTPS port (see [The first admin](#the-first-admin)).
   While Security is off, this is the only account change the bridge allows: the
   **Accounts** card offers just **+ Add admin**, and only while no admin exists (see
   [Accounts while Security is off](#accounts-while-security-is-off)).
2. Check **Trusted networks**. Narrow *any* to the networks your browsers and API callers
   actually use.
3. Open the bridge on the HTTPS port and sign in, so you know the login works.
4. Turn **Security** on. From now on port 8101 answers HA ingress and `/api/live`, and
   redirects everything else to the HTTPS port.
5. Move any API callers (scripts, Home Assistant REST sensors, other tools) to the HTTPS
   port with a [token](api-access.md).

The switch only turns on when an admin account exists and the HTTPS port is running, so
that someone can sign in afterwards.

### Turning Security off (new install)

Turn the same switch off, or (Docker and pip) run `franklinwh-direct-connect-bridge setup`
(or the short `fwh-dcb setup`) with the bridge stopped and answer `n`. Port 8101 then
serves the web UI and REST API to every trusted network without a login, as an upgraded
install does. Accounts and tokens are kept, so turning it back on restores them.

## The first admin

The HTTPS port needs a bridge account.

- **Home Assistant add-on:** you are already an admin in the sidebar panel. Create the
  admin's username and password there, under **Settings → Admin → Security**, before you
  use the HTTPS port. No password goes into the add-on options or the log.
- **Docker and pip:** set `ADMIN_USERNAME` and `ADMIN_PASSWORD` before the first start.
  They are read only while no admin exists; change the password in the bridge after
  that. If you set none, the bridge creates an admin named `admin` with a generated
  password, printed **once** in the startup banner (`docker logs`, or the terminal it
  runs in). It is never kept in the bridge's Logs tab, its stored log or a support bundle;
  a copy an older version stored is masked on upgrade.
- **The setup command (Docker and pip):** `franklinwh-direct-connect-bridge setup` (or the
  short `fwh-dcb setup`), run with the bridge stopped, asks for the aGate's address, the
  ports, Security on or off and, optionally, the first admin's username and password
  (Enter = generate one, shown once; skip it and the first start makes `admin` and shows
  its password in the banner). The address and ports go into `bridge.env` in the data
  folder; the password goes only into the bridge's accounts. Run it again to turn
  Security on or off. With Security on it keeps the HTTPS port on, as sign-in needs it.
- **The startup banner (Docker and pip):** before the web server starts, the bridge prints
  the addresses to open, whether Security is on, and a generated admin password on the
  one start that makes it.
- **Quick start (Docker and pip):** set `SECURITY=off` on the first start and a new install
  starts with Security **off**: no sign-in, and no admin is created. Trusted networks stay
  the private ranges. Settings → Admin → Security says so; add an admin and turn it on
  there when you're done trying the bridge. `SECURITY` is read only on the first start; the
  add-on ignores it.

### Accounts

Accounts are managed under **Settings → Admin → Security → Accounts**: add, change the
role, set an expiry date, disable, reset the password, delete. Signed in, you can change
your own password under **Your password** in the same section.

- A username is 1 to 64 letters, digits or `. _ @ -`; a password has at least 8
  characters.
- An account can have an expiry date. After it, the account can't sign in and its
  sessions and tokens stop working.
- Changing a password, or disabling an account, ends its sessions.
- Deleting an account deletes its sessions and tokens.
- An **api** account has no password and can't become a password account, or the other
  way round: add a new account instead.
- The **sign-in activity** log keeps the last 1,000 events (sign-ins, failures, lockouts,
  account and token changes).
- **Lockout:** 5 failed sign-ins in 15 minutes lock the account for 60 seconds.
- Passwords are stored as argon2id hashes, never in plain text.

#### Accounts while Security is off

<span class="fwh-pill fwh-pill--fixed">Fixed</span> <span class="fwh-pill fwh-pill--version">0.5.73</span>

With Security off nobody signs in, so accounts do nothing. The **Accounts** card says:
"Security is off: accounts aren't used. Anyone on a trusted network gets in without
signing in." Existing accounts stay listed, read-only, and are kept as they are; every
add, role, expiry, disable, reset-password and delete control is greyed out. The bridge
refuses those changes too (409), whatever sends them.

The one exception is the first admin: turning Security on needs an enabled admin account
with a password, so while there is none the card offers **+ Add admin**, labelled as the
first step to turn Security on, with the role fixed to admin. After that, turn Security on
to manage accounts. `ADMIN_USERNAME`/`ADMIN_PASSWORD`, the `setup` command and
`reset-password` still work while Security is off.

The last enabled admin can't be deleted, disabled, demoted or given a past expiry date.
If you lose the password, run this where the bridge runs (in the add-on's or container's
shell):

```
franklinwh-direct-connect-bridge reset-password <name>
```

(`fwh-dcb reset-password <name>` is the same command.)

It prints a new password once, and unlocks and enables the account, and removes its
expiry date. It also turns off the account's
[two-step sign-in](sign-in-by-device.md#two-step-sign-in), for an admin who lost their
phone and their recovery codes. A name that doesn't exist yet is created as an admin.

## First start of a new install

```mermaid
flowchart TD
    A[First start, empty data directory] --> Q{"SECURITY=off?<br/>(Docker and pip)"}
    Q -- Yes --> Q2[Security off, no admin created]
    Q -- No --> B[Security on]
    Q2 --> C
    B --> C[Trusted networks: private ranges and loopback]
    C --> D{"Add-on?"}
    D -- Yes --> E["Admin created later, in the sidebar panel"]
    D -- No --> D2{"ADMIN_USERNAME and ADMIN_PASSWORD set?"}
    D2 -- Yes --> E2[Admin created from them]
    D2 -- "No, Security on" --> F[Admin created, password shown once in the startup banner]
    D2 -- "No, Security off" --> G
    E2 --> G
    E --> G[HTTPS certificate: your own or self-signed]
    F --> G
    G --> H[Sidebar panel works through HA ingress]
    G --> I[Browsers and API callers use the HTTPS port]
```

## Upgrading an existing install

```mermaid
flowchart TD
    A[First start of the new version] --> B{Has it run before?}
    B -- Yes --> C[Security off, trusted networks any]
    C --> D[Port 8101 works as before]
    D --> E{Want Security?}
    E -- No --> F[Nothing to do]
    E -- Yes --> G[Create an admin, check trusted networks]
    G --> H[Sign in on the HTTPS port]
    H --> I[Turn Security on]
    I --> J[Move API callers to HTTPS with a token]
    B -- No --> K[New install: see above]
```
