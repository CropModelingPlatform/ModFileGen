"""The MasterInput reference rows an imported STICS value has to be named by.

Two of the values a workspace carries have no column of their own. They are
*classified* in MasterInput rather than stored, by a code into a catalogue
the target database already holds, so the import cannot map them from the
XML alone -- it has to read what the database calls things:

===================  ==========================================
STICS                MasterInput
===================  ==========================================
``ruisolnu``         ``Soil.RunoffType``, a class of ``RunoffTypes``
``coderes``          ``OrganicFOperations.TypeResidues``, a row of ``ListResidues``
===================  ==========================================

Both were being left null, and both are read back by an inner join, so the
export did not fall back on a default -- it lost the row. A null
``RunoffType`` made ``param.sol`` raise before the first USM was written
(``RunoffCoefBSoil`` is formatted unconditionally), and a null
``TypeResidues`` dropped the whole residue block of ``fictec1.txt`` to
``nbjres 0``, so a manure application vanished without a word.

``RunoffTypes`` is a classification of a continuous coefficient -- no,
moderate, substantial and very high runoff -- so an exact coefficient is
matched exactly and anything else takes the nearest class and says so. A
refusal would be worse than it looks: one refused USM writes no workspace
at all, so a soil with an unlisted coefficient would cost the import.
``ListResidues`` is not a classification but a translation table, and an
unlisted ``coderes`` is a workspace naming a residue MasterInput does not
know, which is reported and left out rather than guessed at.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

__all__ = ["Catalogues"]


@dataclass(frozen=True)
class Catalogues:
    """``RunoffTypes`` and ``ListResidues``, as the import needs to read them."""

    #: ``(coefficient, RunoffType code)``, by ascending coefficient.
    runoff: Tuple[Tuple[float, str], ...] = ()
    #: STICS ``coderes`` as text -> ``ListResidues.TypeResidues``.
    residues: Dict[str, str] = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.residues is None:
            object.__setattr__(self, "residues", {})

    @classmethod
    def read(cls, connection) -> "Catalogues":
        """Read both catalogues out of a MasterInput database."""
        runoff: List[Tuple[float, str]] = []
        for code, coefficient in connection.execute(
                "SELECT RunoffType, RunoffCoefBSoil FROM RunoffTypes"):
            if code is None or coefficient is None:
                continue
            try:
                runoff.append((float(coefficient), _code(code)))
            except (TypeError, ValueError):
                continue
        residues: Dict[str, str] = {}
        for kind, stics in connection.execute(
                "SELECT TypeResidues, idresidueStics FROM ListResidues"):
            if kind is None or stics is None:
                continue
            # First declaration wins, so a catalogue listing one STICS
            # residue twice resolves the same way on every import.
            residues.setdefault(_code(stics), _code(kind))
        return cls(runoff=tuple(sorted(runoff)), residues=residues)

    def runoff_type(self, coefficient: Optional[float]):
        """``(RunoffType, note)`` for a ``ruisolnu``.

        ``note`` is ``None`` on an exact match and otherwise says which
        class was taken instead, so the substitution reaches the report.
        """
        if coefficient is None or not self.runoff:
            return None, None
        for listed, code in self.runoff:
            if abs(listed - coefficient) < 1e-9:
                return code, None
        listed, code = min(
            self.runoff, key=lambda row: abs(row[0] - coefficient))
        return code, (
            f"ruisolnu {coefficient:g} is in no RunoffTypes class;"
            f" taking {code}, whose coefficient is {listed:g}"
        )

    def residue(self, coderes) -> Optional[str]:
        """``TypeResidues`` for a STICS ``coderes``, or ``None`` if unlisted."""
        if coderes is None:
            return None
        return self.residues.get(_code(coderes))


def _code(value) -> str:
    """A catalogue code as text: 2, 2.0 and ``' 2 '`` all give ``'2'``.

    The same normalisation ``soil_repository.runoff_type_code`` makes on the
    way out, and for the same reason: these columns are declared as text and
    older databases stored numbers in them, so a code written as ``2.0``
    would never match one read as ``2``.
    """
    text = str(value).strip()
    try:
        number = float(text)
    except ValueError:
        return text
    return str(int(number)) if number.is_integer() else text
