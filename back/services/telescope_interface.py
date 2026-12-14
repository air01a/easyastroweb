"""Point d'accès unique au matériel.

`telescope_interface` est un mandataire : tous les modules l'importent une fois,
et `switch()` remplace l'implémentation derrière lui (simulateur, Alpaca ou
INDI) sans redémarrer le back.
"""
import threading

from models.state import telescope_state
from services.configurator import CONFIG
from services.driver_config import DriverConfig, load_driver_config
from utils.logger import logger


class DriverBusyError(Exception):
    """Changement de pilote refusé : une observation est en cours."""


def build_interface(cfg: DriverConfig):
    driver = cfg["driver"]
    if driver == "simulator":
        logger.info("[TELESCOPE] - Running in simulator mode")
        from services.interfaces.simulator import SimulatorTelescope

        return SimulatorTelescope()
    if driver == "indi":
        from services.interfaces.indi import IndiTelescope

        indi = cfg["indi"]
        logger.info(f"[TELESCOPE] - INDI driver on {indi['host']}:{indi['port']}")
        return IndiTelescope(indi["host"], indi["port"], {k: indi[k] for k in ("telescope", "camera", "focuser", "filterwheel")})

    from services.drivers import alpaca_client
    from services.interfaces.alpaca import AlpacaTelescope

    alpaca = cfg["alpaca"]
    logger.info(f"[TELESCOPE] - Alpaca driver on {alpaca['host']}:{alpaca['port']}")
    alpaca_client.set_server(alpaca["host"], alpaca["port"])
    return AlpacaTelescope()


def automate_running() -> bool:
    """Vrai si un automate (observation, autofocus, darks) utilise le matériel.

    On regarde les threads eux-mêmes et non plan_active : FocuserAutomate laisse ce
    drapeau à True après un autofocus terminé normalement.
    """
    for worker in (telescope_state.scheduler, telescope_state.dark_processor):
        is_alive = getattr(worker, "is_alive", None)
        if callable(is_alive) and is_alive():
            return True
    return False


class TelescopeProxy:
    def __init__(self, impl):
        object.__setattr__(self, "_impl", impl)
        object.__setattr__(self, "_lock", threading.Lock())

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_impl"), name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, "_impl"), name, value)

    @property
    def implementation(self):
        return object.__getattribute__(self, "_impl")

    def switch(self, cfg: DriverConfig) -> None:
        """Remplace l'implémentation et la connecte. Refusé pendant une observation."""
        with object.__getattribute__(self, "_lock"):
            if automate_running():
                raise DriverBusyError("une observation, un autofocus ou une série de darks est en cours")
            old = object.__getattribute__(self, "_impl")
            close = getattr(old, "close", None)
            if callable(close):
                try:
                    close()
                except Exception as e:
                    logger.error(f"[TELESCOPE] - Error closing previous driver: {e}")
            new = build_interface(cfg)
            object.__setattr__(self, "_impl", new)
            if not CONFIG["global"].get("mode_debug", False):
                new.connect()


telescope_interface = TelescopeProxy(build_interface(load_driver_config()))
if not CONFIG["global"].get("mode_debug", False):
    telescope_interface.connect()
