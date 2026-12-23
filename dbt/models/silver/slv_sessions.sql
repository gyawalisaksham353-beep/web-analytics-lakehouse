-- One row per GA session per date (GA ends sessions at midnight, so a visit that
-- crosses midnight is two rows). Flat, typed and cleaned; no business metrics.

with source as (

    select * from {{ ref('stg_ga__sessions') }}

),

-- A rerun of a Bronze day replaces it, so duplicates are not expected; keep the
-- latest load of a session anyway, so a duplicate can never reach Silver.
deduplicated as (

    select *
    from source
    qualify row_number() over (
        partition by fullVisitorId, visitId, date
        order by _ingested_at desc
    ) = 1

)

select
    -- keys and time
    md5(concat_ws('|', fullVisitorId, visitId, date))       as session_key,
    date                                                    as session_date,   -- US Pacific day
    fullVisitorId                                           as full_visitor_id,
    visitId                                                 as visit_id,
    visitNumber                                             as visit_number,
    to_timestamp(visitStartTime)                            as visit_start_at,  -- UTC

    -- session totals: GA leaves "nothing happened" as NULL, here it is 0
    coalesce(totals.visits, 0)                              as visits,
    coalesce(totals.hits, 0)                                as hits,
    coalesce(totals.pageviews, 0)                           as pageviews,
    coalesce(totals.timeOnSite, 0)                          as time_on_site_seconds,
    coalesce(totals.bounces, 0)                             as bounces,
    coalesce(totals.newVisits, 0)                           as new_visits,
    coalesce(totals.transactions, 0)                        as transactions,
    {{ micros_to_usd('totals.totalTransactionRevenue') }}   as total_revenue_usd,  -- incl. tax and shipping

    -- acquisition: the channel is GA's own label (decision 20); source and medium
    -- stay as recorded, and '(direct)' is unreliable in this dataset
    channelGrouping                                         as channel_grouping,
    {{ clean_label('trafficSource.source') }}               as traffic_source,
    {{ clean_label('trafficSource.medium') }}               as traffic_medium,
    {{ clean_label('trafficSource.campaign') }}             as campaign,
    {{ clean_label('trafficSource.keyword') }}              as keyword,
    {{ clean_label('trafficSource.referralPath') }}         as referral_path,
    coalesce(trafficSource.isTrueDirect, false)             as is_true_direct,

    -- device
    {{ clean_label('device.deviceCategory') }}              as device_category,
    {{ clean_label('device.browser') }}                     as browser,
    {{ clean_label('device.operatingSystem') }}             as operating_system,
    device.isMobile                                         as is_mobile,

    -- geography (reports use country; city is mostly Unknown, decision 16)
    {{ clean_label('geoNetwork.continent') }}               as continent,
    {{ clean_label('geoNetwork.subContinent') }}            as sub_continent,
    {{ clean_label('geoNetwork.country') }}                 as country,
    {{ clean_label('geoNetwork.region') }}                  as region,
    {{ clean_label('geoNetwork.metro') }}                   as metro,
    {{ clean_label('geoNetwork.city') }}                    as city,

    -- lineage
    date_raw,
    _source_table                                           as source_table,
    _batch_id                                               as batch_id,
    _ingested_at                                            as ingested_at

from deduplicated
