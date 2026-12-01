# Test fixtures

The MasterInput test database is versioned as text and rebuilt for each test
session. Do not commit `.db` files here.

## Layout

```
fixtures/
  build_fixtures.py          export and rebuild script
  sources/
    masterinput/
      schema.sql             CREATE TABLE and CREATE INDEX of the input tables
      <Table>.csv            rows of each input table
    modelsdictionary/        ModelsDictionary, Variables table only
      schema.sql
      Variables.csv
    celsius_v32_template/    CELSIUS V32 model database used as template
      schema.sql
      <Table>.csv
```

The CELSIUS V32 template keeps its reference tables whole (cultivars,
species, stages, residues...). The converter empties and refills the
simulation tables and reads the first row of some of them as default values:
those tables keep only their first row, and the other simulation tables and
the output tables are stored empty. Converting the MasterInput fixture into
this reduced template gives the same database as with the full template.

Input tables and the empty standard `SummaryOutput` schema are stored.
Other output tables (`*DailyOutput`, `SticsProfile`) are created by converters.
Converters may extend `SummaryOutput` for additional output selections.

### Fixture migration — 2026-12-01

`migrations/20261201_add_empty_summary_output.sql` restores the standard
legacy `SummaryOutput` schema (34 columns) in fresh MasterInput databases.
`SummaryOutput.csv` contains its header only: no simulation results ship.
Input data and binary fixture databases are unchanged. The packaged content
digest is updated for this added empty table. Exporting an existing database
also emits this clean schema and excludes all previous output rows.

## CSV conventions

- UTF-8, comma separator, one header row, rows in the original rowid order.
- SQL `NULL` is written as the literal `NULL`. An empty field is an empty
  string, which is a different value.
- Floats are written with Python `repr`, so they round-trip exactly.

## Using the fixture in tests

`tests/conftest.py` provides four pytest fixtures:

- `masterinput_db`: the MasterInput database built once per session. Treat
  it as read-only.
- `masterinput_copy`: a private copy for a test that writes to the database.
- `modelsdictionary_db`: the ModelsDictionary built once per session, with
  only the `Variables` table that the converters read. Treat it as read-only.
- `celsius_v32_template_db`: the CELSIUS V32 template built once per session.
  Treat it as read-only; copy it before converting into it.

## Rebuilding a database by hand

```bash
python tests/fixtures/build_fixtures.py build --out /tmp/MasterInput.db
python tests/fixtures/build_fixtures.py build --fixture celsius_v32_template \
    --out /tmp/celsius_model_input.db
```

## Changing the fixture

Edit the CSV files, or `schema.sql` for a schema change, then run the tests.
Every change is then visible in the git diff, which documents the migration.

To regenerate all sources from a database instead:

```bash
python tests/fixtures/build_fixtures.py export --from path/to/MasterInput.db
```

This overwrites `schema.sql` and every CSV file.

## Provenance

