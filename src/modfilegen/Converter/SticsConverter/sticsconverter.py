from modfilegen import GlobalVariables
from modfilegen.weather_coverage import keep_simulations_with_weather
from modfilegen.coordinate_resolver import CoordinateResolver
from modfilegen import text_files
from modfilegen.run_options import RunOptions
from modfilegen.converter import Converter
from modfilegen.output_configuration import (
    DailyOutputConfiguration, OutputConfiguration, coerce_overflow)
from .summary_output import (
    build_rap_mod,
    transform_summary_dataframe,
    write_canonical_summary_csv,
)
from . import sticstempoparv6converter, sticsficiniconverter, sticsnewtravailconverter, sticsparamsolconverter
from . import sticstempoparconverter, sticsclimatconverter, sticsfictec1converter
from . import sticsstationconverter, sticsficplt1converter
from . import sticsrunner
import subprocess
import os
import sqlite3
from sqlite3 import Connection
from pathlib import Path
from multiprocessing import Pool
import pandas as pd
from time import time
import traceback
from joblib import Parallel, delayed, parallel_backend  
import concurrent.futures
from concurrent.futures import ThreadPoolExecutor
import sys
import gc
import psutil



SUMMARY_COLS = ["Model","Idsim","Texte","Planting","Emergence","Ant","Mat","Biom_ma","Yield","GNumber","MaxLai","Nleac","SoilN","CroN_ma","CumE","Transp"]
DAILY_OUTPUT_TABLE = "SticsDailyOutput"
PROFILE_OUTPUT_TABLE = "SticsProfile"

def remove_comma(f):
    try:
        with open(f, "r", **text_files.READ_ENGINE) as fil:
            cod =fil.readlines()
        if cod[-1].endswith(";\n"):
            cod[-1] = cod[-1].replace(";\n", "\n")
        with open(f, "w", **text_files.WRITE) as fil:
            fil.writelines(cod)
    except Exception as e:
        print(f"Error removing comma in file {f}: {e}")
        raise
    
def create_df_summary(f, coordinates):
    #d_name = os.path.dirname(f).split(os.path.sep)[-1]
    d_name = Path(f).stem[len("mod_rapport_"):]
    remove_comma(f)
    df = pd.read_csv(f, sep=';', skipinitialspace=True)
    df.columns = [column.strip() for column in df.columns]
    df = df.reset_index(drop=True)
    df.insert(0, "Model", "Stics")
    df.insert(1, "Idsim", d_name)
    df.insert(2, "Texte", "")
    df['time'] = df['ansemis'].astype(float).astype(int)
    df['lon'] = coordinates.longitude
    df['lat'] = coordinates.latitude
    return df


def create_df_daily(mod_s_file, idsim):
    """Read a STICS mod_s file and return one row per simulation day."""
    daily = pd.read_csv(mod_s_file, sep=";", skipinitialspace=True)
    daily.columns = [column.strip() for column in daily.columns]
    daily = daily.dropna(axis=1, how="all")
    overflowed = coerce_overflow(daily)
    if overflowed:
        # STICS fills a field with asterisks when the value does not fit
        # its format. Left as text the column arrives as `object` and
        # `to_sql` makes it TEXT -- or, if an earlier simulation already
        # created it as REAL, SQLite's type affinity stores the asterisks
        # there without a word.
        print(
            "⚠️  daily output overflowed its format (********) in "
            + ", ".join(
                f"{column} ({count} day(s))"
                for column, count in sorted(overflowed.items())
            )
            + f" for {idsim}; stored as missing, check for divergence",
            flush=True,
        )
    daily["jul"] = pd.to_numeric(daily["jul"], errors="raise").astype(int)
    daily.insert(0, "Idsim", str(idsim))
    daily.insert(0, "Model", "Stics")
    return daily


def create_df_profile(profile_file, idsim):
    """Convert a STICS profile matrix to long form (day, depth, variable, value)."""
    with open(profile_file, "r", **text_files.READ_ENGINE) as profile_stream:
        variable = profile_stream.readline().strip()
        header = profile_stream.readline().split()

    if len(header) < 2 or header[0].lower() != "cm":
        raise ValueError(f"Invalid STICS profile header in {profile_file}")

    julian_days = [int(value) for value in header[1:]]
    profile = pd.read_csv(
        profile_file,
        sep=r"\s+",
        skiprows=2,
        header=None,
        names=["depth_cm", *julian_days],
    )
    profile = profile.melt(
        id_vars="depth_cm",
        var_name="jul",
        value_name="value",
    )
    profile["depth_cm"] = pd.to_numeric(profile["depth_cm"], errors="raise")
    profile["jul"] = pd.to_numeric(profile["jul"], errors="raise").astype(int)
    profile.insert(0, "variable", variable)
    profile.insert(0, "Idsim", str(idsim))
    profile.insert(0, "Model", "Stics")
    return profile



common_rap = build_rap_mod


def common_prof():
    fileContent = ""
    fileContent += "2\n"
    fileContent += "tsol(iz)\n"
    fileContent += "10\n"
    fileContent += "01 01 2000\n"
    return fileContent

def daily_variables():
    """The active daily selection as var.mod text, for STICS v9.

    `common_var` is kept as the fallback for a run whose catalogue cannot
    be read: a STICS run with no var.mod produces no daily file at all, so
    failing to parse a catalogue must not cost the whole batch.
    """
    try:
        configuration = DailyOutputConfiguration.from_file(
            GlobalVariables.get("dailyVariablesConfig")
        )
        selection = GlobalVariables.get("dailySelection", "legacy")
        unsupported = configuration.unsupported_names(selection, "stics")
        if unsupported:
            print(
                "⚠️  daily variables not available for STICS v9, skipped: "
                + ", ".join(unsupported),
                flush=True,
            )
        unverified = configuration.unverified_names(selection, "stics")
        if unverified:
            print(
                "⚠️  daily variables never observed here, STICS may refuse "
                "them: " + ", ".join(unverified),
                flush=True,
            )
        return configuration.var_mod(selection, "stics")
    except Exception as error:
        print(
            f"⚠️  daily variable catalogue unusable ({error}); "
            "falling back on the built-in selection",
            flush=True,
        )
        return common_var()


def common_var():
    fileContent = ""
    fileContent += "lai(n)\n"
    fileContent += "masec(n)\n"
    fileContent += "mafruit\n"
    fileContent += "HR(1)\n"
    fileContent += "HR(2)\n"
    fileContent += "HR(3)\n"
    fileContent += "HR(4)\n"
    fileContent += "HR(5)\n"
    fileContent += "resmes\n"
    fileContent += "drain\n"
    fileContent += "esol\n"
    fileContent += "et\n"
    fileContent += "zrac\n"
    fileContent += "tcult\n"
    fileContent += "AZnit(1)\n"
    fileContent += "AZnit(2)\n"
    fileContent += "AZnit(3)\n"
    fileContent += "AZnit(4)\n"
    fileContent += "AZnit(5)\n"
    fileContent += "Qles\n"
    fileContent += "QNplante\n"
    fileContent += "azomes\n"
    fileContent += "inn\n"
    fileContent += "chargefruit\n"
    fileContent += "AZamm(1)\n"
    fileContent += "AZamm(2)\n"
    fileContent += "AZamm(3)\n"
    fileContent += "AZamm(4)\n"
    fileContent += "AZamm(5)\n"
    #'fileContent += "leaching_from_plt\n"
    fileContent += "CNgrain\n"
    fileContent += "concNO3les\n"
    fileContent += "drat\n"
    fileContent += "fapar\n"
    fileContent += "hauteur\n"
    fileContent += "Hmax\n"
    fileContent += "humidite\n"
    fileContent += "LRACH(1)\n"
    fileContent += "LRACH(2)\n"
    fileContent += "LRACH(3)\n"
    fileContent += "LRACH(4)\n"
    fileContent += "LRACH(5)\n"
    fileContent += "mafrais\n"
    fileContent += "pdsfruitfrais\n"
    fileContent += "Qdrain\n"
    fileContent += "rnet\n"
    fileContent += "QNapp\n"
    #'fileContent += "soilN\n"
    fileContent += "ces\n"
    fileContent += "cep\n"
    fileContent += "Chumt\n"
    fileContent += "Cb\n"
    fileContent += "Cr\n"
    fileContent += "Cmulch\n"
    fileContent += "Cbmulch\n"
    #'fileContent += "QNplante\n"
    #'fileContent += "Qles\n"
    #'fileContent += "soilN\n"
    return fileContent
        

