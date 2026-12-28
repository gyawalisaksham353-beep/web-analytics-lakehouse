# Gold data model and dictionary

**Status: built (2026-12-27).** Approved and built as described; row counts below were checked on the built tables.

Gold is the only layer Power BI and the AI analyst read, always through the Ossie model.
It is a star schema: **facts** hold what happened (numbers you add up), **dimensions**
describe it (the "by …" in a question). Every number below was measured on Silver, 4 months
(2016-10-01 to 2017-01-31).

## 1. Business questions and where each is answered

| # | Question | Fact | Dimensions |
|---|---|---|---|
| Q1 | Which channels and campaigns bring sessions, purchases and revenue? | `fct_sessions` | `dim_channel` |
| Q2 | Where do users drop out between product view, cart, checkout and purchase? | `fct_sessions` (funnel flags) | `dim_channel`, `dim_device` |
| Q3 | How do device and country affect bounce rate and conversion? | `fct_sessions` | `dim_device`, `dim_geography` |
| Q4 | Which products sell, and which are viewed but not bought? | `fct_product_events` | `dim_product`, `dim_ecommerce_action` |
| Q5 | How did this month compare with last month? | any fact | `dim_date` |

The three marts (section 6) are daily summaries of the same facts, for fast dashboards.

## 2. Conventions

- **Names.** `dim_`, `fct_`, `agg_`; snake_case.
- **Surrogate keys** end in `_key`: `md5` of the business-key columns joined with `|`, made by
  one dbt macro per key, like the existing `session_key` macro. The same input always gives
  the same key, so a fact computes its keys from its own columns and never needs to read a
  dimension. This lets facts be rebuilt one day at a time while dimensions are rebuilt whole.
- **Business keys** keep their source name: `full_visitor_id`, `product_sku`, `transaction_id`.
  A dimension stores both its surrogate key and its business key.
- **A key has one name everywhere**: `fct_sessions.device_key` joins `dim_device.device_key`.
- **Dates are the exception**: the key is the date itself (`session_date` joins `dim_date.date`).
  A date is already a stable, readable key, and Power BI's "mark as date table" needs a real
  date column.
- **Unknown member.** Silver already turns NULLs and placeholders into the text `Unknown`.
  Every dimension except `dim_date` and `dim_ecommerce_action` also has one row whose key is
  `md5('Unknown')`, for facts whose lookup has no
  value at all (for example the 33 sessions without an entrance hit have no landing page). A
  fact key is never NULL.
- **No rates, averages or distinct counts are stored.** Conversion rate, bounce rate, users,
  average order value and cart abandonment are defined once, in
  `semantic/ga_analytics.ossie.yaml`. Facts and marts store only counts and sums that can be
  added across days and groups.
- **Days.** `session_date` is the GA property's day (US Pacific). A visit crossing midnight is
  two sessions, one per date, as in Silver.
- **Money** is USD, converted from micros once, in Silver: `decimal(18,6)` (sums in marts are
  `decimal(38,6)`). Reports round to cents.

## 3. Star diagram and bus matrix

```
                       dim_date
                          │
     dim_channel ──┐      │      ┌── dim_device
                   ├─ fct_sessions ─┤
     dim_visitor ──┤  fct_transactions ├── dim_geography
                   │  fct_hits        │
                   └─ fct_product_events ── dim_product
                          │        │
                      dim_page  dim_ecommerce_action
```

| Dimension | fct_sessions | fct_hits | fct_product_events | fct_transactions |
|---|---|---|---|---|
| dim_date | yes | yes | yes | yes |
| dim_visitor | yes | yes | yes | yes |
| dim_channel | yes | yes | yes | yes |
| dim_device | yes | yes | yes | yes |
| dim_geography | yes | yes | yes | yes |
| dim_page | landing page | page | page | – |
| dim_product | – | – | yes | – |
| dim_ecommerce_action | – | yes | yes | – |

Each fact has at most one link to each dimension, so Power BI needs no inactive relationships.

## 4. Dimensions

Built from distinct Silver values, plus the surrogate key and the Unknown row. Rebuilt in
full on every run (the largest is 291 thousand rows). SCD type 1: a changed attribute
overwrites the old value; no history is kept.

