-- Freshness without the clock (the data is from 2016, decision A4):
-- 1. every date in Bronze has been built into Silver;
-- 2. if Airflow passes `expected_date` (the date it just loaded), Silver's latest
--    date is that date:  dbt build --vars '{expected_date: 2016-11-25}'
-- Returns one row per problem (none = pass).
-- Dates in the var `held_back_dates` are skipped in check 1 (decision 19).
{% set held_back = var('held_back_dates', []) %}

with bronze_dates as (
    select distinct date as session_date from {{ ref('stg_ga__sessions') }}
),

silver_dates as (
    select distinct session_date from {{ ref('slv_sessions') }}
)

select 'date in Bronze but not in Silver' as problem, b.session_date
from bronze_dates as b
left join silver_dates as s using (session_date)
where s.session_date is null
{% if held_back %}
  and b.session_date not in ({% for d in held_back %}date '{{ d }}'{{ ', ' if not loop.last }}{% endfor %})
{% endif %}

{% if var('expected_date', none) is not none %}
union all

select 'latest Silver date is not the expected date' as problem, max(session_date)
from silver_dates
having max(session_date) <> date '{{ var("expected_date") }}'
{% endif %}
