import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from models.state import telescope_state
from routes import driver as driver_routes
from services import driver_config
from services.telescope_interface import DriverBusyError, TelescopeProxy


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(driver_config, "DRIVER_PATH", tmp_path / "driver.json")
    switched = []
    # Méthode remplacée sur la classe : poser un attribut sur le mandataire le transmettrait
    # à l'implémentation, et le vrai switch() s'exécuterait.
    monkeypatch.setattr(TelescopeProxy, "switch", lambda self, cfg: switched.append(cfg))
    monkeypatch.setattr(telescope_state, "plan_active", False)
    app = FastAPI()
    app.include_router(driver_routes.router)
    client = TestClient(app)
    client.switched = switched
    return client


def test_get_returns_current_config(api):
    body = api.get("/driver").json()
    assert body["driver"] in ("simulator", "alpaca", "indi")
    assert set(body["indi"]) >= {"host", "port", "telescope", "camera", "focuser", "filterwheel"}


def test_post_saves_and_switches(api):
    cfg = api.get("/driver").json()
    cfg["driver"] = "indi"
    cfg["indi"]["host"] = " pi.local "
    response = api.post("/driver", json=cfg)
    assert response.status_code == 200
    assert response.json()["driver"]["indi"]["host"] == "pi.local"
    assert api.get("/driver").json()["indi"]["host"] == "pi.local"
    assert len(api.switched) == 1 and api.switched[0]["driver"] == "indi"


def test_post_invalid_config_is_400_and_not_saved(api):
    cfg = api.get("/driver").json()
    cfg["indi"]["port"] = 99999
    response = api.post("/driver", json=cfg)
    assert response.status_code == 400
    assert "indi.port" in response.json()["detail"]
    assert api.switched == []
    assert not driver_config.DRIVER_PATH.exists()


def test_post_refused_by_switch_is_409_and_not_saved(api, monkeypatch):
    def busy(self, cfg):
        raise DriverBusyError("une observation est en cours")

    monkeypatch.setattr(TelescopeProxy, "switch", busy)
    cfg = api.get("/driver").json()
    assert api.post("/driver", json=cfg).status_code == 409
    assert not driver_config.DRIVER_PATH.exists()


def test_indi_devices_unreachable_is_502(api):
    response = api.get("/driver/indi/devices", params={"host": "127.0.0.1", "port": 1})
    assert response.status_code == 502


def test_test_simulator_reports_all_connected(api):
    cfg = api.get("/driver").json()
    cfg["driver"] = "simulator"
    body = api.post("/driver/test", json=cfg).json()
    assert all(body[k]["connected"] for k in ("telescope", "camera", "focuser", "filterwheel"))


def test_test_alpaca_unreachable_reports_errors(api):
    cfg = api.get("/driver").json()
    cfg["driver"] = "alpaca"
    cfg["alpaca"] = {"host": "127.0.0.1", "port": 1}
    body = api.post("/driver/test", json=cfg).json()
    assert not any(body[k]["connected"] for k in ("telescope", "camera", "focuser", "filterwheel"))
    assert body["camera"]["error"]


@pytest.mark.indi
def test_indi_devices_lists_simulators_by_type(api, indi_server):
    response = api.get("/driver/indi/devices", params={"host": indi_server["host"], "port": indi_server["port"]})
    assert response.status_code == 200
    body = response.json()
    assert indi_server["telescope"] in body["telescope"]
    assert indi_server["camera"] in body["camera"]
    assert indi_server["focuser"] in body["focuser"]
    assert indi_server["filterwheel"] in body["filterwheel"]
    assert indi_server["focuser"] not in body["camera"]


@pytest.mark.indi
def test_test_indi_reports_per_device(api, indi_server):
    cfg = api.get("/driver").json()
    cfg["driver"] = "indi"
    cfg["indi"] = {k: indi_server[k] for k in ("host", "port", "telescope", "camera", "focuser")}
    cfg["indi"]["filterwheel"] = ""
    body = api.post("/driver/test", json=cfg).json()
    assert body["telescope"]["connected"] and body["camera"]["connected"] and body["focuser"]["connected"]
    assert body["filterwheel"]["connected"] is False


def test_indi_test_reports_the_message_of_the_failing_device(monkeypatch):
    class FakeClient:
        def __init__(self, host, port):
            pass

        def connect(self, timeout):
            return True

        def connect_device(self, name, timeout):
            return name != "Bad Camera"

        def device_messages(self, device):
            return {"Bad Camera": ["port série introuvable"], "Mount": ["autre chose"]}.get(device, [])

        def disconnect(self):
            pass

    monkeypatch.setattr(driver_routes, "IndiClient", FakeClient)
    cfg = {"host": "h", "port": 1, "telescope": "Mount", "camera": "Bad Camera", "focuser": "", "filterwheel": ""}
    result = driver_routes._test_indi({"indi": cfg})
    assert result["camera"]["error"] == "port série introuvable"
    assert result["telescope"]["error"] == ""
