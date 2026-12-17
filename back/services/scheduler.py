from datetime import datetime, timedelta, timezone
import time
from models.observation import StopScheduler, Observation
from models.state import telescope_state
from utils.logger import logger
from services.configurator import CONFIG
from utils.calcul import get_solver, get_slew_error
from utils.plan_time import plan_midnight, start_datetime
from pathlib import Path
#from imageprocessing.stacker.fitsstacker import Config, LiveStacker
from imageprocessing.fitsprocessor import FitsImageManager
from imageprocessing.astrofilters import AstroFilters
from services.dark_manager import DarkManager
from ws.websocket_manager import ws_manager
from services.history_manager import HistoryManager
from models.basic_automate import BasicAutomate
from numpy import uint16
from imageprocessing.stacker.fitsstacker_seiza import create_stacker
from models.constants import AUTOMATE_STEP
from services import night_watch
from services.night_watch import NightLog, SeriesMonitor
from services.meridian import Action, FOCUS_MARGIN, MeridianGuard, POINTING_MARGIN, READOUT_MARGIN

STACKER_TIMEOUT = 60  # secondes laissées à l'empileur pour juger les dernières poses d'une série


class Scheduler(BasicAutomate):
    def __init__(self, telescope_interface):
        super().__init__(telescope_interface, name="SCHEDULER")
        
        self.fit_path = Path(CONFIG['global'].get("fits_storage_dir")).resolve()
        self.fit_path.mkdir(parents=True, exist_ok=True)
        self.fits_manager=FitsImageManager(True, True)
        self.astro_filters=AstroFilters()
        self.dark_config = Path(CONFIG['global'].get("dark_directory")) / Path("config.json")
        self.history = HistoryManager()
        self.captures_done=0
        self.has_to_slew = False
        self.night = NightLog()
        self.monitor = None   # SeriesMonitor de la série en cours
        self.sunrise = None   # fin de nuit, None si le Soleil ne se lève pas
        self.cooling = False
        self.meridian = None  # MeridianGuard si le retournement est actif
    """
    def _on_image_stack(self, path: Path):
        try:
            image = self.fits_manager.open_fits(f"{path}")
            #image.data  = self.astro_filters.denoise_gaussian(self.astro_filters.replace_lowest_percent_by_zero(self.astro_filters.auto_stretch(image.data, 0.20, algo=1, shadow_clip=0),85))
            #self.fits_manager.save_as_image(image, output_filename=f"{path}".replace(".fit",".jpg"))
            telescope_state.last_stacked_picture = image.data
            self.history.update_obs_image(None, path)
            ws_manager.broadcast_sync(ws_manager.format_message("SCHEDULER","NEWIMAGE"))
        except Exception as ex: 
            logger.error("[SCHEDULER] - Error while transforming siril new image")
            import traceback

            tb = traceback.extract_tb(ex.__traceback__)
            last_call = tb[-1]  # dernière ligne de la pile
            filename = last_call.filename
            line_number = last_call.lineno
            function_name = last_call.name

            logger.error(f"[FITSSTACKER] - Erreur dans {function_name}() ({filename}:{line_number}): {ex}")
            logger.debug("Traceback complet :\n" + "".join(traceback.format_tb(ex.__traceback__)))
    """

    def _on_image_stack_(self, stacked_image, metadata, path):
        try:
            #image.data  = self.astro_filters.denoise_gaussian(self.astro_filters.replace_lowest_percent_by_zero(self.astro_filters.auto_stretch(image.data, 0.20, algo=1, shadow_clip=0),85))
            #self.fits_manager.save_as_image(image, output_filename=f"{path}".replace(".fit",".jpg"))
            if stacked_image is not None:
                if self.monitor:
                    self.monitor.confirm(metadata.get("last_image_path"))
                telescope_state.last_stacked_picture = stacked_image
                FitsImageManager.save_fits_from_array(
                    (stacked_image*65536).astype(uint16), 
                    Path(path) / Path(f"stacked_image_{self.captures_done:03d}.fits"), 
                    []
                )
                self.history.update_obs_image(None, Path(path) / Path(f"stacked_image_{self.captures_done:03d}.fits"))
                ws_manager.broadcast_sync(ws_manager.format_message("SCHEDULER","NEWIMAGE"))
            else:
                logger.error(f"[SCHEDULER] - Frame not stacked: {metadata.get('error')}")
                if self.monitor:
                    self.monitor.reject(metadata.get("image_path"), "not_aligned")
                    self._publish_night()

        except Exception as ex: 
            logger.error("[SCHEDULER] - Error while transforming siril new image")
            import traceback

            tb = traceback.extract_tb(ex.__traceback__)
            last_call = tb[-1]  # dernière ligne de la pile
            filename = last_call.filename
            line_number = last_call.lineno
            function_name = last_call.name

            logger.error(f"[FITSSTACKER] - Erreur dans {function_name}() ({filename}:{line_number}): {ex}")
            logger.debug("Traceback complet :\n" + "".join(traceback.format_tb(ex.__traceback__)))
    
            last_call = tb[-1]

    def _wait_meridian(self, need: float, next_time) -> bool:
        """Attend, suivi coupé, si le méridien est trop proche. `need` : minutes à garder avant lui.

        False si l'attente est interrompue par un arrêt ou par l'heure de la cible suivante.
        """
        waiting = False
        while self.meridian.action(datetime.now(timezone.utc), need) is Action.WAIT:
            if self._interrupted() or (next_time and datetime.now() >= next_time):
                return False
            if not waiting:
                waiting = True
                resume = self.meridian.resume_at(datetime.now(timezone.utc)).astimezone()
                logger.info(f"[SCHEDULER] - Meridian: waiting until {resume:%H:%M}")
                self.automate_step = AUTOMATE_STEP["IDLE"]
                self.set_status(f"waiting for meridian ({resume:%H:%M})")
                self._stop_tracking()
            time.sleep(1)
        return not self._interrupted()

    def _night_over(self) -> bool:
        return self.sunrise is not None and datetime.now(timezone.utc) >= self.sunrise

    def _interrupted(self) -> bool:
        return self._stop_requested or self._night_over()

    def _wait_until(self, when: datetime) -> bool:
        """Attend une heure locale. False si l'attente est coupée par un arrêt ou le lever du soleil."""
        while (remaining := (when - datetime.now()).total_seconds()) > 0:
            if self._interrupted():
                return False
            time.sleep(min(1, remaining))
        return not self._interrupted()

    def _publish_night(self):
        ws_manager.broadcast_sync(ws_manager.format_message("SCHEDULER", "NIGHT"))

    def _incident(self, code: str, target: str = "", reason: str = None):
        self.night.incident(code, target, reason)
        self._publish_night()

    def _pause(self, next_time):
        """Cible introuvable ou poses inutilisables : laisse passer les nuages, suivi coupé, avant un nouvel essai."""
        resume = datetime.now() + timedelta(minutes=night_watch.RETRY_MINUTES)
        if next_time:
            resume = min(resume, next_time)
        self.automate_step = AUTOMATE_STEP["IDLE"]
        self.set_status(f"paused, retry at {resume:%H:%M}")
        self._stop_tracking()
        self._wait_until(resume)

    def _stop_tracking(self):
        if not self.telescope_interface.telescope_stop_tracking():
            logger.error("[SCHEDULER] - Unable to stop tracking")

    def _point_target(self, obs: Observation):
        """Pointe la cible, en retournant la monture si le méridien est passé.

        True : pointée. False : pointage échoué. None : la monture n'a pas changé de côté.
        """
        if not self.meridian:
            return self.slew_to_target(obs.ra, obs.dec)

        guard = self.meridian
        now = datetime.now(timezone.utc)
        started = guard.hour_angle(now)
        flipping = guard.action(now, 0) is Action.FLIP
        if flipping:
            logger.info(f"[SCHEDULER] - Meridian flip of {obs.object}")
            self.set_status("meridian flip")
        # Le suivi a pu être coupé, et une monture ASCOM refuse alors tout pointage.
        success = self.slew_to_target(obs.ra, obs.dec)
        if self._stop_requested:
            return False
        now = datetime.now(timezone.utc)
        side = self.telescope_interface.get_pier_side()
        if not flipping:
            guard.record_pointing(started, guard.hour_angle(now), side, self.last_orientation)
            return success
        if guard.check_flip(now, side, self.last_orientation, success) is False:
            logger.error(f"[SCHEDULER] - Mount did not change side ({guard.failures} failure(s))")
            self._stop_tracking()
            return None
        return success

    def _execute_plan(self, plan: list[Observation]):
        telescope_state.night_log = self.night
        status = "finished"
        try:
            self._run_plan()
        except Exception as e:
            logger.exception(f"[SCHEDULER] - Plan interrupted by an error: {e}")
            self.night.incident("crash", reason=str(e))
            status = "plan interrupted by an error"
        finally:
            self._secure()
            self.is_running=False
            telescope_state.plan_active=False
            ws_manager.broadcast_sync(ws_manager.format_message("SCHEDULER","REFRESHINFO"))
            self.set_status(status)

    def _secure(self):
        """Fin du plan, quelle qu'en soit la cause : plus rien ne doit bouger ni refroidir."""
        def park():
            if not CONFIG["telescope"].get("park_at_end", False):
                return
            logger.info("[SCHEDULER] - Parking the mount")
            self.set_status("parking")
            if not self.telescope_interface.telescope_park():
                self._incident("park_failed")

        def warm_up():
            if self.cooling:
                logger.info("[SCHEDULER] - Turning off cooler")
                self.telescope_interface.set_cooler(False)

        for step in (self._stop_tracking, park, warm_up):
            try:
                step()
            except Exception as e:  # une étape ratée ne doit pas empêcher les suivantes
                logger.error(f"[SCHEDULER] - {step.__name__}: {e}")
                if step is park:
                    self.night.incident("park_failed", reason=str(e))

    def _run_plan(self):
        plan = sorted(self.plan, key=lambda obs: obs.start)
        midnight = plan_midnight(plan, datetime.now())
        self.history.add_plan(plan)
        self.is_running=True
        self.meridian = MeridianGuard.from_config(CONFIG["telescope"], CONFIG["observatory"])
        # Premier lever après le départ : un essai lancé en plein jour n'est pas arrêté aussitôt.
        self.sunrise = night_watch.next_sunrise(
            CONFIG["observatory"].get("latitude", 0.0), CONFIG["observatory"].get("longitude", 0.0),
            datetime.now(timezone.utc))

        if CONFIG["telescope"].get("park_at_end", False):
            try:
                self.telescope_interface.telescope_unpark()  # garée à la fin du plan précédent
            except Exception as e:
                logger.error(f"[SCHEDULER] - Unpark: {e}")

        self.cooling = bool(CONFIG.get('camera',{}).get("is_cooled", False))
        temperature, _ = self.set_temperature()

        for i, obs in enumerate(plan):

            if self._stop_requested:
                logger.info("[SCHEDULER] Stop during execution.")
                break

            if self._night_over():
                self._incident("sunrise", obs.object)
                break

            if self.meridian:
                self.meridian.select(obs.ra, obs.dec)
                if self.meridian.abandoned:
                    logger.error(f"[SCHEDULER] - {obs.object} skipped: meridian flip failed earlier")
                    self.history.skip_obs()
                    continue
            
            if self.has_fw:
                logger.info("[SCHEDULER] - Changing filter")
                self.telescope_interface.change_filter(obs.filter)

            start_time = start_datetime(midnight, obs.start)
            if not CONFIG["global"].get("mode_debug", False) and start_time > datetime.now():
                logger.info(f"[SCHEDULER] Waiting until {start_time:%H:%M} for {obs.object}")
                self._stop_tracking()  # sinon la cible précédente serait suivie pendant l'attente
                if not self._wait_until(start_time):
                    if not self._stop_requested:
                        self._incident("sunrise", obs.object)
                    break

            next_time = start_datetime(midnight, plan[i + 1].start) if i + 1 < len(plan) else None
            self._run_series(obs, next_time, temperature)

        logger.info("[SCHEDULER] Execution completed.")

    def _start_stacker(self, dark, directory: Path):
        self.stacker = create_stacker(dark=dark)  # python ou seiza, selon la configuration
        self.stacker.start_live_stacking()
        self.stacker.set_callback(self._on_image_stack_, directory.resolve())

    def _series_done(self, obs: Observation) -> bool:
        """Le nombre de poses est atteint, une fois que l'empileur a jugé les dernières."""
        if self.monitor.accepted < obs.number:
            return False
        deadline = datetime.now() + timedelta(seconds=STACKER_TIMEOUT)
        while not self.stacker.wait_for_completion(timeout=1):
            if self._stop_requested or datetime.now() >= deadline:
                break
        return self.monitor.accepted >= obs.number

    def _run_series(self, obs: Observation, next_time, temperature):
        """Prend les poses d'une série : `obs.number` poses gardées, ou moins si le temps manque."""
        self.captures_done = 0
        dark=DarkManager.choose_dark(self.dark_config, obs.expo, obs.gain, temperature, CONFIG.get('camera',{}).get("id",""))

        logger.info(f"[SCHEDULER] - Using Dark {dark}")
        
        directory = self.fit_path / Path(f"{time.strftime('%Y-%m-%d')}-{obs.object.replace(' ', '_')}")
        directory.mkdir(exist_ok=True)
        stacked_directory = directory / Path("stacked")
        stacked_directory.mkdir(exist_ok=True)

        self.monitor = SeriesMonitor(self.night, obs.object)
        self._start_stacker(dark, stacked_directory)
        self.has_to_slew = True
        self.history.new_obs()
        try:
            self._capture_series(obs, next_time, dark, stacked_directory, directory)
        finally:
            self.stacker.stop_live_stacking()
            self.history.update_obs_image(self.monitor.accepted, None, self.monitor.rejected)
            self.history.close_obs()
            self.history.save_history()
            ws_manager.broadcast_sync(ws_manager.format_message("SCHEDULER","REFRESHINFO"))

    def _capture_series(self, obs: Observation, next_time, dark, stacked_directory: Path, directory: Path):
        focus_pending = CONFIG["telescope"].get("has_focuser", False) and (not telescope_state.is_focused or obs.focus)
        stacked = None  # poses empilées au dernier recentrage dû à des rejets
        useless = False  # ce recentrage n'a rien arrangé
        lost = False  # cible introuvable : un seul incident, quel que soit le nombre d'essais

        while not self._series_done(obs):
            self.automate_step = AUTOMATE_STEP["TEMPERATURE"]

            if self._stop_requested:
                logger.info("[SCHEDULER] Stop requested during capture.")
                break

            if self._night_over():
                self._incident("sunrise", obs.object)
                break

            # Avant tout pointage : une cible introuvable ne doit pas prendre le temps de la suivante.
            if next_time and datetime.now() >= next_time:
                logger.info("[SCHEDULER] Next observation time reached. Skipping remaining captures.")
                break

            reason = None if self.has_to_slew else self.monitor.rejection_to_fix()
            if reason:
                self.has_to_slew = True
                if stacked is not None and self.monitor.stacked <= stacked + 1:
                    # Centrer ne suffit pas (voile, caméra muette) : inutile de bouger sans arrêt.
                    if not useless:
                        useless = True
                        self._incident("still_rejected", obs.object, reason)
                    self._pause(next_time)
                    stacked = self.monitor.stacked
                    continue
                useless = False
                self._incident("recenter", obs.object, reason)
                dropped = self.monitor.drop_reference()
                stacked = self.monitor.stacked
                if dropped:
                    self._incident("new_reference", obs.object)
                    self.stacker.stop_live_stacking()
                    self._start_stacker(dark, stacked_directory)

            if focus_pending and self.has_to_slew:
                if self.meridian and not self._wait_meridian(FOCUS_MARGIN, next_time):
                    continue
                logger.info("[SCHEDULER] - FOCUS process")
                self.set_status("focusing")
                self.get_focus(obs.ra, obs.dec)
                if self._stop_requested:
                    continue
                if self.focus_field_found:
                    telescope_state.is_focused = True
                    focus_pending = False
                else:  # refait au prochain pointage
                    self._incident("focus_no_stars", obs.object)

            if self.meridian:
                need = obs.expo / 60 + (POINTING_MARGIN if self.has_to_slew else READOUT_MARGIN)
                if not self._wait_meridian(need, next_time):
                    continue
                if self.meridian.action(datetime.now(timezone.utc), need) is Action.FLIP:
                    self.has_to_slew = True

            if self.has_to_slew:
                slew_success = self._point_target(obs)
                if slew_success is None:  # retournement raté
                    if self.meridian.abandoned:
                        self._incident("flip_failed", obs.object)
                        self.set_status("meridian flip failed")
                        break
                    continue
                if not slew_success:
                    if not self._stop_requested:
                        logger.error("[SCHEDULER] - Failed to slew to target")
                        if not lost:
                            lost = True
                            self._incident("target_lost", obs.object)
                        self._pause(next_time)
                    continue
                if lost:
                    lost = False
                    self._incident("target_found", obs.object)
                    if focus_pending:
                        continue  # le ciel vient de se dégager : autofocus d'abord, puis nouveau pointage
                self.has_to_slew = False
                self.monitor.recentered()
                continue  # le pointage a pris du temps : heure et méridien sont à revoir

            self.set_status("capturing")
            logger.info(f"[SCHEDULER] Capture {self.monitor.accepted+1}/{obs.number} of {obs.object}")
            image= self.telescope_interface.capture_to_fit(
                exposure=obs.expo,
                gain=obs.gain,
                ra=obs.ra,
                dec=obs.dec,
                filter_name=obs.filter,
                target_name=obs.object,
                path=directory
            )
            self.captures_done += 1
            reason = self.monitor.add(image, night_watch.measure_frame(image) if image else None)
            if reason:
                logger.warning(f"[SCHEDULER] - Frame rejected: {reason}")
            else:
                self.stacker.process_new_image(image)
            self.history.update_obs_image(self.monitor.accepted, None, self.monitor.rejected)
            self._publish_night()


    def request_stop(self): 
        self._request_stop()
        telescope_state.plan_active=False



