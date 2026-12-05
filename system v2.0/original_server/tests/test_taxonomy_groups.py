import json
import tempfile
import unittest
from pathlib import Path

from original_server.species_classifier import SpeciesClassifier
from original_server.taxonomy_groups import enrich_result, accepted_groups, taxonomy
from original_server.observations import Observations, Annotation, summarize

DEER = 'id;mammalia;artiodactyla;cervidae;cervus;nippon;sika deer'
FAMILY = 'id;mammalia;artiodactyla;cervidae;;;cervidae family'
BOX = {'label': 'animal', 'bbox': [0, 0, 1, 1]}


def classify(label, score=.99):
    return SpeciesClassifier(runner=lambda *_: [{'classes': [label], 'scores': [score]}]).classify('unused', [BOX])


class TaxonomyGroupTests(unittest.TestCase):
    def test_monkey_and_squirrel_rollups_preserve_rank(self):
        for family, genus, species, common, group in [
            ('cercopithecidae', 'macaca', 'fuscata', 'japanese macaque', 'サル類'),
            ('sciuridae', 'sciurus', 'lis', 'japanese squirrel', 'リス類')]:
            precise = classify(f'id;mammalia;order;{family};{genus};{species};{common}')
            broad = classify(f'id;mammalia;order;{family};;;family')
            self.assertEqual(accepted_groups({'a': precise, 'b': broad}), [group])
            self.assertEqual(broad['detections'][0]['taxonomy']['rank'], 'family')
            self.assertEqual(broad['detections'][0]['taxonomy']['species_name'], '')

    def test_old_english_results_translate_without_mutation(self):
        from copy import deepcopy
        from original_server.taxonomy_groups import manual_groups
        for common, genus, species, family, expected in [
            ('domestic dog', 'canis', 'familiaris', 'canidae', 'イヌ'),
            ('domestic cat', 'felis', 'catus', 'felidae', 'イエネコ'),
            ('domestic cattle', 'bos', 'taurus', 'bovidae', 'ウシ'),
            ('common raven', 'corvus', 'corax', 'corvidae', 'ワタリガラス')]:
            raw = {'status': 'ok', 'threshold': .8, 'detections': [{'accepted': True,
                'candidates': [{'label': f'id;class;order;{family};{genus};{species};{common}',
                                'name': common, 'score': .99, 'is_species': True}]}]}
            before = deepcopy(raw)
            result = enrich_result(raw)
            self.assertEqual(raw, before)
            self.assertEqual(accepted_groups({'a': result}), [expected])
            self.assertEqual(result['detections'][0]['candidates'][0]['original_name'], common)
            self.assertEqual(manual_groups([common]), [expected])
            self.assertEqual(enrich_result(result), result)

    def test_species_and_family_share_group_without_inventing_species(self):
        species, family = classify(DEER), classify(FAMILY)
        self.assertEqual(accepted_groups({'a': species, 'b': family}), ['シカ類'])
        d = family['detections'][0]
        self.assertTrue(d['group_accepted'])
        self.assertFalse(d['accepted'])
        self.assertEqual(d['taxonomy']['species'], '')
        self.assertEqual(d['taxonomy']['rank'], 'family')
        self.assertEqual(d['candidates'][0]['score'], .99)

    def test_low_scores_and_errors_are_not_accepted(self):
        self.assertEqual(accepted_groups({'a': classify(FAMILY, .5)}), [])
        result = classify(FAMILY)
        result['status'] = 'error'
        self.assertEqual(accepted_groups({'a': enrich_result(result)}), [])

    def test_canid_family_does_not_invent_a_fox(self):
        value = taxonomy({'label': 'id;mammalia;carnivora;canidae;;;canidae family'})
        self.assertEqual(value['group'], 'イヌ科（詳細不明）')
        self.assertEqual(value['species'], '')

    def test_geofence_uses_final_result_and_keeps_raw_species(self):
        from original_server.species_classifier import candidate
        model = SpeciesClassifier(country='JPN', runner=lambda *_: [{'classes': [DEER], 'scores': [.99]}],
                                  geofencer=lambda _: (candidate(FAMILY, .99), 'geofence'))
        result = model.classify('unused', [BOX])['detections'][0]
        self.assertEqual(result['taxonomy']['species'], '')
        self.assertEqual(result['raw_candidates'][0]['taxonomy']['species'], 'cervus nippon')

    def test_legacy_results_and_manual_overrides(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            metadata = root / 'event_metadata' / 'A'
            metadata.mkdir(parents=True)
            legacy = classify(FAMILY)
            legacy.pop('group_rule_version')
            for d in legacy['detections']:
                d.pop('taxonomy'); d.pop('group_accepted')
                for c in d['candidates']:
                    c.pop('taxonomy', None)
            path = metadata / 'one.json'
            path.write_text(json.dumps({'labels': ['animal'], 'speciesnet': {'one': legacy, 'two': legacy}}))
            original = path.read_bytes()
            store = Observations(metadata.parent, root / 'observation_annotations')
            principal = {'role': 'admin'}
            rows, skipped = store.read(principal)
            self.assertEqual(skipped, 0)
            self.assertEqual(rows[0]['groups'], ['シカ類'])
            self.assertEqual(rows[0]['ai_species'], [])
            self.assertEqual(summarize(rows, grouping='group')['species'], [{'label': 'シカ類', 'count': 1}])
            self.assertEqual(summarize(rows, grouping='species')['summary']['unclassified'], 1)
            self.assertEqual(path.read_bytes(), original)
            store.save('A', 'one', Annotation(species=['ヒグマ']), 'admin')
            self.assertEqual(store.read(principal)[0][0]['groups'], ['クマ類'])
            store.save('A', 'one', Annotation(review_status='no_animal'), 'admin')
            self.assertEqual(store.read(principal)[0][0]['groups'], [])
            store.save('A', 'one', Annotation(), 'admin')
            self.assertEqual(store.read(principal, include_ai=False)[0][0]['groups'], ['未分類の動物'])
