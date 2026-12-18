"""REST + WebSocket routes."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from app.backtest.engine import run_backtest
from app.config import TIMEFRAMES, StrategyConfig
from app.data.base import closed_only
from app.services.market_service import Client, MarketService, candles_to_json
from app.strategy.risk import position_size

router = APIRouter()

DISCLAIMER = (
    "Educational analysis tool only — not financial advice. Trading leveraged "
    "products such as XAU/USD carries a high risk of loss. Signals are generated "
    "by simple rules, can be wrong, and past/backtested performance does not "
    "guarantee future results. This app never places orders."
)


def svc(request: Request) -> MarketService:
    return request.app.state.market


def check_tf(tf: str) -> str:
    if tf not in TIMEFRAMES:
        raise HTTPException(400, f"timeframe must be one of {list(TIMEFRAMES)}")
    return tf


@router.get("/api/health")
async def health(request: Request):
    s = svc(request)
    return {"status": "ok", "provider": s.provider.name, "symbol": s.symbol, "price": s.price,
            "live_execution": False}


@router.get("/api/config")
async def get_config(request: Request):
    s = svc(request)
    return {
        "symbol": s.symbol, "provider": s.provider.name, "timeframes": list(TIMEFRAMES),
        "watch_timeframes": s.settings.watch_list, "strategy": s.cfg.model_dump(),
        "strategy_schema": StrategyConfig.model_json_schema()["properties"],
        "disclaimer": DISCLAIMER, "live_execution": False,
    }


@router.get("/api/candles")
async def get_candles(request: Request, timeframe: str = "15m", limit: int = Query(500, le=5000)):
    s = svc(request)
    df = await s.provider.get_candles(s.symbol, check_tf(timeframe), limit)
    return candles_to_json(df)


@router.get("/api/analysis")
async def get_analysis(request: Request, timeframe: str = "15m"):
    s = svc(request)
    st = s.state[check_tf(timeframe)]
    if st.analysis is None:
        await s.refresh(timeframe, emit=False)
    return st.analysis


@router.get("/api/signals")
async def get_signals(request: Request, timeframe: str | None = None, limit: int = 100):
    if timeframe:
        check_tf(timeframe)
    return svc(request).list_signals(timeframe, limit)


class BacktestRequest(BaseModel):
    timeframe: str = "1h"
    bars: int = Field(2000, ge=100, le=5000)
    overrides: dict = Field(default_factory=dict, description="StrategyConfig fields to override")


@router.post("/api/backtest")
async def backtest(request: Request, body: BacktestRequest):
    s = svc(request)
    tf = check_tf(body.timeframe)
    unknown = set(body.overrides) - set(StrategyConfig.model_fields)
    if unknown:
        raise HTTPException(422, f"unknown strategy parameters: {sorted(unknown)}")
    try:
        cfg = StrategyConfig(**{**s.cfg.model_dump(), **body.overrides})
    except Exception as exc:
        raise HTTPException(422, f"invalid overrides: {exc}") from exc
    df = await s.provider.get_candles(s.symbol, tf, body.bars)
    df = closed_only(df, tf, s.provider.now())
    if len(df) < 100:
        raise HTTPException(400, "not enough candles for a backtest")
    result = await asyncio.to_thread(run_backtest, df, cfg, tf, s.symbol)
    result["disclaimer"] = DISCLAIMER
    return result


class SizeRequest(BaseModel):
    balance: float = Field(gt=0)
    risk_pct: float = Field(gt=0, le=100)
    entry: float = Field(gt=0)
    sl: float = Field(gt=0)


@router.post("/api/risk/position-size")
async def risk_size(request: Request, body: SizeRequest):
    try:
        return position_size(body.balance, body.risk_pct, body.entry, body.sl,
                             svc(request).cfg.contract_size_oz)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.websocket("/ws/stream")
async def stream(ws: WebSocket, timeframe: str = "15m"):
    """
    Client -> server messages:
      {"type": "subscribe", "timeframe": "1h"}   switch timeframe (new snapshot)
      {"type": "ping"}                           keep-alive
    """
    await ws.accept()
    market: MarketService = ws.app.state.market
    client = Client(ws=ws, timeframe=timeframe if timeframe in TIMEFRAMES else "15m")
    await market.subscribe(client, client.timeframe)
    try:
        while True:
            msg = await ws.receive_json()
            if msg.get("type") == "subscribe" and msg.get("timeframe") in TIMEFRAMES:
                await market.subscribe(client, msg["timeframe"])
            elif msg.get("type") == "ping":
                await market._send(client, {"type": "pong"})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        market.clients.discard(client)
