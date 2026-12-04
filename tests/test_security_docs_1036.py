"""#1036: Security became a docs section. The old page's URL (/guide/security/) is the
section's index, and every anchor the old page had still lands there."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
SEC = ROOT / "docs/guide/security"
OLD = ["in-short", "home-assistant-add-on-or-standalone-two-separate-ways",
       "trusted-networks-available-now", "the-https-port-available-now",
       "upgrading-install-vs-new-install", "turning-security-on-upgrading-install",
       "turning-security-off-new-install", "who-gets-in-and-as-what",
       "home-assistant-users-the-sidebar-panel", "the-first-admin", "signing-in", "roles",
       "custom-roles-standalone", "api-access-tokens", "docker-and-python-pip-installs",
       "https-certificate", "trusting-the-self-signed-certificate-on-a-phone",
       "how-a-request-is-decided", "first-start-of-a-new-install",
       "upgrading-an-existing-install", "later-not-in-457", "accounts-while-security-is-off"]
PAGES = ["index.md", "sign-in-by-install.md", "sign-in-by-device.md",
         "tls-and-certificates.md", "api-access.md", "best-practices.md"]


def _slug(h):
    return re.sub(r"[\s]+", "-", re.sub(r"[^\w\s-]", "", h.lower()).strip())


def _anchors(md):
    text = md.read_text()
    ids = set(re.findall(r'<span id="([^"]+)"></span>', text))
    ids |= {_slug(h) for h in re.findall(r"^#{2,4} (.+)$", text, re.M)}
    return ids


def test_every_old_anchor_lands_on_the_index():
    missing = [a for a in OLD if a not in _anchors(SEC / "index.md")]
    assert not missing, missing


def test_the_section_is_in_the_nav_and_the_old_page_is_a_pointer():
    nav = (ROOT / "mkdocs.yml").read_text()
    assert "- Security and access:" in nav
    for p in PAGES:
        assert (SEC / p).is_file(), p
        assert f"guide/security/{p}" in nav, p
    assert "guide/security.md" in nav[nav.index("exclude_docs"):nav.index("plugins:")]
    stub = (ROOT / "docs/guide/security.md").read_text()
    assert all(f"security/{p}" in stub for p in PAGES)


def test_the_apps_guide_link_still_opens_the_section():
    html = (ROOT / "src/franklinwh_direct_connect_bridge/templates/tabs/settings.html").read_text()
    assert "guideUrl('security/')" in html
