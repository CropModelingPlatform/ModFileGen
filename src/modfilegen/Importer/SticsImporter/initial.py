"""``*_ini.xml`` read back into ``InitialConditions`` and its layers.

This is the one file of a workspace that does not use ``<param nom=..>``:
its vocabulary is its own -- ``<plante dominance=..>`` with ``stade0``,
``lai0``, ``zrac0``, a ``<sol>`` of ``Hinitf``, ``NO3initf`` and
``NH4initf`` each spread over five ``<horizon nh=..>`` elements, and a
``<snow>``.

**Reading it needs the soil.** The mapping is the inverse of
``Converter/SticsV11Converter/sticsficiniconverter.py``, and the water
content it writes is

.. code-block:: python

    hinit = (Wwp + WStockinit * (Wfc - Wwp) / 100.0) / bd

so ``Hinitf`` is a **gravimetric** water content while ``WStockinit`` is
a **percentage of the layer's available water**. Inverting it needs that
layer's wilting point, field capacity and bulk density -- which live in
the soil, not here. It is the same dependency the DSSAT import has, where
an initial water content could not be read without the profile.

``NO3initf`` and ``NH4initf`` cross unchanged, into ``Ninit`` and
``NH4initf``.

A file always carries five horizons and a soil rarely has five layers:
the writer pads with zeros, so a horizon beyond the soil's layers is
padding and not a measurement of zero water.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from modfilegen.Importer.SticsImporter.parameters import parse_document

__all__ = [
    "HORIZON_SERIES",
    "InitialLayer",
    "PlantState",
    "SticsInitialConditions",
    "read_initial_conditions",
    "available_water_percent",
]

#: The ``<sol>`` series, and the MasterInput column each one becomes.
HORIZON_SERIES: Dict[str, str] = {
    "Hinitf": "WStockinit",
    "NO3initf": "Ninit",
    "NH4initf": "NH4initf",
}

#: The scalars a ``<plante>`` block initialises a crop with.
PLANT_SCALARS: Tuple[str, ...] = ("stade0", "lai0", "magrain0", "zrac0")


def available_water_percent(
    gravimetric: float, wilting_point: float, field_capacity: float,
    bulk_density: float,
) -> Optional[float]:
    """Invert the ``Hinitf`` the writer computes.

    ``None`` when the layer cannot say: a zero bulk density, or a wilting
    point and a field capacity that are equal, which would divide by
    zero rather than give 0 %.
    """
    if not bulk_density or field_capacity == wilting_point:
        return None
    return 100.0 * (gravimetric * bulk_density - wilting_point) / (
        field_capacity - wilting_point)


@dataclass(frozen=True)
class InitialLayer:
    """One layer's initial state, in MasterInput's terms."""

    number: int
    upper: float
    lower: float
    water_percent: Optional[float]     # WStockinit
    nitrate: Optional[float]           # Ninit
    ammonium: Optional[float]          # NH4initf
    #: The file's own gravimetric water content, kept so that a round
    #: trip can be checked against what was read rather than recomputed.
    gravimetric_water: Optional[float] = None


@dataclass(frozen=True)
class PlantState:
    """What a ``<plante>`` block initialises, by dominance."""

    dominance: int
    values: Dict[str, str] = field(default_factory=dict)

    @property
    def sown(self) -> bool:
        """Whether the block describes a crop at all.

        The second block of a single-crop file carries empty elements,
        the same padding as ``usms.xml`` and a soil's unused layer rows.
        """
        return any(value for value in self.values.values())


@dataclass(frozen=True)
class SticsInitialConditions:
    """One ``*_ini.xml``, read against the soil it initialises."""

    source_file: str
    layers: Tuple[InitialLayer, ...]
    plants: Tuple[PlantState, ...]
    snow: Dict[str, str] = field(default_factory=dict)
    #: The horizons the file carried past the soil's layers, which the
    #: writer pads with zeros. Counted rather than dropped silently.
    padding_horizons: int = 0
    problems: Tuple[str, ...] = ()

    @property
    def grown_plants(self) -> Tuple[PlantState, ...]:
        return tuple(plant for plant in self.plants if plant.sown)


def _horizons(element, name: str) -> Dict[int, str]:
    """``{nh: text}`` for one ``<sol>`` series."""
    series = element.find(name)
    if series is None:
        return {}
    found: Dict[int, str] = {}
    for horizon in series.findall("horizon"):
        raw = horizon.get("nh")
        if raw is None or not raw.isdigit():
            continue
        found[int(raw)] = (horizon.text or "").strip()
    return found


def _number(values: Dict[int, str], index: int) -> Optional[float]:
    raw = values.get(index)
    if raw is None or not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def read_initial_conditions(path, soil_layers: Sequence) -> SticsInitialConditions:
    """Read one ``*_ini.xml`` against the layers of its soil.

    ``soil_layers`` are :class:`~modfilegen.Importer.SticsImporter.soil.SoilLayer`
    objects, in order, and they decide two things: how many horizons are
    layers rather than padding, and -- through their wilting point, field
    capacity and bulk density -- what the file's gravimetric water
    content means as a percentage of available water.
    """
    source = Path(path)
    root = parse_document(source, "initialisations")
    problems: List[str] = []

    plants: List[PlantState] = []
    for index, element in enumerate(root.findall("plante"), start=1):
        raw = element.get("dominance")
        dominance = int(raw) if raw and raw.isdigit() else index
        values = {}
        for name in PLANT_SCALARS:
            child = element.find(name)
            if child is not None:
                values[name] = (child.text or "").strip()
        plants.append(PlantState(dominance=dominance, values=values))

    soil_element = root.find("sol")
    series = {
        name: _horizons(soil_element, name) for name in HORIZON_SERIES
    } if soil_element is not None else {name: {} for name in HORIZON_SERIES}
    if soil_element is None:
        problems.append("no <sol> block, so nothing initialises the profile")

    declared = max((max(found) for found in series.values() if found), default=0)
    layers: List[InitialLayer] = []
    for position, soil_layer in enumerate(soil_layers, start=1):
        gravimetric = _number(series["Hinitf"], position)
        water = None
        if gravimetric is not None:
            if (soil_layer.wilting_point is None
                    or soil_layer.field_capacity is None
                    or soil_layer.bulk_density is None):
                problems.append(
                    f"layer {position}: the soil gives no Wwp, Wfc or bd, so"
                    f" Hinitf {gravimetric} cannot become a percentage of"
                    " available water"
                )
            else:
                water = available_water_percent(
                    gravimetric,
                    soil_layer.wilting_point,
                    soil_layer.field_capacity,
                    soil_layer.bulk_density,
                )
                if water is None:
                    problems.append(
                        f"layer {position}: Wwp equals Wfc or bd is zero, so"
                        " there is no available water to be a percentage of"
                    )
        layers.append(InitialLayer(
            number=soil_layer.number,
            upper=soil_layer.upper,
            lower=soil_layer.lower,
            water_percent=water,
            nitrate=_number(series["NO3initf"], position),
            ammonium=_number(series["NH4initf"], position),
            gravimetric_water=gravimetric,
        ))

    snow_element = root.find("snow")
    snow = {
        child.tag: (child.text or "").strip()
        for child in (snow_element if snow_element is not None else ())
    }
    return SticsInitialConditions(
        source_file=str(source),
        layers=tuple(layers),
        plants=tuple(plants),
        snow=snow,
        padding_horizons=max(0, declared - len(soil_layers)),
        problems=tuple(problems),
    )
