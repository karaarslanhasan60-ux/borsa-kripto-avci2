# Piyasa Radari - Cloud Paper Engine

This is a separate Cloudflare Worker backend for the Binance Spot + Alpha paper-trading radar.
It never sends real orders and does not require Binance API keys.

## What it does
- Runs a scheduled scan once per minute (Cloudflare Cron Trigger).
- Reads public Binance Spot 24h tickers and 1-minute klines.
- Reads the public Binance Alpha token list and requests Alpha 1-minute klines.
- Calculates volume expansion, trade-count expansion, 1-minute momentum and taker-buy pressure.
- Keeps signals, virtual cash, positions and trade history in Cloudflare D1.
- Runs paper-only automatic entries and take-profit / stop-loss exits.
- Treats maximum supply as UNKNOWN until a trustworthy supply source verifies it; it never guesses.

## Deployment (one-time account setup)
1. Create a free Cloudflare account and open Workers & Pages.
2. Create a D1 database named \`piyasa-radari\`.
3. Run \`schema.sql\` in the D1 console.
4. In the Worker settings, create a Worker named \`piyasa-radari-paper-engine\` and paste \`src/index.js\`.
5. Bind the D1 database to the Worker with variable name \`DB\`.
6. Add a secret named \`CONTROL_TOKEN\` (a long random password; do not share it in chat).
7. Add the Cron Trigger \`* * * * *\` (once per minute).
8. Copy the Worker URL. The phone dashboard will use this URL and your control token.

The Worker API uses \`X-Control-Token\` for account-changing and portfolio endpoints.
Only \`/api/health\` is public. Keep the token private.

## API
- GET \`/api/health\`
- GET \`/api/state\`
- POST \`/api/robot\` with \`{"action":"start"}\` or \`{"action":"stop"}\`
- POST \`/api/settings\`
- POST \`/api/buy\`, \`{"symbol":"BTC","market":"SPOT","amount":100}\`
- POST \`/api/sell\`, \`{"symbol":"BTC","market":"SPOT"}\`
- POST \`/api/reset\`

## Notes
- Cron runs independently of the phone, but the scan is a one-minute scheduled batch, not a persistent WebSocket stream.
- Binance public endpoints can rate-limit or temporarily fail. A failed market fetch is not interpreted as zero supply or zero volume.
- Supply / market-cap enrichment is deliberately separate: if max supply cannot be verified, the token remains UNKNOWN and must not pass a low-supply filter.
- Backtest and paper fills are simplified estimates using the latest observed price and a 0.1% simulated fee; slippage is not modeled yet.
