#!/usr/bin/env python3
"""MCP bridge for Exit Reality.

An agent host (Claude Desktop, Cursor, anything MCP) speaks JSON-RPC on stdio;
it does not speak x402. This file is the adapter: it exposes the paid endpoints
as tools and, when a tool costs money, reads the 402 and pays it with a keypair
the operator supplies. The service never sees that key; it is only used here.

    EXIT_KEYPAIR=~/.config/solana/my-usdc-wallet.json python3 mcp_server.py

Three tools, deliberately matching the three endpoints:

  * `exit_quote`   one token: round-trip cost, sell-side risks, size sweep
  * `exit_batch`   two to eight tokens for the same price
  * `wallet_scan`  free: every position a wallet holds, at the size held

Without a keypair the paid tools still answer -- with the price and the reason
they could not pay, not a stack trace. `EXIT_TRIAL_KEY` spends a free trial
before any money is touched, so a demo costs nothing.

Protocol: MCP over stdio, one JSON object per line. No dependencies.
"""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("EXIT_BASE",
                      "https://exitreality.archlinuxonthinkpad.workers.dev"
                      ).rstrip("/")
KEYPAIR = os.environ.get("EXIT_KEYPAIR", "").strip()
TRIAL = os.environ.get("EXIT_TRIAL_KEY", "").strip()
# Cloudflare answers 403 to the default Python-urllib UA before the request
# reaches the service, so every request here carries its own.
UA = "exitreality-mcp/1.0"
PROTOCOL = "2024-11-05"

TOOLS = [
    {
        "name": "exit_quote",
        "description": (
            "Round-trip exit cost for one Solana token: quote the buy, quote the "
            "sell of the exact tokens received, and read the mint for sell-side "
            "risks a swap quote cannot see (transfer fee, transfer hook, pausable "
            "transfers, permanent delegate). Returns a verdict -- clean, costly, "
            "sell_taxed, sell_risk, no_exit, no_entry -- the net multiple after "
            "fees, the buy/sell impact asymmetry, and a size sweep. $0.005 USDC "
            "per call unless an EXIT_TRIAL_KEY is configured."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mint": {"type": "string",
                         "description": "Solana mint address (base58)."},
                "sol": {"type": "number", "default": 0.01,
                        "description": "Position size in SOL."},
            },
            "required": ["mint"],
            "additionalProperties": False,
        },
    },
    {
        "name": "exit_batch",
        "description": (
            "The same report for 2 to 8 Solana tokens in one paid call, so a "
            "portfolio check is one decision and one 0.005 USDC payment. Each "
            "token carries its own report or its own error; one unreachable pool "
            "does not void the rest."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mints": {"type": "array", "items": {"type": "string"},
                          "minItems": 2, "maxItems": 8,
                          "description": "2 to 8 mint addresses."},
                "sol": {"type": "number", "default": 0.01,
                        "description": "Position size in SOL, applied to each."},
            },
            "required": ["mints"],
            "additionalProperties": False,
        },
    },
    {
        "name": "exit_pressure",
        "description": (
            "Exit pressure for one Solana token: the round-trip cost of a fixed "
            "0.01 SOL position sampled every 15 minutes, with the drift over the "
            "last hour and day. Answers whether an exit that looked cheap is "
            "getting more expensive while the price is flat. $0.005 USDC unless "
            "an EXIT_TRIAL_KEY is configured; the free snapshot across 15 tokens "
            "is at /radar."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mint": {"type": "string",
                         "description": "Solana mint address (base58)."},
                "hours": {"type": "integer", "default": 24, "minimum": 1,
                          "maximum": 168,
                          "description": "How far back to read, in hours."},
            },
            "required": ["mint"],
            "additionalProperties": False,
        },
    },
    {
        "name": "wallet_scan",
        "description": (
            "Free. Every token position in a wallet, each quoted at the size "
            "held, with the exit cost and the rent locked in empty token "
            "accounts. Read-only; no signature, no payment."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "wallet": {"type": "string",
                           "description": "Solana wallet address (base58)."},
            },
            "required": ["wallet"],
            "additionalProperties": False,
        },
    },
]


class ToolError(Exception):
    pass


def fetch(url, headers=None, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               **(headers or {})})
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
        raw, hdrs, code = r.read(), dict(r.headers), r.status
    except urllib.error.HTTPError as e:
        raw, hdrs, code = e.read(), dict(e.headers), e.code
    except Exception as e:
        raise ToolError(f"cannot reach {BASE}: {type(e).__name__}")
    try:
        return code, json.loads(raw or b"{}"), hdrs
    except Exception:
        return code, raw[:1000].decode("utf-8", "replace"), hdrs


