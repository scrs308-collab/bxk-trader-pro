"""Select isolated staging explicitly; production remains the default."""
import os
import subprocess
import sys

def isolated():
    selected=os.getenv("BXK_ISOLATED_STAGING","").strip().lower()=="true"
    if selected and (os.getenv("BXK_PREVIEW_MODE","").lower()!="true" or os.getenv("BXK_LIVE_TRADING_ENABLED","").lower()!="false"):
        raise RuntimeError("Isolated staging requires preview mode and live trading explicitly disabled")
    return selected

# A misapplied default Railway config must never start the trading app or
# production migrations in the dedicated regime environment.
REGIME_IDS = {
    "RAILWAY_PROJECT_ID": "5a53cdde-cb92-4988-b22a-12d4023854fd",
    "RAILWAY_ENVIRONMENT_ID": "90bed8e4-ad9c-4c35-8174-5b8242e13678",
    "RAILWAY_SERVICE_ID": "e057221b-b547-410e-b4ff-09676e03568e",
}

def regime_isolated(env=None):
    env = os.environ if env is None else env
    selected = (env.get("BXK_REGIME_ISOLATED_STAGING") == "true"
                or any(env.get(key) == value for key, value in REGIME_IDS.items()))
    if not selected:
        return False
    if (not all(env.get(key) == value for key, value in REGIME_IDS.items())
            or env.get("RAILWAY_ENVIRONMENT_NAME") != "staging"
            or env.get("BXK_REGIME_ISOLATED_STAGING") != "true"
            or env.get("BXK_PREVIEW_MODE") != "true"
            or env.get("BXK_LIVE_TRADING_ENABLED") != "false"
            or env.get("BXK_ISOLATED_STAGING", "").lower() == "true"):
        raise RuntimeError("Dedicated regime runtime boundary not verified")
    return True

def main():
    app="regime_preview:app" if regime_isolated() else ("staging_preview:app" if isolated() else "server:app")
    os.execv(sys.executable,[sys.executable,"-m","uvicorn",app,"--host","0.0.0.0","--port",os.getenv("PORT","8080")])

if __name__=="__main__":
    main()

