-- One row per calendar day of the window, generated so days without visits appear.
-- Keyed by the date itself: stable, readable, and what Power BI's date table needs.

with days as (
    select cast(d as date) as date
    from range(
        cast('{{ var("window_start", "2016-10-01") }}' as date),
        cast('{{ var("window_end", "2017-01-31") }}' as date) + interval 1 day,
        interval 1 day
    ) as t(d)
)

select
    date,
    dayname(date)                         as day_of_week,
    isodow(date)                          as day_of_week_number,
    weekofyear(date)                      as iso_week,
    cast(date_trunc('month', date) as date) as month_start,
    strftime(date, '%B %Y')               as month_name,
    quarter(date)                         as quarter,
    year(date)                            as year,
    isodow(date) in (6, 7)                as is_weekend
from days
