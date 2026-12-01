from modfilegen.converter import Converter
from sqlite3 import Connection
import os
import pandas as pd
import traceback
from modfilegen.paths import path_parts


def _is_leap_year(year):
    year = int(year)
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _season_year_offset_days(start_year, season_year_offset):
    start_year = int(start_year)
    season_year_offset = int(season_year_offset)
    if season_year_offset < 0:
        return -sum(
            366 if _is_leap_year(year) else 365
            for year in range(start_year + season_year_offset, start_year)
        )
    return sum(
        366 if _is_leap_year(year) else 365
        for year in range(start_year, start_year + season_year_offset)
    )


def _stics_date(cumulative_day, delay=0):
    """Return a date in the coordinate system of the current STICS season."""
    return int(cumulative_day) + int(delay)


def _format_irrigation_interventions(sowing_date, operations):
    """Format manual irrigation dates as signed sowing-relative offsets."""
    lines = ["nbinterventions", str(len(operations))]
    for operation in operations:
        # The STICS text format repeats the table header for every row.
        lines.append("julapI_or_sum_upvt amount")
        irrigation_date = _stics_date(
            sowing_date, operation["DIrrigation"]
        )
        lines.append(
            f"{irrigation_date} {float(operation['IrrigationAmount'])}"
        )
    return "\n".join(lines) + "\n"


def _format_irrigation_setting(field_name, operations, default_content):
    """Force the STICS manual/date mode when manual operations are present."""
    if operations:
        return f"{field_name}\n2\n"
    return default_content


def _simulation_end_day(start_year, end_year, end_day):
    end_date = int(end_day) + _season_year_offset_days(
        start_year, int(end_year) - int(start_year)
    )
    if not 1 <= end_date <= 731:
        raise ValueError(
            f"STICS datefin must be between 1 and 731; calculated {end_date}"
        )
    return end_date


def _irecbutoir(simulation_end_day):
    """Use the effective end of the current STICS run as harvest deadline."""
    simulation_end_day = int(simulation_end_day)
    if not 1 <= simulation_end_day <= 731:
        raise ValueError(
            f"STICS irecbutoir must be between 1 and 731; got {simulation_end_day}"
        )
    return simulation_end_day


#: What ``iplt0`` says where there is no sowing. STICS' own convention,
#: and what the import reads back as "this management sows nothing".
NO_SOWING = 999


def _dating_origin(frame):
    """``frame`` with its operations' dating origin in ``sowingdate``.

    MasterInput dates an operation as an offset, and the column it counts
    from is ``CropManagement.sowingdate`` -- which is null for a
    management that sows nothing. 11 of the 49 managements of JavaSTICS'
    ``example`` are like that: the bare-soil USM and the ten Miscanthus
    years, a perennial already established and irrigated all the same.
    Their operations dated from nothing and `_stics_date` raised a
    ``TypeError`` on the first tillage, taking the run with it.

    The import already settled what to count from, and this is the other
    half of the same sentence: ``reference = sowing if sowing is not None
    else usm.start_day`` in ``Importer/SticsImporter/mapping.py``. So the
    window's own first day stands in, and ``iplt0`` still says 999 --
    :func:`_sows` is what the writer asks about that, because once this
    has run the two cases look alike.
    """
    if "StartDay" not in frame.columns:
        return frame
    frame = frame.copy()
    # Through to_numeric on both sides: a column holding a null is object
    # dtype, and filling one of those raises pandas' downcasting warning
    # on every USM.
    frame["sowingdate"] = pd.to_numeric(
        frame["sowingdate"], errors="coerce").fillna(
            pd.to_numeric(frame["StartDay"], errors="coerce"))
    return frame


def _sows(row):
    """Whether this management sows at all, before the origin stood in."""
    value = row.get("sowingdate")
    return value is not None and value == value


def _residue_amount(operation, definitions, converter):
    """``qres Crespc CsurNres Nminres eaures`` for one residue application.

    Four quantities out of three columns, which is why this is a function
    and not four format calls:

    * ``qres`` is a dry mass in t/ha and ``Qmanure`` the same in kg/ha.
    * ``CsurNres`` is ``CNferti`` straight across.
    * ``Crespc`` is the carbon content as a **percentage** of dry matter
      and ``NFerti`` the nitrogen content as a **fraction** of it -- the
      convention ``Importer/DssatImporter/mapping.py`` documents and the
      fixture carries at 0.011 -- so the two differ by a hundred. That
      hundred was missing, and 1.1% N at a C:N of 30 wrote a carbon
      content of 0.33 where STICS wants 33.
    * ``Nminres`` is the mineral share of the residue and **not** its
      nitrogen content. It was written out of ``NFerti`` as well, which
      reported a residue as already mineralised; it has no column and
      stays a dictionary parameter, as does ``eaures``.

    A column a workspace never filled falls back on the dictionary rather
    than raising: a residue stated without its carbon content is a thinner
    record, not a broken one, and refusing would cost the whole run.
    """
    def number(column):
        value = operation.get(column)
        return None if value is None or value != value else float(value)

    mass, ratio, nitrogen = (
        number("Qmanure"), number("CNferti"), number("NFerti"))
    fields = [
        converter.FormatSticsRawData(definitions, "qres") if mass is None
        else str(mass / 1000),
        converter.FormatSticsRawData(definitions, "Crespc")
        if ratio is None or nitrogen is None else str(100 * ratio * nitrogen),
        converter.FormatSticsRawData(definitions, "CsurNres")
        if ratio is None else str(ratio),
        converter.FormatSticsRawData(definitions, "Nminres"),
        converter.FormatSticsRawData(definitions, "eaures"),
    ]
    return " ".join(fields)


