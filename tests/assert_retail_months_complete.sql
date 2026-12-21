-- Every type of retailer must have exactly one row for every month, from January 2019 to the latest month in RSM08.
with sectors as (
    select distinct nace_sector_code from {{ ref('stg_cso__rsi_base2021_monthly') }}
),

months as (
    select cast(unnest(generate_series(
        date '2019-01-01',
        (select max(month_date) from {{ ref('stg_cso__rsi_base2021_monthly') }}),
        interval 1 month
    )) as date) as month_date
)

select
    s.nace_sector_code,
    m.month_date,
    count(p.month_date) as rows_found
from sectors s
cross join months m
left join {{ ref('mart_grocery_price_vs_volume') }} p using (nace_sector_code, month_date)
group by s.nace_sector_code, m.month_date
having count(p.month_date) <> 1
