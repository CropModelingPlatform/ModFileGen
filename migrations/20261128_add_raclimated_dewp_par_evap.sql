-- Three daily weather columns DSSAT writes and MasterInput could not hold.
--
-- Why. A DSSAT .WTH may carry DEWP, PAR and EVAP, and nearly half the
-- dssat-csm-data corpus does: counted over its 1049 weather files, DEWP
-- appears in 448, PAR in 413 and EVAP in 235. None of the three had a
-- column here, and the absence is not benign -- DSSAT computes those
-- quantities internally when a file does not supply them, so a weather
-- file regenerated without them changes the run. An import that dropped
-- them silently would make a round trip report a difference whose cause
-- was the import itself.
--
-- What each one is, defined as the quantity DSSAT's own column holds, so
-- that no conversion is needed in either direction:
--
--   dewp   dew point temperature, degC     (.WTH column DEWP)
--   par    photosynthetically active radiation, as DSSAT writes it (PAR)
--   evap   pan evaporation, mm/day         (.WTH column EVAP)
--
-- Why not reuse what is there. Etppm is a reference evapotranspiration,
-- which is not pan evaporation: STICS and CELSIUS read Etppm and would be
-- given a different quantity. PAR has no equivalent at all. Dew point now
-- joins Tdewmin, Tdewmax and vapeurp as a fourth way of recording
-- humidity, which is one more than anybody would design -- but the DSSAT
-- file holds a dew point, and this schema's rule is to store what the file
-- holds rather than a derived form of it.
--
-- No conversion, and no change to any existing simulation. The DSSAT
-- weather writer already reads these three names and already falls back
-- when they are empty: dewp, else the mean of Tdewmin and Tdewmax, else a
-- blank field. Those branches were simply unreachable. Every existing row
-- gets NULL, which is what the writer treats as absent, so the generated
-- files are unchanged until somebody supplies a value.

ALTER TABLE RAclimateD ADD COLUMN dewp REAL;
ALTER TABLE RAclimateD ADD COLUMN par REAL;
ALTER TABLE RAclimateD ADD COLUMN evap REAL;
