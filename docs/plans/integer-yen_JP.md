# 計画: お金を円の整数に

状態: **実装済み**（2026-12-23）、1.7.0 でリリース。`project_status_JP.md` §4 の項目 82、`bugs_JP.md` の #44。

## 問題

現在、お金には 3 つの異なる型がある:

| 列 | 現在の型 | 意味 |
|---|---|---|
| `products.price` | `Float`、**NULL 可** | 単価、税抜き |
| `cart.price`、`cart.total_price` | `Float` | 単価と行の価格、税抜き |
| `orders.total_price` | `Float` | 注文の合計、税込み |
| `orders_items.price` | `Float` | 単価、税込み |
| `ticket_types.price` | `Numeric(10, 2)` | 単価、税抜き |
| `payment.amount` | `Integer` | 請求した金額、税込み |
| `analytics.fact_sales_by_concert.revenue` | `BigInteger` | 円、税込み |

円には補助単位がなく、PayPal は JPY の小数を拒否する。現在動いているのは、`with_tax()` が `int` を返し、請求する
金額がすべてそれを通るから。それでも float は負債になる:

- **存在しえない価格を許す。** 商品のフォームは `step="0.01"` を受け付け、API は任意の `float > 0` を受け付けるので、
  ¥1,234.56 を保存できる。その税込みの価格は表示と購入手続きの時点で丸められ、それ以外では丸められない。
- **比較に回避策が要る。** `product_service` と `ticket_type_service` は、`Float` と `Numeric` の往復の結果が違うので
  `round(x, 2)` で価格を比較し、`audit.py` は `Decimal` を `float` に変換している。
- **float で集計したお金**（`company_total`、`line_total`、カートの合計）は、すべての値が整数である間だけ正確で、それを
  強制するものはない。
- **レビュアーが指摘する。** 決済に関わったことのある人ならすぐに気づく。

### 計画中に見つかった本当のバグ: 注文の明細と注文の合計の丸め方が違う

`checkout` は注文の合計のためにカートの **行** ごとに税を計算する（`with_tax(単価 × 数量)`）が、注文の明細には
**単価** に税をかけたもの（`with_tax(単価)`）を保存する。丸めの結果が違うと、この 2 つは一致しない:

| 単価（税抜き） | 数量 | 注文の合計 `with_tax(行)` | `with_tax(単価) × 数量` |
|---|---|---|---|
| ¥15 | 2 | ¥33 | ¥34 |
| ¥1,005 | 2 | ¥2,211 | ¥2,212 |

ファンには 1 列目の金額が請求されるが、マネージャーの注文ページ（`company_total`）と商品の売上（`line_total`）は 2 列目を
表示する。¥10 の倍数の価格では起きないので、シードのデータでは見えない。この移行はどちらの列も書き直すので、ついでに
直す。

## 判断

1. **お金の列はすべて円の `Integer` にする**（分析がすでにそうしているように、合計の列は `BigInteger`）。`Numeric` は
   使わない: 整数は正確で速く、PayPal の JPY が期待する形でもある。
2. **カタログの価格は税抜きのまま**（`products`、`ticket_types`、`cart`）。変えるのは型だけ。税込み価格の表示
   （総額表示）は、すでに表示の時点で行っている。
3. **丸めのルールは 1 つ、1 か所に: 行ごとに税、四捨五入**（現在の購入手続きの請求と同じ `with_tax(単価 × 数量)`）。
   `orders_items` に `line_total`（税込み、ファンがその行に払った金額）を加え、`company_total` と `line_total` はそこから
   集計する。`orders_items.price` は表示専用の税込みの単価として残す。
   - *今回は選ばない代案:* 注文ごとに 1 回税を計算する（インボイス制度のルール、請求書ごと・税率ごとに 1 回の端数処理）。
     ファンへの請求額が変わり、`tax` の列が必要になる。領収書や適格請求書を発行するなら価値がある。別の変更にする。
