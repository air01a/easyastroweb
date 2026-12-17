from datetime import datetime, timedelta, timezone

import pytest
from astropy.time import Time
from astropy.utils import iers

from services.meridian import Action, MeridianGuard, decide, hour_angle, side_changed
from utils.calcul import j2000_to_date

NOW = datetime(2026, 12, 16, 21, 0, tzinfo=timezone.utc)
LONGITUDE = 3.1308


def ra_at(ha_minutes: float, when=NOW, longitude=LONGITUDE, dec=20.0) -> float:
    """Ascension droite J2000 dont l'angle horaire vaut ha_minutes."""
    ra = 0.0
    for _ in range(3):  # la précession dépend un peu de l'ascension droite
        ra = (ra + (hour_angle(ra, dec, longitude, when) - ha_minutes) / 60) % 24
    return ra


# ------------------------------------------------------------- angle horaire

@pytest.mark.parametrize("longitude", [3.1308, -122.4, 0.0, 179.9])
@pytest.mark.parametrize("ra", [0.01, 5.5, 13.2, 23.99])
def test_hour_angle_matches_astropy_sidereal_time(ra, longitude):
    with iers.conf.set_temp("auto_download", False), iers.conf.set_temp("auto_max_age", None):
        lst = Time(NOW).sidereal_time("mean", longitude=longitude).hour
    expected = ((lst - j2000_to_date(ra, 20.0, NOW)[0] + 12) % 24 - 12) * 60
    assert hour_angle(ra, 20.0, longitude, NOW) == pytest.approx(expected, abs=0.1)


def test_hour_angle_grows_with_time():
    ra = ra_at(-10)
    assert hour_angle(ra, 20.0, LONGITUDE, NOW + timedelta(minutes=20)) == pytest.approx(10, abs=0.2)


# ------------------------------------------------------------------ décision

@pytest.mark.parametrize("ha, pointed_before, expected", [
    (-3.1, None, Action.POINT),
    (-3.0, None, Action.WAIT),
    (4.9, None, Action.WAIT),
    (5.0, None, Action.POINT),
    (-3.1, True, Action.CAPTURE),
    (-3.0, True, Action.WAIT),
    (4.9, True, Action.WAIT),
    (5.0, True, Action.FLIP),
    (-1.0, False, Action.CAPTURE),
    (1.0, False, Action.CAPTURE),
    (300.0, False, Action.CAPTURE),
])
def test_decision_table(ha, pointed_before, expected):
    assert decide(ha, pointed_before, need=3.0, delay=5.0) is expected


def test_zero_delay_flips_at_the_meridian():
    assert decide(-0.1, True, need=1.0, delay=0.0) is Action.WAIT
    assert decide(0.0, True, need=1.0, delay=0.0) is Action.FLIP


# --------------------------------------------------------- changement de côté

@pytest.mark.parametrize("before, after, expected", [
    (("west", 10), ("east", 10), True),    # le côté annoncé l'emporte sur l'image
    (("west", 10), ("west", 190), False),
    ((None, 10), ("east", 195), True),     # côté inconnu avant : on regarde l'image
    ((None, 350), (None, 171), True),      # passage 360 -> 0
    ((None, -5), (None, 178), True),
    ((None, 10), (None, 12), False),
    ((None, 10), (None, 120), False),
    ((None, None), (None, 12), None),      # rien à comparer
    ((None, 10), (None, None), None),
])
def test_side_changed(before, after, expected):
    assert side_changed(before[0], after[0], before[1], after[1]) is expected


# -------------------------------------------------------------- garde-méridien

def guard(**telescope):
    config = {"meridian_flip": True, "altaz": False, **telescope}
    return MeridianGuard.from_config(config, {"longitude": LONGITUDE})


def test_inactive_by_default_and_for_altaz():
    assert MeridianGuard.from_config({}, {"longitude": LONGITUDE}) is None
    assert guard(altaz=True) is None
    assert guard(meridian_flip=False) is None


@pytest.mark.parametrize("value, expected", [(None, 5), (0, 0), (12, 12), (-4, 0), (500, 60)])
def test_delay_is_bounded(value, expected):
    g = guard() if value is None else guard(meridian_delay=value)
    assert g.delay == expected


