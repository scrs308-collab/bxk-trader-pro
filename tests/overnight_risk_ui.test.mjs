import assert from "node:assert/strict";
import { updateDashboard } from "../static/market.js";
import { loadPositions } from "../static/position.js";

const marketSummary = {innerHTML: ""};
const positionMonitor = {innerHTML: ""};
globalThis.document = {
  getElementById(id) {
    if (id === "marketSummary") return marketSummary;
    if (id === "positionMonitor") return positionMonitor;
    return null;
  },
};

const renderGuard = (overnight_risk) => {
  updateDashboard({overnight_risk}, () => {});
  const html = marketSummary.innerHTML;
  const start = html.indexOf("Overnight Risk Guard");
  const end = html.indexOf('class="market-summary-outlook"', start);
  assert.ok(start >= 0 && end > start, "Overnight Guard rendered in Market Summary");
  return html.slice(start, end);
};

for (const [state, recommendation, label] of [
  ["GREEN", "HOLD", "Low Risk"],
  ["YELLOW", "WATCH", "Moderate Risk"],
  ["ORANGE", "REDUCE", "Moderate Risk"],
  ["RED", "EXIT_REVIEW", "High Risk"],
  ["CRITICAL", "EXIT_REVIEW", "High Risk"],
]) {
  const guard = renderGuard({
    available: true,
    observation_only: true,
    execution_authorized: false,
    state,
    recommendation,
  });
  assert.ok(guard.includes(`&#9679; ${label}`));
  assert.ok(!guard.includes(recommendation));
  assert.match(guard, /How overnight risk is measured/);
  assert.match(guard, /not personalized advice or a\s+trade instruction/);
  assert.match(guard, /EXECUTION DISABLED/);
}

const unavailable = renderGuard({available: false, state: "GREEN"});
assert.ok(unavailable.includes("&#9679; Not Available"));
assert.ok(!unavailable.includes("&#9679; Low Risk"));

const renderPosition = async (position) => {
  globalThis.fetch = async () => ({ok: true, json: async () => ({position})});
  await loadPositions();
  return positionMonitor.innerHTML;
};

const profit = await renderPosition({dte: 1, pnl_percent: 55});
assert.match(profit, /50% Profit Threshold Met/);
assert.doesNotMatch(profit, /CONSIDER EXIT|High Risk/i);

const loss = await renderPosition({dte: 1, pnl_percent: -100});
assert.match(loss, /Loss Threshold Reached/);
assert.doesNotMatch(loss, /REVIEW NOW/i);

const coach = await renderPosition({
  dte: 1, pnl_percent: -15,
  coach: {
    recommendation: "DEFEND NOW",
    risk_level: "HIGH",
    headline: "Short strike under pressure",
  },
});
assert.match(coach, /High Risk/);
assert.match(coach, /Short strike under pressure/);
assert.doesNotMatch(coach, /DEFEND NOW/i);
