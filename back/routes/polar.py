"""Assistant de mise en station (alignement polaire)."""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, HTTPException

from models.state import telescope_state
from services.configurator import CONFIG
from services.polar_alignment import IDLE, PolarAlignment
from services.telescope_interface import automate_running, telescope_interface

router = APIRouter(prefix="/polar", tags=["polar"])
_assistant: Optional[PolarAlignment] = None


@router.get("")
def get_status() -> Dict[str, Any]:
    return _assistant.snapshot() if _assistant else dict(IDLE)


@router.post("/start")
def start(exposure: float = Body(..., embed=True, ge=0.5, le=30)) -> Dict[str, Any]:
    global _assistant
    if not telescope_state.is_telescope_connected or not telescope_state.is_camera_connected:
        raise HTTPException(status_code=503, detail="Mount or camera not connected")
    if CONFIG["telescope"].get("altaz", False):
        raise HTTPException(status_code=409, detail="AltAz mount")
    if automate_running():
        raise HTTPException(status_code=409, detail="Hardware busy")
    _assistant = PolarAlignment(telescope_interface, exposure)
    telescope_state.scheduler = _assistant
    _assistant.start()
    return _assistant.snapshot()


def _running() -> PolarAlignment:
    if _assistant is None or not _assistant.is_alive():
        raise HTTPException(status_code=409, detail="Assistant not running")
    return _assistant


@router.post("/measure")
def measure() -> Dict[str, Any]:
    assistant = _running()
    assistant.measure_again()
    return assistant.snapshot()


@router.post("/stop")
def stop() -> Dict[str, Any]:
    assistant = _running()
    assistant.request_stop()
    assistant.join(timeout=5)  # une pose ou un pointage en cours se termine d'abord
    return assistant.snapshot()
