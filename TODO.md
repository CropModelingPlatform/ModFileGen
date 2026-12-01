# ModFileGen TODO

This file is the project's persistent task list. Keep tasks short, actionable,
and linked to an issue or pull request when one exists.

## In progress

- [ ] Complete soil-specific parameter support for DSSAT using
  `ParameterResolver` and `SoilDataRepository`.
- [ ] Verify the STICS v11 `q0` computed strategy in standard and successive
  notebook runs, including multi-worker runs.

- [x] Make `agriscale import` replace all previous experiment inputs and
  outputs atomically, including management operations, soils/layers, weather,
  initial conditions, overrides and simulation lists. Preserve reference
  catalogues and leave dry runs or failed writes unchanged.

- [x] Import DSSAT `IC=0` as the shared initial set `idIni='0'`, with
  100% available water and zero mineral nitrogen; preserve the zero-residue
  defaults through ParameterResolver overrides and check the exported layers.

## Next

- [x] **The migrated Complex_formalisms_Antoine workspace runs through
  JavaSTICS v11, and agriscale agrees with it on every value.** Java 17 is
  in the `pycropml-wheel-314` conda environment -- the JRE bundled with
  JavaSTICS is a Windows build -- so `java -jar JavaSticsCmd.exe --run
  <workspace> <usm>` runs from WSL. The output selection has to be handed
  over too: a migrated workspace carries no `rap.mod`, `var.mod` or
  `prof.mod` at all, so JavaSTICS wrote empty ones and every
  `mod_rapport*.sti` came out empty until `common_rap()`, `common_var()`
  and `common_prof()` were copied in.

  **110 of 110 reported values identical**, over the four USMs and the six
  crop-seasons, on `masec(n)`, `mafruit`, `chargefruit`, the five stage
  dates, `laimax`, `QNplante`, `Qles`, `QNapp`, `ces` and `cep`. The
  generated inputs agree too: `climat.txt`, `fictec1.txt`, `fictec2.txt`,
  `station.txt`, `ficplt1.txt` and `ficplt2.txt` value for value, and
  `param.sol` and `ficini.txt` on everything but labels -- `02V2D1`
  against `Sol` for the soil's name, `:NO3initf:` against `:NO3init:`,
  `:densinitial:` against `densinitial`. STICS reads those by position.

  Getting there cost two real defects, both found by the comparison and
  neither visible before it:

  * **JavaSTICS v11 cannot run the v10 workspace at all.** Asked to run
    `Complex_formalisms_Antoine` it generates a v10-shaped `fictec1.txt`
    and `stics_modulo` refuses it: *Error reading tec file: fictec1.txt at
    variable humirac_decisemis*. So the comparison has to be
    JavaSTICS-on-v11 against agriscale-on-v11, which is also the one that
    isolates the converter from the migration.
  * **A file name differing only in case.** `usms.xml` names the cowpea
    technical file `Cowpea_tec.xml` for the intercrop's second plant and
    `cowpea_tec.xml` for the Cowpea USM, and only one of those is on
    disk. Windows and a default macOS volume see one file; Linux sees two.
    The import was passing on `/mnt/d` -- drvfs is case-insensitive -- and
    on a case-sensitive copy `Cowpea` was refused, which writes no
    workspace at all. JavaSTICS fails on it too and more quietly still:
    it writes no `fictec1.txt`, generates no `ficini.txt` either, and
    STICS then reads whatever the previous USM left behind. `Workspace.path`
    now falls back on a case-insensitive match, exact names winning and an
    ambiguous pair left alone.

  Still to look at: the cowpea structural template the migration fell back
  on, which this comparison did not reach.

- [ ] Correct the MasterInput schema foreign key from
  `InitialConditionsParameterOverrides.idIni` to `InitialConditions.idIni`:
  SQLite reports a foreign-key mismatch when enforcement is enabled.

- [ ] Support DSSAT mowing schedules (`.MOW`) through import and export,
  and validate `Alfalfa/AGZG1219.ALX` end to end. Deferred while the STICS
  import starts: this needs a dated cutting-operation family and its
  management policy in MasterInput, a documented schema migration, and
  dictionary definitions for DSSAT-specific parameters routed through
  `OperationParameterOverrides` / `ParameterResolver`. The shipped dictionary
  and MasterInput currently have no representation for `MOW` (remaining
  biomass), `RSPLF` (remaining leaf percentage), `MVS` (post-cut vegetative
  stage) or `RSHT` (remaining height). Handle automatic cutting separately
  through management overrides (`HMFRQ`, `HMGDD`, `HMCUT`, `HMMOW`, `HRSPL`,
  `HMVS`); add import/export and roundtrip tests for reported and automatic
  cuts in standard and successive simulations.

- [ ] Build an **import** level, so that a real model experiment can be
  round-tripped: model files → run → `MasterInput` → export → run → compare
  the two runs' output variables. It is the only test that would have caught
  every DSSAT defect found on this branch, because each showed up as a
  difference between an original run and a regenerated one. The corpus
  exists and is validated by the model authors: `dssat-csm-data` ships
  hundreds of experiments with their soils and weather, and JavaSTICS 175
  example workspaces. No reference output needs shipping -- the original is
  run on the same machine with the same engine, so any difference belongs to
  the round trip.

  `docs/dssat_import_mapping.md` maps `Maize/BRPI0202.MZX` section by
  section against `MasterInput`, with its soil `BRPI020001` and weather
  `BRPI0201.WTH`. `docs/dssat_import_architecture.md` then fixes how the
  code is organised: five pipeline stages with an immutable intermediate
  representation as the contract, a section registry so two people add two
  sections in two files, `Sourced[T]` provenance on every extracted value
  plus a ledger and a four-state coverage report (a column in no state
  fails the import), `DefaultOracle` asking `ParameterResolver` for the
  delta rule rather than reimplementing it, a repository writing one
  transaction per experiment, and deterministic ids so a re-import is
  idempotent. It also lists the six streams the work splits into.

  Two of its open decisions are now settled, in its section 10. One
  `MasterInput` holds many experiments, and `idExperiment` is the file
  name, not the code inside the file: across the 300 X files of
  `dssat-csm-data`, `<stem><crop>` gives 300 distinct keys and no
  collision, while the declared `*EXP.DETAILS` code is shared by two files
  four times over and disagrees with its own file name five times, because
  a copied file keeps the original's header. The declared code is imported
  as data and a mismatch is reported. `GeneralInformation` is keyed by
  `idExperiment` and `SimUnitList` gains a nullable `idExperiment` column
  -- a column and not a junction table, because the relation is one
  experiment to many simulations and never many to many.

  The identity table in that section says what is namespaced per
  experiment (managements, initial conditions, policies, operations) and
  what is deliberately shared (soils, stations, weather), with the rule
  that follows from sharing: an imported soil or station that already
  exists with different values is refused by name rather than overwritten,
  since another experiment depends on it.

  The last two are settled too, in its section 11. **All** the weather
  attached to an experiment is imported, not the simulated years: for each
  `WSTA` of `*FIELDS`, every `Weather/WSTA*.WTH` in full. Importing only
  the simulated years would make a shared station mean something different
  depending on which experiment was imported first. The volume does not
  argue otherwise -- the entire `dssat-csm-data` weather corpus is 582 783
  daily rows over 1049 files and 212 stations, median 1096 rows per
  station, and a second experiment at the same station adds none of them.

- [x] Streams D, E and F are written, and **`agriscale import` imports
  `BRPI0202` end to end**: 440 rows and 136 overrides into a
  `MasterInput`, with a ledger naming the rule and the file line behind
  every value.

  `identity.py` -- deterministic ids, namespaced by the experiment except
  for the soil and the station, which are shared. A name longer than the
  50 characters a key column holds is refused rather than truncated,
  since a truncated id collides with its neighbour.

  `conversions.py` -- one inverse per export conversion, each named after
  the function it undoes. `yyddd` to a date needs a century, and the
  pivot is 30 (`76` is 1976, `02` is 2002, which the experiment codes
  corroborate). The five fine-earth soil values need `SLCF` read first,
  which is why the mapping is a dependency order and not a loop in file
  order.

  `defaults.py` -- the delta rule in one place, asking `ParameterResolver`
  for the resolved default instead of reimplementing the two-column
  priority, so the two directions cannot drift apart. A Champ the
  dictionary does not declare raises here, where the rule named it,
  rather than at prefetch three stages later. This needed two small
  additions to the resolver: `definition_default` and `declares`.

  `mapping.py` -- `CHAMPS` is the Champ rule written out, and the only
  place the file-column-to-Champ map exists for the import. `*FIELDS`
  becomes `Coordinates` + `RAclimateD` + `Soil` + `SoilLayers`,
  `*TREATMENTS` becomes `CropManagement` + `SimUnitList`, the operations
  become policies plus dated operations with the offset from sowing, and
  everything the schema has no column for becomes an override at the
  right level.

  `repository.py` -- one transaction per experiment, so an import lands
  whole or not at all. Two refusals, both by name and both with
  `--replace` as the explicit way through: an experiment already
  imported, and a **shared** soil or station already present with
  different values, where the message names the columns that differ
  because "this soil already exists" is not actionable.

  Three defects the real import turned up. Several treatments share a
  level -- treatments 1 to 4 of `BRPI0202` all point at fertiliser level
  1, all eight at the same station -- so both `add_row` and
  `add_override` had to skip an identical repetition while still refusing
  a repeated identity carrying a *different* value, which is a real
  collision. `ChangeSet` is frozen, so the written counts belong to the
  caller and not to it. And a database older than a migration now says
  so instead of raising `no such table`.

  Verified on the real experiment: `sowingdate` 72 from `PDATE 02072`,
  `sdens` 7.0 from `PPOP` with `PLTPOP` 5.0 as an override, the first
  irrigation at +3 days of 7 mm, `BRPI020001`'s three layers back on
  fine earth at 17.0 and 28.0 %, and the coverage report at 89 mapped, 32
  equal-to-default, 79 not-applicable, 105 dropped.
- [x] `agriscale import` is testable on Windows before the round trip
  exists, and that is checked rather than assumed.
  `tests/test_import_portability.py` builds a tree shaped like
  `C:\DSSAT48` -- `Soil\` and `Weather\` beside the crop directory,
  which is the layout DSSAT itself installs, so the defaults need no
  options -- writes every file with CRLF and the DOS `0x1A` end-of-file
  byte, and imports it. The values come out identical to a Unix-ending
  file, because CRLF and `0x1A` are plumbing and not data.

  Two things make it portable and both are deliberate: every read names
  UTF-8 with replacement explicitly, since the platform default on
  Windows is cp1252 and a cp1252 byte in a `*NOTES` publication list
  would raise there and not here -- the worst kind of difference -- and
  **no engine is involved**, so the command works on a locked-down
  machine before anything is installed. `agriscale fixture` provides the
  `MasterInput` to import into.

  Documented in `docs/source/command_line.rst`, with the `bat` and `bash`
  forms, what the coverage line means, and the note that the comparison
  does not exist yet so the output should be read rather than trusted.
- [x] Two deductions the import was leaving empty, both named by the
  user. `InitialConditionsLayers.Lup` is deducible from `Ldown` -- the
  first layer starts at the surface and each one starts where the one
  above ends -- because DSSAT gives only the bottom (`ICBL`, as `SLB`
  does in a `.SOL`). And `CropManagement.DHarvest`, the declared duration
  from sowing, comes from `HDATE` when the experiment declares a harvest
  and is **200** when it does not, which is harvest at maturity: the
  value the fixture already uses, and better than 0, which the export
  reads as "no duration" and would run the season to the end of the
  simulation. Over the corpus, 678 crop-seasons take the 200 and the rest
  get a real duration (157, 105, 73, 62, 44 days).

- [x] **Stage 5 exists: `Importer/roundtrip.py`, and it works.** It reads
  a `Summary.OUT` with the import's own ruler reader -- both sides by the
  same reader, or the comparison compares two parsers -- compares two
  runs variable by variable at
  `abs(a - b) <= 1e-4 * max(1.0, abs(a), abs(b))`, with dates and counts
  exact and a variable on one side only always a difference. It also
  prepares a directory DSSAT can run the original experiment in and
  writes the `DSSBatch`.

  Run for real on `BRPI0202`: the original gives 8 runs
  (HWAM 4329, 4358, 4559 kg/ha) and the regenerated database gives 8.

  **Four defects in its first use, which is the whole argument for it.**

  1. *In the import, and the worst of them.* `*FERTILIZERS` writes one row
     per application, all under the same level number, and `parse_levels`
     merged them: two nitrogen applications became one and `NICM` came out
     70 against 50. Any section whose level number repeats on one ruler is
     a list of operations, and the extra rows now go to `Level.rows`.
     `BRPI0202` has 5 applications over 2 policies, and all 5 land.
  2. *In the export.* `writeBlockFertilizer` wrote `FAMP` straight from
     the row, and pandas turns a column with one NULL among several into a
     float column whose NULL is NaN -- so `   nan` went into a field DSSAT
     reads by position and the engine died on a floating-point exception,
     exit 136. The same NaN defect as the weather writer's, in another
     writer, and unreachable while every policy had one application.
     `measured_amount` now falls back to the dictionary, as the K line
     already did.
  3. *In the export.* Standard mode still used weather converter **v1**
     while the successive path has used v2 from the start -- so the two
     paths described two different stations to one model, and v1 has no
     `WEATHER_SITE_TABLE`, so standard mode could not export at all.
     No test caught it because every DSSAT test and every run used the
     successive path.
  4. *In the import.* `ListCultOption` needs `CG` (the crop) and `DSCROP`
     (the model family), and is keyed per cultivar and not per crop --
     keyed on the crop, the four hybrids of `BRPI0202` collapsed into one.
     `MODEL_FAMILY` maps a crop to its DSSAT plant model, from `SMODEL`
     when the file declares one, and refuses a crop in neither rather
     than guess: the wrong family is the wrong plant model.

  Also found: `Soil` must carry the depth-weighted profile values, since
  the export reads `Soil.bd` and `Soil.cf` directly; `RunoffTypes` needs
  a row per curve number, because `SLRO` *is* the curve number while
  `MasterInput` keeps a lookup; and the export's initial-conditions
  writer reads `InitialConditions.*` joined to `SoilLayers`, so it never
  looks at `InitialConditionsLayers` -- the profile row has to carry the
  mean or the export has nothing to write.

- [x] A fifth defect, and the largest so far: **`XCRD`, `YCRD` and `ELEV`
  came from the ModelsDictionary for every simulation ever generated** --
  longitude 1.0, latitude 0.0, elevation 0.0 -- because
  `writeBlockField` had no connection and the coordinates live in
  `Coordinates`. An experiment at Piracicaba came out on the equator at
  longitude 1, and DSSAT reports those three in `Summary.OUT`. The round
  trip is exactly what showed it: `LONG -47.250` against `1.000000`.

  `field_position` reads the point of the simulation and
  `measured_position` falls back to the dictionary per value, so a point
  with no altitude keeps the default rather than writing a None into a
  fixed-width field. Verified: the fixture's four crop-seasons give
  0.019, 0.269, 0.018 and 0.043 before and after, because DSSAT takes the
  latitude it grows a crop by from the weather station and not from the
  field -- so this changes what is *reported*, not what is simulated.
  Differences on `BRPI0202` went from 330 to 306.

- [x] Two more defects, and the water balance now agrees to a millimetre.
  Differences on `BRPI0202` went 330 → 306 → 299 → **259**.

  **The export never read `InitialConditionsLayers`.**
  `writeBlockInitialConditionData` selected `InitialConditions` alone and
  applied its one water content to every soil layer, so a profile wet at
  the top and drier below came out uniform -- 0.254, 0.264, 0.256 where
  the experiment said 0.25, 0.25, 0.26. `initial_condition_layers` and
  `initial_at` now read the per-layer rows and match them to the soil
  **by depth**, because the two are layered separately and need not line
  up. A database with no such rows behaves exactly as before.

  **The import started the simulation at sowing.** `BRPI0202` starts on
  day 60 and sows on 72, and taking the sowing date as the start lost
  twelve days of soil water: 26 mm of soil evaporation over the season
  (`ESCM` 123 against 97). The start is **`ICDAT`, the date of the
  initial conditions**, because that is the day the soil state is known
  and a simulation cannot begin before it; `SDATE` of the simulation
  controls is the fallback and the sowing date the last resort. The three
  are often the same day -- `BRPI0202` has `ICDAT` and `SDATE` both at
  02060 -- but they mean different things. `SimUnitList` also gets a real
  end now -- sowing plus `DHarvest`, rolled into the following year when
  the season runs past December -- instead of day 365.

  After both: `ESCM` agrees, `ETCM` is 306 against 305 and `EPCP` 183.0
  against 182.5. The soil itself already round-tripped exactly, value for
  value, which the comparison is what showed.

- [x] A sixth defect in the export, in the OUTPUTS block: **four of the
  thirteen switches read another switch's Champ.** `WAOUT` read `IDETG`,
  and `VBOSE`, `CHOUT` and `OPOUT` read `IDETG` or `IDETC`. It went
  unnoticed because the value was computed and then thrown away -- the
  seven daily switches are written from the `--daily-output` flag and
  `VBOSE` was hard-coded `N`, with `#format(Dv.strip())` left in the
  source as the trace of the intent. So an override of `IDETC` did
  nothing and one of `IDETG` would have moved four columns at once. Each
  switch now reads its own Champ, an explicit override takes effect, and
  the flag still decides by default -- so no existing run changes, and
  the fixture's four crop-seasons give 0.019, 0.269, 0.018, 0.043 as
  ever.

- [x] The `OUTPUTS` differences are **ignored on purpose**, by decision.
  `CO2EM 113.6 -> 0.0` is the visible one: the experiment asks for
  `CAOUT = Y`, the regenerated file writes `N`, and DSSAT then reports 0
  instead of computing it. It is a difference in what the run was asked
  to *report*, not in what it simulated.

  It cannot be expressed as an override either, and the reason is worth
  recording: `CAOUT = Y` **is** the dictionary's resolved default for
  `IDETC`, so the delta rule writes no row -- while the writer's fallback
  is the `--daily-output` flag and not the default. Closing that would
  mean either making every run write `PlantGro.OUT` and its siblings, or
  changing what the dictionary's defaults mean. Neither is worth it for a
  reporting switch, so the divergence stays, documented here rather than
  forgotten.

  When reading a round trip, treat a variable that came back exactly
  `0.0` as a candidate for this and check the switch before chasing the
  number.

- [ ] STICS v9 and APSIM still read only the profile row of
  `InitialConditions`, never `InitialConditionsLayers`. **STICS v11
  reads it and makes it mandatory** when `InitialConditions.option`
  exists, and DSSAT does now too, so those two are the remaining gap --
  a layered initial state is silently flattened for them, which is the
  same defect the round trip found in DSSAT.

- [x] **`agriscale roundtrip` chains the five stages.** Run the original,
  import, regenerate, run again, compare -- `0` when every output
  variable agrees, `1` when one does not or a step failed, `2` on bad
  options, so it can be run over a corpus and the failures counted. On
  `BRPI0202`: 8 runs each side, 259 differences.

  The database given is **copied** under `--out` and never changed, so a
  round trip is repeatable and needs no `--replace`. And the options of
  the inner run are parsed by `agriscale run`'s own parser rather than
  assembled by hand -- built by hand, `--threads` and `--parts` came
  through as `None` and the run died multiplying them.

- [x] `EDATE` is stored as the `IEMRG` override instead of being declared
  absent. The import listed it among the not-applicable columns, but
  `BRPI0202` declares `02078`, so a value the file carried was being
  dropped while the coverage report said the file said nothing -- the one
  state the four are meant to make impossible.

  What it does in DSSAT, since the question came up. CERES-Maize reads
  `YREMRG` from the temporary input file and then **resets it to -99** in
  its seasonal initialisation (`MZ_PHENOL.for:345`), so by itself it
  forces nothing: emergence is simulated from thermal time and sowing
  depth. It acts in two other places. With `START = E` in the simulation
  controls -- `ISIMI` -- `ipexp.for:662` starts the simulation at the
  emergence date *and* takes it as the planting date. And with
  `IPLTI = R`, `ipexp.for:993` accepts it in place of a missing `YRPLT`.
  In `MZ_OPHARV.for:382` an emergence date is read as an **observation**,
  from the A file and not the X file, for the simulated-against-observed
  comparison.

  So on `BRPI0202`, which has `START = S`, storing it changes no result --
  and on an experiment with `START = E` it changes the simulation window
  and the planting date both.

