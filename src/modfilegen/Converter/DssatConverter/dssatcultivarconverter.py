from modfilegen.converter import Converter
from sqlite3 import Connection
import os
import pandas as pd
import traceback
import re
import shutil
from modfilegen.paths import path_parts
from modfilegen.Converter.DssatConverter.applicability import (
    NotApplicable,
    check,
    reject_an_association,
)


DSSAT_CULTIVAR_SUFFIXES = {
    "v47": "047",
    "v48": "048",
}


def cultivar_code_for_version(dscrop, dssat_version):
    """Return DSCROP with the suffix matching the requested DSSAT version."""
    try:
        suffix = DSSAT_CULTIVAR_SUFFIXES[dssat_version]
    except KeyError as exc:
        supported_versions = ", ".join(DSSAT_CULTIVAR_SUFFIXES)
        raise ValueError(
            f"Unsupported DSSAT version {dssat_version!r}; expected {supported_versions}"
        ) from exc

    base_dscrop = re.sub(r"(?:047|048)$", "", str(dscrop).strip())
    return base_dscrop + suffix

#: The crop code of a season with nothing growing. DSSAT writes it as a
#: component of a rotation, with a cultivar line of its own
#: (``FA IB0001 FALLOW``) and even a planting record, so it is a season
#: like any other -- it simply has no genotype files.
FALLOW = "FA"


class DssatCultivarConverter(Converter):
    def __init__(self):
        super().__init__()

    def export(self, directory_path, master_input_connection, pltfolder, usmdir, dssat_version="v47"):
        ST = path_parts(directory_path)   
        sq = """SELECT CropManagement.idMangt as idMangt, ListCultOption.CG as crop, ListCultOption.DSCROP as dscrop 
        FROM (ListCultOption INNER JOIN (ListCultivars INNER JOIN CropManagement ON ListCultivars.IdCultivar = CropManagement.Idcultivar) ON ListCultOption.CodePSpecies = ListCultivars.CodePSpecies) where idMangt= '%s' ;"""%(ST[-1])   
        # Standard mode: an association and a rotation are both outside
        # what this converter can represent.
        check(ST[-1], master_input_connection, "standard")
        df_sim = pd.read_sql(sq, master_input_connection)
        rows = df_sim.to_dict('records')

        crop = str(rows[0]["crop"] or "").strip().upper()
        # A fallow season has no plant to grow and no genotype files:
        # DSSAT ships none for FA and forces the CROPGRO module for it
        # (IPSIM.for:710). It is still a season of the management -- a
        # rotation carries the soil through the bare period -- so it is
        # exported like any other, minus the files that do not exist.
        if crop == FALLOW:
            if not os.path.exists(usmdir):
                os.makedirs(usmdir)
            return crop

        # DSSAT crop model = current crop code (CG) + model (DSCROP), e.g. MZCER047.
        cultivar_code = rows[0]["crop"] + cultivar_code_for_version(
            rows[0]["dscrop"], dssat_version
        )
        src_path_cul = os.path.join(pltfolder, cultivar_code + ".CUL")
        src_path_eco = os.path.join(pltfolder, cultivar_code + ".ECO")
        src_path_spe = os.path.join(pltfolder, cultivar_code + ".SPE")
        
        if not os.path.exists(usmdir):
            os.makedirs(usmdir)
        # copy src_path_eco to usmdir if it exists
        if os.path.exists(src_path_eco):
            shutil.copy(src_path_eco, usmdir)
        shutil.copy(src_path_cul, usmdir)
        shutil.copy(src_path_spe, usmdir)
        return rows[0]["crop"]
        #return src_path_cul, src_path_eco, src_path_spe





