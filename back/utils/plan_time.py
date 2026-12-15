"""Heures d'un plan : décimales et continues depuis le soir (25.5 = 1 h 30 le lendemain)."""
from datetime import datetime, timedelta


def plan_midnight(plan, now: datetime) -> datetime:
    """Minuit du jour où commence la nuit du plan.

    Lancé après minuit, un plan encore en cours appartient à la nuit commencée la veille.
    """
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if now.hour >= 12 or not plan:
        return today
    yesterday = today - timedelta(days=1)
    end = max(obs.start * 3600 + obs.expo * obs.number for obs in plan)
    return yesterday if yesterday + timedelta(seconds=end) > now else today


def start_datetime(midnight: datetime, hour: float) -> datetime:
    return midnight + timedelta(hours=hour)
