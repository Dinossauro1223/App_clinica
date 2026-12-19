"""Contratos da ação de reinício controlado do servidor na tela Configurações."""
import ast
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FONTE = ROOT / "configuracoes_ui.py"


class TestControleServidorNaConfiguracao(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = FONTE.read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.classe = next(
            node for node in cls.tree.body
            if isinstance(node, ast.ClassDef) and node.name == "ConfiguracoesUI"
        )
        cls.metodos = {
            node.name: ast.get_source_segment(cls.source, node)
            for node in cls.classe.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

    def test_cartao_mobile_exibe_acao_de_reinicio_controlado(self):
        metodo = self.metodos["_distribuicao"]
        self.assertIn("Reiniciar / aplicar versão instalada", metodo)
        self.assertIn("self._reiniciar_servidor_mobile", metodo)
        self.assertIn("servidores legados sem token", metodo.lower())

    def test_cartao_mobile_exibe_estado_e_versao_do_servidor(self):
        metodo = self.metodos["_distribuicao"]
        self.assertIn("Verificar estado/versão", metodo)
        self.assertIn("self._verificar_estado_servidor_mobile", metodo)

    def test_consulta_estado_usa_health_check_e_worker(self):
        metodo = self.metodos["_verificar_estado_servidor_mobile"]
        self.assertIn("mobile_server_manager.consultar_status_servidor(", metodo)
        self.assertIn("expected_db=caminho_db", metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertIn('"ready": "Servidor atualizado e compatível"', metodo)
        self.assertIn('"legacy": "Servidor legado ativo; atualização controlada indisponível"', metodo)

    def test_reinicio_exige_confirmacao_e_roda_fora_da_thread_tk(self):
        metodo = self.metodos["_reiniciar_servidor_mobile"]
        self.assertIn("messagebox.askyesno", metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano", metodo)
        self.assertIn("mobile_server_manager.parar_servidor_controlado", metodo)
        self.assertIn("timeout=15.0", metodo)

    def test_pacote_novo_e_validado_antes_de_parar_o_servidor_atual(self):
        metodo = self.metodos["_reiniciar_servidor_mobile"]
        self.assertIn("mobile_server_install.obter_servidor_para_iniciar(", metodo)
        self.assertIn("Path(__file__).resolve().parent", metodo)
        self.assertIn("def preparar_e_parar()", metodo)
        self.assertLess(
            metodo.index("mobile_server_install.obter_servidor_para_iniciar("),
            metodo.index("mobile_server_manager.parar_servidor_controlado("),
        )

    def test_desktop_so_reinicia_depois_de_confirmar_parada(self):
        metodo = self.metodos["_reiniciar_servidor_mobile"]
        self.assertLess(metodo.index("if not resultado.encerrado:"), metodo.index("self.app._iniciar_servidor_mobile()"))
        trecho_falha = metodo.split("if not resultado.encerrado:", 1)[1].split("self.app._iniciar_servidor_mobile()", 1)[0]
        self.assertIn("return", trecho_falha)
        self.assertIn("Nenhum processo foi encerrado à força", trecho_falha)

    def test_qr_agendado_reconfere_se_a_tela_ainda_existe(self):
        metodo = self.metodos["_reiniciar_servidor_mobile"]
        self.assertIn("def atualizar_qr_se_disponivel", metodo)
        self.assertIn('self._widget_config_disponivel(getattr(self, "lbl_qr_status", None))', metodo)
        self.assertIn("self._verificar_estado_servidor_mobile()", metodo)
        self.assertIn("self.app.after(1200, atualizar_qr_se_disponivel)", metodo)
        self.assertNotIn("self.app.after(1200, self._atualizar_qr)", metodo)

    def test_callbacks_ignoram_widgets_destruidos_ao_navegar(self):
        metodo = self.metodos["_reiniciar_servidor_mobile"]
        self.assertIn("_widget_config_disponivel", self.metodos)
        self.assertIn("self._widget_config_disponivel", metodo)

    def test_nao_usa_encerramento_forcado_por_pid_ou_taskkill(self):
        metodo = self.metodos["_reiniciar_servidor_mobile"].lower()
        self.assertNotIn("taskkill", metodo)
        self.assertNotIn("process.kill", metodo)
        self.assertNotIn("os.kill", metodo)

    def test_configuracoes_permanece_sintaticamente_valida(self):
        ast.parse(self.source)


    def test_cartao_mobile_exibe_acao_de_limpeza_de_versoes(self):
        metodo = self.metodos["_distribuicao"]
        self.assertIn("Limpar versões antigas", metodo)
        self.assertIn("self._limpar_versoes_servidor_mobile", metodo)

    def test_limpeza_exige_previa_confirmacao_e_revalidacao_em_worker(self):
        metodo = self.metodos["_limpar_versoes_servidor_mobile"]
        self.assertIn("mobile_server_install.planejar_limpeza_servidores_antigos(", metodo)
        self.assertIn("ao_sucesso=plano_pronto", metodo)
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)

        # A prévia é executada em worker; a confirmação ocorre depois, no
        # callback de sucesso. Só após a confirmação outro worker remove dados.
        inicio_callback = metodo.index("def plano_pronto(plano):")
        fim_callback = metodo.index(
            "ui_workers.executar_em_segundo_plano(\n            self.app,\n"
            "            lambda: mobile_server_install.planejar_limpeza_servidores_antigos(",
            inicio_callback,
        )
        callback = metodo[inicio_callback:fim_callback]
        self.assertIn("messagebox.askyesno", callback)
        self.assertIn("mobile_server_install.limpar_servidores_antigos(", callback)
        self.assertIn("confirmar=True", callback)
        self.assertLess(
            callback.index("messagebox.askyesno"),
            callback.index("mobile_server_install.limpar_servidores_antigos("),
        )

    def test_limpeza_e_reinicio_sao_mutuamente_exclusivos(self):
        reinicio = self.metodos["_reiniciar_servidor_mobile"]
        limpeza = self.metodos["_limpar_versoes_servidor_mobile"]

        self.assertIn("self._limpeza_servidor_em_execucao", reinicio)
        self.assertIn("self._controle_servidor_em_execucao", limpeza)
        self.assertIn('getattr(self, "btn_limpar_versoes_servidor", None)', reinicio)
        self.assertIn('getattr(self, "btn_reiniciar_servidor", None)', limpeza)
        self.assertIn("if not self._controle_servidor_em_execucao", limpeza)

    def test_limpeza_passa_a_lista_exata_de_versoes_confirmadas(self):
        metodo = self.metodos["_limpar_versoes_servidor_mobile"]
        self.assertIn("versoes_confirmadas=[", metodo)
        self.assertIn('"versao": item["versao"]', metodo)
        self.assertIn('"build": item["build"]', metodo)
    def test_limpeza_informa_que_dados_clinicos_e_banco_nao_sao_removidos(self):
        metodo = self.metodos["_limpar_versoes_servidor_mobile"]
        self.assertIn("não afeta o banco mobile nem os dados clínicos", metodo)
        self.assertIn("Serão preservadas as três versões mais recentes e a versão ativa", metodo)

    def test_limpeza_nao_bloqueia_a_thread_da_interface(self):
        metodo = self.metodos["_limpar_versoes_servidor_mobile"]
        self.assertIn("ui_workers.executar_em_segundo_plano(", metodo)
        self.assertNotIn("shutil.rmtree", metodo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
