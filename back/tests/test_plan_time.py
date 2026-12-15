from datetime import datetime
from types import SimpleNamespace

from utils.plan_time import plan_midnight, start_datetime


def _plan(*starts):
    return [SimpleNamespace(start=s, expo=60, number=60) for s in starts]  # séries d'une heure


def _starts(now, *starts):
    midnight = plan_midnight(_plan(*starts), now)
    return [start_datetime(midnight, s) for s in starts]


def test_after_midnight_on_the_last_day_of_the_month_and_year():
    # day=now.day+1 donnait le « 32 décembre » : ValueError, plan interrompu.
    assert _starts(datetime(2026, 12, 31, 17, 0), 17.5, 25.5) == [datetime(2026, 12, 31, 17, 30), datetime(2027, 1, 1, 1, 30)]


def test_launched_after_midnight_belongs_to_the_previous_evening():
    assert _starts(datetime(2027, 1, 1, 1, 0), 25.0, 26.0) == [datetime(2027, 1, 1, 1, 0), datetime(2027, 1, 1, 2, 0)]


def test_prepared_in_the_morning_waits_for_the_evening():
    assert _starts(datetime(2026, 12, 15, 10, 0), 17.5) == [datetime(2026, 12, 15, 17, 30)]