- [x] The five `AUTOMATIC MANAGEMENT` tables are overridable and mapped.
  They were read from the ModelsDictionary alone, so an imported
  experiment's planting window and irrigation thresholds were silently
  replaced by defaults and no override could reach them --
  `PFRST/PLAST 02072/02072` came out `02161/02175`, and `IMDEP`,
  `IMETH`, `IREFF` were the dictionary's.

  `OVERRIDABLE_TABLES` now has eleven entries, the 33 Champs of the five
  writers go through `dictionary_or_override`, and `CONTROL_CHAMPS` maps
  the 25 file columns to them. The column and the Champ differ for nearly
  every one -- `PFRST` is `PWDINF`, `ITHRL` is `THETAC`, `NAMNT` is
  `SOILNX` -- which is the Champ rule at its most literal.

  Inert on `BRPI0202`, which plants, irrigates and fertilises on reported
  dates, so the difference count stays at 259; decisive for an experiment
  that uses automatic planting or harvest. The coverage moved from 99
  mapped and 92 dropped to **129 mapped and 67 dropped**, and the
  overrides from 153 to 193.

  Two things found on the way. `PWDINF` and `PWDINL` inlined their
  dictionary read into the call -- `planting_window_date(rw["dv"]...)` --
  so they slipped past the routing and kept the default; they are the
  reason the planting window was still wrong after the first pass.
  And `HLAST` is deliberately not mapped: the writer takes the last
  harvest day from the simulation's own end, so the Champ `HLATE` it
  would name is dead code and an override of it would be inert.

  A test had to change with this, in the healthy direction:
  `test_a_row_for_a_table_no_writer_honours_is_simply_not_loaded` used
  `dssat_x_automatic_planting` as its example of a table nobody honours.
  It now uses `dssat_x_field`, where `FLDT` still cannot be overridden.

- [x] **Stage 2 exists**: `Importer/DssatImporter/applicability.py`, with
  `NotImportable`, one named rule per refusal, and a `survey()` that
  reports a corpus by reason. Called from `import_command` before the
  soil or the weather is read and long before anything is written, so a
  refusal is never a half-written database. Over the 300 X files:
  **269 importable**, 14 refused for an environment modification, 12 for
  a crop whose plant model nothing knows, 5 for a chemical application.

  `MODEL_FAMILY` went from 31 crops to 44, **derived from the file names
  in DSSAT 4.8.5's own `Data/Genotype`** -- `LTGRO048.CUL` says lentil is
  a CROPGRO crop -- which took the unknown-crop refusals from 78 to 12.
  The remaining twelve are crops DSSAT ships no genotype for either.

- [x] **A rotation imports.** A `.SQX` repeats the treatment number and
  numbers the components of the rotation in `R`; keyed on `N`, the nine
  components of `MSKB8901` became one and the rotation vanished -- the
  same defect as `*FERTILIZERS`, with more at stake. `Treatment` now has
  `treatment_number` and `season`, `Experiment.rotations()` groups them,
  and the mapping writes **one** `idMangt` with a `CropManagement` row
  per `SeasonOrder` and **one** `SimUnitList` spanning the rotation --
  which is the shape the successive converter reads and what the
  fixture's `ROT_MAIZE_PEANUT_3Y` looks like. An ordinary X file is a
  rotation of one season, so nothing downstream needs two code paths.

  `MSKB8901` gives nine seasons with `SeasonYearOffset` 0,0,1,1,2,2,3,3,4
  and ten tillage passes, and the generated `.SQX` carries all nine
  components with their own cultivars, plantings and tillage.

  **`SeasonYearOffset` counts from the simulation's start year**, not
  from the first season's sowing: the export reconstructs each sowing as
  `StartYear + SeasonYearOffset`, so a simulation that starts in 1991 and
  first sows in 1992 gives its first season an offset of 1. The first
  version counted from the first sowing, which is the same answer on
  `MSKB8901` -- it starts in the year it first sows -- and wrong for any
  experiment whose simulation opens before its first crop. The start year
  is settled from the first component's `ICDAT` before any season is
  written, in the same order `simulation_start` uses, because the two
  have to agree.

  **Five findings on the way, four of them defects.**

  1. *A fallow season is a season.* It was refused for a while and should
     not have been: DSSAT writes it as a component with a cultivar line
     of its own (`FA IB0001 FALLOW`) and a planting record, and **all
     eleven sequence experiments use them** -- refusing fallow would have
     refused every rotation in the corpus. What it lacks is genotype
     files, which is the export's business:
     `dssatcultivarconverter` now returns early for `FA`, since DSSAT
     ships none and forces the CROPGRO module for it
     (`IPSIM.for:710`).
  2. *An operation's offset is a difference of **dates**, not of days of
     year.* `MSKB8901` tills on 91115 in a season sown 90291 -- 189 days
     later, while the days of year differ by -176. Taken as days of year
     the export rebuilt April 1990, and the successive converter refused
     the season by name: "Season 4 first operation on 1990-04-25 is not
     after the preceding season operation on 1990-05-29". `days_between`
     replaces the subtraction in all three operation families. Invisible
     on `BRPI0202`, where every operation is in its sowing year.
  3. *`writeBlockResidues` was called without a guard*, unlike the
     fertiliser block above it. A management with no organic
     fertilisation carries the placeholder code `"0"`, and the query then
     joined the placeholder `OrganicFOperations` row whose amounts are
     NULL -- so the block crashed formatting a `None`. It held only as
     long as the placeholder's `TypeResidues` matched nothing in
     `ListResidues`, which a rotation with real tillage operations broke.
  4. *My own field extension broke `@N R`.* The repair that reads
     `ID_SOIL` whole also swallowed `R` when it reaches 10, because
     ``@N`` and ``R`` are back-to-back one-character fields -- 48 rows of
     the corpus read as a treatment of their own (`N = 110` for
     `N = 1, R = 10`). The extension now needs three characters of blank
     header to be allowed, which `ID_SOIL    FLNAME` has and `@N R` does
     not.
  5. *Tillage was unmapped.* The coverage rule caught it on the first
     sequence import: `SoilTillPolicy` and `SoilTillageOperations` are
     written now, with `TIMPL` and `TDEP` as operation overrides.

- [x] **Ten of the eleven sequence experiments import**, including
  `MSKB8902` with its 56 seasons. The eleventh, `EBAF1101`, names a
  weather station the corpus has no file for and is refused by name.

  Five more findings to get there.

  1. **A season with no sowing date.** 23 of the 58 fallow seasons
     declare no planting level at all, so `DHarvest` -- days from sowing
     -- has nothing to count from. All 23 declare their own `HDATE`, so
     that is what it carries, as a day of year, and the export reads it
     that way **when `sowingdate` is null**. The discriminator is the
     missing sowing and not the crop: a dated fallow, which the other 35
     are, goes through the ordinary path.

     The alternative considered was to derive the undated fallow's sowing
     from the previous season's harvest, which would keep one meaning for
     `DHarvest` everywhere. The corpus defeats it: only 16 of the 23
     follow a season with a declared harvest date, and the other 7 follow
     one harvested at maturity (`HARVS = M`), whose date the simulation
     decides and nothing can know at import time.
  2. **A four-digit year.** DSSAT 4.8 reads `yyyyddd` as well as `yyddd`
     -- `Y4K_DOY` in `ipexp.for` -- and `UFGA7804.SQX` writes `2021001`.
  3. **A policy and its operations are keyed per season.** Two seasons of
     a rotation may point at the same irrigation level, and the dates are
     stored relative to each one's own sowing, so the same DSSAT
     application becomes two different offsets: `UFGA7804` collided on
     `..._MI1_1`. The id now carries the season, `..._MI1S1_1`.
  4. **`ListCultOption.PRCROP` was season-dependent** and the row is not:
     two seasons sharing a cultivar level produced the same option row
     with different values. It carries the crop itself now, as the fixture
     does, and the season's real previous crop travels as the `PRCROP`
     override of the initial conditions, keyed by `idIni`, which is where
     the export reads it.
  5. **`*SOIL ANALYSIS` is mapped**, which the coverage rule demanded on
     the first `QUKY1101`: `SADM`, `SAOC`, `SANI`, `SAPHW` and `SAPHB`
     become **soil** overrides at the layer the depth falls in -- a
     measured bulk density belongs to a profile at a depth, which is what
     `NumLayer` is for. `SAPX`, `SAKE` and `SASC` have no Champ in
     `dssat_soil_data` and are declared dropped with that reason.

  Also fixed on the way: `harvest_days` corrected by 365 days where 1992
  is a leap year, so a season sown 92301 and harvested 93126 came out a
  day early; and `*HARVEST DETAILS` is now overridable, so `HPC` -- the
  share of the product taken off, which changes what the soil keeps --
  stops being the dictionary's for every simulation.

- [x] **The year of a season is walked, not read from its own date.** A
  date can carry a stale year: `UFGA7804` reuses planting level 1 for its
  first and fifth seasons, so the fifth carries `78120` while it happens
  in 1979. Read from the digits, two seasons a year apart came out with
  the same `SeasonYearOffset` and the export put them in the same year.

  Each season's reference day is its sowing, or its harvest when it has
  none, and the year is the first in which that day falls after the
  season before -- starting from the simulation's own start day, so a
  simulation opening on day 330 of 1988 and first sowing on day 124 sows
  in 1989. On `UFGA7804` that gives 0,0,0,1,1,2 (bean, fallow, bean in
  1978; fallow, soybean in 1979; fallow in 1980) and `MSKB8901` keeps
  0,0,1,1,2,2,3,3,4.

  **DSSAT does the same thing**, which is worth recording because it was
  asked and then confirmed in the source: `MgmtOps.for:127-144` recomputes
  `YRDIF` per run as `YRS - YRO`, re-years the declared date to the run's
  own year and bumps it by one if it still falls before the run's start.
  So a single planting level reused across four seasons of weather does
  give 78120, 79120, 80120, 81120 -- the day of year is kept and the year
  is the run's.

- [x] **The soil state must be known before the simulation begins**, and
  an experiment where it is not is refused by name. Measured over the
  corpus: 208 experiments have `ICDAT = SDATE`, 16 measure the soil
  *before* the run starts -- normal practice, one of them 49 years
  earlier with a generic profile -- and **42 measure it after**, which is
  the contradiction. `UFGA7804` starts on 78110, sows on 78120 and
  samples its soil on 78166.

  The accepted cases take `SDATE` as the start, which is also what DSSAT
  does when `START = S` (`ipexp.for:654`). Preferring `ICDAT`
  unconditionally -- an earlier reading of the rule -- put `UFGA7804`'s
  whole rotation a year out, and would have placed a 1929 generic profile
  at the start of a modern run. The refusal is deliberate rather than
  reconciling: a start for the window and another for the soil would be
  two notions of a start carried through the whole import.

  The survey now reads: **238 importable**, 42 for this reason, 9 for an
  environment modification, 7 for an unknown crop, 4 for a chemical
  application.

- [ ] `dssatxconverter.py` defines `writeBlockEnvironment` **twice**,
  at lines 1202 and 1271, the second shadowing the first. Harmless today
  and a trap: a fix applied to the first has no effect, which cost a pass
  of confusion while routing the harvest Champs.

- [x] **A rotation runs.** DSSAT stopped with a floating-point exception
  and an empty `ERROR.OUT`; run by hand it gave a traceback at
  `LMATCH.for:65` via `IPSOIL_Inp.for:585`. The generated `XX.SOL` had
  `SLCF` written as the characters `nan` on every layer, because
  `MSKB890001` gives no coarse-fragment content and
  `dssatsoilconverter._number()` turned a SQLite NULL into `float("nan")`
  "as when soils were read with pandas". `LMATCH` tests for `-99`
  explicitly (`ABS(VI(K) + 99.) < 0.001`) and has no notion of a NaN, so
  it carried one into the layer interpolation and divided by it.
  `_number()` now writes `NOT_MEASURED = -99.0`, the marker every reader
  of a `.SOL` understands. This is the third instance of the same defect
  -- a NULL reaching a fixed-width numeric field as `nan` -- after the
  weather writer and `writeBlockFertilizer`. `MSKB8901` now produces its
  nine crop-seasons (five crops, four fallows at zero), and the fixture's
  own successive run is unchanged at 0.019, 0.269, 0.018, 0.043.

- [x] **The profile `*` line declared a depth of zero.** The writer
  emitted `*XXMSKB0101` and nothing else, while `IPSOIL_Inp.for:626`
  reads that line with `1X,A10,2X,A11,1X,A5,1X,F5.0,1X,A50`: the four
  fields after the pedon code were blank, so `SLDP` read as 0 and
  `SLDESC` as empty. DSSAT echoes `SLDP` in its output and `SOILDYN`
  reads it back, and a generated file could not be read again by our own
  importer. `profile_header()` now writes the texture class from
  `Soil.SoilTextureType`, the depth from `Soil.SoilTotalDepth` and the
  source soil's `IdSoil` as `SLDESC`; `SLSOUR` is `-99`, since
  MasterInput keeps no data source. The fields land in exactly the spans
  `solfile.PROFILE_COLUMNS` reads, which a test pins.

- [x] **A day measured twice is refused by line.** Importing `MSKB8901`
  from a Windows DSSAT 4.8 tree stopped with `RAclimateD ('MSKB',
  '2007-09-10') is produced twice ... identity.py must give distinct ids`
  -- a message that blamed our own code for a defect in the
  distribution's data: `MSKB0701.WTH` writes `07253` four times, a cross
  of two TMAX and two TMIN candidates, and `07325` likewise, with
  `MSKB0901.WTH` and `MSKB1501.WTH` doing the same. `read_station` now
  decides it, where both lines are known: a repeat the two records
  **agree** about is dropped (nothing is lost, and left in it would hit
  the same `(idPoint, w_date)` guard), and a repeat they **disagree**
  about is refused with both `file:line` and both sets of values.

  Keeping the first value silently was the first thing tried and was
  wrong: the corpus has 9 488 repeated days, **8 622 of them with
  different values**, mostly a multi-year file and a per-year file of one
  station disagreeing about a year they both cover (`UFJA0219.WTH`
  against `UFJA0301.WTH` and its successors). Choosing between them is a
  judgement about the data, and DSSAT gives no rule to copy -- it reads
  one file per simulation, never a station's files concatenated, and
  within a file `IPWTH_alt.for:1120` rejects only a date that goes
  *backwards*. 10 of the 212 corpus stations are refused for this, all of
  which failed to import before as well; the corpus now reads 552 779
  days rather than 582 783, the difference being the repeats.

- [ ] `MODEL_FAMILY` is a static table and DSSAT resolves the same thing
  through `DSSATPRO` at run time (`IPSIM.for:703`, `MODEL_NAME`), so a
  crop added to DSSAT needs a line here. Reading the genotype directory
  instead would not drift -- the family is in the file names -- and would
  also let applicability refuse a cultivar whose genotype is absent,
  which is still the clearest gap: the import accepts it and DSSAT dies
  at run time on a genotype it cannot find.

- [x] **A date written as days after planting is read as one.** When a
  management switch of `*SIMULATION CONTROLS` reads `D`, DSSAT writes the
  operation's date as a count of days after planting and does not treat
  it as a date at all: `IPMAN.for:120` skips `Y4K_DOY` for `IIRRI == 'D'`,
  `Fert_Place.for:256` skips the rotation year shift for `IFERI == 'D'`,
  and `OM_Place.for:396` compares the number against `DAP`, with `0` the
  planting day. MasterInput already stores `DIrrigation`, `Dferti` and
  `DHarvest` as days from sowing, so for `D` the conversion is the
  identity and only `R` needs arithmetic -- which `cv.day_offset()` now
  decides, per treatment, since the switches are per SM level.

  What it was doing instead: `days_between` returns `None` for a field it
  cannot read as a date, so `'0'` and `'30'` became no date at all. The
  irrigation then hit the NOT NULL on `DIrrigation` and raised a bare
  `sqlite3.IntegrityError` out of the import; the fertiliser, nullable,
  lost its date in silence; and `harvest_days` fell back on
  `DEFAULT_HARVEST_DAYS`, so `TRKO1501` was harvested at 200 days rather
  than the 136 its file gives -- 64 days early. The coverage rule had
  been catching that last one all along, but reported it as
  "*HARVEST DETAILS* read columns it never declared", because the
  fallback returned before `self.mapped("HDATE")`.

  17 of the 300 X files carry a `D`: 5 move from refused to importable
  (`TRKO1501`, `TRKO1601`, `UHKL1601`, `UHKL1701`, `UHKL1801`), and 12
  were mapping with a lost or NULL date and now carry the right offset.
  **The TODO this replaces claimed 141 files and was wrong**: `PLANT`
  never takes `D` -- `IPLTI` has no such branch and the corpus writes only
  `A` or `R` for it -- and relative dates were not among the mapping
  failures at all.

- [x] **The residues are mapped.** `*RESIDUES AND ORGANIC FERTILIZER` was
  parsed -- `ResidueLevel` declares all ten columns, one ruler over the
  113 files that have the section -- and then never used, so none of its
  columns reached a coverage state and `build()` refused the import.
  That was **32 of the corpus's failures**, reported as "read columns it
  never declared", which named the symptom and not the cause.

  The mapping is the inverse of `writeBlockResidues`, which is what
  settles each conversion: `RDATE` → `Dferti` through `cv.day_offset`
  (the `RESID` switch takes `D` as well), `RAMT` → `Qmanure`, `RESN` and
  `RESP` → `NFerti`/`PFerti` **as fractions**, since the export writes
  `100 * NFerti`, and `RDEP` → `In_OnManure`, where 0 is on the surface.
  `RESK`, `RINP`, `RMET` and the depth itself (Champ `DEPRES`) are
  operation overrides, which is where the export already reads them.
  `RINP` of 100 stores nothing, because 100 is its
  `defaultValueOtherSource` -- the delta rule.

  `RCOD` becomes a `ListResidues` row, as `RunoffTypes` and
  `ListCultivars` already do, keyed by the material **and** the
  placement (`RE001_in`): MasterInput separates the two, and the
  fixture's own rows pair `RE001` on the surface with `RE001` ploughed
  in. The Celsius and STICS columns stay empty -- DSSAT says what its own
  code is and nothing about theirs, and a guess would enter a table their
  converters read as fact. `CNferti` stays null for the same reason: a
  DSSAT X file gives a nitrogen percentage and no carbon one.

  Two export defects came out with it. `DEPRES` was chosen by
  `In_OnManure == 0` while the column holds the strings `'in'` and
  `'on'`, so the test was never true and a surface application was given
  a tillage pass's depth; and `100 * PFerti` raised a `TypeError` on a
  concentration never measured, which `RESP` is in most of the corpus.
  Both are fixed, and the fixture's successive run is unchanged at 0.019,
  0.269, 0.018, 0.043.

  The corpus now maps **201 of 238** applicable experiments, up from 171.
  The 37 that do not are, in order: 16 whose station measures a day twice
  with different values, 12 producing `InitialConditions` twice, 2 a soil
  parameter twice with different values, 2 naming a soil profile no
  `.SOL` holds, 1 naming a station with no file.

- [x] **One `WSTA` is one weather record.** `station_files` took the
  first four characters of the field and returned every `.WTH` beginning
  with them, which merged records DSSAT keeps apart: the 22 `UFJA*` files
  became one station, and the nineteen years of `UFJA0219.WTH` then
  contradicted the per-year files covering the same years. 8 618 days of
  the corpus collided that way, and the duplicate-day guard refused 10
  stations for a disagreement the experiments never had.

  DSSAT's rule turns on the **eighth character** of the field
  (`ipexp.for:697`), not on how long the name looks. Blank gives
  `FORMAT (A4,I2.2,A6)` -- `<code><yy>01.WTH`, one file per year -- and
  anything else gives `FORMAT (3A4)`, the eight-character name exactly.
  Only positions 5-6 are ever rewritten for another year
  (`IPWTH_alt.for:260`), so from `IUAM9702` the sibling years are
  `IUAM<yy>02` and never `IUAM9701`, which is a different record of the
  same years. And the rewriting happens only when the named file holds a
  **single** calendar year (`NYEAR == 1`, line 257), which is content and
  not name: `UFJA1701.WTH` holds 2017 and is extended to its 21 sibling
  years, `UFJA0219.WTH` holds nineteen and is read alone. A name that
  resolves to nothing falls back on `<code>.WTH` (`ipexp.for:760`).

  The corpus now maps **213 of 238** applicable experiments, up from 201.
  Of the 230 `WSTA` values its X files ask for, 27 are refused: 24 name a
  file the corpus does not ship (14 of them TRKO variants, and DSSAT
  stops on those too -- there is no `TRKO.WTH` for its fallback either),
  and **3** measure a day twice and disagree, which is a defect of the
  files themselves. `BUCH9801` writes 1998-091 as all `-99` and then as
  real values; `IUAF9701` and `TUPA2001` each give two readings of one
  day.

  **No effect on the export.** The weather file name is
  `f"{management}{yy}01.WTH"` and the X file's `WSTA` is
  `idMangt[0:4].upper()` -- both from the management, never from the
  point. `idPoint` only looks rows up in `RAclimateD` and `Coordinates`,
  and `codeSWstation` is written by the import and read by no converter.
  The export always writes one file per year even where the original was
  multi-year, and since its `WSTA` is four characters DSSAT rebuilds
  `<WSTA><yy>01.WTH` per year to match. The only visible change is the
  USM directory name, because `idsim` begins with `idPoint`; a
  spatialised run is untouched, its `idPoint` being a coordinate pair.

