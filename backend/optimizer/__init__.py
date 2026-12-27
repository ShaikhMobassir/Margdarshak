"""Optimizer modeling package (S3.1-S3.3 voyage, MILP, and stochastic tools)."""

from backend.optimizer.milp_solver import (
    generate_shipment_options,
    solve_procurement_milp,
)
def __getattr__(name):
    if name in {
        "aggregate_forecast_to_periods",
        "compare_optimizer_vs_baseline",
        "solve_stochastic_procurement_milp",
    }:
        from backend.optimizer import scenarios

        return getattr(scenarios, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "aggregate_forecast_to_periods",
    "compare_optimizer_vs_baseline",
    "generate_shipment_options",
    "solve_procurement_milp",
    "solve_stochastic_procurement_milp",
]
