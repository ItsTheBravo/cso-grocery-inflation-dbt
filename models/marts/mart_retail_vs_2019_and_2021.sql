-- One row per type of retailer: its latest 12 months against its 2019 average and its 2021 average.
with monthly as (
    select
        *,
        max(month_date) over () as latest_month
    from {{ ref('mart_grocery_price_vs_volume') }}
),

averages as (
    select
        nace_sector_code,
        arg_max(nace_sector_label, month_date) as nace_sector_label,
        max(latest_month) as latest_month,
        count(*) filter (where month_date > latest_month - interval 12 month) as months_in_latest_year,
        max(index_basis) filter (where year(month_date) = 2019) as basis_2019,
        {{ exact_average('volume_index_sa_2021base', 'year(month_date) = 2019') }} as volume_2019,
        {{ exact_average('volume_index_sa_2021base', 'year(month_date) = 2021') }} as volume_2021,
        {{ exact_average('volume_index_sa_2021base', 'month_date > latest_month - interval 12 month') }} as volume_latest,
        {{ exact_average('value_index_sa_2021base', 'year(month_date) = 2019') }} as value_2019,
        {{ exact_average('value_index_sa_2021base', 'year(month_date) = 2021') }} as value_2021,
        {{ exact_average('value_index_sa_2021base', 'month_date > latest_month - interval 12 month') }} as value_latest,
        {{ exact_average('food_cpi_dec2023_base', 'year(month_date) = 2019') }} as food_price_2019,
        {{ exact_average('food_cpi_dec2023_base', 'year(month_date) = 2021') }} as food_price_2021,
        {{ exact_average('food_cpi_dec2023_base', 'month_date > latest_month - interval 12 month') }} as food_price_latest
    from monthly
    group by nace_sector_code
),

-- How far apart the two CSO series are once joined, over 2023, the last full year they both cover
series_gap as (
    select
        c.nace_sector_code,
        round((avg(o.volume_index_sa_2021base) / avg(c.volume_index_sa_2021base) - 1.0) * 100.0, 2) as volume_gap_2023_pct,
        round((avg(o.value_index_sa_2021base) / avg(c.value_index_sa_2021base) - 1.0) * 100.0, 2) as value_gap_2023_pct
    from monthly c
    inner join {{ ref('int_cso__retail_older_series_rescaled') }} o using (nace_sector_code, month_date)
    where year(c.month_date) = 2023
    group by c.nace_sector_code
)

select
    a.nace_sector_code,
    a.nace_sector_label,
    cast(a.latest_month - interval 11 month as date) as latest_year_first_month,
    a.latest_month as latest_year_last_month,
    a.months_in_latest_year,
    round(a.volume_2019, 2) as volume_index_2019,
    round(a.volume_2021, 2) as volume_index_2021,
    round(a.volume_latest, 2) as volume_index_latest_year,
    round((a.volume_latest / a.volume_2019 - 1.0) * 100.0, 2) as volume_change_vs_2019_pct,
    round((a.volume_latest / a.volume_2021 - 1.0) * 100.0, 2) as volume_change_vs_2021_pct,
    round((a.value_latest / a.value_2019 - 1.0) * 100.0, 2) as value_change_vs_2019_pct,
    round((a.value_latest / a.value_2021 - 1.0) * 100.0, 2) as value_change_vs_2021_pct,
    round((a.food_price_latest / a.food_price_2019 - 1.0) * 100.0, 2) as food_price_change_vs_2019_pct,
    round((a.food_price_latest / a.food_price_2021 - 1.0) * 100.0, 2) as food_price_change_vs_2021_pct,
    case a.basis_2019
        when 'CHAIN_LINKED_RSM05_2015_BASE' then 'Older CSO series (RSM05), joined on at its 2021 average'
        else 'Current CSO series (RSM08)'
    end as source_of_2019_figures,
    'Current CSO series (RSM08)' as source_of_2021_figures,
    g.volume_gap_2023_pct as series_gap_volume_2023_pct,
    g.value_gap_2023_pct as series_gap_value_2023_pct,
    greatest(abs(g.volume_gap_2023_pct), abs(g.value_gap_2023_pct)) <= 2.0 as series_agree_within_2_pct
from averages a
left join series_gap g using (nace_sector_code)
order by a.nace_sector_code
