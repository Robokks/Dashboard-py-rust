# Bearing Press Test Rig reports

Report selection is on the left; general information, LH/RH measurements and PLC results are on the right. Excel, PDF, Print, Ask AI and Summary Report are in the top toolbar.

Configure seven final-result **Report** rows in the active tag workbook using these source names: lh_press_position, rh_press_position (mm), lh_press_load, rh_press_load (N), lh_result, rh_result, overall_result. Use actual PLC register addresses and data types supplied by site engineering. Numeric result convention is 1=OK, 0=NOT OK; verify this convention before deployment. Missing or unsupported codes are unavailable. No live servo-position substitution. The command-6 capture stores source names with the measurement payload before ACK. Historical rows with recognized names remain readable; missing results stay unavailable.

The shared lightweight natural-language parser uses Python standard library only (no model server or LLM), and supports serial, model, dates, shift, operator, repeat, result, grouping, and Excel/PDF/print actions. Examples: "Export yesterday's shift B NOT OK reports to Excel and PDF", "Show this month's model-wise summary", "Print current summary". All data retrieval is read-only, filtered using parameter-bound repository queries. Queries over 10000 matching master records require a narrower date range. Individual PDF batch export is limited to 1000 tests.

Summary graphs show production distribution and grouped counts, LH/RH position/load Individuals charts, min/mean/max, estimated sigma=mean moving range/1.128, mean +/- 3 sigma, optional specification limits and provisional Cp/Cpk. The charts are preliminary, not a validated control plan; use a stable homogeneous process and sufficient baseline samples. Pass rate excludes incomplete/unavailable results. Test duration is master start-to-end time, not PLC cycle-time feedback. All displayed report times use IST.

No PLC writes or changes to communication permissions are made by report queries. No additional runtime dependency or model download. Exports use the existing reportlab/openpyxl dependencies. Multi-record print currently exports a PDF for printing; individual and summary print use browser print preview.

The toolbar provides independent Individual Report, Summary Report and SPC Analysis pages. Production summary exports omit SPC; SPC exports contain measurement statistics and control charts. NLP commands containing SPC/control chart/capability/Cpk select the SPC page. All three share the same date/model/serial/shift selection and demo mode.

Report exports use the existing SML Mahindra logo only, with a shared Bearing Press Test Rig heading. A single inspection Excel export opens on a print-ready Test Report sheet; PDF uses one A4 portrait page per test. Supporting records and selection remain separate workbook sheets. Summary and SPC use landscape pages and branded tables/charts. Demo exports retain an explicit synthetic-data notice. Raw numbers remain numeric; human-readable report times use IST.


## Advanced NLP and demo dataset

Examples: "Generate graph shift-wise between 01/12/2026 and 09/12/2026 include shifts A and B exclude model X"; "Generate table yesterday exclude NOT OK"; "Show reports on 09-Dec-2026 shift C". Dates use IST and inclusive range endpoints, with DD/MM/YYYY or YYYY-MM-DD or DD-Mon-YYYY. Include lists are OR within the same field, AND across fields; excludes remove matching values. Shift uses stored shift feedback, not inferred from timestamps. Advanced NLP filters stay visible and can be cleared. Graph/table presentation is selectable manually and through NLP. Excel chart-only retains source tables for data traceability. PDF and print use the selected presentation.

Summary Report supports exact individual inspection drill-down by serial, repeat, date, shift and record ID. Return to summary restores the prior filters and results.

Load demo data seeds a private in-memory SQLite database with 315 synthetic tests (15/day, 21 calendar dates including today, with today's timestamps limited to elapsed time). Three models and historical A/B/C shifts are populated, with OK and NOT OK results and varying measurements. The demo uses the same query engine as production; no records are written to the actual database. Seed is stable per process/calendar day, refreshed on the next day's query.


## SQL injection regression coverage

Ask AI produces validated structured filters, never SQL. SQLite uses fixed statements with bound placeholders; SQLAlchemy binds values for relational adapters. Report IDs and rollover lookups use bound values, and rollover identifiers must match the generated naming pattern. SQL-shaped NLP requests are rejected rather than silently broadened; quoted identifiers remain literal values. No keyword filter is relied upon as the database security boundary. Regression fixtures check exact-match and include/exclude values, malformed filters, HTTP permissions and the MySQL/MSSQL dialect compilation. Live MySQL/SQL Server server qualification remains necessary; use dedicated SELECT-only database credentials for standalone report access.

A closed master log with no committed final datalog is classified as Not tested (possibly aborted), not NOT OK or Unknown. A still-open master log is Incomplete. A recorded final datalog with unrecognized result feedback is Unknown. Not tested and incomplete cycles are excluded from pass rate and SPC; missing cycle measurements remain unavailable. The database does not currently prove the specific abort reason, so the viewer does not assert one. Demo data includes closed master records with no datalog.

## NLP failure analysis in Summary Report

Commands: "Which parameter failed?", "failure report with trend graph what parameter failed last 20 days", "Generate failure trend for LH load last week", and "Export failure report to Excel and PDF". The Summary page displays the analysis without opening SPC or a new page. The regular summary and detailed record drill-down remain available. An analysis-only request retains the current scope when one exists.

For each final measurement source (lh_press_position, rh_press_position, lh_press_load, rh_press_load), the optional Report tags <source>_result, <source>_lsl and <source>_usl must be latched and captured with the same final measurement. Alternate suffixes ok_nok/status, lower_limit/min_limit and upper_limit/max_limit are recognized. Parameter NOT OK is confirmed only by recorded PLC parameter feedback; outside-limit measurements are separate evidence using historical recorded limits, not today's limits or SPC control limits. An overall NOT OK without a parameter result or an out-of-limit recorded value is shown as cause not recorded. Demo data contains explicit synthetic evidence. Not tested and incomplete cycles do not contribute to failure trends. Trends are final measurements across tests, not within-cycle waveforms. Excel and PDF include failure evidence, daily trend and actual measurement trends.

Summary navigation uses only the Detailed test records table. Its local search matches literal displayed or raw values (serial, model, part, operator, shift, result, date, measurements), with paginated rows and a sticky View report action. Back to Summary restores the table search, page and scroll. A new report query clears the local search. Local table search does not modify the aggregate graphs or exported report scope; use the main report filters or Ask AI for that.

NLP supports `day before yesterday` and `the day before yesterday`, including date combinations. `yesterday pass trend` and `day before yesterday and yesterday failure trend` generate count and rate graphs in Summary Report, hourly for one date and daily for multiple dates. Rates use OK + NOT OK as denominator; unclassified records remain visible, and no-result intervals have no rate. The failure trend retains parameter evidence and measurement plots. A4 PDF and Excel exports include the trend.

Demo parameter, side and overall feedback are derived from the same synthetic limits and actual values. Failure evidence shows recorded PLC feedback, independent limit result and an explicit mismatch warning when PLC OK exceeds a recorded limit. Real historical PLC results are never overwritten; production pass rate remains based on recorded overall feedback. A calculated NOK does not itself assert a confirmed PLC rejection.

The question-mark toolbar button opens the Report Assistant command guide with 28 editable examples, supported/unsupported requests and syntax instructions. Local typing suggestions use a bounded dictionary and context rules; no AI model or network call is needed. Up/Down highlights, Tab or Enter (highlighted) accepts, Escape dismisses, and Ask executes. Clicking an example or suggestion never executes a request. The guide and suggestions are excluded from print.
