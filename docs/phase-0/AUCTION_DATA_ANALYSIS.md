# Auction Data Analysis: `auction_history.xlsx`

**Evidence base:** programmatic parse of every cell (stdlib) plus profiling and reconciliation scripts. [V] means verified by computation; [I] means inference.

> The workbook's README says the data is **synthetic**: "Bidder names are FICTIONAL. Tariff levels are loosely calibrated to public SECI results but are not real bids", and "expect inconsistencies". Every conclusion below is therefore about *this dataset*, not the real market.

## 1. Structure [V]

| Sheet | Grain | Rows | Columns |
|---|---|---:|---|
| README | Free text | 15 | Describes the sheets; states bucket-filling allocation and that SPV names vary |
| Tenders | 1 row per tender | 40 | Tender ID, Tender name, Agency, Category, RfS date, e-RA date, Capacity offered, Capacity unit, Ceiling tariff (INR/kWh), Total capacity bid, Subscription (x) *(formula `=J/G`)*, No. of bidders, L1 tariff, Highest winning tariff, Capacity awarded, Remarks |
| Bids | 1 row per bidder per tender | 316 (315 unique) | Tender ID, Tender name, Category, e-RA date, Bidder (as recorded), Quoted capacity (MW), Financial bid tariff (INR/kWh), Final e-RA tariff (INR/kWh), Capacity awarded (MW), Successful? |

- **Date range:** RfS from 08-Oct-2022 to 10-Apr-2026; e-RA from 11-Feb-2023 to 18-Sep-2026.
- **Agencies:** SECI 23, NTPC 8, SJVN 6, NHPC 3.
- **Categories:** Solar (ISTS) 13, Wind (ISTS) 8, Solar + ESS 7, Wind-Solar Hybrid 7, FDRE (assured peak) 5.
- **C&I tenders:** none.

**Contents, checked against the questions in the brief:**
- All submitted bids, losers included: yes (177 winning rows, 139 losing).
- Each bid carries both the financial-bid tariff and the final e-RA tariff.
- Partial allocations: yes, 17 of them.
- Multiple e-RA rounds: no, only the final tariff is recorded.
- Repeated bidders: yes, 37 name strings. A simple suffix-stripping normaliser finds 14 variant clusters covering 31 strings, plus 6 singletons, so about 20 groups once SPV and spelling variants are merged.
- Tender-level clearing data: L1, highest winning tariff and subscription ratio.

## 2. Reconciliation [V]

After removing the one duplicate row, every tender reconciles exactly between the Tenders and Bids sheets:

- Number of bidders.
- Total capacity bid.
- Capacity awarded.
- L1 tariff.
- Highest winning tariff.
- Award flag matches awarded capacity > 0.
- No award exceeds the quoted capacity.
- No final e-RA tariff is above that bidder's own financial bid.
- **Every tender's awards match a bucket-filling simulation exactly.** Bids are sorted by final tariff and filled until capacity runs out, with the last winner taking a partial award.

**These rules differ from the current RfS** [V]. History allocates to full capacity by plain bucket filling. The RfS limits winners to L1 + 2% and caps awards at 0.8 × total bid capacity. Measured against those rules:
- 19 of 40 historical tenders cleared above L1 + 2%;
- 18 of 40 awarded more than min(0.8 × bid, offered).

Any replay must apply the *current* tender's rules to the historical bid stacks (CROSS_SOURCE_ANALYSIS §3).

**Ties at the margin:** in 11 tenders a losing bidder had the *same* final tariff as the marginal winner. The data does not record the tie-break rule (time stamp, quoted capacity, etc.). It has to come from the tender (TENDER_ANALYSIS).

## 3. Data-quality defects [V]

| # | Defect | Where | Handling the app needs |
|---|---|---|---|
| Q1 | **Exact duplicate row** | Bids r5 and r317 (MOCK-2023-001, Tejas Power Ventures) | Deduplicate on the full row and report it. Do not silently double-count |
| Q2 | **Tariffs in paise/kWh** (254 instead of 2.54) | MOCK-2023-008, 15 bid rows plus tender L1 and HWT; flagged only in `Remarks` | Detect by magnitude (values > 20 in a "INR/kWh" column) **and** by the remark text, then convert with confirmation |
| Q3 | **Mixed date types**: Excel serials alongside text in `dd.mm.yyyy` (8 e-RA dates) and `dd-Mon-yy` (5 RfS dates) | Tenders E and F | Multi-format parser with an ambiguity check, because `dd.mm` versus `mm.dd` can be ambiguous in general |
| Q4 | **Missing ceiling tariff** in 19 of 40 tenders | Tenders I | Treat as unknown. Never impute 0 |
| Q5 | **Financial bids above the stated ceiling** (11 bids in 4 tenders) | MOCK-2023-006, 2024-013, 2024-017, 2026-037 | Either the ceiling is wrong or those bids should have been rejected. Flag the inconsistency and do not resolve it silently |
| Q6 | **Non-MW capacity unit**: "MW (x4 hrs peak)" for FDRE | 5 tenders | Not comparable with plain MW. Exclude from solar comparisons |
| Q7 | **SPV and name variants**: "PAVAN URJA HOLDINGS LTD." / "Pavan Urja Holdings Ltd" / "…Limited"; "Narmada Clean Energy Ltd" / "…Three Ltd" | Bids E | Normalise for display. Group-level merging (SPVs) needs user confirmation |
| Q8 | **Undersubscribed tenders** (bid < offered) in 13 tenders, 1 noted in Remarks | Mostly wind, hybrid and ESS | Where the market cleared at whatever was bid, win probability is not meaningful |