Why not SCD type 2: product names are the only attribute that changes on a date (78 clean renames in
our window, 160 over the full sample year, mostly label fixes such as adding "Men's"). Sales per product
are counted by SKU, so totals do not change, and renamed products showed no measurable change in sales
against never-renamed products over the same dates. Channel, device and geography keys are built from
their attributes, so a change there is already a new row.

### 4.1 dim_date — one row per calendar day (123)

Generated from the window settings, not read from data, so a day with no visits still appears.

| Column | Type | Description |
|---|---|---|
| date | date | key and business key |
| day_of_week | varchar | Monday … Sunday |
| day_of_week_number | integer | 1 = Monday, for sorting |
| iso_week | integer | ISO week number |
| month_start | date | first day of the month; month-over-month compares these |
| month_name | varchar | e.g. November 2016 |
| quarter | integer | 1–4 |
| year | integer | |
| is_weekend | boolean | Saturday or Sunday |

### 4.2 dim_channel — one row per traffic combination (574 + Unknown)

| Column | Type | From `slv_sessions` ← Bronze | Notes |
|---|---|---|---|
| channel_key | varchar | | md5 of the 5 columns below |
| channel_grouping | varchar | `channel_grouping` ← `channelGrouping` | GA's label; the main slice for Q1 |
| source | varchar | `traffic_source` ← `trafficSource.source` | 171 values, e.g. google, (direct) |
| medium | varchar | `traffic_medium` ← `trafficSource.medium` | (none) on most rows |
| campaign | varchar | `campaign` ← `trafficSource.campaign` | 4 values, 98% Unknown |
| keyword | varchar | `keyword` ← `trafficSource.keyword` | mostly Unknown |
| ad_content | varchar | `ad_content` ← `trafficSource.adContent` | 17 values, 99% Unknown |
| is_paid | boolean | derived | true for Paid Search and Display |

`is_paid` uses the grouping because medium is `(none)` even for 9,112 of 10,553 Paid Search
sessions.

### 4.3 dim_device — one row per device combination (121 + Unknown)

| Column | Type | From `slv_sessions` ← Bronze | Notes |
|---|---|---|---|
| device_key | varchar | | md5 of category, browser, OS |
| device_category | varchar | ← `device.deviceCategory` | desktop, mobile, tablet; the slice for Q3 |
| browser | varchar | ← `device.browser` | 37 values |
| operating_system | varchar | ← `device.operatingSystem` | 17 values |
| is_mobile | boolean | ← `device.isMobile` | GA's flag: true for phones **and** tablets; disagrees with the category on 104 sessions |

### 4.4 dim_geography — one row per location (974 + Unknown)

| Column | Type | From `slv_sessions` ← Bronze | Notes |
|---|---|---|---|
| geography_key | varchar | | md5 of the 6 columns |
| continent | varchar | ← `geoNetwork.continent` | |
| sub_continent | varchar | ← `geoNetwork.subContinent` | |
| country | varchar | ← `geoNetwork.country` | 210 values, 514 sessions Unknown; the level reports use |
| region | varchar | ← `geoNetwork.region` | 58% Unknown |
| metro | varchar | ← `geoNetwork.metro` | 81% Unknown |
| city | varchar | ← `geoNetwork.city` | 59% Unknown; do not report by city |

### 4.5 dim_visitor — one row per visitor (290,949 + Unknown)

Computed over each visitor's sessions in the window, so rebuilt in full each run.

| Column | Type | Derived from `slv_sessions` | Notes |
|---|---|---|---|
| visitor_key | varchar | | md5 of full_visitor_id |
| full_visitor_id | varchar | ← `fullVisitorId` | business key, text |
| first_seen_in_window | date | min(session_date) | 9,058 visitors had visited before October 2016, so this is not their first visit ever |
| last_seen_in_window | date | max(session_date) | |
| first_channel_grouping | varchar | channel of the earliest session in the window | ties broken by visit start time |
| sessions_in_window | integer | count of sessions | 257,803 visitors came once; the most is 131 |
| is_purchaser | boolean | any session with a transaction | 3,471 visitors |

"New vs returning" comes from GA's own `is_new_visit` on the session, not from this table,
because GA knows about visits before our window.

### 4.6 dim_page — one row per page (1,209 + Unknown)

