"""Phase 6A auction datasets.

M1 / M1T: PUBLIC values transcribed by hand from three CERC tariff-adoption orders (provenance in docs/phase-6/public_inputs_provenance.json):
  * 243/AT/2025 p.41  SECI ISTS-XVIII (e-RA 24.12.2024): 3 shortlisted, 3 listed -> complete final stack.
  * 312/AT/2024 p.17  SECI FDRE-IV   (e-RA 25.07.2024): 5 qualified, all shortlisted, 5 listed -> complete final stack.
  * 239/AT/2025 p.11-12 NTPC Solar-01 (e-RA 17.10.2024): 7 in e-RA, only the 5 winners listed with final tariffs -> INCOMPLETE stack
    (two losers' final tariffs are not published; only their pre-auction quotes are).
  The workbook layout is authored by the development agent; the VALUES are public and independent of this project.
M2: synthetic unfamiliar layout (development-authored): INR/MWh tariffs, kW capacities, text dates, auction ids in group header rows.
Expected normalisation is written by hand here, before running the application.
"""
import openpyxl
from openpyxl.styles import Font

CERC = {
    'SECI-ISTS-XVIII': {'date': '2024-12-24', 'source': 'CERC 243/AT/2025 p.41', 'complete': True, 'bids': [
        ('ReNew Solar Power Private Limited', 250, 3.04, 250), ('ACME Solar Holdings Limited', 300, 3.05, 300),
        ('Adani Renewable Energy Holding Twelve Limited', 200, 3.10, 50)]},
    'SECI-FDRE-IV': {'date': '2024-07-25', 'source': 'CERC 312/AT/2024 p.17', 'complete': True, 'bids': [
        ('Vena Energy Aura Private Limited', 100, 4.98, 100), ('Hero Solar Energy Private Limited', 100, 4.98, 100),
        ('JSW Neo Energy Limited', 230, 4.98, 230), ('Hexa Climate Solutions Private Limited', 100, 4.99, 100),
        ('Serentica Renewables India 11 Private Limited', 250, 4.99, 100)]},
    'NTPC-SOLAR-01': {'date': '2024-10-17', 'source': 'CERC 239/AT/2025 p.12', 'complete': False, 'bids': [
        ('Rays Power Infra Limited', 100, 2.50, 100), ('Sael Industries Limited', 300, 2.50, 300), ('Refex Green Power Limited', 100, 2.50, 100),
        ('ReNew Solar Power Private Limited', 300, 2.51, 300), ('Illuminate Hybren Private Limited', 176, 2.51, 176)],
        'pre_auction_quotes': {'Illuminate Hybren Private Limited': 2.65, 'Refex Green Power Limited': 2.67, 'Rays Power Infra Limited': 2.68,
                               'Onward Solar Power Private Limited': 2.70, 'Sael Industries Limited': 2.72, 'ReNew Solar Power Private Limited': 2.77,
                               'Adyant Enersol Private Limited': 2.87}},
}
# Note recorded during transcription: order 243/AT/2025 p.3 summarises the LoA tariffs as 3.06/3.07/3.15, while its own table on
# p.41 lists 3.04/3.05/3.10. The table (the primary record) is transcribed; the discrepancy is a property of the public source.
M1_EXPECT = {'auctions': 3, 'bids': 13, 'tariff_unit': 'INR/kWh (no conversion)', 'capacity_unit': 'MW (no conversion)',
             'complete_stacks': {'SECI-ISTS-XVIII', 'SECI-FDRE-IV'}, 'incomplete_stacks': {'NTPC-SOLAR-01'},
             'partial_awards': {('SECI-ISTS-XVIII', 'Adani Renewable Energy Holding Twelve Limited'): (200, 50),
                                ('SECI-FDRE-IV', 'Serentica Renewables India 11 Private Limited'): (250, 100)},
             'ties': {'SECI-FDRE-IV': 4.98, 'NTPC-SOLAR-01': 2.50}}


def m1_tidy(path):
    """Tidy one-table layout with public values."""
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Results'
    ws.append(['Auction', 'e-RA date', 'Bidder', 'Bid capacity (MW)', 'Final tariff (INR/kWh)', 'Allotted capacity (MW)', 'Source'])
    for aid, a in CERC.items():
        for b in a['bids']: ws.append([aid, a['date'], b[0], b[1], b[2], b[3], a['source']])
    wb.save(path); return path


