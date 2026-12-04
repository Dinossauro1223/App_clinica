"""Regressões do layout da tela inicial e da faixa de status do NutriLab."""
import os
import subprocess
import sys
import unittest
from pathlib import Path


class TestLayoutTelaInicial(unittest.TestCase):
    def test_faixa_status_fica_no_topo_em_todas_as_transicoes(self):
        codigo = r"""
import tkinter as tk
import customtkinter as ctk
import faulthandler
faulthandler.enable()
print("TEST_LAYOUT: import main", flush=True)
import main
from navegacao_ui import BarraLateral, PilhaAbasLaterais

class TelaBoasVindasTeste:
    def __init__(self, master, ao_entrar):
        self.frame = ctk.CTkFrame(master, fg_color="transparent")
        self.canvas = tk.Canvas(self.frame, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
    def parar(self):
        pass

tela_original = main.TelaBoasVindas
main.TelaBoasVindas = TelaBoasVindasTeste

class AppTeste(ctk.CTk):
    tela_inicial = main.AppClinica.tela_inicial
    _entrar_na_area_inicial = main.AppClinica._entrar_na_area_inicial
    _posicionar_menu_lateral_abaixo_status = main.AppClinica._posicionar_menu_lateral_abaixo_status

    def __init__(self):
        super().__init__()
        self.geometry("1000x720")
        self.grid_rowconfigure(0, weight=0)
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)

        self._barra_status_conexao = ctk.CTkFrame(self, height=24, corner_radius=0)
        self._barra_status_conexao.grid(row=0, column=0, columnspan=2, sticky="ew")
        self._barra_status_conexao.grid_propagate(False)

        self.area_principal_host = ctk.CTkFrame(self, corner_radius=10)
        self.area_principal_host.grid(row=1, column=1, padx=20, pady=20, sticky="nsew")
        self._layout_principal = ctk.CTkFrame(self.area_principal_host)
        self._layout_principal.pack(fill="both", expand=True)
        pagina_host = ctk.CTkFrame(self._layout_principal)
        pagina_host.pack(fill="both", expand=True)
        self._pilha_abas_laterais = PilhaAbasLaterais(pagina_host)
        self._pilha_abas_laterais.pack(fill="both", expand=True)
        self.area_principal = self._pilha_abas_laterais.pagina_atual

        self.menu_lateral = BarraLateral(
            self, [("CLÍNICA", [("👥", "Pacientes", lambda: None)])],
            ("⚙️", "Configurações", lambda: None), persistir=False
        )
        self._descartar_paineis_edicao = lambda: None
        self.limpar_area_principal = lambda: None
        self.abrir_pagina_principal = lambda titulo, comando: None
        self._confirmar_saida_inicial = lambda evento=None: None

app = AppTeste()
print("TEST_LAYOUT: app criado", flush=True)
try:
    # Tela inicial: faixa na linha 0 e conteúdo expandido na linha 1.
    app.tela_inicial()
    print("TEST_LAYOUT: tela inicial montada", flush=True)
    app.update_idletasks()
    app.update()
    info = app.area_principal_host.grid_info()
    assert int(info["row"]) == 1, info
    assert int(info["column"]) == 0, info
    assert int(info["columnspan"]) == 2, info
    assert app._barra_status_conexao.winfo_y() == 0
    assert app._barra_status_conexao.winfo_height() == 24
    assert app._barra_status_conexao.winfo_width() == app.winfo_width()
    assert app.area_principal_host.winfo_y() >= 24
    assert app.area_principal_host.winfo_height() >= app.winfo_height() - 60
    assert app._tela_boas_vindas.canvas.winfo_height() >= app.winfo_height() - 60

    # Maximizar/restaurar ou alterar tamanho não pode reintroduzir a sobreposição.
    app.geometry("1180x860")
    print("TEST_LAYOUT: geometria redimensionada", flush=True)
    app.update_idletasks()
    app.update()
    assert app._barra_status_conexao.winfo_y() == 0
    assert app.area_principal_host.winfo_y() >= 24
    assert app._tela_boas_vindas.canvas.winfo_height() >= app.winfo_height() - 60

    # Ao entrar em um módulo, a navegação também começa abaixo da faixa.
    try:
        app._entrar_na_area_inicial("clinica")
    except BaseException:
        import traceback
        traceback.print_exc()
        raise
    print("TEST_LAYOUT: modulo ativado", flush=True)
    app.update_idletasks()
    app.update()
    info = app.area_principal_host.grid_info()
    assert int(info["row"]) == 1, info
    assert int(info["column"]) == 1, info
    assert int(info["columnspan"]) == 1, info
    assert app._barra_status_conexao.winfo_y() == 0
    assert app.menu_lateral.winfo_manager() == "place"
    assert app.menu_lateral.winfo_y() == 24
    assert app.menu_lateral.winfo_y() + app.menu_lateral.winfo_height() <= app.winfo_height()
finally:
    print("TEST_LAYOUT: destruindo janela", flush=True)
    app.destroy()
    main.TelaBoasVindas = tela_original
"""
        raiz = Path(__file__).resolve().parents[1]
        resultado = subprocess.run(
            [sys.executable, "-X", "faulthandler", "-u", "-c", codigo],
            cwd=raiz,
            env={**os.environ, "PYTHONPATH": str(raiz), "NUTRILAB_MODO_TESTE": "1"},
            capture_output=True,
            text=True,
            timeout=45,
        )
        self.assertEqual(
            resultado.returncode, 0,
            f"Subprocesso de layout terminou com código {resultado.returncode}.\\n"
            f"STDOUT:\\n{resultado.stdout}\\nSTDERR:\\n{resultado.stderr}"
        )


if __name__ == "__main__":
    unittest.main()
