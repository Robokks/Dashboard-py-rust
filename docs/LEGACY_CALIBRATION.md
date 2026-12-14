# LabVIEW calibration XLS download
The accepted XLS is tab-separated text, not binary BIFF Excel. Keep the original 19-column header, including duplicate SENSITIVITY fields. Import through Download > File configuration > Calibration file > Browse. Preview before download. A0–A9 are ten contiguous channels, not PLC addresses.

Only these seven fields are written:
| XLS column (1-based) | Meaning | PLC Calibration Source |
|---|---|---|
| 4 | Polynomial A | polynomial_a |
| 5 | Polynomial B | polynomial_b |
| 6 | Polynomial C | polynomial_c |
| 12 | Linear M | linear_m |
| 13 | Linear C / offset | linear_offset |
| 16 | ABS | absolute |
| 15 | Invert | invert |

Rated output, full scale, sample count, units, names, serials and dates are reference metadata, never part of this XLS download. Array tags must match the channel count; explicit scalar tags such as A0.linear_m are allowed. Exactly one mapping per channel per approved field is required. No padding, duplicate mappings, recomputation, or implicit PLC address assignment. Fractional fields require REAL32, flags use configured Boolean or numeric representation. Existing mapped transfer planner validates all values before transfer and verifies readback. Unknown, missing, duplicate or incorrectly sized mappings reject the download.

V0.9.0 calibration hotfix includes the operator hotfix. Main and V2 remain unchanged. Real PLC register addresses and word order are determined by the configured active tag map; actual rig mapping has not been supplied or verified.
