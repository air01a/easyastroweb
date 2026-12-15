import numpy as np
import pytest

from imageprocessing.stacker.fitsstacker_python import ImageStacker

SHIFT = (12, 7)  # (dy, dx) des étoiles entre la référence et la pose


def _scene(shift):
    """Pose couleur : étoiles (surtout dans le vert, comme après débayérisation) qui
    bougent, et pixels chauds fixes, plus brillants que les étoiles en rouge et bleu."""
    rng = np.random.default_rng(1)
    h = w = 200
    yy, xx = np.mgrid[:h, :w]
    stars = np.zeros((h, w))
    for y, x in rng.uniform(30, 170, size=(25, 2)):
        stars += np.exp(-((yy - y - shift[0]) ** 2 + (xx - x - shift[1]) ** 2) / 4.0)
    hot = np.zeros((h, w))
    hot[tuple(np.random.default_rng(2).integers(5, 195, size=(2, 40)))] = 1.0
    img = np.empty((h, w, 3), np.float32)
    img[..., 0] = 0.01 + 0.08 * stars + hot
    img[..., 1] = 0.01 + 0.8 * stars
    img[..., 2] = 0.01 + 0.08 * stars + hot
    return img + np.random.default_rng(3).normal(0, 0.001, (h, w, 3)).astype(np.float32)


def _assert_aligned(aligned, label):
    assert aligned is not None, label
    mask = (_scene((0, 0))[..., 1] - 0.01) > 0.4  # cœur des étoiles de la référence
    for c in range(3):
        # Après alignement, chaque canal a ses étoiles aux positions de la référence.
        on_stars = aligned[..., c][mask].mean()
        assert on_stars > np.median(aligned[..., c]) + 0.02, f"{label} : canal {c} non aligné"


def test_all_channels_follow_the_stars_not_the_hot_pixels():
    reference, image = _scene((0, 0)), _scene(SHIFT)
    stacker = ImageStacker(dark=None)
    # astroalign tire ses triangles au hasard : sans masque des pixels fixes, il s'y
    # accrochait 1 fois sur 4 ici (22 sur 63 sur les poses Vespera). 10 essais.
    for attempt in range(10):
        _assert_aligned(stacker._align_image(image, reference), f"essai {attempt}")


def test_nearly_still_stars_are_still_aligned():
    # Monture qui suit bien : les étoiles se recouvrent d'une pose à l'autre et seraient
    # masquées avec les pixels chauds ; l'alignement doit quand même aboutir.
    stacker = ImageStacker(dark=None)
    _assert_aligned(stacker._align_image(_scene((0.5, 0)), _scene((0, 0))), "dérive 0,5 px")
