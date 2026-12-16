# -*- coding: utf-8 -*-
"""Testes HTTP de recebimento, revisão e retomada de decisões desktop."""
import json
import tempfile
import threading
import unittest
from unittest import mock
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from mobile import servidor as sv
from mobile.api_client import ClienteAPI, ErroTransporte
from mobile import desktop_http_outbox as outbox
from mobile import desktop_http_receive as receive
import mapa_db as mdb


class ClientePerdeRespostaDecisao:
    def __init__(self, cliente):
        self.cliente = cliente
        self.operation_id_perdido = None

    def __getattr__(self, nome):
        return getattr(self.cliente, nome)

    def post(self, rota, dados=None, operation_id=None):
        resposta = self.cliente.post(
            rota, dados, operation_id=operation_id
        )
        if rota.startswith("nutri/correcoes/") and self.operation_id_perdido is None:
            self.operation_id_perdido = operation_id
            raise ErroTransporte("resposta da decisão perdida após commit")
        return resposta


class TestDesktopHttpReceiveReview(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-desktop-http-receive-")
        self.addCleanup(self.tmp.cleanup)
        raiz = Path(self.tmp.name)
        self.server_db = str(raiz / "mobile.db")
        self.desktop_db = str(raiz / "clinica.db")

        self.senha_admin = sv.preparar_banco(self.server_db)
        self.server = sv.criar_servidor(self.server_db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._parar_servidor)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

        mdb.inicializar(self.desktop_db)
        self.id_setor_local = mdb.criar_setor(
            self.desktop_db, "Setor HTTP Recebimento"
        )
        mdb.criar_leitos_sequencia(
            self.desktop_db, self.id_setor_local, "RX", 1, 1
        )
        self.leito_local = mdb.listar_leitos(
            self.desktop_db, self.id_setor_local
        )[0]

        self.api = ClienteAPI(self.base, timeout=5, cliente="desktop", versao_cliente="1.0.0")
        self.api.login("admin", self.senha_admin)
        setor = self.api.post(
            "admin/setores",
            {"nome": "Setor HTTP Recebimento", "codigos": ["RX01"]},
        )
        self.id_setor_server = setor["id"]
        usuarios = self.api.get("admin/usuarios")["usuarios"]
        self.id_admin = next(x["id"] for x in usuarios if x["login"] == "admin")

        self.copa_login = "copa_receive"
        self.api.post(
            "admin/usuarios",
            {
                "login": self.copa_login,
                "nome": "Copa recebimento sintético",
                "perfil": "copa",
                "id_setor": self.id_setor_server,
                "senha": "senha-copa-sintetica",
            },
        )
        usuarios = self.api.get("admin/usuarios")["usuarios"]
        self.id_copa = next(x["id"] for x in usuarios if x["login"] == self.copa_login)

        self.data = sv.hoje()
        self.timestamp = (sv.agora_dt() + timedelta(seconds=30)).isoformat()
        self.api.post(
            "admin/desktop/mapa/sincronizar",
            {
                "setor": "Setor HTTP Recebimento",
                "data": self.data,
                "linhas": [{
                    "codigo": "RX01",
                    "id_paciente": 81001,
                    "id_ocupacao": "desktop:81001",
                    "nome": "Paciente Inicial",
                    "ocupado": 1,
                    "idade_anos": 40,
                    "idade_meses": 0,
                    "sexo": "H",
                    "atualizado_em": self.timestamp,
                }],
            },
            operation_id="seed-receive-map-001",
        )
        remoto = self.api.get(
            "mapa",
            parametros={"setor": self.id_setor_server, "data": self.data},
        )["linhas"]
        self.linha_atual = next(x for x in remoto if x["codigo"] == "RX01")

    def _parar_servidor(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _criar_correcao(self):
        proposta = dict(self.linha_atual)
        proposta["nome"] = "Paciente Corrigido"
        proposta["diagnostico"] = "Diagnóstico sintético"
        proposta["atualizado_em"] = (
            sv.agora_dt() + timedelta(seconds=60)
        ).isoformat()
        with sv.LOCK:
            conexao = sv.conectar(self.server_db)
            try:
                cursor = conexao.execute(
                    """INSERT INTO correcoes
                       (tipo,data,chave,rotulo,id_setor,valor_atual,valor_proposto,
                        por_usuario,criado_em,status)
                       VALUES(?,?,?,?,?,?,?,?,?,'pendente')""",
                    (
                        "mapa",
                        self.data,
                        str(self.linha_atual["id_leito"]),
                        "RX01",
                        self.id_setor_server,
                        json.dumps(self.linha_atual, ensure_ascii=False),
                        json.dumps(proposta, ensure_ascii=False),
                        self.id_copa,
                        sv.agora(),
                    ),
                )
                id_correcao = int(cursor.lastrowid)
                conexao.commit()
            finally:
                conexao.close()
        return id_correcao

    def _proposta(self, id_correcao=None):
        recebido = receive.receber_snapshot_http(
            self.desktop_db, self.api, self.data
        )
        propostas = recebido["propostas"]
        if id_correcao is not None:
            propostas = [p for p in propostas if p.get("id_correcao") == id_correcao]
        self.assertTrue(propostas, "O snapshot deveria produzir uma proposta de revisão.")
        return recebido, propostas[0]

    def _status_correcao(self, id_correcao):
        with sv.LOCK:
            conexao = sv.conectar(self.server_db)
            try:
                row = conexao.execute(
                    "SELECT status FROM correcoes WHERE id=?", (id_correcao,)
                ).fetchone()
                return row["status"] if row else None
            finally:
                conexao.close()

    def test_recebe_snapshot_sem_aplicar_proposta_automaticamente(self):
        id_correcao = self._criar_correcao()
        with mock.patch(
            "integracao_mobile._abrir_mobile",
            side_effect=AssertionError("o desktop tentou abrir diretamente o mobile.db"),
        ):
            recebido, proposta = self._proposta(id_correcao)

        self.assertEqual(proposta["id_correcao"], id_correcao)
        self.assertEqual(proposta["mobile"]["nome_paciente"], "Paciente Corrigido")
        self.assertEqual(recebido["data"], self.data)
        self.assertIn("refeicoes_importadas", recebido)
        self.assertIn("estoque_importado", recebido)
        self.assertIsNone(
            mdb.obter_registro(
                self.desktop_db, self.data, self.leito_local["id_leito"]
            )
        )
        self.assertEqual(self._status_correcao(id_correcao), "pendente")

    def test_aprovar_correcao_envia_decisao_e_aplica_no_mapa_local(self):
        id_correcao = self._criar_correcao()
        _, proposta = self._proposta(id_correcao)

        resultado = receive.decidir_propostas_http(
            self.desktop_db, self.api, [proposta], "aprovar"
        )

        self.assertEqual(resultado["aplicados"], 1)
        self.assertEqual(resultado["pendentes"], 0)
        self.assertEqual(self._status_correcao(id_correcao), "aprovada")
        registro = mdb.obter_registro(
            self.desktop_db, self.data, self.leito_local["id_leito"]
        )
        self.assertEqual(registro["nome_paciente"], "Paciente Corrigido")
        operacoes = [
            x for x in outbox.listar_pendentes(
                self.desktop_db, "desktop_decisao_correcao", limite=100
            )
        ]
        self.assertEqual(operacoes, [])
        self.assertEqual(outbox.resumo(self.desktop_db)["confirmada"], 1)

    def test_aprovar_depois_de_ignorar_localmente_ainda_aplica_proposta(self):
        id_correcao = self._criar_correcao()
        _, proposta = self._proposta(id_correcao)

        # Simula uma versão anterior do fluxo que marcou a proposta como vista,
        # mas não conseguiu registrar a decisão no servidor.
        import integracao_mobile as im
        im.ignorar_mapa(self.desktop_db, [proposta], mobile_db=None)
        self.assertTrue(receive._ja_marcada_localmente(self.desktop_db, proposta))

        resultado = receive.decidir_propostas_http(
            self.desktop_db, self.api, [proposta], "aprovar"
        )

        self.assertEqual(resultado["aplicados"], 1)
        registro = mdb.obter_registro(
            self.desktop_db, self.data, self.leito_local["id_leito"]
        )
        self.assertEqual(registro["nome_paciente"], "Paciente Corrigido")
        self.assertEqual(self._status_correcao(id_correcao), "aprovada")

    def test_recusar_correcao_nao_altera_mapa_local(self):
        id_correcao = self._criar_correcao()
        _, proposta = self._proposta(id_correcao)

        resultado = receive.decidir_propostas_http(
            self.desktop_db, self.api, [proposta], "recusar"
        )

        self.assertEqual(resultado["ignorados"], 1)
        self.assertEqual(self._status_correcao(id_correcao), "recusada")
        self.assertIsNone(
            mdb.obter_registro(
                self.desktop_db, self.data, self.leito_local["id_leito"]
            )
        )
        with closing(mdb.conectar(self.desktop_db)) as conexao:
            visto = conexao.execute(
                """SELECT 1 FROM Mobile_Visto
                   WHERE data=? AND setor=? AND leito=?""",
                (self.data, "Setor HTTP Recebimento", "RX01"),
            ).fetchone()
        self.assertIsNotNone(visto)

    def test_reenvio_apos_resposta_perdida_reusa_operation_id_e_finaliza_local(self):
        id_correcao = self._criar_correcao()
        _, proposta = self._proposta(id_correcao)
        cliente_instavel = ClientePerdeRespostaDecisao(self.api)

        resultado = receive.decidir_propostas_http(
            self.desktop_db, cliente_instavel, [proposta], "aprovar"
        )
        self.assertEqual(resultado["aplicados"], 0)
        self.assertEqual(resultado["pendentes"], 1)
        self.assertEqual(self._status_correcao(id_correcao), "aprovada")
        self.assertTrue(cliente_instavel.operation_id_perdido)
        self.assertIsNone(
            mdb.obter_registro(
                self.desktop_db, self.data, self.leito_local["id_leito"]
            )
        )

        operacao = outbox.listar_pendentes(
            self.desktop_db, "desktop_decisao_correcao",
            "correcao:%d" % id_correcao,
        )[0]
        self.assertEqual(
            operacao["operation_id"], cliente_instavel.operation_id_perdido
        )
        retomada = receive.processar_decisoes_pendentes_http(
            self.desktop_db, self.api
        )
        self.assertEqual(retomada["confirmadas"][0]["id_correcao"], id_correcao)
        self.assertEqual(retomada["pendentes"], 0)
        registro = mdb.obter_registro(
            self.desktop_db, self.data, self.leito_local["id_leito"]
        )
        self.assertEqual(registro["nome_paciente"], "Paciente Corrigido")
        self.assertEqual(outbox.resumo(self.desktop_db)["confirmada"], 1)

    def test_decisao_oposta_feita_no_painel_web_nao_aplica_mapa_local(self):
        id_correcao = self._criar_correcao()
        _, proposta = self._proposta(id_correcao)
        self.api.post(
            "nutri/correcoes/%d" % id_correcao,
            {"acao": "recusar"},
            operation_id="decisao-web-sintetica-001",
        )

        resultado = receive.decidir_propostas_http(
            self.desktop_db, self.api, [proposta], "aprovar"
        )

        self.assertEqual(resultado["aplicados"], 0)
        self.assertTrue(resultado["erros"])
        self.assertIn("ação oposta", resultado["erros"][0]["erro"])
        self.assertEqual(self._status_correcao(id_correcao), "recusada")
        self.assertIsNone(
            mdb.obter_registro(
                self.desktop_db, self.data, self.leito_local["id_leito"]
            )
        )
        self.assertEqual(outbox.resumo(self.desktop_db)["rejeitada"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
