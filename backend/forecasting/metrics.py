"""Pure regression and prediction-interval metrics for forecasting."""

import numpy as np


def _finite_vector(values, name):
    vector = np.asarray(values, dtype=float)
    if vector.ndim != 1 or vector.size == 0:
        raise ValueError(f"{name} must be a non-empty one-dimensional vector.")
    if not np.all(np.isfinite(vector)):
        raise ValueError(f"{name} must contain only finite values.")
    return vector


def _aligned_vectors(y_true, y_pred):
    actual = _finite_vector(y_true, "y_true")
    predicted = _finite_vector(y_pred, "y_pred")
    if predicted.shape != actual.shape:
        raise ValueError("y_true and y_pred must have identical shapes.")
    return actual, predicted


def mae(y_true, y_pred):
    """Return mean absolute error."""
    actual, predicted = _aligned_vectors(y_true, y_pred)
    return float(np.mean(np.abs(predicted - actual)))


def rmse(y_true, y_pred):
    """Return root mean squared error."""
    actual, predicted = _aligned_vectors(y_true, y_pred)
    return float(np.sqrt(np.mean(np.square(predicted - actual))))


def mape(y_true, y_pred):
    """Return mean absolute percentage error, excluding zero actuals."""
    actual, predicted = _aligned_vectors(y_true, y_pred)
    nonzero = actual != 0
    if not np.any(nonzero):
        return float("nan")
    percentage_errors = np.abs(
        (predicted[nonzero] - actual[nonzero]) / actual[nonzero]
    )
    return float(np.mean(percentage_errors) * 100.0)


def mase(y_true, y_pred, y_train):
    """Return MAE scaled by in-sample one-step naive MAE."""
    actual, predicted = _aligned_vectors(y_true, y_pred)
    train = _finite_vector(y_train, "y_train")
    if train.size < 2:
        raise ValueError("y_train must contain at least two observations.")
    scale = float(np.mean(np.abs(np.diff(train))))
    if scale == 0:
        raise ValueError("y_train must have a non-zero one-step naive MAE.")
    return float(np.mean(np.abs(predicted - actual)) / scale)


def interval_coverage(y_true, y_lower, y_upper):
    """Return the empirical fraction of actuals inside inclusive bounds."""
    actual = _finite_vector(y_true, "y_true")
    lower = _finite_vector(y_lower, "y_lower")
    upper = _finite_vector(y_upper, "y_upper")
    if lower.shape != actual.shape or upper.shape != actual.shape:
        raise ValueError("y_true, y_lower, and y_upper must have identical shapes.")
    if np.any(lower > upper):
        raise ValueError("y_lower cannot exceed y_upper.")
    inside = (actual >= lower) & (actual <= upper)
    return float(np.mean(inside))


def interval_mean_width(y_lower, y_upper):
    """Return the mean prediction-interval width."""
    lower = _finite_vector(y_lower, "y_lower")
    upper = _finite_vector(y_upper, "y_upper")
    if lower.shape != upper.shape:
        raise ValueError("y_lower and y_upper must have identical shapes.")
    if np.any(lower > upper):
        raise ValueError("y_lower cannot exceed y_upper.")
    return float(np.mean(upper - lower))


mean_pi_width = interval_mean_width
