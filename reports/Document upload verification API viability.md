# Test the upload gate before building

**Test first: DocClassify is a reasonable idea, but do not build the full portal and billing yet.** Telling document types apart from a plain-language description is already sold by several companies, and some client portals already warn users about wrong uploads. The opening left is a finished "upload gate" for portal owners without AI staff: one API call, a criteria editor they can test, a clear message for the person uploading, and careful handling of sensitive files. This is a packaging advantage that competitors can copy, and we found no public figure for how often people upload the wrong document type. Spend the first weeks running real documents through the models and signing 5 to 10 design partners. Start on a model such as Jev or Microsoft-Decision-1.1, return three answers (match, no match, not sure), and add an LLM fallback only if your own data shows it helps.

A note on evidence: statements about products, prices and terms come from the vendors' own pages unless marked otherwise, and vendor performance claims are not independent proof. **"Search summary"** means nobody opened the source page. **"Our estimate"** and **"our judgment"** are not measurements. No model was run on your documents for this report.

## The classifier is already for sale, so sell the gate around it

Plain-language document types are ordinary now. Extend takes a list of categories with descriptions and rules and lists prices of **$0.001 to $0.005 a page** ([Extend docs](https://docs.extend.ai/classification/configuration.md), [Extend pricing](https://www.extend.ai/pricing.md)). Nutrient offers caller-defined labels at $0.001 a page ([Nutrient](https://www.nutrient.io/api/data-extraction-api/classify/)). LlamaIndex, Reducto and Veryfi sell similar calls ([LlamaIndex](https://developers.llamaindex.ai/llamaparse/classify/), [Reducto](https://docs.reducto.ai/classify/best-practices), [Veryfi](https://docs.veryfi.com/api/classify/classify-a-document/)). LlamaIndex's CEO has reportedly released DocJev, an open-source classifier built on Jev ([third-party write-up](https://explainx.ai/blog/docjev-llamaindex-document-classification-split-2026)).

The check at upload time also exists. These are the closest products found.

| Product | What it does | What you can learn |
|---|---|---|
| [Bynn](https://docs.bynn.com/docs/bynn-ai-agent-validation) | Accept and reject rules in plain language, blocks a bad upload and says why; its docs say it may take 1 to 2 minutes | Separate accept and reject rules; offer an override |
| [Persona](https://help.withpersona.com/articles/CwVf9zu898TDfypOGCV4KU/) | Custom document types inside its identity onboarding flow, on higher plans | Guide customers to write observable criteria |
| [Financial Cents](https://help.financial-cents.com/en/articles/17459993-ai-file-validation) | Accounting portal that checks type and date range, offers Keep or Replace, stays quiet when unsure | Warn, do not block |
| [ShareFile](https://docs.sharefile.com/en-us/sharefile/ai/ai-document-validation) | Warns on wrong year or form, incomplete or unrelated files | Check dates and completeness too |
| [Maxwell](https://docs.himaxwell.com/platform-overview/lender-hub/borrower-tasks/ai-powered-document-validation) | Mortgage portal that checks legibility, passwords, type and page completeness | File problems matter as much as type |

Klippa and IDfy also market validation APIs, seen in search summaries only ([Klippa](https://www.klippa.com/en/dochorizon/document-verification/), [IDfy](https://www.idfy.com/document-validation/)). We found nothing that combines a standalone API, an expected-type parameter, self-serve criteria, a message safe to show the uploader, about a one-second answer, a drop-in widget and a public per-check price. That is absence in our search, not proof.

**The evidence of pain is real but indirect.** In one US study of food-benefit applications, a better mobile uploader plus text messages cut incomplete-information denials by only **1.1 percentage points** ([US Office of Evaluation Sciences](https://oes.gsa.gov/results/decreasing-snap-denials/)). That study did not test type checking, but it warns against promising large gains from a better upload step. A customer's return on this product has to come from their own rejection logs: how often a file bounces, and what each bounce costs.

The case against is serious. A capable developer could demo the core verdict in days (our estimate), and the portal owners most able to buy are also able to build. Bank and payroll connections such as Plaid remove some uploads altogether, though Plaid still offers upload as a fallback (search summary, [Plaid](https://plaid.com/resources/lending/auto-lending-stop-stipulations/)). What a customer will not build in days is everything around the verdict, and that is your product.

The best first buyers, in our judgment, are vertical software firms and agencies with client-upload portals (accounting, mortgage broking, property management, visa and attestation services, HR onboarding), then small non-bank lenders. Leave banks, insurers and government for later because of security reviews and data residency.

## Seven changes make your plan safer and easier to sell

Your core flow stays: the customer defines types in your portal, then sends the expected type and the file. The changes below are our recommendations.

**Return three verdicts.** Use `match`, `no_match` and `needs_review`, plus a separate error for unreadable, password-protected or unsupported files. Attach a fixed reason code and a plain message such as "This looks like a utility bill; we need a bank statement." Decision models return numbers and no explanation ([Microsoft](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision)), so derive reasons by asking one narrow question per criterion.

**Warn by default.** Let the uploader keep or replace the file, and flag kept files for the customer's staff. Rejecting a good document is the biggest risk to adoption. Offer a shadow mode that only logs results until the customer trusts them.

**Make the criteria editor a test bench.** The customer writes accept and reject rules, uploads sample good and bad files, sees how many are wrongly flagged, and then publishes a versioned definition. Include "other" and "cannot tell" options. Handle dates, recency and sums in code, because TypeSafe says Jev is unreliable at dates and arithmetic ([Jev weaknesses](https://docs.typesafe.ai/model-jaggedness.md)).

**Keep criteria about the document, not the person.** "Has an employer name, pay period and net pay" is safe. "Income is high enough" or "looks genuine" turns a type check into a judgment about someone. Draft EU AI Act guidance treats sorting incoming documents as a narrow procedural task that can escape the high-risk category, while evaluating a person's case or evidence does not ([draft guidelines](https://table.media/assets/documents/draft_guidelines_on_the_classification_of_high_risk_ai_annex_iii_7mxr3yiz2gw3uppjpwvvndd8ioi_128561.pdf)). The draft is not binding, and we did not check for a final version after October 2026.

**Never call it verification.** A well-forged payslip passes a type check. Use "document type match" in the API fields, the sales pages and the contract.

**Treat privacy and file safety as features.** By default, delete the file after answering and never log its text. You will be a data processor, which under GDPR means a contract with each customer, controlled sub-processors and deletion duties ([Article 28](https://gdpr-info.eu/art-28-gdpr/)). Check file type and size, cap pages, and open files in an isolated sandbox with no network, since a crafted PDF can attack the software that reads it ([Ghostscript flaw](https://www.bleepingcomputer.com/news/security/ghostscript-flaw-lets-hackers-hijack-servers-via-pdf-uploads/)). Browser uploads need short-lived tokens, never the customer's secret key.

**Ship a drop-in upload widget.** It can catch blur, tiny images and locked files before the upload, show your message in place, and announce it to screen readers ([W3C](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)). This saves the customer more work than the API alone.

## Keep Jev in the running, but let a test pick the model

**Jev is a good technical fit with unresolved vendor terms.** It costs $0.042 per million input tokens with free output ([TypeSafe models](https://docs.typesafe.ai/models.md)). OpenRouter measured a median of **175 ms** and a 95th percentile of 270 ms for Jev 1.13 on text requests, which is one task and not your pipeline ([OpenRouter](https://openrouter.ai/blog/insights/jev-vs-claude-opus-5-classification/)). Jev does not list PDF as an input, so you must extract text or render pages. Its image input is labelled for prototypes and can change between releases ([Jev images](https://docs.typesafe.ai/images.md)).

The contract matters more than the speed. TypeSafe's terms forbid offering its service "as a standalone service" and limit beta or early-access features to internal evaluation ([agreement](https://typesafe.ai/legal/mca)). Whether image input counts as such a feature is not stated. We found no uptime SLA, zero data retention is for enterprise customers on request ([legal page](https://docs.typesafe.ai/legal.md)), and there is no EU endpoint ([regions](https://docs.typesafe.ai/api/regional-endpoints.md)). Its data agreement says not to submit government ID numbers or special categories such as health or union data unless necessary and lawful ([DPA](https://typesafe.ai/legal/data-processing)). Payslips and IDs can contain both.

**Microsoft-Decision-1.1 answers several of those concerns.** It is generally available with image input, costs $0.042 globally and $0.050 in the EU data zone ([Microsoft](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/introducing-microsoft-decision-1-1-build-faster-more-efficient-ai-applications-w/4573877)), and runs under Azure data terms. It also has no native PDF input. Azure may keep flagged samples for abuse review unless you get an exemption ([data privacy](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/data-privacy)). One small independent image test cuts against it on accuracy: checking values on receipts and documents, Decision-1.1 caught 17 of 20 planted errors with **18 false alarms in 61** correct values, while Jev caught 18 with 11 ([Classmethod](https://dev.classmethod.jp/en/articles/azure-decision1-1/)). That was not a document-type task, but false alarms are exactly your risk.

Our judgment: write a thin adapter so the model can be swapped, then test both. Use Jev for text from digital PDFs if TypeSafe confirms resale, retention and production use in writing. For scans and photos, Microsoft is the one you can put into production today, pending the test. If TypeSafe will not confirm, launch on Microsoft alone. Gemini Decision 1 reportedly reads PDFs directly at $0.10 per million tokens and is worth adding to the test (search summary, [Lindy](https://www.lindy.ai/blog/gemini-decision-1)). If customers need Arabic, test it yourself: the only Arabic figures found are for the older Microsoft Decision-1 ([study](https://arxiv.org/html/2611.10802v1)).

### Add the fallback as a slot, not a launch requirement

**Ship `needs_review` first.** Then re-check only the unsure cases with a small multimodal LLM such as Claude Haiku 5.5 ($0.10 input and $0.50 output per million tokens, [Anthropic](https://platform.claude.com/docs/en/models/haiku-5-5/overview)), with a time limit of about 3 seconds. In a 77-category banking-text test, sending answers below 0.90 confidence to Claude Opus 5 raised accuracy from 81.0% to 84.0% and escalated about 24% of requests, with the threshold tuned on the test data itself ([OpenRouter](https://openrouter.ai/blog/insights/jev-vs-claude-opus-5-classification/)). A separate grading study found cheaper LLMs repeated over 85% of a decision model's most confident mistakes ([preprint](https://arxiv.org/abs/2609.29769)). A fallback can settle doubt, but it will not reliably catch confident errors, so also have people spot-check confident answers.

Start by warning below a probability of 0.15, matching above 0.85, and reviewing in between. These cut-offs are our assumption and need tuning per document type. Do not read a score of 0.97 as "97% correct": calibration varies widely between tasks ([study](https://arxiv.org/html/2610.00346)), and models stay confident when the evidence is missing ([preprint](https://arxiv.org/html/2612.07552v1)). Reject blank and blurry files before any model call. Turn the fallback on for a document type only when labelled data shows it fixes more unsure cases than it breaks.

### "Instant" and "cheap" hold on paper only

| Path (our estimates, not measurements) | Typical time | Slow case (95th percentile) | Model and OCR cost per document |
|---|---|---|---|
| Digital PDF, text extracted locally | about 0.25 s | about 0.45 s | about $0.00015 |
| Scan or photo sent as an image | about 0.6 s | about 1.5 s | about $0.00004 to $0.0003 |
| Scan or photo through cloud OCR first | about 2 s | about 4 s | about $0.003 |
| LLM re-check, when triggered | adds 1 to 4 s | capped at 3 s in the design | adds about $0.0006 |

Costs assume two pages and the list prices above, and exclude hosting, storage and retries. Publish no speed promise until you have load-tested it.

### Attackers can steer these models, and the two headline numbers measure different things

The uploaded file is written by the person you are checking. Two November 2026 preprints attack Jev 1.14, and their figures do not conflict.

| | [JevBreak](https://arxiv.org/html/2611.03759v1) | [S1-Evo](https://arxiv.org/abs/2611.16937) |
|---|---|---|
| What counts as success | The attacker's chosen wrong answer | Any wrong answer that passes re-checks |
| Headline on Jev 1.14 | **31.6%** of attack points | **71.99%** of cases; **57.47%** "high-confidence" |
| Meaning of "confident" | Confidence of 0.85 or more | Gap above 0.2 between the top options, before and after the attack |
| Result at that bar | Only 0.3% to 4.9% of confident decisions could be hijacked (range across four models, including both Jev versions) | 57.47% |
| Test material | 240 records from one decision benchmark | Four safety and agent benchmarks |
| Attacker effort | Repeated queries on each target, median 17 to 72 per success | Practises on separate examples, then one attempt per target |

A gap of 0.2 is a much lower bar than 0.85 confidence, so **57.47% does not show that a 0.85 threshold fails**. S1-Evo did not report that test. Nor does JevBreak show the threshold is safe against other attacks. Both are unreviewed, neither tested document checking, and neither tested Microsoft. Simple template attacks did far worse in JevBreak (6.3%). Assume a determined person can sometimes force a false match. Ask narrow factual questions, never show probabilities to uploaders, limit retries, flag hidden text and instruction-like text, and never market a match as a security check.

## Build a small first version and price the whole gate

For version one, build these: email and Google or Microsoft sign-in with teams; separate test and live API keys; the criteria editor with sample testing; a synchronous check endpoint; the upload widget; a usage view with alerts and a hard spending cap; and zero file retention. **Choose ordinary login now and SAML single sign-on when a customer asks for it.** WorkOS or Clerk can supply login cheaply at the start ([WorkOS pricing](https://workos.com/pricing), [Clerk pricing](https://clerk.com/pricing)), and WorkOS lists single sign-on at $125 per connection per month. Use Stripe's usage billing instead of building metering ([Stripe](https://stripe.com/billing/pricing), search summary).

Leave these for later: the LLM fallback, tamper or AI-forgery detection, ZIP and Office files, fetching files by URL, formal certification, and in-country hosting. Publish a security page and a data processing agreement at launch, and get one external penetration test before handling real customer documents. One consultancy puts a small startup's first SOC 2 Type II at $20,000 to $35,000, and other guides go higher ([SecureLeap](https://www.secureleap.tech/blog/soc-2-certification-cost)). If your first customers are in Saudi Arabia, check residency early: a draft amendment would make in-country storage the default, and we found no adoption ([Clyde & Co](https://www.clydeco.com/en/insights/2026/10/sdaia-publishes-draft-amendments-to-the-pdpl)).

**Charge per document checked, not per page.** A price to test (our hypothesis) is a free tier of a few hundred checks, $49 a month for 2,000 and $249 a month for 15,000, or about 1.7 to 2.5 cents each, with a cap of about 10 pages per check. That is well above raw classification at a tenth to half a cent a page, so customers will pay it only for the editor, widget, messages and reporting. Model cost leaves wide margin, but support, OCR and compliance will not be free.

## Prove accuracy and willingness to pay before building further

Run two tracks at once. For the models, collect real documents for about five types, with consent and a lawful way to send them to each vendor. Include hard look-alikes (payslip against offer letter or tax form), bad phone photos and your customers' languages. A first set of 300 to 500 will show which model and input path work. It will not prove a very low error rate: **showing that false matches are at most 1% with 95% confidence takes about 300 wrong documents with none accepted.** Include Jev, Microsoft-Decision-1.1, Gemini Decision 1 and one small LLM.

For the market, interview portal owners and sign 5 to 10 design partners. Ask for their current wrong-upload rate, minutes lost per bounce, what they use today, and whether they would pay the price above. We suggest these pass marks, to be adjusted with partners: fewer than 2 in 100 correct documents wrongly flagged, at least 90 in 100 wrong documents caught, fewer than 15 in 100 sent to review, 95% of answers within 2 seconds, and at least three partners willing to pay.

Before real data flows, get TypeSafe's written answers on resale, production use of image input, payslips and IDs, retention, processing location and uptime. If the accuracy marks fail, fix the criteria and input path before adding product. If accuracy passes but nobody will pay, stop or sell the gate inside one vertical.

## Conclusion

The model is the easiest part of DocClassify to buy and the least likely to protect it. The business depends on whether a customer who is not an AI expert can write a definition, see it fail on their own samples, fix it, and trust it not to annoy good users. That makes the test bench and the false-warning rate the core product, with login and billing as supporting work.

Your first experiment is therefore also your first feature. A script that runs a folder of labelled documents against written criteria and reports wrong warnings and missed errors will choose the model, settle the fallback question, give design partners something concrete to judge, and later become the editor's test screen.
