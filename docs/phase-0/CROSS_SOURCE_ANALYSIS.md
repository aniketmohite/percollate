# Cross-Source Analysis

How the tender (TENDER_ANALYSIS), the bid model (FINANCIAL_MODEL_ANALYSIS) and the auction history (AUCTION_DATA_ANALYSIS) relate to each other.

Labels: [V] computed or verified; [I] inference. **Conflicts are listed, not resolved.**

## 1. Mapping matrix

| Business concept | Tender | Bid model | Auction history | Relationship | Validation method | Potential inconsistency | Recommended handling |
|---|---|---|---|---|---|---|---|
| Bid capacity | 50–700 MW, multiples of 10 (p.9) | 200 MW AC (`Inputs!C6`) | Quoted 50–500 MW, always multiples of 50 | Model capacity must satisfy the tender | Rule check | None: 200 is valid [V] | Auto-validate. Warn if a scenario breaks the tender rules |
| Award vs bid capacity | S_E = min(0.8·S_T, 700); partial award to the marginal bidder; mandatory acceptance at ≥ 50% (p.50–54) | Single fixed capacity. Capex and O&M scale linearly with MW | 17 partial awards observed | A partial award changes MW. Every *formula* cost line is per MW, so the intended economics are linear in MW. **But the hardcoded `CashFlow!I10 = −14` (F1) does not scale**: equity IRR is 13.51% at 50 MW, 14.21% at 200 MW and 14.38% at 700 MW, and min DSCR is 1.07 at 50 MW. With I10 scaled, IRR is 14.1734% at every MW [V] | Run the model at the awarded MW | (a) The hardcode distorts partial-award economics. (b) Real projects have fixed costs (connectivity bay, land minimums) that this model omits [I] | Flag F1 as affecting partial-award analysis. Show "IRR at awarded MW" and note that the model has no fixed costs |
| Tariff | Single fixed INR/kWh, 2 dp truncated, flat for 25 years (escalation not mentioned) (p.49, 105) | Flat 2.62 for 25 years | Final e-RA tariffs, INR/kWh (one tender in paise) | Consistent structure | Units check; truncate sweep values to 2 dp | None | Sweep the tariff in 0.01 steps |
| Tariff ceiling | **None** (p.54) | None | Ceiling present for 21 of 40 tenders; 11 bids exceed their stated ceiling | No authoritative ceiling | – | Historical ceilings are not applicable | Treat any ceiling as a user input, labelled "assumption" |
| Winning rule | Final tariff ≤ 1.02 × L1, then fill to S_E (p.52) | – | History follows **plain bucket filling to full capacity**. 19 of 40 tenders cleared above L1 + 2%, and 18 awarded more than min(0.8·bid, offered) [V] | **Historical rules ≠ this tender's rules** | Replay the history under the RfS rules | Bidder behaviour in history happened under different incentives | Use history only as the *bid stacks*. Apply this RfS's allocation rules in the replay. State the caveat |
| Comparable market | ISTS solar, **C&I offtake** (one Odisha EOU buyer), SEZ/EOU sites, ALMM-exempt | – | 13 "Solar (ISTS)" tenders; **no C&I** | Closest available comparables, but not like-for-like | Category filter | C&I and SEZ economics may shift tariffs (ALMM exemption lowers capex; single-buyer risk raises it) [I] | Low-evidence badge plus a user "market shift" adjustment |
| PPA term | 25 years from SCSD (p.27) | 25 year columns. `Inputs!C13 = 25` is not referenced | – | Consistent by coincidence | – | Changing C13 does nothing (F6) | Flag F6. Do not offer PPA term as a scenario lever on this model |
| COD / SCSD timing | SCSD = PPA effective date + 24 months. Effective date = SECI's intimation + 15 days, after the PSA is signed. RfS dated 03-Sep-2026; connectivity start ≤ 31-Dec-2028 (p.12, 17, 28) | COD "FY28" (`Inputs!C14`); capex in FY27 (year 0); operations from FY28 | – | The model assumes about 1 year of construction | Date arithmetic | **COD FY28 (by Mar-2028) looks too early**: e-RA late 2026, then LoA, PSA and PPA in 2027, giving an SCSD of about 2029 [I]. IRR is unaffected by the label, but the 1-year build ignores 24 months of IDC and timing | Flag as "needs confirmation"; offer a "construction years" input only if the model supports it (it does not) |
| CUF | Declared ≥ 25%; band +10%/−15% of declared; CUF = MWh / (MW × 8766) at the delivery point (p.13, 56) | CUF AC 31% (Base), 29.5% (Low), 32% (High); × 8760 h; then 1.5% losses | – | Base passes the 25% minimum. If the declared CUF is 31%, the −15% floor is 26.35% (relative basis [I]) | Rule check | 8760 vs 8766 hours (0.07%). The model's CUF is at the *plant*, before losses, while the tender's CUF is at the *delivery point* [V on definitions] | Report both. Penalty exposure is not modelled (rate is in the PPA, not provided) |
| Degradation | Module output ≥ 90% at 10 years, ≥ 80% at 25 years (Annex-B, p.117–119) | 0.5% per year, so 88.7% at year 25 | – | The model is better than the warranty floor (P50 vs guarantee) | Compare curves | None; flag only | Show the warranty floor as a stress case |
| EMD | ₹8 lakh/MW (₹16 Cr for 200 MW), as BG | Not modelled | – | Bid-stage cost (BG commission) | – | Missing | P2: add as a pre-award cost note. Not material to IRR |
| PBG | ₹20 lakh/MW (₹40 Cr for 200 MW) until SCSD + 12 months | Not modelled | – | BG commission cost; at risk on delay | – | Missing | Show as exposure in the tender panel; delay stress is P2 |
| Success charge | ₹1 lakh/MW **+ applicable taxes** (p.25) | 1.0 lakh/MW, "Check RfS – assumed", no GST | – | **Amount matches; GST omitted** | Rule check [V] | About 0.18 lakh/MW missing if 18% GST is unrecoverable [I] | Flag as a minor mismatch |
| Trading margin | ₹0.07/kWh charged by SECI to the buyer (p.61) | Not in the model | – | Borne by the buyer [I], so no effect on developer revenue | – | – | Show in the tender panel only |
| Transmission to delivery point | SPD bears all costs up to the delivery point, plus scheduling and DSM (p.11–13) | Capex "ISTS connectivity & pooling S/S" 25 lakh/MW; no DSM or scheduling opex | – | Partly represented | – | DSM and scheduling opex missing [I] | Flag as an assumption gap |
| Equipment rules | ALMM **exempt** for SEZ/EOU (p.9, 45) | Module price "assumes ALMM List-II cells" (Cover note 1, Capex H5) | – | **Model may overstate module capex** [I] | – | Possible conservative bias | Flag as "check: the ALMM exemption may lower module capex" |
| Insurance | – | 0.25% of capex, not wired in (F2) | – | – | – | Model overstates IRR | Flag F2 (High) |
| Financial eligibility | Net worth ≥ ₹80 lakh/MW (₹160 Cr for 200 MW); turnover, PBDIT or LoC test (p.45–46) | – | – | Company-level, not project-level | User input | – | Checklist item; needs human confirmation |
| Counterparty and payment | Back-to-back via SECI to a single C&I buyer; payment security, LPS and CIL are in the PPA (not provided) | No receivables or working-capital modelling | – | Missing | – | – | Listed as missing information |

