"""``sols.xml`` read back into ``Soil`` and ``SoilLayers``.

One file holds every soil of a workspace -- 38 in JavaSTICS' ``example``
-- each a ``<sol nom=..>`` of scalar parameters, option choices and up to
five layer rows. A USM names one by its ``nomsol``.

The mapping is the inverse of
``Converter/SticsV11Converter/sticsparamsolconverter.py``, which writes
``param.sol`` from ``Soil`` and ``SoilLayers``, and that is what settles
each conversion rather than a reading of the STICS documentation:

================  ==========================================
STICS             MasterInput
================  ==========================================
``argi``          ``Soil.clay``
``norg``          ``Soil.OrganicNStock``
``pH``            ``Soil.pH``
``albedo``        ``Soil.albedo``
``ruisolnu``      ``Soil.RunoffType``, named through ``RunoffTypes``
``obstarac``      ``Soil.SoilRDepth``
``CsurNsol``      ``OrganicC / OrganicNStock``, so C comes back as a product
``epc``           a layer's thickness, ``Ldown - Lup``
``HCCF``          ``Wfc / bd``  -- **gravimetric**
``HMINF``         ``Wwp / bd``  -- **gravimetric**
``DAF``           ``bd``
``cailloux``      ``Soil.cf``, which is the profile's and not a layer's
================  ==========================================

``ruisolnu`` and ``cailloux`` are the two the writer does not read
straight. There is no ``Soil`` column for a runoff coefficient: the
writer reaches it through ``Soil.RunoffType`` into the ``RunoffTypes``
catalogue, so the import has to name a class rather than store a number,
which is :class:`~modfilegen.Importer.SticsImporter.catalogues.Catalogues`'
job. And ``cailloux`` is a column of a layer in STICS and a column of the
profile in MasterInput -- ``param.sol`` writes ``Soil.cf`` on all five
layer lines -- so a soil whose layers disagree is kept in part, the first
layer standing for the profile. Three of the 38 soils of JavaSTICS'
``example`` do disagree: ``Ser_Gr`` goes 40, 60, 85, 65, 65.

The two water contents are the conversion to be careful with. STICS
holds them per unit **mass** and MasterInput per unit **volume**, so the
inverse multiplies by the layer's own bulk density: a field capacity
read straight across would be wrong by a factor of 1.1 to 1.6. It is the
same class of trap as the fine-earth correction of the DSSAT soil, where
reading a value without its context quietly changes what it means.

``profhum``, ``calc``, ``concseuil``, ``q0``, ``pluiebat``, ``mulchbat``,
``zesx``, ``cfes``, ``z0solnu``, ``finert`` and ``penterui`` have no
column: the writer takes them from the ModelsDictionary, so reading them
back as data would turn a model default into a measurement. They are
returned as :attr:`SticsSoil.model_parameters` for an import to store as
soil overrides, which is where a value that differs from the default
belongs.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from modfilegen.Importer.SticsImporter.parameters import (
    Block,
    parse_document,
    read_block,
)

__all__ = [
    "LAYER_COLUMNS",
    "MEASURED",
    "RUNOFF",
    "MODEL_PARAMETERS",
    "SoilLayer",
    "SticsSoil",
    "read_soils",
    "find_soil",
]

#: The columns a layer row carries.
LAYER_COLUMNS: Tuple[str, ...] = (
    "epc", "HCCF", "HMINF", "DAF", "cailloux", "typecailloux", "infil", "epd",
)

#: The scalars that are measurements of the soil, and the MasterInput
#: column each one is.
MEASURED: Dict[str, str] = {
    "argi": "clay",
    "norg": "OrganicNStock",
    "pH": "pH",
    "albedo": "albedo",
    "obstarac": "SoilRDepth",
}

#: ``param.sol``'s own name for the bare-soil runoff coefficient. Kept out
#: of :data:`MEASURED` because it is not a column: it is a class of the
#: ``RunoffTypes`` catalogue, which only the target database can name.
RUNOFF = "ruisolnu"

#: The scalars the writer takes from the ModelsDictionary instead of from
#: the database. Read, but kept apart from the measurements: storing them
#: as data would turn a model default into something the soil was
#: measured to have.
MODEL_PARAMETERS: Tuple[str, ...] = (
    "profhum", "calc", "concseuil", "q0", "pluiebat", "mulchbat", "zesx",
    "cfes", "z0solnu", "finert", "penterui", "profimper", "ecartdrain",
    "ksol", "profdrain", "capiljour", "humcapil", "profdenit", "vpotdenit",
)


@dataclass(frozen=True)
class SoilLayer:
    """One layer, in MasterInput's terms.

    ``thickness`` is the file's ``epc``; ``upper`` and ``lower`` are the
    cumulative depths MasterInput stores, which the file does not give.
    """

    number: int
    thickness: float
    upper: float
    lower: float
    bulk_density: Optional[float]
    field_capacity: Optional[float]      # volumetric, Wfc
    wilting_point: Optional[float]       # volumetric, Wwp
    coarse_fragments: Optional[float]
    #: ``typecailloux``, ``infil`` and ``epd``: per-layer model
    #: parameters, which the writer reads as layer overrides.
    model_parameters: Dict[str, str] = None  # type: ignore[assignment]


@dataclass(frozen=True)
class SticsSoil:
    """One ``<sol>``: what was measured, and what the model was given."""

    name: str
    measured: Dict[str, float]
    layers: Tuple[SoilLayer, ...]
    model_parameters: Dict[str, str]
    options: Dict[str, str]
    source_file: str
    problems: Tuple[str, ...] = ()

    @property
    def total_depth(self) -> float:
        """The profile's depth, which is its layers' thicknesses summed.

        ``obstarac`` is the rooting depth and not the profile's, so it
        cannot stand in: a soil may be deeper than roots reach.
        """
        return self.layers[-1].lower if self.layers else 0.0

    #: ``CsurNsol`` when the file gave one inside its own declared bounds.
    carbon_nitrogen_ratio: Optional[float] = None
    #: ``ruisolnu``, to be named as a ``RunoffTypes`` class and not stored.
    runoff_coefficient: Optional[float] = None

    @property
    def coarse_fragments(self) -> Optional[float]:
        """``Soil.cf``: the profile's stones, which is its first layer's.

        STICS holds ``cailloux`` per layer and MasterInput per profile,
        and ``param.sol`` writes the profile value on every layer line.
        The first layer therefore stands for the profile, and
        :attr:`uneven_coarse_fragments` says when that lost something.
        """
        return self.layers[0].coarse_fragments if self.layers else None

    @property
    def uneven_coarse_fragments(self) -> Optional[Tuple[float, ...]]:
        """Every layer's ``cailloux`` when they do not agree, else ``None``.

        Returned rather than raised: the writer can only carry one, so a
        profile of stones is a limit of the export and not a defect in the
        source -- the same choice ``densinitial`` already makes.
        """
        values = tuple(
            layer.coarse_fragments or 0.0 for layer in self.layers)
        return values if len(set(values)) > 1 else None

    @property
    def organic_carbon(self) -> Optional[float]:
        """``CsurNsol * norg``, which is how the writer produced the ratio.

        Carbon is not written as such: the file carries the C:N ratio and
        the nitrogen stock, so carbon comes back as their product.

        ``None`` where the ratio is outside the bounds the file declares
        for it. ``CsurNsol`` says ``min="8.0" max="20.0"`` and 36 of the
        38 soils of JavaSTICS' ``example`` carry ``0.0000`` -- a ratio
        nobody entered. Multiplying that out would have written an
        organic carbon of zero for 36 soils, which is a measurement and
        not an absence.
        """
        if self.carbon_nitrogen_ratio is None:
            return None
        nitrogen = self.measured.get("OrganicNStock")
        if nitrogen is None:
            return None
        return self.carbon_nitrogen_ratio * nitrogen


def _carbon_nitrogen_ratio(block: Block) -> Optional[float]:
    """``CsurNsol``, or ``None`` where the file means "never entered".

    Two ways the file says it. Most soils declare the parameter's own
    range -- ``min="8.0" max="20.0"`` -- and carry ``0.0000``, outside
    it; four of JavaSTICS' ``example`` soils write
    ``<param nom="CsurNsol">0.0000</param>`` with no range at all, so the
    bounds cannot catch them. A ratio of carbon to nitrogen is a quotient
    of two positive masses and cannot be zero, so a non-positive value is
    an absence whether or not the file declared a range.

    It matters for 36 of 38 soils: multiplying a zero ratio by the
    nitrogen stock would write an organic carbon of zero, which reads as
    a measurement.
    """
    value = block.within_bounds("CsurNsol")
    if value is None or value <= 0:
        return None
    return value


def _layer_number(name: str, position: int) -> int:
    """``"layer 3"`` as 3, falling back on the row's position."""
    tail = name.rsplit(" ", 1)[-1] if name else ""
    return int(tail) if tail.isdigit() else position


