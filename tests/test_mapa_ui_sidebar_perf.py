"""Regressions for low-cost, scoped mouse-wheel routing in the leito sidebar."""
import unittest


class _FakeRoot:
    def __init__(self):
        self.bindings = []

    def bind_all(self, sequence, callback, add=None):
        self.bindings.append((sequence, callback, add))
        return f"func-{len(self.bindings)}"


class _FakeWidget:
    def __init__(self, master=None):
        self.master = master


class _FakeForm:
    def __init__(self, root):
        self.root = root
        self.corpo = _FakeWidget()
        self._canvas_form = _FakeWidget()
        self.roladas = []

    def _root(self):
        return self.root

    def winfo_exists(self):
        return True

    def _rolar_canvas_formulario(self, evento):
        self.roladas.append(evento)
        return "break"


class TestSidebarScrollRegistration(unittest.TestCase):
    def setUp(self):
        import mapa_ui
        self.mod = mapa_ui
        self.forms = []

    def tearDown(self):
        for form in self.forms:
            self.mod._FORMULARIOS_ROLAGEM.discard(form)

    def test_registers_three_global_bindings_instead_of_binding_every_child(self):
        root = _FakeRoot()
        first = _FakeForm(root)
        second = _FakeForm(root)
        self.forms.extend((first, second))

        self.assertTrue(self.mod._registrar_rolagem_formulario(first))
        self.assertTrue(self.mod._registrar_rolagem_formulario(second))

        self.assertEqual(
            [binding[0] for binding in root.bindings],
            ["<MouseWheel>", "<Button-4>", "<Button-5>"],
        )
        self.assertTrue(all(binding[1] is self.mod._despachar_rolagem_formularios
                            and binding[2] == "+" for binding in root.bindings))

    def test_dispatches_only_when_pointer_is_inside_registered_form(self):
        root = _FakeRoot()
        form = _FakeForm(root)
        self.forms.append(form)
        self.mod._registrar_rolagem_formulario(form)

        inside = _FakeWidget(master=form.corpo)
        outside = _FakeWidget()
        event_inside = type("Event", (), {"widget": inside})()
        event_outside = type("Event", (), {"widget": outside})()

        self.assertEqual(self.mod._despachar_rolagem_formularios(event_inside), "break")
        self.assertEqual(form.roladas, [event_inside])
        self.assertIsNone(self.mod._despachar_rolagem_formularios(event_outside))
        self.assertEqual(form.roladas, [event_inside])

    def test_nested_scrollable_keeps_priority_over_outer_form(self):
        from unittest.mock import patch

        root = _FakeRoot()
        form = _FakeForm(root)
        self.forms.append(form)
        self.mod._registrar_rolagem_formulario(form)

        class _FakeScrollable(_FakeWidget):
            pass

        with patch.object(self.mod.ctk, "CTkScrollableFrame", _FakeScrollable):
            nested = _FakeScrollable(master=form.corpo)
            inside = _FakeWidget(master=nested)
            event = type("Event", (), {"widget": inside})()
            self.assertIsNone(self.mod._despachar_rolagem_formularios(event))
        self.assertEqual(form.roladas, [])

    def test_nested_scrollable_at_boundary_releases_wheel_to_outer_form(self):
        from unittest.mock import patch

        root = _FakeRoot()
        form = _FakeForm(root)
        self.forms.append(form)
        self.mod._registrar_rolagem_formulario(form)

        class _Canvas:
            def yview(self):
                return (0.8, 1.0)

        class _FakeScrollable(_FakeWidget):
            def __init__(self, master=None):
                super().__init__(master)
                self._parent_canvas = _Canvas()

        with patch.object(self.mod.ctk, "CTkScrollableFrame", _FakeScrollable):
            nested = _FakeScrollable(master=form.corpo)
            inside = _FakeWidget(master=nested)
            event = type("Event", (), {"widget": inside, "delta": -120})()
            self.assertEqual(self.mod._despachar_rolagem_formularios(event), "break")
        self.assertEqual(form.roladas, [event])

    def test_descendant_check_does_not_walk_widget_tree(self):
        root = _FakeWidget()
        child = _FakeWidget(master=root)
        grandchild = _FakeWidget(master=child)
        self.assertTrue(self.mod._widget_descende_de(grandchild, root))
        self.assertFalse(self.mod._widget_descende_de(grandchild, _FakeWidget()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
