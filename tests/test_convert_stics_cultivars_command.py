"""The public command delegates cultivar mapping to the existing utility."""
import pytest

from modfilegen import cli


def inputs(tmp_path):
    source = tmp_path / 'old plants' / 'maize.txt'
    source.parent.mkdir()
    source.write_text('species\n9\nmoved\n7\nobsolete\n1\ncodevar\nA\nyield\n4\ncodevar\nB\nyield\n5\n')
    template = tmp_path / 'v11.txt'
    template.write_text('species\n11\nnew_species\n12\ncodevar\nA\nyield\n0\nmoved\n0\nnew_cultivar\n13\n')
    return source, template


def test_multiple_sources_keep_values_and_fill_v11_defaults(tmp_path, capsys):
    source, template = inputs(tmp_path)
    other = source.with_name('other.txt')
    other.write_bytes(source.read_bytes())
    before = source.read_bytes(), template.read_bytes()
    out = tmp_path / 'new plants'
    assert cli.main(['convert-stics-cultivars', str(source), str(other),
                     '--template', str(template), '--output-dir', str(out)]) == 0
    expected = ('species\n9\nnew_species\n12\ncodevar\nA\nyield\n4\nmoved\n7\nnew_cultivar\n13\n'
                'codevar\nB\nyield\n5\nmoved\n7\nnew_cultivar\n13\n')
    assert (out / source.name).read_text() == expected
    assert (out / other.name).read_bytes() == (out / source.name).read_bytes()
    assert b'\r\n' in (out / source.name).read_bytes()
    assert before == (source.read_bytes(), template.read_bytes())
    assert '2 cultivar(s)' in capsys.readouterr().out


@pytest.mark.parametrize('problem', ['missing', 'malformed', 'overwrite', 'duplicate'])
def test_errors_return_failure_without_traceback(tmp_path, capsys, problem):
    source, template = inputs(tmp_path)
    out = tmp_path / 'converted'
    sources = [source]
    if problem == 'missing':
        sources = [tmp_path / 'missing.txt']
    elif problem == 'malformed':
        source.write_text('unpaired\n')
    elif problem == 'overwrite':
        out = source.parent
    else:
        other = tmp_path / 'another' / source.name
        other.parent.mkdir()
        other.write_bytes(source.read_bytes())
        sources.append(other)
    before = source.read_bytes()
    assert cli.main(['convert-stics-cultivars', *map(str, sources),
                     '--template', str(template), '--output-dir', str(out)]) == 1
    assert 'cultivar conversion failed:' in capsys.readouterr().out
    assert source.read_bytes() == before
    if problem != 'overwrite':
        assert not out.exists()


def test_help_explains_version_and_required_options(capsys):
    with pytest.raises(SystemExit) as result:
        cli.main(['convert-stics-cultivars', '--help'])
    assert result.value.code == 0
    text = capsys.readouterr().out
    assert '--template' in text and '--output-dir' in text and 'v9' in text
