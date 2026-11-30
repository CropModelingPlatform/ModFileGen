"""REAL fixture values must not depend on SQLite's decimal parser."""
import sqlite3
from types import SimpleNamespace

from modfilegen import fixtures


def test_real_cells_are_bound_as_floats_and_text_is_preserved(tmp_path, monkeypatch):
    sources = tmp_path / 'sources'
    sources.mkdir()
    (sources / 'schema.sql').write_text(
        'CREATE TABLE Sample (a REAL, b DOUBLE, c FLOAT, label TEXT, missing REAL, empty REAL);'
    )
    decimal = '5.097422868953982'  # SQLite 3.46 parses this one ULP too high.
    (sources / 'Sample.csv').write_text(
        f'a,b,c,label,missing,empty\n{decimal},{decimal},{decimal},001,NULL,\n'
    )
    bindings = []

    class Connection(sqlite3.Connection):
        def executemany(self, statement, rows):
            rows = list(rows)
            bindings.extend(rows)
            return super().executemany(statement, rows)

    monkeypatch.setattr(fixtures, 'sqlite3', SimpleNamespace(
        connect=lambda path: sqlite3.connect(path, factory=Connection),
    ))
    database = fixtures.build_database(tmp_path / 'sample.db', sources)
    expected = [float(decimal)] * 3 + ['001', None, '']
    assert bindings == [expected]
    assert all(isinstance(value, float) for value in bindings[0][:3])
    with sqlite3.connect(database) as connection:
        assert connection.execute('SELECT * FROM Sample').fetchone() == tuple(expected)
