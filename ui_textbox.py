"""Text boxes that keep their initial height and grow as the user types."""
import tkinter as tk
import tkinter.font as tkfont

import customtkinter as ctk


class AutoGrowTextbox(ctk.CTkTextbox):
    """CTkTextbox that expands vertically to keep all typed lines visible."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        try:
            altura_inicial = float(self.cget("height") or 200)
        except (tk.TclError, TypeError, ValueError, AttributeError):
            altura_inicial = 200
        self._nl_auto_grow_min_height = max(44, int(altura_inicial))
        self._nl_auto_grow_pending = False
        try:
            for sequence in ("<KeyRelease>", "<<Paste>>", "<<Cut>>", "<Configure>"):
                self._textbox.bind(sequence, self._schedule_auto_grow, add="+")
        except (tk.TclError, AttributeError):
            pass
        try:
            self.after_idle(self._resize_to_content)
        except (tk.TclError, AttributeError):
            pass

    def _schedule_auto_grow(self, _event=None):
        if self._nl_auto_grow_pending:
            return
        self._nl_auto_grow_pending = True
        try:
            self.after_idle(self._resize_to_content)
        except (tk.TclError, AttributeError):
            self._nl_auto_grow_pending = False

    def _resize_to_content(self):
        self._nl_auto_grow_pending = False
        try:
            result = self._textbox.count("1.0", "end-1c", "displaylines")
            lines = int(result[0] if isinstance(result, tuple) else (result or 1))
            font = tkfont.Font(root=self, font=self._textbox.cget("font"))
            line_height = max(14, int(font.metrics("linespace")))
            desired = max(self._nl_auto_grow_min_height, max(1, lines) * line_height + 18)
            current = int(float(self.cget("height")))
            if abs(desired - current) >= line_height:
                self.configure(height=desired)
        except (tk.TclError, TypeError, ValueError, AttributeError):
            pass
