"""Check the active temporary language demo with one TRAINING reference.

This verifies wiring, not accuracy. Does not activate a camera or save room keys.
Run with .venv/bin/python after the launcher prints its HTTPS address.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]


def main():
    active = json.loads((ROOT / 'data/local/calls/active-demo.json').read_text())
    base = active['url'].split('/#')[0]
    base_headers = {'X-Neosignis-Call': '1', 'Origin': base}
    checks, seats = {}, []
    report = {'schema_version': 'neosignis.public-call-language-check.v1', 'url': active['url'],
              'test_examples_used': 0, 'purpose': 'public transport and training-reference wiring, not independent accuracy evaluation'}
    stage = 'health'
    try:
        with httpx.Client(base_url=base, timeout=30) as client:
            for key, path in [('health', '/healthz'), ('page', '/')]:
                response = client.get(path)
                response.raise_for_status()
                checks[key] = response.status_code
            checks['private_paths'] = {path: client.get(path).status_code for path in (
                '/engine/v1/capabilities', '/research/status', '/data/local/call-language/hello.mp4', '/docs')}
            assert all(code == 404 for code in checks['private_paths'].values())
            stage = 'room'
            response = client.post('/call-api/rooms', headers=base_headers)
            response.raise_for_status()
            room = response.json()
            path = '/call-api/rooms/' + room['room']
            try:
                for key in ['token', 'invite_token']:
                    headers = base_headers | {'Authorization': 'Bearer ' + room[key]}
                    response = client.post(path + '/join', headers=headers)
                    response.raise_for_status()
                    joined = response.json()
                    headers['X-Call-Connection'] = joined['connection']
                    seats.append(headers)
                    assert joined['language']['sign_to_text']['available'] and joined['language']['text_to_sign']['available']
                headers = seats[0]
                response = client.post(path + '/render-reference', headers=headers, json={'text': 'hello'})
                response.raise_for_status()
                media_url = path + '/reference/' + response.json()['asset']['id']
                checks['anonymous_reference'] = client.get(media_url, headers=base_headers).status_code
                assert checks['anonymous_reference'] == 404
                asset = json.loads((ROOT / 'data/local/call-language/catalog.json').read_text())['assets'][0]
                assert asset['source_partition'] == 'train'
                stage = 'reference_ranges'

                def part(start):
                    end = min(start + 262143, asset['bytes'] - 1)
                    response = client.get(media_url, headers=headers | {'Range': f'bytes={start}-{end}'})
                    assert response.status_code == 206 and len(response.content) == end - start + 1
                    return response.content

                with ThreadPoolExecutor(max_workers=4) as pool:
                    media = b''.join(pool.map(part, range(0, asset['bytes'], 262144)))
                checks['reference_sha256_matches'] = hashlib.sha256(media).hexdigest() == asset['sha256']
                assert checks['reference_sha256_matches']
                checks['unsupported_sentence'] = client.post(path + '/render-reference', headers=headers, json={'text': 'I need help'}).status_code
                assert checks['unsupported_sentence'] == 422
                stage = 'actual_model'
                response = client.post(path + '/recognize-preview', headers=headers | {
                    'X-Neosignis-Experimental': 'acknowledged', 'Content-Type': 'video/mp4'},
                    content=(ROOT / 'data/local/call-language' / asset['path']).read_bytes())
                response.raise_for_status()
                result = checks['real_model_result'] = response.json()
                assert result['quality_validated'] is False and result['confidence'] is None and result['translated_text'] is None
                report['passed'] = True
            finally:
                for headers in seats:
                    try:
                        client.post(path + '/leave', headers=headers)
                    except httpx.HTTPError:
                        pass
    except Exception as exc:
        report.update(passed=False, failed_stage=stage, error=type(exc).__name__)
    report.update(checked_at_unix=time.time(), checks=checks)
    (ROOT / 'data/local/calls/public-language-check.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
