# Issue #198 — script (routine writer)

**Length:** 10,326 spoken chars (~9.6 min)  
**Episodes cited:** [29]  
**Paper text from:** PubMed Central PMC12689353 (Europe PMC full text), staged as a bundle in the papers repository

| Run | Started (UTC) | Finished (UTC) | Safeguard stops |
|---|---|---|---|
| writer | 2026-12-25T08:10:21Z | 2026-12-25T08:12:14Z | 0 |
| checker | 2026-12-25T11:03:59Z | 2026-12-25T11:05:37Z | 0 |

## Corrections made by the fact-check pass

- Nadia said 'fifty-five adults'; the paper reports 55 participants with T1DM and gives only mean/median age, never an adult-only criterion (also fixed in show notes)
- Theo/Nadia speculated the commercial tau distribution might come from Dexcom's published data; the paper states it ran its own two-compartment model on Libre 3 and G7 'in this study' — replaced with the actual inconsistency (0-15 min search vs reported plus-or-minus ten; discussion says 'up to 10 minutes')
- Nadia said every simulated reading was noiseless and the lagged sensor had no prediction; the paper states neither — reworded to 'the paper describes no sensor error and no predictive correction', and Theo's 'perfect sensor' and takeaway three's 'perfect virtual sensor' changed to a simulator where only lag varied
- Verdict called this a 'first measurement' of dermal lag; the paper claims no priority and refers to other proposed dermal CGMs — 'first' cut, and the verdict's vague 'commercial argument' given its stated comparison (not shown to beat existing monitors)
- Nadia said the authors 'argue' validation protocols use smaller loads; the paper poses it as a question ('may have') — softened, and Theo's 'it's testable' now notes it is untested here
- Nadia said commercial CGMs 'run ten or more behind' and cited 'lags of ten to fifteen minutes'; the paper says lag 'could be as long as' 10-15 minutes — restated as a maximum
- Nadia's 'a quarter of an hour late is the difference' softened to 'can be the difference'; 'reading sugar every few minutes' (background not in the paper) cut
- Theo's 'Most at-home comparisons have nothing like it' is not in the paper — cut
- Analogy fix: 'the sharper the change, the more it lags' misstates a first-order model (time constant is fixed; the concentration gap grows with rate of change, as the paper says) — now 'the wider the gap'
- Nadia called the physiology claim 'well supported' straight before raising unresolved method doubts (negative tau, one-minute resolution, no accuracy) — now 'the better supported of the two'; takeaway two 'shows' became 'supports'
- 'For a typical virtual adult' — the paper says 'a reasonably optimized adult subject' — now 'well-tuned'
- Takeaway one 'almost every time' — the 93% is a share of sensors, not of readings — now 'in nearly all sensors'
- Theo's verdict on the anecdote stated as fact that the fifty mg/dL overestimate was mostly accuracy, not timing; the paper cannot separate them — now 'looks more like'
- Show notes: takeaways rewritten to match the spoken three (55 people / 93%; supports fast dermal fluid, not a better device; simulator with only lag varying, one virtual child), and 'accuracy was not reported' specified as the prototype's accuracy against the lab reference
- Turn 8 stacked three figures; 'Three long in-clinic sessions' became 'Repeated long in-clinic sessions'

## Show notes

