"""
XAU/USD Signal Dashboard — FastAPI entry point.

    uvicorn app.main:app --reload --port 8000

ANALYSIS & ALERTS ONLY. This server contains no order-execution code.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.config import settings, strategy_config
from app.data.factory import create_provider
from app.services.market_service import MarketService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.enable_live_execution:
        logging.warning("ENABLE_LIVE_EXECUTION is set, but no execution module exists. Ignoring.")
    provider = create_provider(settings)
    market = MarketService(provider, settings, strategy_config)
    await market.start()
    app.state.market = market
    logging.getLogger("app").info("Started with provider=%s watch=%s", provider.name, settings.watch_list)
    yield
    await market.stop()


app = FastAPI(title="XAU/USD Signal Dashboard", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
