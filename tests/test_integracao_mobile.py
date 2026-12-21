# -*- coding: utf-8 -*-
"""Testes da integração desktop <-> mobile (criado em 12/11/2026). Dados sintéticos; sem interface gráfica real."""
import os
import sqlite3
import threading
import json
import shutil
import sys
import tempfile
import types
import unittest
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import integracao_mobile as im  # noqa: E402
import mapa_db as mdb  # noqa: E402

try:
    from mobile import servidor as sv
except ImportError:  # pacote do mobile ainda não instalado: os testes que dependem do servidor são pulados
    sv = None
# servidor da versão 2 em diante (a primeira versão não tem publicar/migrar e não serve para a integração)
SERVIDOR_OK = sv is not None and all(hasattr(sv, n) for n in ("migrar", "publicar", "decidir", "linhas_mapa"))

DIA = "2026-11-12"


def exportacao(linhas, correcoes=()):
    """Monta um 'export' do mobile (esquema 2): setor Clinica A (id 1) e leitos A01..A04 (ids 1..4)."""
    base = {"nome": "", "idade_anos": None, "idade_meses": None, "acompanhante": 0, "dieta": "", "diagnostico": "",
            "pref_sim": "", "pref_nao": ""}
    mapa = [{**base, **campos, "data": DIA, "id_leito": int(cod[1:]), "por_perfil": "copa"} for cod, campos in linhas.items()]
    return {"data": DIA, "setores": [{"id": 1, "nome": "Clinica A"}],
            "leitos": [{"id": i, "id_setor": 1, "codigo": "A%02d" % i} for i in range(1, 5)],
            "itens": [{"id": 1, "nome": "Arroz", "unidade": "kg"}], "mapa": mapa, "correcoes_pendentes": list(correcoes),
            "refeicoes": [{"data": DIA, "id_setor": 1, "refeicao": "almoco", "qtd": 30.0, "atualizado_em": "2026-11-12T12:30:00-03:00"}],
            "estoque": [{"data": DIA, "estoque": "copa", "id_item": 1, "qtd": 5.0, "atualizado_em": "2026-11-12T08:00:00-03:00"}],
            "movimentos": [{"id": 1, "data": DIA, "hora": "2026-11-12T09:00:00-03:00", "origem": "cozinha", "destino": "copa",
                            "id_item": 1, "qtd": 2.0, "divergente": 1}]}


def _remover(caminho):
    try:
        os.remove(caminho)
    except OSError:  # no Windows o arquivo pode ficar preso por um instante; não vale falhar o teste por isso
        pass


class _Base(unittest.TestCase):
    def setUp(self):
        fd, self.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.addCleanup(_remover, self.db)
        mdb.inicializar(self.db)
        mdb.criar_setor(self.db, "Clinica A")
        self.sid = next(s["id_setor"] for s in mdb.listar_setores(self.db) if s["nome"] == "Clinica A")
        mdb.criar_leitos_sequencia(self.db, self.sid, "A", 1, 4)
        self.leito = {l["codigo"]: l["id_leito"] for l in mdb.listar_leitos(self.db, self.sid)}

    def salvar(self, cod, **campos):
        mdb.salvar_registro(self.db, {"data": DIA, "id_leito": self.leito[cod], **campos})
        return self.reg(cod)

    def reg(self, cod):
        return mdb.obter_registro(self.db, DIA, self.leito[cod])


