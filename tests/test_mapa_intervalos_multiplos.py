# -*- coding: utf-8 -*-
"""Regressões para intervalos descontínuos, setores livres e limpeza visual."""
import tempfile
import unittest
from pathlib import Path

import mapa_db


class TestCadastroIntervalosDescontinuos(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(Path(self.tmp.name) / "mapa.db")
        mapa_db.inicializar(self.db)
        self.setor = mapa_db.criar_setor(self.db, "Setor personalizado")

    def test_cadastra_faixas_descontinuas_no_mesmo_setor(self):
        criados = mapa_db.criar_leitos_intervalos(
            self.db, self.setor, [(10, 15), (33, 46)]
        )
        leitos = mapa_db.listar_leitos(self.db, self.setor)
        self.assertEqual(criados, 20)
        self.assertEqual(
            [item["codigo"] for item in leitos],
            [str(n) for n in list(range(10, 16)) + list(range(33, 47))],
        )

    def test_preserva_leitos_existentes_e_nao_duplica_faixas_sobrepostas(self):
        mapa_db.criar_leitos_intervalos(self.db, self.setor, [(10, 15), (33, 46)])
        criados = mapa_db.criar_leitos_intervalos(
            self.db, self.setor, [(12, 17), (46, 48)]
        )
        codigos = {item["codigo"] for item in mapa_db.listar_leitos(self.db, self.setor)}
        self.assertEqual(criados, 4)
        self.assertEqual(len(codigos), 24)
        self.assertTrue({"10", "15", "33", "46", "47", "48"}.issubset(codigos))

    def test_valida_todas_as_faixas_antes_de_gravar_qualquer_leito(self):
        with self.assertRaisesRegex(ValueError, "Intervalo 2"):
            mapa_db.criar_leitos_intervalos(
                self.db, self.setor, [(10, 15), (40, 20)]
            )
        self.assertEqual(mapa_db.listar_leitos(self.db, self.setor), [])

    def test_rejeita_faixa_maior_que_limite_sem_deixar_registro_parcial(self):
        with self.assertRaisesRegex(ValueError, "500 leitos"):
            mapa_db.criar_leitos_intervalos(self.db, self.setor, [(1, 501)])
        self.assertEqual(mapa_db.listar_leitos(self.db, self.setor), [])



class TestDialogSetorLivreEIntervalos(unittest.TestCase):
    def test_dialog_permite_digitar_setor_e_adicionar_varios_intervalos(self):
        raiz = Path(__file__).resolve().parents[1]
        fonte = (raiz / "mapa_ui.py").read_text(encoding="utf-8")
        inicio = fonte.index("class DialogAdicionarLeitos")
        fim = fonte.index("class DialogOrdemSetores", inicio)
        dialogo = fonte[inicio:fim]
        self.assertIn('state="normal"', dialogo)
        self.assertIn("ctk.CTkScrollableFrame", dialogo)
        self.assertIn("def _adicionar_intervalo(self):", dialogo)
        self.assertIn("def _obter_intervalos(self):", dialogo)
        self.assertIn("mdb.criar_setor(self.ui.db, nome_setor)", dialogo)
        self.assertIn("mdb.criar_leitos_intervalos(self.ui.db, id_setor, intervalos)", dialogo)

class TestSuplementosComDados(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(Path(self.tmp.name) / "mapa.db")
        mapa_db.inicializar(self.db)

    def test_cadastros_apenas_com_nome_e_nota_automatica_nao_sao_exibiveis(self):
        itens = mapa_db.listar_suplementos(self.db, apenas_ativos=False)
        fresubin = next(item for item in itens if item["nome"] == "Fresubin")
        self.assertFalse(mapa_db.suplemento_tem_dados(fresubin))
        self.assertFalse(mapa_db.suplemento_tem_dados({
            "nome": "Nutrison Energy MF 1.5", "modulo": "Fórmula enteral",
            "observacao": "Produto identificado como fórmula para nutrição enteral pelo fabricante; "
                          "ficha nutricional específica pendente. https://example.org/ficha",
        }))


    def test_cadastro_com_composicao_ou_identificacao_tecnica_permanece_exibivel(self):
        identificador = mapa_db.salvar_suplemento(self.db, {
            "nome": "Fórmula com ficha", "modulo": "Fórmula completa",
            "kcal_100": "150", "ptn_100": "6,5",
        })
        item = next(
            item for item in mapa_db.listar_suplementos(self.db, apenas_ativos=False)
            if item["id_suplemento"] == identificador
        )
        self.assertTrue(mapa_db.suplemento_tem_dados(item))
        item_sem_composicao = {
            "nome": "Produto identificado", "modulo": "Outro",
            "url_ficha": "https://example.org/ficha.pdf",
        }
        self.assertTrue(mapa_db.suplemento_tem_dados(item_sem_composicao))


class TestContratoVisualGestaoAlimentar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raiz = Path(__file__).resolve().parents[1]
        cls.fonte = (raiz / "gestao_alimentar_ui.py").read_text(encoding="utf-8")

    def test_tutorial_e_uma_aba_inicial_independente(self):
        self.assertIn('self.tabs.add("Tutorial")', self.fonte)
        self.assertIn('"Tutorial": (self.tab_tutorial, self._montar_tab_tutorial)', self.fonte)
        self.assertIn("def _montar_tab_tutorial(self):", self.fonte)
        self.assertNotIn("guia_inicio.pack(fill=\"x\", padx=16, pady=(0, 8))", self.fonte)

    def test_abas_operacionais_nao_repetem_o_tutorial_de_fichas(self):
        fichas = self.fonte.split("def _montar_tab_fichas(self):", 1)[1].split(
            "def carregar_fichas", 1
        )[0]
        self.assertNotIn("PASSO A PASSO · COMO CADASTRAR UMA FICHA", fichas)
        self.assertIn('self.tabs.add("Banco de dados nutricional")', self.fonte)
        # A aba de fichas não repete o tutorial; a orientação do botão de
        # exemplos pode mencionar TBCA, pois agora a geração usa a base importada.
        self.assertNotIn("TBCA", fichas)


if __name__ == "__main__":
    unittest.main(verbosity=2)
