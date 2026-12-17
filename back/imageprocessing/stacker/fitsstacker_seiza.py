"""Empilement en direct avec seiza (bibliothèque Python, moteur Rust).

Même interface que ImageStacker (fitsstacker_python) : start_live_stacking,
process_new_image, set_callback, wait_for_completion, get_processing_status,
stop_live_stacking. La fonction de rappel reçoit l'image empilée linéaire, en float32
dans [0, 1], réduite à `target_width`, comme avec le stacker Python.

Le filtre cosmétique (pixels chauds isolés) est indispensable sans dark : sinon le
recalage s'accroche aux pixels chauds, qui ne bougent pas, au lieu des étoiles. Il
n'est pas exposé par seiza.StackOptions, seulement par les options d'empilement par
session : la pile est donc créée avec SessionStep, puis rouverte avec
LiveStacker.open_context, qui garde le filtre pour les poses suivantes.
"""
from __future__ import annotations

import glob
import queue
import shutil
import threading
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

import numpy as np

from services.configurator import CONFIG
from utils.logger import logger

FULL_SCALE = 65535.0
COSMETIC_SIGMA = 16.0  # valeur par défaut de seiza-stacking : épargne le cœur des étoiles
MAX_DRIFT_FRACTION = 0.4  # la Vespera se recentre par à-coups : dérives mesurées jusqu’à 1160 px (33 %)

_STOP = object()