class TestMapeamento(unittest.TestCase):
    def test_lista_vazia_de_caracteristicas_copa_equivale_a_ausencia(self):
        self.assertEqual(im._cmp("caracteristicas_copa_json", None), ())
        self.assertEqual(im._cmp("caracteristicas_copa_json", ""), ())
        self.assertEqual(im._cmp("caracteristicas_copa_json", "[]"), ())
        self.assertTrue(im._vazio("caracteristicas_copa_json", "[]"))
        self.assertEqual(
            im._cmp("caracteristicas_copa_json", '["Pastosa", "Sem sal"]'),
            ("pastosa", "sem sal"),
        )
        self.assertNotEqual(
            im._cmp("caracteristicas_copa_json", "[]"),
            im._cmp("caracteristicas_copa_json", '["Pastosa"]'),
        )

    def test_dieta_e_diagnostico(self):
        self.assertEqual(im.dieta_para_desktop("Geral"), {"consistencia": "Livre"})
        self.assertEqual(im.dieta_para_desktop("pastosa"), {"consistencia": "Pastosa"})
        self.assertEqual(im.dieta_para_desktop("Enteral"), {"via": "Enteral"})
        self.assertEqual(im.dieta_para_desktop("Hipossódica"), {})
        self.assertEqual(im.dieta_para_mobile({"consistencia": "Livre"}), "Geral")
        self.assertEqual(im.dieta_para_mobile({"via": "Enteral", "consistencia": "Branda"}), "Enteral")
        self.assertEqual(im.dieta_para_mobile({"via": "Oral", "consistencia": "Pastosa",
                                               "dados_copa": {"instrucao": "Porção: 100 mL"}}),
                         "Pastosa · Porção: 100 mL")
        self.assertEqual(im.dieta_para_mobile({"via": "Enteral", "dados_copa": {
            "instrucao": "Formula 180mL/etapa x6=1080mL/d"}}),
            "Enteral · Formula 180mL/etapa x6=1080mL/d")
        self.assertEqual(im.diagnostico_para_mobile({"dm": 1, "has": 0, "drc": 1}), "DM, DRC")

    def test_comparacao_suplementos_ignora_tipos_equivalentes_e_detecta_alteracao_real(self):
        desktop = [{
            "id_suplemento": 1, "nome": "Fórmula X", "modulo": None,
            "ml_oferta": 120, "agua_ml": 25, "refeicoes": ["desjejum", "ceia"],
            "qtd_dia": 240, "batido_fruta": True, "unidade": "ml",
        }]
        mobile = [{
            "id_suplemento": "1", "nome": "Fórmula X", "modulo": "",
            "ml_oferta": 120.0, "volume_inicial_ml": 120.0, "meta_ml_oferta": 120.0,
            "incremento_diario_ml": 30.0, "agua_ml": 25.0,
            "refeicoes": ["desjejum", "ceia"], "qtd_dia": 240.0,
            "batido_fruta": True, "unidade": "ml",
        }]
        self.assertEqual(im._cmp("suplementos", desktop), im._cmp("suplementos", mobile))

        alterado = [dict(mobile[0], agua_ml=30.0)]
        self.assertNotEqual(im._cmp("suplementos", desktop), im._cmp("suplementos", alterado))

    def test_comparacao_de_suplementos_nao_confunde_agua_ausente_com_zero(self):
        ausente_desktop = [{
            "id_suplemento": 7, "nome": "Fórmula", "unidade": "ml",
            "qtd_dia": 100,
            "preparacoes": [{"refeicao": "Almoço", "dose": 100}],
        }]
        ausente_mobile = [{
            "id_suplemento": "7", "nome": "Fórmula", "unidade": "ml",
            "qtd_dia": 100.0,
            "preparacoes": [{
                "refeicao": "almoco", "dose": 100.0,
                "agua_adicionada_ml": None, "agua_separada_ml": None,
            }],
        }]
        zero_explicito = [{
            "id_suplemento": 7, "nome": "Fórmula", "unidade": "ml",
            "qtd_dia": 100,
            "preparacoes": [{
                "refeicao": "Almoço", "dose": 100,
                "agua_adicionada_ml": 0, "agua_separada_ml": 0,
            }],
        }]
        self.assertEqual(
            im._cmp("suplementos", ausente_desktop),
            im._cmp("suplementos", ausente_mobile),
        )
        self.assertNotEqual(
            im._cmp("suplementos", ausente_desktop),
            im._cmp("suplementos", zero_explicito),
        )
        daily_none = [{"id_suplemento": 7, "nome": "Fórmula", "agua_ml": None}]
        daily_zero = [{"id_suplemento": 7, "nome": "Fórmula", "agua_ml": 0}]
        self.assertNotEqual(
            im._cmp("suplementos", daily_none),
            im._cmp("suplementos", daily_zero),
        )

    def test_comparacao_de_suplementos_considera_doses_e_agua_por_refeicao(self):
        desktop = [{
            "id_suplemento": 2, "nome": "Fórmula Y", "unidade": "ml",
            "refeicoes": ["Almoço", "Jantar"], "qtd_dia": 140,
            "preparacoes": [
                {"refeicao": "Almoço", "dose": 60, "agua_adicionada_ml": 20,
                 "agua_separada_ml": 10, "horario": None},
                {"refeicao": "Jantar", "dose": 80, "agua_adicionada_ml": 15,
                 "agua_separada_ml": 5, "horario": None},
            ]
        }]
        mobile = [{
            "id_suplemento": "2", "nome": "Fórmula Y", "unidade": "ml",
            "refeicoes": ["almoco", "jantar"], "qtd_dia": 140.0,
            "preparacoes": [
                {"refeicao": "almoco", "dose": 60.0, "agua_adicionada_ml": 20.0,
                 "agua_separada_ml": 10.0, "horario": None},
                {"refeicao": "jantar", "dose": 80.0, "agua_adicionada_ml": 15.0,
                 "agua_separada_ml": 5.0, "horario": None},
            ]
        }]
        self.assertEqual(im._cmp("suplementos", desktop), im._cmp("suplementos", mobile))
        alterado = [dict(mobile[0], preparacoes=[
            dict(mobile[0]["preparacoes"][0], dose=70.0), mobile[0]["preparacoes"][1]])]
        self.assertNotEqual(im._cmp("suplementos", desktop), im._cmp("suplementos", alterado))

    def test_linha_desktop_mobile_preserva_agua_ausente_e_totais_conhecidos(self):
        reg = {
            "nome_paciente": "Paciente Água",
            "data": DIA,
            "suplementos": [{
                "id_suplemento": 8, "nome": "Fórmula com água não distribuída",
                "agua_ml": 35, "agua_separada_ml": 12,
                "preparacoes": [
                    {"refeicao": "Almoço", "dose": 50, "agua_adicionada_ml": 10,
                     "agua_separada_ml": 5},
                    {"refeicao": "Jantar", "dose": 50},
                ],
            }, {
                "id_suplemento": 9, "nome": "Fórmula sem adição de água",
                "agua_ml": 0, "agua_separada_ml": 0,
                "preparacoes": [
                    {"refeicao": "Almoço", "dose": 50, "agua_adicionada_ml": 0,
                     "agua_separada_ml": 0},
                ],
            }],
        }

        linha = im._linha_mobile(reg, {})
        suplementos = {item["nome"]: item for item in linha["suplementos"]}
        parcial = suplementos["Fórmula com água não distribuída"]
        self.assertEqual(parcial["agua_ml"], 35)
        self.assertEqual(parcial["agua_separada_ml"], 12)
        self.assertEqual(parcial["preparacoes"][0]["agua_adicionada_ml"], 10)
        self.assertIsNone(parcial["preparacoes"][1]["agua_adicionada_ml"])
        self.assertIsNone(parcial["preparacoes"][1]["agua_separada_ml"])

        zero = suplementos["Fórmula sem adição de água"]
        self.assertEqual(zero["agua_ml"], 0)
        self.assertEqual(zero["agua_separada_ml"], 0)
        self.assertEqual(zero["preparacoes"][0]["agua_adicionada_ml"], 0)
        self.assertEqual(zero["preparacoes"][0]["agua_separada_ml"], 0)

    def test_linha_desktop_mobile_envia_preparacoes_individuais(self):
        reg = {
            "nome_paciente": "Paciente Doses", "data": DIA,
            "suplementos": [{"id_suplemento": 3, "nome": "Suplemento Z",
                "preparacoes": [{"refeicao": "Almoço", "dose": 60,
                    "agua_adicionada_ml": 20, "agua_separada_ml": 10},
                    {"refeicao": "Jantar", "dose": 80,
                    "agua_adicionada_ml": 15, "agua_separada_ml": 5}]}],
            "dados_copa": {"suplementos": [{"id_suplemento": 3, "nome": "Suplemento Z",
                "preparacoes": [{"refeicao": "Almoço", "dose": 70,
                    "agua_adicionada_ml": 25, "agua_separada_ml": 10}]}]}
        }
        linha = im._linha_mobile(reg, {})
        suplemento = linha["suplementos"][0]
        self.assertEqual(suplemento["refeicoes"], ["almoco"])
        self.assertEqual(suplemento["preparacoes"][0]["dose"], 70)
        self.assertEqual(suplemento["preparacoes"][0]["agua_adicionada_ml"], 25)

    def test_linha_desktop_mobile_usa_metas_pep_e_preserva_diarreia(self):
        reg = {
            "nome_paciente": "Paciente Metas", "sexo": "M",
            "meta_kcal": None, "meta_proteina_g": None,
            "evolucao": {"metas": {"kcal_kg": 30, "proteina_g_kg": 1.4,
                                    "kcal_dia": 1800, "proteina_g_dia": 84}},
        }
        vivo = {"visita": {"fi_diarreica": True}}
        linha = im._linha_mobile(reg, vivo)
        self.assertEqual(linha["sexo"], "M")
        self.assertNotIn("sexo", linha["visita"])
        self.assertEqual(linha["visita"]["meta_kcal_kg"], 30)
        self.assertEqual(linha["visita"]["meta_proteina_g_kg"], 1.4)
        self.assertEqual(linha["visita"]["meta_kcal"], 1800)
        self.assertEqual(linha["visita"]["meta_proteina_g"], 84)
        self.assertTrue(linha["visita"]["fi_diarreica"])

    def test_sexo_cadastral_vazio_do_mobile_remove_valor_antigo_do_desktop(self):
        registro = {"sexo": "M", "nome_paciente": "Paciente"}
        proposta = {"tipo": "alterado", "mobile": {"sexo": ""}, "data": DIA}
        atualizado = im._montar_registro(proposta, registro, 1)
        self.assertEqual(atualizado["sexo"], "")

    def test_servidor_antigo_da_erro_claro(self):
        antigo = types.SimpleNamespace(ESQUEMA="", conectar=lambda *_: None)  # como o servidor da 1ª versão: sem migrar/publicar
        with mock.patch.object(im, "_servidor", return_value=antigo):
            with self.assertRaises(im.ErroMobile) as erro:
                im.ler_mobile(os.path.join(tempfile.gettempdir(), "qualquer.db"), DIA)
        self.assertIn("versão antiga", str(erro.exception))


