"""Everything a worker needs to know about the run, in one object.

A worker is a separate process. ``GlobalVariables`` does not cross into
it: loky re-imports this package, so a worker only ever sees the module
defaults, never what the caller set. Measured -- a parent that sets
``albedoStrategy`` to ``"texture"`` is read as ``"measured"`` in the
worker it started.

The answer used to be a tail of positional arguments, read back by index::

    chunk, mi, md, ..., tempDir, *options = args
    dailyoutput      = int(options[0]) if options else 0
    q0_strategy      = options[1] if len(options) > 1 else "default"
    stics_executable = options[2] if len(options) > 2 else None
    albedo_strategy  = options[3] if len(options) > 3 else "measured"

Three things were wrong with that, and all three cost something:

* **A forgotten argument was silent.** A shorter tuple is legal, so the
  default applied three layers down instead of raising. The STICS v11
  routed path stopped at ``q0_strategy`` for four months: every run used
  ``albedoStrategy = "measured"`` whatever ``--albedo-strategy`` said,
  resolved the engine inside a worker, and dropped the selected output
  variables for its successive rows. Nothing failed.
* **An index had to stay in step with a tuple written elsewhere.**
  Inserting one element would have shifted every option after it without
  changing the line that reads it, so no test of that line could notice.
* **The defaults were a third copy.** ``GlobalVariables`` declares them,
  each ``.get`` call restated them, and the ``else`` branches restated
  them again -- unlinked, so changing the declared default would not
  change what a worker fell back to.

Hence one frozen object, built once in ``main()`` and passed whole. No
field has a default: a forgotten one is a ``TypeError`` at construction,
in the parent, before a single simulation has run. The *values* come from
``GlobalVariables``, which stays the one place a default is written.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, replace
from typing import Any, Mapping, Optional


@dataclass(frozen=True)
class RunOptions:
    """One run's configuration, identical for every chunk of it.

    Holds what is constant across a run: the databases, the directories,
    the switches and the output catalogues. What varies per call -- the
    chunk itself, and the model's own templates -- stays an argument of
    the worker.

    Fields are named for what they mean rather than for the key they come
    from, so that reading a worker does not require the glossary.
    """

    #: MasterInput database, as a path.
    master_input: str
    #: ModelsDictionary database, as a path.
    models_dictionary: str
    #: Where the run writes its results.
    directory_path: str
    #: Where the intermediate simulation directories go.
    temp_dir: str
    #: Folder of plant and genotype files. None for a model that has none.
    cultivars: Optional[str]
    #: The installed package directory, for a model that reads files from
    #: inside it. None for a model that does not.
    package: Optional[str]
    #: Delete each simulation directory after it has run. The engines call
    #: this ``dt``; the name is spelled out here because a worker reading
    #: ``dt`` cannot tell what it does.
    delete_intermediate: int
    #: Also produce daily output.
    daily_output: int
    #: DSSAT standard: also write the weather file of the second year
    #: after the simulation start year.
    third_year: int
    #: "measured" takes Soil.albedo; "texture" re-estimates it.
    albedo_strategy: str
    #: STICS v11 q0: "default" or "computed".
    q0_strategy: str
    #: The engine to run, resolved in the parent. A worker that resolved
    #: it itself would search its own environment, not the caller's.
    executable: Optional[str]
    #: Which shared output variables reach SummaryOutput.
    output_selection: str
    #: The three SummaryOutput catalogue files, or None for the packaged
    #: ones.
    output_variables: Optional[str]
    output_selections: Optional[str]
    profile_variables: Optional[str]
    #: The daily axis, named separately from the end-of-cycle one.
    daily_selection: str
    daily_variables: Optional[str]
    #: Extra SummaryOutput columns at stages and days after sowing, as the
    #: parsed request, or None.
    selected_time_outputs: Optional[Mapping[str, Any]]

    @classmethod
    def from_globals(cls, executable: Optional[str] = None) -> "RunOptions":
        """Read the run's configuration once, in the parent process.

        ``executable`` is passed in rather than read, because which engine
        a run uses depends on the model and version being dispatched, and
        resolving it is a filesystem search that belongs in the parent.

        Every other value is read from ``GlobalVariables`` with no default
        of its own: the declared dictionary is the one place a default is
        written, so a key missing from it is a ``KeyError`` here rather
        than a quiet substitution in a worker.
        """
        from modfilegen import GlobalVariables as values

        def declared(key):
            try:
                return values[key]
            except KeyError as missing:
                raise KeyError(
                    f"GlobalVariables has no {key!r}: a default belongs in"
                    " modfilegen/__init__.py, not at the point of use"
                ) from missing

        return cls(
            master_input=declared("dbMasterInput"),
            models_dictionary=declared("dbModelsDictionary"),
            # Empty means "not set". The working-directory fallback was
            # written at four call sites, one of which spelled it
            # differently; it is here now, once.
            directory_path=declared("directorypath") or os.getcwd(),
            temp_dir=declared("tempDir"),
            cultivars=declared("pltfolder") or None,
            package=declared("package") or None,
            delete_intermediate=int(declared("dt")),
            daily_output=int(declared("dailyoutput")),
            third_year=int(declared("thirdyear")),
            albedo_strategy=declared("albedoStrategy"),
            q0_strategy=declared("sticsv11Q0Strategy"),
            executable=executable,
            output_selection=declared("outputSelection"),
            output_variables=declared("outputVariablesConfig"),
            output_selections=declared("outputSelectionsConfig"),
            profile_variables=declared("profileVariablesConfig"),
            daily_selection=declared("dailySelection"),
            daily_variables=declared("dailyVariablesConfig"),
            selected_time_outputs=declared("selectedTimeOutputs"),
        )

    def with_executable(self, executable: Optional[str]) -> "RunOptions":
        """A copy naming a different engine, for a mixed dispatch."""
        return replace(self, executable=executable)

    @property
    def output_catalogues(self):
        """The three SummaryOutput catalogue paths, in ``from_files`` order."""
        return (self.output_variables, self.output_selections,
                self.profile_variables)
