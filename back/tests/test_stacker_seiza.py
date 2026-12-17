import os
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from imageprocessing.stacker import fitsstacker_seiza as fs
from services.configurator import CONFIG


# ------------------------------------------------------------------ faux seiza

class FakeDisposition:
    def __init__(self, accepted=True, reason=None, drift=0.0):
        self.accepted, self.reason, self.registration_drift_pixels = accepted, reason, drift


class FakeSnapshot:
    def __init__(self, image):
        self.image = image


@pytest.fixture
def fake(monkeypatch, tmp_path):
    log = {"plans": [], "assigned": [], "pushed": [], "written": [], "image": np.full((8, 8, 3), 32767.5, np.float32)}
    mod = types.ModuleType("seiza")

    class LiveStacker:
        @staticmethod
        def open_context(path):
            log["context"] = path
            return LiveStacker()

        def add_session_lights(self, paths, session):
            log["assigned"].append((list(paths), session))

        def push_fits(self, path):
            log["pushed"].append(path)
            return log.get("disposition", FakeDisposition())

        def snapshot(self):
            return FakeSnapshot(log["image"].copy())

        def write_fits(self, path):
            log["written"].append(path)

    class SessionStep:
        def __init__(self, store_ctx):
            self.store_ctx = store_ctx

        @staticmethod
        def plan(reference, session, options):
            log["plans"].append((reference, session, options))
            if log.get("plan_error"):
                raise ValueError(log["plan_error"])
            return SessionStep(None)

        def run_into(self, store):
            ctx = Path(store) / "steps" / "ab" / "key" / "context.seizastack"
            ctx.parent.mkdir(parents=True, exist_ok=True)
            ctx.write_bytes(b"ctx")
            return {"key": "key", "path": ctx.parent / "partial.fits", "rejected": log.get("ref_rejected", [])}

    mod.LiveStacker, mod.SessionStep = LiveStacker, SessionStep
    monkeypatch.setitem(sys.modules, "seiza", mod)
    return log


def _stacker(tmp_path, **kw):
    received = []
    s = fs.SeizaImageStacker(**kw)
    s.set_callback(lambda image, meta, path: received.append((image, meta, path)), tmp_path)
    s.start_live_stacking()
    return s, received


def _run(s, paths, timeout=10):
    for p in paths:
        s.process_new_image(p)
    assert s.wait_for_completion(timeout=timeout)
    s.stop_live_stacking()


# ------------------------------------------------------------------ comportement

def test_reference_session_has_cosmetic_filter_dark_and_binning(tmp_path, fake):
    s, received = _stacker(tmp_path, dark=Path("/darks/d.fits"), bin_factor=2)
    _run(s, ["/lights/a.fits"])
    reference, session, options = fake["plans"][0]
    assert reference == {"image": "/lights/a.fits", "light": "/lights/a.fits", "calibration": {"dark": "/darks/d.fits"}}
    assert session == {"lights": ["/lights/a.fits"], "calibration": {"dark": "/darks/d.fits"}}
    stack = options["stack"]
    # Sans ce filtre, le recalage s'accroche aux pixels chauds (mesuré : dérive 0 px au lieu de 455).
    assert stack["cosmetic"] == {"low_sigma": 16.0, "high_sigma": 16.0}
    assert stack["bin_factor"] == 2 and stack["demosaic"] == "superpixel"
    # Dérives Vespera mesurées jusqu'à 1160 px sur 3536 : à 0,25, 86 poses sur 442 étaient rejetées.
    assert stack["registration"] == {"maximum_drift_fraction": 0.4}
    assert options["keep_context"] is True
    assert len(received) == 1 and received[0][1]["total_images"] == 1


def test_full_resolution_keeps_default_demosaic(tmp_path, fake):
    s, _ = _stacker(tmp_path, bin_factor=1)
    _run(s, ["/lights/a.fits"])
    stack = fake["plans"][0][2]["stack"]
    assert "demosaic" not in stack and "bin_factor" not in stack


def test_no_dark_means_no_calibration(tmp_path, fake):
    s, _ = _stacker(tmp_path)
    _run(s, ["/lights/a.fits"])
    reference, session, _ = fake["plans"][0]
    assert "calibration" not in reference and "calibration" not in session


def test_following_frames_are_assigned_then_pushed_in_order(tmp_path, fake):
    s, received = _stacker(tmp_path)
    _run(s, ["/l/a.fits", "/l/b.fits", "/l/c.fits"])
    assert fake["assigned"] == [(["/l/b.fits"], 0), (["/l/c.fits"], 0)]
    assert fake["pushed"] == ["/l/b.fits", "/l/c.fits"]
    assert [m["total_images"] for _, m, _ in received] == [1, 2, 3]


