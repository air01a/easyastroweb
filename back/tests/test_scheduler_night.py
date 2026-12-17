"""Plan laissé sans surveillance : nuages, dérive, caméra muette, fin de nuit."""
from datetime import timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from models.basic_automate import BasicAutomate
from services import scheduler as scheduler_module
from services.configurator import CONFIG
from test_scheduler_meridian import START, night, obs, ra_at  # noqa: F401

EAST = -120  # minutes d'angle horaire : loin du méridien


@pytest.fixture(autouse=True)
def bounded(night):  # noqa: F811
    """Une boucle sans fin doit faire échouer le test, pas le bloquer."""
    night.telescope["meridian_flip"] = False

    def limit():
        if night.clock.now > START + timedelta(hours=14):
            pytest.fail("le plan ne s'arrête pas")

    night.clock.on_sleep = limit


def clouds(night, start, hours, ra=None):  # noqa: F811
    """Rien n'est résolu entre START+start et START+start+hours, ou seulement pas la cible `ra`."""
    solver = night.scheduler.solver
    clear = solver.resolve

    def resolve(image, target_ra, dec, radius):
        covered = timedelta(hours=start) <= night.clock.now - START < timedelta(hours=start + hours)
        if covered and ra in (None, target_ra):
            return {"error": 2, "ra": target_ra, "dec": dec, "orientation": 0}
        return clear(image, target_ra, dec, radius)

    solver.resolve = resolve


def test_target_that_is_never_found_does_not_block_the_next_one(night):  # noqa: F811
    hidden = ra_at(EAST)  # derrière un toit, par exemple
    clouds(night, 0, 24, ra=hidden)
    night.run(obs(hidden, 10), obs(ra_at(EAST - 60), 3, start=23.0, name="M2"))
    assert night.images == [0, 3]
    assert night.clock.now < START + timedelta(hours=1, minutes=10)


def test_focus_field_search_is_bounded_and_stoppable(night):  # noqa: F811
    night.mount.camera_capture = lambda expo: SimpleNamespace(data=np.zeros((50, 50)))
    night.mount.focuser_get_current_position = lambda: 100
    night.scheduler.autofocus.count_stars = lambda image: 0
    assert night.scheduler.get_focus(5.0, 20.0) is None
    assert 1 < night.mount.events.count("slew") <= 4
    night.mount.events.clear()
    night.scheduler._stop_requested = True
    assert night.scheduler.get_focus(5.0, 20.0) is None
    assert "slew" not in night.mount.events


def codes(night):  # noqa: F811
    return [i["code"] for i in night.scheduler.night.incidents]


def states(night):  # noqa: F811
    return [f.state for f in night.scheduler.night.frames]


def judge(night, verdicts):  # noqa: F811
    """Empileur qui répond tout de suite : True acceptée, False non alignée."""
    create = scheduler_module.create_stacker

    def create_stacker(dark=None):
        stacker = create(dark)

        def process(path):
            stacker.images.append(path)
            ok = next(verdicts, True)
            meta = {"last_image_path": path} if ok else {"error": "no match", "image_path": path}
            night.scheduler._on_image_stack_(np.zeros((2, 2)) if ok else None, meta, night.scheduler.fit_path)

        stacker.process_new_image = process
        return stacker

    scheduler_module.create_stacker = create_stacker  # remis en place par le monkeypatch de night


def test_clouds_on_the_last_target_are_waited_out(night):  # noqa: F811
    clouds(night, 0, 2)
    night.run(obs(ra_at(EAST), 5))
    assert night.images == [5]
    assert night.mount.events.count("slew") < 60  # un essai toutes les 5 minutes, pas en continu
    assert codes(night) == ["target_lost", "target_found"]


def test_plan_stops_at_sunrise_and_the_mount_is_parked(night):  # noqa: F811
    night.telescope["park_at_end"] = True
    clouds(night, 0, 24)
    night.run(obs(ra_at(EAST), 5))
    assert codes(night) == ["target_lost", "sunrise"]
    assert START + timedelta(hours=8) < night.clock.now < START + timedelta(hours=11)
    assert night.mount.events[0] == "unpark"
    assert night.mount.events[-2:] == ["stop", "park"]


