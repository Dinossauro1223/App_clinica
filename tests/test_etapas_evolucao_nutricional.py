import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestEtapasObservacoesEvolucao(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapa = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        cls.pep = (ROOT / "pep_evolucao_ui.py").read_text(encoding="utf-8")

    def test_observacoes_e_evolucao_continuam_em_etapas_separadas(self):
        codigo = self.mapa
        self.assertIn('"Observações da Nutrição",', codigo)
        self.assertIn('"Evolução Nutricional",', codigo)
        self.assertIn("self._etapa_montagem = 6", codigo)
        self.assertIn("self._etapa_montagem = 7", codigo)
        self.assertIn('q = self._secao("Observações da Nutrição")', codigo)
        self.assertIn('q = self._secao("Evolução Nutricional — revisar e copiar")', codigo)

    def test_etapa_7_preserva_observacoes_conduta_e_equipe_sem_previa_duplicada(self):
        codigo = self.mapa
        inicio = codigo.index('q = self._secao("Observações da Nutrição")')
        fim = codigo.index("# Etapa 8:", inicio)
        etapa_7 = codigo[inicio:fim]
        self.assertIn("self.frame_editor_evolucao", etapa_7)
        self.assertIn("self.lbl_editor_evolucao_status", etapa_7)
        self.assertIn("observações clínicas", etapa_7.lower())
        self.assertIn("conduta nutricional", etapa_7.lower())
        self.assertIn("uma única vez", etapa_7)

        self.assertIn("def _garantir_editor_evolucao_embutida(self):", codigo)
        self.assertIn("container=self.frame_editor_evolucao", codigo)
        self.assertIn("exibir_previa_evolucao=False", codigo)
        self.assertIn("if indice in (3, 6) and not self.somente_leitura:", codigo)
        self.assertIn("elif indice == 7:", codigo)
        self.assertIn("self._atualizar_evolucao_automatica()", codigo)
        self.assertIn("def _dados_adicionais_evolucao_pep(self):", codigo)
        self.assertIn("def _complemento_textual_evolucao_pep(dados):", codigo)
        self.assertIn('("t_observacoes", "observacoes")', codigo)
        self.assertIn('("t_conduta", "conduta")', codigo)
        for campo in ("estagiarios", "nutricionistas", "copeiras",
                      "Observações da Nutrição:", "Conduta nutricional:",
                      "Equipe responsável:"):
            self.assertIn(campo, codigo)
        self.assertIn("complemento_pep", codigo)
        self.assertIn('texto = texto.rstrip() + "\\n\\n" + complemento_pep', codigo)

        # Os campos editáveis continuam na etapa 7 do PEP, mas o bloco de
        # prévia/geração/cópia da evolução é condicional e fica oculto no Mapa.
        for campo in ("self.t_observacoes", "self.t_conduta", "Equipe responsável",
                      "self.cb_elaborador", "self.cb_revisor", "self.b_salvar",
                      "self.b_fechar"):
            self.assertIn(campo, self.pep)
        self.assertIn("if self.exibir_previa_evolucao:", self.pep)
        self.assertIn("self.t_evolucao = AutoGrowTextbox(", self.pep)

    def test_editor_pep_mantem_previa_quando_aberto_fora_do_mapa(self):
        assinatura = self.pep.split("class FormEvolucaoUI", 1)[1].split("def _secao", 1)[0]
        self.assertIn("exibir_previa_evolucao=True", assinatura)
        self.assertIn('"Etapa 8 — Evolução Nutricional"', self.pep)
        self.assertIn('"Gerar/atualizar evolução"', self.pep)
        self.assertIn('"Copiar evolução"', self.pep)

    def test_etapa_8_mantem_a_evolucao_completa_para_revisao_e_copia(self):
        codigo = self.mapa
        inicio = codigo.index('q = self._secao("Evolução Nutricional — revisar e copiar")')
        fim = codigo.index("def _copiar_evolucao_automatica", inicio)
        etapa_8 = codigo[inicio:fim]
        self.assertIn("self.txt_evolucao_auto", etapa_8)
        self.assertIn("self._atualizar_evolucao_automatica()", codigo)
        self.assertIn("self._copiar_evolucao_automatica", codigo)
        self.assertIn("revisar e copiar", etapa_8)


if __name__ == "__main__":
    unittest.main(verbosity=2)
