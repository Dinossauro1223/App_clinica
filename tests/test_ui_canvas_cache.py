"""Testes do cache de itens gráficos persistentes."""
import unittest
from pathlib import Path

from ui_canvas_cache import CanvasItensPersistentes


class CanvasFalso:
    def __init__(self):
        self._proximo = 0
        self.itens = {}
        self.criados = []
        self.removidos = []

    def _criar(self, tipo, coords, opcoes):
        self._proximo += 1
        self.itens[self._proximo] = {
            "tipo": tipo, "coords": tuple(coords), **opcoes
        }
        self.criados.append(self._proximo)
        return self._proximo

    def create_line(self, *coords, **opcoes):
        return self._criar("linha", coords, opcoes)

    def create_text(self, *coords, **opcoes):
        return self._criar("texto", coords, opcoes)

    def create_oval(self, *coords, **opcoes):
        return self._criar("oval", coords, opcoes)

    def create_rectangle(self, *coords, **opcoes):
        return self._criar("retangulo", coords, opcoes)

    def create_polygon(self, *coords, **opcoes):
        return self._criar("poligono", coords, opcoes)

    def create_arc(self, *coords, **opcoes):
        return self._criar("arco", coords, opcoes)

    def create_image(self, *coords, **opcoes):
        return self._criar("imagem", coords, opcoes)

    def coords(self, item, *coords):
        self.itens[item]["coords"] = tuple(coords)

    def itemconfigure(self, item, **opcoes):
        self.itens[item].update(opcoes)

    def delete(self, item):
        self.removidos.append(item)
        self.itens.pop(item, None)


class TestCanvasItensPersistentes(unittest.TestCase):
    def setUp(self):
        self.canvas = CanvasFalso()
        self.cena = CanvasItensPersistentes(self.canvas)

    def test_reutiliza_id_e_atualiza_posicao_e_texto(self):
        self.cena.iniciar()
        item = self.cena.desenhar(
            "rotulo", "texto", (10, 20),
            text="Primeiro", fill="#000000"
        )
        self.cena.finalizar()
        self.cena.iniciar()
        mesmo = self.cena.desenhar(
            "rotulo", "texto", (30, 40),
            text="Atualizado", fill="#123456"
        )
        self.cena.finalizar()

        self.assertEqual(mesmo, item)
        self.assertEqual(self.canvas.criados, [item])
        self.assertEqual(self.canvas.itens[item]["coords"], (30, 40))
        self.assertEqual(self.canvas.itens[item]["text"], "Atualizado")
        self.assertEqual(self.canvas.itens[item]["fill"], "#123456")

    def test_remove_somente_elementos_ausentes_da_nova_cena(self):
        self.cena.iniciar()
        fixo = self.cena.desenhar("fixo", "linha", (0, 0, 10, 10), fill="#000")
        removivel = self.cena.desenhar("temporario", "oval", (1, 1, 5, 5), fill="#fff")
        self.cena.finalizar()

        self.cena.iniciar()
        self.cena.desenhar("fixo", "linha", (0, 0, 20, 20), fill="#000")
        self.cena.finalizar()

        self.assertIn(fixo, self.canvas.itens)
        self.assertNotIn(removivel, self.canvas.itens)
        self.assertEqual(self.canvas.removidos, [removivel])

    def test_troca_de_tipo_substitui_somente_o_item_incompativel(self):
        self.cena.iniciar()
        antigo = self.cena.desenhar("marcador", "oval", (0, 0, 8, 8), fill="#f00")
        self.cena.finalizar()

        self.cena.iniciar()
        novo = self.cena.desenhar(
            "marcador", "poligono", (0, 0, 8, 8, 4, 12), fill="#0f0"
        )
        self.cena.finalizar()

        self.assertNotEqual(antigo, novo)
        self.assertEqual(self.canvas.removidos, [antigo])
        self.assertEqual(self.cena.quantidade, 1)

    def test_limpar_descarta_todos_os_itens_gerenciados(self):
        self.cena.iniciar()
        primeiro = self.cena.desenhar("a", "linha", (0, 0, 1, 1), fill="#000")
        segundo = self.cena.desenhar("b", "texto", (1, 1), text="X")
        self.cena.finalizar()

        self.cena.limpar()

        self.assertEqual(self.cena.quantidade, 0)
        self.assertEqual(set(self.canvas.removidos), {primeiro, segundo})
        self.assertEqual(self.canvas.itens, {})

    def test_graficos_clinicos_usam_itens_persistentes_sem_limpar_canvas(self):
        raiz = Path(__file__).resolve().parents[1]
        for nome in ("monitoramento_glicemico.py", "monitoramento_pressao.py"):
            fonte = (raiz / nome).read_text(encoding="utf-8")
            self.assertIn("CanvasItensPersistentes", fonte)
            self.assertIn("self._cena_grafico.iniciar()", fonte)
            self.assertIn("self._cena_grafico.finalizar()", fonte)
            self.assertNotIn('c.delete("all")', fonte)
            self.assertNotIn('c.delete("all")', fonte.replace("c = self.canvas", ""))

    def test_exige_inicio_e_validacao_da_cena(self):
        with self.assertRaises(RuntimeError):
            self.cena.desenhar("sem_ciclo", "texto", (0, 0), text="X")
        self.cena.iniciar()
        with self.assertRaises(ValueError):
            self.cena.desenhar("tipo_invalido", "widget", (0, 0))


if __name__ == "__main__":
    unittest.main()
