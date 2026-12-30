import unittest

import evolucao_nutricional as ev
import avaliacao_nutri as avaliacao


class TestEvolucaoNutricional(unittest.TestCase):
    def test_idade_considera_aniversario(self):
        self.assertEqual(ev.idade_em_anos("26/11/1954", "25/11/2026"), 71)
        self.assertEqual(ev.idade_em_anos("25/11/1954", "25/11/2026"), 72)

    def test_metas_e_adequacao(self):
        metas = ev.calcular_metas(62, 30, 1.2)
        self.assertEqual(metas["kcal_dia"], 1860)
        self.assertAlmostEqual(metas["proteina_g_dia"], 74.4)
        adeq = ev.calcular_adequacao(1620, 68, 1860, 74.4)
        self.assertAlmostEqual(adeq["adequacao_kcal_pct"], 87.09677, places=4)
        self.assertAlmostEqual(adeq["adequacao_proteina_pct"], 91.3978, places=3)

    def test_tne_prioriza_vomito_ou_diarreia(self):
        self.assertEqual(ev.classificar_tne(["retrolimentação"]), ("Regular", ["retrolimentação"]))
        self.assertEqual(ev.classificar_tne(["retrolimentação", "vômitos"]), ("Ruim", ["vômitos", "retrolimentação"]))
        self.assertEqual(ev.classificar_tne([]), ("Ótima", []))

    def test_validar_progressao_oral(self):
        self.assertEqual(ev.validar_progressao_oral(["70", "100", "130", "160", "200"]),
                         [70, 100, 130, 160, 200])
        self.assertEqual(ev.validar_progressao_oral((70, 100, 130, 160, 200)),
                         [70, 100, 130, 160, 200])
        for etapas in ([70, 100, 130, 160], [70, 100, 100, 160, 200],
                       [70, 100, 130, 160, 0], [70, 100, 130, 160, 200.5],
                       [70, "inválido", 130, 160, 200]):
            with self.subTest(etapas=etapas):
                with self.assertRaises(ValueError):
                    ev.validar_progressao_oral(etapas)

    def test_tno_percentuais(self):
        self.assertEqual(ev.TNO_PERCENTUAIS["Regular"], 75)
        self.assertEqual(ev.TNO_PERCENTUAIS["Ótima"], 100)

    def test_volume_e_progressao_sem_ultrapassar_meta(self):
        meta = ev.volume_meta_enteral(1800, 1.5)
        self.assertEqual(meta, 1200)
        plano = ev.planejar_progressao_enteral(900, meta, 35, dias_alvo=4)
        self.assertEqual([p["volume_total_ml"] for p in plano["passos"]], [935, 970, 1005, 1040])
        self.assertFalse(plano["atinge_meta_no_prazo"])
        plano = ev.planejar_progressao_enteral(1095, meta, 35, dias_alvo=4)
        self.assertEqual(plano["passos"][-1]["volume_total_ml"], 1200)
        self.assertTrue(plano["atinge_meta_no_prazo"])

    def test_planejamento_administracao_enteral_calcula_bomba_e_gravidade(self):
        bomba = ev.planejar_administracao_enteral(1200, 150, 12, usa_bomba=True)
        self.assertEqual(bomba["velocidade_bomba_ml_h"], 100)
        self.assertEqual(bomba["energia_total_kcal"], 1800)
        self.assertEqual(bomba["energia_kcal_h"], 150)
        self.assertNotIn("gotejamento_gotas_min", bomba)
        gravidade = ev.planejar_administracao_enteral(1200, 150, 12, fator_gotas_ml=20)
        self.assertEqual(gravidade["taxa_ml_h"], 100)
        self.assertEqual(gravidade["gotejamento_gotas_min"], 33.3)
        with self.assertRaises(ValueError):
            ev.planejar_administracao_enteral(1200, 150, 0)

    def test_estimativa_bomba_nao_e_prescricao(self):
        self.assertEqual(ev.estimar_tempo_bomba(300), 30)

    def test_antropometria_nao_mostra_auxiliares_quando_aferidos(self):
        texto = ev.formatar_antropometria({
            "data": "25/11/2026", "idade_anos": 72, "altura_m": 1.65, "altura_origem": "A",
            "peso_kg": 62, "peso_origem": "A", "aj_cm": 52, "pp_cm": 32, "pb_cm": 24,
            "imc_class": "Eutrofia"})
        self.assertIn("Antropometria 25/11/2026:", texto)
        self.assertNotIn("AJ:", texto)
        self.assertIn("ALT: 1,65 m (Aferida)", texto)

    def test_estimativas_exibem_medidas_auxiliares(self):
        texto = ev.formatar_antropometria({
            "data": "25/11/2026", "idade_anos": 72, "altura_m": 1.65, "altura_origem": "E",
            "peso_kg": 62, "peso_origem": "E", "aj_cm": 52, "pp_cm": 32, "pb_cm": 24,
            "imc_class": "Eutrofia"})
        self.assertIn("AJ: 52 cm", texto)
        self.assertIn("PP: 32 cm", texto)
        self.assertIn("PB: 24 cm", texto)

    def test_adequacao_ausente_para_via_oral(self):
        dados = {"antropometria": {"idade_anos": 30, "altura_m": 1.7, "altura_origem": "A",
                 "peso_kg": 70, "peso_origem": "A"}, "via": "Oral",
                 "metas": ev.calcular_metas(70, 25, 1.0),
                 "oferta": {"kcal_dia": 1000, "proteina_g_dia": 40}}
        self.assertNotIn("Adequação da meta", ev.gerar_evolucao(dados))

    def test_evolucao_registra_meta_hidrica_com_fator_e_peso_corrigido(self):
        dados = {
            "antropometria": {
                "idade_anos": 45, "altura_m": 1.70, "altura_origem": "A",
                "peso_kg": 62, "peso_origem": "A",
            },
            "metas": ev.calcular_metas(62, 30, 1.2),
            "meta_hidrica": {
                "metodo": "35 mL/kg/dia — adulto",
                "fator_ml_kg": 35,
                "peso_considerado_kg": 62,
                "meta_ml_dia": 2170,
                "referencia": "Referência institucional.",
            },
            "meta_hidrica_ml_dia": 2170,
            "via": "Oral",
        }
        texto = ev.gerar_evolucao(dados)
        self.assertIn("**Meta hídrica:** 2.170 mL/dia", texto)
        self.assertIn("35 mL/kg/dia × 62 kg de peso nutricional corrigido", texto)
        self.assertIn("**Referência da meta hídrica:** Referência institucional.", texto)

    def test_evolucao_registra_meta_hidrica_drc_por_metodo_e_sem_fator_ml_kg(self):
        dados = {
            "antropometria": {
                "idade_anos": 65, "altura_m": 1.65, "altura_origem": "A",
                "peso_kg": 60, "peso_origem": "A",
            },
            "meta_hidrica": {
                "metodo": "DRC — 500 mL + diurese de 24 h",
                "fator_ml_kg": None,
                "diurese_24h_ml": 300,
                "meta_ml_dia": 800,
                "drc": True,
            },
            "meta_hidrica_ml_dia": 800,
            "via": "Oral",
        }
        texto = ev.gerar_evolucao(dados)
        self.assertIn("**Meta hídrica:** 800 mL/dia", texto)
        self.assertIn("DRC — 500 mL + diurese de 24 h", texto)
        self.assertNotIn("mL/kg/dia ×", texto)

    def test_rejeita_parametros_invalidos(self):
        with self.assertRaises(ValueError):
            ev.calcular_metas(0, 30, 1.2)
        with self.assertRaises(ValueError):
            ev.classificar_tne(["desconhecido"])
        with self.assertRaises(ValueError):
            ev.planejar_progressao_enteral(1200, 1000, 30)


    def test_correcao_de_peso_reutiliza_protocolo_antropometrico_existente(self):
        r = avaliacao.calcular({
            "peso": 70, "altura": 165, "idade": 72, "sexo": "F", "cor": "Branca",
            "edema": "Ausente", "ascite": "Moderada (6 kg)", "amputacoes": {"Pé": 1},
        })
        self.assertAlmostEqual(r["fluidos"], 6)
        self.assertAlmostEqual(r["amput_pct"], 1.5)
        self.assertAlmostEqual(r["ajustado"], (70 - 6) / (1 - 0.015), places=5)
        self.assertTrue(r["ajustou"])
        invalido = avaliacao.calcular({
            "peso": 5, "altura": 165, "idade": 72, "sexo": "F", "cor": "Branca",
            "edema": "Ausente", "ascite": "Grave (14 kg)", "amputacoes": {},
        })
        self.assertIsNone(invalido["ajustado"])
        self.assertTrue(any("iguais ou maiores" in aviso for aviso in invalido["avisos"]))

    def test_oferta_enteral_calcula_energia_e_proteina_da_ficha(self):
        r = ev.calcular_oferta_enteral(180, 6, 150, 7.5)
        self.assertEqual(r["volume_total_ml"], 1080)
        self.assertEqual(r["kcal_dia"], 1620)
        self.assertEqual(r["proteina_g_dia"], 81)

    def test_progressao_por_refeicao_exige_incremento_expresso_sem_padrao_de_10ml(self):
        volumes = {"almoco": 100, "jantar": 100}
        sem_incremento = ev.planejar_progressao_enteral_percentual(
            volumes, 600, habilitada=True, autorizada=True
        )
        self.assertFalse(sem_incremento["ativa"])
        self.assertIn("incremento por refeição não informado", sem_incremento["motivo"])
        explicito = ev.planejar_progressao_enteral_percentual(
            volumes, 600, 15, habilitada=True, autorizada=True
        )
        self.assertTrue(explicito["ativa"])
        self.assertEqual(explicito["passos"][0]["incremento_ml"], 15)

    def test_planejamento_diario_sem_incremento_expresso_nao_gera_progressao(self):
        plano = ev.planejar_progressao_enteral(
            900, 1200, habilitada=True, autorizada=True, dias_alvo=4
        )
        self.assertFalse(plano["ativa"])
        self.assertIn("incremento diário não informado", plano["motivo"])
        self.assertEqual(plano["passos"], [])
        plano_explicito = ev.planejar_progressao_enteral(
            900, 1200, 25, habilitada=True, autorizada=True, dias_alvo=4
        )
        self.assertTrue(plano_explicito["ativa"])
        self.assertEqual(plano_explicito["passos"][0]["incremento_ml"], 25)

    def test_progressao_diaria_respeita_autorizacao_tolerancia_e_volume_maximo(self):
        sem_autorizacao = ev.planejar_progressao_enteral(900, 1200, 35, autorizada=False)
        self.assertFalse(sem_autorizacao["ativa"])
        self.assertIn("autorização", sem_autorizacao["motivo"])
        sem_tolerancia = ev.planejar_progressao_enteral(900, 1200, 35, tolerancia=False)
        self.assertFalse(sem_tolerancia["ativa"])
        restricao = ev.planejar_progressao_enteral(900, 1200, 35, restricao=True)
        self.assertFalse(restricao["ativa"])
        plano = ev.planejar_progressao_enteral(900, 1200, 35, dias_alvo=4)
        self.assertEqual([p["volume_total_ml"] for p in plano["passos"]], [935, 970, 1005, 1040])
        self.assertEqual(plano["dias_estimados"], 9)
        self.assertFalse(plano["atinge_meta_no_prazo"])
        plano = ev.planejar_progressao_enteral(1095, 1200, 35, dias_alvo=4)
        self.assertEqual([p["volume_total_ml"] for p in plano["passos"]], [1130, 1165, 1200])
        self.assertTrue(plano["atinge_meta_no_prazo"])
        limite = ev.planejar_progressao_enteral(900, 1200, 35, maximo_diario_ml=1000)
        self.assertEqual(limite["passos"][-1]["volume_total_ml"], 1000)
        self.assertFalse(limite["atinge_meta_no_prazo"])

    def test_bomba_apenas_com_bomba(self):
        self.assertIsNone(ev.aviso_bomba(900, 1200, False))
        aviso = ev.aviso_bomba(900, 1200, True)
        self.assertEqual(aviso["volume_adicional_ml"], 300)
        self.assertEqual(aviso["horas_estimadas"], 30)
        self.assertIn("aproximadamente 30.0 horas", aviso["texto"])



    def test_evolucao_nao_repete_caracteristicas_na_dieta_oral(self):
        dados = {
            "antropometria": {
                "data": "13/12/2026", "idade_anos": 42,
                "peso_kg": 70, "peso_origem": "A",
                "altura_m": 1.70, "altura_origem": "A",
            },
            "via": "Oral",
            "dieta_oral": {"consistencia": "Pastosa", "caracteristicas": ["DM", "HAS", "DRC"]},
            "caracteristicas_nutricionais": [
                {"sigla": "DM", "nome": "Diabetes mellitus", "citacao": "(SBD, 2026)",
                 "mensagem": "Orientação para DM."},
                {"sigla": "HAS", "nome": "Hipertensão arterial", "citacao": "(SBC, 2025)",
                 "mensagem": "Orientação para HAS."},
            ],
        }
        texto = ev.gerar_evolucao(dados)
        self.assertIn("Recomendações nutricionais por condição clínica", texto)
        self.assertIn("HAS — Hipertensão arterial:", texto)
        self.assertNotIn("Características nutricionais e referências por idade", texto)
        self.assertIn("**Dieta oral ofertada:** Pastosa", texto)
        self.assertNotIn("**Dieta oral ofertada:** Pastosa, p. DM", texto)
        self.assertNotIn("**Dieta oral ofertada:** Pastosa, p. DM, HAS", texto)

    def test_estagio_renal_manual_sem_tfge_aparece_com_ressalva(self):
        renal = ev.avaliar_contexto_renal({
            "referencia": "KDIGO 2024", "drc_confirmada": True,
            "condicao_renal": "DRC", "tfge": None, "estagio": "G3a",
            "dialise": "nao", "estabilidade_metabolica": "estavel",
        }, idade_anos=65)
        self.assertIsNone(renal["estagio"])
        self.assertEqual(renal["estagio_informado"], "G3A")
        dados = {
            "antropometria": {
                "data": "27/11/2026", "idade_anos": 65,
                "peso_kg": 60, "peso_origem": "A",
                "altura_m": 1.70, "altura_origem": "A",
            },
            "avaliacao_renal": renal,
            "via": "Oral",
        }
        texto = ev.gerar_evolucao(dados)
        self.assertIn("estágio informado manualmente: G3A", texto)
        self.assertIn("pendente de confirmação pela TFGe", texto)
        self.assertIn("sem terapia dialítica registrada", texto)

    def test_idade_pediatrica_em_meses_nao_recebe_restricao_proteica_de_drc(self):
        renal = ev.avaliar_contexto_renal({
            "referencia": "KDOQI 2020", "drc_confirmada": True,
            "condicao_renal": "DRC", "tfge": 25, "dialise": "nao",
            "estabilidade_metabolica": "estavel",
        }, peso_kg=7, idade_meses=8)
        self.assertIsNone(renal["recomendacao_proteica"]["g_kg_dia"])
        self.assertIn("crianças/adolescentes", renal["recomendacao_proteica"]["texto"])

    def test_evolucao_renal_imprime_albuminuria_e_caracteristicas_clinicas_completas(self):
        renal = ev.avaliar_contexto_renal({
            "referencia": "KDIGO 2024", "drc_confirmada": True,
            "condicao_renal": "DRC", "tfge": 42, "albuminuria_mg_g": 80,
            "dialise": "hemodialise", "frequencia_dialise_semana": 3,
            "duracao_dialise_horas": 4, "inicio_dialise": "10/01/2025",
            "estabilidade_metabolica": "instavel", "catabolismo": True,
            "risco_desnutricao": False, "fragilidade_sarcopenia": True,
        }, peso_kg=60, idade_anos=65)
        texto = ev.gerar_evolucao({
            "antropometria": {"data": "13/12/2026", "idade_anos": 65,
                              "peso_kg": 60, "peso_origem": "A",
                              "altura_m": 1.70, "altura_origem": "A"},
            "via": "Oral", "avaliacao_renal": renal,
        })
        for esperado in (
            "albuminúria: 80 mg/g (A2)", "hemodiálise",
            "3 sessões/semana", "4 h/sessão", "início em 10/01/2025",
            "estabilidade metabólica: instável", "catabolismo: sim",
            "risco de desnutrição: não", "fragilidade/sarcopenia: sim",
        ):
            self.assertIn(esperado, texto)

    def test_evolucao_registra_avaliacao_renal_sem_substituir_meta_prescrita(self):
        renal = ev.avaliar_contexto_renal({
            "referencia": "KDIGO 2024", "drc_confirmada": True, "tfge": 42,
            "estagio": "G3b", "albuminuria_mg_g": 80,
            "dialise": "nao", "estabilidade_metabolica": "estavel"
        }, peso_kg=60, idade_anos=65)
        dados = {
            "antropometria": {"data": "27/11/2026", "idade_anos": 65, "peso_kg": 60,
                              "peso_origem": "A", "altura_m": 1.7, "altura_origem": "A"},
            "via": "Oral", "metas": ev.calcular_metas(60, 30, 1.2),
            "avaliacao_renal": renal
        }
        texto = ev.gerar_evolucao(dados)
        self.assertIn("Avaliação renal", texto)
        self.assertIn("KDIGO 2024", texto)
        self.assertIn("0,8 g/kg/dia", texto)
        self.assertIn("72 g", texto)
        self.assertIn("PTN/dia: 72 g", texto)

    def test_classificacao_imc_cita_fonte_conforme_faixa_etaria_e_criterio(self):
        base = {
            "antropometria": {"idade_anos": 45, "altura_m": 1.7, "altura_origem": "A",
                              "peso_kg": 70, "peso_origem": "A", "imc_class": "Eutrofia"},
            "via": "Oral",
        }
        adulto = ev.gerar_evolucao(base)
        self.assertIn("Eutrofia [1]", adulto)
        self.assertIn("[1] WORLD HEALTH ORGANIZATION. Obesity", adulto)

        idoso = dict(base)
        idoso["antropometria"] = dict(base["antropometria"], idade_anos=70, criterio_idoso="OPAS")
        texto_idoso = ev.gerar_evolucao(idoso)
        self.assertIn("Eutrofia [1]", texto_idoso)
        self.assertIn("[1] ORGANIZAÇÃO PAN-AMERICANA DA SAÚDE", texto_idoso)

        pediatrico = dict(base)
        pediatrico["antropometria"] = dict(base["antropometria"], idade_anos=8)
        texto_pediatrico = ev.gerar_evolucao(pediatrico)
        self.assertIn("Eutrofia [1]", texto_pediatrico)
        self.assertIn("[1] DE ONIS, Mercedes", texto_pediatrico)
        self.assertNotIn("WHO MULTICENTRE GROWTH REFERENCE STUDY GROUP", texto_pediatrico)

        adolescente = dict(base)
        adolescente["antropometria"] = dict(base["antropometria"], idade_anos=18)
        texto_adolescente = ev.gerar_evolucao(adolescente)
        self.assertIn("[1] DE ONIS, Mercedes", texto_adolescente)
        self.assertNotIn("WHO Technical Report Series 894", texto_adolescente)

        adulto_19 = dict(base)
        adulto_19["antropometria"] = dict(base["antropometria"], idade_anos=19)
        texto_adulto_19 = ev.gerar_evolucao(adulto_19)
        self.assertIn("[1] WORLD HEALTH ORGANIZATION. Obesity", texto_adulto_19)
        self.assertNotIn("DE ONIS, Mercedes", texto_adulto_19)

    def test_evolucao_individual_cita_nrs_e_glim_quando_informados(self):
        texto = ev.gerar_evolucao({
            "antropometria": {
                "idade_anos": 45, "altura_m": 1.7, "altura_origem": "A",
                "peso_kg": 70, "peso_origem": "A",
            },
            "via": "Oral",
            "nrs2002_classificacao": "Risco nutricional",
            "avaliacao_json": {"classe": "Desnutrição pelo GLIM"},
        })
        self.assertIn("**Triagem NRS-2002:** Risco nutricional [1]", texto)
        self.assertIn("Desnutrição pelo GLIM [2] [3]", texto)
        self.assertIn("[1] KONDRUP, Jens", texto)
        self.assertIn("[2] CEDERHOLM, Tommy", texto)
        self.assertIn("[3] JENSEN, Gordon L.", texto)

    def test_evolucao_cita_dri_e_referencia_renal_junto_as_afirmacoes(self):
        renal = ev.avaliar_contexto_renal({
            "referencia": "KDIGO 2024", "drc_confirmada": True, "tfge": 42,
            "estagio": "G3b", "dialise": "nao", "estabilidade_metabolica": "estavel",
        }, peso_kg=60, idade_anos=65)
        texto = ev.gerar_evolucao({
            "antropometria": {"idade_anos": 30, "altura_m": 1.7, "altura_origem": "A",
                              "peso_kg": 70, "peso_origem": "A"},
            "via": "Oral",
            "metas": {"kcal_dia": 2000, "kcal_kg": 28.6, "proteina_g_dia": 80,
                      "proteina_g_kg": 1.14, "metodo": "DRI 2023 (EER)"},
            "avaliacao_renal": renal,
        })
        self.assertIn("Método energético: DRI 2023 (EER). [1]", texto)
        self.assertIn("KDIGO 2024: aproximadamente 0,8 g/kg/dia em adultos com DRC G3–G5;", texto)
        self.assertIn("risco de progressão. [2]", texto)
        self.assertIn("[1] NATIONAL ACADEMIES OF SCIENCES", texto)
        self.assertIn("[2] KIDNEY DISEASE: IMPROVING GLOBAL OUTCOMES", texto)

    def test_classificacao_tfge_e_albuminuria_kdigo(self):
        self.assertEqual(ev.classificar_categoria_tfge(52), "G3a")
        self.assertEqual(ev.classificar_categoria_tfge(29), "G4")
        self.assertEqual(ev.classificar_albuminuria_mg_g(29.9), "A1")
        self.assertEqual(ev.classificar_albuminuria_mg_g(30), "A2")
        self.assertEqual(ev.classificar_albuminuria_mg_g(301), "A3")

    def test_kdigo_2024_nao_dialise_recomenda_08_sem_alterar_meta(self):
        r = ev.avaliar_contexto_renal({
            "referencia": "KDIGO 2024", "drc_confirmada": True, "tfge": 42,
            "dialise": "nao", "estabilidade_metabolica": "estavel"
        }, peso_kg=60, idade_anos=65)
        self.assertEqual(r["estagio"], "G3b")
        self.assertEqual(r["recomendacao_proteica"]["g_kg_dia"], 0.8)
        self.assertEqual(r["recomendacao_proteica"]["g_dia"], 48)

    def test_kdoqi_2020_separa_drc_sem_dialise_e_dialise(self):
        sem_dm = ev.avaliar_contexto_renal({
            "referencia": "KDOQI 2020", "drc_confirmada": True, "estagio": "G4", "tfge": 25,
            "dialise": "nao", "estabilidade_metabolica": "estavel"
        }, peso_kg=70, diabetes=False)
        com_dm = ev.avaliar_contexto_renal({
            "referencia": "KDOQI 2020", "drc_confirmada": True, "estagio": "G3a", "tfge": 50,
            "dialise": "nao", "estabilidade_metabolica": "estavel"
        }, peso_kg=70, diabetes=True)
        hd = ev.avaliar_contexto_renal({
            "referencia": "KDOQI 2020", "drc_confirmada": True, "estagio": "G5",
            "dialise": "hemodialise", "estabilidade_metabolica": "estavel",
            "frequencia_dialise_semana": 3, "duracao_dialise_horas": 4, "inicio_dialise": "01/10/2026"
        }, peso_kg=70)
        self.assertEqual(sem_dm["recomendacao_proteica"]["g_kg_dia"], "0,55–0,60")
        self.assertEqual(sem_dm["recomendacao_proteica"]["g_dia"], "38,5–42")
        self.assertEqual(com_dm["recomendacao_proteica"]["g_kg_dia"], "0,6–0,8")
        self.assertEqual(com_dm["recomendacao_proteica"]["g_dia"], "42–56")
        self.assertEqual(hd["recomendacao_proteica"]["g_kg_dia"], "1,0–1,2")
        self.assertEqual(hd["frequencia_dialise_semana"], 3)
        self.assertEqual(hd["duracao_dialise_horas"], 4)
        self.assertEqual(hd["inicio_dialise"], "01/10/2026")

    def test_instabilidade_catabolismo_e_crianca_bloqueiam_restricao_automatica(self):
        instavel = ev.avaliar_contexto_renal({
            "referencia": "KDOQI 2020", "drc_confirmada": True, "estagio": "G4",
            "dialise": "nao", "estabilidade_metabolica": "instavel"
        }, peso_kg=50)
        crianca = ev.avaliar_contexto_renal({
            "referencia": "KDIGO 2024", "drc_confirmada": True, "estagio": "G4",
            "dialise": "nao", "estabilidade_metabolica": "estavel"
        }, peso_kg=30, idade_anos=12)
        self.assertIsNone(instavel["recomendacao_proteica"]["g_kg_dia"])
        self.assertIsNone(crianca["recomendacao_proteica"]["g_kg_dia"])


    def test_estagio_manual_sem_tfge_nao_define_categoria_ou_meta(self):
        r = ev.avaliar_contexto_renal({
            "referencia": "KDIGO 2024", "drc_confirmada": True, "estagio": "G4",
            "dialise": "nao", "estabilidade_metabolica": "estavel"
        }, peso_kg=60)
        self.assertIsNone(r["estagio"])
        self.assertIsNone(r["recomendacao_proteica"]["g_kg_dia"])
        self.assertTrue(any("TFGe do laudo" in aviso for aviso in r["avisos"]))

    def test_lra_nao_usa_recomendacao_numerica_mesmo_com_confirmacao_legada(self):
        r = ev.avaliar_contexto_renal({
            "referencia": "KDOQI 2020", "condicao_renal": "LRA",
            # Simula payload antigo/contraditório que ainda envia confirmação de DRC.
            "drc_confirmada": True, "estagio": "G4", "tfge": 25,
            "dialise": "nao", "estabilidade_metabolica": "estavel"
        }, peso_kg=60)
        self.assertFalse(r["drc_confirmada"])
        self.assertIsNone(r["recomendacao_proteica"]["g_kg_dia"])
        self.assertIn("Lesão renal aguda", r["recomendacao_proteica"]["texto"])

    def test_drc_associada_a_lra_nao_aplica_referencia_estavel_de_drc(self):
        r = ev.avaliar_contexto_renal({
            "referencia": "KDOQI 2020", "condicao_renal": "DRC + LRA",
            "drc_confirmada": True, "estagio": "G4", "tfge": 25,
            "dialise": "nao", "estabilidade_metabolica": "estavel"
        }, peso_kg=60)
        self.assertIsNone(r["recomendacao_proteica"]["g_kg_dia"])
        self.assertIn("Lesão renal aguda", r["recomendacao_proteica"]["texto"])

    def test_condicao_renal_nao_definida_nao_herda_confirmacao_de_drc(self):
        resultado = ev.avaliar_contexto_renal({
            "referencia": "KDIGO 2024", "drc_confirmada": True,
            "condicao_renal": "NAO_DEFINIDA", "estagio": "G4", "tfge": 25,
            "dialise": "nao", "estabilidade_metabolica": "estavel",
        }, peso_kg=60)
        self.assertFalse(resultado["drc_confirmada"])
        self.assertIsNone(resultado["recomendacao_proteica"]["g_kg_dia"])

    def test_drc_sem_modalidade_informada_nao_presume_tratamento_conservador(self):
        resultado = ev.avaliar_contexto_renal({
            "referencia": "KDIGO 2024", "drc_confirmada": True,
            "condicao_renal": "DRC", "estagio": "G4", "tfge": 25,
            "dialise": "nao", "modalidade_tratamento": "nao_informada",
            "estabilidade_metabolica": "estavel",
        }, peso_kg=60)
        recomendacao = resultado["recomendacao_proteica"]
        self.assertIsNone(recomendacao["g_kg_dia"])
        self.assertIn("Modalidade de tratamento da DRC não informada", recomendacao["texto"])

    def test_drc_conservadora_e_hemodialise_usam_a_modalidade_selecionada(self):
        base = {
            "condicao_renal": "DRC", "drc_confirmada": True,
            "estagio": "G4", "tfge": 25, "estabilidade_metabolica": "estavel",
        }
        conservador = ev.avaliar_contexto_renal({
            **base, "referencia": "KDIGO 2024", "dialise": "nao",
            "modalidade_tratamento": "conservador",
        }, peso_kg=60)
        hemodialise = ev.avaliar_contexto_renal({
            **base, "referencia": "KDOQI 2020", "dialise": "hemodialise",
            "modalidade_tratamento": "hemodialise",
        }, peso_kg=60)
        peritoneal = ev.avaliar_contexto_renal({
            **base, "referencia": "KDOQI 2020", "dialise": "peritoneal",
            "modalidade_tratamento": "peritoneal",
        }, peso_kg=60)
        self.assertEqual(conservador["recomendacao_proteica"]["g_kg_dia"], 0.8)
        self.assertEqual(hemodialise["recomendacao_proteica"]["g_kg_dia"], "1,0–1,2")
        self.assertEqual(peritoneal["recomendacao_proteica"]["g_kg_dia"], "1,0–1,2")

    def test_tfge_nao_aceita_infinito(self):
        with self.assertRaises(ValueError):
            ev.classificar_categoria_tfge(float("inf"))

    def test_exames_isolados_nao_alteram_meta_proteica(self):
        a = ev.avaliar_contexto_renal({
            "referencia": "KDIGO 2024", "drc_confirmada": True, "estagio": "G4", "tfge": 25,
            "dialise": "nao", "estabilidade_metabolica": "estavel",
            "creatinina": 3.2, "ureia": 110, "albumina_serica": 2.8
        }, peso_kg=60)
        self.assertEqual(a["recomendacao_proteica"]["g_kg_dia"], 0.8)
        self.assertEqual(len(a["avisos"]), 3)

    def test_antropometria_decimal_ptbr_e_peso_corrigido(self):
        texto = ev.formatar_antropometria({
            "data": "25/11/2026", "idade_anos": 72, "altura_m": 1.65, "altura_origem": "R",
            "peso_kg": 62, "peso_origem": "R", "peso_corrigido": True, "imc_class": "Eutrofia"})
        self.assertIn("ALT: 1,65 m (Aferida)", texto)
        self.assertIn("PESO: 62 kg (Aferido; corrigido)", texto)
        self.assertIn("IMC: 22,8 kg/m²", texto)
        self.assertNotIn("AJ:", texto)

    def test_geracao_enteral_exibe_plano_de_dieta_fechada(self):
        dados = {
            "antropometria": {"idade_anos": 50, "altura_m": 1.7, "altura_origem": "A",
                "peso_kg": 70, "peso_origem": "A"},
            "via": "Enteral", "metas": ev.calcular_metas(70, 25, 1.2),
            "oferta": {"kcal_dia": 1500, "proteina_g_dia": 60, "volume_total_ml": 1000,
                       "volume_meta_ml": 1000},
            "dieta_enteral": {"nome": "Fórmula fechada", "volume_por_etapa_ml": 1000,
                              "etapas": 1, "tipo_formula": "fechada"},
            "administracao_enteral": ev.planejar_administracao_enteral(
                1000, 150, 10, usa_bomba=False, fator_gotas_ml=20),
            "tne_motivos": [], "bomba": {"usa_bomba": False}}
        texto = ev.gerar_evolucao(dados)
        self.assertIn("Administração da dieta fechada", texto)
        self.assertIn("33,3 gotas/min", texto)
        self.assertIn("1.500 kcal no período", texto)
        self.assertIn("150 kcal/h", texto)

    def test_geracao_enteral_distingue_oferta_planejada_de_administracao_real(self):
        dados = {
            "antropometria": {"idade_anos": 50, "altura_m": 1.7, "altura_origem": "A",
                "peso_kg": 70, "peso_origem": "A"},
            "via": "Enteral", "metas": ev.calcular_metas(70, 25, 1.2),
            "oferta": {"kcal_dia": 1500, "proteina_g_dia": 75, "volume_total_ml": 1000,
                       "volume_meta_ml": 1166.6667},
            "dieta_enteral": {"nome": "Fórmula fechada", "volume_por_etapa_ml": 1000,
                              "etapas": 1, "kcal_100": 150, "ptn_100": 7.5},
            "administracao_real": {
                "volume_administrado_ml": 600,
                "administracoes_pendentes": [],
                "volume_prescrito_ml": 700,
            },
            "tne_motivos": [], "bomba": {"usa_bomba": False},
        }
        texto = ev.gerar_evolucao(dados)
        self.assertIn("600 mL administrados", texto)
        self.assertIn("900 kcal", texto)
        self.assertIn("51,4% kcal", texto)
        self.assertIn("53,6% PTN", texto)

    def test_dieta_oral_legada_nao_aparece_em_via_enteral_ou_zero(self):
        antropometria = {"idade_anos": 50, "altura_m": 1.7, "altura_origem": "A",
                         "peso_kg": 70, "peso_origem": "A"}
        for via in ("Enteral", "Zero"):
            with self.subTest(via=via):
                texto = ev.gerar_evolucao({
                    "antropometria": antropometria, "via": via,
                    "dieta_oral": {"consistencia": "Pastosa"},
                })
                self.assertNotIn("Dieta oral ofertada", texto)
                self.assertNotIn("Pastosa", texto)

    def test_evolucao_nao_inventa_incremento_diario_quando_nao_foi_registrado(self):
        base = {
            "antropometria": {"idade_anos": 50, "altura_m": 1.7, "altura_origem": "A",
                "peso_kg": 70, "peso_origem": "A"},
            "via": "Enteral",
            "progressao_enteral": {
                "autorizada": True, "volume_atual_ml": 600, "volume_meta_ml": 900,
                "plano": {"ativa": True, "dias_estimados": 3},
            },
        }
        texto = ev.gerar_evolucao(base)
        self.assertIn("Planejamento de progressão enteral registrado", texto)
        self.assertNotIn("incremento previsto", texto)
        self.assertNotIn("35 mL/dia", texto)
        base["progressao_enteral"]["incremento_diario_ml"] = 35
        texto_legado = ev.gerar_evolucao(base)
        self.assertNotIn("incremento previsto", texto_legado)
        base["progressao_enteral"]["incremento_diario_ml"] = 20
        base["progressao_enteral"]["incremento_diario_informado"] = True
        texto_explicito = ev.gerar_evolucao(base)
        self.assertIn("Incremento previsto registrado: 20 mL/dia", texto_explicito)

    def test_geracao_enteral_com_dieta_e_sem_tempo_de_bomba_sem_bomba(self):
        dados = {
            "antropometria": {"data": "25/11/2026", "idade_anos": 72, "altura_m": 1.65,
                "altura_origem": "A", "peso_kg": 62, "peso_origem": "A", "imc_class": "Eutrofia"},
            "via": "Enteral", "metas": ev.calcular_metas(62, 30, 1.2),
            "oferta": {"kcal_dia": 1620, "proteina_g_dia": 68, "volume_total_ml": 1080, "volume_meta_ml": 1240},
            "dieta_enteral": {"nome": "Fórmula sintética", "volume_por_etapa_ml": 180, "etapas": 6},
            "tne_motivos": [], "bomba": {"usa_bomba": False}}
        texto = ev.gerar_evolucao(dados)
        self.assertIn("Fórmula sintética — 180 mL/etapa × 6 etapas, totalizando 1.080 mL/dia", texto)
        self.assertIn("Adequação da meta", texto)
        self.assertNotIn("Progressão de aproximadamente 30–40 mL/dia", texto)
        self.assertNotIn("Evolução da dieta", texto)
        self.assertNotIn("horas adicionais", texto)

    def test_alertas_separam_progressao_real_sem_progressao_e_deficit_energetico(self):
        def linha(nome, progressao, status="fechada"):
            reg = {
                "id_leito": 1, "data": "2026-11-24", "via": "Enteral", "nome_paciente": nome,
                "evolucao": {
                    "status_evolucao": status, "fechada": status == "fechada",
                    "data_evolucao": "2026-11-24",
                    "metas": {"kcal_dia": 1800, "proteina_g_dia": 90},
                    "dieta_enteral": {"nome": "Fórmula", "volume_por_etapa_ml": 150,
                                      "etapas": 6, "kcal_100": 150, "ptn_100": 7.5},
                    "progressao_enteral": progressao,
                    "oferta": {"volume_total_ml": 900, "kcal_100ml": 150,
                               "proteina_100ml": 7.5, "volume_meta_ml": 1200}
                },
                "dados_copa": {"volume_total_ml": 935}
            }
            return {"leito": {"codigo": "CM-01"}, "registro": reg}
        ativa = {"solicitada": True, "autorizada": True, "volume_atual_ml": 900,
                 "volume_meta_ml": 1200, "plano": {"ativa": True, "passos": [
                     {"dia": 1, "volume_total_ml": 935}, {"dia": 2, "volume_total_ml": 970}]}}
        desativada = {"solicitada": False, "autorizada": False, "volume_atual_ml": 900,
                      "volume_meta_ml": 1200}
        alertas = ev.gerar_alertas_mapa(
            [linha("Paciente A", ativa), linha("Paciente B", desativada),
             linha("Paciente C", {}, status="rascunho")], "2026-11-25")
        self.assertEqual(len(alertas["evoluiram"]), 1)
        self.assertEqual(alertas["evoluiram"][0]["incremento_ml"], 35)
        self.assertEqual(len(alertas["nao_evoluiram"]), 2)
        self.assertEqual(len(alertas["abaixo_meta"]), 2)
        self.assertGreater(alertas["abaixo_meta"][0]["deficit_kcal"], 0)

    def test_proxima_antropometria_reusa_periodicidade_nrs_configurada(self):
        self.assertEqual(ev.calcular_proxima_antropometria("25/11/2026", "risco",
            {"risco": 7, "sem_risco": 30, "alto_risco": 7, "triagem_negativa": 30}), "02/12/2026")


    def test_formatar_antropometria_identifica_estimativa_automatica(self):
        texto = ev.formatar_antropometria({
            "data": "06/12/2026", "idade_anos": 70, "altura_m": 1.65,
            "altura_origem": "E", "peso_kg": 62, "peso_origem": "E",
            "aj_cm": 52, "pp_cm": 32, "pb_cm": 24,
        })
        self.assertIn("ALT: 1,65 m (Estimada)", texto)
        self.assertIn("PESO: 62 kg (Estimado)", texto)

    def test_formatar_antropometria_identifica_origem_referida(self):
        texto = ev.formatar_antropometria({
            "data": "06/12/2026", "idade_anos": 70, "altura_m": 1.65,
            "altura_origem": "F", "peso_kg": 62, "peso_origem": "F",
            "imc_class": "Eutrofia",
        })
        self.assertIn("ALT: 1,65 m (Referida)", texto)
        self.assertIn("PESO: 62 kg (Referido)", texto)

if __name__ == "__main__":
    unittest.main()
