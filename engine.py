"""Explain the change in USD value of one Solana address's native SOL balance.

The input contains observed balances, all native balance deltas in the interval
(including fees paid by the address), and dated price samples in USD per SOL.
Opening is immediately before the first included event. An event may occur at
either boundary. Numeric calculations use Decimal before returning JSON numbers.
This is a balance attribution. It does not classify counterparties, derive tax
lots, infer cash income, or include tokens and balances held by other accounts.
"""
from bisect import bisect_left
from decimal import Decimal, InvalidOperation, localcontext

LAMPORTS = 1_000_000_000
MAX_DISTANCE = 24 * 3600
MAX_BRACKET = 36 * 3600
MAX_LAMPORTS = 2**64 - 1
MAX_TIME = 253_402_300_799


def _integer(n, field, low, high):
    if type(n) is not int or not low <= n <= high:
        raise ValueError(f"{field} must be an integer in [{low}, {high}]")
    return n


def _label(x, field, default=None):
    if x is None and default is not None:
        return default
    if not isinstance(x, str) or not x.strip():
        raise ValueError(f"{field} must be nonempty text")
    return x.strip()


def _price(x):
    if type(x) not in (int, float, str, Decimal):
        raise ValueError("invalid USD price")
    try:
        v = Decimal(str(x))
    except (InvalidOperation, ValueError):
        raise ValueError("invalid USD price") from None
    if not v.is_finite() or not Decimal("1e-20") <= v <= Decimal("1e12"):
        raise ValueError("USD price must be finite and positive and within supported bounds")
    if len(v.as_tuple().digits) > 32:
        raise ValueError("unsupported USD price precision")
    return v


def _price_table(prices):
    if not isinstance(prices, (list, tuple)) or not 1 <= len(prices) <= 100_000:
        raise ValueError("one to 100000 historical price samples required")
    values = {}
    for point in prices:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("expected historical [timestamp, price] samples")
        t = _integer(point[0], "quote timestamp", 0, MAX_TIME)
        v = _price(point[1])
        if t in values and values[t] != v:
            raise ValueError("conflicting historical prices for one timestamp")
        values[t] = v
    return sorted(values), values


def _nearest(t, times, values):
    i = bisect_left(times, t)
    if i < len(times) and times[i] == t:
        return t, values[t]
    if 0 < i < len(times) and times[i] - times[i-1] > MAX_BRACKET:
        raise ValueError("historical price gap exceeds 36 hours at a valuation time")
    candidates = times[max(0, i-1):min(i+1, len(times))]
    quote_ts = min(candidates, key=lambda q: (abs(q-t), q))  # prefer earlier on a tie
    if abs(quote_ts-t) > MAX_DISTANCE:
        raise ValueError("nearest historical price is more than 24 hours away")
    return quote_ts, values[quote_ts]


def build_report(snapshot):
    """Return a JSON-safe attribution or raise ValueError if evidence doesn't reconcile.

    Deltas already contain the fee. A separate fee field carries only the fee paid
    by *this address*, or zero when someone else paid. Caller verifies all RPC
    history was available. Passing these checks cannot reveal missing offsetting
    events. Monetary outputs are unrounded USD floats for interoperable JSON.
    """
    if not isinstance(snapshot, dict):
        raise ValueError("expected a snapshot object")
    address = _label(snapshot.get("address"), "address")
    src = _label(snapshot.get("source_label"), "source_label", "Input snapshot")
    pricesrc = _label(snapshot.get("price_source"), "price_source", "CoinGecko")
    start = _integer(snapshot.get("start"), "start", 0, MAX_TIME)
    end = _integer(snapshot.get("end"), "end", start+1, MAX_TIME)
    opening = _integer(snapshot.get("opening_lamports"), "opening_lamports", 0, MAX_LAMPORTS)
    closing = _integer(snapshot.get("closing_lamports"), "closing_lamports", 0, MAX_LAMPORTS)
    events = snapshot.get("events")
    if not isinstance(events, (list, tuple)) or len(events) > 20_000:
        raise ValueError("expected an event list with at most 20000 events")
    times, values = _price_table(snapshot.get("prices"))
    t0, p0 = _nearest(start, times, values)
    t1, p1 = _nearest(end, times, values)
    distance = max(abs(t0-start), abs(t1-end))
    seen, rows = set(), []
    quantity, prior_ts, prior_price = opening, start, p0
    movement_lp = fees_lp = 0
    with localcontext() as ctx:
        ctx.prec = 100
        movement, fees, market = Decimal(0), Decimal(0), Decimal(0)
        for ev in events:
            if not isinstance(ev, dict):
                raise ValueError("expected an event object")
            ts = _integer(ev.get("ts"), "event timestamp", start, end)
            if ts < prior_ts:
                raise ValueError("events must be chronologically ordered")
            sig = _label(ev.get("signature"), "signature")
            if sig in seen:
                raise ValueError("duplicate transaction signature")
            seen.add(sig)
            delta = _integer(ev.get("delta_lamports"), "delta_lamports", -MAX_LAMPORTS, MAX_LAMPORTS)
            fee = _integer(ev.get("fee_lamports"), "fee_lamports", 0, MAX_LAMPORTS)
            if not 0 <= quantity+delta <= MAX_LAMPORTS:
                raise ValueError("event implies an invalid native SOL balance")
            qts, p = _nearest(ts, times, values)
            distance = max(distance, abs(ts-qts))
            move_lp = delta+fee
            move_usd = move_lp*p/LAMPORTS
            fee_usd = -fee*p/LAMPORTS
            # Holdings at the previous event experienced the price change first.
            market += quantity*(p-prior_price)/LAMPORTS
            movement += move_usd
            fees += fee_usd
            movement_lp += move_lp
            fees_lp -= fee
            quantity += delta
            prior_ts, prior_price = ts, p
            row = dict(ts=ts, signature=sig, delta_lamports=delta, fee_lamports=fee,
                       movement_lamports=move_lp, price_usd=float(p), price_ts=qts,
                       price_distance_s=abs(ts-qts), movement_usd=float(move_usd),
                       fees_usd=float(fee_usd), balance_after_lamports=quantity)
            if "slot" in ev and ev["slot"] is not None:
                row["slot"] = _integer(ev["slot"], "slot", 0, MAX_LAMPORTS)
            if "status" in ev and ev["status"] is not None:
                row["status"] = _label(ev["status"], "status")
            rows.append(row)
        if quantity != closing:
            raise ValueError("native SOL ledger does not reconcile to the closing balance")
        market += closing*(p1-prior_price)/LAMPORTS
        opening_usd, closing_usd = opening*p0/LAMPORTS, closing*p1/LAMPORTS
        change = closing_usd-opening_usd
        if movement+fees+market != change:
            raise ValueError("USD attribution does not reconcile")
        return dict(address=address, start=start, end=end, source_label=src, price_source=pricesrc,
                    scope="native_SOL", method="nearest", reconciled=True,
                    opening_lamports=opening, closing_lamports=closing,
                    opening_price_usd=float(p0), closing_price_usd=float(p1),
                    opening_price_ts=t0, closing_price_ts=t1,
                    opening_value_usd=float(opening_usd), closing_value_usd=float(closing_usd),
                    change_usd=float(change), movement_usd=float(movement),
                    fees_usd=float(fees), price_effect_usd=float(market),
                    movement_lamports=movement_lp, fees_lamports=fees_lp,
                    max_price_distance_s=distance, event_count=len(rows), events=rows)
