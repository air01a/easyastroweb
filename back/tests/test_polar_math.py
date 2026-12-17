import math
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from services import polar_math as pm

NOW = datetime(2026, 12, 17, 21, 0, tzinfo=timezone.utc)
LAT, LON = 50.669399, 3.1308
SOUTH_WINDOW = [100 <= az * 10 < 250 for az in range(36)]  # masque de Wasquehal
OPEN = [True] * 36


def axis(alt_error, az_error, lat=LAT):
    """Axe de la monture décalé de alt_error (vers le haut) et az_error (vers l'est), en minutes d'arc."""
    alt = math.radians(abs(lat) + alt_error / 60)
    az = math.radians(az_error / 60 if lat >= 0 else 180 - az_error / 60)
    return np.array([math.cos(alt) * math.sin(az), math.cos(alt) * math.cos(az), math.sin(alt)])


class Mount:
    """Monture parfaite dont seul l'axe horaire est mal orienté."""

    def __init__(self, polar_axis, dec=10.0, lat=LAT):
        self.axis, self.dec, self.sign = polar_axis, math.radians(dec), 1 if lat >= 0 else -1

    def direction(self, ha_degrees, when=NOW):
        """Direction du tube ; l'angle horaire donné vaut à NOW, puis la monture suit."""
        ha = math.radians(ha_degrees + 15.041067 / 3600 * (when - NOW).total_seconds())
        up = np.array([0.0, 0.0, 1.0])
        meridian = up - self.axis * self.axis[2]
        meridian /= np.linalg.norm(meridian)  # côté opposé au pôle quand on passe au méridien
        start = self.axis * math.sin(self.sign * self.dec) + meridian * math.cos(self.dec)
        return pm.rotate(start, self.axis, -self.sign * ha)


# --------------------------------------------------------------- repère local

def test_target_on_the_meridian_is_due_south():
    ra = pm.local_sidereal_hours(LON, NOW)
    v = pm.direction(*pm.to_j2000(ra, 10.0, NOW), NOW, LAT, LON, refraction=False)
    assert v[0] == pytest.approx(0, abs=1e-5) and v[1] < 0
    assert math.degrees(math.asin(v[2])) == pytest.approx(90 - LAT + 10, abs=1e-3)


def test_direction_matches_astropy():
    import astropy.units as u
    from astropy.coordinates import AltAz, EarthLocation, SkyCoord
    from astropy.time import Time
    from astropy.utils import iers
    with iers.conf.set_temp("auto_download", False), iers.conf.set_temp("auto_max_age", None):
        altaz = SkyCoord(60 * u.deg, 24 * u.deg).transform_to(
            AltAz(obstime=Time(NOW), location=EarthLocation(lon=LON * u.deg, lat=LAT * u.deg)))
    v = pm.direction(4.0, 24.0, NOW, LAT, LON, refraction=False)
    assert math.degrees(math.asin(v[2])) == pytest.approx(altaz.alt.deg, abs=0.005)
    assert math.degrees(math.atan2(v[0], v[1])) % 360 == pytest.approx(altaz.az.deg, abs=0.005)


def test_refraction_raises_low_targets():
    def altitude(refraction):
        ra = (pm.local_sidereal_hours(LON, NOW) - 4) % 24
        return math.degrees(math.asin(pm.direction(*pm.to_j2000(ra, 5.0, NOW), NOW, LAT, LON, refraction)[2]))
    low = altitude(False)
    expected = 1.0 / math.tan(math.radians(low)) / 60  # environ 1' à 45°
    assert altitude(True) - low == pytest.approx(expected, rel=0.1)


# ------------------------------------------------------------- mesure de l'axe

@pytest.mark.parametrize("lat", [LAT, -33.9])
@pytest.mark.parametrize("alt, az", [(0, 0), (12, 25), (-40, -60), (180, 120)])
def test_axis_error_is_recovered(alt, az, lat):
    mount = Mount(axis(alt, az, lat), dec=10 if lat > 0 else -10, lat=lat)
    points = [mount.direction(65), mount.direction(35, NOW + timedelta(seconds=40)), mount.direction(5, NOW + timedelta(seconds=90))]
    error = pm.axis_error(pm.axis_from_points(points, lat), lat)
    assert (error.alt, error.az) == pytest.approx((alt, az), abs=0.01)


def test_total_error_is_measured_on_the_sky():
    error = pm.axis_error(axis(0, 60), LAT)
    assert error.total == pytest.approx(60 * math.cos(math.radians(LAT)), abs=0.05)


