# Do contrast-aware worked examples help people apply subreddit rules to new replies?

**Xristopher Aliferis · University of Waterloo · CS 889 · Fall 2026**

[Read the paper (PDF)](paper/paper.pdf) · [Watch the walkthrough (3:25)](media/walkthrough.mp4) · [Read the transcript](media/transcript.txt)

“Pour 200 mL from the AsterJar jug” identifies the jug in the question. “I would choose AsterJar storage containers” recommends a brand. Under the rules shown in this study, AskCulinary permits the first reply and rejects the second. Cooking permits both. With room for only three worked examples, does showing more of these disagreements help people judge a new reply on their own?

[![Three examples from the walkthrough. Both communities permit the first two replies. Only Cooking permits the brand recommendation on the third card.](media/preview.jpg)](media/walkthrough.mp4)

## Try the experiment

From the repository root, run the fictional walkthrough with **Python 3.9 or later**. It uses the standard library.

```sh
python3 study video
```

Open the local address printed in the terminal. Use the two **Flour** controls to switch policies and watch the middle card change. **Jump to Part 2** shows what participants saw when the examples disappeared. Press Ctrl+C in the terminal to stop.

To try the full study with its actual cases, start one of these commands. Choose **Open preview** and leave the access code blank. [Study interface and controls](study/README.md)

| Condition | Launch command |
| --- | --- |
| Relevance-and-diversity baseline | `python3 study --as-administered` |
| Contrast-aware selection | `python3 study contrast --as-administered` |

## Experiment and findings

Participants applied both communities’ rules to each reply. After two practice cases, they judged six replies with examples and twelve new replies with only the written rules. Both policies selected three cards per assisted reply from the same 38-example bank. The contrast-aware policy gave additional weight to examples where the communities’ reference judgments differed.

| Measure | Baseline | Contrast-aware |
| --- | ---: | ---: |
| Participants in the main comparison | 5 | 6 |
| Selected examples with different community verdicts | 6 of 18 | 10 of 18 |
| Mean accuracy with examples visible | 95.0% | 79.2% |
| Mean accuracy on new replies, with examples removed | 90.8% | 85.4% |

The contrast-aware policy exposed participants to four more disagreements. Its estimated effect on transfer accuracy was **−5.4 percentage points**, with an approximate 95% Welch interval of **−21.7 to +10.9**. The interval includes effects in both directions. The exact randomization test used the eight participants in the complete assignment block (two-sided *p* = .257). Accuracy measures agreement with one reviewer’s reference judgments on these fixed cases. [Methods and results, §§5–6](paper/paper.pdf)

## Reproduce the example selections

```sh
python3 verification/check_materials.py materials
```

This checks the case inventory, reference judgments, and assigned examples using the standard library. To run the optimization itself, follow the [selector replay instructions](verification/README.md). The replay uses stored cosine similarities and checks all twelve ordered triples against the assignments shown in the study.

## Research artifacts

| Artifact | Contents |
| --- | --- |
| [Paper and editable source](paper/README.md) | Submitted PDF, LaTeX, figures, build instructions and course AI-use disclosure |
| [Study materials](materials/README.md) | All 58 constructed cases, displayed rules, assigned examples and reference judgments |
| [Questionnaire](materials/questionnaire.md) | Background and exit questions with the displayed response options |
| [Study software](study/README.md) | The full participant flow in both conditions and the fictional walkthrough |
| [Video](media/walkthrough.mp4) | Narrated demonstration with [English captions](media/walkthrough.en.srt) and a [timestamped transcript](media/transcript.txt) |
| [Verification](verification/README.md) | Case checker, selector, numerical inputs and expected output |

The paper reports the human-study results. The repository supports reproducing the materials and example selections. Individual response records, participant transcripts, and contact details remain in restricted study storage.
