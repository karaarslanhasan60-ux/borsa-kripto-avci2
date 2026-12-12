const VERSION = "radar-bg-1";
const BINANCE_ENDPOINTS = [
  "https://api.binance.com/api/v3/ticker/24hr",
  "https://api1.binance.com/api/v3/ticker/24hr",
  "https://data-api.binance.vision/api/v3/ticker/24hr"
];

const json = (data, status = 200) => new Response(JSON.stringify(data), {
  status,
  headers: {
    "content-type": "application/json; charset=utf-8",
    "access-control-allow-origin": "*",
    "access-control-allow-methods": "GET,POST,OPTIONS",
    "access-control-allow-headers": "content-type"
  }
});

async function getBinanceTickers() {
  let lastError;
  for (const url of BINANCE_ENDPOINTS) {
    try {
      const response = await fetch(url, {
        headers: { "accept": "application/json" },
        cf: { cacheTtl: 0, cacheEverything: false }
      });
      if (!response.ok) throw new Error("Binance HTTP " + response.status);
      const data = await response.json();
      if (!Array.isArray(data)) throw new Error("Binance ticker response invalid");
      return { data, source: url };
    } catch (error) {
      lastError = error;
    }
  }
  throw lastError || new Error("Binance endpoints unavailable");
}

function normalizeTicker(t) {
  return {
    symbol: t.symbol,
    price: Number(t.lastPrice),
    change24h: Number(t.priceChangePercent),
    quoteVolume: Number(t.quoteVolume),
    trades24h: Number(t.count),
    high24h: Number(t.highPrice),
    low24h: Number(t.lowPrice),
    bid: Number(t.bidPrice),
    ask: Number(t.askPrice)
  };
}

async function runMarketScan(env) {
  const startedAt = new Date().toISOString();
  try {
    if (!env.RADAR_KV) throw new Error("RADAR_KV binding missing");
    const result = await getBinanceTickers();
    const markets = result.data
      .filter(t => typeof t.symbol === "string" && t.symbol.endsWith("USDT"))
      .filter(t => !/(UP|DOWN|BULL|BEAR)USDT$/.test(t.symbol))
      .map(normalizeTicker)
      .filter(t => Number.isFinite(t.price) && t.price > 0);

    const byVolume = [...markets].sort((a, b) => b.quoteVolume - a.quoteVolume);
    const byGain = [...markets].sort((a, b) => b.change24h - a.change24h);
    const byTrades = [...markets].sort((a, b) => b.trades24h - a.trades24h);
    const snapshot = {
      version: VERSION,
      updatedAt: new Date().toISOString(),
      source: result.source,
      marketCount: markets.length,
      markets,
      topVolume: byVolume.slice(0, 50),
      topGainers: byGain.slice(0, 50),
      topTrades: byTrades.slice(0, 50)
    };

    await env.RADAR_KV.put("market:latest", JSON.stringify(snapshot));
    await env.RADAR_KV.put("market:status", JSON.stringify({
      ok: true,
      version: VERSION,
      startedAt,
      finishedAt: snapshot.updatedAt,
      marketCount: markets.length,
      source: result.source,
      error: null
    }));
    return snapshot;
  } catch (error) {
    const status = {
      ok: false,
      version: VERSION,
      startedAt,
      finishedAt: new Date().toISOString(),
      error: String(error && error.message || error)
    };
    if (env.RADAR_KV) {
      await env.RADAR_KV.put("market:status", JSON.stringify(status)).catch(() => {});
    }
    throw error;
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method === "OPTIONS") return new Response(null, { headers: {
      "access-control-allow-origin": "*",
      "access-control-allow-methods": "GET,POST,OPTIONS",
      "access-control-allow-headers": "content-type"
    }});

    if (url.pathname === "/" || url.pathname === "/health") {
      let status = null;
      if (env.RADAR_KV) {
        const raw = await env.RADAR_KV.get("market:status");
        status = raw ? JSON.parse(raw) : null;
      }
      return json({
        ok: true,
        service: "Piyasa Radari Arka Plan Motoru",
        version: VERSION,
        cron: "every-minute",
        status
      });
    }

    if (url.pathname === "/api/market") {
      const raw = env.RADAR_KV ? await env.RADAR_KV.get("market:latest") : null;
      if (!raw) return json({ ok: false, error: "Henüz piyasa taraması yapılmadı." }, 503);
      return json(JSON.parse(raw));
    }

    if (url.pathname === "/api/status") {
      const raw = env.RADAR_KV ? await env.RADAR_KV.get("market:status") : null;
      return json(raw ? JSON.parse(raw) : { ok: false, error: "Henüz durum kaydı yok." });
    }

    if (url.pathname === "/api/scan" && request.method === "POST") {
      try {
        const snapshot = await runMarketScan(env);
        return json({ ok: true, updatedAt: snapshot.updatedAt, marketCount: snapshot.marketCount });
      } catch (error) {
        return json({ ok: false, error: String(error && error.message || error) }, 502);
      }
    }

    return json({ ok: false, error: "Not found" }, 404);
  },

  async scheduled(controller, env, ctx) {
    ctx.waitUntil(runMarketScan(env));
  }
};
