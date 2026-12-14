import base64
import zlib

from services.drivers.indi_client import IndiClient, IndiProperty

DEF_NUMBER = b"""<defNumberVector device="Telescope Simulator" name="EQUATORIAL_EOD_COORD" label="Eq. Coordinates" group="Main Control" state="Idle" perm="rw" timeout="60">
    <defNumber name="RA" label="RA (hh:mm:ss)" format="%010.6m" min="0" max="24" step="0">
      5.5
    </defNumber>
    <defNumber name="DEC" label="DEC (dd:mm:ss)" format="%010.6m" min="-90" max="90" step="0">
      -12.25
    </defNumber>
</defNumberVector>
"""

DEF_SWITCH = b"""<defSwitchVector device="Telescope Simulator" name="CONNECTION" label="Connection" group="Main Control" state="Idle" perm="rw" rule="OneOfMany" timeout="60">
    <defSwitch name="CONNECT" label="Connect">Off</defSwitch>
    <defSwitch name="DISCONNECT" label="Disconnect">On</defSwitch>
</defSwitchVector>
"""

DEF_TEXT = b"""<defTextVector device="CCD Simulator" name="DRIVER_INFO" label="Driver Info" group="General Info" state="Idle" perm="ro" timeout="60">
    <defText name="DRIVER_NAME" label="Name">CCD Simulator</defText>
    <defText name="DRIVER_INTERFACE" label="Interface">22</defText>
</defTextVector>
"""


def _blob_message(payload: bytes, fmt: str) -> bytes:
    data = base64.b64encode(payload).decode()
    return (
        f'<setBLOBVector device="CCD Simulator" name="CCD1" state="Ok">'
        f'<oneBLOB name="CCD1" size="{len(payload)}" format="{fmt}">{data}</oneBLOB>'
        f"</setBLOBVector>"
    ).encode()


def test_def_number_vector_creates_property_with_values():
    client = IndiClient()
    client.feed(DEF_NUMBER)
    prop = client.get_property("Telescope Simulator", "EQUATORIAL_EOD_COORD")
    assert isinstance(prop, IndiProperty)
    assert prop.kind == "number"
    assert prop.state == "Idle"
    assert prop.values == {"RA": 5.5, "DEC": -12.25}


def test_def_switch_vector_reads_on_off_as_bool():
    client = IndiClient()
    client.feed(DEF_SWITCH)
    assert client.get_property("Telescope Simulator", "CONNECTION").values == {"CONNECT": False, "DISCONNECT": True}


def test_set_vector_updates_values_and_state():
    client = IndiClient()
    client.feed(DEF_NUMBER)
    client.feed(
        b'<setNumberVector device="Telescope Simulator" name="EQUATORIAL_EOD_COORD" state="Busy">'
        b'<oneNumber name="RA">6.0</oneNumber></setNumberVector>'
    )
    prop = client.get_property("Telescope Simulator", "EQUATORIAL_EOD_COORD")
    assert prop.state == "Busy"
    assert prop.values == {"RA": 6.0, "DEC": -12.25}


def test_message_split_across_feeds_is_parsed_once_complete():
    client = IndiClient()
    client.feed(DEF_SWITCH[:50])
    assert client.get_property("Telescope Simulator", "CONNECTION") is None
    client.feed(DEF_SWITCH[50:])
    assert client.get_property("Telescope Simulator", "CONNECTION") is not None


def test_del_property_removes_one_property_or_whole_device():
    client = IndiClient()
    client.feed(DEF_NUMBER + DEF_SWITCH)
    client.feed(b'<delProperty device="Telescope Simulator" name="CONNECTION"/>')
    assert client.get_property("Telescope Simulator", "CONNECTION") is None
    assert client.get_property("Telescope Simulator", "EQUATORIAL_EOD_COORD") is not None
    client.feed(b'<delProperty device="Telescope Simulator"/>')
    assert client.devices() == []


def test_devices_and_interfaces_from_driver_info():
    client = IndiClient()
    client.feed(DEF_NUMBER + DEF_TEXT)
    assert sorted(client.devices()) == ["CCD Simulator", "Telescope Simulator"]
    assert client.interfaces("CCD Simulator") == 22
    assert client.interfaces("Telescope Simulator") == 0