def paid(url):
    """Call a paid URL: spend a trial key if we have one, else pay."""
    headers = {"X-API-Key": TRIAL} if TRIAL else {}
    code, body, _ = fetch(url, headers)
    if code == 200:
        return body
    if code != 402:
        raise ToolError(f"HTTP {code}: {json.dumps(body)[:300]}")

    if not KEYPAIR:
        price = "$0.005 USDC"
        raise ToolError(
            f"payment required ({price}). Set EXIT_KEYPAIR to a USDC-funded "
            f"Solana keypair to pay automatically, or EXIT_TRIAL_KEY to use a "
            f"free trial. 402: {json.dumps(body)[:300]}")

    import x402_pay
    res = x402_pay.pay(url, os.path.expanduser(KEYPAIR))
    if res.get("error"):
        raise ToolError(res["error"])
    if res["status"] != 200:
        raise ToolError(f"payment sent but the call failed: HTTP "
                        f"{res['status']}: {json.dumps(res.get('body'))[:300]}")
    return res["body"]


def q(base, **params):
    return base + "?" + urllib.parse.urlencode(params)


def call_tool(name, args):
    """Run one tool. Returns the MCP result object."""
    args = args or {}
    try:
        if name == "exit_quote":
            mint = str(args.get("mint") or "").strip()
            if len(mint) < 32:
                raise ToolError("`mint` must be a base58 mint address")
            sol = float(args.get("sol") or 0.01)
            out = paid(q(f"{BASE}/v1/exit", mint=mint, sol=sol))
        elif name == "exit_batch":
            mints = [str(m).strip() for m in (args.get("mints") or [])
                     if str(m).strip()]
            if not 2 <= len(mints) <= 8:
                raise ToolError("`mints` must name 2 to 8 addresses")
            sol = float(args.get("sol") or 0.01)
            out = paid(q(f"{BASE}/v1/exit/batch",
                         mints=",".join(mints), sol=sol))
        elif name == "exit_pressure":
            mint = str(args.get("mint") or "").strip()
            if len(mint) < 32:
                raise ToolError("`mint` must be a base58 mint address")
            hours = int(args.get("hours") or 24)
            out = paid(q(f"{BASE}/v1/radar", mint=mint,
                         hours=max(1, min(hours, 168))))
        elif name == "wallet_scan":
            wallet = str(args.get("wallet") or "").strip()
            if len(wallet) < 32:
                raise ToolError("`wallet` must be a base58 wallet address")
            code, out, _ = fetch(q(f"{BASE}/scan", wallet=wallet))
            if code != 200:
                raise ToolError(f"HTTP {code}: {json.dumps(out)[:300]}")
        else:
            raise ToolError(f"no such tool: {name}")
    except ToolError as e:
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    except Exception as e:
        return {"content": [{"type": "text",
                             "text": f"{type(e).__name__}: {e}"}],
                "isError": True}
    text = out if isinstance(out, str) else json.dumps(out, indent=1)
    return {"content": [{"type": "text", "text": text}], "isError": False}


def handle(msg):
    """One JSON-RPC message -> one response, or None for a notification."""
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None,
                "error": {"code": -32600, "message": "invalid request"}}
    mid, method = msg.get("id"), msg.get("method")
    if mid is None and method and method.startswith("notifications/"):
        return None
    params = msg.get("params") or {}

    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "exit-reality", "version": "1.0"},
        }}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        return {"jsonrpc": "2.0", "id": mid,
                "result": call_tool(params.get("name"),
                                    params.get("arguments"))}
    return {"jsonrpc": "2.0", "id": mid,
            "error": {"code": -32601, "message": f"no such method: {method}"}}


def main(argv):
    if "--selftest" in argv:
        print(json.dumps({"serverInfo": {"name": "exit-reality", "version": "1.0"},
                          "base": BASE, "tools": [t["name"] for t in TOOLS],
                          "can_pay": bool(KEYPAIR), "trial": bool(TRIAL)},
                         indent=1))
        return 0
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            sys.stdout.write(json.dumps(
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": -32700, "message": "parse error"}}) + "\n")
            sys.stdout.flush()
            continue
        out = handle(msg)
        if out is not None:
            sys.stdout.write(json.dumps(out) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