def _reduce(image: np.ndarray, target_width: int) -> np.ndarray:
    """Moyenne par blocs pour ramener la largeur à environ target_width."""
    factor = image.shape[1] // target_width if target_width > 0 else 1
    if factor < 2:
        return image
    h = (image.shape[0] // factor) * factor
    w = (image.shape[1] // factor) * factor
    shape = (h // factor, factor, w // factor, factor) + image.shape[2:]
    return image[:h, :w].reshape(shape).mean(axis=(1, 3), dtype=np.float32)


def _to_display(image: np.ndarray, target_width: int) -> np.ndarray:
    data = np.asarray(image, dtype=np.float32)
    if np.isnan(data).any():  # bords non couverts par toutes les poses
        fill = np.nanmedian(data, axis=(0, 1)) if data.ndim == 3 else np.nanmedian(data)
        data = np.where(np.isnan(data), np.nan_to_num(fill), data)
    data = _reduce(data, target_width) / FULL_SCALE
    return np.clip(data, 0.0, 1.0).astype(np.float32)


class SeizaImageStacker:
    def __init__(self, dark=None, target_width: int = 800, bin_factor: int = 1):
        self.dark = dark
        self.target_width = target_width
        self.bin_factor = int(bin_factor)
        self.callback: Optional[Callable] = None
        self.path: Optional[Path] = None
        self.images_added = 0
        self.images_processed = 0
        self.total_images = 0
        self.rejected: List[Tuple[str, str]] = []
        self.dispositions: List[Any] = []  # décisions de seiza pour les poses acceptées
        self._stacker = None
        self._queue: "queue.Queue" = queue.Queue()
        self._done = threading.Condition()
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------ interface

    def set_callback(self, callback, path) -> None:
        self.callback = callback
        self.path = Path(path)

    def start_live_stacking(self) -> None:
        if self._thread is not None:
            logger.warning("[SEIZA] - Empilement déjà démarré")
            return
        self._thread = threading.Thread(target=self._worker, name="seiza-stacker", daemon=True)
        self._thread.start()
        logger.info("[SEIZA] - Empilement démarré")

    def process_new_image(self, image_path) -> None:
        if image_path is None:  # capture échouée
            logger.warning("[SEIZA] - Pas d'image à empiler")
            return
        if self._thread is None:
            raise RuntimeError("Process is not started. Call start() first.")
        with self._done:
            self.images_added += 1
        self._queue.put(str(image_path))

    def wait_for_completion(self, timeout: Optional[float] = None) -> bool:
        with self._done:
            return self._done.wait_for(lambda: self.images_processed >= self.images_added, timeout)

    def get_processing_status(self) -> Tuple[int, int]:
        return self.images_processed, self.images_added

    def stop_live_stacking(self) -> None:
        if self._thread is None:
            return
        self._queue.put(_STOP)
        self._thread.join()
        self._thread = None
        if self._stacker is not None and self.path is not None:
            output = str(self.path / "seiza_stack.fits")
            try:
                self._stacker.write_fits(output)  # pile complète, pleine résolution, linéaire
                logger.info(f"[SEIZA] - Pile enregistrée : {output}")
            except Exception as e:
                logger.error(f"[SEIZA] - Enregistrement de la pile impossible : {e}")
        if self.path is not None:
            # Pile de départ et contexte : jusqu'à ~1 Go en pleine résolution, inutiles ensuite.
            shutil.rmtree(self.path / "seiza", ignore_errors=True)
        logger.info("[SEIZA] - Empilement arrêté")

    # ------------------------------------------------------------ travail

    def _worker(self) -> None:
        while True:
            item = self._queue.get()
            if item is _STOP:
                return
            try:
                self._process(item)
            except Exception as e:  # une pose fautive ne doit pas arrêter l'empilement
                logger.error(f"[SEIZA] - {item} : {e}")
                self._emit(None, {"error": str(e), "image_path": item})
            finally:
                with self._done:
                    self.images_processed += 1
                    self._done.notify_all()

    def _calibration(self) -> dict:
        return {"dark": str(self.dark)} if self.dark else {}

    def _options(self) -> dict:
        stack: dict = {
            "cosmetic": {"low_sigma": COSMETIC_SIGMA, "high_sigma": COSMETIC_SIGMA},
            "registration": {"maximum_drift_fraction": MAX_DRIFT_FRACTION},
        }
        if self.bin_factor > 1:
            stack["bin_factor"] = self.bin_factor
            if self.bin_factor in (2, 4):
                stack["demosaic"] = "superpixel"  # débayérise et bine en une passe
        return {"stack": stack, "keep_context": True}

    def _open(self, image_path: str):
        import seiza

        reference = {"image": image_path, "light": image_path}
        session: dict = {"lights": [image_path]}
        calibration = self._calibration()
        if calibration:
            reference["calibration"] = calibration
            session["calibration"] = calibration
        store = (self.path or Path(".")) / "seiza"
        seiza.SessionStep.plan(reference, session, self._options()).run_into(str(store))
        contexts = glob.glob(str(store / "steps" / "**" / "context.seizastack"), recursive=True)
        if not contexts:
            raise RuntimeError("seiza n'a pas enregistré de contexte d'empilement")
        return seiza.LiveStacker.open_context(max(contexts, key=lambda p: Path(p).stat().st_mtime))

    def _process(self, image_path: str) -> None:
        if self._stacker is None:
            try:
                self._stacker = self._open(image_path)
            except Exception as e:
                logger.error(f"[SEIZA] - Référence {image_path} refusée : {e}")
                self._emit(None, {"error": str(e), "image_path": image_path})
                return
            self.total_images = 1
            logger.info(f"[SEIZA] - Référence : {image_path}")
        else:
            self._stacker.add_session_lights([image_path], 0)
            disposition = self._stacker.push_fits(image_path)
            if not disposition.accepted:
                self.rejected.append((image_path, disposition.reason))
                logger.warning(f"[SEIZA] - Pose rejetée {image_path} : {disposition.reason}")
                self._emit(None, {"error": disposition.reason, "image_path": image_path})
                return
            self.dispositions.append(disposition)
            self.total_images += 1
        image = _to_display(self._stacker.snapshot().image, self.target_width)
        self._emit(image, {
            "total_images": self.total_images,
            "last_image_path": image_path,
            "shape": image.shape,
            "rejected": len(self.rejected),
            "image_type": "color" if image.ndim == 3 else "grayscale",
            "channels": image.shape[2] if image.ndim == 3 else 1,
        })

    def _emit(self, image, metadata) -> None:
        if self.callback is None:
            return
        try:
            self.callback(image, metadata, self.path)
        except Exception as e:
            logger.error(f"[SEIZA] - Erreur dans la fonction de rappel : {e}")


def create_stacker(dark=None):
    """Stacker choisi dans la configuration générale (live_stacker : python ou seiza)."""
    target_width = CONFIG["global"].get("live_stacking_image_size", 800)
    if CONFIG["global"].get("live_stacker", "python") == "seiza":
        return SeizaImageStacker(
            dark=dark,
            target_width=target_width,
            bin_factor=CONFIG["global"].get("seiza_stack_bin_factor", 1),
        )
    from imageprocessing.stacker.fitsstacker_python import ImageStacker

    return ImageStacker(sigma_threshold=3.0, max_history=5, dark=dark, target_width=target_width)
