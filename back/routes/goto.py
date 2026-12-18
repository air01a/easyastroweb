"""Outil « Aller à un objet » : recherche OpenNGC et pointage hors plan."""
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from models.state import telescope_state
from services import polar_math
from services.configurator import CONFIG
from services.goto import IDLE, GotoAutomate, search_objects
from services.jog import Jog
from services.telescope_interface import automate_running, telescope_interface

router = APIRouter(prefix="/goto", tags=["goto"])
_automate: Optional[GotoAutomate] = None
_jog = Jog(telescope_interface)


class MoveRequest(BaseModel):
    direction: Literal["north", "south", "east", "west"]
    speed: int = Field(0, ge=0, le=20)  # indice dans /goto/move/rates


class GotoRequest(BaseModel):
    name: str = Field("", max_length=100)
    ra: float = Field(..., ge=0, lt=24)      # heures, J2000
    dec: float = Field(..., ge=-90, le=90)   # degrés, J2000
    solve: bool = True


def _real_altitude(ra: float, dec: float) -> float:
    """Altitude actuelle (degrés, réfraction comprise) depuis l'observatoire courant."""
    observatory = CONFIG["observatory"]
    v = polar_math.direction(ra, dec, datetime.now(timezone.utc),
                             float(observatory.get("latitude", 0.0)), float(observatory.get("longitude", 0.0)))
    return math.degrees(math.asin(max(-1.0, min(1.0, float(v[2])))))


altitude = _real_altitude


@router.get("")
def get_status() -> Dict[str, Any]:
    return _automate.snapshot() if _automate else dict(IDLE)


@router.get("/search")
def search(q: str = Query("", max_length=30)) -> List[Dict[str, Any]]:
    return search_objects(q)


@router.post("/start")
def start(request: GotoRequest) -> Dict[str, Any]:
    global _automate
    if not telescope_state.is_telescope_connected:
        raise HTTPException(status_code=503, detail="Mount not connected")
    if request.solve and not telescope_state.is_camera_connected:
        raise HTTPException(status_code=503, detail="Camera not connected")
    if automate_running():
        raise HTTPException(status_code=409, detail="Hardware busy")
    if altitude(request.ra, request.dec) < 0:
        raise HTTPException(status_code=422, detail="below_horizon")
    _jog.stop()  # un ajustement manuel en cours ne doit pas croiser le pointage
    target = {"name": request.name, "ra": request.ra, "dec": request.dec}
    _automate = GotoAutomate(telescope_interface, target, request.solve)
    telescope_state.scheduler = _automate
    _automate.start()
    return _automate.snapshot()


@router.post("/stop")
def stop() -> Dict[str, Any]:
    if _automate is None or not _automate.is_alive():
        raise HTTPException(status_code=409, detail="Goto not running")
    _automate.request_stop()
    _automate.join(timeout=5)  # un pointage ou une pose en cours se termine d'abord
    return _automate.snapshot()


@router.post("/move")
def move(request: MoveRequest) -> Dict[str, Any]:
    """Démarre ou renouvelle un déplacement manuel ; à répéter tant que la flèche est maintenue."""
    if not telescope_state.is_telescope_connected:
        raise HTTPException(status_code=503, detail="Mount not connected")
    if automate_running():
        raise HTTPException(status_code=409, detail="Hardware busy")
    if not _jog.move(request.direction, request.speed):
        raise HTTPException(status_code=502, detail="Mount refused the move")
    return {"moving": _jog.moving}


@router.get("/move/rates")
def move_rates() -> Dict[str, Any]:
    """Vitesses proposées par la monture, de la plus lente à la plus rapide, et celle à présélectionner."""
    try:
        rates = list(_jog.interface.move_rates())
    except Exception:
        rates = []
    return {"rates": rates, "default": max(len(rates) - 1, 0) // 3}


@router.post("/move/stop")
def stop_move() -> Dict[str, Any]:
    _jog.stop()
    return {"moving": None}
