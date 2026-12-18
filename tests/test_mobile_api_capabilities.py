# -*- coding: utf-8 -*-
"""Contrato público de capacidades da API operacional."""
import json
import tempfile
import threading
import unittest
from contextlib import closing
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
        transferencias = dados["resource_schemas"]["admin_stock_transfers"]
        self.assertEqual(transferencias["version"], 1)
        self.assertEqual(
            transferencias["read_route"],
            "/api/v1/admin/movimentos/transferencias",
        )
        self.assertTrue(transferencias["requires_admin"])
        self.assertEqual(transferencias["pagination"], ["limite", "offset"])
        self.assertIn("historical_unit_price", transferencias["preserves"])
        self.assertIn("historical_total_cost", transferencias["preserves"])
        menu = dados["resource_schemas"]["admin_menu_publication"]
        self.assertEqual(menu["version"], 1)
        self.assertEqual(menu["write_route"], "/api/v1/admin/menu-dia/publicar")
        self.assertEqual(menu["read_route"], "/api/v1/menu-dia")
        self.assertTrue(menu["requires_admin"])
        self.assertIn("versioned_snapshots", menu["preserves"])
        producao = dados["resource_schemas"]["production_history"]
        self.assertEqual(producao["version"], 1)
        self.assertEqual(producao["read_route"], "/api/v1/menu-dia/producao")
        self.assertEqual(producao["pagination"], ["limite", "offset"])
        self.assertIn("cuba_measurements", producao["preserves"])
        relatorio = dados["resource_schemas"]["meal_service_report"]
        self.assertEqual(relatorio["version"], 1)
        self.assertEqual(relatorio["read_route"], "/api/v1/refeicoes/relatorio")
        self.assertTrue(relatorio["requires_staff"])
        self.assertIn("historical_total_cost", relatorio["preserves"])
        autorizacoes = dados["resource_schemas"]["companion_authorizations"]
        self.assertEqual(autorizacoes["version"], 1)
        self.assertEqual(autorizacoes["read_route"], "/api/v1/refeicoes/autorizacoes")
        self.assertEqual(autorizacoes["write_route"], "/api/v1/refeicoes/autorizacoes/{id}")
        self.assertTrue(autorizacoes["global_read_requires_admin"])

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

    def test_sincronizacao_http_catalogo_suplementos_atualiza_lote_e_eh_idempotente(self):
        codigo_login, _, sessao = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_login, 200, sessao)
        token = sessao["token"]
        payload = {
            "suplementos": [
                {
                    "id_suplemento": 91001,
                    "nome": "Suplemento Sintético A",
                    "modulo": "Fórmula completa",
                    "emb_qtd": 200,
                    "emb_un": "ml",
                    "kcal_100": 1.5,
                    "ptn_100": 0.06,
                    "dose_ref": 150,
                    "unidade_dose_ref": "ml",
                    "volume_final_ref_ml": 200,
                    "rotulo_medida": "Frasco",
                },
                {
                    "id_suplemento": 91002,
                    "nome": "Suplemento Sintético B",
                    "modulo": "Módulo de proteína",
                    "emb_qtd": 300,
                    "emb_un": "g",
                    "gramas_por_medida": 12.5,
                },
            ]
        }
        operacao = "desktop-catalogo-sintetico-001"
        codigo_legado, _, primeira = self.requisitar(
            "/api/admin/desktop/suplementos/sincronizar",
            metodo="POST",
            corpo=payload,
            token=token,
            operation_id=operacao,
        )
        codigo_v1, headers, segunda = self.requisitar(
            "/api/v1/admin/desktop/suplementos/sincronizar",
            metodo="POST",
            corpo=payload,
            token=token,
            operation_id=operacao,
        )
        self.assertEqual(codigo_legado, 200, primeira)
        self.assertEqual(codigo_v1, 200, segunda)
        self.assertEqual(headers.get("X-Nutrilab-Api-Version"), "v1")
        self.assertEqual(primeira, segunda)
        self.assertEqual(primeira["sincronizados"], 2)

        codigo, _, catalogo = self.requisitar(
            "/api/v1/suplementos", token=token
        )
        self.assertEqual(codigo, 200, catalogo)
        itens = catalogo["suplementos"]
        self.assertEqual(
            [item["id_suplemento"] for item in itens],
            [91001, 91002],
        )
        self.assertEqual(itens[0]["nome"], "Suplemento Sintético A")
        self.assertEqual(itens[0]["dose_ref"], 150)
        self.assertEqual(itens[0]["volume_final_ref_ml"], 200)
        self.assertEqual(itens[1]["gramas_por_medida"], 12.5)

    def test_catalogo_invalido_nao_apaga_catalogo_anterior(self):
        with closing(sv.conectar(self.db)) as conexao:
            conexao.execute(
                "INSERT INTO suplementos_catalogo(id_suplemento,nome,ativo) VALUES(92001,?,1)",
                ("Suplemento que deve ser preservado",),
            )
            conexao.commit()
        codigo_login, _, sessao = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_login, 200, sessao)

        codigo, _, erro = self.requisitar(
            "/api/v1/admin/desktop/suplementos/sincronizar",
            metodo="POST",
            corpo={
                "suplementos": [
                    {"id_suplemento": 92002, "nome": "Lote válido"},
                    {"id_suplemento": 92003, "nome": "Lote inválido", "ptn_100": -1},
                ]
            },
            token=sessao["token"],
        )
        self.assertEqual(codigo, 400)
        self.assertIn("limite", erro.get("erro", ""))

        codigo, _, catalogo = self.requisitar(
            "/api/v1/suplementos", token=sessao["token"]
        )
        self.assertEqual(codigo, 200, catalogo)
        self.assertEqual(
            [item["id_suplemento"] for item in catalogo["suplementos"]],
            [92001],
        )

    def test_catalogo_vazio_exige_confirmacao_explicita(self):
        codigo_login, _, sessao = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_login, 200, sessao)
        with closing(sv.conectar(self.db)) as conexao:
            conexao.execute(
                "INSERT INTO suplementos_catalogo(id_suplemento,nome,ativo) VALUES(93001,?,1)",
                ("Suplemento preservado",),
            )
            conexao.commit()

        codigo, _, erro = self.requisitar(
            "/api/v1/admin/desktop/suplementos/sincronizar",
            metodo="POST",
            corpo={"suplementos": []},
            token=sessao["token"],
        )
        self.assertEqual(codigo, 400)
        self.assertIn("confirmar_catalogo_vazio=true", erro.get("erro", ""))

        codigo, _, resposta = self.requisitar(
            "/api/v1/admin/desktop/suplementos/sincronizar",
            metodo="POST",
            corpo={"suplementos": [], "confirmar_catalogo_vazio": True},
            token=sessao["token"],
        )
        self.assertEqual(codigo, 200, resposta)
        self.assertEqual(resposta["sincronizados"], 0)

    def test_sincronizacao_catalogo_suplementos_e_restrita_ao_administrador(self):
        codigo_admin, _, admin = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_admin, 200, admin)
        codigo_setor, _, setor = self.requisitar(
            "/api/v1/admin/setores",
            metodo="POST",
            corpo={"nome": "Setor Copa Catálogo", "prefixo": "SC", "inicio": 1, "fim": 1},
            token=admin["token"],
        )
        self.assertEqual(codigo_setor, 200, setor)
        codigo_usuario, _, usuario = self.requisitar(
            "/api/v1/admin/usuarios",
            metodo="POST",
            corpo={
                "login": "copa_catalogo",
                "nome": "Copa",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha123",
            },
            token=admin["token"],
        )
        self.assertEqual(codigo_usuario, 200, usuario)
        codigo_login, _, copa = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "copa_catalogo", "senha": "senha123"},
        )
        self.assertEqual(codigo_login, 200, copa)

        codigo, _, erro = self.requisitar(
            "/api/v1/admin/desktop/suplementos/sincronizar",
            metodo="POST",
            corpo={"suplementos": [{"id_suplemento": 94001, "nome": "Tentativa"}]},
            token=copa["token"],
        )
        self.assertEqual(codigo, 403)
        self.assertIn("administrador", erro.get("erro", "").casefold())

    def test_aviso_desktop_lista_somente_leitos_realmente_atualizados(self):
        from datetime import timedelta

        codigo_login, _, sessao = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_login, 200, sessao)
        instante = (sv.agora_dt() + timedelta(seconds=30)).isoformat()
        payload_inicial = {
            "setor": "Setor Aviso Parcial",
            "data": sv.hoje(),
            "linhas": [
                {
                    "codigo": "AV01",
                    "id_paciente": 9901,
                    "id_ocupacao": "desktop:9901",
                    "nome": "Paciente Sintético 1",
                    "ocupado": 1,
                    "atualizado_em": instante,
                },
                {
                    "codigo": "AV02",
                    "id_paciente": 9902,
                    "id_ocupacao": "desktop:9902",
                    "nome": "Paciente Sintético 2",
                    "ocupado": 1,
                    "atualizado_em": instante,
                },
            ],
        }
        codigo, _, primeira = self.requisitar(
            "/api/v1/admin/desktop/mapa/sincronizar",
            metodo="POST",
            corpo=payload_inicial,
            token=sessao["token"],
            operation_id="desktop-aviso-parcial-001",
        )
        self.assertEqual(codigo, 200, primeira)
        self.assertEqual(primeira["sincronizacao"]["ok"], 2)

        instante_novo = (sv.agora_dt() + timedelta(seconds=60)).isoformat()
        payload_parcial = {
            **payload_inicial,
            "linhas": [
                {
                    **payload_inicial["linhas"][0],
                    "atualizado_em": instante_novo,
                    "diagnostico": "Atualização sintética",
                },
                payload_inicial["linhas"][1],
            ],
        }
        codigo, _, segunda = self.requisitar(
            "/api/v1/admin/desktop/mapa/sincronizar",
            metodo="POST",
            corpo=payload_parcial,
            token=sessao["token"],
            operation_id="desktop-aviso-parcial-002",
        )
        self.assertEqual(codigo, 200, segunda)
        self.assertEqual(segunda["sincronizacao"]["ok"], 1)
        self.assertTrue(segunda["aviso_criado"])

        with closing(sv.conectar(self.db)) as conexao:
            avisos = conexao.execute(
                "SELECT leitos FROM avisos WHERE id_setor=? AND tipo='mapa' ORDER BY rowid",
                (segunda["setor"],),
            ).fetchall()
        self.assertEqual(len(avisos), 2)
        primeiro = json.loads(avisos[0]["leitos"])
        segundo = json.loads(avisos[1]["leitos"])
        self.assertEqual(
            {item["leito"] for item in primeiro},
            {"AV01", "AV02"},
        )
        self.assertEqual(
            {item["leito"] for item in segundo},
            {"AV01"},
        )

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


    def test_sincronizacao_http_desktop_preserva_aviso_e_idempotencia(self):
        from datetime import timedelta

        codigo_login, _, sessao = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_login, 200, sessao)
        instante = (sv.agora_dt() + timedelta(seconds=20)).isoformat()
        payload = {
            "setor": "Setor HTTP Desktop",
            "data": sv.hoje(),
            "texto": "Atualização enviada pelo desktop",
            "linhas": [
                {
                    "codigo": "D01",
                    "id_paciente": 9101,
                    "id_ocupacao": "desktop:9101",
                    "nome": "Paciente Sintético Desktop",
                    "ocupado": 1,
                    "idade_anos": 39,
                    "atualizado_em": instante,
                },
                {
                    "codigo": "D02",
                    "nome": "",
                    "ocupado": 0,
                    "atualizado_em": instante,
                },
            ],
        }
        operacao = "desktop-map-sync-http-001"
        codigo_legado, _, primeira = self.requisitar(
            "/api/admin/desktop/mapa/sincronizar",
            metodo="POST",
            corpo=payload,
            token=sessao["token"],
            operation_id=operacao,
        )
        codigo_v1, headers, segunda = self.requisitar(
            "/api/v1/admin/desktop/mapa/sincronizar",
            metodo="POST",
            corpo=payload,
            token=sessao["token"],
            operation_id=operacao,
        )

        self.assertEqual(codigo_legado, 200, primeira)
        self.assertEqual(codigo_v1, 200, segunda)
        self.assertEqual(headers.get("X-Nutrilab-Api-Version"), "v1")
        self.assertEqual(primeira, segunda)
        self.assertEqual(primeira["setor_nome"], "Setor HTTP Desktop")
        self.assertEqual(primeira["leitos_recebidos"], 2)
        self.assertEqual(primeira["sincronizacao"]["ok"], 2)
        self.assertTrue(primeira["aviso_criado"])

        with closing(sv.conectar(self.db)) as conexao:
            quantidade = conexao.execute(
                "SELECT COUNT(*) FROM avisos WHERE id_setor=? AND tipo='mapa'",
                (primeira["setor"],),
            ).fetchone()[0]
        self.assertEqual(quantidade, 1)

        codigo_mapa, _, mapa = self.requisitar(
            "/api/v1/mapa?setor=%s&data=%s" % (primeira["setor"], sv.hoje()),
            token=sessao["token"],
        )
        self.assertEqual(codigo_mapa, 200, mapa)
        linha = next(item for item in mapa["linhas"] if item["codigo"] == "D01")
        self.assertEqual(linha["nome"], "Paciente Sintético Desktop")

    def test_sincronizacao_http_desktop_e_restrita_ao_administrador(self):
        codigo_admin, _, admin = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_admin, 200, admin)
        codigo_setor, _, setor = self.requisitar(
            "/api/v1/admin/setores",
            metodo="POST",
            corpo={"nome": "Setor Protegido", "prefixo": "P", "inicio": 1, "fim": 1},
            token=admin["token"],
        )
        self.assertEqual(codigo_setor, 200, setor)
        codigo_usuario, _, usuario = self.requisitar(
            "/api/v1/admin/usuarios",
            metodo="POST",
            corpo={
                "login": "copa_sync",
                "nome": "Copa",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha123",
            },
            token=admin["token"],
        )
        self.assertEqual(codigo_usuario, 200, usuario)
        codigo_login, _, copa = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "copa_sync", "senha": "senha123"},
        )
        self.assertEqual(codigo_login, 200, copa)

        codigo, _, erro = self.requisitar(
            "/api/v1/admin/desktop/mapa/sincronizar",
            metodo="POST",
            corpo={"setor": "Setor Protegido", "data": sv.hoje(), "linhas": []},
            token=copa["token"],
        )
        self.assertEqual(codigo, 403)
        self.assertIn("administrador", erro.get("erro", "").casefold())

    def test_sincronizacao_http_desktop_rejeita_codigo_duplicado_sem_criar_setor(self):
        codigo_login, _, sessao = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_login, 200, sessao)
        codigo, _, erro = self.requisitar(
            "/api/v1/admin/desktop/mapa/sincronizar",
            metodo="POST",
            corpo={
                "setor": "Setor Duplicado",
                "data": sv.hoje(),
                "linhas": [
                    {"codigo": "D01", "nome": "Paciente A", "ocupado": 1},
                    {"codigo": " D01 ", "nome": "Paciente B", "ocupado": 1},
                ],
            },
            token=sessao["token"],
        )
        self.assertEqual(codigo, 400)
        self.assertIn("mais de uma vez", erro.get("erro", ""))
        with closing(sv.conectar(self.db)) as conexao:
            setor = conexao.execute(
                "SELECT 1 FROM setores WHERE nome='Setor Duplicado'"
            ).fetchone()
        self.assertIsNone(setor)

    def test_catalogo_almox_http_expoe_vinculo_e_ultimo_saldo_do_estoque_correto(self):
        codigo_login, _, sessao = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_login, 200, sessao)

        codigo_item, _, item = self.requisitar(
            "/api/v1/admin/itens",
            metodo="POST",
            corpo={
                "nome": "Produto Sintético Almox HTTP",
                "unidade": "kg",
                "preco_unitario": 12.5,
                "embalagem_qtd": 5,
                "embalagem_un": "kg",
                "tbca_id": "1234567",
                "categoria": "Grãos e cereais",
                "validade": "2027-12-31",
                "ativo": True,
            },
            token=sessao["token"],
        )
        self.assertEqual(codigo_item, 200, item)
        id_item = item["id"]

        with closing(sv.conectar(self.db)) as conexao:
            conexao.executemany(
                """INSERT INTO estoque_dia
                   (data,estoque,id_item,qtd,por_usuario,por_perfil,atualizado_em)
                   VALUES(?,?,?,?,?,?,?)""",
                [
                    ("2026-12-14", "almox", id_item, 8, 1, "admin", "2026-12-14T10:00:00"),
                    ("2026-12-16", "almox", id_item, 14, 1, "admin", "2026-12-16T10:00:00"),
                    ("2026-12-16", "copa", id_item, 3, 1, "admin", "2026-12-16T11:00:00"),
                ],
            )
            conexao.commit()

        codigo, headers, resposta = self.requisitar(
            "/api/v1/admin/almox/catalogo", token=sessao["token"]
        )
        self.assertEqual(codigo, 200, resposta)
        self.assertEqual(headers.get("X-Nutrilab-Api-Version"), "v1")
        produto = next(x for x in resposta["itens"] if x["id_item"] == id_item)
        self.assertEqual(produto["nome"], "Produto Sintético Almox HTTP")
        self.assertEqual(produto["unidade"], "kg")
        self.assertEqual(produto["tbca_id"], "1234567")
        self.assertEqual(produto["categoria"], "Grãos e cereais")
        self.assertEqual(produto["validade"], "2027-12-31")
        self.assertEqual(produto["qtd_almox"], 14)
        self.assertEqual(produto["data_almox"], "2026-12-16")
        self.assertEqual(resposta["estoque"], "almox")

    def test_catalogo_almox_http_exige_administrador(self):
        codigo, _, erro = self.requisitar("/api/v1/admin/almox/catalogo")
        self.assertEqual(codigo, 401)
        self.assertTrue(erro.get("erro"))

        codigo_admin, _, admin = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_admin, 200, admin)
        codigo_setor, _, setor = self.requisitar(
            "/api/v1/admin/setores",
            metodo="POST",
            corpo={"nome": "Setor Copa Catálogo HTTP", "prefixo": "CH", "inicio": 1, "fim": 1},
            token=admin["token"],
        )
        self.assertEqual(codigo_setor, 200, setor)
        codigo_usuario, _, usuario = self.requisitar(
            "/api/v1/admin/usuarios",
            metodo="POST",
            corpo={
                "login": "copa_catalogo_http",
                "nome": "Copa",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha123",
            },
            token=admin["token"],
        )
        self.assertEqual(codigo_usuario, 200, usuario)
        codigo_login, _, copa = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "copa_catalogo_http", "senha": "senha123"},
        )
        self.assertEqual(codigo_login, 200, copa)
        codigo, _, erro = self.requisitar(
            "/api/v1/admin/almox/catalogo",
            token=copa["token"],
        )
        self.assertEqual(codigo, 403)
        self.assertIn("administrador", erro.get("erro", "").casefold())

    def test_edicao_http_de_item_preserva_campos_omitidos_e_atualiza_nome_unidade_ativo(self):
        codigo_login, _, sessao = self.requisitar(
            "/api/v1/login",
            metodo="POST",
            corpo={"login": "admin", "senha": sv.SENHA_ADMIN_INICIAL},
        )
        self.assertEqual(codigo_login, 200, sessao)
        codigo_item, _, item = self.requisitar(
            "/api/v1/admin/itens",
            metodo="POST",
            corpo={
                "nome": "Produto Antigo HTTP",
                "unidade": "un",
                "preco_unitario": 18.75,
                "embalagem_qtd": 12,
                "embalagem_un": "un",
                "tbca_id": "7654321",
                "categoria": "Suplementos",
                "validade": "2027-10-31",
                "ativo": True,
            },
            token=sessao["token"],
        )
        self.assertEqual(codigo_item, 200, item)
        id_item = item["id"]
        corpo_atualizacao = {
            "nome": "Produto Renomeado HTTP",
            "unidade": "kg",
            "ativo": False,
        }
        operacao = "almox-item-edit-http-001"
        codigo, _, primeira = self.requisitar(
            "/api/v1/admin/itens/%s" % id_item,
            metodo="POST",
            corpo=corpo_atualizacao,
            token=sessao["token"],
            operation_id=operacao,
        )
        codigo_repetido, _, segunda = self.requisitar(
            "/api/v1/admin/itens/%s" % id_item,
            metodo="POST",
            corpo=corpo_atualizacao,
            token=sessao["token"],
            operation_id=operacao,
        )
        self.assertEqual(codigo, 200, primeira)
        self.assertEqual(codigo_repetido, 200, segunda)
        self.assertEqual(primeira, segunda)

        with closing(sv.conectar(self.db)) as conexao:
            registro = dict(conexao.execute(
                "SELECT * FROM itens WHERE id=?", (id_item,)
            ).fetchone())
        self.assertEqual(registro["nome"], "Produto Renomeado HTTP")
        self.assertEqual(registro["unidade"], "kg")
        self.assertEqual(registro["ativo"], 0)
        self.assertEqual(registro["preco_unitario"], 18.75)
        self.assertEqual(registro["tbca_id"], "7654321")
        self.assertEqual(registro["categoria"], "Suplementos")
        self.assertEqual(registro["validade"], "2027-10-31")

if __name__ == "__main__":
    unittest.main(verbosity=2)
