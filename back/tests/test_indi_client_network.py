import time

import pytest

from services.drivers.indi_client import (
    INTERFACE_CCD,
    INTERFACE_FILTER,
    INTERFACE_FOCUSER,
    INTERFACE_TELESCOPE,
    IndiClient,
)

pytestmark = pytest.mark.indi


@pytest.fixture
def client(indi_server):
    c = IndiClient(indi_server["host"], indi_server["port"])
    assert c.connect()
    yield c
    c.disconnect()


def test_unreachable_server_returns_false():
    c = IndiClient("127.0.0.1", 1)
    assert c.connect(timeout=1) is False
    assert not c.is_connected()


def test_lists_simulator_devices_with_interfaces(client, indi_server):
    for key, bit in [
        ("telescope", INTERFACE_TELESCOPE),
        ("camera", INTERFACE_CCD),
        ("focuser", INTERFACE_FOCUSER),
        ("filterwheel", INTERFACE_FILTER),
    ]:
        device = indi_server[key]
        assert client.wait_property(device, "DRIVER_INFO", timeout=5) is not None
        assert client.interfaces(device) & bit, device
    assert set(indi_server[k] for k in ("telescope", "camera", "focuser", "filterwheel")) <= set(client.devices())


def test_connect_device_turns_connection_on(client, indi_server):
    assert client.connect_device(indi_server["focuser"])
    assert client.get_value(indi_server["focuser"], "CONNECTION", "CONNECT") is True


def test_connect_unknown_device_returns_false(client):
    assert client.connect_device("No Such Device", timeout=1) is False


def test_set_number_is_acknowledged(client, indi_server):
    focuser = indi_server["focuser"]
    assert client.connect_device(focuser)
    assert client.wait_property(focuser, "ABS_FOCUS_POSITION", timeout=5) is not None
    since = client.mark(focuser, "ABS_FOCUS_POSITION")
    client.set_number(focuser, "ABS_FOCUS_POSITION", {"FOCUS_ABSOLUTE_POSITION": 1234})
    until = lambda p: p.values["FOCUS_ABSOLUTE_POSITION"] == 1234  # noqa: E731
    assert client.wait_update(focuser, "ABS_FOCUS_POSITION", since, timeout=30, until=until) == "Ok"
    assert client.get_value(focuser, "ABS_FOCUS_POSITION", "FOCUS_ABSOLUTE_POSITION") == 1234


def test_blob_capture_returns_fits(client, indi_server):
    camera = indi_server["camera"]
    assert client.connect_device(camera)
    client.enable_blob(camera)
    assert client.wait_property(camera, "CCD_EXPOSURE", timeout=5) is not None
    since = time.monotonic()
    client.set_number(camera, "CCD_EXPOSURE", {"CCD_EXPOSURE_VALUE": 0.1})
    blob = client.wait_blob(camera, since, timeout=30)
    assert blob is not None
    assert blob.format == ".fits"
    assert blob.data.startswith(b"SIMPLE")
