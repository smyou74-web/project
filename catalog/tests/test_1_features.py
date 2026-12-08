"""문제 1 상품 목록 — 회귀 테스트(지킬 기능: 고치기 전후 모두 통과).

맞다고 보는 값은 업무 규칙(docs/rules-1.md)으로 계산한 값이다. 식은 harness/CONTRACT-1.md 「지킬 기능」 표에 있다.
화면에 보이는 글자로만 확인한다.
"""

import re

from django.test import TestCase

from catalog.models import Review, Stock
from catalog.tests.factories import make_category, make_product, make_store
from catalog.tests.pages import by_name, names, read_rows

RATING_HEAD = re.compile(r"<h2>리뷰\s*<span[^>]*>(.*?)</span>", re.S)


class ProductListFeatureTest(TestCase):
    def setUp(self):
        # 식빵(표시 순서 2)을 먼저 만든다: 종류의 id 순서와 표시 순서가 달라야 정렬 실수가 드러난다
        self.bread = make_category("식빵", "bread", display_order=2)
        self.cake = make_category("케이크", "cake", display_order=1)
        self.main = make_store("본점")
        self.gangnam = make_store("강남점")
        self.suwon = make_store("수원점", is_open=False)

    def rows(self, url="/products/"):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, f"{url} 응답 코드")
        return read_rows(response.content)

    def detail_rating(self, product):
        html = self.client.get(f"/products/{product.slug}/").content.decode("utf-8")
        found = RATING_HEAD.search(html)
        return " ".join(found.group(1).split()) if found else None

    def make_rating_products(self):
        """R5 · R8이 같이 쓰는 네 상품과 규칙으로 계산한 별점 글자."""
        return {
            # (4+4+5+4)÷4 = 4.25 → 반올림 4.3, 숨김 1은 뺀다
            make_product("별점 섞임", self.cake, reviews=[4, 4, 5, 4, (1, True)]): "4.3 (4)",
            make_product("리뷰 0개", self.cake): "리뷰 없음",
            make_product("숨김만", self.cake, reviews=[(5, True)]): "리뷰 없음",
            make_product("리뷰 1개", self.cake, reviews=[3, (5, True)]): "3.0 (1)",
        }

    # 판매 중인 상품만 목록에 보인다
    def test_r1_only_active_products(self):
        make_product("녹차 롤", self.cake)
        make_product("호두 롤", self.cake)
        make_product("단종 롤", self.cake, is_active=False)
        make_product("우유 식빵", self.bread)
        make_product("단종 식빵", self.bread, is_active=False)
        self.assertCountEqual(
            names(self.rows()), ["녹차 롤", "호두 롤", "우유 식빵"],
            "전체 목록: 판매 중 3개만 보여야 한다(판매 중지 2개 제외)",
        )
        self.assertCountEqual(
            names(self.rows("/products/?category=cake")), ["녹차 롤", "호두 롤"],
            "케이크 목록: 판매 중 2개만 보여야 한다(판매 중지 1개 제외)",
        )

    # 종류 순서대로, 같은 종류 안에서는 상품명 가나다순으로 나열한다
    def test_r2_category_order_then_name(self):
        make_product("호두 롤", self.cake)
        make_product("우유 식빵", self.bread)
        make_product("녹차 롤", self.cake)
        make_product("밤 식빵", self.bread)
        self.assertEqual(
            names(self.rows()), ["녹차 롤", "호두 롤", "밤 식빵", "우유 식빵"],
            "전체 목록: 케이크(표시 순서 1) 가나다순 → 식빵(2) 가나다순",
        )
        self.assertEqual(
            names(self.rows("/products/?category=bread")), ["밤 식빵", "우유 식빵"],
            "식빵 목록: 가나다순",
        )

    # 주요 재료는 가나다순 3개까지 보이고, 더 있으면 「외 N개」로 줄인다
    def test_r3_ingredients_three_four_five(self):
        make_product("재료 셋", self.cake, ingredients=["호두", "버터", "밀가루"])
        make_product("재료 넷", self.cake, ingredients=["호두", "버터", "밀가루", "달걀"])
        make_product("재료 다섯", self.cake, ingredients=["호두", "버터", "밀가루", "설탕", "달걀"])
        rows = by_name(self.rows())
        self.assertEqual(rows["재료 셋"]["ingredients"], "밀가루, 버터, 호두", "재료 3개: 가나다순 3개, 「외」 없음")
        self.assertEqual(rows["재료 넷"]["ingredients"], "달걀, 밀가루, 버터 외 1개", "재료 4개: 가나다순 3개 + 외 1개(4−3)")
        self.assertEqual(rows["재료 다섯"]["ingredients"], "달걀, 밀가루, 버터 외 2개", "재료 5개: 가나다순 3개 + 외 2개(5−3)")

    # 재고는 영업 중인 매장만 더하고, 0이면 「품절」로 보인다
    def test_r4_open_stores_only(self):
        make_product(
            "합산", self.cake,
            stocks=[(self.main, 3), (self.gangnam, 4), (self.suwon, 10)],
            reviews=[4, 5],  # 리뷰가 2개여야 재고와 리뷰를 함께 묶어 합이 부푸는 실수가 드러난다
        )
        make_product("휴업 매장에만", self.cake, stocks=[(self.main, 0), (self.suwon, 5)])
        rows = by_name(self.rows())
        self.assertEqual(rows["합산"]["stock"], "7개", "재고: 본점 3 + 강남점 4 = 7개(수원점 휴업 10 제외)")
        self.assertEqual(rows["휴업 매장에만"]["stock"], "품절", "재고: 영업 매장 0개(휴업 5 제외) → 품절")

    # 재고는 영업 중인 매장만 더하고, 0이면 「품절」로 보인다
    def test_r4_soldout_boundary_zero_and_one(self):
        make_product("영업 0개", self.cake, stocks=[(self.main, 0)])
        make_product("영업 1개", self.cake, stocks=[(self.main, 1)], reviews=[4, 4, 5])
        make_product("재고 행 없음", self.cake)
        rows = by_name(self.rows())
        self.assertEqual(rows["영업 0개"]["stock"], "품절", "재고 0개 → 품절")
        self.assertEqual(rows["영업 1개"]["stock"], "1개", "재고 1개 → 1개")
        self.assertEqual(rows["재고 행 없음"]["stock"], "품절", "재고 행 없음(0개) → 품절")

    # 별점은 숨김 리뷰를 뺀 평균과 리뷰 수로 보이고, 없으면 「리뷰 없음」이다
    def test_r5_rating_without_hidden(self):
        expected = self.make_rating_products()
        rows = by_name(self.rows())
        for product, text in expected.items():
            with self.subTest(product=product.name):
                self.assertEqual(rows[product.name]["rating"], text, f"목록 별점 칸: {product.name} → {text}")

    # 상품명을 누르면 그 상품의 상세 화면으로 간다
    def test_r6_name_links_to_detail(self):
        make_product("호두 롤", self.cake, slug="cake-001")
        make_product("녹차 롤", self.cake, slug="cake-002")
        rows = by_name(self.rows())
        for name, slug in [("호두 롤", "cake-001"), ("녹차 롤", "cake-002")]:
            with self.subTest(name=name):
                href = rows[name]["href"]
                self.assertEqual(href, f"/products/{slug}/", f"{name} 링크")
                response = self.client.get(href)
                self.assertEqual(response.status_code, 200, f"{name} 상세 응답 코드")
                self.assertContains(response, f'<h1 id="product-name">{name}</h1>', html=False)

    # 재고 · 리뷰를 바꾸면 다음 요청에 바로 보인다
    def test_r7_changes_show_on_next_request(self):
        product = make_product("호두 롤", self.cake, stocks=[(self.main, 3), (self.gangnam, 4)], reviews=[4, 4])
        before = by_name(self.rows())["호두 롤"]
        self.assertEqual((before["stock"], before["rating"]), ("7개", "4.0 (2)"), "처음: 3+4 = 7개, (4+4)÷2 = 4.0")

        Stock.objects.filter(store=self.main, product=product).update(quantity=8)
        Review.objects.create(product=product, rating=5)
        after = by_name(self.rows())["호두 롤"]
        self.assertEqual(after["stock"], "12개", "다음 요청: 본점 8 + 강남점 4 = 12개")
        self.assertEqual(after["rating"], "4.3 (3)", "다음 요청: (4+4+5)÷3 = 4.33 → 4.3, 리뷰 3개")

    # 상품 상세의 별점도 목록과 같게 보인다
    def test_r8_detail_rating_same_as_list(self):
        expected = self.make_rating_products()
        rows = by_name(self.rows())
        for product, text in expected.items():
            with self.subTest(product=product.name):
                self.assertEqual(self.detail_rating(product), text, f"상세 리뷰 별점: {product.name} → {text}")
                self.assertEqual(rows[product.name]["rating"], text, f"목록 별점 칸: {product.name} → {text}")

    # 상품 목록의 종류 칸에 그 상품의 종류 이름이 보인다
    def test_r9_category_name_column(self):
        make_product("호두 롤", self.cake)
        make_product("우유 식빵", self.bread)
        rows = by_name(self.rows())
        self.assertEqual(rows["호두 롤"]["category"], "케이크", "케이크 상품의 종류 칸")
        self.assertEqual(rows["우유 식빵"]["category"], "식빵", "식빵 상품의 종류 칸")
        bread_rows = by_name(self.rows("/products/?category=bread"))
        self.assertEqual(bread_rows["우유 식빵"]["category"], "식빵", "식빵 목록에서 종류 칸")
