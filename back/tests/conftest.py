import shutil
import socket
import subprocess
import time

import pytest

try:  # la carte du ciel dépend d'une version précise de starplot (non figée dans requirements.txt)
    from starplot import Projection  # noqa: F401
except ImportError:
    import sys
    import types

    _skymap = types.ModuleType("services.skymap")
    _skymap.generate_dso_image = _skymap.generate_map = lambda *a, **k: None
    sys.modules["services.skymap"] = _skymap

SIMULATORS = [
    "indi_simulator_telescope",
    "indi_simulator_ccd",
    "indi_simulator_focus",
    "indi_simulator_wheel",
]
DEVICES = {
    "telescope": "Telescope Simulator",
    "camera": "CCD Simulator",
    "focuser": "Focuser Simulator",
    "filterwheel": "Filter Simulator",
}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def indi_server():
    """indiserver + simulateurs sur un port libre ; sauté si INDI n'est pas installé."""
    if shutil.which("indiserver") is None or any(shutil.which(s) is None for s in SIMULATORS):
        pytest.skip("indiserver ou simulateurs INDI absents")
    port = _free_port()
    proc = subprocess.Popen(
        ["indiserver", "-p", str(port), *SIMULATORS],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
            break
        except OSError:
            time.sleep(0.1)
    else:
        proc.kill()
        pytest.fail("indiserver n'a pas démarré")
    yield {"host": "127.0.0.1", "port": port, **DEVICES}
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
