#!/usr/bin/env python3
"""Nettsiden: viser treff, og lar deg redigere trådene. Starter aldri Claude.

Lytter bare på 127.0.0.1:8090. Caddy står foran med HTTPS.
"""
import hmac
import re
import secrets
import sys
import time
import unicodedata
from datetime import timedelta

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from waitress import serve

import varsling
import visning
from felles import (INNSTILLINGER, RESULTATER, TRAADER, endre_treff, laas, les_env, les_innstillinger, les_json,
                    les_kjoringer, naa, skriv_json, vises_fra)

PASSORD = les_env("SITE_PASSWORD")
EPOST = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+")
KLOKKESLETT = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
UKEDAGER = ["mandag", "tirsdag", "onsdag", "torsdag", "fredag", "lørdag", "søndag"]

app = Flask(__name__)
app.secret_key = secrets.token_bytes(32)   # ny ved hver omstart: da må man logge inn på nytt
app.config.update(
    SESSION_COOKIE_SECURE=True,
    SESSION_COOKIE_SAMESITE="Lax",          # andre nettsteder kan ikke sende skjemaer hit
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    MAX_CONTENT_LENGTH=1024 * 1024,
)
app.jinja_env.filters.update(dato=visning.dato, belop=visning.belop)
app.jinja_env.globals.update(UKEDAGER=UKEDAGER)


# --- Innlogging ---

@app.before_request
def krev_innlogging():
    if request.endpoint not in ("login", "static") and not session.get("inne"):
        return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if hmac.compare_digest(request.form.get("passord", "").encode(), PASSORD.encode()):
            session.permanent = True
            session["inne"] = True
            return redirect(url_for("resultater"))
        time.sleep(1)   # gjør det tregt å gjette
        flash("Feil passord.")
    return render_template("login.html")


@app.post("/logg-ut")
def logg_ut():
    session.clear()
    return redirect(url_for("login"))


# --- Fane 1: Resultater ---

@app.get("/")
def resultater():
    kjoringer = les_kjoringer()
    traader = les_json(TRAADER, [])
    fjern = les_innstillinger()["fjern"]
    fra = vises_fra(naa().date(), fjern).isoformat()
    for traad in traader:   # eldre treff blir liggende i fila, så jobben ikke finner dem igjen
        treff = les_json(RESULTATER / f"{traad['id']}.json", [])   # nyeste først
        traad["treff"] = [t for t in treff if t["kjoring"][:10] >= fra]
    epost_feil = [s["feil"] for s in varsling.status(traader).values() if s.get("feil")]
    return render_template("resultater.html", traader=traader, fra=fra, fjern=fjern, epost_feil=epost_feil,
                           siste=kjoringer[-1] if kjoringer else None)


@app.post("/treff/<traad_id>")
def kvitter(traad_id):
    """Kvitterer treffene i skjemaet, eller henter dem tilbake. De blir liggende i fila, så jobben ikke finner dem igjen."""
    if traad_id not in {t["id"] for t in les_json(TRAADER, [])}:
        abort(404)
    endre_treff(traad_id, set(request.form.getlist("id")), kvittert=request.form.get("kvittert") == "ja")
    return redirect(url_for("resultater", _anchor=traad_id))


# --- Fane 2: Instruksjonsprompt ---

@app.get("/prompt")
def prompt():
    return render_template("prompt.html", traader=les_json(TRAADER, []))


@app.post("/prompt/<traad_id>")
def lagre_prompt(traad_id):
    navn = endre_traad(traad_id, prompt=request.form.get("prompt", "").replace("\r\n", "\n").strip())
    flash(f"Lagret instruksen for {navn}. Den brukes fra neste kjøring.")
    return redirect(url_for("prompt"))


# --- Fane 3: Tråder ---

@app.get("/traader")
def traader():
    return render_template("traader.html", traader=les_json(TRAADER, []))


@app.post("/traader/ny")
def ny_traad():
    navn, epost = les_skjema()
    if navn:
        with laas(TRAADER):
            alle = les_json(TRAADER, [])
            ny = {"id": ledig_id(navn, {t["id"] for t in alle}), "navn": navn, "prompt": "",
                  "epost": epost, "aktiv": True}
            skriv_json(TRAADER, alle + [ny])
        flash(f"Opprettet {navn}. Skriv en instruks under Instruksjonsprompt.")
    return redirect(url_for("traader"))


@app.post("/traader/<traad_id>")
def lagre_traad(traad_id):
    navn, epost = les_skjema()
    if navn:
        endre_traad(traad_id, navn=navn, epost=epost)
        flash(f"Lagret {navn}.")
    return redirect(url_for("traader"))


