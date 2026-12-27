-- One row per product per hit, unnested one level from the hit. Most rows are
-- impressions (a product shown in a list, not viewed): keep them, flagged.

with products as (

    select
        s.session_key,
        s.date                          as session_date,
        h.hitNumber                     as hit_number,
        p.position                      as product_position,   -- 1-based place in the hit's list
        h.product[p.position]           as p
    from {{ ref('stg_ga__sessions') }} as s,
        unnest(s.hits) as u(h),
        unnest(range(1, len(h.product) + 1)) as p(position)

),

keyed as (

    select
        {{ hit_key('session_key', 'hit_number') }} as hit_key,
        *
    from products

)

select
    -- keys
    md5(concat_ws('|', k.hit_key, k.product_position))     as product_key,
    k.hit_key,
    k.session_key,
    k.session_date,
    k.hit_number,
    k.product_position,

    -- product
    k.p.productSKU                                          as product_sku,
    {{ clean_label('k.p.v2ProductName') }}                  as product_name,
    {{ clean_label('k.p.v2ProductCategory') }}              as product_category,
    {{ clean_label('k.p.productVariant') }}                 as product_variant,
    {{ clean_label('k.p.productBrand') }}                   as product_brand,

    -- how the product appeared. isImpression is TRUE or NULL in the source, never FALSE.
    coalesce(k.p.isImpression, false)                       as is_impression,
    coalesce(k.p.isClick, false)                            as is_click,
    k.p.productListName                                     as product_list_name,
    k.p.productListPosition                                 as product_list_position,

    -- the hit's e-commerce step, and whether this row is a real purchase: a product on
    -- the purchase hit that carries the money (slv_hits.is_transaction). The duplicate
    -- purchase hit lists the same products without quantity or revenue.
    h.ecommerce_action_type,
    h.ecommerce_action,
    h.is_transaction                                        as is_purchase,

    -- amounts (USD); quantity and revenue are present on purchase rows only
    {{ micros_to_usd('k.p.productPrice') }}                 as product_price_usd,
    coalesce(k.p.productQuantity, 0)                        as product_quantity,
    {{ micros_to_usd('k.p.productRevenue') }}               as product_revenue_usd

from keyed as k
inner join {{ ref('slv_hits') }} as h
    on h.hit_key = k.hit_key
