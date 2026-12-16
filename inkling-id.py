"""Resolve a verified Inkling identity through the local PolyStrata API."""
import json
import sys
import http.client


def identify(health, catalog):
    if health.get('status') != 'ok':
        raise ValueError('PolyStrata is not ready')
    name = str(health.get('model') or '').lower()
    ids = [row['id'] for row in catalog['data'] if isinstance(row.get('id'), str)]
    explicit = [m for m in ids if 'inkling' in m.lower()]
    if name and name != 'strata' and 'inkling' not in name:
        raise ValueError('Health reports a different model')
    if len(explicit) == 1:
        return explicit[0]
    if 'inkling' in name and 'strata' in ids:
        return 'strata'
    raise ValueError('Cannot verify a unique Inkling model')


def read(port, path):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=4)
    try:
        conn.request('GET', path)
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(f'{path} returned HTTP {response.status}')
        return json.loads(response.read(1048576))
    finally:
        conn.close()


if __name__ == '__main__':
    port = int(sys.argv[1])
    try:
        print(identify(read(port, '/health'), read(port, '/v1/models')))
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as exc:
        sys.exit(f'Inkling probe failed on {port}: {exc}')
