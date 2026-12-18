import threading
import time

from utils.logger import logger
from services.configurator import CONFIG
from utils.calcul import get_solver, get_slew_error
from pathlib import Path
from imageprocessing.fitsprocessor import FitsImageManager
from ws.websocket_manager import ws_manager
from models.state import telescope_state

from abc import ABC, abstractmethod
from services.focuser import AutoFocusLib
from services.focus_search import bracket_focus, focus_limits
from models.constants import AUTOMATE_STEP

MAX_REFINE_SWEEPS = 3
MAX_FOCUS_FIELDS = 4  # champs essayés pour trouver assez d'étoiles
MIN_FOCUS_STARS = 10
REFINE_INTERVALS = 8  # positions par balayage d'affinage, moins une
REFINE_WINDOW = REFINE_INTERVALS // 2  # ajustement sur tout le balayage d'affinage


class AutofocusStopped(Exception):
    """Arrêt demandé par l'utilisateur pendant l'autofocus."""


class BasicAutomate(threading.Thread, ABC):
    def __init__(self, telescope_interface, name: str):
        global CONFIG
        super().__init__(daemon=True)
        self.telescope_interface = telescope_interface
        self._stop_requested = False
        self.name = name
        self.solver = get_solver(CONFIG)
        self.has_fw = self.telescope_interface.filter_wheel_connect() if len(CONFIG['filterwheel'].get("filters", []))>1 else False
        self.status = "not_started"
        self.is_running = False
        self.autofocus = AutoFocusLib()
        self.plan = None
        self.automate_step = AUTOMATE_STEP["IDLE"]
        self.focus_field_found = True  # False si le dernier autofocus n'a trouvé aucun champ étoilé
        self.last_orientation = None  # orientation de l'image au dernier pointage réussi, en degrés
        if telescope_state.bin_x!=1:
            telescope_interface.set_bin_x(1)

        if telescope_state.bin_y!=1:
            telescope_interface.set_bin_y(1)


    def set_status(self,status:str, provider:str=None, type="STATUS"):
        if not provider:
            provider = self.name.upper()
        self.status = status
        ws_manager.broadcast_sync(ws_manager.format_message(provider,type,status))

    def run(self):
        logger.info("[SCHEDULER] Started in background thread.")
        self._execute_plan(self.plan)

    def slew_to_target(self, ra: float, dec: float):
        logger.info(f"[{self.name}] - Slewing to {ra}/{dec}")
        self.automate_step = AUTOMATE_STEP["SLEWING"]

        final=False
        retry=0
        self.last_orientation = None
        self.slew_attempts = 0
        self.last_slew_error = None  # écart du dernier essai résolu, en degrés
        self.set_status("slewing")
        self.telescope_interface.telescope_set_tracking(0)  # coupé, une monture ASCOM refuserait de pointer
        while not final and retry < CONFIG['global']['astap_slew_max_retry'] and not self._stop_requested:
            try:
                self.telescope_interface.slew_to_target(ra, dec)
            except Exception as e:
                logger.error(f"[{self.name}] - Error while slewing {e}")
            image:Path = self.telescope_interface.capture_to_fit(3, ra, dec, "ps", "ps",self.fit_path, gain=CONFIG.get('camera',{}).get('default_gain',100))
            logger.info(f"[{self.name}] - Plate Solving")
            self.set_status("plate_solving")
            try:
                solution = self.solver.resolve(image, ra, dec, CONFIG['global'].get("astap_default_search_radius",10))
            except Exception as e:  # pose absente ou illisible : un essai raté, pas la fin du plan
                logger.error(f"[{self.name}] - Plate solving error: {e}")
                solution = {'error': 1}
            if solution['error']==0:

                # La monture apprend où elle pointe réellement ; le pointage suivant corrige l'écart.
                self.telescope_interface.sync_to_coordinates(solution['ra'], solution['dec'])
                error = get_slew_error(ra, dec, solution['ra'], solution['dec'])
                self.last_slew_error = error
                logger.info(f"[{self.name}] - Position error {error}")

                if error<CONFIG['global']['astap_acceptable_error']:
                    logger.info("[{self.name}] - slewing done")
                    final=True
                    self.last_orientation = solution.get('orientation')
            else:
                logger.error(f"[{self.name}] - Error Solving {image}")
             
            retry+=1
            self.slew_attempts = retry
            try:
                if not CONFIG["global"].get("mode_debug", False):
                    for ext in ['.wcs', '.ini']:
                        wcs = image.with_suffix(ext)

                        if wcs.exists():
                            wcs.unlink()
                    if image.exists():
                        image.unlink()
            except:
                pass
        self.telescope_interface.telescope_set_tracking(0)
        return final
    

    def set_temperature(self) -> tuple[int, bool]:
        if CONFIG.get('camera',{}).get("is_cooled", False):
            self.automate_step = AUTOMATE_STEP["TEMPERATURE"]

            temperature = CONFIG.get('camera',{}).get("temperature",0)
            if temperature is not None:
                try:
                    logger.info(f"[{self.name}] - Setting camera temperature to {temperature}°C")
                    self.telescope_interface.set_ccd_temperature(temperature)
                    self.telescope_interface.set_cooler(True)

                    while True:
                        time.sleep(5)
                        current_temp = self.telescope_interface.get_ccd_temperature()
                        self.set_status(f"{self.telescope_interface.get_ccd_temperature()} / {temperature}°C", "SCHEDULER", "TEMPERATURE")
                        if self._stop_requested:
                            logger.info("[{self.name}] Stop during execution.")
                            return None, True
                        if abs(current_temp - temperature) < 1:
                            logger.info(f"[{self.name}] - Camera temperature reached {current_temp}°C")
                            return (temperature, True)
                except Exception as e:
                    logger.error(f"[{self.name}] - Error setting camera temperature: {e}")
                    return None, False
        return None, False


    @abstractmethod
    def _execute_plan(self,  *args, **kwargs):
        pass



    def _request_stop(self): 
        self._stop_requested = True
        logger.info("[Scheduler] Stop requested.")
        self.is_running=False
        self.set_status("stopped")


    def _focus_phase(self, phase: str):
        telescope_state.last_focus[1] = {"phase": phase}
        logger.info(f"[Focuser] - Phase {phase}")

    def _measure_focus(self, position: int, images: int) -> list:
        """Déplace le focuser et mesure la FWHM ; renvoie les mesures (valides ou non)."""
        if self._stop_requested:
            raise AutofocusStopped()
        logger.info(f"[Focuser] - Moving to position {position}")
        self.telescope_interface.move_focuser(position)
        results = []
        for i in range(images):
            if self._stop_requested:
                raise AutofocusStopped()
            logger.info(f"[Focuser] - Taking picture {i}")
            try:
                fit = self.telescope_interface.capture_to_fit(CONFIG['global'].get('focuser_exposition',4),0,0,f"{position}","",Path(CONFIG['global'].get("fits_storage_dir")).resolve(),100)
                # Image d'origine : la conversion en 8 bits (/255) effaçait les étoiles
                # faibles d'un ciel sombre (fond ~5 ADU sur le simulateur).
                image = FitsImageManager.quick_process(fit).data
            except Exception as e:
                logger.error(f"[FOCUS] - Error capturing image {e}")
                continue
            result = self.autofocus.analyze_image(image,position)
            results.append(result)
            self.set_status(f"Focusing at {position}, FWHM : [{result['fwhm']}]", "FOCUSER", "STATUS")
            ws_manager.broadcast_sync(ws_manager.format_message("FOCUSER","NEWIMAGE"))
            if not result['valid']:
                logger.error("[Focuser] - Invalid capture for autofocus")
        if self._stop_requested:
            raise AutofocusStopped()
        return results

    def _sweep_focus(self, positions) -> list:
        images = CONFIG['global'].get('focuser_image_by_position', 1)
        return [m for position in positions for m in self._measure_focus(position, images)]

    def _search_fwhm(self, position: int):
        """Une seule pose par position pendant la recherche, une seconde si aucune étoile."""
        for _ in range(2):
            for m in self._measure_focus(position, 1):
                if m['valid']:
                    return m['fwhm']
        return None

    def _find_best_focus(self, start: int):
        """Balayage configuré, puis recherche et affinage si le point focal n'y est pas encadré."""
        focuser_range = CONFIG['camera'].get('focuser_range', 250)
        focuser_step = CONFIG['camera'].get('focuser_step', 50)
        limits = focus_limits(start, self.telescope_interface.get_max_focuser_step(),
                              CONFIG['camera'].get('focuser_max_travel', 0))

        positions = range(start - focuser_range, start + focuser_range, focuser_step)
        if limits:
            positions = [p for p in positions if limits[0] <= p <= limits[1]]
        self._focus_phase("sweep")
        measurements = self._sweep_focus(positions)

        direction = self.autofocus.unbracketed_direction(measurements)
        if direction is None or limits is None:
            return self.autofocus.calculate_best_focus(measurements)

        self._focus_phase("search")
        points, noise = self.autofocus.summarize_sweep(measurements)
        bracket = bracket_focus(points, self._search_fwhm, direction, 2 * focuser_range, limits, noise)
        final = None
        if bracket:
            self._focus_phase("refine")
            final = self._refine_focus(bracket, limits, focuser_step)
        if final:
            return self.autofocus.calculate_best_focus(final, window=REFINE_WINDOW)

        _, _, details = self.autofocus.calculate_best_focus(publish=False)
        if details.get('reason') == 'flat_curve':
            return self.autofocus.calculate_best_focus()
        return None, None, self.autofocus.publish_search_failure(bracketed=bracket is not None)

    def _refine_focus(self, bracket, limits, focuser_step: int):
        """Balayages de plus en plus serrés ; renvoie les mesures du dernier exploitable.

        S'arrête avant que la courbe redevienne plate : plus près, le bruit l'emporte.
        """
        low, high = bracket
        final = None
        for _ in range(MAX_REFINE_SWEEPS):
            step = max((high - low) // REFINE_INTERVALS, 1)
            measurements = self._sweep_focus(range(low, high + 1, step))
            best, _, _ = self.autofocus.calculate_best_focus(measurements, publish=False, window=REFINE_WINDOW)
            curve = self.autofocus.mean_by_position(measurements)
            if best is None or min(curve, key=curve.get) in (min(curve), max(curve)):
                if final:
                    break
                # Bruit trop fort pour cette largeur : on élargit au lieu d'abandonner.
                margin = (high - low) // 2
                low, high = max(low - margin, limits[0]), min(high + margin, limits[1])
                continue
            final = measurements
            if step <= focuser_step or not self.autofocus.worth_refining(measurements, 2 * step):
                break
            low, high = max(best - 2 * step, limits[0]), min(best + 2 * step, limits[1])
        return final

    def get_focus(self, ra: float, dec: float):
        self.set_status(f"Finding good stars area for focusing", "FOCUSER", "STATUS")
        self.automate_step = AUTOMATE_STEP["FOCUSING"]

        if (ra!=None):
            dec = 70 + CONFIG['observatory'].get("latitude", 50) + dec - 90

            self.telescope_interface.telescope_set_tracking(0)
            self.focus_field_found = False
            for _ in range(MAX_FOCUS_FIELDS):
                if self._stop_requested:
                    return None
                logger.info(f"[Focuser] - Slewing to RA: {ra}, DEC: {dec}")

                self.telescope_interface.slew_to_target(ra, dec)
                image = self.telescope_interface.camera_capture(CONFIG['global'].get("focuser_exposition", 4))
                if image is None:
                    logger.error("[Focuser] - Error capturing image")
                else:
                    stars = self.autofocus.count_stars(image.data)
                    logger.info(f"[Focuser] - Found {stars} stars in the image")
                    if stars >= MIN_FOCUS_STARS:
                        self.focus_field_found = True
                        break
                ra = (ra+2) % 24
            if not self.focus_field_found:
                logger.error("[Focuser] - No field with enough stars")
                self.set_status("Autofocus failed: not enough stars", "FOCUSER", "STATUS")
                return None


        self.set_status(f"Focusing", "FOCUSER", "STATUS")

        current_position = self.telescope_interface.focuser_get_current_position()
        self.autofocus.clear_measurements()  # un plan enchaîne plusieurs autofocus
        telescope_state.last_focus = [self.autofocus.measurements, {}]

        try:
            best_position, best_method, details = self._find_best_focus(current_position)
        except AutofocusStopped:
            logger.info(f"[Focuser] - Autofocus stopped, back to {current_position}")
            self.telescope_interface.move_focuser(current_position)
            return None

        logger.info(f"[Focuser] - Results {best_position}, method={best_method}")
        if best_position is None:
            # Pas de mesure exploitable : on ne déplace pas le focuser au hasard.
            logger.error(f"[Focuser] - Autofocus failed ({details.get('error')}), back to {current_position}")
            self.telescope_interface.move_focuser(current_position)
            self.set_status(f"Autofocus failed: {details.get('error')}", "FOCUSER", "STATUS")
            ws_manager.broadcast_sync(ws_manager.format_message("FOCUSER","NEWIMAGE"))
            return None

        self.telescope_interface.move_focuser(best_position)
        self.set_status(f"Autofocus done: {best_position}", "FOCUSER", "STATUS")
        ws_manager.broadcast_sync(ws_manager.format_message("FOCUSER","NEWIMAGE"))  # le front relit le résultat
        return best_position
