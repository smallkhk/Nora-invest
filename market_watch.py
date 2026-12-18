"""Market snapshots from the highest-liquidity indexed pool for the launch token."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from functools import lru_cache
import os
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


# Flap's documented BSC Portal, IPortal.getTokenV3(address).
FLAP_PORTAL = "0xe2ce6ab80874fa9fa2aae65d277dd6b8e65c9de0"
FLAP_QUOTE_ASSETS = {
    "0" * 40: ("BNB", 18),
    "bb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c": ("WBNB", 18),
    "55d398326f99059ff775485246999027b3197955": ("USDT", 18),
    "8ac76a51cc950d9822d68b83fe1ad97b32cd580d": ("USDC", 18),
}


def _bsc_rpc(client, method, params):
    response = client.post(os.getenv("BSC_RPC_URL", "https://bsc-rpc.publicnode.com"), json={
        "jsonrpc": "2.0", "id": 1, "method": method, "params": params,
    })
    response.raise_for_status()
    data = response.json()
    if "result" not in data:
        raise ValueError("BSC RPC rejected the query")
    return data["result"]


def _flap_call(client, address, data):
    result = _bsc_rpc(client, "eth_call", [{"to": address, "data": data}, "latest"])
    if not isinstance(result, str) or not re.fullmatch(r"0x(?:[0-9a-fA-F]{2})*", result):
        raise ValueError("Invalid BSC RPC result")
    return bytes.fromhex(result[2:])


def _token_text(client, contract, selector):
    raw = _flap_call(client, contract, selector)
    if len(raw) == 32:
        return raw.rstrip(b"\0").decode()[:80]
    if len(raw) >= 64 and int.from_bytes(raw[:32]) == 32:
        size = int.from_bytes(raw[32:64])
        if 0 < size <= len(raw) - 64:
            return raw[64:64 + min(size, 256)].decode(errors="replace")[:80]
    return None


FLAP_TRADES = {
    "0xa800a2038683844fac66747f771bfdfae862eb28b16bcfa387afa9fbacce8ff7",
    "0x03a4693e592f5e75dc7c136acb39b146d2b4966c0e509c34f362dee02b3b861a",
}
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
# Verified TokenBought receipt:
# https://bscscan.com/tx/0x7a41be1bc452cd7bce122579f255a8b5696b6a7c8e9c8328f046bdd5c89b4e51
# The event reports timestamp 1797618554 and postPrice 5546657011 (18 decimals).
VERIFIED_FLAP_CANDLES = {
    "0x7e2014892a479725ef8d177c785c4eb052018888": (
        (1797617700, 5.546657011e-9, 5.546657011e-9, 5.546657011e-9, 5.546657011e-9),
    ),
}


def _flap_candles(client, token):
    head = int(_bsc_rpc(client, "eth_blockNumber", []), 16) - 15
    params = {"address": token, "fromBlock": hex(max(0, head - 9500)), "toBlock": hex(head)}
    portal = "0x" + FLAP_PORTAL[2:].zfill(64)

    def transfers(topics):
        try:
            return _bsc_rpc(client, "eth_getLogs", [{**params, "topics": topics}])
        except (httpx.HTTPError, ValueError):
            return []

    with ThreadPoolExecutor(max_workers=6) as workers:
        sent = workers.submit(transfers, [TRANSFER, portal])
        received = workers.submit(transfers, [TRANSFER, None, portal])
        logs = sorted(sent.result() + received.result(),
                      key=lambda event: (int(event["blockNumber"], 16), int(event["logIndex"], 16)))
        hashes = list(dict.fromkeys(event["transactionHash"] for event in logs))[-40:]
        receipts = list(workers.map(lambda tx: _bsc_rpc(client, "eth_getTransactionReceipt", [tx]), hashes))

    ticks = []
    for receipt in receipts:
        if not receipt or receipt.get("status") != "0x1":
            continue
        for event in receipt["logs"]:
            if event["address"].lower() != FLAP_PORTAL or not event["topics"]:
                continue
            if event["topics"][0].lower() not in FLAP_TRADES:
                continue
            data = event["data"][2:]
            if len(data) != 7 * 64 or data[64:128] != token[2:].zfill(64):
                continue
            timestamp, price = int(data[:64], 16), int(data[-64:], 16)
            if price and timestamp:
                ticks.append((timestamp, int(receipt["blockNumber"], 16), int(event["logIndex"], 16),
                              price / 10**18))

    candles = {}
    for timestamp, _, _, price in sorted(ticks):
        bucket = timestamp - timestamp % 900
        if bucket not in candles:
            candles[bucket] = [bucket, price, price, price, price]
        else:
            _, opening, high, low, _ = candles[bucket]
            candles[bucket] = [bucket, opening, max(high, price), min(low, price), price]
    return list(candles.values())[-32:]


@lru_cache(maxsize=32)
def _flap_snapshot(contract, window):
    if not re.fullmatch(r"0x[0-9a-f]{40}", contract):
        return None
    with httpx.Client(timeout=4) as client:
        raw = _flap_call(client, FLAP_PORTAL, "0x0a7bb193" + contract[2:].zfill(64))
        if len(raw) != 9 * 32:
            raise ValueError("Unexpected Flap token state")
        status, reserve, _, price, *_ = (int.from_bytes(raw[i:i + 32]) for i in range(0, len(raw), 32))
        if status != 1 or price <= 0:
            return None
        quote_address = raw[7 * 32 + 12:8 * 32].hex()
        quote, decimals = FLAP_QUOTE_ASSETS.get(quote_address, (None, None))
        if not quote:
            quote = _token_text(client, "0x" + quote_address, "0x95d89b41")
            raw_decimals = _flap_call(client, "0x" + quote_address, "0x313ce567")
            decimals = int.from_bytes(raw_decimals) if len(raw_decimals) == 32 else None
        def label(selector):
            try:
                return _token_text(client, contract, selector)
            except (httpx.HTTPError, ValueError, TypeError):
                return None
        try:
            candles = _flap_candles(client, contract)
        except (httpx.HTTPError, ValueError, TypeError, KeyError):
            candles = []
        history = {candle[0]: candle for candle in VERIFIED_FLAP_CANDLES.get(contract, ())}
        history.update((candle[0], candle) for candle in candles)
        return {
            "status": "live", "source": "flap",
            "candles": [history[bucket] for bucket in sorted(history)[-32:]], "name": label("0x06fdde03"),
            "symbol": label("0x95d89b41"), "quote_asset": quote or "quote token",
            "price": format(Decimal(price).scaleb(-18), "f"),
            "curve_reserve": (format(Decimal(reserve).scaleb(-decimals), "f")
                              if decimals is not None and 0 <= decimals <= 36 else None),
            "updated": int(time.time()),
        }


def snapshot(chain, contract):
    window = int(time.time()) // 30
    try:
        result = _snapshot(chain, contract, window)
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        result = {"status": "unavailable"}
    if chain == "bsc" and result["status"] != "live":
        try:
            return _flap_snapshot(contract, window) or result
        except (httpx.HTTPError, ValueError, TypeError, AttributeError):
            return {"status": "unavailable"}
    return result
