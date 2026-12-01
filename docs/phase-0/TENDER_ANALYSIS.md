# Tender Analysis: SECI RfS No. SECI/C&P/IPP/15/0009/26-27 (700 MW ISTS Solar, C&I-1)

**How this was produced:**
- The 128-page PDF was converted to per-page text with `pdftotext -layout`. Every page has a text layer, so no OCR was needed.
- The full text was read and extracted into the tables below, with PDF page numbers (printed page = PDF page − 1) and clause references.
- The e-RA example tables (p.50–51) were also checked visually.

**Independently re-verified against the PDF text by grep** (✅ exact wording matched):
- 700 MW total, 50–700 MW per bidder in multiples of 10 MW (p.9, cl. 4.1 and 5.1)
- EMD INR 8,00,000/MW (p.21, 16.1)
- PBG INR 20,00,000/MW/Project (p.23, 17.1)
- Success charge INR 1,00,000/MW + taxes (p.25, 18.1)
- S_E = 0.8 × S_T capped at 700 MW (p.50, 40.2)
- L1 + 2% range rule and time-stamp tie-break (p.52, 41.2)
- Declared CUF ≥ 25% with a +10%/−15% band (p.13, 8.1)
- Net worth ≥ INR 80,00,000/MW (p.45, 36.1)
- Trading margin INR 0.07/kWh (p.61)
- No occurrence of "ceiling" anywhere in the text

Other rows come from the full read and are **not individually re-verified**. Treat them as a high-quality draft and check them against the cited page before any legal or commercial reliance.

## Key takeaways for the product

1. **The winning band is L1 + 2%.** Only bidders whose final e-RA tariff is ≤ 1.02 × L1 can win, *even if capacity is left unallocated* (cl. 41.2). This dominates bid strategy: being "cheap enough" is relative to the lowest bidder, not to a fixed price.
2. **Awarded capacity S_E = min(0.8 × total qualified bid capacity, 700 MW)** (40.2). Below 875 MW of total bids, less than 700 MW is awarded. Before the e-RA only the single highest bidder is eliminated, and only when subscription is high.
3. **There is no tariff ceiling in the RfS.** SECI has only a discretionary right to annul (42.2–42.3). Any ceiling used in the app is a user or historical assumption.
4. **Partial award to the marginal bidder:** acceptance is mandatory at ≥ 50% of quoted capacity (or the EMD is forfeited), and refusal is allowed below 50% (41.4–41.5). The no-project-below-50 MW rule applies.
5. **Cash and guarantee exposure** scales with MW: EMD ₹8 lakh/MW, PBG ₹20 lakh/MW, success charge ₹1 lakh/MW + GST, net worth ₹80 lakh/MW.
6. **Commissioning risk is a cliff, not a slope.** Any delay up to 3 months encashes the PBG pro-rata to the capacity not yet supplying. Beyond that, capacity is cut.
7. **SEZ/EOU location gives an ALMM exemption** (35.2), which is a capex lever. The sample bid model assumes ALMM List-II cells (see CROSS_SOURCE_ANALYSIS).
8. **Terms that depend on the PPA/PSA** (shortfall compensation, payment security, late payment surcharge, change in law, escalation) are **not in this PDF**.

---

**Source:** `assessment-files/tender.pdf` (128 PDF pages; printed page = PDF page - 1). Text checked against `tender_layout.txt`; the e-RA example tables on PDF p.50-51 were checked visually.
**Page refs** are **PDF page numbers** from the `[PDF PAGE n]` markers, not printed page numbers.
**Column legend:** Val? = can software check it (Y/N/Partial). Affects = Fin (financial model) / Auction (auction sim) / Both / Neither.
**Scope note:** The RfS often says "as per PPA" (for example on CUF shortfall compensation, payment security, LPS and Change in Law). The **standard PPA/PSA is NOT part of this PDF**. Anything that depends on it is marked **Not found (PPA)**.
No amendments or corrigenda are included in this PDF (see §6).

---

## 1. Tender overview

