# -*- coding: utf-8 -*-
"""Testes de integridade dos arquivos gerados e registrados pelo NutriLab."""
from pathlib import Path
import tempfile
import unittest

from openpyxl import Workbook

import exportacoes


class ExportacoesXlsxTest(unittest.TestCase):
    def test_gerar_exportacao_grava_pasta_de_trabalho_xlsx_valida(self):
        with tempfile.TemporaryDirectory() as raiz:
            def gerar(caminho):
                pasta = Workbook()
                pasta.active["A1"] = "Teste XLSX"
                pasta.save(caminho)

            destino = exportacoes.gerar_exportacao(
                "Mapas/Visitas nutricionais",
                "Mapa_Visita_teste.xlsx",
                gerar,
                raiz=raiz,
            )
            self.assertTrue(destino.is_file())
            exportacoes._validar_xlsx(destino)

    def test_bloqueia_arquivo_binario_xls_com_nome_xlsx(self):
        with tempfile.TemporaryDirectory() as raiz:
            def gerar_formato_antigo(caminho):
                # Assinatura OLE/BIFF do formato XLS antigo, não um pacote OOXML.
                Path(caminho).write_bytes(bytes.fromhex("D0CF11E0A1B11AE1") + b"conteudo legado")

            with self.assertRaisesRegex(OSError, "não é uma planilha XLSX válida"):
                exportacoes.gerar_exportacao(
                    "Mapas/Copeiras",
                    "Mapa_Copeiras_teste.xlsx",
                    gerar_formato_antigo,
                    raiz=raiz,
                )
            pasta = Path(raiz) / "Mapas" / "Copeiras"
            self.assertFalse((pasta / "Mapa_Copeiras_teste.xlsx").exists())


if __name__ == "__main__":
    unittest.main()
