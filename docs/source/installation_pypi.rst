Installing and checking the package
===================================

.. code-block:: bash

    pip install agriscale
    agriscale selftest

The distribution is named after its command. The import package keeps its
own name, so ``pip install agriscale`` and ``import modfilegen`` go
together.

``selftest`` needs no model engine, which is the point: a student who has
just installed has none yet. It builds the demo databases that ship with the
package, compares them against a digest shipped beside them, checks the
behaviour that differs between operating systems, and lists which engines
are visible.

What it checks
--------------

**The packaged fixture.** Three databases are built from the CSV sources in
the wheel and their rows digested. A mismatch means the data did not arrive
intact, which is better learnt now than three hours later through a wrong
result. The digest covers the rows, not the file: SQLite files are not
reproducible, as page order and library version show through.

A mismatch names the tables it is in, with the row count found and the row
count expected, so a source file that arrived truncated does not look like
a value that changed. The report also names the Python, the platform and
the SQLite version that built the databases.

**This platform.** One check per defect the cross-platform work fixed:
text files written as UTF-8 with LF whatever the locale, paths split into
components whatever the separator, APSIM dates written as month names rather
than through a glibc-only ``strftime``, and DSSAT dates surviving a year
boundary in both directions.

**The engines.** Reported, not required. A missing engine is not a failure:
generating input files needs none. See :doc:`engines`.

The exit status is 0 when the installation is sound and 1 otherwise, so it
can be used in a script or a continuous-integration job.

Running the demo
----------------

The package carries a small rotation -- one point, one soil, 2000 to 2002, a
maize-peanut-maize succession and a two-crop association -- with the plant
and genotype files it refers to:

.. code-block:: bash

    agriscale fixture --out data

That writes the databases and prints the command to run next, with the right
paths filled in. Nothing else is needed: no repository checkout, no
developer database.

A simulation then needs an engine, which :doc:`engines` explains how to
obtain, and :doc:`command_line` how to point at.

Paths on Windows, and the backslash
-----------------------------------

In Git Bash, MSYS and every Unix shell, a backslash escapes the next
character. An unquoted Windows path therefore loses its separators before
any program sees it:

.. code-block:: bash

    agriscale selftest --out C:\Users\mid\out     # arrives as C:Usersmidout

``C:Usersmidout`` is a legal *drive-relative* path on Windows, so nothing
refuses it and the output lands beside whatever the current directory
happens to be on drive C:. The command now recognises that shape and stops
with an explanation rather than writing somewhere unexpected. Write the
path in one of these ways instead:

.. code-block:: bash

    agriscale selftest --out 'C:\Users\mid\out'   # quoted
    agriscale selftest --out C:/Users/mid/out      # forward slashes
    agriscale selftest --out /c/Users/mid/out      # the shell's own spelling

A path can also be damaged in a way nothing can detect: ``data\out``
becomes ``dataout``, with no drive letter to go on. For that reason
``selftest --out`` and ``fixture --out`` print the directory they actually
wrote to, resolved in full.

PowerShell and ``cmd`` do not treat the backslash this way, and neither
does a path given in a ``--config`` file.

What the self-test does not do
------------------------------

It does not generate a model's input files. The converters write a
simulation's files and start the engine in the same loop, so there is no
generation-only path to call yet. Until there is, the self-test proves the
installation is sound and the demo data intact, and the first real run
proves the rest.
