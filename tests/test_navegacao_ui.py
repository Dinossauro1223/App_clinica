"""Testes unitários sem display para a barra v4 e a pilha de guias."""
import unittest
from collections import OrderedDict
from types import SimpleNamespace
from unittest.mock import Mock, patch

import navegacao_ui
from navegacao_ui import BarraLateral, PilhaAbasLaterais


class WidgetFake:
    def __init__(self):
        self.destroyed = False
        self.packed = False
        self.grid_removed = False
        self.configs = []

    def destroy(self):
        self.destroyed = True

    def pack(self, **_kwargs):
        self.packed = True

    def pack_forget(self):
        self.packed = False

    def configure(self, **kwargs):
        self.configs.append(kwargs)

    def grid_remove(self):
        pass

    def grid_configure(self, **_kwargs):
        pass

    def grid_info(self):
        return {} if self.grid_removed else {"row": 0, "column": 1, "sticky": "ns"}

    def grid(self, **kwargs):
        self.grid_args = kwargs
        self.grid_removed = False

    def grid_remove(self):
        self.grid_removed = True

    def winfo_exists(self):
        return not self.destroyed

    def winfo_children(self):
        return []


def preparar_pilha_simulada(pilha):
    """Liga helpers reais às fixtures sem construtor Tk."""
    pilha._widget_existe = PilhaAbasLaterais._widget_existe
    pilha._notificar_ocultacao = PilhaAbasLaterais._notificar_ocultacao
    pilha._notificar_descarte = PilhaAbasLaterais._notificar_descarte
    pilha._destruir_pagina = lambda pagina, **kwargs: PilhaAbasLaterais._destruir_pagina(
        pilha, pagina, **kwargs
    )
    pilha._ocultar_pagina_ativa = lambda: PilhaAbasLaterais._ocultar_pagina_ativa(pilha)
    def limitar_cache():
        pilha.MAX_PAGINAS_CACHE = PilhaAbasLaterais.MAX_PAGINAS_CACHE
        return PilhaAbasLaterais._limitar_cache(pilha)
    pilha._limitar_cache = limitar_cache
    return pilha


