from services.drivers.alpaca_client import  alpaca_camera_client, alpaca_focuser_client, alpaca_telescope_client, alpaca_fw_client, ExposureSettings, CameraState
from time import sleep, perf_counter
import time
from utils.logger import logger
from services.configurator import CONFIG
import numpy as np
from models.state import telescope_state
from models.telescope_interface import TelescopeInterface, valid_move


PARK_TIMEOUT = 180  # secondes


class AlpacaTelescope(TelescopeInterface):

    def __init__(self):
        super().__init__()

    """def camera_capture(self, expo: float, light: bool = True):
        try:
            expo_params = ExposureSettings(duration=expo)
            alpaca_camera_client.start_exposure(expo_params)
            sleep(expo)
            while alpaca_camera_client.get_camera_state()==CameraState.EXPOSING:
                sleep(1)
            while not alpaca_camera_client.is_image_ready():
                sleep(0.1)
            image =  alpaca_camera_client.get_image_array()
            #image.data = np.array(image.data)
            if image.data.ndim == 2:
                # Image en niveaux de gris : transposition classique
                image.data = np.array(image.data).T
            else:
                image.data = np.transpose(np.array(image.data), (1, 0, 2))
            telescope_state.last_picture = image.data
            return image
        except Exception as e:
            logger.error(f"[CAMERA] - Alpaca Error {e}")
            return None"""
    


    def camera_capture(self, expo: float, light: bool = True):
        t_all0 = perf_counter()
        try:
            logger.info(f"[CAMERA] - Capture start | requested_expo={expo:.3f}s light={light}")

            # --- 1) Démarrage de l'expo
            t0 = perf_counter()
            expo_params = ExposureSettings(duration=expo, light=light)
            alpaca_camera_client.start_exposure(expo_params)
            t1 = perf_counter()
            dt_start_call_ms = (t1 - t0) * 1000.0
            logger.info(f"[CAMERA] - start_exposure call done in {dt_start_call_ms:.1f} ms")

            # --- 2) Attente "brute" de l'expo demandée (tel que dans ton code)
            t_sleep0 = perf_counter()
            sleep(expo+0.1)
            t_sleep1 = perf_counter()
            dt_sleep_s = (t_sleep1 - t_sleep0)
            logger.info(f"[CAMERA] - slept for requested exposure: {dt_sleep_s:.3f} s")

            # --- 3) Boucle: tant que CameraState == EXPOSING
            t_exposing_wait0 = perf_counter()
            loops_exposing = 0
            while alpaca_camera_client.get_camera_state() == CameraState.EXPOSING:
                loops_exposing += 1
                sleep(0.1)
            t_exposing_wait1 = perf_counter()
            dt_exposing_wait_ms = (t_exposing_wait1 - t_exposing_wait0) * 1000.0
            logger.info(f"[CAMERA] - extra wait while EXPOSING: {dt_exposing_wait_ms:.1f} ms | loops={loops_exposing}")

            # Marque la fin d'exposition (transition hors état EXPOSING)
            t_exposure_done = t_exposing_wait1
            dt_exposure_total_s = t_exposure_done - t1
            logger.info(f"[CAMERA] - exposure phase total (from end start call): {dt_exposure_total_s:.3f} s "
                        f"(requested {expo:.3f}s, delta {(dt_exposure_total_s - expo):+.3f}s)")

            # --- 4) Attente ImageReady
            t_ready_wait0 = perf_counter()
            loops_ready = 0
            while not alpaca_camera_client.is_image_ready():
                loops_ready += 1
                sleep(0.1)
            t_ready_wait1 = perf_counter()
            dt_ready_wait_ms = (t_ready_wait1 - t_ready_wait0) * 1000.0
            logger.info(f"[CAMERA] - wait for ImageReady: {dt_ready_wait_ms:.1f} ms | loops={loops_ready}")

            # Délai entre fin d'exposition et ImageReady (lecture/transfert)
            dt_readout_ms = (t_ready_wait1 - t_exposure_done) * 1000.0
            logger.info(f"[CAMERA] - readout+transfer (post-expo -> ImageReady): {dt_readout_ms:.1f} ms")

            # --- 5) Récupération de l'image
            t_get0 = perf_counter()
            image = alpaca_camera_client.get_image_array()
            image.data = np.array(image.data)
            t_get1 = perf_counter()
            dt_get_ms = (t_get1 - t_get0) * 1000.0
            logger.info(f"[CAMERA] - GET imagearray: {dt_get_ms:.1f} ms "
                        f"(w={image.width} h={image.height})")

            # --- 6) Conversion / transposition numpy
            t_np0 = perf_counter()
            if image.data.ndim == 2:
                image.data = image.data.T
            else:
                image.data = np.transpose(image.data, (1, 0, 2))
            t_np1 = perf_counter()
            dt_np_ms = (t_np1 - t_np0) * 1000.0
            logger.info(f"[CAMERA] - numpy convert/transpose: {dt_np_ms:.1f} ms")

            # --- 7) Totaux utiles
            t_all1 = perf_counter()
            dt_total_ms = (t_all1 - t_all0) * 1000.0

            # temps jusqu’à ImageReady (inclut expo réelle + readout)
            dt_until_ready_ms = (t_ready_wait1 - t1) * 1000.0
            logger.info(f"[CAMERA] - total until ImageReady (from end start call): {dt_until_ready_ms:.1f} ms")
            logger.info(f"[CAMERA] - TOTAL capture path: {dt_total_ms:.1f} ms")

            telescope_state.last_picture = image.data
            return image

        except Exception as e:
            logger.error(f"[CAMERA] - Alpaca Error {e}")
            return None
    

    def set_gain(self, gain: int):
        logger.info(f"[CAMERA] - Setting gain to {gain}")
        alpaca_camera_client.set_camera_gain(gain)

    def set_camera_gain(self, gain: int):
        alpaca_camera_client.set_camera_gain(gain)
        return True

    def camera_connect(self):
        self.camera_name = alpaca_camera_client.connect()
        return True

    def move_focuser(self, position: int):
        alpaca_focuser_client.move_absolute(position)
        while alpaca_focuser_client.is_moving():
            sleep(1)
        sleep(1)

    def focuser_connect(self):
        alpaca_focuser_client.connect()
        self.focuser_name = alpaca_focuser_client.get_name()

    def focuser_get_current_position(self):
        return alpaca_focuser_client.get_position()

    def telescope_connect(self):
        try:
            alpaca_telescope_client.connect()
            self.mount_name = alpaca_telescope_client.get_name()
            return True
        except Exception as e:
            logger.error(f"[TELESCOPE] - Connecting telescope: {e}")

    def get_max_focuser_step(self):
        try:
            return alpaca_focuser_client.get_max_step()
        except Exception as e:
            logger.error(f"[FOCUSER] - Focuser error: {e}")

    def focuser_halt(self):
        try:
            return alpaca_focuser_client.halt()
        except Exception as e:
            logger.error(f"[FOCUSER] - Focuser error: {e}")

    def telescope_disconnect(self):
        return alpaca_telescope_client.disconnect()

    def slew_to_target(self,ra: float, dec: float):
        try:
            alpaca_telescope_client.slew_to_coordinates(ra, dec)
            while alpaca_telescope_client.is_slewing():
                time.sleep(1)
        except Exception as e:
            logger.error(f"[TELESCOPE] - Error slewing to target: {e}")
            return False

    def sync_to_coordinates(self, ra:float, dec: float) -> bool:
        try:
            alpaca_telescope_client.sync_to_coordinates(ra, dec)
            return True
        except Exception as e:
            logger.error(f"[TELESCOPE] - Error slewing to target: {e}")
            return False

    def telescope_park(self) -> bool:
        try:
            alpaca_telescope_client.park()
            deadline = perf_counter() + PARK_TIMEOUT  # certains pilotes rendent la main avant la fin
            while not alpaca_telescope_client.is_parked():
                if perf_counter() > deadline:
                    logger.error("[TELESCOPE] - Parking timeout")
                    return False
                sleep(1)
            return True
        except Exception as e:
            logger.error(f"[TELESCOPE] - Error parking: {e}")
            return False

    def telescope_unpark(self):
        alpaca_telescope_client.unpark()

    def filter_wheel_connect(self)-> bool:
        try:
            alpaca_fw_client.connect()
            self.fw_name = alpaca_fw_client.get_name()
            return True
        except:
            return False

    def change_filter(self, filter)-> bool:
        #self.has_fw = self.telescope_interface.fw_connect() if len(CONFIG['filterwheel'].get("filters", []))>1 else False
        try:
            filters = CONFIG['filterwheel'].get("filters", [])
            index = filters.index(filter)
            logger.info(f"[FILTERWHEEL] - Moving to position {index}")

            alpaca_fw_client.set_position(index)
            return True
        except:
            logger.info(f"[FILTERWHEEL] - Error during filter change")
            return False

    def telescope_set_tracking(self, rate : int)->bool:
        try:
            alpaca_telescope_client.set_tracking_rate(rate)
            alpaca_telescope_client.set_tracking(True)
            return True
        except:
            logger.error("[TELESCOPE] - Error setting tracking")
            return False
        

    # Vitesses de MoveAxis : échelle régulière en multiples du sidéral, puis le maximum de la monture.
    SIDEREAL = 360.0 / 86164.0905  # °/s
    MOVE_FACTORS = (8, 32, 128, 512)
    DEFAULT_MAX_RATE = 2.0  # °/s, si la monture ne publie pas AxisRates

    def _max_rate(self) -> float:
        try:
            return float(alpaca_telescope_client.axis_max_rate(0))
        except Exception:
            return self.DEFAULT_MAX_RATE

    def _move_rates(self):
        """[(libellé, °/s)] : les crans sous le maximum de la monture, puis ce maximum."""
        maximum = self._max_rate()
        rates = [(f"{f}×", f * self.SIDEREAL) for f in self.MOVE_FACTORS if f * self.SIDEREAL < maximum]
        return rates + [("Max", maximum)]

    def move_rates(self):
        return [label for label, _ in self._move_rates()]

    def move_axis(self, direction: str, speed: int) -> bool:
        try:
            rates = self._move_rates()
            if not valid_move(direction, speed, len(rates)):
                return False
            axis = 1 if direction in ("north", "south") else 0
            if axis == 1:
                sign = 1 if direction == "north" else -1
            elif CONFIG["telescope"].get("altaz", False):
                sign = 1 if direction == "west" else -1  # azimut croissant : vers l'ouest, face au sud
            else:
                sign = 1 if direction == "east" else -1  # ascension droite croissante : vers l'est
            alpaca_telescope_client.move_axis(axis, sign * rates[speed][1])
            return True
        except Exception as e:
            logger.error(f"[TELESCOPE] - Move {direction}: {e}")
            return False

    def stop_axis(self) -> bool:
        ok = True
        for axis in (0, 1):
            try:
                alpaca_telescope_client.move_axis(axis, 0.0)
            except Exception as e:
                logger.error(f"[TELESCOPE] - Stop axis {axis}: {e}")
                ok = False
        return ok

    def telescope_stop_tracking(self) -> bool:
        try:
            alpaca_telescope_client.set_tracking(False)
            return True
        except Exception as e:
            logger.error(f"[TELESCOPE] - Error stopping tracking: {e}")
            return False

    def get_pier_side(self):
        try:
            return {0: "east", 1: "west"}.get(alpaca_telescope_client.get_side_of_pier())
        except Exception as e:  # propriété facultative en ASCOM
            logger.info(f"[TELESCOPE] - Side of pier unavailable: {e}")
            return None

    def get_ccd_temperature(self)-> int:
        return round(alpaca_camera_client.get_ccd_temperature())

    def set_ccd_temperature(self, temperature:int)-> bool:
        try:
            alpaca_camera_client.set_ccd_temperature(temperature)
            return True
        except Exception as e:
            logger.error('[CAMERA] - Error setting temperature')
            return False

    def set_cooler(self, cooler: bool)-> bool:
        try:
            alpaca_camera_client.set_cooler_on(cooler)
            return True
        except:
            logger.error('[CAMERA] - Error setting cooler on')

    def set_bin_x(self, binx):
        try:
            alpaca_camera_client.set_bin_x(binx)
        except Exception as e:
            logger.error(f"[CAMERA] - Binning error {e}")

    def set_bin_y(self, biny):
        try:
            alpaca_camera_client.set_bin_y(biny)
        except Exception as e:
            logger.error(f"[CAMERA] - Binning error {e}")

    def set_fast_read_out(self, fast_read_out)->bool:
        try:
            alpaca_camera_client.set_fast_read_out(fast_read_out)
            return True
        except:
            return False
        
    def sync_location(self, latitude: float, longitude : float, elevation: float):
        """
        Synchronize the telescope's location with the provided latitude, longitude, and elevation.
        """
        try:
            if CONFIG['telescope'].get('has_gps', False):
                logger.info(f"[TELESCOPE] - GPS on telescope, no location sync")
                return True
            
            alpaca_telescope_client.set_elevation(elevation)
            alpaca_telescope_client.set_latitude(latitude)
            alpaca_telescope_client.set_longitude(longitude) 
            logger.info(f"[TELESCOPE] - Location synchronized to lat: {latitude}, lon: {longitude}, elev: {elevation}")
            return True
        except Exception as e:
            logger.error(f"[TELESCOPE] - Error synchronizing location: {e}")
            return False

    def connect(self):
        try:
            self.focuser_connect()
            telescope_state.is_focuser_connected = True
        except Exception as e:
            telescope_state.is_focuser_connected = False
            logger.error(f"[Focuser] - Error connecting focuser: {e}")

        try:
            self.camera_connect()
            telescope_state.is_camera_connected = True
        except Exception as e:
            telescope_state.is_camera_connected = False
            logger.error(f"[CAMERA] - Error connecting camera: {e}")

        try:
            self.telescope_connect()
            telescope_state.is_telescope_connected = True
        except:
            telescope_state.is_telescope_connected = False  

        try:
            self.filter_wheel_connect()
            telescope_state.is_fw_connected = True
        except:
            telescope_state.is_fw_connected = False

        if CONFIG["telescope"].get("has_gps", False):
            logger.info("[TELESCOPE] - Synchronizing location with GPS")
            self.sync_location(
                CONFIG["observatory"].get("latitude", 0.0), 
                CONFIG["observatory"].get("longitude", 0.0),
                CONFIG["observatory"].get("altitude", 0.0)
            )

    def get_bayer_pattern(self):
        sensor_type = alpaca_camera_client.camera_info.sensor_type
        
        if sensor_type == 0:
            return  'MONOCHROME', None, None
        elif sensor_type == 1:
            return  'COLOR', None, None
        elif sensor_type == 2:
            return  'RGGB', 'RGGB', 'BAYER'
        elif sensor_type == 3:
            return 'CMYG', 'CMYG', 'BAYER'

        elif sensor_type == 4:
            return 'CMYG2', 'CMYG2', 'BAYER'
        elif sensor_type == 5:
            return 'LRGB', None, None
        else:
            return 'UNKNOWN', None, None
        
    def set_utc_date(self, date: str):
        """ Set the date for the telescope.
        """

        logger.info(f"[TELESCOPE] - Setting date to {date}")
        alpaca_telescope_client.set_utc_date(date)

    def get_utc_date(self):
        return alpaca_telescope_client.get_utc_date()

    def get_telescope_location(self):
        try:
            return f"{alpaca_telescope_client.get_latitude()}°, {alpaca_telescope_client.get_longitude()}°, {alpaca_telescope_client.get_elevation()}m"
        except Exception as e:
            logger.error(f"[TELESCOPE] - Error getting telescope location: {e}")