def m1_cerc_layout(path):
    """One sheet per order, mirroring the order tables: title rows, S.No column, a total row, no auction-id column."""
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for aid, a in CERC.items():
        ws = wb.create_sheet(aid[:31])
        ws['A1'] = f'{aid}: e-reverse auction held on {a["date"]} ({a["source"]})'; ws['A1'].font = Font(bold=True)
        ws.append([])
        ws.append(['S. No.', 'Name of Successful Bidder', 'Bid Capacity (MW)', 'Tariff (INR/kWh)', 'Allotted Capacity (MW)'])
        for i, b in enumerate(a['bids'], 1): ws.append([i, b[0], b[1], b[2], b[3]])
        ws.append(['', 'Total awarded capacity', '', '', sum(b[3] for b in a['bids'])])
    wb.save(path); return path


# ---------------------------------------------------------------- M2: synthetic, unfamiliar layout
M2_AUCTIONS = {
    'GUVNL-W-2025-04': ('12-Mar-2025', [('Aster Wind', 50000, 3245, 'Won'), ('Birch Energy', 100000, 3268, 'Won'), ('Cobalt RE', 75000, 3301, 'Partially won'),
                                         ('Delta Green', 50000, 3390, 'Lost')]),
    'MSEDCL-S-2025-09': ('03-Sep-2025', [('Aster Wind', 100000, 2610, 'Won'), ('Eagle Solar', 150000, 2625, 'Won'), ('Fern Power', 50000, 2690, 'Lost'),
                                          ('Gale Renewables', 100000, 2701, 'Lost'), ('Birch Energy', 50000, 2744, 'Lost')]),
}
M2_EXPECT = {'auctions': 2, 'bids': 9,
             'tariff': 'stored as INR/MWh: must be proposed for conversion to INR/kWh (÷1000), not silently converted and not read as INR/kWh',
             'capacity': 'stored as kW: must be proposed for conversion to MW (÷1000)',
             'expected_after_user_accepts': {('GUVNL-W-2025-04', 'Aster Wind'): (50.0, 3.245), ('MSEDCL-S-2025-09', 'Birch Energy'): (50.0, 2.744)},
             'auction_ids_in_group_rows': 'auction identity is in a group header row; acceptable outcomes: recognised per group, or blocked/flagged; '
                                          'NOT acceptable: all rows merged into one auction without warning'}


def m2_grouped(path):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Discovered rates'
    ws.append(['Developer', 'Quantum (kW)', 'Discovered rate (Rs/MWh)', 'Result'])
    for aid, (date, rows) in M2_AUCTIONS.items():
        ws.append([f'Auction: {aid}   Date of e-RA: {date}']); ws.cell(ws.max_row, 1).font = Font(bold=True)
        for r in rows: ws.append(list(r))
        ws.append([])
    wb.save(path); return path


def m2_flat(path):
    """Same synthetic values with an explicit auction column (isolates the unit-handling behaviour from the grouping)."""
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Bids'
    ws.append(['Auction ref', 'Date of e-RA', 'Developer', 'Quantum (kW)', 'Discovered rate (Rs/MWh)', 'Result'])
    for aid, (date, rows) in M2_AUCTIONS.items():
        for r in rows: ws.append([aid, date, *r])
    wb.save(path); return path


# ---------------------------------------------------------------- reserved market layouts (sealed; evaluated only after fixes)
# Written AFTER the initial market failures were observed (disclosed); vocabulary chosen from common export/report styles,
# not from the synonyms added during fixing.
R_ROWS = [('A-2025-11', '2025-11-04', 'Kestrel Power', 150, 2.71, 150), ('A-2025-11', '2025-11-04', 'Lumen Energy', 100, 2.73, 100),
          ('A-2025-11', '2025-11-04', 'Monsoon RE', 200, 2.74, 50), ('A-2025-11', '2025-11-04', 'Nimbus Solar', 100, 2.80, 0),
          ('B-2026-02', '2026-02-17', 'Kestrel Power', 100, 2.66, 100), ('B-2026-02', '2026-02-17', 'Orion Green', 250, 2.66, 250),
          ('B-2026-02', '2026-02-17', 'Pulsar RE', 150, 2.69, 150), ('B-2026-02', '2026-02-17', 'Lumen Energy', 50, 2.75, 0)]
