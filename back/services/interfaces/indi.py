"""Implémentation INDI de TelescopeInterface (monture, caméra, focuser, roue).

Traduit chaque méthode en propriétés standard INDI. Comme AlpacaTelescope,
les erreurs sont journalisées et signalées par False/None, jamais levées.
"""
from __future__ import annotations

import io
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, Optional

import numpy as np
from astropy.io import fits

from models.state import telescope_state
from models.telescope_interface import TelescopeInterface
from services.configurator import CONFIG
from services.drivers.indi_client import IndiClient
from utils.logger import logger

SLEW_TIMEOUT = 300.0
FOCUS_TIMEOUT = 180.0
FILTER_TIMEOUT = 60.0
COMMAND_TIMEOUT = 15.0
# Délai ajouté à la pose pour la lecture et le transfert de l'image.
DOWNLOAD_MARGIN = 120.0

# DriveRates ASCOM (0 sidéral, 1 lunaire, 2 solaire, 3 King) → TELESCOPE_TRACK_MODE.
TRACK_MODES = {0: "TRACK_SIDEREAL", 1: "TRACK_LUNAR", 2: "TRACK_SOLAR", 3: "TRACK_SIDEREAL"}


@dataclass
class CapturedImage:
    """Même forme que ImageData d'Alpaca : data est H×W (ou H×W×C)."""
    width: int
    height: int
    data: np.ndarray
    exposure_duration: float
    timestamp: str


