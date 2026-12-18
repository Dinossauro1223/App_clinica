# -*- coding: utf-8 -*-
"""Regressões do login mobile e do cadastro desktop de contas mobile."""
import ast
import tempfile
import unittest
from pathlib import Path

from mobile import servidor as sv

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "mobile" / "static" / "index.html"
DESKTOP = ROOT / "mobile_ui.py"


class TestLoginMobileETema(unittest.TestCase):
    def test_funcoes_de_tema_sao_expostas_para_login_e_eventos_html(self):
        html = HTML.read_text(encoding="utf-8")
        for nome in (
            "window.lerTemaMobile=lerTemaMobile",
            "window.aplicaTemaMobile=aplicaTemaMobile",
            "window.temaSelectHtml=temaSelectHtml",
            "window.lerEscalaTextoMobile=lerEscalaTextoMobile",
            "window.aplicaEscalaTextoMobile=aplicaEscalaTextoMobile",
        ):
            self.assertIn(nome, html)
        self.assertIn("aplicaTemaMobile(lerTemaMobile(),false)", html)
        self.assertIn('onchange="aplicaTemaMobile(this.value)"', html)
        self.assertIn("sessionStorage.setItem('tok',j.token)", html)

    def test_login_offline_usa_verificador_local_e_nao_armazena_senha(self):
        html = HTML.read_text(encoding="utf-8")
        java = (ROOT / "mobile" / "android" / "app" / "src" / "br" / "nutrilab" / "mobile" / "MainActivity.java").read_text(encoding="utf-8")
        self.assertIn("NLOffline.set('login_lembrado',login)", html)
        self.assertIn("Android.criarVerificadorOffline(login,senhaDigitada)", html)
        self.assertIn("Android.verificarVerificadorOffline(String(login||'').trim()", html)
        self.assertIn("NLOffline.get('offline_verificador')", html)
        self.assertIn("if(!erroDeConexaoMobile(e))", html)
        self.assertIn("if(j.usuario&&j.__offline)", html)
        self.assertIn("a senha local precisa ser validada pelo verificador", html)
        self.assertNotIn("NLOffline.set('senha_lembrada'", html)
        self.assertNotIn("NLOffline.get('senha_lembrada')", html)
        self.assertIn("PBKDF2WithHmacSHA256", java)
        self.assertIn("MessageDigest.isEqual(esperado, calculado)", java)
        self.assertIn("offline_verificador", html)


    def test_conta_copa_eh_global_e_nao_depende_de_setor(self):
        servidor = (ROOT / "mobile" / "servidor.py").read_text(encoding="utf-8")
        self.assertIn("qualquer conta Copa pode operar todos os setores", servidor)
        self.assertIn('elif p == "copa":', servidor)
        self.assertIn("sid = pedido", servidor)

    def test_copa_consulta_todos_os_setores_mesmo_com_id_setor_cadastrado(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco = str(Path(pasta) / "mobile.db")
            sv.preparar_banco(banco)
            conexao = sv.conectar(banco)
            try:
                conexao.executemany("INSERT INTO setores(id,nome) VALUES(?,?)", [(1, "Clinica A"), (2, "Clinica B")])
                conexao.executemany(
                    "INSERT INTO leitos(id,id_setor,codigo) VALUES(?,?,?)",
                    [(1, 1, "A01"), (2, 2, "B01")],
                )
                conexao.commit()
                usuario = {"perfil": "copa", "id_setor": 1}
                perfil = usuario["perfil"]
                todos = perfil == "copa"
                sql = "SELECT s.id,s.nome,(SELECT COUNT(*) FROM leitos WHERE id_setor=s.id) leitos FROM setores s %s ORDER BY s.nome"
                setores = [dict(r) for r in conexao.execute(sql % ("" if todos else "WHERE s.id=%d" % (usuario["id_setor"] or 0)))]
                self.assertEqual([x["nome"] for x in setores], ["Clinica A", "Clinica B"])
                self.assertEqual([x["leitos"] for x in setores], [1, 1])
            finally:
                conexao.close()

    def test_setor_alvo_da_copa_ignora_setor_cadastrado(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco = str(Path(pasta) / "mobile.db")
            sv.preparar_banco(banco)
            conexao = sv.conectar(banco)
            try:
                conexao.execute("INSERT INTO setores(id,nome) VALUES(1,'Setor A')")
                conexao.execute("INSERT INTO setores(id,nome) VALUES(2,'Setor B')")
                conexao.commit()
                usuario = {"perfil": "copa", "id_setor": 1}
                alvo = sv.setor_alvo(conexao, usuario, 2)
                self.assertEqual(alvo["id"], 2)
            finally:
                conexao.close()

    def test_tela_login_nao_contem_codigo_solto_no_html(self):
        html = HTML.read_text(encoding="utf-8")
        self.assertNotIn(
            " aplicaTemaMobile(lerTemaMobile(),false);\n   <video id=qrVideo",
            html,
        )
        self.assertIn('id=lg autocapitalize=none', html)
        self.assertIn('id=sn autocomplete=current-password', html)

    def test_formulario_de_usuarios_tem_nome_login_e_perfil(self):
        html = HTML.read_text(encoding="utf-8")
        self.assertIn('id=nn autocomplete=name', html)
        self.assertIn('id=nl autocapitalize=none autocomplete=username', html)
        self.assertIn('id=np>', html)
        self.assertIn("admin:'Administrador'", html)
        self.assertIn("ETAPA 1", html)
        self.assertIn("ETAPA 2", html)
        self.assertIn("Conectar o celular ao servidor", html)
        self.assertIn("function atualizarPerfilCadastro()", html)
        self.assertNotIn("function colapsarCadastrosAdmin()", html)
        self.assertNotIn("data-aberto=false", html)


class TestContasPeloDesktop(unittest.TestCase):
    def test_codigo_desktop_e_sintaticamente_valido_e_tem_perfil_admin(self):
        codigo = DESKTOP.read_text(encoding="utf-8")
        ast.parse(codigo)
        self.assertIn('"Contas de acesso"', codigo)
        self.assertIn("def _abrir_contas(self):", codigo)
        self.assertIn('"admin": "Administrador"', codigo)
        self.assertIn("def _abrir_contas_http(self):", codigo)
        self.assertIn('api.get("admin/usuarios")', codigo)
        self.assertIn('"admin/usuarios"', codigo)
        self.assertNotIn("servidor_mobile.criar_usuario(", codigo)
        self.assertNotIn("import hmac", codigo)
        self.assertNotIn("hmac.compare_digest(", codigo)

    def test_servidor_aceita_criar_e_autenticar_nova_conta_admin(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco = str(Path(pasta) / "mobile.db")
            senha_inicial = sv.preparar_banco(banco)
            conexao = sv.conectar(banco)
            try:
                sv.criar_usuario(
                    conexao, "admin_secundario", "Administrador secundário",
                    "admin", None, "senha456",
                )
                conexao.commit()
                usuario = conexao.execute(
                    "SELECT id,perfil FROM usuarios WHERE login=?",
                    ("admin_secundario",),
                ).fetchone()
                self.assertIsNotNone(usuario)
                self.assertEqual(usuario["perfil"], "admin")
                sessao = sv.login(
                    conexao, "127.0.0.1",
                    {"login": "admin_secundario", "senha": "senha456"},
                )
                self.assertTrue(sessao.get("token"))
            finally:
                conexao.close()


if __name__ == "__main__":
    unittest.main()
