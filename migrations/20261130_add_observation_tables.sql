-- Observations read from a model workspace, split by what they measure.
--
-- The two are different in kind, and one table would need a column that
-- means two things. A **phenology** observation's value *is* a date: STICS
-- writes `ilevs 128` for "emerged on day 128". A **series** observation is
-- a value *at* a date: `lai(n) 2.4` on day 128, sometimes one per soil
-- layer. Storing a stage as a series row would put a day of year in a
-- column of leaf area indices.
--
-- Which is which is not a question of spelling. STICS declares 829 output
-- variables in `config/outputs.csv` and 49 carry the unit `julian day`;
-- 16 of those are crop stages, the rest being `date_irrigations(1..30)`
-- and `day_cut`, which are management, and `iflos_minus_150` /
-- `iflos_plus_150`, which are derived windows. And `inns` and `innsenes`
-- look like stages by name -- `i...s` -- while their unit is `innmin to 1`:
-- they are nitrogen stress indices. The unit decides, never the name.
--
-- Both are keyed by the simulation, the plant and the season, because an
-- intercrop observes two plants separately (STICS gives each `<plante>`
-- its own `fobs` file) and a rotation observes each season.
--
-- This generalises `dailyobs`, which holds one phenology date --
-- `maturitydate` -- under a name that says the opposite, and which the
-- STICS .obs writer still reads. Moving that writer onto PhenologyObs is
-- a separate step; the two coexist until then.

CREATE TABLE IF NOT EXISTS PhenologyObs (
    idsim       TEXT    NOT NULL,
    PlantOrder  INTEGER NOT NULL DEFAULT 1,   -- 1 dominant, 2 dominated
    SeasonOrder INTEGER NOT NULL DEFAULT 1,
    Stage       TEXT    NOT NULL,             -- ilevs, iamfs, imats, irecs...
    obs_year    INTEGER,
    DOY         INTEGER,                      -- as the file gives it
    obs_date    TEXT,                         -- the calendar date it resolves to
    source_file TEXT,
    PRIMARY KEY (idsim, PlantOrder, SeasonOrder, Stage)
);

CREATE TABLE IF NOT EXISTS ObservationSeries (
    idsim       TEXT    NOT NULL,
    PlantOrder  INTEGER NOT NULL DEFAULT 1,
    SeasonOrder INTEGER NOT NULL DEFAULT 1,
    Variable    TEXT    NOT NULL,             -- lai, masec, HR, AZnit...
    -- The (n) of HR(1), and 0 for a variable that has none. Zero rather
    -- than NULL so that the primary key holds: SQLite treats two NULLs as
    -- distinct, which would let the same measurement in twice.
    LayerIndex  INTEGER NOT NULL DEFAULT 0,
    obs_year    INTEGER NOT NULL,
    DOY         INTEGER NOT NULL,
    obs_date    TEXT    NOT NULL,
    Value       REAL,
    source_file TEXT,
    PRIMARY KEY (idsim, PlantOrder, SeasonOrder, Variable, LayerIndex, obs_date)
);

CREATE INDEX IF NOT EXISTS idx_phenology_obs_idsim ON PhenologyObs (idsim);
CREATE INDEX IF NOT EXISTS idx_observation_series_idsim
ON ObservationSeries (idsim, Variable);
