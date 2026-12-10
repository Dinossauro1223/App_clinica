import tempfile
import unittest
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
            with mapa_db.conectar(caminho) as conexao:
                colunas={linha[1] for linha in conexao.execute("PRAGMA table_info(Mapa_Registro_Suplementos)")}
            for campo in ("gramas_por_medida","rotulo_medida","progressao_autorizada",
                          "volume_anterior_ml","motivo_regressao","motivo_substituicao","suplemento_anterior"):
                self.assertIn(campo,colunas)

if __name__=="__main__":
    unittest.main(verbosity=2)