| Column | Type | From `slv_hits` ← Bronze | Notes |
|---|---|---|---|
| page_key | varchar | | md5 of hostname and page_path |
| hostname | varchar | ← `hits.page.hostname` | 2 hosts: shop. (1.33 M hits) and www. (186 k) |
| page_path | varchar | ← `hits.page.pagePath`, text after `?` removed | 1,216 paths become 1,209 |
| page_title | varchar | most recent title seen for the page | 319 pages have several titles |
| page_path_level_1 | varchar | ← `hits.page.pagePathLevel1` | first folder, e.g. /home/ |

### 4.7 dim_product — one row per SKU (1,549 + Unknown)

All SKUs, including the 339 seen only in impressions, because `agg_product_daily` counts
impressions.

| Column | Type | From `slv_hit_products` ← Bronze | Notes |
|---|---|---|---|
| product_key | varchar | | md5 of product_sku |
| product_sku | varchar | ← `hits.product.productSKU` | business key; never NULL |
| product_name | varchar | name on the SKU's most recent row | 97 SKUs were renamed during the window, e.g. "Heavyweight …" became "Men's Heavyweight …" |
| product_category | varchar | rule in 8.1 | 8 values + Unknown |

The guide's brand attribute is left out: `productBrand` is Unknown on effectively every row.

### 4.8 dim_ecommerce_action — 9 fixed rows

A dbt seed (a small CSV in the repo) from GA's documented action codes.

| Column | Type | Notes |
|---|---|---|
| ecommerce_action_key | varchar | md5 of action_code |
| action_code | varchar | 0–8, as in `slv_hits.ecommerce_action_type` |
| action_name | varchar | Unknown, Product list click, Product detail view, Add to cart, Remove from cart, Checkout, Purchase, Refund, Checkout option |
| funnel_step | integer | 1 view (code 2), 2 cart (3), 3 checkout (5), 4 purchase (6); NULL otherwise |

Codes 7 and 8 never occur in our data but are kept, so the list is complete.

## 5. Facts

Incremental by `session_date` with dbt microbatch (one day at a time, like Silver), always run
with explicit days, and support a full rebuild. Every fact carries `session_date`.

### 5.1 fct_sessions — one row per session (355,296)

| Column | Type | From `slv_sessions` unless noted | Notes |
|---|---|---|---|
| session_key | varchar | `session_key` | primary key |
| session_date | date | `session_date` | joins dim_date |
| visitor_key, channel_key, device_key, geography_key | varchar | key macros | |
| landing_page_key | varchar | page of the entrance hit in `slv_hits` | Unknown for 33 sessions with no entrance hit |
| visits | integer | `visits` | 1 on every row today; Sessions = count where visits = 1 |
| hits | integer | `hits` | |
| pageviews | integer | `pageviews` | |
| time_on_site_seconds | integer | `time_on_site_seconds` | |
| is_bounce | boolean | `bounces = 1` | 176,953 sessions; none of them bought |
| is_new_visit | boolean | `new_visits = 1` | GA's flag |
| transactions | integer | `transactions` ← `totals.transactions` | |
| revenue_usd | decimal | `total_revenue_usd` ← `totals.totalTransactionRevenue` | **the official revenue** (8.3) |
| reached_product_view | boolean | any hit with action code 2 | 41,248 sessions |
| reached_cart | boolean | any hit with action code 3 | 15,997 |
| reached_checkout | boolean | any hit with action code 5 | 7,574 |
| reached_purchase | boolean | any hit with `is_transaction` | 3,883 |

The four flags are independent, not a strict sequence: 1,212 sessions added to cart without a
detail view (from a list page), 499 bought without an add to cart, 3 without checkout. Funnel
reports count each step on its own. Cart abandonment uses `reached_cart` and
`reached_purchase` in the same session, as the guide defines it.

### 5.2 fct_hits — one row per hit (1,513,716)

| Column | Type | From `slv_hits` | Notes |
|---|---|---|---|
| hit_key | varchar | `hit_key` | primary key |
| session_key | varchar | `session_key` | the visit it belongs to |
| session_date | date | `session_date` | |
| visitor_key, channel_key, device_key, geography_key | varchar | from the session | |
| page_key | varchar | from hostname + page_path | every hit has a page, events too |
| ecommerce_action_key | varchar | from `ecommerce_action_type` | |
| hit_number | integer | `hit_number` | order inside the visit |
| hit_time_ms | integer | `hit_time_ms` | ms since the visit started |
| hit_type | varchar | `hit_type` | PAGE (1.28 M) or EVENT (230 k) |
| is_pageview | boolean | `hit_type = 'PAGE'` | |
| is_entrance, is_exit, is_interaction | boolean | same names | |

