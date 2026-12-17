"""Côté de pilier et coupure du suivi, par pilote."""
import time
from datetime import datetime, timezone

import pytest

from services.configurator import CONFIG
from services.interfaces import alpaca
from services.interfaces.alpaca import AlpacaTelescope
from services.interfaces.indi import IndiTelescope
from services.interfaces.simulator import SimulatorTelescope
from services.meridian import hour_angle

LATITUDE, LONGITUDE, DEC = 50.67, 3.13, 20.0


# ------------------------------------------------------------------- Alpaca

@pytest.mark.parametrize("response, expected", [
    ({"Value": 0}, "east"), ({"Value": 1}, "west"), ({"Value": -1}, None), ({}, None),
])
def test_alpaca_pier_side(monkeypatch, response, expected):
    monkeypatch.setattr(alpaca.alpaca_telescope_client, "_make_request", lambda *a, **k: response)
    assert AlpacaTelescope().get_pier_side() == expected


def _network_error(*args, **kwargs):
    raise ConnectionError("coupure")


def test_alpaca_errors_are_not_raised(monkeypatch):
    monkeypatch.setattr(alpaca.alpaca_telescope_client, "_make_request", _network_error)
    assert AlpacaTelescope().get_pier_side() is None
    assert AlpacaTelescope().telescope_stop_tracking() is False


def test_alpaca_stops_tracking(monkeypatch):
    sent = []
    monkeypatch.setattr(alpaca.alpaca_telescope_client, "_make_request",
                        lambda method, endpoint, data=None, **k: sent.append((method, endpoint, data)) or {})
    assert AlpacaTelescope().telescope_stop_tracking() is True
    assert sent == [("PUT", "tracking", {"Tracking": False})]


def test_built_in_simulator_has_no_pier_side():
    simulator = SimulatorTelescope()
    assert simulator.get_pier_side() is None
    assert simulator.telescope_stop_tracking() is True


# --------------------------------------------------------------------- INDI

def test_indi_not_connected():
    t = IndiTelescope("127.0.0.1", 1, {"telescope": "x"})
    assert t.get_pier_side() is None
    assert t.telescope_stop_tracking() is False


@pytest.fixture
def mount(own_indi_server, monkeypatch):
    monkeypatch.setitem(CONFIG["telescope"], "has_gps", False)
    t = IndiTelescope(own_indi_server["host"], own_indi_server["port"], {"telescope": own_indi_server["telescope"]})
    t.connect()
    t.telescope_unpark()
    assert t.sync_location(LATITUDE, LONGITUDE, 45.0)
    yield t
    t.close()


@pytest.mark.indi
def test_indi_stops_and_resumes_tracking(mount):
    tracking = lambda: mount.client.get_value(mount.telescope, "TELESCOPE_TRACK_STATE", "TRACK_ON")  # noqa: E731
    assert mount.telescope_set_tracking(0) is True
    assert tracking() is True
    assert mount.telescope_stop_tracking() is True
    assert tracking() is False
    assert mount.telescope_set_tracking(0) is True
    assert tracking() is True


@pytest.mark.indi
def test_indi_goto_after_the_meridian_changes_side_and_waits_for_the_move(mount):
    def ha(ra):
        return hour_angle(ra, DEC, LONGITUDE, datetime.now(timezone.utc))

    assert mount.slew_to_target((ha(0.0) / 60 + 1) % 24, DEC)  # AH -1 h : approche, le trajet suivant est court
    ra = (ha(0.0) / 60 + 1.2 / 60) % 24
    assert mount.slew_to_target(ra, DEC)
    assert ha(ra) < 0, "méridien déjà passé : pointage trop lent pour ce test"
    before = mount.get_pier_side()
    while ha(ra) < 0.3:
        time.sleep(1)
    assert mount.get_pier_side() == before  # le suivi seul ne retourne pas la monture

    assert mount.slew_to_target(ra, DEC)
    prop = mount.client.get_property(mount.telescope, "EQUATORIAL_EOD_COORD")
    assert prop.state != "Busy"
    assert {before, mount.get_pier_side()} == {"east", "west"}
    axes = dict(mount.client.get_property(mount.telescope, "MOUNT_AXES").values)
    time.sleep(3)
    later = mount.client.get_property(mount.telescope, "MOUNT_AXES").values
    assert abs(later["SECONDARY"] - axes["SECONDARY"]) < 0.1  # plus aucun mouvement
    assert abs((later["PRIMARY"] - axes["PRIMARY"] + 180) % 360 - 180) < 0.1
