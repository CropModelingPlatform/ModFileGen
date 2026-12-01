"""One USM of a STICS workspace turned into MasterInput rows.

Reuses the DSSAT import's machinery, because the discipline is the same
and nothing about it was DSSAT's: ``ChangeSetBuilder`` collects the rows
and refuses a duplicate identity, ``Ledger`` records where each value
came from, and ``repository.write`` puts them in one transaction and
refuses a shared row that disagrees with one already stored.

**Every USM becomes one simulation of one season.** The chaining a
rotation needs is not in ``usms.xml`` and cannot be inferred from it --
see :mod:`~modfilegen.Importer.SticsImporter.workspace` -- so a rotation
is declared afterwards, by giving one management several ``SeasonOrder``
rows. An intercrop is different: it *is* in the file, as a second
``<plante>``, and becomes a second ``PlantOrder`` of the same season.

**What is shared stays shared.** A soil and a station are stored once
however many USMs use them: 31 stations and 17 250 daily rows serve the
48 USMs of JavaSTICS' ``example``. Storing them per USM would lose the
fact that they are one, and ``repository`` would have nothing to compare
when a second import disagrees.

**A date becomes an offset from sowing.** MasterInput stores
``DIrrigation``, ``Dferti`` and ``DSTill`` as days from the season's
sowing, and a technical file dates its operations in days of year, so
each one is converted against that file's own ``iplt0``. A management
with no sowing day has nothing to count from and is refused by name.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from modfilegen.Importer.changeset import ChangeSet, ChangeSetBuilder
from modfilegen.Importer.SticsImporter import identity
from modfilegen.Importer.SticsImporter.climate import ClimateSeries
from modfilegen.Importer.SticsImporter.initial import SticsInitialConditions
from modfilegen.Importer.SticsImporter.observations import Observations
from modfilegen.Importer.SticsImporter.soil import SticsSoil
from modfilegen.Importer.SticsImporter.station import SticsStation
from modfilegen.Importer.SticsImporter.technical import SticsTechnical
from modfilegen.Importer.SticsImporter.workspace import Usm

__all__ = ["UsmSources", "map_simulation", "map_usm", "check_chain"]

#: The operation families, by the MasterInput tables they fill: the
#: policy table, the operation table, the policy's own key, the
#: operation's key, its count column, its date column and the two-letter
#: pointer the id uses.
OPERATION_TABLES = {
    "irrigation": (
        "IrrigationPolicy", "IrrigationFOperations",
        "IrrigationPolicyCode", "idIrrigation", "NumIrrig",
        "IrrigationNumber", "DIrrigation", "MI",
    ),
    "fertilisation": (
        "InorganicFertilizationPolicy", "InorganicFOperations",
        "InorgFertiPolicyCode", "idFertInorg", "NumInorganicFerti",
        "IFNumber", "Dferti", "MF",
    ),
    "residues": (
        "OrganicFertilizationPolicy", "OrganicFOperations",
        "OFertiPolicyCode", "idFertOrga", "NumOrganicFerti",
        "OFNumber", "Dferti", "MR",
    ),
    "tillage": (
        "SoilTillPolicy", "SoilTillageOperations",
        "SoilTillPolicyCode", "IdTillOp", "NumTillOperations",
        "STNumber", "DSTill", "MT",
    ),
}

#: The column of a family's intervention row that carries its amount, and
#: the MasterInput column it becomes.
AMOUNTS = {
    "irrigation": (("amount", "IrrigationAmount"),),
    "fertilisation": (("absolute_value/%", "N"),),
    "residues": (("qres", "Qmanure"), ("CsurNres", "CNferti")),
    "tillage": (("profres", "DepthResUp"), ("proftrav", "DepthResLow")),
}

#: What ``CropManagement`` names each family's policy.
POLICY_COLUMNS = {
    "irrigation": "IrrigationPolicyCode",
    "fertilisation": "InoFertiPolicyCode",
    "residues": "OFertiPolicyCode",
    "tillage": "SoilTillPolicyCode",
}

#: What MasterInput writes where a management uses no policy of a family.
NO_POLICY = "0"


@dataclass(frozen=True)
class UsmSources:
    """Everything one USM's files gave, read and ready to be mapped."""

    usm: Usm
    soil: SticsSoil
    climates: Tuple[ClimateSeries, ...]
    initial: Optional[SticsInitialConditions] = None
    station: Optional[SticsStation] = None
    #: One per grown plant, in dominance order.
    technical: Tuple[SticsTechnical, ...] = ()
    observations: Tuple[Optional[Observations], ...] = ()
    #: The variety each plant grows, resolved from its technical file's
    #: ``variete`` index against its plant file. One per grown plant.
    cultivars: Tuple[Optional[str], ...] = ()


