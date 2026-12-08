# Field study: how big each variant's documents are (2020 project catalog)

Reproduce: `uv run python reports/catalogs/scripts/data_quality.py`. Tokens are estimated as
characters / 4 (a rough rule for English; Voyage's count will differ). The Voyage free
allowance is 200M text tokens per account, so size is a quality question here, not a cost one.

| Variant | Fields | Mean chars | Median | p99 | Max | Est. tokens (all 10,001) | Distinct docs | Docs over 8,000 chars |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v01_title | title | 67 | 58 | 192 | 200 | 168,904 | 9,930 | 0 |
| v02_title_category | title, category | 137 | 131 | 308 | 340 | 342,957 | 9,936 | 0 |
| v03_title_about | title, about | 451 | 346 | 1,551 | 2,683 | 1,128,354 | 9,961 | 0 |
| v04_title_category_about (baseline) | title, category, about | 520 | 413 | 1,655 | 2,751 | 1,302,407 | 9,961 | 0 |
| v05_plus_description | title, category, about, description | 1,084 | 913 | 3,278 | 14,797 | 2,710,907 | 9,965 | 1 |
| v06_plus_specs | title, category, about, specs | 743 | 666 | 1,875 | 3,088 | 1,857,915 | 9,981 | 0 |
| v07_plus_color | title, category, about, color | 571 | 464 | 1,708 | 2,804 | 1,430,016 | 9,976 | 0 |
| v08_plus_price_age | title, category, about, price, age | 568 | 461 | 1,687 | 2,811 | 1,421,438 | 9,981 | 0 |
| v09_all | title, category, about, description, specs, price, age, brand, color | 1,405 | 1,265 | 3,651 | 15,255 | 3,513,054 | 9,994 | 1 |

Reading the table: `Distinct docs` below 10,001 means some products render to the same
text (they cannot be told apart by that variant); more fields should raise it.
