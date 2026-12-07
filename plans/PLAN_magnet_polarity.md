# Plan: polarity of each magnet, per experiment and overview record

**Status (2026-12-07): drafted, awaiting approval.** Three questions are open
([below](#open-questions)).

Related:
- [PLAN_overview_record_checks.md](PLAN_overview_record_checks.md): clock drift
  and lag, pupitre ↔ Overview field check (absolute values, because of the
  polarity). This plan was its "part B".
- [PLAN_pupitre_etl_spec.md](PLAN_pupitre_etl_spec.md): which `Ucoil` and
  `Idcct` channels belong to which magnet.

## Goal

Every experiment, and every live overview record, says for each of its
resistive magnets whether it ran in direct or reversed polarity, and when that
changed. For an overview record, the polarity is given for each attached
pupitre file, or for each Archive file when no pupitre file is attached.

## Findings (2026-12-07)

Measured on 182 pupitre / Overview pairs of M8, M9 and M10 (2019–2026) and on
`magnetdb-2026-11-16-m8hybrid.duckdb`.

**Where the sign is**

| Quantity | Sign |
|---|---|
| Currents (`Idcct1–4`, `Courant_A1–A4`, `Courant_GR1/GR2`) | always positive, in both systems |
| pupitre `Field` | always positive in these pairs; slightly negative at rest in older M5 and M7 files ([below](#negative-field-in-the-bins)) |
| Overview `Champ_magn` | follows the polarity from 2023 on only |
| **Magnet voltages**: pupitre `Ucoil<n>` (sums `UH`, `UB`), pigbrother `Tensions_Aimant/ALL_internes` (insert) and `ALL_externes` (Bitters) | **follow the polarity of each magnet** |

- The voltages are in all the files needed: pupitre, Overview, and Archive,
  including the older Archive files that have no field channel.
- The rule is not ambiguous: with the ETL applied, on 6 pupitre files of M9 and
  M10, `|UH|` and `|UB|` stay above 8.8 V whenever the current of the magnet
  exceeds 1000 A, and the shortest period between two changes is 458 s.

**What was found**

- 24 of the 182 pairs (1 in 8) have a reversed magnet at some time. Most of them
  change polarity within the file, up to 9 times: one sign per file is not
  enough.
- pupitre and pigbrother voltages agree, except on `M8_Overview_230915-1446`
  (insert: negative in pigbrother, positive in the pupitre).
- **Opposed magnets**: 18 records of `M10_A250429_00` (13 and 20–26 May,
  16–24 September 2025) ran, wholly or partly, with the insert and the Bitters
  at opposite signs. `Champ_magn` confirms it: there it is the *difference* of
  the two contributions (Bitters 3.41 G/A on GR1, insert 7.335 G/A on GR2). The
  pupitre `Field` still adds them, so it is **too high**: by 5 to 13 % for the
  median of most of these records, 20 % and more at times. The field statistics
  of these experiments are affected. The other assemblies were not searched.
- In the three opposed records fitted (`M10_Overview_250520-1343`,
  `250520-1640`, `250524-0934`), the voltages give insert reversed, Bitters
  direct; `Champ_magn` has the two signs the other way round. When both magnets
  have the same sign, the two sources agree (question 1).

### Negative field in the bins

Found while comparing the statistics scripts (ROADMAP A28), on the 6 510
experiments of the same database. Both scripts sort the samples by **signed**
field into bins that start at 0 T, so a sample with a negative field is in no
bin: it is missing from `exp_assembly_bin_stats`, `exp_part_bin_stats` and their
`op_*` equivalents.

| Housing | Files concerned | Time in no bin | Share of the recorded time |
|---|---|---|---|
| M5 (2014–2017) | 145 | 29.0 h | 3.6 % |
| M7 (2014–2017) | 132 | 29.6 h | 8.5 % |
| M8 (2023–2025) | 6 | 0.08 h | 0.02 % |
| M9, M10 | 2 | a few seconds | — |

- Nearly all of it is time at rest, the field reading just below zero. Only 12
  files (M7 7, M5 3, M8 2), 17 minutes in all, go below −0.1 T. Whether a magnet
  was reversed in these 12 has not been checked.
- `field_max`, `field_mean` and `field_median` use the signed field too: 40
  experiments have a negative `field_max`.
- The time with field on (`duration_field_on_s`) is settled separately, in A28.
- To decide here, once the polarity is known: sort by absolute field (the time
  at rest then goes to the 0–0.1 T bin), or keep the sign and add negative bins.
  Either way the statistics of the files above must be computed again.

## Decisions proposed

| Topic | Proposal |
|---|---|
| Rule | While the current of a magnet exceeds 1000 A, its polarity is the sign of its voltage. Consecutive samples of the same sign form a period; time spent below 1000 A does not end a period unless the sign differs afterwards |
| Magnets | Resistive ones: insert (`IH` / `UH`), Bitters (`IB` / `UB`), under their name in `assembly_magnets`. The superconducting magnet of M8 is out of scope |
| Value | `"+"`, `"-"`, `"+-"` (both within the file), or null when the magnet never exceeds 1000 A |
| `experiments.polarity` | JSON, from the pupitre file: `{"<magnet>": {"polarity": "+-", "source": "UH", "periods": [{"start", "end", "sign"}, …]}}`, times in UTC on the pupitre clock |
| `overview_records.polarity` | JSON by file: `{"<file>": {"<magnet>": {…}}}`. One entry per file of `sources_pupitre`; when that list is empty, one per file of `sources_archive` (`source`: `ALL_internes` / `ALL_externes`, pigbrother clock drift removed) |
| Storage | JSON columns, like `etl_checks` and `checks`; no new table |
| Clocks | Times stay on the clock of the file they come from. `sync_info.pupitre_lags` gives the lag between the two |

## Files affected

| File | Action |
|---|---|
| `python_magnetrun/python_magnetrun/analysis/polarity.py` | create: periods from a current and a voltage; Archive loader |
| `python_magnetrun/tests/analysis/test_polarity.py` | create |
| python_magnetrun submodule | bump |
| `to_duckdb/src/magnetdb_duckdb/schema.py` | edit: the two columns |
| `to_duckdb/src/magnetdb_duckdb/check_experiment_files.py` | edit: fill `experiments.polarity` in the `--etl` pass, which already loads each file with its magnet channels |
| `to_duckdb/src/magnetdb_duckdb/check_overview_records.py` | edit: fill `overview_records.polarity` |
| `to_duckdb/tests/test_check_experiment_files.py`, `test_check_overview_records.py`, `test_schema.py` | edit |
| `to_duckdb/docs/schema.md` | edit |

Not changed: the build script, the dashboard, and the field statistics.

## Steps

1. Tests of the rule first: direct, reversed, changed within the file, opposed
   magnets, magnet idle, short dip below 1000 A, missing voltage → verify: they
   fail.
2. `polarity.py` → verify: the tests pass; on the 182 pairs, pupitre and
   pigbrother give the same polarity for each magnet, except on the M8 file
   above.
3. Schema and `experiments.polarity` (tests first) → verify: to_duckdb tests
   pass; the files listed in the findings get the expected values.
4. `overview_records.polarity` (tests first): copied from the matching
   experiment when it is stored, read from the Archive files otherwise →
   verify: a record with two pupitre files, one with Archive files only, one
   with neither.
5. Full run on a scratch copy of the latest DB → verify: 6 543 experiments;
   2 813 live records with pupitre files, 254 with Archive files only, 4 with
   neither (2026-11-16 DB). **Stop: the user reviews the distribution by
   housing and year, and the list of opposed runs.**
6. `docs/schema.md`, results in this plan.

One commit per part (python_magnetrun, then to_duckdb); no push.

## Open questions

1. **Opposed magnets on M10, May 2025:** which magnet was reversed, the insert
   (voltages) or the Bitters (`Champ_magn`)? Rechecked on 2026-12-07 with the
   wiring of M10 (GR1 Bitters, GR2 insert): the disagreement is real, not a
   labelling error. It concerns only the overall direction of the field; both
   sources agree that the magnets are opposed, and on the size of the field.
   Proposal: trust the voltages, and note the disagreement.
2. **Does `+` mean the same field direction on every housing?** If not, the sign
   would be stored relative to the usual wiring of each housing. The M8 file
   above may be a sensor wired the other way round in one of the two systems.
3. **A tag for opposed runs** (e.g. `check:magnets_opposed`), so that they stand
   out in the tables? Proposal: yes, after step 5.

## Follow-ups (each needs its own plan)

- Field of opposed runs: correct `Field` from the factors in use and the
  polarities, or mark the statistics of these experiments.
- Negative field in the bin statistics and in `field_max` / `field_mean` /
  `field_median`: see [above](#negative-field-in-the-bins).
- Polarity in the dashboard (experiment and overview-record tables, File
  viewer), and in the build.
- dmesg logs record the inverter polarity (`Polarité`): an independent source
  for the periods they cover.
