export type Run = {
  id: string;
  name: string;
  status: string;
  version: number;
  tick: number;
  seed: number;
  seq: number;
};
export type MapNum = Record<string, number>;
export type Metrics = {
  version: number;
  filled: number;
  demand: number;
  resource_cost: number;
  priority_units: number;
  fulfilment: number;
  delay: number;
  average_delay: number;
  max_delay: number;
  fairness: number | null;
  floor_shortfall: number;
  requested: MapNum;
  allocations: MapNum;
  costs: MapNum;
};
export type Stats = Metrics & {
  messages: number;
  threads: number;
  failed: number;
  agreements: number;
  offers: number;
  rejections: number;
  fallback_rate: number;
  termination_counts?: Record<string, number> | null;
  round_limit_rate?: number | null;
  fallbacks: Record<string, string[]>;
  churn: number;
  margin: number;
  spend: number;
};
export type Shipment = {
  retailer: string;
  carrier: string;
  supplier: string;
  qty: number;
  arrive_day: number;
  dispatch_day: number;
  status: string;
};
export type Dispatch = {
  dispatch_day: number;
  arrive_day: number;
  quantity: number;
};
export type Booking = Dispatch & { carrier: string; agreement_id: string };
export type Thread = {
  agreement_status?: string | null;
  current_agreement_status?: string | null;
  plan_status?: string | null;
  schedule: Dispatch[] | null;
  schedule_reconstructed: boolean;
  id: string;
  code: string;
  buyer: string;
  seller: string;
  status: string;
  quantity: number | null;
  unit_price: number | null;
  day: number;
};
export type Message = {
  seq: number;
  sender: string;
  recipient: string;
  type: string;
  reason_code?: string | null;
  decision?: { source: "LEGACY_UNKNOWN" } | {
    source: "GEMINI" | "MOCK" | "POLICY";
    provider: string;
    model: string;
    prompt_version: string;
    round: number;
    explanation: string;
    validation: string;
    fallback: boolean;
    attempts: number;
    created_at: string;
    context: { explanation_source?: string };
  } | null;
  terms: null | {
    quantity: number;
    unit_price: number;
    day: number;
    schedule?: Dispatch[];
  };
};
export type Log = {
  seq: number;
  type: string;
  version: number;
  cause_seq: number | null;
  payload: {
    subject?: string;
    buyer?: string;
    seller?: string;
    type?: string;
    order?: string;
    quantity?: number;
    id?: string;
    filled?: number;
    tick?: number;
    target?: { agent: string; product?: string };
    changes?: {
      type: string;
      target: { agent: string; product?: string };
      new_value?: number;
    }[];
    rungs?: string[];
    sender?: string;
    recipient?: string;
    terms?: Message["terms"];
  };
};
export type Data = {
  run: Run;
  m: Stats;
  prior?: Stats;
  base?: Metrics;
  constrained?: Metrics;
  benchmarkError?: string;
  benchmarkLoading?: boolean;
  execution?: Record<
    string,
    {
      requested: number;
      allocated: number;
      dispatched: number;
      delivered: number;
      credited: number;
      excess: number;
      unfilled: number;
      unallocated: number;
    }
  >;
  rows: Shipment[];
  bookings: Booking[];
  threads: Thread[];
};
export const cash = (n: number) =>
  (n / 100).toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
export const pct = (n: number) => Number((100 * n).toFixed(1)) + "%";
export const ids = ["S1", "S2", "M1", "L1", "L2", "R1", "R2"];
export const names: Record<string, string> = {
  S1: "Supplier 1",
  S2: "Supplier 2",
  M1: "Factory",
  L1: "Road",
  L2: "Express",
  R1: "Retailer 1",
  R2: "Retailer 2",
};
export function client(token: string) {
  return async function api<T>(
    path: string,
    body?: unknown,
    key?: string,
  ): Promise<T> {
    const requestKey =
      body === undefined ? undefined : (key ?? crypto.randomUUID());
    const request = () =>
      fetch("/api/v1/" + path, {
        method: body === undefined ? "GET" : "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: "Bearer " + token,
          ...(requestKey ? { "Idempotency-Key": requestKey } : {}),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
        // Live negotiations can require many sequential provider calls.
        signal: AbortSignal.timeout(body === undefined ? 25000 : 600000),
      });
    let res: Response;
    try {
      res = await request();
    } catch (error) {
      if (body === undefined || !navigator.onLine) throw error;
      try {
        res = await request();
      } catch {
        const scope = path
          .split("?")[0]
          .replace(/\/disruptions\/batch$/, "/disruptions");
        const receipt = await fetch(
          "/api/v1/commands/" +
            requestKey +
            "?scope=" +
            encodeURIComponent(scope),
          {
            headers: { Authorization: "Bearer " + token },
            signal: AbortSignal.timeout(5000),
          },
        );
        if (receipt.ok) return receipt.json();
        throw new Error(
          "Command outcome is unknown. Refresh the run before retrying.",
        );
      }
    }
    if (!res.ok)
      throw new Error(
        res.status === 401
          ? "Check your operator token."
          : (await res.json().catch(() => null))?.message ||
              "Could not reach the simulation.",
      );
    return res.json();
  };
}
export type Api = ReturnType<typeof client>;
export async function load(api: Api, id: string, v?: number): Promise<Data> {
  const snapshot = await api<{
    run: Run;
    metrics: Stats;
    previous?: Stats | null;
    allocations: { shipments: Shipment[]; transport_schedule: Booking[] };
    threads: Thread[];
    execution?: Data["execution"] | null;
  }>("runs/" + id + "/dashboard" + (v === undefined ? "" : "?version=" + v));
  return {
    run: snapshot.run,
    m: snapshot.metrics,
    prior: snapshot.previous ?? undefined,
    rows: snapshot.allocations.shipments,
    bookings: snapshot.allocations.transport_schedule,
    threads: snapshot.threads,
    execution: snapshot.execution ?? undefined,
  };
}

export function benchmark(api: Api, id: string, version: number) {
  return api<{ result: Metrics; constrained: Metrics }>(
    "runs/" + id + "/baseline?version=" + version,
    {},
  );
}
