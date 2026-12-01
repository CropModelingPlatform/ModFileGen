"""``*_sta.xml`` read back into the properties of a weather station.

The simplest of the four: one ``<fichiersta>`` of ``<param nom=..>`` and
``<option nomParam=..>``, with no table at all. What it holds is the
station rather than the weather -- where it is, how high the instruments
are, which PET formula to use -- so it maps onto ``Coordinates`` and onto
the point overrides of a station, not onto ``RAclimateD``.

``latitude`` and ``altisimul`` have columns of their own --
``Coordinates.latitudeDD`` and ``Coordinates.altitude``, which is what
the dictionary's ``ACMEinputField`` declares them to be. The rest --
``zr`` the wind measurement height, ``patm``, ``aclim``, ``albveg``, the
Angström coefficients -- are model parameters the writer takes from the
ModelsDictionary, so they come back as overrides of the point and not as
measurements of it. That is the same division the soil reader makes, and
the same one the DSSAT import makes for ``WNDHT`` and ``REFHT``.

``altisimul`` is **not** ``altistation``. The station file carries both:
where the instruments are, and the altitude to simulate at. Only the
second has a column, and leaving it null wrote ``-99`` into
``station.txt`` -- silently, and with ``codaltitude`` at 2 in the station
this was found on, so the altitude correction of temperature was live and
the whole simulation shifted. ``altistation`` stays a point override.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional

from modfilegen.Importer.SticsImporter.parameters import parse_document, read_block

__all__ = ["MEASURED", "SticsStation", "read_station"]

#: The parameters that are properties of the place, and the MasterInput
#: column each one is.
MEASURED: Dict[str, str] = {
    "latitude": "latitudeDD",
    "altisimul": "altitude",
}


@dataclass(frozen=True)
class SticsStation:
    """One ``*_sta.xml``: where the station is, and how it is configured."""

    source_file: str
    measured: Dict[str, float] = field(default_factory=dict)
    #: Everything else the file sets, which the writer reads from the
    #: ModelsDictionary and which therefore belongs in point overrides.
    model_parameters: Dict[str, str] = field(default_factory=dict)
    options: Dict[str, str] = field(default_factory=dict)
    problems: tuple = ()

    @property
    def latitude(self) -> Optional[float]:
        return self.measured.get("latitudeDD")

    @property
    def altitude(self) -> Optional[float]:
        """``altisimul``: the altitude to simulate at, not the station's."""
        return self.measured.get("altitude")


def read_station(path) -> SticsStation:
    """Read one station file."""
    source = Path(path)
    root = parse_document(source, "fichiersta")
    block = read_block(root, name=source.stem)
    measured: Dict[str, float] = {}
    problems = []
    for parameter, column in MEASURED.items():
        value = block.within_bounds(parameter)
        if value is None:
            if parameter in block.params:
                problems.append(
                    f"{source.name}: {parameter} ="
                    f" {block.params[parameter]!r}, outside its own bounds"
                    if block.number(parameter) is not None else
                    f"{source.name}: {parameter} ="
                    f" {block.params[parameter]!r}"
                )
            continue
        measured[column] = value
    return SticsStation(
        source_file=str(source),
        measured=measured,
        model_parameters={
            name: value for name, value in block.params.items()
            if name not in MEASURED
        },
        options=dict(block.options),
        problems=tuple(problems),
    )