| Requirement | Value | Unit | PDF page | Clause | Short verbatim excerpt | Interpretation | Val? | Affects | Ambiguity/conflict |
|---|---|---|---|---|---|---|---|---|---|
| Issuer | Solar Energy Corporation of India Ltd (SECI) | - | 1, 8 | Cover; 2.7 | "SECI has issued this RfS in the capacity of “Intermediary Procurer”." | SECI buys from the SPD and resells back-to-back. It is a trader, not the end buyer | N | Neither | - |
| RfS no. / date | SECI/C&P/IPP/15/0009/26-27 dated 03.09.2026; ISN-ETS code SECI-2026-TN000027 | - | 1 | Cover | "RfS No. SECI/C&P/IPP/15/0009/26-27 dated 03.09.2026" | Identifier | Y | Neither | - |
| Technology | Solar PV, "technology agnostic" within PV | - | 9 | 3.6 | "the selection of Projects would be technology agnostic." | Crystalline, thin-film, CPV and others are all allowed (Format 7.9) | N | Fin | - |
| Total tendered capacity | 700 | MW (AC) | 9 | 4.1 | "Selection of Solar PV Projects for a total capacity of 700 MW will be carried out through e-bidding followed by e-Reverse Auction process." | Hard cap. The capacity actually awarded is S_E ≤ 700 (see §4) | Y | Auction | Capacity awarded can be < 700 (S_E rule) |
| Min bid capacity per bidder (group) | 50 | MW | 9 | 5.1 | "submit a single bid offering a minimum quantum of Contracted Capacity of 50 MW and" | One bid per corporate group, ≥ 50 MW | Y | Auction | - |
| Max bid capacity per bidder (group) | 700 | MW | 9 | 5.1 | "a maximum quantum of 700 MW, in the prescribed formats." | A bidder may bid the whole tender | Y | Auction | - |
| Capacity multiple | 10 | MW | 9 | 5.1 | "The Projects shall be quoted in multiples of 10 MW only." | Each project, and so the total, is a multiple of 10 MW | Y | Auction | Partial award granularity is not stated (§6) |
| Max allocation per bidder (group) | 700 | MW | 10 | 5.2 | "cumulative Contracted Capacity to be allocated to a Bidder including its Parent, Affiliate or Ultimate Parent or any Group Company shall be up to 700 MW" | **No single-bidder share limit below 100%** | Y | Auction | - |
| One bid per group | Multiple bids → all of the group's bids invalid | - | 10, 36 | 5.4; 25(g) | "multiple bids from same company including its Parent/ Ultimate Parent/Affiliates/Group Companies shall make all the bids submitted by the group invalid." | Group = 10% shareholding test (43.29). A 10-26% common holder is allowed with Format 7.8A | Partial | Auction | - |
| PPA term | 25 years **from SCSD** | years | 6, 27 | 1.3; 20.2 | "The PPAs shall be valid for a period of 25 years from the SCSD." | The term is anchored to SCSD, not to COD. A late COD shortens the operating years | Y | Fin | Extension beyond 25 years needs mutual agreement (20.8) |
| Offtake structure | SPD → SECI (PPA) → Buying Entity (PSA), back-to-back | - | 6, 28 | 1.4; 20.6 | "sale of such power to the Buying Entity(ies) entirely on back-to-back basis" | SECI's obligations are only back-to-back. The real credit risk is the C&I buyer | N | Fin | Buyer is unnamed: "details of Buying Entity shall be intimated at a later date" (p6) |
| Buying Entity | EOU of one C&I consumer in Odisha. Green H2/NH3 use | - | 6, 45, 56 | 1.4; 35.2; 43.12 | "sold to the EOU of the Buying Entity i.e. a C&I consumer located in the State of Odisha, India." | A single industrial offtaker means concentrated counterparty risk | N | Fin | Buyer identity and credit rating not disclosed |
| Point of drawl | Paradeep ISTS Substation, Odisha | - | 12 | 7.5 | "The Point of Drawl for the Buying Entity shall be Paradeep ISTS Substation located in the State of Odisha, India." | Charges beyond the Delivery Point are paid by the buyer (7.10/7.11) | N | Neither | - |
| PSA before PPA | PPA is signed only after the PSA | - | 27 | 20.1 | "The PPA(s) will be signed after signing of PSA(s) for the respective Project(s)." | Award risk: if no PSA is signed, the LoA lapses after 12 months (42.4) | N | Both | - |
| Project location | Any SEZ or EOU-designated area in India. Multi-site allowed | - | 10 | 6.1 | "The Projects shall be located in Special Economic Zones (SEZs) or areas designated as Export Oriented Units (EOUs) of India" | Title says "in India". Scope (BIS A, 3.1) restricts to SEZ/EOU | Partial | Fin | SEZ/EOU status risk sits with the SPD and is not CIL/FM (20.11) |
| Location/delivery point change | Allowed up to FC deadline. New Start Date of Connectivity ≤ min(31.12.2028, ED + 24 months) | date | 10 | 6.3 | "on or before 31st December 2028 or the date as on 24 months from the Effective Date of PPA, whichever is earlier." | Needs SECI approval and a final connectivity grant | Y | Neither | - |
| ISTS connectivity at bid | Final connectivity grant with Start Date ≤ 31.12.2028, submitted with Format 7.1 | date | 12 | 7.6 | "the Bidder shall have been granted connectivity with a Start Date of Connectivity on or before 31st December 2028." | A hard eligibility gate. A third-party grant needs an Annexure-H undertaking | Y | Auction | Annexure-H is mislabelled as a second "Annexure-G" (p128) |
| Allowed substations | 4 categories (existing margin / augmentation / CTU plan / CEA 500 GW plan) | - | 12 | 7.6 | "Bids indicating substations outside the above four choices will be liable for rejection." | Eligibility check | Partial | Neither | - |
| Bidding system | Single-stage, two-envelope e-tender followed by e-RA | - | 3, 7, 108 | BIS(C); 2.1; Annex-A | "A Single Stage, Two-Envelope Bidding Procedure will be adopted" | Envelope I is techno-commercial, Envelope II is the financial bid (first-round tariff) | Y | Auction | - |
| Bid submission deadline | Not in document | - | 4 | BIS(K) | "As per NIT on ISN-ETS portal" | Dates in the clauses (e.g. 10.10.2026, 21.10.2026) are **examples only** | N | Auction | **Not found.** Need the NIT |
| Techno-commercial opening | After the EMD offline deadline (bid deadline + 2 working days) | - | 4, 48 | BIS(L); 38.1 | "Bid opening (online) will be done only after the deadline for submission of EMD." | Example: bids at 21.10 → opening 24.10 | Partial | Neither | Exact date not given |
| e-RA date | Intimated by email. Advance notice ≥ 1 week; invite ≥ 2 h before | - | 4, 51 | BIS(M); 40.3 | "Date and time of e-RA shall be intimated through email." | - | N | Auction | Not found |
| Pre-bid meeting | As per NIT | - | 4 | BIS(J) | "Scheduled as per NIT on ISN-ETS portal and/or SECI website." | - | N | Neither | Not found |
| Greenshoe / additional capacity | **None** | - | - | - | Searched "greenshoe", "additional capacity" | Not found in the RfS | - | Auction | Not found |
| CFA / subsidy | None | - | 7 | 1.7 | "No separate Central Financial Assistance is envisaged" | - | N | Fin | - |
| Bid validity | 12 months from the last bid date. LoA tariff valid until PPA signing | months | 39, 65 | 28; F7.1 item 13 | "remain valid up to the date as on 12 months from the last date of submission of response to RfS (“Bid Validity”)." | - | Y | Neither | - |

## 2. Technical

