import pytest

from models.state import telescope_state
from routes import observation
from services.configurator import CONFIG


class _AliveScheduler:
    def is_alive(self):
        return True


class _Camera:
    def __init__(self):
        self.calls = []

    def set_bin_x(self, value):
        self.calls.append(("bin_x", value))

    def set_bin_y(self, value):
        self.calls.append(("bin_y", value))

    def camera_capture(self, *args, **kwargs):
        self.calls.append(("capture",))


def test_capture_during_autofocus_leaves_the_camera_alone(monkeypatch):
    # Binning de mise au point configuré à 2, caméra en 1 : la route réglait le
    # binning avant de vérifier que l'autofocus tournait.
    camera = _Camera()
    monkeypatch.setattr(observation, "telescope_interface", camera)
    monkeypatch.setattr(observation, "get_last_image", lambda: "dernière image")
    monkeypatch.setattr(observation, "sleep", lambda s: None)
    monkeypatch.setitem(CONFIG["camera"], "binx_focuser", 2)
    monkeypatch.setitem(CONFIG["camera"], "biny_focuser", 2)
    monkeypatch.setattr(telescope_state, "bin_x", 1)
    monkeypatch.setattr(telescope_state, "scheduler", _AliveScheduler())
    assert observation.get_capture(exposition=4) == "dernière image"
    assert camera.calls == []
    assert telescope_state.bin_x == 1
