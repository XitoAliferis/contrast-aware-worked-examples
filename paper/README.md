# Final paper

[Read the submitted PDF](paper.pdf) · [Open the LaTeX source](source/main.tex) · [Read the course AI-use disclosure](ai-use-disclosure.txt)

**Do Contrast-Aware Worked Examples Help People Apply Subreddit Rules to New Replies?**  
*A Fixed-Budget Comparison of Two Worked-Example Selection Policies*  
Xristopher Aliferis, University of Waterloo, December 2026.

## Build

From the repository root, use Tectonic with the ACM `acmart` class and its font packages available.

```sh
cd paper/source
tectonic main.tex
```

The command writes `main.pdf` beside the source. The submitted PDF is preserved separately as `paper/paper.pdf`. The source directory includes the paper figures and the font files it references. The fonts’ notices and provenance are in [fonts](source/fonts/).