class SticsFictec1Converter(Converter):
    def __init__(self):
        super().__init__()
        self._active_parameter_resolver = None
        self._active_crop_management = None
        self._active_management_table = None
        self._active_management_parameters = None

    def export(self, directory_path, ModelDictionary_Connection, master_input_connection, usmdir, season_order=None, date_offset=None, simulation_end_day=None, irrigation_repository=None, parameter_resolver=None):
        file_name = "fictec1.txt"
        file_name2 = "fictec2.txt"
        fileContent = ""
        ST = path_parts(directory_path)
             
        fetchAllQuery = """SELECT SimUnitList.idsim, SimUnitList.idMangt, SimUnitList.StartYear, SimUnitList.StartDay, SimUnitList.EndYear, SimUnitList.EndDay, Soil.SoilTotalDepth, ListCultivars.idcultivarStics, CropManagement.*
        FROM Soil INNER JOIN (ListCultivars INNER JOIN (CropManagement INNER JOIN SimUnitList ON CropManagement.idMangt = SimUnitList.idMangt)
        ON ListCultivars.IdCultivar = CropManagement.Idcultivar) ON Lower(Soil.IdSoil) = Lower(SimUnitList.idsoil)  where idSim= '%s'"""%(ST[-3])
        season_filter = "" if season_order is None else " AND CropManagement.SeasonOrder = %d" % int(season_order)
        fetchAllQuery += season_filter + " ORDER BY CropManagement.PlantOrder;"
        DA = pd.read_sql_query(fetchAllQuery, master_input_connection)
        if DA.empty:
            raise ValueError(f"No CropManagement rows found for simulation {ST[-3]}")
        if simulation_end_day is None:
            simulation_end_day = _simulation_end_day(
                DA.iloc[0]["StartYear"], DA.iloc[0]["EndYear"], DA.iloc[0]["EndDay"]
            )
        else:
            simulation_end_day = _irecbutoir(simulation_end_day)
        if date_offset is None:
            offset_column = next(
                (name for name in ("SeasonYearOffset", "SowingYearOffset") if name in DA.columns),
                None,
            )
            offset_value = 0 if offset_column is None else DA.iloc[0][offset_column]
            season_year_offset = 0 if pd.isna(offset_value) else int(offset_value)
            date_offset = _season_year_offset_days(DA.iloc[0]["StartYear"], season_year_offset)
        if date_offset:
            DA["sowingdate"] = DA["sowingdate"] + int(date_offset)
        sows = [_sows(one) for one in DA.to_dict(orient='records')]
        DA = _dating_origin(DA)
        rows = DA.to_dict(orient='records')
        rw = rows[0]

        Sql = """SELECT SoilTillPolicy.SoilTillPolicyCode, SoilTillageOperations.STNumber, SoilTillPolicy.NumTillOperations, SoilTillageOperations.DepthResUp, SoilTillageOperations.DepthResLow, SoilTillageOperations.DSTill
            FROM SoilTillPolicy INNER JOIN SoilTillageOperations ON SoilTillPolicy.SoilTillPolicyCode = SoilTillageOperations.SoilTillPolicyCode
            where SoilTillPolicy.SoilTillPolicyCode= '%s';"""%(rw["SoilTillPolicyCode"])
        
        

        T = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model='sticsv11') AND ([Table]='fictec1'));"
        DT = pd.read_sql_query(T, ModelDictionary_Connection)
        management_parameters = self._activate_management_parameters(
            parameter_resolver, rw, "fictec1"
        )

        fetchallquery2 = """SELECT SimUnitList.idsim, CropManagement.sowingdate, SimUnitList.StartDay, OrganicFOperations.Dferti, OrganicFOperations.OFNumber, OrganicFOperations.CNferti, 
                OrganicFOperations.NFerti, OrganicFOperations.Qmanure, OrganicFOperations.TypeResidues, ListResidues.idresidueStics, CropManagement.SoilTillPolicyCode 
                FROM ListResidues INNER JOIN ((OrganicFertilizationPolicy INNER JOIN (CropManagement INNER JOIN SimUnitList ON CropManagement.idMangt = SimUnitList.idMangt) 
                ON OrganicFertilizationPolicy.OFertiPolicyCode = CropManagement.OFertiPolicyCode) INNER JOIN OrganicFOperations ON OrganicFertilizationPolicy.OFertiPolicyCode
                = OrganicFOperations.OFertiPolicyCode) ON ListResidues.TypeResidues = OrganicFOperations.TypeResidues where idSim='%s' and CropManagement.PlantOrder=1
                and OrganicFertilizationPolicy.NumOrganicFerti > 0"""%(ST[-3])
        fetchallquery2 += season_filter + " Order by OFNumber;"

        DS2 = _dating_origin(
            pd.read_sql_query(fetchallquery2, master_input_connection))
        if date_offset and not DS2.empty:
            DS2["sowingdate"] = DS2["sowingdate"] + int(date_offset)
        rows2 = DS2.to_dict(orient='records')
        Adp = pd.read_sql_query(Sql, master_input_connection)
        dataTill = Adp.to_dict(orient='records')
            
        fileContent += "nbinterventions\n"
        if not rows2 or rows2[0]["idresidueStics"] is None:
            fileContent += "0\n"
        else:
            fileContent += str(len(rows2)) + "\n"
            if len(rows2) != 0:
                for i in range(len(rows2)):
                    fileContent += "julres coderes qres Crespc CsurNres Nminres eaures" + "\n"
                    fileContent += str(_stics_date(rows2[i]["sowingdate"], rows2[i]["Dferti"])) + " "
                    fileContent += str(rows2[i]["idresidueStics"]) + " "
                    fileContent += _residue_amount(rows2[i], DT, self) + "\n"
        fileContent += self.format_item(DT, "code_auto_profres")
        fileContent += self.format_item(DT, "resk")
        fileContent += self.format_item(DT, "resz")
        fileContent += "nbinterventions\n"
        fileContent += format(dataTill[0]["NumTillOperations"], ".0f") + "\n"
        if dataTill[0]["NumTillOperations"] > 0:
            for i in range(len(dataTill)):
                fileContent += "jultrav profres proftrav \n"
                fileContent += str(_stics_date(rw["sowingdate"], dataTill[i]["DSTill"])) + " "
                fileContent += format(dataTill[i]["DepthResUp"], ".0f") + " "
                fileContent += format(dataTill[i]["DepthResLow"], ".0f") + "\n"

        fileContent += "iplt0\n"
        fileContent += str(_stics_date(rw["sowingdate"])
                           if sows[0] else NO_SOWING) + "\n"
        fileContent += self.format_item( DT, "profsem")
        fileContent += "densitesem\n"
        fileContent += str(format(rw["sdens"], ".2f"))+ "\n"
        fileContent += "variete\n"
        fileContent += rw["idcultivarStics"] + "\n"
        fileContent += self.format_item(DT, "codetradtec")
        fileContent += self.format_item(DT, "interrang")
        fileContent += self.format_item(DT, "orientrang")
        fileContent += self.format_item(DT, "code_strip")
        fileContent += self.format_item(DT, "nrow")
        fileContent += self.format_item(DT, "codedecisemis")
        fileContent += self.format_item(DT, "nbjmaxapressemis")
        fileContent += self.format_item(DT, "nbjseuiltempref")
        fileContent += self.format_item(DT, "nbj_pr_apres_semis") # add
        fileContent += self.format_item(DT, "eau_mini_decisemis") # add
        fileContent += self.format_item(DT, "humirac_decisemis") # add
        fileContent += self.format_item(DT, "codestade")
        fileContent += self.format_item(DT, "ilev")
        fileContent += self.format_item(DT, "iamf")
        fileContent += self.format_item(DT, "ilax")
        fileContent += self.format_item(DT, "isen")
        fileContent += self.format_item(DT, "ilan")
        fileContent += self.format_item(DT, "iflo")
        fileContent += self.format_item(DT, "idrp")
        fileContent += self.format_item(DT, "imat")
        fileContent += self.format_item(DT, "irec")
        irrigation_operations = (
            () if irrigation_repository is None else
            irrigation_repository.get_operations(rw.get("IrrigationPolicyCode"))
        )
        fileContent += self.format_management_item(
            DT, "effirr", management_parameters
        )
        fileContent += _format_irrigation_setting(
            "codecalirrig", irrigation_operations,
            self.format_management_item(
                DT, "codecalirrig", management_parameters
            ),
        )
        for parameter in (
            "ratiol", "dosimx", "doseirrigmin", "codedate_irrigauto",
            "datedeb_irrigauto", "datefin_irrigauto",
            "stage_start_irrigauto", "stage_end_irrigauto",
        ):
            fileContent += self.format_management_item(
                DT, parameter, management_parameters
            )
        fileContent += _format_irrigation_setting(
            "codedateappH2O", irrigation_operations,
            self.format_management_item(
                DT, "codedateappH2O", management_parameters
            ),
        )

        fileContent += _format_irrigation_interventions(
            rw["sowingdate"], irrigation_operations
        )
        fileContent += self.format_management_item(
            DT, "codlocirrig", management_parameters
        )
        fileContent += self.format_management_item(
            DT, "locirrig", management_parameters
        )
        fileContent += "profmes\n"
        if self._has_management_override(parameter_resolver, rw, "profmes"):
            fileContent += str(management_parameters["profmes"]) + "\n"
        else:
            fileContent += format(rw["SoilTotalDepth"], ".0f") + "\n"
        #fileContent += self.format_item(DT, "engrais") # remove
        fileContent += self.format_management_item(
            DT, "concirr", management_parameters
        )
        fileContent += self.format_item(DT, "codedateappN")
        fileContent += self.format_item(DT, "codefracappN")
        fileContent += self.format_item(DT, "Qtot_N")

        fetchallquery3 = """Select SimUnitList.idsim, InorganicFOperations.N, CropManagement.sowingdate, SimUnitList.StartDay, InorganicFOperations.Dferti, InorganicFertilizationPolicy.NumInorganicFerti
            FROM(InorganicFertilizationPolicy INNER JOIN InorganicFOperations On InorganicFertilizationPolicy.InorgFertiPolicyCode = InorganicFOperations.InorgFertiPolicyCode)
            INNER JOIN (CropManagement INNER JOIN SimUnitList On CropManagement.idMangt = SimUnitList.idMangt) On InorganicFertilizationPolicy.InorgFertiPolicyCode =
            CropManagement.InoFertiPolicyCode where idSim='%s' and CropManagement.PlantOrder = 1
            and InorganicFertilizationPolicy.NumInorganicFerti > 0"""%(ST[-3])
        fetchallquery3 += season_filter + ";"

        DS2 = _dating_origin(
            pd.read_sql_query(fetchallquery3, master_input_connection))
        if date_offset and not DS2.empty:
            DS2["sowingdate"] = DS2["sowingdate"] + int(date_offset)
        fileContent += "nbinterventions\n"
        fileContent += format(DS2.shape[0], ".0f") + "\n"
        if DS2.shape[0] > 0:
            for i in range(DS2.shape[0]):
                fileContent += "julapN_or_sum_upvt absolute_value/% engrais \n"
                fileContent += str(_stics_date(DS2.iloc[i]["sowingdate"], DS2.iloc[i]["Dferti"])) + " "
                fileContent += str(DS2.iloc[i]["N"]) + " "
                rw_engrais = DT[DT["Champ"] == "engrais"]
                data = rw_engrais["dv"].values[0]
                fileContent += str(data) + "\n"
        fileContent += self.format_item(DT, "codlocferti")
        fileContent += self.format_item(DT, "locferti")
        fileContent += "irecbutoir\n"   # to here
        fileContent += str(_irecbutoir(simulation_end_day)) + "\n"
        fileContent += self.format_item(DT, "ressuite")
        fileContent += "code_autoressuite\n"   # do not see in the documentation
        fileContent += "2\n"   # do not see in the documentation
        fileContent += "Stubblevegratio\n"   # do not see in the documentation
        fileContent += "0\n"   # do not see in the documentation            
        fileContent += self.format_item(DT, "codceuille")
        fileContent += self.format_item(DT, "nbceuille")
        fileContent += self.format_item(DT, "cadencerec")
        fileContent += self.format_item(DT, "codrecolte")
        fileContent += self.format_item(DT, "codeaumin")
        fileContent += self.format_item(DT, "h2ograinmin")
        fileContent += self.format_item(DT, "h2ograinmax")
        fileContent += self.format_item(DT, "sucrerec")
        fileContent += self.format_item(DT, "CNgrainrec")
        fileContent += self.format_item(DT, "huilerec")
        fileContent += self.format_item(DT, "coderecolteassoc")
        fileContent += self.format_item(DT, "codedecirecolte")
        fileContent += self.format_item(DT, "nbjmaxapresrecolte")
        fileContent += self.format_item(DT, "codefauche")
        fileContent += "code_hautfauche_dyn\n"   # Need to be added in the database
        fileContent += "2\n"   # Need to be added in the database   
        fileContent += "codetempfauche\n"   # Need to be added in the database
        fileContent += "1\n"   # Need to be added in the database 
        fileContent += self.format_item(DT, "codemodfauche")
        fileContent += self.format_item(DT, "hautcoupedefaut")
        fileContent += self.format_item(DT, "stadecoupedf")
        #fileContent += self.format_item(DT, "mscoupemini")

        fileContent += "nbinterventions\n"
        fileContent += "0\n"
        fileContent += "nbinterventions\n"
        fileContent += "0\n"

        fileContent += self.format_item(DT, "codepaillage")
        fileContent += self.format_item(DT, "couvermulchplastique")
        fileContent += self.format_item(DT, "albedomulchplastique")
        fileContent += self.format_item(DT, "codrognage")
        fileContent += self.format_item(DT, "largrogne")
        fileContent += self.format_item(DT, "hautrogne")
        fileContent += self.format_item(DT, "biorognem")
        fileContent += self.format_item(DT, "codcalrogne")
        fileContent += self.format_item(DT, "julrogne")
        fileContent += self.format_item(DT, "margerogne")
   
        fileContent += self.format_item(DT, "codeclaircie")
        fileContent += "nbinterventions\n"    # added
        fileContent += "0\n"
        #fileContent += self.format_item(DT, "juleclair")
        #fileContent += self.format_item(DT, "nbinfloecl")
            
        fileContent += self.format_item(DT, "codeffeuil")
        fileContent += self.format_item(DT, "codhauteff")
        fileContent += self.format_item(DT, "codcaleffeuil")
        fileContent += self.format_item(DT, "laidebeff")
        fileContent += self.format_item(DT, "effeuil")
        fileContent += self.format_item(DT, "juleffeuil")
        fileContent += self.format_item(DT, "laieffeuil")
        fileContent += self.format_item(DT, "codetaille")
        fileContent += self.format_item(DT, "jultaille")
        fileContent += self.format_item(DT, "codepalissage")
        fileContent += self.format_item(DT, "hautmaxtec")
        fileContent += self.format_item(DT, "largtec")
        fileContent += self.format_item(DT, "codabri")
        fileContent += self.format_item(DT, "transplastic")
        fileContent += self.format_item(DT, "surfouvre1")
        fileContent += self.format_item(DT, "julouvre2")
        fileContent += self.format_item(DT, "surfouvre2")
        fileContent += self.format_item(DT, "julouvre3")
        fileContent += self.format_item(DT, "surfouvre3")
        fileContent += "codejourdes\n"
        fileContent += "2\n"
        fileContent += "juldes\n"
        fileContent += "999\n"
        fileContent += self.format_item(DT, "codeDST")
        fileContent += self.format_item(DT, "dachisel")
        fileContent += self.format_item(DT, "dalabour")
        fileContent += self.format_item(DT, "rugochisel")
        fileContent += self.format_item(DT, "rugolabour")
        fileContent += self.format_item(DT, "codeDSTtass")
        fileContent += self.format_item(DT, "profhumsemoir")
        fileContent += self.format_item(DT, "dasemis")
        fileContent += self.format_item(DT, "profhumrecolteuse")
        fileContent += self.format_item(DT, "darecolte")
        fileContent += self.format_item(DT, "codeDSTnbcouche")           
        try:
            # Export file to specified directory
            self.write_file(usmdir, file_name, fileContent)
        except Exception as e:
            print("Error during writing file : " + str(e))
            traceback.print_exc()
        if len(rows) == 1: return fileContent

        T = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model='sticsv11') AND ([Table]='fictec2'));"
        DT = pd.read_sql_query(T, ModelDictionary_Connection)            
        zz1 = fileContent
        
        fetchallquery2 = """SELECT SimUnitList.idsim, CropManagement.sowingdate, SimUnitList.StartDay, OrganicFOperations.Dferti, OrganicFOperations.OFNumber, OrganicFOperations.CNferti, 
        OrganicFOperations.NFerti, OrganicFOperations.Qmanure, OrganicFOperations.TypeResidues, ListResidues.idresidueStics, CropManagement.SoilTillPolicyCode 
        FROM ListResidues INNER JOIN ((OrganicFertilizationPolicy INNER JOIN (CropManagement INNER JOIN SimUnitList ON CropManagement.idMangt = SimUnitList.idMangt) 
        ON OrganicFertilizationPolicy.OFertiPolicyCode = CropManagement.OFertiPolicyCode) INNER JOIN OrganicFOperations ON OrganicFertilizationPolicy.OFertiPolicyCode
        = OrganicFOperations.OFertiPolicyCode) ON ListResidues.TypeResidues = OrganicFOperations.TypeResidues where idSim='%s' and CropManagement.PlantOrder=2
        and OrganicFertilizationPolicy.NumOrganicFerti > 0"""%(ST[-3])
        fetchallquery2 += season_filter + " Order by OFNumber;"

        fileContent = ""
        rw = rows[1]
        management_parameters = self._activate_management_parameters(
            parameter_resolver, rw, "fictec2"
        )
        Sql = """SELECT SoilTillPolicy.SoilTillPolicyCode, SoilTillageOperations.STNumber, SoilTillPolicy.NumTillOperations, SoilTillageOperations.DepthResUp, SoilTillageOperations.DepthResLow, SoilTillageOperations.DSTill
                FROM SoilTillPolicy INNER JOIN SoilTillageOperations ON SoilTillPolicy.SoilTillPolicyCode = SoilTillageOperations.SoilTillPolicyCode
                where SoilTillPolicy.SoilTillPolicyCode= '%s';"""%(rw["SoilTillPolicyCode"])
        DS2 = _dating_origin(
            pd.read_sql_query(fetchallquery2, master_input_connection))
        if date_offset and not DS2.empty:
            DS2["sowingdate"] = DS2["sowingdate"] + int(date_offset)
        rows2 = DS2.to_dict(orient='records')
        Adp = pd.read_sql_query(Sql, master_input_connection)
        dataTill = Adp.to_dict(orient='records')
                
        fileContent += "nbinterventions\n"
        if not rows2 or rows2[0]["idresidueStics"] is None:
            fileContent += "0\n"
        else:
            fileContent += str(len(rows2)) + "\n"
            if len(rows2) != 0:
                for i in range(len(rows2)):
                    fileContent += "julres coderes qres Crespc CsurNres Nminres eaures" + "\n"
                    fileContent += str(_stics_date(rows2[i]["sowingdate"], rows2[i]["Dferti"])) + " "
                    fileContent += str(rows2[i]["idresidueStics"]) + " "
                    fileContent += _residue_amount(rows2[i], DT, self) + "\n"
        fileContent += self.format_item(DT, "code_auto_profres")
        fileContent += self.format_item(DT, "resk")
        fileContent += self.format_item(DT, "resz")
        fileContent += "nbinterventions\n"
        fileContent += format(dataTill[0]["NumTillOperations"], ".0f") + "\n"
        if dataTill[0]["NumTillOperations"] > 0:
            for i in range(len(dataTill)):
                fileContent += "jultrav profres proftrav \n"
                fileContent += str(_stics_date(rw["sowingdate"], dataTill[i]["DSTill"])) + " "
                fileContent += format(dataTill[i]["DepthResUp"], ".0f") + " "
                fileContent += format(dataTill[i]["DepthResLow"], ".0f") + "\n"

        fileContent += "iplt0\n"
        fileContent += str(_stics_date(rw["sowingdate"])
                           if len(sows) > 1 and sows[1] else NO_SOWING) + "\n"
        fileContent += self.format_item( DT, "profsem")
        fileContent += "densitesem\n"
        fileContent += str(format(rw["sdens"], ".2f"))+ "\n"
        fileContent += "variete\n"
        fileContent += rw["idcultivarStics"] + "\n"
        fileContent += self.format_item(DT, "codetradtec")
        fileContent += self.format_item(DT, "interrang")
        fileContent += self.format_item(DT, "orientrang")
        fileContent += self.format_item(DT, "code_strip")
        fileContent += self.format_item(DT, "nrow")
        fileContent += self.format_item(DT, "codedecisemis")
        fileContent += self.format_item(DT, "nbjmaxapressemis")
        fileContent += self.format_item(DT, "nbjseuiltempref")
        fileContent += self.format_item(DT, "nbj_pr_apres_semis") # add
        fileContent += self.format_item(DT, "eau_mini_decisemis") # add
        fileContent += self.format_item(DT, "humirac_decisemis") # add
        fileContent += self.format_item(DT, "codestade")
        fileContent += self.format_item(DT, "ilev")
        fileContent += self.format_item(DT, "iamf")
        fileContent += self.format_item(DT, "ilax")
        fileContent += self.format_item(DT, "isen")
        fileContent += self.format_item(DT, "ilan")
        fileContent += self.format_item(DT, "iflo")
        fileContent += self.format_item(DT, "idrp")
        fileContent += self.format_item(DT, "imat")
        fileContent += self.format_item(DT, "irec")
        irrigation_operations = (
            () if irrigation_repository is None else
            irrigation_repository.get_operations(rw.get("IrrigationPolicyCode"))
        )
        fileContent += self.format_management_item(
            DT, "effirr", management_parameters
        )
        fileContent += _format_irrigation_setting(
            "codecalirrig", irrigation_operations,
            self.format_management_item(
                DT, "codecalirrig", management_parameters
            ),
        )
        for parameter in (
            "ratiol", "dosimx", "doseirrigmin", "codedate_irrigauto",
            "datedeb_irrigauto", "datefin_irrigauto",
            "stage_start_irrigauto", "stage_end_irrigauto",
        ):
            fileContent += self.format_management_item(
                DT, parameter, management_parameters
            )
        fileContent += _format_irrigation_setting(
            "codedateappH2O", irrigation_operations,
            self.format_management_item(
                DT, "codedateappH2O", management_parameters
            ),
        )

        fileContent += _format_irrigation_interventions(
            rw["sowingdate"], irrigation_operations
        )
        fileContent += self.format_management_item(
            DT, "codlocirrig", management_parameters
        )
        fileContent += self.format_management_item(
            DT, "locirrig", management_parameters
        )
        fileContent += "profmes\n"
        if self._has_management_override(parameter_resolver, rw, "profmes"):
            fileContent += str(management_parameters["profmes"]) + "\n"
        else:
            fileContent += format(rw["SoilTotalDepth"], ".0f") + "\n"
        #fileContent += self.format_item(DT, "engrais") # remove
        fileContent += self.format_management_item(
            DT, "concirr", management_parameters
        )
        fileContent += self.format_item(DT, "codedateappN")
        fileContent += self.format_item(DT, "codefracappN")
        fileContent += self.format_item(DT, "Qtot_N")


        fetchallquery3 = """Select SimUnitList.idsim, InorganicFOperations.N, CropManagement.sowingdate, SimUnitList.StartDay, InorganicFOperations.Dferti, InorganicFertilizationPolicy.NumInorganicFerti
                FROM(InorganicFertilizationPolicy INNER JOIN InorganicFOperations On InorganicFertilizationPolicy.InorgFertiPolicyCode = InorganicFOperations.InorgFertiPolicyCode)
                INNER JOIN (CropManagement INNER JOIN SimUnitList On CropManagement.idMangt = SimUnitList.idMangt) On InorganicFertilizationPolicy.InorgFertiPolicyCode =
                CropManagement.InoFertiPolicyCode where idSim='%s' and CropManagement.PlantOrder = 2
            and InorganicFertilizationPolicy.NumInorganicFerti > 0"""%(ST[-3])
        fetchallquery3 += season_filter + ";"

        DS2 = _dating_origin(
            pd.read_sql_query(fetchallquery3, master_input_connection))
        if date_offset and not DS2.empty:
            DS2["sowingdate"] = DS2["sowingdate"] + int(date_offset)
        fileContent += "nbinterventions\n"
        fileContent += format(DS2.shape[0], ".0f") + "\n"
        if DS2.shape[0] > 0:
            for i in range(DS2.shape[0]):
                fileContent += "julapN_or_sum_upvt absolute_value/% engrais \n"
                fileContent += str(_stics_date(DS2.iloc[i]["sowingdate"], DS2.iloc[i]["Dferti"])) + " "
                fileContent += str(DS2.iloc[i]["N"]) + " "
                rw_engrais = DT[DT["Champ"] == "engrais"]
                data = rw_engrais["dv"].values[0]
                fileContent += str(data) + "\n"
        fileContent += self.format_item(DT, "codlocferti")
        fileContent += self.format_item(DT, "locferti")
        fileContent += "irecbutoir\n"   # to here
        fileContent += str(_irecbutoir(simulation_end_day)) + "\n"
        fileContent += self.format_item(DT, "ressuite")
        fileContent += "code_autoressuite\n"   # do not see in the documentation
        fileContent += "2\n"   # do not see in the documentation
        fileContent += "Stubblevegratio\n"   # do not see in the documentation
        fileContent += "0\n"   # do not see in the documentation            
        fileContent += self.format_item(DT, "codceuille")
        fileContent += self.format_item(DT, "nbceuille")
        fileContent += self.format_item(DT, "cadencerec")
        fileContent += self.format_item(DT, "codrecolte")
        fileContent += self.format_item(DT, "codeaumin")
        fileContent += self.format_item(DT, "h2ograinmin")
        fileContent += self.format_item(DT, "h2ograinmax")
        fileContent += self.format_item(DT, "sucrerec")
        fileContent += self.format_item(DT, "CNgrainrec")
        fileContent += self.format_item(DT, "huilerec")
        fileContent += self.format_item(DT, "coderecolteassoc")
        fileContent += self.format_item(DT, "codedecirecolte")
        fileContent += self.format_item(DT, "nbjmaxapresrecolte")
        fileContent += self.format_item(DT, "codefauche")
        fileContent += "code_hautfauche_dyn\n"   # Need to be added in the database
        fileContent += "2\n"   # Need to be added in the database   
        fileContent += "codetempfauche\n"   # Need to be added in the database
        fileContent += "1\n"   # Need to be added in the database 
        fileContent += self.format_item(DT, "codemodfauche")
        fileContent += self.format_item(DT, "hautcoupedefaut")
        fileContent += self.format_item(DT, "stadecoupedf")
        #fileContent += self.format_item(DT, "mscoupemini"
        fileContent += "nbinterventions\n"
        fileContent += "0\n"
        fileContent += "nbinterventions\n"
        fileContent += "0\n"

        fileContent += self.format_item(DT, "codepaillage")
        fileContent += self.format_item(DT, "couvermulchplastique")
        fileContent += self.format_item(DT, "albedomulchplastique")
        fileContent += self.format_item(DT, "codrognage")
        fileContent += self.format_item(DT, "largrogne")
        fileContent += self.format_item(DT, "hautrogne")
        fileContent += self.format_item(DT, "biorognem")
        fileContent += self.format_item(DT, "codcalrogne")
        fileContent += self.format_item(DT, "julrogne")
        fileContent += self.format_item(DT, "margerogne")
    
        fileContent += self.format_item(DT, "codeclaircie")
        fileContent += "nbinterventions\n"    # added
        fileContent += "0\n"
        #fileContent += self.format_item(DT, "juleclair")
        #fileContent += self.format_item(DT, "nbinfloecl")
                
        fileContent += self.format_item(DT, "codeffeuil")
        fileContent += self.format_item(DT, "codhauteff")
        fileContent += self.format_item(DT, "codcaleffeuil")
        fileContent += self.format_item(DT, "laidebeff")
        fileContent += self.format_item(DT, "effeuil")
        fileContent += self.format_item(DT, "juleffeuil")
        fileContent += self.format_item(DT, "laieffeuil")
        fileContent += self.format_item(DT, "codetaille")
        fileContent += self.format_item(DT, "jultaille")
        fileContent += self.format_item(DT, "codepalissage")
        fileContent += self.format_item(DT, "hautmaxtec")
        fileContent += self.format_item(DT, "largtec")
        fileContent += self.format_item(DT, "codabri")
        fileContent += self.format_item(DT, "transplastic")
        fileContent += self.format_item(DT, "surfouvre1")
        fileContent += self.format_item(DT, "julouvre2")
        fileContent += self.format_item(DT, "surfouvre2")
        fileContent += self.format_item(DT, "julouvre3")
        fileContent += self.format_item(DT, "surfouvre3")
        fileContent += "codejourdes\n"
        fileContent += "2\n"
        fileContent += "juldes\n"
        fileContent += "999\n"
        fileContent += self.format_item(DT, "codeDST")
        fileContent += self.format_item(DT, "dachisel")
        fileContent += self.format_item(DT, "dalabour")
        fileContent += self.format_item(DT, "rugochisel")
        fileContent += self.format_item(DT, "rugolabour")
        fileContent += self.format_item(DT, "codeDSTtass")
        fileContent += self.format_item(DT, "profhumsemoir")
        fileContent += self.format_item(DT, "dasemis")
        fileContent += self.format_item(DT, "profhumrecolteuse")
        fileContent += self.format_item(DT, "darecolte")
        fileContent += self.format_item(DT, "codeDSTnbcouche")           
        try:
            # Export file to specified directory
            self.write_file(usmdir, file_name2, fileContent)
        except Exception as e:
            print("Error during writing file : " + str(e))
            traceback.print_exc()  
                
        zz2 = fileContent              
            
        return [zz1, zz2]

    def _activate_management_parameters(
        self, parameter_resolver, crop_management, target_table
    ):
        self._active_parameter_resolver = parameter_resolver
        self._active_crop_management = crop_management
        self._active_management_table = target_table
        if parameter_resolver is None:
            self._active_management_parameters = None
            return None
        self._active_management_parameters = parameter_resolver.resolve_management(
            "sticsv11", target_table, crop_management["idMangt"],
            crop_management.get("SeasonOrder", 1),
            crop_management.get("PlantOrder", 1),
        )
        return self._active_management_parameters

    def _has_management_override(
        self, parameter_resolver, crop_management, parameter
    ):
        if parameter_resolver is None:
            return False
        return parameter_resolver.has_management_override(
            "sticsv11", self._active_management_table, parameter,
            crop_management["idMangt"],
            crop_management.get("SeasonOrder", 1),
            crop_management.get("PlantOrder", 1),
        )

    def format_management_item(self, row, champ, parameters, precision=5):
        return self.format_item(row, champ, precision)

    def format_item(self, row, champ, precision = 5, fieldIt = 0):
        fieldName = champ
        fileContent = ""
        if (fieldIt != 0):
            x = fieldName.split(".")
            fieldName = ".".join(x[1:])
        if self._has_management_override(
            self._active_parameter_resolver,
            self._active_crop_management,
            champ,
        ):
            data = self._active_management_parameters[champ.casefold()]
        else:
            rw = row[row["Champ"] == champ]
            data = rw["dv"].values[0]
        res = ""
        if isinstance(data, str) or isinstance(data, int):
            res = str(data)
        if isinstance(data, float):
            tmp = float(data)
            if precision > 0 and precision < 7:
                res = "{:.{}f}".format(tmp, precision)
            else:
                res = "{:0.3e}".format(tmp)
        if data is None:
            res = ""
        fileContent += fieldName + "\n"
        fileContent += res + "\n"
        return fileContent
        

    def FormatSticsRawData(self, data, champ, precision  = 1):
        rw2 = data[data["Champ"]==champ]
        if rw2.empty:
            # An IndexError here names a numpy axis, not the parameter that
            # the ModelsDictionary is missing.
            raise KeyError(
                f"the sticsv11 fictec1 parameter {champ!r} is not in the "
                "ModelsDictionary Variables table"
            )
        res = rw2["dv"].values[0]
        return res



