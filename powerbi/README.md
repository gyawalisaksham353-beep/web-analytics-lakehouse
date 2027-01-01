# Power BI project

`GaAnalytics.SemanticModel/` is **generated** from `semantic/ga_analytics.ossie.yaml` by
`make powerbi`. Do not edit tables, columns, joins or measures in Power BI Desktop: change the
Ossie file and rebuild, otherwise CI (`test_committed_model_is_current`) fails.
`GaAnalytics.Report/` holds the report pages. It was first written as files on 2026-12-31 (colours, logo and
table style from the author's earlier Report2) and now belongs to Power BI Desktop: change pages there.

| Page | Business question |
|---|---|
| Executive Overview | How did this month compare with the previous one? |
| Acquisition | Which channels and campaigns bring sessions, purchases and revenue? |
| Funnel | Where do users drop out between product view, cart, checkout and purchase? |
| Products | Which products and categories sell, and which are viewed but not bought? |
| Audience | How do device and country affect bounce rate and conversion? |

Open on Windows:

1. Open `GaAnalytics.pbip` in Power BI Desktop (Developer mode / Power BI Project files on).
2. Data comes from PostgreSQL `serving` (schema `gold`), filled by the `publish` DAG.
   The parameters `PG_Server` (default `localhost:5432`) and `PG_Database` (`serving`) are in
   Transform data > Edit parameters. Sign in with *Database* credentials: user `serving`, the
   password `SERVING_DB_PASSWORD` from your `.env`. Power BI keeps credentials on your machine,
   never in these files.
3. Refresh. Measures are in the `_Measures` table, folder Metrics.
