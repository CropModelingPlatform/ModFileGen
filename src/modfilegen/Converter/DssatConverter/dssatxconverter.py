from modfilegen.converter import Converter
from sqlite3 import Connection
import sqlite3
import os
import pandas as pd
import traceback
import shutil

from modfilegen.paths import path_parts
from modfilegen.Converter.DssatConverter.dssatsoilconverter import (
    LAYER_TABLE,
    fine_earth_fraction,
)

v_fmt_general = {
    "PEOPLE": "{:<}",
    "ADDRESS": "{:<}",
    "SITE": "{:<}",
    "PAREA": "{:7.0f}",
    "PRNO": "{:6.0f}",
    "PLEN": "{:6.0f}",
    "PLDR": "{:6.0f}",
    "PLSP": "{:6.0f}",
    "PLAY": "{:6.0f}",
    "HAREA": "{:6.0f}",
    "HRNO": "{:6.0f}",
    "HLEN": "{:6.0f}",
    "HARM": "  {:<13s}",
    "NOTES": "{:<}"
}
v_fmt_treat = {
    "N": "{:2.0f}",
    "R": "{:2.0f}",
    "O": "{:2.0f}",
    "C": "{:2.0f}",
    "TNAME": "{:<25}",
    "CU": "{:3.0f}",
    "FL": "{:3.0f}",
    "SA": "{:3.0f}",
    "IC": "{:3.0f}",
    "MP": "{:3.0f}",
    "MI": "{:3.0f}",
    "MF": "{:3.0f}",
    "MR": "{:3.0f}",
    "MC": "{:3.0f}",
    "MT": "{:3.0f}",
    "ME": "{:3.0f}",
    "MH": "{:3.0f}",
    "SM": "{:3.0f}"
}

v_fmt_cultivars = {
    "C": "{:2.0f}",
    "CR": "{:>3s}",
    "INGENO": "{:>7s}",
    "CNAME": "{:<}"
}

v_fmt_fields = {"L" : "{:2.0f}", 
                 "ID_FIELD" : " {:<8s}", 
                 "WSTA" : " {:<8s}", 
                 "FLSA" : "{:>6s}",
                 "FLOB" : "{:6.0f}", 
                 "FLDT" : "{:>6s}", 
                 "FLDD" : "{:6.0f}", 
                 "FLDS" : "{:6.0f}",
                 "FLNAME" : "{:<s}",
                 "FLST" : "{:>6s}",
                 "SLTX" : " {:<6s}",
                 "SLDP" : "{:4.0f}",
                 "ID_SOIL" : "  {:<10s} ",
                 "XCRD" : "{:16.6f}", 
                 "YCRD" : "{:16.6f}", 
                 "ELEV" : "{:10.1f}",
                 "AREA" : "{:18.0f}", 
                 "SLEN" : "{:6.0f}", 
                 "FLWR" : "{:6.1f}", 
                 "SLAS" : "{:6.0f}",
                 "FLHST" : "{:>6s}", 
                 "FHDUR" : "{:6.0f}"
               }

v_fmt_soil = {"A" : "{:2.0f}", "SADAT" : "{:>6}", "SMHB" : "{:>6}", "SMPX" : "{:>6}", "SMKE" : "{:>6}",
               "SANAME" : "  {:<}", "SABL" : "{:6.0f}", "SADM" : "{:6.1f}", "SAOC" : "{:6.2f}",
               "SANI" : "{:6.2f}", "SAPHW" : "{:6.1f}", "SAPHB" : "{:6.0f}", "SAPX" : "{:6.1f}",
               "SAKE" : "{:6.1f}", "SASC" : "{:6.3f}"}

v_fmt_init = {"C" : "{:2.0f}", "PCR" : "{:>6s}", "ICDAT" : "{:>6s}", "ICRT" : "{:6.0f}", "ICND" : "{:6.0f}",
               "ICRN" : "{:6.0f}", "ICRE" : "{:6.0f}", "ICWD" : "{:6.0f}", "ICRES" : "{:6.0f}",
               "ICREN" : "{:6.2f}", "ICREP" : "{:6.2f}", "ICRIP" : "{:6.0f}", "ICRID" : "{:6.0f}",
               "ICNAME" : " {:<s}", "ICBL" : "{:6.0f}", "SH2O" : "{:6.3f}", "SNH4" : "{:6.2f}",
               "SNO3" : "{:6.2f}"}

v_fmt_plant = {'P' : "{:2.0f}", 'PDATE' : "{:>6s}", 'EDATE' : "{:>6s}", 'PPOP' : "{:6.1f}",
               'PPOE' : "{:6.1f}", 'PLME' : "{:>6s}", 'PLDS' : "{:>6s}", 'PLRS' : "{:6.1f}", 'PLRD' : "{:6.0f}",
               'PLDP' : "{:6.1f}", 'PLWT' : "{:6.0f}", 'PAGE' : "{:6.0f}", 'PENV' : "{:6.0f}", 'PLPH' : "{:6.0f}",
               'SPRL' : "{:6.1f}", 'PLNAME' : "                        {:<s}"}

v_fmt_irrigation = {"I" : "{:2.0f}", "EFIR" : "{:6.2f}", "IDEP" : "{:6.0f}", "ITHR" : "{:6.0f}",
               "IEPT" : "{:6.0f}", "IOFF" : "{:>6s}", "IAME" : "{:>6s}", "IAMT" : "{:6.0f}", "IRNAME" : " {:<s}", "IDATE" : "{:>6s}",
               "IROP" : "{:>6s}", "IRVAL" : "{:6.1f}"}




v_fmt_chemical = {"C" : "{:2.0f}", "CDATE" : "{:>6s}", "CHCOD" : "{:>6s}", "CHAMT" : "{:6.0f}", "CHME" : "{:>6s}",
               "CHDEP" : "{:6.0f}", "CHT" : " {:>5s}", "CHNAME" : "  {:<s}"}


v_fmt_environment =  {"E" : "{:2.0f}", "ODATE" : "{:>6s}", "EDAY" : " {:<4s}","EDAY1" : "{:<2s}", "ERAD" : "{:<4s}","ERAD1" : "{:<2s}", "EMAX" : "{:<4s}",
               "EMAX1" : "{:<2s}", "EMIN" : "{:<4s}", "EMIN1" : "{:<2s}", "ERAIN" : "{:<4s}", "ERAIN1" : "{:<2s}", "ECO2" : "{:<4s}", "ECO21" : "{:<2s}", "EDEW" : "{:<4s}",
               "EDEW1" : "{:<2s}", "EWIND" : "{:<4s}", "EWIND1" : "{:<2s}", "ENVNAME" : "{:<s}"}

v_fmt_fertilizers = {"F" : "{:2.0f}", "FDATE" : "{:>6s}", "FMCD" : "{:>6s}", "FACD" : "{:>6s}", "FDEP" : "{:6.0f}",
               "FAMN" : "{:6.0f}", "FAMP" : "{:6.0f}", "FAMK" : "{:6.0f}", "FAMC" : "{:6.0f}",
               "FAMO" : "{:6.0f}", "FOCD" : "{:>6s}", "FERNAME" : " {:<s}"}

v_fmt_harvest = {"H" : "{:2.0f}", "HDATE" : "{:>6s}", "HSTG" : "{:>6s}", "HCOM" : "{:>6s}", "HSIZE" : "{:>6s}",
               "HPC" : "{:6.0f}", "HBPC" : "{:6.0f}", "HNAME" : " {:<s}"}


v_fmt_residues = {"R" : "{:2.0f}", "RDATE" : "{:>6s}", "RCOD" : "{:>6s}", "RAMT" : "{:6.0f}", "RESN" : "{:6.2f}",
               "RESP" : "{:6.0f}", "RESK" : "{:6.0f}", "RINP" : "{:6.0f}", "RDEP" : "{:6.0f}", "RMET" : "{:>6s}",
               "RENAME" : " {:<s}"}

v_fmt_simulation = {"N" : "{:2.0f}", "GENERAL" : " {:<11s}", "NYERS" : "{:6.0f}", "NREPS" : "{:6.0f}",
               "START" : "{:>6s}", "SDATE" : "{:>6s}", "RSEED" : "{:6.0f}", "SNAME" : " {:<25s}",
               "SMODEL" : " {:<8s}", "MODEL" : " {:<8s}",
               "OPTIONS" : " {:<11s}", "WATER" : "{:>6s}", "NITRO" : "{:>6s}",
               "SYMBI" : "{:>6s}", "PHOSP" : "{:>6s}", "POTAS" : "{:>6s}", "DISES" : "{:>6s}", "CHEM" : "{:>6s}",
               "TILL" : "{:>6s}", "CO2" : "{:>6s}", "METHODS" : " {:<11s}", "WTHER" : "{:>6s}",
               "INCON" : "{:>6s}", "LIGHT" : "{:>6s}", "EVAPO" : "{:>6s}", "INFIL" : "{:>6s}", "PHOTO" : "{:>6s}",
               "HYDRO" : "{:>6s}", "NSWIT" : "{:6.0f}", "MESOM" : "{:>6s}", "MESEV" : "{:>6s}",
               "MESOL" : "{:6.0f}", "MANAGEMENT" : " {:<11s}", "PLANT" : "{:>6s}", "IRRIG" : "{:>6s}",
               "FERTI" : "{:>6s}", "RESID" : "{:>6s}", "HARVS" : "{:>6s}", "OUTPUTS" : " {:<11s}",
               "FNAME" : "{:>6s}", "OVVEW" : "{:>6s}", "SUMRY" : "{:>6s}", "FROPT" : "{:6.0f}",
               "GROUT" : "{:>6s}", "CAOUT" : "{:>6s}", "WAOUT" : "{:>6s}", "NIOUT" : "{:>6s}", "MIOUT" : "{:>6s}",
               "DIOUT" : "{:>6s}", "VBOSE" : "{:>6s}", "CHOUT" : "{:>6s}", "OPOUT" : "{:>6s}",
               "FMOPT" : "{:>6s}", "LONG" : "{:>6s}", "PLANTING" : " {:<11s}",
               "PFRST" : "{:>6s}", "PLAST" : "{:>6s}", "PH2OL" : "{:6.0f}", "PH2OU" : "{:6.0f}",
               "PH2OD" : "{:6.0f}", "PSTMX" : "{:6.0f}", "PSTMN" : "{:6.0f}", "IRRIGATION" : " {:<11s}",
               "IMDEP" : "{:6.0f}", "ITHRL" : "{:6.0f}", "ITHRU" : "{:6.0f}", "IROFF" : "{:>6s}",
               "IMETH" : "{:>6s}", "IRAMT" : "{:6.0f}", "IREFF" : "{:6.2f}", "NITROGEN" : " {:<11s}",
               "NMDEP" : "{:6.0f}", "NMTHR" : "{:6.2f}", "NAMNT" : "{:6.0f}", "NCODE" : "{:>6s}",
               "NAOFF" : "{:>6s}", "RESIDUES" : " {:<11s}", "RIPCN" : "{:6.0f}", "RTIME" : "{:6.0f}",
               "RIDEP" : "{:6.0f}", "HARVEST" : " {:<11s}", "HFRST" : "{:>6s}", "HLAST" : "{:>6s}",
               "HPCNP" : "{:6.0f}", "HPCNR" : "{:6.0f}",
               "SIMDATES" : " {:<11s}",
               "ENDAT" : "{:>6s}", "SDUR" : "{:8.0f}", "FODAT" : "{:8s}", "FSTRYR" : "{:8.0f}",
               "FENDYR" : "{:8.0f}", "FWFILE" : " {:<15s}", "FONAME" : "  {:<s}"}

v_fmt_tillage = {"T" : "{:2.0f}", "TDATE" : "{:>6s}", "TIMPL" : "{:>6s}", "TDEP" : "{:6.0f}", "TNAME" : " {:<s}"}


def is_leap_year(year):
    return year % 4 == 0


def format_dssat_yyddd(start_year, day):
    """A ``yyddd`` date from a year and a day that may fall outside it.

    Operations are declared relative to sowing, and the ones that precede
    it are negative, so a crop sown early in the year lands on a day below
    1 and belongs to the previous year. Only the overflow past 31 December
    used to be handled; the other direction produced a day of 0 or less and
    a date DSSAT cannot read.
    """
    year = int(start_year)
    day = int(day)
    while day > 365 + is_leap_year(year):
        day -= 365 + is_leap_year(year)
        year += 1
    while day < 1:
        year -= 1
        day += 365 + is_leap_year(year)
    return str(year)[2:4] + str(day).rjust(3, "0")





