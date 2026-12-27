-- One row per hit (page view, event ...) within a session, unnested one level
-- from the session. Products inside a hit are the next level (slv_hit_products).

with hits as (

    select
        s.session_key,
        s.date      as session_date,
        s._batch_id as batch_id,
        h
    from {{ ref('stg_ga__sessions') }} as s,
        unnest(s.hits) as u(h)

)

select
    -- keys
    {{ hit_key('session_key', 'h.hitNumber') }}               as hit_key,
    session_key,
    session_date,
    h.hitNumber                                              as hit_number,

    -- what and when
    h.type                                                   as hit_type,
    h.time                                                   as hit_time_ms,   -- since session start
    h.hour                                                   as hit_hour,      -- US Pacific
    h.minute                                                 as hit_minute,
    coalesce(h.isInteraction, false)                         as is_interaction,
    coalesce(h.isEntrance, false)                            as is_entrance,
    coalesce(h.isExit, false)                                as is_exit,

    -- page
    {{ clean_label('h.page.pagePath') }}                     as page_path,
    {{ clean_label('h.page.pagePathLevel1') }}               as page_path_level_1,
    {{ clean_label('h.page.pageTitle') }}                    as page_title,
    {{ clean_label('h.page.hostname') }}                     as hostname,

    -- event (event hits only)
    h.eventInfo.eventCategory                                as event_category,
    h.eventInfo.eventAction                                  as event_action,
    h.eventInfo.eventLabel                                   as event_label,

    -- e-commerce step; the code is text in the source
    h.eCommerceAction.action_type                            as ecommerce_action_type,
    case h.eCommerceAction.action_type
        when '1' then 'Product list click'
        when '2' then 'Product detail view'
        when '3' then 'Add to cart'
        when '4' then 'Remove from cart'
        when '5' then 'Checkout'
        when '6' then 'Purchase'
        when '7' then 'Refund'
        when '8' then 'Checkout option'
        else 'Unknown'
    end                                                      as ecommerce_action,
    h.eCommerceAction.step                                   as ecommerce_step,

    -- transaction. Each purchase is tracked twice (same page, <= 1 ms apart); only
    -- the first copy carries the money. A transaction is the hit with an ID AND
    -- revenue. The ID alone is not unique: 5 sessions reuse one ID for two purchases.
    h.transaction.transactionId                              as transaction_id,
    (h.transaction.transactionId is not null
        and h.transaction.transactionRevenue is not null)    as is_transaction,
    {{ micros_to_usd('h.transaction.transactionRevenue') }}  as transaction_revenue_usd,
    {{ micros_to_usd('h.transaction.transactionTax') }}      as transaction_tax_usd,
    {{ micros_to_usd('h.transaction.transactionShipping') }} as transaction_shipping_usd,
    h.transaction.transactionCoupon                          as transaction_coupon,

    len(h.product)                                           as product_count,
    batch_id

from hits
