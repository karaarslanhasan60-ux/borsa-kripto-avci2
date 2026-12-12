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
    # Binance Alpha token list itself carries the current public market snapshot,
    # including Alpha ID, price, 24h change, volume, liquidity and supply.
    url = "https://www.binance.com/bapi/defi/v1/public/wallet-direct/buw/wallet/cex/alpha/all/token/list"
    tokens = unwrap(get_json(url))
    rows = []
    for t in tokens:
        alpha_id = str(pick(t, "alphaId", "tokenId", default=""))
        if not alpha_id: continue
        rows.append({
            "market": "ALPHA",
            "symbol": str(pick(t, "symbol", default="")),
            "pair": alpha_id + "USDT",
            "token_id": alpha_id,
            "chain_id": str(pick(t, "chainId", "chainID", default="")),
            "contract_address": str(pick(t, "contractAddress", "contract_address", default="")),
            "name": str(pick(t, "name", default="")),
            "price": f(pick(t, "price")),
            "change_24h": f(pick(t, "percentChange24h", "priceChangePercent")),
            "quote_volume_24h": f(pick(t, "volume24h", "quoteVolume")),
            "market_cap": f(pick(t, "marketCap")),
            "fdv": f(pick(t, "fdv")),
            "liquidity": f(pick(t, "liquidity")),
            "total_supply": f(pick(t, "totalSupply")),
            "circulating_supply": f(pick(t, "circulatingSupply")),
            "holders": int(f(pick(t, "holders"))),
            "listing_time": pick(t, "listingTime"),
            "source": "Binance Alpha token list"
        })
    rows.sort(key=lambda z: z["quote_volume_24h"], reverse=True)
    return {"count": len(rows), "tokens_seen": len(tokens), "items": rows[:500]}

def futures_data():
    # The GitHub-hosted runner may be geoblocked by Binance fapi. The dashboard
    # uses the public USD-M Futures WebSocket directly from the user's browser.
    return {"count": 0, "items": [], "available": False,
            "reason": "Futures canlı akışı robot panelindeki Binance Futures WebSocket üzerinden alınır."}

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

def unlock_data():
    # Free public daily snapshot. Provider documents /api/unlocks.json with
    # events containing symbol/date/amount/USD value/circulating-supply share.
    try:
        raw = get_json("https://tokenunlocks.org/api/unlocks.json", timeout=25)
        events = raw.get("events", []) if isinstance(raw, dict) else []
        if not isinstance(events, list):
            raise ValueError("Unexpected unlock feed shape")
        clean = []
        for item in events:
            if not isinstance(item, dict): continue
            symbol = str(pick(item, "symbol", "ticker", default="")).upper()
            date = str(pick(item, "date", "unlockDate", default=""))
            if not symbol or not date: continue
            clean.append({
                "symbol": symbol, "date": date,
                "amount": f(pick(item, "amount", "tokens")),
                "usd": f(pick(item, "usd", "valueUsd", "value")),
                "pct_circ": f(pick(item, "pctCirc", "circulatingSupplyPercent")),
                "streams": int(f(pick(item, "streams", default=0))),
                "source": "TokenUnlocks.org public daily dataset"
            })
        clean.sort(key=lambda x: x["date"])
        return {"available": True, "updated": raw.get("updated"), "count": len(clean),
                "items": clean[:200], "note": "Günlük güncellenen herkese açık veri; tüm projeler/vesting sözleşmeleri kapsanmayabilir."}
    except Exception as e:
        return {"available": False, "count": 0, "items": [],
                "reason": "Kilit açılım kaynağı şu anda erişilemiyor: " + str(e)[:160]}