- [x] **A level is named by what it converts to.** Several treatments
  point at one level, and some conversions need the treatment's context:
  an initial water content is a percentage of available water, which
  needs the soil's `SLLL` and `SDUL`, and an operation's date is an
  offset from the season's sowing. So one level can become more than one
  set of values, and keyed on the level alone the second set collided --
  `ChangeSetBuilder` refusing a duplicate identity and blaming
  `identity.py`. 12 experiments failed on `InitialConditions` and 6 on
  `OrganicFOperations`.

  What decides is **the values the level converts to**, not which
  treatment pointed at it. `_Mapper.named()` keeps, per base id, the
  distinct conversions seen so far: the first keeps the plain name and a
  `v2`, `v3` suffix appears only where the values really differ, so the
  count of entities is the count of distinct conversions. In `GLOB1632.LTX`,
  34 of 36 treatments point at `IC 1` and 2 at `IC 2`, their 9 fields
  name 8 distinct profiles, and the pairs that occur are 8 of `IC 1`
  and 1 of `IC 2`: 9 sets, each with its own water contents, since those
  are percentages of the profile's available water. Its `IC 3` is
  defined and referenced by nothing, so it becomes no set.  `BRPI0202`
  still gets its 2 sets, unchanged. Putting the soil in every key instead --
  which was tried first -- would have created a set per soil whether or
  not the values differed.

  Policies are named the same way, from the offsets their dates convert
  to (`_offsets`), and an operation's id is built from its policy's
  (`identity.operation_in`) so it follows the variant. Two treatments
  with the same level **and** the same sowing still share one policy,
  which is the common case: `EBPL8501.MZX` needed two only because
  residue level `MR 1` serves a maize sown 84361 and a fallow sown not at
  all.

  The corpus maps **225 of 238** applicable experiments, up from 213. The
  13 left are all defects of the data or files the corpus does not ship:
  4 name a soil profile no `.SOL` holds, 3 measure a weather day twice
  and disagree, 2 name a weather file that is absent, 1 gives `sloc`
  twice for one layer with different values (`GHWA040001`), and 3 others.

- [x] **`writeBlockResidues` no longer joins tillage into its spine.**
  The query began `SoilTillageOperations INNER JOIN CropManagement`,
  because the dictionary's rule for `DEPRES` reads the depth from a
  tillage pass, and that did two wrong things at once. It made a tillage
  policy *required*, so the 304 treatments of the corpus that apply
  residues without tilling would have exported no residues at all; and
  because the table holds one row per pass it **multiplied** the
  applications -- two passes turned two applications into four lines,
  each written twice with a different depth, so DSSAT would have
  incorporated the organic matter twice. The fixture hid both by having
  exactly one placeholder pass.

  The spine is now `SimUnitList` to `CropManagement` to
  `OrganicFOperations`, with the depth fallback as a correlated
  subquery: it cannot multiply and yields NULL instead of dropping the
  row. Which pass "DepthResLow of STNumber" means is ambiguous, so it
  takes the first; the dependable route is the `DEPRES` operation
  override, which the import always writes and which wins over it.
  `ListResidues` is a `LEFT JOIN`, so an application whose
  `TypeResidues` has no reference row is written with a blank `RCOD`
  rather than vanishing. The fixture's successive run is unchanged at
  0.019, 0.269, 0.018, 0.043, and `UFGA8401.CPX` still round-trips its
  residue line.

- [x] **A rotation whose seasons overlap is declined by name.** A season
  owns the operations that precede its own sowing, which is why the
  successive converter closes a season the day before the next season's
  first operation and not the day before its sowing -- the fixture's
  rotation irrigates ten days before the peanut goes in and that
  irrigation belongs to the peanut. STICS v11 states the same rule, and
  that the two agree is the invariant the whole comparison between models
  rests on: the same database must describe the same calendar to both.

  That leaves no boundary for a season whose first operation falls before
  the previous season is harvested, since it would have to begin before
  the one before it ends. `CHWC0012.SQX` sows its wheat 11304 and
  prepares its seedbed 11298, before the cotton of the season before is
  taken off on 11300. The field operation is ordinary -- a seedbed is
  prepared while the previous crop still stands -- and the layout as a
  DSSAT sequence is not.

  `reject_an_operation_before_the_previous_season_ends` refuses it at
  stage 2, before anything is written, naming both seasons and both
  dates. Five experiments of the corpus fall to it (`CHWC0012`,
  `CHWC0014`, `QUKY1101` to `QUKY1103`); a sixth, `UFGA7804`, does the
  same and was already refused for its start date. `MSKB8901` and
  `MSKB8902` stay importable, their tillage reaching 13 and 3 days back
  without ever passing a harvest. 233 of the 300 X files are importable,
  down from 238 -- and the 5 lost were importing into a database that
  could not run them.

  Tried first and withdrawn: delimiting a season by its **harvest**
  instead. `CHWC0012` then ran its 17 crop-seasons, and MSKB8901 and the
  fixture came out unchanged to the digit -- but seven tests fell with
  it, among them `test_successive_boundaries_ignore_dharvest` and
  `test_both_models_read_the_same_calendar`. Buying one experiment by
  breaking the cross-model calendar was the wrong trade.

- [ ] **No corpus experiment exercises the residue writer in a
  rotation**, and the reason is not the rule above. Of the 113 X files
  with a `*RESIDUES` section, only **45 have a treatment that points at
  it** -- the other 68 declare the section and no treatment uses it,
  `CHWC0012` among them, whose single application is literally named
  "Not applied". And **all 45 are single-season files**: not one is a
  rotation. So the per-season merge of `*RESIDUES` in
  `dssatsuccessiveconverter` is covered by unit tests and by no
  end-to-end run, and nothing in `dssat-csm-data` can change that. A
  rotation applying residues would have to be built by hand -- worth
  adding to the fixture, which is the only place it can live.

  Of those 45, **38 map** and 7 are declined, none of them for anything
  to do with residues: 3 modify the environment (`UFGA7604.PNX`,
  `AUCB7001.PTX`, `UFGA7902.SBX`), 3 begin before their initial
  conditions (`UFGA8702.PNX`, `BBPK1301.RYX`, `BYER1301.RYX`), and
  `SVTT1001.RYX` grows rye, for which DSSAT 4.8 ships no genotype files
  at all -- 56 `.CUL` files and none for `RY` -- and which declares no
  `SMODEL`. That refusal is right: the engine could not run it either.

  (A previous entry here claimed that joining `CropManagement` to
  `SimUnitList` on `idMangt` alone multiplies a rotation's operations by
  its number of seasons. **It does not.** The operations are joined on
  the *policy code*, which differs per season, so each of the nine
  `CropManagement` rows of `MSKB8901SQ_T1` contributes its own policy's
  applications and its own sowing date: the generated `.SQX` carries
  three fertiliser lines, at levels 1, 5 and 9, dated 89178, 91166 and
  93182 from each season's own sowing. The per-season scoping is in
  `dssatsuccessiveconverter`, which filters on `SeasonOrder` (line 421),
  generates one input per component and merges the sections with
  `level_for_rotation=True` -- for `*RESIDUES` exactly as for
  `*FERTILIZERS`.)

- [ ] The two stages still missing, and what each one blocks.
  **`applicability.py`** (stage 2): an experiment DSSAT can express and
  `MasterInput` cannot currently fails somewhere inside the mapping
  instead of being refused by name before anything is read -- a
  treatment whose crop has no cultivar, a station with no `@ INSI`
  header, `*CHEMICAL APPLICATIONS`, a sequence inside one X file.
  **`roundtrip.py`** (stage 5): run, import, export, run, compare at
  `1e-4`. Until it exists the import is not checked against anything,
  which is the whole reason the import was written.
- [x] Stream C is written: `solfile.py` and `wthfile.py`. **The whole
  corpus reads**: 3828 soil profiles over 36 137 layers from 42 `.SOL`
  files, and **582 783 daily weather rows over 212 stations** -- which is
  exactly the row count measured independently, so nothing is being
  quietly skipped.

  Both are keyed by the thing, not the file, because both are shared
  between experiments: `find_profile` looks a soil id up across the
  `.SOL` files, trying the file its first two letters name
  (`BRPI020001` is in `BR.SOL`) before the rest, and `read_station`
  reads every `WSTA*.WTH` of a directory into one series.

  Five more findings, on top of stream B's seven:

  1. **A `$` opens a weather title.** 99 of the 1049 weather files write
     `$WEATHER DATA :` instead of `*WEATHER DATA :`. A reader accepting
     only `*` found no section in them at all, so 26 stations came back
     with no header and 157 000 daily rows were missing. Worse, the first
     fix -- `line[:1] in OPENERS` -- made every **blank** line open a
     section, because `"" in "*$"` is true in Python; the whole X-file
     corpus broke on that in one step and the characterisation test
     caught it.
  2. **A value with a unit stuck to it.** `-99m` for a missing rainfall,
     `50.0N` for a latitude, `0.4r` for a dew point: about eleven
     thousand cells of the weather files. Trailing letters are stripped
     before converting, so `-99m` reads as absent -- but `WSW` is a wind
     direction and not a number.
  3. **A number is sometimes the *first* token.** The last column of a
     ruler runs to the end of the line, so a note lands in it:
     `' -99   Wind data from Ames 8 WSW'`, where the last numeric token
     is the `8` of a sentence. First token for the last column, last
     token everywhere else -- and both are justified by where the spill
     can be.
  4. **`SCS FAMILY`**, the one DSSAT column name holding a space, which a
     tokeniser splits in two so that `Typic Eutrudox` lands in neither.
  5. **A `Level` subclass must be a dataclass.** `COLUMNS` and `SECTION`
     are dataclass fields on `Level`, so a plain subclass assigning them
     gets a class attribute that `__init__` ignores -- every column then
     read as undeclared. The soil and weather levels are declared in
     `experiment.py` as proper frozen dataclasses, which is where they
     belonged anyway.

  330 cells of the 582 783 are malformed in the corpus itself -- three
  values jammed into one field with no separator, a sentence in the last
  column, an inline note -- and they are **recorded** on
  `WeatherSeries.problems` rather than raised or silently nulled: one bad
  cell must not lose twenty years of weather, and a silent loss is what
  this import exists to prevent. 26 stations carry no `@ INSI` header at
  all and are refused by name, since nothing says where they are.
- [x] Stream B is written: `sections.py` (a registry, one parser per
  section, so adding a section is an entry and not an edit to a shared
  branch) and `xfile.py` (text to `Experiment`). **All 300 X files of
  `dssat-csm-data` read, 1818 treatments**, and five files report a
  declared code that is not their own.

  Getting from "BRPI0202 reads" to "the corpus reads" took seven findings,
  each of which would otherwise have been a silently wrong number:

  1. **The DOS end-of-file byte.** 257 of the 300 files carry `0x1A`,
     which became a data line whose level number could not be parsed.
     `is_blank` treats it as plumbing.
  2. **Joined header names.** `CHT..CHNAME` is two columns, in 60 files.
     A token splits on a run of two or more dots -- and the *last* name
     of a token keeps the token's whole extent, because that is what the
     padding of `TNAME....................` is for.
  3. **Inline annotations.** Two files append `! 92% 90% 88% ...` to a
     soil-analysis ruler *and* to its data line, which read as eight more
     columns. A whitespace-delimited `!` starts a comment.
  4. **Left-aligned fields wider than their header.** `ID_SOIL` is seven
     characters of header over ten of value, in every file: the span
     stopped inside `BRPI020002`. A field that ends mid-value takes the
     whole run -- and the columns are walked with a cursor, because
     reading each independently then started `FLNAME` three characters
     early and gave `002 IRRIGATED EXPERIMENT`.
  5. **A number is the last token of its field.** A `TNAME` written
     without padding dots is narrower in the header than in the data, so
     the next column's span began inside the name and held
     `'Russet Burbank       1'`. Text keeps the whole field, since a name
     may be several words; a number is one token.
  6. **A ruler repeated per level.** `*INITIAL CONDITIONS` writes profile
     1, its layers, profile 2, its layers. Deciding head from tail by
     position put level 2's profile among level 1's layers and the level
     vanished -- `BRPI0202` has two and only one was found. It is decided
     by the ruler's columns instead.
  7. **Undeclared columns, which is the rule working.** The reader
     refuses a column no `Level` class declares, and the corpus named 24
     of them: the mowing block of a perennial (`HMFRQ`, `HMGDD`, `HMCUT`,
     `HMMOW`, `HRSPL`, `HMVS`, `AMVS`), the forecast block (`ENDAT`,
     `SDUR`, `FODAT`, `FSTRYR`, `FENDYR`, `FWFILE`, `FONAME`), `FMOPT`,
     `MODEL` as a variant of `SMODEL`, and `LONG` as the former spelling
     of `VBOSE`.

  `*SIMULATION CONTROLS` needed a parser of its own: its six sub-blocks
  are one level -- DSSAT numbers them together as `SM` -- and each
  block's ruler names the block in its second column, which is structure
  like the level number and not a value. `*GENERAL` needed one too: it is
  free-text blocks (`@PEOPLE`, `@ADDRESS`, `@SITE`, `@NOTES`) plus one
  ordinary ruler for the plot geometry.
- [x] Stream A of the import is written:
  `src/modfilegen/Importer/DssatImporter/fixed_format.py`, the module
  every parser depends on. `Ruler.from_header` parses an `@` line into
  columns and spans -- a column's field ends where its name ends and
  begins where the previous name ended, which works because DSSAT
  right-aligns the header over the same fields as the numbers, and
  `TNAME....................` says the width out loud with its padding
  dots. `Record` reads a data line against a ruler and hands out
  `Sourced` values that already know their file, line and column, so no
  value can reach the database without an origin. `sections()` yields the
  `*NAME` blocks, and `Section.blocks()` pairs each ruler with the lines
  that follow it -- a section may have several, as `*SOIL ANALYSIS` and
  `*FIELDS` do.

  **Validated against the real corpus, not only against excerpts.**
  Reading all 300 X files gives 27 944 data lines and 215 762 fields, and
  a span that swallowed two whitespace-separated tokens would be a
  misalignment. After the two findings below, none remain except two
  legitimate shapes: a free-text column holds spaces on purpose, and an
  `*ENVIRONMENT MODIFICATIONS` factor is a method letter plus its value.

  **Finding 1, a defect this would have had.** `!` in the first column
  comments a DSSAT line out, and the corpus has 514 such lines over 82 of
  the 300 files -- usually a commented-out *alternative* to the data
  beside them, the same soil analysis with different organic carbon.
  Reading one as data is worse than reading nothing, because the `!`
  shifts every field by one character and the values come out plausible
  and wrong. It showed up as 163 soil-analysis spans holding `'1    2'`.
  `is_comment()` now skips them, in `sections()` and in `blocks()`.

  **Finding 2, a limit rather than a defect.**
  `*ENVIRONMENT MODIFICATIONS` is the one section whose header does not
  describe its own fields: the factors are one-letter method plus value
  pairs and the names are not aligned over them, so the generic rule
  mis-splits the line. Asserted as it is rather than special-cased,
  because the section has no home in `MasterInput` and is parsed only to
  be refused by name. The test says so, so nobody spends a day on it.

  The section name needed care too: `*TREATMENTS` is followed by
  `-------------FACTOR LEVELS------------` in every file, and
  `*EXP.DETAILS:` by a title. A name's own words are separated by one
  space, so a colon or two spaces end it -- which gives exactly 16
  distinct section names over the 300 files, one per `Level` class of the
  IR plus the title.
- [x] The two contract files of the import are written, which is what
  unblocks the six parallel work streams:
  `src/modfilegen/Importer/provenance.py` (`Origin`, `Sourced[T]`,
  `Conversion`, `Coverage`, `Ledger`),
  `src/modfilegen/Importer/changeset.py` (`Row`, `OverrideRow`,
  `OverrideLevel`, `ChangeSet`, `ChangeSetBuilder`) and
  `src/modfilegen/Importer/DssatImporter/experiment.py` (`Level` and one
  class per X-file section, `Treatment`, `SoilProfile`, `WeatherSeries`,
  `Experiment`). `tests/test_importer_contracts.py` is their
  specification, 26 tests.

  Four decisions were made while writing them, and each is tested:

  * a `Level` declares its columns once in `COLUMNS` and refuses an
    undeclared one at construction *and* on access, so `PPEO` for `PPOE`
    fails loudly instead of resolving to nothing and letting the writer
    fall back to a dictionary default. A declared-but-absent column is a
    different error from an unknown one.
  * `WeatherDay` is **not** a mapping of `Sourced` values, only a `line`.
    The first reason written down was wrong -- a weather row is *not*
    copied unchanged: `WIND` is km/day against `RaClimateD.wind` in m/s,
    `DATE` is `yyddd` against a real date, and `DEWP` is derived from
    `Tdewmin`/`Tdewmax` on the way out. The real reason is that the
    provenance of a weather value is computable: every day of a series
    goes through the same rules in the same columns, with no level and no
    layout that varies, so `(file, line, column)` is the whole of it. The
    conversions are recorded once per series by `Ledger.record_bulk`,
    with the row count and the line range, instead of 582 783 times.
  * `ChangeSetBuilder.build()` runs the coverage check and refuses an
    import that read a column it never declared -- before anything is
    written.
  * `Row.differs_from` compares numbers as numbers, because SQLite will
    hand back `"0.13"` for a REAL column and a textual comparison would
    invent a difference in a shared soil.

  Also a real defect caught by its own test: `Experiment.level_for`'s
  error message called `points_at('N')`, and `N` is not a pointer, so the
  dangling-pointer diagnostic raised the wrong error.
- [x] `RAclimateD` holds `dewp`, `par` and `evap`
  (`migrations/20261128_add_raclimated_dewp_par_evap.sql`), which unblocks
  roughly half the corpus: over the 1049 weather files of
  `dssat-csm-data`, `DEWP` appears in 448, `PAR` in 413 and `EVAP` in 235,
  and none of them had anywhere to go. A regenerated `.WTH` missing one
  does not merely lose a column -- DSSAT computes the quantity internally
  instead of reading it, so the run changes.

  Each is defined as the quantity DSSAT's own column holds, so no
  conversion is needed in either direction. `Etppm` was not reused for
  `EVAP`: it is a reference evapotranspiration, which STICS and CELSIUS
  read, and not pan evaporation. Dew point now joins `Tdewmin`, `Tdewmax`
  and `vapeurp` as a fourth humidity representation, which is one more
  than anybody would design -- but the file holds a dew point and this
  schema stores what the file holds.

  **The columns exposed a live defect.** The writer already read these
  three names and already fell back when they were empty, so the branches
  were unreachable; making them reachable showed that the guards tested
  `is not None`, which a NaN passes. A column some days fill and others
  leave empty comes back from pandas as a float column whose empty cells
  are NaN, so every other day was written as `   nan` in a field DSSAT
  reads by position. This was **already reachable through `rhum` and
  `wind`**, which a partly measured series fills the same way.
  `measured()` now treats NaN as absent. The `dewp` guard had the mirror
  defect: a truthiness test, so 0.0 degC read as not measured and the
  writer substituted the Tdew mean -- a plausible number in place of the
  real one. Both have regression tests.

  Verified: a real DSSAT v4.8 successive run gives the same yields as
  before the migration, and no `nan` reaches any generated `.WTH`.
