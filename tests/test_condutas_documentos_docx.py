# -*- coding: utf-8 -*-
"""Testes sintéticos da compilação DOCX de condutas aplicadas na alta."""
import io
import os
import tempfile
import unittest
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from fpdf import FPDF

import condutas_documentos_docx as compilador
import condutas_paciente as cp
import db_migracoes
import mapa_db as mdb


def pdf_sintetico(orientacoes=False, texto="DOCUMENTO DE TESTE"):
    pdf = FPDF(format="A4")
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(0, 12, texto)
    if orientacoes:
        pdf.add_page(orientation="L")
        pdf.set_font("Helvetica", size=12)
        pdf.cell(0, 12, "PAGINA EM PAISAGEM")
    return bytes(pdf.output())


class BaseDocumentosCondutas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "clinica.db"
        mdb.inicializar(self.db)
        db_migracoes.aplicar_migracoes(self.db, backup=False)
        setor = mdb.listar_setores(self.db)[0]
        self.id_leito = mdb.criar_leito(self.db, setor["id_setor"], "DOCX-TESTE")
        mdb.salvar_registro(self.db, {
            "data": "2026-12-18",
            "id_leito": self.id_leito,
            "nome_paciente": "Paciente Sintetico DOCX",
            "idade_anos": 50,
            "sexo": "M",
            "peso_kg": 70,
            "altura_cm": 170,
            "via": "Oral",
            "suplementos": [],
        })
        self.registro = mdb.obter_registro(self.db, "2026-12-18", self.id_leito)

    def _anexar_conduta(self, id_registro, id_paciente, titulo, pdf, modo):
        modelo = cp.salvar_modelo(
            self.db,
            titulo,
            "Texto de apoio da conduta.",
            arquivo_nome=f"{titulo.lower().replace(' ', '_')}.pdf",
            arquivo_mime="application/pdf",
            arquivo_conteudo=pdf,
            arquivo_modo=modo,
        )
        cp.aplicar_conduta(
            self.db, id_registro, id_paciente, modelo, por="Teste Sintetico",
        )
        return modelo


class TestModoDocumento(BaseDocumentosCondutas):
    def test_modo_e_congelado_no_snapshot_mesmo_apos_editar_modelo(self):
        dados = pdf_sintetico(texto="CONTEUDO ORIGINAL")
        modelo = cp.salvar_modelo(
            self.db, "Material geral", "Orientação geral.",
            arquivo_nome="material.pdf", arquivo_mime="application/pdf",
            arquivo_conteudo=dados, arquivo_modo="congelado",
        )
        cp.aplicar_conduta(
            self.db, self.registro["id_registro"], self.registro["id_paciente"], modelo,
        )
        cp.salvar_modelo(
            self.db, "Material geral", "Orientação individualizada.",
            id_conduta=modelo, arquivo_nome="material_editavel.pdf",
            arquivo_mime="application/pdf", arquivo_conteudo=dados,
            arquivo_modo="editavel",
        )
        aplicada = cp.listar_aplicadas(self.db, self.registro["id_registro"])[0]
        anexo = cp.obter_anexo_aplicado(
            self.db, aplicada["id_aplicacao"], id_paciente=self.registro["id_paciente"],
        )
        self.assertEqual(aplicada["arquivo_modo_snapshot"], "congelado")
        self.assertEqual(anexo["arquivo_modo_snapshot"], "congelado")
        self.assertEqual(bytes(anexo["arquivo_conteudo_snapshot"]), dados)

    def test_imagem_nao_pode_ser_cadastrada_como_editavel(self):
        with self.assertRaisesRegex(cp.ErroCondutasPaciente, "Imagens não possuem texto editável"):
            cp.salvar_modelo(
                self.db, "Imagem de orientação", "",
                arquivo_nome="folheto.png", arquivo_mime="image/png",
                arquivo_conteudo=b"imagem-sintetica", arquivo_modo="editavel",
            )

    def test_internacao_atual_inclui_transferencia_e_exclui_alta_anterior(self):
        paciente = self.registro["id_paciente"]
        doc_antigo = pdf_sintetico(texto="DOC DA INTERNACAO ANTIGA")
        self._anexar_conduta(
            self.registro["id_registro"], paciente, "Documento antigo", doc_antigo, "editavel",
        )
        mdb.registrar_alta(
            self.db, self.registro, por="teste", motivo="alta hospitalar",
            quando="2026-12-18 12:00:00",
        )

        setor = mdb.listar_setores(self.db)[0]
        leito_intermediario = mdb.criar_leito(self.db, setor["id_setor"], "DOCX-TRANSFER-1")
        mdb.salvar_registro(self.db, {
            "data": "2026-12-19", "id_leito": leito_intermediario,
            "id_paciente": paciente, "nome_paciente": "Paciente Sintetico DOCX",
            "idade_anos": 50, "sexo": "M", "peso_kg": 70, "altura_cm": 170,
            "via": "Oral", "suplementos": [],
        })
        meio = mdb.obter_registro(self.db, "2026-12-19", leito_intermediario)
        doc_transferencia = pdf_sintetico(texto="DOC DA TRANSFERENCIA INTERNA")
        self._anexar_conduta(
            meio["id_registro"], paciente, "Documento da transferência", doc_transferencia, "editavel",
        )
        mdb.registrar_alta(
            self.db, meio, por="teste", motivo="transferência interna por Ctrl+X",
            quando="2026-12-19 12:00:00",
        )

        leito_atual = mdb.criar_leito(self.db, setor["id_setor"], "DOCX-TRANSFER-2")
        mdb.salvar_registro(self.db, {
            "data": "2026-12-20", "id_leito": leito_atual,
            "id_paciente": paciente, "nome_paciente": "Paciente Sintetico DOCX",
            "idade_anos": 50, "sexo": "M", "peso_kg": 70, "altura_cm": 170,
            "via": "Oral", "suplementos": [],
        })
        atual = mdb.obter_registro(self.db, "2026-12-20", leito_atual)
        self._anexar_conduta(
            atual["id_registro"], paciente, "Documento atual",
            pdf_sintetico(texto="DOC DA INTERNACAO ATUAL"), "editavel",
        )

        documentos = cp.listar_aplicadas_internacao_atual(self.db, atual["id_registro"])
        self.assertEqual(
            [item["titulo_snapshot"] for item in documentos],
            ["Documento da transferência", "Documento atual"],
        )
        self.assertNotIn("Documento antigo", [item["titulo_snapshot"] for item in documentos])