4. **API では円の整数でなければならない。** Pydantic の `int` に `gt=0`（無料の券種を許す券種は `ge=0`）と
   `le=MAX_PRICE_YEN`（¥10,000,000）を付け、価格 × カートの数量が列の範囲に十分収まるようにする。lax モードでは
   `1000.0` は引き続き受け付け、`1000.5` は 422 で拒否する — 小数の価格を送るクライアントには破壊的な変更だが、意図した
   もの。
5. **すでに保存されている小数のデータは四捨五入する。** その前に事前チェック（下記）で報告する。黙って切り捨てはしない。
6. **`products.price` を `NOT NULL` にし**、API がすでに求めている通り `CHECK (price > 0)` を付ける。`ticket_types` は
   `CHECK (price >= 0)` のまま。

## マイグレーション（3 つ、それぞれ 1 つの関心事）

デプロイの前に本番で実行する事前チェック（読み取り専用）:

```sql
SELECT 'products' AS t, count(*) FROM products WHERE price IS NULL OR price < 0.5 OR price <> round(price)
UNION ALL SELECT 'cart', count(*) FROM cart WHERE price <> round(price) OR total_price <> round(total_price)
UNION ALL SELECT 'orders', count(*) FROM orders WHERE total_price <> round(total_price)
UNION ALL SELECT 'orders_items', count(*) FROM orders_items WHERE price <> round(price)
UNION ALL SELECT 'ticket_types', count(*) FROM ticket_types WHERE price <> round(price);
```

すべて 0 → マイグレーションは値を変えない。0 でない → 先に行ごとに決める: 小数の値は四捨五入され、価格のない商品や
¥0 に丸まる商品は、`9e4a6c1f3d52` を適用する前に価格を決める必要がある。

1. `7c2e4a9d1b30`: すべての単価に `ALTER COLUMN … TYPE integer USING round(col::numeric)::integer`、`cart.total_price` と
   `orders.total_price` には `bigint`（Postgres の `numeric` に対する `round()` は 0 から遠い方への丸めで、正の金額では
   四捨五入と同じ。`numeric` へのキャストで float の丸めを避ける）。
2. `8d3f5b0e2c41`: `orders_items.line_total bigint` を追加し、`price × quantity` でバックフィルする。注文の明細が
   `total_price` と一致しない場合（丸めのバグ）、差を id 順で最後の明細に載せ、明細の合計が請求した金額と一致するように
   する。その補正で明細が負になる注文（明細と関係のない合計）は `price × quantity` のまま。その後 `SET NOT NULL`。
3. `9e4a6c1f3d52`: `products.price SET NOT NULL`、`chk_products_price CHECK (price > 0)` を追加。

ダウングレードは `Float` / `Numeric(10, 2)` に戻し（広げるだけなので失われるものはない）、`line_total` と新しい制約を
削除する。マイグレーションの往復と、データのテスト（`test_integer_yen_rounds_prices_and_backfills_line_totals`）で
確認する。

テーブルの書き直しは `ACCESS EXCLUSIVE` のロックを取るが、このデータ量ではミリ秒で終わるので、通常のデプロイの一部と
して実行する。

## コードの変更

**バックエンド**
- モデル: `Integer` の列、`OrderItem.line_total`。
- `utils/tax.py`: 整数の演算の `with_tax(amount: int) -> int`、`(amount * 110 + 50) // 100` で、float をまったく使わない。
  四捨五入のコメントは残す。
- `order_service.checkout`: `line_total = with_tax(item.total_price)`、`float()` なしの `Order.total_price = total_amount`。
- `order_service` のマネージャーのページ: `company_total = sum(item.line_total …)`。`product_service`: `line_total` を列から。
- `cart_service`: ロジックは変えない。値が int になる。
- `product_service`、`ticket_type_service`: `round(…, 2)` の比較と `float()` のキャストをやめる。何も `Decimal` を返さなく
  なったので、`audit.py` の `Decimal` の分岐も削除する。
