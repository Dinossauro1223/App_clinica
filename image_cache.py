# -*- coding: utf-8 -*-
"""Cache LRU limitado para imagens locais reutilizadas pela interface desktop."""
from __future__ import annotations

import threading
from collections import OrderedDict
from pathlib import Path

_LIMITE_BYTES = 32 * 1024 * 1024
_LOCK = threading.RLock()
_CACHE = OrderedDict()
_BYTES = 0


def carregar_imagem_rgb(caminho):
    """Abre uma imagem RGB e devolve uma cópia independente; invalida pelo mtime/tamanho do arquivo."""
    global _BYTES
    caminho = Path(caminho).expanduser().resolve()
    stat = caminho.stat()
    chave = (str(caminho), stat.st_mtime_ns, stat.st_size)
    with _LOCK:
        imagem = _CACHE.get(chave)
        if imagem is not None:
            _CACHE.move_to_end(chave)
            return imagem.copy()

    from PIL import Image
    with Image.open(caminho) as origem:
        imagem = origem.convert("RGB")

    tamanho_bytes = int(imagem.width) * int(imagem.height) * 3
    if tamanho_bytes <= _LIMITE_BYTES:
        with _LOCK:
            antigas = [k for k in _CACHE if k[0] == str(caminho) and k != chave]
            for antiga in antigas:
                removida = _CACHE.pop(antiga)
                _BYTES -= int(removida.width) * int(removida.height) * 3
            while _CACHE and _BYTES + tamanho_bytes > _LIMITE_BYTES:
                _, removida = _CACHE.popitem(last=False)
                _BYTES -= int(removida.width) * int(removida.height) * 3
            if chave not in _CACHE:
                _CACHE[chave] = imagem.copy()
                _BYTES += tamanho_bytes
    return imagem.copy()


def limpar_cache_imagens():
    """Libera imagens em cache sem alterar arquivos originais ou widgets já exibidos."""
    global _BYTES
    with _LOCK:
        _CACHE.clear()
        _BYTES = 0


def estatisticas_cache():
    """Resumo técnico sem caminhos ou conteúdo das imagens."""
    with _LOCK:
        return {"imagens": len(_CACHE), "bytes_aproximados": _BYTES, "limite_bytes": _LIMITE_BYTES}
