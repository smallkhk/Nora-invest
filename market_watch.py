"""Market snapshots from the highest-liquidity indexed pool for the launch token."""
from functools import lru_cache
import re
import time

import httpx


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
    return {
        "status": "live",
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
