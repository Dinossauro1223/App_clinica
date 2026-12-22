"""Testes das preferências locais exibidas pela tela de Configurações."""
import ast
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import configuracoes_ui as cfg
import tema


class TestPreferenciasConfiguracoes(unittest.TestCase):
    def test_opcoes_de_aparencia_sao_mapeadas(self):
        self.assertEqual(cfg.ConfiguracoesUI.OPCOES, {
            "Claro": "Light", "Escuro": "Dark", "Sistema": "System"
        })

    def test_qr_code_tem_alto_contraste_nos_dois_modos(self):
        # Confere as duas imagens sem depender de um display Tk.
        with mock.patch.object(cfg.qrcode, "QRCode") as qr_cls, \
             mock.patch.object(cfg.ctk, "CTkImage", return_value=object()) as imagem_ctk:
            qr = qr_cls.return_value
            qr.make_image.return_value.get_image.side_effect = [object(), object()]
            resultado = cfg.ConfiguracoesUI._imagem_qr("http://127.0.0.1:8765", tamanho=32)

        self.assertIsNotNone(resultado)
        self.assertEqual(qr.make_image.call_count, 2)
        chamadas = [chamada.kwargs for chamada in qr.make_image.call_args_list]
        self.assertEqual(chamadas[0], {
            "fill_color": tema.cor_atual(tema.VERDE_ESC, modo="light"),
            "back_color": tema.cor_atual(tema.BRANCO, modo="light"),
        })
        self.assertEqual(chamadas[1], {
            "fill_color": tema.cor_atual(tema.QR_MODULO, modo="dark"),
            "back_color": tema.cor_atual(tema.BRANCO, modo="dark"),
        })
        imagem_ctk.assert_called_once()
        args = imagem_ctk.call_args.kwargs
        self.assertEqual(args["size"], (32, 32))

    def test_configuracoes_admin_tem_grupos_e_blocos_recolhiveis(self):
        codigo = Path(cfg.__file__).read_text(encoding="utf-8")
        self.assertIn("def _grupo", codigo)
        self.assertIn("def _recolher_cards_config", codigo)
        for grupo in ("Contas e permissões", "Configurações clínicas", "Equipe de atendimento",
                      "Refeições e custos", "Dados e recuperação"):
            self.assertIn(grupo, codigo)
        self.assertIn("card_aberto=None", codigo)

    def test_perfis_de_contas_compartilhadas_incluem_cozinha(self):
        self.assertEqual(cfg.PERFIS_COMPARTILHADOS, {
            "Copa": "copa", "Cozinha": "estoque_cozinha", "Almoxarifado": "estoque_almox"
        })
        codigo = Path(cfg.__file__).read_text(encoding="utf-8")
        self.assertIn("estoque_cozinha", codigo)
        self.assertIn("def _criar_conta_compartilhada", codigo)
        self.assertIn("def _atualizar_contas_compartilhadas", codigo)
        self.assertIn("def _alterar_estado_conta", codigo)
        self.assertIn("def _redefinir_senha_conta", codigo)

    def test_contas_compartilhadas_usam_api_http_sem_acesso_direto_ao_mobile_db(self):
        codigo = Path(cfg.__file__).read_text(encoding="utf-8")
        arvore = ast.parse(codigo)
        classe = next(
            no for no in arvore.body
            if isinstance(no, ast.ClassDef) and no.name == "ConfiguracoesUI"
        )
        nomes = (
            "_criar_conta_compartilhada",
            "_atualizar_contas_compartilhadas",
            "_alterar_estado_conta",
            "_redefinir_senha_conta",
        )
        metodos = {}
        for nome in nomes:
            encontrados = [
                no for no in classe.body
                if isinstance(no, ast.FunctionDef) and no.name == nome
            ]
            self.assertEqual(
                len(encontrados), 1,
                "%s não pode ter implementações duplicadas que se sobrescrevam" % nome,
            )
            metodos[nome] = ast.get_source_segment(codigo, encontrados[0])

        bloco = "".join(metodos.values())
        self.assertIn('api.post(', metodos["_criar_conta_compartilhada"])
        self.assertIn('"admin/usuarios"', metodos["_criar_conta_compartilhada"])
        self.assertIn('"admin/usuarios/" + str(int(uid))', metodos["_alterar_estado_conta"])
        self.assertIn('{"ativo": bool(ativo)}', metodos["_alterar_estado_conta"])
        self.assertIn('{"senha": senha}', metodos["_redefinir_senha_conta"])
        for nome, metodo in metodos.items():
            self.assertIn("ui_workers.executar_em_segundo_plano", metodo)
            for acesso_direto in (
                "servidor_mobile.conectar(",
                "servidor_mobile.LOCK",
                "servidor_mobile.preparar_banco(",
                "servidor_mobile.criar_usuario(",
                "servidor_mobile.definir_senha(",
                "sqlite3.connect(",
            ):
                self.assertNotIn(acesso_direto, metodo)

        inicio_conexao = codigo.index(
            "    def _conectar_servidor_contas_compartilhadas(self):"
        )
        fim_conexao = codigo.index("\n    def ", inicio_conexao + 8)
        bloco_conexao = codigo[inicio_conexao:fim_conexao]
        self.assertIn("abrir_dialogo_conexao_http(", bloco_conexao)
        self.assertIn('getattr(getattr(self.app, "mapa", None), "db", None)', bloco_conexao)
        self.assertNotIn("tela_mobile", bloco_conexao)

    def test_horarios_e_custos_de_refeicao_sao_locais_e_mobile_e_opcional(self):
        codigo = Path(cfg.__file__).read_text(encoding="utf-8")
        arvore = ast.parse(codigo)
        classe = next(
            no for no in arvore.body
            if isinstance(no, ast.ClassDef) and no.name == "ConfiguracoesUI"
        )
        metodos = [
            no for no in classe.body
            if isinstance(no, ast.FunctionDef) and no.name == "_precos_refeicoes"
        ]
        self.assertEqual(
            len(metodos), 1,
            "A configuração de custos por refeição não pode ter métodos duplicados."
        )
        horarios = codigo.split("    def _refeicoes(self, raiz):", 1)[1].split(
            "    def _precos_refeicoes(self, raiz):", 1
        )[0]
        custos = codigo.split("    def _precos_refeicoes(self, raiz):", 1)[1].split(
            "    def _backups(self, raiz):", 1
        )[0]
        self.assertIn("import refeicoes_db as rdb", codigo)
        self.assertIn("rdb.listar_janelas(db_path)", horarios)
        self.assertIn("rdb.salvar_janela(db_path", horarios)
        self.assertIn("rdb.remover_janela(db_path", horarios)
        self.assertIn("Publicar no Mobile (opcional)", horarios)
        self.assertIn("rdb.listar_precos_refeicoes(db_path)", custos)
        self.assertIn("rdb.salvar_preco_refeicao(db_path", custos)
        self.assertIn("rdb.remover_preco_refeicao(db_path", custos)
        self.assertIn("Publicar no Mobile (opcional)", custos)
        self.assertNotIn("Conecte uma conta Administrador", horarios)
        self.assertNotIn("Conecte uma conta Administrador", custos)

    def test_contas_compartilhadas_nao_gravam_senha_ou_token_na_configuracao(self):
        codigo = Path(cfg.__file__).read_text(encoding="utf-8")
        inicio = codigo.index("    def _contas_compartilhadas(self, raiz):")
        fim = codigo.index("    def _aplicar_escala_fonte(self, valor):", inicio)
        bloco = codigo[inicio:fim]
        inicio_sessao = codigo.index("    def _sessao_api_contas_compartilhadas(self):")
        fim_sessao = codigo.index(
            "    def _contas_compartilhadas_widgets_disponiveis(self):",
            inicio_sessao,
        )
        bloco_sessao = codigo[inicio_sessao:fim_sessao]
        self.assertIn('getattr(self.app, "_sessao_api_mobile", None)', bloco_sessao)
        self.assertIn("return sessao.cliente", bloco_sessao)
        self.assertIn("self.conta_senha.delete(0, \"end\")", bloco)
        self.assertNotIn("senha_admin", bloco)
        self.assertNotIn("CAMINHO", bloco)
        self.assertNotIn("json.dump", bloco)

    def test_escala_de_interface_tem_faixa_acessivel_e_persistencia(self):
        codigo = Path(tema.__file__).read_text(encoding="utf-8")
        self.assertIn("set_widget_scaling", codigo)
        tela = Path(cfg.__file__).read_text(encoding="utf-8")
        self.assertIn("escala_interface", tela)
        self.assertIn("range(80, 161, 10)", tela)

    def test_le_e_salva_preferencias_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "perfil" / "preferencias.json"
            with mock.patch.object(cfg, "CAMINHO", str(caminho)):
                self.assertEqual(cfg._ler(), {})
                self.assertTrue(cfg._salvar({"aparencia": "Dark"}))
                self.assertEqual(cfg._ler(), {"aparencia": "Dark"})
                dados = json.loads(caminho.read_text(encoding="utf-8"))
                self.assertEqual(dados["aparencia"], "Dark")

    def test_json_invalido_ou_arquivo_ausente_retorna_vazio(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "preferencias.json"
            with mock.patch.object(cfg, "CAMINHO", str(caminho)):
                self.assertEqual(cfg._ler(), {})
                caminho.write_text("{inválido", encoding="utf-8")
                self.assertEqual(cfg._ler(), {})


    def test_telas_carregadas_dinamicamente_estao_no_pacote_windows(self):
        raiz = Path(__file__).resolve().parents[1]
        spec = (raiz / "packaging" / "desktop" / "app_clinica.spec").read_text(encoding="utf-8")
        for modulo in ("configuracoes_ui", "caracteristicas_nutricionais_ui", "mobile_ui", "almox_ui",
                       "gestao_alimentar_ui", "inicio_ui", "nrs_ui", "avaliacao_ui", "pediatria_oms"):
            self.assertIn(f"'{modulo}'", spec, f"{modulo} precisa ser incluído no PyInstaller")
        self.assertIn("oms_lms_pediatricos.csv", spec)
        self.assertTrue((raiz / "data" / "references" / "oms" / "oms_lms_pediatricos.csv").is_file())
        self.assertIn("oms_classificacoes_pediatricas.json", spec)
        self.assertTrue((raiz / "data" / "references" / "oms" / "oms_classificacoes_pediatricas.json").is_file())

    def test_falha_de_escrita_retorna_false(self):
        with mock.patch.object(cfg.os, "makedirs", side_effect=OSError("sem permissão")):
            self.assertFalse(cfg._salvar({"aparencia": "Light"}))


    def test_configura_modo_de_progressao_enteral(self):
        codigo = Path(cfg.__file__).read_text(encoding="utf-8")
        self.assertIn("def _progressao_enteral", codigo)
        self.assertIn("pep_progressao_enteral_modo", codigo)
        self.assertIn("Percentual da meta", codigo)
        self.assertIn("almoço, jantar, desjejum, colação", codigo)

    def test_midias_personalizadas_nao_permite_substituir_imagens_das_escalas(self):
        codigo = Path(cfg.__file__).read_text(encoding="utf-8")
        self.assertIn('values=["Orientações"]', codigo)
        self.assertNotIn('values=["Escalas", "Orientações"]', codigo)
        self.assertIn('cat = "orientacoes"', codigo)

    def test_painel_de_midias_personalizadas_e_exibido_uma_unica_vez(self):
        codigo = Path(cfg.__file__).read_text(encoding="utf-8")
        arvore = ast.parse(codigo)
        classe = next(
            no for no in arvore.body
            if isinstance(no, ast.ClassDef) and no.name == "ConfiguracoesUI"
        )
        metodo = next(
            no for no in classe.body
            if isinstance(no, ast.FunctionDef) and no.name == "mostrar"
        )
        chamadas = [
            no for no in ast.walk(metodo)
            if isinstance(no, ast.Call)
            and isinstance(no.func, ast.Attribute)
            and no.func.attr == "_midias_personalizadas"
        ]
        self.assertEqual(
            len(chamadas), 1,
            "O painel de mídias personalizadas deve aparecer uma única vez nas configurações."
        )


if __name__ == "__main__":
    unittest.main()
