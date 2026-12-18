"""Ajustement manuel de la monture par flèches, avec arrêt automatique.

Le front renouvelle l'ordre tant que la flèche est maintenue ; si plus rien n'arrive
(onglet fermé, réseau coupé), la monture est arrêtée au bout de `timeout` secondes.
"""
import threading
import time
from typing import Callable, Optional, Tuple

from utils.logger import logger

WATCHDOG_PERIOD = 0.2


class Jog:
    def __init__(self, interface, timeout: float = 1.5, clock: Callable[[], float] = time.monotonic,
                 watchdog: bool = True):
        self.interface = interface
        self.timeout = timeout
        self.clock = clock
        self._lock = threading.Lock()
        self._current: Optional[Tuple[str, int]] = None
        self._deadline = 0.0
        self._watchdog = watchdog
        self._thread: Optional[threading.Thread] = None

    @property
    def moving(self) -> Optional[str]:
        current = self._current
        return current[0] if current else None

    def move(self, direction: str, speed: int) -> bool:
        """Démarre ou renouvelle un déplacement ; False si la monture le refuse."""
        with self._lock:
            if self._current == (direction, speed):
                self._deadline = self.clock() + self.timeout
                return True
            if self._current:
                self.interface.stop_axis()
                self._current = None
            if not self.interface.move_axis(direction, speed):
                return False
            self._current = (direction, speed)
            self._deadline = self.clock() + self.timeout
        self._ensure_watchdog()
        return True

    def stop(self) -> None:
        with self._lock:
            self._stop_locked()

    def check(self) -> None:
        """Arrête le déplacement s'il n'a pas été renouvelé à temps."""
        with self._lock:
            if self._current and self.clock() >= self._deadline:
                logger.warning(f"[JOG] - No renewal for {self.timeout}s, stopping {self._current[0]}")
                self._stop_locked()

    def _stop_locked(self) -> None:
        if not self._current:
            return
        self._current = None
        self.interface.stop_axis()
        # La monture doit continuer à suivre l'objet une fois recadrée.
        self.interface.telescope_set_tracking(0)

    def _ensure_watchdog(self) -> None:
        if not self._watchdog or (self._thread and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._watch, name="jog-watchdog", daemon=True)
        self._thread.start()

    def _watch(self) -> None:
        while self._current:
            time.sleep(WATCHDOG_PERIOD)
            try:
                self.check()
            except Exception as e:  # la boucle ne doit jamais laisser la monture filer
                logger.error(f"[JOG] - Watchdog: {e}")
