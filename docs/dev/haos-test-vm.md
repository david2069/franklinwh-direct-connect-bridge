# HAOS test VM for the G1 gate

How to build and use the Home Assistant OS VM that the **G1 acceptance run** runs on
([TEST_POLICY.md](../TEST_POLICY.md) §3). It is HAOS `generic-aarch64` under QEMU with HVF,
on an Apple silicon Mac, reachable on `127.0.0.1` only.

**Verified.** Built from scratch with these steps on 2026-12-06: HAOS 18.4, Core 2026.12.0,
Supervisor 2026.12.0. The 0.5.76 add-on, installed as a local app, passed `acceptance.py` with
20 of 20 checks and 2 skipped (the mock-only MQTT checks, #711). Other HAOS versions have not
been tried with these steps.

## Rules

- **One VM at a time on the host.** Before starting, run `pgrep -fl qemu`. Docker Desktop or a
  Podman machine counts as a VM too. Stop yours when finished.
- **Never use host port 8123.** The owner's production Home Assistant listens there.
- **Never test on the owner's production Home Assistant.** This VM is the test system.
- Take a snapshot **only while the VM is off**.

## 1. Prerequisites

```sh
brew install qemu                       # qemu-system-aarch64, qemu-img, the edk2 firmware
python3 -m venv ~/dev/haos-qemu/.venv
~/dev/haos-qemu/.venv/bin/pip install websockets playwright
```

- Google Chrome installed: the scripts launch Playwright with `channel="chrome"`.
- An SSH key at `~/.ssh/id_ed25519.pub`. The one-time setup installs it in the VM's SSH app.

Run the scripts below with that venv's Python (`.venv/bin/python`), or activate it.

## 2. Get the scripts

The scripts live in the shared tools repository `david2069/fwh-tools`, folder `haos-qemu/`
(its README lists each script and port). They keep their state next to themselves
(`disk/`, `results/`), so copy them to the working folder:

```sh
git -C ~/dev/fwh-tools pull
mkdir -p ~/dev/haos-qemu/disk ~/dev/haos-qemu/results/screenshots
cp ~/dev/fwh-tools/haos-qemu/*.py ~/dev/fwh-tools/haos-qemu/start.sh ~/dev/haos-qemu/
```

| Script | What it does |
|---|---|
| `start.sh` | Boots the VM (4 CPUs, 4 GB, a cocoa window); serial log in `results/serial.log` |
| `setup_fresh.py` | One-time setup: HA onboarding, Mosquitto and the MQTT integration, the SSH app |
| `acceptance.py <slug>` | The G1 fresh-install run, with a full trace in `results/runs/` |
| `update_test.py <slug>` | The G1 update-in-place run |
| `sv.py METHOD /endpoint [json] [timeout]` | One Supervisor API call over HA's WebSocket |
| `ws.py '<json>'` | One HA WebSocket command |
| `hatoken.py` | Refreshes the HA access token from `disk/tokens.json` |
| `shot.py`, `ui.py` | Screenshots of HA pages; scripted clicks in the bridge UI |

`start.sh` forwards these host ports, all on `127.0.0.1`:

| Host | Guest | What |
|---|---|---|
| 18080 | 80 | Home Assistant (HAOS 18.x serves HA on :80; :8123 only redirects) |
| 18123 | 8123 | HA's own port |
| 18101 | 8101 | the bridge app's direct port |
| 8102 | 8102 | the bridge's HTTPS port, the same number so its redirect lands (#457) |
| 12222 | 22222 | the SSH app |

## 3. Build the VM

From `~/dev/haos-qemu`, with no other VM running:

```sh
cd ~/dev/haos-qemu
curl -LO https://github.com/home-assistant/operating-system/releases/download/18.4/haos_generic-aarch64-18.4.qcow2.xz
xz -d haos_generic-aarch64-18.4.qcow2.xz
mv haos_generic-aarch64-18.4.qcow2 disk/haos.qcow2
qemu-img resize disk/haos.qcow2 32G

cp "$(brew --prefix qemu)/share/qemu/edk2-arm-vars.fd" disk/efivars.fd
truncate -s 64M disk/efivars.fd

nohup ./start.sh >/dev/null 2>&1 &
```

For a newer HAOS, take the `generic-aarch64` `.qcow2.xz` from the same releases page and
record its version in the run. HA answered on `http://127.0.0.1:18080` about one to two minutes
after the first boot. Until then the page shows HA's preparing screen.

## 4. One-time setup

```sh
.venv/bin/python setup_fresh.py
```

It:

1. onboards HA with a local test user and saves `disk/tokens.json`, which every other script
   reads through `hatoken.py`;
2. installs and starts the Mosquitto app and accepts the MQTT integration that HA offers;
3. installs the SSH app with your `~/.ssh/id_ed25519.pub`, on guest port 22222 (host 12222).

Check it: `ssh -p 12222 root@127.0.0.1 ha info` should answer.

`disk/tokens.json` holds the test user's tokens. It stays in `disk/` and never goes into git.

## 5. Install a branch as a local app

The release `config.yaml` has an `image:` line, so the Supervisor pulls
`ghcr.io/…:{version}`. That image exists only for released versions. To test a branch, copy
its source to the VM as a **local app** with its own slug and no `image:` line, and the VM
builds it from the Dockerfile.

```sh
DIR=fwh_dc_test
SLUG=franklinwh_local_bridge_test
REPO=~/dev/franklinwh-direct-connect-bridge          # your checkout
COMMIT=$(git -C "$REPO" rev-parse HEAD)

ssh -p 12222 root@127.0.0.1 "rm -rf /local_apps/$DIR && mkdir -p /local_apps/$DIR"
git -C "$REPO" archive --format=tar "$COMMIT" | ssh -p 12222 root@127.0.0.1 "tar -x -C /local_apps/$DIR"
ssh -p 12222 root@127.0.0.1 "sed -i -e 's/^slug: .*/slug: \"$SLUG\"/' -e '/^image:/d' /local_apps/$DIR/config.yaml"

.venv/bin/python sv.py POST /store/reload
```

- The store slug is then **`local_<slug>`**, here `local_franklinwh_local_bridge_test`.
- Keep `franklinwh_local_bridge` inside the slug. `acceptance.py` and `update_test.py` stop
  every other started app whose slug contains it, because the copies share port 8101.
- `git archive` copies only committed files. Commit first, and quote that commit with the run.
- After each new commit, copy again, then `sv.py POST /addons/local_<slug>/rebuild`.

## 6. Run G1

```sh
.venv/bin/python acceptance.py local_franklinwh_local_bridge_test
```

It **uninstalls the app first** (a fresh `/data` every run), installs and starts it, walks the
setup wizard on the mock path, then checks the API, Home Assistant, the app log and the
browser console. It prints `PASS`/`FAIL`/`SKIP` per check and writes the trace to
`results/runs/<UTC stamp>_<slug>_<version>/` (`summary.md`, `summary.json`, screenshots, logs,
API answers).

For the update-in-place item of the matrix, install the old version, offer the update, then
run `.venv/bin/python update_test.py <slug>`.

Before judging a run, prove the build is the branch: `/api/live` on
`http://127.0.0.1:18101` must report the branch's version (TEST_POLICY §3, "Prove the build is
the code under test"). What may be published from the trace is in TEST_POLICY §3, "Evidence that
may be published".

## 7. Snapshots and restore

With the VM **off** (stop it from HA, or `ssh -p 12222 root@127.0.0.1 ha host shutdown`, and wait
until `pgrep -fl qemu` shows nothing):

```sh
qemu-img snapshot -c clean-setup disk/haos.qcow2    # create
qemu-img snapshot -l disk/haos.qcow2                # list
qemu-img snapshot -a clean-setup disk/haos.qcow2    # restore
qemu-img snapshot -d clean-setup disk/haos.qcow2    # delete
```

A snapshot right after step 4 saves repeating the build and the one-time setup. Note that
`disk/tokens.json` lives outside the disk image, so a restore does not roll it back with HA.

## 8. Troubleshooting

- **Listing config flows returns 405.** On Core 2026.12 a REST `GET` of the config-flow list
  answers 405. List flows over the WebSocket instead:
  `.venv/bin/python ws.py '{"type":"config_entries/flow/progress"}'`. `setup_fresh.py` does this.
- **The local app does not appear in the store.** Copy it to `/local_apps/<dir>`, not `/addons`:
  `/addons` is not read since add-ons became apps. Then `sv.py POST /store/reload`.
- **The app page is a 404.** In HA 2026 the app's panel is at `/app/<slug>` and its settings at
  `/config/app/<slug>/info`. `/hassio/addon/…` paths are gone.
- **HA does not answer on :18080.** Check `results/serial.log` and wait; the first boot takes a
  minute or two. Check nothing else holds the port: `lsof -iTCP:18080 -sTCP:LISTEN`.
- **`start.sh` fails to start QEMU.** Check that no other VM is running (`pgrep -fl qemu`,
  Docker Desktop, a Podman machine) and that `disk/haos.qcow2` and `disk/efivars.fd` exist.
- **The bridge redirects to HTTPS and the page fails.** With Security on, :8101 redirects to
  :8102. `start.sh` forwards 8102 to the same number for this; nothing else on the host may use it.
