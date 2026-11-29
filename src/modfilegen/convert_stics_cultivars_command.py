"""Expose the existing STICS v9 to v11 cultivar conversion in Agriscale."""

from pathlib import Path

from modfilegen.utils.convert_stics_v9_cultivars_to_v11 import convert


def add_arguments(parser):
    parser.add_argument("sources", nargs="+", type=Path,
                        help="STICS v9 plant/cultivar files")
    parser.add_argument("--template", required=True, type=Path,
                        help="STICS v11 plant file supplying the layout and new defaults")
    parser.add_argument("--output-dir", required=True, type=Path,
                        help="destination directory; source filenames are retained")
    return parser


def perform(arguments, stream):
    inputs = [arguments.template, *arguments.sources]
    destinations = [arguments.output_dir / source.name for source in arguments.sources]
    try:
        for path in inputs:
            if not path.is_file():
                raise ValueError(f"no such input file: {path}")
        resolved_inputs = {path.resolve() for path in inputs}
        resolved_destinations = [path.resolve() for path in destinations]
        if len(set(path.name.casefold() for path in destinations)) != len(destinations):
            raise ValueError("source filenames must be distinct in the output directory")
        if resolved_inputs.intersection(resolved_destinations):
            raise ValueError("the output directory must not overwrite a source or the template")
        for source, destination in zip(arguments.sources, destinations):
            stats = convert(source, arguments.template, destination)
            print(
                f"{source} -> {destination}: {stats.varieties} cultivar(s), "
                f"species from v9={stats.species_from_v9}, "
                f"new species defaults={stats.species_from_default}, "
                f"cultivar parameters from v9={stats.variety_from_v9}, "
                f"moved from species={stats.moved_from_species}, "
                f"new cultivar defaults={stats.variety_from_default}, "
                f"dropped species parameters={len(stats.drop_specie_param_v9)}, "
                f"dropped cultivar parameters={len(stats.drop_variety_param_v9)}",
                file=stream,
            )
    except (OSError, ValueError) as error:
        print(f"cultivar conversion failed: {error}", file=stream)
        return 1
    return 0
