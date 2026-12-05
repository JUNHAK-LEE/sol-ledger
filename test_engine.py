import copy
import json
import math
import random
import unittest

from engine import LAMPORTS as L, build_report


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.data = dict(address="test wallet", start=100, end=300,
                         opening_lamports=L, closing_lamports=2*L-5000,
                         prices=[[100,100], [200,120], [300,90]],
                         events=[dict(ts=200, delta_lamports=L-5000,
                                      fee_lamports=5000, signature="s1")],
                         source_label="test fixture", price_source="synthetic quotes")

    def assert_invariant(self, r):
        self.assertAlmostEqual(r["change_usd"], r["movement_usd"]+r["fees_usd"]+
                               r["price_effect_usd"], places=8)
        self.assertEqual(r["closing_lamports"] - r["opening_lamports"],
                         r["movement_lamports"] + r["fees_lamports"])
        json.dumps(r, allow_nan=False)

    def test_deposit_with_fee_reconciles_and_reports_real_mark(self):
        r = build_report(self.data)
        self.assertEqual(r["movement_usd"],120)
        self.assertEqual(r["fees_usd"], -0.0006)
        self.assertEqual(r["price_effect_usd"], -39.99985)
        self.assertEqual(r["change_usd"], 79.99955)
        self.assertEqual(r["price_source"], "synthetic quotes")
        self.assert_invariant(r)

    def test_price_drift_without_activity(self):
        self.data.update(events=[],closing_lamports=L)
        r=build_report(self.data)
        self.assertEqual((r["movement_usd"],r["fees_usd"],r["price_effect_usd"]),(0,0,-10))
        self.assert_invariant(r)

    def test_failed_transaction_can_burn_fee_only(self):
        self.data["events"][0].update(delta_lamports=-5000, status="failed",slot=20)
        self.data["closing_lamports"]=L-5000
        r=build_report(self.data)
        self.assertEqual((r["events"][0]["status"],r["movement_usd"]),("failed",0))
        self.assertEqual(r["fees_usd"],-0.0006)
        self.assert_invariant(r)

    def test_other_payer_and_negative_flow(self):
        self.data["events"][0].update(delta_lamports=-L,fee_lamports=0)
        self.data["closing_lamports"]=0
        r=build_report(self.data)
        self.assertEqual((r["movement_usd"],r["fees_usd"],r["price_effect_usd"]),(-120,0,20))
        self.assert_invariant(r)

    def test_same_time_multiple_events_and_boundaries(self):
        self.data["events"] = [dict(ts=t, delta_lamports=d,fee_lamports=f,signature=str(k))
            for k,(t,d,f) in enumerate([(100,-L+1,0),(100,L-1,0),(300,L-5000,5000)])]
        r=build_report(self.data)
        self.assertEqual(r["event_count"],3)
        self.assert_invariant(r)

    def test_nearest_tie_prior(self):
        self.data["events"][0]["ts"]=150
        r=build_report(self.data)
        self.assertEqual((r["events"][0]["price_ts"],r["max_price_distance_s"]),(100,50))

    def test_lamports_mismatch(self):
        self.data["closing_lamports"]+=1
        with self.assertRaisesRegex(ValueError,"reconcile"):
            build_report(self.data)

    def test_duplicates_and_ordering(self):
        first=dict(self.data["events"][0])
        self.data["events"].append(first)
        with self.assertRaisesRegex(ValueError,"duplicate"):
            build_report(self.data)
        first.update(signature="other",ts=199)
        with self.assertRaisesRegex(ValueError,"chronologically"):
            build_report(self.data)

    def test_invalid_numeric_inputs(self):
        for price in [math.nan, -math.inf,math.inf,-1,0,True,"nope"]:
            with self.subTest(price=price):
                s=copy.deepcopy(self.data);s["prices"][0][1]=price
                with self.assertRaises(ValueError):build_report(s)
        for field,v in [("fee_lamports",-1), ("delta_lamports",True),
                        ("delta_lamports",1.2),("ts",301),("ts",-5)]:
            with self.subTest(field=field,v=v):
                s=copy.deepcopy(self.data);s["events"][0][field]=v
                with self.assertRaises(ValueError):build_report(s)

    def test_conflicting_prices_missing_metadata_and_bad_balance(self):
        self.data["prices"].append([100,121])
        with self.assertRaisesRegex(ValueError,"conflicting"):build_report(self.data)
        self.data["prices"].pop()
        self.data["events"][0]["delta_lamports"]=-2*L
        with self.assertRaisesRegex(ValueError,"invalid native"):build_report(self.data)
        self.data["events"][0].pop("delta_lamports")
        with self.assertRaises(ValueError):build_report(self.data)

    def test_stale_quote_or_long_unsupported_bracket(self):
        for prices in [[[200000,100]], [[0,100],[150000,110]]]:
            with self.subTest(prices=prices):
                s=copy.deepcopy(self.data);s["prices"]=prices
                with self.assertRaisesRegex(ValueError,"24 hours|36 hours"):build_report(s)

    def test_prices_sort_duplicates(self):
        self.data["prices"] = [[300,90],[200,120],[100,100],[200,"120.00"]]
        self.assert_invariant(build_report(self.data))

    def test_round_trip_changes_value_with_equal_boundary_prices(self):
        self.data.update(opening_lamports=2*L,closing_lamports=2*L,
                         prices=[[100,50],[150,6],[220,10],[300,50]],
                         events=[dict(ts=150,delta_lamports=L,fee_lamports=0,signature="a"),
                                 dict(ts=220,delta_lamports=-L,fee_lamports=0,signature="b")])
        r=build_report(self.data)
        self.assertEqual((r["change_usd"],r["movement_usd"],r["price_effect_usd"]),(0,-4,4))
        self.assert_invariant(r)

    def test_deterministic_random_reconciliation(self):
        rng=random.Random(21201)
        for _ in range(100):
            a=[]; balance=L; start=100; end=125
            for i in range(20):
                q=rng.randint(-balance,10000000);f=rng.choice((0,5000));balance+=q
                a.append(dict(ts=start+i+1,delta_lamports=q,fee_lamports=f,signature=str(i)))
            prices=[[t,str(rng.randint(1,10**8)/10**6)] for t in range(start,end+1)]
            self.assert_invariant(build_report(dict(address="test",start=start,end=end,
                opening_lamports=L,closing_lamports=balance,events=a,prices=prices)))

if __name__ == "__main__": unittest.main()
