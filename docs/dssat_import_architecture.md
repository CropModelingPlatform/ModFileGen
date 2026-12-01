# `DssatImport`: functional and software architecture

> **Current import policy (2026-11-29):** `import_experiment` and
> `agriscale import` replace the destination's experiment data and previous
> outputs with the selected experiment only. Cleanup and insertion are atomic;
> dry runs and failed imports preserve previous data. `Models` and `SoilTypes`
> reference catalogues are retained. Earlier descriptions of accumulating
> experiments and shared-row conflict checks below describe the former policy;
> low-level `repository.write` retains merge support for explicit callers.


**Status.** Written: stages 1, 3 and 4 of section 2, and `agriscale
import`. The readers take the whole of `dssat-csm-data` -- 300 X files and
1818 treatments, 3828 soil profiles over 36 137 layers, 582 783 daily
weather rows over 212 stations -- and `BRPI0202` imports end to end into a
`MasterInput`: 440 rows and 136 overrides, every value with its origin in
the ledger and every column read accounted for in one of the four coverage
states.

**Stage 5 exists and has already earned its keep.**
`Importer/roundtrip.py` reads a `Summary.OUT` with the import's own ruler
reader, compares two runs variable by variable at 1e-4, prepares a
directory DSSAT can run the original in, and writes its `DSSBatch`. Run
for real on `BRPI0202`, both sides produce 8 runs and the comparison is
readable; it found four defects in its first use, two in the import and
two in the export (see `TODO.md`).

Not written: **stage 2**, the applicability guard (`applicability.py`), and
the driver that chains the five stages into one command. The comparison --
the part full of decisions -- is done; the driver is plumbing. The two contract files are written --
`Importer/provenance.py`, `Importer/changeset.py` and
`Importer/DssatImporter/experiment.py`, with
`tests/test_importer_contracts.py` as their specification. Nothing else is.
It fixes the decisions that are expensive to change later, so that several
people can write different parts at the same time without colliding, and so
that the result can be maintained by someone who was not there.

**Companion document.** `docs/dssat_import_mapping.md` says *where each
field of a DSSAT experiment goes* in `MasterInput`, field by field. This one
says *how the code that moves it is organised*. Read the mapping first; it
is the domain, and this is the machinery.

---

## 1. What the import is for

One sentence: **turn a real DSSAT experiment into `MasterInput` rows, so
that the export can regenerate it and the two runs can be compared.**

The comparison is the point, not the import. The round trip is the only
test that would have caught every DSSAT defect found on this branch — the
silent single-crop association, the irrigations written from template
defaults, the harvest ignoring `DHarvest`, `PPOE` copied from the sown
density. Each showed up as a difference between an original run and a
regenerated one, and nothing else noticed.

```
  original experiment ──run──▶ outputs A
         │                        │
      import                      ├── compare
         ▼                        │
     MasterInput ──export──▶ ──run──▶ outputs B
```

**The success criterion is on outputs A and B, never on the input files.**
A regenerated X file will not be byte-identical to the original and does
not need to be: DSSAT's treatment vectors flatten into one `SimUnitList`
row per treatment, section order differs, `-99` and a blank are the same
value. Yield, biomass, dates and water balance are what must agree.

### What is *not* in scope

- No link to `dssat-csm-data` at run time. Experiments are read and
  converted; the corpus is a source of test material, not a dependency.
- No attempt to import what `MasterInput` cannot represent. Section 8 says
  what that is and what happens instead.
- No new columns in `MasterInput`. Everything the schema lacks goes to the
  five override tables, which is the mapping document's whole argument and
  is now fully wired in the export.

---

## 2. Functional architecture: five stages, five contracts

The import is a pipeline. Each stage has one responsibility, one input type
and one output type, and **no stage knows the stage two steps away**. That
is what lets five people work in parallel: the types are the contract, and
they can be written and tested before the stages exist.

```
  text files          Experiment (IR)        ChangeSet            MasterInput
 ┌──────────┐  (1)   ┌──────────────┐  (3)  ┌──────────┐   (4)   ┌──────────┐
 │ .MZX     │ ─────▶ │  sections,   │ ────▶ │ rows +   │ ──────▶ │  tables  │
 │ .SOL     │ parse  │  rows,       │  map  │ overrides│  write  │          │
 │ .WTH     │        │  provenance  │       │ + ledger │         │  + ledger│
 └──────────┘        └──────────────┘       └──────────┘         └──────────┘
                            │ (2)                                      │ (5)
                            ▼                                          ▼
                     applicability                              round trip and
                     (refuse, by name)                            comparison
```

