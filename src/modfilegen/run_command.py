"""Driving one model run from the command line.

A notebook was the only way to start a model: it needs its paths edited by
hand in a cell, it reports success by printing, and it returns no exit
status, so nothing -- not a student, not CI -- can check whether the run
worked. This turns the same sequence into one command.

The command only fills ``GlobalVariables`` and calls the dispatcher the
notebooks call. Nothing is reimplemented here and nothing runs per
simulation, so the parallel path and its performance are untouched.
"""

import argparse
import hashlib
import os
import re
from pathlib import Path, PurePath

from modfilegen import GlobalVariables, engines, soil_repository


class Model:
    """How one model is selected and configured from the command line."""

    def __init__(
        self, label, dispatch, engine_by_version, default_version=None,
        version_key=None, mode_key=None, modes=("standard",),
        needs_cultivars=False, needs_celsius_db=False, needs_package=False,
        survey=None,
    ):
        self.label = label
        #: Name of the dispatcher in modfilegen.Converter, called as-is.
        self.dispatch = dispatch
        #: Version accepted on the command line -> name in modfilegen.engines.
        self.engine_by_version = dict(engine_by_version)
        self.default_version = default_version
        self.version_key = version_key
        self.mode_key = mode_key
        self.modes = tuple(modes)
        self.needs_cultivars = needs_cultivars
        self.needs_celsius_db = needs_celsius_db
        self.needs_package = needs_package
        #: "module:function" counting the crop-seasons this model can run.
        #: Only DSSAT declines work today; a model without one is assumed
        #: able to simulate everything the database asks for.
        self.survey = survey

    @property
    def versions(self):
        return tuple(self.engine_by_version)


MODELS = {
    "stics": Model(
        label="STICS",
        dispatch="run_stics",
        engine_by_version={"v9": "stics_v9", "v11": "stics_v11"},
        default_version="v11",
        version_key="stics_version",
        mode_key="stics_mode",
        modes=("standard", "successive"),
        needs_cultivars=True,
        # STICS reads <package>/data/stics_params when it exists, and v11
        # successive refuses to start without the key set at all.
        needs_package=True,
    ),
    "dssat": Model(
        label="DSSAT",
        dispatch="run_dssat",
        engine_by_version={"v47": "dssat_v47", "v48": "dssat_v48"},
        default_version="v47",
        version_key="dssat_version",
        mode_key="dssat_mode",
        modes=("standard", "successive"),
        needs_cultivars=True,
        survey="modfilegen.Converter.DssatConverter.applicability:survey",
    ),
    "apsim": Model(
        label="APSIM Next Generation",
        dispatch="run_apsim",
        engine_by_version={"ng": "apsim"},
        default_version="ng",
    ),
    "celsius": Model(
        label="CELSIUS",
        dispatch="run_celsius",
        engine_by_version={"v3": "celsius_v3", "v32": "celsius_v32"},
        default_version="v3",
        version_key="celsius_version",
        mode_key="celsius_mode",
        modes=("standard", "successive"),
        needs_celsius_db=True,
    ),
}


class Problem(Exception):
    """A misconfiguration to report as a message, not a traceback."""


def _existing(path, what):
    resolved = Path(path).expanduser()
    if not resolved.exists():
        raise Problem(f"{what} does not exist: {resolved}")
    return resolved


def _catalogue(path):
    """An existing catalogue file, or ``None`` when the option was absent."""
    return None if path is None else str(_existing(path, "the catalogue file"))


