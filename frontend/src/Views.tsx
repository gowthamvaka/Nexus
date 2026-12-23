import { useEffect, useState } from "react";
import {
  Activity,
  ArrowRight,
  Boxes,
  Check,
  ChevronRight,
  GitBranch,
  MessageSquare,
  PackageCheck,
  Scale,
  Truck,
  Zap,
} from "lucide-react";
import {
  Api,
  cash,
  Data,
  Log,
  Message,
  Metrics,
  names,
  pct,
  Thread,
} from "./api";
import { Network, Routes } from "./Network";

export function describe(e: Log) {
  const p = e.payload;
  switch (e.type) {
    case "message.sent":
      return p.type === "COMMIT"
        ? "Agreement committed"
        : p.sender +
            " · " +
            p.type?.toLowerCase() +
            " " +
            (p.terms ? cash(p.terms.unit_price) : "");
    case "bundle.committed":
      return p.order + " · " + p.quantity + " units committed";
    case "negotiation.started":
      return p.buyer + " and " + p.seller + " started talks";
    case "reservation.released":
      return p.order + " reservations reopened";
    case "order.fallback":
      return p.order + " · " + p.rungs?.join(", ");
    case "run.stable":
      return "Plan stable · " + p.filled + " units";
    case "disruption.received":
      if (p.type === "BATCH")
        return "Combined disruption · " + (p.changes?.length ?? 0) + " changes";
      return (
        (p.target?.agent ?? "System") +
        " · " +
        p.type?.toLowerCase().replaceAll("_", " ")
      );
    case "run.stepped":
      return "Simulation advanced to day " + p.tick;
    default:
      return e.type.replaceAll(".", " ").replaceAll("_", " ");
  }
}
export function Timeline({
  events,
  chain = false,
}: {
  events: Log[];
  chain?: boolean;
}) {
  return (
    <div
      className={"timeline " + (chain ? "chain" : "")}
      role="region"
      aria-label={chain ? "Event chain" : "Activity timeline"}
      tabIndex={0}
    >
      {events.map((e) => {
        const I = e.type.startsWith("disruption")
          ? Zap
          : e.type.startsWith("message")
            ? MessageSquare
            : e.type.includes("committed")
              ? PackageCheck
              : e.type.includes("negotiation")
                ? GitBranch
                : Activity;
        return (
          <div className="item" key={e.seq}>
            <div className={"dot " + (I === Zap ? "warn" : "")}>
              <I size={16} />
            </div>
            <div>
              <strong>{describe(e)}</strong>
              {e.type === "disruption.received" && e.payload.changes && (
                <ul>
                  {e.payload.changes.map((change, index) => (
                    <li key={index}>
                      {change.target.agent} {change.target.product} ·{" "}
                      {change.type} → {change.new_value}
                    </li>
                  ))}
                </ul>
              )}
              <small>
                {chain && e.cause_seq ? "From #" + e.cause_seq + " · " : ""}V
                {e.version} · {e.type.split(".")[0]}
              </small>
            </div>
            <code>#{e.seq}</code>
          </div>
        );
      })}
      {!events.length && <p className="empty">Waiting for events…</p>}
    </div>
  );
}
export function KPIs({ data }: { data: Data }) {
  const { m, prior } = data;
  return (
    <div className="cards">
      {[
        {
          Icon: PackageCheck,
          title: "Fulfilment",
          val: pct(m.fulfilment),
          detail: m.filled + " of " + m.demand + " units",
          ratio: m.fulfilment,
        },
        {
          Icon: Boxes,
          title: "Resource cost",
          val: cash(m.resource_cost),
          detail: prior
            ? "Previous " + cash(prior.resource_cost)
            : "Includes late penalties",
        },
        {
          Icon: Scale,
          title: "Fairness index",
          val: m.fairness?.toFixed(3) ?? "—",
          detail: "Across active retailers",
          ratio: m.fairness,
        },
        {
          Icon: MessageSquare,
          title: "Agreements",
          val: String(m.agreements),
          detail: m.threads + " threads · " + m.messages + " messages",
        },
      ].map(({ Icon, title, val, detail, ratio }) => (
        <section className="panel kpi" key={title}>
          <div className="label">
            <Icon size={17} />
            {title}
          </div>
          <div className="value">{val}</div>
          <small>{detail}</small>
          {ratio != null && (
            <div
              className="gauge"
              style={{
                background:
                  "conic-gradient(var(--green) " +
                  ratio * 360 +
                  "deg,#e9eeeb 0)",
              }}
            >
              <span>
                {ratio === 1 ? <Check size={20} /> : Math.round(ratio * 100)}
              </span>
            </div>
          )}
        </section>
      ))}
    </div>
  );
}
export function Home({
  data,
  events,
  go,
}: {
  data: Data;
  events: Log[];
  go: (page: number) => void;
}) {
  const [all, setAll] = useState(false);
  return (
    <>
      <KPIs data={data} />
      {data.execution && (
        <section className="panel pad">
          <h2>Delivery progress</h2>
          <div
            className="scroll"
            role="region"
            aria-label="Delivery progress"
            tabIndex={0}
          >
            <table>
              <thead>
                <tr>
                  <th>Retailer</th>
                  <th>Requested</th>
                  <th>Allocated</th>
                  <th>Dispatched</th>
                  <th>Delivered</th>
                  <th>Credited</th>
                  <th>Excess</th>
                  <th>Unfilled</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(data.execution).map(([id, q]) => (
                  <tr key={id}>
                    <td>{names[id]}</td>
                    <td>{q.requested}</td>
                    <td>{q.allocated}</td>
                    <td>{q.dispatched}</td>
                    <td>{q.delivered}</td>
                    <td>{q.credited}</td>
                    <td>{q.excess}</td>
                    <td>{q.unfilled}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      <div className="split">
        <Network data={data} expand={() => go(2)} />
        <section className="panel activity">
          <div className="paneltitle">
            <h2>Activity log</h2>
            <button className="text" onClick={() => setAll(!all)}>
              {all ? "Highlights" : "All events"}
            </button>
          </div>
          <Timeline
            events={events
              .filter((e) => all || e.type !== "message.sent")
              .slice()
              .reverse()}
          />
        </section>
      </div>
      <section className="panel">
        <div className="paneltitle">
          <h2>Shipment plan</h2>
          <button className="text" onClick={() => go(3)}>
            View analytics <ArrowRight size={15} />
          </button>
        </div>
        <Routes rows={data.rows} />
      </section>
    </>
  );
}
function Chart({ rows }: { rows: Message[] }) {
  const bids = rows.filter(
    (e) => ["OFFER", "COUNTEROFFER"].includes(e.type) && e.terms,
  );
  if (bids.length < 2) return null;
  const prices = bids.map((m) => m.terms!.unit_price),
    low = Math.min(...prices),
    high = Math.max(...prices);
  const y = (n: number) => 94 - (76 * (n - low)) / (high - low || 1);
  const x = (i: number) => 65 + (450 * i) / (bids.length - 1);
  return (
    <svg
      viewBox="0 0 560 120"
      className="plot"
      aria-label="Price by offer"
      role="img"
    >
      {[low, high].map((v, i) => (
        <g key={i}>
          <text x="4" y={y(v) + 4}>
            {cash(v)}
          </text>
          <path d={"M60 " + y(v) + "H540"} stroke="#dee6e2" />
        </g>
      ))}
      {[...new Set(bids.map((b) => b.sender))].map((actor, i) => {
        const points = bids
          .map((b, j) => ({ b, j }))
          .filter(({ b }) => b.sender === actor);
        return (
          <g key={actor} color={i ? "#e77338" : "#168370"}>
            <polyline
              points={points
                .map(({ j }) => x(j) + "," + y(prices[j]))
                .join(" ")}
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
            />
            {points.map(({ j }) => (
              <circle
                key={j}
                cx={x(j)}
                cy={y(prices[j])}
                r="4"
                fill="currentColor"
              >
                <title>
                  {actor} · {cash(prices[j])}
                </title>
              </circle>
            ))}
            <text
              x={x(points.at(-1)!.j) + 8}
              y={y(prices[points.at(-1)!.j]) + 4}
              fill="currentColor"
            >
              {actor}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
function Conversation({ api, t }: { api: Api; t: Thread }) {
  const [rows, set] = useState<Message[]>([]),
    [error, fail] = useState("");
  useEffect(() => {
    api<Message[]>("negotiations/" + t.id + "/messages")
      .then(set)
      .catch((e) => fail(e.message));
  }, [t.id, api]);
  const schedule =
    t.schedule ?? rows.find((r) => r.terms?.schedule)?.terms?.schedule;
  return (
    <section className="panel">
      <div className="paneltitle">
        <h2>
          {names[t.buyer]} ↔ {names[t.seller]}
        </h2>
        <span className="pill">{t.status.toLowerCase()}</span>
      </div>
      {error && <p>{error}</p>}
      {schedule && (
        <div
          className="scroll"
          role="region"
          aria-label="Transport schedule"
          tabIndex={0}
        >
          <table aria-label="Transport schedule">
            <caption className="scheduleTitle">
              {t.schedule_reconstructed
                ? "Original shipment records · reconstructed"
                : t.schedule
                  ? "Agreed dispatch schedule"
                  : "Proposed dispatch schedule"}
            </caption>
            <thead>
              <tr>
                <th>Dispatch</th>
                <th>Arrival</th>
                <th>Units</th>
              </tr>
            </thead>
            <tbody>
              {schedule.map((line) => (
                <tr key={line.dispatch_day}>
                  <td>Day {line.dispatch_day}</td>
                  <td>Day {line.arrive_day}</td>
                  <td>{line.quantity}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Chart rows={rows} />
      <div
        className="scroll"
        role="region"
        aria-label="Negotiation messages"
        tabIndex={0}
      >
        <table>
          <thead>
            <tr>
              {[
                "#",
                "Sender",
                "Decision",
                "Reason",
                "Price",
                "Units",
                schedule ? "Dispatch days" : "Day",
              ].map((k) => (
                <th key={k}>{k}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.seq}>
                <td>{r.seq}</td>
                <td>{r.sender}</td>
                <td>{r.type.toLowerCase()}</td>
                <td>
                  {r.decision?.source === "LEGACY_UNKNOWN" ? (
                    <>
                      <strong>Legacy · source unrecorded</strong>
                      <div>{r.reason_code?.replaceAll("_", " ").toLowerCase() ?? "—"}</div>
                    </>
                  ) : r.decision ? (
                    <>
                      <strong>
                        {r.decision.source} · Round {r.decision.round}
                      </strong>
                      <div>
                        {r.decision.explanation}
                        {r.decision.context?.explanation_source ===
                          "MODEL_CATEGORY" && " (category summary)"}
                      </div>
                      <small>
                        {r.decision.model} · {r.decision.prompt_version} ·{" "}
                        {r.decision.validation}
                      </small>
                    </>
                  ) : (
                    (r.reason_code
                      ?.replace(/^GEMINI_/, "")
                      .toLowerCase()
                      .replaceAll("_", " ") ?? "—")
                  )}
                </td>
                <td>{r.terms ? cash(r.terms.unit_price) : "—"}</td>
                <td>{r.terms?.quantity}</td>
                <td>
                  {r.terms && schedule
                    ? schedule.map((s) => s.dispatch_day).join(", ")
                    : r.terms?.day}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="note">
        {t.status === "AGREED"
          ? "Both parties accepted feasible terms. The system committed the bundle."
          : "This thread ended without a committed bundle. Check the final message and recovery log."}
      </p>
      {t.agreement_status && (
        <p className="note">
          Agreement at plan version ·{" "}
          {(t.plan_status ?? t.agreement_status)
            .toLowerCase()
            .replaceAll("_", " ")}
          {" · "}Current disposition ·{" "}
          {(t.current_agreement_status ?? t.agreement_status)
            .toLowerCase()
            .replaceAll("_", " ")}
        </p>
      )}
    </section>
  );
}
export function Negotiations({ api, data }: { api: Api; data: Data }) {
  const [selected, set] = useState("");
  const t = data.threads.find((r) => r.id === selected) ?? data.threads[0];
  return t ? (
    <div className="split left">
      <section className="panel">
        <div className="paneltitle">
          <h2>Threads · {data.threads.length}</h2>
        </div>
        {data.threads.map((r) => (
          <button
            className={"thread " + (t.id === r.id ? "on" : "")}
            key={r.id}
            onClick={() => set(r.id)}
          >
            <div>
              <strong>
                {r.buyer} ↔ {r.seller}
              </strong>
              <small>
                {r.code.split("-")[0] === "CASING"
                  ? "Casings"
                  : r.code.startsWith("S")
                    ? "Chips"
                    : r.code.startsWith("L")
                      ? "Transport"
                      : "Controllers"}{" "}
                · {r.status.toLowerCase()}
              </small>
            </div>
            <b>{r.unit_price != null ? cash(r.unit_price) : "—"}</b>
            <ChevronRight size={16} />
          </button>
        ))}
      </section>
      <Conversation key={t.id} t={t} api={api} />
    </div>
  ) : (
    <p className="panel empty">
      No new negotiations were needed for this version.
    </p>
  );
}
export function Analytics({
  data,
  retry,
  benchmarkAllowed,
}: {
  data: Data;
  retry: () => void;
  benchmarkAllowed: boolean;
}) {
  const { m, prior, base, constrained } = data;
  const measures: [string, (a: Metrics) => string | number][] = [
    ["Units filled", (a) => a.filled],
    ["Fulfilment", (a) => pct(a.fulfilment)],
    ["Priority-weighted units", (a) => a.priority_units],
    ["Floor shortfall", (a) => a.floor_shortfall],
    ["Jain fairness", (a) => a.fairness?.toFixed(3) ?? "—"],
    ["Delay · unit-days", (a) => a.delay],
    [
      "Mean / max delay",
      (a) => a.average_delay.toFixed(2) + " / " + a.max_delay,
    ],
    ["Resource cost", (a) => cash(a.resource_cost)],
  ];
  return (
    <>
      <div className="split">
        <section className="panel">
          <div className="paneltitle">
            <h2>Plan comparison</h2>
            <span className="pill">
              {!benchmarkAllowed
                ? "Restricted"
                : base
                  ? "CP-SAT · Optimal"
                  : "Benchmark pending"}
            </span>
          </div>
          {!benchmarkAllowed && (
            <p>Benchmark access requires an analyst or operator role.</p>
          )}
          {data.benchmarkError && (
            <p role="alert">
              Benchmark unavailable. {data.benchmarkError}{" "}
              <button onClick={retry}>Retry benchmark</button>
            </p>
          )}
          <div
            className="scroll"
            role="region"
            aria-label="Metric comparisons"
            tabIndex={0}
          >
            <table>
              <thead>
                <tr>
                  <th>Metric</th>
                  {prior && <th>Previous</th>}
                  <th>Negotiated</th>
                  <th>Relaxed</th>
                  <th>With minimums</th>
                </tr>
              </thead>
              <tbody>
                {measures.map(([title, f]) => (
                  <tr key={title}>
                    <td>{title}</td>
                    {prior && <td>{f(prior)}</td>}
                    <td>
                      <b>{f(m)}</b>
                    </td>
                    <td>{base ? f(base) : "—"}</td>
                    <td>{constrained ? f(constrained) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="note">
            Both benchmarks use resource costs and ignore private price and
            budget limits. The relaxed benchmark permits partial orders below
            the minimum. The second enforces the same minimum quantities as the
            negotiation planner. Negotiation policies can still reject feasible
            orders.
          </p>
        </section>
        <div className="stack">
          <section className="panel pad">
            <h2>Retailer fulfilment</h2>
            {Object.entries(m.requested).map(([id, d]) => (
              <div key={id} className="bars">
                <b>
                  {names[id]} · {d} requested
                </b>
                {(base ? [m, base] : [m]).map((a, i) => (
                  <div key={i}>
                    <small>{i ? "Benchmark" : "Negotiated"}</small>
                    <div className="track">
                      <div
                        style={{
                          width: pct((a.allocations[id] || 0) / d),
                          background: i ? "#ed8242" : "var(--green)",
                        }}
                      />
                    </div>
                    {a.allocations[id] || 0}
                  </div>
                ))}
              </div>
            ))}
          </section>
          <section className="panel pad">
            <h2>Negotiation effort</h2>
            {Object.entries({
              Offers: m.offers,
              "Explicit rejections": m.rejections,
              "Failed threads": m.failed,
              "Round limit reached":
                m.termination_counts == null
                  ? "Unavailable"
                  : (m.termination_counts.ROUND_LIMIT ?? 0),
              "Round limit rate":
                m.round_limit_rate == null
                  ? "Unavailable"
                  : pct(m.round_limit_rate),
              "Explicitly rejected threads":
                m.termination_counts == null
                  ? "Unavailable"
                  : (m.termination_counts.REJECTED ?? 0),
              "Timed out":
                m.termination_counts == null
                  ? "Unavailable"
                  : (m.termination_counts.TIMEOUT ?? 0),
              "Withdrawn from plan":
                m.termination_counts == null
                  ? "Unavailable"
                  : (m.termination_counts.PLAN_WITHDRAWN ?? 0),
              Convergence: m.threads ? pct(m.agreements / m.threads) : "—",
              "Orders using fallback": pct(m.fallback_rate),
              "Units rerouted": m.churn,
              "Projected contract spend": cash(m.spend),
              "Projected factory margin": cash(m.margin),
            }).map(([k, v]) => (
              <div key={k} className="pair">
                <span>{k}</span>
                <b>{v}</b>
              </div>
            ))}
          </section>
        </div>
      </div>
      <section className="panel pad">
        <h2>Resource cost breakdown</h2>
        <div className="costs">
          {Object.entries(m.costs).map(([k, v]) => (
            <div key={k}>
              <small>{k === "late" ? "Late penalties" : k}</small>
              <strong>{cash(v)}</strong>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
const targets: Record<string, string[]> = {
  SUPPLY: ["S1 CHIP", "S2 CHIP", "S2 CASING"],
  DEMAND: ["R1", "R2"],
  CAPACITY: ["M1", "L1", "L2"],
  COST: ["S1 CHIP", "S2 CHIP", "S2 CASING", "M1", "L1", "L2"],
};
export function Lab({
  data,
  events,
  apply,
  busy,
}: {
  data: Data;
  events: Log[];
  apply: (body: object) => void;
  busy: boolean;
}) {
  const [drafts, setDrafts] = useState([
    { id: 0, kind: "SUPPLY", target: "S1 CHIP", value: "60" },
  ]);
  const [error, setError] = useState("");
  function update(id: number, patch: Partial<(typeof drafts)[number]>) {
    setDrafts((rows) =>
      rows.map((row) => (row.id === id ? { ...row, ...patch } : row)),
    );
    setError("");
  }
  const { m, run, prior } = data;
  const ready = run.status === "STABLE" && run.version === m.version;
  const chain = events.filter(
    (e) =>
      e.version === m.version &&
      (!prior || e.type === "disruption.received" || e.cause_seq !== null),
  );
  return (
    <div className="split left">
      <form
        className="panel pad form"
        onSubmit={(e) => {
          e.preventDefault();
          const changes = drafts.map(({ kind, target, value }) => {
            const [agent, product = "CONTROLLER"] = target.split(" ");
            return {
              type: kind,
              target: { agent, product },
              new_value: Number(value),
              expected_version: run.version,
            };
          });
          const keys = changes.map((c) =>
            JSON.stringify([c.type === "SUPPLY" ? "SUPPLY" : c.type, c.target]),
          );
          if (new Set(keys).size !== keys.length) {
            setError("Each change must target a different resource.");
            return;
          }
          apply(changes.length === 1 ? changes[0] : { changes });
        }}
      >
        <h2>Inject a disruption</h2>
        {drafts.map(({ id, kind, target, value }, index) => (
          <fieldset key={id}>
            <legend>Change {index + 1}</legend>
            <label>
              Change
              <select
                value={kind}
                onChange={(e) => {
                  const k = e.target.value;
                  update(id, { kind: k, target: targets[k][0], value: "" });
                }}
              >
                {Object.keys(targets).map((k) => (
                  <option key={k} value={k}>
                    {k[0] + k.slice(1).toLowerCase()}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Target
              <select
                value={target}
                onChange={(e) => update(id, { target: e.target.value })}
              >
                {targets[kind].map((k) => (
                  <option key={k} value={k}>
                    {names[k.split(" ")[0]]} · {k}
                  </option>
                ))}
              </select>
            </label>
            <label>
              New{" "}
              {kind === "COST"
                ? "unit cost (minor units)"
                : kind === "CAPACITY"
                  ? "daily capacity"
                  : "quantity"}
              <input
                required
                type="number"
                min="0"
                max="1000000"
                step="1"
                value={value}
                onChange={(e) => update(id, { value: e.target.value })}
              />
            </label>
            {drafts.length > 1 && (
              <button
                type="button"
                onClick={() =>
                  setDrafts((rows) => rows.filter((r) => r.id !== id))
                }
              >
                Remove change
              </button>
            )}
          </fieldset>
        ))}
        <button
          type="button"
          disabled={drafts.length >= 20}
          onClick={() =>
            setDrafts((rows) => [
              ...rows,
              {
                id: Math.max(...rows.map((r) => r.id)) + 1,
                kind: "DEMAND",
                target: "R2",
                value: "30",
              },
            ])
          }
        >
          Add change
        </button>
        {error && <p role="alert">{error}</p>}
        <p>
          Only a changed value creates a new version. Unaffected commitments and
          dispatched shipments stay fixed.
        </p>
        <button className="primary" disabled={busy || !ready}>
          <Zap size={17} />
          {drafts.length > 1 ? "Apply combined disruption" : "Apply disruption"}
        </button>
        {!ready && (
          <small>Resume the current version or start a new run.</small>
        )}
      </form>
      <div className="stack">
        {prior && (
          <section className="panel pad">
            <h2>Recovery result</h2>
            <div className="value">
              {prior.filled} → {m.filled} units
            </div>
            <small>
              {m.demand - m.filled} unmet · {m.threads} negotiations · {m.churn}{" "}
              units rerouted
            </small>
            {Object.entries(m.fallbacks).map(([id, r]) => (
              <p key={id}>
                {names[id]} · {r.join(", ")}
              </p>
            ))}
          </section>
        )}
        <section className="panel">
          <div className="paneltitle">
            <h2>
              <Truck size={18} /> {prior ? "Recovery chain" : "Initial plan"}
            </h2>
            <span className="pill">Version {m.version}</span>
          </div>
          <Timeline events={chain} chain />
        </section>
      </div>
    </div>
  );
}
