import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestEtapasEvolucaoPEP(unittest.TestCase):
    def test_etapa_7_preserva_observacoes_conduta_e_copia(self):
        fonte = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        self.assertIn('self._secao(raiz, "Etapa 7 — Observações da Nutrição")', fonte)
        self.assertIn("self.t_observacoes = AutoGrowTextbox", fonte)
        self.assertIn("self.t_conduta = AutoGrowTextbox", fonte)
        rotulo_observacoes = fonte.index('q, text="Observações clínicas"')
        campo_observacoes = fonte.index("self.t_observacoes = AutoGrowTextbox")
        rotulo_conduta = fonte.index('q, text="Conduta nutricional"')
        campo_conduta = fonte.index("self.t_conduta = AutoGrowTextbox")
        self.assertLess(rotulo_observacoes, campo_observacoes)
        self.assertLess(rotulo_conduta, campo_conduta)
        self.assertNotIn('text_color=tema.SUAVE).place(x=16, y=30)', fonte)
        self.assertNotIn('text_color=tema.SUAVE).place(x=16, y=115)', fonte)
        self.assertIn('text="Copiar conduta", command=self._copiar_conduta', fonte)

    def test_etapa_8_tem_previa_geracao_copia_e_salvamento(self):
        fonte = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        self.assertIn('self._secao(raiz, "Etapa 8 — Evolução Nutricional")', fonte)
        self.assertIn("self.t_evolucao = AutoGrowTextbox", fonte)
        self.assertIn("def _atualizar_previa_evolucao(self, dados=None):", fonte)
        self.assertIn("texto = regras.gerar_evolucao(dados)", fonte)
        self.assertIn("def _copiar_evolucao(self):", fonte)
        self.assertIn('dados["texto_evolucao_gerada"] = texto_evolucao', fonte)

    def test_reabre_rascunho_com_equipe_e_elaborador_preservados(self):
        fonte = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        self.assertIn('atual.get("colaboradores")', fonte)
        self.assertIn("self.colaboradores_existentes", fonte)
        self.assertIn("selecionar_ids=self.colaboradores_existentes", fonte)
        self.assertIn("self.elaborador_existente_id", fonte)
        self.assertIn("self.cb_elaborador.set(", fonte)

    def test_incremento_enteral_diario_nao_tem_valor_padrao(self):
        fonte = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        self.assertIn('self._entry(linha, "incremento (mL/dia ou por refeição)", "", largura=150)', fonte)
        self.assertIn('No modo percentual, informe o incremento em mL por refeição', fonte)
        self.assertIn('progressao.get("incremento_diario_ml") if progressao.get("incremento_diario_informado") else None', fonte)
        self.assertIn('float(incremento_txt.replace(",", ".")) if incremento_txt else None', fonte)
        self.assertIn('"incremento_diario_informado": bool(incremento_txt)', fonte)
        self.assertIn('progressao.get("incremento_diario_informado")', fonte)
        self.assertNotIn('self.e_incremento.get().strip() or "35"', fonte)
        banco = (ROOT / "pep_evolucao_db.py").read_text(encoding="utf-8")
        self.assertIn('progressao.get("incremento_diario_informado")', banco)
        self.assertNotIn('progressao.get("incremento_diario_ml", 35)', banco)
        self.assertIn('incremento_por_refeicao_ml=(', banco)
        self.assertIn('progressao.get("modo") == "percentual"', banco)

    def test_fechamento_regenera_e_persiste_a_previa_antes_do_snapshot_final(self):
        fonte = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        inicio = fonte.index("    def _fechar(self):")
        fim = fonte.index("    def _somente_leitura(self):", inicio)
        fechamento = fonte[inicio:fim]
        self.assertIn("dados = self._dados(para_fechamento=True)", fechamento)
        self.assertIn("texto_evolucao = self._atualizar_previa_evolucao(dados)", fechamento)
        self.assertIn('dados["texto_evolucao_gerada"] = texto_evolucao', fechamento)
        self.assertLess(
            fechamento.index('dados["texto_evolucao_gerada"] = texto_evolucao'),
            fechamento.index("evdb.salvar_rascunho("),
        )

    def test_banco_persiste_exatamente_o_texto_assinado_no_snapshot_final(self):
        banco = (ROOT / "pep_evolucao_db.py").read_text(encoding="utf-8")
        inicio = banco.index("def fechar_rascunho(")
        fim = banco.index("\ndef ", inicio + 1)
        fechamento = banco[inicio:fim]
        gerar = fechamento.index("texto = regras.gerar_evolucao(dados)")
        persistir_texto = fechamento.index('dados["texto_evolucao_gerada"] = texto', gerar)
        persistir_json = fechamento.index("dados_json = json.dumps(dados", gerar)
        self.assertLess(gerar, persistir_texto)
        self.assertLess(persistir_texto, persistir_json)

    def test_referencias_da_evolucao_sao_persistidas_no_texto_gerado(self):
        fonte = (ROOT / "evolucao_nutricional.py").read_text(encoding="utf-8")
        self.assertIn("REFERENCIAS_EVOLUCAO", fonte)
        self.assertIn("def _formatar_referencias(fontes_usadas, referencias_adicionais=None):", fonte)
        self.assertIn("_formatar_referencias(fontes_usadas, referencias_adicionais)", fonte)
        self.assertIn("NATIONAL ACADEMIES OF SCIENCES", fonte)
        self.assertIn("KONDRUP, Jens", fonte)
        self.assertIn("CEDERHOLM, Tommy", fonte)


if __name__ == "__main__":
    unittest.main(verbosity=2)
