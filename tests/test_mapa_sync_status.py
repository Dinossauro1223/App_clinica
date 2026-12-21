# -*- coding: utf-8 -*-
"""Testes puros para o estado visual de sincronização e visita dos leitos."""
import json
import unittest

from mapa_ui import registro_precisa_visita, status_visual_leito


class TestStatusVisualLeito(unittest.TestCase):
    def registro_completo(self):
        return {
            "peso_kg": 62.0,
            "altura_cm": 165.0,
            "fi_estado": "P",
            "escalas_visita_json": json.dumps({
                "bristol": "4", "urina": "3 — Amarelo claro", "aceitacao": "75%"
            }),
        }

    def test_registro_completo_fica_verde(self):
        self.assertFalse(registro_precisa_visita(self.registro_completo()))
        self.assertEqual(status_visual_leito(self.registro_completo()), "completo")

    def test_falta_de_antropometria_funcao_intestinal_ou_escalas_pede_visita(self):
        for campo in ("peso_kg", "altura_cm", "fi_estado"):
            registro = self.registro_completo()
            registro[campo] = None
            self.assertTrue(registro_precisa_visita(registro))
            self.assertEqual(status_visual_leito(registro), "visita")
        registro = self.registro_completo()
        registro["escalas_visita_json"] = "{}"
        self.assertTrue(registro_precisa_visita(registro))

    def test_atualizacao_mobile_tem_prioridade_amarela_apenas_em_leitos_ocupados(self):
        self.assertEqual(status_visual_leito(None, sincronizacao_pendente=True), "vago")
        self.assertEqual(status_visual_leito({}, sincronizacao_pendente=True), "sync_pendente")
        self.assertEqual(status_visual_leito(self.registro_completo(), sincronizacao_pendente=True),
                         "sync_pendente")

    def test_leito_vago_nao_exige_visita(self):
        self.assertEqual(status_visual_leito(None), "vago")


if __name__ == "__main__":
    unittest.main(verbosity=2)
