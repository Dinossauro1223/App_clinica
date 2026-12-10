import tempfile
import unittest
from contextlib import closing
from pathlib import Path
import mapa_db

class TestCamposMedidaSuplemento(unittest.TestCase):
    def test_catalogo_persiste_gramas_e_rotulo_da_medida(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho=str(Path(pasta)/"mapa.db")
            mapa_db.inicializar(caminho)
            identificador=mapa_db.salvar_suplemento(caminho,{
                "nome":"Suplemento teste de medidas","modulo":"Outro",
                "emb_qtd":"500","emb_un":"g","gramas_por_medida":"5",
                "rotulo_medida":"medida dosadora",
            })
            itens=mapa_db.listar_suplementos(caminho,apenas_ativos=True)
            item=next(x for x in itens if int(x["id_suplemento"])==int(identificador))
            self.assertEqual(float(item["gramas_por_medida"]),5.0)
            self.assertEqual(item["rotulo_medida"],"medida dosadora")

    def test_snapshot_tem_colunas_de_progressao_e_justificativas(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho=str(Path(pasta)/"mapa.db")
            mapa_db.inicializar(caminho)
            with closing(mapa_db.conectar(caminho)) as conexao:
                colunas={linha[1] for linha in conexao.execute("PRAGMA table_info(Mapa_Registro_Suplementos)")}
            for campo in ("gramas_por_medida","rotulo_medida","progressao_autorizada",
                          "volume_anterior_ml","motivo_regressao","motivo_substituicao","suplemento_anterior"):
                self.assertIn(campo,colunas)

    def test_copiar_mapa_preserva_medidas_e_justificativas_de_suplemento(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = str(Path(pasta) / "mapa.db")
            mapa_db.inicializar(caminho)
            with closing(mapa_db.conectar(caminho)) as conexao:
                leito = conexao.execute(
                    "SELECT id_leito FROM Mapa_Leitos ORDER BY id_leito LIMIT 1"
                ).fetchone()
                self.assertIsNotNone(leito)
                cursor = conexao.execute(
                    "INSERT INTO Mapa_Registros (data, id_leito, nome_paciente) VALUES (?, ?, ?)",
                    ("2026-12-09", leito["id_leito"], "Paciente Teste"),
                )
                conexao.execute(
                    """INSERT INTO Mapa_Registro_Suplementos
                       (id_registro, nome, unidade, qtd_dia, gramas_por_medida, rotulo_medida,
                        progressao_autorizada, volume_anterior_ml, motivo_regressao,
                        motivo_substituicao, suplemento_anterior)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (cursor.lastrowid, "Fórmula teste", "ml", 100, 5, "medida dosadora",
                     1, 150, "intolerância", "troca de fórmula", "Fórmula anterior"),
                )
                conexao.commit()

            self.assertEqual(mapa_db.copiar_mapa(caminho, "2026-12-09", "2026-12-10"), 1)
            with closing(mapa_db.conectar(caminho)) as conexao:
                copiado = conexao.execute(
                    """SELECT S.gramas_por_medida, S.rotulo_medida, S.progressao_autorizada,
                              S.volume_anterior_ml, S.motivo_regressao, S.motivo_substituicao,
                              S.suplemento_anterior
                       FROM Mapa_Registro_Suplementos S
                       JOIN Mapa_Registros R ON R.id_registro=S.id_registro
                       WHERE R.data=?""",
                    ("2026-12-10",),
                ).fetchone()
            self.assertIsNotNone(copiado)
            self.assertEqual(copiado["gramas_por_medida"], 5)
            self.assertEqual(copiado["rotulo_medida"], "medida dosadora")
            self.assertEqual(copiado["progressao_autorizada"], 1)
            self.assertEqual(copiado["volume_anterior_ml"], 150)
            self.assertEqual(copiado["motivo_regressao"], "intolerância")
            self.assertEqual(copiado["motivo_substituicao"], "troca de fórmula")
            self.assertEqual(copiado["suplemento_anterior"], "Fórmula anterior")

if __name__=="__main__":
    unittest.main(verbosity=2)
