from fastapi.testclient import TestClient

from app.main import app


def test_api_and_websocket():
    with TestClient(app) as c:
        assert c.get("/api/health").json()["live_execution"] is False
        cfg = c.get("/api/config").json()
        assert "min_rr" in cfg["strategy"] and cfg["disclaimer"]
        assert len(c.get("/api/candles?timeframe=5m&limit=50").json()) == 50
        assert "zones" in c.get("/api/analysis?timeframe=1h").json()
        assert c.get("/api/candles?timeframe=2m").status_code == 400
        bt = c.post("/api/backtest", json={"timeframe": "4h", "bars": 500, "overrides": {"min_rr": 3}})
        assert bt.status_code == 200 and "win_rate" in bt.json()["stats"]
        assert c.post("/api/backtest", json={"overrides": {"nope": 1}}).status_code == 422
        with c.websocket_connect("/ws/stream?timeframe=15m") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot" and snap["candles"]
            ws.send_json({"type": "subscribe", "timeframe": "1d"})
            msg = ws.receive_json()
            while msg["type"] != "snapshot":
                msg = ws.receive_json()
            assert msg["timeframe"] == "1d"
