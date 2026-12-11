
"""DSSAT successive simulation converter.

This converter uses DSSAT's native sequence mode (RNMODE = Q).  One
SimUnitList row describes the simulation unit and the CropManagement rows
linked by idMangt describe its ordered season pattern. The pattern is repeated
until the SimUnitList end, then converted into one SQX experiment file and a
versioned DSSBatch file.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from time import time
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import traceback
import uuid

import pandas as pd
from joblib import Parallel, delayed, parallel_backend

from modfilegen import GlobalVariables, text_files
from modfilegen.weather_coverage import (
    keep_rows_in_simulation_period,
    keep_simulations_with_weather,
)
from modfilegen.coordinate_resolver import CoordinateResolver
from modfilegen.parameter_resolver import ParameterResolver
from modfilegen.soil_repository import SoilDataRepository
from modfilegen.output_configuration import OutputConfiguration
from .summary_output import transform_summary_dataframe
from modfilegen.selected_time_outputs import enrich_summary
from . import dssatcultivarconverter, dssatsoilconverter, dssatxconverter
from .applicability import NotApplicable
from . import dssatweatherconverter_v2 as dssatweatherconverter
from . import dssatrunner
from .dssatconverter import export as prepare_sqlite_indexes
from .dssatconverter import (
    DSSAT_DAILY_FILES,
    DSSAT_DAILY_OUTPUT_TABLE,
    align_sqlite_table,
    fetch_data_from_sqlite,
    transform,
    write_file,
)


SEQ_FILE_NAME = "ITSA1301.SQX"
SUMMARY_PREFIX = "Summary_"


def batch_filename_for_version(dssat_version):
    """The DSSBatch file name, from the single table in ``dssatrunner``."""
    return dssatrunner.batch_file(dssat_version)


@dataclass
class RotationInput:
    row: dict
    index: int
    crop: str
    sections: dict[str, list[str]]
    management: dict | None = None


def julian_date(year, day):
    return date(int(year), 1, 1) + timedelta(days=int(day) - 1)


def year_day(value):
    return value.year, value.timetuple().tm_yday


def date_to_yydoy(value):
    return f"{value.year % 100:02d}{value.timetuple().tm_yday:03d}"


def group_start_yydoy(group):
    first_start = row_start_date(group[0])
    return date_to_yydoy(first_start)


def group_end_yydoy(group):
    """The last configured end date of the whole sequence."""
    return date_to_yydoy(max(row_end_date(row) for row in group))


def row_start_date(row):
    return julian_date(row["StartYear"], row["StartDay"])


def row_end_date(row):
    return julian_date(row["EndYear"], row["EndDay"])


def add_years(value, years):
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(month=2, day=28, year=value.year + years)


def dssat_sequence_years(group):
    """Return the minimal NYERS that covers the whole successive sequence.

    DSSAT Q stops after the interval that starts on the first sequence SDATE
    and spans NYERS calendar years.  We therefore choose the smallest NYERS
    whose end boundary still includes the last configured simulation end date.
    """
    first_start = row_start_date(group[0])
    last_end = max(row_end_date(row) for row in group)
    years = 1
    while add_years(first_start, years) - timedelta(days=1) <= last_end:
        years += 1
    return years


def dssat_sequence_end_date(group, nyers=None):
    """Return the inclusive end of DSSAT's NYERS interval."""
    first_start = row_start_date(group[0])
    if nyers is None:
        nyers = dssat_sequence_years(group)
    return add_years(first_start, nyers) - timedelta(days=1)


def sequence_weather_years(group):
    first_year = row_start_date(group[0]).year
    # DSSAT reads weather beyond the last completed Q-sequence cycle while
    # deciding whether another cycle starts.  For a non-January SDATE this
    # crosses into the calendar year after the NYERS boundary year.
    first_start = row_start_date(group[0])
    boundary = add_years(first_start, dssat_sequence_years(group))
    last_year = boundary.year + (boundary.timetuple().tm_yday > 1)
    return list(range(first_year, last_year + 1))


def build_successive_groups(rows):
    """Return one processing group per SimUnitList row.

    Successive seasons now live in CropManagement, not in repeated
    SimUnitList rows.  Keeping groups as one-item lists limits churn in the
    processing pipeline while making the ownership explicit.
    """
    required_columns = {
        "idsim", "StartYear", "StartDay", "EndYear", "EndDay", "idMangt",
        "idPoint", "idsoil", "idIni", "idOption",
    }
    dataframe = pd.DataFrame(rows)
    missing = sorted(required_columns.difference(dataframe.columns))
    if missing:
        raise ValueError(f"Missing columns in SimUnitList: {missing}")
    # Ordered by point, so that the simulations sharing one are handed to the
    # same worker and can share its weather. A point carries as many
    # rotations as the experiment has -- P1-P2-P3 and P1-P4-P5 are two
    # managements of the same point -- and a weather file depends on the
    # point and the year alone, never on the rotation. Without this order
    # the per-worker cache below exists and never hits.
    ordered = dataframe.sort_values(
        ["idPoint", "idsim"], kind="stable"
    ).to_dict(orient="records")
    return [[row] for row in ordered]


def validate_successive_group(group):
    if len(group) != 1:
        raise ValueError("A DSSAT successive group must contain exactly one SimUnitList row")


def group_key(group):
    return str(group[0]["idsim"])


def safe_group_id(group):
    value = group_key(group)
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", value)[:180]


def simulation_path(directory_path, row):
    return os.path.join(
        directory_path,
        str(row["idsim"]),
        str(row["idPoint"]),
        str(row["StartYear"]),
        str(row["idMangt"]),
    )


def x_simulation_path(directory_path, row):
    return os.path.join(directory_path, str(row["idsim"]), str(row["idMangt"]))


def generated_xfile_path(usmdir):
    candidates = sorted(Path(usmdir).glob("ITSA1301.*X"))
    if not candidates:
        raise FileNotFoundError(f"No generated DSSAT X file found in {usmdir}")
    return candidates[0]


def read_generated_xfile(usmdir):
    return generated_xfile_path(usmdir).read_text()


def render_sections(sections):
    return "\n".join(
        line for section_lines in sections.values() for line in section_lines
    ).rstrip() + "\n"


def parse_sections(content):
    sections: dict[str, list[str]] = {}
    current = None
    for line in content.splitlines():
        if line.startswith("*"):
            current = line.split()[0].upper()
            sections[current] = [line]
        elif current is not None:
            sections[current].append(line)
    return sections


def replace_first_int(line, value):
    if not line.strip() or line.lstrip().startswith(("@", "*", "!", "$")):
        return line
    match = re.match(r"^(\s*)([-+]?\d+)", line)
    if not match:
        return line
    # DSSAT sections use fixed-width level fields.  The leading whitespace is
    # part of that field, so a two-digit level must consume it instead of
    # shifting every following column one character to the right.
    width = len(match.group(1)) + len(match.group(2))
    return f"{int(value):>{width}d}{line[match.end():]}"


def replace_section_level(lines, value):
    return [replace_first_int(line, value) for line in lines]


def replace_second_token(line, value):
    """Replace a DSSAT data row's second fixed-width field."""
    if not line.strip() or line.lstrip().startswith(("@", "*", "!", "$")):
        return line
    match = re.match(r"^(\s*\S+\s+)(\S+)(.*)$", line)
    if not match:
        return line
    width = len(match.group(2))
    return f"{match.group(1)}{str(value):>{width}}{match.group(3)}"


def set_section_date(sections, section, value):
    if section in sections:
        sections[section] = [
            replace_second_token(line, value) for line in sections[section]
        ]


