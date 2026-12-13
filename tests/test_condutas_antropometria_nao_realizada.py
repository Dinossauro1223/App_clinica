"""Regressões para condutas completas e antropometria não realizada."""
import tempfile
import unittest
from pathlib import Path

import evolucao_nutricional as evolucao
import mapa_db as mdb


ROOT = Path(__file__).resolve().parents[1]


class TestCondutasEAntropometriaNaoRealizada(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "mapa.db")
        mdb.inicializar(self.db)
        setor = mdb.listar_setores(self.db)[0]["id_setor"]
        self.leito = mdb.criar_leito(self.db, setor, "T-ANT-01")

    def tearDown(self):
        self.tmp.cleanup()

    def test_nao_realizacao_e_motivo_sao_persistidos_no_registro(self):
        id_registro = mdb.salvar_registro(self.db, {
            "data": "2026-12-13",
            "id_leito": self.leito,
            "nome_paciente": "Paciente teste",
            "antropometria_nao_realizada": 1,
            "motivo_antropometria_nao_realizada": "Instabilidade clínica no momento da visita.",
        })
        registro = mdb.obter_registro(self.db, "2026-12-13", self.leito)
        self.assertEqual(registro["id_registro"], id_registro)
        self.assertEqual(registro["antropometria_nao_realizada"], 1)
        self.assertEqual(
            registro["motivo_antropometria_nao_realizada"],
            "Instabilidade clínica no momento da visita.",
        )

    def test_registros_legados_sem_flag_assumem_antropometria_realizada(self):
        mdb.salvar_registro(self.db, {
            "data": "2026-12-12",
            "id_leito": self.leito,
            "nome_paciente": "Paciente legado",
        })
        registro = mdb.obter_registro(self.db, "2026-12-12", self.leito)
        self.assertEqual(registro["antropometria_nao_realizada"], 0)
        self.assertIsNone(registro["motivo_antropometria_nao_realizada"])

    def test_banco_rejeita_marcacao_sem_motivo(self):
        erros = mdb.validar_registro({
            "nome_paciente": "Paciente teste",
            "id_leito": self.leito,
            "antropometria_nao_realizada": 1,
            "motivo_antropometria_nao_realizada": " ",
        })
        self.assertIn(
            "Informe o motivo de não ter sido possível realizar a antropometria.",
            erros,
        )

    def test_evolucao_descreve_antropometria_nao_realizada_e_motivo(self):
        texto = evolucao.formatar_antropometria({
            "data": "13/12/2026",
            "idade_anos": 55,
            "nao_realizada": True,
            "motivo_nao_realizada": "Instabilidade clínica",
        })
        self.assertIn("Não foi possível realizar a avaliação antropométrica", texto)
        self.assertIn("Motivo: Instabilidade clínica", texto)
        self.assertNotIn("PESO:", texto)
        self.assertNotIn("ALT:", texto)

    def test_copiar_conduta_usa_evolucao_completa_com_avaliacao_renal(self):
        dados = {
            "antropometria": {
                "data": "13/12/2026",
                "idade_anos": 55,
                "nao_realizada": True,
                "motivo_nao_realizada": "Instabilidade clínica",
            },
            "avaliacao_renal": {
                "condicao_renal": "DRC",
                "referencia": "KDIGO 2024",
                "recomendacao_proteica": {
                    "texto": "Reavaliar referência proteica conforme condição renal.",
                    "status": "referencia",
                },
            },
            "conduta": "Manter acompanhamento nutricional e reavaliar tolerância.",
        }
        texto = evolucao.gerar_evolucao(dados)
        self.assertIn("Não foi possível realizar a avaliação antropométrica", texto)
        self.assertIn("Instabilidade clínica", texto)
        self.assertIn("Avaliação renal", texto)
        self.assertIn("Reavaliar referência proteica", texto)
        self.assertIn("Manter acompanhamento nutricional", texto)

    def test_conduta_manual_e_kdigo_sao_persistidos_no_registro_do_mapa(self):
        id_registro = mdb.salvar_registro(self.db, {
            "data": "2026-12-13",
            "id_leito": self.leito,
            "nome_paciente": "Paciente teste",
        })
        evolucao_salva = {
            "conduta": "Manter acompanhamento nutricional.",
            "avaliacao_renal": {
                "referencia": "KDIGO 2024",
                "condicao_renal": "DRC",
                "estagio": "G3a",
            },
        }
        mdb.salvar_dados_evolucao(self.db, id_registro, evolucao_salva)
        registro = mdb.obter_registro(self.db, "2026-12-13", self.leito)
        self.assertEqual(registro["evolucao"]["conduta"], evolucao_salva["conduta"])
        self.assertEqual(
            registro["evolucao"]["avaliacao_renal"]["referencia"],
            "KDIGO 2024",
        )

    def test_interface_tem_checkbox_motivo_e_seletor_de_suplementos_clicavel(self):
        fonte = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn("self.var_antropometria_nao_realizada = tk.IntVar", fonte)
        self.assertIn('text="Não foi possível realizar a antropometria nesta avaliação"', fonte)
        self.assertIn("self.t_motivo_antropometria = self._reg(AutoGrowTextbox", fonte)
        self.assertIn('"motivo_antropometria_nao_realizada": motivo_antropometria', fonte)
        self.assertIn("ctk.CTkComboBox(", fonte)
        self.assertIn('self.cb_sup.bind("<Button-1>", self._abrir_lista_suplementos, add="+")', fonte)
        self.assertIn("def _abrir_lista_suplementos(self, _evento=None):", fonte)
        self.assertIn('getattr(self.cb_sup, "_open_dropdown_menu", None)', fonte)
        self.assertIn("def _alternar_antropometria_nao_realizada(self):", fonte)

    def test_editor_pep_nao_exibe_correcao_antropometrica_antiga(self):
        fonte = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        inicio = fonte.index("    def _atualizar_correcao(self):")
        fim = fonte.index("    @staticmethod\n    def _tri_bool", inicio)
        bloco = fonte[inicio:fim]
        self.assertIn('if self.reg.get("antropometria_nao_realizada"):', bloco)
        self.assertIn('self.lbl_correcao.configure(text="")', bloco)
        self.assertIn("return", bloco)

    def test_copiar_conduta_nao_copia_apenas_o_texto_do_campo(self):
        fonte = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        inicio = fonte.index("    def _copiar_conduta(self):")
        fim = fonte.index("    def _salvar_rascunho(self):", inicio)
        bloco = fonte[inicio:fim]
        self.assertIn("dados = self._dados()", bloco)
        self.assertIn("self._atualizar_previa_evolucao(dados)", bloco)
        self.assertNotIn('self.t_conduta.get("1.0", "end-1c")', bloco)

    def test_migracao_e_campos_incluem_status_e_motivo(self):
        banco = (ROOT / "mapa_db.py").read_text(encoding="utf-8")
        self.assertIn('("antropometria_nao_realizada", "INTEGER NOT NULL DEFAULT 0")', banco)
        self.assertIn('("motivo_antropometria_nao_realizada", "TEXT")', banco)
        self.assertIn('"antropometria_nao_realizada", "motivo_antropometria_nao_realizada"', banco)


if __name__ == "__main__":
    unittest.main(verbosity=2)