def test_same_target_keeps_its_state_and_another_one_resets_it():
    g = guard()
    g.select(5.5, 20.0)
    g.record_pointing(-60, -58, "west", 10)
    g.select(5.5, 20.0)
    assert g.pointed_before is True
    g.select(6.5, 20.0)
    assert g.pointed_before is None


def test_flip_confirmed_then_captures_go_on():
    g = guard()
    g.select(ra_at(6), 20.0)
    g.record_pointing(-60, -58, "west", 10)
    assert g.action(NOW, need=1) is Action.FLIP
    assert g.check_flip(NOW, "east", 190, solved=True) is True
    assert g.action(NOW, need=1) is Action.CAPTURE


def test_unchanged_side_waits_five_minutes_and_gives_up_after_three_tries():
    g = guard()
    g.select(ra_at(6), 20.0)
    g.record_pointing(-60, -58, "west", 10)
    when = NOW
    for tries in (1, 2, 3):
        assert g.action(when, need=1) is Action.FLIP
        assert g.check_flip(when, "west", 10, solved=True) is False
        assert g.abandoned is (tries == 3)
        assert g.action(when + timedelta(minutes=4), need=1) is Action.WAIT
        when += timedelta(minutes=5.1)


def test_abandoned_target_stays_abandoned_after_another_one():
    g = guard()
    g.select(5.5, 20.0)
    g.record_pointing(-60, -58, "west", 10)
    for _ in range(3):
        g.check_flip(NOW, "west", 10, solved=True)
    g.select(6.5, 20.0)
    assert g.abandoned is False
    g.select(5.5, 20.0)
    assert g.abandoned is True


def test_unsolved_image_is_not_a_failed_flip_when_the_side_is_unknown():
    g = guard()
    g.select(ra_at(6), 20.0)
    g.record_pointing(-60, -58, None, 10)
    for _ in range(5):
        assert g.check_flip(NOW, None, None, solved=False) is None
    assert g.abandoned is False
    assert g.action(NOW, need=1) is Action.FLIP  # à refaire


def test_unchanged_known_side_fails_even_without_a_solved_image():
    g = guard()
    g.select(ra_at(6), 20.0)
    g.record_pointing(-60, -58, "west", 10)
    assert g.check_flip(NOW, "west", None, solved=False) is False


def test_pointing_that_ends_past_the_meridian_is_not_a_reference():
    # La monture a pu se retourner pendant le recentrage : ni côté ni orientation fiables.
    g = guard()
    g.select(ra_at(6), 20.0)
    g.record_pointing(-2, 0.5, "east", 190)
    assert g.action(NOW, need=1) is Action.FLIP
    assert g.check_flip(NOW, "east", 190, solved=True) is True


def test_resume_time_is_meridian_plus_delay():
    g = guard()
    g.select(ra_at(-10), 20.0)
    assert (g.resume_at(NOW) - NOW).total_seconds() / 60 == pytest.approx(15, abs=0.1)


def test_failed_repointing_keeps_the_reference_orientation():
    g = guard()
    g.select(5.5, 20.0)
    g.record_pointing(-60, -58, None, 10)
    g.record_pointing(-40, -38, None, None)  # image non résolue
    assert g.orientation == 10


def test_fields_are_in_the_telescope_form_and_off_by_default():
    import json
    from services.configurator import TELESCOPE_SCHEMA_PATH
    fields = {f["fieldName"]: f for f in json.loads(TELESCOPE_SCHEMA_PATH.read_text(encoding="utf-8"))}
    assert (fields["meridian_flip"]["varType"], fields["meridian_flip"]["defaultValue"]) == ("BOOL", False)
    assert (fields["meridian_delay"]["varType"], fields["meridian_delay"]["defaultValue"]) == ("INT", 5)


def test_skipped_observation_keeps_the_history_aligned():
    from models.observation import Observation
    from services.history_manager import HistoryManager
    plan = [Observation(start=22, expo=1, number=1, ra=1, dec=1, filter="", object=n, focus=False, gain=1) for n in "AB"]
    h = HistoryManager()
    h.history = h._convert_to_execution(plan)
    h.skip_obs()
    h.update_obs_image(3)
    assert [o.images for o in h.history] == [0, 3]
