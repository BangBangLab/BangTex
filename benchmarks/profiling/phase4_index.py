"""Run the ten serial Phase 3 AB/BA pairs with prefetch off and score ls-R."""

import argparse
from pathlib import Path
import subprocess
import sys

from common import execution, load_json, require_new_output, write_json_atomic
from phase3 import gate


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--engine", type=Path, required=True)
    p.add_argument("--format", type=Path, required=True)
    p.add_argument("--baseline", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    require_new_output(args.output, p)
    subprocess.run([sys.executable, "-B", Path(__file__).with_name("phase3.py"), "off",
                    *sys.argv[1:]], env=execution.clean_env(), check=True)
    report = load_json(args.output)
    report.update(action="ls-R", prefetch=False, fast_lsr="engine default",
                  gate=gate(report["cases"]))
    write_json_atomic(args.output, report)
    print(report["gate"])
    if not report["gate"]["timing_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