| Requirement | Value | Unit | PDF page | Clause | Short verbatim excerpt | Interpretation | Val? | Affects | Ambiguity/conflict |
|---|---|---|---|---|---|---|---|---|---|
| Declared CUF (min) | ≥ 25 | % annual | 13 | 8.1 | "The declared/revised annual CUF shall in no case be less than 25%." | Declared per project in Format 7.1 ("Proposed CUF") | Y | Fin | - |
| CUF tolerance band | +10% / -15% of declared | % | 13 | 8.1 | "achieve annual CUF within + 10% and -15% of the declared value till the end of the PPA duration of 25 years" | Most likely relative: declared 25% → band 21.25%-27.5% | Partial | Fin | Relative vs absolute (percentage points) is not stated. **Confirm** |
| CUF revision | Once, within year 1 after full-capacity supply, upward only | - | 13 | 8.1 | "The revised CUF shall be greater than the CUF initially quoted by the Bidder." | Then fixed for the PPA term | Y | Fin | - |
| CUF formula | CUF = X MWh / (Y MW × 8766) × 100. Y = Contracted (AC) Capacity | - | 55-56 | 43.9 | "CUF= (X MWh/(Y MW*8766)) X100%." | Measured at the Delivery Point (ISTS), so net of losses up to there | Y | Fin | - |
| CUF year basis | Year 1 = 12 months from commencement. Then Apr-Mar. Last = 12 months before expiry | - | 14 | 8.1 | "the annual CUF will be calculated every year from 1st April of the year to 31st March next year." | Overlapping measurement windows in year 1-2 (example 24.07.2028 → 23.07.2029, then 01.04.2029 onward) | Y | Fin | Overlap means some energy is counted twice |
| Shortfall penalty | Per PPA | - | 14 | 8.2 | "such shortfall shall be dealt with as per the applicable provisions of the PPA." | **Compensation rate Not found (PPA)**. Force Majeure exempts shortfall | N | Fin | **Not found.** Need the standard PPA |
| Excess generation purchase price / cap | Not stated. SECI must buy only up to Contracted Capacity. Above max AC, energy is not counted | - | 28, 29, 121 | 20.5; 20.7; Annex-B 9 | "the excess generation during that period shall not be considered under PPA." | Energy above +10% CUF: price **Not found (PPA)** | N | Fin | 20.5 ("buy the entire power") vs the CUF max limit |
| SCSD | Effective Date + 24 months (full capacity) | months | 17 | 9.2(a) | "the full Project capacity shall be the date as on 24 months from the Effective Date of the PPA" | ED = SECI's PPA intimation + 15 days (20.4(ii)) | Y | Fin | - |
| Max delay window | SCSD + 3 months | months | 17 | 9.2(b) | "limited to the date as on 3 months from the SCSD or the extended SCSD (if applicable)." | After this the capacity is cut and the PPA partly terminated | Y | Fin | - |
| Delay penalty (≤ 3 months) | **Entire PBG encashed pro-rata** to the capacity not yet supplying | - | 17 | 9.2(c) | "the total PBG amount for the Project shall be encashed on pro-rata basis and proportionate to the Contracted Capacity that has not commenced supply of power." | Not per-day: any delay costs the full pro-rata PBG (₹20 lakh/MW) | Y | Fin | No per-day graduation. Steep step |
| Delay > 3 months | Contracted capacity reduced to what is commissioned. PPA terminated for the balance. PBG encashed | - | 17 | 9.2(d) | "the Contracted Capacity shall stand reduced/amended to the Project Capacity that has commenced supply of power" | - | Y | Fin | - |
| SCSD extension (ISTS/connectivity delay) | Revised to readiness + 30 days, if the delay is attributable to CTU/transmission licensee | days | 17-18 | 10 | "SCSD for such Projects shall be revised as the date as on 30 days subsequent to the readiness of the" | SECI decides case by case | N | Fin | Discretionary |
| LDs passed through | Buyer's GNA LDs caused by SPD delay are passed to the SPD | - | 18 | 10 | "such damages/penalty shall be passed on to the SPD." | Uncapped pass-through exposure | N | Fin | Amount unknown |
| Part commissioning | Min 50 MW per part (last part = balance). SCSD not altered | MW | 16 | 9.1 | "the minimum capacity for acceptance of first and subsequent part(s) shall be 50 MW (with the last part being the balance Contracted Capacity)" | - | Y | Fin | Conflict: Annex-B 9(iii) "multiple of 10 MW per unit" and a "20 MW" example (p121) |
| Early commissioning | Allowed at SPD risk. 15 days notice. Buyer gets priority, then SECI, else open market until SCSD | days | 18 | 11 | "such power will be purchased by SECI at the PPA tariff and sold to the Buying Entity at the PSA tariff" | Upside before SCSD if the buyer accepts | N | Fin | - |
| Infirm power | If buyer takes it, paid at Applicable Tariff. Unauthorised third-party sale → compensation | - | 16 | 9 | "then such power shall be purchased at the Applicable Tariff (as per Article 9.1 of PPA)." | - | N | Fin | - |
| Commissioning notices | Preliminary notice ≥ 60 days, advance ≥ 30 days. Trial run ≥ 7 days. Docs ≥ 30 days before trial run, full set 15 days before COD | days | 14-15 | 9 | "at least 30 days prior to trial run of the Project" | - | Partial | Neither | Conflict: Annex-C installation report "at most 7 days prior" (p122) |
| ALMM | **Exempted** under SEZ/EOU framework (MNRE Circular 1/74/2023-NT dt 27.05.2024) | - | 9, 45 | 3.3; 35.2 | "in order to avail exemption from Approved List of Models and Manufacturers (ALMM) requirements" | Imported modules and cells allowed. This is a big capex lever | N | Fin | Exemption is conditional on keeping SEZ/EOU status. Losing it is SPD risk (20.11) |
| ALMM List-II (cells) / DCR | **Not found** | - | - | - | Searched "List-II", "DCR", "Domestic Content" | No DCR requirement in the RfS | - | Fin | Not found |
| New equipment rule | **Not found** | - | - | - | Searched "new", "unused", "second-hand" | Annex-B sets IS/IEC standards and NABL test certificates instead | - | Neither | Not found |
| Module standards & warranty | IS/IEC 61215/61730 etc. Output ≥ 90% at 10 yrs, ≥ 80% at 25 yrs. 10-yr product warranty. 5-yr BoS and inverter | % | 117-119 | Annex-B 1, 5 | "should not be less than 90% at the end of 10 years and 80% at the end of 25 years." | Sets a degradation floor for the model (~0.8%/yr in the first 10 yrs) | Partial | Fin | - |
| DC/AC sizing | DC ≥ AC. DC overloading allowed. Max AC at Delivery Point = Contracted Capacity | - | 120-121 | Annex-B 9 | "Higher DC capacity arrays so as to achieve AC capacity limit as mentioned above" | DC:AC ratio is free. Table shows only a 50 MW template row | Partial | Fin | Template remnant |
| Interconnection voltage | ≥ 220 kV at ISTS. Pooling lines ≥ 220 kV, individual lines ≥ 33 kV | kV | 11, 58-59 | 7.1; 43.30; 43.45 | "Minimum voltage level for interconnection at the ISTS shall be 220 kV." | - | Y | Fin | - |
| Transmission up to Delivery Point | SPD pays all (line, wheeling, SLDC, SOC, MOC, losses) | - | 11 | 7.4 | "The entire cost of transmission including cost of construction of line, wheeling charges, SLDC/Scheduling charges, SOC, MOC, maintenance, losses etc." | Capex + O&M cost in the model | N | Fin | - |
| Beyond Delivery Point | Buyer obtains GNA and pays charges/losses | - | 13 | 7.10; 7.11 | "Transmission charges and losses beyond the Delivery Point (as applicable) during supply of power to the Buying Entity, shall be borne by the Buying Entity." | Bears on buyer's landed cost (and annulment risk) | N | Both | - |
| Scheduling / DSM | SPD handles forecasting, scheduling and deviation settlement | - | 13 | 7.8 | "any financial implication on account thereof shall be borne by the SPD." | DSM cost line in the model | N | Fin | - |
| Metering | At Delivery Point (ISTS substation). CEA Metering Regs 2006. Pooling: sub-meters, losses apportioned by monthly generation | - | 12, 58-59 | 7.7; 43.30; 43.45 | "Metering shall be done at this interconnection point where the power is injected into." | - | N | Fin | - |
| O&M obligations | No explicit O&M clause. AWS (35.5), cyber security (35.6), 24x7 monitoring access (Annex-B 7), RFID per module (Annex-B 6), maintain line to Interconnection Point (7.2) | - | 11, 45, 119-120 | as listed | "SPD shall install and maintain GPS enabled Automatic Weather Station (AWS)" | Opex items only | N | Fin | - |
| Repowering | Allowed at SPD cost. Purchase capped at Contracted Capacity | - | 29 | 20.7 | "SECI/Buying Entity will be obliged to buy power only up to the Contracted Capacity as per the PPA." | - | N | Fin | - |
| Clearances | Apply within 90 days of ED | days | 21 | 15 (Note) | "apply for all the necessary approvals, permits and clearances not more than 90 days from the Effective Date of the PPA" | - | Partial | Neither | - |
| Financial Closure | SCSD - 6 months. 100% funding tie-up | months | 29 | 21.1-21.3 | "The Projects shall achieve Financial Closure by the date as on 6 months prior to the SCSD/ extended SCSD." | - | Y | Fin | - |

