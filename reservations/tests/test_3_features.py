"""문제 3 픽업 예약 — 회귀 테스트(지킬 기능: 고치기 전후 모두 통과).

맞다고 보는 결과는 업무 규칙(docs/rules-3.md RP1~RP6 · 제약 1~3)으로 정한 결과다. 식은 harness/CONTRACT-3.md 「지킬 기능」 표에 있다.
지금 = 2026-12-01(화) 14:00 서울 시각으로 고정한다(업무 규칙 결정 테이블과 같다). 수업 시각과 상관없이 결과가 같다.
본점 08:00~20:00, 월요일 휴무, 호두 깜빠뉴 하루 한도 12개. 픽업 날짜는 화~토요일로 잡는다(월 · 일은 재현 테스트 C1이 맡는다).
화면 결과 문구와 저장된 예약 · 알림 수로만 확인한다.
"""

import re

from django.test import TestCase

from catalog.tests.factories import make_category, make_product
from reservations.models import DailyCapacity, Reservation
from reservations.tests.flow import at, frozen_now, make_pickup_store, reserve, saved_counts

NOW = "2026-12-01 14:00"  # 화요일
DONE = "예약 완료: 확인 번호 P"
MSG_QTY = "한 번에 1~10개까지 예약할 수 있습니다."
MSG_DAYS = "픽업은 오늘부터 7일 이내로만 예약할 수 있습니다."
MSG_CLOSED_MON = "선택한 날(월요일)은 본점 휴무일입니다."
MSG_HOURS = "픽업 시각은 08:00~19:30 사이여야 합니다."
MSG_LEAD = "픽업은 지금부터 2시간 뒤부터 예약할 수 있습니다."


def msg_over(left):
    return f"선택한 날의 예약 가능 수량을 넘었습니다(남은 수량 {left}개)."


def status_rows(html):
    """화면 아래 「예약 현황」 표의 행을 [{date, store, product, total, limit, state}]로 읽는다."""
    table = re.search(r'id="reservation-status".*?</table>', html, flags=re.S).group(0)
    rows = []
    for tr in re.findall(r"<tr>(.*?)</tr>", table, flags=re.S):
        cells = dict(re.findall(r'data-col="(\w+)"[^>]*>(.*?)</td>', tr, flags=re.S))
        if cells:
            rows.append({k: " ".join(re.sub(r"<[^>]+>", "", v).split()) for k, v in cells.items()})
    return rows


