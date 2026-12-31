"""Testes do catálogo de características nutricionais e recomendações por idade."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import mapa_db as mdb
import mapa_export
import evolucao_nutricional as ev


class TestCaracteristicasNutricionais(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = str(Path(self.tmp.name) / "caracteristicas.db")
        mdb.inicializar(self.db)

    @staticmethod
    def _faixa(minimo, maximo, citacao, legenda, **extras):
        return {
            "idade_min_anos": minimo,
            "idade_max_anos": maximo,
            "referencia_citacao": citacao,
            "referencia_abnt": "AUTOR. Referência bibliográfica completa. 2026.",
            "referencia_url": "https://example.org/referencia",
            "legenda": legenda,
            **extras,
        }

    def test_seed_inclui_dm_has_lax_con_drc_e_itu(self):
        catalogo = mdb.listar_caracteristicas_nutricionais(self.db)
        por_sigla = {item["sigla"]: item for item in catalogo}
        self.assertTrue({"DM", "HAS", "LAX", "CON", "DRC", "ITU"}.issubset(por_sigla))
        self.assertEqual(por_sigla["ITU"]["campo_legado"], "itu")
        self.assertEqual(por_sigla["DRC"]["campo_legado"], "drc")

    def test_seed_e_idempotente_e_nao_sobrescreve_edicao_do_usuario(self):
        has = next(x for x in mdb.listar_caracteristicas_nutricionais(self.db) if x["sigla"] == "HAS")
        mdb.salvar_caracteristica_nutricional(
            self.db,
            {**has, "legenda": "Legenda personalizada e preservada."},
            mdb.listar_faixas_caracteristica(self.db, has["id_caracteristica"]),
        )
        mdb.inicializar(self.db)
        atual = next(x for x in mdb.listar_caracteristicas_nutricionais(self.db) if x["sigla"] == "HAS")
        self.assertEqual(atual["legenda"], "Legenda personalizada e preservada.")

    def test_migracao_corrige_seed_espen_antigo_sem_sobrescrever_edicao(self):
        dm = next(x for x in mdb.listar_caracteristicas_nutricionais(self.db) if x["codigo"] == "dm")
        conn = mdb.conectar(self.db)
        try:
            conn.execute(
                """UPDATE Mapa_Caracteristicas_Faixas SET kcal_min=NULL,kcal_max=NULL
                   WHERE id_caracteristica=? AND idade_min_anos=65 AND idade_max_anos=120""",
                (dm["id_caracteristica"],),
            )
            conn.execute("DELETE FROM Mapa_Config WHERE chave='migracao_caracteristicas_espen_kcal_v1'")
            conn.commit()
        finally:
            conn.close()

        mdb.inicializar(self.db)
        faixa = next(
            x for x in mdb.listar_faixas_caracteristica(self.db, dm["id_caracteristica"])
            if x["idade_min_anos"] == 65
        )
        self.assertEqual((faixa["kcal_min"], faixa["kcal_max"]), (30, 30))

        conn = mdb.conectar(self.db)
        try:
            conn.execute(
                """UPDATE Mapa_Caracteristicas_Faixas SET kcal_min=25,kcal_max=28
                   WHERE id_caracteristica=? AND idade_min_anos=65 AND idade_max_anos=120""",
                (dm["id_caracteristica"],),
            )
            conn.commit()
        finally:
            conn.close()
        mdb.inicializar(self.db)
        faixa = next(
            x for x in mdb.listar_faixas_caracteristica(self.db, dm["id_caracteristica"])
            if x["idade_min_anos"] == 65
        )
        self.assertEqual((faixa["kcal_min"], faixa["kcal_max"]), (25, 28))

    def test_dm_sem_subtipo_nao_aplica_recomendacao_especifica(self):
        recomendacao = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 42, "dm": 1}
        )[0]
        self.assertIsNone(recomendacao["faixa_etaria"])
        self.assertEqual(recomendacao["valores"], {})
        self.assertIn("Selecione o subtipo de diabetes", recomendacao["mensagem"])
        self.assertIsNone(recomendacao["citacao"])

    def test_dm_mostra_faixa_adulta_sbd_com_renal_preservada(self):
        recomendacao = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 42, "dm": 1, "tipo_dm": "tipo2"}
        )[0]
        self.assertEqual(recomendacao["sigla"], "DM")
        self.assertEqual(recomendacao["valores"]["Proteína"], "1–1.5 g/kg/dia")
        self.assertIn("Distribuir carboidratos ao longo do dia", recomendacao["mensagem"])
        self.assertNotIn("Orientação geral:", recomendacao["mensagem"])
        self.assertNotIn("Orientação da faixa etária:", recomendacao["mensagem"])
        self.assertIn("(SBD, 2026)", recomendacao["citacao"])
        self.assertNotIn("Energia", recomendacao["valores"])
        self.assertNotIn("Carboidratos", recomendacao["valores"])

    def test_dm_gestacional_tem_recomendacao_e_referencia_especificas(self):
        recomendacao = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 29, "dm": 1, "tipo_dm": "gestacional"}
        )[0]
        self.assertEqual(recomendacao["sigla"], "DMG")
        self.assertEqual(recomendacao["faixa_etaria"], "Gestação")
        self.assertIn("175 g", recomendacao["mensagem"])
        self.assertIn("71 g", recomendacao["mensagem"])
        self.assertIn("28 g", recomendacao["mensagem"])
        self.assertIn("ADA, 2027", recomendacao["citacao"])
        self.assertIn("10.2337/dc27-S015", recomendacao["referencia_abnt"])

    def test_faixa_etaria_usa_anos_completos_e_nao_avanca_por_meses(self):
        adolescente_dm2 = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 17, "idade_meses": 11, "dm": 1, "tipo_dm": "tipo2"}
        )[0]
        adulto_dm2 = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 59, "idade_meses": 11, "dm": 1, "tipo_dm": "tipo2"}
        )[0]
        self.assertIsNone(adolescente_dm2["faixa_etaria"])
        self.assertEqual(adulto_dm2["faixa_etaria"], "18–59 anos")

    def test_dm2_pediatrico_nao_recebe_recomendacao_adulta_por_idade_em_meses(self):
        recomendacao = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_meses": 30, "dm": 1, "tipo_dm": "tipo2"}
        )[0]
        self.assertIsNone(recomendacao["faixa_etaria"])
        self.assertIn("não extrapolar valores de adultos", recomendacao["mensagem"])
        self.assertEqual(recomendacao["valores"], {})

    def test_dm1_usa_recomendacao_especifica_sem_meta_fixa_nao_sustentada(self):
        recomendacao = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 12, "dm": 1, "tipo_dm": "tipo1"}
        )[0]
        self.assertEqual(recomendacao["sigla"], "DM1")
        self.assertEqual(recomendacao["valores"], {})
        self.assertIn("Individualizar carboidratos", recomendacao["mensagem"])
        self.assertIn("insulinoterapia", recomendacao["mensagem"])
        self.assertIn("tipo 1", recomendacao["referencia_abnt"].lower())

    def test_dm_e_drc_juntas_nao_exibem_faixa_proteica_geral_de_dm(self):
        recomendacoes = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 42, "dm": 1, "tipo_dm": "tipo2", "drc": 1}
        )
        por_sigla = {item["sigla"]: item for item in recomendacoes}
        self.assertNotIn("Proteína", por_sigla["DM"]["valores"])
        self.assertIn("faixa geral de proteína", por_sigla["DM"]["mensagem"])
        self.assertNotIn("Proteína", por_sigla["DRC"]["valores"])
        self.assertIn("Individualizar energia e proteína", por_sigla["DRC"]["mensagem"])
        self.assertNotIn("Orientação geral:", por_sigla["DRC"]["mensagem"])

    def test_indicadores_renais_automaticos_derivam_nrs_e_pp_sem_diagnosticar(self):
        registro = {
            "drc": 1, "idade_anos": 70, "pp_cm": 30.0,
            "nrs2002_json": {
                "completo": True, "escore": 3, "grau": "risco",
                "rotulo": "3 pontos — Risco nutricional",
            },
            "avaliacao_json": {"dados": {"edema": "Ausente"}},
        }
        indicadores = ev.indicadores_renais_automaticos(registro)
        self.assertTrue(indicadores["risco_desnutricao"])
        self.assertTrue(indicadores["indicador_baixa_massa_muscular"])
        self.assertIsNone(indicadores["fragilidade_sarcopenia"])
        self.assertIsNone(indicadores["catabolismo"])
        texto = " ".join(indicadores["mensagens"])
        self.assertIn("NRS-2002 positiva", texto)
        self.assertIn("não confirma sarcopenia", texto)
        self.assertIn("Catabolismo: não inferido", texto)

    def test_edema_impede_classificar_pp_como_sinal_de_baixa_massa_muscular(self):
        registro = {
            "drc": 1, "idade_anos": 70, "pp_cm": 29.0,
            "nrs2002_json": {"completo": False},
            "avaliacao_json": {"dados": {"edema": "Membros inferiores"}},
        }
        indicadores = ev.indicadores_renais_automaticos(registro)
        self.assertIsNone(indicadores["indicador_baixa_massa_muscular"])
        self.assertIn("não interpretado", " ".join(indicadores["mensagens"]))

    def test_indicador_de_baixa_massa_muscular_impede_restricao_proteica_renal_automatica(self):
        resultado = ev.avaliar_contexto_renal(
            {
                "referencia": "KDIGO 2024", "condicao_renal": "DRC",
                "drc_confirmada": True, "modalidade_tratamento": "conservador",
                "dialise": "nao", "tfge": 25, "estabilidade_metabolica": "estavel",
                "indicador_baixa_massa_muscular": True,
            },
            peso_kg=60, idade_anos=70,
        )
        self.assertIsNone(resultado["recomendacao_proteica"]["g_kg_dia"])
        self.assertTrue(resultado["indicador_baixa_massa_muscular"])
        self.assertIn("não confirma sarcopenia", resultado["recomendacao_proteica"]["texto"])

    def test_drc_sem_modalidade_informada_avisa_para_nao_presumir_tratamento(self):
        recomendacoes = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 42, "drc": 1, "modalidade_drc": "nao_informada"}
        )
        drc = next(item for item in recomendacoes if item["sigla"] == "DRC")
        self.assertIn("Individualizar energia e proteína", drc["mensagem"])

    def test_remover_todas_as_faixas_personalizadas_nao_dispara_novo_seed(self):

        has = next(x for x in mdb.listar_caracteristicas_nutricionais(self.db) if x["sigla"] == "HAS")
        mdb.salvar_caracteristica_nutricional(
            self.db, {**has, "legenda": has["legenda"]}, []
        )
        self.assertEqual(mdb.listar_faixas_caracteristica(self.db, has["id_caracteristica"]), [])
        mdb.inicializar(self.db)
        self.assertEqual(mdb.listar_faixas_caracteristica(self.db, has["id_caracteristica"]), [])

    def test_dm_entre_60_e_64_nao_recebe_macro_geriatrico_extrapolado(self):
        recomendacao = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 62, "dm": 1, "tipo_dm": "tipo2"}
        )[0]
        self.assertEqual(recomendacao["faixa_etaria"], "60–64 anos")
        self.assertNotIn("Energia", recomendacao["valores"])
        self.assertNotIn("Proteína", recomendacao["valores"])
        self.assertIn("SBD", recomendacao["citacao"])

    def test_dm_a_partir_de_65_mostra_guia_espen_geriatria_com_ressalvas(self):
        recomendacao = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 72, "dm": 1, "tipo_dm": "tipo2"}
        )[0]
        self.assertEqual(recomendacao["faixa_etaria"], "65–120 anos")
        self.assertEqual(recomendacao["valores"]["Energia"], "30 kcal/kg/dia")
        self.assertEqual(recomendacao["valores"]["Proteína"], "≥ 1 g/kg/dia")
        self.assertIn("não é uma meta específica do diabetes", recomendacao["mensagem"])
        self.assertIn("ESPEN", recomendacao["citacao"])

    def test_dm_geriatrico_com_drc_oculta_proteina_geral_e_mantem_energia_guia(self):
        recomendacoes = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 72, "dm": 1, "tipo_dm": "tipo2", "drc": 1}
        )
        dm = next(item for item in recomendacoes if item["sigla"] == "DM")
        self.assertEqual(dm["valores"]["Energia"], "30 kcal/kg/dia")
        self.assertNotIn("Proteína", dm["valores"])
        self.assertIn("avaliação renal específica", dm["mensagem"])

    def test_lax_sem_faixa_numerica_mantem_legenda_geral_na_evolucao(self):
        recomendacao = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 40, "laxativa": 1}
        )[0]
        self.assertIsNone(recomendacao["faixa_etaria"])
        self.assertIn("Orientação geral:", recomendacao["mensagem"])
        self.assertIn("fibras e líquidos", recomendacao["mensagem"])

    def test_has_tem_legendagem_de_sodio_sem_criar_macro_por_kg(self):
        recomendacao = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 52, "has": 1}
        )[0]
        self.assertEqual(recomendacao["valores"], {})
        self.assertIn("2 g/dia", recomendacao["mensagem"])
        self.assertIn("DASH", recomendacao["mensagem"])
        self.assertTrue(recomendacao["referencia_url"].startswith("https://"))

    def test_itu_nao_inventa_macro_e_delimita_hidratacao_para_prevencao(self):
        recomendacao = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 35, "itu": 1}
        )[0]
        self.assertEqual(recomendacao["sigla"], "ITU")
        self.assertEqual(recomendacao["valores"], {})
        self.assertIn("recorrência", recomendacao["mensagem"])
        self.assertIn("pré-menopáusicas", recomendacao["mensagem"])
        self.assertIn("ESPEN", recomendacao["mensagem"])
        self.assertIn("EAU", recomendacao["citacao"])

    def test_caracteristica_personalizada_seleciona_faixa_etaria_correspondente(self):
        faixas = [
            self._faixa(
                0, 17, "(GUIA, 2026)", "Orientação pediátrica.",
                kcal_min=80, kcal_max=100, kcal_unidade="kcal/kg/dia",
            ),
            self._faixa(
                18, 120, "(GUIA, 2026)", "Orientação para adultos.",
                proteina_min=1.0, proteina_max=1.2, proteina_unidade="g/kg/dia",
            ),
        ]
        id_carac = mdb.salvar_caracteristica_nutricional(
            self.db,
            {"codigo": "celiaca", "sigla": "CEL", "nome": "Doença celíaca",
             "legenda": "Avaliar tolerância, ingestão e adesão à dieta."},
            faixas,
        )
        crianca = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 14, "idade_meses": 6, "caracteristicas_json": '["celiaca"]'}
        )[0]
        adulto = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 35, "caracteristicas_json": '["celiaca"]'}
        )[0]
        self.assertEqual(crianca["faixa_etaria"], "0–17 anos")
        self.assertEqual(crianca["valores"]["Energia"], "80–100 kcal/kg/dia")
        self.assertEqual(adulto["faixa_etaria"], "18–120 anos")
        self.assertEqual(adulto["valores"]["Proteína"], "1–1.2 g/kg/dia")
        self.assertEqual(mdb.listar_faixas_caracteristica(self.db, id_carac).__len__(), 2)

    def test_edicao_de_caracteristica_personalizada_preserva_codigo_e_permite_alterar_sigla(self):
        dados = {"codigo": "intolerancia", "sigla": "INT", "nome": "Intolerância alimentar",
                 "legenda": "Personalizar conforme causa e tolerância."}
        faixa = self._faixa(0, 120, "(REF, 2026)", "Orientação individualizada.")
        ident = mdb.salvar_caracteristica_nutricional(self.db, dados, [faixa])
        with self.assertRaisesRegex(ValueError, "código interno não pode ser alterado"):
            mdb.salvar_caracteristica_nutricional(
                self.db,
                {"id_caracteristica": ident, "codigo": "intolerancia_a", "sigla": "ITA",
                 "nome": "Intolerância alimentar", "legenda": "Legenda atualizada."},
                [faixa],
            )
        mdb.salvar_caracteristica_nutricional(
            self.db,
            {"id_caracteristica": ident, "codigo": "intolerancia", "sigla": "ITA",
             "nome": "Intolerância alimentar", "legenda": "Legenda atualizada."},
            [faixa],
        )
        por_codigo = {x["codigo"]: x for x in mdb.listar_caracteristicas_nutricionais(self.db)}
        self.assertEqual(por_codigo["intolerancia"]["sigla"], "ITA")
        self.assertEqual(por_codigo["intolerancia"]["legenda"], "Legenda atualizada.")

    def test_nao_permite_renomear_codigo_de_caracteristica_legada(self):
        dm = next(x for x in mdb.listar_caracteristicas_nutricionais(self.db) if x["sigla"] == "DM")
        with self.assertRaisesRegex(ValueError, "não pode ser alterado"):
            mdb.salvar_caracteristica_nutricional(
                self.db,
                {**dm, "codigo": "diabetes_novo"},
                mdb.listar_faixas_caracteristica(self.db, dm["id_caracteristica"]),
            )

    def test_rejeita_sobreposicao_entre_faixas_etarias(self):
        faixas = [
            self._faixa(0, 18, "(A, 2026)", "Faixa A."),
            self._faixa(18, 120, "(B, 2026)", "Faixa B."),
        ]
        with self.assertRaisesRegex(ValueError, "se sobrepõem"):
            mdb.salvar_caracteristica_nutricional(
                self.db,
                {"codigo": "sobreposta", "sigla": "SOB", "nome": "Faixas sobrepostas",
                 "legenda": "Teste."},
                faixas,
            )

    def test_rejeita_faixa_sem_fonte_e_valor_minimo_maior_que_maximo(self):
        incompleta = self._faixa(18, 65, "", "Sem citação.")
        with self.assertRaisesRegex(ValueError, "citação curta"):
            mdb.salvar_caracteristica_nutricional(
                self.db, {"codigo": "semfonte", "sigla": "SF", "nome": "Sem fonte",
                          "legenda": "Teste."}, [incompleta]
            )
        invertida = self._faixa(18, 65, "(REF, 2026)", "Valores inválidos.",
                                kcal_min=30, kcal_max=20)
        with self.assertRaisesRegex(ValueError, "mínimo"):
            mdb.salvar_caracteristica_nutricional(
                self.db, {"codigo": "valorinvertido", "sigla": "VI", "nome": "Valor invertido",
                          "legenda": "Teste."}, [invertida]
            )

    def test_referencias_do_catalogo_entram_no_acervo_bibliografico(self):
        refs = mdb.listar_referencias_caracteristicas(self.db)
        texto = " ".join(f"{x['referencia']} {x['uso']} {x['url']}" for x in refs)
        self.assertIn("KDIGO", texto)
        self.assertIn("SOCIEDADE BRASILEIRA DE DIABETES", texto)
        self.assertIn("EAU", texto)
        self.assertIn("ESPEN", texto)
        self.assertIn("https://", texto)

    def test_novo_registro_tem_itu_desmarcada_e_lista_personalizada_vazia(self):
        setor = mdb.criar_setor(self.db, "Setor de integração")
        leito = mdb.criar_leito(self.db, setor, "I01")
        mdb.salvar_registro(self.db, {
            "data": "2026-12-13", "id_leito": leito,
            "nome_paciente": "Paciente Fictício",
        })
        registro = mdb.obter_registro(self.db, "2026-12-13", leito)
        self.assertEqual(registro["itu"], 0)
        self.assertEqual(registro["caracteristicas_json"], "[]")

    def test_atualizacao_vinda_de_mobile_antigo_preserva_itu_e_caracteristicas_customizadas(self):
        setor = mdb.criar_setor(self.db, "Setor de integração")
        leito = mdb.criar_leito(self.db, setor, "I02")
        mdb.salvar_registro(self.db, {
            "data": "2026-12-13", "id_leito": leito,
            "nome_paciente": "Paciente Fictício", "itu": 1,
            "caracteristicas_json": '["celiaca"]',
            "dm": 1, "tipo_dm": "tipo2", "drc": 1,
            "modalidade_drc": "hemodialise",
            "meta_kcal_fator": 1.35, "meta_kcal_percentual_gordura": 22,
        })
        # Payload legado não traz os campos criados na versão atual.
        mdb.salvar_registro(self.db, {
            "data": "2026-12-13", "id_leito": leito,
            "nome_paciente": "Paciente Fictício", "dm": 1,
        })
        registro = mdb.obter_registro(self.db, "2026-12-13", leito)
        self.assertEqual(registro["itu"], 1)
        self.assertEqual(registro["caracteristicas_json"], '["celiaca"]')
        self.assertEqual(registro["tipo_dm"], "tipo2")
        self.assertEqual(registro["modalidade_drc"], "hemodialise")
        self.assertEqual(registro["meta_kcal_fator"], 1.35)
        self.assertEqual(registro["meta_kcal_percentual_gordura"], 22)

    def test_exportacao_reconhece_itu_como_caracteristica_marcada(self):
        marcada = mapa_export._caracteristicas_marcadas({"itu": 1})
        self.assertEqual(marcada["carac_itu"], "X")

    def test_evolucao_do_mapa_exibe_sigla_itu_e_citacao(self):
        reg = {
            "nome_paciente": "Paciente Fictício",
            "data": "2026-12-13",
            "idade_anos": 35,
            "peso_kg": 70, "peso_origem": "A",
            "altura_cm": 170, "altura_origem": "A",
            "itu": 1,
        }
        recomendacoes = mdb.recomendacoes_caracteristicas(self.db, reg)
        texto = ev.gerar_evolucao_mapa(
            reg, data_iso="2026-12-13",
            caracteristicas_recomendacoes=recomendacoes,
        )
        self.assertIn("ITU", texto)
        self.assertIn("Infecção do trato urinário", texto)
        self.assertIn("EAU", texto)

    def test_pep_posiciona_avaliacao_renal_depois_das_caracteristicas_sem_controles_repetidos(self):
        raiz = Path(__file__).resolve().parents[1]
        codigo = (raiz / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        caracteristicas = codigo.index("q_caracteristicas =")
        renal = codigo.index('q_renal = self._secao')
        observacoes = codigo.index('Etapa 7 — Observações da Nutrição')
        self.assertLess(caracteristicas, renal)
        self.assertLess(renal, observacoes)
        self.assertIn('if self.reg.get("drc"):', codigo[renal - 80:renal])
        self.assertIn("DRC: marcada no Mapa", codigo)
        self.assertIn("Lesão renal aguda (LRA) associada?", codigo)
        self.assertIn("G3a 45–59", codigo)
        self.assertIn("Exames complementares para estimar a função renal", codigo)
        self.assertIn('self.reg.get("modalidade_drc")', codigo)
        self.assertNotIn("cb_dialise", codigo)
        self.assertNotIn("cb_catabolismo", codigo)
        self.assertNotIn("cb_risco_desnutricao", codigo)
        self.assertNotIn("cb_sarcopenia", codigo)
        self.assertIn('"modalidade_tratamento": modalidade', codigo)
        self.assertIn('"condicao_renal": "DRC + LRA" if self.cb_lra_associada.get() == "Sim" else "DRC"', codigo)

    def test_editor_e_exibido_em_configuracoes_e_empacotado(self):
        raiz = Path(__file__).resolve().parents[1]
        config = (raiz / "configuracoes_ui.py").read_text(encoding="utf-8")
        spec = (raiz / "packaging" / "desktop" / "app_clinica.spec").read_text(encoding="utf-8")
        ui = (raiz / "caracteristicas_nutricionais_ui.py").read_text(encoding="utf-8")
        self.assertIn("def _caracteristicas_nutricionais", config)
        self.assertIn("JanelaCaracteristicasNutricionais", config)
        self.assertIn("'caracteristicas_nutricionais_ui'", spec)
        for field in ("Citação curta", "Referência completa em ABNT", "Link da referência",
                      "Idade mínima (anos)", "Idade máxima (anos)", "Carboidratos"):
            self.assertIn(field, ui)

    def test_migracao_aditiva_cria_campos_itu_sem_apagar_registros_anteriores(self):
        setor = mdb.criar_setor(self.db, "Setor de migração")
        mdb.criar_leitos_sequencia(self.db, setor, "M", 1, 1)
        leito = mdb.listar_leitos(self.db, setor)[0]
        mdb.salvar_registro(self.db, {
            "data": "2026-12-12",
            "id_leito": leito["id_leito"],
            "nome_paciente": "Paciente Legado",
            "dm": 1,
            "suplementos": [],
        })
        conn = mdb.conectar(self.db)
        try:
            conn.execute("ALTER TABLE Mapa_Registros DROP COLUMN itu")
            conn.execute("ALTER TABLE Mapa_Registros DROP COLUMN caracteristicas_json")
            conn.commit()
        finally:
            conn.close()

        mdb.inicializar(self.db)
        conn = mdb.conectar(self.db)
        try:
            colunas = {row["name"] for row in conn.execute("PRAGMA table_info(Mapa_Registros)")}
        finally:
            conn.close()
        self.assertIn("itu", colunas)
        self.assertIn("caracteristicas_json", colunas)
        salvo = mdb.obter_registro(self.db, "2026-12-12", leito["id_leito"])
        self.assertEqual(salvo["nome_paciente"], "Paciente Legado")
        self.assertEqual(salvo["dm"], 1)
        self.assertEqual(salvo["itu"], 0)
        self.assertEqual(json.loads(salvo["caracteristicas_json"]), [])

    def test_recomendacao_itu_adulta_identifica_eau_2026_e_nao_prescreve_macros(self):
        recomendacao = mdb.recomendacoes_caracteristicas(
            self.db, {"idade_anos": 35, "itu": 1}
        )[0]
        self.assertEqual(recomendacao["valores"], {})
        self.assertIn("(EAU, 2026; ESPEN, 2021)", recomendacao["citacao"])
        self.assertIn("cistite recorrente", recomendacao["mensagem"])
        self.assertIn("Não é tratamento da ITU aguda", recomendacao["mensagem"])

    def test_estagio_renal_manual_nao_e_apagado_quando_tfge_nao_foi_informada(self):
        raiz = Path(__file__).resolve().parents[1]
        pep = (raiz / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        metodo = pep.split("    def _atualizar_estagio_tfge(self):", 1)[1].split(
            "    def _avaliar_renal(self):", 1
        )[0]
        self.assertIn("valor_tfge = self.e_tfge.get().strip()", metodo)
        self.assertIn("if not valor_tfge:", metodo)
        self.assertIn("_estagio_renal_derivado_da_tfge", metodo)
        self.assertIn("return", metodo)


if __name__ == "__main__":
    unittest.main()
