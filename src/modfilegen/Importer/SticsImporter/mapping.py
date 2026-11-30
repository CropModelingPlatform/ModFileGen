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

__all__ = ["UsmSources", "map_usm"]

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


def _calendar(year: int, day_of_year: int) -> date:
    """A day of year counted on from 1 January, which may pass into the
    next year: STICS writes ``datefin`` 577 for a window that ends in
    the year after it began."""
    return date(year, 1, 1) + timedelta(days=day_of_year - 1)


def map_usm(sources: UsmSources, workspace_name: str) -> ChangeSet:
    """Map one USM into the rows MasterInput needs for it."""
    usm = sources.usm
    builder = ChangeSetBuilder(experiment=usm.name)
    management_id = identity.management(usm.name)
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

    for series in sources.climates:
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

    # --- one crop-season per grown plant ----------------------------------
    for order, plant in enumerate(usm.grown_plants, start=1):
        technical = sources.technical[order - 1] if order <= len(sources.technical) else None
        sowing = technical.sowing_day if technical is not None else None
        if sowing is None:
            raise ValueError(
                f"{usm.name}: plant {order} has no iplt0, and MasterInput"
                " stores every operation as an offset from sowing, so there"
                " is nothing to count from"
            )
        cultivar_id = identity.cultivar(usm.name, plant.dominance)
        builder.add_row("ListCultivars", {
            "IdCultivar": cultivar_id,
            "CodePSpecies": cultivar_id,
            "SpeciesName": Path(plant.plant_file or "").stem or usm.name,
            "idcultivarStics": Path(plant.plant_file or "").stem or None,
        }, key=("IdCultivar",))
        builder.add_row("ListCultOption", {
            "CodePSpecies": cultivar_id,
            "FicPlt": plant.plant_file,
        }, key=("CodePSpecies",))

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
                    date_column: one.day - sowing,
                }
                for source_column, target in AMOUNTS.get(family, ()):
                    row[target] = one.number(source_column)
                builder.add_row(operation_table, row, key=(operation_key,))

        builder.add_row("CropManagement", {
            "idMangt": management_id,
            "SeasonOrder": 1,
            "PlantOrder": order,
            "SeasonYearOffset": 0,
            "Idcultivar": cultivar_id,
            "sowingdate": sowing,
            "DHarvest": max(1, usm.end_day - sowing),
            **policies,
        }, key=("idMangt", "SeasonOrder", "PlantOrder"))

    # --- the simulation ---------------------------------------------------
    end_year = usm.years[-1]
    end_day = usm.end_day - 365 if usm.crosses_the_year and end_year != start_year \
        else usm.end_day
    builder.add_row("SimUnitList", {
        "idsim": identity.simulation(usm.name, start_year),
        "StartYear": start_year,
        "StartDay": usm.start_day,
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
    simulation_id = identity.simulation(usm.name, start_year)
    for order, observations in enumerate(sources.observations, start=1):
        if observations is None:
            continue
        for entry in observations.phenology:
            builder.add_row("PhenologyObs", {
                "idsim": simulation_id,
                "PlantOrder": order,
                "SeasonOrder": 1,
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
                "SeasonOrder": 1,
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
