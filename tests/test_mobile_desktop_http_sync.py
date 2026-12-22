# -*- coding: utf-8 -*-
"""Ponta a ponta da integração HTTP do desktop com servidor e banco sintéticos."""
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from mobile import servidor as sv
from mobile.api_client import ClienteAPI, ErroTransporte
from mobile import desktop_http_outbox as outbox
from mobile import desktop_http_sync as http_sync
from mobile import desktop_http_auto_sync as http_auto_sync
import integracao_mobile as im
import mapa_db as mdb


class ClienteComRespostaPerdida:
    """Deixa a operação chegar ao servidor e simula a perda da primeira resposta."""

    def __init__(self, cliente):
        self.cliente = cliente
        self.perdeu_resposta = False
        self.operation_id_perdido = None

    def __getattr__(self, nome):
        return getattr(self.cliente, nome)

    def post(self, rota, dados=None, operation_id=None):
        resposta = self.cliente.post(rota, dados, operation_id=operation_id)
        if rota == "admin/desktop/mapa/sincronizar" and not self.perdeu_resposta:
            self.perdeu_resposta = True
            self.operation_id_perdido = operation_id
            raise ErroTransporte("resposta perdida após processamento no servidor")
        return resposta


class TestDesktopMapHttpSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-desktop-http-sync-")
        self.addCleanup(self.tmp.cleanup)
        raiz = Path(self.tmp.name)
        self.mobile_db = str(raiz / "mobile.db")
        self.desktop_db = str(raiz / "clinica.db")

        self.senha_admin = sv.preparar_banco(self.mobile_db)
        self.server = sv.criar_servidor(self.mobile_db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._parar_servidor)
        self.base = "http://127.0.0.1:%d" % self.server.server_address[1]

        mdb.inicializar(self.desktop_db)
        self.id_setor_local = mdb.criar_setor(
            self.desktop_db, "Clínica HTTP Sintética"
        )
        mdb.criar_leitos_sequencia(
            self.desktop_db, self.id_setor_local, "HX", 1, 2
        )
        leitos = mdb.listar_leitos(self.desktop_db, self.id_setor_local)
        self.leito_ocupado = next(x for x in leitos if x["codigo"] == "HX01")
        self.leito_vazio = next(x for x in leitos if x["codigo"] == "HX02")

        # Produto sintético comprova também a sincronização de catálogo.
        self.id_suplemento = mdb.salvar_suplemento(
            self.desktop_db,
            {
                "nome": "Suplemento HTTP Sintético",
                "modulo": "Fórmula completa",
                "emb_qtd": 200,
                "emb_un": "ml",
                "kcal_100": 1.5,
                "ptn_100": 0.06,
            },
        )

        self.data = sv.hoje()
        mdb.salvar_registro(
            self.desktop_db,
            {
                "data": self.data,
                "id_leito": self.leito_ocupado["id_leito"],
                "nome_paciente": "Paciente Sintético HTTP",
                "idade_anos": 39,
                "idade_meses": 0,
                "sexo": "H",
                "cor": "B",
                "acompanhante": 0,
                "aj_cm": 50.0,
                "pp_cm": 32.0,
                "pb_cm": 28.0,
                "altura_cm": 170.0,
                "altura_origem": "E",
                "altura_metodo": "Chumlea 1985",
                "peso_kg": 70.0,
                "peso_origem": "R",
                "via": "Oral",
                "consistencia": "Pastosa",
                "dm": 0,
                "has": 0,
                "laxativa": 0,
                "constipante": 0,
                "drc": 0,
                "obs_sim": "mamão",
                "obs_nao": "leite",
                "suplementos": [],
            },
        )

        self.api = ClienteAPI(self.base, timeout=5, cliente="desktop", versao_cliente="1.0.0")
        self.api.login("admin", self.senha_admin)

    def _parar_servidor(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def test_limite_http_usa_mesma_serializacao_do_cliente_api(self):
        payload = {"texto": "x" * 900_000}
        with self.assertRaises(im.ErroMobile):
            http_sync._validar_payload_http(payload)

    def test_reenvio_apos_perda_de_resposta_reusa_id_e_nao_duplica_aviso(self):
        cliente_instavel = ClienteComRespostaPerdida(self.api)

        # A rota HTTP faz tudo pelo cliente autenticado; o caminho local antigo
        # de abertura do banco operacional não deve ser chamado.
        with mock.patch.object(
            im, "_abrir_mobile",
            side_effect=AssertionError("o desktop tentou abrir diretamente mobile.db"),
        ):
            with self.assertRaises(im.ErroMobile):
                http_sync.enviar_mapa_http(
                    self.desktop_db,
                    cliente_instavel,
                    self.data,
                    self.id_setor_local,
                    texto="Snapshot sintético",
                )

            operation_id = cliente_instavel.operation_id_perdido
            self.assertTrue(operation_id)
            pendentes = outbox.listar_pendentes(
                self.desktop_db,
                "desktop_mapa",
                "Clínica HTTP Sintética|%s|usuario:1" % self.data,
            )
            self.assertTrue(any(x["operation_id"] == operation_id for x in pendentes))
            operacao_incerta = outbox.obter(self.desktop_db, operation_id)
            self.assertEqual(operacao_incerta["status"], "pendente")
            self.assertEqual(operacao_incerta["tentativas"], 1)
            self.assertEqual(operacao_incerta["ultimo_erro"], "falha_transporte")

            resultado = http_sync.enviar_mapa_http(
                self.desktop_db,
                self.api,
                self.data,
                self.id_setor_local,
                texto="Snapshot sintético",
            )

        self.assertTrue(resultado["setores"])
        self.assertTrue(
            any(
                item["operation_id"] == operation_id
                for item in resultado["setores"]
            )
        )
        confirmada = outbox.obter(self.desktop_db, operation_id)
        self.assertEqual(confirmada["status"], "confirmada")
        self.assertIsNone(confirmada["payload"])
        self.assertGreaterEqual(confirmada["resposta"]["leitos_confirmados"], 1)
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 0)

        # Uma operação com resposta perdida não pode criar dois avisos ou
        # duplicar o registro de origem no histórico do servidor.
        with closing(sv.conectar(self.mobile_db)) as conexao:
            setor = conexao.execute(
                "SELECT id FROM setores WHERE nome=?",
                ("Clínica HTTP Sintética",),
            ).fetchone()
            self.assertIsNotNone(setor)
            avisos = conexao.execute(
                "SELECT COUNT(*) FROM avisos WHERE id_setor=? AND tipo='mapa'",
                (setor["id"],),
            ).fetchone()[0]
            origens = conexao.execute(
                "SELECT COUNT(*) FROM mapa_historico WHERE id_setor=? AND origem='desktop'",
                (setor["id"],),
            ).fetchone()[0]
        self.assertEqual(avisos, 1)
        self.assertGreaterEqual(origens, 1)

        # A confirmação do envio só aparece no banco clínico local depois do
        # GET de conferência e da comparação da assinatura por leito.
        with closing(mdb.conectar(self.desktop_db)) as conexao:
            enviado = conexao.execute(
                "SELECT com_paciente FROM Mobile_Enviado WHERE setor=? AND leito=? AND data=?",
                ("Clínica HTTP Sintética", "HX01", self.data),
            ).fetchone()
            visto = conexao.execute(
                "SELECT assinatura FROM Mobile_Visto WHERE data=? AND setor=? AND leito=?",
                (self.data, "Clínica HTTP Sintética", "HX01"),
            ).fetchone()
        self.assertIsNotNone(enviado)
        self.assertEqual(enviado["com_paciente"], 1)
        self.assertIsNotNone(visto)
        self.assertTrue(visto["assinatura"])

        # O catálogo local foi sincronizado e conferido pela API, sem leitura do
        # banco mobile no desktop.
        catalogo = self.api.get("suplementos")["suplementos"]
        item = next(
            x for x in catalogo if x["id_suplemento"] == self.id_suplemento
        )
        self.assertEqual(item["nome"], "Suplemento HTTP Sintético")

    def test_copa_preenche_leito_vazio_e_admin_recebe_proposta_para_visita(self):
        # Primeiro publica o mapa do desktop para que o leito vazio tenha a
        # referência e a assinatura esperadas pelo fluxo de conferência.
        enviado = http_sync.enviar_mapa_http(
            self.desktop_db, self.api, self.data, self.id_setor_local
        )
        self.assertTrue(enviado["setores"])

        with closing(sv.conectar(self.mobile_db)) as conexao:
            setor_remoto = conexao.execute(
                "SELECT id FROM setores WHERE nome=?",
                ("Clínica HTTP Sintética",),
            ).fetchone()
            self.assertIsNotNone(setor_remoto)
            leito_remoto = conexao.execute(
                "SELECT id FROM leitos WHERE id_setor=? AND codigo='HX02'",
                (setor_remoto["id"],),
            ).fetchone()
            self.assertIsNotNone(leito_remoto)

        self.api.post(
            "admin/usuarios",
            {
                "login": "copa_leito_novo_http",
                "nome": "Copa teste leito novo",
                "perfil": "copa",
                "id_setor": setor_remoto["id"],
                "senha": "senha123",
            },
        )
        copa = ClienteAPI(
            self.base, timeout=5, cliente="mobile", versao_cliente="1.0.0"
        )
        copa.login("copa_leito_novo_http", "senha123")
        copa.post(
            "mapa",
            {
                "setor": setor_remoto["id"],
                "data": self.data,
                "linhas": [{
                    "id_leito": leito_remoto["id"],
                    "nome": "Paciente novo da Copa",
                    "idade_anos": 52,
                    "idade_meses": 1,
                    "acompanhante": True,
                    "via": "Oral",
                    "consistencia": "Pastosa",
                    "pref_sim": "Aceita frutas",
                    "pref_nao": "Evitar leite",
                    "visita": {
                        "alergias_intolerancias": "Alergia relatada a leite",
                        "itu": True,
                    },
                }],
            },
        )

        exportacao = self.api.get(
            "admin/exportar", parametros={"data": self.data}
        )
        propostas = im.propostas_mapa(self.desktop_db, exportacao)
        proposta = next(
            (
                item for item in propostas
                if item["setor"] == "Clínica HTTP Sintética"
                and item["leito"] == "HX02"
            ),
            None,
        )
        self.assertIsNotNone(
            proposta,
            "O registro feito pela Copa deve aparecer para conferência no desktop.",
        )
        self.assertEqual(proposta["tipo"], "novo")
        self.assertTrue(proposta["padrao"])
        self.assertEqual(proposta["mobile"]["nome_paciente"], "Paciente novo da Copa")
        self.assertEqual(proposta["mobile"]["idade_anos"], 52)
        self.assertEqual(proposta["mobile"]["idade_meses"], 1)
        self.assertEqual(proposta["mobile"]["via"], "Oral")
        self.assertEqual(proposta["mobile"]["consistencia"], "Pastosa")
        self.assertEqual(proposta["mobile"]["obs_sim"], "Aceita frutas")
        self.assertEqual(proposta["mobile"]["obs_nao"], "Evitar leite")

    def test_snapshot_identico_nao_repete_post_nem_cria_nova_operacao(self):
        primeira = http_sync.enviar_mapa_http(
            self.desktop_db, self.api, self.data, self.id_setor_local
        )
        self.assertTrue(primeira["setores"])
        with closing(mdb.conectar(self.desktop_db)) as conexao:
            quantidade_antes = conexao.execute(
                "SELECT COUNT(*) FROM Mobile_HTTP_Operacoes WHERE tipo='desktop_mapa'"
            ).fetchone()[0]

        class ClienteContador:
            def __init__(self, cliente):
                self.cliente = cliente
                self.posts_mapa = 0

            def __getattr__(self, nome):
                return getattr(self.cliente, nome)

            def post(self, rota, dados=None, operation_id=None):
                if rota == "admin/desktop/mapa/sincronizar":
                    self.posts_mapa += 1
                return self.cliente.post(
                    rota, dados, operation_id=operation_id
                )

        contador = ClienteContador(self.api)
        segunda = http_sync.enviar_mapa_http(
            self.desktop_db, contador, self.data, self.id_setor_local
        )

        self.assertEqual(contador.posts_mapa, 0)
        self.assertTrue(segunda["setores"][0]["sem_mudancas"])
        self.assertEqual(segunda["setores"][0]["confirmados"], 2)
        with closing(mdb.conectar(self.desktop_db)) as conexao:
            quantidade_depois = conexao.execute(
                "SELECT COUNT(*) FROM Mobile_HTTP_Operacoes WHERE tipo='desktop_mapa'"
            ).fetchone()[0]
        self.assertEqual(quantidade_depois, quantidade_antes)

    def test_sincronizacao_automatica_http_envia_e_recebe_sem_abrir_mobile_db(self):
        with mock.patch.object(
            im, "_abrir_mobile",
            side_effect=AssertionError("o desktop tentou abrir diretamente mobile.db"),
        ):
            resultado = http_auto_sync.sincronizar_automaticamente_http(
                self.desktop_db, self.api, self.data
            )

        self.assertTrue(resultado["via_http"])
        self.assertEqual(resultado["data"], self.data)
        self.assertGreaterEqual(resultado["leitos_confirmados"], 1)
        self.assertEqual(resultado["revisoes_pendentes"], 0)
        self.assertIn("refeicoes_importadas", resultado)
        self.assertIn("itens_estoque_importados", resultado)

        # O ciclo seguinte não deve repetir POST se nada mudou no snapshot.
        segunda = http_auto_sync.sincronizar_automaticamente_http(
            self.desktop_db, self.api, self.data
        )
        self.assertGreaterEqual(segunda["setores_sem_mudancas"], 1)
        self.assertEqual(segunda["leitos_enviados"], 0)

    def test_perfil_nao_administrador_nao_enfileira_nem_envia_mapa(self):
        with closing(sv.conectar(self.mobile_db)) as conexao:
            setor = sv.criar_setor(
                conexao,
                {"nome": "Setor Copa HTTP", "prefixo": "C", "inicio": 1, "fim": 1},
            )
            conexao.commit()

        copa = ClienteAPI(self.base, timeout=5, cliente="desktop", versao_cliente="1.0.0")
        copa.login("admin", self.senha_admin)
        # Cria a conta de teste por HTTP e substitui o objeto pelo token Copa.
        copa.post(
            "admin/usuarios",
            {
                "login": "copa_http_sync",
                "nome": "Copa HTTP",
                "perfil": "copa",
                "id_setor": setor["id"],
                "senha": "senha123",
            },
        )
        copa.encerrar_sessao()
        copa.login("copa_http_sync", "senha123")

        with self.assertRaises(im.ErroMobile):
            http_sync.enviar_mapa_http(
                self.desktop_db, copa, self.data, self.id_setor_local
            )

        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