def test_blob_is_base64_decoded():
    client = IndiClient()
    client.feed(_blob_message(b"SIMPLE  =                    T", ".fits"))
    blob = client.last_blob("CCD Simulator")
    assert blob.format == ".fits"
    assert blob.data == b"SIMPLE  =                    T"


def test_compressed_blob_is_inflated():
    client = IndiClient()
    raw = b"SIMPLE  =                    T" * 100
    client.feed(_blob_message(zlib.compress(raw), ".fits.z"))
    blob = client.last_blob("CCD Simulator")
    assert blob.format == ".fits"
    assert blob.data == raw


def test_message_without_device_is_ignored():
    client = IndiClient()
    client.feed(b'<message timestamp="2026-12-14T10:00:00" message="hello"/>' + DEF_SWITCH)
    assert client.devices() == ["Telescope Simulator"]


# --------------------------------------------------- attente de la réponse du pilote

import threading
import time as _time

from services.drivers.indi_client import IndiError


class _FakeSocket:
    def __init__(self):
        self.sent = []

    def sendall(self, data):
        self.sent.append(data)


def _connected_client():
    client = IndiClient()
    client._sock = _FakeSocket()
    client.feed(DEF_NUMBER)
    return client


def _feed_later(client, delay, data):
    threading.Timer(delay, client.feed, args=(data,)).start()


def _eq(state, ra):
    return (
        f'<setNumberVector device="Telescope Simulator" name="EQUATORIAL_EOD_COORD" state="{state}">'
        f'<oneNumber name="RA">{ra}</oneNumber></setNumberVector>'
    ).encode()


def test_stale_periodic_ok_does_not_end_the_wait():
    client = _connected_client()
    dev, prop = "Telescope Simulator", "EQUATORIAL_EOD_COORD"
    since = client.mark(dev, prop)
    client.set_number(dev, prop, {"RA": 8.0, "DEC": 10.0})
    _feed_later(client, 0.2, _eq("Ok", 5.5))   # mise à jour périodique, anciennes coordonnées
    _feed_later(client, 0.4, _eq("Busy", 6.0))  # le pilote prend la commande
    _feed_later(client, 0.6, _eq("Ok", 8.0))    # fin du pointage
    start = _time.monotonic()
    state = client.wait_update(dev, prop, since, timeout=5, until=lambda p: abs(p.values["RA"] - 8.0) < 0.01)
    assert state == "Ok"
    assert _time.monotonic() - start >= 0.55
    assert client.get_value(dev, prop, "RA") == 8.0


def test_wait_update_ignores_messages_older_than_mark():
    client = _connected_client()
    dev, prop = "Telescope Simulator", "EQUATORIAL_EOD_COORD"
    client.feed(_eq("Ok", 5.5))
    since = client.mark(dev, prop)
    assert client.wait_update(dev, prop, since, timeout=0.3) == "Timeout"


def test_send_does_not_fake_busy_state():
    client = _connected_client()
    client.set_number("Telescope Simulator", "EQUATORIAL_EOD_COORD", {"RA": 8.0})
    assert client.get_property("Telescope Simulator", "EQUATORIAL_EOD_COORD").state == "Idle"


def test_busy_count_counts_driver_busy_messages():
    client = _connected_client()
    dev, prop = "Telescope Simulator", "EQUATORIAL_EOD_COORD"
    before = client.busy_count(dev, prop)
    client.feed(_eq("Busy", 6.0) + _eq("Ok", 7.0) + _eq("Busy", 7.5))
    assert client.busy_count(dev, prop) == before + 2


def test_connection_loss_forgets_properties():
    client = _connected_client()
    client._connection_lost()
    assert client.devices() == []
    assert not client.is_connected()


def test_blob_from_secondary_chip_is_ignored():
    client = IndiClient()
    data = base64.b64encode(b"SIMPLE").decode()
    client.feed(
        f'<setBLOBVector device="CCD Simulator" name="CCD2" state="Ok">'
        f'<oneBLOB name="CCD2" size="6" format=".fits">{data}</oneBLOB></setBLOBVector>'.encode()
    )
    assert client.last_blob("CCD Simulator") is None


