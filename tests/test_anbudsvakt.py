"""Kjør:  python3 tests/test_anbudsvakt.py

Testene bruker en midlertidig kopi av koden, så de rører verken ekte data, kvote eller e-post.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

KOPI = Path(tempfile.mkdtemp(prefix="anbudsvakt-test-")) / "kopi"
shutil.copytree(Path(__file__).resolve().parent.parent, KOPI, ignore=shutil.ignore_patterns("data", ".git", ".env"))
(KOPI / ".env").write_text("SITE_PASSWORD=test$pass#ord\nSMTP_SERVER=BYTT_MEG\nSMTP_USER=BYTT_MEG\nANBUD_API_KEY=ar_test\n")
sys.path.insert(0, str(KOPI))

import app
import felles
import job
import send_mail
import varsling
import visning

TRAAD = {"id": "tomas", "navn": "Tomas", "prompt": "plc", "epost": ["a@example.com"], "aktiv": True}


def tearDownModule():
    shutil.rmtree(KOPI.parent)


class MedTommeData(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(felles.DATA, ignore_errors=True)
        felles.DATA.mkdir()


class Kvotevakt(MedTommeData):
    def kall(self, hendelse, verktoy, argumenter=None, svar=None):
        inn = {"hook_event_name": hendelse, "tool_name": f"mcp__anbudsregisteret__{verktoy}",
               "tool_input": argumenter or {}, "tool_response": svar}
        ut = subprocess.run([sys.executable, KOPI / "mcp_vakt.py"], input=json.dumps(inn), text=True,
                            capture_output=True)
        self.assertEqual(ut.returncode, 0, ut.stderr)
        return "deny" if '"deny"' in ut.stdout else "ok"

    def gammelt(self, sekunder):
        return {"tid": (felles.naa() - timedelta(seconds=sekunder)).isoformat()}

    def test_venter_naar_minuttet_er_fullt(self):
        felles.skriv_json(felles.KVOTE, {"dato": felles.i_dag(), "kall": [self.gammelt(58)] * 25})
        start = time.monotonic()
        self.assertEqual(self.kall("PreToolUse", "hent_anbud"), "ok")
        self.assertGreater(time.monotonic() - start, 1.5)
        self.assertEqual(len(felles.kall_i_dag()), 26)

    def test_venter_ikke_naar_minuttet_har_plass(self):
        felles.skriv_json(felles.KVOTE, {"dato": felles.i_dag(), "kall": [self.gammelt(1)] * 24})
        start = time.monotonic()
        self.kall("PreToolUse", "hent_anbud")
        self.assertLess(time.monotonic() - start, 1)

    def test_stopper_etter_90_kall(self):
        felles.skriv_json(felles.KVOTE, {"dato": felles.i_dag(), "kall": [self.gammelt(3600)] * 89})
        self.assertEqual(self.kall("PreToolUse", "hent_anbud", {"id": "1"}), "ok")
        self.assertEqual(self.kall("PreToolUse", "hent_anbud", {"id": "2"}), "deny")
        self.assertEqual(len(felles.kall_i_dag()), 90)

    def test_ny_dag_nullstiller(self):
        felles.skriv_json(felles.KVOTE, {"dato": "2020-01-01", "kall": [{}] * 90})
        self.assertEqual(self.kall("PreToolUse", "hent_anbud"), "ok")
        self.assertEqual(len(felles.kall_i_dag()), 1)

    def test_lagrede_svar_hentes_ikke_paa_nytt(self):
        for verktoy in ("liste_steder", "nye_anbud_i_dag"):
            self.kall("PostToolUse", verktoy, svar=[{"type": "text", "text": '{"treff": []}'}])
            self.assertEqual(self.kall("PreToolUse", verktoy), "deny")
        self.assertEqual(self.kall("PreToolUse", "nye_anbud_i_dag", {"side": 2}), "ok")

    def test_feilsvar_lagres_ikke(self):
        self.kall("PostToolUse", "liste_steder", svar=[{"type": "text", "text": '{"feil": "kvoten er brukt"}'}])
        self.assertEqual(self.kall("PreToolUse", "liste_steder"), "ok")

    def test_krasj_stopper_kallet(self):
        ut = subprocess.run([sys.executable, KOPI / "mcp_vakt.py"], input="tull", text=True, capture_output=True)
        self.assertEqual(ut.returncode, 2)


class Jobb(MedTommeData):
    def slutt(self, treff, pott='{"id": "1"}, {"id": "2"}'):
        felles.skriv_json(felles.TRAADER, [TRAAD])
        felles.skriv_json(job.JOBB, {"kjoring": "2026-12-12T06:17:00", "kall_for": 0, "traader": ["tomas"]})
        felles.skriv_json(felles.INNBOKS / "tomas.json", treff)
        felles.POTT.mkdir(exist_ok=True)
        (felles.POTT / "2026-12-12.json").write_text(pott)
        with self.assertRaises(SystemExit):
            job.slutt(0)
        return felles.les_json(felles.RESULTATER / "tomas.json", []), felles.les_kjoringer()[-1]

    def test_lagrer_uten_duplikater_og_sender_ikke_selv(self):
        with mock.patch.object(send_mail, "send") as send:
            self.slutt([{"id": "1", "tittel": "A"}, {"id": "1", "tittel": "A"}])
            treff, kjoring = self.slutt([{"id": "1", "tittel": "A"}, {"id": "2", "tittel": "B"}])
            self.slutt([])
        self.assertEqual([t["id"] for t in treff], ["2", "1"])
        self.assertEqual([t["venter_epost"] for t in treff], [True, True])
        self.assertEqual(kjoring["nye"], {"tomas": 1})
        send.assert_not_called()   # varsling.py sender

    def test_kvittert_treff_kommer_ikke_tilbake(self):
        self.slutt([{"id": "1", "tittel": "A"}])
        felles.endre_treff("tomas", {"1"}, kvittert=True)
        treff, _ = self.slutt([{"id": "1", "tittel": "A"}])
        self.assertEqual([(t["id"], t["kvittert"]) for t in treff], [("1", True)])

    def test_forkaster_oppdiktede_treff_og_fremmede_lenker(self):
        with mock.patch.object(send_mail, "send"):
            treff, kjoring = self.slutt([{"id": "99"}, {"id": "1", "url": "javascript:alert(1)"}])
        self.assertEqual([(t["id"], t["url"]) for t in treff], [("1", "")])
        self.assertIn("99", kjoring["feil"][0])


class Nettside(MedTommeData):
    def setUp(self):
        super().setUp()
        self.klient = app.app.test_client()
        self.klient.post("/login", data={"passord": "test$pass#ord"}, base_url="https://x")

    def hent(self, sti, klient=None):
        return (klient or self.klient).get(sti, base_url="https://x")

    def post(self, sti, **data):
        return self.klient.post(sti, data=data, base_url="https://x", follow_redirects=True).text

    def test_krever_passord(self):
        ukjent = app.app.test_client()
        for sti in ("/", "/prompt", "/traader", "/innstillinger"):
            self.assertEqual(self.hent(sti, ukjent).status_code, 302)
            self.assertEqual(self.hent(sti).status_code, 200)
        with mock.patch("time.sleep"):
            svar = ukjent.post("/login", data={"passord": "feil"}, base_url="https://x")
        self.assertIn("Feil passord", svar.text)
        self.assertEqual(ukjent.post("/traader/ny", base_url="https://x").status_code, 302)
        self.assertFalse(felles.TRAADER.exists())

    def test_hele_livet_til_en_traad(self):
        self.post("/traader/ny", navn="Bjørn Åse", epost="a@example.com\nb@example.com, a@example.com")
        self.post("/prompt/bjorn-ase", prompt="<b>plc</b>\r\nNord-Norge")
        self.post("/traader/bjorn-ase/aktiv", aktiv="nei")
        self.assertIn("ugyldig", self.post("/traader/bjorn-ase", navn="Bjørn", epost="tull"))
        self.post("/traader/bjorn-ase", navn="Bjørn", epost="c@example.com")
        self.assertEqual(felles.les_json(felles.TRAADER, None), [{
            "id": "bjorn-ase", "navn": "Bjørn", "prompt": "<b>plc</b>\nNord-Norge",
            "epost": ["c@example.com"], "aktiv": False}])
        self.assertIn("&lt;b&gt;plc", self.hent("/prompt").text)
        self.post("/traader/bjorn-ase/slett")
        self.assertEqual(felles.les_json(felles.TRAADER, None), [])
        self.assertEqual(self.klient.post("/traader/finnes-ikke", data={"navn": "x"}, base_url="https://x").status_code, 404)

    def test_treff_fra_siste_kjoring_er_merket_ny(self):
        felt = {"tittel": "T", "oppdragsgiver": "", "sted": "", "frist": "", "estimert_verdi": 4000000,
                "url": "", "begrunnelse": ""}
        i_dag = felles.i_dag()
        felles.skriv_json(felles.TRAADER, [TRAAD])
        felles.skriv_json(felles.RESULTATER / "tomas.json", [
            felt | {"id": "3", "kjoring": f"{i_dag}T06:17:00"},
            felt | {"id": "2", "kjoring": f"{i_dag}T05:00:00"},
            felt | {"id": "1", "kjoring": "2020-01-01T06:17:00"}])   # for gammelt til å vises
        job.loggfor(f"{i_dag}T06:17:00", 12, {"tomas": 1}, [])
        side = self.hent("/").text
        self.assertEqual(side.count("<article>"), 2)
        self.assertEqual(side.count('class="merke ny"'), 1)
        self.assertIn(f"{visning.dato(i_dag)} kl. 06:17. MCP-kall brukt: 12.", side)


    def test_kvittering(self):
        felt = {"oppdragsgiver": "", "sted": "", "frist": "", "estimert_verdi": None, "url": "", "begrunnelse": "",
                "kjoring": felles.naa().isoformat(), "venter_epost": True}
        felles.skriv_json(felles.TRAADER, [TRAAD])
        felles.skriv_json(felles.RESULTATER / "tomas.json", [felt | {"id": i, "tittel": f"Anbud {i}"} for i in "123"])

        def kvitterte():
            return [t["id"] for t in felles.les_json(felles.RESULTATER / "tomas.json", []) if t.get("kvittert")]

        self.assertIn("Kvitter alle", self.hent("/").text)
        side = self.post("/treff/tomas", id="1", kvittert="ja")
        self.assertEqual(kvitterte(), ["1"])
        self.assertIn("Kvitterte (1)", side)
        self.assertEqual(side.count("<article>"), 2)
        self.assertIn("Alle treff er kvittert", self.post("/treff/tomas", id=["2", "3"], kvittert="ja"))
        self.post("/treff/tomas", id="2", kvittert="nei")
        self.assertEqual(kvitterte(), ["1", "3"])
        self.assertEqual(self.klient.post("/treff/ukjent", base_url="https://x").status_code, 404)

        with mock.patch.object(send_mail, "send_treff") as send:   # kvitterte treff sendes ikke
            varsling.send_ventende(TRAAD)
        self.assertEqual([t["id"] for t in send.call_args.args[1]], ["2"])


def oslo(tekst):
    return datetime.fromisoformat(tekst).replace(tzinfo=felles.naa().tzinfo)


class Varsling(MedTommeData):
    def setUp(self):
        super().setUp()
        felles.skriv_json(felles.TRAADER, [TRAAD])
        self.treff = [{"id": "1", "tittel": "A", "oppdragsgiver": "", "frist": "", "estimert_verdi": None,
                       "begrunnelse": "", "url": "", "kjoring": "2026-12-14T06:17:00", "venter_epost": True}]
        felles.skriv_json(felles.RESULTATER / "tomas.json", self.treff)

    def innstill(self, **epost):
        felles.skriv_json(felles.INNSTILLINGER, {"epost": felles.STANDARD["epost"] | epost})

    def kjor(self, tid, feil=None):
        with mock.patch.object(send_mail, "send", side_effect=feil) as send:
            varsling.kjor(oslo(tid))
        return send.call_count

    def nytt_treff(self):
        felles.endre_treff("tomas", {"1"}, venter_epost=True)

    def test_daglig_paa_valgt_klokkeslett(self):
        self.innstill(klokkeslett="08:30")
        self.assertEqual(self.kjor("2026-12-14T08:25"), 0)
        self.assertEqual(self.kjor("2026-12-14T08:30"), 1)
        self.nytt_treff()
        self.assertEqual(self.kjor("2026-12-14T23:55"), 0)   # én gang per dag
        self.assertEqual(self.kjor("2026-12-15T08:30"), 1)

    def test_annen_hver_dag(self):
        self.innstill(hyppighet="annenhver")
        self.kjor("2026-12-14T07:00")
        self.nytt_treff()
        self.assertEqual(self.kjor("2026-12-15T07:00"), 0)
        self.assertEqual(self.kjor("2026-12-16T07:00"), 1)

    def test_ukentlig_paa_valgt_dag(self):
        self.innstill(hyppighet="ukentlig", ukedag=4)   # fredag
        self.assertEqual(self.kjor("2026-12-14T07:00"), 0)   # mandag
        self.assertEqual(self.kjor("2026-12-18T07:00"), 1)   # fredag
        self.nytt_treff()
        self.assertEqual(self.kjor("2026-12-24T07:00"), 0)   # torsdag uka etter
        self.assertEqual(self.kjor("2026-12-25T07:05"), 1)

    def test_ingen_treff_ingen_epost(self):
        felles.endre_treff("tomas", {"1"}, venter_epost=False)
        self.assertEqual(self.kjor("2026-12-14T07:00"), 0)
        self.assertEqual(felles.les_json(felles.UTSENDING, {})["tomas"]["sist_sendt"], "2026-12-14")

    def test_feil_proves_igjen_om_en_time(self):
        self.kjor("2026-12-14T07:00", feil=OSError("nede"))
        self.assertIn("nede", felles.les_json(felles.UTSENDING, {})["tomas"]["feil"])
        self.assertEqual(self.kjor("2026-12-14T07:30"), 0)
        self.assertEqual(self.kjor("2026-12-14T08:00"), 1)
        self.assertNotIn("feil", felles.les_json(felles.UTSENDING, {})["tomas"])
        self.assertFalse(felles.les_json(felles.RESULTATER / "tomas.json", [])[0]["venter_epost"])

    def test_venter_paa_morgenjobben(self):
        import fcntl
        with open(felles.DATA / ".jobb.lock", "w") as laas:
            fcntl.flock(laas, fcntl.LOCK_EX)
            self.assertEqual(self.kjor("2026-12-14T07:00"), 0)
        self.assertEqual(self.kjor("2026-12-14T07:05"), 1)

    def test_pause_og_uten_mottakere_faar_ingenting(self):
        felles.skriv_json(felles.TRAADER, [TRAAD | {"aktiv": False}])
        self.assertEqual(self.kjor("2026-12-14T07:00"), 0)
        felles.skriv_json(felles.TRAADER, [TRAAD | {"epost": []}])
        self.assertEqual(self.kjor("2026-12-14T07:00"), 0)


class Innstillinger(MedTommeData):
    def setUp(self):
        super().setUp()
        self.klient = app.app.test_client()
        self.klient.post("/login", data={"passord": "test$pass#ord"}, base_url="https://x")

    def lagre(self, **endret):
        data = {"hyppighet": "daglig", "klokkeslett": "07:00", "epost_ukedag": "0",
                "maate": "ukentlig", "fjern_ukedag": "1", "dager": "14"} | endret
        return self.klient.post("/innstillinger", data=data, base_url="https://x", follow_redirects=True).text

    def test_lagrer_og_avviser_tull(self):
        felles.skriv_json(felles.TRAADER, [TRAAD])
        self.assertIn("Lagret", self.lagre(hyppighet="ukentlig", epost_ukedag="4", klokkeslett="16:45",
                                            maate="dager", dager="30"))
        self.assertEqual(felles.les_innstillinger(), {
            "epost": {"hyppighet": "ukentlig", "klokkeslett": "16:45", "ukedag": 4},
            "fjern": {"maate": "dager", "ukedag": 1, "dager": 30}})
        for tull in ({"klokkeslett": "25:00"}, {"hyppighet": "hver time"}, {"dager": "0"}, {"fjern_ukedag": "9"}):
            self.assertIn("Ikke lagret", self.lagre(**tull))
        self.assertEqual(felles.les_innstillinger()["epost"]["klokkeslett"], "16:45")
        side = self.klient.get("/innstillinger", base_url="https://x").text
        self.assertIn("kl. 16:45", side)
        self.assertIn("Treff forsvinner etter 30 dager", self.klient.get("/", base_url="https://x").text)

    def test_epostfeil_vises_paa_resultater(self):
        felles.skriv_json(felles.TRAADER, [TRAAD])
        felles.skriv_json(felles.UTSENDING, {"tomas": {"feil": "E-posten til Tomas feilet: nede",
                                                       "prov_igjen": "2026-12-14T08:00+01:00"}})
        self.assertIn("feilet: nede", self.klient.get("/", base_url="https://x").text)


class Visning(unittest.TestCase):
    def test_forrige_uke_forsvinner_paa_tirsdag(self):
        self.assertEqual(felles.vises_fra(date(2026, 12, 13)), date(2026, 12, 7))    # søndag
        self.assertEqual(felles.vises_fra(date(2026, 12, 14)), date(2026, 12, 7))    # mandag: forrige uke vises ennå
        self.assertEqual(felles.vises_fra(date(2026, 12, 15)), date(2026, 12, 14))   # tirsdag: bare denne uka
        self.assertEqual(felles.vises_fra(date(2026, 12, 21)), date(2026, 12, 14))   # neste mandag

    def test_valgt_ukedag_og_antall_dager(self):
        mandag = {"maate": "ukentlig", "ukedag": 0, "dager": 14}
        self.assertEqual(felles.vises_fra(date(2026, 12, 14), mandag), date(2026, 12, 14))
        torsdag = mandag | {"ukedag": 3}
        self.assertEqual(felles.vises_fra(date(2026, 12, 16), torsdag), date(2026, 12, 7))
        self.assertEqual(felles.vises_fra(date(2026, 12, 17), torsdag), date(2026, 12, 14))
        self.assertEqual(felles.vises_fra(date(2026, 12, 15), {"maate": "dager", "dager": 7}), date(2026, 12, 9))

    def test_dato_og_belop(self):
        self.assertEqual(visning.dato("2027-01-14T12:00:00Z"), "14.01.2027 kl. 13:00")
        self.assertEqual(visning.dato("2027-01-14"), "14.01.2027")
        self.assertEqual(visning.dato(None), "ikke oppgitt")
        self.assertEqual(visning.belop(4000000), "4 000 000 kr")


if __name__ == "__main__":
    unittest.main()
