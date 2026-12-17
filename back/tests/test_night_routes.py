from types import SimpleNamespace

from models.state import telescope_state
from routes import observation
from services.night_watch import NightLog, SeriesMonitor


def test_night_is_empty_before_the_first_plan(monkeypatch):
    monkeypatch.setattr(telescope_state, "night_log", None)
    assert observation.get_night() == {"frames": [], "incidents": []}


def test_night_gives_frames_and_incidents(monkeypatch):
    log = NightLog()
    SeriesMonitor(log, "M1").add("a.fits", (0, None))
    log.incident("sunrise", "M1")
    monkeypatch.setattr(telescope_state, "night_log", log)
    night = observation.get_night()
    assert night["frames"][0]["reason"] == "no_stars"
    assert night["incidents"][0]["code"] == "sunrise"


def test_stopped_plan_still_parking_is_kept(monkeypatch):
    # Sinon un nouveau plan pourrait partir pendant que la monture se gare.
    scheduler = SimpleNamespace(is_alive=lambda: True, request_stop=lambda: None, join=lambda timeout: None)
    monkeypatch.setattr(telescope_state, "scheduler", scheduler)
    observation.stop_observation()
    assert telescope_state.scheduler is scheduler
    assert observation.is_running() is False