**[Dermal Glucose Sensing Has a Shorter Time Lag Relative to Blood Glucose: Implications for Hypoglycemia Detection and Time in Range](https://doi.org/10.1177/19322968251389630)**

*Journal of Diabetes Science and Technology, 2025*

DOI: [10.1177/19322968251389630](https://doi.org/10.1177/19322968251389630)

**Question:** Does a glucose sensor placed in the dermis track blood glucose with less lag than subcutaneous commercial CGMs?

**Answer:** In 55 people with type 1 diabetes, 93% of prototype sensors had a lag (tau) of 0–2 min. Comparators were real-time products with predictive algorithms; the prototype's accuracy was not reported.

**Three takeaways**

1. In 55 people, 93% of dermal sensors showed 0–2 min lag, consistent with the dermis's dense capillaries and lack of fat.
2. A retrospectively processed prototype was compared with real-time Libre 3 and G7 output, so it supports fast dermal fluid, not a better device.
3. Time-in-range effects (86% falling to 71% as tau rose from 0 to 8 min, one virtual adult) come from a simulator varying only lag; the lower-target result is one virtual child.

---

**Nadia:** Hello and welcome to Science TLDR. I'm Nadia.

**Theo:** And I'm Theo. It's Friday, so we've taken the paper getting the most attention on PubMed this week.

**Nadia:** It's in the Journal of Diabetes Science and Technology, and the title makes the argument: dermal glucose sensing has a shorter time lag relative to blood glucose. One sentence version: a prototype sensor sitting in the dermis, the skin layer just above the fat, tracks blood sugar within a couple of minutes, where the authors say today's commercial monitors can run as much as ten to fifteen behind.

**Theo:** So why is that worth ten minutes? Lag in a glucose monitor sounds like an engineering footnote.

**Nadia:** Because for someone with type one diabetes dosing insulin, it isn't. A continuous glucose monitor, a C-G-M, is a little electrode under the skin reading sugar continuously. It doesn't sample blood. It samples interstitial fluid, the fluid between cells, and the commercial ones sit in the subcutaneous fat. Glucose has to diffuse from capillaries out through that tissue, so the reading trails the blood. The authors cite lags as long as ten to fifteen minutes. When sugar is falling fast after an insulin dose, a quarter of an hour late can be the difference between a warning and a low you're already in.

**Theo:** And the pitch is that the dermis has no fat to cross and a dense capillary bed, so the fluid there equilibrates faster. Before we go on, who wrote this?

**Nadia:** The company developing the sensor, Laxmi Therapeutic Devices. They call it the generation-one Laxmi C-G-M, and the paper closes by describing their second-generation product.

**Theo:** Worth holding in mind for how we read the comparisons. Not as an accusation. Just context.

**Nadia:** Right. So the study. Fifty-five people with type one diabetes, at American clinical sites. Each wore the Laxmi sensor on the back of one arm and a commercial monitor on the other, either Abbott's FreeStyle Libre three or Dexcom's G-seven, for a week. Repeated long in-clinic sessions, each with an I-V line and venous blood run on a Y-S-I benchtop analyser, the lab reference. A hundred and twenty blood draws per person.

**Theo:** That's a serious reference.

**Nadia:** And here's a design choice I liked. Participants arrived fasting and ate a standardised meal of about eighty-five grams of carbohydrate, and dosed their own insulin for it. The authors suggest that many validation protocols may have used smaller sugar loads, so glucose rises slowly, blood and tissue never drift far apart, and lag stays hidden. A real meal pushes the rate of change up, which is exactly when lag shows.

**Theo:** That's a fair point about the whole field, though it's a hypothesis they raise, not one they test. Okay, how do you actually measure lag?

**Nadia:** They fit a two-compartment model. Blood is one compartment, tissue fluid the other, and a single time constant, tau, describes how long the tissue takes to catch up. Literature values run five to twenty minutes. Their software tries every tau from zero to fifteen minutes in one-minute steps and keeps the one whose prediction best fits the sensor trace against the blood values.

**Theo:** So picture a garden hose. Turn the tap and the water arrives at the nozzle a moment later, and tau is how long the hose is. Is that the shape of it?

**Nadia:** Close, but a hose is a pure delay. Tau is a smoothing. The tissue doesn't replay the blood curve late, it gets a softened, blunted version of it, and the faster glucose changes, the wider the gap between the two. Which, um, is why the big meal matters.

**Theo:** Okay, smoothing, not a delay line. So what came out?

**Nadia:** Ninety-three percent of the Laxmi sensors had a tau between zero and two minutes. The commercial sensors were spread out, up to ten minutes either side of zero.

**Theo:** Wait. Either side? A negative lag means the sensor reads blood sugar before the blood has it.

**Nadia:** The authors address that directly, and fairly. A negative value doesn't mean the commercial sensor is physiologically faster. It reflects their filtering and predictive algorithms, which extrapolate the trend forward. The Laxmi prototype used no look-forward algorithm at all.

**Theo:** Hold on, because that sentence carries most of the paper. There are two readings of the comparison. In one, the dermis really is faster, and you're seeing physiology. In the other, you're comparing two different kinds of output. The Laxmi number is a raw signal fitted afterwards. The commercial number is a real-time product with smoothing and prediction baked in. Those aren't the same quantity. Which one did they measure?

**Nadia:** Hmm. Honestly, a bit of both. The Laxmi signal was converted to glucose retrospectively, after the session, not in real time. So yes, it's a processed-after-the-fact research signal against a shipped product's live output. I'd say the physiology claim, that dermal fluid equilibrates within a couple of minutes, is the better supported of the two. The claim that this device beats those devices in use is not tested here.

**Theo:** And there's a second oddity. You said the fitting only searches zero to fifteen minutes. How do the comparators get negative values?

**Nadia:** That's unclear from the paper. The method as described can't return a negative tau, yet the results report the commercial sensors on both sides of zero. They say they ran the same model on the commercial sensors, so a different search range must have been used for those, and it isn't described. The discussion even calls it up to ten minutes, with no minus sign.

**Theo:** And one more on resolution. The search steps in whole minutes and the blood draws come every ten or fifteen. Can a fit like that really tell one minute of lag from three? Or is zero to two partly the floor of the method?

**Nadia:** Uh, fair question. They validated the software on synthetic signals with known tau and added noise, and report it recovers them well. That's their own validation, though, not an independent one, and the paper doesn't give a resolution limit.

**Theo:** Mm. What about accuracy? A sensor can be fast and wrong.

**Nadia:** Well, that's the other gap. The paper doesn't report the Laxmi sensor's overall accuracy against the blood reference, how far its readings sit from the lab values. It reports lag. Zero lag with a large error isn't a better monitor.

**Theo:** Okay. Then there's the second half, the simulation.

**Nadia:** Right. To ask what lag costs, they used the U-V-A diabetes simulator, a population of virtual patients, with thirty simulated subjects on a closed loop, an algorithm that doses insulin from the sensor reading. They hand-tuned a P-I-D controller for each, a textbook feedback controller, and dialled in lag. The outcome is time in range, the share of the day spent in the healthy glucose band.

**Theo:** And what does lag do to it?

**Nadia:** For a well-tuned virtual adult, moving tau from zero to eight minutes dropped time in range from eighty-six percent to seventy-one.

**Theo:** Oh, that's a big drop for eight minutes. But the virtual sensor at zero lag isn't the Laxmi sensor. It's a simulated one where only the lag changes.

**Nadia:** Exactly. The paper describes no sensor error and no predictive correction in the simulation, only the lag, unlike the commercial devices. So it isolates the cost of lag in principle. It isn't a forecast for any device.

**Theo:** And the claim that a fast sensor lets you aim lower?

**Nadia:** That's one simulated child, one subject, four runs. Lowering the controller's target with zero lag raised time in range by about eight points. But time spent low also rose, to nearly one in ten readings, which they call a small increase.

**Theo:** Nearly one in ten isn't small, for a child, even a virtual one.

**Nadia:** And with a ten-minute lag at that lower target, time below fifty went to six and a half percent. That's the real warning in the table.

**Theo:** Huh. So the honest reading is that a lagging sensor and an aggressive target together are dangerous. Not that a fast sensor makes low targets safe.

**Nadia:** And the conclusion goes further still. It says dermal sensing could eliminate fear of hypoglycaemia. Nothing here tests that. I'd also flag the discussion citing an eleven-point gain in time in range, which I can't match to any number in the results.

**Theo:** Then the anecdote. You mentioned a participant who went low.

**Nadia:** One participant dosed from their own personal monitor, which was outside the study, and dropped to sixty-nine on the blood reference. The blinded Libre three on their arm was reading about fifty milligrams per decilitre high at the time. The authors say lag possibly contributed.

**Theo:** An overestimate of fifty milligrams looks more like an accuracy failure than a timing one. It's one person, and the device that caused the dose wasn't even measured. It's a vivid story, but it isn't evidence about lag.

**Nadia:** Fair. And to give credit where it's due: blinded participants, a dense lab reference, a comparator worn at the same time, a realistic meal. The core measurement is careful.

**Theo:** Connections. This reminded me of episode twenty-nine, the sequencing-by-expansion preprint. The developers benchmarked their own platform, and what we wanted was an independent head-to-head on the same samples. Same shape here. The fix is the same too: someone else's lab, both sensors processed the same way.

**Theo:** So, three takeaways. One: in fifty-five people, a sensor in the dermis tracked blood glucose with a lag of zero to two minutes in nearly all sensors, which fits the physiology the authors predicted. Two: the comparison with the commercial monitors sets a retrospectively processed prototype signal against shipped real-time products, so it supports dermal fluid being fast, not that this device is better. Three: the time-in-range gains come from a simulator where only sensor lag varied, and the lower-target result is one virtual child.

**Nadia:** And the verdict?

**Theo:** A careful measurement that dermal lag is short, but it doesn't yet show this device beats the monitors people already wear. I'd believe the physiology. I won't believe the clinical benefit until the same sensor reports its accuracy, runs in real time, and goes head to head in someone else's study.

**Nadia:** What I'd watch for is the second-generation device's accuracy against the blood reference. If it's fast and accurate in real time, this matters a lot more.

**Theo:** And I'd watch for the commercial sensors measured by the same fit, on the same day, with the same meal, in an independent lab.

**Nadia:** The paper is in the Journal of Diabetes Science and Technology, published online in twenty twenty-five. Thanks for listening to Science TLDR.
