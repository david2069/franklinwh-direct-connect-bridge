"""#1099: the library calls of one bridge operation share one TCP connection to the Modbus
TCP Server (aGate :502), from _connect to _close, and the socket is closed after _close (#895).
The fake scan opens nothing; on the aGate the library's connect() makes 3 of its own.

Runs the real franklinwh-modbus FranklinWHController; only the pysunspec2 device under it is
a fake, which counts the TCP connects its client makes and whether a socket is open."""
import pytest

from franklinwh_direct_connect_bridge import battery_control as bc

ctl = pytest.importorskip("franklinwh_modbus.controller")


class _Client:
    def __init__(self, box):
        self.box, self.socket = box, None

    def connect(self):
        self.box["connects"] += 1
        self.socket = object()

    def disconnect(self):
        self.socket = None

    def read(self, *a, **k):
        if self.socket is None:            # a read needs the shared socket open
            self.box["reads_without_socket"] += 1
        return b"\x00\x00"

    write = read


class _Dev:
    box: dict = {}

    def __init__(self, **kw):
        self.client = _Client(self.box)
        self.models = {704: [], 713: [], 701: []}
        _Dev.last = self

    def scan(self, **kw):
        pass

    def write(self, addr, data):
        return self.client.write(addr, data)

    def disconnect(self):
        self.client.disconnect()

    def close(self):
        pass


@pytest.fixture
def box(monkeypatch):
    b = {"connects": 0, "reads_without_socket": 0}
    _Dev.box = b
    monkeypatch.setattr(ctl, "SunSpecModbusClientDeviceTCP", _Dev)
    monkeypatch.setattr(ctl.FranklinWHController, "discover_ratings", lambda self: None)
    monkeypatch.setattr(ctl.FranklinWHController, "_check_orphaned_vpp", lambda self: None)
    monkeypatch.setattr(bc, "_no_connect_writes", lambda c: None)
    monkeypatch.setattr(bc, "pause_for", lambda h: None)
    monkeypatch.setattr(bc, "effective_target", lambda h: ("192.0.2.9", 502))
    monkeypatch.setattr(bc, "unit_id_for", lambda h: 1)
    return b


def _io_call(c):
    """Any library call that goes through its I/O wrapper, as each bridge read does."""
    return ctl._io(lambda self: self.dev.client.read())(c)


def test_one_operation_is_one_connection(box):
    c, _ = bc._connect("192.0.2.9")
    for _ in range(4):
        _io_call(c)
    bc._close(c)
    assert box["connects"] == 1
    assert box["reads_without_socket"] == 0


def test_the_socket_is_closed_after_close(box):
    c, _ = bc._connect("192.0.2.9")
    _io_call(c)
    client = _Dev.last.client
    bc._close(c)
    assert client.socket is None and c.dev is None


def test_the_next_operation_opens_a_new_connection(box):
    for _ in range(2):
        c, _ = bc._connect("192.0.2.9")
        _io_call(c)
        bc._close(c)
    assert box["connects"] == 2


def test_a_failed_connect_releases_the_lock_and_leaves_no_socket(box, monkeypatch):
    def _bad_scan(self, **kw):
        raise OSError("no route")
    monkeypatch.setattr(_Dev, "scan", _bad_scan)
    monkeypatch.setattr(bc, "_record", lambda *a, **k: None)
    with pytest.raises(ConnectionError):
        bc._connect("192.0.2.9")
    assert _Dev.last.client.socket is None
    lk = bc._modbus_lock("192.0.2.9")
    assert lk.acquire(timeout=0)
    lk.release()


def test_the_library_scan_shares_the_connection(box, monkeypatch):
    """franklinwh-modbus 0.20.1 (#201): connect() scans on the shared socket, one connect.
    The fake scan has pysunspec2's signature: it connects and disconnects for itself unless
    told connect=False, and calls ``progress``. 0.20.0 passed the base address as
    ``progress``; this fake then makes 0.20.0 open 3, as measured on the aGate."""
    def _scan(self, progress=None, delay=None, connect=True, full_model_read=True):
        if connect:
            self.client.connect()
        try:
            if progress is not None:
                progress("scanning")
        finally:
            if connect:
                self.client.disconnect()
    monkeypatch.setattr(_Dev, "scan", _scan)
    c, _ = bc._connect("192.0.2.9")
    _io_call(c)
    bc._close(c)
    assert box["connects"] == 1

