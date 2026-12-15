import json
import sys
from pathlib import Path

import numpy as np
import pytest

from imageprocessing.fitsprocessor import FitsImageManager
from models.state import telescope_state
from services import focuser_automate as fa_module
from services.configurator import CONFIG
from services.focuser import AutoFocusLib

BEST = 1000  # position de mise au point parfaite du faux focuser


def _stars(sigma, size=300, seed=0):
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:size, :size]
    img = rng.normal(1500, 100, (size, size))
    for y, x in np.random.default_rng(42).uniform(25, size - 25, (30, 2)):
        img += 40000 * np.exp(-((yy - y) ** 2 + (xx - x) ** 2) / (2 * sigma**2))
    return np.clip(img, 0, 65535)


def _dark_sky(sigma, size=400, seed=0):
    """Comme le simulateur INDI : fond ~5 ADU, étoiles de 30 à 65 000 ADU, saturées à 65 000."""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:size, :size]
    img = rng.normal(5, 3, (size, size))
    stars = np.random.default_rng(7)
    peaks = np.concatenate([np.geomspace(20, 400, 37), np.full(3, 200000.0)])  # surtout faibles, 3 saturées
    for (y, x), peak in zip(stars.uniform(20, size - 20, (40, 2)), peaks):
        img += peak * np.exp(-((yy - y) ** 2 + (xx - x) ** 2) / (2 * sigma**2))
    return np.clip(img, 0, 65000)


class FakeScope:
    """Focuser + caméra : le flou des étoiles croît avec l'écart à BEST."""

    def __init__(self, start=BEST + 100, fail_first_capture=False, blank=False, dark=False, defocus_steps=60):
        self.dark = dark
        self.defocus_steps = defocus_steps  # pas pour 1 px de flou en plus
        self.position = start
        self.moves = []
        self.fail_first_capture = fail_first_capture
        self.blank = blank
        self.captures = 0

    def filter_wheel_connect(self):
        return False

    def focuser_get_current_position(self):
        return self.position

    def move_focuser(self, position):
        self.position = int(position)  # comme INDI : int(None) lève TypeError
        self.moves.append(self.position)

    def capture_to_fit(self, exposure, ra, dec, filter_name, target_name, path, gain):
        self.captures += 1
        if self.fail_first_capture and self.captures == 1:
            raise FileNotFoundError("dossier absent")
        sigma = 1.2 + abs(self.position - BEST) / self.defocus_steps
        if self.blank:
            data = np.zeros((300, 300)) + 1500
        elif self.dark:
            data = _dark_sky(sigma, seed=self.captures)
        else:
            data = _stars(sigma, seed=self.captures)
        path.mkdir(parents=True, exist_ok=True)
        name = path / f"focus-{self.position}-{self.captures}.fits"
        FitsImageManager.save_fits_from_array(data, name, {"EXPTIME": exposure})
        return name


@pytest.fixture
def run_focus(tmp_path, monkeypatch):
    monkeypatch.setitem(CONFIG["global"], "fits_storage_dir", str(tmp_path / "fits"))
    monkeypatch.setitem(CONFIG["global"], "focuser_image_by_position", 1)
    monkeypatch.setitem(CONFIG["camera"], "focuser_range", 250)
    monkeypatch.setitem(CONFIG["camera"], "focuser_step", 50)
    monkeypatch.setattr("models.basic_automate.ws_manager.broadcast_sync", lambda *a, **k: None)
    monkeypatch.setattr(telescope_state, "bin_x", 1)
    monkeypatch.setattr(telescope_state, "bin_y", 1)

    def run(scope):
        automate = fa_module.FocuserAutomate(scope)
        automate._execute_plan(None)
        return automate

    return run


def test_fwhm_is_measured_on_star_field():
    result = AutoFocusLib().analyze_image((_stars(1.5) / 255).astype(np.uint8), 0)
    assert result["valid"], result
    assert 2.5 < result["fwhm"] < 5  # FWHM d'une gaussienne sigma 1,5 : 3,5 px


def test_matplotlib_is_a_real_module_not_colour_mock():
    # Sans matplotlib installé, la bibliothèque colour (débayérisation) le remplace par
    # un MagicMock ; photutils lit alors matplotlib.__version__ et toute détection
    # d'étoiles échoue (« Erreur lors du calcul FWHM: __version__ »).
    import imageprocessing.fitsprocessor  # noqa: F401  importe colour
    import matplotlib

    assert isinstance(matplotlib.__version__, str)


