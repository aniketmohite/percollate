# Domain Analysis: Renewable Energy Tender Bidding

This document is written in plain language. Wherever a rule is specific to **this** tender it cites TENDER_ANALYSIS; generic industry practice is marked *(generic)*.

## 1. The workflow in one picture

```mermaid
flowchart LR
  A[SECI publishes RfS<br/>700 MW solar, rules, guarantees] --> B[Developer reads RfS<br/>eligibility, risks, deadlines]
  B --> C[Bid team builds Excel model<br/>capex, CUF, O&M, debt, tax]
  C --> D[Find walk-away tariff<br/>lowest tariff meeting target IRR / DSCR]
  D --> E[Study market history<br/>where did similar auctions clear?]
  E --> F[Decide capacity + opening tariff<br/>submit Envelope I + II, EMD]
  F --> G[e-Reverse Auction, 30 min + extensions<br/>bid down in ≥ ₹0.01 steps, see rivals live]
  G --> H{Final tariff ≤ L1+2%<br/>and within capacity S_E?}
  H -- yes --> I[LoA → success charge → PSA → PPA<br/>PBG → financial close → build in 24 months]
  H -- no --> J[EMD returned]
```

## 2. How it works

**How the tender works.** SECI acts as an intermediary. It buys power from the winning developers under a 25-year PPA and resells it back-to-back to a buyer, here a single C&I (commercial and industrial) consumer's export unit in Odisha. It runs a two-envelope tender:
- **Envelope I** is the technical and commercial bid: eligibility, connectivity, net worth.
- **Envelope II** is a single opening tariff.

The qualified bidders then compete in a live online **reverse auction**, where prices only go down (TENDER_ANALYSIS §4).

**How a company sets its tariff.** The bid team's Excel model turns assumptions into cash flows:
- capacity × CUF × hours → energy;
- energy × tariff → revenue;
- revenue − O&M − interest − tax → cash to equity.

They search for the tariff at which equity IRR equals the company's hurdle rate, for example 14%. That tariff is the **walk-away tariff**: bidding below it destroys value. In the sample model it is **₹2.6039/kWh**, or ₹2.6483 once the model's defects are fixed (FINANCIAL_MODEL_ANALYSIS §4–5).

**How capacity affects the decision.**
- A larger bid puts more money at risk: EMD is ₹8 lakh/MW, PBG ₹20 lakh/MW, and net worth must be at least ₹80 lakh/MW.
- A larger bid is more likely to be the **marginal bidder that gets a partial award**. A partial award of at least 50% of the quoted capacity *must* be accepted.
- Small bids may carry relatively higher fixed costs *(generic; the sample model has none)*.
- Capacity is fixed during the auction (cl. 40.4(iv)).

**How financial assumptions affect profit.** In the sample, a ±10% change in **CUF, tariff or capex** moves equity IRR by about 3 to 3.5 percentage points. Financing terms move it by about 1 pp; O&M and tax by about 0.4 pp (FINANCIAL_MODEL_ANALYSIS §5). Getting CUF and capex right matters far more than fine-tuning O&M.

**How allocation works here.** After the auction, bidders are ranked by final tariff.
- Only those within **2% of the lowest tariff (L1)** can win.
- Capacity is filled from the lowest tariff upwards until **S_E = min(80% of total bid capacity, 700 MW)** is reached.
- Ties are broken by who reached that price **first**.
- The last winner may receive a partial award.

So less than 700 MW can be awarded, and a bid can lose even with capacity left over if it is more than 2% above L1 (TENDER_ANALYSIS §4, "Allocation algorithm").

**Why the lowest possible bid is not the goal.** Every ₹0.01/kWh across 25 years of about 530 MU per year (for 200 MW) is about ₹0.53 Cr of revenue per year. A win below the walk-away tariff locks in a sub-hurdle return for 25 years, plus PBG and penalty exposure. The goal is to **win at the highest tariff that still wins**, and never below the walk-away tariff.

**How history helps.** Past auctions show where clearing prices have landed and how far bidders typically drop from their opening bid to their final tariff (₹0.06–0.11 in the sample data). They also show how often a given tariff would have won. In the sample, 13 comparable solar auctions cleared between ₹2.52 and ₹2.60 (AUCTION_DATA_ANALYSIS §4). History does not reliably predict a specific rival's behaviour, especially with only 13 synthetic, non-C&I auctions.

