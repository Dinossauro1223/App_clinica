"""Testes da cache das subpáginas do Almoxarifado."""
from collections import OrderedDict
from unittest import TestCase, mock
from types import SimpleNamespace

import almox_ui


class WidgetFalso:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.pack_args = None
        self.place_args = None
        self.destruido = False
        self.pack_visivel = False

    def place(self, **kwargs):
        self.place_args = kwargs

    def place_forget(self):
        self.place_args = None

    def pack(self, **kwargs):
        self.pack_args = kwargs
        self.pack_visivel = True

    def pack_forget(self):
        self.pack_visivel = False
        self.pack_args = None

    def destroy(self):
        self.destruido = True
        self.pack_visivel = False

    def winfo_exists(self):
        return not self.destruido


class SeletorFalso:
    def __init__(self):
        self.valor = None

    def set(self, valor):
        self.valor = valor


class AlmoxFalso:
    ir = almox_ui.AlmoxUI.ir
    _reativar_pagina_cacheada = almox_ui.AlmoxUI._reativar_pagina_cacheada
    pausar_pagina = almox_ui.AlmoxUI.pausar_pagina
    reativar_pagina_cacheada = almox_ui.AlmoxUI.reativar_pagina_cacheada
    descartar_cache = almox_ui.AlmoxUI.descartar_cache
    _widget_disponivel = staticmethod(almox_ui.AlmoxUI._widget_disponivel)

    def __init__(self):
        self.app = SimpleNamespace(_almox_ui=self)
        self._conteudo_host = WidgetFalso()
        self.conteudo = WidgetFalso()
        self.pagina = "Inicial"
        self._geracao_pagina = 0
        self._paginas_cache = OrderedDict()
        self._limite_paginas_cache = 6
        self._itens_busca_after_id = None
        self.seletor = SeletorFalso()
        self.montagens = {
            "Resumo e custos": 0,
            "Itens": 0,
            "TBCA": 0,
            "Reposição": 0,
            "Movimentações": 0,
            "Análise e Curva ABC": 0,
        }
        self.atualizacoes = {
            "resumo": 0,
            "itens": 0,
            "tbca_status": 0,
            "tbca_produtos": 0,
            "reposicao": 0,
            "movimentos": 0,
            "combos": 0,
        }
        self.erro_atualizacao_itens = False

    def _cancelar_busca_itens_pendente(self):
        self._itens_busca_after_id = None

    def _resumo(self):
        self.montagens["Resumo e custos"] += 1

    def _itens_ui(self):
        self.montagens["Itens"] += 1

    def _tbca_ui(self):
        self.montagens["TBCA"] += 1

    def _reposicao(self):
        self.montagens["Reposição"] += 1

    def _movimentos(self):
        self.montagens["Movimentações"] += 1

    def _analise(self):
        self.montagens["Análise e Curva ABC"] += 1

    def _atualizar_resumo(self):
        self.atualizacoes["resumo"] += 1

    def _carregar_itens(self):
        self.atualizacoes["itens"] += 1
        if self.erro_atualizacao_itens:
            raise RuntimeError("falha simulada de atualização")

    def _tbca_atualizar_status(self):
        self.atualizacoes["tbca_status"] += 1

    def _tbca_atualizar_produtos(self):
        self.atualizacoes["tbca_produtos"] += 1

    def _carregar_reposicoes(self):
        self.atualizacoes["reposicao"] += 1

    def _atualizar_combos(self):
        self.atualizacoes["combos"] += 1

    def _carregar_movimentos(self):
        self.atualizacoes["movimentos"] += 1


