import unittest
from pathlib import Path

import evolucao_nutricional as ev


ROOT = Path(__file__).resolve().parents[1]


class TestComparacaoDietaOral(unittest.TestCase):
    def comparar(self, anterior, atual):
        return ev.comparar_dieta_oral(atual, anterior)

    def test_evolucao_de_consistencia(self):
        texto = self.comparar(
            {"via": "Oral", "consistencia": "Pastosa"},
            {"via": "Oral", "consistencia": "Branda"},
        )
        self.assertEqual(texto, "Dieta oral: Pastosa → Branda (evolução da consistência).")

    def test_regressao_de_consistencia(self):
        texto = self.comparar(
            {"via": "Oral", "consistencia": "Branda"},
            {"via": "Oral", "consistencia": "Pastosa"},
        )
        self.assertEqual(texto, "Dieta oral: Branda → Pastosa (regressão da consistência).")

    def test_consistencia_mantida(self):
        texto = self.comparar(
            {"via": "Oral", "consistencia": "Líquida"},
            {"via": "Oral", "consistencia": "Líquida"},
        )
        self.assertEqual(texto, "Dieta oral mantida: Líquida.")

    def test_direcao_desconhecida_nao_e_inventada(self):
        texto = self.comparar(
            {"via": "Oral", "consistencia": "Texturizada especial"},
            {"via": "Oral", "consistencia": "Branda"},
        )
        self.assertIn("direção não classificada", texto)

    def test_mudanca_de_via_nao_e_rotulada_como_regressao_de_consistencia(self):
        texto = self.comparar(
            {"via": "Oral", "consistencia": "Branda"},
            {"via": "Enteral", "consistencia": None},
        )
        self.assertEqual(texto, "Dieta oral suspensa; mudança registrada para dieta enteral.")

    def test_retorno_a_via_oral(self):
        texto = self.comparar(
            {"via": "Enteral", "consistencia": None},
            {"via": "Oral", "consistencia": "Pastosa"},
        )
        self.assertEqual(texto, "Retorno à via oral; consistência atual: Pastosa.")

    def test_preferencias_e_aversoes_sao_rotulos_separados(self):
        texto = ev.gerar_evolucao_mapa({
            "nome_paciente": "Paciente Teste", "via": "Oral",
            "obs_sim": "gosta de frutas", "obs_nao": "recusa leite",
        }, data_iso="2026-12-09")
        self.assertIn("Preferências: gosta de frutas", texto)
        self.assertIn("Aversões: recusa leite", texto)
        self.assertNotIn("Aceita:", texto)
        self.assertNotIn("Não aceita:", texto)

    def test_consistencia_legada_nao_aparece_em_enteral_ou_zero(self):
        for via in ("Enteral", "Zero"):
            texto = ev.gerar_evolucao_mapa({
                "nome_paciente": "Paciente Teste", "via": via,
                "consistencia": "Pastosa",
            }, data_iso="2026-12-09")
            self.assertNotIn("Dieta oral ofertada", texto)
            self.assertNotIn("Pastosa", texto)

    def test_evolucao_automatica_nao_usa_leito_para_comparar_dias(self):
        fonte = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn("mdb.obter_registro_paciente_data(", fonte)
        self.assertIn("registro_anterior=registro_anterior", fonte)
        db = (ROOT / "mapa_db.py").read_text(encoding="utf-8")
        self.assertIn("WHERE id_paciente=? AND data=?", db)
        self.assertIn("ORDER BY COALESCE(atualizado_em, criado_em, '') DESC, id_registro DESC", db)

    def test_mudar_para_via_nao_oral_limpa_e_desabilita_consistencia(self):
        fonte = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn('self.seg_cons.set("")', fonte)
        self.assertIn('self.seg_cons.configure(state="disabled")', fonte)
        self.assertIn('"consistencia": (self.seg_cons.get() or None) if self.seg_via.get() == "Oral" else None', fonte)


if __name__ == "__main__":
    unittest.main(verbosity=2)
