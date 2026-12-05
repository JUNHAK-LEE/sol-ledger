import unittest
from unittest.mock import patch
import urllib.error

from sources import (Provider, SourceError, GENESIS, SYSTEM, _snapshot, valid_address,MAX_EVENTS)
from engine import build_report

ADDR="83astBRguLMdt2h5U1Tpdq5tjFoJ6noeGwaY3mDLVcri"
S1="1"*63+"2"
S2="1"*63+"3"
S0="1"*63+"4"
NOW=1_000_000
START=NOW-86400

def row(s,ts,slot,err=None):
    return {"signature":s,"slot":slot,"blockTime":ts,"err":err}

def rec(row,pre,post,fee=5,payer=False):
    keys=[ADDR,"ANOTHER"] if payer else ["ANOTHER",ADDR]
    pre=[pre,100] if payer else [100,pre]
    post=[post,100] if payer else [100,post]
    return {"slot":row["slot"],"blockTime":row["blockTime"],
            "meta":{"err":row["err"],"fee":fee,"preBalances":pre,"postBalances":post},
            "transaction":{"signatures":[row["signature"]],"message":{
            "accountKeys":[{"pubkey":k,"source":"transaction"} for k in keys]}}}

class Chain:
    def __init__(self):
        self.history=[row(S2,NOW-1,70,{"InstructionError":1}),row(S1,NOW-11,69),row(S0,START-10,19)]
        self.txs={S2:rec(self.history[0],120,115,payer=True),
                  S1:rec(self.history[1],90,120),
                  S0:rec(self.history[2],3,90)}
        self.obj=dict(owner=SYSTEM,space=0,executable=False,lamports=115)
        self.blocks={}
        self.floor=0
    def rpc(self,m,p):
        if m=="getGenesisHash":return GENESIS
        if m=="getAccountInfo":return {"context":{"slot":71},"value":self.obj}
        if m=="getBlockTime":return NOW if p==[71] else START+1
        if m=="getSignaturesForAddress":
            assert p[1]["minContextSlot"]==71
            return self.history
        if m=="getTransaction":return self.txs.get(p[0])
        if m=="getFirstAvailableBlock":return self.floor
        if m=="getBlock":return self.blocks.get(p[0])
        raise AssertionError(m)
    def snap(self):
        return _snapshot(ADDR,1,self.rpc,lambda a,b:[[a,30],[b,40]])


class TestSources(unittest.TestCase):
    def test_audited_chain_fees_and_aggregation(self):
        x=Chain().snap()
        self.assertEqual((x["opening_lamports"],x["closing_lamports"]),(90,115))
        e1,e2=x["events"]
        self.assertEqual((e1["delta_lamports"],e1["fee_lamports"]),(30,0))
        self.assertEqual((e2["delta_lamports"],e2["fee_lamports"],e2["status"]),(-5,5,"failed"))
        self.assertTrue(build_report(x)["reconciled"])

    def test_reject_keys_and_windows_before_rpc(self):
        self.assertTrue(valid_address(ADDR))
        self.assertTrue(valid_address(SYSTEM))
        for bad in [S1,"1"*33,"z"*45,"0"*32,"https://rpc/short","my seed words","А"*32,None]:
            self.assertFalse(valid_address(bad))
        for bad in [0,8,True,"7"]:
            with self.assertRaises(SourceError):_snapshot(ADDR,bad,lambda *args: self.fail(),None)

    def test_skips_transactions_after_finalized_state_anchor(self):
        c=Chain()
        c.history.insert(0,row("1"*64,NOW+8,73))
        self.assertEqual(len(c.snap()["events"]),2)

    def test_missing_tx_returns_no_partial_report(self):
        c=Chain();del c.txs[S1]
        with self.assertRaises(SourceError):c.snap()

    def test_other_account_unsupported(self):
        c=Chain();c.obj["owner"]="StakeProgram"
        with self.assertRaises(SourceError):c.snap()

    def test_opening_or_closing_mismatch(self):
        c=Chain();c.txs[S1]["meta"]["preBalances"][1]+=1
        with self.assertRaises(SourceError):c.snap()
        c=Chain();c.obj["lamports"]+=1
        with self.assertRaises(SourceError):c.snap()

    def test_archival_floor_reject(self):
        c=Chain();c.history=c.history[:2];c.floor=10
        with self.assertRaises(SourceError):c.snap()

    def test_empty_wallet(self):
        c=Chain();c.history=[];c.obj=None
        self.assertEqual(c.snap()["opening_lamports"],0)
        c=Chain();c.history=[]
        with self.assertRaises(SourceError):c.snap()

    def test_capped_scan(self):
        c=Chain();c.history=[row("1"*63+k,NOW-1,70) for k in
                             "23456789ABCDEFGHJKLMNPQRSTUVWXYZabc"[:MAX_EVENTS+1]]
        with self.assertRaisesRegex(SourceError,"scan limit"):c.snap()

    def test_canonical_block_order_resolves_same_slot(self):
        c=Chain()
        # RPC's same-slot index returns records in an order that cannot be
        # relied on for calculating running native balance.
        c.history=[row(S1,NOW-1,70),c.history[0],c.history[2]]
        c.txs[S1]["slot"]=70;c.txs[S1]["blockTime"]=NOW-1
        c.blocks[70]={"signatures":[S1,S2]}
        self.assertEqual([e["signature"] for e in c.snap()["events"]],[S1,S2])
        c.blocks.clear()
        with self.assertRaises(SourceError):c.snap()

    def test_inconsistent_signature_or_price(self):
        c=Chain();c.txs[S1]["transaction"]["signatures"]=[S2]
        with self.assertRaises(SourceError):c.snap()
        with patch.dict("os.environ",{},clear=True):
            p=Provider()
        with patch.object(p,"_json",return_value={"prices":[[1000,2],[3000,float("nan")]]}):
            with self.assertRaises(SourceError):p.prices(1,3)

    def test_wrong_chain_and_no_writes(self):
        with self.assertRaisesRegex(SourceError,"mainnet"):
            _snapshot(ADDR,1,lambda *_:"another genesis",None)
        with patch.dict("os.environ",{},clear=True):
            p=Provider()
        with self.assertRaisesRegex(SourceError,"read-only"):p.rpc("sendTransaction",[])

    def test_rate_limit_does_not_reveal_endpoint_or_key(self):
        with patch.dict("os.environ",{"SOLANA_RPC_URL":"https://rpc.example.org/?api-key=SECRET"},clear=True):
            p=Provider()
        with patch.object(p.opener,"open",side_effect=urllib.error.HTTPError(p.url,429,"SECRET",{},None)):
            with self.assertRaisesRegex(SourceError,"rate limit") as failure:p.rpc("getGenesisHash",[])
        self.assertNotIn("SECRET",str(failure.exception))

if __name__=="__main__":unittest.main()
