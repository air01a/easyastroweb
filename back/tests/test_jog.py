import pytest

from services.configurator import CONFIG
from services.interfaces import alpaca
from services.interfaces.alpaca import AlpacaTelescope
from services.interfaces.indi import IndiTelescope
from services.interfaces.simulator import SimulatorTelescope


# ------------------------------------------------------------------- INDI

class FakeIndiClient:
    def __init__(self, rates=("1x", "2x", "3x", "4x")):
        self.rates = rates
        self.switches = []

    def is_connected(self):
        return True

    def get_value(self, device, name, element, default=None):
        return True  # CONNECTION/CONNECT

    def get_property(self, device, name):
        if name == "TELESCOPE_SLEW_RATE" and self.rates:
            class P:
                values = {r: False for r in self.rates}
            return P()
        return None

    def set_switch(self, device, name, on, off=None):
        self.switches.append((name, list(on), list(off or [])))


@pytest.fixture
def indi():
    mount = IndiTelescope(devices={"telescope": "Telescope Simulator"})
    mount.client = FakeIndiClient()
    return mount


def test_indi_slow_north(indi):
    assert indi.move_axis("north", 0) is True
    assert ("TELESCOPE_SLEW_RATE", ["1x"], []) in indi.client.switches
    assert indi.client.switches[-1] == ("TELESCOPE_MOTION_NS", ["MOTION_NORTH"], ["MOTION_SOUTH"])


def test_indi_max_speed_west(indi):
    assert indi.move_axis("west", 3) is True
    assert ("TELESCOPE_SLEW_RATE", ["4x"], []) in indi.client.switches
    assert indi.client.switches[-1] == ("TELESCOPE_MOTION_WE", ["MOTION_WEST"], ["MOTION_EAST"])


def test_indi_speed_spread_over_driver_rates(indi):
    indi.client = FakeIndiClient(rates=("SLEW_GUIDE", "SLEW_CENTERING", "SLEW_FIND", "SLEW_MAX", "EXTRA", "EXTRA2", "EXTRA3"))
    indi.move_axis("east", 1)
    assert ("TELESCOPE_SLEW_RATE", ["SLEW_FIND"], []) in indi.client.switches  # 1/3 de 6 → index 2


def test_indi_without_slew_rate_still_moves(indi):
    indi.client = FakeIndiClient(rates=())
    assert indi.move_axis("south", 2) is True
    assert indi.client.switches == [("TELESCOPE_MOTION_NS", ["MOTION_SOUTH"], ["MOTION_NORTH"])]


def test_indi_stop_turns_both_axes_off(indi):
    assert indi.stop_axis() is True
    assert ("TELESCOPE_MOTION_NS", [], ["MOTION_NORTH", "MOTION_SOUTH"]) in indi.client.switches
    assert ("TELESCOPE_MOTION_WE", [], ["MOTION_WEST", "MOTION_EAST"]) in indi.client.switches


def test_unknown_direction_is_refused(indi):
    assert indi.move_axis("up", 1) is False
    assert indi.move_axis("north", 7) is False
    assert indi.client.switches == []


# ------------------------------------------------------------------ Alpaca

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


def test_alpaca_directions_and_rates(ascom):
    mount, fake = ascom
    mount.move_axis("north", 1)
    mount.move_axis("south", 0)
    mount.move_axis("east", 2)
    mount.move_axis("west", 2)
    assert fake.moves == [(1, 0.1), (1, pytest.approx(-0.00836, abs=1e-5)), (0, 1.0), (0, -1.0)]


def test_alpaca_max_speed_uses_axis_rates(ascom):
    mount, fake = ascom
    fake.maximum = 4.0
    mount.move_axis("north", 3)
    assert fake.moves[-1] == (1, 4.0)


def test_alpaca_rates_bounded_by_mount_maximum(ascom):
    mount, fake = ascom
    fake.maximum = 0.5
    mount.move_axis("east", 2)
    assert fake.moves[-1] == (0, 0.5)


def test_alpaca_altaz_west_is_increasing_azimuth(ascom, monkeypatch):
    mount, fake = ascom
    monkeypatch.setitem(CONFIG["telescope"], "altaz", True)
    mount.move_axis("west", 2)
    mount.move_axis("north", 2)
    assert fake.moves == [(0, 1.0), (1, 1.0)]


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
    assert mount.move_axis("north", 1) is True
    assert mount.stop_axis() is True
    assert mount.move_axis("nowhere", 1) is False
