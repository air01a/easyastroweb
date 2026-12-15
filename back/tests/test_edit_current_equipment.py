import asyncio
import json

import pytest

from services.configurator import CONFIG, TELESCOPE_SCHEMA_PATH, save_telescope_config


def _scope(id_, focale):
    return {"id": id_, "name": id_, "focale": focale, "apperture": 50, "altaz": False, "has_focuser": False,
            "focuser_range": 250, "focuser_step": 50, "focuser_max_travel": 0, "has_gps": False}


@pytest.fixture
def telescopes(tmp_path, monkeypatch):
    path = tmp_path / "telescope.json"
    path.write_text(json.dumps([_scope("a", 700), _scope("b", 400)]))
    monkeypatch.setitem(CONFIG, "telescope", _scope("a", 700))
    return path


def _save(path, scope):
    ok, error = asyncio.run(save_telescope_config(path, scope, "telescope", TELESCOPE_SCHEMA_PATH))
    assert ok, error


def test_editing_the_selected_telescope_applies_immediately(telescopes):
    # Le plate-solving lisait encore l'ancienne focale après la correction du profil.
    _save(telescopes, _scope("a", 300))
    assert CONFIG["telescope"]["focale"] == 300


def test_editing_another_telescope_keeps_the_selection(telescopes):
    _save(telescopes, _scope("b", 300))
    assert CONFIG["telescope"]["id"] == "a"
    assert CONFIG["telescope"]["focale"] == 700
