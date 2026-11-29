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
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from modfilegen.Importer.DssatImporter import conversions as cv
from modfilegen.Importer.DssatImporter import experiment as ex
from modfilegen.Importer.DssatImporter import identity
from modfilegen.Importer.DssatImporter import wthfile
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

#: ``CropManagement.DHarvest`` is the declared duration in days from
#: sowing, and the export uses it as a ceiling on the season. An X file
#: that declares no ``*HARVEST DETAILS`` is asking to be harvested at
#: maturity, which is a duration nobody wrote down -- so this is the span
#: the season is given instead. It is what the fixture already uses, long
#: enough for any annual crop and short enough to close a season before
#: the next one starts.
DEFAULT_HARVEST_DAYS = 200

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
    # EDATE is the emergence date the experiment declares. CERES-Maize
    # reads it from the temporary input file and then resets it to -99
    # (MZ_PHENOL.for:345), so it forces nothing by itself -- but with
    # START = E in the simulation controls, ipexp.for:662 starts the
    # simulation at it *and* takes it as the planting date, and it also
    # stands in for a missing YRPLT when IPLTI = R. So it is stored, not
    # dropped.
    ("dssat_x_planting_detail", "EDATE"): "IEMRG",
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
    ("dssat_x_tillage", "TIMPL"): "TIMPL",
    ("dssat_x_tillage", "TDEP"): "TDEP",
    # *HARVEST DETAILS. The date travels as CropManagement.DHarvest, so
    # only what the file says about *how* it is harvested is stored here
    # -- and HPC, the share of the product taken off, changes what the
    # soil keeps.
    # *SOIL ANALYSIS: measured values for this experiment's own soil,
    # layer by layer. Their Champs are the soil layer table's, because
    # that is what they override -- the architecture's point that the
    # section "stops being a gap" once SoilParameterOverrides has
    # NumLayer.
    ("dssat_soil_data", "SADM"): "sbdm",
    ("dssat_soil_data", "SAOC"): "sloc",
    ("dssat_soil_data", "SANI"): "slni",
    ("dssat_soil_data", "SAPHW"): "slhw",
    ("dssat_soil_data", "SAPHB"): "slhb",
    ("dssat_x_harvest", "HSTG"): "HTSG",
    ("dssat_x_harvest", "HCOM"): "HCOM",
    ("dssat_x_harvest", "HSIZE"): "HSIZ",
    ("dssat_x_harvest", "HPC"): "HPC",
    ("dssat_x_harvest", "HBPC"): "HBPC",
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
    # The outputs an experiment asked for. They change what Summary.OUT
    # carries rather than what is simulated -- CO2EM came back as 0.0
    # because CAOUT was not asked for -- so a round trip that ignored
    # them reported dozens of differences that were nobody's fault.
    "FNAME": ("dssat_x_simulation_outputs", "IOX"),
    "OVVEW": ("dssat_x_simulation_outputs", "IDETO"),
    "SUMRY": ("dssat_x_simulation_outputs", "IDETS"),
    "FROPT": ("dssat_x_simulation_outputs", "FROP"),
    "GROUT": ("dssat_x_simulation_outputs", "IDETG"),
    "CAOUT": ("dssat_x_simulation_outputs", "IDETC"),
    "WAOUT": ("dssat_x_simulation_outputs", "IDETW"),
    "NIOUT": ("dssat_x_simulation_outputs", "IDETN"),
    "MIOUT": ("dssat_x_simulation_outputs", "IDETP"),
    "DIOUT": ("dssat_x_simulation_outputs", "IDETD"),
    "VBOSE": ("dssat_x_simulation_outputs", "VBOSE"),
    "CHOUT": ("dssat_x_simulation_outputs", "CHOUT"),
    "OPOUT": ("dssat_x_simulation_outputs", "OPOUT"),
    # AUTOMATIC MANAGEMENT. Inert unless a switch of the MANAGEMENT block
    # is 'A' -- BRPI0202 plants, irrigates and fertilises on reported
    # dates, so its planting window changes nothing there -- and decisive
    # for an experiment that does use automatic planting or harvest. The
    # column and the Champ differ for nearly all of them, which is the
    # Champ rule at its most literal.
    "PFRST": ("dssat_x_automatic_planting", "PWDINF"),
    "PLAST": ("dssat_x_automatic_planting", "PWDINL"),
    "PH2OL": ("dssat_x_automatic_planting", "SWPLTL"),
    "PH2OU": ("dssat_x_automatic_planting", "SWPLTH"),
    "PH2OD": ("dssat_x_automatic_planting", "SWPLTD"),
    "PSTMX": ("dssat_x_automatic_planting", "PTX"),
    "PSTMN": ("dssat_x_automatic_planting", "PTTN"),
    "IMDEP": ("dssat_x_automatic_irrigation", "DSOIL"),
    "ITHRL": ("dssat_x_automatic_irrigation", "THETAC"),
    "ITHRU": ("dssat_x_automatic_irrigation", "IEPT"),
    "IROFF": ("dssat_x_automatic_irrigation", "IOFF"),
    "IMETH": ("dssat_x_automatic_irrigation", "IAME"),
    "IRAMT": ("dssat_x_automatic_irrigation", "AIRAMT"),
    "IREFF": ("dssat_x_automatic_irrigation", "EFFIRR"),
    "NMDEP": ("dssat_x_automatic_nitrogen", "DSOILN"),
    "NMTHR": ("dssat_x_automatic_nitrogen", "SOILNC"),
    "NAMNT": ("dssat_x_automatic_nitrogen", "SOILNX"),
    "NCODE": ("dssat_x_automatic_nitrogen", "NCODE"),
    "NAOFF": ("dssat_x_automatic_nitrogen", "NEND"),
    "RIPCN": ("dssat_x_automatic_residues", "RIP"),
    "RTIME": ("dssat_x_automatic_residues", "NRESDL"),
    "RIDEP": ("dssat_x_automatic_residues", "DRESMG"),
    "HFRST": ("dssat_x_automatic_harvest", "HDLAY"),
    "HPCNP": ("dssat_x_automatic_harvest", "HPP"),
    "HPCNR": ("dssat_x_automatic_harvest", "HRP"),
    # HLAST is not here: the writer takes the last harvest day from the
    # simulation's own end, so the Champ HLATE it would name is dead code
    # and an override of it would be inert. Declared dropped, with that
    # as the reason.
}

