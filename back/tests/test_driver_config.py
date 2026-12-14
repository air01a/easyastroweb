import json

import pytest

from models.state import telescope_state
from services import driver_config, telescope_interface as ti
from services.configurator import CONFIG
from services.interfaces.indi import IndiTelescope


@pytest.fixture
def driver_file(tmp_path, monkeypatch):
    path = tmp_path / "driver.json"
    monkeypatch.setattr(driver_config, "DRIVER_PATH", path)
    return path


# ------------------------------------------------------------------- fichier

def test_missing_file_defaults_to_simulator_when_simulator_mode(driver_file, monkeypatch):
    monkeypatch.setitem(CONFIG["global"], "mode_simulator", True)
    cfg = driver_config.load_driver_config()
    assert cfg["driver"] == "simulator"
    assert cfg["alpaca"] == {"host": "localhost", "port": 11111}
    assert cfg["indi"]["port"] == 7624


def test_missing_file_defaults_to_alpaca_otherwise(driver_file, monkeypatch):
    monkeypatch.setitem(CONFIG["global"], "mode_simulator", False)
    assert driver_config.load_driver_config()["driver"] == "alpaca"


def test_save_then_load_round_trip(driver_file):
    cfg = driver_config.load_driver_config()
    cfg["driver"] = "indi"
    cfg["indi"].update(host="pi.local", camera="ZWO CCD ASI533MC")
    driver_config.save_driver_config(cfg)
    assert json.loads(driver_file.read_text())["indi"]["camera"] == "ZWO CCD ASI533MC"
    loaded = driver_config.load_driver_config()
    assert loaded["driver"] == "indi" and loaded["indi"]["host"] == "pi.local"


def test_partial_file_is_completed_with_defaults(driver_file):
    driver_file.write_text(json.dumps({"driver": "indi", "indi": {"host": "pi.local"}}))
    cfg = driver_config.load_driver_config()
    assert cfg["indi"]["port"] == 7624 and cfg["indi"]["telescope"] == ""
    assert cfg["alpaca"]["port"] == 11111


@pytest.mark.parametrize(
    "patch, error",
    [
        ({"driver": "ascom"}, "driver"),
        ({"alpaca": {"host": "", "port": 11111}}, "host"),
        ({"indi": {"host": "x", "port": 0}}, "port"),
        ({"indi": {"host": "x", "port": "7624"}}, "port"),
    ],
)
def test_validate_rejects_bad_values(patch, error):
    cfg = driver_config.default_driver_config()
    for key, value in patch.items():
        if isinstance(value, dict):
            cfg[key].update(value)
        else:
            cfg[key] = value
    message = driver_config.validate_driver_config(cfg)
    assert message is not None and error in message


def test_validate_accepts_defaults():
    assert driver_config.validate_driver_config(driver_config.default_driver_config()) is None


# ---------------------------------------------------------------- mandataire

class FakeInterface:
    def __init__(self, name):
        self.camera_name = name
        self.closed = False
        self.connected = False

    def connect(self):
        self.connected = True

    def close(self):
        self.closed = True


def test_proxy_delegates_and_switches(monkeypatch):
    first, second = FakeInterface("first"), FakeInterface("second")
    proxy = ti.TelescopeProxy(first)
    assert proxy.camera_name == "first"
    monkeypatch.setattr(ti, "build_interface", lambda cfg: second)
    monkeypatch.setitem(CONFIG["global"], "mode_debug", False)
    monkeypatch.setattr(telescope_state, "plan_active", False)
    proxy.switch(driver_config.default_driver_config())
    assert proxy.camera_name == "second"
    assert first.closed and second.connected


class FakeThread:
    def __init__(self, alive):
        self.alive = alive

    def is_alive(self):
        return self.alive


@pytest.mark.parametrize("attr", ["scheduler", "dark_processor"])
def test_switch_refused_while_automate_runs(monkeypatch, attr):
    proxy = ti.TelescopeProxy(FakeInterface("first"))
    monkeypatch.setattr(telescope_state, attr, FakeThread(True))
    with pytest.raises(ti.DriverBusyError):
        proxy.switch(driver_config.default_driver_config())
    assert proxy.camera_name == "first"


def test_switch_allowed_after_automate_finished_even_if_flag_stuck(monkeypatch):
    # FocuserAutomate laisse plan_active à True après un autofocus terminé normalement.
    second = FakeInterface("second")
    proxy = ti.TelescopeProxy(FakeInterface("first"))
    monkeypatch.setattr(ti, "build_interface", lambda cfg: second)
    monkeypatch.setitem(CONFIG["global"], "mode_debug", True)
    monkeypatch.setattr(telescope_state, "plan_active", True)
    monkeypatch.setattr(telescope_state, "scheduler", FakeThread(False))
    monkeypatch.setattr(telescope_state, "dark_processor", None)
    proxy.switch(driver_config.default_driver_config())
    assert proxy.camera_name == "second"


def test_build_interface_indi_uses_config():
    cfg = driver_config.default_driver_config()
    cfg["driver"] = "indi"
    cfg["indi"].update(host="pi.local", port=7625, camera="CCD Simulator")
    impl = ti.build_interface(cfg)
    assert isinstance(impl, IndiTelescope)
    assert (impl.client.host, impl.client.port, impl.camera) == ("pi.local", 7625, "CCD Simulator")


def test_build_interface_alpaca_points_clients_to_server():
    from services.drivers import alpaca_client

    cfg = driver_config.default_driver_config()
    cfg["driver"] = "alpaca"
    cfg["alpaca"].update(host="192.168.1.20", port=32323)
    ti.build_interface(cfg)
    try:
        assert alpaca_client.alpaca_camera_client.base_url.startswith("http://192.168.1.20:32323/")
        assert alpaca_client.alpaca_telescope_client.base_url.startswith("http://192.168.1.20:32323/")
    finally:
        alpaca_client.set_server("localhost", 11111)


@pytest.mark.indi
def test_switch_to_indi_connects_simulators(indi_server, monkeypatch):
    monkeypatch.setitem(CONFIG["global"], "mode_debug", False)
    monkeypatch.setattr(telescope_state, "plan_active", False)
    proxy = ti.TelescopeProxy(FakeInterface("simulator"))
    cfg = driver_config.default_driver_config()
    cfg["driver"] = "indi"
    cfg["indi"].update({k: indi_server[k] for k in ("host", "port", "telescope", "camera", "focuser", "filterwheel")})
    proxy.switch(cfg)
    try:
        assert telescope_state.is_camera_connected and telescope_state.is_telescope_connected
        assert proxy.camera_name == indi_server["camera"]
    finally:
        proxy.close()


def test_corrupt_file_falls_back_to_defaults(tmp_path, monkeypatch):
    path = tmp_path / "driver.json"
    path.write_text("{ pas du json")
    monkeypatch.setattr(driver_config, "DRIVER_PATH", path)
    assert driver_config.load_driver_config() == driver_config.default_driver_config()
