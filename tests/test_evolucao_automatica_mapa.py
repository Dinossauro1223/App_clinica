"""Valida o texto automático do mapa e o acesso à cópia no formulário de leito."""
import json
import unittest

import evolucao_nutricional as ev


class TestEvolucaoAutomaticaDoMapa(unittest.TestCase):
    def _registro(self):
        return {
            "data": "2026-12-02",
            "nome_paciente": "DEMONSTRAÇÃO — Paciente Exemplo",
            "idade_anos": 72,
            "altura_cm": 165,
            "altura_origem": "R",
            "peso_kg": 70,
            "peso_origem": "R",
            "meta_kcal": 1800,
            "meta_kcal_metodo": "dri2023",
            "dm": 1,
            "tipo_dm": "tipo2",
            "has": 1,
            "meta_proteina_g": 80,
            "via": "Oral",
            "tipo_dieta": "Geral",
            "consistencia": "Livre",
            "dva": 1,
            "meta_hidrica_ml": 2100,
            "obs_sim": "Aceita almoço parcialmente.",
            "obs_nao": "Recusou o jantar.",
            "fi_estado": "P",
            "fi_freq": 3,
            "escalas_visita_json": json.dumps({
                "aceitacao": "75%", "bristol": "4", "urina": "1"
            }),
            "avaliacao_json": json.dumps({
                "classe": "Eutrofia",
                "meta_hidrica": {
                    "metodo": "30 mL/kg/dia — 55 a 75 anos",
                    "fator_ml_kg": 30,
                    "meta_ml_dia": 2100,
                    "peso_considerado_kg": 70,
                    "referencia": (
                        "HU-UFGD/EBSERH. PRT.EMTN.001 — Indicação e acompanhamento nutricional "
                        "em paciente adulto/idoso em uso de terapia nutricional enteral. "
                        "Versão 02, 15 ago. 2024, p. 6. Tabela adaptada de Waitzberg (2009)."
                    ),
                },
                "dados": {
                    "edema": "Ausente",
                    "ascite": "Ausente",
                    "amputacoes": {"perna": 1}
                }
            }),
            "nrs2002_json": json.dumps({"rotulo": "Risco nutricional"}),
            "nrs2002_classificacao": "Risco nutricional",
            "data_reavaliacao": "2026-12-09",
            "suplementos": [{
                "nome": "Módulo proteico demonstrativo",
                "qtd_dia": 60,
                "unidade": "g",
                "refeicoes": ["Desjejum", "Ceia"],
                "preparacoes": [],
            }],
        }

    def test_resumo_traz_antropometria_corrigida_metodo_e_achados_registrados(self):
        texto = ev.gerar_evolucao_mapa(
            self._registro(),
            data_iso="2026-12-02",
            leito_codigo="EX-01",
            peso_corrigido=62,
            imc_class="Eutrofia",
            metodo_energetico="DRI 2023 (EER)",
            descricao_metodo="NAF (Nível de Atividade Física): Inativo; condição reprodutiva não se aplica.",
            condicoes_nomes=["Diabetes mellitus", "HAS"],
        )
        self.assertIn("Paciente: DEMONSTRAÇÃO — Paciente Exemplo", texto)
        self.assertIn("Leito: EX-01", texto)
        self.assertIn("Data: 02/12/2026", texto)
        self.assertIn("Diabetes mellitus", texto)
        self.assertIn("Hipertensão arterial", texto)
        self.assertNotIn("Recomendações nutricionais por condição clínica:", texto)
        self.assertIn("Hipertensão arterial", texto)
        observacoes = texto.split("Observações:", 1)[1].split("\\n\\n", 1)[0]
        self.assertIn("Características/restrições:", observacoes)
        self.assertIn("Antropometria 02/12/2026", texto)
        self.assertIn("PESO: 62 kg (Aferido; corrigido)", texto)
        self.assertIn("ALT: 1,65 m (Aferida)", texto)
        self.assertIn("Metas nutricionais", texto)
        self.assertIn("DRI 2023 (EER)", texto)
        self.assertIn("NAF (Nível de Atividade Física): Inativo", texto)
        self.assertNotIn("PAL", texto)
        self.assertNotIn("Entradas:", texto)
        self.assertNotIn("origem registrada:", texto)
        self.assertNotIn("conforme sexo e nível de atividade física", texto)
        self.assertIn("Função intestinal: presente, 3x/dia", texto)
        self.assertIn("Aceitação alimentar observada: 75%", texto)
        self.assertIn("Escala de Bristol: 4", texto)
        self.assertIn("Coloração da urina: 1", texto)
        self.assertIn("Triagem NRS-2002: Risco nutricional", texto)
        self.assertIn("Suplementação", texto)
        self.assertIn("30 g/etapa × 2 etapas", texto)
        self.assertNotIn("Resumo gerado automaticamente", texto)
        self.assertNotIn("Revisar e confirmar os achados, metas e conduta", texto)
        self.assertNotIn("**", texto)
        self.assertIn("DVA (Drogas vasoativas): Sim.", texto)
        self.assertIn("Diabetes mellitus: Tipo 2.", texto)
        self.assertIn("Meta hídrica: 2.100 mL/dia", texto)
        self.assertRegex(texto, r"Meta hídrica: .*\[\d+\]")
        self.assertRegex(texto, r"\[\d+\] HU-UFGD/EBSERH\. PRT\.EMTN\.001")
        self.assertNotIn("Tipo de dieta:", texto)
        self.assertNotIn("Estimativa automática", texto)
        self.assertNotIn("automaticamente", texto.casefold())

    def test_dva_negativa_nao_aparece_na_evolucao(self):
        registro = self._registro()
        registro["dva"] = 0
        texto = ev.gerar_evolucao_mapa(registro, data_iso="2026-12-02", leito_codigo="EX-01")
        self.assertNotIn("DVA", texto)

    def test_observacoes_sao_separadas_por_pontos_incluem_alergias_sem_aviso_bibliografico(self):
        registro = self._registro()
        registro["alergias_intolerancias"] = "Alergia à proteína do leite"
        texto = ev.gerar_evolucao_mapa(
            registro,
            data_iso="2026-12-02",
            leito_codigo="EX-01",
            metodo_energetico="Método próprio do setor",
        )
        self.assertNotIn("Tipo de dieta:", texto)
        self.assertIn("Edema: Ausente. Ascite: Ausente.", texto)
        self.assertIn(
            "Função intestinal: presente, 3x/dia. "
            "Preferências: Aceita almoço parcialmente. "
            "Aversões: Recusou o jantar. "
            "Alergias e intolerâncias: Alergia à proteína do leite.",
            texto,
        )
        trecho_observacoes = texto.split("Observações:", 1)[-1].split("\n\n", 1)[0]
        self.assertNotIn("Recomendações nutricionais por condição clínica", trecho_observacoes)
        self.assertNotIn("Fonte: SBD", trecho_observacoes)
        self.assertNotIn("Fundamentação bibliográfica pendente", texto)

    def test_referencias_das_caracteristicas_entram_na_bibliografia(self):
        registro = self._registro()
        texto = ev.gerar_evolucao_mapa(
            registro,
            data_iso="2026-12-02",
            caracteristicas_recomendacoes=[{
                "sigla": "DM",
                "nome": "Diabetes mellitus",
                "faixa_etaria": "19–64 anos",
                "valores": {"Fibras": "14 g/1000 kcal"},
                "mensagem": "Individualizar conforme o plano alimentar.",
                "citacao": "SBD, Diretriz Oficial 2024.",
                "referencia_abnt": (
                    "SOCIEDADE BRASILEIRA DE DIABETES. Diretriz Oficial da Sociedade Brasileira "
                    "de Diabetes 2024. São Paulo: SBD, 2024."
                ),
            }],
        )
        self.assertRegex(texto, r"Fonte: SBD, Diretriz Oficial 2024\. \[\d+\]")
        self.assertLess(
            texto.index("Recomendações nutricionais por condição clínica:"),
            texto.index("Observações:"),
        )
        trecho_recomendacoes = texto.split(
            "Recomendações nutricionais por condição clínica:", 1
        )[1].split("\n\n", 1)[0]
        self.assertIn("Fonte: SBD, Diretriz Oficial 2024.", trecho_recomendacoes)
        self.assertNotIn("Fonte: SBD", texto.split("Observações:", 1)[1].split("\n\n", 1)[0])
        self.assertIn(
            "Sociedade Brasileira de Diabetes. Diretriz Oficial da Sociedade Brasileira de Diabetes 2024.",
            texto,
        )

    def test_restricao_dietetica_legada_nao_volta_para_observacoes(self):
        registro = self._registro()
        registro["tipo_dieta"] = "Hipossódica"
        texto = ev.gerar_evolucao_mapa(
            registro, data_iso="2026-12-02", metodo_energetico="Método próprio do setor"
        )
        self.assertIn(
            "Restrição dietética registrada anteriormente: Hipossódica.", texto
        )
        self.assertNotIn("Tipo de dieta:", texto)
        observacoes = texto.split("Observações:", 1)[-1].split("\n\n", 1)[0]
        self.assertNotIn("Hipossódica", observacoes)

    def test_meta_parcial_nao_inventa_meta_proteica_igual_a_zero(self):
        registro = self._registro()
        registro["meta_proteina_g"] = None
        texto = ev.gerar_evolucao_mapa(
            registro, peso_corrigido=62, imc_class="Eutrofia",
            metodo_energetico="DRI 2023 (EER)",
        )
        self.assertIn("Meta energética prescrita: 1.800 kcal/dia", texto)
        self.assertNotIn("PTN/dia: 0", texto)
        self.assertNotIn("Meta proteica prescrita", texto)


    def test_nao_afirma_progressao_que_nao_foi_registrada(self):
        registro = self._registro()
        registro["via"] = "Enteral"
        registro["suplementos"] = []
        registro["meta_kcal"] = 1800
        registro["meta_proteina_g"] = 80
        texto = ev.gerar_evolucao_mapa(registro, data_iso="2026-12-02", leito_codigo="EX-01")
        self.assertNotIn("Progressão de aproximadamente 30–40 mL/dia", texto)
        self.assertNotIn("progressão programada", texto)
        self.assertNotIn("Estimativa automática", texto)

