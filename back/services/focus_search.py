"""Recherche du point focal quand le balayage de départ ne l'encadre pas.

Le focuser avance en doublant le pas tant que la FWHM ne remonte pas franchement :
la meilleure position se retrouve encadrée par deux positions nettement moins bonnes.
"""
import math
from typing import Callable, Dict, Optional, Tuple

# FWHM au-dessus de la meilleure pour conclure que le foyer est dépassé. Bruit mesuré sur le
# simulateur : 4,3 % par pose ; à 10 % de marge, jusqu'à 32 % d'échecs simulés, 0 sur 600 à 25 %.
WORSE_MARGIN = 0.25
NOISE_MARGIN = 4  # en écarts-types d'une pose


def focus_limits(start: int, max_position: Optional[int], max_travel: Optional[int]) -> Optional[Tuple[int, int]]:
    """Course autorisée autour du départ ; None si la butée du focuser est inconnue."""
    if not max_position or max_position <= 0:
        return None
    travel = max_travel if max_travel and max_travel > 0 else max_position // 2
    return max(0, start - travel), min(max_position, start + travel)


def bracket_focus(
    points: Dict[int, float],
    measure: Callable[[int], Optional[float]],
    direction: str,
    first_step: int,
    limits: Tuple[int, int],
    noise: float = 0.0,
) -> Optional[Tuple[int, int]]:
    """Encadre la meilleure position, ou None si elle est au bord de la course.

    points : FWHM déjà mesurées par position, complété au fil de la recherche.
    measure : mesure une position ; None si aucune étoile (vu comme très flou).
    direction : 'lower' ou 'higher', sens à explorer en premier.
    noise : écart-type d'une pose (px) ; la remontée doit le dépasser nettement.
    """
    low, high = limits

    def best() -> int:
        return min(points, key=points.get)

    def worse(sign: int) -> list:
        center = best()
        threshold = points[center] + max(points[center] * WORSE_MARGIN, NOISE_MARGIN * noise)
        return [p for p, fwhm in points.items() if (p - center) * sign > 0 and fwhm > threshold]

    def walk(sign: int) -> None:
        step = first_step
        while not worse(sign):
            edge = max(points) if sign > 0 else min(points)
            target = min(max(edge + sign * step, low), high)
            if (target - edge) * sign <= 0:
                return  # butée atteinte
            fwhm = measure(target)
            points[target] = math.inf if fwhm is None else fwhm
            step *= 2

    first = -1 if direction == "lower" else 1
    walk(first)
    walk(-first)
    walk(first)  # la seconde marche a pu déplacer la meilleure position

    center = best()
    if center in (min(points), max(points)):
        return None
    return max(worse(-1), default=min(points)), min(worse(1), default=max(points))
