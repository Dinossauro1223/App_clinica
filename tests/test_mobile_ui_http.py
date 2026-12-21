# -*- coding: utf-8 -*-
"""Contrato estático da primeira integração HTTP da tela Mobile do desktop."""
import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "mobile_ui.py"


class TestMobileUIDesktopHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = UI.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_tela_cria_sessao_http_no_objeto_principal_sem_persistir_token(self):
        helper = (ROOT / "mobile" / "desktop_api_dialog.py").read_text(encoding="utf-8")
        self.assertIn("obter_sessao_desktop_api(app, db_path)", self.source)
        self.assertIn("SessaoDesktopAPI", helper)
        self.assertIn('getattr(app, "_sessao_api_mobile", None)', helper)
        self.assertIn('setattr(app, "_sessao_api_mobile", sessao)', helper)
        self.assertIn("sessao.conectar(url, login, senha)", helper)
        self.assertIn("self.sessao_http.desconectar()", self.source)
        self.assertIn('show="*"', self.source)

    def test_envio_http_consulta_snapshot_e_preserva_confirmacao_humana(self):
        self.assertIn('api.get("admin/exportar", parametros={"data": iso})', self.source)
        self.assertIn("im.propostas_mapa(self.db, exportacao)", self.source)
        self.assertIn("messagebox.askyesno(\"Enviar mapa por HTTP\"", self.source)
        self.assertIn("enviar_mapa_http(", self.source)
        self.assertIn("ao_sucesso=propostas_recebidas", self.source)
        self.assertIn("ao_erro=falha_consulta", self.source)
        self.assertIn("O envio foi cancelado para evitar sobrescrever alterações não conferidas", self.source)

    def test_login_consulta_e_envio_sao_executados_fora_do_thread_grafico(self):
        self.assertGreaterEqual(
            self.source.count("ui_workers.executar_em_segundo_plano("), 3
        )
        helper = (ROOT / "mobile" / "desktop_api_dialog.py").read_text(encoding="utf-8")
        self.assertIn('nome="nutrilab-desktop-login-http"', helper)
        self.assertIn('nome="nutrilab-desktop-consultar-propostas-http"', self.source)
        self.assertIn('nome="nutrilab-desktop-enviar-mapa-http"', self.source)

    def test_atualizacao_do_status_nao_abre_mobile_db_nem_copia_catalogo_por_sqlite(self):
        inicio = self.source.index("    def _atualizar_banco(self):")
        fim = self.source.index("\n    def _atualizar_botao_sessao_http", inicio)
        status = self.source[inicio:fim]
        self.assertIn("self.sessao_http.url_configurada", status)
        self.assertIn("ClienteAPI(", status)
        self.assertNotIn("im.sincronizar_catalogo_suplementos(", status)
        self.assertNotIn("servidor_mobile.conectar(", status)

    def test_login_compartilhado_trata_janela_fechada_e_erro_http(self):
        helper = (ROOT / "mobile" / "desktop_api_dialog.py").read_text(encoding="utf-8")
        self.assertIn("_existe(janela)", helper)
        self.assertIn("messagebox.showwarning", helper)
        self.assertIn("ent_senha.delete(0, \"end\")", helper)
        self.assertIn("ao_conectar(api, usuario)", helper)

    def test_operacoes_com_login_abrem_modal_e_retomam_acao(self):
        for metodo, callback in (
            ("_comparar", "self._comparar()"),
            ("_verificar", "self._verificar()"),
            ("_aplicar", "self._aplicar()"),
            ("_ignorar", "self._ignorar()"),
            ("_enviar", "self._enviar()"),
            ("_abrir_atividade", "self._abrir_atividade()"),
            ("_abrir_contas_http", "self._abrir_contas_http()"),
        ):
            inicio = self.source.index(f"    def {metodo}(self")
            proximo = self.source.find("\n    def ", inicio + 8)
            trecho = self.source[inicio:proximo if proximo >= 0 else len(self.source)]
            self.assertIn("self._abrir_conexao_http(", trecho, metodo)
            self.assertIn("ao_conectar=lambda *_:", trecho, metodo)
            self.assertIn(callback, trecho, metodo)
        self.assertNotIn("Conecte uma conta Administrador ao servidor HTTP", self.source)

    def test_verificar_exige_api_http_e_nao_abre_banco_mobile_local(self):
        inicio = self.source.index("    def _verificar(self):")
        fim = self.source.index("\n    def _preencher(", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("if not self.sessao_http.conectada:", metodo)
        self.assertIn("self._abrir_conexao_http(", metodo)
        self.assertIn("receber_snapshot_http(self.db, api, iso)", metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertNotIn("im.ler_mobile(", metodo)
    def test_aplicar_e_ignorar_exigem_decisao_remota_por_http(self):
        inicio = self.source.index("    def _aplicar(self):")
        meio = self.source.index("    def _ignorar(self):", inicio)
        fim = self.source.index("\n    def _enviar(", meio)
        aplicar = self.source[inicio:meio]
        ignorar = self.source[meio:fim]
        self.assertIn("if not self.sessao_http.conectada:", aplicar)
        self.assertIn('sel, "aprovar"', aplicar)
        self.assertIn("decidir_propostas_http(", aplicar)
        self.assertIn("if not self.sessao_http.conectada:", ignorar)
        self.assertIn('sel, "recusar"', ignorar)
        self.assertIn("decidir_propostas_http(", ignorar)
        self.assertNotIn("im.aplicar_mapa(", aplicar)
        self.assertNotIn("im.ignorar_mapa(", ignorar)
        self.assertIn("ui_workers.executar_em_segundo_plano(", aplicar)
        self.assertIn("ui_workers.executar_em_segundo_plano(", ignorar)
    def test_comparar_exige_snapshot_http_sem_abrir_banco_operacional(self):
        inicio = self.source.index("    def _comparar(self):")
        fim = self.source.index("\n    def _mostrar_comparacao(", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("if not self.sessao_http.conectada:", metodo)
        self.assertIn("self._abrir_conexao_http()", metodo)
        self.assertIn('api.get(\n                "admin/exportar"', metodo)
        self.assertIn('item.get("id_setor")', metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertNotIn("servidor_mobile.", metodo)
    def test_comparativo_visual_identifica_snapshot_http(self):
        self.assertIn("def _mostrar_comparacao(self, iso, pc, mobile, via_http=False):", self.source)
        self.assertIn("Consulta via API HTTP v1.", self.source)
        self.assertNotIn("Consulta pelo fluxo local legado.", self.source)
    def test_atividade_das_copeiras_exige_api_http(self):
        inicio = self.source.index("    def _abrir_atividade(self):")
        fim = self.source.index("\n    def _abrir_contas_http(", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("if not self.sessao_http.conectada:", metodo)
        self.assertIn("self._abrir_conexao_http()", metodo)
        self.assertIn('api.get(\n                    "admin/mapa/atividade"', metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertNotIn("servidor_mobile.", metodo)
    def test_saldos_exibem_cache_offline_sem_abrir_mobile_db(self):
        inicio = self.source.index("    def _ver_estoques_mobile(self):")
        fim = self.source.index("\n    def _verificar(self):", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("self.sessao_http.conectada", metodo)
        self.assertIn('api.get(\n                    "admin/exportar"', metodo)
        self.assertIn("im.importar_estoque(self.db, exportado)", metodo)
        self.assertIn("im.garantir_tabelas(self.db)", metodo)
        self.assertIn("Cache local do desktop (pode estar desatualizado).", metodo)
        self.assertNotIn("im.ler_mobile(", metodo)
        self.assertNotIn("servidor_mobile.", metodo)
    def test_contas_usa_endpoints_administrativos_quando_sessao_http_ativa(self):
        inicio = self.source.index("    def _abrir_contas_http(self):")
        fim = self.source.index("\n    def _abrir_contas(self):", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn('api.get("admin/usuarios")', metodo)
        self.assertIn('api.post(\n                    "admin/usuarios"', metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertNotIn("servidor_mobile.conectar(", metodo)
        self.assertNotIn("hash_senha(", metodo)
        self.assertNotIn("senha_admin", metodo)

    def test_gerenciar_contas_direciona_para_interface_http(self):
        inicio = self.source.index("    def _abrir_contas(self):")
        fim = self.source.index("\n    def _abrir_painel(self):", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("return self._abrir_contas_http()", metodo)
        self.assertNotIn("servidor_mobile.", metodo)
        self.assertNotIn("self.mobile_db", metodo)
    def test_painel_web_abre_endereco_http_configurado(self):
        inicio = self.source.index("    def _abrir_painel(self):")
        fim = self.source.index("\n    def _trocar_banco(self):", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("self.sessao_http.url_configurada", metodo)
        self.assertNotIn("localhost:8765", metodo)

    def test_tela_mobile_nao_acessa_banco_operacional_local(self):
        self.assertNotIn("from mobile import servidor as servidor_mobile", self.source)
        self.assertNotIn("self.mobile_db", self.source)
        self.assertNotIn("servidor_mobile.conectar(", self.source)
        self.assertNotIn("im.ler_mobile(", self.source)
        self.assertNotIn("import hmac", self.source)

    def test_mobile_ui_permanece_sintaticamente_valida(self):
        ast.parse(self.source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
