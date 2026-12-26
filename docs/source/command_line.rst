Running a model from the command line
=====================================

``agriscale run`` generates a model's input files and starts it, with an
exit status: ``0`` when the run finished, ``1`` when it failed, ``2`` when
the options were wrong. A notebook reports success by printing, so nothing
-- no student, no continuous integration -- could check the result; this is
the same sequence with an answer something can act on.

The command only fills ``GlobalVariables`` and calls the dispatcher the
notebooks call. Nothing runs per simulation, so the parallel path and its
speed are untouched.

A first run
-----------

.. code-block:: bat

    agriscale engines
    agriscale run --model stics --version v11 ^
        --master-input data\MasterInput.db ^
        --models-dictionary data\ModelsDictionaryArise.db ^
        --cultivars data\cultivars\stics ^
        --out runs\first --manifest runs\first.sha256

.. code-block:: bash

    agriscale run --model stics --version v11 \
        --master-input data/MasterInput.db \
        --models-dictionary data/ModelsDictionaryArise.db \
        --cultivars data/cultivars/stics \
        --out runs/first --manifest runs/first.sha256

Check the engine first. ``agriscale run`` resolves it and stops before
generating anything when it is not usable: building the inputs takes real
time, and failing at the end over a path that was wrong from the start is a
poor trade.

Choosing the model
------------------

===========  ================  ============================  =================
``--model``  ``--version``     ``--mode``                    Also needs
===========  ================  ============================  =================
``stics``    ``v9``, ``v11``   ``standard``, ``successive``  ``--cultivars``
``dssat``    ``v47``, ``v48``  ``standard``, ``successive``  ``--cultivars``
``apsim``    (none)            ``standard``                  (none)
``celsius``  ``v3``, ``v32``   ``standard``, ``successive``  ``--celsius-db``
===========  ================  ============================  =================

``--version`` defaults to the version each model's configuration already
defaults to. ``successive`` chains the seasons of a rotation; it exists for
STICS v11, DSSAT and CELSIUS V32 only, and asking for it elsewhere is
refused by name rather than deep inside a converter.

Your own plant and genotype files
---------------------------------

``--cultivars`` points at a folder you own, and its files are handed to the
engine **exactly as they are**. All three converters copy them byte for byte
and never decode them, so nothing needs converting first:

* CRLF or LF, or a mixture -- both engines were run on both and produced
  identical results, so the line ending is yours to keep;
* any encoding -- cp1252 from a spreadsheet, UTF-8, a byte-order mark. The
  converters never read these files, so none of it can fail on decoding;
* a missing final newline.

The file names come from the database, not from the folder:
``ListCultOption.FicPlt`` for STICS, and ``CG`` plus ``DSCROP`` for DSSAT,
whose suffix follows the requested version -- ``CER047`` resolves to
``MZCER048.CUL`` for ``--version v48``. A file the database names and the
folder does not hold is the one error you will see here.

Pointing at the engine
----------------------

``--executable`` overrides everything else for this run, which is the
quickest way to try a build without changing a setting:

.. code-block:: bash

    agriscale run --model stics --version v11 \
        --executable ~/JavaSTICS-v11.0.0/bin/stics_modulo ...

Without it, the usual search applies -- the ``GlobalVariables`` key, then
the environment variable, then the known locations. See
:doc:`engines`.

Reading a failure
-----------------

Intermediate files are **kept** by default, the opposite of the library's
own default. On a first run they are the only evidence of what the engine
was actually given, and an engine's exit status says nothing about why it
refused. When a run fails, the command names the directory they are in::

    The run failed: CalledProcessError: Command '[...stics_modulo]'
    returned non-zero exit status 9.
    The files the engine was given are kept in runs/first/temp

What to read there is the engine's own log beside the inputs --
``modhistory.sti`` and ``stics_errors.log`` for STICS, which say things a
process exit code cannot, such as::

    ERROR: Error during annual loop: reference height weather measurements
    (zr parameter in station file) has to be higher than the maximum height
    of the crop (hautmax in plant file)

Pass ``--delete-intermediate`` for the library behaviour, which removes each
USM directory once it has run. That is what a long production run wants, and
what a first run should not have.

Parallelism and output volume
-----------------------------

