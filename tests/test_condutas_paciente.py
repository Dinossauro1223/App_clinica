# -*- coding: utf-8 -*-
"""Testes do catálogo editável de condutas e dos anexos congelados por aplicação."""
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing

import condutas_paciente as cp
import db_migracoes
import mapa_db as mdb


DATA = "2026-12-20"


class BaseCondutasPaciente(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        mdb.inicializar(self.db)
        db_migracoes.aplicar_migracoes(self.db, backup=False)
        setor = mdb.listar_setores(self.db)[0]
        id_leito = mdb.criar_leito(self.db, setor["id_setor"], "CONDUTA-TESTE")
        mdb.salvar_registro(self.db, {
            "data": DATA, "id_leito": id_leito, "nome_paciente": "Paciente Teste Condutas",
            "idade_anos": 50, "sexo": "M", "peso_kg": 70, "altura_cm": 170,
            "via": "Oral", "suplementos": [],
        })
        self.registro = mdb.obter_registro(self.db, DATA, id_leito)

    def tearDown(self):
        try:
            os.remove(self.db)
        except FileNotFoundError:
            pass


class TestCatalogoVazio(BaseCondutasPaciente):
    def test_catalogo_nasce_vazio_sem_condutas_predefinidas(self):
        self.assertEqual(cp.listar_modelos(self.db), [])

    def test_titulo_e_obrigatorio_e_anexo_tem_extensoes_permitidas(self):
        with self.assertRaises(cp.ErroCondutasPaciente):
            cp.salvar_modelo(self.db, "   ", "Texto")
        with self.assertRaises(cp.ErroCondutasPaciente):
            cp.salvar_modelo(
                self.db, "Arquivo não permitido", "Texto",
                arquivo_nome="programa.exe", arquivo_conteudo=b"conteudo",
            )


class TestAplicacaoCondutas(BaseCondutasPaciente):
    def test_anexo_e_texto_ficam_congelados_no_historico_do_paciente(self):
        arquivo_original = b"%PDF-1.7\nDocumento original"
        id_modelo = cp.salvar_modelo(
            self.db, "Orientação alimentar", "Texto inicial.",
            arquivo_nome="orientacao.pdf", arquivo_mime="application/pdf",
            arquivo_conteudo=arquivo_original,
        )
        aplicacao = cp.aplicar_conduta(
            self.db, self.registro["id_registro"], self.registro["id_paciente"],
            id_modelo, por="Nutricionista Teste",
        )
        self.assertGreater(aplicacao, 0)

        cp.salvar_modelo(
            self.db, "Orientação alimentar revisada", "Texto atualizado.",
            id_conduta=id_modelo, arquivo_nome="orientacao_nova.pdf",
            arquivo_mime="application/pdf", arquivo_conteudo=b"%PDF-1.7\nDocumento novo",
        )
        aplicadas = cp.listar_aplicadas(self.db, self.registro["id_registro"])
        self.assertEqual(len(aplicadas), 1)
        self.assertEqual(aplicadas[0]["titulo_snapshot"], "Orientação alimentar")
        historico_paciente = cp.listar_aplicadas(
            self.db, id_paciente=self.registro["id_paciente"],
        )
        self.assertEqual(len(historico_paciente), 1)
        self.assertEqual(historico_paciente[0]["id_registro"], self.registro["id_registro"])
        self.assertEqual(historico_paciente[0]["data_registro"], DATA)
        self.assertEqual(aplicadas[0]["texto_snapshot"], "Texto inicial.")
        self.assertEqual(aplicadas[0]["arquivo_nome_snapshot"], "orientacao.pdf")
        self.assertNotIn("arquivo_conteudo_snapshot", aplicadas[0])
        anexo = cp.obter_anexo_aplicado(
            self.db, aplicadas[0]["id_aplicacao"], id_paciente=self.registro["id_paciente"],
        )
        self.assertEqual(bytes(anexo["arquivo_conteudo_snapshot"]), arquivo_original)
        self.assertEqual(aplicadas[0]["aplicado_por"], "Nutricionista Teste")

    def test_aplicacao_em_novo_registro_do_mesmo_paciente_preserva_historico(self):
        modelo = cp.salvar_modelo(self.db, "Conduta recorrente", "Texto.")
        cp.aplicar_conduta(
            self.db, self.registro["id_registro"], self.registro["id_paciente"], modelo,
        )
        setor = mdb.listar_setores(self.db)[0]
        outro_leito = mdb.criar_leito(self.db, setor["id_setor"], "CONDUTA-SEGUNDO-REGISTRO")
        mdb.salvar_registro(self.db, {
            "data": "2026-12-21", "id_leito": outro_leito,
            "id_paciente": self.registro["id_paciente"],
            "nome_paciente": self.registro["nome_paciente"],
            "idade_anos": 50, "sexo": "M", "peso_kg": 70, "altura_cm": 170,
            "via": "Oral", "suplementos": [],
        })
        novo_registro = mdb.obter_registro(self.db, "2026-12-21", outro_leito)
        cp.aplicar_conduta(
            self.db, novo_registro["id_registro"], novo_registro["id_paciente"], modelo,
        )
        historico = cp.listar_aplicadas(
            self.db, id_paciente=self.registro["id_paciente"],
        )
        self.assertEqual(len(historico), 2)
        self.assertEqual(
            {item["id_registro"] for item in historico},
            {self.registro["id_registro"], novo_registro["id_registro"]},
        )
        self.assertTrue(all(item["titulo_snapshot"] == "Conduta recorrente" for item in historico))

    def test_nao_permite_aplicar_duas_vezes_o_mesmo_modelo_no_registro(self):
        id_modelo = cp.salvar_modelo(self.db, "Orientação", "Texto.")
        args = (self.db, self.registro["id_registro"], self.registro["id_paciente"], id_modelo)
        cp.aplicar_conduta(*args)
        with self.assertRaises(cp.ErroCondutasPaciente):
            cp.aplicar_conduta(*args)

    def test_nao_permite_vincular_a_conduta_de_outro_paciente(self):
        setor = mdb.listar_setores(self.db)[0]
        outro_leito = mdb.criar_leito(self.db, setor["id_setor"], "CONDUTA-OUTRO")
        mdb.salvar_registro(self.db, {
            "data": DATA, "id_leito": outro_leito, "nome_paciente": "Outro Paciente",
            "idade_anos": 60, "sexo": "F", "peso_kg": 60, "altura_cm": 160,
            "via": "Oral", "suplementos": [],
        })
        outro = mdb.obter_registro(self.db, DATA, outro_leito)
        modelo = cp.salvar_modelo(self.db, "Orientação", "Texto.")
        with self.assertRaises(cp.ErroCondutasPaciente):
            cp.aplicar_conduta(
                self.db, self.registro["id_registro"], outro["id_paciente"], modelo,
            )

    def test_aplicacao_clinica_nao_pode_ser_alterada_ou_excluida_por_sql(self):
        id_modelo = cp.salvar_modelo(self.db, "Registro imutável", "Texto.")
        cp.aplicar_conduta(
            self.db, self.registro["id_registro"], self.registro["id_paciente"], id_modelo,
        )
        # O context manager de sqlite3 controla commit/rollback, mas não fecha
        # a conexão. O fechamento explícito evita manter o arquivo bloqueado no
        # Windows quando tearDown remove o banco temporário.
        with closing(sqlite3.connect(self.db)) as conn:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "UPDATE Mapa_Condutas_Aplicadas SET texto_snapshot='alterado' WHERE id_registro=?",
                    (self.registro["id_registro"],),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "DELETE FROM Mapa_Condutas_Aplicadas WHERE id_registro=?",
                    (self.registro["id_registro"],),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT OR REPLACE INTO Mapa_Condutas_Aplicadas "
                    "(id_registro, id_paciente, id_conduta, titulo_snapshot, texto_snapshot, aplicado_em) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (self.registro["id_registro"], self.registro["id_paciente"], id_modelo,
                     "Substituição indevida", "Texto alterado", DATA),
                )

    def test_arquivar_modelo_nao_apaga_aplicacao_ou_anexo(self):
        id_modelo = cp.salvar_modelo(
            self.db, "Conduta arquivável", "Texto.",
            arquivo_nome="folha.pdf", arquivo_conteudo=b"pdf",
        )
        cp.aplicar_conduta(
            self.db, self.registro["id_registro"], self.registro["id_paciente"], id_modelo,
        )
        self.assertTrue(cp.arquivar_modelo(self.db, id_modelo))
        self.assertEqual(cp.listar_modelos(self.db), [])
        historico = cp.listar_aplicadas(self.db, self.registro["id_registro"])
        self.assertEqual(historico[0]["titulo_snapshot"], "Conduta arquivável")
        anexo = cp.obter_anexo_aplicado(
            self.db, historico[0]["id_aplicacao"], id_paciente=self.registro["id_paciente"],
        )
        self.assertEqual(bytes(anexo["arquivo_conteudo_snapshot"]), b"pdf")


if __name__ == "__main__":
    unittest.main()
