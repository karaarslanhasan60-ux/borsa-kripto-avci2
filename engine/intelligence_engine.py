#!/usr/bin/env python3
"""Public-data intelligence snapshots for the mobile paper-trading dashboard.
No trading credentials or order endpoints are used.
"""
import json, os, re, time, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone

UA = "Mozilla/5.0 (compatible; KriptoRadar/1.0; +https://github.com/karaarslanhasan60-ux/borsa-kripto-avci2)"
OUT = "data/intelligence.json"

def get_json(url, headers=None, timeout=18):
    h = {"User-Agent": UA, "Accept": "application/json"}
    if headers: h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))

def get_text(url, timeout=18):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def unwrap(obj):
    if isinstance(obj, dict):
        for k in ("data", "result", "list", "tokens", "rows"):
            v = obj.get(k)
            if isinstance(v, list): return v
            if isinstance(v, dict):
                got = unwrap(v)
                if got: return got
    if isinstance(obj, list): return obj
    return []

def pick(d, *keys, default=None):
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""): return d[k]
    return default

def f(v):
    try: return float(v)
    except (TypeError, ValueError): return 0.0

def alpha_data():
    base = "https://www.binance.com"
    token_url = base + "/bapi/defi/v1/public/wallet-direct/buw/wallet/cex/alpha/all/token/list"
    ticker_url = base + "/bapi/defi/v1/public/alpha-trade/ticker"
    tokens = unwrap(get_json(token_url))
    tickers = unwrap(get_json(ticker_url))
    by_id = {}
    for t in tokens:
        tid = str(pick(t, "alphaId", "tokenId", "id", "alphaTokenId", default=""))
        if tid: by_id[tid] = t
    rows = []
    for x in tickers:
        sym = str(pick(x, "symbol", "s", default=""))
        m = re.match(r"ALPHA_(\d+)USDT$", sym)
        if not m: continue
        token = by_id.get(m.group(1), {})
        rows.append({
            "market": "ALPHA", "symbol": str(pick(token, "symbol", "tokenSymbol", "ticker", default=sym)),
            "pair": sym, "token_id": m.group(1),
            "name": str(pick(token, "name", "tokenName", default="")),
            "price": f(pick(x, "lastPrice", "price", "c")),
            "change_24h": f(pick(x, "priceChangePercent", "changePercent", "P")),
            "quote_volume_24h": f(pick(x, "quoteVolume", "amount", "quoteVol")),
            "volume_24h": f(pick(x, "volume", "baseVolume")),
            "source": "Binance Alpha public ticker"
        })
    rows.sort(key=lambda z: z["quote_volume_24h"], reverse=True)
    return {"count": len(rows), "tokens_seen": len(tokens), "items": rows[:250]}

def futures_data():
    tickers = get_json("https://fapi.binance.com/fapi/v1/ticker/24hr")
    rows = [x for x in tickers if x.get("symbol", "").endswith("USDT")]
    rows.sort(key=lambda x: f(x.get("quoteVolume")), reverse=True)
    premiums = get_json("https://fapi.binance.com/fapi/v1/premiumIndex")
    pmap = {x.get("symbol"): x for x in premiums if isinstance(x, dict)}
    out = []
    for x in rows[:100]:
        p = pmap.get(x["symbol"], {})
        out.append({
            "symbol": x["symbol"], "price": f(x.get("lastPrice")),
            "change_24h": f(x.get("priceChangePercent")),
            "quote_volume_24h": f(x.get("quoteVolume")),
            "trades_24h": int(f(x.get("count"))),
            "funding_rate": f(p.get("lastFundingRate")),
            "mark_price": f(p.get("markPrice")),
            "index_price": f(p.get("indexPrice")),
            "next_funding_time": int(f(p.get("nextFundingTime")))
        })
    return {"count": len(rows), "items": out}

def market_metadata():
    key = os.environ.get("COINGECKO_DEMO_API_KEY", "").strip()
    if not key: return {"available": False, "reason": "CoinGecko Demo API anahtarı eklenmedi.", "items": []}
    headers = {"x-cg-demo-api-key": key}
    rows = []
    for page in (1, 2):
        url = "https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=250&page=%d&sparkline=false" % page
        try: rows.extend(get_json(url, headers=headers))
        except Exception as e: return {"available": False, "reason": "CoinGecko veri erişimi başarısız: " + str(e)[:180], "items": []}
    items = []
    for x in rows:
        items.append({
            "id": x.get("id"), "symbol": str(x.get("symbol", "")).upper(),
            "name": x.get("name"), "price": f(x.get("current_price")),
            "market_cap": f(x.get("market_cap")), "circulating_supply": f(x.get("circulating_supply")),
            "total_supply": f(x.get("total_supply")), "max_supply": f(x.get("max_supply")),
            "market_cap_rank": x.get("market_cap_rank"),
            "source": "CoinGecko Demo API"
        })
    return {"available": True, "items": items}

