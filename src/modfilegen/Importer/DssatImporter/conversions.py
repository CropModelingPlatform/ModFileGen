"""One inverse per conversion the export performs.

**The import must invert the conversion the export actually performs, not
one that looks right** (architecture, section 7). So every function here
is named after the export function it undoes, and a contract test asserts
the pair: change a conversion in the export and the test fails, naming the
inverse that has to follow.

Pure functions, with the context they need as an argument rather than read
from a connection, so the tests are arithmetic.
"""

from __future__ import annotations

from typing import Optional, Tuple

from modfilegen.Importer.provenance import Conversion

__all__ = [
    "YEAR_PIVOT",
    "calendar_year",
    "yyddd_to_date",
    "date_to_doy",
    "days_between",
    "day_offset",
    "RELATIVE_SWITCHES",
    "fine_earth_fraction",
    "from_fine_earth",
    "wind_from_km_per_day",
    "available_water_percent",
    "nitrogen_stock",
    "CLASSES",
]

#: Two digits of year do not say the century. The pivot is 30: ``76`` is
#: 1976 and ``02`` is 2002, which the experiment codes corroborate --
#: ``UFGA7601`` is a 1976 experiment and ``BRPI0202`` a 2002 one. No DSSAT
#: file in the corpus is dated after 2029 or before 1930.
YEAR_PIVOT = 30


def calendar_year(two_digits: int, pivot: int = YEAR_PIVOT) -> int:
    """``76`` to 1976, ``02`` to 2002."""
    return 1900 + two_digits if two_digits > pivot else 2000 + two_digits


def yyddd_to_date(value: str) -> Tuple[int, int]:
    """``'02072'`` to ``(2002, 72)``: the year and the day of year.

    Inverts ``dssatweatherconverter_v2:format_dssat_weather_date`` and the
    ``yyddd`` the X writers produce.

    **Both spellings are accepted.** DSSAT 4.8 reads a four-digit year as
    well as two -- ``Y4K_DOY`` in ``ipexp.for`` -- and newer files use it:
    ``UFGA7804.SQX`` writes ``2021001``. With two digits the century is
    context and not data, which is what :data:`YEAR_PIVOT` decides; with
    four there is nothing to guess.
    """
    text = str(value).strip()
    if not text.isdigit() or not 4 <= len(text) <= 7:
        raise ValueError(
            f"{value!r} is not a yyddd or yyyyddd date"
        )
    year, doy = int(text[:-3]), int(text[-3:])
    return (year if len(text) > 5 else calendar_year(year)), doy


def date_to_doy(value: str) -> int:
    """The day of year of a ``yyddd`` date, dropping the year."""
    return yyddd_to_date(value)[1]


def days_between(sowing: str, operation: str) -> Optional[int]:
    """How many days after sowing an operation falls.

    ``DIrrigation``, ``Dferti`` and ``DSTill`` are days from sowing, and
    the difference has to be between **dates** and not between days of
    year. A rotation breaks the shortcut: ``MSKB8901`` tills on 91115 in a
    season sown 90291, which is 189 days later -- while the days of year
    differ by -176, and the export then reconstructs April 1990 instead of
    April 1991. The successive converter caught it, refusing a season
    whose first operation preceded the one before.

    Negative is normal and meaningful: a pre-sowing tillage or an
    irrigation ten days before the crop goes in.
    """
    from datetime import date

    try:
        sowing_year, sowing_doy = yyddd_to_date(sowing)
        operation_year, operation_doy = yyddd_to_date(operation)
    except ValueError:
        return None
    return (
        date(operation_year, 1, 1).toordinal() + operation_doy
        - date(sowing_year, 1, 1).toordinal() - sowing_doy
    )


#: The ``*SIMULATION CONTROLS`` management switches that may read ``'D'``,
#: and the column whose dates each one then governs. ``PLANT`` is absent on
#: purpose: ``IPLTI`` has no ``'D'`` branch in DSSAT and the corpus writes
#: only ``'A'`` or ``'R'`` for it. ``RESID`` is listed because ``IRESI``
#: does take ``'D'`` (``OM_Place.for:345``), although residues are not
#: mapped yet.
RELATIVE_SWITCHES = {
    "IRRIG": "IDATE",
    "FERTI": "FDATE",
    "RESID": "RESDAY",
    "HARVS": "HDATE",
}


