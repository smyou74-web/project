"""문제 2 회원가 — 회귀 테스트(지킬 기능: 고치기 전후 모두 통과).

맞다고 보는 금액은 업무 규칙(docs/rules-2.md P1~P4)으로 계산한 값이다. 식은 harness/CONTRACT-2.md 「지킬 기능」 표에 있다.
화면에 보이는 글자로만 확인한다. 할인율 설정은 테스트마다 일반 0% · 골드 10%로 고정한다(운영 설정이 바뀌어도 이 테스트의 기준은 같다).
"""

import re

from django.test import TestCase, override_settings

from catalog.tests.factories import make_category, make_product
from catalog.tests.pages import read_rows
from catalog.tests.pricing_flow import screen_prices, set_tier

RATES_10 = {"basic": 0, "gold": 10}


def text_of(html, element_id):
    """id가 붙은 요소에 보이는 글자(없으면 "")."""
    found = re.search(rf'id="{element_id}"[^>]*>(.*?)</', html, flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", "", found.group(1)).split()) if found else ""


def line_rows(html):
    """장바구니 · 주문 완료 표의 행(data-line)을 {slug: 행}으로 읽는다."""
    return {row["slug"]: row for row in read_rows(html.replace("<tr data-line=", "<tr data-product="))}


@override_settings(MEMBER_DISCOUNT_RATES=RATES_10)
class MemberPriceFeatureTest(TestCase):
    def setUp(self):
        self.bread = make_category("식빵·하드빵", "bread", display_order=1)

    def page(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, f"{url} 응답 코드")
        return response.content.decode("utf-8")

    # 일반 등급에는 모든 화면에서 정가가 보인다
    def test_p1_basic_sees_list_price_everywhere(self):
        make_product("호두 깜빠뉴", self.bread, price=4350, slug="walnut")
        make_product("끝자리 빵", self.bread, price=2995, slug="odd")
        # 할인율 0 → 정가 × 100 ÷ 100 = 정가, 버릴 것 없음(2,995원도 그대로)
        cases = [("walnut", 2, "4,350원", "8,700원"), ("odd", 1, "2,995원", "2,995원")]
        for slug, quantity, unit, total in cases:
            seen = screen_prices(self.client, slug, quantity=quantity, tier="basic")
            for key in ("list", "detail", "cart_unit", "order_unit"):
                self.assertEqual(seen[key], unit, f"일반 등급 {slug} {quantity}개: {key} = 정가 {unit}")
            for key in ("cart_line", "cart_total", "order_total"):
                self.assertEqual(seen[key], total, f"일반 등급 {slug} {quantity}개: {key} = {unit} × {quantity} = {total}")
        # 같은 상품을 골드로 보면 정가와 다르다: 4,350 × 90 ÷ 100 = 3,915 → 3,910원
        gold = screen_prices(self.client, "walnut", quantity=1, tier="gold")
        self.assertEqual((gold["list"], gold["detail"]), ("3,910원", "3,910원"), "같은 상품을 골드로: 회원가 3,910원")

    # 일반 등급에는 모든 화면에서 정가가 보인다
    def test_p1_basic_cart_order_list_price_and_no_banner(self):
        make_product("호두 깜빠뉴", self.bread, price=4350, slug="walnut")
        seen = screen_prices(self.client, "walnut", quantity=2, tier="basic")
        self.assertEqual(
            (seen["cart_unit"], seen["cart_total"], seen["order_unit"], seen["order_total"]),
            ("4,350원", "8,700원", "4,350원", "8,700원"),
            "일반 등급 장바구니 · 주문: 단가 4,350원, 합계 4,350 × 2 = 8,700원",
        )
        self.assertEqual(seen["banner"], "", "일반 등급에는 헤더 배너가 없다")
        for url in ("/", "/products/", "/cart/"):
            self.assertEqual(text_of(self.page(url), "member-banner"), "", f"일반 등급 {url}: 헤더 배너 없음")

    # 골드 회원가는 정가에서 할인율만큼 깎고 10원 미만을 버린 값이다
    def test_p2_gold_price_floors_below_ten_won(self):
        # 정가 → 정가 × 90 ÷ 100 → 10원 미만 버림
        cases = {
            "walnut": (4350, "3,910원"),  # 3,915 → 버릴 끝자리 5
            "plain": (5000, "4,500원"),  # 4,500 → 버릴 끝자리 없음
            "milk": (2990, "2,690원"),  # 2,691 → 버릴 끝자리 1
        }
        for slug, (price, _) in cases.items():
            make_product(f"상품 {slug}", self.bread, price=price, slug=slug)
        for slug, (price, expected) in cases.items():
            seen = screen_prices(self.client, slug, quantity=1, tier="gold")
            for key in ("list", "detail", "order_unit"):
                self.assertEqual(seen[key], expected, f"골드 정가 {price:,}원: {key} = {expected}")
            if slug != "walnut":  # 4,350원의 장바구니 단가는 지금 틀린 알려진 버그 → 재현 C1
                self.assertEqual(seen["cart_unit"], expected, f"골드 정가 {price:,}원: 장바구니 단가 = {expected}")

    # 줄 금액은 단가 × 수량이고, 합계는 줄 금액을 더한 값이다
    def test_p3_line_and_total(self):
        make_product("플레인 빵", self.bread, price=5000, slug="plain")
        make_product("우유 식빵", self.bread, price=2990, slug="milk")
        set_tier(self.client, "gold")
        self.client.post("/cart/clear/")
        self.client.post("/cart/add/plain/", {"quantity": 3})
        self.client.post("/cart/add/milk/", {"quantity": 2})
        # 4,500 × 3 = 13,500원 · 2,690 × 2 = 5,380원, 합계 18,880원
        expected = {"plain": ("4,500원", "13,500원"), "milk": ("2,690원", "5,380원")}
        cart = self.page("/cart/")
        order = self.client.post("/order/", follow=True).content.decode("utf-8")
        for screen, html, total_id in (("장바구니", cart, "cart-total"), ("주문 완료", order, "order-total")):
            rows = line_rows(html)
            for slug, (unit, line) in expected.items():
                self.assertEqual((rows[slug]["unit_price"], rows[slug]["line_total"]), (unit, line),
                                 f"{screen} {slug}: 단가 {unit}, 줄 금액 {line}")
            self.assertEqual(text_of(html, total_id), "18,880원", f"{screen} 합계 = 13,500 + 5,380 = 18,880원")

    # 헤더 배너의 할인율은 실제로 적용하는 할인율과 같다
    def test_p4_banner_rate_matches_applied_rate(self):
        make_product("플레인 빵", self.bread, price=5000, slug="plain")
        seen = screen_prices(self.client, "plain", quantity=1, tier="gold")
        # 적용 할인율 10%: 5,000 × 90 ÷ 100 = 4,500원, 배너 「골드 회원 10% 할인」
        self.assertEqual((seen["list"], seen["detail"]), ("4,500원", "4,500원"), "골드 10%: 회원가 4,500원")
        self.client.post("/cart/add/plain/", {"quantity": 1})
        for url in ("/", "/products/", "/products/plain/", "/cart/"):
            self.assertEqual(text_of(self.page(url), "member-banner"), "골드 회원 10% 할인", f"골드 {url}: 배너 할인율 10%")

    # 머리글에서 등급을 골라 「적용」하면 등급이 바뀐다
    def test_p5_tier_form_switches_tier(self):
        make_product("플레인 빵", self.bread, price=5000, slug="plain")
        response = self.client.post("/member/tier/", {"tier": "gold", "next": "/products/"})
        self.assertEqual((response.status_code, response["Location"]), (302, "/products/"), "적용 후 /products/로 돌아간다")
        html = self.page("/products/")
        self.assertIn("골드 회원가", html, "골드: 목록에 「골드 회원가」 칸")
        self.assertEqual(read_rows(html)[0].get("member_price"), "4,500원", "골드: 회원가 칸 5,000 × 90 ÷ 100 = 4,500원")
        self.assertEqual(text_of(html, "member-banner"), "골드 회원 10% 할인", "골드: 배너")
        self.client.post("/member/tier/", {"tier": "basic", "next": "/products/"})
        html = self.page("/products/")
        self.assertNotIn("회원가", html, "일반: 회원가 칸 없음")
        self.assertEqual(text_of(html, "member-banner"), "", "일반: 배너 없음")

    # 픽업 예약 화면 머리글에도 회원 배너가 보인다
    def test_p6_reservation_page_banner(self):
        set_tier(self.client, "gold")
        self.assertEqual(text_of(self.page("/reservations/new/"), "member-banner"), "골드 회원 10% 할인",
                         "골드: 픽업 예약 화면 배너")
        set_tier(self.client, "basic")
        self.assertEqual(text_of(self.page("/reservations/new/"), "member-banner"), "", "일반: 픽업 예약 화면 배너 없음")
