-- One row per traffic combination seen in Silver, plus the Unknown member.

with combos as (
    select distinct
        channel_grouping,
        traffic_source  as source,
        traffic_medium  as medium,
        campaign,
        keyword,
        ad_content
    from {{ ref('slv_sessions') }}
)

select
    {{ channel_key('channel_grouping', 'source', 'medium', 'campaign', 'keyword', 'ad_content') }} as channel_key,
    channel_grouping,
    source,
    medium,
    campaign,
    keyword,
    ad_content,
    -- the label, not medium: medium is (none) for most Paid Search sessions
    channel_grouping in ('Paid Search', 'Display') as is_paid
from combos

union all

select {{ unknown_key() }}, 'Unknown', 'Unknown', 'Unknown', 'Unknown', 'Unknown', 'Unknown', false
