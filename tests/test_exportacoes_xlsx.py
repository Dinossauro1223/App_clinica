# -*- coding: utf-8 -*-
"""Testes de integridade dos arquivos gerados e registrados pelo NutriLab."""
from pathlib import Path
import tempfile
import unittest
from unittest import mock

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


    def test_abertura_nao_encaminha_conteudo_xls_com_extensao_xlsx(self):
        with tempfile.TemporaryDirectory() as raiz:
            arquivo = Path(raiz) / "planilha.xlsx"
            arquivo.write_bytes(
                bytes.fromhex("D0CF11E0A1B11AE1") + b"conteudo XLS legado"
            )
            with self.assertRaisesRegex(OSError, "não é uma planilha XLSX válida"):
                exportacoes.abrir_arquivo(arquivo)

    def test_registro_mesmo_caminho_nao_ignora_validacao_xlsx(self):
        with tempfile.TemporaryDirectory() as raiz:
            arquivo = Path(raiz) / "Mapas" / "Copeiras" / "planilha.xlsx"
            arquivo.parent.mkdir(parents=True, exist_ok=True)
            arquivo.write_bytes(b"nao e um pacote OOXML")
            with self.assertRaisesRegex(OSError, "não é uma planilha XLSX válida"):
                exportacoes.registrar_exportacao(
                    "Mapas/Copeiras", "planilha.xlsx", arquivo, raiz=raiz
                )

    def test_associacao_windows_legada_prioriza_manipulador_xlsx_moderno(self):
        caminho = r"C:\Exportacoes\Mapa.xlsx"
        with (
            mock.patch(
                "exportacoes._progid_associacao_windows",
                return_value="Excel.Sheet.8",
            ),
            mock.patch(
                "exportacoes._executavel_excel_xlsx_windows",
                return_value=r"C:\Program Files\Microsoft Office\EXCEL.EXE",
            ),
            mock.patch("exportacoes.subprocess.Popen") as abrir,
        ):
            resultado = exportacoes._abrir_xlsx_com_excel_compatibilidade_windows(caminho)
        self.assertTrue(resultado)
        abrir.assert_called_once_with([
            r"C:\Program Files\Microsoft Office\EXCEL.EXE", caminho
        ])

    def test_associacao_windows_legada_sem_handler_xlsx_retorna_orientacao_clara(self):
        with (
            mock.patch(
                "exportacoes._progid_associacao_windows",
                return_value="Excel.Sheet.8",
            ),
            mock.patch(
                "exportacoes._executavel_excel_xlsx_windows",
                return_value=None,
            ),
        ):
            with self.assertRaisesRegex(OSError, "manipulador legado Excel.Sheet.8"):
                exportacoes._abrir_xlsx_com_excel_compatibilidade_windows(
                    r"C:\Exportacoes\Mapa.xlsx"
                )


if __name__ == "__main__":
    unittest.main()