#: Which DSSAT model family grows a crop, so that the export can find the
#: genotype files: it builds ``CG + DSCROP + version``, and ``MZ`` + ``CER``
#: + ``048`` is ``MZCER048.CUL``.
#:
#: **Derived from the file names in DSSAT 4.8.5's own ``Data/Genotype``**,
#: which is where the mapping really lives: ``LTGRO048.CUL`` says lentil
#: is a CROPGRO crop. Several crops have more than one model -- maize has
#: ``CER`` and ``IXM``, wheat has ``CER``, ``APS`` and ``CRP`` -- and the
#: one here is the one DSSAT's own configuration file defaults to, which
#: for every such crop is the first of the alphabet. An experiment that
#: wants another says so in ``SMODEL``, and that wins.
#:
#: A static table is a simplification: DSSAT resolves this through
#: ``DSSATPRO`` at run time (``IPSIM.for:703``, ``MODEL_NAME``), so a crop
#: added to DSSAT needs a line here. Reading the genotype directory
#: instead would not drift, and is in the TODO.
MODEL_FAMILY: Mapping[str, str] = {
    "AL": "FRM", "AM": "GRO", "BA": "CER", "BC": "GRO", "BG": "GRO",
    "BH": "FRM", "BM": "FRM", "BN": "GRO", "BR": "FRM", "BS": "CER",
    "CB": "GRO", "CH": "GRO", "CI": "GRO", "CN": "GRO", "CO": "GRO",
    "CP": "GRO", "CS": "CAS", "FB": "GRO", "GB": "GRO", "GG": "FRM",
    "GY": "GRO", "LT": "GRO", "ML": "CER", "MZ": "CER", "PI": "ALO",
    "PN": "GRO", "PP": "GRO", "PR": "GRO", "PT": "SUB", "QU": "GRO",
    "RI": "CER", "SB": "GRO", "SC": "CAN", "SF": "GRO", "SG": "CER",
    "SR": "GRO", "SU": "GRO", "SW": "CER", "TF": "CER", "TM": "GRO",
    "TN": "ARO", "TR": "ARO", "VB": "GRO", "WH": "CER",
    # Fallow, which DSSAT forces to CROPGRO (IPSIM.for:710). Listed so
    # that the family is known; a fallow season is refused for another
    # reason -- CropManagement cannot say that nothing grows.
    "FA": "CRGRO",
}

#: Columns read on purpose and not stored, with the reason the coverage
#: report gives for each.
DROPPED: Mapping[str, str] = {
    "*CHEMICAL APPLICATIONS": "MasterInput has no chemical applications",
    "*ENVIRONMENT MODIFICATIONS": "MasterInput has no environment modifications",
}


#: The ModelsDictionary table holding the residue Champs, as
#: ``dssatxconverter.RESIDUE_TABLE`` names it. RESK, RINP, RMET and
#: DEPRES are read from it per operation.
RESIDUE_TABLE = "dssat_x_residues"


def _percent_as_fraction(value: Optional[float]) -> Optional[float]:
    """A concentration DSSAT writes as a percentage, stored as a fraction.

    Inverts the ``100 * NFerti`` of
    ``dssatxconverter:writeBlockResidues``. Rounded because the file has
    two decimals and ``2.00 / 100`` is not exactly ``0.02`` in binary,
    which would make a round-trip comparison fail on the last digit.
    """
    if value is None:
        return None
    return round(value / 100.0, 10)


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


def _weighted(layers) -> Dict[str, Optional[float]]:
    """The depth-weighted mean of each layer value, over the profile.

    The whole-profile fallback a ``Soil`` row holds. Weighted by layer
    thickness rather than averaged flat, because a 80 cm layer says more
    about a profile than a 20 cm one. The water contents come back as the
    fine-earth percentages ``Soil.Wwp`` and ``Soil.Wfc`` hold, which is
    the same conversion the layers go through.
    """
    totals: Dict[str, float] = {}
    weights: Dict[str, float] = {}
    depth = 0.0
    upper = 0.0
    for layer in layers:
        lower = layer.get("SLB")
        lower = float(lower) if lower is not None else upper
        thickness = max(lower - upper, 0.0)
        upper, depth = lower, max(depth, lower)
        coarse = layer.get("SLCF")
        coarse = float(coarse) if coarse is not None else None
        values = {
            "SBDM": _as_float(layer.get("SBDM")),
            "SLCF": coarse,
            "SLHW": _as_float(layer.get("SLHW")),
            "SLCL": _as_float(layer.get("SLCL")),
            "SLSI": _as_float(layer.get("SLSI")),
            "Wwp": cv.from_fine_earth(
                _as_float(layer.get("SLLL")), coarse, percent=True),
            "Wfc": cv.from_fine_earth(
                _as_float(layer.get("SDUL")), coarse, percent=True),
            "Ssat": cv.from_fine_earth(
                _as_float(layer.get("SSAT")), coarse, percent=True),
            "OrganicC": cv.from_fine_earth(
                _as_float(layer.get("SLOC")), coarse),
            "TotalN": cv.from_fine_earth(
                _as_float(layer.get("SLNI")), coarse),
        }
        for name, value in values.items():
            if value is None or thickness <= 0:
                continue
            totals[name] = totals.get(name, 0.0) + value * thickness
            weights[name] = weights.get(name, 0.0) + thickness
    mean = {
        name: totals[name] / weights[name] for name in totals
        if weights.get(name)
    }
    mean["depth"] = depth or None
    for name in ("SBDM", "SLCF", "SLHW", "SLCL", "SLSI", "Wwp", "Wfc",
                 "Ssat", "OrganicC", "TotalN"):
        mean.setdefault(name, None)
    return mean


