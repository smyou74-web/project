"""픽업 예약 화면(/reservations/new/): 예약 접수와 그 아래 「예약 현황」 표."""

import datetime

from django.conf import settings
from django.db.models import Sum
from django.shortcuts import render
from django.utils import timezone

from catalog.models import Product, Store

from .models import DailyCapacity, Notification, Reservation
from .status import daily_status

WEEKDAYS = "월화수목금토일"


def reservation_new(request):
    """픽업 예약 접수. 입력 해석 → 규칙 판단 → 저장과 알림을 이 함수가 차례로 한다."""
    stores = Store.objects.filter(is_open=True).select_related("pickup_setting").order_by("name")
    products = Product.objects.filter(is_active=True).select_related("category").order_by("category__display_order", "name")
    context = {"stores": stores, "products": products, "weekdays": WEEKDAYS, "form": request.POST}
    if request.method != "POST":
        tomorrow = timezone.localdate() + datetime.timedelta(days=1)
        context["form"] = {"pickup_date": tomorrow.isoformat(), "pickup_time": "11:00", "quantity": "1"}
        context["status"] = daily_status()
        return render(request, "reservations/new.html", context)

    # 1) 입력 해석
    try:
        store = Store.objects.select_related("pickup_setting").get(pk=int(request.POST["store"]), is_open=True)
        product = Product.objects.get(slug=request.POST["product"], is_active=True)
        quantity = int(request.POST["quantity"])
        pickup_date = datetime.date.fromisoformat(request.POST["pickup_date"])
        pickup_time = datetime.time.fromisoformat(request.POST["pickup_time"])
    except (KeyError, ValueError, Store.DoesNotExist, Product.DoesNotExist):
        context["error"] = "입력을 확인해 주세요(매장, 상품, 수량, 날짜, 시각)."
        context["status"] = daily_status()
        return render(request, "reservations/new.html", context, status=400)

    now = timezone.localtime()
    pickup_at = timezone.make_aware(datetime.datetime.combine(pickup_date, pickup_time))
    setting = store.pickup_setting
    message = None

    # 2) 규칙 판단 (확인하는 순서가 곧 메시지 우선순위다)
    if quantity < 1 or quantity > settings.RESERVATION_MAX_QUANTITY:
        message = f"한 번에 1~{settings.RESERVATION_MAX_QUANTITY}개까지 예약할 수 있습니다."
    elif pickup_date < now.date() or pickup_date > now.date() + datetime.timedelta(days=settings.RESERVATION_MAX_DAYS):
        message = f"픽업은 오늘부터 {settings.RESERVATION_MAX_DAYS}일 이내로만 예약할 수 있습니다."
    elif pickup_date.weekday() == setting.closed_weekday:  # 0 = 월요일, 매장 설정과 같은 체계
        message = f"선택한 날({WEEKDAYS[setting.closed_weekday]}요일)은 {store.name} 휴무일입니다."
    else:
        last_pickup = (
            datetime.datetime.combine(pickup_date, setting.closes)
            - datetime.timedelta(minutes=settings.RESERVATION_LAST_PICKUP_MINUTES)
        ).time()
        if pickup_time < setting.opens or pickup_time > last_pickup:
            message = f"픽업 시각은 {setting.opens:%H:%M}~{last_pickup:%H:%M} 사이여야 합니다."
        elif pickup_at < now + datetime.timedelta(hours=settings.RESERVATION_LEAD_HOURS):
            message = f"픽업은 지금부터 {settings.RESERVATION_LEAD_HOURS}시간 뒤부터 예약할 수 있습니다."
        else:
            capacity = DailyCapacity.objects.filter(store=store, product=product).first()
            daily_limit = capacity.daily_limit if capacity else settings.RESERVATION_DEFAULT_DAILY_LIMIT
            # 「그날」 = 서울 시각으로 픽업 날짜 0시부터 다음 날 0시 전까지(시각이 달라도 더한다)
            day_start = timezone.make_aware(datetime.datetime.combine(pickup_date, datetime.time.min))
            day_end = timezone.make_aware(datetime.datetime.combine(pickup_date + datetime.timedelta(days=1), datetime.time.min))
            already = (
                Reservation.objects.filter(
                    store=store, product=product, pickup_at__gte=day_start, pickup_at__lt=day_end
                ).aggregate(total=Sum("quantity"))["total"]
                or 0
            )
            if already + quantity > daily_limit:
                message = f"선택한 날의 예약 가능 수량을 넘었습니다(남은 수량 {max(daily_limit - already, 0)}개)."

    if message:
        context["error"] = message
        context["status"] = daily_status()
        return render(request, "reservations/new.html", context)

    # 3) 저장과 알림
    reservation = Reservation.objects.create(store=store, product=product, quantity=quantity, pickup_at=pickup_at, created_at=now)
    Notification.objects.create(
        reservation=reservation,
        created_at=now,
        message=f"[{store.name}] {timezone.localtime(pickup_at):%m/%d %H:%M} {product.name} {quantity}개 픽업 예약 ({reservation.confirmation_code})",
    )
    return render(request, "reservations/done.html", {"reservation": reservation, "status": daily_status()})
