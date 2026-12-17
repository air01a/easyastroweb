"""Surveillance de la nuit : qualité des poses, incidents et lever du soleil.

Ce module juge et retient ; il ne commande rien : c'est le scheduler qui agit.
"""
from __future__ import annotations

import math
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from statistics import median
from typing import List, Optional, Tuple

from utils.logger import logger

MAX_REJECTED = 3       # rejets de suite avant un recentrage
RETRY_MINUTES = 5      # pause après un pointage raté
MIN_STAR_RATIO = 0.3   # part des étoiles habituelles sous laquelle le ciel est jugé couvert
MAX_FWHM_RATIO = 2.0   # étoiles filées ou floues au-delà
MIN_BASELINE = 3       # poses acceptées nécessaires pour établir les valeurs habituelles
SUNRISE_ALTITUDE = -0.833  # degrés : bord supérieur du Soleil, réfraction comprise

Measure = Tuple[int, Optional[float]]


def measure_frame(path) -> Optional[Measure]:
    """Nombre d'étoiles et FWHM médiane (pixels du capteur). None si la mesure est impossible."""
    try:
        import seiza

        from services.platesolver_seiza import _luminance

        image, binning = _luminance(str(path))
        stars = seiza.detect(image)
        # Étoile gaussienne : flux / pic = 2 pi sigma².
        widths = [2.3548 * math.sqrt(s.flux / (2 * math.pi * s.peak)) for s in stars if s.peak > 0 and s.flux > 0]
        fwhm = median(widths) * binning if widths else None
        return len(stars), fwhm if fwhm is not None and math.isfinite(fwhm) else None
    except Exception as e:
        logger.warning(f"[NIGHT] - Frame not measured {path}: {e}")
        return None


def _sun_altitude(latitude: float, longitude: float, when: datetime) -> float:
    """Hauteur du Soleil en degrés (formule approchée, sans téléchargement de tables)."""
    days = when.timestamp() / 86400.0 - 10957.5  # jours depuis J2000.0
    anomaly = math.radians(357.528 + 0.9856003 * days)
    lon = math.radians(280.460 + 0.9856474 * days + 1.915 * math.sin(anomaly) + 0.020 * math.sin(2 * anomaly))
    tilt = math.radians(23.439)
    ra = math.atan2(math.cos(tilt) * math.sin(lon), math.cos(lon))
    dec = math.asin(math.sin(tilt) * math.sin(lon))
    sidereal = math.radians((18.697374558 + 24.06570982441908 * days) * 15.0 + longitude)
    lat = math.radians(latitude)
    return math.degrees(math.asin(
        math.sin(lat) * math.sin(dec) + math.cos(lat) * math.cos(dec) * math.cos(sidereal - ra)))


def next_sunrise(latitude: float, longitude: float, after: datetime) -> Optional[datetime]:
    """Premier lever du Soleil après `after`, à la minute près. None s'il ne se lève pas dans les 24 h."""
    was_up = _sun_altitude(latitude, longitude, after) >= SUNRISE_ALTITUDE
    for minute in range(1, 24 * 60 + 1):
        when = after + timedelta(minutes=minute)
        up = _sun_altitude(latitude, longitude, when) >= SUNRISE_ALTITUDE
        if up and not was_up:
            return when
        was_up = up
    return None


@dataclass
class Frame:
    number: int
    target: str
    time: str
    stars: Optional[int]
    fwhm: Optional[float]
    state: str  # pending (pas encore empilée), accepted, rejected
    reason: Optional[str]


class NightLog:
    """Poses et incidents du plan, lus par l'interface pendant que le plan tourne."""

    def __init__(self):
        self.lock = threading.RLock()
        self.frames: List[Frame] = []
        self.incidents: List[dict] = []

    def incident(self, code: str, target: str = "", reason: Optional[str] = None) -> None:
        logger.warning(f"[NIGHT] - {code} {target} {reason or ''}")
        with self.lock:
            self.incidents.append({"time": _now(), "code": code, "target": target, "reason": reason})

    def to_dict(self) -> dict:
        with self.lock:
            return {"frames": [asdict(f) for f in self.frames], "incidents": list(self.incidents)}


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class SeriesMonitor:
    """Poses d'une série. Le scheduler et l'empileur y écrivent depuis deux threads."""

    def __init__(self, log: NightLog, target: str):
        self.log = log
        self.target = target
        self._frames: List[Tuple[Optional[str], Frame]] = []
        self._since = 0  # première pose après le dernier pointage

    def add(self, path, measure: Optional[Measure]) -> Optional[str]:
        """Juge une nouvelle pose ; renvoie la raison du rejet, ou None."""
        with self.log.lock:
            stars, fwhm = measure or (None, None)
            reason = "capture_failed" if path is None else self._judge(stars, fwhm)
            frame = Frame(len(self.log.frames) + 1, self.target, _now(), stars, fwhm,
                          "rejected" if reason else "pending", reason)
            self.log.frames.append(frame)
            self._frames.append((None if path is None else str(path), frame))
            return reason

    def _judge(self, stars: Optional[int], fwhm: Optional[float]) -> Optional[str]:
        if stars is None:
            return None
        if stars == 0:
            return "no_stars"
        kept = [f for _, f in self._frames[self._since:] if f.state != "rejected"]
        counts = [f.stars for f in kept if f.stars is not None]
        if len(counts) >= MIN_BASELINE and stars < MIN_STAR_RATIO * median(counts):
            return "few_stars"
        widths = [f.fwhm for f in kept if f.fwhm is not None]
        if fwhm is not None and len(widths) >= MIN_BASELINE and fwhm > MAX_FWHM_RATIO * median(widths):
            return "wide_stars"
        return None

    def _set(self, path, state: str, reason: Optional[str] = None) -> None:
        with self.log.lock:
            for known, frame in reversed(self._frames):
                if known == str(path):
                    frame.state, frame.reason = state, reason
                    return

    def confirm(self, path) -> None:
        self._set(path, "accepted")

    def reject(self, path, reason: str) -> None:
        self._set(path, "rejected", reason)

    def _count(self, *states: str) -> int:
        with self.log.lock:
            return sum(f.state in states for _, f in self._frames)

    @property
    def accepted(self) -> int:
        """Poses gardées, y compris celles que l'empileur n'a pas encore traitées."""
        return self._count("accepted", "pending")

    @property
    def stacked(self) -> int:
        """Poses que l'empileur a confirmées."""
        return self._count("accepted")

    @property
    def rejected(self) -> int:
        return self._count("rejected")

    def rejection_to_fix(self) -> Optional[str]:
        """Raison du dernier rejet s'il y en a eu MAX_REJECTED de suite depuis le pointage."""
        with self.log.lock:
            judged = [f for _, f in self._frames[self._since:] if f.state != "pending"]
            last = judged[-MAX_REJECTED:]
            if len(last) == MAX_REJECTED and all(f.state == "rejected" for f in last):
                return last[-1].reason
            return None

    def recentered(self) -> None:
        """La cible est de nouveau centrée : les valeurs habituelles sont à refaire."""
        with self.log.lock:
            self._since = len(self._frames)

    def drop_reference(self) -> bool:
        """True si aucune pose ne s'est alignée sur la première : il faut une autre référence."""
        with self.log.lock:
            stacked = [f for _, f in self._frames if f.state == "accepted"]
            if len(stacked) != 1 or not any(f.reason == "not_aligned" for _, f in self._frames):
                return False
            stacked[0].state, stacked[0].reason = "rejected", "bad_reference"
            return True
