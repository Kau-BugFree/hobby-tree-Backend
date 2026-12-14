"""Backend matching regression: synthetic offers, no provider network."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from item_recommender.catalog_domain import query_key
from item_recommender.config import Settings
from item_recommender.domain import SearchResult
from item_recommender.main import create_app
from item_recommender.matching import material_matches
from test_api import BODY, NOW, PATH, offer, seed, settings as api_settings
from test_batch import Provider, Store, run, sample_offer


CASES = [
    ('도마', '도마 사은품 증정', False),
    ('도마', '도마 + 사은품 증정', True),
    ('도마', '도마 (사은품 증정)', True),
    ('도마', '도마 ＋ 사은품 증정', True),
    ('도마', '도마 （사은품 증정）', True),
    ('도마', '도마 + 증정', False),
    ('도마', '도마 (무료증정)', False),
    ('도마', '(도마) 증정', False),
    ('도마', '식칼 + (사은품): 도마', False),
    ('도마', '사은품: 도마', False),
    ('도마', '식칼 + 사은품: 도마', False),
    ('도마', '도마 증정 식칼 세트', False),
    ('도마', '도마 증정 + 도마 사은품', False),
    ('도마', '원목 도마 + 도마 증정', True),
    ('계량스푼', '프로틴 + 사은품: 계량 스푼', False),
    ('계량스푼', '계량스푼 5종 세트 증정 프로틴', False),
    ('계량스푼', '계량스푼 5종 + 보관링 증정', True),
    ('매트', '방수 피크닉 매트', True),
    ('피크닉 매트', '방수 피크닉 매트', True),
    ('기타', '초보자 기타 피크', False),
    ('기타', '초보자 기타피크', False),
    ('기타', '기타피크세트', False),
    ('기타', '기타피크10개', False),
    ('기타', '기타피크10개입', False),
    ('기타', '기타피크3종세트', False),
    ('기타 피크', '초보자 기타 피크', True),
    ('기타피크', '초보자 기타피크', True),
    ('기타 피크', '기타피크10개', True),
    ('기타피크', '기타피크세트', True),
    ('기타', '기타 케이스', False),
    ('도마', '도마뱀 사육장', False),
    ('프라이팬', '후라이팬 뚜껑', False),
]


@pytest.mark.parametrize('material,title,expected', CASES)
def test_matching_policy(material, title, expected):
    assert material_matches(material, title) is expected


@pytest.mark.parametrize('material,title,expected', CASES)
def test_worker_uses_corrected_matching(tmp_path, material, title, expected):
    store = Store()
    store.job = replace(store.job, query=material, query_key=query_key(material))
    product = replace(sample_offer(), title=title)
    config = Settings(adpick_api_key='synthetic-only', storage_approved=True,
                      adpick_filtering_approved=True,
                      catalog_db_path=tmp_path / 'catalog.sqlite3',
                      state_db_path=tmp_path / 'provider.sqlite3')
    result = run(store, Provider(SearchResult((product,))), config)
    assert result['status'] == 'COMPLETED'
    assert result['irrelevantCount'] == (0 if expected else 1)
    assert bool(store.offers) is expected


@pytest.mark.parametrize('include_sale', [False, True])
def test_existing_snapshot_filters_before_sort_offset_and_fallback(tmp_path, include_sale):
    from item_recommender.catalog_store import SQLiteCatalogStore
    store = SQLiteCatalogStore(tmp_path / 'api.sqlite3')
    store.initialize()
    try:
        products = [offer(100, 'gift', '도마 사은품 증정')]
        if include_sale:
            products += [offer(19000, 'large', '원목 도마'),
                         offer(15000, 'small', '도마 + 사은품 증정')]
        seed(store, products, query='도마')
        request = {**BODY, 'materials': [{**BODY['materials'][0], 'name': '도마'}],
                   'maxProductsPerMaterial': 1,
                   'materialSelections': [{'materialId': 201, 'budgetKrw': 5000}]}
        with TestClient(create_app(api_settings(tmp_path), store, clock=lambda: NOW)) as client:
            result = client.post(PATH, json=request).json()['result']['materialResults'][0]
        if include_sale:
            assert result['totalCandidates'] == 2 and result['nextOffset'] == 1
            assert result['products'][0]['title'] == '도마 + 사은품 증정'
            assert result['products'][0]['budgetComparison']['status'] == 'OVER_BUDGET'
        else:
            assert not result['products']
            assert result['fallbackAction'] == 'SHOW_MATERIAL_GUIDE'
    finally:
        store.close()


def test_existing_snapshot_keeps_picnic_mat(tmp_path):
    from item_recommender.catalog_store import SQLiteCatalogStore
    store = SQLiteCatalogStore(tmp_path / 'mat.sqlite3')
    store.initialize()
    try:
        seed(store, [offer(3000, 'mat', '방수 피크닉 매트')], query='매트')
        request = {**BODY, 'materials': [{**BODY['materials'][0], 'name': '매트'}]}
        with TestClient(create_app(api_settings(tmp_path), store, clock=lambda: NOW)) as client:
            result = client.post(PATH, json=request).json()['result']['materialResults'][0]
        assert [p['title'] for p in result['products']] == ['방수 피크닉 매트']
    finally:
        store.close()