def common_tempoparv6(modelDictionary):
    fileContent = ""
    ModelDictionary_Connection = sqlite3.connect(modelDictionary)

    # Tempopar query
    T = "Select  Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model='stics') AND ([Table]='st_tempoparv6'));"
    DT = pd.read_sql_query(T,ModelDictionary_Connection)

    # Ajouter les résultats à file_content
    fileContent += format_stics_data_v6(DT, "codetempfauche")
    fileContent += format_stics_data_v6(DT, "coefracoupe1", 1, 1)
    fileContent += format_stics_data_v6(DT, "coefracoupe2", 1, 1)
    fileContent += format_stics_data_v6(DT, "codepluiepoquet")
    fileContent += format_stics_data_v6(DT, "nbjoursrrversirrig")
    fileContent += format_stics_data_v6(DT, "swfacmin", 1)
    fileContent += format_stics_data_v6(DT, "codetranspitalle")
    fileContent += format_stics_data_v6(DT, "codedyntalle1", -1, 1)
    fileContent += format_stics_data_v6(DT, "SurfApex1", -1, 1)
    fileContent += format_stics_data_v6(DT, "SeuilMorTalle1", 2, 1)
    fileContent += format_stics_data_v6(DT, "SigmaDisTalle1", 1, 1)
    fileContent += format_stics_data_v6(DT, "VitReconsPeupl1", -1, 1)
    fileContent += format_stics_data_v6(DT, "SeuilReconsPeupl1", 1, 1)
    fileContent += format_stics_data_v6(DT, "MaxTalle1", 1, 1)
    fileContent += format_stics_data_v6(DT, "SeuilLAIapex1", 1, 1)
    fileContent += format_stics_data_v6(DT, "tigefeuilcoupe1", 1, 1)
    fileContent += format_stics_data_v6(DT, "codedyntalle2", 1, 1)
    fileContent += format_stics_data_v6(DT, "SurfApex2", -1, 1)
    fileContent += format_stics_data_v6(DT, "SeuilMorTalle2", 1, 1)
    fileContent += format_stics_data_v6(DT, "SigmaDisTalle2", 1, 1)
    fileContent += format_stics_data_v6(DT, "VitReconsPeupl2", -1, 1)
    fileContent += format_stics_data_v6(DT, "SeuilReconsPeupl2", 1, 1)
    fileContent += format_stics_data_v6(DT, "MaxTalle2", 1, 1)
    fileContent += format_stics_data_v6(DT, "SeuilLAIapex2", 1, 1)
    fileContent += format_stics_data_v6(DT, "tigefeuilcoupe2", 1, 1)
    fileContent += format_stics_data_v6(DT, "resplmax1", 2, 1)
    fileContent += format_stics_data_v6(DT, "resplmax2", 2, 1)
    fileContent += format_stics_data_v6(DT, "codemontaison1", -1, 1)
    fileContent += format_stics_data_v6(DT, "codemontaison2", -1, 1)
    fileContent += format_stics_data_v6(DT, "nbj_pr_apres_semis")
    fileContent += format_stics_data_v6(DT, "eau_mini_decisemis")
    fileContent += format_stics_data_v6(DT, "humirac_decisemis", 2)
    fileContent += format_stics_data_v6(DT, "codecalferti")
    fileContent += format_stics_data_v6(DT, "ratiolN", 5)
    fileContent += format_stics_data_v6(DT, "dosimxN", 5)
    fileContent += format_stics_data_v6(DT, "codetesthumN")
    fileContent += format_stics_data_v6(DT, "codeNmindec")
    fileContent += format_stics_data_v6(DT, "rapNmindec", 5)
    fileContent += format_stics_data_v6(DT, "fNmindecmin", 5)
    fileContent += format_stics_data_v6(DT, "codetrosee")
    fileContent += format_stics_data_v6(DT, "codeSWDRH")
    fileContent += format_stics_data_v6(DT, "P_codedate_irrigauto")
    fileContent += format_stics_data_v6(DT, "datedeb_irrigauto")
    fileContent += format_stics_data_v6(DT, "datefin_irrigauto")
    fileContent += format_stics_data_v6(DT, "stage_start_irrigauto")
    fileContent += format_stics_data_v6(DT, "stage_end_irrigauto")
    fileContent += format_stics_data_v6(DT, "codemortalracine")
    fileContent += format_stics_data_v6(DT, "option_thinning")
    fileContent += format_stics_data_v6(DT, "option_engrais_multiple")
    fileContent += format_stics_data_v6(DT, "option_pature")
    fileContent += format_stics_data_v6(DT, "coderes_pature")
    fileContent += format_stics_data_v6(DT, "pertes_restit_ext")
    fileContent += format_stics_data_v6(DT, "Crespc_pature")
    fileContent += format_stics_data_v6(DT, "Nminres_pature")
    fileContent += format_stics_data_v6(DT, "eaures_pature")
    fileContent += format_stics_data_v6(DT, "coef_calcul_qres")
    fileContent += format_stics_data_v6(DT, "engrais_pature")
    fileContent += format_stics_data_v6(DT, "coef_calcul_doseN")
    fileContent += format_stics_data_v6(DT, "codemineralOM")
    fileContent += format_stics_data_v6(DT, "GMIN1")
    fileContent += format_stics_data_v6(DT, "GMIN2")
    fileContent += format_stics_data_v6(DT, "GMIN3")
    fileContent += format_stics_data_v6(DT, "GMIN4")
    fileContent += format_stics_data_v6(DT, "GMIN5")
    fileContent += format_stics_data_v6(DT, "GMIN6")
    fileContent += format_stics_data_v6(DT, "GMIN7")
    fileContent += "\n"
    ModelDictionary_Connection.close()
    return fileContent

def format_stics_data_v6(row, champ, precision=5, field_it=0):
    res = ""
    type_data = ""
    data = None
    field_name = champ
    file_content = ""

    # For repeated fields, build field name
    if field_it != 0:
        field_name = field_name[:-1] + "(" + field_name[-1] + ")"
        # champ = champ + str(field_it)

    # Fetch data
    rw = row[row['Champ'] == champ]
    if len(rw) == 0:
        pass
    else:
        data = rw["dv"].values[0]
        res = ""

        # If type is string or int
        if isinstance(data, str) or isinstance(data, int):
            res = str(data)

        # If type is real
        if isinstance(data, float):
            tmp = float(data)
            if 0 < precision < 7:
                res = "{:.{}f}".format(tmp, precision)
            else:
                res = "{:0.3e}".format(tmp)
        # If cell is null
        if data is None:
            res = ""
        # Print data in file
        file_content += field_name + "\n"
        file_content += res + "\n"
    return file_content
    
