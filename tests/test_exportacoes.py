# -*- coding: utf-8 -*-
"""Testes do diretório central de exportações do NutriLab."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import exportacoes


class TestExportacoes(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.temp.name) / "Exportações"

    def tearDown(self):
        self.temp.cleanup()

    def test_geracao_cria_subpastas_e_substitui_arquivo_com_mesmo_nome(self):
        primeiro = exportacoes.gerar_exportacao(
            "Mapas/Visitas nutricionais",
            "Mapa_2026-12-21.pdf",
            lambda caminho: Path(caminho).write_bytes(b"%PDF-primeira"),
            raiz=self.raiz,
        )
        self.assertTrue(primeiro.is_file())
        self.assertEqual(primeiro.read_bytes(), b"%PDF-primeira")

        segundo = exportacoes.gerar_exportacao(
            "Mapas/Visitas nutricionais",
            "Mapa_2026-12-21.pdf",
            lambda caminho: Path(caminho).write_bytes(b"%PDF-versao-mais-recente"),
            raiz=self.raiz,
        )
        self.assertEqual(primeiro, segundo)
        self.assertEqual(segundo.read_bytes(), b"%PDF-versao-mais-recente")
        arquivos = list(primeiro.parent.iterdir())
        self.assertEqual([x.name for x in arquivos], ["Mapa_2026-12-21.pdf"])

    def test_falha_na_geracao_nao_apaga_exportacao_valida_anterior(self):
        destino = exportacoes.gerar_exportacao(
            "Almoxarifado/Movimentações",
            "Retiradas_2026-12.pdf",
            lambda caminho: Path(caminho).write_bytes(b"PDF antigo"),
            raiz=self.raiz,
        )

        def falhar(caminho):
            Path(caminho).write_bytes(b"PDF incompleto")
            raise RuntimeError("falha simulada durante geração")

        with self.assertRaisesRegex(RuntimeError, "falha simulada"):
            exportacoes.gerar_exportacao(
                "Almoxarifado/Movimentações",
                "Retiradas_2026-12.pdf",
                falhar,
                raiz=self.raiz,
            )
        self.assertEqual(destino.read_bytes(), b"PDF antigo")
        self.assertEqual(
            [x.name for x in destino.parent.iterdir()],
            ["Retiradas_2026-12.pdf"],
        )

    def test_registrar_arquivo_e_listar_por_categoria_com_metadados(self):
        origem = Path(self.temp.name) / "consulta.pdf"
        origem.write_bytes(b"%PDF-consulta")
        destino = exportacoes.registrar_exportacao(
            "Consultas e prontuários",
            "Consulta_123.pdf",
            origem,
            raiz=self.raiz,
        )
        self.assertEqual(destino.read_bytes(), origem.read_bytes())
        categorias = dict(exportacoes.categorias_disponiveis(self.raiz))
        self.assertEqual(
            categorias["Consultas e prontuários"],
            "Consultas e prontuários",
        )
        arquivos = exportacoes.listar_arquivos(
            "Consultas e prontuários", raiz=self.raiz
        )
        self.assertEqual(len(arquivos), 1)
        self.assertEqual(arquivos[0]["nome"], "Consulta_123.pdf")
        self.assertEqual(arquivos[0]["extensao"], ".pdf")
        self.assertGreater(arquivos[0]["tamanho"], 0)
        self.assertTrue(arquivos[0]["caminho"].endswith("Consulta_123.pdf"))

    def test_seletor_nao_exibe_pasta_pai_vazia_como_categoria(self):
        (self.raiz / "Mapas" / "Visitas nutricionais").mkdir(parents=True)
        (self.raiz / "Mapas" / "Copeiras").mkdir(parents=True)
        categorias = dict(exportacoes.categorias_disponiveis(self.raiz))
        self.assertNotIn("Mapas", categorias)
        self.assertEqual(categorias["Mapas / Copeiras"], "Mapas/Copeiras")
        self.assertEqual(
            categorias["Mapas / Visitas nutricionais"],
            "Mapas/Visitas nutricionais",
        )

    def test_impede_traversal_de_categoria_ou_nome(self):
        for categoria in ("../fora", "Mapas/../../fora", "/tmp/fora"):
            with self.subTest(categoria=categoria):
                with self.assertRaises(ValueError):
                    exportacoes.destino_exportacao(
                        categoria, "arquivo.pdf", raiz=self.raiz
                    )
        with self.assertRaises(ValueError):
            exportacoes.destino_exportacao(
                "Mapas", "../fora.pdf", raiz=self.raiz
            )

    def test_abertura_externa_usa_associacao_padrao_do_sistema(self):
        arquivo = exportacoes.gerar_exportacao(
            "Outros", "registro.csv",
            lambda caminho: Path(caminho).write_text("a;b\n1;2", encoding="utf-8"),
            raiz=self.raiz,
        )
        if os.name == "nt":
            caminho_absoluto = str(arquivo.resolve())
            with (
                mock.patch("exportacoes._caminho_curto_windows", return_value=caminho_absoluto),
                mock.patch("exportacoes.os.startfile") as abrir,
            ):
                exportacoes.abrir_arquivo(arquivo)
            abrir.assert_called_once_with(caminho_absoluto)
        else:
            with mock.patch("exportacoes.subprocess.Popen") as abrir:
                exportacoes.abrir_arquivo(arquivo)
            self.assertTrue(abrir.called)
            self.assertEqual(abrir.call_args.args[0][-1], str(arquivo.resolve()))

    def test_abertura_windows_verifica_existencia_com_o_alias_curto(self):
        if os.name != "nt":
            self.skipTest("O fluxo ShellExecute só existe no Windows.")
        arquivo = self.raiz / "Mapas" / "Visitas nutricionais" / (
            "Mapa_Nutricional_DEMONSTRAÇÃO_—_NÃO_UTILIZAR_EM_ATENDIMENTO_2026-12-21.pdf"
        )
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_bytes(b"%PDF-teste")
        alias = r"C:\MAPA_N~1.PDF"
        caminhos_verificados = []

        def existe(caminho):
            caminhos_verificados.append(caminho)
            return caminho == alias

        with (
            mock.patch("exportacoes._caminho_curto_windows", return_value=alias),
            mock.patch("exportacoes.os.path.isfile", side_effect=existe),
            mock.patch("exportacoes.os.startfile") as abrir,
        ):
            exportacoes.abrir_arquivo(arquivo)

        self.assertEqual(caminhos_verificados, [alias])
        abrir.assert_called_once_with(alias)

    def test_caminho_unicode_longo_encurta_pasta_e_preserva_extensao_xlsx(self):
        caminho = (
            self.raiz / "Mapas" / "Visitas nutricionais"
            / "Mapa_Copeiras_Todos_os_setores_2026-12-22.xlsx"
        )
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_bytes(b"PK-teste-xlsx")
        pasta_curta = os.path.join(str(self.raiz.resolve()), "MAPAS", "VISITA~1")
        chamadas = []

        def resolver(pasta):
            chamadas.append(pasta)
            return pasta_curta

        resolvido = exportacoes._caminho_curto_windows(str(caminho.resolve()), resolver=resolver)
        self.assertEqual(chamadas, [str(caminho.parent.resolve())])
        self.assertEqual(resolvido, os.path.join(pasta_curta, caminho.name))
        self.assertEqual(Path(resolvido).name, caminho.name)
        self.assertEqual(Path(resolvido).suffix, ".xlsx")
        self.assertFalse(resolvido.lower().endswith(".xls"))
        self.assertLess(len(resolvido), len(str(caminho.resolve())))

    def test_caminho_original_e_preservado_quando_alias_83_nao_existe(self):
        original = str((self.raiz / "arquivo com acento.pdf").resolve())
        self.assertEqual(
            exportacoes._caminho_curto_windows(
                original,
                resolver=lambda _original: None,
            ),
            original,
        )


    def test_abrir_pasta_sem_categoria_abre_a_raiz_de_exportacoes(self):
        (self.raiz / "Mapas" / "Copeiras").mkdir(parents=True, exist_ok=True)
        (self.raiz / "Cardápios").mkdir(parents=True, exist_ok=True)
        raiz_esperada = str(self.raiz.resolve())

        if os.name == "nt":
            with mock.patch("exportacoes.os.startfile") as abrir:
                resultado = exportacoes.abrir_pasta(raiz=self.raiz)
            self.assertTrue(resultado)
            abrir.assert_called_once()
            # O Windows pode devolver o mesmo diretório por seu alias 8.3
            # (por exemplo, RUNNER~1 em vez de runneradmin).
            self.assertTrue(
                os.path.samefile(abrir.call_args.args[0], raiz_esperada),
                (abrir.call_args.args[0], raiz_esperada),
            )
        else:
            with mock.patch("exportacoes.subprocess.Popen") as abrir:
                resultado = exportacoes.abrir_pasta(raiz=self.raiz)
            self.assertTrue(resultado)
            abrir.assert_called_once_with(["xdg-open", raiz_esperada])

        self.assertTrue((self.raiz / "Mapas" / "Copeiras").is_dir())
        self.assertTrue((self.raiz / "Cardápios").is_dir())

    def test_raiz_e_pasta_da_categoria_sao_criadas(self):
        if os.name == "nt":
            with mock.patch("exportacoes.os.startfile") as abrir:
                exportacoes.abrir_pasta("Fichas técnicas", raiz=self.raiz)
            abrir.assert_called_once_with(str((self.raiz / "Fichas técnicas").resolve()))
        else:
            with mock.patch("exportacoes.subprocess.Popen") as abrir:
                exportacoes.abrir_pasta("Fichas técnicas", raiz=self.raiz)
            self.assertTrue(abrir.called)
            self.assertEqual(
                abrir.call_args.args[0][-1],
                str((self.raiz / "Fichas técnicas").resolve()),
            )
        self.assertTrue((self.raiz / "Fichas técnicas").is_dir())


if __name__ == "__main__":
    unittest.main(verbosity=2)
