#!/usr/bin/env python3
"""Vakt foran anbudsregisteret. Claude Code kjører den før og etter hvert MCP-kall (job_settings.json).

Før:   stopper kallet hvis svaret allerede er lagret eller døgnkvoten er brukt opp. Ellers telles det,
       og venter først hvis det har gått for mange kall det siste minuttet.
Etter: lagrer søkesvar i dagens pott og faste lister i cachen.

Slik holdes kvoten uansett hva språkmodellen finner på.
"""
import fcntl
import hashlib
import json
import sys
import time
from datetime import datetime

from felles import (CACHE, DATA, KVOTE, MAKS_KALL, MAKS_PER_MINUTT, POTT, i_dag, kall_i_dag, les_json, naa,
                    skriv_json)

FASTE_LISTER = {"liste_bransjer", "liste_steder", "sok_cpv"}   # lagres en uke (ryddes i job.py)
SOK = {"nye_anbud_i_dag", "sok_anbud"}                         # lagres i dagens pott


def cachefil(verktoy, argumenter):
    if not argumenter:
        return CACHE / f"{verktoy}.json"
    return CACHE / f"{verktoy}-{hashlib.sha256(som_nokkel(argumenter).encode()).hexdigest()[:10]}.json"


def som_nokkel(argumenter):
    return json.dumps(argumenter, sort_keys=True, ensure_ascii=False)


def for_kall(verktoy, argumenter):
    """Returnerer (tillatt, melding til Claude, sekunder å vente før vi spør igjen)."""
    if verktoy in FASTE_LISTER and cachefil(verktoy, argumenter).exists():
        return False, f"Ikke nødvendig: svaret ligger i {cachefil(verktoy, argumenter)}. Les filen.", 0

    pott = POTT / f"{i_dag()}.json"
    if verktoy in SOK and f"{verktoy} {som_nokkel(argumenter)}" in les_json(pott, {}):
        return False, f"Ikke nødvendig: samme søk er gjort i dag og ligger i {pott}. Les filen.", 0

    kall = kall_i_dag()
    if len(kall) >= MAKS_KALL:
        return False, f"Døgnkvoten på {MAKS_KALL} kall er brukt opp. Ikke prøv igjen. Skriv filene med det du har.", 0
    vent = sekunder_til_ledig(kall)
    if vent > 0:
        return False, "", vent
    kall.append({"tid": naa().isoformat(timespec="seconds"), "verktoy": verktoy, "argumenter": argumenter})
    skriv_json(KVOTE, {"dato": i_dag(), "kall": kall})
    return True, f"MCP-kall {len(kall)} av maks {MAKS_KALL} i dag.", 0


def sekunder_til_ledig(kall):
    """Hvor lenge det er til det har gått færre enn MAKS_PER_MINUTT kall de siste 60 sekundene."""
    if len(kall) < MAKS_PER_MINUTT:
        return 0
    return 60 - (naa() - datetime.fromisoformat(kall[-MAKS_PER_MINUTT]["tid"])).total_seconds()


def etter_kall(verktoy, argumenter, svar):
    svar = pakk_ut(svar)
    if isinstance(svar, dict) and "feil" in svar:   # feilmeldinger skal ikke lagres
        return
    if verktoy in FASTE_LISTER:
        skriv_json(cachefil(verktoy, argumenter), svar)
    elif verktoy in SOK:
        sti = POTT / f"{i_dag()}.json"
        skriv_json(sti, les_json(sti, {}) | {f"{verktoy} {som_nokkel(argumenter)}": svar})


def pakk_ut(svar):
    """MCP-svar er JSON pakket inn som tekst. Pakk ut, så filene blir lesbare."""
    if isinstance(svar, list) and len(svar) == 1 and isinstance(svar[0], dict) and "text" in svar[0]:
        svar = svar[0]["text"]
    if isinstance(svar, str):
        try:
            return json.loads(svar)
        except ValueError:
            pass
    return svar


def main():
    hendelse = json.load(sys.stdin)
    verktoy = hendelse["tool_name"].rsplit("__", 1)[-1]
    argumenter = hendelse.get("tool_input") or {}

    DATA.mkdir(exist_ok=True)
    vent = 1
    while vent > 0:
        with open(DATA / ".kvote.lock", "w") as laas:   # kall kan gå parallelt
            fcntl.flock(laas, fcntl.LOCK_EX)
            if hendelse["hook_event_name"] == "PostToolUse":
                return etter_kall(verktoy, argumenter, hendelse.get("tool_response"))
            tillatt, melding, vent = for_kall(verktoy, argumenter)
        time.sleep(max(vent, 0))   # låsen er sluppet, så andre kall kan bli ferdige imens

    svar = {"hookEventName": "PreToolUse"}
    if tillatt:
        svar["additionalContext"] = melding
    else:
        svar |= {"permissionDecision": "deny", "permissionDecisionReason": melding}
    print(json.dumps({"hookSpecificOutput": svar}))


if __name__ == "__main__":
    try:
        main()
    except Exception as feil:
        print(f"mcp_vakt.py feilet: {feil!r}", file=sys.stderr)
        sys.exit(2)   # 2 = stopp kallet. Andre koder ville sluppet det gjennom uten å telle.
