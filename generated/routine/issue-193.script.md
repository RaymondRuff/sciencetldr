# Issue #193 — script (routine writer)

**Length:** 10,391 spoken chars (~9.7 min)  
**Episodes cited:** [81, 90]  
**Paper text from:** Publisher PDF staged in the private papers repository for Issue 193 (emailed PDF, 37 pages, 138,881 characters extracted)

| Run | Started (UTC) | Finished (UTC) | Safeguard stops |
|---|---|---|---|
| writer | 2026-12-20T08:10:32Z | 2026-12-20T08:20:00Z | 0 |
| checker | 2026-12-20T11:03:31Z | 2026-12-20T11:30:00Z | 1 |

## Corrections made by the fact-check pass

- Turn 6 spoke four figures in one turn (encoder parameter count, chat model parameter count, triplet count, protein count); the show's budget is at most two per turn, so the two parameter counts were cut and the training scale kept.
- Turn 12 stacked four figures; the post-cut-off half of the test set was moved into Theo's reply so no turn carries more than two, and 'four tenths of its length' was cut as a methods detail nobody can hold while listening.
- Turn 14's 'Three domain experts' was cut as a third figure in the turn; the count still appears where it does work, in the turn about averaging and inter-rater agreement.
- Turn 24 said the category tasks were 'multiple choice from six to eight options'. The paper states the option counts only for catalytic function (seven) and cellular component (six); the ligand-binding and coenzyme lists are in Supplementary Table 5, which is not in the text we have. Replaced with 'a fixed list of categories'.
- Turn 24's 'between ninety-four and ninety-nine percent' was a spoken range on top of two other figures; reduced to 'in the high nineties', which the paper's 0.94 to 0.99 supports.
- Turn 26 described the hardest Enzyme Commission split as enzymes sharing 'at most a tenth of its sequence with training'. The ten percent figure is a sequence-identity clustering threshold, not a fraction of the sequence; restated as sequence identity without the number.
- Turn 30 said only a hundred and eighty-one of the thousand test proteins 'had a structure to dock at all'. The paper reports structures for 206 proteins, of which 181 were compatible with AutoDock's force field; restated as how many could be docked, with the reason given.
- Turn 38 spoke four figures; 'about seven proteins in eight' and 'one in eight' said the same thing twice, so one was cut. The truncation figure of six hundred residues is correct (the paper reports 87.1% of proteins within the limit).
- Added the omitted like-for-like problem in the Gene Ontology comparison: DeepGOPlus and NetGO 3.0 were restricted to the model's closed candidate label set, with predictions outside it not evaluated. The script had passed over this comparison entirely.
- Cut an unverifiable verdict in the first takeaway: 'the first time free text has beaten annotation transfer on expert-scored correctness'. The paper makes no priority claim, and it cites earlier free-form methods and follow-up work since its 2023 preprint. Replaced with the comparison the data support.
- Show notes said the expert panel 'was unblinded'. The paper does not report blinding either way, which is what the dialogue says; the note was corrected to match.
- Setup and framing lines were trimmed throughout to pay for the added Gene Ontology caveat and to bring the episode back inside the spoken-length window; no limitation or explanation of a result was cut.

## Show notes

