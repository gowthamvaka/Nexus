import { useState, useEffect, useMemo, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  BarChart3,
  Boxes,
  ChevronDown,
  CirclePlus,
  FastForward,
  LayoutDashboard,
  LogOut,
  MessagesSquare,
  Network as Nodes,
  Pause,
  Play,
  RefreshCw,
  X,
  Zap,
} from "lucide-react";

import "./style.css";
import { benchmark, client, Data, load, Log, Run } from "./api";
import { Analytics, Home, Lab, Negotiations } from "./Views";
import { Network } from "./Network";

const pages = [
  "Command center",
  "Negotiation room",
  "Supply chain network",
  "Analytics",
  "Disruption lab",
];
const nav = ["Overview", "Negotiations", "Network", "Analytics", "Disruptions"];
const icons = [LayoutDashboard, MessagesSquare, Nodes, BarChart3, Zap];
function Brand() {
  return (
    <div className="brand">
      <svg
        width="32"
        height="34"
        viewBox="0 0 32 34"
        fill="none"
        aria-hidden="true"
      >
        <path d="M16 1 31 9 16 17 1 9Z" fill="#ff8d4b" />
        <path d="m1 13 15 8 15-8v6l-15 8-15-8z" fill="#ff6c27" />
        <path d="m1 22 15 8 15-8v4l-15 8-15-8z" fill="#fcad7e" />
      </svg>
      Nexus
    </div>
  );
}
function Login({ open }: { open: (token: string) => void }) {
  const [value, set] = useState(""),
    [error, fail] = useState(""),
    [busy, wait] = useState(false);
  return (
    <div className="login">
      <form
        className="panel form"
        onSubmit={async (e) => {
          e.preventDefault();
          wait(true);
          try {
            await client(value.trim())("health");
            open(value.trim());
          } catch (e) {
            fail((e as Error).message);
          } finally {
            wait(false);
          }
        }}
      >
        <Brand />
        <div>
          <small>SUPPLY CHAIN SIMULATION</small>
          <h1>Operator access</h1>
          <p>
            Use the operator token from your local .env file to connect to the
            simulation.
          </p>
        </div>
        <label>
          Operator token
          <input
            type="password"
            autoComplete="off"
            placeholder="Enter your token"
            required
            value={value}
            onChange={(e) => set(e.target.value)}
          />
        </label>
        {error && <p role="alert">{error}</p>}
        <button className="primary" disabled={busy}>
          Connect to Nexus
        </button>
      </form>
    </div>
  );
}
function NewRun({
  start,
  close,
  busy,
}: {
  start: (body: object) => void;
  close: () => void;
  busy: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current?.showModal();
  }, []);
  return (
    <dialog ref={ref} onCancel={close}>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          const raw = Object.fromEntries(new FormData(e.currentTarget));
          start(
            Object.fromEntries(
              Object.entries(raw)
                .filter(([, v]) => v !== "")
                .map(([k, v]) => [k, k === "name" ? v : Number(v)]),
            ),
          );
        }}
      >
        <div className="row">
          <h2>New simulation</h2>
          <button
            type="button"
            className="icon"
            onClick={close}
            aria-label="Close"
          >
            <X size={18} />
          </button>
        </div>
        <label>
          Scenario name
          <input
            name="name"
            maxLength={100}
            required
            defaultValue={"Controller demo " + crypto.randomUUID()}
          />
        </label>
        <div className="fields">
          {Object.entries({
            s1: ["S1 chips", 180],
            s2: ["S2 chips", 100],
            casings: ["S2 casings", 150],
            factory: ["Factory / day", 60],
            road: ["Road / day", 80],
            express: ["Express / day", 40],
            r1: ["R1 demand", 60],
            r2: ["R2 demand", 50],
            priority1: ["R1 priority", 3],
            priority2: ["R2 priority", 1],
            seed: ["Seed", 42],
          }).map(([key, [label, value]]) => (
            <label key={key}>
              {label}
              <input
                type="number"
                name={key}
                required
                min={key.startsWith("priority") ? 1 : 0}
                max={1000000}
                defaultValue={value}
              />
            </label>
          ))}
          {Object.entries({
            procurement_budget: "Factory budget · minor units",
            retailer1_budget: "R1 budget · minor units",
            retailer2_budget: "R2 budget · minor units",
          }).map(([key, label]) => (
            <label key={key}>
              {label}
              <input
                type="number"
                name={key}
                min={0}
                max={1000000000000000}
                placeholder="Unlimited"
              />
            </label>
          ))}
        </div>
        <button className="primary" disabled={busy}>
          <Play size={16} />
          Start simulation
        </button>
      </form>
    </dialog>
  );
}
type PublicOverview = {
  run: {
    id: string;
    status: string;
    tick: number;
    version: number;
    seq: number;
  };
  quantities: Record<
    string,
    {
      requested: number;
      allocated: number;
      dispatched: number;
      delivered: number;
      credited: number;
      excess: number;
      unfilled: number;
    }
  >;
};

