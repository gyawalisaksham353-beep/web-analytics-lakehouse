-- One row per visitor, computed over all of the visitor's sessions in the window,
-- so it is rebuilt whole. Dates are "in window": GA knows of earlier visits we lack.

select
    {{ visitor_key('full_visitor_id') }}              as visitor_key,
    full_visitor_id,
    min(session_date)                                 as first_seen_in_window,
    max(session_date)                                 as last_seen_in_window,
    arg_min(channel_grouping, visit_start_at)         as first_channel_grouping,
    count(*)                                          as sessions_in_window,
    bool_or(transactions > 0)                         as is_purchaser
from {{ ref('slv_sessions') }}
group by full_visitor_id

union all

select {{ unknown_key() }}, 'Unknown', null, null, 'Unknown', 0, false
