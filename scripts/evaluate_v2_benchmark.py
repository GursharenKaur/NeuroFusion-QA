"""Evaluate finished V2 jobs from independent truth and saved audit artifacts."""
import argparse
import json
from pathlib import Path
from neurofusion_qa.evaluation_v2 import evaluate_job_index


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs-index", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = evaluate_job_index(args.jobs_index)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result["overall"], indent=2))
    print("Saved:", args.output)
    # Failed jobs are preserved, and the CLI signals incomplete evaluation.
    return int(result["overall"]["failed_jobs"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
