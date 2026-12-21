# Issue #195 — script (routine writer)

**Length:** 10,390 spoken chars (~9.7 min)  
**Episodes cited:** [54, 88, 92]  
**Paper text from:** PubMed Central PMC13885708, staged in the papers repository (mAbs, doi 10.1080/19420862.2026.2777033)

| Run | Started (UTC) | Finished (UTC) | Safeguard stops |
|---|---|---|---|
| writer | 2026-12-21T08:10:33Z | 2026-12-21T08:16:30Z | 0 |
| checker | 2026-12-21T11:04:33Z | 2026-12-21T11:20:00Z | 0 |

## Corrections made by the fact-check pass

- Nadia said the two leads 'don't bind the off-target cells at all inside the tested range'; the paper reports only that the LAG3-negative CD8 curves never reached an EC50 below 100 micrograms per millilitre, which is not absence of binding — restated as a floor.
- The >99-fold selectivity floor was attributed to both leads; the paper gives >99.3-fold for YF319 but >64.4-fold for YF339 (Supplementary Table 3) — both floors now given separately in the dialogue and the show notes.
- Nadia said the non-target populations were 'all statistically untouched' in vivo; the paper says only that YF319 and YF339 had 'limited effects' on LAG3-negative CD8, LAG3-positive CD4 and FOXP3-positive Treg cells — restated and attributed to the authors.
- The verdict claimed priority for avidity-based selection of activated T cells 'rather than tumour cells'; the paper's own discussion cites a CD25 x TIGIT bispecific depleting intratumoral Tregs on the same logic, so the referent fails — verdict narrowed to the compartment and to the affinity series, which is checkable.
- Theo asserted that 'everyone benchmarks against the parental molecule; almost nobody shows the whole affinity series' — a claim about the field the paper does not support; recast as what he personally does not usually get to see.
- Theo's 'a dose response in a patient covers more than that' invented a clinical exposure range; changed to a dosing range in vivo.
- Takeaway turn carried four spoken figures (fourteen-fold, ninety-nine-fold, twenty-seven, four weeks) against a limit of two; split into two turns and the storage duration cut to words.
- Depletion turn carried three figures; the CD14-depletion result is now given as a modest loss of potency rather than a third value.
- Takeaway three credited retained antigen binding across all twenty-seven molecules; Figure 4F shows the storage binding data for the YF311-YF319 series only, so 'binding' was dropped from the dialogue and qualified in the show notes.
- Show notes claimed >95% monomer purity after accelerated storage for the whole panel; the paper reports most clones above 95 percent with a small subset at 90-95 percent.

## Show notes