class TestCaracteristicasCopaMobile(_Base):
    def test_linha_mobile_recebe_alergias_meta_hidrica_e_caracteristicas_personalizadas(self):
        reg = {
            "nome_paciente": "Paciente Copa",
            "sexo": "M", "idade_anos": 44, "idade_meses": 0,
            "acompanhante": 1, "alergias_intolerancias": "Alergia à proteína do leite",
            "dm": 1, "has": 0, "drc": 0, "caracteristicas_json": "[]",
            "meta_hidrica_ml": 1800,
        }
        linha = im._linha_mobile(reg, {}, db_path=self.db)
        visita = linha["visita"]
        self.assertEqual(visita["alergias_intolerancias"], "Alergia à proteína do leite")
        self.assertEqual(visita["meta_hidrica_ml"], 1800)
        nomes = json.loads(visita["caracteristicas_copa_json"])
        self.assertIn("Diabetes mellitus", nomes)

    def test_mapear_mobile_preserva_alergias_meta_hidrica_e_antropometria(self):
        linha = {
            "nome": "Paciente Copa", "idade_anos": 44, "idade_meses": 0, "sexo": "M",
            "visita": {
                "alergias_intolerancias": "Intolerância à lactose",
                "meta_hidrica_ml": 1650,
                "antropometria_nao_realizada": True,
                "motivo_antropometria_nao_realizada": "Paciente recusou",
            },
        }
        registro = im._mapear(linha)
        self.assertEqual(registro["alergias_intolerancias"], "Intolerância à lactose")
        self.assertEqual(registro["meta_hidrica_ml"], 1650)
        self.assertTrue(registro["antropometria_nao_realizada"])
        self.assertEqual(registro["motivo_antropometria_nao_realizada"], "Paciente recusou")


    def test_meta_hidrica_nao_drc_preserva_fator_e_peso_corrigido_na_ida_e_volta(self):
        meta_hidrica = {
            "metodo": "30 mL/kg/dia — 55 a 75 anos",
            "fator_ml_kg": 30,
            "peso_considerado_kg": 64.2,
            "meta_ml_dia": 1926,
            "drc": False,
            "referencia": "Referência HU-UFGD/EBSERH.",
        }
        linha = {
            "nome": "Paciente Meta Hídrica",
            "idade_anos": 68, "idade_meses": 0, "sexo": "H",
            "visita": {
                "meta_hidrica_ml": 1926,
                "meta_hidrica_json": meta_hidrica,
                "avaliacao_json": json.dumps({"dados": {"edema": "Ausente"}}),
            },
        }
        registro = im._mapear(linha)
        avaliacao = json.loads(registro["avaliacao_json"])
        self.assertEqual(avaliacao["meta_hidrica"]["fator_ml_kg"], 30)
        self.assertEqual(avaliacao["meta_hidrica"]["peso_considerado_kg"], 64.2)
        self.assertEqual(avaliacao["meta_hidrica"]["meta_ml_dia"], 1926)
        self.assertEqual(registro["meta_hidrica_ml"], 1926)

        publicado = im._linha_mobile({
            "nome_paciente": "Paciente Meta Hídrica",
            "meta_hidrica_ml": registro["meta_hidrica_ml"],
            "avaliacao_json": registro["avaliacao_json"],
            "drc": 0,
        }, {})
        visita_publicada = publicado["visita"]
        meta_publicada = json.loads(visita_publicada["meta_hidrica_json"])
        self.assertEqual(meta_publicada["fator_ml_kg"], 30)
        self.assertEqual(meta_publicada["peso_considerado_kg"], 64.2)
        self.assertEqual(meta_publicada["meta_ml_dia"], 1926)
        self.assertEqual(visita_publicada["meta_hidrica_ml"], 1926)


    def test_avaliacao_antropometrica_e_meta_hidrica_fazem_ida_e_volta_no_json_canonico(self):
        avaliacao = {
            "dados": {
                "sexo": "H", "cor": "B", "idade": 68, "aj": 52, "pb": 28,
                "edema": "++ joelho (3,5 kg)", "ascite": "Moderada (6 kg)",
                "amputacoes": {"Mão": 1, "Pé": 0},
                "drc_estagio": "G5D", "hemodialise": True,
                "diurese_24h_ml": 350, "ingestao_hidrica_ml": 900,
            },
            "peso_ajustado": 64.2,
            "resultado": {
                "peso": 68.0, "ajustado": 64.2, "ajustou": True,
                "amput_pct": 0.7, "fluidos": 9.5, "amputacao_valida": True,
            },
            "meta_hidrica": {
                "metodo": "Hemodiálise — 500 mL + diurese de 24 h",
                "meta_ml_dia": 850, "diurese_24h_ml": 350,
            },
        }
        linha = {
            "nome": "Paciente Avaliação", "idade_anos": 68, "idade_meses": 0, "sexo": "H",
            "visita": {
                "avaliacao_json": json.dumps(avaliacao, ensure_ascii=False),
                "meta_hidrica_ml": 850,
            },
        }
        registro = im._mapear(linha)
        salvo = json.loads(registro["avaliacao_json"])
        self.assertEqual(salvo["dados"]["edema"], "++ joelho (3,5 kg)")
        self.assertEqual(salvo["dados"]["amputacoes"], {"Mão": 1, "Pé": 0})
        self.assertEqual(salvo["resultado"]["ajustado"], 64.2)
        self.assertEqual(salvo["meta_hidrica"]["meta_ml_dia"], 850)
        self.assertEqual(registro["meta_hidrica_ml"], 850)

        publicado = im._linha_mobile({
            "nome_paciente": "Paciente Avaliação", "avaliacao_json": registro["avaliacao_json"],
            "meta_hidrica_ml": registro["meta_hidrica_ml"], "drc": 1,
        }, {})
        visita_publicada = publicado["visita"]
        self.assertEqual(visita_publicada["edema"], "++ joelho (3,5 kg)")
        self.assertEqual(visita_publicada["ascite"], "Moderada (6 kg)")
        self.assertEqual(json.loads(visita_publicada["amputacoes_json"]), {"Mão": 1, "Pé": 0})
        self.assertEqual(visita_publicada["diurese_24h_ml"], 350)
        self.assertEqual(visita_publicada["meta_hidrica_ml"], 850)
        self.assertEqual(json.loads(visita_publicada["meta_hidrica_json"])["meta_ml_dia"], 850)


class TestTimestamps(unittest.TestCase):
    def test_comparacao_aceita_timestamp_naive_e_com_fuso(self):
        self.assertTrue(im._timestamp_maior("2026-11-12 12:00:00", "2026-11-12T11:00:00-03:00"))
        self.assertTrue(im._timestamp_maior("2026-11-12T12:00:00-03:00", "2026-11-12 11:00:00"))
        self.assertFalse(im._timestamp_maior("2026-11-12 10:00:00", "2026-11-12T11:00:00-03:00"))


class TestReceber(_Base):
    def test_mapa_recebido_de_varios_setores_fica_disponivel_na_visao_geral(self):
        ex = exportacao({"A01": {"nome": "Paciente Clínica", "dieta": "Branda"}})
        ex["setores"].append({"id": 2, "nome": "UTI"})
        ex["leitos"].append({"id": 5, "id_setor": 2, "codigo": "U01"})
        ex["mapa"].append({"data": DIA, "id_leito": 5, "nome": "Paciente UTI", "idade_anos": 60,
                           "idade_meses": None, "acompanhante": 0, "dieta": "Pastosa", "diagnostico": "",
                           "pref_sim": "", "pref_nao": "", "por_perfil": "copa"})
        propostas = im.propostas_mapa(self.db, ex)
        self.assertEqual({p["setor"] for p in propostas}, {"Clinica A", "UTI"})
        res = im.aplicar_mapa(self.db, propostas)
        self.assertEqual((res["aplicados"], res["erros"]), (2, []))
        geral = mdb.mapa_do_dia(self.db, DIA, None)
        self.assertEqual(len([x for x in geral if x["registro"]]), 2)
        self.assertEqual({x["leito"]["setor"] for x in geral if x["registro"]}, {"Clinica A", "UTI"})

    def test_novo_paciente_aplica_e_nao_repete(self):
        ex = exportacao({"A02": {"nome": "Joao Teste", "idade_anos": 8, "idade_meses": 3, "acompanhante": 1,
                                 "dieta": "Pastosa", "diagnostico": "Teste", "pref_nao": "peixe"}})
        props = im.propostas_mapa(self.db, ex)
        self.assertEqual([(p["leito"], p["tipo"], p["padrao"]) for p in props], [("A02", "novo", True)])
        res = im.aplicar_mapa(self.db, props)
        self.assertEqual((res["aplicados"], res["erros"]), (1, []))
        r = self.reg("A02")
        self.assertEqual((r["nome_paciente"], r["idade_meses"], r["acompanhante"], r["consistencia"], r["obs_nao"]),
                         ("Joao Teste", 3, 1, "Pastosa", "peixe"))
        self.assertIsNotNone(r["id_paciente"])
        self.assertEqual(im.propostas_mapa(self.db, ex), [])
        with closing(mdb.conectar(self.db)) as c:  # o diagnóstico não tem campo no desktop: fica guardado à parte
            self.assertEqual(c.execute("SELECT diagnostico FROM Mobile_Extra WHERE leito='A02'").fetchone()[0], "Teste")

    def test_alterado_preserva_dados_clinicos_e_suplementos(self):
        self.salvar("A01", nome_paciente="Maria Teste", idade_anos=70, peso_kg=60, altura_cm=160, consistencia="Branda", dm=1,
                    obs_sim="fruta", suplementos=[{"nome": "Modulo X", "qtd_dia": 2, "unidade": "un"}])
        ex = exportacao({"A01": {"nome": "Maria Teste", "idade_anos": 70, "dieta": "Branda", "pref_sim": "fruta", "pref_nao": "peixe"}})
        props = im.propostas_mapa(self.db, ex)
        self.assertEqual([(p["tipo"], p["campos"], p["padrao"]) for p in props], [("alterado", ["obs_nao"], True)])
        self.assertEqual(im.aplicar_mapa(self.db, props)["aplicados"], 1)
        r = self.reg("A01")
        self.assertEqual((r["obs_nao"], r["peso_kg"], r["altura_cm"], r["dm"], len(r["suplementos"])), ("peixe", 60, 160, 1, 1))

    def test_troca_de_paciente_comeca_limpo(self):
        antigo = self.salvar("A03", nome_paciente="Ana Teste", idade_anos=50, peso_kg=60, altura_cm=160)["id_paciente"]
        props = im.propostas_mapa(self.db, exportacao({"A03": {"nome": "Bia Teste", "idade_anos": 30}}))
        self.assertEqual([(p["tipo"], p["padrao"]) for p in props], [("troca", False)])
        self.assertEqual(im.aplicar_mapa(self.db, props)["aplicados"], 1)
        r = self.reg("A03")
        self.assertEqual((r["nome_paciente"], r["peso_kg"], r["idade_anos"]), ("Bia Teste", None, 30))
        self.assertNotEqual(r["id_paciente"], antigo)

    def test_liberar_leito(self):
        self.salvar("A04", nome_paciente="Caio Teste", idade_anos=40)
        props = im.propostas_mapa(self.db, exportacao({"A04": {}}))
        self.assertEqual([(p["tipo"], p["padrao"]) for p in props], [("liberar", False)])
        im.aplicar_mapa(self.db, props)
        self.assertIsNone(self.reg("A04"))

    def test_estado_mobile_mais_antigo_nao_substitui_pc(self):
        self.salvar("A01", nome_paciente="PC", idade_anos=70)
        with closing(mdb.conectar(self.db)) as c:
            c.execute("UPDATE Mapa_Registros SET atualizado_em=? WHERE id_leito=?",
                      ("2026-11-12 12:00:00", self.leito["A01"]))
            c.commit()
        ex = exportacao({"A01": {"nome": "Copa", "idade_anos": 71}})
        ex["mapa"][0]["atualizado_em"] = "2026-11-12T11:00:00-03:00"
        self.assertEqual(im.propostas_mapa(self.db, ex), [])

    def test_estado_mobile_mais_novo_gera_proposta(self):
        self.salvar("A01", nome_paciente="PC", idade_anos=70)
        with closing(mdb.conectar(self.db)) as c:
            c.execute("UPDATE Mapa_Registros SET atualizado_em=? WHERE id_leito=?",
                      ("2026-11-12 10:00:00", self.leito["A01"]))
            c.commit()
        ex = exportacao({"A01": {"nome": "Copa", "idade_anos": 71}})
        ex["mapa"][0]["atualizado_em"] = "2026-11-12T11:00:00-03:00"
        props = im.propostas_mapa(self.db, ex)
        self.assertEqual([(p["tipo"], p["leito"]) for p in props], [("troca", "A01")])

    def test_vazio_do_mobile_nao_apaga_e_geral_equivale_a_livre(self):
        self.salvar("A01", nome_paciente="Maria Teste", idade_anos=70, idade_meses=5, consistencia="Livre", obs_sim="fruta")
        ex = exportacao({"A01": {"nome": "Maria Teste", "idade_anos": 70, "dieta": "Geral"}})  # sem meses e sem preferências
        self.assertEqual(im.propostas_mapa(self.db, ex), [])

    def test_ignorar_nao_repete_ate_o_mobile_mudar(self):
        ex = exportacao({"A02": {"nome": "Joao Teste", "idade_anos": 8}})
        im.ignorar_mapa(self.db, im.propostas_mapa(self.db, ex))
        self.assertEqual(im.propostas_mapa(self.db, ex), [])
        ex2 = exportacao({"A02": {"nome": "Joao Teste", "idade_anos": 9}})
        self.assertEqual(len(im.propostas_mapa(self.db, ex2)), 1)

    def test_refeicoes_e_estoque_sao_idempotentes(self):
        ex = exportacao({})
        for _ in range(2):
            im.importar_refeicoes(self.db, ex)
            self.assertEqual(im.importar_estoque(self.db, ex), (1, 1))
        r = im.resumo(self.db, DIA)
        self.assertEqual(r["refeicoes"], [{"setor": "Clinica A", "refeicao": "almoco", "qtd": 30.0}])
        self.assertEqual((r["estoques"][0]["estoque"], r["estoques"][0]["itens"], r["movimentos"], r["divergentes"]), ("copa", 1, 1, 1))