### (1) Parse — text to a model-shaped intermediate representation

Input: the bytes of a `.MZX`/`.SQX`, a `.SOL` and a `.WTH`.
Output: an `Experiment` value object, still in DSSAT's own vocabulary.

This stage knows about fixed-width columns, `@` header rulers, `-99`,
continuation sections and nothing else. It does **not** know `MasterInput`
exists. It is the only stage allowed to touch a file.

### (2) Judge applicability — refuse what cannot be represented

Input: an `Experiment`. Output: the same `Experiment`, or `NotImportable`
with a message naming the construction and the treatment.

Separated from the mapping on purpose, and before it, so that a refusal is
never a half-written database. The precedent is
`Converter/DssatConverter/applicability.py`, which refuses an association
to DSSAT: the same distinction between *outside the domain* and *broken*.

### (3) Map — DSSAT vocabulary to `MasterInput` vocabulary

Input: an `Experiment`. Output: a `ChangeSet` — the rows to write, the
override rows to write, and the provenance ledger that explains every one
of them.

This is where the mapping document lives in code, and where the **delta
rule** is applied: a value is written to an override table only when it
differs from the resolved `ModelsDictionary` default. This stage reads the
dictionary and nothing else; it does not write.

### (4) Write — a `ChangeSet` into a database

Input: a `ChangeSet` and a connection. Output: a committed transaction, or
nothing at all.

One transaction per experiment. An import either lands whole or does not
land; there is no partial experiment, because a partial experiment would
compare as a difference and the difference would be ours.

### (5) Round trip — run, import, export, run, compare

Input: an experiment directory and the engine. Output: a verdict per output
variable, with the provenance of any value that differs.

---

## 3. Software architecture: modules and dependency direction

```
src/modfilegen/
  Importer/
    __init__.py
    DssatImporter/
      __init__.py
      fixed_format.py     (1) rulers, field readers, -99, comments -- written
      sections.py         (1) the registry; one parser per section -- written
      xfile.py            (1) text -> Experiment, drives the registry -- written
      solfile.py          (1) text -> SoilProfile -- written
      wthfile.py          (1) text -> WeatherSeries -- written
      experiment.py       ( ) the IR: Experiment, Treatment, SoilProfile -- written
      applicability.py    (2) what cannot be represented, refused by name
      identity.py         (3) deterministic ids -- written
      defaults.py         (3) the DefaultOracle: the delta rule -- written
      conversions.py      (3) one inverse per export conversion -- written
      mapping.py          (3) Experiment -> ChangeSet -- written
    changeset.py          ( ) ChangeSet, Row, OverrideRow, builder -- written
    provenance.py         ( ) Sourced[T], the ledger and its report -- written
    repository.py         (4) write a ChangeSet, one transaction -- written
  roundtrip.py            (5) the driver and the comparison
  import_command.py       ( ) agriscale import -- written
```

The arrow of dependency points **one way only**:

```
  xfile/solfile/wthfile ──▶ experiment ◀── mapping ──▶ changeset ◀── repository
                                              │
                                              ▼
                                           defaults  (reads ModelsDictionary)
```

- `experiment.py` and `changeset.py` import nothing of ours but
  `provenance`, which is itself a leaf. They are the contract, and they are
  where a reviewer looks first. **Written**: see
  `tests/test_importer_contracts.py`, which is their specification.
- No parser imports `mapping`. No mapper imports a parser. `repository`
  imports `changeset` and `sqlite3`, and knows nothing about DSSAT.
- `roundtrip.py` imports the importer, `run_command` and the comparison. It
  is the only module that knows all of them, and it contains no rules.

**Why mirror `Converter/DssatConverter/`.** Symmetry is a maintenance
property: `Importer/DssatImporter/` next to `Converter/DssatConverter/`
tells a newcomer that STICS will one day have `SticsImporter/` beside
`SticsV11Converter/`, and that the shared machinery lives one level up. The
pipeline above is model-agnostic; only the three parse modules, the
applicability rules and the mapping are DSSAT's.

### The intermediate representation

```python
@dataclass(frozen=True)
class Experiment:
    code: str                       # BRPI0202
    general: GeneralInformation     # people, address, site, notes, plot
    treatments: tuple[Treatment, ...]
    cultivars: Mapping[int, Cultivar]
    fields: Mapping[int, FieldLevel]
    initial_conditions: Mapping[int, InitialConditionLevel]
    planting: Mapping[int, PlantingLevel]
    irrigation: Mapping[int, IrrigationLevel]
    fertilisers: Mapping[int, FertiliserLevel]
    residues: Mapping[int, ResidueLevel]
    tillage: Mapping[int, TillageLevel]
    simulation_controls: Mapping[int, SimulationControlLevel]
    soils: Mapping[str, SoilProfile]
    weather: Mapping[str, WeatherSeries]
```

