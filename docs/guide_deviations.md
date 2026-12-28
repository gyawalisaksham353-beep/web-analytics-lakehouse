# Where we differ from the project guide

The guide (`GA_Lakehouse_AI_Project_Guide_v3.pdf`) is the spec. This page lists every place where the
project does something different or extra. For each one it gives:

- **Guide:** what the guide asks for
- **We do:** what we do instead
- **Why:** the reason, in plain words
- **Checked:** what we ran to prove it, with the numbers
- **The guide's way is better when:** the situations where we should switch back

Each item names its full entry in `DECISIONS.md`.

There are three kinds of difference:

- **Changed:** we replaced something the guide asks for.
- **Added:** we kept the guide's approach and added something on top.
- **Interpreted:** the guide leaves a choice open, so we made one.

"8 days" means the first profile, 25 Nov – 2 Dec 2016 (31,858 sessions). "4 months" means the full
window, 1 Oct 2016 – 31 Jan 2017 (355,296 sessions). Status as of 2026-12-26.

---

## Changed

### 1. Silo instead of MinIO (decision 9)

- **Guide:** object storage is MinIO.
- **We do:** use Silo, a maintained build of MinIO suggested by the mentor.
- **Why:** MinIO's free edition is archived and gets no security fixes. Silo works the same way (same S3
  interface, same tools), so nothing else in the project had to change.
- **Checked:**
  - The existing storage was reused as it was: 49 objects, the `ingest` user and its policy were all still there.
  - Bronze read back the same counts as before: 3,759 / 3,213 / 3,356 sessions for 25–27 Nov.
  - New loads through Airflow (28–30 Nov) passed their audits. Since then, all 123 days have loaded with 0 mismatches.
- **The guide's way is better when:** Silo stops being maintained, or a company needs a supported product
  with a contract. Then use MinIO's paid edition or another S3 store. The switch is easy because only the
  server image changes.

### 2. Google login from the developer's account, not a service account (decision 7)

- **Guide:** credentials live in Airflow connections or secrets.
- **We do:** mount the developer's own Google login (Application Default Credentials) into Airflow,
  read-only.
- **Why:** there is no service-account key in the sandbox project. The login is never copied into the code
  or the image.
- **Checked:**
  - The dry run for 25 Nov estimated 18.8 MB, under our 200 MB limit.
  - The 4-month backfill loaded 123 days with 0 count mismatches (355,296 sessions).