def test_mount_is_not_parked_unless_asked(night):  # noqa: F811
    night.run(obs(ra_at(EAST), 2))
    assert "park" not in night.mount.events
    assert night.mount.events[-1] == "stop"


def test_stop_during_a_pause_is_quick_and_parks(night):  # noqa: F811
    night.telescope["park_at_end"] = True
    clouds(night, 0, 24)
    asked = []

    def stop():
        if night.statuses and night.statuses[-1].startswith("paused") and not asked:
            asked.append(night.clock.now)
            night.scheduler._stop_requested = True

    night.clock.on_sleep = stop
    night.run(obs(ra_at(EAST), 5))
    assert night.clock.now - asked[0] <= timedelta(seconds=2)
    assert night.mount.events[-1] == "park"


def test_error_in_the_plan_still_secures_the_mount(night):  # noqa: F811
    night.telescope["park_at_end"] = True
    night.mount.telescope_stop_tracking = lambda: 1 / 0  # même si la première étape échoue

    def broken(*args, **kwargs):
        raise RuntimeError("USB")

    night.scheduler._point_target = broken
    night.run(obs(ra_at(EAST), 5))
    assert night.mount.events[-1] == "park"
    assert codes(night) == ["crash"]
    assert night.scheduler.is_running is False


def test_rejected_frames_do_not_count_and_lead_to_a_recenter(night):  # noqa: F811
    judge(night, iter([True, True, False, False, False]))
    night.run(obs(ra_at(EAST), 6))
    assert night.scheduler.monitor.accepted == 6
    assert night.scheduler.monitor.rejected == 3
    assert night.mount.events.count("slew") == 2
    assert codes(night) == ["recenter"]


def test_cloudy_frames_are_not_stacked(night):  # noqa: F811
    measures = iter([(100, 3.0)] * 4 + [(10, 3.0), (0, None)])
    night.measure = lambda path: next(measures, (100, 3.0))
    night.run(obs(ra_at(EAST), 6))
    assert night.images == [6]
    assert [f.reason for f in night.scheduler.night.frames if f.state == "rejected"] == ["few_stars", "no_stars"]
    assert night.mount.events.count("slew") == 1


def test_last_frame_rejected_late_is_replaced(night):  # noqa: F811
    create = scheduler_module.create_stacker

    def create_stacker(dark=None):
        stacker = create(dark)

        def wait(timeout=None):  # la réponse n'arrive que pendant l'attente finale
            if len(stacker.images) == 3:
                night.scheduler.monitor.reject(stacker.images[2], "not_aligned")
            return True

        stacker.wait_for_completion = wait
        return stacker

    scheduler_module.create_stacker = create_stacker
    night.run(obs(ra_at(EAST), 3))
    assert night.images == [4]


def test_bad_first_frame_is_replaced_as_reference(night):  # noqa: F811
    judge(night, iter([True, False, False, False]))
    night.run(obs(ra_at(EAST), 5))
    assert codes(night) == ["recenter", "new_reference"]
    assert night.images == [4, 5]


def test_silent_camera_does_not_count_frames(night):  # noqa: F811
    night.mount.camera_down = True
    night.run(obs(ra_at(EAST), 5))
    assert night.images == [0]
    assert set(states(night)) == {"rejected"}
    assert codes(night) == ["recenter", "still_rejected", "sunrise"]
    assert night.mount.events.count("slew") < 150  # une pause entre deux essais


def test_unmeasured_frames_are_kept(night):  # noqa: F811
    night.measure = lambda path: None
    night.run(obs(ra_at(EAST), 4))
    assert night.images == [4]


def test_focus_without_stars_is_retried_after_the_clouds(night, monkeypatch):  # noqa: F811
    monkeypatch.setattr(scheduler_module.telescope_state, "is_focused", False)
    night.telescope["has_focuser"] = True
    clouds(night, 0, 1)
    calls = []

    def get_focus(ra, dec):
        calls.append(night.clock.now)
        night.scheduler.focus_field_found = night.clock.now - START >= timedelta(hours=1)

    night.scheduler.get_focus = get_focus
    night.run(obs(ra_at(EAST), 3))
    assert night.images == [3]
    assert len(calls) > 1 and scheduler_module.telescope_state.is_focused
