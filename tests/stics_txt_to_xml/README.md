# STICS text-to-XML fixtures

These are the inputs of `modfilegen.utils.stics_txt_to_xml`, which converts
STICS **v11 text** files -- the alternating name/value lines the executable
reads -- into **v11 XML** files, the form JavaSTICS edits. Both sides are
version 11: what changes is the encoding, not the version. (The separate
`src/modfilegen/utils/convert_stics_v9_cultivars_to_v11.py` is the one that
converts between versions.)

A template is required on the XML side because the text format carries the
values but none of the XML hierarchy or parameter metadata: formalism names,
bounds, formats and option choices live only in the XML.

## Three kinds of file, and they look alike

Each subdirectory holds one STICS file type:

| directory | input: the v11 text file | input: the v11 XML template |
| --- | --- | --- |
| `plant/` | `maiplt1_c850.txt`, `maiplt1_c900.txt` | `plant_template.xml` |
| `soil/` | `AUS_A_MZ_88.sol`, `NIG_C_MZ_95.sol` | `template_sols.xml` |
| `initialization/` | `ficini.txt` | `template_mais_ini.xml` |
| `tec/` | `fictec1.txt` | `template_Mais_tec.xml` |
| `station/` | `station.txt` | `template_statio5j_sta.xml` |
| `general_parameters/` | `tempopar.sti`, `tempoparv6.sti` | `param_gen.xml`, `param_newform.xml` |

**`generated_xml/` is output, and the tests do not write it.** Every test
writes to pytest's `tmp_path` and asserts against the text source, never
against a stored XML. Those files are the result of a run made by hand and
left in place, so they are not versioned -- with one exception below.

Two naming traps:

- in `general_parameters/`, the template is **not** `template_param_gen.xml`
  but `param_gen.xml`, the same name as its own output one directory down;
- the generated `param_gen.xml` is *smaller* than its template (45 KB against
  52 KB) although it carries more: the converter reindents.

The exception: `test_usm_directory_generates_usms_associated_xml_and_yearly_climates`
reads `general_parameters/generated_xml/param_gen.xml` and `param_newform.xml`
as **inputs**. It wants the filled files, not the empty templates, so those
two are versioned while every other `generated_xml/` is not.

## `usms/`, and the database

`usms/` is a different thing: a whole JavaSTICS workspace, eight USM
directories each with `climat.txt`, `ficini.txt`, `ficplt1.txt`, `fictec1.txt`,
`new_travail.usm`, `param.sol` and `station.txt`, plus `usms.xml` beside it and
the `QN_STICS.xlsx` summary template. It is the input of the one end-to-end
test, which produces `usms.xml`, the soils, the yearly climate files and the
associated XML files.

That test also needs a MasterInput database, and the development database that
produced this workspace is 54 MB -- which is why this fixture used to live
outside the repository and the test could only be skipped on a fresh clone.
It no longer is: `MasterInput_usms_test.db` is 500 KB and the test passes
against it. `trim_masterinput.py` builds it and documents exactly which tables
are kept and why; the short version is that `SticsProfile` (19.9 MB) and
`RAclimateD` (5.0 MB) are never read by this conversion.

A full `MasterInput.db` left in `usms/` is ignored by git, so a developer can
keep theirs beside the versioned one.

## What is not versioned

`.gitignore` ignores `/tests/*`, so the files here are tracked explicitly
(`git add -f`). Deliberately left out:

- every `*/generated_xml/` except `general_parameters/`, and
  `usms_generated_xml/` -- outputs;
- `usms/*.obs` -- an output of a past run; the test generates its own;
- `usms/MasterInput.db` -- the 54 MB development database.

The twenty tests in `tests/test_stics_txt_to_xml.py` pass with none of them
present, which is how that list was established rather than guessed.
