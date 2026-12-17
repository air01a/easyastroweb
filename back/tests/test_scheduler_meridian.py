"""Exécution d'un plan autour du méridien, avec une fausse monture et une horloge simulée."""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from models.observation import Observation
from services import scheduler as scheduler_module
from services.configurator import CONFIG
from services.meridian import hour_angle
from services.scheduler import Scheduler

LONGITUDE, DEC = 3.1308, 20.0
START = datetime(2026, 12, 16, 22, 0).astimezone()
SLEW_SECONDS = 40


def ra_at(ha_minutes: float) -> float:
    """Ascension droite dont l'angle horaire vaut ha_minutes au début du plan."""
    ra = 0.0
    for _ in range(3):
        ra = (ra + (hour_angle(ra, DEC, LONGITUDE, START) - ha_minutes) / 60) % 24
    return ra


class Clock:
    def __init__(self):
        self.now = START
        self.on_sleep = None

    def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)
        if self.on_sleep:
            self.on_sleep()


class Mount:
    """Monture allemande : le GoTo choisit le côté, le suivi ne le change jamais."""

    def __init__(self, clock):
        self.clock = clock
        self.target = None
        self.side = None
        self.tracking = True
        self.stuck = False          # ne se retourne pas
        self.reports_side = True
        self.camera_down = False
        self.poses = []             # (ra, AH au début, AH à la fin, côté)
        self.events = []

    def ha(self):
        return hour_angle(*self.target, LONGITUDE, self.clock.now)

    def filter_wheel_connect(self): return False
    def set_bin_x(self, value): pass
    def set_bin_y(self, value): pass
    def sync_to_coordinates(self, ra, dec): pass

    def slew_to_target(self, ra, dec):
        assert self.tracking, "pointage refusé : suivi coupé"
        self.clock.sleep(SLEW_SECONDS)
        moved = self.target != (ra, dec)
        self.target = (ra, dec)
        if moved or not self.stuck:
            self.side = "west" if self.ha() < 0 else "east"
        self.events.append("slew")

    def telescope_set_tracking(self, rate):
        self.tracking = True
        return True

    def telescope_stop_tracking(self):
        self.tracking = False
        self.events.append("stop")
        return True

    def telescope_park(self):
        self.events.append("park")
        return True

    def telescope_unpark(self):
        self.events.append("unpark")

    def get_pier_side(self):
        return self.side if self.reports_side else None

    def capture_to_fit(self, exposure=None, ra=None, *args, **kwargs):
        if args:  # pose de plate solving (arguments positionnels)
            self.clock.sleep(5)
            return None
        assert self.tracking
        start = self.ha()
        self.clock.sleep(exposure + 2)
        if self.camera_down:
            return None
        self.poses.append((ra, start, self.ha(), self.side))
        self.events.append("pose")
        return f"pose-{len(self.poses)}.fits"


class Solver:
    def __init__(self, mount):
        self.mount = mount
        self.cloudy_until = None

    def resolve(self, image, ra, dec, radius):
        if self.cloudy_until and self.mount.clock.now < self.cloudy_until:
            return {"error": 2, "ra": ra, "dec": dec, "orientation": 0}
        return {"error": 0, "ra": ra, "dec": dec, "orientation": 12 if self.mount.side == "west" else 192}


