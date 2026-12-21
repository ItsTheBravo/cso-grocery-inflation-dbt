with fct as (
    select *
    from {{ ref('fct_food_inflation_monthly') }}
),

latest_meta as (
    select
        max(month_date) as latest_month_date,
        date_diff('month', date '2019-01-01', max(month_date)) + 1 as expected_calendar_months
    from fct
),

per_series as (
    select
        f.coicop_code,
        max(f.coicop_label) as coicop_label,
        max(f.hierarchy_level) as hierarchy_level,
        max(f.basket_group) as basket_group,
        bool_or(f.is_leaf_food_item) as is_leaf_food_item,
        (
            max(case when f.month_date = date '2019-01-01' then f.cpi_index_dec2023_base end) is not null
            and max(f.month_date) = max(m.latest_month_date)
            and count(*) = max(m.expected_calendar_months)
        ) as has_full_2019_history,
        min(f.month_date) as first_month_date,
        max(f.month_date) as latest_month_date,
        count(*) as populated_months,
        max(case when f.month_date = date '2019-01-01' then f.cpi_index_dec2023_base end) as index_jan_2019,
        max(case when f.month_date = date '2021-12-01' then f.cpi_index_dec2023_base end) as index_dec_2021,
        max(case when f.month_date = date '2023-12-01' then f.cpi_index_dec2023_base end) as index_dec_2023,
        max(case when f.month_date = m.latest_month_date then f.cpi_index_dec2023_base end) as index_latest,
        {{ exact_average('f.cpi_index_dec2023_base', 'year(f.month_date) = 2019') }} as avg_index_2019,
        {{ exact_average('f.cpi_index_dec2023_base', 'f.month_date > m.latest_month_date - interval 12 month') }} as avg_index_latest_year,
        max(case when f.month_date = m.latest_month_date then f.cum_inflation_since_jan2019_pct end) as cum_inflation_jan2019_to_latest_pct,
        max(case when f.month_date = m.latest_month_date then f.excess_cum_pts_vs_all_items end) as excess_pts_vs_all_items_since_2019,
        max(case when f.month_date = m.latest_month_date then f.computed_yoy_pct end) as latest_yoy_pct,
        max(f.computed_yoy_pct) as peak_yoy_pct,
        arg_max(f.month_code, f.computed_yoy_pct) as peak_yoy_month_code
    from fct f
    cross join latest_meta m
    group by f.coicop_code
),

scored as (
    select
        coicop_code,
        coicop_label,
        hierarchy_level,
        basket_group,
        is_leaf_food_item,
        has_full_2019_history,
        first_month_date,
        latest_month_date,
        populated_months,
        index_jan_2019,
        index_dec_2021,
        index_dec_2023,
        index_latest,
        cum_inflation_jan2019_to_latest_pct,
        case
            when index_dec_2021 > 0 and index_dec_2023 is not null
            then round((index_dec_2023 / index_dec_2021 - 1.0) * 100.0, 2)
        end as shock_2022_2023_cum_pct,
        case
            when index_dec_2023 > 0 and index_latest is not null
            then round((index_latest / index_dec_2023 - 1.0) * 100.0, 2)
        end as post_2023_cum_pct,
        round((avg_index_latest_year / avg_index_2019 - 1.0) * 100.0, 2) as change_2019_avg_to_latest_year_avg_pct,
        excess_pts_vs_all_items_since_2019,
        peak_yoy_pct,
        peak_yoy_month_code,
        latest_yoy_pct
    from per_series
)

select
    *,
    case
        when hierarchy_level = 'CLASS_4D' and has_full_2019_history
        then row_number() over (
            partition by (hierarchy_level = 'CLASS_4D' and has_full_2019_history)
            order by cum_inflation_jan2019_to_latest_pct desc nulls last, coicop_code asc
        )
    end as rank_within_4d_classes,
    case
        when is_leaf_food_item and has_full_2019_history
        then row_number() over (
            partition by (is_leaf_food_item and has_full_2019_history)
            order by cum_inflation_jan2019_to_latest_pct desc nulls last, coicop_code asc
        )
    end as rank_within_leaf_items,
    -- The same ranking on yearly averages, because a place can depend on which two months are compared
    case
        when is_leaf_food_item and has_full_2019_history
        then row_number() over (
            partition by (is_leaf_food_item and has_full_2019_history)
            order by change_2019_avg_to_latest_year_avg_pct desc nulls last, coicop_code asc
        )
    end as rank_within_leaf_items_on_yearly_avg
from scored
order by hierarchy_level, cum_inflation_jan2019_to_latest_pct desc nulls last, coicop_code
