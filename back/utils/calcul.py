from datetime import datetime, timezone

from astropy.coordinates import FK5, SkyCoord
from astropy.time import Time
from math import atan2, cos, degrees, hypot, radians, sin
from services.platesolver import PlateSolveAstap
from services.platesolver_seiza import PlateSolveSeiza
from cv2 import GaussianBlur
def calculate_fov(focale: int, pixel_x, pixel_y, pixel_size: float):

    resolution = pixel_size / focale * 206.265 
    horizontalFov = resolution * pixel_x /  3600
    verticalFov = resolution * pixel_y / 3600
    #fov = (horizontalFov ** 2 + verticalFov ** 2) ** (1/2)
    fov=min(horizontalFov, verticalFov)
    #fov=0.8
    print((resolution, horizontalFov, verticalFov, fov))
    return (resolution, horizontalFov, verticalFov, fov)

def get_solver(CONFIG):
    focale = CONFIG["telescope"].get("focale", 650)
    pixel_x = CONFIG["camera"].get("horizontal_pixels",2000)
    pixel_y = CONFIG["camera"].get("vertical_pixels",1000)
    pixel_size = CONFIG["camera"].get("pixel_size",3.6)
    print(focale, pixel_x, pixel_y, pixel_size)
    resolution, _, _, fov = calculate_fov(focale, pixel_x, pixel_y, pixel_size)
    print("fov:",fov)
    if CONFIG["global"].get("plate_solver", "astap") == "seiza":
        return PlateSolveSeiza(
            resolution,
            catalog=CONFIG["global"].get("seiza_catalog", ""),
            search_radius=CONFIG["global"].get("astap_default_search_radius", 10),
            reference_width=pixel_x,
        )
    return PlateSolveAstap(fov,CONFIG["global"].get("astap_catalog"), search_radius=CONFIG["global"].get("astap_default_search_radius",10))


def get_slew_error( ra1, dec1, ra2, dec2):
    """Écart angulaire en degrés entre deux positions (RA en heures, Dec en degrés).

    Distance sur le ciel (formule de Vincenty) : tient compte de cos(dec) et du
    passage 24 h → 0 h, contrairement à la différence brute heures/degrés.
    """
    ra1, ra2 = radians(ra1 * 15.0), radians(ra2 * 15.0)
    dec1, dec2 = radians(dec1), radians(dec2)
    d_ra = ra2 - ra1
    num = hypot(cos(dec2) * sin(d_ra), cos(dec1) * sin(dec2) - sin(dec1) * cos(dec2) * cos(d_ra))
    den = sin(dec1) * sin(dec2) + cos(dec1) * cos(dec2) * cos(d_ra)
    return degrees(atan2(num, den))


def apply_focus_blur(image, focus_position, best_position=1020, blur_scale=0.01):
    deviation = abs(focus_position - best_position)
    sigma = deviation * blur_scale + 0.8  # un peu de flou même au mieux
    #print(sigma)
    return GaussianBlur(image, (0, 0), sigma)

def j2000_to_date(ra: float, dec: float, when: datetime | None = None) -> tuple[float, float]:
    """Coordonnées J2000 (RA en heures, Dec en degrés) vers l'équinoxe de la date (précession)."""
    equinox = Time(when or datetime.now(timezone.utc))
    position = SkyCoord(ra=ra * 15.0, dec=dec, unit="deg", frame=FK5(equinox="J2000")).transform_to(FK5(equinox=equinox))
    return float(position.ra.deg) / 15.0, float(position.dec.deg)
