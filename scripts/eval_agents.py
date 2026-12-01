"""Evaluate traced auctions: distance from par per group of tables.

Reads finished auctions from MLflow (no model calls), plays each
final contract double dummy and reports, per group (the four seat
models, or the batch), the mean distance from par -|g(score - par)|
for several reward shapes g; 0 is perfect. A deal bid more than once
in a group counts once (its results are averaged).

Usage: uv run python scripts/eval_agents.py [--experiment NAME]
       [--max-traces N] [--tag KEY=VALUE ...] [--filter "..."]
       [--group-by models|batch] [--bootstrap] [--seed N]
       [--out PATH] [--save-deals PATH]
Reads MLFLOW_TRACKING_URI, or the default data/mlflow.db.

Examples: --tag source=collect
          --tag model.NORTH=google_genai:gemini-3.1-flash-lite
          --save-deals data/eval_deals.jsonl   (the eval deal set)
"""

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

from consts.cards import Seat, Vulnerability
from models.cards import Deal
from models.sampler import DealAnalysis
from models.tracing import AuctionRecord
from models.train import AuctionEvaluation, RewardConfig
from sampler import DealSampler
from tracing import configure_store, load_auctions, trace_filter
from train import bootstrap_ci, evaluate_auction, mean_se

# Reward label -> shape evaluated for every auction.
REWARDS = {
    "imp": RewardConfig(name="imp"),
    "linear": RewardConfig(name="linear"),
    "tanh": RewardConfig(name="tanh"),
    "power p=3": RewardConfig(name="power", power=3),
    "power p=1/3": RewardConfig(name="power", power=1 / 3, clip=None),
}


def parse_tag(text: str) -> tuple[str, str]:
    """Split a KEY=VALUE argument (str) -> (key, value)."""
    key, sep, value = text.partition("=")
    if not sep or not key:
        raise argparse.ArgumentTypeError(f"expected KEY=VALUE: {text!r}")
    return key, value


def deal_key(record: AuctionRecord) -> str:
    """Identity of a deal: hands, dealer, vulnerability
    (AuctionRecord) -> str."""
    hands = json.dumps(record.deal, sort_keys=True)
    return f"{hands}|{record.dealer}|{record.vulnerability}"


def group_key(record: AuctionRecord, group_by: str) -> str:
    """Group of an auction: its batch, or its four seat models
    (one name when all seats play the same model)
    (AuctionRecord, 'batch' | 'models') -> str."""
    if group_by == "batch":
        return record.batch or "(no batch)"
    models = [record.models.get(seat.name, "?") for seat in Seat]
    if len(set(models)) == 1:
        return models[0]
    return " ".join(
        f"{seat.name[0]}={model}" for seat, model in zip(Seat, models)
    )


def evaluate(
    record: AuctionRecord, cache: dict[str, DealAnalysis]
) -> AuctionEvaluation:
    """Score one auction, reusing DDS analyses of seen deals
    (AuctionRecord, cache: deal key -> analysis)
    -> AuctionEvaluation; raises ValueError on a broken auction."""
    deal = Deal.from_dict(record.deal)
    vulnerability = Vulnerability[record.vulnerability]
    key = deal_key(record)
    if key not in cache:
        cache[key] = DealSampler().analyze(deal, vulnerability)
    return evaluate_auction(
        deal, Seat[record.dealer], vulnerability, record.auction,
        REWARDS, cache[key],
    )


def per_deal(
    rows: list[tuple[AuctionRecord, AuctionEvaluation]], value
) -> list[float]:
    """One value per deal: `value(evaluation)` averaged over the
    auctions of that deal (rows, value: AuctionEvaluation -> float)
    -> list[float]."""
    by_deal = defaultdict(list)
    for record, evaluation in rows:
        by_deal[deal_key(record)].append(value(evaluation))
    return [statistics.fmean(values) for values in by_deal.values()]


def format_mean(
    values: list[float], bootstrap: bool, seed: int | None
) -> str:
    """'mean ± se' and, optionally, the bootstrap 95% interval
    (values, bootstrap, seed) -> str."""
    mean, se = mean_se(values)
    text = f"{mean:+.3f} ± {se:.3f}"
    if bootstrap and len(values) > 1:
        low, high = bootstrap_ci(values, seed=seed)
        text += f"  [{low:+.3f}, {high:+.3f}]"
    return text