- [x] The fixture is checked against the migrations rather than trusted.
  `src/modfilegen/data_fixtures/masterinput/schema.sql` is written by
  hand, not by replaying `migrations/`, so the two can drift apart in
  silence and a converter would then be tested against a schema no real
  database has. `tests/test_weather_optional_columns.py` lists every
  migrated table and column with the migration that added it and asserts
  the fixture carries it; a new migration adds a line there. All of them
  were already present, which is the answer to "did we forget one".

  Its section 7 is the one to read before writing a mapping rule: some
  values do not cross unchanged, and **the inverse is derived from the
  export, not from the agronomy**. Every mapping rule names in its
  docstring the export function it inverts, and a contract test asserts
  the pair, so a change to a conversion in the export fails a test that
  names the rule which has to follow. The conversions that exist today are
  tabulated there with their class: direct, invertible, invertible with
  context, not invertible.

  Two consequences worth knowing before coding. The five fine-earth soil
  conversions (`SLLL`, `SDUL`, `SSAT`, `SLOC`, `SLNI` are all multiplied
  by `1 - cf/100`) need `SLCF` read first, and the dated operations need
  the sowing date, so the mapping is a small dependency order rather than
  a loop in file order. And a few conversions are not invertible at all --
  `resolve_ssat`'s `wfc * 1.01` fallback, the seven-class `DrainFAO`
  table, the `simple` soil written as two layers, the invented soil site
  code. That is a loss of representation and not of behaviour: the round
  trip still passes, because the comparison is on outputs, and the ledger
  records that the value was derived rather than measured.

  The comparison is `abs(a - b) <= 1e-4 * max(1.0, abs(a), abs(b))`:
  relative at 1e-4 with an absolute floor so a value near zero is compared
  on its own scale. Integer-valued variables -- dates, days of year,
  counts, flags -- are compared exactly, since `Harvest = 619` against 620
  is a different simulation. Both sides are read by the same reader from
  the engine's own output, so the printed precision quantises A and B
  identically, which is what makes 1e-4 attainable. A variable present on
  one side only, or a different number of rows, is a difference and never a
  tolerated one. The structure fits: simulations, managements, operations,
  soil, weather, cultivars. What does not, and changes results, is a second
  layer of detail -- row spacing and sowing depth, fertiliser material and
  depth, irrigation method per application, initial residue mass and its
  nitrogen, the previous crop, the root growth factor, the wind measurement
  height, harvest at maturity, and soil analysis when it has values.

  Those fields need no new columns: they are routed to the override tables,
  which exist for exactly this. `SoilParameterOverrides` keyed by
  `(IdSoil, Model, TargetTable, Parameter, NumLayer)` takes the soil's
  whole-profile and per-layer values, including the soil analysis that
  therefore stops being a gap; `CropManagementParameterOverrides` keyed by
  `(idMangt, SeasonOrder, PlantOrder, ...)` takes the planting details and
  the simulation controls; `PointParameterOverrides` keyed by `idPoint`
  takes the weather header, so `WNDHT` -- which is STICS's `zr`, the value
  we raised by hand in the fixture -- would come from the data. The initial
  conditions need an extension of their own table, keyed by `idIni`. The
  rule is to store a value only when it differs from the `ModelsDictionary`
  default, so the tables hold the delta between an experiment and the
  model's defaults, which keeps `MasterInput` model-neutral.

  So the order of work is: wire the export to the override tables first,
  then extend `InitialConditions` and the operation tables, then write the
  import, then compare output variables. An import writing overrides the
  export ignores would compare as a difference, and the difference would be
  ours.

  Two structural findings are in the document. A DSSAT treatment is a vector
  of pointers and its factorial design flattens into one `SimUnitList` row
  per treatment -- acceptable, and the reason to compare outputs rather than
  input files.

  And a per-operation value is reached the same way, because an operation
  has an identity: the strategy is named from `CropManagement` and the
  operation is that strategy plus its number -- `idIrrigation`, or
  `(IrrigationPolicyCode, IrrigationNumber)`, with the same shape on
  `InorganicFOperations`, `OrganicFOperations` and `SoilTillageOperations`.
  So `IROP` per irrigation and `FMCD`, `FACD`, `FDEP` per fertiliser
  application go in a fifth table, `OperationParameterOverrides`, keyed by
  `(idOperation, Model, TargetTable, Parameter)`. A column on the operation
  table would put a DSSAT material code in a model-neutral table, which is
  what the override tables exist to avoid.
- [x] The two remaining override levels exist, added together in
  `migrations/20261127_add_operation_and_initial_conditions_overrides.sql`:

  `OperationParameterOverrides (Model, TargetTable, Parameter, idOperation)`,
  where `idOperation` is the operation row's own key -- `idIrrigation`,
  `idFertInorg`, `idFertOrga`, `IdTillOp`. No foreign key: the reference is
  polymorphic, and `TargetTable` says which family the id is to be read
  against.

  `InitialConditionsParameterOverrides (Model, TargetTable, Parameter,
  idIni)` for the six fields of `*INITIAL CONDITIONS` that have no column --
  `PRCROP`, `IDAYIC`, `ICRES`, `ICREN`, `ICRIP`, `ICRID`, which the file
  writes as `PCR` and `ICDAT` and their own names. No `NumLayer`: the
  per-layer initial values are real columns already, in
  `InitialConditionsLayers`.

  Both levels are keyed by a single id, like the point level, so the three
  now share one loader -- `SINGLE_ID_LEVELS` and the `_single_id_*` methods
  in `parameter_resolver.py`. A database older than the migration resolves
  to the dictionary defaults instead of raising.

  Verified: the suite is 627 passed, and a real DSSAT v4.8 successive run on
  the migrated fixture gives results identical to the run before it, column
  by column. The selftest digests were regenerated with
  `modfilegen.selftest.write_reference`.
- [x] Both new levels are wired into the DSSAT export.
  `writeBlockIrrigationWaterData` reads `IRRCOD` per `idIrrigation`, so one
  watering of thirty can be sprinkled among flooded ones -- the value that
  made this level necessary. `writeBlockInitialCondition` reads every field
  of `dssat_x_initial_condition` per `idIni`, the six named in the migration
  included.

  Two notes. `PRCROP` and `IDAYIC` are **data** in this schema -- the
  previous crop comes from `ListCultOption`, the date from the simulation's
  own start -- so an override there wins over a real value, not over a
  default, which is what an imported experiment needs. And `IDAYIC` is
  stored as a number, so `dssat_yyddd` pads it: an override of 1001 must
  come out `01001` in a field DSSAT reads by position.

  `prefetch_operation_levels` derives both id sets with SQL from the
  managements of a chunk and runs **in the parent**, at both call sites
  (standard and successive). It returns immediately when the override
  tables are empty, and the writers ask `has_..._override` before
  resolving, so an unprefetched resolver falls back instead of raising.

  Verified on real DSSAT v4.8 successive runs: with no override rows the
  results are identical to before the wiring, column by column, and the
  timing is unchanged (0.62-0.63 s over three repeats each). With rows, the
  X file shows `PCR = WH`, `ICRES = 2500` and `IR002 IR004 IR002` on the
  three irrigations, and the yields move.
- [x] The two ModelsDictionary default columns are resolved in the right
  order everywhere: `defaultValueOtherSource` first, `Default_Value_Datamill`
  only when it is empty. Checked across the package -- all twenty query
  sites already wrote `IFNULL(defaultValueOtherSource,
  Default_Value_Datamill) AS dv`, and the resolver the equivalent
  `COALESCE`; nothing read either column on its own.

  What was missing was a test of the rule rather than of its callers, and a
  guard on what it rests upon: `IFNULL` falls back on SQL NULL alone, so an
  other-source cell holding `''` or the word `NULL` -- what a spreadsheet
  edit produces most easily -- would win over a real datamill default and
  lose it silently. Both shipped dictionaries hold only true NULLs (2639
  and 1659 of them, 430 and 416 real values), and
  `tests/test_dictionary_default_priority.py` now fails if that changes.
- [x] The other three operation families read the level too.
  `writeBlockFertilizer` reads `IFTYPE`, `FERCOD` and `DFERT` per
  `idFertInorg` -- the material, the placement and the depth of one
  application, which is `FMCD`, `FACD` and `FDEP` in the file.
  `writeBlockResidues` reads `LNRES`, `RESK`, `RINP`, `RMET` and `RENAME`
  per `idFertOrga`; `RCOD`, `RAMT`, `RESN`, `RESP` and `RDEP` stay data.
  `writeBlockTillageRotation` reads `LNTIL`, `TIMPL`, `TDEP` and `TNAME`
  per `IdTillOp`.

  `OPERATION_FAMILIES` now lists the four families with the id and the
  policy columns each one joins on, and `prefetch_operation_levels` loops
  over it, so adding a family is one tuple rather than another query.

  Verified on a real run: `SCN_fert_min` declares two applications and the
  second alone comes out `FE005` at 15 cm; the second of two residue
  applications alone is 50 % incorporated; the tillage depth follows
  `IdTillOp`. With the tables empty the results are identical and the
  timing unchanged (0.622-0.634 s, three repeats).

  Careful with a test here: the dictionary default for `TDEP` is already
  25, so an override of 25 proves nothing. The first version of that test
  passed while asserting the opposite of what it meant.
- [x] DSSAT's weather writer honours `PointParameterOverrides`. STICS v11's
  station writer had from the start, DSSAT's did not, so the same database
  described two different stations to the two models. `WNDHT` is why it
  matters: the height at which the weather was measured, STICS's `zr`, whose
  2.0 m dictionary default sits below a 2.5 m canopy -- the value raised by
  hand in the fixture. An override now wins over the `Coordinates` column
  and over the default, in that order, which is what the soil writers
  already do; `prefetch_point` runs in the parent, since a worker sees only
  the defaults. No override means no change, verified on a real run.
- [x] All five `SIMULATION CONTROLS` sub-blocks are overridable per
  crop-season, not the methods alone: `_general`, `_option`, `_method`,
  `_management` and `_outputs`. `simulation_overrides` now returns one entry
  per table so each writer asks for its own -- which matters because `LNSIM`
  numbers every sub-block, and a single flat mapping would let an override
  of one renumber the others.

  `_management` carries `HARVS`, so a season can ask to be harvested at
  maturity, the equivalent of STICS's `codrecolte = 1` and the last known
  obstacle for the peanut. Verified end to end: an `IHARI = M` override on
  season 2 produces two `SM` blocks, the second carrying `MA ... M`, and the
  peanut comes out `Harvest 619 = Mat 619` against `Harvest 716` without it,
  while seasons 1 and 3 are untouched. The `IIRRI` and `IFERI` switches,
  whose `TODO` comments asked whether they should come from the database,
  are reachable the same way.
- [x] `dssat_x_planting_detail` is overridable per crop-season, so the row
  spacing and the sowing depth come from the database when an import
  supplies them. The dictionary `Champ` names are `ROWSPC` and `SDEPHT`,
  which the file writes as `PLRS` and `PLDP` -- an override names the
  Champ. `PDATE` and `PPOP` stay data, read from `CropManagement`, and a
  test holds them steady while another field is overridden.

  Note the dictionary table is `dssat_x_planting_detail`, singular. The
  mapping document had it plural and the resolver raised a `KeyError` on
  the first run, which is how it was caught.

- [x] `PPOE` is the dictionary `Champ` `PLTPOP`, the population at
  emergence, and is overridable per crop-season; `PPOP` stays data, read
  from `CropManagement.sdens`, which is the population at seeding. Without
  an override `PPOE` falls back to `sdens`, so `BRPI0202`'s 7 sown and 5 up
  is an override row and not a new column. Catching this showed that
  `crop_season_overrides` was returning the dictionary defaults merged with
  the overrides, so every parameter looked overridden; it now keeps only
  the parameters a row actually names, which `has_management_override`
  decides.
- [x] An override naming the model file's column instead of the dictionary
  `Champ` is refused with a message that says so and lists the Champ names
  of that table. It already failed -- `KeyError: 'plrs'` -- which told
  nobody which row, which table, or what to write instead. The three
  loaders, soil, management and point, go through one helper now. A
  `TargetTable` the converter does not declare in its overridable set is a
  different case: its rows are never read, so such an override is inert
  rather than refused, which is the quiet failure mode and is pinned by a
  test.
- [ ] Wire the export to the remaining override tables it does not honour.
  `OVERRIDABLE_TABLES` in `dssatxconverter.py` lists only
  `dssat_x_simulation_method`; every other writer reads
  `DT[DT["Champ"] == name]["dv"].values[0]` straight from the dictionary, so
  an override it does not know about has no effect. Each one is a
  `TargetTable` added to the set plus a `prefetch_management`, `prefetch` or
  `prefetch_point` call in the parent process -- a worker sees only the
  defaults. Start with what `BRPI0202` needs: planting details, the
  remaining simulation-control tables, the soil site and layer tables, the
  weather site.
- [ ] Add a `GeneralInformation` table for `*GENERAL`: people, address,
  site, notes with the publications, and the plot geometry of the `PAREA`
  line. None of it enters the simulation and all of it is what makes a
  simulation citable. The key must be the experiment, not the database: a
  `MasterInput` will hold several imported experiments, and one row per
  database would attribute every later simulation to the first import's
  provenance. `SimUnitList` references it.

- [ ] Make ModFileGen usable on Windows and macOS without WSL, so students
  without admin rights can run it (branch `cross-platform`):
  1. **done in `71102ffd`**: `engine_runner.py` plus one `*runner.py` per
     model replace the seven `.sh` scripts and the five
     `subprocess.run(["bash", ...])` call sites; `codeseprapport` is
     generated as 2 instead of patched by `sed -i -z`. Equivalence checked on
     the real engines (identical summary CSVs; only the engines' own
     timestamped raw outputs differ) and the launcher overhead dropped from
     14.65 ms to 1.04 ms per simulation. `run_engine` falls back to the
     platform interpreter for a wrapper the OS will not exec, such as DSSAT's
     shebang-less `run_dssat`;
  2. **done in `98ac2433`**: `modfilegen.engines` resolves all seven
     executables through one cascade (`GlobalVariables` key, environment
     variable, PATH, known install locations, bare name), with `.exe`
     handling and a first look under `~/.modfilegen/engines/<engine>` for a
     portable no-administrator install. STICS is never taken from PATH,
     because v9 and v11 share the `stics_modulo` name. APSIM keeps its
     `apsim_path = None` generate-only mode. Failures now name the key and
     the environment variable to set;
  3. **done in `59426136`**: `modfilegen.text_files` states one policy and
     the 44 `open()` call sites use it. Writes are UTF-8 with LF on every
     platform; engine output is decoded leniently, since DSSAT and STICS emit
     bytes strict UTF-8 rejects (0xF8, 0xB0) and crashing on those loses a
     simulation. `pandas.read_csv` needed nothing: it defaults to UTF-8, not
     the locale. Cultivar and plant files keep their CRLF convention, which
     `ficplt1.txt` proves the engines accept;
  4. guard against the Windows `MAX_PATH` limit on USM directories and against
     file locks when `dt=1` deletes them. `agriscale run --temp` already lets
     a caller shorten the path by hand, and `--delete-intermediate` is the
     switch that exercises the lock case;
  5. add `windows-latest` and `macos-latest` to the CI matrix. `agriscale
     selftest` is what it should run: it needs no engine and already covers
     the encoding, path and date handling that differed. A generation-only
     mode would let it check the generated files too.
  6. **done in `7913d9de`, `078a482c`, `999330cf` and this commit**: verify
     rather than download. `agriscale engines` reports where each engine was
     found and tells `not found` (ModFileGen cannot see it) from
     `incomplete` (the executable was copied away from the files it needs
     beside it), naming the key and the variable to set in the syntax of the
     reader's own shell -- every shell is listed, since Git Bash and WSL run
     sh on Windows and `os.name` cannot tell. `docs/source/engines.rst`
     covers where each engine comes from and what to unpack, with
     `tests/test_engines_documentation.py` guarding it against drift. An
     `install_engines` downloader was dropped: all three public models are
     behind a free registration (INRAE forge account, a DSSAT e-mail form,
     an APSIM licence choice), so none can be fetched unattended. **That
     holds for the installers, not for DSSAT's source**: DSSAT/dssat-csm-os
     is public and BSD-3-Clause, every release carries a source zip of
     about 10 MB, and `cmake --build --target install` produces the binary
     together with `Data/` and a `DSSATPRO` carrying the chosen prefix --
     measured at 1m45 of runner time per version. `DSSATPRO` is a text
     file of paths, so an install is relocatable and `C:\DSSAT48` is only
     the default the project ships; what is not free is the path *length*,
     since DSSAT reads those paths into fixed-width Fortran character
     variables and truncates a long one into `rc=99`.
     `JavaSTICS-v11.0.0-rc2.zip` carries both `bin/stics_modulo` and
     `bin/stics_modulo.exe`, so STICS needs no build step on either
     platform.
  Engine availability, as the official pages state it: only STICS is
  confirmed to ship a Windows simulator in its archive. DSSAT and APSIM
  advertise Windows and macOS support but neither page says what the package
  format is, so "official Windows build" is a claim their own documentation
  does not make. CELSIUS v3 and `datamill` turned out to be `net5.0`
  applications rather than native binaries, so like CELSIUS V32 they need
  `dotnet publish --runtime win-x64`, ideally `--self-contained` to avoid
  asking a student for a .NET install.
- [x] `agriscale run` generates the input files and starts one model, with an
  exit status: 0 ran, 1 failed, 2 misconfigured. It fills `GlobalVariables`
  and calls the dispatcher the notebooks call, so nothing runs per simulation
  and the parallel path is untouched. The engine is resolved before any file
  is generated, intermediate files are kept by default (the opposite of the
  library default, since on a first run they are the only evidence of what
  the engine was given), and `--manifest` writes a sha256 listing with
  forward slashes so a Windows run compares with a Linux one byte for byte.
  Documented in `docs/source/command_line.rst`, guarded by a test that the
  page names every option the parser accepts -- which immediately caught
  four it did not.
- [x] The committed CSV fixture now runs end to end under STICS v11
  successive: 5 simulations, a 3-season rotation, 10 `SummaryOutput` rows,
  exit 0. Two defects were in the way. `sticsv11.station.zr` was 2.0 m while
  every maize plant file has `hautmax` 2.5 m, and STICS exits 9 when the
  weather measurement height is not above the crop under Shuttleworth-Wallace
  (`codeetp` 3); raised to 3.0 m, documented in `tests/fixtures/README.md`.
  And `sticsfictec1converter` asked the v11 dictionary for the v9 field name
  `supply of organic residus.eaures`, which only exists as `eaures` under
  `sticsv11`/`fictec1`, so any management supplying organic residues died in
  `FormatSticsRawData` with a bare numpy IndexError. It now raises a KeyError
  naming the parameter and the table.
- [x] The fixture also runs under DSSAT v4.8: exit 0, 2 `SummaryOutput` rows
  for the two single-crop simulations, and the three association simulations
  refused by name. Three defects were in the way. `ListCultivars
  .IdcultivarDssat` was NULL for both test cultivars, so every DSSAT run died
  formatting `INGENO`; the cultivar converter copies the genotype files
  without adding a line, so the code has to exist in the `.CUL` already.
  `ListCultOption.DSCROP` was empty for the peanut. And standard DSSAT had no
  association check at all, unlike the successive converter: it took whichever
  plant row came back first and wrote a single-crop simulation from an
  intercrop, dropping a crop with no message.
- [x] `writeBlockResidues` asked numpy for the truth of a whole column
  (`if dataTable["idresidueDssat"].values:`), which works with one residue
  row and raises with two, so no management applying organic matter twice
  could be converted. Fixed to test the row being written, and a guard in
  `tests/test_dssat_single_crop_row.py` refuses that spelling anywhere under
  `Converter/`.
- [x] The `.values[0]` sweep is done. 299 sites in the DSSAT converters:
  251 are dictionary lookups (`DT[DT["Champ"] == ...]`), safe by
  construction; 12 are in `writeBlockInitialConditionData`, which loops over
  the frame properly; the remaining 36 read a frame joined to
  `CropManagement` and take the first row -- `writeBlockTreatment`,
  `Cultivar`, `InitialCondition`, `PlantingDetail`, `Harvest`, `General`,
  `AutomaticPlanting`, `AutomaticHarvest`.

  They are correct, but only because the frame holds one row: standard mode
  refuses a management with several plants or several seasons, and that guard
  sits in the cultivar converter, which `process_chunk` calls before the X
  writer; successive mode hands the writers a database restricted to one
  `(idMangt, SeasonOrder, PlantOrder)`. Neither guarantee is local to those
  functions, and both were added for other reasons, so
  `tests/test_dssat_single_crop_row.py` now pins the invariant in both modes
  and the call order that makes the standard one hold.
- [x] `agriscale run` reconciles what was asked with what ran.
  `modfilegen.Converter.DssatConverter.applicability` answers, without
  running anything, how many crop-seasons a database asks for and how many
  DSSAT can take on; the command prints that before starting and fails when
  fewer are produced than were applicable. A `SimUnitList` row is not a
  simulation -- five rows ask for ten crop-seasons on the fixture -- which is
  how a truncated rotation passed unnoticed. `NotApplicable` is the
  distinction: declined work is not a defect, and still exits 0.
- [ ] Standard DSSAT now refuses a rotation instead of simulating season 1
  and dropping the rest, and successive DSSAT skips an association instead of
  killing the whole `Parallel` call on the first one. Give STICS the same
  survey hook, so its runs are reconciled too: it declines nothing today, but
  the count would have caught the `eaures` defect.
