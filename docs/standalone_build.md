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

1. **Right-click `agriscale-windows.zip` → Properties → tick Unblock**,
   at the bottom of the General tab. Then extract it, somewhere it can
   stay — `Documents`, a USB stick, a network drive.
2. Double-click **`agriscale-shell.cmd`** inside the folder.
3. `agriscale selftest`

Step 1 is not optional advice, it is the step a class will otherwise get
stuck on — see below.

`selftest` needs no engine and no data. It rebuilds the demo database from
the files inside the bundle and compares digests, so it answers the only
question worth asking first: is this copy sound?

Then, with a model to run:

```
agriscale run --config modelconfig.yml
```

and `agriscale run --write-config modelconfig.yml` writes a configuration
file with every option and its default, generated from the command itself.

### Unblock the zip first, or Windows asks about every file

Windows marks anything downloaded from the internet with a
`Zone.Identifier` stream, the *Mark of the Web*, and Explorer's own
extractor **copies that mark onto every extracted file**. So the launcher
comes out of the zip as a file "from another computer", and Windows
refuses to run it without a confirmation:

> The publisher could not be verified. Are you sure you want to run this
> software? — Publisher: **Unknown publisher**

It has nothing to do with what the script contains: a two-line `.cmd`
gets the same dialog. It is only saying that no digital signature
identifies who wrote it.

The dialog is passable — **Run**, and untick "Always ask before opening
this file" — but a class should not meet it at all, and unblocking the
**zip** rather than the files is what prevents it: the mark is removed at
the source and nothing extracted carries it. After the fact, in
PowerShell:

```powershell
Get-ChildItem -Recurse C:\path\to\agriscale | Unblock-File
```

`Unblock-File` is a cmdlet and not a script, so ExecutionPolicy does not
block it.

**A file copied from a USB stick or a local network share never gets the
mark.** Handing the folder out on site, rather than by download, avoids
the question entirely — which for a workshop is the simplest answer.

This is a nuisance, not a wall. The wall is AppLocker: an institution
that forbids running an `.exe` outside `Program Files` will refuse the
bundle with "Access is denied", and nothing on this side fixes that
without a code-signing certificate in the organisation's name. Tell those
machines apart with `whoami /groups | findstr /i applocker`.

### Why a launcher and not the PATH

Three steps and no path to type, which is the point: a student who has to
write `C:\Users\...\agriscale\agriscale.exe` at every command will get it
wrong, and a student told to edit their PATH has been given a durable
change to their machine that they cannot undo.

`agriscale-shell` puts its **own folder** on the PATH of the window it
opens, and nothing else:

* It installs nothing and changes nothing outside that window. Closing it
  undoes everything.
* It finds the folder from the script's own location (`%~dp0`, or
  `dirname $0`), so moving or renaming the folder breaks nothing.
* Each platform gets the extension its shell will run: `.cmd` on Windows,
  `.command` on macOS — Finder runs that one on a double-click — and
  `.sh` on Linux. The workflow copies the right one in before zipping.

**It is a `.cmd` on Windows, deliberately, and not the PowerShell script
one might expect.** PowerShell's ExecutionPolicy refuses an unsigned
script downloaded from the internet by default, so a shipped `.ps1`
fails with a message about signing that a class cannot be asked to work
around. A `.cmd` is subject to no such policy.

### If somebody does want a permanent PATH

For a machine the student uses often, in PowerShell, once:

```powershell
$dir = "C:\Users\<name>\agriscale"
$user = [Environment]::GetEnvironmentVariable('PATH', 'User')
if ($user -notlike "*$dir*") {
  [Environment]::SetEnvironmentVariable('PATH', "$user;$dir", 'User')
}
```

Then reopen the terminal: a process reads its environment at start and
never re-reads it. On macOS and Linux, `echo 'export
PATH="$HOME/agriscale:$PATH"' >> ~/.zshrc`.

**Do not use `setx PATH "%PATH%;..."`**, which is what most search
results suggest. `%PATH%` is the machine and user variables already
merged, so that command copies the whole system PATH into the user's own,
and `setx` truncates at 1024 characters. It is a well-known way to break
a PATH irreversibly. The lines above write only the User scope, need no
administrator rights, and are idempotent.

The folder must then stay where it was when it was added. A student who
unzips into `Downloads`, sets the PATH, and later empties that folder
gets `agriscale` as an unknown command, with nothing in the message to
say why — which is the other reason the launcher is the default advice.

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
