# -*- coding: utf-8 -*-
"""Contratos estruturais da seção de documentos exportados na Visão geral."""
import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "inicio_ui.py"


class TestVisaoGeralExportacoes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = UI.read_text(encoding="utf-8")
        ast.parse(cls.source)

    def test_visao_geral_exibe_lista_por_categoria_e_duplo_clique(self):
        for trecho in (
            '"Arquivos exportados"',
            "self.cb_exportacoes",
            "exportacoes.categorias_disponiveis()",
            "exportacoes.listar_arquivos(categoria)",
            "ttk.Treeview(",
            '"<Double-1>"',
            "self._abrir_exportacao_selecionada",
            "exportacoes.abrir_arquivo(caminho)",
            "exportacoes.abrir_pasta()",
            '"Abrir pasta de exportações"',
            "Modificado em",
            "Tamanho",
        ):
            self.assertIn(trecho, self.source)

    def test_arquivos_sao_atualizados_ao_mudar_categoria_e_ao_pedir_atualizacao(self):
        metodo = self.source.split(
            "    def _atualizar_arquivos_exportados(self):", 1
        )[1].split("    def _abrir_exportacao_selecionada(", 1)[0]
        self.assertIn("self.cb_exportacoes.configure(values=rotulos)", metodo)
        self.assertIn("self.cb_exportacoes.set(padrao)", metodo)
        self.assertIn("self.tree_exportacoes.delete(iid)", metodo)
        self.assertIn('self._exportacoes_por_iid[iid] = arquivo["caminho"]', metodo)
        self.assertIn('arquivo["modificado_em"]', metodo)
        self.assertIn('arquivo["tamanho"]', metodo)


    def test_botao_abre_a_pasta_raiz_independentemente_da_categoria_selecionada(self):
        metodo = self.source.split(
            "    def _abrir_pasta_exportacoes(self):", 1
        )[1].split("    def mostrar(self):", 1)[0]
        self.assertIn("exportacoes.abrir_pasta()", metodo)
        self.assertNotIn("_categoria_exportacao_atual()", metodo)

    def test_pdf_da_impressao_do_mapa_e_docx_da_alta_usam_pasta_central(self):
        mapa = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        alta = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        trecho_impressao = mapa.split(
            "    def _executar_exportacao_impressao(self, acao):", 1
        )[1].split("    def _previsualizar_impressao(self):", 1)[0]
        trecho_alta = alta.split(
            "        caminho_docx_origem = caminho_docx", 1
        )[1].split("    def _travar(self):", 1)[0]
        self.assertIn('exportacoes.gerar_exportacao(', trecho_impressao)
        self.assertIn('"Mapas/Visitas nutricionais"', trecho_impressao)
        self.assertNotIn("asksaveasfilename", trecho_impressao)
        self.assertIn("exportacoes.registrar_exportacao(", trecho_alta)
        self.assertIn('"Condutas de alta"', trecho_alta)
        self.assertIn("Cópia vinculada ao paciente", trecho_alta)

    def test_abertura_externa_retorna_erro_sem_encerrar_visao_geral(self):
        metodo = self.source.split(
            "    def _abrir_exportacao_selecionada(", 1
        )[1].split("    def _abrir_pasta_exportacoes(", 1)[0]
        self.assertIn("exportacoes.abrir_arquivo(caminho)", metodo)
        self.assertIn("except Exception as exc:", metodo)
        self.assertIn('"Abrir arquivo exportado"', metodo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
