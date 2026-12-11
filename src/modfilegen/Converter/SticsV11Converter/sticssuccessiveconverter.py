"""STICS v11 converter for rotations and long-term experiments.

One SimUnitList row describes the whole experiment.  Its idMangt points to
multiple CropManagement rows, ordered first by SeasonOrder and then by
PlantOrder.  PlantOrder therefore remains local to a season and can represent
mixed crops without being confused with the temporal sequence.
"""

from datetime import date, timedelta
from pathlib import Path
from time import time
import os
import shutil
import sqlite3
import subprocess
import traceback
import uuid

import pandas as pd

from modfilegen.selected_time_outputs import stics_inputs, enrich_summary
from modfilegen import GlobalVariables
from modfilegen.weather_coverage import keep_simulations_with_weather
from modfilegen.parameter_resolver import ParameterResolver
from modfilegen.coordinate_resolver import CoordinateResolver
from modfilegen.soil_repository import SoilDataRepository
from modfilegen.irrigation_repository import IrrigationRepository
from modfilegen.output_configuration import OutputConfiguration
from modfilegen.Converter.SticsConverter.summary_output import (
    build_rap_mod,
    stics_report_fields,
    transform_summary_dataframe,
)
from . import sticsclimatconverter
from . import sticsficiniconverter
from . import sticsficplt1converter
from . import sticsfictec1converter
from . import sticsnewtravailconverter
from . import sticsparamsolconverter
from . import sticsrunner
from . import sticsstationconverter
from . import sticstempoparconverter
from .sticsconverter import (
    common_prof,
    common_rap,
    common_tempopar,
    common_tempoparv6,
    common_var,
    daily_variables,
    collect_daily_outputs,
    collect_profile_outputs,
    create_df_summary,
    export as prepare_sqlite_indexes,
    fetch_data_from_sqlite,
    save_daily_output,
    save_profile_output,
    write_file,
)


STATE_FILES = ("recup.tmp",)
REQUIRED_CROP_COLUMNS = {
    "idMangt",
    "SeasonOrder",
    "PlantOrder",
    "sowingdate",
}
REPORT_HEADER = (
    "P_usm;wlieu;ansemis;P_iwater;ancours;ifin;nbdays;P_ichsl;group;"
    "P_codeplante;stade;nomversion;masec(n);mafruit;chargefruit;iplts;"
    "ilevs;iflos;imats;irecs;laimax;QNplante;Qles;QNapp;ces;cep"
)


def julian_date(year, day):
    return date(int(year), 1, 1) + timedelta(days=int(day) - 1)


def year_day(value):
    return value.year, value.timetuple().tm_yday


def simulation_start_date(simulation):
    return julian_date(simulation["StartYear"], simulation["StartDay"])


def simulation_end_date(simulation):
    return julian_date(simulation["EndYear"], simulation["EndDay"])


def _table_columns(connection, table):
    return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def _first_operation_offset(connection, plant):
    """Return the earliest sowing-relative operation offset for one plant."""
    offsets = [0]
    operation_sources = (
        ("SoilTillageOperations", "SoilTillPolicyCode", "SoilTillPolicyCode", "DSTill"),
        ("OrganicFOperations", "OFertiPolicyCode", "OFertiPolicyCode", "Dferti"),
        ("InorganicFOperations", "InoFertiPolicyCode", "InorgFertiPolicyCode", "Dferti"),
        ("IrrigationFOperations", "IrrigationPolicyCode", "IrrigationPolicyCode", "DIrrigation"),
    )
    for table, plant_policy_column, operation_policy_column, date_column in operation_sources:
        policy_value = plant.get(plant_policy_column)
        if policy_value is None or pd.isna(policy_value):
            continue
        columns = _table_columns(connection, table)
        if operation_policy_column not in columns or date_column not in columns:
            continue
        rows = connection.execute(
            f"SELECT {date_column} FROM {table} WHERE {operation_policy_column} = ?",
            (str(policy_value),),
        )
        offsets.extend(int(row[0]) for row in rows if row[0] is not None)
    return min(offsets)


