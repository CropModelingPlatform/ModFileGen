from modfilegen.converter import Converter
from sqlite3 import Connection
import os
import pandas as pd
import traceback
from modfilegen.paths import path_parts

def _forcing(value):
    """One daily weather value, with the precision the source carries.

    Every column here is a **forcing** and not a result: STICS reports its
    own outputs to one decimal, and writing its inputs that way instead
    rounds the measurement away. This workspace carries three columns to
    two decimals -- a CO2 of 408.72 every day, one wind of 1.88 and one
    minimum temperature of 23.02 -- and `.1f` wrote 408.7, 1.9 and 23.0.

    Small, and not cosmetic. Compared with the `climat.txt` JavaSTICS
    generates from the same workspace, those three values were the whole
    of the difference, and they moved the sorghum's grain number from
    8224.571 to 8224.660. A round trip cannot reach zero on a column it
    rounds.

    Six significant figures, which covers every value in this corpus
    without inventing a digit, and leaves `-999.9` and a plain `0` as
    they are -- which is what JavaSTICS writes too.
    """
    return format(float(value), ".6g")


def _column(values, width):
    """One weather column, separated from the one before it whatever its width.

    The layout was fixed-width and the separation accidental: with every
    value written to one decimal nothing exceeded six characters, so
    right-justifying to seven always left a space. Keeping the source's
    precision broke that -- a PET of 3.65973 is seven characters, and
    `15.8` `3.65973` came out as `15.83.65973`, which STICS reads as one
    number and then refuses the file.

    So the space is explicit and the padding is only alignment. A value
    short enough still lands on exactly the same column as before, which
    is why `climat.txt` is unchanged for a workspace whose values are.
    """
    return " " + values.str.rjust(width - 1)


class SticsClimatConverter(Converter):
    def __init__(self):
        super().__init__()

    def export(
        self,
        directory_path,
        ModelDictionary_Connection,
        master_input_connection,
        usmdir,
        start_year=None,
        end_year=None,
    ):
        file_name = "climat.txt"
        fileContent = ""
        ST = path_parts(directory_path)        
        Site = ST[-2]
        idsim = ST[-3]
        if start_year is None or end_year is None:
            simulation = master_input_connection.execute(
                "SELECT StartYear, EndYear FROM SimUnitList WHERE idsim = ?",
                (idsim,),
            ).fetchone()
            if simulation is None:
                raise ValueError(f"Simulation {idsim!r} was not found in SimUnitList")
            start_year = simulation[0] if start_year is None else start_year
            end_year = simulation[1] if end_year is None else end_year
        start_year = int(start_year)
        end_year = int(end_year)
        if end_year < start_year:
            raise ValueError(
                f"EndYear ({end_year}) must be greater than or equal to "
                f"StartYear ({start_year}) for {idsim}"
            )
        T = "Select   Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'sticsv11') And ([Table]= 'climat'));"
        DT = pd.read_sql_query(T, ModelDictionary_Connection)
        fetchAllQuery = """
            SELECT *
            FROM RaClimateD
            WHERE idPoint = ? AND Year BETWEEN ? AND ?
            ORDER BY w_date
        """
        DA = pd.read_sql_query(
            fetchAllQuery,
            master_input_connection,
            params=(Site, start_year, end_year),
        )
        if DA.empty:
            raise ValueError(
                f"No climate data for idPoint={Site}, years "
                f"{start_year}-{end_year}"
            )
        
        # Pre-cache default values
        vapeurp_dv = float(DT[DT["Champ"] == "vapeurp"]["dv"].values[0])
        co2_dv = float(DT[DT["Champ"] == "co2"]["dv"].values[0])
        
        # Process data in bulk
        DA['srad'] = DA['srad'].fillna(-999.9)
        DA['wind'] = DA['wind'].fillna(-999.9)
        DA['Etppm'] = pd.to_numeric(DA['Etppm'], errors='coerce').fillna(-999.9)
        if 'vapeurp' in DA.columns:
            vapeurp_values = pd.to_numeric(DA['vapeurp'], errors='coerce').fillna(vapeurp_dv)
        else:
            vapeurp_values = pd.Series(vapeurp_dv, index=DA.index)
        
        # same with co2, if it's not present in the DataFrame, create a Series with default value
        if 'co2' in DA.columns:
            co2_values = pd.to_numeric(DA['co2'], errors='coerce').fillna(co2_dv)
        else:
            co2_values = pd.Series(co2_dv, index=DA.index)
        
        # Format all lines at once
        lines = (
            DA['idPoint'] + ' ' + 
            DA['year'].astype(str) + ' ' +
            DA['Nmonth'].astype(str).str.rjust(3) +
            DA['NdayM'].astype(str).str.rjust(3) +
            DA['DOY'].astype(str).str.rjust(4) +
            _column(DA['tmin'].apply(_forcing), 8) +
            _column(DA['tmax'].apply(_forcing), 7) +
            _column(DA['srad'].apply(_forcing), 7) +
            _column(DA['Etppm'].apply(_forcing), 7) +
            _column(DA['rain'].apply(_forcing), 7) +
            _column(DA['wind'].apply(_forcing), 7) +
            _column(vapeurp_values.apply(_forcing), 7) +
            _column(co2_values.apply(_forcing), 7) + '\n'
        )
        
        fileContent = ''.join(lines.tolist())        
        try:
            # Export file to specified directory    
            self.write_file(usmdir, file_name, fileContent)
        except Exception as e:
            print("Error during writing file : " + str(e))
            traceback.print_exc()
        
        return fileContent
