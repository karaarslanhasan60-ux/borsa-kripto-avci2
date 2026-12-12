const BINANCE = "https://data-api.binance.vision/api/v3";
const STATE_KEY = "radar:latest:v1";

function json(data, status = 200, origin = "*") {
  return new Response(JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "access-control-allow-origin": origin,
      "access-control-allow-methods": "GET, OPTIONS",
      "access-control-allow-headers": "Content-Type"
    }
  });
}

function corsOrigin(request) {
  const origin = request.headers.get("Origin") || "";
  // Public, read-only radar data. Restrict browser access to GitHub Pages origins.
  if (/^https:\/\/[a-z0-9-]+\.github\.io$/i.test(origin)) return origin;
  return "*";
}

async function scanMarkets(env) {
  const response = await fetch(BINANCE + "/ticker/24hr", {
    headers: { "user-agent": "PiyasaRadari-Cloudflare/1.0" }
  });
  if (!response.ok) throw new Error("Binance ticker HTTP " + response.status);
  const tickers = await response.json();

  const markets = tickers
    .filter(t => t.symbol && t.symbol.endsWith("USDT"))
    .map(t => ({
      symbol: t.symbol,
      price: Number(t.lastPrice),
      change24h: Number(t.priceChangePercent),
      quoteVolume24h: Number(t.quoteVolume),
      trades24h: Number(t.count)
    }))
    .filter(t => Number.isFinite(t.price) && t.price > 0)
    .sort((a, b) => b.quoteVolume24h - a.quoteVolume24h);

  // Keep the scan bounded so one scheduled invocation stays within free-plan subrequest limits.
  const candidates = markets.slice(0, 15);
  const signals = [];

  await Promise.all(candidates.map(async market => {
    try {
      const url = BINANCE + "/klines?symbol=" + encodeURIComponent(market.symbol) + "&interval=1m&limit=6";
      const r = await fetch(url);
      if (!r.ok) return;
      const candles = await r.json();
      if (!Array.isArray(candles) || candles.length < 6) return;

      const closed = candles.slice(0, -1);
      const last = closed[closed.length - 1];
      const previous = closed.slice(0, -5);
      const baseline = previous.length
        ? previous.reduce((sum, c) => sum + Number(c[7]), 0) / previous.length
        : 0;
      const lastVolume = Number(last[7]);
      const volumeRatio = baseline > 0 ? lastVolume / baseline : null;
      const open = Number(last[1]);
      const close = Number(last[4]);
      const candleChange = open > 0 ? (close / open - 1) * 100 : 0;

      if (volumeRatio !== null && volumeRatio >= 2) {
        signals.push({
          symbol: market.symbol,
          price: market.price,
          change24h: market.change24h,
          oneMinuteChange: candleChange,
          volumeRatio,
          lastMinuteQuoteVolume: lastVolume,
          detectedAt: new Date().toISOString(),
          type: "VOLUME_SURGE"
        });
      }
    } catch (_) {
      // A single symbol failing must not cancel the full scan.
    }
  }));

  signals.sort((a, b) => b.volumeRatio - a.volumeRatio);
  const state = {
    ok: true,
    source: "Binance public market data",
    scannedAt: new Date().toISOString(),
    marketCount: markets.length,
    scannedTopSymbols: candidates.length,
    markets: markets.slice(0, 100),
    signals: signals.slice(0, 30)
  };

  await env.RADAR_KV.put(STATE_KEY, JSON.stringify(state), { expirationTtl: 300 });
  await env.RADAR_KV.put("radar:health:v1", JSON.stringify({
    ok: true,
    scannedAt: state.scannedAt,
    marketCount: state.marketCount,
    signalCount: state.signals.length
  }), { expirationTtl: 86400 });

  return state;
}

export default {
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(scanMarkets(env));
  },

  async fetch(request, env) {
    const origin = corsOrigin(request);
    if (request.method === "OPTIONS") {
      return new Response(null, {
        headers: {
          "access-control-allow-origin": origin,
          "access-control-allow-methods": "GET, OPTIONS",
          "access-control-allow-headers": "Content-Type",
          "access-control-max-age": "86400"
        }
      });
    }

    const url = new URL(request.url);
    if (request.method !== "GET") return json({ ok: false, error: "Method not allowed" }, 405, origin);

    if (url.pathname === "/api/health") {
      const health = await env.RADAR_KV.get("radar:health:v1", "json");
      return json(health || { ok: false, status: "İlk zamanlanmış tarama bekleniyor" }, 200, origin);
    }

    if (url.pathname === "/api/state") {
      const state = await env.RADAR_KV.get(STATE_KEY, "json");
      if (!state) return json({
        ok: false,
        status: "İlk tarama henüz tamamlanmadı. Cron görevinin çalışmasını bekleyin."
      }, 503, origin);
      return json(state, 200, origin);
    }

    return json({ ok: false, error: "Not found" }, 404, origin);
  }
};