## 3. Financial

| Requirement | Value | Unit | PDF page | Clause | Short verbatim excerpt | Interpretation | Val? | Affects | Ambiguity/conflict |
|---|---|---|---|---|---|---|---|---|---|
| Cost of RfS document | 50,000 + GST (non-refundable) | INR | 3 | BIS(F) | "Amount: INR 50,000/- (Indian Rupees Fifty Thousand Only) + applicable GST" | Bid cost | Y | Fin | MSE exempt (13) |
| Bid processing fee | 20,00,000 + GST | INR | 3 | BIS(G) | "Amount: INR 20,00,000 + applicable GST for the response to RfS" | Not refunded once bids are opened (31) | Y | Fin | - |
| EMD amount | 8,00,000 per MW | INR/MW | 4, 21 | BIS(H); 16.1 | "Earnest Money Deposit (EMD) for an amount of INR 8,00,000/MW (Indian Rupees Eight Lakh/MW Only) per Project" | 700 MW → ₹56 Cr. 50 MW → ₹4 Cr | Y | Both | MSEs exempt (13) |
| EMD form | BG (Format 7.3A, scheduled commercial bank, SFMS to IDFC First) / POI (PFC/REC) / Insurance Surety Bond. e-BG OK | - | 21-23 | 16.1-16.8 | "Electronic Bank Guarantee (e-BG) is also acceptable against EMD under this RfS." | One EMD for all capacity, or one per project (26.1) | Partial | Neither | - |
| EMD validity | 12 months from last bid date + ≥ 30-day claim period. ≤ 7-day shortfall tolerated | months | 21 | 16.1-16.2 | "valid for 12 months from the last date of bid submission" | - | Y | Neither | - |
| EMD offline deadline | Original to SECI within 2 working days of bid deadline. Must be issued on/before the deadline | days | 36 | 26.1 | "until the date as on 2 working days after the closing date of bid submission." | Late → bid cancelled, fees forfeited | Y | Auction | - |
| PBG amount | 20,00,000 per MW per Project | INR/MW | 23 | 17.1 | "Performance Bank Guarantee (PBG) for a value @ INR 20,00,000/MW/Project" | 700 MW → ₹140 Cr. Submitted before PPA signing | Y | Fin | BIS(I) lists PBG "Applicable" with no amount |
| PBG validity | SCSD + 12 months, + ≥ 30-day claim | months | 23 | 17.1 | "validity period up to (& including) the date as on 12 months after the SCSD of the Project." | BG fee runs about 3+ years | Y | Fin | - |
| PBG return | Within 45 days of full (or part) commencement | days | 24 | 17.9 | "within 45 days of successful commencement of supply of power from the full Project Capacity" | - | Y | Fin | - |
| Success charge | 1,00,000 per MW + taxes on awarded capacity. 50% within 30 days of LoA, 50% before PPA deadline (20.4) | INR/MW | 25 | 18.1 | "Success Charges @ INR 1,00,000/MW (Indian Rupees One Lakh/MW Only) + applicable taxes, corresponding to the capacity awarded as per the LoA" | 700 MW → ₹7 Cr + 18% GST (GST rate not stated) | Y | Fin | GST rate not specified ("applicable taxes") |
| Success charge late fee | 1,000/MW/day + GST (1st instalment) | INR/MW/day | 26 | 18.2 | "delay charges @Rs. 1000/MW/day + applicable GST until the date of payment" | Non-refundable | Y | Fin | - |
| Success charge refund | Refunded (no interest) if SECI can't sign the PPA for reasons not attributable to the bidder | - | 40 | 31 Note | "the 1st and 2nd installment of the Success Charges, as paid by the Successful Bidder will be refunded" | - | N | Fin | - |
| Net worth | ≥ 80,00,000 per MW of quoted capacity (FY 2025-26, or ≥ 7 days before deadline) | INR/MW | 45 | 36.1 | "Net-Worth of the Bidder should be equal to or greater than INR 80,00,000/MW (Indian Rupees Eighty Lakh/MW Only) of the quoted Contracted Capacity" | 700 MW → ₹560 Cr. 50 MW → ₹40 Cr. Affiliates may count (36.3) | Y | Auction | Limits the max capacity a bidder can quote |
| Liquidity (any ONE of) | (i) Turnover ≥ 37,25,550/MW; (ii) PBDIT ≥ 7,45,110/MW; (iii) LoC sanction ≥ 9,31,390/MW | INR/MW | 46 | 36.2 | "the Bidder shall be required to demonstrate at least one of the following parameters" | 700 MW: TO ₹260.79 Cr / PBDIT ₹52.16 Cr / LoC ₹65.20 Cr. "Other Income" is excluded from turnover | Y | Auction | - |
| Financial year basis | FY 2025-26 (FY 2024-25 if not audited). No mixing of periods | - | 47 | 36.9; 36.10 | "In case the audited accounts for FY 2025-26 are not available, audited accounts for FY 2024-25 may be submitted." | - | Partial | Neither | 36.10 cites "clause 38.1 & 38.2" (should be 36.1/36.2) |
| Tariff structure | Single fixed tariff in INR/kWh for all projects | INR/kWh | 105-106 | F7.11 Notes 1, 3 | "Tariff requirement shall be quoted as a fixed amount in Indian Rupees only. Conditional proposals shall be summarily rejected." | Flat for 25 years is implied | Partial | Both | **Escalation: Not found.** Flat profile assumed. Confirm against PPA Art. 9 |
| Tariff ceiling / upper limit | **None stated** | - | 54 | 42.2; 42.3 | "SECI reserves the right to cancel any or all of the bids in view of higher tariff discovered after e-RA." | Implicit ceiling only. SECI may annul if no buyer or if the tariff is "higher" | N | Auction | **No explicit ceiling.** Searched "ceiling", "upper limit", "maximum tariff" |
| Trading margin | 0.07 | INR/kWh | 61 | 43.64 | "shall be @ INR 0.07/kWh." | Charged by SECI on top, so buyer's price = PPA tariff + ₹0.07 (+ transmission) | Y | Both | Whether it is additive (not deducted from the SPD) is implied, not stated |
| Payment security / LC / PSM | **Not found (PPA)** | - | - | - | Searched "Letter of Credit", "LC", "Payment Security" | - | - | Fin | Not found |
| Payment terms / Late payment surcharge | **Not found (PPA)**. Only "late payment charges" for success charges (18.2) | - | 26 | 18.2 | "shall attract late payment charges stipulated in Clause 20.4 of the RfS." | - | - | Fin | Not found for energy invoices |
| Change in Law / GST / safeguard duty | **Not found (RfS)**. SEZ/EOU loss is not CIL. Format 7.12 cost data has no bearing on CIL | - | 29, 107 | 20.11; F7.12 | "these risks do not constitute a “Change in Law” or “Force Majeure” under the RfS and PPA/PSA." | - | N | Fin | CIL mechanism in PPA (not provided) |
| Fiscal incentives | Bidder's own risk. No effect on tariff | - | 6 | 1.5 | "this will not have any bearing on the applicable tariff." | - | N | Fin | - |
| Taxes on SECI charges | All SECI charges attract applicable taxes | - | 35 | 24.16 | "shall attract applicable taxes on each transaction, irrespective of the same being mentioned in the RfS/PPA." | - | N | Fin | - |
| Equity lock-in | Bidder ≥ 51% in SPV and no change of control until SCSD + 1 yr. Only direct subsidiaries (Scenario 1) | % | 31-32, 44 | 22.3-22.5; 34.9 | "shall not fall below 51% at any time prior to 01 (one) year after the SCSD" | Constrains exit/refinancing | Partial | Fin | - |

