"""A HiGHS solver that is kept, and re-solves a linopy model after it changes."""

import contextlib
from collections.abc import Generator
from unittest import mock

import highspy
import linopy
from linopy.solvers import Highs


class KeptSolver:
    """Solves one model repeatedly, handing HiGHS only what has changed.

    It is not safe to use from two threads at once.
    """

    def __init__(self, model: linopy.Model) -> None:
        self._model = model
        self._highs: Highs | None = None

    def solve(self) -> None:
        """Solve the model as it now is, and write the solution back to it."""
        highs = self._up_to_date_highs()
        # Start afresh, so that which of several equally cheap solutions comes
        # back does not depend on what was solved before.
        highs.solver_model.clearSolver()
        result = highs.solve(assign=True)
        if not result.status.is_ok:
            raise RuntimeError(
                "solver did not find an optimum: "
                f"{result.status.termination_condition.value}"
            )

    def _up_to_date_highs(self) -> Highs:
        with _quiet_highs():
            if self._highs is None:
                self._highs = Highs.from_model(
                    self._model,
                    io_api="direct",
                    track_updates=True,
                    # Where there is an either/or choice, solve it exactly.
                    options={"output_flag": False, "mip_rel_gap": 0.0},
                )
            else:
                self._highs.update(self._model)
        return self._highs


class _SilentHighs(highspy.Highs):
    def __init__(self) -> None:
        super().__init__()
        self.setOptionValue("output_flag", False)


@contextlib.contextmanager
def _quiet_highs() -> Generator[None]:
    """Stop HiGHS printing its banner while linopy builds it.

    linopy applies its options only after adding the variables, which is when
    HiGHS prints.
    """
    with mock.patch.object(highspy, "Highs", _SilentHighs):
        yield
