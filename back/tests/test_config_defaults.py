import json
from pathlib import Path

from services import configurator
from services.configurator import ensure_config_files

REPO_DEFAULTS = Path(configurator.__file__).parent.parent / "config.default"


def _write(path: Path, data) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def test_creates_missing_config_dir_from_defaults(tmp_path):
    defaults = tmp_path / "config.default"
    defaults.mkdir()
    _write(defaults / "default.json", {"camera": "a"})
    _write(defaults / "cameras.json", [{"id": "a"}])
    config = tmp_path / "config"

    copied = ensure_config_files(config, defaults)

    assert sorted(copied) == ["cameras.json", "default.json"]
    assert json.loads((config / "default.json").read_text()) == {"camera": "a"}


def test_never_overwrites_existing_files(tmp_path):
    defaults = tmp_path / "config.default"
    defaults.mkdir()
    _write(defaults / "default.json", {"camera": "a"})
    _write(defaults / "cameras.json", [{"id": "a"}])
    config = tmp_path / "config"
    config.mkdir()
    _write(config / "default.json", {"camera": "mine"})

    copied = ensure_config_files(config, defaults)

    assert copied == ["cameras.json"]
    assert json.loads((config / "default.json").read_text()) == {"camera": "mine"}


def test_missing_defaults_dir_is_harmless(tmp_path):
    copied = ensure_config_files(tmp_path / "config", tmp_path / "absent")
    assert copied == []
    assert (tmp_path / "config").is_dir()


def test_shipped_defaults_are_consistent():
    """default.json pointe vers des entrées qui existent dans config.default/."""
    default = json.loads((REPO_DEFAULTS / "default.json").read_text(encoding="utf-8"))
    files = {
        "telescope": "telescope.json",
        "observatory": "observatory.json",
        "camera": "cameras.json",
        "filterwheel": "filterwheels.json",
    }
    for key, name in files.items():
        items = json.loads((REPO_DEFAULTS / name).read_text(encoding="utf-8"))
        assert default[key] in [i["id"] for i in items], key

    driver = json.loads((REPO_DEFAULTS / "driver.json").read_text(encoding="utf-8"))
    assert driver["driver"] == "indi"

    paris = json.loads((REPO_DEFAULTS / "observatory.json").read_text(encoding="utf-8"))[0]
    assert paris["name"] == "Paris"
    assert abs(paris["latitude"] - 48.8566) < 0.01
    assert abs(paris["longitude"] - 2.3522) < 0.01