def common_tempopar(ModelDictionary):
    ModelDictionary_Connection = sqlite3.connect(ModelDictionary)
    T = "Select  Champ, Default_Value_Datamill, defaultValueOtherSource, IFNULL([defaultValueOtherSource],  [Default_Value_Datamill]) As dv From Variables Where ((model='stics') AND ([Table]='st_tempopar')) OR ((model='stics') AND ([Table]='st_tempopar_2')) OR ((model='stics') AND ([Table]='st_tempopar_3'));"
    DT = pd.read_sql_query(T,ModelDictionary_Connection)

    # Ajouter les résultats à file_content
    fileContent = ""
    fileContent += format_stics_data(DT, "codeminopt")
    fileContent += format_stics_data(DT, "iniprofil")
    fileContent += format_stics_data(DT, "codeprofmes")
    fileContent += format_stics_data(DT, "codeinitprec")
    fileContent += format_stics_data(DT, "codemsfinal")
    fileContent += format_stics_data(DT, "codeactimulch")
    fileContent += format_stics_data(DT, "codefrmur")
    fileContent += format_stics_data(DT, "codemicheur")
    fileContent += format_stics_data(DT, "codeoutscient")
    # codeseprapport is forced to 2, which makes STICS separate the report
    # columns with separateurrapport (';'), the separator create_df_summary
    # and create_df_daily read the reports with. ModelsDictionary still
    # carries 1, and sticsrun.sh used to patch the generated file at run time
    # with a GNU-only `sed -i -z`. Generating the right value instead drops
    # both the shell dependency and one rewrite of tempopar.sti per
    # simulation.
    fileContent += "codeseprapport\n2\n"
    fileContent += format_stics_data(DT, "separateurrapport")
    fileContent += format_stics_data(DT, "codesensibilite")
    fileContent += format_stics_data(DT, "codesnow")
    fileContent += format_stics_data(DT, "flagecriture")
    fileContent += format_stics_data(DT, "parsurrg")
    fileContent += format_stics_data(DT, "coefb")
    fileContent += format_stics_data(DT, "proprac")
    fileContent += format_stics_data(DT, "y0msrac")
    fileContent += format_stics_data(DT, "khaut")
    fileContent += format_stics_data(DT, "dacohes")
    fileContent += format_stics_data(DT, "daseuilbas")
    fileContent += format_stics_data(DT, "daseuilhaut")
    fileContent += format_stics_data(DT, "beta")
    fileContent += format_stics_data(DT, "lvopt")
    fileContent += format_stics_data(DT, "rayon")
    fileContent += format_stics_data(DT, "difN")
    fileContent += format_stics_data(DT, "concrr")
    fileContent += format_stics_data(DT, "plNmin")
    fileContent += format_stics_data(DT, "irrlev")
    fileContent += format_stics_data(DT, "QNpltminINN")
    fileContent += format_stics_data(DT, "codesymbiose")
    fileContent += format_stics_data(DT, "codefxn")
    fileContent += format_stics_data(DT, "FTEMh")
    fileContent += format_stics_data(DT, "FTEMha")
    fileContent += format_stics_data(DT, "TREFh")
    fileContent += format_stics_data(DT, "FTEMr")
    fileContent += format_stics_data(DT, "FTEMra")
    fileContent += format_stics_data(DT, "TREFr")
    fileContent += format_stics_data(DT, "FINERT")
    fileContent += format_stics_data(DT, "FMIN1")
    fileContent += format_stics_data(DT, "FMIN2")
    fileContent += format_stics_data(DT, "FMIN3")
    fileContent += format_stics_data(DT, "Wh")
    fileContent += format_stics_data(DT, "pHminvol")
    fileContent += format_stics_data(DT, "pHmaxvol")
    fileContent += format_stics_data(DT, "Vabs2")
    fileContent += format_stics_data(DT, "Xorgmax")
    fileContent += format_stics_data(DT, "hminm")
    fileContent += format_stics_data(DT, "hoptm")
    fileContent += format_stics_data(DT, "alphaph")
    fileContent += format_stics_data(DT, "dphvolmax")
    fileContent += format_stics_data(DT, "phvols")
    fileContent += format_stics_data(DT, "fhminsat")
    fileContent += format_stics_data(DT, "fredkN")
    fileContent += format_stics_data(DT, "fredlN")
    fileContent += format_stics_data(DT, "fNCbiomin")
    fileContent += format_stics_data(DT, "fredNsup")
    fileContent += format_stics_data(DT, "Primingmax")
    fileContent += format_stics_data(DT, "hminn")
    fileContent += format_stics_data(DT, "hoptn")
    fileContent += format_stics_data(DT, "pHminnit")
    fileContent += format_stics_data(DT, "pHmaxnit")
    fileContent += format_stics_data(DT, "nh4_min")
    fileContent += format_stics_data(DT, "pHminden")
    fileContent += format_stics_data(DT, "pHmaxden")
    fileContent += format_stics_data(DT, "wfpsc")
    fileContent += format_stics_data(DT, "tdenitopt_gauss")
    fileContent += format_stics_data(DT, "scale_tdenitopt")
    fileContent += format_stics_data(DT, "Kd")
    fileContent += format_stics_data(DT, "k_desat")
    fileContent += format_stics_data(DT, "code_vnit")
    fileContent += format_stics_data(DT, "fnx")
    fileContent += format_stics_data(DT, "vnitmax")
    fileContent += format_stics_data(DT, "Kamm")
    fileContent += format_stics_data(DT, "code_tnit")
    fileContent += format_stics_data(DT, "tnitmin")
    fileContent += format_stics_data(DT, "tnitopt")
    fileContent += format_stics_data(DT, "tnitopt2")
    fileContent += format_stics_data(DT, "tnitmax")
    fileContent += format_stics_data(DT, "tnitopt_gauss")
    fileContent += format_stics_data(DT, "scale_tnitopt")
    fileContent += format_stics_data(DT, "code_rationit")
    fileContent += format_stics_data(DT, "rationit", 6)
    fileContent += format_stics_data(DT, "code_hourly_wfps_nit")
    fileContent += format_stics_data(DT, "code_pdenit")
    fileContent += format_stics_data(DT, "cmin_pdenit")
    fileContent += format_stics_data(DT, "cmax_pdenit")
    fileContent += format_stics_data(DT, "min_pdenit")
    fileContent += format_stics_data(DT, "max_pdenit")
    fileContent += format_stics_data(DT, "code_ratiodenit")
    fileContent += format_stics_data(DT, "ratiodenit")
    fileContent += format_stics_data(DT, "code_hourly_wfps_denit")
    fileContent += format_stics_data(DT, "pminruis")
    fileContent += format_stics_data(DT, "diftherm")
    fileContent += format_stics_data(DT, "bformnappe")
    fileContent += format_stics_data(DT, "rdrain")
    fileContent += format_stics_data(DT, "psihumin")
    fileContent += format_stics_data(DT, "psihucc")
    fileContent += format_stics_data(DT, "prophumtasssem")
    fileContent += format_stics_data(DT, "prophumtassrec")
    fileContent += format_stics_data(DT, "codhnappe")
    fileContent += format_stics_data(DT, "distdrain", 2, 0)
    fileContent += format_stics_data(DT, "proflabour")
    fileContent += format_stics_data(DT, "proftravmin")
    fileContent += format_stics_data(DT, "codetycailloux")
    fileContent += format_stics_data(DT, "masvolcx", 5, 1)
    fileContent += format_stics_data(DT, "hcccx", 5, 1)
    fileContent += format_stics_data(DT, "masvolcx", 5, 2)
    fileContent += format_stics_data(DT, "hcccx", 5, 2)
    fileContent += format_stics_data(DT, "masvolcx", 5, 3)
    fileContent += format_stics_data(DT, "hcccx", 5, 3)
    fileContent += format_stics_data(DT, "masvolcx", 5, 4)
    fileContent += format_stics_data(DT, "hcccx", 5, 4)
    fileContent += format_stics_data(DT, "masvolcx", 5, 5)
    fileContent += format_stics_data(DT, "hcccx", 5, 5)
    fileContent += format_stics_data(DT, "masvolcx", 5, 6)
    fileContent += format_stics_data(DT, "hcccx", 5, 6)
    fileContent += format_stics_data(DT, "masvolcx", 5, 7)
    fileContent += format_stics_data(DT, "hcccx", 5, 7)
    fileContent += format_stics_data(DT, "masvolcx", 5, 8)
    fileContent += format_stics_data(DT, "hcccx", 5, 8)
    fileContent += format_stics_data(DT, "masvolcx", 5, 9)
    fileContent += format_stics_data(DT, "hcccx", 5, 9)
    fileContent += format_stics_data(DT, "masvolcx", 5, 10)
    fileContent += format_stics_data(DT, "hcccx", 5, 10)
    fileContent += format_stics_data(DT, "codetypeng")
    fileContent += format_stics_data(DT, "engamm", 5, 1)
    fileContent += format_stics_data(DT, "orgeng", 5, 1)
    fileContent += format_stics_data(DT, "deneng", 5, 1)
    fileContent += format_stics_data(DT, "voleng", 5, 1)
    fileContent += format_stics_data(DT, "engamm", 5, 2)
    fileContent += format_stics_data(DT, "orgeng", 5, 2)
    fileContent += format_stics_data(DT, "deneng", 5, 2)
    fileContent += format_stics_data(DT, "voleng", 5, 2)
    fileContent += format_stics_data(DT, "engamm", 5, 3)
    fileContent += format_stics_data(DT, "orgeng", 5, 3)
    fileContent += format_stics_data(DT, "deneng", 5, 3)
    fileContent += format_stics_data(DT, "voleng", 5, 3)
    fileContent += format_stics_data(DT, "engamm", 5, 4)
    fileContent += format_stics_data(DT, "orgeng", 5, 4)
    fileContent += format_stics_data(DT, "deneng", 5, 4)
    fileContent += format_stics_data(DT, "voleng", 5, 4)
    fileContent += format_stics_data(DT, "engamm", 5, 5)
    fileContent += format_stics_data(DT, "orgeng", 5, 5)
    fileContent += format_stics_data(DT, "deneng", 5, 5)
    fileContent += format_stics_data(DT, "voleng", 5, 5)
    fileContent += format_stics_data(DT, "engamm", 5, 6)
    fileContent += format_stics_data(DT, "orgeng", 5, 6)
    fileContent += format_stics_data(DT, "deneng", 5, 6)
    fileContent += format_stics_data(DT, "voleng", 5, 6)
    fileContent += format_stics_data(DT, "engamm", 5, 7)
    fileContent += format_stics_data(DT, "orgeng", 5, 7)
    fileContent += format_stics_data(DT, "deneng", 5, 7)
    fileContent += format_stics_data(DT, "voleng", 5, 7)
    fileContent += format_stics_data(DT, "engamm", 5, 8)
    fileContent += format_stics_data(DT, "orgeng", 5, 8)
    fileContent += format_stics_data(DT, "deneng", 5, 8)
    fileContent += format_stics_data(DT, "voleng", 5, 8)
    fileContent += format_stics_data(DT, "codetypres")

    fileContent += format_stics_data(DT, "CroCo", 5, 1)
    fileContent += format_stics_data(DT, "akres", 5, 1)
    fileContent += format_stics_data(DT, "bkres", 5, 1)
    fileContent += format_stics_data(DT, "awb", 5, 1)
    fileContent += format_stics_data(DT, "bwb", 5, 1)
    fileContent += format_stics_data(DT, "cwb", 5, 1)
    fileContent += format_stics_data(DT, "ahres", 5, 1)
    fileContent += format_stics_data(DT, "bhres", 5, 1)
    fileContent += format_stics_data(DT, "kbio", 5, 1)
    fileContent += format_stics_data(DT, "yres", 5, 1)
    fileContent += format_stics_data(DT, "CNresmin", 5, 1)
    fileContent += format_stics_data(DT, "CNresmax", 5, 1)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 1)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 1)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 1)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 1)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 1)

    fileContent += format_stics_data(DT, "CroCo", 5, 2)
    fileContent += format_stics_data(DT, "akres", 5, 2)
    fileContent += format_stics_data(DT, "bkres", 5, 2)
    fileContent += format_stics_data(DT, "awb", 5, 2)
    fileContent += format_stics_data(DT, "bwb", 5, 2)
    fileContent += format_stics_data(DT, "cwb", 5, 2)
    fileContent += format_stics_data(DT, "ahres", 5, 2)
    fileContent += format_stics_data(DT, "bhres", 5, 2)
    fileContent += format_stics_data(DT, "kbio", 5, 2)
    fileContent += format_stics_data(DT, "yres", 5, 2)
    fileContent += format_stics_data(DT, "CNresmin", 5, 2)
    fileContent += format_stics_data(DT, "CNresmax", 5, 2)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 2)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 2)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 2)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 2)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 2)

    fileContent += format_stics_data(DT, "CroCo", 5, 3)
    fileContent += format_stics_data(DT, "akres", 5, 3)
    fileContent += format_stics_data(DT, "bkres", 5, 3)
    fileContent += format_stics_data(DT, "awb", 5, 3)
    fileContent += format_stics_data(DT, "bwb", 5, 3)
    fileContent += format_stics_data(DT, "cwb", 5, 3)
    fileContent += format_stics_data(DT, "ahres", 5, 3)
    fileContent += format_stics_data(DT, "bhres", 5, 3)
    fileContent += format_stics_data(DT, "kbio", 5, 3)
    fileContent += format_stics_data(DT, "yres", 5, 3)
    fileContent += format_stics_data(DT, "CNresmin", 5, 3)
    fileContent += format_stics_data(DT, "CNresmax", 5, 3)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 3)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 3)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 3)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 3)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 3)

    fileContent += format_stics_data(DT, "CroCo", 5, 4)
    fileContent += format_stics_data(DT, "akres", 5, 4)
    fileContent += format_stics_data(DT, "bkres", 5, 4)
    fileContent += format_stics_data(DT, "awb", 5, 4)
    fileContent += format_stics_data(DT, "bwb", 5, 4)
    fileContent += format_stics_data(DT, "cwb", 5, 4)
    fileContent += format_stics_data(DT, "ahres", 5, 4)
    fileContent += format_stics_data(DT, "bhres", 5, 4)
    fileContent += format_stics_data(DT, "kbio", 5, 4)
    fileContent += format_stics_data(DT, "yres", 5, 4)
    fileContent += format_stics_data(DT, "CNresmin", 5, 4)
    fileContent += format_stics_data(DT, "CNresmax", 5, 4)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 4)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 4)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 4)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 4)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 4)

    fileContent += format_stics_data(DT, "CroCo", 5, 5)
    fileContent += format_stics_data(DT, "akres", 5, 5)
    fileContent += format_stics_data(DT, "bkres", 5, 5)
    fileContent += format_stics_data(DT, "awb", 5, 5)
    fileContent += format_stics_data(DT, "bwb", 5, 5)
    fileContent += format_stics_data(DT, "cwb", 5, 5)
    fileContent += format_stics_data(DT, "ahres", 5, 5)
    fileContent += format_stics_data(DT, "bhres", 5, 5)
    fileContent += format_stics_data(DT, "kbio", 5, 5)
    fileContent += format_stics_data(DT, "yres", 5, 5)
    fileContent += format_stics_data(DT, "CNresmin", 5, 5)
    fileContent += format_stics_data(DT, "CNresmax", 5, 5)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 5)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 5)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 5)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 5)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 5)

    fileContent += format_stics_data(DT, "CroCo", 5, 6)
    fileContent += format_stics_data(DT, "akres", 5, 6)
    fileContent += format_stics_data(DT, "bkres", 5, 6)
    fileContent += format_stics_data(DT, "awb", 5, 6)
    fileContent += format_stics_data(DT, "bwb", 5, 6)
    fileContent += format_stics_data(DT, "cwb", 5, 6)
    fileContent += format_stics_data(DT, "ahres", 5, 6)
    fileContent += format_stics_data(DT, "bhres", 5, 6)
    fileContent += format_stics_data(DT, "kbio", 5, 6)
    fileContent += format_stics_data(DT, "yres", 5, 6)
    fileContent += format_stics_data(DT, "CNresmin", 5, 6)
    fileContent += format_stics_data(DT, "CNresmax", 5, 6)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 6)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 6)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 6)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 6)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 6)

    fileContent += format_stics_data(DT, "CroCo", 5, 7)
    fileContent += format_stics_data(DT, "akres", 5, 7)
    fileContent += format_stics_data(DT, "bkres", 5, 7)
    fileContent += format_stics_data(DT, "awb", 5, 7)
    fileContent += format_stics_data(DT, "bwb", 5, 7)
    fileContent += format_stics_data(DT, "cwb", 5, 7)
    fileContent += format_stics_data(DT, "ahres", 5, 7)
    fileContent += format_stics_data(DT, "bhres", 5, 7)
    fileContent += format_stics_data(DT, "kbio", 5, 7)

    fileContent += format_stics_data(DT, "yres", 5, 7)
    fileContent += format_stics_data(DT, "CNresmin", 5, 7)
    fileContent += format_stics_data(DT, "CNresmax", 5, 7)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 7)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 7)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 7)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 7)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 7)

    fileContent += format_stics_data(DT, "CroCo", 5, 8)
    fileContent += format_stics_data(DT, "akres", 5, 8)
    fileContent += format_stics_data(DT, "bkres", 5, 8)
    fileContent += format_stics_data(DT, "awb", 5, 8)
    fileContent += format_stics_data(DT, "bwb", 5, 8)
    fileContent += format_stics_data(DT, "cwb", 5, 8)
    fileContent += format_stics_data(DT, "ahres", 5, 8)
    fileContent += format_stics_data(DT, "bhres", 5, 8)
    fileContent += format_stics_data(DT, "kbio", 5, 8)
    fileContent += format_stics_data(DT, "yres", 5, 8)
    fileContent += format_stics_data(DT, "CNresmin", 5, 8)
    fileContent += format_stics_data(DT, "CNresmax", 5, 8)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 8)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 8)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 8)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 8)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 8)

    fileContent += format_stics_data(DT, "CroCo", 5, 9)
    fileContent += format_stics_data(DT, "akres", 5, 9)
    fileContent += format_stics_data(DT, "bkres", 5, 9)
    fileContent += format_stics_data(DT, "awb", 5, 9)
    fileContent += format_stics_data(DT, "bwb", 5, 9)
    fileContent += format_stics_data(DT, "cwb", 5, 9)
    fileContent += format_stics_data(DT, "ahres", 5, 9)
    fileContent += format_stics_data(DT, "bhres", 5, 9)
    fileContent += format_stics_data(DT, "kbio", 5, 9)
    fileContent += format_stics_data(DT, "yres", 5, 9)
    fileContent += format_stics_data(DT, "CNresmin", 5, 9)
    fileContent += format_stics_data(DT, "CNresmax", 5, 9)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 9)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 9)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 9)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 9)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 9)

    fileContent += format_stics_data(DT, "CroCo", 5, 10)
    fileContent += format_stics_data(DT, "akres", 5, 10)
    fileContent += format_stics_data(DT, "bkres", 5, 10)
    fileContent += format_stics_data(DT, "awb", 5, 10)
    fileContent += format_stics_data(DT, "bwb", 5, 10)
    fileContent += format_stics_data(DT, "cwb", 5, 10)
    fileContent += format_stics_data(DT, "ahres", 5, 10)
    fileContent += format_stics_data(DT, "bhres", 5, 10)
    fileContent += format_stics_data(DT, "kbio", 5, 10)
    fileContent += format_stics_data(DT, "yres", 5, 10)
    fileContent += format_stics_data(DT, "CNresmin", 5, 10)
    fileContent += format_stics_data(DT, "CNresmax", 5, 10)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 10)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 10)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 10)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 10)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 10)

    fileContent += format_stics_data(DT, "CroCo", 5, 11)
    fileContent += format_stics_data(DT, "akres", 5, 11)
    fileContent += format_stics_data(DT, "bkres", 5, 11)
    fileContent += format_stics_data(DT, "awb", 5, 11)
    fileContent += format_stics_data(DT, "bwb", 5, 11)
    fileContent += format_stics_data(DT, "cwb", 5, 11)
    fileContent += format_stics_data(DT, "ahres", 5, 11)
    fileContent += format_stics_data(DT, "bhres", 5, 11)
    fileContent += format_stics_data(DT, "kbio", 5, 11)
    fileContent += format_stics_data(DT, "yres", 5, 11)
    fileContent += format_stics_data(DT, "CNresmin", 5, 11)
    fileContent += format_stics_data(DT, "CNresmax", 5, 11)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 11)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 11)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 11)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 11)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 11)

    fileContent += format_stics_data(DT, "CroCo", 5, 12)
    fileContent += format_stics_data(DT, "akres", 5, 12)
    fileContent += format_stics_data(DT, "bkres", 5, 12)
    fileContent += format_stics_data(DT, "awb", 5, 12)
    fileContent += format_stics_data(DT, "bwb", 5, 12)
    fileContent += format_stics_data(DT, "cwb", 5, 12)
    fileContent += format_stics_data(DT, "ahres", 5, 12)
    fileContent += format_stics_data(DT, "bhres", 5, 12)
    fileContent += format_stics_data(DT, "kbio", 5, 12)
    fileContent += format_stics_data(DT, "yres", 5, 12)
    fileContent += format_stics_data(DT, "CNresmin", 5, 12)
    fileContent += format_stics_data(DT, "CNresmax", 5, 12)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 12)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 12)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 12)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 12)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 12)

    fileContent += format_stics_data(DT, "CroCo", 5, 13)
    fileContent += format_stics_data(DT, "akres", 5, 13)
    fileContent += format_stics_data(DT, "bkres", 5, 13)
    fileContent += format_stics_data(DT, "awb", 5, 13)
    fileContent += format_stics_data(DT, "bwb", 5, 13)
    fileContent += format_stics_data(DT, "cwb", 5, 13)
    fileContent += format_stics_data(DT, "ahres", 5, 13)
    fileContent += format_stics_data(DT, "bhres", 5, 13)
    fileContent += format_stics_data(DT, "kbio", 5, 13)
    fileContent += format_stics_data(DT, "yres", 5, 13)
    fileContent += format_stics_data(DT, "CNresmin", 5, 13)
    fileContent += format_stics_data(DT, "CNresmax", 5, 13)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 13)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 13)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 13)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 13)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 13)

    fileContent += format_stics_data(DT, "CroCo", 5, 14)
    fileContent += format_stics_data(DT, "akres", 5, 14)
    fileContent += format_stics_data(DT, "bkres", 5, 14)
    fileContent += format_stics_data(DT, "awb", 5, 14)
    fileContent += format_stics_data(DT, "bwb", 5, 14)
    fileContent += format_stics_data(DT, "cwb", 5, 14)
    fileContent += format_stics_data(DT, "ahres", 5, 14)
    fileContent += format_stics_data(DT, "bhres", 5, 14)
    fileContent += format_stics_data(DT, "kbio", 5, 14)
    fileContent += format_stics_data(DT, "yres", 5, 14)
    fileContent += format_stics_data(DT, "CNresmin", 5, 14)
    fileContent += format_stics_data(DT, "CNresmax", 5, 14)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 14)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 14)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 14)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 14)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 14)

    fileContent += format_stics_data(DT, "CroCo", 5, 15)
    fileContent += format_stics_data(DT, "akres", 5, 15)
    fileContent += format_stics_data(DT, "bkres", 5, 15)
    fileContent += format_stics_data(DT, "awb", 5, 15)
    fileContent += format_stics_data(DT, "bwb", 5, 15)
    fileContent += format_stics_data(DT, "cwb", 5, 15)
    fileContent += format_stics_data(DT, "ahres", 5, 15)
    fileContent += format_stics_data(DT, "bhres", 5, 15)
    fileContent += format_stics_data(DT, "kbio", 5, 15)
    fileContent += format_stics_data(DT, "yres", 5, 15)
    fileContent += format_stics_data(DT, "CNresmin", 5, 15)
    fileContent += format_stics_data(DT, "CNresmax", 5, 15)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 15)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 15)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 15)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 15)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 15)

    fileContent += format_stics_data(DT, "CroCo", 5, 16)
    fileContent += format_stics_data(DT, "akres", 5, 16)
    fileContent += format_stics_data(DT, "bkres", 5, 16)
    fileContent += format_stics_data(DT, "awb", 5, 16)
    fileContent += format_stics_data(DT, "bwb", 5, 16)
    fileContent += format_stics_data(DT, "cwb", 5, 16)
    fileContent += format_stics_data(DT, "ahres", 5, 16)
    fileContent += format_stics_data(DT, "bhres", 5, 16)
    fileContent += format_stics_data(DT, "kbio", 5, 16)
    fileContent += format_stics_data(DT, "yres", 5, 16)
    fileContent += format_stics_data(DT, "CNresmin", 5, 16)
    fileContent += format_stics_data(DT, "CNresmax", 5, 16)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 16)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 16)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 16)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 16)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 16)

    fileContent += format_stics_data(DT, "CroCo", 5, 17)
    fileContent += format_stics_data(DT, "akres", 5, 17)
    fileContent += format_stics_data(DT, "bkres", 5, 17)
    fileContent += format_stics_data(DT, "awb", 5, 17)
    fileContent += format_stics_data(DT, "bwb", 5, 17)
    fileContent += format_stics_data(DT, "cwb", 5, 17)
    fileContent += format_stics_data(DT, "ahres", 5, 17)
    fileContent += format_stics_data(DT, "bhres", 5, 17)
    fileContent += format_stics_data(DT, "kbio", 5, 17)
    fileContent += format_stics_data(DT, "yres", 5, 17)
    fileContent += format_stics_data(DT, "CNresmin", 5, 17)
    fileContent += format_stics_data(DT, "CNresmax", 5, 17)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 17)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 17)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 17)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 17)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 17)

    fileContent += format_stics_data(DT, "CroCo", 5, 18)
    fileContent += format_stics_data(DT, "akres", 5, 18)
    fileContent += format_stics_data(DT, "bkres", 5, 18)
    fileContent += format_stics_data(DT, "awb", 5, 18)
    fileContent += format_stics_data(DT, "bwb", 5, 18)
    fileContent += format_stics_data(DT, "cwb", 5, 18)
    fileContent += format_stics_data(DT, "ahres", 5, 18)
    fileContent += format_stics_data(DT, "bhres", 5, 18)
    fileContent += format_stics_data(DT, "kbio", 5, 18)
    fileContent += format_stics_data(DT, "yres", 5, 18)
    fileContent += format_stics_data(DT, "CNresmin", 5, 18)
    fileContent += format_stics_data(DT, "CNresmax", 5, 18)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 18)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 18)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 18)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 18)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 18)

    fileContent += format_stics_data(DT, "CroCo", 5, 19)
    fileContent += format_stics_data(DT, "akres", 5, 19)
    fileContent += format_stics_data(DT, "bkres", 5, 19)
    fileContent += format_stics_data(DT, "awb", 5, 19)
    fileContent += format_stics_data(DT, "bwb", 5, 19)
    fileContent += format_stics_data(DT, "cwb", 5, 19)
    fileContent += format_stics_data(DT, "ahres", 5, 19)
    fileContent += format_stics_data(DT, "bhres", 5, 19)
    fileContent += format_stics_data(DT, "kbio", 5, 19)
    fileContent += format_stics_data(DT, "yres", 5, 19)
    fileContent += format_stics_data(DT, "CNresmin", 5, 19)
    fileContent += format_stics_data(DT, "CNresmax", 5, 19)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 19)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 19)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 19)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 19)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 19)

    fileContent += format_stics_data(DT, "CroCo", 5, 20)
    fileContent += format_stics_data(DT, "akres", 5, 20)
    fileContent += format_stics_data(DT, "bkres", 5, 20)
    fileContent += format_stics_data(DT, "awb", 5, 20)
    fileContent += format_stics_data(DT, "bwb", 5, 20)
    fileContent += format_stics_data(DT, "cwb", 5, 20)
    fileContent += format_stics_data(DT, "ahres", 5, 20)
    fileContent += format_stics_data(DT, "bhres", 5, 20)
    fileContent += format_stics_data(DT, "kbio", 5, 20)
    fileContent += format_stics_data(DT, "yres", 5, 20)
    fileContent += format_stics_data(DT, "CNresmin", 5, 20)
    fileContent += format_stics_data(DT, "CNresmax", 5, 20)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 20)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 20)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 20)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 20)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 20)

    fileContent += format_stics_data(DT, "CroCo", 5, 21)
    fileContent += format_stics_data(DT, "akres", 5, 21)
    fileContent += format_stics_data(DT, "bkres", 5, 21)
    fileContent += format_stics_data(DT, "awb", 5, 21)
    fileContent += format_stics_data(DT, "bwb", 5, 21)
    fileContent += format_stics_data(DT, "cwb", 5, 21)
    fileContent += format_stics_data(DT, "ahres", 5, 21)
    fileContent += format_stics_data(DT, "bhres", 5, 21)
    fileContent += format_stics_data(DT, "kbio", 5, 21)
    fileContent += format_stics_data(DT, "yres", 5, 21)
    fileContent += format_stics_data(DT, "CNresmin", 5, 21)
    fileContent += format_stics_data(DT, "CNresmax", 5, 21)
    fileContent += format_stics_data(DT, "qmulchruis0", 5, 21)
    fileContent += format_stics_data(DT, "mouillabilmulch", 5, 21)
    fileContent += format_stics_data(DT, "kcouvmlch", 5, 21)
    fileContent += format_stics_data(DT, "albedomulchresidus", 5, 21)
    fileContent += format_stics_data(DT, "Qmulchdec", 5, 21)

    fileContent += "\n"
    ModelDictionary_Connection.close()
    return fileContent


