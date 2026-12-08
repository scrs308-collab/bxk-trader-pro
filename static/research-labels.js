// Presentation only. These labels do not affect scoring or broker controls.
const strategyFitLabels = new Map([
  ["APPROVED", "HIGHER MODEL FIT"],
  ["CAUTION", "MODERATE MODEL FIT"],
  ["DENIED", "LOWER MODEL FIT"],
]);

const marketStateLabels = new Map([
  ["TRADE", "MODEL CRITERIA MET"],
  ["TRADE ALLOWED", "MODEL CRITERIA MET"],
  ["ENTER TRADE", "MODEL CRITERIA MET"],
  ["TRADE SMALL", "CONDITIONAL MODEL FIT"],
  ["CAUTION", "CONDITIONAL MODEL FIT"],
  ["NO TRADE", "MODEL CRITERIA NOT MET"],
  ["WAIT", "MODEL CRITERIA NOT MET"],
]);

export function strategyFitLabel(state) {
  return strategyFitLabels.get(String(state ?? "").toUpperCase()) ||
    "MODEL FIT UNAVAILABLE";
}

export function marketStateLabel(state) {
  return marketStateLabels.get(String(state ?? "").toUpperCase()) ||
    "RESEARCH STATUS UNAVAILABLE";
}
