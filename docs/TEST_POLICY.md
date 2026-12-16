# Test and release policy: FranklinWH bridges

Applies to **franklinwh-direct-connect-bridge** and **franklinwh-modbus-bridge**: every change that
reaches a user as a Home Assistant add-on, a Docker image or a PyPI package.

Written 2026-10-16, after 0.3.3 and 0.4.0 of the Direct Connect bridge shipped to the add-on store
unable to add a gateway on a fresh install (#81). What went wrong:

- Three feature changes went into two releases within a day.
- No release was installed fresh on Home Assistant OS before it shipped.
- The roster tests stubbed the very function that failed (`db.get_store`), so the suite passed.
- Nothing recorded what the UI showed, what the browser logged or what the add-on logged, so
  there was no trace to compare against when users reported the failure.

The install and update lifecycle (fresh install, update, reinstall, uninstall, Docker, coexistence)
and its effect on HA devices, entities and retained MQTT topics is defined in
franklinwh-modbus-bridge `docs/install-lifecycle.md` (draft: david2069/franklinwh-modbus-bridge#141). This policy says **what must be tested and
recorded**. That document says **which lifecycle paths exist and what each must do**. The G1 matrix
below runs that document's paths.

Reviewed by the franklinwh-modbus-bridge session on 2026-10-16. Its review is folded in.

## 1. Release size

- **One release, one functional area.** Areas:
  - store/migrations
  - poller
  - MQTT/HA identity
  - MQTT/HA lifecycle and clean-up (artefacts, purge)
  - setup wizard/UI
  - HTTP API
  - Modbus
  - scheduler/dispatch
  - packaging
- **A hotfix contains the fix and nothing else.** No feature rides along with a fix.
- **A release PR contains only the version bump and the changelog move** (`python tools/changelog_index.py release X.Y.Z YYYY-MM-DD`, below). The changes it releases
  were merged and gated before it. A version bump touches every place the version lives, together:
  - Direct Connect: `config.yaml`, `pyproject.toml`
  - Modbus bridge: `pyproject.toml`, `__init__.py`, `addon/config.yaml`, `addon/Dockerfile` `BRIDGE_REF`, `addon/CHANGELOG.md`
- **Changelog layout: a short index plus full notes per version.** `CHANGELOG.md` holds the preamble,
  `## [Unreleased]` in full (the working area every change writes into) and then the index under its own `## Releases` heading (so HA's update dialog doesn't show it under
  [Unreleased]; its links are full web addresses), newest first, with one `## YYYY-MM-DD` heading per release day. Each release under it is `### [X.Y.Z](link to docs/changelog/X.Y.Z.md on GitHub)`,
  a counts line (`Added n · Changed n · Fixed n · Removed n`, non-zero kinds only, top-level bullets per
  subsection, other subsections such as Security under their own name) and 3 to 6 highlights: the bold
  lead-ins of its entries (Added and Fixed first), or the area lines when the notes open with a grouped
  summary. The full notes are `docs/changelog/X.Y.Z.md`: a `# X.Y.Z — date` heading, then the section
  exactly as written. Released notes are never reworded or reordered. **Every release writes both**:
  `tools/changelog_index.py release X.Y.Z YYYY-MM-DD` moves `[Unreleased]` into its docs file, adds the
  index entry, updates the docs-site nav and leaves an empty `[Unreleased]`; released index entries are
  left as they are (#1060). Highlights leave out docs pills. `tools/changelog_index.py
  rebuild` regenerates the index and nav from `docs/changelog/`. `tests/test_changelog_index.py` checks
  the layout.
- **Version and kind pills (#1044).** In the release run, mark the release's headline changes in the docs:
  under each headline section's heading, a kind pill (Breaking, Added, Changed, Fixed or Removed) and the
  version pill, and the same at the top of `docs/changelog/X.Y.Z.md`. Anything a user on an older release
  must know (Breaking, a behaviour change) gets one; routine entries don't. How to write them:
  [Pills](dev/pills.md).
- **The release moves `docker-compose.yml`'s image tag to the new version** (#1178): `image: ghcr.io/david2069/franklinwh-direct-connect-bridge:X.Y.Z`. `tests/test_standalone_image_1178.py` fails until it matches `pyproject.toml`.
- **Publishing to PyPI (#782): a `vX.Y.Z` tag, before G1s.** The tag goes on the release branch head,
  the same commit the GHCR images were built from (`publish-image.yml`, run by hand with `ref=release/X.Y.Z`
  and `push=true`; it builds the add-on image per arch and the standalone image, amd64 and arm64, #1178),
  after the images are pushed and
  before G1s, so the G1s pip leg installs what users will get. `.github/workflows/release.yml` builds the
  sdist and wheel, checks that the tag matches `pyproject.toml`'s version, and then waits in the GitHub
  environment `pypi` until the owner approves; only then does it publish, by trusted publishing (no
  stored token). **A version published to PyPI can never be reused**, even if deleted: if G1s fails, or
  the release branch changes after the tag, that version is spent and the fix ships as the next patch,
  as with a GHCR tag. The release PR is merged with a merge commit, so the tagged commit is on `main`.
  Once PyPI has the version, the same run creates the **GitHub Release** for the tag (owner,
  2026-12-11): its notes are `docs/changelog/X.Y.Z.md` as `tools/release_notes.py` renders it (pills as
  bold text, links to the docs page and PyPI), with the wheel and sdist attached. The changelog page
  stays the one source of the notes: fix them there, not on the Release.
  Until the owner has set up the PyPI trusted publisher and the `pypi` environment, no tag is pushed and
  G1s installs the release ref.
- **Anything that changes how HA identifies things** (device identifiers, `unique_id`, device or entity
  naming, MQTT topics, add-on slug) is **released alone**. Its notes say exactly what users will see change.
- **Up to two releases a day** (owner, 2026-10-31; it was one). Each passes its own gates, G1
  included, and is published and merged on its own. A release that changes how HA identifies
  things is the only release that day. A hotfix for a release doesn't count toward the two.

## 2. Gates

Every change passes the gates its risk requires. A release passes all of them.

| Gate | What | Required for |
|---|---|---|
| **G0 Suite** | Full suite green **on the pinned dependency set the image uses**. Modbus bridge: `pytest -m "not hardware"` with `constraints.txt`, plus `ruff check src/ tests/`. Each fix has a regression test **seen failing without the fix**. A test must not stub the component it is testing; stub only its edges (network, device, clock). | every PR |
| **G0 Install smoke** | `.github/workflows/install-smoke.yml`, green: the two standalone installs INSTALL.md offers (Docker Compose; pip into a fresh venv), each with and without a broker. Jobs `docker-mqtt`, `docker-nomqtt`, `python-mqtt`, `python-nomqtt` run `tools/install_smoke.py`: health, a mock gateway added and polling, its discovery configs retained (with a broker), no ERROR or Traceback in the log. Follows the shared fwh-tools "install-smoke" spec (#409). Direct Connect: a fresh install starts with Security on (#457), so the jobs also check that 8101 redirects to HTTPS, that the HTTPS port answers with the bridge's own certificate and asks for a sign-in, and sign in as the first admin (`--https`). | every PR (CI) |
| **G1 HAOS acceptance** | Scripted run on the HAOS test VM, with a trace (§3). | every release; any PR touching setup, store, MQTT/HA identity or lifecycle, add-on config or packaging |
| **G1s Standalone acceptance** (Direct Connect) | `tools/standalone_acceptance.py container` and `pip`, against the **published** release: the GHCR image run as `docker-compose.yml` runs it (docker or podman), and a fresh venv installing the release: from PyPI (`pip --from-pypi --version X.Y.Z`, which installs `franklinwh-direct-connect-bridge[cloud]==X.Y.Z`) once releases are published there (#782), and the release ref (`pip --ref release/X.Y.Z`) until then. Each is a new install: the install-smoke checks over HTTPS plus a browser pass at desktop and phone size (8101 lands on the sign-in page, the first admin signs in, no console errors, no failed calls). Its `summary.md` is pasted in the release PR. Docker Desktop or the Podman machine counts as the one VM. Added 2026-11-05: until then only the add-on had a release-gate run, and a pip install had shipped without its web UI (#487). | every release |
| **G2 Real hardware** | Reference aGate, under §4. | device I/O, dispatch, writes, Modbus, anything "critical" in CLAUDE.md |
| **G3 Sign-off** | When G0–G2 have passed, the **agent advises the owner that the merge will happen**. It names the PRs, the order and the gate results, then merges. The owner does not merge, and can stop it. Before merging, the agent checks the PR is still open and mergeable; afterwards it checks `main` (version, CHANGELOG). A failed or skipped gate is stated in the advice; the agent does not merge past it without the owner's word. | every release |

A **failed or skipped gate is stated in the PR**. It is never left out.

**A check that passes only on retry is a failure**, and it gets an issue.

## 3. G1: HAOS acceptance run

### Environment

- HAOS `generic-aarch64` under QEMU (`~/dev/haos-qemu`, `start.sh`), current stable HAOS.
- How to build, set up and use it: [HAOS test VM](dev/haos-test-vm.md).
- **Record the HAOS, Core and Supervisor versions in every run.**
- Mosquitto add-on installed, and the HA MQTT integration accepted.
- HA is served on guest **:80** in HAOS 18.x; guest :8123 only redirects. Forward :80.
- **The test VM must not use host port 8123**, because the owner's HA Live (VirtualBox) listens there.
  Bridges coexisting on one VM use distinct host ports.
- Browser automation: HA 2026.10's ingress iframe is not listed in Playwright's `page.frames`. Reach
  it with `page.frame_locator("iframe").first` and wait on its content. Or drive the add-on's own
  port and screenshot the panel.

### Prove the build is the code under test

**Before judging a run, prove the running code is the branch.** If you can't, the run tested
something else and does not count.

- **Direct Connect bridge:** `config.yaml` names a prebuilt image (`image:`), so a store install from
  `repo#branch` makes the Supervisor pull the image of the version `config.yaml` names, and nothing
  is built: **it runs the release, not the branch**, and does not count (#1225; reported by the
  Modbus Bridge session 2026-12-15, which hit the same with its own `image:`). Test a branch as a
  **local app** instead: its source copied to `/local_apps` with no `image:` line, so the VM builds
  it ([HAOS test VM → Install a branch as a local app](dev/haos-test-vm.md)). Prove it with
  `/api/version`, which reports `version` and `source_sha`: the commit must be the branch's.
- **Modbus bridge:** a store install from `repo#branch` builds the **last release tag** (pinned
  `BRIDGE_REF`, its #140), so it does not count. Until its build provenance ships, prove the build
  with a local add-on built with `BRIDGE_REF=<commit>` plus the `Bridge started (env=ha_addon, v…)`
  log line.

### Gateways for G1

- **Mock/demo gateway**: the fresh-install wizard path.
- Some lifecycle paths need **a gateway that isn't a mock**: clean-up that skips mocks by design, and
  identity migration, which needs a real serial. Proposed for both repos: a **Modbus TCP and Direct
  Connect simulator** replaying a captured, **masked** aGate map. It gives real-gateway code paths with no
  single-client conflict. Until it exists, those paths need G2.

### Matrix (each a fresh run with its own trace)

1. **Fresh install, default options**, through the setup wizard's mock/demo path in a real browser.
2. **Update in place** from the previous release with a configured gateway: devices, entities and
   history survive with no orphans and no duplicates (see install-lifecycle.md).
3. **Reinstall keeping data** and **uninstall + purge**: the outcomes install-lifecycle.md specifies.
   Measured by the Modbus bridge session on HAOS 18.3 / Supervisor 2026.10.2, not yet verified for the
   Direct Connect bridge:
   - the Supervisor deletes `/data` on **every** uninstall, "keep data" included;
   - only the mapped `addon_config` folder survives a keep-data uninstall;
   - the slug, and so the data folder, includes a hash of the repository URL, so installing from
     another URL or branch is a new install.

   A store in `/data` therefore has no "reinstall keeping data" path. Test what the bridge actually does.
4. **Coexistence**: both bridges installed in one HA, with no clash of devices, entities or topics.
5. **Docker update in place**: the previous release's image built and run by Docker Compose with a gateway, then this one
   on the same `./data` volume. The store migrates, and the gateway and its retained topics survive with no duplicates.
   Runs on the Debian VM (`~/dev/debian-qemu-g1d`) until it is scripted in CI (#409).

### The trace (every run, kept per run)

`results/runs/<UTC stamp>_<slug>_<version>/`:

- `summary.md` / `summary.json`: versions, pass/fail per check, notes
- `screenshots/`: **every wizard screen**, the add-on page, its Configuration tab with defaults, the
  ingress panel, the dashboard after setup, and the HA device page
- `addon.log`: the add-on log **for this run only**. The Supervisor keeps an add-on's log across
  reinstalls, so filter it by the run's start time.
- `browser-console.log`: console errors/warnings and uncaught page errors (Modbus bridge: plus
  `tools/console_gate.py` output, which its CLAUDE.md requires after any JS/HTML change)
- `http-failures.log`: every request from the UI that answered ≥ 400 or failed. Requests the browser
  cancelled during navigation are not failures.
- `api/*.json`: the raw API answers the checks were judged on
- `api/inventory-before.json` / `api/inventory-after.json`: retained MQTT topics under
  `homeassistant/` and every reserved prefix (`fwh_mb`, `franklinwh`, `fwh_dc`, `franklinwh-local`,
  `fwhai`, …), plus HA's device and entity registries and states

### Pass criteria

- The wizard completes with **no error banner**.
- A gateway is added, polls, and appears in HA as one device whose entities are available. Check
  **only the run's own device**: HA keeps devices from earlier installs.
- The setup checks are all true.
- **No ERROR or Traceback** in the add-on log, **no console errors**, **no failed UI calls**.
- **Inventory diff:**
  - the run's own devices and topics match what the lifecycle path requires;
  - **everything else is byte-for-byte unchanged**. That catches a bridge touching another producer's records.
- **Every port the add-on exposes refuses unauthenticated admin calls.**

**Every check must be shown to fail on a known-bad build before it is trusted.** Run the new check
against the previous broken release, or against the fix reverted. A check that has never failed can
pass falsely. The first G1 script's "no error banner" check reported PASS on Direct Connect 0.4.0
while the banner was on screen, because its selector missed the element. Known-bad baselines:
- Direct Connect 0.4.0 (setup)
- Modbus bridge 0.2.5 (Power History above 15 kW)

**Baseline failures:**
- Running the same matrix on the previous release gives the baseline.
- A failure that is **new** compared with the baseline blocks the release.
- A failure that also exists in the baseline may be accepted only if:
  - it is listed in the PR with its open issue number, **and**
  - it is **outside the area being released**.

  Otherwise a release could accept the very defect it was meant to fix.

### Evidence that may be published

The PR body carries `summary.md` and selected screenshots **from mock/demo runs only**. Real-hardware
runs stay local; quote masked output inline. No serials, LAN IPs or site data, per CLAUDE.md.
Security findings (for example an unauthenticated port) go to a private advisory, not into a public PR.

## 4. G2: Real-aGate access

### Every test

- **Read-only by default.** Writes, mode changes and dispatch need the owner's go-ahead **in that
  session**. An approval relayed by another session does not count.
- Record which other clients were active (Direct Connect :9000 and Modbus :502) during the test.

### Modbus :502 (single client)

- **The aGate's Modbus :502 serves one client.** Never open :502 while another client is polling it.
- **Probes are clients too.** A wizard Search or Test, or the library's discovery, opens :502.
- A Direct Connect test **switches the bridge's Modbus path off before adding the real gateway**.
- **Clients sit on different hosts.** Counting sockets on one host proves nothing about the others.
  List every known client host and check each one:
  - the Mac mini (Docker)
  - HA Live (VirtualBox)
  - the QEMU test VM, which is NATed, so its connections show as the laptop's sockets
  - any other Docker host
- When :502 is needed:
  1. coordinate, and stop the other client;
  2. **verify the stop on every client host**;
  3. test;
  4. restart the other client;
  5. record the downtime.

### Writes and dispatch

- **A written plan comes first:** the register(s) or command, the expected effect, how it is reverted,
  and the hardware revert timer.
- **Measure the result, not just the acknowledgement.** Read back the commanded value **and** measure
  the effect (for example battery W against the command). "Command accepted" misses defects like
  "Force Discharge goes to 100%".
- **Restore the starting state.** Record mode and SoC before and after, and put the prior mode back.
- **Never between 17:30 and 20:00** (peak).

### Deploying to the owner's live bridges

A deploy is a **restart**. It releases active battery commands and re-fires schedules whose window is
open. Deploy per the repo's restart practice (Modbus bridge: `docs/restarts-and-shutdown.md`):
- no active command or schedule;
- outside 17:30–20:00;
- check the connect line in the log afterwards.

## 5. Shared identity rules (both bridges in one Home Assistant)

Each bridge owns its own namespace. No identifier may be produced by both.

| | Direct Connect bridge (current) | Modbus bridge (v0.2.6, as reported by that repo's session, 2026-10-16) |
|---|---|---|
| Add-on slug | `franklinwh_local_bridge` (never rename) | `franklinwh_modbus_bridge` |
| Ports | 8101 | ingress 8099; direct port off by default |
| MQTT state prefix | `franklinwh-local/<node>/…` | `fwh_mb/<short_id>/…` (legacy installs: `franklinwh/…`) |
| HA device `identifiers` | `franklinwh_<node>` (node = **full** serial, lower case) | `<prefix>_modbus_<SERIAL>`; before 0.2.4: `franklinwh_<SERIAL>` (upper case) |
| `unique_id` | `franklinwh_<node>_<key>` | `<prefix>_<short_id>_<slug>` (short_id = last 8 of the serial); legacy `franklinwh_<serial8>_<slug>` |
| Device name | `FranklinWH Direct <last 8 of serial>` | `FranklinWH Modbus <last 8 of serial>`; mocks `… (mock)` |

**Reserved prefixes:**
- **Today, in Modbus bridge code:** `fwhai`, `fwh_ai`, `fwh_lb`.
- **Pending** (install-lifecycle remediation plan, needs the owner's approval): `fwh_dc` and `franklinwh-local`, for the Direct Connect bridge.

**Known near-collision:** the Direct Connect bridge's device identifier `franklinwh_<serial>` and the
Modbus bridge's pre-0.2.4 `franklinwh_<SERIAL>` differ **only by case**. If either side ever
normalises case, the two bridges' devices merge. The `unique_id`s do not collide today: the Direct
Connect bridge uses the full serial and the Modbus bridge the last 8 characters.

HA 2026.10 does not use the published `object_id`: entity IDs are derived from the device name
(`sensor.franklinwh_direct_<serial8>_…`). **Renaming a device therefore changes the entity IDs of
new installs.**

- **Decided for the Direct Connect bridge (owner, 2026-10-16):** move to the `fwh_dc` prefix for MQTT
  topics, device identifiers and `unique_id`s, as a release of its own with a migration (#92).
  Device names and entity_ids stay.
- **Background:** `franklinwh_<serial>` is a generic prefix that more than one producer has used
  (Direct Connect, the Modbus bridge before 0.2.4, FWHAI). Each bridge should carry a bridge-specific
  prefix. Changing one is an identity change (§1): released alone, with a migration that leaves no orphans.
- Changing an identifier, a `unique_id` or the device naming is a **breaking change for HA history**.
  It needs a migration or a documented rename, and G1 matrix item 2.

## 6. Sign-off checklist (release PR)

- [ ] One functional area; the PR has only the version bump and CHANGELOG
- [ ] Every version location bumped together (Modbus bridge: add-on `version` == `BRIDGE_REF` tag == the tag being pushed)
- [ ] G0: suite count on the pinned dependency set, plus the regression tests named
- [ ] Library pins moved only under §7 (impact list in the PR; upgrade plan issue linked for breaking changes)
- [ ] G1: `summary.md` of every matrix run pasted, with baseline differences listed
- [ ] G1s (Direct Connect): `summary.md` of the `container` and `pip` runs pasted
- [ ] PyPI (Direct Connect, once set up, #782): `vX.Y.Z` tag on the release branch head, `release.yml` run approved and green, and the G1s `pip` run made with `--from-pypi`
- [ ] Build proven to be the branch (§3)
- [ ] Every new check seen failing on a known-bad build
- [ ] Known failures each linked to an open issue, and outside the area released
- [ ] G2 done, or "not needed because …"
- [ ] No site data in the PR, the CHANGELOG or the commits
- [ ] Deploy to the owner's live bridges per §4, if any
- [ ] Merge advised to the owner (PRs, order, gate results); the agent merges and checks `main` afterwards (G3)

## 7. Library updates

Added 2026-12-01 (owner): **a library release never reaches users by itself.** The libraries
the bridges are built on (FranklinWH APIs, `franklinwh-modbus`, `franklinwh-cloud`, and the
shared packages such as system-view, ha-notify, hems and cloud-analytics) are pinned to an
exact version (`==X.Y.Z`); a test fails the suite on an open range. A new release, or a peer
session announcing one, changes nothing until a pin PR moves it.

**Every pin move:**

1. Read the release notes of **every** version between the old and the new pin, not a summary.
2. Search the bridge for each changed or removed name and behaviour, and list what it touches.
3. Write that impact list in the PR, with a test for each behaviour the bridge relies on,
   seen failing first where the change would break it.
4. G0 on the new pin, then G1; G2 as well when the library drives the aGate (force,
   dispatch, writes, or how connections to the aGate are opened and held).
5. The pin move is its own PR and its own release area (§1), not bundled with features.

**A release with breaking changes** (anything removed, renamed, a changed return value or a
changed default) needs a written **upgrade plan**, agreed with the owner before any code. It is
an issue on this repo that gives:

- each breaking change, quoted from the release notes, with where the bridge uses it (file:line)
  or "not used";
- what the bridge changes for each (code, settings, docs), and anything the user sees or must do;
- the tests that prove it, and which gates run (G0/G1/G2);
- the release it goes in, and how to go back (the previous pin) if it fails.

If the plan shows nothing in the bridge uses the breaking part, it says so with the search
that shows it, and the pin moves as a normal update.