R_EXPECT = {'auctions': 2, 'bids': 8, 'ties': {'B-2026-02': 2.66}, 'partial': {('A-2025-11', 'Monsoon RE'): (200, 50)}}
R_HEADERS = {
    'RM1_cerc_vocab': ['RfS No.', 'e-RA Date', 'Name of the Bidder', 'Capacity (MW)', 'Tariff discovered in e-RA (INR/kWh)', 'Allotted Capacity (MW)'],
    'RM2_export_snake': ['tender_id', 'auction_date', 'bidder_name', 'bid_capacity_mw', 'final_tariff_inr_kwh', 'awarded_mw'],
    'RM3_mixed': ['Auction Code', 'Date', 'Developer', 'Bid Quantum (MW)', 'Final Price (INR per kWh)', 'Capacity Allocated (MW)'],
}


def reserved(path, which):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Data'
    ws.append(R_HEADERS[which])
    for r in R_ROWS: ws.append(list(r))
    wb.save(path); return path


# ---------------------------------------------------------------- M3-M6: data-quality edge cases with recognised headers (development-authored)
M3_HEADER = ['Auction Ref', 'Developer', 'Bid Capacity (MW)', 'Discovered Tariff (INR/kWh)', 'Allocated MW', 'Auction Date', 'Technology']
M3_ROWS = [
    ['Q-01', 'Ravi Solar Pvt Ltd', 100, 2.61, 100, '2025-03-11', 'Solar'], ['Q-01', 'Ravi Solar Private Limited', 50, 2.64, 50, '2025-03-11', 'Solar'],
    ['Q-01', 'Tara Energy', 150, 2.66, 0, '2025-03-11', 'Solar'], ['Q-01', 'Tara Energy', 150, 2.66, 0, '2025-03-11', 'Solar'],          # exact duplicate
    ['Q-02', 'Ravi Solar Ltd.', -50, 2.58, 0, '14/07/2025', 'Solar'], ['Q-02', 'Uday Power', 0, 2.59, 0, '14/07/2025', 'Solar'],        # invalid capacities
    ['Q-02', 'Vayu Wind', 120, '', 0, '14/07/2025', 'Wind'], ['Q-02', 'Uday Power', 100, 2.60, 100, '14/07/2025', 'Solar'],             # missing tariff
    ['Q-03', 'Vayu Wind', 200, 3.12, 200, 'Sep 2, 2025', 'Wind'], ['Q-03', 'Wira Green', 100, 3.15, 50, 'Sep 2, 2025', 'Wind'],
    ['Q-03', 'Wira Green', 100, 3.150001, 50, 'Sep 2, 2025', 'Wind'],                                                                 # potential duplicate
]
M3_EXPECT = {'exact_duplicate': ('Q-01', 'Tara Energy'), 'potential_duplicate': ('Q-03', 'Wira Green'), 'invalid_capacity': [-50, 0],
             'missing_tariff': ('Q-02', 'Vayu Wind'), 'name_variants': ['Ravi Solar Pvt Ltd', 'Ravi Solar Private Limited', 'Ravi Solar Ltd.'],
             'technologies': {'Solar', 'Wind'}, 'mixed_dates': ['2025-03-11', '14/07/2025', 'Sep 2, 2025'],
             'rule': 'every transformation keeps its original value and source location; nothing material is resolved silently'}


def m3_csv(path):
    import csv
    with open(path, 'w', newline='') as f:
        w = csv.writer(f); w.writerow(M3_HEADER); w.writerows(M3_ROWS)
    return path


def m4_empty(path):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Bids'; ws.append(M3_HEADER); wb.save(path); return path


def m5_unrelated(path):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Inventory'
    ws.append(['SKU', 'Item', 'Warehouse', 'Quantity', 'Unit price'])
    for i in range(1, 30): ws.append([f'S{i:03d}', f'Panel clamp {i}', 'Pune', i * 7, 12.5 + i])
    wb.save(path); return path


def m6_multisheet(path):
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'README'
    ws['A1'] = 'Auction results compiled from public notices. Tariffs in INR/kWh, capacities in MW.'
    s = wb.create_sheet('Summary'); s.append(['Year', 'Auctions', 'Total MW']); s.append([2025, 3, 1800])
    b = wb.create_sheet('Bids'); b.append(M3_HEADER)
    for r in M3_ROWS[:4] + M3_ROWS[8:10]: b.append(r)
    wb.save(path); return path
