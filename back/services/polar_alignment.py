"""Assistant de mise en station : trois photos pour mesurer l'erreur de l'axe horaire,
puis suivi en direct pendant le réglage des vis (expérimental). Calculs : polar_math."""
from __future__ import annotations

import threading
import time
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np

from models.basic_automate import BasicAutomate
from models.constants import AUTOMATE_STEP
from services import polar_math
from services.configurator import CONFIG
from utils.logger import logger

PHOTO_TRIES = 3
SETTLE_SECONDS = 2.0   # amortissement de la monture après un pointage
MIN_ROTATION = 10.0    # degrés parcourus entre la première et la dernière photo
MAX_ERROR = 600.0      # minutes d'arc : au-delà, la mesure n'est pas crédible
ADJUST_LIMIT = timedelta(minutes=30)  # la monture ne doit pas suivre indéfiniment
DRIFT_PER_ARCMIN = 0.2625  # dérive maximale en secondes d'arc par minute de temps

IDLE: Dict[str, Any] = {
    "state": "idle",     # idle, measuring, adjusting, expired, stopped, error
    "reason": None,      # cause d'une erreur, traduite par le front
    "step": 0,           # photo en cours pendant la mesure (1 à 3)
    "error": None,       # {alt, az, total} en minutes d'arc ; alt > 0 trop haut, az > 0 trop à l'est
    "initial": None,     # erreur totale à la dernière mesure complète
    "drift": None,       # dérive maximale, en secondes d'arc par minute
    "unsolved": 0,       # photos non résolues de suite
    "photos": 0,
    "age": None,         # ancienneté de l'erreur affichée, en secondes
    "southern": False,
}


class PolarFailure(Exception):
    """Mesure impossible ; l'argument est la cause."""


class _Interrupted(Exception):
    """Arrêt demandé."""


