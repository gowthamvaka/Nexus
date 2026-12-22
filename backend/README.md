# SupplyChain Nexus · Role 1

Run from the repository root on Python 3.10 or newer. The engine uses the standard library.

```powershell
python -m backend.demo
python -m pip install -r backend/requirements-dev.txt
python -m pytest backend/tests -q
ruff check backend
ruff format --check backend
```

The demo runs T1, then loads the design's initial committed allocation as a fixture. It applies the S1 stock cut, negotiates emergency sourcing and express transit, and amends both retailer orders. It uses in-memory holds. No database, live transport integration or optimization service is needed.

| Thread | Messages | Units | Price in minor units |
|---|---:|---:|---:|
| T1 | 9 | 180 | 5560 |
| T7 | 8 | 60 | 5795 |
| T8 | 9 | 20 | 978 |
| R1 amendment | 4 | 50 | 19493 |
| R2 amendment | 5 | 30 | 18595 |

## Integration contract

1. Role 2 loads an immutable scenario snapshot. Build one Policy per trading side and product with price, quantity and day weights in that order. Use Supplier.quote for delivered stock, Logistics.shipment for a dispatch bucket, Manufacturer.sale for the minimum margin and Retailer.demand for order bounds. An empty range raises ValueError. Skip that candidate. After commitment debit buyer budgets via update_state and refresh buckets from the database.
2. Give each Thread a unique key, scenario version and two independently configured agents. For automatic runs call run(reserve). For step mode first call advance(tick, version), then decide() and submit(message, tick, reserve) while active. A REQUEST is optional and never binding. Six offers per side are allowed, three for amendments. A newer scenario closes open threads. At 20 silent ticks advance expires the thread. One writer must serialize each run.
3. The reserve callback receives a VALIDATED agreement. Atomically validate current inventory, price, timetable, budget and version against durable state. Use thread and version as the idempotency key. Return True after a successful hold or False on a conflict. A raised exception leaves the message retryable. On bundle success call confirm_bundle(True) after durable commit. On failure release all holds in storage and call confirm_bundle(False). Split shared procurement into Leg records by order. The simulator owns durable rollback, deduplication across restarts and bundle history.
4. For disruptions pass impact only undispatched resource balances or mark frozen legs dispatched. Supply and capacity are absolute remaining resource totals. Cost inputs are unit prices in minor units. Demand inputs are total finished units. Run plan on the affected pool with feasible finished capacity including frozen shipments. Use plan.actions for releases and plan.revisions for proposed quantities. Role 2 must validate the actual dated production and transport schedule. Zero quantities require cancellation. Pass only mutable quantities into amend when part of an order has shipped. Keep the original agreement until a replacement bundle commits.
5. For failed orders call recover once per planning round. The callback negotiates each rung and returns newly held units. Record attempts and unmet units. Release tentative holds when the floor fails. Do not include dispatched units in this mutable order.
6. Role 3 consumes public message history and aggregate results via Role 2. Map Terms.price to unit_price at the wire boundary. Message IDs are deterministic strings. The SYSTEM commit targets the thread. Never serialize agents or policy objects to the public stream. Privacy here is a logical boundary within one process. Role 2 owns database access control and private decision storage.

## Decisions and tests

- Infeasible terms return None. Unreachable aspiration is clipped to the price range. Price offers use integer minor units with directional rounding. S1 prefers later delivery. Buyer utility retains original demand bounds during discounts, while the seller fixes the revised quantity.
- Whole floors are awarded by priority, latest day and order ID. Skip an unaffordable floor. Redistribute capped shares with exact rational arithmetic and largest remainders.
- test_role1.py covers message validity, isolation, replay, hard limits, shocks, fallback and 1,000 seeded bargains. test_regression.py checks recovery prices, failed amendments, frozen shipments, policy sensitivity and 1,000 generated allocation cases.
- Full AT-01 through AT-16 acceptance requires the other roles. This suite covers the in-process contracts. PostgreSQL isolation, concurrency, persistent event chains, the complete initial T2–T6 simulation, benchmark and browser flow remain integration work.

