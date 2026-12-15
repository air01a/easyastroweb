import numpy as np
import pytest

from services.focus_search import bracket_focus, focus_limits

FOCUS = 36700


def _fwhm(position):
    """Courbe du simulateur INDI : 1,40 px au foyer, 2,28 px à 8 500 pas, 6,2 px à 28 700."""
    return 1.40 * np.sqrt(1 + ((position - FOCUS) / 6700) ** 2)


@pytest.mark.parametrize("start,direction", [(65461, "lower"), (37500, "lower"), (37500, "higher"), (15000, "higher")])
def test_noise_does_not_create_a_false_bracket(start, direction):
    # Bruit mesuré sur le simulateur : 4,3 % par pose.
    misses = 0
    for seed in range(200):
        rng = np.random.default_rng(seed)

        def measure(position):
            return _fwhm(position) * (1 + rng.normal(0, 0.043))

        points = {p: (measure(p) + measure(p)) / 2 for p in range(start - 250, start + 250, 50)}
        bracket = bracket_focus(points, measure, direction, 500, (0, 100000))
        misses += bracket is None or not bracket[0] < FOCUS < bracket[1]
    assert misses <= 2


def test_focus_at_the_limit_is_not_bracketed():
    points = {p: _fwhm(p) for p in range(65211, 65711, 50)}
    assert bracket_focus(points, _fwhm, "lower", 500, (55461, 75461)) is None


def test_limits():
    assert focus_limits(65461, 100000, 0) == (15461, 100000)
    assert focus_limits(65461, 100000, 10000) == (55461, 75461)
    assert focus_limits(65461, None, 10000) is None
