import os
import tempfile
import unittest
from contextlib import closing

import mapa_db as mdb


class TestUltimoRegistroPorPaciente(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.addCleanup(lambda: os.path.exists(self.db) and os.remove(self.db))
        mdb.inicializar(self.db)
        mdb.criar_setor(self.db, "Setor histórico")
        setor = next(x for x in mdb.listar_setores(self.db) if x["nome"] == "Setor histórico")
        mdb.criar_leitos_sequencia(self.db, setor["id_setor"], "H", 1, 2)
        self.leitos = {x["codigo"]: x["id_leito"] for x in mdb.listar_leitos(self.db, setor["id_setor"])}

    def test_busca_ultimo_registro_em_outro_leito_pelo_id_estavel(self):
        primeiro = mdb.salvar_registro(self.db, {
            "data": "2026-12-08", "id_leito": self.leitos["H01"],
            "nome_paciente": "Paciente Homônimo", "peso_kg": 70,
            "via": "Oral", "consistencia": "Branda",
        })
        anterior = mdb.obter_registro(self.db, "2026-12-08", self.leitos["H01"])
        paciente_id = anterior["id_paciente"]
        with closing(mdb.conectar(self.db)) as conn:
            cursor = conn.execute("INSERT INTO Pacientes(nome) VALUES(?)", ("Paciente Homônimo",))
            homonimo_id = cursor.lastrowid
            conn.commit()
        atual_id = mdb.salvar_registro(self.db, {
            "data": "2026-12-09", "id_leito": self.leitos["H02"],
            "id_paciente": paciente_id, "nome_paciente": "Paciente Homônimo",
            "peso_kg": 68, "via": "Enteral",
        })
        outro = mdb.salvar_registro(self.db, {
            "data": "2026-12-09", "id_leito": self.leitos["H01"],
            "id_paciente": homonimo_id, "nome_paciente": "Paciente Homônimo", "peso_kg": 91,
        })
        recuperado = mdb.ultimo_registro_paciente(
            self.db, paciente_id, "2026-12-09", excluir_id_registro=atual_id
        )
        self.assertEqual(recuperado["id_registro"], primeiro)
        self.assertEqual(recuperado["leito_codigo"], "H01")
        self.assertEqual(recuperado["peso_kg"], 70)
        self.assertNotEqual(recuperado["id_registro"], outro)

    def test_nao_recupera_homonimo_sem_identificador_compartilhado(self):
        with closing(mdb.conectar(self.db)) as conn:
            id1 = conn.execute("INSERT INTO Pacientes(nome) VALUES(?)", ("Mesmo Nome",)).lastrowid
            id2 = conn.execute("INSERT INTO Pacientes(nome) VALUES(?)", ("Mesmo Nome",)).lastrowid
            conn.commit()
        a = mdb.salvar_registro(self.db, {
            "data": "2026-12-08", "id_leito": self.leitos["H01"],
            "id_paciente": id1, "nome_paciente": "Mesmo Nome", "peso_kg": 70,
        })
        mdb.salvar_registro(self.db, {
            "data": "2026-12-09", "id_leito": self.leitos["H02"],
            "id_paciente": id2, "nome_paciente": "Mesmo Nome", "peso_kg": 92,
        })
        recuperado = mdb.ultimo_registro_paciente(
            self.db, id1, "2026-12-09", excluir_id_registro=a
        )
        self.assertIsNone(recuperado)

    def test_interface_importa_historico_automaticamente_sem_sobrescrever_campos(self):
        from pathlib import Path
        raiz = Path(__file__).resolve().parents[1]
        codigo = (raiz / "mapa_ui.py").read_text(encoding="utf-8")
        inicio = codigo.index("    def _paciente_escolhido(self, p):")
        fim = codigo.index("    def _procurar_cadastrados", inicio)
        selecao = codigo[inicio:fim]
        self.assertIn("mdb.ultimo_registro_paciente(", selecao)
        self.assertIn("self.reg.get(chave) in (None, \"\")", selecao)
        self.assertIn("self._aplicar_historico_paciente(anterior, campos)", selecao)
        self.assertNotIn("messagebox.askyesno(", selecao)
        self.assertIn("self.e_idade", selecao)
        self.assertIn("self._data_nascimento", selecao)


if __name__ == "__main__":
    unittest.main(verbosity=2)
