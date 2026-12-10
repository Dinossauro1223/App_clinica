import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import evolucao_nutricional as ev


class TestBatidoComFruta(unittest.TestCase):
    def test_dialogo_desktop_persiste_opcao_por_suplemento(self):
        codigo = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn('self.var_batido_fruta = tk.IntVar(value=int(bool(self.item.get("batido_fruta", False))))', codigo)
        self.assertIn('text="Bater com fruta", variable=self.var_batido_fruta', codigo)
        self.assertIn('novo["batido_fruta"] = bool(self.var_batido_fruta.get())', codigo)
        self.assertIn('" (batido com fruta)" if s.get("batido_fruta") else ""', codigo)

    def test_mobile_exibe_estado_e_reserva_edicao_a_administracao(self):
        html = (ROOT / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("class=sp-fruta type=checkbox", html)
        self.assertIn("ehAdminMobile()?'':'disabled'", html)
        self.assertIn("batido_fruta:c.querySelector('.sp-fruta').checked", html)
        self.assertIn("batido_fruta:false", html)

    def test_evolucao_identifica_o_preparo_batido_com_fruta(self):
        texto = ev.gerar_evolucao_mapa({
            "nome_paciente": "Paciente Teste",
            "antropometria": {"idade_anos": 50, "altura_m": 1.70, "altura_origem": "A",
                              "peso_kg": 70, "peso_origem": "A"},
            "via": "Oral",
            "suplementos": [{
                "id_suplemento": 901, "nome": "Fórmula Teste", "modulo": "Fórmula completa",
                "qtd_dia": 200, "unidade": "ml", "ml_oferta": 100,
                "refeicoes": ["desjejum", "ceia"], "batido_fruta": True,
            }],
        }, data_iso="2026-12-10")
        self.assertIn("Fórmula Teste (batido com fruta)", texto)


if __name__ == "__main__":
    unittest.main(verbosity=2)
