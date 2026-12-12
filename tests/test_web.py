import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from threading import Thread
from recovery_probe.web import make_server, custom, render

FROZEN = Path(__file__).resolve().parents[1] / "evidence" / "results.json"


def script_data(html, element):
    return json.loads(html.split(f'<script id="{element}" type="application/json">', 1)[1]
                     .split("</script>", 1)[0])


class WebTests(unittest.TestCase):
    def test_export_is_self_contained(self):
        body = render({"notes": "</script><script>unsafe</script>"})
        self.assertNotIn("<script>unsafe", body)
        self.assertIn("const live=false", body)
        self.assertNotIn("/*CSS*/", body)
        self.assertNotIn("/*JS*/", body)
        self.assertIn("v0.3.0", body)
        self.assertIn('data-tab="field"', body)
        self.assertIn("v0.2", body)
        self.assertIn('data-tab="transfer"', body)

    def test_transfer_optional_and_independent(self):
        local = {"items": ["/*TRANSFER*/", "仅本地"]}
        report = {
            "model": "unit-test", "generated": "fixture", "protocol": "/*REPORT*/",
            "results": [{"id": "r1", "runtime": "LangGraph", "domain": "one", "repeat": 1,
                         "label": "</script><script>unsafe</script>", "arm": "baseline",
                         "passed": False, "decision": "review", "expected": "write", "error": "test"}],
            "calls": [],
        }
        with TemporaryDirectory() as tmp:
            archive = Path(tmp) / "transfer.json"
            with patch("recovery_probe.web.TRANSFER", archive):
                for raw in (None, "{", "[]", '{"results": null}', '{"results":[NaN]}'):
                    if raw is not None:
                        archive.write_text(raw, encoding="utf-8")
                    self.assertIsNone(script_data(render(local), "transfer-data"))
                archive.write_text(json.dumps(report), encoding="utf-8-sig")
                for live in (False, True):
                    page = render(local, live=live)
                    self.assertEqual(script_data(page, "data"), local)
                    self.assertEqual(script_data(page, "transfer-data"), report)
                    self.assertNotIn("<script>unsafe", page)
                    self.assertNotIn("/*JS*/", page)

    def test_field_snapshot_is_optional_and_escaped(self):
        local = {"nested": ["/*FIELD*/", "/*PROSE*/", "/*TRANSFER*/"]}
        report = {"cases": [], "calls": [], "results": [],
                  "text": "</script><script>unsafe</script>/*REPORT*//*TRANSFER*//*PROSE*/"}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "field.json"
            with patch("recovery_probe.web.FIELD", path):
                for raw in (None, "{}", "[", '{"results":[],"calls":false}', '{"results":[NaN]}'):
                    if raw is not None:
                        path.write_text(raw, encoding="utf-8")
                    self.assertIsNone(script_data(render(local), "field-data"))
                path.write_text(json.dumps(report), encoding="utf-8-sig")
                for live in (False, True):
                    html = render(local, live)
                    self.assertEqual(script_data(html, "field-data"), report)
                    self.assertEqual(script_data(html, "data"), local)
                    self.assertNotIn("<script>unsafe", html)

    def test_custom(self):
        case = {"id": "1", "observed": {"sku": "A"}, "expected": "write", "candidates": {}}
        other = dict(case, id="2", expected="reuse")
        self.assertEqual(custom({"records":[case,other]})["diagnosis"]["unresolved"], 1)
        with self.assertRaises(ValueError):
            custom({"records":[]})

    def test_http(self):
        data = json.loads(FROZEN.read_text(encoding="utf-8"))
        with patch("recovery_probe.web.run_benchmark", return_value=data), make_server(0) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                addr = f"http://127.0.0.1:{server.server_port}/"
                with urlopen(addr, timeout=5) as response:
                    self.assertIn("const live=true",response.read().decode())
                with urlopen(addr+"api/results", timeout=5) as response:
                    self.assertEqual(json.load(response), data)
                with self.assertRaises(HTTPError) as error:
                    urlopen(Request(addr+"api/run",data=b"{}"),timeout=5)
                self.assertEqual(error.exception.code,400)
                request = Request(addr+"api/run",data=b"{}", headers={"X-Experiment":"local"})
                with urlopen(request,timeout=5) as response:
                    self.assertEqual(json.load(response),data)
            finally:
                server.shutdown()
