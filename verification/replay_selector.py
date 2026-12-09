"""Reconstruct the ordered card selections from the study cases and numeric inputs."""
import argparse
from hashlib import sha256
from itertools import combinations, permutations
import json
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_array


def read_stimuli(path):
    if path.is_dir():
        path, = path.rglob("stimuli.json")
    if path.suffix == ".zip":
        with ZipFile(path) as archive:
            name, = (member for member in archive.namelist() if PurePosixPath(member).name == "stimuli.json")
            return archive.read(name)
    return path.read_bytes()


def matches_setting(value, name, revision):
    """Accept the study label and its original deployment identifier."""
    return value in (name, f"{name}_v{revision}")


def prepare(data, stimuli):
    cfg = data["method_settings"]
    if (
        not matches_setting(cfg["block_planner"], "matched_block", 2)
        or not matches_setting(cfg["selection_method"], "ask_label_mixed_ad_anchors", 1)
        or cfg["k"] != 3
        or cfg["max_uses_per_block"] != 1
    ):
        raise ValueError("Unsupported planner settings")

    bank = data["bank_ids"]
    queries = data["query_ids"]
    cases = {case["case_id"]: case for case in stimuli["selection_bank"]}
    if data["release"] != stimuli["release_id"] or set(bank) != cases.keys():
        raise ValueError("Numeric data and packet bank differ")
    if queries != [item["case_id"] for item in stimuli["assisted"]]:
        raise ValueError("Numeric data and packet targets differ")
    patterns = {
        cid: tuple(cases[cid]["judgments"][community]["label"] for community in ("AskCulinary", "Cooking"))
        for cid in bank
    }
    pair = {(left, right): score for left, right, score in data["card_pair_cosines"]}
    eligible = {}
    for query in queries:
        compatible = data["query_card_cosines_after_exclusion"][query]
        median = np.quantile(list(compatible.values()), cfg["floor_q"])
        eligible[query] = {cid: compatible[cid] for cid in sorted(compatible) if compatible[cid] >= median}
    return eligible, patterns, pair


def nominate_ads(eligible, advertisements, count):
    opportunities = [
        (query, card, similarity) for query, row in eligible.items()
        for card, similarity in row.items() if card in advertisements
    ]
    candidates = (
        rows for rows in combinations(opportunities, count)
        if len({row[0] for row in rows}) == len({row[1] for row in rows}) == count
    )
    strongest = min(candidates, key=lambda rows: (
        -sum(similarity for _, _, similarity in rows),
        tuple((query, card) for query, card, _ in rows),
    ))
    return {query: card for query, card, _ in strongest}


def enumerate_options(eligible, patterns, pair, advertisements, anchors, cfg):
    options = []
    for query, row in eligible.items():
        anchor = anchors.get(query)
        allowed = [cid for cid in row if cid not in advertisements or cid == anchor]
        for ids in combinations(allowed, cfg["k"]):
            if anchor is not None and anchor not in ids:
                continue
            if len({patterns[cid][0] for cid in ids}) != 2:
                continue
            contrast = sum(left != right for left, right in (patterns[cid] for cid in ids))
            if contrast > cfg["max_contrast"]:
                continue
            overlaps = [pair[left, right] for left, right in combinations(ids, 2)]
            quality = sum(row[cid] for cid in ids) - cfg["gamma"] * (min(overlaps) + max(overlaps))
            options.append((query, ids, contrast, quality))
    return options


def block_constraint(bank, queries, options, patterns):
    indices = {cid: i for i, cid in enumerate([*queries, *bank])}
    row, col, coefficients = [], [], []
    coverage = len(indices)
    pn = ("permitted", "not_permitted")
    for i, (query, ids, _, _) in enumerate(options):
        for cid in (query, *ids):
            row.append(indices[cid])
            col.append(i)
            coefficients.append(1)
        pn_count = sum(patterns[cid] == pn for cid in ids)
        if pn_count:
            row.append(coverage)
            col.append(i)
            coefficients.append(pn_count)
    matrix = coo_array((coefficients, (row, col)), shape=(coverage + 1, len(options))).tocsc()
    lower = np.r_[np.ones(len(queries)), np.zeros(len(bank)), 1]
    upper = np.r_[np.ones(coverage), np.inf]
    return LinearConstraint(matrix, lower, upper)


def solve(objective, constraints):
    result = milp(
        objective, integrality=np.ones(len(objective)), bounds=Bounds(0, 1),
        constraints=constraints, options={"time_limit": 15.0, "mip_rel_gap": 0.0},
    )
    if not result.success:
        raise RuntimeError(f"Solver failed to certify the plan: {result.message}")
    return np.flatnonzero(result.x > .5)


def order_cards(ids, similarities, pair):
    def key(order):
        redundancy = sum(
            max(pair[tuple(sorted((prior, card)))] for prior in order[:position])
            for position, card in enumerate(order) if position
        )
        relevance = sum(similarities[card] / (position + 1) for position, card in enumerate(order))
        return redundancy, -relevance, order

    return list(min(permutations(ids), key=key))


def replay(data, stimuli):
    cfg = data["method_settings"]
    eligible, patterns, pair = prepare(data, stimuli)
    ads = set(data["advertisement_ids"])
    anchors = nominate_ads(eligible, ads, cfg["min_ads_per_block"])
    options = enumerate_options(eligible, patterns, pair, ads, anchors, cfg)
    constraint = block_constraint(data["bank_ids"], data["query_ids"], options, patterns)
    expected = {case["case_id"]: case["examples_by_method"] for case in stimuli["assisted"]}
    report = {"release": data["release"], "eligible_counts": {
        query: len(cards) for query, cards in eligible.items()
    }, "advertising_anchors": anchors, "feasible_triples": len(options), "policies": {}}
    for policy in ("baseline", "contrast_aware"):
        bonus = cfg[f"lam_{policy}"]
        # The tie-breaking perturbation is smaller than a unit of rounded score. Solve as
        # two integer-valued objectives so the solver sees the tie term at full scale.
        primary = -np.array([round(round(quality + bonus * count, 6) * 1_000_000)
                             for _, _, count, quality in options])
        first = solve(primary, constraint)
        optimum = int(sum(primary[first]))
        score_constraint = LinearConstraint(primary.reshape(1, -1), optimum, optimum)
        ranks = np.arange(len(options))
        selected = solve(ranks, [constraint, score_constraint])
        computed = {}
        for i in selected:
            query, ids, _, _ = options[i]
            computed[query] = order_cards(ids, eligible[query], pair)
        if computed != {query: options_by_arm[policy] for query, options_by_arm in expected.items()}:
            raise ValueError(f"{policy}: regenerated card orders differ from the packet: {computed}")
        report["policies"][policy] = {
            "certified_rounded_objective": -optimum / 1_000_000,
            "tie_index_sum": int(sum(selected)),
            "orders": computed,
            "matches_stimuli": True,
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path, help="instructor ZIP, directory, or stimuli.json")
    parser.add_argument("--numeric-inputs", type=Path, default=Path(__file__).with_name("numeric_inputs.json"))
    args = parser.parse_args()
    numeric_source = args.numeric_inputs.read_bytes()
    stimuli_source = read_stimuli(args.materials)
    report = replay(json.loads(numeric_source), json.loads(stimuli_source))
    report["source_sha256"] = {
        "numeric_inputs.json": sha256(numeric_source).hexdigest(),
        "stimuli.json": sha256(stimuli_source).hexdigest(),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
