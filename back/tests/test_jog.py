import pytest

from services.configurator import CONFIG
from services.interfaces import alpaca
from services.interfaces.alpaca import AlpacaTelescope
from services.interfaces.indi import IndiTelescope
from services.interfaces.simulator import SimulatorTelescope


# ------------------------------------------------------------------- INDI

SIMULATOR_RATES = (("1x", "Guide"), ("2x", "Centering"), ("3x", "Find"), ("4x", "Max"))


class FakeIndiClient:
    def __init__(self, rates=SIMULATOR_RATES):
        self.rates = rates
        self.switches = []

    def is_connected(self):
        return True

    def get_value(self, device, name, element, default=None):
        return True  # CONNECTION/CONNECT

    def get_property(self, device, name):
        if name == "TELESCOPE_SLEW_RATE" and self.rates:
            class P:
                values = {n: False for n, _ in self.rates}
                labels = {n: l for n, l in self.rates}
            return P()
        return None

    def set_switch(self, device, name, on, off=None):
        self.switches.append((name, list(on), list(off or [])))


@pytest.fixture
def indi():
    mount = IndiTelescope(devices={"telescope": "Telescope Simulator"})
    mount.client = FakeIndiClient()
    return mount


def test_indi_rates_are_the_driver_ones_without_guiding(indi):
    # Le cran « Guide » (1× sidéral, mesuré) ne sert pas à déplacer à la main.
    assert indi.move_rates() == ["Centering", "Find", "Max"]


def test_indi_keeps_all_rates_when_only_two(indi):
    indi.client = FakeIndiClient(rates=(("SLOW", "Slow"), ("FAST", "Fast")))
    assert indi.move_rates() == ["Slow", "Fast"]


def test_indi_label_falls_back_to_name(indi):
    indi.client = FakeIndiClient(rates=(("1x", ""), ("8x", ""), ("64x", "")))
    assert indi.move_rates() == ["8x", "64x"]


def test_indi_first_speed_is_centering(indi):
    assert indi.move_axis("north", 0) is True
    assert ("TELESCOPE_SLEW_RATE", ["2x"], []) in indi.client.switches
    assert indi.client.switches[-1] == ("TELESCOPE_MOTION_NS", ["MOTION_NORTH"], ["MOTION_SOUTH"])


def test_indi_last_speed_is_max(indi):
    assert indi.move_axis("west", 2) is True
    assert ("TELESCOPE_SLEW_RATE", ["4x"], []) in indi.client.switches
    assert indi.client.switches[-1] == ("TELESCOPE_MOTION_WE", ["MOTION_WEST"], ["MOTION_EAST"])


def test_indi_speed_beyond_driver_rates_is_refused(indi):
    assert indi.move_axis("north", 3) is False
    assert indi.client.switches == []


def test_indi_without_slew_rate_moves_at_driver_speed(indi):
    indi.client = FakeIndiClient(rates=())
    assert indi.move_rates() == []
    assert indi.move_axis("south", 0) is True
    assert indi.client.switches == [("TELESCOPE_MOTION_NS", ["MOTION_SOUTH"], ["MOTION_NORTH"])]


def test_indi_stop_turns_both_axes_off(indi):
    assert indi.stop_axis() is True
    assert ("TELESCOPE_MOTION_NS", [], ["MOTION_NORTH", "MOTION_SOUTH"]) in indi.client.switches
    assert ("TELESCOPE_MOTION_WE", [], ["MOTION_WEST", "MOTION_EAST"]) in indi.client.switches


def test_unknown_direction_is_refused(indi):
    assert indi.move_axis("up", 0) is False
    assert indi.move_axis("north", -1) is False
    assert indi.client.switches == []


# ------------------------------------------------------------------ Alpaca

SIDEREAL = 360.0 / 86164.0905  # °/s


class FakeAlpaca:
    def __init__(self, maximum=3.0):
        self.moves = []
        self.maximum = maximum

    def move_axis(self, axis, rate):
        self.moves.append((axis, rate))

    def axis_max_rate(self, axis):
        if self.maximum is None:
            raise RuntimeError("AxisRates indisponible")
        return self.maximum


@pytest.fixture
def ascom(monkeypatch):
    fake = FakeAlpaca()
    monkeypatch.setattr(alpaca, "alpaca_telescope_client", fake)
    monkeypatch.setitem(CONFIG["telescope"], "altaz", False)
    return AlpacaTelescope(), fake


def test_alpaca_rates_are_a_regular_scale(ascom):
    mount, _ = ascom
    assert mount.move_rates() == ["8×", "32×", "128×", "512×", "Max"]


def test_alpaca_rates_above_mount_maximum_are_dropped(ascom):
    mount, fake = ascom
    fake.maximum = 1.0  # 512× sidéral = 2,1 °/s
    assert mount.move_rates() == ["8×", "32×", "128×", "Max"]


def test_alpaca_directions_and_rates(ascom):
    mount, fake = ascom
    mount.move_axis("north", 1)
    mount.move_axis("south", 0)
    mount.move_axis("east", 2)
    mount.move_axis("west", 4)
    assert fake.moves == [
        (1, pytest.approx(32 * SIDEREAL)), (1, pytest.approx(-8 * SIDEREAL)),
        (0, pytest.approx(128 * SIDEREAL)), (0, -3.0),
    ]


def test_alpaca_max_unknown_uses_default(ascom):
    mount, fake = ascom
    fake.maximum = None  # 2 °/s par défaut : le cran 512× (2,14 °/s) disparaît
    assert mount.move_rates() == ["8×", "32×", "128×", "Max"]
    mount.move_axis("north", 3)
    assert fake.moves[-1] == (1, 2.0)


