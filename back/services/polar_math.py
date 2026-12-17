"""Géométrie de l'alignement polaire.

Repère local : vecteurs unitaires (est, nord, haut). L'axe de la monture est orienté
vers le pôle élevé (nord dans l'hémisphère nord, sud sinon). Aucun téléchargement de
tables : l'application doit marcher sans Internet (UT1 est confondu avec UTC, à moins
d'une seconde près).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import List, Optional, Sequence, Tuple

import erfa
import numpy as np

SIDEREAL_DEG_PER_SECOND = 15.041067 / 3600
TT_MINUS_UTC = 69.184  # secondes
MIN_ALTITUDE = 25.0    # degrés : réfraction et turbulence trop fortes plus bas
MAX_SWEEP = 60.0       # degrés d'angle horaire entre la première et la dernière photo
MIN_SWEEP = 30.0
MIN_SENSITIVITY = 0.3  # déplacement de l'image par degré de vis, dans la direction la moins favorable
UP = np.array([0.0, 0.0, 1.0])


@dataclass(frozen=True)
class AxisError:
    """Erreur en minutes d'arc : alt > 0 trop haut, az > 0 trop à l'est (angle de la base)."""
    alt: float
    az: float
    total: float  # sur le ciel


@dataclass(frozen=True)
class Position:
    ha: float   # angle horaire en degrés, positif à l'ouest
    dec: float  # degrés


def _julian(when: datetime) -> Tuple[float, float]:
    return 2440587.5, when.timestamp() / 86400.0


def _terrestrial(when: datetime) -> Tuple[float, float]:
    base, days = _julian(when)
    return base, days + TT_MINUS_UTC / 86400.0


def local_sidereal_hours(longitude: float, when: datetime) -> float:
    angle = erfa.era00(*_julian(when)) - erfa.eo06a(*_terrestrial(when))
    return (math.degrees(angle) + longitude) / 15.0 % 24.0


def to_j2000(ra: float, dec: float, when: datetime) -> Tuple[float, float]:
    """Coordonnées de la date (RA en heures) vers J2000."""
    tt = _terrestrial(when)
    ra_cirs = math.radians(ra * 15.0) + erfa.eo06a(*tt)
    ra_j2000, dec_j2000, _ = erfa.atic13(ra_cirs, math.radians(dec), *tt)
    return math.degrees(ra_j2000) / 15.0 % 24.0, math.degrees(dec_j2000)


def _from_hour_angle(ha: float, dec: float, lat: float) -> np.ndarray:
    """Angles en radians."""
    return np.array([
        -math.cos(dec) * math.sin(ha),
        math.sin(dec) * math.cos(lat) - math.cos(dec) * math.cos(ha) * math.sin(lat),
        math.sin(dec) * math.sin(lat) + math.cos(dec) * math.cos(ha) * math.cos(lat),
    ])


def _refract(v: np.ndarray) -> np.ndarray:
    """Relève la direction de la réfraction atmosphérique (Saemundsson, 1010 hPa, 10 °C)."""
    altitude = math.degrees(math.asin(np.clip(v[2], -1, 1)))
    if altitude < 0:
        return v
    shift = math.radians(1.02 / math.tan(math.radians(altitude + 10.3 / (altitude + 5.11))) / 60.0)
    horizontal = np.cross(v, UP)
    norm = np.linalg.norm(horizontal)
    return v if norm < 1e-9 else rotate(v, horizontal / norm, max(shift, 0.0))


def direction(ra: float, dec: float, when: datetime, lat: float, lon: float, refraction: bool = True) -> np.ndarray:
    """Direction où pointe le tube qui voit ces coordonnées J2000 (RA en heures)."""
    ra_cirs, dec_cirs, _ = erfa.atci13(math.radians(ra * 15.0), math.radians(dec), 0, 0, 0, 0, *_terrestrial(when))
    ha = erfa.era00(*_julian(when)) + math.radians(lon) - ra_cirs
    v = _from_hour_angle(ha, dec_cirs, math.radians(lat))
    return _refract(v) if refraction else v


def rotate(v: np.ndarray, axis: np.ndarray, angle: float) -> np.ndarray:
    """Rotation de v autour d'un axe unitaire, dans le sens direct (radians)."""
    return (v * math.cos(angle) + np.cross(axis, v) * math.sin(angle)
            + axis * np.dot(axis, v) * (1 - math.cos(angle)))


def separation(a: np.ndarray, b: np.ndarray) -> float:
    """Angle entre deux directions, en degrés."""
    return math.degrees(math.atan2(np.linalg.norm(np.cross(a, b)), np.dot(a, b)))


def _pole(lat: float) -> np.ndarray:
    side = 1.0 if lat >= 0 else -1.0
    return np.array([0.0, side * math.cos(math.radians(lat)), side * math.sin(math.radians(lat))])


