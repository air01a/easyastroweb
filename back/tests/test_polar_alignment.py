"""Assistant de mise en station, avec une monture simulée dont l'axe est mal orienté."""
import math
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from fastapi import HTTPException

from models.state import telescope_state
from routes import polar as route
from services import polar_alignment as module
from services import polar_math as pm
from services.configurator import CONFIG
from services.polar_alignment import PolarAlignment

LAT, LON = 50.669399, 3.1308


def make_axis(alt_error, az_error):
    alt, az = math.radians(LAT + alt_error / 60), math.radians(az_error / 60)
    return np.array([math.cos(alt) * math.sin(az), math.cos(alt) * math.cos(az), math.sin(alt)])


class Mount:
    """Répond aux pointages dans ses propres coordonnées, autour d'un axe mal orienté."""

    def __init__(self):
        self.screws = (30.0, -45.0)
        self.ra = self.dec = 0.0
        self.stuck = self.slew_fails = self.camera_fails = False
        self.side = "east"
        self.flips_at = None
        self.slews, self.syncs, self.tracking = [], [], True
        self.photos = 0

    def filter_wheel_connect(self): return False
    def set_bin_x(self, value): pass
    def set_bin_y(self, value): pass
    def telescope_unpark(self): raise RuntimeError("pas de parking")
    def sync_to_coordinates(self, ra, dec): self.syncs.append((ra, dec))
    def get_pier_side(self): return self.side

    def telescope_set_tracking(self, rate):
        self.tracking = True
        return True

    def telescope_stop_tracking(self):
        self.tracking = False
        return True

    def slew_to_mount_coordinates(self, ra, dec):
        if self.slew_fails:
            return False
        self.slews.append((ra, dec))
        if len(self.slews) == self.flips_at:
            self.side = "west"
        if not self.stuck or len(self.slews) == 1:
            self.ra, self.dec = ra, dec

    def direction(self, when):
        axis = make_axis(*self.screws)
        ha = math.radians((pm.local_sidereal_hours(LON, when) - self.ra) * 15)
        meridian = pm.UP - axis * axis[2]
        meridian /= np.linalg.norm(meridian)
        dec = math.radians(self.dec)
        return pm.rotate(axis * math.sin(dec) + meridian * math.cos(dec), axis, -ha)

    def capture_to_fit(self, *args, **kwargs):
        self.photos += 1
        return None if self.camera_fails else "photo.fits"


class Solver:
    """Coordonnées J2000 vues dans la direction du tube, réfraction retirée."""

    def __init__(self, mount):
        self.mount = mount
        self.failures = 0
        self.blind = False  # trouve même loin de la position approchée

    def resolve(self, image, ra, dec, radius=0):
        if self.failures:
            self.failures -= 1
            return {"error": 2, "ra": ra, "dec": dec, "orientation": 0}
        when = datetime.now(timezone.utc)
        tube = self.mount.direction(when)
        sky = tube
        for _ in range(5):
            sky = sky + tube - pm._refract(sky)
            sky = sky / np.linalg.norm(sky)
        lat = math.radians(LAT)
        dec_ = math.asin(sky[1] * math.cos(lat) + sky[2] * math.sin(lat))
        ha = math.atan2(-sky[0], sky[2] * math.cos(lat) - sky[1] * math.sin(lat))
        r, d = pm.to_j2000(pm.local_sidereal_hours(LON, when) - math.degrees(ha) / 15, math.degrees(dec_), when)
        near = pm.separation(pm.direction(r, d, when, LAT, LON), pm.direction(ra, dec, when, LAT, LON)) < 10
        return {"error": 0 if near or self.blind else 2, "ra": r, "dec": d, "orientation": 0}


@pytest.fixture
def assistant(monkeypatch, tmp_path):
    monkeypatch.setitem(CONFIG["global"], "fits_storage_dir", str(tmp_path))
    monkeypatch.setitem(CONFIG, "observatory", {"latitude": LAT, "longitude": LON, "visibility": [True] * 36})
    monkeypatch.setitem(CONFIG, "telescope", {"altaz": False, "focale": 300})
    monkeypatch.setattr(module, "SETTLE_SECONDS", 0)
    mount = Mount()
    a = PolarAlignment(mount, exposure=0)
    a.solver = Solver(mount)
    yield a
    a.request_stop()
    if a.is_alive():
        a.join(5)


def wait(condition, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.01)
    return False


def state(a):
    return a.snapshot()


def test_measures_the_error_without_syncing_and_at_constant_declination(assistant):
    assistant.start()
    assert wait(lambda: state(assistant)["state"] == "adjusting")
    error = state(assistant)["error"]
    assert (error["alt"], error["az"]) == pytest.approx((30, -45), abs=0.1)
    mount = assistant.telescope_interface
    assert len(mount.slews) == 3
    assert len({dec for _, dec in mount.slews}) == 1
    assert mount.syncs == []