function ViewerWorkspace({
  token,
  runs,
  logout,
  loadMore,
  hasMore,
  busy,
}: {
  token: string;
  runs: Run[];
  logout: () => void;
  loadMore: () => void;
  hasMore: boolean;
  busy: boolean;
}) {
  const api = useMemo(() => client(token), [token]);
  const [selected, select] = useState(
    runs.find((r) => r.status === "STABLE")?.id ?? runs[0]?.id ?? "",
  );
  const [overview, show] = useState<PublicOverview>();
  const [error, fail] = useState("");
  const [attempt, retry] = useState(0);
  useEffect(() => {
    if (!selected) return;
    let active = true;
    let pending = false;
    async function refresh() {
      if (pending || !navigator.onLine) return;
      pending = true;
      try {
        const result = await api<PublicOverview>(
          "runs/" + selected + "/overview",
        );
        if (active) {
          show(result);
          fail("");
        }
      } catch (e) {
        if (active) fail((e as Error).message);
      } finally {
        pending = false;
      }
    }
    show(undefined);
    void refresh();
    const timer = window.setInterval(refresh, 15000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [api, selected, attempt]);
  return (
    <>
      <header>
        <div className="bar">
          <Brand />
          <div className="right">
            {token !== "nexus-public-demo" && (
              <button aria-label="Sign out" className="exit" onClick={logout}>
                <LogOut size={18} />
              </button>
            )}
          </div>
        </div>
      </header>
      <main>
        <div className="top">
          <h1>Simulation overview</h1>
          <div className="controls">
            <select
              aria-label="Simulation"
              value={selected}
              onChange={(e) => select(e.target.value)}
            >
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
            <button onClick={() => retry((n) => n + 1)}>Refresh</button>
            {hasMore && (
              <button disabled={busy} onClick={loadMore}>
                Load more runs
              </button>
            )}
          </div>
        </div>
        {error && <p role="alert">{error}</p>}
        {!selected && <p>No simulations available.</p>}
        {overview && (
          <section className="panel pad">
            <h2>
              Day {overview.run.tick} / 6 · {overview.run.status.toLowerCase()}
            </h2>
            <p>Plan version {overview.run.version}</p>
            <div
              className="scroll"
              role="region"
              aria-label="Delivery quantities"
              tabIndex={0}
            >
              <table>
                <thead>
                  <tr>
                    {[
                      "Retailer",
                      "Requested",
                      "Allocated",
                      "Dispatched",
                      "Delivered",
                      "Credited",
                      "Excess",
                      "Unfilled",
                    ].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(overview.quantities).map(([id, q]) => (
                    <tr key={id}>
                      <th>{id}</th>
                      {[
                        q.requested,
                        q.allocated,
                        q.dispatched,
                        q.delivered,
                        q.credited,
                        q.excess,
                        q.unfilled,
                      ].map((n, i) => (
                        <td key={i}>{n}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </main>
    </>
  );
}

function Workspace({ token, logout }: { token: string; logout: () => void }) {
  const api = useMemo(() => client(token), [token]);
  const [page, go] = useState(0),
    [runs, setRuns] = useState<Run[]>([]),
    [data, show] = useState<Data>(),
    [busy, wait] = useState(false),
    [notice, inform] = useState(""),
    [error, fail] = useState(""),
    [modal, toggle] = useState(false),
    [events, log] = useState<Log[]>([]),
    [online, connect] = useState(false);
  const selected = data?.run.id;
  const version = data?.m.version;
  const [benchmarkAttempt, retryBenchmark] = useState(0);
  const [nextCursor, setNextCursor] = useState<number | null>(null);
  const [role, setRole] = useState("");
  const canSimulate = ["administrator", "operator"].includes(role);
  const canBenchmark = ["administrator", "operator", "analyst"].includes(role);
  const canReadHistory = [
    "administrator",
    "operator",
    "manager",
    "auditor",
  ].includes(role);
  const [offline, setOffline] = useState(!navigator.onLine);
  useEffect(() => {
    const changed = () => setOffline(!navigator.onLine);
    window.addEventListener("online", changed);
    window.addEventListener("offline", changed);
    return () => {
      window.removeEventListener("online", changed);
      window.removeEventListener("offline", changed);
    };
  }, []);
  const generation = useRef(0);
  const historicalVersion = useRef<number | undefined>(undefined);
  const pending = useRef(false);
  const latest = useRef(0);
  const retry = useRef({ body: "", key: "" });
  async function action(fn: () => Promise<void>) {
    if (pending.current) return;
    pending.current = true;
    inform("");
    wait(true);
    fail("");
    try {
      await fn();
    } catch (e) {
      fail((e as Error).message);
    } finally {
      pending.current = false;
      wait(false);
    }
  }
  async function refresh(id: string, v?: number) {
    const seq = ++generation.current;
    const next = await load(api, id, v);
    if (seq !== generation.current) return;
    latest.current = next.run.seq;
    show((previous) =>
      previous?.run.id === id && previous.m.version === next.m.version
        ? {
            ...next,
            base: previous.base,
            constrained: previous.constrained,
            benchmarkError: previous.benchmarkError,
            benchmarkLoading: previous.benchmarkLoading,
          }
        : next,
    );
    setRuns((list) =>
      list.some((r) => r.id === id)
        ? list.map((r) => (r.id === id ? { ...r, ...next.run } : r))
        : [...list, next.run],
    );
    sessionStorage.setItem("nexus-run", id);
  }
  function loadMoreRuns() {
    if (nextCursor === null) return;
    action(async () => {
      const page = await api<Run[]>("runs?cursor=" + nextCursor);
      setRuns((list) => [
        ...list,
        ...page.filter((r) => !list.some((old) => old.id === r.id)),
      ]);
      setNextCursor(page.length === 100 ? nextCursor + page.length : null);
    });
  }
  useEffect(() => {
    if (!selected || !version || !canBenchmark) return;
    let cancelled = false;
    const update = (patch: Partial<Data>) => {
      if (!cancelled)
        show((current) =>
          current?.run.id === selected && current.m.version === version
            ? { ...current, ...patch }
            : current,
        );
    };
    update({ benchmarkLoading: true, benchmarkError: undefined });
    benchmark(api, selected, version).then(
      (result) =>
        update({
          base: result.result,
          constrained: result.constrained,
          benchmarkLoading: false,
        }),
      (error: Error) =>
        update({ benchmarkLoading: false, benchmarkError: error.message }),
    );
    return () => {
      cancelled = true;
    };
  }, [api, selected, version, benchmarkAttempt, canBenchmark]);
  function open(run: Run) {
    action(async () => {
      historicalVersion.current = undefined;
      go(0);
      if (run.status === "CREATED" && canSimulate)
        await api("runs/" + run.id + "/start", {});
      await refresh(run.id);
    });
  }
  useEffect(() => {
    action(async () => {
      const [list, session] = await Promise.all([
        api<Run[]>("runs"),
        api<{ role: string }>("session"),
      ]);
      setRole(session.role);
      setRuns(list);
      setNextCursor(list.length === 100 ? 100 : null);
      if (session.role === "viewer") return;
      const stored = sessionStorage.getItem("nexus-run");
      if (
        stored &&
        !list.some((r) => r.id === stored) &&
        /^[0-9a-f-]{36}$/i.test(stored)
      ) {
        try {
          const saved = await api<Run>("runs/" + stored);
          if (saved.status !== "CREATED") {
            await refresh(saved.id);
            return;
          }
        } catch {
          sessionStorage.removeItem("nexus-run");
        }
      }
      const last =
        list.find((r) => r.id === sessionStorage.getItem("nexus-run")) ??
        list.find((r) => r.status === "STABLE") ??
        list.find((r) => r.status !== "CREATED");
      if (last) await refresh(last.id);
    });
  }, [api]);
  useEffect(() => {
    log([]);
    connect(false);
    if (!selected) return;
    let closed = false,
      seq = 0,
      retries = 0,
      ws: WebSocket,
      timer = 0,
      update = 0;
    const dial = () => {
      ws = new WebSocket(
        (location.protocol === "https:" ? "wss://" : "ws://") +
          location.host +
          "/ws/runs/" +
          selected +
          "?after_seq=" +
          seq,
        ["nexus", token],
      );
      ws.onopen = () => {
        retries = 0;
        if (!closed) connect(true);
      };
      ws.onmessage = (msg) => {
        if (closed) return;
        const e: Log = JSON.parse(msg.data);
        if (e.seq <= seq) return;
        seq = e.seq;
        log((prev) => [...prev.slice(-499), e]);
        if (
          seq > latest.current &&
          ["run.stable", "run.paused", "run.resumed", "run.stepped"].includes(
            e.type,
          )
        ) {
          clearTimeout(update);
          update = window.setTimeout(function sync() {
            if (closed || e.seq <= latest.current) return;
            if (pending.current) update = window.setTimeout(sync, 350);
            else action(() => refresh(selected, historicalVersion.current));
          }, 350);
        }
      };
      ws.onclose = () => {
        if (!closed) {
          connect(false);
          timer = window.setTimeout(
            dial,
            Math.min(30000, 1000 * 2 ** retries++),
          );
        }
      };
    };
    dial();
    return () => {
      closed = true;
      clearTimeout(timer);
      clearTimeout(update);
      ws.close();
    };
  }, [selected, token]);
  function control(cmd: string) {
    action(async () => {
      await api("runs/" + selected + "/" + cmd, {});
      await refresh(selected!);
    });
  }
  function selectVersion(id: string, version: number, current: number) {
    const pinned = version === current ? undefined : version;
    action(async () => {
      await refresh(id, pinned);
      historicalVersion.current = pinned;
    });
  }
  const current = runs.find((r) => r.id === selected);
  const run = data?.run;
  const historic = data?.m.version !== run?.version;
  function apply(body: object) {
    const fingerprint = selected + JSON.stringify(body);
    if (retry.current.body !== fingerprint)
      retry.current = { body: fingerprint, key: crypto.randomUUID() };
    action(async () => {
      const result = await api<{ unchanged?: boolean; version: number }>(
        "runs/" +
          selected +
          ("changes" in body ? "/disruptions/batch" : "/disruptions"),
        body,
        retry.current.key,
      );
      if (result.unchanged) {
        inform(
          `Value unchanged. Plan version ${result.version} and all reservations were kept.`,
        );
        return;
      }
      await refresh(selected!);
    });
  }
  if (role === "viewer")
    return (
      <ViewerWorkspace
        token={token}
        runs={runs}
        logout={logout}
        loadMore={loadMoreRuns}
        hasMore={nextCursor !== null}
        busy={busy}
      />
    );
  return (
    <>
      <header>
        <div className="bar">
          <Brand />
          <nav>
            {nav.map((name, i) => {
              const Icon = icons[i];
              return (
                <button
                  aria-current={i === page ? "page" : undefined}
                  key={name}
                  disabled={
                    (i === 1 && !canReadHistory) || (i === 4 && !canSimulate)
                  }
                  onClick={() => go(i)}
                >
                  <Icon size={16} />
                  <span className="wide">{name}</span>
                  <span className="narrow">
                    {["Home", "Deals", "Network", "Stats", "Lab"][i]}
                  </span>
                </button>
              );
            })}
          </nav>
          <div className="right">
            <span className={"signal " + (online ? "connected" : "")}>
              <i />
              {online ? "Live" : selected ? "Connecting" : "Ready"}
            </span>
            {token !== "nexus-public-demo" && <button
              title="Sign out"
              aria-label="Sign out"
              className="exit"
              onClick={logout}
            >
              <LogOut size={18} />
            </button>}
          </div>
        </div>
      </header>
      <main>
        <div className="top">
          <div>
            <h1>{pages[page]}</h1>
            <div className="meta">
              {runs.length > 0 && (
                <label className="pick">
                  <select
                    aria-label="Simulation"
                    value={selected ?? ""}
                    disabled={busy}
                    onChange={(e) =>
                      open(runs.find((r) => r.id === e.target.value)!)
                    }
                  >
                    {!selected && <option value="">Choose run</option>}
                    {runs.map((r) => (
                      <option value={r.id} key={r.id}>
                        {r.name} · {r.id.slice(0, 6)}
                      </option>
                    ))}
                  </select>
                  <ChevronDown size={14} />
                </label>
              )}
              {run && (
                <>
                  <span>Day {run.tick} / 6</span>
                  <label className="pick">
                    <select
                      aria-label="Plan version"
                      value={data.m.version}
                      disabled={busy}
                      onChange={(e) => {
                        const v = Number(e.target.value);
                        selectVersion(run.id, v, run.version);
                      }}
                    >
                      {Array.from({ length: run.version }, (_, i) => (
                        <option key={i} value={i + 1}>
                          Version {i + 1}
                        </option>
                      ))}
                    </select>
                    <ChevronDown size={14} />
                  </label>
                  <span className="pill">
                    {historic ? "Historical" : run.status.toLowerCase()}
                  </span>
                </>
              )}
            </div>
          </div>
          <div className="controls">
            {nextCursor !== null && (
              <button disabled={busy} onClick={loadMoreRuns}>
                Load more runs
              </button>
            )}
            {run && (
              <>
                <button
                  className="icon"
                  title="Refresh current plan"
                  aria-label="Refresh"
                  disabled={busy}
                  onClick={() =>
                    action(async () => {
                      await refresh(run.id);
                      historicalVersion.current = undefined;
                    })
                  }
                >
                  <RefreshCw className={busy ? "spin" : ""} size={16} />
                </button>
                {canSimulate && !historic && run.status !== "COMPLETED" && (
                  <>
                    <button
                      disabled={busy}
                      onClick={() =>
                        control(run.status === "PAUSED" ? "start" : "pause")
                      }
                    >
                      {run.status === "PAUSED" ? (
                        <>
                          <Play size={15} />
                          Resume
                        </>
                      ) : (
                        <>
                          <Pause size={15} />
                          Pause
                        </>
                      )}
                    </button>
                    <button disabled={busy} onClick={() => control("step")}>
                      <FastForward size={16} />
                      Step
                    </button>
                  </>
                )}
              </>
            )}
            {canSimulate && (
              <button
                className="primary"
                disabled={busy}
                onClick={() => toggle(true)}
              >
                <CirclePlus size={17} />
                New run
              </button>
            )}
          </div>
        </div>
        {selected && (!online || offline) && (
          <p role="status">
            {offline
              ? "You are offline."
              : "Live connection interrupted. Reconnecting."}{" "}
            Showing the last received plan.
            <button
              onClick={() =>
                action(() => refresh(selected, historicalVersion.current))
              }
              disabled={busy || offline}
            >
              Refresh
            </button>
          </p>
        )}
        {busy && (
          <span role="status" className="sr-only">
            Command in progress
          </span>
        )}
        {notice && page === 4 && <p role="status">{notice}</p>}
        {error && (
          <div className="error" role="alert">
            {error}
            <button onClick={() => fail("")}>Dismiss</button>
          </div>
        )}
        {data && current ? (
          <>
            {page === 0 && (
              <Home
                data={data}
                events={events.filter((e) => e.version === data.m.version)}
                go={go}
              />
            )}
            {page === 1 && <Negotiations data={data} api={api} />}
            {page === 2 && <Network data={data} />}
            {page === 3 && (
              <Analytics
                data={data}
                benchmarkAllowed={canBenchmark}
                retry={() => retryBenchmark((n) => n + 1)}
              />
            )}
            {page === 4 && (
              <Lab data={data} events={events} busy={busy} apply={apply} />
            )}
          </>
        ) : (
          <div className="panel welcome">
            <Boxes size={42} />
            <h2>
              {busy ? "Loading simulation…" : "Start a controller simulation"}
            </h2>
            <p>
              Two suppliers, one factory, two carriers and two retailers
              negotiate a six-day delivery plan.
            </p>
            {canSimulate && (
              <button
                disabled={busy}
                className="primary"
                onClick={() => toggle(true)}
              >
                Configure a run
              </button>
            )}
          </div>
        )}
        {modal && (
          <NewRun
            busy={busy}
            close={() => toggle(false)}
            start={(body) =>
              action(async () => {
                historicalVersion.current = undefined;
                toggle(false);
                go(0);
                const s = await api<{ id: string }>("scenarios", body);
                const r = await api<Run>("runs", { scenario_id: s.id });
                await api("runs/" + r.id + "/start", {});
                await refresh(r.id);
              })
            }
          />
        )}
      </main>
    </>
  );
}
function App() {
  const [token, set] = useState("");
  const [checking, setChecking] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/v1/demo-access", { signal: controller.signal })
      .then((r) => r.ok ? r.json() : null)
      .then((data) => {
        if (data?.enabled) {
          const url = new URL(window.location.href);
          if (url.searchParams.has("operator")) {
            url.searchParams.delete("operator");
            window.history.replaceState(null, "", url);
          }
          set("nexus-public-demo");
        }
      })
      .catch(() => {})
      .finally(() => {
        if (!controller.signal.aborted) setChecking(false);
      });
    return () => controller.abort();
  }, []);
  if (checking) return <div className="login">Connecting to Nexus…</div>;
  return token ? (
    <Workspace token={token} logout={() => set("")} />
  ) : (
    <Login open={set} />
  );
}
createRoot(document.getElementById("root")!).render(<App />);
