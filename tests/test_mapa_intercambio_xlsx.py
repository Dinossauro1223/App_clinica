# -*- coding: utf-8 -*-
import os
import tempfile
import unittest

from openpyxl import Workbook, load_workbook

import mapa_intercambio_xlsx as intercambio
import mapa_importacao_ui


class TestIntercambioXlsx(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "mapa.xlsx")

    def tearDown(self):
        self.tmp.cleanup()

    def _criar(self):
        wb = Workbook()
        ws = wb.active
        ws.title = "Mapa"
        ws.append(["Leito", "Paciente"])
        ws.append(["CM 16", "Paciente sintético"])
        linhas = [
            {
                "leito": {"id_leito": 16, "id_setor": 2, "codigo": "16", "setor": "Clínica médica"},
                "registro": {
                    "id_registro": 901, "data": "2026-12-13",
                    "nome_paciente": "Paciente sintético",
                    "categoria": "Enteral", "modulo": "Fórmulas",
                    "antropometria": {"peso": 60.5},
                    "id_paciente": 77,
                    "suplementos": [{
                        "id": 31, "id_suplemento": 12, "nome": "Fórmula teste",
                        "modulo": "Fórmulas", "qtd_dia": 5, "kcal_100": 100,
                    }],
                },
            },
            {
                "leito": {"id_leito": 17, "id_setor": 2, "codigo": "17", "setor": "Clínica médica"},
                "registro": None,
            },
        ]
        intercambio.anexar_payload_portatil(wb, linhas, "2026-12-13", "Clínica médica")
        wb.save(self.path)
        return linhas

    def test_payload_fica_oculto_e_preserva_registros_completos(self):
        linhas = self._criar()
        wb = load_workbook(self.path, data_only=False)
        self.assertEqual(wb[intercambio.SHEET_NAME].sheet_state, "veryHidden")
        self.assertEqual(wb.sheetnames[0], "Mapa")
        wb.close()

        payload = intercambio.carregar_payload_portatil(self.path)
        self.assertEqual(payload["metadata"]["schema_version"], 2)
        self.assertEqual(payload["metadata"]["source_date"], "2026-12-13")
        self.assertEqual(payload["records"][0]["record"], linhas[0]["registro"])
        self.assertIsNone(payload["records"][1]["record"])
        self.assertEqual(payload["records"][0]["source_record_id"], "901")

    def test_previa_remapeia_data_setor_e_categoria_sem_gravar(self):
        self._criar()
        previa = intercambio.gerar_previa_importacao(
            self.path, "2026-12-14",
            mapa_setores={"2": 8},
            mapa_leitos={"16": 80, "17": 81},
            mapa_categorias={"Enteral": "Terapia enteral", "Fórmulas": "Suplementos"},
        )
        self.assertTrue(previa["ready"])
        self.assertEqual(previa["target_date"], "2026-12-14")
        self.assertEqual(previa["items"][0]["target_sector_id"], 8)
        self.assertEqual(previa["items"][0]["target_bed_id"], 80)
        self.assertEqual(previa["items"][0]["record"]["data"], "2026-12-14")
        self.assertEqual(previa["items"][0]["record"]["categoria"], "Terapia enteral")
        self.assertEqual(previa["items"][0]["record"]["modulo"], "Suplementos")
        registro = previa["items"][0]["record"]
        self.assertNotIn("id_paciente", registro)
        self.assertEqual(registro["source_patient_id"], "77")
        suplemento = registro["suplementos"][0]
        self.assertNotIn("id", suplemento)
        self.assertNotIn("id_suplemento", suplemento)
        self.assertEqual(suplemento["modulo"], "Suplementos")
        self.assertEqual(suplemento["kcal_100"], 100)
        self.assertEqual(previa["patients"][0]["source_id"], "77")
        self.assertEqual(previa["occupied_count"], 1)
        self.assertEqual(previa["writes_performed"], 0)

    def test_previa_exige_mapeamento_de_todos_os_setores(self):
        self._criar()
        previa = intercambio.gerar_previa_importacao(self.path, "2026-12-14")
        self.assertFalse(previa["ready"])
        self.assertTrue(any("Clínica médica" in item for item in previa["pending"]))
        self.assertTrue(any("leito" in item.lower() for item in previa["pending"]))


    def test_previa_exige_mapeamento_de_leito_mesmo_com_setor_mapeado(self):
        self._criar()
        previa = intercambio.gerar_previa_importacao(
            self.path, "2026-12-14", mapa_setores={"2": 8}
        )
        self.assertFalse(previa["ready"])
        self.assertTrue(any("leito 16" in item.lower() for item in previa["pending"]))
        self.assertEqual(previa["beds"][0]["target_sector_id"], 8)

    def test_previa_exige_mapeamento_de_modulo_de_suplemento(self):
        self._criar()
        previa = intercambio.gerar_previa_importacao(
            self.path, "2026-12-14",
            mapa_setores={"2": 8}, mapa_leitos={"16": 80, "17": 81},
        )
        self.assertFalse(previa["ready"])
        self.assertTrue(any("Fórmulas" in item for item in previa["pending"]))

    def test_data_inicial_da_previa_prioriza_data_do_mapa_aberto(self):
        self.assertEqual(
            mapa_importacao_ui._data_destino_inicial("2026-12-14", {"source_date": "2026-12-13"}),
            "2026-12-14",
        )
        self.assertEqual(
            mapa_importacao_ui._data_destino_inicial("", {"source_date": "2026-12-13"}),
            "2026-12-13",
        )

    def test_interface_coleta_modulo_existente_dentro_do_suplemento(self):
        janela = mapa_importacao_ui.JanelaPreviaImportacaoXlsx.__new__(
            mapa_importacao_ui.JanelaPreviaImportacaoXlsx
        )
        janela.payload = {
            "records": [{
                "source_sector_id": "2",
                "source_sector_name": "Clínica médica",
                "source_bed_id": "16",
                "bed": {"codigo": "16"},
                "record": {
                    "suplementos": [{"nome": "Fórmula teste", "modulo": "Fórmulas"}]
                },
            }]
        }
        janela._extrair_origem()
        self.assertEqual(janela.setores_origem, [("2", "Clínica médica")])
        self.assertEqual(janela.categorias_origem, ["Fórmulas"])
        self.assertEqual(janela.leitos_origem[0]["codigo"], "16")

    def test_recusa_planilha_sem_payload_nutrilab(self):
        wb = Workbook()
        wb.active["A1"] = "Planilha comum"
        wb.save(self.path)
        with self.assertRaises(intercambio.InterchangeError):
            intercambio.carregar_payload_portatil(self.path)

    def test_recusa_versao_de_esquema_desconhecida(self):
        self._criar()
        wb = load_workbook(self.path)
        ws = wb[intercambio.SHEET_NAME]
        import json
        metadata = json.loads(ws["A1"].value)
        metadata["schema_version"] = 999
        ws["A1"] = json.dumps(metadata)
        wb.save(self.path)
        with self.assertRaisesRegex(intercambio.InterchangeError, "não suportada"):
            intercambio.carregar_payload_portatil(self.path)

    def test_recusa_arquivo_com_extensao_incompativel(self):
        path = os.path.join(self.tmp.name, "arquivo.xlsm")
        with open(path, "wb") as arquivo:
            arquivo.write(b"conteudo")
        with self.assertRaises(intercambio.InterchangeError):
            intercambio.carregar_payload_portatil(path)

    def test_recusa_data_de_destino_invalida(self):
        self._criar()
        with self.assertRaises(intercambio.InterchangeError):
            intercambio.gerar_previa_importacao(self.path, "14/12/2026")


    def test_data_iso_exige_formato_com_hifens(self):
        with self.assertRaisesRegex(intercambio.InterchangeError, "AAAA-MM-DD"):
            intercambio._valid_date("20261214")
        self.assertEqual(intercambio._valid_date("2026-12-14"), "2026-12-14")

    def test_recusa_data_da_linha_divergente_do_manifesto(self):
        self._criar()
        wb = load_workbook(self.path)
        wb[intercambio.SHEET_NAME]["E3"] = "2026-12-14"
        wb.save(self.path)
        with self.assertRaisesRegex(intercambio.InterchangeError, "Data de origem divergente"):
            intercambio.carregar_payload_portatil(self.path)

    def test_recusa_ids_de_leito_divergentes_do_json(self):
        import json

        self._criar()
        wb = load_workbook(self.path)
        ws = wb[intercambio.SHEET_NAME]
        leito = json.loads(ws["F3"].value)
        leito["id_leito"] = 999
        ws["F3"] = json.dumps(leito)
        wb.save(self.path)
        with self.assertRaisesRegex(intercambio.InterchangeError, "Leito de origem divergente"):
            intercambio.carregar_payload_portatil(self.path)

    def test_recusa_contagem_nao_inteira_no_manifesto(self):
        import json

        self._criar()
        wb = load_workbook(self.path)
        ws = wb[intercambio.SHEET_NAME]
        metadata = json.loads(ws["A1"].value)
        metadata["record_count"] = True
        ws["A1"] = json.dumps(metadata)
        wb.save(self.path)
        with self.assertRaisesRegex(intercambio.InterchangeError, "Contagem de registros inválida"):
            intercambio.carregar_payload_portatil(self.path)


    def _criar_zip_minimo(self, duplicado=False):
        import warnings
        import zipfile

        with zipfile.ZipFile(self.path, "w", compression=zipfile.ZIP_STORED) as pacote:
            pacote.writestr("[Content_Types].xml", b"<Types/>")
            pacote.writestr("xl/workbook.xml", b"<workbook>safe</workbook>")
            if duplicado:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    pacote.writestr("xl/workbook.xml", b"<workbook>again</workbook>")

    def test_recusa_componente_zip_com_crc_corrompido(self):
        import zipfile

        self._criar_zip_minimo()
        with open(self.path, "rb") as arquivo:
            dados = arquivo.read()
        self.assertIn(b"safe", dados)
        with open(self.path, "wb") as arquivo:
            arquivo.write(dados.replace(b"safe", b"evil", 1))
        with self.assertRaisesRegex(intercambio.InterchangeError, "corrompido"):
            intercambio._validar_container(self.path)

    def test_recusa_componentes_zip_duplicados(self):
        self._criar_zip_minimo(duplicado=True)
        with self.assertRaisesRegex(intercambio.InterchangeError, "duplicados"):
            intercambio._validar_container(self.path)

    def test_recusa_zip_sem_estrutura_minima_xlsx(self):
        import zipfile

        with zipfile.ZipFile(self.path, "w") as pacote:
            pacote.writestr("documento.txt", "não é uma planilha")
        with self.assertRaisesRegex(intercambio.InterchangeError, "estrutura mínima"):
            intercambio._validar_container(self.path)



    def test_limites_zip_sao_verificados_antes_da_leitura_crc(self):
        from unittest.mock import patch
        import zipfile

        self._criar_zip_minimo()
        with patch.object(intercambio, "MAX_UNCOMPRESSED_BYTES", 1):
            with patch.object(zipfile.ZipFile, "testzip") as testzip:
                with self.assertRaisesRegex(intercambio.InterchangeError, "descompactado"):
                    intercambio._validar_container(self.path)
                testzip.assert_not_called()

    def test_recusa_excesso_de_componentes_zip_antes_da_leitura_crc(self):
        from unittest.mock import patch
        import zipfile

        self._criar_zip_minimo()
        with patch.object(intercambio, "MAX_ZIP_ENTRIES", 1):
            with patch.object(zipfile.ZipFile, "testzip") as testzip:
                with self.assertRaisesRegex(intercambio.InterchangeError, "componentes ZIP em excesso"):
                    intercambio._validar_container(self.path)
                testzip.assert_not_called()

    def test_payload_grande_e_fragmentado_sem_truncamento_unicode(self):
        wb = Workbook()
        wb.active.title = "Mapa"
        texto = ("avaliação nutricional — proteína e evolução clínica; " * 1800) + "fim"
        linhas = [{
            "leito": {"id_leito": 160, "id_setor": 2, "codigo": "160",
                      "setor": "Clínica médica", "observacao": texto},
            "registro": {"id_registro": 9901, "data": "2026-12-13",
                         "nome_paciente": "Paciente sintético", "evolucao": texto},
        }]
        ws = intercambio.anexar_payload_portatil(wb, linhas, "2026-12-13", "Clínica médica")
        self.assertGreater(ws.max_row, 3)
        for row in ws.iter_rows(min_row=3, values_only=True):
            self.assertLessEqual(len(row[8]), intercambio.MAX_CELL_CHARS)
            self.assertLessEqual(len(row[9]), intercambio.MAX_CELL_CHARS)
        wb.save(self.path)
        payload = intercambio.carregar_payload_portatil(self.path)
        self.assertEqual(payload["records"][0]["bed"]["observacao"], texto)
        self.assertEqual(payload["records"][0]["record"]["evolucao"], texto)
        self.assertEqual(payload["metadata"]["record_count"], 1)
        self.assertEqual(payload["metadata"]["payload_row_count"], ws.max_row - 2)

    def test_leitor_mantem_compatibilidade_com_contrato_v1(self):
        import json
        wb = Workbook()
        ws = wb.active
        ws.title = "Mapa"
        tecnica = wb.create_sheet(intercambio.SHEET_NAME)
        tecnica.sheet_state = "veryHidden"
        metadata = {
            "schema": intercambio.SCHEMA_NAME, "schema_version": 1,
            "source_date": "2026-12-13", "record_count": 1,
            "id_semantics": "source_only",
        }
        tecnica.append([json.dumps(metadata)])
        tecnica.append(list(intercambio.LEGACY_HEADERS))
        leito = {"id_leito": 16, "id_setor": 2, "codigo": "16", "setor": "CM"}
        registro = {"id_registro": 901, "data": "2026-12-13"}
        tecnica.append(["2", "CM", "16", "901", "2026-12-13",
                        intercambio._json_dumps(leito), intercambio._json_dumps(registro)])
        wb.save(self.path)
        payload = intercambio.carregar_payload_portatil(self.path)
        self.assertEqual(payload["metadata"]["schema_version"], 1)
        self.assertEqual(payload["records"][0]["record"]["id_registro"], 901)

    def test_rejeita_indice_de_fragmento_invalido(self):
        self._criar()
        wb = load_workbook(self.path)
        ws = wb[intercambio.SHEET_NAME]
        # G3/G4 contêm o índice da parte no contrato v2.
        ws["G3"] = 1
        wb.save(self.path)
        with self.assertRaisesRegex(intercambio.InterchangeError, "Índice ou contagem de fragmentos inválida"):
            intercambio.carregar_payload_portatil(self.path)


if __name__ == "__main__":
    unittest.main()
