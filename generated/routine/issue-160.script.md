# Issue #160 — script (routine writer)

**Length:** 10,384 spoken chars (~9.7 min)  
**Episodes cited:** [82, 94]  
**Paper text from:** Staged PDF bundle for Issue #160 in the private papers repository (emailed PDF, 12 pages, sha256 e0f7421d…3e91); open access CC BY 4.0, https://doi.org/10.1016/S0140-6736(25)01186-9

| Run | Started (UTC) | Finished (UTC) | Safeguard stops |
|---|---|---|---|
| writer | 2026-12-03T08:06:43Z | 2026-12-03T08:11:12Z | 0 |
| checker | 2026-12-03T11:11:34Z | 2026-12-03T11:13:35Z | 0 |

## Corrections made by the fact-check pass

- Nadia said other donors' funding is not among the covariates; that holds only for the main model — the paper tested additional covariates in an appendix (pp 16-33) without naming them, so the dialogue, verdict and show notes now say 'main model'
- Pepfar comparison omitted that the paper says USAID implemented 60% of Pepfar's bilateral HIV assistance in 2023, which flattered the critique; Nadia now says it handled most of that money, and Theo's line no longer implies a one-in-seven implementer
- Verdict's referent said earlier estimates were disease-by-disease; the paper says earlier studies captured health-specific USAID interventions (refs 12, 15 were maternal and child mortality), so the verdict and turn 4 now say health-programme estimates
- Verdict called the work 'carefully checked' though the sensitivity analyses are in an appendix the script admits it did not see; now 'runs the robustness checks you'd want'
- Nadia said 'other regression families'; the paper reports one alternative, a negative binomial model
- Theo rounded the forecast's lower bound (8,475,990) down to 'about eight million'; now 'eight and a half'
- Nadia said the HIV dose-response began in 'the lowest funded band', which is the unexposed reference; now 'the first band above baseline'
- Cut 'a question people have argued over for decades' (not in the paper) and other setup to pay for the corrections

## Show notes

