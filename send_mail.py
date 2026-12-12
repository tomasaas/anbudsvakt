#!/usr/bin/env python3
"""Sender e-post via SMTP. Brukes av job.py, eller for hånd:  python3 send_mail.py --test din@adresse.no"""
import smtplib
import ssl
import sys
from email.message import EmailMessage

from felles import les_env
from visning import belop, dato

SMTP_SERVER = "smtp.eksempel.no"
SMTP_PORT = 587


def send(mottakere, emne, tekst):
    bruker, passord, avsender = les_env("SMTP_USER"), les_env("SMTP_PASS"), les_env("MAIL_FROM")
    if not (bruker and passord and avsender):
        raise RuntimeError("SMTP_USER, SMTP_PASS eller MAIL_FROM mangler i .env")

    epost = EmailMessage()
    epost["From"], epost["To"], epost["Subject"] = avsender, ", ".join(mottakere), emne
    epost.set_content(tekst)

    with smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=30) as smtp:
        smtp.starttls(context=ssl.create_default_context())   # kontrollerer sertifikatet
        smtp.login(bruker, passord)
        avvist = smtp.send_message(epost)
    if avvist:
        raise RuntimeError(f"Avvist av e-postserveren: {', '.join(avvist)}")


def send_treff(traad, treff):
    """Én e-post til trådens mottakere med de nye treffene."""
    antall = "1 nytt anbud" if len(treff) == 1 else f"{len(treff)} nye anbud"
    send(traad["epost"], f"{traad['navn']}: {antall}", treff_som_tekst(treff))


def treff_som_tekst(treff):
    deler = []
    for t in treff:
        deler.append("\n".join([
            t["tittel"],
            f"Oppdragsgiver: {t['oppdragsgiver'] or 'ikke oppgitt'}",
            f"Frist: {dato(t['frist'])}",
            f"Verdi: {belop(t['estimert_verdi'])}",
            t["begrunnelse"],
            t["url"],
        ]))
    return "\n\n---\n\n".join(deler) + "\n\n\nKilde: Anbudsregisteret.no, https://anbudsregisteret.no\n"


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "--test":
        sys.exit(__doc__)
    send([sys.argv[2]], "Test fra anbudsvakta", "E-posten fra anbudsvakta virker.\n")
    print("Sendt.")
