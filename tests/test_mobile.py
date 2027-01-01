"""Testes do NutriLab Mobile (criado em 12/11/2026). Dados 100% sintéticos; servidor em 127.0.0.1, porta livre."""
import json
import tempfile
import threading
import unittest
from contextlib import closing
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from mobile import servidor as sv


class MobileTest(unittest.TestCase):
    @classmethod
    def chamar(cls, tok, metodo, caminho, corpo=None):
        cab = {"Content-Type": "application/json"}
        if tok:
            cab["Authorization"] = "Bearer " + tok
        dados = json.dumps(corpo).encode() if corpo is not None else None
        req = urllib.request.Request(cls.base + caminho, data=dados, method=metodo, headers=cab)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    @classmethod
    def entrar(cls, login, senha):
        cod, j = cls.chamar(None, "POST", "/api/login", {"login": login, "senha": senha})
        assert cod == 200, j
        return j["token"]

    @classmethod
    def setUpClass(cls):
        sv._DEBUG_HTTP_ERRORS = True
        cls.tmp = tempfile.TemporaryDirectory()
        db = str(Path(cls.tmp.name) / "teste.db")
        senha = sv.preparar_banco(db)
        cls.db = db
        cls.srv = sv.criar_servidor(db, 0)
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.adm = cls.entrar("admin", senha)
        cls.chamar(cls.adm, "POST", "/api/admin/setores", {"nome": "Clinica A", "prefixo": "A", "inicio": 1, "fim": 6})
        cls.chamar(cls.adm, "POST", "/api/admin/setores", {"nome": "Clinica B", "codigos": ["B1"]})
        cls.chamar(cls.adm, "POST", "/api/admin/itens", {"nome": "Arroz", "unidade": "kg"})
        for login, perfil, setor in [("cop", "copa", 1), ("cop2", "copa", 2), ("nut", "nutricionista", 1),
                                     ("nut2", "nutricionista", 2), ("coz", "estoque_cozinha", None), ("alm", "estoque_almox", None)]:
            cod, j = cls.chamar(cls.adm, "POST", "/api/admin/usuarios",
                                {"login": login, "nome": login, "perfil": perfil, "id_setor": setor, "senha": "senha123"})
            assert cod == 200, j
        cls.t = {k: cls.entrar(k, "senha123") for k in ("cop", "cop2", "nut", "nut2", "coz", "alm")}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()
        sv._DEBUG_HTTP_ERRORS = False

    # -------------------------------------------------------------- auxiliares
    def leito(self, tok, lid, dia=None):
        cod, j = self.chamar(tok, "GET", "/api/mapa?setor=1" + ("&data=" + dia if dia else ""))
        self.assertEqual(cod, 200, j)
        return next(l for l in j["linhas"] if l["id_leito"] == lid)

    def publicar(self, linhas, dia=None, texto=None):
        extra = {"data": dia} if dia else {}
        nut = self.t["nut"]
        self.assertEqual(self.chamar(nut, "POST", "/api/mapa", {"setor": 1, "linhas": linhas, **extra})[0], 200)
        return self.chamar(nut, "POST", "/api/nutri/publicar", {"setor": 1, "texto": texto, **extra})

    def ontem(self):
        return (date.fromisoformat(sv.hoje()) - timedelta(days=1)).isoformat()

    def em(self, h, m=0):
        return mock.patch.object(sv, "agora_dt", lambda: datetime(2026, 11, 12, h, m, tzinfo=sv.TZ))

    def qtd(self, est, dia=None):
        consulta = "/api/estoque?estoque=" + est
        if dia:
            consulta += "&data=" + dia
        linhas = self.chamar(self.adm, "GET", consulta)[1]["linhas"]
        return next(l["qtd"] for l in linhas if l["nome"] == "Arroz")

    def limpar_itens_almox_teste(self, ids):
        c = sv.conectar(self.db)
        try:
            marcadores = ",".join("?" for _ in ids)
            for tabela in ("movimentos", "estoque_dia"):
                c.execute(f"DELETE FROM {tabela} WHERE id_item IN ({marcadores})", tuple(ids))
            c.execute(f"DELETE FROM itens WHERE id IN ({marcadores})", tuple(ids))
            c.commit()
        finally:
            c.close()

    def test_norm_preserva_progressao_regressao_substituicao_e_composicao(self):
        linha = {
            "nome": "Paciente Teste", "via": "Enteral",
            "suplementos": [{
                "id_suplemento": 1, "nome": "Fórmula nova", "unidade": "ml",
                "volume_inicial_ml": 100, "meta_ml_oferta": 190,
                "incremento_diario_ml": 30, "data_inicio_evolucao": sv.hoje(),
                "progressao_autorizada": True, "volume_anterior_ml": 170,
                "motivo_regressao": "intolerância gastrointestinal",
                "motivo_substituicao": "baixa tolerância à fórmula anterior",
                "suplemento_anterior": "Fórmula anterior",
                "kcal_100": 100, "ptn_100": 10,
                "refeicoes": ["colacao", "lanche"],
                "preparacoes": [
                    {"refeicao": "colacao", "dose": 100, "agua_adicionada_ml": 10},
                    {"refeicao": "lanche", "dose": 100, "agua_adicionada_ml": 10},
                ],
            }],
        }
        normalizado = sv.norm(linha)
        suplemento = normalizado["suplementos"][0]
        self.assertTrue(suplemento["progressao_autorizada"])
        self.assertEqual(suplemento["volume_anterior_ml"], 170)
        self.assertEqual(suplemento["motivo_regressao"], "intolerância gastrointestinal")
        self.assertEqual(suplemento["motivo_substituicao"], "baixa tolerância à fórmula anterior")
        self.assertEqual(suplemento["suplemento_anterior"], "Fórmula anterior")
        self.assertEqual(suplemento["kcal_100"], 100)
        self.assertEqual(suplemento["ptn_100"], 10)
        self.assertEqual([p["dose"] for p in suplemento["preparacoes"]],
                         [suplemento["volume_atual_ml"], suplemento["volume_atual_ml"]])

    def test_norm_calcula_progressao_pela_data_historica_do_mapa(self):
        linha = {
            "nome": "Paciente Teste", "via": "Enteral",
            "suplementos": [{
                "id_suplemento": 1, "nome": "Fórmula", "unidade": "ml",
                "volume_inicial_ml": 100, "meta_ml_oferta": 190,
                "incremento_diario_ml": 30, "data_inicio_evolucao": "2026-12-07",
                "progressao_autorizada": True, "refeicoes": ["colacao", "lanche"],
                "preparacoes": [
                    {"refeicao": "colacao", "dose": 100},
                    {"refeicao": "lanche", "dose": 100},
                ],
            }],
        }
        normalizado = sv.norm(linha, data_referencia="2026-12-09")
        suplemento = normalizado["suplementos"][0]
        self.assertEqual(suplemento["volume_atual_ml"], 160)
        self.assertEqual(suplemento["qtd_dia"], 320)
        self.assertEqual([p["dose"] for p in suplemento["preparacoes"]], [160, 160])

    def test_norm_rejeita_progressao_com_volumes_diferentes_por_refeicao(self):
        linha = {
            "nome": "Paciente Teste", "via": "Enteral",
            "suplementos": [{
                "id_suplemento": 1, "nome": "Fórmula", "unidade": "ml",
                "volume_inicial_ml": 100, "meta_ml_oferta": 190,
                "incremento_diario_ml": 30, "data_inicio_evolucao": sv.hoje(),
                "progressao_autorizada": True, "refeicoes": ["colacao", "lanche"],
                "preparacoes": [
                    {"refeicao": "colacao", "dose": 100},
                    {"refeicao": "lanche", "dose": 120},
                ],
            }],
        }
        with self.assertRaises(sv.Erro):
            sv.norm(linha)

    def test_norm_preserva_dose_e_agua_por_refeicao(self):
        linha = {
            "nome": "Paciente Teste",
            "suplementos": [{
                "id_suplemento": 1, "nome": "Suplemento A", "ml_oferta": 60,
                "volume_inicial_ml": 60, "meta_ml_oferta": 60,
                "agua_ml": 35, "refeicoes": ["almoco", "jantar"],
                "preparacoes": [
                    {"refeicao": "almoco", "dose": 60, "agua_adicionada_ml": 20,
                     "agua_separada_ml": 10},
                    {"refeicao": "jantar", "dose": 80, "agua_adicionada_ml": 15,
                     "agua_separada_ml": 5}
                ]
            }]
        }
        normalizado = sv.norm(linha)
        suplemento = normalizado["suplementos"][0]
        self.assertEqual(suplemento["qtd_dia"], 140)
        self.assertEqual(suplemento["agua_ml"], 35)
        self.assertEqual(suplemento["agua_separada_ml"], 15)
        self.assertEqual([p["dose"] for p in suplemento["preparacoes"]], [60, 80])

    def test_linhas_mapa_preserva_total_diario_se_agua_por_preparo_esta_incompleta(self):
        suplementos = [
            {
                "id_suplemento": 1, "nome": "Água desconhecida",
                "agua_ml": 35, "agua_separada_ml": 12,
                "preparacoes": [
                    {"refeicao": "almoco", "dose": 50, "agua_adicionada_ml": 10,
                     "agua_separada_ml": 5},
                    {"refeicao": "jantar", "dose": 50, "agua_adicionada_ml": None,
                     "agua_separada_ml": None},
                ],
            },
            {
                "id_suplemento": 2, "nome": "Zero explícito",
                "agua_ml": 0, "agua_separada_ml": 0,
                "preparacoes": [
                    {"refeicao": "almoco", "dose": 50, "agua_adicionada_ml": 0,
                     "agua_separada_ml": 0},
                    {"refeicao": "jantar", "dose": 50, "agua_adicionada_ml": 0,
                     "agua_separada_ml": 0},
                ],
            },
        ]
        linha = {
            "id_leito": 1, "codigo": "A01", "id_paciente": None, "id_ocupacao": None,
            "ocupado": 1, "acompanhante": 0, "dieta": "", "nome": "Paciente sintético",
            "idade_anos": None, "idade_meses": None, "sexo": "", "diagnostico": "",
            "pref_sim": "", "pref_nao": "", "cor": "", "consistencia": "", "via": "",
            "dm": 0, "has": 0, "laxativa": 0, "constipante": 0, "drc": 0,
            "suplementos_json": json.dumps(suplementos), "visita_json": "{}",
            "data_base": "2026-12-15", "por_perfil": "admin", "atualizado_em": "2026-12-15 10:00:00",
            "por_nome": "admin",
        }

        class ConexaoFake:
            def execute(self, _sql, _parametros):
                return [linha]

        resultado = sv.linhas_mapa(ConexaoFake(), 1, "2026-12-15")
        itens = {item["nome"]: item for item in resultado[0]["suplementos"]}

        self.assertEqual(itens["Água desconhecida"]["agua_ml"], 35)
        self.assertEqual(itens["Água desconhecida"]["agua_separada_ml"], 12)
        self.assertIsNone(itens["Água desconhecida"]["preparacoes"][1]["agua_adicionada_ml"])
        self.assertIsNone(itens["Água desconhecida"]["preparacoes"][1]["agua_separada_ml"])
        self.assertEqual(itens["Zero explícito"]["agua_ml"], 0)
        self.assertEqual(itens["Zero explícito"]["agua_separada_ml"], 0)

    def test_copa_adiciona_suplemento_pendente_sem_presumir_agua_zero(self):
        with closing(sv.conectar(self.db)) as conexao:
            produto_id = 99001
            conexao.execute(
                """INSERT OR REPLACE INTO suplementos_catalogo
                   (id_suplemento, nome, modulo, emb_un, ativo)
                   VALUES (?, ?, ?, ?, 1)""",
                (produto_id, "Suplemento pendente teste", "Fórmula completa", "ml"),
            )
            usuario = dict(conexao.execute(
                "SELECT * FROM usuarios WHERE login='cop'"
            ).fetchone())
            setor = dict(conexao.execute(
                "SELECT * FROM setores WHERE id=1"
            ).fetchone())
            leito = conexao.execute(
                "SELECT id FROM leitos WHERE id_setor=1 ORDER BY codigo LIMIT 1"
            ).fetchone()
            resultado = sv.post_mapa(
                conexao, usuario, setor, sv.hoje(), [{
                    "id_leito": leito["id"],
                    "nome": "Paciente pendente",
                    "id_ocupacao": "offline:agua-pendente-teste",
                    "suplementos": [{
                        "id_suplemento": produto_id,
                        "nome": "Suplemento pendente teste",
                        "ml_oferta": 0,
                        "agua_ml": None,
                        "agua_separada_ml": None,
                        "refeicoes": [],
                        "pendente_configuracao": True,
                    }],
                }],
            )
            conexao.commit()
            self.assertEqual(resultado["ok"], 1)
            mapa = sv.linhas_mapa(conexao, setor["id"], sv.hoje())
            suplemento = next(
                item for linha in mapa for item in linha.get("suplementos", [])
                if item.get("id_suplemento") == produto_id
            )
            self.assertTrue(suplemento.get("pendente_configuracao"))
            self.assertIsNone(suplemento.get("agua_ml"))
            self.assertIsNone(suplemento.get("agua_separada_ml"))

    def test_norm_pendente_configuracao_nao_define_agua_zero(self):
        linha = {
            "nome": "Paciente Teste",
            "suplementos": [{
                "id_suplemento": 999, "nome": "Suplemento ainda não configurado",
                "ml_oferta": 0, "agua_ml": None, "agua_separada_ml": None,
                "refeicoes": [], "pendente_configuracao": True,
            }],
        }
        suplemento = sv.norm(linha, permitir_selecao=True)["suplementos"][0]
        self.assertTrue(suplemento["pendente_configuracao"])
        self.assertIsNone(suplemento["agua_ml"])
        self.assertIsNone(suplemento["agua_separada_ml"])

    def test_norm_preserva_agua_nao_informada_em_vez_de_zero(self):
        linha = {
            "nome": "Paciente Teste",
            "suplementos": [{
                "id_suplemento": 1, "nome": "Fórmula", "ml_oferta": 100,
                "refeicoes": ["almoco", "jantar"],
                "preparacoes": [
                    {"refeicao": "almoco", "dose": 50},
                    {"refeicao": "jantar", "dose": 50, "agua_adicionada_ml": None},
                ],
            }],
        }
        suplemento = sv.norm(linha)["suplementos"][0]
        self.assertIsNone(suplemento["agua_ml"])
        self.assertIsNone(suplemento["agua_separada_ml"])
        self.assertIsNone(suplemento["preparacoes"][0]["agua_adicionada_ml"])
        self.assertIsNone(suplemento["preparacoes"][0]["agua_separada_ml"])
        self.assertIsNone(suplemento["preparacoes"][1]["agua_adicionada_ml"])
        self.assertIsNone(suplemento["preparacoes"][1]["agua_separada_ml"])

    def test_norm_preserva_total_diario_existente_quando_preparacoes_tem_agua_ausente(self):
        linha = {
            "nome": "Paciente Teste",
            "suplementos": [{
                "id_suplemento": 1, "nome": "Fórmula", "ml_oferta": 100,
                "agua_ml": 35, "agua_separada_ml": 20,
                "refeicoes": ["almoco", "jantar"],
                "preparacoes": [
                    {"refeicao": "almoco", "dose": 50, "agua_adicionada_ml": 10,
                     "agua_separada_ml": 10},
                    {"refeicao": "jantar", "dose": 50},
                ],
            }],
        }
        suplemento = sv.norm(linha)["suplementos"][0]
        self.assertEqual(suplemento["agua_ml"], 35)
        self.assertEqual(suplemento["agua_separada_ml"], 20)
        self.assertEqual(suplemento["preparacoes"][0]["agua_adicionada_ml"], 10)
        self.assertIsNone(suplemento["preparacoes"][1]["agua_adicionada_ml"])
        self.assertIsNone(suplemento["preparacoes"][1]["agua_separada_ml"])

    def test_norm_preserva_zero_explicito_nas_aguas(self):
        linha = {
            "nome": "Paciente Teste",
            "suplementos": [{
                "id_suplemento": 1, "nome": "Fórmula", "ml_oferta": 100,
                "refeicoes": ["almoco", "jantar"],
                "preparacoes": [
                    {"refeicao": "almoco", "dose": 50, "agua_adicionada_ml": 0,
                     "agua_separada_ml": 0},
                    {"refeicao": "jantar", "dose": 50, "agua_adicionada_ml": 0,
                     "agua_separada_ml": 0},
                ],
            }],
        }
        suplemento = sv.norm(linha)["suplementos"][0]
        self.assertEqual(suplemento["agua_ml"], 0)
        self.assertEqual(suplemento["agua_separada_ml"], 0)
        self.assertEqual(
            [p["agua_adicionada_ml"] for p in suplemento["preparacoes"]],
            [0, 0],
        )
        self.assertEqual(
            [p["agua_separada_ml"] for p in suplemento["preparacoes"]],
            [0, 0],
        )

    def test_contas_copa_veem_todos_os_setores_e_nutricionista_respeita_setor(self):
        # O banco preparado pode conter setores institucionais além dos dois
        # criados especificamente por este teste. A Copa deve ver todos eles.
        codigo_admin, setores_admin = self.chamar(self.adm, "GET", "/api/setores")
        self.assertEqual(codigo_admin, 200, setores_admin)
        ids_esperados = {int(item["id"]) for item in setores_admin["setores"]}
        self.assertTrue({1, 2}.issubset(ids_esperados))

        for login in ("cop", "cop2"):
            codigo, resposta = self.chamar(self.t[login], "GET", "/api/setores")
            self.assertEqual(codigo, 200, resposta)
            self.assertEqual({int(item["id"]) for item in resposta["setores"]}, ids_esperados)
            codigo_mapa, mapa = self.chamar(
                self.t[login], "GET", "/api/mapa?setor=2"
            )
            self.assertEqual(codigo_mapa, 200, mapa)
            self.assertEqual(int(mapa["setor"]["id"]), 2)
            # A conta da Copa consegue consultar leitos de outros setores mesmo
            # quando foi criada com id_setor apontando para o setor 1 ou 2.
            self.assertIn("B1", [linha["codigo"] for linha in mapa["linhas"]])

        for login, id_setor in (("nut", 1), ("nut2", 2)):
            codigo, resposta = self.chamar(self.t[login], "GET", "/api/setores")
            self.assertEqual(codigo, 200, resposta)
            self.assertEqual({int(item["id"]) for item in resposta["setores"]}, {id_setor})

    def test_mapa_da_copa_exibe_todos_os_setores_juntos_e_salva_cada_um_separadamente(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("if(S.u?.perfil==='copa'||S.u?.perfil==='admin')", html)
        self.assertIn("const setores=[...(S.setores||[])]", html)
        self.assertIn("Mapa de todos os setores", html)
        self.assertIn("setores.slice(i,i+4)", html)
        self.assertIn("api('/api/mapa?setor='+encodeURIComponent(setor.id)", html)
        self.assertIn("id=\"mapa-setor-'+setor.id+'\"", html)
        self.assertIn("linhas.map(l=>leito(l,mapa.pendentes,mapa.propostas)).join('')", html)
        self.assertIn("Salvar alterações deste setor", html)
        self.assertIn("const coleta=(raiz=document)", html)
        self.assertIn("const salvarMapaSetor=tenta(async setor=>", html)
        self.assertIn("const linhas=coleta(raiz)", html)
        self.assertIn("Leitos dos demais setores não foram alterados.", html)

    # ------------------------------------------------------------------ testes
    def test_cozinha_registra_producao_por_preparacao_e_cuba_sem_alterar_estoque(self):
        dia = "2026-11-27"
        snapshot = {"esquema": 1, "data": dia, "refeicao": "almoco",
                    "preparacoes": [{"id_preparacao_dia": 440, "nome": "Arroz",
                                     "categoria": "acompanhamento", "porcoes_previstas": 80}]}
        c = sv.conectar(self.db)
        try:
            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_publicacoes (
                data TEXT NOT NULL, refeicao TEXT NOT NULL, snapshot_json TEXT NOT NULL,
                publicado_em TEXT NOT NULL, PRIMARY KEY(data,refeicao))""")
            c.execute("INSERT OR REPLACE INTO menu_dia_publicacoes VALUES(?,?,?,?)",
                      (dia, "almoco", json.dumps(snapshot), "2026-11-27T08:00:00-03:00"))
            # Simula banco legado com tabela de produção já existente, ainda sem coluna de versão.
            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_producao (
                id_registro INTEGER PRIMARY KEY AUTOINCREMENT,
                data TEXT NOT NULL, refeicao TEXT NOT NULL, id_preparacao_dia INTEGER NOT NULL,
                nome_preparacao_snapshot TEXT NOT NULL, categoria_snapshot TEXT,
                porcoes_planejadas REAL, porcoes_produzidas REAL,
                porcoes_faltantes REAL NOT NULL DEFAULT 0,
                faltou_preparacao INTEGER NOT NULL DEFAULT 0,
                peso_por_porcao_g REAL, observacao TEXT, usuario TEXT NOT NULL,
                criado_em TEXT NOT NULL, atualizado_em TEXT NOT NULL,
                UNIQUE(data,refeicao,id_preparacao_dia))""")
            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_producao_cubas (
                id_cuba INTEGER PRIMARY KEY AUTOINCREMENT, id_registro INTEGER NOT NULL,
                identificacao TEXT NOT NULL, peso_sobra_kg REAL NOT NULL DEFAULT 0,
                peso_desperdicio_kg REAL NOT NULL DEFAULT 0, observacao TEXT, ordem INTEGER NOT NULL DEFAULT 0)""")
            c.commit()
        finally:
            c.close()
        antes = self.qtd("cozinha", dia)
        corpo = {"data": dia, "refeicao": "almoco", "id_preparacao_dia": 440,
                 "porcoes_produzidas": 76, "porcoes_faltantes": 4,
                 "peso_por_porcao_g": 150, "observacao": "Reposição parcial",
                 "cubas": [{"identificacao": "Cuba 1", "peso_sobra_kg": 0.4,
                            "peso_desperdicio_kg": 0.1}]}
        cod, salvo = self.chamar(self.t["coz"], "POST", "/api/menu-dia/producao", corpo)
        self.assertEqual(cod, 200, salvo)
        self.assertEqual(salvo["versao_publicacao"], 1)
        cod, consulta = self.chamar(self.t["coz"], "GET", "/api/menu-dia/producao?data=" + dia)
        self.assertEqual(cod, 200, consulta)
        self.assertEqual(len(consulta["registros"]), 1)
        self.assertEqual(consulta["registros"][0]["porcoes_faltantes"], 4)
        self.assertEqual(consulta["registros"][0]["versao_publicacao"], 1)
        self.assertEqual(consulta["registros"][0]["cubas"][0]["identificacao"], "Cuba 1")
        # Uma nova publicação muda a versão associada à próxima conferência de produção.
        snapshot["versao"] = 2
        c = sv.conectar(self.db)
        try:
            c.execute("UPDATE menu_dia_publicacoes SET snapshot_json=? WHERE data=? AND refeicao=?",
                      (json.dumps(snapshot), dia, "almoco"))
            c.commit()
        finally:
            c.close()
        cod, nova_versao = self.chamar(self.t["coz"], "POST", "/api/menu-dia/producao", corpo)
        self.assertEqual(cod, 200, nova_versao)
        self.assertEqual(nova_versao["versao_publicacao"], 2)
        consulta = self.chamar(self.t["coz"], "GET", "/api/menu-dia/producao?data=" + dia)[1]
        self.assertEqual(consulta["registros"][0]["versao_publicacao"], 2)
        c = sv.conectar(self.db)
        try:
            historico = c.execute(
                "SELECT versao_publicacao,dados_json,cubas_json FROM menu_dia_producao_historico "
                "WHERE data=? AND refeicao=? ORDER BY versao_publicacao", (dia, "almoco")).fetchall()
            self.assertEqual([x["versao_publicacao"] for x in historico], [1])
            self.assertEqual(json.loads(historico[0]["dados_json"])["porcoes_produzidas"], 76)
            self.assertEqual(json.loads(historico[0]["cubas_json"])[0]["identificacao"], "Cuba 1")
        finally:
            c.close()
        atualizado = {**corpo, "porcoes_produzidas": 78, "porcoes_faltantes": 2,
                      "cubas": [{"identificacao": "Cuba 2", "peso_sobra_kg": 0.2,
                                 "peso_desperdicio_kg": 0.05}]}
        cod, resposta = self.chamar(self.t["coz"], "POST", "/api/menu-dia/producao", atualizado)
        self.assertEqual(cod, 200, resposta)
        self.assertTrue(resposta["atualizado"])
        consulta = self.chamar(self.t["coz"], "GET", "/api/menu-dia/producao?data=" + dia)[1]
        self.assertEqual(len(consulta["registros"]), 1)
        self.assertEqual(consulta["registros"][0]["porcoes_produzidas"], 78)
        self.assertEqual(consulta["registros"][0]["cubas"][0]["identificacao"], "Cuba 2")
        self.assertEqual(self.qtd("cozinha", dia), antes)
        self.assertEqual(self.chamar(self.t["cop"], "POST", "/api/menu-dia/producao", corpo)[0], 403)
        self.assertEqual(self.chamar(self.t["alm"], "GET", "/api/menu-dia/producao?data=" + dia)[0], 403)

    def test_registro_mobile_rejeita_preparacao_que_nao_esta_publicada(self):
        dia = "2026-11-27"
        corpo = {"data": dia, "refeicao": "almoco", "id_preparacao_dia": 999,
                 "porcoes_produzidas": 1, "porcoes_faltantes": 0}
        self.assertEqual(self.chamar(self.t["coz"], "POST", "/api/menu-dia/producao", corpo)[0], 404)

    def test_menu_mobile_exibe_formulario_de_producao_apenas_a_perfis_autorizados(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("Produção registrada para a versão", html)
        self.assertIn("registroVersaoAnterior", html)
        self.assertIn("salvarProducaoMobile", html)
        self.assertIn("adicionarCubaMobile", html)
        self.assertIn("Porções produzidas", html)
        self.assertIn("Porções faltantes", html)
        self.assertIn("Sobras e desperdício por cuba (kg)", html)
        self.assertIn("estoque_cozinha'].includes(S.u.perfil)", html)

    def test_mobile_atualiza_caracteristicas_intestinais_sem_apagar_marcacoes_manuais(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("function marcaCaracteristicaAutomatica(card,chave,necessaria)", html)
        self.assertIn("campo.dataset.auto==='1'&&campo.dataset.manual!=='1'", html)
        self.assertIn("function marcaCaracteristicaManual(campo)", html)
        self.assertIn("class=v-fi-freq", html)
        self.assertIn("class=v-fi-dias", html)
        self.assertIn("if(estado!=='P')", html)
        self.assertIn("if(estado!=='A'&&campoDias)", html)
        self.assertIn("visita.dataset[chave]=''", html)
        self.assertIn("atualizaResumoSuplementacao(card);", html)

    def test_mobile_atualiza_caracteristicas_intestinais_sem_apagar_marcacoes_manuais(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("function marcaCaracteristicaAutomatica(card,chave,necessaria)", html)
        self.assertIn("campo.dataset.auto==='1'&&campo.dataset.manual!=='1'", html)
        self.assertIn("function marcaCaracteristicaManual(campo)", html)
        self.assertIn("const marcadoAutomaticamente=!!l[k]&&autoAtivo", html)
        self.assertIn("class=v-fi-freq", html)
        self.assertIn("class=v-fi-dias", html)
        self.assertIn("if(estado!=='P')", html)
        self.assertIn("if(estado!=='A'&&campoDias)", html)
        self.assertIn("visita.dataset[chave]=''", html)
        self.assertIn("atualizaResumoSuplementacao(card);", html)

    def test_mobile_restringe_aporte_e_adequacao_ao_administrador_e_remove_metas_editaveis(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("${ehAdminMobile()?'<div class=\"mini sp-aporte\"></div>':''}", html)
        self.assertIn("if(aporte&&ehAdminMobile())", html)
        self.assertIn("function atualizaResumoSuplementacao(card)", html)
        self.assertIn("class=v-meta-kcal type=number", html)
        self.assertIn("class=v-meta-ptn type=number", html)
        self.assertIn("class=v-meta-hidrica", html)
        self.assertIn("class=v-meta-fibras type=number", html)
        self.assertIn("meta_proteina_g_kg:meta('metaPtnKg')", html)
        self.assertIn("function atualizaFuncaoIntestinal(el)", html)
        self.assertLess(html.index("<h4>Função intestinal</h4>"),
                        html.index("<h4>Escala de aceitação alimentar</h4>"))
        self.assertIn("class=v-fi-diarreica", html)
        self.assertIn('class="mini v-metas-estimadas"', html)
        self.assertIn('class="mini v-sup-totais"', html)
        self.assertIn('class="mini nrs-status"', html)

    def test_menu_dia_publicado_disponivel_aos_perfis_operacionais_e_bloqueado_ao_almox(self):
        dia = "2026-11-26"
        snapshot = {"esquema": 1, "data": dia, "refeicao": "almoco",
                    "preparacoes": [{"nome": "Arroz", "categoria": "acompanhamento",
                                     "ficha": {"ingredientes": [{"nome": "Arroz", "qtd_per_capita": 50,
                                                                  "unidade": "g"}]}}]}
        c = sv.conectar(self.db)
        try:
            c.execute("""CREATE TABLE IF NOT EXISTS menu_dia_publicacoes (
                data TEXT NOT NULL, refeicao TEXT NOT NULL, snapshot_json TEXT NOT NULL,
                publicado_em TEXT NOT NULL, PRIMARY KEY(data,refeicao))""")
            c.execute("INSERT OR REPLACE INTO menu_dia_publicacoes VALUES(?,?,?,?)",
                      (dia, "almoco", json.dumps(snapshot, ensure_ascii=False), "2026-11-26T12:00:00-03:00"))
            c.commit()
        finally:
            c.close()

        for perfil in ("admin", "nut", "cop", "coz"):
            cod, resposta = self.chamar(self.adm if perfil == "admin" else self.t[perfil],
                                        "GET", "/api/menu-dia?data=" + dia)
            self.assertEqual(cod, 200, resposta)
            self.assertTrue(resposta["publicado"])
            self.assertEqual(resposta["refeicoes"][0]["snapshot"]["preparacoes"][0]["ficha"]
                             ["ingredientes"][0]["nome"], "Arroz")

        cod, resposta = self.chamar(self.t["alm"], "GET", "/api/menu-dia?data=" + dia)
        self.assertEqual(cod, 403, resposta)

    def test_admin_inicial_usa_credencial_solicitada(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco = str(Path(pasta) / "mobile.db")
            senha = sv.preparar_banco(banco)
            self.assertEqual(senha, "123456789")
            c = sv.conectar(banco)
            try:
                self.assertEqual(c.execute("SELECT login FROM usuarios WHERE perfil='admin'").fetchone()["login"], "admin")
                self.assertEqual(sv.login(c, "127.0.0.1", {"login": "admin", "senha": "123456789"})["usuario"]["perfil"], "admin")
            finally:
                c.close()
            # Simula banco legado: administrador existia com senha aleatória, mas sem marcador da migração.
            c = sv.conectar(banco)
            try:
                uid = c.execute("SELECT id FROM usuarios WHERE login='admin'").fetchone()["id"]
                c.execute("DELETE FROM sistema_config WHERE chave='senha_admin_inicial_aplicada'")
                sv.definir_senha(c, uid, "senha-legada-aleatoria")
                c.commit()
            finally:
                c.close()
            self.assertEqual(sv.preparar_banco(banco), "123456789")
            c = sv.conectar(banco)
            try:
                self.assertEqual(sv.login(c, "127.0.0.1", {"login": "admin", "senha": "123456789"})["usuario"]["perfil"], "admin")
                uid = c.execute("SELECT id FROM usuarios WHERE login='admin'").fetchone()["id"]
                sv.definir_senha(c, uid, "senha-personalizada")
                c.commit()
            finally:
                c.close()
            self.assertIsNone(sv.preparar_banco(banco))
            c = sv.conectar(banco)
            try:
                self.assertEqual(sv.login(c, "127.0.0.1", {"login": "admin", "senha": "senha-personalizada"})["usuario"]["perfil"], "admin")
            finally:
                c.close()
            senha_redefinida = sv.preparar_banco(banco, redefinir=True)
            self.assertTrue(senha_redefinida)
            self.assertNotEqual(senha_redefinida, "123456789")

    def test_copa_pode_consultar_e_gravar_no_mapa_compartilhado_de_outro_setor(self):
        cod, dados = self.chamar(self.t["cop"], "GET", "/api/mapa?setor=2")
        self.assertEqual(cod, 200, dados)
        self.assertEqual(dados["setor"]["id"], 2)
        cod, resultado = self.chamar(self.t["cop"], "POST", "/api/mapa",
                                     {"setor": 2, "linhas": [{"id_leito": 7, "nome": "Paciente compartilhado"}]})
        self.assertEqual(cod, 200, resultado)
        leitura = self.chamar(self.t["cop2"], "GET", "/api/mapa?setor=2")[1]
        linha = next(x for x in leitura["linhas"] if x["id_leito"] == 7)
        self.assertEqual(linha["nome"], "Paciente compartilhado")
        self.assertEqual(linha["por_nome"], "cop")


    def test_copa_cadastra_paciente_novo_em_leito_vazio_com_dados_operacionais(self):
        sid, lid = self._criar_leito_visita_teste("Cadastro inicial da Copa")
        dia = sv.hoje()
        payload = {
            "setor": sid,
            "data": dia,
            "linhas": [{
                "id_leito": lid,
                "nome": "Paciente novo informado pela Copa",
                "idade_anos": 48,
                "idade_meses": 2,
                "acompanhante": True,
                "via": "Oral",
                "consistencia": "Pastosa",
                "dm": 1,
                "pref_sim": "Aceita mamão",
                "pref_nao": "Não oferecer leite",
                "visita": {
                    "alergias_intolerancias": "Alergia relatada a leite",
                    "itu": True,
                },
            }],
        }
        codigo, resposta = self.chamar(
            self.t["cop"], "POST", "/api/mapa", payload
        )
        self.assertEqual(codigo, 200, resposta)

        leitura = self.chamar(
            self.adm, "GET",
            "/api/mapa?setor=%s&data=%s" % (sid, dia),
        )[1]
        linha = next(item for item in leitura["linhas"] if item["id_leito"] == lid)
        self.assertEqual(linha["nome"], "Paciente novo informado pela Copa")
        self.assertEqual((linha["idade_anos"], linha["idade_meses"]), (48, 2))
        self.assertEqual(linha["acompanhante"], 1)
        self.assertEqual((linha["via"], linha["consistencia"]), ("Oral", "Pastosa"))
        self.assertEqual(linha["dm"], 1)
        self.assertEqual(linha["pref_sim"], "Aceita mamão")
        self.assertEqual(linha["pref_nao"], "Não oferecer leite")
        self.assertEqual(linha["visita"]["alergias_intolerancias"], "Alergia relatada a leite")
        self.assertTrue(linha["visita"]["itu"])
        self.assertEqual(linha["sexo"], "")
        self.assertEqual(linha["cor"], "")
        self.assertEqual(linha["diagnostico"], "")

    def test_download_apk_disponibiliza_arquivo_do_bundle_com_nome_correto(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            destino = raiz / "apk" / "saida" / "NutriLab-Mobile.apk"
            destino.parent.mkdir(parents=True)
            conteudo = b"APK-DE-TESTE-SINTETICO"
            destino.write_bytes(conteudo)
            with mock.patch.object(sv, "AQUI", raiz):
                with urllib.request.urlopen(self.base + "/download/NutriLab-Mobile.apk") as resposta:
                    self.assertEqual(resposta.status, 200)
                    self.assertEqual(resposta.headers.get_content_type(), "application/vnd.android.package-archive")
                    self.assertIn('filename="NutriLab-Mobile.apk"', resposta.headers.get("Content-Disposition", ""))
                    self.assertEqual(resposta.read(), conteudo)

    def test_login_invalido(self):
        self.assertEqual(self.chamar(None, "POST", "/api/login", {"login": "admin", "senha": "errada"})[0], 401)

    def test_orientacoes_disponiveis_para_perfis_e_editaveis_so_pelo_admin(self):
        tokens = [self.adm, *self.t.values()]
        por_token = {}
        for nome, tok in [("admin", self.adm), *self.t.items()]:
            cod, j = self.chamar(tok, "GET", "/api/orientacoes")
            self.assertEqual(cod, 200)
            por_token[nome] = {x["slug"] for x in j["orientacoes"]}
        basicas_copa = {"diluicao", "intestino", "potassio", "diabetes"}
        self.assertTrue(por_token["admin"] >= basicas_copa)
        self.assertTrue(por_token["cop"] >= basicas_copa)
        self.assertTrue(por_token["nut"] >= basicas_copa)
        self.assertFalse(por_token["alm"] & basicas_copa)
        self.assertFalse(por_token["coz"] & basicas_copa)
        linhas = self.chamar(self.adm, "GET", "/api/orientacoes")[1]["orientacoes"]
        dil = next(x for x in linhas if x["slug"] == "diluicao")
        self.assertEqual(self.chamar(self.t["cop"], "POST", "/api/admin/orientacoes",
                                     {"id": dil["id"], "titulo": "Não autorizado", "texto": "x"})[0], 403)
        self.assertEqual(self.chamar(self.adm, "POST", "/api/admin/orientacoes",
                                     {"id": dil["id"], "titulo": "Preparo revisado", "texto": "Texto revisado"})[0], 200)
        self.assertEqual(self.chamar(self.adm, "POST", "/api/admin/orientacoes",
                                     {"titulo": "Aviso local", "texto": "Conteúdo adicional"})[0], 200)
        atual = self.chamar(self.t["cop"], "GET", "/api/orientacoes")[1]["orientacoes"]
        self.assertTrue(any(x["titulo"] == "Preparo revisado" for x in atual))
        self.assertTrue(any(x["titulo"] == "Aviso local" for x in atual))

    def test_orientacao_diluicao_traz_imagens_locais_e_textos_revisados(self):
        orientacoes = self.chamar(self.adm, "GET", "/api/orientacoes")[1]["orientacoes"]
        por_slug = {item["slug"]: item for item in orientacoes}
        diluicao = por_slug["diluicao"]
        self.assertEqual(diluicao["blocos"][0]["tipo"], "texto")
        imagens = [item for item in diluicao["blocos"] if item.get("tipo") == "imagem"]
        arquivos = [item["arquivo"] for item in imagens if item.get("arquivo")]
        self.assertEqual(arquivos, list(sv.ORIENTACAO_ASSETS))
        self.assertTrue(all(item.get("arquivo") or item.get("data") for item in imagens))
        for arquivo in arquivos:
            with urllib.request.urlopen(self.base + "/static/" + arquivo) as resposta:
                self.assertEqual(resposta.status, 200)
                self.assertIn("image/png", resposta.headers.get("Content-Type", ""))
                self.assertEqual(resposta.read(8), bytes((137, 80, 78, 71, 13, 10, 26, 10)))

        for slug in ("intestino", "diabetes"):
            texto = por_slug[slug]["texto"]
            self.assertNotIn("\\n", texto)  # não exibir a sequência literal barra+n
            self.assertNotIn("\ufffd", texto)
            self.assertNotIn("Ã", texto)
            self.assertNotIn("Â", texto)
            self.assertNotIn("â€", texto)
            self.assertIn("\n", texto)

    def test_editor_de_orientacao_aceita_somente_arquivos_locais_permitidos(self):
        arquivo = "orientacoes/etapa-1-agua.png"
        codigo, criado = self.chamar(self.adm, "POST", "/api/admin/orientacoes", {
            "titulo": "Ilustração local de preparo",
            "texto": "",
            "setores": ["cozinha"],
            "blocos": [
                {"tipo": "texto", "texto": "Confira a quantidade prescrita."},
                {"tipo": "imagem", "arquivo": arquivo, "mime": "image/png",
                 "legenda": "Medir o líquido"},
            ],
        })
        self.assertEqual(codigo, 200, criado)
        orientacoes = self.chamar(self.t["coz"], "GET", "/api/orientacoes")[1]["orientacoes"]
        salvo = next(item for item in orientacoes if item["id"] == criado["id"])
        self.assertEqual(salvo["blocos"][1]["arquivo"], arquivo)
        self.assertEqual(salvo["blocos"][1]["legenda"], "Medir o líquido")
        codigo, erro = self.chamar(self.adm, "POST", "/api/admin/orientacoes", {
            "titulo": "Caminho inválido",
            "texto": "",
            "setores": ["cozinha"],
            "blocos": [
                {"tipo": "imagem", "arquivo": "../fora-do-pacote.png", "mime": "image/png"},
            ],
        })
        self.assertEqual(codigo, 400)
        self.assertIn("catálogo", erro["erro"].lower())

    def test_orientacoes_novas_filtradas_por_setor_e_imagem_admin(self):
        codigo, criado = self.chamar(self.adm, "POST", "/api/admin/orientacoes", {
            "titulo": "Higienização da copa - teste", "texto": "Orientação exclusiva da copa.",
            "setores": ["copa"]})
        self.assertEqual(codigo, 200, criado)
        copa = self.chamar(self.t["cop"], "GET", "/api/orientacoes")[1]["orientacoes"]
        almox = self.chamar(self.t["alm"], "GET", "/api/orientacoes")[1]["orientacoes"]
        cozinha = self.chamar(self.t["coz"], "GET", "/api/orientacoes")[1]["orientacoes"]
        self.assertTrue(any(o["titulo"] == "Higienização da copa - teste" for o in copa))
        self.assertFalse(any(o["titulo"] == "Higienização da copa - teste" for o in almox))
        self.assertFalse(any(o["titulo"] == "Higienização da copa - teste" for o in cozinha))
        nova = next(o for o in copa if o["titulo"] == "Higienização da copa - teste")
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/pZ8AAAAASUVORK5CYII="
        self.assertEqual(self.chamar(self.t["cop"], "POST", "/api/admin/orientacoes/imagem",
                                     {"id": nova["id"], "tipo": "image/png", "imagem_data": png})[0], 403)
        self.assertEqual(self.chamar(self.adm, "POST", "/api/admin/orientacoes/imagem",
                                     {"id": nova["id"], "tipo": "image/png", "imagem_data": png})[0], 200)
        atualizada = next(o for o in self.chamar(self.t["cop"], "GET", "/api/orientacoes")[1]["orientacoes"]
                          if o["id"] == nova["id"])
        self.assertEqual((atualizada["imagem_tipo"], atualizada["imagem_data"]), ("image/png", png))
        self.assertEqual(atualizada["setores"], ["copa"])
        self.assertEqual(self.chamar(self.adm, "POST", "/api/admin/orientacoes", {
            "titulo": "Sem setor", "texto": "Não deve ser salvo.", "setores": []})[0], 400)

    def test_orientacoes_multiblocos_texto_imagem_e_ordem_sao_persistidas(self):
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/pZ8AAAAASUVORK5CYII="
        codigo, criado = self.chamar(self.adm, "POST", "/api/admin/orientacoes", {
            "titulo": "Sequência de preparo da cozinha", "texto": "",
            "setores": ["cozinha"],
            "blocos": [
                {"tipo": "texto", "texto": "Primeira instrução"},
                {"tipo": "imagem", "mime": "image/png", "data": png, "legenda": "Referência visual"},
                {"tipo": "texto", "texto": "Conferência final"},
            ]})
        self.assertEqual(codigo, 200, criado)
        cozinha = self.chamar(self.t["coz"], "GET", "/api/orientacoes")[1]["orientacoes"]
        almox = self.chamar(self.t["alm"], "GET", "/api/orientacoes")[1]["orientacoes"]
        orientacao = next(x for x in cozinha if x["id"] == criado["id"])
        self.assertFalse(any(x["id"] == criado["id"] for x in almox))
        self.assertEqual([x["tipo"] for x in orientacao["blocos"]], ["texto", "imagem", "texto"])
        self.assertEqual(orientacao["blocos"][1]["data"], png)
        self.assertEqual(orientacao["blocos"][1]["legenda"], "Referência visual")
        codigo, _ = self.chamar(self.adm, "POST", "/api/admin/orientacoes", {
            "id": criado["id"], "titulo": "Sequência revisada", "texto": "",
            "setores": ["cozinha"],
            "blocos": [{"tipo": "texto", "texto": "Etapa final"}, {"tipo": "texto", "texto": "Etapa inicial"}]})
        self.assertEqual(codigo, 200)
        revisada = next(x for x in self.chamar(self.t["coz"], "GET", "/api/orientacoes")[1]["orientacoes"]
                        if x["id"] == criado["id"])
        self.assertEqual([x["texto"] for x in revisada["blocos"]], ["Etapa final", "Etapa inicial"])

    def test_estoques_mobile_sao_independentes_e_identificados_por_setor(self):
        codigo, item = self.chamar(self.adm, "POST", "/api/admin/itens", {
            "nome": "Item Estoque Independente", "unidade": "un"})
        self.assertEqual(codigo, 200, item)
        iid = item["id"]
        dia = sv.hoje()
        self.assertEqual(self.chamar(self.t["alm"], "POST", "/api/estoque/reposicao", {
            "estoque": "almox", "id_item": iid, "qtd": 100, "origem": "externo"})[0], 200)
        self.assertEqual(self.chamar(self.t["coz"], "POST", "/api/estoque/reposicao", {
            "estoque": "cozinha", "id_item": iid, "qtd": 20, "origem": "almox"})[0], 200)
        self.assertEqual(self.chamar(self.t["cop"], "POST", "/api/estoque/reposicao", {
            "estoque": "copa", "id_item": iid, "qtd": 5, "origem": "cozinha"})[0], 200)
        saldos = {}
        for estoque in ("almox", "cozinha", "copa"):
            cod, resposta = self.chamar(self.adm, "GET", "/api/estoque?estoque=" + estoque + "&data=" + dia)
            self.assertEqual(cod, 200, resposta)
            saldos[estoque] = next(x["qtd"] for x in resposta["linhas"] if x["id_item"] == iid)
        self.assertEqual(saldos, {"almox": 80, "cozinha": 15, "copa": 5})
        self.assertEqual(self.chamar(self.t["alm"], "GET", "/api/estoque?estoque=cozinha&data=" + dia)[1]["estoque"], "almox")

    def test_copa_cozinha_nutricao_e_almox_operam_o_estoque_proprio_sem_vazar_custos(self):
        codigo, item = self.chamar(self.adm, "POST", "/api/admin/itens", {
            "nome": "Item Privacidade por Perfil", "unidade": "un", "preco_unitario": 12.75
        })
        self.assertEqual(codigo, 200, item)
        iid = item["id"]

        # Abastecimento em cadeia: Almoxarifado -> Cozinha -> Copa.
        movimentos_entrada = (
            (self.t["alm"], "almox", 30, "externo"),
            (self.t["coz"], "cozinha", 10, "almox"),
            (self.t["cop"], "copa", 5, "cozinha"),
        )
        for token, estoque, quantidade, origem in movimentos_entrada:
            codigo, resposta = self.chamar(token, "POST", "/api/estoque/reposicao", {
                "estoque": estoque, "id_item": iid, "qtd": quantidade, "origem": origem,
            })
            self.assertEqual(codigo, 200, resposta)

        perfis = (
            (self.t["nut"], "almox"),
            (self.t["alm"], "almox"),
            (self.t["coz"], "cozinha"),
            (self.t["cop"], "copa"),
        )
        for token, estoque_esperado in perfis:
            codigo, saldo = self.chamar(token, "GET", "/api/estoque")
            self.assertEqual(codigo, 200, saldo)
            self.assertEqual(saldo["estoque"], estoque_esperado)
            linha = next(x for x in saldo["linhas"] if x["id_item"] == iid)
            self.assertGreaterEqual(linha["qtd"], 0)
            self.assertNotIn("preco_unitario", linha)

            codigo, catalogo = self.chamar(token, "GET", "/api/itens")
            self.assertEqual(codigo, 200, catalogo)
            item_catalogo = next(x for x in catalogo["itens"] if x["id"] == iid)
            if estoque_esperado in ("copa", "cozinha"):
                self.assertNotIn("preco_unitario", item_catalogo)
            else:
                self.assertEqual(item_catalogo["preco_unitario"], 12.75)

        # Cada perfil pode dar saída somente no estoque que estoque_alvo() associa à conta.
        for token, estoque, quantidade in (
            (self.t["cop"], "copa", 1),
            (self.t["coz"], "cozinha", 1),
            (self.t["alm"], "almox", 1),
            (self.t["nut"], "almox", 1),
        ):
            codigo, resposta = self.chamar(token, "POST", "/api/estoque/saida", {
                "estoque": estoque, "id_item": iid, "qtd": quantidade,
                "observacao": "Teste de saída por perfil",
            })
            self.assertEqual(codigo, 200, resposta)

        # O catálogo pode ser mantido por Nutrição e Almoxarifado; setores operacionais não o alteram.
        for rotulo, token in (("Nutrição", self.t["nut"]), ("Almoxarifado", self.t["alm"])):
            codigo, resposta = self.chamar(token, "POST", "/api/estoque/itens", {
                "nome": "Item cadastrado por " + rotulo,
                "unidade": "un",
            })
            self.assertEqual(codigo, 200, resposta)
        for rotulo, token in (("Copa", self.t["cop"]), ("Cozinha", self.t["coz"])):
            codigo, _ = self.chamar(token, "POST", "/api/estoque/itens", {
                "nome": "Item não autorizado " + rotulo, "unidade": "un",
            })
            self.assertEqual(codigo, 403)

        # Informar outro estoque não permite que uma conta operacional o consulte ou altere.
        codigo, resposta = self.chamar(self.t["cop"], "GET", "/api/estoque?estoque=almox")
        self.assertEqual(codigo, 200, resposta)
        self.assertEqual(resposta["estoque"], "copa")
        codigo, resposta = self.chamar(self.t["coz"], "POST", "/api/estoque/saida", {
            "estoque": "almox", "id_item": iid, "qtd": 1,
        })
        self.assertEqual(codigo, 200, resposta)
        self.assertEqual(resposta["saldo"], 3)

    def test_administrador_abre_estoque_central_e_perfis_abrem_estoque_proprio(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("const estoquePadraoPerfil={copa:'copa',estoque_cozinha:'cozinha',estoque_almox:'almox'}", html)
        self.assertIn("estoque','Estoque do Almoxarifado", html)
        self.assertIn("estoque_almox:[['estoque','Estoque']", html)
        self.assertIn("estoque_cozinha:[['menu','Menu do Dia'],['estoque','Estoque']", html)

    def test_orientacoes_legadas_sao_limitadas_a_copa_sem_apagar_setores_personalizados(self):
        slugs = [x[0] for x in sv.ORIENTACOES_INICIAIS]
        with closing(sv.conectar(self.db)) as c:
            c.execute("UPDATE orientacoes SET setores_json=?, atualizado_por=1 WHERE slug=?",
                      (json.dumps(["copa", "almox", "cozinha"]), slugs[0]))
            c.execute("UPDATE orientacoes SET setores_json=?, atualizado_por=1 WHERE slug=?",
                      (json.dumps(["almox"]), slugs[1]))
            sv.migrar(c)
            c.commit()
            copa = json.loads(c.execute("SELECT setores_json FROM orientacoes WHERE slug=?", (slugs[0],)).fetchone()[0])
            almox = json.loads(c.execute("SELECT setores_json FROM orientacoes WHERE slug=?", (slugs[1],)).fetchone()[0])
        self.assertEqual(copa, ["copa"])
        self.assertEqual(almox, ["almox"])

    def test_mobile_exibe_origem_antropometrica_referida_e_aferida(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("'>Referida</option>", html)
        self.assertIn("'>Aferida</option>", html)
        self.assertIn("Estimativa automática", html)
        self.assertNotIn("Aferida/real", html)

    def test_orientacoes_mobile_tem_editor_multiblocos_e_estoque_por_setor(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        for trecho in ("Nova orientação", "Editar orientação", "function carregarImagemBloco",
                       "function moverBlocoOrientacao", "Salvar orientação",
                       "Estoque selecionado:", "Destino:"):
            self.assertIn(trecho, html)

    def test_arquivos_ilustrativos_e_creditos_mobile(self):
        for caminho, tipo in (("/static/diluicao.svg", "image/svg+xml"),
                              ("/static/frutas.svg", "image/svg+xml")):
            with urllib.request.urlopen(self.base + caminho) as r:
                self.assertEqual(r.status, 200)
                self.assertIn(tipo, r.headers.get("Content-Type", ""))
                self.assertIn(b"<svg", r.read(300))
        for caminho in ("/static/orientacoes/etapa-1-agua.png",
                        "/static/orientacoes/etapa-2-adicionar-suplemento.png",
                        "/static/orientacoes/etapa-3-misturar.png"):
            with urllib.request.urlopen(self.base + caminho) as r:
                self.assertEqual(r.status, 200)
                self.assertIn("image/png", r.headers.get("Content-Type", ""))
                self.assertTrue(r.read(8) == bytes((137, 80, 78, 71, 13, 10, 26, 10)))
        pagina = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('src="/static/diluicao.svg"', pagina)
        self.assertIn("b.arquivo?'/static/'+esc(b.arquivo)", pagina)
        self.assertIn("prepararCacheOffline", pagina)
        self.assertIn(".passos-preparo{display:grid;grid-template-columns:minmax(0,1fr)", pagina)
        self.assertIn("@media(min-width:650px){.passos-preparo{grid-template-columns:repeat(3", pagina)
        for texto in ("Orientações", "Thiago S. Santos", "Neis B. Alencar", "NutriLab 2026",
                      "https://www.tbca.net.br/base-dados/", "Reconheça as frutas"):
            self.assertIn(texto, pagina)
        for conteudo_individual in ("escalaFrutas", "Carboidrato disponível:", "Fibra alimentar: maior",
                                    "Potássio: menor", "k:173", "f:4.03"):
            self.assertNotIn(conteudo_individual, pagina)
        # O gráfico deve usar valores TBCA por 100 g, sem transformar a comparação em
        # liberação/proibição clínica. A sequência visual usa os três PNGs existentes.
        for trecho in ("potassio:83.62", "potassio:346.00", "potassio:160.42",
                       "Potássio nas frutas", "por 100 g", "não libera nem proíbe"):
            self.assertIn(trecho, pagina)
        desenho_frutas = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "frutas.svg").read_text(encoding="utf-8")
        for termo in ("melancia", "uva", "mamão"):
            self.assertIn(termo, desenho_frutas.lower())


    def test_admin_cadastra_e_edita_preco_e_embalagem_do_item(self):
        codigo, dados = self.chamar(self.adm, "POST", "/api/admin/itens", {
            "nome": "Farinha Teste", "unidade": "pacote", "preco_unitario": 8.5,
            "embalagem_qtd": 500, "embalagem_un": "g"
        })
        self.assertEqual(codigo, 200, dados)
        item_id = dados.get("id")
        self.assertTrue(item_id)
        lista = self.chamar(self.adm, "GET", "/api/itens")[1]["itens"]
        item = next(x for x in lista if x["id"] == item_id)
        self.assertEqual((item["preco_unitario"], item["embalagem_qtd"], item["embalagem_un"]),
                         (8.5, 500.0, "g"))
        self.assertEqual(self.chamar(self.adm, "POST", "/api/admin/itens/%s" % item_id, {
            "nome": "Farinha Teste", "unidade": "pacote", "preco_unitario": 9.0,
            "embalagem_qtd": 1, "embalagem_un": "kg"
        })[0], 200)
        atual = next(x for x in self.chamar(self.adm, "GET", "/api/itens")[1]["itens"] if x["id"] == item_id)
        self.assertEqual((atual["preco_unitario"], atual["embalagem_qtd"], atual["embalagem_un"]),
                         (9.0, 1000.0, "g"))
        self.assertEqual(self.chamar(self.t["cop"], "POST", "/api/admin/itens/%s" % item_id, {
            "nome": "Farinha Teste", "unidade": "pacote", "preco_unitario": 9.0
        })[0], 403)

    def test_admin_rejeita_embalagem_com_unidade_invalida(self):
        codigo, _ = self.chamar(self.adm, "POST", "/api/admin/itens", {
            "nome": "Item inválido", "unidade": "pacote", "preco_unitario": 8,
            "embalagem_qtd": 500, "embalagem_un": "x"
        })
        self.assertEqual(codigo, 400)

    def test_catalogo_de_suplementos_disponivel_para_copa(self):
        with closing(sv.conectar(self.db)) as c:
            c.execute("INSERT OR REPLACE INTO suplementos_catalogo(id_suplemento,nome,modulo,emb_qtd,emb_un,ativo) "
                      "VALUES(901,'Suplemento Teste','Fórmula completa',200,'ml',1)")
            c.commit()
        cod, dados = self.chamar(self.t["cop"], "GET", "/api/suplementos")
        self.assertEqual(cod, 200)
        item = next(s for s in dados["suplementos"] if s["id_suplemento"] == 901)
        self.assertEqual((item["nome"], item["modulo"], item["emb_qtd"], item["emb_un"]),
                         ("Suplemento Teste", "Fórmula completa", 200.0, "ml"))

    def test_copa_completa_suplemento_pendente_de_versao_antiga(self):
        sid, lid = self._criar_leito_visita_teste("Suplemento legado pendente")
        dia = sv.hoje()
        with closing(sv.conectar(self.db)) as c:
            c.execute(
                "INSERT OR REPLACE INTO suplementos_catalogo(id_suplemento,nome,modulo,emb_qtd,emb_un,ativo) "
                "VALUES(953,'Suplemento Legado Ativo','Fórmula completa',200,'ml',1)"
            )
            c.commit()
        inicial = {
            "id_leito": lid, "id_paciente": 9530, "id_ocupacao": "paciente:9530",
            "nome": "Paciente com item pendente", "via": "Oral", "atualizado_em": sv.agora(),
            "suplementos": [{
                "id_suplemento": 953, "nome": "Suplemento Legado Ativo",
                "ml_oferta": 0, "volume_inicial_ml": 0, "meta_ml_oferta": 0,
                "refeicoes": [], "agua_ml": None, "batido_fruta": False,
                "pendente_configuracao": True,
            }],
        }
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True, "linhas": [inicial],
        })
        self.assertEqual(codigo, 200, resposta)
        mapa = self.chamar(self.t["cop"], "GET", "/api/mapa?setor=%s&data=%s" % (sid, dia))[1]
        linha = next(x for x in mapa["linhas"] if x["id_leito"] == lid)
        self.assertEqual(linha["sexo"], "")
        self.assertNotIn("peso_kg", linha["visita"])
        linha["atualizado_em"] = (sv.agora_dt() + timedelta(seconds=10)).isoformat()
        existente_pendente = linha["suplementos"][0]
        configurado = {
            **existente_pendente,
            "id_suplemento": 953, "ml_oferta": 125, "volume_inicial_ml": 125,
            "meta_ml_oferta": 125, "agua_ml": 80, "agua_separada_ml": 15,
            "refeicoes": ["desjejum", "lanche"], "batido_fruta": True,
            "diluido_em_agua": True, "pendente_configuracao": False,
            "preparacoes": [
                {"refeicao": "desjejum", "dose": 125, "agua_adicionada_ml": 40, "agua_separada_ml": 7.5},
                {"refeicao": "lanche", "dose": 125, "agua_adicionada_ml": 40, "agua_separada_ml": 7.5},
            ],
        }
        linha["suplementos"] = [existente_pendente, configurado]
        codigo, resposta = self.chamar(self.t["cop"], "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True, "linhas": [linha],
        })
        self.assertEqual(codigo, 200, resposta)
        final = next(x for x in self.chamar(self.adm, "GET", "/api/mapa?setor=%s&data=%s" % (sid, dia))[1]["linhas"] if x["id_leito"] == lid)
        self.assertEqual(len(final["suplementos"]), 1)
        sup = final["suplementos"][0]
        self.assertEqual((sup["ml_oferta"], sup["refeicoes"], sup["qtd_dia"]), (125.0, ["desjejum", "lanche"], 250.0))
        self.assertEqual((sup["agua_ml"], sup["agua_separada_ml"]), (80.0, 15.0))
        self.assertTrue(sup["batido_fruta"])
        self.assertTrue(sup["diluido_em_agua"])
        self.assertFalse(sup.get("pendente_configuracao", False))

    def test_copa_configura_suplemento_ativo_com_dose_refeicoes_fruta_e_agua(self):
        sid, lid = self._criar_leito_visita_teste("Suplementação Copa configurável")
        dia = sv.hoje()
        with closing(sv.conectar(self.db)) as c:
            c.execute(
                "INSERT OR REPLACE INTO suplementos_catalogo(id_suplemento,nome,modulo,emb_qtd,emb_un,ativo) "
                "VALUES(952,'Suplemento Copa Teste','Fórmula completa',200,'ml',1)"
            )
            c.commit()
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True,
            "linhas": [{"id_leito": lid, "id_paciente": 9520, "id_ocupacao": "paciente:9520",
                        "nome": "Paciente Copa", "via": "Oral", "atualizado_em": sv.agora()}],
        })
        self.assertEqual(codigo, 200, resposta)
        mapa = self.chamar(self.t["cop"], "GET", "/api/mapa?setor=%s&data=%s" % (sid, dia))[1]
        linha = next(x for x in mapa["linhas"] if x["id_leito"] == lid)
        linha["atualizado_em"] = (sv.agora_dt() + timedelta(seconds=10)).isoformat()
        linha["suplementos"] = [{
            "id_suplemento": 952, "ml_oferta": 120, "volume_inicial_ml": 120,
            "meta_ml_oferta": 120, "agua_ml": 150, "agua_separada_ml": 20,
            "refeicoes": ["desjejum", "colacao"], "batido_fruta": True,
            "diluido_em_agua": True, "progressao_autorizada": False,
            "preparacoes": [
                {"refeicao": "desjejum", "dose": 120, "agua_adicionada_ml": 75, "agua_separada_ml": 10},
                {"refeicao": "colacao", "dose": 120, "agua_adicionada_ml": 75, "agua_separada_ml": 10},
            ],
        }]
        codigo, resposta = self.chamar(self.t["cop"], "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True, "linhas": [linha],
        })
        self.assertEqual(codigo, 200, resposta)
        final = next(x for x in self.chamar(self.adm, "GET", "/api/mapa?setor=%s&data=%s" % (sid, dia))[1]["linhas"] if x["id_leito"] == lid)
        sup = next(x for x in final["suplementos"] if x["id_suplemento"] == 952)
        self.assertEqual((sup["ml_oferta"], sup["qtd_dia"], sup["refeicoes"]), (120.0, 240.0, ["desjejum", "colacao"]))
        self.assertEqual((sup["agua_ml"], sup["agua_separada_ml"]), (150.0, 20.0))
        self.assertTrue(sup["batido_fruta"])
        self.assertTrue(sup["diluido_em_agua"])

    def test_nutricionista_e_almoxarifado_cadastram_itens_e_setores_registram_saidas_sem_expor_preco(self):
        codigo, item = self.chamar(self.t["nut"], "POST", "/api/estoque/itens", {
            "nome": "Item Nutrição para Saídas", "unidade": "un", "preco_unitario": 22.5
        })
        self.assertEqual(codigo, 200, item)
        iid = item["id"]
        codigo, almox_item = self.chamar(self.t["alm"], "POST", "/api/estoque/itens", {
            "nome": "Item Cadastro Almox", "unidade": "un"
        })
        self.assertEqual(codigo, 200, almox_item)
        catalogo_admin = self.chamar(self.adm, "GET", "/api/itens")[1]["itens"]
        self.assertEqual(next(x for x in catalogo_admin if x["id"] == iid)["preco_unitario"], 22.5)
        for token in (self.t["cop"], self.t["coz"]):
            codigo, dados = self.chamar(token, "GET", "/api/itens")
            self.assertEqual(codigo, 200, dados)
            item_visivel = next(x for x in dados["itens"] if x["id"] == iid)
            self.assertNotIn("preco_unitario", item_visivel)

        self.assertEqual(self.chamar(self.t["alm"], "POST", "/api/estoque/reposicao", {
            "estoque": "almox", "id_item": iid, "qtd": 20, "origem": "externo"
        })[0], 200)
        self.assertEqual(self.chamar(self.t["coz"], "POST", "/api/estoque/reposicao", {
            "estoque": "cozinha", "id_item": iid, "qtd": 8, "origem": "almox"
        })[0], 200)
        self.assertEqual(self.chamar(self.t["cop"], "POST", "/api/estoque/reposicao", {
            "estoque": "copa", "id_item": iid, "qtd": 3, "origem": "cozinha"
        })[0], 200)
        for token, estoque, qtd in ((self.t["cop"], "copa", 1), (self.t["coz"], "cozinha", 2),
                                    (self.t["alm"], "almox", 1)):
            codigo, saida = self.chamar(token, "POST", "/api/estoque/saida", {
                "estoque": estoque, "id_item": iid, "qtd": qtd, "observacao": "Saída de teste"
            })
            self.assertEqual(codigo, 200, saida)
        # Cozinha recebeu 8, transferiu 3 para a Copa e consumiu mais 2: saldo 3.
        for token, estoque, esperado in ((self.t["cop"], "copa", 2), (self.t["coz"], "cozinha", 3),
                                         (self.t["alm"], "almox", 11), (self.t["nut"], "almox", 11)):
            codigo, dados = self.chamar(token, "GET", "/api/estoque?estoque=" + estoque)
            self.assertEqual(codigo, 200, dados)
            self.assertEqual(next(x["qtd"] for x in dados["linhas"] if x["id_item"] == iid), esperado)

    def test_copa_registra_status_oral_sem_preco_sem_percentual_ou_observacoes(self):
        sid, lid = self._criar_leito_visita_teste("Refeição Copa")
        dia = sv.hoje()
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True,
            "linhas": [{"id_leito": lid, "id_paciente": 9630, "id_ocupacao": "paciente:9630",
                        "nome": "Paciente Refeição", "via": "Oral", "atualizado_em": sv.agora()}],
        })
        self.assertEqual(codigo, 200, resposta)
        codigo, dados = self.chamar(self.t["cop"], "GET", "/api/refeicoes/status?setor=%s&data=%s" % (sid, dia))
        self.assertEqual(codigo, 200, dados)
        paciente = next(x for x in dados["pacientes"] if x["leito"] == "V01")
        episodio = paciente["id_episodio"]
        base = {"setor": sid, "data": dia, "id_paciente": str(paciente["id_paciente"]),
                "id_episodio": episodio, "refeicao": "almoco", "status": "consumida"}
        codigo, resposta = self.chamar(self.t["cop"], "POST", "/api/refeicoes/status", base)
        self.assertEqual(codigo, 200, resposta)
        codigo, retorno_copa = self.chamar(self.t["cop"], "GET", "/api/refeicoes/status?setor=%s&data=%s" % (sid, dia))
        self.assertEqual(codigo, 200, retorno_copa)
        registro_copa = next(x for x in next(x for x in retorno_copa["pacientes"] if x["leito"] == "V01")["refeicoes"] if x["refeicao"] == "almoco")
        self.assertNotIn("consumo_percentual", registro_copa)
        self.assertNotIn("observacao", registro_copa)
        codigo, proibido = self.chamar(self.t["cop"], "POST", "/api/refeicoes/status", {
            **base, "consumo_percentual": 80, "observacao": "Anotação clínica"
        })
        self.assertEqual(codigo, 403, proibido)
        self.assertEqual(self.chamar(self.t["cop"], "GET", "/api/refeicoes/precos")[0], 403)
        self.assertEqual(
            self.chamar(self.t["cop"], "GET", "/api/refeicoes?setor=%s&data=%s" % (sid, dia))[0],
            403,
        )
        codigo, legado = self.chamar(self.t["cop"], "GET", "/api/refeicoes/servicos?setor=%s&data=%s" % (sid, dia))
        self.assertEqual(codigo, 200, legado)
        self.assertEqual(legado["precos"], [])
        self.assertEqual(legado["janelas"], [])
        self.assertEqual(legado["autorizacoes"], [])
        codigo, servico_funcionario = self.chamar(self.t["cop"], "POST", "/api/refeicoes/servicos", {
            "setor": sid, "data": dia, "publico": "funcionario",
            "refeicao": "almoco", "destinatario_nome": "Funcionário",
        })
        self.assertEqual(codigo, 403, servico_funcionario)
        codigo, anotacao_clinica = self.chamar(self.t["cop"], "POST", "/api/refeicoes/servicos", {
            **base, "publico": "paciente", "observacao": "Anotação clínica",
        })
        self.assertEqual(codigo, 403, anotacao_clinica)

    def test_atualizacao_legada_preserva_batido_com_fruta_e_false_explicito(self):
        dia = sv.hoje()
        suplemento = {
            "id_suplemento": 901, "nome": "Suplemento Teste", "ml_oferta": 150,
            "volume_inicial_ml": 150, "meta_ml_oferta": 300,
            "incremento_diario_ml": 40, "data_inicio_evolucao": dia,
            "agua_ml": 30, "refeicoes": ["desjejum", "ceia"],
            "batido_fruta": True,
        }
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": 1, "data": dia, "completo": True,
            "linhas": [{"id_leito": 5, "id_paciente": 501, "id_ocupacao": "paciente:501", "nome": "Paciente Fruta",
                        "via": "Oral", "atualizado_em": sv.agora(),
                        "suplementos": [suplemento]}],
        })
        self.assertEqual(codigo, 200, resposta)
        ocupacao = self.leito(self.adm, 5)["id_ocupacao"]

        legado = {k: v for k, v in suplemento.items() if k != "batido_fruta"}
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": 1, "data": dia, "completo": True,
            "linhas": [{"id_leito": 5, "id_paciente": 501, "id_ocupacao": ocupacao, "nome": "Paciente Fruta",
                        "via": "Oral",
                        "atualizado_em": (sv.agora_dt() + timedelta(seconds=5)).isoformat(),
                        "suplementos": [legado]}],
        })
        self.assertEqual(codigo, 200, resposta)
        self.assertTrue(self.leito(self.adm, 5)["suplementos"][0]["batido_fruta"])

        # Clientes antigos ainda enviam paciente:<id>; a compatibilidade preserva
        # a preferência durante uma atualização da mesma ocupação.
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": 1, "data": dia, "completo": True,
            "linhas": [{"id_leito": 5, "id_paciente": 501, "id_ocupacao": "paciente:501",
                        "nome": "Paciente Fruta", "via": "Oral",
                        "atualizado_em": (sv.agora_dt() + timedelta(seconds=8)).isoformat(),
                        "suplementos": [legado]}],
        })
        self.assertEqual(codigo, 200, resposta)
        self.assertTrue(self.leito(self.adm, 5)["suplementos"][0]["batido_fruta"])

        legado["batido_fruta"] = False
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": 1, "data": dia, "completo": True,
            "linhas": [{"id_leito": 5, "id_paciente": 501, "id_ocupacao": ocupacao, "nome": "Paciente Fruta",
                        "via": "Oral",
                        "atualizado_em": (sv.agora_dt() + timedelta(seconds=10)).isoformat(),
                        "suplementos": [legado]}],
        })
        self.assertEqual(codigo, 200, resposta)
        self.assertFalse(self.leito(self.adm, 5)["suplementos"][0]["batido_fruta"])

        # Mesmo com o mesmo nome, uma nova identidade não pode herdar a preferência
        # do paciente anterior quando o leito recebe outra ocupação.
        legado_sem_fruta = {k: v for k, v in suplemento.items() if k != "batido_fruta"}
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": 1, "data": dia, "completo": True,
            "linhas": [{"id_leito": 5, "id_paciente": 502, "id_ocupacao": "paciente:502", "nome": "Paciente Fruta",
                        "via": "Oral",
                        "atualizado_em": (sv.agora_dt() + timedelta(seconds=15)).isoformat(),
                        "suplementos": [legado_sem_fruta]}],
        })
        self.assertEqual(codigo, 200, resposta)
        self.assertFalse(self.leito(self.adm, 5)["suplementos"][0]["batido_fruta"])

        # O mesmo paciente pode retornar em outro episódio; a preferência não acompanha a readmissão.
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": 1, "data": dia, "completo": True,
            "linhas": [{"id_leito": 5, "id_paciente": 501, "id_ocupacao": "offline:novo-episodio",
                        "nome": "Paciente Fruta", "via": "Oral",
                        "atualizado_em": (sv.agora_dt() + timedelta(seconds=20)).isoformat(),
                        "suplementos": [legado_sem_fruta]}],
        })
        self.assertEqual(codigo, 200, resposta)
        self.assertFalse(self.leito(self.adm, 5)["suplementos"][0]["batido_fruta"])



    def test_copa_apenas_visualiza_e_nao_altera_suplementos_admin(self):
        dia = sv.hoje()
        configurados = [
            {"id_suplemento": 901, "nome": "Suplemento Teste", "ml_oferta": 150,
             "volume_inicial_ml": 150, "meta_ml_oferta": 300, "incremento_diario_ml": 40,
             "data_inicio_evolucao": dia, "agua_ml": 30,
             "refeicoes": ["desjejum", "ceia"], "batido_fruta": True},
            {"id_suplemento": 902, "nome": "Módulo Teste", "ml_oferta": 50,
             "volume_inicial_ml": 50, "meta_ml_oferta": 80, "incremento_diario_ml": 30,
             "data_inicio_evolucao": dia, "agua_ml": 5,
             "refeicoes": ["almoco"], "batido_fruta": False},
        ]
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": 1, "data": dia, "completo": True,
            "linhas": [{"id_leito": 6, "id_paciente": 601, "id_ocupacao": "paciente:601", "nome": "Paciente Suplementação",
                        "atualizado_em": sv.agora(), "suplementos": configurados}]
        })
        self.assertEqual(codigo, 200, resposta)
        original = self.leito(self.t["cop"], 6)["suplementos"]
        self.assertEqual(len(original), 2)
        self.assertEqual((original[0]["agua_ml"], original[0]["refeicoes"], original[0]["batido_fruta"]),
                         (30.0, ["desjejum", "ceia"], True))

        # Simula uma requisição adulterada: mesmo que a Copa tente trocar
        # fórmula, volumes, meta, acréscimo, água, refeições ou fruta, o servidor
        # deve manter integralmente a configuração publicada pelo administrador.
        linha = self.leito(self.t["cop"], 6)
        linha = {k: linha.get(k) for k in (
            "id_leito", "id_paciente", "id_ocupacao", "nome", "idade_anos", "idade_meses",
            "dieta", "diagnostico", "pref_sim", "pref_nao", "acompanhante", "cor",
            "consistencia", "via", "dm", "has", "laxativa", "constipante", "drc"
        )}
        linha["atualizado_em"] = (sv.agora_dt() + timedelta(seconds=5)).isoformat()
        linha["suplementos"] = [{
            "id_suplemento": 902, "nome": "Alterado pela Copa", "ml_oferta": 5,
            "volume_inicial_ml": 5, "meta_ml_oferta": 5, "incremento_diario_ml": 30,
            "data_inicio_evolucao": dia, "agua_ml": 0,
            "refeicoes": ["jantar"], "batido_fruta": False
        }]
        codigo, resposta = self.chamar(self.t["cop"], "POST", "/api/mapa", {
            "setor": 1, "data": dia, "completo": True, "linhas": [linha]
        })
        self.assertEqual(codigo, 200, resposta)

        preservados = self.leito(self.adm, 6)["suplementos"]
        self.assertEqual(len(preservados), 2)
        self.assertEqual(
            [(s["id_suplemento"], s["ml_oferta"], s["volume_inicial_ml"],
              s["agua_ml"], s["refeicoes"], s["batido_fruta"],
              s["meta_ml_oferta"], s["incremento_diario_ml"], s["data_inicio_evolucao"])
             for s in preservados],
            [(901, 150.0, 150.0, 30.0, ["desjejum", "ceia"], True, 300.0, None, dia),
             (902, 50.0, 50.0, 5.0, ["almoco"], False, 80.0, None, dia)]
        )

    def test_copa_nao_altera_sexo_cor_dieta_ou_diagnostico(self):
        sid, lid = self._criar_leito_visita_teste("Campos protegidos da Copa")
        dia = sv.hoje()
        inicial = {
            "id_leito": lid, "id_paciente": 8801, "id_ocupacao": "paciente:8801",
            "nome": "Paciente da Copa", "idade_anos": 67, "sexo": "H", "cor": "B",
            "dieta": "Geral", "diagnostico": "Diagnóstico original", "via": "Oral",
            "consistencia": "Livre", "atualizado_em": sv.agora(),
        }
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True, "linhas": [inicial]
        })
        self.assertEqual(codigo, 200, resposta)
        adulterada = dict(inicial)
        adulterada.update({
            "idade_anos": 25, "sexo": "M", "cor": "N", "dieta": "Pastosa",
            "diagnostico": "Tentativa de alteração", "via": "Enteral",
            "atualizado_em": (sv.agora_dt() + timedelta(seconds=10)).isoformat(),
        })
        codigo, resposta = self.chamar(self.t["cop"], "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True, "linhas": [adulterada]
        })
        self.assertEqual(codigo, 200, resposta)
        leitura = self.chamar(self.adm, "GET", "/api/mapa?setor=%s&data=%s" % (sid, dia))[1]
        linha = next(x for x in leitura["linhas"] if x["id_leito"] == lid)
        self.assertEqual(
            (linha["idade_anos"], linha["sexo"], linha["cor"], linha["dieta"], linha["diagnostico"], linha["via"]),
            (25, "H", "B", "Geral", "Diagnóstico original", "Enteral"),
        )


    def _criar_leito_visita_teste(self, nome):
        with closing(sv.conectar(self.db)) as c:
            sid = c.execute("INSERT INTO setores(nome) VALUES(?)", (nome,)).lastrowid
            lid = c.execute("INSERT INTO leitos(id_setor,codigo) VALUES(?,?)", (sid, "V01")).lastrowid
            c.commit()
        return sid, lid

    def test_admin_registra_escalas_antropometria_meta_e_nrs_no_mobile(self):
        sid, lid = self._criar_leito_visita_teste("Visita clínica completa")
        dia = sv.hoje()
        visita = {
            "sexo": "H", "aj_cm": 54.5, "pp_cm": 31.2, "pb_cm": 25.5,
            "altura_cm": 168.0, "altura_origem": "R", "peso_kg": 64.5, "peso_origem": "R",
            "meta_kcal": 1935, "meta_proteina_g": 90,
            "meta_kcal_kg": 30, "meta_proteina_g_kg": 1.4, "fi_estado": "P", "fi_freq": 1,
            "nrs2002_json": {"respostas": {"imc": False, "perda": True, "ingestao": True, "grave": False},
                             "estado": 1, "gravidade": 1, "escore": 2, "grau": "sem_risco"},
            "nrs2002_classificacao": "2 pontos — Sem risco nutricional",
            "escalas_visita_json": {"aceitacao": "75%", "bristol": "4 — Suave e macia (ideal)",
                                    "urina": "3 — Amarelo claro"}
        }
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True,
            "linhas": [{"id_leito": lid, "nome": "Paciente Visita", "atualizado_em": sv.agora(),
                        "visita": visita}]
        })
        self.assertEqual(codigo, 200, resposta)
        linha = self.chamar(self.adm, "GET", "/api/mapa?setor=%s&data=%s" % (sid, dia))[1]["linhas"][0]
        salvo = linha["visita"]
        self.assertEqual(linha["sexo"], "H")  # compatibilidade com o sexo legado salvo na visita
        self.assertEqual((salvo["aj_cm"], salvo["peso_kg"], salvo["meta_kcal"]), (54.5, 64.5, 1935.0))
        self.assertEqual(salvo["nrs2002_classificacao"], "2 pontos — Sem risco nutricional")
        escalas_salvas = json.loads(salvo["escalas_visita_json"])
        self.assertEqual(escalas_salvas["aceitacao"], "75%")
        self.assertEqual(escalas_salvas["bristol"], "4 — Suave e macia (ideal)")
        self.assertEqual(salvo["meta_kcal_kg"], 30.0)
        self.assertEqual(salvo["meta_proteina_g_kg"], 1.4)

    def test_admin_aplica_regras_automaticas_da_funcao_intestinal(self):
        sid, lid1 = self._criar_leito_visita_teste("Regras intestinais")
        with closing(sv.conectar(self.db)) as c:
            lid2 = c.execute("INSERT INTO leitos(id_setor,codigo) VALUES(?,?)", (sid, "V02")).lastrowid
            lid3 = c.execute("INSERT INTO leitos(id_setor,codigo) VALUES(?,?)", (sid, "V03")).lastrowid
            c.commit()
        dia = sv.hoje()
        linhas = [
            {"id_leito": lid1, "nome": "Evacuação frequente", "atualizado_em": sv.agora(),
             "visita": {"fi_estado": "P", "fi_freq": 4}},
            {"id_leito": lid2, "nome": "Ausência prolongada", "atualizado_em": sv.agora(),
             "visita": {"fi_estado": "A", "fi_dias_ausente": 4}},
            {"id_leito": lid3, "nome": "Fezes diarreicas", "atualizado_em": sv.agora(),
             "visita": {"fi_estado": "P", "fi_freq": 1, "fi_diarreica": True}},
        ]
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True, "linhas": linhas
        })
        self.assertEqual(codigo, 200, resposta)
        mapa = self.chamar(self.adm, "GET", "/api/mapa?setor=%s&data=%s" % (sid, dia))[1]["linhas"]
        por_id = {x["id_leito"]: x for x in mapa}
        self.assertEqual(por_id[lid1]["constipante"], 1)
        self.assertEqual(por_id[lid2]["laxativa"], 1)
        self.assertEqual(por_id[lid3]["constipante"], 1)
        self.assertTrue(por_id[lid3]["visita"]["fi_diarreica"])


    def test_limites_automaticos_intestinais_nao_disparam_antes_dos_limites(self):
        sid, lid1 = self._criar_leito_visita_teste("Limites intestinais")
        with closing(sv.conectar(self.db)) as c:
            lid2 = c.execute("INSERT INTO leitos(id_setor,codigo) VALUES(?,?)", (sid, "V02")).lastrowid
            c.commit()
        dia = sv.hoje()
        linhas = [
            {"id_leito": lid1, "nome": "Três evacuações", "atualizado_em": sv.agora(),
             "visita": {"fi_estado": "P", "fi_freq": 3}},
            {"id_leito": lid2, "nome": "Três dias sem evacuar", "atualizado_em": sv.agora(),
             "visita": {"fi_estado": "A", "fi_dias_ausente": 3}},
        ]
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True, "linhas": linhas
        })
        self.assertEqual(codigo, 200, resposta)
        mapa = self.chamar(self.adm, "GET", "/api/mapa?setor=%s&data=%s" % (sid, dia))[1]["linhas"]
        por_id = {x["id_leito"]: x for x in mapa}
        self.assertEqual(por_id[lid1]["constipante"], 0)
        self.assertEqual(por_id[lid2]["laxativa"], 0)

    def test_copa_atualiza_alergias_e_itu_mas_preserva_demais_dados_clinicos(self):
        sid, lid = self._criar_leito_visita_teste("Visita protegida")
        dia = sv.hoje()
        base = {"setor": sid, "data": dia, "completo": True, "linhas": [
            {"id_leito": lid, "id_paciente": 8844, "id_ocupacao": "paciente:8844",
             "nome": "Paciente Protegido", "sexo": "H", "cor": "B", "dieta": "Geral",
             "diagnostico": "Diagnóstico original", "idade_anos": 70, "via": "Oral",
             "atualizado_em": sv.agora(),
             "visita": {"peso_kg": 70, "peso_origem": "R", "meta_kcal": 2100,
                        "alergias_intolerancias": "Alergia anterior", "itu": False}}
        ]}
        self.assertEqual(self.chamar(self.adm, "POST", "/api/mapa", base)[0], 200)
        tentativa = self.chamar(self.t["cop"], "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True,
            "linhas": [{"id_leito": lid, "id_paciente": 8844, "id_ocupacao": "paciente:8844",
                        "nome": "Paciente Protegido", "atualizado_em": (sv.agora_dt()+timedelta(seconds=5)).isoformat(),
                        "visita": {"peso_kg": 1, "peso_origem": "R"}}]
        })
        self.assertEqual(tentativa[0], 403)
        leitura = self.chamar(self.t["cop"], "GET", "/api/mapa?setor=%s&data=%s" % (sid, dia))[1]["linhas"]
        linha = next(x for x in leitura if x["id_leito"] == lid)
        self.assertEqual((linha["sexo"], linha["cor"], linha["dieta"], linha["diagnostico"]), ("", "", "Geral", ""))
        self.assertNotIn("peso_kg", linha["visita"])
        self.assertNotIn("meta_kcal", linha["visita"])
        self.assertTrue(set(linha["visita"]).issubset({"alergias_intolerancias", "itu", "caracteristicas_copa_json"}))
        linha["visita"] = {"alergias_intolerancias": "Leite e derivados", "itu": True}
        linha["sexo"], linha["cor"], linha["dieta"], linha["diagnostico"], linha["idade_anos"] = "M", "N", "Pastosa", "Editado", 20
        linha["atualizado_em"] = (sv.agora_dt()+timedelta(seconds=10)).isoformat()
        operacional = self.chamar(self.t["cop"], "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True, "linhas": [linha]
        })
        self.assertEqual(operacional[0], 200, operacional[1])
        leitura = self.chamar(self.adm, "GET", "/api/mapa?setor=%s&data=%s" % (sid, dia))[1]["linhas"]
        final = next(x for x in leitura if x["id_leito"] == lid)
        self.assertEqual(
            (final["visita"]["peso_kg"], final["visita"]["meta_kcal"],
             final["visita"]["alergias_intolerancias"], final["visita"]["itu"]),
            (70.0, 2100.0, "Leite e derivados", True),
        )
        self.assertEqual(
            (final["sexo"], final["cor"], final["dieta"], final["diagnostico"], final["idade_anos"]),
            ("H", "B", "Geral", "Diagnóstico original", 20),
        )

    def test_estoque_suplemento_converte_embalagem_e_calcula_duracao_por_leitos(self):
        sid, lid = self._criar_leito_visita_teste("Consumo suplemento")
        with closing(sv.conectar(self.db)) as c:
            lid2 = c.execute("INSERT INTO leitos(id_setor,codigo) VALUES(?,?)", (sid, "V02")).lastrowid
            c.commit()
        dia = sv.hoje()
        item_id, sup_id = 99001, 9901
        with closing(sv.conectar(self.db)) as c:
            c.execute("INSERT INTO suplementos_catalogo(id_suplemento,nome,modulo,emb_qtd,emb_un,kcal_100,ptn_100,ativo) "
                      "VALUES(?,?,?,?,?,?,?,1)",
                      (sup_id, "Suplemento Projeção Teste", "Fórmula completa", 1000, "ml", 100, 5))
            c.execute("INSERT INTO itens(id,nome,unidade,embalagem_qtd,embalagem_un,categoria) "
                      "VALUES(?,?,?,?,?,?)",
                      (item_id, "Suplemento Projeção Teste", "un", 1000, "ml", "Suplementos"))
            admin_id = c.execute("SELECT id FROM usuarios WHERE perfil='admin' ORDER BY id LIMIT 1").fetchone()["id"]
            c.execute("INSERT INTO estoque_dia(data,estoque,id_item,qtd,por_usuario,por_perfil,atualizado_em) "
                      "VALUES(?,?,?,?,?,?,?)",
                      (dia, "almox", item_id, 50, admin_id, "admin", sv.agora()))
            c.commit()
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": sid, "data": dia, "completo": True, "linhas": [{
                "id_leito": lid, "nome": "Paciente Suplemento", "atualizado_em": sv.agora(),
                "suplementos": [{
                    "id_suplemento": sup_id, "nome": "Suplemento Projeção Teste",
                    "ml_oferta": 100, "volume_inicial_ml": 100, "meta_ml_oferta": 160,
                    "incremento_diario_ml": 30, "data_inicio_evolucao": dia,
                    "refeicoes": ["desjejum", "ceia"]
                }]
            }, {
                "id_leito": lid2, "nome": "Paciente Suplemento 2", "atualizado_em": sv.agora(),
                "suplementos": [{
                    "id_suplemento": sup_id, "nome": "Suplemento Projeção Teste",
                    "ml_oferta": 150, "volume_inicial_ml": 150, "meta_ml_oferta": 150,
                    "incremento_diario_ml": 30, "data_inicio_evolucao": dia,
                    "refeicoes": ["almoco"]
                }]
            }]
        })
        self.assertEqual(codigo, 200, resposta)
        codigo, dados = self.chamar(self.adm, "GET", "/api/suplementos/estoque?data=" + dia)
        self.assertEqual(codigo, 200, dados)
        produto = next(x for x in dados["suplementos"] if x["id_suplemento"] == sup_id)
        self.assertEqual(produto["estoque_total_ml"], 50000)
        self.assertEqual(produto["estoque_total_l"], 50)
        self.assertEqual(produto["consumo_ml_dia"], 350)
        self.assertEqual(produto["pacientes_utilizando"], 2)
        self.assertEqual(produto["duracao_dias"], 142.9)
        self.assertEqual(self.chamar(self.t["cop"], "GET", "/api/suplementos/estoque")[0], 403)

    def test_evolucao_de_volume_mantem_decimal_e_limita_meta(self):
        item = {"volume_inicial_ml": 72.5, "meta_ml_oferta": 162.5,
                "incremento_diario_ml": 30, "data_inicio_evolucao": "2026-11-27",
                "progressao_autorizada": True}
        self.assertEqual(sv._volume_suplemento_atual(item, "2026-11-28"), 102.5)
        self.assertEqual(sv._volume_suplemento_atual(item, "2026-11-29"), 132.5)
        self.assertEqual(sv._volume_suplemento_atual(item, "2026-12-01"), 162.5)
        item["incremento_diario_ml"] = 40
        self.assertEqual(sv._volume_suplemento_atual(item, "2026-11-28"), 112.5)
        item["incremento_diario_ml"] = None
        self.assertEqual(sv._volume_suplemento_atual(item, "2026-11-28"), 72.5)

    def test_curvas_oms_disponiveis_para_administrador_e_nutricionista(self):
        for token in (self.adm, self.t["nut"]):
            codigo, dados = self.chamar(
                token, "GET", "/api/oms/curvas?sexo=H&indicador=imc_idade"
            )
            self.assertEqual(codigo, 200, dados)
            self.assertEqual((dados["sexo"], dados["indicador"]), ("H", "imc_idade"))
            self.assertTrue({"-3", "-2", "-1", "0", "1", "2", "3"}.issubset(dados["curvas"]))
            self.assertGreater(len(dados["curvas"]["0"]), 10)
        for token in (self.t["cop"], self.t["coz"], self.t["alm"]):
            self.assertEqual(
                self.chamar(token, "GET", "/api/oms/curvas?sexo=H&indicador=imc_idade")[0],
                403,
            )

    def test_suplemento_exige_ao_menos_uma_refeicao(self):
        linha = {"id_leito": 5, "nome": "Paciente Teste", "suplementos": [
            {"id_suplemento": 903, "nome": "Suplemento", "ml_oferta": 100, "refeicoes": []}]}
        cod, dados = self.chamar(self.t["cop"], "POST", "/api/mapa", {"linhas": [linha]})
        self.assertEqual(cod, 400)
        self.assertIn("refeição", dados["erro"])

    def test_permissoes_por_perfil(self):
        t = self.t
        self.assertEqual(self.chamar(t["cop"], "GET", "/api/nutri/painel")[0], 403)
        self.assertEqual(self.chamar(t["cop"], "POST", "/api/nutri/publicar", {"setor": 1})[0], 403)
        self.assertEqual(self.chamar(t["cop"], "POST", "/api/nutri/janelas", {"refeicao": "almoco", "abre": "10:00", "fecha": "11:00"})[0], 403)
        self.assertEqual(self.chamar(t["coz"], "GET", "/api/mapa")[0], 403)
        codigo, estoque_nut = self.chamar(t["nut"], "GET", "/api/estoque")
        self.assertEqual(codigo, 200, estoque_nut)
        self.assertEqual(estoque_nut["estoque"], "almox")
        self.assertEqual(self.chamar(t["cop"], "GET", "/api/mapa?setor=2")[1]["setor"]["id"], 2)  # a copa pode consultar outro setor
        self.assertEqual(self.chamar(t["cop2"], "GET", "/api/mapa?setor=1")[1]["setor"]["id"], 1)
        self.assertEqual(self.chamar(t["nut"], "GET", "/api/mapa?setor=2")[1]["setor"]["id"], 1)
        self.assertEqual(self.chamar(t["cop"], "GET", "/api/estoque?estoque=almox")[1]["estoque"], "copa")

    def test_copa_so_grava_no_proprio_dia(self):
        hoje, ontem = sv.hoje(), self.ontem()
        corpo = {"data": ontem, "linhas": [{"id_leito": 1, "nome": "Paciente Teste 1", "idade_anos": 70, "dieta": "Geral",
                                            "diagnostico": "Teste", "pref_sim": "fruta", "pref_nao": "peixe"}]}
        self.assertEqual(self.chamar(self.t["cop"], "POST", "/api/mapa", corpo)[0], 200)
        self.assertIsNone(self.leito(self.adm, 1, ontem)["data_base"])  # nada gravado em "ontem"
        l = self.leito(self.t["cop"], 1)
        self.assertEqual((l["data_base"], l["nome"], l["idade_anos"], l["pref_nao"], l["ocupado"]), (hoje, "Paciente Teste 1", 70, "peixe", 1))

    def test_comeca_pela_base_do_dia_anterior(self):
        cod, _ = self.publicar([{"id_leito": 2, "nome": "Paciente Teste 2", "idade_anos": 8,
                                 "idade_meses": 3, "via": "Oral", "consistencia": "Branda",
                                 "acompanhante": True}], dia=self.ontem())
        self.assertEqual(cod, 200)
        l = self.leito(self.t["cop"], 2)
        self.assertEqual((l["nome"], l["idade_meses"], l["via"], l["consistencia"],
                          l["acompanhante"], l["herdado"]),
                         ("Paciente Teste 2", 3, "Oral", "Branda", 1, True))


    def test_correcao_da_copa_precisa_de_autorizacao_da_nutricao(self):
        t = self.t
        self.publicar([{"id_leito": 3, "nome": "Paciente Teste 3", "dieta": "Geral"}])
        cod, r = self.chamar(t["cop"], "POST", "/api/mapa", {"linhas": [{"id_leito": 3, "nome": "Paciente Teste 3", "dieta": "Pastosa"}]})
        self.assertEqual(r["pendente"], 1)
        self.assertEqual(self.leito(t["nut"], 3)["dieta"], "Geral")  # valor protegido continua no mapa clínico
        self.assertEqual(self.leito(t["cop"], 3)["dieta"], "Geral")  # somente leitura; exibido como dado operacional
        k = next(x for x in self.chamar(t["nut"], "GET", "/api/nutri/correcoes")[1]["correcoes"] if "A03" in x["rotulo"])
        self.assertEqual(k["valor_atual"]["dieta"], "Geral")
        self.assertFalse([x for x in self.chamar(t["nut2"], "GET", "/api/nutri/correcoes")[1]["correcoes"] if "A03" in x["rotulo"]])
        self.assertEqual(self.chamar(t["nut2"], "POST", "/api/nutri/correcoes/%d" % k["id"], {"acao": "aprovar"})[0], 403)
        self.assertEqual(self.chamar(t["nut"], "POST", "/api/nutri/correcoes/%d" % k["id"], {"acao": "aprovar"})[0], 200)
        self.assertEqual(self.leito(t["nut"], 3)["dieta"], "Pastosa")
        self.assertEqual(self.leito(t["cop"], 3)["dieta"], "Pastosa")
    def test_operacao_offline_reenviada_com_mesmo_id_nao_duplica_e_rejeita_reuso(self):
        corpo = {
            "nome": "Setor Idempotência Offline",
            "prefixo": "IO",
            "inicio": 1,
            "fim": 1,
        }
        operation_id = "offline-retry-228-idempotente"
        primeira = sv.rotear(
            self.db, "127.0.0.1", "POST", "/api/admin/setores", {}, corpo,
            "Bearer " + self.adm, operation_id,
        )
        repetida = sv.rotear(
            self.db, "127.0.0.1", "POST", "/api/admin/setores", {}, corpo,
            "Bearer " + self.adm, operation_id,
        )
        self.assertEqual(repetida, primeira)
        with closing(sv.conectar(self.db)) as conn:
            total = conn.execute(
                "SELECT COUNT(*) FROM setores WHERE nome=?",
                (corpo["nome"],),
            ).fetchone()[0]
        self.assertEqual(total, 1)

        alterada = {**corpo, "nome": "Outro setor"}
        with self.assertRaises(sv.Erro) as erro:
            sv.rotear(
                self.db, "127.0.0.1", "POST", "/api/admin/setores", {}, alterada,
                "Bearer " + self.adm, operation_id,
            )
        self.assertEqual(erro.exception.cod, 409)


    def test_publicacao_chega_a_copa_e_avisa_quais_leitos(self):
        # Isola o cenário de publicação: os dois leitos devem iniciar vagos,
        # independentemente dos registros criados por testes anteriores.
        with closing(sv.conectar(self.db)) as c:
            c.execute(
                "DELETE FROM mapa_rascunho WHERE data=? AND id_leito IN "
                "(SELECT id FROM leitos WHERE id_setor=?)",
                (sv.hoje(), 1),
            )
            c.execute("DELETE FROM mapa_dia WHERE id_leito IN (4,5)")
            c.commit()
        cop, cop2, nut = self.t["cop"], self.t["cop2"], self.t["nut"]
        for tok in (cop, cop2):  # zera avisos deixados por outros testes
            ids = [a["id"] for a in self.chamar(tok, "GET", "/api/avisos")[1]["avisos"]]
            self.chamar(tok, "POST", "/api/avisos/lidos", {"ids": ids})
        linhas = [{"id_leito": 4, "nome": "Paciente Teste 4", "idade_anos": 55, "dieta": "Zero", "diagnostico": "Teste"},
                  {"id_leito": 5, "nome": "Paciente Teste 5", "idade_anos": 31}]
        self.chamar(nut, "POST", "/api/mapa", {"setor": 1, "linhas": linhas})
        self.assertEqual(self.leito(cop, 4)["nome"], "")  # rascunho ainda não chega à copa...
        self.assertTrue(self.leito(nut, 4)["rascunho"])  # ...mas a nutrição o enxerga
        self.assertEqual(self.chamar(cop, "GET", "/api/avisos")[1]["avisos"], [])
        cod, r = self.chamar(nut, "POST", "/api/nutri/publicar", {"setor": 1, "texto": "Conferir dietas"})
        self.assertEqual((cod, r["leitos"]), (200, 2))
        self.assertEqual(self.leito(cop, 4)["diagnostico"], "")
        av = self.chamar(cop, "GET", "/api/avisos")[1]["avisos"]
        self.assertEqual(len(av), 1)
        self.assertEqual({(x["leito"], x["tipo"]) for x in av[0]["leitos"]}, {("A04", "novo"), ("A05", "novo")})
        self.assertEqual(len(self.chamar(cop2, "GET", "/api/avisos")[1]["avisos"]), 1)  # todas as copeiras recebem avisos do mapa compartilhado
        self.chamar(cop, "POST", "/api/avisos/lidos", {"ids": [av[0]["id"]]})
        self.assertEqual(self.chamar(cop, "GET", "/api/avisos")[1]["avisos"], [])
        self.chamar(nut, "POST", "/api/nutri/avisos", {"texto": "Dieta zero a partir das 20h"})  # aviso em texto
        self.assertEqual(self.chamar(cop, "GET", "/api/avisos")[1]["avisos"][0]["tipo"], "texto")
        self.chamar(nut, "POST", "/api/mapa", {"setor": 1, "linhas": [{"id_leito": 4}]})  # sem nome = leito liberado
        self.chamar(nut, "POST", "/api/nutri/publicar", {"setor": 1})
        self.assertEqual(self.leito(cop, 4)["nome"], "")
        self.assertEqual(self.chamar(self.t["nut2"], "POST", "/api/nutri/publicar", {"setor": 1})[0], 400)  # nut2 só publica o setor 2

    def test_avisos_textuais_sao_entregues_apenas_aos_perfis_destino(self):
        perfis = {"copa": self.t["cop"], "cozinha": self.t["coz"], "almoxarifado": self.t["alm"]}
        for token in perfis.values():
            atuais = self.chamar(token, "GET", "/api/avisos")[1]["avisos"]
            ids = [a["id"] for a in atuais]
            if ids:
                self.chamar(token, "POST", "/api/avisos/lidos", {"ids": ids})

        codigo, resposta = self.chamar(self.adm, "POST", "/api/nutri/avisos", {
            "texto": "Aviso exclusivo para a cozinha",
            "perfis_destino": ["estoque_cozinha"]
        })
        self.assertEqual(codigo, 200, resposta)
        cozinha = self.chamar(perfis["cozinha"], "GET", "/api/avisos")[1]["avisos"]
        self.assertEqual([a["texto"] for a in cozinha], ["Aviso exclusivo para a cozinha"])
        self.assertEqual(self.chamar(perfis["copa"], "GET", "/api/avisos")[1]["avisos"], [])
        self.assertEqual(self.chamar(perfis["almoxarifado"], "GET", "/api/avisos")[1]["avisos"], [])
        self.chamar(perfis["cozinha"], "POST", "/api/avisos/lidos", {"ids": [a["id"] for a in cozinha]})

        codigo, resposta = self.chamar(self.adm, "POST", "/api/nutri/avisos", {
            "texto": "Aviso exclusivo para o almoxarifado",
            "perfis_destino": ["estoque_almox"]
        })
        self.assertEqual(codigo, 200, resposta)
        almox = self.chamar(perfis["almoxarifado"], "GET", "/api/avisos")[1]["avisos"]
        self.assertEqual([a["texto"] for a in almox], ["Aviso exclusivo para o almoxarifado"])
        self.assertEqual(self.chamar(perfis["cozinha"], "GET", "/api/avisos")[1]["avisos"], [])
        self.chamar(perfis["almoxarifado"], "POST", "/api/avisos/lidos", {"ids": [a["id"] for a in almox]})

        codigo, resposta = self.chamar(self.adm, "POST", "/api/nutri/avisos", {
            "texto": "Aviso destinado à Copa", "perfis_destino": ["copa"]
        })
        self.assertEqual(codigo, 200, resposta)
        for login in ("cop", "cop2"):
            recebidos = self.chamar(self.t[login], "GET", "/api/avisos")[1]["avisos"]
            self.assertIn("Aviso destinado à Copa", [a["texto"] for a in recebidos])

        codigo, resposta = self.chamar(self.adm, "POST", "/api/nutri/avisos", {
            "texto": "Aviso somente para o setor A", "perfis_destino": ["copa"], "id_setor": 1
        })
        self.assertEqual(codigo, 200, resposta)
        recebidos_copa_a = self.chamar(self.t["cop"], "GET", "/api/avisos")[1]["avisos"]
        recebidos_copa_b = self.chamar(self.t["cop2"], "GET", "/api/avisos")[1]["avisos"]
        self.assertIn("Aviso somente para o setor A", [a["texto"] for a in recebidos_copa_a])
        # Contas Copa são hospitalares, sem setor vinculado; todas veem o mapa e os avisos.
        self.assertIn("Aviso somente para o setor A", [a["texto"] for a in recebidos_copa_b])
        conexao = sv.conectar(self.db)
        try:
            registro = conexao.execute(
                "SELECT id_setor FROM avisos WHERE texto=? ORDER BY id DESC LIMIT 1",
                ("Aviso somente para o setor A",)
            ).fetchone()
            self.assertEqual(registro["id_setor"], 1)
        finally:
            conexao.close()
        for login in ("cop", "cop2"):
            atuais = self.chamar(self.t[login], "GET", "/api/avisos")[1]["avisos"]
            self.chamar(self.t[login], "POST", "/api/avisos/lidos", {"ids": [a["id"] for a in atuais]})

        codigo, erro = self.chamar(self.adm, "POST", "/api/nutri/avisos", {
            "texto": "Destino inválido", "perfis_destino": ["administrador"]
        })
        self.assertEqual(codigo, 400)
        self.assertIn("perfil", erro["erro"].lower())

        conexao = sv.conectar(self.db)
        try:
            colunas = {r["name"] for r in conexao.execute("PRAGMA table_info(avisos)")}
            self.assertIn("destinatarios_json", colunas)
        finally:
            conexao.close()

    def test_contagem_agregada_de_refeicoes_fica_restrita_a_nutricao(self):
        cop, nut = self.t["cop"], self.t["nut"]
        self.assertEqual(self.chamar(cop, "GET", "/api/refeicoes")[0], 403)
        self.assertEqual(self.chamar(cop, "POST", "/api/refeicoes", {
            "linhas": [{"refeicao": "almoco", "qtd": 10}]
        })[0], 403)
        with self.em(10):
            self.assertEqual(self.chamar(nut, "POST", "/api/refeicoes", {
                "linhas": [{"refeicao": "almoco", "qtd": 10}]
            })[0], 200)
            self.assertEqual(self.chamar(nut, "GET", "/api/refeicoes")[0], 200)


    def test_almox_categorias_validade_busca_e_devolucao_com_observacao(self):
        for nome, categoria, validade in (("Tempero Validade", "Temperos e condimentos", "2026-11-30"),
                                          ("Arroz Validade", "Grãos e cereais", "2026-12-15")):
            codigo, dados = self.chamar(self.adm, "POST", "/api/admin/itens", {
                "nome": nome, "unidade": "g", "preco_unitario": 0.05,
                "categoria": categoria, "validade": validade})
            self.assertEqual(codigo, 200, dados)
        itens = self.chamar(self.adm, "GET", "/api/itens")[1]["itens"]
        self.assertLess(itens.index(next(x for x in itens if x["nome"] == "Tempero Validade")),
                        itens.index(next(x for x in itens if x["nome"] == "Arroz Validade")))
        tempero = next(x for x in itens if x["nome"] == "Tempero Validade")
        arroz_novo = next(x for x in itens if x["nome"] == "Arroz Validade")
        self.addCleanup(self.limpar_itens_almox_teste, [tempero["id"], arroz_novo["id"]])
        self.assertEqual((tempero["categoria"], tempero["validade"]), ("Temperos e condimentos", "2026-11-30"))
        iid = tempero["id"]
        self.assertEqual(self.chamar(self.t["alm"], "POST", f"/api/almox/itens/{iid}", {
            "categoria":"Temperos e condimentos", "validade":"2026-11-29"})[0], 200)
        tempero_atualizado = next(x for x in self.chamar(self.adm, "GET", "/api/itens")[1]["itens"] if x["id"] == iid)
        self.assertEqual(tempero_atualizado["validade"], "2026-11-29")
        self.assertEqual(self.chamar(self.t["alm"], "POST", "/api/estoque/reposicao", {
            "estoque":"almox", "id_item":iid, "qtd":100, "origem":"externo", "observacao":"Compra inicial"})[0], 200)
        self.assertEqual(self.chamar(self.t["coz"], "POST", "/api/estoque/reposicao", {
            "estoque":"cozinha", "id_item":iid, "qtd":100, "origem":"almox", "observacao":"Retirada para preparo"})[0], 200)
        self.assertEqual(self.chamar(self.t["alm"], "POST", "/api/estoque/reposicao", {
            "estoque":"almox", "id_item":iid, "qtd":20, "origem":"cozinha",
            "observacao":"Devolução de 20 g não utilizados"})[0], 200)
        saldo = next(x for x in self.chamar(self.adm, "GET", "/api/estoque?estoque=almox")[1]["linhas"] if x["id_item"] == iid)["qtd"]
        self.assertEqual(saldo, 20)
        with closing(sv.conectar(self.db)) as c:
            mov = c.execute("SELECT origem,destino,observacao FROM movimentos WHERE id_item=? ORDER BY id DESC LIMIT 1", (iid,)).fetchone()
            self.assertEqual((mov["origem"], mov["destino"], mov["observacao"]),
                             ("cozinha", "almox", "Devolução de 20 g não utilizados"))
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("function filtrarEstoque()", html)
        self.assertIn("id=buscaEstoque", html)
        self.assertIn("id=categoriaEstoque", html)
        self.assertIn("async function salvarClassificacao(id)", html)

    def test_hierarquia_almox_cozinha_copa(self):
        def rep(t, org, q):
            return self.chamar(self.t[t], "POST", "/api/estoque/reposicao", {"id_item": 1, "qtd": q, "origem": org})[0]
        self.chamar(self.adm, "POST", "/api/estoque", {"estoque": "almox", "linhas": [{"id_item": 1, "qtd": 10}]})
        self.assertEqual(rep("coz", "cozinha", 1), 400)  # cozinha só recebe do almoxarifado
        self.assertEqual(rep("coz", "almox", 4), 200)
        self.assertEqual((self.qtd("almox"), self.qtd("cozinha")), (6, 4))
        self.assertEqual(rep("cop", "almox", 1), 400)  # cozinha ainda tem: pegar primeiro lá
        self.assertEqual(rep("cop", "cozinha", 4), 200)
        self.assertEqual(rep("cop", "almox", 2), 200)  # cozinha zerou: pode ir ao almoxarifado
        self.assertEqual((self.qtd("almox"), self.qtd("cozinha"), self.qtd("copa")), (4, 0, 6))
        self.assertEqual(rep("coz", "almox", 1), 200)  # cozinha recebe do almoxarifado
        self.assertEqual(rep("alm", "cozinha", 1), 200)  # devolução de sobra ao almoxarifado
        self.assertEqual((self.qtd("almox"), self.qtd("cozinha"), self.qtd("copa")), (4, 0, 6))
        self.assertEqual(rep("alm", "externo", 5), 200)
        self.assertEqual(self.qtd("almox"), 9)


    def test_migracao_normaliza_unidades_antigas_sem_alterar_conteudo_fisico(self):
        with tempfile.TemporaryDirectory() as pasta:
            banco = str(Path(pasta) / "mobile.db")
            sv.preparar_banco(banco)
            c = sv.conectar(banco)
            try:
                c.executemany(
                    "INSERT INTO itens(nome,unidade,embalagem_qtd,embalagem_un) VALUES(?,?,?,?)",
                    [("Produto kg", "pacote", 0.5, "kg"),
                     ("Produto L", "frasco", 1.5, "L"),
                     ("Produto mg", "sache", 250, "mg"),
                     ("Produto g", "pacote", 500, "g")],
                )
                sv.migrar(c)
                valores = {r["nome"]: (r["embalagem_qtd"], r["embalagem_un"])
                           for r in c.execute("SELECT nome,embalagem_qtd,embalagem_un FROM itens")}
                self.assertEqual(valores["Produto kg"], (500.0, "g"))
                self.assertEqual(valores["Produto L"], (1500.0, "ml"))
                self.assertEqual(valores["Produto mg"], (0.25, "g"))
                self.assertEqual(valores["Produto g"], (500.0, "g"))
            finally:
                c.close()

    def test_cadastro_mobile_apresenta_unidades_como_opcoes_diretas(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('name=ieu value="g"', html)
        self.assertIn('name=ieu value="ml"', html)
        self.assertIn('name=ieu value="un"', html)
        self.assertNotIn("select id=ieu", html)


    def test_todas_as_copeiras_compartilham_mapa_e_historico_identifica_autor(self):
        cop, cop2 = self.t["cop"], self.t["cop2"]
        mapa = self.chamar(cop, "GET", "/api/mapa?setor=2")[1]
        self.assertEqual(mapa["setor"]["id"], 2)
        leito_id = mapa["linhas"][0]["id_leito"]
        codigo, resultado = self.chamar(cop, "POST", "/api/mapa", {
            "setor": 2, "linhas": [{"id_leito": leito_id, "nome": "Paciente compartilhado - auditoria"}]
        })
        self.assertEqual(codigo, 200, resultado)
        leitura = self.chamar(cop2, "GET", "/api/mapa?setor=2")[1]
        linha = next(x for x in leitura["linhas"] if x["id_leito"] == leito_id)
        self.assertEqual(linha["nome"], "Paciente compartilhado - auditoria")
        self.assertEqual(linha["por_nome"], "cop")
        self.assertEqual(linha["por_perfil"], "copa")
        with closing(sv.conectar(self.db)) as c:
            historico = c.execute(
                "SELECT por_nome,por_perfil,origem,campos_alterados FROM mapa_historico "
                "WHERE id_leito=? ORDER BY id DESC LIMIT 1", (leito_id,)
            ).fetchone()
            self.assertIsNotNone(historico)
            self.assertEqual((historico["por_nome"], historico["por_perfil"], historico["origem"]),
                             ("cop", "copa", "mobile"))
            self.assertIn("nome", json.loads(historico["campos_alterados"]))
        ano_atual = sv.hoje()[:4]
        ranking = self.chamar(self.adm, "GET", "/api/admin/mapa/atividade?periodo=ano&ano=" + ano_atual)[1]
        self.assertGreaterEqual(ranking["total"], 1)
        self.assertIn("cop", [x["nome"] for x in ranking["ranking"]])
        self.assertEqual(self.chamar(cop, "GET", "/api/admin/mapa/atividade?periodo=ano&ano=" + ano_atual)[0], 403)


    def test_configuracoes_exibem_dois_qrs_e_compartilhamento(self):
        cfg = (Path(__file__).resolve().parents[1] / "configuracoes_ui.py").read_text(encoding="utf-8")
        servidor = (Path(__file__).resolve().parents[1] / "mobile" / "servidor.py").read_text(encoding="utf-8")
        self.assertIn("nutrilab-server", cfg)
        self.assertIn("/download/NutriLab-Mobile.apk", cfg)
        self.assertIn("WhatsApp", cfg)
        self.assertIn("mailto:", cfg)
        self.assertIn('u.path == "/download/NutriLab-Mobile.apk"', servidor)
        import qrcode
        qr = qrcode.QRCode()
        qr.add_data("http://192.168.0.10:8765")
        qr.make(fit=True)
        self.assertIsNotNone(qr.make_image().get_image())


    def test_pedido_almox_registra_recebimento_e_prazo_medio(self):
        data_recebimento = "2026-11-12"
        saldo_anterior = self.qtd("almox", data_recebimento)
        with mock.patch.object(sv, "agora_dt",
                               lambda: datetime(2026, 11, 10, 9, 0, tzinfo=sv.TZ)):
            cod, criado = self.chamar(self.adm, "POST", "/api/admin/almox/pedidos",
                                      {"id_item": 1, "qtd": 3, "fornecedor": "Fornecedor teste"})
        self.assertEqual(cod, 200, criado)
        pedido_id = criado["id"]
        cod, lista = self.chamar(self.adm, "GET", "/api/admin/almox/pedidos")
        self.assertEqual(cod, 200)
        self.assertEqual(next(p for p in lista["pedidos"] if p["id"] == pedido_id)["status"], "pendente")
        with mock.patch.object(sv, "agora_dt",
                               lambda: datetime(2026, 11, 12, 10, 0, tzinfo=sv.TZ)):
            cod, recebido = self.chamar(self.adm, "POST",
                                        "/api/admin/almox/pedidos/%d/receber" % pedido_id, {})
        self.assertEqual(cod, 200, recebido)
        self.assertEqual(self.qtd("almox", data_recebimento), saldo_anterior + 3)
        cod, prazos = self.chamar(self.adm, "GET", "/api/admin/almox/prazos")
        self.assertEqual(cod, 200, prazos)
        arroz = next(p for p in prazos["prazos"] if p["id_item"] == 1)
        self.assertEqual(arroz["pedidos_recebidos"], 1)
        self.assertAlmostEqual(arroz["prazo_medio_dias"], 2.0)
        self.assertEqual(arroz["pendentes"], 0)
        cod, negado = self.chamar(self.t["cop"], "GET", "/api/admin/almox/prazos")
        self.assertEqual(cod, 403)


    def test_imagem_de_orientacao_e_compartilhada_e_persiste_apos_atualizacao(self):
        orientacoes = self.chamar(self.adm, "GET", "/api/orientacoes")[1]["orientacoes"]
        dil = next(o for o in orientacoes if o["slug"] == "diluicao")
        # PNG mínimo conhecido; o servidor valida a assinatura e persiste o conteúdo no SQLite.
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/pZ8AAAAASUVORK5CYII="
        cod, resposta = self.chamar(self.adm, "POST", "/api/admin/orientacoes/imagem",
                                    {"id": dil["id"], "tipo": "image/png", "imagem_data": png})
        self.assertEqual(cod, 200, resposta)
        self.assertEqual(self.chamar(self.t["cop"], "POST", "/api/admin/orientacoes/imagem",
                                     {"id": dil["id"], "tipo": "image/png", "imagem_data": png})[0], 403)
        salvo = next(o for o in self.chamar(self.t["cop"], "GET", "/api/orientacoes")[1]["orientacoes"]
                     if o["slug"] == "diluicao")
        self.assertEqual((salvo["imagem_tipo"], salvo["imagem_data"]), ("image/png", png))
        # Reexecutar a preparação/migração simula uma atualização do servidor sem perder a mídia.
        sv.preparar_banco(self.db)
        depois = next(o for o in self.chamar(self.adm, "GET", "/api/orientacoes")[1]["orientacoes"]
                      if o["slug"] == "diluicao")
        self.assertEqual((depois["imagem_tipo"], depois["imagem_data"]), ("image/png", png))

    def test_upload_orientacao_rejeita_formato_invalido(self):
        dil = next(o for o in self.chamar(self.adm, "GET", "/api/orientacoes")[1]["orientacoes"]
                   if o["slug"] == "diluicao")
        cod, resposta = self.chamar(self.adm, "POST", "/api/admin/orientacoes/imagem",
                                    {"id": dil["id"], "tipo": "image/png", "imagem_data": "bm90LWEtcG5n"})
        self.assertEqual(cod, 400)
        self.assertIn("formato", resposta["erro"].lower())




    def test_mobile_tem_tema_persistente_configuracao_sequencial_e_texto_ajustavel(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("temaSelectHtml", html)
        self.assertIn("aplicaTemaMobile", html)
        self.assertIn("html[data-tema=escuro]", html)
        self.assertIn("html[data-tema=sistema]", html)
        self.assertIn("ETAPA 1", html)
        self.assertIn("Conectar o celular ao servidor", html)
        self.assertIn("Criar um usuário", html)
        self.assertIn("Gerenciar contas existentes", html)
        self.assertNotIn("colapsarCadastrosAdmin", html)
        self.assertIn("Estoque da cozinha", html)
        self.assertIn("aplicaEscalaTextoMobile", html)
        for grupo in ("titulos", "corpo", "rotulos", "controles", "auxiliar"):
            self.assertIn("campoEscalaTextoMobile('"+grupo+"'", html)
        self.assertIn("Ajuste fino do texto", html)
        self.assertIn("min=80 max=160 step=5", html)
        self.assertNotIn("document.body.style.zoom", html)
        self.assertNotIn("style.zoom", html)
        self.assertIn('name="avisoPerfil"', html)
        self.assertIn("estoque_cozinha", html)
        self.assertIn("estoque_almox", html)
        self.assertIn("function atualizarDestinoAviso", html)




    def test_escalas_clinicas_sao_incluidas_no_apk_e_carregadas_sem_internet(self):
        raiz = Path(__file__).resolve().parents[1]
        nomes = (
            "escala_aceitacao_alimentar.jpeg",
            "escala_bristol.jpeg",
            "escala_urina_armstrong.png",
        )
        for nome in nomes:
            self.assertTrue((raiz / "mobile" / "static" / nome).is_file(), nome)
        java = (raiz / "mobile" / "android" / "app" / "src" / "br" / "nutrilab" / "mobile" / "MainActivity.java").read_text(encoding="utf-8")
        build = (raiz / "tools" / "mobile" / "build_apk_ci.py").read_text(encoding="utf-8")
        bat = (raiz / "scripts" / "build" / "mobile" / "Gerar_APK.bat").read_text(encoding="utf-8")
        for nome in nomes:
            self.assertIn(nome, java)
            self.assertIn(nome, build)
            self.assertIn(nome, bat)
        self.assertIn("shouldInterceptRequest", java)
        self.assertIn("if (caminho != null)", java)
        self.assertNotIn("if (offlineMode && caminho != null)", java)
        self.assertIn("assets/static/{nome}", build)



    def test_documento_copa_e_visitas_tem_permissoes_e_campos_separados(self):
        with closing(sv.conectar(self.db)) as conexao:
            linha = sv.linhas_mapa(conexao, 1, sv.hoje())[0]
        linha.update({
            "ocupado": 1,
            "nome": "Paciente Documento Sintético",
            "dieta": "Hipossódica",
            "via": "Oral",
            "consistencia": "Pastosa",
            "sexo": "H",
            "cor": "B",
            "diagnostico": "Diagnóstico sintético",
            "pref_sim": "Aceita frutas",
            "pref_nao": "Não oferecer leite",
            "acompanhante": 1,
            "suplementos": [],
            "visita": {
                "alergias_intolerancias": "Alergia sintética a ovo",
                "aj_cm": 52,
                "peso_kg": 62,
                "meta_kcal": 1800,
                "meta_proteina_g": 90,
                "meta_hidrica_ml": 1900,
                "edema": "Ausente",
                "ascite": "Ausente",
            },
        })
        codigo, resposta = self.chamar(self.adm, "POST", "/api/mapa", {
            "setor": 1, "linhas": [linha],
        })
        self.assertEqual(codigo, 200, resposta)
        # O administrador trabalha em rascunho; publique explicitamente para
        # que o mapa operacional da Copa receba o novo snapshot.
        codigo, publicado = self.chamar(self.adm, "POST", "/api/nutri/publicar", {"setor": 1})
        self.assertEqual(codigo, 200, publicado)

        codigo, copa = self.chamar(self.t["cop"], "GET", "/api/mapa/visualizacao?tipo=copeiras")
        self.assertEqual(codigo, 200, copa)
        paciente_copa = next(
            x for setor in copa["setores"] for x in setor["linhas"]
            if x["paciente"] == "Paciente Documento Sintético"
        )
        self.assertEqual(paciente_copa["dieta"], "Pastosa")
        self.assertIn("Alergia sintética a ovo", paciente_copa["alergias"])
        self.assertEqual(paciente_copa["aversoes"], "Não oferecer leite")
        for campo_clinico in ("diagnostico", "sexo_cor", "antropometria", "metas"):
            self.assertNotIn(campo_clinico, paciente_copa)

        codigo, visitas = self.chamar(self.adm, "GET", "/api/mapa/visualizacao?tipo=visitas")
        self.assertEqual(codigo, 200, visitas)
        paciente_visitas = next(
            x for setor in visitas["setores"] for x in setor["linhas"]
            if x["paciente"] == "Paciente Documento Sintético"
        )
        self.assertIn("Diagnóstico sintético", paciente_visitas["diagnostico"])
        self.assertIn("52 cm", paciente_visitas["antropometria"])
        self.assertIn("1.800 kcal/dia", paciente_visitas["metas"])

        for token, tipo in (
            (self.t["cop"], "visitas"),
            (self.t["alm"], "copeiras"),
            (self.t["alm"], "visitas"),
            (self.t["nut"], "copeiras"),
        ):
            codigo, erro = self.chamar(
                token, "GET", "/api/mapa/visualizacao?tipo=" + tipo
            )
            self.assertEqual(codigo, 403, erro)

        codigo, _ = self.chamar(self.t["nut"], "GET", "/api/mapa/visualizacao?tipo=visitas")
        self.assertEqual(codigo, 200)

    def test_pdf_e_xlsx_de_mapas_e_movimentacoes_mensais(self):
        from pathlib import Path

        mes_atual = sv.hoje()[:7]
        raiz = Path(self.tmp.name) / "Exportações"
        with mock.patch.object(
            sv.exportacoes.caminhos_app, "diretorio_exportacoes",
            return_value=raiz,
        ):
            for token, tipo in ((self.t["cop"], "copeiras"), (self.adm, "visitas")):
                for formato, mime, assinatura in (
                    ("pdf", "application/pdf", b"%PDF-"),
                    ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"PK"),
                ):
                    pedido = urllib.request.Request(
                        self.base + "/api/mapa/visualizacao/" + formato + "?tipo=" + tipo,
                        headers={"Authorization": "Bearer " + token},
                    )
                    with urllib.request.urlopen(pedido, timeout=10) as resposta:
                        arquivo = resposta.read()
                        self.assertEqual(resposta.status, 200)
                        self.assertTrue(resposta.headers.get("Content-Type", "").startswith(mime))
                        self.assertTrue(arquivo.startswith(assinatura))

            self.assertEqual(self.chamar(self.t["alm"], "POST", "/api/estoque/reposicao", {
                "estoque": "almox", "id_item": 1, "qtd": 2, "origem": "externo",
                "observacao": "Entrada de teste para relatório",
            })[0], 200)
            self.assertEqual(self.chamar(self.t["alm"], "POST", "/api/estoque/saida", {
                "estoque": "almox", "id_item": 1, "qtd": 1,
                "observacao": "Saída de teste para relatório",
            })[0], 200)
            for formato, mime, assinatura in (
                ("pdf", "application/pdf", b"%PDF-"),
                ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"PK"),
            ):
                pedido = urllib.request.Request(
                    self.base + "/api/almox/retiradas/" + formato + "?mes=" + mes_atual,
                    headers={"Authorization": "Bearer " + self.t["alm"]},
                )
                with urllib.request.urlopen(pedido, timeout=10) as resposta:
                    arquivo = resposta.read()
                    self.assertEqual(resposta.status, 200)
                    self.assertTrue(resposta.headers.get("Content-Type", "").startswith(mime))
                    self.assertTrue(arquivo.startswith(assinatura))

        self.assertTrue((raiz / "Mapas" / "Copeiras" / ("Mapa_Copeiras_" + sv.hoje() + ".pdf")).is_file())
        self.assertTrue((raiz / "Mapas" / "Copeiras" / ("Mapa_Copeiras_" + sv.hoje() + ".xlsx")).is_file())
        self.assertTrue((raiz / "Mapas" / "Visitas nutricionais" / ("Mapa_Visitas_Nutricionais_" + sv.hoje() + ".pdf")).is_file())
        self.assertTrue((raiz / "Mapas" / "Visitas nutricionais" / ("Mapa_Visitas_Nutricionais_" + sv.hoje() + ".xlsx")).is_file())
        self.assertTrue((raiz / "Almoxarifado" / "Movimentações" / ("Movimentacoes_Almoxarifado_Mobile_" + mes_atual + ".pdf")).is_file())
        self.assertTrue((raiz / "Almoxarifado" / "Movimentações" / ("Movimentacoes_Almoxarifado_Mobile_" + mes_atual + ".xlsx")).is_file())

        codigo, dados = self.chamar(self.t["alm"], "GET", "/api/almox/retiradas?mes=" + mes_atual)
        self.assertEqual(codigo, 200, dados)
        self.assertEqual(dados["mes"], mes_atual)
        self.assertTrue({"Entrada", "Saída"}.issubset({x["tipo"] for x in dados["movimentos"]}))
        codigo, erro = self.chamar(self.t["cop"], "GET", "/api/almox/retiradas?mes=" + mes_atual)
        self.assertEqual(codigo, 403, erro)


    def test_csv_do_relatorio_mobile_e_salvo_na_pasta_central(self):
        from pathlib import Path

        raiz = Path(self.tmp.name) / "Exportações"
        dia = sv.hoje()
        url = (
            self.base + "/api/refeicoes/relatorio/exportar.csv"
            + "?setor=1&inicio=" + dia + "&fim=" + dia
        )
        pedido = urllib.request.Request(
            url, headers={"Authorization": "Bearer " + self.adm}
        )
        with mock.patch.object(
            sv.exportacoes.caminhos_app, "diretorio_exportacoes",
            return_value=raiz,
        ):
            with urllib.request.urlopen(pedido, timeout=10) as resposta:
                csv = resposta.read().decode("utf-8-sig")
                self.assertEqual(resposta.status, 200)
                self.assertTrue(resposta.headers.get("Content-Type", "").startswith("text/csv"))
        self.assertIn("Paciente", csv)
        arquivos = list((raiz / "Refeições e consumo").glob("*.csv"))
        self.assertEqual(len(arquivos), 1)
        self.assertIn(dia, arquivos[0].name)
        self.assertGreater(arquivos[0].stat().st_size, 0)


class MobileVisitaCopaContratoTest(unittest.TestCase):
    def test_formulario_admin_mantem_ordem_clinica_e_opcoes_de_selecao_rapida(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        formulario = html.split("const leito=(l,P,propostas=[])=>", 1)[1].split("\nfunction libera(b){", 1)[0]
        sequencia = (
            "<b>Sexo</b>", "<b>Cor</b>", "class=ac", "Via de alimentação",
            "Consistência", "<b>Características da dieta</b>", "class=\"ps auto-grow\"",
            "class=\"pn auto-grow\"", "Alergias e intolerâncias", "${visitaHtml(l)}",
        )
        posicoes = [formulario.index(texto) for texto in sequencia]
        self.assertEqual(posicoes, sorted(posicoes))
        self.assertIn("type=radio class=sexo", formulario)
        self.assertIn("type=radio class=cor", formulario)
        self.assertNotIn("Tipo de dieta", formulario)
        self.assertNotIn("v-tipo-dieta", formulario)
        visita = html.split("function visitaHtml(l){", 1)[1].split("\nfunction acompanhamentoHtml(l){", 1)[0]
        titulos = (
            "1. Triagem nutricional", "2. Suplementação", "acompanhamentoHtml(l)",
            "4. Antropometria", "Curvas de crescimento da OMS", "Metas nutricionais",
        )
        posicoes = [visita.index(texto) for texto in titulos]
        self.assertEqual(posicoes, sorted(posicoes))
        acompanhamento = html.split("function acompanhamentoHtml(l){", 1)[1].split("\nconst ALTURA_CHUMLEA_MOBILE", 1)[0]
        self.assertIn('type=radio class=v-fi-estado', acompanhamento)
        self.assertIn("> Presente</label>", acompanhamento)
        self.assertIn("> Ausente</label>", acompanhamento)

    def test_copa_exibe_somente_campos_operacionais_do_xlsx(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("function leitoCopaHtml(l,P=[])", html)
        bloco = html.split("function leitoCopaHtml(l,P=[]){", 1)[1].split("const leito=", 1)[0]
        for campo in ("Dieta base", "Características da dieta", "Alergias e intolerâncias",
                      "Aversões", "Preferências", "Suplementos", "Acompanhante"):
            self.assertIn(campo, bloco)
        self.assertIn("const campoNome=ocupado", bloco)
        self.assertIn("Paciente (nome)", bloco)
        self.assertIn("input type=text class=nm maxlength=120", bloco)
        self.assertIn("const conteudoPaciente=campoNome+", bloco)
        self.assertIn("suplementosCopaHtml(l,P)", bloco)
        self.assertIn("l.dieta", bloco)
        self.assertIn("dietaCaracteristica", bloco)
        for proibido in ("Diagnóstico", "Sexo", "Cor", "Visita clínica", "NRS-2002",
                          "Curvas de crescimento", "Alterações clínicas devem ser realizadas"):
            self.assertNotIn(proibido, bloco)
        self.assertIn("caracteristicas_copa_json", bloco)
        self.assertIn("água misturada não informada", bloco)
        self.assertIn("água separada não informada", bloco)
        self.assertIn("S.u?.perfil==='copa'?leitoCopaHtml(l,P)", html)
        self.assertIn("Acompanhante", bloco)
        self.assertIn("Possui acompanhante", bloco)
        self.assertIn("Idade (anos)", bloco)
        self.assertLess(bloco.index("Idade (anos)"), bloco.index("Possui acompanhante"))
        self.assertNotIn("Tipo da dieta", bloco)
        self.assertNotIn("hidden('di'", bloco)
        self.assertNotIn("hidden('dg'", bloco)
        coleta = html.split("const coleta=(raiz=document)=>", 1)[1].split("\\nasync function vMenuDia()", 1)[0]
        self.assertIn("temDadosParciais", coleta)
        self.assertIn(".copa-sup-add:checked", coleta)
        self.assertIn("Informe o nome do paciente antes de salvar", coleta)
        self.assertIn("dieta:S.u?.perfil==='copa'?undefined", coleta)
        self.assertIn("diagnostico:S.u?.perfil==='copa'?undefined", coleta)
        self.assertIn("Via de alimentação", bloco)
        self.assertIn("Consistência", bloco)
        self.assertIn("Preferências", bloco)
        self.assertIn("Aversões — não oferecer", bloco)
        self.assertIn("Alergias e intolerâncias", bloco)
        self.assertIn("Infecção no trato urinário (ITU)", bloco)
        suplemento_copa = html.split("function suplementosCopaHtml(l,P=[]){", 1)[1].split("\\nfunction textoDoseSuplemento", 1)[0]
        for campo in ("copa-sup-volume", "copa-sup-fruta", "copa-sup-diluido", "copa-sup-ref", "copa-sup-agua"):
            self.assertIn(campo, suplemento_copa)

    def test_visita_administrador_disponibiliza_estimativas_aj_pb_e_correcao_antropometrica(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        for campo in ("v-aj", "v-pb", "v-peso", "v-altura", "v-edema", "v-ascite",
                      "v-amputacao", "v-antropometria-nao-realizada", "v-motivo-antropometria",
                      "v-peso-metodo", "v-altura-metodo", "v-peso-medido-em"):
            self.assertIn(campo, html)
        for funcao in ("calcularAvaliacaoMobile", "calcularMetaHidricaMobile"):
            self.assertIn("function " + funcao, html)
        for coeficiente in ("0.68,2.64,-50.08", "1.19,3.21,-86.82", "64.19,2.02,-0.04"):
            self.assertIn(coeficiente, html)
        self.assertIn("peso nutricional corrigido", html)
        self.assertIn("IMC com peso corrigido", html)

    def test_visita_administrador_disponibiliza_drc_meta_hidrica_e_itu(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        for campo in ("v-drc-estagio", "v-hemodialise", "v-diurese-24h",
                      "v-ingestao-hidrica", "v-meta-hidrica", "v-meta-hidrica-json",
                      "v-fator-hidrico", "v-itu"):
            self.assertIn(campo, html)
        self.assertIn("if(drc)", html)
        self.assertIn("sem hemodiálise, não é restrição universal da DRC", html)
        self.assertIn("500+diurese", html.replace(" ", ""))
        self.assertIn("não é restrição universal da DRC", html)
        self.assertIn("data-meta-hidrica-nao-drc", html)
        self.assertIn("fator_ml_kg:drc?null:fator", html)
        self.assertIn("peso_considerado_kg:drc?null:peso", html)
        self.assertIn("25,30,35,40", html.replace(" ", ""))

    def test_coleta_visita_envia_campos_novos_para_o_servidor(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        inicio = html.index("function coletaVisita(card)")
        fim = html.index("\nasync function abrirCurvasOms", inicio)
        coleta = html[inicio:fim]
        for campo in ("alergias_intolerancias", "antropometria_nao_realizada",
                      "motivo_antropometria_nao_realizada", "edema:texto", "ascite:texto",
                      "amputacoes_json", "drc_estagio", "hemodialise", "diurese_24h_ml",
                      "ingestao_hidrica_ml", "meta_hidrica_ml", "meta_hidrica_json",
                      "avaliacao_json", "caracteristicas_copa_json", "itu"):
            self.assertIn(campo, coleta)

    def test_servidor_valida_e_serializa_campos_clinicos_estruturados(self):
        import mobile.servidor as servidor
        visita = servidor._normalizar_visita({
            "alergias_intolerancias": "Leite",
            "antropometria_nao_realizada": True,
            "motivo_antropometria_nao_realizada": "Recusa",
            "edema": "+ tornozelo (1 kg)",
            "ascite": "Moderada (6 kg)",
            "amputacoes_json": {"Mão": 1, "Pé": 0},
            "drc_estagio": "G5D", "hemodialise": True,
            "diurese_24h_ml": 350, "ingestao_hidrica_ml": 900,
            "meta_hidrica_ml": 850,
            "meta_hidrica_json": {"metodo": "Hemodiálise: 500 mL + diurese de 24h"},
            "caracteristicas_copa_json": ["Hipossódica"], "itu": True,
        })
        self.assertEqual(visita["alergias_intolerancias"], "Leite")
        self.assertTrue(visita["antropometria_nao_realizada"])
        self.assertEqual(visita["edema"], "+ tornozelo (1 kg)")
        self.assertEqual(visita["ascite"], "Moderada (6 kg)")
        self.assertEqual(json.loads(visita["amputacoes_json"]), {"Mão": 1, "Pé": 0})
        self.assertEqual(visita["drc_estagio"], "G5D")
        self.assertEqual(visita["diurese_24h_ml"], 350)
        self.assertEqual(visita["meta_hidrica_ml"], 850)
        self.assertEqual(json.loads(visita["meta_hidrica_json"])["metodo"], "Hemodiálise: 500 mL + diurese de 24h")
        self.assertEqual(json.loads(visita["caracteristicas_copa_json"]), ["Hipossódica"])
        self.assertTrue(visita["itu"])
        with self.assertRaises(servidor.Erro):
            servidor._normalizar_visita({"antropometria_nao_realizada": True})
        with self.assertRaises(servidor.Erro):
            servidor._normalizar_visita({"drc_estagio": "G6"})
        with self.assertRaises(servidor.Erro):
            servidor._normalizar_visita({"diurese_24h_ml": 20000})
        with self.assertRaises(servidor.Erro):
            servidor._normalizar_visita({"edema": "edema muito grave"})
        with self.assertRaises(servidor.Erro):
            servidor._normalizar_visita({"amputacoes_json": {"Mão": 3}})
        with self.assertRaises(servidor.Erro):
            servidor._normalizar_visita({"meta_hidrica_json": {"fator_ml_kg": 38}})
        with self.assertRaises(servidor.Erro):
            servidor._normalizar_visita({"meta_hidrica_json": ["objeto inválido"]})
        with self.assertRaises(servidor.Erro):
            servidor._normalizar_visita({
                "meta_hidrica_json": {"drc": True, "fator_ml_kg": 35}
            })
        visita_drc = servidor._normalizar_visita({
            "meta_hidrica_json": {
                "drc": True, "fator_ml_kg": None, "meta_ml_dia": 900,
                "metodo": "DRC — 500 mL + diurese de 24 h",
            }
        })
        self.assertIsNotNone(visita_drc["meta_hidrica_json"])


    def test_visita_nutricional_segue_fluxo_e_metas_ao_final(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        visita = html.split("function visitaHtml(l){", 1)[1].split("\nfunction acompanhamentoHtml(l){", 1)[0]
        titulos = ("1. Triagem nutricional", "2. Suplementação", "acompanhamentoHtml(l)",
                   "4. Antropometria", "Curvas de crescimento da OMS", "Metas nutricionais")
        for titulo in titulos:
            self.assertIn(titulo, visita)
        self.assertEqual([visita.index(t) for t in titulos], sorted(visita.index(t) for t in titulos))
        self.assertNotIn("v-tipo-dieta", visita)
        self.assertIn("Não substitui o diagnóstico médico", visita)
        self.assertIn("class=v-meta-kcal", visita)
        self.assertIn("class=v-meta-ptn", visita)
        self.assertIn("class=v-meta-hidrica", visita)
        self.assertIn("class=v-meta-fibras", visita)
        self.assertLess(visita.index("class=v-meta-hidrica"), visita.index("class=v-meta-fibras"))
        acompanhamento = html.split("function acompanhamentoHtml(l){", 1)[1].split("\nconst ALTURA_CHUMLEA_MOBILE", 1)[0]
        self.assertIn("3. Acompanhamento e escalas", acompanhamento)
        self.assertIn("Os dados já registrados foram carregados", visita)
        self.assertIn(".visita-clinica{background:#edf5ef", html)
        self.assertIn(".visita-acompanhamento{background:#f1f6f1", html)

    def test_visualizador_mobile_usa_documento_remoto_gestos_e_exportacao_android(self):
        raiz = Path(__file__).resolve().parents[1]
        html = (raiz / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        java = (raiz / "mobile" / "android" / "app" / "src" / "br" / "nutrilab" / "mobile" / "MainActivity.java").read_text(encoding="utf-8")
        servidor = (raiz / "mobile" / "servidor.py").read_text(encoding="utf-8")
        for termo in (
            "function abrirDocumentoMapa(tipo)", "function fecharDocumentoMapa()",
            "function exportarDocumentoMapa(formato='pdf')", "touch-action:pan-x pan-y",
            "mapa-documento-zoom-canvas", "mapa-documento-zoom-controles",
            "flex-wrap:wrap;align-items:center;justify-content:flex-end", "padding:8px 8px 112px",
            "function configurarGestosPinchaDocumentoMapa()", "touchstart", "touchmove",
            "evento.preventDefault()", "function ajustarZoomDocumentoMapa(delta)",
            "mapaDocumentoAcoes", "data-tipo=copeiras", "data-tipo=visitas",
            "Documentos remotos são efêmeros", "const rota='/api/mapa/visualizacao/'+(xlsx?'xlsx':'pdf')+'?tipo='",
        ):
            self.assertIn(termo, html)
        for termo in (
            '"/api/mapa/visualizacao"', '"/api/mapa/visualizacao/pdf"',
            'perfil not in ("admin", "copa")',
            'perfil not in ("admin", "nutricionista")',
            "exportar_pdf_mapa_mobile",
        ):
            self.assertIn(termo, servidor)
        self.assertIn("setOrientacaoMapa", java)
        self.assertIn("Intent.ACTION_CREATE_DOCUMENT", java)
        self.assertIn("public void salvarPdf", java)
        self.assertIn("SALVAR_PDF", java)
        self.assertIn("setBuiltInZoomControls(true)", java)
        self.assertIn("public void salvarArquivo(String nome, String mime, String base64)", java)
        self.assertIn('"text/csv"', java)
        self.assertIn('"application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"', java)
        self.assertIn('String mimeXlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";', java)
        self.assertIn('extensoes.put(mimeXlsx, ".xlsx");', java)
        self.assertIn("private boolean conteudoEhXlsx(byte[] conteudo)", java)
        self.assertIn("O NutriLab exporta planilhas no formato XLSX", java)
        self.assertNotIn('extensoes.put("application/vnd.ms-excel", ".xls")', java)
        self.assertIn("/api/refeicoes/relatorio/exportar.csv", html)
        self.assertIn("/api/refeicoes/relatorio/exportar.csv", servidor)

    def test_cadastros_nao_concentra_rotinas_de_estoque_e_vEstoque_reune_fluxos(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        cadastros = html.split("async function vCad(){", 1)[1].split("\nfunction atualizarPerfilCadastro", 1)[0]
        estoque = html.split("async function vEstoque(){", 1)[1].split("\nfunction filtrarEstoque()", 1)[0]
        self.assertNotIn("Pedidos e acompanhamento de insumos", cadastros)
        self.assertNotIn("Cadastrar itens do Almoxarifado", cadastros)
        self.assertIn("painelCadastroItensEstoqueMobile()", estoque)
        self.assertIn("estoque_almox", html)
        self.assertIn("const estoquePadraoPerfil={copa:'copa',estoque_cozinha:'cozinha',estoque_almox:'almox'}", html)
        self.assertIn("Registrar entrada/transferência", estoque)
        self.assertIn("Registrar saída e atualizar saldo", estoque)
        self.assertIn("function painelPedidosEstoqueMobile()", html)
        self.assertIn("const novoItem=tenta", html)
        self.assertIn("const registrarSaidaEstoqueMobile=tenta", html)

    def test_copa_refeicoes_tem_fluxo_somente_de_status_por_setor(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        copa = html.split("async function vRefCopa(){", 1)[1].split("\nasync function vRef(){", 1)[0]
        self.assertIn("S.setores", copa)
        self.assertIn("api('/api/refeicoes/status?setor=", copa)
        self.assertIn("filter(p=>String(p.via||'').trim().toLowerCase()==='oral')", copa)
        self.assertIn("via oral", copa)
        self.assertIn("data-setor", copa)
        self.assertIn("data-data", copa)
        self.assertIn("Salvar refeições deste paciente", copa)
        for campo_restrito in ("Consumo (%)", "Observação", "Preço por porção", "Refeições de funcionários", "Contagem geral"):
            self.assertNotIn(campo_restrito, copa)
        self.assertIn("if(S.u?.perfil==='copa')return vRefCopa()", html)

    def test_relatorio_mensal_almoxarifado_substitui_atalho_de_mapa_no_perfil(self):
        raiz = Path(__file__).resolve().parents[1]
        html = (raiz / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        servidor = (raiz / "mobile" / "servidor.py").read_text(encoding="utf-8")
        exportador = (raiz / "mapa_export.py").read_text(encoding="utf-8")
        self.assertIn("function painelRetiradasMesHtml()", html)
        self.assertIn("PDF de entradas e saídas", html)
        self.assertIn("XLSX de entradas e saídas", html)
        self.assertIn("if(!/^\\d{4}-(0[1-9]|1[0-2])$/.test(mes))", html)
        self.assertIn("baixarXlsxRetiradasMobile", html)
        painel = html.split("function painelRetiradasMesHtml(){", 1)[1].split("\nasync function baixarPdfRetiradasMobile", 1)[0]
        self.assertIn("!['admin','estoque_almox'].includes(S.u?.perfil)", painel)
        self.assertNotIn("S.est!=='almox'", painel)
        self.assertIn("Relatório mensal do Almoxarifado", painel)
        self.assertIn('"/api/almox/retiradas/pdf"', servidor)
        self.assertIn("def exportar_pdf_retiradas_mobile(", exportador)
        self.assertIn("def exportar_xlsx_retiradas_mobile(", exportador)



    def test_documentos_mobile_exibem_acoes_apos_carregar_e_preservam_nome_xlsx(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        abrir = html.split("async function abrirDocumentoMapa(tipo){", 1)[1].split("\nfunction fecharDocumentoMapa", 1)[0]
        exportar = html.split("async function exportarDocumentoMapa(formato='pdf'){", 1)[1].split("\ndocument.addEventListener('keydown'", 1)[0]
        self.assertIn("acoes.hidden=false", abrir)
        self.assertIn("acoes.hidden=true", abrir)
        self.assertNotIn("mapaDocumentoConteudo')?.addEventListener('click'", html)
        self.assertIn("Mapa_Visitas_Nutricionais_", exportar)
        self.assertIn("'.xlsx'", exportar)

    def test_acompanhamento_separado_mantem_funcao_intestinal_itu_e_coleta(self):
        html = (Path(__file__).resolve().parents[1] / "mobile" / "static" / "index.html").read_text(encoding="utf-8")
        funcao = html.split("function atualizaFuncaoIntestinal(el){", 1)[1].split("\nfunction coletaVisita(card){", 1)[0]
        coleta = html.split("function coletaVisita(card){", 1)[1].split("\nasync function abrirCurvasOms", 1)[0]
        self.assertIn("card.querySelector('.v-fi-estado:checked')", funcao)
        self.assertIn("card.querySelector('.v-fi-freq')", funcao)
        self.assertIn("card.querySelector('.v-fi-dias')", funcao)
        self.assertIn("fi_estado:marcado('fi-estado')", coleta)
        self.assertIn("fi_diarreica:!!card.querySelector('.v-fi-diarreica')?.checked", coleta)
        self.assertIn("itu:!!card.querySelector('.v-itu')?.checked", coleta)
        self.assertIn("marcaCaracteristicaAutomatica(card,'constipante'", funcao)
        self.assertIn("marcaCaracteristicaAutomatica(card,'laxativa'", funcao)

if __name__ == "__main__":
    unittest.main()
