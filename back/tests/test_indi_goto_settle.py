"""Fin de pointage quand la monture est déjà sur la cible (recentrage, retournement).

Un petit serveur joue le scénario voulu : l'ordre des messages d'un vrai pilote
dépend du moment où tombe sa mise à jour périodique.
"""
import socket
import threading
import time

import pytest

from services.interfaces.indi import IndiTelescope
from utils.calcul import j2000_to_date

RA, DEC = 5.5, 20.0
DEVICE = "Mount"


class ScriptedMount:
    def __init__(self, replies):
        self.replies = replies  # [(délai en s, état)] envoyés après un ordre de pointage
        self.finished_at = None
        self.ra, self.dec = j2000_to_date(RA, DEC)
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _numbers(self, tag, one, state):
        return (f'<{tag} device="{DEVICE}" name="EQUATORIAL_EOD_COORD" state="{state}" perm="rw">'
                f'<{one} name="RA">{self.ra}</{one}><{one} name="DEC">{self.dec}</{one}></{tag}>').encode()

    @staticmethod
    def _switch(name, element):
        return (f'<defSwitchVector device="{DEVICE}" name="{name}" state="Ok" perm="rw" rule="OneOfMany">'
                f'<defSwitch name="{element}">On</defSwitch></defSwitchVector>').encode()

    def _serve(self):
        connection, _ = self.server.accept()
        received = b""
        while data := connection.recv(4096):
            received += data
            if b"<getProperties" in received:
                connection.sendall(self._switch("CONNECTION", "CONNECT") + self._switch("ON_COORD_SET", "TRACK")
                                   + self._numbers("defNumberVector", "defNumber", "Ok"))
                received = b""
            elif b"</newNumberVector>" in received:
                received = b""
                for delay, state in self.replies:
                    time.sleep(delay)
                    connection.sendall(self._numbers("setNumberVector", "oneNumber", state))
                self.finished_at = time.monotonic()


def _slew(replies):
    scripted = ScriptedMount(replies)
    mount = IndiTelescope("127.0.0.1", scripted.port, {"telescope": DEVICE})
    assert mount.telescope_connect()
    start = time.monotonic()
    result = mount.slew_to_target(RA, DEC)
    end = time.monotonic()
    mount.close()
    return scripted, result, start, end


def test_periodic_update_before_the_move_does_not_end_the_goto():
    # Mise à jour périodique (Ok, position déjà bonne), puis seulement le mouvement.
    scripted, result, _, end = _slew([(0.1, "Ok"), (0.5, "Busy"), (1.0, "Busy"), (0.5, "Ok")])
    assert result is True
    assert scripted.finished_at is not None and end >= scripted.finished_at - 0.05


@pytest.mark.parametrize("replies", [[(0.1, "Ok")], []])
def test_mount_with_nothing_to_do_is_not_waited_for_long(replies):
    _, result, start, end = _slew(replies)
    assert result is True
    assert end - start < 8


def test_refused_goto_is_reported_at_once():
    _, result, start, end = _slew([(0.1, "Alert")])
    assert result is False
    assert end - start < 2