### 5.3 fct_product_events — one row per product in one action (388,462)

Two kinds of Silver rows are left out:

- **Impressions** (4,876,639 rows, 92%): being shown in a list is not a view or a sale (guide
  rule). Their daily count per product is kept in `agg_product_daily`.
- **The duplicate purchase copy** (12,237 rows): GA tracks each purchase on two hits; the
  second copy repeats the products with 0 units and no revenue. Keeping them would double
  every "purchase" count made from the action code (24,172 instead of 11,935).

So every remaining Purchase row is a real purchase, and counting by action is safe.

| Column | Type | From `slv_hit_products` | Notes |
|---|---|---|---|
| product_event_key | varchar | `product_key` in Silver | primary key |
| hit_key, session_key | varchar | same names | |
| session_date | date | `session_date` | |
| visitor_key, channel_key, device_key, geography_key | varchar | from the session | |
| product_key | varchar | from `product_sku` | |
| ecommerce_action_key | varchar | from the action code | |
| page_key | varchar | from the hit | |
| list_category | varchar | `product_category` as seen on this row | the shop section it appeared in (8.1) |
| quantity | integer | `product_quantity` | units in this action; see the warning below |
| price_usd | decimal | `product_price_usd` | |
| revenue_usd | decimal | `product_revenue_usd` | on purchase rows only |

**Quantity warning.** Add-to-cart quantities include typed-in nonsense: 16 rows above 1,000
units, up to 8,965,435,435. Purchase quantities are sane (largest 850). So reports count add
to cart as **events** (rows), not units; units are used for purchases only. A dbt test warns
when a purchase row has more than 1,000 units.

### 5.4 fct_transactions — one row per paid purchase (4,037)

| Column | Type | From `slv_hits` where `is_transaction` | Notes |
|---|---|---|---|
| transaction_key | varchar | `hit_key` | primary key: session + hit |
| transaction_id | varchar | `transaction_id` | the order ID: a label, **not unique** |
| session_key | varchar | | |
| session_date | date | | |
| visitor_key, channel_key, device_key, geography_key | varchar | from the session | |
| revenue_usd | decimal | `transaction_revenue_usd` | order revenue (8.3) |
| tax_usd | decimal | `transaction_tax_usd` | |
| shipping_usd | decimal | `transaction_shipping_usd` | |
| coupon | varchar | `transaction_coupon` | |
| product_count | integer | `product_count` | |

The order ID is not the key: 107 order IDs are reused for 261 separate purchases inside one
session (different hits, often different amounts). GA's `totals.transactions` counts each of
them, so `count(distinct transaction_id)` gives 3,883 and undercounts by 154. Count rows.

Why they are separate purchases and not duplicates (checked in BigQuery, 2026-12-28): before each
of the 154 later copies, the visitor went through checkout again (your info, payment, review
order: 153 of 154 all three, 1 without the review page), and 141 changed the cart first. No copy
followed a plain page reload. All copies of one order ID share the visit and the date, and the
date inside the ID (`ORD20161003…`) always matches the visit date. Even the 10 orders whose copies
have the same basket and amount went through the full checkout each time (for example a $100 gift
card bought 6 times in 16 minutes). Most likely the store reused one order number per visit. Each
paid copy also has its own empty twin (0 units, no revenue), like a normal order.

## 6. Aggregate marts

Daily summaries for dashboards. Incremental by date. Only additive values.

| Mart | Grain | Columns |
|---|---|---|
| agg_daily_channel | session_date, channel_key, device_key | sessions, bounces, new_visits, pageviews, transactions, revenue_usd |
| agg_funnel_daily | session_date, channel_key, device_key | sessions, sessions_viewed, sessions_carted, sessions_checkout, sessions_purchased, sessions_carted_and_purchased |
| agg_product_daily | session_date, product_key | impressions, list_clicks, detail_views, add_to_cart_events, remove_from_cart_events, purchase_units, product_revenue_usd |

No distinct users anywhere: summing daily users would count a returning visitor twice.

## 7. Tests (what "correct" means)

- Every primary key `unique` and `not_null`; every fact key has a `relationships` test to its
  dimension.
