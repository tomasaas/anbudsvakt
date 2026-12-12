# Anbudsvakt

Finner nye offentlige anbud hver morgen og sender dem på e-post. Du skriver med egne ord hva du er ute etter, og Claude leser dagens anbud fra [Anbudsregisteret.no](https://anbudsregisteret.no) og velger ut dem som passer.

```
06:17  run.sh ─▶ job.py start ─▶ claude -p ─▶ job.py slutt ─▶ e-post
                                    │              │
                          anbudsregisteret.no    data/ ◀──▶ app.py ◀── Caddy ◀── nettleser
                           (maks 90 kall/døgn)
```

Nettsiden og jobben deler bare filene i `data/`. Nettsiden starter aldri Claude.

En **tråd** er en søkeprofil: navn, instruks, e-postmottakere, og aktiv eller på pause.

## Første oppsett

1. **Nøkler:** `nano ~/anbudsvakt/.env`
   - `ANBUD_API_KEY`: gratis fra https://anbudsregisteret.no/api-nokler
   - `SMTP_USER`, `SMTP_PASS`, `MAIL_FROM`: e-postkontoen 
   - `SITE_PASSWORD`: er laget for deg. Bytt den gjerne, og kjør `systemctl restart anbudsvakt-web`.
2. **DNS:** `anbud.eksempel.no` skal ha en A-post til `<serverens IP>` og ingen AAAA-post. Kjør så `systemctl reload caddy`, så hentes HTTPS-sertifikatet med en gang.
3. **E-post:** `python3 send_mail.py --test din@adresse.no`
4. **Mottakere:** legg dem inn under Tråder på https://anbud.eksempel.no

## Daglig bruk

| | |
|---|---|
| Kjør jobben nå | `~/anbudsvakt/run.sh` |
| Neste kjøring | `systemctl list-timers anbudsvakt-jobb` |
| Kjøringer, én linje hver | `data/runs.log` |
| Hele utskriften fra jobben | `data/logs/ÅÅÅÅ-MM-DD.log` |
| Logg for nettsiden | `journalctl -u anbudsvakt-web` |
| MCP-kallene i dag | `data/kvote.json` |
| Sjekk MCP-koblingen | `ANBUD_API_KEY=ar_... claude mcp list` (fra denne mappa) |
| Tester | `python3 tests/test_anbudsvakt.py` |

Under Resultater kan du kvittere treff du er ferdig med. De skjules, men blir liggende i `data/results/`, så jobben ikke finner dem på nytt. De kan hentes tilbake under «Kvitterte».

Treffene hoper seg opp gjennom uka. Hver tirsdag (fra midnatt) skjules treffene fra uka før, så mandagen kan brukes til å se over dem. Også de blir liggende i `data/results/`.

Kjører du jobben flere ganger samme dag, brukes dagens lagrede søkesvar på nytt. Kvoten gjelder hele døgnet.

## Filer

| Fil | Hva |
|---|---|
| `app.py`, `templates/`, `static/` | Nettsiden |
| `run.sh` | Den daglige jobben, med tilgangene Claude får |
| `job_prompt.md` | Det Claude får beskjed om. Endre denne for å endre hvordan jobben leter. |
| `job.py` | Før og etter Claude: oppdraget, kontroll av treff, lagring, e-post og logg |
| `mcp_vakt.py`, `job_settings.json` | Teller MCP-kall, stopper på 90 per døgn, holder farten under 30 i minuttet, og lagrer svar som kan brukes på nytt |
| `send_mail.py` | E-post |
| `felles.py`, `visning.py` | Filer, `.env` og tid. Datoer og beløp på norsk. |
| `deploy/` | Tjenestene for systemd og siten for Caddy |
| `NOTES.md` | Hva annet som kjører på serveren, og valg som er tatt |

I `data/` (ikke i git): `threads.json` (tråder), `results/<tråd>.json` (treff), `runs.log`, `pool/` (dagens søkesvar), `cache/` (faste lister, én uke), `inbox/` (treff fra Claude før kontroll) og `logs/`.

## Sikkerhet

Anbudstekst er skrevet av fremmede og kan inneholde instrukser til Claude. Derfor:

- Claude har ingen Bash, kan bare skrive i `data/inbox/`, og får ikke lese `.env` eller e-postadressene.
- `job.py` forkaster treff som ikke finnes i søkesvarene, og lenker til andre steder enn anbudsregisteret.no.
- `job.py` sender e-posten, ikke Claude.

## Feilsøking

- **Jobben feiler:** se `feil` i siste linje av `data/runs.log`, og så `data/logs/`.
- **E-posten feilet:** treffene venter og sendes ved neste kjøring.
- **Claude er logget ut:** kjør `claude` i terminalen og logg inn.
- **`anbud.eksempel.no` svarer ikke:** sjekk at `/etc/caddy/sites/anbud.caddy` finnes, og at `/etc/caddy/Caddyfile` har linja `import /etc/caddy/sites/*.caddy`.

## Ny server

```
apt install python3-flask python3-waitress
git clone <repo> /root/anbudsvakt && cd /root/anbudsvakt
cp .env.example .env && chmod 600 .env && mkdir data
claude mcp add --transport http anbudsregisteret https://anbudsregisteret.no/mcp --header 'Authorization: Bearer ${ANBUD_API_KEY}'
systemctl enable --now /root/anbudsvakt/deploy/anbudsvakt-web.service
systemctl link /root/anbudsvakt/deploy/anbudsvakt-jobb.service
systemctl enable --now /root/anbudsvakt/deploy/anbudsvakt-jobb.timer
install -D -m 644 deploy/anbud.caddy /etc/caddy/sites/anbud.caddy
caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy
```
