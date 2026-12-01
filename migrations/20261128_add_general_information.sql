-- The provenance of an imported experiment.
--
-- One MasterInput holds many experiments, so the thing that identifies an
-- experiment has to be stored, and *EXP.DETAILS cannot be it: across the
-- 300 X files of dssat-csm-data, four declared codes are shared by two
-- files each and five files disagree with their own name, because a file
-- copied to start a new experiment keeps the original's header. The key is
-- therefore <stem><crop> from the FILE NAME -- BRPI0202 + MZ -- which
-- gives 300 distinct keys over 300 files. The declared code is kept as
-- data so the mismatch can be reported rather than obeyed.
--
-- Nothing here enters a simulation; all of it is what makes a simulation
-- citable. See docs/dssat_import_architecture.md section 11.

CREATE TABLE IF NOT EXISTS GeneralInformation (
    idExperiment  TEXT PRIMARY KEY,
    declared_code TEXT,
    title         TEXT,
    people        TEXT,
    address       TEXT,
    site          TEXT,
    notes         TEXT,
    parea REAL, prno REAL, plen REAL, pldr REAL, plsp REAL, play REAL,
    harea REAL, hrno REAL, hlen REAL, harm REAL,
    source_file   TEXT,
    imported_at   TEXT
);

-- A simulation belongs to the experiment it was imported from, or to none.
-- One experiment to many simulations and never many to many, so a column
-- and not a junction table. Nullable, because "no declared provenance" is
-- the truthful value for a simulation nobody imported.
ALTER TABLE SimUnitList ADD COLUMN idExperiment TEXT
    REFERENCES GeneralInformation (idExperiment);

CREATE INDEX IF NOT EXISTS idx_simunitlist_experiment
ON SimUnitList (idExperiment);
