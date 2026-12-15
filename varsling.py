#!/usr/bin/env python3
"""Sender e-post med nye treff når innstillingene sier det. Startes hvert 5. minutt av anbudsvakt-epost.timer.

Hver tråd får sin egen e-post. Den neste går ved valgt klokkeslett, én, to eller sju dager etter den forrige.
Feiler den, prøves den igjen om en time.
"""
import fcntl
import sys
from datetime import date, datetime, timedelta

import send_mail
from felles import (DATA, RESULTATER, TRAADER, UTSENDING, endre_treff, laas, les_innstillinger, les_json,
                    naa, neste_epost, skriv_json)

NY_FORSOK = timedelta(hours=1)


def send_ventende(traad):
    """Sender treff som ikke er sendt ennå, også fra tidligere kjøringer der e-posten feilet."""
    sti = RESULTATER / f"{traad['id']}.json"
    ventende = [t for t in les_json(sti, []) if t["venter_epost"] and not t.get("kvittert")]
    if not ventende or not traad["epost"]:
        return 0
    send_mail.send_treff(traad, ventende)
    endre_treff(traad["id"], {t["id"] for t in ventende}, venter_epost=False)
    return len(ventende)


def neste_for(traad_id, epost, tid):
    """Når tråden får neste e-post, med ny-forsøk etter feil."""
    status = les_json(UTSENDING, {}).get(traad_id, {})
    sist = date.fromisoformat(status["sist_sendt"]) if status.get("sist_sendt") else None
    neste = neste_epost(epost, sist, tid)
    if status.get("prov_igjen"):
        neste = max(neste, datetime.fromisoformat(status["prov_igjen"]))
    return neste


def kjor(tid=None):
    """Sender til trådene som står for tur. Venter til morgenjobben er ferdig, så dagens treff kommer med."""
    with open(DATA / ".jobb.lock", "a") as jobb:
        try:
            fcntl.flock(jobb, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return
    tid = tid or naa()
    epost = les_innstillinger()["epost"]
    for traad in les_json(TRAADER, []):
        if not (traad["aktiv"] and traad["epost"]) or tid < neste_for(traad["id"], epost, tid):
            continue
        try:
            antall = send_ventende(traad)
            ny = {"sist_sendt": tid.date().isoformat(), "antall": antall}
            if antall:
                print(f"{traad['navn']}: sendte {antall} treff")
        except Exception as e:   # en feil i én tråd skal ikke stoppe de andre
            ny = les_json(UTSENDING, {}).get(traad["id"], {}) | {
                "feil": f"E-posten til {traad['navn']} feilet: {e}",
                "prov_igjen": (tid + NY_FORSOK).isoformat(timespec="minutes")}
            print(ny["feil"], file=sys.stderr)
        with laas(UTSENDING):
            skriv_json(UTSENDING, les_json(UTSENDING, {}) | {traad["id"]: ny})


def status(traader):
    """{tråd-id: {neste, sist_sendt, feil}} for trådene som får e-post, til nettsiden."""
    epost, tid, alle = les_innstillinger()["epost"], naa(), les_json(UTSENDING, {})
    return {t["id"]: alle.get(t["id"], {}) | {"neste": max(neste_for(t["id"], epost, tid), tid)}
            for t in traader if t["aktiv"] and t["epost"]}


if __name__ == "__main__":
    DATA.mkdir(exist_ok=True)
    with open(DATA / ".varsling.lock", "w") as fil:
        try:
            fcntl.flock(fil, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit(0)   # forrige runde holder fortsatt på
        kjor()