Not found: missing values in the Bids sheet, non-numeric numeric fields, negative values, orphan tender IDs.

## 4. Comparable subset: Solar (ISTS), the closest to this tender [V]

The tender is ISTS solar, but for **C&I offtake**. No C&I tenders exist in the history, so **plain ISTS solar is the closest comparable, and it is not the same product** (see CROSS_SOURCE_ANALYSIS).

| Metric | Value (n = 13 tenders, 163 bids) |
|---|---|
| Highest winning ("clearing") tariff | 2.52, 2.53, 2.53, 2.54, 2.54, 2.55, 2.55, 2.57, 2.57, 2.57, 2.57, 2.58, 2.60. Mean **2.555**, sd **0.023** |
| L1 tariff | 2.36 to 2.57 (median 2.53) |
| Ceiling minus clearing, where a ceiling is known (5 tenders) | 0.19 to 0.28 INR/kWh |
| Financial bid → final e-RA drop (mean per tender) | 0.06 to 0.11 INR/kWh |
| Subscription | 1.6x to 7.1x. No visible relationship with clearing tariff |
| Clearing tariff by year | 2023: 2.563 · 2024: 2.567 · 2025: 2.550 · 2026: 2.543. Essentially flat, slightly falling |
| Tender size / bidders | 500–1500 MW / 9–15 bidders |
| Quoted capacity per bid | Always a multiple of 50 MW, from 50 to 500 MW |

**Empirical "clearing at or above" share.** For a final tariff *p*, this is the share of comparable tenders whose clearing tariff was ≥ *p*. It is a crude upper bound on the chance of winning at least partial capacity:

| Final tariff p | Share | Bootstrap 90% interval |
|---:|---:|---|
| ≤ 2.52 | 100% | 100–100% |
| 2.54 | 77% | 54–92% |
| 2.56 | 46% | 23–69% |
| 2.58 | 15% | 0–31% |
| 2.60 | 8% | 0–23% |
| ≥ 2.62 | 0% | 0–0% |

## 5. What the data can and cannot support

| Capability | Supported? | Why |
|---|---|---|
| Historical price comparison | ✅ Yes | Clean after Q1–Q3 fixes; clearing and L1 tariff per tender |
| Competitor analysis (who bids where and how low) | ⚠ Partly | Repeat bidders exist, but names vary (Q7) and the data is fictional |
| Capacity-aware auction simulation (bucket filling) | ✅ Yes | Allocation was reproduced exactly from quoted capacity and final tariff |
| Empirical win-probability estimate | ⚠ Weak | Only 13 comparable tenders, none C&I, synthetic. Only coarse, wide-interval statements are honest |
| Monte Carlo | ⚠ Only as resampling of *observed tenders* | Resampling past bid stacks ("replay our bid into each historical auction") is defensible. Parametric competitor-behaviour models are **not**, because there is nothing to fit them to beyond 13 points |
| Meaningful uncertainty estimate | ⚠ Wide intervals only | See the bootstrap intervals above |
| Effect of a bidder's own capacity on winning | ✅ Via replay | Insert the hypothetical bid (MW, tariff) into each historical bid stack and re-run bucket filling, which gives full, partial or no award per tender |
| Dynamics of e-RA rounds | ❌ No | Only the final tariff is recorded |

### Recommended, transparent approach (proposal)

1. **Historical replay:** insert our bid (capacity *Q*, final tariff *p*) into each comparable historical bid stack. Scale tender capacity to the current tender if the user chooses to, or keep it as-is. Run the tender's allocation rules and record the awarded MW. Report:
   - "won in *k* of *n* comparable auctions"
   - expected awarded MW
   - the list of the auctions themselves, so the user can inspect them.
2. **Return side:** run the bid model at the same *p*, using the awarded MW where partial award changes economics, to get equity IRR. This yields a **tariff → (historical win share, equity IRR)** frontier.
3. **Always show:** *n*, which tenders were included, the exclusions (category, unit, paise conversion), and a "low evidence" badge when *n* < 10 or the comparables are not like-for-like. Never present the share as a calibrated probability.
4. A user-adjustable **market shift** slider (for example, "C&I premium +x paise"), clearly labelled as a user assumption, lets the bid manager reflect knowledge the data does not hold.

What we must **not** do: fabricate losing bids or competitor strategies, extrapolate a trend from four points per year, or show a single "probability of winning: 63%" without its sample size and caveats.
