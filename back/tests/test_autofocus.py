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

    def __init__(self, start=BEST + 100, fail_first_capture=False, blank=False, dark=False, defocus_steps=60,
                 best=BEST, max_position=None, stars_within=None):
        self.best = best
        self.max_position = max_position  # None : butée inconnue, donc pas de recherche
        self.stars_within = stars_within  # au-delà de cet écart, étoiles trop floues pour être vues
        self.phases = []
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

    def get_max_focuser_step(self):
        return self.max_position

    def move_focuser(self, position):
        self.position = int(position)  # comme INDI : int(None) lève TypeError
        self.moves.append(self.position)

    def capture_to_fit(self, exposure, ra, dec, filter_name, target_name, path, gain):
        self.captures += 1
        self.phases.append(dict(telescope_state.last_focus[1]))
        if self.fail_first_capture and self.captures == 1:
            raise FileNotFoundError("dossier absent")
        sigma = 1.2 + abs(self.position - self.best) / self.defocus_steps
        if self.blank or (self.stars_within and abs(self.position - self.best) > self.stars_within):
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
    monkeypatch.setitem(CONFIG["camera"], "focuser_max_travel", 0)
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


# ---------------------------------------------------------------- recherche adaptative
# Ordres de grandeur du simulateur INDI : départ 65 461, point focal 36 700, butée 100 000.

FAR = dict(best=36700, max_position=100000, defocus_steps=20000)
TOLERANCE = 1500  # 0,075 px de sigma en plus, invisible sur une pose


@pytest.mark.parametrize("start", [65461, 10000, 36900, 37500])
def test_flat_curve_widens_then_refines_to_the_focus(run_focus, start):
    scope = FakeScope(start=start, **FAR)
    run_focus(scope)
    result = telescope_state.last_focus[1]
    assert result["best_position"] is not None, result
    assert abs(scope.moves[-1] - 36700) <= TOLERANCE, scope.moves
    assert scope.moves[-1] == result["best_position"]
    assert scope.captures <= 60, scope.moves
    json.dumps(telescope_state.last_focus)


def test_good_first_curve_needs_no_search(run_focus):
    scope = FakeScope(max_position=100000)
    run_focus(scope)
    assert scope.captures == 10  # 850 -> 1300 par pas de 50
    assert abs(scope.moves[-1] - BEST) <= 50


def test_sloped_first_curve_is_searched_not_fitted_at_its_edge(run_focus):
    # Variation suffisante mais minimum au bord : le point focal est hors du balayage.
    scope = FakeScope(start=BEST + 600, max_position=100000, defocus_steps=300)
    run_focus(scope)
    assert abs(scope.moves[-1] - BEST) <= 60, scope.moves


def test_phases_are_published_without_ending_the_autofocus(run_focus):
    # Le front considère l'autofocus terminé dès que best_position est présent.
    scope = FakeScope(start=65461, **FAR)
    run_focus(scope)
    assert all("best_position" not in p for p in scope.phases)
    phases = [p.get("phase") for p in scope.phases]
    assert list(dict.fromkeys(phases)) == ["sweep", "search", "refine"]


def test_search_stays_within_focuser_limits(run_focus):
    scope = FakeScope(start=2000, best=1500, max_position=5000, defocus_steps=60000)
    run_focus(scope)
    assert min(scope.moves) >= 0 and max(scope.moves) <= 5000
    assert scope.moves[-1] == 2000  # rien de mesurable dans cette course : retour au départ
    assert telescope_state.last_focus[1]["reason"] == "flat_curve"


def test_search_stays_within_max_travel_and_reports_direction(run_focus, monkeypatch):
    monkeypatch.setitem(CONFIG["camera"], "focuser_max_travel", 10000)
    scope = FakeScope(start=65461, **FAR)
    run_focus(scope)
    assert min(scope.moves) >= 55461 and max(scope.moves) <= 75461
    assert scope.moves[-1] == 65461
    result = telescope_state.last_focus[1]
    assert result["best_position"] is None
    assert result["reason"] == "not_bracketed" and result["direction"] == "lower"
    json.dumps(telescope_state.last_focus)


def test_default_max_travel_is_half_the_focuser_range(run_focus):
    scope = FakeScope(start=90000, best=1000, max_position=100000, defocus_steps=20000)
    run_focus(scope)
    assert min(scope.moves) >= 40000
    assert scope.moves[-1] == 90000


def test_stars_lost_beyond_the_focus_still_bracket_it(run_focus):
    scope = FakeScope(start=55000, stars_within=20000, **FAR)
    run_focus(scope)
    assert abs(scope.moves[-1] - 36700) <= TOLERANCE, scope.moves


