import { useState, useEffect, useId } from "react";
import { ArrowUpRight, Route, X } from "lucide-react";
import { Data, ids, names, Shipment } from "./api";
const ink = ["#455b60", "#2c4249", "#192f39"],
  snow = ["#fafcfb", "#d9e3e3", "#a9bcc3"],
  orange = ["#ffb17d", "#fa692c", "#ce4619"],
  teal = ["#68cbbb", "#239d8e", "#0c685e"],
  blue = ["#9dc7db", "#628ca9", "#38617d"];
const p = (x: number, y: number, z: number) =>
  [0.87 * (x - y), 0.46 * (x + y) - z].join(",");
function box(
  x: number,
  y: number,
  z: number,
  w: number,
  d: number,
  h: number,
  c: string[],
) {
  const a = p(x, y, z + h),
    b = p(x + w, y, z + h),
    e = p(x + w, y + d, z + h),
    f = p(x, y + d, z + h),
    l = p(x, y + d, z),
    r = p(x + w, y, z),
    m = p(x + w, y + d, z);
  return (
    <g strokeLinejoin="round" strokeWidth=".45">
      <polygon points={[f, e, m, l].join(" ")} fill={c[1]} stroke={c[1]} />
      <polygon points={[b, e, m, r].join(" ")} fill={c[2]} stroke={c[2]} />
      <polygon points={[a, b, e, f].join(" ")} fill={c[0]} stroke={c[0]} />
    </g>
  );
}
const repeat = (n: number, f: (i: number) => React.ReactNode) =>
  Array.from({ length: n }, (_, i) => <g key={i}>{f(i)}</g>);
