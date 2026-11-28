"""An :class:`Experiment` turned into a :class:`ChangeSet`.

Where ``docs/dssat_import_mapping.md`` lives in code. This stage reads the
ModelsDictionary and nothing else; it writes nothing, so a refusal is never
a half-written database.

Three rules govern every line below.

**The delta rule.** A value goes to an override table only when it differs
from the resolved dictionary default -- :class:`DefaultOracle` decides, and
asks ``ParameterResolver`` so that the two directions cannot drift apart.

**The Champ rule.** An override names the ModelsDictionary ``Champ``, never
the model file's column. The map from one to the other is written out in
the ``*_CHAMPS`` tables here, which is the only place it exists for the
import.

**The coverage rule.** Every column any parser read must end in one of the
four :class:`Coverage` states. :meth:`ChangeSetBuilder.build` refuses an
import that read a column it never declared, so a rule that quietly
ignores half its section is impossible.

The order of the rules is not the file's order: ``SLCF`` is the context the
five fine-earth inverses need, and the sowing date is the context the dated
operations need (architecture, section 7). It is a small dependency order,
and it is the order they are called in below.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

from modfilegen.Importer.DssatImporter import conversions as cv
from modfilegen.Importer.DssatImporter import experiment as ex
from modfilegen.Importer.DssatImporter import identity
from modfilegen.Importer.DssatImporter.defaults import DefaultOracle
from modfilegen.Importer.changeset import ChangeSetBuilder, OverrideLevel
from modfilegen.Importer.provenance import (
    Conversion,
    Coverage,
    Origin,
    Sourced,
)

__all__ = ["MODEL", "map_experiment", "CHAMPS", "DROPPED"]

MODEL = "dssat"

#: ``{(target table, file column): Champ}`` -- the Champ rule, written out.
#: The file's column is on the left because that is what a parser hands
#: over; the dictionary's Champ is what the row must name.
CHAMPS: Mapping[Tuple[str, str], str] = {
    ("dssat_x_planting_detail", "PLRS"): "ROWSPC",
    ("dssat_x_planting_detail", "PLDP"): "SDEPHT",
    ("dssat_x_planting_detail", "PPOE"): "PLTPOP",
    ("dssat_x_planting_detail", "PLME"): "PLME",
    ("dssat_x_planting_detail", "PLDS"): "PLDS",
    ("dssat_x_planting_detail", "PLRD"): "AZIR",
    ("dssat_x_initial_condition", "PCR"): "PRCROP",
    ("dssat_x_initial_condition", "ICDAT"): "IDAYIC",
    ("dssat_x_initial_condition", "ICRES"): "ICRES",
    ("dssat_x_initial_condition", "ICREN"): "ICREN",
    ("dssat_x_initial_condition", "ICRIP"): "ICRIP",
    ("dssat_x_initial_condition", "ICRID"): "ICRID",
    ("dssat_x_initial_condition", "ICRT"): "WRESR",
    ("dssat_x_initial_condition", "ICND"): "WRESND",
    ("dssat_x_initial_condition", "ICRN"): "EFINOC",
    ("dssat_x_initial_condition", "ICRE"): "EFNFIX",
    ("dssat_x_initial_condition", "ICWD"): "ICWD",
    ("dssat_x_initial_condition", "ICREP"): "ICREP",
    ("dssat_x_irrigation_water_data", "IROP"): "IRRCOD",
    ("dssat_x_fertilizer", "FMCD"): "IFTYPE",
    ("dssat_x_fertilizer", "FACD"): "FERCOD",
    ("dssat_x_fertilizer", "FDEP"): "DFERT",
    ("dssat_weather_site", "TAV"): "tav",
    ("dssat_weather_site", "AMP"): "amp",
    ("dssat_weather_site", "REFHT"): "refht",
    ("dssat_weather_site", "WNDHT"): "wndht",
}

#: The ``*SIMULATION CONTROLS`` columns, with the table each belongs to.
#: DSSAT writes them as one block and the export as five tables.
CONTROL_CHAMPS: Mapping[str, Tuple[str, str]] = {
    "NYERS": ("dssat_x_simulation_general", "NYRS"),
    "RSEED": ("dssat_x_simulation_general", "RSEED"),
    "WATER": ("dssat_x_simulation_option", "ISWWAT"),
    "NITRO": ("dssat_x_simulation_option", "ISWNIT"),
    "SYMBI": ("dssat_x_simulation_option", "ISWSYM"),
    "PHOSP": ("dssat_x_simulation_option", "ISWPHO"),
    "POTAS": ("dssat_x_simulation_option", "ISWPOT"),
    "DISES": ("dssat_x_simulation_option", "ISWDIS"),
    "CHEM": ("dssat_x_simulation_option", "ISCHEM"),
    "TILL": ("dssat_x_simulation_option", "ISTILL"),
    "CO2": ("dssat_x_simulation_option", "ISCO2"),
    "WTHER": ("dssat_x_simulation_method", "MEWTH"),
    "INCON": ("dssat_x_simulation_method", "MESIC"),
    "LIGHT": ("dssat_x_simulation_method", "MELI"),
    "EVAPO": ("dssat_x_simulation_method", "MEEVP"),
    "INFIL": ("dssat_x_simulation_method", "MEINF"),
    "PHOTO": ("dssat_x_simulation_method", "MEPHO"),
    "HYDRO": ("dssat_x_simulation_method", "HYDRO"),
    "NSWIT": ("dssat_x_simulation_method", "NSWIT"),
    "MESOM": ("dssat_x_simulation_method", "MESOM"),
    "MESEV": ("dssat_x_simulation_method", "MESEV"),
    "MESOL": ("dssat_x_simulation_method", "MESOL"),
    "PLANT": ("dssat_x_simulation_management", "IPLTI"),
    "IRRIG": ("dssat_x_simulation_management", "IIRRI"),
    "FERTI": ("dssat_x_simulation_management", "IFERI"),
    "RESID": ("dssat_x_simulation_management", "IRESI"),
    "HARVS": ("dssat_x_simulation_management", "IHARI"),
}

#: Columns read on purpose and not stored, with the reason the coverage
#: report gives for each.
DROPPED: Mapping[str, str] = {
    "*CHEMICAL APPLICATIONS": "MasterInput has no chemical applications",
    "*ENVIRONMENT MODIFICATIONS": "MasterInput has no environment modifications",
}


def _text(level: Optional[ex.Level], column: str) -> Optional[Sourced]:
    """The sourced value of a column, or ``None`` when it says nothing."""
    if level is None or column not in level:
        return None
    return level[column]


def _number(level: Optional[ex.Level], column: str) -> Optional[float]:
    if level is None:
        return None
    value = level.get(column)
    if value is None:
        return None
    try:
        return float(str(value).strip())
    except ValueError:
        return None


class _Mapper:
    """Builds one experiment's change set. One instance, one experiment."""

    def __init__(self, experiment: ex.Experiment, oracle: DefaultOracle):
        self.x = experiment
        self.oracle = oracle
        self.builder = ChangeSetBuilder(experiment.code)
        self.ledger = self.builder.ledger
        self.declared: set = set()
        self.rows_added: Dict[Tuple[str, Tuple[Any, ...]], Dict[str, Any]] = {}
        self.mapped_entities: set = set()

    # --- rows ------------------------------------------------------------

    def add(self, table: str, values: Dict[str, Any],
            key: Tuple[str, ...]) -> None:
        """Add a row, or skip it if this import already produced it.

        Several treatments share a level: treatments 1 to 4 of
        ``BRPI0202`` all point at fertiliser level 1, and all eight at the
        same station. The row is produced once and the repetitions are
        skipped -- but only when they carry the *same values*. A repeated
        identity with different values is a real collision and is left to
        ``ChangeSetBuilder``, which names it.
        """
        identity_of = tuple(values[column] for column in key)
        seen = self.rows_added.get((table, identity_of))
        if seen is not None and seen == values:
            return
        self.rows_added[(table, identity_of)] = dict(values)
        self.builder.add_row(table, values, key=key)

    def done(self, what: str) -> bool:
        """Whether a shared entity has already been mapped.

        A station's 365 daily rows do not need producing once per
        treatment.
        """
        if what in self.mapped_entities:
            return True
        self.mapped_entities.add(what)
        return False

    # --- declaring -------------------------------------------------------

    def declare(self, section: str, column: str, state: Coverage,
                reason: Optional[str] = None) -> None:
        if (section, column) in self.declared:
            return
        self.declared.add((section, column))
        self.ledger.declare(section, column, state, reason)

    def mapped(self, section: str, *columns: str) -> None:
        for column in columns:
            self.declare(section, column, Coverage.MAPPED)

    def structural(self, section: str, *columns: str) -> None:
        """A column that carries structure rather than a measurement.

        A pointer of a treatment, a level number, a name: read, used and
        not stored as a value. ``NOT_APPLICABLE`` is the honest state --
        there is no measurement to keep.
        """
        for column in columns:
            self.declare(section, column, Coverage.NOT_APPLICABLE)

    # --- overrides -------------------------------------------------------

    def override(
        self, level: OverrideLevel, table: str, column: str,
        value: Optional[Sourced], rule: str, section: str = "",
        conversion: Conversion = Conversion.DIRECT,
        inverts: Optional[str] = None, **qualifiers: Any,
    ) -> bool:
        """Write one override, if the value is a delta. Returns whether.

        The three rules of this module meet here: the Champ is looked up,
        the oracle decides whether the value differs from the default, and
        the column is declared in whichever of the four coverage states it
        turns out to be -- including ``not-applicable`` when the file said
        nothing, which is why ``section`` is a parameter: an absent value
        carries no origin to read it from.
        """
        champ = CHAMPS.get((table, column), column)
        if value is None or value.value is None:
            self.declare(section, column, Coverage.NOT_APPLICABLE)
            return False
        if not self.oracle.is_delta(table, champ, value.value):
            self.declare(
                value.origin.section or "", column, Coverage.EQUAL_TO_DEFAULT,
            )
            return False
        self.builder.add_override(
            level, table, champ, value, model=MODEL, rule=rule,
            conversion=conversion, inverts=inverts, **qualifiers,
        )
        self.declare(value.origin.section or "", column, Coverage.MAPPED)
        return True

    # --- the stages, in dependency order ---------------------------------

    def general(self) -> None:
        """``*GENERAL`` and the experiment's own identity."""
        level = self.x.general
        values: Dict[str, Any] = {
            "idExperiment": self.x.code,
            "declared_code": self.x.declared_code,
            "title": self.x.title,
            "source_file": self.x.source_file,
        }
        for column, target in (
            ("PEOPLE", "people"), ("ADDRESS", "address"),
            ("SITE", "site"), ("NOTES", "notes"),
        ):
            values[target] = level.get(column) if level else None
            if level:
                self.mapped("*GENERAL", column)
        for column in ("PAREA", "PRNO", "PLEN", "PLDR", "PLSP", "PLAY",
                       "HAREA", "HRNO", "HLEN", "HARM"):
            values[column.casefold()] = _number(level, column)
            if level:
                self.declare(
                    "*GENERAL", column,
                    Coverage.MAPPED if column in level
                    else Coverage.NOT_APPLICABLE,
                )
        self.add("GeneralInformation", values, ("idExperiment",))

    def weather(self, series: ex.WeatherSeries) -> str:
        """A station: ``Coordinates``, its daily rows, and its overrides.

        Shared between experiments, so the id is the station code and not
        the experiment's.
        """
        point = identity.point(series.station)
        if self.done(f"point:{point}"):
            return point
        header = series.header
        self.add("Coordinates", {
            "idPoint": point,
            "latitudeDD": _number(header, "LAT"),
            "longitudeDD": _number(header, "LONG"),
            "altitude": _number(header, "ELEV"),
            "tav": _number(header, "TAV"),
            "amp": _number(header, "AMP"),
            "codeSWstation": series.station,
        }, ("idPoint",))
        self.mapped("@ INSI", "INSI", "LAT", "LONG", "ELEV", "TAV", "AMP")

        # WNDHT and REFHT have no column, so they are point overrides --
        # which is what makes both models read the same station.
        for column in ("WNDHT", "REFHT"):
            self.override(
                OverrideLevel.POINT, "dssat_weather_site", column,
                _text(header, column), rule=f"weather.{column.casefold()}",
                idPoint=point,
            )

        for day in series.days:
            year, doy = cv.yyddd_to_date(day.date)
            self.add("RAclimateD", {
                "idPoint": point,
                "w_date": (date(year, 1, 1)
                           + timedelta(days=doy - 1)).isoformat(),
                "year": year,
                "DOY": doy,
                "srad": day.values.get("SRAD"),
                "tmax": day.values.get("TMAX"),
                "tmin": day.values.get("TMIN"),
                "rain": day.values.get("RAIN"),
                "wind": cv.wind_from_km_per_day(day.values.get("WIND")),
                "dewp": day.values.get("DEWP"),
                "par": day.values.get("PAR"),
                "evap": day.values.get("EVAP"),
                "rhum": day.values.get("RHUM"),
            }, ("idPoint", "w_date"))
        if series.days:
            file = series.source_files[0]
            first, last = series.days[0].line, series.days[-1].line
            # One entry per rule per series, not per day: the corpus is
            # 582 783 daily rows and a per-day ledger would say nothing a
            # reader could use.
            self.ledger.record_bulk(
                rule="weather.daily", target="RAclimateD",
                rows=len(series.days),
                origin=Origin(file, first, "@DATE"), last_line=last,
            )
            self.ledger.record_bulk(
                rule="weather.wind", target="RAclimateD.wind",
                rows=len(series.days),
                origin=Origin(file, first, "@DATE", "WIND"), last_line=last,
                conversion=Conversion.INVERTIBLE,
                inverts="dssatweatherconverter_v2:_append_weather_rows",
            )
        return point

    def soil(self, profile: ex.SoilProfile) -> str:
        """A profile: ``Soil``, ``SoilLayers``, and its DSSAT-only values.

        Shared, like the station. ``SLCF`` is read first on every layer,
        because it is the context the five fine-earth inverses need.
        """
        id_soil = identity.soil(profile.code)
        if self.done(f"soil:{id_soil}"):
            return id_soil
        site = profile.site
        self.add("Soil", {
            "IdSoil": id_soil,
            "SoilOption": "detailed",
            "SoilTotalDepth": _number(site, "SLDP"),
            "SoilTextureType": site.get("SLTX"),
            "albedo": _number(site, "SALB"),
            "RunoffType": site.get("SLRO"),
            "location": None,
        }, ("IdSoil",))
        self.mapped("*SOILS", "ID_SOIL", "SLDP", "SLTX", "SALB", "SLRO")
        self.structural("*SOILS", "SL_SOURCE", "SL_NAME", "SITE", "COUNTRY",
                        "LAT", "LONG", "SCS FAMILY", "SLMH")

        for champ, column in (("slu1", "SLU1"), ("slnf", "SLNF"),
                              ("slpf", "SLPF"), ("sldr", "SLDR"),
                              ("scom", "SCOM"), ("smhb", "SMHB"),
                              ("smpx", "SMPX"), ("smke", "SMKE")):
            self.override(
                OverrideLevel.SOIL, "dssat_soil_site", column,
                _text(site, column), rule=f"soil.{champ}",
                section="*SOILS", IdSoil=id_soil, NumLayer=0,
            )

        upper = 0.0
        for number, layer in enumerate(profile.layers, start=1):
            coarse = _number(layer, "SLCF")       # the context, read first
            lower = _number(layer, "SLB")
            self.add("SoilLayers", {
                "idsoil": id_soil,
                "NumLayer": number,
                "Lup": upper,
                "Ldown": lower,
                "DepthCm": None if lower is None else lower - upper,
                "Wwp": cv.from_fine_earth(
                    _number(layer, "SLLL"), coarse, percent=True),
                "Wfc": cv.from_fine_earth(
                    _number(layer, "SDUL"), coarse, percent=True),
                "Ssat": cv.from_fine_earth(
                    _number(layer, "SSAT"), coarse, percent=True),
                "OrganicC": cv.from_fine_earth(_number(layer, "SLOC"), coarse),
                "TotalN": cv.from_fine_earth(_number(layer, "SLNI"), coarse),
                "bd": _number(layer, "SBDM"),
                "Clay": _number(layer, "SLCL"),
                "Silt": _number(layer, "SLSI"),
                "cf": coarse,
                "pH": _number(layer, "SLHW"),
                "Ssks": _number(layer, "SSKS"),
            }, ("idsoil", "NumLayer"))
            upper = lower if lower is not None else upper
            self.mapped("*SOILS", "SLB", "SLLL", "SDUL", "SSAT", "SLOC",
                        "SLNI", "SBDM", "SLCL", "SLSI", "SLCF", "SLHW",
                        "SSKS")
            for column in ("SRGF", "SLHB", "SCEC", "SADC"):
                self.override(
                    OverrideLevel.SOIL, "dssat_soil_data", column,
                    _text(layer, column),
                    rule=f"soil.layer.{column.casefold()}",
                    section="*SOILS", IdSoil=id_soil, NumLayer=number,
                )
        return id_soil

    def initial_conditions(self, level: ex.Level) -> str:
        """``*INITIAL CONDITIONS``: the profile line and its layers."""
        id_ini = identity.initial_conditions(self.x.code, level.number)
        self.add("InitialConditions", {
            "idIni": id_ini,
            "option": "detailed" if level.rows else "simple",
            "WStockinit": None,
            "Ninit": None,
            "NH4initf": None,
        }, ("idIni",))
        self.structural("*INITIAL CONDITIONS", "ICNAME")
        for column in ("PCR", "ICDAT", "ICRT", "ICND", "ICRN", "ICRE",
                       "ICWD", "ICRES", "ICREN", "ICREP", "ICRIP", "ICRID"):
            self.override(
                OverrideLevel.INITIAL_CONDITIONS,
                "dssat_x_initial_condition", column, _text(level, column),
                rule=f"initial.{column.casefold()}",
                section="*INITIAL CONDITIONS", idIni=id_ini,
            )

        for number, row in enumerate(level.rows, start=1):
            self.add("InitialConditionsLayers", {
                "idIni": id_ini,
                "NumLayer": number,
                "Ldown": _number(row, "ICBL"),
                "Ninit": _number(row, "SNO3"),
                "NH4initf": _number(row, "SNH4"),
                "WStockinit": _number(row, "SH2O"),
            }, ("idIni", "NumLayer"))
            self.mapped("*INITIAL CONDITIONS", "ICBL", "SH2O", "SNH4", "SNO3")
        return id_ini

    def _override_named(self, level, table, column, champ, value, rule,
                        **qualifiers) -> bool:
        """An override whose Champ the caller already knows.

        The simulation controls need it: their columns map to a Champ *and*
        to one of five tables, so :data:`CONTROL_CHAMPS` carries the pair
        and :data:`CHAMPS` would have to be keyed by table as well.
        """
        if champ is None or value is None or value.value is None:
            return False
        if not self.oracle.is_delta(table, champ, value.value):
            self.declare(value.origin.section or "", column,
                         Coverage.EQUAL_TO_DEFAULT)
            return False
        self.builder.add_override(
            level, table, champ, value, model=MODEL, rule=rule, **qualifiers,
        )
        self.declare(value.origin.section or "", column, Coverage.MAPPED)
        return True

    def cultivar(self, level: ex.Level) -> str:
        id_cultivar = identity.cultivar(self.x.code, level.number)
        self.add("ListCultivars", {
            "IdCultivar": id_cultivar,
            "CodePSpecies": self.x.crop,
            "SpeciesName": self.x.crop,
            "CodCultivar": level.get("CNAME"),
            "IdcultivarDssat": level.get("INGENO"),
        }, ("IdCultivar",))
        self.add("ListCultOption", {
            "CodePSpecies": self.x.crop,
            "DSCROP": level.get("CR"),
        }, ("CodePSpecies",))
        self.mapped("*CULTIVARS", "CR", "INGENO", "CNAME")
        return id_cultivar

    def policies(self, treatment: ex.Treatment, management_id: str) -> Dict[str, Any]:
        """The strategies of one treatment, and their dated operations."""
        codes: Dict[str, Any] = {}

        irrigation = self.x.level_for(treatment, "MI")
        codes["IrrigationPolicyCode"] = "0"
        if irrigation is not None:
            code = identity.policy(self.x.code, "MI", irrigation.number)
            codes["IrrigationPolicyCode"] = code
            self.add("IrrigationPolicy", {
                "IrrigationPolicyCode": code,
                "NumIrrig": len(irrigation.rows),
            }, ("IrrigationPolicyCode",))
            self.structural("*IRRIGATION AND WATER MANAGEMENT", "IRNAME")
            for column in ("EFIR", "IDEP", "ITHR", "IEPT", "IOFF", "IAME",
                           "IAMT"):
                self.declare("*IRRIGATION AND WATER MANAGEMENT", column,
                             Coverage.DROPPED,
                             "an automatic-irrigation setting;"
                             " dssat_x_irrigation_water is not overridable yet")
            self._irrigation_operations(irrigation, code)

        fertiliser = self.x.level_for(treatment, "MF")
        codes["InoFertiPolicyCode"] = "0"
        if fertiliser is not None:
            code = identity.policy(self.x.code, "MF", fertiliser.number)
            codes["InoFertiPolicyCode"] = code
            self.add("InorganicFertilizationPolicy", {
                "InorgFertiPolicyCode": code,
                "NumInorganicFerti": 1,
            }, ("InorgFertiPolicyCode",))
            self._fertiliser_operation(fertiliser, code, management_id)

        codes["OFertiPolicyCode"] = "0"
        codes["SoilTillPolicyCode"] = "0"
        return codes

    def _irrigation_operations(self, level: ex.Level, code: str) -> None:
        sowing = self.sowing_doy
        for number, row in enumerate(level.rows, start=1):
            date_value = row.get("IDATE")
            offset = None
            if date_value is not None and sowing is not None:
                offset = cv.date_to_doy(date_value) - sowing
            operation_id = identity.operation(
                self.x.code, "MI", level.number, number,
            )
            self.add("IrrigationFOperations", {
                "idIrrigation": operation_id,
                "IrrigationPolicyCode": code,
                "IrrigationNumber": number,
                "DIrrigation": offset,
                "IrrigationAmount": _number(row, "IRVAL"),
            }, ("idIrrigation",))
            self.mapped("*IRRIGATION AND WATER MANAGEMENT", "IDATE", "IRVAL")
            self.override(
                OverrideLevel.OPERATION, "dssat_x_irrigation_water_data",
                "IROP", _text(row, "IROP"), rule="irrigation.irrcod",
                section="*IRRIGATION AND WATER MANAGEMENT",
                idOperation=operation_id,
            )

    def _fertiliser_operation(self, level: ex.Level, code: str,
                              management_id: str) -> None:
        sowing = self.sowing_doy
        date_value = level.get("FDATE")
        offset = None
        if date_value is not None and sowing is not None:
            offset = cv.date_to_doy(date_value) - sowing
        operation_id = identity.operation(self.x.code, "MF", level.number, 1)
        self.add("InorganicFOperations", {
            "idFertInorg": operation_id,
            "InorgFertiPolicyCode": code,
            "IFNumber": 1,
            "Dferti": offset,
            "N": _number(level, "FAMN"),
            "P": _number(level, "FAMP"),
            "K": _number(level, "FAMK"),
        }, ("idFertInorg",))
        self.mapped("*FERTILIZERS (INORGANIC)", "FDATE", "FAMN", "FAMP",
                    "FAMK")
        self.structural("*FERTILIZERS (INORGANIC)", "FERNAME")
        for column in ("FMCD", "FACD", "FDEP"):
            self.override(
                OverrideLevel.OPERATION, "dssat_x_fertilizer", column,
                _text(level, column),
                rule=f"fertiliser.{column.casefold()}",
                section="*FERTILIZERS (INORGANIC)",
                idOperation=operation_id,
            )
        for column in ("FAMC", "FAMO", "FOCD"):
            self.declare("*FERTILIZERS (INORGANIC)", column, Coverage.DROPPED,
                         "InorganicFOperations holds N, P and K only")

    def treatment(self, treatment: ex.Treatment) -> None:
        """One treatment: a management, its policies and one simulation."""
        management_id = identity.management(
            self.x.code, treatment.get("N", treatment.number),
        )
        planting = self.x.level_for(treatment, "MP")
        field = self.x.level_for(treatment, "FL")
        cultivar_level = self.x.level_for(treatment, "CU")
        initial = self.x.level_for(treatment, "IC")
        controls = self.x.level_for(treatment, "SM")

        sowing_date = planting.get("PDATE") if planting else None
        start_year, self.sowing_doy = (
            cv.yyddd_to_date(sowing_date) if sowing_date else (None, None)
        )

        codes = self.policies(treatment, management_id)
        self.add("CropManagement", {
            "idMangt": management_id,
            "SeasonOrder": 1,
            "PlantOrder": 1,
            "Idcultivar": self.cultivar(cultivar_level)
            if cultivar_level else None,
            "sdens": _number(planting, "PPOP"),
            "sowingdate": self.sowing_doy,
            "DHarvest": None,
            **codes,
        }, ("idMangt", "SeasonOrder", "PlantOrder"))
        self.mapped("*PLANTING DETAILS", "PDATE", "PPOP")
        self.structural("*PLANTING DETAILS", "PLNAME")
        self.structural("*TREATMENTS", "N", "R", "O", "C", "TNAME",
                        *ex.Treatment.POINTERS)

        for column in ("PLRS", "PLDP", "PPOE", "PLME", "PLDS", "PLRD"):
            self.override(
                OverrideLevel.CROP_SEASON, "dssat_x_planting_detail", column,
                _text(planting, column),
                rule=f"planting.{column.casefold()}",
                section="*PLANTING DETAILS",
                idMangt=management_id, SeasonOrder=1, PlantOrder=1,
            )
        for column in ("EDATE", "PLWT", "PAGE", "PENV", "PLPH", "SPRL"):
            self.declare("*PLANTING DETAILS", column, Coverage.NOT_APPLICABLE)

        if controls is not None:
            for column, (table, champ) in CONTROL_CHAMPS.items():
                self._override_named(
                    OverrideLevel.CROP_SEASON, table, champ, champ,
                    _text(controls, column),
                    f"controls.{champ.casefold()}",
                    idMangt=management_id, SeasonOrder=1, PlantOrder=1,
                )
                self.declare("*SIMULATION CONTROLS", column,
                             Coverage.MAPPED if column in controls
                             else Coverage.NOT_APPLICABLE)
            for column in controls.COLUMNS:
                if column not in CONTROL_CHAMPS:
                    self.declare(
                        "*SIMULATION CONTROLS", column, Coverage.DROPPED,
                        "outside the five dssat_x_simulation_* tables",
                    )

        point_id = soil_id = None
        if field is not None:
            station = field.get("WSTA")
            if station and station[:4].upper() in self.weather_by_station:
                point_id = self.weather(
                    self.weather_by_station[station[:4].upper()]
                )
            soil_code = field.get("ID_SOIL")
            if soil_code and soil_code in self.soils_by_code:
                soil_id = self.soil(self.soils_by_code[soil_code])
            self.mapped("*FIELDS", "WSTA", "ID_SOIL")
            self.structural("*FIELDS", "ID_FIELD", "FLNAME")
            for column in field.COLUMNS:
                if column not in ("WSTA", "ID_SOIL", "ID_FIELD", "FLNAME"):
                    self.declare("*FIELDS", column, Coverage.DROPPED,
                                 "no column in MasterInput, and no effect"
                                 " the export reads")

        id_ini = self.initial_conditions(initial) if initial else None
        if point_id and start_year:
            self.add("SimUnitList", {
                "idsim": identity.simulation(
                    point_id, start_year, management_id,
                ),
                "StartYear": start_year,
                "StartDay": self.sowing_doy,
                "EndYear": start_year,
                "EndDay": 365,
                "idPoint": point_id,
                "idMangt": management_id,
                "idsoil": soil_id,
                "idIni": id_ini,
                "idOption": 1,
                "idExperiment": self.x.code,
            }, ("idsim",))

    # --- the whole experiment --------------------------------------------

    def run(self, soils: Mapping[str, ex.SoilProfile],
            weather: Mapping[str, ex.WeatherSeries]):
        self.soils_by_code = dict(soils)
        self.weather_by_station = {
            code[:4].upper(): series for code, series in weather.items()
        }
        self.sowing_doy = None
        self.general()
        for treatment in self.x.treatments:
            self.treatment(treatment)
        self.unused_levels()
        for section, reason in DROPPED.items():
            klass = {
                "*CHEMICAL APPLICATIONS": ex.ChemicalLevel,
                "*ENVIRONMENT MODIFICATIONS": ex.EnvironmentLevel,
            }[section]
            for column in klass.COLUMNS:
                self.declare(section, column, Coverage.DROPPED, reason)
        return self.builder.build(self.x.read_columns())


    def unused_levels(self) -> None:
        """Declare the sections no treatment points at.

        A file may carry a section every treatment ignores -- ``BRPI0202``
        has a ``*SOIL ANALYSIS`` and a ``*RESIDUES`` block with ``SA`` and
        ``MR`` at 0 in all eight treatments. Its columns were read, so the
        coverage rule wants an answer, and ``not-applicable`` is the
        truthful one: there is no level in use to map.

        Deliberately narrow. Only a section whose pointer is 0 in **every**
        treatment is excused; a column of a section in use and still
        undeclared is a defect, and ``build()`` still refuses it.
        """
        used = {
            pointer for treatment in self.x.treatments
            for pointer in ex.Treatment.POINTERS
            if treatment.uses(pointer)
        }
        for pointer, attribute in self.x.SECTION_OF_POINTER.items():
            if pointer in used:
                continue
            for level in getattr(self.x, attribute).values():
                for section, column in level.read_columns():
                    self.declare(
                        section, column, Coverage.NOT_APPLICABLE,
                        f"no treatment points at a {pointer} level",
                    )


def map_experiment(
    experiment: ex.Experiment,
    oracle: DefaultOracle,
    soils: Optional[Mapping[str, ex.SoilProfile]] = None,
    weather: Optional[Mapping[str, ex.WeatherSeries]] = None,
):
    """``Experiment`` to ``ChangeSet``. Reads the dictionary, writes nothing."""
    return _Mapper(experiment, oracle).run(soils or {}, weather or {})
