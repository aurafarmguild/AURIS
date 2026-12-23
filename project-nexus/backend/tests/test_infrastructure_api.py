import tempfile
import time
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.infrastructure import Service, get_service, router
from app.engines.infrastructure.store import SimulationStore

BASE = "/api/v1/infrastructure"


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.service = Service(
            SimulationStore(Path(self.dir.name) / "api.db"), interval=0.02)
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_service] = lambda: self.service
        self.client = TestClient(app)

    def tearDown(self):
        self.service.clock.pause()
        self.client.close()
        self.dir.cleanup()

    def get(self, path, code=200):
        response = self.client.get(BASE + path)
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

    def post(self, path, body=None, code=200):
        response = self.client.post(BASE + path, json=body)
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

    def test_read_endpoints(self):
        overview = self.get("/overview")
        self.assertEqual((overview["electricity_status"], overview["water_status"],
                          overview["total_components"]), ("NORMAL", "NORMAL", 29))
        self.assertEqual(overview["isolated_components"], 1)  # open tie
        self.assertEqual(len(self.get("/components")["components"]), 29)
        detail = self.get("/components/e_tx_a")
        self.assertEqual(detail["inputs"], ["e_cb_a"])
        self.assertTrue(detail["allowed_failures"])
        for path in ("/status", "/simulation/status", "/events",
                     "/network/water", "/electricity/status",
                     "/electricity/network", "/water/status", "/water/network"):
            self.get(path)

    def test_fail_and_repair_change_the_calculation(self):
        state = self.post("/electricity/components/e_tx_a/fail",
                          {"failure_type": "transformer_failure"})
        self.assertEqual(state["electricity"]["summary"]["delivered_kw"], 1700)
        self.assertEqual(self.get("/overview")["electricity_status"], "DISRUPTED")
        state = self.post("/electricity/components/e_tx_a/repair")
        self.assertEqual(state["electricity"]["summary"]["delivered_kw"], 4000)
        history = self.get("/events/component/e_tx_a")["events"]
        self.assertEqual([e["event_type"] for e in history], ["FAILURE", "REPAIR"])
        self.assertEqual(self.get(f"/events/{history[0]['id']}"), history[0])

    def test_errors(self):
        body = {"failure_type": "pipeline_burst"}
        self.get("/components/nope", 404)
        self.get("/events/999", 404)
        self.get("/events/component/nope", 404)
        self.get("/gas/status", 422)
        self.post("/water/components/nope/fail", body, 404)
        self.post("/electricity/components/w_pipe_a/fail", body, 404)  # wrong network
        self.post("/electricity/components/e_tx_a/fail", body, 409)
        self.post("/electricity/components/e_tx_a/repair", code=409)
        self.post("/water/components/w_pipe_a/fail",
                  {**body, "severity": 2}, 422)
        self.post("/water/components/w_pipe_a/fail", {}, 422)
        self.post("/water/reservoirs/w_res", {}, 422)
        self.post("/simulation/advance", {"seconds": -1}, 422)
        self.assertEqual(self.get("/events")["total"], 1)  # only the first reset

    def test_controls(self):
        self.post("/water/components/w_valve_b/isolate")
        self.post("/water/components/w_valve_b/reconnect")
        self.post("/water/components/w_pump/maintenance/start")
        self.post("/water/components/w_pump/maintenance/end")
        self.post("/water/components/w_zone_a/demand", {"demand": 300})
        self.post("/water/reservoirs/w_res", {"inflow_m3h": 500})
        self.assertEqual(self.post("/simulation/advance",
                                   {"seconds": 120})["sim_time"], 120)
        self.assertEqual(self.post("/simulation/reset")["sim_time"], 0)
        self.assertGreater(self.get("/events")["total"], 1)

    def test_resume_pause_and_reset(self):
        self.assertFalse(self.get("/simulation/status")["running"])
        self.assertTrue(self.post("/simulation/resume", {"speed": 600})["running"])
        deadline = time.time() + 5
        while (self.get("/simulation/status")["sim_time"] == 0
               and time.time() < deadline):
            time.sleep(0.02)
        paused = self.post("/simulation/pause")
        self.assertFalse(paused["running"])
        self.assertGreater(paused["sim_time"], 0)
        time.sleep(0.1)
        self.assertEqual(self.get("/simulation/status")["sim_time"],
                         paused["sim_time"])
        self.post("/simulation/resume")
        self.post("/simulation/reset")
        self.assertFalse(self.get("/simulation/status")["running"])


if __name__ == "__main__":
    unittest.main()