class TestConversaoDocx(BaseDocumentosCondutas):
    def test_pdf_congelado_preserva_orientacao_mista_e_pagina_como_imagem(self):
        with tempfile.TemporaryDirectory() as pasta:
            pdf = Path(pasta) / "origem.pdf"
            pdf.write_bytes(pdf_sintetico(orientacoes=True))
            conteudo = compilador._docx_pdf_congelado(pdf)
        doc = Document(io.BytesIO(conteudo))
        self.assertEqual(len(doc.inline_shapes), 2)
        self.assertGreaterEqual(len(doc.sections), 2)
        self.assertLess(doc.sections[0].page_width, doc.sections[0].page_height)
        self.assertGreater(doc.sections[1].page_width, doc.sections[1].page_height)

    def test_pdf_editavel_reconstroi_texto_em_paragrafos_word(self):
        with tempfile.TemporaryDirectory() as pasta:
            pdf = Path(pasta) / "editavel.pdf"
            docx = Path(pasta) / "editavel.docx"
            pdf.write_bytes(pdf_sintetico(texto="TEXTO REALMENTE EDITAVEL"))
            compilador._converter_pdf_editavel(pdf, docx)
            doc = Document(str(docx))
        texto = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("TEXTO REALMENTE EDITAVEL", texto)
        self.assertTrue(doc.paragraphs)

    def test_compila_condutas_com_protecao_e_intervalo_editavel(self):
        paciente = self.registro["id_paciente"]
        self._anexar_conduta(
            self.registro["id_registro"], paciente, "Conduta editável",
            pdf_sintetico(texto="TRECHO EDITAVEL PARA INDIVIDUALIZAR"), "editavel",
        )
        self._anexar_conduta(
            self.registro["id_registro"], paciente, "Conduta congelada",
            pdf_sintetico(orientacoes=True, texto="MATERIAL GERAL CONGELADO"), "congelado",
        )
        resultado = compilador.gerar_docx_condutas_internacao(
            self.db, self.registro["id_registro"],
        )
        self.assertIsNotNone(resultado)
        self.assertEqual(resultado["quantidade_documentos"], 2)
        doc = Document(io.BytesIO(resultado["conteudo"]))
        self.assertGreaterEqual(len(doc.sections), 3)
        self.assertTrue(
            any(secao.page_width > secao.page_height for secao in doc.sections),
            "A orientação paisagem do anexo combinado foi perdida.",
        )
        protecao = doc.settings.element.find(qn("w:documentProtection"))
        self.assertIsNotNone(protecao)
        self.assertEqual(protecao.get(qn("w:edit")), "readOnly")
        marcadores_inicio = [
            e for e in doc.element.body.iter() if e.tag == qn("w:permStart")
        ]
        marcadores_fim = [
            e for e in doc.element.body.iter() if e.tag == qn("w:permEnd")
        ]
        self.assertEqual(len(marcadores_inicio), 1)
        self.assertEqual(len(marcadores_fim), 1)
        campos_pagina = [
            e for secao in doc.sections for e in secao.footer._element.iter()
            if e.tag == qn("w:instrText") and "PAGE" in (e.text or "")
        ]
        self.assertGreaterEqual(len(campos_pagina), 2)
        reinicios = [
            secao._sectPr.find(qn("w:pgNumType"))
            for secao in doc.sections
        ]
        self.assertGreaterEqual(
            sum(1 for item in reinicios if item is not None and item.get(qn("w:start")) == "1"),
            2,
        )

    def test_salvamento_do_docx_e_atomico_e_fica_fora_do_banco(self):
        resultado = {
            "nome_arquivo": "Condutas_paciente_2026-12-20.docx",
            "conteudo": b"DOCX-SINTETICO",
        }
        pasta = Path(self.tmp.name) / "arquivos_pacientes" / "paciente_teste"
        caminho = compilador.salvar_docx_condutas(pasta, resultado)
        self.assertTrue(Path(caminho).is_file())
        self.assertEqual(Path(caminho).read_bytes(), b"DOCX-SINTETICO")
        self.assertNotEqual(Path(caminho), self.db)


if __name__ == "__main__":
    unittest.main()
