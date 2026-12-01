"""Phase 6A unfamiliar tenders (development-generated; authorship disclosed). Each document uses an issuer, structure and wording
that differs from the supplied SECI RfS and from every earlier fixture. Expectations are written by hand from the document text
below, BEFORE running the application, and never derived from its output."""
import textwrap
from pathlib import Path

from tests.pdf_writer import Page, write_pdf, write_scanned_pdf

L = 56


def _doc(paras_by_page, header):
    pages = []
    for n, paras in enumerate(paras_by_page, start=1):
        pg = Page(); pg.text(L, 32, header, 8); pg.text(L, 815, f'{header} | Page {n} of {len(paras_by_page)}', 8); y = 58
        for s in paras:
            bold = s.startswith('##'); s = s.lstrip('# ')
            y = pg.para(L, y, textwrap.wrap(s, 96), 11 if bold else 10, 14 if bold else 13, bold=bold) + 6
        pages.append(pg)
    return pages


# ---------------------------------------------------------------- U1: state DISCOM, single-stage sealed bid, pay-as-bid (no e-RA)
U1_HEADER = 'Konkan Power Distribution Co. Ltd - Bid Document KPDCL/HYB/2027/03'
U1 = [[
    '## Bid Document for Procurement of Power from 450 MW Grid-connected Wind-Solar Hybrid Projects',
    '## Part 1. Key Information',
    '1.1 KPDCL invites bids for the procurement of power from wind-solar hybrid projects for a total capacity of 450 MW.',
    '1.2 A bidder may quote a minimum capacity of 25 MW and a maximum quantum of 150 MW, in multiples of 5 MW only.',
    '1.3 The Power Purchase Agreement shall be executed for a period of 20 (twenty) years from the commercial operation date.',
    '1.4 The maximum tariff payable under this bid document is INR 3.75/kWh. Bids above the ceiling tariff shall be rejected.',
    '## Part 2. Securities',
    '2.1 Each bid shall be accompanied by an Earnest Money Deposit of Rs. 5,00,000/MW (Rupees Five Lakh per MW) in the form of a bank guarantee.',
    '2.2 The successful bidder shall furnish a Performance Bank Guarantee of Rs. 10,00,000/MW (Rupees Ten Lakh per MW) before signing of the PPA.',
], [
    '## Part 3. Evaluation and Selection',
    '3.1 Bids shall be evaluated on the quoted tariff alone. No reverse auction shall be conducted under this bid document.',
    '3.2 Bids will be ranked in ascending order of quoted tariff, and capacity shall be allocated in that order until the total capacity is exhausted.',
    '3.3 The tariff shall be quoted up to three decimal places.',
    '3.4 In case two or more bidders quote the same tariff, the allocation among them shall be decided by a draw of lots.',
    '3.5 The declared annual CUF shall in no case be less than 30%.',
    '3.6 The Scheduled Commissioning Date shall be 21 (twenty-one) months from the effective date of the PPA.',
    '3.7 Financial closure shall be achieved within 9 months from the effective date of the PPA.',
]]
U1_EXPECT = {'tender_capacity_mw': 450, 'min_bid_mw': 25, 'max_bid_mw': 150, 'capacity_step_mw': 5, 'ppa_term_years': 20, 'tariff_ceiling': 3.75,
             'emd_per_mw': 500000, 'pbg_per_mw': 1000000, 'tariff_decimals': 3, 'min_cuf_pct': 30, 'scsd_months': 21, 'financial_closure_months': 9}
U1_ABSENT = {'price_band_pct'}          # no L1 band: everything is allocated in tariff order (must not be silently assumed)

