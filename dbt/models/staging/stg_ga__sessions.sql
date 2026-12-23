-- The only model that reads the Bronze sessions table. Silver models select from
-- this one, so a change in how Bronze is read (catalog, format) is made here only.
-- No cleaning here: names and types stay as in the source.
select *
from {{ source('bronze', 'sessions') }}
