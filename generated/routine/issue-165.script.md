# Issue #165 — script (routine writer)

**Length:** 10,389 spoken chars (~9.7 min)  
**Episodes cited:** [34, 70]  
**Paper text from:** Staged PDF bundle for Issue #165 in the private papers repository (emailed PDF, 34 pages, sha256 5cc487b10d66…1618f34e7e), https://doi.org/10.1038/s42256-026-01338-1

| Run | Started (UTC) | Finished (UTC) | Safeguard stops |
|---|---|---|---|
| writer | 2026-12-06T08:05:25Z | 2026-12-06T08:07:57Z | 0 |
| checker | 2026-12-06T11:09:08Z | 2026-12-06T11:10:49Z | 0 |

## Corrections made by the fact-check pass

- Nadia said the vision model beat ratings 'significantly in most cortical comparisons'; the text does not state that count (Fig. 6b significance is mixed, n = 5), so it now says the voxel-wise comparisons mostly favour it, as the paper reports
- Nadia said the edited videos were graded with 'the same Clip-based linear mapping' as the steering; grading used a separate CLIP-vision-to-SPoSE linear projector (the Grad-CAM one), steering a trained emotion projector into CLIP text tokens
- Theo's verdict claimed 'more care than most work in this genre' with nothing named; cut the unverifiable comparison, kept the concrete controls
- Hosts said the paper argues it 'settles' the category-versus-dimension debate; the paper says 'reconciling'
- Nadia said 'about half' of axes are hybrid at the top-three cut-off; the paper gives 15 and 13 of 30 in one place and 60.0% and 63.3% in another, now 'roughly half, or a bit more' with the discrepancy noted
- Nadia said 'another lab' scanned the viewers; the paper only says the fMRI data were obtained from Horikawa et al., now 'an earlier study'
- Show notes said the vision model's map 'beat' human rating vectors at predicting fMRI; the paper says 'matching or exceeding'

## Show notes

