# -*- coding: utf-8 -*-
"""Testes de contagem e histórico de episódios de internação por paciente."""
import os
import tempfile
import unittest

import mapa_db as mdb


class TestHistoricoInternacoesPaciente(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        mdb.inicializar(self.db)
        setor = mdb.criar_setor(self.db, "Setor de internação")
        mdb.criar_leitos_sequencia(self.db, setor, "L", 1, 4)
        self.leitos = mdb.listar_leitos(self.db, setor)

    def tearDown(self):
        if os.path.exists(self.db):
            os.remove(self.db)

    def _registrar(self, data, indice_leito, id_paciente=None, diagnostico=None):
        leito = self.leitos[indice_leito]["id_leito"]
        registro = {
            "data": data, "id_leito": leito,
            "nome_paciente": "Paciente de teste", "sexo": "M", "idade_anos": 50,
            "peso_kg": 70.0, "altura_cm": 170.0, "altura_origem": "R",
            "peso_origem": "R", "via": "Oral", "consistencia": "Livre",
            "suplementos": [],
        }
        if id_paciente:
            registro["id_paciente"] = id_paciente
        id_registro = mdb.salvar_registro(self.db, registro)
        salvo = mdb.obter_registro(self.db, data, leito)
        if diagnostico:
            mdb.salvar_dados_evolucao(
                self.db, id_registro, {"diagnostico_internacao": diagnostico}
            )
        return salvo

    def test_transferencias_e_dias_consecutivos_formam_uma_internacao(self):
        primeiro = self._registrar("2026-10-01", 0, diagnostico="Pneumonia")
        mdb.registrar_alta(
            self.db, primeiro, motivo="transferência interna por Ctrl+X",
            quando="2026-10-02 08:00:00",
        )
        self._registrar("2026-10-02", 1, primeiro["id_paciente"])
        self._registrar("2026-10-02", 2, primeiro["id_paciente"])
        self._registrar("2026-10-03", 2, primeiro["id_paciente"])
        episodios = mdb.historico_internacoes_paciente(self.db, primeiro["id_paciente"])
        self.assertEqual(len(episodios), 1)
        self.assertEqual(episodios[0]["data_inicio"], "2026-10-01")
        self.assertEqual(episodios[0]["data_fim"], "2026-10-03")
        self.assertEqual(episodios[0]["diagnostico"], "Pneumonia")
        self.assertEqual(episodios[0]["registros_dia"], 3)
        self.assertEqual(len(episodios[0]["leitos"]), 3)

    def test_lacuna_de_dias_e_alta_hospitalar_separam_novas_internacoes(self):
        primeiro = self._registrar("2026-10-01", 0, diagnostico="Pneumonia")
        self._registrar("2026-10-02", 1, primeiro["id_paciente"])
        segundo = self._registrar("2026-10-10", 0, primeiro["id_paciente"], diagnostico="Sepse")
        mdb.registrar_alta(
            self.db, segundo, motivo="Alta hospitalar", quando="2026-10-10 18:00:00"
        )
        self._registrar(
            "2026-10-11", 2, primeiro["id_paciente"], diagnostico="Pós-operatório"
        )
        episodios = mdb.historico_internacoes_paciente(self.db, primeiro["id_paciente"])
        self.assertEqual(len(episodios), 3)
        self.assertEqual(
            [e["diagnostico"] for e in episodios],
            ["Pós-operatório", "Sepse", "Pneumonia"],
        )
        resumo = mdb.resumos_internacoes_pacientes(
            self.db, [primeiro["id_paciente"]]
        )[primeiro["id_paciente"]]
        self.assertEqual(resumo["total_internacoes"], 3)
        self.assertEqual(resumo["diagnostico_ultima_internacao"], "Pós-operatório")

    def test_transferencia_nao_cria_nova_internacao_apos_alta_tecnica(self):
        primeiro = self._registrar("2026-10-01", 0, diagnostico="Fratura")
        mdb.registrar_alta(
            self.db, primeiro, motivo="transferência interna por Ctrl+X",
            quando="2026-10-01 10:00:00",
        )
        self._registrar("2026-10-02", 1, primeiro["id_paciente"])
        self.assertEqual(
            len(mdb.historico_internacoes_paciente(self.db, primeiro["id_paciente"])), 1
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
