from abc import ABC, abstractmethod
import functools
import threading
import time
from imageprocessing.fitsprocessor import FitsImageManager
from utils.logger import logger
from services.configurator import CONFIG
from pathlib import Path
from typing import Optional, List


def _exclusive_capture(capture):
    """Une seule exposition à la fois par caméra.

    La page de mise au point (capture en boucle) et l'autofocus ou le scheduler
    peuvent demander une pose en même temps : avec INDI, les deux attentes se
    disputaient les images et l'une restait bloquée 124 s avant d'être perdue.
    """
    @functools.wraps(capture)
    def wrapper(self, *args, **kwargs):
        lock = self.__dict__.setdefault("_camera_lock", threading.RLock())
        with lock:
            return capture(self, *args, **kwargs)

    wrapper._exclusive = True
    return wrapper


DIRECTIONS = ("north", "south", "east", "west")


def valid_move(direction: str, speed: int, count: int) -> bool:
    """Direction connue et vitesse parmi les `count` proposées (au moins une : celle du pilote)."""
    return direction in DIRECTIONS and isinstance(speed, int) and 0 <= speed < max(count, 1)


class TelescopeInterface(ABC):
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        capture = cls.__dict__.get("camera_capture")
        if capture is not None and not getattr(capture, "_exclusive", False):
            cls.camera_capture = _exclusive_capture(capture)

    def __init__(self):
        self.mount_name : str = "Not connected"
        self.fw_name : str = "Not connected"
        self.focuser_name : str = "Not connected"
        self.camera_name : str = "Not connected"


    @abstractmethod
    def set_camera_gain(self, gain: int):
        pass
    
    @abstractmethod
    def camera_capture(self, expo: float, light: bool = True):
        pass
    
    @abstractmethod
    def move_focuser(self, position: int):
        pass
    
    @abstractmethod
    def focuser_halt(self):
        pass

    @abstractmethod
    def camera_connect(self):
        pass
    
    @abstractmethod
    def focuser_connect(self):
        pass

    @abstractmethod
    def focuser_get_current_position(self):
        pass

    @abstractmethod
    def slew_to_target(self, ra: float, dec: float):
        pass

    @abstractmethod
    def telescope_connect(self):
        pass

    @abstractmethod
    def telescope_disconnect(self):
        pass
    
    @abstractmethod
    def sync_location(self, latitude: float, longitude : float, elevation: float):
        pass


    @abstractmethod
    def telescope_set_tracking(self, rate : int):
        pass

    @abstractmethod
    def telescope_disconnect(self):
        pass
    
    @abstractmethod
    def telescope_park(self) -> bool:
        """Parque la monture et attend la fin du mouvement ; False si ce n'est pas possible."""

    @abstractmethod
    def telescope_unpark(self):
        pass

    @abstractmethod
    def sync_to_coordinates(ra: float, dec: float):
        pass

    def slew_to_mount_coordinates(self, ra: float, dec: float):
        """Pointe dans les coordonnées de la monture, sans conversion depuis J2000."""
        return self.slew_to_target(ra, dec)

    def move_rates(self) -> List[str]:
        """Libellés des vitesses de déplacement manuel, de la plus lente à la plus rapide."""
        return []

    def move_axis(self, direction: str, speed: int) -> bool:
        """Déplace la monture sur un axe jusqu'à stop_axis() ; False si non pris en charge.

        direction : north/south (axe secondaire : Déc ou altitude), east/west (axe primaire :
        AD ou azimut) ; speed : indice dans move_rates().
        """
        return False

    def stop_axis(self) -> bool:
        """Arrête un déplacement lancé par move_axis()."""
        return False

    def get_pier_side(self) -> Optional[str]:
        """Côté du pilier où se trouve le tube : "east", "west", ou None si inconnu."""
        return None

    def telescope_stop_tracking(self) -> bool:
        """Coupe le suivi ; telescope_set_tracking le réactive."""
        return False

    @abstractmethod
    def filter_wheel_connect(self)-> bool:
        pass

    @abstractmethod
    def change_filter(self, filter)-> bool:
        pass

    @abstractmethod
    def get_ccd_temperature(self)-> int:
        pass

    @abstractmethod
    def set_ccd_temperature(self, temperature:int)-> int:
        pass

    @abstractmethod
    def get_bayer_pattern(self):
        pass

    @abstractmethod
    def set_utc_date(self, date: str):
        pass

    @abstractmethod
    def get_utc_date(self):
        pass

    @abstractmethod
    def get_telescope_location(self):
        pass

    @abstractmethod        
    def get_max_focuser_step(self):
        pass
          

    @abstractmethod
    def set_bin_x(self, binx):
        pass

    @abstractmethod
    def set_bin_y(self, biny):
        pass 
    
    @abstractmethod
    def set_gain(self, gain: int):
        pass

    

    def get_fit_header(self, exposure: int, gain:int):
        sensor, bayer, color_type = self.get_bayer_pattern()
        header={}
        header['SENSOR'] = sensor
        if bayer:
            header['BAYERPAT']=bayer
        if color_type:
            header['COLORTYP']=color_type
        header["EXPTIME"] = exposure
        header["GAIN"] = gain
        header['DATE-OBS'] = time.strftime('%Y-%m-%dT%H.%M.%S')
        return header

    def capture_to_fit(self, exposure : int, ra : float, dec : float, filter_name : str, target_name, path: Path, gain : int) :
        self.set_gain(gain)
        image = self.camera_capture(exposure)
        header = self.get_fit_header(exposure, gain)
        header['RA'] = ra
        header['DEC'] = dec
        #header['NAXIS'] = image.data.ndim
        #header['NAXIS1'] = image.data.shape[1]  # largeur
        #header['NAXIS2'] = image.data.shape[0]  # hauteur

        #if (image.data.ndim==3):
        #    header['NAXIS3'] = image.data.shape[2]
        #header['CTYPE1'] = 'PIXELS'
        #header['CTYPE2'] = 'PIXELS'

        file_name = path / f"capture-{target_name.replace(' ', '_')}-{filter_name.replace(' ', '_')}-{header['DATE-OBS']}.fits"
        if image is None:
            logger.error("[CAPTURE] - Error capturing image")
            return None
        path.mkdir(parents=True, exist_ok=True)  # fits_storage_dir n'existe pas au premier lancement
        FitsImageManager.save_fits_from_array(image.data, file_name, header)
        return file_name
    
    @abstractmethod
    def connect(self):
        pass
    