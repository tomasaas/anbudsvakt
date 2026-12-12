#!/usr/bin/env python3
"""Det som skjer før og etter Claude i den daglige jobben. Kalles av run.sh.

python3 job.py start        sjekker at alt er klart, og skriver ut dagens oppdrag til Claude
python3 job.py slutt KODE   kontrollerer Claudes treff, lagrer dem, sender e-post og skriver runs.log
"""
import json
import sys
import time
from datetime import timedelta

import send_mail
from felles import (CACHE, DATA, INNBOKS, KJORINGER, MAKS_KALL, POTT, RESULTATER, TRAADER,
                    endre_treff, i_dag, kall_i_dag, laas, les_env, les_json, naa, skriv_json)

JOBB = DATA / "jobb.json"   # det «slutt» må vite om kjøringen som «start» begynte på
DAG = 24 * 60 * 60


def start():
    kjoring = naa().strftime("%Y-%m-%dT%H:%M:%S")
    rydd()

    traader = [t for t in les_json(TRAADER, []) if t["aktiv"] and t["prompt"].strip()]
    brukt = len(kall_i_dag())
    if not les_env("ANBUD_API_KEY"):
        avbryt(kjoring, "ANBUD_API_KEY mangler i .env. Lag en gratis nøkkel på https://anbudsregisteret.no/api-nokler")
    if not traader:
        avbryt(kjoring, "Ingen aktive tråder med instruksjonsprompt")
    if brukt >= MAKS_KALL:
        avbryt(kjoring, f"Døgnkvoten på {MAKS_KALL} MCP-kall er allerede brukt")

    skriv_json(JOBB, {"kjoring": kjoring, "kall_for": brukt, "traader": [t["id"] for t in traader]})
    print(json.dumps({
        "dato_i_dag": i_dag(),
        "dato_i_gaar": (naa().date() - timedelta(days=1)).isoformat(),
        "mcp_kall_igjen": MAKS_KALL - brukt,
        "pott_fil": str(POTT / f"{i_dag()}.json"),
        "traader": [{
            "id": t["id"],
            "navn": t["navn"],
            "instruks": t["prompt"],
            "skriv_til": str(INNBOKS / f"{t['id']}.json"),
            "allerede_funnet": [treff["id"] for treff in les_json(RESULTATER / f"{t['id']}.json", [])],
        } for t in traader],
    }, ensure_ascii=False, indent=1))


def rydd():
    """Tømmer innboksen og sletter gammel cache, pott og logg."""
    for mappe, dager in [(INNBOKS, 0), (CACHE, 6.5), (POTT, 30), (DATA / "logs", 90)]:
        mappe.mkdir(parents=True, exist_ok=True)
        for fil in mappe.iterdir():
            if fil.stat().st_mtime < time.time() - dager * DAG:
                fil.unlink()


def avbryt(kjoring, feil):
    loggfor(kjoring, 0, {}, [feil])
    sys.exit(1)


def slutt(claude_kode):
    jobb = les_json(JOBB, {})
    feil = [] if claude_kode == 0 else [f"Claude avsluttet med kode {claude_kode}, se data/logs/"]
    pott = POTT / f"{jobb['kjoring'][:10]}.json"
    pott_tekst = pott.read_text(encoding="utf-8") if pott.exists() else ""

    nye = {}
    for traad in les_json(TRAADER, []):
        if traad["id"] not in jobb["traader"]:
            continue
        try:
            nye[traad["id"]] = lagre_nye_treff(traad, jobb["kjoring"], pott_tekst, feil)
            send_ventende(traad)
        except Exception as e:   # en feil i én tråd skal ikke stoppe de andre
            feil.append(f"{traad['navn']}: {e}")

    loggfor(jobb["kjoring"], len(kall_i_dag()) - jobb["kall_for"], nye, feil)
    sys.exit(1 if feil else 0)


def lagre_nye_treff(traad, kjoring, pott_tekst, feil):
    """Flytter Claudes treff fra innboksen til results-fila, uten duplikater. Returnerer antall nye."""
    innboks = les_json(INNBOKS / f"{traad['id']}.json", None)
    if innboks is None:
        feil.append(f"{traad['navn']}: Claude leverte ingen resultatfil")
        return 0

    sti = RESULTATER / f"{traad['id']}.json"
    with laas(sti):
        treff = les_json(sti, [])
        kjente = {t["id"] for t in treff}
        nye = []
        for kandidat in innboks:
            t = rens(kandidat)
            if not t["id"] or f'"{t["id"]}"' not in pott_tekst:   # finnes ikke i noe søkesvar: ikke stol på det
                feil.append(f"{traad['navn']}: forkastet treff som ikke finnes i søkesvarene: {t['id'] or 'uten id'}")
            elif t["id"] not in kjente:
                kjente.add(t["id"])
                nye.append(t | {"kjoring": kjoring, "venter_epost": bool(traad["epost"]), "kvittert": False})
        if nye:
            skriv_json(sti, nye + treff)
    return len(nye)


def rens(kandidat):
    """Beholder bare feltene vi kjenner, i formatet nettsiden og e-posten venter."""
    def tekst(felt, maks=300):
        return " ".join(str(kandidat.get(felt) or "").split())[:maks]

    verdi, url = kandidat.get("estimert_verdi"), tekst("url")
    return {
        "id": tekst("id"),
        "tittel": tekst("tittel") or "Uten tittel",
        "oppdragsgiver": tekst("oppdragsgiver"),
        "sted": tekst("sted"),
        "frist": tekst("frist"),
        "estimert_verdi": verdi if isinstance(verdi, (int, float)) else None,
        "url": url if url.startswith("https://anbudsregisteret.no/") else "",
        "begrunnelse": tekst("begrunnelse", 600),
    }


def send_ventende(traad):
    """Sender treff som ikke er sendt ennå, også fra tidligere kjøringer der e-posten feilet."""
    sti = RESULTATER / f"{traad['id']}.json"
    ventende = [t for t in les_json(sti, []) if t["venter_epost"] and not t.get("kvittert")]
    if not ventende or not traad["epost"]:
        return
    send_mail.send_treff(traad, ventende)
    endre_treff(traad["id"], {t["id"] for t in ventende}, venter_epost=False)


def loggfor(kjoring, kall, nye, feil):
    linje = json.dumps({"tid": kjoring, "kall": kall, "nye": nye, "feil": feil}, ensure_ascii=False)
    with open(KJORINGER, "a", encoding="utf-8") as fil:
        fil.write(linje + "\n")
    print(linje, file=sys.stderr)


if __name__ == "__main__":
    if sys.argv[1:] == ["start"]:
        start()
    elif len(sys.argv) == 3 and sys.argv[1] == "slutt":
        slutt(int(sys.argv[2]))
    else:
        sys.exit(__doc__)
