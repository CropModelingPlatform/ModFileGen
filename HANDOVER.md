# Handover: the `cross-platform` branch

> **Current import policy (2026-11-30):** `agriscale import` takes
> `--model dssat|stics`; the STICS half reads an XML workspace. For
> DSSAT, `import_experiment` and
> `agriscale import` replace the destination's experiment data and previous
> outputs with the selected experiment only. Cleanup and insertion are atomic;
> dry runs and failed imports preserve previous data. `Models` and `SoilTypes`
> reference catalogues are retained. Earlier descriptions of accumulating
> experiments and shared-row conflict checks below describe the former policy;
> low-level `repository.write` retains merge support for explicit callers.


For whoever picks this up next, human or agent. `TODO.md` is the live task
list; this file is the context that `TODO.md` does not carry — why things
are the way they are, what is already settled, and what will bite you.

Branch `cross-platform`, tracking `origin/cross-platform` on GitHub
(`CropModelingPlatform/ModFileGen`), branched off `stics`. For the shape of
the work, `git log --oneline origin/stics..HEAD` — the commit messages carry
the reasoning for each change and are worth reading before touching the area
they describe. Read `AGENTS.md` first: it is the repository's own instruction
file and it takes precedence over this one.

## What the work is for

Students must be able to run ModFileGen on **Windows and macOS with no
administrator rights and no WSL**, because the AgriscaleContainer needs
Docker Desktop, which needs both. That is the whole reason this branch
exists.

Two constraints the user set explicitly and that still hold:

- **Do not lose computational performance.** The parallel path is the
  product. Measure before and after anything that touches it.
- **Do not commit the user's adapted tests.** `git status` shows them
  modified and they are to stay that way: `tests/conftest.py`,
  `tests/apsim/*`, `tests/test_sticsconverter*`, `tests/test_tempopar*`, the
  notebooks, and two databases under `tests/data`. They are "lot A". Ask
  before committing any of them. A fresh clone therefore has the tests
  written on this branch but not those adaptations, so some APSIM and legacy
  STICS tests may fail for someone else. `docs/stics/` is untracked for a
  separate reason, already in `TODO.md`: 572 KB of generated HTML.

## How to work here

```bash
conda run -n agrometflow python -m pytest -q -o addopts=""
```

The `agrometflow` environment is the one with the dependencies; `base` lacks
`joblib`. The `-o addopts=""` is needed because `pyproject.toml` adds
`--cov=modfilegen`, and `pytest-cov` is not always installed. The suite
passes whole; a failure is a regression, not a known state.

Engines live at `/opt/stics/bin`, `/opt/sticsv11/bin`, `/usr/bin/dssat`,
`/usr/bin/dssatv48`, `/usr/share/apsim`, `/usr/share/celsius*`. All eight
report `ok` here, so end-to-end runs are possible on this machine.

A Windows copy of the tree is at `/mnt/c/Users/midingoyi/ModFileGen`. It was
kept in step by file copies; now that the branch is pushed, `git pull` there
is the better route.

### Check an edit applied before committing it

Editing by exact-string replacement is the right tool here -- these files
are long and a line number moves -- but a replacement that matches nothing
fails *silently as far as the commit is concerned*. A script that asserts
its match aborts; the `git commit` chained after it in the same command
still runs, and the result is a commit whose message describes a change the
files do not contain. That happened twice on this branch, to `TODO.md` both
times, and was only noticed afterwards.

So: run the edit, **read back the passage**, then commit. Never chain an
edit and a commit in one command when the match is not certain. If a
replacement fails, the text has drifted -- read the current wording rather
than widening the pattern until something matches, because a pattern loose
enough to match twice will edit the wrong place.

### Run something

```bash
conda run -n agrometflow python -m modfilegen.cli selftest
conda run -n agrometflow python -m modfilegen.cli fixture --out /tmp/demo
conda run -n agrometflow python -m modfilegen.cli run --model stics --version v11 \
    --mode successive --master-input /tmp/demo/masterinput.db \
    --models-dictionary /tmp/demo/modelsdictionary.db \
    --cultivars src/modfilegen/data_fixtures/cultivars/stics \
    --out /tmp/out --manifest /tmp/out.sha256
```