@unittest.skipIf(not SERVIDOR_OK, "servidor mobile atualizado (pacote Mobile Completo) não instalado")
class TestComServidor(_Base):
    def setUp(self):
        super().setUp()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.mdb = os.path.join(tmp, "mobile.db")
        sv.preparar_banco(self.mdb)
        self.salvar("A01", nome_paciente="Maria Teste", idade_anos=70, consistencia="Branda", dm=1, obs_sim="fruta")

    def mobile(self, sql, *a):
        c = sv.conectar(self.mdb)
        try:
            return [dict(r) for r in c.execute(sql, a)]
        finally:
            c.close()

    def copa_salva(self, linhas):
        c = sv.conectar(self.mdb)
        try:
            sid = c.execute("SELECT id FROM setores WHERE nome='Clinica A'").fetchone()["id"]
            ids = {l["codigo"]: l["id"] for l in c.execute("SELECT id, codigo FROM leitos WHERE id_setor=?", (sid,))}
            u = c.execute("SELECT * FROM usuarios WHERE login='copa1'").fetchone()
            if u is None:  # a correção só aparece com um usuário de verdade (o painel mostra quem pediu)
                sv.criar_usuario(c, "copa1", "Copa Teste", "copa", sid, "senha123")
                u = c.execute("SELECT * FROM usuarios WHERE login='copa1'").fetchone()
            linhas_envio = []
            for cod, campos in linhas.items():
                payload = dict(campos)
                atual = c.execute(
                    "SELECT id_paciente,id_ocupacao,nome,ocupado FROM mapa_dia WHERE data=? AND id_leito=?",
                    (DIA, ids[cod]),
                ).fetchone()
                mesmo_paciente = bool(
                    atual and atual["ocupado"] and atual["id_ocupacao"]
                    and str(atual["nome"] or "").strip().casefold()
                    == str(payload.get("nome") or "").strip().casefold()
                )
                if mesmo_paciente:
                    payload.setdefault("id_paciente", atual["id_paciente"])
                    payload.setdefault("id_ocupacao", atual["id_ocupacao"])
                linhas_envio.append({"id_leito": ids[cod], **payload})
            res = sv.post_mapa(c, dict(u), {"id": sid, "nome": "Clinica A"}, DIA, linhas_envio)
            c.commit()
            return res
        finally:
            c.close()

    def test_exportacao_mobile_eh_snapshot_completo_e_herda_ate_alta(self):
        c = sv.conectar(self.mdb)
        try:
            setor = sv.criar_setor(c, {"nome": "Export", "codigos": ["E01", "E02"]})
            sid = setor["id"]
            lids = {r["codigo"]: r["id"] for r in c.execute(
                "SELECT id,codigo FROM leitos WHERE id_setor=?", (sid,)).fetchall()}
            adm = dict(c.execute("SELECT * FROM usuarios WHERE perfil='admin' ORDER BY id LIMIT 1").fetchone())
            ontem = "2026-11-11"
            sv.gravar(c, "mapa", ontem, str(lids["E01"]),
                      {"ocupado": 1, "nome": "Paciente Herdado", "idade_anos": 60,
                       "_atualizado_em": "2026-11-11T10:00:00-03:00"},
                      adm["id"], "admin")
            c.commit()

            ex = sv.exportar(c, DIA)
            linhas = {x["codigo"]: x for x in ex["mapa"] if x["id_setor"] == sid}
            self.assertEqual(len(linhas), 2)
            self.assertEqual((linhas["E01"]["nome"], linhas["E01"]["data_base"], linhas["E01"]["atualizado_em"]),
                             ("Paciente Herdado", ontem, "2026-11-11T10:00:00-03:00"))
            self.assertEqual((linhas["E02"]["nome"], linhas["E02"]["ocupado"]), ("", 0))

            # Uma alta/liberação explícita vira um novo estado vazio com timestamp mais recente.
            sv.post_mapa(c, adm, {"id": sid, "nome": "Export"}, DIA, [{
                "id_leito": lids["E01"], "nome": "", "ocupado": 0,
                "atualizado_em": "2026-11-12T10:00:00-03:00"
            }], completo=True)
            ex = sv.exportar(c, DIA)
            linha = next(x for x in ex["mapa"] if x["id_setor"] == sid and x["codigo"] == "E01")
            self.assertEqual((linha["nome"], linha["ocupado"], linha["data_base"], linha["atualizado_em"]),
                             ("", 0, DIA, "2026-11-12T10:00:00-03:00"))
            self.assertEqual(ex["esquema"], 4)
        finally:
            c.close()

    def test_snapshot_completo_respeita_o_mais_recente(self):
        c = sv.conectar(self.mdb)
        try:
            setor = sv.criar_setor(c, {"nome": "Clinica A", "codigos": ["A01"]})
            sid = setor["id"]
            lid = c.execute("SELECT id FROM leitos WHERE id_setor=? AND codigo='A01'", (sid,)).fetchone()["id"]
            u = dict(c.execute("SELECT * FROM usuarios WHERE perfil='admin' ORDER BY id LIMIT 1").fetchone())
            base = {"id_leito": lid, "nome": "Copa", "idade_anos": 70, "atualizado_em": "2026-11-12T10:00:00-03:00"}
            sv.post_mapa(c, u, {"id": sid, "nome": "Clinica A"}, DIA, [base], completo=True)
            antigo = {**base, "nome": "PC antigo", "atualizado_em": "2026-11-12T09:00:00-03:00"}
            sv.post_mapa(c, u, {"id": sid, "nome": "Clinica A"}, DIA, [antigo], completo=True)
            self.assertEqual(sv.linhas_mapa(c, sid, DIA)[0]["nome"], "Copa")
            novo = {**base, "nome": "PC novo", "atualizado_em": "2026-11-12T11:00:00-03:00"}
            sv.post_mapa(c, u, {"id": sid, "nome": "Clinica A"}, DIA, [novo], completo=True)
            self.assertEqual(sv.linhas_mapa(c, sid, DIA)[0]["nome"], "PC novo")
        finally:
            c.close()

    def test_ida_e_volta(self):
        # desktop -> mobile: publica para a copa com aviso dos leitos alterados
        res = im.enviar_mapa(self.db, self.mdb, DIA, texto="teste")
        self.assertEqual(next(r for r in res if r["setor"] == "Clinica A")["leitos"], 1)
        a01 = next(r for r in self.mobile("SELECT m.*, l.codigo FROM mapa_dia m JOIN leitos l ON l.id=m.id_leito") if r["codigo"] == "A01")
        self.assertEqual((a01["nome"], a01["dieta"], a01["diagnostico"], a01["pref_sim"], a01["por_perfil"]),
                         ("Maria Teste", "Branda", "DM", "fruta", "admin"))
        self.assertEqual(a01["id_paciente"], self.reg("A01")["id_paciente"])
        self.assertEqual(len(self.mobile("SELECT * FROM avisos")), 1)
        res = im.enviar_mapa(self.db, self.mdb, DIA)  # nada mudou: não avisa de novo
        self.assertEqual(next(r for r in res if r["setor"] == "Clinica A")["leitos"], 0)
        self.assertEqual(len(self.mobile("SELECT * FROM avisos")), 1)
        # a copeira corrige um leito que a nutrição já publicou (vira correção) e informa um paciente novo
        r = self.copa_salva({"A01": {"nome": "Maria Teste", "idade_anos": 70, "dieta": "Branda", "diagnostico": "DM",
                                     "pref_sim": "fruta", "pref_nao": "ovo"},
                             "A02": {"nome": "Joao Teste", "idade_anos": 8, "dieta": "Pastosa"}})
        self.assertEqual((r["pendente"], r["ok"]), (1, 1))
        # mobile -> desktop: as duas coisas chegam como propostas para conferir
        props = {p["leito"]: p for p in im.propostas_mapa(self.db, im.ler_mobile(self.mdb, DIA))}
        self.assertEqual((props["A01"]["tipo"], props["A01"]["campos"], bool(props["A01"]["id_correcao"])), ("alterado", ["obs_nao"], True))
        self.assertEqual((props["A02"]["tipo"], props["A02"]["id_correcao"]), ("novo", None))
        res = im.aplicar_mapa(self.db, list(props.values()), self.mdb)
        self.assertEqual((res["aplicados"], res["erros"]), (2, []))
        self.assertEqual((self.reg("A01")["obs_nao"], self.reg("A02")["nome_paciente"]), ("ovo", "Joao Teste"))
        self.assertEqual(self.mobile("SELECT status FROM correcoes")[0]["status"], "aprovada")
        self.assertEqual(im.propostas_mapa(self.db, im.ler_mobile(self.mdb, DIA)), [])
        # alta no desktop: o leito é liberado na copa (só porque foi o desktop que o preencheu)
        mdb.remover_registro(self.db, self.reg("A01")["id_registro"])
        im.enviar_mapa(self.db, self.mdb, DIA)
        a01 = next(r for r in self.mobile("SELECT m.*, l.codigo FROM mapa_dia m JOIN leitos l ON l.id=m.id_leito") if r["codigo"] == "A01")
        self.assertEqual(a01["nome"], "")

    def test_campos_estruturados_e_suplementos_fazem_ida_e_volta(self):
        catalogo = mdb.listar_suplementos(self.db, apenas_ativos=True)
        self.assertTrue(catalogo)
        s = catalogo[0]
        self.salvar("A03", nome_paciente="Paciente Completo", cor="B", via="Oral", consistencia="Pastosa",
                    dm=1, has=1, laxativa=1, constipante=0, drc=1,
                    suplementos=[{"id_suplemento": s["id_suplemento"], "nome": s["nome"], "modulo": s.get("modulo"),
                                  "ml_oferta": 120, "agua_ml": 25, "refeicoes": ["desjejum", "ceia"],
                                  "qtd_dia": 240, "unidade": "ml", "batido_fruta": True}])
        im.enviar_mapa(self.db, self.mdb, DIA)
        linha = next(r for r in self.mobile("SELECT m.*,l.codigo FROM mapa_dia m JOIN leitos l ON l.id=m.id_leito")
                     if r["codigo"] == "A03")
        self.assertEqual((linha["cor"], linha["via"], linha["consistencia"], linha["dm"], linha["has"],
                          linha["laxativa"], linha["constipante"], linha["drc"]),
                         ("B", "Oral", "Pastosa", 1, 1, 1, 0, 1))
        sup = json.loads(linha["suplementos_json"])[0]
        self.assertEqual((sup["ml_oferta"], sup["agua_ml"], sup["refeicoes"], sup["qtd_dia"], sup["batido_fruta"]),
                         (120.0, 25.0, ["desjejum", "ceia"], 240.0, True))
        with closing(sv.conectar(self.mdb)) as c:
            self.assertTrue(c.execute("SELECT 1 FROM suplementos_catalogo WHERE id_suplemento=? AND ativo=1",
                                      (s["id_suplemento"],)).fetchone())
        # A Copa não pode alterar a prescrição: o servidor preserva os valores do Administrador.
        self.copa_salva({"A03": {"nome": "Paciente Completo", "id_paciente": self.reg("A03")["id_paciente"],
                                  "cor": "B", "via": "Oral", "consistencia": "Pastosa",
                                  "dm": 1, "has": 1, "laxativa": 1, "constipante": 0, "drc": 1,
                                  "suplementos": [{"id_suplemento": s["id_suplemento"], "nome": s["nome"],
                                                   "modulo": s.get("modulo"), "ml_oferta": 130, "agua_ml": 30,
                                                   "refeicoes": ["desjejum", "ceia"], "batido_fruta": False}]}})
        propostas = im.propostas_mapa(self.db, im.ler_mobile(self.mdb, DIA))
        self.assertFalse(any("suplementos" in p.get("campos", []) for p in propostas))
        atualizado = self.reg("A03")["suplementos"][0]
        self.assertEqual((atualizado["ml_oferta"], atualizado["agua_ml"], atualizado["refeicoes"],
                          atualizado["batido_fruta"]), (120.0, 25.0, ["desjejum", "ceia"], True))

    def test_alteracoes_da_copa_ficam_visiveis_pendentes_sem_mudar_mapa_oficial(self):
        im.enviar_mapa(self.db, self.mdb, DIA)
        self.copa_salva({"A01": {"nome": "Maria Teste", "idade_anos": 70,
                                  "pref_nao": "Não aceita ovo"}})
        with closing(sv.conectar(self.mdb)) as c:
            sid = c.execute("SELECT id FROM setores WHERE nome='Clinica A'").fetchone()["id"]
            propostas = sv.propostas_pendentes_mapa(c, sid, DIA)
            oficial = next(x for x in sv.linhas_mapa(c, sid, DIA) if x["codigo"] == "A01")
        self.assertEqual(len(propostas), 1)
        self.assertEqual(propostas[0]["valor_proposto"]["pref_nao"], "Não aceita ovo")
        # O mapa oficial só muda depois da aprovação no programa do computador.
        self.assertEqual(oficial["pref_nao"], "")

    def test_copa_acrescenta_suplemento_sem_alterar_prescricao_existente(self):
        catalogo = mdb.listar_suplementos(self.db, apenas_ativos=True)
        if len(catalogo) < 2:
            self.skipTest("o banco de teste precisa de dois suplementos ativos")
        original, novo = catalogo[:2]
        self.salvar("A03", nome_paciente="Paciente Suplementado", suplementos=[{
            "id_suplemento": original["id_suplemento"], "nome": original["nome"], "modulo": original.get("modulo"),
            "ml_oferta": 120, "agua_ml": 25, "refeicoes": ["desjejum"], "qtd_dia": 120,
            "unidade": "ml", "batido_fruta": False
        }])
        im.enviar_mapa(self.db, self.mdb, DIA)
        self.copa_salva({"A03": {
            "nome": "Paciente Suplementado",
            "id_paciente": self.reg("A03")["id_paciente"],
            "suplementos": [
                {"id_suplemento": original["id_suplemento"], "nome": original["nome"],
                 "ml_oferta": 900, "agua_ml": 900, "refeicoes": ["ceia"], "batido_fruta": True},
                {"id_suplemento": novo["id_suplemento"], "nome": novo["nome"], "modulo": novo.get("modulo"),
                 "ml_oferta": 0, "agua_ml": 0, "refeicoes": []}
            ]
        }})
        propostas = im.propostas_mapa(self.db, im.ler_mobile(self.mdb, DIA))
        proposta = next((p for p in propostas if p["leito"] == "A03"), None)
        self.assertIsNotNone(proposta)
        suplementos = proposta["mobile"]["suplementos"]
        por_id = {int(s["id_suplemento"]): s for s in suplementos}
        self.assertEqual((por_id[int(original["id_suplemento"])]["ml_oferta"],
                          por_id[int(original["id_suplemento"])]["agua_ml"],
                          por_id[int(original["id_suplemento"])]["refeicoes"]), (120.0, 25.0, ["desjejum"]))
        self.assertTrue(por_id[int(novo["id_suplemento"])]["pendente_configuracao"])
        self.assertEqual(por_id[int(novo["id_suplemento"])]["ml_oferta"], 0.0)

    def test_envio_desktop_nao_oculta_atualizacao_mobile_mais_recente(self):
        im.enviar_mapa(self.db, self.mdb, DIA)
        with closing(sv.conectar(self.mdb)) as c:
            sid = c.execute("SELECT id FROM setores WHERE nome='Clinica A'").fetchone()["id"]
            lid = c.execute("SELECT id FROM leitos WHERE id_setor=? AND codigo='A01'", (sid,)).fetchone()["id"]
            copa = c.execute("SELECT * FROM usuarios WHERE login='copa1'").fetchone()
            if copa is None:
                sv.criar_usuario(c, "copa1", "Copa Teste", "copa", sid, "senha123")
                copa = c.execute("SELECT * FROM usuarios WHERE login='copa1'").fetchone()
            # Simula uma alteração mobile com timestamp posterior ao snapshot do desktop.
            sv.gravar(c, "mapa", DIA, str(lid), {
                "ocupado": 1, "nome": "Maria Teste", "pref_nao": "Atualização feita na Copa",
                "_atualizado_em": "2099-01-01T00:00:00"
            }, copa["id"], "copa")
            c.commit()
        im.enviar_mapa(self.db, self.mdb, DIA)
        propostas = im.propostas_mapa(self.db, im.ler_mobile(self.mdb, DIA))
        proposta = next((p for p in propostas if p["leito"] == "A01"), None)
        self.assertIsNotNone(proposta)
        self.assertIn("obs_nao", proposta["campos"])
        self.assertEqual(proposta["mobile"]["obs_nao"], "Atualização feita na Copa")

    def test_correcao_recusada_no_desktop(self):
        im.enviar_mapa(self.db, self.mdb, DIA)
        self.copa_salva({"A01": {"nome": "Maria Teste", "idade_anos": 70, "pref_nao": "ovo"}})
        props = im.propostas_mapa(self.db, im.ler_mobile(self.mdb, DIA))
        self.assertEqual(len(props), 1)
        im.ignorar_mapa(self.db, props, self.mdb)
        self.assertEqual(self.mobile("SELECT status FROM correcoes")[0]["status"], "recusada")
        self.assertIsNone(self.reg("A01")["obs_nao"] or None)


    def test_sincronizacao_automatica_publica_mapa_e_preserva_propostas_para_revisao(self):
        primeira = im.sincronizar_automaticamente(self.db, self.mdb, DIA)
        self.assertEqual(primeira["propostas_mapa"], 0)
        self.assertGreaterEqual(primeira["leitos_enviados"], 1)

        self.copa_salva({"A01": {"nome": "Maria Teste", "idade_anos": 70,
                                  "dieta": "Branda", "pref_nao": "peixe"}})
        segunda = im.sincronizar_automaticamente(self.db, self.mdb, DIA)
        self.assertEqual(segunda["propostas_mapa"], 1)
        # A sincronização de fundo não altera o prontuário: a equipe precisa aprovar a proposta.
        self.assertIsNone(self.reg("A01")["obs_nao"])


