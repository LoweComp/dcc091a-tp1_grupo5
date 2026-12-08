import os
import unittest
from unittest.mock import MagicMock, patch

os.environ["DISABLE_OTEL"] = "true"

from fastapi.testclient import TestClient
from app.main import app

class TestBackendAPI(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_info_endpoint(self):
        response = self.client.get("/api/info")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "operational")

    def test_liveness_probe(self):
        response = self.client.get("/healthz/liveness")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "alive")

    @patch("app.main.get_db_connection")
    def test_readiness_probe_healthy(self, mock_db):
        mock_conn = MagicMock()
        mock_db.return_value = mock_conn
        response = self.client.get("/healthz/readiness")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ready")

if __name__ == "__main__":
    unittest.main()