import pytest
from pydantic import ValidationError

from models.saved_plan import SavedPlan
from services import plan_library


def _plan(name, images=10):
    capture = {"imageCount": images, "exposureTime": 30, "filter": "L", "focus": False, "gain": 100}
    return SavedPlan(name=name, start=None, targets=[{"name": "M31", "delay": 600, "captures": [capture]}])


@pytest.fixture(autouse=True)
def plans_file(tmp_path, monkeypatch):
    monkeypatch.setattr(plan_library, "PLANS_FILE", tmp_path / "saved_plans.json")


def test_saved_plan_is_read_back_and_same_name_replaces():
    assert plan_library.list_plans() == []
    plan_library.save_plan(_plan("Galaxies"))
    plan_library.save_plan(_plan("amas / été"))
    plan_library.save_plan(_plan("Galaxies", images=50))
    assert plan_library.list_plans() == [_plan("amas / été"), _plan("Galaxies", images=50)]


def test_delete_only_removes_the_named_plan():
    plan_library.save_plan(_plan("A"))
    plan_library.save_plan(_plan("B"))
    assert [p.name for p in plan_library.delete_plan("A")] == ["B"]


def test_blank_name_is_refused():
    with pytest.raises(ValidationError):
        _plan("   ")
