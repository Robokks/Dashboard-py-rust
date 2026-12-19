# Continuous DI/DO acquisition

Tag Config → SLMP → Digital inputs (DI) / Digital outputs (DO).
Add one Boolean scalar per displayed signal, with the same name as the
dashboard's configured channel. Use M100 for a bit, D1700 for a 0/1 word,
or D1700.3 for decimal bit 3 of a word. These are examples, not site addresses.
Save then Apply to simulator while idle. Active DI/DO groups supersede the
corresponding legacy I/O diagnostics groups. The simulator decodes its cached
snapshot on each acquisition; missing bit memory remains unavailable.

PlcReadPlan.read_cycle(adapter) reads Telegram, Fault and configured DI/DO
through a single serialized read-only adapter. Digital points already acquired
as D words are reused, adjacent additional points are grouped, and incomplete
cycles raise rather than publish partial results. No output forcing or write
operations are involved.

The application still uses the Rust simulator. The existing SLMP3E adapter
remains loopback-only; physical PLC connection and physical X/Y addresses are
not enabled by this change. D/M feedback addresses must be verified against
the site PLC program before commissioning. Do not treat simulation values
as physical machine feedback.

## Array-first DI/DO
New mappings use an optional DI and DO array in the SLMP tag editor. M100[64]
reads 64 bits; D1700[4] reads 4 packed words (64 Boolean values). Local index
0 is the first bit, index 16 in a D array is bit 0 of the next word. Whole
configured ranges are acquired even with sparse or no named channels; adjacent
or overlapping ranges are coalesced and cached Telegram/Fault words reused.
Existing individual mappings remain valid, with a Convert to array option for
homogeneous M-bit or packed D-bit addresses. No physical address is assumed.