class Night:
    """Un plan prêt à être exécuté et ce qu'il a produit."""

    def __init__(self, monkeypatch, tmp_path):
        self.clock = clock = Clock()
        self.stackers, self.statuses, self.skipped = [], [], []

        class FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock.now.astimezone(tz) if tz else clock.now.replace(tzinfo=None)

        def create_stacker(dark=None):
            stacker = SimpleNamespace(images=[], start_live_stacking=lambda: None, stop_live_stacking=lambda: None,
                                      set_callback=lambda *a: None, wait_for_completion=lambda timeout=None: True)
            stacker.process_new_image = stacker.images.append
            self.stackers.append(stacker)
            return stacker

        history = SimpleNamespace(add_plan=lambda p: None, new_obs=lambda: None, close_obs=lambda: None,
                                  save_history=lambda: None, update_obs_image=lambda *a: None,
                                  skip_obs=lambda: self.skipped.append(clock.now))
        monkeypatch.setattr(scheduler_module, "datetime", FakeDatetime)
        monkeypatch.setattr(scheduler_module, "time", SimpleNamespace(sleep=clock.sleep, strftime=clock.now.strftime))
        monkeypatch.setattr(scheduler_module, "create_stacker", create_stacker)
        monkeypatch.setattr(scheduler_module, "HistoryManager", lambda: history)
        self.measure = lambda path: (100, 3.0)  # étoiles et FWHM de chaque pose
        monkeypatch.setattr(scheduler_module.night_watch, "measure_frame", lambda path: self.measure(path))
        monkeypatch.setattr(scheduler_module, "ws_manager",
                            SimpleNamespace(broadcast_sync=lambda m: None, format_message=lambda *a: None))
        monkeypatch.setattr(scheduler_module.DarkManager, "choose_dark", lambda *a: None)
        for key, value in {"fits_storage_dir": str(tmp_path), "mode_debug": False, "astap_slew_max_retry": 2,
                           "astap_acceptable_error": 0.1}.items():
            monkeypatch.setitem(CONFIG["global"], key, value)
        self.telescope = {"meridian_flip": True, "meridian_delay": 5, "altaz": False, "has_focuser": False}
        monkeypatch.setitem(CONFIG, "telescope", self.telescope)
        monkeypatch.setitem(CONFIG, "observatory", {"longitude": LONGITUDE, "latitude": 50.67})
        monkeypatch.setitem(CONFIG, "camera", {})
        self.mount = Mount(clock)
        self.scheduler = Scheduler(self.mount)
        self.scheduler.solver = Solver(self.mount)
        self.scheduler.set_status = lambda status, *a, **k: self.statuses.append(status)

    def run(self, *observations):
        self.scheduler.plan = list(observations)
        self.scheduler._execute_plan(self.scheduler.plan)

    @property
    def images(self):
        return [len(s.images) for s in self.stackers]


@pytest.fixture
def night(monkeypatch, tmp_path):
    return Night(monkeypatch, tmp_path)


def obs(ra, number, start=22.0, expo=60, name="M1", focus=False):
    return Observation(start=start, expo=expo, number=number, ra=ra, dec=DEC, filter="No filter",
                       object=name, focus=focus, gain=100)


def straddles(pose):
    return pose[1] < 0 < pose[2]


def test_series_crossing_the_meridian_is_flipped_and_keeps_its_stack(night):
    night.run(obs(ra_at(-10), 20))
    poses = night.mount.poses
    assert night.images == [20]
    assert not any(straddles(p) for p in poses)
    assert {p[3] for p in poses if p[1] < 0} == {"west"}
    assert {p[3] for p in poses if p[1] > 0} == {"east"}
    assert min(p[1] for p in poses if p[1] > 0) >= 5  # délai après le méridien
    assert night.mount.events.count("slew") == 2
    assert "meridian flip" in night.statuses
    assert any(s.startswith("waiting for meridian (22:1") for s in night.statuses)


def test_tracking_is_off_while_waiting_and_after_the_plan(night):
    off = []
    night.clock.on_sleep = lambda: off.append(night.mount.ha()) if not night.mount.tracking else None
    night.run(obs(ra_at(-10), 20))
    assert min(off) < 0 and max(off) > 4.9
    assert night.mount.tracking is False


@pytest.mark.parametrize("settings", [{"meridian_flip": False}, {"altaz": True}, {"meridian_flip": None}])
def test_inactive_behaves_as_before(night, settings):
    night.telescope.update(settings)
    night.run(obs(ra_at(-10), 20))
    assert night.images == [20]
    assert night.mount.events == ["slew"] + ["pose"] * 20 + ["stop"]  # suivi coupé à la fin du plan
    assert any(straddles(p) for p in night.mount.poses)