def date_from_yydoy(value, reference_year):
    """Parse a DSSAT YYDDD date using the century nearest reference_year."""
    text = str(value).strip()
    if not re.fullmatch(r"\d{5}", text):
        return None
    year_in_century = int(text[:2])
    day = int(text[2:])
    century = (int(reference_year) // 100) * 100
    years = (
        century + year_in_century - 100,
        century + year_in_century,
        century + year_in_century + 100,
    )
    year = min(years, key=lambda candidate: abs(candidate - int(reference_year)))
    if day < 1 or day > (julian_date(year + 1, 1) - julian_date(year, 1)).days:
        return None
    return julian_date(year, day)


def shift_section_dates(sections, section, days, reference_year):
    """Shift absolute YYDDD dates emitted by a legacy DSSAT block writer."""
    if not days or section not in sections:
        return
    shifted = []
    for line in sections[section]:
        match = re.match(r"^(\s*\S+\s+)(\S+)(.*)$", line)
        value = date_from_yydoy(match.group(2), reference_year) if match else None
        # Values such as 00001 can be model sentinels rather than operation
        # dates. Only move dates belonging to the legacy management window.
        if value is None or abs(value.year - int(reference_year)) > 1:
            shifted.append(line)
            continue
        shifted.append(
            replace_second_token(
                line, date_to_yydoy(value + timedelta(days=days))
            )
        )
    sections[section] = shifted


def season_year_offset(management):
    """Return the sowing year offset of one management season.

    ``SeasonYearOffset`` is the current MasterInput column; ``SowingYearOffset``
    is accepted for databases created before the rename.
    """
    for name in ("SeasonYearOffset", "SowingYearOffset"):
        if name in management:
            return int(management[name])
    raise KeyError("SeasonYearOffset")


def season_harvest_date(simunit_row, season_row, management):
    """The harvest date DSSAT is given for one season of a rotation.

    The season's window runs until the day before the next season's first
    operation, which is right for the window but wrong as a harvest: it
    left the crop standing for the whole interval. The fixture's peanut was
    sown on day 150 and harvested 364 days later, and CROPGRO refused it --
    300 flower cohorts, one per day of flowering, on a crop that never
    matured.

    ``DHarvest`` is the declared duration from sowing, so it is used as a
    ceiling: the window end while it is shorter, sowing plus ``DHarvest``
    when the window is longer. DSSAT needs no continuity here, since it
    starts the next run the day after this one ends and simulates bare soil
    until that season's own sowing.

    A ``DHarvest`` of zero, or none at all, declares no duration, and the
    window stands as before.
    """
    window_end = row_end_date(season_row)
    try:
        duration = int(management.get("DHarvest") or 0)
    except (TypeError, ValueError):
        return window_end
    if duration <= 0:
        return window_end
    reference_day, sown = season_reference_day(management)
    reference = julian_date(
        int(simunit_row["StartYear"]) + season_year_offset(management),
        reference_day,
    )
    if not sown:
        # DHarvest is the fallow's harvest day of year, not a duration,
        # so the reference already *is* the end of the season.
        return min(window_end, reference)
    return min(window_end, reference + timedelta(days=duration))


def apply_successive_management_dates(sections, simunit_row, season_row, management):
    """Replace legacy standard-mode dates with successive calendar dates."""
    reference_day, sown = season_reference_day(management)
    reference = julian_date(
        int(simunit_row["StartYear"]) + season_year_offset(management),
        reference_day,
    )
    legacy_reference = julian_date(
        int(season_row["StartYear"]), reference_day
    )
    shift_days = (reference - legacy_reference).days
    for section in (
        "*PLANTING",
        "*IRRIGATION",
        "*FERTILIZERS",
        "*RESIDUES",
        "*TILLAGE",
    ):
        shift_section_dates(
            sections, section, shift_days, legacy_reference.year
        )
    # PDATE is authoritative even when a legacy writer emits an unusual value.
    # A fallow season has no planting to be authoritative about, and its
    # reference is its harvest day, not a sowing.
    if sown:
        set_section_date(sections, "*PLANTING", date_to_yydoy(reference))


def data_lines(lines):
    return [line for line in lines if line.strip() and not line.lstrip().startswith(("@", "*", "!", "$"))]


def section_has_data(sections, section):
    return section in sections and bool(data_lines(sections[section]))


def policy_code_enabled(value):
    """Return whether a management policy identifier selects a policy.

    Policy identifiers are commonly textual foreign keys (for example
    ``MA_IA55``), while legacy databases may use the numeric sentinel 0.
    """
    if value is None:
        return False
    text = str(value).strip()
    return bool(text) and text not in {"0", "0.0"}


def query_one(connection, sql):
    dataframe = pd.read_sql_query(sql, connection)
    if dataframe.empty:
        raise ValueError(f"Query returned no rows: {sql}")
    return dataframe.iloc[0]


def default_value(model_dictionary_connection, table, champ):
    query = (
        "Select IFNULL([defaultValueOtherSource], [Default_Value_Datamill]) As dv "
        f"From Variables Where model = 'dssat' And [Table] = '{table}' And Champ = '{champ}';"
    )
    row = query_one(model_dictionary_connection, query)
    return row["dv"]


def management_flags(id_sim, master_input_connection, management=None):
    query = """
        Select SimUnitList.idsim, SoilTillPolicy.NumTillOperations,
               OrganicFertilizationPolicy.NumOrganicFerti,
               CropManagement.IrrigationPolicyCode, CropManagement.InoFertiPolicyCode
        From OrganicFertilizationPolicy
        Inner Join (SoilTillPolicy Inner Join (CropManagement Inner Join SimUnitList
        On CropManagement.idMangt = SimUnitList.idMangt)
        On SoilTillPolicy.SoilTillPolicyCode = CropManagement.SoilTillPolicyCode)
        On OrganicFertilizationPolicy.OFertiPolicyCode = CropManagement.OFertiPolicyCode
        Where IdSim = ?
    """
    params = [id_sim]
    if management is not None:
        query += " And CropManagement.SeasonOrder = ? And CropManagement.PlantOrder = ?"
        params.extend([
            management.get("TemplateSeasonOrder", management["SeasonOrder"]),
            management["PlantOrder"],
        ])
    dataframe = pd.read_sql_query(query, master_input_connection, params=params)
    if dataframe.empty:
        raise ValueError(
            f"No management policy flags found for simulation {id_sim}, "
            f"season {management['SeasonOrder'] if management else 'unknown'}"
        )
    return dataframe.iloc[0]


def successive_managements(row, master_input_connection):
    """Load the ordered management seasons belonging to one simulation unit."""
    columns = {
        item[1]
        for item in master_input_connection.execute("PRAGMA table_info(CropManagement)")
    }
    offset_column = next(
        (name for name in ("SeasonYearOffset", "SowingYearOffset") if name in columns),
        None,
    )
    required = {"PlantOrder", "SeasonOrder"}
    missing = sorted(required.difference(columns))
    if offset_column is None:
        missing.append("SeasonYearOffset (or legacy SowingYearOffset)")
    if missing:
        raise ValueError(
            "CropManagement is missing DSSAT successive columns: "
            + ", ".join(missing)
        )

    dataframe = pd.read_sql_query(
        """
        SELECT *
        FROM CropManagement
        WHERE idMangt = ?
        ORDER BY SeasonOrder, PlantOrder
        """,
        master_input_connection,
        params=(row["idMangt"],),
    )
    if dataframe.empty:
        raise ValueError(f"No CropManagement rows found for {row['idMangt']!r}")
    if offset_column != "SeasonYearOffset":
        dataframe["SeasonYearOffset"] = dataframe[offset_column]

    duplicated_seasons = dataframe.groupby("SeasonOrder").size()
    duplicated_seasons = duplicated_seasons[duplicated_seasons > 1]
    if not duplicated_seasons.empty:
        seasons = ", ".join(str(value) for value in duplicated_seasons.index)
        raise NotApplicable(
            "DSSAT cannot simulate an association: management "
            f"{row['idMangt']!r} has several plants in season(s) {seasons}. "
            "DSSAT grows one crop at a time; use STICS for intercropping."
        )
    return dataframe.to_dict(orient="records")


def season_reference_day(management):
    """``(day of year, it was sown)`` -- the day a season's dates count from.

    Its sowing, or, for a fallow that declares no planting, the day of
    year its harvest falls on. ``DHarvest`` carries a duration after
    sowing for a sown season and the harvest's **own day of year** for a
    fallow, which is the only reference such a season has; the harvest
    writer of ``dssatxconverter`` reads the same distinction when
    ``sowingdate`` is null.

    Three places here used to do ``int(management["sowingdate"])``
    outright, which raised ``cannot convert float NaN to integer`` on the
    first imported rotation whose fallows have no sowing date at all --
    ``CHWC0012.SQX``, 8 of whose 17 seasons are bare fallow. ``MSKB8901``
    hid it: its fallows do declare a planting level.
    """
    sowing = management.get("sowingdate")
    if sowing is not None and not pd.isna(sowing):
        return int(sowing), True
    harvest = management.get("DHarvest")
    if harvest is None or pd.isna(harvest) or int(harvest) <= 0:
        raise ValueError(
            f"Season {management.get('SeasonOrder')} has neither a sowing"
            " date nor a harvest day to count its dates from; a fallow"
            " needs DHarvest as its own day of year"
        )
    return int(harvest), False


def first_operation_offset(management, master_input_connection=None):
    """Return the earliest sowing-relative operation offset for a season."""
    offsets = [0]
    if master_input_connection is None:
        return 0
    sources = (
        ("SoilTillageOperations", "SoilTillPolicyCode", "SoilTillPolicyCode", "DSTill"),
        ("OrganicFOperations", "OFertiPolicyCode", "OFertiPolicyCode", "Dferti"),
        ("InorganicFOperations", "InoFertiPolicyCode", "InorgFertiPolicyCode", "Dferti"),
        ("IrrigationFOperations", "IrrigationPolicyCode", "IrrigationPolicyCode", "DIrrigation"),
    )
    tables = {
        str(row[0]).lower(): str(row[0])
        for row in master_input_connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    for table, management_policy, operation_policy, date_column in sources:
        actual_table = tables.get(table.lower())
        policy = management.get(management_policy)
        if actual_table is None or not policy_code_enabled(policy):
            continue
        columns = {
            str(row[1]).lower()
            for row in master_input_connection.execute(
                f"PRAGMA table_info([{actual_table}])"
            )
        }
        if operation_policy.lower() not in columns or date_column.lower() not in columns:
            continue
        rows = master_input_connection.execute(
            f"SELECT [{date_column}] FROM [{actual_table}] "
            f"WHERE lower([{operation_policy}])=lower(?)",
            (str(policy),),
        )
        offsets.extend(int(row[0]) for row in rows if row[0] is not None)
    return min(offsets)


def management_first_operation_date(management, simunit_row, connection=None):
    reference_day, sown = season_reference_day(management)
    if not 1 <= reference_day <= 366:
        raise ValueError(
            f"Invalid {'sowingdate' if sown else 'DHarvest'} {reference_day}"
            f" for season {management['SeasonOrder']}; "
            "use SeasonYearOffset for years after the first"
        )
    reference_year = int(simunit_row["StartYear"]) + season_year_offset(management)
    reference = julian_date(reference_year, reference_day)
    return reference + timedelta(
        days=first_operation_offset(management, connection)
    )


def expand_successive_managements(
    simunit_row, managements, master_input_connection=None
):
    """Repeat a management pattern until the current simulation ends."""
    if not managements:
        return []
    orders = [int(management["SeasonOrder"]) for management in managements]
    if orders != list(range(1, len(orders) + 1)):
        raise ValueError(
            f"SeasonOrder must be contiguous from 1; found {orders}"
        )
    offsets = [season_year_offset(management) for management in managements]
    minimum_offset = min(offsets)
    if minimum_offset < 0:
        raise ValueError(
            f"SeasonYearOffset cannot be negative; found {minimum_offset}"
        )
    pattern_years = max(offsets) - minimum_offset + 1
    simulation_end = row_end_date(simunit_row)
    occurrences = []
    cycle_index = 0
    reached_simulation_end = False
    while not reached_simulation_end:
        seasons_added = 0
        for template in managements:
            occurrence = dict(template)
            occurrence["TemplateSeasonOrder"] = int(template["SeasonOrder"])
            occurrence["CycleIndex"] = cycle_index
            occurrence["SeasonOrder"] = len(occurrences) + 1
            occurrence["SeasonYearOffset"] = (
                season_year_offset(template) + cycle_index * pattern_years
            )
            first_operation = management_first_operation_date(
                occurrence, simunit_row, master_input_connection
            )
            if first_operation > simulation_end:
                reached_simulation_end = True
                break
            occurrences.append(occurrence)
            seasons_added += 1
        if seasons_added == 0:
            break
        cycle_index += 1
    return occurrences


def successive_season_rows(
    simunit_row, managements, master_input_connection=None
):
    """Build operation-delimited continuous periods for one simulation unit."""
    if not managements:
        return []
    simulation_start = row_start_date(simunit_row)
    simulation_end = row_end_date(simunit_row)
    first_operations = [
        management_first_operation_date(
            management, simunit_row, master_input_connection
        )
        for management in managements
    ]
    if first_operations[0] < simulation_start:
        raise ValueError(
            f"The first DSSAT operation on {first_operations[0]} precedes "
            f"simulation start {simulation_start}"
        )
    for index in range(1, len(first_operations)):
        if first_operations[index] <= first_operations[index - 1]:
            raise ValueError(
                f"Season {managements[index]['SeasonOrder']} first operation on "
                f"{first_operations[index]} is not after the preceding season "
                f"operation on {first_operations[index - 1]}"
            )

    seasons = []
    for index, (management, first_operation) in enumerate(
        zip(managements, first_operations)
    ):
        season_start = simulation_start if index == 0 else first_operation
        season_end = (
            first_operations[index + 1] - timedelta(days=1)
            if index + 1 < len(first_operations)
            else simulation_end
        )
        if season_start > season_end or season_end > simulation_end:
            raise ValueError(
                f"Season {management['SeasonOrder']} ({season_start} to {season_end}) "
                f"is outside simulation {simunit_row['idsim']} "
                f"({simulation_start} to {simulation_end})"
            )
        row = dict(simunit_row)
        row["StartYear"], row["StartDay"] = year_day(season_start)
        row["EndYear"], row["EndDay"] = year_day(season_end)
        seasons.append(row)
    return seasons


def successive_group_connection(source_connection):
    """Clone MasterInput once and retain a source copy of its managements."""
    connection = sqlite3.connect(":memory:")
    source_connection.backup(connection)
    connection.execute(
        "CREATE TEMP TABLE SuccessiveCropManagement AS SELECT * FROM CropManagement"
    )
    return connection


def configure_season_connection(connection, simunit_row, management):
    """Expose one rotation to legacy writers in a reusable in-memory database."""
    connection.execute("DELETE FROM CropManagement")
    connection.execute(
        """
        INSERT INTO CropManagement
        SELECT * FROM SuccessiveCropManagement
        WHERE idMangt = ? AND SeasonOrder = ? AND PlantOrder = ?
        """,
        (
            management["idMangt"],
            management.get("TemplateSeasonOrder", management["SeasonOrder"]),
            management["PlantOrder"],
        ),
    )
    connection.execute(
        """
        UPDATE SimUnitList
        SET StartYear = ?, StartDay = ?, EndYear = ?, EndDay = ?
        WHERE idsim = ?
        """,
        (
            simunit_row["StartYear"], simunit_row["StartDay"],
            simunit_row["EndYear"], simunit_row["EndDay"], simunit_row["idsim"],
        ),
    )
    # The legacy X-file writer reads DHarvest while building its temporary
    # *HARVEST block. Successive mode replaces HDATE with the computed season
    # end immediately afterwards, so neutralize the legacy input here. This
    # also keeps a NULL DHarvest from failing before that replacement occurs.
    crop_columns = {
        str(row[1]).lower()
        for row in connection.execute("PRAGMA table_info(CropManagement)")
    }
    if "dharvest" in crop_columns:
        connection.execute("UPDATE CropManagement SET DHarvest = 0")
    connection.commit()
    return connection


def season_connection(source_connection, simunit_row, management):
    """Backward-compatible one-season connection constructor."""
    connection = successive_group_connection(source_connection)
    return configure_season_connection(connection, simunit_row, management)


def treatment_line(rotation, model_dictionary_connection, master_input_connection, sections, sm=1):
    row = rotation.row
    fmt = dssatxconverter.v_fmt_treat
    flags = management_flags(row["idsim"], master_input_connection, rotation.management)
    values = {
        "N": 1,
        "R": rotation.index,
        "O": float(default_value(model_dictionary_connection, "dssat_x_treatment", "ROTOPT")),
        "C": float(default_value(model_dictionary_connection, "dssat_x_treatment", "CRPNO")),
        "TNAME": str(row["idsim"])[:25],
        "CU": rotation.index,
        "FL": 1,
        "SA": 1 if section_has_data(sections, "*SOIL") else 0,
        "IC": 1 if rotation.index == 1 else 0,
        # Like every other pointer here, and unlike before: a fallow
        # season declares no planting, so its *PLANTING section carries no
        # data line and the pointer has to be 0.
        "MP": rotation.index if section_has_data(sections, "*PLANTING") else 0,
        "MI": rotation.index
        if policy_code_enabled(flags["IrrigationPolicyCode"])
        and section_has_data(sections, "*IRRIGATION")
        else 0,
        "MF": rotation.index
        if policy_code_enabled(flags["InoFertiPolicyCode"])
        and section_has_data(sections, "*FERTILIZERS")
        else 0,
        "MR": rotation.index if int(flags["NumOrganicFerti"]) != 0 and section_has_data(sections, "*RESIDUES") else 0,
        "MC": 0,
        "MT": rotation.index if int(flags["NumTillOperations"]) != 0 and section_has_data(sections, "*TILLAGE") else 0,
        "ME": 0,
        "MH": rotation.index if section_has_data(sections, "*HARVEST") else 0,
        # Which SIMULATION CONTROLS block governs this crop-season.
        "SM": sm,
    }
    line = ""
    line += fmt["N"].format(values["N"])
    line += fmt["R"].format(values["R"])
    line += fmt["O"].format(values["O"])
    line += fmt["C"].format(values["C"]) + " "
    line += fmt["TNAME"].format(values["TNAME"])
    for key in ("CU", "FL", "SA", "IC", "MP", "MI", "MF", "MR", "MC", "MT", "ME", "MH", "SM"):
        line += fmt[key].format(values[key])
    return line


def split_section_body(lines):
    return lines[1:] if lines else []


def merge_single_level_section(title, rotations, section, level_for_rotation=True, first_only=False):
    selected = [rotation for rotation in rotations if section in rotation.sections]
    if not selected:
        return []
    if first_only:
        selected = selected[:1]

    output = [selected[0].sections[section][0]]
    seen_headers = set()
    for rotation in selected:
        body = split_section_body(rotation.sections[section])
        level = rotation.index if level_for_rotation else 1
        for line in replace_section_level(body, level):
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("@"):
                if stripped not in seen_headers:
                    output.append(line)
                    seen_headers.add(stripped)
                continue
            output.append(line)
    return output


def replace_fixed_width(line, start, end, value):
    return f"{line[:start]}{str(value):>{end - start}}{line[end:]}"


#: Column of the first ``yyddd`` field on an automatic-management line, and
#: of the second where there is one. Both are right-aligned on six.
_FIRST_DATE = (14, 20)
_SECOND_DATE = (20, 26)

#: Which AUTOMATIC MANAGEMENT line each MANAGEMENT switch governs. A switch
#: of "A" means DSSAT really uses that line, so its dates are a management
#: decision and must be left exactly as the season produced them.
_GOVERNED_BY = {"PLANT": "PL", "HARVS": "HA"}


def replace_sim_control_id(line, rotation_index, nyers, sequence_start):
    line = replace_first_int(line, rotation_index)
    if re.match(r"^\s*\d+\s+GE\b", line):
        line = replace_fixed_width(line, 15, 20, int(nyers))
        line = replace_fixed_width(line, 33, 38, sequence_start)
    return line


def automatic_switches(body):
    """The MANAGEMENT switches of one SIMULATION CONTROLS block.

    ``@N MANAGEMENT  PLANT IRRIG FERTI RESID HARVS`` against its data line,
    read by position, since that is how DSSAT reads it.
    """
    header = next(
        (line for line in body if line.lstrip().startswith("@N MANAGEMENT")),
        None,
    )
    values = next(
        (line for line in body if re.match(r"^\s*\d+\s+MA\b", line)), None
    )
    if header is None or values is None:
        return {}
    switches = {}
    for match in re.finditer(r"[A-Z]+", header[11:]):
        end = match.end() + 11
        switches[match.group(0)] = values[end - 1:end].strip()
    return switches


def with_inert_windows(body, sequence_start, sequence_end):
    """The block with its *unused* automatic windows made sequence-wide.

    The AUTOMATIC MANAGEMENT section is written on every level because
    DSSAT's reader needs the structure, not because the season asked for
    it. Each rotation generates its windows from its own dates, so two
    seasons growing the same crop under identical controls differed on
    those dates alone and took a block each, for nothing.

    A window is only rewritten while its switch leaves it unused. Turn
    ``PLANT`` to ``A`` and the planting window becomes a real instruction,
    its per-season values stand, and the blocks differ again -- which is
    then the right answer.
    """
    switches = automatic_switches(body)
    rewritten = []
    for line in body:
        for switch, marker in _GOVERNED_BY.items():
            if not re.match(rf"^\s*\d+\s+{marker}\b", line):
                continue
            if switches.get(switch) == "A":
                break
            if marker == "PL":
                # Only the year moves: the window's opening and closing
                # days are a management choice, and replacing a bound
                # outright opened it on the simulation's start date.
                for span in (_FIRST_DATE, _SECOND_DATE):
                    line = replace_fixed_width(
                        line, *span,
                        in_the_sequence_year(line, span, sequence_start),
                    )
            else:
                line = replace_fixed_width(line, *_SECOND_DATE, sequence_end)
            break
        rewritten.append(line)
    return rewritten


def in_the_sequence_year(line, span, sequence_start):
    """The ``yyddd`` in ``span``, with the sequence's year and its own day."""
    existing = line[span[0]:span[1]].strip()
    if len(existing) != 5 or not existing.isdigit():
        return existing
    return f"{str(sequence_start)[:2]}{existing[2:]}"


def merge_single_level_section(title, rotations, section, level_for_rotation=True, first_only=False):
    selected = [rotation for rotation in rotations if section in rotation.sections]
    if not selected:
        return []
    if first_only:
        selected = selected[:1]

    output = [selected[0].sections[section][0]]
    seen_headers = set()
    for rotation in selected:
        body = split_section_body(rotation.sections[section])
        level = rotation.index if level_for_rotation else 1
        for line in replace_section_level(body, level):
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith("@"):
                if stripped not in seen_headers:
                    output.append(line)
                    seen_headers.add(stripped)
                continue
            output.append(line)
    return output


def replace_fixed_width(line, start, end, value):
    return f"{line[:start]}{str(value):>{end - start}}{line[end:]}"


#: Column of the first ``yyddd`` field on an automatic-management line, and
#: of the second where there is one. Both are right-aligned on six.
_FIRST_DATE = (14, 20)
_SECOND_DATE = (20, 26)


def replace_sim_control_id(
    line, rotation_index, nyers, sequence_start, sequence_end=None
):
    line = replace_first_int(line, rotation_index)
    if re.match(r"^\s*\d+\s+GE\b", line):
        line = replace_fixed_width(line, 15, 20, int(nyers))
        line = replace_fixed_width(line, 33, 38, sequence_start)
    elif sequence_end is None:
        return line
    elif re.match(r"^\s*\d+\s+PL\b", line):
        # The automatic windows belong to the sequence, not to one of its
        # seasons: DSSAT applies them year after year, and UFGA7803.SQX
        # carries the same ones in both of its blocks. Each rotation
        # generates them from its own season, which made two seasons
        # growing the same crop under the same controls differ on dates
        # alone -- and so take a block each, for nothing.
        #
        # Only the year moves. The window's opening and closing days are a
        # management choice: replacing a bound outright would silently open
        # the window on the simulation's start date instead.
        for span in (_FIRST_DATE, _SECOND_DATE):
            line = replace_fixed_width(
                line, *span, in_the_sequence_year(line, span, sequence_start)
            )
    elif re.match(r"^\s*\d+\s+HA\b", line):
        line = replace_fixed_width(line, *_SECOND_DATE, sequence_end)
    return line


def in_the_sequence_year(line, span, sequence_start):
    """The ``yyddd`` in ``span``, with the sequence's year and its own day."""
    existing = line[span[0]:span[1]].strip()
    if len(existing) != 5 or not existing.isdigit():
        return existing
    return f"{str(sequence_start)[:2]}{existing[2:]}"


def simulation_control_blocks(rotations, nyers, sequence_start, sequence_end):
    """One block per distinct set of controls, and each rotation's number.

    DSSAT numbers a whole ``SIMULATION CONTROLS`` block at once: GENERAL,
    OPTIONS, METHODS, MANAGEMENT, OUTPUTS and AUTOMATIC MANAGEMENT all carry
    the same number, and a treatment's ``SM`` column points at it. So two
    crop-seasons needing one different value -- MEPHO is ``R`` for a CERES
    maize and ``C`` or ``L`` for a CROPGRO peanut -- need two blocks.

    DSSAT's own UFGA7803.SQX does exactly this: four treatments, two blocks,
    soybean and dry bean sharing the first and both fallows the second. So
    blocks are shared by whatever matches, which is why these are grouped
    rather than emitted one per rotation.

    Blocks are compared as they will be *written*, not as they were
    generated: emission rewrites the block number, and NYERS and SDATE on
    the GENERAL line, so every rotation carries its own start date in the
    source and all three differed on a field about to be overwritten. The
    first attempt at this grouped nothing for exactly that reason.
    """
    blocks = []
    numbers = {}
    for rotation in rotations:
        section = rotation.sections.get("*SIMULATION")
        if not section:
            raise ValueError(
                f"Missing *SIMULATION CONTROLS for {rotation.row['idsim']}"
            )
        body = with_inert_windows(
            [line for line in split_section_body(section) if line.strip()],
            sequence_start,
            sequence_end,
        )
        signature = tuple(
            replace_sim_control_id(line, 0, nyers, sequence_start)
            for line in body
        )
        for number, (known, _) in enumerate(blocks, start=1):
            if known == signature:
                numbers[rotation.index] = number
                break
        else:
            blocks.append((signature, body))
            numbers[rotation.index] = len(blocks)
    return [body for _, body in blocks], numbers


def merge_simulation_controls(rotations, nyers, sequence_start, sequence_end):
    blocks, _ = simulation_control_blocks(
        rotations, nyers, sequence_start, sequence_end
    )
    output = ["*SIMULATION CONTROLS"]
    for number, body in enumerate(blocks, start=1):
        for line in body:
            output.append(
                replace_sim_control_id(line, number, nyers, sequence_start)
            )
        output.append("")
    return output


def build_sequence_file(
    rotations, model_dictionary_connection, master_input_connection, nyers,
    sequence_start, sequence_end,
):
    first_sections = rotations[0].sections
    lines = [f"*EXP.DETAILS: {safe_group_id([rotations[0].row])} DSSAT SEQUENCE", ""]

    if "*GENERAL" in first_sections:
        lines.extend(first_sections["*GENERAL"])
        lines.append("")

    lines.append("*TREATMENTS                        -------------FACTOR LEVELS------------")
    lines.append("@N R O C TNAME.................... CU FL SA IC MP MI MF MR MC MT ME MH SM")
    # Grouped before the treatments are written: SM has to name the block
    # this crop-season's controls ended up in.
    _, sm_numbers = simulation_control_blocks(
        rotations, nyers, sequence_start, sequence_end
    )
    for rotation in rotations:
        lines.append(treatment_line(
            rotation, model_dictionary_connection, master_input_connection,
            rotation.sections, sm_numbers[rotation.index],
        ))
    lines.append("")

    for section in ("*CULTIVARS",):
        lines.extend(merge_single_level_section(section, rotations, section, level_for_rotation=True))
        lines.append("")

    for section in ("*FIELDS", "*SOIL", "*INITIAL"):
        if section in first_sections:
            lines.extend(merge_single_level_section(section, rotations, section, level_for_rotation=False, first_only=True))
            lines.append("")

    for section in (
        "*PLANTING",
        "*IRRIGATION",
        "*FERTILIZERS",
        "*RESIDUES",
        "*TILLAGE",
        "*HARVEST",
    ):
        merged = merge_single_level_section(section, rotations, section, level_for_rotation=True)
        if merged:
            lines.extend(merged)
            lines.append("")

    lines.extend(
        merge_simulation_controls(rotations, nyers, sequence_start, sequence_end)
    )
    return "\n".join(lines).rstrip() + "\n"


def batch_line(file_name, rotation_index):
    return f"{file_name.ljust(92)}{1:7d}{1:7d}{rotation_index:7d}{1:7d}{0:7d}"


def build_batch_file(rotations):
    lines = [
        "",
        "$BATCH(EXPERIMENT)",
        "@FILEX                                                                                        TRTNO     RP     SQ     OP     CO",
    ]
    lines.extend(batch_line(SEQ_FILE_NAME, rotation.index) for rotation in rotations)
    return "\n".join(lines) + "\n"


def remove_rotation_workdirs(sequence_dir, rotations):
    """Remove per-rotation work directories after the SQX has been assembled."""
    for rotation in rotations:
        rotation_dir = Path(sequence_dir, f"_rotation_{rotation.index}")
        shutil.rmtree(rotation_dir, ignore_errors=True)


def generate_rotation_input(
    row,
    management,
    index,
    context,
    sequence_dir,
    season_row=None,
    season_database=None,
):
    single_dir = os.path.join(sequence_dir, f"_rotation_{index}")
    Path(single_dir).mkdir(parents=True, exist_ok=True)
    if season_row is None:
        season_row = successive_season_rows(
            row, [management], context["master_input_connection"]
        )[0]
    connection = configure_season_connection(
        season_database, season_row, management
    )
    crop = dssatcultivarconverter.DssatCultivarConverter().export(
        simulation_path(context["directory_path"], season_row),
        connection,
        context["pltfolder"],
        sequence_dir,
        context["dssat_version"],
    )

    write_soil_file(context, season_row, sequence_dir)

    dssatxconverter.DssatXConverter().export(
        x_simulation_path(context["directory_path"], season_row),
        context["model_dictionary_connection"],
        connection,
        single_dir,
        crop,
        context["dailyoutput"],
        context["dssat_version"],
        context["parameter_resolver"],
        # The season is what distinguishes one crop of a rotation from the
        # next, and so which overrides apply. It comes from the management,
        # not from season_row: that one is a copy of the SimUnitList row and
        # carries no SeasonOrder at all.
        management.get("SeasonOrder", 1),
        management.get("PlantOrder", 1),
    )

    sections = parse_sections(read_generated_xfile(single_dir))
    apply_successive_management_dates(sections, row, season_row, management)
    set_section_date(
        sections, "*HARVEST",
        date_to_yydoy(season_harvest_date(row, season_row, management)),
    )
    generated_xfile_path(single_dir).write_text(render_sections(sections))
    return RotationInput(
        row=season_row,
        index=index,
        crop=crop,
        sections=sections,
        management=management,
    )


def generate_successive_rotations(group, context, sequence_dir):
    row = group[0]
    management_templates = successive_managements(
        row, context["master_input_connection"]
    )
    managements = expand_successive_managements(
        row, management_templates, context["master_input_connection"]
    )
    season_database = successive_group_connection(
        context["master_input_connection"]
    )
    try:
        rotations = []
        season_rows = successive_season_rows(
            row, managements, context["master_input_connection"]
        )
        for index, (management, season_row) in enumerate(
            zip(managements, season_rows)
        ):
            rotation = generate_rotation_input(
                row,
                management,
                index + 1,
                context,
                sequence_dir,
                season_row=season_row,
                season_database=season_database,
            )
            rotations.append(rotation)
        return rotations
    finally:
        season_database.close()


def create_context(
    mi, md, directory_path, pltfolder, dt, dailyoutput, dssat_version="v47",
    dssat_executable=None, albedo_strategy="measured",
):
    return {
        "directory_path": directory_path,
        "pltfolder": pltfolder,
        "dt": dt,
        "dailyoutput": dailyoutput,
        "dssat_version": dssat_version,
        "albedo_strategy": albedo_strategy,
        # Resolved in main(): GlobalVariables does not cross into a loky
        # worker, so a worker that looked it up itself would always get the
        # default.
        "dssat_executable": dssat_executable,
        "master_input_connection": sqlite3.connect(mi),
        "model_dictionary_connection": sqlite3.connect(md),
    }


def prefetch_soil_services(context, rows, coordinate_resolver):
    """Read soils, their DSSAT parameters and coordinates once for ``rows``."""
    soil_ids = {row["idsoil"] for row in rows}
    connection = context["master_input_connection"]
    context["soil_repository"] = SoilDataRepository(
        connection, albedo_strategy=context.get("albedo_strategy", "measured"))
    context["soil_repository"].prefetch(soil_ids)
    context["parameter_resolver"] = ParameterResolver(
        context["model_dictionary_connection"], connection
    )
    context["parameter_resolver"].prefetch(
        "dssat", dssatsoilconverter.PARAMETER_TABLES, soil_ids
    )
    # Per-crop-season overrides of the simulation controls. Prefetched here,
    # with the soils, because a worker re-imports the package and would see
    # only the model defaults.
    context["parameter_resolver"].prefetch_management(
        "dssat",
        dssatxconverter.OVERRIDABLE_TABLES,
        {row["idMangt"] for row in rows},
    )
    # The weather station parameters of each point, so a
    # PointParameterOverrides row reaches the .WTH header. Prefetched here
    # with the rest: a worker re-imports the package and sees only the
    # dictionary defaults.
    context["parameter_resolver"].prefetch_point(
        "dssat",
        [dssatweatherconverter.WEATHER_SITE_TABLE],
        {row["idPoint"] for row in rows},
    )
    # Per-irrigation and per-idIni overrides, from the same parent process.
    # Skipped at no cost when their tables are empty, which is the usual
    # case, so the parallel path pays two trivial queries per group.
    dssatxconverter.prefetch_operation_levels(
        context["parameter_resolver"],
        connection,
        {row["idMangt"] for row in rows},
    )
    coordinate_resolver.prefetch({row["idPoint"] for row in rows})
    context["coordinate_resolver"] = coordinate_resolver
    context["soil_files"] = {}


def write_soil_file(context, row, usmdir):
    """Write XX.SOL for ``row``; the content is built once per soil, point and site."""
    key = (
        str(row["idsoil"]).strip().casefold(),
        str(row["idPoint"]).strip().casefold(),
        str(row["idMangt"])[:4],
    )
    if key not in context["soil_files"]:
        context["soil_files"][key] = dssatsoilconverter.DssatSoilConverter().export(
            context["parameter_resolver"],
            context["soil_repository"],
            usmdir,
            row["idsoil"],
            row["idMangt"],
            context["coordinate_resolver"].resolve(row["idPoint"]),
        )
    else:
        dssatsoilconverter.DssatSoilConverter().write_file(
            usmdir, "XX.SOL", context["soil_files"][key]
        )


def close_context(context):
    context["master_input_connection"].close()
    context["model_dictionary_connection"].close()


def raise_on_dssat_error(usmdir, args):
    error_file = Path(usmdir, "ERROR.OUT")
    if not error_file.exists():
        return
    content = error_file.read_text(errors="ignore")
    if re.search(r"Error key:|Unknown ERROR|Invalid format", content, re.IGNORECASE):
        sys.stderr.write(content)
        raise subprocess.CalledProcessError(99, args)


def run_dssat_q(usmdir, output_dir, summary_id, dssat_version="v47", executable=None):
    """Sequence mode: the whole rotation chains inside one DSSAT run."""
    result = dssatrunner.run_sequence(
        usmdir, output_dir, summary_id, dssat_version, executable=executable
    )
    raise_on_dssat_error(usmdir, result.args)
    return result


def run_dssat_b(usmdir, output_dir, dt, dssat_version="v47", executable=None):
    """Batch mode for a group of a single simulation.

    ``summary_id`` is left to its default, the USM directory name, which is
    what ``basename "$USM_DIR"`` gave the shell script; process_single_row
    then reads Summary_<group_id>.OUT.
    """
    result = dssatrunner.run_batch(
        usmdir,
        output_dir,
        dt,
        dailyoutput=0,
        dssat_version=dssat_version,
        executable=executable,
        check=True,
        stderr=sys.stderr,
    )
    raise_on_dssat_error(usmdir, result.args)
    return result


#: Weather already generated in this worker, as ``{year: file content}``
#: for one point. A file's content depends on the point and the year alone,
#: so every rotation of a point writes the same bytes under its own name.
#:
#: Module level on purpose: a loky worker keeps its process across tasks, so
#: this survives from one group to the next, while nothing crosses between
#: workers -- which is why the groups are ordered by point. Only one point is
#: held, and changing point drops it, so the cache cannot grow with the
#: database.
_WEATHER_BY_YEAR = {}
_WEATHER_POINT = None


def cached_weather(point, years):
    """The cached content for ``years``, or None if any year is missing."""
    if _WEATHER_POINT != point:
        return None
    if any(year not in _WEATHER_BY_YEAR for year in years):
        return None
    return {year: _WEATHER_BY_YEAR[year] for year in years}


def remember_weather(point, years, generated):
    """Keep what was just generated, dropping another point's."""
    global _WEATHER_POINT
    if _WEATHER_POINT != point:
        _WEATHER_BY_YEAR.clear()
        _WEATHER_POINT = point
    for name, content in generated.items():
        # The name is "<station><yy>01.WTH"; match its yy back to the year
        # asked for, which is unambiguous inside one sequence.
        matched = [year for year in years if str(year)[2:4] == name[4:6]]
        if len(matched) == 1:
            _WEATHER_BY_YEAR[matched[0]] = content


def export_grouped_weather(group, context, sequence_dir):
    row = group[0]
    years = sequence_weather_years(group)
    point = str(row["idPoint"])
    station = str(row["idMangt"])[:4].upper()

    reused = cached_weather(point, years)
    if reused is not None:
        # Same point, same years: the same bytes under this rotation's name.
        for year, content in reused.items():
            write_file(
                sequence_dir, f"{station}{str(year)[2:4]}01.WTH", content
            )
        return

    generated = dssatweatherconverter.DssatweatherConverter().export_years(
        simulation_path(context["directory_path"], row),
        context["model_dictionary_connection"],
        context["master_input_connection"],
        sequence_dir,
        years=years,
        parameter_resolver=context["parameter_resolver"],
    )
    remember_weather(point, years, generated)
    if len(generated) != len(years):
        raise RuntimeError(
            f"Expected {len(years)} DSSAT weather files for years {years}, "
            f"but generated {sorted(generated)}"
        )


def sown_after_the_simulation(record, row):
    """Whether this run was sown past the end of its declared simulation.

    ``PDAT`` is the planting date DSSAT reports, as ``YYYYDDD``. A row with
    no declared end, or a summary with no ``PDAT``, cannot be judged and is
    kept: refusing what cannot be measured would lose real seasons.
    """
    try:
        planting = int(float(record.get("PDAT", 0)))
        end_year = int(row["EndYear"])
        end_day = int(row["EndDay"])
    except (KeyError, TypeError, ValueError):
        return False
    if planting <= 0:
        return False
    return planting > end_year * 1000 + end_day


def transform_sequence(summary_path, rotations, coordinates=None):
    with open(summary_path, "r", **text_files.READ_ENGINE) as handle:
        lines = handle.readlines()
    if len(lines) < 5:
        return pd.DataFrame()

    variable_ids = str.split(lines[3][1:])[13:]
    records = []
    summary_lines = []
    for line in lines[4:]:
        parts = str.split(line)
        if len(parts) >= 13 + len(variable_ids):
            summary_lines.append((line, parts))

    rotation_by_sequence = {rotation.index: rotation for rotation in rotations}
    seen_rotation_indexes = set()
    repeated_single_rotation = len(rotations) == 1

    for index, (line, parts) in enumerate(summary_lines):
        if repeated_single_rotation:
            rotation_index = 1
            rotation = rotations[0]
        else:
            try:
                rotation_index = int(float(parts[2]))
            except (ValueError, IndexError):
                rotation_index = index + 1
            rotation = rotation_by_sequence.get(rotation_index)
            if rotation is None or rotation_index in seen_rotation_indexes:
                continue
            seen_rotation_indexes.add(rotation_index)
        row = rotation.row
        values = list(map(float, parts[13:13 + len(variable_ids)]))
        record = {variable_ids[i]: values[i] for i in range(len(variable_ids))}
        record["Model"] = "Dssat"
        record["Idsim"] = row["idsim"]
        record["Texte"] = ""
        record["SeasonOrder"] = (
            index + 1
            if repeated_single_rotation
            else int(rotation.management["SeasonOrder"])
        )
        if sown_after_the_simulation(record, row):
            # DSSAT cycles the treatment list until its NYERS interval runs
            # out, and NYERS is a whole number of years counted from the
            # start day, so slack after the last declared harvest cannot be
            # avoided -- 133 days on the fixture's rotation. A cycle that
            # sows beyond the simulation's own end was not asked for. One
            # that sows inside it was: a single-season management is meant
            # to repeat over the period.
            continue
        sdat = int(record.get("SDAT", 0))
        record["time"] = sdat // 1000 if sdat > 0 else None
        record["lat"] = coordinates.latitude if coordinates else None
        record["lon"] = coordinates.longitude if coordinates else None
        records.append(record)

    dataframe = pd.DataFrame(records)
    if dataframe.empty:
        return dataframe
    first = ["Model", "Idsim", "Texte"]
    rest = [column for column in dataframe.columns if column not in first]
    return dataframe[first + rest]


def read_sequence_daily(sequence_dir, idsim, simulation=None):
    output_files = {
        source: os.path.join(sequence_dir, filename)
        for source, filename in DSSAT_DAILY_FILES.items()
        if os.path.exists(os.path.join(sequence_dir, filename))
    }
    if not output_files:
        return pd.DataFrame()

    daily = None
    for source, file_path in output_files.items():
        module_data = read_sequence_daily_file(file_path, source)
        daily = (
            module_data
            if daily is None
            else daily.merge(module_data, on=["YEAR", "DOY"], how="outer")
        )
    daily = daily.sort_values(["YEAR", "DOY"]).reset_index(drop=True)
    if simulation is not None:
        daily = keep_rows_in_simulation_period(daily, simulation)
    daily.insert(0, "Idsim", str(idsim))
    daily.insert(0, "Model", "Dssat")
    return daily


def read_sequence_daily_file(file_path, source):
    """Read a sequence output whose columns may change between crops."""
    with open(file_path, "r", **text_files.READ_ENGINE) as output_stream:
        lines = output_stream.readlines()

    columns = None
    records = []
    for line in lines:
        stripped = line.strip()
        if line.lstrip().startswith("@YEAR"):
            columns = line.lstrip()[1:].split()
            continue
        if columns is None or not stripped or stripped.startswith(("*", "@", "!")):
            continue
        values = stripped.split()
        if len(values) != len(columns):
            continue
        records.append(dict(zip(columns, values)))

    if columns is None:
        raise ValueError(f"No @YEAR header found in {file_path}")
    data = pd.DataFrame.from_records(records)
    if data.empty:
        return pd.DataFrame(columns=["YEAR", "DOY"])
    for column in data.columns:
        data[column] = pd.to_numeric(data[column], errors="coerce")
    data = data.dropna(subset=["YEAR", "DOY"])
    data["YEAR"] = data["YEAR"].astype(int)
    data["DOY"] = data["DOY"].astype(int)
    data = data.replace(-99, float("nan"))
    return data.rename(
        columns={
            column: f"{source}_{column}"
            for column in data.columns
            if column not in ("YEAR", "DOY")
        }
    )


def save_successive_outputs(mi, summary, daily_frames, save_summary, save_daily):
    with sqlite3.connect(mi) as connection:
        if save_summary:
            output_configuration = OutputConfiguration.from_files(
                GlobalVariables.get("outputVariablesConfig"),
                GlobalVariables.get("outputSelectionsConfig"),
                GlobalVariables.get("profileVariablesConfig"),
            )
            added_columns = output_configuration.replace_model_summary_rows(
                connection,
                summary,
                "Dssat",
                GlobalVariables.get("outputSelection", "legacy"),
            )
            if added_columns:
                print(
                    "SummaryOutput columns added: " + ", ".join(added_columns),
                    flush=True,
                )
            print(f"{len(summary)} rows inserted into SummaryOutput.", flush=True)

        if save_daily:
            daily = pd.concat(daily_frames, ignore_index=True)
            table_exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (DSSAT_DAILY_OUTPUT_TABLE,),
            ).fetchone()
            if table_exists:
                connection.execute(
                    f'DELETE FROM "{DSSAT_DAILY_OUTPUT_TABLE}" WHERE Model = ?',
                    ("Dssat",),
                )
                daily = align_sqlite_table(connection, DSSAT_DAILY_OUTPUT_TABLE, daily)
                daily.to_sql(
                    DSSAT_DAILY_OUTPUT_TABLE, connection, if_exists="append", index=False
                )
            else:
                daily.to_sql(
                    DSSAT_DAILY_OUTPUT_TABLE, connection, if_exists="replace", index=False
                )
            connection.execute(
                f'CREATE INDEX IF NOT EXISTS "idx_{DSSAT_DAILY_OUTPUT_TABLE}_idsim_date" '
                f'ON "{DSSAT_DAILY_OUTPUT_TABLE}" ("Idsim", "YEAR", "DOY")'
            )
            print(
                f"{len(daily)} rows inserted into {DSSAT_DAILY_OUTPUT_TABLE}.",
                flush=True,
            )


def process_single_row(row, context, directory_path, sequence_dir):
    crop = dssatcultivarconverter.DssatCultivarConverter().export(
        simulation_path(directory_path, row),
        context["master_input_connection"],
        context["pltfolder"],
        sequence_dir,
        context["dssat_version"],
    )
    dssatweatherconverter.DssatweatherConverter().export(
        simulation_path(directory_path, row),
        context["model_dictionary_connection"],
        context["master_input_connection"],
        sequence_dir,
    )
    write_soil_file(context, row, sequence_dir)
    dssatxconverter.DssatXConverter().export(
        x_simulation_path(directory_path, row),
        context["model_dictionary_connection"],
        context["master_input_connection"],
        sequence_dir,
        crop,
        context["dailyoutput"],
        context["dssat_version"],
        context["parameter_resolver"],
    )
    run_dssat_b(
        sequence_dir, directory_path, context["dt"], context["dssat_version"],
        executable=context["dssat_executable"],
    )
    summary = os.path.join(directory_path, f"Summary_{row['idsim']}.OUT")
    if not os.path.exists(summary):
        print(f"Summary file {summary} not found.", flush=True)
        return pd.DataFrame()
    dataframe = transform(summary, context["dt"])
    if context["dt"] == 1:
        os.remove(summary)
    return dataframe


def process_successive_group(
    group, mi, md, directory_path, temp_dir, pltfolder, dt, dailyoutput,
    dssat_version="v47", dssat_executable=None, albedo_strategy="measured",
):
    validate_successive_group(group)
    group_id = safe_group_id(group)
    sequence_dir = os.path.join(temp_dir, group_id)
    shutil.rmtree(sequence_dir, ignore_errors=True)
    Path(sequence_dir).mkdir(parents=True, exist_ok=True)
    print(f"Processing DSSAT successive group {group_key(group)} with {len(group)} simulation(s)", flush=True)

    context = create_context(
        mi, md, directory_path, pltfolder, dt, dailyoutput, dssat_version,
        dssat_executable, albedo_strategy,
    )
    try:
        coordinate_resolver = CoordinateResolver(context["master_input_connection"])
        prefetch_soil_services(context, group, coordinate_resolver)
        managements = successive_managements(
            group[0], context["master_input_connection"]
        )
        export_grouped_weather(group, context, sequence_dir)
        nyers = dssat_sequence_years(group)
        rotations = generate_successive_rotations(group, context, sequence_dir)
        sequence_start = group_start_yydoy(group)
        sequence_end = group_end_yydoy(group)
        Path(sequence_dir, SEQ_FILE_NAME).write_text(
            build_sequence_file(
                rotations,
                context["model_dictionary_connection"],
                context["master_input_connection"],
                nyers,
                sequence_start,
                sequence_end,
            )
        )
        Path(sequence_dir, batch_filename_for_version(dssat_version)).write_text(
            build_batch_file(rotations)
        )
        #remove_rotation_workdirs(sequence_dir, rotations)

        run_dssat_q(
            sequence_dir, directory_path, group_id, dssat_version,
            executable=context["dssat_executable"],
        )
        summary = os.path.join(directory_path, f"{SUMMARY_PREFIX}{group_id}.OUT")
        if not os.path.exists(summary):
            print(f"Summary file {summary} not found.", flush=True)
            return pd.DataFrame(), pd.DataFrame()
        coordinates = coordinate_resolver.resolve(group[0]["idPoint"])
        dataframe = transform_sequence(summary, rotations, coordinates)
        daily = (
            read_sequence_daily(sequence_dir, group[0]["idsim"], group[0])
            if dailyoutput == 1
            else pd.DataFrame()
        )
        if dt == 1:
            os.remove(summary)
        return dataframe, daily
    except NotApplicable as reason:
        # Outside DSSAT's domain, not a defect. Raising left the Parallel
        # call dead on the first association, so a database holding one
        # intercrop produced nothing at all -- not even the rotations DSSAT
        # runs perfectly well. Declining this group lets the others through.
        print(f"Skipping {group_key(group)}: {reason}", flush=True)
        return pd.DataFrame(), pd.DataFrame()
    except subprocess.CalledProcessError as error:
        print(f"DSSAT failed with return code {error.returncode} for group {group_key(group)}", flush=True)
        traceback.print_exc()
        raise
    except Exception:
        print(f"Error during DSSAT successive group {group_key(group)}", flush=True)
        traceback.print_exc()
        raise
    finally:
        close_context(context)
        if dt == 1:
            shutil.rmtree(sequence_dir, ignore_errors=True)


def main():
    mi = GlobalVariables.get("dbMasterInput")
    md = GlobalVariables.get("dbModelsDictionary")
    directory_path = GlobalVariables.get("directorypath", os.getcwd())
    pltfolder = GlobalVariables.get("pltfolder")
    nthreads = max(1, int(GlobalVariables.get("nthreads", 4)))
    dt = int(GlobalVariables.get("dt", 0))
    dailyoutput = int(GlobalVariables.get("dailyoutput", 0))
    dssat_version = GlobalVariables.get("dssat_version", "v47")
    batch_filename_for_version(dssat_version)
    dssat_executable = dssatrunner.resolve_executable(dssat_version)
    albedo_strategy = GlobalVariables.get("albedoStrategy", "measured")
    temp_dir = GlobalVariables.get("tempDir") or os.path.join(directory_path, "temp_dssat_successive")

    if not mi or not md:
        raise ValueError("dbMasterInput and dbModelsDictionary must be set in GlobalVariables")
    if not pltfolder:
        raise ValueError("pltfolder must be set in GlobalVariables")

    os.makedirs(directory_path, exist_ok=True)
    os.makedirs(temp_dir, exist_ok=True)

    start = time()
    prepare_sqlite_indexes(mi, md)
    rows = keep_simulations_with_weather(
        fetch_data_from_sqlite(mi), mi, "Dssat", directory_path
    )
    groups = build_successive_groups(rows)

    print(f"Total simulations to process: {len(rows)}", flush=True)
    print(f"DSSAT successive groups: {len(groups)}", flush=True)
    print(f"Parallel workers: {nthreads}", flush=True)

    result_path = os.path.join(directory_path, f"{uuid.uuid4()}_dssat_successive.csv")
    groups_written = 0

    try:
        with parallel_backend("loky", n_jobs=nthreads):
            results = Parallel()(
                delayed(process_successive_group)(
                    group,
                    mi,
                    md,
                    directory_path,
                    temp_dir,
                    pltfolder,
                    dt,
                    dailyoutput,
                    dssat_version,
                    dssat_executable,
                    albedo_strategy,
                )
                for group in groups
            )

        summary_frames = []
        daily_frames = []
        for dataframe, daily in results:
            if dataframe.empty:
                continue
            summary_frames.append(dataframe)
            if not daily.empty:
                daily_frames.append(daily)
            groups_written += 1

        if groups_written == 0:
            print("No data to process.", flush=True)
            return None

        raw_summary = pd.concat(summary_frames, ignore_index=True)
        output_configuration = OutputConfiguration.from_files(
            GlobalVariables.get("outputVariablesConfig"),
            GlobalVariables.get("outputSelectionsConfig"),
            GlobalVariables.get("profileVariablesConfig"),
        )
        output_selection = GlobalVariables.get("outputSelection", "legacy")
        canonical_summary = transform_summary_dataframe(
            raw_summary,
            output_configuration,
            output_selection,
            mode="successive",
        )
        canonical_summary = enrich_summary(
            raw_summary, canonical_summary,
            pd.concat(daily_frames, ignore_index=True, sort=False) if daily_frames else pd.DataFrame(),
            output_configuration, GlobalVariables.get('selectedTimeOutputs'), 'dssat')
        canonical_summary.to_csv(result_path, index=False)

        save_summary = dt == 0 and not canonical_summary.empty
        save_daily = dailyoutput == 1 and bool(daily_frames)
        if save_summary or save_daily:
            save_successive_outputs(
                mi, canonical_summary, daily_frames, save_summary, save_daily
            )
        elif dailyoutput == 1:
            print("Warning: no DSSAT successive daily results were imported.", flush=True)

        print(f"Results saved to {result_path}", flush=True)
        print(f"DSSAT successive total time, {time() - start}", flush=True)
        return result_path
    except Exception:
        print("DSSAT successive export not completed successfully!", flush=True)
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
