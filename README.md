# Irish food prices and supermarket sales: dbt Core and DuckDB

[![CI and dbt docs](https://github.com/ItsTheBravo/cso-grocery-inflation-dbt/actions/workflows/ci_and_docs.yml/badge.svg)](https://github.com/ItsTheBravo/cso-grocery-inflation-dbt/actions/workflows/ci_and_docs.yml)

A tested data pipeline on open data from Ireland's Central Statistics Office (CSO). Every build runs 92 tests, and they caught all 33 mistakes planted on purpose.

**The question:** which foods rose fastest in price, and did the amount sold move with them?

## The answer

- **Lamb, sheep and goat meat rose fastest, by 58.7%** from January 2019 to November 2026, then sugar, by 50.2%. Food and non-alcoholic drinks together rose 25.1%, less than prices overall (30.4%).
- **Supermarkets sold about 10% more by volume in the year to October 2026 than in 2019**, and about 2% less than in 2021, [a pandemic high](https://www.cso.ie/en/releasesandpublications/er/rsi/retailsalesindexjanuary2021/).
- **So sales didn't move in step with prices.** Most of the fall from the 2021 high came before prices took off.

![Line chart from 2019: food and non-alcoholic drink prices up 25%, supermarket volume up 10%](docs/img/food_inflation_vs_volume.png)

From December 2021 to December 2023, food and drink prices rose 18.1% while supermarket volume slipped 0.9%.

| | Fastest-rising foods | Since January 2019 |
|---:|---|---:|
| 1 | Lamb, sheep and goat meat | 58.7% |
| 2 | Sugar | 50.2% |
| 3 | Fish preparations | 46.7% |
| 4 | Beef and veal | 44.4% |
| 5 | Raw and whole milk | 40.7% |

These are the top five of 59 detailed food and non-alcoholic drink categories. Places depend on the months compared. On yearly averages, fish preparations drop to 13th and the other four take the top four places.

| Volume sold, year to October 2026 | Against 2019 | Against 2021 |
|---|---:|---:|
| Supermarkets and convenience shops | +10% | -2% |
| Specialised food, drink and tobacco shops | -3% | -18% |
| *Food and non-alcoholic drink prices, same periods* | *+25%* | *+27%* |

The 2019 sales figures are approximate. They come from an older CSO series, scaled so that both have the same 2021 average. In 2023, the last full year both cover, they differ by 0.3% for supermarkets and 1.3% for specialised shops.

## See it running

![The project's lineage graph in its dbt docs site](docs/img/dbt_lineage_running.png)

*The lineage graph in the project's own dbt docs, with the tests and the list of expected series hidden. The green boxes are the CSO tables.*

## How it works

![Three CSO tables are cleaned, built into monthly prices and sales, then into two answers](docs/img/architecture.png)

- **Incremental model:** each run redoes the latest four months of prices and leaves the rest alone. If the CSO corrects an older month, a test fails, and the table needs one full rebuild.
- **Snapshot:** designed to keep the old figure when the CSO revises one. None has been captured yet, because only one release has been loaded. The CSO [plans to revise all its retail volumes](https://www.cso.ie/en/releasesandpublications/ep/p-rsi/retailsalesindexoctober2026provisionalandseptember2026final/) in the coming months.
- **Freshness:** a live run stops if the CSO's latest figures are more than 65 days old. The copy saved here passes that age on 31 January 2027, and then only sets off a warning.

## Run it

Needs Python 3.11 or later. No account or key. These commands are for a Mac or Linux. On Windows, use `py -m venv .venv` and `.venv\Scripts\activate` instead.

```bash
git clone https://github.com/ItsTheBravo/cso-grocery-inflation-dbt.git
cd cso-grocery-inflation-dbt
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python scripts/build_all.py
python scripts/run_fault_tests.py
python scripts/export_findings_and_charts.py
pytest
```

The planted faults take several minutes. For the latest CSO data, use `python scripts/build_all.py --mode live`. Then open `target/static_index.html` for the docs and lineage graph.

## How it's checked

- **92 dbt tests**, 17 of them custom SQL. They check that every ranked food has a price for every month and that no type of shop is missing, compare the yearly changes with the CSO's own, and work out both answers again from the CSO tables.
- **33 of 33 planted faults caught.** A script breaks a copy of the project in one way at a time, such as swapping value and volume or dating every price a month late, and at least one dbt test fails every time.
- **One known gap:** the older sales table has little to check it against. If its value and volume for 2019 were both wrong by the same percentage, the tests could miss it, as long as neither jumped by more than 25% in a month.
- **Python tests** cover stale data, the incremental run, a corrected older month, the snapshot (with a made-up revision) and this README's figures. The README check only fits the saved data, so after a live run use `pytest -m "not saved_extract"`.
- **GitHub Actions** runs all of this on every push.

## What it doesn't show

- **Cause.** The CSO [works out volume from sales value and CPI prices](https://www.cso.ie/en/releasesandpublications/ep/p-rsi/retailsalesindexoctober2026provisionalandseptember2026final/backgroundnotes/), so volume isn't independent of price.
- **Sales per person.** The population grew 11% between April 2019 and April 2026, from 4.96 to 5.53 million ([PEA01](https://data.cso.ie/table/PEA01)). Supermarket volume grew by about as much.
- **A precise long-term trend.** The CSO says its retail index is [mainly for short-term trends](https://www.cso.ie/en/releasesandpublications/ep/p-rsi/retailsalesindexoctober2026provisionalandseptember2026final/backgroundnotes/).
- **Sales by food.** Retail figures are by type of shop.

## Data and licence

CSO tables [CPM24](https://data.cso.ie/table/CPM24) (prices, published 10 December 2026), [RSM08](https://data.cso.ie/table/RSM08) (retail sales, 27 November 2026, with October still provisional) and [RSM05](https://data.cso.ie/table/RSM05) (older retail sales), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Code: [MIT](LICENSE).
