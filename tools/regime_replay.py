"""Run from the repository root: python -m tools.regime_replay --help."""
import argparse
import json
from pathlib import Path

from bxk_app.regime_replay_data import build_report


def main():
    p=argparse.ArgumentParser(description="Offline authorized SPX Pine-parity replay")
    for key in ("spx","vix","vix1d","manifest","out"):
        p.add_argument("--"+key,required=True,type=Path)
    a=p.parse_args()
    manifest=json.loads(a.manifest.read_text(encoding="utf-8"))
    report=build_report(a.spx,a.vix,a.vix1d,manifest)
    a.out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps({"bars":len(report["rows"]),"data_kind":report["data_kind"],"comparison_counts":report["comparison_counts"]},indent=2))


if __name__=="__main__":
    main()