export function Building({ id }: { id: string }) {
  const mill = id === "M1",
    truck = id.startsWith("L"),
    shop = id.startsWith("R"),
    accent = mill || id.endsWith("1") ? orange : teal;
  return (
    <g transform={mill ? "scale(1.3)" : ""}>
      <ellipse cx="1" cy="7" rx="46" ry="17" fill="#214551" opacity=".09" />
      {truck ? (
        <g transform="translate(0 3)">
          {box(-29, -12, 3, 54, 24, 5, ink)}
          {box(-30, -13, 8, 38, 26, 24, snow)}
          {box(-30, 13, 10, 38, 0.6, 5, accent)}
          {box(10, -12, 8, 17, 24, 17, accent)}
          {box(12, -12.2, 16, 15, 24.5, 7, ink)}
          {box(24, -12, 8, 5, 24, 7, accent)}
          {box(29, -12, 6, 1, 24, 3, ink)}
          {box(29, 6, 10, 1, 4, 2, snow)}
          {[-22, -13, 18].map((i) => (
            <g key={i} transform={"translate(" + p(i, 13, 5) + ") skewY(27)"}>
              <ellipse rx="5" ry="6" fill="#1b3035" />
              <circle r="2.6" fill="#adbdc0" />
            </g>
          ))}
        </g>
      ) : (
        <>
          {box(-28, -22, -3, 56, 44, 4, snow)}
          {mill &&
            repeat(2, (i) => (
              <>
                {box(3 + i * 12, -17, 1, 7, 7, 49 + i * 9, ink)}
                {box(3 + i * 12, -17, 43 + i * 9, 7, 7, 4, orange)}
                {box(2 + i * 12, -18, 50 + i * 9, 9, 9, 2, snow)}
              </>
            ))}
          {box(-23, -17, 1, 46, 34, 24, snow)}
          {box(-24, -18, 25, 48, 36, 3, shop ? accent : ink)}
          {box(-22, -16, 28, 44, 32, 1, snow)}
          {shop ? (
            <>
              {box(-20, 17, 2, 40, 1, 16, blue)}
              {repeat(9, (i) =>
                box(-22 + 5 * i, 17, 17, 5, 6, 5, i % 2 ? snow : accent),
              )}
              {box(-5, 18, 1, 10, 1, 15, ink)}
              {box(-9, -6, 29, 18, 12, 4, snow)}
            </>
          ) : (
            <>
              {repeat(3, (i) => (
                <>
                  {box(-20 + 14 * i, 17, 1, 11, 1, 13, ink)}
                  {repeat(4, (j) =>
                    box(-19 + 14 * i, 18, 4 + j * 2, 9, 0.4, 0.6, blue),
                  )}
                </>
              ))}
              {box(-23, 17, 19, 46, 1, 4, accent)}
              {repeat(4, (i) => box(23, -14 + 8 * i, 14, 1, 6, 6, blue))}
              {repeat(4, (i) =>
                box(
                  -20 + i * 10,
                  -11,
                  29,
                  7,
                  mill ? 21 : 13,
                  1,
                  mill ? blue : snow,
                ),
              )}
              {box(-22, 20, 1, 6, 5, 5, orange)}
              {box(-14, 20, 1, 5, 5, 4, teal)}
            </>
          )}
        </>
      )}
    </g>
  );
}
const positions: Record<string, number[]> = {
  S1: [93, 89],
  S2: [93, 248],
  M1: [314, 169],
  L1: [548, 89],
  L2: [548, 248],
  R1: [785, 89],
  R2: [785, 248],
};
const edges = [
  ["S1", "M1"],
  ["S2", "M1"],
  ["M1", "L1"],
  ["M1", "L2"],
  ["L1", "R1"],
  ["L2", "R2"],
  ["L1", "R2"],
  ["L2", "R1"],
];
export function matches(s: Shipment, key: string) {
  return (
    [s.carrier, s.retailer, s.supplier, "M1"].includes(key) || key === "S2"
  );
}
export function Network({ data, expand }: { data: Data; expand?: () => void }) {
  const labelId = useId();
  const [mobile, resize] = useState(
    () => matchMedia("(max-width:600px)").matches,
  );
  useEffect(() => {
    const query = matchMedia("(max-width:600px)");
    const update = () => resize(query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  const pos: Record<string, number[]> = mobile
    ? {
        S1: [94, 60],
        S2: [296, 60],
        M1: [195, 244],
        L1: [94, 415],
        L2: [296, 415],
        R1: [94, 575],
        R2: [296, 575],
      }
    : positions;
  const [selected, select] = useState("");
  const { rows } = data;
  const active = rows.filter((s) => !selected || matches(s, selected));
  const total = (list: Shipment[]) => list.reduce((v, s) => v + s.qty, 0);
  function caption(id: string) {
    const list = rows.filter((s) => matches(s, id));
    if (id === "S1" || id === "S2")
      return (
        total(list.filter((s) => s.supplier === id)) * 2 +
        " chips" +
        (id === "S2" ? " + " + total(list) + " cases" : "")
      );
    return total(list) + " units";
  }
  return (
    <section className="panel network">
      <div className="paneltitle">
        <h2>Supply chain network</h2>
        <div className="legend">
          <i />
          Allocated
          <span />
          <i className="off" />
          Idle
        </div>
        {expand && (
          <button className="icon" onClick={expand} aria-label="Expand network">
            <ArrowUpRight size={18} />
          </button>
        )}
      </div>
      <div
        className="graph"
        role="region"
        aria-label="Network diagram"
        tabIndex={0}
      >
        <svg
          viewBox={mobile ? "0 0 390 660" : "0 0 880 340"}
          role="group"
          aria-label="Allocation routes by agent"
        >
          {edges.map(([a, b]) => {
            const [x, y] = pos[a],
              [u, v] = pos[b];
            const amount = total(
              active.filter((s) => matches(s, a) && matches(s, b)),
            );
            const start = y + (a === "M1" ? 83 : 70),
              end = v - (b === "M1" ? 81 : 49);
            const d = mobile
              ? "M" +
                x +
                " " +
                start +
                " C" +
                x +
                " " +
                (start + 24) +
                " " +
                u +
                " " +
                (end - 24) +
                " " +
                u +
                " " +
                end
              : "M" +
                (x + 44) +
                " " +
                (y - 7) +
                " C" +
                (x + 111) +
                " " +
                (y - 7) +
                " " +
                (u - 111) +
                " " +
                (v - 7) +
                " " +
                (u - 49) +
                " " +
                (v - 7);
            return (
              <g key={a + b}>
                <path
                  d={d}
                  fill="none"
                  stroke={amount ? "#1b9b82" : "#cbd4d2"}
                  strokeWidth={amount ? 2.5 : 1.6}
                  strokeDasharray={amount ? "" : "5 5"}
                />
                {!!amount && (
                  <>
                    <path
                      d={
                        mobile
                          ? "M" + (u - 5) + " " + (end - 7) + "l5 8 5 -8"
                          : "M" + (u - 56) + " " + (v - 12) + "l8 5 -8 5"
                      }
                      fill="#1b9b82"
                    />
                    <circle
                      r="4"
                      fill="#0b745f"
                      stroke="white"
                      strokeWidth="1.5"
                    >
                      <animateMotion
                        dur="3.6s"
                        repeatCount="indefinite"
                        path={d}
                      />
                    </circle>
                  </>
                )}
              </g>
            );
          })}
          {ids.map((id) => {
            const [x, y] = pos[id];
            const chosen = selected === id;
            const click = () => select(chosen ? "" : id);
            return (
              <g
                key={id}
                role="button"
                tabIndex={0}
                aria-labelledby={`${labelId}-name-${id} ${labelId}-caption-${id}`}
                aria-pressed={chosen}
                onClick={click}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    click();
                  }
                }}
                transform={"translate(" + x + " " + y + ")"}
                className="node"
                opacity={
                  active.some((s) => matches(s, id)) || chosen ? 1 : 0.52
                }
              >
                {chosen && (
                  <circle r="54" cy="-11" fill="#ffebd9" stroke="#f99b61" />
                )}
                <Building id={id} />
                <text
                  id={`${labelId}-name-${id}`}
                  y={id === "M1" ? 53 : 42}
                  textAnchor="middle"
                  fontSize="15"
                  fontWeight="680"
                  fill="#192d2e"
                >
                  {names[id]}
                </text>{" "}
                <text
                  id={`${labelId}-caption-${id}`}
                  y={id === "M1" ? 73 : 62}
                  textAnchor="middle"
                  fontSize="13"
                  fill="#506662"
                >
                  {caption(id)}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
      <div className="networkfoot">
        <Route size={16} />
        {selected ? (
          <>
            <b>
              {names[selected]} · {selected}
            </b>{" "}
            {active.length} shipment lots{" "}
            <button className="text" onClick={() => select("")}>
              Clear <X size={14} />
            </button>
          </>
        ) : (
          <>Select an agent to trace its routes</>
        )}
      </div>
      {!expand && <Routes rows={active} />}
      {!expand && !selected && data.bookings.length > 0 && (
        <div
          className="scroll"
          role="region"
          aria-label="Carrier commitments"
          tabIndex={0}
        >
          <table aria-label="Carrier commitments">
            <caption className="scheduleTitle">
              Carrier commitments · Version {data.m.version}
            </caption>
            <thead>
              <tr>
                <th>Carrier</th>
                <th>Agreement</th>
                <th>Dispatch</th>
                <th>Arrival</th>
                <th>Units</th>
              </tr>
            </thead>
            <tbody>
              {data.bookings.map((b) => (
                <tr key={b.agreement_id + ":" + b.dispatch_day}>
                  <td>{names[b.carrier]}</td>
                  <td title={b.agreement_id}>{b.agreement_id.slice(0, 8)}</td>
                  <td>Day {b.dispatch_day}</td>
                  <td>Day {b.arrive_day}</td>
                  <td>{b.quantity}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
export function Routes({ rows }: { rows: Shipment[] }) {
  return (
    <div
      className="scroll"
      role="region"
      aria-label="Shipment routes"
      tabIndex={0}
    >
      <table>
        <thead>
          <tr>
            {[
              "Chip source",
              "Carrier",
              "Retailer",
              "Units",
              "Dispatch",
              "Arrival",
              "Status",
            ].map((k) => (
              <th key={k}>{k}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((s, i) => (
            <tr key={i}>
              <td>{names[s.supplier]}</td>
              <td>{names[s.carrier]}</td>
              <td>{names[s.retailer]}</td>
              <td>{s.qty}</td>
              <td>Day {s.dispatch_day}</td>
              <td>Day {s.arrive_day}</td>
              <td>
                <span className="pill">{s.status.toLowerCase()}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p className="empty">No shipments on this route.</p>}
    </div>
  );
}
