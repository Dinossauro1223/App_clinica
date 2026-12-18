# -*- coding: utf-8 -*-
"""Integração HTTP do relatório de refeições e autorizações de acompanhantes."""
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import gestao_alimentar_db as ga
import refeicoes_db as rdb
from mobile import servidor as sv
from mobile.api_client import ClienteAPI
from mobile.desktop_http_refeicoes import (
    carregar_relatorio_refeicoes_http,
    alterar_autorizacao_refeicao_http,
    listar_janelas_refeicoes_http,
    salvar_janela_refeicao_http,
    listar_precos_refeicoes_http,
    salvar_preco_refeicao_http,
)


class TestDesktopHttpRefeicoes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-http-refeicoes-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.server_db = str(root / "mobile.db")
        self.desktop_db = str(root / "clinica.db")
        senha = sv.preparar_banco(self.server_db)
        rdb.inicializar(self.server_db)
        ga.inicializar(self.desktop_db)

        self.server = sv.criar_servidor(self.server_db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._parar_servidor)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.api = ClienteAPI(
            self.base, timeout=5, cliente="desktop", versao_cliente="1.0.0"
        )
        self.api.login("admin", senha)
        self.data = sv.hoje()
        self.inicio_vigencia = datetime.now().astimezone().isoformat(timespec="seconds")
        self.auth_ativa = self._criar_autorizacao("patient:fora-setor")
        self.auth_cancelada = self._criar_autorizacao("patient:cancelada")
        rdb.encerrar_autorizacao_acompanhante(
            self.server_db, self.auth_cancelada, "cancelada"
        )
        self._criar_servico()

    def _parar_servidor(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _criar_autorizacao(self, id_paciente):
        return rdb.salvar_autorizacao_acompanhante(
            self.server_db,
            id_paciente=id_paciente,
            nome_paciente="Paciente de teste " + id_paciente,
            leito="T-01",
            quantidade=2,
            refeicoes=["almoco", "jantar"],
            justificativa="Autorização sintética para teste HTTP",
            autorizado_por="Nutrição de teste",
            registrado_por="Administrador",
            inicio_vigencia=self.inicio_vigencia,
            fim_vigencia=(datetime.now().astimezone() + timedelta(days=2)).isoformat(timespec="seconds"),
        )

    def _criar_servico(self):
        conn = sqlite3.connect(self.server_db)
        try:
            conn.execute(
                """INSERT INTO Refeicoes_Servidas(
                   servido_em,data_refeicao,refeicao,publico,destinatario_id,
                   destinatario_nome_snapshot,id_paciente,nome_paciente_snapshot,
                   leito_snapshot,quantidade,unidade,valor_unitario_snapshot,
                   custo_total_snapshot,categoria_custo,id_autorizacao_acompanhante,
                   usuario_registro,observacao,criado_em
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    self.data + "T12:00:00-03:00",
                    self.data,
                    "almoco",
                    "paciente",
                    "patient:fora-setor",
                    "Paciente de teste",
                    "patient:fora-setor",
                    "Paciente de teste",
                    "T-01",
                    2,
                    "porcao",
                    6.25,
                    12.5,
                    "pacientes",
                    None,
                    "Nutrição de teste",
                    "Registro sintético",
                    self.data + "T12:00:00-03:00",
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def test_relatorio_http_retorna_servicos_e_custos_preservados(self):
        resultado = carregar_relatorio_refeicoes_http(
            self.api, self.data, self.data
        )
        self.assertEqual(resultado["inicio"], self.data)
        self.assertEqual(resultado["fim"], self.data)
        self.assertEqual(len(resultado["servicos"]), 1)
        servico = resultado["servicos"][0]
        self.assertEqual(servico["destinatario_nome_snapshot"], "Paciente de teste")
        self.assertEqual(servico["leito_snapshot"], "T-01")
        self.assertEqual(servico["custo_total_snapshot"], 12.5)
        self.assertAlmostEqual(resultado["custos"]["pacientes"]["custo"], 12.5)

    def test_consulta_global_admin_lista_todos_os_setores_apenas_ativas(self):
        resultado = carregar_relatorio_refeicoes_http(
            self.api, self.data, self.data
        )
        self.assertEqual(len(resultado["autorizacoes"]), 1)
        autorizacao = resultado["autorizacoes"][0]
        self.assertEqual(autorizacao["id_autorizacao"], self.auth_ativa)
        self.assertEqual(autorizacao["id_paciente"], "patient:fora-setor")
        self.assertEqual(autorizacao["situacao"], "ativa")
        self.assertEqual(autorizacao["refeicoes"], ["almoco", "jantar"])

    def test_cancelar_ou_encerrar_autorizacao_usa_post_http(self):
        resposta = alterar_autorizacao_refeicao_http(
            self.api, self.auth_ativa, "encerrada"
        )
        self.assertEqual(resposta["situacao"], "encerrada")
        lista = self.api.get(
            "refeicoes/autorizacoes",
            parametros={"todos": "1", "situacao": "ativa"},
        )
        self.assertEqual(lista["autorizacoes"], [])

    def test_consulta_global_nao_e_permitida_para_conta_copa(self):
        setor = self.api.post(
            "admin/setores", {"nome": "Setor teste refeições HTTP", "codigos": ["RF01"]}
        )
        self.api.post(
            "admin/usuarios",
            {
                "login": "copa_refeicoes_http",
                "nome": "Copa refeições HTTP",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha-refeicoes-http",
            },
        )
        copa = ClienteAPI(
            self.base, timeout=5, cliente="desktop", versao_cliente="1.0.0"
        )
        copa.login("copa_refeicoes_http", "senha-refeicoes-http")
        with self.assertRaises(Exception):
            copa.get(
                "refeicoes/autorizacoes",
                parametros={"todos": "1", "situacao": "ativa"},
            )

    def test_janelas_refeicoes_sao_lidas_e_gravadas_por_http(self):
        salvar_janela_refeicao_http(self.api, "paciente", "almoco", "11:00", "13:30")
        janelas = listar_janelas_refeicoes_http(self.api)
        item = next(x for x in janelas if x["publico"] == "paciente" and x["refeicao"] == "almoco")
        self.assertEqual((item["inicio"], item["fim"]), ("11:00", "13:30"))
        salvar_janela_refeicao_http(self.api, "paciente", "almoco")
        janelas = listar_janelas_refeicoes_http(self.api)
        self.assertFalse(any(x["publico"] == "paciente" and x["refeicao"] == "almoco" for x in janelas))

    def test_janelas_refeicoes_validam_horarios_antes_do_post(self):
        for inicio, fim in (("11:00", ""), ("13:30", "11:00"), ("25:00", "26:00")):
            with self.subTest(inicio=inicio, fim=fim):
                with self.assertRaises(ValueError):
                    salvar_janela_refeicao_http(self.api, "paciente", "almoco", inicio, fim)

    def test_precos_refeicoes_sao_lidos_e_gravados_por_http(self):
        salvar_preco_refeicao_http(self.api, "acompanhante", "almoco", "12,75")
        precos = listar_precos_refeicoes_http(self.api)
        item = next(x for x in precos if x["publico"] == "acompanhante" and x["refeicao"] == "almoco")
        self.assertAlmostEqual(float(item["valor_unitario"]), 12.75)
        salvar_preco_refeicao_http(self.api, "acompanhante", "almoco")
        precos = listar_precos_refeicoes_http(self.api)
        self.assertFalse(any(x["publico"] == "acompanhante" and x["refeicao"] == "almoco" for x in precos))

    def test_precos_refeicoes_rejeitam_valores_invalidos(self):
        for valor in ("-1", "NaN", "Infinity", "abc"):
            with self.subTest(valor=valor):
                with self.assertRaises(ValueError):
                    salvar_preco_refeicao_http(self.api, "paciente", "almoco", valor)

    def test_cache_offline_fica_no_banco_do_desktop_e_respeita_periodo(self):
        dados = {
            "inicio": self.data,
            "fim": self.data,
            "servicos": [{"id_servico": 1, "custo_total_snapshot": 12.5}],
            "custos": {"pacientes": {"custo": 12.5, "servicos": 1}},
            "autorizacoes": [],
        }
        ga.salvar_cache_relatorio_refeicoes(
            self.desktop_db, self.data, self.data, dados
        )
        cache = ga.obter_cache_relatorio_refeicoes(
            self.desktop_db, self.data, self.data
        )
        self.assertEqual(cache["servicos"], dados["servicos"])
        self.assertEqual(cache["custos"], dados["custos"])
        self.assertTrue(cache["cache_atualizado_em"])
        self.assertIsNone(
            ga.obter_cache_relatorio_refeicoes(
                self.desktop_db, "2000-01-01", "2000-01-02"
            )
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