def test_busy_accepted_as_final_when_asked():
    client = _connected_client()
    dev, prop = "Telescope Simulator", "EQUATORIAL_EOD_COORD"
    since = client.mark(dev, prop)
    client.feed(_eq("Busy", 6.0))
    assert client.wait_update(dev, prop, since, timeout=0.3) == "Timeout"
    assert client.wait_update(dev, prop, since, timeout=0.3, busy_ok=True) == "Busy"


# ------------------------------------------------------------ problèmes mineurs

def _blob_xml(device="CCD Simulator", name="CCD1", payload=b"SIMPLE"):
    data = base64.b64encode(payload).decode()
    return (
        f'<setBLOBVector device="{device}" name="{name}" state="Ok">'
        f'<oneBLOB name="{name}" size="{len(payload)}" format=".fits">{data}</oneBLOB></setBLOBVector>'
    ).encode()


def test_messages_are_kept_per_device():
    client = IndiClient()
    client.feed(b'<message device="CCD Simulator" message="camera says"/>')
    client.feed(b'<message device="Focuser Simulator" message="focuser says"/>')
    assert client.device_messages("CCD Simulator") == ["camera says"]
    assert client.device_messages("Absent") == []


def test_blob_is_decoded_without_holding_the_lock(monkeypatch):
    # Pendant le décodage d'une grosse image, la lecture de l'état (statut) ne doit pas attendre.
    from services.drivers import indi_client as mod

    client = IndiClient()
    client.feed(DEF_NUMBER)
    real = mod.base64.b64decode
    reads = []

    def decode(data, *args, **kwargs):
        t = threading.Thread(target=lambda: reads.append(client.get_property("Telescope Simulator", "EQUATORIAL_EOD_COORD")))
        t.start()
        t.join(1.0)
        reads.append("joined" if not t.is_alive() else "blocked")
        return real(data, *args, **kwargs)

    monkeypatch.setattr(mod.base64, "b64decode", decode)
    client.feed(_blob_xml())
    assert reads[-1] == "joined"


def test_wait_blob_hands_over_the_image_once():
    client = IndiClient()
    client._sock = _FakeSocket()
    since = _time.monotonic()
    client.feed(_blob_xml())
    assert client.wait_blob("CCD Simulator", since, timeout=0.5).data == b"SIMPLE"
    # L'image est remise une seule fois : elle n'est plus gardée en mémoire.
    assert client.last_blob("CCD Simulator") is None


def test_wait_blob_stops_when_abort_condition_is_met():
    client = IndiClient()
    client._sock = _FakeSocket()
    start = _time.monotonic()
    assert client.wait_blob("CCD Simulator", start, timeout=10, abort=lambda: True) is None
    assert _time.monotonic() - start < 1


def test_gain_waits_for_property_defined_just_after_connection():
    # Juste après la connexion, le pilote déclare ses propriétés en plusieurs messages :
    # CCD_GAIN peut arriver après CONNECTION. Le gain ne doit pas être abandonné pour autant.
    from services.interfaces.indi import IndiTelescope

    cam = "CCD Simulator"
    t = IndiTelescope("127.0.0.1", 1, {"camera": cam})
    client = t.client

    class ReplyingSocket(_FakeSocket):
        def sendall(self, data):
            super().sendall(data)
            if b"CCD_GAIN" in data:
                threading.Timer(0.05, client.feed, args=(
                    f'<setNumberVector device="{cam}" name="CCD_GAIN" state="Ok"><oneNumber name="GAIN">120</oneNumber></setNumberVector>'.encode(),
                )).start()

    client._sock = ReplyingSocket()
    t._blob_socket = client._sock
    client.feed(
        f'<defSwitchVector device="{cam}" name="CONNECTION" state="Ok" perm="rw" rule="OneOfMany">'
        f'<defSwitch name="CONNECT">On</defSwitch><defSwitch name="DISCONNECT">Off</defSwitch></defSwitchVector>'.encode()
    )
    _feed_later(client, 0.3, (
        f'<defNumberVector device="{cam}" name="CCD_GAIN" state="Idle" perm="rw">'
        f'<defNumber name="GAIN" min="0" max="300">0</defNumber></defNumberVector>'
    ).encode())
    assert t.set_camera_gain(120) is True
    assert client.get_value(cam, "CCD_GAIN", "GAIN") == 120
