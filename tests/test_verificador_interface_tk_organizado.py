"""Contratos de compatibilidade do verificador Tk após sua organização."""
import unittest

from tools import verificar_interface_tk as legado
from tools.quality import verificar_interface_tk as canonico


class TestVerificadorInterfaceTkOrganizado(unittest.TestCase):
    def test_wrapper_preserva_api_publica(self):
        for nome in ("main", "Relatorio", "Pulou", "SEM_TELA", "bombear", "registros_sinteticos"):
            with self.subTest(nome=nome):
                self.assertIs(getattr(legado, nome), getattr(canonico, nome))

    def test_raiz_do_repositorio_no_modulo_canonico(self):
        from pathlib import Path
        raiz = Path(__file__).resolve().parents[1]
        self.assertEqual(Path(canonico.RAIZ).resolve(), raiz)

    def test_wrapper_e_implementacao_compartilham_docstring(self):
        self.assertEqual(legado.__doc__, canonico.__doc__)


if __name__ == "__main__":
    unittest.main(verbosity=2)
