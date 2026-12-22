import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "vite";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

test("timeline renders event descriptions safely and handles empty events", async () => {
  const server = await createServer({
    configFile: false,
    optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true },
    appType: "custom",
  });
  try {
    const { Timeline, describe } = await server.ssrLoadModule("/src/Views.tsx");
    const event = {
      seq: 3,
      version: 2,
      cause_seq: 1,
      type: "run.stepped",
      payload: { tick: 4 },
    };
    assert.equal(describe(event), "Simulation advanced to day 4");
    const markup = renderToStaticMarkup(
      createElement(Timeline, { events: [event], chain: true }),
    );
    assert.match(markup, /From #1/);
    assert.match(markup, /Simulation advanced to day 4/);
    const empty = renderToStaticMarkup(createElement(Timeline, { events: [] }));
    assert.match(empty, /Waiting for events/);
    const unsafe = {
      ...event,
      type: "bundle.committed",
      payload: { order: "<script>", quantity: 2 },
    };
    const escaped = renderToStaticMarkup(
      createElement(Timeline, { events: [unsafe] }),
    );
    assert.match(escaped, /&lt;script&gt;/);
    assert.doesNotMatch(escaped, /<script>/);
    const batch = {
      ...event,
      type: "disruption.received",
      payload: {
        type: "BATCH",
        changes: [
          {
            type: "SUPPLY_CUT",
            target: { agent: "S1", product: "CHIP" },
            new_value: 60,
          },
          { type: "DEMAND", target: { agent: "R2" }, new_value: 30 },
        ],
      },
    };
    const combined = renderToStaticMarkup(
      createElement(Timeline, { events: [batch], chain: true }),
    );
    assert.match(combined, /Combined disruption · 2 changes/);
    assert.match(combined, /S1 CHIP/);
    assert.match(combined, /R2/);
  } finally {
    await server.close();
  }
});