def report(
    name: str,
    rows: list[tuple[AuctionRecord, AuctionEvaluation]],
    bootstrap: bool,
    seed: int | None,
) -> str:
    """Summary of one group (group name, its scored auctions,
    bootstrap, seed) -> multi-line str."""
    evaluations = [evaluation for _, evaluation in rows]
    n_deals = len({deal_key(record) for record, _ in rows})
    lines = [f"== {name}", f"auctions {len(rows)}, deals {n_deals}"]
    ci = "  [95% bootstrap]" if bootstrap else ""
    lines.append(f"distance from par -|g|, mean ± se{ci}:")
    for label in REWARDS:
        values = per_deal(rows, lambda e: e.distances[label])
        lines.append(
            f"  {label:<12} {format_mean(values, bootstrap, seed)}"
        )

    abs_points = per_deal(rows, lambda e: abs(e.vs_par))
    at_par = per_deal(rows, lambda e: float(e.vs_par == 0))
    lines.append(
        f"mean |score - par|: {statistics.fmean(abs_points):.0f} points"
        f", exactly par: {100 * statistics.fmean(at_par):.0f}%"
    )

    makeable = [e for e in evaluations if e.slam_makeable]
    reached = sum(e.slam_made for e in makeable)
    bid = [e for e in evaluations if e.slam_bid]
    failed = sum(not e.slam_made for e in bid)
    lines.append(
        f"slams: makeable in {len(makeable)}, made slam reached in "
        f"{reached}; bid {len(bid)}, failing {failed}"
    )
    return "\n".join(lines)


def write_lines(path: str, items: list[dict]) -> None:
    """Write dicts as JSON lines, creating the directory
    (path, items) -> None."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as file:
        for item in items:
            file.write(json.dumps(item) + "\n")


def main() -> None:
    """Parse arguments, score the auctions, print the report
    (-> None)."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--experiment", default=None,
                        help="default: BB_AGENTS_EXPERIMENT or bidding")
    parser.add_argument("--max-traces", type=int, default=None,
                        help="newest N matching auctions (default: all)")
    parser.add_argument("--tag", type=parse_tag, action="append",
                        default=[], metavar="KEY=VALUE",
                        help="only traces with this tag value; "
                             "repeat to require several")
    parser.add_argument("--filter", default=None,
                        help="raw MLflow trace filter, ANDed with --tag")
    parser.add_argument("--group-by", choices=["models", "batch"],
                        default="models")
    parser.add_argument("--bootstrap", action="store_true",
                        help="add a 95%% bootstrap interval")
    parser.add_argument("--seed", type=int, default=None,
                        help="seed of the bootstrap")
    parser.add_argument("--out", default=None,
                        help="JSONL with one scored auction per line")
    parser.add_argument("--save-deals", default=None,
                        help="JSONL with the distinct deals evaluated")
    args = parser.parse_args()

    uri, experiment = configure_store()
    experiment = args.experiment or experiment
    filter_string = trace_filter(dict(args.tag), args.filter)
    records = load_auctions(experiment, args.max_traces, filter_string)
    finished = [r for r in records if r.finished]
    matched = f", filter: {filter_string}" if filter_string else ""
    print(f"{len(records)} auctions from {uri} ({experiment}{matched})"
          f", {len(records) - len(finished)} unfinished skipped")

    cache: dict[str, DealAnalysis] = {}
    groups = defaultdict(list)
    broken = 0
    for record in finished:
        try:
            evaluation = evaluate(record, cache)
        except ValueError as error:
            broken += 1
            print(f"skipped {record.trace_id}: {error}")
            continue
        groups[group_key(record, args.group_by)].append(
            (record, evaluation)
        )
    if broken:
        print(f"{broken} auctions could not be scored")

    for name in sorted(groups):
        print("\n" + report(name, groups[name], args.bootstrap,
                            args.seed))

    rows = [row for name in sorted(groups) for row in groups[name]]
    if args.out:
        write_lines(args.out, [
            {"group": group_key(record, args.group_by),
             **record.model_dump(), **evaluation.model_dump()}
            for record, evaluation in rows
        ])
        print(f"\n{len(rows)} scored auctions -> {args.out}")
    if args.save_deals:
        deals = {}
        for record, _ in rows:
            deals.setdefault(deal_key(record), {
                "deal": record.deal, "dealer": record.dealer,
                "vulnerability": record.vulnerability,
                "trace_id": record.trace_id,
            })
        write_lines(args.save_deals, list(deals.values()))
        print(f"{len(deals)} deals -> {args.save_deals}")


if __name__ == "__main__":
    main()
