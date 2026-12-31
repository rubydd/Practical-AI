"""Restricted pilot access: synthetic credentials and isolated empty data."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import base64
import unittest

from app import create_app

PILOT = {
    "ATTENDANCE_HOSTED": "1",
    "ATTENDANCE_PUBLIC_ORIGIN": "https://pilot.example.test",
    "ATTENDANCE_PILOT_USERNAME": "mock-staff",
    "ATTENDANCE_PILOT_PASSWORD": "synthetic-test-password",
}


class PilotAccessTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.addCleanup(patch.stopall)
        patch("app.ROOT", self.root).start()
        patch.dict("os.environ", {key: "" for key in (*PILOT, "RENDER")}).start()

    def client(self, config):
        with patch.dict("os.environ", config):
            return create_app(self.root).test_client()

    def headers(self, password=PILOT["ATTENDANCE_PILOT_PASSWORD"]):
        token = base64.b64encode(f'{PILOT["ATTENDANCE_PILOT_USERNAME"]}:{password}'.encode()).decode()
        return {"Authorization": f"Basic {token}"}

    def test_local_only_default_and_hosted_fail_closed(self):
        client = self.client({})
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.get("/api/files", base_url="https://outside.example.test").status_code, 503)
        self.assertEqual(client.get("/api/files", environ_overrides={"REMOTE_ADDR": "192.0.2.1"}).status_code, 503)
        for config in ({"RENDER": "true"}, {"ATTENDANCE_HOSTED": "1"},
                       {**PILOT, "ATTENDANCE_PILOT_PASSWORD": "short"},
                       {**PILOT, "ATTENDANCE_PUBLIC_ORIGIN": "http://pilot.example.test"}):
            self.assertEqual(self.client(config).get("/api/files").status_code, 503)

    def test_auth_covers_pages_reads_downloads_and_writes(self):
        client = self.client(PILOT)
        for method, path in (("GET", "/"), ("GET", "/database"), ("GET", "/api/files"),
                             ("GET", "/api/email-tasks"), ("GET", "/api/download/master"),
                             ("GET", "/api/download/course"), ("GET", "/api/download/session/1"),
                             ("GET", "/api/download/original/" + "a"*64), ("POST", "/api/assistant/students"),
                             ("POST", "/api/upload"), ("POST", "/api/masters"),
                             ("DELETE", "/api/masters"), ("POST", "/api/reviews"), ("POST", "/api/transfers"), ("GET", "/students"), ("POST", "/api/students/search"), ("POST", "/api/students/profile")):
            with self.subTest(method=method, path=path):
                response = client.open(path, method=method)
                self.assertEqual(response.status_code, 401)
                self.assertIn("Basic", response.headers["WWW-Authenticate"])
                self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(client.get("/api/files", headers=self.headers("wrong")).status_code, 401)
        response = client.get("/api/files", headers=self.headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        # The trusted HTTPS origin works behind a proxy even if WSGI uses HTTP.
        self.assertEqual(client.post("/api/upload", headers={**self.headers(),
            "Origin": PILOT["ATTENDANCE_PUBLIC_ORIGIN"]}).status_code, 400)
        self.assertEqual(client.post("/api/upload", headers={**self.headers(),
            "Origin": "https://outside.example.test"}).status_code, 403)
