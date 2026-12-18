from pathlib import Path

import pandas as pd
import pytest

from services import goto
from services.goto import search_objects

REAL = goto.ONGC_PATH


@pytest.fixture
def mini(tmp_path) -> Path:
    path = tmp_path / "ongc.parquet"
    pd.DataFrame([
        {"name": "NGC0224", "type": "G", "magnitude": 3.44, "maj_ax": 177.83, "m": "31", "ngc": "224", "ic": None, "ra": 10.6848, "dec": 41.2691},
        {"name": "NGC0070", "type": "G", "magnitude": 13.0, "maj_ax": 1.0, "m": None, "ngc": "70", "ic": None, "ra": 4.6, "dec": 30.0},
        {"name": "NGC0700", "type": "G", "magnitude": 15.0, "maj_ax": 0.5, "m": None, "ngc": "700", "ic": None, "ra": 27.0, "dec": 36.0},
        {"name": "NGC0705", "type": "G", "magnitude": 14.0, "maj_ax": 0.5, "m": None, "ngc": "705", "ic": None, "ra": 28.0, "dec": 36.0},
        {"name": "NGC0071", "type": "Dup", "magnitude": None, "maj_ax": None, "m": None, "ngc": "71", "ic": None, "ra": 4.7, "dec": 30.0},
        {"name": "IC0434", "type": "HII", "magnitude": None, "maj_ax": 60.0, "m": None, "ngc": None, "ic": "434", "ra": 85.25, "dec": -2.45},
        {"name": "NGC7000", "type": "HII", "magnitude": 4.0, "maj_ax": 120.0, "m": None, "ngc": "7000", "ic": None, "ra": 314.7, "dec": 44.3},
    ]).to_parquet(path)
    goto._TABLES.clear()
    return path


def test_messier_designation_in_any_case(mini):
    first = search_objects("m31", path=mini)[0]
    assert first["id"] == "M31"
    assert first["ra"] == pytest.approx(10.6848 / 15)
    assert first["dec"] == pytest.approx(41.2691)
    assert first["size"] == pytest.approx(177.83)
    assert search_objects("M 31", path=mini)[0]["id"] == "M31"


def test_ngc_with_or_without_space(mini):
    assert search_objects("NGC 7000", path=mini)[0]["id"] == "NGC 7000"
    assert search_objects("ngc7000", path=mini)[0]["id"] == "NGC 7000"


def test_ic(mini):
    assert search_objects("ic434", path=mini)[0]["id"] == "IC 434"


def test_exact_match_first_then_prefix_by_magnitude(mini):
    ids = [o["id"] for o in search_objects("ngc 70", path=mini)]
    assert ids[0] == "NGC 70"
    assert ids[1:] == ["NGC 7000", "NGC 705", "NGC 700"]  # magnitudes 4, 14, 15


def test_duplicates_are_excluded(mini):
    assert [o["id"] for o in search_objects("ngc71", path=mini)] == []


def test_short_or_empty_query_returns_nothing(mini):
    assert search_objects("", path=mini) == []
    assert search_objects("m", path=mini) == []
    assert search_objects("ngc", path=mini) == []


def test_missing_catalogue_returns_nothing(tmp_path):
    goto._TABLES.clear()
    assert search_objects("m31", path=tmp_path / "absent.parquet") == []


@pytest.mark.skipif(not REAL.exists(), reason="catalogue OpenNGC de starplot non téléchargé")
def test_real_catalogue():
    goto._TABLES.clear()
    m31 = search_objects("m31")[0]
    assert m31["id"] == "M31" and m31["ra"] == pytest.approx(0.7123, abs=1e-3)
    assert search_objects("ngc 7000")[0]["id"] == "NGC 7000"