def _importar_mobile_ui():
    """Importa mobile_ui com tkinter/customtkinter trocados por mocks (sem janela) e restaura o resto do processo."""
    nomes = ("customtkinter", "tkinter", "tkinter.ttk", "tkinter.messagebox", "tkinter.filedialog")
    antes = {n: sys.modules.get(n) for n in nomes}
    sys.modules.update({n: mock.MagicMock(name=n) for n in nomes})
    sys.modules.pop("mobile_ui", None)
    try:
        import mobile_ui
    finally:
        for n, m in antes.items():
            if m is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = m
    return mobile_ui


class TestTela(_Base):
    def test_tela_monta_sem_erro(self):
        ui = _importar_mobile_ui().MobileUI(mock.MagicMock(), self.db, os.path.dirname(self.db))
        ui.mostrar()
        # A tela não armazena nem resolve um caminho SQLite do servidor.
        self.assertFalse(hasattr(ui, "mobile_db"))

    @unittest.skipIf(not SERVIDOR_OK, "servidor mobile atualizado (pacote Mobile Completo) não instalado")
    def test_tela_confere_e_aplica(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        mob = os.path.join(tmp, "mobile.db")
        senha_admin = sv.preparar_banco(mob)
        c = sv.conectar(mob)
        sid = sv.criar_setor(c, {"nome": "Clinica A", "prefixo": "A", "inicio": 1, "fim": 4})["id"]
        lid = c.execute("SELECT id FROM leitos WHERE codigo='A02'").fetchone()["id"]
        sv.post_mapa(c, {"id": 9, "perfil": "copa", "id_setor": sid}, {"id": sid, "nome": "Clinica A"}, DIA,
                     [{"id_leito": lid, "nome": "Joao Teste", "idade_anos": 8}])
        c.commit()
        c.close()
        servidor = sv.criar_servidor(mob, 0, "127.0.0.1")
        thread_servidor = threading.Thread(
            target=servidor.serve_forever, daemon=True
        )
        thread_servidor.start()

        def parar_servidor():
            servidor.shutdown()
            servidor.server_close()
            thread_servidor.join(timeout=5)

        self.addCleanup(parar_servidor)
        url = "http://127.0.0.1:%d" % servidor.server_address[1]

        app = mock.MagicMock()
        app.mapa = None  # sem a tela do Mapa: critério e tabelas LMS padrão
        mobile_ui = _importar_mobile_ui()
        ui = mobile_ui.MobileUI(app, self.db, os.path.dirname(self.db))
        ui.sessao_http.conectar(url, "admin", senha_admin)

        # Este teste valida o fluxo da tela com a API HTTP real, não o agendamento concorrente.
        # Executa os workers de forma determinística; a thread real é coberta
        # separadamente por tests/test_ui_workers.py.
        def executar_sincrono(janela, trabalho, ao_sucesso=None, ao_erro=None,
                              ao_finalizar=None, nome="teste"):
            try:
                resultado = trabalho()
            except Exception as exc:
                if ao_erro:
                    ao_erro(exc)
            else:
                if ao_sucesso:
                    ao_sucesso(resultado)
            finally:
                if ao_finalizar:
                    ao_finalizar()

        with mock.patch.object(mobile_ui.ui_workers, "executar_em_segundo_plano",
                               side_effect=executar_sincrono):
            ui.mostrar()
            ui.data = date(2026, 11, 12)
            ui._verificar()
            self.assertEqual(len(ui.propostas), 1)
            ui.tree.selection.return_value = tuple(ui.propostas)
            ui._aplicar()
        self.assertEqual(self.reg("A02")["nome_paciente"], "Joao Teste")



class TestCatalogoPedidosAlmox(unittest.TestCase):
    def test_desktop_cadastra_item_tbca_e_calcula_prazo_de_recebimento(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco = os.path.join(pasta, "mobile.db")
            sv.preparar_banco(banco)
            item_id = im.salvar_produto_almox(banco, {
                "nome": "Leite teste", "unidade": "frasco", "preco_unitario": "8,50",
                "embalagem_qtd": "1000", "embalagem_un": "ml", "tbca_id": "T001",
            }, estoque_inicial="4")
            c = sv.conectar(banco)
            try:
                item = c.execute("SELECT * FROM itens WHERE id=?", (item_id,)).fetchone()
                self.assertEqual(item["tbca_id"], "T001")
                self.assertEqual(item["embalagem_un"], "ml")
            finally:
                c.close()
            with mock.patch.object(sv, "agora_dt",
                                   lambda: datetime(2026, 11, 10, 9, 0, tzinfo=sv.TZ)):
                pedido = im.criar_pedido_almox(banco, item_id, 2, "Fornecedor teste", "Pedido teste", "Perfil desktop")
            with mock.patch.object(sv, "agora_dt",
                                   lambda: datetime(2026, 11, 12, 10, 0, tzinfo=sv.TZ)):
                im.receber_pedido_almox(banco, pedido, "Perfil desktop")
            prazo = im.prazo_medio_produto(banco, item_id)
            self.assertEqual(prazo["pedidos_recebidos"], 1)
            self.assertAlmostEqual(prazo["prazo_medio_dias"], 2.0)
            self.assertEqual(prazo["pendentes"], 0)



if __name__ == "__main__":
    unittest.main()

@unittest.skipIf(not SERVIDOR_OK, "servidor mobile atualizado não instalado")
class TestCatalogoAlmoxDesktopMobile(unittest.TestCase):
    def setUp(self):
        import almox_db as adb
        self.adb = adb
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.db = os.path.join(self.tmp, "desktop.db")
        self.mdb = os.path.join(self.tmp, "mobile.db")
        adb.inicializar(self.db)
        sv.preparar_banco(self.mdb)

    def item(self, nome="Arroz", unidade="kg", preco="5,50", tbca_id=None):
        dados = {"nome": nome, "unidade": unidade, "categoria": "Gêneros alimentícios",
                 "valor_unitario": preco}
        if tbca_id is not None:
            dados["tbca_id"] = tbca_id
        return self.adb.salvar_item(self.db, dados)

    def mobile(self, sql, args=()):
        c = sv.conectar(self.mdb)
        try:
            return [dict(r) for r in c.execute(sql, args)]
        finally:
            c.close()

    def test_publica_item_e_cria_espelho_gestao_alimentar(self):
        import gestao_alimentar_db as gadb
        iid = self.item(tbca_id="T001")
        res = im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        self.assertEqual((res["sincronizados"], res["criados"], res["erros"]), (1, 1, []))
        mobile = self.mobile("SELECT id,nome,unidade,preco_unitario,tbca_id FROM itens")
        self.assertEqual(len(mobile), 1)
        self.assertEqual((mobile[0]["nome"], mobile[0]["unidade"], mobile[0]["preco_unitario"], mobile[0]["tbca_id"]),
                         ("Arroz", "kg", 5.5, "T001"))
        espelho = gadb.listar_produtos_almox(self.db)
        self.assertEqual(len(espelho), 1)
        self.assertEqual(espelho[0]["id_mobile"], mobile[0]["id"])
        self.assertEqual(espelho[0]["tbca_id"], "T001")
        with closing(mdb.conectar(self.db)) as c:
            vinculo = c.execute("SELECT id_item_mobile FROM Almox_Mobile_Vinculos WHERE id_item_desktop=?",
                                (iid,)).fetchone()
        self.assertEqual(vinculo["id_item_mobile"], mobile[0]["id"])


    def test_preserva_tbca_existente_no_mobile_quando_item_desktop_nao_tem_vinculo(self):
        iid = self.item()
        im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        mobile_id = self.mobile("SELECT id FROM itens")[0]["id"]
        c = sv.conectar(self.mdb)
        try:
            c.execute("UPDATE itens SET tbca_id='T777' WHERE id=?", (mobile_id,))
            c.commit()
        finally:
            c.close()
        im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        item_desktop = self.adb.obter_item(self.db, iid)
        item_mobile = self.mobile("SELECT tbca_id FROM itens WHERE id=?", (mobile_id,))[0]
        self.assertEqual(item_desktop["tbca_id"], "T777")
        self.assertEqual(item_mobile["tbca_id"], "T777")


    def test_remocao_explicita_do_tbca_no_desktop_limpa_o_mobile(self):
        iid = self.item(tbca_id="T777")
        im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        mobile_id = self.mobile("SELECT id FROM itens")[0]["id"]
        self.adb.salvar_item(self.db, {
            "id_item": iid, "nome": "Arroz", "unidade": "kg",
            "categoria": "Gêneros alimentícios", "valor_unitario": "5,50",
            "tbca_id": None, "tbca_vinculo_definido": True,
        })
        im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        item_mobile = self.mobile("SELECT tbca_id FROM itens WHERE id=?", (mobile_id,))[0]
        self.assertIsNone(item_mobile["tbca_id"])
        self.assertIsNone(self.adb.obter_item(self.db, iid)["tbca_id"])

    def test_importa_categoria_e_validade_editadas_no_mobile(self):
        iid = self.item()
        im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        mobile_id = self.mobile("SELECT id FROM itens")[0]["id"]
        c = sv.conectar(self.mdb)
        try:
            c.execute("UPDATE itens SET categoria=?,validade=? WHERE id=?",
                      ("Temperos e condimentos", "2026-12-31", mobile_id))
            c.commit()
        finally:
            c.close()
        resultado = im.importar_classificacao_almox_mobile(self.db, self.mdb)
        item = self.adb.obter_item(self.db, iid)
        self.assertEqual(resultado["atualizados"], 1)
        self.assertEqual((item["categoria"], item["validade"]), ("Temperos e condimentos", "2026-12-31"))

    def test_sincronizacao_repetida_atualiza_sem_duplicar(self):
        iid = self.item()
        im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        self.adb.salvar_item(self.db, {
            "id_item": iid, "nome": "Arroz integral", "unidade": "kg",
            "categoria": "Gêneros alimentícios", "valor_unitario": "6,25", "tbca_id": "T002"
        })
        res = im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        rows = self.mobile("SELECT id,nome,preco_unitario,tbca_id FROM itens")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["nome"], rows[0]["preco_unitario"], rows[0]["tbca_id"]), ("Arroz integral", 6.25, "T002"))
        self.assertEqual(res["criados"], 0)
        self.assertEqual(res["atualizados"], 1)

    def test_reutiliza_item_existente_sem_vinculo_e_bloqueia_unidade_divergente(self):
        self.item()
        c = sv.conectar(self.mdb)
        try:
            c.execute("INSERT INTO itens(nome,unidade) VALUES('Arroz','kg')")
            c.commit()
        finally:
            c.close()
        res = im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        self.assertEqual((res["criados"], res["atualizados"], res["erros"]), (0, 1, []))
        self.assertEqual(len(self.mobile("SELECT id FROM itens")), 1)

        iid2 = self.item("Feijão", "kg")
        c = sv.conectar(self.mdb)
        try:
            c.execute("INSERT INTO itens(nome,unidade) VALUES('Feijão','pacote')")
            c.commit()
        finally:
            c.close()
        res = im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        erro = next(x for x in res["erros"] if x["id_item"] == iid2)
        self.assertIn("unidade diferente", erro["erro"])
        self.assertEqual(len(self.mobile("SELECT id FROM itens WHERE nome='Feijão'")), 1)

    def test_desativacao_desktop_reflete_status_mobile_sem_apagar_historico(self):
        iid = self.item()
        im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        self.adb.alterar_item_ativo(self.db, iid, False)
        im.sincronizar_catalogo_almox_desktop(self.db, self.mdb)
        rows = self.mobile("SELECT ativo FROM itens")
        self.assertEqual(rows[0]["ativo"], 0)



