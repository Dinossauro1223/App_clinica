"""Testes do instalador versionado do executável servidor."""
import hashlib
import os
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile

from mobile import service_control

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
    def test_versao_padrao_do_servidor_corresponde_ao_arquivo_canonico(self):
        propriedades = (
            Path(__file__).resolve().parents[1] / "mobile" / "server_version.properties"
        ).read_text(encoding="utf-8")
        valores = dict(
            linha.split("=", 1)
            for linha in propriedades.splitlines()
            if linha.strip() and not linha.lstrip().startswith("#") and "=" in linha
        )
        self.assertEqual(SERVER_VERSION, valores.get("version"))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-server-install-")
        self.raiz = Path(self.tmp.name)
        self.db = self.raiz / "dados" / "mobile.db"
        self.zip = self.raiz / "NutriLab-Servidor.zip"

    def tearDown(self):
        self.tmp.cleanup()

    def test_bootstrap_desktop_so_ocorre_para_banco_novo_ou_servidor_legado(self):
        # Sem standalone, preserva o caminho de compatibilidade antigo.
        self.db.parent.mkdir(parents=True, exist_ok=True)
        self.db.write_bytes(b"SQLite existente")
        self.assertTrue(
            mobile_server_install.precisa_preparar_banco_no_desktop(
                self.db, servidor_standalone=False
            )
        )

        # Com standalone, banco existente pertence às migrações do servidor.
        self.assertFalse(
            mobile_server_install.precisa_preparar_banco_no_desktop(
                self.db, servidor_standalone=True
            )
        )

        # Banco ausente ou arquivo vazio exige bootstrap inicial no desktop.
        ausente = self.raiz / "novo" / "mobile.db"
        self.assertTrue(
            mobile_server_install.precisa_preparar_banco_no_desktop(
                ausente, servidor_standalone=True
            )
        )
        vazio = self.raiz / "vazio.db"
        vazio.touch()
        self.assertTrue(
            mobile_server_install.precisa_preparar_banco_no_desktop(
                vazio, servidor_standalone=True
            )
        )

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

    def test_le_versao_semantica_do_pacote_embutido_sem_instalar_ou_extrair(self):
        base = self.raiz / "recursos"
        compartilhamento = base / "compartilhamento"
        compartilhamento.mkdir(parents=True)
        pacote = compartilhamento / mobile_server_install.NOME_PACOTE
        criar_zip_servidor(pacote, versao="1.1.0", conteudo_exe=b"server-1.1.0")

        self.assertEqual(
            mobile_server_install.obter_versao_pacote_embutido(base),
            "1.1.0",
        )
        self.assertTrue(mobile_server_install.versao_semantica_superior("1.1.0", "1.0.0"))
        self.assertFalse(mobile_server_install.versao_semantica_superior("1.1.0", "1.1.0"))
        self.assertFalse(mobile_server_install.versao_semantica_superior("1.0.9", "1.1.0"))
        self.assertEqual(
            mobile_server_install.listar_servidores_instalados(self.db),
            [],
            "a leitura da versão publicada não pode instalar nem extrair o pacote",
        )

    def test_pacote_embutido_sem_manifesto_unico_nao_publica_versao(self):
        base = self.raiz / "recursos"
        compartilhamento = base / "compartilhamento"
        compartilhamento.mkdir(parents=True)
        pacote = compartilhamento / mobile_server_install.NOME_PACOTE
        with zipfile.ZipFile(pacote, "w", zipfile.ZIP_DEFLATED) as arquivo:
            arquivo.writestr("NutriLabServidor.exe", b"exe")
        with self.assertRaises(mobile_server_install.ErroPacoteServidor):
            mobile_server_install.obter_versao_pacote_embutido(base)
        self.assertEqual(mobile_server_install.listar_servidores_instalados(self.db), [])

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

    def test_atualizacao_do_desktop_reutiliza_servidor_instalado_mesmo_com_build_diferente(self):
        base = self.raiz / "recursos"
        compartilhamento = base / "compartilhamento"
        compartilhamento.mkdir(parents=True)
        self.db.parent.mkdir(parents=True, exist_ok=True)
        self.db.write_bytes(b"banco-mobile-persistente-com-dados-clinicos")

        criar_zip_servidor(
            self.zip, versao="1.0.0", conteudo_exe=b"servidor-antigo", build="build-antiga",
        )
        antiga = mobile_server_install.instalar_pacote_servidor(self.zip, self.db)
        bytes_banco_antes = self.db.read_bytes()

        # Uma nova compilação desktop embute o mesmo release do servidor, mas
        # com SHA/build e binários diferentes. Isso não é atualização do servidor.
        novo_bundle = compartilhamento / mobile_server_install.NOME_PACOTE
        criar_zip_servidor(
            novo_bundle,
            versao="1.0.0",
            conteudo_exe=b"servidor-novo-embutido-no-desktop",
            build="commit-desktop-novo",
        )
        selecionado = mobile_server_install.obter_servidor_para_iniciar(self.db, base)

        self.assertEqual(selecionado, antiga)
        self.assertEqual(selecionado.read_bytes(), b"servidor-antigo")
        self.assertEqual(self.db.read_bytes(), bytes_banco_antes)
        self.assertEqual(
            [item["versao"] for item in mobile_server_install.listar_servidores_instalados(self.db)],
            ["1.0.0"],
        )

    def test_reutiliza_servidor_instalado_quando_desktop_novo_nao_embute_pacote(self):
        criar_zip_servidor(self.zip, versao="1.0.0", conteudo_exe=b"servidor-persistente")
        instalado = mobile_server_install.instalar_pacote_servidor(self.zip, self.db)

        selecionado = mobile_server_install.obter_servidor_para_iniciar(
            self.db, self.raiz / "recursos-sem-servidor",
        )

        self.assertEqual(selecionado, instalado)
        self.assertEqual(selecionado.read_bytes(), b"servidor-persistente")

    def test_bundle_com_versao_de_servidor_inferior_nao_faz_downgrade(self):
        base = self.raiz / "recursos"
        compartilhamento = base / "compartilhamento"
        compartilhamento.mkdir(parents=True)
        zip_novo = self.raiz / "servidor-1.2.0.zip"
        criar_zip_servidor(zip_novo, versao="1.2.0", conteudo_exe=b"servidor-1.2.0")
        instalado = mobile_server_install.instalar_pacote_servidor(zip_novo, self.db)

        bundle_antigo = compartilhamento / mobile_server_install.NOME_PACOTE
        criar_zip_servidor(
            bundle_antigo, versao="1.0.0", conteudo_exe=b"servidor-1.0.0",
        )
        selecionado = mobile_server_install.obter_servidor_para_iniciar(self.db, base)

        self.assertEqual(selecionado, instalado)
        self.assertEqual(selecionado.parent.name, "1.2.0")
        self.assertEqual(selecionado.read_bytes(), b"servidor-1.2.0")
        self.assertEqual(
            [item["versao"] for item in mobile_server_install.listar_servidores_instalados(self.db)],
            ["1.2.0"],
        )

    def test_sem_bundle_e_sem_instalacao_retorna_none_para_fallback_legado(self):
        self.assertIsNone(
            mobile_server_install.obter_servidor_para_iniciar(self.db, self.raiz / "recursos")
        )


    def _instalar_versoes_para_retencao(self, versoes):
        instalados = {}
        for versao in versoes:
            arquivo_zip = self.raiz / ("retencao-%s.zip" % versao)
            criar_zip_servidor(
                arquivo_zip,
                versao=versao,
                conteudo_exe=("servidor-" + versao).encode("utf-8"),
                build="build-" + versao,
            )
            instalados[versao] = mobile_server_install.instalar_pacote_servidor(
                arquivo_zip, self.db
            )
        return instalados

    def _simular_servidor_ativo(self, versao):
        from types import SimpleNamespace

        return (
            mock.patch(
                "mobile_server_manager.consultar_status_servidor",
                return_value=SimpleNamespace(
                    estado="ready",
                    versao=versao,
                    build="build-" + versao,
                    detalhe="ok",
                ),
            ),
            mock.patch(
                "mobile_server_install.service_control.ler_arquivo_controle",
                return_value={
                    "pid": 12345,
                    "port": 8765,
                    "database_id": service_control.identidade_banco(self.db),
                    "server_version": versao,
                    "server_build": "build-" + versao,
                    "token": "T" * 43,
                },
            ),
        )

    def test_previa_preserva_as_tres_mais_recentes_e_a_versao_ativa(self):
        versoes = ["1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0"]
        instalados = self._instalar_versoes_para_retencao(versoes)
        patch_status, patch_controle = self._simular_servidor_ativo("1.1.0")

        with patch_status, patch_controle:
            plano = mobile_server_install.planejar_limpeza_servidores_antigos(self.db)

        self.assertEqual(plano["status"], "pronto")
        self.assertEqual(plano["ativa"]["versao"], "1.1.0")
        self.assertEqual(
            [item["versao"] for item in plano["retidas"]],
            ["1.1.0", "1.3.0", "1.4.0", "1.5.0"],
        )
        self.assertEqual(
            [item["versao"] for item in plano["remover"]],
            ["1.0.0", "1.2.0"],
        )
        for versao in versoes:
            if versao in ("1.0.0", "1.2.0"):
                self.assertTrue(instalados[versao].exists())

    def test_limpeza_nao_remove_nada_sem_confirmacao_explicita(self):
        versoes = ["1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0"]
        self._instalar_versoes_para_retencao(versoes)
        patch_status, patch_controle = self._simular_servidor_ativo("1.2.0")

        with patch_status, patch_controle:
            resultado = mobile_server_install.limpar_servidores_antigos(
                self.db, confirmar=False
            )

        self.assertEqual(resultado["status"], "pronto")
        self.assertNotIn("removidos", resultado)
        self.assertEqual(resultado["remover"] and len(resultado["remover"]), 2)
        self.assertEqual(
            [item["versao"] for item in mobile_server_install.listar_servidores_instalados(self.db)],
            versoes,
        )

    def test_limpeza_confirmada_preserva_ativa_e_rollback_da_versao_mais_nova(self):
        versoes = ["1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0"]
        instalados = self._instalar_versoes_para_retencao(versoes)
        patch_status, patch_controle = self._simular_servidor_ativo("1.1.0")
        with patch_status, patch_controle:
            previa = mobile_server_install.planejar_limpeza_servidores_antigos(self.db)
            confirmadas = [{"versao": item["versao"], "build": item["build"]} for item in previa["remover"]]
            resultado = mobile_server_install.limpar_servidores_antigos(self.db, confirmar=True, versoes_confirmadas=confirmadas)
        self.assertEqual(resultado["status"], "concluido")
        self.assertEqual([item["versao"] for item in resultado["removidos"]], ["1.0.0", "1.2.0"])
        restantes = mobile_server_install.listar_servidores_instalados(self.db)
        self.assertEqual([item["versao"] for item in restantes], ["1.1.0", "1.3.0", "1.4.0", "1.5.0"])
        self.assertTrue(instalados["1.1.0"].is_file())
        anterior = mobile_server_install.obter_servidor_anterior(self.db, instalados["1.5.0"])
        self.assertEqual(anterior, instalados["1.4.0"])
    def test_limpeza_aborta_quando_lista_de_versoes_muda_apos_confirmacao(self):
        versoes = ["1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0"]
        instalados = self._instalar_versoes_para_retencao(versoes)
        status_preview, control_preview = self._simular_servidor_ativo("1.1.0")
        with status_preview, control_preview:
            previa = mobile_server_install.planejar_limpeza_servidores_antigos(self.db)
        confirmadas = [{"versao": item["versao"], "build": item["build"]} for item in previa["remover"]]
        status_atual, control_atual = self._simular_servidor_ativo("1.3.0")
        with status_atual, control_atual:
            with self.assertRaisesRegex(mobile_server_install.ErroPacoteServidor, "mudou desde a prévia confirmada"):
                mobile_server_install.limpar_servidores_antigos(self.db, confirmar=True, versoes_confirmadas=confirmadas)
        self.assertTrue(all(caminho.is_file() for caminho in instalados.values()))
    def test_limpeza_falha_fechada_sem_arquivo_de_controle_local(self):
        versoes = ["1.0.0", "1.1.0", "1.2.0", "1.3.0"]
        instalados = self._instalar_versoes_para_retencao(versoes)
        patch_status, patch_controle = self._simular_servidor_ativo("1.3.0")
        with patch_status, patch_controle:
            previa = mobile_server_install.planejar_limpeza_servidores_antigos(self.db)
        confirmadas = [{"versao": item["versao"], "build": item["build"]} for item in previa["remover"]]
        from types import SimpleNamespace
        with (
            mock.patch("mobile_server_manager.consultar_status_servidor", return_value=SimpleNamespace(estado="ready", versao="1.3.0", build="build-1.3.0", detalhe="ok")),
            mock.patch("mobile_server_install.service_control.ler_arquivo_controle", return_value=None),
        ):
            with self.assertRaises(mobile_server_install.ErroPacoteServidor):
                mobile_server_install.limpar_servidores_antigos(self.db, confirmar=True, versoes_confirmadas=confirmadas)
        self.assertTrue(all(caminho.is_file() for caminho in instalados.values()))
    def test_limpeza_confirmada_exige_lista_exata_de_versoes(self):
        versoes = ["1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0"]
        instalados = self._instalar_versoes_para_retencao(versoes)
        patch_status, patch_controle = self._simular_servidor_ativo("1.2.0")
        with patch_status, patch_controle:
            with self.assertRaisesRegex(mobile_server_install.ErroPacoteServidor, "exige a lista exata"):
                mobile_server_install.limpar_servidores_antigos(self.db, confirmar=True)
        self.assertTrue(all(caminho.is_file() for caminho in instalados.values()))
    def test_limpeza_bloqueia_health_check_de_outro_banco_ou_servico(self):
        self._instalar_versoes_para_retencao(
            ["1.0.0", "1.1.0", "1.2.0", "1.3.0"]
        )
        from types import SimpleNamespace
        with mock.patch(
            "mobile_server_manager.consultar_status_servidor",
            return_value=SimpleNamespace(
                estado="database_mismatch", versao="1.3.0", build="build-1.3.0",
                detalhe="banco divergente",
            ),
        ):
            with self.assertRaises(mobile_server_install.ErroPacoteServidor):
                mobile_server_install.planejar_limpeza_servidores_antigos(self.db)

    def test_retencao_minima_exige_duas_versoes_para_rollback(self):
        with self.assertRaises(ValueError):
            mobile_server_install.planejar_limpeza_servidores_antigos(
                self.db, manter_ultimas=1
            )

    def test_previa_sem_excesso_de_versoes_nao_precisa_tocar_no_servidor(self):
        self._instalar_versoes_para_retencao(["1.0.0", "1.1.0", "1.2.0"])
        with mock.patch(
            "mobile_server_manager.consultar_status_servidor",
            side_effect=AssertionError("sem candidatos não deve consultar o servidor"),
        ):
            plano = mobile_server_install.planejar_limpeza_servidores_antigos(self.db)
        self.assertEqual(plano["status"], "nada_a_limpar")
        self.assertEqual(plano["remover"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