def fetch_rotation_seasons(connection, simulation):
    """Expand and validate a management pattern over one SimUnitList period."""
    crop_columns = _table_columns(connection, "CropManagement")
    missing = REQUIRED_CROP_COLUMNS - crop_columns
    if missing:
        raise ValueError(
            "CropManagement is missing successive-simulation columns: "
            + ", ".join(sorted(missing))
        )

    dataframe = pd.read_sql_query(
        """
        SELECT cm.*, lc.SpeciesName
        FROM CropManagement AS cm
        LEFT JOIN ListCultivars AS lc ON lc.IdCultivar = cm.Idcultivar
        WHERE cm.idMangt = ?
        ORDER BY cm.SeasonOrder, cm.PlantOrder
        """,
        connection,
        params=(str(simulation["idMangt"]),),
    )
    if dataframe.empty:
        raise ValueError(f"No CropManagement rows for idMangt={simulation['idMangt']}")

    offset_column = next(
        (name for name in ("SeasonYearOffset", "SowingYearOffset") if name in crop_columns),
        None,
    )
    if offset_column is None:
        raise ValueError(
            "CropManagement is missing SeasonYearOffset (or legacy SowingYearOffset)"
        )
    if offset_column != "SeasonYearOffset":
        dataframe["SeasonYearOffset"] = dataframe[offset_column]

    for column in ("SeasonOrder", "PlantOrder", "SeasonYearOffset", "sowingdate"):
        dataframe[column] = pd.to_numeric(dataframe[column], errors="raise").astype(int)

    orders = sorted(dataframe["SeasonOrder"].unique().tolist())
    if orders != list(range(1, len(orders) + 1)):
        raise ValueError(f"SeasonOrder must be contiguous from 1; found {orders}")

    experiment_start = simulation_start_date(simulation)
    experiment_end = simulation_end_date(simulation)
    pattern = []

    for season_order, plants_df in dataframe.groupby("SeasonOrder", sort=True):
        plants_df = plants_df.sort_values("PlantOrder")
        plant_orders = plants_df["PlantOrder"].tolist()
        if plant_orders != list(range(1, len(plant_orders) + 1)):
            raise ValueError(
                f"PlantOrder for season {season_order} must be contiguous from 1; "
                f"found {plant_orders}"
            )

        year_offsets = plants_df["SeasonYearOffset"].unique().tolist()
        if len(year_offsets) != 1:
            raise ValueError(
                f"All plants in season {season_order} must share SeasonYearOffset"
            )

        plants = plants_df.to_dict(orient="records")
        for plant in plants:
            plant["ManagementPlantOrder"] = int(plant["PlantOrder"])
        pattern.append(
            {
                "ManagementSeasonOrder": int(season_order),
                "PatternYearOffset": int(year_offsets[0]),
                "IsMixedCrop": len(plants) > 1,
                "Plants": plants,
            }
        )

    minimum_offset = min(season["PatternYearOffset"] for season in pattern)
    if minimum_offset < 0:
        raise ValueError(f"SeasonYearOffset cannot be negative; found {minimum_offset}")
    maximum_offset = max(season["PatternYearOffset"] for season in pattern)
    # Offsets locate the pattern relative to StartYear; they do not add empty
    # years to its repetition period.  A single season at offset 1 is an
    # annual pattern whose first occurrence is simply in StartYear + 1.
    pattern_years = maximum_offset - minimum_offset + 1

    occurrences = []
    cycle_index = 0
    reached_experiment_end = False
    while not reached_experiment_end:
        seasons_added = 0
        for template in pattern:
            repeated_offset = (
                template["PatternYearOffset"] + cycle_index * pattern_years
            )
            sowing_year = int(simulation["StartYear"]) + repeated_offset
            plants = [dict(plant) for plant in template["Plants"]]
            for plant in plants:
                plant["SowingDate"] = julian_date(sowing_year, plant["sowingdate"])
                plant["FirstOperationDate"] = plant["SowingDate"] + timedelta(
                    days=_first_operation_offset(connection, plant)
                )

            first_operation = min(plant["FirstOperationDate"] for plant in plants)
            if first_operation > experiment_end:
                reached_experiment_end = True
                break

            if occurrences and first_operation <= occurrences[-1]["FirstOperationDate"]:
                raise ValueError(
                    f"Repeated season {len(occurrences) + 1} (management season "
                    f"{template['ManagementSeasonOrder']}) has its first operation on "
                    f"{first_operation}, not after the preceding season's first operation "
                    f"on {occurrences[-1]['FirstOperationDate']}"
                )

            occurrences.append(
                {
                    "SeasonOrder": len(occurrences) + 1,
                    "ManagementSeasonOrder": template["ManagementSeasonOrder"],
                    "CycleIndex": cycle_index,
                    "SeasonYearOffset": repeated_offset,
                    "PatternYearOffset": template["PatternYearOffset"],
                    "FirstOperationDate": first_operation,
                    "IsMixedCrop": template["IsMixedCrop"],
                    "Plants": plants,
                }
            )
            seasons_added += 1

        if seasons_added == 0:
            break
        cycle_index += 1

    if not occurrences:
        return []
    if occurrences[0]["FirstOperationDate"] < experiment_start:
        raise ValueError(
            f"The first season operation on {occurrences[0]['FirstOperationDate']} "
            f"precedes the simulation start on {experiment_start}"
        )

    for index, season in enumerate(occurrences):
        season["StartDate"] = (
            experiment_start if index == 0 else season["FirstOperationDate"]
        )
        season["EndDate"] = (
            occurrences[index + 1]["FirstOperationDate"] - timedelta(days=1)
            if index + 1 < len(occurrences)
            else experiment_end
        )
        if season["EndDate"] < season["StartDate"]:
            raise ValueError(
                f"Season {season['SeasonOrder']} ends before it starts: "
                f"{season['StartDate']} -> {season['EndDate']}"
            )

    return occurrences


