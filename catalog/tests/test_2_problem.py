"""문제 2 회원가 — 재현 테스트(고치기 전에는 실패가 정상, 고친 뒤 통과)."""

from django.test import TestCase, override_settings

from catalog.tests.factories import make_category, make_product
from catalog.tests.pricing_flow import screen_prices
from harness.problems.p2_member_price import describe_follow, follow_report, source_report


class MemberPriceProblemTest(TestCase):
    def setUp(self):
        bread = make_category("식빵·하드빵", "bread", display_order=1)
        make_product("호두 깜빠뉴", bread, price=4350, slug="walnut-campagne")

    # 장바구니 단가도 상세 화면의 회원가와 같다
    @override_settings(MEMBER_DISCOUNT_RATES={"basic": 0, "gold": 10})
    def test_c1_cart_unit_equals_detail_price(self):
        seen = screen_prices(self.client, "walnut-campagne", quantity=2, tier="gold")
        # 4,350 × 90 ÷ 100 = 3,915 → 10원 미만 버림 → 3,910원, 2개 7,820원
        self.assertEqual(
            (seen["detail"], seen["cart_unit"], seen["cart_total"], seen["order_total"]),
            ("3,910원", "3,910원", "7,820원", "7,820원"),
            f"상세 회원가 {seen['detail']} · 장바구니 단가 {seen['cart_unit']} · 장바구니 합계 {seen['cart_total']}"
            f" · 주문 금액 {seen['order_total']} — 단가는 모두 3,910원, 합계는 모두 7,820원이어야 한다",
        )

    # 할인율 설정만 바꾸면 다섯 화면이 모두 따라간다
    def test_g1_all_screens_follow_setting(self):
        with override_settings(MEMBER_DISCOUNT_RATES={"basic": 0, "gold": 15}):
            report = follow_report(screen_prices(self.client, "walnut-campagne", quantity=2, tier="gold"))
        following = sum(ok for ok, _ in report.values())
        self.assertEqual(following, len(report), describe_follow(report) + " — 5/5여야 한다")

    # 할인율은 설정 한 곳에서만 읽고, 화면 코드에 숫자를 적지 않는다
    def test_g2_single_setting_read_no_literals(self):
        found = source_report()
        self.assertEqual(
            (len(found["setting_reads"]), len(found["literals"])),
            (1, 0),
            f"설정 참조 {len(found['setting_reads'])}곳 {found['setting_reads']} · "
            f"하드코딩 {len(found['literals'])}곳 {found['literals']} — 설정 참조 1곳, 하드코딩 0곳이어야 한다",
        )
