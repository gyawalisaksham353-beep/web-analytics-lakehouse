# Vendored Apache Ossie validator

Copied unchanged from [apache/ossie](https://github.com/apache/ossie) at commit
`0d83b6dcdb5e958756524e91cdc99176821d365f` (2026-12-07; schema `version: "0.3.0.dev0"`), the ref
the pinned converter (`apache/ossie-converters@20af762`) validates against. Apache License 2.0
(`LICENSE`, `NOTICE`).

The repository layout is kept so the script finds its schema and loader:

| File | From |
|---|---|
| `validation/validate.py` | `validation/validate.py` |
| `core-spec/ossie-schema.json` | `core-spec/ossie-schema.json` |
| `python/src/ossie/_loading.py` | `python/src/ossie/_loading.py` |

Run: `python semantic/vendor/ossie/validation/validate.py semantic/ga_analytics.ossie.yaml`
(needs `pyyaml`, `jsonschema`, `sqlglot`). To update, copy the same three files from a newer
commit together with the converter pin, and re-run `make semantic-check`.