**[Multimodal large language model enables protein function prediction](https://doi.org/10.1038/s41594-026-01943-z)**

*Nature Structural & Molecular Biology, 2026*

DOI: [10.1038/s41594-026-01943-z](https://doi.org/10.1038/s41594-026-01943-z)

**Question:** Can a multimodal LLM reading an amino acid sequence generate free-text protein function descriptions better than retrieval and category-based methods?

**Answer:** On 700 low-homology test proteins, expert correctness was 1.41/2 versus 0.89 for top-hit BLASTp, but the paper reports no blinding and no inter-rater agreement for that panel, and automated metrics show far narrower gaps.

**Three takeaways**

1. Free-text prediction beat annotation transfer on expert correctness (1.41 vs 0.89) and completeness (1.33 vs 0.86); 55.4% of predictions scored full marks.
2. On five closed-category tasks (0.94-0.99 accuracy and F1) it drew with task-specific classifiers, and with CLEAN on EC numbers; the gain is one model, not accuracy.
3. The AutoDock comparison (fine-tuned model, test-set-tuned threshold, 181 proteins) and the memorisation check (METEOR 0.5-0.9 to training vs 0.16 to truth) are unpersuasive.

---

**Nadia:** Hi, and welcome to Science TLDR. I'm Nadia.

**Theo:** And I'm Theo.

**Nadia:** And today, a technical report in Nature Structural and Molecular Biology: Multimodal large language model enables protein function prediction. You hand the model an amino acid sequence, ask a question in ordinary English, and it writes a paragraph on what that protein does.

**Theo:** Right. So why is that worth ten minutes? Either the paragraph is right, or it reads as though it's right, and those are two different papers. What's the claim underneath?

**Nadia:** It's about the output format. Most function prediction hands you labels from a controlled vocabulary — Gene Ontology terms, Enzyme Commission numbers, UniProt keywords. Flat, by design: they'll tell you a protein is a transferase, and separately that it sits in the mitochondrion, never how the two relate. Prose can.

**Theo:** Mm. And a paragraph is far harder to mark than a label. Okay — what's in the box?

**Nadia:** Three pieces. A protein language model reads the sequence and returns one vector per amino acid. A single linear layer, the adaptor, maps those into the input space of a chat model: Vicuna, fine-tuned from Llama two, mostly held fixed. Training was about one and a half million sequence-prompt-answer triplets from roughly half a million Swiss-Prot proteins.

**Theo:** So the encoder speaks a language the chat model has never heard, and the adaptor is a one-layer phrasebook turning each residue into something it will accept as a word.

**Nadia:** Close. The phrasebook really is one matrix. But the encoder isn't frozen behind it — they fine-tune it too, so the sequence side learns to speak in a way the phrasebook can carry. What stays fixed is mostly the English.

**Theo:** So the protein side does the accommodating. A protein model retrained to produce text, not a chat model prompted cleverly.

**Nadia:** And the central claim is this: one model, steered only by the prompt, describes protein function in free text better than retrieval methods and general chat models — and matches purpose-built classifiers on categories.

**Theo:** Two claims, not equally hard. Take the free-text one. How was it tested?

**Nadia:** Seven hundred held-out proteins, and the selection is stricter than I expected. They capped how much of any test sequence could align to anything in training, and average identity between test and training sequences comes out around a quarter. This isn't a model asked about close relatives of what it saw.

**Theo:** That's real work — plenty of papers evaluate on whatever was left over. And half of those proteins entered Swiss-Prot only after the training cut-off, so their curated entry cannot have been seen. So who marked the paragraphs?

**Nadia:** Domain experts, scoring correctness and completeness out of two against the Swiss-Prot description. On correctness the model averaged one point four one. The strongest baseline — take the top Blast-P hit, copy across its annotation — averaged zero point eight nine.

**Theo:** Oh — out of two, that's a wide gap. But I want that average as something I can picture. What does the middle of the distribution look like?

**Nadia:** Just over half the predictions scored full marks. The rest landed on one or zero, and a one means the right functional category with substantial inaccuracies inside it.

**Theo:** Mm. So the honest sentence is: about half the paragraphs are good, and most of the rest plausible and partly wrong. Whether that's useful or hazardous depends on whether the reader can tell which they have. Were the experts blinded to which system wrote which?

**Nadia:** The paper doesn't say so. And it gives the three scores averaged rather than any agreement statistic, so we can't see where they disagreed. What it does describe is the rubric, and an instruction that where a prediction went beyond the reference, the expert had to check it against external databases. Good procedure. Not blinding.

**Theo:** And the automated metrics? Those don't care who wrote what.

**Nadia:** They don't, and here it gets awkward. On word-overlap and embedding-similarity scores the model leads every baseline, but the margin over Blast-P is a few hundredths. So the panel sees a wide gap and the automatic metrics a narrow one.

**Theo:** Hmm. Then which one is measuring the thing we care about? I can argue it either way.

**Nadia:** I'd lean on the humans, but not confidently. Word overlap can't separate a sentence naming the right substrate from one naming the wrong one — same vocabulary, opposite meaning — so small differences there are near-uninformative. They did add a Claude model scoring on the same rubric, whose rankings tracked the panel's; they call it a consistency check, not expert review.

**Theo:** Okay. Second claim. The categories.

**Nadia:** Five tasks from UniProt: catalytic class, ligand binding, coenzyme interaction, biological process, cellular location. A thousand test proteins each, and the model picks from a fixed list of categories rather than writing prose. Accuracy and F-one land in the high nineties, well ahead of G-P-T-four. Against classifiers trained for each task individually, it's a draw.

**Theo:** Then let's say what that result is, because the framing wants me to hear better. It isn't better. It's level with the specialists, with one model instead of five — worth something, since maintaining five pipelines is a real cost, but a claim about engineering effort, not accuracy.

**Nadia:** Agreed, and close to how the authors put it. The Enzyme Commission comparison has the same shape: against Clean, built for that job alone, they come out level — and at the hardest split, where test and training enzymes share the least sequence identity, Clean is a shade ahead.

**Theo:** Which they report rather than bury. So what's the comparison you'd throw out?

**Nadia:** The docking one. They set the model against AutoDock on whether a protein binds a nucleotide or S-adenosyl methionine, and win by a lot — a weighted F-one of about a third for the docking, better than three quarters for the model.

**Theo:** Hold on. AutoDock is a physics scoring function built to rank poses, not a yes-no classifier. And the model was fine-tuned on exactly those two tasks first, wasn't it?

**Nadia:** It was. And the energy cutoff turning a docking score into a yes or no was chosen by scanning for whichever value performed best, on the same proteins it was then scored on. Plus only a hundred and eighty-one of the thousand test proteins could be docked at all; the rest had no usable structure.

**Theo:** So it's a trained model against an untrained one, whose single free parameter was tuned in-sample. I don't think it carries information, and the paper reads stronger without it.

**Nadia:** One more analysis I'd push on: the memorisation check. For each prediction they find its closest match anywhere in the training descriptions and score the similarity. Those sit mostly between a half and nine tenths, read by the authors as generating rather than reciting.

**Theo:** Hmm. But the same family of score, against the correct answer, came out around zero point one six. So a prediction resembles something the model saw in training far more closely than it resembles the right answer for the protein in front of it. Is that fair?

**Nadia:** Partly, and carefully. One is a maximum over every training description; the other a single reference. A maximum always runs higher, so it isn't a clean contradiction. But the analysis can't carry the conclusion hung on it: that close a resemblance to your nearest training example is not obviously evidence of not memorising.

**Theo:** Fine. And the claim that it turns up things the database doesn't have?

**Nadia:** Nearly a quarter of test proteins, they report, came back with biologically valid information beyond the reference annotation. Two are worked through properly, and the reasoning is good — a fungal transcription factor assigned to fusaric acid biosynthesis, from its domain content and the cluster it sits in. But that's two examples, and the quarter comes from the same panel.

**Theo:** Anything smaller that still matters?

**Nadia:** Two. Sequences are truncated at six hundred residues, so roughly one protein in eight is read only in part, and what's dropped is the tail end rather than a random slice. And the chat model underneath is a twenty twenty-three release — this work first appeared as a preprint that year — so the general-purpose comparison is to the chat models of then.

**Theo:** One more comparison I'd flag. They also test against the established Gene Ontology predictors — and to make that comparison work, they restrict those tools to the same short candidate list the model chooses from.

**Nadia:** Which the authors state plainly. But it changes what the result means: those tools are built to range over the whole ontology and rank their confidence, and scored inside a closed list, with anything outside it discarded, they're marked on a task they weren't built for.

**Theo:** That connects to something we keep walking into. Episode eighty-one, the blinded antibody benchmark, and episode ninety, the twelve thousand designed binders. In both, what decided the result was the validation layer, not the model — in ninety, every confidence score the field ranks designs by predicted nothing. Here it's the mirror image: a model probably good, scored by its own authors.

**Nadia:** Mm. And in both directions the fix is the same: somebody outside the authors' building holding the answer key.

**Theo:** Three takeaways. One: for describing function in free text from sequence alone, expert scoring puts this ahead of copying the nearest Blast-P hit — one point four one against zero point eight nine, out of two — on a test set built for low homology. That's the real result, judged by a panel the authors assembled.

**Theo:** Two: on the closed-category tasks it draws with purpose-built classifiers rather than beating them, so the win is one model doing five jobs — a claim about cost, not accuracy. Three: the docking comparison and the memorisation check are the pieces I wouldn't carry forward. One is a trained model against an untuned baseline; the other doesn't support what it's asked to.

**Nadia:** What would move me: the same panel, blinded, with an agreement statistic. Better still, run it forwards — record predictions for proteins nobody has curated, and score them when Swiss-Prot catches up.

**Theo:** Mine's blunter. Enter it in the community function-prediction challenge. Until then I'll believe the free-text result is real, and I won't believe the size of it.

**Nadia:** One last piece of context: the author list includes two companies alongside the universities, worth knowing when a benchmark is designed and scored in-house. That was Nature Structural and Molecular Biology, twenty twenty-six. Thanks for listening.