class TestNavegacaoV4(unittest.TestCase):
    def test_widgets_reais_customtkinter_em_processo_isolado(self):
        import os
        import subprocess
        import sys
        from pathlib import Path

        codigo = r"""
import tkinter as tk
import customtkinter as ctk
# Mantém as métricas geométricas determinísticas entre runners com DPI distintos.
# O aplicativo real continua respeitando a escala configurada pelo sistema.
ctk.set_widget_scaling(1.0)
ctk.set_window_scaling(1.0)
from navegacao_ui import BarraLateral, PilhaAbasLaterais

root = ctk.CTk()
root.geometry("900x600")

def pump_animacao(ms=900):
    # Aguarda por um evento Tk sem loop Python nem chamada repetida a mainloop().
    concluido = tk.BooleanVar(master=root, value=False)
    root.after(ms, lambda: concluido.set(True))
    root.wait_variable(concluido)
    root.update_idletasks()
root.grid_rowconfigure(0, weight=0)
root.grid_rowconfigure(1, weight=1)
root.grid_columnconfigure(1, weight=1)
status_bar = ctk.CTkFrame(root, height=24, corner_radius=0)
status_bar.grid(row=0, column=0, columnspan=2, sticky="ew")
status_bar.grid_propagate(False)
host = ctk.CTkFrame(root)
host.grid(row=1, column=1, sticky="nsew")
pilha = PilhaAbasLaterais(host)
pilha.pack(fill="both", expand=True)
base = pilha.pagina_atual
pagina_pacientes = pilha.abrir("Pacientes")
root.update()
assert pilha.quantidade == 1
assert not base.winfo_ismapped(), "o placeholder vazio não pode dividir o espaço com a página ativa"
assert pagina_pacientes.winfo_y() == 0
assert pagina_pacientes.winfo_height() >= pilha._conteudo.winfo_height() - 2, (
    pagina_pacientes.winfo_height(), pilha._conteudo.winfo_height()
)
assert pilha.fechar_ultima() is base
root.update()
assert base.winfo_ismapped(), "a página-base deve reaparecer quando não houver página ativa"
barra = BarraLateral(
    root, [("CLÍNICA", [(f"•", f"Opção {i}", lambda: None) for i in range(24)])],
    ("⚙️", "Configurações", lambda: None), persistir=False
)
# A navegação deve começar abaixo da faixa e terminar antes do limite inferior.
# Exercita o mesmo método usado na inicialização real do NutriLab.
import main
import sys
# O main instala um hook que escreve em arquivo; restaure o hook padrão
# para que falhas do subprocesso apareçam no stderr do teste pai.
sys.excepthook = sys.__excepthook__
from types import SimpleNamespace
app_teste = SimpleNamespace(menu_lateral=barra)
main.AppClinica._posicionar_menu_lateral_abaixo_status(app_teste)
root.update()
assert status_bar.winfo_y() == 0
assert status_bar.winfo_height() == 24
assert status_bar.winfo_width() == root.winfo_width()
assert barra.winfo_y() >= status_bar.winfo_height()
assert barra.winfo_y() + barra.winfo_height() <= root.winfo_height()
barra.definir_fixa(True)
pump_animacao()
assert int(barra.cget("width")) == int(barra.EXPANDIDA), (
    barra.cget("width"), barra.winfo_width(),
    root.grid_columnconfigure(0)["minsize"]
)
assert getattr(barra, "_nutrilab_animacao_largura_erro", None) is None, repr(
    getattr(barra, "_nutrilab_animacao_largura_erro", None)
)
assert int(root.grid_columnconfigure(0)["minsize"]) == int(barra.EXPANDIDA)
barra.definir_fixa(False)
pump_animacao()
assert int(barra.cget("width")) == 58
assert int(root.grid_columnconfigure(0)["minsize"]) == 58
assert not barra.rolagem._scrollbar.grid_info(), "scrollbar deveria liberar a largura no modo recolhido"
# Mantém a barra fixada durante a asserção. Sem isso, o monitor de
# passagem do mouse a recolhe porque o ponteiro do teste permanece fora dela.
barra.definir_fixa(True)
pump_animacao()
assert barra.winfo_y() >= status_bar.winfo_height(), "menu expandido não pode cobrir a faixa superior"
assert barra.rolagem._scrollbar.grid_info(), "scrollbar deveria reaparecer no modo expandido"
barra.definir_fixa(False)
pump_animacao()
# Os formulários de mapa e fichas devem criar e fechar guias, não Toplevels.
from types import SimpleNamespace
from gestao_alimentar_ui import _PainelJanela
from mapa_ui import _Janela

class AppFake:
    def __init__(self, pilha):
        self.pilha = pilha
        self.area_principal = pilha.pagina_atual
    def abrir_painel_lateral(self, titulo, comando, largura=None):
        frame = self.pilha.abrir(titulo)
        self.area_principal = frame
        comando()
        return frame
    def fechar_painel_lateral(self, frame):
        self.area_principal = self.pilha.fechar(frame)

app = AppFake(pilha)
ficha = _PainelJanela(app, "Ficha técnica")
assert pilha.quantidade == 1
ficha.destroy()
assert pilha.quantidade == 0

mapa_dialogo = _Janela(SimpleNamespace(app=app), "Registro do mapa", "860x780")
assert pilha.quantidade == 1
mapa_dialogo.destroy()
assert pilha.quantidade == 0
# DialogoAssociacoesExames também deve ser uma guia lateral.
import os
import sqlite3
import tempfile
from contextlib import closing
from ambulatorial_ui import DialogoAssociacoesExames
fd, caminho_db = tempfile.mkstemp(suffix=".db")
os.close(fd)
try:
    with closing(sqlite3.connect(caminho_db)) as conn:
        conn.execute("CREATE TABLE Exames_Catalogo (id_exame TEXT, nome_amigavel TEXT)")
        conn.commit()
    dialogo_exames = DialogoAssociacoesExames(app, caminho_db)
    assert pilha.quantidade == 1
    dialogo_exames.destroy()
    assert pilha.quantidade == 0
finally:
    os.remove(caminho_db)

root.destroy()
"""
        raiz = Path(__file__).resolve().parents[1]
        resultado = subprocess.run(
            [sys.executable, "-c", codigo], cwd=raiz,
            env={**os.environ, "PYTHONPATH": str(raiz)},
            capture_output=True, text=True, timeout=40,
        )
        self.assertEqual(resultado.returncode, 0, resultado.stdout + resultado.stderr)

    def test_painel_real_e_compartilhado_entre_todas_as_frentes(self):
        import os
        import subprocess
        import sys
        from pathlib import Path

        codigo = r"""
import os, sqlite3, tempfile
import tkinter as tk
import customtkinter as ctk
from types import SimpleNamespace
import main
import sys
# Neste subprocesso de teste, deixe exceções visíveis no stderr do processo pai.
sys.excepthook = sys.__excepthook__
from mapa_ui import _Janela
from gestao_alimentar_ui import _PainelJanela
from ambulatorial_ui import DialogoAssociacoesExames

class AppPainelTeste(ctk.CTk):
    _descartar_paineis_edicao = main.AppClinica._descartar_paineis_edicao
    _entrar_modo_editor_mapa = main.AppClinica._entrar_modo_editor_mapa
    _sair_modo_editor_mapa = main.AppClinica._sair_modo_editor_mapa
    _layout_contem_painel = staticmethod(main.AppClinica._layout_contem_painel)
    _garantir_painel_edicao_visivel = main.AppClinica._garantir_painel_edicao_visivel
    _ajustar_sash_painel_edicao = main.AppClinica._ajustar_sash_painel_edicao
    _fixar_divisao_editor_mapa = main.AppClinica._fixar_divisao_editor_mapa
    _agendar_ajuste_editor_mapa = main.AppClinica._agendar_ajuste_editor_mapa
    _executar_ajuste_editor_mapa = main.AppClinica._executar_ajuste_editor_mapa
    _guardar_largura_painel_edicao = main.AppClinica._guardar_largura_painel_edicao
    abrir_painel_lateral = main.AppClinica.abrir_painel_lateral
    abrir_painel_modal = main.AppClinica.abrir_painel_modal
    fechar_painel_lateral = main.AppClinica.fechar_painel_lateral

    def __init__(self):
        super().__init__()
        self.geometry("1280x800")
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(1, weight=1)
        self._barra_status_conexao = ctk.CTkFrame(self, height=24)
        self._barra_status_conexao.grid(row=0, column=0, columnspan=2, sticky="ew")
        self.menu_lateral = ctk.CTkFrame(self)
        self.menu_lateral.fixa = False
        self.menu_lateral.EXPANDIDA = 260
        self.menu_lateral.RECOLHIDA = 72
        self.menu_lateral._abrir = lambda _fixa: None
        self.area_principal_host = ctk.CTkFrame(self)
        self.area_principal_host.grid(row=1, column=1, sticky="nsew")
        self._layout_principal = tk.PanedWindow(
            self.area_principal_host,
            orient=tk.HORIZONTAL,
            opaqueresize=True,
            sashwidth=8,
            sashrelief=tk.FLAT,
            borderwidth=0,
            relief=tk.FLAT,
        )
        self._layout_principal.pack(fill="both", expand=True)
        self._pagina_host = ctk.CTkFrame(self._layout_principal)
        self._pagina_host.pack_propagate(False)
        self._painel_edicao_host = ctk.CTkFrame(self._layout_principal, width=520)
        self._painel_edicao_host.pack_propagate(False)
        self._layout_principal.add(self._pagina_host, minsize=320, stretch="always")
        self._painel_edicao_frame = None
        self._painel_edicao_shell = None
        self._painel_edicao_pilha = []
        self._largura_painel_edicao = 520
        self._modo_editor_mapa = False
        self._ajuste_editor_mapa_pendente = False
        self._layout_principal.bind("<Configure>", self._agendar_ajuste_editor_mapa, add="+")
        self._layout_principal.bind("<ButtonRelease-1>", self._guardar_largura_painel_edicao, add="+")
        self._pagina_base = ctk.CTkFrame(self._pagina_host)
        self._pagina_base.pack(fill="both", expand=True)
        self.area_principal = self._pagina_base

    def _mostrar_falha_tela(self, titulo, erro):
        raise AssertionError(f"{titulo}: {erro}")

app = AppPainelTeste()
app.update()
# A ficha clínica (leito) precisa aparecer no painel direito.
leito = app.abrir_painel_lateral(
    "Registro do leito",
    lambda: ctk.CTkLabel(app.area_principal, text="Formulário do leito").pack(fill="x"),
    largura=520,
)
app.update()
paineis = tuple(app._layout_principal.panes())
identificadores_paineis = {str(painel) for painel in paineis}
assert str(app._pagina_host) in identificadores_paineis and str(app._painel_edicao_host) in identificadores_paineis, paineis
assert len(paineis) == 2, paineis
assert app._painel_edicao_host.winfo_width() >= 320
assert leito.winfo_ismapped()
assert leito.winfo_children(), "o conteúdo do formulário do leito não foi montado"

# A abertura do editor de leito deve ativar o modo 50/50 antes de criar a sidebar.
app.fechar_painel_lateral(leito)
app.update()
app._entrar_modo_editor_mapa()
leito = app.abrir_painel_lateral(
    "Registro do leito",
    lambda: ctk.CTkLabel(app.area_principal, text="Formulário do leito").pack(fill="both", expand=True),
    largura=760,
)
app.update()
largura_total = app._layout_principal.winfo_width()
posicao = app._layout_principal.sash_coord(0)[0]
esperado = largura_total // 2
assert abs(posicao - esperado) <= 5, (largura_total, posicao, esperado)
largura_pagina = app._pagina_host.winfo_width()
largura_painel = app._painel_edicao_host.winfo_width()
assert abs(largura_pagina - posicao) <= 5, (largura_pagina, posicao)
assert abs(largura_painel - (largura_total - posicao)) <= 5, (largura_painel, largura_total, posicao)
assert abs(leito.winfo_width() - (largura_painel - 16)) <= 8, (leito.winfo_width(), largura_painel)
# Um callback de largura fixa que já estivesse na fila não pode desfazer o 50/50.
app._ajustar_sash_painel_edicao()
app.update_idletasks()
posicao = app._layout_principal.sash_coord(0)[0]
assert abs(posicao - esperado) <= 5, (largura_total, posicao, esperado)
app.geometry("1600x900")
app.update()
app.update_idletasks()
app.update()
largura_total = app._layout_principal.winfo_width()
posicao = app._layout_principal.sash_coord(0)[0]
assert abs(posicao - largura_total // 2) <= 5, (largura_total, posicao)
assert int(app._layout_principal.cget("sashwidth")) == 0
app.fechar_painel_lateral(leito)
app.update()
assert not app._modo_editor_mapa

# Um painel-pai existente precisa ser suspenso e restaurado ao fechar um modal.
painel_pai = app.abrir_painel_lateral(
    "Painel principal",
    lambda: ctk.CTkLabel(app.area_principal, text="Conteúdo do painel-pai").pack(fill="x"),
    largura=520,
)
app.update()
assert painel_pai.winfo_ismapped() and painel_pai.winfo_children()
modal = app.abrir_painel_modal(
    "Editor da cozinha",
    lambda: ctk.CTkLabel(app.area_principal, text="Formulário da cozinha").pack(fill="x"),
    largura=760,
)
app.update()
assert modal.winfo_ismapped() and modal.winfo_children()
assert len(app._painel_edicao_pilha) == 1
app.fechar_painel_lateral(modal)
app.update()
assert app._painel_edicao_frame is painel_pai
assert painel_pai.winfo_ismapped()

# Adaptadores reais de Mapa e Gestão Alimentar devem usar o mesmo host.
app.fechar_painel_lateral(painel_pai)
form_mapa = _Janela(SimpleNamespace(app=app), "Registro do mapa", "860x780")
app.update()
assert form_mapa.winfo_ismapped()
form_mapa.destroy()
app.update()
form_cozinha = _PainelJanela(app, "Nova ficha técnica", largura=760)
app.update()
assert form_cozinha.winfo_ismapped()
# Um segundo editor criado a partir do frame da cozinha deve continuar no painel compartilhado.
detalhes_cozinha = _PainelJanela(form_cozinha, "Detalhes da produção", largura=560)
app.update()
assert detalhes_cozinha.winfo_ismapped()
assert len(app._painel_edicao_pilha) == 1
detalhes_cozinha.destroy()
app.update()
assert app._painel_edicao_frame is form_cozinha._painel_frame
assert form_cozinha.winfo_ismapped()
form_cozinha.destroy()
app.update()

# O módulo ambulatorial também usa o painel compartilhado, sem criar outro Toplevel.
fd, db = tempfile.mkstemp(suffix=".db")
os.close(fd)
try:
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE Exames_Catalogo (id_exame TEXT, nome_amigavel TEXT)")
    conn.commit()
    conn.close()
    associacoes = DialogoAssociacoesExames(app, db)
    app.update()
    assert associacoes.winfo_ismapped()
    associacoes.destroy()
    app.update()
finally:
    os.remove(db)

app.destroy()
"""
        raiz = Path(__file__).resolve().parents[1]
        resultado = subprocess.run(
            [sys.executable, "-c", codigo], cwd=raiz,
            env={**os.environ, "PYTHONPATH": str(raiz)},
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(resultado.returncode, 0, resultado.stdout + resultado.stderr)

    def test_editores_de_todas_as_frentes_usam_o_painel_lateral_compartilhado(self):
        from pathlib import Path
        raiz = Path(__file__).resolve().parents[1]
        main = (raiz / "main.py").read_text(encoding="utf-8")
        self.assertIn("def _garantir_painel_edicao_visivel", main)
        self.assertIn("def _ajustar_sash_painel_edicao", main)
        self.assertIn("def abrir_painel_lateral(self, titulo, comando, _preservar_pai=False, largura=None)", main)
        for nome in ("mapa_ui.py", "gestao_alimentar_ui.py", "ambulatorial_ui.py",
                     "condutas_alta_ui.py", "pep_evolucao_ui.py"):
            fonte = (raiz / nome).read_text(encoding="utf-8")
            self.assertIn("abrir_painel_", fonte, nome)
        self.assertIn("largura=760", (raiz / "gestao_alimentar_ui.py").read_text(encoding="utf-8"))
        self.assertIn("largura=620", (raiz / "pep_evolucao_ui.py").read_text(encoding="utf-8"))
        evolucao = (raiz / "pep_evolucao_ui.py").read_text(encoding="utf-8")
        self.assertIn("self.app.abrir_painel_modal(", evolucao)
        self.assertNotIn("_preservar_pai=True", evolucao)

    def test_fontes_de_interface_nao_criam_janelas_secundarias(self):
        from pathlib import Path
        raiz = Path(__file__).resolve().parents[1]
        for nome in ("main.py", "ambulatorial_ui.py", "mapa_ui.py",
                     "gestao_alimentar_ui.py", "condutas_alta_ui.py"):
            fonte = (raiz / nome).read_text(encoding="utf-8")
            if nome == "mapa_ui.py":
                # Somente preparação e substituição usam Toplevel; a edição do leito
                # permanece no painel lateral compartilhado.
                self.assertEqual(fonte.count("ctk.CTkToplevel"), 2)
                trecho_edicao = fonte.split("def _editar(self, id_leito=None):", 1)[1].split(
                    "def _atalho_editar", 1
                )[0]
                self.assertNotIn("ctk.CTkToplevel", trecho_edicao)
                self.assertIn("class DialogPreparacoesSuplemento(ctk.CTkToplevel)", fonte)
                self.assertIn("class DialogSubstituirSuplemento(ctk.CTkToplevel)", fonte)
                self.assertIn("class DialogCurvasOMS(ctk.CTkFrame)", fonte)
            else:
                self.assertNotIn("CTkToplevel", fonte, f"{nome} ainda abre janela secundária")

    def test_barra_e_renderizada_em_canvas_sem_widgets_recriados_por_item(self):
        from pathlib import Path
        fonte = (Path(__file__).resolve().parents[1] / "navegacao_ui.py").read_text(encoding="utf-8")
        self.assertIn("class BarraLateral(ctk.CTkFrame):", fonte)
        self.assertIn("self.canvas = tk.Canvas(", fonte)
        self.assertIn("self.rodape_canvas = tk.Canvas(", fonte)
        self.assertIn("canvas.create_polygon(", fonte)
        self.assertIn("canvas.create_text(", fonte)
        self.assertNotIn("ui_motion.animar_cor_texto", fonte)
        self.assertNotIn("ui_motion.animar_largura", fonte)
        self.assertNotIn("ctk.CTkButton(", fonte)

    def test_dimensoes_padronizadas_da_barra(self):
        self.assertEqual(BarraLateral.RECOLHIDA, 58)
        self.assertEqual(BarraLateral.EXPANDIDA, 250)

    def test_animacao_de_largura_e_curta_e_tem_curva_de_saida(self):
        self.assertEqual(BarraLateral.DURACAO_ABERTURA_MS, 160)
        self.assertEqual(BarraLateral.PASSOS_ABERTURA, 10)
        self.assertEqual(BarraLateral._calcular_largura(58, 250, 0), 58)
        self.assertEqual(BarraLateral._calcular_largura(58, 250, 1), 250)
        meio = BarraLateral._calcular_largura(58, 250, 0.5)
        self.assertGreater(meio, 58)
        self.assertLess(meio, 250)

    def test_inverter_abertura_cancela_animacao_anterior(self):
        from pathlib import Path
        fonte = (Path(__file__).resolve().parents[1] / "navegacao_ui.py").read_text(encoding="utf-8")
        metodo = fonte.split("    def _abrir(self, aberta):", 1)[1].split(
            "    def _item_do_evento", 1
        )[0]
        self.assertIn("self.after_cancel(self._animacao_largura_id)", metodo)
        self.assertIn("self._animacao_alvo != aberta", metodo)

    def test_icones_e_rotulos_preservam_o_layout_compacto_e_expandido(self):
        self.assertEqual(BarraLateral._texto_item("👥", "Pacientes", False), "👥")
        self.assertEqual(
            BarraLateral._texto_item("👥", "Pacientes", True),
            "👥    Pacientes"
        )
        import inspect
        fonte = inspect.getsource(BarraLateral._desenhar_menu)
        self.assertIn("y + 17", fonte)
        self.assertIn('anchor="center" if not self._rotulos_abertos else "w"', fonte)
        self.assertIn('self._texto_item(', fonte)
        self.assertIn('item["icone"], texto, self._rotulos_abertos', fonte)

    def test_redesenho_reutiliza_itens_persistentes_sem_limpar_canvas(self):
        from pathlib import Path
        fonte = (Path(__file__).resolve().parents[1] / "navegacao_ui.py").read_text(encoding="utf-8")
        for nome, proximo in (
            ("_desenhar_topo", "_desenhar_menu"),
            ("_desenhar_menu", "_desenhar_rodape"),
            ("_desenhar_rodape", "_alternar_scrollbar"),
        ):
            metodo = fonte.split("    def " + nome + "(", 1)[1].split(
                "    def " + proximo + "(", 1
            )[0]
            self.assertNotIn('delete("all")', metodo)
            self.assertIn(".coords(", metodo)
            self.assertIn(".itemconfigure(", metodo)
        self.assertIn("self._topo_itens_canvas = {}", fonte)
        self.assertIn("self._menu_itens_canvas = []", fonte)
        self.assertIn("self._rodape_itens_canvas = {}", fonte)

    def test_scrollbar_oculta_recolhida_e_reaparece_expandida(self):
        from pathlib import Path
        fonte = (Path(__file__).resolve().parents[1] / "navegacao_ui.py").read_text(encoding="utf-8")
        self.assertIn("self.scrollbar.grid()", fonte)
        self.assertIn("self.scrollbar.grid_remove()", fonte)
        self.assertIn("self.canvas.yview_scroll", fonte)

    def test_fixacao_define_largura_da_coluna_e_persiste_preferencia(self):
        app = Mock()
        salvar = Mock()
        barra = SimpleNamespace(
            fixa=False, app=app, EXPANDIDA=250, RECOLHIDA=58,
            _largura_coluna_atual=58, _coluna_em_animacao=False,
            _ler_preferencias=lambda: {"aparencia": "system"},
            _salvar_preferencias=salvar, _abrir=Mock(),
        )
        BarraLateral.definir_fixa(barra, True)
        app.grid_columnconfigure.assert_not_called()
        self.assertTrue(barra._coluna_em_animacao)
        self.assertEqual(barra._largura_coluna_atual, 58)
        self.assertTrue(salvar.call_args.args[0]["barra_fixa"])
        barra._abrir.assert_called_once_with(True)

    def test_pagina_base_e_desempacotada_antes_da_primeira_pagina_real(self):
        base = WidgetFake()
        base.packed = True  # estado inicial real da pilha: placeholder visível
        pilha = SimpleNamespace(
            _ativa=base, _base=base, _conteudo=WidgetFake(), _titulo="",
            _paginas=OrderedDict(), _ultima_pagina_criada=False,
        )
        preparar_pilha_simulada(pilha)
        with patch.object(
            navegacao_ui.ctk, "CTkFrame",
            side_effect=lambda *_a, **_k: WidgetFake()
        ):
            pagina = PilhaAbasLaterais.abrir(pilha, "Visão geral")
            self.assertFalse(base.packed)
            self.assertTrue(pagina.packed)
            self.assertIs(pilha._ativa, pagina)

            PilhaAbasLaterais.fechar(pilha, pagina)
            self.assertTrue(base.packed)

    def test_pilha_reutiliza_a_mesma_pagina_e_atualiza_sem_remontar(self):
        base = WidgetFake()
        conteudo = WidgetFake()
        pilha = SimpleNamespace(
            _ativa=base, _base=base, _conteudo=conteudo, _titulo="",
            _paginas=OrderedDict(), _ultima_pagina_criada=False,
        )
        preparar_pilha_simulada(pilha)
        with patch.object(navegacao_ui.ctk, "CTkFrame", side_effect=lambda *_a, **_k: WidgetFake()):
            pacientes = PilhaAbasLaterais.abrir(pilha, "Pacientes")
            self.assertTrue(PilhaAbasLaterais.ultima_pagina_criada.fget(pilha))
            atualizador = Mock()
            pausar = Mock()
            self.assertTrue(PilhaAbasLaterais.registrar_ciclo_vida(
                pilha, "Pacientes", ao_reativar=atualizador, ao_ocultar=pausar
            ))

            mapa = PilhaAbasLaterais.abrir(pilha, "Mapa Nutricional")
            self.assertFalse(pacientes.packed)
            self.assertFalse(pacientes.destroyed)
            self.assertTrue(mapa.packed)
            pausar.assert_called_once_with()

            pacientes_reutilizados = PilhaAbasLaterais.abrir(pilha, "Pacientes")
            self.assertIs(pacientes_reutilizados, pacientes)
            self.assertFalse(PilhaAbasLaterais.ultima_pagina_criada.fget(pilha))
            self.assertTrue(pacientes.packed)
            self.assertFalse(pacientes.destroyed)
            self.assertTrue(PilhaAbasLaterais.reativar_pagina_atual(pilha))
            atualizador.assert_called_once_with()

    def test_pagina_contextual_e_descartada_sem_perder_pagina_pai(self):
        base = WidgetFake()
        pilha = SimpleNamespace(
            _ativa=base, _base=base, _conteudo=WidgetFake(), _titulo="",
            _paginas=OrderedDict(), _ultima_pagina_criada=False,
        )
        preparar_pilha_simulada(pilha)
        with patch.object(navegacao_ui.ctk, "CTkFrame", side_effect=lambda *_a, **_k: WidgetFake()):
            pacientes = PilhaAbasLaterais.abrir(pilha, "Pacientes")
            perfil = PilhaAbasLaterais.abrir(pilha, "Perfil do paciente", cache=False)
            self.assertFalse(pacientes.packed)
            self.assertFalse(pacientes.destroyed)
            self.assertFalse(perfil._nutrilab_cacheada)

            voltar = PilhaAbasLaterais.abrir(pilha, "Pacientes")
            self.assertIs(voltar, pacientes)
            self.assertTrue(perfil.destroyed)
            self.assertTrue(pacientes.packed)

    def test_cache_de_paginas_tem_limite_e_remove_a_mais_antiga(self):
        base = WidgetFake()
        pilha = SimpleNamespace(
            _ativa=base, _base=base, _conteudo=WidgetFake(), _titulo="",
            _paginas=OrderedDict(), _ultima_pagina_criada=False,
        )
        limite_original = PilhaAbasLaterais.MAX_PAGINAS_CACHE
        try:
            PilhaAbasLaterais.MAX_PAGINAS_CACHE = 2
            preparar_pilha_simulada(pilha)
            with patch.object(navegacao_ui.ctk, "CTkFrame", side_effect=lambda *_a, **_k: WidgetFake()):
                primeira = PilhaAbasLaterais.abrir(pilha, "Primeira")
                descarte = Mock()
                primeira._nutrilab_ao_descartar = descarte
                PilhaAbasLaterais.abrir(pilha, "Segunda")
                PilhaAbasLaterais.abrir(pilha, "Terceira")
                self.assertTrue(primeira.destroyed)
                descarte.assert_called_once_with()
                self.assertIsNone(primeira._nutrilab_ao_descartar)
                self.assertEqual(list(pilha._paginas), ["Segunda", "Terceira"])
        finally:
            PilhaAbasLaterais.MAX_PAGINAS_CACHE = limite_original

    def test_limpar_descarta_todas_as_paginas_preservadas(self):
        base = WidgetFake()
        pilha = SimpleNamespace(
            _ativa=base, _base=base, _conteudo=WidgetFake(), _titulo="",
            _paginas=OrderedDict(), _ultima_pagina_criada=False,
        )
        preparar_pilha_simulada(pilha)
        with patch.object(navegacao_ui.ctk, "CTkFrame", side_effect=lambda *_a, **_k: WidgetFake()):
            primeira = PilhaAbasLaterais.abrir(pilha, "Primeira")
            segunda = PilhaAbasLaterais.abrir(pilha, "Segunda")
            ocultar = Mock()
            segunda._nutrilab_ao_ocultar = ocultar
            resultado = PilhaAbasLaterais.limpar(pilha)
        self.assertIs(resultado, base)
        ocultar.assert_called_once_with()
        self.assertTrue(primeira.destroyed)
        self.assertTrue(segunda.destroyed)
        self.assertEqual(pilha._paginas, {})
        self.assertTrue(base.packed)

    def test_fechar_pagina_notifica_ocultacao_antes_de_destruir(self):
        base = WidgetFake()
        pilha = SimpleNamespace(
            _ativa=base, _base=base, _conteudo=WidgetFake(), _titulo="",
            _paginas=OrderedDict(), _ultima_pagina_criada=False,
        )
        preparar_pilha_simulada(pilha)
        with patch.object(navegacao_ui.ctk, "CTkFrame", side_effect=lambda *_a, **_k: WidgetFake()):
            pagina = PilhaAbasLaterais.abrir(pilha, "Paciente contextual", cache=False)
        ocultar = Mock()
        descarte = Mock()
        pagina._nutrilab_ao_ocultar = ocultar
        pagina._nutrilab_ao_descartar = descarte
        PilhaAbasLaterais.fechar(pilha, pagina)
        ocultar.assert_called_once_with()
        descarte.assert_called_once_with()
        self.assertTrue(pagina.destroyed)

    def test_pilha_fecha_somente_a_pagina_principal_atual(self):
        base, pagina = WidgetFake(), WidgetFake()
        pilha = SimpleNamespace(_ativa=pagina, _base=base, _titulo="Mapa")
        preparar_pilha_simulada(pilha)
        pilha.fechar = lambda frame: PilhaAbasLaterais.fechar(pilha, frame)
        resultado = PilhaAbasLaterais.fechar_ultima(pilha)
        self.assertIs(resultado, base)
        self.assertTrue(pagina.destroyed)
        self.assertTrue(base.packed)
        self.assertEqual(PilhaAbasLaterais.quantidade.fget(pilha), 0)

    def test_pilha_nao_expoe_navegacao_de_historico(self):
        from pathlib import Path
        raiz = Path(__file__).resolve().parents[1]
        fonte = (raiz / "navegacao_ui.py").read_text(encoding="utf-8")
        classe = fonte[fonte.index("class PilhaAbasLaterais"):]
        self.assertNotIn("self._nav", classe)
        self.assertNotIn("self._abas", classe)
        self.assertIn("MAX_PAGINAS_CACHE = 4", classe)
        self.assertIn("self._paginas = OrderedDict()", classe)
        self.assertIn("def registrar_ciclo_vida(", classe)



    def test_painel_edicao_tem_largura_minima_e_modal_restauravel(self):
        from pathlib import Path
        raiz = Path(__file__).resolve().parents[1]
        fonte = (raiz / "main.py").read_text(encoding="utf-8")
        self.assertIn("tk.PanedWindow(", fonte)
        self.assertIn("opaqueresize=True", fonte)
        self.assertIn("sash_place(", fonte)
        self.assertIn("minsize=320", fonte)
        self.assertIn("def abrir_painel_modal", fonte)
        self.assertIn("self._painel_edicao_pilha.append", fonte)
        self.assertIn("anterior.pack(fill=\"both\", expand=True)", fonte)

    def test_formulario_leito_reorganiza_controles_e_imagens_na_sidebar(self):
        from pathlib import Path

        raiz = Path(__file__).resolve().parents[1]
        fonte = (raiz / "mapa_ui.py").read_text(encoding="utf-8")
        inicio = fonte.index('self.seg_acomp = self._seg(l, "Acompanhante?"')
        fim = fonte.index('q = self._secao("Antropometria")', inicio)
        identificacao = fonte[inicio:fim]
        idade = identificacao.index('self.e_meses = self._reg(ctk.CTkEntry(l, width=45))')
        nova_linha = identificacao.index("l = self._linha(q)", idade)
        sexo = identificacao.index('self.seg_sexo = self._seg(l, "Sexo"', nova_linha)
        cor = identificacao.index('self.seg_cor = self._seg(l, "Cor"', sexo)
        self.assertLess(idade, nova_linha)
        self.assertLess(nova_linha, sexo)
        self.assertLess(sexo, cor)
        self.assertIn("self._linhas_layout_fixo.append(f)", fonte)
        self.assertIn("def _aplicar_layout_fixo_linhas", fonte)
        self.assertIn("self._wraplength_fixo", fonte)
        self.assertNotIn("vertical = requerida > max(1, largura - 8)", fonte)
        self.assertNotIn('f.bind("<Configure>"', fonte)
        # O visualizador ampliado pertence à subguia e preserva a proporção original.
        viewer = fonte[fonte.index("    def _mostrar_escala(self, tipo):"):fonte.index("    def _fi_mudou(self, valor):")]
        self.assertIn("imagem.thumbnail(tamanho, Image.Resampling.LANCZOS)", viewer)
        self.assertIn("class DialogCurvasOMS(ctk.CTkFrame)", fonte)
        self.assertNotIn("class DialogCurvasOMS(ctk.CTkToplevel)", fonte)

        # As prévias são dimensionadas uma vez pela largura fixa da ficha e preservam a proporção.
        previa = fonte[fonte.index("    def _carregar_previa_escala(self, quadro, tipo, placeholder):"):fonte.index("    def _mostrar_escala(self, tipo):")]
        self.assertIn("largura_disponivel = max(220, self._largura_conteudo_fixa - 48)", previa)
        self.assertIn("altura_disponivel = 210", previa)
        self.assertNotIn('placeholder.bind("<Configure>"', previa)
        self.assertIn("largura = min(largura_disponivel, imagem_original.width)", previa)
        self.assertIn("largura * imagem_original.height / max(1, imagem_original.width)", previa)
        self.assertIn("imagem_original.copy()", previa)
        self.assertIn("miniatura.thumbnail((largura, altura), Image.Resampling.LANCZOS)", previa)
        self.assertNotIn("tamanho = (min(480, largura), 112)", previa)

        # A classe OMS é um overlay na área esquerda; o método de abertura apenas a instancia.
        curvas = fonte[fonte.index("class DialogCurvasOMS(ctk.CTkFrame)"):]
        self.assertIn('self.place(relx=0, rely=0, relwidth=1, relheight=1)', curvas)
        self.assertIn("self._canvas = canvas", curvas)
        abrir_curvas = fonte[fonte.index("    def _abrir_curvas_oms(self):"):fonte.index("    def _atualizar_meta_energetica", fonte.index("    def _abrir_curvas_oms(self):"))]
        self.assertIn('area_esquerda = getattr(app, "_pagina_host", None)', abrir_curvas)
        self.assertIn("DialogCurvasOMS(", abrir_curvas)


if __name__ == "__main__":
    unittest.main()
