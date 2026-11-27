# Frozen canonical eligibility fixture (2026-11-27)

Source: gurindis/job-application-autofill/SIMPLE_APPLICATION_WORKFLOW.md.
Production reads the configured owning workflow, not this fixture.

```sql
WITH candidates AS (
  SELECT job_id
  FROM jobs
  WHERE (application_status = 'NOT_STARTED' OR (application_status IS NULL AND application_updated_at IS NULL))
    AND julianday(first_seen_at) >= julianday('2026-11-01T00:00:00-04:00')
    AND capability_status = 'PASS'
    AND interest_status = 'YES'
    AND fit_score >= 5
    AND pipeline_state <> 'TRASHED'
    AND LOWER(REPLACE(REPLACE(TRIM(COALESCE(company, '')), ' ', ''), '-', '')) NOT LIKE '%capitalone%'
    AND LOWER(REPLACE(REPLACE(TRIM(COALESCE(company, '')), ' ', ''), '-', '')) NOT LIKE '%doordash%'
  AND LOWER(REPLACE(REPLACE(TRIM(COALESCE(company, '')), ' ', ''), '-', '')) NOT LIKE '%gategroup%'
  AND LOWER(REPLACE(REPLACE(TRIM(COALESCE(company, '')), ' ', ''), '-', '')) NOT LIKE '%gategourmet%'
  AND LOWER(REPLACE(REPLACE(TRIM(COALESCE(company, '')), ' ', ''), '-', '')) NOT LIKE '%worldbank%'
  AND LOWER(TRIM(COALESCE(company, ''))) NOT IN ('wbg','ibrd','ida','ifc','miga','icsid','international bank for reconstruction and development','international development association','international finance corporation','multilateral investment guarantee agency','international centre for settlement of investment disputes')
  AND LOWER(REPLACE(REPLACE(TRIM(COALESCE(company, '')), ' ', ''), '-', '')) NOT LIKE '%amazon%'
  AND LOWER(TRIM(COALESCE(company, ''))) <> 'aws'
  AND LOWER(TRIM(COALESCE(company, ''))) NOT LIKE 'aws %'
  AND LOWER(TRIM(COALESCE(company, ''))) NOT LIKE 'aws-%'
    AND UPPER(REPLACE(REPLACE(TRIM(COALESCE(application_type, '')), ' ', '_'), '-', '_')) NOT LIKE '%EASY_APPLY%'
  ORDER BY fit_score DESC,
           last_seen_at DESC,
           COALESCE(applicant_count, 2147483647) ASC,
           CASE WHEN salary_currency = 'USD' AND salary_period = 'year'
                     AND salary_min IS NOT NULL AND salary_max IS NOT NULL
                THEN (salary_min + salary_max) / 2.0 END DESC,
           job_id ASC
  LIMIT :batch_limit
)
UPDATE jobs
```
