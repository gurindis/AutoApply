# AutoApply integration

The [gurindis/AutoApply fork](https://github.com/gurindis/AutoApply/tree/codex/koi-integration) is based on the installed upstream `v2.1.2`. Its optional adapter reads Koi through a SQLite `mode=ro`, `query_only` connection and enters postings through AutoApply's existing `discover.upsert`. It never claims jobs or writes Koi application statuses. Worker A remains available; this integration does not replace an assigned worker or modify Workers B–P.

Put the local configuration shown in `koi.example.json` at AutoApply's existing `data/koi.json`. Keep this file private and out of Git. It contains paths, not passwords or API keys. The scheduler checks every five minutes while AutoApply is running and automatic work is unpaused. Synchronization can also be invoked locally with `from autoapply import koi; koi.sync()`. This explicit intake does not start an application or an AI call.

The adapter extracts the default candidate `SELECT` from **this repository's `SIMPLE_APPLICATION_WORKFLOW.md`** at each sync. The file remains the owner of eligibility, exclusions and ranking. An absent/unrecognized policy, unreadable database or invalid posting stops intake. It reads all candidates in bounded pages in a single snapshot. Missing/ineligible jobs are not declared closed or deleted: queue eligibility is not evidence that a posting closed. Sync is intake only; revalidate eligibility and perform canonical atomic claims before any future Koi application-worker cutover.

| Koi | AutoApply |
| --- | --- |
| `job_id` | `source_id`, with `source = koi`; AutoApply's integer `id` stays its own |
| `linkedin_job_url` | `apply_url` |
| `company` | `company` |
| `job_title` | `title` |
| `fit_score` | initial displayed `score`, plus preserved Koi baseline metadata |
| `location` | `location` |
| `salary_text` | `salary` |
| `posted_time_text` | `posted` (source text retained) |
| `first_seen_at` | `first_seen` (UTC) |
| `job_description` | `jd_text` |

Manual and Koi postings are excluded from automatic scoring and the programme-rule score overwrite. Existing individual **Score** and selected-postings bulk **Score** remain available. Requested results update the existing score display and append an immutable-by-sync history under `settings['scoring.history:<AutoApply ID>']`. Koi's baseline is under `settings['koi.posting:<AutoApply ID>']`; sync never rewrites it in Koi and never clears experiments. History records the configured model/provider; actual fallback requests remain in AutoApply's existing AI request history. Koi postings do not start automatic applications from experimental scores. No UI or database schema change is required.

Employer credential scope and Keychain I/O use the existing installed Koi `workday-keychain.cjs`, loaded as a library in a private child pipe. No worker is contacted or changed. Workday uses its host/tenant/career-site service, and generic HTTPS sites use exact origin/path services. Shared ATS origins require an employer path. Ambiguous/mismatched accounts fail without choosing an unrelated account. The verified employer page establishes the reference before credential access; credentials never go through the LLM, chat or logs.

Previously saved AutoApply passwords keep their original storage and precedence. A matching Koi credential is referenced, never copied into AutoApply's credential store. New shared registrations are staged under a separate Keychain pending item and promoted only after AutoApply records a successful sign-in; conflicting active shared credentials are not overwritten. Password replacement for an existing shared credential remains the established Koi prepare/verify/commit workflow. Deleting an AutoApply account does not delete a shared Koi password. Identity-provider accounts, API keys and Gmail OAuth use AutoApply's original secret implementation.

Before an in-place update, take a private copy of the full application installation, the app bundle and a SQLite online backup (including data outside the DB). Update only the six existing Python files and add the three adapter files; leave the venv, UI, app bundle, data, knowledge, browser profiles, API credentials and Gmail token alone. Preserve all settings; explicitly prevent automatic upstream updates from replacing the integration if necessary. Validate against a copied database before restarting an idle, paused installation.

Rollback is described in the deployment report kept with the local backup. Prefer restoring only changed code and removing `data/koi.json`, preserving any new application history. A full data restore is available but discards changes after that backup. Neither rollback needs changes to Worker A or Workers B–P, or deletion of shared credentials.