Three properties, each of which earns its keep:

- **Frozen.** A stage cannot repair its input in place, so a surprising
  value is traced to the parser that produced it and not to whoever touched
  it last.
- **Keyed by the file's own level numbers.** A `Treatment` holds `CU = 2`,
  `FL = 1`, `IC = 2` exactly as the file does. The vector of pointers is
  the structure DSSAT uses, and flattening it is the *mapping's* decision,
  made once and visibly, not the parser's.
- **DSSAT's vocabulary throughout.** `PPOE`, not `sdens`. The translation
  happens in exactly one module, which is the module a maintainer opens
  when a number comes out wrong.

---

## 4. The design patterns to adopt, and the problem each one solves

Patterns are named here because they are decisions, not decoration. Each
line below answers a difficulty this import actually has.

| pattern | where | the problem it solves |
|---|---|---|
| **Pipeline** with immutable stages | the five stages | a bug is localised to one stage by the type of what entered and left it |
| **Registry + Strategy** | `sections.py` | one parser per `*SECTION`, registered by header. Two people add two sections in two files and never touch the same line. Adding a section is a decorator, not an `if`. |
| **Value object with provenance** (`Sourced[T]`) | everything the parser returns | every value carries where it came from. Section 5. |
| **Specification** | `applicability.py` | each rule is a named predicate with its own message and its own test, composable into "can this be imported?", with no growing `if/elif` |
| **Interpreter of a ruler** | `fixed_format.py` | the `@` line *is* the column layout. Read it rather than hard-coding offsets: hard-coded offsets are how a file with a shifted column becomes a silently wrong number. Validated over 215 762 fields of the corpus with no misalignment. |
| **Oracle / Policy** | `defaults.py` | "is this a delta?" is one question asked in one place, with the two-column priority rule inside it. Section 6. |
| **Repository + Unit of Work** | `repository.py` | the mapping produces rows and never writes; one transaction per experiment; the write path is testable against an in-memory database |
| **Deterministic identity function** | `identity.py` | ids are a pure function of the experiment code and the file's own numbers, so re-importing is idempotent instead of duplicating |
| **Template Method** | `roundtrip.py` | run → import → export → run → compare is fixed; what varies is the model and the comparison tolerance |
| **Golden file / characterisation test** | every parser | the corpus is the specification. A parser's test is a real file and the IR it must produce. |
| **Paired inverse, tested against its forward** | `conversions.py` | an import that reimplements the export's arithmetic drifts from it. Each inverse names the export function it undoes, and a contract test asserts the pair. Section 7. |

Two patterns deliberately **not** adopted:

- **No inheritance hierarchy of importers.** `Converter` shows where that
  leads: a base class with `Import`, `export`, `format_item`,
  `format_item_lg` and `format_item_date`, of which the subclasses use some
  and ignore the rest. Composition and plain functions instead; the shared
  machinery is a module, not a parent.
- **No ORM, no schema abstraction layer.** `MasterInput` is a small SQLite
  schema that the rest of the package reads with `pd.read_sql_query`. A
  repository with explicit SQL is less code and far more readable than a
  mapping layer, and it keeps the migrations as the single description of
  the schema.

---

## 5. Traceable extraction

This is the part that makes the round trip usable rather than merely
automatic. When outputs A and B differ, the question is always *which
number, from which line of which file, through which rule*. The answer has
to be mechanical, because the alternative is reading a 150-line X file next
to a 30-table database by eye.

### Every extracted value carries its origin

```python
@dataclass(frozen=True)
class Sourced(Generic[T]):
    value: T            # 7.0
    raw: str            # "    7"
    file: str           # Maize/BRPI0202.MZX
    line: int           # 79
    section: str        # *PLANTING DETAILS
    column: str         # PPOP
    level: int | None   # the MP level this row belongs to
```

The parser produces `Sourced` values; the mapping consumes them and emits
rows whose provenance is the union of the origins that produced them. The
cost is one small object per field, which for a 150-line X file is nothing.

### The ledger

Every write records one entry:

