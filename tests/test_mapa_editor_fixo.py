"""Regressões do layout fixo do editor de leito e da evolução diária no mapa."""
import json
import tempfile
import unittest
from pathlib import Path

import mapa_db as mdb


class TestMapaEditorFixo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "mapa.db")
        mdb.inicializar(self.db)
        self.setor = mdb.listar_setores(self.db)[0]["id_setor"]
        self.leito = mdb.criar_leito(self.db, self.setor, "T-01")

    def tearDown(self):
        self.tmp.cleanup()

    def test_apenas_a_ultima_evolucao_do_dia_fica_no_mapa(self):
        id_registro = mdb.salvar_registro(self.db, {
            "data": "2026-12-02",
            "id_leito": self.leito,
            "nome_paciente": "Paciente teste",
            "id_paciente": None,
        })
        mdb.salvar_dados_evolucao(self.db, id_registro, {
            "status_evolucao": "fechada",
            "versao": 1,
            "conduta": "Conduta inicial",
        })
        mdb.salvar_dados_evolucao(self.db, id_registro, {
            "status_evolucao": "fechada",
            "versao": 2,
            "conduta": "Conduta final do dia",
        })

        registro = mdb.obter_registro(self.db, "2026-12-02", self.leito)
        self.assertEqual(registro["evolucao"]["versao"], 2)
        self.assertEqual(registro["evolucao"]["conduta"], "Conduta final do dia")

    def test_editor_de_leito_usa_modo_fixo_e_nao_recalcula_linhas(self):
        fonte_main = Path(__file__).resolve().parents[1].joinpath("main.py").read_text(encoding="utf-8")
        fonte_mapa = Path(__file__).resolve().parents[1].joinpath("mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn("def _entrar_modo_editor_mapa", fonte_main)
        self.assertIn("def _fixar_divisao_editor_mapa", fonte_main)
        self.assertIn("layout.sash_place(0, int(metade), 0)", fonte_main)
        self.assertIn('self.bind("<Configure>", self._agendar_ajuste_editor_mapa, add="+")', fonte_main)
        self.assertIn("_ultimo_tamanho_janela_editor", fonte_main)
        self.assertIn("opaqueresize=True", fonte_main)
        self.assertIn("if not somente_leitura:", fonte_mapa)
        self.assertIn('getattr(ui, "app", None)', fonte_mapa)
        self.assertIn("entrar_editor()", fonte_mapa)
        self.assertIn("self._linhas_responsivas.add(f)", fonte_mapa)
        self.assertIn("self.after_idle(self._executar_ajustes_linhas_responsivas)", fonte_mapa)
        self.assertNotIn("for atraso in (120, 350, 800)", fonte_mapa)


if __name__ == "__main__":
    unittest.main()
