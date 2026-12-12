import json
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from threading import Thread
from recovery_probe.web import make_server, custom, render

FROZEN = Path(__file__).resolve().parents[1] / "evidence" / "results.json"


class WebTests(unittest.TestCase):
    def test_export_is_self_contained(self):
        body = render({"notes": "</script><script>unsafe</script>"})
        self.assertNotIn("<script>unsafe", body)
        self.assertIn("const live=false", body)
        self.assertNotIn("/*CSS*/", body)
        self.assertNotIn("/*JS*/", body)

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
                with self.assertRaises(HTTPError) as error:
                    urlopen(Request(addr+"api/run",data=b"{}"),timeout=5)
                self.assertEqual(error.exception.code,400)
                request = Request(addr+"api/run",data=b"{}", headers={"X-Experiment":"local"})
                with urlopen(request,timeout=5) as response:
                    self.assertEqual(json.load(response),data)
            finally:
                server.shutdown()