- [x] A crop-season can carry its own simulation controls. DSSAT numbers a
  whole `SIMULATION CONTROLS` block at once and a treatment's `SM` column
  points at it, so two crop-seasons needing one different value need two
  blocks -- as DSSAT's own `UFGA7803.SQX` does, four treatments over two
  blocks with `PHOTO` `L` and `C`. The writer emitted the first rotation's
  block only and hard-coded `SM` to 1. It now groups the rotations by the
  controls they will actually be written with and numbers one block per
  distinct set, so identical controls still produce exactly one block and
  the generated file is byte-identical to before. No schema change: the
  existing `CropManagementParameterOverrides`, keyed by
  `(idMangt, SeasonOrder, PlantOrder)`, is already per crop-season, and any
  field of `dssat_x_simulation_method` can be overridden -- which one is the
  user's decision. Verified: an override of `MEPHO` on season 2 yields two
  blocks with `PHOTO R` and `PHOTO L` and `SM` = 1, 2, 1.
- [x] `@  AUTOMATIC MANAGEMENT` is written for every `SIMULATION CONTROLS`
  level, whatever the `MANAGEMENT` switches say. It was gated on a switch
  being `A`, and the fixture's are `R` and `M`, so no level ever had it; with
  one level DSSAT tolerates that, with several it fails reading the file
  (error 5010, key `IPSIM`). Writing it always exposed a defect it had been
  hiding: `PWDINF` and `PWDINL` hold 5161 and 5175, `yyddd` dates from a
  template whose year was 05, and the code prefixed them with the
  simulation's year as if they were days -- `005161`, six digits in a
  six-wide field, so the two dates ran together. Only the day is kept now,
  and the line matches the official example column for column.
- [x] The fixture carries one parameter override per model, so the generic
  per-crop-season route is exercised by default rather than by hand:
  `sticsv11.fictec1.codecalirrig` on season 3 and
  `dssat.dssat_x_simulation_method.MEPHO` = `L` on season 2, the peanut.
- [x] A `SIMULATION CONTROLS` block is duplicated only when a control
  element really differs between treatments. The AUTOMATIC MANAGEMENT
  section is written on every level because DSSAT's reader needs the
  structure, and each rotation generated its windows from its own dates, so
  two seasons growing the same crop under identical controls differed on
  `PL` and `HA` alone and took a block each. Those windows are now made
  sequence-wide *while their switch leaves them unused* -- `PLANT` other
  than `A` for the planting window, `HARVS` other than `A` for the harvest
  one. Turn a switch to `A` and the window becomes a real instruction, its
  per-season values stand, and the blocks differ again. On the fixture:
  2 blocks, `SM` = 1, 2, 1, the maize seasons sharing the first and the
  peanut taking the second for its `MEPHO`, exactly the shape of
  `UFGA7803.SQX`.
- [x] The season boundary rule is confirmed and documented: a season ends the
  day before the **next season's first cultural operation**, not the day
  before its sowing. Both converters already implemented it, in the same
  shape (`dssatsuccessiveconverter.py:571`,
  `sticssuccessiveconverter.py:258`), and each had a test of its own; what
  nothing pinned was that the two agree.
  `tests/test_successive_season_boundaries.py` now holds both models to the
  rule and to each other, and `docs/source/database.rst` states it with the
  fixture's eleven-day gap worked through -- season 2 irrigates ten days
  before sowing, so season 1 closes eleven days before it, which is
  invisible unless someone goes looking.
- [x] DSSAT writes the irrigations the database declares. The block was
  written from the ModelsDictionary alone -- one line carrying `IDLAPL`,
  `IRRCOD` and `IIRV`, which are template defaults -- so the fixture's three
  irrigations of 20, 30 and 30 mm came out as a single 27.9 mm on `10177`, a
  date in no year of the simulation, and nothing said so. It now reads
  `IrrigationFOperations` as the fertiliser block already did, honours
  `IIRRI = D` for days after planting, and keeps the dictionary line when no
  database is passed. `format_dssat_yyddd` also gained the missing direction:
  it rolled a day past December into the next year but not a day below 1 into
  the previous one, so a crop sown early in the year with a pre-sowing
  operation produced a day of 0 or less.
- [x] The X-file blocks are audited. Twenty-eight writers; nine never see
  MasterInput, and for most that is right:
  * **simulation controls** -- `writeBlockMethod`, `writeBlockManagement`,
    `writeBlockoutputs` -- are model options, and now overridable per
    crop-season through `CropManagementParameterOverrides`;
  * **automatic management** -- `writeBlockAutomaticIrrigation`, `...Nitrogen`,
    `...Residue` -- is inert unless its switch is `A`;
  * `writeBlockEnvironment` declares no modification and
    `writeBlockChemicalApplication` no application, which is what the
    database holds;
  * `writeBlockTreatment2` writes the batch line (TRTNO, ROTNO, ROTOPT,
    CRPNO), legitimately constant for a one-treatment batch;
  * `writeBlockInitialConditionData` does read the database -- under the name
    `MI_Connection`, which is why a search for `master_input_connection`
    misses it.
  Only the irrigation block was a real defect, and it is fixed.
- [x] `*SOIL ANALYSIS` written from the dictionary is not a problem. Every
  measurement is `-99`, and `IPSLIN.for:358` treats anything above `-1.E-6`
  as an override of the soil profile, so `-99` leaves `XX.SOL` intact. DSSAT
  then estimates organic carbon from texture where none is given, which is
  its documented behaviour and the intended one; supplying values per layer
  remains possible through the detailed soil representation. The meaningless
  `SADAT 00001` is cosmetic.
- [x] The zero organic carbon on the second `XX.SOL` layer is the simple
  soil representation, not a lost value. `Soil.SoilOption` is `simple` for
  the fixture's soil, and a simple soil is written as two DSSAT lines by
  design: the declared `OrganicC` in the top 30 cm -- 0.933, written as
  0.868 after the fine-earth correction -- and zero below. I suspected a
  defect because the written depths (30, 175) do not match the `SoilLayers`
  rows (30, 145); those rows belong to the detailed representation, which
  this soil does not use.
- [ ] The fixture declares two `SoilLayers` rows for a soil whose
  `SoilOption` is `simple`, so they are never read. Harmless, but they look
  authoritative and sent this audit down a false trail. Either set the soil
  to `detailed` -- which would exercise the layer path, currently untested
  end to end -- or drop the rows.
- [x] The successive converter generates a point's weather once instead of
  once per rotation. A weather file's content depends on the point and the
  year alone, while the rotation decides only its name -- DSSAT takes the
  station code from the management -- so the same bytes were produced for
  every rotation of a point, and a point carries as many rotations as the
  experiment has. The groups are now ordered by `idPoint` so the simulations
  sharing one reach the same worker, and a per-worker cache keyed by
  `(point, year)` holds one point at a time. The standard converter already
  did this with its `weathertable`; the successive one did not.

  Measured in isolation, generating the weather of N rotations on one point:
  2 → 43.7/21.7 ms, 4 → 85.1/21.8, 8 → 170.8/23.0, 16 → 344.0/26.5 ms
  (without/with). Linear becomes constant.

  Measured end to end on 8 rotations, it is **not detectable**: three runs
  each gave 5.73/6.56/6.49 s with and 7.28/6.25/6.16 s without. A DSSAT
  sequence costs about 700 ms of engine per group, so the variance swamps
  the 150 ms saved. Keep the change for the cost it removes from a
  generation-only run, where the engine time is absent and this becomes a
  real share -- not for the speed of a run that starts an engine.
- [ ] `writeBlockField` still derives the weather station code and the soil
  id from `idMangt[0:4].upper()`, so they name the management rather than
  the point. Each group's directory needs its own copy anyway, since DSSAT
  reads from the run directory, so the duplicate files remain; only the
  generation is now shared. Naming them after the point would make the
  intent plain, and is a change to file names that nothing depends on --
  worth doing only alongside something else that touches this writer.
- [x] The rotation runs under DSSAT v4.8: exit 0, no `ERROR.OUT`, four
  crop-seasons produced against four applicable. `DEMAND` was the harvest
  date, not `MEPHO`: the season window was written as `HDATE`, so the peanut
  stood for 364 days and CROPGRO hit its limit of 300 flower cohorts.
  `DHarvest` now caps it -- the window end while it is shorter, sowing plus
  `DHarvest` when the window is longer. The windows themselves do not move,
  and DSSAT needs no continuity there since it starts the next run the day
  after this one ends and simulates bare soil until that season's own sowing.
- [ ] `NYERS` cannot bound a sequence at a season count. `CSM.for` uses it
  once, at the first run, for `YRDOY_END = (year + NYERS) * 1000 + day - 1`,
  then sets it to 1; the sequence ends only when that date is reached, and
  the treatment list is cycled until then. The span is a whole number of
  years from the start day, so slack after the last declared harvest cannot
  be removed: 133 days on the fixture's rotation, and no integer `NYERS`
  helps. The summary reader therefore drops a cycle sown past the
  simulation's own end, which is what separates an engine repeat from a
  one-season management legitimately repeating over the period. Worth
  revisiting if DSSAT ever gains a sequence end date.
- [ ] DSSAT leaves `chunk_0.csv` in the output directory rather than in the
  scratch directory; it is an intermediate, and it shows up in the manifest.
- [ ] Decide whether the summary CSV should keep its `uuid4` prefix. It
  prevents collisions between parallel and repeated runs, but makes the file
  name differ between two runs of the same inputs; `agriscale run --manifest`
  works around it by substituting `<run-id>`. A name derived from the run's
  inputs would serve both ends.
- [x] The fixture ships inside the package, so `pip install modfilegen` is
  self-sufficient: the CSV sources, the STICS plant files and the DSSAT 048
  genotypes moved from `tests/fixtures/sources` to
  `src/modfilegen/data_fixtures`, 1.1 MB of text, and the builder moved to
  `modfilegen.fixtures` with a shim left at the old path so the tests and
  the documented command line keep working. `agriscale fixture` writes the
  demo databases and prints the run command with the paths filled in.
  Verified from a clean venv outside the repository, from both the wheel and
  the source archive: the STICS v11 successive run produces a manifest
  identical to the repository's.
- [x] `agriscale selftest` checks an installation with no engine, which is
  what a student has just after installing: it builds the packaged fixture
  and compares its rows against a digest shipped beside them, then checks
  one thing per cross-platform defect (UTF-8 with LF, path splitting, APSIM
  month names, DSSAT year boundaries) and reports which engines are visible.
  A missing engine is not a failure.
- [x] A user's plant and genotype files reach the engine untouched, and a
  test holds the three converters to it. They come from the user in whatever
  shape -- CRLF, LF, mixed, cp1252, a byte-order mark, no final newline --
  and all three copy them byte for byte with `shutil.copyfile`, never
  decoding them. A source guard refuses an `open()` on these paths, because
  routing them through `modfilegen.text_files` would look like an
  improvement and would normalise the line endings and raise on anything
  that is not UTF-8.
- [ ] `agriscale selftest` cannot generate a model's input files: the
  converters write a simulation's files and start the engine in the same
  loop, so there is no generation-only path. Adding one would let the
  self-test and CI check the generated files themselves, which is the
  strongest check available without an engine, and it is what step 5's
  "generation-only tests" assumed existed.
- [ ] Publish to PyPI. Both artefacts build and pass `twine check`; the names
  `modfilegen` and `agriscale` are free. The upload needs an account and an
  API token, which are the maintainer's to hold.
- [ ] CELSIUS V32 soils only call `ParameterResolver.resolve()`, so a layer
  override (`NumLayer` > 0) on its `Soil` table is silently ignored; reject it
  with `resolve_layers("celsius", "Soil", soil_id, layer_count, ())`.
- [ ] DSSAT successive builds its soil services once per group (one simulation);
  share them across the groups of a worker batch, as STICS v11 successive does.
- [ ] Design and implement a generic strong-coupling framework for crop models:
  define language-neutral state/action schemas and engine/policy adapters, then
  validate the first daily closed-loop coupling with the STICS JSON-RPC server
  (`init_simulation`, `get_variable`, `add_irrigation`, `execute_day`) and an
  external irrigation decision model such as Optirrig/R. Keep STICS as the
  biophysical state authority, support persistent processes and batched
  simulations, and provide fallback adapters for models without a daily-step
  API.
- [ ] Integrate the common output configuration service into each converter and replace per-model hard-coded `SummaryOutput` mappings.
- [ ] Extend dynamic DSSAT synthesis import from `Summary.OUT` to aggregated `PlantGro.OUT`, `SoilNi.OUT`, `SoilOrg.OUT`, `N2O.OUT`, and `WaterBal.OUT` fields.
- [ ] Re-run all LowInput multi-observation cultivars with constrained AgMIP
  Step 7 before exporting the final optimized cultivar directory.
- [ ] Extend the validated Tensift IA55 training database to the remaining
  sowing-date, irrigation, and nitrogen treatments.
- [ ] Move DSSAT automatic-irrigation parameters (including `ITHRL`) from global
  model defaults to simulation-specific policies.
- [ ] Extend prefetched data access to STICS v11 initial conditions (`ficini`).
- [ ] Replace broad periodic cache clearing with bounded caches where memory
  measurements show it is useful.

## Tests and maintenance

- [ ] APSIM weather (`apsimweatherconverter.py`) still reads `tav` and `amp`
  only from ModelsDictionary; use `Coordinates.tav`/`amp` first, as DSSAT does.
- [ ] Audit remaining APSIM catalogue inputs with public setters against
  runtime assignments, especially state properties in structure and volatilisation.

- [ ] Validate the shared APSIM NG catalogue categories and parameter coverage
  (including official management-rule parameters) against a reference .apsimx,
  then select converter-supported rows before importing into ModelsDictionary.

- [ ] Align APSIM initialization organic FOMCNRatio with the soil export's
  ParameterResolver value instead of its separate hard-coded 40.0 fallback.

- [ ] Validate APSIM generated soil profiles with the APSIM executable,
  using measured `Ssat` or explicitly configured `Physical.SAT`.

- [x] Resolve CELSIUS V32 soil defaults and apply generic per-soil overrides
  for any matching `Soil` parameter in ModelsDictionary.
- [x] Populate CELSIUS V32 `Soil.CsurNhum` from
  `MasterInput.Soil.OrganicC / OrganicNStock`.
- [ ] CELSIUS V32 engine (Access VBA, then pipeline): organic fertilisation
  still fails after the table-name fix. `FertiOrgaClass.sTypeMorga` is declared
  `As Double` but compared with the text `"indetermine"` (InvalidCastException),
  and `ApportsOrgaClass` looks up `ListResidus.TypeMorga`, a column the table
  does not have (`CodeRes`). Decide how MasterInput `TypeResidues` maps to the
  CELSIUS residue codes in the converter.
- [ ] CELSIUS V32 integration test: mineral inputs are applied (`AppMinNj`) but
  change nothing while `OptionsModel.ActiveNstress = 0`; add a fixture
  simulation option with nitrogen stress enabled for the fertilised scenario.
- [ ] DSSAT standard: a `STOP 99` in one simulation aborts its whole chunk and
  the main loop discards the chunk, including simulations that already
  succeeded; skip only the failing simulation and report it.
- [ ] Make the text fixtures runnable by every model and add opt-in
  `integration` tests that run the executables: extend the fixture weather to
  2004 for the DSSAT successive rotation, version the STICS cultivar files
  and DSSAT genotype files, then start with a CELSIUS V32 run.
- [x] Commit the five pending `migrations/*.sql` schema scripts that `AGENTS.md`
  requires (ssat, coordinates tav/amp, overrides numlayer, drainfao, ssks),
  done in `2002ae50` together with their tests. The `.gitignore` rule blamed
  before never existed any more: `git check-ignore` confirms the scripts were
  not ignored, only uncommitted. That commit also documents the
  `tests/stics_successive/ModelsDictionaryArise.db` migration (CELSIUS `Soil`
  defaults in `Default_Value_Datamill`).
- [ ] Decide what to do with `docs/stics/` (572 KB of generated HTML reference
  for the STICS v11 soil and plant parameters), still untracked: version it,
  move it out of the repository, or add it to `.gitignore`.
- [ ] Renormalize the 19 files still stored as CRLF under `notebooks/`,
  `migrations/` and `tests/` (`git add --renormalize`), once the soil work in
  progress on those paths is committed. The 20 files outside them were done in
  `d6be03fc`.
- [x] `tests/test_tempopar.py` and `tests/test_tempoparv6.py` called `export()`
  with an outdated signature (`usmdir` missing, and a `Connection` passed where
  `write_file` expects a directory). Both are now real tests on the text
  fixtures: tempopar is parametrized over the four stress combinations to pin
  the 1/2 activation codes and checks the fixed part resolved by
  `common_tempopar`, tempoparv6 checks that `common_tempoparv6` resolves the
  st_tempoparv6 rows and that the converter writes them verbatim.
- [ ] Add a reference MasterInput input schema to the package and a test that
  keeps `tests/fixtures/sources/masterinput/schema.sql` identical to it.
- [ ] Add more named scenarios to the text MasterInput fixture: two soils,
  point overrides.
- [ ] Move converter tests from the per-model fixture databases to the
  `masterinput_db` / `masterinput_copy` pytest fixtures. Done for
  `test_sticsconverter.py`, `test_dssatconverter.py`, `test_tempopar.py`,
  `test_tempoparv6.py`, `apsim/test_apsim_converter.py` and
  `apsim/test_management_with_real_db.py`; `test_celsiusconverter.py` and
  `apsim/test_apsim_main.py` still convert the committed databases in place.
- [ ] Republish `celsiusV32` from the optimized Celsius ADODB layer and check a
  two-crop association run writes identical `OutputD_2` rows before and after.
- [ ] Regenerate `tests/celsius/output_v32_standard/celsius_v32_standard.db`
  (still uses `__TECH` technique identifiers) and document the fixture migration.
- [ ] Add mineral and organic fertilisation cases to the CELSIUS V32 standard
  and successive fixtures and verify that `celsiusV32` applies the inputs
  (the Access reference has `fertiminON` and `fertiorgON` disabled everywhere).
- [ ] Validate CELSIUS V32 generated databases end to end against the Access
  V32 reference for standard, associated-crop, and successive simulations.
- [ ] Extend CELSIUS V32 `SummaryOutput` import to expose the second crop of an
  association without losing `PlantOrder` identity.
- [ ] Add an end-to-end DSSAT regression run proving that standard dates keep
  the legacy extended-DOY convention and successive SQX dates use
  `SowingYearOffset`.
- [ ] Define a realistic automatic-irrigation threshold (`ratiol`) and related
  management overrides before using the fixture for agronomic validation.
- [ ] Add a non-zero irrigation fixture case and verify the generated
  `fictec1.txt` in a standard STICS v11 run.
- [ ] Add a multi-point standard STICS v11 regression test proving that the
  station cache does not reuse `PointParameterOverrides` across `idPoint`.
- [x] Run the complete pytest suite in an environment containing the project
  development dependencies. Use the `agrometflow` conda environment, which has
  `joblib` and `modfilegen` installed editable on the working tree; the conda
  `base` environment has no `joblib` and leaves 8 modules uncollectable.
  Baseline on 2026-11-26: **306 passed, 2 skipped** (the two opt-in engine
  tests), run as `~/miniforge3/envs/agrometflow/bin/python -m pytest tests/
  -o addopts=""`. `-o addopts=""` is needed because `pytest-cov` is absent
  while `pyproject.toml` sets `--cov=modfilegen`; add `pytest-cov` to that
  environment to run the suite with coverage.
- [ ] `tests/test_celsiusconverter.py` still mutates the committed
  `tests/data/CelsiusV3nov17_dataArise.db` in place: it comes back modified
  (same size, different bytes) after the suite and has to be restored with
  `git restore`. The converters write to their input database (`export()`
  issues `CREATE INDEX IF NOT EXISTS` and sets `PRAGMA journal_mode = WAL`),
  so the test has to convert a copy. This breaks the `AGENTS.md` rule against
  undocumented fixture changes and makes any CI run dirty. The adapted
  converter tests already use the `masterinput_copy` / `legacy_*_copy`
  fixtures for exactly this reason; `tests/apsim/test_apsim_main.py` should
  follow, as it converts `MasterInput_bon_test.db` directly.
