# -*- coding: utf-8 -*-
"""Testes HTTP do catálogo do Almoxarifado com dados sintéticos."""
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path

import almox_db as adb
from mobile import servidor as sv
from mobile import desktop_http_outbox as outbox
from mobile.api_client import ClienteAPI, ErroTransporte
from mobile.desktop_http_almox import (
    importar_classificacao_almox_http,
    sincronizar_catalogo_almox_http,
)


class ClienteComRespostaCriacaoPerdida:
    """Executa o primeiro POST no servidor, mas simula a perda da resposta."""

    def __init__(self, cliente):
        self.cliente = cliente
        self.perdeu = False
        self.operation_id = None

    def __getattr__(self, nome):
        return getattr(self.cliente, nome)

    def post(self, rota, dados=None, operation_id=None):
        resposta = self.cliente.post(
            rota, dados, operation_id=operation_id
        )
        if rota == "admin/itens" and not self.perdeu:
            self.perdeu = True
            self.operation_id = operation_id
            raise ErroTransporte("resposta perdida após gravar o item")
        return resposta


class TestDesktopHttpAlmox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-http-almox-")
        self.addCleanup(self.tmp.cleanup)
        raiz = Path(self.tmp.name)
        self.desktop_db = str(raiz / "clinica.db")
        self.mobile_db = str(raiz / "mobile.db")

        adb.inicializar(self.desktop_db)
        self.senha_admin = sv.preparar_banco(self.mobile_db)
        self.server = sv.criar_servidor(self.mobile_db, 0, "127.0.0.1")
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        self.addCleanup(self._parar_servidor)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

        self.api = ClienteAPI(
            self.url, timeout=5, cliente="desktop", versao_cliente="1.0.0"
        )
        self.api.login("admin", self.senha_admin)

    def _parar_servidor(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def _criar_item_local(self, nome="Arroz integral", tbca_id="1234567"):
        return adb.salvar_item(
            self.desktop_db,
            {
                "nome": nome,
                "unidade": "un",
                "categoria": "Grãos e cereais",
                "valor_unitario": 8.5,
                "estoque_minimo": 2,
                "embalagem_qtd": 5,
                "embalagem_un": "kg",
                "tbca_id": tbca_id,
                "tbca_vinculo_definido": True,
                "tipo_item": "insumo",
            },
        )

    def _remoto(self):
        return self.api.get("admin/almox/catalogo")["itens"]

    def test_payload_canonicaliza_unidades_de_embalagem_como_o_servidor(self):
        from mobile.desktop_http_almox import _item_local_para_api

        def converter(qtd, unidade):
            return _item_local_para_api({
                "nome": "Produto sintético",
                "unidade": "un",
                "categoria": "Grãos e cereais",
                "embalagem_qtd": qtd,
                "embalagem_un": unidade,
            })

        kg = converter(5, "kg")
        mg = converter(350, "mg")
        litros = converter(1.5, "l")
        gramas = converter(250, "g")
        unidades = converter(4, "un")
        sem_embalagem = converter(None, "kg")

        self.assertEqual((kg["embalagem_qtd"], kg["embalagem_un"]), (5000.0, "g"))
        self.assertEqual((mg["embalagem_qtd"], mg["embalagem_un"]), (0.35, "g"))
        self.assertEqual((litros["embalagem_qtd"], litros["embalagem_un"]), (1500.0, "ml"))
        self.assertEqual((gramas["embalagem_qtd"], gramas["embalagem_un"]), (250.0, "g"))
        self.assertEqual((unidades["embalagem_qtd"], unidades["embalagem_un"]), (4.0, "un"))
        self.assertIsNone(sem_embalagem["embalagem_qtd"])
        self.assertIsNone(sem_embalagem["embalagem_un"])

        with self.assertRaises(ValueError):
            converter(2, "caixa")

    def test_catalogo_local_cria_vinculo_e_espelha_produto_nutricional(self):
        id_local = self._criar_item_local()

        resultado = sincronizar_catalogo_almox_http(
            self.desktop_db, self.api
        )

        self.assertEqual(resultado["erros"], [])
        self.assertEqual(resultado["criados"], 1)
        self.assertEqual(resultado["atualizados"], 0)
        self.assertEqual(resultado["sincronizados"], 1)
        self.assertEqual(resultado["produtos_espelhados"], 1)

        remotos = self._remoto()
        self.assertEqual(len(remotos), 1)
        remoto = remotos[0]
        self.assertEqual(remoto["nome"], "Arroz integral")
        self.assertEqual(remoto["tbca_id"], "1234567")
        self.assertEqual(remoto["categoria"], "Grãos e cereais")

        with closing(adb.conectar(self.desktop_db)) as conexao:
            vinculo = conexao.execute(
                """SELECT id_item_desktop,id_item_mobile
                   FROM Almox_Mobile_Vinculos WHERE id_item_desktop=?""",
                (id_local,),
            ).fetchone()
        self.assertIsNotNone(vinculo)
        self.assertEqual(vinculo["id_item_mobile"], remoto["id_item"])

    def test_catalogo_nao_repete_post_quando_igual_e_atualiza_campos_locais(self):
        id_local = self._criar_item_local()
        primeira = sincronizar_catalogo_almox_http(
            self.desktop_db, self.api
        )
        self.assertEqual(primeira["criados"], 1)
        from mobile import desktop_http_almox as servico
        remoto_inicial = self._remoto()[0]
        local_inicial = servico._itens_locais(self.desktop_db)[0]
        payload_inicial = servico._item_local_para_api(local_inicial, remoto_inicial)
        self.assertTrue(
            servico._equivalente(payload_inicial, remoto_inicial),
            "Divergência após primeira sincronização: payload=%r remoto=%r"
            % (payload_inicial, {
                chave: remoto_inicial.get(chave)
                for chave in payload_inicial
            }),
        )
        resultado_igual = sincronizar_catalogo_almox_http(
            self.desktop_db, self.api
        )
        self.assertEqual(resultado_igual["criados"], 0)
        self.assertEqual(resultado_igual["atualizados"], 0)

        adb.salvar_item(
            self.desktop_db,
            {
                "id_item": id_local,
                "nome": "Arroz integral especial",
                "unidade": "un",
                "categoria": "Grãos e cereais",
                "valor_unitario": 9.25,
                "estoque_minimo": 3,
                "embalagem_qtd": 5,
                "embalagem_un": "kg",
                "tbca_id": "1234567",
                "tbca_vinculo_definido": True,
                "tipo_item": "insumo",
            },
        )
        atualizado = sincronizar_catalogo_almox_http(
            self.desktop_db, self.api
        )
        self.assertEqual(atualizado["atualizados"], 1)
        remoto = self._remoto()[0]
        self.assertEqual(remoto["nome"], "Arroz integral especial")
        self.assertEqual(remoto["preco_unitario"], 9.25)
        self.assertEqual(remoto["tbca_id"], "1234567")

    def test_resposta_perdida_reutiliza_operation_id_sem_duplicar_produto(self):
        self._criar_item_local("Feijão sintético")
        cliente_instavel = ClienteComRespostaCriacaoPerdida(self.api)

        primeira = sincronizar_catalogo_almox_http(
            self.desktop_db, cliente_instavel
        )
        self.assertEqual(len(primeira["erros"]), 1)
        self.assertTrue(cliente_instavel.perdeu)
        self.assertTrue(cliente_instavel.operation_id)
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 1)

        segunda = sincronizar_catalogo_almox_http(
            self.desktop_db, self.api
        )
        self.assertEqual(segunda["erros"], [])
        self.assertEqual(segunda["sincronizados"], 1)
        self.assertEqual(outbox.resumo(self.desktop_db)["pendente"], 0)
        remotos = [
            item for item in self._remoto()
            if item["nome"] == "Feijão sintético"
        ]
        self.assertEqual(len(remotos), 1)

        with closing(adb.conectar(self.desktop_db)) as conexao:
            operacoes = conexao.execute(
                """SELECT operation_id,status FROM Mobile_HTTP_Operacoes
                   WHERE tipo='desktop_almox_item'"""
            ).fetchall()
        self.assertEqual(len(operacoes), 1)
        self.assertEqual(operacoes[0]["operation_id"], cliente_instavel.operation_id)
        self.assertEqual(operacoes[0]["status"], "confirmada")

    def test_classificacao_e_validade_voltam_por_http_sem_apagar_campos_vazios(self):
        id_local = self._criar_item_local("Farinha sintética", tbca_id=None)
        sincronizar_catalogo_almox_http(self.desktop_db, self.api)
        remoto = next(
            x for x in self._remoto() if x["nome"] == "Farinha sintética"
        )
        self.api.post(
            "almox/itens/%d" % remoto["id_item"],
            {
                "categoria": "Grãos e cereais",
                "validade": "2027-09-30",
            },
        )

        resultado = importar_classificacao_almox_http(
            self.desktop_db, self.api
        )
        self.assertEqual(resultado["atualizados"], 1)
        local = adb.obter_item(self.desktop_db, id_local)
        self.assertEqual(local["categoria"], "Grãos e cereais")
        self.assertEqual(local["validade"], "2027-09-30")

        # A categoria padrão e a validade vazia nunca limpam uma classificação já salva.
        self.api.post(
            "almox/itens/%d" % remoto["id_item"],
            {
                "categoria": "Gêneros alimentícios",
                "validade": "",
            },
        )
        resultado = importar_classificacao_almox_http(
            self.desktop_db, self.api
        )
        self.assertEqual(resultado["atualizados"], 0)
        local = adb.obter_item(self.desktop_db, id_local)
        self.assertEqual(local["categoria"], "Grãos e cereais")
        self.assertEqual(local["validade"], "2027-09-30")


if __name__ == "__main__":
    unittest.main(verbosity=2)
