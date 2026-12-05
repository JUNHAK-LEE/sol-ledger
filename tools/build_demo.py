"""Regenerate the deliberately fictional, offline guided example."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import build_report


def make():
    start = int(datetime(2026, 11, 27, tzinfo=timezone.utc).timestamp())
    day = 86400
    close = start + 7 * day
    prices = [100, 102, 101, 106, 111, 118, 121, 129]
    events = [
        (2, 'illustration-01', 2_000_000_000, 0, 'success'),
        (4, 'illustration-02', -3_000_005_000, 5_000, 'success'),
        (6, 'illustration-03', -5_000, 5_000, 'failed'),
    ]
    snap = dict(address='DEMO', start=start, end=close, opening_lamports=10_000_000_000,
                closing_lamports=8_999_990_000, source_label='Illustrative fixture · not on-chain',
                price_source='Illustrative prices · not CoinGecko market prices', data_kind='synthetic',
                events=[dict(ts=start+d*day, signature=s, delta_lamports=v, fee_lamports=f, status=z)
                        for d,s,v,f,z in events], prices=[[start+d*day, v] for d,v in enumerate(prices)])
    report = dict(build_report(snap), synthetic=True, data_kind='synthetic')
    (ROOT/'examples'/'illustrative.json').write_text(json.dumps(snap, indent=2)+'\n', encoding='utf-8')
    (ROOT/'web'/'demo.js').write_text('window.DEMO_REPORT = '+json.dumps(report,ensure_ascii=False)+';\n',encoding='utf-8')

if __name__=='__main__': make()