def format_stics_data(row, champ, precision=5, field_it=0):
    res = ""
    type_data = ""
    data = None
    file_content = ""
    field_name = champ

    # For repeated fields, build field name
    if field_it != 0:
        champ = champ + str(field_it) 

    # Fetch data
    rw = row[row['Champ'] == champ]
    data = rw["dv"].values[0]
    res = ""

    # If type is string or int
    if isinstance(data, str) or isinstance(data, int):
        res = str(data)

    # If type is real
    if isinstance(data, float):
        tmp = float(data)
        if 0 < precision < 7:
            res = "{:.{}f}".format(tmp, precision)
        else:
            res = "{:0.3e}".format(tmp)
    # If cell is null
    if data is None:
        res = ""
    # Print data in file
    file_content += field_name + "\n"
    file_content += res + "\n"
    return file_content

def write_file(directory, filename, content):
    try:
        with open(os.path.join(directory, filename), "w", **text_files.WRITE) as f:
            f.write(content)
    except Exception as e:
        print(f"Error writing file {filename} in {directory}: {e}")
        
def process_chunk(chunk, idx, tpv6, tppar, rap, var, prof, options):
    """Run one chunk of simulations.

    ``tpv6``, ``tppar``, ``rap``, ``var`` and ``prof`` are the STICS
    templates this run generated; everything constant across the run is
    in ``options``, a :class:`~modfilegen.run_options.RunOptions` built
    once in ``main()``.
    """
    import psutil
    import gc
    proc = psutil.Process(os.getpid())
    mem_before = proc.memory_info().rss / 1024**2  # MB
    mem_peak = mem_before
    mi = options.master_input
    md = options.models_dictionary
    directoryPath = options.directory_path
    pltfolder = options.cultivars
    tempDir = options.temp_dir
    dt = options.delete_intermediate
    dailyoutput = options.daily_output
    albedo_strategy = options.albedo_strategy
    # Resolved in main(): GlobalVariables does not cross into a loky worker,
    # so a worker that looked it up itself would always get the default.
    stics_executable = options.executable
    dataframes = []
    daily_dataframes = []
    profile_dataframes = []
    # Apply series of functions to each row in the chunk
    weathertable = {}
    soiltable = {}
    tempopar = {}
    tectable = {}
    initable = {}
    tmp_csv = os.path.join(directoryPath, f"chunk_{idx}.csv")
    tmp_daily_csv = os.path.join(directoryPath, f"chunk_{idx}_stics_daily.csv")
    tmp_profile_csv = os.path.join(directoryPath, f"chunk_{idx}_stics_profile.csv")
    
    
    # Clear caches periodically to prevent memory buildup
    CACHE_CLEAR_INTERVAL = 50000

    ModelDictionary_Connection = sqlite3.connect(md)
    MasterInput_Connection = sqlite3.connect(mi)
    coordinate_resolver = CoordinateResolver(MasterInput_Connection)
    coordinate_resolver.prefetch(row["idPoint"] for row in chunk)
    
    dataframes = []
        
    for i, row in enumerate(chunk):
        write_header = not os.path.exists(tmp_csv)
        # Periodically clear caches to free memory
        if i > 0 and i % CACHE_CLEAR_INTERVAL == 0:
            print(f"🗑️ Clearing caches at row {i} to free memory", flush=True)
            weathertable.clear()
            soiltable.clear()
            tempopar.clear()
            tectable.clear()
            initable.clear()
            import gc
            gc.collect()
        print(f"Iteration {i}", flush=True)
        # Création du chemin du fichier
        simPath = os.path.join(tempDir, str(row["idsim"]), str(row["idPoint"]), str(row["StartYear"]))
        usmdir = os.path.join(tempDir, str(row["idsim"]))
            
        try:
            # Tempoparv6
            Path(usmdir).mkdir(parents=True, exist_ok=True)
            write_file(usmdir, "tempoparv6.sti", tpv6)

            # Tempopar
            tempoparid =  row["idOption"]
            if tempoparid not in tempopar:            
                tempoparConverter = sticstempoparconverter.SticsTempoparConverter()
                r = tempoparConverter.export(simPath, MasterInput_Connection, tppar, usmdir)
                tempopar[tempoparid] = r
                del tempoparConverter  # Free converter object
            else:
                write_file(usmdir, "tempopar.sti", tempopar[tempoparid])

            # Soil Station
            soilid =  row["idsoil"]
            if soilid not in soiltable:
                paramsolconverter = sticsparamsolconverter.SticsParamSolConverter()
                r1 = paramsolconverter.export(
                    simPath, ModelDictionary_Connection,
                    MasterInput_Connection, usmdir,
                    albedo_strategy=albedo_strategy)
                del paramsolconverter  # Free converter
                stationconverter = sticsstationconverter.SticsStationConverter()
                r2 = stationconverter.export(simPath, ModelDictionary_Connection, MasterInput_Connection, rap, var, prof, usmdir)         
                soiltable[soilid] = [r1, r2]
                del stationconverter  # Free converter
            else:
                write_file(usmdir, "param.sol", soiltable[soilid][0])
                write_file(usmdir, "station.txt", soiltable[soilid][1][0])
                write_file(usmdir, "snow_variables.txt",  soiltable[soilid][1][1])
                write_file(usmdir, "prof.mod",  prof)
                write_file(usmdir, "rap.mod",  rap)
                write_file(usmdir, "var.mod",  var)
            
            # NewTravail
            newtravailconverter = sticsnewtravailconverter.SticsNewTravailConverter()
            newtravailconverter.export(simPath, ModelDictionary_Connection, MasterInput_Connection, usmdir)
            del newtravailconverter  # Free converter
            
            # Init  
            iniid =  ".".join([str(row["idsoil"]), str(row["idIni"])])    
            if iniid not in initable:            
                ficiniconverter = sticsficiniconverter.SticsFicIniConverter()
                r = ficiniconverter.export(simPath, ModelDictionary_Connection, MasterInput_Connection, usmdir)
                initable[iniid] = r
                del ficiniconverter  # Free converter
            else:
                write_file(usmdir, "ficini.txt", initable[iniid])
            
            # Climat
            climid =  ".".join([str(row["idPoint"]), str(row["StartYear"])])
            if climid not in weathertable:
                climatconverter = sticsclimatconverter.SticsClimatConverter()
                r = climatconverter.export(simPath, ModelDictionary_Connection, MasterInput_Connection, usmdir)
                weathertable[climid] = r
                del climatconverter  # Free converter
            else:
                write_file(usmdir, "climat.txt", weathertable[climid])
            
            # Fictec1
            tecid =  ".".join([str(row["idMangt"]), str(row["idsoil"])]) 
            if tecid not in tectable:  
                fictec1converter = sticsfictec1converter.SticsFictec1Converter()
                r = fictec1converter.export(simPath, ModelDictionary_Connection, MasterInput_Connection, usmdir)
                tectable[tecid] = r
                del fictec1converter  # Free converter
            else:
                write_file(usmdir, "fictec1.txt", tectable[tecid])
            
            # Ficplt1   
            ficplt1converter = sticsficplt1converter.SticsFicplt1Converter()
            ficplt1converter.export(simPath, MasterInput_Connection, pltfolder, usmdir)
            del ficplt1converter  # Free converter

            # run stics
            try:
                result = sticsrunner.run_stics(
                    usmdir, tempDir, dt, dailyoutput,
                    executable=stics_executable,
                )
            except subprocess.TimeoutExpired as e:
                print(f"⏰ STICS run timed out for {usmdir}. Killing...")
                # Forcefully terminate the process if it hangs
                #result.kill()  # Python 3.9+
                raise e

            except subprocess.CalledProcessError as e:
                print(f"❌ STICS run failed for {usmdir} with return code {e.returncode}")
                print("STDOUT:\n", e.stdout)
                print("STDERR:\n", e.stderr)
                #result.kill()  # Python 3.9+
                raise e  # skip to next simulation
            except Exception as e:
                print(f"⚠️ Unexpected error for {usmdir}: {str(e)}")
                #result.kill()  # Python 3.9+
                raise e
            finally:
                # Cleanup: Close any open files or resources here
                pass  # Add cleanup logic if needed

            # get the file "mod_rapport.sti" in the usmdir directory
            mod_r = os.path.join(tempDir, f"mod_rapport_{str(row['idsim'])}.sti") 
            if not os.path.exists(mod_r):
                print(f"Warning: {mod_r} does not exist")
                continue
            df = create_df_summary(
                mod_r, coordinate_resolver.resolve(row["idPoint"])
            )
            dataframes.append(df)

            if dailyoutput == 1:
                daily_file = os.path.join(tempDir, f"mod_s_{row['idsim']}.sti")
                profile_file = os.path.join(tempDir, f"mod_profil_{row['idsim']}.sti")
                if os.path.exists(daily_file) and os.path.exists(profile_file):
                    daily_dataframes.append(create_df_daily(daily_file, row["idsim"]))
                    profile_dataframes.append(create_df_profile(profile_file, row["idsim"]))
                    os.remove(daily_file)
                    os.remove(profile_file)
                else:
                    print(
                        f"Warning: daily STICS outputs missing for {row['idsim']}",
                        flush=True,
                    )


            mem_peak_before = proc.memory_info().rss / 1024**2
 
            if len(dataframes) >= 15000:  # Write to CSV every 5000 dataframes
                mem_peak_before = proc.memory_info().rss / 1024**2
                batch_df = pd.concat(dataframes, ignore_index=True)
                batch_df.to_csv(tmp_csv, mode='a', header=write_header, index=False)
                df_total_mb = sum(df.memory_usage(deep=True).sum() for df in dataframes) / 1024**2
                mem_peak_after = proc.memory_info().rss / 1024**2
 
                print(f"Chunk {idx} - {len(dataframes)} DataFrames: "
                  f"DataFrame size={df_total_mb:.1f}MB, "
                  f"mem_peak_before RAM={mem_peak_before:.1f}MB, "
                  f"mem_peak_after RAM={mem_peak_after:.1f}MB, ",
                  flush=True)
                del batch_df  # Free the batch dataframe
                del dataframes[:]  # Clear the list of dataframes
                gc.collect()  # Force garbage collection to free memory
            if daily_dataframes:
                daily_batch = pd.concat(daily_dataframes, ignore_index=True)
                daily_batch.to_csv(
                    tmp_daily_csv,
                    mode="a",
                    header=not os.path.exists(tmp_daily_csv),
                    index=False,
                )
                del daily_batch
                del daily_dataframes[:]
            if profile_dataframes:
                profile_batch = pd.concat(profile_dataframes, ignore_index=True)
                profile_batch.to_csv(
                    tmp_profile_csv,
                    mode="a",
                    header=not os.path.exists(tmp_profile_csv),
                    index=False,
                )
                del profile_batch
                del profile_dataframes[:]
            os.remove(mod_r)
     
        except Exception as ex:
            print("Error during Running STICS  :", ex)
            traceback.print_exc()
            raise

    if dataframes:
        batch_df = pd.concat(dataframes, ignore_index=True)
        batch_df.to_csv(tmp_csv, mode='a', header=(not os.path.exists(tmp_csv)), index=False)
        del batch_df
        del dataframes[:]
        gc.collect() 

    if daily_dataframes:
        daily_batch = pd.concat(daily_dataframes, ignore_index=True)
        daily_batch.to_csv(
            tmp_daily_csv,
            mode="a",
            header=not os.path.exists(tmp_daily_csv),
            index=False,
        )
        del daily_batch
        del daily_dataframes[:]
        gc.collect()

    if profile_dataframes:
        profile_batch = pd.concat(profile_dataframes, ignore_index=True)
        profile_batch.to_csv(
            tmp_profile_csv,
            mode="a",
            header=not os.path.exists(tmp_profile_csv),
            index=False,
        )
        del profile_batch
        del profile_dataframes[:]
        gc.collect()
    
    if not os.path.exists(tmp_csv):
        print("No dataframes to concatenate.")
        ModelDictionary_Connection.close()
        MasterInput_Connection.close()
        # Clear all caches
        weathertable.clear()
        soiltable.clear()
        tempopar.clear()
        tectable.clear()
        initable.clear()
        return None

    # close connections
    ModelDictionary_Connection.close()
    MasterInput_Connection.close()
    
    # Clear all caches before concatenation
    weathertable.clear()
    soiltable.clear()
    tempopar.clear()
    tectable.clear()
    initable.clear()
    
    # Concatenate in batches to reduce memory usage
    '''batch_size = 2000
    if len(dataframes) <= batch_size:
        result = pd.concat(dataframes, ignore_index=True)
        del dataframes  # Free the list
        return result
    
    result = pd.DataFrame()
    batches = []
    for i in range(0, len(dataframes), batch_size):
        batches 
        batch = dataframes[i:i+batch_size]
        batch_concat = pd.concat(batch, ignore_index=True)
        result = pd.concat([result, batch_concat], ignore_index=True)
        # Clear the batch to free memory
        del batch
        del batch_concat'''
    
    #del dataframes  # Free the list
    gc.collect()
    mem_after = proc.memory_info().rss / 1024**2
    print(f"Worker {os.getpid()} - mémoire: {mem_before:.0f}MB → {mem_after:.0f}MB (delta: {mem_after-mem_before:.0f}MB)", flush=True)
    return (
        tmp_csv,
        tmp_daily_csv if os.path.exists(tmp_daily_csv) else None,
        tmp_profile_csv if os.path.exists(tmp_profile_csv) else None,
    )
            