def social_data(symbols):
    items, errors = [], []
    # Reddit's public JSON search is best-effort and can be rate-limited.
    for symbol in symbols[:18]:
        q = urllib.parse.urlencode({"q": '"' + symbol.replace("USDT", "") + '" crypto', "sort": "new", "limit": 8, "t": "day"})
        url = "https://www.reddit.com/search.json?" + q
        try:
            data = get_json(url, headers={"User-Agent": "android:kripto-radar:v1.0 (public market research)"})
            children = data.get("data", {}).get("children", [])
            for child in children:
                p = child.get("data", {})
                items.append({"network": "Reddit", "symbol": symbol, "title": p.get("title", ""),
                              "text": re.sub(r"<[^>]+>", " ", p.get("selftext", ""))[:500],
                              "url": "https://www.reddit.com" + p.get("permalink", ""),
                              "created_utc": p.get("created_utc"), "score": p.get("score", 0),
                              "comments": p.get("num_comments", 0), "source": "Reddit public search"})
            time.sleep(0.25)
        except Exception as e:
            errors.append("Reddit: " + str(e)[:120]); break
    # Official X API v2 is used only when the owner supplies a bearer token as a GitHub secret.
    bearer = os.environ.get("X_BEARER_TOKEN", "").strip()
    x_items = []
    if bearer:
        for symbol in symbols[:12]:
            query = urllib.parse.urlencode({"query": '"' + symbol.replace("USDT", "") + '" lang:en -is:retweet',
                                            "max_results": 10, "tweet.fields": "created_at,public_metrics"})
            try:
                data = get_json("https://api.x.com/2/tweets/search/recent?" + query,
                                headers={"Authorization": "Bearer " + bearer})
                for p in data.get("data", []):
                    x_items.append({"network": "X", "symbol": symbol, "title": p.get("text", "")[:400],
                                    "created_at": p.get("created_at"), "metrics": p.get("public_metrics", {}),
                                    "source": "X API v2"})
                time.sleep(0.2)
            except Exception as e:
                errors.append("X API: " + str(e)[:120]); break
    return {"available": bool(items or x_items), "reddit_count": len(items), "x_count": len(x_items),
            "items": (x_items + items)[:300], "errors": errors,
            "x_configured": bool(bearer),
            "note": "Reddit public search is best-effort. X posts require an authorized X API bearer token."}

def news_data(symbols):
    feeds = [
        "https://www.coindesk.com/arc/outboundfeeds/rss/",
        "https://cointelegraph.com/rss",
        "https://decrypt.co/feed"
    ]
    items, errors = [], []
    terms = [s.replace("USDT", "").lower() for s in symbols[:60]]
    for feed in feeds:
        try:
            root = ET.fromstring(get_text(feed))
            for node in root.findall(".//item")[:80]:
                title = (node.findtext("title") or "").strip()
                desc = re.sub(r"<[^>]+>", " ", node.findtext("description") or "").strip()
                link = (node.findtext("link") or "").strip()
                hay = (title + " " + desc).lower()
                matched = [s.upper() for s in terms if len(s) >= 3 and re.search(r"(?<![a-z0-9])" + re.escape(s) + r"(?![a-z0-9])", hay)]
                items.append({"title": title, "description": desc[:500], "url": link,
                              "published": node.findtext("pubDate"), "symbols": matched,
                              "source": feed.split("/")[2]})
        except Exception as e: errors.append(feed.split("/")[2] + ": " + str(e)[:120])
    # Keep matching items first; retain a few general headlines as a market context feed.
    items.sort(key=lambda x: (bool(x["symbols"]), x.get("published") or ""), reverse=True)
    return {"count": len(items), "items": items[:120], "errors": errors}

def main():
    result = {"updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "sources": {}, "warnings": []}
    try:
        alpha = alpha_data(); result["alpha"] = alpha
        result["sources"]["binance_alpha"] = "ok"
    except Exception as e:
        result["alpha"] = {"count": 0, "items": [], "error": str(e)[:250]}
        result["warnings"].append("Alpha: " + str(e)[:180])
    try:
        futures = futures_data(); result["futures"] = futures
        result["sources"]["binance_futures"] = "ok"
    except Exception as e:
        result["futures"] = {"count": 0, "items": [], "error": str(e)[:250]}
        result["warnings"].append("Futures: " + str(e)[:180])
    try:
        meta = market_metadata(); result["fundamentals"] = meta
        result["sources"]["coingecko"] = "ok" if meta.get("available") else "not_configured"
    except Exception as e:
        result["fundamentals"] = {"available": False, "items": [], "reason": str(e)[:180]}
        result["warnings"].append("Arz/piyasa değeri: " + str(e)[:180])
    candidates = []
    for row in result.get("alpha", {}).get("items", [])[:40]:
        if row.get("symbol"): candidates.append(row["symbol"] + "USDT")
    for row in result.get("futures", {}).get("items", [])[:30]:
        if row.get("symbol"): candidates.append(row["symbol"])
    candidates = list(dict.fromkeys(candidates))
    try:
        result["social"] = social_data(candidates)
        result["sources"]["social"] = "ok" if result["social"].get("available") else "limited"
    except Exception as e:
        result["social"] = {"available": False, "items": [], "errors": [str(e)[:180]]}
        result["warnings"].append("Sosyal tarama: " + str(e)[:180])
    try:
        result["news"] = news_data(candidates)
        result["sources"]["news"] = "ok"
    except Exception as e:
        result["news"] = {"count": 0, "items": [], "errors": [str(e)[:180]]}
        result["warnings"].append("Haber: " + str(e)[:180])
    os.makedirs("data", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fp:
        json.dump(result, fp, ensure_ascii=False, indent=2)
    print("Intelligence snapshot saved:",
          "Alpha", result.get("alpha", {}).get("count", 0),
          "Futures", result.get("futures", {}).get("count", 0),
          "Social", result.get("social", {}).get("reddit_count", 0),
          "News", result.get("news", {}).get("count", 0))
    if result["warnings"]: print("Warnings:", " | ".join(result["warnings"]))

if __name__ == "__main__":
    main()
