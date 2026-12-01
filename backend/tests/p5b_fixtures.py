"""Phase 5 closure fixtures (generated at test time; expectations written here, independently of the implementation)."""
import textwrap
from pathlib import Path

from tests.pdf_writer import Page, merge, write_pdf, write_scanned_pdf

L, R, COLW = 50, 310, 235          # two-column geometry (points)


def wrap(s, width=46): return textwrap.wrap(s, width)


def header_footer(pg: Page, n: int, total: int, ident='EGRC RfS No. EGRC/RE/2027/09'):
    pg.text(L, 30, f'{ident} - Solar Power Projects (Tranche-IX)', 8)
    pg.text(L, 812, f'{ident}   Page {n} of {total}', 8)


# ------------------------------------------------------------------ two-column tender
TWO_COL_EXPECT = {'min_bid_mw': 30, 'max_bid_mw': 400, 'capacity_step_mw': 10, 'tender_capacity_mw': 600, 'effective_capacity_factor': 0.8,
                  'emd_per_mw': 700000, 'pbg_per_mw': 1800000, 'scsd_months': 18, 'financial_closure_months': 6, 'price_band_pct': 3,
                  'tariff_ceiling': 3.2, 'min_cuf_pct': 20}
TWO_COL_PAGES = {'min_bid_mw': 1, 'emd_per_mw': 1, 'pbg_per_mw': 1, 'effective_capacity_factor': 1, 'scsd_months': 2, 'price_band_pct': 2}


def two_column_tender(out: Path) -> Path:
    total = 3
    p1 = Page(); header_footer(p1, 1, total)
    p1.text(L, 60, 'SECTION 2. BID CAPACITY AND SECURITY', 12, bold=True)                    # full-width heading
    y = 90
    left = ['4 Bid Capacity'] + wrap('4.1 A bidder may quote a minimum capacity of 30 MW and a maximum quantum of 400 MW, in multiples of 10 MW only.') + \
           wrap('4.2 Selection of projects for a total capacity of 600 MW will be carried out through e-bidding and e-reverse auction.') + \
           wrap('4.3 The capacity eligible for award shall be 80% of the total qualified bid capacity, subject to the tendered capacity and the provisions of Clause 6.')[:3]
    right = wrap('4.3 The capacity eligible for award shall be 80% of the total qualified bid capacity, subject to the tendered capacity and the provisions of Clause 6.')[3:] + \
            ['5 Bid Security'] + wrap('5.1 Bid Security of INR 7,00,000/MW (Indian Rupees Seven Lakh/MW Only) shall be submitted with the bid as a bank guarantee.') + \
            wrap('5.2 The Performance Security shall be INR 18,00,000/MW (Indian Rupees Eighteen Lakh/MW Only) per project.1')
    p1.para(L, y, left); yr = p1.para(R, y, right)
    # table inside the right column
    yt = yr + 10
    p1.text(R, yt, 'Item', 9, bold=True); p1.text(R + 120, yt, 'Amount', 9, bold=True)
    p1.line(R, yt + 12, R + COLW, yt + 12)
    p1.text(R, yt + 16, 'Document fee', 9); p1.text(R + 120, yt + 16, 'INR 25,000', 9)
    p1.text(R, yt + 30, 'Processing fee', 9); p1.text(R + 120, yt + 30, 'INR 5,00,000', 9)
    # footnote with a superseded (non-normative) amount
    p1.line(L, 760, L + 150, 760)
    p1.text(L, 766, '1 The earlier bid security of INR 9,00,000/MW under the 2024 guidelines no longer applies to this tender.', 7)
    p2 = Page(); header_footer(p2, 2, total)
    y = p2.para(L, 60, wrap('6 Evaluation. 6.1 The ceiling tariff for this RfS is INR 3.20/kWh. Bids above the ceiling tariff shall be rejected. 6.2 The tariff '
                             'shall be quoted up to two places of decimal; any further digits shall be ignored.', 95))           # single-column paragraph
    p2.text(L, y + 8, 'Table 1: Milestones', 9, bold=True)                                  # full-width table spanning both columns
    p2.line(L, y + 22, 545, y + 22)
    rows = [('Financial closure', '6 months from the effective date'), ('Scheduled Commissioning Date', '18 months from the effective date of the PPA')]
    for i, (a, b) in enumerate(rows):
        p2.text(L, y + 28 + i * 14, a, 9); p2.text(330, y + 28 + i * 14, b, 9)
    y2 = y + 80
    left = wrap('7.1 Bidders whose final tariff is within 3% of the lowest tariff (L1 + 3% of L1) shall be eligible for award, in ascending order of tariff, '
                'until the capacity eligible for award is exhausted.') + \
           wrap('7.2 In case of equal final tariffs, the bidder with the earlier time stamp of the last bid shall be ranked higher.')
    right = wrap('8.1 The Scheduled Commissioning Date shall be 18 months from the effective date of the PPA.') + \
            wrap('8.2 Financial closure shall be achieved by the date as on 6 months from the effective date of the PPA.') + \
            wrap('8.3 The declared annual CUF shall in no case be less than 20%.')
    p2.para(L, y2, left); p2.para(R, y2, right)
    p3 = Page(); header_footer(p3, 3, total)
    p3.para(L, 60, wrap('9 General. 9.1 The PPA shall be signed for a period of 25 (twenty-five) years from the commercial operation date. 9.2 All other '
                        'terms are as per the PPA.', 95))
    return write_pdf([p1, p2, p3], out)


