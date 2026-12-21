-- Works out the retail result again, straight from the two CSO tables and without the joined series:
--   change since 2021 = latest 12 months over the 2021 average, both in RSM08
--   change since 2019 = that, times growth from 2019 to 2021 in RSM05 on its own
--   price change: the CSO's food and drink index (CP01) over the same months
-- It must match the mart. This fails if the join is removed or wrong, or if the mart compares the wrong months.
with current_series as (
    select
        nace_sector_code,
        avg(volume_index_sa) filter (where month_date > latest_month - interval 12 month)
            / avg(volume_index_sa) filter (where year(month_date) = 2021) as volume_since_2021,
        avg(value_index_sa) filter (where month_date > latest_month - interval 12 month)
            / avg(value_index_sa) filter (where year(month_date) = 2021) as value_since_2021
    from (select *, max(month_date) over () as latest_month from {{ ref('stg_cso__rsi_base2021_monthly') }})
    group by nace_sector_code
),

older_series as (
    select
        nace_sector_code,
        avg(volume_index_sa_2015base) filter (where year(month_date) = 2021)
            / avg(volume_index_sa_2015base) filter (where year(month_date) = 2019) as volume_2019_to_2021,
        avg(value_index_sa_2015base) filter (where year(month_date) = 2021)
            / avg(value_index_sa_2015base) filter (where year(month_date) = 2019) as value_2019_to_2021
    from {{ ref('stg_cso__rsi_base2015_monthly') }}
    group by nace_sector_code
),

retail_months as (
    select max(month_date) as latest_month from {{ ref('stg_cso__rsi_base2021_monthly') }}
),

prices as (
    select
        avg(cpi_index_dec2023_base) filter (where month_date > latest_month - interval 12 month and month_date <= latest_month) as latest,
        avg(cpi_index_dec2023_base) filter (where year(month_date) = 2019) as average_2019,
        avg(cpi_index_dec2023_base) filter (where year(month_date) = 2021) as average_2021
    from {{ ref('stg_cso__cpi_food_monthly') }}
    cross join retail_months
    where coicop_code = 'CP01'
),

expected as (
    select
        nace_sector_code,
        (latest / average_2019 - 1.0) * 100.0 as price_vs_2019,
        (latest / average_2021 - 1.0) * 100.0 as price_vs_2021,
        (volume_since_2021 - 1.0) * 100.0 as volume_vs_2021,
        (volume_since_2021 * volume_2019_to_2021 - 1.0) * 100.0 as volume_vs_2019,
        (value_since_2021 - 1.0) * 100.0 as value_vs_2021,
        (value_since_2021 * value_2019_to_2021 - 1.0) * 100.0 as value_vs_2019
    from current_series
    inner join older_series using (nace_sector_code)
    cross join prices
)

select
    e.*,
    m.volume_change_vs_2021_pct,
    m.volume_change_vs_2019_pct,
    m.value_change_vs_2021_pct,
    m.value_change_vs_2019_pct,
    m.food_price_change_vs_2021_pct,
    m.food_price_change_vs_2019_pct
from expected e
full outer join {{ ref('mart_retail_vs_2019_and_2021') }} m using (nace_sector_code)
where coalesce(abs(m.volume_change_vs_2021_pct - e.volume_vs_2021), 999) > 0.02
   or coalesce(abs(m.volume_change_vs_2019_pct - e.volume_vs_2019), 999) > 0.02
   or coalesce(abs(m.value_change_vs_2021_pct - e.value_vs_2021), 999) > 0.02
   or coalesce(abs(m.value_change_vs_2019_pct - e.value_vs_2019), 999) > 0.02
   or coalesce(abs(m.food_price_change_vs_2021_pct - e.price_vs_2021), 999) > 0.02
   or coalesce(abs(m.food_price_change_vs_2019_pct - e.price_vs_2019), 999) > 0.02
