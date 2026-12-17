import pytest

from models.basic_automate import BasicAutomate
from services.configurator import CONFIG
from services.platesolver import PlateSolveAstap
from utils.calcul import get_slew_error


# ------------------------------------------------------------ écart de pointage

def test_slew_error_is_in_degrees_on_the_sky():
    # 0,1° en ascension droite à l'équateur = 0,1/15 h.
    assert get_slew_error(10.0, 0.0, 10.0 + 0.1 / 15, 0.0) == pytest.approx(0.1, abs=1e-6)
    assert get_slew_error(10.0, 20.0, 10.0, 20.1) == pytest.approx(0.1, abs=1e-6)


def test_slew_error_shrinks_with_declination():
    # Même écart en heures, deux fois moins d'angle sur le ciel à 60° de déclinaison.
    assert get_slew_error(10.0, 60.0, 10.0 + 0.1 / 15, 60.0) == pytest.approx(0.05, abs=1e-4)


def test_slew_error_wraps_around_24h():
    assert get_slew_error(23.99, 0.0, 0.01, 0.0) == pytest.approx(0.3, abs=1e-6)


# ------------------------------------------------------------- lecture d'ASTAP

def _solver():
    return PlateSolveAstap(1.0, "catalog")


def test_missing_ini_returns_no_solution_instead_of_crashing(tmp_path):
    assert _solver()._get_solution(str(tmp_path / "image.fits")) == (None, None, None)


def test_missing_rotation_defaults_to_zero(tmp_path):
    (tmp_path / "image.ini").write_text("CRVAL1=150.0\nCRVAL2=20.5\n")
    ra, dec, orientation = _solver()._get_solution(str(tmp_path / "image.fits"))
    assert ra == pytest.approx(10.0) and dec == 20.5 and orientation == 0


# --------------------------------------------------- boucle pointage / plate-solving

class FakeInterface:
    def __init__(self):
        self.syncs = []
        self.slews = []
        self.tracking = True

    def filter_wheel_connect(self):
        return False

    def set_bin_x(self, value):
        pass

    def set_bin_y(self, value):
        pass

    def slew_to_target(self, ra, dec):
        assert self.tracking, "une monture ASCOM refuse de pointer si le suivi est coupé"
        self.slews.append((ra, dec))

    def sync_to_coordinates(self, ra, dec):
        self.syncs.append((ra, dec))

    def capture_to_fit(self, *args, **kwargs):
        return None

    def telescope_set_tracking(self, rate):
        self.tracking = True
        return True


class FakeSolver:
    def __init__(self, solutions):
        self.solutions = list(solutions)

    def resolve(self, image, ra, dec, radius):
        ra_s, dec_s = self.solutions.pop(0)
        return {"error": 0, "ra": ra_s, "dec": dec_s, "orientation": 0}


class Automate(BasicAutomate):
    def _execute_plan(self, plan):
        pass


@pytest.fixture
def automate(monkeypatch, tmp_path):
    monkeypatch.setitem(CONFIG["global"], "astap_slew_max_retry", 5)
    monkeypatch.setitem(CONFIG["global"], "astap_acceptable_error", 0.1)
    monkeypatch.setitem(CONFIG["global"], "mode_debug", True)
    a = Automate(FakeInterface(), "test")
    a.set_status = lambda *args, **kwargs: None
    a.fit_path = tmp_path  # posé par les sous-classes (scheduler, autofocus, darks)
    return a


def test_sync_uses_solved_position_not_target(automate):
    # Premier pointage décalé de 1° en déclinaison, le second tombe juste.
    automate.solver = FakeSolver([(5.5, 21.0), (5.5, 20.0)])
    assert automate.slew_to_target(5.5, 20.0) is True
    assert automate.telescope_interface.syncs[0] == (5.5, 21.0)
    assert len(automate.telescope_interface.slews) == 2


def test_target_reached_on_first_slew_stops_the_loop(automate):
    automate.solver = FakeSolver([(5.5, 20.01)])
    assert automate.slew_to_target(5.5, 20.0) is True
    assert automate.telescope_interface.syncs == [(5.5, 20.01)]
    assert len(automate.telescope_interface.slews) == 1


def test_tracking_is_enabled_before_slewing(automate):
    automate.telescope_interface.tracking = False  # coupé par un plan ou par l'assistant précédent
    automate.solver = FakeSolver([(5.5, 20.0)])
    automate.slew_to_target(5.5, 20.0)
    assert len(automate.telescope_interface.slews) == 1