class IndiTelescope(TelescopeInterface):
    def __init__(self, host: str = "localhost", port: int = 7624, devices: Optional[Dict[str, str]] = None):
        super().__init__()
        self.client = IndiClient(host, port)
        devices = devices or {}
        self.telescope = devices.get("telescope") or ""
        self.camera = devices.get("camera") or ""
        self.focuser = devices.get("focuser") or ""
        self.filterwheel = devices.get("filterwheel") or ""

    # ----------------------------------------------------------- utilitaires

    def _ready(self, device: str) -> bool:
        return bool(device) and self.client.is_connected() and bool(
            self.client.get_value(device, "CONNECTION", "CONNECT")
        )

    def _connect_device(self, device: str) -> bool:
        if not device:
            return False
        if not self.client.connect():
            return False
        return self.client.connect_device(device)

    def _require(self, device: str, what: str) -> bool:
        if not self._ready(device):
            logger.error(f"[INDI] - {what} non connecté")
            return False
        return True

    def close(self) -> None:
        self.client.disconnect()

    # ------------------------------------------------------------- connexion

    def connect(self):
        # Une connexion réseau commune à tous les appareils.
        server_ok = self.client.connect()
        telescope_state.is_focuser_connected = server_ok and self.focuser_connect()
        telescope_state.is_camera_connected = server_ok and self.camera_connect()
        telescope_state.is_telescope_connected = server_ok and bool(self.telescope_connect())
        telescope_state.is_fw_connected = server_ok and self.filter_wheel_connect()

        if telescope_state.is_telescope_connected and CONFIG["telescope"].get("has_gps", False):
            logger.info("[TELESCOPE] - Synchronizing location with GPS")
            self.sync_location(
                CONFIG["observatory"].get("latitude", 0.0),
                CONFIG["observatory"].get("longitude", 0.0),
                CONFIG["observatory"].get("altitude", 0.0),
            )

    def camera_connect(self) -> bool:
        if not self._connect_device(self.camera):
            return False
        self.client.enable_blob(self.camera)
        if self.client.wait_property(self.camera, "UPLOAD_MODE", timeout=2) is not None:
            self.client.set_switch(self.camera, "UPLOAD_MODE", ["UPLOAD_CLIENT"])
        self.camera_name = self.camera
        return True

    def focuser_connect(self) -> bool:
        if not self._connect_device(self.focuser):
            return False
        self.focuser_name = self.focuser
        return True

    def telescope_connect(self) -> bool:
        if not self._connect_device(self.telescope):
            return False
        self.mount_name = self.telescope
        return True

    def filter_wheel_connect(self) -> bool:
        if not self._connect_device(self.filterwheel):
            return False
        self.fw_name = self.filterwheel
        return True

    def telescope_disconnect(self):
        if self.telescope and self.client.is_connected():
            self.client.disconnect_device(self.telescope)
        return True

    # --------------------------------------------------------------- monture

    def _goto(self, mode: str, ra: float, dec: float, timeout: float) -> bool:
        if not self._require(self.telescope, "Monture"):
            return False
        try:
            self.client.set_switch(self.telescope, "ON_COORD_SET", [mode])
            self.client.wait_state(self.telescope, "ON_COORD_SET", COMMAND_TIMEOUT)
            self.client.set_number(self.telescope, "EQUATORIAL_EOD_COORD", {"RA": ra, "DEC": dec})
            if mode != "SYNC":
                # Une mise à jour périodique (état Ok, anciennes coordonnées) peut arriver avant
                # que le pilote ne prenne la commande : on attend d'abord le passage en Busy.
                self.client.wait_state(self.telescope, "EQUATORIAL_EOD_COORD", 5.0, accept=("Busy",))
            state = self.client.wait_state(self.telescope, "EQUATORIAL_EOD_COORD", timeout)
            if state not in ("Ok", "Idle"):
                logger.error(f"[TELESCOPE] - {mode} vers {ra}/{dec} : état {state}")
                return False
            return True
        except Exception as e:
            logger.error(f"[TELESCOPE] - Error during {mode}: {e}")
            return False

    def slew_to_target(self, ra: float, dec: float):
        # TRACK : la monture pointe puis suit la cible.
        return self._goto("TRACK", ra, dec, SLEW_TIMEOUT)

    def sync_to_coordinates(self, ra: float, dec: float) -> bool:
        return self._goto("SYNC", ra, dec, COMMAND_TIMEOUT)

    def telescope_unpark(self):
        if not self._require(self.telescope, "Monture"):
            return False
        if self.client.get_property(self.telescope, "TELESCOPE_PARK") is None:
            return True
        self.client.set_switch(self.telescope, "TELESCOPE_PARK", ["UNPARK"])
        return self.client.wait_state(self.telescope, "TELESCOPE_PARK", SLEW_TIMEOUT) != "Alert"

    def telescope_set_tracking(self, rate: int) -> bool:
        if not self._require(self.telescope, "Monture"):
            return False
        try:
            if self.client.get_property(self.telescope, "TELESCOPE_TRACK_MODE") is not None:
                self.client.set_switch(self.telescope, "TELESCOPE_TRACK_MODE", [TRACK_MODES.get(rate, "TRACK_SIDEREAL")])
                self.client.wait_state(self.telescope, "TELESCOPE_TRACK_MODE", COMMAND_TIMEOUT)
            self.client.set_switch(self.telescope, "TELESCOPE_TRACK_STATE", ["TRACK_ON"], ["TRACK_OFF"])
            return self.client.wait_state(self.telescope, "TELESCOPE_TRACK_STATE", COMMAND_TIMEOUT) != "Alert"
        except Exception as e:
            logger.error(f"[TELESCOPE] - Error setting tracking: {e}")
            return False

    def sync_location(self, latitude: float, longitude: float, elevation: float):
        try:
            if CONFIG["telescope"].get("has_gps", False):
                logger.info("[TELESCOPE] - GPS on telescope, no location sync")
                return True
            if not self._require(self.telescope, "Monture"):
                return False
            # INDI attend une longitude Est dans [0, 360[.
            self.client.set_number(
                self.telescope,
                "GEOGRAPHIC_COORD",
                {"LAT": latitude, "LONG": longitude % 360.0, "ELEV": elevation},
            )
            ok = self.client.wait_state(self.telescope, "GEOGRAPHIC_COORD", COMMAND_TIMEOUT) != "Alert"
            logger.info(f"[TELESCOPE] - Location synchronized to lat: {latitude}, lon: {longitude}, elev: {elevation}")
            return ok
        except Exception as e:
            logger.error(f"[TELESCOPE] - Error synchronizing location: {e}")
            return False

    def get_telescope_location(self):
        lat = self.client.get_value(self.telescope, "GEOGRAPHIC_COORD", "LAT")
        lon = self.client.get_value(self.telescope, "GEOGRAPHIC_COORD", "LONG")
        elev = self.client.get_value(self.telescope, "GEOGRAPHIC_COORD", "ELEV")
        if lat is None or lon is None:
            return ""  # la route de statut exige une chaîne
        if lon > 180.0:
            lon -= 360.0
        return f"{round(lat, 6)}°, {round(lon, 6)}°, {round(elev or 0.0, 2)}m"

    def set_utc_date(self, date: str):
        """`date` au format ISO 8601 (celui d'Alpaca), ex. 2026-12-14T21:30:00.000Z."""
        if not self._require(self.telescope, "Monture"):
            return
        parsed = datetime.fromisoformat(date.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        offset = self.client.get_value(self.telescope, "TIME_UTC", "OFFSET") or "0"
        logger.info(f"[TELESCOPE] - Setting date to {date}")
        self.client.set_text(self.telescope, "TIME_UTC", {"UTC": parsed.strftime("%Y-%m-%dT%H:%M:%S"), "OFFSET": offset})

    def get_utc_date(self):
        utc = self.client.get_value(self.telescope, "TIME_UTC", "UTC")
        return f"{utc}Z" if utc else ""

    # ---------------------------------------------------------------- caméra

    def camera_capture(self, expo: float, light: bool = True):
        if not self._require(self.camera, "Caméra"):
            return None
        try:
            if self.client.get_property(self.camera, "CCD_FRAME_TYPE") is not None:
                self.client.set_switch(self.camera, "CCD_FRAME_TYPE", ["FRAME_LIGHT" if light else "FRAME_DARK"])
                self.client.wait_state(self.camera, "CCD_FRAME_TYPE", COMMAND_TIMEOUT)
            since = time.monotonic()
            self.client.set_number(self.camera, "CCD_EXPOSURE", {"CCD_EXPOSURE_VALUE": float(expo)})
            blob = self.client.wait_blob(self.camera, since, timeout=float(expo) + DOWNLOAD_MARGIN)
            if blob is None:
                logger.error(f"[CAMERA] - Pas d'image reçue après {expo + DOWNLOAD_MARGIN:.0f}s")
                return None
            if blob.format != ".fits":
                logger.error(f"[CAMERA] - Format d'image non pris en charge : {blob.format}")
                return None
            with fits.open(io.BytesIO(blob.data)) as hdul:
                data = np.asarray(hdul[0].data)
            if data.ndim == 3 and data.shape[0] in (3, 4):  # plans → H×W×C, comme Alpaca
                data = np.moveaxis(data, 0, -1)
            image = CapturedImage(
                width=int(data.shape[1]),
                height=int(data.shape[0]),
                data=data,
                exposure_duration=float(expo),
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
            telescope_state.last_picture = image.data
            return image
        except Exception as e:
            logger.error(f"[CAMERA] - INDI Error {e}")
            return None

    def set_gain(self, gain: int):
        logger.info(f"[CAMERA] - Setting gain to {gain}")
        return self.set_camera_gain(gain)

    def set_camera_gain(self, gain: int):
        if not self._require(self.camera, "Caméra"):
            return False
        if self.client.get_property(self.camera, "CCD_GAIN") is not None:
            self.client.set_number(self.camera, "CCD_GAIN", {"GAIN": gain})
            return True
        controls = self.client.get_property(self.camera, "CCD_CONTROLS")
        if controls is not None and "Gain" in controls.values:
            self.client.set_number(self.camera, "CCD_CONTROLS", {"Gain": gain})
            return True
        logger.warning("[CAMERA] - Gain non réglable sur cette caméra")
        return False

    def get_ccd_temperature(self) -> int:
        value = self.client.get_value(self.camera, "CCD_TEMPERATURE", "CCD_TEMPERATURE_VALUE")
        return round(value) if value is not None else 0

    def set_ccd_temperature(self, temperature: int) -> bool:
        if not self._require(self.camera, "Caméra"):
            return False
        if self.client.get_property(self.camera, "CCD_TEMPERATURE") is None:
            logger.error("[CAMERA] - Error setting temperature: caméra non refroidie")
            return False
        # La consigne est atteinte progressivement : on n'attend pas (le scheduler surveille).
        self.client.set_number(self.camera, "CCD_TEMPERATURE", {"CCD_TEMPERATURE_VALUE": temperature})
        return True

    def set_cooler(self, cooler: bool) -> bool:
        if not self._require(self.camera, "Caméra"):
            return False
        if self.client.get_property(self.camera, "CCD_COOLER") is None:
            return False
        self.client.set_switch(self.camera, "CCD_COOLER", ["COOLER_ON" if cooler else "COOLER_OFF"])
        return True

    def set_bin_x(self, binx):
        self._set_binning("HOR_BIN", binx)

    def set_bin_y(self, biny):
        self._set_binning("VER_BIN", biny)

    def _set_binning(self, element: str, value) -> None:
        if not self._require(self.camera, "Caméra"):
            return
        try:
            # INDI refuse (Alert) un vecteur incomplet : on renvoie toujours les deux axes.
            current = self.client.get_property(self.camera, "CCD_BINNING")
            values = dict(current.values) if current else {"HOR_BIN": 1, "VER_BIN": 1}
            values[element] = int(value)
            self.client.set_number(self.camera, "CCD_BINNING", values)
            self.client.wait_state(self.camera, "CCD_BINNING", COMMAND_TIMEOUT)
        except Exception as e:
            logger.error(f"[CAMERA] - Binning error {e}")

    def set_fast_read_out(self, fast_read_out) -> bool:
        # Pas de propriété standard INDI ; les pilotes l'exposent sous des noms propres.
        logger.info("[CAMERA] - Lecture rapide non prise en charge par INDI")
        return False

    def get_bayer_pattern(self):
        cfa = self.client.get_value(self.camera, "CCD_CFA", "CFA_TYPE")
        if cfa:
            return cfa, cfa, "BAYER"
        return "MONOCHROME", None, None

    # --------------------------------------------------------------- focuser

    def move_focuser(self, position: int):
        if not self._require(self.focuser, "Focuser"):
            return
        self.client.set_number(self.focuser, "ABS_FOCUS_POSITION", {"FOCUS_ABSOLUTE_POSITION": int(position)})
        state = self.client.wait_state(self.focuser, "ABS_FOCUS_POSITION", FOCUS_TIMEOUT)
        if state == "Alert":
            logger.error(f"[FOCUSER] - Déplacement vers {position} refusé")

    def focuser_get_current_position(self):
        value = self.client.get_value(self.focuser, "ABS_FOCUS_POSITION", "FOCUS_ABSOLUTE_POSITION")
        return int(value) if value is not None else None

    def get_max_focuser_step(self):
        value = self.client.get_value(self.focuser, "FOCUS_MAX", "FOCUS_MAX_VALUE")
        return int(value) if value is not None else None

    def focuser_halt(self):
        if self._require(self.focuser, "Focuser") and self.client.get_property(self.focuser, "FOCUS_ABORT_MOTION"):
            self.client.set_switch(self.focuser, "FOCUS_ABORT_MOTION", ["ABORT"])

    # ------------------------------------------------------------ roue à filtres

    def change_filter(self, filter) -> bool:
        try:
            filters = CONFIG["filterwheel"].get("filters", [])
            index = filters.index(filter)
        except ValueError:
            logger.info(f"[FILTERWHEEL] - Filtre « {filter} » absent de la configuration")
            return False
        if not self._require(self.filterwheel, "Roue à filtres"):
            return False
        logger.info(f"[FILTERWHEEL] - Moving to position {index}")
        # La config est indexée à partir de 0, FILTER_SLOT à partir de 1.
        self.client.set_number(self.filterwheel, "FILTER_SLOT", {"FILTER_SLOT_VALUE": index + 1})
        return self.client.wait_state(self.filterwheel, "FILTER_SLOT", FILTER_TIMEOUT) != "Alert"
