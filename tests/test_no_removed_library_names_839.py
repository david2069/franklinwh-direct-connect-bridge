"""#839: franklinwh-direct-connect-api 0.7.0 removes the LocalClient / LocalTransport
aliases and the franklinwh_local package. The bridge uses DirectConnectClient (the same
class since 0.4.0), so the next pin move doesn't break the import."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_bridge_uses_no_name_the_library_removes():
    hits = []
    for p in list((ROOT / "src").rglob("*.py")) + list((ROOT / "tests").rglob("*.py")):
        if p.name == Path(__file__).name:
            continue
        for n, line in enumerate(p.read_text().splitlines(), 1):
            if re.search(r"LocalClient|LocalTransport|import franklinwh_local|from franklinwh_local", line):
                hits.append(f"{p.relative_to(ROOT)}:{n}")
    assert hits == []


def test_the_client_is_directconnectclient():
    from franklinwh_direct_connect_api.client import DirectConnectClient
    from franklinwh_direct_connect_bridge import client
    assert client.DirectConnectClient is DirectConnectClient
