"""What an import must refuse, and say so before writing anything.

Stage 2 of ``docs/dssat_import_architecture.md``. Separate from the
mapping and **before** it, so that a refusal is never a half-written
database -- and refused *by name*, so that a survey of a corpus says what
is not covered instead of leaving a silence.

A refusal is an outcome and not a failure, which is the same distinction
``Converter/DssatConverter/applicability.py`` draws for the export: "this
is outside what the database can hold", not "something broke". So an
import over 300 experiments ends with a count per reason, which is the
honest measure of how much of DSSAT ``MasterInput`` covers.

Each rule is a named function with its own message and its own test, so
adding one is a function and an entry, never an edit to a growing
``if``.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Sequence, Tuple

from modfilegen.Importer.DssatImporter import conversions as cv
from modfilegen.Importer.DssatImporter import experiment as ex

__all__ = [
    "NotImportable",
    "RULES",
    "reject_a_start_before_its_initial_conditions",
    "reject_an_unknown_crop",
    "reject_a_chemical_application",
    "reject_an_environment_modification",
    "check",
    "survey",
]


class NotImportable(ValueError):
    """The experiment is outside what ``MasterInput`` can hold.

    Derived from ``ValueError``, which is what the import already raises
    and the command already catches, so nothing new has to handle it.
    """


def _crops(experiment: ex.Experiment) -> List[Tuple[ex.Treatment, str]]:
    found = []
    for components in experiment.rotations().values():
        for component in components:
            level = experiment.level_for(component, "CU")
            crop = (level.get("CR") if level else None) or experiment.crop
            found.append((component, str(crop).strip().upper()))
    return found


def reject_a_start_before_its_initial_conditions(
    experiment: ex.Experiment,
) -> None:
    """The soil state must be known before the simulation begins.

    The import takes the start of a simulation from ``ICDAT``: that is the
    day the soil state is known, and a simulation cannot begin before it.
    DSSAT reads ``SDATE`` instead when ``START = S``
    (``ipexp.for:654``), and in a well-formed experiment the two are the
    same date -- ``BRPI0202`` has both at 02060.

    Measuring the soil **before** the run begins is normal practice and
    is accepted: 16 experiments of the corpus do it, one of them 49 years
    earlier with a generic profile, and the start is then ``SDATE``.

    Measuring it **after** is the contradiction, and 42 experiments do
    that. ``UFGA7804`` is the case: it starts on 78110, sows on 78120 and
    samples its soil on 78166, after the crop is in the ground. Following
    it would mean carrying two notions of a start through the import --
    one for the window and one for the soil -- so it is refused by name,
    with both dates and the gap in the message.
    """
    disagreeing = []
    for components in experiment.rotations().values():
        first = components[0]
        initial = experiment.level_for(first, "IC")
        controls = experiment.level_for(first, "SM")
        declared = initial.get("ICDAT") if initial is not None else None
        start = controls.get("SDATE") if controls is not None else None
        if declared is None or start is None:
            continue
        # Only the inconsistent direction. The soil measured *before* the
        # run begins is normal practice -- 16 experiments of the corpus do
        # it, one of them 49 years earlier with a generic profile -- and
        # the start is then SDATE, with the soil state already known. The
        # soil measured *after* is the contradiction.
        gap = cv.days_between(start, declared)
        if gap is not None and gap > 0:
            disagreeing.append(
                f"treatment {first.treatment_number}: SDATE {start},"
                f" ICDAT {declared}, {gap} day(s) later"
            )
    if disagreeing:
        raise NotImportable(
            f"{experiment.code} begins on a different day from the one its"
            " initial conditions were measured on -- "
            + "; ".join(disagreeing)
            + ". The import starts a simulation at ICDAT, because the soil"
            " state cannot be known before it, and following both would"
            " mean carrying two notions of a start. Make the two agree in"
            " the experiment, or import it with a corrected ICDAT."
        )


def reject_an_unknown_crop(experiment: ex.Experiment) -> None:
    """A crop whose DSSAT plant model nothing here knows.

    The export builds the genotype file name from the crop and its model
    family -- ``MZ`` and ``CER`` give ``MZCER048`` -- so a crop in neither
    ``SMODEL`` nor ``MODEL_FAMILY`` would send it looking for a file that
    does not exist. Refused here, where the crop is named, rather than at
    run time where DSSAT reports a missing genotype.
    """
    from modfilegen.Importer.DssatImporter.mapping import MODEL_FAMILY

    declared = {
        str(controls.get("SMODEL") or controls.get("MODEL") or "").upper()
        for controls in experiment.simulation_controls.values()
    }
    unknown = sorted({
        crop for _, crop in _crops(experiment)
        if crop != "FA" and crop not in MODEL_FAMILY
        and not any(name.startswith(crop) for name in declared if name)
    })
    if unknown:
        raise NotImportable(
            f"{experiment.code} grows {', '.join(unknown)}, and neither its"
            " SMODEL nor MODEL_FAMILY says which DSSAT plant model that is."
            " The export would look for a genotype file that does not"
            " exist."
        )


def reject_a_chemical_application(experiment: ex.Experiment) -> None:
    """``*CHEMICAL APPLICATIONS`` has no home in ``MasterInput``.

    Only refused when a treatment actually points at one: 60 files carry
    the section and most use none of it, and refusing those would be
    refusing an experiment for a block DSSAT itself ignores.
    """
    using = [
        component.treatment_number
        for components in experiment.rotations().values()
        for component in components
        if component.uses("MC")
    ]
    if using:
        raise NotImportable(
            f"{experiment.code} applies chemicals in treatment(s)"
            f" {', '.join(str(n) for n in sorted(set(using)))}, and"
            " MasterInput has no chemical applications."
        )


def reject_an_environment_modification(experiment: ex.Experiment) -> None:
    """``*ENVIRONMENT MODIFICATIONS`` likewise, and likewise only when used.

    This is also the section whose header does not describe its own
    fields, so the ruler mis-splits it -- another reason not to pretend it
    was understood.
    """
    using = [
        component.treatment_number
        for components in experiment.rotations().values()
        for component in components
        if component.uses("ME")
    ]
    if using:
        raise NotImportable(
            f"{experiment.code} modifies the environment in treatment(s)"
            f" {', '.join(str(n) for n in sorted(set(using)))} -- raised"
            " CO2, shifted temperature -- and MasterInput has no"
            " environment modifications."
        )


#: Every rule, in the order they are applied.
#:
#: A fallow season was refused here for a while, and should not have been:
#: DSSAT writes it as a component of a rotation with a cultivar line of
#: its own and a planting record, so it is a season of the management like
#: any other and the database must hold it. What it does not have is
#: genotype files, which is the export's business and is handled there.
#: The dated operation sections of a treatment, as ``(pointer, column)``.
#: A level's own row and its sub-rows are both read, because
#: ``*FERTILIZERS``, ``*RESIDUES`` and ``*TILLAGE`` are lists.
DATED_OPERATIONS: Tuple[Tuple[str, str], ...] = (
    ("MT", "TDATE"), ("MI", "IDATE"), ("MF", "FDATE"), ("MR", "RDATE"),
)


def _ordinal(raw) -> int:
    """A ``yyddd`` field as a day number, for comparing two of them."""
    from datetime import date

    year, doy = cv.yyddd_to_date(str(raw))
    return date(year, 1, 1).toordinal() + doy - 1


def _first_operation(experiment: ex.Experiment, component) -> int:
    """The earliest dated operation of one rotation component, or its sowing."""
    days = []
    planting = experiment.level_for(component, "MP")
    if planting is not None and planting.get("PDATE"):
        try:
            days.append(_ordinal(planting.get("PDATE")))
        except ValueError:
            pass
    for pointer, column in DATED_OPERATIONS:
        level = experiment.level_for(component, pointer)
        if level is None:
            continue
        for row in (level,) + level.rows:
            raw = row.get(column)
            if not raw:
                continue
            try:
                days.append(_ordinal(raw))
            except ValueError:
                continue
    return min(days) if days else 0


def _season_end(experiment: ex.Experiment, component) -> int:
    """When a rotation component is taken off, from its own ``HDATE``."""
    harvest = experiment.level_for(component, "MH")
    if harvest is None or not harvest.get("HDATE"):
        return 0
    try:
        return _ordinal(harvest.get("HDATE"))
    except ValueError:
        return 0


def reject_an_operation_before_the_previous_season_ends(
    experiment: ex.Experiment,
) -> None:
    """A season's operations must fall after the one before it is taken off.

    A season **owns the operations that precede its own sowing**, so the
    successive converter closes a season the day before the next
    season's first operation rather than the day before its sowing: the
    fixture's rotation irrigates ten days before the peanut goes in and
    that irrigation belongs to the peanut. STICS v11 states the same
    rule, and that the two agree is the invariant the whole comparison
    between models rests on -- the same database must describe the same
    calendar to both.

    That rule has no room for a season whose first operation falls before
    the previous season is harvested, because the season would have to
    begin before the one before it ends. ``CHWC0012.SQX`` does exactly
    that: its wheat is sown 11304 and its seedbed tillage is at 11298,
    which is before the cotton of the season before is taken off on
    11300. Nothing is wrong with the field operation -- a seedbed is
    prepared while the previous crop still stands -- but a DSSAT sequence
    runs its components strictly one after another, so the experiment
    cannot be laid out as one.

    Refused here rather than halfway through the export, so that nothing
    is written to MasterInput that could not be run.
    """
    for number, components in experiment.rotations().items():
        if len(components) < 2:
            continue
        for index in range(1, len(components)):
            end = _season_end(experiment, components[index - 1])
            start = _first_operation(experiment, components[index])
            if not end or not start or start > end:
                continue
            raise NotImportable(
                f"{experiment.code} treatment {number} season"
                f" {components[index].season} has an operation on"
                f" {_as_yyddd(start)}, before season"
                f" {components[index - 1].season} is harvested on"
                f" {_as_yyddd(end)}. A DSSAT sequence runs its components"
                " one strictly after another, and a season owns the"
                " operations that precede its own sowing, so there is no"
                " season boundary that holds both -- the field operation"
                " is fine, the layout as a sequence is not"
            )


def _as_yyddd(ordinal: int) -> str:
    from datetime import date

    value = date.fromordinal(ordinal)
    return f"{value.year % 100:02d}{value.timetuple().tm_yday:03d}"


RULES: Tuple[Callable[[ex.Experiment], None], ...] = (
    reject_a_start_before_its_initial_conditions,
    reject_an_unknown_crop,
    reject_a_chemical_application,
    reject_an_environment_modification,
    reject_an_operation_before_the_previous_season_ends,
)


def check(experiment: ex.Experiment) -> None:
    """Raise :class:`NotImportable` on the first rule that refuses."""
    for rule in RULES:
        rule(experiment)


def survey(experiments: Sequence[ex.Experiment]) -> Dict[str, List[str]]:
    """``{reason: the experiments refused for it}``, plus ``"importable"``.

    What a run over a corpus reports. The reason is the rule's name, so
    the answer groups rather than lists three hundred messages.
    """
    found: Dict[str, List[str]] = {"importable": []}
    for experiment in experiments:
        reason = "importable"
        for rule in RULES:
            try:
                rule(experiment)
            except NotImportable:
                reason = rule.__name__
                break
        found.setdefault(reason, []).append(experiment.code)
    return found