## 4. Auction rules (most important)

| Requirement | Value | Unit | PDF page | Clause | Short verbatim excerpt | Interpretation | Val? | Affects | Ambiguity/conflict |
|---|---|---|---|---|---|---|---|---|---|
| Stages | Step 1 techno-commercial → Step 2 financial (first-round tariff) ranking/shortlist → Step 3 e-RA | - | 48-49 | 38-40 | "After this step, the shortlisted bidders shall be invited for the Reverse Auction." | - | Y | Auction | - |
| What is quoted | ONE "First Round Tariff" (INR/kWh) for all projects, plus quoted capacity (Format 7.1) | INR/kWh | 38, 49 | 26.2(II); 39.3 | "only a single tariff bid for all the Projects applied for, shall have to be filled online in the Electronic Form" | Two tariffs → non-responsive (F7.11 Note 1) | Y | Auction | - |
| Tariff precision | 2 decimals. Extra digits **truncated** | INR/kWh | 49 | 39.3 | "If it is quoted with more than two digits after decimal, digits after first two decimal places shall be ignored." | 1.637 → 1.63 | Y | Auction | Words prevail over figures (F7.11 Note 4) |
| Tariff disclosure | Tariff anywhere other than the financial bid → non-responsive | - | 36 | 25(d) | "Any indication of tariff in any part of response to the RfS, other than in the financial bid." | - | Partial | Auction | - |
| Ranking (Step 2) | Ascending tariff. Equal tariffs share a rank | - | 49 | 39.6; 39.8 | "all the Bidders with same tariff shall be considered of equal rank/ standing in the order." | Example: B3 and B4 both L3 at ₹1.53 | Y | Auction | - |
| Few bidders | If only 1-2 bidders qualify, opening the financial bid is at SECI's discretion | - | 49 | 39.5 | "only one or two Bidder(s) is/are eligible for the next stage, opening of the financial bid of the Bidder(s) will be at the discretion of SECI." | Tender may be scrapped | N | Auction | - |
| Notation | T = number of qualified bidders. S_T = total qualified bid capacity. S_k = cumulative capacity to the k-th serial bidder | - | 50 | 40.2 | "Sk = Cumulative capacity till the ‘k’th serial number bidder (not the ‘k’th rank bidder)" | S_T is defined only through the examples ("Total bid capacity...=ST") | Y | Auction | S_k is defined but unused |
| Capacity eligible for award S_E | S_E = 0.8 × S_T, capped at 700 MW, i.e. **S_E = min(0.8·S_T, 700)** | MW | 50 | 40.2 | "In case ST>700 MW, SE = 0.8 X ST subject to maximum eligible capacity being 700 MW." | If S_T < 875 MW, less than 700 MW is awarded. S_T = 700 → S_E = 560 (Scenario 2) | Y | Auction | Not said whether S_E is recomputed after H1 elimination. Note (b) makes it 700 either way |
| e-RA shortlist (i) | If 0.8·S_T ≤ 700 → all T qualified bidders go to e-RA (n = T) | - | 50 | 40.2(i) | "all the techno-commercially qualified bidders whose financial bids are in line with the RfS provisions, will be shortlisted for e-RA." | No elimination when subscription is low | Y | Auction | - |
| e-RA shortlist (ii) | If 0.8·S_T > 700 → only the **single highest-tariff (H1) bidder** is eliminated (n = T-1) | - | 50 | 40.2(ii) | "The lowest ranked bidder, i.e. the bidder quoting the highest tariff (the “H1 bidder”) shall be eliminated at this stage" | A mild filter: only the worst bidder drops | Y | Auction | - |
| Elimination exceptions | No elimination if H1 is tied, or if 0.8 × (S_T - H1 capacity) ≤ 700, or if fewer than 3 bidders would remain | - | 50 | 40.2 Note (a),(b) | "80% of the total bid capacity after such elimination remains more than the tendered capacity" | Condition: 0.8·(S_T - cap_H1) > 700 AND n ≥ 3 | Y | Auction | **Scenario-1 example lists all 8 bidders shortlisted although n = 7** (H1 = B6 should drop). Example is internally inconsistent (p51, checked visually) |
| Tie at shortlist | Equal-tariff bidders all go through if within the n-th rank | - | 49 | 39.7 | "All Bidders with same tariff shall be eligible for reverse auction round (provided their rank is equal to or less than nth Bidder" | - | Y | Auction | Cites "Clause 39.2" (should be 40.2) |
| e-RA notice | Advance email ≥ 1 week before to all qualified bidders (not a shortlist). System invite ≥ 2 h before, to shortlisted bidders only | - | 51 | 40.3 | "at least two hours before the scheduled start time of Reverse Auction, a system generated email for invitation" | - | N | Auction | - |
| Start price | Each bidder's own first-round tariff | INR/kWh | 51, 115 | 40.4(i),(v)(a); Annex-A Rule 4 | "Tariff quoted by the bidders in Financial Bid (Second Envelope)" | No common ceiling or start price | Y | Auction | - |
| Login | 15 min before start. Own tariff shown | min | 51 | 40.4 | "Shortlisted bidders for Reverse Auction will be able to login into the ISN-ETS portal of reverse auction 15 minutes before the start time" | - | N | Auction | - |
| Decrement | Min ₹0.01/kWh below the bidder's **own** current tariff. Any lower value allowed. No increases | INR/kWh | 51 | 40.4(ii),(iii) | "The minimum decrement value for tariff shall be INR 0.01 per kWh." | Not relative to L1. Bidders can jump down freely | Y | Auction | - |
| No increase | Tariff can never be raised | - | 51 | 40.4(iii) | "at any stage, increase in tariff will not be permissible." | - | Y | Auction | - |
| Capacity fixed in e-RA | Quoted capacity cannot change | - | 51 | 40.4(iv) | "the Bidder shall not have the option of changing the total Contracted Capacity offered while quoting tariff during reverse auction." | - | Y | Auction | - |
| Information visible | Each bidder sees all bidders' pseudo-ID, last tariff and capacity in real time | - | 51 | 40.4(v)(b) | "The list of all the Bidders with their following details: Pseudo Identity, last quoted tariff and offered Contracted Capacity." | Open, transparent descending auction | Y | Auction | - |
| Duration | 30 min initial | min | 52, 115 | 40.4(vi); Annex-A Rule 2 | "The initial auction period will be of 30 (thirty) minutes with a provision of auto extension by 8 (eight) minutes from the scheduled/extended closing time." | - | Y | Auction | - |
| Auto-extension trigger | +8 min if a bid in the last 8 min **changes that bidder's zone** (Section 5). Unlimited extensions | min | 52, 115 | 40.4(vi); Annex-A 3-3.3 | "Such auto extension shall be effected if by way of reduction in tariff, a Bidder causes a change in its zonal placement at that instant." | Closes when there is no zone change for 8 min | Y | Auction | **Conflict:** Annex-A Rule 3 triggers on *any* "last bid received" in the last 8 min |
| Zones | Green = full award. Orange = partial. Red = none, if the auction closed now ("subject to Clause 41") | - | 52 | 40.4(vi) | "Orange Zone: This zone consists of the Bidders who may be allocated a part of their full quoted Project capacity" | Zones are live allocation status | Partial | Auction | Not said whether zones apply the 2% range rule (41.2) or only S_E |
| Successful bidders: 2% range | Only Green/Orange bidders with final tariff ≤ L1 × 1.02 (inclusive) can win | % | 52 | 41.1; 41.2 | "The bidders whose quoted Tariff fall within the range of (and including) the lowest tariff (L1 tariff) + 2% of the L1 tariff" | **Key rule:** bidders above L1+2% win nothing **even if capacity is unfilled**, so under-award below S_E is possible | Y | Auction | Rounding of the bound: example 1.65×1.02 = 1.683 → "1.68". Truncate vs round matters when the bound sits between paise |
| Allocation cap | Cumulative award ≤ S_E | MW | 52 | 41.2(a),(b) | "In other words, in every possible scenario, the total capacity to be awarded under the RfS shall be limited to SE." | Fill in ascending tariff order up to S_E | Y | Auction | - |
| Allocation order | Ascending final e-RA tariff (L1, L2, ...) | - | 52 | 41.1 | "will be listed in the increasing order of the tariffs discovered at the end of e-RA." | - | Y | Auction | - |
| Tie-break 1 | Same final tariff → **earlier time stamp of last bid wins** | - | 52 | 41.2(c) | "preference to be given to that Bidder who has quoted his last tariff during the e-RA, earlier than others" | Encourages moving early to a price level | Y | Auction | - |
| Tie-break 2 | Same time → lower first-round (Envelope II) tariff | - | 53 | 41.2(d) Step 1 | "Highest rank will be given to the Bidder who has quoted the lowest in Financial Bid (Electronic Form)" | - | Y | Auction | - |
| Tie-break 3 | Draw of lots | - | 53 | 41.2(d) Step 2 | "Ranking will be done based on draw of lots." | Random | Y | Auction | - |
| Borderline at range edge | Lower-time-stamped bidders at the edge tariff that exceed S_E are excluded | - | 52-53 | 41.2(b); 41.3 | "those bidders who are at the same tariff, but they are ranked lower than the ones which fall within the cumulative capacity limit of SE, will not be eligible" | Example: 3rd L3 bidder (50 MW, 16:00:03) gets 0 at cumulative 750 > 700 | Y | Auction | - |
| Minimum project size | No awarded project < 50 MW | MW | 53 | 41.3 Note | "in no case shall the capacity of a single Project selected under this RfS be less than 50 MW." | If balance < 50 MW, presumably no award (and the balance is left unallocated) | Partial | Auction | Not said whether a balance < 50 MW passes to the next bidder |
| Partial award (last bidder) | If balance < quoted but > 50 MW, award the **highest-preference project** (Format 7.1), within S_E | MW | 53, 63 | 41.3 Note; F7.1 footnote | "balance project capacity is less than the total capacity mentioned by the Bidder but greater than 50 MW" | Bucket-fill the marginal bidder with the balance | Partial | Auction | "greater than 50" vs "not less than 50". Award = whole preferred project or balance MW? 10 MW rounding? F7.1 footnote cites "Clause 40.2" (should be 41.3) |
| Partial < 50% of quoted | Bidder **may refuse**. EMD returned. Must notify within 7 days of e-RA and ≤ 7 days of LoA, else deemed accepted | % / days | 53 | 41.4 | "lower than 50% of the total quoted capacity by such Bidder, the Bidder shall have an option to refuse such offered partial capacity" | - | Y | Auction | Whether refused capacity is re-offered to the next bidder is not stated |
| Partial ≥ 50% of quoted | **Mandatory acceptance**. Refusal → EMD encashed | % | 53-54, 64 | 41.5; F7.1 item 6 | "it shall be mandatory for the last Bidder to accept the partial capacity offered against its quoted capacity" | Bidder commits up front in the Covering Letter | Y | Both | - |
| Single-bidder share cap | None below 700 MW (100%) | MW | 10 | 5.2 | (see §1) | One bidder can win the whole of S_E | Y | Auction | - |
| LoA issuance | Per project, for full or partial capacity. To the Lead Member for a consortium. **No LoA deadline stated** | - | 54 | 42.1 | "The LoAs shall be issued for the Contracted Capacity as quoted by the respective successful Bidder, or the partial Contracted Capacity" | - | N | Auction | LoA timeline not found |
| Annulment rights | Annul if no buyer at the discovered tariff, or tariff "higher". Cancel at any stage | - | 40, 54 | 31; 42.2; 42.3 | "In case SECI is unable to find buyers/off-takers for the tariffs as discovered after the bidding process, SECI reserves the right to annul the bid process" | Non-quantified award risk | N | Auction | Threshold for "higher tariff" not defined |
| LoA lapse | If SECI doesn't sign the PPA within 12 months of LoA → LoA cancelled, EMD returned | months | 54 | 42.4 | "beyond the date as on 12 months subsequent to issuance of LoAs, the LoA shall stand cancelled" | - | Y | Both | - |
| Project split after LoA | Breakup may change up to LoA + 30 days | days | 27 | 20.1 | "this breakup may be changed by the SPD subsequent to issuance of LoA up to the date as on 30 days from issuance of LoA." | - | Y | Neither | - |
| Final bid signing | Bidder must digitally sign its final e-RA bid | - | 113 | Annex-A e-RA DOs 4 | "It is important to digitally-sign your ‘Final bid’ after the end of e-Reverse Auction bidding event." | - | N | Auction | Consequence of not signing not stated |
| e-RA price validity | Same as bid validity | - | 114 | Annex-A T&C 8 | "Period of validity of Prices received through Reverse Auction shall be same as that of the period of validity of bids offered." | - | N | Neither | - |
| No extensions on request | Connectivity failure at bidder's end is no excuse | - | 116 | Annex-A | "During the Reverse Auction, any requests for extension of time will not be considered by SECI." | - | N | Auction | - |
| Disqualification triggers | 25(a)-(h) (fees, late bid, passphrase, tariff disclosure, e-form errors, multiple bids, EMD). 1.6 PPA terminated in window. 7.6 substation. 34.4 land-border (unless registered). 34.5 LLP/partnership/trust. 34.8 wilful defaulter/blacklisted. MoA objects (23.xi.a) | - | 7, 12, 33, 35-36, 42-44 | as listed | "Any of the following conditions shall cause the Bid to be “Non-responsive”:" | Gate checks before ranking | Partial | Auction | - |
| Capacity reduction after award | Delay > SCSD + 3 months (9.2d). Connectivity revoked (7.12). FC default (21.4). Non-signing (17.6) | - | 13, 17, 24, 30 | as listed | "PPA for the balance Contracted Capacity will stand terminated." | - | N | Fin | - |
| Collusion | Cartel / price manipulation → action per SECI guidelines | - | 114 | Annex-A T&C 6 | "found to be involved in Price manipulation/ cartel formation of any kind" | - | N | Auction | - |

