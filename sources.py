"""Read-only native SOL / USD snapshot. No wallets, signing or RPC writes.

Provider references: https://solana.com/docs/rpc/http and
https://docs.coingecko.com/reference/coins-id-market-chart-range
"""
import json
import math
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

SOLANA_MAINNET = "https://api.mainnet-beta.solana.com"
GENESIS = "5eykt4UsFv8P8NJdTREpY1vzqKqZKvdpKuc147dw2N9d"
SYSTEM = "11111111111111111111111111111111"
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
MAX_EVENTS = 32
READ_METHODS = {"getGenesisHash","getAccountInfo","getBlockTime","getSignaturesForAddress",
                "getTransaction","getFirstAvailableBlock","getBlock"}
DEFAULT_COMMITMENT = {"commitment":"finalized"}


class SourceError(ValueError):
    """Safe to display to a user. Do not include provider URLs/keys or response bodies."""


def _check(val, message):
    if not val:
        raise SourceError(message)


def _uint(n):
    return type(n) is int and n >= 0


def _is_key(addr, nbytes):
    if not isinstance(addr,str) or not (nbytes <= len(addr) <= math.ceil(nbytes*1.37)):
        return False
    val = 0
    for ch in addr:
        if ch not in ALPHABET: return False
        val = val*58 + ALPHABET.index(ch)
    return (val.bit_length()+7)//8 + len(addr)-len(addr.lstrip("1")) == nbytes


def valid_address(address):
    return _is_key(address,32)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # A custom RPC URL may carry a secret. Never forward headers or URL parameters.
    def redirect_request(self, *args):
        return None