## 2. Can the model support multiple tariffs and partial awards?

- **Multiple tariffs: yes.** The tariff is a single input feeding the revenue row. A sweep from 2.45 to 2.65 was run [V].
- **Partial award: mechanically yes** (change `Inputs!C6`). Without the F1 hardcode, IRR would not change with MW, because the model has no fixed costs. That is a **model limitation**, not a business truth. With the hardcode, small awards look artificially worse (min DSCR 1.07 at 50 MW) [V].

## 3. Preliminary frontier (feasibility demo, not a recommendation) [V]

Our bid of 200 MW at final tariff *p* was inserted into each of the 13 Solar (ISTS) historical bid stacks, using each tender's historical capacity. Allocation followed **this RfS's rules**:
- S_E = min(0.8·S_T, capacity)
- winners limited to L1 × 1.02, truncated to paise
- ascending fill
- minimum 50 MW, multiples of 10
- ties lost (conservative)

Equity IRR comes from the evaluator, both on the workbook as-is and with defects F1 and F2 fixed.

| Final tariff | Won (any MW) | Won full 200 MW | Expected MW | Equity IRR as-is | Equity IRR (F1 + F2 fixed) | Min DSCR as-is |
|---:|---:|---:|---:|---:|---:|---:|
| 2.45 | 12/13 | 12/13 | 185 | 12.00% | 11.43% | 1.233 |
| 2.50 | 12/13 | 12/13 | 185 | 12.65% | 12.08% | 1.256 |
| 2.52 | 11/13 | 11/13 | 169 | 12.91% | 12.33% | 1.265 |
| 2.54 | 7/13 | 7/13 | 108 | 13.17% | 12.59% | 1.273 |
| 2.56 | 5/13 | 3/13 | 58 | 13.43% | 12.85% | 1.282 |
| 2.58 | 1/13 | 0/13 | 4 | 13.69% | 13.11% | 1.291 |
| 2.60 | 0/13 | 0/13 | 0 | 13.95% | 13.37% | 1.300 |
| 2.65 | 0/13 | 0/13 | 0 | 14.60% | 14.02% | 1.323 |

**Business reading** [I]: on this data, the 14% target equity IRR (walk-away about 2.60 as-is, or about 2.65 with fixes) is **above every tariff that would have won historically**. To win in most comparable auctions, the bid needs to be about 2.52 or lower, which is about 12.3–12.9% equity IRR.

This is exactly the trade-off the bid manager must decide. The product should present it plainly, along with what could close the gap:
- the ALMM-exempt capex
- financing terms
- the CUF assumption
- whether a C&I premium exists

**Caveats:**
- The data is synthetic and not C&I.
- Final tariffs in history are *outcomes* of e-RA dynamics, and our presence would change them.
- The ties assumption matters.
- 13 auctions do not make a probability.

## 4. Is the evidence sufficient for a defensible recommendation?

**Partly.**

Sufficient:
- the return side, once defects are acknowledged, because the model is verified;
- the tender rules, which are explicit.

Insufficient for a *probability*:
- 13 synthetic, non-C&I comparables;
- no e-RA round data;
- no ceiling.

A defensible output is therefore:
- a **walk-away tariff** (deterministic, from target IRR and DSCR),
- a **historical competitiveness range** (replay results with *n* shown), and
- an explicit list of **assumptions the user must own**.

## 5. Missing information (not inventable)

- The standard PPA/PSA: shortfall compensation, excess-energy price, payment security, LPS, change in law, termination.
- NIT dates (bid deadline, e-RA date).
- Buyer identity and credit.
- Lender minimum DSCR and debt-sizing rules.
- Corporate net worth, needed to check eligibility at the chosen MW.
- Any corrigenda after 03-Sep-2026.
