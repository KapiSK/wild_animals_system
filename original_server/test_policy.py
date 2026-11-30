"""Explicit test provenance; camera names never determine test status."""


def upload_policy(headers):
    test = headers.get('X-Test-Data', '').lower() == 'true'
    return {'is_test': test,
            'include_in_statistics': not test or headers.get('X-Test-Statistics', '').lower() == 'true',
            'send_notification': not test or headers.get('X-Test-Notify', '').lower() == 'true'}


def cycle_policy(payloads):
    payloads = list(payloads)
    test = any(p.get('is_test', False) for p in payloads)
    return {'is_test': test,
            'include_in_statistics': all(p.get('include_in_statistics', not p.get('is_test', False)) for p in payloads),
            'send_notification': all(p.get('send_notification', not p.get('is_test', False)) for p in payloads)}
