import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import evolucao_nutricional as ev


class TestBatidoComFruta(unittest.TestCase):
    def test_dialogo_desktop_persiste_opcao_por_suplemento(self):
        codigo = (ROOT / "mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn('self.var_batido_fruta = tk.IntVar(value=int(bool(item.get("batido_fruta"))))', codigo)
        self.assertIn('text="Bater com fruta", variable=self.var_batido_fruta', codigo)
        self.assertIn('novo["batido_fruta"] = bool(self.var_batido_fruta.get())', codigo)
        self.assertIn('" (batido com fruta)" if s.get("batido_fruta") else ""', codigo)

    def test_mobile_exibe_estado_e_reserva_edicao_a_administracao(self):
        html = (ROOT / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("class=sp-fruta type=checkbox", html)
        self.assertIn("ehAdminMobile()?'':'disabled'", html)
        self.assertIn("batido_fruta:c.querySelector('.sp-fruta').checked", html)
        self.assertIn("batido_fruta:!!wrap.querySelector('.copa-sup-fruta')?.checked", html)

    def test_resumo_compartilhado_com_pdf_exibe_preparo_com_fruta(self):
        import mapa_apresentacao as apresentacao
        import mapa_export

        registro = {
            "suplementos": [{
                "nome": "Fórmula Teste", "unidade": "ml", "ml_oferta": 100,
                "qtd_dia": 200, "refeicoes": ["desjejum", "ceia"],
                "agua_ml": 20, "batido_fruta": True,
            }]
        }
        linhas = apresentacao.texto_suplementos(registro)
        self.assertEqual(len(linhas), 1)
        self.assertIn("Fórmula Teste", linhas[0])
        self.assertIn("batido com fruta", linhas[0])
        registro["suplementos"][0]["batido_fruta"] = False
        linhas_sem_fruta = apresentacao.texto_suplementos(registro)
        self.assertNotIn("batido com fruta", linhas_sem_fruta[0])
        fonte_pdf = (ROOT / "mapa_export.py").read_text(encoding="utf-8")
        self.assertIn('suplementos = resumo["suplementos"]', fonte_pdf)
        self.assertIn('supl="\\n".join(suplementos)', fonte_pdf)

    def test_resumo_clinico_distingue_agua_ausente_de_zero_por_preparo(self):
        import mapa_apresentacao as apresentacao

        linhas = apresentacao.texto_suplementos({
            "suplementos": [{
                "nome": "Fórmula sintética",
                "unidade": "ml",
                "ml_oferta": 50,
                "qtd_dia": 100,
                "refeicoes": ["desjejum", "jantar"],
                "preparacoes": [
                    {"refeicao": "desjejum", "dose": 50,
                     "agua_adicionada_ml": None, "agua_separada_ml": 0},
                    {"refeicao": "jantar", "dose": 50,
                     "agua_adicionada_ml": 0, "agua_separada_ml": None},
                ],
            }],
        })

        self.assertEqual(len(linhas), 1)
        self.assertIn("água misturada não informada", linhas[0])
        self.assertIn("água separada 0", linhas[0])
        self.assertIn("água misturada 0", linhas[0])
        self.assertIn("água separada não informada", linhas[0])

    def test_evolucao_identifica_o_preparo_batido_com_fruta(self):
        texto = ev.gerar_evolucao_mapa({
            "nome_paciente": "Paciente Teste",
            "idade_anos": 50, "altura_cm": 170, "altura_origem": "A",
            "peso_kg": 70, "peso_origem": "A",
            "via": "Oral",
            "suplementos": [{
                "id_suplemento": 901, "nome": "Fórmula Teste", "modulo": "Fórmula completa",
                "qtd_dia": 200, "unidade": "ml", "ml_oferta": 100,
                "refeicoes": ["desjejum", "ceia"], "batido_fruta": True,
            }],
        }, data_iso="2026-12-10")
        self.assertIn("Fórmula Teste", texto)
        self.assertIn("batido com frutas", texto)


if __name__ == "__main__":
    unittest.main(verbosity=2)
