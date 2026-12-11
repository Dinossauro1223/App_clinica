"""Testes da sincronização unidirecional de assets para o mobile."""
from pathlib import Path
import tempfile
import unittest

from tools import sync_mobile_assets as sync
from tools.mobile import sync_mobile_assets as implementacao


class TestSincronizacaoAssetsMobile(unittest.TestCase):
    def test_caminho_antigo_preserva_importacao_e_implantacao_nova(self):
        self.assertIs(sync.sincronizar, implementacao.sincronizar)
        self.assertIs(sync.verificar, implementacao.verificar)
        self.assertEqual(
            implementacao.Path(implementacao.__file__).resolve().parents[2],
            Path(__file__).resolve().parents[1],
        )

    def setUp(self):
        temporario = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporario.cleanup)
        self.raiz = Path(temporario.name)
        for indice, (origem_rel, destino_rel) in enumerate(sync.PARES_MOBILE):
            origem = self.raiz / origem_rel
            destino = self.raiz / destino_rel
            origem.parent.mkdir(parents=True, exist_ok=True)
            destino.parent.mkdir(parents=True, exist_ok=True)
            conteudo = f"imagem-sintetica-{indice}".encode("utf-8")
            origem.write_bytes(conteudo)
            destino.write_bytes(conteudo)

    def test_manifesto_contem_as_sete_copias_que_preservam_urls_mobile(self):
        self.assertEqual(len(sync.PARES_MOBILE), 7)
        destinos = {destino for _, destino in sync.PARES_MOBILE}
        self.assertIn("mobile/static/orientacoes/etapa-1-agua.png", destinos)
        self.assertIn("mobile/static/orientacoes/etapa-2-adicionar-suplemento.png", destinos)
        self.assertIn("mobile/static/orientacoes/etapa-3-misturar.png", destinos)
        self.assertIn("mobile/static/escala_aceitacao_alimentar.jpeg", destinos)
        self.assertIn("mobile/static/escala_bristol.jpeg", destinos)
        self.assertIn("mobile/static/escala_urina_armstrong.png", destinos)
        self.assertIn("mobile/static/oms_lms_pediatricos.csv", destinos)

    def test_verificar_aprova_todos_os_pares_com_sha_igual(self):
        self.assertEqual(sync.verificar(self.raiz), [])

    def test_verificar_detecta_divergencia_sem_modificar_origem_ou_destino(self):
        origem_rel, destino_rel = sync.PARES_MOBILE[0]
        origem = self.raiz / origem_rel
        destino = self.raiz / destino_rel
        conteudo_origem = origem.read_bytes()
        conteudo_destino = b"versao-mobile-divergente"
        destino.write_bytes(conteudo_destino)

        problemas = sync.verificar(self.raiz)

        self.assertEqual(len(problemas), 1)
        self.assertIn(destino_rel, problemas[0])
        self.assertEqual(origem.read_bytes(), conteudo_origem)
        self.assertEqual(destino.read_bytes(), conteudo_destino)

    def test_sincronizar_repara_destino_sem_alterar_origem(self):
        origem_rel, destino_rel = sync.PARES_MOBILE[0]
        origem = self.raiz / origem_rel
        destino = self.raiz / destino_rel
        origem_original = origem.read_bytes()
        destino.write_bytes(b"copia-antiga")

        self.assertEqual(sync.sincronizar(self.raiz), [])
        self.assertEqual(destino.read_bytes(), origem_original)
        self.assertEqual(origem.read_bytes(), origem_original)
        self.assertEqual(sync.sha256(origem), sync.sha256(destino))

    def test_sincronizar_recria_copia_ausente(self):
        origem_rel, destino_rel = sync.PARES_MOBILE[1]
        origem = self.raiz / origem_rel
        destino = self.raiz / destino_rel
        destino.unlink()

        self.assertEqual(sync.sincronizar(self.raiz), [])
        self.assertTrue(destino.is_file())
        self.assertEqual(sync.sha256(origem), sync.sha256(destino))

    def test_origem_ausente_e_erro_e_nao_apaga_destino(self):
        origem_rel, destino_rel = sync.PARES_MOBILE[2]
        origem = self.raiz / origem_rel
        destino = self.raiz / destino_rel
        origem.unlink()
        antes = destino.read_bytes()

        problemas = sync.sincronizar(self.raiz)

        self.assertEqual(len(problemas), 1)
        self.assertIn(origem_rel, problemas[0])
        self.assertEqual(destino.read_bytes(), antes)


if __name__ == "__main__":
    unittest.main()
