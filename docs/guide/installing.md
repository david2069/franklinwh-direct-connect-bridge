# Installing, in pictures

[Back to the guide index](index.md)

A picture for each step of the three ways to install the bridge. The full text, including
prerequisites, upgrading and troubleshooting, is
[INSTALL.md](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/INSTALL.md).
Where this page and INSTALL.md disagree, INSTALL.md is the reference.

!!! tip "Back up Home Assistant first"
    Before installing the bridge, or any major update, take a Home Assistant backup:
    **Settings → System → Backups → Back up now**. Keeping copies off the premises is
    covered in [Your phone, notifications and access from away](phone-and-remote-access.md#backups-off-the-premises).

The screenshots use **mock gateways only**: no aGate and no cloud account. In the Home
Assistant add-on section, steps 7 to 18 were taken on 2026-12-04 with release 0.5.70; steps
1 to 6 show Home Assistant's own pages, taken on 2026-10-16 on the same Home Assistant
version. The Docker and standalone screenshots were taken on 2026-10-16 with release 0.5.0;
the setup wizard they show has changed since (see the add-on section for the current one).

To try the bridge against an emulated aGate, with Modbus TCP and force dispatch, see
[Testing with the Gateway Emulator](testing-with-the-emulator.md).

---

## From the Home Assistant Marketplace

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">From 0.5.88</span>

The **FranklinWH Direct Connect** integration sets the bridge up for you: it installs the
bridge app, offers the Mosquitto broker if you have none, and adds the aGates the bridge
finds on your network. Its source:
[franklinwh-direct-connect-ha](https://github.com/david2069/franklinwh-direct-connect-ha).

It needs **Home Assistant OS or Supervised** (only these have apps), Home Assistant 2026.11
or later, and bridge app **0.5.88** or later. On Home Assistant Container or Core, install
the bridge with [Docker](#docker) or [pip](#standalone) instead.

!!! note "Not listed in the Marketplace yet"
    Until the Marketplace lists it, add it by its link: **Settings → Marketplace → Add from
    link**, enter `https://github.com/david2069/franklinwh-direct-connect-ha`, then **Add**.
    The Marketplace asks you to connect GitHub first. (Seen on Home Assistant 2026.12.0; the
    download itself wasn't run on the test VM, which has no GitHub connection.)

Taken on 2026-12-13 with integration 0.1.0 and bridge app 0.5.88, on Home Assistant
2026.12.0 (Home Assistant OS, in a virtual machine), with the
[Gateway Emulator](testing-with-the-emulator.md) as the aGate.

1. Install **FranklinWH Direct Connect** from **Settings → Marketplace** (or by its link,
   above), then restart Home Assistant.

2. **Settings → Devices & services → Add integration**, then **FranklinWH Direct Connect**.
   With no bridge app installed, it offers to install it. **Install the app** adds the
   bridge's app repository, installs the app (a 65 MB download) and starts it. Nothing is
   installed until you select it.

    ![Install the FranklinWH Direct Connect Bridge: Install the app](../images/installing/marketplace-1-install.png)

3. Wait while it installs and starts the app.

    ![Adding the repository, installing and starting the app](../images/installing/marketplace-2-installing.png)

4. **Home Assistant entities need an MQTT broker.** If the Mosquitto broker app is installed,
   this step is skipped and the bridge uses it. If not, choose **Install the Mosquitto broker
   app too**, or **Skip** to use the bridge without entities in Home Assistant.

5. **Your aGates.** The bridge scans your network for aGates (port 9000) and lists the ones
   it hasn't added yet. Tick any number, then **Add the ticked aGates**. Or choose **Enter an
   address**, **Demo mode (no aGate)**, or **Later, in the bridge**.

    ![Your aGates: one found, with the choices](../images/installing/marketplace-3-agates.png)

6. Done. The aGate's entities appear in Home Assistant. The bridge's own page is under
   **Settings → Apps → FranklinWH Direct Connect Bridge → Open Web UI**; turn on **Show in
   sidebar** there for a sidebar entry.

    ![Success](../images/installing/marketplace-4-done.png)

**If the bridge app is already installed**, Home Assistant shows it under **Settings →
Devices & services → Discovered** once the integration is installed. **Add** starts at
step 4. An aGate already in the bridge isn't listed again.

**If something fails**, the dialog says why: for example "The app started but didn't
announce itself" (the app is older than 0.5.88: update it), or a port already in use by
another copy of the bridge.

---

## Home Assistant add-on

On a phone, use the Home Assistant Companion app; the add-on is not installed on a home
screen by itself ([why](#on-your-phone-or-tablets-home-screen-docker-and-standalone)).

Taken on Home Assistant OS 18.3 (generic-aarch64) in a virtual machine. Home Assistant
2026.10 calls add-ons **Apps**, so the menus read *Apps* and *App store*; earlier versions
say *Add-ons* and *Add-on Store*. Full text:
[INSTALL.md → Home Assistant add-on](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/INSTALL.md#1-home-assistant-add-on).

1. Start from a Home Assistant OS install that has finished booting.

    ![The Home Assistant OS console, ready](../images/installing/01-haos-console-ready.png)

2. Finish Home Assistant's own onboarding.

    ![Home Assistant's onboarding welcome page](../images/installing/02-ha-onboarding.png)

    ![Home Assistant after onboarding](../images/installing/03-ha-onboarding-done.png)

3. Open **Settings → Apps**.

    ![Home Assistant Settings](../images/installing/04-ha-settings.png)

    ![Settings → Apps, with nothing installed yet](../images/installing/05-ha-apps.png)

4. In the **App store**, open **⋮ → Repositories**.

    ![The App store's menu: Check for updates, Repositories, Registry credentials](../images/installing/06-ha-app-store-menu.png)

5. Select **+ Add**, enter `https://github.com/david2069/franklinwh-direct-connect-bridge`
   and select **Add**.

    ![The Repositories page, empty](../images/installing/07-ha-repositories.png)

    ![The Add repository dialog with the bridge's URL](../images/installing/08-ha-add-repository.png)

    ![The repository added](../images/installing/09-ha-repository-added.png)

6. Back in the App store, find **FranklinWH Direct Connect Bridge**.

    ![The App store searched for FranklinWH](../images/installing/10-ha-store-bridge.png)

7. Open it and select **Install**.

    ![The bridge's app page before installing](../images/installing/11-ha-app-page.png)

    ![The bridge installed and stopped](../images/installing/12-ha-installed.png)

8. **Configuration**: with a real aGate, set `fwh_host` to its IP address. These screenshots
   use a mock gateway, so `fwh_host` was left empty and nothing else was changed.
   `read_only` and `allow_writes` are kept for older setups and no longer block anything
   ([DOCS.md](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/DOCS.md)).

    ![The add-on's Configuration tab with its defaults](../images/installing/13-ha-configuration.png)

9. **Start**, then **Open Web UI**. To open it from the sidebar too, turn on **Show in
   sidebar**: it is off after a fresh install.

    ![The bridge running, with Open Web UI](../images/installing/14-ha-started.png)

10. Read the disclaimer, tick **I have read and agree to the above**, and select
    **Agree & continue**. Inside Home Assistant there is no sign-in: Home Assistant has
    already signed you in.

    ![The unofficial-software disclaimer](../images/installing/15-ha-disclaimer.png)

11. **Set up the bridge** opens and asks what you would like to do: **Connect my
    FranklinWH aGate**, **Explore with a mock gateway** or **I'll set it up myself**. These
    screenshots take **Explore with a mock gateway**.

    ![Wizard: what would you like to do?](../images/installing/16-ha-wizard-intent.png)

12. **How much hardware**: one aGate and one aPower here.

    ![Wizard: how much hardware is installed](../images/installing/17-ha-wizard-hardware.png)

13. **Where is this site**: the timezone schedules run on. **Or type one** starts with
    Home Assistant's timezone, and wins over the list.

    ![Wizard: the site's timezone](../images/installing/18-ha-wizard-timezone.png)

14. **Create mock gateway**. The mock starts right away; the top bar shows it online.

    ![Wizard: create a mock gateway](../images/installing/19-ha-wizard-mock.png)

15. **FranklinWH app account**: optional. **Skip for now**. If you sign in here, **Show** displays the password so you can check it before **Check it works**: each wrong password counts toward FranklinWH's account lockout.

    ![Wizard: the optional FranklinWH account](../images/installing/20-ha-wizard-cloud.png)

16. Check what the gateway reports, answer what it can't tell (the aPower model, pre-filled
    to confirm unless the FranklinWH cloud names it, and what the battery backs up), then
    **Confirm all** and **Continue**. It stays in
    **Settings → Setup** if you want to finish it later.

    ![Wizard: what each gateway reports, and what it can't tell](../images/installing/21-ha-wizard-confirm.png)

17. **Home Assistant**: inside Home Assistant the connection to it is set up for you, and so
    is the MQTT broker once the Mosquitto broker app is installed. **Publish this gateway's
    entities to Home Assistant?** is **Yes** by default; a mock gateway is never published,
    so it makes no difference here. The four checks below it run again every 5 seconds
    ([what each check means](ha-setup-and-notifications.md)). Then **Finish**.

    ![Wizard: the Home Assistant step and its checks](../images/installing/22-ha-wizard-home-assistant.png)

    The setup list follows: **Automatic**, **Mock** or **Custom**, then each part with
    **Done** or **To do**. Select **Close**; the same list is in **Settings → Setup**.

    ![The setup list after the wizard](../images/installing/23-ha-wizard-done.png)

    ![Settings → Setup on a phone](../images/installing/25-ha-setup-390.png){ width="320" }

18. The Dashboard, with the mock gateway live.

    ![The Dashboard inside Home Assistant, with the mock live](../images/installing/24-ha-dashboard-mock.png)

---

!!! note "pvlib is not included"
    The add-on's image leaves out pvlib (about 360 MB) to stay small. The HEMS
    **Next 48 hours** model works without it and says *pvlib not active*. Adding it to
    this install type is planned; see
    [Installing pvlib](hems/forecast-model.md#installing-pvlib).

## Docker

<span class="fwh-pill fwh-pill--added">Added</span> <span class="fwh-pill fwh-pill--version">0.5.88</span>
**A prebuilt image** for each release, for amd64 and arm64:
`ghcr.io/david2069/franklinwh-direct-connect-bridge:<version>`. Nothing is built on your
machine:

```bash
mkdir franklinwh-bridge && cd franklinwh-bridge
curl -fsSLO https://raw.githubusercontent.com/david2069/franklinwh-direct-connect-bridge/main/docker-compose.yml
FWH_HOST=<your aGate IP> docker compose up -d
```

Then continue at step 4 below. To update, download the new release's `docker-compose.yml`
(it names the new version), then `docker compose pull && docker compose up -d`.

### Pull the image by hand (no Compose)

For developers and testers: another way to deploy, quicker than Compose when you switch
between versions.

**Pick the version.** There is no `latest` tag: every image is tagged with its release
version (`0.5.92`). The versions are listed on the
[package page](https://github.com/david2069/franklinwh-direct-connect-bridge/pkgs/container/franklinwh-direct-connect-bridge)
and under [Releases](https://github.com/david2069/franklinwh-direct-connect-bridge/releases).
Pull the version you mean to test, and name it in any bug report. The images are public:
no `docker login`. One tag covers amd64 and arm64; Docker picks yours.

```bash
docker pull ghcr.io/david2069/franklinwh-direct-connect-bridge:X.Y.Z
docker run -d --name franklinwh-direct-connect-bridge --restart unless-stopped \
  -p 8101:8101 -p 8102:8102 \
  -v fwh-dc-data:/data \
  -e TZ=<your time zone> \
  -e ADMIN_USERNAME=<admin> -e ADMIN_PASSWORD=<password> \
  ghcr.io/david2069/franklinwh-direct-connect-bridge:X.Y.Z
```

- **Settings** are the same environment variables as in
  [`docker-compose.yml`](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/docker-compose.yml)
  (`FWH_HOST`, `MQTT_ENABLED`, `MQTT_HOST`, …): pass each with `-e`, or put them in a file and
  pass `--env-file <file>`. With no `FWH_HOST` the setup wizard opens.
- **Keep the same volume** (`fwh-dc-data` here) on every run: it holds the database,
  settings and backups. A new volume is a new install.
- **Check what is running:**
  `docker image inspect ghcr.io/david2069/franklinwh-direct-connect-bridge:X.Y.Z --format '{{ index .Config.Labels "org.opencontainers.image.version" }}'`
  gives the image's version. In the web UI, `/api/version` gives the version and `source_sha`,
  the commit it was built from.

**Change version:**

1. Back up: **Settings → Admin → Storage & Admin → Backups → Create backup**, then
   **Download** it.
2. `docker pull ghcr.io/david2069/franklinwh-direct-connect-bridge:<new version>`
3. `docker rm -f franklinwh-direct-connect-bridge`
4. Run `docker run` as above with the new tag and **the same volume**.

Going back to an older version after a newer one has updated the database is not a tag
change: restore the backup taken before the update into a fresh volume.

!!! warning "One Modbus client at a time"
    Don't point a test container at an aGate that another bridge is already polling. Its
    Modbus client (this bridge) and the other bridge would share the aGate's Modbus TCP
    Server (aGate :502). Use a mock gateway (the setup wizard offers one), or stop the
    other bridge first.

!!! note "The add-on images are for Home Assistant only"
    The `{arch}-franklinwh-direct-connect-bridge` images are what the Home Assistant
    Supervisor installs as the add-on. Outside Home Assistant, use
    `franklinwh-direct-connect-bridge`.

### Build the image yourself (developers)

Taken on Debian 12 (arm64) with Docker Engine from Docker's own apt repository. Full text:
[INSTALL.md → Docker](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/INSTALL.md#2-docker-standalone).

1. Clone the repository and change into it.

    ![git clone of the repository](../images/installing/30-docker-clone.png)

2. Build the image with `docker build -t franklinwh-direct-connect-bridge:dev .`

    ![docker build, start and end of the output](../images/installing/31-docker-build.png)

3. Start it with
   `FWH_HOST=<your aGate IP> docker compose -f docker-compose.yml -f docker-compose.build.yml up -d`
   (the second file swaps in your build; before 0.5.88 a plain `docker compose up -d`). Here the address is
   `192.0.2.10`, a documentation address that stands in for a real aGate.

    ![docker compose up -d, and docker compose ps showing the container healthy](../images/installing/32-docker-compose-up.png)

    !!! note "Exploring with a mock instead of an aGate"
        With `FWH_HOST` set, the bridge registers that address as a real gateway, so the
        setup wizard does not open on its own. Leave `FWH_HOST` out and the setup wizard
        opens: it finds your aGate, or adds a mock gateway
        ([INSTALL.md → Docker](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/INSTALL.md#2-docker-standalone)). To take the rest of these screenshots, the container was recreated
        with a fresh `./data` and a `docker-compose.override.yml` that sets `FWH_HOST=`
        (empty) and `MQTT_ENABLED=false`.

    ![The override file and the container recreated](../images/installing/33-docker-override.png)

4. Open `http://<host>:8101`. The disclaimer comes first. On a current release, Security
   is on from the first start: the bridge sends you to its HTTPS port (`https://<host>:8102`) to sign in, with the admin account
   from `ADMIN_USERNAME` / `ADMIN_PASSWORD` or the one printed once in the startup banner
   ([Security → The first admin](security/sign-in-by-install.md#the-first-admin)). These 0.5.0 screenshots
   predate that.

    ![First open: the disclaimer](../images/installing/34-docker-first-open.png)

5. The setup wizard: **Explore with a mock gateway**, and the same steps as in the add-on
   section above.

    ![Wizard: what would you like to do?](../images/installing/35-docker-wizard-intent.png)

    ![Wizard: create a mock gateway](../images/installing/36-docker-wizard-mock.png)

    ![Wizard: what the mock gateway reports](../images/installing/37-docker-wizard-confirm.png)

    ![Wizard: publishing left off](../images/installing/38-docker-wizard-publish-no.png)

6. The Dashboard, with the mock gateway live.

    ![The Dashboard in Docker, with the mock live](../images/installing/39-docker-dashboard-mock.png)

---

!!! note "pvlib is not included"
    The Docker image leaves out pvlib (about 360 MB) to stay small. The HEMS
    **Next 48 hours** model works without it and says *pvlib not active*. Adding it to
    this install type is planned; see
    [Installing pvlib](hems/forecast-model.md#installing-pvlib).

## Standalone

Python in a virtual environment, on the same Debian 12 machine, from a fresh clone. Full
text:
[INSTALL.md → Without Docker](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/INSTALL.md#without-docker).

1. Create a virtual environment and install with `pip install ".[cloud]"`. Optional:
   `".[cloud,pv]"` also installs pvlib (about 360 MB more) for the HEMS
   Next 48 hours model; you can add it later too. See
   [Installing pvlib](hems/forecast-model.md#installing-pvlib).

    !!! note "From PyPI"
        From 0.5.55, `pip install "franklinwh-direct-connect-bridge[cloud]"` installs it from
        PyPI without a clone. See
        [INSTALL.md → From PyPI](https://github.com/david2069/franklinwh-direct-connect-bridge/blob/main/INSTALL.md#from-pypi).
        The screenshots on this page were taken from a clone.

    ![python3 -m venv and pip install](../images/installing/50-standalone-venv-install.png)

2. Run `franklinwh-direct-connect-bridge run`. From 0.5.65 the short name `fwh-dcb` is the
   same command (`fwh-dcb run`, `fwh-dcb setup`).

    !!! note "Fixed since 0.5.0"
        On 0.5.0 this step stopped with `PermissionError` on `/data`, and a non-editable
        install left out the web UI's files. Both are fixed: a pip install keeps its data
        in `./data` (#410), and `pip install` (from a clone or from PyPI) includes the web
        UI. The screenshot below is from 0.5.0 and shows the editable install that was
        the workaround then.

    ![The editable install and a successful run](../images/installing/52-standalone-editable-run.png)

3. Open `http://<host>:8101`. The disclaimer comes first.

    ![First open: the disclaimer](../images/installing/53-standalone-first-open.png)

4. The setup wizard: **Explore with a mock gateway**, as above.

    ![Wizard: what would you like to do?](../images/installing/54-standalone-wizard-intent.png)

    ![Wizard: create a mock gateway](../images/installing/55-standalone-wizard-mock.png)

5. The Dashboard, with the mock gateway live.

    ![The standalone Dashboard, with the mock live](../images/installing/56-standalone-dashboard-mock.png)

---

## On your phone or tablet's home screen (Docker and standalone)

On a Docker or standalone install, the bridge can be added to a phone or tablet's home
screen and opens full screen, like an app (#888). **Not on the Home Assistant add-on**:
there, use the [Home Assistant Companion app](phone-and-remote-access.md), which also
brings the bridge's notifications. The add-on never offers the bridge as an installed app,
on any of its ports.

1. Open the bridge on its **HTTPS** port (`https://<host>:8102`) and sign in. A phone needs
   to trust the certificate first, unless you use your own: see
   [Trusting the self-signed certificate on a phone](security/tls-and-certificates.md#trusting-the-self-signed-certificate-on-a-phone).
2. Add it to the home screen:
    - **iPhone and iPad (Safari):** the **Share** button → **Add to Home Screen** → **Add**.
    - **Android (Chrome):** the **⋮** menu → **Install app** (or **Add to Home screen**) →
      **Install**.
3. Open **Direct Connect** from the home screen.

The installed app is the same bridge, live: nothing is kept on the phone. When the phone
can't reach the bridge (away from home without a VPN, or the bridge is stopped), it shows
**The bridge can't be reached** with **Try again**. Updates arrive with the bridge's own:
there is nothing to update on the phone.
