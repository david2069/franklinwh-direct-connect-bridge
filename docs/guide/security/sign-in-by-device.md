# Sign-in by device

Which address to open, and how you sign in, from each kind of device, at home and away.
[Back to Security and access](index.md)

The addresses below use `homeassistant.local` for Home Assistant's host and
`bridge.example` for a Docker or pip bridge. Use your own host name or address.

!!! warning "Away from home: Nabu Casa reaches Home Assistant only"
    Home Assistant Link (Nabu Casa) and Cloudflare Tunnel forward Home Assistant's own
    port (8123). They don't reach the bridge's ports 8101 and 8102. Away from home, the
    sidebar panel works through them; anything that opens the bridge's own ports needs a
    VPN to your home network, such as Tailscale. See
    [Your phone, notifications and access from away](../phone-and-remote-access.md#3-reaching-it-away-from-home).

!!! note "A VPN address must be a trusted network"
    A new install trusts the private ranges only. A device that reaches the bridge over
    Tailscale arrives from its Tailscale address (`100.64.0.0/10`), which is not one of
    them: add that range under [Trusted networks](index.md#trusted-networks) first. Through
    a Tailscale subnet router, the bridge usually sees the router's own LAN address
    instead.

## At a glance

| Device | Home Assistant add-on, at home | Add-on, away | Docker or pip, at home | Docker or pip, away |
|---|---|---|---|---|
| **Companion app** (iOS, Android) | Sidebar → **Direct Connect** | The same, through Home Assistant Link, Tailscale or a tunnel | Not used for the bridge (notifications only) | Not used for the bridge |
| **Desktop browser** | `http://homeassistant.local:8123` → sidebar; or `https://homeassistant.local:8102` | Home Assistant's remote address → sidebar; or `https://<Tailscale address>:8102` over Tailscale | `https://bridge.example:8102` | `https://<Tailscale address>:8102` over Tailscale or a VPN |
| **Tablet or phone browser** | As the desktop browser | As the desktop browser | As the desktop browser, or the [installed app](../installing.md#on-your-phone-or-tablets-home-screen-docker-and-standalone) | As the desktop browser |
| **API client** | `https://homeassistant.local:8102` with a token | `https://<Tailscale address>:8102` with a token | `https://bridge.example:8102` with a token | `https://<Tailscale address>:8102` with a token |

With Security off, port 8101 (`http://…:8101`) also serves all of these without a sign-in,
and the HTTPS port works without one too.

## Companion app

The Home Assistant Companion app (iOS and Android) shows Home Assistant's sidebar, with the
bridge as **Direct Connect** (once **Show in sidebar** is on in the add-on). It goes
through HA ingress:

- **Sign-in:** none at the bridge. You are the Home Assistant user the app is signed in
  as, with your HA group's role ([Home Assistant users](index.md#home-assistant-users-the-sidebar-panel)).
- **At home:** the app's internal URL.
- **Away:** whatever already gets the app to Home Assistant: Home Assistant Link, Tailscale
  or a Cloudflare tunnel. Nothing to add to trusted networks: ingress always gets in.
- **Security on or off:** the same.
- **Docker and pip:** there is no sidebar panel. The Companion app still receives the
  bridge's notifications; open the bridge itself in a browser.

## Desktop browser

- **Add-on:** the simplest is the sidebar panel in Home Assistant's own page
  (`http://homeassistant.local:8123`), as in the Companion app. To open the bridge
  directly, use `https://homeassistant.local:8102`.
- **Docker and pip:** `https://bridge.example:8102`.
- **Security on:** the HTTPS port shows the [sign-in page](#signing-in). A bookmark to
  `http://…:8101` is sent to the HTTPS port.
- **Security off:** `http://…:8101` and `https://…:8102` both open without a sign-in.
- **Away:** the sidebar panel through Home Assistant's remote access (add-on), or the
  HTTPS port over Tailscale or a VPN, with its range in trusted networks.
- **Certificate warning:** the first time, the browser warns about the bridge's
  self-signed certificate. Check the fingerprint against **Settings → Admin → Security →
  HTTPS port**, or use your own certificate
  ([TLS and certificates](tls-and-certificates.md)).

## Tablet and phone browser

As the desktop browser. Also:

- **A wall tablet** that only shows the Dashboard: give it a **viewer** account, or on
  Docker and pip a [custom role](index.md#custom-roles-standalone) such as *Dashboard only*.
  Its session lasts 30 days; then it signs in again.
- **On a phone, Docker and pip:** install the bridge to the home screen as an app
  ([Installing → On your phone or tablet's home screen](../installing.md#on-your-phone-or-tablets-home-screen-docker-and-standalone)).
  The add-on doesn't offer this: use the Companion app.
- **The certificate:** trust it on the phone so it stops warning
  ([Trusting the self-signed certificate on a phone](tls-and-certificates.md#trusting-the-self-signed-certificate-on-a-phone)).

## API clients

Scripts, Home Assistant REST sensors and `rest_command`s, and other tools call the REST
API:

- **Security on:** the HTTPS port, with `Authorization: Bearer <token>` on every request.
  See [API access](api-access.md).
- **Security off:** `http://…:8101` without a token works, and so does the HTTPS port.
  Any token sent is ignored.
- **Home Assistant calling the add-on:** use the add-on's internal host name (on its
  **Info** page) on port 8102 with a token, or 8101 while Security is off.
- **Away:** over Tailscale or a VPN, with its range in trusted networks. Never forward a
  router port to the bridge.

## Signing in

With Security on, the HTTPS port shows a sign-in page. Under the form it shows the
bridge's version and links to the documentation, GitHub Discussions and Issues.

![The sign-in page on the HTTPS port](../../images/security/06-signin-page-1280.png)
![The sign-in page on a phone](../../images/security/06-signin-page-390.png){ width="260" }

A session lasts 30 days, or until you sign out: click your name in the top bar, then
**Sign out** (or **Sign out** in **Settings → Admin → Security**). The session cookie is
sent over HTTPS only. Signing in on port 8101 is refused ("Sign in on the HTTPS port.").

![The signed-in user in the top bar, with its role and Sign out](../../images/security/03-topbar-user.png)

Changing a password, or disabling an account, ends its sessions. Requests to port 8101 are
redirected to the HTTPS port; if the HTTPS port isn't running, 8101 answers 503 and says
why.

A wrong username and a wrong password get the same answer ("wrong username or
password"), so names can't be probed. After 5 failures in 15 minutes the account is
locked for 60 seconds.

## Two-step sign-in

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.73</span>

An account that signs in on the HTTPS port can add a code from an authenticator app on a
phone (Google Authenticator, Microsoft Authenticator, 1Password, Bitwarden, or any app for
time-based codes). Home Assistant sidebar users are not affected (Home Assistant has its
own), and API tokens stay token-only.

Each account picks one of three ways to sign in:

| Mode | Signs in with | From |
|---|---|---|
| **Password only** (the default) | Password | Any trusted network |
| **Password and code** | Password, then a 6-digit code | Any trusted network |
| **Code only** | Username and a 6-digit code | Only an address in your trusted networks; when every network is trusted (`any`), only the private ranges and loopback |

**Set it up** under **Settings → Admin → Security → Two-step sign-in → Set up**, signed in
with your account:

1. Scan the QR code with your app, or type the key shown under it.
2. Enter the code the app shows, then **Turn on**. Your account is now on **Password and
   code**.
3. Save the ten **recovery codes**: **Copy** or **Download .txt**. They are shown only
   this once. Tick **I have saved my recovery codes**, then **Done**. The dialog doesn't
   close by itself.

![Setting up two-step sign-in: the QR code and the key](../../images/security/two-step-setup-1280.png)

To switch to **Code only**, or turn it off, choose it in the same card, enter a current
code and **Save**. While admins must use it, an admin can't turn it off.

**Signing in:** after a right password the sign-in page asks for the code. **Use a
recovery code** takes one of your recovery codes instead; each works once. **Sign in with
a code only** asks for your username and a code, for an account on Code only.

![The sign-in page asking for the code](../../images/security/two-step-signin-code-390.png){ width="260" }

How it is kept safe:

- The codes are standard TOTP (RFC 6238: SHA-1, 6 digits, 30 seconds). The bridge accepts
  the code before and after the current one, for a phone's clock being a little off, and
  each code only once.
- A wrong code counts as a failed sign-in: 5 within 15 minutes lock the account for 60
  seconds. With **Code only**, 5 wrong codes lock it for an hour. A 6-digit code alone is
  much weaker than a password and a code, which is why Code only is limited to trusted
  networks.
- The secret is kept encrypted, with a key in the bridge's data folder (`two_step.key`),
  so a copy of the database alone doesn't carry it. It is never logged, and is shown only
  during setup. Keep the key with the database: without it, every account's two-step
  sign-in has to be reset.
- Recovery codes are kept as argon2id hashes, like passwords.

**Admins:**

- **Require two-step sign-in for admins** (in the Security card): an admin account without
  it is sent to set it up at its next sign-in, and can reach nothing else until it has.
- **Reset two-step sign-in** on an account (Accounts) turns it off, for a lost phone; the
  account signs in with its password until it sets it up again. An admin who is locked
  out can use `reset-password` on the bridge (see [The first admin](sign-in-by-install.md#the-first-admin)).
- The sign-in activity records both, and also each account turning it on, changing it,
  and each sign-in with a code or a recovery code.

Like the rest of Accounts, these can't be changed while Security is off.
