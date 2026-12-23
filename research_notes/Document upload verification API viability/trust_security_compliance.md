# Trust, security, privacy and product design for a real-time document-checking B2B API

Research date: 24 December 2026. Labels used below: **[LAW]** legal or regulator text (including drafts), **[COMM]** commentary or vendor material, **[VENDOR-TERMS]** a provider's own contract or documentation. Access date for all links is 24 December 2026 unless a publication date is given.

## Priority list: what goes in v1, what can wait, what to add

### Takeaway
V1 needs a processor-grade data posture (DPA, short or zero retention, known sub-processors and regions), hardened file handling, a narrow "is this the right type of document and is it usable" scope that does not judge the person or claim authenticity, and a reason code plus override on every non-match. SOC 2 Type II, ISO 27001, tamper detection and KSA/UAE in-country hosting can follow unless a first customer demands them.

### Cited Findings
- The facts behind each item are cited in the sections below.

### Inferences
This whole list is the researcher's judgment drawn from the findings below.

**Must be in v1 (in priority order)**
1. Data minimisation: process in memory, delete the file after the response by default, never log document content or extracted text; keep only verdict, reason code, type ID, confidence, model version, timestamp, hash.
2. Art. 28 DPA, public sub-processor list with change notice, SCCs/transfer basis, breach notice to customers within 72 hours or less.
3. Provider terms: zero data retention with each model and OCR vendor before real personal data flows (TypeSafe ZDR account; Microsoft modified abuse monitoring approval). A region setting that is honoured end to end (no Global deployments for EU data).
4. File-intake hardening: type allowlist, magic-byte check, size/page/pixel/decompression limits, sandboxed no-network parsing, patched or no Ghostscript, malware scan, password-protected rejection with its own reason code. Accept bytes only; no file URLs in v1.
5. Tenant isolation, hashed and rotatable API keys, per-key rate limits, short-lived browser upload tokens (never a secret key in the end user's browser), SSO/MFA for the config portal.
6. Three-state result (match / no match / uncertain) with machine-readable reason codes, and an "uncertain" path that goes to the customer's human review, not an auto-reject.
7. Scope guardrails: criteria may describe the document, not judge the person. Lint criteria; refuse or warn on amounts, eligibility, nationality, health, "good/bad". State in contract and UI: "type match is not authenticity".
8. Prompt-injection controls: document text is data, fixed answer schema, deterministic checks alongside the model, per-customer test set before a criteria change goes live, versioned criteria.
9. Warn-by-default, override path, accessible error messages (WCAG 2.2 AA).

**Can wait**
- SOC 2 Type I then Type II (start evidence collection early); ISO 27001; HIPAA-style or sector certifications.
- UAE/KSA in-country deployment (until a GCC customer signs; but design for per-region deployment now).
- LLM fallback (adds a sub-processor and an injection surface; if added, same ZDR/region terms).
- Fetch-by-URL ingestion; archives (ZIP); Office formats.
- Tamper/AI-generation detection (buy, as a separate optional signal).

**Product improvements worth adding**
- Client-side pre-checks before upload (blur, resolution, glare, cropping, page count, password-protected).
- "Wrong type detected: this looks like a utility bill, we need a bank statement" feedback.
- Missing-page and date-range/recency checks for statements and payslips (deterministic where possible).
- Shadow mode (log only) before a customer turns on blocking; false-reject dashboard and override feedback loop.
- A published "trust page": retention, sub-processors, regions, limitations.
- Self-hosted or customer-cloud deployment option later, for banks and GCC public sector.

### Gaps
- No direct evidence on which certifications early buyers of this exact product category require.

## Privacy law: processor duties (GDPR), US financial rules, GCC, residency

### Takeaway
The vendor is a processor and needs an Art. 28 contract, controlled sub-processing, a transfer basis and deletion duties. Payslips and IDs can easily contain special-category data or government ID numbers that at least one chosen model vendor (TypeSafe) tells customers not to submit unless necessary and lawful.

### Cited Findings
**EU**
- [LAW] A processor acts only on documented instructions (including for transfers), binds staff to confidentiality, applies Art. 32 security, assists with data-subject rights and Arts. 32–36, deletes or returns data at end of service, and allows audits — [GDPR Art. 28](https://gdpr-info.eu/art-28-gdpr/) (unofficial consolidated copy)
- [LAW] Sub-processors need prior specific or general written authorisation, a right to object to changes, flow-down of the same obligations; the initial processor stays fully liable; a processor that decides purposes and means becomes a controller — [GDPR Art. 28](https://gdpr-info.eu/art-28-gdpr/)
- [LAW] Art. 9 prohibits by default processing of racial/ethnic origin, political or religious belief, trade-union membership, genetic data, biometric data used to identify, health and sex-life data, subject to listed exceptions (e.g. explicit consent, employment law) — [GDPR Art. 9](https://gdpr-info.eu/art-9-gdpr/)
- [COMM] The EU–US Data Privacy Framework was upheld by the General Court on 3 September 2025 and is on appeal to the CJEU (C-703/25 P); it remained in force in autumn 2026 but is contested — [IAPP](https://iapp.org/news/a/european-general-court-dismisses-latombe-challenge-upholds-eu-us-data-privacy-framework), [litigation status](https://captaincompliance.com/education/eu-us-data-privacy-framework-litigation-status-2026/)

**Model providers (sub-processors)**
- [VENDOR-TERMS] TypeSafe DPA: customers should not submit GDPR special-category data, government ID numbers, payment-card data, precise geolocation, biometric/genetic data or children's data unless necessary and permitted by law (§2.6(d)); the schedule lists sensitive-data safeguards as "None intended"; EU SCCs incorporated; sub-processors by general authorisation with 15 days' notice; breach notice within 72 hours; deletion within 30 days on instruction, backups excepted; audit at most once a year — [TypeSafe DPA](https://typesafe.ai/legal/data-processing)
- [VENDOR-TERMS] TypeSafe ZDR: for confirmed ZDR accounts, input/output is not stored after the response, not trained on; request metadata is still kept; excludes file storage, batch, agents, third-party platforms and legal-hold/abuse exceptions — [TypeSafe ZDR](https://typesafe.ai/legal/zdr)
- [COMM] Jev is hosted in the United States; no default retention period is stated outside ZDR; ZDR is requested by enterprise customers — [jevwiki legal summary](https://jevwiki.ai/wiki/reference/legal-and-data.md) (unofficial)
- [VENDOR-TERMS] TypeSafe says it holds SOC 2 Type II, report available through its Trust Center — [TypeSafe help](https://help.typesafe.ai/articles/8595205272-can-typesafe-provide-security-documents-or-complete-our-vendor-assessment)
- [VENDOR-TERMS] Models sold by Azure (page updated 15 December 2026): prompts are not used to train or shared with model providers; processed in the chosen geography unless a Global or DataZone deployment is used; flagged samples may be stored for abuse review unless modified abuse monitoring is approved; modified abuse monitoring will not be available for models first released on or after 15 January 2027 — [Microsoft Learn](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/data-privacy)
- [VENDOR-TERMS] Microsoft-Decision-1.1 is offered "Direct from Azure", accepts text and up to 8 images per call, and is not to be the sole decision-maker in credit, employment, housing, insurance, education, healthcare or legal-rights decisions — [Foundry model catalog](https://ai.azure.com/catalog/models/Microsoft-Decision-1.1)

**US**
- [COMM, summarising 16 CFR 314] Financial institutions under the GLBA Safeguards Rule must select service providers with adequate safeguards, require them by contract and periodically assess them — [Rescana](https://www.rescana.com/learn/compliance/glba-safeguards-service-providers/)
- [COMM] FTC-covered institutions must notify the FTC within 30 days of events affecting 500+ consumers; consumer notice comes from state breach laws — [SaltyCloud](https://www.saltycloud.com/blog/glba-data-breach-notification/)
- [COMM] California exempts GLBA-covered data only, not the institution; applicant/employee data is generally not GLBA data — [s90 on CCPA GLBA exemption](https://s90.com/insights/articles/ccpa-glba-exemption-financial-firms)
- [COMM] State GLBA exemptions differ (entity-level vs data-level); several state changes take effect 1 January 2027 — [risktemplate table](https://risktemplate.com/reference/state-privacy-laws-glba-exemption/), [s90](https://s90.com/insights/articles/glba-exemption-state-privacy-laws-2027)
- [LAW] California's CCPA regulations package (ADMT, risk assessments, cybersecurity audits) was approved 22 September 2025 with effect 1 January 2026 — [CPPA](https://cppa.ca.gov/regulations/ccpa_updates.html); [COMM] ADMT duties for "significant decisions" (including hiring and pay) apply from 1 January 2027 — [s90](https://s90.com/insights/ccpa-automated-decision-making-rules-2027)

**Saudi Arabia**
- [COMM] SDAIA's transfer regulation (dated September 2024) relies on safeguards such as four SCC templates (including controller-to-processor and processor-to-processor), binding common rules or accreditation, with a transfer risk assessment; no adequacy list had been published as of September 2026 — [King & Spalding](https://www.kslaw.com/news-and-insights/international-personal-data-transfers-under-saudi-arabias-data-protection-law), [Profectus](https://profectus.sa/resources/pdpl-cross-border-transfer)
- [COMM] On 6 October 2026 SDAIA opened consultation (closed 5 November 2026) on **draft** amendments that would make in-Kingdom storage the default and apply a 72-hour breach notice to any breach; no adoption found — [Clyde & Co](https://www.clydeco.com/en/insights/2026/10/sdaia-publishes-draft-amendments-to-the-pdpl), [draft summary](https://azizme.com/en/blog/saudi-pdpl-draft-store-data-in-kingdom)

**UAE**
- [COMM] As of early December 2026 the Executive Regulations to Federal Decree-Law 45/2021 had not been issued; once issued, organisations get six months to comply (extendable) — [Business CISO](https://business-ciso.com/blog/uae-pdpl-executive-regulations-status), [ITSecNow](https://itsecnow.com/post/uae-pdpl-in-2026-the-executive-regulations-still-arent-issued-heres-what-applies-today). One other site claims they were issued; treated as unreliable.
- [COMM] DIFC and ADGM run separate data-protection regimes — [DEV checklist](https://dev.to/aamin_ai_d2bf67890397e6af/uae-data-protection-and-cybersecurity-compliance-a-2026-checklist-for-private-companies-2i32)

### Inferences
- Payslips often show union dues, sick pay or disability allowances, and IDs carry ID numbers and photos, so assume special-category and government-ID data will arrive regardless of the customer's intent. The controller needs the Art. 9 basis; the vendor should get TypeSafe's written position on payslips/IDs before launch.
- Bank statements contain account numbers and transaction detail (which can reveal health, religion or union membership).
- Masking account/ID numbers before the model call is a cheap risk reducer, but needs OCR first and cannot be done for image-only input without an extra step.
- For GCC banks and government, expect to need in-country processing; US-only Jev would likely be a blocker for Saudi customers if the draft passes.

### Gaps
- Did not retrieve EDPB Opinion 22/2024 on sub-processor chains, GDPR Art. 22 / CJEU case law on automated decisions, or DPIA requirements.
- Saudi PDPL sensitive/credit-data rules, processor duties and penalties, SAMA and NCA cloud rules: not researched successfully. A single-source claim of a new UAE Central Bank data-residency duty was not verified.
- CCPA service-provider contract terms were not retrieved.
- The TypeSafe sub-processor list itself was not retrieved. The DPA does not state a processing location.

## EU AI Act status (December 2026): is type checking high-risk?

### Takeaway
A pure "which category is this document / is it complete" check fits the Art. 6(3) narrow-procedural exemption as the Commission's **draft** guidelines read it, but authenticity, credibility or eligibility judgments about a person's evidence push toward high-risk. Annex III obligations now apply from 2 December 2027.

### Cited Findings
- [LAW] Regulation (EU) 2026/1744 (Digital Omnibus on AI), published 24 July 2026, in force 27 July 2026, moves Annex III high-risk obligations to 2 December 2027 and Annex I to 2 August 2028; providers relying on Art. 6(3) must still document their assessment before market placement (registration content streamlined) — [EUR-Lex](https://eur-lex.europa.eu/eli/reg/2026/1744/oj)
- [LAW – DRAFT, non-binding, 19 May 2026] Art. 6(3) exempts: narrow procedural task; improving a completed human activity; detecting decision patterns; preparatory task. Conditions are alternative but interpreted narrowly — [draft guidelines ¶86–88](https://table.media/assets/documents/draft_guidelines_on_the_classification_of_high_risk_ai_annex_iii_7mxr3yiz2gw3uppjpwvvndd8ioi_128561.pdf) (mirror of the Commission PDF; official landing page: [digital-strategy](https://digital-strategy.ec.europa.eu/en/library/draft-commission-guidelines-classification-high-risk-ai-systems))
- [DRAFT] Recital 53 examples of narrow procedural tasks include a system that "classifies incoming documents into categories"; a system that flags incomplete forms for return to the applicant could be exempt — [¶91–93](https://table.media/assets/documents/draft_guidelines_on_the_classification_of_high_risk_ai_annex_iii_7mxr3yiz2gw3uppjpwvvndd8ioi_128561.pdf)
- [DRAFT] Categorising data as "useful/less useful", scoring or ranking is not a narrow procedural task; completeness/format checks without risk score, flag or triage of individuals are exempt — same document (¶93 and point 7(c) examples)
- [DRAFT] A system that produces a specific recommendation or evaluation of the case is not preparatory (¶108). In the migration context, systems assessing reliability of evidence "should in principle be classified as high-risk", e.g. document-morphing detection — same document
- [DRAFT] Always high-risk if the system profiles natural persons; a component inside a larger system whose joint output materially influences the decision cannot use the filter (¶89–90) — same document
- [DRAFT] For creditworthiness (Annex III 5(b)), AI whose **main** intended use is financial-fraud detection, including detecting forged IDs, income statements and bank statements, falls outside that use case; AML/CFT is not covered by this exception (¶306–309) — same document
- [COMM] No final guidelines found; the latest status check located (October 2026) showed only the draft, with adoption targeted by end-2026 — [Commission draft page](https://digital-strategy.ec.europa.eu/en/library/draft-commission-guidelines-classification-high-risk-ai-systems), [overview](https://confir.eu/eu-ai-act-high-risk-guide/commission-guidelines-2026)

### Inferences
- Design the product as Recital 53 classification/completeness checking, and write that intended purpose into docs and terms. Customer-written criteria are the main way to drift out of it ("income at least X", "statement shows no overdraft", "looks genuine").
- The 5(b) fraud carve-out is specific to creditworthiness; do not assume it covers employment or public-benefit uses of authenticity checks.
- Keep a short written Art. 6(3) assessment from launch; it is cheap and buyers will ask.

### Gaps
- Did not verify whether final guidelines appeared between October and 24 December 2026, or check Art. 50 applicability (likely minor for a non-generative classifier).
- Annex III point 1 biometrics (relevant only if face matching is ever added to ID checks) was not researched.

## Enterprise buyer demands, certification cost and timeline

### Takeaway
Buyers increasingly ask about SOC 2, pen tests, ZDR and sub-processors. A lean first-year SOC 2 Type II is estimated at about $20k–35k all-in by one consultancy, others say much more; ISO 27001 audit fees about $8k–25k before implementation costs and internal time.

### Cited Findings
- [COMM, 12 Sep 2026, consultancy] Under-50-employee startup: SOC 2 Type II audit $8k–18k; pen test $4k–8k; compliance platform $6k–15k/yr; all-in year one $20k–35k; readiness 1–4 weeks, remediation 4–12 weeks, observation 3–12 months, report 4–6 weeks; Type I about 3–4 months — [SecureLeap SOC 2](https://www.secureleap.tech/blog/soc-2-certification-cost)
- [COMM] Other vendor guides give higher ranges (roughly $30k–150k first year, 6–15 months for Type II) — [aliteq](https://aliteq.com/soc-2-for-ai-startups-cost-timeline-2026), [ledgerism](https://ledgerism.net/soc-2-audit/) (figures seen via search summaries only, not page-verified)
- [COMM, 27 Jan 2026, consultancy] ISO 27001 Stage 1+2 audit $8k–15k (10–25 staff), implementation/vCISO $15k–40k extra, platform $7.5k–30k/yr, surveillance 30–50% of initial audit fee, DIY 500–800 internal hours; no calendar timeline given — [SecureLeap ISO 27001](https://www.secureleap.tech/blog/cost-of-iso-27001-certification-for-saas-startup)
- [COMM] AI vendor questionnaires now ask whether ZDR is offered, what it excludes (abuse logs, caches, backups) and who approves it — [polygraf template](https://www.polygraf.ai/ai-compliance-library/enterprise-ai-vendor-security-assessment-questionnaire/), [safeguard.sh](https://safeguard.sh/resources/blog/enterprise-ai-procurement-questions-data-use-retention)

### Inferences
- Sequence: DPA + security page + one external pen test + ZDR at launch; SOC 2 Type I when the first enterprise deal asks; Type II after; ISO 27001 when selling into EU enterprise or GCC.
- "Zero retention" claims must cover your own logs, queues, error trackers and backups, not just model vendors.

### Gaps
- No independent (non-vendor) survey of buyer requirements or audit prices found. No GCC-specific certification demands (NCA, SAMA, Dubai ISR) researched.

## File-upload security

### Takeaway
Parsing untrusted PDFs and images is the largest direct technical risk. Follow OWASP's upload and SSRF cheat sheets and assume the parser will be compromised.

### Cited Findings
- [OWASP] Set size limits, and apply them after decompression; ZIP is not recommended; scan with AV/sandbox (beware data leakage to public services such as VirusTotal); use Content Disarm and Reconstruct for PDF/DOCX (strip JavaScript, launch actions, embedded files) where others will open the file; generate server-side filenames; store outside webroot/on a separate host; authenticate uploaders so limits can be enforced — [File Upload Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html). The sheet, as fetched, does not address password-protected files.
- [OWASP] For URL fetching: don't accept complete URLs; allowlist hosts; block private/loopback/link-local and metadata addresses; validate resolved IPs to stop DNS rebinding; disable redirects; egress firewall — [SSRF Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)
- [COMM, 2026] CVE-2026-39919: heap overflow in Ghostscript JPEG 2000 decoding allows RCE from a crafted PDF; affects 9.21–10.07.1, fixed in 10.08.0; the `-dSAFER` sandbox reportedly did not prevent it; no in-the-wild exploitation reported — [BleepingComputer](https://www.bleepingcomputer.com/news/security/ghostscript-flaw-lets-hackers-hijack-servers-via-pdf-uploads/), [SecurityOnline](https://securityonline.info/ghostscript-vulnerability-cve-2026-39919/)
- [GOV] GOV.UK gives distinct messages for wrong type, too big, empty, virus, password-protected and failed upload — [GOV.UK file upload](https://design-system.service.gov.uk/components/file-upload/)

### Inferences
- Run parsing/rendering in a disposable sandbox with no network, no secrets, CPU/memory/time limits; rasterise pages and send images/text onward, never the original active file.
- Add page-count and pixel-dimension caps (decompression-bomb images).
- Tenant isolation: tenant ID on every object and query, per-tenant keys for any stored data, no cross-tenant caching by file hash.
- The API does not store-and-serve files, so CDR matters less for the vendor, but the customer portal still receives the original: say clearly that a "match" is not a malware clearance.

### Gaps
- No pdf.js/MuPDF/PDFium advisories or OWASP multi-tenant guidance retrieved.

## Prompt injection and customer-written criteria

### Takeaway
Uploaded documents are attacker-controlled model input, and decision models are not immune: a November 2026 preprint reports high attack success against them, including jev-1.14.

### Cited Findings
- [Preprint, not peer-reviewed] S1-Evo attacks on typed "System-1" decision models: 71.99% mean attack success rate over four benchmarks and three models; 57.47% high-confidence success on jev-1.14 (agent routing/moderation/authorisation benchmarks, not document checking) — [arXiv 2611.16937](https://arxiv.org/abs/2611.16937)
- [OWASP] LLM01:2026: no single control suffices; recommends strict output schema validated in code, filtering every modality including OCR text, stripping invisible Unicode, labelling external content, deterministic policy checks, adaptive-attacker testing; scenarios include instructions embedded in a PDF and hidden in images — [OWASP LLM01:2026](https://genai.owasp.org/llm2026/llm012026-prompt-injection/)
- [Research] Hidden prompts in structured documents (e.g. PDFs) are a studied problem with proposed detection — [PhantomLint](https://arxiv.org/pdf/2508.17884)
- [Research] EchoLeak (2025): zero-click indirect injection against a production assistant — [arXiv 2509.10540](https://arxiv.org/pdf/2509.10540)

### Inferences
- A fixed-option decision model limits the damage to a wrong verdict (no tool use or exfiltration), but a wrong "match" is exactly the failure an uploader wants. Treat "match" as a convenience signal, not a security gate.
- Controls: compare the PDF text layer with OCR of the rendered page (hidden text mismatch), strip invisible characters, ask the type question against all configured types plus "other" and "cannot tell", flag instruction-like text.
- Customer criteria are untrusted input too: version them, lint for vague, contradictory, discriminatory or decision-type criteria, require a sample test set with pass rates before publishing, rate-limit and never let one tenant's criteria touch another's requests.

### Gaps
- No confirmed real-world incident of injection against a document-intake classifier was found. No source found specifically on customer-authored classification criteria as an attack or quality risk.

## Forged and AI-generated documents; tamper detection

### Takeaway
AI-generated document fraud is rising according to detection vendors, though flagged rates in one network are small. A type match says nothing about authenticity; offer tamper detection later as a separate, bought-in signal.

### Cited Findings
- [VENDOR, 8 Jul 2026] Inscribe (US financial-institution network only): 4x rise in monthly AI-flagged document volume June 2025–May 2026; bank statements about one in four AI flags; template fraud still 2–3x more common than wholly AI-generated; AI-edited genuine documents not counted — [Inscribe mid-year](https://www.inscribe.ai/blog/reports-ai-document-fraud-mid-year-2026)
- [VENDOR] Inscribe puts the AI-generated flag rate at 0.016%–0.109% of processed documents (May 2025–May 2026) — [Inscribe 2026 report](https://www.inscribe.ai/reports/2026-document-fraud-report) (seen via search summary; not page-verified)
- [VENDOR/COMM] Detection vendors include Resistant AI, Inscribe, Ocrolus (quote-based) and others with per-document APIs quoted around $0.05–0.50, e.g. Extend $0.10, Atomara from $0.05 — [Extend list](https://www.extend.ai/resources/best-document-fraud-detection-apis), [paperwork.to](https://paperwork.to/blog/best-document-fraud-detection-software), [Atomara](https://atomara.io/platforms) (vendor claims, search-summary level)
- [LAW – DRAFT] Document authenticity/morphing detection can be high-risk in eligibility contexts, while financial-fraud detection is carved out of creditworthiness (see AI Act section) — [draft guidelines](https://table.media/assets/documents/draft_guidelines_on_the_classification_of_high_risk_ai_annex_iii_7mxr3yiz2gw3uppjpwvvndd8ioi_128561.pdf)

### Inferences
- Call the result "document type match", never "verified", "valid" or "authentic"; put that wording in the API field names, docs and terms.
- Basic PDF metadata/incremental-save checks are cheap but easily defeated (re-scan, screenshot) and generate false positives (legitimate re-saves). If added, return as an advisory "review" signal to the business only, not to the uploader.

### Gaps
- No independent accuracy benchmark for any tamper/AI-generation detector; no regulator or police figure on the prevalence of forged payslips/statements. "Who does it well" cannot be answered from evidence; pilot on own data.

## Upload-time UX

### Takeaway
Government design guidance supports specific, fix-oriented messages; accessibility rules require status and error announcements. Evidence on quantified benefits of real-time feedback is vendor-grade only.

### Cited Findings
- [GOV] Error messages should say what went wrong and how to fix it, without jargon — [GOV.UK error message](https://design-system.service.gov.uk/components/error-message/)
- [GOV] Specific wording per upload failure, e.g. "The selected file is password protected" — [GOV.UK file upload](https://design-system.service.gov.uk/components/file-upload/)
- [GOV, 2017] Avoid asking for uploads where possible and offer more than one method — [GOV.UK design notes](https://designnotes.blog.gov.uk/2017/02/14/some-design-tips-for-uploading-things)
- [STANDARD] WCAG 2.2 SC 4.1.3 (AA): status messages must be programmatically determinable without moving focus (live regions/role=status for progress and success, role=alert for errors) — [W3C](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html)
- [VENDOR/COMM, unverified] Claims that real-time quality feedback cut upload drop-off (e.g. 33% to 18%) and that users asked to re-upload abandon far more often; sources conflict and lack primary studies — [High Five Studio](https://highfivestudio.co/posts/kyc-doc-upload-resumes-at-72-29-resubmit-the-same-id/), [CheckFile](https://www.checkfile.ai/en-US/blog/digital-onboarding-kyc-reduce-dropoffs-compliance)
- [VENDOR-TERMS] Microsoft-Decision-1.1 supports a "cannot tell" answer and expects the integrator to set confidence thresholds and escalation — [catalog](https://ai.azure.com/catalog/models/Microsoft-Decision-1.1)

### Inferences
- Warn by default, hard-block only deterministic failures (unreadable, encrypted, malicious, wrong file type). For model "no match", show the reason and allow "submit anyway", flagged for review. This also supports the preparatory/procedural positioning, since no one is rejected by the model alone.
- False rejections are the costliest error for the customer (abandonment, support load, possible unfairness to people with poor cameras, non-Latin scripts or non-standard employers). Measure false-reject rate per type and language; test Arabic and bilingual documents for GCC.
- Show reasons from a fixed catalogue (wrong type, blurry, cropped, pages missing, too old, password-protected), not free model text; decision models produce no rationales, so ask one question per criterion to derive the reason.
- Offer camera capture, multi-file/page upload and keyboard/screen-reader-operable controls.

### Gaps
- No peer-reviewed or government user research on upload-time automated feedback, warn-vs-block, or the cost of false rejections was found. GOV.UK error guidance for specific blur/crop checks not found.
