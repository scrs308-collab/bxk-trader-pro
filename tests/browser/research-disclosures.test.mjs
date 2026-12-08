// Run with: node --test tests/browser/research-disclosures.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { updateDashboard } from "../../static/market.js";

const ids = [
  "coachCommand", "coachExplanation", "coachSize", "marketSummary",
  "strategyPlaybook", "thermoMessage", "thermoStatus", "tradeState",
];

test("rendered research uses neutral market and strategy labels without changing scores", () => {
  const elements = new Map(ids.map((id) => [id, {
    classList: { add() {} },
    innerHTML: "",
    textContent: "",
  }]));
  globalThis.document = { getElementById: (id) => elements.get(id) ?? null };
  try {
    updateDashboard({
      market_status: "LIVE",
      market_permission: "TRADE",
      final_decision: "ENTER TRADE",
      recommendation: "ENTER TRADE",
      trade: "TRADE",
      score: 90,
      strategies: [
        { name: "Iron Condor", status: "APPROVED", score: 100 },
        { name: "Butterfly", status: "CAUTION", score: 70 },
        { name: "Bear Call Credit Spread", status: "DENIED", score: 45 },
      ],
    }, () => {});

    assert.equal(elements.get("thermoStatus").textContent, "MODEL CRITERIA MET");
    assert.equal(elements.get("coachCommand").textContent, "MODEL CRITERIA MET");
    assert.equal(elements.get("tradeState").textContent, "MODEL CRITERIA MET");
    assert.equal(elements.get("coachSize").textContent, "3 lots");
    assert.match(elements.get("marketSummary").innerHTML, /Current Market Assessment/);

    const strategyCards = elements.get("strategyPlaybook").innerHTML;
    for (const [label, score] of [["HIGHER", 100], ["MODERATE", 70], ["LOWER", 45]]) {
      assert.match(strategyCards, new RegExp(label + " MODEL FIT"));
      assert.match(strategyCards, new RegExp(score + " / 100"));
    }
    assert.doesNotMatch(strategyCards, />\s*(APPROVED|DENIED)\s*</);
  } finally {
    delete globalThis.document;
  }
});

test("both dashboard entry pages explain methodology next to the outputs", () => {
  for (const filename of ["index.html", "production-dashboard.html"]) {
    const page = readFileSync(new URL("../../static/" + filename, import.meta.url), "utf8");
    assert.match(page, /id="strategyResearchMethodology"/);
    assert.match(page, /id="marketReadinessMethodology"/);
    assert.match(page, /same market inputs and research parameters/);
    assert.match(page, /Model Lots \(Illustrative\)/);
    assert.match(page, /href="\/terms#research-and-brokerage"/);
  }
});

test("product and terms distinguish how the broker executes an authorized order", () => {
  const product = readFileSync(new URL("../../static/product.html", import.meta.url), "utf8");
  const terms = readFileSync(new URL("../../static/terms.html", import.meta.url), "utf8");
  assert.match(product, /transmit your authorized instructions to your connected broker/);
  assert.match(product, /does not provide personalized investment advice/);
  assert.match(terms, /id="research-and-brokerage"/);
  assert.match(terms, /separately review and authorize each order/);
  assert.match(terms, /transmit user-authorized order instructions/);
  assert.match(terms, /broker, not BXK Trader Pro, executes orders/);
  assert.match(terms, /does not act as a broker-dealer, commodity trading advisor,\s+or commodity pool operator/);
});
