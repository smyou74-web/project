# 원인 분석 1 — 상품 목록이 점점 느려진다

코드는 고치지 않았다. 요청 주소에서 뷰, 템플릿, 모델 순서로 읽었다.

## 1. 왜 느린가

### 코드 흐름

| 단계 | 위치 | 내용 |
|---|---|---|
| 주소 | `catalog/urls.py:9` | `products/` → `views.product_list` (서버 창 `[디버그]`의 뷰 이름과 같다) |
| 뷰 | `catalog/views.py:29` | `Product.objects.filter(is_active=True).order_by("category__display_order", "name")`. `select_related` · `prefetch_related`가 없다 |
| 뷰 | `catalog/views.py:33` | `?category=` 가 있으면 `get_object_or_404(Category, ...)`로 쿼리 1번 |
| 뷰 | `catalog/views.py:37` | `category_nav()`로 쿼리 1번(종류별 판매 중 상품 수) |
| 템플릿 | `templates/catalog/product_list.html:5` | `products\|length`가 상품 쿼리를 한 번 실행하고 결과를 담는다. 아래 `for`는 그 결과를 다시 쓴다 |
| 템플릿 | `product_list.html:17~28` | 상품 한 줄마다 아래 표의 호출이 일어난다 |
| 모델 | `catalog/models.py:51~72` | 위 호출이 모두 상품마다 새 쿼리를 낸다 |

### 상품 1개당 쿼리 5개

| 번호 | 템플릿 | 모델 | 쿼리 |
|---|---|---|---|
| ① | `product_list.html:20` `product.category.name` | 외래키 `Product.category`를 처음 읽을 때 | 1 |
| ② | `product_list.html:23` `product.ingredient_names` | `models.py:54` `self.ingredients.order_by("name")` | 1 |
| ③ | `product_list.html:24` `product.stock_total` | `models.py:62` `self.stocks.filter(...).aggregate(...)` | 1 |
| ④ | `product_list.html:27` `product.rating_summary` (class 조건) | `models.py:68` `self.reviews.filter(...).aggregate(...)` | 1 |
| ⑤ | `product_list.html:27` `product.rating_summary` (글자) | 같은 계산을 한 번 더 | 1 |
| 합계 | | | 5 |

⑤는 같은 칸에서 속성을 두 번 읽어서 생긴다. 속성은 값을 저장해 두지 않는다. `order_by` · `filter`가 붙은 쿼리는 `prefetch`가 있어도 그 결과를 쓰지 못하고 새로 묻는다.

### 코드에서 읽은 대로 계산한 쿼리 수 = 잰 숫자

고정 쿼리는 상품 목록 1번 + 종류 필터 `category_nav()` 1번 = 2번이다. 종류를 고르면 `get_object_or_404` 1번이 더 붙는다. 세션은 서명된 쿠키(`bakery/settings.py:31`)라 쿼리가 없다.

| 화면 | 식 | 계산 | 잰 숫자(`harness/results/1/measure-before.json`) |
|---|---|---|---|
| 케이크 | 20 × 5 + 3 | 103 | 103 ✔ |
| 식빵·하드빵 | 120 × 5 + 3 | 603 | 603 ✔ |
| 전체 | 600 × 5 + 2 | 3,002 | 3,002 ✔ |

세 숫자가 정확히 맞는다. 쿼리 수는 상품 수에 비례한다(상품 1개당 5개). 시간도 상품 수에 따라 늘어난다(74.4 → 419.0 → 2,065.5ms).

**원인:** 상품 목록 템플릿이 상품마다 종류 · 재료 · 재고 · 별점(2번)을 따로 물어서 N+1 쿼리가 된다. 뷰가 관련 데이터를 미리 가져오지 않고, 모델 속성이 상품마다 새 쿼리를 낸다.

## 2. 어떻게 고칠까 — 방법 두 가지

제약을 먼저 본다. 제약 1(페이지 나누기 금지) · 제약 2(화면 결과 저장 금지)가 있어서 페이지 나누기와 캐시는 쓰지 않는다. 두 방법 모두 쓰지 않는다.