def settings(arguments):
    """The ``GlobalVariables`` this run needs, as a plain dict.

    Returned rather than applied, so a caller can see the whole decision --
    and so a test can check it without running a model.
    """
    model = MODELS[arguments.model]

    version = arguments.version or model.default_version
    if version not in model.engine_by_version:
        raise Problem(
            f"{model.label} has no version {version!r}; expected "
            + " or ".join(repr(known) for known in model.versions)
        )
    if arguments.mode not in model.modes:
        raise Problem(
            f"{model.label} has no {arguments.mode!r} mode; expected "
            + " or ".join(repr(known) for known in model.modes)
        )

    missing = [
        "--" + name.replace("_", "-")
        for name in NEEDED if not getattr(arguments, name, None)
    ]
    if missing:
        raise Problem(
            f"{', '.join(missing)} must be set, on the command line or in a"
            " configuration file given with --config"
        )

    output = Path(arguments.out).expanduser()
    temporary = Path(arguments.temp).expanduser() if arguments.temp else output / "temp"

    values = {
        "dbMasterInput": str(_existing(arguments.master_input, "the MasterInput database")),
        "dbModelsDictionary": str(
            _existing(arguments.models_dictionary, "the ModelsDictionary database")
        ),
        "directorypath": str(output),
        "tempDir": str(temporary),
        "nthreads": arguments.threads,
        "parts": arguments.parts,
        # Keeping the intermediate USM directories is the default here, and
        # the opposite of the library default: on a first run they are the
        # only evidence of what the engine was given. --delete-intermediate
        # asks for the library behaviour.
        "dt": 1 if arguments.delete_intermediate else 0,
        "dailyoutput": 1 if arguments.daily_output else 0,
        # Estimation and output choices. Set here rather than left to the
        # module defaults, because settings() is what reaches a worker:
        # GlobalVariables does not cross into a loky process, so an option
        # the CLI does not carry takes effect at one thread and not above
        # it. albedoStrategy did exactly that -- SALB came out 0.28 at
        # --threads 1 and 0.30 at 4, for the same request.
        "albedoStrategy": arguments.albedo_strategy,
        "sticsv11Q0Strategy": arguments.q0_strategy,
        "thirdyear": 1 if arguments.third_year else 0,
        "outputSelection": arguments.output_selection,
        "outputVariablesConfig": _catalogue(arguments.output_variables),
        "outputSelectionsConfig": _catalogue(arguments.output_selections),
        "profileVariablesConfig": _catalogue(arguments.profile_variables),
        # Axe propre: une campagne peut vouloir toutes les variables de fin
        # de cycle et trois variables journalieres, ou l'inverse.
        "dailySelection": arguments.daily_selection,
        "dailyVariablesConfig": _catalogue(arguments.daily_variables),
    }

    request = getattr(arguments, 'selected_time_outputs', None)
    if request is not None:
        from collections.abc import Mapping
        from modfilegen.output_configuration import OutputConfiguration, OutputConfigurationError, _load_yaml
        from modfilegen.selected_time_outputs import configured
        try:
            if not isinstance(request, Mapping):
                request = _load_yaml(Path(request))
            catalogue = OutputConfiguration.from_files(
                values['outputVariablesConfig'], values['outputSelectionsConfig'],
                values['profileVariablesConfig'])
            plan = configured(catalogue, request)
            if plan.enabled and not (arguments.model == 'dssat' or
                                     arguments.model == 'stics' and version == 'v11'):
                raise OutputConfigurationError('selected_time_outputs supports STICS v11 and DSSAT')
            values['selectedTimeOutputs'] = dict(request)
            if plan.enabled:
                values['dailyoutput'] = 1
        except (OutputConfigurationError, OSError, TypeError) as error:
            raise Problem(str(error)) from error
    else:
        values['selectedTimeOutputs'] = None

    if model.version_key:
        values[model.version_key] = version
    if model.mode_key:
        values[model.mode_key] = arguments.mode
    if model.needs_package:
        # The directory holding this installed package, not a path the
        # caller has to know: it only carries optional STICS overrides.
        values["package"] = str(Path(__file__).resolve().parent)
    if model.needs_cultivars:
        if not arguments.cultivars:
            raise Problem(
                f"{model.label} needs --cultivars: the folder holding its "
                "plant and genotype files"
            )
        values["pltfolder"] = str(_existing(arguments.cultivars, "the cultivars folder"))
    if model.needs_celsius_db:
        if not arguments.celsius_db:
            raise Problem(f"{model.label} needs --celsius-db")
        values["dbCelsius"] = str(_existing(arguments.celsius_db, "the CELSIUS database"))

    if arguments.executable:
        engine = model.engine_by_version[version]
        values[engines.ENGINES[engine].config_key] = str(
            _existing(arguments.executable, "the engine executable")
        )

    return values