def test_unknown_focuser_limit_disables_the_search(run_focus):
    scope = FakeScope(start=65461, best=36700, defocus_steps=20000)
    run_focus(scope)
    assert scope.captures == 10
    assert scope.moves[-1] == 65461
    assert telescope_state.last_focus[1]["reason"] == "flat_curve"


def test_stop_during_search_goes_back(run_focus):
    scope = FakeScope(start=65461, **FAR)
    automate = fa_module.FocuserAutomate(scope)
    original = scope.capture_to_fit

    def capture(*a, **k):
        if scope.captures == 12:  # 10 poses de balayage puis la recherche
            automate._stop_requested = True
        return original(*a, **k)

    scope.capture_to_fit = capture
    automate._execute_plan(None)
    assert scope.captures == 13
    assert scope.moves[-1] == 65461


def test_second_autofocus_of_a_plan_starts_from_an_empty_curve(run_focus):
    scope = FakeScope()
    automate = run_focus(scope)
    automate._execute_plan(None)
    assert len(telescope_state.last_focus[0]) == scope.captures / 2


def _measures(start, step, fwhm):
    return [{"focus_position": start + i * step, "fwhm": f, "num_stars": 25, "valid": True} for i, f in enumerate(fwhm)]


def test_noise_is_not_mistaken_for_a_focus_curve():
    # Mesuré sur le simulateur INDI près du point focal : 10 % d'écart dû au seul bruit,
    # accepté comme une courbe avec un R² de -17.
    noise = _measures(37250, 50, [1.4037, 1.4078, 1.4010, 1.3577, 1.3313, 1.3969, 1.4649, 1.4213, 1.4444, 1.3758])
    assert AutoFocusLib().unbracketed_direction(noise) is not None


def test_real_curve_is_recognised_as_bracketed():
    # Balayage d'affinage mesuré sur le simulateur INDI (point focal 36 700).
    curve = _measures(28119, 2140, [2.28, 1.94, 1.64, 1.51, 1.42, 1.53, 1.65, 1.93, 2.28])
    assert AutoFocusLib().unbracketed_direction(curve) is None


def test_best_position_is_never_outside_the_measured_range():
    # L'ajustement hyperbolique renvoyait 38 270 pour un balayage de 35 700 à 37 700.
    noisy = _measures(35700, 250, [1.355, 1.389, 1.447, 1.31, 1.39, 1.312, 1.412, 1.377, 1.327])
    best, _, _ = AutoFocusLib().calculate_best_focus(noisy)
    assert best is None or 35700 <= best <= 37700


def test_refinement_stops_when_noise_hides_the_curve():
    # Session réelle : FWHM ~0,4 px au foyer et poses très dispersées ; l'affinage
    # enchaînait 5 balayages (116 mesures) car le bruit dépassait toujours le seuil de 20 %.
    pairs = {30768: (.95, .98), 32268: (.86, .80), 33768: (.87, .28), 35268: (.42, .50), 36768: (.27, .37),
             38268: (.57, .62), 39768: (.49, .57), 41268: (.71, .66), 42768: (.90, .91)}
    sweep = [{"focus_position": p, "fwhm": f, "num_stars": 50, "valid": True} for p, v in pairs.items() for f in v]
    assert not AutoFocusLib().worth_refining(sweep, 3000)


def test_refinement_continues_on_a_wide_clean_curve():
    sweep = _measures(15461, 4281, [6.21, 4.55, 3.22, 2.24, 1.60, 1.44, 1.63, 2.32, 3.30])
    assert AutoFocusLib().worth_refining(sweep, 8562)


@pytest.mark.parametrize("start", [37750, 36700, 54500])
def test_noisy_focus_is_found_even_when_starting_on_it(run_focus, start):
    # Session réelle : ~0,5 px au foyer, 2,8 px à 17 500 pas, dispersion ~0,12 px par pose.
    # Parti du foyer, le bruit du premier balayage passait pour un encadrement (échec).
    errors = []
    for seed in range(60):
        rng = np.random.default_rng(seed)
        automate = fa_module.FocuserAutomate(FakeScope(start=start, max_position=100000))

        def measure(position, images):
            fwhm = 0.5 * np.sqrt(1 + ((position - 36700) / 3160) ** 2)
            results = [{"focus_position": position, "fwhm": max(float(fwhm + rng.normal(0, 0.12)), 0.1),
                        "num_stars": 10, "valid": True} for _ in range(images)]
            automate.autofocus.measurements.extend(results)
            return results

        automate._measure_focus = measure
        best, _, _ = automate._find_best_focus(start)
        errors.append(np.inf if best is None else abs(best - 36700))
    assert sum(e > 1500 for e in errors) <= 2, sorted(errors)[-10:]
