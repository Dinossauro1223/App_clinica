"""Testes do instalador versionado do executável servidor."""
import hashlib
import os
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

import mobile_server_install
from mobile.server_metadata import SERVICE_ID, SERVER_VERSION


def criar_zip_servidor(destino, versao="1.0.0", conteudo_exe=b"servidor-exe-v1", build="teste"):
    arquivos = {
        "NutriLabServidor.exe": conteudo_exe,
        "_internal/python312.dll": b"runtime-standalone",
    }
    manifesto = {
        "schema": mobile_server_install.SCHEMA,
        "schema_version": mobile_server_install.SCHEMA_VERSION,
        "service": SERVICE_ID,
        "health_schema_version": 2,
        "server_version": versao,
        "server_build": build,
        "api_versions": ["legacy", "v1"],
        "executable": mobile_server_install.EXECUTAVEL,
        "files": {
            nome: hashlib.sha256(dados).hexdigest()
            for nome, dados in arquivos.items()
        },
    }
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as pacote:
        for nome, dados in arquivos.items():
            pacote.writestr(nome, dados)
        pacote.writestr(
            "manifest.json",
            json.dumps(manifesto, ensure_ascii=False).encode("utf-8"),
        )
    return Path(destino)


class TestInstalacaoServidorMobile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-server-install-")
        self.raiz = Path(self.tmp.name)
        self.db = self.raiz / "dados" / "mobile.db"
        self.zip = self.raiz / "NutriLab-Servidor.zip"

    def tearDown(self):
        self.tmp.cleanup()

    def test_instala_em_pasta_de_dados_versionada_e_valida_os_hashes(self):
        criar_zip_servidor(self.zip)
        executavel = mobile_server_install.instalar_pacote_servidor(self.zip, self.db)
        esperado = (
            self.raiz / "dados" / "servidor_mobile" / "versions" / "1.0.0"
            / "NutriLabServidor.exe"
        )
        self.assertTrue(os.path.samefile(executavel, esperado))
        self.assertTrue(executavel.is_file())
        self.assertEqual(executavel.read_bytes(), b"servidor-exe-v1")
        self.assertTrue((executavel.parent / "manifest.json").is_file())
        instalacoes = mobile_server_install.listar_servidores_instalados(self.db)
        self.assertEqual([item["versao"] for item in instalacoes], ["1.0.0"])
        metadados = mobile_server_install.metadados_servidor_instalado(executavel)
        self.assertEqual(metadados["server_version"], "1.0.0")
        self.assertEqual(metadados["server_build"], "teste")

    def test_instalacao_nao_substitui_uma_versao_ja_existente(self):
        criar_zip_servidor(self.zip, conteudo_exe=b"original", build="build-1")
        primeiro = mobile_server_install.instalar_pacote_servidor(self.zip, self.db)
        mesma_build = mobile_server_install.instalar_pacote_servidor(self.zip, self.db)
        self.assertEqual(primeiro, mesma_build)

        criar_zip_servidor(self.zip, conteudo_exe=b"tentativa de sobrescrita", build="build-2")
        with self.assertRaises(FileExistsError):
            mobile_server_install.instalar_pacote_servidor(self.zip, self.db)
        self.assertEqual(primeiro.read_bytes(), b"original")

    def test_rejeita_caminho_de_travessia_no_zip_antes_de_extrair(self):
        manifesto = {
            "schema": mobile_server_install.SCHEMA,
            "schema_version": mobile_server_install.SCHEMA_VERSION,
            "service": SERVICE_ID,
            "health_schema_version": 2,
            "server_version": SERVER_VERSION,
            "server_build": "teste",
            "api_versions": ["legacy", "v1"],
            "executable": mobile_server_install.EXECUTAVEL,
            "files": {
                "../fora.exe": hashlib.sha256(b"nao").hexdigest(),
                mobile_server_install.EXECUTAVEL: hashlib.sha256(b"exe").hexdigest(),
            },
        }
        with zipfile.ZipFile(self.zip, "w", zipfile.ZIP_DEFLATED) as pacote:
            pacote.writestr("../fora.exe", b"nao")
            pacote.writestr(mobile_server_install.EXECUTAVEL, b"exe")
            pacote.writestr("manifest.json", json.dumps(manifesto))
        with self.assertRaises(mobile_server_install.ErroPacoteServidor):
            mobile_server_install.instalar_pacote_servidor(self.zip, self.db)
        self.assertFalse((self.raiz / "fora.exe").exists())

    def test_rejeita_hash_divergente_sem_publicar_instalacao_parcial(self):
        arquivos = {
            "NutriLabServidor.exe": b"binario alterado",
            "_internal/python312.dll": b"runtime-standalone",
        }
        manifesto = {
            "schema": mobile_server_install.SCHEMA,
            "schema_version": mobile_server_install.SCHEMA_VERSION,
            "service": SERVICE_ID,
            "health_schema_version": 2,
            "server_version": "1.0.0",
            "server_build": "teste",
            "api_versions": ["legacy", "v1"],
            "executable": mobile_server_install.EXECUTAVEL,
            "files": {
                "NutriLabServidor.exe": hashlib.sha256(b"servidor-exe-v1").hexdigest(),
                "_internal/python312.dll": hashlib.sha256(arquivos["_internal/python312.dll"]).hexdigest(),
            },
        }
        with zipfile.ZipFile(self.zip, "w", zipfile.ZIP_DEFLATED) as pacote:
            for nome, dados in arquivos.items():
                pacote.writestr(nome, dados)
            pacote.writestr("manifest.json", json.dumps(manifesto))

        with self.assertRaises(mobile_server_install.ErroPacoteServidor):
            mobile_server_install.instalar_pacote_servidor(self.zip, self.db)
        self.assertFalse(
            (self.raiz / "dados" / "servidor_mobile" / "versions" / "1.0.0").exists()
        )

    def test_rejeita_caminhos_que_colidem_por_diferenca_de_caixa(self):
        manifesto = {
            "schema": mobile_server_install.SCHEMA,
            "schema_version": mobile_server_install.SCHEMA_VERSION,
            "service": SERVICE_ID,
            "health_schema_version": 2,
            "server_version": "1.0.0",
            "server_build": "teste",
            "api_versions": ["legacy", "v1"],
            "executable": mobile_server_install.EXECUTAVEL,
            "files": {
                "NutriLabServidor.exe": hashlib.sha256(b"exe").hexdigest(),
                "data/Config.json": hashlib.sha256(b"one").hexdigest(),
                "data/config.json": hashlib.sha256(b"two").hexdigest(),
            },
        }
        with zipfile.ZipFile(self.zip, "w", zipfile.ZIP_DEFLATED) as pacote:
            pacote.writestr("NutriLabServidor.exe", b"exe")
            pacote.writestr("data/Config.json", b"one")
            pacote.writestr("data/config.json", b"two")
            pacote.writestr("manifest.json", json.dumps(manifesto))
        with self.assertRaises(mobile_server_install.ErroPacoteServidor):
            mobile_server_install.instalar_pacote_servidor(self.zip, self.db)

    def test_rejeita_pacote_com_quantidade_excessiva_de_arquivos(self):
        with zipfile.ZipFile(self.zip, "w", zipfile.ZIP_DEFLATED) as pacote:
            for indice in range(mobile_server_install.MAX_ARQUIVOS_PACOTE + 1):
                pacote.writestr("data/%05d.txt" % indice, b"")
            pacote.writestr("manifest.json", "{}")
        with self.assertRaises(mobile_server_install.ErroPacoteServidor):
            mobile_server_install.instalar_pacote_servidor(self.zip, self.db)

    def test_obter_servidor_instala_bundle_embutido_e_prefere_versao_mais_nova(self):
        base = self.raiz / "recursos"
        compartilhamento = base / "compartilhamento"
        compartilhamento.mkdir(parents=True)
        criar_zip_servidor(self.zip, versao="1.0.0")
        mobile_server_install.instalar_pacote_servidor(self.zip, self.db)

        novo = compartilhamento / mobile_server_install.NOME_PACOTE
        criar_zip_servidor(novo, versao="1.1.0", conteudo_exe=b"servidor-exe-v1.1")
        executavel = mobile_server_install.obter_servidor_para_iniciar(self.db, base)

        self.assertEqual(executavel.parent.name, "1.1.0")
        self.assertEqual(executavel.read_bytes(), b"servidor-exe-v1.1")
        self.assertEqual(
            [item["versao"] for item in mobile_server_install.listar_servidores_instalados(self.db)],
            ["1.0.0", "1.1.0"],
        )

    def test_localiza_versao_anterior_integra_para_rollback(self):
        versoes = [
            ("1.0.0", b"servidor-v1"),
            ("1.1.0", b"servidor-v1.1"),
            ("1.2.0", b"servidor-v1.2"),
        ]
        executaveis = {}
        for versao, conteudo in versoes:
            arquivo_zip = self.raiz / ("servidor-%s.zip" % versao)
            criar_zip_servidor(arquivo_zip, versao=versao, conteudo_exe=conteudo)
            executaveis[versao] = mobile_server_install.instalar_pacote_servidor(
                arquivo_zip, self.db
            )

        anterior = mobile_server_install.obter_servidor_anterior(
            self.db, executaveis["1.2.0"]
        )
        self.assertEqual(anterior, executaveis["1.1.0"])
        self.assertEqual(anterior.read_bytes(), b"servidor-v1.1")

        self.assertIsNone(
            mobile_server_install.obter_servidor_anterior(
                self.db, executaveis["1.0.0"]
            )
        )
        self.assertIsNone(
            mobile_server_install.obter_servidor_anterior(
                self.db, self.raiz / "nao-instalado" / "NutriLabServidor.exe"
            )
        )

    def test_bundle_com_mesma_versao_e_build_diferente_nao_cai_silenciosamente_na_versao_antiga(self):
        base = self.raiz / "recursos"
        compartilhamento = base / "compartilhamento"
        compartilhamento.mkdir(parents=True)

        criar_zip_servidor(self.zip, versao="1.0.0", conteudo_exe=b"servidor-antigo", build="build-antiga")
        antiga = mobile_server_install.instalar_pacote_servidor(self.zip, self.db)

        novo_bundle = compartilhamento / mobile_server_install.NOME_PACOTE
        criar_zip_servidor(
            novo_bundle,
            versao="1.0.0",
            conteudo_exe=b"servidor-novo",
            build="build-nova",
        )
        with self.assertRaises(FileExistsError):
            mobile_server_install.obter_servidor_para_iniciar(self.db, base)

        self.assertEqual(antiga.read_bytes(), b"servidor-antigo")
        self.assertEqual(
            [item["versao"] for item in mobile_server_install.listar_servidores_instalados(self.db)],
            ["1.0.0"],
        )

    def test_sem_bundle_e_sem_instalacao_retorna_none_para_fallback_legado(self):
        self.assertIsNone(
            mobile_server_install.obter_servidor_para_iniciar(self.db, self.raiz / "recursos")
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