class TestCachePaginasAlmox(TestCase):
    def setUp(self):
        self.app = AlmoxFalso()
        self.patch_frame = mock.patch.object(
            almox_ui.ctk, "CTkFrame", side_effect=lambda *a, **k: WidgetFalso(*a, **k)
        )
        self.patch_frame.start()
        self.addCleanup(self.patch_frame.stop)

    def test_alternar_guia_reutiliza_mesmo_frame_e_controles(self):
        self.assertTrue(self.app.ir("Itens"))
        itens = self.app.conteudo
        self.assertEqual(self.app.montagens["Itens"], 1)

        self.assertTrue(self.app.ir("TBCA"))
        self.assertFalse(itens.destruido)
        self.assertFalse(itens.pack_visivel)

        self.assertTrue(self.app.ir("Itens"))
        self.assertIs(self.app.conteudo, itens)
        self.assertEqual(self.app.montagens["Itens"], 1)
        self.assertEqual(self.app.atualizacoes["itens"], 1)
        self.assertTrue(itens.pack_visivel)

    def test_clicar_na_guia_ativa_nao_reconstrói_ou_recarrega(self):
        self.app.ir("Movimentações")
        frame = self.app.conteudo
        montagens = self.app.montagens["Movimentações"]
        atualizacoes = self.app.atualizacoes["movimentos"]

        self.assertTrue(self.app.ir("Movimentações"))

        self.assertIs(self.app.conteudo, frame)
        self.assertEqual(self.app.montagens["Movimentações"], montagens)
        self.assertEqual(self.app.atualizacoes["movimentos"], atualizacoes)

    def test_reativacao_atualiza_dados_sem_reconstruir_as_guias_recentemente_usadas(self):
        for pagina in ("Resumo e custos", "Itens", "TBCA", "Reposição"):
            self.app.ir(pagina)

        self.assertEqual(len(self.app._paginas_cache), 4)
        self.assertTrue(self.app.ir("TBCA"))
        self.assertEqual(self.app.montagens["TBCA"], 1)
        self.assertEqual(self.app.atualizacoes["tbca_status"], 1)
        self.assertEqual(self.app.atualizacoes["tbca_produtos"], 1)

    def test_limite_da_cache_descarta_somente_a_guia_mais_antiga(self):
        self.app._limite_paginas_cache = 2
        self.app.ir("Resumo e custos")
        primeira = self.app.conteudo
        self.app.ir("Itens")
        self.app.ir("TBCA")

        self.assertTrue(primeira.destruido)
        self.assertEqual(list(self.app._paginas_cache), ["Itens", "TBCA"])
        self.assertFalse(self.app.conteudo.destruido)

    def test_ocultar_modulo_invalida_workers_e_retorno_atualiza_guia(self):
        self.app.ir("Itens")
        geracao_anterior = self.app._geracao_pagina
        atualizacoes_anteriores = self.app.atualizacoes["itens"]
        self.app._itens_busca_after_id = "after#busca"

        self.app.pausar_pagina()
        self.assertEqual(self.app._geracao_pagina, geracao_anterior + 1)
        self.assertIsNone(self.app._itens_busca_after_id)

        self.app.reativar_pagina_cacheada()
        self.assertEqual(self.app.montagens["Itens"], 1)
        self.assertEqual(self.app.atualizacoes["itens"], atualizacoes_anteriores + 1)

    def test_descartar_cache_libera_paginas_e_referencia_do_app(self):
        self.app.ir("Resumo e custos")
        self.app.ir("Itens")
        paginas = tuple(self.app._paginas_cache.values())
        self.app._itens_busca_after_id = "after#busca"
        geracao = self.app._geracao_pagina

        self.app.descartar_cache()

        self.assertEqual(self.app._geracao_pagina, geracao + 1)
        self.assertIsNone(self.app._itens_busca_after_id)
        self.assertEqual(self.app._paginas_cache, {})
        self.assertIsNone(self.app.app._almox_ui)
        self.assertTrue(all(pagina.destruido for pagina in paginas))

    def test_falha_ao_atualizar_guia_preservada_nao_a_destroi(self):
        self.app.ir("Itens")
        itens = self.app.conteudo
        self.app.ir("TBCA")
        tbca = self.app.conteudo
        self.app.erro_atualizacao_itens = True

        with mock.patch.object(almox_ui.messagebox, "showerror"):
            self.assertFalse(self.app.ir("Itens"))

        self.assertIs(self.app.conteudo, tbca)
        self.assertTrue(tbca.pack_visivel)
        self.assertFalse(itens.destruido)
        self.assertFalse(itens.pack_visivel)
        self.assertEqual(self.app.seletor.valor, "TBCA")


if __name__ == "__main__":
    import unittest
    unittest.main()
