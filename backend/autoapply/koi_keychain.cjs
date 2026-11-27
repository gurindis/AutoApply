// Private child pipe only. Never execute this helper through an agent/tool shell.
// Scope derivation and Keychain I/O are the unmodified, installed Koi implementation.
const fs = require('node:fs');
(async () => {
  const req = JSON.parse(fs.readFileSync(0, 'utf8'));
  const {websiteService, keychainStore} = require(req.module);
  const {execFileSync} = require('node:child_process');
  const result = execFileSync('/usr/bin/security', ['default-keychain', '-d', 'user'], {encoding:'utf8', stdio:['ignore','pipe','ignore']});
  const path = req.keychain || /^\s*"([^"\r\n]+)"\s*$/.exec(result)?.[1];
  if (!path?.startsWith('/')) throw Error();
  const store = keychainStore(path);
  if (req.op === 'resolve') {
    const u = new URL(req.url);
    if (u.protocol !== 'https:' || u.username || u.password || u.port) throw Error();
    let scopes;
    if (/(^|\.)(myworkdayjobs|myworkdaysite)\.com$/.test(u.hostname)) {
      scopes = [u.origin + u.pathname];
    } else {
      const parts = u.pathname.split('/').filter(Boolean);
      // Shared ATS hosts require an employer path. Never search the whole host.
      const shared = /(^|\.)(lever\.co|greenhouse\.io|ashbyhq\.com|smartrecruiters\.com|workable\.com)$/.test(u.hostname);
      const minimum = shared ? 1 : 0;
      if (shared && !parts.length) throw Error();
      scopes = [];
      for (let n = Math.min(parts.length, 8); n >= minimum; --n)
        scopes.push(u.origin + (n ? '/' + parts.slice(0,n).join('/') : ''));
    }
    for (const site of scopes) {
      const service = websiteService(site, u.href);
      const accounts = await store.accounts(service);
      let account = req.account || '';
      if (service.startsWith('com.gurinder.playwright.workday.v2:')) account = account.toLowerCase();
      if (accounts.length) {
        if (!account && accounts.length === 1) account = accounts[0];
        if (!account || !accounts.includes(account)) throw Error();
        process.stdout.write(JSON.stringify({site, service, account, found:true})); return;
      }
    }
    const site = scopes.at(-1), service = websiteService(site, u.href);
    const account = service.startsWith('com.gurinder.playwright.workday.v2:') ? req.account?.toLowerCase() : req.account;
    if (!account || account.length > 254 || /[\x00-\x1f\x7f]/.test(account)) throw Error();
    if (service.startsWith('com.gurinder.playwright.workday.v2:') && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(account)) throw Error();
    process.stdout.write(JSON.stringify({site, service, account, found:false})); return;
  }
  const ref = req.ref;
  if (websiteService(ref.site, ref.site) !== ref.service || !ref.account) throw Error();
  const ident = {service:ref.service, email:ref.account};
  const pending = {service:ref.service + ':autoapply.pending', email:ref.account};
  if (req.op === 'get') {
    process.stdout.write(JSON.stringify({password: await store.find(ident) || await store.find(pending) || null}));
  } else if (req.op === 'stage') {
    const active = await store.find(ident);
    if (active !== undefined) {
      if (active !== req.password) throw Error(); // Never overwrite a shared credential before verified recovery.
    } else {
      const staged = await store.find(pending);
      if (staged !== undefined && staged !== req.password) throw Error();
      if (staged === undefined) await store.add(pending, req.password);
    }
    process.stdout.write('{}');
  } else if (req.op === 'commit') {
    const staged = await store.find(pending);
    if (staged !== undefined) {
      const active = await store.find(ident);
      if (active !== undefined && active !== staged) throw Error();
      if (active === undefined) await store.add(ident, staged);
      await store.remove(pending);
    }
    process.stdout.write('{}');
  } else throw Error();
})().catch(() => { process.stderr.write('Koi credential operation unavailable'); process.exitCode = 1; });
