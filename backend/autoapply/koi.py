"""Optional Koi intake. Koi is read-only; postings enter through discover.upsert.

Configuration is local data/koi.json. Eligibility SQL is read from the owning
job-application-autofill workflow, never maintained as another set of filters.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from . import config, db, discover
from .models import Job, Setting, now

log = logging.getLogger('autoapply.koi')
_lock = threading.Lock()
PROTECTED = ('manual', 'koi')


def options() -> dict:
    path = config.DATA / 'koi.json'
    return json.loads(path.read_text()) if path.exists() else {}


def candidate_sql(workflow: Path) -> str:
    text = workflow.read_text(encoding='utf-8')
    match = re.search(r'WITH candidates AS \(\s*(SELECT job_id\s+FROM jobs\s+WHERE .*?LIMIT :batch_limit)\s*\)\s*UPDATE jobs', text, re.S)
    if not match:
        raise ValueError('Canonical Koi queue SQL was not found; intake stopped')
    return match[1] + ' OFFSET :batch_offset'


def read_candidates(opts: dict) -> tuple[list[dict], str]:
    workflow = Path(opts['workflow'])
    sql = candidate_sql(workflow)
    path = Path(opts['database']).resolve(strict=True)
    rows = []
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=10) as con:
        con.row_factory = sqlite3.Row
        con.execute('PRAGMA query_only=ON')
        con.execute('BEGIN')  # all pages describe one consistent shortlist
        for offset in range(0, 100000, 500):
            batch = con.execute('SELECT * FROM jobs WHERE job_id IN (' + sql + ') ORDER BY job_id',
                                {'batch_limit': 500, 'batch_offset': offset}).fetchall()
            rows.extend(dict(r) for r in batch)
            if len(batch) < 500:
                break
        else:
            raise ValueError('Koi intake safety cap reached; no postings imported')
    return rows, hashlib.sha256(workflow.read_bytes()).hexdigest()


def posting(row: dict) -> dict:
    url = str(row.get('linkedin_job_url') or '')
    u = urlsplit(url)
    if u.scheme != 'https' or u.hostname not in ('linkedin.com', 'www.linkedin.com') or not re.fullmatch(r'/jobs/view/\d+/?', u.path):
        raise ValueError('Koi posting needs a canonical HTTPS LinkedIn job URL')
    first = datetime.fromisoformat(str(row['first_seen_at']).replace('Z', '+00:00'))
    score = float(row['fit_score'])
    if not 0 <= score <= 10:
        raise ValueError('Koi fit score is outside 0-10')
    return {'source_id': str(row['job_id']), 'apply_url': url, 'company': row.get('company') or '',
            'title': row.get('job_title') or '', 'score': score, 'location': row.get('location') or '',
            'salary': row.get('salary_text') or '', 'posted': row.get('posted_time_text') or '',
            'first_seen': first.astimezone(timezone.utc).replace(tzinfo=None), 'jd_text': row.get('job_description') or '', 'jd_partial': 'whole',
            'ats': 'generic', 'channel': 'employer site'}


def sync() -> dict:
    opts = options()
    if not opts.get('enabled'):
        return {'disabled': True}
    if not _lock.acquire(blocking=False):
        return {'busy': True}
    try:
        rows, policy = read_candidates(opts)
        mapped = [posting(r) for r in rows]  # validate the entire snapshot before writing anything
        collisions = 0
        accepted = []
        with db.session() as s:
            for r in mapped:
                j = s.query(Job).filter_by(source='koi', source_id=r['source_id']).first()
                if j is None:
                    matches = s.query(Job).filter(Job.apply_url == r['apply_url']).all()
                    if len(matches) > 1 or (matches and matches[0].source != 'manual'):
                        collisions += 1
                        continue
                    if matches:
                        # A manually added copy becomes this source's existing posting,
                        # retaining its ID/history and all original values for rollback.
                        j = matches[0]
                        key = f'koi.original:{j.id}'
                        if s.get(Setting, key) is None:
                            original = {c.name: getattr(j, c.name) for c in Job.__table__.columns}
                            s.add(Setting(key=key, value=json.dumps(original, default=str)))
                        edits = dict(j.edited or {})
                        for field in discover.FIELDS:
                            if getattr(j, field):
                                edits.setdefault(field, getattr(j, field))
                        j.edited = edits
                        j.source, j.source_id = 'koi', r['source_id']
                accepted.append(r)
        out = discover.upsert(accepted, source='koi', complete=False)
        with db.session() as s:
            for r in accepted:
                j = s.query(Job).filter_by(source='koi', source_id=r['source_id']).one()
                key = f'koi.posting:{j.id}'
                entry = s.get(Setting, key)
                old = json.loads(entry.value) if entry else {}
                # Only refresh a baseline still displayed as a baseline. Experiments and user edits stay.
                history = s.get(Setting, f'scoring.history:{j.id}')
                if not history and 'score' not in (j.edited or {}) and (j.score is None or j.score == old.get('fit_score')):
                    j.score = r['score']
                if not old:
                    j.first_seen = r['first_seen']
                value = {'job_id': r['source_id'], 'fit_score': r['score'], 'first_seen_at': r['first_seen'].isoformat(),
                         'policy_sha256': policy, 'synced_at': now().isoformat()}
                if entry:
                    entry.value = json.dumps(value)
                else:
                    s.add(Setting(key=key, value=json.dumps(value)))
        return {**out, 'collisions': collisions, 'policy_sha256': policy}
    finally:
        _lock.release()


def tick() -> None:
    if db.get_setting('schedule.paused') or db.get_setting('schedule.draining'):
        return
    try:
        sync()
    except Exception:
        # No database rows, URLs, descriptions or configuration values in logs.
        log.error('Koi synchronization failed; check local configuration and canonical workflow')