def test_callback_image_is_linear_0_1_float32(tmp_path, fake):
    fake["image"][0, 0] = [np.nan, 70000, -5]
    s, received = _stacker(tmp_path)
    _run(s, ["/l/a.fits"])
    image = received[0][0]
    assert image.dtype == np.float32
    assert np.isfinite(image).all()
    assert image.min() >= 0 and image.max() <= 1
    assert image[1, 1, 0] == pytest.approx(0.5, abs=1e-4)


def test_preview_is_reduced_to_target_width(tmp_path, fake):
    fake["image"] = np.ones((40, 64, 3), np.float32) * 1000
    s, received = _stacker(tmp_path, target_width=16)
    _run(s, ["/l/a.fits"])
    assert received[0][0].shape == (10, 16, 3)


def test_rejected_frame_is_reported_without_image(tmp_path, fake):
    s, received = _stacker(tmp_path)
    s.process_new_image("/l/a.fits")
    assert s.wait_for_completion(timeout=10)
    fake["disposition"] = FakeDisposition(accepted=False, reason="registration failed")
    s.process_new_image("/l/b.fits")
    assert s.wait_for_completion(timeout=10)
    s.stop_live_stacking()
    assert len(received) == 2
    assert received[1][0] is None
    assert received[1][1] == {"error": "registration failed", "image_path": "/l/b.fits"}
    assert s.get_processing_status() == (2, 2)
    assert s.rejected == [("/l/b.fits", "registration failed")]


def test_reference_failure_reports_none_and_retries_with_next_frame(tmp_path, fake):
    fake["plan_error"] = "unreadable"
    s, received = _stacker(tmp_path)
    s.process_new_image("/l/a.fits")
    assert s.wait_for_completion(timeout=10)
    assert received[0][0] is None and "error" in received[0][1]
    fake.pop("plan_error")
    s.process_new_image("/l/b.fits")
    assert s.wait_for_completion(timeout=10)
    s.stop_live_stacking()
    assert fake["plans"][-1][0]["image"] == "/l/b.fits"  # nouvelle référence
    assert received[-1][1]["total_images"] == 1


def test_none_capture_is_ignored(tmp_path, fake):
    s, received = _stacker(tmp_path)
    _run(s, [None, "/l/a.fits"])
    assert len(received) == 1


def test_stop_writes_full_resolution_stack(tmp_path, fake):
    s, _ = _stacker(tmp_path)
    _run(s, ["/l/a.fits", "/l/b.fits"])
    assert fake["written"] == [str(tmp_path / "seiza_stack.fits")]


def test_seiza_missing_reports_none(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "seiza", None)
    s, received = _stacker(tmp_path)
    _run(s, ["/l/a.fits"])
    assert received[0][0] is None


# ------------------------------------------------------------------ choix du stacker

def test_factory_defaults_to_python(monkeypatch):
    from imageprocessing.stacker.fitsstacker_python import ImageStacker

    monkeypatch.delitem(CONFIG["global"], "live_stacker", raising=False)
    assert isinstance(fs.create_stacker(dark=None), ImageStacker)


def test_factory_builds_seiza_from_config(monkeypatch):
    monkeypatch.setitem(CONFIG["global"], "live_stacker", "seiza")
    monkeypatch.setitem(CONFIG["global"], "seiza_stack_bin_factor", 2)
    monkeypatch.setitem(CONFIG["global"], "live_stacking_image_size", 900)
    stacker = fs.create_stacker(dark=Path("/d.fits"))
    assert isinstance(stacker, fs.SeizaImageStacker)
    assert (stacker.bin_factor, stacker.target_width, stacker.dark) == (2, 900, Path("/d.fits"))


# ------------------------------------------------------------------ vraies poses

@pytest.mark.skipif(not os.environ.get("SEIZA_TEST_FITS_DIR"), reason="SEIZA_TEST_FITS_DIR non défini")
def test_real_vespera_frames_register_on_stars(tmp_path):
    folder = Path(os.environ["SEIZA_TEST_FITS_DIR"])
    frames = [folder / f"img-{n:04d}.fits" for n in (222, 2, 50)]
    s, received = _stacker(tmp_path, bin_factor=1, target_width=800)
    _run(s, [str(f) for f in frames], timeout=180)
    assert [image is not None for image, _, _ in received] == [True] * 3, ([m for _, m, _ in received], s.rejected)
    # La pose 2 est décalée de ~455 px sur la référence : un recalage sur les pixels
    # chauds donnerait 0.
    assert s.dispositions and s.dispositions[0].registration_drift_pixels > 300, (s.dispositions, s.rejected, [m for _, m, _ in received])
    image = received[-1][0]
    assert image.shape[1] <= 1000 and 0 <= image.min() and image.max() <= 1


def test_stop_removes_working_store(tmp_path, fake):
    # Mesuré : 921 Mo par observation en pleine résolution, inutiles une fois la pile ouverte.
    s, _ = _stacker(tmp_path)
    _run(s, ["/l/a.fits"])
    assert not (tmp_path / "seiza").exists()
