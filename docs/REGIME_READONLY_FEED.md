# Dedicated read-only feed and clock synchronization

The owner-only snapshot route supplies X-BXK-Server-Time sampled after the
cache read. The hosted controller requires that value and bounds network
uncertainty with the full request duration. The chart checks future time
against the server timestamp and expiration against the conservative upper
bound plus monotonic elapsed time. Desktop timezone and wall-clock drift
do not change the decision. Missing/malformed time or stale/invalid snapshots
clear the display. Historical replay is unaffected.

## Read-only staging trial (off by default)

The dedicated Railway lifespan runner accepts only an expiring DXLink quote
token issued locally through the personal read-only grant. The existing
OAuth client secret and refresh token are forbidden in staging, since the
client secret is shared with the trading application. No OAuth or quote-token
REST requests happen on the staging host. The token adapter accepts only
the SDK's internal quote-token lookup; it cannot read account information
or submit orders. Do not paste any token into chat, a shell command argument,
source control, or logs. Quote-token-level entitlement does not establish
specific symbol availability. Confirm provider permission for this personal
cloud display, historical coverage and connection cadence before enabling.

Exact settings for one bounded trial:

- BXK_REGIME_FEED_ENABLED=true
- BXK_REGIME_FEED_TRIAL_ONLY=true
- BXK_REGIME_FEED_TRIAL_CAPTURES=1 (maximum 3; per process, no automatic retry
  on failure; restart can begin a new trial, so disable after testing)
- BXK_REGIME_FEED_READ_GRANT_VERIFIED=true after the restricted grant review
- BXK_REGIME_FEED_ENTITLEMENT_VERIFIED=true after provider authorization
- BXK_REGIME_FEED_QUOTE_TOKEN: privately set as a sealed service variable,
  never a shared OAuth credential
- BXK_REGIME_FEED_QUOTE_ISSUED_AT and BXK_REGIME_FEED_QUOTE_EXPIRES_AT:
  actual timezone-aware timestamps from the quote-token response. Maximum
  lifetime 24h; stop accepting 60s before expiration.
- BXK_REGIME_FEED_QUOTE_URL=wss://tasty-openapi-dxlink-md-ws.dxfeed.com/realtime
  (observed in owner local successful preflight)
- BXK_REGIME_FEED_SYMBOLS_JSON: exactly three candidate mappings with
  canonical (SPX/VIX/VIX1D), subscription and event_symbol. Provider must
  confirm exact symbols or treat one-shot capture as a diagnostic; no
  automatic substitutions, guessed aliases, or retries.
- BXK_REGIME_FEED_PERIOD_SECONDS: approved 30–60 seconds between captures.
- BXK_REGIME_FEED_REVIEWED_AT: timezone-aware timestamp from actual current
  cash-session and history review; expires after 12h or at ET midnight.

Start during the verified cash session after 09:35:10 ET. The trial accepts
only complete synchronized settled 5-minute candles from three scheduled
cash sessions. Any invalid/stale/missing event produces WAIT / NO DATA.
The chart ages out normally when no more captures run. One replica, private
DB, HTTPS owner sign-in and live-trading=false remain mandatory. Remove
the quote-token variable and disable the feed after the trial. No production
credentials, production changes, account data, orders, or persistent candles.
Do not infer real-time entitlement or actual symbol correctness until the
provider response and independent chart comparison are reviewed.

Sources: https://developer.tastytrade.com/reference/accounts-and-customers/getApiQuoteTokens/
https://developer.tastytrade.com/docs/authentication/oauth2/
https://developer.tastytrade.com/docs/guides/stream-market-data/

## One-shot credential and endpoint preflight (feed remains off)

After confirming with the provider that the owner may request quote tokens
for this isolated personal preview, create a separate personal grant with **read only** (not trade/openid).
The legacy preflight command below is ONLY for a separately credentialed
application, not the shared production client secret. In this case the
owner has already completed a successful local check; do not enter the
shared client secret into Railway SSH. For an independently isolated client:

    /app/.venv/bin/python -m tools.regime_feed_preflight

The CLI checks the exact Railway identity, private DB host, preview and
sign-in flags, and requires trading and feed disabled. It prompts for
explicit confirmation and masked credentials. It performs only the two
fixed REST calls; it opens no WebSocket, writes no secrets or configuration,
and prints only the validated endpoint, scope echo status, and entitlement
level. Do not capture or share credential input. An omitted scope response
does not prove the grant's permissions; verify them in the provider portal.
An API-level quote token does not establish exact symbol availability,
historical coverage, redistribution/display rights, or allowed cadence.
These require separate review before any streaming trial.

## Dedicated renewable staging feed (next release, disabled until approved)

The owner has confirmed availability of a separate OAuth application and
read-only grant; verify the **client application and the grant** are restricted
to read and not usable for trading. Do not reuse the original production
client secret. The provider's read scope may permit account reads, not just
market data; our adapter never calls account endpoints.

After the temporary trial is disabled and the old quote token cleared:
- Run the existing interactive preflight with the dedicated credentials.
- Privately set both BXK_REGIME_FEED_CLIENT_SECRET and
  BXK_REGIME_FEED_REFRESH_TOKEN as **sealed service variables only** on the
  dedicated staging service. Do not store them in shared variables, repo,
  command history, environment previews, support messages or chat.
- Only after credential isolation and preflight are verified, set
  BXK_REGIME_FEED_DEDICATED_CLIENT_VERIFIED=true; set
  BXK_REGIME_FEED_TRIAL_ONLY=false; retain 60-second cadence and reviewed
  exact symbols, endpoint, provider authorization and daily calendar review.
- Separately approve enabling BXK_REGIME_FEED_ENABLED=true. Confirm both
  credentials are sealed by name (never retrieve values).
- The OAuth exchange asks only for read, and only the exact quote-token REST
  endpoint is used. Reject explicit broader scopes or non-realtime entitlement.
  Quote tokens are cached in memory only and renewed at least five minutes
  before expiry on demand. Reject future/expired/malformed tokens; never print
  provider exception bodies. No production/session/order APIs.
- The runner is bounded to the approved cash session and maximum 390 captures
  per process, stopping at first capture failure, calendar review expiry or
  session close. Daily session review and a controlled restart remain required;
  automatic renewal does not mean unattended cross-day operation. An unscheduled
  closure requires operator shutdown. No stale-data fallback.
- Revoke the separate grant at the provider if compromise is suspected and
  disable the feed. A quote token already issued can remain valid until its
  expiry. A blank trial variable does not remove earlier deployment history.

### Chart and comparison
Candle-focus scale clips enabled overlays outside the candle range; the user
can switch to All overlays. VIX1D 15-minute direction follows Pine thresholds
(above +3% rising, below -3% falling); null remains unavailable.
Compare exported closed-bar timestamps and raw six metric values using the
separate observed-chart profile, which now supplies bar-end time, raw metrics
and technical history count. Keep fixed 09:30 opening anchor and RTH-only
ADX history in integrated calculations unless a separately approved model
change is justified. Independent holdout parity remains required.
