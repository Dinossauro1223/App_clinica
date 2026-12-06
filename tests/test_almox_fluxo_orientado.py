"""Verifica as orientações de tarefa na entrada do Almoxarifado."""
import unittest
from pathlib import Path


class TestAlmoxFluxoOrientado(unittest.TestCase):
    def test_resumo_apresenta_atalhos_das_tarefas_frequentes(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        for tarefa in ("Cadastrar item", "Consultar TBCA", "Registrar entrada ou saída"):
            self.assertIn(tarefa, fonte)

    def test_movimentacoes_explicam_o_efeito_de_cada_tipo(self):
        fonte = (Path(__file__).resolve().parents[1] / "almox_ui.py").read_text(encoding="utf-8")
        for termo in ("ENTRADA aumenta o saldo", "CONSUMO registra a retirada", "PERDA registra descarte", "AJUSTE corrige o saldo"):
            self.assertIn(termo, fonte)


if __name__ == "__main__":
    unittest.main()
