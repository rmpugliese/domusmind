"""
Prove sulla validazione dell'agente.

Non provano il modello: provano **cosa succede quando il modello sbaglia**.
gpt-oss-20b, nelle prove sul campo, non ha mai proposto un movimento su una
frase innocua — il che è un'ottima notizia e insieme il motivo per cui questi
test esistono: una rete di sicurezza che non scatta mai è una rete di cui non
sappiamo niente. Qui la facciamo scattare apposta.

    python3 -m unittest discover -s tests
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import agent  # noqa: E402

MANIFEST = {
    "capabilities": [
        {
            "name": "goto_location",
            "description": "Porta il robot in una location nota.",
            "category": "movement",
            "parameters": {
                "type": "object",
                "properties": {
                    "location": {
                        "type": "string",
                        "description": "Nome esatto",
                        "enum_from_context": "locations",
                    }
                },
                "required": ["location"],
            },
        },
        {
            "name": "follow_me",
            "description": "Il robot segue la persona che parla.",
            "category": "movement",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "name": "say",
            "description": "Fa pronunciare al robot una frase precisa.",
            "category": "speech",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string", "description": "La frase"}},
                "required": ["text"],
            },
        },
        {
            "name": "capture_image",
            "description": "Scatta una fotografia.",
            "category": "media",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "name": "stop",
            "description": "Ferma il robot.",
            "category": "movement",
            "parameters": {"type": "object", "properties": {}},
        },
    ],
    "context": {
        "locations": ["cucina", "camera", "bagno", "soggiorno", "home base"],
        "aliases": {"soggiorno": ["salotto"], "home base": ["base"]},
    },
}


def chiamata(nome: str, **argomenti) -> dict:
    return {"function": {"name": nome, "arguments": json.dumps(argomenti)}}


class TestGuardMovimento(unittest.TestCase):
    """Il controllo che impedisce a una frase innocua di far partire il robot."""

    def test_rifiuta_movimento_senza_richiesta_di_movimento(self):
        for frase in [
            "come ti chiami",
            "il bagno è occupato",
            "in cucina non c'è più il latte",
            "mi piace il soggiorno",
        ]:
            azione, motivo = agent._valida(
                chiamata("goto_location", location="cucina"), frase, MANIFEST
            )
            self.assertIsNone(azione, f"non doveva muoversi su «{frase}»")
            self.assertIn("nessuna intenzione di movimento", motivo)

    def test_accetta_movimento_quando_richiesto(self):
        for frase in ["portami in cucina", "vai in cucina", "accompagnami in cucina"]:
            azione, motivo = agent._valida(
                chiamata("goto_location", location="cucina"), frase, MANIFEST
            )
            self.assertIsNotNone(azione, f"doveva accettare «{frase}»: {motivo}")
            self.assertEqual(azione["arguments"]["location"], "cucina")

    def test_lo_stop_passa_perche_fermarsi_e_movimento(self):
        azione, _ = agent._valida(chiamata("stop"), "fermati", MANIFEST)
        self.assertIsNotNone(azione)


class TestGuardSeguimento(unittest.TestCase):
    """
    Aggiungendo `follow_me` è emerso che il guard di movimento non copriva le
    frasi con cui si chiede di essere seguiti: il modello sceglieva il tool
    giusto e la validazione lo scartava. Ogni capacità nuova va guardata anche
    da qui, non solo dal manifest.
    """

    def test_accetta_le_richieste_di_seguimento(self):
        for frase in ["seguimi", "vienimi dietro per favore", "resta con me mentre giro",
                      "stammi dietro", "vieni con me in cucina"]:
            azione, motivo = agent._valida(chiamata("follow_me"), frase, MANIFEST)
            self.assertIsNotNone(azione, f"doveva accettare «{frase}»: {motivo}")

    def test_il_verbo_isolato_non_basta(self):
        # "il cane mi segue sempre" non chiede niente al robot.
        for frase in ["il cane mi segue sempre", "segui la ricetta"]:
            azione, motivo = agent._valida(chiamata("follow_me"), frase, MANIFEST)
            self.assertIsNone(azione, f"non doveva accettare «{frase}»")
            self.assertIn("nessuna intenzione di movimento", motivo)


class TestValidazioneParametri(unittest.TestCase):

    def test_rifiuta_location_inesistente(self):
        azione, motivo = agent._valida(
            chiamata("goto_location", location="giardino"), "portami in giardino", MANIFEST
        )
        self.assertIsNone(azione)
        self.assertIn("non è fra i valori ammessi", motivo)

    def test_rifiuta_tool_inesistente(self):
        azione, motivo = agent._valida(chiamata("decolla"), "vai su", MANIFEST)
        self.assertIsNone(azione)
        self.assertIn("tool inesistente", motivo)

    def test_rifiuta_parametro_mancante(self):
        azione, motivo = agent._valida(chiamata("goto_location"), "portami di là", MANIFEST)
        self.assertIsNone(azione)
        self.assertIn("manca il parametro", motivo)

    def test_rifiuta_argomenti_non_json(self):
        rotta = {"function": {"name": "goto_location", "arguments": "{location: cucina"}}
        azione, motivo = agent._valida(rotta, "portami in cucina", MANIFEST)
        self.assertIsNone(azione)
        self.assertIn("non interpretabili", motivo)


class TestCostruzioneTool(unittest.TestCase):

    def test_enum_espanso_con_le_location_reali(self):
        tools = agent.costruisci_tools(MANIFEST)
        proprieta = tools[0]["function"]["parameters"]["properties"]["location"]
        self.assertEqual(proprieta["enum"], MANIFEST["context"]["locations"])
        self.assertNotIn("enum_from_context", proprieta)

    def test_gli_alias_finiscono_nella_descrizione(self):
        tools = agent.costruisci_tools(MANIFEST)
        descrizione = tools[0]["function"]["parameters"]["properties"]["location"]["description"]
        self.assertIn("salotto = soggiorno", descrizione)

    def test_il_manifest_non_viene_modificato(self):
        prima = json.dumps(MANIFEST, sort_keys=True)
        agent.costruisci_tools(MANIFEST)
        self.assertEqual(prima, json.dumps(MANIFEST, sort_keys=True))


class TestFrasiDiConferma(unittest.TestCase):
    """Senza queste frasi il robot partirebbe muto."""

    def test_conferma_con_parametro(self):
        frase = agent.frase_di_conferma({"name": "goto_location", "arguments": {"location": "cucina"}})
        self.assertEqual(frase, "Va bene, andiamo in cucina.")

    def test_conferma_senza_parametri(self):
        self.assertEqual(agent.frase_di_conferma({"name": "goto_home", "arguments": {}}), "Torno alla base.")

    def test_capability_senza_frase_non_esplode(self):
        self.assertIsNone(agent.frase_di_conferma({"name": "sconosciuta", "arguments": {}}))



class TestTestoPerLaVoce(unittest.TestCase):
    """
    Il robot ha letto ad alta voce gli asterischi della *Divina Commedia* e un
    elenco puntato di nove stanze, trattini compresi. Il prompt chiede al
    modello di non formattare; questi test verificano la garanzia che c'è a
    valle, perché chiedere non basta.
    """

    def test_toglie_corsivo_e_grassetto(self):
        self.assertEqual(
            agent.per_la_voce("La *Divina Commedia* è di **Dante**."),
            "La Divina Commedia è di Dante.",
        )

    def test_elenco_puntato_diventa_una_frase(self):
        detto = agent.per_la_voce("Conosco queste stanze:\n- cucina\n- bagno\n- soggiorno")
        self.assertEqual(detto, "Conosco queste stanze: cucina, bagno, soggiorno")
        self.assertNotIn("-", detto)

    def test_elenco_numerato(self):
        self.assertEqual(agent.per_la_voce("Ecco:\n1. uno\n2. due"), "Ecco: uno, due")

    def test_righe_senza_punteggiatura_si_uniscono_con_virgola(self):
        self.assertEqual(agent.per_la_voce("prima riga\nseconda riga"), "prima riga, seconda riga")

    def test_titoli_e_codice(self):
        self.assertEqual(agent.per_la_voce("## Titolo\nusa `goTo` qui"), "Titolo, usa goTo qui")

    def test_testo_gia_pulito_resta_intatto(self):
        self.assertEqual(agent.per_la_voce("Va bene, andiamo in cucina."), "Va bene, andiamo in cucina.")

    def test_vuoto_e_none(self):
        self.assertIsNone(agent.per_la_voce(None))
        self.assertIsNone(agent.per_la_voce("   \n  "))

if __name__ == "__main__":
    unittest.main()


def test_le_note_finiscono_nel_prompt_di_sistema():
    """Senza questo blocco la conoscenza non arriva mai al modello."""
    cornice = agent.cornice_di_conoscenza(
        [{"titolo": "Integratori del mattino", "testo": "Alle otto: magnesio e vitamina D."}]
    )
    assert "Integratori del mattino" in cornice
    assert "magnesio" in cornice
    # La riga che vieta di inventare è il motivo per cui le note sono utili
    # invece che pericolose: senza, il modello riempie i buchi da solo.
    assert "non inventare" in cornice


def test_senza_note_il_prompt_resta_quello_di_prima():
    assert agent.cornice_di_conoscenza([]) == ""


# ── sequenze ───────────────────────────────────────────────────────────────

def test_una_sequenza_valida_conserva_l_ordine():
    passi, motivo = agent._valida_sequenza(
        [chiamata("goto_location", location="cucina"),
         chiamata("say", text="la cena è pronta")],
        "vai in cucina e di' che la cena è pronta",
        MANIFEST,
    )
    assert motivo is None
    assert [p["name"] for p in passi] == ["goto_location", "say"]
    assert passi[0]["arguments"]["location"] == "cucina"


def test_un_passo_invalido_annulla_tutta_la_sequenza():
    """
    Tutto o niente: eseguire i passi buoni cambierebbe in silenzio il senso di
    quello che è stato chiesto.
    """
    passi, motivo = agent._valida_sequenza(
        [chiamata("goto_location", location="cucina"),
         chiamata("goto_location", location="taverna")],   # non esiste sulla mappa
        "vai in cucina e poi in taverna",
        MANIFEST,
    )
    assert passi == []
    assert "passo 2" in motivo


def test_una_sequenza_troppo_lunga_viene_rifiutata():
    passi, motivo = agent._valida_sequenza(
        [chiamata("capture_image")] * (agent.MAX_PASSI + 1), "fai tante foto", MANIFEST
    )
    assert passi == []
    assert "troppo lunga" in motivo


def test_la_guardia_di_movimento_vale_per_ogni_passo():
    """Un passo di movimento infilato in una frase che non lo chiede va fermato."""
    passi, motivo = agent._valida_sequenza(
        [chiamata("capture_image"), chiamata("goto_location", location="cucina")],
        "fai una foto",
        MANIFEST,
    )
    assert passi == []
    assert "passo 2" in motivo


# ── richiamo di un piano a voce ────────────────────────────────────────────

def test_il_nome_del_piano_deve_essere_stato_pronunciato():
    """
    La guardia che impedisce a «come stai?» di far partire la ronda.

    I passi di un piano salvato non ripassano dal controllo sull'intenzione di
    movimento — li ha scritti una persona — quindi il controllo si sposta qui,
    sul fatto che quel piano sia stato davvero nominato.
    """
    assert agent.nomina_il_piano("fai il promemoria delle medicine", "Promemoria delle medicine")
    assert agent.nomina_il_piano("puoi fare la ronda della sera?", "Ronda della sera")
    assert not agent.nomina_il_piano("come stai?", "Promemoria delle medicine")
    assert not agent.nomina_il_piano("che ore sono", "Ronda della sera")


def test_le_parole_corte_non_bastano_a_nominare_un_piano():
    """«della» e «il» compaiono ovunque: se contassero, qualunque frase varrebbe."""
    assert not agent.nomina_il_piano("dimmi della cena", "La ronda")


def test_il_richiamo_compare_fra_i_tool_solo_se_ci_sono_piani():
    senza = agent.costruisci_tools(MANIFEST, [])
    assert all(t["function"]["name"] != agent.NOME_RICHIAMO for t in senza)

    con = agent.costruisci_tools(MANIFEST, [{"nome": "Ronda della sera"}])
    richiamo = next(t for t in con if t["function"]["name"] == agent.NOME_RICHIAMO)
    # L'enum impedisce al modello di inventarsi il nome di una procedura.
    assert richiamo["function"]["parameters"]["properties"]["nome"]["enum"] == [
        "Ronda della sera"
    ]


def test_una_videochiamata_richiede_che_la_persona_sia_nominata():
    """
    L'azione con le conseguenze meno rimediabili del catalogo: apre telecamera
    e microfono verso qualcuno fuori da casa. Non deve poter partire da una
    frase male interpretata.
    """
    manifest = dict(MANIFEST)
    manifest["capabilities"] = MANIFEST["capabilities"] + [{
        "name": "video_call",
        "description": "Videochiamata a un contatto.",
        "category": "communication",
        "parameters": {
            "type": "object",
            "properties": {"contact": {"type": "string", "enum_from_context": "contacts"}},
            "required": ["contact"],
        },
    }]
    manifest["context"] = dict(MANIFEST["context"], contacts=["Roby", "Filippo"])

    passo, motivo = agent._valida(
        chiamata("video_call", contact="Roby"), "chiama Roby", manifest
    )
    assert passo is not None and motivo is None

    # Nessuno ha nominato Roby: la chiamata non parte.
    passo, motivo = agent._valida(
        chiamata("video_call", contact="Roby"), "che ore sono?", manifest
    )
    assert passo is None
    assert "non nomina Roby" in motivo


# ── l'orologio ─────────────────────────────────────────────────────────────

def test_adesso_in_parole_e_in_italiano():
    """
    I nomi sono scritti a mano: `strftime` dipende dal locale del processo, e
    dove manca produce «Monday» dentro una frase che il robot pronuncia.
    """
    from datetime import datetime

    assert agent.data_in_parole(datetime(2026, 8, 17)) == "lunedì 17 agosto 2026"
    assert agent.data_in_parole(datetime(2027, 1, 1)) == "venerdì 1 gennaio 2027"
    assert agent.adesso_in_parole(datetime(2026, 8, 17, 9, 5)) == (
        "lunedì 17 agosto 2026, sono le 09:05"
    )


def test_la_cornice_da_la_frase_gia_pronta():
    """
    Non istruzioni di formattazione — quelle il modello le segue male: prima ha
    detto «lunedì quindici agosto» il 17, poi «oggi è il 17 del 2026». Copiare
    una frase gli riesce, riscriverla no.
    """
    cornice = agent.CORNICE_ORA.format(
        adesso="lunedì 17 agosto 2026, sono le 08:02",
        data="lunedì 17 agosto 2026",
        ora="08:02",
    )
    assert "«Oggi è lunedì 17 agosto 2026»" in cornice
    assert "«Sono le 08:02»" in cornice
