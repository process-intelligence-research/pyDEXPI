"""Command line of the ESCAPE 37 benchmark."""

import argparse
import json
from pathlib import Path

from benchmarks.escape37 import measure, report
from benchmarks.escape37.baselines import xml

WORK_DIR = Path(__file__).resolve().parent / "_work"
SECTIONS = ("ids", "xml", "ini", "git", "series")


def _measure(section: str, work_dir: Path, methods: list[str], workers: int | None) -> dict:
    match section:
        case "ids":
            return measure.id_stability()
        case "xml":
            return measure.xml_noise(work_dir, methods, workers=workers)
        case "ini":
            counts = measure.ini_scenarios(work_dir)
            return {**counts, "report": measure.ini_report(work_dir)}
        case "git":
            return {**measure.git_scenarios(), "report": measure.git_report()}
        case _:
            return measure.revision_series(work_dir)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m benchmarks.escape37",
        description="Measure the ESCAPE 37 benchmark and write the paper's tables and figures.",
    )
    parser.add_argument(
        "--out", type=Path, required=True, help="directory for the LaTeX and JSON files"
    )
    parser.add_argument(
        "--only",
        nargs="+",
        choices=SECTIONS,
        metavar="SECTION",
        help=f"measure only these sections ({', '.join(SECTIONS)}); the others are taken from "
        "the last run",
    )
    parser.add_argument(
        "--report-only", action="store_true", help="measure nothing; report the last run again"
    )
    parser.add_argument(
        "--apted",
        action="store_true",
        help="measure the APTED baseline too (hours; needs the 'bench' extra)",
    )
    parser.add_argument(
        "--workers", type=int, help="processes for the XML baselines (default: one per CPU)"
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=WORK_DIR,
        help="directory for the generated models and the results of the last run",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    """Measure what was asked for, then write the report from all results."""
    parser = _parser()
    args = parser.parse_args(argv)
    if args.report_only and (args.only or args.apted):
        parser.error("--report-only measures nothing; drop --only and --apted")

    args.work_dir.mkdir(parents=True, exist_ok=True)
    cache = args.work_dir / "results.json"
    partial = args.report_only or args.only
    results = json.loads(cache.read_text(encoding="utf-8")) if partial and cache.exists() else {}

    methods = [name for name in xml.METHODS if args.apted or name not in xml.OPT_IN_METHODS]
    for section in () if args.report_only else args.only or SECTIONS:
        print(f"[{section}]", flush=True)
        results[section] = _measure(section, args.work_dir, methods, args.workers)
        # After each section, so that an interrupted run keeps what it has measured.
        cache.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    if missing := [section for section in SECTIONS if section not in results]:
        parser.exit(1, f"No report: {', '.join(missing)} not measured yet in {args.work_dir}.\n")
    report.write(results, args.out)
    print(f"Report written to {args.out}")


if __name__ == "__main__":
    main()
