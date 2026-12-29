"""Testes da publicação segura do pacote desktop do NutriLab."""
from pathlib import Path
import os
import tempfile
import unittest
from unittest import mock

from tools.instalar_pacote_desktop import ErroInstalacao, instalar_pacote


class TestInstalarPacoteDesktop(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.raiz = Path(self.temp.name)
        self.origem = self.raiz / "dist" / "NutriLab"
        self.destino = self.raiz / "Executavel do programa"
        (self.origem / "_internal").mkdir(parents=True)
        (self.origem / "NutriLab.exe").write_bytes(b"novo-executavel")
        (self.origem / "_internal" / "python312.dll").write_bytes(b"nova-dll")

    def criar_instalacao_anterior(self):
        (self.destino / "_internal").mkdir(parents=True)
        (self.destino / "NutriLab.exe").write_bytes(b"executavel-antigo")
        (self.destino / "_internal" / "python312.dll").write_bytes(b"dll-antiga")

    def test_publica_pacote_validado_e_substitui_a_versao_anterior(self):
        self.criar_instalacao_anterior()

        resultado = instalar_pacote(self.origem, self.destino)

        self.assertEqual(resultado, self.destino)
        self.assertEqual((self.destino / "NutriLab.exe").read_bytes(), b"novo-executavel")
        self.assertEqual(
            (self.destino / "_internal" / "python312.dll").read_bytes(), b"nova-dll"
        )
        self.assertFalse(self.destino.with_name(self.destino.name + ".__novo").exists())
        self.assertFalse(
            self.destino.with_name(self.destino.name + ".__anterior").exists()
        )

    def test_pacote_incompleto_preserva_a_instalacao_atual(self):
        self.criar_instalacao_anterior()
        (self.origem / "_internal" / "python312.dll").unlink()

        with self.assertRaises(ErroInstalacao):
            instalar_pacote(self.origem, self.destino)

        self.assertEqual((self.destino / "NutriLab.exe").read_bytes(), b"executavel-antigo")
        self.assertEqual(
            (self.destino / "_internal" / "python312.dll").read_bytes(), b"dll-antiga"
        )

    def test_bloqueio_do_windows_na_pasta_atual_nao_apaga_a_versao_anterior(self):
        self.criar_instalacao_anterior()
        replace_real = os.replace

        def replace_com_bloqueio(origem, destino):
            if Path(origem) == self.destino and Path(destino) == self.destino.with_name(
                self.destino.name + ".__anterior"
            ):
                raise PermissionError("arquivo em uso")
            return replace_real(origem, destino)

        with mock.patch("tools.instalar_pacote_desktop.os.replace", side_effect=replace_com_bloqueio):
            with mock.patch("tools.instalar_pacote_desktop.time.sleep"):
                with self.assertRaisesRegex(ErroInstalacao, "Feche todas as janelas"):
                    instalar_pacote(self.origem, self.destino)

        self.assertEqual((self.destino / "NutriLab.exe").read_bytes(), b"executavel-antigo")
        self.assertFalse(self.destino.with_name(self.destino.name + ".__novo").exists())

    def test_publicacao_repete_bloqueio_transitorio_e_conclui(self):
        self.criar_instalacao_anterior()
        temporaria = self.destino.with_name(self.destino.name + ".__novo")
        replace_real = os.replace
        tentativas_publicacao = 0

        def replace_com_bloqueio_transitorio(origem, destino):
            nonlocal tentativas_publicacao
            if Path(origem) == temporaria and Path(destino) == self.destino:
                tentativas_publicacao += 1
                if tentativas_publicacao < 3:
                    raise PermissionError(5, "Acesso negado temporário")
            return replace_real(origem, destino)

        with mock.patch(
            "tools.instalar_pacote_desktop.os.replace",
            side_effect=replace_com_bloqueio_transitorio,
        ):
            with mock.patch("tools.instalar_pacote_desktop.time.sleep") as dormir:
                resultado = instalar_pacote(self.origem, self.destino)

        self.assertEqual(resultado, self.destino)
        self.assertEqual(tentativas_publicacao, 3)
        self.assertEqual(dormir.call_count, 2)
        self.assertEqual((self.destino / "NutriLab.exe").read_bytes(), b"novo-executavel")
        self.assertFalse(temporaria.exists())
        self.assertFalse(self.destino.with_name(self.destino.name + ".__anterior").exists())

    def test_falha_ao_publicar_restaura_a_pasta_anterior(self):
        self.criar_instalacao_anterior()
        temporaria = self.destino.with_name(self.destino.name + ".__novo")
        replace_real = os.replace

        def replace_com_falha_na_publicacao(origem, destino):
            if Path(origem) == temporaria and Path(destino) == self.destino:
                raise PermissionError("falha simulada na publicação")
            return replace_real(origem, destino)

        with mock.patch(
            "tools.instalar_pacote_desktop.os.replace",
            side_effect=replace_com_falha_na_publicacao,
        ):
            with mock.patch("tools.instalar_pacote_desktop.time.sleep"):
                with self.assertRaisesRegex(ErroInstalacao, "versão anterior foi restaurada"):
                    instalar_pacote(self.origem, self.destino)

        self.assertEqual((self.destino / "NutriLab.exe").read_bytes(), b"executavel-antigo")
        self.assertFalse(self.destino.with_name(self.destino.name + ".__anterior").exists())
        self.assertFalse(temporaria.exists())

    def test_recupera_backup_de_execucao_interrompida_antes_da_atualizacao(self):
        backup = self.destino.with_name(self.destino.name + ".__anterior")
        (backup / "_internal").mkdir(parents=True)
        (backup / "NutriLab.exe").write_bytes(b"executavel-antigo")
        (backup / "_internal" / "python312.dll").write_bytes(b"dll-antiga")

        instalar_pacote(self.origem, self.destino)

        self.assertEqual((self.destino / "NutriLab.exe").read_bytes(), b"novo-executavel")
        self.assertFalse(backup.exists())


if __name__ == "__main__":
    unittest.main()