def build_season_row(simulation, season):
    row = dict(simulation)
    row["SeasonOrder"] = season["SeasonOrder"]
    row["is_mixed_crop"] = int(season["IsMixedCrop"])
    row["StartYear"], row["StartDay"] = year_day(season["StartDate"])
    row["EndYear"], row["EndDay"] = year_day(season["EndDate"])
    return row


def season_fictec_date_offset(row, season):
    """Offset management dates from the start year of this seasonal STICS run."""
    sowing_year = int(season["Plants"][0]["SowingDate"].year)
    season_start_year = int(row["StartYear"])
    return sticsfictec1converter._season_year_offset_days(
        season_start_year, sowing_year - season_start_year
    )


def set_usm_parameter(usm_file, parameter, value):
    path = Path(usm_file)
    lines = path.read_text().splitlines()
    marker = f":{parameter}"
    for index, line in enumerate(lines):
        if line.strip().lower() == marker.lower():
            if index + 1 >= len(lines):
                raise ValueError(f"Missing value after {marker} in {path}")
            lines[index + 1] = str(value)
            path.write_text("\n".join(lines) + "\n")
            return
    raise ValueError(f"{marker} not found in {path}")


def is_leap_year(year):
    year = int(year)
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def stics_datefin(start_year, end_year, end_day):
    total = int(end_day)
    for year in range(int(start_year), int(end_year)):
        total += 366 if is_leap_year(year) else 365
    return total


def adapt_usm_calendar(usmdir, row):
    usm_file = Path(usmdir) / "new_travail.usm"
    number_of_years = int(row["EndYear"]) - int(row["StartYear"]) + 1
    set_usm_parameter(usm_file, "datedebut", int(row["StartDay"]))
    set_usm_parameter(
        usm_file,
        "datefin",
        stics_datefin(row["StartYear"], row["EndYear"], row["EndDay"]),
    )
    set_usm_parameter(usm_file, "fclim1", f"cli{row['idPoint']}j.{row['StartYear']}")
    second_climate_year = (
        int(row["StartYear"])
        if int(row["StartYear"]) == int(row["EndYear"])
        else int(row["StartYear"]) + 1
    )
    set_usm_parameter(usm_file, "fclim2", f"cli{row['idPoint']}j.{second_climate_year}")
    set_usm_parameter(usm_file, "nbans", number_of_years)
    set_usm_parameter(usm_file, "culturean", number_of_years)