``--threads`` sets the number of worker processes and ``--parts`` the number
of data partitions; both default to 1, which is what a first run wants --
one worker, one partition, and a failure that belongs to a simulation you
can name. Raise them once a run succeeds.

.. warning::

   A worker is a separate process that re-imports the package, so it sees
   the ``GlobalVariables`` defaults and never what a notebook set. The
   engine path is therefore resolved before the workers start, which is why
   ``--executable`` works with ``--threads`` above 1. **Every option below
   is resolved the same way and handed to the workers**, which is what
   makes a result independent of ``--threads``. An option set in a
   notebook rather than on the command line is not: it reaches the parent
   and stops there.

``--daily-output`` adds the daily series to the summary output. It is off by
default because it is the bulk of what a run writes.

A configuration file
--------------------

``run`` has seventeen options and a real invocation is no longer
readable, so the options can live in a file instead. The package ships
one holding **every option with its default**, and ``--write-config``
hands it over:

.. code-block:: bash

    agriscale run --write-config modelconfig.yaml

The file is split in two by comment: the four options a run does not
start without, and everything else shown with the value it takes when
nothing says otherwise. Changing a line is then the whole of changing a
run.

.. code-block:: yaml

    model: dssat
    version: v48
    mode: successive

    master-input: data/masterinput.db
    models-dictionary: data/modelsdictionary.db
    cultivars: C:\DSSAT48\Genotype
    out: runs/first

    threads: 4
    albedo-strategy: texture

.. code-block:: bash

    agriscale run --config modelconfig.yaml
    agriscale run --config modelconfig.yaml --threads 1

Four rules, each one guarding against a silent loss:

- **A flag beats the file.** The file becomes the parser's defaults, and
  argparse prefers a flag to a default, so the precedence is the
  library's own rather than a decision of ours.
- **The file feeds the same ``settings()`` the flags do**, never
  ``GlobalVariables`` directly. A second configuration path is how an
  option comes to work at one thread and not above it.
- **An unknown key stops the run and is named**, with the list of
  options. A typo quietly ignored is an afternoon lost to a run that did
  not do what its file said. A key set twice is refused for the same
  reason: one of the two is ignored and the file does not say which.
- **A relative path is read against the file**, not the working
  directory, so a folder shared with its data works from anywhere.

JSON is read as well, being a subset of YAML, though YAML is what the
shipped file uses -- a configuration that cannot carry a comment gets
copied without being understood.

The shipped file is generated from the command itself and a test asserts
the two still match, so an option added to ``run`` cannot leave it
behind.

Estimation and output choices
-----------------------------

``--albedo-strategy`` chooses the soil albedo, for every model.
``measured`` (the default) takes ``Soil.albedo``; ``texture``
re-estimates it from ``Soil.SoilTextureType``, through the table in
:doc:`configuration`. It is the only control over the albedo.

``--q0-strategy`` chooses STICS v11's ``q0``. ``default`` takes the
ModelsDictionary value; ``computed`` derives it from the soil's sand and
clay.

``--third-year`` asks the DSSAT standard mode to also write the weather
file of the second year after the simulation start year.

``--output-selection`` chooses which shared output variables reach
``SummaryOutput``, and ``--output-variables``,
``--output-selections`` and ``--profile-variables`` name the catalogue
files that define them. See :doc:`output_configuration`. A catalogue the
option names and the disk does not hold stops the run before anything is
generated.

``--daily-selection`` chooses which variables STICS writes every day, and
``--daily-variables`` names the catalogue that defines them. This is a
separate axis from ``--output-selection``: a campaign may want every
end-of-cycle variable and three daily ones, or the opposite. The default,
``legacy``, is the list the converters used to hold in hard-coded form, so
a run that asks for nothing behaves as before.

``--selected-time-outputs`` adds columns to ``SummaryOutput`` holding a
variable's value at a catalogued phenological stage or a number of days
after sowing, rather than only at the end of the cycle. It takes a YAML
file, or a ``selected_time_outputs`` mapping in ``--config``, naming
``variables`` and at least one of ``stages`` and ``days-after-sowing``.
The values are read from the daily output, so the option enables daily
output on its own. A value that is missing, ambiguous or overflowed is
stored as SQL ``NULL`` and counted in a line on the console: no nearby
day, other plant or other season is ever substituted for it.

