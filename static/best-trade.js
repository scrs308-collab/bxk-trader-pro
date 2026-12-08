import { marketStateLabel, strategyFitLabel } from "./research-labels.js";
import { brokerOrderLifecycle } from "./order-status.js?v=1";
import { hasTradingAccess } from "./access-control.js?v=4";
import { BEST_TRADE_URL } from "./config.js";
import {
  el,
  safeNumber,
  formatMoney,
  formatNumber,
} from "./utils.js";

function quoteTimeLabel(value) {
  if (!value) {
    return "Unavailable";
  }

  const parsed = new Date(value);

  if (Number.isNaN(parsed.getTime())) {
    return "Unavailable";
  }

  return parsed.toLocaleTimeString();
}

function quoteAgeLabel(value) {
  if (value == null || value === "") {
    return "Unavailable";
  }

  const age = Number(value);

  if (!Number.isFinite(age) || age < 0) {
    return "Unavailable";
  }

  return `${formatNumber(age, 1)}s`;
}

let tradeLoadSequence = 0;
function normalizedStrategy(value) {
  return String(value || "").trim().toLowerCase().replace(/^spx /, "").replace(/[ -]/g, "_");
}
function assertReviewIdentity(trade, preview) {
  const order = preview?.order;
  if (!order || normalizedStrategy(order.strategy) !== normalizedStrategy(trade.strategy)) {
    throw new Error("Review strategy differs from the selected trade. No order was submitted.");
  }
  const selected = trade.legs || [];
  const reviewed = order.legs || [];
  if (selected.length && (reviewed.length !== selected.length ||
      reviewed.some((leg, i) => leg.symbol !== selected[i].symbol ||
        Number(leg.strike) !== Number(selected[i].strike) ||
        leg.action !== selected[i].action || leg.option_type !== selected[i].option_type))) {
    throw new Error("Review contracts differ from the selected trade. No order was submitted.");
  }
}