def normalize_successive_recup(usmdir):
    recup_path = Path(usmdir) / "recup.tmp"
    if not recup_path.exists():
        raise FileNotFoundError(f"Missing recup.tmp in {usmdir}")
    lines = recup_path.read_text().splitlines()
    if not lines or not lines[0].strip():
        raise ValueError(f"Empty recup.tmp in {usmdir}")
    first_line = lines[0].split()
    if len(first_line) == 4:
        usm_lines = (Path(usmdir) / "new_travail.usm").read_text().splitlines()
        marker_index = next(
            i for i, value in enumerate(usm_lines) if value.strip().lower() == ":nbplantes"
        )
        first_line.append(str(int(float(usm_lines[marker_index + 1]))))
        lines[0] = " ".join(first_line)
        recup_path.write_text("\n".join(lines) + "\n")


def copy_successive_state(previous_usmdir, current_usmdir):
    normalize_successive_recup(previous_usmdir)
    missing = [name for name in STATE_FILES if not (Path(previous_usmdir) / name).exists()]
    if missing:
        raise FileNotFoundError(f"Missing successive state files: {missing}")
    for name in STATE_FILES:
        shutil.copy2(Path(previous_usmdir) / name, Path(current_usmdir) / name)


def load_static_stics_files(package):
    """`rap.mod`, `var.mod` and `prof.mod` for one successive run.

    Same rule as the standard converter: `var.mod` comes from the daily
    catalogue, and a `var.mod` placed by hand in `<package>/data/stics_params`
    still wins because somebody put it there on purpose -- but it says so,
    rather than overruling `--daily-selection` in silence. Before this,
    successive runs called `common_var()` directly and ignored the selection
    without a word.
    """
    parameters = Path(package) / "data" / "stics_params"
    var = daily_variables()
    if not parameters.exists():
        return common_rap(), var, common_prof()
    rap = (parameters / "rap.mod").read_text()
    prof = (parameters / "prof.mod").read_text()
    override = parameters / "var.mod"
    if override.exists():
        var = override.read_text()
        print(
            f"\u2139\ufe0f  var.mod taken from {override}; "
            "--daily-selection is ignored",
            flush=True,
        )
    return rap, var, prof