### 방법 A — 뷰에서 DB가 미리 계산하고, 템플릿이 그 값을 읽는다

- `views.py`: `select_related("category")`와 재고 · 별점을 `annotate`(`Subquery` 또는 조건부 `Sum`/`Count`)로 만든다. 재료는 `prefetch_related`로 가져온다.
- `product_list.html`: `product.stock_total` · `product.rating_summary` 대신 annotate한 이름을 읽는다.
- 별점의 학교식 반올림(R5)과 「리뷰 없음」 처리는 템플릿이나 뷰에서 다시 구현해야 한다.
- 재고 · 별점 · 재료를 한 쿼리에 `annotate`로 묶으면 조인이 겹쳐 합이 부풀 수 있다. 부풀지 않게 하려면 `Subquery`가 필요하다.

| 평가 | 내용 |
|---|---|
| 바꾸는 파일 | 2개(`catalog/views.py` · `templates/catalog/product_list.html`) |
| 화면 값 | 같게 만들 수 있지만 R3 · R4 · R5 계산을 목록용으로 다시 써야 한다. 모델 속성에 같은 규칙이 남아 있어 규칙이 두 곳이 된다 |
| 위험 | 조인으로 합이 부풀거나 반올림이 어긋날 수 있다 |

### 방법 B — 뷰가 관련 데이터를 미리 가져오고, 모델 속성이 가져온 데이터로 계산한다

- `views.py`: `select_related("category")` + `prefetch_related("ingredients", Prefetch("stocks", queryset=Stock.objects.select_related("store")), "reviews")`.
- `models.py`: 세 속성이 `.order_by()` · `.filter()` · `.aggregate()` 대신 `.all()`로 읽고, 정렬 · 걸러내기 · 합계를 파이썬에서 한다. 규칙(가나다순, 영업 매장만, 숨김 제외, `ROUND_HALF_UP`)은 그대로 둔다.
- 템플릿은 바꾸지 않는다.

| 평가 | 내용 |
|---|---|
| 바꾸는 파일 | 2개(`catalog/views.py` · `catalog/models.py`) |
| 화면 값 | 템플릿과 규칙 코드의 계산식이 그대로라 화면 값이 같다. R3 · R4 · R5가 모델 한 곳에만 남는다 |
| 쿼리 수 | 상품 수와 무관하게 5~6개(상품 1 · 재료 1 · 재고 1 · 리뷰 1 · 종류 필터 1, 종류를 고르면 +1). 재현 기준 G1(8개 이하)을 만족한다 |
| 위험 | 모델 속성을 상세 화면도 쓴다(`product_detail.html:21` `rating_summary`). 영향은 아래 3번 |

### 추천: 방법 B

파일 수는 둘 다 2개로 같다. B를 추천하는 이유는 세 가지다.

1. **화면 값이 그대로다.** 템플릿과 규칙 계산식을 건드리지 않는다. A는 R5의 반올림 같은 계산을 새로 써야 해서 값이 달라질 위험이 있다.
2. **규칙이 한 곳에 있다.** R3 · R4 · R5가 모델에만 있고, 목록과 상세가 같은 계산을 쓴다.
3. **조인 합산 문제가 없다.** 재료 · 재고 · 리뷰를 각각 따로 가져와서 `Sum`이 부풀 일이 없다.

B의 약점은 `rating_summary`가 상세 화면에도 쓰여서 영향이 상세 화면까지 닿는 것이다. 그래서 상세 화면의 별점도 테스트로 지킨다.