@app.post("/traader/<traad_id>/aktiv")
def sett_aktiv(traad_id):
    aktiv = request.form.get("aktiv") == "ja"
    navn = endre_traad(traad_id, aktiv=aktiv)
    flash(f"{navn} er {'aktiv' if aktiv else 'satt på pause'}.")
    return redirect(url_for("traader"))


@app.post("/traader/<traad_id>/slett")
def slett_traad(traad_id):
    with laas(TRAADER):
        alle = les_json(TRAADER, [])
        beholdes = [t for t in alle if t["id"] != traad_id]
        if len(beholdes) == len(alle):
            abort(404)
        skriv_json(TRAADER, beholdes)
        (RESULTATER / f"{traad_id}.json").unlink(missing_ok=True)
    flash("Tråden og treffene er slettet.")
    return redirect(url_for("traader"))


# --- Fane 4: Innstillinger ---

@app.get("/innstillinger")
def innstillinger():
    traader = les_json(TRAADER, [])
    return render_template("innstillinger.html", innst=les_innstillinger(), traader=traader,
                           status=varsling.status(traader))


@app.post("/innstillinger")
def lagre_innstillinger():
    skjema = request.form
    epost = {"hyppighet": skjema.get("hyppighet"), "klokkeslett": skjema.get("klokkeslett", "").strip(),
             "ukedag": tall(skjema.get("epost_ukedag"))}
    fjern = {"maate": skjema.get("maate"), "ukedag": tall(skjema.get("fjern_ukedag")), "dager": tall(skjema.get("dager"))}
    gale = []
    if epost["hyppighet"] not in ("daglig", "annenhver", "ukentlig"):
        gale.append("hvor ofte")
    if not KLOKKESLETT.fullmatch(epost["klokkeslett"]):
        gale.append("klokkeslett (skriv f.eks. 07:00)")
    if fjern["maate"] not in ("ukentlig", "dager"):
        gale.append("når treff fjernes")
    if epost["ukedag"] not in range(7) or fjern["ukedag"] not in range(7):
        gale.append("ukedag")
    if fjern["dager"] not in range(1, 366):
        gale.append("antall dager (1–365)")
    if gale:
        flash(f"Ikke lagret. Sjekk {', '.join(gale)}.")
    else:
        with laas(INNSTILLINGER):
            skriv_json(INNSTILLINGER, {"epost": epost, "fjern": fjern})
        flash("Lagret innstillingene.")
    return redirect(url_for("innstillinger"))


# --- Hjelpere ---

def tall(tekst):
    try:
        return int(tekst)
    except (TypeError, ValueError):
        return None



def endre_traad(traad_id, **endringer):
    """Oppdaterer én tråd i threads.json og returnerer navnet."""
    with laas(TRAADER):
        alle = les_json(TRAADER, [])
        traad = next((t for t in alle if t["id"] == traad_id), None)
        if traad is None:
            abort(404)
        traad.update(endringer)
        skriv_json(TRAADER, alle)
        return traad["navn"]


def les_skjema():
    """Navn og e-postadresser fra skjemaet. Navnet er tomt hvis noe er ugyldig."""
    navn = " ".join(request.form.get("navn", "").split())[:80]
    epost = list(dict.fromkeys(re.split(r"[\s,;]+", request.form.get("epost", "").strip())))
    epost = [e for e in epost if e]
    ugyldige = [e for e in epost if not EPOST.fullmatch(e)]
    if not navn:
        flash("Ikke lagret: tråden må ha et navn.")
    if ugyldige:
        flash(f"Ikke lagret: ugyldig e-postadresse: {', '.join(ugyldige)}")
        navn = ""
    return navn, epost


def ledig_id(navn, opptatt):
    """'Bjørn Åse' -> 'bjorn-ase', med tall bak hvis den er tatt. Brukes som filnavn."""
    tekst = navn.lower().replace("ø", "o").replace("æ", "ae")
    tekst = unicodedata.normalize("NFKD", tekst).encode("ascii", "ignore").decode()
    grunn = re.sub(r"[^a-z0-9]+", "-", tekst).strip("-") or "traad"
    forslag, nummer = grunn, 2
    while forslag in opptatt:
        forslag, nummer = f"{grunn}-{nummer}", nummer + 1
    return forslag


if __name__ == "__main__":
    if not PASSORD:
        sys.exit("SITE_PASSWORD mangler i .env")
    serve(app, host="127.0.0.1", port=8090)