class TestPublicarMenuDia(unittest.TestCase):
    def test_publica_snapshot_com_ficha_e_repeticao_nao_cria_nova_versao(self):
        import gestao_alimentar_db as ga

        fd, caminho = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.addCleanup(_remover, caminho)
        def abrir_mobile(*_args):
            conn = sqlite3.connect(caminho)
            conn.row_factory = sqlite3.Row
            return servidor, conn
        servidor = types.SimpleNamespace(LOCK=threading.Lock())
        preparacoes = [{
            "id_preparacao_dia": 7, "refeicao": "almoco", "nome": "Arroz",
            "categoria": "acompanhamento", "porcoes_previstas": 80, "id_ficha": 3,
        }]
        ficha = {
            "id_ficha": 3, "nome": "Arroz branco", "modo_preparo": "Lavar e cozinhar",
            "ingredientes": [{"nome": "Arroz", "qtd_per_capita": 50, "unidade": "g"}],
            "etapas_preparo": [{"ordem": 1, "instrucao": "Lavar"}],
            "imagens": [],
        }
        with mock.patch.object(im, "_abrir_mobile", side_effect=abrir_mobile), \
             mock.patch.object(ga, "listar_preparacoes_dia", return_value=preparacoes), \
             mock.patch.object(ga, "obter_ficha", return_value=ficha), \
             mock.patch.object(ga, "obter_imagem_ficha", return_value=None):
            primeira = im.publicar_menu_dia("desktop.db", "mobile.db", DIA)
            segunda = im.publicar_menu_dia("desktop.db", "mobile.db", DIA)
            preparacoes[0]["nome"] = "Arroz integral"
            terceira = im.publicar_menu_dia("desktop.db", "mobile.db", DIA)

        self.assertEqual(primeira["total"], 6)
        self.assertTrue(any(x.get("alterado") for x in primeira["publicacoes"]))
        self.assertEqual(next(x for x in primeira["publicacoes"] if x["refeicao"] == "almoco")["versao"], 1)
        self.assertTrue(all(not x.get("alterado") for x in segunda["publicacoes"]))
        self.assertEqual(next(x for x in segunda["publicacoes"] if x["refeicao"] == "almoco")["versao"], 1)
        self.assertEqual(next(x for x in terceira["publicacoes"] if x["refeicao"] == "almoco")["versao"], 2)
        conn = sqlite3.connect(caminho)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT snapshot_json FROM menu_dia_publicacoes WHERE data=? AND refeicao='almoco'",
            (DIA,)).fetchone()
        snapshot = json.loads(row["snapshot_json"])
        item = snapshot["preparacoes"][0]
        self.assertEqual(snapshot["versao"], 2)
        self.assertEqual(item["nome"], "Arroz integral")
        self.assertEqual(item["ficha"]["ingredientes"][0]["nome"], "Arroz")
        self.assertEqual(item["ficha"]["etapas_preparo"][0]["instrucao"], "Lavar")
        historico = conn.execute(
            "SELECT versao FROM menu_dia_publicacoes_historico WHERE data=? AND refeicao='almoco' ORDER BY versao",
            (DIA,)).fetchall()
        self.assertEqual([r["versao"] for r in historico], [1, 2])
        conn.close()

    def test_refeicao_invalida_e_rejeitada_antes_de_abrir_mobile(self):
        with mock.patch.object(im, "_abrir_mobile") as abrir:
            with self.assertRaises(im.ErroMobile):
                im.publicar_menu_dia("desktop.db", "mobile.db", DIA, "cafe")
        abrir.assert_not_called()


