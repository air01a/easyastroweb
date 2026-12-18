"""Outil « Aller à un objet » : recherche dans OpenNGC et pointage hors plan."""
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from models.basic_automate import BasicAutomate
from models.constants import AUTOMATE_STEP
from services.configurator import CONFIG
from utils.logger import logger

# Même dossier que services/skymap.py : starplot y télécharge OpenNGC au premier usage.
ONGC_PATH = Path(__file__).resolve().parent.parent / "starplot-data" / "ongc.0.2.0.parquet"
EXCLUDED_TYPES = {"Dup", "NonEx"}
_QUERY = re.compile(r"^(M|NGC|IC)(\d+)([A-Z]?)$")

_TABLES: Dict[Path, Any] = {}
_LOCK = threading.Lock()


def _table(path: Path):
    """Objets OpenNGC (sans doublons) avec leurs désignations M / NGC / IC, chargés une fois."""
    with _LOCK:
        if path not in _TABLES:
            if not path.exists():
                logger.warning(f"[GOTO] - OpenNGC introuvable : {path}")
                return None
            import pandas as pd

            df = pd.read_parquet(path, columns=["name", "type", "magnitude", "maj_ax", "m", "ra", "dec"])
            df = df[~df["type"].isin(EXCLUDED_TYPES)].copy()
            df["m_num"] = df["m"].fillna("").astype(str).str.lstrip("0")
            parts = df["name"].str.extract(r"^(NGC|IC)0*(\d+)([A-Z]?)")
            df["cat"] = parts[0].fillna("")
            df["num"] = (parts[1].fillna("") + parts[2].fillna(""))
            _TABLES[path] = df
        return _TABLES[path]


def _designations(row) -> List[str]:
    names = []
    if row.m_num:
        names.append(f"M{row.m_num}")
    if row.cat:
        names.append(f"{row.cat} {row.num}")
    return names or [row.name]


def _as_result(row, designation: str) -> Dict[str, Any]:
    magnitude = row.magnitude if row.magnitude == row.magnitude else None  # NaN → None
    size = row.maj_ax if row.maj_ax == row.maj_ax else None
    return {
        "id": designation,
        "name": " / ".join(_designations(row)),
        "type": row.type,
        "ra": float(row.ra) / 15.0,
        "dec": float(row.dec),
        "magnitude": None if magnitude is None else float(magnitude),
        "size": None if size is None else float(size),
    }


def search_objects(query: str, limit: int = 20, path: Path = ONGC_PATH) -> List[Dict[str, Any]]:
    """Objets dont la désignation (M31, NGC 7000, IC 434) commence par la requête.

    La correspondance exacte vient en premier, puis les autres par magnitude croissante.
    """
    match = _QUERY.match(re.sub(r"\s+", "", query or "").upper())
    if not match:
        return []
    table = _table(path)
    if table is None:
        return []
    cat, digits, letter = match.groups()
    wanted = digits.lstrip("0") + letter
    if cat == "M":
        column = table["m_num"]
        found = table[column.str.startswith(wanted)]
    else:
        column = table["num"]
        found = table[(table["cat"] == cat) & column.str.startswith(wanted)]
    found = found.assign(_exact=(found["m_num"] if cat == "M" else found["num"]) != wanted)
    found = found.sort_values(["_exact", "magnitude"], na_position="last").head(limit)
    return [_as_result(row, f"M{row.m_num}" if cat == "M" else f"{cat} {row.num}") for row in found.itertuples()]


IDLE: Dict[str, Any] = {
    "state": "idle",   # idle, slewing, solving, done, failed, stopped, error
    "reason": None,    # cause d'une erreur, traduite par le front
    "target": None,    # {name, ra (heures), dec (degrés)}
    "solve": True,     # centrage par plate-solving
    "attempts": 0,     # essais de pointage + plate-solving
    "error": None,     # écart au dernier essai résolu, en degrés
}

_LOOP_STATES = {"slewing": "slewing", "plate_solving": "solving"}


class GotoAutomate(BasicAutomate):
    """Pointe une cible hors plan, avec ou sans centrage par plate-solving ; le suivi reste actif."""

    def __init__(self, telescope_interface, target: Dict[str, Any], solve: bool):
        super().__init__(telescope_interface, name="GOTO")
        self.target = target
        self.solve = solve
        self.fit_path = Path(CONFIG["global"].get("fits_storage_dir")).resolve()
        self._state = {**IDLE, "state": "slewing", "target": target, "solve": solve}

    def snapshot(self) -> Dict[str, Any]:
        return dict(self._state)

    def request_stop(self) -> None:
        self._stop_requested = True

    def _update(self, **values) -> None:
        self._state = {**self._state, **values}  # remplacé d'un bloc : lu par un autre thread

    def _broadcast(self, status: str, provider: Optional[str] = None, type: str = "STATUS") -> None:
        super().set_status(status, provider, type)

    def set_status(self, status: str, provider: Optional[str] = None, type: str = "STATUS") -> None:
        # Appelé par la boucle de pointage de BasicAutomate à chaque étape.
        if status in _LOOP_STATES:
            self._update(state=_LOOP_STATES[status], attempts=getattr(self, "slew_attempts", 0),
                         error=getattr(self, "last_slew_error", None))
        self._broadcast(status, provider, type)

    def _execute_plan(self, plan=None) -> None:
        self.is_running = True
        ra, dec = self.target["ra"], self.target["dec"]
        logger.info(f"[GOTO] - {self.target.get('name')} ({ra:.4f} h, {dec:.4f}°), plate-solving : {self.solve}")
        try:
            try:
                self.telescope_interface.telescope_unpark()
            except Exception as e:  # monture sans parking
                logger.info(f"[GOTO] - Unpark: {e}")
            if self.solve:
                centered = self.slew_to_target(ra, dec)
                values = {"attempts": self.slew_attempts, "error": self.last_slew_error}
                if self._stop_requested:
                    self._update(state="stopped", **values)
                else:
                    self._update(state="done" if centered else "failed", **values)
            else:
                self.automate_step = AUTOMATE_STEP["SLEWING"]
                self._update(state="slewing")
                self.telescope_interface.telescope_set_tracking(0)  # une monture ASCOM refuse de pointer sans suivi
                try:
                    self.telescope_interface.slew_to_target(ra, dec)
                except Exception as e:
                    logger.error(f"[GOTO] - Slew failed: {e}")
                    self._update(state="error", reason="slew_failed")
                    return
                self.telescope_interface.telescope_set_tracking(0)
                self._update(state="stopped" if self._stop_requested else "done", attempts=1)
        except Exception as e:
            logger.exception(f"[GOTO] - {e}")
            self._update(state="error", reason="unexpected")
        finally:
            self.is_running = False
            self.automate_step = AUTOMATE_STEP["IDLE"]
            self._broadcast(self._state["state"])
