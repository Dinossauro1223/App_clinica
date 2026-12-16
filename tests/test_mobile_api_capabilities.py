# -*- coding: utf-8 -*-
"""Contrato público de capacidades da API operacional."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import urlopen

from mobile import servidor as sv


class TestCapacidadesAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-capacidades-")
        self.db = str(Path(self.tmp.name) / "mobile.db")
        sv.preparar_banco(self.db)
        self.server = sv.criar_servidor(self.db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%s/api/capabilities" % self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def test_capacidades_sao_publicas_e_nao_exigem_login(self):
        with urlopen(self.url, timeout=2) as resposta:
            self.assertEqual(resposta.status, 200)
            self.assertIn("application/json", resposta.headers.get("Content-Type", ""))
            dados = json.loads(resposta.read().decode("utf-8"))
        self.assertEqual(dados["schema"], "nutrilab.api.capabilities")
        self.assertEqual(dados["schema_version"], 1)

    def test_capacidades_publicam_v1_sem_forcar_versao_minima_de_cliente(self):
        with urlopen(self.url, timeout=2) as resposta:
            dados = json.loads(resposta.read().decode("utf-8"))
        self.assertEqual(dados["api"]["supported_versions"], ["legacy", "v1"])
        self.assertEqual(dados["api"]["legacy"]["base_path"], "/api")
        self.assertEqual(dados["api"]["legacy"]["status"], "supported_during_migration")
        self.assertEqual(dados["api"]["v1"]["base_path"], "/api/v1")
        self.assertEqual(dados["api"]["v1"]["status"], "supported_via_compatibility_adapter")
        self.assertTrue(dados["api"]["v1"]["same_semantics_as_legacy"])
        self.assertEqual(dados["api"]["versioned_routes"], "/api/v1")
        self.assertEqual(dados["client_compatibility"]["version_negotiation"], "not_enforced")
        self.assertIsNone(dados["client_compatibility"]["minimum_client_versions"])

    def test_capacidades_descrevem_somente_recursos_ja_existentes(self):
        with urlopen(self.url, timeout=2) as resposta:
            dados = json.loads(resposta.read().decode("utf-8"))
        self.assertTrue(dados["features"]["post_idempotency"])
        self.assertTrue(dados["features"]["stable_server_identity"])
        self.assertTrue(dados["features"]["health_check"])
        exportacao = dados["resource_schemas"]["admin_export"]
        self.assertEqual(exportacao["version"], 4)
        self.assertEqual(exportacao["route"], "/api/v1/admin/exportar")
        self.assertEqual(exportacao["legacy_route"], "/api/admin/exportar")
        self.assertTrue(exportacao["requires_admin"])
        self.assertEqual(exportacao["map_snapshot"], "complete_for_requested_day")

    def test_resposta_nao_expoe_dados_de_usuario_ou_rede(self):
        with urlopen(self.url, timeout=2) as resposta:
            corpo = resposta.read().decode("utf-8")
        for campo in ("usuarios", "pacientes", "token", "ip_lan", "ip_tailscale", "server_id"):
            self.assertNotIn('"%s"' % campo, corpo)



    def requisitar(self, caminho, metodo="GET", corpo=None, token=None, operation_id=None):
        from urllib.error import HTTPError
        from urllib.request import Request

        dados = json.dumps(corpo).encode("utf-8") if corpo is not None else None
        cabecalhos = {}
        if corpo is not None:
            cabecalhos["Content-Type"] = "application/json"
        if token:
            cabecalhos["Authorization"] = "Bearer " + token
        if operation_id:
            cabecalhos["X-Nutrilab-Operation-Id"] = operation_id
        pedido = Request(
            self.url.rsplit("/api/capabilities", 1)[0] + caminho,
            data=dados,
            headers=cabecalhos,
            method=metodo,
        )
        try:
            with urlopen(pedido, timeout=2) as resposta:
                bruto = resposta.read()
                return resposta.status, resposta.headers, json.loads(bruto.decode("utf-8") or "{}")
        except HTTPError as erro:
            bruto = erro.read()
            return erro.code, erro.headers, json.loads(bruto.decode("utf-8") or "{}")

    def test_v1_e_anunciada_como_adaptador_sem_remover_api_legada(self):
        codigo_v1, headers_v1, v1 = self.requisitar("/api/v1/capabilities")
        codigo_legacy, headers_legacy, legado = self.requisitar("/api/capabilities")

        self.assertEqual(codigo_v1, 200)
        self.assertEqual(codigo_legacy, 200)
        self.assertEqual(headers_v1.get("X-Nutrilab-Api-Version"), "v1")
        self.assertEqual(headers_legacy.get("X-Nutrilab-Api-Version"), "legacy")
        self.assertEqual(v1, legado)
        self.assertEqual(v1["api"]["supported_versions"], ["legacy", "v1"])
        self.assertEqual(v1["api"]["v1"]["base_path"], "/api/v1")
        self.assertEqual(v1["api"]["v1"]["status"], "supported_via_compatibility_adapter")
        self.assertTrue(v1["api"]["v1"]["same_semantics_as_legacy"])
        self.assertEqual(v1["api"]["versioned_routes"], "/api/v1")
        self.assertEqual(
            v1["resource_schemas"]["admin_export"]["route"],
            "/api/v1/admin/exportar",
        )
        self.assertEqual(
            v1["resource_schemas"]["admin_export"]["legacy_route"],
            "/api/admin/exportar",
        )

    def test_login_versao_v1_reutiliza_o_mesmo_contrato(self):
        codigo, headers, sessao = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo, 200, sessao)
        self.assertEqual(headers.get("X-Nutrilab-Api-Version"), "v1")
        self.assertTrue(sessao.get("token"))

        codigo_eu, headers_eu, usuario = self.requisitar(
            "/api/v1/eu", token=sessao["token"]
        )
        self.assertEqual(codigo_eu, 200, usuario)
        self.assertEqual(headers_eu.get("X-Nutrilab-Api-Version"), "v1")
        self.assertEqual(usuario.get("usuario", {}).get("perfil"), "admin")

    def test_versao_nao_implementada_e_rejeitada_com_426(self):
        codigo, _, erro = self.requisitar("/api/v2/capabilities")
        self.assertEqual(codigo, 426)
        self.assertIn("v2", erro.get("erro", ""))
        self.assertIn("/api/capabilities", erro.get("erro", ""))

    def test_idempotencia_e_compartilhada_entre_rota_legada_e_v1(self):
        codigo_login, _, sessao = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_login, 200, sessao)
        token = sessao["token"]
        operacao = "op-v1-legado-compartilhada-001"

        payload = {
            "nome": "Setor idempotente",
            "prefixo": "ID",
            "inicio": 1,
            "fim": 1,
        }
        primeira_codigo, _, primeira = self.requisitar(
            "/api/admin/setores",
            metodo="POST",
            corpo=payload,
            token=token,
            operation_id=operacao,
        )
        segunda_codigo, headers, segunda = self.requisitar(
            "/api/v1/admin/setores",
            metodo="POST",
            corpo=payload,
            token=token,
            operation_id=operacao,
        )

        self.assertEqual(primeira_codigo, 200, primeira)
        self.assertEqual(segunda_codigo, 200, segunda)
        self.assertEqual(headers.get("X-Nutrilab-Api-Version"), "v1")
        self.assertEqual(segunda, primeira)


    def test_v1_nao_permite_contornar_permissoes_do_perfil(self):
        codigo_admin, _, admin = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_admin, 200, admin)
        token_admin = admin["token"]

        codigo_setor, _, setor = self.requisitar(
            "/api/v1/admin/setores",
            metodo="POST",
            corpo={"nome": "Clinica A", "prefixo": "A", "inicio": 1, "fim": 2},
            token=token_admin,
        )
        self.assertEqual(codigo_setor, 200, setor)

        codigo_usuario, _, usuario = self.requisitar(
            "/api/v1/admin/usuarios",
            metodo="POST",
            corpo={
                "login": "copa_v1",
                "nome": "Equipe Copa",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha123",
            },
            token=token_admin,
        )
        self.assertEqual(codigo_usuario, 200, usuario)

        codigo_login, _, copa = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "copa_v1", "senha": "senha123"},
        )
        self.assertEqual(codigo_login, 200, copa)

        codigo_negado, _, erro = self.requisitar(
            "/api/v1/admin/usuarios", token=copa["token"]
        )
        self.assertEqual(codigo_negado, 403)
        self.assertIn("administrador", erro.get("erro", "").casefold())

    def test_endpoint_de_atualizacao_mobile_tambem_aceita_alias_v1(self):
        from pathlib import Path
        from unittest.mock import patch

        raiz = Path(self.tmp.name) / "instalacao"
        saida = raiz / "apk" / "saida"
        saida.mkdir(parents=True)
        (raiz / "version.properties").write_text(
            "versionName=1.2.0\nversionCode=30000003\n", encoding="utf-8"
        )
        (saida / "NutriLab-Mobile.apk").write_bytes(b"APK-SINTETICO-V1")
        with patch.object(sv, "AQUI", raiz):
            codigo, headers, dados = self.requisitar("/api/v1/mobile/update")
        self.assertEqual(codigo, 200, dados)
        self.assertEqual(headers.get("X-Nutrilab-Api-Version"), "v1")
        self.assertTrue(dados["disponivel"])
        self.assertEqual(dados["version_name"], "1.2.0")


if __name__ == "__main__":
    unittest.main(verbosity=2)
