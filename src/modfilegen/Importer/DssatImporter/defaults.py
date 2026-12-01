"""Is this value a delta, or is it what the model would do anyway?

An override row exists **only** when the imported value differs from the
default a simulation would get without it. The tables then hold the delta
between an experiment and the model's own defaults, which keeps
``MasterInput`` model-neutral and an import reviewable as a diff.

Two things have to be right, and both are here rather than scattered:

*Which default.* ``Variables`` carries ``Default_Value_Datamill`` and
``defaultValueOtherSource``, and the other source has priority: its value
is used when it has one, the datamill value only when it is empty. This
asks :class:`~modfilegen.parameter_resolver.ParameterResolver` for the
answer instead of reimplementing the rule, so the import and the export
cannot drift apart.

*Which name.* An override names the ModelsDictionary ``Champ``, never the
model file's column: ``ROWSPC`` and not ``PLRS``, ``PLTPOP`` and not
``PPOE``, ``IRRCOD`` and not ``IROP``. The resolver refuses a row that
names the file's spelling, so a mistake here fails at prefetch.
"""

from __future__ import annotations

from typing import Any, Optional

from modfilegen.parameter_resolver import ParameterResolver

__all__ = ["DefaultOracle"]


def _same(left: Any, right: Any) -> bool:
    """Whether two values are the same, numbers compared as numbers.

    The dictionary stores everything as text, so ``'1'`` and ``1.0`` are
    the same default; and a code is compared without case or padding,
    since ``'IR004'`` and ``' ir004 '`` are one irrigation method.
    """
    if left is None or right is None:
        return left is None and right is None
    try:
        return float(left) == float(right)
    except (TypeError, ValueError):
        return str(left).strip().casefold() == str(right).strip().casefold()


class DefaultOracle:
    """Answers "would this value have to be stored?".

    Prefetches a table once per model and keeps the answer, so a mapping
    rule can ask about a column per treatment without a query each time.
    """

    def __init__(self, resolver: ParameterResolver, model: str = "dssat"):
        self._resolver = resolver
        self._model = model
        self._defaults: dict = {}

    def default(self, table: str, champ: str) -> Optional[Any]:
        """The resolved dictionary default of ``champ``.

        Raises when the dictionary does not declare the Champ, because an
        override of it would be refused at prefetch and the mistake
        belongs here, in the rule that named it, and not three stages
        later.
        """
        key = (table.casefold(), champ.casefold())
        if key not in self._defaults:
            if not self._resolver.declares(self._model, table, champ):
                raise KeyError(
                    f"{champ!r} is not a {self._model!r} parameter of"
                    f" {table!r} in the ModelsDictionary. An override names"
                    " the dictionary Champ, not the name the model file"
                    " uses."
                )
            self._defaults[key] = self._resolver.definition_default(
                self._model, table, champ,
            )
        return self._defaults[key]

    def is_delta(self, table: str, champ: str, value: Any) -> bool:
        """Whether ``value`` differs from what the model would do anyway.

        An absent value is never a delta: the file said nothing, so the
        default stands and no row is written.
        """
        if value is None:
            return False
        return not _same(value, self.default(table, champ))
