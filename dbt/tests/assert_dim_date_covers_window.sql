-- dim_date must hold every day of the window, once, with no gaps. Returns a row if not.
select count(*) as days, count(distinct date) as distinct_days, min(date) as first_day, max(date) as last_day
from {{ ref('dim_date') }}
having count(*) <> count(distinct date)
    or min(date) <> cast('{{ var("window_start", "2016-10-01") }}' as date)
    or max(date) <> cast('{{ var("window_end", "2017-01-31") }}' as date)
    or count(*) <> datediff('day', min(date), max(date)) + 1
