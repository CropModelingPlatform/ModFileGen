# -*- mode: python ; coding: utf-8 -*-
"""Build a standalone `agriscale` with no Python to install.

    pyinstaller packaging/agriscale.spec --noconfirm

One folder, not one file. `--onefile` unpacks itself into a temporary
directory on every start, which costs seconds per run and, worse, gives
each loky worker its own unpacking of the same archive: the parallel path
this project is careful about would pay for itself several times over. A
folder starts immediately and the workers share it.

The data has to land at the path the code looks for it at. Six places
resolve a data directory relative to their own module -- `fixtures.py`,
`run_config.py`, `output_configuration.py`, `run_command.py` for the
`package` key, and the APSIM management converter twice -- so each entry
below is bundled under `modfilegen/...`, which is where `__file__` points
inside the bundle. Dropping any of them turns `agriscale selftest` into a
FileNotFoundError that says nothing about packaging.

The model engines are NOT in here and cannot be: stics_modulo, DSSAT,
APSIM and CELSIUS are separate programs with their own licences. This
bundle removes the need to install Python and agriscale, not the need for
the engine being run. `agriscale engines` is what tells a student which
of the two is missing.
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

SOURCE = Path(SPECPATH).parent / "src" / "modfilegen"

datas = [
    # The run configuration `--write-config` hands over, and the output
    # variable catalogues every run reads.
    (str(SOURCE / "data_fixtures" / "modelconfig.yaml"), "modfilegen/data_fixtures"),
    (str(SOURCE / "data_fixtures" / "reference.sha256"), "modfilegen/data_fixtures"),
    (str(SOURCE / "config" / "outputs"), "modfilegen/config/outputs"),
    # The demo fixture `agriscale selftest` builds and runs, so a student
    # can check the install before having any data of their own.
    (str(SOURCE / "data_fixtures" / "masterinput"), "modfilegen/data_fixtures/masterinput"),
    (str(SOURCE / "data_fixtures" / "modelsdictionary"), "modfilegen/data_fixtures/modelsdictionary"),
    (str(SOURCE / "data_fixtures" / "celsius_v32_template"), "modfilegen/data_fixtures/celsius_v32_template"),
    (str(SOURCE / "data_fixtures" / "cultivars"), "modfilegen/data_fixtures/cultivars"),
]

hiddenimports = [
    # Every converter is reached through importlib by name, so static
    # analysis sees none of them.
    *collect_submodules("modfilegen.Converter"),
    *collect_submodules("modfilegen.Importer"),
    # The parallel worker is a second process PyInstaller never analysed,
    # and it re-imports these by name. loky is vendored inside joblib --
    # asking for a top-level `loky` gets `ERROR: Hidden import 'loky' not
    # found` and a bundle that fails only once it is asked to parallelise.
    "joblib",
    *collect_submodules("joblib.externals.loky"),
    "sqlite3",
]

analysis = Analysis(
    [str(Path(SPECPATH) / "agriscale_entry.py")],
    pathex=[str(Path(SPECPATH).parent / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        # Not imported by anything that runs a model, and they bring in
        # most of a GUI toolkit each.
        "matplotlib", "tkinter", "IPython", "jupyter", "notebook",
        "pytest", "sphinx",
    ],
    noarchive=False,
)
pyz = PYZ(analysis.pure)

executable = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="agriscale",
    console=True,
    debug=False,
    strip=False,
    upx=False,
)
COLLECT(
    executable,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    name="agriscale",
)