.. note::

   These were reachable only from Python until they were options, by
   setting ``GlobalVariables`` before calling a converter. Two of them did
   not survive a parallel run: ``albedoStrategy`` was read inside a
   worker, so the generated ``SALB`` came out 0.28 at ``--threads 1`` and
   0.30 at 4 for the same request, and the STICS v11 successive path read
   the output catalogues in a worker as well. Both are now resolved before
   the workers start, like the engine path.

``--temp`` places the scratch directory somewhere other than ``<out>/temp``.
Two reasons to use it: a disk with room for the intermediate USM
directories, and, on Windows, a short path -- a deep output directory plus
a long USM name reaches the 260-character limit, and the engine then fails
on a path it was handed rather than on its inputs.

What ran, and what did not
--------------------------

A ``SimUnitList`` row is not a simulation. A management carries seasons and
plants, so five rows can ask for ten **crop-seasons**. Counting rows
understates the work, which is how a silently truncated rotation went
unnoticed.

The command states the accounting before it starts and checks it
afterwards::

    10 crop-seasons requested
      6 declined: DSSAT cannot simulate an association: management
        'Mgt1M0_135' has several plants in season(s) 1 ...
      3 declined: DSSAT standard mode cannot simulate a rotation ...
    1 to simulate
    1 crop-seasons produced.

*Declined* means outside the model's domain: DSSAT grows one crop at a
time, so an association is not its business, and in standard mode neither
is a rotation. That is not a failure, and the command still reports
success.

*Missing* is different. The converters catch a per-simulation failure,
print it and carry on, so without this count a real defect looked exactly
like declined work and the command reported success either way. When fewer
crop-seasons are produced than the survey said were applicable, the run
fails::

    1 of 3 crop-seasons were produced. The missing ones are not declined
    work: see the errors above.

Only DSSAT declines anything today. For a model that can simulate whatever
the database asks, nothing is counted and nothing is printed.

Comparing two runs
------------------

``--manifest`` writes a SHA-256 listing of everything under ``--out``, in
the format ``sha256sum`` reads, with forward slashes and sorted. The point
is that a manifest produced on Windows can be compared with one produced on
Linux, byte for byte::

    agriscale run ... --manifest linux.sha256     # on one machine
    agriscale run ... --manifest windows.sha256   # on the other
    diff linux.sha256 windows.sha256

The scratch directory is left out of the listing: the engines write run
timestamps into their raw output, so those files differ between two runs of
the same inputs on the same machine and would drown the comparison.

Every model names its summary CSV ``<uuid4>_<model>.csv``, so that parallel
and repeated runs into one directory cannot collide. That identifier belongs
to the run, not to its content, so the manifest replaces it with
``<run-id>``::

    edc6ce001b029191...47347c21  <run-id>_stics_successive.csv

Without that substitution the manifest could not do the one job it has: two
runs producing the very same bytes would share no single line, and a diff
would report every file as changed.

No manifest is written for a failed run. A partial listing that looks like a
result is worse than none.

Importing an experiment
-----------------------

``agriscale import`` goes the other way: it reads a real experiment into a
``MasterInput`` database, so that the export can regenerate it and the two
runs can be compared. **No model engine is needed** -- it reads files and
writes rows -- so it is the one command that works on a locked-down
machine before anything has been installed.

``--model`` says whose files these are, and what the source is follows
from it: for DSSAT one X file, for STICS a whole XML workspace.

DSSAT
~~~~~

.. code-block:: bat

    agriscale fixture --out data
    agriscale import C:\DSSAT48\Maize\BRPI0202.MZX --model dssat ^
        --master-input data\masterinput.db ^
        --models-dictionary data\modelsdictionary.db ^
        --ledger BRPI0202.jsonl

.. code-block:: bash

    agriscale import ~/dssat-csm-data/Maize/BRPI0202.MZX --model dssat \
        --master-input data/masterinput.db \
        --models-dictionary data/modelsdictionary.db \
        --ledger BRPI0202.jsonl

The soil and the weather come from ``Soil/`` and ``Weather/`` beside the
crop directory, which is the layout DSSAT itself installs -- so a DSSAT
installation needs no extra download. ``--soil`` and ``--weather`` point
elsewhere when they are elsewhere.

STICS
~~~~~

