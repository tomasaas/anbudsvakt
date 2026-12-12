"""Det nettsiden og den daglige jobben har til felles: filstier, .env, JSON-filer og tid."""
import json
import os
import tempfile
from datetime import datetime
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

MAKS_KALL = 90                      # per døgn. Gratisnøkkelen har 100.
MAKS_PER_MINUTT = 25                # Gratisnøkkelen har 30.


def naa():
    """Norsk tid. Serveren går på UTC, og kvoten nullstilles ved midnatt norsk tid."""
    return datetime.now(ZoneInfo("Europe/Oslo"))


def i_dag():
    return naa().date().isoformat()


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


def les_env(navn):
    """Henter en verdi fra .env. Gir tom tekst hvis den mangler eller fortsatt er BYTT_MEG."""
    for linje in (ROT / ".env").read_text(encoding="utf-8").splitlines():
        nokkel, _, verdi = linje.partition("=")
        if nokkel.strip() == navn:
            verdi = verdi.strip()
            return "" if verdi == "BYTT_MEG" else verdi
    return ""


def les_kjoringer():
    """Alle kjøringer fra runs.log, eldste først."""
    if not KJORINGER.exists():
        return []
    return [json.loads(linje) for linje in KJORINGER.read_text(encoding="utf-8").splitlines() if linje]


def kall_i_dag():
    """Dagens MCP-kall som liste av {tid, verktoy, argumenter}."""
    kvote = les_json(KVOTE, {})
    return kvote.get("kall", []) if kvote.get("dato") == i_dag() else []
