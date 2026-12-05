# SOL Ledger

A read-only weekly statement for one Solana address. When the estimated value of native SOL changes, how much came from movements of SOL, network fees, and changes in market price? Every transaction in a live statement links to its public receipt. Korean and English are available in the same view.

![Illustrative wallet statement](media/overview.png)

## Try it

For a self-contained tour, open [the illustrative demo](docs/index.html) in a browser. It includes fictional prices and transactions. It can also be served from the repository’s `docs/` folder on GitHub Pages.

Open `web/index.html` for an offline example. Keep `web/demo.js` beside it. All three example transactions and all example prices are fictional. For a public address lookup, use Python 3.9 or newer. No installation, wallet connection, funds, or signing required.

```sh
python3 server.py
```

Open [the local app](http://127.0.0.1:8765). Use the official example address button or enter a **public** address for which you are comfortable sending a lookup to your configured RPC provider. The app contacts CoinGecko for SOL/USD time series. The wallet address goes only to the Solana provider. The server listens on loopback, does not write reports to disk and suppresses HTTP query logs. It is a local app with no billing or account management.

Optional provider settings are listed in `.env.example`. Copy the file to `.env` locally and set only the needed entries. Default public endpoints can return rate limits. Event-heavy wallets or incomplete archive history can also cause refusal. Do not send keys in chat, put them in client JavaScript, or include `.env` in a public repository.

## How CoinGecko API is used

The [SOL market chart range endpoint](https://docs.coingecko.com/reference/coins-id-market-chart-range) supplies sampled USD prices for the start, end and times of balance changes. The engine picks the closest quote, favoring the earlier one on a tie. These prices estimate market value and may differ from trade execution prices. The UI shows the largest quote offset. It declines a calculation if a required quote is over 24 hours away, or if the nearest quotes bracketing a required time are over 36 hours apart. Live price attribution is visible on the report. Data powered by [CoinGecko](https://www.coingecko.com/).

## How Solana is used

Only read methods are allowed. The adapter checks the mainnet genesis, pins a finalized closing slot and reads the address's transaction history. It joins the account index in each transaction to pre- and post-balances. It charges the reported network fee to this address only when it paid the fee. A failed transaction can still incur a network fee. When multiple transactions share a slot the adapter checks block order. It verifies sequential balances and checks the result against the finalized account state. The [Solana account information documentation](https://solana.com/docs/rpc/http/getaccountinfo) and [transaction record documentation](https://solana.com/docs/rpc/http/gettransaction) explain the inputs.

The scope is **native SOL in one ordinary system-owned account, for a maximum of 32 in-window transactions**. SPL assets, wrapped SOL as a token holding, stake accounts, program accounts and other addresses are outside scope. A swap or rent deposit may appear as SOL moving out. The report cannot identify revenue, external deposits, aggregate portfolio returns, counterparties or taxable gains. An RPC provider with a silently incomplete address index can hide offsetting events even when the balances agree.

## Calculation

At each observed transaction, movement before fees is the signed change in lamports **plus** the fee the address actually paid. The fee contribution is negative. Both are valued at the transaction's matched market price. Between events, the prior SOL balance is multiplied by the change in price. The three independently computed components must sum to closing USD value minus opening USD value. The engine performs this check before display rounding.

In the synthetic example the wallet ends with fewer SOL even though USD value rises by about $161. This is a fictional statement, not money earned. The confirmed public example in `examples/live-check.json` is a separate, dated result from the address in [Solana's own docs](https://solana.com/docs/rpc/http/getbalance). Its week contained no transactions. Both ends held 0.001 SOL, and the computed value change of about −$0.01418 came from market price changes. The underlying CoinGecko feed is excluded from the release.

![Transaction evidence and scope](media/evidence.png)

## Reproduce the checks

```sh
python3 -m unittest discover -s . -p 'test_*.py' -v
python3 tools/build_demo.py
```

The tests use controlled fixtures, and the HTTP integration tests start only a loopback server. The separate live check is dated evidence and is not part of the deterministic tests. To repeat the live check today, start the app and use the public example address. The rolling seven-day period and valuation will change.

## Trial service with no market-price feed

`pilot.py` is a separate offline reconciliation tool for a dataset the client is entitled to provide. The customer supplies a CSV and independent opening and closing SOL quantities. It renders printable Korean HTML if the quantities agree exactly in integer lamports. It never requests prices or transfers money. Its result verifies arithmetic on supplied data, not completeness against the blockchain. Open `examples/sol-quantity-sample.html` to see a fully fictional deliverable.

```sh
python3 pilot.py examples/sol-quantity-sample.csv --opening-sol 12 --closing-sol 13.89998 \
  --from 2026-11-23T00:00:00Z --until 2026-11-30T00:00:00Z \
  --label '예시 운영팀' --fictional --out example-output.html
```

The market-data app is for the hackathon and personal evaluation. The [CoinGecko license guide](https://support.coingecko.com/articles/1043089972-what-are-the-differences-between-commercial-and-custom-licenses) describes commercial use and redistribution. Do not sell the hackathon feed, Demo data or the raw market series. `pilot.py` is designed to operate without CoinGecko data.

## Project status

Created on December 5, 2026 for the Long Tail analytics track. This is a self-initiated prototype. It is unaffiliated with Solana, CoinGecko or any wallet manufacturer. The code, browser view and example reports are complete locally. This package does not represent an accepted hackathon submission, a customer agreement or subscription revenue.