The source is the directory holding ``usms.xml``, which is the only file
that lists a workspace's simulation units. Each one names its soil out of
``sols.xml``, its initialisation, its station, its daily climates and one
technical and observation file per plant.

.. code-block:: bash

    agriscale import ~/JavaSTICS-v11.0.0/example --model stics \
        --master-input data/masterinput.db

``--models-dictionary`` is not read: a STICS workspace states its own
parameters. The ``*_plt.xml`` files usually live in the installation's
``plant/`` directory rather than in the workspace, which is searched by
default and which ``--plants`` names when it is elsewhere. ``--usm``
imports one unit instead of all of them, repeatably.

**Every USM is imported as one simulation of one season**, because the
chaining a rotation needs is in no file of a workspace: ``usms.xml`` has
no ``codesuite`` -- the text form has one and the XML form dropped it --
and nothing else records it. Nor can it be inferred: the three units of
JavaSTICS' own successive demo share a soil and a station over
consecutive years, and so do ``Miscanthus_2006`` through
``Miscanthus_2015``, which are ten independent simulations of a
perennial.

So a succession is **named**:

.. code-block:: bash

    agriscale import ~/JavaSTICS-v11.0.0/example --model stics \
        --master-input data/masterinput.db \
        --successive demo_Wheat1,demo_BareSoil2,demo_maize3

That makes one management of three ``SeasonOrder`` rows and one
simulation spanning them, with ``SeasonYearOffset`` counted from the
first season's climate year. The chain is checked before anything is
imported -- one soil, one station, years that advance -- and refused by
name when it cannot hold, because a chain that cannot hold is a mistake
in the request and not a defect in the data. ``--successive`` is
repeatable, and a unit named in one is not also imported on its own.

An intercrop needs no naming: it *is* in the file, as a second
``<plante>``, and becomes a second ``PlantOrder`` of the same season.

Observations arrive in two tables, because the two are different in
kind. A phenology observation's value **is** a date -- ``ilevs 128``
reads "emerged on day 128" -- and goes to ``PhenologyObs``; a series
observation is a value **at** a date, sometimes one per soil layer, and
goes to ``ObservationSeries``.

What it prints
~~~~~~~~~~~~~~

::

    BRPI0202MZ  MAIZE IRRIGATED AND RAINFALL
      8 treatments, 440 rows, 136 overrides
           365  RAclimateD
            72  CropManagementParameterOverrides
            ...
      coverage: 89 mapped, 32 equal-to-default, 79 not-applicable, 105 dropped

The coverage line is the part worth reading. Every column of every section
the reader saw ends in one of four states, and an import that read a column
it could not account for **fails** rather than dropping it: ``mapped``
reached the database, ``equal-to-default`` was read and deliberately not
stored because it matches what the model would do anyway, ``not-applicable``
was absent or ``-99``, and ``dropped`` was discarded on purpose, with a
reason. That is what makes a quietly incomplete import impossible.

``--ledger`` writes one JSON object per value, naming the rule that put it
there and the file and line it came from::

    {"kind": "write", "rule": "planting.ppoe", "parameter": "PLTPOP",
     "written": "5", "origin": "BRPI0202.MZX:79 *PLANTING DETAILS PPOE lvl 1"}

So when a regenerated run differs from the original, the question "which
number, from which line, through which rule" has a mechanical answer.

Replacing the destination experiment
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

An import replaces the destination's experiment data with the selected
experiment only. Existing simulations, crop managements, policies and
operations, soils and layers, weather and coordinates, initial conditions,
cultivar and residue lookups, parameter overrides and previous outputs
(including ``SummaryOutput`` and model daily outputs) are cleared.
Reference catalogues ``Models`` and ``SoilTypes`` and the database schema
are retained. The ModelsDictionary database is not modified.

Parsing and mapping complete before any cleanup. Cleanup and insertion use
one transaction: a failed write restores the previous data. A repeated
import needs no ``--replace``; that option remains accepted for compatibility.
``--dry-run`` reads, maps and reports without clearing or writing anything.

The whole loop, in one command
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

``agriscale roundtrip`` runs the experiment as DSSAT received it, imports
it, regenerates it, runs it again and compares the two:

.. code-block:: bat

    uv run agriscale roundtrip C:\DSSAT48\Maize\BRPI0202.MZX ^
        --master-input data\masterinput.db ^
        --models-dictionary data\modelsdictionary.db ^
        --cultivars src\modfilegen\data_fixtures\cultivars\dssat ^
        --out runs\roundtrip

