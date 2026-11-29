"""The ids an import invents, as pure functions of what it read.

Deterministic, so that re-importing the same experiment lands on the same
rows instead of duplicating them; readable, so that a ``SimUnitList`` row
says where it came from; and namespaced by the experiment, except where an
entity is deliberately shared.

What is shared and what is not (architecture, section 11): a soil profile
and a weather station are **shared**, because a DSSAT soil id and a station
code are already namespaced by institute and site and two experiments at
one site really do use the same ones. Everything else -- managements,
initial conditions, policies, operations -- belongs to one experiment and
carries its code.
"""

from __future__ import annotations

__all__ = [
    "MAX_KEY",
    "management",
    "initial_conditions",
    "policy",
    "operation",
    "simulation",
    "point",
    "soil",
    "cultivar",
]

#: ``idMangt`` is ``VARCHAR(50)``, and the shorter keys around it are
#: narrower still. A name is checked rather than trusted, because a
#: silently truncated id collides with its neighbour.
MAX_KEY = 50


def _checked(name: str) -> str:
    if len(name) > MAX_KEY:
        raise ValueError(
            f"{name!r} is {len(name)} characters, over the {MAX_KEY} a"
            " MasterInput key column holds; a truncated id would collide"
            " with its neighbour"
        )
    return name


def management(experiment: str, treatment: int) -> str:
    """One management per treatment: ``BRPI0202MZ_T5``."""
    return _checked(f"{experiment}_T{treatment}")


def initial_conditions(experiment: str, level: int) -> str:
    """``BRPI0202MZ_IC2`` -- the file's own ``IC`` level."""
    return _checked(f"{experiment}_IC{level}")


def variant(base: str, index: int) -> str:
    """The ``index``-th distinct conversion of one level: ``..._IC1v2``.

    A level is shared by treatments whose context differs, and some of
    the conversions need that context: an initial water content is a
    percentage of available water, which needs the soil's ``SLLL`` and
    ``SDUL``, and an operation's date is an offset from the season's
    sowing. In ``GLOB1632.LTX``, 34 of 36 treatments point at ``IC 1``
    and their fields stand on 8 different profiles, so that one level has
    8 conversions; ``EBPL8501.MZX`` gives residue level ``MR 1`` to a
    maize sown 84361 and to a fallow sown not at all.

    So the number of entities is **the number of distinct conversions**,
    not the number of treatments and not the cross product with the
    soils: the first variant keeps the plain name, and a suffix appears
    only where the values genuinely differ. Nine treatments converting
    identically still share one set.
    """
    if index <= 1:
        return _checked(base)
    return _checked(f"{base}v{index}")


def policy(experiment: str, kind: str, level: int, season: int = 1) -> str:
    """A strategy, named by the pointer and the season: ``..._MI1S1``.

    ``kind`` is the treatment pointer -- ``MI`` irrigation, ``MF``
    fertiliser, ``MR`` residues, ``MT`` tillage -- so the id says which
    section of the file it came from.

    **The season is part of it**, because two seasons of a rotation may
    point at the same level and their dates are stored relative to their
    own sowing: ``UFGA7804`` irrigates under level ``MI 1`` in two
    seasons sown months apart, so the same DSSAT application becomes two
    different offsets. Keyed on the level alone they collided, which
    ``ChangeSetBuilder`` refused by name.
    """
    return _checked(f"{experiment}_{kind}{level}S{season}")


def operation(experiment: str, kind: str, level: int, number: int,
              season: int = 1) -> str:
    """One application: ``BRPI0202MZ_MI1S1_3``, the third of its policy."""
    return _checked(f"{experiment}_{kind}{level}S{season}_{number}")


def operation_in(policy_code: str, number: int) -> str:
    """The ``number``-th application of an already-named policy.

    Built from the policy's own id rather than from the level, so an
    operation follows its policy through :func:`variant`: the second
    distinct conversion of ``MR 1`` gives ``..._MR1S1v2_1`` and not a
    second claim on ``..._MR1S1_1``.
    """
    return _checked(f"{policy_code}_{number}")


def simulation(point_id: str, start_year: int, management_id: str,
               option: int = 1) -> str:
    """``idsim``, in the convention the rest of the package already uses.

    ``{idPoint}_{StartYear}_{idMangt}_{idOption}`` -- so it inherits the
    experiment's namespace through the management and needs none of its
    own.
    """
    return _checked(f"{point_id}_{start_year}_{management_id}_{option}")


def point(station: str) -> str:
    """A weather station, shared: ``BRPI``. Not namespaced."""
    return station[:4].upper()


def soil(code: str) -> str:
    """A soil profile, shared: ``BRPI020001``. Not namespaced."""
    return code.strip()


def cultivar(experiment: str, level: int) -> str:
    """``BRPI0202MZ_CU1``.

    Namespaced, unlike the soil and the station: ``INGENO`` identifies a
    genotype in a DSSAT ``.CUL`` file, but ``ListCultivars`` also carries
    the species and the cycle, which an experiment may describe
    differently from its neighbour.
    """
    return _checked(f"{experiment}_CU{level}")
