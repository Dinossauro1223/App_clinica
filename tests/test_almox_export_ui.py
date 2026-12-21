"""Contratos de interface para relatório mensal de retiradas."""
import unittest
from pathlib import Path


class TestRelatorioRetiradasUI(unittest.TestCase):
    def test_aba_movimentacoes_exibe_exportacao_mensal_e_responsavel(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        self.assertIn("Baixar PDF das retiradas do mês", fonte)
        self.assertIn("Responsável pela retirada", fonte)
        self.assertIn("usuario=responsavel or None", fonte)
        self.assertIn('"Responsável"', fonte)
        self.assertIn("aexp.exportar_relatorio_retiradas_pdf", fonte)
        self.assertIn("exportacoes.gerar_exportacao(", fonte)
        self.assertIn('"Almoxarifado/Movimentações"', fonte)
        self.assertIn("exportacoes.abrir_arquivo(destino)", fonte)
        self.assertIn("Deseja abri-lo agora?", fonte)

    def test_retirada_exige_identificacao_do_responsavel(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        self.assertIn('if tipo in ("consumo","perda","ajuste_saida") and not responsavel:', fonte)
        self.assertIn("Informe o responsável pela retirada", fonte)


if __name__ == "__main__":
    unittest.main(verbosity=2)