::

    BRPI0202MZ  MAIZE IRRIGATED AND RAINFALL
    1/4  running the original
         8 run(s)
    2/4  importing
         447 rows, 145 overrides
    3/4  exporting and running again
         8 run(s)
    4/4  comparing
         259 output variable(s) did not survive
           run 1 CWAM: '10788' became '10757' (differs, and is compared exactly)
           ...

**The verdict is on the outputs, never on the input files.** A regenerated
X file is not meant to be byte-identical: the treatment vectors flatten
into one simulation each, the sections come in another order, and ``-99``
and a blank are the same value.

The exit status is ``0`` when every output variable agrees, ``1`` when one
does not or a step failed, and ``2`` when the options were wrong -- so it
can be run over a corpus and the failures counted.

The database you give is **copied** under ``--out`` and never changed, so a
round trip is repeatable and leaves nothing behind. ``--ledger`` writes the
import's provenance, and ``--max-differences`` raises the twenty lines it
prints by default.

Running the original alone
~~~~~~~~~~~~~~~~~~~~~~~~~~

``agriscale run`` runs what ModFileGen generates. ``tools/run_original.py``
runs the experiment as DSSAT received it, so that the two can be compared
**on their outputs** -- the only comparison that means anything, since a
regenerated file is not meant to be byte-identical:

.. code-block:: bat

    uv run python tools\run_original.py C:\DSSAT48\Maize\BRPI0202.MZX ^
        --compare runs\importe

Everything DSSAT needs is copied into the run directory first, because it
resolves the soil and the weather from its working directory. The
``DSSBatch`` file is written for you: its treatment number has to land in
the right columns, and when it does not DSSAT reads it as 0 and stops with
``Unknown ERROR 5010``, which says nothing about the batch file.

Without ``--compare`` it runs the original and prints a yield and a
maturity date per treatment. With it, every output variable of the two runs
is compared at 1e-4, with dates exact, and each difference names the run,
the variable and both values.

.. note::

   On `BRPI0202` the comparison currently reports 259 differences over 8
   runs, the largest being ``HWAM 4329`` against ``4349`` -- 0.46 %. None
   has a structural cause left; ``TODO.md`` tracks what is known. A
   variable that comes back exactly ``0.0`` is usually an output switch
   that was not asked for rather than a simulation difference.

Converting STICS v9 cultivars to v11
-----------------------------------

``agriscale convert-stics-cultivars`` converts one or more STICS v9 text
plant/cultivar files to the layout of a v11 template. No model engine or
MasterInput database is needed.

.. code-block:: powershell

    agriscale convert-stics-cultivars "cultivars\v9\maize.txt" --template "cultivars\v11\maize_template.txt" --output-dir "cultivars\converted"

.. code-block:: bash

    agriscale convert-stics-cultivars cultivars/v9/maize.txt cultivars/v9/maize_other.txt --template cultivars/v11/maize_template.txt --output-dir cultivars/converted

``sources`` are explicit source file paths. ``--template`` and
``--output-dir`` are required. Use a template for the same species as the
sources; different species need separate invocations with their own template.
The destination directory is created and the original filenames are retained.
Source filenames must be distinct, including on Windows. A destination that
would overwrite a source or the template is refused. Other existing destination
files are overwritten.

The existing conversion utility retains v9 species and cultivar values for
parameters present in v11, including species parameters moved into cultivar
blocks. New parameters come from the v11 template. A cultivar absent from the
template uses its first cultivar block for defaults. Parameters absent from
the v11 layout are dropped. The command reports counts for retained, moved,
new and dropped parameters. Generated text files use UTF-8 and CRLF, as in
the original utility.

Exit status is ``0`` for success, ``1`` for a conversion or file error, and
``2`` for invalid command syntax. Files are converted in order; if a later
file fails, earlier converted files remain in the output directory. The
standalone ``convert_stics_v9_cultivars_to_v11.py`` utility is still available.

Migrating a STICS XML workspace from v10 to v11
---------------------------------------------

``agriscale stics-migrate`` overlays v10 XML values onto v11 templates.
It does not require MasterInput or run a model engine. It creates a new,
self-contained workspace and leaves the source and JavaSTICS installation
unchanged.

