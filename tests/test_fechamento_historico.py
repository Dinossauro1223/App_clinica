# -*- coding: utf-8 -*-
"""Testes do histórico imutável e das retificações de fechamento."""
import json
import os
import sqlite3
import tempfile
import unittest

import fechamento_diario
import fechamento_historico


class TestHistoricoFechamento(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raiz = os.path.join(self.tmp.name, "historico")
        self.db = os.path.join(self.tmp.name, "nutrilab.db")
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE Mapa_Registros (id_registro INTEGER, data TEXT, nome_paciente TEXT)")
        conn.execute("INSERT INTO Mapa_Registros VALUES (1, '2026-12-13', 'Paciente A')")
        conn.commit()
        conn.close()
        self.original = fechamento_diario.criar_snapshot_diario(
            self.db, "2026-12-13", gerado_em="2026-12-14T10:00:00-03:00"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _novo_snapshot(self, nome):
        conn = sqlite3.connect(self.db)
        conn.execute("UPDATE Mapa_Registros SET nome_paciente=?", (nome,))
        conn.commit()
        conn.close()
        return fechamento_diario.criar_snapshot_diario(
            self.db, "2026-12-13", gerado_em="2026-12-14T11:00:00-03:00"
        )

    def test_registra_fechamento_e_impede_sobrescrita(self):
        registro = fechamento_historico.registrar_fechamento(self.raiz, self.original)
        self.assertEqual(registro["versao"], 1)
        with self.assertRaises(fechamento_historico.ErroHistorico):
            fechamento_historico.registrar_fechamento(self.raiz, self.original)
        carregado = fechamento_historico.carregar_versao(self.raiz, self.original["fechamento_id"], 1)
        self.assertEqual(carregado, self.original)

    def test_retificacoes_formam_cadeia_sem_alterar_original(self):
        fechamento_historico.registrar_fechamento(self.raiz, self.original)
        segunda = self._novo_snapshot("Paciente B")
        evento2 = fechamento_historico.registrar_retificacao(
            self.raiz, self.original["fechamento_id"], segunda,
            autor="nutricionista.teste", justificativa="Correção do registro do paciente."
        )
        terceira = self._novo_snapshot("Paciente C")
        evento3 = fechamento_historico.registrar_retificacao(
            self.raiz, self.original["fechamento_id"], terceira,
            autor="nutricionista.teste", justificativa="Complementação após conferência."
        )
        self.assertEqual((evento2["versao"], evento3["versao"]), (2, 3))
        versoes = fechamento_historico.listar_versoes(self.raiz, self.original["fechamento_id"])
        self.assertEqual([v["versao"] for v in versoes], [1, 2, 3])
        self.assertEqual(versoes[2]["versao_anterior"], segunda["fechamento_id"])
        self.assertEqual(fechamento_historico.carregar_versao(
            self.raiz, self.original["fechamento_id"], 1
        ), self.original)
        self.assertEqual(fechamento_historico.verificar_historico(
            self.raiz, self.original["fechamento_id"]
        )["quantidade_versoes"], 3)

    def test_exige_autor_justificativa_e_mesma_data(self):
        fechamento_historico.registrar_fechamento(self.raiz, self.original)
        nova = self._novo_snapshot("Paciente B")
        with self.assertRaises(fechamento_historico.ErroHistorico):
            fechamento_historico.registrar_retificacao(
                self.raiz, self.original["fechamento_id"], nova, autor="", justificativa="Correção"
            )
        with self.assertRaises(fechamento_historico.ErroHistorico):
            fechamento_historico.registrar_retificacao(
                self.raiz, self.original["fechamento_id"], nova, autor="profissional", justificativa=""
            )
        nova["data_competencia"] = "2026-12-12"
        documento = dict(nova)
        documento.pop("sha256_conteudo", None)
        import hashlib
        nova["sha256_conteudo"] = hashlib.sha256(
            json.dumps(documento, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        with self.assertRaises(fechamento_historico.ErroHistorico):
            fechamento_historico.registrar_retificacao(
                self.raiz, self.original["fechamento_id"], nova,
                autor="profissional", justificativa="Data divergente."
            )

    def test_detecta_corrupcao_do_arquivo(self):
        fechamento_historico.registrar_fechamento(self.raiz, self.original)
        caminho = os.path.join(self.raiz, "fechamento_" + self.original["fechamento_id"] + ".json")
        with open(caminho, "w", encoding="utf-8") as arquivo:
            json.dump({"schema": "corrompido"}, arquivo)
        with self.assertRaises(fechamento_historico.ErroHistorico):
            fechamento_historico.verificar_historico(self.raiz, self.original["fechamento_id"])


if __name__ == "__main__":
    unittest.main()
