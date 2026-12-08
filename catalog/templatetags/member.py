"""회원 할인 계산 — 화면(목록 · 상세 · 장바구니 · 주문 · 배너)이 함께 쓰는 한 곳.

    {% load member %}
    {{ product.price|member_price:member_tier|won }}
    {{ member_tier|discount_rate }}
"""

from django import template
from django.conf import settings

register = template.Library()


@register.filter
def discount_rate(tier):
    """회원 등급의 할인율(%)을 설정에서 읽는다. 설정 참조는 여기 한 곳."""
    return settings.MEMBER_DISCOUNT_RATES[tier]


@register.filter
def member_price(price, tier):
    """정가와 회원 등급으로 회원가(원)를 계산한다."""
    rate = discount_rate(tier)
    if rate == 0:
        return price  # 할인 없는 등급은 정가 그대로
    discounted = price * (100 - rate) // 100
    return discounted - discounted % 10  # 10원 미만 버림