- Every dimension has exactly one Unknown row, except `dim_date` (every fact has a date) and
  `dim_ecommerce_action` (code 0 is already GA's Unknown action); `dim_date` has 123 contiguous days.
- Per date, Gold matches Silver: sessions, transactions and revenue in `fct_sessions`; hits in
  `fct_hits`; paid hits in `fct_transactions`; non-impression, non-duplicate rows in
  `fct_product_events`.
- Per date, each mart matches its fact.
- Every action code in the facts is one of the 9 in `dim_ecommerce_action`.
- Warning test: purchase quantity above 1,000.
- After the build, 4-month totals must equal Silver's: 355,296 sessions, 4,037 transactions,
  $530,878.91 revenue.

## 8. Choices that differ from the guide or need a decision

### 8.1 Product category (changed from the guide)

The guide says to take a product's latest category. In this data the category is **the shop
section the product was shown in**, not what the product is: SKU `GGOEGAAX0104` appears under
7 sections. "Latest" would pick one at random. Some values are not categories at all: page
template text (`${escCatTitle}`, 21,711 rows; `${productitem…}`), brand sections
(`Shop by Brand`, `Waze`, `Google`, `Android`, `YouTube`) and Unknown.

Rule:
1. Take the first folder after `Home/` (`Home/Apparel/Men's/` → `Apparel`).
2. Drop template text, brand sections, empty values and Unknown.
3. Keep only values listed in the seed `product_category_map`, which also merges
   near-duplicates: Wearables and Headgear → Apparel; Backpacks and More Bags → Bags;
   Bottles, Tumblers and Mugs → Drinkware.
4. Each SKU gets its most frequent remaining value, counted over all its rows.

Result (measured on the built `dim_product`): 8 categories plus Unknown.

| Category | SKUs | Revenue |
|---|---|---|
| Apparel | 920 | $198,804.80 |
| Office | 47 | $94,449.74 |
| Drinkware | 50 | $84,065.24 |
| Bags | 25 | $54,207.84 |
| Electronics | 28 | $45,468.97 |
| Accessories | 35 | $38,903.63 |
| Lifestyle | 13 | $10,460.71 |
| Gift Cards | 4 | $4,146.00 |
| Unknown | 427 | $1,144.97 (0.2%) |

The Unknown SKUs are almost all seen only in impressions (652 non-impression rows in total).

The section as seen stays on every fact row as `list_category`, so "which shop section sells"
is still answerable.

### 8.2 Impressions and duplicate purchase rows (guide rule kept, plus two details)

Impressions are excluded from `fct_product_events`, as the guide says; a daily count per
product is added to `agg_product_daily` so "shown often but rarely clicked" stays answerable.
The duplicate purchase copies are also excluded (5.3), so the action code can be counted
safely.

### 8.3 Two revenues

Session revenue (`totals.totalTransactionRevenue`) totals $530,878.91; the sum of
transaction revenue is $531,651.91, $773 higher. The whole gap sits in the 107 sessions that
reuse an order ID; every other session matches to the cent. The data does not show why GA's
session total is lower there. The official Revenue metric uses `fct_sessions.revenue_usd`, as
the guide defines it. `fct_transactions.revenue_usd` is order revenue for order-level
analysis. The two are never mixed in one metric, and Ossie documents the gap.

### 8.4 Funnel flags (added)

The guide lists the funnel mart but no session-level flags. The four `reached_` flags on
`fct_sessions` make Q2 and cart abandonment a simple sum and keep the funnel mart, Ossie and
the AI analyst on one definition.

### 8.5 Smaller changes

- `dim_date` is keyed by the date, not an md5 key (section 2).
- `dim_product` has no brand (always Unknown) and includes impression-only SKUs.
- `dim_visitor` dates are named "in window" because 9,058 visitors visited before it.

## 9. Build notes

- Dimensions: `table`, full rebuild each run. Facts and marts: microbatch by `session_date`,
  like Silver, always with explicit `--event-time-start/--event-time-end`.
- Key macros in `dbt/macros/`, one per key, shared by facts and dimensions.
- The transform DAG builds Gold after Silver for the days Silver published; the control table's
  model version covers Silver, Gold and the seeds.
- Order of work: seeds and dimensions; `fct_sessions` (answers Q1, Q3, Q5); `fct_transactions`;
  `fct_product_events` (Q4); `fct_hits`; the three marts; then the Gold tests.
