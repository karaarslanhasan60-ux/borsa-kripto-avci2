const SPOT = "https://data-api.binance.vision";
const ALPHA = "https://www.binance.com/bapi/defi/v1/public/alpha-trade";
const FEE = 0.001;
const cors = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "Content-Type, X-Control-Token",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Content-Type": "application/json; charset=utf-8"
};
const json = (data, status=200) => new Response(JSON.stringify(data), {status, headers:cors});
const num = v => Number(v || 0);
const now = () => new Date().toISOString();

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") return new Response(null,{headers:cors});
    const url = new URL(request.url);
    if (url.pathname === "/api/health") return json({ok:true,service:"Piyasa Radari Paper Engine",time:now()});
    if (!env.DB) return json({error:"D1 veritabani baglanmamis."},503);
    if (!env.CONTROL_TOKEN || request.headers.get("X-Control-Token") !== env.CONTROL_TOKEN)
      return json({error:"Kontrol anahtari eksik veya gecersiz."},401);
    try {
      if (url.pathname === "/api/state" && request.method === "GET") return json(await readState(env));
      if (url.pathname === "/api/robot" && request.method === "POST") {
        const body=await request.json();
        if (!["start","stop"].includes(body.action)) return json({error:"Gecersiz robot komutu."},400);
        await env.DB.prepare("UPDATE settings SET robot_on=? WHERE id=1").bind(body.action==="start"?1:0).run();
        return json({ok:true,robot_on:body.action==="start"});
      }
      if (url.pathname === "/api/settings" && request.method === "POST") {
        const b=await request.json();
        const s={capital:num(b.capital),order_size:num(b.order_size),take_profit:num(b.take_profit),stop_loss:num(b.stop_loss),min_score:num(b.min_score),max_positions:num(b.max_positions),min_volume_ratio:num(b.min_volume_ratio),min_buyer_pct:num(b.min_buyer_pct)};
        if (s.capital<10||s.order_size<5||s.order_size>s.capital||s.take_profit<=0||s.stop_loss<=0||s.min_score<1||s.min_score>100||s.max_positions<1||s.max_positions>20||s.min_volume_ratio<1||s.min_buyer_pct<50||s.min_buyer_pct>99) return json({error:"Ayar degerleri sinirlarin disinda."},400);
        const old=await env.DB.prepare("SELECT capital,cash FROM settings WHERE id=1").first();
        const cash=num(old?.cash)+s.capital-num(old?.capital);
        if(cash<0)return json({error:"Yeni sermaye acik pozisyon maliyetlerinin altina inemez."},400);
        await env.DB.prepare("UPDATE settings SET capital=?,cash=?,order_size=?,take_profit=?,stop_loss=?,min_score=?,max_positions=?,min_volume_ratio=?,min_buyer_pct=? WHERE id=1").bind(s.capital,cash,s.order_size,s.take_profit,s.stop_loss,s.min_score,s.max_positions,s.min_volume_ratio,s.min_buyer_pct).run();
        return json({ok:true,settings:s});
      }
      if (url.pathname === "/api/buy" && request.method === "POST") {
        const b=await request.json(), symbol=String(b.symbol||"").toUpperCase(), market=String(b.market||"SPOT").toUpperCase(), amount=num(b.amount);
        const state=await readState(env), signal=state.signals.find(x=>x.symbol===symbol&&x.market===market);
        if (!signal) return json({error:"Bu coin icin guncel fiyatli motor sinyali yok."},404);
        const result=await buyPaper(env,signal,amount||state.settings.order_size,"MANUAL");
        return json(result,result.ok?200:400);
      }
      if (url.pathname === "/api/sell" && request.method === "POST") {
        const b=await request.json(), result=await sellPaper(env,String(b.symbol||"").toUpperCase(),String(b.market||"SPOT").toUpperCase(),"MANUAL");
        return json(result,result.ok?200:400);
      }
      if (url.pathname === "/api/reset" && request.method === "POST") {
        const s=await env.DB.prepare("SELECT capital FROM settings WHERE id=1").first();
        await env.DB.batch([
          env.DB.prepare("DELETE FROM positions"),
          env.DB.prepare("DELETE FROM trades"),
          env.DB.prepare("UPDATE settings SET cash=?,robot_on=0 WHERE id=1").bind(num(s?.capital)||10000)
        ]);
        return json({ok:true});
      }
      return json({error:"Endpoint bulunamadi."},404);
    } catch(e) { return json({error:String(e?.message||e)},500); }
  },
  async scheduled(event, env, ctx) { ctx.waitUntil(scanAndTrade(env)); }
};