def writeBlockTreatment(dssat_tableName, idSim, modelDictionary_Connection, master_input_connection):
    fileContent = ""
    
    fetchAllQuery  = """Select SimUnitList.idsim, SoilTillPolicy.SoilTillPolicyCode, OrganicFertilizationPolicy.OFertiPolicyCode, CropManagement.IrrigationPolicyCode, CropManagement.InoFertiPolicyCode 
        From OrganicFertilizationPolicy INNER Join (SoilTillPolicy INNER Join (CropManagement INNER Join SimUnitList 
        On CropManagement.idMangt = SimUnitList.idMangt) ON SoilTillPolicy.SoilTillPolicyCode = CropManagement.SoilTillPolicyCode) 
        ON OrganicFertilizationPolicy.OFertiPolicyCode = CropManagement.OFertiPolicyCode Where IdSim='%s'""" % (idSim)
    
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    siteColumnsHeader = ["@N", "R", "O", "C", "TNAME....................", "CU", "FL", "SA", "IC", "MP", "MI", "MF", "MR", "MC", "MT", "ME", "MH", "SM"]
    fileContent += "\n"
    fileContent += "*TREATMENTS                        -------------FACTOR LEVELS------------\n"
    fileContent += " ".join(siteColumnsHeader) + "\n"
    storeNumMaxSimu = 0
    rw = DT[DT["Champ"] == "TRTNO"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["N"].format(float(Dv))
    rw = DT[DT["Champ"] == "ROTNO"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["R"].format(float(Dv))
    rw = DT[DT["Champ"] == "ROTOPT"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["O"].format(float(Dv))
    rw = DT[DT["Champ"] == "CRPNO"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["C"].format(float(Dv)) + " "
    rw = DT[DT["Champ"] == "TITLET"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["TNAME"].format(Dv)
    rw = DT[DT["Champ"] == "LNCU"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["CU"].format(float(Dv))
    rw = DT[DT["Champ"] == "LNFLD"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["FL"].format(float(Dv))
    rw = DT[DT["Champ"] == "LNSA"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["SA"].format(float(Dv))
    rw = DT[DT["Champ"] == "LNIC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["IC"].format(float(Dv))
    rw = DT[DT["Champ"] == "LNPLT"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["MP"].format(float(Dv))
    #rw = DT[DT["Champ"] == "LNIR"]  ######################### It depends on the context
    #Dv = rw["dv"].values[0]
    #fileContent += v_fmt_treat["MI"].format(float(Dv))
    if dataTable["IrrigationPolicyCode"].values[0] == "0":
        fileContent += v_fmt_treat["MI"].format(0)
    else:
        fileContent += v_fmt_treat["MI"].format(1)
    #rw = DT[DT["Champ"] == "LNFER"] ######################### It depends on the context
    #Dv = rw["dv"].values[0]
    #fileContent += v_fmt_treat["MF"].format(float(Dv))
    if dataTable["InoFertiPolicyCode"].values[0] == "0":
        fileContent += v_fmt_treat["MF"].format(0)
    else:
        fileContent += v_fmt_treat["MF"].format(1)
    if dataTable["OFertiPolicyCode"].values[0] == "0":
        fileContent += v_fmt_treat["MR"].format(0)
    else:
        fileContent += v_fmt_treat["MR"].format(1)
    #rw = DT[DT["Champ"] == "LNCHE"]                #### No chemical application
    #Dv = rw["dv"].values[0]
    #fileContent += v_fmt_treat["MC"].format(float(Dv))
    fileContent += v_fmt_treat["MC"].format(0)
    if dataTable["SoilTillPolicyCode"].values[0] == "0":
        fileContent += v_fmt_treat["MT"].format(0)
    else:
        fileContent += v_fmt_treat["MT"].format(1)
    #rw = DT[DT["Champ"] == "LNENV"]
    #Dv = rw["dv"].values[0]
    #fileContent += v_fmt_treat["ME"].format(float(Dv))  #### No environmental modification
    fileContent += v_fmt_treat["ME"].format(0)
    rw = DT[DT["Champ"] == "LNHAR"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["MH"].format(float(Dv))
    rw = DT[DT["Champ"] == "LNSIM"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_treat["SM"].format(float(Dv))
    fileContent += "\n"
    return fileContent


def writeBlockCultivar(dssat_tableName, idMangt, modelDictionary_Connection, master_input_connection):
    fileContent = ""
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fetchAllQuery  = "SELECT CropManagement.idMangt, ListCultivars.CodCultivar, ListCultivars.IdcultivarDssat, ListCultOption.CG From ListCultOption INNER JOIN (ListCultivars INNER Join CropManagement On ListCultivars.IdCultivar = CropManagement.Idcultivar) On ListCultOption.CodePSpecies = ListCultivars.CodePSpecies Where Idmangt ='%s';"%(idMangt)
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    siteColumnsHeader = ["@C", "CR", "INGENO", "CNAME"]
    fileContent += "\n"
    fileContent += "*CULTIVARS\n"
    fileContent += " ".join(siteColumnsHeader) + "\n"
    rw = DT[DT["Champ"] == "LNCU"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_cultivars["C"].format(float(Dv))
    fileContent += v_fmt_cultivars["CR"].format(dataTable["CG"].values[0])
    fileContent += v_fmt_cultivars["INGENO"].format(dataTable["IdcultivarDssat"].values[0])
    fileContent += " "
    fileContent += v_fmt_cultivars["CNAME"].format(dataTable["CodCultivar"].values[0]) + "\n"
    return fileContent
    


#: Where the field's position comes from: ``Coordinates`` of the point the
#: simulation runs at.
_FIELD_POSITION = """
    SELECT Coordinates.latitudeDD, Coordinates.longitudeDD,
           Coordinates.altitude
    FROM SimUnitList
    JOIN Coordinates ON Coordinates.idPoint = SimUnitList.idPoint
    WHERE SimUnitList.idsim = ?
"""


def measured_position(position, champ, DT):
    """The point's own value for ``champ``, else the dictionary default."""
    if position is not None:
        value = position.get(champ)
        if value is not None and not pd.isna(value):
            return float(value)
    return float(DT[DT["Champ"] == champ]["dv"].values[0])


def field_position(master_input_connection, idSim):
    """The latitude, longitude and elevation of a simulation's point.

    ``None`` when there is no connection or no row, which leaves the
    dictionary defaults in place -- what every caller used to get.
    """
    if master_input_connection is None or idSim is None:
        return None
    found = master_input_connection.execute(
        _FIELD_POSITION, (idSim,)
    ).fetchone()
    if found is None:
        return None
    latitude, longitude, altitude = found
    return {"YCRD": latitude, "XCRD": longitude, "ELEV": altitude}


def writeBlockField(
    dssat_tableName, dssat_tableId, idMangt, modelDictionary_Connection,
    position=None,
):
    """``*FIELDS``: the station, the soil and the field's own position.

    ``XCRD``, ``YCRD`` and ``ELEV`` used to come from the ModelsDictionary
    for every simulation ever generated -- longitude 1.0, latitude 0.0,
    elevation 0.0 -- because this writer had no connection and the
    coordinates live in ``Coordinates``. DSSAT reports them, and an
    experiment at Piracicaba came out on the equator at longitude 1. The
    round trip is what showed it: the original run reported ``LONG
    -47.250`` and the regenerated one ``1.000000``.

    ``position`` is the point's own, and a missing value still falls back
    to the dictionary.
    """
    fileContent = ""
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource], [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    siteColumnsHeader = ["@L", "ID_FIELD", "WSTA....", " FLSA", " FLOB", " FLDT", " FLDD", " FLDS", " FLST", "SLTX ", "SLDP ", "ID_SOIL   ", "FLNAME"]
    siteColumnsHeader2 = ["@L", "...........XCRD", "...........YCRD", ".....ELEV", ".............AREA", ".SLEN", ".FLWR", ".SLAS", "FLHST", "FHDUR"]
    fileContent += "\n"
    fileContent += "*FIELDS\n"
    fileContent += " ".join(siteColumnsHeader) + "\n"
    rw = DT[DT["Champ"] == "FL"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["L"].format(float(Dv))
    rw = DT[DT["Champ"] == "ID_FIELD"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["ID_FIELD"].format(Dv)
    fileContent += v_fmt_fields["WSTA"].format(idMangt[0:4].upper())
    rw = DT[DT["Champ"] == "FLSA"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["FLSA"].format(Dv)
    rw = DT[DT["Champ"] == "FLOB"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["FLOB"].format(float(Dv))
    rw = DT[DT["Champ"] == "FLDT"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["FLDT"].format(Dv)
    rw = DT[DT["Champ"] == "FLDD"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["FLDD"].format(float(Dv))
    rw = DT[DT["Champ"] == "FLDS"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["FLDS"].format(float(Dv))
    rw = DT[DT["Champ"] == "FLST"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["FLST"].format(Dv)
    rw = DT[DT["Champ"] == "SLTX"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["SLTX"].format(Dv)
    rw = DT[DT["Champ"] == "SLDP"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["SLDP"].format(float(Dv))
    fileContent += v_fmt_fields["ID_SOIL"].format("XX" + idMangt[0:4] + "0101")
    rw = DT[DT["Champ"] == "FLNAME"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["FLNAME"].format(Dv) + "\n"
    fileContent += " ".join(siteColumnsHeader2) + "\n"
    rw = DT[DT["Champ"] == "FL"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["L"].format(float(Dv))
    fileContent += v_fmt_fields["XCRD"].format(
        measured_position(position, "XCRD", DT)
    )
    fileContent += v_fmt_fields["YCRD"].format(
        measured_position(position, "YCRD", DT)
    )
    fileContent += v_fmt_fields["ELEV"].format(
        measured_position(position, "ELEV", DT)
    )
    rw = DT[DT["Champ"] == "AREA"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["AREA"].format(float(Dv))
    rw = DT[DT["Champ"] == "SLEN"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["SLEN"].format(float(Dv))
    rw = DT[DT["Champ"] == "FLWR"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["FLWR"].format(float(Dv))
    rw = DT[DT["Champ"] == "SLAS"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["SLAS"].format(float(Dv))
    rw = DT[DT["Champ"] == "FLHST"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["FLHST"].format(Dv)
    rw = DT[DT["Champ"] == "FHDUR"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_fields["FHDUR"].format(float(Dv)) + "\n"
    return fileContent
    
    
def writeBlockSoilAnalysis(dssat_tableName, dssat_tableId, modelDictionary_Connection):
    fileContent = ""
    dssat_queryRead  = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    siteColumnsHeader = ["@A", "SADAT", " SMHB", " SMPX", " SMKE", " SANAME"]
    fileContent += "\n"
    fileContent += "*SOIL ANALYSIS\n"
    fileContent += " ".join(siteColumnsHeader) + "\n"
    rw = DT[DT["Champ"] == "LNSA"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_soil["A"].format(float(Dv))
    rw = DT[DT["Champ"] == "SADAT"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_soil["SADAT"].format(Dv.strip())
    rw = DT[DT["Champ"] == "SMHB"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_soil["SMHB"].format(Dv.strip())
    rw = DT[DT["Champ"] == "SMPX"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_soil["SMPX"].format(Dv.strip())
    rw = DT[DT["Champ"] == "SMKE"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_soil["SMKE"].format(Dv.strip())
    rw = DT[DT["Champ"] == "SANAME"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_soil["SANAME"].format(Dv.strip()) + "\n"
    dssat_tableName = "dssat_x_soil_analysis_data"
    fileContent += writeBlockSoilAnalysisData(dssat_tableName, modelDictionary_Connection)
    return fileContent
    
    

def writeBlockSoilAnalysisData(dssat_tableName, Connection):
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, Connection)
    siteColumnsHeader = "@A  SABL  SADM  SAOC  SANI SAPHW SAPHB  SAPX  SAKE  SASC"
    fileContent = ""
    fileContent += siteColumnsHeader + "\n"
    rw = DT[DT["Champ"] == "LNSA"]
    Dv = rw["dv"].values[0]
    if float(Dv) == -99: fileContent += format(-99, "6.0f")
    else: fileContent += v_fmt_soil["A"].format(float(Dv))
    rw = DT[DT["Champ"] == "SABL"]
    Dv = rw["dv"].values[0]
    if float(Dv) == -99: fileContent += format(-99, "6.0f")
    else: fileContent += v_fmt_soil["SABL"].format(float(Dv))
    rw = DT[DT["Champ"] == "SADM"]
    Dv = rw["dv"].values[0]
    if float(Dv) == -99: fileContent += format(-99, "6.0f")
    else: fileContent += v_fmt_soil["SADM"].format(float(Dv))
    rw = DT[DT["Champ"] == "SAOC"]
    Dv = rw["dv"].values[0]
    if float(Dv) == -99: fileContent += format(-99, "6.0f")
    else: fileContent += v_fmt_soil["SAOC"].format(float(Dv))
    rw = DT[DT["Champ"] == "SANI"]
    Dv = rw["dv"].values[0]
    if float(Dv) == -99: fileContent += format(-99, "6.0f")
    else: fileContent += v_fmt_soil["SANI"].format(float(Dv))
    rw = DT[DT["Champ"] == "SAPHW"]
    Dv = rw["dv"].values[0]
    if float(Dv) == -99: fileContent += format(-99, "6.0f")
    else: fileContent += v_fmt_soil["SAPHW"].format(float(Dv))
    rw = DT[DT["Champ"] == "SAPHB"]
    Dv = rw["dv"].values[0]
    if float(Dv) == -99: fileContent += format(-99, "6.0f")
    else: fileContent += v_fmt_soil["SAPHB"].format(float(Dv))
    rw = DT[DT["Champ"] == "SAPX"]
    Dv = rw["dv"].values[0]
    if float(Dv) == -99: fileContent += format(-99, "6.0f")
    else: fileContent += v_fmt_soil["SAPX"].format(float(Dv))
    rw = DT[DT["Champ"] == "SAKE"]
    Dv = rw["dv"].values[0]
    if float(Dv) == -99: fileContent += format(-99, "6.0f")
    else: fileContent += v_fmt_soil["SAKE"].format(float(Dv))
    rw = DT[DT["Champ"] == "SASC"]
    Dv = rw["dv"].values[0]
    if float(Dv) == -99: fileContent += format(-99, "6.0f") + '\n'
    else: fileContent += v_fmt_soil["SASC"].format(float(Dv)) + "\n"
    return fileContent


def writeBlockInitialCondition(
    dssat_tableName,
    idSim,
    modelDictionary_Connection,
    master_input_connection,
    parameter_resolver=None,
):
    fileContent = ""
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fetchAllQuery = "Select SimUnitList.idsim, SimUnitList.idIni, SimUnitList.StartYear, SimUnitList.StartDay,CropManagement.SowingDate, ListCultOption.PRCROP FROM (ListCultOption INNER JOIN (ListCultivars INNER JOIN CropManagement ON ListCultivars.IdCultivar = CropManagement.Idcultivar) ON ListCultOption.CodePSpecies = ListCultivars.CodePSpecies) INNER JOIN SimUnitList ON CropManagement.idMangt = SimUnitList.idMangt Where IdSim ='%s';"%(idSim)
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    siteColumnsHeader = "@C   PCR ICDAT  ICRT  ICND  ICRN  ICRE  ICWD ICRES ICREN ICREP ICRIP ICRID ICNAME"
    fileContent += "\n"
    fileContent += "*INITIAL CONDITIONS\n"
    fileContent += siteColumnsHeader + "\n"
    # idIni names the set of initial conditions, which is the grain an
    # InitialConditionsParameterOverrides row is keyed by.
    idIni = dataTable["idIni"].values[0] if "idIni" in dataTable else None

    def initial(champ, value):
        return initial_condition_parameter(
            parameter_resolver, idIni, champ, value
        )

    def from_dictionary(champ):
        return initial(champ, DT[DT["Champ"] == champ]["dv"].values[0])

    fileContent += v_fmt_init["C"].format(float(from_dictionary("LNIC")))
    # PCR and ICDAT are data here, not defaults: the previous crop comes
    # from ListCultOption and the date from the simulation's own start. An
    # override of PRCROP or IDAYIC wins over that value, which is what an
    # imported experiment needs -- BRPI0202 declares both.
    fileContent += v_fmt_init["PCR"].format(
        initial("PRCROP", dataTable["PRCROP"].values[0])
    )
    s = str(dataTable["StartYear"].values[0])[2:4] + format(dataTable["StartDay"].values[0], "03.0f")
    fileContent += v_fmt_init["ICDAT"].format(dssat_yyddd(initial("IDAYIC", s)))
    fileContent += v_fmt_init["ICRT"].format(float(from_dictionary("WRESR")))
    fileContent += v_fmt_init["ICND"].format(float(from_dictionary("WRESND")))
    fileContent += v_fmt_init["ICRN"].format(float(from_dictionary("EFINOC")))
    fileContent += v_fmt_init["ICRE"].format(float(from_dictionary("EFNFIX")))
    fileContent += v_fmt_init["ICWD"].format(float(from_dictionary("ICWD")))
    fileContent += v_fmt_init["ICRES"].format(float(from_dictionary("ICRES")))
    Dv = from_dictionary("ICREN")
    if float(Dv) == -99: fileContent += format(-99, "6.0f")
    else: fileContent += v_fmt_init["ICREN"].format(float(Dv))
    Dv = from_dictionary("ICREP")
    if float(Dv) == -99: fileContent += format(-99, "6.0f")
    else: fileContent += v_fmt_init["ICREP"].format(float(Dv))
    fileContent += v_fmt_init["ICRIP"].format(float(from_dictionary("ICRIP")))
    fileContent += v_fmt_init["ICRID"].format(float(from_dictionary("ICRID")))
    fileContent += v_fmt_init["ICNAME"].format(
        from_dictionary("ICNAME")
    ) + "\n"
    dssat_tableName = "dssat_x_initial_condition_data"
    fileContent += writeBlockInitialConditionData(
        dssat_tableName,
        idSim,
        modelDictionary_Connection,
        master_input_connection,
        parameter_resolver,
    )
    return fileContent

 

def initial_water_content(slll, sdul, available_water_percent):
    """Interpolate SH2O between the effective DSSAT lower and upper limits."""
    fraction = float(available_water_percent) / 100.0
    return float(slll) + fraction * (float(sdul) - float(slll))


#: The per-layer initial conditions of a simulation, if it has any.
_INITIAL_LAYERS = """
    SELECT InitialConditionsLayers.NumLayer,
           InitialConditionsLayers.Ldown,
           InitialConditionsLayers.WStockinit,
           InitialConditionsLayers.Ninit,
           InitialConditionsLayers.NH4initf
    FROM InitialConditionsLayers
    JOIN SimUnitList
         ON SimUnitList.idIni = InitialConditionsLayers.idIni
    WHERE SimUnitList.idsim = ?
    ORDER BY InitialConditionsLayers.NumLayer
"""


def initial_condition_layers(master_input_connection, idsim):
    """The rows of ``InitialConditionsLayers`` for this simulation.

    Empty when the simulation has none, which every database had until an
    import wrote some: this writer read ``InitialConditions`` alone and
    applied its one water content to every soil layer. A profile wet at
    the top and drier below came out uniform -- 0.254, 0.264, 0.256 where
    the experiment said 0.25, 0.25, 0.26 -- and the water balance moved
    with it, 26 mm of soil evaporation over a season.
    """
    if master_input_connection is None or idsim is None:
        return []
    try:
        rows = master_input_connection.execute(
            _INITIAL_LAYERS, (idsim,)
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    return [
        {
            "NumLayer": row[0], "Ldown": row[1], "WStockinit": row[2],
            "Ninit": row[3], "NH4initf": row[4],
        }
        for row in rows
    ]


def initial_at(layers, depth):
    """The initial-conditions layer holding ``depth``, or ``None``.

    Matched by depth rather than by index, because the initial conditions
    and the soil are layered separately and need not line up -- which is
    what a reader of the two does.
    """
    if not layers or depth is None:
        return None
    for layer in layers:
        bottom = layer.get("Ldown")
        if bottom is not None and float(bottom) >= float(depth):
            return layer
    return layers[-1]


def writeBlockInitialConditionData(
    dssat_tableName,
    idsim,
    Connection,
    MI_Connection,
    parameter_resolver=None,
):
    dssat_queryRead  = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, Connection)
    siteColumnsHeader = "@C  ICBL  SH2O  SNH4  SNO3"
    fetchAllQuery  = """SELECT DISTINCT Soil.IdSoil AS 'Soil.IdSoil',
                Soil.Wwp AS 'Soil.Wwp', Soil.Wfc AS 'Soil.Wfc',
                Soil.cf AS 'Soil.cf', Soil.bd as 'soil.bd', Soil.*,
                SoilLayers.Wwp AS 'SoilLayers.Wwp', SoilLayers.Wfc AS 'SoilLayers.Wfc',
                SoilLayers.cf AS 'SoilLayers.cf', SoilLayers.*,
                InitialConditions.* FROM InitialConditions INNER JOIN 
                ((Soil INNER JOIN SimUnitList ON Lower(Soil.IdSoil) = Lower(SimUnitList.idsoil)) LEFT JOIN SoilLayers ON Lower(Soil.IdSoil) = Lower(SoilLayers.idsoil))
                ON InitialConditions.idIni = SimUnitList.idIni Where IdSim ='%s' Order by NumLayer;"""%(idsim)
    dataTable = pd.read_sql_query(fetchAllQuery, MI_Connection)
    initial_layers = initial_condition_layers(MI_Connection, idsim)
    fileContent = ""
    fileContent += siteColumnsHeader + "\n"
    has_nh4initf = "NH4initf" in dataTable.columns
    simple = dataTable["SoilOption"].values[0].lower() == "simple"
    layer_count = 1 if simple else dataTable.shape[0]
    id_soil = dataTable["Soil.IdSoil"].values[0]
    layer_parameters = None
    if parameter_resolver is not None:
        layer_parameters = parameter_resolver.resolve_layers(
            "dssat", LAYER_TABLE, id_soil, layer_count
        )

    def sh2o(row_index, layer_number, wwp, wfc):
        layer_cf = dataTable["SoilLayers.cf"].values[row_index]
        shared_cf = (
            layer_cf
            if not simple and pd.notna(layer_cf)
            else dataTable["Soil.cf"].values[row_index]
        )
        fine_earth = fine_earth_fraction(shared_cf)
        slll = float(wwp) / 100.0 * fine_earth
        sdul = float(wfc) / 100.0 * fine_earth
        if parameter_resolver is not None:
            parameters = layer_parameters[layer_number - 1]
            if parameter_resolver.has_override(
                "dssat", LAYER_TABLE, "slcf", id_soil, layer=layer_number
            ):
                fine_earth = fine_earth_fraction(parameters["slcf"])
                slll = float(wwp) / 100.0 * fine_earth
                sdul = float(wfc) / 100.0 * fine_earth
            if parameter_resolver.has_override(
                "dssat", LAYER_TABLE, "slll", id_soil, layer=layer_number
            ):
                slll = float(parameters["slll"])
            if parameter_resolver.has_override(
                "dssat", LAYER_TABLE, "sdul", id_soil, layer=layer_number
            ):
                sdul = float(parameters["sdul"])
        # The layer's own water content when the database has one, and
        # the set's single value when it does not.
        layer = initial_at(initial_layers, dataTable["Ldown"].values[row_index]
                           if "Ldown" in dataTable else None)
        available = (
            layer["WStockinit"] if layer is not None
            and layer.get("WStockinit") is not None
            else dataTable["WStockinit"].values[row_index]
        )
        return initial_water_content(slll, sdul, available)

    if simple:
        for i in range(2):
            rw = DT[DT["Champ"] == "LNIC"]
            Dv = rw["dv"].values[0]
            fileContent += v_fmt_init["C"].format(float(Dv))
            if i == 0:
                fileContent += v_fmt_init["ICBL"].format(30.0)
            else:
                fileContent += v_fmt_init["ICBL"].format(dataTable["SoilTotalDepth"].values[0])
            fileContent += v_fmt_init["SH2O"].format(sh2o(
                0, 1, dataTable["Soil.Wwp"].values[0],
                dataTable["Soil.Wfc"].values[0],
            ))
            rw = DT[DT["Champ"] == "INH4"]
            Dv = rw["dv"].values[0]
            # fileContent.Append(FormatNumber(10 * dataTable.Rows(0).Item("NH4init") / (dataTable.Rows(0).Item("soil.bd") * dataTable.Rows(0).Item("SoilTotalDepth")), 2).ToString.PadLeft(5))
            if has_nh4initf and pd.notna(dataTable["NH4initf"].values[0]):
                fileContent += v_fmt_init["SNH4"].format(10 * dataTable["NH4initf"].values[0] / (dataTable["soil.bd"].values[0] * dataTable["SoilTotalDepth"].values[0]))
            else:
                fileContent += v_fmt_init["SNH4"].format(float(Dv))
            fileContent += v_fmt_init["SNO3"].format(10 * dataTable["Ninit"].values[0] / (dataTable["soil.bd"].values[0] * dataTable["SoilTotalDepth"].values[0]))
            fileContent += "\n"
    else:
        for i in range(dataTable.shape[0]):
            rw = DT[DT["Champ"] == "LNIC"]
            Dv = rw["dv"].values[0]
            fileContent += v_fmt_init["C"].format(float(Dv))
            fileContent += v_fmt_init["ICBL"].format(dataTable["Ldown"].values[i])
            fileContent += v_fmt_init["SH2O"].format(sh2o(
                i, i + 1, dataTable["SoilLayers.Wwp"].values[i],
                dataTable["SoilLayers.Wfc"].values[i],
            ))
            rw = DT[DT["Champ"] == "INH4"]
            Dv = rw["dv"].values[0]
            if has_nh4initf and pd.notna(dataTable["NH4initf"].values[i]):
                fileContent += v_fmt_init["SNH4"].format(10 * dataTable["NH4initf"].values[i] / (dataTable["soil.bd"].values[i] * dataTable["SoilTotalDepth"].values[i]))
            else:
                fileContent += v_fmt_init["SNH4"].format(float(Dv))
            fileContent += v_fmt_init["SNO3"].format(10 * dataTable["Ninit"].values[i] / (dataTable["soil.bd"].values[i] * dataTable["SoilTotalDepth"].values[i]), ".2f").rjust(5)
            fileContent += "\n"
    return fileContent
    


def writeBlockPlantingDetail(
    dssat_tableName, idSim, modelDictionary_Connection,
    master_input_connection, overrides=None,
):
    fileContent = ""
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fetchAllQuery = "SELECT SimUnitList.idsim,  SimUnitList.StartYear, CropManagement.sdens, CropManagement.sowingdate FROM CropManagement INNER JOIN SimUnitList ON CropManagement.idMangt = SimUnitList.idMangt Where IdSim ='%s';"%(idSim)
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    siteColumnsHeader = "@P PDATE EDATE  PPOP  PPOE  PLME  PLDS  PLRS  PLRD  PLDP  PLWT  PAGE  PENV  PLPH  SPRL                        PLNAME"
    fileContent += "\n"
    fileContent += "*PLANTING DETAILS\n"
    fileContent += siteColumnsHeader + "\n"
    # A season with no sowing date declares no planting: a fallow
    # component of a rotation, which DSSAT writes as MP = 0 in the
    # treatment vector. The section is left with its ruler and no data
    # line, which is what section_has_data() reads to set that pointer to
    # zero. Without this the writer compared None to 365 and raised.
    if pd.isna(dataTable["sowingdate"].values[0]):
        return fileContent
    Dv = dictionary_or_override(DT, overrides, "LNPLT")
    fileContent += v_fmt_plant["P"].format(float(Dv))
    if dataTable["StartYear"].values[0] % 4 == 0:
        Bissext = 1
    else:
        Bissext = 0
        
    if dataTable["sowingdate"].values[0] > 365 + Bissext:
        fileContent += v_fmt_plant["PDATE"].format(str(dataTable["StartYear"].values[0] + 1)[2:4] + str(dataTable["sowingdate"].values[0] - 365 - Bissext).rjust(3, "0"))
    else:
        fileContent += v_fmt_plant["PDATE"].format(str(dataTable["StartYear"].values[0])[2:4] + str(dataTable["sowingdate"].values[0]).rjust(3, "0"))
    Dv = dictionary_or_override(DT, overrides, "IEMRG")
    fileContent += v_fmt_plant["EDATE"].format(Dv)
    # PPOP is the population at seeding, which is what sdens declares.
    fileContent += v_fmt_plant["PPOP"].format(dataTable["sdens"].values[0])
    # PPOE is the population at emergence, a different measurement: the
    # ModelsDictionary distinguishes them, PLANTS at seeding and PLTPOP at
    # emergence, and this writer used to put sdens in both. An override of
    # PLTPOP now carries it -- BRPI0202 sows 7 and gets 5 up, a stand 29%
    # smaller, which a round trip cannot paper over.
    #
    # Without an override it stays sdens rather than falling back on the
    # dictionary's 6.7: that constant ignores the sowing density altogether,
    # so a soil sown at 10 would still emerge at 6.7. sdens is the better
    # estimate of a stand nobody measured, and keeps every existing run
    # unchanged.
    emerged = dataTable["sdens"].values[0]
    if overrides and "pltpop" in overrides:
        emerged = overrides["pltpop"]
    fileContent += v_fmt_plant["PPOE"].format(float(emerged))
    Dv = dictionary_or_override(DT, overrides, "PLME")
    fileContent += v_fmt_plant["PLME"].format(Dv)
    rw = DT[DT["Champ"] == "PLDS"]  
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_plant["PLDS"].format(Dv)
    Dv = dictionary_or_override(DT, overrides, "ROWSPC")
    fileContent += v_fmt_plant["PLRS"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "AZIR")
    fileContent += v_fmt_plant["PLRD"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "SDEPHT")
    fileContent += v_fmt_plant["PLDP"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "SDWTPL")
    fileContent += v_fmt_plant["PLWT"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "SDAGE")
    fileContent += v_fmt_plant["PAGE"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "ATEMP")
    fileContent += v_fmt_plant["PENV"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "PLPH")
    fileContent += v_fmt_plant["PLPH"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "SPRLAP")
    fileContent += v_fmt_plant["SPRL"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "PLNAME")
    fileContent += v_fmt_plant["PLNAME"].format(Dv) + "\n"
    return fileContent


def writeBlockIrrigationWater(
    dssat_tableName, dssat_tableId, modelDictionary_Connection, idSim=None,
    master_input_connection=None, Dv_irri=None, parameter_resolver=None,
):
    fileContent = ""
    dssat_queryRead  = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    siteColumnsHeader = "@I  EFIR  IDEP  ITHR  IEPT  IOFF  IAME  IAMT IRNAME"
    fileContent += "\n"
    fileContent += "*IRRIGATION AND WATER MANAGEMENT\n"
    fileContent += siteColumnsHeader + "\n"
    rw = DT[DT["Champ"] == "LNIR"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_irrigation["I"].format(float(Dv))
    rw = DT[DT["Champ"] == "EFFIRX"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_irrigation["EFIR"].format(float(Dv))
    rw = DT[DT["Champ"] == "DSOILX"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_irrigation["IDEP"].format(float(Dv))
    rw = DT[DT["Champ"] == "THETCX"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_irrigation["ITHR"].format(float(Dv))
    rw = DT[DT["Champ"] == "IEPTX"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_irrigation["IEPT"].format(float(Dv))
    rw = DT[DT["Champ"] == "IOFFX"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_irrigation["IOFF"].format(Dv)
    rw = DT[DT["Champ"] == "IAMEX"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_irrigation["IAME"].format(Dv)
    rw = DT[DT["Champ"] == "AIRAMX"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_irrigation["IAMT"].format(float(Dv))
    rw = DT[DT["Champ"] == "IRNAME"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_irrigation["IRNAME"].format(Dv) + "\n"
    dssat_tableName = "dssat_x_irrigation_water_data"
    fileContent += writeBlockIrrigationWaterData(
        dssat_tableName, modelDictionary_Connection, idSim,
        master_input_connection, Dv_irri, parameter_resolver,
    )
    return fileContent


#: The declared irrigations of one simulation, in order. CropManagement is
#: restricted to a single season by the successive converter, and standard
#: mode refuses a rotation, so this joins without multiplying rows.
_IRRIGATIONS = """
    SELECT SimUnitList.StartYear, CropManagement.sowingdate,
           IrrigationFOperations.idIrrigation,
           IrrigationFOperations.IrrigationNumber,
           IrrigationFOperations.DIrrigation,
           IrrigationFOperations.IrrigationAmount
    FROM IrrigationFOperations
    JOIN CropManagement
         ON CropManagement.IrrigationPolicyCode
            = IrrigationFOperations.IrrigationPolicyCode
    JOIN SimUnitList ON CropManagement.idMangt = SimUnitList.idMangt
    WHERE SimUnitList.idsim = ?
    ORDER BY IrrigationFOperations.IrrigationNumber
"""


def writeBlockIrrigationWaterData(
    dssat_tableName, modelDictionary_Connection, idSim=None,
    master_input_connection=None, Dv_irri=None, parameter_resolver=None,
):
    """The dated irrigations, one line per declared operation.

    This block used to be written from the ModelsDictionary alone: a single
    line carrying IDLAPL, IRRCOD and IIRV, which are template defaults. A
    policy declaring three irrigations of 20, 30 and 30 mm came out as one
    of 27.9 mm on a date belonging to no year of the simulation, and
    nothing said so. The amounts and dates live in IrrigationFOperations,
    and are read from there now, as the fertiliser block already did.

    IRRCOD, which the file writes as IROP, is the one value here that
    belongs to the single application rather than to the policy: a
    sprinkled first watering among thirty flooded ones. It is read per
    idIrrigation from OperationParameterOverrides, and falls back to the
    dictionary default when no row names it.
    """
    fileContent = ""
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    siteColumnsHeader = "@I IDATE  IROP IRVAL"
    fileContent += siteColumnsHeader + "\n"

    level = float(DT[DT["Champ"] == "LNIR"]["dv"].values[0])
    method = DT[DT["Champ"] == "IRRCOD"]["dv"].values[0]

    if master_input_connection is None or idSim is None:
        # No database to read: keep the dictionary's single line, which is
        # what every caller used to get.
        fileContent += v_fmt_irrigation["I"].format(level)
        fileContent += v_fmt_irrigation["IDATE"].format(
            DT[DT["Champ"] == "IDLAPL"]["dv"].values[0]
        )
        fileContent += v_fmt_irrigation["IROP"].format(method)
        fileContent += v_fmt_irrigation["IRVAL"].format(
            float(DT[DT["Champ"] == "IIRV"]["dv"].values[0])
        )
        return fileContent + "\n"

    operations = pd.read_sql_query(
        _IRRIGATIONS, master_input_connection, params=(idSim,)
    )
    for index in range(operations.shape[0]):
        sowing = int(operations["sowingdate"].values[index])
        offset = int(operations["DIrrigation"].values[index])
        fileContent += v_fmt_irrigation["I"].format(level)
        if Dv_irri == "D":
            # Days after planting, as the simulation options asked.
            fileContent += v_fmt_irrigation["IDATE"].format(str(offset))
        else:
            fileContent += v_fmt_irrigation["IDATE"].format(
                format_dssat_yyddd(
                    operations["StartYear"].values[index], sowing + offset
                )
            )
        fileContent += v_fmt_irrigation["IROP"].format(
            operation_parameter(
                parameter_resolver,
                operations["idIrrigation"].values[index],
                IRRIGATION_DATA_TABLE,
                "IRRCOD",
                method,
            )
        )
        fileContent += v_fmt_irrigation["IRVAL"].format(
            float(operations["IrrigationAmount"].values[index])
        )
        fileContent += "\n"
    return fileContent
     

def measured_amount(value, DT, champ):
    """``value`` when it was measured, else the dictionary default.

    ``pd.isna`` and not ``is None``: a column holding one NULL among
    several rows comes back from pandas as a float column whose empty
    cells are NaN, and a NaN formatted into a fixed-width field becomes
    the characters ``nan`` in a number DSSAT reads by position.
    """
    if value is not None and not pd.isna(value):
        return float(value)
    return float(DT[DT["Champ"] == champ]["dv"].values[0])


def has_no_sowing_to_count_from(row_sowing, row_offset):
    """Whether an operation's date cannot be placed in the calendar.

    ``DIrrigation``, ``Dferti`` and ``DSTill`` are offsets from the
    season's sowing, so a season that declares none -- a fallow component
    of a rotation -- has nothing to add them to. The operation is left out
    rather than written at a guessed date: DSSAT itself gives a fallow no
    planting level, and an offset with no origin is not a date.

    Three writers did ``sowingdate + offset`` outright and raised
    ``unsupported operand type(s) for +: 'NoneType' and 'int'`` on the
    first imported rotation whose fallows have no sowing at all,
    ``CHWC0012.SQX``.
    """
    return pd.isna(row_sowing) or pd.isna(row_offset)


def writeBlockFertilizer(dssat_tableName, idSim, modelDictionary_Connection, master_input_connection, Dv_ferti, parameter_resolver=None):
    """The dated inorganic fertiliser applications.

    FMCD, FACD and FDEP -- the material, the placement and the depth --
    belong to the single application, not to the policy: urea broadcast
    once and ammonium sulphate banded the next time is two different
    lines. They are read per idFertInorg from OperationParameterOverrides,
    under the dictionary Champs IFTYPE, FERCOD and DFERT, and fall back to
    the dictionary default when no row names them.
    """
    fileContent = ""
    dssat_queryRead  = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fetchAllQuery  = """SELECT SimUnitList.idsim, SimUnitList.StartYear, CropManagement.Sowingdate, InorganicFOperations.IFNumber,
                InorganicFOperations.idFertInorg,
                InorganicFOperations.N, InorganicFOperations.P,
                InorganicFOperations.K, InorganicFOperations.Dferti FROM (InorganicFertilizationPolicy INNER JOIN 
                (CropManagement INNER JOIN SimUnitList ON CropManagement.idMangt = SimUnitList.idMangt) ON InorganicFertilizationPolicy.InorgFertiPolicyCode 
                = CropManagement.InoFertiPolicyCode) INNER JOIN InorganicFOperations ON InorganicFertilizationPolicy.InorgFertiPolicyCode =
                InorganicFOperations.InorgFertiPolicyCode Where Idsim ='%s' Order by InorganicFOperations.IFNumber;"""%(idSim)
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    siteColumnsHeader = "@F FDATE  FMCD  FACD  FDEP  FAMN  FAMP  FAMK  FAMC  FAMO  FOCD FERNAME"
    fileContent += "\n"
    fileContent += "*FERTILIZERS (INORGANIC)\n"
    fileContent += siteColumnsHeader + "\n"
    for i in range(dataTable.shape[0]):
        if has_no_sowing_to_count_from(
            dataTable["sowingdate"].values[i], dataTable["Dferti"].values[i]
        ):
            continue
        rw = DT[DT["Champ"] == "LNFER"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_fertilizers["F"].format(float(Dv))
        ifert = int(dataTable["sowingdate"].values[i] + dataTable["Dferti"].values[i])
        if dataTable["Dferti"].values[i] == 0: ifert += 1
        if Dv_ferti != "D":
            fileContent += v_fmt_fertilizers["FDATE"].format(format_dssat_yyddd(dataTable["StartYear"].values[i], ifert))
        elif Dv_ferti == "D":
            fileContent += v_fmt_fertilizers["FDATE"].format(str(int(dataTable["Dferti"].values[i])))
        
        operation = dataTable["idFertInorg"].values[i]

        def per_operation(champ):
            return operation_parameter(
                parameter_resolver, operation, FERTILIZER_TABLE, champ,
                DT[DT["Champ"] == champ]["dv"].values[0],
            )

        fileContent += v_fmt_fertilizers["FMCD"].format(per_operation("IFTYPE"))
        fileContent += v_fmt_fertilizers["FACD"].format(per_operation("FERCOD"))
        fileContent += v_fmt_fertilizers["FDEP"].format(
            float(per_operation("DFERT"))
        )
        # A quantity that was not measured falls back to the dictionary,
        # which is what the K line already did. The guard matters because
        # pandas turns a column with one NULL among several rows into a
        # float column whose NULL is NaN -- so `FAMP` came out as the six
        # characters `   nan` in a field DSSAT reads by position, and the
        # engine died on a floating-point exception. It cost nothing while
        # every policy had a single application.
        fileContent += v_fmt_fertilizers["FAMN"].format(
            measured_amount(dataTable["N"].values[i], DT, "ANFER")
        )
        fileContent += v_fmt_fertilizers["FAMP"].format(
            measured_amount(dataTable["P"].values[i], DT, "APFER")
        )
        fileContent += v_fmt_fertilizers["FAMK"].format(
            measured_amount(
                dataTable["K"].values[i] if "K" in dataTable else None,
                DT, "AKFER",
            )
        )
        rw = DT[DT["Champ"] == "ACFER"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_fertilizers["FAMC"].format(float(Dv))
        rw = DT[DT["Champ"] == "AOFER"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_fertilizers["FAMO"].format(float(Dv))
        rw = DT[DT["Champ"] == "FOCOD"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_fertilizers["FOCD"].format(Dv.strip())

        rw = DT[DT["Champ"] == "FERNAM"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_fertilizers["FERNAME"].format(Dv) + "\n"
    return fileContent


def writeBlockResidues(dssat_tableName, idSim, dssat_tableId, modelDictionary_Connection, master_input_connection, parameter_resolver=None):
    """The organic applications, one line per operation.

    RINP and RMET -- how much of the residue was incorporated, and by what
    method -- belong to the single application, so they are read per
    idFertOrga from OperationParameterOverrides. RCOD, RAMT, RESN, RESP and
    RDEP stay data: they come from ListResidues and OrganicFOperations.
    """
    fileContent = ""
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    # One row per organic application, and nothing else may multiply them.
    #
    # The spine is SimUnitList -> CropManagement -> OrganicFOperations.
    # SoilTillageOperations used to be joined into it, which did two
    # wrong things at once. It made a tillage policy *required*, so the
    # 304 treatments of dssat-csm-data that apply residues without
    # tilling would have exported no residues at all; and because that
    # table holds one row per pass, it multiplied the applications -- two
    # passes turned two applications into four lines, each written twice
    # with a different depth, so DSSAT would have incorporated the
    # organic matter twice. The fixture hid it by having exactly one
    # (placeholder) pass.
    #
    # The depth fallback it was there for is a correlated subquery now:
    # it cannot multiply, and it yields NULL rather than dropping the
    # row. Which pass the dictionary means by "DepthResLow of STNumber"
    # is ambiguous, so this takes the first; the dependable route is the
    # DEPRES operation override, which the import always writes and which
    # wins over this.
    #
    # ListResidues is a LEFT JOIN: an application whose TypeResidues has
    # no reference row is written with a blank RCOD, which the line
    # builder already handles, instead of vanishing.
    fetchAllQuery = """SELECT SimUnitList.idsim, SimUnitList.StartYear,
                CropManagement.sowingdate, ListResidues.idresidueDssat,
                OrganicFOperations.In_OnManure, OrganicFOperations.Qmanure,
                OrganicFOperations.Dferti, OrganicFOperations.NFerti,
                OrganicFOperations.PFerti, OrganicFOperations.OFNumber,
                OrganicFOperations.idFertOrga,
                (SELECT t.DepthResLow FROM SoilTillageOperations t
                  WHERE t.SoilTillPolicyCode = CropManagement.SoilTillPolicyCode
                  ORDER BY t.STNumber LIMIT 1) AS DepthResLow
                FROM SimUnitList
                INNER JOIN CropManagement
                        ON CropManagement.idMangt = SimUnitList.idMangt
                INNER JOIN OrganicFOperations
                        ON OrganicFOperations.OFertiPolicyCode
                         = CropManagement.OFertiPolicyCode
                LEFT JOIN ListResidues
                       ON ListResidues.TypeResidues
                        = OrganicFOperations.TypeResidues
                WHERE SimUnitList.idsim = '%s'
                ORDER BY OrganicFOperations.OFNumber;"""%(idSim)
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    siteColumnsHeader = "@R RDATE  RCOD  RAMT  RESN  RESP  RESK  RINP  RDEP  RMET RENAME"
    fileContent += "\n"
    fileContent += "*RESIDUES AND ORGANIC FERTILIZER\n"
    fileContent += siteColumnsHeader + "\n"
    for i in range(dataTable.shape[0]):
        operation = dataTable["idFertOrga"].values[i]

        def per_operation(champ):
            return operation_parameter(
                parameter_resolver, operation, RESIDUE_TABLE, champ,
                DT[DT["Champ"] == champ]["dv"].values[0],
            )

        if has_no_sowing_to_count_from(
            dataTable["sowingdate"].values[i], dataTable["Dferti"].values[i]
        ):
            continue
        fileContent += v_fmt_residues["R"].format(float(per_operation("LNRES")))
        ifert = int(dataTable["sowingdate"].values[i] + dataTable["Dferti"].values[i])
        if dataTable["Dferti"].values[i] == 0: ifert += 1
        fileContent += v_fmt_residues["RDATE"].format(format_dssat_yyddd(dataTable["StartYear"].values[i], ifert))
        # This row's code, not the whole column: `if column.values:` asks
        # numpy for the truth of an array, which happens to work with a
        # single residue and raises with two -- so any management applying
        # organic matter twice could not be converted at all.
        residue_code = dataTable["idresidueDssat"].values[i]
        if pd.notna(residue_code) and str(residue_code).strip():
            fileContent += v_fmt_residues["RCOD"].format(residue_code)
        else:
            fileContent += format(" ", "6s")
        fileContent += v_fmt_residues["RAMT"].format(
            measured_amount(dataTable["Qmanure"].values[i], DT, "RESIDUE"))

        def percent(column, champ):
            """A concentration back as a percentage, or DSSAT's own marker.

            MasterInput stores a fraction; the file wants a percentage.
            A concentration the experiment never measured is NULL here --
            RESP is -99 in most of the corpus -- and multiplying that by
            100 raised a TypeError out of the export.
            """
            value = dataTable[column].values[i]
            if value is None or pd.isna(value):
                return float(DT[DT["Champ"] == champ]["dv"].values[0])
            return round(100 * float(value), 2)

        fileContent += v_fmt_residues["RESN"].format(percent("NFerti", "RESN"))
        fileContent += v_fmt_residues["RESP"].format(percent("PFerti", "RESP"))
        fileContent += v_fmt_residues["RESK"].format(
            float(per_operation("RESK"))
        )
        fileContent += v_fmt_residues["RINP"].format(
            float(per_operation("RINP"))
        )
        # The incorporation depth of an organic application. The
        # dictionary's own rule for DEPRES is "if In_OnManure is 'on' then
        # 0, else DepthResLow of the tillage pass", which is where this
        # came from -- but In_OnManure holds the strings 'in' and 'on', so
        # the test used to be `== 0` and was never true: a surface
        # application was given a tillage pass's depth. An operation
        # override wins over both, because the depth belongs to the
        # application and only an override can carry back what the
        # imported file said.
        placement = str(dataTable["In_OnManure"].values[i]).strip().casefold()
        tilled_depth = dataTable["DepthResLow"].values[i]
        if placement == "on" or pd.isna(tilled_depth):
            # On the surface, or no tillage pass to take a depth from.
            depth = 0.0
        else:
            depth = tilled_depth
        fileContent += v_fmt_residues["RDEP"].format(
            float(operation_parameter(
                parameter_resolver, operation, RESIDUE_TABLE, "DEPRES", depth,
            ))
        )
        fileContent += v_fmt_residues["RMET"].format(
            str(per_operation("RMET")).strip()
        )
        fileContent += v_fmt_residues["RENAME"].format(
            str(per_operation("RENAME")).strip()
        ) + "\n"
    return fileContent


def writeBlockChemicalApplication(dssat_tableName, dssat_tableId, modelDictionary_Connection):
    fileContent = ""
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    siteColumnsHeader = "@C CDATE CHCOD CHAMT  CHME CHDEP   CHT..CHNAME"
    fileContent += "\n"
    fileContent += "*CHEMICAL APPLICATIONS\n"
    fileContent += siteColumnsHeader + "\n"
    rw = DT[DT["Champ"] == "LNCHE"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_chemical["C"].format(float(Dv))
    rw = DT[DT["Champ"] == "CDATE"]                                ###TODO: Check if the date should be extracted from the MasterInput database
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_chemical["CDATE"].format(format(int(Dv), "05"))
    rw = DT[DT["Champ"] == "CHCOD"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_chemical["CHCOD"].format(Dv.strip())
    rw = DT[DT["Champ"] == "CHAMT"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_chemical["CHAMT"].format(float(Dv))
    rw = DT[DT["Champ"] == "CHMET"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_chemical["CHME"].format(Dv.strip())
    rw = DT[DT["Champ"] == "CHDEP"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_chemical["CHDEP"].format(float(Dv))
    rw = DT[DT["Champ"] == "CHT"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_chemical["CHT"].format(Dv.strip())
    rw = DT[DT["Champ"] == "CHNAME"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_chemical["CHNAME"].format(Dv.strip()) + "\n"
    return fileContent
 

def writeBlockTillageRotation(dssat_tableName, idSim, modelDictionary_Connection, master_input_connection, parameter_resolver=None):
    """The tillage passes, one line per operation.

    TIMPL and TDEP -- the implement and the depth it works to -- are the
    operation's own, so they are read per IdTillOp from
    OperationParameterOverrides. The date comes from
    SoilTillageOperations.DSTill, as data.
    """
    fileContent = ""
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource], [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fetchAllQuery = """SELECT SimUnitList.idsim, SimUnitList.StartYear, CropManagement.sowingdate, OrganicFOperations.Qmanure, OrganicFOperations.Dferti, OrganicFOperations.NFerti, OrganicFOperations.PFerti, SoilTillageOperations.STNumber, SoilTillageOperations.DStill, SoilTillageOperations.DepthResLow,
                SoilTillageOperations.IdTillOp
                FROM SoilTillageOperations INNER JOIN ((OrganicFertilizationPolicy INNER JOIN (CropManagement INNER JOIN SimUnitList ON CropManagement.idMangt = SimUnitList.idMangt) 
                ON OrganicFertilizationPolicy.OFertiPolicyCode = CropManagement.OFertiPolicyCode) INNER JOIN OrganicFOperations ON OrganicFertilizationPolicy.OFertiPolicyCode = 
                OrganicFOperations.OFertiPolicyCode) ON SoilTillageOperations.SoilTillPolicyCode = CropManagement.SoilTillPolicyCode Where Idsim ='%s';"""%(idSim)
    fileContent += "\n"
    fileContent += "*TILLAGE AND ROTATIONS\n"
    fileContent += "@T TDATE TIMPL  TDEP TNAME\n"
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    for i in range(dataTable.shape[0]):
        operation = dataTable["IdTillOp"].values[i]

        def per_operation(champ):
            return operation_parameter(
                parameter_resolver, operation, TILLAGE_TABLE, champ,
                DT[DT["Champ"] == champ]["dv"].values[0],
            )

        if has_no_sowing_to_count_from(
            dataTable["sowingdate"].values[i], dataTable["DSTill"].values[i]
        ):
            continue
        fileContent += v_fmt_tillage["T"].format(float(per_operation("LNTIL")))
        ifert = int(dataTable["sowingdate"].values[i] + dataTable["DSTill"].values[i])
        if dataTable["StartYear"].values[i] % 4 == 0:
            Bissext = 1
        else:
            Bissext = 0
        if ifert > 365 + Bissext:
            fileContent += v_fmt_tillage["TDATE"].format(str(dataTable["StartYear"].values[i] + 1)[2:4] + str(ifert - 365 - Bissext).rjust(3, "0"))
        else:
            fileContent += v_fmt_tillage["TDATE"].format(str(dataTable["StartYear"].values[i])[2:4] + str(ifert).rjust(3, "0"))
        fileContent += v_fmt_tillage["TIMPL"].format(
            str(per_operation("TIMPL")).strip()
        )
        fileContent += v_fmt_tillage["TDEP"].format(
            float(per_operation("TDEP"))
        )
        fileContent += v_fmt_tillage["TNAME"].format(
            str(per_operation("TNAME")).strip()
        ) + "\n"
    return fileContent


def writeBlockEnvironment(dssat_tableName, dssat_tableId, modelDictionary_Connection):
    fileContent = ""
    dssat_queryRead  = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    siteColumnsHeader = "@E ODATE EDAY  ERAD  EMAX  EMIN  ERAIN ECO2  EDEW  EWIND ENVNAME"
    fileContent += "\n"
    fileContent += "*ENVIRONMENT MODIFICATIONS\n"
    fileContent += siteColumnsHeader + "\n"
    rw = DT[DT["Champ"] == "LNENV"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["E"].format(float(Dv))
    rw = DT[DT["Champ"] == "WMDATE"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ODATE"].format(format(int(Dv), "05"))
    rw = DT[DT["Champ"] == "DAYFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EDAY"].format(Dv.strip())
    rw = DT[DT["Champ"] == "DAYADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EDAY1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "RADFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ERAD"].format(Dv.strip())
    rw = DT[DT["Champ"] == "RADADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ERAD1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "TXFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EMAX"].format(Dv.strip())
    rw = DT[DT["Champ"] == "TXADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EMAX1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "TMFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EMIN"].format(Dv.strip())
    rw = DT[DT["Champ"] == "TMADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EMIN1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "PRCFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ERAIN"].format(Dv.strip())
    rw = DT[DT["Champ"] == "PRCADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ERAIN1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "CO2FAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ECO2"].format(Dv.strip())
    rw = DT[DT["Champ"] == "CO2ADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ECO21"].format(Dv.strip())
    rw = DT[DT["Champ"] == "DPTFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EDEW"].format(Dv.strip())
    rw = DT[DT["Champ"] == "DPTADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EDEW1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "WNDFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EWIND"].format(Dv.strip())
    rw = DT[DT["Champ"] == "WNDADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EWIND1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "ENVNAME"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ENVNAME"].format(Dv.strip()) + "\n"

    return fileContent


def writeBlockEnvironment(dssat_tableName, dssat_tableId, modelDictionary_Connection):
    fileContent = ""
    dssat_queryRead  = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    siteColumnsHeader = "@E ODATE EDAY  ERAD  EMAX  EMIN  ERAIN ECO2  EDEW  EWIND ENVNAME"
    fileContent += "\n"
    fileContent += "*ENVIRONMENT MODIFICATIONS\n"
    fileContent += siteColumnsHeader + "\n"
    rw = DT[DT["Champ"] == "LNENV"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["E"].format(float(Dv))
    rw = DT[DT["Champ"] == "WMDATE"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ODATE"].format(format(int(Dv), "05"))
    rw = DT[DT["Champ"] == "DAYFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EDAY"].format(Dv.strip())
    rw = DT[DT["Champ"] == "DAYADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EDAY1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "RADFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ERAD"].format(Dv.strip())
    rw = DT[DT["Champ"] == "RADADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ERAD1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "TXFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EMAX"].format(Dv.strip())
    rw = DT[DT["Champ"] == "TXADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EMAX1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "TMFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EMIN"].format(Dv.strip())
    rw = DT[DT["Champ"] == "TMADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EMIN1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "PRCFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ERAIN"].format(Dv.strip())
    rw = DT[DT["Champ"] == "PRCADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ERAIN1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "CO2FAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ECO2"].format(Dv.strip())
    rw = DT[DT["Champ"] == "CO2ADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ECO21"].format(Dv.strip())
    rw = DT[DT["Champ"] == "DPTFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EDEW"].format(Dv.strip())
    rw = DT[DT["Champ"] == "DPTADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EDEW1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "WNDFAC"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EWIND"].format(Dv.strip())
    rw = DT[DT["Champ"] == "WNDADJ"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["EWIND1"].format(Dv.strip())
    rw = DT[DT["Champ"] == "ENVNAME"]
    Dv = rw["dv"].values[0]
    fileContent += v_fmt_environment["ENVNAME"].format(Dv.strip()) + "\n"

    return fileContent


def writeBlockHarvest(dssat_tableName, idSim, dssat_tableId, modelDictionary_Connection, master_input_connection, Dv_hari, overrides=None):
    fileContent = ""
    dssat_queryRead  = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s' or [Table] = 'dssat_x_simulation_management'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    siteColumnsHeader = "@H HDATE  HSTG  HCOM HSIZE   HPC  HBPC HNAME"
    fileContent += "\n"
    fileContent += "*HARVEST DETAILS\n"
    fileContent += siteColumnsHeader + "\n"
    
    fetchAllQuery  = """SELECT SimUnitList.idsim,  SimUnitList.StartYear, SimUnitList.EndYear,SimUnitList.EndDay, CropManagement.Sowingdate, 
                CropManagement.DHarvest FROM CropManagement JOIN SimUnitList ON CropManagement.idMangt = SimUnitList.idMangt WHERE SimUnitList.idsim ='%s';"""%(idSim)

    #fetchAllQuery  = "SELECT SimUnitList.idsim, SimUnitList.EndYear,SimUnitList.EndDay FROM SimUnitList  Where Idsim ='%s';"%(idSim)
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    Dv = dictionary_or_override(DT, overrides, "LNHAR")
    fileContent += v_fmt_harvest["H"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "IHARI")
    
    # DHarvest is days from sowing -- except for a season that has no
    # sowing, where there is nothing to count from and it carries the
    # harvest's own day of year instead. A fallow component of a rotation
    # is that season: DSSAT writes it to carry the soil through the bare
    # period, and 23 of the 58 fallow seasons of dssat-csm-data declare no
    # planting level at all. The other 35 do declare one, and they go
    # through the ordinary path -- the discriminator is the missing sowing
    # and not the crop. DSSAT needs the harvest date either way: in
    # sequence mode it takes the year difference from it
    # (MgmtOps.for:130).
    sowing = dataTable["sowingdate"].values[0]
    duration = dataTable["DHarvest"].values[0]
    if pd.isna(sowing):
        iharv = int(duration)
    else:
        iharv = int(sowing + duration)
        if duration == 0:
            iharv += 1
    if Dv_hari != "D":
        fileContent += v_fmt_harvest["HDATE"].format(format_dssat_yyddd(dataTable["StartYear"].values[0], iharv))
    elif Dv_hari == "D":
        fileContent += v_fmt_harvest["HDATE"].format(str(int(dataTable["DHarvest"].values[0])))


    '''if Dv_hari == "D":
        fileContent += v_fmt_harvest["HDATE"].format(format(int( str(dataTable["EndDay"].values[0]))))
    else: fileContent += v_fmt_harvest["HDATE"].format(str(dataTable["EndYear"].values[0])[2:4] + str(dataTable["EndDay"].values[0]).rjust(3, "0"))'''
    Dv = dictionary_or_override(DT, overrides, "HTSG")
    fileContent += v_fmt_harvest["HSTG"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "HCOM")
    fileContent += v_fmt_harvest["HCOM"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "HSIZ")
    fileContent += v_fmt_harvest["HSIZE"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "HPC")
    fileContent += v_fmt_harvest["HPC"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "HBPC")
    fileContent += v_fmt_harvest["HBPC"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "HNAME")
    fileContent += v_fmt_harvest["HNAME"].format(Dv.strip()) + "\n"
    return fileContent



def writeBlockEndFile(
    idSim, modelDictionary_Connection, master_input_connection, dailyoutput,
    control_overrides=None,
):
    fileContent = ""
    storeKeyDataN = 0
    storeNumMaxSimu = 1
    dssat_queryRead  = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = 'dssat_x_simulation_management' ))";
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    rw = DT[DT["Champ"] == "IPLTI"]
    Dv_planting = rw["dv"].values[0]
    rw = DT[DT["Champ"] == "IIRRI"]
    Dv_irri = rw["dv"].values[0]
    rw = DT[DT["Champ"] == "IFERI"]
    Dv_ferti = rw["dv"].values[0]
    rw = DT[DT["Champ"] == "IHARI"]
    Dv_hari = rw["dv"].values[0]
    rw = DT[DT["Champ"] == "IRESI"]
    Dv_resi = rw["dv"].values[0]

    while storeNumMaxSimu > storeKeyDataN:
        storeKeyDataN = storeKeyDataN + 1
        dssat_tableId1 = "dssat_x_exp_id"
        # Each sub-block asks for the overrides of its own table, so a
        # CropManagementParameterOverrides row naming
        # dssat_x_simulation_management reaches HARVS and nothing else.
        overrides = control_overrides or {}
        dssat_tableName1 = "dssat_x_simulation_general"
        fileContent += writeBlockGeneral(
            dssat_tableName1, dssat_tableId1, idSim, modelDictionary_Connection,
            master_input_connection, overrides.get(dssat_tableName1),
        )
        dssat_tableName1 = "dssat_x_simulation_option"
        fileContent += writeBlockOption(
            dssat_tableName1, dssat_tableId1, idSim, modelDictionary_Connection,
            master_input_connection, overrides.get(dssat_tableName1),
        )
        dssat_tableName1 = "dssat_x_simulation_method"
        fileContent += writeBlockMethod(
            dssat_tableName1, dssat_tableId1, idSim, modelDictionary_Connection,
            overrides.get(dssat_tableName1),
        )
        dssat_tableName1 = "dssat_x_simulation_management"
        fileContent += writeBlockManagement(
            dssat_tableName1, dssat_tableId1, idSim, modelDictionary_Connection,
            overrides.get(dssat_tableName1),
        )
        dssat_tableName1 = "dssat_x_simulation_outputs"
        fileContent += writeBlockoutputs(
            dssat_tableName1, dssat_tableId1, idSim, modelDictionary_Connection,
            dailyoutput, overrides.get(dssat_tableName1),
        )
        fileContent += "\n"
        # Always written, whatever the MANAGEMENT switches say. DSSAT reads
        # the SIMULATION CONTROLS level by level, and with several levels it
        # fails on a level that has no AUTOMATIC MANAGEMENT section: error
        # 5010, key IPSIM, at the next level's GENERAL line. With a single
        # level its absence is tolerated, which is why this only surfaced
        # once a rotation needed two. DSSAT's own sequence examples carry
        # the section on every level, including ones that use none of it,
        # and the values are inert unless a switch asks for them.
        if True:
            fileContent += "@  AUTOMATIC MANAGEMENT"
            fileContent += "\n"
            dssat_tableName1 = "dssat_x_automatic_planting"
            fileContent += writeBlockAutomaticPlanting(
                dssat_tableName1, dssat_tableId1, idSim,
                modelDictionary_Connection, master_input_connection,
                control_overrides.get(dssat_tableName1)
                if control_overrides else None,
            )
            dssat_tableName1 = "dssat_x_automatic_irrigation"
            fileContent += writeBlockAutomaticIrrigation(
                dssat_tableName1, dssat_tableId1, idSim,
                modelDictionary_Connection,
                control_overrides.get(dssat_tableName1)
                if control_overrides else None,
            )
            dssat_tableName1 = "dssat_x_automatic_nitrogen"
            fileContent += writeBlockAutomaticNitrogen(
                dssat_tableName1, dssat_tableId1, idSim,
                modelDictionary_Connection,
                control_overrides.get(dssat_tableName1)
                if control_overrides else None,
            )
            dssat_tableName1 = "dssat_x_automatic_residues"
            fileContent += writeBlockAutomaticResidue(
                dssat_tableName1, dssat_tableId1, idSim,
                modelDictionary_Connection,
                control_overrides.get(dssat_tableName1)
                if control_overrides else None,
            )
            dssat_tableName1 = "dssat_x_automatic_harvest"
            fileContent += writeBlockAutomaticHarvest(
                dssat_tableName1, dssat_tableId1, idSim,
                modelDictionary_Connection, master_input_connection,
                control_overrides.get(dssat_tableName1)
                if control_overrides else None,
            )
            fileContent += "\n"
    return fileContent

def writeBlockGeneral(
    dssat_tableName, dssat_tableId, idSim, modelDictionary_Connection,
    master_input_connection, overrides=None,
):
    fileContent = ""
    siteColumnsHeader = "@N GENERAL     NYERS NREPS START SDATE RSEED SNAME.................... SMODEL"
    fileContent += siteColumnsHeader + "\n"
    fetchAllQuery  = "SELECT SimUnitList.idsim, SimUnitList.StartYear,SimUnitList.StartDay, CropManagement.Sowingdate FROM CropManagement INNER JOIN SimUnitList ON CropManagement.idMangt = SimUnitList.idMangt WHERE Idsim ='%s';"%(idSim)
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    Dv = dictionary_or_override(DT, overrides, "LNSIM")
    fileContent += v_fmt_simulation["N"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "TITCOM")
    fileContent += v_fmt_simulation["GENERAL"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "NYRS")
    fileContent += v_fmt_simulation["NYERS"].format(int(Dv.strip()))
    Dv = dictionary_or_override(DT, overrides, "NREPSQ")
    fileContent += v_fmt_simulation["NREPS"].format(int(Dv.strip()))
    Dv = dictionary_or_override(DT, overrides, "ISIMI")
    fileContent += v_fmt_simulation["START"].format(Dv.strip())
    
    if dataTable["StartYear"].values[0] % 4 == 0:
        Bissext = 1
    else:
        Bissext = 0
    if dataTable["StartDay"].values[0] > 365 + Bissext:
        fileContent += v_fmt_simulation["SDATE"].format(str(dataTable["StartYear"].values[0] + 1)[2:4] + str(dataTable["StartDay"].values[0] - 365 - Bissext).rjust(3, "0"))
    else:
        fileContent += v_fmt_simulation["SDATE"].format(str(dataTable["StartYear"].values[0])[2:4] + str(dataTable["StartDay"].values[0]).rjust(3, "0"))
    Dv = dictionary_or_override(DT, overrides, "RSEED")
    fileContent += v_fmt_simulation["RSEED"].format(int(Dv.strip()))
    Dv = dictionary_or_override(DT, overrides, "TITSIM")
    fileContent += v_fmt_simulation["SNAME"].format(Dv.strip()) + "\n"
    #rw = DT[DT["Champ"] == "CROP_MODE"]
    #Dv = rw["dv"].values[0]
    #fileContent += v_fmt_simulation["SMODEL"].format(Dv.strip()) + "\n"
    
    return fileContent

def writeBlockOption(
    dssat_tableName, dssat_tableId, idSim, modelDictionary_Connection,
    master_input_connection, overrides=None,
):
    fileContent = ""
    siteColumnsHeader = "@N OPTIONS     WATER NITRO SYMBI PHOSP POTAS DISES  CHEM  TILL   CO2"
    fetchAllQuery  = """SELECT SimUnitList.idsim, SimulationOptions.StressW_YN, SimulationOptions.StressN_YN, SimulationOptions.StressP_YN, SimulationOptions.StressK_YN
        FROM SimUnitList INNER JOIN SimulationOptions ON SimUnitList.IdOption = SimulationOptions.IdOptions Where idsim ='%s';"""%(idSim)
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    rows = dataTable.to_dict('records')
    row = rows[0]
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fileContent += siteColumnsHeader + "\n"
    Dv = dictionary_or_override(DT, overrides, "LNSIM")
    fileContent += v_fmt_simulation["N"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "TITOPT")
    fileContent += v_fmt_simulation["OPTIONS"].format(Dv.strip())
    if row["StressW_YN"]: fileContent += v_fmt_simulation["WATER"].format("Y")
    else: fileContent += v_fmt_simulation["WATER"].format("N")
    if row["StressN_YN"]: fileContent += v_fmt_simulation["NITRO"].format("Y")
    else: fileContent += v_fmt_simulation["NITRO"].format("N")
    Dv = dictionary_or_override(DT, overrides, "ISWSYM")
    fileContent += v_fmt_simulation["SYMBI"].format(Dv.strip())
    if row["StressP_YN"]: fileContent += v_fmt_simulation["PHOSP"].format("Y")
    else: fileContent += v_fmt_simulation["PHOSP"].format("N")
    if row["StressK_YN"]: fileContent += v_fmt_simulation["POTAS"].format("Y")
    else: fileContent += v_fmt_simulation["POTAS"].format("N")
    Dv = dictionary_or_override(DT, overrides, "ISWDIS")
    fileContent += v_fmt_simulation["DISES"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "ISCHEM")
    fileContent += v_fmt_simulation["CHEM"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "ISTILL")
    fileContent += v_fmt_simulation["TILL"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "ISCO2")
    fileContent += v_fmt_simulation["CO2"].format(Dv.strip()) + "\n"
    return fileContent



#: Tables whose values a user may override per crop-season, each a
#: `TargetTable` a `CropManagementParameterOverrides` row can name. The
#: five SIMULATION CONTROLS sub-blocks -- `_management` is the one carrying
#: HARVS, so a season can ask to be harvested at maturity -- and the
#: planting details, which belong to the crop-season as much as its sowing
#: date does.
#:
#: Note that an override names the ModelsDictionary `Champ`, not the DSSAT
#: column: the row spacing is `ROWSPC` and the sowing depth `SDEPHT`, which
#: the file writes as `PLRS` and `PLDP`.
OVERRIDABLE_TABLES = (
    "dssat_x_simulation_general",
    "dssat_x_simulation_option",
    "dssat_x_simulation_method",
    "dssat_x_simulation_management",
    "dssat_x_simulation_outputs",
    "dssat_x_planting_detail",
    # *HARVEST DETAILS. HPC, the share of the product taken off, changes
    # what the soil keeps, and it was the dictionary's for every
    # simulation ever generated.
    "dssat_x_harvest",
    # AUTOMATIC MANAGEMENT. Inert unless a switch of the MANAGEMENT block
    # is 'A', and read from the ModelsDictionary alone until now -- so an
    # imported experiment's planting window and harvest limits were
    # silently replaced by defaults, and no override could reach them.
    "dssat_x_automatic_planting",
    "dssat_x_automatic_irrigation",
    "dssat_x_automatic_nitrogen",
    "dssat_x_automatic_residues",
    "dssat_x_automatic_harvest",
)


def crop_season_overrides(parameter_resolver, idMangt, season_order, plant_order):
    """Per-crop-season overrides, by target table.

    Returns ``{table: {parameter: value}}`` for every table of
    :data:`OVERRIDABLE_TABLES`, holding **only the parameters a
    CropManagementParameterOverrides row actually names** -- not the
    dictionary defaults merged in, which would make every parameter look
    overridden and take a caller's fallback away from it. A table that was
    not prefetched is absent.

    Resolved against a resolver prefetched in the parent process: a loky
    worker re-imports the package and would see only the model defaults.
    """
    if parameter_resolver is None:
        return {}
    resolved = {}
    for table in OVERRIDABLE_TABLES:
        try:
            values = parameter_resolver.resolve_management(
                "dssat", table, idMangt, season_order, plant_order,
            )
        except RuntimeError:
            continue
        # Only the parameters actually overridden. resolve_management hands
        # back the dictionary defaults merged in, so a mapping built from it
        # whole would make every parameter look overridden -- which it did,
        # and PPOE silently took the dictionary's 6.7 instead of the sown
        # density. A caller's fallback must stay the caller's decision.
        resolved[table] = {
            name: value for name, value in values.items()
            if parameter_resolver.has_management_override(
                "dssat", table, name, idMangt, season_order, plant_order,
            )
        }
    return resolved


#: The former name, kept so a caller outside this module is not broken.
simulation_overrides = crop_season_overrides


#: The ModelsDictionary table a per-irrigation override names, and the one a
#: set of initial conditions names. Unlike :data:`OVERRIDABLE_TABLES` these
#: are not resolved per crop-season: an irrigation belongs to one operation
#: and the initial conditions to one ``idIni``.
IRRIGATION_DATA_TABLE = "dssat_x_irrigation_water_data"
FERTILIZER_TABLE = "dssat_x_fertilizer"
RESIDUE_TABLE = "dssat_x_residues"
TILLAGE_TABLE = "dssat_x_tillage"
INITIAL_CONDITION_TABLE = "dssat_x_initial_condition"

#: The four operation families, each with the id its table carries. An
#: OperationParameterOverrides row names one of these as its TargetTable,
#: and the id is read against the MasterInput table beside it.
OPERATION_FAMILIES = (
    (IRRIGATION_DATA_TABLE, "IrrigationFOperations", "idIrrigation",
     "IrrigationPolicyCode", "IrrigationPolicyCode"),
    (FERTILIZER_TABLE, "InorganicFOperations", "idFertInorg",
     "InorgFertiPolicyCode", "InoFertiPolicyCode"),
    (RESIDUE_TABLE, "OrganicFOperations", "idFertOrga",
     "OFertiPolicyCode", "OFertiPolicyCode"),
    (TILLAGE_TABLE, "SoilTillageOperations", "IdTillOp",
     "SoilTillPolicyCode", "SoilTillPolicyCode"),
)

#: The operations of the managements of a chunk, so their ids can be
#: prefetched in the parent. One irrigation of thirty is a row of its own in
#: OperationParameterOverrides, keyed by idIrrigation, and the same holds
#: for a fertiliser application, a residue application and a tillage pass.
_OPERATION_IDS = """
    SELECT DISTINCT {table}.{id_column}
    FROM {table}
    JOIN CropManagement
         ON CropManagement.{management_column} = {table}.{policy_column}
    WHERE CropManagement.idMangt IN ({{marks}})
"""

_INITIAL_CONDITION_IDS = """
    SELECT DISTINCT SimUnitList.idIni
    FROM SimUnitList
    WHERE SimUnitList.idMangt IN ({marks})
"""


def _has_any_row(connection, table):
    """Whether ``table`` holds a row, or does not exist.

    The two levels below are usually empty -- an override is a delta, and
    most databases carry none -- so the id queries that feed their prefetch
    are skipped entirely in that case. The writers ask
    ``has_..._override`` first, so nothing prefetched means nothing
    overridden.
    """
    try:
        return connection.execute(
            f"SELECT 1 FROM {table} LIMIT 1"
        ).fetchone() is not None
    except sqlite3.OperationalError as exc:
        if f"no such table: {table.casefold()}" not in str(exc).casefold():
            raise
        return False


def _ids_for_managements(connection, query, management_ids):
    ids = sorted({
        str(identifier) for identifier in management_ids
        if identifier is not None
    })
    found = set()
    for offset in range(0, len(ids), 500):
        batch = ids[offset:offset + 500]
        marks = ", ".join("?" for _ in batch)
        found.update(
            row[0] for row in connection.execute(
                query.format(marks=marks), batch
            )
            if row[0] is not None
        )
    return found


def prefetch_operation_levels(
    parameter_resolver, master_input_connection, management_ids
):
    """Preload the per-operation and per-``idIni`` overrides of a chunk.

    Called **in the parent process**, like every other prefetch here: a loky
    worker re-imports the package and would see only the dictionary
    defaults. The ids are derived with SQL from the managements, so a caller
    needs only what it already has.
    """
    if parameter_resolver is None:
        return
    if _has_any_row(master_input_connection, "OperationParameterOverrides"):
        for (
            target_table, table, id_column, policy_column, management_column
        ) in OPERATION_FAMILIES:
            parameter_resolver.prefetch_operation(
                "dssat",
                [target_table],
                _ids_for_managements(
                    master_input_connection,
                    _OPERATION_IDS.format(
                        table=table,
                        id_column=id_column,
                        policy_column=policy_column,
                        management_column=management_column,
                    ),
                    management_ids,
                ),
            )
    if _has_any_row(
        master_input_connection, "InitialConditionsParameterOverrides"
    ):
        parameter_resolver.prefetch_initial_conditions(
            "dssat",
            [INITIAL_CONDITION_TABLE],
            _ids_for_managements(
                master_input_connection,
                _INITIAL_CONDITION_IDS,
                management_ids,
            ),
        )


def operation_parameter(parameter_resolver, operation_id, table, champ, value):
    """``value``, unless an OperationParameterOverrides row applies.

    The same shape as ``site_parameter`` in the weather converter: the
    predicate is asked first, so a resolver that was never prefetched at
    this level -- the usual case, since the table is usually empty -- costs
    one dictionary lookup and changes nothing.
    """
    if parameter_resolver is None or operation_id is None:
        return value
    if not parameter_resolver.has_operation_override(
        "dssat", table, champ, operation_id
    ):
        return value
    return parameter_resolver.resolve_operation(
        "dssat", table, operation_id
    )[champ.casefold()]


def initial_condition_parameter(parameter_resolver, ini_id, champ, value):
    """``value``, unless an InitialConditionsParameterOverrides row applies.

    ``PRCROP`` and ``IDAYIC`` are data in this schema -- the previous crop
    comes from ListCultOption and the measurement date from the simulation's
    own start -- so for those two the override wins over a real value, not
    over a default. For the rest it wins over the ModelsDictionary default.
    """
    if parameter_resolver is None or ini_id is None:
        return value
    if not parameter_resolver.has_initial_conditions_override(
        "dssat", INITIAL_CONDITION_TABLE, champ, ini_id
    ):
        return value
    return parameter_resolver.resolve_initial_conditions(
        "dssat", INITIAL_CONDITION_TABLE, ini_id
    )[champ.casefold()]


def dssat_yyddd(value):
    """A yyddd date as the X file writes it, from a number or a string.

    The dictionary stores IDAYIC as a number -- 10152 -- and an override is
    read back as one, so 1001 must come out as ``01001`` and not ``1001``.
    """
    text = str(value).strip()
    try:
        return f"{int(float(text)):05d}"
    except ValueError:
        return text


def dictionary_or_override(DT, overrides, champ):
    """The value for ``champ``: the caller's override, else the default.

    Overrides are keyed per crop-season, which is what DSSAT needs: MEPHO is
    R for a CERES maize and C or L for a CROPGRO peanut, and a rotation
    carries both. Any field of the table can be overridden -- which one is
    the user's decision, recorded in CropManagementParameterOverrides.
    """
    if overrides:
        value = overrides.get(champ.casefold())
        if value is not None:
            return value
    return DT[DT["Champ"] == champ]["dv"].values[0]


def writeBlockMethod(
    dssat_tableName, dssat_tableId, idSim, modelDictionary_Connection,
    overrides=None,
):
    fileContent = ""
    siteColumnsHeader = "@N METHODS     WTHER INCON LIGHT EVAPO INFIL PHOTO HYDRO NSWIT MESOM MESEV MESOL"
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fileContent += siteColumnsHeader + "\n"
    Dv = dictionary_or_override(DT, overrides, "LNSIM")
    fileContent += v_fmt_simulation["N"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "TITMET")
    fileContent += v_fmt_simulation["METHODS"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "MEWTH")
    fileContent += v_fmt_simulation["WTHER"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "MESIC")
    fileContent += v_fmt_simulation["INCON"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "MELI")
    fileContent += v_fmt_simulation["LIGHT"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "MEEVP")
    fileContent += v_fmt_simulation["EVAPO"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "MEINF")
    fileContent += v_fmt_simulation["INFIL"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "MEPHO")
    fileContent += v_fmt_simulation["PHOTO"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "HYDRO")
    fileContent += v_fmt_simulation["HYDRO"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "NSWIT")
    fileContent += v_fmt_simulation["NSWIT"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "MESOM")
    fileContent += v_fmt_simulation["MESOM"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "MESEV")
    fileContent += v_fmt_simulation["MESEV"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "MESOL")
    fileContent += v_fmt_simulation["MESOL"].format(int(Dv)) + "\n"
    return fileContent



def writeBlockManagement(
    dssat_tableName, dssat_tableId, idSim, modelDictionary_Connection,
    overrides=None,
):
    fileContent = ""
    siteColumnsHeader = "@N MANAGEMENT  PLANT IRRIG FERTI RESID HARVS"
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fileContent += siteColumnsHeader + "\n"
    Dv = dictionary_or_override(DT, overrides, "LNSIM")
    fileContent += v_fmt_simulation["N"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "TITMAT")
    fileContent += v_fmt_simulation["MANAGEMENT"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "IPLTI")
    fileContent += v_fmt_simulation["PLANT"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "IIRRI")
    fileContent += v_fmt_simulation["IRRIG"].format(Dv.strip())  #TODO: Check if this management option should not be provided from the MasterInput database
    Dv = dictionary_or_override(DT, overrides, "IFERI")
    fileContent += v_fmt_simulation["FERTI"].format(Dv.strip())  #TODO: Check if this management option should not be provided from the MasterInput database
    Dv = dictionary_or_override(DT, overrides, "IRESI")
    fileContent += v_fmt_simulation["RESID"].format(Dv.strip())  
    Dv = dictionary_or_override(DT, overrides, "IHARI")
    fileContent += v_fmt_simulation["HARVS"].format(Dv.strip()) + "\n"
    return fileContent
    


def output_switch(overrides, champ, fallback):
    """An output switch: the override when there is one, else ``fallback``.

    ``overrides`` holds only the parameters a row actually names, so
    ``champ in overrides`` is "somebody asked for this". Without one the
    ``--daily-output`` flag decides, as it always has.
    """
    if overrides:
        value = overrides.get(champ.casefold())
        if value is not None:
            return str(value).strip()
    return fallback


def writeBlockoutputs(
    dssat_tableName, dssat_tableId, idSim, modelDictionary_Connection,
    dailyoutput, overrides=None,
):
    fileContent = ""
    daily = "Y" if dailyoutput == 1 else "N"
    siteColumnsHeader = "@N OUTPUTS     FNAME OVVEW SUMRY FROPT GROUT CAOUT WAOUT NIOUT MIOUT DIOUT VBOSE CHOUT OPOUT"
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fileContent += siteColumnsHeader + "\n"
    Dv = dictionary_or_override(DT, overrides, "LNSIM")
    fileContent += v_fmt_simulation["N"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "TITOUT")
    fileContent += v_fmt_simulation["OUTPUTS"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "IOX")
    fileContent += v_fmt_simulation["FNAME"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "IDETO")
    fileContent += v_fmt_simulation["OVVEW"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "IDETS")
    fileContent += v_fmt_simulation["SUMRY"].format(Dv.strip())
    # A daily-output request must really emit every day; stage/DAP extraction
    # cannot silently sample a weekly file at the nearest available date.
    Dv = 1 if dailyoutput == 1 else dictionary_or_override(DT, overrides, "FROP")
    fileContent += v_fmt_simulation["FROPT"].format(int(Dv))
    # Each switch reads **its own** Champ. Four read another's -- WAOUT
    # read IDETG, and VBOSE, CHOUT and OPOUT read IDETG or IDETC -- which
    # went unnoticed because the value was computed and then thrown away:
    # the seven daily switches were written from the --daily-output flag
    # and VBOSE was hard-coded. An override of IDETC did nothing, and one
    # of IDETG would have moved four columns at once.
    #
    # The flag still decides by default, so no existing run changes. An
    # explicit override now takes effect, which is what lets an imported
    # experiment ask for the outputs it asked for -- CO2EM comes back as a
    # number instead of 0.0 only when CAOUT is Y.
    for column, champ, fallback in (
        ("GROUT", "IDETG", daily),
        ("CAOUT", "IDETC", daily),
        ("WAOUT", "IDETW", daily),
        ("NIOUT", "IDETN", daily),
        ("MIOUT", "IDETP", daily),
        ("DIOUT", "IDETD", daily),
        ("VBOSE", "VBOSE", "N"),
        ("CHOUT", "CHOUT", daily),
    ):
        fileContent += v_fmt_simulation[column].format(
            output_switch(overrides, champ, fallback)
        )
    fileContent += v_fmt_simulation["OPOUT"].format(
        dictionary_or_override(DT, overrides, "OPOUT").strip()
    ) + "\n"
    return fileContent


def planting_window_date(value, start_year):
    """A ``yyddd`` planting-window bound from a dictionary default.

    The dictionary carries DSSAT template values -- ``PWDINF`` 5161 and
    ``PWDINL`` 5175 -- which are ``yyddd`` dates from a workspace whose year
    was 05, not days of year. Prefixing them with the simulation's year gave
    ``005161``: six digits in a six-wide field, so the two dates ran
    together and neither was a date at all. Only the day survives the
    conversion; the year is this simulation's.

    Both spellings work, since 161 and 5161 give the same day. A day past
    365 rolls into the next year, which is how a window straddling New Year
    is written.
    """
    day = int(value) % 1000
    year = int(start_year)
    if day > 365:
        day -= 365
        year += 1
    return f"{str(year)[2:4]}{day:03d}"


def writeBlockAutomaticPlanting(dssat_tableName, dssat_tableId, idSim, modelDictionary_Connection, master_input_connection, overrides=None):
    fileContent = ""
    siteColumnsHeader = "@N PLANTING    PFRST PLAST PH2OL PH2OU PH2OD PSTMX PSTMN"
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)

    fetchAllQuery = "SELECT SimUnitList.idsim, SimUnitList.StartYear, SimUnitList.EndYear FROM SimUnitList  Where Idsim ='%s';"%(idSim)
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    
    fileContent += siteColumnsHeader + "\n"
    Dv = dictionary_or_override(DT, overrides, "LNSIM")
    fileContent += v_fmt_simulation["N"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "TITPLA")
    fileContent += v_fmt_simulation["PLANTING"].format(Dv.strip())
    fileContent += v_fmt_simulation["PFRST"].format(
        planting_window_date(
            dictionary_or_override(DT, overrides, "PWDINF"),
            dataTable["StartYear"].values[0],
        )
    )
    fileContent += v_fmt_simulation["PLAST"].format(
        planting_window_date(
            dictionary_or_override(DT, overrides, "PWDINL"),
            dataTable["StartYear"].values[0],
        )
    )
    Dv = dictionary_or_override(DT, overrides, "SWPLTL")
    fileContent += v_fmt_simulation["PH2OL"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "SWPLTH")
    fileContent += v_fmt_simulation["PH2OU"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "SWPLTD")
    fileContent += v_fmt_simulation["PH2OD"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "PTX")
    fileContent += v_fmt_simulation["PSTMX"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "PTTN")
    fileContent += v_fmt_simulation["PSTMN"].format(int(Dv)) + "\n"
    return fileContent



def writeBlockAutomaticIrrigation(dssat_tableName, dssat_tableId, idSim, modelDictionary_Connection, overrides=None):
    fileContent = ""
    siteColumnsHeader = "@N IRRIGATION  IMDEP ITHRL ITHRU IROFF IMETH IRAMT IREFF"
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fileContent += siteColumnsHeader + "\n"
    Dv = dictionary_or_override(DT, overrides, "LNSIM")
    fileContent += v_fmt_simulation["N"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "TITIRR")
    fileContent += v_fmt_simulation["IRRIGATION"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "DSOIL")
    fileContent += v_fmt_simulation["IMDEP"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "THETAC")
    fileContent += v_fmt_simulation["ITHRL"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "IEPT")
    fileContent += v_fmt_simulation["ITHRU"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "IOFF")
    fileContent += v_fmt_simulation["IROFF"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "IAME")
    fileContent += v_fmt_simulation["IMETH"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "AIRAMT")
    fileContent += v_fmt_simulation["IRAMT"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "EFFIRR")
    fileContent += v_fmt_simulation["IREFF"].format(float(Dv)) + "\n"
    return fileContent


def writeBlockAutomaticNitrogen(dssat_tableName, dssat_tableId, idSim, modelDictionary_Connection, overrides=None):
    fileContent = ""
    siteColumnsHeader = "@N NITROGEN    NMDEP NMTHR NAMNT NCODE NAOFF"
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fileContent += siteColumnsHeader + "\n"
    Dv = dictionary_or_override(DT, overrides, "LNSIM")
    fileContent += v_fmt_simulation["N"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "TITNIT")
    fileContent += v_fmt_simulation["NITROGEN"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "DSOILN")
    fileContent += v_fmt_simulation["NMDEP"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "SOILNC")
    fileContent += v_fmt_simulation["NMTHR"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "SOILNX")
    fileContent += v_fmt_simulation["NAMNT"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "NCODE")
    fileContent += v_fmt_simulation["NCODE"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "NEND")
    fileContent += v_fmt_simulation["NAOFF"].format(Dv.strip()) + "\n"
    return fileContent
    

def writeBlockAutomaticResidue(dssat_tableName, dssat_tableId, idSim, modelDictionary_Connection, overrides=None):
    fileContent = ""
    siteColumnsHeader = "@N RESIDUES    RIPCN RTIME RIDEP"
    dssat_queryRead = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fileContent += siteColumnsHeader + "\n"
    Dv = dictionary_or_override(DT, overrides, "LNSIM")
    fileContent += v_fmt_simulation["N"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "TITRES")
    fileContent += v_fmt_simulation["RESIDUES"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "RIP")
    fileContent += v_fmt_simulation["RIPCN"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "NRESDL")
    fileContent += v_fmt_simulation["RTIME"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "DRESMG")
    fileContent += v_fmt_simulation["RIDEP"].format(int(Dv)) + "\n"
    return fileContent


def writeBlockAutomaticHarvest(dssat_tableName, dssat_tableId, idSim, modelDictionary_Connection, master_input_connection, overrides=None):
    fileContent = ""
    siteColumnsHeader = "@N HARVEST     HFRST HLAST HPCNP HPCNR"
    dssat_queryRead = "Select Champ, Default_Value_Datamill, Variables.defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '%s'));"%(dssat_tableName)
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fileContent += siteColumnsHeader + "\n"
    fetchAllQuery = "SELECT SimUnitList.idsim, SimUnitList.EndYear,SimUnitList.EndDay FROM SimUnitList  Where Idsim ='%s';"%(idSim)
    dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)
    Dv = dictionary_or_override(DT, overrides, "LNSIM")
    fileContent += v_fmt_simulation["N"].format(float(Dv))
    Dv = dictionary_or_override(DT, overrides, "TITHAR")
    fileContent += v_fmt_simulation["HARVEST"].format(Dv.strip())
    Dv = dictionary_or_override(DT, overrides, "HDLAY")
    fileContent += v_fmt_simulation["HFRST"].format(Dv.strip())
    fileContent += v_fmt_simulation["HLAST"].format(str(dataTable["EndYear"].values[0])[2:4] + str(dataTable["EndDay"].values[0]).rjust(3, "0"))
    Dv = dictionary_or_override(DT, overrides, "HPP")
    fileContent += v_fmt_simulation["HPCNP"].format(int(Dv))
    Dv = dictionary_or_override(DT, overrides, "HRP")
    fileContent += v_fmt_simulation["HPCNR"].format(int(Dv)) + "\n"
    return fileContent



def writeBlockTreatment2(dssat_tableName, fileName, idSim, modelDictionary_Connection):
    fileContent = ""
    dssat_queryRead = f"Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] = '{dssat_tableName}'));"
    DT = pd.read_sql_query(dssat_queryRead, modelDictionary_Connection)
    fileContent += "\n"
    fileContent += "$BATCH(EXPERIMENT)\n"
    siteColumnsHeader = '@FILEX                                                                                        TRTNO     RP     SQ     OP     CO'
    fileContent += siteColumnsHeader + "\n"
    fileContent += fileName.ljust(92)
    rw = DT[DT["Champ"] == "TRTNO"]
    Dv = rw["dv"].values[0]
    fileContent += str(Dv).rjust(7)
    rw = DT[DT["Champ"] == "ROTNO"]
    Dv = rw["dv"].values[0]
    fileContent += str(Dv).rjust(7)
    fileContent += str(1).rjust(7)
    rw = DT[DT["Champ"] == "ROTOPT"]
    Dv = rw["dv"].values[0]
    fileContent += str(Dv).rjust(7)
    rw = DT[DT["Champ"] == "CRPNO"]
    Dv = rw["dv"].values[0]
    fileContent += str(Dv).rjust(7)
    fileContent += "\n"
    return fileContent
    



class DssatXConverter(Converter):
    def __init__(self):
        super().__init__()

    def export(
        self,
        directory_path,
        modelDictionary_Connection,
        master_input_connection,
        usmdir,
        crop,
        dailyoutput,
        dssat_version="v47",
        parameter_resolver=None,
        season_order=1,
        plant_order=1,
    ):
        ST = path_parts(directory_path)
        idSim = ST[-2]
        idMangt = ST[-1]
        # Resolved once for this crop-season; each writer takes its table.
        season_overrides = crop_season_overrides(
            parameter_resolver, idMangt, season_order, plant_order
        )
        T = "Select Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],[Default_Value_Datamill]) As dv From Variables Where ((model = 'dssat') And ([Table] like 'dssat_x_%'));"
        DT = pd.read_sql_query(T, modelDictionary_Connection)
        
        fetchAllQuery  = """Select SimUnitList.idsim, SoilTillPolicy.SoilTillPolicyCode, OrganicFertilizationPolicy.OFertiPolicyCode, 
        CropManagement.IrrigationPolicyCode, CropManagement.InoFertiPolicyCode 
        From OrganicFertilizationPolicy INNER Join (SoilTillPolicy INNER Join (CropManagement INNER Join SimUnitList 
        On CropManagement.idMangt = SimUnitList.idMangt) ON SoilTillPolicy.SoilTillPolicyCode = CropManagement.SoilTillPolicyCode) 
        ON OrganicFertilizationPolicy.OFertiPolicyCode = CropManagement.OFertiPolicyCode Where IdSim='%s'""" % (idSim)
        dataTable = pd.read_sql_query(fetchAllQuery, master_input_connection)

        rw = DT[DT["Champ"] == "IPLTI"]
        Dv_planting = rw["dv"].values[0]
        rw = DT[DT["Champ"] == "IIRRI"]
        Dv_irri = rw["dv"].values[0]
        rw = DT[DT["Champ"] == "IFERI"]
        Dv_ferti = rw["dv"].values[0]
        rw = DT[DT["Champ"] == "IHARI"]
        Dv_hari = rw["dv"].values[0]
        rw = DT[DT["Champ"] == "IRESI"]
        Dv_resi = rw["dv"].values[0]
        
        rows = dataTable.to_dict('records')
        #rw = DT[DT["Champ"] == "filename"]
        #Dv = rw["dv"].values[0]
        fileName = f"ITSA1301.{crop}X"
        #rw = DT[DT["Champ"] == "header"]
        #Dv = rw["dv"].values[0]
        header = f"*EXP.DETAILS: {idSim} "
        fileContent = header + "\n\n"
        fileContent += "*GENERAL\n"
        fileContent += "@PEOPLE\n"
        rw = DT[DT["Champ"] == "PEOPLE"]
        Dv = rw["dv"].values[0]
        fileContent += Dv + "\n"
        fileContent += "@ADDRESS\n"
        rw = DT[DT["Champ"] == "ADDRESS"]
        Dv = rw["dv"].values[0]
        fileContent += Dv + "\n"
        fileContent += "@SITE\n"
        rw = DT[DT["Champ"] == "SITE"]
        Dv = rw["dv"].values[0]
        fileContent += Dv + "\n"
        site_columns_header = "@ PAREA  PRNO  PLEN  PLDR  PLSP  PLAY HAREA  HRNO  HLEN  HARM........."
        fileContent += site_columns_header + "\n"
        rw = DT[DT["Champ"] == "PAREA"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_general["PAREA"].format(float(Dv))
        rw = DT[DT["Champ"] == "PRNO"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_general["PRNO"].format(float(Dv))
        rw = DT[DT["Champ"] == "PLEN"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_general["PLEN"].format(float(Dv))
        rw = DT[DT["Champ"] == "PLDR"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_general["PLDR"].format(float(Dv))
        rw = DT[DT["Champ"] == "PLSP"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_general["PLSP"].format(float(Dv))
        rw = DT[DT["Champ"] == "PLAY"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_general["PLAY"].format(float(Dv))
        rw = DT[DT["Champ"] == "HAREA"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_general["HAREA"].format(float(Dv))
        rw = DT[DT["Champ"] == "HRNO"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_general["HRNO"].format(float(Dv))
        rw = DT[DT["Champ"] == "HLEN"]
        Dv = rw["dv"].values[0]
        fileContent += v_fmt_general["HLEN"].format(float(Dv))
        rw = DT[DT["Champ"] == "HARM"]
        Dv = rw["dv"].values[0] 
        fileContent += v_fmt_general["HARM"].format(Dv) + "\n"
        fileContent += "@NOTES\n"
        rw = DT[DT["Champ"] == "NOTES"]
        Dv = rw["dv"].values[0]
        fileContent += Dv + "\n\n"
        
        # TREATMENTS
        dssat_tableName = "dssat_x_treatment"
        dssat_tableId = "dssat_x_exp_id"
        fileContent += writeBlockTreatment(dssat_tableName, idSim, modelDictionary_Connection, master_input_connection)
        
        # CULTIVARS
        dssat_tableName = "dssat_x_cultivar"
        dssat_tableId = "dssat_x_exp_id"
        fileContent += writeBlockCultivar(dssat_tableName, idMangt, modelDictionary_Connection, master_input_connection)
        
        # FIELDS
        dssat_tableName = "dssat_x_field"
        dssat_tableId = "dssat_x_exp_id"
        fileContent += writeBlockField(
            dssat_tableName, dssat_tableId, idMangt,
            modelDictionary_Connection,
            field_position(master_input_connection, idSim),
        )
        
        # SOIL ANALYSIS
        dssat_tableName = "dssat_x_soil_analysis"
        dssat_tableId = "dssat_x_exp_id"
        fileContent += writeBlockSoilAnalysis(dssat_tableName, dssat_tableId, modelDictionary_Connection)   
  
        # Initial conditions
        dssat_tableName = "dssat_x_initial_condition"
        dssat_tableId = "dssat_x_exp_id"
        fileContent += writeBlockInitialCondition(
            dssat_tableName,
            idSim,
            modelDictionary_Connection,
            master_input_connection,
            parameter_resolver,
        )
        
        # Planting details
        dssat_tableName = "dssat_x_planting_detail"
        dssat_tableId = "dssat_x_exp_id"
        fileContent += writeBlockPlantingDetail(
            dssat_tableName, idSim, modelDictionary_Connection,
            master_input_connection,
            season_overrides.get("dssat_x_planting_detail"),
        )
        
        # Irrigation and water management
        dssat_tableName = "dssat_x_irrigation_water"
        dssat_tableId = "dssat_x_exp_id"
        if rows[0]["IrrigationPolicyCode"] == "0":
            fileContent += "\n"
        else: fileContent += writeBlockIrrigationWater(
            dssat_tableName, dssat_tableId, modelDictionary_Connection, idSim,
            master_input_connection, Dv_irri, parameter_resolver,
        )
        
        # Fertilizer
        dssat_tableName = "dssat_x_fertilizer"
        if rows[0]["InoFertiPolicyCode"] == "0":
            fileContent += "\n"
        else: fileContent += writeBlockFertilizer(dssat_tableName, idSim, modelDictionary_Connection, master_input_connection, Dv_ferti, parameter_resolver)
        
        # Residues and organic fertilizer. Guarded like the fertiliser
        # block above, which it was not: a management with no organic
        # fertilisation carries the placeholder policy code "0", and the
        # query then joined the placeholder OrganicFOperations row whose
        # amounts are NULL -- so the block crashed formatting a None. It
        # held only as long as the placeholder's TypeResidues matched
        # nothing in ListResidues, which a rotation with real tillage
        # operations broke.
        dssat_tableName = "dssat_x_residues"
        dssat_tableId = "dssat_x_exp_id"
        if rows[0]["OFertiPolicyCode"] == "0":
            fileContent += "\n"
        else:
            fileContent += writeBlockResidues(dssat_tableName, idSim, dssat_tableId, modelDictionary_Connection, master_input_connection, parameter_resolver)
        
        # CHEMICAL APPLICATIONS    No Chemical Application in the database
        dssat_tableName = "dssat_x_chemical_application"
        dssat_tableId = "dssat_x_exp_id"
        #fileContent += writeBlockChemicalApplication(dssat_tableName, dssat_tableId, modelDictionary_Connection)
        
        # TILLAGE AND ROTATIONS
        dssat_tableName = "dssat_x_tillage"
        dssat_tableId = "dssat_x_exp_id"
        fileContent += writeBlockTillageRotation(dssat_tableName, idSim, modelDictionary_Connection, master_input_connection, parameter_resolver)
        
        # ENVIRONMENT MODIFICATIONS            # No environment modification in the database
        dssat_tableName = "dssat_x_environment"
        dssat_tableId = "dssat_x_exp_id"
        #fileContent += writeBlockEnvironment(dssat_tableName, dssat_tableId, modelDictionary_Connection)
        
        # HARVEST DETAILS
        dssat_tableName = "dssat_x_harvest"
        dssat_tableId = "dssat_x_exp_id"
        fileContent += writeBlockHarvest(
            dssat_tableName, idSim, dssat_tableId,
            modelDictionary_Connection, master_input_connection, Dv_hari,
            season_overrides.get("dssat_x_harvest"),
        )
        
        # SIMULATION CONTROLS
        fileContent += "\n"
        fileContent += "*SIMULATION CONTROLS\n"
        fileContent += writeBlockEndFile(
            idSim, modelDictionary_Connection, master_input_connection,
            dailyoutput,
            season_overrides,
        )
        
        try:
            # Export file to specified directory
            self.write_file(usmdir, fileName, fileContent)
            fileContent = ""
        except Exception as e:
            print("Error during writing file")
            print(e)
            
        batch_filenames = {
            "v47": "DSSBatch.v47",
            "v48": "DSSBatch.v48",
        }
        try:
            batch_filename = batch_filenames[dssat_version]
        except KeyError as exc:
            raise ValueError(
                f"Unsupported DSSAT version {dssat_version!r}; expected v47 or v48"
            ) from exc

        # Fichier DSSBatch correspondant à la version DSSAT sélectionnée
        dssat_tableName = "dssat_x_treatment"
        dssat_tableId = "dssat_x_exp_id"
        fileContent = writeBlockTreatment2(dssat_tableName, fileName, idSim, modelDictionary_Connection)
        self.write_file(usmdir, batch_filename, fileContent)
        fileContent = ""







