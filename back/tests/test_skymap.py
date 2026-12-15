import pytest

from services.skymap import STARPLOT_DATA_PATH, generate_dso_image, generate_map


@pytest.mark.parametrize("generate", [generate_map, generate_dso_image])
def test_skymap_renders_png_for_messier_object(generate):
    stream = generate("M42")
    assert stream is not None
    assert stream.getvalue()[:8] == b"\x89PNG\r\n\x1a\n"


def test_unknown_object_returns_none():
    assert generate_map("objet-inexistant") is None


def test_catalogs_are_stored_in_back_not_in_the_launch_directory():
    from starplot.settings import settings

    assert settings.data_path == STARPLOT_DATA_PATH


def _png_size(stream):
    data = stream.getvalue()
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


@pytest.mark.parametrize("name", ["M42", "M31", "M52"])
def test_map_shows_60_degrees_around_object_even_across_0h(name):
    # M31 (RA 10,7°) et M52 (RA 351°) : une borne hors de [0, 360] donnait presque tout le ciel.
    width, height = _png_size(generate_map(name))
    assert width / height < 2, (width, height)


@pytest.mark.parametrize("name", ["M42", "M31"])
def test_target_marker_is_visible(name):
    # M31 est assez grande pour que son ellipse recouvre entièrement le repère.
    import numpy as np
    from PIL import Image

    rgb = np.asarray(Image.open(generate_map(name)).convert("RGB")).astype(int)
    magenta = (rgb[..., 0] > 200) & (rgb[..., 2] > 200) & (rgb[..., 1] < 170)
    assert magenta.sum() > 200, int(magenta.sum())