def day_offset(sowing: Optional[str], raw: Optional[str],
               relative: bool, switch: str = "") -> Optional[int]:
    """Days from sowing to an operation, however DSSAT wrote the date.

    DSSAT writes an operation's date one of two ways, and the management
    switch of ``*SIMULATION CONTROLS`` says which. With ``'R'`` the field
    is a ``yyddd`` date. With ``'D'`` it is a count of days after
    planting, and DSSAT does not treat it as a date at all:
    ``IPMAN.for:120`` skips the ``Y4K_DOY`` conversion for ``IIRRI ==
    'D'``, ``Fert_Place.for:256`` skips the rotation year shift for
    ``IFERI == 'D'``, and ``OM_Place.for:396`` compares the number
    against ``DAP``. ``0`` is the planting day itself
    (``OM_Place.for:347``).

    So for ``'D'`` the conversion is the identity: ``DIrrigation``,
    ``Dferti``, ``DSTill`` and ``DHarvest`` are already days from sowing,
    which is the same thing DSSAT's ``DAP`` counts. Only ``'R'`` needs
    arithmetic.

    This exists because the two were not told apart. ``days_between``
    returns ``None`` for a field it cannot read as a date, so a ``'D'``
    file either lost its dates in silence or, where the column is NOT
    NULL, reached SQLite and raised an ``IntegrityError`` out of the
    import. Here an unreadable value raises instead, naming the switch.
    """
    if raw is None or str(raw).strip() == "":
        return None
    if not relative:
        return days_between(sowing, raw)
    text = str(raw).strip()
    try:
        offset = int(text)
    except ValueError:
        raise ValueError(
            f"{switch or 'the management switch'} is 'D', so the date"
            f" {text!r} should be a count of days after planting"
        ) from None
    if offset < 0:
        # DSSAT discards the record: IPMAN.for:126 jumps back to the read
        # without keeping it, so the operation does not happen. Storing
        # the offset would make it happen before sowing instead, and
        # dropping the row silently would lose an application the file
        # wrote down. No row of the corpus takes this branch, so it is
        # refused rather than guessed at.
        raise ValueError(
            f"{switch or 'the management switch'} is 'D' and the date is"
            f" {text!r}; DSSAT discards an operation with a negative day"
            " after planting (IPMAN.for:126) and MasterInput has no way"
            " to say that an operation does not happen"
        )
    return offset


def fine_earth_fraction(coarse_fragments: Optional[float]) -> float:
    """Inverts ``dssatsoilconverter:fine_earth_fraction``."""
    if coarse_fragments is None:
        return 1.0
    return 1.0 - float(coarse_fragments) / 100.0


def from_fine_earth(
    whole_soil: Optional[float], coarse_fragments: Optional[float],
    percent: bool = False,
) -> Optional[float]:
    """A whole-soil value back to the fine-earth value stored here.

    Inverts the five conversions of ``dssatsoilconverter:layer_line``:
    ``SLLL``, ``SDUL``, ``SSAT``, ``SLOC`` and ``SLNI`` are all multiplied
    by the fine-earth fraction on the way out, and the water contents by a
    further 1/100 because ``MasterInput`` holds them as percentages.

    ``SLCF`` must be read **before** these five, since it is the context
    they need -- which is why the mapping is a dependency order and not a
    loop in file order.
    """
    if whole_soil is None:
        return None
    fine_earth = fine_earth_fraction(coarse_fragments)
    if fine_earth == 0:
        raise ValueError("a soil of 100% coarse fragments has no fine earth")
    value = float(whole_soil) / fine_earth
    return value * 100.0 if percent else value


def wind_from_km_per_day(km_per_day: Optional[float]) -> Optional[float]:
    """``173`` to 2.002315 m/s. Inverts ``wind * 86.4``.

    The stored m/s is **not** the original m/s, because DSSAT never held
    one: 173 km/day is 2.002315, not 2.0. It reprints as 173, so the file
    regenerates exactly and the run cannot differ -- a loss of
    representation and not of behaviour, which is why the round trip
    compares outputs.
    """
    if km_per_day is None:
        return None
    return float(km_per_day) / 86.4


def available_water_percent(
    water: Optional[float], lower_limit: Optional[float],
    upper_limit: Optional[float],
) -> Optional[float]:
    """``SH2O`` back to the percentage of available water.

    Inverts ``dssatxconverter:initial_water_content``, and needs the
    layer's own ``SLLL`` and ``SDUL`` -- context again.
    """
    if water is None or lower_limit is None or upper_limit is None:
        return None
    span = float(upper_limit) - float(lower_limit)
    if span == 0:
        return None
    return (float(water) - float(lower_limit)) / span * 100.0


def nitrogen_stock(
    concentration: Optional[float], bulk_density: Optional[float],
    depth: Optional[float],
) -> Optional[float]:
    """``SNO3`` or ``SNH4`` back to the stock ``MasterInput`` holds.

    Inverts the line ``dssatxconverter:writeBlockInitialConditionData``
    writes: ``10 * Ninit / (bd * SoilTotalDepth)``. DSSAT wants a
    concentration and the database keeps a stock, so the inverse needs
    the profile's bulk density and total depth -- context, and the reason
    the soil is mapped before the initial conditions.
    """
    if concentration is None or not bulk_density or not depth:
        return None
    return float(concentration) * float(bulk_density) * float(depth) / 10.0


#: The conversion class of each inverse, for the ledger. ``NOT_INVERTIBLE``
#: is not a defect: it is a loss of representation and not of behaviour, so
#: the round trip still passes -- it is recorded so that a reader of the
#: database knows the value was derived and not measured.
CLASSES = {
    "yyddd_to_date": Conversion.WITH_CONTEXT,
    "date_to_doy": Conversion.WITH_CONTEXT,
    "days_between": Conversion.WITH_CONTEXT,
    "from_fine_earth": Conversion.WITH_CONTEXT,
    "wind_from_km_per_day": Conversion.INVERTIBLE,
    "available_water_percent": Conversion.WITH_CONTEXT,
    "nitrogen_stock": Conversion.WITH_CONTEXT,
}
