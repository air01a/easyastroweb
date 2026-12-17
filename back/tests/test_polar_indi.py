"""Assistant complet avec la monture et la caméra INDI simulées, et un défaut d'axe connu."""
import math
import time

import pytest

from services import polar_alignment as module
from services.configurator import CONFIG
from services.interfaces.indi import IndiTelescope
from services.polar_alignment import PolarAlignment

pytestmark = pytest.mark.indi
LAT, LON = 50.669399, 3.1308


def _set_polar_error(interface, az, alt):
    """Oriente la base de la monture ; minutes d'arc sur le ciel, signes constatés avec le simulateur 2.2.6.

    La vis d'azimut tourne autour de la verticale, pas du méridien : elle fait aussi tourner
    la monture autour de son axe horaire. MM_MA ne contient que le déplacement de l'axe ;
    MM_IH ajoute cette rotation.
    """
    spin = az * math.tan(math.radians(LAT))  # az / cos(latitude) × sin(latitude)
    interface.client.set_number(interface.telescope, "MOUNT_MODEL",
                                {"MM_IH": spin, "MM_ID": 0, "MM_CH": 0, "MM_NP": 0, "MM_MA": -az, "MM_ME": -alt})
    time.sleep(1)


def test_known_axis_error_is_measured(own_indi_server, monkeypatch, tmp_path):
    seiza = pytest.importorskip("seiza")
    try:
        seiza.fetch_catalogs(["stars-lite-tycho2.bin"])
    except Exception as e:
        pytest.skip(f"catalogue seiza indisponible : {e}")
    # Le simulateur n'a pas d'atmosphère.
    direction = module.polar_math.direction
    monkeypatch.setattr(module.polar_math, "direction", lambda *a, **k: direction(*a, refraction=False))
    monkeypatch.setitem(CONFIG["global"], "fits_storage_dir", str(tmp_path))
    monkeypatch.setitem(CONFIG["global"], "plate_solver", "seiza")
    monkeypatch.setitem(CONFIG["global"], "seiza_catalog", "")
    monkeypatch.setitem(CONFIG, "observatory", {"latitude": LAT, "longitude": LON, "visibility": [True] * 36})
    monkeypatch.setitem(CONFIG, "telescope", {"altaz": False, "focale": 300, "has_gps": False})
    monkeypatch.setitem(CONFIG, "camera", {"horizontal_pixels": 1280, "vertical_pixels": 1024, "pixel_size": 5.2})
    interface = IndiTelescope(own_indi_server["host"], own_indi_server["port"],
                              {k: own_indi_server[k] for k in ("telescope", "camera")})
    interface.connect()
    interface.telescope_unpark()
    interface.sync_location(LAT, LON, 45.0)
    interface.client.set_number(interface.camera, "SCOPE_INFO", {"FOCAL_LENGTH": 300, "APERTURE": 120})
    _set_polar_error(interface, az=40, alt=25)

    assistant = PolarAlignment(interface, exposure=2)
    assistant.start()
    try:
        deadline = time.monotonic() + 240
        while assistant.snapshot()["state"] == "measuring" and time.monotonic() < deadline:
            time.sleep(0.5)
        state = assistant.snapshot()
        print(state)
        assert state["state"] == "adjusting", state
        assert state["error"]["total"] == pytest.approx((40 ** 2 + 25 ** 2) ** 0.5, abs=0.5)
        assert state["error"]["alt"] == pytest.approx(25, abs=0.7)
        assert state["error"]["az"] > 55  # angle de la base : 40' / cos(latitude)
        photos = state["photos"]
        while assistant.snapshot()["photos"] < photos + 3:
            time.sleep(0.5)
        followed = assistant.snapshot()
        print(followed)
        assert followed["unsolved"] == 0
        assert followed["error"]["total"] == pytest.approx(state["error"]["total"], abs=1)  # vis intactes

        _set_polar_error(interface, az=3, alt=-4)  # l'utilisateur tourne les vis
        photos = assistant.snapshot()["photos"]
        while assistant.snapshot()["photos"] < photos + 3:
            time.sleep(0.5)
        adjusted = assistant.snapshot()
        print(adjusted)
        assert adjusted["error"]["alt"] == pytest.approx(-4, abs=1)
        assert adjusted["error"]["total"] == pytest.approx(5, abs=1)
    finally:
        assistant.request_stop()
        assistant.join(10)
        interface.close()
