import {
  el,
  setText,
  safeNumber,
} from "./utils.js";

export function updateCoach(data) {
  const bestTrade =
    data.best_trade ?? {};

  const score = safeNumber(
    data.score ??
      data.trade_score ??
      bestTrade.trade_score,
    0,
  );

  const pop = safeNumber(
    data.pop ??
      bestTrade.pop,
    0,
  );

  const credit = safeNumber(
    data.credit ??
      data.target_credit ??
      bestTrade.credit ??
      bestTrade.target_credit,
    0,
  );

  const riskReward = safeNumber(
    data.risk_reward ??
      bestTrade.risk_reward,
    0,
  );

  const recommendationState = String(
    data.recommendation ?? "",
  ).toUpperCase();

  const tradeState = String(
    data.trade ?? "",
  ).toUpperCase();

  let coachCommand = "MODEL CRITERIA NOT MET";
  let coachExplanation =
    "Current conditions do not meet the model’s criteria.";
  let coachSize = "0 lots";
  let coachCredit = "--";
  const coachTakeProfit = "50%";
  const coachStop = "2× credit";
  let coachReasonClass = "warning";

  const coachReasonItems = [];

  if (
    recommendationState.includes("TRADE SMALL") ||
    tradeState.includes("SMALL")
  ) {
    coachCommand = "CONDITIONAL MODEL FIT";
    coachExplanation =
      "Some market conditions limit the model fit.";
    coachSize = "1 lot";
    coachReasonClass = "warning";
  } else if (
    recommendationState.includes("TRADE ALLOWED") ||
    recommendationState.includes("ENTER TRADE") ||
    (
      tradeState.includes("TRADE") &&
      !tradeState.includes("NO")
    )
  ) {
    coachCommand = "MODEL CRITERIA MET";
    coachExplanation =
      "The setup meets the current BXK model criteria.";

    coachSize =
      score >= 90
        ? "3 lots"
        : score >= 80
          ? "2 lots"
          : "1 lot";

    coachReasonClass = "neutral";
  }

  if (
    recommendationState.includes("NO TRADE") ||
    recommendationState.includes("WAIT") ||
    tradeState.includes("NO TRADE") ||
    tradeState.includes("WAIT")
  ) {
    coachCommand = "MODEL CRITERIA NOT MET";
    coachExplanation =
      "The setup does not meet the current BXK model criteria.";
    coachSize = "0 lots";
    coachReasonClass = "danger";
  }

  if (
    recommendationState.includes("MANAGE") ||
    recommendationState.includes("CLOSE")
  ) {
    coachCommand = "OPEN-POSITION RESEARCH";
    coachExplanation =
      "The model is displaying research about an open position.";
    coachSize = "Open trade";
    coachReasonClass = "warning";
  }

  if (credit > 0) {
    coachCredit = `$${credit.toFixed(2)}`;
  }

  if (score >= 90) {
    coachReasonItems.push(
      `Market score is strong at ${Math.round(score)}.`,
    );
  } else if (score > 0) {
    coachReasonItems.push(
      `Market score is ${Math.round(score)} under the BXK scoring model.`,
    );
  }

  if (pop >= 80) {
    coachReasonItems.push(
      `Probability of profit is ${pop.toFixed(1)}%.`,
    );
  } else if (pop > 0) {
    coachReasonItems.push(
      `Probability of profit is below target at ${pop.toFixed(1)}%.`,
    );
  }

  if (riskReward >= 4) {
    coachReasonItems.push(
      `Risk/reward meets the minimum standard at ${riskReward.toFixed(1)}:1.`,
    );
  } else if (riskReward > 0) {
    coachReasonItems.push(
      `Risk/reward is below the BXK minimum at ${riskReward.toFixed(1)}:1.`,
    );
  }

  setText("coachCommand", coachCommand);
  setText("coachExplanation", coachExplanation);
  setText("coachSize", coachSize);
  setText("coachCredit", coachCredit);
  setText("coachTakeProfit", coachTakeProfit);
  setText("coachStop", coachStop);

  const coachReasons = el("coachReasons");

  if (!coachReasons) {
    return;
  }

  coachReasons.innerHTML =
    coachReasonItems.length > 0
      ? coachReasonItems
          .map(
            (reason) => `
              <div class="coach-reason ${coachReasonClass}">
                ${reason}
              </div>
            `,
          )
          .join("")
      : `
          <div class="coach-reason neutral">
            Waiting for complete trade-quality data...
          </div>
        `;
}
