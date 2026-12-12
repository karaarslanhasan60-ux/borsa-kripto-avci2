#!/usr/bin/env python3
"""Five-minute GitHub backup scan; browser dashboard handles 10-second/live WebSocket radar."""
import json, os, urllib.request
from datetime import datetime, timezone
URL="https://data-api.binance.vision/api/v3/ticker/24hr"
def main():
    req=urllib.request.Request(URL,headers={"User-Agent":"GitHub-Paper-Radar/1.0"})
    with urllib.request.urlopen(req,timeout=25) as r: tickers=json.loads(r.read())
    pairs=[x for x in tickers if x.get("symbol","").endswith("USDT") and float(x.get("quoteVolume",0) or 0)>=100000]
    pairs.sort(key=lambda x:float(x.get("quoteVolume",0) or 0),reverse=True)
    state={"engine":"GITHUB_ACTIONS_BACKUP","market":"BINANCE_SPOT","updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "note":"Backup snapshot only. Live 10-second radar runs in the open browser using Binance WebSocket.",
           "spot_pairs_available":len(pairs),"top_volume":[{"symbol":x["symbol"],"price":float(x["lastPrice"]),"change_24h":float(x["priceChangePercent"]),"quote_volume":float(x["quoteVolume"])} for x in pairs[:80]]}
    os.makedirs("data",exist_ok=True)
    with open("data/robot-state.json","w",encoding="utf-8") as f: json.dump(state,f,ensure_ascii=False,indent=2)
    print("Backup snapshot saved:",len(pairs),"USDT pairs")
if __name__=="__main__": main()
