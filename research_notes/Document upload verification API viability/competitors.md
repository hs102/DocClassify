# Competitors: upload-time document type verification

Research date: 24 December 2026. "(accessed)" means the page showed no publish date and was read on 2026-12-24. Claims marked **[V]** are vendor claims or vendor docs, **[3P]** third-party (blog, aggregator, review site), **[S]** seen only in a search-result summary and not opened.

## Q1. Who offers document classification or upload validation?

### Takeaway
Custom, plain-language document classification is widely sold (hyperscalers, LLM-native parsers, IDP vendors, KYC vendors), and several products already check an upload against what was requested while the user is still on the page. No single "wrong upload" API company was found, but the capability itself is commoditised.

### Cited Findings

**Hyperscalers**
- Azure Content Understanding: each classifier category has a name and a description that "acts as a prompt"; classifier description capped at 4,096 characters. **[V][S]** (accessed) — [Microsoft classifier concept](https://learn.microsoft.com/en-us/azure/ai-services/content-understanding/concepts/classifier), [service limits](https://learn.microsoft.com/en-us/azure/ai-services/content-understanding/service-limits)
- AWS Bedrock Data Automation: documents $0.010/page standard output, $0.040/page custom (blueprint) output up to 30 fields, +$0.0005 per extra field per page (from AWS pricing examples). **[V]** (accessed) — [AWS Bedrock pricing](https://aws.amazon.com/bedrock/pricing/)
- Google Document AI: custom classifier $5 per 1,000 pages up to 1M pages/month; unit caveat that 1 "count" = up to 10 pages in the pricing table. **[V][S]** (accessed) — [Document AI pricing](https://cloud.google.com/document-ai/pricing)

**LLM-native document platforms**
- Extend: Classify takes a list of categories (id, type, description) plus free-text `classificationRules`; returns type and 0–1 confidence. **[V]** (accessed) — [Extend docs](https://docs.extend.ai/classification/configuration.md). Price: Standard $0.005/page, Instant $0.001/page pay-as-you-go. **[V]** — [Extend pricing](https://www.extend.ai/pricing.md). "Classify Instant: sub-second" announced with Extend 2.5, 23 Nov 2026. **[V via aggregator]** — [Launch Archive](https://launcharchive.ai/launches/extend--x_2133962818449809572)
- LlamaIndex LlamaParse Classify: natural-language rules (`type` + `description`); returns type, confidence and step-by-step `reasoning`. **[V]** (accessed) — [LlamaIndex classify docs](https://developers.llamaindex.ai/llamaparse/classify/). 1–2 credits/page. **[V][S]** — [LlamaIndex pricing docs](https://developers.llamaindex.ai/python/cloud/general/pricing)
- LlamaIndex's CEO also released DocJev (21 Sep 2026), an open-source classify/split library on TypeSafe's Jev with plain-language category rules; reported median classify decision latency 138.6 ms (OCR excluded) on a small 40-PDF pilot. **[3P reporting V]** — [explainx](https://explainx.ai/blog/docjev-llamaindex-document-classification-split-2026)
- Reducto Classify: plain-language category criteria, per-category 0–1 confidence; docs suggest reviewing results below 0.7. **[V]** (accessed) — [Reducto best practices](https://docs.reducto.ai/classify/best-practices). Deep Classify listed at $15/1,000 pages (alpha; effective 1 Sep 2026). **[V][S]** — [Reducto credit usage](https://docs.reducto.ai/reference/credit-usage.md)
- Nutrient Classify: caller-supplied labels with optional descriptions, 0–1 score per label, built on Nutrient's own "document decision model" (stated not to be an LLM); $0.001/page; claims 0.95 macro-F1 vs ~0.90 for the best cloud LLMs on its own English benchmark. **[V]** (accessed) — [Nutrient Classify](https://www.nutrient.io/api/data-extraction-api/classify/)

**IDP / OCR vendors**
- Veryfi: `POST classify` with a `document_types` array of strings (custom names allowed); returns type + score, `other` if nothing matches; 120 s gateway timeout (implies synchronous). Docs show names, not descriptions. **[V]** (accessed) — [Veryfi classify](https://docs.veryfi.com/api/classify/classify-a-document/). Veryfi says the score can be used to reject irrelevant uploads before processing. **[V][S]** — [Veryfi FAQ](https://faq.veryfi.com/en/articles/11956205-document-classification-api)
- Ocrolus: classifies uploaded PDFs/images, results via a book classification summary endpoint; SMB/mortgage lending focus. **[V][S]** — [Ocrolus docs](https://docs.ocrolus.com/docs/getting-started-with-smb-lending); October 2026 changelog added supported Classify types — [changelog](https://docs.ocrolus.com/changelog/october-2026)
- Mindee: classification utility 0.25 credits/page (waived when linked to an extraction template). **[3P][S]** — [Revoyant](https://www.revoyant.com/product/mindee)
- Nanonets: classification block about $0.10 per run. **[3P][S]** (not verified against Nanonets pricing) — [LlamaIndex comparison](https://www.llamaindex.ai/insights/best-document-classification-platforms)
- Docsumo: splits and labels borrower upload packets (bank statements, pay stubs, W-2s, etc.). **[V][S]** — [Docsumo](https://www.docsumo.com/solutions/document-classification-software)
- CheckFile.ai (article dated 7 Mar 2026): verification API with optional `document_type`, auto-classifies if omitted; low-confidence goes to `review_required`; claims P95 under 12 s; £0.40 per document up to 5 pages (same article also shows EUR 0.50); no custom types or widget mentioned. **[V]** — [CheckFile guide](https://www.checkfile.ai/en-IE/blog/document-verification-api-developer-integration-guide)

**KYC / onboarding vendors**
- Persona Document AI: custom document types defined by label + short description passed to the model; each marked accepted/rejected; a `Type Detection` check fails on a non-accepted type and can re-prompt the user in the flow. Essential/Growth/Enterprise plans only. **[V]** (accessed) — [custom types](https://help.withpersona.com/articles/CwVf9zu898TDfypOGCV4KU/), [Document AI in an Inquiry](https://help.withpersona.com/articles/GB3qI5b3fH7IHulsQUhVHK/)
- Sumsub: AllDocs custom templates take a "Document recognition instruction" for any non-ID document. **[V][S]** (accessed) — [AllDocs](https://docs.sumsub.com/docs/alldocs-verification). Returns step-level errors such as `forbiddenDocument` when the recognised type is not allowed. **[V][S]** — [Sumsub API](https://docs.sumsub.com/reference/add-verification-documents)
- Smile ID auto-classifies the ID type when none is supplied. **[V][S]** — [Smile ID](https://docs.usesmileid.com/api-reference/products/document-verification/perform-a-document-verification)
- Entrust (Onfido) docs state the submitted document type is not validated against the extracted type in the Document report. **[V][S]** — [Entrust API](https://documentation.identity.entrust.com/api/latest/)
- Dotfile: validation criteria written as a prompt, checked per upload, optional auto-approve / auto-reject (KYB). **[V]** (accessed) — [Dotfile](https://docs.dotfile.com/docs/custom-document-ai-analysis)
- Bynn: per-document "Acceptance Criteria" and "Rejection Criteria" in natural language, runs right after upload, blocks the uploader, shows why it failed. **[V]** (accessed) — [Bynn](https://docs.bynn.com/docs/bynn-ai-agent-validation)
- Inscribe: authenticity/fraud analysis, not type gating; Plaid routes uploaded income documents to Inscribe for a trust score. **[V][S]** — [Inscribe vs Plaid](https://www.inscribe.ai/fraud-detection/inscribe-vs-plaid), [case study](https://www.inscribe.ai/customers/plaid)

**Vertical client portals (feature already built in)**
- Financial Cents (accounting): checks each client portal upload against the request (type first, then date range); advisory with Keep / Replace; silent when unsure; up to 25 MB. **[V]** (accessed) — [help article](https://help.financial-cents.com/en/articles/17459993-ai-file-validation)
- ShareFile: real-time mismatch check (wrong year/form, incomplete, unrelated); warn-only; Premium, Enterprise, Industry Advantage plans; web app only. **[V]** (accessed) — [ShareFile docs](https://docs.sharefile.com/en-us/sharefile/ai/ai-document-validation)

### Inferences
- "Define types in plain English, call an API, get a label" is a standard feature priced around $1–15 per 1,000 pages. DocClassify cannot differentiate on classification itself.
- Vertical portals adding the check natively shrinks the market among portal vendors, but is also evidence that portal owners want it. Portals that lack it are the natural buyers.

### Gaps
- Not researched or nothing usable found: Hyperscience, Rossum (quote-based, only third-party), Affinda, Sensible classify, Klippa/DocHorizon document-type validation, Unstructured, Truework, Plaid's own wrong-type handling.
- No company positioned specifically as "wrong document upload detection" was found in several searches. Absence in search is not proof none exists.

## Q2. Closest competitors, compared

### Takeaway
Bynn and Persona are closest on product shape (custom criteria + in-flow user feedback), and Extend, LlamaIndex, Nutrient, Reducto and Veryfi are closest on API and price. None found combines all of: standalone API, expected-type parameter, self-serve plain-language criteria, end-user-facing reason, about-a-second verdict, drop-in widget, public per-check price.

### Cited Findings
Sources for each row are in Q1. "n/f" = not found in pages read.

| Product | Plain-language type definition | Expected-type verification | Reason for end user | Latency | Widget / hosted UI | Public price | Target |
|---|---|---|---|---|---|---|---|
| Bynn | Yes (accept + reject criteria) | Only by writing it into criteria | Yes, error explains why, re-upload required (manual override optional) | "may take 1-2 minutes" | Inside Bynn collection flow; standalone widget n/f | n/f | Onboarding/KYC flows |
| Persona | Yes (label + description) | Yes (accepted/rejected types per group) | Re-prompt; capture copy customisable; specific reason list n/f | "within seconds" [S] | Yes, hosted/embedded flow | From $250/month [3P][S]; Document AI not on Startup plan | Identity/business onboarding |
| Extend | Yes (description + rules) | No, open classification | No (type + confidence) | Instant "sub-second" | n/f | $1 (Instant) / $5 (Standard) per 1k pages | Developers, document pipelines |
| LlamaParse Classify | Yes (rules) | No, open classification | `reasoning` field, developer-oriented | n/f (DocJev 138.6 ms decision only) | n/f | 1–2 credits/page | Developers |
| Nutrient Classify | Yes (label + optional description) | No (scores per label, caller compares) | No | `processingTimeMs` returned; no published figure | n/f | $1 per 1k pages | Developers |
| Veryfi | Names only per docs | No (`other` if no match) | No | 120 s timeout cap; typical n/f | n/f for classify | n/f for classify; paid API plan $500/month minimum [3P][S] | Expense, finance documents |
| Financial Cents | No (uses the request text) | Yes (vs requested item + date range) | Yes, plain-language advisory | n/f | Built into its portal | n/f | Accounting firms |
| CheckFile.ai | No (fixed rules/types) | Optional `document_type` | Error codes, review status | P95 < 12 s | n/f | £0.40 / doc up to 5 pages | Compliance/KYB integrators |

- Bynn latency and override behaviour — [Bynn](https://docs.bynn.com/docs/bynn-ai-agent-validation)
- Persona price — [3P search summary](https://topalternatives.to/persona-alternatives); Persona latency — [Document AI](https://help.withpersona.com/articles/2ipL09vsPcus5OXuOXdeO9/) **[S]**
- Veryfi plan minimum — [3P comparison](https://www.koncile.ai/en/ocr-comparisons/mindee-vs-veryfi) **[S]**

### Inferences
- A developer can reproduce the core verdict today by calling Extend, LlamaParse or Nutrient and comparing the returned label to the expected one. The remaining value is packaging: per-type criteria editor, test bench, end-user messages, widget, threshold tuning, usage and billing.
- Raw decision cost is tiny: Jev is reported at $0.042 per million input tokens with free output ([3P](https://www.layer3labs.io/guides/jev-pricing), [S]; launched early access 15 Sep 2026). OCR/parsing is likely the dominant cost and latency item, which this research did not measure.

### Gaps
- No independent latency or accuracy benchmark for any of these classify endpoints on upload-time use.
- Google, AWS and Azure synchronous classify latency not found. Azure's current per-page rates did not render on the pricing page.

## Q3. What do customers praise and complain about?

### Takeaway
No reviews specific to upload-time type checking were found. Adjacent evidence says buyers like accuracy and time saved but complain about price and setup, and end users complain sharply about valid documents being rejected.

### Cited Findings
- Sumsub: about 4.6/5 on G2 (~109 reviews) but roughly 1.3/5 on Trustpilot, with complaints of valid documents rejected, including a clean PDF utility bill rejected as unreadable; G2 users call pricing high and hard to predict. **[3P][S]** — [Trustpilot](https://www.trustpilot.com/review/sumsub.com), [G2 pros/cons](https://www.g2.com/products/sumsub/reviews?qs=pros-and-cons)
- Persona: 4.3/5 on G2 (44 reviews); some buyers find price prohibitive; one analysis says aggressive configuration raises false rejections. **[3P][S]** — [comparison](https://idenfy.com/blog/persona-alternatives/) (competitor-authored), [G2 compare](https://www.g2.com/compare/persona-persona-vs-sumsub)
- Nanonets: rated well (4.7), complaints about cost at low volume, errors on blurred scans, learning curve for workflows. **[3P][S]** — [G2](https://www.g2.com/products/nanonets/reviews)
- Docsumo: 4.7/5 (67 reviews), minor issues; third parties note per-page pricing compounds on long statements. **[3P][S]** — [G2 compare](https://www.g2.com/compare/docsumo-docsumo-vs-nanonets)
- Confidence scores are not always reliable: a Reducto co-founder noted extractions marked high-confidence despite poor OCR input (HN launch, 2025). **[V]** — [Launch HN](https://news.ycombinator.com/item?id=44356799). A third-party test found Reducto's extraction confidence flags disagreed with its scores (extraction, not classification). **[3P][S]** — [DEV](https://dev.to/unsiloed/which-document-extraction-api-can-you-actually-trust-3485)
- Vendors' own design choices reflect false-positive fear: Financial Cents stays quiet when unsure; ShareFile only warns; Bynn offers manual override. **[V]** — [Financial Cents](https://help.financial-cents.com/en/articles/17459993-ai-file-validation), [ShareFile](https://docs.sharefile.com/en-us/sharefile/ai/ai-document-validation), [Bynn](https://docs.bynn.com/docs/bynn-ai-agent-validation)

### Inferences
- False rejection is the main product risk. A three-way result (match / mismatch / unsure), with unsure passing through by default, follows incumbent practice.

### Gaps
- Searches surfaced no relevant Reddit threads and no Hacker News discussion of upload-time document checking.
- No relevant reviews found for Inscribe; Ocrolus data thin (15 G2 reviews, 4.6).
- Review figures come from search summaries and were not opened; verify before quoting.

## Q4. What to copy, which gaps look real, is it already commoditised?

### Takeaway
The classifier is commoditised; a narrow opening remains for a self-serve, API-plus-widget "upload gate" for portal owners who will not adopt a KYC suite or a document-processing platform. It is a packaging and distribution advantage, and weakly defensible.

### Cited Findings (features incumbents already have, worth copying)
- Separate acceptance and rejection criteria per type — [Bynn](https://docs.bynn.com/docs/bynn-ai-agent-validation)
- Free-text disambiguation rules for look-alike types — [Extend](https://docs.extend.ai/classification/configuration.md)
- Built-in `other` outcome — [Veryfi](https://docs.veryfi.com/api/classify/classify-a-document/); catch-all category advised by [Reducto](https://docs.reducto.ai/classify/best-practices)
- Specific labels/observable criteria guidance to the configuring user — [Persona](https://help.withpersona.com/articles/CwVf9zu898TDfypOGCV4KU/), [Reducto](https://docs.reducto.ai/classify/best-practices)
- Keep/Replace advisory to the uploader and a flag visible to staff — [Financial Cents](https://help.financial-cents.com/en/articles/17459993-ai-file-validation)
- Date/period check against the expected range, not just type — [Financial Cents](https://help.financial-cents.com/en/articles/17459993-ai-file-validation), [ShareFile](https://docs.sharefile.com/en-us/sharefile/ai/ai-document-validation)
- Versioned saved classifiers and optional run storage — [Nutrient](https://www.nutrient.io/api/data-extraction-api/classify/)
- Public pay-as-you-go pricing with free credits (Extend: 10,000 free credits) — [Extend pricing](https://www.extend.ai/pricing.md)

### Inferences
- Gaps that look real (inferred from absence in pages read, not proven):
  1. One call taking `expected_type` + file and returning verdict **plus an end-user-safe message** ("This looks like a payslip; we asked for a bank statement").
  2. Drop-in upload component for any portal, without adopting a whole onboarding flow.
  3. Published latency target for the full upload-to-verdict path (incumbents range from "sub-second" classify to Bynn's "1-2 minutes").
  4. A console where a non-developer writes criteria, uploads sample good/bad files, and sees accuracy and false-reject rate before going live.
  5. Privacy posture (no retention, regional processing) for salary slips and bank statements. Competitor retention policies were not researched.
- Commoditisation evidence against the idea: six-plus classify APIs with plain-language categories; about $1 per 1,000 pages at Extend and Nutrient; open-source DocJev doing the same with Jev; decision-model approach already used by Nutrient; checks built into Persona, Bynn, Dotfile, Financial Cents and ShareFile.
- Pricing implication: per-check price can sit well above model cost only if sold as the finished gate (widget, console, messages, analytics), not as classification.
- Wrong-type detection is not fraud detection: a correct-looking forged payslip would pass. Buyers in lending may expect both; say so clearly in positioning.

### Gaps
- No market-size or willingness-to-pay data for a standalone upload gate; customer interviews are needed.
- Uploadcare, Filestack, Jotform and Tally were not checked individually for AI upload validation; a form or upload-widget vendor adding this would be a significant threat.
