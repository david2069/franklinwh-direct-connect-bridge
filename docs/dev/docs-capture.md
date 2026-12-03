# Docs screenshots: `tools/docs_capture.py`

Takes the user-guide screenshots from a running bridge, at 1280 px (desktop) and 390 px
(phone), with personal data masked before the page renders (#980).

## What it does

For each entry in the shot list (`docs/images/_shots.json`) and each viewport, it:

1. signs in at `/signin`;
2. dismisses the disclaimer, any critical-alert dialogs and the setup dialog (**Not now**);
3. opens the tab, and for Settings the sub-tab (and Integrations tab / card);
4. scrolls to a selector or clips to an element, if the shot asks for it;
5. checks the rendered text for personal data, and saves the PNG only if it is clean.

### Masking

Every `/api/**` JSON response and the page HTML are rewritten before the page sees them:

| Data | Replaced with |
|---|---|
| Gateway ids (12 hex) and aGate / aPower serials (`serial`, `sn`, `devSN` …) | a stable fake of the same shape |
| Latitude, longitude | a fake location far from the real one |
| Address, postcode | `1 Example Street`, `9999` |
| IPv4 addresses (except 127.x) | `192.0.2.x` (documentation range) |
| Email addresses | `user@example.com` |
| Tailscale hostnames (`*.ts.net`) | `bridge.example.ts.net` |
| Wi-Fi SSIDs | `Home-WiFi` |
| MAC addresses | `00:00:5e:00:53:xx` (documentation range) |

The utility / retailer name is left alone. Requests the page sends back carry the fakes;
the tool maps them back to the real values, so the page keeps working.

### PII refusal

After the page renders, the tool reads `document.body.innerText`, input values, the title
and the URL, and runs the same patterns plus every real value in the secrets file
(including rounded coordinates and the last 6 or 4 characters of a serial). If anything is
left, that shot is **not saved**, the match is printed redacted, and the run exits 1.

## The secrets file

A local file **outside the repo**, one real value per line (`#` comments allowed). It is
never printed and must never be committed. `--collect-pii` adds what the bridge's own API
shows (gateways, status, settings, sites and their location, certificate, version):

```bash
python tools/docs_capture.py --base https://127.0.0.1:8443 --user admin \
    --pii-file ~/docs_pii.txt --collect-pii
```

Add anything else by hand (for example a Tailscale hostname or the Wi-Fi SSID).

## Running

Needs a Python with Playwright and Google Chrome (`channel="chrome"`). The password comes
from `DOCS_CAPTURE_PASSWORD` or `--password`.

```bash
export DOCS_CAPTURE_PASSWORD=...
python tools/docs_capture.py --base https://127.0.0.1:8443 --user admin \
    --pii-file ~/docs_pii.txt --target real [--only dashboard,settings-general] [--out-dir /tmp/shots]
```

Without `--out-dir`, PNGs go to the paths in the shot list. The run ends with a summary:
each shot, its size and the PII check, and what was masked.

### `--target real` and `--target mock`

- **real** (default): a bridge reading a real aGate. Only shots with `"bridge": "real"` run.
  Every non-GET `/api` request except sign-in is aborted, and so are GETs that read the
  aGate's network interfaces and Wi-Fi, the FranklinWH cloud, LAN scans, the Modbus test
  and the support bundle.
- **mock**: a mock-only bridge for writes, dialog results, rare states and the Network
  tab. Only shots with `"bridge": "mock"` run; nothing is blocked.

## Shot list

`docs/images/_shots.json`:

```json
{
  "shots": [
    {
      "name": "settings-general",
      "bridge": "real",
      "path": "docs/images/tour/07-settings-general-{w}.png",
      "viewports": [1280, 390],
      "tab": "settings",
      "sub": "general",
      "wait": 3
    }
  ]
}
```

| Field | Meaning |
|---|---|
| `name` | used by `--only` |
| `bridge` | `real` or `mock` (see above) |
| `path` | output, relative to the repo; `{w}` is the viewport width |
| `viewports` | `[1280]`, `[390]` or both (heights 900 and 844) |
| `tab` | key for `Alpine.store('app').setActiveTab()`, e.g. `dashboard`, `settings`, `prices` |
| `sub`, `int_tab`, `card` | Settings sub-tab, Integrations tab and card id, sent with the `fwh-open-settings` event |
| `wait_for` | selector to wait for (visible) |
| `wait` | seconds to wait after opening (default 3) |
| `scroll` | selector to scroll into view |
| `clip` | selector: screenshot that element only |
| `full_page` | `true` for the whole page |

The owner reviews the screenshots before they are merged.