def test_alpaca_speed_beyond_scale_is_refused(ascom):
    mount, fake = ascom
    assert mount.move_axis("north", 5) is False
    assert fake.moves == []


def test_alpaca_altaz_west_is_increasing_azimuth(ascom, monkeypatch):
    mount, fake = ascom
    monkeypatch.setitem(CONFIG["telescope"], "altaz", True)
    mount.move_axis("west", 0)
    mount.move_axis("north", 0)
    assert fake.moves == [(0, pytest.approx(8 * SIDEREAL)), (1, pytest.approx(8 * SIDEREAL))]


def test_alpaca_stop_both_axes(ascom):
    mount, fake = ascom
    assert mount.stop_axis() is True
    assert sorted(fake.moves) == [(0, 0.0), (1, 0.0)]


def test_alpaca_error_returns_false(ascom):
    mount, fake = ascom

    def boom(axis, rate):
        raise RuntimeError("refusé")
    fake.move_axis = boom
    assert mount.move_axis("north", 1) is False


# ------------------------------------------------------------- simulateur

def test_builtin_simulator_accepts():
    mount = SimulatorTelescope()
    assert mount.move_rates() == ["8×", "32×", "128×", "Max"]
    assert mount.move_axis("north", 1) is True
    assert mount.stop_axis() is True
    assert mount.move_axis("nowhere", 1) is False
    assert mount.move_axis("north", 4) is False


# ------------------------------------------------------- contrôleur (arrêt automatique)

from services.jog import Jog  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class Mount:
    def __init__(self, accept=True):
        self.calls = []
        self.accept = accept

    def move_axis(self, direction, speed):
        self.calls.append(("move", direction, speed))
        return self.accept

    def stop_axis(self):
        self.calls.append(("stop",))
        return True

    def telescope_set_tracking(self, rate):
        self.calls.append(("track", rate))
        return True

    def move_rates(self):
        return ["A", "B", "C", "D", "E"]


@pytest.fixture
def jog():
    clock = Clock()
    return Jog(Mount(), timeout=1.5, clock=clock, watchdog=False), clock


def test_renewal_does_not_resend_the_order(jog):
    j, clock = jog
    assert j.move("north", 1) is True
    clock.now = 1.0
    assert j.move("north", 1) is True
    clock.now = 2.0  # 1 s après le renouvellement : toujours en mouvement
    j.check()
    assert j.moving == "north"
    assert j.interface.calls == [("move", "north", 1)]


def test_new_direction_stops_then_moves(jog):
    j, _ = jog
    j.move("north", 1)
    j.move("east", 1)
    assert j.interface.calls == [("move", "north", 1), ("stop",), ("move", "east", 1)]
    assert j.moving == "east"


def test_speed_change_resends(jog):
    j, _ = jog
    j.move("north", 1)
    j.move("north", 3)
    assert j.interface.calls[-1] == ("move", "north", 3)


def test_watchdog_stops_and_restores_tracking(jog):
    j, clock = jog
    j.move("west", 2)
    clock.now = 1.6
    j.check()
    assert j.moving is None
    assert j.interface.calls[-2:] == [("stop",), ("track", 0)]


def test_stop_without_motion_sends_nothing(jog):
    j, _ = jog
    j.stop()
    assert j.interface.calls == []


def test_refused_move_leaves_nothing_moving(jog):
    j, _ = jog
    j.interface.accept = False
    assert j.move("north", 1) is False
    assert j.moving is None


def test_real_watchdog_thread_stops_a_forgotten_move():
    import time
    j = Jog(Mount(), timeout=0.2)
    j.move("north", 0)
    time.sleep(0.6)
    assert j.moving is None
    assert ("stop",) in j.interface.calls


# ------------------------------------------------------------------ routes

from fastapi import HTTPException  # noqa: E402

from models.state import telescope_state  # noqa: E402
from routes import goto as route  # noqa: E402


@pytest.fixture
def routes(monkeypatch):
    j = Jog(Mount(), watchdog=False)
    monkeypatch.setattr(route, "_jog", j)
    monkeypatch.setattr(telescope_state, "is_telescope_connected", True)
    monkeypatch.setattr(telescope_state, "scheduler", None)
    monkeypatch.setattr(telescope_state, "dark_processor", None)
    return j


def test_route_move_and_stop(routes):
    assert route.move(route.MoveRequest(direction="north", speed=2)) == {"moving": "north"}
    assert route.stop_move() == {"moving": None}
    assert routes.interface.calls[0] == ("move", "north", 2)


def test_route_move_mount_not_connected(routes, monkeypatch):
    monkeypatch.setattr(telescope_state, "is_telescope_connected", False)
    with pytest.raises(HTTPException) as err:
        route.move(route.MoveRequest(direction="north", speed=2))
    assert err.value.status_code == 503


def test_route_move_refused_while_automate_runs(routes, monkeypatch):
    class Alive:
        def is_alive(self):
            return True
    monkeypatch.setattr(telescope_state, "scheduler", Alive())
    with pytest.raises(HTTPException) as err:
        route.move(route.MoveRequest(direction="north", speed=2))
    assert err.value.status_code == 409


def test_route_rates(routes):
    assert route.move_rates() == {"rates": ["A", "B", "C", "D", "E"], "default": 1}


def test_route_rejects_bad_direction():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        route.MoveRequest(direction="up", speed=2)
    with pytest.raises(ValidationError):
        route.MoveRequest(direction="north", speed=-1)