def test_target_starting_just_before_the_meridian_waits_before_the_first_slew(night):
    night.run(obs(ra_at(-2), 3))
    assert night.mount.events == ["stop", "slew", "pose", "pose", "pose", "stop"]
    assert min(p[1] for p in night.mount.poses) >= 5


def test_target_already_past_the_meridian_is_not_flipped(night):
    night.run(obs(ra_at(20), 5))
    assert night.mount.events == ["slew"] + ["pose"] * 5 + ["stop"]


def test_flip_is_checked_with_the_image_when_the_side_is_unknown(night):
    night.mount.reports_side = False
    night.run(obs(ra_at(-10), 20))
    assert night.images == [20]
    assert night.mount.events.count("slew") == 2


@pytest.mark.parametrize("reports_side", [True, False])
def test_mount_that_never_flips_is_abandoned_after_three_tries(night, reports_side):
    night.mount.stuck, night.mount.reports_side = True, reports_side
    stuck, other = ra_at(-10), ra_at(-120)
    night.run(obs(stuck, 20), obs(stuck, 10, start=23.5), obs(other, 2, start=23.6, name="M2"))
    assert all(p[1] < 0 for p in night.mount.poses if p[0] == stuck)  # aucune pose du mauvais côté
    assert night.statuses.count("meridian flip") == 3
    assert "meridian flip failed" in night.statuses
    assert len(night.skipped) == 1   # deuxième série de la même cible
    assert night.images[-1] == 2     # la cible suivante est faite
    assert len(night.stackers) == 2


def test_clouds_during_the_flip_are_not_a_failed_flip(night):
    night.scheduler.solver.cloudy_until = None
    target = ra_at(-10)

    def clouds():
        if night.mount.target and night.mount.ha() > 0 and night.scheduler.solver.cloudy_until is None:
            night.scheduler.solver.cloudy_until = night.clock.now + timedelta(minutes=40)

    night.clock.on_sleep = clouds
    night.run(obs(target, 20))
    assert night.images == [20]
    assert "meridian flip failed" not in night.statuses


def test_stop_during_the_wait_is_quick(night):
    asked = []

    def stop():
        if not night.mount.tracking and not asked:
            asked.append(night.clock.now)
            night.scheduler._stop_requested = True

    night.clock.on_sleep = stop
    night.run(obs(ra_at(-10), 20))
    assert asked and night.clock.now - asked[0] <= timedelta(seconds=2)
    assert "meridian flip" not in night.statuses


def test_next_target_time_ends_the_wait(night):
    # AH -10 à 22 h : attente de 22 h 08 à 22 h 15, la cible suivante commence à 22 h 12.
    night.run(obs(ra_at(-10), 20), obs(ra_at(-120), 2, start=22.2, name="M2"))
    assert "meridian flip" not in night.statuses
    assert night.images[1] == 2
    assert night.clock.now < START + timedelta(minutes=18)


def test_second_series_of_the_same_target_is_flipped_too(night):
    target = ra_at(-10)
    night.run(obs(target, 4), obs(target, 10, start=22.05))
    assert night.images[1] == 10
    assert not any(straddles(p) for p in night.mount.poses)
    assert night.statuses.count("meridian flip") == 1


def test_tracking_is_off_while_waiting_for_the_next_target(night):
    off = []
    night.clock.on_sleep = lambda: off.append(night.clock.now) if not night.mount.tracking else None
    night.run(obs(ra_at(-120), 2), obs(ra_at(-100), 2, start=23.0, name="M2"))
    assert off[-1] - off[0] > timedelta(minutes=50)


def test_autofocus_near_the_meridian_is_done_after_it(night):
    night.telescope["has_focuser"] = True
    focus_at = []
    night.scheduler.get_focus = lambda ra, dec: focus_at.append(hour_angle(ra, dec, LONGITUDE, night.clock.now))
    night.run(obs(ra_at(-10), 3, focus=True))
    assert len(focus_at) == 1 and focus_at[0] >= 5