def _read_layers(block: Block) -> Tuple[Tuple[SoilLayer, ...], Tuple[str, ...]]:
    layers: List[SoilLayer] = []
    problems: List[str] = []
    upper = 0.0
    for position, (name, values) in enumerate(block.tables, start=1):
        number = _layer_number(name, position)

        def value(column: str) -> Optional[float]:
            raw = values.get(column)
            if raw is None or not raw.strip():
                return None
            try:
                return float(raw)
            except ValueError:
                problems.append(f"{block.name} layer {number}: {column} = {raw!r}")
                return None

        thickness = value("epc")
        if thickness is None or thickness <= 0:
            # A soil with fewer than five layers still carries five rows,
            # the unused ones at 0.00. They are padding, not layers --
            # the same shape as a single-crop USM's second plante block.
            continue
        bulk_density = value("DAF")
        gravimetric_capacity = value("HCCF")
        gravimetric_wilting = value("HMINF")

        def volumetric(gravimetric: Optional[float]) -> Optional[float]:
            # STICS holds water per unit mass and MasterInput per unit
            # volume. Read straight across, a field capacity would be
            # wrong by the bulk density -- 1.1 to 1.6 in this corpus.
            if gravimetric is None or bulk_density is None:
                return None
            return gravimetric * bulk_density

        lower = upper + thickness
        layers.append(SoilLayer(
            number=number,
            thickness=thickness,
            upper=upper,
            lower=lower,
            bulk_density=bulk_density,
            field_capacity=volumetric(gravimetric_capacity),
            wilting_point=volumetric(gravimetric_wilting),
            coarse_fragments=value("cailloux"),
            model_parameters={
                column: values[column]
                for column in ("typecailloux", "infil", "epd")
                if column in values
            },
        ))
        upper = lower
    return tuple(layers), tuple(problems)