```
experiment  rule            target                            parameter  raw      written  origin
BRPI0202    planting.ppoe   CropManagementParameterOverrides  PLTPOP     "    5"  5.0      BRPI0202.MZX:79 *PLANTING DETAILS PPOE lvl 1
BRPI0202    planting.ppop   CropManagement.sdens              -          "    7"  7.0      BRPI0202.MZX:79 *PLANTING DETAILS PPOP lvl 1
BRPI0202    planting.plrs   CropManagementParameterOverrides  ROWSPC     "   80"  80.0     BRPI0202.MZX:79 *PLANTING DETAILS PLRS lvl 1
BRPI0202    weather.wndht   PointParameterOverrides           WNDHT      "  2.0"  2.0      BRPI0201.WTH:4  @ INSI WNDHT
```

Written as JSONL beside the database, and summarised as a table on the
terminal. `rule` is a stable identifier of the mapping decision — this is
what makes a difference attributable to a *rule* rather than to a *number*,
and what lets a fix be written as a test against that rule.

### The coverage report: the other half of traceability

The ledger says what was imported. A field that was **not** imported leaves
no entry, and silence is exactly what we are trying to abolish. So the
parser also reports, per section, every column it read and what became of
it, in one of four states:

| state | meaning |
|---|---|
| `mapped` | it reached `MasterInput`, and the ledger says where |
| `equal-to-default` | read, compared, identical to the resolved dictionary default, so deliberately not written (the delta rule) |
| `not-applicable` | absent from the file, or `-99` |
| `dropped` | read and knowingly discarded, with the reason |

**A column in none of these four states fails the import.** That rule is
the backbone of collaboration here: it is impossible to add a section
parser that quietly ignores half its columns, and the report is a
machine-checkable answer to "what is left to do?" — no shared spreadsheet,
no two people implementing the same field.

---

## 6. The delta rule, in one place

The mapping writes an override row **only when the imported value differs
from the default a simulation would get anyway**. Two things must be right
for that to work, and both belong in `defaults.py`:

1. **Which default.** `Variables` carries `Default_Value_Datamill` and
   `defaultValueOtherSource`, and the other source has priority: its value
   is used when it has one, the datamill value only when it is empty.
   `ParameterResolver` resolves exactly that pair, in that order.
   `DefaultOracle` must give the same answer to the same question, or an
   import will write deltas the export then reads as no-ops, or worse omit
   a value because it compared against the wrong default.
2. **Which name.** An override names the `ModelsDictionary` `Champ`, never
   the model file's column: `ROWSPC` not `PLRS`, `SDEPHT` not `PLDP`,
   `PLTPOP` not `PPOE`, `IRRCOD` not `IROP`, `PRCROP` not `PCR`, `IDAYIC`
   not `ICDAT`. The X writer translates; the database stores the Champ. The
   resolver refuses a row naming the file's spelling, which is how this was
   caught the first time.

The cheapest way to keep (1) honest is to not reimplement it: `DefaultOracle`
asks `ParameterResolver` for the resolved default and compares against
that. One implementation, one rule, and a contract test that the oracle and
the resolver agree on every Champ of every table the import touches.

---

## 7. Conversions: every inverse is derived from the export

Some values do not cross between DSSAT and `MasterInput` unchanged. The
export already converts them, and **the import must invert the conversion
the export actually performs, not a conversion that looks right.** A
mapping rule that reimplements the arithmetic from the agronomy and gets a
factor wrong produces a database that exports to a different file, and the
round trip then reports a difference whose cause is the importer.

So the process rule is as literal as it sounds:

> Every mapping rule names, in its docstring, the export function it
> inverts — `module:function` — and a contract test asserts the pair.

If someone changes a conversion in the export, the paired test fails and
names the mapping rule that has to follow. That is the whole maintenance
mechanism; there is no other way to keep two directions of one arithmetic
in step over years.

### The conversions that exist today, and what the inverse costs

