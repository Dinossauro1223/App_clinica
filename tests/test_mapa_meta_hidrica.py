"""Testes das referências de meta hídrica e do fluxo guiado do leito."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

import avaliacao_nutri as av
import mapa_db as mdb


class TestCalculoMetaHidrica(unittest.TestCase):
    def test_referencias_por_faixa_calculam_total_com_peso(self):
        casos = (
            ("40 mL/kg/dia — jovem", 40, 2800),
            ("35 mL/kg/dia — adulto", 35, 2450),
            ("30 mL/kg/dia — 55 a 75 anos", 30, 2100),
            ("25 mL/kg/dia — acima de 75 anos", 25, 1750),
        )
        for metodo, fator, total in casos:
            with self.subTest(metodo=metodo):
                resultado = av.calcular_meta_hidrica(70, metodo)
                self.assertEqual(resultado["meta_ml_dia"], total)
                self.assertEqual(resultado["fator_ml_kg"], fator)
                self.assertIn("HU-UFGD/EBSERH", resultado["referencia"])

    def test_alternativa_um_ml_por_kcal(self):
        resultado = av.calcular_meta_hidrica(
            70, av.METODO_META_HIDRICA_KCAL, meta_kcal=1850
        )
        self.assertEqual(resultado["meta_ml_dia"], 1850)
        self.assertIsNone(resultado["fator_ml_kg"])

    def test_fator_personalizado_multiplica_pelo_peso(self):
        resultado = av.calcular_meta_hidrica(
            70, av.METODO_META_HIDRICA_PERSONALIZADA, personalizada_ml_kg=30
        )
        self.assertEqual(resultado["meta_ml_dia"], 2100)
        self.assertEqual(resultado["fator_ml_kg"], 30)

    def test_hemodialise_calcula_500_ml_mais_diurese_medida(self):
        resultado = av.calcular_meta_hidrica(
            70, av.METODO_META_HIDRICA_HEMODIALISE,
            hemodialise=True, diurese_24h_ml=400
        )
        self.assertEqual(resultado["meta_ml_dia"], 900)
        self.assertIn("National Kidney Foundation", resultado["referencia"])

    def test_hemodialise_aceita_diurese_zero_quando_anurico(self):
        resultado = av.calcular_meta_hidrica(
            70, av.METODO_META_HIDRICA_HEMODIALISE,
            hemodialise=True, diurese_24h_ml=0
        )
        self.assertEqual(resultado["meta_ml_dia"], 500)

    def test_formula_de_hemodialise_exige_confirmacao_e_diurese(self):
        with self.assertRaises(ValueError):
            av.calcular_meta_hidrica(
                70, av.METODO_META_HIDRICA_HEMODIALISE,
                hemodialise=False, diurese_24h_ml=400
            )
        for diurese in (None, -1):
            with self.subTest(diurese=diurese):
                with self.assertRaises(ValueError):
                    av.calcular_meta_hidrica(
                        70, av.METODO_META_HIDRICA_HEMODIALISE,
                        hemodialise=True, diurese_24h_ml=diurese
                    )

    def test_faixa_por_kg_exige_peso_valido(self):
        for peso in (None, 0, -10):
            with self.subTest(peso=peso):
                with self.assertRaises(ValueError):
                    av.calcular_meta_hidrica(
                        peso, "30 mL/kg/dia — 55 a 75 anos"
                    )


class TestPersistenciaMetaHidrica(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        mdb.inicializar(self.db)
        self.setor = mdb.criar_setor(self.db, "Setor hídrico")
        self.leito = mdb.criar_leito(self.db, self.setor, "H01")

    def tearDown(self):
        if os.path.exists(self.db):
            os.remove(self.db)

    def _registro(self, **extra):
        registro = {
            "data": "2026-12-03",
            "id_leito": self.leito,
            "nome_paciente": "Paciente de teste",
            "idade_anos": 65,
            "sexo": "M",
            "via": "Oral",
        }
        registro.update(extra)
        return registro

    def test_meta_hidrica_e_persistida_no_registro(self):
        mdb.salvar_registro(self.db, self._registro(meta_hidrica_ml=2100))
        salvo = mdb.obter_registro(self.db, "2026-12-03", self.leito)
        self.assertEqual(salvo["meta_hidrica_ml"], 2100)

    def test_meta_hidrica_zero_ou_negativa_e_rejeitada(self):
        for valor in (0, -1):
            with self.subTest(valor=valor):
                with self.assertRaises(ValueError):
                    mdb.salvar_registro(
                        self.db, self._registro(meta_hidrica_ml=valor)
                    )

    def test_migracao_aditiva_adiciona_coluna_em_banco_antigo(self):
        fd, banco_antigo = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            schema_antigo = mdb._SCHEMA.replace(
                ", meta_hidrica_ml REAL", ""
            )
            with sqlite3.connect(banco_antigo) as conn:
                conn.executescript(schema_antigo)
            mdb.inicializar(banco_antigo)
            with sqlite3.connect(banco_antigo) as conn:
                colunas = {
                    linha[1] for linha in conn.execute(
                        "PRAGMA table_info(Mapa_Registros)"
                    )
                }
            self.assertIn("meta_hidrica_ml", colunas)
        finally:
            if os.path.exists(banco_antigo):
                os.remove(banco_antigo)


class TestFluxoGuiadoLeitoUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raiz = Path(__file__).resolve().parents[1]
        cls.ui = (raiz / "mapa_ui.py").read_text(encoding="utf-8")
        cls.db = (raiz / "mapa_db.py").read_text(encoding="utf-8")

    def test_editor_tem_seis_etapas_sequenciais_e_legenda_inferior(self):
        self.assertIn("self._nomes_etapas = [", self.ui)
        self.assertIn("len(self._etapas_containers)", self.ui)
        self.assertIn("Etapa {indice + 1} de {len(self._nomes_etapas)}", self.ui)
        self.assertIn('text="O que fazer nesta etapa"', self.ui)
        self.assertIn("self.lbl_orientacao_etapa.configure", self.ui)
        for nome in (
            "Identificação", "Antropometria", "Triagem nutricional — NRS-2002",
            "Dieta e metas", "Suplementação / dieta enteral",
            "Acompanhamento e escalas",
        ):
            self.assertIn(f'"{nome}"', self.ui)

    def test_meta_hidrica_usa_peso_corrigido_e_drc_nao_implica_restricao_automatica(self):
        self.assertIn("peso_kg=self._peso_ajustado_calculo", self.ui)
        self.assertIn("drc and hemodialise", self.ui)
        self.assertIn("500 mL/dia não é limite universal para toda DRC", self.ui)
        self.assertIn("METODO_META_HIDRICA_HEMODIALISE", self.ui)
        self.assertIn("diurese_24h_ml=nc.parse_num(self.e_diurese_24h.get())", self.ui)

    def test_meta_hidrica_e_salva_e_recarregada_com_metodo(self):
        self.assertIn('"meta_hidrica_ml": n(self.e_meta_hidrica)', self.ui)
        self.assertIn('"meta_hidrica": self._dados_meta_hidrica()', self.ui)
        self.assertIn('self.cb_meta_hidrica.set(metodo_hidrico)', self.ui)
        self.assertIn('("meta_hidrica_ml", "REAL")', self.db)
        self.assertIn('"meta_hidrica_ml",', self.db)


if __name__ == "__main__":
    unittest.main(verbosity=2)