The STICS v11 successive run on the packaged fixture must produce exactly:

```
edc6ce001b02919148e2c493bee4cea7f66d2fdb5536b13c79f97b1a47347c21  <run-id>_stics_successive.csv
```

That digest is the single best regression check in the repository. It is
stable across LF and CRLF plant files, across the repository fixture and the
packaged one, and across a wheel install outside the tree.

DSSAT v4.8 successive on the same fixture gives `10 crop-seasons requested`,
six declined as associations, **4 produced**, exit 0.

## What was added

| file | what it is |
|---|---|
| `src/modfilegen/engine_runner.py` | starts an engine; replaced 7 bash scripts; 14.65 ms → 1.04 ms per launcher |
| `src/modfilegen/engines.py` | one resolution cascade for 8 executables, plus `inspect()` for the report |
| `src/modfilegen/text_files.py` | one encoding policy for 44 `open()` sites: UTF-8, LF on write, lenient decode of engine output |
| `src/modfilegen/paths.py` | `path_parts()`, replacing 23 `split(os.sep)` |
| `src/modfilegen/cli.py` | `agriscale engines / run / fixture / selftest` |
| `src/modfilegen/run_command.py` | the `run` subcommand, crop-season accounting, sha256 manifest |
| `src/modfilegen/selftest.py` | checks an install with no engine |
| `src/modfilegen/fixtures.py` | the fixture builder, moved out of `tests/` so a wheel carries it |
| `src/modfilegen/data_fixtures/` | the demo CSVs, plant files and genotypes, 1.1 MB |
| `src/modfilegen/Converter/DssatConverter/applicability.py` | what DSSAT may be asked to simulate |

`tests/fixtures/build_fixtures.py` is now a shim re-exporting
`modfilegen.fixtures`, so `tests/conftest.py` (lot A, uncommitted) keeps
working untouched.

## Decisions already settled — do not relitigate

**A season ends the day before the next season's first cultural operation**,
not before its sowing. A season owns its pre-sowing operations. On the
fixture, season 2 irrigates ten days before sowing, so season 1 closes
eleven days before that sowing. Both STICS v11 and DSSAT implement this and
produce identical windows; `tests/test_successive_season_boundaries.py`
holds them to the rule and to each other. The user confirmed this reading
explicitly.

**A user's plant and genotype files are copied byte for byte** and never
decoded — CRLF, LF, cp1252, a byte-order mark, no final newline. Three
converters, `shutil.copyfile`/`copy`. A guard in
`tests/test_user_plant_files.py` refuses an `open()` on those paths: routing
them through `text_files` would look like tidying and would normalise line
endings and raise on non-UTF-8 input. Both engines were run on LF copies and
gave identical results, so the CRLF these files carry is a convention, not a
requirement.

**Parameter overrides are the mechanism for anything the schema does not
have a column for, and there are three of them**, plus a fourth place to
build:

| table | key | qualifies |
|---|---|---|
| `SoilParameterOverrides` | `IdSoil, Model, TargetTable, Parameter, NumLayer` | a soil, whole profile (`NumLayer = 0`) or one layer (`1..n`) |
| `CropManagementParameterOverrides` | `idMangt, SeasonOrder, PlantOrder, Model, TargetTable, Parameter` | one crop-season |
| `PointParameterOverrides` | `idPoint, Model, TargetTable, Parameter` | a point, so a weather station |
| `InitialConditionsParameterOverrides` | `idIni, Model, TargetTable, Parameter` | one set of initial conditions |
| `OperationParameterOverrides` | `idOperation, Model, TargetTable, Parameter` | one irrigation, fertiliser, residue or tillage operation |

