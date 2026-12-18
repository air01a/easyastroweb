import time

import numpy as np
import pytest
from astropy.io import fits

from models.state import telescope_state
from services.configurator import CONFIG
from services.interfaces.indi import IndiTelescope
from utils.calcul import j2000_to_date

pytestmark = pytest.mark.indi


@pytest.fixture
def scope(indi_server):
    devices = {k: indi_server[k] for k in ("telescope", "camera", "focuser", "filterwheel")}
    t = IndiTelescope(indi_server["host"], indi_server["port"], devices)
    t.connect()
    yield t
    t.close()


# ------------------------------------------------------------------ connexion

def test_connect_sets_state_and_names(scope, indi_server):
    assert telescope_state.is_telescope_connected
    assert telescope_state.is_camera_connected
    assert telescope_state.is_focuser_connected
    assert telescope_state.is_fw_connected
    assert scope.mount_name == indi_server["telescope"]
    assert scope.camera_name == indi_server["camera"]


def test_unreachable_server_marks_everything_disconnected():
    t = IndiTelescope("127.0.0.1", 1, {"telescope": "x", "camera": "y", "focuser": "z", "filterwheel": "w"})
    t.connect()
    assert not telescope_state.is_telescope_connected
    assert not telescope_state.is_camera_connected
    assert t.camera_capture(0.1) is None
    assert t.slew_to_target(1.0, 2.0) is False


def test_empty_device_name_is_skipped(indi_server):
    t = IndiTelescope(indi_server["host"], indi_server["port"], {"telescope": indi_server["telescope"], "camera": ""})
    t.connect()
    assert telescope_state.is_telescope_connected
    assert not telescope_state.is_camera_connected
    t.close()


# -------------------------------------------------------------------- monture

def test_slew_reaches_target(scope, indi_server):
    scope.telescope_unpark()
    assert scope.slew_to_target(5.5, 20.0) is True
    ra = scope.client.get_value(indi_server["telescope"], "EQUATORIAL_EOD_COORD", "RA")
    dec = scope.client.get_value(indi_server["telescope"], "EQUATORIAL_EOD_COORD", "DEC")
    target_ra, target_dec = j2000_to_date(5.5, 20.0)  # la monture affiche les coordonnées de la date
    assert abs(ra - target_ra) < 0.01 and abs(dec - target_dec) < 0.1


def test_sync_is_accepted_by_driver(scope):
    # Le simulateur enregistre la synchro comme point d'alignement sans changer la
    # position affichée : on vérifie l'acceptation, pas les coordonnées.
    scope.telescope_unpark()
    scope.client.messages.clear()
    assert scope.sync_to_coordinates(7.25, -10.0) is True
    assert any("Sync is successful" in m for m in scope.client.messages)


def test_tracking_rate_and_state(scope, indi_server):
    assert scope.telescope_set_tracking(2) is True  # 2 = solaire (DriveRates ASCOM)
    assert scope.telescope_set_tracking(2) is True  # déjà actif : pas d'attente d'une réponse qui ne vient pas
    dev = indi_server["telescope"]
    assert scope.client.get_value(dev, "TELESCOPE_TRACK_MODE", "TRACK_SOLAR") is True
    assert scope.client.get_value(dev, "TELESCOPE_TRACK_STATE", "TRACK_ON") is True
    assert scope.telescope_set_tracking(0) is True


def test_west_longitude_is_sent_as_0_360(scope, indi_server):
    CONFIG["telescope"]["has_gps"] = False
    assert scope.sync_location(45.0, -1.5, 100.0) is True
    time.sleep(0.5)
    dev = indi_server["telescope"]
    assert abs(scope.client.get_value(dev, "GEOGRAPHIC_COORD", "LONG") - 358.5) < 1e-6
    assert scope.get_telescope_location() == "45.0°, -1.5°, 100.0m"


def test_utc_date_round_trip(scope):
    scope.set_utc_date("2026-12-14T21:30:00.000Z")
    time.sleep(0.5)
    assert scope.get_utc_date().startswith("2026-12-14T21:30:00")


# ---------------------------------------------------------------------- caméra

def test_capture_returns_2d_image(scope):
    image = scope.camera_capture(0.2)
    assert image is not None
    assert image.data.ndim == 2
    assert image.data.shape == (image.height, image.width)
    assert telescope_state.last_picture is image.data


