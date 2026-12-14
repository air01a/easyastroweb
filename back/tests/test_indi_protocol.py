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
