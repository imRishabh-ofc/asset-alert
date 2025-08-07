# © 2025 Rishabh Pandey. All rights reserved.

import yfinance as yf

def fetch_nse_stock(symbol: str):
    try:
        if not symbol.endswith(".NS"):
            symbol += ".NS"
        stock = yf.Ticker(symbol)
        info = stock.info

        return {
            "symbol": symbol,
            "name": info.get("longName", symbol),
            "lastPrice": info.get("currentPrice", 0.0),
            "previousClose": info.get("previousClose", 0.0),
            "change": round(info.get("currentPrice", 0.0) - info.get("previousClose", 0.0), 2),
            "pChange": round(((info.get("currentPrice", 0.0) - info.get("previousClose", 0.0)) / info.get("previousClose", 1.0)) * 100, 2),
        }
    except Exception as e:
        print(f"Error fetching data for {symbol}: {e}")
        return None