**[Generation and optimization of anti-CD8α/LAG3 bispecific antibodies for selective depletion of activated CD8+ T cells](https://doi.org/10.1080/19420862.2026.2777033)**

*mAbs, 2026*

DOI: [10.1080/19420862.2026.2777033](https://doi.org/10.1080/19420862.2026.2777033)

**Question:** Can weakening the CD8α arm of a CD8α×LAG3 bispecific make it deplete LAG3+ CD8 T cells while sparing LAG3− ones?

**Answer:** Yes in vitro and in PBMC-engrafted NSG mice; the parental bispecific was never tested in vivo.

**Three takeaways**

1. Selectivity is kinetic, not architectural: two arms gave 14.4-fold EC50 separation; off-rate tuning gave >99.3-fold (YF319) and >64.4-fold (YF339) — floors, as the LAG3− curves never reached an EC50 below 100 µg/mL.
2. The cost is a ~100-fold binding-potency loss (EC50 0.01 → 1.01 µg/mL), largely absent in effector-dependent depletion (EC50 0.019 µg/mL).
3. Developability held across all 27 bsAbs: Tm1 66–67°C, most clones >95% monomer (a subset 90–95%) after 4 weeks at 40°C, cynomolgus cross-reactivity retained. >90% binding retention after storage was shown only for YF311–YF319 (Fig. 4F).

---

**Nadia:** Hi, and welcome to Science TLDR. I'm Nadia.

**Theo:** And I'm Theo.

**Nadia:** It's the Monday episode, so we're paired with this week's digest, and this was the paper that came out on top of it. It's in mAbs, from Tsuji and colleagues: generation and optimization of anti-C-D-eight-alpha-by-L-A-G-three bispecific antibodies for selective depletion of activated C-D-eight T cells. An antibody with two different arms, built to kill one subset of T cell and spare its neighbours.

**Theo:** Okay. Papers promising selectivity are not rare. Give me the honest version of why this one is worth ten minutes — the target pair, or how they got there?

**Nadia:** How they got there. The engineering move is to make one of the two arms deliberately worse. Not better — worse. And the paper's real content is the ladder: a graded series of weakened arms, with what each rung costs and buys.

**Theo:** Hm. That's the opposite of the reflex. Set it up — why would anyone want a weaker binder?

**Nadia:** Because of what they're trying to separate. In autoimmune disease, activated killer T cells do real tissue damage — perforin, granzymes, interferon gamma — so depleting them is an obvious idea. But C-D-eight is a lineage marker. Hit it and the naive and antiviral memory cells go too, which is the compartment you want left standing.

**Theo:** Right, so the marker tells you what the cell is, not what it's doing.

**Nadia:** Exactly. So they add a second marker that does report state: L-A-G-three, an inhibitory checkpoint receptor that goes up on T cells after they've been activated or chronically stimulated. So: one arm against C-D-eight-alpha, one against L-A-G-three, in an asymmetric antibody engineered so the four chains pair correctly, with a sugar stripped off the Fc to make the killing function stronger.

**Theo:** So the logic is an and-gate. Both marks, you bind; one, you don't. [thoughtful] Except an antibody isn't a gate, it's two binding equilibria stapled together. If the C-D-eight arm is good enough on its own, it opens on every C-D-eight cell and the second arm is decoration. Is that where the parental molecules landed?

**Nadia:** That's precisely where they landed, and the authors say so. The first three molecules bind both antigens at once, cross-react with cynomolgus monkey, and do prefer the double-positive cells. But on activated human blood cells, the one the lead came from separates target from non-target by about fourteen-fold. Preference, not discrimination.

**Theo:** Fourteen-fold sounds like something until you ask what it has to survive. A dosing range in vivo can cover more than that on its own. So what's the claim they go after?

**Nadia:** That the selectivity isn't set by having two arms. It's set by the kinetics of the weaker one — how fast it lets go. So they went into the third hypervariable loop of the C-D-eight binder, picked positions by homology modelling rather than scanning everything, and saturated them, discarding substitutions that would have created chemical liabilities later. They ranked by off-rate and kept eight variants spanning up to about a hundredfold weaker binding. Nothing came out stronger.

**Theo:** Hold on, I want to be careful about what 'weaker' means here. There are two ways to lower an affinity. You can make the thing harder to grab, or you can make it easier to drop. Those read the same on a K-D and behave completely differently on a cell surface. Which one did they get?

**Nadia:** Easier to drop — the affinity loss is mostly off-rate, which is what they selected for. And that's the mechanism. A weak contact with C-D-eight alone falls apart before anything happens; add a second contact with L-A-G-three on the same cell and the molecule stays put. The authors' framing is that the best arm was not the tightest, but the one that binds stably only when both antigens are there.

**Theo:** So it's less a logic gate than a seatbelt with one broken buckle — it only holds if the other one clicks in too. Is that the shape of it?

**Nadia:** That's the shape of it, with one correction: nothing clicks. Both ends let go constantly. It's a race between the second arm finding its antigen and the first one releasing — which is why L-A-G-three density matters as much as the arm's affinity.

**Theo:** Mm. Okay — the ladder. Does the selectivity actually track the rung?

**Nadia:** It does. Every tuned arm crossed with every checkpoint arm. As the C-D-eight arm weakens, binding to the single-positive killer T cells falls away while binding to the double-positive cells is largely held. For both leads the off-target curve never reached its midpoint inside the tested range, so the separation is only ever a floor — past ninety-nine-fold for one of them, past sixty-four for the other.

**Theo:** Credit where it's due: that's the comparison I usually don't get. One clever design next to the parental molecule, and no way to see which rung the selectivity came from. [thoughtful] But the price is somewhere. Where?

**Nadia:** In potency, and it's large. On the same binding assay, the concentration needed to half-saturate the target cells moves about a hundredfold, up to roughly one microgram per millilitre for the tuned lead. The authors flag the trade-off, and say plainly that a short binding assay shouldn't be read as the concentration you'd need in a body.

**Theo:** Fair caveat, but it leaves the window undefined. And binding isn't the endpoint anyway — these things are supposed to kill. What happens when you let the effector cells in?

**Nadia:** The window reopens, which surprised me. In activated blood cells with their own killer cells present, the two leads deplete the target population with half-maximal effect around twenty nanograms per millilitre. That's fifty-fold below where the binding curve sat. They repeated it with the monocytes stripped out and the depletion held, with only a modest loss of potency, so the killing is effector-dependent but not monocyte-dependent.

**Theo:** Good — and the reporter assay alone wouldn't have told us that. A luciferase readout for Fc receptor engagement is not cell death. They ran the real one. So: in vivo?

**Nadia:** Human blood cells transplanted into an immune-deficient mouse, where the foreign environment activates them and turns L-A-G-three on. One intravenous dose, blood read twenty-four hours later, five mice a group. Both leads strip out the double-positive cells at every dose but the lowest, and the authors report only limited effects on the negative killer cells, the helper cells and the regulatory T cells. A conventional single-arm anti-L-A-G-three antibody, run alongside, takes out the helper and regulatory cells too.

**Theo:** Okay, but look at that comparison. The single-arm antibody is the wrong comparator for the paper's own claim. The claim is that affinity tuning did the work, and the molecule that tests it is the parental bispecific, the leaky one, in that same mouse. That experiment isn't here. So in vivo we have selectivity versus a monospecific; the tuning argument rests entirely on the dish.

**Nadia:** Yes. That's the gap I'd most want closed, and it would have been four more groups. One other thing in that panel — the single-arm antibody drove a big rise in soluble L-A-G-three in plasma and the bispecifics didn't, which hints they're less prone to being mopped up by shed antigen. The authors call that observation's significance unclear, which is the right word.

**Theo:** What about the model itself? Foreign-environment activation isn't autoimmunity.

**Nadia:** The authors list it among their limitations, and they're explicit: the foreign-environment activation drives unusually high frequencies, so the L-A-G-three density here may not look like anything in a patient. And it's blood only, one dose — nothing on inflamed tissue, on whether the cells come back, or on repeat dosing.

**Theo:** And the one the marker can't escape. L-A-G-three goes up on any recently activated killer T cell — including the ones clearing a virus.

**Nadia:** The authors say that outright, and say they did not establish that antiviral responses are preserved. Which is honest, and it's the central safety question — the pitch is sparing protective immunity, and what's shown is sparing a phenotype, not a function.

**Theo:** This connects across several episodes. In episode eighty-eight, the receptor-degrading bispecifics, weakening the transferrin-receptor arm kept the degradation and removed the collateral — same arithmetic, different target. And episode fifty-four, the synapse-gated trispecific engagers, left exactly this paper's question open: can a gating claim be separated from plain affinity attenuation by matched controls?

**Nadia:** And this is the closest answer we've had: in dishes, attenuation is most of the effect. There's a contrast with episode ninety-two too, the myeloid-selective interleukin ten agonist — that selectivity rode on a two- to eighteen-fold density difference between cell types. Here a mark is either on the cell or it isn't, which is a much more forgiving gate.

**Theo:** [thoughtful] Alright. Three takeaways. One: the selectivity is kinetic, not architectural — two arms gave about fourteen-fold, and loosening one arm's grip pushed it past ninety-nine, so the gate is the off-rate. Two: the cost is a large loss of binding potency that mostly disappears once real effector cells are present, which means binding ratios are the wrong currency here and depletion assays are the right one.

**Theo:** Three: developability came through intact across all twenty-seven molecules — melting temperature, charge and monomer purity mostly held through accelerated storage, and monkey cross-reactivity survived the affinity drop.

**Nadia:** I'd add the verdict. The authors call this one of the first uses of avidity-based selection to eliminate activated killer T cells, and I'd hold that to the compartment rather than the trick — their own discussion cites a bispecific that depletes regulatory T cells inside tumours on the same logic. What's new here is the series: you can see which rung the selectivity comes from instead of being handed one clone. What it is not is evidence about a disease.

**Theo:** Agreed. What I'd watch for is the parental bispecific in that mouse, next to the tuned one. Without it the headline mechanism is a dish result with an in vivo photograph attached.

**Nadia:** And mine is a recall response — challenge the animals, or show the memory compartment is functionally intact after depletion. Until then, what's demonstrated is that these molecules can tell two phenotypes apart.

**Theo:** Which is worth doing, and narrower than the field will quote it as.

**Nadia:** It is. That's mAbs, twenty twenty-six. Thanks for listening.
