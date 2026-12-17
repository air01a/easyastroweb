from types import SimpleNamespace

from services.interfaces import alpaca


def test_park_waits_until_the_mount_is_parked(monkeypatch):
    answers = iter([False, False, True])
    client = SimpleNamespace(park=lambda: None, is_parked=lambda: next(answers))
    monkeypatch.setattr(alpaca, "alpaca_telescope_client", client)
    monkeypatch.setattr(alpaca, "sleep", lambda s: None)
    assert alpaca.AlpacaTelescope.telescope_park(None) is True
    assert next(answers, "vide") == "vide"


def test_mount_without_park_is_reported(monkeypatch):
    def park():
        raise RuntimeError("not implemented")

    monkeypatch.setattr(alpaca, "alpaca_telescope_client", SimpleNamespace(park=park))
    assert alpaca.AlpacaTelescope.telescope_park(None) is False