- [x] Fix the four legacy test modules that failed on a pristine checkout for
  API drift rather than a code defect. All four now run on the text fixtures:
  - `tests/apsim/test_apsim_converter.py` imported `Converter...` from the
    pre-package layout and called `export()` with five keyword arguments it
    does not take; it now pins the real `export(MasterInput, ModelDictionary)`
    contract (indexes dropped first, then recreated; WAL; and the indexes
    APSIM deliberately does not create, unlike STICS and DSSAT);
  - `tests/test_sticsconverter.py` imported a `SticsConverter` class that no
    longer exists; it now covers v9 simulation selection, `chunk_data`
    partitioning and index creation;
  - `tests/test_sticsconverter2.py` and `tests/test_dssatconverter.py` called
    `main()` with an unconfigured `GlobalVariables`; the engine runs moved
    behind the new `integration` marker, and `test_dssatconverter.py` also
    covers the chunking, the indexes and the rejection of an unsupported
    DSSAT version.
- [x] The three APSIM tests that failed on `ListCultivars.SpeciesName`. The
  shared schema always had the column: `test_database_integration.py` declared
  its own in-memory `ListCultivars` with `CropName`, and
  `test_management_with_real_db.py` pointed at an absolute path on another
  machine (`/mnt/d/Mes Donnees/TCMP/github/...`). The first now uses
  `SpeciesName`, the second runs on the `masterinput_db` fixture.
- [ ] Extend the opt-in `integration` marker (`--run-integration`, see
  `tests/conftest.py`) to APSIM, CELSIUS v3 and CELSIUS V32, and to the
  successive runs; only STICS v9 and DSSAT standard are covered so far.
- [ ] Add end-to-end tests proving that simulations sharing an `idSoil` reuse
  prefetched soil data and generated soil-file content.
- [ ] Add regression tests for default, computed, and explicit `q0` values.

- [ ] **The packaged fixture's digest differs on some CI runners and the
  report cannot say where.** `agriscale selftest` reported
  `celsius_v32_template` and `masterinput` as differing from
  `reference.sha256` while `modelsdictionary` matched, on macOS 3.9 --
  and the Ubuntu jobs were red in the same run. Eliminated by
  measurement, each from this machine: the reference is not stale (a
  clean worktree at HEAD rebuilds all three digests identically); it is
  not `PYTHONHASHSEED`; it is not the SQLite or Python version (the same
  three digests come out of Python 3.8 with SQLite 3.31.1 and Python
  3.12 with SQLite 3.53.4); it is not text-to-float conversion (all 1128
  long decimals in the sources parse identically under both); it is not
  CRLF (which moves `modelsdictionary` instead, and `.gitattributes`
  pins `* text=auto eol=lf`); every source CSV is tracked and its name
  matches its table's exactly, case included; and the schemas hold no
  `CURRENT_TIMESTAMP`, `AUTOINCREMENT`, generated column or collation.

  What remains is the data on disk in the runner, and the report could
  not name a table. It now can: `reference.sha256` carries a digest and
  a row count per table, and a mismatch prints which tables differ and
  whether the row count differs with them -- a truncated source, a
  missing one and a changed value no longer look alike. The report also
  names the Python, platform, architecture and SQLite version that built
  it. The next red run should identify the table; until it does the
  cause is unknown.

  **The digest check does not belong in the per-platform matrix.** It is
  a release guard -- "the shipped sources build the shipped database" --
  not a portability check, and blocking twelve jobs on it was a
  convenience that cost a usable matrix. Move it to
  `publish-to-pypi.yml` once the cause is known.

  Only one job still exercises it on macOS: the matrix is now 3.10 to
  3.12, so the macOS 3.9 cell that first reported the mismatch no
  longer exists.

- [ ] Make `Test with pytest` blocking again in
  `python-package-conda.yml`. Its `continue-on-error: true` exists
  because a fresh clone failed the adapted APSIM and legacy STICS tests.
  A clean worktree is now at three failures, all of them signature
  drift rather than missing data: `test_sticsconverter2.py` returns a
  value from a test function, and `test_tempopar.py` and
  `test_tempoparv6.py` pass a `sqlite3.Connection` where the converter
  wants a path. `test_sticsconverter.py` was listed here as unable to
  import; it imports and passes -- that reading came from a broken
  editable install in a throwaway worktree, not from the code.
- [ ] Decide what `tests/stics_txt_to_xml/*/generated_xml/` is for. No
  test compares against those files; they are a past run left in place,
  and only `general_parameters/` is read, as an input. Either make them
  expected outputs that a test asserts against, or delete them.

## Completed

- [x] Keep STICS import warning formatting compatible with Python 3.10/3.11;
  add a minimum-version parser regression check and verify fixture CLI
  generation still creates the empty 34-column SummaryOutput table.

- [x] Include an empty standard SummaryOutput table in agriscale fixture
  MasterInput databases; document the schema migration, preserve clean
  export/rebuild behavior, and update the packaged selftest digest.

- [x] Make STICS filename-case tests portable: verify native file identity
  on case-insensitive volumes and exercise ambiguous-name fallback only
  when the test filesystem supports two distinct case variants.

- [x] Store the STICS variety position (1-based technical-file variete)
  in ListCultivars.idcultivarStics, keeping the variety name in CodCultivar;
  verify the imported index against source technical and plant files.

- [x] Apply full experiment replacement to STICS workspace imports in one
  transaction; retain Models reference rows, replace ListCultivars/ListCultOption,
  clear observations and outputs, and preserve prior data on a refused USM.

- [x] Shorten overlong generated STICS import keys deterministically with
  a hash of the full key, preserving existing short keys and distinguishing
  operation families, plants and numbers (Antoine F120 import).

- [x] Preserve initial-condition values when v11 template leaves are empty,
  including every density horizon of the second plant; add regression tests
  and verify all initial-condition files in the Antoine workspace.

- [x] Resolve STICS migration species alias `nie` → `cowpea`, keep bare
  filenames in USM `fplt`, and resolve source plants from the workspace
  or JavaSTICS plant folder; cover these behaviors with unit tests.

- [x] Add `agriscale stics-migrate`: source-independent XML v10-to-v11
  template overlay with scoped varieties/options/operation tables, byte-copy
  references, atomic workspace publication, JSON provenance and unit tests.
  Verify all four USMs of Complex_formalisms_Antoine, retain Sorg_tec for
  F120, preserve cowpea values and report the structural template fallback.

- [x] Make the DSSAT Windows install workaround self-contained in the CI
  workflow, with no untracked helper dependency; leave Linux/macOS release
  sources unmodified and check all three platform branches locally.

- [x] Guard the Unix-only `run_dssat` install rule in downloaded DSSAT
  release sources before CI builds; Windows runs the .exe directly and
  must not install a launcher the upstream configuration does not create.

- [x] Build DSSAT integration engines with Ninja and the explicit Fortran
  compiler from setup-fortran instead of the Windows Visual Studio default;
  install Ninja and version the engine cache by toolchain and architecture.

- [x] Install the `dev` extra in DSSAT integration CI too: pytest
  collects every test module before applying `-m integration`, so workbook
  test imports need openpyxl even when those tests are deselected.

- [x] Configure legacy DSSAT releases in integration CI with
  `CMAKE_POLICY_VERSION_MINIMUM=3.5` so CMake 4 does not reject their
  historical minimum policy version before the Fortran build.

- [x] **DSSAT is built and run in CI, on both versions, from the release
  zips.** `TODO.md` said no engine can be fetched unattended because all
  three are behind a free registration. True of the installers, not of
  DSSAT's source: `dssat-csm-os` is public and BSD-3-Clause, each release
  carries a source zip, and `cmake --build --target install` yields the
  binary with `Data/` and a `DSSATPRO` holding the chosen prefix. Measured
  on this machine: 3m30 of CPU for v4.7.5.42 and 6m45 for v4.8.5.0, so
  roughly 1m and 1m45 of runner time, cached after the first run.

  `dssat-integration.yml` builds both on `ubuntu-latest`, `macos-latest`
  and `windows-latest` -- `fortran-lang/setup-fortran` covers the two that
  lack gfortran -- and runs `pytest -m integration --run-integration`. The
  engine test is parametrised over v4.7 and v4.8, each taking its
  cultivars from its own `tests/data/cultivars` directory, since
  `dssatcultivarconverter` copies the `.CUL`, `.ECO` and `.SPE` rather
  than writing their rows and the names carry the version. Pointing it at
  a stock install's `Genotype` stops at `STOP 99`: those files do not hold
  the fixture's thirty `CU####` cultivars. `dssatv48` is now versioned for
  that reason, and `.gitattributes` keeps the genotype files byte for
  byte, as the already-tracked v4.7 set does.

  One thing is not free: the install path's *length*. DSSAT reads the
  `DSSATPRO` paths into fixed-width Fortran character variables, so a
  114-character prefix is truncated into `rc=99` while 24 works. The
  location itself is free -- `DSSATPRO` is a text file of paths and an
  install is relocatable.

  Five tests pass here, both engine runs included, against binaries built
  from the release zips. macOS and Windows are unverified: this machine is
  Linux, so their first CI run is their first run.

- [x] **The DSSAT converter tests run on the fixtures, engine run
  included.** `test_dssatconverter.py` died on the runner at
  `os.makedirs('')`, and the recorded reason -- a gitignored database --
  was wrong twice over: `tests/data/MasterInput.db`,
  `ModelsDictionaryArise.db` and `cultivars/` are tracked, and a tracked
  file is not ignored. The cause was `tempDir`, whose default is `""`,
  so the test only passed when another module had left one in
  `GlobalVariables`. The opt-in engine run could not pass at all: that
  database's `CropManagement` has nine columns and predates
  `SeasonOrder` and `PlantOrder`, which `reject_an_association`
  queries. It uses the built fixtures now, keeping the v047 cultivars
  from `tests/data/cultivars/dssat` since the packaged set is v048
  cassava. Four tests pass from a clean worktree, the real DSSAT run
  among them.

- [x] **The STICS text-to-XML fixtures are versioned, and the 54 MB that
  kept them out are gone.** Eight of the twenty tests in
  `tests/test_stics_txt_to_xml.py` failed on a fresh clone because
  `tests/stics_txt_to_xml/` lived outside the repository, and the reason
  given was the MasterInput database in the JavaSTICS workspace.
  Measured, that reason was wrong: `convert_usm_directory_to_xml` reads
  `SimUnitList`, `dailyobs`, `SummaryOutput` and `SticsDailyOutput`, and
  not `SticsProfile` (19.9 MB) or `RAclimateD` (5.0 MB) -- the yearly
  climate files come from each USM's own `climat.txt`. The fourth table
  is queried through a table name built into the SQL, so grepping for it
  does not find it. `trim_masterinput.py` now builds a 500 KB
  `MasterInput_usms_test.db` and documents what it keeps and why; the
  whole fixture is 2.0 MB and all twenty tests pass from a clean
  worktree. `.gitattributes` exempts the tree from `eol=lf`, since the
  plant files and `param_gen.xml` are genuinely CRLF.

- [x] Make the full pytest suite blocking in the main CI workflow by
  removing `continue-on-error`, so test failures fail the GitHub job.

- [x] Install the declared `dev` dependencies in the main CI workflow,
  including openpyxl for XML/workbook tests; validate the corrected local
  STICS v9 test against the current module API before committing it.

- [x] Make fixture REAL insertion independent of SQLite decimal parsing:
  bind Python floats, reproduce the RAclimateD selftest mismatch on SQLite
  3.46, and verify the unchanged shipped digests on old and new SQLite.

- [x] **Nine CI jobs that can actually run, and a package that promises
  what it tests.** `ubuntu-latest` became Ubuntu 26.04, for which
  `actions/python-versions` publishes no 3.9 build, so every Ubuntu job
  died at *Set up Python* -- and pinning the image to 24.04 only deferred
  the question, since 3.9 reached end of life in October 2025. Python 3.9
  is dropped instead: the matrix is `ubuntu-latest`, `windows-latest` and
  `macos-latest` across 3.10, 3.11 and 3.12, nothing is pinned to an
  image that will age out in silence, and `requires-python` is `>=3.10`
  with the 3.9 classifier removed so the wheel does not advertise a
  version no job tests. The APSIM workflow installs the package and
  `pytest` rather than three of its dependencies -- every test there
  imports `modfilegen` -- and runs one `pytest tests/apsim` step in place
  of six script steps, three of which swallowed their own failures and
  could not turn the job red. Its `sqlite3` heredoc was also unterminated
  and is now a quoted argument.

- [x] **A Windows path typed in Git Bash lost its separators and the output
  went elsewhere, in silence.** A backslash escapes the next character in
  Git Bash, MSYS and every Unix shell, so `--out C:\Users\mid\out`
  reaches Python as `C:Usersmidout` -- which Windows accepts as a
  *drive-relative* path, so nothing refused it and the files landed beside
  the current directory on drive C:. The separators are gone before
  `sys.argv` exists and cannot be recovered, so the command now recognises
  the shape -- a drive letter followed by no separator -- and stops with
  the three ways to write it instead. The check reads every parsed value of
  every command rather than a list of the options that hold paths, since
  no option legitimately takes that shape and a list is a thing to forget.
  For the damage that cannot be detected -- `data\out` becoming `dataout`,
  with no drive letter to go on -- `selftest --out` and `fixture --out` now
  print the directory they actually wrote to, resolved in full. Reported
  by the first person to install agriscale from Git Bash.

- [x] Fix the APSIM CI diagnostics when output directories are absent:
  preserve the preceding failure, guard directory inspection, avoid SIGPIPE
  in sampled listings, install the package dependencies plus pytest, and
  remove post-upload cleanup that could fail on an empty directory.

- [x] Expose the existing STICS v9-to-v11 cultivar conversion as
  `agriscale convert-stics-cultivars`, with a v11 template, multiple source
  files, destination directory, error statuses, CLI tests and documentation.

- [x] Align DSSAT initial-condition `SH2O` with effective whole-soil `SLLL`
  and `SDUL`, including shared fine-earth correction, layer/profile `SLCF`
  fallback and explicit DSSAT overrides in standard and successive generation.

- [x] Express shared fine-earth organic C and total N concentrations as DSSAT
  whole-soil-equivalent `SLOC` and `SLNI` using `(1 - SLCF/100)` for simple
  and detailed soils, while preserving explicit DSSAT layer overrides.

- [x] Express shared fine-earth volumetric water limits as DSSAT whole-soil
  `SLLL`, `SDUL` and `SSAT` using `(1 - SLCF/100)`, without changing fine-earth
  bulk density or explicitly overridden DSSAT values.

- [x] Correct CELSIUS V32 `Soil.StockN`, whose shared `OrganicNStock` input is
  measured on fine earth, by the depth-weighted fine-earth volume fraction
  over CELSIUS's fixed 0-30 cm organic-N layer; explicit model overrides still
  take precedence.

- [x] Runoff types are text codes: `soil_repository.runoff_type_code` maps 2,
  2.0 and '2' to '2'; `SoilDataRepository` attaches `RunoffCoefBSoil` and
  `CurveNumber` by that code (no SQL join on mixed types), CELSIUS V32 uses it
  for `TypeRui`, STICS v9 joins on text, and the fixture declares
  `Soil.RunoffType` TEXT.

- [x] CELSIUS V32 `Soil.TypeRui` is the `RunoffTypes.CodRunoffCelsius` of the
  soil's `RunoffType` (for example 2 -> 6), instead of the MasterInput code
  itself; a type without a CELSIUS code is an error, and databases without the
  column keep the previous behaviour.

- [x] DSSAT crop model and experiment-file extension use the current crop
  `ListCultOption.CG` + `DSCROP` (for example `MZCER048`) instead of the
  previous crop `PRCROP`, which only feeds the initial-condition `PCR`.

- [x] Document the configuration in `docs/source/configuration.rst`: global
  options with values and defaults, `albedoStrategy` and `sticsv11Q0Strategy`,
  soil parameter priority rules (overrides, `NumLayer`, measured properties,
  `Ssat`, `Ssks`, `DrainFAO`, `tav`/`amp`) and weather coverage.

- [x] Global option `albedoStrategy` (`"measured"` by default, or
  `"texture"`): with `"texture"`, the soil albedo is re-estimated from
  `Soil.SoilTextureType` (`TEXTURE_ALBEDO`, else 0.30) in `SoilDataRepository`,
  so every converter reading soils through it uses the same albedo; STICS v9
  `param.sol`, which still queries `Soil` directly, applies the same rule.

- [x] `Soil.DrainFAO` (FAO drainage class 1 to 7,
  `migrations/20261024_add_soil_drainfao.sql`); DSSAT SLDR uses the `sldr`
  override, else the FAO class (0.01, 0.05, 0.25, 0.40, 0.60, 0.75, 0.85),
  else the ModelsDictionary default.

- [x] Measured saturated hydraulic conductivity: `Soil.Ssks` and
  `SoilLayers.Ssks` in cm/h (`migrations/20261024_add_soil_ssks.sql`). DSSAT
  SSKS and APSIM KS (x 240 mm/day) use override, then layer measure, then soil
  measure, then the default; a simple soil now uses `Soil.Ssks`.

- [x] DSSAT soil files (standard and successive) read soils through
  `SoilDataRepository`, parameters through `ParameterResolver` (tables
  `dssat_soil_site` and `dssat_soil_data`, with layer-wise overrides) and
  coordinates through `CoordinateResolver`, prefetched once per chunk; the
  XX.SOL cache key is now soil, point and site code, so two points sharing a
  soil and a management no longer reuse each other's coordinates. Output is
  unchanged without overrides.

- [x] APSIM soil arrays use layer-wise overrides through
  `ParameterResolver.resolve_layers()`; `has_override(..., layer=k)` keeps
  measured properties unless an override applies to that layer, and layer
  overrides on scalar properties (for example `FOMCNRatio`) are rejected.

- [x] Layer-wise soil overrides: `SoilParameterOverrides.NumLayer` (0 = whole
  profile, 1..n = layer; `migrations/20261023_soil_parameter_overrides_numlayer.sql`),
  `ParameterResolver.resolve_layers()` (layer, else profile, else default; errors
  for a missing layer or a layer override on a whole-soil parameter), used by
  STICS v11 `param.sol` for `typecailloux`, `infil` and `epd`.

- [x] Merge `tests/stics_successive/test_sticssuccessiveconverter.py` into
  `tests/test_sticssuccessiveconverter.py` on the text fixture; the season test
  now checks the current rule (each season ends the day before the next season's
  first operation, so it covers the fallow after its own harvest).

- [x] DSSAT weather files (standard and successive) take TAV and AMP from the
  optional `Coordinates.tav`/`amp` columns when filled, and fall back to the
  ModelsDictionary defaults otherwise (`migrations/20261023_add_coordinates_tav_amp.sql`).

- [x] Clarify APSIM tillage cn_rain as the cumulative rainfall threshold (mm)
  cancelling the tillage-induced Curve Number reduction, documenting its
  linear decay and PotentialRunoff accumulation with upstream code evidence.

- [x] Correct APSIM FinalLeafNo and dynamic volatilisation pH as outputs,
  remove their false input rows, and preserve runtime-assignment evidence
  in the generator and regenerated catalogue; retain chemical.PH as input.

- [x] Extend the APSIM NG dictionary with residue types, tillage and public
  parameters/variables from 23 official management rules, including automatic
  sowing, irrigation and fertilisation; exclude methods and keep toolbox
  sample settings separate from generic defaults.

- [x] Replace the APSIM NG API inventory with functional input categories
  and shared outputs, remove technical types and crop-specific resource rows,
  and disambiguate incompatible homonyms without inventing generic defaults.

- [x] Build a separate APSIM NG Variables CSV from pinned official C# metadata
  and JSON resources, preserving the 22-column dictionary schema, explicit
  defaults and provenance without reusing legacy APSIM rows or changing a DB.

- [x] Require APSIM soil export FOMCNRatio from ParameterResolver
  (Organic defaults and per-soil overrides), with explicit missing-parameter
  failure and no fixed fallback in the MasterInput soil export.

- [x] Derive APSIM Organic.SoilCNRatio from Soil.OrganicC / OrganicNStock
  (same units), preserve explicit overrides, and require configured values
  when the soil ratio cannot be calculated.

- [x] Map APSIM Physical.Rocks to cf and Physical.Texture to SoilTextureType,
  with layer-to-soil fallback and string-safe explicit texture overrides.

- [x] Populate APSIM ParticleSizeSand/Silt/Clay from layer sand/silt/clay,
  falling back to Soil when the layer column or value is missing, including
  compatibility with databases without SoilLayers.Sand.

- [x] Simplify APSIM soil JSON construction with explicit layer lists:
  pass MasterInput OrganicC/pH directly and keep optional DataFrame column
  handling in export_simple's adapter; remove the unused database builder.

- [x] Align APSIM soil export with STICS v11: require preloaded
  `ParameterResolver` and `SoilDataRepository`, remove database arguments and
  internal service creation, and verify export executes no SQL queries.

- [x] Require the known `id_soil` in APSIM soil export and remove redundant
  simulation lookup and path-based identifier extraction.

