with raw as (
    select * from {{ source('raw_cso', 'raw_cso_rsi_2015_base') }}
),

typed as (
    select
        trim(series_code) || '|' || trim(month_code) as rsi_2015_sector_month_key,
        trim(cso_table_id) as cso_table_id,
        try_cast(trim(cso_published_updated_utc) as timestamp) as cso_published_updated_utc,
        trim(month_code) as month_code,
        {{ parse_cso_month_date('month_code') }} as month_date,
        trim(series_code) as nace_sector_code,
        trim(series_label) as nace_sector_label,
        try_cast(nullif(trim("RSM05C01"), '') as double) as value_index_unadj_2015base,
        try_cast(nullif(trim("RSM05C02"), '') as double) as volume_index_unadj_2015base,
        try_cast(nullif(trim("RSM05C03"), '') as double) as value_index_sa_2015base,
        try_cast(nullif(trim("RSM05C04"), '') as double) as volume_index_sa_2015base,
        _ingested_at_utc
    from raw
)

select *
from typed
where month_date >= date '2018-01-01'
