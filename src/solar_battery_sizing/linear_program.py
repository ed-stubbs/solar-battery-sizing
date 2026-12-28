"""A HiGHS linear program that is built once, then changed and solved again.

Only the values may change after building: bounds, costs and coefficients.
"""

from collections.abc import Sequence

import highspy
import numpy as np
from numpy.typing import ArrayLike, NDArray

Columns = Sequence[highspy.highs.highs_var]
Rows = Sequence[highspy.highs.highs_cons]


class LinearProgram:
    """A minimisation over non-negative variables, some of which may be binary.

    It is not safe to use from two threads at once.
    """

    def __init__(self) -> None:
        self.highs = highspy.Highs()
        self.highs.setOptionValue("output_flag", False)
        # Where there is an either/or choice, solve it exactly.
        self.highs.setOptionValue("mip_rel_gap", 0.0)

    def add_variables(self, count: int) -> Columns:
        return [self.highs.addVariable() for _ in range(count)]

    def add_binaries(self, count: int) -> Columns:
        return [self.highs.addBinary() for _ in range(count)]

    def set_upper_bounds(self, columns: Columns, upper: ArrayLike) -> None:
        indices = _indices(columns)
        upper_bounds = _numbers(upper, len(indices))
        self._check(
            self.highs.changeColsBounds(
                len(indices), indices, np.zeros(len(indices)), upper_bounds
            )
        )

    def set_row_bounds(self, rows: Rows, lower: ArrayLike, upper: ArrayLike) -> None:
        for row, low, high in zip(
            rows,
            _numbers(lower, len(rows)).tolist(),
            _numbers(upper, len(rows)).tolist(),
            strict=True,
        ):
            self._check(self.highs.changeRowBounds(row.index, low, high))

    def set_coefficients(self, rows: Rows, columns: Columns, values: ArrayLike) -> None:
        """Set the coefficient of each column in the row paired with it."""
        for row, column, value in zip(
            rows, columns, _numbers(values, len(rows)).tolist(), strict=True
        ):
            self._check(self.highs.changeCoeff(row.index, column.index, value))

    def set_costs(self, columns: Columns, cost: ArrayLike) -> None:
        indices = _indices(columns)
        costs = _numbers(cost, len(indices))
        self._check(self.highs.changeColsCost(len(indices), indices, costs))

    def solve(self) -> None:
        """Solve the program as it now is."""
        # Start afresh, so that which of several equally cheap solutions comes
        # back does not depend on what was solved before.
        self.highs.clearSolver()
        self.highs.run()
        status = self.highs.getModelStatus()
        if status != highspy.HighsModelStatus.kOptimal:
            raise RuntimeError(
                "solver did not find an optimum: "
                f"{self.highs.modelStatusToString(status).lower()}"
            )

    def values(self, columns: Columns) -> NDArray[np.float64]:
        """The value of each column in the solution."""
        return np.asarray(self.highs.getSolution().col_value)[_indices(columns)]

    def _check(self, status: highspy.HighsStatus) -> None:
        # HiGHS reports a refused change and carries on with the old value.
        if status == highspy.HighsStatus.kError:
            raise RuntimeError("the solver refused a value: is an input too large?")


def _indices(columns: Columns) -> NDArray[np.int32]:
    return np.array([column.index for column in columns], dtype=np.int32)


def _numbers(values: ArrayLike, count: int) -> NDArray[np.float64]:
    """The values as `count` floats, repeating a single one."""
    numbers = np.broadcast_to(np.asarray(values, dtype=np.float64), count)
    # HiGHS would take NaN and give a meaningless answer.
    if np.isnan(numbers).any():
        raise ValueError("inputs must be numbers, not NaN")
    return numbers
