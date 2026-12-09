# Reproduce the example selections

Both policies select three worked examples for each of six assisted targets. The baseline uses relevance and diversity. The contrast-aware policy adds a bonus for a card on which the two communities give different verdicts. The scripts below reproduce which examples were selected and in what order.

Run the commands from the repository root.

## Check the study materials

The checker uses the Python standard library and reads the [case data](../materials/stimuli.json) and [reference judgments](../materials/instructor_reference_key.md).

```sh
python3 verification/check_materials.py materials
```

The JSON report checks 58 cases, including 38 bank cases. Each policy selected 18 distinct cards. The baseline assigned six cards with differing community judgments and the contrast-aware policy assigned ten.

## Replay both policies

The following environment was tested with Python 3.10.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r verification/requirements.txt
python verification/replay_selector.py materials
```

The replay reads the [saved cosine similarities and eligibility-filtered candidates](numeric_inputs.json). It solves the allocation problem for both policies and verifies the six ordered triples for each against the study materials. A successful run prints `matches_stimuli: true` for each policy and exits with status 0. The [expected output](expected_selections.json) includes the triples and source-file hashes.

The release supports replay from saved similarities. Recomputing the original embeddings and checking the upstream scenario-family exclusions require additional inputs. The scripts operate on cases and answer keys. Participant responses are outside their scope.