def axis_from_points(points: Sequence[np.ndarray], lat: float) -> Optional[np.ndarray]:
    """Axe du cercle passant par trois directions ; None si elles sont confondues."""
    a, b, c = points
    normal = np.cross(b - a, c - b)
    norm = np.linalg.norm(normal)
    if norm < 1e-5:
        return None
    normal = normal / norm
    return normal if np.dot(normal, _pole(lat)) > 0 else -normal


def axis_error(axis: np.ndarray, lat: float) -> AxisError:
    side = 1.0 if lat >= 0 else -1.0
    return AxisError(
        alt=(math.degrees(math.asin(np.clip(axis[2], -1, 1))) - abs(lat)) * 60.0,
        az=math.degrees(math.atan2(axis[0], side * axis[1])) * 60.0,
        total=separation(axis, _pole(lat)) * 60.0,
    )


def _turn_screws(v: np.ndarray, axis: np.ndarray, up: float, east: float, lat: float) -> np.ndarray:
    """Effet des vis sur v : hauteur (vers le haut) puis azimut (vers l'est), en radians."""
    horizontal = np.cross(axis, UP)
    horizontal = horizontal / np.linalg.norm(horizontal)
    return rotate(rotate(v, horizontal, up), UP, -east if lat >= 0 else east)


def _screw_effect(v: np.ndarray, axis: np.ndarray, lat: float, up: float = 0.0, east: float = 0.0) -> np.ndarray:
    """Déplacement de v par radian de chaque vis (matrice 3×2)."""
    step = 1e-5
    here = _turn_screws(v, axis, up, east, lat)
    return np.column_stack([
        (_turn_screws(v, axis, up + step, east, lat) - here) / step,
        (_turn_screws(v, axis, up, east + step, lat) - here) / step,
    ])


def _sensitivity(v: np.ndarray, axis: np.ndarray, lat: float) -> float:
    return float(np.linalg.svd(_screw_effect(v, axis, lat), compute_uv=False)[-1])


def adjusted_axis(
    axis: np.ndarray, reference: np.ndarray, reference_time: datetime,
    seen: np.ndarray, when: datetime, lat: float,
) -> Optional[np.ndarray]:
    """Nouvel axe après réglage des vis, la monture suivant toujours la même position.

    `reference` est la direction du tube à `reference_time`, quand l'axe était `axis`, et
    `seen` celle mesurée à `when`. None si cette position ne permet pas de séparer les vis.
    """
    tracked = math.radians(SIDEREAL_DEG_PER_SECOND * (when - reference_time).total_seconds())
    expected = rotate(reference, axis, -tracked if lat >= 0 else tracked)
    if _sensitivity(expected, axis, lat) < MIN_SENSITIVITY:
        return None
    up = east = 0.0
    for _ in range(10):  # Gauss-Newton : deux vis, une direction
        miss = seen - _turn_screws(expected, axis, up, east, lat)
        change = np.linalg.lstsq(_screw_effect(expected, axis, lat, up, east), miss, rcond=None)[0]
        up, east = up + change[0], east + change[1]
        if np.abs(change).max() < 1e-9:
            break
    return _turn_screws(axis, axis, up, east, lat)


def altaz(position: Position, lat: float) -> Tuple[float, float]:
    v = _from_hour_angle(math.radians(position.ha), math.radians(position.dec), math.radians(lat))
    return math.degrees(math.asin(np.clip(v[2], -1, 1))), math.degrees(math.atan2(v[0], v[1])) % 360.0


def choose_positions(lat: float, mask: Sequence[bool]) -> Optional[List[Position]]:
    """Trois positions de même déclinaison dans le ciel dégagé, de la plus éloignée du
    méridien à la plus proche. `mask` : 36 secteurs d'azimut de 10°, True si dégagé.
    """
    side = 1 if lat >= 0 else -1
    step = 2.5

    def visible(ha: float, dec: float) -> bool:
        altitude, azimuth = altaz(Position(ha, dec), lat)
        return altitude >= MIN_ALTITUDE and (not mask or bool(mask[int(azimuth // 10) % 36]))

    best, best_score = None, -math.inf
    for west in (True, False):
        for dec in range(-20, 61, 5):
            # À l'est, garder 40 min de marge : la monture suit vers le méridien pendant le réglage.
            for near in (5, 15, 25, 35) if west else (10, 20, 30, 40):
                sign = 1 if west else -1
                sweep = -step
                while sweep < MAX_SWEEP and visible(sign * (near + sweep + step), side * dec):
                    sweep += step
                last = Position(sign * near, side * dec)
                if sweep < MIN_SWEEP:
                    continue
                v = _from_hour_angle(math.radians(last.ha), math.radians(last.dec), math.radians(lat))
                if _sensitivity(v, _pole(lat), lat) < MIN_SENSITIVITY:
                    continue
                score = sweep - 0.2 * near - (0 if west else 3) - 0.05 * abs(dec - 20)
                if score > best_score:
                    best_score = score
                    best = [Position(sign * (near + part * sweep), side * dec) for part in (1.0, 0.5, 0.0)]
    return best
