"""Market snapshots from the highest-liquidity indexed pool for the launch token."""
from functools import lru_cache
import math
import re
import time

import httpx


@lru_cache(maxsize=32)
def _candles(chain, contract, pool, window):
    network = {"ethereum": "eth", "bsc": "bsc"}[chain]
    try:
        response = httpx.get(
            f"https://api.geckoterminal.com/api/v2/networks/{network}/pools/{pool}/ohlcv/minute",
            params={"aggregate": 15, "limit": 32, "currency": "usd", "token": contract},
            timeout=4,
        )
        response.raise_for_status()
        rows = response.json()["data"]["attributes"]["ohlcv_list"]
        return sorted(
            row[:5] for row in rows
            if len(row) >= 5 and all(isinstance(value, (int, float)) and math.isfinite(value)
                                     for value in row[:5])
        )
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return []


@lru_cache(maxsize=32)
def _snapshot(chain, contract, window):
    response = httpx.get(
        f"https://api.dexscreener.com/token-pairs/v1/{chain}/{contract}", timeout=5
    )
    response.raise_for_status()
    pairs = [
        pair for pair in response.json()
        if pair.get("chainId") == chain
        and pair.get("baseToken", {}).get("address", "").lower() == contract
        and pair.get("priceUsd") is not None
    ]
    if not pairs:
        return {"status": "awaiting_pool"}
    pool = max(pairs, key=lambda pair: (pair.get("liquidity") or {}).get("usd") or 0)
    pair_address = pool.get("pairAddress", "")
    chart = (f"https://dexscreener.com/{chain}/{pair_address}"
             if re.fullmatch(r"0x[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24}|(?:-0x[0-9a-fA-F]{40}){1,4})?", pair_address) else None)
    candle_pools = [pair for pair in pairs
                    if re.fullmatch(r"0x[0-9a-fA-F]{40}", pair.get("pairAddress", ""))]
    candle_pool = max(candle_pools, key=lambda pair: (pair.get("liquidity") or {}).get("usd") or 0,
                      default=None)
    candles = (_candles(chain, contract, candle_pool["pairAddress"], int(time.time()) // 60)
               if candle_pool else [])
    return {
        "status": "live",
        "name": pool["baseToken"].get("name"),
        "candles": candles,
        "chart": chart,
        "symbol": pool["baseToken"].get("symbol"),
        "price": pool["priceUsd"],
        "change": (pool.get("priceChange") or {}).get("h24"),
        "volume": (pool.get("volume") or {}).get("h24"),
        "liquidity": (pool.get("liquidity") or {}).get("usd"),
        "updated": int(time.time()),
    }


def snapshot(chain, contract):
    try:
        return _snapshot(chain, contract, int(time.time()) // 30)
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return {"status": "unavailable"}