class Provider:
    def __init__(self):
        self.url = os.environ.get("SOLANA_RPC_URL") or SOLANA_MAINNET
        url = urllib.parse.urlsplit(self.url)
        _check(url.scheme=="https" and bool(url.hostname) and not url.username and
               not url.password and not url.fragment, "Use an HTTPS Solana RPC endpoint.")
        self.demo = os.getenv("COINGECKO_DEMO_API_KEY")
        self.pro = os.getenv("COINGECKO_PRO_API_KEY")
        _check(not (self.demo and self.pro),"Set only one CoinGecko API key type.")
        self.opener = urllib.request.build_opener(_NoRedirect())
        self.deadline = time.monotonic()+90
        self.last_tx = 0.

    def _json(self,req,name):
        remaining = self.deadline-time.monotonic()
        _check(remaining>0,"The complete report exceeded its time budget. Try a quieter address.")
        try:
            with self.opener.open(req,timeout=min(9,remaining)) as res:
                raw=res.read(3_000_001)
                _check(len(raw)<=3_000_000, f"{name} response exceeds the safe size limit.")
            return json.loads(raw)
        except urllib.error.HTTPError as exc:
            if exc.code==429:
                raise SourceError(f"{name} rate limit reached. Wait before retrying or configure your own endpoint/key.") from None
            if exc.code in (401,403):
                raise SourceError(f"{name} denied the request. Check the configured endpoint or API key.") from None
            raise SourceError(f"{name} HTTP {exc.code}. No report was produced.") from None
        except (OSError, TimeoutError, socket.timeout, urllib.error.URLError):
            raise SourceError(f"{name} is unreachable or timed out. No report was produced.") from None
        except (UnicodeError, json.JSONDecodeError):
            raise SourceError(f"{name} returned unreadable data.") from None

    def rpc(self,method,params):
        _check(method in READ_METHODS,"Only read-only RPC methods are supported.")
        if method=="getTransaction":
            # Public RPCs also enforce provider-specific per-method quotas.
            time.sleep(max(0,.30-(time.monotonic()-self.last_tx)))
            self.last_tx=time.monotonic()
        req=urllib.request.Request(self.url,data=json.dumps({"jsonrpc":"2.0","id":1,
            "method":method,"params":params}).encode(),headers={"Content-Type":"application/json",
            "User-Agent":"Solana-Native-Report/1.0"})
        res=self._json(req,"Solana RPC")
        _check(isinstance(res,dict) and res.get("jsonrpc")=="2.0" and res.get("id")==1,
               "Invalid RPC response envelope.")
        if "error" in res:
            raise SourceError(f"Solana RPC could not supply {method}. Use a mainnet RPC with transaction history.")
        _check("result" in res, "Incomplete RPC result.")
        return res["result"]

    def prices(self,start,end):
        pro=bool(self.pro)
        host="pro-api.coingecko.com" if pro else "api.coingecko.com"
        # Extra time at the start gives nearest-price matching a bracketing sample.
        query=urllib.parse.urlencode({"vs_currency":"usd","from":start-7200,"to":end})
        req=urllib.request.Request(f"https://{host}/api/v3/coins/solana/market_chart/range?{query}",
            headers={"Accept":"application/json","User-Agent":"Solana-Native-Report/1.0"})
        if self.pro: req.add_header("x-cg-pro-api-key",self.pro)
        if self.demo: req.add_header("x-cg-demo-api-key",self.demo)
        data=self._json(req,"CoinGecko")
        raw=data.get("prices") if isinstance(data,dict) else None
        _check(isinstance(raw,list) and 1<len(raw)<=12000,"CoinGecko has no usable SOL/USD samples.")
        samples={}
        for pair in raw:
            _check(isinstance(pair,list) and len(pair)==2,"Invalid CoinGecko price sample.")
            ts,p=pair
            _check(_uint(ts) and type(p) in (float,int) and math.isfinite(p) and p>0,
                   "Invalid CoinGecko price or timestamp.")
            samples[ts//1000]=p
        return [[ts,samples[ts]] for ts in sorted(samples)]


def _read_tx(rpc,address,row):
    sig,slot,ts=row["signature"],row["slot"],row["blockTime"]
    rec=rpc("getTransaction",[sig,dict(DEFAULT_COMMITMENT,encoding="jsonParsed",maxSupportedTransactionVersion=0)])
    msg="Missing or inconsistent transaction metadata. Try another archival RPC."
    _check(isinstance(rec,dict) and rec.get("slot")==slot and rec.get("blockTime")==ts,msg)
    tx,meta=rec.get("transaction"),rec.get("meta")
    _check(isinstance(tx,dict) and isinstance(meta,dict),msg)
    _check(isinstance(tx.get("signatures"),list) and tx["signatures"] and tx["signatures"][0]==sig,msg)
    message=tx.get("message")
    _check(isinstance(message,dict) and isinstance(message.get("accountKeys"),list),msg)
    keys=[a.get("pubkey") if isinstance(a,dict) else a for a in message["accountKeys"]]
    pre,post,fee=meta.get("preBalances"),meta.get("postBalances"),meta.get("fee")
    _check(keys.count(address)==1 and isinstance(pre,list) and isinstance(post,list)
           and len(pre)==len(post)==len(keys) and _uint(fee) and "err" in meta
           and "err" in row and (meta["err"] is None)==(row["err"] is None),msg)
    i=keys.index(address)
    _check(_uint(pre[i]) and _uint(post[i]),msg)
    return {"ts":ts,"signature":sig,"slot":slot,"delta_lamports":post[i]-pre[i],
        "fee_lamports":fee if i==0 else 0,"pre_lamports":pre[i],"post_lamports":post[i],
        "status":"success" if meta["err"] is None else "failed"}


def _snapshot(address,days,rpc,prices):
    _check(valid_address(address),"Enter a valid 32-byte base58 Solana public address.")
    _check(type(days) is int and 1<=days<=7,"Choose a whole window between one and seven days.")
    _check(rpc("getGenesisHash",[])==GENESIS,"This report requires Solana mainnet.")
    account=rpc("getAccountInfo",[address,dict(DEFAULT_COMMITMENT,encoding="base64",dataSlice={"offset":0,"length":0})])
    _check(isinstance(account,dict) and isinstance(account.get("context"),dict)
           and _uint(account["context"].get("slot")) and "value" in account,"Missing finalized account snapshot.")
    anchor=account["context"]["slot"]
    obj=account["value"]
    if obj is None:
        closing=0
    else:
        _check(isinstance(obj,dict) and obj.get("owner")==SYSTEM and obj.get("executable") is False
               and obj.get("space")==0,
               "Only ordinary system-owned native SOL wallet accounts are supported.")
        closing=obj.get("lamports")
        _check(_uint(closing),"Invalid closing balance returned by Solana RPC.")
    end=rpc("getBlockTime",[anchor])
    _check(_uint(end) and end>days*86400,"The finalized slot has no usable timestamp. Try again.")
    start=end-days*86400
    limit=MAX_EVENTS+2
    history=rpc("getSignaturesForAddress",[address,dict(DEFAULT_COMMITMENT,limit=limit,minContextSlot=anchor)])
    _check(isinstance(history,list) and len(history)<=limit,"Missing account signature history.")
    newer_slot=None
    rows=[]
    prior=None
    seen=set()
    for row in history:
        _check(isinstance(row,dict) and _uint(row.get("slot")),"Missing signature slot.")
        slot=row["slot"]
        _check(newer_slot is None or slot<=newer_slot,"RPC signature order was inconsistent.")
        newer_slot=slot
        if slot>anchor: continue # account snapshot is fixed even if RPC has since advanced
        ts=row.get("blockTime")
        sig=row.get("signature")
        _check(_uint(ts) and ts<=end and _is_key(sig,64) and sig not in seen,
               "Ambiguous block time or duplicate signature. No report was produced.")
        seen.add(sig)
        if ts<start:
            if prior is None: prior=row
        else:
            _check(prior is None,"Ambiguous time boundary in signature history.")
            rows.append(row)
    _check(len(rows)<=MAX_EVENTS and (prior is not None or len(history)<limit),
        "This wallet exceeds the 32-transaction scan limit or the time window could not be covered. Try a shorter window.")
    # Never interpret an exhausted recent-only index as a complete window.
    if prior is None:
        floor=rpc("getFirstAvailableBlock",[])
        _check(_uint(floor),"Cannot verify the node's history coverage.")
        if floor>0:
            floor_ts=rpc("getBlockTime",[floor])
            _check(_uint(floor_ts) and floor_ts<start,"Node archive does not cover the requested window.")
    if prior is not None:
        prev=_read_tx(rpc,address,prior)
        opening=prev["post_lamports"]
        opening_sig=prev["signature"]
    else:
        opening_sig=None
        opening=None
    events=[_read_tx(rpc,address,row) for row in reversed(rows)]
    by_slot={}
    for e in events: by_slot.setdefault(e["slot"],[]).append(e)
    for slot,group in by_slot.items():
        if len(group)>1:
            data=rpc("getBlock",[slot,dict(DEFAULT_COMMITMENT,transactionDetails="signatures",
                                    rewards=False,maxSupportedTransactionVersion=0)])
            sigs=data.get("signatures") if isinstance(data,dict) else None
            _check(isinstance(sigs,list),"Cannot establish transaction order within finalized block.")
            order={sig:i for i,sig in enumerate(sigs)}
            for e in group:
                _check(e["signature"] in order,"Missing signature in finalized block.")
                e["block_index"]=order[e["signature"]]
    events.sort(key=lambda e:(e["slot"],e.get("block_index",0)))
    if opening is None:
        if events:
            opening=events[0]["pre_lamports"]
        else:
            # No pre-period anchor and no event. A non-zero balance cannot be
            # validated against transaction history, so never assert a flat line.
            _check(closing==0,"RPC has no transaction evidence for this non-empty native account.")
            opening=0
    rolling=opening
    for e in events:
        _check(rolling==e["pre_lamports"],"Transaction balances do not reconcile. Rewards or archive gaps may be present.")
        rolling=e["post_lamports"]
    _check(rolling==closing,"Finalized balances do not reconcile. Non-transaction changes or archive gaps may be present.")
    return dict(address=address,start=start,end=end,opening_lamports=opening,closing_lamports=closing,
        events=events,prices=prices(start,end),
        source_label="Solana mainnet finalized RPC · Data by CoinGecko API",
        provenance={"network":"mainnet-beta","commitment":"finalized","anchor_slot":anchor,
                    "opening_anchor_signature":opening_sig,"price_id":"solana","quote":"USD",
                    "scope":"native SOL in this address only","tx_limit":MAX_EVENTS})


def fetch_snapshot(address,days=7):
    """Fetch an in-memory public-data snapshot with timestamps in Unix seconds."""
    p=Provider()
    return _snapshot(address,days,p.rpc,p.prices)

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Print public read-only native SOL snapshot JSON.")
    parser.add_argument("address")
    parser.add_argument("--days",type=int,default=7)
    args=parser.parse_args()
    try:
        print(json.dumps(fetch_snapshot(args.address,args.days),ensure_ascii=False,indent=2))
    except SourceError as e:
        parser.exit(2,str(e)+"\n")
