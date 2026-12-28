-- One row per page: host plus path without the query string, plus the Unknown member.
-- Titles vary for some pages; the title from the latest day wins, with a fixed
-- tie-break inside a day (highest hit_key) so rebuilds give the same answer.

select
    {{ page_key('hostname', 'page_path') }}                       as page_key,
    hostname,
    {{ page_path_clean('page_path') }}                            as page_path,
    arg_max(page_title, cast(session_date as varchar) || hit_key)        as page_title,
    arg_max(page_path_level_1, cast(session_date as varchar) || hit_key) as page_path_level_1
from {{ ref('slv_hits') }}
group by hostname, {{ page_path_clean('page_path') }}

union all

select {{ unknown_key() }}, 'Unknown', 'Unknown', 'Unknown', 'Unknown'