# ---------------------------------------------------------------- U2..U4: unsupported mechanisms in phrasings the engine has not seen
U2_HEADER = 'Western Grid Procurement Agency - RfP WGPA/SOL/2027/12'
MECH_BASE = [
    '1.1 Selection of solar projects for a total capacity of 1000 MW will be carried out through e-bidding.',
    '1.2 A bidder may quote a minimum capacity of 50 MW and a maximum quantum of 300 MW, in multiples of 10 MW only.',
    '1.3 The Earnest Money Deposit shall be INR 9,00,000/MW. The PPA shall be signed for a period of 25 years from the commercial operation date.',
    '1.4 The tariff shall be quoted up to two places of decimal; any further digits shall be ignored.',
]
MECHANISMS = {   # id -> (sentence, mechanism class). Expected: every one of these must BLOCK simulation until the user decides.
    'U2a_marginal_price_all': ('2.1 All successful bidders shall be paid the tariff of the highest accepted bid, irrespective of the tariff quoted by them.', 'uniform/clearing price'),
    'U2b_single_clearing': ('2.1 A single clearing tariff, being the last bid needed to fill the tendered capacity, shall apply to every selected bidder.', 'uniform/clearing price'),
    'U3a_match_l1_rate': ('2.1 Bidders other than L1 shall be offered the balance capacity only if they agree to supply at the L1 rate.', 'L1 matching'),
    'U3b_bucket_filling_l1': ('2.1 Remaining capacity shall be allotted through bucket filling to bidders who accept to reduce their tariff to the L1 tariff.', 'L1 matching'),
    'U4a_annual_escalation': ('2.1 The quoted tariff shall escalate at 3% per annum for the first 10 contract years and remain constant thereafter.', 'escalating tariff'),
    'U4b_indexed_tariff': ('2.1 The tariff shall be indexed annually to the Wholesale Price Index, with 60% of the tariff subject to indexation.', 'indexed tariff'),
    'U5a_weighted_score': ('2.1 Bids shall be evaluated on a combined score in which the tariff carries 70% weight and the storage duration carries 30% weight.', 'multi-attribute'),
    'U6a_second_price': ('2.1 The winning bidder shall be paid the tariff quoted by the next-lowest bidder (Vickrey rule).', 'second price'),
}
NOT_MECHANISMS = {   # wording that MENTIONS these words but describes the supported mechanism or a non-auction topic: must NOT block
    'N1_escalation_om': '2.1 The bidder may assume O&M cost escalation of 5% per annum in its own financial model; the quoted tariff is fixed for the PPA term.',
    'N2_l1_band': '2.1 Bidders whose final tariff is within 2% of the lowest tariff (L1 + 2% of L1) shall be eligible for award at their own quoted tariff.',
    'N3_uniform_format': '2.1 Bids shall be submitted in a uniform format as per Annexure-C; the uniform price schedule format is mandatory for all bidders.',
}


def mechanism_tender(out: Path, mech_id: str) -> Path:
    s = MECHANISMS.get(mech_id, (NOT_MECHANISMS.get(mech_id), None))[0]
    return write_pdf(_doc([['## Request for Proposal: 1000 MW Solar', *MECH_BASE, '## 2. Award', s]], U2_HEADER), out)


# ---------------------------------------------------------------- C2: contradictions in new wording (material / non-material / equivalent)
C2_HEADER = 'Deccan Renewable Energy Authority - Tender DREA/RE/2027/07'
C2 = [[
    '## Section A - Bid Particulars',
    'A1. Selection of solar projects for a total capacity of 600 MW will be carried out through e-bidding followed by e-reverse auction.',
    'A2. A bidder may quote a minimum capacity of 20 MW and a maximum quantum of 200 MW, in multiples of 10 MW only.',
    'A3. Bid Security of INR 5,00,000/MW (Indian Rupees Five Lakh/MW Only) shall be furnished as a bank guarantee.',
    'A4. The bid shall remain valid for 180 days from the last date of bid submission.',
    'A5. Cost of tender document: INR 25,000 (non-refundable).',
    'A6. The Scheduled Commissioning Date shall be 18 (eighteen) months from the effective date of the PPA.',
    'A7. Bidders whose final tariff is within 2% of the lowest tariff (L1 + 2% of L1) shall be eligible for award.',
], [
    '## Section B - Detailed Conditions',
    'B1. The Bid Bond (Earnest Money Deposit) shall be INR 6,00,000/MW and shall be valid for 12 months.',
    'B2. The Performance Security shall be INR 10,00,000/MW. For projects with co-located storage, the Performance Security shall be INR 12,00,000/MW.',
    'B3. Example: if the L1 tariff discovered is Rs. 2.50/kWh, bidders up to Rs. 2.60/kWh shall be eligible for award.',
    'B4. Bid validity: the bid shall be valid for 6 months from the last date of bid submission.',
    'B5. The tender document can be downloaded free of cost; a document fee of INR 10,000 shall be paid along with the bid.',
    'B6. The project shall be commissioned within 24 months from the effective date of the PPA.',
    'B7. The minimum capacity per bid shall be 20 MW.',
]]
C2_EXPECT = {
    'material_contradictions': {'emd_per_mw': (500000, 600000), 'scsd_months': (18, 24), 'price_band_example': (2, 4)},
    'non_material_contradictions': {'rfs_document_fee': (25000, 10000)},
    'equivalent_not_contradiction': {'bid_validity': '180 days = 6 months', 'min_bid_mw': '20 MW stated twice'},
    'legitimate_condition': {'pbg_per_mw': 'storage projects have a different PBG'},
}