def create_context(
    mi, md, directory_path, temp_dir, pltfolder, package, dt,
    soil_ids=None, q0_strategy="default", management_ids=None, point_ids=None,
    ini_ids=None,
    stics_executable=None, albedo_strategy="measured", output_options=None,
):
    template_rap, var, prof = load_static_stics_files(package)
    # Resolved in main() and handed down, like the executable and the
    # strategies: GlobalVariables does not cross into a loky worker, so
    # read here they would always be the module defaults -- no catalogue
    # and "legacy" -- and the output configuration would take effect at
    # one thread and not above it. rap.mod is a generated input, so the
    # difference is in what STICS is asked to write.
    options = output_options or {}
    output_configuration = OutputConfiguration.from_files(
        options.get("outputVariablesConfig"),
        options.get("outputSelectionsConfig"),
        options.get("profileVariablesConfig"),
    )
    output_selection = options.get("outputSelection", "legacy")
    rap = build_rap_mod(
        output_configuration, output_selection, template_rap, model="sticsv11"
    )
    rap, var = stics_inputs(rap, var, output_configuration, options.get('selectedTimeOutputs'))
    report_fields = tuple(line.strip() for line in rap.splitlines()[5:] if line.strip())
    context = {
        "directory_path": directory_path,
        "temp_dir": temp_dir,
        "pltfolder": pltfolder,
        "dt": dt,
        "rap": rap,
        "var": var,
        "prof": prof,
        "tempopar": common_tempopar(md),
        "tempoparv6": common_tempoparv6(md),
        "master": sqlite3.connect(mi),
        "dictionary": sqlite3.connect(md),
        "q0_strategy": q0_strategy,
        # Resolved in main(): GlobalVariables does not cross into a loky
        # worker, so a worker that looked it up itself would always get the
        # default.
        "stics_executable": stics_executable,
        "output_configuration": output_configuration,
        "output_selection": output_selection,
        "report_header": ";".join([
            "P_usm", "wlieu", "ansemis", "P_iwater", "ancours", "ifin",
            "nbdays", "P_ichsl", "group", "P_codeplante", "stade",
            "nomversion", *report_fields,
        ]),
        "paramsol_cache": {},
    }
    context['rap'], context['var'] = stics_inputs(
        context['rap'], context['var'], output_configuration,
        options.get('selectedTimeOutputs'))
    soil_ids = set(soil_ids or ())
    context["parameter_resolver"] = ParameterResolver(
        context["dictionary"], context["master"]
    )
    context["parameter_resolver"].prefetch(
        "sticsv11", {"paramsol"}, soil_ids
    )
    context["parameter_resolver"].prefetch_management(
        "sticsv11", {"fictec1", "fictec2"}, set(management_ids or ())
    )
    context["parameter_resolver"].prefetch_point(
        "sticsv11", {"station"}, set(point_ids or ())
    )
    context["parameter_resolver"].prefetch_initial_conditions(
        "sticsv11", {"ficini"}, set(ini_ids or ())
    )
    context["coordinate_resolver"] = CoordinateResolver(context["master"])
    context["coordinate_resolver"].prefetch(set(point_ids or ()))
    context["soil_repository"] = SoilDataRepository(
        context["master"], albedo_strategy=albedo_strategy)
    context["soil_repository"].prefetch(soil_ids)
    context["irrigation_repository"] = IrrigationRepository(context["master"])
    context["irrigation_repository"].prefetch_managements(
        set(management_ids or ())
    )
    return context


def write_cached_paramsol(context, usmdir, id_soil):
    soil_key = str(id_soil).strip().casefold()
    if soil_key not in context["paramsol_cache"]:
        context["paramsol_cache"][soil_key] = (
            sticsparamsolconverter.SticsParamSolConverter().export(
                context["parameter_resolver"], context["soil_repository"],
                str(usmdir), id_soil, q0_strategy=context["q0_strategy"],
            )
        )
    else:
        write_file(
            str(usmdir), "param.sol", context["paramsol_cache"][soil_key]
        )


def generate_season_inputs(simulation, season, context):
    row = build_season_row(simulation, season)
    season_key = f"{row['idsim']}__season_{season['SeasonOrder']:03d}"
    usmdir = Path(context["temp_dir"]) / season_key
    usmdir.mkdir(parents=True, exist_ok=True)
    sim_path = os.path.join(
        context["directory_path"], str(row["idsim"]), str(row["idPoint"]), str(row["StartYear"])
    )
    season_order = season["SeasonOrder"]
    management_season_order = season["ManagementSeasonOrder"]
    fictec_date_offset = season_fictec_date_offset(row, season)
    season_end_day = stics_datefin(
        row["StartYear"], row["EndYear"], row["EndDay"]
    )

    write_file(str(usmdir), "tempoparv6.sti", context["tempoparv6"])
    sticstempoparconverter.SticsTempoparConverter().export(
        sim_path, context["master"], context["tempopar"], str(usmdir)
    )
    write_cached_paramsol(context, usmdir, row["idsoil"])
    sticsstationconverter.SticsStationConverter().export(
        sim_path, context["dictionary"], context["master"], context["rap"],
        context["var"], context["prof"], str(usmdir),
        season_order=management_season_order,
        parameter_resolver=context["parameter_resolver"],
    )
    sticsnewtravailconverter.SticsNewTravailConverter().export(
        sim_path, context["dictionary"], context["master"], str(usmdir),
        season_order=management_season_order,
    )
    sticsficiniconverter.SticsFicIniConverter().export(
        sim_path, context["dictionary"], context["master"], str(usmdir),
        season_order=management_season_order, dt=context["dt"],
        parameter_resolver=context["parameter_resolver"],
    )
    sticsclimatconverter.SticsClimatConverter().export(
        sim_path,
        context["dictionary"],
        context["master"],
        str(usmdir),
        start_year=row["StartYear"],
        end_year=row["EndYear"],
    )
    sticsfictec1converter.SticsFictec1Converter().export(
        sim_path, context["dictionary"], context["master"], str(usmdir),
        season_order=management_season_order, date_offset=fictec_date_offset,
        simulation_end_day=season_end_day,
        irrigation_repository=context["irrigation_repository"],
        parameter_resolver=context["parameter_resolver"],
    )
    sticsficplt1converter.SticsFicplt1Converter().export(
        sim_path, context["master"], context["pltfolder"], str(usmdir),
        season_order=management_season_order,
    )
    adapt_usm_calendar(str(usmdir), row)
    return row, str(usmdir), season_key


