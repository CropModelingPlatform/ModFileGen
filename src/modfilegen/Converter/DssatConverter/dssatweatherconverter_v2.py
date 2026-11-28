from modfilegen.converter import Converter
from sqlite3 import Connection
import os
import pandas as pd
import traceback
from modfilegen.paths import path_parts


def is_leap_year(year):
    year = int(year)
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def coordinate_value(coordinate_row, name, default):
    """Return ``Coordinates.<name>`` when present and filled, else ``default``.

    Column names are matched without case. NULL, NaN and empty values fall
    back to the ModelsDictionary default.
    """
    for key, value in coordinate_row.items():
        if str(key).lower() != name.lower():
            continue
        if value is None or (isinstance(value, str) and not value.strip()):
            return default
        if pd.isna(value):
            return default
        return value
    return default


def format_dssat_weather_date(year, doy):
    """Format a DSSAT weather date as YYDDD."""
    year = int(year)
    doy = int(doy)
    maximum_doy = 366 if is_leap_year(year) else 365
    if not 1 <= doy <= maximum_doy:
        raise ValueError(f"Invalid day of year {doy} for {year}")
    return f"{year % 100:02d}{doy:03d}"


def rollover_weather_rows(rows, weather_year):
    copied_rows = []
    target_year = int(weather_year)
    for row in rows:
        doy = int(row["DOY"])
        if doy == 366 and not is_leap_year(target_year):
            continue
        copied_row = dict(row)
        copied_row["year"] = target_year
        copied_rows.append(copied_row)
    return copied_rows


#: The ModelsDictionary table holding the weather station parameters, and
#: so the ``TargetTable`` a PointParameterOverrides row names.
WEATHER_SITE_TABLE = "dssat_weather_site"


def site_parameter(parameter_resolver, point_id, name, value):
    """``value``, unless a point override applies to this station.

    STICS has honoured point overrides at its station writer since the
    beginning; DSSAT did not, so the same database described two different
    stations to the two models.
    """
    if parameter_resolver is None:
        return value
    if not parameter_resolver.has_point_override(
        "dssat", WEATHER_SITE_TABLE, name, point_id
    ):
        return value
    resolved = parameter_resolver.resolve_point(
        "dssat", WEATHER_SITE_TABLE, point_id
    )
    return resolved[name.casefold()]


def measured(row, name):
    """``row[name]`` when it is a real value, else ``None``.

    The guards here used to be ``row[name] is not None``, which a NaN
    passes. A column that some days fill and others leave empty comes back
    from pandas as a float column whose empty cells are NaN -- not None --
    so every other day was written as the six characters ``   nan``. The
    DSSAT reader takes that field by position and would read it as a
    number.

    It cost nothing until ``dewp``, ``par`` and ``evap`` existed, because
    an all-NULL column stays an object column and keeps its ``None``. It
    was already reachable through ``rhum`` and ``wind``, which a partially
    measured series fills the same way.

    A truthiness test had the same shape of defect the other way round:
    ``row['dewp']`` treats a dew point of 0.0 degC as not measured.
    """
    if name not in row:
        return None
    value = row[name]
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


def optional(value, specification, factor=None):
    """``value`` formatted, or six spaces when it was not measured."""
    if value is None:
        return ' ' * 6
    number = float(value)
    if factor is not None:
        number *= factor
    return format(number, specification)


def parse_weather_directory(directory_path):
    parts = path_parts(directory_path)
    site = parts[-3]
    year = int(parts[-2])
    management = parts[-1][:4].upper()
    return site, year, management


def weather_rows_for_year(site, weather_year, master_input_connection, previous_rows=None):
    fetch_all_query = (
        "select * from RaClimateD where idPoint='"
        + site
        + "' and year='"
        + str(weather_year)
        + "' ORDER BY w_date ;"
    )
    dataframe = pd.read_sql_query(fetch_all_query, master_input_connection)
    rows = dataframe.to_dict(orient="records")
    if rows:
        return rows
    if previous_rows is None:
        raise ValueError(f"No weather data found in RaClimateD for idPoint={site}, year={weather_year}")
    print(
        f"Warning: no weather data found in RaClimateD for idPoint={site}, year={weather_year}; "
        f"reusing {weather_year - 1} values as DSSAT rollover weather."
    )
    return rollover_weather_rows(previous_rows, weather_year)


def normalize_export_years(start_year, years=None, thirdyear=None):
    if isinstance(years, int) and thirdyear is None and years in (0, 1):
        thirdyear = years
        years = None

    if years is None:
        span = 3 if int(thirdyear or 0) == 1 else 2
        years = [start_year + offset for offset in range(span)]
    elif isinstance(years, int):
        years = [years]

    return sorted({int(year) for year in years})


