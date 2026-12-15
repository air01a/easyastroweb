from dataclasses import dataclass

import numpy as np
import pytest
from astropy.io import fits

from models.api import DarkLibraryProcessType
from models.state import telescope_state
from services import dark_manager as dm_module
from services.configurator import CONFIG
from services.dark_manager import DarkManager


@dataclass
class Frame:
    data: np.ndarray


class FakeCamera:
    def __init__(self, frames):
        self.frames = list(frames)
        self.captures = 0

    def camera_capture(self, expo, light=True):
        self.captures += 1
        value = self.frames.pop(0)
        return None if value is None else Frame(np.full((2, 3), value, dtype=np.uint16))

    def get_fit_header(self, exposure, gain):
        return {"EXPTIME": exposure, "GAIN": gain}

    def set_camera_gain(self, gain):
        return True

    def filter_wheel_connect(self):
        return False

    def set_bin_x(self, value):
        pass

    def set_bin_y(self, value):
        pass

    def set_cooler(self, on):
        return True


@pytest.fixture
def manager(tmp_path, monkeypatch):
    monkeypatch.setitem(CONFIG["global"], "dark_directory", str(tmp_path))
    monkeypatch.setitem(CONFIG["camera"], "is_cooled", False)
    monkeypatch.setattr(dm_module.ws_manager, "broadcast_sync", lambda *a, **k: None)
    monkeypatch.setattr(telescope_state, "bin_x", 1)
    monkeypatch.setattr(telescope_state, "bin_y", 1)

    def build(frames, count):
        camera = FakeCamera(frames)
        plan = [DarkLibraryProcessType(gain=100, temperature=-10, exposition=30, count=count, done=False, eta=0, in_progress=False)]
        manager = DarkManager(camera, camera="cam", plan=plan)
        manager.set_status = lambda *a, **k: None
        return manager, camera, plan

    return build


def _saved(tmp_path):
    return fits.getdata(tmp_path / "cam" / "dark_30_100_-10.fits")


def test_master_dark_is_the_mean_of_all_frames(tmp_path, manager):
    m, _, plan = manager([10, 20, 60], count=3)
    m._execute_plan(plan)
    # Avant : seule la dernière pose (60) était enregistrée.
    np.testing.assert_array_equal(_saved(tmp_path), np.full((2, 3), 30))


def test_master_dark_with_single_frame(tmp_path, manager):
    m, _, plan = manager([42], count=1)
    m._execute_plan(plan)
    np.testing.assert_array_equal(_saved(tmp_path), np.full((2, 3), 42))


def test_failed_capture_is_retaken_not_averaged_as_zero(tmp_path, manager):
    m, camera, plan = manager([10, None, 20], count=2)
    m._execute_plan(plan)
    assert camera.captures == 3
    np.testing.assert_array_equal(_saved(tmp_path), np.full((2, 3), 15))


def test_camera_failing_repeatedly_saves_nothing(tmp_path, manager):
    m, _, plan = manager([10, None, None, None], count=3)
    m._execute_plan(plan)
    assert not (tmp_path / "cam" / "dark_30_100_-10.fits").exists()
    assert not plan[0].done