class TestImportarProducaoMobile(unittest.TestCase):
    def test_importa_e_atualiza_registro_mobile_no_historico_desktop_sem_duplicar(self):
        import gestao_alimentar_db as ga

        with tempfile.TemporaryDirectory() as pasta:
            desktop = str(Path(pasta) / "desktop.db")
            mobile = str(Path(pasta) / "mobile.db")
            ga.inicializar(desktop)
            with ga._conexao(desktop) as conn:
                cur = conn.execute("""INSERT INTO GA_Preparacoes_Dia(
                    data,refeicao,nome,porcoes_previstas,id_ficha,ativa,criado_em,atualizado_em
                ) VALUES(?,?,?,?,NULL,1,?,?)""",
                    ("2026-11-26", "almoco", "Arroz", 80,
                     "2026-11-26T09:00:00-03:00", "2026-11-26T09:00:00-03:00"))
                id_preparacao = cur.lastrowid

            conn = sqlite3.connect(mobile)
            try:
                conn.executescript("""CREATE TABLE menu_dia_producao(
                    id_registro INTEGER PRIMARY KEY, data TEXT, refeicao TEXT, id_preparacao_dia INTEGER,
                    nome_preparacao_snapshot TEXT, categoria_snapshot TEXT, porcoes_planejadas REAL,
                    porcoes_produzidas REAL, porcoes_faltantes REAL, faltou_preparacao INTEGER,
                    peso_por_porcao_g REAL, observacao TEXT, usuario TEXT, criado_em TEXT, atualizado_em TEXT
                );
                CREATE TABLE menu_dia_producao_cubas(
                    id_cuba INTEGER PRIMARY KEY, id_registro INTEGER, identificacao TEXT,
                    peso_desperdicio_kg REAL, peso_sobra_kg REAL, observacao TEXT, ordem INTEGER
                );""")
                conn.execute("""INSERT INTO menu_dia_producao VALUES(
                    1,'2026-11-26','almoco',?,'Arroz branco','acompanhamento',80,76,4,0,
                    150,'Reposição parcial','cozinha','2026-11-26T10:00:00-03:00','2026-11-26T11:00:00-03:00'
                )""", (id_preparacao,))
                conn.execute("""INSERT INTO menu_dia_producao_cubas VALUES(
                    1,1,'Cuba 1',0.1,0.4,'',1
                )""")
                conn.commit()
            finally:
                conn.close()

            primeira = im.importar_registros_producao_mobile(
                desktop, mobile, "2026-11-26", "2026-11-26")
            self.assertEqual(primeira["importados"], 1)
            registros = ga.listar_registros_producao(
                desktop, "2026-11-26", "2026-11-26")
            self.assertEqual(len(registros), 1)
            self.assertEqual(registros[0]["nome_preparacao_snapshot"], "Arroz branco")
            detalhe = ga.obter_registro_producao(desktop, registros[0]["id_registro"])
            self.assertEqual(detalhe["cubas"][0]["identificacao"], "Cuba 1")

            repetida = im.importar_registros_producao_mobile(
                desktop, mobile, "2026-11-26", "2026-11-26")
            self.assertEqual(repetida["importados"], 0)

            conn = sqlite3.connect(mobile)
            try:
                conn.execute("""UPDATE menu_dia_producao SET porcoes_produzidas=78,
                    porcoes_faltantes=2,atualizado_em='2026-11-26T12:00:00-03:00'
                    WHERE id_registro=1""")
                conn.execute("DELETE FROM menu_dia_producao_cubas WHERE id_registro=1")
                conn.execute("""INSERT INTO menu_dia_producao_cubas VALUES(
                    2,1,'Cuba 2',0.05,0.2,'Atualizada',1
                )""")
                conn.commit()
            finally:
                conn.close()

            atualizada = im.importar_registros_producao_mobile(
                desktop, mobile, "2026-11-26", "2026-11-26")
            self.assertEqual(atualizada["importados"], 1)
            registros = ga.listar_registros_producao(
                desktop, "2026-11-26", "2026-11-26")
            self.assertEqual(len(registros), 1)
            self.assertEqual(registros[0]["porcoes_produzidas"], 78)
            detalhe = ga.obter_registro_producao(desktop, registros[0]["id_registro"])
            self.assertEqual(detalhe["cubas"][0]["identificacao"], "Cuba 2")



@unittest.skipIf(not SERVIDOR_OK, "servidor mobile atualizado não instalado")
class TestMigracaoTbcaMobile(unittest.TestCase):
    def test_banco_mobile_legado_recebe_tbca_id_sem_perder_itens(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco = os.path.join(pasta, "mobile.db")
            sv.preparar_banco(banco)
            c = sv.conectar(banco)
            try:
                c.execute("ALTER TABLE itens DROP COLUMN tbca_id")
                c.execute(
                    "INSERT INTO itens(id,nome,unidade) VALUES(41,'Arroz legado','kg')"
                )
                c.commit()
            finally:
                c.close()

            # A leitura feita pelo botão de sincronização deve executar a migração
            # antes de consultar i.tbca_id, preservando o catálogo que já existia.
            produtos = im.ler_produtos_almox(banco)
            self.assertEqual(len(produtos), 1)
            self.assertEqual(
                (produtos[0]["id_item"], produtos[0]["nome"], produtos[0]["tbca_id"]),
                (41, "Arroz legado", None),
            )
            c = sv.conectar(banco)
            try:
                colunas = {r[1] for r in c.execute("PRAGMA table_info(itens)")}
                self.assertIn("tbca_id", colunas)
            finally:
                c.close()
