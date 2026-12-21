-- The older retail series (RSM05, 2015 = 100), multiplied by one factor per sector and measure so that its
-- 2021 average equals the current series' 2021 average (RSM08, 2021 = 100). This is the join behind every 2019 figure.
with current_series as (
    select *
    from {{ ref('snp_cso__retail_sales_revisions') }}
    where dbt_valid_to is null
),

older_series as (
    select *
    from {{ ref('stg_cso__rsi_base2015_monthly') }}
),

current_2021 as (
    select
        nace_sector_code,
        avg(value_index_unadj) as value_unadj,
        avg(volume_index_unadj) as volume_unadj,
        avg(value_index_sa) as value_sa,
        avg(volume_index_sa) as volume_sa
    from current_series
    where year(month_date) = 2021
    group by nace_sector_code
),

older_2021 as (
    select
        nace_sector_code,
        avg(value_index_unadj_2015base) as value_unadj,
        avg(volume_index_unadj_2015base) as volume_unadj,
        avg(value_index_sa_2015base) as value_sa,
        avg(volume_index_sa_2015base) as volume_sa
    from older_series
    where year(month_date) = 2021
    group by nace_sector_code
)

select
    o.rsi_2015_sector_month_key as rsi_sector_month_key,
    o.month_code,
    o.month_date,
    o.nace_sector_code,
    o.nace_sector_label,
    round(o.value_index_unadj_2015base * c.value_unadj / p.value_unadj, 4) as value_index_unadj_2021base,
    round(o.volume_index_unadj_2015base * c.volume_unadj / p.volume_unadj, 4) as volume_index_unadj_2021base,
    round(o.value_index_sa_2015base * c.value_sa / p.value_sa, 4) as value_index_sa_2021base,
    round(o.volume_index_sa_2015base * c.volume_sa / p.volume_sa, 4) as volume_index_sa_2021base,
    o._ingested_at_utc
from older_series o
inner join older_2021 p using (nace_sector_code)
inner join current_2021 c using (nace_sector_code)