def _digest(path):
    """SHA-256 of one file, read in blocks so a large output is not loaded."""
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


#: Every model names its summary CSV "<uuid4>_<model>.csv", so that parallel
#: runs and successive runs into one directory cannot collide. The identifier
#: belongs to the run, not to the content.
_RUN_ID = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}_", re.I
)


def comparable_name(name):
    """``name`` with a leading run identifier replaced by a fixed token.

    Without this the manifest could not do the one job it has. Two runs of
    the same inputs produce the same bytes under different names, so a diff
    of the two manifests would report every file as changed and nothing as
    equal -- the opposite of the truth.
    """
    head, _, tail = name.rpartition("/")
    replaced = _RUN_ID.sub("<run-id>_", tail)
    return f"{head}/{replaced}" if head else replaced


def manifest(output, skip=()):
    """``(relative path, sha256)`` for every file under ``output``.

    Paths use forward slashes, a leading run identifier is replaced, and the
    rows are sorted, so a manifest made on Windows can be compared with one
    made on Linux byte for byte. That comparison is the point: it is how a
    run on a student's machine is checked against a known-good one.
    """
    output = Path(output)
    skipped = {Path(path).resolve() for path in skip}
    rows = []
    for path in sorted(output.rglob("*")):
        if not path.is_file():
            continue
        resolved = path.resolve()
        if any(
            resolved == ignored or ignored in resolved.parents for ignored in skipped
        ):
            continue
        name = "/".join(PurePath(path.relative_to(output)).parts)
        rows.append((comparable_name(name), _digest(path)))
    return sorted(rows)


def write_manifest(destination, rows, stream=None):
    from modfilegen import text_files

    with open(destination, "w", **text_files.WRITE) as handle:
        for name, digest in rows:
            handle.write(f"{digest}  {name}\n")
    if stream is not None:
        stream.write(f"{len(rows)} files listed in {destination}\n")


def crop_seasons(database, model, mode):
    """What the database asks of this model, and what it can take on.

    A ``SimUnitList`` row is not a simulation: a management carries seasons
    and plants, so five rows asked for ten crop-seasons on the fixture this
    was written against. Counting rows understated the work by half, which
    is how a truncated rotation passed unnoticed.
    """
    import sqlite3
    from importlib import import_module

    if not model.survey:
        return None
    module_name, _, function_name = model.survey.partition(":")
    survey = getattr(import_module(module_name), function_name)
    # Read-only: a survey must not touch what it is measuring.
    link = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        return survey(link, mode)
    finally:
        link.close()


def report_the_survey(counts, stream):
    stream.write(f"{counts['requested']} crop-seasons requested\n")
    for reason, count in sorted(counts["declined"].items()):
        stream.write(f"  {count} declined: {reason}\n")
    stream.write(f"{counts['applicable']} to simulate\n")


def count_produced(output, model_name):
    """Rows in the summary this run wrote, or None when it cannot be told.

    Returning None rather than guessing: a wrong count would turn a good
    run into a failure, which is worse than not checking.
    """
    import csv

    summaries = [
        path
        for path in Path(output).glob(f"*_{model_name}*.csv")
        if not path.name.startswith("chunk")
    ]
    if len(summaries) != 1:
        return None
    with open(summaries[0], newline="", encoding="utf-8") as handle:
        return sum(1 for _ in csv.DictReader(handle))