class PickupFeatureTest(TestCase):
    def setUp(self):
        self.store = make_pickup_store("본점", opens=8, closes=20, closed_weekday=0)
        bread = make_category("식빵·하드빵", "bread", display_order=1)
        self.walnut = make_product("호두 깜빠뉴", bread, price=4350, slug="walnut-campagne")
        self.loaf = make_product("우유 식빵", bread, price=3800, slug="milk-loaf")  # 한도 행 없음 → 기본 20개
        DailyCapacity.objects.create(store=self.store, product=self.walnut, daily_limit=12)

    def try_reserve(self, quantity, day, time, slug="walnut-campagne", store=None):
        with frozen_now(NOW):
            return reserve(self.client, store or self.store, slug, quantity, day, time)

    def assert_done(self, result, why):
        self.assertTrue(result["message"].startswith(DONE), f"{why}: 예약 완료여야 한다 — 화면 「{result['message']}」")

    def check_refused(self, quantity, day, time, message, why, slug="walnut-campagne", store=None):
        before = saved_counts()
        result = self.try_reserve(quantity, day, time, slug, store)
        self.assertEqual(result["message"], message, why)
        self.assertEqual(saved_counts(), before, f"{why}: 거절이면 예약 · 알림을 저장하지 않는다")

    def check_done(self, quantity, day, time, why, slug="walnut-campagne", store=None):
        before = saved_counts()
        result = self.try_reserve(quantity, day, time, slug, store)
        self.assert_done(result, why)
        after = saved_counts()
        self.assertEqual(
            (after["reservations"] - before["reservations"], after["notifications"] - before["notifications"]),
            (1, 1), f"{why}: 예약 1건 · 매장 알림 1건 저장")
        return result

    # 규칙을 모두 지킨 예약은 받고, 예약 1건과 매장 알림 1건을 저장한다
    def test_ok_valid_reservation_saves_one_reservation_and_one_notification(self):
        # E1: 12-02(수) 11:00, 2개, 그날 0 / 12 → 모든 규칙 통과 → 예약 완료
        result = self.check_done(2, "2026-12-02", "11:00", "E1 수요일 11:00 2개")
        self.assertEqual(saved_counts(), {"reservations": 1, "notifications": 1}, "처음 예약: 예약 1 · 알림 1")
        reservation = Reservation.objects.get()
        self.assertEqual(result["message"], f"예약 완료: 확인 번호 {reservation.confirmation_code}",
                         "화면의 확인 번호 = 저장된 예약의 확인 번호")
        self.assertRegex(reservation.confirmation_code, r"^P\d{5}$", "확인 번호 모양 P00001")
        self.assertEqual(reservation.quantity, 2, "저장된 수량")
        self.assertEqual(reservation.pickup_at, at("2026-12-02 11:00"), "저장된 픽업 일시(서울 시각)")
        self.assertEqual(reservation.notifications.count(), 1, "그 예약의 매장 알림 1건")

    # 픽업 시각은 영업시간 안, 마감 30분 전까지만 받는다
    def test_rp2_pickup_time_within_hours_until_30_minutes_before_close(self):
        # 마감 20:00 − 30분 = 19:30. 19:30 · 08:00 받음, 19:31 · 07:59 거절
        self.check_done(1, "2026-12-02", "19:30", "마감 30분 전 19:30(포함)")
        self.check_refused(1, "2026-12-02", "19:31", MSG_HOURS, "19:31은 마감 30분 전을 넘음")
        self.check_done(1, "2026-12-03", "08:00", "여는 시각 08:00(포함)")
        self.check_refused(1, "2026-12-03", "07:59", MSG_HOURS, "07:59는 여는 시각 전")
        self.check_refused(2, "2026-12-02", "19:45", MSG_HOURS, "E4 19:45")

    # 픽업은 지금부터 2시간 뒤부터 받는다
    def test_rp3_pickup_from_two_hours_after_now(self):
        # 지금 14:00 + 2시간 = 16:00. 16:00 받음(정확히 2시간 뒤 포함), 15:59 거절
        self.check_done(1, "2026-12-01", "16:00", "정확히 2시간 뒤 16:00")
        self.check_refused(1, "2026-12-01", "15:59", MSG_LEAD, "2시간보다 1분 이른 15:59")
        self.check_refused(2, "2026-12-01", "15:30", MSG_LEAD, "E5 15:30")

    # 픽업 날짜는 오늘부터 7일 이내만 받는다
    def test_rp4_pickup_date_within_seven_days(self):
        # 오늘 12-01 + 7일 = 12-08(화) 받음, 12-09(수) 거절. 어제 11-30도 거절
        self.check_done(1, "2026-12-08", "11:00", "7일째 12-08")
        self.check_refused(1, "2026-12-09", "11:00", MSG_DAYS, "8일째 12-09")
        self.check_refused(1, "2026-11-30", "11:00", MSG_DAYS, "어제 11-30")

    # 한 번에 1~10개만 받는다
    def test_rp5_quantity_one_to_ten(self):
        # 0 · 11 거절, 1 · 10 받음 (그날 1 + 10 = 11 ≤ 한도 12라 한도에 걸리지 않음)
        self.check_refused(0, "2026-12-02", "11:00", MSG_QTY, "0개")
        self.check_done(1, "2026-12-02", "11:00", "1개")
        self.check_done(10, "2026-12-02", "11:00", "10개")
        self.check_refused(11, "2026-12-02", "11:00", MSG_QTY, "E7 11개")

    # 같은 시각에 몰린 예약이 하루 한도를 넘으면 남은 수량을 안내하고 거절한다
    def test_rp6_same_time_over_limit_shows_remaining(self):
        # 한도 12, 같은 12-02 11:00에 10개 있음: 10 + 3 = 13 > 12 → 남은 12 − 10 = 2개 안내, 10 + 2 = 12 → 받음
        self.check_done(10, "2026-12-02", "11:00", "먼저 10개")
        self.check_refused(3, "2026-12-02", "11:00", msg_over(2), "같은 시각 10 + 3 = 13 > 12")
        self.check_done(2, "2026-12-02", "11:00", "같은 시각 10 + 2 = 12(한도를 딱 채움)")
        # 다 찬 뒤 1개: 12 + 1 > 12 → 남은 12 − 12 = 0개
        self.check_refused(1, "2026-12-02", "11:00", msg_over(0), "다 찬 뒤 12 + 1")

    # 여러 규칙을 함께 어기면 우선순위가 가장 높은 안내 하나만 보인다
    def test_prio_first_rule_in_priority_order_only(self):
        # 순서: 수량(RP5) → 날짜 범위(RP4) → 휴무(RP1) → 영업시간(RP2) → 2시간(RP3) → 한도(RP6)
        self.check_refused(11, "2026-12-09", "19:45", MSG_QTY, "11개 + 8일째 + 19:45 → 수량")
        self.check_refused(11, "2026-12-07", "11:00", MSG_QTY, "11개 + 월요일 → 수량")
        self.check_refused(2, "2026-12-14", "07:00", MSG_DAYS, "8일 넘은 월요일 + 07:00 → 날짜 범위")
        self.check_refused(2, "2026-12-01", "07:00", MSG_HOURS, "오늘 07:00(2시간 전이기도 함) → 영업시간")
        self.check_done(10, "2026-12-01", "18:00", "오늘 18:00에 10개로 한도를 거의 채움")
        self.check_refused(5, "2026-12-01", "15:00", MSG_LEAD, "오늘 15:00(2시간 전) 5개 → 2시간")
        self.check_refused(5, "2026-12-01", "18:00", msg_over(2), "같은 시각 10 + 5 > 12 → 한도")

    # 다른 날 · 다른 매장 · 다른 상품의 예약은 하루 한도에 세지 않는다(날짜는 서울 시각 기준)
    def test_other_reservations_of_other_day_store_product_not_counted(self):
        other_store = make_pickup_store("강남점", opens=8, closes=20, closed_weekday=0)
        DailyCapacity.objects.create(store=other_store, product=self.walnut, daily_limit=12)
        self.check_done(10, "2026-12-03", "11:00", "다른 날(12-03) 10개")
        self.check_done(10, "2026-12-02", "11:00", "다른 매장(강남점) 10개", store=other_store)
        self.check_done(10, "2026-12-02", "11:00", "다른 상품(우유 식빵) 10개", slug="milk-loaf")
        # 본점 · 호두 깜빠뉴 · 12-02 합계는 0 → 10개 받음, 이어서 3개는 10 + 3 > 12
        self.check_done(10, "2026-12-02", "11:00", "본점 깜빠뉴 12-02는 0개에서 시작")
        self.check_refused(3, "2026-12-02", "11:00", msg_over(2), "본점 깜빠뉴 12-02 합계만 센다")

    # 다른 날 · 다른 매장 · 다른 상품의 예약은 하루 한도에 세지 않는다(날짜는 서울 시각 기준)
    def test_other_next_day_morning_is_not_today_in_seoul(self):
        # 12-03 08:00 서울 = 12-02 23:00 UTC. 서울 날짜로는 12-03이라 12-02 한도에 세지 않는다
        self.check_done(10, "2026-12-03", "08:00", "12-03 08:00에 10개")
        self.check_done(10, "2026-12-02", "19:30", "12-02 19:30에 10개 — 12-02 합계 0 + 10 ≤ 12")
        self.check_done(2, "2026-12-03", "08:00", "12-03 같은 시각 10 + 2 = 12")

    # 한도를 정하지 않은 상품은 하루 20개까지 받는다
    def test_def_default_daily_limit_twenty(self):
        # 우유 식빵: 한도 행 없음 → RESERVATION_DEFAULT_DAILY_LIMIT 20. 10 + 10 = 20 받음, 20 + 1 → 남은 0개
        self.check_done(10, "2026-12-02", "11:00", "기본 한도 10개", slug="milk-loaf")
        self.check_done(10, "2026-12-02", "11:00", "기본 한도 10 + 10 = 20", slug="milk-loaf")
        self.check_refused(1, "2026-12-02", "11:00", msg_over(0), "기본 한도 20 + 1", slug="milk-loaf")

    # 예약 현황 표는 픽업 날짜 · 매장 · 상품별 합계와 한도를 보여 주고, 한도를 넘은 날은 「한도 초과」로 보인다
    def test_stat_status_table_totals_and_over_limit(self):
        self.check_done(10, "2026-12-02", "11:00", "12-02 11:00 10개")
        self.check_done(2, "2026-12-02", "11:00", "12-02 11:00 2개")
        self.check_done(3, "2026-12-04", "11:00", "12-04 우유 식빵 3개", slug="milk-loaf")
        # 예전에 받아 둔 한도 초과 데이터(시드처럼 직접 저장): 12-05 깜빠뉴 13개 > 12
        Reservation.objects.create(store=self.store, product=self.walnut, quantity=13,
                                   pickup_at=at("2026-12-05 11:00"), created_at=at(NOW))
        with frozen_now(NOW):
            html = self.client.get("/reservations/new/").content.decode("utf-8")
        rows = [(r["date"], r["store"], r["product"], r["total"], r["limit"], r["state"]) for r in status_rows(html)]
        label = "본점 (08:00~20:00, 월요일 휴무)"
        self.assertEqual(rows, [
            ("12-02(수)", label, "호두 깜빠뉴", "12개", "12개", "정상"),
            ("12-04(금)", label, "우유 식빵", "3개", "20개", "정상"),
            ("12-05(토)", label, "호두 깜빠뉴", "13개", "12개", "한도 초과"),
        ], "예약 현황 표: 10 + 2 = 12 ≤ 12 정상, 3 ≤ 20 정상, 13 > 12 한도 초과")
