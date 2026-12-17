from datetime import datetime, timezone

import pytest

from services.interfaces import indi
from utils.calcul import j2000_to_date

DATE = datetime(2026, 12, 15, tzinfo=timezone.utc)


def test_precession_matches_the_standard_formula():
    # Formule de l'Almanach (m = 3,075 s/an, n = 20,04"/an) pour M45, sur 26,96 ans.
    ra, dec = j2000_to_date(3.79, 24.1167, DATE)
    assert ra == pytest.approx(3.8168, abs=0.0005)
    assert dec == pytest.approx(24.1988, abs=0.002)


def test_right_ascension_stays_within_24h():
    ra, _ = j2000_to_date(23.9999, 10.0, DATE)
    assert 0 <= ra < 0.1


@pytest.mark.parametrize("command", ["slew_to_target", "sync_to_coordinates"])
def test_mount_receives_coordinates_of_the_date(monkeypatch, command):
    # EQUATORIAL_EOD_COORD = coordonnées du jour. Envoyer du J2000 laissait un écart
    # constant de 0,2 à 0,4° : le pointage n'atteignait jamais la tolérance.
    sent = []
    mount = indi.IndiTelescope.__new__(indi.IndiTelescope)
    mount.telescope = "Telescope Simulator"

    class Client:
        def mark(self, *a): return 0
        def busy_count(self, *a): return 0
        def get_property(self, *a): return None
        def set_number(self, dev, prop, values): sent.append(values)
        def wait_update(self, *a, **k): return "Ok"

    def command_(dev, prop, kind, values, *a, **k):
        if kind == "number":
            sent.append(values)
        return "Ok"

    mount.client = Client()
    monkeypatch.setattr(mount, "_require", lambda *a: True)
    monkeypatch.setattr(mount, "_command", command_)
    assert getattr(mount, command)(3.79, 24.1167) is True
    expected = j2000_to_date(3.79, 24.1167)
    assert (sent[0]["RA"], sent[0]["DEC"]) == pytest.approx(expected, abs=1e-5)


def test_mount_coordinates_are_sent_unchanged(monkeypatch):
    # Alignement polaire : la déclinaison de la monture ne doit pas bouger du tout.
    sent = []
    mount = indi.IndiTelescope.__new__(indi.IndiTelescope)
    mount.telescope = "Telescope Simulator"

    class Client:
        def mark(self, *a): return 0
        def busy_count(self, *a): return 0
        def get_property(self, *a): return None
        def set_number(self, dev, prop, values): sent.append(values)
        def wait_update(self, *a, **k): return "Ok"

    mount.client = Client()
    monkeypatch.setattr(mount, "_require", lambda *a: True)
    monkeypatch.setattr(mount, "_command", lambda *a, **k: "Ok")
    assert mount.slew_to_mount_coordinates(3.79, 24.1167) is True
    assert sent == [{"RA": 3.79, "DEC": 24.1167}]
