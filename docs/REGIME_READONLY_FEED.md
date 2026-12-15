# Dedicated read-only feed and clock synchronization

The owner-only snapshot route supplies X-BXK-Server-Time sampled after the
cache read. The hosted controller requires that value and bounds network
uncertainty with the full request duration. The chart checks future time
against the server timestamp and expiration against the conservative upper
bound plus monotonic elapsed time. Desktop timezone and wall-clock drift
do not change the decision. Missing/malformed time or stale/invalid snapshots
clear the display. Historical replay is unaffected.

## Read-only feed (off by default)

The existing closed-bar DXLink assembler and single-flight worker run only
through a separately configured lifespan task on the dedicated staging host.
No account streamer, general-purpose broker Session, position/order functions,
browser refresh trigger, or data persistence. The quote-only SDK adapter
permits only the scoped OAuth exchange and GET /api-quote-tokens at the
fixed tastytrade API origin. It rejects a returned broader scope, a demo
entitlement, and any unreviewed WebSocket URL. It requests scope=read; the
provider does not necessarily echo scope, so the operator must verify the
dedicated OAuth client/grant has read only (not trade), and verify the
customer's index-data/owner-display entitlements. Do not reuse production
credentials or paste secrets into chat. No one has authenticated against the
provider or verified live streaming in this release.

Prerequisites before enabling (separate approved staging configuration):

- BXK_REGIME_FEED_ENABLED=true (otherwise no task)
- BXK_REGIME_FEED_READ_GRANT_VERIFIED=true, only after checking a separate
  read-only tastytrade OAuth grant; never grant trade scope.
- BXK_REGIME_FEED_ENTITLEMENT_VERIFIED=true only after confirming personal
  staging display, real-time SPX, VIX and VIX1D data, history and provider
  connection/subscription cadence.
- BXK_REGIME_FEED_CLIENT_SECRET and BXK_REGIME_FEED_REFRESH_TOKEN: enter
  directly in dedicated Railway service Variables; keep separate from production.
- BXK_REGIME_FEED_QUOTE_URL: exact verified provider wss realtime endpoint;
  never guess or copy a credential-bearing link.
- BXK_REGIME_FEED_SYMBOLS_JSON: exactly three reviewed mappings, each with
  canonical (SPX/VIX/VIX1D), subscription and actual event_symbol; validate
  provider syntax, candle session flags and closed-bar delivery first.
- BXK_REGIME_FEED_PERIOD_SECONDS: provider-approved 30–60 second capture
  start cadence; each bounded capture includes one independent quote token
  retrieval/stream and closes after complete snapshot.
- BXK_REGIME_FEED_REVIEWED_AT: timezone-aware UTC timestamp after operator
  reviews current cash session and preceding history (including closures).
  Expires after 12h or the current ET day. No data acquisition outside
  scheduled cash hours or prior to the first settled bar.

One replica only; existing private DB/owner boundary, HTTPS sign-in and
live-trading=false must remain. Review and validate real provider response
flags, timestamps, entitlements and exact symbols during a controlled
market-hours read-only trial before monitoring. No stale data, substitution
or entry authorization. Disable the feed flag to stop it; no runtime
configuration applies automatically to production.

Sources reviewed: https://developer.tastytrade.com/oauth/
https://developer.tastytrade.com/reference/accounts-and-customers/getApiQuoteTokens/
https://developer.tastytrade.com/docs/guides/stream-market-data/

## One-shot credential and endpoint preflight (feed remains off)

After confirming with the provider that the owner may request quote tokens
for this isolated personal preview, create a NEW OAuth application and
personal grant with **read only** (not trade/openid). Keep both secrets
private. Connect to the dedicated staging service using Railway SSH, then:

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
