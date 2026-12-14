import time

import numpy as np
import pytest
from astropy.io import fits

from models.state import telescope_state
from services.configurator import CONFIG
from services.interfaces.indi import IndiTelescope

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
    assert abs(ra - 5.5) < 0.01 and abs(dec - 20.0) < 0.1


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
