"""#970: franklinwh-direct-connect-api 0.7.0. The bridge catches the library's own
AccessoryNotInstalled (raised before anything is sent while 1901 genEn isn't 1), not the
stand-in it kept for older versions, and the names 0.7.0 removed are gone."""
import importlib.util

from franklinwh_direct_connect_bridge import client


def test_the_bridge_catches_the_librarys_own_accessory_not_installed():
    from franklinwh_direct_connect_api import AccessoryNotInstalled
    assert client.AccessoryNotInstalled is AccessoryNotInstalled


def test_the_removed_import_package_is_gone():
    assert importlib.util.find_spec("franklinwh_local") is None