| export conversion | where | inverse |
|---|---|---|
| `SLLL = wwp / 100 × fine_earth` | `dssatsoilconverter:layer_line` | needs `fine_earth` — **with context** |
| `SDUL = wfc / 100 × fine_earth` | same | same |
| `SSAT = ssat × fine_earth` | same | same |
| `SLOC = organicc × fine_earth` | same | same |
| `SLNI = organicnstock × fine_earth` | same | same |
| `fine_earth = 1 − cf / 100` | `dssatsoilconverter:fine_earth_fraction` | `cf = (1 − fine_earth) × 100`, and `SLCF` *is* `cf`, written unchanged |
| `SH2O` interpolated between `SLLL` and `SDUL` | `dssatxconverter:initial_water_content` | `pct = (SH2O − SLLL) / (SDUL − SLLL) × 100` — **with context** |
| `WIND = wind × 86.4`, printed `%6.0f` | `dssatweatherconverter_v2:_append_weather_rows` | `/ 86.4`. The stored m/s is **not** the original m/s, because DSSAT never held one: `173` km/day becomes 2.002315 m/s, not 2.0. But `2.002315 × 86.4` prints `173` again, so the file regenerates exactly and the run is identical. A loss of representation, not of behaviour. |
| `DATE = yyddd` from `(year, DOY)` | same | `yyddd` carries two digits of year, so the century is **context**: it comes from the experiment's own years, not from the weather file |
| `DEWP` from `(Tdewmin + Tdewmax) / 2` when `dewp` is empty | same | **direct** on the way in -- `RaClimateD.dewp` now exists, so an imported `DEWP` is stored as itself. The fallback is the non-invertible path, the same shape as `resolve_ssat`: a mean does not yield its two operands, so a database that fills `dewp` and one that derives it write the same file. |
| `RESN = round(100 × NFerti, 2)` | `dssatxconverter:writeBlockResidues` | `/ 100`, **lossy by the rounding** |
| `IDATE = sowingdate + DIrrigation` | `dssatxconverter:writeBlockIrrigationWaterData` | `DIrrigation = doy(IDATE) − sowingdate` — **with context**, the sowing date |
| `SLDR` from `DrainFAO` through a 7-class table | `dssatsoilconverter:drainage_rate` | **many-to-one**: several classes can share an `SLDR` |
| `SSAT` fallback `wfc × 1.01 / 100` when no `ssat` | `dssatsoilconverter:resolve_ssat` | **not injective**: the absence of a value and a value become the same file |
| a `simple` soil written as two layers, 30 cm and total depth, carbon and N zeroed below | `dssatsoilconverter:export` | **export only**: an imported profile is `detailed`, with its own layers |
| `site_code = "XX" + idMangt[:4] + "0101"` | same | **not recoverable**, and must not be attempted |

**The order this imposes.** `SLCF` must be read before `SLLL`, `SDUL`,
`SSAT`, `SLOC` and `SLNI`, because it is the context those five inverses
need. `SLLL` and `SDUL` before the initial water content. The sowing date
before any dated operation. The mapping is therefore not a loop over
fields in file order; it is a small dependency order, written down once in
`mapping.py` and tested.

### The four classes, and what each one means for the verdict

1. **Direct** — the value is written unchanged. `SLCF`, `SALB`, `SLRO`,
   `SLHW`. Nothing to invert.
2. **Invertible** — a factor or an offset, recovered exactly. `WIND`.
3. **Invertible with context** — exact, given another field that must be
   read first. The five fine-earth conversions, `SH2O`, the dated
   operations. The context is named in the rule and in its test.
4. **Not invertible** — `resolve_ssat`'s fallback, the `DrainFAO` table,
   the `simple` two-layer expansion, the invented site code. Here the
   import stores the value DSSAT gave it, records the class in the ledger,
   and **the round trip still passes**, because the comparison is on
   outputs: a database that says `ssat = 0.42` explicitly and one that
   derives 0.42 from `wfc` export the same file and run identically.

That last point is why the whole design compares outputs rather than
databases, and it is worth stating plainly: **a non-invertible conversion
is not a defect of the import.** It is a loss of *representation*, not of
*behaviour*. The ledger records which values went through one, so that a
reader of an imported database knows that `ssat` there was derived and not
measured — which is exactly the kind of thing that, unrecorded, becomes a
false measurement three years later.

### Where this lives

`Importer/DssatImporter/conversions.py`, one function per inverse, each
named after the export function it undoes, each with the context it
requires as an explicit argument rather than read from a connection. Pure
functions, so the contract tests are arithmetic and cost nothing to run.

---

## 8. What is refused, and how

`BRPI0202` is a real factorial: 8 treatments over 4 cultivars and 2
fields, with 2 irrigation levels. Flattening it to 8 `SimUnitList` rows is
faithful, and the mapping document accepts it. Other constructions are not
representable, and the import must say so **before writing anything**:

- a treatment whose crop is not in `ListCultivars`, so no cultivar can be
  pointed at;
- a weather station the `.WTH` files do not cover for the simulated years;
- `*CHEMICAL APPLICATIONS` and `*ENVIRONMENT MODIFICATIONS`, which have no
  place in `MasterInput` at all;
- a sequence or rotation inside one X file, until the successive import is
  written.

