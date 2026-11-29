import unittest
import numpy as np
import tracking_assignment
from tracking import TrackHistory


def detection(track_id=4, box=None):
    return {'track_id': track_id, 'class_id': 0, 'label': 'person',
            'confidence': 0.9, 'xyxy': box or [10.0, 20.0, 30.0, 60.0]}


class TrackHistoryTests(unittest.TestCase):
    def test_session_id_and_continuity_are_explicit(self):
        history = TrackHistory(session_id='test-session')
        first = history.update([detection()])[0]
        second = history.update([detection(box=[12.0, 20.0, 32.0, 60.0])])[0]
        self.assertEqual(history.session_id, 'test-session')
        self.assertEqual(first['track_age_frames'], 1)
        self.assertEqual(second['track_age_frames'], 2)
        self.assertEqual(second['visible_frames'], 2)
        self.assertEqual(second['consecutive_visible_frames'], 2)

    def test_missing_detection_is_not_published_as_prediction(self):
        history = TrackHistory(session_id='test-session')
        history.update([detection()])
        self.assertEqual(history.update([]), [])
        returned = history.update([detection()])[0]
        self.assertEqual(returned['consecutive_visible_frames'], 1)
        self.assertEqual(returned['visible_frames'], 2)
        self.assertEqual(returned['track_age_frames'], 3)

    def test_history_and_retained_state_are_bounded(self):
        history = TrackHistory(history_limit=2, retention_frames=1, max_tracks=2,
                               session_id='test-session')
        history.update([detection(1), detection(2)])
        current = history.update([detection(1, [20.0, 20.0, 40.0, 60.0])])[0]
        self.assertEqual(len(current['center_history']), 2)
        history.update([detection(3)])
        self.assertNotIn(2, history.state)
        self.assertLessEqual(len(history.state), 2)

    def test_invalid_track_and_box_are_rejected(self):
        history = TrackHistory(session_id='test-session')
        self.assertEqual(history.update([detection(None), detection(1, [0, 0, float('nan'), 2])]), [])

    def test_numpy_assignment_adapter_honors_cost_limit(self):
        cost, rows, columns = tracking_assignment.lapjv(
            np.array([[0.1, 0.9], [0.8, 0.2]]), extend_cost=True, cost_limit=0.15)
        self.assertAlmostEqual(cost, 0.1)
        self.assertEqual(rows.tolist(), [0, -1])
        self.assertEqual(columns.tolist(), [0, -1])

    def test_small_solver_handles_matrix_right_hand_side(self):
        coefficients = np.array([[4.0, 1.0], [2.0, 3.0]])
        values = np.array([[9.0, 1.0], [13.0, 7.0]])
        solution = tracking_assignment.solve_small(coefficients, values)
        self.assertTrue(np.allclose(solution, [[1.4, -0.4], [3.4, 2.6]], atol=1e-10))

    def test_small_matrix_multiplication_avoids_blas(self):
        product = tracking_assignment.multiply_small(
            np.array([[1.0, 2.0], [3.0, 4.0]]),
            np.array([[5.0, 6.0], [7.0, 8.0]]))
        self.assertEqual(product.tolist(), [[19.0, 22.0], [43.0, 50.0]])


if __name__ == '__main__':
    unittest.main(verbosity=2)