**[Evaluating the impact of two decades of USAID interventions and projecting the effects of defunding on mortality up to 2030: a retrospective impact evaluation and forecasting analysis](https://doi.org/10.1016/S0140-6736(25)01186-9)**

*The Lancet, 2025*

DOI: [10.1016/S0140-6736(25)01186-9](https://doi.org/10.1016/S0140-6736(25)01186-9)

**Question:** How was total USAID funding associated with mortality in 133 low- and middle-income countries in 2001–21, and what might defunding cost by 2030?

**Answer:** The top funding band had 15% lower age-standardised all-cause mortality (RR 0.85) and 32% lower under-5 mortality, with a dose-response and a null injury control. It is a country-level association; other donors' funding is not among the main model's covariates.

**Three takeaways**

1. Across 133 countries, the top band (mean $20.45 per capita per year) had 15% lower all-cause mortality, with a null injury control.
2. The 91.8 million averted deaths come from one counterfactual model; the narrow interval omits model and confounding uncertainty.
3. The 14.1 million forecast for 2025–30 reuses the same coefficients and assumes symmetric loss; its own range is 8.5–19.7 million.

---

**Nadia:** Hello, and welcome to Science TLDR. I'm Nadia.

**Theo:** And I'm Theo. Today's paper tries to put a single number on what foreign aid actually does to how many people die.

**Nadia:** It's in The Lancet, twenty twenty-five. They ask what all of the money from the U-S Agency for International Development, U-S-Aid, did to death rates across a hundred and thirty-three low- and middle-income countries over two decades. Then they project what switching it off does by twenty thirty.

**Theo:** Estimates of lives saved by aid aren't new, though. So why spend ten minutes on this one?

**Nadia:** Two things. The exposure is everything the agency disbursed, not just health. Food aid, sanitation, education, governance. Earlier estimates mostly covered health programmes, often disease by disease. And the timing. An executive order in January twenty twenty-five suspended most foreign aid, and in March it was announced that eighty-three percent of the agency's programmes would be cancelled. So this is a retrospective estimate written while the thing it measures was being switched off.

**Theo:** Which raises the stakes on the method. Aid and national death rates can't be a randomised trial. So what's the design?

**Nadia:** It's an ecological panel. The unit is a country in a given year. For each country, every year through to twenty twenty-one, they have the agency's disbursements per head and age-standardised death rates from the Global Burden of Disease project. Then a Poisson regression with country fixed effects. That means each country is compared with itself over time, so anything roughly constant about it drops out. They adjust for national income, public spending, sanitation, inequality, literacy and health-system capacity.

**Theo:** Okay, and the money goes in as a dose?

**Nadia:** In four bands, cut at the quartiles of what low-income countries receive. The bottom band, under about two dollars a head, counts as unexposed. The top band starts at around seven dollars a head a year, and averages about twenty.

**Theo:** Right. About twenty dollars a person a year. Hold on to that.

**Nadia:** So, the central claim. Countries in the top band had an all-cause, age-standardised death rate fifteen percent lower than the bottom band, and under-five mortality about a third lower. Their counterfactual then sets the funding to zero and holds everything else fixed. That gives nearly ninety-two million deaths averted over the study period.

**Theo:** Oh, that's big. A fifteen percent lower death rate from all causes, for twenty dollars a head, would be striking for any single exposure. How much is children?

**Nadia:** About thirty million of the averted deaths were in children under five. And the averted total comes to about seven percent of all deaths in those countries over the period.

**Theo:** Mm. Before I push on that, what makes them think it's the money, and not something that travels with the money?

**Nadia:** Three things, and they deserve credit for each. First, a dose-response. The effect grows band by band. For H-I-V deaths it goes from a modest drop in the first band above baseline to sixty-five percent lower in the top one. Second, the causes line up with where the agency actually worked: H-I-V, malaria, neglected tropical diseases, diarrhoea, undernutrition, maternal deaths. And third, a negative control. Deaths from injuries shouldn't respond to H-I-V treatment or malaria programmes, and they don't. No association in any band.

**Theo:** That negative control is the right move. But I want to be exact about what it rules out. It rules out a general tide, countries getting richer and better run at once, which would lower injury deaths too. It doesn't rule out a confounder specific to the same diseases. Say other donors' money, or cheaper drugs, arriving in the same countries in the same years. That would hit H-I-V and malaria and leave injuries alone. Did they adjust for other donors?

**Nadia:** Um, not in the main model. Other donors' funding isn't among its covariates, and the main text doesn't name the extra ones tried in the appendix. The authors do say other donors or governments may have had similar or greater effects, but as a caveat on interpretation, not as a confounder they model.

**Theo:** And for H-I-V in particular that's close to the whole question. Over these years, H-I-V money often arrived as a package, from several sources at once, into the same clinics. A country-year regression sees one agency's dollars go up and deaths go down. It can't apportion the drop between everyone who was paying.

**Nadia:** There's a number in the paper's own discussion that makes your point for you. Their H-I-V estimate is about twenty-five and a half million deaths averted by this agency's funding. And they cite an estimate that Pepfar, the whole U-S H-I-V programme, saved more than twenty-five million lives to date. This agency is one of seven that implement Pepfar, though it handled most of Pepfar's bilateral H-I-V money.

**Theo:** Huh. So the agency that handles most of it gets credited with roughly the whole programme's tally. Different years, different method, so it's not a contradiction. But it's the shape you'd expect if the regression were crediting this agency with deaths that a broader effort averted.

**Nadia:** Yeah, that's fair. And when the authors explain why their numbers run above earlier estimates, their answer is that they capture more: the social determinants of health on top of direct health programmes.

**Theo:** Which is also what you'd see if the model were absorbing confounding. Bigger because broader, and bigger because biased, look the same from here. Which one does the design let you tell apart?

**Nadia:** Hmm. Partly. The general version of biased, everything improving together, would have shown up in the injury control, and it didn't. What's left is the disease-specific version. On that one, I agree, nothing here separates them.

**Theo:** Two more things on method. They've cut the covariates to above or below the median, haven't they?

**Nadia:** They have. Every adjustment variable is split at its median over the period, to match the banded exposure and to blunt outliers. So national income goes into the model as, roughly, richer or poorer.

**Theo:** Then within each half, income keeps confounding. A country that doubles its income but stays below the median looks unchanged to the model. And the interval on the ninety-two million?

**Nadia:** It's narrow. Well under a tenth either side of the estimate.

**Theo:** Then it's the wrong uncertainty. Same problem as episode eighty-two, the rabies undercount: the interval held the counting noise and nothing about whether the sample was representative. Here the interval is the noise on the coefficients, given the model. Whether the model is right isn't in it. And episode ninety-four is the warning. That team ran standard non-experimental designs on their own randomised data, and got estimates biased in unpredictable directions, sometimes with the wrong sign.

**Nadia:** Well, in fairness, they didn't stop at one model. They report continuous funding instead of bands, all two hundred and four countries, a negative binomial model in place of the Poisson, and a difference-in-differences with propensity-score matching. They say all of it held. The details are in an appendix I didn't have, so I can't say how independent those checks are. And the authors themselves write that residual confounding can't be ruled out, and that their findings are strong support for causation, not definitive evidence.

**Theo:** Which is a more careful sentence than the abstract's. The abstract says the deaths were prevented by the funding. The limitations section says strong support, not definitive. Sure. The forecast.

**Nadia:** Right. They build a synthetic version of every country out to twenty thirty, and compare two paths: funding held at twenty twenty-three levels, against the announced cuts followed by full termination from twenty twenty-six. Same regression, same coefficients. The difference is about fourteen million extra deaths by twenty thirty, about four and a half million of them in children under five.

**Theo:** So the forecast isn't new evidence. It's the retrospective association run in reverse, and it inherits every question we've just raised. It also assumes symmetry: that taking the money away undoes what giving it achieved, at the same rate. Built sanitation doesn't vanish when a grant ends. A treatment programme that stops abruptly might cost more than a smooth regression implies. It could be wrong either way.

**Nadia:** And there's a wording problem. The abstract says more than fourteen million. Fourteen million is the central estimate. The bottom of their own uncertainty range is about eight and a half million. And to be fair to them, the authors say plainly that the aim was a worst case against business as usual, not a prediction of the actual death toll.

**Theo:** Ah, okay. So more than isn't what the range says. Somewhere between eight and a half and twenty million, in a worst case, if the association is causal. That's what it says.

**Nadia:** Yes. Though, I mean, I don't want to swing too far. Nobody seriously disputes that H-I-V treatment and malaria control save lives. What this paper can't settle is how much of the decline belongs to one agency's dollars.

**Theo:** Agreed, and here's my verdict. This is broader than the health-programme estimates before it, because it takes the agency's whole budget, and it runs the robustness checks you'd want within its design. But its size comes from the same place as its weakness: a country-level association that, in the main model, has no handle on other donors. The headline totals are a scale estimate, not a count.

**Nadia:** Mm-hm. Takeaways?

**Theo:** First: across a hundred and thirty-three countries, the most heavily funded had about a fifteen percent lower death rate from all causes, with a dose-response and a clean injury control.

**Theo:** Second: the ninety-two million averted deaths come from one counterfactual model, and its narrow interval leaves out whether that model is right. Third: the fourteen million forecast reuses the same coefficients, assumes cuts undo gains symmetrically, and its own range starts far below that headline.

**Nadia:** And what would change your mind?

**Theo:** The same model with other donors' disbursements added. If the agency's coefficient survives that, I'd take the scale far more seriously.

**Nadia:** For me, actual mortality data from the countries that lost funding, set against this forecast. That's a test it can fail. The paper is in The Lancet, twenty twenty-five.

**Theo:** Thanks for listening to Science TLDR.