- [x] Clarify the APSIM soil export docstring, including arguments,
  prefetch requirements, returned file path and main errors.

- [x] Remove the APSIM porosity-based saturation estimate; fail explicitly
  when neither MasterInput `Ssat` nor configured `Physical.SAT` is available.

- [x] Read APSIM soils from MasterInput `Soil` / `SoilLayers` by simulation
  `idsoil`, convert depths and water percentages, resolve model defaults and
  soil overrides, and fix soil-file generation, embedding and batch reuse;
  cover the mapping with shared text-fixture regression tests.

- [x] Support layer-specific `SoilLayers.Ssat` in DSSAT with fallback to `Soil.Ssat` and then layer `Wfc`, without confusing saturation (`SSAT`) with saturated conductivity (`SSKS`).

- [x] Repeat CELSIUS V32 and DSSAT successive `CropManagement` patterns independently for each `idsim` until the next occurrence falls after the `SimUnitList` end, matching STICS v11 cycle expansion.

- [x] Align DSSAT 4.8 successive season boundaries with STICS v11: derive years from `SeasonYearOffset`, start each later season at its first management operation, end the preceding season one day earlier, preserve the global first and last bounds, and ignore `DHarvest` when partitioning the rotation.

- [x] Align CELSIUS V32 successive season boundaries with STICS v11: derive years from `SeasonYearOffset`, use the next season's first management operation as the boundary, retain the global `SimUnitList` bounds, and ignore `DHarvest` when partitioning rotations.

- [x] Align STICS v11 successive synthesis with the configurable output pipeline: generate `rap.mod` from the active selection, write canonical selected columns to CSV and `SummaryOutput`, and preserve associated crops through `(Idsim, SeasonOrder, PlantOrder)` with `P`/`A` roles.

- [x] Derive STICS v11 successive season boundaries from the next season's first management operation, using `SeasonYearOffset` for its year; keep the first and last bounds from `SimUnitList` and stop using `DHarvest` to partition rotations.

- [x] Add the `FERT_MIN_ORG` fertilisation scenario to the MasterInput fixture
  (`SCN_fert_min`, `SCN_fert_org`) and check its CELSIUS V32 conversion.

- [x] Drop DSSAT daily output rows outside StartYear/StartDay to
  EndYear/EndDay (standard and successive), so days DSSAT simulates after the
  simulation end, possibly on rollover weather, never reach `DssatDailyOutput`.

- [x] Skip, without deleting them from `SimUnitList`, the simulations whose
  StartYear/StartDay to EndYear/EndDay period is not covered by consecutive
  `RAclimateD` days of their `idPoint` (`modfilegen.weather_coverage`), in every
  converter; skipped simulations are printed and listed in
  `skipped_simulations_<model>.csv` in the output directory.

- [x] Add a `modelsdictionary` text fixture (`Variables` table only, exported
  from `LowInput/blindphase_corrected/ModelsDictionaryArise.db`) and the
  `modelsdictionary_db` pytest fixture.

- [x] Move `test_celsius_v32_converter.py` to the text fixtures: MasterInput
  cultivars map to CELSIUS V32 codes, and a reduced CELSIUS V32 template is
  versioned in `tests/fixtures/sources/celsius_v32_template`.

- [x] Align the text MasterInput fixture with the LowInput reference input schema
  (`migrations/20261003_align_masterinput_with_lowinput_schema.sql`) and let
  DSSAT successive read `SeasonYearOffset`, keeping `SowingYearOffset` as a
  legacy fallback like STICS v11 and CELSIUS V32.

- [x] Move `test_dssatsuccessiveconverter.py` to the `masterinput_db` text
  fixture, selecting the `ROT_MAIZE_PEANUT_3Y` rotation, and expect the extra
  boundary weather year for its day-120 start.

- [x] Align DSSAT successive synthesis with the standard DSSAT configurable
  pipeline: retain raw `Summary.OUT` fields, transform them through the active
  output selection with per-run `SDAT` date context, and write the same
  canonical columns to CSV and `SummaryOutput` for both `dt` modes.

- [x] Base DSSAT successive summary time and every phenological date on each
  model-estimated `Summary.OUT` `SDAT`, including cross-year and leap-year
  offsets for both implicit repeated cycles and explicit management seasons.

- [x] Resolve DSSAT successive latitude and longitude exclusively from the
  `Coordinates` row linked by `idPoint` for both `dt` modes, leaving missing
  coordinates null without parsing `Idsim`.

- [x] Use the shared `CoordinateResolver` in standard DSSAT for both `dt`
  modes, with `StartYear` as `time` and no coordinate parsing from `Idsim`.

- [x] Use the shared `CoordinateResolver` in STICS v9, STICS v11 standard and
  successive, CELSIUS v3, and CELSIUS V32; all summary CSV and database paths
  now source `lat`/`lon` from `Coordinates` independently of `dt`.

- [x] Make every converter write `SummaryOutput` the same way through
  `OutputConfiguration.replace_model_summary_rows`: create or extend the table,
  replace only the current model's rows; DSSAT successive and STICS v11 no
  longer fail when the table is missing.

- [x] Version the MasterInput test fixture as text (`tests/fixtures/sources/masterinput`:
  `schema.sql` plus one CSV per input table), rebuilt per pytest session; the
  initial export from `tests/stics_successive/MasterInput.db` round-trips exactly.

- [x] Use the simulation identifier as the CELSIUS V32 `IdTech_Com`, dropping
  the `__TECH` suffix to match the Access V32 convention.

- [x] Fix the CELSIUS V32 engine fertilisation reading in the CelsiusV32
  repository: read `FertiOrga_List` instead of `FertiOrg_List`, and check
  `IdTech_Com` against `sIdTec` instead of `sIdSim` for mineral and organic
  inputs; Access/VB.NET regression passes on Windows and Linux.

- [x] Populate lon, lat and time in canonical CELSIUS outputs for dt=1 by
  decoding the shared lat_lon_year simulation identifier convention.

- [x] Write canonical selected outputs to a Celsius CSV independently of dt,
  while keeping OutputSynt as the raw model output.

- [x] Canonicalize STICS result CSV files for both dt modes and preserve
  canonical rows consistently when resuming an interrupted run.

- [x] Document packaged and user-provided output catalogues, named output
  selections, the default legacy selection, and model availability rules.

- [x] Replace CELSIUS v3 and v32 hard-coded SummaryOutput mappings with the
  shared configurable transformation and map transpiration from SigmaTranspiMC.

- [x] Rewrite DSSAT standard result CSVs with canonical shared-variable columns only, while keeping raw `Summary.OUT` fields internal to transformation.

- [x] Write STICS standard result CSVs with canonical selected columns only, keeping raw model fields in an internal temporary CSV and preserving resume compatibility.

- [x] Map DSSAT fresh yield from `FHWAM` (kg/ha) to `FreshYield` (t/ha), treating only the DSSAT `-99` sentinel as missing and preserving zero.

- [x] Replace DSSAT standard hard-coded `SummaryOutput` mappings with the shared configurable transformation for `Summary.OUT`.

- [x] Mark STICS v9 end-of-cycle `msrac(n)` as invalid for `RootBiomass`, pending derivation from daily output.

- [x] Validate the expanded configurable `rap.mod` against the STICS v9 executable, including derived soil mineral N from `azomes + ammomes`.

- [x] Support derived multi-field output mappings and map STICS v9 soil mineral N as `azomes + ammomes`, aligned with STICS v11 `SMNmes`.

- [x] Transform STICS v9 report fields through the shared output catalog and dynamically extend and populate `SummaryOutput` from the selected variables.

- [x] Generate STICS v9 `rap.mod` from the configured output selection, excluding unavailable, invalid, and duplicate mappings while preserving template control lines.

- [x] Remove the obsolete universal-wheel setting so Python-3-only wheels are tagged correctly.

- [x] Add the common output configuration service: load and validate the three packaged YAML catalogs, resolve selections and model mappings, apply generic conversions, and create or extend `SummaryOutput`.

- [x] Run CELSIUS V32 simulations in parallel (`nthreads`) on reduced
  per-process copies that keep successive chains whole, merge outputs in
  simulation order, and index the per-simulation lookups at conversion.

- [x] Make CELSIUS V32 runs usable on the full standard fixture: fix the
  `phenoCTphot` stage overflow on crop death (Celsius VBA), write daily output
  only when `dailyoutput == 1`, and make the Celsius ADODB layer append daily rows without
  reloading the table, in one transaction per simulation.

- [x] Add a native CELSIUS V32 converter that replaces the Datamill mapping,
  supports standard and successive `SeasonOrder`, preserves two-crop
  associations through `PlantOrder`, converts dated management operations,
  runs `celsiusV32`, and imports first-crop synthesis outputs.

- [x] Rebuild the empty DSSAT successive `IrrigationFOperations` fixture table
  with the shared LowInput schema and lookup indexes.

- [x] Make STICS v11 successive single-offset patterns repeat annually, with
  each seasonal end equal to sowing plus `DHarvest`, capped by the global end.

- [x] Document the three-hour Morocco rainfed-wheat training protocol covering
  four climate-sensitivity scenarios, DSSAT execution, paired yield inference,
  interpretation limits, and participant deliverables.

- [x] Extend the Morocco climate-training notebook with scenario-specific
  phenology, phase-resolved DSSAT water stress, and reproductive heat-exposure
  analyses validated against the 30-season successive outputs.

- [x] Add a reusable migration for the soil, crop-management, and point
  parameter override tables and their required unique lookup indexes.

- [x] Keep DSSAT standard date handling unchanged while making successive SQX
  management dates honor `StartYear + SowingYearOffset`.

- [x] Read DSSAT `SSAT` from the shared soil-level `Soil.Ssat` value, with
  backward-compatible fallback to `Soil.Wfc * 1.01 / 100`.

- [x] Retain LowInput cultivar initial parameters whenever calibration does
  not strictly improve the global `imats` MSE, while preserving raw optimizer
  values for diagnostics.

- [x] Preserve each LowInput cultivar's initial `stdrpmat/stlevdrp` ratio
  during every STICS evaluation in AgMIP Step 7.

- [x] Rebuild the LowInput cultivar optimization summary from both newly
  selected runs and previously saved per-cultivar RDS results.

- [x] Make the LowInput sorghum/millet calibration start one repetition from
  each cultivar's initial `stlevdrp` and use the Linux STICS binary that
  correctly applies `param.sti` forcing.

- [x] Export all STICS technical intervention tables to the summary workbook,
  including dynamic `julapI_n` and `doseI_n` irrigation columns.

- [x] Synchronize LowInput copied STICS cultivar filenames, database cultivar
  codes, and internal `codevar` values.

- [x] Import LowInput STICS `codlocirrig` management overrides from observed
  irrigation types.

- [x] Accept repeated STICS intervention-table headers when converting
  irrigated `fictec` text files to XML.

- [x] Import LowInput manual irrigation schedules from
  `data_corrected/irrigated_amount.xlsx` as sowing-relative operations while
  preserving rainfed managements.

- [x] Split LowInput STICS cultivars by GDD class and observed cultivar name,
  with shared variants for identical names and collision-safe suffixes.

- [x] Add the explicit ZIM_I1 (GDD 2000) and ZIM_I2 (GDD 1900) STICS
  cultivar variants for sites absent from `GDD_site.csv`.

- [x] Move STICS v11 `interrang` values from the shared `CropManagement`
  schema to model-specific `fictec1`/`fictec2` management overrides.

- [x] Keep STICS v11 albedo in the physical `Soil.albedo` column rather than
  treating it as a `SoilParameterOverrides` parameter.

- [x] Add generic `PointParameterOverrides`, preload them by `idPoint`, and
  apply them to every dictionary-backed STICS v11 `station` parameter.

- [x] Separate the standard STICS v11 soil and station caches so station files
  are keyed by `idPoint` and mixed-crop status.

- [x] Seed the successive STICS fixture with a `codecalirrig = 1` override for
  season 3 of `ROT_MAIZE_PEANUT_3Y`.

- [x] Add prefetched, model-specific crop-management parameter overrides keyed
  by `(idMangt, SeasonOrder, PlantOrder)` for every dictionary-backed STICS v11
  `fictec1` and `fictec2` parameter.

- [x] Force `codecalirrig = 2` and `codedateappH2O = 2` whenever STICS v11
  manual irrigation operations are generated.

- [x] Verify a complete three-season STICS v11 successive run containing
  rainfed seasons and a season with three manual irrigation interventions.

- [x] Fix STICS v11 manual-irrigation serialization by repeating the table
  header before every intervention, as required by the STICS text reader.

- [x] Integrate prefetched, sowing-relative `IrrigationFOperations` into the
  standard and successive STICS v11 input-generation paths.

- [x] Extend the STICS successive MasterInput fixture with the documented
  `IrrigationFOperations` schema for sowing-relative date and irrigation dose.

- [x] Finalize generated climate-training databases with an explicit SQLite
  WAL checkpoint, DELETE journal mode, and closed connections.

- [x] Add a validated training notebook that derives HIST, +2 °C, −20% rain,
  and combined climate-sensitivity databases from a source MasterInput, with
  a common monthly-climatology comparison figure and an initial four-scenario
  yield-distribution analysis plus paired annual absolute and relative yield
  differences against HIST, 95% confidence intervals, paired t/Wilcoxon tests,
  and Holm multiple-comparison correction.

- [x] Export the extra boundary weather year required by DSSAT successive
  sequences that start after January 1.

- [x] Allow textual irrigation and inorganic-fertilization policy identifiers
  in DSSAT successive treatment levels.

- [x] Migrate the Tutorial `MasterInput.db` fixture with the management and
  cultivar columns required by standard and successive DSSAT simulations.

- [x] Create and validate the initial 30-season Tensift wheat training case
  with cultivar Karim and the global IA55 automatic-irrigation rule.

- [x] Add `ParameterResolver.prefetch()` for STICS v11 `paramsol` defaults and
  soil-specific overrides.
- [x] Add `SoilDataRepository` for prefetched `Soil`, `RunoffTypes`, and
  `SoilLayers` data.
- [x] Add the global STICS v11 `q0` strategy with explicit overrides taking
  priority.
- [x] Share the STICS successive `param.sol` cache within each worker batch.

## Working convention

Move completed items to **Completed** rather than deleting them. Review this
file before starting a feature and after finishing one. Tasks that become large
should be moved to an issue while retaining a short link here.

## STICS XML import

- [x] **The STICS import goes through ModelsDictionary, and a stored value
  is always a difference.** `--models-dictionary` is required, and
  `Importer/SticsImporter/defaults.py` maps every non-plant parameter to
  `Variables` (`model=sticsv11`, `Table`, `Champ`), `fictec1` and `fictec2`
  kept apart for associated plants. The first imported value of a parameter
  becomes `defaultValueOtherSource` and is then the common reference; a
  later value equal to it writes nothing, and only a differing one becomes
  a scoped override. The reference is deliberately not moved to the latest
  value, which would change what every element already imported against it
  resolves to. Both comparison and conversion go through
  `ParameterResolver`, so the import and the exporters cannot read the
  dictionary differently. The dictionary update and the experiment write
  share one transaction, `imported_dictionary` being ATTACHed.

  JavaSTICS' `example`, whole: **48 USMs imported, 0 refused, 330
  baselines, 7988 values equal to one, 2039 overrides** -- 1118 crop
  management, 322 soil, 270 initial conditions, 10 point -- and **0
  parameters with no mapping**, which is the figure the mapping is worth.

  One limit is reported rather than hidden. The v11 `ficini` writer emits
  one root density and four zeroes, so a density profile cannot be carried
  whole; the first horizon is kept and the rest is named on the output as
  `kept in part`. Five of the example's USMs declare such a profile --
  colza, fetuque, prairie, timothy, vigne -- and raising there would have
  cost the whole workspace, since one refused USM writes nothing at all.

- [x] Look for a plant file inside the workspace as well as beside it. The
  two layouts differ: a JavaSTICS workspace is a sibling of `plant/`, a
  migrated one carries its own, and `stics_data_v11/plant/cowpea_plt.xml`
  was one directory below where the import looked. Its four USMs now import
  with their varieties named, associated plants included.

- [x] Read a general parameter under the Champ its section names, and find
  the general files at all. `param_gen.xml` states a parameter once per
  `<choix>` of an `<option>` -- `masvolcx` ten times, one per type of
  pebble, `akres` twenty-one times, one per type of residue -- and the
  dictionary names them by the section's position, which the `code`
  attribute equals in all 27 options of both files. Read flat the last
  value won and the bare name matched nothing, so 23 came back unmapped.
  The indexed name is tried first, then the bare one, a single-choice
  section being declared bare (`tnitmax`, `Kamm`, `fnx`). `code_humirac`
  was not an index at all: the dictionary declares `humirac`, and the
  rename in place went the wrong way, so it is an alias tried both ways
  when the literal name is not declared.

  `config/` is now searched as `plant/` is. The two layouts differ the
  same way: an installation keeps the general files in `config/` beside
  the workspace, a migrated workspace at its root. Looking only at the
  root read **no general parameter at all** for an installation workspace,
  and silently. JavaSTICS' `example` goes from 330 baselines to 868, and
  `stics_data_v11` from 24 unmapped to none.

- [x] Keep a Champ that names a MasterInput column out of the STICS import's
  dictionary plan. `ACMEinputField` is the declaration: `densitesem` is
  `CropManagement.sdens`, `iplt0` is `SowingDate`, `variete` is
  `IdcultivarStics`, `profmes` is `SoilTotalDepth`, `paramsol.albedo` is
  `Soil.albedo`. Treating one as a parameter wrote the value twice and moved
  the reference -- the first sorghum sown at 6 plants/m2 turned
  `fictec1.densitesem`'s 110 into 6 for every simulation falling back on the
  dictionary. 33 `sticsv11` Champs declare a column; they now leave the plan
  with a `shared` state, which also replaces the hand-written `latitude`
  and `altisimul` exclusion of the station block.

- [ ] Decide what a second workspace imported into the same ModelsDictionary
  should do with `defaultValueOtherSource`. The baseline is re-established
  per import, so importing workspace B reinterprets the overrides workspace
  A left in MasterInput. Within one workspace this cannot bite -- experiment
  rows are replaced wholesale -- so the choice is between a dictionary
  baseline fixed once and a baseline scoped per experiment.

- [x] **The five gaps between `agriscale import --model stics` and
  `agriscale run --model stics` are closed, and the imported workspace
  runs.** Each was found by putting an imported database through STICS v11
  rather than by reading the code. Three stopped the run outright and two
  changed the numbers in silence, and all five were the same mistake: a
  value the writer reads from somewhere the import was not writing. The
  fix for each was derived from `Converter/SticsV11Converter`, because
  whatever the writer does on the way out is what has to be undone on the
  way in.

  1. *`paramsol.ruisolnu`.* It has no column: it is a class of the
     `RunoffTypes` catalogue, which `param.sol` reaches through
     `Soil.RunoffType` and formats unconditionally, so a null was not a
     default but a `TypeError` before the first USM was written. Only the
     target database can name a class, so `SticsImporter/catalogues.py`
     reads `RunoffTypes` and `ListResidues` out of it. An exact
     coefficient matches exactly; anything else takes the nearest class
     and says so, because `RunoffTypes` classifies a continuous
     coefficient -- and a refusal would cost the whole import, one refused
     USM writing no workspace at all.
  2. *`cailloux`.* A column of a layer in STICS and of the profile in
     MasterInput: `param.sol` writes `Soil.cf` on all five layer lines.
     The first layer now stands for the profile, and a soil whose layers
     disagree is reported as kept in part -- 3 of the 38 soils of
     JavaSTICS' `example` do, `Ser_Gr` going 40, 60, 85, 65, 65.
  3. *The plant file.* `ListCultOption.FicPlt` named `sorghum_plt.xml` and
     `sticsficplt1converter` copies that file **verbatim** into
     `ficplt1.txt`, which the engine reads as the STICS text format, so
     every run died on its first USM. `SticsImporter/plant_text.py` writes
     the text form, `FicPlt` names it, and `--cultivars DIR` is where it
     goes -- the same folder `agriscale run --cultivars` then reads. The
     format is not assumed: walked depth-first, a v11 `<fichierplt>` gives
     exactly the file JavaSTICS generates from it, 716 lines for sorghum
     and 822 for cowpea, species and every variety, and that is the test.
     A v10 file is refused by name, being six parameters short of the
     height formalism and those being in no dictionary table, so
     `stics-migrate` is what supplies them.
  4. *`station.altisimul`.* `Coordinates.altitude`, left null, so
     `station.txt` got `-99` against the workspace's 800 -- and
     `codaltitude` is 2 there, so the altitude correction of temperature
     was live and the whole simulation shifted. It joins `latitude` in the
     station reader's `MEASURED`; `altistation`, which is a different
     thing, stays a point override.
  5. *`coderes`.* `OrganicFOperations.TypeResidues` was never written, and
     `sticsfictec1converter` joins `ListResidues` on it, so the join
     dropped the row and `fictec1.txt` came out with `nbjres 0`: 1.5 t of
     manure at C/N 53 on day 135 vanished from every management that had
     one. `Qmanure` is now stored in kg as the writer expects -- straight
     across, 1.5 t came back as 0.001 -- and `Crespc` comes back through
     `NFerti`, which needed the writer corrected too: it emitted
     `CNferti * NFerti` where `NFerti` is a fraction of dry matter, the
     convention the DSSAT import documents and the fixture carries at
     0.011, so a carbon content of 33% was written as 0.33. `Nminres` is
     the mineral share of the residue and not its nitrogen content, so it
     is no longer written out of the same column; it stays a dictionary
     parameter.

  Measured on the migrated `AntoineDataV11` workspace: 4 USMs imported, 0
  refused, 868 baseline / 764 equal / 10 override / 32 shared, the plant
  files written, and the run clean -- no `stics_errors.log` entry, 6
  summary rows, 1386 daily, 21840 profile. Against the workspace's own
  files, `station.txt` now matches on **44 of 44** parameters where it
  matched on 43, `param.sol` value for value, `ficplt1.txt` exactly, and
  `fictec1.txt`'s residue line reads `135 1 1.5 40.0 53.0 0.00 0.00`
  against the source's `135 1 1.5 40 53 0 0`. The silent two were not
  cosmetic: the cowpea yield goes from 0.641 to 1.227 t/ha once the manure
  and the real altitude are in.

