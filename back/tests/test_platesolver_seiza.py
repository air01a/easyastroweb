import json
import os
from pathlib import Path
import sys
import types

import numpy as np
import pytest
from astropy.io import fits

from services import platesolver_seiza as ps
from services.configurator import CONFIG
from services.platesolver import PlateSolveAstap
from utils.calcul import get_solver


# ------------------------------------------------------------------ faux seiza

class FakeWcs:
    def __init__(self, ra_deg, dec_deg):
        self.ra_deg, self.dec_deg = ra_deg, dec_deg
        self.calls = []

    def pixel_to_world(self, x, y):
        self.calls.append((x, y))
        return self.ra_deg, self.dec_deg


class FakeSolution:
    def __init__(self, ra_deg=274.7, dec_deg=-13.78, rotation=-161.3):
        self.wcs = FakeWcs(ra_deg, dec_deg)
        self.rotation_deg = rotation


@pytest.fixture
def fake_seiza(monkeypatch):
    calls = {"detect": [], "solve": [], "open": []}
    mod = types.ModuleType("seiza")

    class StarCatalog:
        @staticmethod
        def open(path=None):
            calls["open"].append(path)
            return "catalog"

    def detect(image):
        calls["detect"].append(image)
        return [(1.0, 2.0, 3.0)] * 50

    def solve(stars, catalog, width, height, **kw):
        calls["solve"].append({"width": width, "height": height, **kw})
        if calls.get("fail"):
            raise RuntimeError("no solution")
        return calls.get("solution", FakeSolution())

    def fetch_catalogs(datasets=None, **kw):
        calls.setdefault("fetch", []).append(datasets)
        return {d: f"/cache/{d}" for d in datasets}

    mod.StarCatalog, mod.detect, mod.solve, mod.fetch_catalogs = StarCatalog, detect, solve, fetch_catalogs
    monkeypatch.setitem(sys.modules, "seiza", mod)
    monkeypatch.setattr(ps, "_CATALOGS", {})
    return calls


def _fits(path, data, **header):
    hdu = fits.PrimaryHDU(np.asarray(data, dtype=np.uint16))
    for k, v in header.items():
        hdu.header[k] = v
    hdu.writeto(path)
    return str(path)


# ------------------------------------------------------------------ résolution

def test_result_matches_astap_contract(tmp_path, fake_seiza):
    path = _fits(tmp_path / "mono.fits", np.zeros((100, 200)))
    solver = ps.PlateSolveSeiza(scale_arcsec_px=1.5, catalog="/data/stars.bin", reference_width=200)
    result = solver.resolve(path, 18.3, -13.8, 10)
    # Même contrat que PlateSolveAstap : AD en heures, Dec en degrés, error 0 si résolu.
    assert result == {"error": 0, "ra": pytest.approx(274.7 / 15), "dec": -13.78, "orientation": -161.3}
    call = fake_seiza["solve"][0]
    assert (call["width"], call["height"]) == (200, 100)
    assert call["ra"] == pytest.approx(18.3 * 15) and call["dec"] == -13.8
    assert call["scale_arcsec_px"] == pytest.approx(1.5)
    assert call["radius_deg"] == 10
    assert fake_seiza["open"] == ["/data/stars.bin"]


def test_center_pixel_is_used(tmp_path, fake_seiza):
    fake_seiza["solution"] = sol = FakeSolution()
    path = _fits(tmp_path / "mono.fits", np.zeros((100, 200)))
    ps.PlateSolveSeiza(scale_arcsec_px=1.5, catalog="c", reference_width=200).resolve(path, 1.0, 2.0)
    assert sol.wcs.calls == [(99.5, 49.5)]


def test_bayer_frame_is_binned_2x2_and_scale_doubled(tmp_path, fake_seiza):
    raw = np.arange(16, dtype=np.uint16).reshape(4, 4)
    path = _fits(tmp_path / "bayer.fits", raw, BAYERPAT="GBRG")
    ps.PlateSolveSeiza(scale_arcsec_px=1.65, catalog="c", reference_width=4).resolve(path, 18.0, -13.0)
    image = fake_seiza["detect"][0]
    assert image.dtype == np.float32 and image.flags["C_CONTIGUOUS"]
    np.testing.assert_array_equal(image, raw.reshape(2, 2, 2, 2).sum(axis=(1, 3)))
    call = fake_seiza["solve"][0]
    assert (call["width"], call["height"]) == (2, 2)
    assert call["scale_arcsec_px"] == pytest.approx(3.3)


def test_color_frame_uses_luminance(tmp_path, fake_seiza):
    planes = np.stack([np.full((4, 6), v) for v in (30, 60, 90)])  # (C, H, W) comme save_fits_from_array
    path = _fits(tmp_path / "rgb.fits", planes)
    ps.PlateSolveSeiza(scale_arcsec_px=2.0, catalog="c", reference_width=6).resolve(path, 1.0, 2.0)
    image = fake_seiza["detect"][0]
    assert image.shape == (4, 6)
    assert float(image[0, 0]) == pytest.approx(60.0)


