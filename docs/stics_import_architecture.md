# Importing a STICS XML workspace

What the import reads, what it decides, and where each decision came
from. The companion of `docs/dssat_import_architecture.md`, and it reuses
that design rather than restating it: `ChangeSetBuilder` collects the
rows and refuses a duplicate identity, `Ledger` records provenance, and
`repository.write` puts one simulation in a transaction.

    agriscale import <workspace> --model stics --master-input <db>

## 1. What a workspace is

`usms.xml` is the index. Nothing else in a workspace lists the simulation
units, so it is the entry point, and each `<usm>` names the files it
needs:

| element | what it names |
|---|---|
| `nomsol` | a soil, by name, inside `sols.xml` |
| `fclim1`, `fclim2` | daily climate files, named `<station>.<year>` |
| `finit` | an initialisation file |
| `fstation` | a station file |
| `<plante dominance=N>` | per plant: `fplt`, `ftec`, `flai`, `fobs` |
| `datedebut`, `datefin` | the window, counted on past 365 |
| `nbplantes`, `culturean`, `codesimul` | how many crops, which year the harvest falls in |

One reader per file kind, under `src/modfilegen/Importer/SticsImporter/`:
`workspace`, `climate`, `soil`, `initial`, `technical`, `station`,
`plant`, plus `parameters` for the three constructions `sols.xml`,
`*_sta.xml`, `*_tec.xml` and `*_plt.xml` share — `<param nom>`,
`<option nomParam choix>`, and a table of `<colonne nom>` rows.
`*_ini.xml` has a vocabulary of its own.

## 2. Intercropping is in the file; succession is not

**Intercropping** is stated plainly: `nbplantes` is 2 and the second
`<plante dominance="2">` names real files instead of `null`. It becomes a
second `PlantOrder` of the same season. Beware the padding: a
single-crop USM still carries a second block with every file `null`, and
counting it would make every USM an intercrop.

**Succession is nowhere.** There is no `codesuite` in `usms.xml` — the
text form has one in `new_travail.usm` and the XML form dropped it — and
no other file of a workspace records the chain: searching a whole
JavaSTICS installation for `demo_Wheat1` finds it in `usms.xml` and in
the GUI's own log, nowhere else.

It is not inferable either, and that is the part worth stating because it
looks as though it should be. The three units of the documented
successive demo share a soil and a station over consecutive climate
years:

| USM | window | soil | climate |
|---|---|---|---|
| `demo_Wheat1` | 275–577 | solsoja | statio5j.1992 |
| `demo_BareSoil2` | 212–424 | solsoja | statio5j.1993 |
| `demo_maize3` | 60–320 | solsoja | statio5j.1994 |

`Miscanthus_2006` through `Miscanthus_2015` have **the same signature**
and are ten independent simulations of a perennial. No readable criterion
separates them, and reading ten independent years as one ten-season
rotation would change every one of them.

So every USM is imported as one simulation of one season, and a
succession is named: `--successive demo_Wheat1,demo_BareSoil2,demo_maize3`
makes one management of three `SeasonOrder` rows and one `SimUnitList`
spanning them. The chain is checked from `usms.xml` alone and before
anything is imported — one soil, one station, years that advance —
because a chain that cannot hold is a mistake in the request and not a
defect in the data.

`culturean` is not the chaining: it is 1 or 2 and says whether the
harvest falls in the sowing year or the next, which `datefin` over 365
already shows.

## 3. Every conversion inverts a writer

This is the rule that settled each one, rather than a reading of the
STICS documentation. The writers are under
`Converter/SticsV11Converter/`, and the fixture's runs validate their
output.

| STICS | MasterInput | the conversion |
|---|---|---|
| `argi`, `norg`, `pH`, `albedo`, `obstarac` | `clay`, `OrganicNStock`, `pH`, `albedo`, `SoilRDepth` | none |
| `epc` | `Ldown - Lup` | a thickness becomes cumulative depths |
| `DAF` | `bd` | none |
| `HCCF`, `HMINF` | `Wfc`, `Wwp` | **× bd**: gravimetric to volumetric |
| `CsurNsol` | `OrganicC` | **× the nitrogen stock**: carbon is not written as such |
| `Hinitf` | `WStockinit` | **a percentage of the layer's available water**, so reading it needs the soil |
| `NO3initf`, `NH4initf` | `Ninit`, `NH4initf` | none |
| the 13 climate columns | the `RAclimateD` columns of the same name | **none at all** |
| `densitesem` | `sdens` | none |
| `julapI`, `julapN`, `jultrav`, `julres` | `DIrrigation`, `Dferti`, `DSTill` | **minus the season's sowing day** |
| `variete` | `ListCultivars.CodCultivar` | an **index** into the plant file's varieties |