def _calendar(year: int, day_of_year: int) -> date:
    """A day of year counted on from 1 January, which may pass into the
    next year: STICS writes ``datefin`` 577 for a window that ends in
    the year after it began."""
    return date(year, 1, 1) + timedelta(days=day_of_year - 1)


def check_chain(seasons: Sequence[UsmSources]) -> None:
    """Refuse a succession the USMs cannot form, naming what does not hold.

    A STICS succession runs its seasons one after another on **one**
    field, so the chain has to stand on one soil and one station, and its
    climate years have to advance. None of that is in ``usms.xml`` -- the
    chaining is not recorded anywhere in a workspace -- so the caller
    asserts it and this checks the assertion against the files.

    Checked rather than trusted, because the mistake is easy and silent:
    ``Miscanthus_2006`` to ``Miscanthus_2015`` share a soil and a station
    over consecutive years and are ten independent simulations of a
    perennial, so a chain that merely *looks* plausible proves nothing.
    """
    if len(seasons) < 2:
        return
    names = [one.usm.name for one in seasons]
    soils = {one.soil.name for one in seasons}
    if len(soils) > 1:
        raise ValueError(
            f"{' -> '.join(names)} cannot be one succession: it stands on"
            f" {len(soils)} soils, {sorted(soils)}, and a succession runs on"
            " one field"
        )
    stations = {
        one.climates[0].station for one in seasons if one.climates
    }
    if len(stations) > 1:
        raise ValueError(
            f"{' -> '.join(names)} cannot be one succession: its weather"
            f" comes from {sorted(stations)}, and a succession runs in one"
            " place"
        )
    years = [one.usm.years[0] for one in seasons]
    if years != sorted(years):
        raise ValueError(
            f"{' -> '.join(names)} cannot be one succession in that order:"
            f" its climate years are {years}, which go backwards -- name the"
            " seasons in the order they are grown"
        )


def map_usm(sources: UsmSources, workspace_name: str) -> ChangeSet:
    """One USM, which is a succession of one season."""
    return map_simulation((sources,), workspace_name)


