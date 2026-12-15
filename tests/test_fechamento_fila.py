# -*- coding: utf-8 -*-
"""Testes da fila offline de arquivamento de fechamentos."""
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import fechamento_fila


class TestFilaFechamento(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = Path(self.tmp.name)
        self.db = self.raiz / "fila.sqlite"
        self.spool = self.raiz / "spool"
        self.zip_path = self.raiz / "fechamento.zip"
        arquivos = {"fechamento.json": b'{"conteudo":"sintetico"}', "Dados_Completos.xlsx": b"xlsx"}
        manifesto = {
            "schema": "nutrilab.manifesto-fechamento",
            "schema_version": 1,
            "fechamento_id": "d14a5c2d-7e11-4e7a-9b1d-11e8e5d72e7a",
            "data_competencia": "2026-12-14",
            "versao_fechamento": 1,
            "arquivos": {
                nome: {"sha256": hashlib.sha256(conteudo).hexdigest(),
                       "tamanho_bytes": len(conteudo)}
                for nome, conteudo in arquivos.items()
            },
        }
        with zipfile.ZipFile(self.zip_path, "w", zipfile.ZIP_DEFLATED) as pacote:
            pasta = "NUTRILAB_2026_12_14"
            for nome, conteudo in arquivos.items():
                pacote.writestr(pasta + "/" + nome, conteudo)
            pacote.writestr(pasta + "/manifesto.json", json.dumps(manifesto))

    def tearDown(self):
        self.tmp.cleanup()

    def test_enfileira_copia_verificada_e_repeticao_idempotente(self):
        primeiro = fechamento_fila.enfileirar_pacote(self.db, self.spool, self.zip_path)
        segundo = fechamento_fila.enfileirar_pacote(self.db, self.spool, self.zip_path)
        self.assertEqual(primeiro["id"], segundo["id"])
        self.assertEqual(primeiro["idempotency_key"], segundo["idempotency_key"])
        self.assertEqual(primeiro["estado"], "pendente")
        self.assertTrue(Path(primeiro["caminho_pacote"]).is_file())
        self.assertEqual(fechamento_fila.listar_fila(self.db)[0]["estado"], "pendente")

    def test_recusa_versao_divergente_do_manifesto(self):
        with self.assertRaises(fechamento_fila.ErroFilaFechamento):
            fechamento_fila.enfileirar_pacote(self.db, self.spool, self.zip_path, versao=2)

    def test_recusa_pacote_corrompido_ou_manifesto_incompleto(self):
        with zipfile.ZipFile(self.zip_path, "a") as pacote:
            pacote.writestr("NUTRILAB_2026_12_14/fechamento.json", b"alterado")
        with self.assertRaises(fechamento_fila.ErroFilaFechamento):
            fechamento_fila.enfileirar_pacote(self.db, self.spool, self.zip_path)

    def test_confirma_somente_com_hash_exato_do_servidor(self):
        item = fechamento_fila.enfileirar_pacote(self.db, self.spool, self.zip_path)
        dados = fechamento_fila.obter_pacote_pendente(self.db, item["id"])
        fechamento_fila.marcar_envio_iniciado(self.db, item["id"])
        with self.assertRaises(fechamento_fila.ErroFilaFechamento):
            fechamento_fila.confirmar_arquivamento(
                self.db, item["id"], id_arquivamento="ARQ-1", sha256_confirmado="0" * 64
            )
        fechamento_fila.confirmar_arquivamento(
            self.db, item["id"], id_arquivamento="ARQ-1",
            sha256_confirmado=dados["sha256_pacote"]
        )
        self.assertEqual(fechamento_fila.listar_fila(self.db)[0]["estado"], "confirmado")

    def test_falha_recuperavel_pode_ser_retentada(self):
        item = fechamento_fila.enfileirar_pacote(self.db, self.spool, self.zip_path)
        fechamento_fila.marcar_envio_iniciado(self.db, item["id"])
        fechamento_fila.registrar_falha(self.db, item["id"], "TIMEOUT", recuperavel=True)
        self.assertEqual(fechamento_fila.listar_fila(self.db)[0]["estado"], "falha_recuperavel")
        fechamento_fila.obter_pacote_pendente(self.db, item["id"])
        fechamento_fila.marcar_envio_iniciado(self.db, item["id"])
        self.assertEqual(fechamento_fila.listar_fila(self.db)[0]["tentativas"], 2)

    def test_recupera_envio_abandonado_preservando_idempotencia(self):
        from datetime import datetime, timedelta, timezone
        item = fechamento_fila.enfileirar_pacote(self.db, self.spool, self.zip_path)
        fechamento_fila.marcar_envio_iniciado(self.db, item["id"])
        antes = fechamento_fila.listar_fila(self.db)[0]
        instante = datetime.now(timezone.utc)
        conn = fechamento_fila._conectar(self.db)
        try:
            antigo = (instante - timedelta(hours=3)).isoformat(timespec="seconds")
            conn.execute("UPDATE fechamento_fila SET atualizado_em=? WHERE id=?",
                         (antigo, item["id"]))
            conn.commit()
        finally:
            conn.close()

        recuperados = fechamento_fila.recuperar_envios_interrompidos(
            self.db, agora=instante
        )
        depois = fechamento_fila.listar_fila(self.db)[0]
        self.assertEqual(recuperados, 1)
        self.assertEqual(depois["estado"], "falha_recuperavel")
        self.assertEqual(depois["codigo_erro"], "ENVIO_INTERROMPIDO")
        self.assertEqual(depois["idempotency_key"], antes["idempotency_key"])
        self.assertEqual(depois["tentativas"], 1)
        dados = fechamento_fila.obter_pacote_pendente(self.db, item["id"])
        self.assertEqual(dados["idempotency_key"], antes["idempotency_key"])

    def test_nao_recupera_envio_recente(self):
        item = fechamento_fila.enfileirar_pacote(self.db, self.spool, self.zip_path)
        fechamento_fila.marcar_envio_iniciado(self.db, item["id"])
        self.assertEqual(fechamento_fila.recuperar_envios_interrompidos(self.db), 0)
        self.assertEqual(fechamento_fila.listar_fila(self.db)[0]["estado"], "enviando")

    def test_recuperacao_rejeita_limite_invalido(self):
        with self.assertRaises(fechamento_fila.ErroFilaFechamento):
            fechamento_fila.recuperar_envios_interrompidos(self.db, limite_minutos=0)

    def test_listagem_nao_expoe_conteudo_clinico(self):
        fechamento_fila.enfileirar_pacote(self.db, self.spool, self.zip_path)
        self.assertNotIn("conteudo", json.dumps(fechamento_fila.listar_fila(self.db)))


if __name__ == "__main__":
    unittest.main()
