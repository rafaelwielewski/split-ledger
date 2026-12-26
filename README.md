# split-ledger

Splitting a sale between a marketplace and its sellers is easy. Giving part of it back, after the sellers have already withdrawn the money, is where cents and debts go missing.

This is a small Django API that does both, on top of a double-entry ledger in PostgreSQL.

Designed by me, implemented with AI coding agents (Claude Code), and validated with an automated test suite.

## See it work

You need Docker, Python 3.12 or 3.13, and Poetry.

```bash
make install
make demo
```

```text
1. A customer pays 100.00 by card
   platform fee 3.20
   bakery     77.44
   courier    19.36

2. The bakery withdraws everything
   bakery      0.00
   courier    19.36

3. The customer returns part of the order: 33.33
   1.07 + 25.81 + 6.45 = 33.33 (platform, bakery, courier)
   bakery    -25.81
   courier    12.91

4. The bakery now owes money, so a withdrawal is refused
   422 Available balance is -25.81.

5. The next sale pays the debt first
   bakery     51.63
   courier    32.27

6. Twenty refunds of 30.00 hit that 100.00 sale at the same time
   3 accepted, 17 refused
   bakery    -18.07
   courier    14.85

Ledger: 7 operations, 0 that do not sum to zero
```

The operation count grows if you run it again on the same database. `make test` starts the database and runs the test suite, and `make dev` serves the API at `http://127.0.0.1:8000`. If those ports are taken, use `make dev PORT=8001` and set `DB_PORT` for the database (default 55432).

## API

| Method | Path | |
|---|---|---|
| POST | `/api/v1/checkout/quote` | Fee and split of a sale, without saving anything |
| POST | `/api/v1/payments` | Capture a sale and split it |
| GET | `/api/v1/payments/{id}` | Sale, status and how much each share gave back |
| POST | `/api/v1/payments/{id}/refunds` | Partial or total refund |
| POST | `/api/v1/recipients/{id}/payouts` | Withdraw from the available balance |
| GET | `/api/v1/recipients/{id}/balance` | Balance, available amount and debt |

The three endpoints that move money require an `Idempotency-Key` header.

```bash
curl -X POST http://127.0.0.1:8000/api/v1/payments \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: order-1' \
  -d '{"amount": "100.00", "currency": "BRL", "payment_method": "card", "installments": 1,
       "splits": [{"recipient_id": "bakery", "role": "seller", "percent": 80},
                  {"recipient_id": "courier", "role": "delivery", "percent": 20}]}'
```

Errors: `400` invalid input, `404` unknown id, `409` key reused for a different request, `422` the sale, the balance or the installment limit does not allow it.

## Decisions

**Refunds are weighed by what is left, not by the original percentage.** Applying 80/20 to each partial refund rounds every time, and after enough of them someone has returned a cent more than they received. Here each refund is divided in proportion to what each participant still holds. Nobody can return more than they have, and refunding the remainder takes everyone to exactly zero. The sale and the refund use the same function, [`allocate`](app/services/allocation.py): largest remainder, on integer cents, with ties going to whoever comes first.

**A recipient can go negative.** The customer should not wait for a seller to have balance. The debt is just a negative balance, so the next sale pays it without any extra code. The platform also returns its fee in proportion.

**The balance is not stored.** It is the sum of the recipient's ledger entries, so it cannot drift from them. The cost is a query that grows with history. A periodic balance snapshot would fix that when it matters.

**Every sale sums to zero.** Money that comes in is positive, and what the platform owes to someone is negative:

| Account | Amount |
|---|---|
| `cash` | 100.00 |
| `platform_fees` | -3.20 |
| `recipient:bakery` | -77.44 |
| `recipient:courier` | -19.36 |

**The database guards the ledger too.** Triggers reject an operation that does not sum to zero and any `UPDATE` or `DELETE` on the entries. The application already behaves, but a future bug or a manual fix in production might not.

**Locks are per row.** Refunds lock the payment and payouts lock the recipient. Sales only wait for each other when both create the same new recipient. The [concurrency tests](app/tests/test_concurrency.py) use real threads and commits, which is why the project needs PostgreSQL even for tests.

**The idempotency key commits with its effects.** A repeated request gets the original response, even if the payment has changed since. A request that was refused does not use up its key.

**Fees live in [`fees.toml`](fees.toml).** Each payment stores the fee it was charged, so a new rate never changes an old refund. An invalid file stops the application from starting.

**Events use an outbox.** Each one is saved in the same transaction as the money it describes. `make publish` sends what is pending to `WEBHOOK_URL`, signed with `WEBHOOK_SECRET` (HMAC-SHA256 in `X-Signature`), and retries failures with growing intervals. Delivery is at least once and not strictly ordered, so receivers should deduplicate by `id`. The command sends what is due and exits, so it fits in a cron job.

## What it does not do

- There is no authentication. It is meant to sit behind a service that has it.
- No card is charged and no bank is called. A payment is recorded as captured and a payout as paid.
- Debt is only recovered from future sales. If a seller never sells again, collecting is a business decision.
- Chargebacks, other currencies and removal of old idempotency keys are out.

## Layout

```text
app/api/        HTTP: validation, status codes
app/services/   the rules: allocation, fees, ledger, payments, refunds, payouts, idempotency, outbox
app/models.py   tables and constraints
app/migrations/0002_ledger_guards.py   the triggers
```

Settings come from environment variables (`DB_*`, `DJANGO_*`, `WEBHOOK_*`), with defaults in [`config/settings.py`](config/settings.py) that match `compose.yaml`.

## License

[MIT](LICENSE)