**Allocation algorithm (as written, for simulation):**
1. Filter to qualified bidders (T). S_T = Σ quoted MW. S_E = min(0.8·S_T, 700).
2. If 0.8·S_T > 700 and the H1 bidder is unique and 0.8·(S_T - cap_H1) > 700 and T-1 ≥ 3, drop H1.
3. e-RA: start = own Envelope-II tariff; bids fall by ≥ ₹0.01; 30 min + 8-min extensions on zone change.
4. Rank by final tariff, then earlier last-bid time, then lower Envelope-II tariff, then lots.
5. Keep bidders with tariff ≤ L1 × 1.02. Fill in rank order up to S_E. The marginal bidder gets the balance only if it is ≥ 50 MW. If the balance is < 50% of its quoted capacity it may refuse; if ≥ 50% it must accept.

## 5. Penalties & guarantees summary

| Item | Value | Unit | PDF page | Clause | Short verbatim excerpt | Trigger | Val? | Affects | Ambiguity |
|---|---|---|---|---|---|---|---|---|---|
| EMD forfeiture | 8,00,000 | INR/MW | 22 | 16.5 | "If the Bidder withdraws or varies the bid after due date and time of bid submission and during the validity of bid;" | Withdrawal; no PPA docs/signing; misrepresentation; no PBG | Y | Both | - |
| Penalty for not signing PPA | Amount = EMD, from EMD/PBG; project cancelled | INR | 24 | 17.6 | "equivalent to the amount of the EMD shall be encashed by SECI" | Docs/eligibility/PPA not completed | Y | Both | - |
| Refusing a ≥ 50% partial award | EMD encashed | INR | 53-54 | 41.5 | "the BG/POI/Surety Bond against EMD submitted by such Bidder shall be" | Marginal bidder refuses | Y | Auction | - |
| Success charge 1st instalment delay | 1,000 + GST | INR/MW/day | 26 | 18.2 | "delay charges @Rs. 1000/MW/day + applicable GST until the date of payment" | > LoA + 30 days | Y | Fin | - |
| PPA docs/PBG/signing delay | 1,000 + GST, prepaid. Up to 30 days, then SECI discretion | INR/MW/day | 28 | 20.4(iii),(iv) | "delay charges @ Rs. 1000/MW/day + applicable GST corresponding to the unsigned PPA capacity shall be levied" | > intimation + 30 days | Y | Fin | Interest @ 1-yr SBI MCLR on late deposit |
| FC delay extension | 100 + GST, prepaid. Refunded (no interest/GST) if SCSD is met. Else PBG encashed / PPA terminated after a 7-business-day notice | INR/MW/day | 30-31 | 21.4 | "extension charges of INR 100/- per day per MW (of Contracted Capacity) + applicable GST." | FC missed at SCSD - 6 months | Y | Fin | - |
| Commissioning delay ≤ 3 months | Full PBG, pro-rata to the uncommissioned share (≤ ₹20 lakh/MW) | INR/MW | 17 | 9.2(c) | (see §2) | Any delay past SCSD | Y | Fin | No day-based scaling |
| Commissioning delay > 3 months | Capacity cut, PPA terminated for the balance, PBG encashed | - | 17 | 9.2(d) | (see §2) | Past SCSD + 3 months | Y | Fin | - |
| Buyer LDs from SPD delay | Pass-through, uncapped | INR | 18 | 10 | "such damages/penalty shall be passed on to the SPD." | SPD-caused delay → buyer GNA charges | N | Fin | Unquantified |
| CUF shortfall | Per PPA | - | 14 | 8.2 | (see §2) | Below -15% band | N | Fin | **Not found** |
| Unauthorised infirm power sale | Compensation if market price > Applicable Tariff | INR | 16 | 9 | "SPD will be liable to pay compensation to SECI for the amount corresponding to Applicable Tariff as per PPA" | Sale without NOC | N | Fin | Wording is unclear |
| Shareholding change via lenders | 10,00,000 + GST per project per transaction | INR | 32 | 22.7 | "INR 10,00,000/Project (Indian Rupees Ten Lakh per Project) + applicable GST per transaction as Facilitation Fee" | Lender-triggered substitution | Y | Fin | - |
| False disclosure | Cancellation + 2-year SECI debarment | years | 98, 101 | F7.8/7.8A | "suspended/debarred from participating in any of the upcoming tenders issued by SECI for a period of 2 years" | Wrong disclosure | N | Neither | - |
| Misrepresentation | Reject/cancel LoA; encash BG | - | 33 | 24.3 | "the Bank Guarantee/POI/Surety Bond provided up to that stage shall be encashed." | False statements | N | Both | - |

