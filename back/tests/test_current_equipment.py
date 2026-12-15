import asyncio
import json

import pytest
from fastapi import HTTPException

from routes import cameras, filter_wheels, observatories, telescopes
from services import configurator
from services.configurator import CONFIG

ROUTES = {
    "observatory": (observatories, "OBSERVATORY_PATH"),
    "telescope": (telescopes, "TELESCOPE_PATH"),
    "camera": (cameras, "CAMERAS_PATH"),
    "filterwheel": (filter_wheels, "FILTERWHEELS_PATH"),
}


@pytest.fixture(params=ROUTES)
def equipment(request, tmp_path, monkeypatch):
    """Deux éléments enregistrés, le premier sélectionné ; fichiers et CONFIG isolés."""
    module, path_name = ROUTES[request.param]
    items = tmp_path / "items.json"
    items.write_text(json.dumps([{"id": "a", "name": "A"}, {"id": "b", "name": "B"}]))
    monkeypatch.setattr(module, path_name, items)
    default = tmp_path / "default.json"
    default.write_text(json.dumps({request.param: "a"}))
    monkeypatch.setattr(configurator, "DEFAULT_PATH", default)
    monkeypatch.setitem(CONFIG, request.param, {"id": "a", "name": "A"})
    return request.param, module, default


def test_selecting_an_item_makes_it_current(equipment):
    kind, module, default = equipment
    asyncio.run(module.api_set_current_camera("b"))
    assert CONFIG[kind] == {"id": "b", "name": "B"}
    assert json.loads(default.read_text()) == {kind: "b"}


def test_unknown_item_is_refused_and_keeps_the_current_one(equipment):
    # Le site était envoyé par son nom : CONFIG passait à None et /current répondait 500.
    kind, module, default = equipment
    with pytest.raises(HTTPException) as error:
        asyncio.run(module.api_set_current_camera("B"))
    assert error.value.status_code == 404
    assert CONFIG[kind] == {"id": "a", "name": "A"}
    assert json.loads(default.read_text()) == {kind: "a"}
