-- Every price series must have a figure for every month from January 2019. Without this, one blank month would quietly drop
-- a food from the ranking. Non-animal milk is the one exception, because the CSO only began it in January 2024.
with months as (
    select cast(m.month as date) as month_date
    from (select unnest(generate_series(date '2019-01-01', max(month_date), interval 1 month)) as month from {{ ref('stg_cso__cpi_food_monthly') }}) m
)

select
    e.series_code,
    e.series_label,
    m.month_date
from {{ ref('cso_series_expected') }} e
cross join months m
left join {{ ref('stg_cso__cpi_food_monthly') }} p
    on p.coicop_code = e.series_code and p.month_date = m.month_date
where e.cso_table_id = 'CPM24'
  and (e.series_code <> 'CP01144' or m.month_date >= date '2024-01-01')
  and p.cpi_index_dec2023_base is null
