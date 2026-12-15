"""Det nettsiden og den daglige jobben har til felles: filstier, .env, JSON-filer og tid."""
import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROT = Path(__file__).resolve().parent
DATA = ROT / "data"
TRAADER = DATA / "threads.json"     # alle trådene
RESULTATER = DATA / "results"       # <tråd-id>.json: alle treff for tråden
INNBOKS = DATA / "inbox"            # <tråd-id>.json: nye treff fra Claude, før de er kontrollert
POTT = DATA / "pool"                # ÅÅÅÅ-MM-DD.json: dagens søkesvar
CACHE = DATA / "cache"              # lister som sjelden endrer seg
KVOTE = DATA / "kvote.json"         # dagens MCP-kall
KJORINGER = DATA / "runs.log"       # én JSON-linje per kjøring
INNSTILLINGER = DATA / "innstillinger.json"   # når e-posten sendes, og når treff fjernes
UTSENDING = DATA / "utsending.json"           # <tråd-id>: siste e-post, og feil

STANDARD = {
    "epost": {"hyppighet": "daglig", "klokkeslett": "07:00", "ukedag": 0},   # daglig, annenhver, ukentlig
    "fjern": {"maate": "ukentlig", "ukedag": 1, "dager": 14},              # ukentlig eller dager
}
HYPPIGHET_DAGER = {"daglig": 1, "annenhver": 2}

MAKS_KALL = 90                      # per døgn. Gratisnøkkelen har 100.
MAKS_PER_MINUTT = 25                # Gratisnøkkelen har 30.


def naa():
    """Norsk tid. Serveren går på UTC, og kvoten nullstilles ved midnatt norsk tid."""
    return datetime.now(ZoneInfo("Europe/Oslo"))


def i_dag():
    return naa().date().isoformat()


def les_innstillinger():
    lagret = les_json(INNSTILLINGER, {})
    return {del_: STANDARD[del_] | lagret.get(del_, {}) for del_ in STANDARD}


def vises_fra(dag, fjern=None):
    """Første dag nettsiden viser treff fra.

    ukentlig: treffene fra uka før forsvinner på valgt ukedag. Med tirsdag vises forrige uke også på mandag.
    dager: treff eldre enn så mange dager forsvinner.
    """
    fjern = fjern or STANDARD["fjern"]
    if fjern["maate"] == "dager":
        return dag - timedelta(days=fjern["dager"] - 1)
    mandag = dag - timedelta(days=dag.weekday())
    return mandag - timedelta(days=7) if dag.weekday() < fjern["ukedag"] else mandag


def neste_epost(epost, sist_sendt, naa_):
    """Når neste e-post skal gå. sist_sendt er datoen den forrige gikk, eller None."""
    time_, minutt = map(int, epost["klokkeslett"].split(":"))
    if epost["hyppighet"] == "ukentlig":
        dag = sist_sendt + timedelta(days=1) if sist_sendt else naa_.date()
        dag += timedelta(days=(epost["ukedag"] - dag.weekday()) % 7)
    else:
        dag = sist_sendt + timedelta(days=HYPPIGHET_DAGER[epost["hyppighet"]]) if sist_sendt else naa_.date()
    return datetime.combine(dag, datetime.min.time(), naa_.tzinfo).replace(hour=time_, minute=minutt)


def les_json(sti, standard):
    try:
        return json.loads(sti.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return standard


def skriv_json(sti, innhold):
    """Skriver til en midlertidig fil og bytter navn, så ingen leser en halvskrevet fil."""
    sti.parent.mkdir(parents=True, exist_ok=True)
    fd, midlertidig = tempfile.mkstemp(dir=sti.parent, prefix=f".{sti.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fil:
            json.dump(innhold, fil, ensure_ascii=False, indent=1)
        os.replace(midlertidig, sti)
    except BaseException:
        os.unlink(midlertidig)
        raise


@contextmanager
def laas(sti):
    """Hold denne mens du leser, endrer og skriver en fil, så nettsiden og jobben ikke sletter hverandres endringer."""
    sti.parent.mkdir(parents=True, exist_ok=True)
    with open(sti.parent / f".{sti.name}.lock", "w") as fil:
        fcntl.flock(fil, fcntl.LOCK_EX)
        yield


def les_env(navn):
    """Henter en verdi fra .env. Gir tom tekst hvis den mangler eller fortsatt er BYTT_MEG."""
    for linje in (ROT / ".env").read_text(encoding="utf-8").splitlines():
        nokkel, _, verdi = linje.partition("=")
        if nokkel.strip() == navn:
            verdi = verdi.strip()
            return "" if verdi == "BYTT_MEG" else verdi
    return ""


def endre_treff(traad_id, treff_ider, **endringer):
    """Oppdaterer de valgte treffene i results-fila til tråden."""
    sti = RESULTATER / f"{traad_id}.json"
    with laas(sti):
        treff = les_json(sti, [])
        for t in treff:
            if t["id"] in treff_ider:
                t.update(endringer)
        skriv_json(sti, treff)


def les_kjoringer():
    """Alle kjøringer fra runs.log, eldste først."""
    if not KJORINGER.exists():
        return []
    return [json.loads(linje) for linje in KJORINGER.read_text(encoding="utf-8").splitlines() if linje]


def kall_i_dag():
    """Dagens MCP-kall som liste av {tid, verktoy, argumenter}."""
    kvote = les_json(KVOTE, {})
    return kvote.get("kall", []) if kvote.get("dato") == i_dag() else []
