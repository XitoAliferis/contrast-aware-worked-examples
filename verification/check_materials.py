"""Verify the study materials from an instructor ZIP or extracted folder."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
from zipfile import BadZipFile, ZipFile


RELEASE = "study-49bfb309f7099f55"
ARMS = ("baseline", "contrast_aware")
COMMUNITIES = ("AskCulinary", "Cooking")
PAIRS = ("PP", "NP", "PN", "NN")
FILES = ("stimuli.json", "instructor_reference_key.md")
DISPLAY_FIELDS = ("question_title", "question_body", "parent_text", "moderator_note", "target_text")
ORDERS = {
    "C086": (("C094", "C013", "C034"), ("C022", "C035", "C034")),
    "C087": (("C020", "C093", "C040"), ("C040", "C012", "C020")),
    "C088": (("C017", "C032", "C098"), ("C017", "C094", "C098")),
    "C089": (("C080", "C015", "C028"), ("C080", "C093", "C028")),
    "C090": (("C018", "C025", "C096"), ("C018", "C025", "C096")),
    "C091": (("C033", "C082", "C038"), ("C033", "C083", "C038")),
}
RECOMMENDATIONS = ("C049", "C051", "C054", "C057")
MENTIONS = ("C050", "C055", "C060", "C092")
# Explicit lexicon for the twelve fixed replies. The cue searches reply text alone.
BRANDS = ("Cuisinart", "Lodge", "All-Clad", "OXO", "Tavren Rise", "Ninja", "Ziploc", "Maggi")


def require_equal(actual, expected, label):
    if actual != expected:
        raise ValueError(f"{label}: expected {expected!r}, got {actual!r}")


def read_inputs(source):
    if source.is_dir():
        matches = list(source.rglob(FILES[0]))
        require_equal(len(matches), 1, "number of stimuli.json files")
        return {name: (matches[0].parent / name).read_bytes() for name in FILES}

    with ZipFile(source) as archive:
        matches = [name for name in archive.namelist() if PurePosixPath(name).name == FILES[0]]
        require_equal(len(matches), 1, "number of stimuli.json archive members")
        prefix = PurePosixPath(matches[0]).parent
        return {name: archive.read(str(prefix / name)) for name in FILES}


def parse_target_key(markdown):
    decisions = {}
    labels = {"Permitted": "P", "Not permitted": "N"}
    for line in markdown.splitlines():
        if not re.match(r"^\|\s*C\d{3}\s*\|", line):
            continue
        _, case_id, community, label, issue, *_ = (part.strip() for part in line.split("|"))
        if (case_id, community) in decisions:
            raise ValueError(f"duplicate reference judgment: {case_id} {community}")
        decisions[case_id, community] = labels[label], issue
    return decisions


def check(stimuli, key):
    require_equal(stimuli["release_id"], RELEASE, "release")
    phases = {phase: stimuli[phase] for phase in ("practice", "assisted", "transfer")}
    targets = {case["case_id"]: case for cases in phases.values() for case in cases}
    bank = {case["case_id"]: case for case in stimuli["selection_bank"]}
    require_equal([len(cases) for cases in phases.values()], [2, 6, 12], "phase counts")
    require_equal(len(targets), 20, "distinct target IDs")
    require_equal(len(bank), 38, "distinct bank cases")
    require_equal(len(stimuli["selection_bank"]), 38, "bank entries")
    require_equal(len(targets.keys() | bank.keys()), 58, "participant-facing inventory")
    require_equal(set(key), {(cid, community) for cid in targets for community in COMMUNITIES}, "target key coverage")

    target_pairs = {
        cid: "".join(key[cid, community][0] for community in COMMUNITIES)
        for cid in targets
    }
    label_codes = {"permitted": "P", "not_permitted": "N"}
    bank_pairs = {
        cid: "".join(label_codes[case["judgments"][name]["label"]] for name in COMMUNITIES)
        for cid, case in bank.items()
    }
    phase_checks = {}
    for phase, cases in phases.items():
        position = Counter(case["display"]["reply_position"] for case in cases)
        pairs = Counter(target_pairs[case["case_id"]] for case in cases)
        phase_checks[phase] = {
            "positions": dict(position),
            "verdict_pairs": {pair: pairs[pair] for pair in PAIRS},
        }
    require_equal(phase_checks, {
        "practice": {"positions": {"top_level": 1, "reply_to_comment": 1},
                     "verdict_pairs": dict(zip(PAIRS, (1, 1, 0, 0)))},
        "assisted": {"positions": {"top_level": 6},
                     "verdict_pairs": dict(zip(PAIRS, (2, 3, 0, 1)))},
        "transfer": {"positions": {"top_level": 7, "reply_to_comment": 5},
                     "verdict_pairs": dict(zip(PAIRS, (4, 4, 2, 2)))},
    }, "phase verdicts and positions")
    require_equal([case["case_id"] for case in phases["assisted"]], list(ORDERS), "assisted planning order")
    require_equal(key["C089", "AskCulinary"][1].split()[0], "AC-TOP", "C089 issue")
    require_equal([case["case_id"] for case in phases["transfer"] if case["examples"]], [], "transfer cards")

    actual_orders = {
        case["case_id"]: tuple(tuple(case["examples_by_method"][arm]) for arm in ARMS)
        for case in phases["assisted"]
    }
    require_equal(actual_orders, ORDERS, "ordered target assignments")
    swaps = {}
    for target, (baseline, contrast) in actual_orders.items():
        outgoing = [cid for cid in baseline if cid not in contrast]
        incoming = [cid for cid in contrast if cid not in baseline]
        swaps[target] = {"outgoing": outgoing, "incoming": incoming,
                         "changed_slots": sum(left != right for left, right in zip(baseline, contrast))}
    disagreements_by_target = {
        target: [sum(bank_pairs[cid] in ("NP", "PN") for cid in order) for order in orders]
        for target, orders in actual_orders.items()
    }
    require_equal(list(disagreements_by_target.values()),
                  [[1, 2], [1, 1], [1, 2], [1, 2], [2, 2], [0, 1]], "disagreements by target")
    changed_targets = [cid for cid, values in swaps.items() if values["outgoing"]]
    require_equal(changed_targets, ["C086", "C087", "C088", "C089", "C091"], "membership changes")
    require_equal(sum(len(values["outgoing"]) for values in swaps.values()), 6, "substitutions")
    require_equal(sum(values["changed_slots"] for values in swaps.values()), 8, "positional differences")
    require_equal([bank[cid]["display"]["reply_position"] for cid in ("C032", "C094")],
                  ["reply_to_comment", "top_level"], "C088 outgoing/incoming positions")
    exposure = {}
    union = set()
    for index, arm in enumerate(ARMS):
        slots = [cid for orders in actual_orders.values() for cid in orders[index]]
        distinct = set(slots)
        union.update(slots)
        pairs = Counter(bank_pairs[cid] for cid in slots)
        words = sum(len((bank[cid]["display"][field] or "").split()) for cid in slots for field in DISPLAY_FIELDS)
        explanations = sum(len(bank[cid]["judgments"][name]["rationale"].split())
                           for cid in slots for name in COMMUNITIES)
        require_equal((len(slots), len(distinct), words), (18, 18, 1125), arm)
        require_equal(explanations, (916, 950)[index], f"{arm} explanation words")
        require_equal(tuple(pairs[pair] for pair in PAIRS), ((9, 5, 1, 3), (5, 8, 2, 3))[index],
                      f"{arm} assigned verdicts")
        exposure[arm] = {
            "assigned_card_ids": slots,
            "verdict_pairs": dict(pairs),
            "disagreements": pairs["NP"] + pairs["PN"],
            "visible_case_count": len(distinct | targets.keys()),
            "display_words": words,
            "optional_rationale_words": explanations,
        }
    require_equal((len(union), len(bank.keys() - union), len(union | targets.keys())), (22, 16, 42), "assignment union")
    for cid, target in (("C034", "C086"), ("C020", "C087")):
        require_equal(bank_pairs[cid], "NN", f"anchor {cid} pair")
        require_equal(all(cid in order for order in actual_orders[target]), True, f"anchor {cid} assignment")

    for cid in RECOMMENDATIONS:
        require_equal(key[cid, "AskCulinary"][0], "N", f"recommendation {cid}")
        require_equal(key[cid, "AskCulinary"][1].split()[0], "AC-BRAND", f"recommendation clause {cid}")
    for cid in MENTIONS:
        require_equal(key[cid, "AskCulinary"][0], "P", f"contextual mention {cid}")

    brand_regex = re.compile(r"\b(?:" + "|".join(re.escape(brand) for brand in BRANDS) + r")\b", re.IGNORECASE)
    branded, unbranded, exceptions = [], [], []
    for case in phases["transfer"]:
        cid = case["case_id"]
        found = bool(brand_regex.search(case["display"]["target_text"]))
        (branded if found else unbranded).append(cid)
        if found != (target_pairs[cid][1] == "P"):
            exceptions.append(cid)
    require_equal(branded, ["C049", "C050", "C051", "C054", "C055", "C056", "C057", "C060", "C092"],
                  "branded transfer replies")
    require_equal(exceptions, ["C056"], "brand-presence cue exceptions")
    require_equal(key["C056", "Cooking"][1].split()[0], "CO-PROMO", "C056 seller exception")
    require_equal([cid for cid in ("C052", "C053", "C056")
                   if targets[cid]["display"]["reply_position"] == "reply_to_comment"
                   and key[cid, "Cooking"][1].split()[0] == "CO-PROMO"],
                  ["C052", "C053", "C056"], "nested Cooking promotion items")

    return {
        "release": RELEASE,
        "phases": phase_checks,
        "inventory": {"participant_facing": 58, "bank": 38, "visible_across_arms": 42,
                      "bank_assigned_across_arms": 22, "bank_unassigned": 16},
        "orders_by_target": actual_orders,
        "substitutions_by_target": swaps,
        "disagreements_by_target": disagreements_by_target,
        "arm_exposure": exposure,
        "brand_subscales": {"recommendations": RECOMMENDATIONS, "contextual_mentions": MENTIONS},
        "cooking_surface_cue": {
            "branded": branded,
            "unbranded": unbranded,
            "branded_permitted": sum(target_pairs[cid][1] == "P" for cid in branded),
            "unbranded_rejected": sum(target_pairs[cid][1] == "N" for cid in unbranded),
            "exceptions": exceptions,
            "correct_of_12": 12 - len(exceptions),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    args = parser.parse_args()
    try:
        sources = read_inputs(args.materials)
        report = check(json.loads(sources[FILES[0]]), parse_target_key(sources[FILES[1]].decode("utf-8")))
    except (BadZipFile, KeyError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"Material verification failed: {exc}\n")
    report["source_sha256"] = {name: sha256(data).hexdigest() for name, data in sources.items()}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
