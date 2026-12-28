-- One row per location seen in Silver, plus the Unknown member.

with places as (
    select distinct continent, sub_continent, country, region, metro, city
    from {{ ref('slv_sessions') }}
)

select
    {{ geography_key('continent', 'sub_continent', 'country', 'region', 'metro', 'city') }} as geography_key,
    continent,
    sub_continent,
    country,
    region,
    metro,
    city
from places

union all

select {{ unknown_key() }}, 'Unknown', 'Unknown', 'Unknown', 'Unknown', 'Unknown', 'Unknown'
