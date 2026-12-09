# Same Comment, Different Community

This is the local preview of the original study interface. Use Python 3.9 or later. From the repository root, choose one command, open the printed address in your browser, and press Ctrl+C in the terminal when finished. On Windows, `py -3` can replace `python3`.

| Experience | Command |
| --- | --- |
| Full study with baseline examples | `python3 study --as-administered` |
| Full study with contrast-aware examples | `python3 study contrast --as-administered` |
| Short walkthrough using the video's fictional replies | `python3 study video` |

## Full study preview

Choose **Open preview** and leave the session code blank. Read the information, acknowledge it, and complete the background questions. Both conditions give you two practice replies, six assisted replies with three worked examples apiece, twelve transfer replies with the rules available, and an optional exit questionnaire. For each reply, judge each community separately and enter your confidence or skip.

The launch command fixes the condition so you can try each one. The original study assigned participants to conditions. The preview runs on loopback, keeps test responses in memory, and clears them when you stop the process.

`--as-administered` selects the information letter and debrief displayed during data collection. Omitting the flag selects the later reading copies. Add `--profile shared_windows` to a full-study command to view the alternate delivery profile. Section 5 of the paper describes the procedure participants actually received. [Final paper](../paper/paper.pdf)

## Fictional walkthrough

Use the two **Flour** controls to compare the middle example in the baseline and contrast-aware displays. Save both judgments to continue to the vinaigrette reply, or select **Jump to Part 2** for a mixing-bowl reply without example cards. These fictional fixtures were created for the video and sit outside the study pool. The walkthrough discards judgments as it advances.

The full preview uses the submitted case bank. The separate [verification scripts](../verification/README.md) reproduce the example selections from the saved similarities.
