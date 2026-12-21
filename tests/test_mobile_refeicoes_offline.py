import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestFluxoMobileRefeicoesOffline(unittest.TestCase):
    def test_rotas_de_refeicao_usam_fila_duravel_antes_da_rede(self):
        html = (ROOT / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        inicio = html.index("if(method==='POST'){")
        fim = html.index("\n    return fetchOnline(input,init);", inicio)
        bloco = html[inicio:fim]
        self.assertIn("'/api/refeicoes/status'", bloco)
        self.assertIn("'/api/refeicoes/permanencia'", bloco)
        self.assertLess(bloco.index("guardarFila(rota,body);"), bloco.index("setTimeout(()=>{ready()"))
        self.assertIn("aplicarStatusRefeicaoCacheLocal(body)", html)
        self.assertIn("aplicarPermanenciaRefeicaoCacheLocal(body)", html)

    def test_fila_remove_operacao_somente_apos_resposta_confirmada(self):
        html = (ROOT / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        inicio = html.index("async function enviarAutomaticamente(q)")
        fim = html.index("async function ready()", inicio)
        bloco = html[inicio:fim]
        self.assertIn("X-Nutrilab-Operation-Id", bloco)
        self.assertIn("const filaAtual=queue()", bloco)
        self.assertLess(bloco.index("if(!r.ok)throw"), bloco.index("atual.splice(ix,1)"))

    def test_mobile_apresenta_seis_refeicoes_e_distingue_oferta_de_consumo(self):
        html = (ROOT / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        servidor = (ROOT / "mobile" / "servidor.py").read_text(encoding="utf-8")
        self.assertIn("STATUS_REFEICAO_DIA", html)
        self.assertIn("salvarStatusRefeicaoPaciente", html)
        self.assertIn("salvarPermanenciaRefeicao", html)
        self.assertIn("carregarRelatorioStatusRefeicoes", html)
        self.assertIn("exportarRelatorioStatusRefeicoes", html)
        self.assertIn("consumo_percentual:body.consumo_percentual==null||body.consumo_percentual===''?null:Number(body.consumo_percentual)", html)
        self.assertIn("rr-inicio", html)
        self.assertIn("Ausência de registro permanece", html)
        self.assertIn('if p == "/api/refeicoes/relatorio":', servidor)
        self.assertIn("listar_status_refeicoes_periodo", servidor)
        self.assertIn("resumo_status_refeicoes_periodo", servidor)
        self.assertIn("resumo_custos(db, inicio, fim)", servidor)
        for chave in ("ofertada", "consumida", "nao_realizada", "nao_ofertada", "pendente", "fora_periodo"):
            self.assertIn(chave, html)

    def test_servidor_exige_id_paciente_e_episodio_para_gravar(self):
        servidor = (ROOT / "mobile" / "servidor.py").read_text(encoding="utf-8")
        self.assertIn('if p == "/api/refeicoes/status":', servidor)
        self.assertIn('if p == "/api/refeicoes/permanencia":', servidor)
        self.assertIn('if not id_paciente or not linha or id_episodio != episodio_esperado:', servidor)
        self.assertIn("salvar_status_refeicao_paciente", servidor)
        self.assertIn("salvar_permanencia_paciente", servidor)
        self.assertIn('if "oral" not in via_atual:', servidor)
        self.assertIn('if "oral" not in str(linha.get("via") or "").casefold():', servidor)
        self.assertIn("const viaOral=viaAtual.includes('oral')", (ROOT / "mobile" / "static" / "index.html").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