export async function loadBestTrade(
  overrides = {},
) {
  const requestSequence = ++tradeLoadSequence;
  const card = el("bestTradeCard");

  if (!card) {
    return;
  }

  try {
    const strategySelector =
  el("strategySelector");

const dteSelector =
  el("dteSelector");

const wingWidthSelector =
  el("wingWidthSelector");

const contractsSelector =
  el("contractsSelector");

const selectedStrategy =
  overrides.strategy ??
  strategySelector?.value ??
  "auto";

const selectedDte =
  overrides.dte ??
  dteSelector?.value ??
  "1";

const selectedWingWidth =
  overrides.wingWidth ??
  wingWidthSelector?.value ??
  "25";

const selectedContracts =
  overrides.contracts ??
  contractsSelector?.value ??
  "1";

const supportsPopTarget = ["auto", "iron_condor"].includes(selectedStrategy);
const selectedTargetPop = supportsPopTarget
  ? (overrides.targetPop ?? el("popTargetSelector")?.value ?? "")
  : "";

const params = new URLSearchParams({
  strategy: selectedStrategy,
  dte: selectedDte,
  wing_width: selectedWingWidth,
  contracts: selectedContracts,
  _: Date.now().toString(),
});
if (selectedTargetPop) {
  params.set("target_pop", selectedTargetPop);
}

const response = await fetch(
  `${BEST_TRADE_URL}?${params.toString()}`,
  {
    cache: "no-store",
  },
);
    if (!response.ok) {
      throw new Error(
        `Best-trade API error ${response.status}`,
      );
    }

    const data = await response.json();
    if (requestSequence !== tradeLoadSequence) return;
    const trade = data.best_trade;
      
    if (!trade) {
    document.body.dataset.bxkTradeCandidate = "none";

    document.dispatchEvent(
      new CustomEvent("bxk:trade-candidate", {
        detail: { status: "none" },
      }),
    );

  card.innerHTML = `
    <div class="hero-header">
      <div>
        <div class="eyebrow">
          Today's Setup
        </div>

        <h1>Stand Aside</h1>

        <div class="subline">
          No approved setup is currently available.
        </div>
      </div>

      <div class="hero-badge no-trade">
        NO TRADE
      </div>
    </div>

    <div class="no-trade-message">
      ${
        data.reason ||
        data.message ||
        "The trade engine did not return an approved setup."
      }
    </div>
  `;

  return;
}
          
          

    document.body.dataset.bxkTradeCandidate = "ready";

    document.dispatchEvent(
      new CustomEvent("bxk:trade-candidate", {
        detail: {
          status: "ready",
          trade,
        },
      }),
    );

    const recommendation = String(
      trade.final_decision ||
      trade.market_regime ||
      "NO TRADE",
    )
      .trim()
      .toUpperCase();

    const manualPreviewReady = trade.manual_selection === true && trade.structure_validated === true;
    const tradeApproved = manualPreviewReady ||
      recommendation === "ENTER TRADE" ||
      recommendation === "TRADE" ||
      recommendation === "TRADE SMALL";

        const missionScore = Math.max(
      0,
      Math.min(
        100,
        safeNumber(
          trade.structure_analysis?.score ??
          trade.trade_quality_score ??
          trade.trade_score ??
          trade.score ??
          data.score,
          0,
        ),
      ),
    );

    const missionConfidence = String(
      trade.structure_analysis?.confidence ??
      trade.confidence ??
      trade.rating ??
      trade.quality_label ??
      trade.grade ??
      data.confidence ??
     "--",
  ).toUpperCase();
    

    const executionStatus = String(
      data.execution?.status ??
      trade.execution?.status ??
      (
        tradeApproved
          ? "READY"
          : "NOT READY"
      ),
    ).toUpperCase();

    const quoteAgeSeconds = Number(
      trade.quote_age_seconds,
    );

    const quoteFresh =
      trade.quote_is_fresh === true ||
      (
        trade.quote_is_fresh == null &&
        Boolean(trade.quote_timestamp) &&
        Number.isFinite(quoteAgeSeconds) &&
        quoteAgeSeconds >= 0 &&
        quoteAgeSeconds <= 60
      );

    const executionReady =
      quoteFresh &&
      (
        data.execution?.ready === true ||
        trade.execution?.ready === true ||
        executionStatus === "READY"
      );

    const tradeExecutable =
      tradeApproved && executionReady;

    const refreshOnly =
      tradeApproved && !executionReady;

    const badgeClass =
      tradeExecutable ? "enter" : "no-trade";

    const badgeText =
      !executionReady
        ? "WAIT FOR FRESH QUOTE"
        : manualPreviewReady
          ? `MANUAL PREVIEW · ${strategyFitLabel(trade.playbook_status || "CAUTION")}`
          : tradeApproved
            ? marketStateLabel(recommendation)
            : "MODEL CRITERIA NOT MET";

    const missionStatusClass =
      tradeExecutable
        ? recommendation === "TRADE SMALL"
          ? "caution"
          : "ready"
        : "stand-down";

    const executionClass =
      executionReady
        ? "ready"
        : "blocked";
    
    const strategyName =
      trade.strategy || "Trade Candidate";

    const spxPrice = safeNumber(
      trade.spx_price,
      0,
    );

    const expectedMove = safeNumber(
      trade.expected_move,
      0,
    );

    const dte =
      trade.dte != null
        ? trade.dte
        : "--";

    const expiration =
      trade.expiration ||
      trade.expiration_date ||
      trade.expires_at ||
      null;

    const expirationText = expiration
      ? new Date(
          `${expiration}T12:00:00`
        ).toLocaleDateString(
          "en-US",
          {
            month: "short",
            day: "numeric",
            year: "numeric",
          },
        )
      : dte === 0
        ? "Today"
        : "--";

    const credit = safeNumber(
      trade.debit ??
      trade.credit ??
      trade.net_credit ??
      trade.opening_credit ??
      trade.premium,
      0,
    );

    const pop = safeNumber(
      trade.pop,
      0,
    );

    const contracts = safeNumber(
  trade.quantity ??
  trade.contracts ??
  data.requested_contracts ??
  selectedContracts,
  1,
);

const maxRisk = safeNumber(
  trade.max_risk ??
  trade.max_loss,
  0,
);

const buyingPowerFromApi = safeNumber(
  trade.buying_power_effect ??
  trade.buying_power ??
  trade.capital_required,
  0,
);

const buyingPower =
  buyingPowerFromApi > 0
    ? buyingPowerFromApi
    : maxRisk;
    
  
    
    const updatedValue =
      trade.timestamp ||
      trade.updated_at ||
      data.timestamp ||
      new Date().toISOString();

    const updatedTime = new Date(
      updatedValue,
    ).toLocaleTimeString(
      "en-US",
      {
        hour: "numeric",
        minute: "2-digit",
        second: "2-digit",
      },
    );

    let legsHtml = "";

    if (Array.isArray(trade.legs)) {
      legsHtml = trade.legs.map(leg => `<div class="setup-leg"><span>${leg.action} ${leg.quantity || 1} ${leg.option_type}</span><strong>${leg.strike}</strong></div>`).join("");
    } else if (
      strategyName === "Bull Put Credit Spread"
)
     {
      legsHtml = `
        <div class="setup-leg">
          <span>SELL PUT</span>
          <strong>
            ${trade.sell_put ?? "--"}
          </strong>
        </div>

        <div class="setup-leg">
          <span>BUY PUT</span>
          <strong>
            ${trade.buy_put ?? "--"}
          </strong>
        </div>
      `;
    } else if (
      strategyName === "Bear Call Credit Spread"
    ) {
      legsHtml = `
        <div class="setup-leg">
          <span>SELL CALL</span>
          <strong>
            ${trade.sell_call ?? "--"}
          </strong>
        </div>

        <div class="setup-leg">
          <span>BUY CALL</span>
          <strong>
            ${trade.buy_call ?? "--"}
          </strong>
        </div>
      `;
    } else {
      legsHtml = `
        <div class="setup-leg">
          <span>SELL CALL</span>
          <strong>
            ${trade.sell_call ?? "--"}
          </strong>
        </div>

        <div class="setup-leg">
          <span>BUY CALL</span>
          <strong>
            ${trade.buy_call ?? "--"}
          </strong>
        </div>

        <div class="setup-leg">
          <span>SELL PUT</span>
          <strong>
            ${trade.sell_put ?? "--"}
          </strong>
        </div>

        <div class="setup-leg">
          <span>BUY PUT</span>
          <strong>
            ${trade.buy_put ?? "--"}
          </strong>
        </div>
      `;
    }

    card.innerHTML = `
    <div class="mission-control">
  <div class="mission-control-heading">
    <div>
      <div class="eyebrow">
        BXK Mission Control
      </div>

      <h1>${strategyName}</h1>

      <div class="subline">
        ${contracts} Contract${
          contracts === 1 ? "" : "s"
        } · ${selectedWingWidth}-Point Wings
      </div>
    </div>

    <div class="mission-status ${missionStatusClass}">
      <span>Mission Status</span>

      <strong>
        ${badgeText}
      </strong>
    </div>
  </div>

  <div class="mission-control-grid">
    <div class="mission-control-item primary">
      <span>Primary Strategy</span>

      <strong>
        ${strategyName}
      </strong>
    </div>

    <div class="mission-control-item">
      <span>Mission Score</span>

      <strong>
        ${Math.round(missionScore)}
      </strong>
    </div>

    <div class="mission-control-item">
      <span>Confidence</span>

      <strong>
        ${missionConfidence}
      </strong>
    </div>

    <div class="mission-control-item ${executionClass}">
      <span>Execution</span>

      <strong>
        ${executionStatus}
      </strong>
    </div>
  </div>
</div>
     

      <div class="setup-market-row">
        <div class="setup-market-item">
          <span>SPX</span>
          <strong>
            ${formatNumber(spxPrice, 2)}
          </strong>
        </div>

        <div class="setup-market-item">
          <span>Expiration</span>
          <strong>
            ${expirationText}
          </strong>
        </div>

        <div class="setup-market-item">
          <span>DTE</span>
          <strong>
            ${dte}
          </strong>
        </div>

        <div class="setup-market-item">
          <span>Expected Move</span>
          <strong>
            ±${formatNumber(
              expectedMove,
              2,
            )}
          </strong>
        </div>
      </div>

      <div class="setup-legs-grid">
        ${legsHtml}
      </div>
      <div class="setup-market-item"><strong>Strategy Playbook: ${trade.playbook_status || "See Strategies"}</strong></div>
      ${trade.structure_analysis ? `<div class="setup-market-item">Live structure fit: ${trade.structure_analysis.status} · ${trade.structure_analysis.score}/100<br>${trade.structure_analysis.factors.map(factor => factor.label + ": " + factor.points).join(" · ")}</div>` : ""}
      ${trade.pop_reason ? `<div class="setup-market-item">POP: ${trade.pop_reason}</div>` : ""}
      ${trade.breakevens ? `<div class="setup-market-item">${trade.risk_classification} · Width ${trade.width} · Max profit ${formatMoney(trade.max_profit)} · Breakevens ${trade.breakevens.join(" / ")}<br>Midpoint ${formatMoney(trade.midpoint, 2)} · Quote ${quoteTimeLabel(trade.quote_timestamp)} · Age ${quoteAgeLabel(trade.quote_age_seconds)}${!executionReady ? `<br>${trade.execution?.reason || "Fresh option quotes are required before execution."}` : ""}</div>` : ""}

      <div class="setup-divider"></div>

      <div class="setup-metrics">
        <div class="setup-metric">
          <span>${trade.price_effect === "Debit" ? "Debit" : "Credit"}</span>
          <strong>
            ${formatMoney(credit, 2)}
          </strong>
        </div>

        <div class="setup-metric">
          <span>${trade.manual_selection ? "Probability of profit" : `Condor POP${selectedTargetPop ? ` (target ${selectedTargetPop}%)` : ""}`}</span>
          <strong>
            ${
              pop > 0
                ? `${formatNumber(pop, 1)}%`
                : "--"
            }
          </strong>
        </div>
        ${trade.short_put_delta != null && trade.short_call_delta != null ? `
          <div class="setup-metric">
            <span>Short put / call OTM estimate</span>
            <strong>${formatNumber((1 - Math.abs(Number(trade.short_put_delta))) * 100, 1)}% / ${formatNumber((1 - Math.abs(Number(trade.short_call_delta))) * 100, 1)}%</strong>
          </div>
        ` : ""}

        <div class="setup-metric">
          <span>Max Risk</span>
          <strong>
            ${
              maxRisk > 0
                ? formatMoney(maxRisk, 0)
                : "--"
            }
          </strong>
        </div>

        <div class="setup-metric">
          <span>Max profit / max risk</span>
          <strong>${credit > 0 && maxRisk > 0
            ? `${formatNumber(safeNumber(trade.max_profit, trade.debit != null ? 0 : credit * 100) / maxRisk * 100, 1)}%`
            : "--"}</strong>
        </div>

        <div class="setup-metric">
          <span>Contracts</span>
          <strong>
            ${contracts}
          </strong>
        </div>

        <div class="setup-metric">
          <span>Buying Power</span>
          <strong>
            ${
              buyingPower > 0
                ? formatMoney(
                    buyingPower,
                    0,
                  )
                : "--"
            }
          </strong>
        </div>
      </div>

      <button
        id="enterTradeButton"
        class="enter-trade-button ${
          tradeExecutable
            ? "ready"
            : refreshOnly
              ? "refresh"
              : "disabled"
        }"
        type="button"
        ${
          tradeExecutable || refreshOnly
            ? ""
            : "disabled"
        }
        data-trade-approved="${
          tradeExecutable
        }"
      >
        ${
          tradeExecutable
            ? (manualPreviewReady ? "REVIEW MANUAL TRADE" : "REVIEW TRADE DETAILS")
            : executionReady
              ? "NO TRADE"
              : "REFRESH FOR LIVE QUOTE"
        }
      </button>

      <div class="setup-updated">
        Last Updated: ${updatedTime}
      </div>
    `;

        const enterTradeButton = el(
      "enterTradeButton",
    );

    if (
      enterTradeButton &&
      refreshOnly
    ) {
      enterTradeButton.addEventListener(
        "click",
        async () => {
          enterTradeButton.disabled = true;
          enterTradeButton.textContent =
            "REFRESHING LIVE QUOTE...";

          await loadBestTrade({
            strategy: selectedStrategy,
            dte: selectedDte,
            wingWidth: selectedWingWidth,
            contracts: selectedContracts,
            targetPop: selectedTargetPop,
          });
        },
      );
    }

    if (
      enterTradeButton &&
      tradeExecutable
    ) {
      enterTradeButton.addEventListener(
        "click",
        async () => {
          const originalText =
            enterTradeButton.textContent;

          enterTradeButton.disabled = true;
          enterTradeButton.textContent =
            "BUILDING ORDER...";

          try {
            const previewParams =
              new URLSearchParams({
                strategy: normalizedStrategy(trade.strategy),
                dte: selectedDte,
                wing_width:
                  selectedWingWidth,
                contracts:
                  selectedContracts,
              });
            if (selectedTargetPop) {
              previewParams.set("target_pop", selectedTargetPop);
            }

            if (trade.manual_selection) {
              previewParams.set("selected_strikes", JSON.stringify(trade.legs.map(leg => leg.strike)));
              previewParams.set("selected_expiration", trade.expiration);
            }
            const previewResponse =
              await fetch(
                `/api/order-preview?${previewParams.toString()}`,
                {
                  cache: "no-store",
                },
              );

            const preview = await previewResponse.json();
            if (!previewResponse.ok) {
              throw new Error(
                preview.detail || `Order preview error ${previewResponse.status}`,
              );
            }

            assertReviewIdentity(trade, preview);
            if (trade.manual_selection) {
              const reviewed = preview.order?.legs || [];
              const sameLegs = reviewed.length === trade.legs.length && reviewed.every((leg, i) =>
                leg.symbol === trade.legs[i].symbol &&
                Number(leg.strike) === Number(trade.legs[i].strike) &&
                leg.action === trade.legs[i].action &&
                leg.option_type === trade.legs[i].option_type);
              if (!sameLegs || preview.order.expiration !== trade.expiration) {
                throw new Error("Review contracts differ from your selection. Rebuild the trade; no order was submitted.");
              }
            }
            renderOrderPreview({
              preview,
              missionScore: preview.trade?.structure_analysis?.score ?? preview.trade?.trade_quality_score ?? missionScore,
              missionConfidence: preview.trade?.structure_analysis?.confidence ?? preview.trade?.confidence ?? missionConfidence,
              executionStatus,
              pop,
              buyingPower,
              strategy: normalizedStrategy(trade.strategy),
              dte: selectedDte,
              wingWidth: selectedWingWidth,
              contracts: selectedContracts,
            });

            enterTradeButton.textContent =
              preview.status === "READY"
                ? "ORDER READY"
                : "NO ORDER AVAILABLE";

          } catch (error) {
            console.error(
              "Order preview failed:",
              error,
            );

            enterTradeButton.textContent = "PREVIEW BLOCKED";
            window.alert(error.message || "Review could not be verified. No order was submitted.");

          } finally {
            window.setTimeout(() => {
              enterTradeButton.disabled =
                false;

              enterTradeButton.textContent =
                originalText;
            }, 2000);
          }
        },
      );
    }

  } catch (error) {
    console.error(
      "Error loading best trade:",
      error,
    );

    card.innerHTML = `
      <div class="hero-header">
        <div>
          <div class="eyebrow">
            Today's Setup
          </div>

          <h1>Unable to Load</h1>

          <div class="subline">
            Failed to retrieve the current setup.
          </div>
        </div>

        <div class="hero-badge no-trade">
          ERROR
        </div>
      </div>

      <div class="no-trade-message">
        ${error.message}
      </div>
    `;
  }
}
function closeExistingOrderPreview() {
  document
    .getElementById("orderReviewOverlay")
    ?.remove();

  document
    .getElementById("orderPreviewPanel")
    ?.remove();

  document.body.classList.remove(
    "order-review-open",
  );
}

