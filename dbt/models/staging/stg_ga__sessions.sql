{{ config(event_time='date') }}  {# lets microbatch models filter Bronze to one day #}
-- The only model that reads the Bronze sessions table. Silver models select from
-- this one, so a change in how Bronze is read (catalog, format) is made here only.
-- No cleaning here: names and types stay as in the source. Added: the session key,
-- and one row per key (a rerun of a Bronze day replaces it, so duplicates are not
-- expected; if one appears, the latest load wins).

select
    {{ session_key('fullVisitorId', 'visitId', 'date') }} as session_key,
    *
from {{ source('bronze', 'sessions') }}
qualify row_number() over (
    partition by fullVisitorId, visitId, date
    order by _ingested_at desc
) = 1
