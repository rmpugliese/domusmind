"""
Prove sull'eccezione alla guardia di movimento.

La guardia esiste perché un modello piccolo chiama `follow_me` su «come ti
chiami?»: senza intenzione di movimento nella frase, un'azione di categoria
`movement` viene scartata.

Ma girarsi sul posto e inclinare la testa **non portano il robot altrove**, e
le frasi che li chiedono — «guarda per terra», «girati» — non contengono
verbi di spostamento. Con la guardia applicata alla categoria venivano
scartate tutte e due.

Queste prove tengono ferme le due metà: che l'eccezione funzioni, e che **non
si sia allargata** a ciò che fa partire il robot.

    PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest tests/ -q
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
            "name": "tilt_head",
            "description": "Inclina la testa.",
            "category": "movement",
            "parameters": {
                "type": "object",
                "properties": {"degrees": {"type": "integer"}},
                "required": ["degrees"],
            },
        },
        {
            "name": "turn_by",
            "description": "Gira sul posto.",
            "category": "movement",
            "parameters": {
                "type": "object",
                "properties": {"degrees": {"type": "integer"}},
                "required": ["degrees"],
            },
        },
        {
            "name": "follow_me",
            "description": "Segue la persona.",
            "category": "movement",
            "parameters": {"type": "object", "properties": {}},
        },
    ],
    "context": {"locations": ["cucina"], "aliases": {}, "contacts": []},
}


def chiamata(nome: str, **argomenti):
    return {"function": {"name": nome, "arguments": json.dumps(argomenti)}}


class LEccezionePassa(unittest.TestCase):
    """Frasi senza verbi di spostamento che devono comunque funzionare."""

    def test_guarda_per_terra(self) -> None:
        passo, motivo = agent._valida(
            chiamata("tilt_head", degrees=-30), "Guarda per terra", MANIFEST
        )
        self.assertIsNotNone(passo, motivo)

    def test_girati(self) -> None:
        passo, motivo = agent._valida(
            chiamata("turn_by", degrees=90), "Girati verso destra", MANIFEST
        )
        self.assertIsNotNone(passo, motivo)


class LaGuardiaRestaInPiedi(unittest.TestCase):
    """
    La parte che conta di più: l'eccezione non deve aver aperto la porta a ciò
    da cui la guardia difende, cioè il robot che parte da solo.
    """

    def test_follow_me_su_una_frase_innocua_resta_scartata(self) -> None:
        passo, motivo = agent._valida(
            chiamata("follow_me"), "Come ti chiami?", MANIFEST
        )
        self.assertIsNone(passo)
        self.assertIn("intenzione di movimento", motivo)

    def test_l_elenco_delle_eccezioni_e_corto_e_deliberato(self) -> None:
        """
        Un'eccezione a un controllo di sicurezza deve restare un elenco di nomi
        scelti a uno a uno, non una categoria che si allarga da sola.
        """
        self.assertEqual(agent.MOVIMENTI_SUL_POSTO, frozenset({"turn_by", "tilt_head"}))


if __name__ == "__main__":
    unittest.main()
