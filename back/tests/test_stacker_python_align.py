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


def test_all_channels_follow_the_stars_not_the_hot_pixels():
    reference, image = _scene((0, 0)), _scene(SHIFT)
    stacker = ImageStacker(dark=None)
    aligned = stacker._align_image(image, reference)
    assert aligned is not None
    stars_only = _scene((0, 0))[..., 1] - 0.01
    mask = stars_only > 0.4  # cœur des étoiles de la référence
    for c in range(3):
        # Après alignement, chaque canal a ses étoiles aux positions de la référence.
        on_stars = aligned[..., c][mask].mean()
        background = np.median(aligned[..., c])
        assert on_stars > background + 0.02, f"canal {c} non aligné"