All five exist. The last two were added together by
`migrations/20261127_add_operation_and_initial_conditions_overrides.sql`:
`OperationParameterOverrides` has **no foreign key**, because the reference
is polymorphic -- the id belongs to whichever operation table `TargetTable`
names, and ids need only be unique inside their family.
`InitialConditionsParameterOverrides` has **no `NumLayer`**, because the
per-layer initial values are real columns already, in
`InitialConditionsLayers`; the gap was only at the profile level, the six
fields `PRCROP`, `IDAYIC`, `ICRES`, `ICREN`, `ICRIP`, `ICRID`.

Three levels are keyed by a single id -- point, operation, initial
conditions -- and now share one loader: `SINGLE_ID_LEVELS` and the
`_single_id_*` methods in `parameter_resolver.py`. The soil level keeps its
own, for `NumLayer`, and the crop-season level for
`(SeasonOrder, PlantOrder)`. A database older than a migration resolves to
the dictionary defaults rather than raising, which the `missing_table_message`
check gives each level for free.

Both are wired into the DSSAT export. The operation level covers the four
families, listed in `OPERATION_FAMILIES` with the id column and the policy
columns each joins on: `IRRCOD` per `idIrrigation`, `IFTYPE`/`FERCOD`/
`DFERT` per `idFertInorg` (the file's `FMCD`, `FACD`, `FDEP`),
`RINP`/`RMET`/`RESK` per `idFertOrga`, `TIMPL`/`TDEP` per `IdTillOp`.
Adding a family is one tuple in that list. The initial-conditions level
covers every field of `dssat_x_initial_condition` per `idIni`.
`prefetch_operation_levels` derives the ids with SQL from a chunk's
managements and runs in the parent at both call sites. It returns
immediately while the override tables are empty, and each writer asks
`has_..._override` before resolving, so an unprefetched resolver falls back
rather than raising -- which is why the usual run pays nothing.

Watch two things there. `PRCROP` and `IDAYIC` are **data**, not defaults, so
an override of those wins over a real value. And `IDAYIC` is stored as a
number, so `dssat_yyddd` pads it back to five digits -- `01001`, not
`1001`, in a field DSSAT reads by position.

**An override names the `ModelsDictionary` `Champ`, never the name the
model's own file uses.** The row spacing is `ROWSPC` and the file writes it
as `PLRS`; the sowing depth is `SDEPHT`, written `PLDP`. That translation
belongs to the writer, which reads the Champ through
`dictionary_or_override` and formats it under the file's column name. A row
naming the file's spelling is refused at prefetch, with a message listing
the Champ names of that table.

**`agriscale import` works, for one experiment, and is not yet checked.**
`agriscale import <X file> --master-input ... --models-dictionary ...`
reads a DSSAT experiment, its soil and all of its weather, and writes it in
one transaction: `BRPI0202` gives 440 rows and 136 overrides. `--ledger`
writes the provenance of every value, `--dry-run` writes nothing.

**`Importer/roundtrip.py` is the comparison, and it works.** It reads a
`Summary.OUT` with the import's own ruler reader, compares two runs at
1e-4 with dates exact, prepares a directory DSSAT can run the original in
and writes its `DSSBatch`. On `BRPI0202` both sides give 8 runs.

Its first use found four defects, and that is the argument for using it
before writing any more mapping rules: `*FERTILIZERS` applications were
being merged (`NICM` 70 against 50), `FAMP` went out as `nan` and killed
the engine, standard mode was still on weather converter v1 and could not
export at all, and `ListCultOption` was keyed per crop so four hybrids
collapsed into one. `TODO.md` has each one and the differences still
outstanding -- the station's elevation and longitude do not reach the
`.WTH` header, which drags the whole water balance with it.

Still missing: `applicability.py` (stage 2), which would refuse by name
what `MasterInput` cannot hold instead of failing inside the mapping, and
the driver chaining the five stages into one command. The driver is
plumbing; the comparison was the part full of decisions.

It needs no engine, so it is the one command a student on a locked-down
Windows machine can try first, against their own `C:\DSSAT48` --
`agriscale fixture` gives them the `MasterInput` to import into, and
`tests/test_import_portability.py` holds the CRLF, the DOS `0x1A` and the
cp1252 byte that machine will hand it.

Where to look: `Importer/DssatImporter/mapping.py` holds `CHAMPS`, which is
the file-column-to-Champ map and the only place it exists for the import;
`defaults.py` holds the delta rule and asks `ParameterResolver` rather than
reimplementing it; `conversions.py` holds one inverse per export
conversion, each named after the function it undoes.

**The import is designed, and partly written.**
`docs/dssat_import_mapping.md` says where each field of a DSSAT experiment
goes; `docs/dssat_import_architecture.md` says how the code that moves it
is organised -- five pipeline stages, an immutable intermediate
representation as the contract, provenance on every extracted value, a
coverage report where a column in no declared state fails the import, and
six work streams that can start in parallel. Read the second before writing
any of it.

Two of its sections will save a day each. **Section 11**: one `MasterInput`
holds many experiments, `idExperiment` is `<stem><crop>` from the *file
name* and not the code inside the file -- across `dssat-csm-data`, four
`*EXP.DETAILS` codes are declared by two files each and five files
disagree with their own name, so keying on the header would merge two
experiments in silence. Managements, initial conditions, policies and
operations are namespaced per experiment; soils, stations and weather are
deliberately shared, and a shared row that already exists with different
values is refused rather than overwritten.

**Section 7**: some values do not cross unchanged -- including a weather
row, which is the one place it is easy to assume otherwise: `WIND` is
km/day against `RaClimateD.wind` in m/s, `DATE` is `yyddd`, and `DEWP` is
derived from `Tdewmin`/`Tdewmax`. **The import must invert the conversion
the export actually performs**, which is why every
mapping rule names the export function it inverts and is paired with a
contract test. Three things in there are easy to get wrong: the five
fine-earth soil conversions all need `SLCF` read first, so the mapping is
a dependency order and not a loop; dated operations need the sowing date;
and a handful of conversions are not invertible at all --
`resolve_ssat`'s `wfc * 1.01` fallback, the `DrainFAO` class table, the
`simple` soil written as two layers. Those are a loss of representation,
not of behaviour, so the round trip still passes -- the comparison is on
outputs, at `abs(a - b) <= 1e-4 * max(1.0, abs(a), abs(b))`, with
integer-valued variables compared exactly. `WIND` is the clearest case:
173 km/day stores as 2.002315 m/s and not 2.0, because DSSAT never held a
value in m/s -- and it reprints as 173, so the file regenerates exactly.

**`DEWP`, `PAR` and `EVAP`** appear in 448, 413 and 235 of the 1049
weather files, and `RAclimateD` had no column for any of them; DSSAT
computes them internally when they are absent, so dropping them changes
the run. `migrations/20261128_add_raclimated_dewp_par_evap.sql` adds the
three, defined as the quantity DSSAT's own column holds so that no
conversion is needed either way. `Etppm` is not `EVAP`: it is a reference
ET, which STICS and CELSIUS read.

That migration exposed a defect worth remembering, because its shape
recurs: the weather writer's optional-column guards tested `is not None`,
which a **NaN passes**. A column some days fill and others leave empty
comes back from pandas as a float column whose empty cells are NaN, so
every other day was written as `   nan` in a field DSSAT reads by
position -- already live for `rhum` and `wind`. Use `pd.isna`, not `is
not None`, and not truthiness either: the `dewp` guard was truthy, so
0.0 degC read as not measured.

**The fixture is checked against the migrations.**
`data_fixtures/masterinput/schema.sql` is hand-written, not a replay of
`migrations/`, so `tests/test_weather_optional_columns.py` lists every
migrated table and column with the migration that added it. A new
migration adds a line there, or the fixture silently drifts from every
real database.

**Which default, of the two.** `Variables` carries
`Default_Value_Datamill` and `defaultValueOtherSource`, and **the other
source has priority**: its value is used when it has one, and the datamill
value only when it is empty. Every query in the package writes that as
`IFNULL(defaultValueOtherSource, Default_Value_Datamill) AS dv`, and
`ParameterResolver._load_definitions` as the equivalent `COALESCE`. So
"the dictionary default" always means that pair resolved in that order --
including when deciding whether an override is a delta worth storing.

The fallback rests on an invariant: `IFNULL` catches SQL NULL alone, so a
cell holding an empty string or the four letters `NULL` would win over a
real datamill default and lose it without a word. Both shipped
dictionaries hold only true NULLs, and
`tests/test_dictionary_default_priority.py` fails if an edit changes that.

The rule: **store a value only when it differs from the `ModelsDictionary`
default**, so the tables hold the delta between an experiment and the
model's own defaults. That keeps `MasterInput` model-neutral and an import
reviewable as a diff. Do not add a column per model parameter; route it to
the right override table instead -- including a value that belongs to one
operation, since an operation has an identity (`idIrrigation`, or
`(IrrigationPolicyCode, IrrigationNumber)`, and the same shape for the
fertiliser, residue and tillage tables). A DSSAT material code on
`InorganicFOperations` would put a model-specific value in a model-neutral
table, which is what these tables exist to avoid.

The fixture carries one row per model as a worked example, including
`dssat.dssat_x_simulation_method.MEPHO = L` on the peanut season.

**What the export honours today, by level.** The soil level is broadly
wired: `resolve` and `resolve_layers` are used by STICS v11 `paramsol`,
DSSAT's soil and X writers, APSIM's soil writer and CELSIUS. The point
level is wired for STICS v11's station and, since
`tests/test_dssat_weather_point_override.py`, for DSSAT's weather header --
so `WNDHT`, `REFHT`, `TAV` and `AMP` are overridable per point there. APSIM's
weather writer still is not. The crop-season level is wired for STICS v11 `fictec1` and, in
DSSAT, for all five `SIMULATION CONTROLS` sub-blocks, listed in
`OVERRIDABLE_TABLES` in `dssatxconverter.py` -- which is what makes
`HARVS = M`, harvest at maturity, reachable per season, and for
`dssat_x_planting_detail`, which carries `ROWSPC`/`PLRS`, `SDEPHT`/`PLDP`
and `PLTPOP`/`PPOE`. Every other DSSAT writer still takes
`DT[DT["Champ"] == name]["dv"].values[0]` straight from the dictionary, so
an override it does not know about is inert. The operation level is wired
for all four families -- irrigation, inorganic fertiliser, organic residue,
tillage -- and the initial-conditions level for its whole table.

**`crop_season_overrides` returns only the parameters a row actually
names**, decided by `has_management_override`, not the dictionary defaults
merged with them. The merged form is what `resolve_management` gives, and a
writer that tests `if "pltpop" in overrides` against it always takes the
override branch -- which is how `PPOE` came out at the dictionary's 6.7
instead of the sown 7.0. A writer asking "did anyone override this?" wants
the filtered mapping.

Adding a level to a writer is a `TargetTable` in the overridable set plus a
`prefetch`, `prefetch_management` or `prefetch_point` call **in the parent
process** -- a worker sees only the defaults.
`docs/dssat_import_mapping.md` says which an import of a real experiment
needs.

**`NYERS` cannot bound a DSSAT sequence at a season count.** `CSM.for` uses
it once, at the first run, for `YRDOY_END = (year + NYERS) * 1000 + day - 1`,
then sets it to 1; the sequence ends only at that date and the treatment list
is cycled until then. The span is a whole number of years from the start day,
so slack after the last declared harvest is unavoidable — 133 days on the
fixture. The summary reader therefore drops a cycle sown past the
simulation's own end. Do not try to compute a cleverer `NYERS`.

**`DHarvest` caps the DSSAT harvest.** The season window was written as
`HDATE`, leaving the peanut 364 days in the field until CROPGRO refused it
(300 flower cohorts). `season_harvest_date()` now takes the window end while
it is shorter and sowing plus `DHarvest` when it is longer. The windows
themselves do not move. DSSAT needs no continuity: it starts the next run
the day after this one ends and simulates bare soil until that season's
sowing — verified in `CSM.for:388` and `plant.for:350`.

**A `SIMULATION CONTROLS` block is duplicated only when a control really
differs.** The `AUTOMATIC MANAGEMENT` section is written on every level
because DSSAT's reader needs it there, so its windows are made sequence-wide
*while their switch leaves them unused* (`PLANT`/`HARVS` other than `A`).
Turn a switch to `A` and the per-season values stand and the blocks differ
again — which is then correct.

**`*SOIL ANALYSIS` written from dictionary defaults is fine.** Every value is
`-99`, and `IPSLIN.for:358` treats anything above `-1.E-6` as an override, so
`XX.SOL` stands and DSSAT estimates organic carbon from texture where none is
given. The user confirmed that is expected behaviour.

**`Soil` and `SoilLayers` are two tables with a deliberate relationship**,
documented in `docs/source/database.rst`. `Soil` is one row per soil, the
global description. `SoilOption = 'simple'` means that row is the whole
description -- and the DSSAT converter turns it into **two** `XX.SOL` lines,
the declared `OrganicC` in the top 30 cm and zero below, which is the
representation and not a lost value. `SoilOption = 'detailed'` takes the
general values from `Soil` and the per-layer ones from `SoilLayers`, with
`Soil` as the fallback for a missing layer value. So the names the two
tables share -- `bd`, `Wwp`, `Wfc`, `cf`, `OrganicC`, `pH`, `Ssat`, `Ssks`
-- are that pairing, not a collision, and a column such as `Ldown` or
`NumLayer` belongs to layers alone and can never appear in `Soil`.

## Traps that cost time here

**A loky worker re-imports the package and sees only the `GlobalVariables`
defaults.** Anything a caller sets must be resolved in `main()`, in the
parent, and passed in. This is why `engines.resolve()` is called before the
workers start and why `prefetch_management` happens in the parent. Empirically
verified; do not assume module state crosses.

**STICS is never taken from `PATH`.** v9 and v11 ship the same
`stics_modulo` file name, so `PATH` cannot tell them apart and the wrong
version would run silently. `engines.ENGINES["stics_v9"].commands` is
deliberately empty.

**Engine companions are looked for beside the *real* file**, not the symlink:
`/usr/bin/dssat` links into `/usr/share/dssat`, where `DSSATPRO` lives.

**`DSSATPRO` holds absolute, platform-specific paths** (`C:\DSSAT48`,
`/usr/local/share/dssat48`). Unpack DSSAT elsewhere without editing it and the
engine starts, finds no data, and blames the data.

**The converters swallow per-simulation failures**: they print to stderr and
carry on. That is why `run_command` reconciles crop-seasons requested,
declined and produced, and fails on either a shortfall or a surplus. Without
that, a defect looks exactly like declined work. Keep that property.

**`with sqlite3.connect(...)` commits but does not close.** On Windows that
holds a lock. 19 such sites remain outside the CELSIUS V32 runner.

**Fixture rules.** `AGENTS.md` forbids changing a fixture without documenting
the migration. The sources are CSV under `src/modfilegen/data_fixtures`; the
provenance table is `tests/fixtures/README.md`. After a change, regenerate
the self-test digests with `modfilegen.selftest.write_reference()`.

## The STICS XML import, and what it leaves for `agriscale run`

Added after the DSSAT import and finished on 2026-11-30. One command now
imports both models: `agriscale import <source> --model dssat|stics`.
For STICS the source is the directory holding `usms.xml`, which is the
only file that lists a workspace's units.

`src/modfilegen/Importer/SticsImporter/` holds one reader per file kind:
`workspace.py` (`usms.xml`), `climate.py` (`<station>.<year>`),
`soil.py` (`sols.xml`), `initial.py` (`*_ini.xml`), `technical.py`
(`*_tec.xml`), `station.py` (`*_sta.xml`), `plant.py` (`*_plt.xml`),
`parameters.py` (the three constructions three of those four share),
`identity.py` and `mapping.py`. JavaSTICS' `example` workspace imports
whole: 48 USMs, 49 crop-seasons, 388 irrigations, 2074 series
observations and 4 phenology observations.

Four things to know before touching it, each one a decision rather than
an accident:

- **Every conversion inverts a writer**, never a reading of the STICS
  documentation. `HCCF`/`HMINF` are gravimetric against volumetric
  `Wfc`/`Wwp`; `Hinitf` is gravimetric against `WStockinit`, a percentage
  of the layer's available water, which is why reading the initial
  conditions needs the soil; carbon is `CsurNsol` times the nitrogen
  stock; and a climate file needs no conversion at all, every one of its
  thirteen columns having a `RAclimateD` column of the same name. If a
  value looks wrong, read the matching converter under
  `Converter/SticsV11Converter/` before reading anything else.
- **A STICS file says "not set" by going outside a parameter's own
  declared bounds**, and `Block.within_bounds()` is the general form of
  it. `CsurNsol` declares `min="8.0"` and 36 of 38 soils carry `0.0000`;
  `iplt0` declares `max="731"` and 11 technical files carry `999`.
  Reading either at face value writes a measurement where there was an
  absence.
- **The successive chaining is in no file** and is named with
  `--successive A,B,C`. It is not inferable: JavaSTICS' own successive
  demo and the ten independent Miscanthus years have the same signature.
  An intercrop, by contrast, is in the file and needs no naming.
- **Observations are two tables on purpose.** A phenology observation's
  value *is* a date; a series observation is a value *at* a date. Which
  is which is settled by the unit and never the name: `inns` and
  `innsenes` look like stages and are nitrogen stress indices.

### The one thing between this and `agriscale run`

An imported STICS workspace cannot yet be exported faithfully if it holds
a season STICS never sows. The export rebuilds an operation's date as
`sowingdate + offset`, and such a season stores a null `sowingdate`. The
import keeps the operations anyway, counted from the window's own first
day, because dropping them cost 207 irrigations of the Miscanthus years
before a test caught it — so the information is in the database and only
the way out is missing.

**The same question was already settled once**, for a DSSAT fallow:
`DHarvest` carries the harvest's own day of year when `sowingdate` is
null, and `dssatxconverter`'s harvest writer reads that distinction. The
STICS side needs the same decision for `DIrrigation`, `Dferti` and
`DSTill`. It is the first thing to settle on returning to `agriscale
run`, and `TODO.md` carries it under "A sowing-less season's operations
have no calendar date on the way back out".

Two smaller gaps, both recorded: the technical file's `cutting` and
`thinning` families are read and not mapped, MasterInput having no table
for a mowing; and `agriscale run --model stics` has never been pointed at
an imported workspace, only at the fixture.

## Where to go next

`TODO.md` has 49 open items. The ones that matter, in the order I would take
them:

0. **Point `agriscale run --model stics` at an imported workspace.** The
   import is finished and has never been run from. Blocked on one
   decision, the sowing-less season above, and worth taking first because
   it is the whole point of importing: build a `MasterInput` from a real
   workspace, export, run, and compare the two runs.
1. **The import level**, which is the direction the work has turned towards:
   take a real model experiment, build a `MasterInput` from it, export, run,
   and compare the two runs' output variables. It is the only test that
   would have caught every DSSAT defect found on this branch, and the corpus
   is validated by the model authors — `dssat-csm-data` ships hundreds of
   experiments, JavaSTICS 175 workspaces. `docs/dssat_import_mapping.md`
   maps one real experiment field by field and sets the order of work: wire
   the export to the override tables first, because an import that writes
   overrides the export ignores would compare as a difference, and the
   difference would be ours.
2. **A generation-only mode.** The converters write a simulation's files and
   start the engine in the same loop, so there is no way to generate without
   an engine. `agriscale selftest` cannot check generated files, and CI
   cannot run on a machine with no model. This is also where the weather
   cache pays, since no engine time hides it.
3. **CI matrix `windows-latest` / `macos-latest`.** macOS has never been
   tested by anyone. Blocked on two known things: `test_celsiusconverter`
   mutates `tests/data/CelsiusV3nov17_dataArise.db`, and that same test
   cannot fail — the CELSIUS v3 converter catches every exception and prints.
4. **Windows `MAX_PATH`.** Measure the longest path before generating and
   refuse with the overflow in figures. `--temp` already lets a caller
   shorten it by hand; `--delete-intermediate` is the switch that exercises
   the file-lock case.
5. **PyPI.** Both artefacts build and pass `twine check`; the distribution
   is named `agriscale` while the import package stays `modfilegen`. The
   the version is **1.1.0**, settled on 2026-11-30: 1.0.0 had been chosen
   before the DSSAT import, the STICS import, the configuration file and
   seven options existed, and a PyPI version is never rewritten, so the
   number had to say something true. The upload needs the maintainer's
   token.

   The CI matrix is now ``ubuntu-latest``, ``windows-latest`` and
   ``macos-latest`` across Python 3.10 to 3.12 -- nine jobs -- and it
   gained a step that **blocks**: the engine-free core, which is what PyPI
   delivers. The full pytest suite is now blocking too: any failing test
   fails the job. Local adapted tests still need to be committed or corrected
   explicitly where appropriate; their absence must no longer be hidden by
   `continue-on-error`.

   The six files the blocking step runs were checked against the
   **committed** ``tests/conftest.py`` rather than the adapted one: 141
   pass. If you add a file to that list, check it the same way, or CI
   will fail for everyone but you.

   The wheel has been installed into a clean virtualenv and exercised on
   Linux: ``selftest``, ``fixture``, ``--write-config`` and ``import``
   all pass, no absolute path is compiled in, and no shipped module uses
   syntax past 3.9, which is below the 3.10 the package now requires.
   The first Windows and macOS runs will be the CI's.
6. **The detailed soil path has no end-to-end coverage.** The fixture
   declares two `SoilLayers` rows for a soil whose `SoilOption` is `simple`,
   so they are never read. Setting it to `detailed` would exercise a path
   nothing tests — and an untested path is where the irrigation defect had
   been hiding.

## How the defects were actually found

Every DSSAT defect on this branch came from the user running a model and
reading the generated files, never from a test. The irrigation block invented
its values from the dictionary and the file looked entirely plausible. Assume
the same of anything not yet run.

Two things I reported before verifying them properly, both corrected in the
commits: a "lost" organic carbon value that was the simple soil
representation, and a 1.11 s speed gain that was noise across a single pair
of runs. Repeat a measurement before reporting it, and check whether a
surprising value is a convention before calling it a bug.

## STICS XML v10-to-v11 migration (2026-12-01)

`agriscale stics-migrate SOURCE --javastics JAVA --out NEW` is independent
of MasterInput and the engine. `stics_migration/xml_merge.py` owns semantic
XML matching and dynamic records; `workspace.py` owns reference resolution,
template selection, general parameter overlays and atomic publication;
`stics_migrate_command.py` is only the CLI adapter. The source and template
are never rewritten. A JSON report accounts for transferred/default/dropped
values; missing source operations must not acquire template example events.
A known residue-section spelling change is explicit in `SECTION_ALIASES`.
For plants absent from the v11 catalogue, including `nie`, a structural
fallback is announced and its new v11 defaults require review. F120 keeps
its source `Sorg_tec.xml` reference; scenario names do not decide filenames.
The four-USM Antoine workspace is structurally migrated under
`runs/antoine_v11_migration`; actual JavaSTICS v11 engine validation remains
in TODO (the available system Java is version 8, JavaSTICS requires 17).
