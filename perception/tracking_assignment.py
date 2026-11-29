"""Small lap-compatible adapter using Ultralytics' safe NumPy assignment solver."""
import math
import numpy as np

__version__ = '0.5.14-underbot-numpy'


def lapjv(cost_matrix, extend_cost=False, cost_limit=math.inf, return_cost=True):
    """Return the subset of optimal assignments whose cost is within the limit."""
    matrix = np.asarray(cost_matrix, dtype=np.float64)
    if matrix.ndim != 2:
        raise ValueError('cost_matrix must be two-dimensional')
    rows, columns = matrix.shape
    if not extend_cost and rows != columns:
        raise ValueError('Square cost matrix expected unless extend_cost=True')
    try:
        from ultralytics.utils.ops import linear_sum_assignment
    except ModuleNotFoundError:
        # Keep the assignment adapter testable on development and CI systems
        # that do not install the full Ultralytics/PyTorch perception stack.
        from scipy.optimize import linear_sum_assignment
    row_indices, column_indices = linear_sum_assignment(matrix)
    row_assignment = np.full(rows, -1, dtype=np.intp)
    column_assignment = np.full(columns, -1, dtype=np.intp)
    total = 0.0
    for row, column in zip(row_indices, column_indices):
        value = matrix[row, column]
        if math.isfinite(value) and value <= cost_limit:
            row_assignment[row] = column
            column_assignment[column] = row
            total += value
    return total, row_assignment, column_assignment


def solve_small(matrix, right_hand_side):
    """Solve a small dense system without loading NumPy's LAPACK runtime."""
    coefficients = np.asarray(matrix, dtype=np.float64)
    values = np.asarray(right_hand_side, dtype=np.float64)
    if coefficients.ndim != 2 or coefficients.shape[0] != coefficients.shape[1]:
        raise ValueError('Coefficient matrix must be square')
    vector = values.ndim == 1
    if vector:
        values = values[:, None]
    if values.ndim != 2 or values.shape[0] != coefficients.shape[0]:
        raise ValueError('Right-hand side has incompatible dimensions')
    size = coefficients.shape[0]
    augmented = np.concatenate((coefficients.copy(), values.copy()), axis=1)
    for column in range(size):
        pivot = column + int(np.argmax(np.abs(augmented[column:, column])))
        if abs(augmented[pivot, column]) <= np.finfo(np.float64).eps:
            raise ValueError('Singular coefficient matrix')
        if pivot != column:
            augmented[[column, pivot]] = augmented[[pivot, column]]
        augmented[column] /= augmented[column, column]
        for row in range(size):
            if row != column:
                augmented[row] -= augmented[row, column] * augmented[column]
    solution = augmented[:, size:]
    return solution[:, 0] if vector else solution


def multiply_small(left, right):
    """Multiply small vectors/matrices with elementwise operations, not BLAS."""
    a, b = np.asarray(left, dtype=np.float64), np.asarray(right, dtype=np.float64)
    if a.ndim == 1 and b.ndim == 2:
        if a.shape[0] != b.shape[0]:
            raise ValueError('Incompatible multiplication dimensions')
        return np.array([np.sum(a * b[:, column]) for column in range(b.shape[1])])
    if a.ndim == 2 and b.ndim == 2:
        if a.shape[1] != b.shape[0]:
            raise ValueError('Incompatible multiplication dimensions')
        return np.array([[np.sum(a[row] * b[:, column]) for column in range(b.shape[1])]
                         for row in range(a.shape[0])])
    raise ValueError('Only one- and two-dimensional inputs are supported')


def install_safe_kalman():
    """Avoid the incompatible LAPACK OpenMP DLL used by np.linalg.solve on Windows."""
    from ultralytics.trackers.utils.kalman_filter import KalmanFilterXYAH

    def predict(instance, mean, covariance):
        std_position = [instance._std_weight_position * mean[3],
                        instance._std_weight_position * mean[3], 1e-2,
                        instance._std_weight_position * mean[3]]
        std_velocity = [instance._std_weight_velocity * mean[3],
                        instance._std_weight_velocity * mean[3], 1e-5,
                        instance._std_weight_velocity * mean[3]]
        motion_covariance = np.diag(np.square(np.r_[std_position, std_velocity]))
        predicted_mean = multiply_small(mean, instance._motion_mat.T)
        predicted_covariance = multiply_small(
            multiply_small(instance._motion_mat, covariance), instance._motion_mat.T)
        return predicted_mean, predicted_covariance + motion_covariance

    def multi_predict(instance, means, covariances):
        predicted = [predict(instance, mean, covariance)
                     for mean, covariance in zip(means, covariances)]
        if not predicted:
            return means.copy(), covariances.copy()
        return (np.asarray([item[0] for item in predicted]),
                np.asarray([item[1] for item in predicted]))

    def update(instance, mean, covariance, measurement, confidence=None):
        projected_mean, projected_covariance = instance.project(mean, covariance, confidence)
        kalman_gain = solve_small(projected_covariance, covariance[:, :4].T).T
        innovation = measurement - projected_mean
        new_mean = mean + multiply_small(innovation, kalman_gain.T)
        new_covariance = covariance - multiply_small(
            multiply_small(kalman_gain, projected_covariance), kalman_gain.T)
        return new_mean, new_covariance

    KalmanFilterXYAH.predict = predict
    KalmanFilterXYAH.multi_predict = multi_predict
    KalmanFilterXYAH.update = update
