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
        self.assertIn("SessaoDesktopAPI", self.source)
        self.assertIn('getattr(app, "_sessao_api_mobile", None)', self.source)
        self.assertIn('setattr(app, "_sessao_api_mobile", sessao)', self.source)
        self.assertIn("self.sessao_http.conectar(url, login, senha)", self.source)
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
            self.source.count("ui_workers.executar_em_segundo_plano("), 4
        )
        self.assertIn('nome="nutrilab-desktop-login-http"', self.source)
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

    def test_callback_de_login_verifica_janela_antes_de_atualizar_widgets(self):
        self.assertIn("if not janela.winfo_exists():", self.source)
        self.assertIn("A janela pode ter sido fechada durante a chamada HTTP.", self.source)

    def test_verificar_usa_recebimento_http_quando_sessao_ativa(self):
        inicio = self.source.index("    def _verificar(self):")
        fim = self.source.index("\n    def _preencher(", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("self.sessao_http.conectada", metodo)
        self.assertIn("receber_snapshot_http(self.db, api, iso)", metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertIn("im.ler_mobile(mobile_db, iso)", metodo)

    def test_aplicar_e_ignorar_enviam_decisao_http_sem_remover_fallback_legacy(self):
        inicio = self.source.index("    def _aplicar(self):")
        meio = self.source.index("    def _ignorar(self):", inicio)
        fim = self.source.index("    # ---------------------------------------------------------------- enviar", meio)
        aplicar = self.source[inicio:meio]
        ignorar = self.source[meio:fim]
        self.assertIn('sel, "aprovar"', aplicar)
        self.assertIn("decidir_propostas_http(", aplicar)
        self.assertIn("im.aplicar_mapa(self.db, sel, self.mobile_db", aplicar)
        self.assertIn('sel, "recusar"', ignorar)
        self.assertIn("decidir_propostas_http(", ignorar)
        self.assertIn("im.ignorar_mapa(self.db, sel, self.mobile_db)", ignorar)
        self.assertIn("ui_workers.executar_em_segundo_plano(", aplicar)
        self.assertIn("ui_workers.executar_em_segundo_plano(", ignorar)

    def test_comparar_usa_snapshot_http_quando_sessao_ativa(self):
        inicio = self.source.index("    def _comparar(self):")
        fim = self.source.index("\n    def _mostrar_comparacao(", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("self.sessao_http.conectada", metodo)
        self.assertIn('api.get(\n                    "admin/exportar"', metodo)
        self.assertIn('item.get("id_setor")', metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertIn("servidor_mobile.LOCK", metodo)
        self.assertIn("servidor_mobile.conectar(mobile_db)", metodo)

    def test_comparativo_visual_indica_se_origem_foi_http_ou_legada(self):
        self.assertIn("def _mostrar_comparacao(self, iso, pc, mobile, via_http=False):", self.source)
        self.assertIn("Consulta via API HTTP v1.", self.source)
        self.assertIn("Consulta pelo fluxo local legado.", self.source)

    def test_atividade_das_copeiras_usa_api_http_quando_sessao_ativa(self):
        inicio = self.source.index("    def _abrir_atividade(self):")
        fim = self.source.index("\n    def _abrir_contas(", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("self.sessao_http.conectada", metodo)
        self.assertIn('api.get(\n                        "admin/mapa/atividade"', metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertIn("servidor_mobile.conectar(self.mobile_db)", metodo)
        self.assertIn("usar_http_agora", metodo)

    def test_saldos_de_estoque_consultam_snapshot_http_quando_sessao_ativa(self):
        inicio = self.source.index("    def _ver_estoques_mobile(self):")
        fim = self.source.index("\n    def _verificar(self):", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("self.sessao_http.conectada", metodo)
        self.assertIn('api.get(\n                    "admin/exportar"', metodo)
        self.assertIn("im.importar_estoque(self.db, exportado)", metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertIn("im.ler_mobile(self.mobile_db, iso)", metodo)
        self.assertNotIn("servidor_mobile.conectar(", metodo)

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

    def test_gerenciar_contas_prioriza_http_e_mantem_fallback_legado(self):
        inicio = self.source.index("    def _abrir_contas(self):")
        fim = self.source.index("\n    def _abrir_painel(self):", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("if self.sessao_http.conectada:", metodo)
        self.assertIn("return self._abrir_contas_http()", metodo)
        self.assertIn("servidor_mobile.conectar(self.mobile_db)", metodo)
        self.assertIn("servidor_mobile.criar_usuario(", metodo)

    def test_painel_web_abre_endereco_http_configurado(self):
        inicio = self.source.index("    def _abrir_painel(self):")
        fim = self.source.index("\n    def _trocar_banco(self):", inicio)
        metodo = self.source[inicio:fim]
        self.assertIn("self.sessao_http.url_configurada", metodo)
        self.assertNotIn("localhost:8765", metodo)

    def test_mobile_ui_permanece_sintaticamente_valida(self):
        ast.parse(self.source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