function renderOrderPreview({
  preview,
  missionScore = 0,
  missionConfidence = "--",
  executionStatus = "--",
  pop = 0,
  buyingPower = 0,
  strategy = "auto",
  dte = 1,
  wingWidth = 25,
  contracts = 1,
}) {
  closeExistingOrderPreview();

  const order = preview?.order;
  const displayedTrade = preview?.trade || {};

  const liveSubmissionEnabled = Boolean(
    preview?.live_submission_enabled,
  );

  const tradingMode = String(
    preview?.trading_mode ||
      (liveSubmissionEnabled ? "LIVE" : "TEST"),
  ).toUpperCase();

  if (
    preview?.status !== "READY" ||
    !order
  ) {
    throw new Error(
      preview?.message ||
      "Order preview unavailable.",
    );
  }

  const quantity = safeNumber(
    displayedTrade.quantity ??
    order.quantity,
    1,
  );

  const limitPrice = safeNumber(
    order.limit_price ??
    displayedTrade.debit ??
    displayedTrade.credit ??
    displayedTrade.net_credit ??
    displayedTrade.opening_credit ??
    order.limit_price,
    0,
  );

  const maxProfit = safeNumber(
    order.max_profit ??
    displayedTrade.max_profit ??
    order.max_profit,
    0,
  );

  const maxRisk = safeNumber(
    order.max_risk ??
    displayedTrade.max_risk ??
    displayedTrade.max_loss ??
    order.max_risk,
    0,
  );

  const orderBuyingPower = safeNumber(
    displayedTrade.buying_power_effect ??
    displayedTrade.buying_power ??
    displayedTrade.capital_required ??
    order.buying_power_effect ??
    order.buying_power ??
    buyingPower ??
    maxRisk,
    maxRisk,
  );

  const orderPop = safeNumber(
    displayedTrade.pop ??
    order.pop ??
    pop,
    pop,
  );

  const orderExpiration =
    order.expiration ||
    displayedTrade.expiration ||
    displayedTrade.expiration_date ||
    null;

  const orderDte =
    order.dte ??
    displayedTrade.dte ??
    "--";

  const orderExpirationText = orderExpiration
    ? new Date(
        `${String(orderExpiration).slice(0, 10)}T12:00:00`,
      ).toLocaleDateString(
        "en-US",
        {
          month: "short",
          day: "numeric",
          year: "numeric",
        },
      )
    : Number(orderDte) === 0
      ? "Today"
      : "--";

  const riskReward =
    maxRisk > 0
      ? maxProfit / maxRisk
      : 0;

  const legs = Array.isArray(order.legs)
    ? order.legs
    : [];

  const expectedLegCount =
    String(order.strategy || "")
      .toLowerCase()
      .includes("condor")
      ? 4
      : String(order.strategy || "").toLowerCase().includes("butterfly") ? 3 : 2;

  const checks = [
    {
      label: "Order preview created",
      passed: true,
    },
    {
      label: "Positive limit premium",
      passed: limitPrice > 0,
    },
    {
      label: "Maximum risk defined",
      passed: maxRisk > 0,
    },
    {
      label: "Buying power calculated",
      passed: orderBuyingPower > 0,
    },
    {
      label: "All option legs present",
      passed: legs.length >= expectedLegCount,
    },
    {
      label: "Execution status ready",
      passed:
        String(executionStatus)
          .toUpperCase() === "READY",
    },
  ];

  const allChecksPassed =
    checks.every((check) => check.passed);

  const overlay =
    document.createElement("div");

  overlay.id = "orderReviewOverlay";
  overlay.className = "order-review-overlay";

  overlay.innerHTML = `
    <section
      id="orderPreviewPanel"
      class="order-review-modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="orderReviewTitle"
    >
      <header class="order-review-header">
        <div>
          <div class="eyebrow">
            BXK Order Review
          </div>

          <h2 id="orderReviewTitle">
            BXK Trade Review
          </h2>

          <div class="order-review-subtitle">
            ${order.strategy || "Trade Order"}
            &nbsp;&bull;&nbsp;
            ${quantity}
            ${quantity === 1 ? "Contract" : "Contracts"}
          </div>
        </div>

        <button
          id="closeOrderPreview"
          class="order-review-close"
          type="button"
          aria-label="Close order review"
        >
          &times;
        </button>
      </header>

      <div
        class="order-review-mode-banner ${
          liveSubmissionEnabled
            ? "live"
            : "test"
        }"
        role="status"
        aria-live="polite"
      >
        <div>
          <strong>
            BXK ${tradingMode} MODE
          </strong>
          <span>
            ${
              liveSubmissionEnabled
                ? "REAL TASTYTRADE ORDERS ENABLED"
                : "LIVE ORDER SUBMISSION DISABLED"
            }
          </span>
        </div>

        <div class="order-review-mode-state">
          ${
            liveSubmissionEnabled
              ? "LIVE"
              : "SAFE"
          }
        </div>
      </div>

      <div class="order-review-status-row">
        <div>
          <span>Market Score</span>
          <strong>
            ${Math.round(
              safeNumber(missionScore, 0),
            )}
          </strong>
        </div>

        <div>
          <span>Confidence</span>
          <strong>${missionConfidence}</strong>
        </div>

        <div>
          <span>Execution</span>
          <strong class="order-review-execution ${
            String(executionStatus).toUpperCase() === "READY"
              ? "ready"
              : "blocked"
          }">
            ${
              String(executionStatus).toUpperCase() === "READY"
                ? "READY"
                : "BLOCKED"
            }
          </strong>
        </div>

        <div>
          <span>Quantity</span>
          <strong>${quantity}</strong>
        </div>
      </div>

      <div class="order-review-content">
        <div class="order-review-section">${displayedTrade.pop_reason ? `<p>POP: ${displayedTrade.pop_reason}</p>` : ""}<strong>Strategy Playbook: ${order.playbook_status || displayedTrade.playbook_status || "See Strategies"}</strong>
          ${order.breakevens ? `<p>${order.risk_classification} · Width ${order.width} · Breakevens ${order.breakevens.join(" / ")} · Midpoint ${formatMoney(order.midpoint, 2)} · Quote ${quoteTimeLabel(order.quote_timestamp)} · Age ${quoteAgeLabel(order.quote_age_seconds)}</p>` : ""}
        </div>
        <div class="order-review-main">
          <section class="order-review-section">
            <div class="order-review-section-heading">
              Option Legs
            </div>

            <div class="order-review-legs">
              ${
                legs.length > 0
                  ? legs
                      .map(
                        (leg) => `
                          <div class="order-review-leg">
                            <span>
                              ${
                                String(
                                  leg.action || "--",
                                ).toUpperCase()
                              }
                              ${
                                String(
                                  leg.option_type || "",
                                ).toUpperCase()
                              }
                            </span>

                            <strong>
                              ${leg.strike ?? "--"} × ${(leg.quantity || 1) * quantity}
                            </strong>
                          </div>
                        `,
                      )
                      .join("")
                  : `
                      <div class="order-review-empty">
                        No option legs returned.
                      </div>
                    `
              }
            </div>
          </section>

          <section class="order-review-section">
            <div class="order-review-section-heading">
              Trade Economics
            </div>

            <div class="order-review-metrics">
              <div>
                <span>Expiration</span>
                <strong>
                  ${orderExpirationText}
                </strong>
              </div>

              <div>
                <span>DTE</span>
                <strong>
                  ${orderDte}
                </strong>
              </div>

              <div>
                <span>Limit ${order.price_effect === "Debit" ? "Debit" : "Credit"}</span>
                <strong>
                  ${formatMoney(limitPrice, 2)}
                </strong>
              </div>

              <div>
                <span>Probability of Profit</span>
                <strong>
                  ${
                    orderPop > 0
                      ? `${formatNumber(
                          orderPop,
                          1,
                        )}%`
                      : "--"
                  }
                </strong>
              </div>

              <div>
                <span>Maximum Profit</span>
                <strong>
                  ${formatMoney(maxProfit, 0)}
                </strong>
              </div>

              <div>
                <span>Maximum Risk</span>
                <strong>
                  ${formatMoney(maxRisk, 0)}
                </strong>
              </div>

              <div>
                <span>Buying Power</span>
                <strong>
                  ${formatMoney(
                    orderBuyingPower,
                    0,
                  )}
                </strong>
              </div>

              <div>
                <span>Risk / Reward</span>
                <strong>
                  ${
                    riskReward > 0
                      ? `1 : ${formatNumber(
                          riskReward,
                          1,
                        )}`
                      : "--"
                  }
                </strong>
              </div>
            </div>
          </section>
        </div>

        <aside class="order-review-checks">
          <div class="order-review-section-heading">
            Final Risk Check
          </div>

          ${
            checks
              .map(
                (check) => `
                  <div class="order-review-check ${
                    check.passed
                      ? "passed"
                      : "failed"
                  }">
                    <span class="order-review-check-icon">
                      ${check.passed ? "OK" : "X"}
                    </span>

                    <span>${check.label}</span>

                    <strong>
                      ${check.passed ? "PASS" : "FAIL"}
                    </strong>
                  </div>
                `,
              )
              .join("")
          }

          <div class="order-review-decision ${
            allChecksPassed
              ? "approved"
              : "blocked"
          }">
            <span>Risk Check</span>

            <strong>
              ${
                allChecksPassed
                  ? "BXK CHECKS PASSED"
                  : "BLOCKED"
              }
            </strong>
          </div>
        </aside>
      </div>

      <section id="orderLifecycle" class="order-lifecycle" aria-live="polite" aria-atomic="true" hidden>
        <div class="order-lifecycle-heading"><span>LIVE ORDER STATUS</span><strong id="orderLifecycleTitle">ORDER SUBMITTED</strong></div>
        <div class="order-lifecycle-track" aria-hidden="true"><span id="orderLifecycleMarker"></span></div>
        <div class="order-lifecycle-stages"><span>Order submitted</span><span>Order pending</span><span>Order filled</span></div>
        <p id="orderLifecycleDetail"></p>
        <button id="refreshOrderStatus" type="button" hidden>Refresh order status</button>
      </section>

      <section class="order-review-readiness">
        <div class="order-review-section-heading">
          Broker Readiness
        </div>

        <div class="order-review-readiness-grid">
          <div class="ready">
            <span>OK</span>
            <div>
              <strong>Order Preview</strong>
              <small>Complete</small>
            </div>
          </div>

          <div class="ready">
            <span>OK</span>
            <div>
              <strong>Risk Controls</strong>
              <small>Passed</small>
            </div>
          </div>

          <div
            id="brokerAccountReadiness"
            class="pending"
          >
            <span>--</span>
            <div>
              <strong>Broker Preflight</strong>
              <small>Checking broker...</small>
            </div>
          </div>

          <div
            id="brokerSubmissionReadiness"
            class="pending"
          >
            <span>--</span>
            <div>
              <strong>Live Submission</strong>
              <small>
                ${
                  liveSubmissionEnabled
                    ? "REAL ORDERS ENABLED"
                    : "Protected by BXK master switch"
                }
              </small>
            </div>
          </div>
        </div>

        <div
          id="brokerRiskAudit"
          class="order-review-risk-audit pending"
          aria-live="polite"
        >
          <div>
            <span>BXK Risk</span>
            <strong id="brokerAuditBxkRisk">
              --
            </strong>
          </div>

          <div>
            <span>Broker Impact</span>
            <strong id="brokerAuditImpact">
              --
            </strong>
          </div>

          <div>
            <span>Fees</span>
            <strong id="brokerAuditFees">
              --
            </strong>
          </div>

          <div>
            <span>Variance</span>
            <strong id="brokerAuditVariance">
              --
            </strong>
          </div>
        </div>

        <div
          id="orderBrokerMessage"
          class="order-review-empty"
        >
          Running Tastytrade broker preflight...
        </div>
      </section>

      <footer class="order-review-actions">
        <button
          id="cancelOrderPreview"
          class="order-review-button secondary"
          type="button"
        >
          Cancel
        </button>

        <button
          id="confirmOrderPreview"
          class="order-review-button primary"
          type="button"
          disabled
        >
          CHECKING BROKER...
        </button>
      </footer>
    </section>
  `;

  document.body.appendChild(overlay);

  document.body.classList.add(
    "order-review-open",
  );

  const closeModal = () => {
    closeExistingOrderPreview();
  };

  overlay.addEventListener(
    "click",
    (event) => {
      if (event.target === overlay) {
        closeModal();
      }
    },
  );

  overlay
    .querySelector("#closeOrderPreview")
    ?.addEventListener(
      "click",
      closeModal,
    );

  overlay
    .querySelector("#cancelOrderPreview")
    ?.addEventListener(
      "click",
      closeModal,
    );

  const escapeHandler = (event) => {
    if (event.key === "Escape") {
      closeModal();

      document.removeEventListener(
        "keydown",
        escapeHandler,
      );
    }
  };

  document.addEventListener(
    "keydown",
    escapeHandler,
  );

  const confirmButton = overlay.querySelector(
    "#confirmOrderPreview",
  );

  const accountReadiness = overlay.querySelector(
    "#brokerAccountReadiness",
  );

  const submissionReadiness = overlay.querySelector(
    "#brokerSubmissionReadiness",
  );

  const brokerMessage = overlay.querySelector(
    "#orderBrokerMessage",
  );

  const brokerRiskAudit = overlay.querySelector(
    "#brokerRiskAudit",
  );

  const brokerAuditBxkRisk = overlay.querySelector(
    "#brokerAuditBxkRisk",
  );

  const brokerAuditImpact = overlay.querySelector(
    "#brokerAuditImpact",
  );

  const brokerAuditFees = overlay.querySelector(
    "#brokerAuditFees",
  );

  const brokerAuditVariance = overlay.querySelector(
    "#brokerAuditVariance",
  );

  const reviewId = String(
    preview?.review_id || "",
  ).trim();

  const executionParams = new URLSearchParams({
    strategy,
    dte,
    wing_width: wingWidth,
    contracts,
  });

  if (reviewId) {
    executionParams.set(
      "review_id",
      reviewId,
    );
  }

  const updateReadinessCard = (
    element,
    {
      state = "pending",
      icon = "--",
      detail = "",
    } = {},
  ) => {
    if (!element) {
      return;
    }

    element.classList.remove(
      "ready",
      "pending",
    );

    element.classList.add(state);

    const iconElement =
      element.querySelector("span");

    const detailElement =
      element.querySelector("small");

    if (iconElement) {
      iconElement.textContent = icon;
    }

    if (detailElement) {
      detailElement.textContent = detail;
    }
  };

  const setBrokerMessage = (message) => {
    if (brokerMessage) {
      brokerMessage.textContent = message;
    }
  };

  const setBrokerRiskAudit = ({
    state = "pending",
    bxkRisk = null,
    brokerImpact = null,
    fees = null,
    variance = null,
  } = {}) => {
    if (brokerRiskAudit) {
      brokerRiskAudit.classList.remove(
        "ready",
        "pending",
        "failed",
      );

      brokerRiskAudit.classList.add(state);
    }

    const formatAuditMoney = (value) => {
      if (
        value === null ||
        value === undefined ||
        value === "" ||
        !Number.isFinite(Number(value))
      ) {
        return "--";
      }

      return formatMoney(
        Number(value),
        2,
      );
    };

    if (brokerAuditBxkRisk) {
      brokerAuditBxkRisk.textContent =
        formatAuditMoney(bxkRisk);
    }

    if (brokerAuditImpact) {
      brokerAuditImpact.textContent =
        formatAuditMoney(brokerImpact);
    }

    if (brokerAuditFees) {
      brokerAuditFees.textContent =
        formatAuditMoney(fees);
    }

    if (brokerAuditVariance) {
      brokerAuditVariance.textContent =
        formatAuditMoney(variance);
    }
  };

  const runBrokerPreflight = async () => {
    if (!allChecksPassed) {
      updateReadinessCard(
        accountReadiness,
        {
          state: "pending",
          icon: "X",
          detail: "Local risk check failed",
        },
      );

      updateReadinessCard(
        submissionReadiness,
        {
          state: "pending",
          icon: "X",
          detail: "Submission blocked",
        },
      );

      setBrokerRiskAudit({
        state: "failed",
      });

      setBrokerMessage(
        "BXK local risk checks must pass before broker preflight.",
      );

      if (confirmButton) {
        confirmButton.disabled = true;
        confirmButton.textContent =
          "ORDER BLOCKED";
      }

      return;
    }

    try {
      const response = await fetch(
        `/api/order-dry-run?${executionParams.toString()}`,
        {
          method: "POST",
          cache: "no-store",
        },
      );

      if (!response.ok) {
        throw new Error(
          `Broker preflight error ${response.status}`,
        );
      }

      const result = await response.json();

      if (
        result?.status ===
        "BROKER_PREFLIGHT_PASSED"
      ) {
        updateReadinessCard(
          accountReadiness,
          {
            state: "ready",
            icon: "OK",
            detail:
              result.account
                ? `Verified ${result.account}`
                : "Verified",
          },
        );

        const fees = safeNumber(
          result?.broker_preflight?.fees,
          0,
        );

        const brokerBuyingPower =
          result?.broker_preflight?.buying_power || {};

        const reconciliationCheck =
          (result?.broker_checks || []).find(
            (check) =>
              check?.name ===
              "broker_buying_power_matches_bxk",
          );

        setBrokerRiskAudit({
          state:
            reconciliationCheck?.passed
              ? "ready"
              : "failed",
          bxkRisk:
            brokerBuyingPower.bxk_expected,
          brokerImpact:
            brokerBuyingPower.impact,
          fees,
          variance:
            brokerBuyingPower.variance,
        });

        if (!liveSubmissionEnabled) {
          updateReadinessCard(
            submissionReadiness,
            {
              state: "pending",
              icon: "LOCK",
              detail: "BXK master switch is OFF",
            },
          );

          setBrokerMessage(
            fees > 0
              ? `BROKER VERIFIED. Estimated fees: ${formatMoney(
                  fees,
                  2,
                )}. Live trading is disabled.`
              : "BROKER VERIFIED. Live trading is disabled.",
          );

          if (confirmButton) {
            confirmButton.disabled = true;
            confirmButton.textContent =
              "LIVE TRADING OFF";
          }

          return;
        }

        updateReadinessCard(
          submissionReadiness,
          {
            state: "ready",
            icon: "OK",
            detail:
              "REVIEW READY - confirm to submit",
          },
        );

        setBrokerMessage(
          fees > 0
            ? `REVIEW READY. Tastytrade preflight passed. Estimated fees: ${formatMoney(
                fees,
                2,
              )}.`
            : "REVIEW READY. Tastytrade preflight passed.",
        );

        if (confirmButton) {
          confirmButton.disabled = false;
          confirmButton.textContent =
            "SUBMIT LIVE ORDER";
        }

        return;
      }

      const brokerPreflight =
        result?.broker_preflight || {};

      const brokerChecks =
        result?.broker_checks || [];

      const brokerBuyingPower =
        brokerPreflight?.buying_power || {};

      const fees = safeNumber(
        brokerPreflight?.fees,
        0,
      );

      const failedBrokerChecks =
        brokerChecks.filter(
          (check) => check?.passed === false,
        );

      const reserveCheck =
        failedBrokerChecks.find(
          (check) =>
            check?.name ===
            "broker_buying_power_reserve",
        );

      const nonReserveFailures =
        failedBrokerChecks.filter(
          (check) =>
            check?.name !==
            "broker_buying_power_reserve",
        );

      const reconciliationCheck =
        brokerChecks.find(
          (check) =>
            check?.name ===
            "broker_buying_power_matches_bxk",
        );

      const sessionAdvisory =
        (result?.checks || []).find(
          (check) =>
            check?.name === "execution_session" &&
            check?.advisory,
        );

      const brokerVerified =
        Boolean(brokerPreflight) &&
        nonReserveFailures.length === 0;

      setBrokerRiskAudit({
        state:
          reconciliationCheck?.passed
            ? "ready"
            : "failed",
        bxkRisk:
          brokerBuyingPower.bxk_expected,
        brokerImpact:
          brokerBuyingPower.impact,
        fees,
        variance:
          brokerBuyingPower.variance,
      });

      if (
        brokerVerified &&
        reserveCheck
      ) {
        updateReadinessCard(
          accountReadiness,
          {
            state: "ready",
            icon: "OK",
            detail:
              result.account
                ? `Tastytrade verified ${result.account}`
                : "Tastytrade verified",
          },
        );

        updateReadinessCard(
          submissionReadiness,
          {
            state: "pending",
            icon: "X",
            detail: "BXK capital reserve blocked",
          },
        );

        const advisoryText =
          sessionAdvisory
            ? " GTH advisory active."
            : "";

        setBrokerMessage(
          `TASTYTRADE VERIFIED.${advisoryText} ` +
          reserveCheck.message,
        );

        if (confirmButton) {
          confirmButton.disabled = true;
          confirmButton.textContent =
            "RISK BLOCKED";
        }

        return;
      }

      const errorMessage =
        result?.errors?.[0] ||
        result?.message ||
        "Tastytrade broker preflight did not pass.";

      updateReadinessCard(
        accountReadiness,
        {
          state: "pending",
          icon: "X",
          detail: "Broker preflight blocked",
        },
      );

      updateReadinessCard(
        submissionReadiness,
        {
          state: "pending",
          icon: "X",
          detail: "Submission blocked",
        },
      );

      setBrokerMessage(errorMessage);

      if (confirmButton) {
        confirmButton.disabled = true;
        confirmButton.textContent =
          "BROKER BLOCKED";
      }
    } catch (error) {
      console.error(
        "BXK broker preflight failed:",
        error,
      );

      updateReadinessCard(
        accountReadiness,
        {
          state: "pending",
          icon: "X",
          detail: "Broker check failed",
        },
      );

      updateReadinessCard(
        submissionReadiness,
        {
          state: "pending",
          icon: "X",
          detail: "Submission blocked",
        },
      );

      setBrokerMessage(
        "Unable to complete Tastytrade broker preflight.",
      );

      if (confirmButton) {
        confirmButton.disabled = true;
        confirmButton.textContent =
          "PREFLIGHT FAILED";
      }
    }
  };

  let submittedOrderId = null;
  let statusPolling = false;
  const refreshStatusButton = overlay.querySelector("#refreshOrderStatus");
  const setOrderLifecycle = (state, title, detail) => {
    const tracker = overlay.querySelector("#orderLifecycle");
    tracker.hidden = false;
    tracker.dataset.state = state;
    overlay.querySelector("#orderLifecycleTitle").textContent = title;
    overlay.querySelector("#orderLifecycleDetail").textContent = detail;
  };

  const reconcileSubmittedOrder = async (orderId, initialReconciliation) => {
    if (statusPolling) return;
    statusPolling = true;
    refreshStatusButton.hidden = true;
    let reconciliation = initialReconciliation;
    try {
      // Verification is not a fill. Keep checking working orders for 15 minutes.
      for (let attempt = 0; attempt < 180 && overlay.isConnected; attempt += 1) {
        if (!reconciliation) {
          try {
            const response = await fetch(
              `/api/order-status?order_id=${encodeURIComponent(orderId)}`,
              { cache: "no-store", signal: AbortSignal.timeout(10000) },
            );
            if (response.ok) reconciliation = await response.json();
          } catch (error) {
            console.warn("BXK order reconciliation pending:", error);
          }
        }
        if (!overlay.isConnected) return;
        if (reconciliation?.status === "RECONCILED") {
          const status = String(reconciliation.broker_status || "Unknown");
          const lifecycle = brokerOrderLifecycle(status);
          const fillQuantity = reconciliation.filled_quantity;
          const fillPrice = reconciliation.average_fill_price;
          const fillDetail = [
            fillQuantity ? `${fillQuantity} filled` : null,
            fillPrice != null ? `at ${formatMoney(fillPrice, 2)}` : null,
          ].filter(Boolean).join(" ");
          const detail = `Order ${orderId} · Broker: ${status}${fillDetail ? ` · ${fillDetail}` : ""}`;
          setOrderLifecycle(lifecycle.state, lifecycle.title, detail);
          updateReadinessCard(submissionReadiness, {
            state: lifecycle.state === "filled" ? "ready" : "pending",
            icon: lifecycle.state === "filled" ? "OK" : "...",
            detail,
          });
          setBrokerMessage(`Tastytrade independently verified ${detail}.`);
          confirmButton.textContent = lifecycle.title;
          if (lifecycle.terminal) return;
        } else {
          setOrderLifecycle("submitted", "ORDER SUBMITTED — VERIFYING", `Order ${orderId} was accepted. Broker status is unavailable; check Tastytrade before taking another action.`);
          setBrokerMessage(`Order ${orderId} was accepted, but independent status verification is still pending. Check Tastytrade before taking another action.`);
          confirmButton.textContent = "VERIFY ORDER STATUS";
        }
        reconciliation = null;
        await new Promise((resolve) => window.setTimeout(resolve, 5000));
      }
      if (overlay.isConnected) {
        refreshStatusButton.hidden = false;
        overlay.querySelector("#orderLifecycleDetail").textContent += " · Automatic checking paused. Refresh for the latest broker status.";
      }
    } finally {
      statusPolling = false;
    }
  };
  refreshStatusButton.addEventListener("click", () => {
    if (submittedOrderId) reconcileSubmittedOrder(submittedOrderId, null);
  });

  confirmButton?.addEventListener(
    "click",
    async () => {
      if (submittedOrderId || confirmButton.disabled) return;
      const liveConfirmed = window.confirm(
        [
          "SUBMIT REAL ORDER TO TASTYTRADE?",
          "",
          `${quantity} ${
            quantity === 1
              ? "contract"
              : "contracts"
          }`,
          `${order.strategy || "BXK trade"}`,
          `Limit ${order.price_effect === "Debit" ? "debit" : "credit"}: ${formatMoney(
            limitPrice,
            2,
          )}`,
          `Maximum risk: ${formatMoney(
            maxRisk,
            0,
          )}`,
          "",
          "This uses REAL MONEY.",
        ].join("\n"),
      );

      if (!liveConfirmed) {
        setBrokerMessage(
          "Live order submission canceled. No order was sent.",
        );

        confirmButton.disabled = false;
        confirmButton.textContent =
          "SUBMIT LIVE ORDER";

        return;
      }

      confirmButton.disabled = true;
      confirmButton.textContent =
        "SUBMITTING...";

      setOrderLifecycle("submitting", "SUBMITTING ORDER", "Waiting for broker acceptance...");
      setBrokerMessage(
        "Revalidating BXK order before submission...",
      );

      const submitParams = new URLSearchParams(
        executionParams,
      );

      submitParams.set(
        "confirm_live",
        "true",
      );

      try {
        const response = await fetch(
          `/api/order-submit?${submitParams.toString()}`,
          {
            method: "POST",
            cache: "no-store",
          },
        );

        if (!response.ok) {
          throw new Error(
            `Order submission error ${response.status}`,
          );
        }

        const result = await response.json();

        if (
          result?.status ===
          "LIVE_TRADING_DISABLED"
        ) {
          updateReadinessCard(
            submissionReadiness,
            {
              state: "pending",
              icon: "LOCK",
              detail: "BXK master switch is OFF",
            },
          );

          setBrokerMessage(
            "Broker preflight passed, but BXK live trading is disabled.",
          );

          setOrderLifecycle("failed", "LIVE TRADING OFF", "No order was submitted.");
          confirmButton.textContent =
            "LIVE TRADING OFF";

          return;
        }

        if (
          result?.status ===
          "SUBMISSION_UNCONFIRMED"
        ) {
          updateReadinessCard(
            submissionReadiness,
            {
              state: "failed",
              icon: "!",
              detail:
                "VERIFY TASTYTRADE - DO NOT RETRY",
            },
          );

          setBrokerMessage(
            result.message ||
            "Submission could not be confirmed. Verify Tastytrade before taking any action.",
          );

          confirmButton.disabled = true;
          setOrderLifecycle("unknown", "SUBMISSION UNCONFIRMED", "Check Tastytrade before taking another action. Do not retry.");
          confirmButton.textContent =
            "VERIFY TASTYTRADE";

          return;
        }
        if (result?.status === "SUBMITTED") {
          submittedOrderId = result.order_id;
          setOrderLifecycle("submitted", "ORDER SUBMITTED", result.order_id ? `Order ${result.order_id} accepted. Checking broker status...` : "Broker accepted the submission. Verify the order in Tastytrade.");
          updateReadinessCard(
            submissionReadiness,
            {
              state: "ready",
              icon: "OK",
              detail:
                result.order_id
                  ? `Verifying order ${result.order_id}`
                  : "Submitted",
            },
          );

          setBrokerMessage(
            result.message ||
            "BXK order submitted to Tastytrade.",
          );

          confirmButton.textContent =
            "ORDER SENT - VERIFYING";

          if (result.order_id) {
            await reconcileSubmittedOrder(
              result.order_id,
              result.reconciliation,
            );
          }

          return;
        }

        const errorMessage =
          result?.message ||
          result?.errors?.[0] ||
          "Order submission was blocked.";

        updateReadinessCard(
          submissionReadiness,
          {
            state: "pending",
            icon: "X",
            detail: "Submission blocked",
          },
        );

        setBrokerMessage(errorMessage);
        setOrderLifecycle("failed", "ORDER BLOCKED", errorMessage);

        confirmButton.textContent =
          "ORDER BLOCKED";
      } catch (error) {
        console.error(
          "BXK order submission response was not confirmed:",
          error,
        );

        updateReadinessCard(
          submissionReadiness,
          {
            state: "failed",
            icon: "!",
            detail:
              "VERIFY TASTYTRADE - DO NOT RETRY",
          },
        );

        setBrokerMessage(
          "BXK lost confirmation of the live submission. " +
          "The order MAY have reached Tastytrade. " +
          "Verify the broker account before taking any action. " +
          "DO NOT RETRY.",
        );

        setOrderLifecycle("unknown", "SUBMISSION UNCONFIRMED", "Check Tastytrade before taking another action. Do not retry.");
        confirmButton.disabled = true;
        confirmButton.textContent =
          "VERIFY TASTYTRADE";
      }
    },
  );

  if (!hasTradingAccess()) {
    if (confirmButton) {
      confirmButton.disabled = true;
      confirmButton.textContent =
        "TRADING ACCESS REQUIRED";
    }

    setBrokerMessage(
      "Informational trade preview only. " +
      "Broker validation and order execution " +
      "require OWNER or BETA trading access.",
    );

    overlay
      .querySelector("#closeOrderPreview")
      ?.focus();

    return;
  }

  if (!liveSubmissionEnabled) {
    updateReadinessCard(
      submissionReadiness,
      {
        state: "pending",
        icon: "LOCK",
        detail:
          "SAFE MODE - live submission disabled",
      },
    );

    if (confirmButton) {
      confirmButton.disabled = true;
      confirmButton.textContent =
        "SAFE MODE - LIVE OFF";
    }

    setBrokerMessage(
      "SAFE MODE is active. " +
      "This trade may be reviewed, but real orders " +
      "cannot be submitted. Live trading must be " +
      "enabled before broker execution preflight runs.",
    );

    overlay
      .querySelector("#closeOrderPreview")
      ?.focus();

    return;
  }

  runBrokerPreflight();

  overlay
    .querySelector("#closeOrderPreview")
    ?.focus();
}

export function initializeTradeBuilder() {
  const buildButton =
    el("buildTradeButton");

  if (!buildButton) {
    return;
  }

  buildButton.addEventListener(
    "click",
    async () => {
      const originalText =
        buildButton.textContent;

      buildButton.disabled = true;
      buildButton.textContent =
        "BUILDING...";

      try {
        await loadBestTrade();
      } finally {
        buildButton.disabled = false;
        buildButton.textContent =
          originalText;
      }
    },
  );
}
