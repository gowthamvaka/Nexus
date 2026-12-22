# Person 3 · Dashboard and benchmark

Open [the local dashboard](http://127.0.0.1:8000/) after starting Compose. Enter the OPERATOR_TOKEN value from the root .env, excluding the equals sign. The dashboard keeps it in memory for the current page. Reloading prompts for it again. The current run ID is kept in session storage. Select a saved run from the name menu or create a fresh one.

## Demonstration

1. Choose **New run** and **Start simulation** with the default settings. The overview should show 110 units, six agreements and resource cost 14,045.00.
2. Inspect the M1 ↔ S1 thread in **Negotiations**. The chart uses each sender's offers. The message table also shows acceptance and the system commit.
3. In **Network**, choose an agent to filter shipment lots. S2 supplies casings for every lot and chips for some lots. Green paths represent allocations. They do not indicate real-time truck positions.
4. On day zero, in **Disruptions**, apply **Supply → S1 CHIP → 60**. Read the event chain and unmet demand. The API serializes the change using the expected version and an idempotency key.
5. Open **Analytics**. The previous, negotiated and optimal outcomes correspond to the same run. Select Version 1 to inspect its original plan. Return to the latest version before stepping or applying another shock.

[Desktop overview](overview.png) · [Analytics](analytics.png) · [Mobile overview](mobile.png)

| Measure | Original | Revised negotiation | Revised benchmark |
|---|---:|---:|---:|
| R1 / R2 | 60 / 50 | 50 / 30 | 55 / 25 |
| Units | 110 | 80 | 80 |
| Priority-weighted units | 230 | 180 | 190 |
| Jain fairness | 1.000 | 0.974 | 0.920 |
| Resource cost | 14,045.00 | 10,710.00 | 10,727.50 |
| Manufacturer margin | 4,679.30 | 1,794.60 | N/A |

## Evaluation

The dashboard shows two benchmarks. The relaxed benchmark permits orders
below their minimum quantity. The benchmark with minimums requires each
retailer to receive either zero units or at least its minimum, including
already dispatched units. Both use the same physical resources and delivery
windows. Both ignore private negotiation price limits and policies, so the
constrained result is a bound under matching quantity constraints.

The baseline endpoint returns the relaxed result in `result` and the
benchmark with minimums in `constrained`. The comparison endpoint exposes
both as `baseline` and `constrained`.

### Delivery windows

For new plans the first acceptable arrival is the preferred day. R1 receives on days 4–5 and R2 on days 5–6, inclusive. Each split shipment must meet the window. The retail agreement records the last arrival. If bargaining fails, the planner excludes the unsuccessful date for that order, discards tentative deals and reschedules from available stock. A later arrival still incurs the configured delay penalty. No change is made to already dispatched shipments.

The planner, evaluator and CP-SAT benchmark share these windows. New snapshots include delivery-window version 2 in their input hash. Previously saved versions retain their earlier evaluation rules. Start a new simulation to test the fix. With R1 demand 0 and R2 demand 50, factory capacities 49, 50 and 60 should all deliver 50 units within the window.

The [updated 30-trial results](seeded-results-window-v2.json) preserve the allocation and fairness figures in the original report. Some routes and costs changed when early lots were excluded. Keep the [original data](seeded-results.json) for comparison.

The server reads the stored scenario, tick, seed and fixed shipments for the selected version. The dashboard requests a benchmark once per version. Subsequent requests reuse its database result for the same input hash. No third-party app or external model receives the inputs.

OR-Tools CP-SAT assigns integer units by retailer, chip source, factory day and carrier. Casings come from S2. Each unit consumes two chips, one casing, one production slot and one carrier slot. The solver deducts resources already used by fixed shipments. A common validator checks the shipments of both methods against supply, capacity, timetable, deadlines and demand. The benchmark treats floor shortfall as a soft objective and may fill below a floor. The negotiation policy can decline orders below their floor. The solver also sees all costs and ignores price limits.

The first solve minimizes total shortfall below requested floors. The next maximizes priority-weighted fill while keeping that minimum. The last minimizes resource cost at those two optima. Each pass must prove optimality within three seconds. Otherwise the API returns a conflict. No approximate result receives an optimal label.

- The dashboard divides integer monetary values by 100. No currency is assumed. Resource cost includes component costs, assembly, transport and late penalties at the selected version's rates. The 17.50 cost difference reflects a different shipment mix.
- Negotiated spend uses actual agreement prices for materials and carriers. Margin is retail revenue less this spend, assembly and delay penalties. These are separate from the centralized comparison.
- Delay measures days after the preferred day for each unit. Jain fairness uses normalized fill ratios for positive-demand retailers. It is undefined when every ratio is zero. A no-demand scenario reports full fulfilment by convention.
- Rerouted units are the change in route mix for retained demand, excluding dropped units. A route comprises retailer, chip supplier, carrier and dispatch day.
- Explicit rejections count REJECT messages. A turn-limit failure can end a thread without an explicit rejection. Convergence is committed threads divided by threads in that version.

## Reproduction

Run from the project root after following the dependency instructions in the README. The experiment runner is independent of Docker and PostgreSQL.

```powershell
python -m backend.experiments --seed 42 --count 30
npm ci --prefix frontend
npm run build --prefix frontend
npm test --prefix frontend
```

The browser test uses installed Chrome on Windows. On Linux install Chromium through Playwright as in the CI workflow. Run tests against the local Compose stack. Each browser run saves a scenario and run. The client uses React, TypeScript, Vite, local Inter fonts, Lucide icons and custom SVG graphics. For separate frontend development, run `npm run dev --prefix frontend` with the backend running on port 8000. Vite forwards API and WebSocket requests to loopback.

[Recorded paired trials and summary](seeded-results.json) use seeds 42 through 71. Each seed generates even S1 stock between 40 and 200, even S2 stock between 60 and 140, road capacity between 30 and 90 and daily factory capacity between 30 and 80. Both methods start from the same generated configuration. These are independent initial scenarios, separate from the day-zero disruption demo.

| Mean ± population standard deviation | Negotiated | Benchmark |
|---|---:|---:|
| Filled units | 95.33 ± 17.11 | 95.33 ± 17.11 |
| Priority-weighted units | 204.40 ± 32.41 | 207.80 ± 29.67 |
| Fairness | 0.991 ± 0.011 | 0.974 ± 0.035 |

The results describe these 30 scenarios. They do not establish general superiority. The system remains a six-day, single-operator simulation with fixed agent roles. WebSocket events describe committed transactions. The interface cannot intervene midway through a database transaction.
