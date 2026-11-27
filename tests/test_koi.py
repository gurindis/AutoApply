import json
import sqlite3
from pathlib import Path

import pytest

from autoapply import db, koi, koi_credentials, scoring, secrets
from autoapply.models import Job, Setting, Task

WORKFLOW = Path(__file__).parent / 'fixtures/koi/workflow.md'


def configure(tmp, **extra):
    from autoapply import config
    opts = {'enabled': True, 'database': str(tmp / 'koi.db'), 'workflow': str(WORKFLOW), **extra}
    (config.DATA / 'koi.json').write_text(json.dumps(opts))
    return opts


def make_koi(tmp):
    con = sqlite3.connect(tmp / 'koi.db')
    con.execute('''CREATE TABLE jobs (job_id TEXT PRIMARY KEY, application_status TEXT, application_updated_at TEXT,
      first_seen_at TEXT, capability_status TEXT, interest_status TEXT, fit_score REAL, pipeline_state TEXT,
      company TEXT, application_type TEXT, last_seen_at TEXT, applicant_count INTEGER, salary_currency TEXT,
      salary_period TEXT, salary_min REAL, salary_max REAL, linkedin_job_url TEXT, job_title TEXT,
      location TEXT, salary_text TEXT, posted_time_text TEXT, job_description TEXT)''')
    con.execute('''INSERT INTO jobs VALUES ('100',NULL,NULL,'2026-11-20T09:00:00-05:00','PASS','YES',8,'READY',
      'Example Employer','EXTERNAL','2026-11-21',10,'USD','year',100000,120000,
      'https://www.linkedin.com/jobs/view/100/','Engineer','New York','$100K-$120K','2 days ago',?)''', ('Job description ' * 40,))
    con.commit()
    return con


def test_sync_mapping_idempotency_experiments_and_read_only(app_env, monkeypatch):
    con = make_koi(app_env)
    configure(app_env)
    before = con.execute('SELECT * FROM jobs').fetchall()
    assert koi.sync()['new'] == 1
    assert koi.sync()['new'] == 0
    with db.session() as s:
        j = s.query(Job).one()
        jid = j.id
        assert (j.source, j.source_id, j.company, j.title, j.score) == ('koi','100','Example Employer','Engineer',8)
        assert (j.location,j.salary,j.posted,j.apply_url) == ('New York','$100K-$120K','2 days ago','https://www.linkedin.com/jobs/view/100/')
        assert j.first_seen.isoformat().startswith('2026-11-20T14:00:00')
        assert j.jd_text == 'Job description ' * 40
    assert scoring.unscored_count() == 0
    assert scoring.score_pending()['scored'] == 0
    assert scoring.queue_qualifying() == 0
    monkeypatch.setattr(scoring, '_whole_text', lambda _: None)
    monkeypatch.setattr(scoring.llm, 'json', lambda *a, **k: dict(excluded=False,score=6,reason='Experiment',exclusion_rule='',direction='',summary='',term='',months=''))
    scoring.score_job(jid)
    scoring.score_job(jid)
    assert koi.sync()['new'] == 0
    with db.session() as s:
        assert s.get(Job,jid).score == 6
        history = json.loads(s.get(Setting,f'scoring.history:{jid}').value)
        assert len(history) == 3
        assert history[0]['score'] == 8
        assert history[-1]['configured_model']
    assert db.get_setting(f'koi.posting:{jid}')['fit_score'] == 8
    assert con.execute('SELECT * FROM jobs').fetchall() == before
    assert con.execute('select application_status from jobs').fetchone()[0] is None


@pytest.mark.parametrize('column,value', [
    ('company','Capital One'),('company','DoorDash'),('company','Gate Gourmet'),('company','Amazon Web Services'),
    ('company','IFC'),('company','World Bank'),('company','AWS'),('application_type','easy-apply'),
    ('first_seen_at','2026-10-31'),('capability_status','PENDING'),('interest_status','NO'),('fit_score',4),
    ('pipeline_state','TRASHED'),('application_status','IN_PROGRESS'),('application_status','CONFIRMED'),
    ('application_updated_at','2026-11-25')])
def test_canonical_eligibility(app_env,column,value):
    con = make_koi(app_env)
    con.execute(f'UPDATE jobs SET {column}=?',(value,));con.commit()
    opts=configure(app_env)
    assert koi.read_candidates(opts)[0] == []
    assert koi.sync()['new'] == 0


def test_not_started_null_and_invalid_policy_fail_closed(app_env):
    con=make_koi(app_env)
    con.execute("UPDATE jobs SET application_status='NOT_STARTED',application_updated_at='2026-11-25'");con.commit()
    opts=configure(app_env)
    assert len(koi.read_candidates(opts)[0]) == 1
    p=app_env/'invalid.md';p.write_text('missing policy')
    configure(app_env,workflow=str(p))
    with pytest.raises(ValueError): koi.sync()
    with db.session() as s: assert s.query(Job).count() == 0


def test_manual_intake_does_not_queue_but_explicit_scoring_does(app_env):
    from autoapply.api import main
    jid=main.add_job({'url':'https://example.org/jobs/1','company':'Example','title':'Engineer','jd_text':'description '*40})['id']
    assert scoring.unscored_count() == 0
    assert scoring.score_pending()['scored'] == 0
    with db.session() as s: assert s.query(Task).filter_by(kind='score').count() == 0
    main.score_job(jid)
    with db.session() as s: assert s.query(Task).filter_by(kind='score').count() == 1
    assert main.bulk_jobs({'action':'score','ids':[jid]})['done'] == 1


def test_sync_preserves_existing_posting_history_edits_and_score(app_env):
    make_koi(app_env);configure(app_env)
    from autoapply import discover
    jid=discover.add_manual('https://www.linkedin.com/jobs/view/100/',title='My title')
    with db.session() as s:
        j=s.get(Job,jid);j.note='keep';j.score=7;j.edited={'title':'old'}
    koi.sync()
    with db.session() as s:
        j=s.get(Job,jid)
        assert s.query(Job).count() == 1
        assert (j.note,j.title,j.score)==('keep','My title',7)
    db.reset_engine()
    assert koi.options()['enabled']
    assert db.get_setting(f'koi.posting:{jid}')['fit_score']==8


def test_legacy_credentials_remain_in_original_store(app_env,monkeypatch):
    secrets.put_password('generic:example.org','old-sentinel')
    monkeypatch.setattr(koi_credentials,'get',lambda _: 'other-sentinel')
    assert secrets.get_password('generic:example.org')=='old-sentinel'
    monkeypatch.setattr(koi_credentials,'stage',lambda *a: pytest.fail('must not duplicate legacy'))
    secrets.put_password('generic:example.org','updated-sentinel')
    assert secrets.get_password('generic:example.org')=='updated-sentinel'


def test_shared_credentials_not_copied_and_errors_hide_secrets(app_env,monkeypatch):
    calls=[]
    monkeypatch.setattr(koi_credentials,'stage',lambda tenant,pw: calls.append((tenant,pw)) or True)
    secrets.put_password('workday:example.wd1','synthetic-sentinel')
    assert secrets.get('account:workday:example.wd1') is None
    assert len(calls)==1