**The weather columns, all of which now have a home.** This was the largest
single gap, and it was not rare. Counted over the 1049 weather files of
`dssat-csm-data`:

| column | files | `MasterInput` |
|---|---|---|
| `DATE`, `TMAX`, `TMIN` | 1049 | `w_date`, `tmax`, `tmin` |
| `SRAD` | 1048 | `srad` |
| `RAIN` | 1046 | `rain` |
| `WIND` | 459 | `wind`, converted by 86.4 |
| `DEWP` | 448 | `dewp` — added 2026-11-28 |
| `PAR` | 413 | `par` — added 2026-11-28 |
| `RHUM` | 260 | `rhum` |
| `EVAP` | 235 | `evap` — added 2026-11-28 |

A regenerated `.WTH` missing one of these does not merely lose a column:
DSSAT computes the quantity internally instead of reading it, so the run
changes, and the round trip would report a difference whose cause was the
import. `migrations/20261128_add_raclimated_dewp_par_evap.sql` gives the
three their columns, defined as the quantity DSSAT's own column holds so
that no conversion is needed either way. `Etppm` was not reused for `EVAP`:
it is a reference evapotranspiration, which STICS and CELSIUS read, and not
pan evaporation.

The DSSAT weather writer already read these three names and already fell
back when they were empty; those branches were simply unreachable. Making
them reachable exposed a defect that was already live for `rhum` and
`wind`: the guards tested ``is not None``, which a NaN passes, so a column
some days filled and others left empty was written as ``   nan`` in a field
DSSAT reads by position. `measured()` now treats NaN as absent -- and a
truthiness test on `dewp` had the same defect the other way round, reading
0.0 degC as not measured.

Each is a named specification in `applicability.py` with its own message,
its own test, and a `survey()` that reports the whole corpus at once — the
same shape as the DSSAT converter's guard. A refusal is an outcome, not a
failure: `agriscale import` over 600 experiments must end with "412
imported, 188 declined, by reason", which is also the honest measure of how
much of DSSAT `MasterInput` covers.

---

## 9. How several people work on this at once

The work splits along the module boundaries above, and the contracts are
the types in `experiment.py` and `changeset.py`. **Those two files are
written and reviewed first, before anything else starts.** After that:

| stream | files | depends on | can start |
|---|---|---|---|
| A. fixed-format reading | `fixed_format.py` | nothing | immediately |
| B. section parsers | `sections.py`, `xfile.py` | the IR + A | after the IR |
| C. soil and weather | `solfile.py`, `wthfile.py` | the IR + A | after the IR |
| D. identity, defaults, mapping | `identity.py`, `defaults.py`, `mapping.py` | the IR, `ChangeSet` | after the IR, against hand-built IR values |
| E. repository | `repository.py` | `ChangeSet` | immediately after `ChangeSet` |
| F. round trip and comparison | `roundtrip.py` | the CLI only | immediately, against a stub importer |

Stream D needs no parser: it is tested against `Experiment` values built by
hand, which is also the cheapest way to test a mapping rule. Stream F needs
no importer: it is tested with an import that returns a known `ChangeSet`.

### The conventions that keep this reviewable

- **One section, one parser, one test file, one golden file.** A pull
  request adds a file rather than editing a shared one.
- **Every parser test is a real experiment from `dssat-csm-data`**, quoted
  as a short excerpt in the test, never a file copied into the repository.
  The corpus stays external; the tests stay readable.
- **A test asserts a value the file actually contains.** The `TDEP`
  incident is the warning: the dictionary default was already 25, so a test
  overriding it to 25 asserted the opposite of its own name and passed. A
  test of a mapping rule must use a value no default can produce.
- **No test writes into a shipped fixture.** `masterinput_copy` and a
  `tmp_path` database; the digest guard in `tests/test_selftest.py` will
  catch a fixture that drifted.
- **The ledger and the coverage report are asserted, not printed.** A rule
  that produces no ledger entry is a rule nobody can trace.

---

## 10. Maintenance: the questions a newcomer will ask

**"How do I add support for a section?"** Write a parser in its own module,
register it under its header, extend the IR with its level type, add the
mapping rule and its ledger `rule` name, and declare each of its columns in
one of the four coverage states. Five files, none of them shared. If a
field of that section is converted on the way out, the rule names the
export function it inverts and gains a paired test — section 7.