def export(MasterInput, ModelDictionary):
    MasterInput_Connection = sqlite3.connect(MasterInput)
    ModelDictionary_Connection = sqlite3.connect(ModelDictionary)
    try:
        print(f"dbMasterInput: {MasterInput}")
        print(f"dbModelsDictionary: {ModelDictionary}")
        # Set PRAGMA synchronous to OFF
        MasterInput_Connection.execute("PRAGMA synchronous = OFF")
        ModelDictionary_Connection.execute("PRAGMA synchronous = OFF")
        # Set PRAGMA journal_mode to WAL
        MasterInput_Connection.execute("PRAGMA journal_mode = WAL")
        ModelDictionary_Connection.execute("PRAGMA journal_mode = WAL")
        # Run full checkpoint
        MasterInput_Connection.execute("PRAGMA wal_checkpoint(FULL)")
    except Exception as ex:
        print(f"Connection Error: {ex}")
    

    try:
        cursor = MasterInput_Connection.cursor()
        cursor2 = ModelDictionary_Connection.cursor()
        
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_idsim ON SimUnitList (idsim);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_idPoint_year ON RaClimateD (idPoint, year);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_idPoint ON RaClimateD (idPoint);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_idCoord ON Coordinates (idPoint);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_idMangt ON CropManagement (idMangt);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_idsoil ON Soil (IdSoil);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_idsoill ON Soil (Lower(IdSoil));")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_idsoiltl ON SoilTypes (Lower(SoilTextureType));")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_idoption ON SimulationOptions (idOptions);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_cultivars ON ListCultivars (idCultivar);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_cultopt ON ListCultivars (CodePSpecies);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_cultoptspec ON ListCultOption (CodePSpecies);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_orga ON OrganicFOperations (idFertOrga);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_orga_res ON OrganicFOperations (TypeResidues);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_res ON ListResidues (TypeResidues);")
        cursor2.execute("CREATE INDEX IF NOT EXISTS idx_model_table ON Variables (model, [Table]);")
        MasterInput_Connection.commit()
        ModelDictionary_Connection.commit()
        print("Indexes created successfully!")

    except sqlite3.Error as e:
        print(f"Error creating indexes: {e}")
    MasterInput_Connection.close()
    ModelDictionary_Connection.close()
    
    # convert this code from vb to python:
