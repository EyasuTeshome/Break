"""Builds the configured data provider. Register new adapters here."""

from __future__ import annotations

from app.config import AppSettings
from app.data.base import MarketDataProvider
from app.data.mock_provider import MockProvider
from app.data.providers import (
    ApiNinjasProvider,
    CSVProvider,
    MT5Provider,
    OandaProvider,
    TwelveDataProvider,
)


def create_provider(settings: AppSettings) -> MarketDataProvider:
    name = settings.data_provider.lower()
    if name == "mock":
        return MockProvider(settings)
    if name == "csv":
        return CSVProvider(settings.csv_path)
    if name == "twelvedata":
        return TwelveDataProvider(settings.twelvedata_api_key)
    if name == "oanda":
        return OandaProvider(settings.oanda_api_key, settings.oanda_environment)
    if name == "apininjas":
        return ApiNinjasProvider(settings.apininjas_api_key, history_csv=settings.csv_path)
    if name == "mt5":
        return MT5Provider()
    raise ValueError(f"Unknown DATA_PROVIDER '{settings.data_provider}'")