**[Multimodal large language models converge towards the human-like geometry of abstract emotion](https://doi.org/10.1038/s42256-026-01338-1)**

*Nature Machine Intelligence, 2026*

DOI: [10.1038/s42256-026-01338-1](https://doi.org/10.1038/s42256-026-01338-1)

**Question:** Do emotion maps learned from (M)LLMs' unlabelled odd-one-out choices on 2,180 videos resemble human emotion concepts and predict human brain activity?

**Answer:** Both models' 30-axis maps recover human categories and dimensions; the vision model's map matched or beat human rating vectors at predicting fMRI in 5 viewers. That comparator is rating forms, not a human odd-one-out map at equal scale.

**Three takeaways**

1. With no labels, both models' maps placed the true category in the top 3 about 70% of the time (chance 11.1%).
2. The vision model's map beat human ratings in social-cognitive cortex, with unique variance in all 16 cortical ROIs after visual controls.
3. Modality is confounded with size and architecture, and no human odd-one-out map was built at matching scale.

---

**Nadia:** Hello, and welcome to Science TLDR. I'm Nadia.

**Theo:** And I'm Theo. Today it's a question that sounds philosophical and turns out to be mostly about bookkeeping: does an A-I model organise emotions the way we do?

**Nadia:** The paper's in Nature Machine Intelligence, twenty twenty-six. The authors played the odd-one-out game with language models millions of times on emotional video clips, built a map of emotion from nothing but the models' choices, and asked whether it looks like ours, and whether it predicts human brains watching the same clips.

**Theo:** Plenty of papers ask chatbots to rate clips and correlate that with people. Why this one?

**Nadia:** Because it never shows the model a label. If you ask a model to score joy from zero to a hundred, you've handed it your theory of emotion and you're mostly measuring whether it can repeat it back. Here the model only ever sees three clips and says which one feels different. No categories, no scales. Whatever structure comes out, it brought with it.

**Theo:** Okay. Walk me through the machinery.

**Nadia:** They use an existing set of about two thousand short videos, already rated by people on dozens of emotion categories and on continuous dimensions like valence, which is pleasant versus unpleasant, and arousal. An earlier study had scanned people's brains while they watched the same clips.

**Nadia:** Two models do the task. A vision-language model from the Qwen family watches the actual clips. A larger, text-only Llama gets human-written captions instead. Together that's over twelve million judgements. Then a sparse embedding method finds the small set of axes that best explains which pair the model keeps together. It settles on thirty.

**Theo:** Hold on, one thing first. Predicting held-out choices: whose choices?

**Nadia:** The model's own. That's the right question. The vision model's thirty axes predict its own held-out choices about seventy-seven percent of the time, against a chance of one in three. The text model, noticeably less.

**Theo:** So that step proves the map is a faithful summary of the model. It says nothing yet about people. Fine, but that's a check on compression, not on human likeness.

**Nadia:** Exactly. Now the central claim, in one sentence: the map that falls out is organised like human emotion, partly as categories and partly as smooth dimensions, and the vision model's version predicts human brain activity as well as, or better than, the human ratings themselves.

**Theo:** Two claims, then. Let's take the psychology first.

**Nadia:** Sure. Colour each clip by its human-rated category and the clips cluster: amusement, fear, craving. They test that with a simple classifier: for each held-out clip, is the true category among the three nearest cluster centres? Both models land around seventy percent, where guessing gets you about eleven.

**Theo:** Mm. And humans?

**Nadia:** Ninety-nine, near enough. But that's circular, since the categories are defined from those same ratings. It's a ceiling, not a competitor.

**Nadia:** Then they correlate each of the thirty axes with every human label. Some axes are clean categories, like adoration of cute animals. Some are pure dimensions, like valence. And roughly half are mixtures: a category and a dimension at once. One text-model axis fires on car crashes and reads as horror plus a sense that things are getting worse. That's the hybrid picture, and they argue it reconciles the old fight between emotions as discrete kinds and emotions as positions on continuous axes.

**Theo:** Hold on. How is an axis called a hybrid?

**Nadia:** By its top few correlated labels. If they're all categories, it's categorical. All dimensions, dimensional. A mix, hybrid. With the top three labels, roughly half the axes are hybrid, or a bit more; the paper's own counts don't quite agree.

**Theo:** And if you look at the top five?

**Nadia:** Uh, that's in their supplement, to their credit. The share goes up every time you widen the cut-off. With five labels, nearly all of the vision model's axes count as hybrid.

**Theo:** Then I'd be careful with the word reconciles. If looking further down the list always makes things more mixed, hybrid is partly a property of how far you look. That doesn't make it wrong. Human categories and dimensions are themselves correlated, so a mix is what you'd expect from almost any decent map. What it can't do is discriminate between theories, because I can't think of a map that would fail it.

**Nadia:** I think that's fair. What's more diagnostic is the higher-level structure. Seven of the eight clusters you get from the human data show up in one model or the other. The one missing from both is aesthetic contemplation, the quiet, looking-at-a-painting feeling.

**Theo:** Huh. That's the one I'd have bet a video model would have. Okay, the brain.

**Nadia:** The scans come from five people who passively watched all of the clips. For each patch of cortex they compare the pattern of brain responses across clips with each map's pattern: the vision model, the text model, the human category ratings and the human dimension ratings. The vision model comes out on top on average, and the voxel-by-voxel comparisons mostly favour it, most clearly in the temporoparietal junction, a hub for social reasoning, and in motion-sensitive visual cortex.

**Theo:** Oh, so this is where I want the comparator. The model's map comes from millions of comparisons. The human maps come from rating forms filled in by a handful of online raters per clip, on scales someone else chose. That isn't model versus humans. It's a rich measurement against a thin one.

**Nadia:** Right, and they say this themselves, plainly. Between nine and seventeen raters per clip. They collected odd-one-out choices from a hundred people too, but thirty thousand trials isn't enough to build a human map the same way. So in their words, it doesn't establish the model is more brain-like than a human odd-one-out map trained at the same scale.

**Theo:** Which is the experiment I'd want. Same game, same clips, enough human choices to build the human version of the map, and then the brain comparison.

**Nadia:** Agreed. Where I'd give them real credit is the obvious confound: the vision model sees the pixels, the rating vectors don't. So is it just winning on visual content? They benchmark against object features from an image network, motion energy, a set of seventy-three concrete semantic labels, and Clip embeddings of image and text. After removing Clip image, Clip text and motion together, the vision model's map still explains unique variance in every one of the sixteen cortical regions.

**Theo:** That's the control I'd have asked for, properly done.

**Nadia:** And the gradient is interesting. In the temporoparietal junction, most voxels favour the vision model over the text model. In dorsomedial prefrontal cortex, only about a third do. The text model holds its own up front.

**Theo:** Wait, so where you'd naively put the most abstract thinking, the text model isn't beaten. That's at least consistent with vision mattering for what's seen and less for what's inferred.

**Nadia:** Consistent with it, yes. But the authors flag the bigger problem with reading that as vision. The two models differ in everything: size, architecture, training data, developer. They say a controlled ablation is needed to isolate visual grounding.

**Theo:** And their behavioural test cuts the other way. Tell me about the human choices.

**Nadia:** Seventeen models, scored on how often they pick the same odd one out as people. Bigger models did better within a family. Fine-tuning on empathy datasets didn't help. And vision wasn't required: a text-only seven-billion reasoning model did about as well as the vision model.

**Theo:** And how often do people agree with each other?

**Nadia:** About sixty-two percent of the time, on their noise ceiling.

**Theo:** Huh, that's lower than I'd have guessed. Which matters for the title. Convergence implies a direction of travel. What they've shown is scale helping agreement within families, on a task where people only agree with each other most of the time.

**Nadia:** Mm. The last piece is steering. They map the axes into Clip space, use that to condition an image diffusion model run frame by frame, and turn one axis up or down. Turn calmness up and a tense scene becomes a gentle one. Across about twelve hundred edits, the target axis moved the right way in eighty-nine percent.

**Theo:** Moved the right way, measured how?

**Nadia:** Uh, that's the weak point. They project the edited video back into the map through a linear mapping from Clip image features. And success is only the sign of the change, so a coin flip gets half. The selectivity, target change over everything else, averages close to three, but with a spread as large as the average.

**Theo:** So the generator was steered with Clip and graded with Clip. I'd take that as showing the axes are usable handles. It's weak evidence about what the language model represents, because apart from a few showcase examples the model isn't in the loop.

**Nadia:** That's how I read it too.

**Theo:** It's a bit like episode seventy, the protein language model pitched as a world model. There, organised internals were argued as understanding without anyone intervening on the model. Here they did intervene, but on a separate generator, so the same gap remains.

**Nadia:** And the debate claim reminds me of episode thirty-four, the consciousness adversarial collaboration. Rival camps agreed in advance on predictions that could fail. Reconciling categories and dimensions by showing a map that fits both isn't that kind of test.

**Theo:** Right. Verdict, then. This takes the odd-one-out approach from concrete objects to emotion. And it's carefully done: caption leakage checked, visual confounds partialled out, its own key limitation stated outright. What it hasn't done is beat humans. It beat human rating forms.

**Theo:** Three takeaways. One: from choices alone, with no labels, both models build a thirty-axis emotion map that sorts clips into human categories about seventy percent of the time, against eleven by chance.

**Theo:** Two: the vision model's map tracks brain activity in social regions better than human ratings do, in five people, and survives removing visual, motion and semantic features. Three: whether that's about vision or about a better kind of measurement is open. The models differ in everything, and no human map was built the same way.

**Nadia:** And what would change your mind?

**Theo:** A human odd-one-out map at matching scale. If the model still beats it in the temporoparietal junction, I'd take the brain claim seriously.

**Nadia:** For me, the same vision model with and without its vision, compared on the brain. The paper is in Nature Machine Intelligence, twenty twenty-six.

**Theo:** Thanks for listening to Science TLDR.