def social_data(symbols):
    raw, errors = [], []
    now = time.time()
    # Search results are untrusted and may match unrelated tickers. Require an
    # exact ticker/hash mention in the post body before associating it to a coin.
    def exact_mentions(text, candidates):
        upper = (text or "").upper()
        found = []
        for sym in candidates:
            ticker = sym.replace("USDT", "").upper()
            if len(ticker) < 3: continue
            if re.search(r"(?<![A-Z0-9])(?:\$|#)?" + re.escape(ticker) + r"(?![A-Z0-9])", upper):
                found.append(sym)
        return found

    symbols = list(dict.fromkeys(symbols))[:50]
    bluesky_items = []
    for symbol in symbols[:18]:
        term = symbol.replace("USDT", "").strip()
        if len(term) < 3: continue
        query = urllib.parse.urlencode({"q": term + " crypto", "limit": 20, "sort": "latest"})
        try:
            data = get_json("https://api.bsky.app/xrpc/app.bsky.feed.searchPosts?" + query, timeout=12)
            for post in data.get("posts", []):
                record = post.get("record", {})
                body = record.get("text", "")
                matched = exact_mentions(body, [symbol])
                if not matched: continue
                created = record.get("createdAt") or post.get("indexedAt")
                try:
                    dt = datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()
                except Exception:
                    dt = 0
                if not dt or now - dt > 48 * 3600: continue
                author = post.get("author", {}).get("handle", "")
                uri = post.get("uri", "")
                rkey = uri.rsplit("/", 1)[-1] if uri else ""
                bluesky_items.append({
                    "network": "Bluesky", "symbol": symbol, "title": body[:500],
                    "created_at": created, "author": author,
                    "likes": post.get("likeCount", 0), "reposts": post.get("repostCount", 0),
                    "replies": post.get("replyCount", 0),
                    "url": ("https://bsky.app/profile/" + author + "/post/" + rkey) if author and rkey else "",
                    "source": "Bluesky public search"
                })
            time.sleep(0.12)
        except Exception as e:
            errors.append("Bluesky: " + str(e)[:120]); break

    reddit_items = []
    for symbol in symbols[:12]:
        term = symbol.replace("USDT", "").strip()
        if len(term) < 3: continue
        q = urllib.parse.urlencode({"q": '"' + term + '" crypto', "sort": "new", "limit": 8, "t": "day"})
        try:
            data = get_json("https://www.reddit.com/search.json?" + q,
                            headers={"User-Agent": "KriptoRadar/1.0 public market research"}, timeout=10)
            for child in data.get("data", {}).get("children", []):
                p = child.get("data", {})
                body = (p.get("title", "") + " " + p.get("selftext", ""))[:1500]
                if not exact_mentions(body, [symbol]): continue
                created = p.get("created_utc", 0)
                if not created or now - created > 48 * 3600: continue
                reddit_items.append({"network": "Reddit", "symbol": symbol, "title": p.get("title", ""),
                    "text": re.sub(r"<[^>]+>", " ", p.get("selftext", ""))[:500],
                    "url": "https://www.reddit.com" + p.get("permalink", ""),
                    "created_utc": created, "score": p.get("score", 0),
                    "comments": p.get("num_comments", 0), "source": "Reddit public search"})
            time.sleep(0.1)
        except Exception as e:
            errors.append("Reddit: " + str(e)[:120]); break

    bearer = os.environ.get("X_BEARER_TOKEN", "").strip()
    x_items = []
    if bearer:
        for symbol in symbols[:12]:
            term = symbol.replace("USDT", "")
            query = urllib.parse.urlencode({"query": '"' + term + '" lang:en -is:retweet',
                "max_results": 10, "tweet.fields": "created_at,public_metrics"})
            try:
                data = get_json("https://api.x.com/2/tweets/search/recent?" + query,
                                headers={"Authorization": "Bearer " + bearer}, timeout=12)
                for p in data.get("data", []):
                    if not exact_mentions(p.get("text", ""), [symbol]): continue
                    x_items.append({"network": "X", "symbol": symbol, "title": p.get("text", "")[:400],
                        "created_at": p.get("created_at"), "metrics": p.get("public_metrics", {}),
                        "source": "X API v2"})
                time.sleep(0.1)
            except Exception as e:
                errors.append("X API: " + str(e)[:120]); break

    combined = bluesky_items + x_items + reddit_items
    combined.sort(key=lambda p: str(p.get("created_at") or p.get("created_utc") or ""), reverse=True)
    positive = ("bullish", "breakout", "buy", "accumulate", "partnership", "launch", "listing", "adoption", "upgrade", "inflow", "surge")
    negative = ("bearish", "sell", "dump", "hack", "exploit", "scam", "rug", "delist", "lawsuit", "outflow", "unlock")
    summary = {}
    for sym in symbols:
        posts = [p for p in combined if p.get("symbol") == sym]
        pos = neg = engagement = 0
        for p in posts:
            body = (p.get("title", "") + " " + p.get("text", "")).lower()
            pos += sum(1 for w in positive if re.search(r"\b" + w + r"\b", body))
            neg += sum(1 for w in negative if re.search(r"\b" + w + r"\b", body))
            engagement += int(p.get("likes", 0) or 0) + int(p.get("reposts", 0) or 0) + int(p.get("replies", 0) or 0)
            engagement += int(p.get("score", 0) or 0) + int(p.get("comments", 0) or 0)
            engagement += sum(int(v or 0) for v in p.get("metrics", {}).values()) if isinstance(p.get("metrics"), dict) else 0
        sentiment = 50 if pos + neg == 0 else round(50 + 50 * (pos - neg) / (pos + neg), 1)
        count = len(posts)
        # Small bounded score; mention counts alone never create a buy signal.
        score = min(12, count * 2) + min(5, engagement / 20) + max(-8, min(8, (sentiment - 50) * 0.16))
        summary[sym] = {"mentions_48h": count, "engagement": engagement,
                        "sentiment": sentiment, "score": round(max(0, min(25, score)), 1)}
    return {"available": bool(combined), "bluesky_count": len(bluesky_items),
            "reddit_count": len(reddit_items), "x_count": len(x_items),
            "items": combined[:300], "summary": summary, "errors": errors,
            "x_configured": bool(bearer),
            "note": "Exact ticker mention and last 48h filter applied. Sentiment is a simple keyword indicator, not an AI fact-check."}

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
    try:
        with open("data/robot-state.json", encoding="utf-8") as fp:
            spot_snapshot = json.load(fp)
        for row in spot_snapshot.get("top_volume", [])[:25]:
            if row.get("symbol"): candidates.append(row["symbol"])
    except Exception:
        pass
    candidates = list(dict.fromkeys(candidates))
    try:
        result["unlocks"] = unlock_data()
        result["sources"]["token_unlocks"] = "ok" if result["unlocks"].get("available") else "limited"
    except Exception as e:
        result["unlocks"] = {"available": False, "count": 0, "items": [], "reason": str(e)[:180]}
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
