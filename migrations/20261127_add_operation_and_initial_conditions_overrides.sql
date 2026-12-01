-- Two more override levels: one cultural operation, and one set of initial
-- conditions.
--
-- Why these two, and why now. The DSSAT X file carries values that belong to
-- a single application -- IROP, the irrigation method of one watering; FMCD,
-- FACD and FDEP, the material, the placement and the depth of one fertiliser
-- application -- and values that describe the state of the field before the
-- first season: PCR, ICDAT, ICRES, ICREN, ICRIP and ICRID. Neither has a
-- place to live. The existing levels are too coarse: a crop-season override
-- cannot say that the third watering of thirty used a different method, and
-- a soil override describes the soil, not the residue left on it in a given
-- year. docs/dssat_import_mapping.md routes the fields; these two tables are
-- what the routing was waiting for.
--
-- The rule stays the one the other three follow: store a value only when it
-- differs from the ModelsDictionary default, so the tables hold the delta
-- between an experiment and what the model usually does. An override names
-- the dictionary Champ, never the model file's column -- PRCROP, not PCR;
-- IDAYIC, not ICDAT.

-- OperationParameterOverrides -----------------------------------------------
--
-- idOperation is the operation's own identity in whichever operation table it
-- belongs to: IrrigationFOperations.idIrrigation,
-- InorganicFOperations.idFertInorg, OrganicFOperations.idFertOrga,
-- SoilTillageOperations.IdTillOp. There is no foreign key, because the
-- reference is polymorphic: TargetTable says which family the row is about
-- (dssat_x_irrigation_water_data, dssat_x_fertilizer, ...) and so which table
-- the id is to be read against. Ids need only be unique inside their family.
--
-- An operation is also reachable as (policy code, number) -- for irrigation,
-- (IrrigationPolicyCode, IrrigationNumber). That pair is the natural key, but
-- the single id is the one every operation table already carries, and it
-- keeps this table the same shape as PointParameterOverrides.

CREATE TABLE IF NOT EXISTS OperationParameterOverrides (
    idOperation TEXT NOT NULL,
    Model       TEXT NOT NULL,
    TargetTable TEXT NOT NULL,
    Parameter   TEXT NOT NULL,
    Value       TEXT NOT NULL,
    PRIMARY KEY (Model, TargetTable, Parameter, idOperation)
);

CREATE INDEX IF NOT EXISTS idx_operation_parameter_override_lookup
ON OperationParameterOverrides (Model, TargetTable, idOperation);

-- InitialConditionsParameterOverrides ---------------------------------------
--
-- Keyed by idIni alone, with no NumLayer. The per-layer initial values are
-- real columns already -- InitialConditionsLayers carries Lup, Ldown,
-- WStockinit, Ninit and NH4initf, which is what DSSAT's
-- dssat_x_initial_condition_data needs -- so the gap is only at the profile
-- level, in dssat_x_initial_condition.

CREATE TABLE IF NOT EXISTS InitialConditionsParameterOverrides (
    idIni       TEXT NOT NULL,
    Model       TEXT NOT NULL,
    TargetTable TEXT NOT NULL,
    Parameter   TEXT NOT NULL,
    Value       TEXT NOT NULL,
    PRIMARY KEY (Model, TargetTable, Parameter, idIni),
    FOREIGN KEY (idIni) REFERENCES InitialConditions (idIni)
);

CREATE INDEX IF NOT EXISTS idx_initial_conditions_override_lookup
ON InitialConditionsParameterOverrides (Model, TargetTable, idIni);