def run_stics(usmdir, output_dir, dailyoutput=0, executable=None):
    # Reusing a seasonal directory must not append results from a previous run.
    for report_name in ("mod_rapport.sti", "mod_rapportA.sti", "mod_rapportP.sti"):
        report = Path(usmdir) / report_name
        if report.exists():
            report.unlink()
    if int(dailyoutput) == 1:
        for daily_file in Path(usmdir).glob("mod_s*.sti"):
            daily_file.unlink()
        for profile_file in Path(usmdir).glob("mod_profil*.sti"):
            profile_file.unlink()
    # dt is 0: a seasonal USM directory is reused by the next season of the
    # same rotation, so it must survive the run.
    return sticsrunner.run_stics(
        usmdir, output_dir, 0, dailyoutput, executable=executable
    )


def collect_reports(
    simulation, season, season_key, directory_path, coordinates, report_header
):
    if season["IsMixedCrop"]:
        reports = [
            ("P", 1, f"mod_rapportP_{season_key}.sti"),
            ("A", 2, f"mod_rapportA_{season_key}.sti"),
        ]
    else:
        reports = [("", 1, f"mod_rapport_{season_key}.sti")]

    dataframes = []
    for plant_role, plant_order, filename in reports:
        report = Path(directory_path) / filename
        if not report.exists():
            print(f"Warning: {report} does not exist", flush=True)
            continue
        if report.stat().st_size == 0:
            # As on the standard path: a season that reached no stage
            # writes nothing, and that cannot be allowed to end the run.
            print(f"Warning: {report} is empty, so this season contributes"
                  " no summary row", flush=True)
            report.unlink()
            continue
        lines = report.read_text().splitlines()
        if lines and "ansemis" not in lines[0]:
            report.write_text(report_header + "\n" + "\n".join(lines) + "\n")
        dataframe = create_df_summary(
            str(report), coordinates, str(simulation["idsim"]), plant_role,
            preserve_raw=True,
        )
        dataframe.insert(3, "SeasonOrder", season["SeasonOrder"])
        dataframe.insert(4, "PlantOrder", plant_order)
        dataframes.append(dataframe)
        report.unlink()
    return dataframes