def _read_soil(block: Block, source: str) -> SticsSoil:
    problems: List[str] = []
    measured: Dict[str, float] = {}
    for parameter, column in MEASURED.items():
        value = block.number(parameter)
        if value is None:
            if parameter in block.params:
                problems.append(
                    f"{block.name}: {parameter} = {block.params[parameter]!r}")
            continue
        measured[column] = value
    layers, layer_problems = _read_layers(block)
    model = {
        name: block.params[name]
        for name in MODEL_PARAMETERS
        if name in block.params
    }
    # ``CsurNsol`` only where the file means one, by the same test
    # :attr:`SticsSoil.organic_carbon` uses. Stored unconditionally it said
    # two things at once: a zero was "never entered" for the column and
    # "the value" for the dictionary, so the first of the example's 36
    # zeroes became the imported baseline every soil then fell back on --
    # a soil carbon-to-nitrogen ratio of nought.
    if _carbon_nitrogen_ratio(block) is not None:
        model["CsurNsol"] = block.params["CsurNsol"]
    return SticsSoil(
        name=block.name,
        measured=measured,
        layers=layers,
        model_parameters=model,
        options=dict(block.options),
        source_file=source,
        problems=tuple(problems) + layer_problems,
        carbon_nitrogen_ratio=_carbon_nitrogen_ratio(block),
        runoff_coefficient=block.number(RUNOFF),
    )


def read_soils(path) -> Tuple[SticsSoil, ...]:
    """Every ``<sol>`` of a ``sols.xml``, in file order."""
    source = Path(path)
    root = parse_document(source, "sols")
    soils = tuple(
        _read_soil(read_block(element), str(source))
        for element in root.findall("sol")
    )
    if not soils:
        raise ValueError(f"{source}: no <sol> in this soil file")
    return soils


def find_soil(name: str, path) -> SticsSoil:
    """The soil a USM's ``nomsol`` names, refused by name when absent."""
    soils = read_soils(path)
    for soil in soils:
        if soil.name == name:
            return soil
    raise ValueError(
        f"{path}: no soil named {name!r}; it holds {len(soils)} soil(s)"
        f" and the nearest names are"
        f" {sorted(s.name for s in soils)[:3]}"
    )