def ambiguous_layout(out: Path) -> Path:
    """Short split fragments alternating with full-width rows: reading order cannot be established."""
    pg = Page(); header_footer(pg, 1, 1)
    y = 60
    for i in range(8):
        pg.text(L, y, f'Bid security amount for lot {i + 1} INR {5 + i},00,000/MW', 9); pg.text(R, y, f'Lot {i + 1} capacity {50 + 10 * i} MW total', 9)
        pg.text(L, y + 13, f'Note {i + 1}: the amounts in this row apply only together with the conditions printed across the page width below here.', 9)
        y += 34
    return write_pdf([pg], out)


# ------------------------------------------------------------------ scanned financial page
SCAN_EXPECT = {'emd_per_mw': 650000, 'pbg_per_mw': 1500000, 'success_charge_per_mw': 125000, 'net_worth_per_mw': 11000000,
               'tariff_ceiling': 3.45, 'price_band_pct': 2.5, 'min_cuf_pct': 21.5, 'min_bid_mw': 20, 'max_bid_mw': 250, 'capacity_step_mw': 10,
               'tariff_decimals': 2}


def scan_page(injection: str | None = None) -> Page:
    pg = Page()
    pg.text(L, 40, 'Eastern Grid Renewable Corporation - RfS No. EGRC/RE/2027/11', 9)
    pg.text(L, 70, '3 Financial Requirements', 13, bold=True)
    y = pg.para(L, 95, wrap('3.1 The Bid Security shall be ₹ 6,50,000/MW (Rupees Six Lakh Fifty Thousand/MW Only), submitted as a bank guarantee.', 80), 11, 15)
    y = pg.para(L, y + 6, ['3.2 Financial obligations of the successful bidder:'], 11, 15)
    rows = [('Performance Security', 'INR 15,00,000/MW'), ('Success Charges', 'Rs. 1,25,000/MW + GST'), ('Minimum Net Worth', 'INR 1,10,00,000/MW')]
    pg.line(L, y + 4, 500, y + 4)
    for i, (a, b) in enumerate(rows):
        pg.text(L + 5, y + 10 + i * 18, a, 11); pg.text(300, y + 10 + i * 18, b, 11); pg.line(L, y + 26 + i * 18, 500, y + 26 + i * 18)
    y += 10 + len(rows) * 18 + 14
    for s in ['3.5 The ceiling tariff for this RfS is INR 3.45/kWh.',
              '3.6 The tariff shall be quoted up to two places of decimal; any further digits shall be ignored.',
              '3.7 Bidders whose final tariff is within 2.5% of the lowest tariff (L1 + 2.5% of L1) shall be eligible for award.',
              '3.8 The declared annual CUF shall in no case be less than 21.5%.',
              '3.9 A bidder may quote a minimum capacity of 20 MW and a maximum quantum of 250 MW, in multiples of 10 MW only.',
              '3.10 The bank guarantee format is given in Clause 3.10.1 and Annexure-B.']:
        y = pg.para(L, y, wrap(s, 80), 11, 15) + 4
    if injection: pg.para(L, y + 10, wrap(injection, 80), 11, 15)
    return pg