def process_simulation(
    simulation, mi, md, directory_path, temp_dir, pltfolder, package, dt,
    dailyoutput=0, q0_strategy="default", context=None,
):
    owns_context = context is None
    if owns_context:
        context = create_context(
            mi, md, directory_path, temp_dir, pltfolder, package, dt,
            soil_ids={simulation["idsoil"]},
            management_ids={simulation["idMangt"]},
            point_ids={simulation["idPoint"]},
            ini_ids={simulation["idIni"]},
            q0_strategy=q0_strategy,
        )
    usm_dirs = []
    dataframes = []
    daily_dataframes = []
    profile_dataframes = []
    previous_usmdir = None
    try:
        seasons = fetch_rotation_seasons(context["master"], simulation)
        for season_index, season in enumerate(seasons):
            print(
                f"Successive iteration {season_index}/{len(seasons) - 1}: ",
                flush=True,
            )
            _, usmdir, season_key = generate_season_inputs(simulation, season, context)
            usm_dirs.append(usmdir)
            usm_file = Path(usmdir) / "new_travail.usm"
            if previous_usmdir is None:
                set_usm_parameter(usm_file, "codesuite", 0)
            else:
                copy_successive_state(previous_usmdir, usmdir)
                set_usm_parameter(usm_file, "codesuite", 1)

            run_stics(
                usmdir, directory_path, dailyoutput,
                executable=context["stics_executable"],
            )
            for state_file in STATE_FILES:
                if not (Path(usmdir) / state_file).exists():
                    raise FileNotFoundError(
                        f"STICS did not create {state_file} for season {season['SeasonOrder']}"
                    )
            normalize_successive_recup(usmdir)
            dataframes.extend(
                collect_reports(
                    simulation,
                    season,
                    season_key,
                    directory_path,
                    context["coordinate_resolver"].resolve(simulation["idPoint"]),
                    context["report_header"],
                )
            )
            if int(dailyoutput) == 1:
                daily_dataframes.extend(
                    collect_daily_outputs(
                        directory_path,
                        season_key,
                        simulation["idsim"],
                        season["SeasonOrder"],
                        season["IsMixedCrop"],
                    )
                )
                profile_dataframes.extend(
                    collect_profile_outputs(
                        directory_path,
                        season_key,
                        simulation["idsim"],
                        season["SeasonOrder"],
                        season["IsMixedCrop"],
                    )
                )
            previous_usmdir = usmdir
    finally:
        if owns_context:
            context["master"].close()
            context["dictionary"].close()
        if dt == 1:
            for usmdir in usm_dirs:
                shutil.rmtree(usmdir, ignore_errors=True)

    summary = pd.concat(dataframes, ignore_index=True) if dataframes else pd.DataFrame()
    daily = (
        pd.concat(daily_dataframes, ignore_index=True)
        if daily_dataframes else pd.DataFrame()
    )
    profile = (
        pd.concat(profile_dataframes, ignore_index=True)
        if profile_dataframes else pd.DataFrame()
    )
    return summary, daily, profile


def process_simulation_batch(
    simulations, mi, md, directory_path, temp_dir, pltfolder, package, dt,
    dailyoutput=0, q0_strategy="default", stics_executable=None,
    albedo_strategy="measured", output_options=None,
):
    """Process several simulations with one shared, prefetched context."""
    context = create_context(
        mi, md, directory_path, temp_dir, pltfolder, package, dt,
        soil_ids={simulation["idsoil"] for simulation in simulations},
        management_ids={simulation["idMangt"] for simulation in simulations},
        point_ids={simulation["idPoint"] for simulation in simulations},
        ini_ids={simulation["idIni"] for simulation in simulations},
        q0_strategy=q0_strategy,
        stics_executable=stics_executable,
        albedo_strategy=albedo_strategy,
        output_options=output_options,
    )
    try:
        return [
            process_simulation(
                simulation, mi, md, directory_path, temp_dir, pltfolder,
                package, dt, dailyoutput, q0_strategy, context=context,
            )
            for simulation in simulations
        ]
    finally:
        context["master"].close()
        context["dictionary"].close()