def test_same_position_three_times_gives_no_axis():
    point = Mount(axis(0, 0)).direction(20)
    assert pm.axis_from_points([point, point, point], LAT) is None


def _sky_position(v):
    """Coordonnées J2000 d'une direction du repère local, sans réfraction."""
    lat = math.radians(LAT)
    dec = math.asin(v[1] * math.cos(lat) + v[2] * math.sin(lat))
    ha = math.atan2(-v[0], v[2] * math.cos(lat) - v[1] * math.sin(lat))
    return pm.to_j2000(pm.local_sidereal_hours(LON, NOW) - math.degrees(ha) / 15, math.degrees(dec), NOW)


def test_clock_error_hardly_matters():
    # Une horloge fausse fait tourner le ciel autour du vrai pôle : l'axe mesuré, tout
    # proche du pôle, ne bouge presque pas.
    late = timedelta(minutes=1)
    targets = []
    for ha in (65, 35, 5):
        v = Mount(axis(20, 30)).direction(ha)
        targets.append(_sky_position(v))
    points = [pm.direction(ra, dec, NOW + late, LAT, LON, refraction=False) for ra, dec in targets]
    error = pm.axis_error(pm.axis_from_points(points, LAT), LAT)
    assert (error.alt, error.az) == pytest.approx((20, 30), abs=0.3)


# -------------------------------------------------------------- réglage des vis

@pytest.mark.parametrize("lat", [LAT, -33.9])
@pytest.mark.parametrize("ha", [5, -10])
def test_screws_are_followed_while_tracking(lat, ha):
    before, after = axis(30, -45, lat), axis(2, 3, lat)
    dec = 10 if lat > 0 else -10
    later = NOW + timedelta(minutes=12)
    reference = Mount(before, dec, lat).direction(ha)
    seen = Mount(after, dec, lat).direction(ha, later)
    adjusted = pm.adjusted_axis(before, reference, NOW, seen, later, lat)
    error = pm.axis_error(adjusted, lat)
    assert (error.alt, error.az) == pytest.approx((2, 3), abs=0.02)


def test_untouched_screws_keep_the_same_axis():
    mount = Mount(axis(30, -45))
    later = NOW + timedelta(minutes=20)
    adjusted = pm.adjusted_axis(mount.axis, mount.direction(5), NOW, mount.direction(5, later), later, LAT)
    error = pm.axis_error(adjusted, LAT)
    assert (error.alt, error.az) == pytest.approx((30, -45), abs=0.01)


def test_altitude_screw_cannot_be_seen_due_west():
    # Plein ouest à l'horizon, la vis de hauteur fait tourner l'image sans la déplacer.
    west = np.array([-1.0, 0.0, 0.0])
    assert pm.adjusted_axis(axis(0, 0), west, NOW, west, NOW, LAT) is None


# ------------------------------------------------------------ choix des positions

def _visible(position, lat, mask):
    alt, az = pm.altaz(position, lat)
    return alt >= pm.MIN_ALTITUDE and mask[int(az // 10) % 36]


@pytest.mark.parametrize("lat, mask", [(LAT, OPEN), (LAT, SOUTH_WINDOW), (-33.9, OPEN), (5.0, OPEN)])
def test_positions_are_visible_on_one_side_with_a_wide_sweep(lat, mask):
    positions = pm.choose_positions(lat, mask)
    assert len(positions) == 3
    assert len({p.dec for p in positions}) == 1
    assert all(_visible(p, lat, mask) for p in positions)
    ha = [p.ha for p in positions]
    assert all(h > 0 for h in ha) or all(h < 0 for h in ha)
    assert abs(ha[0] - ha[2]) >= 45
    assert abs(ha[2]) < abs(ha[0])  # on termine près du méridien


def test_west_is_preferred_when_everything_is_open():
    assert pm.choose_positions(LAT, OPEN)[0].ha > 0


def test_east_is_used_when_the_west_is_hidden():
    mask = [az * 10 < 180 for az in range(36)]
    assert pm.choose_positions(LAT, mask)[0].ha < 0


def test_not_enough_open_sky():
    mask = [17 <= az <= 18 for az in range(36)]
    assert pm.choose_positions(LAT, mask) is None
    assert pm.choose_positions(LAT, [False] * 36) is None


def test_missing_mask_means_open_sky():
    assert pm.choose_positions(LAT, []) == pm.choose_positions(LAT, OPEN)