class PolarAlignment(BasicAutomate):
    def __init__(self, telescope_interface, exposure: float):
        super().__init__(telescope_interface, name="POLAR")
        self.exposure = exposure
        self.fit_path = Path(CONFIG["global"].get("fits_storage_dir")).resolve()
        self.lat = float(CONFIG["observatory"].get("latitude", 0.0))
        self.lon = float(CONFIG["observatory"].get("longitude", 0.0))
        self._measure = threading.Event()
        self._error_time: Optional[float] = None
        self._state = {**IDLE, "state": "measuring", "southern": self.lat < 0}

    # ------------------------------------------------------------- interface

    def snapshot(self) -> Dict[str, Any]:
        age = None if self._error_time is None else round(time.monotonic() - self._error_time, 1)
        return {**self._state, "age": age}

    def measure_again(self) -> None:
        self._measure.set()

    def request_stop(self) -> None:
        self._stop_requested = True

    # --------------------------------------------------------------- travail

    def _update(self, **values) -> None:
        self._state = {**self._state, **values}  # remplacé d'un bloc : lu par un autre thread

    def _execute_plan(self, plan=None) -> None:
        self.is_running = True
        try:
            try:
                self.telescope_interface.telescope_unpark()
            except Exception as e:  # monture sans parking
                logger.info(f"[POLAR] - Unpark: {e}")
            while not self._stop_requested:
                self._measure.clear()
                axis, reference, when, sky = self._measure_axis()
                if not self._follow_screws(axis, reference, when, sky):
                    return
            raise _Interrupted()
        except _Interrupted:
            self._update(state="stopped")
        except PolarFailure as e:
            logger.error(f"[POLAR] - Measure failed: {e}")
            self._update(state="error", reason=str(e))
        except Exception as e:
            logger.exception(f"[POLAR] - {e}")
            self._update(state="error", reason="unexpected")
        finally:
            self.is_running = False
            self.automate_step = AUTOMATE_STEP["IDLE"]

    def _measure_axis(self) -> Tuple[np.ndarray, np.ndarray, datetime, Tuple[float, float]]:
        self.automate_step = AUTOMATE_STEP["SLEWING"]
        self._error_time = None
        self._update(state="measuring", step=0, error=None, drift=None, unsolved=0)
        positions = polar_math.choose_positions(self.lat, CONFIG["observatory"].get("visibility") or [])
        if positions is None:
            raise PolarFailure("no_position")

        points, sides = [], []
        for step, position in enumerate(positions, start=1):
            self._update(step=step)
            ra, dec = self._point(position)
            sides.append(self.telescope_interface.get_pier_side())
            for _ in range(PHOTO_TRIES):
                photo = self._photo(ra, dec)
                if photo:
                    break
            else:
                raise PolarFailure(self._photo_failure)
            point, when, sky = photo
            points.append(point)

        if None not in sides and len(set(sides)) > 1:
            raise PolarFailure("flipped")
        axis = polar_math.axis_from_points(points, self.lat)
        if axis is None or polar_math.separation(points[0], points[-1]) < MIN_ROTATION:
            raise PolarFailure("not_rotated")
        error = polar_math.axis_error(axis, self.lat)
        if error.total > MAX_ERROR:
            raise PolarFailure("axis_too_far")
        self._publish(axis, initial=round(error.total, 2), state="adjusting")
        logger.info(f"[POLAR] - Axis error {error}")
        return axis, points[-1], when, sky

    def _point(self, position: polar_math.Position) -> Tuple[float, float]:
        """Pointe dans les coordonnées de la monture, à déclinaison constante et sans synchro :
        seul l'axe horaire doit tourner. Renvoie la position approchée en J2000."""
        if self._stop_requested:
            raise _Interrupted()
        now = datetime.now(timezone.utc)
        ra = (polar_math.local_sidereal_hours(self.lon, now) - position.ha / 15.0) % 24.0
        self.telescope_interface.telescope_set_tracking(0)
        if self.telescope_interface.slew_to_mount_coordinates(ra, position.dec) is False:
            raise PolarFailure("slew_failed")
        time.sleep(SETTLE_SECONDS)
        return polar_math.to_j2000(ra, position.dec, now)

    def _photo(self, ra: float, dec: float):
        """Prend et résout une photo : (direction du tube, instant, coordonnées) ou None."""
        if self._stop_requested:
            raise _Interrupted()
        start = datetime.now(timezone.utc)
        gain = CONFIG.get("camera", {}).get("default_gain", 100)
        image = self.telescope_interface.capture_to_fit(self.exposure, ra, dec, "polar", "polar", self.fit_path, gain=gain)
        if self._stop_requested:
            raise _Interrupted()
        self._update(photos=self._state["photos"] + 1)
        self._photo_failure = "camera_failed"
        if image is None:
            return None
        solution = self.solver.resolve(image, ra, dec, CONFIG["global"].get("astap_default_search_radius", 10))
        self._discard(image)
        self._photo_failure = "solve_failed"
        if solution["error"] != 0:
            return None
        when = start + timedelta(seconds=self.exposure / 2)
        sky = (solution["ra"], solution["dec"])
        return polar_math.direction(*sky, when, self.lat, self.lon), when, sky

    @staticmethod
    def _discard(image) -> None:
        for path in (Path(image), Path(image).with_suffix(".wcs"), Path(image).with_suffix(".ini")):
            path.unlink(missing_ok=True)

    def _follow_screws(self, axis, reference, reference_time, sky) -> bool:
        """Suit le réglage jusqu'à une nouvelle mesure (True) ou la limite de temps (False)."""
        self.automate_step = AUTOMATE_STEP["IDLE"]
        end = datetime.now(timezone.utc) + ADJUST_LIMIT
        while not self._measure.is_set():
            if datetime.now(timezone.utc) >= end:
                self.telescope_interface.telescope_stop_tracking()
                self._update(state="expired")
                return False
            photo = self._photo(*sky)
            adjusted = None
            if photo:
                point, when, sky = photo
                adjusted = polar_math.adjusted_axis(axis, reference, reference_time, point, when, self.lat)
            if adjusted is None:
                self._update(unsolved=self._state["unsolved"] + 1)
                time.sleep(0.2)
            else:
                self._publish(adjusted)
        return True

    def _publish(self, axis: np.ndarray, **values) -> None:
        error = polar_math.axis_error(axis, self.lat)
        self._error_time = time.monotonic()
        self._update(
            error={k: round(v, 2) for k, v in asdict(error).items()},
            drift=round(error.total * DRIFT_PER_ARCMIN, 2), unsolved=0, **values,
        )
