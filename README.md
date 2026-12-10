# Exit Reality MCP

An MCP bridge for [Exit Reality](https://exitreality.archlinuxonthinkpad.workers.dev),
a Solana service that prices the **sell side** of a token: the round-trip cost
of the exact tokens a buy would return, plus the Token-2022 sell risks a swap
quote cannot see — transfer fee, transfer hook, pausable transfers, permanent
delegate, frozen default state.

A token can quote a 0.0% sell and still be unsellable. This is the check for
that.

Four tools, one file, no dependencies:

| tool | what it answers | price |
|---|---|---|
| `exit_quote` | one token: round-trip cost, sell-side risks, size sweep | $0.005 USDC |
| `exit_batch` | 2–8 tokens, each with its own report or error | $0.005 USDC total |
| `exit_pressure` | one token over time: round-trip cost sampled every 15 minutes, with 1h/24h drift | $0.005 USDC |
| `wallet_scan` | every position a wallet holds, at the size held, plus rent locked in empty token accounts | free |

## Install

Download the bridge — do not retype it:

```sh
curl -O https://exitreality.archlinuxonthinkpad.workers.dev/mcp_server.py
```

Python 3.9+, standard library only.

## Configure

Claude Desktop (`~/Library/Application Support/Claude/claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "exit-reality": {
      "command": "python3",
      "args": ["/absolute/path/to/mcp_server.py"],
      "env": {
        "EXIT_TRIAL_KEY": "tr_..."
      }
    }
  }
}
```

Cursor, or any host that takes a command plus env, uses the same shape.

Environment:

| variable | meaning |
|---|---|
| `EXIT_BASE` | service base URL; defaults to the public host |
| `EXIT_TRIAL_KEY` | a free trial key; spent before any money |
| `EXIT_KEYPAIR` | path to a Solana keypair JSON holding USDC; used to pay the 402 locally |

The keypair never leaves your machine. The bridge reads the 402, signs the
`exact` transfer itself, and sends the signature in `PAYMENT-SIGNATURE`.

## Free first

A trial key is issued by the service, not by a human:

```sh
curl -s https://exitreality.archlinuxonthinkpad.workers.dev/trial
```

Three calls, one key per client per day, no account. `wallet_scan` is always
free and needs no key.

## Example

`exit_quote` for BONK at 0.01 SOL returns, in part:

```json
{
  "roundtrip": {
    "verdict": "clean",
    "net_multiple": 0.99005,
    "buy":  { "sol_in": 10000000, "impact_pct": 0.02 },
    "sell": { "sol_out": 9900500, "impact_pct": 0.03 }
  },
  "sweep": { "rows": [ "… nine sizes …" ] },
  "mint_risks": { "transfer_fee": null, "transfer_hook": null }
}
```

`net_multiple` is what survives a full round trip: 0.99 means a 1% haircut
before the token moves. `verdict` is one of `clean`, `costly`, `sell_taxed`,
`sell_risk`, `no_exit`, `no_entry`.

## Payment

x402 v2, scheme `exact`, Solana mainnet, 0.005 USDC per call. The 402 carries a
`bazaar` discovery extension, and it points at the free trial in the same body,
so an agent that will not pay blind can still see the answer.

## What this is not

Not investment advice, not a price feed, not a guarantee that a pool will fill
your size. It reports what the quote and the mint account say right now, with
the timestamp on every answer.

MIT.
