# Best practices

A short checklist. Each line links to the page that explains it.
[Back to Security and access](index.md)

## The checklist

- **Security on for anything reachable beyond your home network.** With Security off,
  every device on a trusted network can use the bridge, including battery control,
  without signing in. ([Sign-in by install](sign-in-by-install.md#turning-security-on-upgrading-install))
- **Trusted networks narrowed.** Untick **Any network** and list only the networks your
  browsers and API clients use: your home network, and your VPN range if you use one.
  ([Trusted networks](index.md#trusted-networks))
- **Tailscale or a VPN, not port-forwarding.** Never forward a router port to the bridge
  (8101 or 8102) or to Home Assistant. Home Assistant Link reaches the sidebar panel; a
  VPN reaches the bridge's own ports.
  ([Sign-in by device](sign-in-by-device.md), [Reaching it away from home](../phone-and-remote-access.md#3-reaching-it-away-from-home))
- **Never expose port 8101 to the internet.** It is plain HTTP.
  ([What plain HTTP exposes](tls-and-certificates.md#what-plain-http-exposes))
- **Use the HTTPS port** for browsers and API clients, and check the certificate's
  fingerprint the first time. On the add-on and Docker, consider your own certificate.
  ([TLS and certificates](tls-and-certificates.md))
- **One account per person.** Each with the role they need: **viewer** for someone who
  only looks, **user** for someone who runs the battery and schedules, **admin** for the
  few who change settings. The sign-in activity log then says who did what.
  ([Roles](index.md#roles))
- **An expiry date for temporary access** (an installer, a guest, a trial). The account
  stops at that date by itself. ([Accounts](sign-in-by-install.md#accounts))
- **A token per client**, named after it, on an **api** account unless it needs more.
  Revoke tokens that show as unused, and any that was sent to port 8101.
  ([API access](api-access.md#token-lifecycle))
- **Home Assistant groups decide the add-on's roles.** Keep Home Assistant
  administrators to the people who should be bridge admins, and turn on multi-factor
  authentication for Home Assistant logins.
  ([Home Assistant users](index.md#home-assistant-users-the-sidebar-panel))
- **Keep Home Assistant updated.** The Supervisor sends a user's group from 2026.10.4;
  without it, a sidebar user is a **user** while Security is on.
