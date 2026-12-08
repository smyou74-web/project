"""문제 1 상품 목록 — 재현 테스트(고치기 전에는 실패가 정상, 고친 뒤 통과)."""

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from catalog.tests.factories import make_products
from catalog.tests.pages import read_rows

MAX_QUERIES = 8


class ProductListQueryTest(TestCase):
    def open_list(self):
        """/products/를 한 번 열어 (보인 행 수, 쿼리 수)."""
        with CaptureQueriesContext(connection) as captured:
            response = self.client.get("/products/")
        return len(read_rows(response.content)), len(captured.captured_queries)

    # 목록을 여는 쿼리 수가 상품 수와 무관하다
    def test_g1_query_count_independent_of_product_count(self):
        make_products(5)
        rows_small, small = self.open_list()
        make_products(20)
        rows_large, large = self.open_list()
        self.assertEqual((rows_small, rows_large), (5, 25), "목록 행 수: 상품 5개 → 5행, 25개 → 25행")
        self.assertTrue(
            small == large and large <= MAX_QUERIES,
            f"상품 5개 → 쿼리 {small}개, 상품 25개 → 쿼리 {large}개({large - small}개 증가). "
            f"증가 0개이고 {MAX_QUERIES}개 이하여야 한다",
        )
