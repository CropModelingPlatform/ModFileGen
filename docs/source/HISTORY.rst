.. _changelog:

History
=======

agriscale 1.1.0 (2026-11-30)
---------------------------------------

First release on PyPI, as ``agriscale``. The import package stays
``modfilegen``, so existing code keeps working.

* ``agriscale`` command line: ``run``, ``import``, ``roundtrip``,
  ``fixture``, ``engines``, ``selftest``, ``convert-stics-cultivars`` and
  ``stics-txt-to-xml``. Everything but ``run`` works with no model engine
  installed, which is what makes a locked-down machine usable.
* ``agriscale import --model dssat`` reads a DSSAT experiment into a
  MasterInput database, with the provenance of every value and a
  coverage rule that refuses an import which read a column it never
  declared. 225 of the 238 applicable experiments of ``dssat-csm-data``
  import.
* ``agriscale import --model stics`` reads a STICS XML workspace: all 48
  simulation units of JavaSTICS' ``example``, their soils, climates,
  initial conditions, technical files and observations. ``--successive``
  declares a rotation, which no file of a workspace records.
* ``agriscale roundtrip`` runs an experiment as the model received it,
  imports it, regenerates it and compares the two runs.
* Observations are stored in ``PhenologyObs`` and ``ObservationSeries``,
  a stage date and a value at a date being different in kind.
* ``agriscale run --config`` takes every option from a YAML or JSON file.
  ``--write-config`` hands over the one the package ships, holding every
  option with its default.
* ``--albedo-strategy``, ``--q0-strategy``, ``--third-year`` and the
  output catalogue options are now on the command line. Two of them were
  read inside a worker process and so took effect at one thread and not
  above it; they are resolved before the workers start.
* Windows and macOS without administrator rights and without WSL: no
  absolute path is compiled in, and the packaged fixture lets a first run
  happen with nothing else downloaded.
* A Windows path typed in Git Bash is recognised when the shell has eaten
  its backslashes, instead of writing the output to a drive-relative path
  nobody asked for; ``selftest`` and ``fixture`` name the directory they
  wrote to.
* Python 3.10 is the minimum. 3.9 reached end of life in October 2025 and
  is no longer built for the current Ubuntu runner, so it is no longer
  claimed.

ModFileGen(2023-03-25)
---------------------------------------

* First release on Conda.