**"A number comes out wrong. Where do I look?"** The ledger entry for that
parameter gives the file, the line and the rule. If the raw value is right
and the written value wrong, it is the mapping — and if that rule inverts
an export conversion, the paired contract test of section 7 says whether
the two directions still agree. If the raw value is wrong, it is the
parser; if neither, it is the export, which is a different document.

**"Why is this value not in the database?"** The coverage report says
`equal-to-default`, `not-applicable` or `dropped`, with the reason. If it
says none of those, the import would have failed.

**"Can I import a STICS workspace?"** The pipeline, `ChangeSet`,
`provenance`, `repository` and `roundtrip` are model-agnostic by
construction. A `SticsImporter` writes three parse modules, its
applicability rules and its mapping, and reuses the rest. JavaSTICS ships
175 example workspaces, which is the second corpus.

---

## 11. Several experiments in one `MasterInput`

One database holds many experiments. That is the realistic use, and it is
what makes identity a design problem rather than a detail: every id an
import invents must be unique against experiments imported before it, and
must be the *same* id if the same experiment is imported again.

### What identifies an experiment

Not the code inside the file. `*EXP.DETAILS: BRPI0202MZ` looks like the
natural key and is not one: across the 300 X files of `dssat-csm-data`,
**four codes are declared by two files each** and five files disagree with
their own name, because a file copied to start a new experiment kept the
original's header line:

```
Alfalfa/AGZG1502.ALX          declares AGZG1501AL
Brachiaria/CCCA8091.BRX       declares CCCA8001BR
ClimateChange/CAPE8404.SNX    declares CAPE8403SN
ClimateChange/CAPE8405.SNX    declares CAPE8403SN
Lentil/SWIF0002.LTX           declares SWIF0607LT
```

The **file name** is reliable where the header is not. DSSAT's own
convention is `IIS Y YNN . CCX` — institute, site, year, experiment number,
crop — and the stem alone is not enough, because `UFGA8401` exists as
cowpea, peanut, pigeonpea and soybean. Stem plus crop is:

> `idExperiment = <stem><crop>`, upper case: `BRPI0202` + `MZ` =
> `BRPI0202MZ`.

Checked over the whole corpus: **300 files, 300 distinct keys, no
collision.** It is deterministic, so a re-import lands on the same row; it
is readable, so a `SimUnitList` row says where it came from; and it is the
code a DSSAT user already knows.

The declared code is still imported, as **data** in a
`declared_code` column, and a mismatch with the file name is reported by
the coverage report rather than silently preferred. The five files above
are a test case, not a nuisance: an import that keyed on the header would
merge two experiments into one and nobody would see it.

### The table, and what points at it

```
GeneralInformation (
    idExperiment  TEXT PRIMARY KEY,   -- BRPI0202MZ
    declared_code TEXT,               -- what *EXP.DETAILS says, even if it differs
    title         TEXT,               -- MAIZE IRRIGATED AND RAINFALL
    people        TEXT,
    address       TEXT,
    site          TEXT,
    notes         TEXT,               -- the publications, verbatim
    parea REAL, prno REAL, plen REAL, pldr REAL, plsp REAL, play REAL,
    harea REAL, hrno REAL, hlen REAL, harm REAL,   -- the PAREA line
    source_file   TEXT,               -- Maize/BRPI0202.MZX
    imported_at   TEXT
)
```

and `SimUnitList` gains one nullable column:

```
ALTER TABLE SimUnitList ADD COLUMN idExperiment TEXT
    REFERENCES GeneralInformation (idExperiment);
```

**Why a column on `SimUnitList` and not a junction table.** The relation is
one experiment to many simulations, never many to many: a simulation
belongs to the experiment it was imported from, or to none. A junction
table would advertise a freedom that does not exist and cost a join on
every provenance question. Nullable because every existing row has no
declared provenance, which is the truthful value for a simulation nobody
imported.

### What is namespaced, and what is deliberately shared

This is the part that decides whether two experiments can coexist. Some
entities belong to one experiment; others are genuinely the same thing seen
twice, and duplicating them would be the bug.

| entity | key the import builds | shared? |
|---|---|---|
| `GeneralInformation` | `BRPI0202MZ` | no — one per experiment |
| `CropManagement` | `BRPI0202MZ_T1` … one per treatment | no |
| `InitialConditions` | `BRPI0202MZ_IC2` — the file's `IC` level | no |
| operations (`idIrrigation`, `idFertInorg`, `idFertOrga`, `IdTillOp`) | `BRPI0202MZ_MI1_3` — level then number | no |
| policies (`IrrigationPolicyCode`, …) | `BRPI0202MZ_MI1` — the file's level | no |
| `SimUnitList.idsim` | the existing convention, `{idPoint}_{StartYear}_{idMangt}_{idOption}` | no — it inherits the namespace through `idMangt` |
| `Soil.IdSoil` | `ID_SOIL` as the file writes it: `BRPI020001` | **yes** |
| `Coordinates.idPoint` | `WSTA`: `BRPI0201` | **yes** |
| `RaClimateD` | `(idPoint, w_date)` | **yes** |

