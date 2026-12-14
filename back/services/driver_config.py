"""Configuration du pilote matériel : simulateur, ASCOM Alpaca ou INDI (config/driver.json)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, Optional

from services.configurator import CONFIG
from utils.logger import logger

DRIVER_PATH = Path(__file__).parent.parent.resolve() / "config" / "driver.json"
DRIVERS = ("simulator", "alpaca", "indi")
DEVICE_KEYS = ("telescope", "camera", "focuser", "filterwheel")

DriverConfig = Dict[str, Any]


def default_driver_config() -> DriverConfig:
    return {
        "driver": "simulator" if CONFIG["global"].get("mode_simulator", False) else "alpaca",
        "alpaca": {"host": "localhost", "port": 11111},
        "indi": {"host": "localhost", "port": 7624, **{k: "" for k in DEVICE_KEYS}},
    }


def load_driver_config() -> DriverConfig:
    """Lit config/driver.json ; les clés absentes prennent leur valeur par défaut."""
    cfg = default_driver_config()
    if DRIVER_PATH.exists():
        try:
            with DRIVER_PATH.open("r", encoding="utf-8") as f:
                saved = json.load(f)
            if not isinstance(saved, dict):
                raise ValueError("objet JSON attendu")
        except (OSError, ValueError) as e:
            # Un fichier illisible ne doit pas empêcher le démarrage du back.
            logger.error(f"[DRIVER] - {DRIVER_PATH} illisible, configuration par défaut : {e}")
            return cfg
        if saved.get("driver") in DRIVERS:
            cfg["driver"] = saved["driver"]
        for section in ("alpaca", "indi"):
            if isinstance(saved.get(section), dict):
                cfg[section].update({k: v for k, v in saved[section].items() if k in cfg[section]})
    return cfg


def save_driver_config(cfg: DriverConfig) -> None:
    DRIVER_PATH.parent.mkdir(parents=True, exist_ok=True)
    with DRIVER_PATH.open("w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=4)


def _check_server(section: str, server: Any) -> Optional[str]:
    if not isinstance(server, dict):
        return f"{section}: section manquante"
    host = server.get("host")
    if not isinstance(host, str) or not host.strip():
        return f"{section}.host: hôte obligatoire"
    port = server.get("port")
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        return f"{section}.port: entier entre 1 et 65535 attendu"
    return None


def validate_driver_config(cfg: Any) -> Optional[str]:
    """Message d'erreur, ou None si la configuration est utilisable."""
    if not isinstance(cfg, dict) or cfg.get("driver") not in DRIVERS:
        return f"driver: une valeur parmi {', '.join(DRIVERS)} attendue"
    for section in ("alpaca", "indi"):
        error = _check_server(section, cfg.get(section))
        if error:
            return error
    for key in DEVICE_KEYS:
        if not isinstance(cfg["indi"].get(key, ""), str):
            return f"indi.{key}: nom d'appareil (texte) attendu"
    return None


def normalized(cfg: DriverConfig) -> DriverConfig:
    """Copie limitée aux clés connues (ce qui est enregistré et renvoyé par l'API)."""
    out = default_driver_config()
    out["driver"] = cfg["driver"]
    for section in ("alpaca", "indi"):
        out[section].update({k: copy.deepcopy(v) for k, v in cfg[section].items() if k in out[section]})
    if isinstance(out["indi"]["host"], str):
        out["indi"]["host"] = out["indi"]["host"].strip()
    out["alpaca"]["host"] = out["alpaca"]["host"].strip()
    return out