async function readState(env) {
  const [s,p,t,signals]=await Promise.all([
    env.DB.prepare("SELECT * FROM settings WHERE id=1").first(),
    env.DB.prepare("SELECT * FROM positions ORDER BY opened_at DESC").all(),
    env.DB.prepare("SELECT * FROM trades ORDER BY id DESC LIMIT 150").all(),
    env.DB.prepare("SELECT payload FROM signals ORDER BY score DESC LIMIT 100").all()
  ]);
  const positions=(p.results||[]).map(x=>({...x,unrealized_pnl: x.last_price?num(x.qty)*num(x.last_price)-num(x.cost):0}));
  return {time:now(),settings:s,positions,trades:t.results||[],signals:(signals.results||[]).map(x=>JSON.parse(x.payload))};
}
async function getJson(url) {
  const r=await fetch(url,{headers:{"User-Agent":"PiyasaRadari/1.0"}});
  if(!r.ok) throw new Error("Binance HTTP "+r.status);
  return r.json();
}
async function mapLimit(items,limit,fn) {
  const out=[];let i=0;
  const workers=Array.from({length:Math.min(limit,items.length)},async()=>{while(i<items.length){const n=i++;try{out[n]=await fn(items[n]);}catch(e){out[n]=null;}}});
  await Promise.all(workers);return out.filter(Boolean);
}
async function scanSpot() {
  const tickers=await getJson(SPOT+"/api/v3/ticker/24hr");
  const pool=tickers.filter(t=>t.symbol.endsWith("USDT")&&!/(USDC|FDUSD|TUSD|BUSD)USDT$/.test(t.symbol)&&num(t.quoteVolume)>150000)
    .sort((a,b)=>num(b.quoteVolume)-num(a.quoteVolume)).slice(0,90);
  return mapLimit(pool,12,async t=>{
    const k=await getJson(SPOT+"/api/v3/klines?symbol="+t.symbol+"&interval=1m&limit=7");
    if(k.length<7)return null;
    const cur=k[k.length-2],prev=k.slice(1,6);
    const q=num(cur[7]),avg=prev.reduce((s,x)=>s+num(x[7]),0)/prev.length;
    const trades=num(cur[8]),avgTrades=prev.reduce((s,x)=>s+num(x[8]),0)/prev.length;
    const buyQ=num(cur[10]),buyerPct=q?buyQ/q*100:50;
    const volumeRatio=avg?q/avg:0,tradeRatio=avgTrades?trades/avgTrades:0;
    const change=num(cur[4])&&num(cur[1])?(num(cur[4])/num(cur[1])-1)*100:0;
    const score=Math.min(100,Math.round(Math.max(0,volumeRatio-1)*18+Math.max(0,tradeRatio-1)*12+Math.max(0,buyerPct-50)*1.2+Math.max(0,change)*4));
    return {symbol:t.symbol.replace("USDT",""),pair:t.symbol,market:"SPOT",price:num(cur[4]),change_1m:change,change_24h:num(t.priceChangePercent),quote_volume_24h:num(t.quoteVolume),minute_quote_volume:q,volume_ratio:volumeRatio,trade_count:trades,trade_ratio:tradeRatio,buy_volume:buyQ,sell_volume:Math.max(0,q-buyQ),buyer_pct:buyerPct,seller_pct:100-buyerPct,score,max_supply:null,supply_status:"UNKNOWN",market_cap:null,updated_at:now()};
  });
}
function extractList(x) {
  if(Array.isArray(x))return x;
  for(const v of [x?.data,x?.data?.list,x?.data?.tokens,x?.data?.symbols,x?.list,x?.tokens])if(Array.isArray(v))return v;
  return [];
}
async function scanAlpha() {
  try {
    const tokens=extractList(await getJson("https://www.binance.com/bapi/defi/v1/public/wallet-direct/buw/wallet/cex/alpha/all/token/list"));
    const candidates=tokens.map(t=>({id:String(t.alphaId??t.tokenId??t.id??""),symbol:String(t.symbol??t.tokenSymbol??"").toUpperCase()}))
      .filter(t=>t.id&&t.symbol).slice(0,45);
    return mapLimit(candidates,8,async t=>{
      const pair="ALPHA_"+t.id+"USDT";
      const k=await getJson(ALPHA+"/klines?symbol="+encodeURIComponent(pair)+"&interval=1m&limit=7");
      const rows=extractList(k);if(rows.length<7)return null;
      const cur=rows[rows.length-2],prev=rows.slice(1,6);
      const q=num(cur[7]??cur[5]),avg=prev.reduce((s,x)=>s+num(x[7]??x[5]),0)/prev.length;
      const trades=num(cur[8]),avgTrades=prev.reduce((s,x)=>s+num(x[8]),0)/prev.length;
      const buyQ=num(cur[10]),buyerPct=q?buyQ/q*100:50,volumeRatio=avg?q/avg:0,tradeRatio=avgTrades?trades/avgTrades:0;
      const change=num(cur[4])&&num(cur[1])?(num(cur[4])/num(cur[1])-1)*100:0;
      const score=Math.min(100,Math.round(Math.max(0,volumeRatio-1)*18+Math.max(0,tradeRatio-1)*12+Math.max(0,buyerPct-50)*1.2+Math.max(0,change)*4));
      return {symbol:t.symbol,pair,market:"ALPHA",price:num(cur[4]),change_1m:change,change_24h:null,quote_volume_24h:null,minute_quote_volume:q,volume_ratio:volumeRatio,trade_count:trades,trade_ratio:tradeRatio,buy_volume:buyQ,sell_volume:Math.max(0,q-buyQ),buyer_pct:buyerPct,seller_pct:100-buyerPct,score,max_supply:null,supply_status:"UNKNOWN",market_cap:null,updated_at:now()};
    });
  } catch(e) { return []; }
}
async function scanAndTrade(env) {
  const [spot,alpha]=await Promise.all([scanSpot().catch(()=>[]),scanAlpha()]);
  const all=[...spot,...alpha].sort((a,b)=>b.score-a.score);
  const db=env.DB;
  await db.prepare("DELETE FROM signals").run();
  if(all.length) await db.batch(all.map(s=>db.prepare("INSERT INTO signals(symbol,market,score,payload,updated_at) VALUES(?,?,?,?,?)").bind(s.symbol,s.market,s.score,JSON.stringify(s),s.updated_at)));
  const settings=await db.prepare("SELECT * FROM settings WHERE id=1").first();
  if(!settings)return;
  const positions=await db.prepare("SELECT * FROM positions").all();
  for(const p of positions.results||[]){
    const s=all.find(x=>x.symbol===p.symbol&&x.market===p.market);
    if(!s)continue;
    const pnl=(s.price/num(p.entry_price)-1)*100;
    await db.prepare("UPDATE positions SET last_price=?,updated_at=? WHERE symbol=? AND market=?").bind(s.price,now(),p.symbol,p.market).run();
    if(pnl>=num(settings.take_profit))await sellPaper(env,p.symbol,p.market,"ROBOT_TAKE_PROFIT",s.price);
    else if(pnl<=-num(settings.stop_loss))await sellPaper(env,p.symbol,p.market,"ROBOT_STOP_LOSS",s.price);
  }
  if(!settings.robot_on)return;
  const refreshed=await db.prepare("SELECT * FROM positions").all();
  const open=new Set((refreshed.results||[]).map(p=>p.symbol+"|"+p.market));
  for(const s of all.filter(x=>x.score>=num(settings.min_score)&&x.volume_ratio>=num(settings.min_volume_ratio)&&x.buyer_pct>=num(settings.min_buyer_pct)&&x.change_1m>0).slice(0,20)){
    if(open.size>=num(settings.max_positions))break;
    if(open.has(s.symbol+"|"+s.market))continue;
    const r=await buyPaper(env,s,Math.min(num(settings.order_size),num(settings.cash)),"ROBOT");
    if(r.ok)open.add(s.symbol+"|"+s.market);
  }
}
async function buyPaper(env,s,amount,source) {
  amount=num(amount);if(!s||num(s.price)<=0||amount<=0)return {ok:false,error:"Fiyat veya tutar gecersiz."};
  const settings=await env.DB.prepare("SELECT cash FROM settings WHERE id=1").first();
  if(amount>num(settings?.cash))return {ok:false,error:"Sanal bakiye yetersiz."};
  const exists=await env.DB.prepare("SELECT symbol FROM positions WHERE symbol=? AND market=?").bind(s.symbol,s.market).first();
  if(exists)return {ok:false,error:"Bu coin icin zaten acik pozisyon var."};
  const fee=amount*FEE,qty=(amount-fee)/s.price,stamp=now();
  await env.DB.batch([
    env.DB.prepare("INSERT INTO positions(symbol,market,qty,cost,entry_price,last_price,opened_at,updated_at) VALUES(?,?,?,?,?,?,?,?)").bind(s.symbol,s.market,qty,amount,s.price,s.price,stamp,stamp),
    env.DB.prepare("UPDATE settings SET cash=cash-? WHERE id=1").bind(amount),
    env.DB.prepare("INSERT INTO trades(time,side,symbol,market,price,amount,qty,fee,profit,source) VALUES(?,?,?,?,?,?,?,?,?,?)").bind(stamp,"BUY",s.symbol,s.market,s.price,amount,qty,fee,0,source)
  ]);
  return {ok:true,symbol:s.symbol,market:s.market,qty,price:s.price,amount,fee};
}
async function sellPaper(env,symbol,market,source,overridePrice) {
  const p=await env.DB.prepare("SELECT * FROM positions WHERE symbol=? AND market=?").bind(symbol,market).first();
  if(!p)return {ok:false,error:"Acik pozisyon bulunamadi."};
  let price=num(overridePrice)||num(p.last_price);
  if(!price){
    const s=await env.DB.prepare("SELECT payload FROM signals WHERE symbol=? AND market=?").bind(symbol,market).first();
    price=s?num(JSON.parse(s.payload).price):0;
  }
  if(!price)return {ok:false,error:"Guncel satis fiyati yok."};
  const gross=num(p.qty)*price,fee=gross*FEE,net=gross-fee,profit=net-num(p.cost),stamp=now();
  await env.DB.batch([
    env.DB.prepare("DELETE FROM positions WHERE symbol=? AND market=?").bind(symbol,market),
    env.DB.prepare("UPDATE settings SET cash=cash+? WHERE id=1").bind(net),
    env.DB.prepare("INSERT INTO trades(time,side,symbol,market,price,amount,qty,fee,profit,source) VALUES(?,?,?,?,?,?,?,?,?,?)").bind(stamp,"SELL",symbol,market,price,net,p.qty,fee,profit,source)
  ]);
  return {ok:true,symbol,market,price,net,profit};
}