.. code-block:: powershell

    agriscale stics-migrate "D:\atelier\Complex_formalisms_Antoine" --javastics "D:\Docs\JavaSTICS-v11.0.0" --out "data\Antoine_v11"

.. code-block:: bash

    agriscale stics-migrate /path/to/workspace_v10 --javastics /path/to/JavaSTICS-v11.0.0 --out data/workspace_v11

The source must contain ``usms.xml`` with version ``10.0``, ``sols.xml``
and its referenced files. Plant XML files are read from its ``plant/``
subdirectory. The JavaSTICS directory supplies the models in ``default/``,
``config/`` and ``plant/``. No personal or generated workspace under that
installation is searched. The destination must not already exist and must
be separate from both input trees.

Transfer rules
~~~~~~~~~~~~~~

* The v11 template supplies XML structure, metadata, bounds and new values.
* Matching v10 parameter values and option selections replace template values.
  Matching uses XML context and semantic attributes, not child order.
* Varieties, soils, USMs and intervention records are cloned from a template
  exemplar, retaining source names, order and record counts. Empty source
  intervention tables remain empty. A new template-only management family
  does not introduce example interventions into the migrated experiment.
* Parameters missing from the template are recorded as dropped. Parameters
  absent from the source retain their template defaults. A unique named
  parameter can move between sections within the same record; ambiguous
  matches are not guessed. The known section rename ``supply of organic
  residus`` to ``supply of organic residues`` is handled explicitly.
* Climate, observation and LAI files referenced by the USMs are copied as
  bytes. The current technical-file references are retained, even when a
  treatment name suggests another scenario. Plant references contain only
  the filename (for example ``sorghum_plt.xml``); files are stored in the
  output workspace's ``plant/`` directory. Source plants are resolved in the
  workspace root, its ``plant/`` directory, then JavaSTICS' ``plant/`` directory.
* References differing only by case resolve only when unambiguous. Absolute
  paths, parent traversal and symlinks escaping the source are refused.
* Existing v10 ``param_gen.xml`` and ``param_newform.xml`` take priority.
  Otherwise ``tempopar.sti`` and ``tempoparv6.sti``, when present, supply
  values for these two general-parameter XML files. Repeated names are transferred
  by occurrence, as in the existing general-parameter converter. Without
  these text files the v11 general-parameter defaults are retained and
  reported. Unreferenced XML files and old engine outputs are not copied.

Plant-template selection
~~~~~~~~~~~~~~~~~~~~~~~~

The first v11 plant template in filename order with the same ``codeplante``
is selected. If none exists, the internal species alias ``nie`` → ``cowpea``
looks for ``cowpea_plt.xml`` or ``proto_cowpea_plt.xml``; ambiguous matches
are refused. If no corresponding template exists, ``plant/corn_plt.xml`` supplies the structural
layout. This fallback is announced by the command and recorded in the
report: it does not replace existing species values with maize values.
Only additional v11 fields retain that template's defaults, which must be
reviewed before scientific use. To choose another structural template:

.. code-block:: bash

    agriscale stics-migrate workspace_v10 --javastics JavaSTICS-v11.0.0 --plant-template custom_v11_plt.xml --out workspace_v11

``--plant-template`` applies to all plant files in this invocation.

Report and validation
~~~~~~~~~~~~~~~~~~~~~

``migration-report.json`` records each migrated file, its selected template,
transfer counts and individual transferred, defaulted and dropped values.
A failed migration discards its staging directory; no partial destination
is published. Exit status is ``0`` for successful migration, ``1`` for a
file or migration error and ``2`` for invalid command syntax.

This is a structural migration. Matching names do not prove equivalent
units, definitions or simulation results between model versions. Review the
report's defaults and dropped values, then validate the generated workspace
with JavaSTICS v11. The command does not claim identical v10/v11 outputs.

Source values also populate matching empty v11 template leaves, including
initial density horizons for the second plant. Empty template fields do not
suppress values provided by the source workspace.

STICS workspace imports replace previous experiment data and outputs in one
transaction, retaining reference catalogues such as Models. ListCultivars
and ListCultOption are cleared and rebuilt from the imported workspace. A refused USM leaves the previous database unchanged.
A dry run never clears or writes data.