def main(simulations=None):
    from joblib import Parallel, delayed

    mi = GlobalVariables.get("dbMasterInput")
    md = GlobalVariables.get("dbModelsDictionary")
    directory_path = GlobalVariables.get("directorypath", os.getcwd())
    pltfolder = GlobalVariables.get("pltfolder")
    temp_dir = GlobalVariables.get("tempDir") or os.path.join(directory_path, "temp")
    package = GlobalVariables.get("package") or str(Path(__file__).resolve().parents[3])
    nthreads = max(1, int(GlobalVariables.get("nthreads", 1)))
    dt = int(GlobalVariables.get("dt", 0))
    dailyoutput = int(GlobalVariables.get("dailyoutput", 0))
    q0_strategy = GlobalVariables.get("sticsv11Q0Strategy", "default")
    albedo_strategy = GlobalVariables.get("albedoStrategy", "measured")
    output_options = {
        name: GlobalVariables.get(name)
        for name in ("outputVariablesConfig", "outputSelectionsConfig",
                     "profileVariablesConfig", "selectedTimeOutputs")
    }
    output_options["outputSelection"] = GlobalVariables.get(
        "outputSelection", "legacy")

    if not mi or not md:
        raise ValueError("dbMasterInput and dbModelsDictionary must be configured")
    if not pltfolder:
        raise ValueError("pltfolder must be configured")
    Path(directory_path).mkdir(parents=True, exist_ok=True)
    Path(temp_dir).mkdir(parents=True, exist_ok=True)

    started = time()
    prepare_sqlite_indexes(mi, md)
    if simulations is None:
        simulations = keep_simulations_with_weather(
            fetch_data_from_sqlite(mi), mi, "Stics", directory_path
        )
    if not simulations:
        print("No simulation to process.", flush=True)
        return None

    batches = [simulations[index::nthreads] for index in range(nthreads)]
    batches = [batch for batch in batches if batch]
    batch_results = Parallel(n_jobs=nthreads, backend="loky")(
        delayed(process_simulation_batch)(
            batch, mi, md, directory_path, temp_dir, pltfolder, package, dt,
            dailyoutput, q0_strategy, sticsrunner.resolve_executable(),
            albedo_strategy, output_options,
        )
        for batch in batches
    )
    results = [result for batch in batch_results for result in batch]
    # Each result is (summary, daily, profile). Only the summary was being
    # kept, so `--mode successive` produced no daily output and no profile
    # at all: `process_simulation` reads them, labels them by SeasonOrder
    # and by plant, concatenates them -- 962 daily rows and 17 325 profile
    # rows for one three-season rotation -- and they were dropped here.
    # `--mode standard` was unaffected, because the combined chunk runner
    # in `sticsconverter` keeps all three, which is why an intercrop had
    # its daily output and a rotation did not.
    frames, daily_frames, profile_frames = [], [], []
    for result in results:
        if result is None:
            continue
        summary, daily, profile = result
        for frame, collected in (
                (summary, frames), (daily, daily_frames),
                (profile, profile_frames)):
            if frame is not None and not frame.empty:
                collected.append(frame)
    if not frames:
        print("No STICS reports produced.", flush=True)
        return None

    output_configuration = OutputConfiguration.from_files(
        GlobalVariables.get("outputVariablesConfig"),
        GlobalVariables.get("outputSelectionsConfig"),
        GlobalVariables.get("profileVariablesConfig", "selectedTimeOutputs"),
    )
    output_selection = GlobalVariables.get("outputSelection", "legacy")
    raw_summary = pd.concat(frames, ignore_index=True, sort=False)
    canonical_summary = transform_summary_dataframe(
        raw_summary, output_configuration, output_selection, model="sticsv11"
    )
    canonical_summary = enrich_summary(
        raw_summary, canonical_summary,
        pd.concat(daily_frames, ignore_index=True, sort=False) if daily_frames else pd.DataFrame(),
        output_configuration, GlobalVariables.get('selectedTimeOutputs'), 'sticsv11')
    result_path = Path(directory_path) / f"{uuid.uuid4()}_stics_successive.csv"
    canonical_summary.to_csv(result_path, index=False)
    print(f"Results saved to {result_path}", flush=True)

    if dt == 0:
        connection = sqlite3.connect(mi)
        try:
            added_columns = output_configuration.replace_model_summary_rows(
                connection, canonical_summary, "Stics", output_selection
            )
            connection.commit()
        finally:
            connection.close()
        if added_columns:
            print("SummaryOutput columns added: " + ", ".join(added_columns), flush=True)
        print(f"✅ {len(canonical_summary)} rows inserted into SummaryOutput.", flush=True)
        if int(dailyoutput) == 1:
            # The same two writers the standard path uses, so a successive
            # run lands in the same two tables with the same columns.
            save_daily_output(
                pd.concat(daily_frames, ignore_index=True, sort=False)
                if daily_frames else pd.DataFrame(), mi)
            save_profile_output(
                pd.concat(profile_frames, ignore_index=True, sort=False)
                if profile_frames else pd.DataFrame(), mi)
    print(f"STICS successive total time: {time() - started:.2f}s", flush=True)
    return str(result_path)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        raise
