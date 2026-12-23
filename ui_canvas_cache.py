"""Atualização incremental de cenas simples em tk.Canvas.

Os elementos são identificados por uma chave estável. Atualizações mudam apenas
coordenadas e opções; itens deixam de existir somente quando sua chave sai da cena.
"""


class CanvasItensPersistentes:
    """Mantém IDs de itens de um Canvas entre repinturas de gráficos."""

    _CRIADORES = {
        "linha": "create_line",
        "texto": "create_text",
        "oval": "create_oval",
        "retangulo": "create_rectangle",
        "poligono": "create_polygon",
        "arco": "create_arc",
        "imagem": "create_image",
    }

    def __init__(self, canvas):
        self.canvas = canvas
        self._itens = {}
        self._ativos = None

    @property
    def quantidade(self):
        return len(self._itens)

    def iniciar(self):
        """Inicia uma atualização. Cada chave usada deve ser redesenhada nesta etapa."""
        self._ativos = set()

    def desenhar(self, chave, tipo, coordenadas, **opcoes):
        """Cria ou atualiza um elemento, mantendo seu ID enquanto o tipo não mudar."""
        if self._ativos is None:
            raise RuntimeError("iniciar() deve ser chamado antes de desenhar()")
        criador = self._CRIADORES.get(tipo)
        if criador is None:
            raise ValueError("Tipo de item Canvas não suportado: %s" % tipo)

        existente = self._itens.get(chave)
        if existente is not None and existente[0] != tipo:
            self.canvas.delete(existente[1])
            existente = None
            self._itens.pop(chave, None)

        coordenadas = tuple(coordenadas)
        if existente is None:
            item = getattr(self.canvas, criador)(*coordenadas, **opcoes)
            self._itens[chave] = (tipo, item)
        else:
            item = existente[1]
            self.canvas.coords(item, *coordenadas)
            self.canvas.itemconfigure(item, state="normal", **opcoes)

        self._ativos.add(chave)
        return item

    def finalizar(self):
        """Remove somente elementos que não foram solicitados na cena atual."""
        if self._ativos is None:
            return
        obsoletos = [chave for chave in self._itens if chave not in self._ativos]
        for chave in obsoletos:
            _tipo, item = self._itens.pop(chave)
            self.canvas.delete(item)
        self._ativos = None

    def limpar(self):
        """Descarta explicitamente todos os itens gerenciados."""
        for _tipo, item in tuple(self._itens.values()):
            self.canvas.delete(item)
        self._itens.clear()
        self._ativos = None
