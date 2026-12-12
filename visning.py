"""Viser datoer og beløp på norsk, både på nettsiden og i e-posten."""
from datetime import datetime
from zoneinfo import ZoneInfo


def dato(verdi):
    """'2027-01-14T12:00:00Z' -> '14.01.2027 kl. 13:00',  '2027-01-14' -> '14.01.2027'"""
    if not verdi:
        return "ikke oppgitt"
    try:
        tid = datetime.fromisoformat(verdi)
    except ValueError:
        return verdi
    if len(verdi) == 10:
        return tid.strftime("%d.%m.%Y")
    if tid.tzinfo:
        tid = tid.astimezone(ZoneInfo("Europe/Oslo"))
    return tid.strftime("%d.%m.%Y kl. %H:%M")


def belop(verdi):
    """4000000 -> '4 000 000 kr'"""
    if not verdi:
        return "ikke oppgitt"
    return f"{verdi:,.0f} kr".replace(",", " ").replace(" ", "\u00a0")   # hardt mellomrom: brytes ikke