- [x] `fictec.profmes` is the management's and not the soil's.
  `ACMEinputField` sends it to `SoilTotalDepth`, so the import stored
  nothing and the writer emitted the soil's depth: 155 where
  `Sorg_tec.xml` says 160, and **33 of the example's USM-plants** disagree
  this way -- `wheat` measured over 120 cm where its technical file says
  60. In STICS it is the depth the water and nitrogen balances are
  reported over, so it is a property of the management; in MasterInput it
  is a property of the soil. The writer already read a management override
  for it, so `DefaultPlan.measurement_depth` writes one where the two
  differ and nothing where they agree, which is the rule the rest of the
  plan follows. `DefaultPlan.override` was split out of `add` to let a
  shared Champ reach it.

- [x] **Six more gaps, which only JavaSTICS' `example` showed.** The
  Antoine workspace ran clean after the first five; the example is a much
  harder corpus -- 38 soils, perennials, an intercrop, a greenhouse
  strawberry, a bare-soil USM -- and each of these stopped it dead. They
  are the same family as the first five and were found the same way, by
  running and reading what broke.

  6. *`paramsol.CsurNsol`.* 36 of the 38 soils carry `0.0000`, a ratio
     nobody entered, and the import rightly writes no `Soil.OrganicC`
     rather than a carbon of zero -- then the writer divided
     `OrganicC / OrganicNStock` to recover the ratio and raised a
     `TypeError`. It is a `paramsol` Champ the dictionary has always been
     able to supply, so `_carbon_nitrogen` takes the measurement where
     there is one and the dictionary otherwise. The import had the same
     rule in two minds: a zero was "never entered" for the column and "the
     value" for the dictionary, so the first zero became the imported
     baseline every soil fell back on. `soil.py` now applies
     `_carbon_nitrogen_ratio` to both, and the example's baseline is 8.67
     with 8.9 and 9 as soil overrides.
  7. *The whole `ficini` override path was inert.* The import writes 270
     `InitialConditionsParameterOverrides` rows for the example and
     `sticsficiniconverter` read the ModelsDictionary alone, so every one
     was dead weight. It showed as a refusal, not a wrong number:
     `banana` declares `stade0` `snu`, got the dictionary's `lev`, and
     STICS stops on a crop planted at a stage that says bare soil.
     `ParameterResolver` already had the level --
     `prefetch_initial_conditions` is the same shape as the management one
     `fictec` uses -- so only the asking was missing. Prefetched once per
     chunk on both the standard and the successive path, so the parallel
     path still makes no per-simulation query.
  8. *The rows a `NO_POLICY` code points at.* A code needs its row, and
     the writers join `CropManagement` to each policy table **and
     inner-join its operations**: a management with no tillage matched
     nothing and `sticsfictec1converter` raised `IndexError` on
     `dataTill[0]`. The fixture has always carried both rows per family;
     `repository.write` clears experiment inputs, so an import that did
     not write them back left a database that could not be exported --
     which is how importing into an already-imported database stopped
     running. Their amounts are explicitly zero, `IrrigationAmount` being
     NOT NULL.
  9. *A one-layer soil's profile columns.* `param.sol`'s simple branch
     reads `Soil.bd`, `Soil.Wfc` and `Soil.Wwp` rather than the layer's.
     With one layer the profile *is* the layer, so they are written from
     it; `solfraise` was dividing None by None. A deeper soil is
     `detailed` and does not read them, so they stay empty rather than
     claiming a profile value the soil does not have.
  10. *A management that sows nothing had no dating origin.* 11 of the 49
      managements are like that -- the bare-soil USM and the ten
      Miscanthus years, a perennial already established and irrigated all
      the same. MasterInput dates an operation from
      `CropManagement.sowingdate`, which is null for them, and the first
      tillage raised a `TypeError`. The import had already settled what to
      count from and this is the other half of the sentence: the window's
      own first day stands in, by `SimUnitList.StartDay`, and `iplt0`
      still says 999.
  11. *Two formatting losses.* A root density written to one decimal:
      the vine's first horizon is 0.0044 roots per cm3, `.1f` made that
      `0.0`, and STICS stopped with "the perennial plant must have roots"
      -- the override was being applied and then rounded away. And an
      empty `mod_rapport.sti`, which `remove_comma` indexed `cod[-1]` of:
      a USM can legitimately reach no crop stage, as the example's
      `BareSoil` does, and that cannot be allowed to end the run. It is
      now reported and skipped, on both paths.

  These left 45 of the 48 USMs of `example` running. What the last three
  needed is below, and it was not what it looked like.

- [x] **`iplt0` preceding the simulation window was a wrong diagnosis, and
  the whole `example` runs.** `strawberry`, `vine` and `fescue` were being
  refused with "correct this date and start again", and the note here said
  the cause was an `iplt0` before `datedebut` -- 11 against 38, 1 against
  213, 1 against 168. It was not. Simulating `strawberry` in JavaSTICS
  settled it: JavaSTICS writes `iplt0` **11** as well, and runs. The
  generated `fictec1.txt` differed from JavaSTICS' on two parameters out of
  115, and swapping one at a time said which:

  * `irecbutoir` 181 against JavaSTICS' 200 -- **not** the cause; the run
    still failed with it corrected.
  * a mineral nitrogen intervention of **0 kg on day 11** -- the whole
    cause, and a regression from the `NO_POLICY` rows added just before.
    `strawberry` applies no mineral nitrogen, so its
    `InoFertiPolicyCode` is `'0'`; the zero operation row written for that
    code joined through and became a fertilisation dated at the sowing,
    which is before the window opens. STICS refused the *fertilisation*
    date, not the sowing date.

  The count column is the authority, so a policy declaring zero operations
  now contributes no intervention: `NumInorganicFerti > 0` and
  `NumOrganicFerti > 0` in the four queries that read them.
  `IrrigationRepository` had excluded the `'0'` code all along, in both
  `prefetch_managements` and `get_operations`, which is the precedent --
  and the reason irrigation was never caught by this.

  Two USMs were also being skipped before they reached the engine, for a
  different reason, and both are arithmetic:

  * **365 is not a year's length.** `end_day = last.end_day - 365` put
    `DurumWheat`'s end on day 257 of 2001 where it is day 256, 2000 being
    a leap year, and the weather-coverage check refused the USM because
    its climate file ends exactly on day 256. `Usm.ends_at` now takes each
    year's own length off in turn, and `crosses_the_year` compares against
    the starting year's length rather than 365.
  * **The end year was read off the second climate name.**
    `DurumWheat_4years` names `statio5j.1992` and `statio5j.1996` and runs
    270 to 577, which is day 211 of **1993**; `years[-1]` put it in 1996,
    four years past where the window stops. `Usm.years` is now the range
    the window actually covers.
  * And `usms.xml` names two climate files however many years a window
    spans, so `Usm.climate_files` fills the years between by the pattern
    the named ones follow. 1993 -- the whole year that crop grew in -- was
    going unread. A derived name that is not on disk is reported, not
    refused; the coverage check at run time is what decides whether the
    gap matters.

  **All 48 USMs of `example` now import and run**: 48 selected, none
  skipped, **no `stics_errors.log` entry at all**, 47 summary rows (the two
  bare-soil USMs contribute none and the intercrop contributes two).
  `strawberry` yields 9.608, `vine` 0.872, `fescue` 3.426.

- [x] **`--mode successive` writes its daily output and its profile.** It
  wrote neither, and the asymmetry is what made it hard to see: an
  intercrop had its daily rows and a rotation did not. Two causes, the
  second hidden behind the first.

  `sticssuccessiveconverter.main` kept only `result[0]` of the
  `(summary, daily, profile)` each simulation returns. The other two were
  read, labelled by `SeasonOrder` and by plant, concatenated -- 962 daily
  rows and 17 325 profile rows for one three-season rotation, measured by
  calling `process_simulation` directly -- and dropped. Nothing on that
  path ever wrote `SticsDailyOutput` or `SticsProfile`. `--mode standard`
  was unaffected: the combined chunk runner in `sticsconverter` keeps all
  three, for its successive rows as well as its standard ones, which is
  why a rotation declared in the database was fine and the same rotation
  run through `--mode successive` was not. It now calls the same
  `save_daily_output` and `save_profile_output` the standard path uses, so
  both land in the same tables with the same columns.

  With that fixed, an intercrop season came back with 462 unlabelled daily
  rows instead of 231 principal and 231 associated. `sticsrunner` copies a
  daily file out as `mod_s_<key>__<source>.sti` and
  `collect_daily_outputs` split that on its **first** `__` -- but a
  successive season's directory is named `<idsim>__season_001`, so the key
  carries a separator of its own and the plant was read out of
  `season_001__mod_spmaize`, whose suffix begins with `n`. Neither `a` nor
  `p`, so both plants were written with an empty `Texte` into one table
  that could not be told apart. `rsplit` instead of `split`, in both
  `collect_daily_outputs` and `collect_profile_outputs`. In standard mode
  the key has no `__`, which is the whole of why it never showed there.

  Measured on the packaged fixture: **2 579 daily rows and 46 725 profile
  rows** where there were none, the rotation separated 386 / 375 / 201 by
  season and each intercrop season labelled `P` and `A` at 231 rows each.

- [ ] Look at the other one-decimal formats of `sticsficiniconverter`.
  `densinitial` was the only one this corpus truncated -- the check was
  made over every `*_ini.xml` of `example` and nothing else is under
  0.05 -- but `lai0`, `masec0`, `QNplante0`, `restemp0`, `maperenne0` and
  `QNperenne0` are all written `.1f`, and a workspace with a small initial
  biomass would lose it the same silent way.

- [ ] Extend the `ListResidues` catalogue, or say why not. `SugarCane` and
  `vine` name `coderes` 8 and 9, which no row translates, so the import
  reports them and the writer leaves the residue out. The catalogue
  carries STICS codes 1, 2, 3, 11, 12 and 13 only.

- [ ] Give an intervention's own dictionary parameters somewhere to go.
  `Crespc`, `Nminres`, `eaures`, `qres` and `coderes` are all declared as
  `fictec1` Champs with no `ACMEinputField`, but they live in a `<ta>`
  intervention row, and `DefaultPlan.block` reads only scalars -- rightly,
  since an intervention is not a default. So a workspace whose `Nminres`
  is not the dictionary's 0 cannot say so today. `OperationParameterOverrides`
  exists and is keyed on `idOperation`, and the DSSAT X writer already
  reads it; the STICS writer does not. That is the shape of the fix.

- [x] **Every `climat.txt` column keeps the precision its source carries,
  and it was measurable after all.** The note here said the CO2 truncation
  "changes nothing measurable"; comparing against JavaSTICS said otherwise.
  Three values were the whole of the difference between the two generated
  files -- a CO2 of 408.72 every day, one wind of 1.88 and one minimum
  temperature of 23.02, all written to one decimal -- and they moved the
  sorghum's grain number from 8224.571 to 8224.660 and its soil
  evaporation by 0.001. Every column there is a forcing, not a result, so
  all of them go through `_forcing` now: six significant figures, which
  covers this corpus without inventing a digit and leaves `-999.9` and a
  plain `0` as JavaSTICS writes them. The two `climat.txt` then agree on
  every value of all 365 days, and the two models on all 110 reported
  values.

- [ ] Make explicit the invariant `defaults.py` relies on for a station
  override: it takes `Coordinates` row 0 as the owning point, which holds
  only because `_why_not_a_chain` refuses a succession whose seasons draw
  weather from two stations. Assert it where it is used rather than leaving
  it to be rediscovered.

- [x] **`agriscale import --model stics` imports a workspace.** `usms.xml`
  is the index -- nothing else in a workspace lists the simulation units
  -- and each USM names its soil out of `sols.xml`, its initialisation,
  its station, its daily climates and one technical and observation file
  per plant. The 48 USMs of JavaSTICS' `example` import with none
  refused, giving 49 crop-seasons, 384 irrigations, 2074 series
  observations and 4 phenology observations.

  It reuses the DSSAT import's machinery, none of that discipline having
  been DSSAT's: `ChangeSetBuilder` refuses a duplicate identity,
  `repository.write` puts a USM in one transaction and refuses a shared
  row that disagrees with one already stored, and a USM failing does not
  stop the others.

  **Every USM is one simulation of one season**, because the chaining a
  rotation needs is nowhere in a workspace: there is no `codesuite` in
  `usms.xml` -- the text form has one and the XML form dropped it -- and
  searching a whole installation for `demo_Wheat1` finds it in
  `usms.xml` and in the GUI's log, nowhere else. Nor is it inferable:
  the three USMs of the documented successive demo share a soil and a
  station over consecutive years 1992 to 1994, and so do
  `Miscanthus_2006` through `Miscanthus_2015`, which are ten independent
  simulations of a perennial. A rotation is therefore declared
  afterwards, by giving one management several `SeasonOrder` rows. An
  intercrop is the opposite case: it *is* in the file, as a second
  `<plante>`, and becomes a second `PlantOrder`.

  `PhenologyObs` and `ObservationSeries` replace what `dailyobs` could
  not hold. A phenology observation's value *is* a date; a series
  observation is a value *at* a date, sometimes one per soil layer. The
  unit decides and never the name: of the 49 variables a JavaSTICS
  installation declares in `julian day`, 16 are crop stages, the rest
  being `date_irrigations(1..30)` and `day_cut`, which are management,
  and `iflos_minus_150` / `iflos_plus_150`, which are derived windows --
  while `inns` and `innsenes` have the shape `i...s` and are nitrogen
  stress indices.

  Every conversion inverts a writer rather than a reading of the STICS
  documentation, which is what settled each one: `HCCF` and `HMINF` are
  gravimetric against volumetric `Wfc` and `Wwp`; `Hinitf` is a
  gravimetric water content against `WStockinit`, a percentage of the
  layer's available water, so reading the initial conditions needs the
  soil; carbon is the product of `CsurNsol` and the nitrogen stock; and
  a daily climate file needs no conversion at all, every one of its
  thirteen columns having a `RAclimateD` column of the same name.

  Four things the corpus taught that no documentation would have:
  `CsurNsol` is `0.0000` in 36 of 38 soils against its own declared
  minimum of 8, so taking it at face value would have written an organic
  carbon of zero for 36 soils; the irrigation date column is spelled
  `julapI_or_sum_upvt` in 20 technical files and `julapl_or_sum_upvt`,
  with a lower-case L, in 5; an option is identified by its `nomParam`
  and not by its `nom`, which is a human label; and a file always
  carries five horizons where a soil rarely has five layers, so 30
  horizons of the workspace are padding.

- [x] **`--successive A,B,C` declares a rotation.** The named USMs become
  one management of several `SeasonOrder` rows and one `SimUnitList`
  spanning them, with `SeasonYearOffset` counted from the first season's
  climate year -- which is what the successive converter reads.
  `map_usm` became `map_simulation` over a sequence, a single USM being a
  succession of one, so nothing downstream has two code paths; the same
  shape the DSSAT import settled on for an ordinary X file against a
  `.SQX`. A chained USM is not also imported on its own, a season
  belonging to one management.

  The chain is checked from `usms.xml` alone and **before** anything is
  imported -- one soil, one station, years that advance -- because a
  chain that cannot hold is a mistake in the request and not a defect in
  the data, so it stops the run rather than being reported alongside 46
  successful USMs. Checked rather than trusted: `Miscanthus_2006` to
  `Miscanthus_2015` share a soil and a station over ten consecutive years
  and are ten independent simulations, so a chain that merely looks
  plausible proves nothing.

  Two things the demo chain taught. A succession's seasons overlap by
  construction -- `demo_Wheat1` runs 1992 into 1993 and `demo_BareSoil2`
  1993 into 1994 -- so a station-year is written once however many
  seasons read it, or 1993 is refused as a duplicate identity. And
  `iplt0` declares `min="1" max="731"` while 11 technical files carry
  `999`: never sown, the same way `CsurNsol` writes a ratio nobody
  entered, so `sowingdate` is null and `DHarvest` carries the window's
  own end day.

  **But `iplt0` 999 does not only mean bare soil**, and reading it that
  way cost 207 irrigations before a test caught it: nine of the eleven
  files are Miscanthus years -- a perennial, already established and
  irrigated all the same. A season with no sowing therefore keeps its
  operations, counted from the window's own first day. That leaves the
  export unable to rebuild their calendar dates, since it adds the offset
  to a `sowingdate` that is null; the DSSAT import met the same question
  for a fallow and answered it from the simulation year, and the STICS
  side has yet to.

- [x] **`sdens` carries `densitesem`**, written straight across -- the
  export formats `sdens` into it with no conversion -- and an intercrop's
  two crops have one each, 110 and 200 for `intercrop_pea_barley`.

- [x] **A cultivar is named from both files.** `variete` in a technical
  file is an **index** -- 1 to 4 across the example, declared
  `min="1" max="200"` -- into the `<variete nom=..>` blocks of the plant
  file, so neither file names the crop on its own. `SugarCane` grows
  `R570` and `potato` `bintje`. A plant file the workspace does not hold
  leaves the cultivar unnamed with a note rather than costing the USM:
  all 36 of the example's plant files live in the installation's
  `plant/` directory, which `--plants` names and which is searched by
  default.

- [x] **One `import` command for both models.** It was a separate
  `stics-xml-import` at first, which left a reader two commands to learn
  and two `--help` pages telling half the story each. `import` now takes
  `--model dssat|stics` -- the same shape `run` already has -- and
  dispatches, the positional being an X file for one and a workspace
  directory for the other, and each model's options saying in their help
  which model they belong to. `--models-dictionary` is required for DSSAT
  and refused by name when absent, rather than by argparse for both.

- [ ] **A sowing-less season's operations have no calendar date on the way
  back out.** The export rebuilds an operation's date as
  `sowingdate + offset`, and a season STICS never sows -- `iplt0` 999 --
  stores a null `sowingdate`, so the addition has nothing to start from.
  It is not a corner case: 11 technical files of JavaSTICS' `example`
  carry 999 and nine of them are the Miscanthus years, a perennial that
  is irrigated all the same. The import keeps those operations, counted
  from the window's own first day, rather than dropping 207 irrigations
  in silence -- so the information is in the database and only the way
  out is missing.

  **The same question was settled once already**, for a DSSAT fallow:
  `DHarvest` carries the harvest's own day of year when `sowingdate` is
  null, and `dssatxconverter`'s harvest writer reads that distinction.
  The STICS side needs the same decision for `DIrrigation`, `Dferti` and
  `DSTill` -- most plainly, whether a null `sowingdate` means the offsets
  count from the simulation's start day, which is what the import wrote
  them against.

  Until then an imported perennial exports its operations at the wrong
  dates, or at none. Worth settling before `agriscale run` is pointed at
  an imported STICS workspace, since it is the one thing between the two.

- [ ] The technical file's `cutting` and `thinning` families are read and
  not mapped: MasterInput has no table for a mowing or a thinning. 10
  cutting operations in the example workspace.

- [ ] `sdens` is left null: the sowing density is in the technical file's
  `densitesem`, which the reader has but the mapping does not yet place.

