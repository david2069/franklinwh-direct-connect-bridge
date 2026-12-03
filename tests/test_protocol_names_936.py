"""#936 (owner 2026-12-02): labels name the protocol (Direct Connect, Modbus TCP Server, AWS
IoT, the web UI), never a port number: ports can be customised. A real host:port may still
show as a detail (an address, a tooltip, a setting), but no label is ":9000", ":502" etc."""
import pathlib
import re

PKG = pathlib.Path(__file__).resolve().parents[1] / "src" / "franklinwh_direct_connect_bridge"
FILES = [*sorted((PKG / "templates").rglob("*.html")), *sorted((PKG / "static/js").glob("*.js"))]

# A port glued to a colon, as a label: ":9000", ":502", ":8101", ":8883", or the same built
# from the port setting (':' + $store.app.ports.dc, ":<span x-text="$store.app.ports.modbus">).
BARE = re.compile(r"(?:^|[\s>(]):(9000|502|8101|8883)\b"
                  r"|'\s?:'\s*\+\s*(\$store\.app\.|this\.|window\.FWH_BOOT\.)ports\."
                  r"|'[^']*\s:'\s*\+\s*(\$store\.app\.|this\.|window\.FWH_BOOT\.)ports\."
                  r"|:<span x-text=\"\$store\.app\.ports\.")


def _code(text, suffix):
    if suffix == ".html":
        text = re.sub(r"<!--.*?-->|\{#.*?#\}", "", text, flags=re.S)
    return "\n".join(l for l in text.split("\n")
                     if not l.lstrip().startswith(("//", "*", "/*", "#")))


def test_no_label_is_a_port_number():
    bad = []
    for f in FILES:
        for n, line in enumerate(_code(f.read_text(), f.suffix).split("\n"), 1):
            if BARE.search(line):
                bad.append(f"{f.name}: {line.strip()[:120]}")
    assert not bad, "\n".join(bad)


def test_the_names_are_there():
    net = (PKG / "templates/tabs/network.html").read_text()
    assert "Direct Connect" in net and "Modbus TCP Server" in net and "AWS IoT" in net
    app = (PKG / "static/js/app.js").read_text()
    assert "'aGate · Direct Connect'" in app


def test_the_health_check_names_direct_connect():
    from franklinwh_direct_connect_bridge import troubleshoot
    rows = troubleshoot.health({"ping": True, "local_api": False, "error": "refused"}, {}, 30, port=9000)
    row = next(r for r in rows if r["key"] == "local_api")
    assert row["label"] == "Direct Connect" and "port 9000" in row["detail"]
