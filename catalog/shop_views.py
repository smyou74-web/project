"""쇼핑 화면: 상품 상세, 회원 등급 선택, 장바구니, 주문."""

from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Order, OrderLine, Product
from .templatetags.member import member_price

TIERS = ("basic", "gold")


def product_detail(request, slug):
    product = get_object_or_404(Product, slug=slug, is_active=True)
    tier = request.session.get("member_tier", "basic")
    context = {
        "product": product,
        "member_price": member_price(product.price, tier),
        "show_member_price": tier != "basic",
        "ingredients": product.ingredients.order_by("name"),
        "open_stocks": product.stocks.filter(store__is_open=True).select_related("store").order_by("store__name"),
        "reviews": product.reviews.filter(is_hidden=False).order_by("-id"),
    }
    return render(request, "catalog/product_detail.html", context)


@require_POST
def set_tier(request):
    """머리글의 회원 등급 선택(실습용: 로그인 대신 세션에 등급을 둔다)."""
    tier = request.POST.get("tier")
    if tier in TIERS:
        request.session["member_tier"] = tier
    return redirect(request.POST.get("next") or "catalog:home")


@require_POST
def cart_add(request, slug):
    get_object_or_404(Product, slug=slug, is_active=True)
    try:
        quantity = max(1, min(int(request.POST.get("quantity", 1)), 99))
    except ValueError:
        quantity = 1
    cart = request.session.get("cart", {})
    cart[slug] = cart.get(slug, 0) + quantity
    request.session["cart"] = cart
    return redirect("catalog:cart")


@require_POST
def cart_clear(request):
    request.session["cart"] = {}
    return redirect("catalog:cart")


def cart_view(request):
    tier = request.session.get("member_tier", "basic")
    cart = request.session.get("cart", {})
    products = Product.objects.in_bulk(list(cart), field_name="slug")
    lines = []
    for slug, quantity in cart.items():
        product = products.get(slug)
        if product is None:
            continue
        unit_price = member_price(product.price, tier)
        lines.append({"product": product, "quantity": quantity, "unit_price": unit_price, "line_total": unit_price * quantity})
    context = {"lines": lines, "total": sum(line["line_total"] for line in lines)}
    return render(request, "catalog/cart.html", context)


@require_POST
def order_create(request):
    tier = request.session.get("member_tier", "basic")
    cart = request.session.get("cart", {})
    products = Product.objects.in_bulk(list(cart), field_name="slug")
    if not products:
        return redirect("catalog:cart")
    order = Order.objects.create(tier=tier, total=0)
    total = 0
    for slug, quantity in cart.items():
        product = products.get(slug)
        if product is None:
            continue
        unit_price = member_price(product.price, tier)
        line_total = unit_price * quantity
        OrderLine.objects.create(order=order, product=product, quantity=quantity, unit_price=unit_price, line_total=line_total)
        total += line_total
    order.total = total
    order.save(update_fields=["total"])
    request.session["cart"] = {}
    return redirect("catalog:order_complete", order_id=order.id)


def order_complete(request, order_id):
    order = get_object_or_404(Order, pk=order_id)
    return render(request, "catalog/order_complete.html", {"order": order, "lines": order.lines.select_related("product")})