| Date | Source | Change |
|---|---|---|
| 2026-10-03 | `tests/stics_successive/MasterInput.db` | Initial export of the 26 input tables. The rebuilt database is identical to the source in values, storage types, schema and indexes. |
| 2026-10-03 | `migrations/20260911_add_soil_ssat.sql` and `migrations/20261003_align_masterinput_with_lowinput_schema.sql` | Schema aligned with the reference input schema of `LowInput/blindphase_corrected/MasterInput.db`: `SeasonYearOffset` replaces `SowingYearOffset`, `Soil.Ssat`, `InitialConditions.option` (`simple`) and `NH4initf`, new `InitialConditionsLayers` and `dailyobs` tables (empty), `RAclimateD.rhum` as REAL plus `vapeurp` and `co2`. New values are NULL except `option`. |
| 2026-10-04 | MasterInput `ListCultivars` | `testcult` and `testcult2` map to the CELSIUS V32 cultivars `20.1` (maize OPV_BEOU) and `2.1` (peanut ara28-206). |
| 2026-10-04 | `tests/dssatsuccessive/celsius_model_input.db` | Initial export of the CELSIUS V32 template (24 tables, 81 cultivars), reduced as described above. |
| 2026-10-04 | `LowInput/blindphase_corrected/ModelsDictionaryArise.db` | Initial export of the `Variables` table (3069 rows); the other tables of that database are not read by the converters. |
| 2026-10-04 | MasterInput fertilisation scenario | Mineral policy `1` renamed `SCN_fert_min` (40 kg N/ha at sowing and +40 days) and organic policy `2` renamed `SCN_fert_org` (1000 and 500 kg manure buried 15 and 5 days before sowing); new single-maize management `FERT_MIN_ORG` using both, and simulation `5.925_6.025_2001_FERT_MIN_ORG_2` (2001, days 120 to 350). |
| 2026-10-23 | `migrations/20261023_add_coordinates_tav_amp.sql` | Optional `Coordinates.tav` and `Coordinates.amp` (degC), NULL in the fixture so the DSSAT weather converters use the ModelsDictionary defaults. |
| 2026-10-23 | `migrations/20261023_soil_parameter_overrides_numlayer.sql` | `SoilParameterOverrides.NumLayer` (0 = whole profile, 1..n = layer) added to the primary key; the existing `finert` override gets 0. |
| 2026-10-24 | MasterInput `SoilLayers` | `Ssat` empty strings replaced by NULL, the value the Ssat migration defines for an unknown layer saturation (an empty string made DSSAT fail on detailed soils). |
| 2026-10-24 | `migrations/20261024_add_soil_ssks.sql` | `Soil.Ssks` and `SoilLayers.Ssks` (cm/h), NULL in the fixture. |
| 2026-10-24 | `migrations/20261024_add_soil_drainfao.sql` | `Soil.DrainFAO` (FAO drainage class 1 to 7), NULL in the fixture. |
| 2026-10-24 | MasterInput `Soil` schema | `RunoffType` declared TEXT, like `RunoffTypes.RunoffType` (values unchanged). |
| 2026-11-26 | ModelsDictionary `Variables` | `sticsv11.station.zr` raised from 2.0 to 3.0 m (`defaultValueOtherSource`; domain 2.0 to 10.0). STICS refuses to run with exit 9 when `codeetp` is 3 (Shuttleworth-Wallace) and the weather measurement height is not above the crop: every maize plant file in the fixture has `hautmax` 2.5 m, so 2.0 m made the whole fixture unrunnable. 3.0 m clears the tallest crop; peanut is 0.65 m. |
| 2026-11-26 | MasterInput `ListCultivars`, `ListCultOption` | DSSAT genotype columns filled, so the fixture can run under DSSAT as well as STICS. `IdcultivarDssat` was NULL for both test cultivars, which made every DSSAT run fail formatting `INGENO`. `testcult` becomes `CU0850`, the only ARISE maize code present in both `MZCER047.CUL` and `MZCER048.CUL` (the 048 file carries one where 047 carries thirty); `testcult2` becomes `IB0001` (STARR), a stock DSSAT peanut, `PNGRO048.CUL` holding no ARISE entry. `ListCultOption.DSCROP` for `testcult2` was empty and becomes `GRO047`; with `CG` = `PN` that resolves to `PNGRO047` or `PNGRO048`, the suffix being derived from the requested version. The three association simulations stay in the fixture and are refused by DSSAT by design. |
| 2026-11-26 | MasterInput `CropManagementParameterOverrides` | `ROT_MAIZE_PEANUT_3Y` season 2 overrides `dssat.dssat_x_simulation_method.MEPHO` to `L`. DSSAT's photosynthesis method is `R` for a CERES maize and `C` or `L` for a CROPGRO legume, so the rotation's peanut season cannot share the maize seasons' `SIMULATION CONTROLS` block; the override makes the writer emit a block of its own with `SM` pointing at it. Season 2 is the peanut, which a test asserts. Without this row the multi-block path is only ever reached by hand. |
| 2026-11-30 | Fixture rebuild portability | REAL/DOUBLE/FLOAT CSV cells are converted with Python `float` before SQLite insertion. SQLite 3.46 otherwise rounds `RAclimateD.Etppm` CSV value `5.097422868953982` to the adjacent float `5.0974228689539824`. No CSV, schema or reference digest is changed; the rebuild now matches the shipped reference on both SQLite 3.46 and newer versions. NULL and empty strings remain distinct. |

The initial content covers: one point and one soil, years 2000 to 2002,
5 simulations, successive seasons, two-crop association, non-zero irrigation,
mineral and organic fertilisation (`FERT_MIN_ORG`), and parameter overrides by
management and by soil. The other managements use fertilisation policy `0`,
meaning no fertiliser input.
