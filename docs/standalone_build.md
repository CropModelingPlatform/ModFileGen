# A standalone agriscale, so a student installs nothing

Written for: whoever hands the bundle to a class, and whoever builds it.

## What it removes, and what it does not

The bundle removes Python and agriscale. A student unzips a folder and
runs a command: no interpreter, no `pip`, no environment, no
administrator rights.

It does **not** remove the model engine. `stics_modulo`, DSSAT, APSIM and
CELSIUS are separate programs with their own licences and their own
distributions, and bundling them is a licensing decision, not a technical
one. `agriscale engines` is the command that tells the two cases apart —
"agriscale cannot see the engine" against "the engine itself is
incomplete" — which is the first question a student on a locked-down
machine asks.

For STICS the engine comes inside JavaSTICS, which is itself a zip and
needs no installation: unzip it and point `--executable` at
`JavaSTICS-v11.0.0/bin/stics_modulo.exe`, or let the search find it.

## What the student does

1. Unzip `agriscale-windows.zip` anywhere — a USB stick, `Documents`, a
   network drive.
2. Open a terminal in that folder.
3. `agriscale\agriscale.exe selftest`

`selftest` needs no engine and no data. It rebuilds the demo database from
the files inside the bundle and compares digests, so it answers the only
question worth asking first: is this copy sound?

Then, with a model to run:

```
agriscale\agriscale.exe run --config modelconfig.yml
```

and `agriscale\agriscale.exe run --write-config modelconfig.yml` writes a
configuration file with every option and its default, generated from the
command itself.

## Building it

PyInstaller does not cross-compile. A Windows `.exe` is built on Windows
and a macOS bundle on macOS, which is why
`.github/workflows/standalone.yml` exists: GitHub lends the machines.
Run it from the Actions tab and collect the artifact, or push a `v*` tag,
which also publishes a release.

## Handing it to a class

Push a tag:

```
git tag v1.1.0
git push origin v1.1.0
```

The workflow then attaches `agriscale-windows.zip`,
`agriscale-macos.zip` and `agriscale-linux.zip` to a release, and the
release page is the link to give the students.

**Do not send them an Actions artifact.** It expires after 30 days, and
GitHub requires an account to download one, which a class does not
have. A release asset is public and permanent. That is the whole reason
the workflow has a second job.

Each zip holds one top-level `agriscale/` folder, so unzipping cannot
scatter the parts -- which matters, because this is a `--onedir` build
and the executable alone, without `_internal/` beside it, starts and
then fails on an import.

The zipping is done in the build job rather than left to
`upload-artifact`, because an artifact does not carry a file's mode: a
bundle uploaded as a directory comes back without its executable bit,
and the macOS and Linux builds will not start. A mode stored inside a
zip survives.

By hand, on the target platform:

```
python -m venv build-env
build-env/bin/pip install . pyinstaller
build-env/bin/pyinstaller packaging/agriscale.spec --noconfirm
```

**Build in an environment that holds the declared dependencies and
nothing else.** PyInstaller bundles what it finds. The first build of
this was made in a shared `site-packages` that happened to have torch and
CUDA in it, and came out at **4.6 GB**; the same spec in a clean virtual
environment gives **127 MB**.

## The three things that go wrong

Each of these was met while writing the spec, and each is checked by the
workflow.

### A worker's arguments read as a command

This is the one to know about, because it is invisible until the bundle is
asked to do the thing it was built for. `--threads 1` worked;
`--threads 2` died with joblib's `TerminatedWorkerError`, a message about
memory and segmentation faults. The cause was four lines above it:

```
agriscale: error: argument command: invalid choice:
'joblib.externals.loky.backend.popen_loky_posix'
```

A frozen build has no interpreter to hand a worker, so loky re-executes
the program with an interpreter's arguments — and the program parsed them
as its own. `multiprocessing.freeze_support()` is the stdlib's answer and
is **not enough**: `popen_loky_win32` honours it, `popen_loky_posix` does
not, and the resource tracker does not on either platform, so even on
Windows the tracker dies and takes the pool with it.
`modfilegen/frozen.py` covers the rest, and the module's docstring says
exactly which half each mechanism handles.

### Data the code cannot find

Six places resolve a data directory relative to their own module. Under a
bundle `__file__` points inside it, so each directory has to be bundled
at the matching relative path — that is what the `datas` list in the spec
is, and the comment there names the six. A missing entry surfaces as a
`FileNotFoundError` that says nothing about packaging, so the workflow
runs `selftest` **from another directory**: a file found only because the
repository happened to be next door fails there.

### One folder, not one file

`--onefile` is tempting and wrong here. It unpacks itself into a
temporary directory on every start, and every loky worker unpacks its own
copy of the same archive — so the parallel path this project is careful
about pays for itself several times over. A folder starts immediately and
the workers share it.

## What is not solved

**macOS Gatekeeper.** An unsigned bundle downloaded from the internet is
refused by default, and the way round it is per-machine and awkward to
explain to a class. Signing and notarising needs an Apple Developer
account. Until then, macOS students are better served by `pip install
agriscale` in a virtual environment, or by the Linux bundle under WSL.

**Antivirus.** A PyInstaller bundle is an unsigned executable that
unpacks code, which some corporate antivirus heuristics dislike. It
usually passes; it is worth testing on one machine of the kind the class
will use before the class.

**Size.** 127 MB, most of it numpy and pandas. That is the cost of not
installing Python.