## 3. Decisions a bid manager owns

1. **Bid or no-bid**: eligibility, guarantee capacity, risk appetite for a single C&I buyer.
2. **Capacity to quote** (50–700 MW, multiples of 10) and project split or preference order (this matters for partial awards).
3. **Target return and covenants**: hurdle equity IRR and lender minimum DSCR, which together give the walk-away tariff.
4. **Opening tariff (Envelope II)**: it also acts as tie-break 2.
5. **Auction-day floor**: the tariff below which they stop bidding, and how early to move (the time-stamp tie-break rewards moving early).
6. **Which assumptions to trust**: CUF P50 vs P90, capex quote, financing terms.

## 4. Glossary

| Term | Meaning | In this assessment |
|---|---|---|
| **Tariff** | Price paid per unit of energy, ₹/kWh | Single fixed tariff, 2 decimals, flat for 25 years (RfS p.49, 105) |
| **kWh / MWh / MU** | Units of energy: 1 MWh = 1,000 kWh; 1 MU (million units) = 10⁶ kWh = 1 GWh | Model generation is in MU; revenue in ₹ Cr = MU × ₹/kWh ÷ 10 |
| **MW / MWp** | Power capacity. MW(AC) is grid export capacity; MWp (DC) is panel capacity | Contracted capacity is AC; DC/AC ratio 1.4 in the model |
| **CUF** (capacity utilisation factor) | Actual energy ÷ (capacity × hours in the year) | RfS: declared ≥ 25%, must stay within +10%/−15%; formula uses 8766 h at the delivery point. Model: 31% AC × 8760 h before losses |
| **CAPEX** | Up-front construction cost | ₹431.8 lakh/MW → ₹863.5 Cr for 200 MW |
| **OPEX / O&M** | Running costs | ₹7 lakh/MW/yr, escalating 3% a year |
| **Debt / equity** | Loan vs owners' money funding the capex | 70:30; 9.25% interest; 18-year equal principal repayment |
| **Project IRR** | Return on the whole project's cash flows, regardless of funding | 11.34% (the workbook's range drops year 25; the full 25 years gives 11.44%) |
| **Equity IRR** | Return on the owners' money after debt service | 14.21%; the main hurdle metric |
| **NPV** | Present value of future cash flows minus investment, at a discount rate | Not computed in the sample model |
| **DSCR** | Cash available for debt service ÷ (interest + principal) for a year; lenders require a minimum *(generic, often 1.2–1.3)* | Min 1.31, average 1.72. The lender minimum is not stated anywhere |
| **PPA** | Power Purchase Agreement, the long-term sales contract | 25 years from SCSD between the developer and SECI; back-to-back PSA with the buyer |
| **PSA** | Power Sale Agreement, SECI's resale to the end buyer | Must be signed before the PPA |
| **EMD** | Earnest money deposit, a bid security | ₹8 lakh/MW; forfeited if the bidder withdraws or refuses a ≥ 50% partial award |
| **PBG** | Performance bank guarantee, construction security | ₹20 lakh/MW until SCSD + 12 months; encashed pro-rata on any delay |
| **SCSD** | Scheduled commencement of supply date | PPA effective date + 24 months |
| **Reverse auction (e-RA)** | Live auction where prices only fall | Own opening tariff as the start; ≥ ₹0.01 decrements; 30 min + 8-min extensions |
| **L1 / H1** | Lowest / highest tariff bidder | Winners must be ≤ L1 + 2%; H1 may be dropped before the e-RA |
| **S_E** | Capacity eligible for award | min(0.8 × total qualified bid MW, 700) |
| **Bucket filling** | Allocating capacity cheapest-first until it runs out | Used in the sample history and in the RfS, combined with the 2% band |
| **Walk-away tariff** | The lowest tariff the developer should accept, where returns just meet the hurdle | 2.6039 (as-is) / 2.6483 (defects fixed) at a 14% equity IRR target |
| **ALMM** | Government list of approved module makers | **Exempt** for SEZ/EOU projects in this RfS |
| **ISTS** | Inter-State Transmission System | Connection at ≥ 220 kV; connectivity start ≤ 31-Dec-2028 |
| **Success charge** | Fee to SECI on award | ₹1 lakh/MW + taxes |
