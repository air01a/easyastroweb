from datetime import datetime, timezone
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
from services.meridian import Action, FOCUS_MARGIN, MeridianGuard, POINTING_MARGIN, READOUT_MARGIN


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
        self.image_error = 0
        self.has_to_slew = False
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
                telescope_state.last_stacked_picture = stacked_image
                FitsImageManager.save_fits_from_array(
                    (stacked_image*65536).astype(uint16), 
                    Path(path) / Path(f"stacked_image_{self.captures_done:03d}.fits"), 
                    []
                )
                self.history.update_obs_image(None, Path(path) / Path(f"stacked_image_{self.captures_done:03d}.fits"))
                ws_manager.broadcast_sync(ws_manager.format_message("SCHEDULER","NEWIMAGE"))
            else:
                logger.error("[SCHEDULER] - Stacked image is None, cannot save.")
                self.image_error += 1
                if self.image_error > 5:
                    self.has_to_slew = True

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
            if self._stop_requested or (next_time and datetime.now() >= next_time):
                return False
            if not waiting:
                waiting = True
                resume = self.meridian.resume_at(datetime.now(timezone.utc)).astimezone()
                logger.info(f"[SCHEDULER] - Meridian: waiting until {resume:%H:%M}")
                self.automate_step = AUTOMATE_STEP["IDLE"]
                self.set_status(f"waiting for meridian ({resume:%H:%M})")
                self._stop_tracking()
            time.sleep(1)
        return not self._stop_requested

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
        self.telescope_interface.telescope_set_tracking(0)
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
        plan = sorted(self.plan, key=lambda obs: obs.start)
        midnight = plan_midnight(plan, datetime.now())
        self.history.add_plan(plan)
        self.is_running=True
        self.meridian = MeridianGuard.from_config(CONFIG["telescope"], CONFIG["observatory"])

        temperature, cooler_on = self.set_temperature()

        for i, obs in enumerate(plan):

            if self._stop_requested:
                logger.info("[SCHEDULER] Stop during execution.")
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
            wait_seconds = (start_time - datetime.now()).total_seconds() if not CONFIG["global"].get("mode_debug", False) else 0


            if wait_seconds > 0:
                logger.info(f"[SCHEDULER] Waiting {wait_seconds:.1f}s for {obs.object}")
                if self.meridian:
                    self._stop_tracking()  # sinon la cible précédente serait suivie au-delà du méridien
                waited = 0
                while waited < wait_seconds:
                    if self._stop_requested:
                        logger.info("[SCHEDULER] Stop requested during wait.")
                        return
                    time.sleep(min(1, wait_seconds - waited))
                    waited += 1

            self.captures_done = 0
            next_time = start_datetime(midnight, plan[i + 1].start) if i + 1 < len(plan) else None

            if (CONFIG["telescope"].get("has_focuser", False) and (not telescope_state.is_focused or obs.focus)
                    and (not self.meridian or self._wait_meridian(FOCUS_MARGIN, next_time))):
                logger.info("[SCHEDULER] - FOCUS process")
                self.set_status("focusing")
                self.get_focus(obs.ra, obs.dec)
                telescope_state.is_focused = True
                        
            dark=DarkManager.choose_dark(self.dark_config, obs.expo, obs.gain, temperature, CONFIG.get('camera',{}).get("id",""))

            logger.info(f"[SCHEDULER] - Using Dark {dark}")
            
            directory = self.fit_path / Path(f"{time.strftime('%Y-%m-%d')}-{obs.object.replace(' ', '_')}")
            directory.mkdir(exist_ok=True)

            self.stacker = create_stacker(dark=dark)  # python ou seiza, selon la configuration
            self.stacker.start_live_stacking()

            stacked_directory = directory / Path("stacked")
            stacked_directory.mkdir(exist_ok=True)
            self.stacker.set_callback(self._on_image_stack_, stacked_directory.resolve())
            self.has_to_slew = True
            self.history.new_obs()


            while self.captures_done < obs.number:
                self.automate_step = AUTOMATE_STEP["TEMPERATURE"]

                if self._stop_requested:
                    logger.info("[SCHEDULER] Stop requested during capture.")
                    break

                if self.meridian:
                    need = obs.expo / 60 + (POINTING_MARGIN if self.has_to_slew else READOUT_MARGIN)
                    if not self._wait_meridian(need, next_time):
                        break
                    if self.meridian.action(datetime.now(timezone.utc), need) is Action.FLIP:
                        self.has_to_slew = True

                if self.has_to_slew:
                    slew_success = self._point_target(obs)
                    if slew_success is None:  # retournement raté
                        if self.meridian.abandoned:
                            self.set_status("meridian flip failed")
                            break
                        continue
                    if not slew_success:
                        logger.error("[SCHEDULER] - Failed to slew to target")
                        self.set_status("Critical error, impossible to slew", "SCHEDULER", "STATUS")
                        if next_time:
                            time.sleep(min(60*5, max(0, (next_time - datetime.now()).total_seconds())))
                        
                        continue
                    self.has_to_slew = False
                    self.image_error = 0
                    if self.meridian:
                        continue  # le pointage a pris du temps : le méridien est peut-être trop proche
                
                self.set_status("capturing")

                if next_time and datetime.now() >= next_time:
                    
                    logger.info(f"[SCHEDULER] Next observation time reached. Skipping remaining captures.")
                    break

                logger.info(f"[SCHEDULER] Capture {self.captures_done+1}/{obs.number} of {obs.object}")
                image= self.telescope_interface.capture_to_fit(
                    exposure=obs.expo,
                    gain=obs.gain,
                    ra=obs.ra,
                    dec=obs.dec,
                    filter_name=obs.filter,
                    target_name=obs.object,
                    path=directory
                )
                self.stacker.process_new_image(image)
                self.captures_done += 1
                self.history.update_obs_image(self.captures_done)
            
            # Update History for plan information


            self.history.close_obs()
            self.history.save_history()
            ws_manager.broadcast_sync(ws_manager.format_message("SCHEDULER","REFRESHINFO"))
            self.stacker.stop_live_stacking()

        logger.info("[SCHEDULER] Execution completed.")
        if self.meridian and not self._stop_requested:
            self._stop_tracking()
        if temperature:
            logger.info("[SCHEDULER] - Turning off cooler")
            self.telescope_interface.set_cooler(False)
        self.is_running=False
        telescope_state.plan_active=False
        ws_manager.broadcast_sync(ws_manager.format_message("SCHEDULER","REFRESHINFO"))
        self.set_status("finished")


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