DSSAT soil ids and station codes are already globally namespaced by
convention — institute, site, number — and two experiments at the same site
really do use the same soil profile and the same weather. Namespacing them
per experiment would store the same profile ten times and make a change to
it a ten-row edit.

Sharing has a price, and it is a rule: **when an imported soil or station
already exists with different values, the import is refused by name, not
overwritten.** Another experiment depends on that row; silently changing it
would alter a simulation nobody touched. The message names both the id and
the fields that differ, and `--replace` is the explicit way through.

Likewise, importing an experiment whose `idExperiment` is already present
is refused unless `--replace` is given, because a re-import that
overwrote would destroy whatever was edited by hand since. Deterministic
ids make re-import *possible*; they do not make it *silent*.

### Two decisions this leaves

- **The namespace separator.** `BRPI0202MZ_T1` reads well and matches the
  existing `idsim` convention, which already joins parts with `_`. But
  `idMangt` is `VARCHAR(50)` and some corpora have longer names, so the
  identity function must be length-checked rather than trusted.
- **Scoping across corpora.** `BRPI0202MZ` is unique inside
  `dssat-csm-data`. Nothing stops a user's own experiment from reusing the
  code. Rather than invent a namespace nobody asked for, the collision is
  reported and `--as <idExperiment>` renames the incoming one — the person
  importing knows which experiment they meant, and the code cannot.

---

## 12. The weather an experiment brings, and the comparison tolerance

### All of it, not the years a treatment needs

**Every day of weather attached to the experiment is imported**, whatever
the simulated window. A station is a 4-character `WSTA` code and its record
is spread over as many files as there are years, named `WSTA` + `YY` + `01`,
so the rule is mechanical:

> for each `WSTA` in `*FIELDS`, import every `Weather/WSTA*.WTH`, in full.

Importing only the simulated years would make `RaClimateD` depend on the
treatment that happened to be imported first, so a second experiment at the
same station — which shares that station, by section 11 — would need the
rows extended rather than reused, and the station would mean something
different depending on the import order. A station is a measured record;
it is imported as the record it is.

The volume does not argue otherwise. Measured over `dssat-csm-data`:

| | |
|---|---|
| weather files | 1049, over 212 distinct stations |
| files per station | 1 to 41 (87 stations have one, `CNPE` and `ROR1` have 41) |
| daily rows per station | median 1096, maximum 19358 |
| the entire corpus | **582 783 daily rows** |

The whole corpus of weather is under 600 000 rows in `RaClimateD`, which
SQLite does not notice, and sharing stations means the second experiment at
`BRPI0201` adds none of them. A reader worried about `RaClimateD` should be
worried about something else.

### The comparison: 1e-4

A variable of outputs A and B agrees when

```python
abs(a - b) <= 1e-4 * max(1.0, abs(a), abs(b))
```

Relative at 1e-4, with an absolute floor of 1e-4 so that a value near zero
is compared on its own scale rather than on a ratio that has none: a yield
of 0.0 against 1e-12 must pass, and 0.019 against 0.021 must fail.

Three qualifications, each of which is a decision and not a detail:

1. **Integer-valued variables are compared exactly**, with no tolerance:
   dates, days of year, counts, flags. `Harvest = 619` against `620` is a
   different simulation, not a rounding step, and this is exactly the
   difference the `IHARI = M` work turned on.
2. **Both sides are read by the same reader, from the engine's own
   output.** `Summary.OUT` prints a yield with limited precision, so the
   value is already quantised before anyone compares it — but identically
   on both sides, which is what makes 1e-4 attainable rather than merely
   strict. Comparing a parsed output against an internally computed value
   would compare a number with its own rounding.
3. **A variable present on one side and absent on the other is a
   difference**, never a tolerated one, and so is a different number of
   rows. A missing season is the failure mode this whole round trip exists
   to catch; swallowing it as "no value to compare" would be the one bug
   that hides all the others.

The verdict is per variable and reported per variable, with the provenance
of the inputs that produced it — section 5. A single aggregate pass/fail
would tell us that something moved without telling us what, which is the
state we are trying to leave.