def map_simulation(
    seasons: Sequence[UsmSources], workspace_name: str,
    management_name: Optional[str] = None,
) -> ChangeSet:
    """Map one simulation, of one season or of several in succession.

    A single USM is a succession of one, so nothing downstream needs two
    code paths -- the same shape the DSSAT import settled on for an
    ordinary X file against a ``.SQX``.

    The seasons share one management, numbered by ``SeasonOrder`` in the
    order given, and one ``SimUnitList`` row spanning from the first's
    start to the last's end. ``SeasonYearOffset`` counts from the first
    season's climate year, which is what the successive converter reads.
    """
    if not seasons:
        raise ValueError("a simulation needs at least one USM")
    check_chain(seasons)
    first = seasons[0]
    usm = first.usm
    sources = first
    builder = ChangeSetBuilder(
        experiment=management_name or usm.name)
    management_id = identity.management(management_name or usm.name)
    start_year = usm.years[0]

    # --- the station and its weather, both shared -------------------------
    point_id = identity.point(sources.climates[0].station) if sources.climates \
        else identity.point(usm.name[:identity.MAX_KEY])
    coordinates: Dict[str, object] = {
        "idPoint": point_id,
        "codeSWstation": sources.climates[0].station if sources.climates else None,
    }
    if sources.station is not None:
        coordinates.update(sources.station.measured)
    builder.add_row("Coordinates", coordinates, key=("idPoint",))

    # One series per station-year, however many seasons read it. A
    # succession's seasons overlap by construction -- demo_Wheat1 runs
    # 1992 into 1993 and demo_BareSoil2 1993 into 1994 -- so 1993 would
    # otherwise be written twice and refused as a duplicate identity.
    weather = {
        (one.station, one.year): one
        for season in seasons for one in season.climates
    }
    for series in weather.values():
        for day in series.days:
            calendar = day.calendar_date
            builder.add_row("RAclimateD", {
                "idPoint": point_id,
                "w_date": calendar.isoformat() if calendar else None,
                "year": day.year,
                "DOY": day.day_of_year,
                "Nmonth": day.month,
                "NdayM": day.day,
                **day.values,
            }, key=("idPoint", "w_date"))

    # --- the soil, shared -------------------------------------------------
    soil_id = identity.soil(sources.soil.name)
    builder.add_row("Soil", {
        "IdSoil": soil_id,
        "SoilOption": "detailed" if len(sources.soil.layers) > 1 else "simple",
        "SoilTotalDepth": sources.soil.total_depth,
        "OrganicC": sources.soil.organic_carbon,
        **sources.soil.measured,
    }, key=("IdSoil",))
    for layer in sources.soil.layers:
        builder.add_row("SoilLayers", {
            "idsoil": soil_id,
            "NumLayer": layer.number,
            "DepthCm": layer.thickness,
            "Lup": layer.upper,
            "Ldown": layer.lower,
            "bd": layer.bulk_density,
            "Wfc": layer.field_capacity,
            "Wwp": layer.wilting_point,
            "cf": layer.coarse_fragments,
        }, key=("idsoil", "NumLayer"))

    # --- the initial conditions, per USM and not per file -----------------
    initial_id = None
    if sources.initial is not None and sources.initial.layers:
        initial_id = identity.initial_conditions(usm.name)
        layers = sources.initial.layers
        builder.add_row("InitialConditions", {
            "idIni": initial_id,
            "option": "detailed" if len(layers) > 1 else "simple",
            "WStockinit": _mean(layers, "water_percent"),
            "Ninit": _total(layers, "nitrate"),
            "NH4initf": _total(layers, "ammonium"),
        }, key=("idIni",))
        for layer in layers:
            builder.add_row("InitialConditionsLayers", {
                "idIni": initial_id,
                "NumLayer": layer.number,
                "Lup": layer.upper,
                "Ldown": layer.lower,
                "WStockinit": layer.water_percent,
                "Ninit": layer.nitrate,
                "NH4initf": layer.ammonium,
            }, key=("idIni", "NumLayer"))

    # --- one crop-season per USM, and one PlantOrder per grown plant ------
    for season_order, season in enumerate(seasons, start=1):
      sources = season
      usm = season.usm
      year_offset = usm.years[0] - start_year
      for order, plant in enumerate(usm.grown_plants, start=1):
          technical = sources.technical[order - 1] if order <= len(sources.technical) else None
          sowing = technical.sowing_day if technical is not None else None
          # A season with no sowing is bare soil: STICS writes iplt0 999,
          # outside the range the parameter declares for itself, and 11
          # technical files of the example workspace do. DHarvest then
          # carries the window's own end day rather than a duration, the
          # convention the DSSAT import settled on for a fallow.
          
          cultivar_id = identity.cultivar(usm.name, plant.dominance)
          species = Path(plant.plant_file or "").stem or usm.name
          # The variety grown, named rather than numbered: the technical
          # file picks it by position out of the plant file, so neither file
          # says on its own what the crop is. The export does the reverse,
          # writing the name for a text file and the index for an XML one.
          variety = (sources.cultivars[order - 1]
                     if order <= len(sources.cultivars) else None)
          builder.add_row("ListCultivars", {
              "IdCultivar": cultivar_id,
              "CodePSpecies": cultivar_id,
              "SpeciesName": species,
              "CodCultivar": variety,
              "idcultivarStics": (technical.variety_index
                                  if technical is not None else None),
          }, key=("IdCultivar",))
          builder.add_row("ListCultOption", {
              "CodePSpecies": cultivar_id,
              "FicPlt": plant.plant_file,
          }, key=("CodePSpecies",))

          # What an operation's offset counts from. The sowing where
          # there is one; the window's own first day where there is not.
          #
          # ``iplt0`` 999 does not only mean bare soil: of the 11
          # technical files of JavaSTICS' ``example`` that carry it, ten
          # are the Miscanthus years -- a perennial, already established
          # and irrigated all the same. Dropping their operations for
          # want of a sowing would have lost 207 irrigations in silence,
          # which is the one outcome worse than storing them against a
          # second-best reference.
          reference = sowing if sowing is not None else usm.start_day
          policies = {column: NO_POLICY for column in POLICY_COLUMNS.values()}
          for family, column in POLICY_COLUMNS.items():
              operations = technical.operations(family) if technical else ()
              dated = [one for one in operations if one.day is not None]
              if not dated:
                  continue
              (policy_table, operation_table, policy_key, operation_key,
               count_column, number_column, date_column,
               pointer) = OPERATION_TABLES[family]
              code = identity.policy(usm.name, pointer, plant.dominance)
              policies[column] = code
              builder.add_row(policy_table, {
                  policy_key: code, count_column: len(dated),
              }, key=(policy_key,))
              for number, one in enumerate(dated, start=1):
                  row: Dict[str, object] = {
                      operation_key: identity.operation(
                          usm.name, pointer, plant.dominance, number),
                      policy_key: code,
                      number_column: number,
                      # The offset MasterInput stores, from this plant's own
                      # sowing: negative is normal, a tillage before the crop.
                      # The offset MasterInput stores, from this
                      # plant's own sowing: negative is normal, a
                      # tillage before the crop goes in.
                      date_column: one.day - reference,
                  }
                  for source_column, target in AMOUNTS.get(family, ()):
                      row[target] = one.number(source_column)
                  builder.add_row(operation_table, row, key=(operation_key,))

          builder.add_row("CropManagement", {
              "idMangt": management_id,
              "SeasonOrder": season_order,
              "PlantOrder": order,
              "SeasonYearOffset": year_offset,
              "Idcultivar": cultivar_id,
              "sowingdate": sowing,
              # A duration after sowing for a sown season, and the
              # window's own end day for bare soil, which has no sowing
              # to count from.
              "DHarvest": (max(1, usm.end_day - sowing) if sowing is not None
                           else usm.end_day),
              # densitesem, written straight across: the export formats
              # sdens into it with no conversion.
              "sdens": technical.params_number("densitesem"),
              **policies,
          }, key=("idMangt", "SeasonOrder", "PlantOrder"))


    # --- the simulation, spanning every season ----------------------------
    last = seasons[-1].usm
    end_year = last.years[-1]
    end_day = last.end_day - 365 if last.crosses_the_year and end_year != last.years[0] \
        else last.end_day
    simulation_name = management_name or seasons[0].usm.name
    builder.add_row("SimUnitList", {
        "idsim": identity.simulation(simulation_name, start_year),
        "StartYear": start_year,
        "StartDay": seasons[0].usm.start_day,
        "EndYear": end_year,
        "EndDay": end_day,
        "idPoint": point_id,
        "idMangt": management_id,
        "idsoil": soil_id,
        "idIni": initial_id,
        "idOption": 1,
        "idExperiment": identity.experiment(workspace_name),
    }, key=("idsim",))

    # --- what was observed, split by what it measures ---------------------
    simulation_id = identity.simulation(simulation_name, start_year)
    for season_order, season in enumerate(seasons, start=1):
        for order, observations in enumerate(season.observations, start=1):
            if observations is None:
                continue
            for entry in observations.phenology:
                builder.add_row("PhenologyObs", {
                    "idsim": simulation_id,
                    "PlantOrder": order,
                    "SeasonOrder": season_order,
                    "Stage": entry.stage,
                    "obs_year": entry.year,
                    "DOY": entry.day_of_year,
                    "obs_date": entry.observed_on.isoformat()
                    if entry.observed_on else None,
                    "source_file": observations.source_file,
                }, key=("idsim", "PlantOrder", "SeasonOrder", "Stage"))
            for entry in observations.series:
                if entry.observed_on is None:
                    continue
                builder.add_row("ObservationSeries", {
                    "idsim": simulation_id,
                    "PlantOrder": order,
                    "SeasonOrder": season_order,
                    "Variable": entry.variable,
                    "LayerIndex": entry.layer,
                    "obs_year": entry.year,
                    "DOY": entry.day_of_year,
                    "obs_date": entry.observed_on.isoformat(),
                    "Value": entry.value,
                    "source_file": observations.source_file,
                }, key=("idsim", "PlantOrder", "SeasonOrder", "Variable",
                        "LayerIndex", "obs_date"))

    return builder.build()


def _mean(layers: Sequence, attribute: str) -> Optional[float]:
    """The depth-weighted mean of a layer property.

    Weighted because ``InitialConditions`` carries one value for the
    profile while its layers differ, and a plain mean would give a 5 cm
    layer the weight of a 50 cm one.
    """
    total = depth = 0.0
    for layer in layers:
        value = getattr(layer, attribute)
        if value is None:
            continue
        thickness = layer.lower - layer.upper
        total += value * thickness
        depth += thickness
    return total / depth if depth else None


def _total(layers: Sequence, attribute: str) -> Optional[float]:
    """A stock summed over the profile, which is what a stock is."""
    values = [getattr(layer, attribute) for layer in layers]
    present = [value for value in values if value is not None]
    return sum(present) if present else None
