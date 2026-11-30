import unittest
from unittest.mock import Mock

from original_server.species_classifier import SpeciesClassifier, accepted_species

DEER = 'id;mammalia;cetartiodactyla;cervidae;cervus;nippon;sika deer'
BOAR = 'id;mammalia;cetartiodactyla;suidae;sus;scrofa;wild boar'
FAMILY = 'id;mammalia;cetartiodactyla;cervidae;;;deer family'
BOX = {'category': '0', 'bbox': [0.1, 0.2, 0.3, 0.4]}


class SpeciesTests(unittest.TestCase):
    def test_below_threshold_scores_and_detector_evidence_are_preserved(self):
        runner = Mock(return_value=[{'classes': [DEER, BOAR], 'scores': [.6, .4]}])
        result = SpeciesClassifier(runner=runner, threshold=.9).classify('original.jpg', [dict(BOX, conf=.87)])
        self.assertEqual(result['schema_version'], 2)
        detection = result['detections'][0]
        self.assertFalse(detection['accepted'])
        self.assertEqual([c['score'] for c in detection['raw_candidates']], [.6, .4])
        self.assertEqual(detection['detector_confidence'], .87)
        for actual, expected in zip(detection['bbox'], BOX['bbox']):
            self.assertAlmostEqual(actual, expected)

    def test_multiple_animals_top_three_and_threshold(self):
        runner = Mock(return_value=[{'classes': [DEER, BOAR], 'scores': [.9, .1]},
                                   {'classes': [BOAR, DEER], 'scores': [.6, .4]}])
        result = SpeciesClassifier(runner=runner).classify('original.jpg', [BOX, BOX])
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['detections'][0]['candidates'][0]['name'], 'ニホンジカ')
        self.assertTrue(result['detections'][0]['accepted'])
        self.assertFalse(result['detections'][1]['accepted'])
        self.assertEqual(accepted_species({'speciesnet': {'a': result, 'b': result}}), ['ニホンジカ'])
        self.assertEqual(runner.call_args.args[0], 'original.jpg')

    def test_no_human_classification_and_disabled_is_lazy(self):
        runner = Mock()
        model = SpeciesClassifier(runner=runner)
        self.assertEqual(model.classify('x', [dict(BOX, category='1')])['status'], 'no_animals')
        self.assertEqual(model.classify('x', [dict(BOX, label='person')])['status'], 'no_animals')
        model.enabled = False
        self.assertEqual(model.classify('x', [BOX])['status'], 'disabled')
        runner.assert_not_called()

    def test_higher_taxon_does_not_promote_lower_rank_species(self):
        runner = lambda *_: [{'classes': [FAMILY, DEER], 'scores': [.95, .04]}]
        result = SpeciesClassifier(runner=runner).classify('x', [BOX])
        self.assertFalse(result['detections'][0]['accepted'])
        self.assertEqual(accepted_species({'speciesnet': {'a': result}}), [])

    def test_errors_do_not_escape_and_cooldown_prevents_reload_storm(self):
        runner = Mock(side_effect=ImportError('missing dependency'))
        model = SpeciesClassifier(runner=runner)
        with self.assertLogs('original_server.species_classifier', level='ERROR'):
            self.assertEqual(model.classify('x', [BOX])['status'], 'error')
        self.assertEqual(model.classify('x', [BOX])['error'], 'retry_cooldown')
        self.assertEqual(runner.call_count, 1)
        model.retry_after = 0
        runner.side_effect = None
        runner.return_value = [{'classes': [DEER], 'scores': [.9]}]
        self.assertEqual(model.classify('x', [BOX])['status'], 'ok')

    def test_boxes_are_clipped_and_invalid_boxes_fail(self):
        runner = Mock(return_value=[{'classes': [DEER], 'scores': [.8]}])
        result = SpeciesClassifier(runner=runner).classify('x', [dict(BOX, bbox=[-.1, .2, .6, .9])])
        self.assertEqual(result['detections'][0]['bbox'], [0, .2, .5, .8])
        self.assertTrue(result['detections'][0]['accepted'])
        for box in [[0, 0, 0, 1], [2, 2, .1, .1], [0, 0, float('nan'), .1]]:
            with self.assertLogs('original_server.species_classifier', level='ERROR'):
                self.assertEqual(SpeciesClassifier(runner=runner).classify('x', [dict(BOX, bbox=box)])['status'], 'error')

    def test_invalid_output_does_not_create_partial_classification(self):
        for predictions in [[], [{'classes': [DEER], 'scores': []}],
                            [{'classes': [DEER], 'scores': [float('nan')]}]]:
            with self.assertLogs('original_server.species_classifier', level='ERROR'):
                result = SpeciesClassifier(runner=lambda *_: predictions).classify('x', [BOX])
            self.assertEqual(result['status'], 'error')
            self.assertEqual(result['detections'], [])

    def test_invalid_threshold_rejected(self):
        for threshold in [-1, 2, float('nan')]:
            with self.assertRaises(ValueError):
                SpeciesClassifier(threshold=threshold)

    def test_japan_rollup_keeps_raw_candidates_and_does_not_count_family(self):
        from original_server.species_classifier import candidate
        runner = Mock(return_value=[{'classes': [DEER, BOAR], 'scores': [.9, .1]}])
        geofencer = Mock(return_value=(candidate(FAMILY, .9), 'classifier+geofence+family'))
        result = SpeciesClassifier(runner=runner, country='JPN', geofencer=geofencer).classify('x', [BOX])
        self.assertTrue(result['geofencing'])
        self.assertEqual(result['country'], 'JPN')
        self.assertEqual(result['detections'][0]['raw_candidates'][0]['label'], DEER)
        self.assertEqual(result['detections'][0]['candidates'][0]['label'], FAMILY)
        self.assertFalse(result['detections'][0]['accepted'])
        self.assertEqual(accepted_species({'speciesnet': {'x': result}}), [])

    def test_geofence_failure_is_not_silently_treated_as_unfiltered(self):
        runner = Mock(return_value=[{'classes': [DEER], 'scores': [.99]}])
        with self.assertLogs('original_server.species_classifier', level='ERROR'):
            result = SpeciesClassifier(runner=runner, country='JPN',
                geofencer=Mock(side_effect=OSError('rules missing'))).classify('x', [BOX])
        self.assertEqual(result['status'], 'error')
        self.assertEqual(result['detections'], [])


if __name__ == '__main__':
    unittest.main()
