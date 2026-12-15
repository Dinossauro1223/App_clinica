import tempfile
import unittest
from contextlib import closing
from pathlib import Path
import mapa_db

class TestCamposMedidaSuplemento(unittest.TestCase):
    def test_catalogo_persiste_gramas_e_rotulo_da_medida(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho=str(Path(pasta)/"mapa.db")
            mapa_db.inicializar(caminho)
            identificador=mapa_db.salvar_suplemento(caminho,{
                "nome":"Suplemento teste de medidas","modulo":"Outro",
                "emb_qtd":"500","emb_un":"g","gramas_por_medida":"5",
                "rotulo_medida":"medida dosadora",
            })
            itens=mapa_db.listar_suplementos(caminho,apenas_ativos=True)
            item=next(x for x in itens if int(x["id_suplemento"])==int(identificador))
            self.assertEqual(float(item["gramas_por_medida"]),5.0)
            self.assertEqual(item["rotulo_medida"],"medida dosadora")

    def test_snapshot_tem_colunas_de_progressao_e_justificativas(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho=str(Path(pasta)/"mapa.db")
            mapa_db.inicializar(caminho)
            with closing(mapa_db.conectar(caminho)) as conexao:
                colunas={linha[1] for linha in conexao.execute("PRAGMA table_info(Mapa_Registro_Suplementos)")}
            for campo in ("gramas_por_medida","rotulo_medida","progressao_autorizada",
                          "volume_anterior_ml","motivo_regressao","motivo_substituicao","suplemento_anterior",
                          "fabricante_snapshot","apresentacao_snapshot","preco_embalagem_snapshot",
                          "emb_qtd_snapshot","emb_un_snapshot","fonte_ficha_snapshot","url_ficha_snapshot",
                          "consultado_em_snapshot","versao_ficha_snapshot","preco_fonte_snapshot",
                          "preco_vigente_em_snapshot"):
                self.assertIn(campo,colunas)

    def test_copiar_mapa_preserva_medidas_e_justificativas_de_suplemento(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = str(Path(pasta) / "mapa.db")
            mapa_db.inicializar(caminho)
            with closing(mapa_db.conectar(caminho)) as conexao:
                leito = conexao.execute(
                    "SELECT id_leito FROM Mapa_Leitos ORDER BY id_leito LIMIT 1"
                ).fetchone()
                self.assertIsNotNone(leito)
                cursor = conexao.execute(
                    "INSERT INTO Mapa_Registros (data, id_leito, nome_paciente) VALUES (?, ?, ?)",
                    ("2026-12-09", leito["id_leito"], "Paciente Teste"),
                )
                conexao.execute(
                    """INSERT INTO Mapa_Registro_Suplementos
                       (id_registro, nome, unidade, qtd_dia, gramas_por_medida, rotulo_medida,
                        fabricante_snapshot, apresentacao_snapshot, preco_embalagem_snapshot,
                        emb_qtd_snapshot, emb_un_snapshot, fonte_ficha_snapshot, url_ficha_snapshot,
                        consultado_em_snapshot, versao_ficha_snapshot, preco_fonte_snapshot,
                        preco_vigente_em_snapshot, progressao_autorizada, volume_anterior_ml,
                        motivo_regressao, motivo_substituicao, suplemento_anterior)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (cursor.lastrowid, "Fórmula teste", "g", 50, 5, "medida dosadora",
                     "Fabricante X", "Lata 400 g", 64.0, 400, "g", "Ficha técnica X",
                     "https://example.org/x.pdf", "2026-12-10", "Rev 1", "NF 001", "2026-12-01",
                     1, 150, "intolerância", "troca de fórmula", "Fórmula anterior"),
                )
                conexao.commit()

            self.assertEqual(mapa_db.copiar_mapa(caminho, "2026-12-09", "2026-12-10"), 1)
            with closing(mapa_db.conectar(caminho)) as conexao:
                copiado = conexao.execute(
                    """SELECT S.gramas_por_medida, S.rotulo_medida, S.fabricante_snapshot,
                              S.apresentacao_snapshot, S.preco_embalagem_snapshot, S.emb_qtd_snapshot,
                              S.emb_un_snapshot, S.fonte_ficha_snapshot, S.url_ficha_snapshot,
                              S.consultado_em_snapshot, S.versao_ficha_snapshot, S.preco_fonte_snapshot,
                              S.preco_vigente_em_snapshot, S.progressao_autorizada,
                              S.volume_anterior_ml, S.motivo_regressao, S.motivo_substituicao,
                              S.suplemento_anterior
                       FROM Mapa_Registro_Suplementos S
                       JOIN Mapa_Registros R ON R.id_registro=S.id_registro
                       WHERE R.data=?""",
                    ("2026-12-10",),
                ).fetchone()
            self.assertIsNotNone(copiado)
            self.assertEqual(copiado["gramas_por_medida"], 5)
            self.assertEqual(copiado["rotulo_medida"], "medida dosadora")
            self.assertEqual(copiado["fabricante_snapshot"], "Fabricante X")
            self.assertEqual(copiado["apresentacao_snapshot"], "Lata 400 g")
            self.assertEqual(copiado["preco_embalagem_snapshot"], 64.0)
            self.assertEqual(copiado["emb_qtd_snapshot"], 400)
            self.assertEqual(copiado["emb_un_snapshot"], "g")
            self.assertEqual(copiado["fonte_ficha_snapshot"], "Ficha técnica X")
            self.assertEqual(copiado["url_ficha_snapshot"], "https://example.org/x.pdf")
            self.assertEqual(copiado["consultado_em_snapshot"], "2026-12-10")
            self.assertEqual(copiado["versao_ficha_snapshot"], "Rev 1")
            self.assertEqual(copiado["preco_fonte_snapshot"], "NF 001")
            self.assertEqual(copiado["preco_vigente_em_snapshot"], "2026-12-01")
            self.assertEqual(copiado["progressao_autorizada"], 1)
            self.assertEqual(copiado["volume_anterior_ml"], 150)
            self.assertEqual(copiado["motivo_regressao"], "intolerância")
            self.assertEqual(copiado["motivo_substituicao"], "troca de fórmula")
            self.assertEqual(copiado["suplemento_anterior"], "Fórmula anterior")


class TestCandidatosVariantesSuplementos(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.db = str(Path(self.pasta.name) / "mapa.db")
        mapa_db.inicializar(self.db)

    def tearDown(self):
        self.pasta.cleanup()

    def _candidato(self, nome):
        return next(
            item for item in mapa_db.listar_candidatos_suplementos(self.db)
            if item["nome_origem"] == nome
        )

    def test_seed_de_candidatos_e_idempotente_e_preserva_grafias(self):
        candidatos = mapa_db.listar_candidatos_suplementos(self.db)
        nomes = [item["nome_origem"] for item in candidatos]
        self.assertEqual(len(nomes), 30)
        self.assertEqual(len(nomes), len(set(nomes)))
        self.assertIn("Diben 1.5 (SF)", nomes)
        self.assertIn("Diben 1,5 (SF)", nomes)
        self.assertEqual({item["situacao"] for item in candidatos}, {"pendente"})

        mapa_db.inicializar(self.db)
        novamente = mapa_db.listar_candidatos_suplementos(self.db)
        self.assertEqual(len(novamente), 30)
        self.assertEqual(
            [item["nome_origem"] for item in novamente],
            nomes,
        )

    def test_criar_por_candidato_gera_ficha_vazia_e_inativa(self):
        candidato = self._candidato("Diason 1.0")
        identificador = mapa_db.criar_suplemento_pendente_por_candidato(
            self.db, candidato["id_candidato"]
        )
        produto = next(
            item for item in mapa_db.listar_suplementos(self.db, apenas_ativos=False)
            if item["id_suplemento"] == identificador
        )
        self.assertEqual(produto["nome"], "Diason 1.0")
        self.assertEqual(produto["ativo"], 0)
        self.assertEqual(produto["modulo"], "Outro")
        for campo in (
            "fabricante", "apresentacao", "emb_qtd", "preco", "kcal_100",
            "ptn_100", "lip_100", "carb_100", "sod_100", "url_ficha",
        ):
            self.assertIsNone(produto[campo])
        atualizado = self._candidato("Diason 1.0")
        self.assertEqual(atualizado["situacao"], "ficha_pendente")
        self.assertEqual(atualizado["id_suplemento"], identificador)
        self.assertEqual(mapa_db.listar_aliases_suplemento(self.db, identificador), [])
        with self.assertRaisesRegex(ValueError, "já foi revisado"):
            mapa_db.criar_suplemento_pendente_por_candidato(
                self.db, candidato["id_candidato"]
            )

    def test_nome_existente_exige_vinculo_manual_e_nao_duplica_cadastro(self):
        mapa_db.salvar_suplemento(self.db, {
            "nome": "Diben 1.5 (SF)", "modulo": "Outro",
        })
        candidato = self._candidato("Diben 1.5 (SF)")
        with self.assertRaisesRegex(ValueError, "Vincule o candidato"):
            mapa_db.criar_suplemento_pendente_por_candidato(
                self.db, candidato["id_candidato"]
            )
        self.assertEqual(self._candidato("Diben 1.5 (SF)")["situacao"], "pendente")
        self.assertEqual(
            sum(item["nome"] == "Diben 1.5 (SF)"
                for item in mapa_db.listar_suplementos(self.db, apenas_ativos=False)),
            1,
        )

    def test_vinculo_manual_registra_alias_e_nao_renomeia_produto(self):
        identificador = mapa_db.salvar_suplemento(self.db, {
            "nome": "Produto canônico de teste", "modulo": "Outro",
            "fabricante": "Fabricante de teste",
            "apresentacao": "Apresentação de teste",
        })
        candidato = self._candidato("Nov. Proline (SF)")
        mapa_db.vincular_candidato_suplemento(
            self.db, candidato["id_candidato"], identificador
        )
        aliases = mapa_db.listar_aliases_suplemento(self.db, identificador)
        self.assertEqual(len(aliases), 1)
        self.assertEqual(aliases[0]["nome_origem"], "Nov. Proline (SF)")
        self.assertIn("INVENTARIO_PLANILHAS_E_MODELOS.md", aliases[0]["referencia_origem"])
        produto = next(
            item for item in mapa_db.listar_suplementos(self.db, apenas_ativos=False)
            if item["id_suplemento"] == identificador
        )
        self.assertEqual(produto["nome"], "Produto canônico de teste")
        self.assertEqual(self._candidato("Nov. Proline (SF)")["situacao"], "alias_vinculado")

    def test_produto_referenciado_por_alias_e_desativado_em_vez_de_apagado(self):
        identificador = mapa_db.salvar_suplemento(self.db, {
            "nome": "Produto com alias", "modulo": "Outro",
        })
        candidato = self._candidato("Peptamen HN")
        mapa_db.vincular_candidato_suplemento(
            self.db, candidato["id_candidato"], identificador
        )

        apagou = mapa_db.remover_suplemento(self.db, identificador)

        self.assertFalse(apagou)
        produto = next(
            item for item in mapa_db.listar_suplementos(self.db, apenas_ativos=False)
            if item["id_suplemento"] == identificador
        )
        self.assertEqual(produto["ativo"], 0)
        self.assertEqual(
            mapa_db.listar_aliases_suplemento(self.db, identificador)[0]["nome_origem"],
            "Peptamen HN",
        )
        self.assertEqual(self._candidato("Peptamen HN")["id_suplemento"], identificador)

    def test_alias_nao_pode_ser_remapeado_para_outro_produto(self):
        primeiro = mapa_db.salvar_suplemento(self.db, {
            "nome": "Canônico A", "modulo": "Outro",
        })
        segundo = mapa_db.salvar_suplemento(self.db, {
            "nome": "Canônico B", "modulo": "Outro",
        })
        candidato = self._candidato("Novasource Proline (SF)")
        mapa_db.vincular_candidato_suplemento(
            self.db, candidato["id_candidato"], primeiro
        )
        self.assertEqual(
            mapa_db.vincular_candidato_suplemento(
                self.db, candidato["id_candidato"], primeiro
            ),
            primeiro,
        )
        with self.assertRaisesRegex(ValueError, "já foi revisado"):
            mapa_db.vincular_candidato_suplemento(
                self.db, candidato["id_candidato"], segundo
            )
        with self.assertRaisesRegex(ValueError, "não encontrado"):
            mapa_db.vincular_candidato_suplemento(
                self.db, self._candidato("Trophic Basic")["id_candidato"], 999999
            )



class TestCompatibilidadeAguaPreparacoesLegadas(unittest.TestCase):
    def test_criacao_de_preparacoes_legadas_nao_distribui_agua_por_inferencia(self):
        registro = {
            "suplementos": [{
                "id_suplemento": 1, "nome": "Fórmula antiga", "unidade": "ml",
                "ml_oferta": 100, "qtd_dia": 200,
                "agua_ml": 35, "agua_separada_ml": 10,
                "refeicoes": ["Almoço", "Jantar"],
            }]
        }
        dados = {
            "suplementacao": [{
                "nome": "Fórmula antiga", "quantidade": 100,
                "etapas": 2, "unidade": "ml",
            }]
        }

        resultado = mapa_db._suplementos_operacionais_copa(registro, dados)

        self.assertEqual(len(resultado), 1)
        item = resultado[0]
        self.assertEqual(len(item["preparacoes"]), 2)
        self.assertTrue(all(p["agua_adicionada_ml"] is None for p in item["preparacoes"]))
        self.assertTrue(all(p["agua_separada_ml"] is None for p in item["preparacoes"]))
        # O agregado antigo é preservado, mas não é repartido entre refeições.
        self.assertEqual(item["agua_ml"], 35)
        self.assertEqual(item["agua_separada_ml"], 10)

    def test_sem_total_legado_agua_permanece_ausente(self):
        registro = {
            "suplementos": [{
                "id_suplemento": 2, "nome": "Outra fórmula", "unidade": "ml",
                "ml_oferta": 80, "refeicoes": ["Almoço"],
            }]
        }
        dados = {
            "suplementacao": [{
                "nome": "Outra fórmula", "quantidade": 80,
                "etapas": 1, "unidade": "ml",
            }]
        }

        item = mapa_db._suplementos_operacionais_copa(registro, dados)[0]

        self.assertIsNone(item["preparacoes"][0]["agua_adicionada_ml"])
        self.assertIsNone(item["preparacoes"][0]["agua_separada_ml"])
        self.assertNotIn("agua_ml", item)
        self.assertNotIn("agua_separada_ml", item)


if __name__=="__main__":
    unittest.main(verbosity=2)