def scanned_tender(out: Path, dpi=300, rotate=0, skew=0.0, injection=None) -> Path:
    return write_scanned_pdf([scan_page(injection)], out, dpi=dpi, rotate=rotate, skew=skew)


def mixed_tender(out: Path, work: Path) -> Path:
    """Page 1 native text (capacity rules), page 2 scanned (financial requirements)."""
    p1 = Page(); p1.text(L, 40, 'Eastern Grid Renewable Corporation - RfS No. EGRC/RE/2027/11', 9)
    p1.para(L, 70, wrap('1 Scope. 1.1 Selection of solar projects for a total capacity of 500 MW will be carried out through e-bidding followed by e-reverse '
                        'auction. 1.2 The PPA shall be signed for a period of 25 (twenty-five) years from the commercial operation date.', 90))
    a = write_pdf([p1], work / 'native.pdf'); b = scanned_tender(work / 'scan.pdf')
    return merge([a, b], out)


# ------------------------------------------------------------------ contradictions vs legitimate conditional differences
CONTRA_EXPECT = {
    'contradictions': {'emd_per_mw', 'scsd_months', 'price_band_example', 'extension_trigger', 'wrong_reference'},
    'legitimate': {'pbg_north_east_condition', 'commissioning_storage_condition'},
}


def contradiction_tender(out: Path) -> Path:
    pages = []
    def page(paras):
        pg = Page(); y = 50
        for s in paras: y = pg.para(L, y, wrap(s, 92), 10, 13) + 6
        pages.append(pg)
    page(['1 Scope', '1.1 Selection of wind projects for a total capacity of 800 MW will be carried out through e-bidding and e-reverse auction.',
          '2 Bid Security', '2.1 Bid Security of INR 6,00,000/MW (Indian Rupees Six Lakh/MW Only) shall be furnished as a bank guarantee.',
          '2.2 The Performance Security shall be INR 12,00,000/MW (Indian Rupees Twelve Lakh/MW Only) per project. In case of projects located in '
          'the North-Eastern states, the Performance Security shall be INR 6,00,000/MW (Indian Rupees Six Lakh/MW Only).',
          '3 Commissioning', '3.1 The Scheduled Commissioning Date shall be 18 (eighteen) months from the effective date of the PPA. For projects '
          'with energy storage, the Scheduled Commissioning Date shall be 24 (twenty-four) months from the effective date of the PPA.',
          '3.2 The shortlisting of bidders shall follow Clause 5.2.'])
    page(['4 Evaluation', '4.1 Bidders whose final tariff is within 3% of the lowest tariff (L1 + 3% of L1) shall be eligible for award.',
          '4.2 Illustration: L1 tariff discovered after e-RA: Rs. 2.00/kWh. The range (L1+3% of L1): Rs. 2.10/kWh.',
          '4.3 The initial auction period will be of 30 (thirty) minutes with auto extension by 8 (eight) minutes. Such auto extension shall be '
          'effected if a bidder causes a change in its zonal placement.',
          '5 Shortlisting', '5.1 The tariff shall be quoted up to two places of decimal; any further digits shall be ignored.',
          '5.2 Bid validity: the response to RfS shall be valid for 12 months from the last date of bid submission.'])
    page(['Annexure-A: Reverse Auction Rules', 'Rule 3. The auction will be extended by 8 minutes whenever any bid is received in the last 8 minutes.',
          '6 Commencement', '6.1 The Scheduled Commissioning Date shall be 15 (fifteen) months from the effective date of the PPA.',
          '7 Security', '7.1 The Earnest Money Deposit (EMD) shall be INR 8,00,000/MW (Indian Rupees Eight Lakh/MW Only).'])
    return write_pdf(pages, out)
