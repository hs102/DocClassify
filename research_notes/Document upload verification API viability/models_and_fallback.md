# Model architecture for "does this upload match the customer's definition?" (notes current to 2026-12-24)

Labels: **[V]** vendor/first-party claim, **[I]** independent (paper or third party), **[S]** secondary summary or search snippet (weak, re-check). All links accessed 2026-12-24. Pages were read through a fetch tool that summarises them, so re-check any number against the source before it goes into a contract or price sheet.

## 1. Jev (TypeSafe AI): docs, modalities, limits, price, data terms, weaknesses

### Takeaway
Jev is no longer text-only: it takes PNG/JPEG images, but **not PDF**, and image input is an opt-in, prototype-grade feature that the vendor says can change between releases. It is very cheap and fast on text, but has no published SLA, no EU region and no published latency or rate-limit figures.

### Cited Findings
- [V] Input ("state") can be text, JSON or images; outputs are typed: `choice` (label, probabilities, confidence), `score`, `noul` (probability 0-1), `box`. Questions in one request are evaluated in parallel and in isolation; the docs advise one specific thing per question, combined in code. — [TypeSafe intro](https://docs.typesafe.ai/)
- [V] Images: PNG/JPEG stills only (GIF, WebP, HEIC must be converted); each side 280-1568 px; 16 MiB per file; 32 MiB per request; out-of-range images are rejected, not resized; EXIF orientation is not applied. **PDF is not mentioned.** Images bill as input tokens at the text rate; no per-image token figure is published. — [Images](https://docs.typesafe.ai/images.md)
- [V] Images and Box are labeled "Dreamer-ready" (prototypes); format, limits and accuracy can change between releases; they require the header `TypeSafe-Danger-Zone-Images: true`. — [Images](https://docs.typesafe.ai/images.md)
- [V] Current models 1.16.0 (launched 2026-12-16), 1.14.0, 1.13.0. `jev-latest` points to 1.14.0, `jev-preview` to 1.16.0. 1.16 is "LTSafe": supported through at least 2028-12-16, 12 months' retirement notice. Pin versions. — [Models](https://docs.typesafe.ai/models.md)
- [V] Context: 64k tokens per request and 32k per question (state + one question); 262k with a `Danger-Zone-Long-Context` header. No native audio/video. No supported-language list. — [Models](https://docs.typesafe.ai/models.md)
- [V] Price $0.042/M input tokens, output free. Jev 1.16 promo $0.021/M ends 2026-12-31. US-only endpoint 1.1x. — [Models](https://docs.typesafe.ai/models.md)
- [V] Rate limits are per organisation (tokens/s and requests/s), values only in the developer console; 429 with `retry-after`. — [Models](https://docs.typesafe.ai/models.md)
- [V] Regions: auto-routed `api.typesafe.ai` or US-only `api.us.typesafe.ai`. No EU endpoint. — [Regional endpoints](https://docs.typesafe.ai/api/regional-endpoints.md)
- [V] API: POST a `state` plus named `questions`, each with `instructions` and `criteria`; official Python and JS SDKs; OpenAPI spec at api.typesafe.ai/openapi.json. — [Docs index](https://docs.typesafe.ai/llms.txt), [Raschka](https://magazine.sebastianraschka.com/p/classifier-history-and-jev)
- [V] DPA (updated 2026-12-17): no training on customer personal data without prior consent; "Telemetry" is carved out; EU SCCs included (Irish law); deletion after termination within 30-day windows. It states no processing location. — [DPA](https://typesafe.ai/legal/data-processing)
- [V] Zero data retention is available on request to Enterprise customers only. — [Legal](https://docs.typesafe.ai/legal.md)
- [V] Subprocessors: AWS (USA, stores and processes live requests), Modal, Nebius, CoreWeave (USA), Cloudflare, Azure, GCP (worldwide). — [Subprocessors](https://trust.typesafe.ai/subprocessors)
- [V] Master agreement: no uptime SLA or service credits; TypeSafe may delete customer data at any time; Telemetry derived from customer data may be kept in perpetuity and used to improve services. You may embed the API in your own app for end users, but may not resell it "as a standalone service". "Trials and Betas" (defined to include alpha/beta/early-access offerings) are limited to internal evaluation, with no warranty and a $100 liability cap. — [MCA](https://typesafe.ai/legal/mca)
- [V] Documented weaknesses: literal reading; poor maths/counting; unreliable date comparison and duration; weak multi-hop/negation; accuracy falls with irrelevant content; does not treat state as hostile (injection can shift answers); confused by contradictory criteria; favours the first Choice option; no generation. — [Model jaggedness](https://docs.typesafe.ai/model-jaggedness.md)
- [V] TypeSafe's own scanned-document cookbook sends the scan image directly with no OCR; it is one sample record with no ground truth, latency or token figures. — [Cookbook](https://docs.typesafe.ai/cookbooks/reading_scanned_documents.md)
- [I] Measured latency on text: p50 175 ms, p95 270 ms, p99 353 ms at about 2,605 input tokens (2026-09-22, Jev 1.13). — [OpenRouter](https://openrouter.ai/blog/insights/jev-vs-claude-opus-5-classification/). Another study: median 138 ms, p95 183 ms (network dependent). — [arXiv 2610.00346](https://arxiv.org/html/2610.00346)
- [I] Images: average 3,268 input tokens per document in a Japanese/English receipt-and-document test. — [Classmethod, 2026-11-18](https://dev.classmethod.jp/en/articles/azure-decision1-1/)

### Inferences
- "State the document type and criteria" maps cleanly to several `noul` questions (one per criterion) plus one `choice` (what is this document, with `other` and `unreadable`).
- Date rules ("salary slip from the last 3 months") and sums must be done in code, not asked of the model.
- "Dreamer-ready" images may fall under the MCA's Trials and Betas (internal evaluation only). The MCA text read does not say so explicitly. **Ask TypeSafe in writing before selling the image path.**
- "Standalone service" resale restriction: a thin pass-through classification API could be argued to resell Jev. DocClassify's added value (templates, OCR, portal) helps, but this needs written confirmation or legal review.

### Gaps
- No vendor latency figures, SLA, numeric rate limits, language list, or per-image token formula found.
- Telemetry's definition was not retrieved.
- Where auto-routed requests are processed outside the USA is unclear.

## 2. Microsoft-Decision-1.1

### Takeaway
Same question types and near-identical API as Jev, **GA with image input** (2026-11-17), with an EU Data Zone and Azure data terms. No native PDF; 280-1568 px images; its Arabic performance is unmeasured for 1.1.

### Cited Findings
- [V] GA with image input; "more than twice as fast" as Decision-1 at the same price. — [Command Line](https://commandline.microsoft.com/microsoft-decision-model-ga/); published 2026-11-18 — [Tech Community](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/introducing-microsoft-decision-1-1-build-faster-more-efficient-ai-applications-w/4573877)
- [V] Price per M input tokens, output free: Global $0.042, US Data Zone $0.046, EU Data Zone $0.050, APAC $0.050. — [Tech Community](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/introducing-microsoft-decision-1-1-build-faster-more-efficient-ai-applications-w/4573877)
- [V] Images: PNG/JPEG bytes (base64 in `assets`, referenced as `image:<name>`), no URLs, both sides 280-1568 px, eight rendered image occurrences per question. — [Tech Community](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/introducing-microsoft-decision-1-1-build-faster-more-efficient-ai-applications-w/4573877), [Learn how-to](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision)
- [V/S] Input cap about 32K tokens; no audio/video; no PDF mentioned. — [Azure catalog](https://ai.azure.com/catalog/models/Microsoft-Decision-1.1) (seen as search snippet)
- [V] API: `POST {resource}/providers/microsoft/v1/systemone`, Entra ID or API key; body `model`, `state`, `questions`, `assets`; works with the TypeSafe Python SDK. Outputs are numeric only, no rationale. — [Learn how-to, updated 2026-12-08](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision)
- [V] EU preferred regions: Sweden Central, Spain Central; other regions route there with added latency. DataZoneStandard and GlobalStandard available in preferred regions. — [Learn how-to](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision)
- [V] Listed limitations: possible bias; sensitive to wording and option order; calibration strongest on familiar tasks; no explanations. For consequential decisions (credit, employment, housing etc.) Microsoft says not to use it as the sole decision-maker. — [Learn how-to](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision)
- [S] Data Zone quotas: Tier 1 11.9M TPM / 11,900 RPM up to Tier 6 60M TPM / 60,000 RPM. — [Learn quotas](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/quotas-limits) (search summary, page not fetched)
- [V] Foundry Models sold by Azure: prompts/outputs not shared with other customers or model providers and not used for training; DataZone processing stays within the US or EU zone; data at rest stays in the resource geography. Abuse monitoring may store sampled flagged prompts for human review (EEA reviewers for EEA deployments). Modified Abuse Monitoring will not be offered for models first released on or after 2027-01-15. Preview features may differ. — [Data privacy, updated 2026-12-15](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/data-privacy)
- [V] Accuracy: 78.8% average over 102 benchmarks / 385,000+ questions, first of eight decision models; 68 on Artificial Analysis Decision Index v2.1. — [Tech Community](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/introducing-microsoft-decision-1-1-build-faster-more-efficient-ai-applications-w/4573877), [Command Line](https://commandline.microsoft.com/microsoft-decision-model-ga/)
- [I] 106 semantic-match cases: Decision-1.1 97 correct (2 slip-throughs), Jev 100 (1). Image check with 20 planted errors among receipts and documents: Decision-1.1 found 17 with 18/61 false alarms; Jev 18 with 11/61; OpenAI Decisions 17 with 7/61; Gemini Decision 1 19 with 24/61. — [Classmethod](https://dev.classmethod.jp/en/articles/azure-decision1-1/)
- [I] Text median latency about 1.02 s from Japan to East US (includes long network path); the "2x faster" claim was not reproduced. Images averaged 759 input tokens per document (Jev 3,268). Four repeat runs gave identical probabilities. — [Classmethod](https://dev.classmethod.jp/en/articles/azure-decision1-1/)
- [I] Arabic: the only Microsoft result found is for the older **Decision-1**: 66.06 mean score across 43 Arabic tasks vs Jev 1.14.0 69.24, Jev 1.13.0 68.77, OpenAI Luna Decisions 68.79, Gemma-4-31B 71.81. — [arXiv 2611.10802](https://arxiv.org/html/2611.10802v1)

### Inferences
- For EU or regulated customers this is the only one of the two with a stated in-zone processing option.
- The much lower image token count suggests heavier downscaling or tiling differences; verify that small print (account numbers, dates) survives before relying on it.

### Gaps
- No Arabic or per-language figures for 1.1; no independent latency for image requests; no model-specific SLA found (check the Microsoft Online Services SLA).

## 3. Alternatives

### Takeaway
Gemini Decision 1 is the notable alternative because it reportedly accepts PDF natively at $0.10/M. On hard visual judgments a mid-tier LLM beats every decision model in the one comparison found. Trained classifiers win on accuracy only when the class set is fixed and labeled, which customer-written definitions are not at onboarding.

### Cited Findings
- [S] Gemini Decision 1 (announced 2026-11-11): $0.10/M for text, image, video, audio and PDF; output free; 262,144-token window. Official pricing row not retrieved. — [Lindy](https://www.lindy.ai/blog/gemini-decision-1), [CellCog](https://cellcog.ai/blog/gemini-decision-1/)
- [S] OpenAI Decisions API (GPT-6 Luna): $0.10/M input including images, output free. — [systemonemodels](https://systemonemodels.org/models/openai-decisions-api/). [V] gpt-6-luna generative rates: $0.10 input / $0.50 output. — [OpenAI pricing](https://developers.openai.com/api/docs/pricing)
- [V] Claude Haiku 5.5: $0.10 input / $0.50 output per M (prompts up to 100k tokens); text and images; PDF supported on the API. — [Model page](https://platform.claude.com/docs/en/models/haiku-5-5/overview), [PDF support](https://platform.claude.com/docs/en/build-with-claude/pdf-support)
- [V] Gemini 3.5 Flash-Lite $0.30 / $2.50; 3.1 Flash-Lite $0.25 / $1.50; 2.5 Flash-Lite $0.10 / $0.40; paid tier not used to improve products. — [Gemini pricing](https://aistudio.google.com/docs/pricing). PDF pages cost 280/560/1,120 tokens (low/medium/high) on Gemini 3; limit 50 MB, 1,000 pages. — [Document processing](https://aistudio.google.com/docs/document-processing)
- [I] 200 image-grounded decisions: GPT-6.1 Terra (no reasoning) 93.5% at 1,537 ms and $0.296 total; best decision model 79.5%; Jev 1.13 71.0% (229 ms), Jev 1.14 70.5% (307 ms); Jev rejected 5 of 200 images. Microsoft not tested. Community benchmark, not document-specific. — [visual-decision-benchmark](https://github.com/etsabary/visual-decision-benchmark)
- [I] Jev vs trained models: typed-decisions 0.732 vs fine-tuned DeBERTa-v3 0.793; CLINC-150 0.913 vs 0.953; a small BGE embedding classifier scored 0.702 / 0.948. — [arXiv 2610.00346](https://arxiv.org/html/2610.00346)
- [I] Nine decision models vs 13 LLMs on contact-center tasks: many match frontier LLMs on classification; most rarely choose the "no answer" option. — [arXiv 2611.22949, 2026-11-17](https://arxiv.org/abs/2611.22949)
- [I] Audit of 28 early papers: no independent accuracy advantage of typed readout over comparable label-probability readouts; clear gains in latency and cost; gaps on harder tasks. — [arXiv 2609.32160](https://arxiv.org/abs/2609.32160)
- [V] Trained document classifiers: Azure custom classification $3/1,000 pages ([Azure retail price API](https://prices.azure.com/api/retail/prices?$filter=armRegionName%20eq%20'westeurope'%20and%20contains(productName,'Document%20Intelligence')), West Europe); Google custom classifier $5/1,000 pages + $0.05/h hosting ([Google pricing](https://cloud.google.com/document-ai/pricing)).
- [S] Open decision models with images exist and many Jev-like replications appeared within weeks. — [arXiv 2610.33775](https://arxiv.org/abs/2610.33775)

### Inferences
- Zero-shot decision model is the right primary for self-serve onboarding; a per-customer trained classifier or embedding pre-filter is a later optimisation for high-volume customers with labeled data.
- Keep a provider adapter: Jev, Microsoft, OpenAI and Google all expose the same question/probability pattern, and this market changed materially within three months.

### Gaps
- No head-to-head on real business documents (payslips, bank statements, IDs) for any of these.
- Gemini Decision 1 and OpenAI Decisions data-retention, region and latency terms not researched.

## 4. How trustworthy are the probabilities?

### Takeaway
Use them to **rank and route**, not as literal "97% correct". They can be well calibrated on one task and badly off on another, and they stay confident when the evidence is missing.

### Cited Findings
- [I] Jev and other decision models stay confident when supporting evidence is removed from the input; on empty inputs Jev and two Clef models almost always pick the same label. Calibration does not transfer to subsets selected by difficulty; temperature scaling fixes level but not ranking; calibrate on the target collection. (The paper's numeric ECE values are for the authors' own Qwen3-1.7B models, not Jev.) — [arXiv 2612.07552, 2026-12-04](https://arxiv.org/html/2612.07552v1)
- [I] Jev top-label calibration error 0.033 (typed-decisions) and 0.032 (CLINC-150), but 0.251 pooled on social-science tasks (0.038 after fitting a temperature). At 5% target risk it auto-accepts 13% of requests on one set and 93% on the other. — [arXiv 2610.00346](https://arxiv.org/html/2610.00346)
- [I] Banking77: confidence ranks accuracy well but overstates it mid-range; ≥0.99 covered 58% of items at 96.3% accuracy; <0.50 covered 3.5% at 29.6%. — [OpenRouter, 2026-09-22](https://openrouter.ai/blog/insights/jev-vs-claude-opus-5-classification/)
- [V] `confidence` measures how concentrated the distribution is, not the chance of being right: (p_max − 1/n)/(1 − 1/n). `noul` has **no** confidence field; the probability is the signal. Docs suggest 0.7 yes / 0.3 no as starting points. — [Confidence](https://docs.typesafe.ai/confidence.md)
- [I] Raschka: internals, training data and RLCD method are not public; repeat runs vary slightly; IMDb 96.47% accuracy, $0.65 for 25,000 reviews. Calibration claim not verified by the author. — [Ahead of AI, 2026-09-29](https://magazine.sebastianraschka.com/p/classifier-history-and-jev)
- [I] "Jev in the Wild" (2,170 public GitHub projects) is an ecosystem survey and says nothing about calibration. — [arXiv 2609.30216](https://arxiv.org/abs/2609.30216)

### Inferences
- A blank page, a blurry photo or a failed OCR can yield a confident "match/no match". **A quality gate before the model is mandatory** (text length, image resolution/blur, OCR word confidence); failures return `unreadable`, not a model verdict.
- Calibrate per (model version, template version, input path) and re-run on any change.

### Gaps
- No calibration study on document-verification tasks or on image inputs for either model.

## 5. Fallback / cascade design

### Takeaway
Add a third outcome (`needs_review`) from day one; add an LLM fallback for the uncertain band as a measured, optional second stage. It helps with low-confidence cases but largely **not** with confident errors, which LLMs tend to repeat.

### Cited Findings
- [I] Jev→Claude Opus 5 cascade (Banking77): Jev only 81.0% at $0.11/1k; threshold 0.90 keeps 75.9% on Jev, 84.0% at $0.69/1k; 0.70 keeps 87.3%, 83.2%, $0.42; Opus only 84.4%, $2.42. Tuned and scored on the same data, so optimistic. — [OpenRouter](https://openrouter.ai/blog/insights/jev-vs-claude-opus-5-classification/)
- [I] Same test: the models agreed on 89.3%; Opus alone right 175 times, Jev alone 72; 85% of Opus-only wins had Jev confidence below 0.90. — [OpenRouter](https://openrouter.ai/blog/insights/jev-vs-claude-opus-5-classification/)
- [I] Rubric judging: over 85% of flash-tier LLM verdicts on a decision model's most confident errors repeat the error (about half expected if independent); cascades gained at most 2.7 points over the best single judge even with oracle thresholds (1.7 with higher tiers), so they mainly save cost. LLM judges cost 16-357x and took 5-350x longer. — [arXiv 2609.29769, v3 2026-10-13](https://arxiv.org/abs/2609.29769)
- [I] Confidence is commonly used to defer to a stronger model or human. — [arXiv 2609.32160](https://arxiv.org/abs/2609.32160); confident predictions are more accurate, supporting selective routing; abstention behaviour should be a selection criterion. — [arXiv 2611.22949](https://arxiv.org/abs/2611.22949)
- [V] Microsoft advises thresholds based on false-positive vs false-negative cost and an explicit `cannot tell` option. — [Learn how-to](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/how-to/use-foundry-models-microsoft-decision)

### Inferences
- Verdict logic: `no_match` if any required criterion p ≤ t_low; `match` if all required p ≥ t_high; else `needs_review`. Cold-start t_low 0.15, t_high 0.85 (assumption, between TypeSafe's 0.3/0.7 and the stricter OpenRouter band; also JevBreak's 0.85 injection threshold).
- Threshold setting: per template, collect labeled real and wrong documents; pick the band from the risk-coverage curve on a held-out split. Rule of three: showing false-accept rate ≤1% at 95% confidence needs about 300 wrong documents with zero accepted (3/300).
- Plan for 10-25% escalation; the only measured point is 24% at 0.90 on a 77-class text task. A binary document check is probably easier, but unmeasured.
- The product's cost of error is asymmetric and soft: a warning to the uploader ("this doesn't look like a bank statement") with override is safer than a hard block.
- A fallback that reads the page image when the primary read extracted text is likely to make less correlated errors than one reading the same text. Untested.

### Gaps
- No evidence on cascades for document-type verification, or on image-based fallback error correlation.

## 6. Getting text out: native extraction and OCR

### Takeaway
Extract the text layer of digital PDFs locally (about free, milliseconds). For scans and photos, sending the image to the decision model is 20-80x cheaper than cloud OCR; keep OCR as the fallback for low-quality or long documents and for non-Latin text if image tests fail.

### Cited Findings
| Option | Price per 1,000 pages | Arabic | Notes |
|---|---|---|---|
| Azure DI Read | $1.50 (first 1M), then $0.60 [V] ([retail API](https://prices.azure.com/api/retail/prices?$filter=armRegionName%20eq%20'westeurope'%20and%20contains(productName,'Document%20Intelligence')), West Europe) | Printed and handwritten [V] ([languages](https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/language-support/ocr)) | Async submit + poll |
| Google Enterprise OCR | first 1,000 free, $1.50 to 5M, then $0.60 [V] ([pricing](https://cloud.google.com/document-ai/pricing)) | not checked | |
| AWS Textract DetectText | $1.50, then $0.60 (US West) [V] ([pricing](https://aws.amazon.com/textract/pricing/)) | **No**: Latin character list; handwriting English only [V] ([limits](https://docs.aws.amazon.com/textract/latest/dg/limits-document.html)) | Sync PDF limited to 1 page |
| Mistral OCR 4.1 | $4 ($5 annotated) [V] ([model page](https://docs.mistral.ai/models/ocr-4-1)) | not confirmed | EUR billing available |
| PaddleOCR PP-OCRv5 (self-host) | compute only | Arabic recognition model [S] ([docs](https://paddlepaddle.github.io/PaddleOCR/main/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5.html)) | Accuracy on Arabic not independently confirmed |

- [S] Azure DI `prebuilt-read` about 1.5-3 s per document vs about 300-500 ms for the synchronous Azure Vision OCR endpoint (one user's report, 2026-06-18; Microsoft moderator says sub-second is typically not achievable with Read). — [Q&A](https://learn.microsoft.com/en-us/answers/questions/5923493/ocr-latency-azure-ai-vision-imageanalysis-analyze)
- [S] PyMuPDF is AGPL or commercial; pypdfium2 is Apache-2.0; mean extraction about 4 ms (pypdfium2) in a competing library's benchmark. — [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html), [pdf_oxide README](https://docs.rs/crate/pdf_oxide/0.3.28/source/python/README.md)
- [V] KITAB-Bench is a relevant Arabic OCR benchmark for vendor selection. — [arXiv 2502.14949](https://arxiv.org/html/2502.14949v1)

### Inferences
- Use pypdfium2 (not AGPL PyMuPDF) in a closed-source SaaS.
- 1568 px on the long side of A4 (11.7 in) is about 134 DPI: fine for document type and headings, risky for small print. Crop or tile when a criterion depends on small text.
- Only the first 1-2 pages are usually needed to identify type; cap pages and state this in the API contract.
- HEIC/WebP conversion, rotation correction and resize are required preprocessing for phone photos.

### Gaps
- No trustworthy independent latency for Textract, Google OCR or Mistral OCR; Azure figures are anecdotal. Google Arabic support not checked. Azure Vision Read pricing not retrieved.

## 7. Prompt injection through document text

### Takeaway
Yes, decision models are affected. Simple "ignore previous instructions" attempts rarely flip Jev, but optimized attacks do in a meaningful share of cases; thresholds reduce but do not remove this.

### Cited Findings
- [I] Jev, 510 cases: injected content shifts probabilities but rarely selects the attacker's target; score-feedback adaptation raised success only from 1.8% to 3.5%; typed outputs do not eliminate the risk. — [arXiv 2609.28613](https://arxiv.org/abs/2609.28613)
- [I] Optimized "Slot Attack" (needs 17-72 queries per success, $0.002-0.02): targeted success 31.6% on Jev 1.14, 36.6% on 1.13, 88.2% on gpt-6-luna Decisions; one-shot templates 6.3-7.5% on Jev. A 0.85 confidence threshold left only 0.3-4.9% of decisions hijackable on Jev, but about 20% on gpt-6-luna. A naive override probe (~1-2%) badly understates exposure. Microsoft not tested. — [JevBreak, arXiv 2611.03759](https://arxiv.org/html/2611.03759v1)
- [I] Jev resisted forged structured inputs on rule-like moderation but 19-29% of flagged phishing was bypassed by forgeries: more exposed on holistic judgments than on clear rules. — [arXiv 2610.17820](https://arxiv.org/abs/2610.17820)
- [V] "State is data, and Jev does not treat it as hostile by default." — [Model jaggedness](https://docs.typesafe.ai/model-jaggedness.md)

### Inferences
- Threat here is real but bounded: the uploader is the adversary and gains only passing a type check; a determined fraudster would more easily upload a forged but genuine-looking document. **Say clearly in marketing that this checks document type, not authenticity.**
- Mitigations: several narrow factual criteria instead of one holistic question; do not expose probabilities to the end uploader; rate-limit retries per uploader; detect hidden/white/tiny/off-page PDF text and compare text layer with the rendered image; add an "does this contain instructions aimed at an AI/reviewer?" noul that forces `needs_review`; keep the customer's criteria in `instructions`/`criteria`, never concatenated into `state`; never let document text choose the template.

### Gaps
- No injection study on Microsoft-Decision-1.1 or on image-borne text for these two models ([DecisionRobust](https://arxiv.org/pdf/2610.19118) covers text and vision but was only seen as a snippet).

## 8. Recommended pipeline, cost per document and latency budget

### Takeaway
Local preprocessing and quality gate → one decision-model call with one noul per criterion → `match / no_match / needs_review` → optional small-multimodal-LLM recheck of the uncertain band. Jev is a sound primary for digital-PDF text; **use Microsoft-Decision-1.1 for scans/photos and for EU-residency customers** until Jev images leave prototype status. Typical cost is about $0.0002-0.0003 per document and latency well under 1 s without fallback.

### Cited Findings
- Inputs used below: [Jev price](https://docs.typesafe.ai/models.md), [Microsoft price](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/introducing-microsoft-decision-1-1-build-faster-more-efficient-ai-applications-w/4573877), [image tokens](https://dev.classmethod.jp/en/articles/azure-decision1-1/), [Jev latency](https://openrouter.ai/blog/insights/jev-vs-claude-opus-5-classification/), [OCR price](https://prices.azure.com/api/retail/prices?$filter=armRegionName%20eq%20'westeurope'%20and%20contains(productName,'Document%20Intelligence')), [OCR latency](https://learn.microsoft.com/en-us/answers/questions/5923493/ocr-latency-azure-ai-vision-imageanalysis-analyze), [Haiku price](https://platform.claude.com/docs/en/models/haiku-5-5/overview).

### Inferences

**Pipeline**
1. Validate file (type, size, encryption, page cap); normalise photos (HEIC→JPEG, rotate, resize 280-1568 px).
2. PDF with usable text layer → extract with pypdfium2, first 2 pages. Otherwise render/resize pages to images.
3. Quality gate: too little text, too small or too blurry → `needs_review`/`unreadable` without a model call.
4. One decision call: a noul per required criterion + one choice "what is this?" (customer's types + `other`, `unreadable`) so the API can say "this looks like a utility bill, not a bank statement".
5. Deterministic checks in code (dates, recency, required fields).
6. Verdict by two thresholds; return verdict plus failed criteria.
7. Uncertain band only: recheck with a small multimodal LLM on the page image (Haiku 5.5 or a Flash-Lite), under a hard timeout (~3 s), else return `needs_review`. Make it a per-customer setting.
8. Log model and template version; sample confident results for human audit (correlated confident errors will never reach the fallback).

**Do the fallback?** Yes as a design slot, no as a launch dependency. Ship three outcomes first; switch the fallback on per template once labeled data shows it resolves more of the band correctly than it gets wrong.

**Cost per document** (standard Jev rate $0.042, not the promo; 2 pages; token counts for text are assumptions: 1,500/page + 600 for questions = 3,600)
- Text path, Jev: 3,600 × 0.042 / 1e6 = **$0.000151**. Microsoft EU: 3,600 × 0.05 / 1e6 = $0.000180.
- Image path (measured per-document averages from a different test set; 2 pages may cost about double): Microsoft Global 759 × 0.042/1e6 = $0.000032 (EU $0.000038); Jev 3,268 × 0.042/1e6 = $0.000137. Doubled: $0.00006-0.00027.
- OCR path: 2 × $1.50/1000 = $0.0030 + $0.00015 = **$0.00315** (Mistral: $0.0080 + $0.00015 = $0.00815).
- LLM recheck, Haiku 5.5 (assume 5,000 input, 200 output): 5,000×0.10/1e6 + 200×0.50/1e6 = **$0.0006**. Gemini 3.5 Flash-Lite: 5,000×0.30/1e6 + 200×2.50/1e6 = $0.0020. Thinking tokens bill as output and would raise these.
- Blended, assume 60% text / 40% image (2 pages, Microsoft EU doubled $0.000076), 20% escalated to Haiku: 0.6×0.000151 + 0.4×0.000076 + 0.2×0.0006 = 0.000091 + 0.000030 + 0.000120 = **about $0.00024**, or $0.24 per 1,000 documents. Same with all images through Azure OCR + Jev: 0.6×0.000151 + 0.4×0.00315 + 0.00012 = about $0.0015.
- Excludes hosting, storage, egress, retries, free tiers. Model cost is small relative to any plausible per-check price.

**Latency budget** (server-side, excluding the customer's upload; step times other than cited ones are assumptions to be load-tested)

| Path | Parse/render | Model / OCR | Overhead | p50 | p95 |
|---|---|---|---|---|---|
| Digital PDF, Jev | 10-50 ms | 175 ms (p95 270) | 30-80 ms | ~0.25 s | ~0.45 s |
| Image, direct | 50-200 ms | 0.3-1.0 s (Jev image bench 307 ms; Microsoft text 1.02 s from a far region) | 30-80 ms | ~0.6 s | ~1.5 s |
| Image, Azure DI Read + Jev | 50 ms | 1.5-3 s + 0.2 s | 50 ms | ~2 s | ~4 s |
| + LLM recheck | | +1-4 s (unmeasured) | | | +3 s cap |

Suggested public target: p50 < 1 s, p95 < 2 s without fallback; p99 < 5 s. With more than 5% escalation, the overall p95 is set by the fallback, so offer it synchronous (slower) or asynchronous via webhook.

**Before committing** (highest-value next step): label 300-500 real documents across 5 types, including hard negatives (payslip vs offer letter vs tax form), Arabic if relevant, and bad phone photos. Run Jev 1.16 (text, OCR text, image), Microsoft-Decision-1.1, Gemini Decision 1 and one small LLM. Measure false accept, false reject, review rate, calibration, p95 and tokens.

### Gaps
- No independent evidence on decision-model accuracy for document-type verification from customer-written definitions; this recommendation rests on adjacent benchmarks.
- Image token counts per A4 page, image latency for Microsoft, and small-LLM latency are unmeasured.
- Target customers' regions and languages are unknown and would change the primary-model choice.
- Written confirmation needed from TypeSafe on production use of images, resale terms, SLA and EU processing.
