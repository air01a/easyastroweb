"""Retournement au méridien des montures équatoriales allemandes (expérimental).

Ce module décide quand attendre, pointer ou retourner la monture, et contrôle qu'elle
a bien changé de côté. Il ne commande rien : c'est le scheduler qui agit.
Les angles horaires sont en minutes, négatifs avant le méridien, positifs après.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from enum import Enum
from typing import Optional, Set, Tuple

from utils.calcul import j2000_to_date
from utils.logger import logger

DEFAULT_DELAY = 5      # minutes après le méridien avant de repointer
MAX_DELAY = 60
RETRY_DELAY = 5.0      # minutes entre deux essais ratés
MAX_FAILURES = 3
READOUT_MARGIN = 0.5   # minutes ajoutées à une pose (lecture et transfert)
POINTING_MARGIN = 3.0  # minutes ajoutées à un pointage (recentrages compris)
FOCUS_MARGIN = 15.0    # minutes pour un autofocus complet
ROTATION_TOLERANCE = 20.0  # degrés autour de 180


class Action(Enum):
    WAIT = "wait"
    POINT = "point"
    CAPTURE = "capture"
    FLIP = "flip"


def hour_angle(ra: float, dec: float, longitude: float, when: datetime) -> float:
    """Angle horaire en minutes, dans [-720, 720[, de coordonnées J2000 (RA en heures).

    Temps sidéral moyen par formule : astropy chercherait à télécharger des tables,
    or l'application doit marcher sans Internet. Écart inférieur à 2 s.
    """
    days = when.timestamp() / 86400.0 - 10957.5  # jours depuis J2000.0
    sidereal = 18.697374558 + 24.06570982441908 * days + longitude / 15.0
    ra_of_date, _ = j2000_to_date(ra, dec, when)
    return ((sidereal - ra_of_date + 12.0) % 24.0 - 12.0) * 60.0


def decide(ha: float, pointed_before: Optional[bool], need: float, delay: float) -> Action:
    """Que faire maintenant ? `pointed_before` vaut None si la cible n'est pas encore pointée.

    `need` : minutes à garder avant le méridien. `delay` : attente après le méridien.
    """
    if pointed_before is False:  # déjà du bon côté
        return Action.CAPTURE
    if -need <= ha < delay:
        return Action.WAIT
    if pointed_before is None:
        return Action.POINT
    return Action.FLIP if ha >= delay else Action.CAPTURE


def side_changed(
    side_before: Optional[str], side_after: Optional[str],
    angle_before: Optional[float], angle_after: Optional[float],
) -> Optional[bool]:
    """La monture a-t-elle changé de côté ? None si rien ne permet de le savoir.

    À défaut de côté annoncé par la monture, l'image doit avoir tourné d'environ 180°.
    """
    if side_before and side_after:
        return side_before != side_after
    if angle_before is None or angle_after is None:
        return None
    rotation = (angle_after - angle_before) % 360.0
    return abs(rotation - 180.0) <= ROTATION_TOLERANCE


class MeridianGuard:
    """État de la cible en cours par rapport au méridien."""

    def __init__(self, longitude: float, delay: float = DEFAULT_DELAY):
        self.longitude = longitude
        self.delay = min(max(delay, 0), MAX_DELAY)
        self._abandoned: Set[Tuple[float, float]] = set()
        self.target: Optional[Tuple[float, float]] = None
        self._reset()

    @classmethod
    def from_config(cls, telescope: dict, observatory: dict) -> Optional["MeridianGuard"]:
        """None si la fonction n'est pas active pour ce télescope."""
        if not telescope.get("meridian_flip", False) or telescope.get("altaz", False):
            return None
        return cls(observatory.get("longitude", 0.0), telescope.get("meridian_delay", DEFAULT_DELAY))

    def _reset(self) -> None:
        self.pointed_before: Optional[bool] = None
        self.side: Optional[str] = None
        self.orientation: Optional[float] = None
        self.failures = 0
        self._retry_ha: Optional[float] = None

    def select(self, ra: float, dec: float) -> None:
        """Change de cible ; l'état est gardé entre deux séries de la même cible."""
        if self.target != (ra, dec):
            self.target = (ra, dec)
            self._reset()

    @property
    def abandoned(self) -> bool:
        return self.target in self._abandoned

    def hour_angle(self, when: datetime) -> float:
        return hour_angle(*self.target, self.longitude, when)

    def _resume_ha(self) -> float:
        return self.delay if self._retry_ha is None else max(self.delay, self._retry_ha)

    def action(self, when: datetime, need: float) -> Action:
        return decide(self.hour_angle(when), self.pointed_before, need, self._resume_ha())

    def resume_at(self, when: datetime) -> datetime:
        return when + timedelta(minutes=self._resume_ha() - self.hour_angle(when))

    def record_pointing(self, started: float, ended: float, side: Optional[str], orientation: Optional[float]) -> None:
        """Retient la position de référence, `started` et `ended` étant des angles horaires."""
        self.pointed_before = started < 0
        # Recentrage terminé après le méridien : la monture a pu déjà se retourner.
        reliable = ended < 0
        self.side = side if reliable else None
        if not reliable:
            self.orientation = None
        elif orientation is not None:  # image non résolue : la référence précédente reste bonne
            self.orientation = orientation

    def check_flip(
        self, when: datetime, side: Optional[str], orientation: Optional[float], solved: bool
    ) -> Optional[bool]:
        """Contrôle un retournement : True réussi, False raté, None à refaire (pas d'image résolue)."""
        changed = side_changed(self.side, side, self.orientation, orientation if solved else None)
        if changed is False:
            self.failures += 1
            self._retry_ha = self.hour_angle(when) + RETRY_DELAY
            if self.failures >= MAX_FAILURES:
                self._abandoned.add(self.target)
            return False
        if not solved:
            return None
        if changed is None:
            logger.warning("[MERIDIAN] - Changement de côté invérifiable : ni côté de pilier, ni orientation de référence")
        self.pointed_before = False
        return True
