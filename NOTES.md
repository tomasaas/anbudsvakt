# Notater

Det som er spesielt for serveren anbudsvakta kjører på (andre tjenester, porter, domener), står i `SERVER.md`. Den fila ligger bare på serveren og kommer ikke med i git.

## Valg

- **E-posten sendes av `job.py`, ikke av Claude.** Da trenger Claude ingen Bash, og tekst i et anbud kan ikke styre hva som sendes til hvem.
- **Kvoten håndheves av en hook, ikke av prompten.** Grensen på 90 gir slakk til de 100 i gratisnøkkelen. Dokumentasjonen sier ikke om oppkobling også teller.
- **Jobben søker også på gårsdagen.** Kl. 06:17 er lite publisert samme dag, så «nye i dag» alene ville mistet det meste.
- **`claude -p` kjører uten `--restricted`.** Det flagget hopper over servere lagt til med `claude mcp add`. Sperrene i `run.sh` er testet uten.
- **E-posten har egen timer som går hvert 5. minutt.** Nettsiden kan ikke endre systemd-timere, så klokkeslettet ligger i `data/innstillinger.json` og leses av `varsling.py`. Søket går fortsatt daglig, fordi det bare ser på i dag og i går.