class TestContratoUIEvolucaoMapa(unittest.TestCase):
    def test_formulario_tem_secao_final_e_botao_de_copia(self):
        from pathlib import Path
        fonte = (Path(__file__).resolve().parents[1] / "mapa_ui.py").read_text(encoding="utf-8")
        fonte_editor = (Path(__file__).resolve().parents[1] / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        self.assertIn("Evolução Nutricional — revisar e copiar", fonte)
        self.assertIn("def _atualizar_evolucao_automatica(self):", fonte)
        self.assertIn("def _copiar_evolucao_automatica(self):", fonte)
        self.assertIn("self.clipboard_append(texto)", fonte)
        self.assertIn('text="Copiar conduta", command=self._copiar_conduta', fonte_editor)
        self.assertIn("def _copiar_conduta(self):", fonte_editor)
        self.assertIn('self.t_conduta.get("1.0", "end-1c").strip()', fonte_editor)
        self.assertIn("evolucao.gerar_evolucao_mapa(", fonte)
        self.assertIn("sexo_considerado = {", fonte)
        self.assertIn(
            'f"Parâmetros específicos da equação: sexo {sexo_considerado}; "',
            fonte,
        )
        self.assertIn(
            'f"NAF (Nível de Atividade Física): {self.cb_dri_pal.get()}.",',
            fonte,
        )
        self.assertIn("container_dieta=self.frame_detalhes_via", fonte)
        self.assertIn("if indice in (3, 6)", fonte)
        self.assertIn("self.q_oral = self._secao(raiz_dieta", fonte_editor)
        self.assertIn("self.q_enteral = self._secao(raiz_enteral", fonte_editor)
        self.assertIn("raiz_enteral = self.container_enteral or raiz_dieta", fonte_editor)
        self.assertIn('ocultar_embutido=True', fonte_editor)
        self.assertIn("def _rolar_texto_evolucao(self, evento):", fonte)
        self.assertIn('"<MouseWheel>", self._rolar_texto_evolucao', fonte)
        self.assertIn('texto.yview_scroll(direcao * unidades, "units")', fonte)


if __name__ == "__main__":
    unittest.main(verbosity=2)
