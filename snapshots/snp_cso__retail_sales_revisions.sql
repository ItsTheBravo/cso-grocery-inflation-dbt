{% snapshot snp_cso__retail_sales_revisions %}

{{
    config(
      target_schema='snapshots',
      unique_key='rsi_sector_month_key',
      strategy='check',
      check_cols=[
          'value_index_sa',
          'volume_index_sa',
          'value_yoy_sa_pct',
          'volume_yoy_sa_pct',
          'value_index_unadj',
          'volume_index_unadj'
      ],
      invalidate_hard_deletes=True
    )
}}

select
    rsi_sector_month_key,
    cso_table_id,
    cso_published_updated_utc,
    month_code,
    month_date,
    nace_sector_code,
    nace_sector_label,
    value_index_unadj,
    volume_index_unadj,
    value_index_sa,
    volume_index_sa,
    volume_mom_sa_pct,
    volume_yoy_sa_pct,
    value_mom_sa_pct,
    value_yoy_sa_pct,
    _ingested_at_utc
from {{ ref('stg_cso__rsi_base2021_monthly') }}

{% endsnapshot %}