def _as_float(value) -> Optional[float]:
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
        #: Per base id, the distinct converted value sets seen so far,
        #: in first-seen order. See :meth:`named`.
        self.conversions: Dict[str, List[Any]] = {}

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

    def named(self, base: str, signature: Any) -> str:
        """The id for one conversion of a level, reusing it when it repeats.

        Several treatments point at one level, and some conversions need
        the treatment's context -- the soil for an initial water content,
        the season's sowing for an operation's date -- so one level can
        become more than one set of values. What decides is **the values
        the level converts to**, not which treatment pointed at it: the
        first distinct conversion keeps the plain name and a ``v2``, ``v3``
        suffix appears only where the values really differ.

        So treatments standing on different soils but converting ``IC 1``
        identically still share one set. ``GLOB1632.LTX`` gets 9 sets for
        a reason that is in its data: 34 of its 36 treatments point at
        ``IC 1`` and 2 at ``IC 2``, their 9 fields name 8 distinct
        profiles, and the pairs that actually occur are 8 of ``IC 1``
        and 1 of ``IC 2`` -- each with its own water contents, since
        those are percentages of the profile's available water. Its
        ``IC 3`` is defined and referenced by nothing, so it becomes no
        set at all. Stuffing the soil into every key instead would have
        created a set per soil whether or not the values differed.
        """
        seen = self.conversions.setdefault(base, [])
        for index, known in enumerate(seen, start=1):
            if known == signature:
                return identity.variant(base, index)
        seen.append(signature)
        return identity.variant(base, len(seen))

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
        layers = profile.layers
        # Soil carries the whole-profile values and SoilLayers the
        # per-layer ones; the first are the fallback for a layer that is
        # missing a value, and the export reads Soil.bd and Soil.cf
        # directly when it converts the initial nitrogen. A detailed soil
        # with an empty Soil row made the export fail on a None, so the
        # profile values are the depth-weighted means of the layers.
        profile = _weighted(profile.layers)
        self.add("Soil", {
            "IdSoil": id_soil,
            "SoilOption": "detailed",
            "SoilTotalDepth": _number(site, "SLDP") or profile["depth"],
            "SoilTextureType": site.get("SLTX"),
            "albedo": _number(site, "SALB"),
            "RunoffType": self.runoff_type(_number(site, "SLRO")),
            "location": None,
            "bd": profile["SBDM"],
            "cf": profile["SLCF"],
            "Wwp": profile["Wwp"],
            "Wfc": profile["Wfc"],
            "Ssat": profile["Ssat"],
            "OrganicC": profile["OrganicC"],
            "OrganicNStock": profile["TotalN"],
            "pH": profile["SLHW"],
            "clay": profile["SLCL"],
            "silt": profile["SLSI"],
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
        for number, layer in enumerate(layers, start=1):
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

    def runoff_type(self, curve_number: Optional[float]) -> Optional[str]:
        """A ``RunoffTypes`` row for this curve number, made if needed.

        ``MasterInput`` keeps runoff as a lookup -- ``RunoffType`` 1, 2, 3
        with a ``CurveNumber`` each -- while DSSAT's ``SLRO`` *is* the
        curve number. Pointing ``Soil.RunoffType`` straight at ``83.0``
        left the join empty and the soil writer refused the soil, by name,
        which is how this was found.

        So the number gets a type of its own, named after it: ``CN83``.
        Deterministic, readable, and it cannot collide with the 1, 2, 3
        a hand-built database uses. Two soils with the same curve number
        share the row.
        """
        if curve_number is None:
            return None
        code = f"CN{curve_number:g}"
        self.add("RunoffTypes", {
            "RunoffType": code,
            "CurveNumber": curve_number,
            "RunoffText": f"curve number {curve_number:g}, from DSSAT SLRO",
        }, ("RunoffType",))
        return code

    def soil_analysis(self, level: ex.Level, profile, id_soil: str) -> None:
        """``*SOIL ANALYSIS``: this experiment's own measurements, by layer.

        They are **soil** overrides and not crop-season ones: a measured
        bulk density belongs to the profile at a depth, which is what
        ``SoilParameterOverrides.NumLayer`` is for. Matched to the soil's
        layers by depth, because the analysis is layered separately and
        need not line up -- the same rule as the initial conditions.

        Only the five with a counterpart in ``dssat_soil_data`` are
        stored. ``SAPX`` (extractable phosphorus), ``SAKE`` (exchangeable
        potassium) and ``SASC`` (stable organic carbon) have no Champ
        there, so they are declared dropped with that as the reason.
        """
        self.structural("*SOIL ANALYSIS", "SADAT", "SANAME", "SABL")
        for column in ("SMHB", "SMPX", "SMKE"):
            self.declare("*SOIL ANALYSIS", column, Coverage.DROPPED,
                         "a determination method of the analysis, which"
                         " dssat_soil_data does not carry")
        for column in ("SAPX", "SAKE", "SASC"):
            self.declare("*SOIL ANALYSIS", column, Coverage.DROPPED,
                         "no Champ in dssat_soil_data")
        if profile is None:
            for column in ("SADM", "SAOC", "SANI", "SAPHW", "SAPHB"):
                self.declare("*SOIL ANALYSIS", column,
                             Coverage.NOT_APPLICABLE)
            return
        for row in (level,) + level.rows:
            depth = _number(row, "SABL")
            layer = _layer_number_at(profile, depth)
            if layer is None:
                continue
            for column in ("SADM", "SAOC", "SANI", "SAPHW", "SAPHB"):
                self.override(
                    OverrideLevel.SOIL, "dssat_soil_data", column,
                    _text(row, column),
                    rule=f"analysis.{column.casefold()}",
                    section="*SOIL ANALYSIS",
                    IdSoil=id_soil, NumLayer=layer,
                )

    def default_initial_conditions(self, treatment: ex.Treatment) -> str:
        """Materialise DSSAT's IC=0 defaults (IPSLIN then INSOIL)."""
        values = dict(idIni="0", option="simple", WStockinit=100.0,
                      Ninit=0.0, NH4initf=0.0)
        if ("InitialConditions", ("0",)) not in self.rows_added:
            source = treatment["IC"]
            self.add("InitialConditions", values, ("idIni",))
            for column in ("WStockinit", "Ninit", "NH4initf"):
                self.ledger.record(
                    rule="initial.ic_zero_defaults",
                    target=f"InitialConditions.{column}",
                    value=Sourced(values[column], source.raw, source.origins),
                )
            # These are model-specific profile values, not MasterInput
            # columns. Keep the same delta rule as measured IC levels.
            defaults = dict(WRESR=0, WRESND=0, EFINOC=1, EFNFIX=1,
                            ICWD=-99, ICRES=0, ICREN=0, ICREP=0,
                            ICRIP=100, ICRID=0)
            table = "dssat_x_initial_condition"
            for champ, value in defaults.items():
                if self.oracle.is_delta(table, champ, value):
                    self.builder.add_override(
                        OverrideLevel.INITIAL_CONDITIONS, table, champ,
                        Sourced(value, source.raw, source.origins),
                        rule="initial.ic_zero_defaults", idIni="0",
                    )
        return "0"

    def initial_conditions(self, level: ex.Level, profile=None) -> str:
        """``*INITIAL CONDITIONS``: the profile line and its layers.

        ``profile`` is the soil, and it is needed rather than optional:
        two of the three conversions here want the soil as context. An
        initial water content is volumetric in the file and a percentage
        of available water in the database, which needs the layer's own
        ``SLLL`` and ``SDUL``; and ``SNO3``/``SNH4`` are concentrations
        while ``Ninit``/``NH4initf`` are stocks, which needs the
        profile's bulk density and depth.

        **The export reads the profile row, not the layers.**
        ``writeBlockInitialConditionData`` selects ``InitialConditions.*``
        and joins ``SoilLayers``, so it writes one ``ICBL`` line per
        *soil* layer using the one ``WStockinit`` of the set.
        ``InitialConditionsLayers`` is written here all the same, because
        it is where the file's own per-layer values belong and the export
        should come to read it -- but the profile row has to carry the
        depth-weighted mean or the export has nothing to write.
        """
        whole = _weighted(profile.layers) if profile is not None else {}
        bulk_density = whole.get("SBDM")
        depth = whole.get("depth")

        # The layers first, because the profile row is their mean.
        rows: List[Dict[str, Any]] = []
        upper = 0.0
        for number, row in enumerate(level.rows, start=1):
            lower = _number(row, "ICBL")
            soil_layer = _layer_at(profile, lower)
            rows.append({
                # idIni once the conversion is known: see self.named.
                "NumLayer": number,
                "Lup": upper,
                "Ldown": lower,
                "Ninit": cv.nitrogen_stock(
                    _number(row, "SNO3"), bulk_density, depth),
                "NH4initf": cv.nitrogen_stock(
                    _number(row, "SNH4"), bulk_density, depth),
                "WStockinit": cv.available_water_percent(
                    _number(row, "SH2O"),
                    _as_float(soil_layer.get("SLLL")) if soil_layer else None,
                    _as_float(soil_layer.get("SDUL")) if soil_layer else None,
                ),
            })
            upper = lower if lower is not None else upper
            self.mapped("*INITIAL CONDITIONS", "ICBL", "SH2O", "SNH4", "SNO3")

        profile_row = {
            "option": "detailed" if rows else "simple",
            "WStockinit": _mean_over_depth(rows, "WStockinit"),
            "Ninit": _mean_over_depth(rows, "Ninit"),
            "NH4initf": _mean_over_depth(rows, "NH4initf"),
        }
        # The id follows the values, not the treatment: two treatments
        # converting this level against different soils get two sets, two
        # converting it the same way share one.
        id_ini = self.named(
            identity.initial_conditions(self.x.code, level.number),
            (tuple(sorted(profile_row.items())),
             tuple(tuple(sorted(row.items())) for row in rows)),
        )
        self.add("InitialConditions", dict(profile_row, idIni=id_ini),
                 ("idIni",))
        self.structural("*INITIAL CONDITIONS", "ICNAME")
        for column in ("PCR", "ICDAT", "ICRT", "ICND", "ICRN", "ICRE",
                       "ICWD", "ICRES", "ICREN", "ICREP", "ICRIP", "ICRID"):
            self.override(
                OverrideLevel.INITIAL_CONDITIONS,
                "dssat_x_initial_condition", column, _text(level, column),
                rule=f"initial.{column.casefold()}",
                section="*INITIAL CONDITIONS", idIni=id_ini,
            )
        for row in rows:
            self.add("InitialConditionsLayers", dict(row, idIni=id_ini),
                     ("idIni", "NumLayer"))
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

    def model_family(self, crop: str) -> str:
        """The DSSAT plant model that grows ``crop``: ``MZ`` gives ``CER``.

        From :data:`MODEL_FAMILY`, which is read off the names of DSSAT's
        own genotype files, and from ``SMODEL`` **only when it encodes the
        crop code and the family together** -- ``MZCER`` does, and the
        family is what follows the code. A crop in neither is refused by
        name: the wrong family is the wrong plant model, and the run would
        be meaningless rather than merely wrong.

        ``SMODEL`` cannot be trusted further than that, because it names
        the *model* and not the genotype files. ``CHWC0012.SQX`` declares
        ``CRGRO`` for its cotton, which is CROPGRO's generic name, while
        the files are ``COGRO048.*``; and this used to take the first
        ``SMODEL`` of any simulation-control level, so the same ``CRGRO``
        was handed to the wheat and the fallow of the same file. The
        export then looked for ``COCRGRO048.CUL`` and stopped.

        The version is left off on purpose. The export strips a trailing
        ``047`` or ``048`` and appends the one it was asked for, so
        ``CER`` works for both and nothing here has to know which DSSAT
        is installed.
        """
        for controls in self.x.simulation_controls.values():
            declared = controls.get("SMODEL") or controls.get("MODEL")
            if not declared:
                continue
            declared = str(declared).strip().upper()
            if not declared.startswith(crop.upper()):
                continue
            family = declared[len(crop):].rstrip("0123456789")
            if family:
                return family
        try:
            return MODEL_FAMILY[crop.upper()]
        except KeyError:
            raise KeyError(
                f"{self.x.code} grows {crop!r}, and neither its SMODEL nor"
                " MODEL_FAMILY says which DSSAT plant model that is. Add it"
                " to MODEL_FAMILY in mapping.py rather than let the export"
                " look for a genotype file that does not exist."
            ) from None

    def cultivar(self, level: ex.Level) -> str:
        """One ``ListCultivars`` row and its ``ListCultOption``.

        ``CodePSpecies`` is per cultivar and not per crop -- the join is
        ``ListCultivars.CodePSpecies`` to ``ListCultOption.CodePSpecies``,
        and the fixture carries one option row per cultivar. Keyed on the
        crop instead, the four hybrids of ``BRPI0202`` collapsed into one.
        """
        id_cultivar = identity.cultivar(self.x.code, level.number)
        crop = level.get("CR") or self.x.crop
        self.add("ListCultivars", {
            "IdCultivar": id_cultivar,
            "CodePSpecies": id_cultivar,
            "SpeciesName": level.get("CNAME") or crop,
            "CodCultivar": level.get("CNAME"),
            "IdcultivarDssat": level.get("INGENO"),
        }, ("IdCultivar",))
        self.add("ListCultOption", {
            "CodePSpecies": id_cultivar,
            "CG": crop,
            "DSCROP": self.model_family(crop),
            # The crop itself, as the fixture does, and **not** the
            # season's previous crop: two seasons of a rotation share a
            # cultivar level, and a season-dependent value here made the
            # same option row differ between them. The real previous crop
            # travels as the PRCROP override of the initial conditions,
            # which is keyed by idIni and is where the export reads it.
            "PRCROP": crop,
        }, ("CodePSpecies",))
        self.mapped("*CULTIVARS", "CR", "INGENO", "CNAME")
        return id_cultivar

    def policies(self, treatment: ex.Treatment, management_id: str,
                 order: int = 1) -> Dict[str, Any]:
        """The strategies of one season, and their dated operations.

        ``order`` is the season, and it is part of every policy and
        operation id: two seasons of a rotation may point at the same
        level, and the dates are stored relative to each one's own
        sowing.
        """
        codes: Dict[str, Any] = {}

        irrigation = self.x.level_for(treatment, "MI")
        codes["IrrigationPolicyCode"] = "0"
        if irrigation is not None:
            code = self.named(
                identity.policy(self.x.code, "MI", irrigation.number, order),
                self._offsets(irrigation.rows, "IDATE", treatment, "IRRIG"))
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
            self._irrigation_operations(
                irrigation, code, order,
                self._dates_are_relative(treatment, "IRRIG"))

        fertiliser = self.x.level_for(treatment, "MF")
        codes["InoFertiPolicyCode"] = "0"
        if fertiliser is not None:
            code = self.named(
                identity.policy(self.x.code, "MF", fertiliser.number, order),
                self._offsets((fertiliser,) + fertiliser.rows, "FDATE",
                              treatment, "FERTI"))
            codes["InoFertiPolicyCode"] = code
            # The first row of the level is an application like the
            # others: *FERTILIZERS is a list, so level.rows holds the
            # second one onwards.
            applications = (fertiliser,) + fertiliser.rows
            self.add("InorganicFertilizationPolicy", {
                "InorgFertiPolicyCode": code,
                "NumInorganicFerti": len(applications),
            }, ("InorgFertiPolicyCode",))
            relative = self._dates_are_relative(treatment, "FERTI")
            for number, application in enumerate(applications, start=1):
                self._fertiliser_operation(
                    application, code, fertiliser.number, number, order,
                    relative,
                )

        tillage = self.x.level_for(treatment, "MT")
        codes["SoilTillPolicyCode"] = "0"
        if tillage is not None:
            code = self.named(
                identity.policy(self.x.code, "MT", tillage.number, order),
                self._offsets((tillage,) + tillage.rows, "TDATE",
                              treatment, None))
            codes["SoilTillPolicyCode"] = code
            passes = (tillage,) + tillage.rows
            self.add("SoilTillPolicy", {
                "SoilTillPolicyCode": code,
                "NumTillOperations": len(passes),
            }, ("SoilTillPolicyCode",))
            for number, single in enumerate(passes, start=1):
                self._tillage_operation(single, code, tillage.number, number,
                                        order)

        residues = self.x.level_for(treatment, "MR")
        codes["OFertiPolicyCode"] = "0"
        if residues is not None:
            code = self.named(
                identity.policy(self.x.code, "MR", residues.number, order),
                self._offsets((residues,) + residues.rows, "RDATE",
                              treatment, "RESID"))
            codes["OFertiPolicyCode"] = code
            # *RESIDUES is a list, like *FERTILIZERS: the level itself is
            # the first application and level.rows holds the rest.
            applications = (residues,) + residues.rows
            self.add("OrganicFertilizationPolicy", {
                "OFertiPolicyCode": code,
                "NumOrganicFerti": len(applications),
            }, ("OFertiPolicyCode",))
            relative = self._dates_are_relative(treatment, "RESID")
            for number, application in enumerate(applications, start=1):
                self._residue_operation(
                    application, code, residues.number, number, order,
                    relative,
                )
        return codes

    #: ``*RESIDUES AND ORGANIC FERTILIZER``, one ruler over the whole
    #: corpus: ``@R RDATE RCOD RAMT RESN RESP RESK RINP RDEP RMET RENAME``.
    RESIDUE_SECTION = "*RESIDUES AND ORGANIC FERTILIZER"

    def _residue_type(self, code: Optional[str],
                      incorporated: bool) -> str:
        """A ``ListResidues`` row for one DSSAT material and placement.

        ``ListResidues`` is the reference table that says what a residue
        type is called in each model, so a residue DSSAT names has to
        become a row in it -- the same thing the import already does for
        ``RunoffTypes`` and ``ListCultivars``. The key carries both the
        material **and** whether it was incorporated, because MasterInput
        separates them (the fixture's own rows pair ``RE001`` on the
        surface with ``RE001`` ploughed in) and because the export reads
        the placement back from ``In_OnManure``.

        The Celsius and STICS columns stay empty: DSSAT says what its own
        code is and nothing about theirs, and inventing an equivalence
        would put a guess in a table other converters read as fact.
        """
        placement = "in" if incorporated else "on"
        material = (code or "").strip()
        key = f"{material or 'unspecified'}_{placement}"
        self.add("ListResidues", {
            "TypeResidues": key,
            "idresidueDssat": material or None,
            "NomResidueDssat": (
                f"DSSAT {material}" if material else "material not stated"
            ) + (", incorporated" if incorporated else ", left on the surface"),
        }, ("TypeResidues",))
        return key

    def _residue_operation(self, level: ex.Level, code: str,
                           policy_level: int, number: int,
                           order: int = 1,
                           relative: bool = False) -> None:
        """One organic application: its date, material, amount and placement.

        The inverse of ``dssatxconverter.writeBlockResidues``, which is
        what fixes each conversion: ``RESN`` and ``RESP`` are percentages
        there and fractions here (the export multiplies by 100), ``RAMT``
        is ``Qmanure`` unchanged, and ``RDEP`` says the placement -- 0 is
        on the surface, anything else is incorporated.
        """
        operation_id = identity.operation_in(code, number)
        depth = _number(level, "RDEP")
        incorporated = depth is None or depth != 0
        self.add("OrganicFOperations", {
            "idFertOrga": operation_id,
            "OFertiPolicyCode": code,
            "OFNumber": number,
            "Dferti": cv.day_offset(
                self.sowing_date, level.get("RDATE"), relative, "RESID",
            ) if relative or self.sowing_date else None,
            # Concentrations are percentages in the file and fractions in
            # MasterInput: the export writes 100 * NFerti.
            "NFerti": _percent_as_fraction(_number(level, "RESN")),
            "PFerti": _percent_as_fraction(_number(level, "RESP")),
            "Qmanure": _number(level, "RAMT"),
            "In_OnManure": "in" if incorporated else "on",
            "TypeResidues": self._residue_type(
                level.get("RCOD"), incorporated),
            # DSSAT gives a nitrogen percentage and no carbon one, so the
            # C:N ratio has no source here. Left null rather than assumed:
            # a ratio is what STICS and CELSIUS mineralise from.
            "CNferti": None,
        }, ("idFertOrga",))
        self.mapped(self.RESIDUE_SECTION,
                    "RDATE", "RCOD", "RAMT", "RESN", "RESP", "RDEP")
        self.structural(self.RESIDUE_SECTION, "RENAME")
        # RESK, RINP and RMET belong to the single application and the
        # export already reads them per idFertOrga. RDEP is stored twice
        # on purpose: as the placement, which MasterInput models, and as
        # DEPRES, which is the depth itself and which only an override
        # can carry back.
        for column, champ in (
            ("RESK", "RESK"), ("RINP", "RINP"), ("RMET", "RMET"),
            ("RDEP", "DEPRES"),
        ):
            self.override(
                OverrideLevel.OPERATION, RESIDUE_TABLE, champ,
                _text(level, column),
                rule=f"residue.{champ.casefold()}",
                section=self.RESIDUE_SECTION,
                idOperation=operation_id,
            )

    def _offsets(self, rows, column: str, treatment: ex.Treatment,
                 switch: Optional[str]):
        """The dates of a level as this season converts them.

        What names a policy: a level becomes a different policy only when
        its dates convert differently, which happens when the season's
        sowing differs -- ``EBPL8501.MZX`` gives residue level ``MR 1`` to
        a maize sown 84361 and to a fallow sown not at all, so one stores
        ``-4`` and the other nothing. Two treatments with the same level
        and the same sowing still share one policy.
        """
        relative = (switch is not None
                    and self._dates_are_relative(treatment, switch))
        offsets = []
        for row in rows:
            try:
                offsets.append(cv.day_offset(
                    self.sowing_date, row.get(column), relative, switch or "",
                ) if relative or self.sowing_date else None)
            except ValueError:
                # Reported where the row is mapped, with its own message.
                offsets.append("unreadable")
        return tuple(offsets)

    def _dates_are_relative(self, treatment: ex.Treatment,
                            switch: str) -> bool:
        """Whether this treatment dates a family of operations as DAP.

        The management switches of ``*SIMULATION CONTROLS`` are per
        treatment, not per experiment: ``ETMK0801.TFX`` writes ``FERTI D``
        under both of its SM levels, and a file may well mix them.
        """
        controls = self.x.level_for(treatment, "SM")
        if controls is None:
            return False
        return (controls.get(switch) or "").strip().upper() == "D"

    def _tillage_operation(self, level: ex.Level, code: str,
                           policy_level: int, number: int,
                           order: int = 1) -> None:
        """One tillage pass: its date, and its implement as an override."""
        offset = (
            cv.days_between(self.sowing_date, level.get("TDATE"))
            if self.sowing_date and level.get("TDATE") else None
        )
        operation_id = identity.operation_in(code, number)
        self.add("SoilTillageOperations", {
            "IdTillOp": operation_id,
            "SoilTillPolicyCode": code,
            "STNumber": number,
            "DSTill": offset,
        }, ("IdTillOp",))
        self.mapped("*TILLAGE AND ROTATIONS", "TDATE")
        self.structural("*TILLAGE AND ROTATIONS", "TNAME")
        for column in ("TIMPL", "TDEP"):
            self.override(
                OverrideLevel.OPERATION, "dssat_x_tillage", column,
                _text(level, column),
                rule=f"tillage.{column.casefold()}",
                section="*TILLAGE AND ROTATIONS",
                idOperation=operation_id,
            )

    def _irrigation_operations(self, level: ex.Level, code: str,
                               order: int = 1,
                               relative: bool = False) -> None:
        for number, row in enumerate(level.rows, start=1):
            offset = cv.day_offset(
                self.sowing_date, row.get("IDATE"), relative, "IRRIG",
            ) if relative or self.sowing_date else None
            operation_id = identity.operation_in(code, number)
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
                              policy_level: int, number: int,
                              order: int = 1,
                              relative: bool = False) -> None:
        offset = cv.day_offset(
            self.sowing_date, level.get("FDATE"), relative, "FERTI",
        ) if relative or self.sowing_date else None
        operation_id = identity.operation_in(code, number)
        self.add("InorganicFOperations", {
            "idFertInorg": operation_id,
            "InorgFertiPolicyCode": code,
            "IFNumber": number,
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

    def harvest_days(self, harvest: Optional[ex.Level],
                     relative: bool = False) -> int:
        """How long the season lasts, in days from sowing.

        From ``HDATE`` when the experiment declares a harvest, as the
        number of days after sowing -- which is what ``DHarvest`` means
        and what the export uses as the season's ceiling. The subtraction
        is done on day of year and corrected when the harvest falls in the
        year after the sowing, which a crop sown late does.

        With no ``*HARVEST DETAILS``, the experiment is asking to be
        harvested at maturity: a duration nobody wrote down, so
        :data:`DEFAULT_HARVEST_DAYS` stands in. Declaring 0 would be worse
        than a guess -- the export reads it as "no duration" and the
        season would run to the end of the simulation.
        """
        if harvest is None:
            return DEFAULT_HARVEST_DAYS
        if self.sowing_date is None:
            # A season with no sowing -- a fallow component of a rotation,
            # which 23 of the 58 in the corpus are. There is nothing to
            # count days from, so DHarvest carries the harvest's own day
            # of year and the export reads it that way when sowingdate is
            # null. DSSAT needs the date regardless: in sequence mode it
            # takes the year difference from it (MgmtOps.for:130).
            date_value = harvest.get("HDATE")
            if date_value is None:
                self.declare("*HARVEST DETAILS", "HDATE",
                             Coverage.NOT_APPLICABLE)
                return DEFAULT_HARVEST_DAYS
            self.mapped("*HARVEST DETAILS", "HDATE")
            if relative:
                # Nothing to count days after: HARVS 'D' dates the harvest
                # from a planting this season does not have.
                raise ValueError(
                    f"{self.x.code} has HARVS 'D', which dates the harvest"
                    f" {date_value!r} days after planting, in a season that"
                    " declares no planting; DHarvest would have nothing to"
                    " count from"
                )
            return cv.date_to_doy(date_value)
        date_value = harvest.get("HDATE")
        if date_value is None:
            self.declare("*HARVEST DETAILS", "HDATE",
                         Coverage.NOT_APPLICABLE)
            return DEFAULT_HARVEST_DAYS
        days = cv.day_offset(self.sowing_date, date_value, relative, "HARVS")
        if days is None:
            return DEFAULT_HARVEST_DAYS
        # Counted between dates, not between days of year with a 365-day
        # correction: 1992 is a leap year, so a season sown 92301 and
        # harvested 93126 is 191 days and not 190, and the export wrote
        # the harvest a day early.
        self.mapped("*HARVEST DETAILS", "HDATE")
        self.structural("*HARVEST DETAILS", "HNAME")
        return days

    def simulation_start(self, initial, controls, sowing_year, sowing_doy):
        """When the simulation begins: ``(year, day of year)``.

        From **``ICDAT``, the date of the initial conditions**, because
        that is the day the soil state is known and a simulation cannot
        begin before it. ``SDATE`` of the simulation controls is the
        fallback and the sowing date the last resort.

        DSSAT itself reads ``SDATE`` when ``START = S``
        (``ipexp.for:654``), and the two are the same date in a
        well-formed experiment -- ``BRPI0202`` has both at 02060. An
        experiment where they disagree is refused by
        ``applicability.reject_a_start_before_its_initial_conditions``
        rather than followed, which is a deliberate choice: a soil state
        measured after the simulation has begun is an inconsistency in the
        file, and reproducing it would mean carrying two notions of a
        start through the whole import.
        """
        measured = initial.get("ICDAT") if initial is not None else None
        declared = controls.get("SDATE") if controls is not None else None
        # SDATE when the soil state is known by then, which is the normal
        # case: 208 experiments of the corpus have the two on the same day
        # and 16 measure the soil first -- one of them 49 years earlier,
        # a generic profile, which is why ICDAT cannot simply win. The 42
        # where ICDAT comes *after* SDATE are refused by applicability
        # rather than reconciled here.
        if declared is not None and measured is not None:
            gap = cv.days_between(declared, measured)
            if gap is not None and gap <= 0:
                self.mapped("*SIMULATION CONTROLS", "SDATE")
                self.mapped("*INITIAL CONDITIONS", "ICDAT")
                return cv.yyddd_to_date(declared)
        for value, column, section in (
            (measured, "ICDAT", "*INITIAL CONDITIONS"),
            (declared, "SDATE", "*SIMULATION CONTROLS"),
        ):
            if value is None:
                continue
            try:
                start = cv.yyddd_to_date(value)
            except ValueError:
                continue
            self.mapped(section, column)
            return start
        return sowing_year, sowing_doy

    def simulation_end(self, sowing_year, sowing_doy, days):
        """When the simulation ends, from the sowing date and ``DHarvest``.

        The day the season closes, rolled into the following year when the
        duration runs past December -- which a crop sown late does.
        """
        if sowing_year is None or sowing_doy is None:
            return sowing_year, 365
        end = date(sowing_year, 1, 1) + timedelta(
            days=sowing_doy - 1 + int(days or 0)
        )
        return end.year, end.timetuple().tm_yday

    def rotation(self, number: int, components) -> None:
        """One treatment: one management, a season per component.

        An ordinary X file gives one component, so this is one management
        of one season -- eight of them for ``BRPI0202``. A sequence gives
        the rotation, and then it is **one** ``idMangt`` with a
        ``CropManagement`` row per ``SeasonOrder`` and **one**
        ``SimUnitList``, which is the shape the successive converter reads
        and what the fixture's ``ROT_MAIZE_PEANUT_3Y`` looks like.

        The simulation window spans the rotation: it starts at the first
        season's initial conditions and ends at the last season's harvest.
        """
        management_id = identity.management(self.x.code, number)
        # SeasonYearOffset counts from the simulation's start year,
        # because the export reconstructs each date as
        # StartYear + SeasonYearOffset. The offsets come from walking the
        # rotation in order -- see :meth:`rotation_offsets` -- and not
        # from the year digits of each season's own date, which a reused
        # level makes stale.
        offsets = self.rotation_offsets(components)
        seasons = []
        for order, component in enumerate(components, start=1):
            seasons.append(
                self.season(
                    management_id, component, order, offsets[order - 1],
                )
            )

        first, last = seasons[0], seasons[-1]
        if first["point_id"] and first["start_year"]:
            self.add("SimUnitList", {
                "idsim": identity.simulation(
                    first["point_id"], first["start_year"], management_id,
                ),
                "StartYear": first["start"][0],
                "StartDay": first["start"][1],
                "EndYear": last["end"][0],
                "EndDay": last["end"][1],
                "idPoint": first["point_id"],
                "idMangt": management_id,
                "idsoil": first["soil_id"],
                "idIni": first["id_ini"],
                "idOption": 1,
                "idExperiment": self.x.code,
            }, ("idsim",))

    def rotation_offsets(self, components) -> List[int]:
        """``SeasonYearOffset`` for each component, by walking the rotation.

        The offset counts from the simulation's start year, and the year
        of each season is found by advancing through the rotation rather
        than read from its own date -- because a season's date can carry
        a stale year. ``UFGA7804`` reuses planting level 1 for its first
        and fifth seasons, so the fifth carries ``78120`` while it happens
        in 1979; read from the digits, two seasons a year apart came out
        with the same offset and the export put them in the same year.

        So each season's reference day is its sowing, or its harvest when
        it has no sowing -- a fallow component -- and the year chosen is
        the first in which that day falls after the season before. On
        ``UFGA7804`` this gives 0, 0, 0, 1, 1, 2: bean, fallow and bean in
        1978, fallow and soybean in 1979, fallow in 1980.
        """
        start = self.simulation_start(
            self.x.level_for(components[0], "IC"),
            self.x.level_for(components[0], "SM"),
            None, None,
        )
        start_year, start_doy = start if start and start[0] else (None, None)
        if start_year is None:
            return [0] * len(components)

        offsets: List[int] = []
        year = start_year
        previous = start_doy or 1
        for component in components:
            day = self.reference_day_of(component)
            if day is None:
                offsets.append(year - start_year)
                continue
            # The first year in which this day falls after the one
            # before -- and the first season compares against the
            # simulation's own start day like any other, because a
            # simulation that opens on day 330 of 1988 and first sows on
            # day 124 sows in 1989.
            if day <= previous:
                year += 1
            offsets.append(year - start_year)
            previous = day
        return offsets

    def reference_day_of(self, treatment: ex.Treatment) -> Optional[int]:
        """The day of year a season is anchored on.

        Its sowing, or its harvest when it has no sowing: a fallow
        component of a rotation declares no planting level in 23 of the 58
        cases, and its own harvest date is the only date it has.
        """
        planting = self.x.level_for(treatment, "MP")
        sowing = planting.get("PDATE") if planting else None
        if sowing is not None:
            try:
                return cv.date_to_doy(sowing)
            except ValueError:
                return None
        harvest = self.x.level_for(treatment, "MH")
        date_value = harvest.get("HDATE") if harvest else None
        if date_value is None:
            return None
        try:
            return cv.date_to_doy(date_value)
        except ValueError:
            return None

    def season(self, management_id: str, treatment: ex.Treatment,
               order: int, year_offset: int = 0) -> Dict[str, Any]:
        """One season of one management, and what the rotation needs back.

        ``order`` is the ``SeasonOrder``, counted from 1 over the
        components in rotation order rather than taken from ``R``: a
        sequence numbers them contiguously, but nothing says it must.
        """
        planting = self.x.level_for(treatment, "MP")
        field = self.x.level_for(treatment, "FL")
        cultivar_level = self.x.level_for(treatment, "CU")
        initial = self.x.level_for(treatment, "IC")
        controls = self.x.level_for(treatment, "SM")

        # The sowing date in the file's own spelling, because the dated
        # operations are counted from it as a date and not as a day of
        # year: a rotation tills in April of the following year.
        self.sowing_date = planting.get("PDATE") if planting else None
        start_year, self.sowing_doy = (
            cv.yyddd_to_date(self.sowing_date)
            if self.sowing_date else (None, None)
        )
        self.start_year = start_year

        harvest = self.x.level_for(treatment, "MH")
        if harvest is not None:
            self.structural("*HARVEST DETAILS", "HNAME")
        harvest_days = self.harvest_days(
            harvest, self._dates_are_relative(treatment, "HARVS"))
        codes = self.policies(treatment, management_id, order)
        self.add("CropManagement", {
            "idMangt": management_id,
            "SeasonOrder": order,
            "PlantOrder": 1,
            "SeasonYearOffset": year_offset,
            "Idcultivar": self.cultivar(cultivar_level)
            if cultivar_level else None,
            "sdens": _number(planting, "PPOP"),
            "sowingdate": self.sowing_doy,
            "DHarvest": harvest_days,
            **codes,
        }, ("idMangt", "SeasonOrder", "PlantOrder"))
        self.mapped("*PLANTING DETAILS", "PDATE", "PPOP")
        self.structural("*PLANTING DETAILS", "PLNAME")
        self.structural("*TREATMENTS", "N", "R", "O", "C", "TNAME",
                        *ex.Treatment.POINTERS)

        for column in ("PLRS", "PLDP", "PPOE", "PLME", "PLDS", "PLRD",
                       "EDATE"):
            self.override(
                OverrideLevel.CROP_SEASON, "dssat_x_planting_detail", column,
                _text(planting, column),
                rule=f"planting.{column.casefold()}",
                section="*PLANTING DETAILS",
                idMangt=management_id, SeasonOrder=order,
                PlantOrder=1,
            )
        for column in ("PLWT", "PAGE", "PENV", "PLPH", "SPRL"):
            self.declare("*PLANTING DETAILS", column, Coverage.NOT_APPLICABLE)

        for column in ("HSTG", "HCOM", "HSIZE", "HPC", "HBPC"):
            self.override(
                OverrideLevel.CROP_SEASON, "dssat_x_harvest", column,
                _text(harvest, column),
                rule=f"harvest.{column.casefold()}",
                section="*HARVEST DETAILS",
                idMangt=management_id, SeasonOrder=order, PlantOrder=1,
            )

        if controls is not None:
            for column, (table, champ) in CONTROL_CHAMPS.items():
                self._override_named(
                    OverrideLevel.CROP_SEASON, table, champ, champ,
                    _text(controls, column),
                    f"controls.{champ.casefold()}",
                    idMangt=management_id, SeasonOrder=order,
                    PlantOrder=1,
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

        # The simulation starts when *SIMULATION CONTROLS says, not when
        # the crop is sown. BRPI0202 starts on day 60 and sows on 72, and
        # taking the sowing date as the start lost twelve days of soil
        # water: the round trip reported 26 mm less soil evaporation
        # (ESCM 123 against 97) and a season's water balance with it.
        start = self.simulation_start(
            initial, controls, start_year, self.sowing_doy,
        )
        self.declare("*SIMULATION CONTROLS", "SDATE",
                     Coverage.MAPPED if controls is not None
                     and "SDATE" in controls else Coverage.NOT_APPLICABLE)
        point_id = soil_id = None
        if field is not None:
            station = field.get("WSTA")
            if station and wthfile.station_key(station) in self.weather_by_station:
                point_id = self.weather(
                    self.weather_by_station[wthfile.station_key(station)]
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

        analysis = self.x.level_for(treatment, "SA")
        if analysis is not None:
            self.soil_analysis(
                analysis,
                self.soils_by_code.get(field.get("ID_SOIL"))
                if field else None,
                soil_id,
            )

        id_ini = self.initial_conditions(
            initial, self.soils_by_code.get(field.get("ID_SOIL"))
            if field else None,
        ) if initial else (
            self.default_initial_conditions(treatment)
            if treatment.get("IC") == 0 else None
        )
        return {
            "point_id": point_id,
            "soil_id": soil_id,
            "id_ini": id_ini,
            "start_year": start_year,
            "start": start,
            "end": self.simulation_end(
                start_year, self.sowing_doy, harvest_days,
            ),
        }

    # --- the whole experiment --------------------------------------------

    def run(self, soils: Mapping[str, ex.SoilProfile],
            weather: Mapping[str, ex.WeatherSeries]):
        self.soils_by_code = dict(soils)
        # Keyed by the whole WSTA field and not its first four
        # characters: one WSTA is one record, because DSSAT opens one file
        # per simulation. See wthfile.station_key.
        self.weather_by_station = {
            wthfile.station_key(code): series
            for code, series in weather.items()
        }
        self.sowing_doy = None
        self.sowing_date = None
        self.general()
        for number, components in self.x.rotations().items():
            self.rotation(number, components)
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


def _mean_over_depth(rows: Sequence[Mapping[str, Any]], name: str):
    """The depth-weighted mean of one column over a set of layers.

    What the profile row of ``InitialConditions`` has to carry, because
    the export reads it rather than the layers.
    """
    total = weight = 0.0
    upper = 0.0
    for row in rows:
        lower = row.get("Ldown")
        lower = float(lower) if lower is not None else upper
        thickness = max(lower - upper, 0.0)
        upper = lower
        value = row.get(name)
        if value is None or thickness <= 0:
            continue
        total += float(value) * thickness
        weight += thickness
    return total / weight if weight else None


def _layer_number_at(profile, depth) -> Optional[int]:
    """Which layer of ``profile`` holds ``depth``, numbered from 1."""
    if profile is None or depth is None:
        return None
    for number, layer in enumerate(profile.layers, start=1):
        bottom = _as_float(layer.get("SLB"))
        if bottom is not None and bottom >= float(depth):
            return number
    return len(profile.layers) or None


def _layer_at(profile, depth):
    """The soil layer that holds ``depth``, or the deepest one above it.

    An initial-conditions layer and a soil layer are numbered separately
    and need not line up, so they are matched by depth rather than by
    index -- which is what a reader of the two files does.
    """
    if profile is None or depth is None:
        return None
    for layer in profile.layers:
        bottom = _as_float(layer.get("SLB"))
        if bottom is not None and bottom >= float(depth):
            return layer
    return profile.layers[-1] if profile.layers else None


def map_experiment(
    experiment: ex.Experiment,
    oracle: DefaultOracle,
    soils: Optional[Mapping[str, ex.SoilProfile]] = None,
    weather: Optional[Mapping[str, ex.WeatherSeries]] = None,
):
    """``Experiment`` to ``ChangeSet``. Reads the dictionary, writes nothing."""
    return _Mapper(experiment, oracle).run(soils or {}, weather or {})
