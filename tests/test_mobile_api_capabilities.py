# -*- coding: utf-8 -*-
"""Contrato público de capacidades da API operacional."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import urlopen

from mobile import servidor as sv


class TestCapacidadesAPI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="nutrilab-capacidades-")
        self.db = str(Path(self.tmp.name) / "mobile.db")
        sv.preparar_banco(self.db)
        self.server = sv.criar_servidor(self.db, 0, "127.0.0.1")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:%s/api/capabilities" % self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def test_capacidades_sao_publicas_e_nao_exigem_login(self):
        with urlopen(self.url, timeout=2) as resposta:
            self.assertEqual(resposta.status, 200)
            self.assertIn("application/json", resposta.headers.get("Content-Type", ""))
            dados = json.loads(resposta.read().decode("utf-8"))
        self.assertEqual(dados["schema"], "nutrilab.api.capabilities")
        self.assertEqual(dados["schema_version"], 1)

    def test_nao_anuncia_versao_v1_antes_da_existencia_das_rotas(self):
        with urlopen(self.url, timeout=2) as resposta:
            dados = json.loads(resposta.read().decode("utf-8"))
        self.assertEqual(dados["api"]["supported_versions"], ["legacy"])
        self.assertEqual(dados["api"]["legacy"]["base_path"], "/api")
        self.assertEqual(dados["api"]["legacy"]["status"], "supported_during_migration")
        self.assertEqual(dados["api"]["versioned_routes"], "not_yet_available")
        self.assertEqual(dados["client_compatibility"]["version_negotiation"], "not_enforced")
        self.assertIsNone(dados["client_compatibility"]["minimum_client_versions"])

    def test_capacidades_descrevem_somente_recursos_ja_existentes(self):
        with urlopen(self.url, timeout=2) as resposta:
            dados = json.loads(resposta.read().decode("utf-8"))
        self.assertTrue(dados["features"]["post_idempotency"])
        self.assertTrue(dados["features"]["stable_server_identity"])
        self.assertTrue(dados["features"]["health_check"])
        exportacao = dados["resource_schemas"]["admin_export"]
        self.assertEqual(exportacao["version"], 4)
        self.assertEqual(exportacao["route"], "/api/admin/exportar")
        self.assertTrue(exportacao["requires_admin"])
        self.assertEqual(exportacao["map_snapshot"], "complete_for_requested_day")

    def test_resposta_nao_expoe_dados_de_usuario_ou_rede(self):
        with urlopen(self.url, timeout=2) as resposta:
            corpo = resposta.read().decode("utf-8")
        for campo in ("usuarios", "pacientes", "token", "ip_lan", "ip_tailscale", "server_id"):
            self.assertNotIn('"%s"' % campo, corpo)


if __name__ == "__main__":
    unittest.main(verbosity=2)
