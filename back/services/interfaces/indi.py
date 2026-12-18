"""Implémentation INDI de TelescopeInterface (monture, caméra, focuser, roue).

Traduit chaque méthode en propriétés standard INDI. Comme AlpacaTelescope,
les erreurs sont journalisées et signalées par False/None, jamais levées.
"""
from __future__ import annotations

import io
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import numpy as np
from astropy.io import fits

from models.state import telescope_state
from models.telescope_interface import TelescopeInterface, valid_move
from services.configurator import CONFIG
from services.drivers.indi_client import IndiClient, IndiError
from utils.calcul import j2000_to_date
from utils.logger import logger

SLEW_TIMEOUT = 300.0
# Monture déjà sur la cible : délai laissé au pilote pour annoncer un mouvement (Busy).
MOVE_START_TIMEOUT = 5.0
FOCUS_TIMEOUT = 180.0
FILTER_TIMEOUT = 60.0
COMMAND_TIMEOUT = 15.0
# Délai ajouté à la pose pour la lecture et le transfert de l'image.
DOWNLOAD_MARGIN = 120.0
GAIN_PROPERTY_TIMEOUT = 2.0  # caméra sans gain réglable : attente maximale avant d'abandonner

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
        self._blob_socket = None  # connexion sur laquelle enableBLOB a été envoyé

    # ----------------------------------------------------------- utilitaires

    def _ready(self, device: str) -> bool:
        return bool(device) and self.client.is_connected() and bool(
            self.client.get_value(device, "CONNECTION", "CONNECT")
        )

    def _connect_device(self, device: str) -> bool:
        """Connexion au serveur (rétablie si elle a été perdue) puis à l'appareil."""
        if not device:
            return False
        try:
            return self._connect_device_unsafe(device)
        except Exception as e:  # coupure entre deux envois
            logger.error(f"[INDI] - Connexion de {device} : {e}")
            return False

    def _connect_device_unsafe(self, device: str) -> bool:
        if not self.client.connect():
            return False
        if not self.client.connect_device(device):
            return False
        if device == self.camera and self._blob_socket is not self.client._sock:
            # enableBLOB vaut pour une connexion : à renvoyer après chaque reconnexion.
            self.client.enable_blob(self.camera)
            if self.client.wait_property(self.camera, "UPLOAD_MODE", timeout=2) is not None:
                self.client.set_switch(self.camera, "UPLOAD_MODE", ["UPLOAD_CLIENT"])
            self._blob_socket = self.client._sock
        return True

    def _require(self, device: str, what: str) -> bool:
        """Vérifie l'appareil et le reconnecte si le serveur ou le pilote a été redémarré."""
        if self._ready(device) and (device != self.camera or self._blob_socket is self.client._sock):
            return True
        if device and self._connect_device(device):
            logger.info(f"[INDI] - {what} reconnecté")
            return True
        logger.error(f"[INDI] - {what} non connecté")
        return False

    def _command(
        self, device: str, name: str, kind: str, values, timeout: float, until=None, busy_ok: bool = False
    ) -> str:
        """Envoie une nouvelle valeur et attend la réponse du pilote à cette commande.

        Renvoie l'état final (Ok, Idle, Alert), « Timeout », « Disconnected » ou « Error ».
        """
        try:
            if kind == "switch":
                current = self.client.get_property(device, name)
                if current is not None and current.state != "Alert" and all(current.values.get(k) for k in values):
                    # Déjà dans l'état demandé : certains pilotes ne répondent pas à une commande sans effet.
                    return current.state
            since = self.client.mark(device, name)
            if kind == "number":
                self.client.set_number(device, name, values)
            elif kind == "text":
                self.client.set_text(device, name, values)
            else:
                self.client.set_switch(device, name, values)
                if until is None:
                    until = lambda p: all(p.values.get(k) for k in values)  # noqa: E731
            return self.client.wait_update(device, name, since, timeout, until=until, busy_ok=busy_ok)
        except Exception as e:
            logger.error(f"[INDI] - {device} {name} : {e}")
            return "Error"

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
        self._blob_socket = None
        if not self._connect_device(self.camera):
            return False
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

    def _goto(self, mode: str, ra: float, dec: float, timeout: float, j2000: bool = True) -> bool:
        if not self._require(self.telescope, "Monture"):
            return False
        try:
            dev, prop = self.telescope, "EQUATORIAL_EOD_COORD"
            # L'application travaille en J2000 (catalogue, plate-solving), cette propriété
            # attend les coordonnées de la date : jusqu'à 0,4° d'écart en 2026.
            if j2000:
                ra, dec = j2000_to_date(ra, dec)
            self._command(dev, "ON_COORD_SET", "switch", [mode], COMMAND_TIMEOUT)
            if mode == "SYNC":
                state = self._command(dev, prop, "number", {"RA": ra, "DEC": dec}, timeout)
            else:
                # La monture envoie des mises à jour périodiques (état Ok, anciennes
                # coordonnées) : le pointage n'est fini qu'après un passage du pilote en
                # Busy suivi d'un état stable, ou une fois la cible atteinte.
                def near(p) -> bool:
                    d_ra = abs(p.values.get("RA", -99) - ra) % 24.0
                    return min(d_ra, 24.0 - d_ra) < 0.01 and abs(p.values.get("DEC", -999) - dec) < 0.1

                current = self.client.get_property(dev, prop)
                # Recentrage ou retournement au méridien : la position annoncée est déjà
                # la bonne, elle ne dit donc pas si le mouvement a eu lieu.
                on_target = current is not None and near(current)
                since = self.client.mark(dev, prop)
                busy_before = self.client.busy_count(dev, prop)
                self.client.set_number(dev, prop, {"RA": ra, "DEC": dec})
                started = lambda: self.client.busy_count(dev, prop) > busy_before  # noqa: E731
                if on_target:
                    def answered() -> bool:
                        p = self.client.get_property(dev, prop)
                        return started() or (p.gen > since and p.state == "Alert")

                    if not self.client.wait_for(answered, MOVE_START_TIMEOUT):
                        return self.client.is_connected()  # rien à faire, la monture n'a pas bougé
                state = self.client.wait_update(
                    dev, prop, since, timeout, until=lambda p: started() or (near(p) and not on_target)
                )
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

    def slew_to_mount_coordinates(self, ra: float, dec: float):
        return self._goto("TRACK", ra, dec, SLEW_TIMEOUT, j2000=False)

    def sync_to_coordinates(self, ra: float, dec: float) -> bool:
        return self._goto("SYNC", ra, dec, COMMAND_TIMEOUT)

    _MOTION = {
        "north": ("TELESCOPE_MOTION_NS", "MOTION_NORTH", "MOTION_SOUTH"),
        "south": ("TELESCOPE_MOTION_NS", "MOTION_SOUTH", "MOTION_NORTH"),
        "west": ("TELESCOPE_MOTION_WE", "MOTION_WEST", "MOTION_EAST"),
        "east": ("TELESCOPE_MOTION_WE", "MOTION_EAST", "MOTION_WEST"),
    }

    def _slew_rates(self) -> List[Tuple[str, str]]:
        """Crans de TELESCOPE_SLEW_RATE (nom, libellé), du plus lent au plus rapide.

        Le premier cran est la vitesse de guidage (1× sidéral sur le simulateur, mesuré) :
        inutile pour déplacer à la main, il est écarté dès qu'il en reste au moins deux.
        """
        prop = self.client.get_property(self.telescope, "TELESCOPE_SLEW_RATE")
        if prop is None or not prop.values:
            return []
        labels = getattr(prop, "labels", {}) or {}
        rates = [(name, labels.get(name) or name) for name in prop.values]
        return rates[1:] if len(rates) >= 3 else rates

    def move_rates(self) -> List[str]:
        if not self._ready(self.telescope):
            return []
        return [label for _, label in self._slew_rates()]

    def move_axis(self, direction: str, speed: int) -> bool:
        if not self._require(self.telescope, "Monture"):
            return False
        try:
            rates = self._slew_rates()
            if not valid_move(direction, speed, len(rates)):
                return False
            # Sans attendre la réponse : les flèches doivent réagir tout de suite.
            if rates:
                self.client.set_switch(self.telescope, "TELESCOPE_SLEW_RATE", [rates[speed][0]])
            prop, on, off = self._MOTION[direction]
            self.client.set_switch(self.telescope, prop, [on], [off])
            return True
        except Exception as e:
            logger.error(f"[TELESCOPE] - Move {direction}: {e}")
            return False

    def stop_axis(self) -> bool:
        try:
            self.client.set_switch(self.telescope, "TELESCOPE_MOTION_NS", [], ["MOTION_NORTH", "MOTION_SOUTH"])
            self.client.set_switch(self.telescope, "TELESCOPE_MOTION_WE", [], ["MOTION_WEST", "MOTION_EAST"])
            return True
        except Exception as e:
            logger.error(f"[TELESCOPE] - Stop move: {e}")
            return False

    def telescope_park(self) -> bool:
        if not self._require(self.telescope, "Monture"):
            return False
        if self.client.get_property(self.telescope, "TELESCOPE_PARK") is None:
            logger.error("[TELESCOPE] - Parking not supported by this mount")
            return False
        if self.client.get_value(self.telescope, "TELESCOPE_PARK", "PARK"):
            return True
        return self._command(self.telescope, "TELESCOPE_PARK", "switch", ["PARK"], SLEW_TIMEOUT) in ("Ok", "Idle")

    def telescope_unpark(self):
        if not self._require(self.telescope, "Monture"):
            return False
        if self.client.get_property(self.telescope, "TELESCOPE_PARK") is None:
            return True
        if self.client.get_value(self.telescope, "TELESCOPE_PARK", "UNPARK"):
            return True
        return self._command(self.telescope, "TELESCOPE_PARK", "switch", ["UNPARK"], SLEW_TIMEOUT) in ("Ok", "Idle")

    def telescope_set_tracking(self, rate: int) -> bool:
        if not self._require(self.telescope, "Monture"):
            return False
        try:
            if self.client.get_property(self.telescope, "TELESCOPE_TRACK_MODE") is not None:
                mode = TRACK_MODES.get(rate, "TRACK_SIDEREAL")
                self._command(self.telescope, "TELESCOPE_TRACK_MODE", "switch", [mode], COMMAND_TIMEOUT)
            state = self._command(
                self.telescope, "TELESCOPE_TRACK_STATE", "switch", ["TRACK_ON"], COMMAND_TIMEOUT, busy_ok=True
            )
            return state in ("Ok", "Idle", "Busy")
        except Exception as e:
            logger.error(f"[TELESCOPE] - Error setting tracking: {e}")
            return False

    def telescope_stop_tracking(self) -> bool:
        if not self._require(self.telescope, "Monture"):
            return False
        state = self._command(self.telescope, "TELESCOPE_TRACK_STATE", "switch", ["TRACK_OFF"], COMMAND_TIMEOUT)
        return state in ("Ok", "Idle")

    def get_pier_side(self) -> Optional[str]:
        if not self._ready(self.telescope):
            return None
        for element, side in (("PIER_EAST", "east"), ("PIER_WEST", "west")):
            if self.client.get_value(self.telescope, "TELESCOPE_PIER_SIDE", element):
                return side
        return None

    def sync_location(self, latitude: float, longitude: float, elevation: float):
        try:
            if CONFIG["telescope"].get("has_gps", False):
                logger.info("[TELESCOPE] - GPS on telescope, no location sync")
                return True
            if not self._require(self.telescope, "Monture"):
                return False
            # INDI attend une longitude Est dans [0, 360[.
            values = {"LAT": latitude, "LONG": longitude % 360.0, "ELEV": elevation}
            ok = self._command(self.telescope, "GEOGRAPHIC_COORD", "number", values, COMMAND_TIMEOUT) in ("Ok", "Idle")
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

    def _send_scope_info(self) -> None:
        """Donne à la caméra la focale et l'ouverture du télescope configuré.

        Le CCD Simulator en a besoin pour dessiner le champ d'étoiles ; une vraie caméra
        les écrit dans l'en-tête FITS. Envoyé avant chaque pose : le télescope sélectionné
        peut changer sans reconnexion.
        """
        if self.client.get_property(self.camera, "SCOPE_INFO") is None:
            return
        wanted = {
            "FOCAL_LENGTH": float(CONFIG["telescope"].get("focale") or 0),
            "APERTURE": float(CONFIG["telescope"].get("apperture") or 0),
        }
        if wanted["FOCAL_LENGTH"] <= 0:
            return
        if all(self.client.get_value(self.camera, "SCOPE_INFO", k) == v for k, v in wanted.items()):
            return
        self._command(self.camera, "SCOPE_INFO", "number", wanted, COMMAND_TIMEOUT)

    def camera_capture(self, expo: float, light: bool = True):
        if not self._require(self.camera, "Caméra"):
            return None
        try:
            if self.client.get_property(self.camera, "CCD_FRAME_TYPE") is not None:
                frame = "FRAME_LIGHT" if light else "FRAME_DARK"
                if not self.client.get_value(self.camera, "CCD_FRAME_TYPE", frame):
                    self._command(self.camera, "CCD_FRAME_TYPE", "switch", [frame], COMMAND_TIMEOUT)
            self._send_scope_info()
            sent_at = time.monotonic()
            mark = self.client.mark(self.camera, "CCD_EXPOSURE")
            self.client.set_number(self.camera, "CCD_EXPOSURE", {"CCD_EXPOSURE_VALUE": float(expo)})

            def refused() -> bool:
                prop = self.client._props.get(self.camera, {}).get("CCD_EXPOSURE")
                return prop is not None and prop.gen > mark and prop.state == "Alert"

            # L'image de cette pose ne peut pas arriver avant la fin de la pose : une image
            # reçue plus tôt vient d'une pose précédente (arrivée en retard) et est jetée.
            not_before = sent_at + 0.9 * max(float(expo), 0.0)
            blob = self.client.wait_blob(
                self.camera, not_before, timeout=float(expo) + DOWNLOAD_MARGIN, abort=refused
            )
            if blob is None:
                if refused():
                    detail = (self.client.device_messages(self.camera) or ["pose refusée"])[-1]
                    logger.error(f"[CAMERA] - Pose de {expo}s refusée : {detail}")
                else:
                    logger.error(f"[CAMERA] - Pas d'image reçue après {expo + DOWNLOAD_MARGIN:.0f}s")
                    self._abort_exposure()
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

    def _abort_exposure(self) -> None:
        # Sans abandon, l'image de cette pose pourrait arriver pendant la suivante.
        try:
            if self.client.get_property(self.camera, "CCD_ABORT_EXPOSURE") is not None:
                self.client.set_switch(self.camera, "CCD_ABORT_EXPOSURE", ["ABORT"])
        except Exception as e:
            logger.error(f"[CAMERA] - Abandon de la pose impossible : {e}")

    def set_gain(self, gain: int):
        logger.info(f"[CAMERA] - Setting gain to {gain}")
        return self.set_camera_gain(gain)

    def set_camera_gain(self, gain: int):
        if not self._require(self.camera, "Caméra"):
            return False
        # Juste après la connexion, le pilote déclare ses propriétés en plusieurs messages.
        self.client.wait_for(
            lambda: any(self.client._props.get(self.camera, {}).get(n) for n in ("CCD_GAIN", "CCD_CONTROLS")),
            GAIN_PROPERTY_TIMEOUT,
        )
        if self.client.get_property(self.camera, "CCD_GAIN") is not None:
            name, element = "CCD_GAIN", "GAIN"
        else:
            controls = self.client.get_property(self.camera, "CCD_CONTROLS")
            name, element = ("CCD_CONTROLS", "Gain") if controls is not None and "Gain" in controls.values else (None, None)
        if name is not None:
            state = self._command(
                self.camera, name, "number", {element: gain}, COMMAND_TIMEOUT,
                until=lambda p: p.values.get(element) == gain,
            )
            return state in ("Ok", "Idle")
        logger.warning("[CAMERA] - Gain non réglable sur cette caméra")
        return False

    def get_ccd_temperature(self) -> int:
        """Lève IndiError si la température est inconnue, comme Alpaca : le scheduler
        sort alors de sa boucle de refroidissement au lieu d'attendre indéfiniment."""
        value = None
        if self._ready(self.camera):
            value = self.client.get_value(self.camera, "CCD_TEMPERATURE", "CCD_TEMPERATURE_VALUE")
        if value is None:
            raise IndiError("température du capteur indisponible")
        return round(value)

    def set_ccd_temperature(self, temperature: int) -> bool:
        if not self._require(self.camera, "Caméra"):
            return False
        if self.client.get_property(self.camera, "CCD_TEMPERATURE") is None:
            logger.error("[CAMERA] - Error setting temperature: caméra non refroidie")
            return False
        # La consigne est atteinte progressivement : on n'attend pas (le scheduler surveille).
        try:
            self.client.set_number(self.camera, "CCD_TEMPERATURE", {"CCD_TEMPERATURE_VALUE": temperature})
        except Exception as e:
            logger.error(f"[CAMERA] - Error setting temperature: {e}")
            return False
        return True

    def set_cooler(self, cooler: bool) -> bool:
        if not self._require(self.camera, "Caméra"):
            return False
        if self.client.get_property(self.camera, "CCD_COOLER") is None:
            return False
        # Busy = refroidissement en cours : c'est l'état normal une fois le refroidisseur allumé.
        target = ["COOLER_ON" if cooler else "COOLER_OFF"]
        state = self._command(self.camera, "CCD_COOLER", "switch", target, COMMAND_TIMEOUT, busy_ok=True)
        return state in ("Ok", "Idle", "Busy")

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
            if values.get(element) == int(value):
                return
            if element == "HOR_BIN" and values.get("HOR_BIN") == values.get("VER_BIN"):
                # Les appelants règlent X puis Y. Depuis un binning symétrique, X règle les deux
                # axes ensemble, sans étape asymétrique que certains pilotes refusent ; Y ne
                # change alors plus rien (ou corrige Y si l'on veut vraiment un binning asymétrique).
                values = {"HOR_BIN": int(value), "VER_BIN": int(value)}
            else:
                values[element] = int(value)
            self._command(
                self.camera, "CCD_BINNING", "number", values, COMMAND_TIMEOUT,
                until=lambda p: all(p.values.get(k) == v for k, v in values.items()),
            )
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
        target = int(position)
        state = self._command(
            self.focuser, "ABS_FOCUS_POSITION", "number", {"FOCUS_ABSOLUTE_POSITION": target}, FOCUS_TIMEOUT,
            until=lambda p: p.values.get("FOCUS_ABSOLUTE_POSITION") == target,
        )
        if state not in ("Ok", "Idle"):
            logger.error(f"[FOCUSER] - Déplacement vers {position} : {state}")

    def focuser_get_current_position(self):
        value = self.client.get_value(self.focuser, "ABS_FOCUS_POSITION", "FOCUS_ABSOLUTE_POSITION")
        return int(value) if value is not None else None

    def get_max_focuser_step(self):
        value = self.client.get_value(self.focuser, "FOCUS_MAX", "FOCUS_MAX_VALUE")
        return int(value) if value is not None else None

    def focuser_halt(self):
        if self._require(self.focuser, "Focuser") and self.client.get_property(self.focuser, "FOCUS_ABORT_MOTION"):
            try:
                self.client.set_switch(self.focuser, "FOCUS_ABORT_MOTION", ["ABORT"])
            except Exception as e:
                logger.error(f"[FOCUSER] - Arrêt impossible : {e}")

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
        slot = index + 1
        state = self._command(
            self.filterwheel, "FILTER_SLOT", "number", {"FILTER_SLOT_VALUE": slot}, FILTER_TIMEOUT,
            until=lambda p: p.values.get("FILTER_SLOT_VALUE") == slot,
        )
        return state in ("Ok", "Idle")