def apply_configuration(parser, argv=None):
    """Make a ``--config`` file the parser's defaults, before the real parse.

    Defaults and not an override, which is the whole of the precedence
    rule: argparse prefers a flag to a default, so a command line beats
    the file without a line of code deciding it.
    """
    import sys

    from modfilegen import run_config

    words = list(sys.argv[1:] if argv is None else argv)
    path = None
    for index, word in enumerate(words):
        if word == "--config" and index + 1 < len(words):
            path = words[index + 1]
        elif word.startswith("--config="):
            path = word.split("=", 1)[1]
    if path is None:
        return None
    parser.set_defaults(**run_config.load(path, parser))
    return path


def perform(arguments, stream):
    """Configure and start one run. Returns the process exit status."""
    from importlib import import_module

    if getattr(arguments, "write_config", None):
        from modfilegen import run_config

        destination = Path(arguments.write_config).expanduser()
        destination.parent.mkdir(parents=True, exist_ok=True)
        # The one the package ships, so that what a user gets is what the
        # repository holds and the documentation shows.
        destination.write_text(
            run_config.packaged_template(), encoding="utf-8")
        stream.write(f"Wrote {destination}\n")
        return 0

    try:
        values = settings(arguments)
    except Problem as problem:
        stream.write(f"{problem}\n")
        return 2

    model = MODELS[arguments.model]
    engine = model.engine_by_version[arguments.version or model.default_version]
    finding = engines.inspect(engine, values.get(engines.ENGINES[engine].config_key))
    stream.write(f"{finding['label']}: {finding['status']}")
    stream.write(
        f" ({finding['executable']})\n" if finding["status"] != "missing" else "\n"
    )
    if finding["status"] != "ok":
        # Said before the run, not after: generating the inputs takes real
        # time, and failing at the end over a path is a poor trade.
        for line in engines.guidance(engine):
            stream.write(f"  {line}\n")
        return 1

    output = Path(values["directorypath"])
    output.mkdir(parents=True, exist_ok=True)
    Path(values["tempDir"]).mkdir(parents=True, exist_ok=True)

    GlobalVariables.update(values)
    stream.write(f"Writing to {output}\n")

    counts = crop_seasons(values["dbMasterInput"], model, arguments.mode)
    if counts is not None:
        report_the_survey(counts, stream)

    dispatch = getattr(import_module("modfilegen.Converter"), model.dispatch)
    try:
        dispatch()
    except Exception as error:  # the converters raise plain exceptions
        stream.write(f"The run failed: {type(error).__name__}: {error}\n")
        # An engine's own exit status says nothing about why. What does is
        # the USM directory it was given, which is still on disk unless
        # --delete-intermediate asked otherwise.
        scratch = Path(values["tempDir"])
        if not arguments.delete_intermediate and any(scratch.glob("*")):
            stream.write(f"The files the engine was given are kept in {scratch}\n")
        return 1

    if arguments.manifest:
        write_manifest(
            arguments.manifest, manifest(output, skip=[values["tempDir"]]), stream
        )

    # The converters catch a per-simulation failure, print it and carry on,
    # so a defect used to look exactly like a declined simulation and the
    # command reported success either way.
    if counts is not None:
        produced = count_produced(output, arguments.model)
        if produced is None:
            stream.write(
                f"Could not count what was produced; expected "
                f"{counts['applicable']} crop-seasons.\n"
            )
        elif produced < counts["applicable"]:
            stream.write(
                f"{produced} of {counts['applicable']} crop-seasons were "
                "produced. The missing ones are not declined work: see the "
                "errors above.\n"
            )
            return 1
        elif produced > counts["applicable"]:
            # An excess is a defect too. DSSAT cycles its treatment list to
            # fill the NYERS interval, and those extra runs once reached the
            # output as seasons nobody asked for; a check that only looked
            # for a shortfall said nothing.
            stream.write(
                f"{produced} crop-seasons were produced where "
                f"{counts['applicable']} were applicable. The surplus was "
                "not asked for: see the errors above.\n"
            )
            return 1
        else:
            stream.write(f"{produced} crop-seasons produced.\n")
    return 0


