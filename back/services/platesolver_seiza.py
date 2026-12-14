"""Plate-solving avec seiza (bibliothèque Python, moteur Rust), sans programme externe.

Même contrat que PlateSolveAstap.resolve : {'error', 'ra' (heures), 'dec' (degrés),
'orientation' (degrés)} ; error vaut 0 si l'image est résolue, 1 si elle n'a pas pu
être traitée (fichier, catalogue, seiza absent, pas de position), 2 sans solution.
"""
from __future__ import annotations

import threading
from typing import Any, Dict, Optional

import numpy as np
from astropy.io import fits as pyfits

from utils.logger import logger

# Catalogue téléchargé (22 Mo, étoiles Tycho-2) quand aucun n'est configuré.
DEFAULT_DATASET = "stars-lite-tycho2.bin"

_CATALOGS: Dict[str, Any] = {}  # catalogues ouverts, partagés entre les solveurs
_CATALOG_LOCK = threading.Lock()


def _open_catalog(seiza, path: str):
    with _CATALOG_LOCK:
        key = path or DEFAULT_DATASET
        if key not in _CATALOGS:
            if not path:
                logger.info(f"[PLATESOLVE] - Téléchargement du catalogue seiza {DEFAULT_DATASET}")
                path = str(seiza.fetch_catalogs([DEFAULT_DATASET])[DEFAULT_DATASET])
            _CATALOGS[key] = seiza.StarCatalog.open(path)
        return _CATALOGS[key]


def _luminance(path: str):
    """Image 2D float32 prête pour la détection, et son facteur de binning."""
    with pyfits.open(path) as hdul:
        data = np.asarray(hdul[0].data, dtype=np.float32)
        bayer = hdul[0].header.get("BAYERPAT")
    if data.ndim == 3:  # plans (C, H, W) écrits par save_fits_from_array
        return np.ascontiguousarray(data.mean(axis=0, dtype=np.float32)), 1
    if bayer:
        # Mosaïque couleur brute : somme 2×2, chaque pixel réunit une cellule R, G, G, B.
        h, w = (data.shape[0] // 2) * 2, (data.shape[1] // 2) * 2
        binned = data[:h, :w].reshape(h // 2, 2, w // 2, 2).sum(axis=(1, 3), dtype=np.float32)
        return np.ascontiguousarray(binned), 2
    return np.ascontiguousarray(data), 1


class PlateSolveSeiza:
    def __init__(
        self,
        scale_arcsec_px: float,
        catalog: str = "",
        search_radius: float = 10,
        reference_width: Optional[int] = None,
    ):
        self.scale_arcsec_px = scale_arcsec_px  # échelle du capteur, sans binning
        self.catalog = catalog or ""
        self.search_radius = search_radius
        self.reference_width = reference_width  # largeur du capteur, pour déduire le binning caméra

    @staticmethod
    def _return(error: int, ra, dec, orientation=0) -> Dict[str, Any]:
        return {"error": error, "ra": ra, "dec": dec, "orientation": orientation}

    def resolve(self, fits, ra=None, dec=None, radius=0):
        radius = self.search_radius if radius == 0 else radius
        if ra is None or dec is None:
            logger.error("[PLATESOLVE] - seiza : position approchée requise (résolution à l'aveugle non configurée)")
            return self._return(1, ra, dec)
        try:
            import seiza

            catalog = _open_catalog(seiza, self.catalog)
            image, binning = _luminance(str(fits))
        except Exception as e:
            logger.error(f"[PLATESOLVE] - seiza : {e}")
            return self._return(1, ra, dec)

        height, width = image.shape
        scale = self.scale_arcsec_px * binning
        if self.reference_width:
            scale *= self.reference_width / (width * binning)  # binning de la caméra
        try:
            stars = seiza.detect(image)
            solution = seiza.solve(
                stars, catalog, width, height,
                ra=float(ra) * 15.0, dec=float(dec), scale_arcsec_px=scale, radius_deg=float(radius),
            )
        except Exception as e:
            logger.info(f"[PLATESOLVE] - seiza : pas de solution ({e})")
            return self._return(2, ra, dec)

        ra_deg, dec_deg = solution.wcs.pixel_to_world((width - 1) / 2, (height - 1) / 2)
        return self._return(0, (ra_deg % 360.0) / 15.0, dec_deg, solution.rotation_deg)