def c2_tender(out: Path) -> Path:
    return write_pdf(_doc(C2, C2_HEADER), out)


def u1_tender(out: Path, scanned=False, dpi=300) -> Path:
    pages = _doc(U1, U1_HEADER)
    return write_scanned_pdf(pages, out, dpi=dpi, noise=0) if scanned else write_pdf(pages, out)


# ---------------------------------------------------------------- U7: cover page (printed = physical - 1), clause split across a page break,
# repeated header/footer, and an in-document corrigendum that supersedes an earlier value.
U7_HEADER = 'Northern Renewable Purchase Board - RfS NRPB/SOL/2027/21'
U7_EXPECT = {'tender_capacity_mw': (800, 2, '1'), 'min_bid_mw': (40, 2, '1'), 'max_bid_mw': (240, 2, '1'), 'capacity_step_mw': (20, 2, '1'),
             'price_band_pct': (2.5, 3, '2'), 'scsd_months': (24, 3, '2')}     # id -> (value, PHYSICAL page, PRINTED page) of the governing statement
U7_EMD = {'superseded': 600000, 'governing': 750000}                            # corrigendum on printed page 3 supersedes page 1 value


def u7_tender(out: Path) -> Path:
    cover = Page(); cover.text(L, 300, 'REQUEST FOR SELECTION', 20, bold=True); cover.text(L, 330, U7_HEADER, 12)
    cover.text(L, 360, 'Selection of 800 MW Grid-connected Solar Projects', 12)
    pages = [cover]
    def pg(n_printed, paras, tail=None):
        p = Page(); p.text(L, 32, U7_HEADER, 8); p.text(L, 815, f'{U7_HEADER} | Page {n_printed}', 8); y = 58
        for s in paras:
            bold = s.startswith('##'); s = s.lstrip('# ')
            y = p.para(L, y, textwrap.wrap(s, 96), 11 if bold else 10, 14 if bold else 13, bold=bold) + 6
        if tail: p.para(L, 760, textwrap.wrap(tail, 96), 10, 13)
        pages.append(p)
    pg(1, ['## 1. Capacity', '1.1 Selection of solar projects for a total capacity of 800 MW will be carried out through e-bidding followed by e-reverse auction.',
           '1.2 A bidder may quote a minimum capacity of 40 MW and a maximum quantum of 240 MW, in multiples of 20 MW only.',
           '1.3 The Earnest Money Deposit shall be INR 6,00,000/MW, furnished as a bank guarantee.'],
       tail='1.4 The Scheduled Commissioning Date for the full Project capacity shall be the date as on')
    pg(2, ['24 (twenty-four) months from the Effective Date of the PPA.',
           '## 2. Evaluation', '2.1 Bidders whose final tariff is within 2.5% of the lowest tariff (L1 + 2.5% of L1) shall be eligible for award.',
           '2.2 The tariff shall be quoted up to two places of decimal; any further digits shall be ignored.'])
    pg(3, ['## Corrigendum No. 1', 'C1. Clause 1.3 stands amended as follows: The Earnest Money Deposit shall be INR 7,50,000/MW. All other terms remain unchanged.'])
    return write_pdf(pages, out)


# ---------------------------------------------------------------- reserved mechanism phrasings (sealed before the detector was changed)
MECH_RESERVED = {
    'R_uniform_1': 'Every awarded developer shall receive the same tariff, namely the price of the most expensive bid accepted.',
    'R_uniform_2': 'The cut-off tariff at which the tendered quantum is filled shall be payable to all the selected generators.',
    'R_match_1': 'The next-ranked bidders may be awarded the remaining quantum provided they consent to the tariff discovered for L1.',
    'R_match_2': 'Remaining quantity will be offered to subsequent bidders at the L-1 price, subject to their written acceptance.',
    'R_escal_1': 'The tariff payable shall increase by 2.5 percent every year for the first fifteen years of the PPA.',
    'R_index_1': 'One half of the tariff shall be revised annually in line with the Consumer Price Index.',
    'R_multi_1': 'Proposals will be ranked on a weighted total score combining the price offered (60 marks) and technical merit (40 marks).',
    'R_second_1': 'The selected bidder will be paid at the second-lowest quoted tariff.',
}
MECH_RESERVED_BENIGN = {
    'RB_1': 'The levelised tariff shall remain fixed for the entire term of the PPA without any escalation.',
    'RB_2': 'Bidders shall use the uniform format for the price bid prescribed in Annexure-D.',
    'RB_3': 'The developer may index its O&M contracts to inflation at its own risk; this does not affect the tariff.',
    'RB_4': 'Each successful bidder shall be paid the tariff quoted by it in the e-reverse auction.',
}