#: The options a run cannot start without. Not ``required=True`` in the
#: parser, because a configuration file has to be able to supply them and
#: argparse's ``required`` is satisfied only by a flag; checked by name in
#: :func:`settings` instead, which also lets the message mention the file.
NEEDED = ("model", "master_input", "models_dictionary", "out")


def add_arguments(parser):
    """The ``run`` options. Kept here so the parser stays readable."""
    parser.add_argument(
        "--config",
        help="read the options from this YAML or JSON file; a flag given"
             " here overrides what the file says",
    )
    parser.add_argument(
        "--write-config", metavar="FILE",
        help="write a configuration file holding every option with its"
             " default, and stop",
    )
    parser.add_argument(
        "--model", choices=sorted(MODELS),
        help="which model to run",
    )
    parser.add_argument(
        "--version",
        help="model version: "
        + "; ".join(
            f"{name} {'/'.join(model.versions)}" for name, model in sorted(MODELS.items())
        ),
    )
    parser.add_argument(
        "--mode", default="standard", choices=("standard", "successive"),
        help="successive runs chain seasons; not every model supports it",
    )
    parser.add_argument("--master-input", help="MasterInput database")
    parser.add_argument(
        "--models-dictionary", help="ModelsDictionary database"
    )
    parser.add_argument("--out", help="output directory")
    parser.add_argument(
        "--cultivars", help="folder of plant and genotype files (STICS, DSSAT)"
    )
    parser.add_argument("--celsius-db", help="CELSIUS database (CELSIUS only)")
    parser.add_argument(
        "--executable",
        help="the engine to run, overriding the environment and the search",
    )
    parser.add_argument("--threads", type=int, default=1, help="worker processes")
    parser.add_argument("--parts", type=int, default=1, help="data partitions")
    parser.add_argument(
        "--albedo-strategy", default="measured",
        choices=sorted(soil_repository.ALBEDO_STRATEGIES),
        help='soil albedo for every model: "measured" takes Soil.albedo,'
             ' "texture" re-estimates it from Soil.SoilTextureType',
    )
    parser.add_argument(
        "--q0-strategy", default="default", choices=("default", "computed"),
        help='STICS v11 q0: "default" takes the ModelsDictionary value,'
             ' "computed" derives it from the soil\'s sand and clay',
    )
    parser.add_argument(
        "--third-year", action="store_true",
        help="DSSAT standard: also write the weather file of the second"
             " year after the simulation start year",
    )
    parser.add_argument(
        "--output-selection", default="legacy",
        help="which shared output variables reach SummaryOutput"
             " (default: legacy)",
    )
    parser.add_argument(
        "--output-variables", help="the output variable catalogue, as a file")
    parser.add_argument(
        "--output-selections", help="the output selection catalogue, as a file")
    parser.add_argument(
        "--profile-variables", help="the profile variable catalogue, as a file")
    parser.add_argument(
        "--daily-selection", default="legacy",
        help="which STICS daily variables are written to var.mod and reach"
             " SticsDailyOutput (default: legacy, the historical 53)",
    )
    parser.add_argument(
        "--daily-variables", help="the daily variable catalogue, as a file")
    parser.add_argument("--temp", help="scratch directory (default: <out>/temp)")
    parser.add_argument(
        '--selected-time-outputs', dest='selected_time_outputs',
        help='additional SummaryOutput simulations at catalogue stages and days '
             'after sowing: YAML file, or selected_time_outputs mapping in --config; '
             'automatically enables daily output')
    parser.add_argument(
        "--daily-output", action="store_true", help="also produce daily output"
    )
    parser.add_argument(
        "--delete-intermediate", action="store_true",
        help="delete each USM directory after it has run (dt=1)",
    )
    parser.add_argument(
        "--manifest", help="write a sha256 listing of the output, for comparing runs"
    )
    return parser