def test_follows_the_screws_live_then_confirms_with_a_new_measure(assistant):
    assistant.start()
    assert wait(lambda: state(assistant)["state"] == "adjusting")
    assistant.telescope_interface.screws = (1.5, -2.0)
    assert wait(lambda: abs(state(assistant)["error"]["alt"] - 1.5) < 0.2)
    assert state(assistant)["error"]["az"] == pytest.approx(-2, abs=0.2)
    assistant.measure_again()
    assert wait(lambda: len(assistant.telescope_interface.slews) == 6 and state(assistant)["state"] == "adjusting")
    assert state(assistant)["error"]["alt"] == pytest.approx(1.5, abs=0.1)


def test_unsolved_photos_are_retried_then_reported(assistant):
    assistant.solver.failures = 2
    assistant.start()
    assert wait(lambda: state(assistant)["state"] == "adjusting")
    assistant.solver.failures = 10 ** 9
    assert wait(lambda: state(assistant)["unsolved"] >= 2)
    assert state(assistant)["error"]["alt"] == pytest.approx(30, abs=0.1)  # dernière valeur gardée
    assert state(assistant)["state"] == "adjusting"


@pytest.mark.parametrize("setup, reason", [
    (lambda a: setattr(a.solver, "failures", 99), "solve_failed"),
    (lambda a: setattr(a.telescope_interface, "slew_fails", True), "slew_failed"),
    (lambda a: setattr(a.telescope_interface, "camera_fails", True), "camera_failed"),
    (lambda a: setattr(a.telescope_interface, "stuck", True), "solve_failed"),  # loin de la position attendue
    (lambda a: (setattr(a.telescope_interface, "stuck", True), setattr(a.solver, "blind", True)), "not_rotated"),
    (lambda a: setattr(a.telescope_interface, "flips_at", 3), "flipped"),
    (lambda a: CONFIG["observatory"].update(visibility=[False] * 36), "no_position"),
])
def test_failures_are_explained(assistant, setup, reason):
    setup(assistant)
    assistant.start()
    assert wait(lambda: not assistant.is_alive())
    assert (state(assistant)["state"], state(assistant)["reason"]) == ("error", reason)


def test_unexpected_exception_is_reported(assistant, monkeypatch):
    monkeypatch.setattr(assistant.solver, "resolve", lambda *a: 1 / 0)
    assistant.start()
    assert wait(lambda: not assistant.is_alive())
    assert (state(assistant)["state"], state(assistant)["reason"]) == ("error", "unexpected")


def test_adjustment_ends_after_the_time_limit_and_stops_tracking(assistant, monkeypatch):
    monkeypatch.setattr(module, "ADJUST_LIMIT", timedelta(seconds=0.2))
    assistant.start()
    assert wait(lambda: not assistant.is_alive())
    assert state(assistant)["state"] == "expired"
    assert assistant.telescope_interface.tracking is False


def test_stop(assistant):
    assistant.start()
    assert wait(lambda: state(assistant)["state"] == "adjusting")
    assistant.request_stop()
    assert wait(lambda: not assistant.is_alive(), 2)
    assert state(assistant)["state"] == "stopped"


# ------------------------------------------------------------------- routes

@pytest.fixture
def routes(assistant, monkeypatch):
    monkeypatch.setattr(telescope_state, "scheduler", None)
    monkeypatch.setattr(telescope_state, "dark_processor", None)
    monkeypatch.setattr(telescope_state, "is_telescope_connected", True)
    monkeypatch.setattr(telescope_state, "is_camera_connected", True)
    monkeypatch.setattr(route, "_assistant", None)
    monkeypatch.setattr(route, "PolarAlignment", lambda interface, exposure: assistant)
    return route


def test_route_cycle(routes, assistant):
    assert routes.get_status()["state"] == "idle"
    routes.start(exposure=2)
    assert telescope_state.scheduler is assistant
    assert wait(lambda: routes.get_status()["state"] == "adjusting")
    with pytest.raises(HTTPException) as busy:
        routes.start(exposure=2)
    assert busy.value.status_code == 409
    routes.stop()
    assert routes.get_status()["state"] == "stopped"
    with pytest.raises(HTTPException) as over:
        routes.measure()
    assert over.value.status_code == 409


@pytest.mark.parametrize("attribute", ["is_telescope_connected", "is_camera_connected"])
def test_start_needs_the_hardware(routes, monkeypatch, attribute):
    monkeypatch.setattr(telescope_state, attribute, False)
    with pytest.raises(HTTPException) as e:
        routes.start(exposure=2)
    assert e.value.status_code == 503


def test_start_refuses_altaz(routes):
    CONFIG["telescope"]["altaz"] = True
    with pytest.raises(HTTPException) as e:
        routes.start(exposure=2)
    assert e.value.status_code == 409


def test_start_refuses_during_darks(routes, monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(telescope_state, "dark_processor", SimpleNamespace(is_alive=lambda: True))
    with pytest.raises(HTTPException) as e:
        routes.start(exposure=2)
    assert e.value.status_code == 409