def main():
    from services.telescope_interface import telescope_interface

    # Exemple d'utilisation
    scheduler = Scheduler(telescope_interface)
    try:
        # Envoi d'un plan d'observation
        plan = [
            Observation(start=15, expo=10, number=100, ra=10.684, dec=41.269, filter='Dual Band', object='Andromeda', focus=False),
            Observation(start=15.6, expo=10, number=30, ra=10.684, dec=41.269, filter='UV', object='Andromeda2',focus=False)
        ]
        scheduler.plan = plan
        scheduler.start()
        print("[SCHEDULER] Plan sent to scheduler.")
        
        # Attendre que le thread se termine ou qu'une interruption se produise
        while scheduler.is_alive():
            try:
                scheduler.join(timeout=1)  # Attendre 1 seconde
            except KeyboardInterrupt:
                print("\n[Main] Keyboard interrupt received. Stopping scheduler...")
                scheduler.request_stop()
                break
        
        # Attendre que le thread se termine proprement
        scheduler.join(timeout=5)
        if scheduler.is_alive():
            print("[Main] Warning: Scheduler thread did not stop within 5 seconds")
        else:
            print("[Main] Scheduler stopped successfully")
            
    except Exception as e:
        print(f"[Main] Error: {e}")
        scheduler.request_stop()
        scheduler.join(timeout=5)


if __name__ == "__main__":
    main()