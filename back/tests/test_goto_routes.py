import pytest
from fastapi import HTTPException

from models.state import telescope_state
from routes import goto as route
from services.configurator import CONFIG


class _Automate:
    started = []

    def __init__(self, interface, target, solve):
        self.target, self.solve = target, solve
        self.alive = False

    def start(self):
        self.alive = True
        _Automate.started.append(self)

    def is_alive(self):
        return self.alive

    def snapshot(self):
        return {"state": "slewing", "target": self.target, "solve": self.solve}

    def request_stop(self):
        self.alive = False

    def join(self, timeout=None):
        pass


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    _Automate.started = []
    monkeypatch.setattr(route, "GotoAutomate", _Automate)
    monkeypatch.setattr(route, "_automate", None)
    monkeypatch.setattr(route, "altitude", lambda ra, dec: 45.0)
    monkeypatch.setattr(telescope_state, "is_telescope_connected", True)
    monkeypatch.setattr(telescope_state, "is_camera_connected", True)
    monkeypatch.setattr(telescope_state, "scheduler", None)
    monkeypatch.setattr(telescope_state, "dark_processor", None)


def _start(solve=True):
    return route.start(route.GotoRequest(name="M31", ra=0.7123, dec=41.27, solve=solve))


def _refused(status, **kwargs):
    with pytest.raises(HTTPException) as err:
        _start(**kwargs)
    assert err.value.status_code == status
    return err.value.detail


def test_start_runs_the_automate_and_registers_it(monkeypatch):
    snap = _start()
    assert snap["state"] == "slewing"
    assert telescope_state.scheduler is _Automate.started[0]
    assert _Automate.started[0].target == {"name": "M31", "ra": 0.7123, "dec": 41.27}


def test_mount_not_connected(monkeypatch):
    monkeypatch.setattr(telescope_state, "is_telescope_connected", False)
    _refused(503)


def test_camera_needed_only_for_plate_solving(monkeypatch):
    monkeypatch.setattr(telescope_state, "is_camera_connected", False)
    _refused(503, solve=True)
    assert _start(solve=False)["solve"] is False


def test_second_start_while_running_is_refused():
    _start()
    _refused(409)


def test_below_horizon(monkeypatch):
    monkeypatch.setattr(route, "altitude", lambda ra, dec: -3.0)
    assert _refused(422) == "below_horizon"


def test_stop_without_automate():
    with pytest.raises(HTTPException) as err:
        route.stop()
    assert err.value.status_code == 409


def test_stop_running():
    _start()
    route.stop()
    assert not _Automate.started[0].is_alive()


def test_status_idle():
    assert route.get_status()["state"] == "idle"


def test_real_altitude_uses_observatory(monkeypatch):
    # Pôle céleste nord : altitude = latitude, à toute heure.
    monkeypatch.setitem(CONFIG["observatory"], "latitude", 50.0)
    monkeypatch.setitem(CONFIG["observatory"], "longitude", 3.0)
    assert route._real_altitude(0.0, 90.0) == pytest.approx(50.0, abs=0.1)
