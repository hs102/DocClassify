# DocClassify plan

_Last updated: 24 December 2026_

## Goal

Tell a user straight away when they upload the wrong document, before it reaches the business's portal.

Classifying documents from a plain-language description is already sold by several companies. Our product is what surrounds it: rules a non-technical customer can write and test, clear messages for the uploader, simple integration and careful handling of sensitive files.

**Approach:** prove accuracy and demand first, then build the API, then the console and billing.

## Decisions so far

These are working recommendations from the research. Change them here if we decide otherwise.

| Topic | Decision |
|---|---|
| Verdicts | `match`, `no_match` and `needs_review`, each with a reason |
| Wrong uploads | Warn by default; blocking is the customer's choice |
| Models | Test Jev 1.16 and Microsoft-Decision-1.1; keep the model replaceable |
| LLM fallback | Leave room for it; switch it on only if tests show it helps |
| Dates and sums | Checked in code, not by the model |
| File storage | Delete after checking by default |
| Login | Email, Google and Microsoft first; company SSO when a customer needs it |
| Wording | "Document type match", never "verified" or "authentic" |

## Phase 0: Prove it works

### 0A. Model test

Build a small command-line tool that runs a folder of labelled documents through each model and reports the mistakes. It can later power the console's test screen.

- [x] Set up the project, with API keys and real documents excluded from git
- [x] Define about five document types with accept and reject rules
- [ ] Collect 300-500 labelled documents we are allowed to use, including lookalikes and poor phone photos
- [x] Extract text from digital PDFs; turn scanned pages into images
- [ ] Add Jev 1.16 and Microsoft-Decision-1.1 behind one shared interface
- [ ] Compare text and image input for each model
- [ ] Report errors, review rate, response time and cost for each document type
- [ ] Tune the cutoffs on one part of the documents and score on the rest
- [ ] Test whether an LLM recheck fixes more unclear cases than it breaks

**First run (24 December 2026):** Perplexity's free Decider V1.3 and Decider Flash V1.3 caught 12 of 12 wrong documents and rejected none of 9 good ones, on made-up samples. V1.3 sent 2 good documents to review and Flash sent 4. Free models are for development only; Jev and Microsoft still need testing.

Use made-up or properly cleared documents until the provider terms are settled. Made-up documents can test the tool, but not real-world accuracy.

**Starting cutoffs (assumptions):** `no_match` below 0.15, `match` above 0.85, `needs_review` in between.

**Pass marks (proposed):**

| Measure | Target |
|---|---|
| Correct documents wrongly flagged | Under 2% |
| Wrong documents caught | At least 90% |
| Sent to review | Under 15% |
| Response time | 95% within 2 seconds |

### 0B. Customer test

- [ ] Interview companies that run client upload portals, starting with software vendors and agencies
- [ ] Ask how often wrong files arrive and what each one costs them
- [ ] Sign 5-10 design partners
- [ ] Test willingness to pay; aim for at least three

### 0C. Provider and legal questions

- [ ] Ask TypeSafe in writing about resale, production use of images, payslips and IDs, retention, processing location and uptime
- [ ] Check Microsoft's terms and EU hosting for the same uses
- [ ] Check what OpenRouter's `zdr` option for Jev guarantees
- [ ] Get legal advice for the first target countries

**Move on when** the pass marks are met, a provider's terms allow our use, and at least three partners would pay. If accuracy fails, fix the rules or file handling first. If nobody will pay, stop or focus on one industry.

## Phase 1: Core API

- [x] Endpoint that takes an expected type and a file, and returns a verdict and reason
- [x] Separate test and live API keys
- [x] File type, size and page limits
- [x] Isolated file processing with no network access, using bubblewrap on Linux. Tested on Ubuntu 24.04 (WSL) with simulated hijacked workers
  - [ ] Test it on the real server before launch: standard Ubuntu 24.04 servers and Docker can block bubblewrap by default. If so, the API refuses to start
  - [ ] Later: limit which system calls a worker can make (seccomp)
- [x] Quality check for blank, blurry and locked files before any model call
- [x] Versioned document type definitions
- [x] Shadow mode that logs verdicts without affecting users
- [x] Usage records that contain no document contents

**Done when** one design partner is running it in shadow mode.

## Phase 2: Customer console

- [ ] Sign-in and teams. Email and password, invite links, owner and member roles work. **Still to do:**
  - [x] Google and Microsoft sign-in (still needs credentials from the project owner to switch on)
  - [ ] Send invites and password resets by email. Until then an owner can claim any address, so check who asks for a reset
- [x] Document type editor with accept and reject rules
- [x] Test screen for sample files, showing what gets wrongly flagged
- [x] API key management
- [x] Usage dashboard with alerts and a hard spending cap (the cap counts checks; alerts are console banners, not emails)

**Done when** a customer can set up and publish a document type without our help.

## Phase 3: Launch

- [x] Upload widget with short-lived tokens and accessible messages ([design](WIDGET.md))
- [ ] Usage-based billing
- [x] API documentation and examples
- [ ] Security page, data processing agreement and list of sub-processors
- [ ] Load test and external penetration test

**Starting price to test:** a small free tier, $49 a month for 2,000 checks and $249 a month for 15,000.

## Later, when customers need it

- Company SSO (SAML)
- SOC 2 or ISO 27001
- Hosting in specific countries
- Forgery and tamper detection
- Office and ZIP files

## Main risks

| Risk | Response |
|---|---|
| Good documents are flagged | Warn by default, test on samples, use shadow mode |
| Customers build it themselves | Compete on setup, testing and user experience |
| Provider terms rule out our use | Settle them in Phase 0; keep the model replaceable |
| Jev's image support is not production-ready | Compare with Microsoft on real scans and photos |
| Hidden text in a file misleads the model | Ask narrow questions, limit retries, never treat a match as a security check |
| Sensitive data leaks | Delete files by default, keep contents out of logs, isolate processing |

## Open questions

1. Which countries and languages come first? This affects hosting, privacy rules and model choice.
2. Where can we get documents we are allowed to test with?
3. Which industry do we start with?
4. Which tech stack do we use?