B에서 조심할 점:
- 재료 가나다순은 `order_by("name")`(SQLite의 문자 코드 순서) 대신 파이썬 `sorted`로 한다. 한글 가나다순은 두 방법이 같다(추측: 완성형 한글의 코드 순서가 가나다순이다. 3단계 테스트가 확인한다).
- 미리 가져온 데이터가 없어도 속성이 돌아가야 한다(상세 화면). `.all()`은 미리 가져온 것이 있으면 그것을, 없으면 쿼리 1번으로 가져온다.
- 재고 · 리뷰를 미리 가져온 데이터는 요청마다 새로 읽는다. 요청 사이에 저장하지 않으므로 R7(다음 요청에 바로 반영)과 제약 2를 지킨다.
- 리뷰 · 재고는 600개 기준 각각 2천 건 안팎이다(`catalog/seeding.py:114~121`의 개수 분포에서 읽은 대략 값, 추측).

## 3. 고치면 어디까지 영향이 가나 (방법 B 기준)

### 바꿀 코드를 쓰는 곳

| 바꿀 코드 | 쓰는 곳 | 근거 |
|---|---|---|
| `views.product_list` 의 쿼리셋 | 상품 목록 `/products/` · `/products/?category=<slug>` | `catalog/urls.py:9` |
| `Product.ingredient_names` | 상품 목록의 「주요 재료」 칸만 | `product_list.html:23` (검색 결과 다른 곳 없음) |
| `Product.stock_total` | 상품 목록의 「재고(영업 매장)」 칸만 | `product_list.html:24` (다른 곳 없음) |
| `Product.rating_summary` | 상품 목록의 「평균 별점」 칸(2곳)과 **상품 상세의 리뷰 머리** | `product_list.html:27` · `product_detail.html:21` |

### 영향을 받는 화면 · 기능

| 화면 | 기능 | 지킬 기능 체크리스트 | 이유 |
|---|---|---|---|
| 상품 목록 | 판매 중인 상품만 보인다 · 정렬 · 종류 선택 | R1 · R2 | 뷰의 쿼리셋을 바꾼다 |
| 상품 목록 | 주요 재료 3개 + 「외 N개」 | R3 | `ingredient_names`를 바꾼다 |
| 상품 목록 | 영업 매장 재고, 0이면 「품절」 | R4 | `stock_total`을 바꾼다 |
| 상품 목록 | 별점 · 리뷰 수 · 「리뷰 없음」 | R5 | `rating_summary`를 바꾼다 |
| 상품 목록 | 상품명 → 상세 링크 | R6 | 템플릿은 그대로지만 같은 줄이라 같이 확인 |
| 상품 목록 | 재고 · 리뷰를 바꾸면 다음 요청에 바로 보인다 | R7 | 미리 가져오는 방식을 바꾸므로 예전 값이 남는지 확인 |
| 상품 목록 | 종류 이름 칸 · 종류 필터 개수 | **새 기능**(체크리스트에 없음) | `select_related("category")`를 추가하고 종류 필터는 `category_nav()` 그대로 둔다 |
| 상품 상세 | 리뷰 머리의 별점 · 리뷰 수 · 「리뷰 없음」 | **새 기능**(체크리스트에 없음) | `rating_summary`를 바꾼다(R5와 같은 규칙) |

체크리스트(`notes/keep-1.md`)에는 예시 한 줄뿐이다. 위 표의 「새 기능」 두 가지(목록의 종류 이름 칸, 상세의 리뷰 별점)가 체크리스트에 없으므로 ★ 줄로 더해야 한다.

### 건드리지 않는 곳

- 템플릿(`templates/catalog/product_list.html` · `product_detail.html`), `catalog/shop_views.py`, `catalog/context_processors.py`, `catalog/templatetags/*`
- 상품 목록의 회원가 칸은 문제 2의 대상이다. 읽기만 한다.
- `reservations/` — `reservations/views.py:21`이 이미 `select_related("category")`를 쓰고 있고 `Product`의 위 세 속성을 쓰지 않는다(grep 결과 없음).
- 검증 도구, 제공 테스트 도구, seed, `bakery/diagnostics.py`

## 4. 기록한 곳

- 검증 기준 `harness/CONTRACT-1.md` 「문제 기록」 · 「원인 분석 추천안」과 「영향 범위」 표의 앞 세 칸