**Exposure for 700 MW (derived):** EMD ₹56 Cr; PBG ₹140 Cr; success charge ₹7 Cr + GST; bid fees ₹20.5 lakh + GST. Net worth needed ₹560 Cr.

## 6. Conflicts, ambiguities, amendments and missing information

| # | Issue | PDF page | Clause | Detail | Impact |
|---|---|---|---|---|---|
| 1 | **No tariff ceiling** | 54 | 42.2/42.3 | Only discretionary annulment for "higher tariff" or no buyer. Searched "ceiling", "upper limit", "maximum tariff", "cap" | Auction: the ceiling must come from history/policy (human input) |
| 2 | Shortlist example inconsistent | 50-51 | 40.2 Scenario-1 | n = T-1 = 7, yet all 8 (including the unique H1, B6) are shown shortlisted | Implement the rule text, not the example. Confirm with SECI |
| 3 | Auto-extension trigger conflict | 52 vs 115 | 40.4(vi) vs Annex-A Rule 3 | Zone change vs any bid in the last 8 min | Changes e-RA length/dynamics in the sim |
| 4 | 2% range bound rounding | 53 | 41.3 | 1.65×1.02 = 1.683 shown as 1.68. Truncate vs round not stated | Edge-case winner selection |
| 5 | Under-award possible | 50, 52 | 40.2; 41.2 | S_E < 700 if S_T < 875 MW. Range rule can leave S_E unfilled | Probability-of-win models must use S_E and the range, not 700 |
| 6 | Partial award mechanics | 53, 63 | 41.3 Note; F7.1 | "greater than 50 MW" vs "not less than 50 MW". Award = preferred project vs balance MW. 10 MW rounding of S_E (e.g. S_T = 710 → S_E = 568) not addressed. Re-offer after refusal not stated | Marginal-bidder outcome |
| 7 | Zones vs range rule | 52 | 40.4(vi) | Not said whether Green/Orange zones reflect the 2% range | Bidder-visible signals in the sim |
| 8 | CUF band basis | 13 | 8.1 | "+10% and -15% of the declared value": relative vs absolute | Penalty/excess thresholds in the fin model |
| 9 | Missing PPA terms | 14, 16, 28 | 8.2; 9; 20.5 | Shortfall compensation rate, excess energy price, payment security/LC, LPS, CIL, tariff escalation, termination payments: **Not found (PPA not provided)** | Fin model needs the standard PPA/PSA |
| 10 | Key dates | 4 | BIS(J-M) | Bid deadline, opening, pre-bid and e-RA dates: "As per NIT". Not in document | Need the NIT/portal |
| 11 | Number of bidders / competitors | - | - | Not in the document (cannot be) | Auction sim needs historical inputs |
| 12 | Part-commissioning conflict | 16 vs 121 | 9.1 vs Annex-B 9(iii) | 50 MW minimum parts vs "multiple of 10 MW per unit" / "20 MW Project" | Template remnant. Follow 9.1 |
| 13 | Commissioning doc timing | 14-15 vs 122 | 9 vs Annex-C | ≥ 30 days before trial run vs "at most 7 days prior" | Procedural |
| 14 | Wrong cross-references | 20, 43, 47, 49, 63, 92, 98, 110 | 34.4(v)→"33.4"; 36.10→"38.1/38.2"; 39.7→"39.2"; F7.1→"40.2"; F7.6→"35.1"; F7.8→"33.4"; Annex-A→"24.1"; Clause 13→"Clause 35" (p20) | Renumbering errors (should be 34.4, 36.1/36.2, 40.2, 41.3, 36.1, 34.4, 26.1, 36) | Legal review. Low commercial impact |
| 15 | Duplicate annex label | 127-128 | Annex-G ×2 | 2nd "Annexure-G" (connectivity undertaking) is the "Annexure-H" cited in 6.3/7.6 | Legal review |
| 16 | Location scope wording | 1, 3, 6 | Title vs BIS(A)/1.3 | Title "in India". Scope restricted to SEZ/EOU | Site screening |
| 17 | Already-commissioned projects | 63-64 | F7.1 item 4; 1.6 | Covering letter contemplates capacity "already been commissioned". The RfS body doesn't state eligibility rules for it | Legal check |
| 18 | Trading margin incidence | 61 | 43.64 | ₹0.07/kWh charged by SECI on sale to the buyer. Additive is implied, not explicit | Buyer landed cost / annulment risk |
| 19 | Overlapping CUF years | 14 | 8.1 | Year-1 window overlaps the first Apr-Mar year | Penalty calc edge case |
| 20 | Amendments/corrigenda | 5, 8, 39-40 | BIS; 2.5; 30.2 | **None included in this PDF.** Bidder gets ≥ 7 days after any amendment; the ISN-ETS version prevails | Re-check portal before use |
| 21 | Greenshoe, DCR, ALMM List-II, new-equipment rule, O&M clause, LoA issuance deadline | - | - | **Not found** (searched those terms throughout) | - |

