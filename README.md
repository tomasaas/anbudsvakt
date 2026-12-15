# Anbudsvakt

Finner nye offentlige anbud hver morgen og sender dem på e-post, daglig, annen hver dag eller ukentlig. Du skriver med egne ord hva du er ute etter, og Claude leser dagens anbud fra [Anbudsregisteret.no](https://anbudsregisteret.no) og velger ut dem som passer.

```
06:17  run.sh ─▶ job.py start ─▶ claude -p ─▶ job.py slutt
                                    │              │
                          anbudsregisteret.no    data/ ◀──▶ app.py ◀── Caddy ◀── nettleser
                           (maks 90 kall/døgn)     │
hvert 5. min                               varsling.py ─▶ e-post (når Innstillinger sier det)
```

Nettsiden og jobben deler bare filene i `data/`. Nettsiden starter aldri Claude.

En **tråd** er en søkeprofil: navn, instruks, e-postmottakere, og aktiv eller på pause.

## Første oppsett

1. **Nøkler:** `nano ~/anbudsvakt/.env`
   - `ANBUD_API_KEY`: gratis fra https://anbudsregisteret.no/api-nokler
   - `SMTP_SERVER`, `SMTP_USER`, `SMTP_PASS`, `MAIL_FROM`: e-postkontoen som skal sende
   - `SITE_PASSWORD`: er laget for deg. Bytt den gjerne, og kjør `systemctl restart anbudsvakt-web`.
2. **Domene:** kopier `deploy/anbud.caddy.example` til `/etc/caddy/sites/anbud.caddy` og skriv inn ditt eget domene. Domenet skal ha en A-post til serverens IP-adresse. Kjør så `systemctl reload caddy`, så hentes HTTPS-sertifikatet med en gang.
3. **E-post:** `python3 send_mail.py --test din@adresse.no`
4. **Mottakere:** legg dem inn under Tråder på nettsiden (domenet fra punkt 2).

## Daglig bruk

| | |
|---|---|
| Kjør jobben nå | `~/anbudsvakt/run.sh` |
| Neste kjøring | `systemctl list-timers 'anbudsvakt-*'` |
| Neste e-post | under Innstillinger på nettsiden |
| Send e-post som står for tur, nå | `python3 varsling.py` |
| Logg for e-posten | `journalctl -u anbudsvakt-epost` |
| Kjøringer, én linje hver | `data/runs.log` |
| Hele utskriften fra jobben | `data/logs/ÅÅÅÅ-MM-DD.log` |
| Logg for nettsiden | `journalctl -u anbudsvakt-web` |
| MCP-kallene i dag | `data/kvote.json` |
| Sjekk MCP-koblingen | `ANBUD_API_KEY=ar_... claude mcp list` (fra denne mappa) |
| Tester | `python3 tests/test_anbudsvakt.py` |

Under Resultater kan du kvittere treff du er ferdig med. De skjules, men blir liggende i `data/results/`, så jobben ikke finner dem på nytt. De kan hentes tilbake under «Kvitterte».

Under Innstillinger velger du:

- **Når e-posten kommer:** daglig, annen hver dag eller ukentlig (på en ukedag), og klokkeslettet. Hver tråd får én e-post med alle treff siden forrige gang. Ingen nye treff, ingen e-post. Søket kjører fortsatt hver morgen kl. 06:17, så ingen dager blir hoppet over.
- **Når treff fjernes fra Resultater:** hver uke på en fast dag (standard: tirsdag, så mandagen kan brukes til å se over forrige uke), eller etter et antall dager. Treffene blir liggende i `data/results/`, så jobben ikke finner dem på nytt.

Kjører du jobben flere ganger samme dag, brukes dagens lagrede søkesvar på nytt. Kvoten gjelder hele døgnet.

## Filer

| Fil | Hva |
|---|---|
| `app.py`, `templates/`, `static/` | Nettsiden |
| `run.sh` | Den daglige jobben, med tilgangene Claude får |
| `job_prompt.md` | Det Claude får beskjed om. Endre denne for å endre hvordan jobben leter. |
| `job.py` | Før og etter Claude: oppdraget, kontroll av treff, lagring og logg |
| `varsling.py` | Sender e-post når innstillingene sier det. Venter til morgenjobben er ferdig. |
| `mcp_vakt.py`, `job_settings.json` | Teller MCP-kall, stopper på 90 per døgn, holder farten under 30 i minuttet, og lagrer svar som kan brukes på nytt |
| `send_mail.py` | E-post |
| `felles.py`, `visning.py` | Filer, `.env` og tid. Datoer og beløp på norsk. |
| `deploy/` | Tjenestene for systemd og siten for Caddy |
| `NOTES.md` | Valg som er tatt |
| `.env`, `SERVER.md`, `/etc/caddy/sites/anbud.caddy` | Hemmeligheter, domene og serveroppsett. Bare på serveren, ikke i git. |

I `data/` (ikke i git): `threads.json` (tråder), `innstillinger.json`, `utsending.json` (siste e-post og feil per tråd), `results/<tråd>.json` (treff), `runs.log`, `pool/` (dagens søkesvar), `cache/` (faste lister, én uke), `inbox/` (treff fra Claude før kontroll) og `logs/`.

## Sikkerhet

Anbudstekst er skrevet av fremmede og kan inneholde instrukser til Claude. Derfor:

- Claude har ingen Bash, kan bare skrive i `data/inbox/`, og får ikke lese `.env` eller e-postadressene.
- `job.py` forkaster treff som ikke finnes i søkesvarene, og lenker til andre steder enn anbudsregisteret.no.
- `varsling.py` sender e-posten, ikke Claude.

## Feilsøking

- **Jobben feiler:** se `feil` i siste linje av `data/runs.log`, og så `data/logs/`.
- **E-posten feilet:** feilen vises under Resultater og Innstillinger. Den prøves igjen hver time til den går.
- **Claude er logget ut:** kjør `claude` i terminalen og logg inn.
- **Nettsiden svarer ikke:** sjekk at `/etc/caddy/sites/anbud.caddy` finnes, og at `/etc/caddy/Caddyfile` har linja `import /etc/caddy/sites/*.caddy`.

## Ny server

```
apt install python3-flask python3-waitress
git clone <repo> /root/anbudsvakt && cd /root/anbudsvakt
cp .env.example .env && chmod 600 .env && mkdir data
claude mcp add --transport http anbudsregisteret https://anbudsregisteret.no/mcp --header 'Authorization: Bearer ${ANBUD_API_KEY}'
systemctl enable --now /root/anbudsvakt/deploy/anbudsvakt-web.service
systemctl link /root/anbudsvakt/deploy/anbudsvakt-jobb.service
systemctl enable --now /root/anbudsvakt/deploy/anbudsvakt-jobb.timer
systemctl link /root/anbudsvakt/deploy/anbudsvakt-epost.service
systemctl enable --now /root/anbudsvakt/deploy/anbudsvakt-epost.timer
install -D -m 644 deploy/anbud.caddy.example /etc/caddy/sites/anbud.caddy   # og skriv inn domenet
caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy
```
