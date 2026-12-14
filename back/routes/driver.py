"""Routes de configuration du pilote matériel (simulateur, Alpaca, INDI)."""
import time
from typing import Any, Dict, List

from fastapi import APIRouter, Body, HTTPException

from models.state import telescope_state
from services import driver_config
from services.drivers.indi_client import (
    INTERFACE_CCD,
    INTERFACE_FILTER,
    INTERFACE_FOCUSER,
    INTERFACE_TELESCOPE,
    IndiClient,
)
from services.telescope_interface import DriverBusyError, telescope_interface
from utils.logger import logger

router = APIRouter(prefix="/driver", tags=["driver"])

DEVICE_KEYS = driver_config.DEVICE_KEYS
INTERFACE_BITS = {
    "telescope": INTERFACE_TELESCOPE,
    "camera": INTERFACE_CCD,
    "focuser": INTERFACE_FOCUSER,
    "filterwheel": INTERFACE_FILTER,
}
DISCOVERY_TIMEOUT = 5.0
TEST_TIMEOUT = 3.0


def _validated(payload: Any) -> Dict[str, Any]:
    error = driver_config.validate_driver_config(payload)
    if error:
        raise HTTPException(status_code=400, detail=error)
    return driver_config.normalized(payload)


def _connection_status() -> Dict[str, bool]:
    return {
        "telescope": telescope_state.is_telescope_connected,
        "camera": telescope_state.is_camera_connected,
        "focuser": telescope_state.is_focuser_connected,
        "filterwheel": telescope_state.is_fw_connected,
    }


@router.get("")
def get_driver() -> Dict[str, Any]:
    return driver_config.load_driver_config()


@router.post("")
def set_driver(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Valide, enregistre puis bascule sur le pilote demandé."""
    cfg = _validated(payload)
    # Bascule d'abord : la configuration n'est enregistrée que si le pilote a été appliqué.
    try:
        telescope_interface.switch(cfg)
    except DriverBusyError as e:
        raise HTTPException(status_code=409, detail=f"Changement de pilote impossible : {e}")
    driver_config.save_driver_config(cfg)
    return {"driver": cfg, "connected": _connection_status()}


def _wait_for_devices(client: IndiClient, timeout: float) -> None:
    """Attend que la liste des appareils et leur DRIVER_INFO cessent d'évoluer."""
    deadline = time.monotonic() + timeout
    last, stable_since = None, time.monotonic()
    while time.monotonic() < deadline:
        snapshot = tuple(sorted((d, client.interfaces(d)) for d in client.devices()))
        if snapshot != last:
            last, stable_since = snapshot, time.monotonic()
        elif snapshot and time.monotonic() - stable_since > 0.5:
            return
        time.sleep(0.1)


@router.get("/indi/devices")
def get_indi_devices(host: str, port: int = 7624) -> Dict[str, List[str]]:
    """Appareils déclarés par le serveur INDI, classés par type."""
    client = IndiClient(host, port)
    if not client.connect(timeout=TEST_TIMEOUT):
        raise HTTPException(status_code=502, detail=f"Serveur INDI {host}:{port} injoignable")
    try:
        _wait_for_devices(client, DISCOVERY_TIMEOUT)
        found: Dict[str, List[str]] = {k: [] for k in DEVICE_KEYS}
        for device in sorted(client.devices()):
            bits = client.interfaces(device)
            for key, bit in INTERFACE_BITS.items():
                if bits & bit:
                    found[key].append(device)
        return found
    finally:
        client.disconnect()


def _test_alpaca(cfg: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    from services.drivers import alpaca_client as ac

    host, port = cfg["alpaca"]["host"], cfg["alpaca"]["port"]
    clients = {
        "telescope": ac.ASCOMAlpacaTelescopeClient(host, port, 0),
        "camera": ac.ASCOMAlpacaCameraClient(host, port, 0),
        "focuser": ac.ASCOMAlpacaFocuserClient(host, port),
        "filterwheel": ac.ASCOMAlpacaFilterWheelClient(host, port),
    }
    result = {}
    for key, client in clients.items():
        client.client.timeout = TEST_TIMEOUT
        try:
            client.connect()
            result[key] = {"name": client.get_name(), "connected": True, "error": ""}
        except Exception as e:
            result[key] = {"name": "", "connected": False, "error": str(e) or type(e).__name__}
        finally:
            client.client.close()
    return result


def _test_indi(cfg: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    indi = cfg["indi"]
    client = IndiClient(indi["host"], indi["port"])
    if not client.connect(timeout=TEST_TIMEOUT):
        error = f"Serveur INDI {indi['host']}:{indi['port']} injoignable"
        return {k: {"name": indi[k], "connected": False, "error": error} for k in DEVICE_KEYS}
    result = {}
    try:
        for key in DEVICE_KEYS:
            name = indi[key]
            if not name:
                result[key] = {"name": "", "connected": False, "error": "Aucun appareil choisi"}
                continue
            ok = client.connect_device(name, timeout=DISCOVERY_TIMEOUT)
            messages = [] if ok else client.device_messages(name)
            error = "" if ok else (messages[-1] if messages else "Appareil introuvable ou refusé")
            result[key] = {"name": name, "connected": ok, "error": error}
    finally:
        client.disconnect()
    return result


@router.post("/test")
def test_driver(payload: Dict[str, Any] = Body(...)) -> Dict[str, Dict[str, Any]]:
    """Essaie de connecter chaque appareil avec la configuration fournie (sans l'enregistrer)."""
    cfg = _validated(payload)
    logger.info(f"[DRIVER] - Test de connexion {cfg['driver']}")
    if cfg["driver"] == "simulator":
        return {k: {"name": "Simulator", "connected": True, "error": ""} for k in DEVICE_KEYS}
    if cfg["driver"] == "alpaca":
        return _test_alpaca(cfg)
    return _test_indi(cfg)