## 7. Enforcement split

**Can be enforced automatically by software (deterministic given inputs):**
- Capacity: 50 ≤ quoted ≤ 700 MW, multiple of 10. One bid per group (given ownership data). Group allocation ≤ 700 MW.
- Tariff format: INR/kWh, truncated to 2 decimals, single tariff.
- Financial gates: net worth ≥ ₹80 lakh/MW × quoted MW; and any one of turnover ≥ ₹37,25,550/MW, PBDIT ≥ ₹7,45,110/MW, LoC ≥ ₹9,31,390/MW.
- Instrument sizing: EMD = ₹8 lakh/MW, validity ≥ bid date + 12 months (+30-day claim). PBG = ₹20 lakh/MW, validity ≥ SCSD + 12 months. Success charge = ₹1 lakh/MW + GST, 50/50 split.
- Connectivity Start Date ≤ 31.12.2028. Voltage ≥ 220 kV. Declared CUF ≥ 25%.
- Timeline engine: ED = intimation + 15 days; SCSD = ED + 24 months; FC = SCSD - 6 months; delay window SCSD + 3 months; PPA term = SCSD + 25 years; LoA lapse = LoA + 12 months; partial-refusal window 7 days.
- Auction sim: S_E = min(0.8·S_T, 700); H1 elimination with exceptions; ₹0.01 decrement, no increase, fixed capacity; 30 + 8-min extensions; L1 + 2% range; fill to S_E; tie-breaks (time stamp → Envelope-II tariff → random); 50 MW minimum; 50% partial accept/refuse rule.
- Penalty calculators: delay charges (₹1,000 and ₹100/MW/day + GST), pro-rata PBG encashment, CUF band arithmetic (once the basis is confirmed).

**Needs human / legal confirmation:**
- Tariff ceiling or annulment threshold (none in the RfS). Buyer identity and creditworthiness. Whether the PSA gets signed.
- All PPA-dependent terms: shortfall compensation, excess-energy price, payment security, LPS, CIL (GST/safeguard), escalation (assumed flat), termination.
- Conflicts #2-#8, #12-#13 above, especially the auto-extension trigger, range rounding and partial-award mechanics.
- SEZ/EOU status and ALMM-exemption durability (SPD risk, not CIL/FM).
- Connectivity/substation eligibility (4 categories), group/affiliate determinations (10%/26% tests), land-border registration, MSE exemption.
- SECI discretionary items: SCSD extensions (10), opening with only 1-2 bidders (39.5), post-30-day PPA extensions (20.4(iv)), annulment (31, 42.2-42.3).
- Actual dates (NIT) and any amendments/corrigenda on ISN-ETS.