def test_camera_binning_rescales_the_hint(tmp_path, fake_seiza):
    # Image binée 2×2 par la caméra : 100 px de large pour un capteur de 200.
    path = _fits(tmp_path / "binned.fits", np.zeros((50, 100)))
    ps.PlateSolveSeiza(scale_arcsec_px=1.5, catalog="c", reference_width=200).resolve(path, 1.0, 2.0)
    assert fake_seiza["solve"][0]["scale_arcsec_px"] == pytest.approx(3.0)


def test_no_solution_is_error_2(tmp_path, fake_seiza):
    fake_seiza["fail"] = True
    path = _fits(tmp_path / "mono.fits", np.zeros((10, 10)))
    result = ps.PlateSolveSeiza(scale_arcsec_px=1.5, catalog="c").resolve(path, 18.3, -13.8)
    assert result == {"error": 2, "ra": 18.3, "dec": -13.8, "orientation": 0}


def test_unreadable_file_is_error_1(tmp_path, fake_seiza):
    result = ps.PlateSolveSeiza(scale_arcsec_px=1.5, catalog="c").resolve(str(tmp_path / "absent.fits"), 1.0, 2.0)
    assert result["error"] == 1


def test_missing_position_is_error_1_without_solving(tmp_path, fake_seiza):
    path = _fits(tmp_path / "mono.fits", np.zeros((10, 10)))
    assert ps.PlateSolveSeiza(scale_arcsec_px=1.5, catalog="c").resolve(path)["error"] == 1
    assert fake_seiza["solve"] == []


def test_default_catalog_is_downloaded_once(tmp_path, fake_seiza):
    path = _fits(tmp_path / "mono.fits", np.zeros((10, 10)))
    solver = ps.PlateSolveSeiza(scale_arcsec_px=1.5, catalog="")
    solver.resolve(path, 1.0, 2.0)
    ps.PlateSolveSeiza(scale_arcsec_px=1.5, catalog="").resolve(path, 1.0, 2.0)
    assert fake_seiza["fetch"] == [[ps.DEFAULT_DATASET]]
    assert fake_seiza["open"] == [f"/cache/{ps.DEFAULT_DATASET}"]


def test_seiza_not_installed_is_error_1(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "seiza", None)  # import seiza → ImportError
    monkeypatch.setattr(ps, "_CATALOGS", {})
    path = _fits(tmp_path / "mono.fits", np.zeros((10, 10)))
    assert ps.PlateSolveSeiza(scale_arcsec_px=1.5, catalog="c").resolve(path, 1.0, 2.0)["error"] == 1


# ------------------------------------------------------------------ choix du solveur

def test_get_solver_defaults_to_seiza(monkeypatch):
    monkeypatch.delitem(CONFIG["global"], "plate_solver", raising=False)
    assert isinstance(get_solver(CONFIG), ps.PlateSolveSeiza)


def test_get_solver_builds_astap_when_selected(monkeypatch):
    monkeypatch.setitem(CONFIG["global"], "plate_solver", "astap")
    assert isinstance(get_solver(CONFIG), PlateSolveAstap)


def test_schema_default_solver_is_seiza():
    schema = json.loads((Path(__file__).parent.parent / "models" / "configschema.json").read_text(encoding="utf-8"))
    field = next(f for f in schema if f["fieldName"] == "plate_solver")
    assert field["defaultValue"] == "seiza"


def test_get_solver_builds_seiza_with_scale_from_optics(monkeypatch):
    monkeypatch.setitem(CONFIG["global"], "plate_solver", "seiza")
    monkeypatch.setitem(CONFIG["global"], "seiza_catalog", "/data/stars.bin")
    monkeypatch.setitem(CONFIG["telescope"], "focale", 250)
    monkeypatch.setitem(CONFIG["camera"], "pixel_size", 2.0)
    monkeypatch.setitem(CONFIG["camera"], "horizontal_pixels", 3536)
    solver = get_solver(CONFIG)
    assert isinstance(solver, ps.PlateSolveSeiza)
    assert solver.scale_arcsec_px == pytest.approx(1.65012)
    assert solver.catalog == "/data/stars.bin"
    assert solver.reference_width == 3536


# ------------------------------------------------------------------ vraie image

@pytest.mark.skipif(
    not (os.environ.get("SEIZA_TEST_CATALOG") and os.environ.get("SEIZA_TEST_FITS")),
    reason="SEIZA_TEST_CATALOG et SEIZA_TEST_FITS non définis",
)
def test_real_vespera_frame():
    # Pose Vespera Pro de M16 : 250 mm, pixels de 2 µm, Bayer GBRG.
    ps._CATALOGS.clear()
    solver = ps.PlateSolveSeiza(scale_arcsec_px=1.65, catalog=os.environ["SEIZA_TEST_CATALOG"], reference_width=3536)
    result = solver.resolve(os.environ["SEIZA_TEST_FITS"], 18.3133, -13.7833, 10)
    assert result["error"] == 0
    assert abs(result["ra"] - 18.3133) < 0.1 and abs(result["dec"] + 13.7833) < 1.0
