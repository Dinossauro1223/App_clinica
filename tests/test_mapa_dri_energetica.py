"""Testes estáticos e de persistência da seleção DRI 2023 no editor de leito."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import mapa_db as mdb


class TestMapaDRIEnergetica(unittest.TestCase):
    def test_editor_exibe_metodo_energetico_e_condicao_reprodutiva(self):
        fonte = (Path(__file__).resolve().parents[1] / "mapa_ui.py").read_text(encoding="utf-8")
        for texto in (
            "Manual", "Fórmula de bolso", "Harris-Benedict (1919)",
            "Mifflin-St Jeor (1990)", "Cunningham (1980)", "DRI 2023 (EER)",
            "30", "National Academies, 2023", "Thibault et al., 2021",
            "def _atualizar_opcoes_metodos_energeticos(self):",
            "def _atualizar_campos_condicoes_especificas(self):",
            "self._atualizar_info_metodo_energetico(atual)",
            '"Não se aplica", "Gestante", "Lactante"',
            "def _atualizar_campos_dri_reprodutivos(self):",
            "def _sexo_mudou(self, valor):",
            "semanas_gestacao=semanas",
            "imc_pre_gestacional=imc_pre",
            "meses_posparto=meses_posparto",
            "tipo_amamentacao=amamentacao",
            'if sexo == "H":',
            "Para mulheres, selecione a condição reprodutiva",
            "self._peso_ajustado_calculo",
        ):
            self.assertIn(texto, fonte)

    def test_campos_reprodutivos_e_metodo_energetico_sao_persistidos_no_mapa(self):
        with tempfile.TemporaryDirectory() as pasta:
            db = str(Path(pasta) / "clinica.db")
            mdb.inicializar(db)
            # O context manager nativo do sqlite3 confirma/descarta transações,
            # mas não fecha o descritor. Fechar explicitamente é necessário no
            # Windows antes que TemporaryDirectory remova o arquivo.
            with closing(sqlite3.connect(db)) as conn:
                colunas = {x[1] for x in conn.execute("PRAGMA table_info(Mapa_Registros)")}
            esperadas = {
                "meta_kcal_metodo", "dri_pal", "dri_condicao_reprodutiva",
                "dri_semanas_gestacao", "dri_imc_pre_gestacional",
                "dri_meses_posparto", "dri_tipo_amamentacao",
                "tipo_dm", "modalidade_drc", "meta_kcal_fator", "meta_kcal_percentual_gordura",
            }
            self.assertTrue(esperadas.issubset(colunas))
            self.assertTrue(esperadas.issubset(set(mdb._CAMPOS_REG)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