Two deserve their own line. The water contents are the trap: read
straight across, a field capacity would be wrong by the bulk density,
1.1 to 1.6 in this corpus — the same class of error as the fine-earth
correction of the DSSAT soil. And a climate file is a transcription: a
STICS daily line and a `RAclimateD` row hold the same thirteen numbers,
down to `Etppm`, `vapeurp` and `co2`, which is why a round-trip test
finds no difference over 366 days.

## 4. A file says "not set" by leaving a parameter's own bounds

`Block.within_bounds()` is the general form, and it matters twice:

- `CsurNsol` declares `min="8.0" max="20.0"` and **36 of 38** soils carry
  `0.0000`. Taken at face value, 36 soils would have an organic carbon of
  zero — a measurement where there was an absence. Four of those declare
  no bounds at all, so a non-positive ratio is refused on its own terms
  too, a quotient of two positive masses not being zero.
- `iplt0` declares `min="1" max="731"` and **11** technical files carry
  `999`: never sown. `sowingdate` is therefore null and `DHarvest`
  carries the window's own end day.

But `iplt0` 999 does not only mean bare soil, and reading it that way
cost 207 irrigations before a test caught it: nine of the eleven files
are the Miscanthus years, a perennial already established and irrigated
all the same. A season with no sowing keeps its operations, counted from
the window's own first day.

## 5. Two observation tables, decided by the unit

A phenology observation's value **is** a date: `ilevs 128` reads
"emerged on day 128". A series observation is a value **at** a date,
sometimes one per soil layer. One table would need a column that means
two things — which is what `dailyobs` was, holding a single phenology
date under a name that says the opposite.

Which is which is not a question of spelling. A JavaSTICS installation
declares 829 output variables in `config/outputs.csv` and 49 carry the
unit `julian day`; **16 are crop stages**. The others are
`date_irrigations(1..30)` and `day_cut`, which are management, and
`iflos_minus_150` / `iflos_plus_150`, which are derived windows. And
`inns` and `innsenes` have the shape `i...s` and are nitrogen stress
indices with the unit `innmin to 1`. A test rebuilds the list of 16 from
`config/outputs.csv` so it cannot drift from the model.

`<fobs>` is per plant, so an intercrop observes its two crops
separately, and both tables are keyed by simulation, plant and season.

## 6. What is shared stays shared

A soil and a station are stored once however many USMs use them: 32
soils and 31 stations serve the 48 USMs of `example`, and a station-year
of weather is written once however many seasons read it — a succession's
seasons overlap by construction, `demo_Wheat1` running 1992 into 1993 and
`demo_BareSoil2` 1993 into 1994. Namespacing them per USM would lose the
fact that they are one, and leave `repository` nothing to compare when a
later import disagrees.

Identity is otherwise the USM's own name, which `usms.xml` already keys
by and which JavaSTICS will not let repeat. The plant is part of every
policy key — `<usm>_MI1` — because an intercrop's two crops have a
technical file each: keyed without it, `intercrop_pea_barley` produced
two residue policies under one key and was the only one of the 48 USMs
refused. It is in every key and not only an intercrop's, a key that
changes shape with the data being one nobody can look up.

## 7. Corpus figures, measured

JavaSTICS v11 `example`, read and imported whole:

| | |
|---|---|
| USMs | 48, one of them an intercrop, 19 crossing the year |
| climate files | 55, 31 stations, 17 250 days, nothing unparseable |
| soils | 38, 1 to 5 layers, 3 with a usable C:N ratio |
| initialisation files | 48, read against their own soils, 30 padding horizons |
| technical files | 48, 538 dated operations, all in julian days |
| stations | 31, latitudes −35 to 51 |
| observation files | 42, 4 phenology and 2074 series over 48 variables |
| imported | 48 USMs, 49 crop-seasons, 388 irrigations |

## 8. What is left

Recorded in `TODO.md`:

- **A sowing-less season's operations have no calendar date on the way
  back out.** The export rebuilds a date as `sowingdate + offset` and
  such a season stores a null `sowingdate`. The same question was settled
  once for a DSSAT fallow, where `DHarvest` carries the harvest's own day
  of year; the STICS side needs the same decision. This is the one thing
  between the import and `agriscale run`.
- `cutting` and `thinning` are read and not mapped: MasterInput has no
  table for a mowing or a thinning.
- `agriscale run --model stics` has never been pointed at an imported
  workspace, only at the fixture.
