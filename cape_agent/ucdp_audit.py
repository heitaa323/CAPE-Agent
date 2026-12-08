"""Bounded snapshot auditor for UCDP country/year sum_best integer evidence."""
from __future__ import annotations
import csv
import hashlib
from pathlib import Path
import re
from .verifier import evidence_digest


def _sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def _norm(value):
    return ' '.join(str(value).split()).casefold()


def certify(records, csv_path):
    """Return attestations for exact event-set & sum in the supplied CSV.

    Trust is conditioned on running this code and receiving its output in-process;
    a model-supplied dict or an untrusted external file is not an attestation.
    It verifies numeric parse and snapshot coverage, not factual truth or bias.
    """
    csv_hash = _sha(csv_path)
    buckets = {}
    for rec in records:
        if (rec.get('action'), rec.get('output_field'), rec.get('source'), rec.get('measure'),
                rec.get('statistic'), rec.get('unit')) != ('ucdp.sum_fatalities', 'fatality_total', 'UCDP', 'FATALITIES', 'SUM_BEST', 'persons'):
            raise ValueError('UNSUPPORTED_EVIDENCE_CONTRACT')
        if (rec.get('snapshot_sha256') or {}).get('ucdp') != csv_hash:
            raise ValueError('SNAPSHOT_HASH_MISMATCH')
        fields = rec.get('resolved_inputs') or {}
        if set(fields) != {'country', 'year'} or not isinstance(fields['country'], str) or type(fields['year']) is not int:
            raise ValueError('INVALID_RESOLVED_INPUTS')
        key = (_norm(fields['country']), fields['year'])
        buckets.setdefault(key, {'ids': [], 'sum': 0})
    with Path(csv_path).open('r', encoding='utf-8-sig', newline='') as f:
        for row in csv.DictReader(f):
            try:
                key = (_norm(row['country']), int(row['year']))
            except (ValueError, KeyError):
                raise ValueError('MALFORMED_SCOPE_ROW')
            if key not in buckets:
                continue
            best = row.get('best', '')
            if not re.fullmatch(r'-?\d+', best):
                raise ValueError('NONINTEGER_BEST')
            event_id = row.get('id', '')
            if not event_id:
                raise ValueError('MISSING_EVENT_ID')
            buckets[key]['ids'].append(event_id)
            buckets[key]['sum'] += int(best)
    result = {}
    for rec in records:
        key = (_norm(rec['resolved_inputs']['country']), rec['resolved_inputs']['year'])
        observed = buckets[key]
        ids = observed['ids']
        locators = rec.get('record_locators')
        if not ids or len(ids) != len(set(ids)) or not isinstance(locators, list):
            raise ValueError('UNVERIFIABLE_OR_EMPTY_POPULATION')
        if len(locators) != len(ids) or set(map(str, locators)) != set(ids):
            raise ValueError('LOCATOR_POPULATION_MISMATCH')
        if rec.get('cardinality_observed') != len(ids) or type(rec.get('value')) is not int or rec['value'] != observed['sum']:
            raise ValueError('COUNT_OR_SUM_MISMATCH')
        out_key = (rec['step_id'], rec['output_field'])
        if out_key in result:
            raise ValueError('DUPLICATE_EVIDENCE')
        result[out_key] = {'state': 'VERIFIED_SNAPSHOT_INTEGER', 'evidence_id': rec['id'],
                           'evidence_sha256': evidence_digest(rec), 'value': observed['sum'],
                           'snapshot_sha256': rec['snapshot_sha256'], 'row_count': len(ids),
                           'proof_scope': 'CSV_SNAPSHOT_ONLY', 'raw_field': 'best'}
    return result