class DssatweatherConverter(Converter):
    def __init__(self):
        super().__init__()

    def _write_header(self, site, site_row, tav, amp, refht, wndht, title):
        content = ""
        content += f"*WEATHER DATA : {site} , {title}\n\n"
        content += "@ INSI      LAT     LONG  ELEV   TAV   AMP REFHT WNDHT\n"
        content += f"{site[0:4]:>6}"
        content += f"{site_row['latitudeDD']:9.3f}"
        content += f"{site_row['longitudeDD']:9.3f}"
        content += f"{site_row['altitude']:6.0f}"
        content += f"{float(tav):6.1f}"
        content += f"{float(amp):6.1f}"
        content += f"{float(refht):6.1f}"
        content += f"{float(wndht):6.1f}\n"
        content += "@DATE  SRAD  TMAX  TMIN  RAIN  DEWP  WIND   PAR  EVAP  RHUM\n"
        return content

    def _append_weather_rows(self, content, rows):
        for row in rows:
            content += format_dssat_weather_date(row["year"], row["DOY"])
            content += f"{row['srad']:6.1f}"
            content += f"{row['tmax']:6.1f}"
            content += f"{row['tmin']:6.1f}"
            content += f"{row['rain']:6.1f}"
            dewp = measured(row, "dewp")
            tdewmin = measured(row, "Tdewmin")
            tdewmax = measured(row, "Tdewmax")
            if dewp is not None:
                content += f"{float(dewp):6.1f}"
            elif tdewmin is not None and tdewmax is not None:
                content += f"{(float(tdewmin) + float(tdewmax)) / 2.0:6.1f}"
            else:
                content += ' ' * 6
            content += optional(measured(row, "wind"), "6.0f", factor=86.4)
            content += optional(measured(row, "par"), "6.1f")
            content += optional(measured(row, "evap"), "6.1f")
            content += optional(measured(row, "rhum"), "6.1f") + "\n"
        return content

    def export(
        self,
        directory_path,
        ModelDictionary_Connection,
        master_input_connection,
        usmdir,
        years=None,
        thirdyear=None,
        single_file=False,
        file_name=None,
        parameter_resolver=None,
    ):
        """Export DSSAT weather files with legacy and explicit-year arguments."""
        _, start_year, _ = parse_weather_directory(directory_path)
        years = normalize_export_years(start_year, years=years, thirdyear=thirdyear)
        return self.export_years(
            directory_path,
            ModelDictionary_Connection,
            master_input_connection,
            usmdir,
            years=years,
            single_file=single_file,
            file_name=file_name,
            parameter_resolver=parameter_resolver,
        )

    def export_years(
        self,
        directory_path,
        ModelDictionary_Connection,
        master_input_connection,
        usmdir,
        years=None,
        single_file=False,
        file_name=None,
        parameter_resolver=None,
    ):
        """Export weather files for explicit years."""
        res = {}
        try:
            site, start_year, management = parse_weather_directory(directory_path)
            query = (
                "Select Champ, Default_Value_Datamill, defaultValueOtherSource, "
                "IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv "
                "From Variables Where ((model = 'dssat') And ([Table]= 'dssat_weather_site'));"
            )
            dt = pd.read_sql_query(query, ModelDictionary_Connection)
            tav = dt[dt["Champ"] == "tav"]["dv"].values[0]
            amp = dt[dt["Champ"] == "amp"]["dv"].values[0]
            refht = dt[dt["Champ"] == "refht"]["dv"].values[0]
            wndht = dt[dt["Champ"] == "wndht"]["dv"].values[0]

            coordinates_query = "select * from Coordinates where idPoint='" + site + "';"
            coordinates = pd.read_sql_query(coordinates_query, master_input_connection).to_dict(orient='records')
            if not coordinates:
                raise ValueError(f"No coordinates found for idPoint={site}")
            site_row = coordinates[0]
            tav = coordinate_value(site_row, "tav", tav)
            amp = coordinate_value(site_row, "amp", amp)

            # An explicit PointParameterOverrides row wins over both the
            # Coordinates column and the dictionary default, which is the
            # order the soil writers already use: a measured value stands
            # unless someone overrode it on purpose. WNDHT is the one that
            # matters -- it is the weather measurement height, STICS's zr,
            # and the dictionary default sits below a tall canopy.
            tav = site_parameter(parameter_resolver, site, "tav", tav)
            amp = site_parameter(parameter_resolver, site, "amp", amp)
            refht = site_parameter(parameter_resolver, site, "refht", refht)
            wndht = site_parameter(parameter_resolver, site, "wndht", wndht)

            years = normalize_export_years(start_year, years=years)

            weather_by_year = {}
            previous_rows = None
            for weather_year in years:
                rows = weather_rows_for_year(site, weather_year, master_input_connection, previous_rows)
                weather_by_year[weather_year] = rows
                previous_rows = rows

            if single_file:
                title = str(years[0]) if len(years) == 1 else f"{years[0]}-{years[-1]}"
                file_content = self._write_header(site, site_row, tav, amp, refht, wndht, title)
                all_rows = []
                for weather_year in years:
                    all_rows.extend(weather_by_year[weather_year])
                file_content = self._append_weather_rows(file_content, all_rows)
                target_name = file_name or f"{management}.WTH"
                self.write_file(usmdir, target_name, file_content)
                res[target_name] = file_content
                return res

            for weather_year in years:
                file_content = self._write_header(site, site_row, tav, amp, refht, wndht, str(weather_year))
                file_content = self._append_weather_rows(file_content, weather_by_year[weather_year])
                target_name = f"{management}{str(weather_year)[2:4]}01.WTH"
                self.write_file(usmdir, target_name, file_content)
                res[target_name] = file_content
        except Exception as e:
            print("Error during writing file : " + str(e))
            traceback.print_exc()
        return res