def test_autofocus_finds_best_position(run_focus):
    scope = FakeScope()
    run_focus(scope)
    assert abs(scope.moves[-1] - BEST) <= 50, scope.moves
    result = telescope_state.last_focus[1]
    assert abs(result["best_position"] - BEST) <= 50
    json.dumps(telescope_state.last_focus)  # renvoyé tel quel par /focuser/lastfocus


def test_result_contains_fitted_curve_for_chart(run_focus):
    run_focus(FakeScope())
    result = telescope_state.last_focus[1]
    fit = result["fit"]
    assert fit["method"] in ("parabolic", "hyperbolic")
    assert len(fit["x"]) == len(fit["y"]) >= 20
    assert min(fit["x"]) <= result["best_position"] <= max(fit["x"])


def test_failed_capture_is_skipped_not_crashing(run_focus):
    scope = FakeScope(fail_first_capture=True)
    run_focus(scope)  # levait UnboundLocalError (image non définie)
    assert abs(scope.moves[-1] - BEST) <= 50


def test_no_star_returns_to_start_position_and_reports_error(run_focus):
    scope = FakeScope(start=1234, blank=True)
    run_focus(scope)  # levait TypeError : move_focuser(None)
    assert scope.moves[-1] == 1234
    result = telescope_state.last_focus[1]
    assert result["best_position"] is None and result["error"]
    json.dumps(telescope_state.last_focus)


def test_stop_interrupts_autofocus(run_focus, monkeypatch):
    scope = FakeScope(start=1234)
    automate = fa_module.FocuserAutomate(scope)
    original = scope.capture_to_fit

    def capture_then_stop(*a, **k):
        automate._stop_requested = True
        return original(*a, **k)

    scope.capture_to_fit = capture_then_stop
    automate._execute_plan(None)
    assert scope.captures == 1
    assert scope.moves[-1] == 1234  # focuser remis où il était


def test_stars_found_on_dark_sky_like_the_simulator():
    # Mesuré sur les poses du simulateur : 0 étoile détectée (conversion 8 bits qui
    # efface tout ce qui est sous 255 ADU, seuil calé sur l'écart-type de l'image
    # entière, gonflé par les étoiles saturées) au lieu de 50.
    result = AutoFocusLib().analyze_image(_dark_sky(1.5), 0)
    assert result["valid"], result
    assert result["num_stars"] >= 20
    assert 2.5 < result["fwhm"] < 5


def test_count_stars_on_dark_sky():
    assert AutoFocusLib().count_stars(_dark_sky(1.5)) >= 20


def test_autofocus_on_dark_sky_finds_best_position(run_focus):
    scope = FakeScope(dark=True)
    run_focus(scope)
    assert abs(scope.moves[-1] - BEST) <= 50, (scope.moves, telescope_state.last_focus)


def _flat_measures(af, slope):
    # Poses réelles du simulateur loin du point focal : FWHM 1,96 -> 2,08 px sur 450 pas.
    for i, position in enumerate(range(49700, 50200, 50)):
        af.measurements.append({"focus_position": position, "fwhm": 2.0 + slope * i, "num_stars": 50, "valid": True})


def test_flat_curve_is_reported_instead_of_a_meaningless_position():
    af = AutoFocusLib()
    _flat_measures(af, 0.012)
    best, method, details = af.calculate_best_focus()
    assert best is None
    result = telescope_state.last_focus[1]
    assert result["reason"] == "flat_curve" and result["best_position"] is None
    assert result["direction"] == "lower"  # la FWHM baisse vers les petites positions
    json.dumps(telescope_state.last_focus)


def test_flat_curve_direction_higher():
    af = AutoFocusLib()
    _flat_measures(af, -0.012)
    af.calculate_best_focus()
    assert telescope_state.last_focus[1]["direction"] == "higher"


def test_not_enough_valid_measures_reason():
    af = AutoFocusLib()
    af.calculate_best_focus()
    assert telescope_state.last_focus[1]["reason"] == "not_enough_valid"


def test_flat_curve_moves_focuser_back(run_focus):
    # Point focal loin et flou qui varie peu, comme le simulateur (36 700 contre 49 950)
    scope = FakeScope(start=BEST + 3000, defocus_steps=60000)
    run_focus(scope)
    assert scope.moves[-1] == BEST + 3000
    assert telescope_state.last_focus[1]["reason"] == "flat_curve"


def test_pure_noise_has_no_stars():
    noise = np.random.default_rng(3).normal(5, 3, (400, 400))
    assert AutoFocusLib().count_stars(noise) == 0


def test_star_count_matches_real_stars():
    # 30 étoiles dans _stars : les pics de bruit ne doivent pas s'y ajouter.
    assert 25 <= AutoFocusLib().count_stars(_stars(1.5)) <= 30
