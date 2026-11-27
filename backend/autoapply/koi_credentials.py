"""Koi Keychain references; no password is copied into AutoApply's store.

The installed Koi runtime owns scope derivation and storage. It is loaded as a
library in a private child process, without connecting to or changing a worker.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from . import db, koi, sites
from .models import Account


class Unavailable(RuntimeError):
    pass


def enabled() -> bool:
    return bool(koi.options().get('credentials', {}).get('enabled'))


def call(op: str, **values) -> dict:
    opts = koi.options()['credentials']
    request = {'op': op, 'module': opts['module'], 'keychain': opts.get('keychain'), **values}
    try:
        proc = subprocess.run([opts['node'], str(Path(__file__).with_name('koi_keychain.cjs'))],
                              input=json.dumps(request), capture_output=True, text=True, timeout=60)
        if proc.returncode:
            raise Unavailable('Koi credential operation unavailable')
        return json.loads(proc.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise Unavailable('Koi credential operation unavailable') from None


def reference(tenant: str) -> dict | None:
    return db.get_setting(f'koi.credential:{tenant}') if enabled() else None


def bind(tenant: str, url: str, account: str = '') -> None:
    if not enabled() or tenant.startswith(('idp:', 'pdportal:', 'system:')):
        return
    # Only the actual employer page can establish a new shared credential scope.
    if sites.key_of(url) != tenant:
        return
    with db.session() as s:
        a = s.get(Account, tenant)
        preferred = (a.login_email if a else '') or account or db.get_setting('account.email') or ''
    ref = call('resolve', url=url, account=preferred)
    db.set_setting(f'koi.credential:{tenant}', ref)
    if ref['found']:
        with db.session() as s:
            a = s.get(Account, tenant)
            if a is None:
                a = Account(tenant_key=tenant, ats=tenant.split(':')[0], host=urlsplit(url).hostname or '')
                s.add(a)
            if a.login_email and a.login_email != ref['account']:
                raise Unavailable('Koi account selection requires an explicit matching account')
            a.login_email, a.has_password = ref['account'], 1


def get(tenant: str) -> str | None:
    ref = reference(tenant)
    return call('get', ref=ref).get('password') if ref else None


def stage(tenant: str, password: str) -> bool:
    ref = reference(tenant)
    if not ref:
        if enabled() and not tenant.startswith(('idp:', 'pdportal:', 'system:')):
            raise Unavailable('Open the verified employer page before saving its shared credential')
        return False
    call('stage', ref=ref, password=password)
    return True


def commit(tenant: str) -> None:
    ref = reference(tenant)
    if ref:
        call('commit', ref=ref)