def test_capture_sends_configured_optics_to_camera(scope, indi_server, monkeypatch):
    # Sans focale, le CCD Simulator ne sait pas quel champ d'étoiles dessiner
    # (« Telescope focal length is missing ») et le plate-solving échoue.
    monkeypatch.setitem(CONFIG, "telescope", {"focale": 420, "apperture": 72})
    assert scope.camera_capture(0.2) is not None
    assert scope.client.get_value(indi_server["camera"], "SCOPE_INFO", "FOCAL_LENGTH") == 420
    assert scope.client.get_value(indi_server["camera"], "SCOPE_INFO", "APERTURE") == 72


def test_dark_capture_selects_dark_frame(scope, indi_server):
    assert scope.camera_capture(0.2, light=False) is not None
    assert scope.client.get_value(indi_server["camera"], "CCD_FRAME_TYPE", "FRAME_DARK") is True
    assert scope.camera_capture(0.2) is not None
    assert scope.client.get_value(indi_server["camera"], "CCD_FRAME_TYPE", "FRAME_LIGHT") is True


def test_binning_halves_image(scope):
    scope.set_bin_x(2)
    scope.set_bin_y(2)
    try:
        image = scope.camera_capture(0.2)
        assert image.width == 640 and image.height == 512  # capteur simulé 1280×1024
    finally:
        scope.set_bin_x(1)
        scope.set_bin_y(1)


def test_gain_temperature_cooler(scope, indi_server):
    dev = indi_server["camera"]
    scope.set_gain(120)
    assert scope.client.get_value(dev, "CCD_GAIN", "GAIN") == 120
    assert scope.set_ccd_temperature(-10) is True
    assert scope.set_cooler(True) is True
    assert isinstance(scope.get_ccd_temperature(), int)


def test_bayer_pattern_mono_then_color(scope, indi_server):
    assert scope.get_bayer_pattern() == ("MONOCHROME", None, None)
    dev = indi_server["camera"]
    scope.client.set_switch(dev, "SIM_TESTS", ["BAYER"])
    try:
        # Le simulateur ne déclare CCD_CFA qu'à la connexion.
        scope.client.disconnect_device(dev)
        time.sleep(1)
        assert scope.camera_connect()
        assert scope.client.wait_property(dev, "CCD_CFA", timeout=5) is not None
        sensor, bayer, color = scope.get_bayer_pattern()
        assert bayer in {"RGGB", "GRBG", "GBRG", "BGGR"} and color == "BAYER"
    finally:
        scope.client.set_switch(dev, "SIM_TESTS", [], ["BAYER"])


def test_fast_readout_unsupported_returns_false(scope):
    assert scope.set_fast_read_out(True) is False


def test_capture_to_fit_writes_readable_fits(scope, tmp_path):
    path = scope.capture_to_fit(0.2, 5.5, 20.0, "L", "M 16", tmp_path, gain=100)
    assert path is not None and path.exists()
    with fits.open(path) as hdul:
        assert hdul[0].data.ndim == 2
        assert hdul[0].header["EXPTIME"] == 0.2


# ---------------------------------------------------------------- focuser / roue

def test_focuser_move_and_position(scope):
    scope.move_focuser(42000)
    assert scope.focuser_get_current_position() == 42000
    assert scope.get_max_focuser_step() == 100000


def test_change_filter_uses_config_index_plus_one(scope, indi_server):
    CONFIG["filterwheel"]["filters"] = ["L", "R", "G", "B"]
    assert scope.change_filter("G") is True
    assert scope.client.get_value(indi_server["filterwheel"], "FILTER_SLOT", "FILTER_SLOT_VALUE") == 3
    assert scope.change_filter("Unknown") is False


def test_status_strings_are_empty_when_not_connected():
    # /status/connected_hardware exige des chaînes : None y provoquait une erreur 500.
    t = IndiTelescope("127.0.0.1", 1, {"telescope": "x"})
    assert t.get_telescope_location() == ""
    assert t.get_utc_date() == ""


def test_temperature_unavailable_raises_like_alpaca():
    # Le scheduler boucle tant que la consigne n'est pas atteinte : une valeur
    # inventée (0) le bloquait indéfiniment ; Alpaca lève une exception.
    from services.drivers.indi_client import IndiError

    t = IndiTelescope("127.0.0.1", 1, {"camera": "y"})
    with pytest.raises(IndiError):
        t.get_ccd_temperature()


def test_capture_recovers_after_connection_loss(scope):
    scope.client._sock.close()  # coupure réseau brutale
    time.sleep(0.5)
    assert not scope.client.is_connected()
    image = scope.camera_capture(0.2)
    assert image is not None and image.data.ndim == 2