- スキーマ: `price: int`、`total_price: int`、`company_total: int`、`line_total: int`、上記の `Field` の範囲付き。
- シード（`scripts/seed.py`、`seed_ja.py`）とベンチマークのシードは、すでに整数を使っている。

**フロントエンド**
- `ConsoleProductFormPage.vue`: `min="1" step="1"`（現在は `0.01`）、券種と同じに。
- `utils/tax.js`: 整数の形 `Math.floor((price * 110 + 50) / 100)` で、すべての整数でバックエンドと同じ結果になる。両側で
  実行する境界値の共通のテストの表を加える。
- `cart.js` の `lineTotal` はすでに行ごとに税を計算している — 変更なし。注文と売上のページは、掛け算ではなく API の
  `line_total` を読む。
- `OrderDetailsPage.vue`（ファンの注文）: 各行に `line_total` を表示する。ここも `price × qty` を掛けていて、¥33 の合計に
  対して ¥34 と表示していた。ファン向けの `Order.items` に `line_total` を加える。
- 新しいエラーメッセージはなし: フォームの `step="1"` が小数の価格を送る前に止め、422 も既存のフィールドのエラーで
  フィールドに表示される。

**ドキュメント**: `database-design_JP.md` §3.25（列の型と丸めのルール）、`api-spec_JP.md`（§0 のお金の規約とフィールドの
型）、アップグレードの注意（事前チェックの実行）付きの CHANGELOG、`bugs_JP.md` の #44。リリース後、モノレポの状況と
ロードマップの今後の作業から「金額を整数の円に」を外す。

## テスト（どれもこの変更の前のコードでは失敗する）

- `tests/unit/test_money.py`: `with_tax` の表（¥0、¥1、¥4、¥5、¥15、¥30、¥999、¥1,005、¥2,010、¥9,999,999）、フロント
  エンドの `money-and-labels.spec.js` と共有。`with_tax` は ¥200,000 までのすべての価格で以前の float の式と同じ。商品と
  券種のスキーマは `1000` と `1000.0` を受け付け、`1000.5`、`0.01`、`0`（商品）、負の値、上限を超える値を拒否する。金額は
  JSON の整数でシリアライズされる。
- `tests/integration/marketplace/test_integer_yen.py`: 購入手続きでの 2 × ¥15 が、注文、決済、`line_total` の合計、
  マネージャーの `company_total`、商品の売上、ファンの注文のすべてで ¥33。`PUT /products/update/{id}` での小数の価格は
  422。購入手続きの金額は JSON の整数。
- `tests/integration/test_migrations.py::test_integer_yen_rounds_prices_and_backfills_line_totals`: Float の ¥1,234.5 が
  ¥1,235 になる。列の型。一致しない注文の明細は合計に合わせて補正され、一致する注文はそのまま、古い注文は負にならない。
  ダウングレード。
- フロントエンドの `e2e/order-line-totals.spec.js`: 注文のページが行と合計に ¥33 を表示する。
- 実行したミューテーションのチェック: `price * quantity` での集計に戻すこと、`float` の価格を受け付けることでバック
  エンドのテストが失敗し、`price × qty` の表示で e2e が失敗する。
- テストでカバーしていないもの: `products.price` の `NOT NULL` による拒否（データベース自身のチェック）と、券種の
  ルートでの HTTP 経由の 422（スキーマのレベルでだけカバー）。

## ロールアウト

バックエンドの PR が 1 つ（マイグレーション + コード + テスト）、フロントエンドの PR が 1 つ（フォーム、`tax.js`、
`line_total`）で、マイナーバージョンとして一緒に、バックエンドから先にリリースする。その間もフロントエンドは新しい
バックエンドに対して動き続ける: 価格をすでに JS の数値として扱っており、`1000` と `1000.0` は同じ数値だから。

## 範囲外

- 注文ごとに 1 回の税計算（判断 3 の代案）と、税額を別に保存すること。
- 複数の通貨。
- 返金の金額（返金はまだモデル化していない）。
