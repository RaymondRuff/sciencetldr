**[Multimodal large language model enables protein function prediction](https://doi.org/10.1038/s41594-026-01943-z)**

*Nature Structural & Molecular Biology, 2026*

DOI: [10.1038/s41594-026-01943-z](https://doi.org/10.1038/s41594-026-01943-z)

**Question:** Can a multimodal LLM reading an amino acid sequence generate free-text protein function descriptions better than retrieval and category-based methods?

**Answer:** On 700 low-homology test proteins, expert correctness was 1.41/2 versus 0.89 for top-hit BLASTp, but the paper reports no blinding and no inter-rater agreement for that panel, and automated metrics show far narrower gaps.

**Three takeaways**

1. Free-text prediction beat annotation transfer on expert correctness (1.41 vs 0.89) and completeness (1.33 vs 0.86); 55.4% of predictions scored full marks.
2. On five closed-category tasks (0.94-0.99 accuracy and F1) it drew with task-specific classifiers, and with CLEAN on EC numbers; the gain is one model, not accuracy.
3. The AutoDock comparison (fine-tuned model, test-set-tuned threshold, 181 proteins) and the memorisation check (METEOR 0.5-0.9 to training vs 0.16 to truth) are unpersuasive.
