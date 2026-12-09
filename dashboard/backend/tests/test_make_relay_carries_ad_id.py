"""The Make relay must hand the ad id to the lead record (Dylan, 2026-12-09), so a booking
can be traced to the ad that produced it."""
def _src(p):
    return open(p, encoding="utf-8").read()


def test_blueprint_maps_ad_fields():
    s = _src("make_leadgen.py")
    for k, v in (("ad_id", "adId"), ("ad_name", "adName"), ("adset_name", "adsetName"), ("campaign_name", "campaignName")):
        assert f'{{"key": "{k}", "value": "{{{{1.{v}}}}}"}}' in s


def test_webhook_stores_ad_id_outside_source_detail():
    s = _src("routers/meta_lead_webhooks.py")
    assert "ad_id = COALESCE(EXCLUDED.ad_id, contacts.ad_id)" in s
    assert "source_detail" not in s.split("async def _ingest_lead")[1].split("async def _page_owner")[0]


def test_schema_has_ad_columns():
    s = _src("db.py")
    assert "ADD COLUMN IF NOT EXISTS ad_id TEXT" in s