def test_device_reconnected_when_driver_was_disconnected(scope, indi_server):
    dev = indi_server["focuser"]
    scope.client.disconnect_device(dev)
    assert scope.client.wait_update(dev, "CONNECTION", -1, timeout=5, until=lambda p: not p.values.get("CONNECT")) != "Timeout"
    scope.move_focuser(43000)
    assert scope.focuser_get_current_position() == 43000


# ------------------------------------------------------------ problèmes mineurs

def test_refused_exposure_does_not_wait_the_full_timeout(scope):
    start = time.monotonic()
    assert scope.camera_capture(-5) is None  # durée hors bornes : le pilote répond Alert
    assert time.monotonic() - start < 10


def test_late_image_from_previous_exposure_is_not_returned(scope, indi_server, monkeypatch):
    from services.drivers.indi_client import IndiBlob

    # Une image d'une pose précédente arrive juste après la nouvelle commande.
    real_send = scope.client.send

    def send(xml):
        real_send(xml)
        if "CCD_EXPOSURE" in xml:
            with scope.client._cond:
                scope.client._blobs[indi_server["camera"]] = IndiBlob(
                    indi_server["camera"], "CCD1", ".fits", b"late", time.monotonic()
                )
                scope.client._cond.notify_all()

    monkeypatch.setattr(scope.client, "send", send)
    image = scope.camera_capture(1.0)
    assert image is not None and image.data.ndim == 2


def test_symmetric_binning_never_goes_through_an_asymmetric_step(scope, monkeypatch):
    scope.set_bin_x(1)
    scope.set_bin_y(1)
    sent = []
    real_send = scope.client.send
    monkeypatch.setattr(scope.client, "send", lambda xml: (sent.append(xml), real_send(xml)))
    scope.set_bin_x(2)
    scope.set_bin_y(2)
    binnings = [x for x in sent if "CCD_BINNING" in x]
    assert binnings and all('"HOR_BIN">2' in x and '"VER_BIN">2' in x for x in binnings)
    assert scope.client.get_value(scope.camera, "CCD_BINNING", "VER_BIN") == 2
    scope.set_bin_x(1)
    scope.set_bin_y(1)


def test_asymmetric_binning_still_possible(scope):
    scope.set_bin_x(2)
    scope.set_bin_y(1)
    assert scope.client.get_value(scope.camera, "CCD_BINNING", "HOR_BIN") == 2
    assert scope.client.get_value(scope.camera, "CCD_BINNING", "VER_BIN") == 1
    scope.set_bin_x(1)


@pytest.mark.parametrize("call", [
    lambda s: s.set_cooler(not s.client.get_value(s.camera, "CCD_COOLER", "COOLER_ON")),  # vrai changement
    lambda s: s.set_ccd_temperature(-10),
    lambda s: s.set_camera_gain(10),
    lambda s: s.change_filter(1),
    lambda s: s.focuser_halt(),
    lambda s: s.move_focuser(1000),
    lambda s: s.camera_connect(),
])
def test_network_error_is_reported_not_raised(scope, monkeypatch, call):
    from services.drivers.indi_client import IndiError

    def broken(xml):
        raise IndiError("connexion coupée")

    monkeypatch.setattr(scope.client, "send", broken)
    assert call(scope) in (False, None)


def test_concurrent_captures_both_get_an_image(scope):
    # Page de mise au point (capture en boucle) + autofocus : les deux attentes se
    # disputaient les images ; l'une restait bloquée 124 s puis était perdue.
    import threading

    results = []
    threads = [threading.Thread(target=lambda: results.append(scope.camera_capture(1, True))) for _ in range(2)]
    for th in threads:
        th.start()
        time.sleep(0.3)
    for th in threads:
        th.join(timeout=20)
    assert not any(th.is_alive() for th in threads), "une capture est restée bloquée"
    assert len(results) == 2 and all(r is not None for r in results)


def test_park_waits_for_the_end_then_unpark(own_indi_server):
    devices = {k: own_indi_server[k] for k in ("telescope", "camera", "focuser", "filterwheel")}
    t = IndiTelescope(own_indi_server["host"], own_indi_server["port"], devices)
    t.connect()
    try:
        t.telescope_unpark()
        assert t.telescope_park() is True
        assert t.client.get_value(t.telescope, "TELESCOPE_PARK", "PARK")
        assert t.telescope_park() is True  # déjà garée
        assert t.telescope_unpark() is True
        assert t.client.get_value(t.telescope, "TELESCOPE_PARK", "UNPARK")
    finally:
        t.close()
