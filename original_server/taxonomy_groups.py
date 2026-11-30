"""Versioned management groups, separate from scientific taxonomy."""
from copy import deepcopy

GROUP_RULE_VERSION = '2'
FAMILIES = {'cervidae': ('シカ科', 'シカ類'), 'ursidae': ('クマ科', 'クマ類'),
            'suidae': ('イノシシ科', 'イノシシ類'),
            'cercopithecidae': ('オナガザル科', 'サル類'),
            'sciuridae': ('リス科', 'リス類')}
FAMILY_NAMES = {'canidae': 'イヌ科', 'felidae': 'ネコ科', 'mustelidae': 'イタチ科',
                'cercopithecidae': 'オナガザル科', 'procyonidae': 'アライグマ科'}
MANUAL_GROUPS = {'ニホンジカ': 'シカ類', 'シカ': 'シカ類', 'シカ科': 'シカ類',
                 'ツキノワグマ': 'クマ類', 'ヒグマ': 'クマ類', 'クマ科': 'クマ類',
                 'イノシシ': 'イノシシ類', 'イノシシ科': 'イノシシ類',
                 'ニホンザル': 'サル類', 'サル': 'サル類', 'オナガザル科': 'サル類',
                 'リス': 'リス類', 'ニホンリス': 'リス類', 'リス科': 'リス類'}

NAME_ALIASES = {'domestic dog': 'イヌ', 'domestic cat': 'イエネコ',
                'domestic cattle': 'ウシ', 'common raven': 'ワタリガラス',
                'japanese macaque': 'ニホンザル', 'japanese squirrel': 'ニホンリス',
                'ネコ': 'イエネコ', '犬': 'イヌ', '猫': 'イエネコ', '牛': 'ウシ'}
SCIENTIFIC_NAMES = {'canis familiaris': 'イヌ', 'canis lupus familiaris': 'イヌ',
                    'felis catus': 'イエネコ', 'bos taurus': 'ウシ',
                    'corvus corax': 'ワタリガラス', 'macaca fuscata': 'ニホンザル',
                    'sciurus lis': 'ニホンリス'}


def display_name(name, scientific=''):
    return SCIENTIFIC_NAMES.get(scientific.strip().lower(), NAME_ALIASES.get(name.strip().lower(), name))


def taxonomy(candidate):
    parts = str(candidate.get('label', '')).split(';')
    family = genus = species = ''
    rank = 'unknown'
    if len(parts) == 7:
        family, genus = parts[3].strip(), parts[4].strip()
        species = ' '.join(parts[4:6]).strip() if parts[4] and parts[5] else ''
        rank = next((name for name, value in [('species', species), ('genus', genus),
                    ('family', family), ('order', parts[2]), ('class', parts[1])] if value), 'unknown')
    name = display_name(candidate.get('name', ''), species)
    family_name = FAMILIES.get(family.lower(), (FAMILY_NAMES.get(family.lower(), family), ''))[0]
    if family.lower() in FAMILIES:
        group = FAMILIES[family.lower()][1]
    elif candidate.get('is_species'):
        group = MANUAL_GROUPS.get(name, name)
    elif family:
        group = family_name + '（詳細不明）'
    else:
        group = ''
    return {'family': family, 'family_name': family_name, 'genus': genus,
            'species': species, 'species_name': name if species else '',
            'rank': rank, 'group': group, 'group_rule_version': GROUP_RULE_VERSION}


def enrich_result(result):
    result = deepcopy(result)
    result['group_rule_version'] = GROUP_RULE_VERSION
    for detection in result.get('detections', []):
        for key in ('candidates', 'raw_candidates'):
            for item in detection.get(key, []):
                item['taxonomy'] = taxonomy(item)
                translated = display_name(item.get('name', ''), item['taxonomy']['species'])
                if translated != item.get('name', ''):
                    item.setdefault('original_name', item.get('name', ''))
                    item['name'] = translated
        top = next(iter(detection.get('candidates', [])), {})
        value = taxonomy(top)
        detection['taxonomy'] = value
        detection['group_accepted'] = bool(result.get('status') == 'ok' and value['group'] and
            top.get('score', 0) >= result.get('threshold', .8) and
            value['species'].lower() != 'homo sapiens')
    return result


def accepted_groups(predictions):
    return sorted({d['taxonomy']['group'] for r in predictions.values()
                   for d in r.get('detections', []) if d.get('group_accepted')})


def manual_groups(names):
    return sorted({MANUAL_GROUPS.get(display_name(name), display_name(name)) for name in names})


def event_classification(metadata_dir, camera, event, metadata):
    """Read the current result without changing cached detection metadata."""
    from pathlib import Path
    from original_server.species_jobs import read_results
    from original_server.observations import Annotation
    predictions = dict(metadata.get('speciesnet') or {})
    predictions.update(read_results(metadata_dir, camera, event))
    predictions = {key: enrich_result(value) for key, value in predictions.items()}
    groups = accepted_groups(predictions)
    annotation_path = Path(metadata_dir).parent / 'observation_annotations' / camera / (event + '.json')
    if annotation_path.exists():
        annotation = Annotation.model_validate_json(annotation_path.read_text(encoding='utf-8'))
        if annotation.species:
            groups = manual_groups(annotation.species)
        elif annotation.review_status in ('unknown', 'no_animal'):
            groups = []
    return groups, predictions


def detail_html(groups, predictions):
    from html import escape
    lines = ['<section class="panel"><h2>動物分類</h2><p>対策グループ：' +
             escape(' / '.join(groups) or '未特定') + '</p>']
    for filename, result in predictions.items():
        lines.append('<h3>' + escape(filename) + '</h3>')
        for detection in result.get('detections', []):
            value = detection['taxonomy']
            top = next(iter(detection.get('candidates', [])), {})
            text = (f"科：{value['family_name'] or '未特定'} / 種：{value['species_name'] or '未特定'}"
                    f" / 階級：{value['rank']} / 信頼度：{top.get('score', 0):.1%}"
                    f" / グループ採用：{'あり' if detection['group_accepted'] else 'なし'}")
            lines.append('<p>' + escape(text) + '</p>')
            lines.append('<details><summary>地域補正前の候補</summary>')
            for candidate in detection.get('raw_candidates', []):
                lines.append('<p>' + escape(f"{candidate.get('name', '')} {candidate.get('score', 0):.1%}") + '</p>')
            lines.append('</details>')
    return ''.join(lines) + '</section>'
