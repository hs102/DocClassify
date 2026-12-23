# Demand, buyers and pricing: an upload-time "is this the right document?" API

Research date: 24 December 2026. Tags: **[primary]** regulator, study, or the vendor's own page about its own price or product; **[vendor]** marketing claim; **[secondary]** aggregator, blog or trade press; **[excerpt]** seen only as a search summary, page not opened, so verify before quoting.

Bottom line for the founder (inference): the pain exists, but "type match / no match" on its own is a thin feature. It is already shipping inside vertical portals and costs well under 1 cent per page in raw model spend. It is worth building only as a narrow wedge for portal owners without in-house AI (self-serve criteria, a test/eval console, borderline handling, completeness, date and owner checks), and it should be validated with 5-10 design partners before a full billing and SSO console is built.

## 1. How big and costly is the wrong or incomplete upload problem?

### Takeaway
Incomplete or incorrect submissions are clearly costly in benefits and annuities. No credible public figure isolates "the user uploaded the wrong document type" in any sector, so the company's ROI claim must come from customers' own rejection logs.

### Cited Findings
**Government benefits (strongest evidence)**
- 56% of new SNAP application denials were for procedural reasons; at recertification 40% of participants are denied continued benefits and 81% of those denials are procedural (CBPP, September 2026, one state's administrative data) [primary][excerpt] — [CBPP](https://www.cbpp.org/research/food-assistance/administrative-burden-and-procedural-denials-in-the-supplemental-nutrition), [CBPP media note](https://www.cbpp.org/media/over-half-56-percent-of-snap-application-denials-are-due-to-procedural-reasons). One summary also gave "35% of new applications denied for procedural reasons"; the framings differ, so check which denominator before quoting.
- 57% of all procedural denials in a large Southern US state were attributed to failure to upload verification documents (US Office of Evaluation Sciences, using earlier Code for America data) [primary][excerpt] — [OES abstract/project](https://oes.gsa.gov/assets/abstracts/2310-decreasing-snap-denials-abstract.pdf). The OES results page I opened does not repeat the 57%.
- Same study, results (data Sept-Dec 2023, 33,574 applicants): a better mobile uploader plus texts cut incomplete-information denials by only 1.1 percentage points (p=0.012; comparison-group denial rate 21.1%), with no significant enrollment effect; 30.6% of the treatment group used the uploader — [OES results](https://oes.gsa.gov/results/decreasing-snap-denials/) [primary]. This is about upload friction, not type checking.

**Insurance and annuities**
- About 60% of paper life/annuity applications are "not in good order" (NIGO); some digital flows report under 10% (undated in excerpt) [secondary][excerpt] — [Coverager](https://coverager.com/how-much-time-is-new-business-spending-on-nigos/)
- An Insured Retirement Institute study found 40% NIGO even on e-order-entry platforms (cited March 2023) [secondary][excerpt] — [ThinkAdvisor](https://www.thinkadvisor.com/2023/03/01/why-your-digital-annuity-business-probably-isnt-really-digital/)
- Fully loaded NIGO cost of $90-$140 per occurrence, with 8-15% of NIGO applications never closing, attributed to Novarica and Celent surveys; originals not located [secondary][excerpt] — [Finantrix](https://www.finantrix.com/in-focus/longevity-and-legacy-modernizing-life-annuity/annuity-order-management-fixed-indexed-variable)
- NIGO mostly means missing or wrong form fields and signatures, not wrong file type (inference; see below).
- India health claims: nearly 50% of claimants in a LocalCircles survey (100,000+ policyholders, self-reported) had partial or full rejection, with documentation discrepancies a leading cause; IRDAI data reportedly show 11% of health claims rejected in FY24 [secondary][excerpt] — [NewsBytes](https://www.newsbytesapp.com/news/business/nearly-half-of-health-insurance-claims-rejected-in-india-survey/story), [Deccan Herald](https://www.deccanherald.com/health/healthcare/claims-complaints-coverage-india-s-health-insurance-story-3501336)

**Lending / mortgage**
- US independent mortgage banker production expense: $11,094 per loan in 2025 ([MBA, April 2026](https://www.mba.org/news-and-research/newsroom/news/2026/04/16/independent-mortgage-bankers-post-improved-net-production-profits-in-2025)); $11,898 in Q1 2026 ([MBA, May 2026](https://www.mba.org/news-and-research/newsroom/news/2026/05/15/imbs-production-profits-remain-flat-in-first-quarter-of-2026)) [primary][excerpt]. This is total cost; document handling share is not broken out.
- Share of processor time on document chasing: 30-40% (attributed to ICE's 2024 report) versus 60-70% (another vendor). They conflict and neither was traced. **Marketing-grade; do not use** — [excerpt source list](https://ustechautomations.com/resources/blog/mortgage-document-collection-automation-playbook-2026)
- A lender says each correction/re-upload cycle typically costs 2-4 business days [vendor][excerpt] — [HomePlus Mortgage](https://homeplusmortgage.com/mortgage-approval-delays-good-credit/)

**KYC / financial onboarding**
- 70% of firms lost clients in the past year to inefficient onboarding (67% 2024, 48% 2023); average abandonment about 10%; average annual AML/KYC operations spend US$72.9m per firm; 600 decision-makers, August 2025. The page says nothing about documents [vendor survey] — [Fenergo, Oct 2025](https://www.fenergo.com/newsroom/global-financial-institutions-struggle-with-rising-client-losses-and-compliance-costs-as-ai-adoption-increases-fenergo)
- 68% of 7,600 European consumers had abandoned a financial application (up from 63%); 38% had abandoned because they lacked the right identity documents (Signicat, "Battle to Onboard", published 2022) [vendor survey][excerpt] — [Signicat report](https://resources.signicat.com/btob-2022-full-report), [IBS Intelligence](https://ibsintelligence.com/ibsi-news/record-number-of-consumers-abandon-financial-apps-due-to-complex-id-checks). Old, and about not *having* documents, not uploading wrong ones.

**Tenant screening** (evidence is about fraud, not wrong type)
- 84.3% of responding US apartment firms had seen falsified pay stubs or income documents; 24.5% of bad debt on average attributed to fraudulent applications (NMHC/NAA, 75 firms, Nov 2023-Jan 2024) [primary, industry association] — [NMHC full results](https://www.nmhc.org/globalassets/research--insight/survey/nmhc_pulse_survey_operational_impact_rental_fraud_bad_dept_full_results.pdf)
- 67% of about 1,400 landlords had encountered a fraudulent application (2026) [vendor survey][excerpt] — [Checkr](https://checkr.com/resources/articles/2026-rental-fraud-report)

**Admissions / visas**
- iVisa says up to a third of tourist-visa denials in its 726,824 applications (Oct 2024-Oct 2025) stem from incomplete or inconsistent applications [vendor][excerpt] — [iVisa](https://www.ivisa.com/blog/visa-rejection-report-top-factors)
- UAE Ministry of Foreign Affairs: attestation requests can be rejected for, among other things, wrong document type or mismatched data, and rejected requests cannot be amended, only resubmitted [primary][excerpt] — [MOFA UAE](https://www.mofa.gov.ae/en/services/attestation)

**HR**
- 74% of employers lack full I-9 automation and 45% of HR teams fix I-9 errors at least monthly (Symmetry survey of 300) [vendor] [excerpt] — [Thomson Reuters](https://tax.thomsonreuters.com/news/most-employers-lack-full-i-9-automation-amid-stricter-penalties-for-violations-study-finds)

### Inferences
- The best ROI framing is "cost of one bounce" (rework minutes, days of delay, drop-off), measured per design partner. A type check addresses only part of NIGO/procedural failure; missing items, pages, dates, names, signatures and legibility probably matter as much or more.
- The SNAP result cautions that better upload tooling alone can move outcomes only slightly.
- Worked break-even: at $0.03 per check and a 5% wrong-upload rate, a customer pays $0.60 per bad upload caught. That pays off if a bounce costs a few staff minutes. Both inputs are assumptions.

### Gaps
- No rate of wrong-document-type uploads found for any sector.
- No sourced minutes-per-document manual review benchmark found (HR, insurance, lending or admissions).
- No university admissions or US/EU government-portal statistic on wrong uploads found.
- No tenant-screening statistic on incomplete or wrong uploads found.
- The NIGO figures of "30-70% (Datos Insights)" appeared in a search summary without a clearly attributable page; not used.

## 2. Which segments first, who buys, and would they just build it? (evidence against)

### Takeaway
The reachable buyers are small and mid-size portal or vertical-SaaS teams that collect documents and have manual reviewers but no ML team. The case against is serious: incumbents already ship this exact feature, per-page model cost is tiny, and verified-data feeds are replacing some uploads.

### Cited Findings
**Already built into products (2026)**
- Financial Cents (accounting practice software): checks each client upload against the requested type and date range and shows "This may be the wrong document" with Keep / Replace; article dated 9 October 2026 [primary product doc] — [Financial Cents](https://help.financial-cents.com/en/articles/17459993-ai-file-validation)
- Maxwell (mortgage point of sale): at upload checks legibility, password protection, requested type, page completeness and splitting; non-blocking keep/replace prompt; types added Jan-Mar 2026 [primary product doc] — [Maxwell](https://docs.himaxwell.com/platform-overview/lender-hub/borrower-tasks/ai-powered-document-validation)
- Others claiming the same: [Inscribe Collect](https://www.inscribe.ai/solution-explorer/document-collector-software), [Egnyte Document Portal](https://www.egnyte.com/products/document-portal), [DocumentLane](https://documentlane.ai/), [The Drive AI](https://thedrive.ai/blog/client-portal-software) [vendor][excerpt]. Klippa and IDfy sell validation/type-check APIs: [Klippa](https://www.klippa.com/en/dochorizon/document-verification/), [IDfy](https://www.idfy.com/document-validation/) [vendor][excerpt]
- Counter-note: Blend's help article describes only a file-format (non-PDF) warning, so not every incumbent does type checks — [Blend](https://help.blend.com/support/solutions/articles/156000319464-one-or-more-of-your-documents-may-be-blurry-incorrect-or-incomplete) [primary; other Blend features not checked]

**Build-it-yourself cost is very low**
- Claude Haiku 5.5 (released 7 October 2026), positioned for classification: $0.10 per million input tokens and $0.50 output for prompts up to 100k tokens — [Anthropic docs](https://platform.claude.com/docs/en/models/haiku-5-5/overview) [primary]
- A PDF page is typically 1,500-3,000 text tokens plus at most 1,568 image tokens — [Anthropic PDF docs](https://platform.claude.com/docs/en/build-with-claude/pdf-support) [primary]
- Gemini Flash-Lite is reportedly $0.30 / $2.50 per million tokens [excerpt, not confirmed on Google's page] — [Vertex pricing](https://cloud.google.com/vertex-ai/generative-ai/pricing)
- Hyperscaler and IDP classifiers exist off the shelf: Google custom classifier $5 per 1,000 pages (see section 3) — [Google](https://cloud.google.com/document-ai/pricing). Open-source pipelines with rule-first classify and LLM fallback exist — [py-idp](https://github.com/pdonohoe02/py-idp) [excerpt]

**Uploads being bypassed**
- Plaid pitches bank/payroll connections that verify income with "no document upload", but still offers document upload as a fallback for users who will not or cannot link [vendor][excerpt] — [Plaid auto lending](https://plaid.com/resources/lending/auto-lending-stop-stipulations/), [Plaid Income docs](https://plaid.com/docs/income/index.html.md)
- UAE central bank reportedly announced a national e-KYC platform in April 2026 that reduces re-collection of documents [secondary][excerpt; not confirmed with CBUAE] — [M2P](https://m2pfintech.com/blog/kyc-in-the-middle-east-banks-fintechs/)

### Inferences
- **Would they build it?** A team with one capable developer can make a demo in days (my estimate, not sourced). Cost per page on Haiku 5.5 is about 3,000-4,600 input tokens (~$0.0003-0.0005) plus a short answer (~$0.0001), so roughly $0.0004-0.0006 per page. What they will not get in days: per-type criteria management by non-engineers, evaluation on sample sets, false-rejection monitoring, encrypted/blurry/multi-document file handling, data retention controls, and model upgrades. That is the real product.
- **Segment ranking (judgment, not measured):**
  1. Vertical SaaS and agencies running client-upload portals (accounting, mortgage broking, property management, visa/immigration/attestation service firms, HR onboarding tools lacking AI). Short sales cycle, one integration serves many end users. Risk: they are also likeliest to build.
  2. Small and mid-size non-bank lenders and brokers, including GCC, India, Southeast Asia and Africa where bank/payroll APIs may be weaker (assumption, not verified). Buyer: head of operations or credit ops (pain), CTO or product lead (integration).
  3. Property management and tenant screening: they will want fraud detection, which type matching does not provide; specialists own it.
  4. Later or avoid at first: banks, insurers, government, universities (procurement, security review, data residency).
- **Buyer:** economic buyer is the operations owner who pays reviewers; the technical evaluator is the developer who can also say "we'll just call an LLM". Sell to teams where the first has budget and the second has no spare time.
- **Product implications:** default to a soft warning (keep/replace), matching Financial Cents and Maxwell; false rejections are the main adoption risk. Offer "match / no match / unsure" plus a reason. Type match must not be marketed as fraud or authenticity verification.
- Handling payslips, bank statements and IDs makes the startup a sensitive-data processor; expect security questionnaires, DPAs, zero/short retention and residency requests (GCC included), which raise the cost of a "small" product.

### Gaps
- No practitioner forum thread (Reddit, Hacker News) arguing build-versus-buy for this specific feature was found.
- No willingness-to-pay data, win/loss data, or evidence of a standalone "wrong upload" API company succeeding or failing.
- No GCC or MENA study of document-error rates or upload-time validation demand. Searches returned vendor blogs only.

## 3. Comparable pricing and a suggested range

### Takeaway
Raw classification is priced at $0.001-$0.015 per page; finished per-document products charge $0.08-$0.25 per document, often with a $500 monthly minimum. A sensible entry is per-document pricing around $0.02-$0.05 with a free tier and small monthly plans.

### Cited Findings (list prices seen 24 Dec 2026)
| Product | Price | Free tier / minimum | Source |
|---|---|---|---|
| Extend Classify | Instant $0.001/page; Standard $0.005/page (up to 100 classes); credits $0.01 | 10,000 free credits; no monthly minimum; Growth/Enterprise custom | [Extend docs](https://docs.extend.ai/general/how-credits-work) [primary] |
| Extend Verify | $0.03/page standard; $0.35/doc + $0.04/page agentic | as above | same |
| Google Document AI custom classifier | $5 per 1,000 pages to 1M, $3 above (unit inferred by fetch); plus hosting $0.05/hour (~$438/year) per processor version | - | [Google](https://cloud.google.com/document-ai/pricing) [primary] |
| LlamaParse Classify | 1 credit/page Fast, 2 Multimodal, plus 1 parse credit; $1.25 per 1,000 credits PAYG, $1 Pro | - | [LlamaIndex docs](https://developers.llamaindex.ai/llamaparse/general/pricing/) [primary] |
| Reducto Deep Classify | $15 per 1,000 pages (alpha; first 5 pages by default) | - | [Reducto](https://docs.reducto.ai/reference/credit-usage.md) [primary][excerpt] |
| AWS Textract Analyze Lending (classify + extract) | $0.07/page to 1M, then $0.055 (us-west-2) | 2,000 pages/month for 3 months (new customers) | [AWS](https://aws.amazon.com/textract/pricing/) [primary] |
| Veryfi (extraction, per document) | receipts $0.08; invoices/forms $0.16; bank statements/checks $0.25 | 100 docs/month free; Starter $500/month minimum; 1 cent off on annual | [Veryfi](https://www.veryfi.com/pricing/) [primary] |
| Mindee Starter | EUR 44/month for 500 pages | - | [Capterra listing](https://www.capterra.com/p/255574/Mindee/) [secondary][excerpt] |
| Nanonets | conflicting: "$500/month for 6,250 documents" vs $0.30 per AI block run | - | [Parseur comparison](https://parseur.com/blog/idp-pricing) [secondary][excerpt]; verify |
| Ocrolus, Inscribe (lending fraud/analysis) | custom quotes; Ocrolus mortgage billed per application or funded loan | none published | [Inscribe's comparison](https://www.inscribe.ai/fraud-detection/inscribe-vs-ocrolus), [G2](https://www.g2.com/products/ocrolus/pricing) [excerpt] |
| Azure custom classification | official page did not render the amount; secondary sources say $3 per 1,000 pages (one says $50) | 500 pages/month free | [Azure](https://azure.microsoft.com/en-us/pricing/details/document-intelligence/) [excerpt] |

No published price for Snappt or Klippa was found.

### Inferences: suggested launch pricing (hypothesis to test)
- **Meter:** one "document check" (include up to ~10 pages, extra pages or large files billed as additional checks). Buyers think in documents, and the page cap protects margin.
- **Free/test:** 100-250 live checks per month plus test-mode calls, no card.
- **Starter:** $49/month with 2,000 checks (~$0.025), overage $0.03.
- **Growth:** $249/month with 15,000 checks (~$0.017), overage $0.02.
- **Scale/Enterprise:** annual, from about $1,000/month; $0.005-$0.01 at high volume; SSO, SLA, DPA, residency.
- Avoid a $500 minimum at launch; avoid per-page headline pricing that invites comparison with $0.001/page raw classification.
- Margin: a 3-page document on Haiku 5.5 costs about $0.0015-0.002 in model spend, so $0.02-$0.03 leaves roughly 90% gross margin before OCR, storage, retries and support.
- Charge for value-adds (completeness, date/name match, legibility, review queue), which compare against Extend Verify's $0.03/page rather than raw classify.

### Gaps
- No pricing page found for a product sold purely as "did the user upload the right document".
- Volume discounts and enterprise floors for IDP vendors are not public.

## 4. What buyers expect at launch and later; login, auth and billing costs

### Takeaway
Version 1 needs API keys with test/live separation, a usage view, a hard spend cap, email/social login with teams, and clear data-retention terms. SAML/SCIM, audit-log export and a contractual SLA can wait for the first enterprise deal and belong in a higher tier.

### Cited Findings
**Expectations**
- Enterprise-readiness guides treat SSO, SCIM and audit logs as table stakes, suggesting SSO first; audit logs should cover authentication, permission changes, data access, admin actions and exports, immutable and exportable [vendor][excerpt] — [WorkOS checklist 2026](https://workos.com/blog/enterprise-readiness-checklist-2026), [Start with Identity](https://startwithidentity.com/articles/b2b-saas-enterprise-readiness/)
- Developer APIs commonly isolate test and live modes with mode-prefixed keys — [Dodo Payments](https://docs.dodopayments.com/features/api-keys), [Creem](https://docs.creem.io/getting-started/test-mode.md); and sign webhooks with a dedicated secret and retry on non-200 — [Paystack](https://support.paystack.com/en/articles/2123458), [Chargeflow](https://docs.chargeflow.io/docs/platforms/connect/developers) [primary examples][excerpt]
- Gating SSO behind higher tiers is common but criticised ("SSO tax"), often cited as 2-4x the base price; one survey of 82 SaaS apps found 33 include SSO on every paid plan [secondary][excerpt] — [1Password](https://1password.com/blog/explaining-the-backlash-to-the-sso-tax), [Start with Identity](https://startwithidentity.com/articles/sso-tax-explained/)

**Auth provider costs**
- WorkOS: AuthKit free to 1M MAU, then $2,500/month per extra 1M; SSO $125/connection/month (1-15), $100 (16-30), $80 (31-50), $65 (51-100), custom above; audit log streaming $125/month per SIEM connection; retention $99/month per 1M events — [WorkOS](https://workos.com/pricing) [primary]
- Clerk: free Hobby; Pro $25/month ($20 annual); Business $300/month ($250 annual); 50,000 monthly retained users included; one enterprise connection on paid plans, then $75 (2-15), $60 (16-100); 100 organizations free, B2B add-on $100/month — [Clerk](https://clerk.com/pricing) [primary]
- Auth0: free to 25,000 MAU with 1 enterprise connection; B2B Essentials $150/month (3 connections), Professional $800/month (5), extra connections $100/month, at 500 MAU starting tier — [Auth0](https://auth0.com/pricing) [primary]

**Usage billing costs**
- Stripe Billing pay-as-you-go: 0.7% of billing volume, usage-based billing included up to 100M events/month (payment processing fees are separate) — [Stripe](https://stripe.com/billing/pricing) [primary][excerpt]
- Metronome (Stripe acquisition completed January 2026) is an add-on; a third-party guide gives Metronome Starter 0.8% + $0.04 per 1,000 events, Lago about $0.02 per 1,000 events [secondary][excerpt, unreliable tables] — [Startupik](https://startupik.com/usage-based-billing-platform-cost-startups/)

### Inferences
| Feature | v1 | Later / paid tier |
|---|---|---|
| Login: email magic link + Google/Microsoft, orgs, basic roles | yes | custom roles |
| SAML/OIDC SSO, SCIM | no | enterprise, on demand |
| API keys (rotate, test/live), test mode with canned results | yes | scoped keys, IP allowlist |
| Synchronous response, idempotency, clear error codes, published latency | yes | - |
| Webhooks | optional (only needed for async/large files) | signed, retried |
| Usage dashboard, per-type results, alerts and hard spend cap | yes | exports |
| Sample-file testing and versioned criteria per document type | yes (core differentiator) | A/B, accuracy reports |
| Audit log (config changes, key use) | record from day one | export/streaming |
| SDKs | OpenAPI spec + JS/TS and Python snippets, plus a drop-in upload widget | more languages |
| Retention setting (default: do not store files), DPA, sub-processor list | yes | residency (EU, GCC), SOC 2 / ISO 27001 |
| SLA | status page only | contractual uptime for enterprise |

- Recommended auth: WorkOS AuthKit or Clerk, both near-free at launch; pass SSO cost ($75-125 per connection per month) through in an enterprise tier. Recommended billing: Stripe usage-based billing; no separate metering vendor at launch.

### Gaps
- No independent buyer survey ranking these features for document or developer APIs.
- No sourced norms for SLA percentages or spend-cap expectations for small API vendors.

## 5. Intelligent document processing market size

### Takeaway
Most 2026 estimates cluster around $3-4B, but others differ by about 3x. Treat them as a rough sign of an active category, not as the addressable market for this product.

### Cited Findings (all third-party market-research estimates, [excerpt])
- Grand View Research: $3.0B (2025), about $3.9B (2026), $29.7B by 2033, 33.8% CAGR — [Grand View](https://www.grandviewresearch.com/industry-analysis/intelligent-document-processing-market-report)
- Mordor Intelligence: $3.17B (2026), $7.18B by 2031, 17.8% CAGR — [Mordor](https://www.mordorintelligence.com/industry-reports/intelligent-document-processing-market)
- Global Market Insights: $2.88B (2025), $3.62B (2026), $24.99B by 2035 — [GMI](https://www.gminsights.com/industry-analysis/intelligent-document-processing-market)
- Fortune Business Insights: $10.57B for 2025 — [Fortune](https://fortunebusinessinsights.com/intelligent-document-processing-market-108590)
- Gartner (older forecast): $2.09B by 2026, 13% CAGR 2021-2026 — [Gartner](https://www.gartner.com/en/documents/5073331)

### Inferences
- Forecast CAGRs (13% to 34%) and base years (about $2B to $10B+) disagree too much for a pitch deck to quote one number without the range. Definitions probably differ.
- Build the sizing bottom-up: number of reachable portals x monthly uploads x price per check. Example (assumption): 200 customers x 5,000 checks x $0.02 = $20k per month, $240k per year. Reaching material revenue needs high-volume accounts or added checks.

### Gaps
- No estimate for the narrow "upload-time document validation" segment, and no reliable GCC/MENA IDP market figure found. Everest Group figures not found.
