# Bearing Press Test Rig reports

Report selection is on the left; general information, LH/RH measurements and PLC results are on the right. Excel, PDF, Print, Ask AI and Summary Report are in the top toolbar.

Configure seven final-result **Report** rows in the active tag workbook using these source names: lh_press_position, rh_press_position (mm), lh_press_load, rh_press_load (N), lh_result, rh_result, overall_result. Use actual PLC register addresses and data types supplied by site engineering. Numeric result convention is 1=OK, 0=NOT OK; verify this convention before deployment. Missing or unsupported codes are unavailable. No live servo-position substitution. The command-6 capture stores source names with the measurement payload before ACK. Historical rows with recognized names remain readable; missing results stay unavailable.

The shared lightweight natural-language parser uses Python standard library only (no model server or LLM), and supports serial, model, dates, shift, operator, repeat, result, grouping, and Excel/PDF/print actions. Examples: "Export yesterday's shift B NOT OK reports to Excel and PDF", "Show this month's model-wise summary", "Print current summary". All data retrieval is read-only, filtered using parameter-bound repository queries. Queries over 10000 matching master records require a narrower date range. Individual PDF batch export is limited to 1000 tests.

Summary graphs show production distribution and grouped counts, LH/RH position/load Individuals charts, min/mean/max, estimated sigma=mean moving range/1.128, mean +/- 3 sigma, optional specification limits and provisional Cp/Cpk. The charts are preliminary, not a validated control plan; use a stable homogeneous process and sufficient baseline samples. Pass rate excludes incomplete/unavailable results. Test duration is master start-to-end time, not PLC cycle-time feedback. All displayed report times use IST.

No PLC writes or changes to communication permissions are made by report queries. No additional runtime dependency or model download. Exports use the existing reportlab/openpyxl dependencies. Multi-record print currently exports a PDF for printing; individual and summary print use browser print preview.

The toolbar provides independent Individual Report, Summary Report and SPC Analysis pages. Production summary exports omit SPC; SPC exports contain measurement statistics and control charts. NLP commands containing SPC/control chart/capability/Cpk select the SPC page. All three share the same date/model/serial/shift selection and demo mode.
