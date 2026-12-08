"""문제 3 픽업 예약 — 재현 테스트(고치기 전에는 실패가 정상, 고친 뒤 통과).

맞다고 보는 결과는 업무 규칙(docs/rules-3.md RP1 · RP6, 결정 테이블 E2 · E3 · E8 · E9)으로 정한 결과다.
지금 화면의 결과(월요일 예약 완료 · 한도를 넘긴 예약 완료)를 정답으로 옮겨 적지 않는다.
지금 = 2026-12-01(화) 14:00 서울 시각으로 고정한다.
"""

from django.test import TestCase

from catalog.tests.factories import make_category, make_product
from reservations.models import DailyCapacity
from reservations.tests.flow import frozen_now, make_pickup_store, reserve, saved_counts

NOW = "2026-12-01 14:00"  # 화요일
DONE = "예약 완료: 확인 번호 P"


def msg_over(left):
    return f"선택한 날의 예약 가능 수량을 넘었습니다(남은 수량 {left}개)."


class PickupProblemTest(TestCase):
    def setUp(self):
        self.store = make_pickup_store("본점", opens=8, closes=20, closed_weekday=0)  # 0 = 월요일
        bread = make_category("식빵·하드빵", "bread", display_order=1)
        self.walnut = make_product("호두 깜빠뉴", bread, price=4350, slug="walnut-campagne")
        DailyCapacity.objects.create(store=self.store, product=self.walnut, daily_limit=12)

    def try_reserve(self, quantity, day, time, store=None):
        with frozen_now(NOW):
            return reserve(self.client, store or self.store, "walnut-campagne", quantity, day, time)

    def check_refused(self, quantity, day, time, message, why, store=None):
        before = saved_counts()
        result = self.try_reserve(quantity, day, time, store)
        self.assertEqual(result["message"], message, why)
        self.assertEqual(saved_counts(), before, f"{why}: 거절이면 예약 · 알림을 저장하지 않는다")

    def check_done(self, quantity, day, time, why, store=None):
        before = saved_counts()
        result = self.try_reserve(quantity, day, time, store)
        self.assertTrue(result["message"].startswith(DONE), f"{why}: 예약 완료여야 한다 — 화면 「{result['message']}」")
        after = saved_counts()
        self.assertEqual(
            (after["reservations"] - before["reservations"], after["notifications"] - before["notifications"]),
            (1, 1), f"{why}: 예약 1건 · 매장 알림 1건 저장")

    # 휴무 요일에는 거절하고, 휴무가 아닌 요일에는 받는다
    def test_c1_monday_closed_is_refused(self):
        # E2: 12-07(월), 본점 휴무 0 = 월요일 → 휴무 안내, 저장 0건
        self.check_refused(2, "2026-12-07", "11:00", "선택한 날(월요일)은 본점 휴무일입니다.", "E2 월요일 11:00")

    # 휴무 요일에는 거절하고, 휴무가 아닌 요일에는 받는다
    def test_c1_sunday_open_is_accepted(self):
        # E3: 12-06(일)은 본점 휴무가 아니다 → 예약 완료
        self.check_done(2, "2026-12-06", "11:00", "E3 일요일 11:00")

    # 휴무 요일에는 거절하고, 휴무가 아닌 요일에는 받는다
    def test_c1_closed_rule_before_hours_rule(self):
        # 월요일 19:45: 휴무(RP1)가 영업시간(RP2)보다 먼저 → 휴무 안내
        self.check_refused(2, "2026-12-07", "19:45", "선택한 날(월요일)은 본점 휴무일입니다.", "월요일 19:45 → 휴무 먼저")

    # 휴무 요일에는 거절하고, 휴무가 아닌 요일에는 받는다
    def test_c1_store_closed_on_sunday(self):
        # 휴무 6 = 일요일인 매장: 12-06(일) 거절, 12-07(월) 받음
        sunday_store = make_pickup_store("강남점", opens=8, closes=20, closed_weekday=6)
        self.check_refused(2, "2026-12-06", "11:00", "선택한 날(일요일)은 강남점 휴무일입니다.", "일요일 휴무 매장의 일요일",
                           store=sunday_store)
        self.check_done(2, "2026-12-07", "11:00", "일요일 휴무 매장의 월요일", store=sunday_store)

    # 하루 한도는 시각이 달라도 그날 합계로 센다
    def test_c2_other_time_same_day_over_limit_is_refused(self):
        # E8: 12-02 11:00에 10개 → 12:00에 3개: 10 + 3 = 13 > 12 → 남은 12 − 10 = 2개 안내
        self.check_done(10, "2026-12-02", "11:00", "먼저 11:00에 10개")
        self.check_refused(3, "2026-12-02", "12:00", msg_over(2), "E8 같은 날 12:00에 3개")

    # 하루 한도는 시각이 달라도 그날 합계로 센다
    def test_c2_other_time_same_day_exact_limit_then_full(self):
        # E9: 10 + 2 = 12 → 받음. 이어서 다른 시각 1개: 12 + 1 > 12 → 남은 0개
        self.check_done(10, "2026-12-02", "11:00", "먼저 11:00에 10개")
        self.check_done(2, "2026-12-02", "12:00", "E9 같은 날 12:00에 2개(딱 12)")
        self.check_refused(1, "2026-12-02", "15:00", msg_over(0), "다 찬 날 15:00에 1개")

    # 하루 한도는 시각이 달라도 그날 합계로 센다
    def test_c2_seoul_day_from_opening_to_last_pickup(self):
        # 12-03 08:00(서울, UTC로는 12-02 23:00)과 12-03 19:30은 서울 날짜로 같은 날 → 10 + 3 > 12
        self.check_done(10, "2026-12-03", "08:00", "12-03 08:00에 10개")
        self.check_refused(3, "2026-12-03", "19:30", msg_over(2), "같은 서울 날짜 19:30에 3개")