- **The guide's way is better when:** the pipeline runs anywhere other than one laptop. A personal login
  expires and needs a person to sign in again; this happened twice during the project ("reauthentication
  needed", then a quota-project error). A service account doesn't depend on any one person.

### 3. "Direct" traffic is kept as Direct, not Unknown (decisions 12 and 20)

- **Guide:** map NULL and placeholder text to an "Unknown" member.
- **We do:** `(direct)` / `(none)` becomes **Direct**. Only values that are really missing, `(not set)` and
  `not available in demo dataset`, become Unknown.
- **Why:** `(direct)` is not a missing value. It means "the visitor arrived with no referring site", which is
  real information. Calling it Unknown would hide direct traffic and stop our numbers matching Google's
  own channel report.
- **Checked:**
  - Google's `channelGrouping` reports Direct for 3,854 sessions (12.1% of the 8 days), and our channel
    uses the same label.
  - No rows are dropped: Silver's session count equals Bronze's (355,296 over 4 months).
- **The guide's way is better when:** a report needs "traffic we can attribute to a source" versus
  "traffic we can't". Then Direct and Unknown both belong in "can't attribute", and a report can group them.

---

## Added

### 4. Bronze keeps the original date text next to the converted date (decision 11)

- **Guide:** convert `date` to a real date so Bronze can be split by month.
- **We do:** convert it as the guide says, **and** keep the original text in an extra column, `date_raw`.
- **Why:** Bronze should be a faithful copy of the source. The extra column lets anyone compare Bronze with
  BigQuery value for value.
- **Checked:**
  - Loading 25 Nov twice left 3,759 rows each time (source: 3,759). A rerun replaces the day; it doesn't add to it.
  - `date` matches the US Pacific day of the visit start time: 0 differences in the 8-day profile.
- **The guide's way is better when:** storage or simplicity matters more than comparing with the source.
  At our size the extra column costs almost nothing.

### 5. A staging file between "extract" and "load" (decision 5)

- **Guide:** extract and write are separate tasks, and tasks pass names, not data.
- **We do:** extract saves the day as one file in storage; load reads that file.
- **Why:** if writing to Bronze fails, the retry reads the saved file instead of querying BigQuery again.
  That is faster and costs no query bytes.
- **Checked:**
  - The full backfill ran through this path: 123 days, 0 mismatches.
  - Only one task writes to Bronze at a time: with a rerun and a two-day backfill at once, 3 extracts
    overlapped and the 6 write tasks never did (decision 6).
  - Not tested on its own yet: a failed write followed by a retry that skips BigQuery.
- **The guide's way is better when:** source reads are free and fast. Then one task that reads and writes is
  simpler and leaves no files behind. Our staging files are not cleaned up yet.

### 6. Silver rebuilds one day at a time, using dbt's built-in "microbatch" (decision 22)

- **Guide:** Gold is rebuilt by date. It says nothing about Silver.
- **We do:** rebuild Silver by date too: each run deletes one day and inserts it again. We use dbt's own
  feature for this (microbatch), not custom code.
- **Why:**
  - Fixing or reloading one day takes seconds instead of a full rebuild.
  - One bad day doesn't stop the other days, and dbt can retry only the failed day.
  - It's a standard dbt feature, so there is no home-made code to maintain.
- **Checked:**
  - **Full 4-month rebuild:** 5 minutes (hits 70 s, sessions 39 s, products 190 s). All 30 tests pass.
  - **Totals match Bronze:** 123 days, 355,296 sessions, 4,037 purchases, $530,878.91 revenue,
    1,513,716 hits, 5,277,338 product rows.
  - **Only the chosen day changes:** rebuilding 28 Nov deleted and reinserted exactly that day (4,807
    sessions, 21,782 hits, 72,845 product rows), and DuckLake's change log showed no other day touched.
  - **One day reads one month of Bronze, not all of it:** the date filter reaches the Bronze scan and only
    the November file is read (0.7 s, against 0.6 s for the earlier custom filter).
- **The guide's way is better when:**
  - The data is tiny: a full rebuild of 8 days took seconds, and per-day logic wasn't needed.
  - Days are scattered (say 25 Nov and 30 Dec): microbatch handles one continuous range per run, so our
    earlier custom filter, which took any list of days, would be simpler.
- **Risk and fix:** if no dates are given, microbatch picks days from today's date. The guide forbids letting
  the clock decide what gets built. So every run passes explicit dates, and a guard that stops dbt when dates
  are missing is planned.

---

## Interpreted (the guide leaves it open)

### 7. The channel comes from Google's `channelGrouping` (decision 20)

- **Guide:** the channel dimension contains grouping, source, medium and campaign, but doesn't say which
  one is "the channel".
- **We do:** use `channelGrouping`, Google's own label. Source and medium are kept, marked as unreliable.
- **Why:** the two fields contradict each other, and Google's label matches Google's reports.
- **Checked (8 days):**
  - Raw `source` says "direct" for 16,198 sessions (50.8%).
  - `channelGrouping` calls only 3,854 of those Direct. The other 12,344 are Organic Search, Referral or
    Paid Search.
  - The likely cause is that Google masked the raw source in the public sample (we can't prove it).
- **The guide's way is better when:** working with a real, unmasked GA property. There, source and medium
  are trustworthy and more detailed than the grouping.

### 8. What counts as one purchase (Silver profiling)

- **Guide:** asks us to decide the source of "transaction" (an open point).
- **We do:** count a hit with an order ID **and** revenue.
- **Why:** Google records each purchase twice, a fraction of a second apart, and only the first copy has
  revenue.
- **Checked (8 days):**
  - Hits with an order ID: 682. Of these, 332 are real purchases and 350 are copies without revenue.
  - 332 purchases matches GA's own session total, `totals.transactions`.
  - Distinct order IDs: only 327, because 5 sessions reused one ID for two real purchases (for example
    $300.50 + $250.50 in one session).
  - Those 5 sessions also explain an $18 gap: hit revenue is $47,199.50, against the official session
    revenue of $47,181.50.
  - A colleague's independent 3-day numbers matched ours exactly.
  - **4 months:** the same rule holds. The tests that compare purchases per session with GA's totals pass
    (4,037 purchases).
- **The guide's way is better when:** the tracking has no duplicate hits. Then counting distinct order IDs
  is simpler and works the same.

### 9. Weak columns are kept, and reports use country (decision 16)

- **Guide:** silent.
- **We do:** keep city, campaign and keyword even though they are mostly empty. Reports use **country** for
  location.
- **Why:** dropping columns loses information for good. Keeping them, clearly marked, costs little.
- **Checked (8 days):**
  - City: 51.9% "not available in demo dataset", plus 4.0% "(not set)".
  - Campaign: 99.0% "(not set)".
  - Keyword: 99.7% empty.
- **Dropping them is better when:** the AI analyst or Power BI users keep using them. A question "by
  campaign" would return 99% Unknown, which looks like an answer but says nothing. If that happens, leave
  these columns out of Gold and keep them only in Silver.

### 10. Countries with many visits but no buyers are reported, not removed (decision 17)

- **Guide:** silent.
- **We do:** keep all traffic, including these countries.
- **Why:** we can't tell from the data whether this is bots or real browsing. Removing it would make our
  totals differ from Google's. Its low conversion is a finding worth reporting.
- **Checked (8 days):**
  - Vietnam 2,962 sessions, Thailand 1,954, India 1,675: 0 buying sessions in each.
  - By contrast, the United States has 308 of the 327 buying sessions.
- **Removing it is better when:** we can prove it is bot traffic. Even then, flag it ("suspected bot") and
  let reports filter it, rather than delete it.

---

## Gold (built 2026-12-27)

Measured on 4 months (2016-10-01 to 2017-01-31). The full model is in
`docs/03_DATA_MODEL_AND_DICTIONARY.md`.

### 11. Changed: a product's category is its most frequent real shop section, not its latest

- **Guide:** `dim_product` takes the product's latest category.
- **We do:** take the first folder after `Home/`, keep it only if it is a real category (a small seed list,
  which also merges near-duplicates such as Backpacks into Bags), and give each product its most frequent
  value. The category as recorded stays on every product event row as `list_category`.
- **Why:** GA records the shop section the product was **shown in**, not what it is. 958 of the 1,210 products
  with real actions (not just impressions) show more than one section on those rows; one T-shirt appears under 7. Some values are not categories at all:
  page template text (`${escCatTitle}`, 21,711 rows) and brand sections ("Shop by Brand", "YouTube").
  "Latest" would pick one of these at random.
- **Checked:** 8 categories plus Unknown. The 427 Unknown products carry $1,144.97 of revenue (0.2%) and are
  almost all seen only in list impressions. Apparel $198,804.80, Office $94,449.74, Drinkware $84,065.24.
- **The guide's way is better when:** the shop sends a real product category (for example from a product
  catalogue) instead of the page section.

### 12. Changed: no brand column in `dim_product`

- **Guide:** `dim_product` has latest name, category and brand.
- **We do:** leave brand out.
- **Why:** `productBrand` is Unknown on effectively every row, so the column would only hold "Unknown".
- **Checked:** brand Unknown share 1.000 over 5,277,338 product rows.
- **The guide's way is better when:** the source fills the brand.

### 13. Added: four funnel flags on every session

- **Guide:** a daily funnel mart; no session-level flags.
- **We do:** `fct_sessions` has `reached_product_view`, `reached_cart`, `reached_checkout`,
  `reached_purchase`, and the funnel mart sums them.
- **Why:** the funnel question and cart abandonment become simple counts, and the mart, the Ossie model and
  the AI analyst use one definition. Steps are independent because shoppers skip steps.
- **Checked:** 41,248 / 15,997 / 7,574 / 3,883 sessions. 1,212 added to cart without a product view, 499 bought
  without an add to cart, 3 bought without checkout. The mart reconciles with the fact per day.
- **The guide's way is better when:** storage per session matters more than query simplicity.

### 14. Added: impressions and duplicate purchase rows are left out of product events, and impressions are counted per day

- **Guide:** exclude impressions from funnel and revenue measures.
- **We do:** leave impressions **and** the duplicate copy of each purchase out of `fct_product_events`, and add
  a daily impression count per product to `agg_product_daily`.
- **Why:** GA records each purchase on two hits; the copy repeats the products with 0 units and no revenue.
  Kept, it would double every count of purchase rows. The impression count keeps "shown often, rarely
  clicked" answerable without a 4.9 million row table.
- **Checked:** 4,876,639 impressions and 12,237 duplicate rows (all 0 units, no revenue) left out; 388,462 rows
  remain; 11,935 purchase rows, as in Silver. Add-to-cart quantities include typed-in nonsense (up to
  8,965,435,435), so add to cart is counted in rows.
- **The guide's way is better when:** never for the duplicates; impressions could get their own fact table
  if someone needs them per session.

### 15. Interpreted: `dim_date` is keyed by the date itself

- **Guide:** deterministic surrogate keys for every dimension.
- **We do:** md5 keys for every dimension except `dim_date`, which uses the date.
- **Why:** a date is already stable and readable, and Power BI's "mark as date table" needs a date column.
- **Checked:** 123 contiguous days; every fact date has a `dim_date` row (relationships tests pass).
- **The guide's way is better when:** a warehouse needs a key for "unknown date"; we have none.

### 16. Added: a control table decides which days to rebuild (decision 19)

- **Guide:** `transform` builds every Bronze date not yet built (one of its two options).
- **We do:** exactly that, with a control table: one row per day with the Bronze load time and a hash of the
  dbt files. A day is rebuilt when it is new, reloaded, built with older dbt files, or failed. A day whose
  Silver tests fail keeps its last good rows. Gold is rebuilt for the days Silver published.
- **Checked:** see the control table proofs in the README and decision 19.
- **The guide's way is better when:** the second option (pause during backfill, run once) is enough.

