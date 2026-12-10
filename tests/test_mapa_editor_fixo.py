"""Regressões do layout fixo do editor de leito e da evolução diária no mapa."""
import json
import tempfile
import unittest
from pathlib import Path

import mapa_db as mdb


class TestMapaEditorFixo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "mapa.db")
        mdb.inicializar(self.db)
        self.setor = mdb.listar_setores(self.db)[0]["id_setor"]
        self.leito = mdb.criar_leito(self.db, self.setor, "T-01")

    def tearDown(self):
        self.tmp.cleanup()

    def test_apenas_a_ultima_evolucao_do_dia_fica_no_mapa(self):
        id_registro = mdb.salvar_registro(self.db, {
            "data": "2026-12-02",
            "id_leito": self.leito,
            "nome_paciente": "Paciente teste",
            "id_paciente": None,
        })
        mdb.salvar_dados_evolucao(self.db, id_registro, {
            "status_evolucao": "fechada",
            "versao": 1,
            "conduta": "Conduta inicial",
        })
        mdb.salvar_dados_evolucao(self.db, id_registro, {
            "status_evolucao": "fechada",
            "versao": 2,
            "conduta": "Conduta final do dia",
        })

        registro = mdb.obter_registro(self.db, "2026-12-02", self.leito)
        self.assertEqual(registro["evolucao"]["versao"], 2)
        self.assertEqual(registro["evolucao"]["conduta"], "Conduta final do dia")

    def test_edema_ascite_e_amputacoes_ficam_junto_da_antropometria(self):
        fonte = Path(__file__).resolve().parents[1].joinpath("mapa_ui.py").read_text(encoding="utf-8")
        antropometria = fonte.split('q = self._secao("Antropometria")', 1)[1].split('q = self._secao("Dieta")', 1)[0]
        self.assertIn('text="Edema:"', antropometria)
        self.assertIn('text="Ascite:"', antropometria)
        self.assertIn('text="Amputação de membros:"', antropometria)
        self.assertIn('values=["0", "1", "2"]', antropometria)
        self.assertNotIn('self._secao("Avaliação nutricional")', fonte)
        self.assertIn("self._peso_ajustado_calculo", fonte)
        self.assertIn("self.cb_meta_ptn_kg", fonte)

    def test_peso_corrigido_alimenta_imc_e_fatores_de_meta(self):
        from types import SimpleNamespace
        from mapa_ui import FormRegistro
        import nutri_calculos as nc

        class Valor:
            def __init__(self, valor):
                self.valor = valor
            def get(self):
                return self.valor

        class Entrada(Valor):
            def delete(self, *_args):
                self.valor = ""
            def insert(self, _indice, valor):
                self.valor = str(valor)

        class Rotulo:
            def configure(self, **kwargs):
                self.config = kwargs

        formulario = SimpleNamespace(
            seg_sexo=Valor("Homem"), seg_cor=Valor("Branco"), seg_peso=Valor("Referida"), _peso_metodo=None, e_idade=Valor("50"),
            e_peso=Valor("70"), e_altura=Valor("175"), e_aj=Valor(""), e_pb=Valor("25"),
            cb_av_edema=Valor("++ joelho (3,5 kg)"), cb_av_ascite=Valor("Moderada (6 kg)"),
            av_amputacoes={
                "Mão": Valor("0"), "Antebraço + mão": Valor("1"), "Braço inteiro": Valor("0"),
                "Pé": Valor("0"), "Perna abaixo do joelho": Valor("1"), "Perna inteira": Valor("0"),
            },
            cb_meta_kcal_kg=Valor("30"), cb_meta_ptn_kg=Valor("1,4"),
            e_meta_kcal=Entrada(""), e_meta_ptn=Entrada(""),
            lbl_avaliacao_classificacao=Rotulo(), lbl_peso_corrigido=Rotulo(),
            ui=SimpleNamespace(lms=None, criterio_idoso="lipschitz"),
        )

        FormRegistro._recalcular_avaliacao(formulario)
        esperado = (70 - 3.5 - 6) / (1 - 0.082)
        self.assertAlmostEqual(formulario._peso_ajustado_calculo, esperado, places=5)
        self.assertIn("Peso considerado no IMC e nas metas", formulario.lbl_peso_corrigido.config["text"])

        FormRegistro._atualizar_meta_energetica(formulario)
        FormRegistro._atualizar_meta_proteica(formulario)
        self.assertEqual(nc.parse_num(formulario.e_meta_kcal.get()), round(esperado * 30))
        self.assertAlmostEqual(nc.parse_num(formulario.e_meta_ptn.get()), esperado * 1.4, places=1)

    def test_dri_2023_atualiza_meta_e_exibe_memoria_de_calculo_no_editor(self):
        from types import SimpleNamespace
        from mapa_ui import FormRegistro
        import ambulatorial as amb

        class Valor:
            def __init__(self, valor):
                self.valor = valor
            def get(self):
                return self.valor

        class Entrada(Valor):
            def delete(self, *_args):
                self.valor = ""
            def insert(self, _indice, valor):
                self.valor = str(valor)

        class Rotulo:
            def configure(self, **kwargs):
                self.config = kwargs

        formulario = SimpleNamespace(
            cb_meta_kcal_metodo=Valor("DRI 2023 (EER)"),
            e_meta_kcal=Entrada(""),
            _peso_ajustado_calculo=65.0,
            _idade_para_oms=lambda: (360, 0, 30.0, None),
            e_altura=Valor("165"),
            seg_sexo=Valor("Homem"),
            cb_dri_pal=Valor("Inativo"),
            cb_dri_condicao=Valor("Não se aplica"),
            e_dri_semanas=Valor(""),
            cb_dri_imc_pre=Valor("Eutrofia"),
            e_dri_meses_posparto=Valor(""),
            cb_dri_amamentacao=Valor("Exclusiva"),
            seg_peso=Valor("Aferida"),
            seg_alt=Valor("Aferida"),
            lbl_dri_resultado=Rotulo(),
            _resultado_avaliacao={"fatores_metas": {}},
        )
        formulario._persistir_memoria_metodo_energetico = (
            lambda memoria: FormRegistro._persistir_memoria_metodo_energetico(formulario, memoria)
        )

        resultado = FormRegistro._atualizar_meta_energetica(formulario)
        esperado = amb.calcular_dri_2023_ciclo_vida(
            30, "H", 65, 165, "inativo", condicao_reprodutiva="nao_se_aplica"
        )
        self.assertAlmostEqual(resultado, esperado)
        self.assertEqual(formulario.e_meta_kcal.get(), str(round(esperado)))
        memoria = formulario.lbl_dri_resultado.config["text"]
        self.assertIn("Tabela 5-16", memoria)
        self.assertIn("Fórmula:", memoria)
        self.assertIn("Substituição:", memoria)
        self.assertIn("65,0 kg", memoria)
        self.assertIn("165,0 cm", memoria)
        self.assertIn("kcal/dia", memoria)
        salvo = json.loads(json.dumps(formulario._resultado_avaliacao))
        memoria_salva = salvo["fatores_metas"]["memoria_dri_2023"]
        self.assertEqual(memoria_salva["resultado_kcal_dia"], esperado)
        self.assertIn("Tabela 5-16", salvo["fatores_metas"]["descricao_metodo_energetico"])

    def test_dri_2023_sem_altura_nao_gera_meta_ficticia(self):
        from types import SimpleNamespace
        from mapa_ui import FormRegistro

        class Valor:
            def __init__(self, valor):
                self.valor = valor
            def get(self):
                return self.valor

        class Entrada(Valor):
            def delete(self, *_args):
                self.valor = ""
            def insert(self, _indice, valor):
                self.valor = str(valor)

        class Rotulo:
            def configure(self, **kwargs):
                self.config = kwargs

        formulario = SimpleNamespace(
            cb_meta_kcal_metodo=Valor("DRI 2023 (EER)"),
            e_meta_kcal=Entrada("1800"),
            _peso_ajustado_calculo=65.0,
            _idade_para_oms=lambda: (360, 0, 30.0, None),
            e_altura=Valor(""),
            seg_sexo=Valor("Homem"),
            cb_dri_pal=Valor("Inativo"),
            cb_dri_condicao=Valor("Não se aplica"),
            e_dri_semanas=Valor(""),
            cb_dri_imc_pre=Valor("Eutrofia"),
            e_dri_meses_posparto=Valor(""),
            cb_dri_amamentacao=Valor("Exclusiva"),
            seg_peso=Valor("Aferida"),
            seg_alt=Valor("Aferida"),
            lbl_dri_resultado=Rotulo(),
            _resultado_avaliacao={"fatores_metas": {}},
        )
        formulario._persistir_memoria_metodo_energetico = (
            lambda memoria: FormRegistro._persistir_memoria_metodo_energetico(formulario, memoria)
        )

        self.assertIsNone(FormRegistro._atualizar_meta_energetica(formulario))
        self.assertEqual(formulario.e_meta_kcal.get(), "")
        self.assertIn("Informe uma altura válida", formulario.lbl_dri_resultado.config["text"])

    def test_imc_do_mapa_usa_o_peso_corrigido_salvo_na_avaliacao(self):
        import avaliacao_nutri as av
        dados = {
            "sexo": "Homem", "cor": "Branco", "idade": 50, "peso": 70,
            "altura": 175, "edema": "++ joelho (3,5 kg)",
            "ascite": "Moderada (6 kg)",
            "amputacoes": {"Antebraço + mão": 1, "Perna abaixo do joelho": 1},
        }
        resultado = av.calcular(dados)
        registro = {
            "peso_kg": 70, "altura_cm": 175, "idade_anos": 50, "sexo": "H",
            "avaliacao_json": json.dumps({
                "dados": dados, "peso_ajustado": resultado["ajustado"],
                "resultado": resultado,
            }),
        }
        mdb.completar_registro(registro)
        imc_esperado = resultado["ajustado"] / (1.75 ** 2)
        self.assertEqual(registro["imc"], round(imc_esperado, 1))
        self.assertEqual(registro["peso_kg"], 70, "o peso original deve ser preservado para auditoria")

    def test_imc_fica_pendente_com_amputacao_invalida_sem_usar_peso_bruto(self):
        import avaliacao_nutri as av
        dados = {
            "sexo": "Homem", "cor": "Branca", "idade": 50, "peso": 70,
            "altura": 175,
            "amputacoes": {"Mão": 1, "Antebraço + mão": 1, "Braço inteiro": 1},
        }
        resultado = av.calcular(dados)
        registro = {
            "peso_kg": 70, "altura_cm": 175, "idade_anos": 50, "sexo": "H",
            "avaliacao_json": json.dumps({"dados": dados, "resultado": resultado}),
        }
        mdb.completar_registro(registro)
        self.assertFalse(resultado["amputacao_valida"])
        self.assertIsNone(registro["imc"])
        self.assertEqual(registro["peso_kg"], 70)

    def test_editor_de_leito_usa_modo_fixo_e_nao_recalcula_linhas(self):
        fonte_main = Path(__file__).resolve().parents[1].joinpath("main.py").read_text(encoding="utf-8")
        fonte_mapa = Path(__file__).resolve().parents[1].joinpath("mapa_ui.py").read_text(encoding="utf-8")
        self.assertIn("def _entrar_modo_editor_mapa", fonte_main)
        self.assertIn("def _fixar_divisao_editor_mapa", fonte_main)
        self.assertIn("layout.sash_place(0, int(metade), 0)", fonte_main)
        self.assertIn('self._layout_principal.bind("<Configure>", self._agendar_ajuste_editor_mapa, add="+")', fonte_main)
        self.assertIn("_ultimo_tamanho_janela_editor", fonte_main)
        self.assertIn("sashwidth=0", fonte_main)
        self.assertIn('stretch="never"', fonte_main)
        self.assertIn("if not somente_leitura:", fonte_mapa)
        self.assertIn('getattr(ui, "app", None)', fonte_mapa)
        self.assertIn("entrar_editor()", fonte_mapa)
        self.assertIn("self._linhas_responsivas.add(f)", fonte_mapa)
        self.assertIn("self.after_idle(self._executar_ajustes_linhas_responsivas)", fonte_mapa)
        self.assertNotIn("for atraso in (120, 350, 800)", fonte_mapa)


if __name__ == "__main__":
    unittest.main()
