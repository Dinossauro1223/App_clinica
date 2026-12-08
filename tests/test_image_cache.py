import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

import image_cache


class TestCacheImagens(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab_imagens_")
        self.addCleanup(self.tmp.cleanup)
        self.arquivo = Path(self.tmp.name) / "escala.png"
        Image.new("RGB", (20, 10), (10, 20, 30)).save(self.arquivo)
        image_cache.limpar_cache_imagens()

    def tearDown(self):
        image_cache.limpar_cache_imagens()

    def test_reutiliza_decodificacao_e_entrega_copias_independentes(self):
        from PIL import Image as PILImage
        abrir_original = PILImage.open
        with mock.patch("PIL.Image.open", wraps=abrir_original) as abrir:
            primeira = image_cache.carregar_imagem_rgb(self.arquivo)
            primeira.putpixel((0, 0), (255, 0, 0))
            segunda = image_cache.carregar_imagem_rgb(self.arquivo)
        self.assertEqual(abrir.call_count, 1)
        self.assertEqual(segunda.getpixel((0, 0)), (10, 20, 30))
        self.assertEqual(image_cache.estatisticas_cache()["imagens"], 1)

    def test_invalida_arquivo_quando_conteudo_muda(self):
        primeira = image_cache.carregar_imagem_rgb(self.arquivo)
        Image.new("RGB", (20, 10), (90, 80, 70)).save(self.arquivo)
        stat = self.arquivo.stat()
        os.utime(self.arquivo, ns=(stat.st_atime_ns, stat.st_mtime_ns + 2_000_000))
        segunda = image_cache.carregar_imagem_rgb(self.arquivo)
        self.assertEqual(primeira.getpixel((0, 0)), (10, 20, 30))
        self.assertEqual(segunda.getpixel((0, 0)), (90, 80, 70))
        self.assertEqual(image_cache.estatisticas_cache()["imagens"], 1)

    def test_nao_armazena_imagem_maior_que_o_limite(self):
        imagem = Image.new("RGB", (4000, 4000), (1, 2, 3))
        caminho = Path(self.tmp.name) / "grande.png"
        imagem.save(caminho)
        image_cache.carregar_imagem_rgb(caminho)
        self.assertEqual(image_cache.estatisticas_cache()["imagens"], 0)


if __name__ == "__main__":
    unittest.main()