def fetch_data_from_sqlite(masterInput):
    conn = sqlite3.connect(masterInput)
    df = pd.read_sql_query(f"SELECT * FROM SimUnitList", conn)
    rows = df.to_dict(orient='records')
    conn.close()
    return rows
    
    
def chunk_data(data, parts, chunk_size):    # values, num_sublists 
    #sublist_size = max(len(data) // chunk_size, 3)
    #return [data[i:i + sublist_size] for i in range(0, len(data), sublist_size)]
    k, m = divmod(len(data), parts * chunk_size)
    sublists = [data[i * k + min(i, m):(i + 1) * k + min(i + 1, m)] for i in range(parts * chunk_size)]
    return sublists

def process_chunk_safe(idx, chunk, tpv6, tppar, rap, var, prof, options):
    """``process_chunk`` with its traceback brought back to the parent.

    The arguments are spelled out rather than splatted from a tuple: a
    splat makes a forgotten argument a default three layers down instead
    of a TypeError here.
    """
    try:
        chunk_df = process_chunk(chunk, idx, tpv6, tppar, rap, var, prof, options)
        return idx, chunk_df, None
    except Exception:
        return idx, None, traceback.format_exc()
    
    
def main():
    import gc
    import psutil
    from glob import glob
    import uuid
    proc = psutil.Process(os.getpid())
    
    mi = GlobalVariables.get("dbMasterInput")
    md = GlobalVariables.get("dbModelsDictionary")
    directoryPath = GlobalVariables.get("directorypath", os.getcwd())
    pltfolder = GlobalVariables.get("pltfolder")
    nthreads = GlobalVariables.get("nthreads", 4)
    dt = GlobalVariables.get("dt", 1)
    parts = GlobalVariables.get("parts", 1)
    tempDir = GlobalVariables.get("tempDir")
    package = GlobalVariables.get("package")
    resume_stics = GlobalVariables.get("resume_stics", 0)
    dailyoutput = int(GlobalVariables.get("dailyoutput", 0))

    if not mi or not md:
        raise ValueError("dbMasterInput and dbModelsDictionary must be set in GlobalVariables")

    output_configuration = OutputConfiguration.from_files(
        GlobalVariables.get("outputVariablesConfig"),
        GlobalVariables.get("outputSelectionsConfig"),
        GlobalVariables.get("profileVariablesConfig"),
    )
    output_selection = GlobalVariables.get("outputSelection", "legacy")

    os.makedirs(directoryPath, exist_ok=True)
    os.makedirs(tempDir, exist_ok=True)
    
    stics_params = os.path.join(package, "data", "stics_params")
    if not os.path.exists(stics_params):
        rap = common_rap(output_configuration, output_selection)
        var = daily_variables()
        prof = common_prof()
    else:
        rapfile = os.path.join(stics_params, "rap.mod")
        with open(rapfile, "r", **text_files.READ) as f:
            rap_template = f.read()
        rap = common_rap(output_configuration, output_selection, rap_template)
        # A var.mod placed by hand still wins, because somebody put it
        # there on purpose -- but it is announced, so a --daily-selection
        # that is being ignored says so instead of being overruled in
        # silence.
        varfile = os.path.join(stics_params, "var.mod")
        if os.path.exists(varfile):
            with open(varfile, "r", **text_files.READ) as f:
                var = f.read()
            print(
                f"ℹ️  var.mod taken from {varfile}; --daily-selection is"
                " ignored",
                flush=True,
            )
        else:
            var = daily_variables()
        proffile = os.path.join(stics_params, "prof.mod")
        with open(proffile, "r", **text_files.READ) as f:
            prof = f.read()
    export(mi, md)

    tppar = common_tempopar(md)
    tpv6 = common_tempoparv6(md)

    data = keep_simulations_with_weather(
        fetch_data_from_sqlite(mi), mi, "Stics", directoryPath
    )
    
    if resume_stics == 1:
        result_path = glob(os.path.join(directoryPath, "*_stics.csv"))
        if result_path:
            result_path = result_path[0]
            completed = set()
            print(f"Resuming from existing result file: {result_path}", flush=True)
            for chunk in pd.read_csv(result_path, usecols=["Idsim"], chunksize=200000):
                completed.update(chunk["Idsim"].astype(str).unique())
            data = [row for row in data if row['Idsim'] not in completed]
            print(f"Remaining simulations to process: {len(data)}", flush=True)
        else:
            result_name = str(uuid.uuid4()) + "_stics"
            result_path = os.path.join(directoryPath, f"{result_name}.csv")
            while os.path.exists(result_path):
                result_name = str(uuid.uuid4()) + "_stics"
                result_path = os.path.join(directoryPath, f"{result_name}.csv")
    else:
        # create a random name
        result_name = str(uuid.uuid4()) + "_stics"
        result_path = os.path.join(directoryPath, f"{result_name}.csv")
        while os.path.exists(result_path):
            result_name = str(uuid.uuid4()) + "_stics"
            result_path = os.path.join(directoryPath, f"{result_name}.csv")
        
    existing_canonical_summary = None
    if resume_stics == 1 and isinstance(result_path, str) and os.path.exists(result_path):
        existing_result = pd.read_csv(result_path)
        configured_source_fields = {
            field
            for variable in output_configuration.selected_variables(
                output_selection, "stics", include_unavailable=False
            )
            for field in output_configuration.source_fields(variable.key, "stics")
        }
        if configured_source_fields.intersection(existing_result.columns):
            existing_canonical_summary = transform_summary_dataframe(
                existing_result, output_configuration, output_selection
            )
        else:
            existing_canonical_summary = existing_result.reindex(
                columns=output_configuration.summary_columns(output_selection)
            )

    working_result_path = result_path + ".raw"
    if os.path.exists(working_result_path):
        os.remove(working_result_path)

    # Split data into chunks
    chunks = chunk_data(data, parts, chunk_size=nthreads)
    n_simulations = len(data)
    print(f"📊 Total simulations to process: {len(data)}", flush=True)
    del data  # Free original data list after chunking
    # Create a Pool of worker processes
    stics_executable = sticsrunner.resolve_executable()
    options = RunOptions.from_globals(executable=stics_executable)
    args_list = list(chunks)
    del chunks  # Free chunks list after creating args_list
    gc.collect()

    try:
        start = time()
        
        # Use joblib Parallel with loky backend, write results directly to final file
        print(f"Processing {len(args_list)} chunks...", flush=True)
        
        write_header = True
        total_chunks_written = 0
        daily_configuration = DailyOutputConfiguration.from_file(
            GlobalVariables.get("dailyVariablesConfig")
        )
        daily_table_initialized = False
        profile_table_initialized = False
        if dailyoutput == 1 and resume_stics == 1:
            with sqlite3.connect(mi) as daily_conn:
                daily_table_initialized = daily_conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (DAILY_OUTPUT_TABLE,),
                ).fetchone() is not None
                profile_table_initialized = daily_conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (PROFILE_OUTPUT_TABLE,),
                ).fetchone() is not None
        
        print(f"Using chunked processing for {n_simulations} simulations", flush=True)            
        results = Parallel(
                n_jobs=nthreads,
                backend="loky",
                return_as="generator_unordered",
                batch_size="auto"
            )(
                delayed(process_chunk_safe)(
                    i, chunk, tpv6, tppar, rap, var, prof, options)
                for i, chunk in enumerate(args_list)
            )        

        for idx, chunk_paths, error in results:
            if error is not None:
                print(f"❌ Chunk {idx + 1}/{len(args_list)} failed:\n{error}", flush=True)
                continue

            if chunk_paths is None:
                print(f"❌ Chunk {idx + 1}/{len(args_list)} failed:\n{error}", flush=True)
                continue

            tmp_path, tmp_daily_path, tmp_profile_path = chunk_paths
            if not os.path.exists(tmp_path):
                print(f"❌ Summary output is missing for chunk {idx + 1}", flush=True)
                continue
                
            if os.path.exists(tmp_path):
                mem_peak_before2 = proc.memory_info().rss / 1024**2
                df = pd.read_csv(tmp_path)
                df.to_csv(working_result_path, mode="a", header=write_header, index=False)
                write_header = False
                total_chunks_written += 1

                print(
                        f"✅ Chunk {idx + 1}/{len(args_list)}: "
                        f"{len(df)} rows written",
                        flush=True
                )
                os.remove(tmp_path)  # Clean up temporary chunk file
                del df
                gc.collect()
                mem_peak_after = proc.memory_info().rss / 1024**2
                print(f"Worker {os.getpid()} - mémoire: {mem_peak_before2:.0f}MB → {mem_peak_after:.0f}MB (delta: {mem_peak_after-mem_peak_before2:.0f}MB)", flush=True)

            if dailyoutput == 1 and tmp_daily_path and os.path.exists(tmp_daily_path):
                with sqlite3.connect(mi) as daily_conn:
                    for daily_chunk in pd.read_csv(tmp_daily_path, chunksize=50000):
                        if daily_table_initialized:
                            # Resuming into a table written by an earlier
                            # run: its columns are that run's selection,
                            # not this one's. Appending a frame with a
                            # column the table lacks fails outright, so
                            # the schema is widened first.
                            added = daily_configuration.ensure_daily_columns(
                                daily_conn, daily_chunk
                            )
                            if added:
                                print(
                                    f"{DAILY_OUTPUT_TABLE} columns added: "
                                    + ", ".join(added),
                                    flush=True,
                                )
                        daily_chunk.to_sql(
                            DAILY_OUTPUT_TABLE,
                            daily_conn,
                            if_exists="append" if daily_table_initialized else "replace",
                            index=False,
                        )
                        daily_table_initialized = True
                os.remove(tmp_daily_path)

            if dailyoutput == 1 and tmp_profile_path and os.path.exists(tmp_profile_path):
                with sqlite3.connect(mi) as profile_conn:
                    for profile_chunk in pd.read_csv(tmp_profile_path, chunksize=50000):
                        profile_chunk.to_sql(
                            PROFILE_OUTPUT_TABLE,
                            profile_conn,
                            if_exists="append" if profile_table_initialized else "replace",
                            index=False,
                        )
                        profile_table_initialized = True
                os.remove(tmp_profile_path)
            
            if total_chunks_written == 0:
                print("No data to process.")
                return
        
        print(f"✅ Results saved to {result_path}")
        if dailyoutput == 1:
            if daily_table_initialized:
                with sqlite3.connect(mi) as daily_conn:
                    daily_conn.execute(
                        f'CREATE INDEX IF NOT EXISTS "idx_{DAILY_OUTPUT_TABLE}_idsim_jul" '
                        f'ON "{DAILY_OUTPUT_TABLE}" ("Idsim", "jul")'
                    )
                print(f"✅ Daily results inserted into {DAILY_OUTPUT_TABLE}.", flush=True)
            else:
                print("Warning: no daily STICS results were imported.", flush=True)
            if profile_table_initialized:
                with sqlite3.connect(mi) as profile_conn:
                    profile_conn.execute(
                        f'CREATE INDEX IF NOT EXISTS "idx_{PROFILE_OUTPUT_TABLE}_idsim_jul_depth" '
                        f'ON "{PROFILE_OUTPUT_TABLE}" ("Idsim", "jul", "depth_cm")'
                    )
                print(f"✅ Profile results inserted into {PROFILE_OUTPUT_TABLE}.", flush=True)
            else:
                print("Warning: no STICS profile results were imported.", flush=True)
        print(f"STICS total time: {time()-start:.2f}s", flush=True)

        if total_chunks_written or existing_canonical_summary is not None:
            df_result = write_canonical_summary_csv(
                working_result_path if total_chunks_written else None,
                result_path,
                output_configuration,
                output_selection,
                existing_canonical_summary,
            )
            if os.path.exists(working_result_path):
                os.remove(working_result_path)
        else:
            print("No data to process.", flush=True)
            return

        if dt == 0:
            with sqlite3.connect(mi) as summary_connection:
                added_columns = output_configuration.ensure_summary_output_schema(
                    summary_connection, output_selection
                )
                summary_connection.execute(
                    "DELETE FROM SummaryOutput WHERE lower(Model) = 'stics'"
                )
                df_result.to_sql(
                    output_configuration.summary_table,
                    summary_connection,
                    if_exists="append",
                    index=False,
                )
            if added_columns:
                print(
                    "SummaryOutput columns added: " + ", ".join(added_columns),
                    flush=True,
                )
            print(f"✅ {len(df_result)} rows inserted into SummaryOutput.", flush=True)
        del df_result

    except Exception as ex:  
        print("Error during processing:", ex)
        traceback.print_exc() 
        sys.exit(1)       
    
if __name__ == "__main__":
    main()
