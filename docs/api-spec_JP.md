# API エンドポイント仕様 — フロントエンド連携ガイド

[English](api-spec.md) | 日本語

`../CLAUDE.md`、`architecture_JP.md`、`database-design_JP.md`、`project_status_JP.md`（同じ `docs/` フォルダ）と対になる
ドキュメントです。それらはシステムを説明するもので、このファイルは引き継ぎのための窓口です — バックエンドが現在
公開しているすべてのルートを、フロントエンドがそれを使うページごとにまとめているので、ページの一覧に沿って UI を
作り、その後セクションごとに実際のエンドポイントにつなぎ込めます。

`app/router/` と `app/schema/` の実際のルート／スキーマ定義から生成したもの（手で書き写したものではない）なので、
以下のメソッド／パス／パラメータ名はコードと正確に一致します。すべてのルートが `response_model` を宣言しており、
レスポンスのすべてのフィールドは常に返されます（値がなければ `null`）。「フロントエンドでは未使用」と記したルートは、
ルーターのソースにも同じコメントがあります。

機械可読な版はリポジトリのルートの `openapi.json` で、フロントエンドはここから型を生成します。ルートやスキーマを
変えたら `make openapi` を実行してファイルをコミットしてください。古いままだとユニットテストが失敗します。

## 0. 規約

**ベース URL。** グローバルなプレフィックスはない — 以下のすべてのパスはアプリのルートにマウントされている
（`main.py` は `prefix=` なしで `app.include_router(...)` を行う）。対話的なドキュメントは `/docs`（同じルート定義から
自動生成される Swagger UI）と `/redoc` で提供される — サーバーが動いていれば正確なスキーマを実際に確認するのに便利で、
このファイルはサーバーがない状態や動かす前に UI を計画するためのもの。

**認証。** JWT の Bearer トークン。`POST /account/login`（§1 を参照）で取得し、以下で 🔒 の付いたすべてのエンドポイント
で `Authorization: Bearer <access_token>` として送る — アクセストークンの保存と付与はフロントエンドの責任である。
**リフレッシュトークン** は違う: ログインと `/account/refresh` はそれを `refresh_token` という名前の
`httponly; secure; samesite=none` の Cookie として設定するので、フロントエンドがそれを見ることはなく、ローテーション
するには認証情報を含めて（`fetch(..., {credentials: "include"})` / `withCredentials`）`/account/refresh` を呼ばなければ
ならない。🔒 のエンドポイントへのリクエストで、トークンがない／不正／期限切れなら `401`、トークンは有効だがルートの
権限がなければ `403`（認証の凡例を参照）。ルートの入口（`require(Permission.X)`、`app/authz`）は、呼び出し元が *どこかの*
事務所でその権限を持つことだけをチェックする — サービスは、マネージャーが自分の事務所のリソースの外で操作した場合に
さらに 403 を返す（エンドポイントごとに「事務所スコープあり」と記載）。

**認証の凡例**（`app/authz`）。各ルートは 1 つの権限を要求し、その見出しに権限名を書く。
`tests/unit/test_route_permissions.py` が、すべてのルートの入口を表と照らし合わせ、このファイルがそれを書いていること、
この節の表が `app/authz/roles.py` と一致することを確認する。
- 🔓 — 認証不要（公開）
- 🔒 fan — 認証済みの任意のユーザー（`get_current_user`）。ルートは呼び出し元自身のデータに対して動く
- 🔒 `<permission>` — 呼び出し元がそれを持っていなければならない。事務所の権限はリソースの事務所に対しても確認する
  （「事務所スコープあり」）: マネージャーは自分の事務所に対してだけ操作できる。事務所のないマネージャーは `403`
  `no_company`、無効化された事務所のマネージャーは `403` `company_inactive`。`/companies/me` のルートは呼び出し元自身の
  事務所に対して動くので、管理者はそこで `403` `no_company` になり、代わりに `/admin/companies/{id}` を使う。

誰が何を持つか（`plans/rbac-redesign_JP.md` §3.4）。マネージャーの列はその `company_role`。`GET /profile/me` が
サインインしているアカウントの一覧を返すので、フロントエンドはロールを比べるのではなく
`permissions.includes("buyer.read")` を確認する:

| Permission | owner | editor | viewer | admin |
|---|---|---|---|---|
| `console.read` | ✅ | ✅ | ✅ | ✅ |
| `buyer.read` | ✅ | ✅ | ❌ | ✅ |
| `talent.manage` | ✅ | ✅ | ❌ | ✅ |
| `event.manage` | ✅ | ✅ | ❌ | ✅ |
| `lottery.draw` | ✅ | ✅ | ❌ | ✅ |
| `product.manage` | ✅ | ✅ | ❌ | ✅ |
| `order.fulfil` | ✅ | ✅ | ❌ | ✅ |
| `members.manage` | ✅ | ❌ | ❌ | ✅ |
| `audit.read` | ✅ | ❌ | ❌ | ✅ |
| `lookup.manage` | ✅ | ✅ | ❌ | ✅ |
| `platform.companies` | ❌ | ❌ | ❌ | ✅ |
| `platform.users` | ❌ | ❌ | ❌ | ✅ |
| `platform.catalog` | ❌ | ❌ | ❌ | ✅ |
| `platform.tickets` | ❌ | ❌ | ❌ | ✅ |
| `platform.orders` | ❌ | ❌ | ❌ | ✅ |

**エラーの形。** すべてのエラーボディは `{"detail": ..., "code": "<snake_case>"}`。
- `detail` は人間が読める英語の文字列 — ただしリクエスト検証による `422` の場合は、FastAPI の `{loc, msg, type}` の
  フィールドエラーのリストになる。せいぜい補足のテキストとして表示し、解析はしないこと。
- `code` は安定している: UI ではこれで分岐（し、翻訳）する。一覧にないコードが後で追加されることもある —
  その場合はステータスコードにフォールバックすること。
- 権限がないことによる `403` `forbidden` には `permission`（呼び出し元に必要だった権限）が加わる。例:
  `{"detail": "Missing permission: buyer.read", "code": "forbidden", "permission": "buyer.read"}`。ルートの入口が
  拒否しても、サービスが拒否しても付く。権限は持っているマネージャーが他の事務所（またはプラットフォーム）のリソースに
  触れた場合は、代わりに `other_company` で `permission` は付かない。それ以外の 403（`no_company`、`company_inactive`、
  `fan_only_purchase` など）にも付かない。

| コード | ステータス | 発生する場面 |
|---|---|---|
| `not_authenticated` | 401 | アクセストークンがない、不正、期限切れ、またはそのユーザーがもう存在しないか無効化されている |
| `invalid_credentials` | 401 | `POST /account/login`: メールアドレスまたはパスワードが違う、または無効化されたアカウント |
| `too_many_login_attempts` | 429 | `POST /account/login`: このメールアドレスで 15 分以内に 5 回失敗した |
| `too_many_reset_requests` | 429 | `POST /profile/forgot-password`: このメールアドレスで 1 時間に 3 回を超えて依頼した |
| `invalid_refresh_token` | 401 | `POST /account/refresh`: Cookie がない、期限切れ、または失効済み |
| `invalid_token` | 400 / 401 | メール認証のリンク（400）またはパスワードリセットのトークン（401）が不正、期限切れ、または使用済み |
| `incorrect_password` | 400 | `PUT /profile/change-password`: 現在のパスワードが違う |
| `email_taken` | 400 | 既存のメールアドレスでの登録／マネージャーの作成 |
| `already_verified` | 409 | 認証済みのアカウントでの `GET /account/verify` |
| `forbidden` | 403 | 呼び出し元が持たない権限（`permission` に書く） |
| `other_company` | 403 | マネージャーが、持っている権限で他の事務所のリソース、またはプラットフォームのリソース（所有者のない商品）に触れた |
| `no_company` | 403 | 事務所に紐付いていないマネージャーのアカウントがスタッフ用のルートを呼んだ、または管理者が `/companies/me` のルートを呼んだ |
| `company_inactive` | 403 / 409 | 無効化された事務所のマネージャーがスタッフ用のルートを呼んだ（403）。無効化された事務所への招待、またはその招待の再送（409） |
| `last_owner` | 409 | 事務所に他の有効なメンバーか有効な招待がある間、またはそのオーナーが別のロールで残る場合に、事務所の最後の有効なオーナーを失わせる変更（ロールの変更、削除、無効化、昇格／降格、`DELETE /profile/delete`） |
| `invitation_invalid` | 400 | `/invitations/preview` または `/invitations/accept`: トークンが不明、期限切れ、取り消し済み、使用済み、または事務所が無効化された |
| `invitation_pending` | 409 | その事務所への有効な招待がすでにあるメールアドレスを招待した: そちらを再送する |
| `email_in_use` | 409 | `POST /invitations/accept`: 招待されたメールアドレスのアカウントがすでにある |
| `cannot_change_self` | 400 | `PATCH /admin/users/{id}`: 管理者が自分自身を降格または無効化しようとした |
| `not_company_staff` | 400 | `PATCH /admin/users/{id}`: 事務所に属していないアカウントへの `company_role` |
| `company_not_empty` | 409 | `DELETE /management_companies/delete/{id}`: 事務所にまだ公演、アイドル、グループ、マネージャーがある |
| `fan_only_purchase` | 403 | マネージャーまたは管理者が購入、カートへの追加、抽選への参加を試みた |
| `not_found` | 404 | 要求されたリソースが存在しない（または呼び出し元のものではない） |
| `validation_error` | 422 | リクエストのボディ／クエリ／パスの検証に失敗した |
| `rate_limited` | 429 | リクエストが多すぎる。`detail` に何秒待てばよいかが書かれている |
| `server_busy` | 503 | すべてのルート: 空き枠がないままサーバーが 10 秒待たせた（アクセスの急増）。`Retry-After` 秒後に再試行する |
| `method_not_allowed` | 405 | HTTP メソッドが違う |
| `internal_error` | 500 | 予期しないサーバーエラー（サーバー側でログに出力）。読み取りは再試行しても安全 |
| `invalid_image` | 400 | 画像のアップロードが拒否された: 未対応の形式、5 MB 超過、またはストレージの設定ミス |
| `insufficient_stock` | 400 | カートへの追加または注文の購入手続き: 在庫が足りない |
| `product_unavailable` | 400 | 注文の購入手続き: カートに入れた後で無効化された商品がある |
| `category_in_use` | 400 | 商品が残っているカテゴリの削除（管理者） |
| `payment_gateway_unavailable` | 502 | `paypal` の購入手続き（注文／チケット）: PayPal に接続できない、または拒否された。何も作られない |
| `payment_in_progress` | 409 | 同じ注文、チケット、公演に対する前の PayPal の決済にまだ答えがない: もう一度支払おうとしたとき、またはキャンセルしようとしたとき。ファンにもう一度支払わせないこと。数分で決着する |
| `payment_not_approved` | 409 | ファンが PayPal で承認する前の `POST /payment/paypal/capture/{pg_order_id}`。課金されていない |
| `cart_empty` | 404 | 空のカートでの `POST /order/checkout` |
| `address_not_found` | 404 | 存在しない配送先住所での購入手続き |
| `amount_mismatch` | 400 | 購入手続きの `amount` が現在の合計と一致しない（価格が変わった — 再取得すること） |
| `unsupported_gateway` | 400 | 未知の `gateway` の値 |
| `resale_cap_exceeded` | 400 | ファンごとに 1 つの商品を 3 個より多く |
| `duplicate_idempotency_key` | 409 | 使用済みの `idempotency_key` で購入手続きを再試行した（二重送信） |
| `ticket_type_not_found` | 404 | 存在しない券種での `POST /tickets/checkout` |
| `wrong_sale_method` | 400 | 抽選のティアを直接購入した、または一般販売のティアに順位を付けた |
| `not_on_sale` | 400 | 現在の時刻をカバーする open な一般販売キャンペーンがない、または公演が始まったかキャンセルされた |
| `sold_out` | 400 | そのティアに残りの席がない |
| `duplicate_concert_ticket` | 400 | ファンがこの公演の有効なチケットをすでに持っている |
| `lottery_entry_unresolved` | 400 | その公演の pending または当選した抽選の応募があるため、一般販売での購入がブロックされた |
| `ticket_not_found` | 404 | 存在しない、または呼び出し元のものではない当選チケットの支払い |
| `ticket_not_payable` | 400 | そのチケットは未払いの抽選当選チケットではない |
| `payment_deadline_passed` | 400 | 抽選当選の支払い期限が過ぎた。チケットは失効済み |
| `concert_closed` | 400 | 公演が始まったかキャンセルされた後に、当選分を支払う、または抽選を実行する（マネージャー） |
| `ranking_locked` | 400 | 受付終了後に抽選の順位を変更しようとした |
| `no_lottery_campaign` | 404 | 抽選キャンペーンのないティアに順位を付けた |
| `entries_not_open` | 400 | 受付期間の開始前に順位付けまたは応募をした |
| `entries_closed` | 400 | 受付期間の終了後、または開演後に応募した |
| `campaign_not_open` | 400 | すでに抽選済みのキャンペーンに応募した |
| `campaign_cancelled` | 400 | キャンセルされたキャンペーンまたは公演に応募した |
| `tier_already_applied` | 400 | ファンがすでに応募した、順位付けしたティアを削除しようとした |
| `duplicate_ranked_tier` | 400 | 1 つの順位付けに同じティアが 2 回 |
| `lottery_preference_required` | 400 | ファンが順位を付けていないティアに応募した |
| `lottery_entry_cap_exceeded` | 400 | このキャンペーンにはすでに応募済み |
| `no_open_campaigns` / `entries_not_ended` | 400 | 抽選の実行が早すぎる、または抽選するものがない（マネージャー） |
| `order_cancelled` / `invalid_shipping_transition` | 400 | 現在のステータスからは発送ステータスの変更が許されない（マネージャー／管理者） |
| `order_not_paid` | 400 | `confirmed` でない注文の発送 — 例: まだキャプチャされていない PayPal の注文（マネージャー／管理者） |
| `bad_request` / `conflict` / `rule_violation` | 400 / 409 / 400 | 汎用的なフォールバック。主にマネージャー／管理者のフォームのチェック — `detail` を表示する |
| その他のトリガーのコード | 400 | `ticket_type_concert_mismatch`、`product_detail_kind_conflict`、`concert_capacity_exceeded`、`duplicate_ticket_type`（マネージャー／管理者のフォーム） |

**空の結果は決してエラーではない。** すべてのリストのエンドポイントは、一覧にするものがなければ `200 []` を返し、
ページのエンドポイント（`/products/store-page`、`/concerts/events-page`、`/idols/members-page`、`/groups/groups-page`）は
空のリストを持つオブジェクトを返す。空のカートでの `GET /cart/see_cart` は `{"items": [], "total_price": 0}` を返す。
`404` は常に、特定のリソースが存在しないことを意味する。

**お金は円の整数。** すべての価格と金額は円の JSON の整数（`1000` であり、`1000.0` ではない）。カタログの価格（商品、
券種、カートの行）は税抜き、注文の合計、注文の明細の価格、`line_total`、決済、分析の売上は税込み。リクエストの `price` は
整数でなければならない（`1000.0` は受け付け、`1000.5` は `422`）、最大 ¥10,000,000。税は 10 % で、行ごとに四捨五入する
（`with_tax(単価 × 数量)`）。

エラーではない決済の結果: 拒否されたモック決済は、注文またはチケットの `status: "cancelled"` とともに **200** を返す。
PayPal の購入手続きは `status: "pending"` とともに **200** を返す。

いくつかのエンドポイントは、単純な操作（削除、パスワードの変更）の成功時に、リソースそのものではなく
`{"msg": "<message>"}` を返す — フロントエンドがレスポンスから楽観的に更新できるか、再取得しなければならないかに
影響するので、以下でエンドポイントごとに明記している。

**ページネーション。** いくつかのエンドポイントは `page`/`limit` のクエリパラメータを取り、
`{"page", "limit", "count", "data"}` を返す: `GET /products/pagination`、`GET /products/filter`、そしてマネージャー側の
`GET /order/manager-orders-page`、`GET /products/{id}/sales`、`GET /tickets/concert/{id}/sales`。`count` は、すべてのページをまたぐ該当行の合計で、
どのページでも同じ値なので、最後のページは `ceil(count / limit)`。それ以外のすべてのリストのエンドポイントは、ページネーションなしでコレクション全体を
返す。

**ページのエンドポイント。** 多くの画面には、そのページに必要なものをすべて 1 回のレスポンスで返す `*-page` または
`/{id}/detail` のエンドポイントが 1 つある（例: `GET /products/store-page`、`GET /concerts/{id}/detail`）。これらは
Redis でキャッシュされている（TTL 5 分、書き込み時に無効化）ので、以下のリソースごとの CRUD の読み取りをつなぎ
合わせるよりも、これらを優先すること。`manager-*-page` の読み取りは `console.read` が必要で、**サーバー側で事務所に
スコープされている**: マネージャーは常に自分の事務所の行だけを受け取り、`company_id` を渡して事務所を選べるのは
管理者だけである。所有者のない商品（アルバム／グッズの詳細なし）はプラットフォームのもの: 見られるのは管理者だけで、
選んだ事務所と一緒に表示される。フロントエンドがそれらを事務所でフィルタする必要はない。

**画像のアップロード。** `POST /idols/add` と `POST /products/add_product` は JSON ではなく `multipart/form-data` で
ある — この一覧の他のすべての書き込み系エンドポイントは JSON。正確なフォームのフィールドは §3（`Idols`）と §5
（`Products`）を参照。アップロードされた画像は、バックエンドのデプロイ設定に応じて、`LOCAL_UPLOAD_URL_PREFIX` が
解決する先（デフォルト `/uploads/...`）か、本物の S3／CDN の URL から配信される — どちらにしても、レスポンスの
`image_url`/`profile_image_url` はそのまま使える `<img src>` である。

**レート制限。** ほとんどのエンドポイントは、ティアポリシー（`architecture_JP.md` §3）によって IP ごとまたはユーザー
ごとにレート制限されている: 認証とお金／在庫の書き込みは厳しく（3〜10/分）、ポーリングされる読み取りはゆるい
（最大 60/分）。`429` は間隔をあけろという意味で、バグではない。その `detail` に何秒待てばよいかが書かれている。
以下では網羅的には挙げていない — 再試行／バックオフの戦略に特定の上限が関係する場合は、各ルートの
`rate_limit(...)` の依存性を参照すること。

## 1. フロントエンドのページ構成の提案

利用者ごとにまとめた、出発点としてのページの一覧と、それぞれが使うエンドポイントのセクション。規定ではない —
バックエンドが現在実際にサポートしているものにきれいに対応する形にすぎず、すべてのエンドポイントがつなぎ込まれる
前に UI の骨組みを作れるようにするためのもの。

**公開（ログイン不要）:**
- ホーム／ランディング — アイドル、グループ、今後の公演のハイライト（§3、§4）
- メンバーページ／アイドルのプロフィール — `GET /idols/members-page`、`GET /idols/{id}/detail`（§3）
- グループページ／グループのプロフィール — `GET /groups/groups-page`、`GET /groups/{id}/detail`（§3）
- イベントページ／公演の詳細 — `GET /concerts/events-page`、`GET /concerts/{id}/detail`（§4。詳細ページは、サインイン
  しているファン自身のチケット／抽選の状態も持つ）
- ストア + 商品の詳細 — `GET /products/store-page`、`GET /products/{id}/detail`（§5）
- お問い合わせページ — §8 `Inquiries`（FAQ の即時回答、その後フォーム）
- ログイン／登録／メール認証／パスワード忘れ／パスワードリセット — §2
- 招待の受諾 — `/invite/accept?token=…`、招待メールのリンク（§2 `Invitations`）

**ファン（ログイン済み、任意のロール）:**
- マイプロフィール — §2 `Profile`
- カート — §6 `Cart`
- 購入手続き — §6 `Order`（`/checkout`）、`Shipping Addresses`、`Payment`
- 注文履歴（一覧 + 詳細 + 発送ステータス）— §6 `Order`
- 支払い状況 — §6 `Payment`
- マイチケット — §4 `Tickets`（`/mine`）
- 抽選: キャンペーンへの応募、券種の希望の順位付け、自分の応募の確認、当選チケットの支払い — §4
  `Lottery Campaigns`、`Lottery Preferences`、`Lottery Entries`、`Tickets`
- 一般販売チケットの購入 — §4 `Tickets`（`/checkout`）、一般販売キャンペーンが open な間
- 通知 — §7

**マネージャー（自分の事務所のアイドル／グループ／公演／商品）:**
- マネージャーのダッシュボード — 以下のセクションへの入り口で、自分の `company_id` にスコープされる
- アイドル／グループ／ポジション／メンバーカラーの管理 — §3（作成／編集。カラーの削除は管理者専用）
- 公演、券種、出演者の割り当て、抽選と一般販売のキャンペーンの管理 — §4。公演の抽選の実行
  （`PUT /concerts/lottery-draw/{id}`）と結果の確認
- 発送待ちの注文 — `GET /order/manager-orders-page`、`PATCH /order/{order_id}/ship`（§6）
- 商品、アルバムの詳細、グッズの詳細、ジャンルの割り当ての管理 — §5（商品画像のアップロード／置き換え、更新、削除は
  事務所スコープあり — `Products` の下の 403 に関する注記を参照）
- チーム（オーナーのみ）— メンバーと招待、§2 `Company team`。アクティビティ、§2 `Audit log`

**管理者（サイト全体）:**
- 事務所の管理 — §2 `Management Companies`
- カテゴリ、ジャンル（削除）、会場の管理 — §5、§4
- ユーザー — 検索、無効化、マネージャーの事務所ロールの変更、管理者への昇格／ファンへの降格（§2 `Admin users`）
- 事務所の最初のオーナーの招待と、任意の事務所の招待の管理 — §2 `Admin users`
- 監査ログ — §2 `Audit log`（`/admin/audit`）
- チケットの手動発行／編集／削除 — §4 `Tickets`（サポート／テスト用のツール。通常のチケットは抽選または一般販売の
  購入から生まれる）
- 注文の発送ステータスの更新 — §6 `Order`（`/update_shipping_status`）
- 任意のメンバーカラー／ジャンル／ポジション／会場／事務所の削除 — スタッフが作成／更新できるもの（`lookup.manage`）
  でも、削除は一律に管理者専用（`platform.catalog`）

---

## 2. アカウントとプロフィール

### `POST /account/register` 🔓
新しいユーザーアカウントを作成する（ロールのデフォルトは `fan` — 呼び出し元が自分で `manager`/`admin` を割り当てる
手段はここにはない）。
- リクエスト（JSON — `UserCreate`）: `name`（str）、`email`（str、検証済みのメールアドレス）、`password`（str、
  6〜128 文字）
- レスポンス（`UserOut`）: `id`、`name`、`email`、`role`（`"admin"|"manager"|"fan"` — ここでは常に `"fan"`）、
  `company_id`（uuid、nullable — ここでは常に `null`）、`is_active`、`is_admin`、`is_verified`、`created_at`、
  `updated_at`
- UI: 登録ページ

### `POST /account/login` 🔓
OAuth2 のパスワードグラント — すべての 🔒 エンドポイントのためのトークンの入手元。
- リクエスト: `application/x-www-form-urlencoded`（JSON ではなく OAuth2 のフォーム）— `username`（このフィールドに
  ユーザーの **メールアドレス** を送る）、`password`
- レスポンス（`AccessTokenRead`）: `access_token` と、`refresh_token` の Cookie（httponly。ボディには決して含めない）
- UI: ログインページ。レート制限あり（10/分/IP）。加えて、メールアドレスごとに 15 分あたり 5 回の失敗まで:
  それ以降は、期間が終わるまで、正しいパスワードでもそのメールアドレスのログインはすべて 429
  `too_many_login_attempts` を返す。「しばらくしてからもう一度お試しください」と表示する。

### `POST /account/refresh` 🔓
リフレッシュトークンを新しいアクセストークンと交換する。
- リクエスト: ボディなし。リフレッシュトークンは Cookie から読むので、credentials 付きで送る
- レスポンス（`SessionRenewedRead`）: `msg`、`access_token` と、新しい `refresh_token` の Cookie
- UI: アクセストークンの期限切れ時のバックグラウンドでの呼び出しで、ユーザー向けの画面ではない

### `POST /account/verify-request` 🔒 fan
現在のユーザーにメール認証のリンクを送る／再送する。
- リクエスト: なし
- レスポンス（`MessageResponse`）: `msg`
- UI: 「認証メールを再送」ボタン（例:「メールアドレスを認証してください」のバナー上）

### `GET /account/verify` 🔓
認証リンクのトークンでメールアドレスを確認する。
- リクエスト: クエリパラメータ `token`（str）
- レスポンス: `{"msg": "Email verified successfully"}`
- エラー: `400`（不正または期限切れのトークン、またはトークンのユーザーがもう存在しない）、`409`（アカウントは
  すでに認証済み）
- UI: 認証メールのリンクが開くランディングページ

### `GET /profile/me` 🔒 fan
- レスポンス（`MeOut`）: 登録のレスポンス（`UserOut`、`role`、`company_id`、`company_role` を含む）に加えて:
  - `company`: 事務所のあるマネージャーなら `{"id", "name", "role", "is_active"}`、それ以外は `null`。`role` は
    事務所のロール。`is_active: false` は事務所が無効化されていることを表す
  - `permissions`: アカウントが今できること、表（§0）の順で: 管理者はすべての権限、マネージャーは事務所のロールの
    権限、ファンと無効化された事務所のマネージャーは `[]`
- スタッフ用のページ、メニュー、ボタンの表示は `role` ではなく `permissions` で決める（例: `buyer.read` がなければ
  注文のメニューを出さない）。`role` は引き続きアカウントの種類を表す（購入できるのはファンだけ）
- UI: プロフィールページ、ヘッダーのユーザーメニュー、ルートガード

### `PUT /profile/change-password` 🔒 fan
- リクエスト（`ChangePasswordRequest`）: `old_password`（str）、`new_password`（str、6〜128 文字）
- レスポンス（`SessionRenewedRead`）: `msg`、`access_token` と新しい `refresh_token` の Cookie —
  `POST /account/refresh` と同じ。変更前に発行されたリフレッシュトークンはすべて失効するので、呼び出し元はこの
  リクエストを credentials 付きで送り（Cookie を受け取るため）、返されたアクセストークンに切り替える必要がある。
  そうしないと、現在のアクセストークンの期限が切れた時点でログアウトされる。未使用のパスワードリセットのリンクも
  無効になる
- エラー: `400` `incorrect_password`（何も変わらず、セッションは有効なまま）
- UI: アカウント設定

### `POST /profile/forgot-password` 🔓
- リクエスト（`ForgotPasswordRequest`）: `email`
- レスポンス: `{"msg": "reset link sent successfully"}`
- UI:「パスワードをお忘れですか？」のフロー、ステップ 1。メールアドレスごとに 1 時間あたり 3 回までで、それを
  超えると 429 `too_many_reset_requests`。さらに IP ごとに毎分 8 回まで（429 `rate_limited`）。

### `POST /profile/set-password` 🔓
メールで送られたリンクのトークンを使ってパスワードリセットを完了する。
- リクエスト（`SetPasswordRequest`）: `token`（str）、`new_password`（str、6〜128 文字）
- レスポンス: `{"msg": "password changed successfully"}`。すべてのリフレッシュトークンが失効する
- エラー: トークンが不正、期限切れ、**または使用済み**のときは `401` `invalid_token`: リンクは、パスワードが発行時の
  ままの間だけ使える。この変更より前にメールで送られたリンクも拒否される。アカウントがもう存在しなければ `404`
- UI:「パスワードをお忘れですか？」のフロー、ステップ 2（リンクの遷移先）。`401` のときは新しいリンクの送信を促す

### `POST /profile/make-admin` 🔒 `platform.users` — 非推奨
`{"role": "admin"}` で `PATCH /admin/users/{id}` を使う。この別名は後のリリースで削除する。
昇格したマネージャーは事務所を離れる（`company_id` は `null` になる）: 管理者はすべての事務所に対して操作する。
昇格したユーザーのセッションは終了する。
- リクエスト（`MakeAdminRequest`）: `user_id`（uuid）
- レスポンス: `{"msg": "user <id> promoted to admin successfully"}`
- エラー: `404`。すでに管理者なら `400`。`409` `last_owner`

### `POST /profile/create-manager` 🔒 `platform.users` — 非推奨
マネージャーは招待で加わるようになった（`POST /admin/companies/{id}/invitations`、またはオーナーの
`POST /companies/me/invitations`）。このルートは後のリリースで削除する。事務所に紐づく新しい `role="manager"` のアカウントを 1 回の呼び出しで作成する — `/make-admin` は *既存のユーザーを
昇格させる* だけで事務所の概念を持たないので、それとは別物である。「事務所のユーザーアカウントを作成する」フローに
はこれを使う。
- リクエスト（`ManagerCreate`）: `name`（str）、`email`（str、検証済みのメールアドレス）、`password`（str、6〜128 文字）、
  `company_id`（uuid、既存の事務所を参照しなければならない）、`company_role`（`"owner"|"editor"|"viewer"`、任意、
  デフォルトは `"editor"`）
- レスポンス（`UserOut`）: 登録のレスポンスと同じ形 — `role` は `"manager"`、`company_id` は指定した事務所
- エラー: `400`（メールアドレスは登録済み）、`404`（company_id が存在しない）

### `POST /profile/logout` 🔓
現在のリフレッシュトークンを無効にする。
- リクエスト: なし（`Request` から読む）
- レスポンス（`MessageResponse`）: `msg`
- UI: ログアウトボタン

### `DELETE /profile/delete` 🔒 fan
呼び出し元自身のアカウントを削除する。
- レスポンス: `{"msg": "user <id> deleted successfully"}`
- エラー: 他のメンバーか有効な招待がある事務所の最後のオーナーには `409` `last_owner`: 先に別のオーナーを指名する
- UI: アカウント設定の「アカウントを削除」、確認の後

### `POST /management_companies/add` 🔒 `platform.companies`
- リクエスト（`ManagementCompanyCreate`）: `name`（str）、`description`（str、任意）、`contact_email`（str、任意）
- レスポンス（`ManagementCompanyRead`）: `id` と `is_active`（bool）が加わる
- UI: 管理者 — 事務所の管理

### `GET /management_companies/all` 🔓
- レスポンス: `List[ManagementCompanyRead]`
- UI: 管理者の事務所一覧。マネージャーの登録やアイドル／グループのフォームで事務所の選択肢が必要な場所ならどこでも

### `GET /management_companies/{id}` 🔓
- レスポンス: `ManagementCompanyRead`
- UI: 事務所の詳細（管理者）

### `PUT /management_companies/update/{id}` 🔒 `platform.companies`
- リクエスト（`ManagementCompanyBase`）: `name`、`description`、`contact_email`
- レスポンス: `ManagementCompanyRead`
- UI: 管理者 — 事務所の編集

### `PATCH /management_companies/deactivate/{id}` 🔒 `platform.companies`
事務所を無効化する: 再び有効化されるまで、そのマネージャーはスタッフ用のすべてのルートで `403` `company_inactive` に
なる。公開のページ（アイドル、グループ、公演、ストア）は変わらない。
- レスポンス: `is_active: false` の `ManagementCompanyRead`
- エラー: `404`
- UI: 管理者 — 事務所一覧

### `PATCH /management_companies/activate/{id}` 🔒 `platform.companies`
- レスポンス: `is_active: true` の `ManagementCompanyRead`
- エラー: `404`
- UI: 管理者 — 事務所一覧

### `DELETE /management_companies/delete/{id}` 🔒 `platform.companies`
- レスポンス: `{"msg": "Management company deleted successfully"}`
- エラー: `404`。事務所に公演、アイドル、グループ、マネージャーがある間は `409` `company_not_empty`。論理削除された
  アイドルとグループ、キャンセルされた公演も数えるので、一度でもそれらがあった事務所は削除できない: 代わりに無効化する
- UI: 管理者 — 事務所一覧

### Company team

オーナー自身の事務所（`plans/rbac-redesign_JP.md` フェーズ 3）。すべてのルートは `members.manage`（オーナー）が必要。
管理者は `403` `no_company` になり、下の `/admin/companies/{id}` のルートを使う。メンバーへのすべての変更は、
そのメンバーのセッションを終了させる（リフレッシュトークンを失効させる。次のリクエストはもう新しいロールを見る）。

### `POST /companies/me/invitations` 🔒 `members.manage`
事務所にロール付きで加わる招待をメールで送る。メールアドレスにアカウントがあるかどうかに関係なく応答は同じ（確認する
のは受諾のとき）なので、登録済みのメールアドレスを探るのには使えない。メールは
`{FRONTEND_BASE_URL}/invite/accept?token=…` にリンクし、招待は 7 日間有効。オーナーは別のオーナーを招待できる。
- リクエスト（`InvitationCreate`）: `email`（検証済みのメールアドレス、小文字で保存）、`company_role`
  （`"owner"|"editor"|"viewer"`）
- レスポンス `201`（`InvitationRead`）: `id`、`company_id`、`email`、`company_role`、`invited_by`（uuid または
  `null`）、`expires_at`、`is_expired`（bool）、`created_at`
- エラー: `409` `invitation_pending`（このメールアドレスへの有効な招待がある: 再送する。期限切れのものは置き換える）
- UI: チームページ —「メンバーを招待」フォーム

### `GET /companies/me/invitations` 🔒 `members.manage`
- レスポンス: `List[InvitationRead]`、新しい順: まだ受諾も取り消しもされていないすべての招待。期限切れのものも含む
  （`is_expired: true`、「再送」を出す）
- UI: チームページ — 保留中の招待

### `POST /companies/me/invitations/{invitation_id}/resend` 🔒 `members.manage`
招待を取り消し、同じメールアドレスに同じロールで新しい招待（新しいトークン、新しい 7 日間）を送る。新しい招待は新しい
`id` を持つ。
- レスポンス: `InvitationRead`
- エラー: `404`（この事務所の保留中の招待ではない）

### `DELETE /companies/me/invitations/{invitation_id}` 🔒 `members.manage`
- レスポンス: `{"msg": "Invitation revoked"}`。リンクは使えなくなる
- エラー: `404`（この事務所の保留中の招待ではない）

### `GET /companies/me/members` 🔒 `members.manage`
- レスポンス（`List[MemberRead]`）、古い順: `id`、`name`、`email`、`company_role`、`is_active`、`created_at`。
  外されたメンバーは `is_active: false` で一覧に残る
- UI: チームページ — メンバー一覧

### `PATCH /companies/me/members/{user_id}` 🔒 `members.manage`
- リクエスト（`MemberUpdate`）: `company_role`（`"owner"|"editor"|"viewer"`）
- レスポンス: `MemberRead`
- エラー: `404`（この事務所のメンバーではない）。`409` `last_owner`
- UI: チームページ — ロールのドロップダウン

### `DELETE /companies/me/members/{user_id}` 🔒 `members.manage`
メンバーを外す: アカウントを無効化し（ログインできず、セッションは終了する）、事務所には残したまま無効として一覧に
出す。メールアドレスは使われたまま。管理者は再び有効化できる。
- レスポンス: `is_active: false` の `MemberRead`
- エラー: `404`。`409` `last_owner`
- UI: チームページ —「外す」、確認の後

### Invitations

🔓 公開: 招待メールのトークンが資格情報になる。IP ごとにレート制限あり。

### `GET /invitations/preview?token=…` 🔓
- レスポンス（`InvitationPreview`）: `company_name`、`email`、`company_role`、`expires_at`
- エラー: `400` `invitation_invalid`（不明、期限切れ、取り消し済み、使用済みのトークン、または無効化された事務所:
  すべて同じ答え）
- UI: 招待の受諾ページ、読み込み時

### `POST /invitations/accept` 🔓
招待された人のアカウントを作る: 招待されたロールでその事務所に属する `manager`、認証済み（リンクがアドレスを証明した）。
その後 `POST /account/login` でログインする。
- リクエスト（`InvitationAccept`）: `token`、`name`（1〜100 文字）、`password`（6〜128 文字）
- レスポンス `201`（`UserOut`）
- エラー: `400` `invitation_invalid`。`409` `email_in_use`（そのメールアドレスのアカウントがある: 既存のアカウントは
  変換しない）
- UI: 招待の受諾ページ — 名前とパスワードのフォーム。その後ログインへ

### Admin users

すべてのルートは `platform.users`（管理者）が必要。

### `GET /admin/users` 🔒 `platform.users`
- クエリ: `q`（名前またはメールアドレスの一部、大文字小文字を区別しない、100 文字以内）、`role`（`admin|manager|fan`）、
  `company_id`、`page`（デフォルト 1）、`limit`（デフォルト 20、最大 100）
- レスポンス（`AdminUsersPage`）: `page`、`limit`、`count`（一致した総数）、`data`（`List[UserOut]`、新しい順）
- UI: 管理者 — ユーザーページ（検索ボックス、ロールと事務所のフィルター）

### `PATCH /admin/users/{user_id}` 🔒 `platform.users`
アカウントを変更する。省いた（または `null` の）フィールドはそのまま。どの変更でもユーザーのセッションは終了する。
- リクエスト（`AdminUserUpdate`）: `is_active`（bool）、`company_role`（`"owner"|"editor"|"viewer"`、事務所に属する
  マネージャーのみ）、`role`（`"admin"|"fan"`: ユーザーを事務所から外す。`company_role` と一緒には送れない）。
  マネージャーのアカウントは招待からしか生まれない。少なくとも 1 つのフィールド
- レスポンス: `UserOut`
- エラー: `404`。`400` `cannot_change_self`（管理者が自分自身を降格または無効化する）、`400` `not_company_staff`。
  `409` `last_owner`。`422`（フィールドがない、`role` と `company_role` を一緒に送った、それ以外の `role`）
- UI: 管理者 — ユーザーページ（有効化／無効化、「オーナーにする」、昇格／降格）。フェーズ 2 のマイグレーション後は
  どの事務所にもオーナーがいない: ここで事務所ごとに 1 人指名する

### `POST /admin/companies/{company_id}/invitations` 🔒 `platform.users`
新しい事務所が最初のオーナーを得る方法。任意の事務所に対する `POST /companies/me/invitations` と同じ。
- エラー: `404`（その事務所がない）。`409` `company_inactive`。`409` `invitation_pending`

### `GET /admin/companies/{company_id}/invitations` 🔒 `platform.users`
### `POST /admin/companies/{company_id}/invitations/{invitation_id}/resend` 🔒 `platform.users`
### `DELETE /admin/companies/{company_id}/invitations/{invitation_id}` 🔒 `platform.users`
上の `/companies/me/invitations` のルートを、任意の事務所に対して。

### Audit log

アクセスとお金について誰が何を変えたか（`plans/rbac-redesign_JP.md` §3.8）。各イベントは変更と同じトランザクションで
書くので、拒否されたリクエストや何も変えないリクエストは何も書かない。読み取り専用。

| `action` | `target_type` | `company_id` | `changes` |
|---|---|---|---|
| `invitation.sent`、`invitation.resent` | `invitation` | その事務所 | `email`、`company_role`。再送: `invitation_id` の旧 → 新 |
| `invitation.revoked`、`invitation.accepted` | `invitation` | その事務所 | `status` `pending` → `revoked` / `accepted`。受諾: 操作者は新しいアカウント |
| `member.role_changed` | `user` | その事務所 | `company_role`（オーナーまたは管理者による変更） |
| `member.removed` | `user` | その事務所 | `is_active` `true` → `false`（オーナーが外す） |
| `user.deactivated`、`user.reactivated` | `user` | ユーザーの事務所、または `null` | `is_active` |
| `user.role_changed` | `user` | ユーザーが属していた事務所、または `null` | `role`、`company_id`、`company_role`（昇格／降格、`make-admin`） |
| `user.created` | `user` | その事務所 | `role`、`company_id`、`company_role`（`create-manager`） |
| `user.deleted` | `user` | その事務所、または `null` | `role`、`company_role`（マネージャーか管理者が自分のアカウントを削除） |
| `company.created`、`.updated`、`.deactivated`、`.reactivated`、`.deleted` | `company` | その事務所 | `name`、`description`、`contact_email` / `is_active` |
| `ticket_type.price_changed` | `ticket_type` | 公演の事務所 | `price` |
| `lottery.drawn` | `concert` | 公演の事務所 | `status` `open` → `drawn`、`entries`、`winners` |
| `order.status_overridden` | `order` | `null`（1 つの注文が複数の事務所の商品を含みうる） | `shipping_status` |
| `ticket.created`、`.updated`、`.deleted` | `ticket` | 公演の事務所 | チケットの変わったフィールド |

`changes` は変わったフィールドだけの `{"<field>": {"before": …, "after": …}}`。作成では `before`、削除では `after` が
`null`。イベントは 90 日間保持する。

### `GET /companies/me/audit` 🔒 `audit.read`
呼び出し元の事務所のイベント。管理者による変更も含む。`audit.read`（オーナー）が必要。管理者は `403` `no_company` に
なり、`/admin/audit` を使う。
- クエリ: `action`（表のいずれか）、`target_type`、`target_id`、`actor_id`、`page`（デフォルト 1）、`limit`（デフォルト
  20、最大 100）
- レスポンス（`AuditPage`）: `page`、`limit`、`count`、`data`（`List[AuditEventRead]`、新しい順）: `id`、`occurred_at`、
  `actor_id`（uuid、システムなら `null`）、`actor_name`（アカウントが削除されると `null`）、`action`、`company_id`、
  `target_type`、`target_id`、`changes`
- エラー: `422`（不明な `action` または `target_type`）
- UI: チームページ —「アクティビティ」タブ

### `GET /admin/audit` 🔒 `platform.users`
すべてのイベント。プラットフォーム全体のもの（`company_id: null`）も含む。上と同じクエリに `company_id` が加わり、
レスポンスも同じ。
- UI: 管理者 — 監査ログのページ（フィルター: 事務所、操作、対象、操作者）

---

## 3. タレント — アイドル、グループ、ポジション、カラー

### `POST /idol_colors/add` 🔒 `lookup.manage`
アイドルの「ブランドカラー」（アイドルのプロフィール／ペンライトのテーマ付けに使う — `database-design_JP.md` を参照）。
- リクエスト（`IdolColorCreate`）: `name`（str）、`hex_code`（str、`^#[0-9A-Fa-f]{6}$`）
- レスポンス（`IdolColorRead`）: `id` が加わる
- UI: マネージャー — カラーの選択肢の管理（通常は独立したページではなく、小さな再利用可能なリスト）

### `GET /idol_colors/all` 🔓
- レスポンス: `List[IdolColorRead]`
- UI: アイドルを作成／編集するあらゆる場所でのカラーのドロップダウン

### `PUT /idol_colors/update/{id}` 🔒 `lookup.manage`
- リクエスト（`IdolColorBase`）: `name`、`hex_code`
- UI: マネージャー — カラーの編集

### `DELETE /idol_colors/delete/{id}` 🔒 `platform.catalog`
- レスポンス: `{"msg": "Idol color deleted successfully"}`
- UI: カラーはそれ以外ではマネージャーが編集できるが、削除は管理者のみ

### `POST /positions/add` 🔒 `lookup.manage`
ポジション／役割のカタログ（例:「Leader」、「Main Vocalist」）— 事務所ごとではなく、すべてのグループで共有される。
- リクエスト（`PositionCreate`）: `name`（str）
- レスポンス（`PositionRead`）: `id` が加わる
- UI: マネージャー — ポジションのカタログの管理

### `GET /positions/all` 🔓
- レスポンス: `List[PositionRead]`
- UI: メンバーをグループに割り当てるときのポジションの選択肢

### `PUT /positions/update/{id}` 🔒 `lookup.manage`
- リクエスト（`PositionBase`）: `name`

### `DELETE /positions/delete/{id}` 🔒 `platform.catalog`
- レスポンス: `{"msg": "Position deleted successfully"}`

### `POST /positions/idol_positions/assign` 🔒 `talent.manage`
アイドルにポジションを割り当てる。
- リクエスト（`IdolPositionAssign`）: `idol_id`（uuid）、`position_id`（uuid）、`is_primary`（bool、デフォルト `false`）
- レスポンス（`IdolPositionRead`）: `idol_id`、`position_id`、`is_primary`、ネストした `position`（`PositionRead`）
- UI: アイドルの編集ページ —「役割」のセクション

### `GET /positions/idol_positions/idol/{idol_id}` 🔓
- レスポンス: `List[IdolPositionRead]`
- UI: アイドルのプロフィールページ — 役割のバッジ（例:「Main Vocalist」）

### `GET /positions/idol_positions/all` 🔓
フロントエンドでは未使用。
- レスポンス: `List[IdolPositionRead]`（`idol_id`、`position_id`、`is_primary`、`position`）
- エラー: まだポジションを持つアイドルがいなければ `404`

### `PUT /positions/idol_positions/{idol_id}/{position_id}` 🔒 `talent.manage`
このポジションがアイドルのメインのものかどうかを切り替える。
- リクエスト: クエリ／ボディのパラメータ `is_primary`（bool）— リクエストのスキーマはなく、素のパラメータ
- レスポンス（`IdolPositionRead`）
- UI: アイドルの編集ページ —「メインの役割に設定」

### `DELETE /positions/idol_positions/{idol_id}/{position_id}` 🔒 `talent.manage`
- レスポンス: `{"msg": "Position unassigned from idol successfully"}`
- UI: アイドルの編集ページ — 役割の削除

### `POST /groups/add` 🔒 `talent.manage`
- リクエスト（`GroupCreate`）: `name`（str）、`debut_date`（date、任意）、`description`（str、任意、2000 文字以内）、
  `company_id`（uuid）
- レスポンス（`GroupRead`）: `id`、`is_active`（作成時は常に `true`）、`created_at`、`updated_at` が加わる
- UI: マネージャー — グループの作成

### `GET /groups/all` 🔓
- レスポンス: `List[GroupRead]` — **`is_active=True` のグループのみ**（database-design_JP.md §3.3）
- UI: グループのディレクトリ／ホームページのカルーセル

### `GET /groups/{id}` 🔓
- レスポンス: `GroupRead` — 意図的に `is_active` で **フィルタしない** ので、マネージャーの編集フォームは無効化された
  グループも読み込める
- UI: グループのプロフィールページ、マネージャーの編集フォーム

### `GET /groups/groups-page` 🔓
公開のグループページに必要なものすべて、キャッシュあり。
- レスポンス（`GroupsPageRead`）: `groups` — それぞれ `GroupRead` に `member_count` が加わったもの
- エラー: グループがなければ `404`
- UI: 公開のグループ一覧

### `GET /groups/{id}/detail` 🔓
- レスポンス（`GroupDetailRead`）: `group`（`GroupRead`）、`members`（ポジション、カラー、グループ付きのアイドル）、
  `events`（会場付きの公演）、`products`（グループにクレジットされている `ProductCard`）
- エラー: グループが存在しなければ `404`
- UI: グループのプロフィールページ

### `GET /groups/manager-groups-page` 🔒 `console.read` (company-scoped)
- レスポンス（`ManagerGroupsPageRead`）: `groups`（`List[GroupRead]`）— マネージャーには自分の事務所のグループ、
  管理者にはすべての事務所のもの。無効なグループも含まれる（`is_active`）
- エラー: トークンなしなら `401`、ファンなら `403`
- UI: マネージャー — グループのテーブル

### `PUT /groups/update/{id}` 🔒 `talent.manage` (company-scoped)
- リクエスト（`GroupUpdate`）: `name`、`debut_date`、`description` — `is_active` はここでは **設定できない**。下の
  削除／有効化のエンドポイントを使う
- UI: マネージャー — グループの編集

### `DELETE /groups/delete/{id}` 🔒 `talent.manage` (company-scoped)
論理削除 — `is_active = false` にし、行は削除しない（database-design_JP.md §3.3）。
- レスポンス: `{"msg": "Group deleted successfully"}`

### `PATCH /groups/activate/{id}` 🔒 `talent.manage` (company-scoped)
上の削除を元に戻す — `is_active = true` にする。
- レスポンス（`GroupRead`）: 再有効化されたグループ全体
- UI: マネージャー — 設定ページ、無効化されたグループの「再有効化」

### `POST /idols/add` 🔒 `talent.manage` — **multipart/form-data**, not JSON
（JSON ではなく **multipart/form-data**）
- リクエスト（フォームのフィールド）: `name`（str、必須）、`company_id`（uuid、必須）、`group_id`（uuid、任意）、
  `date_of_birth`（date、任意）、`hometown`（str、任意）、`color_id`（uuid、任意）、`short_intro`（str、任意、500 文字
  以内）、`long_description`（str、任意）、`image`（ファイル、任意 — 最大 5MB、`image/jpeg|png|webp|gif`）
- レスポンス（`IdolRead`）: 上記すべてに加えて `id`、`is_active`（作成時は常に `true`）、`profile_image_url`、
  `created_at`、`updated_at`
- `group_id` が無効化されたグループを指している場合は `400` — 無効なグループに新しいメンバーを割り当てることは
  できない（database-design_JP.md §3.3）
- UI: マネージャー — アイドルの作成（同じフォームで写真もアップロード）

### `GET /idols/all` 🔓
- レスポンス: `List[IdolRead]` — **`is_active=True` のアイドルのみ**（database-design_JP.md §3.4）
- UI: アイドルのディレクトリ／ホームページ

### `GET /idols/{id}` 🔓
- レスポンス: `IdolRead` — 意図的に `is_active` で **フィルタしない** ので、マネージャーの編集フォームは無効化された
  アイドルも読み込める
- UI: アイドルのプロフィールページ、マネージャーの編集フォーム

### `GET /idols/members-page` 🔓
- レスポンス（`MembersPageRead`）: `idols`（それぞれ `idol_positions`、`color`、`group` 付き）、`groups`（`id`、`name`
  — フィルタのコントロール用）
- エラー: アイドルがいなければ `404`
- UI: 公開のメンバーページ

### `GET /idols/{id}/detail` 🔓
- レスポンス（`IdolDetailRead`）: `idol`（ポジション、カラー、グループ付き）、`group`（`id`、`name`、`description`、
  ソロのアイドルなら `null`）、`siblings`（同じグループの他のメンバー）
- エラー: アイドルが存在しなければ `404`
- UI: アイドルのプロフィールページ

### `GET /idols/manager-idols-page` 🔒 `console.read` (company-scoped)
- レスポンス（`ManagerIdolsPageRead`）: `idols`（`List[IdolRead]`、無効なものも含む）、`groups`（`id`、`name` —
  それらのアイドルが所属するグループで、テーブルの「グループ」列用）。マネージャーには自分の事務所のもの、管理者には
  すべての事務所のもの
- エラー: トークンなしなら `401`、ファンなら `403`
- UI: マネージャー — アイドルのテーブル

### `GET /idols/manager-idol-form-page` 🔒 `console.read` (company-scoped)
- レスポンス（`ManagerIdolFormPageRead`）: `idols`、`groups`（`id`、`name`、`company_id`、`is_active` — グループの
  選択肢用）、`colors`（`List[IdolColorRead]`、すべての事務所で共有）。`idols`/`groups` はマネージャーの自分の事務所の
  もの。管理者はすべての事務所のものを受け取り、フォームで選んだ事務所でグループの選択肢をフィルタする
- エラー: トークンなしなら `401`、ファンなら `403`
- UI: マネージャー — アイドルの作成／編集フォーム

### `PUT /idols/update/{id}` 🔒 `talent.manage` (company-scoped) — **JSON**, not multipart
（multipart ではなく **JSON**）
画像以外のすべてのフィールドを更新する — 画像には下の専用の画像エンドポイントを使う。
- リクエスト（`IdolUpdate`）: `IdolCreate` と同じフィールドから `company_id` を除いたもの（所有者は変更できない）—
  `is_active` はここでは **設定できない**。下の削除／有効化のエンドポイントを使う
- `group_id` が無効化されたグループを指していて、**かつそれが実際の変更である** 場合は `400` — アイドルの現在の
  （すでに無効化された）`group_id` をそのまま送り直すのは許され、アイドルを無効なグループに *移す* ことだけが拒否
  される（database-design_JP.md §3.3）
- UI: マネージャー — アイドルの編集（テキストのフィールド）

### `DELETE /idols/delete/{id}` 🔒 `talent.manage` (company-scoped)
論理削除 — `is_active = false` にし、行は削除しない（database-design_JP.md §3.4）。
- レスポンス: `{"msg": "Idol deleted successfully"}`

### `PATCH /idols/activate/{id}` 🔒 `talent.manage` (company-scoped)
上の削除を元に戻す — `is_active = true` にする。
- レスポンス（`IdolRead`）: 再有効化されたアイドル全体
- UI: マネージャー — 設定ページ、無効化されたアイドルの「再有効化」

### `POST /idols/{id}/image` 🔒 `talent.manage` (company-scoped)
他のフィールドには触れずに、アイドルの写真だけを置き換える。
- リクエスト: `multipart/form-data`、`image`（ファイル、必須）
- レスポンス（`IdolRead`）: 更新されたアイドル全体
- UI: マネージャー — アイドルの編集、「写真を変更」のコントロール（メインの編集フォームの保存とは別）

---

## 4. イベントとチケット

### `POST /venues/add` 🔒 `platform.catalog`
- リクエスト（`VenueCreate`）: `name`、`address`、`city`、`country`（すべて str、必須）、`total_capacity`（int、>0）、
  `contact_info`（str、任意）
- レスポンス（`VenueRead`）: `id`、`size`（導出されたラベル）、`created_at` が加わる
- UI: 管理者 — 会場の作成

### `GET /venues/all` 🔓
- レスポンス: `List[VenueRead]`
- UI: 公演を作成するときの会場の選択肢

### `GET /venues/{id}` 🔓
- レスポンス: `VenueRead`
- UI: 会場の詳細（独立したページになることはまれ — 通常は公演ページ内に表示）

### `PUT /venues/update/{id}` 🔒 `platform.catalog`
- リクエスト（`VenueUpdate`）: 作成と同じフィールド

### `DELETE /venues/delete/{id}` 🔒 `platform.catalog`
- レスポンス: `{"msg": "Venue deleted successfully"}`

### `POST /concerts/add` 🔒 `event.manage`
- リクエスト（`ConcertCreate`）: `venue_id`（uuid）、`title`（str）、`description`（str、任意）、`capacity`（int、>0）、
  `event_datetime`（datetime）、`doors_open_at`（datetime、任意）、`company_id`（uuid）
- レスポンス（`ConcertRead`）: `id`、`status`、`created_at`、`updated_at` が加わる
- UI: マネージャー — 公演の作成

### `GET /concerts/all` 🔓
- レスポンス: `List[ConcertRead]`
- UI: 公演の一覧／「今後の公演」ページ

### `GET /concerts/{id}` 🔓
- レスポンス: `ConcertRead`
- UI: 公演の詳細ページ（ページ全体を組み立てるには、`/ticket_types/concert/{id}` と下の出演者のエンドポイントと
  組み合わせる）

### `GET /concerts/events-page` 🔓
- レスポンス（`EventsPageRead`）: `concerts` — それぞれ `ConcertRead` にその `venue` が加わったもの
- エラー: 公演がなければ `404`
- UI: 公開のイベントページ

### `GET /concerts/{id}/detail` 🔓 (auth optional)
（認証は任意）
公演ページ全体を 1 回の呼び出しで。共有部分はキャッシュされ、閲覧者ごとのフィールドはリクエストごとに計算され、
ゲストでは `false`／空になる。
- レスポンス（`ConcertDetailRead`）: `concert`、`venue`、`ticket_types`、`lineup`（アイドル: `id`、`name`、
  `profile_image_url`、`color_hex`）、`performing_groups`（`id`、`name`）、`lottery_campaigns`、`direct_sale_campaigns`、
  そして閲覧者ごとの: `has_ticket`、`has_won_lottery`、`entered_campaign_ids`、`my_lottery_preferences`
- エラー: 公演が存在しなければ `404`
- レート制限: ユーザーごと、ゲストなら IP ごとに 30/分
- UI: 公演の詳細ページ — キャンペーンのリストからティアごとに「抽選に応募」か「今すぐ購入」かを選び、閲覧者ごとの
  フィールドを使ってファンが取れない操作を隠す

### `GET /concerts/manager-events-page` 🔒 `console.read` (company-scoped)
- レスポンス（`ManagerEventsPageRead`）: `concerts`（`List[ConcertRead]` — マネージャーには自分の事務所のもの、
  管理者にはすべての事務所のもの）、`venues`（`List[VenueRead]`、すべての会場 — 会場は共有）
- エラー: トークンなしなら `401`、ファンなら `403`
- UI: マネージャー — 公演のテーブルと作成フォーム

### `PUT /concerts/update/{id}` 🔒 `event.manage` (company-scoped)
- リクエスト（`ConcertUpdate`）: 作成と同じ、加えて `status`（str、任意）
- UI: マネージャー — 公演の編集

### `DELETE /concerts/delete/{id}` 🔒 `event.manage` (company-scoped)
- レスポンス: `{"msg": "Concert deleted successfully"}`

### `POST /concerts/performers/assign` 🔒 `event.manage`
アイドルまたはグループを公演の出演者として紐づける。
- リクエスト（`ConcertPerformerAssign`）: `concert_id`（uuid）、`idol_id`（uuid、任意）、`group_id`（uuid、任意）—
  実際には `idol_id`/`group_id` のちょうど一方
- レスポンス（`ConcertPerformerRead`）: `id` が加わる
- UI: マネージャー — 公演の編集、「ラインナップ」のセクション

### `GET /concerts/performers/concert/{concert_id}` 🔓
- レスポンス: `List[ConcertPerformerRead]`
- UI: 公演の詳細ページ — ラインナップの一覧

### `GET /concerts/performers/all` 🔓
フロントエンドでは未使用。
- レスポンス: `List[ConcertPerformerRead]`
- エラー: 出演者のいる公演がなければ `404`

### `DELETE /concerts/performers/{id}` 🔒 `event.manage`
- レスポンス: `{"msg": "Performer unassigned from concert successfully"}`
- UI: マネージャー — ラインナップの項目の削除

### `PUT /concerts/lottery-draw/{id}` 🔒 `lottery.draw` (company-scoped)
1 つの公演のすべてのティアについて抽選を実行する。リクエストはそれを予約するだけ: 抽選は Celery ワーカーで実行
され、公演の事務所のマネージャーは今 `lottery_draw_triggered` を、終わったときに `lottery_draw_completed` または
`lottery_draw_failed` を受け取る（§7）。ファンは `lottery_result` 通知を受け取り、当選者は
`POST /tickets/{ticket_id}/checkout` で支払う `pending_payment` のチケットを得る。
- レスポンス: `200 {"msg": "Lottery draw task has been scheduled. ..."}` — 抽選が後で失敗した場合（受付がまだ終わって
  いない、抽選するものが残っていない）でも返される。結果は通知か `GET /lottery_entries/concert/{concert_id}/results` で
  確認すること
- エラー: マネージャーの事務所の外なら `403`、未知の公演なら `404`、公演が始まったかキャンセルされた後なら
  `400 concert_closed`
- UI: マネージャー — 公演の編集ページの「抽選を実行」ボタン。受付が終わるまで無効にしておく

### `POST /ticket_types/add` 🔒 `event.manage`
公演の券種のティア（例:「VIP」、「一般」）— `sale_method` によって、抽選で販売するか、（実装されれば —
`project_status_JP.md` §5 を参照）直接購入で販売するかが決まる。
- リクエスト（`TicketTypeCreate`）: `tier`（str）、`price`（円の int、≥0）、`total_quantity`（int、≥0）、`sale_method`（str、
  デフォルト `"lottery"`）、`concert_id`（uuid）
- レスポンス（`TicketTypeRead`）: `id`、`sold_quantity`、`created_at` が加わる
- UI: マネージャー — 公演の編集、「券種のティア」のセクション

### `GET /ticket_types/concert/{concert_id}` 🔓
- レスポンス: `List[TicketTypeRead]`
- UI: 公演の詳細ページ — 券種のティアの一覧（価格、残数 = `total_quantity - sold_quantity`）

### `GET /ticket_types/{id}` 🔓
- レスポンス: `TicketTypeRead`
- UI: 券種のティアの詳細／抽選応募の確認ステップ

### `PUT /ticket_types/update/{id}` 🔒 `event.manage`
- リクエスト（`TicketTypeUpdate`）: `price`（任意）、`total_quantity`（任意）— 作成後に編集できるのはこの 2 つだけ
- UI: マネージャー — 券種のティアの編集

### `DELETE /ticket_types/delete/{id}` 🔒 `event.manage`
- レスポンス: `{"msg": "Ticket type deleted successfully"}`

### `POST /lottery_campaigns/add` 🔒 `event.manage`
- リクエスト（`LotteryCampaignCreate`）: `entry_start_at`、`entry_end_at`（どちらも datetime）、`payment_deadline_hours`
  （int、デフォルト 48）、`ticket_type_id`（uuid）。`max_entries_per_user` は受け付けない（送られても無視される）—
  今のところサーバー側で 1 に固定されている。
- レスポンス（`LotteryCampaignRead`）: `id`、`status`、`max_entries_per_user`（読み取り専用、今のところ常に 1）、
  `draw_at`（実際に抽選されるまで null — 抽選ジョブだけが書き込み、クライアントが指定することはない）、`created_at` が
  加わる
- UI: マネージャー — 券種のティアの抽選を設定する

### `GET /lottery_campaigns/ticket_type/{ticket_type_id}` 🔓
- レスポンス: `List[LotteryCampaignRead]`
- UI: 券種のティアのページ — キャンペーンが open なら「この抽選に応募」

### `GET /lottery_campaigns/{id}` 🔓
- レスポンス: `LotteryCampaignRead`
- UI: 抽選の応募ページ

### `PUT /lottery_campaigns/update/{id}` 🔒 `event.manage`
- リクエスト（`LotteryCampaignUpdate`）: 作成と同じ、加えて `status`（任意）

### `DELETE /lottery_campaigns/delete/{id}` 🔒 `event.manage`
- レスポンス: `{"msg": "Lottery campaign deleted successfully"}`

### `POST /direct_sale_campaigns/add` 🔒 `event.manage` (company-scoped)
`sale_method="direct"` の券種の販売期間（`database-design_JP.md` §3.21）。一般販売のティアは、そのキャンペーンの
いずれかが `open` で、現在時刻が期間内にある間だけ購入できる。
- リクエスト（`DirectSaleCampaignCreate`）: `ticket_type_id`（uuid、一般販売のティアでなければならない）、
  `sale_start_at`、`sale_end_at`（datetime、終了は開始より後）
- レスポンス（`DirectSaleCampaignRead`）: `id`、`status`（`open` | `cancelled`）、`created_at` が加わる
- エラー: 抽選の券種なら `400`、マネージャーの事務所の外なら `403`、未知の券種なら `404`、期間が逆転していれば `422`
- UI: マネージャー — 公演の編集ページの「このティアを販売する」

### `GET /direct_sale_campaigns/ticket_type/{ticket_type_id}` 🔓
フロントエンドでは未使用（公演の詳細ページにすでにキャンペーンが含まれている）。
- レスポンス: `List[DirectSaleCampaignRead]`
- エラー: 券種にキャンペーンがなければ `404`

### `GET /direct_sale_campaigns/{id}` 🔓
フロントエンドでは未使用。
- レスポンス: `DirectSaleCampaignRead`

### `PUT /direct_sale_campaigns/update/{id}` 🔒 `event.manage` (company-scoped)
フロントエンドでは未使用。
- リクエスト（`DirectSaleCampaignUpdate`）: `sale_start_at`、`sale_end_at`（どちらも必須）、`status`（任意 —
  `cancelled` で販売を早めに止める）
- レスポンス: `DirectSaleCampaignRead`

### `DELETE /direct_sale_campaigns/delete/{id}` 🔒 `event.manage` (company-scoped)
フロントエンドでは未使用。
- レスポンス: `{"msg": "Direct sale campaign deleted successfully"}`

### `POST /lottery_entries/apply` 🔒 fan
抽選キャンペーンに応募する。サービス層のチェックと DB トリガーの両方で強制される（上限と — `project_status_JP.md`
§4 の項目 9 を参照 — 希望の必須チェック）。トリガー違反は 500 ではなく通常の HTTP エラーとして表面化する。
- リクエスト（`LotteryEntryApply`）: `campaign_id`（uuid）
- レスポンス（`LotteryEntryRead`）: `id`、`campaign_id`、`user_id`、`status`、`created_at`、`drawn_at`
- エラー: `400` は、下の上限／希望なしのケースだけでなく、この公演の有効なチケット（一般販売で購入、または先のティアで
  当選）をすでに持っているファンもカバーする — `"You already hold a ticket for this concert"`
- UI: 抽選の応募ページの「応募」ボタン — ファンがすでに応募した、すでにその公演のチケットを持っている、または
  `entry_end_at` を過ぎたら、無効化／非表示にする

### `POST /lottery_entries/apply-batch` 🔒 fan
1 回のリクエストで公演の複数のティアに応募する — すべての応募が作成されるか、1 つも作成されないかのどちらかで、
レート制限の枠は 1 つだけ使う（3/分）。
- リクエスト（`LotteryEntryApplyBatch`）: `campaign_ids`（uuid のリスト、1〜10 件、重複なし）
- レスポンス: `List[LotteryEntryRead]`
- エラー: `/apply` と同じで、最初に失敗したキャンペーンのもの
- UI: 公演ページ —「順位を付けたすべてのティアに応募」ボタン

### `GET /lottery_entries/mine` 🔒 fan
- レスポンス: `List[LotteryEntryRead]`
- UI:「抽選の応募履歴」ページ — `status`（pending/won/lost）と `drawn_at` を表示する

### `GET /lottery_entries/campaign/{campaign_id}` 🔒 `buyer.read`
- レスポンス: `List[LotteryEntryRead]`
- UI: マネージャー — キャンペーンの応募者を確認する（抽選前、または抽選後の監査）

### `GET /lottery_entries/concert/{concert_id}/results` 🔒 `buyer.read`
公演全体の抽選結果を一度に（すべての券種のティアのキャンペーンをまとめて。抽選自体の公演単位の粒度と一致する —
`PUT /concerts/lottery-draw/{id}` を参照）。上の `/campaign/{campaign_id}` のような生の応募の行ではない: 決着した
（`won`/`lost`）応募だけで、それぞれにすでに当選者のメールアドレスと、当選者についてはチケットの支払い状況がまとめ
られている — 当選者ごとに 2 回目のリクエストは不要。
- レスポンス（`List[LotteryDrawResultRead]`）: `lottery_entry_id`、`user_id`、`email`、`ticket_type_id`、`tier`、
  `status`（`won`|`lost` のみ）、`drawn_at`、`ticket_id`、`payment_status`、`payment_deadline_at` — 最後の 3 つは
  `lost` の行では `null`（チケットは発行されていない）
- 公演にまだ決着した応募がなければ（「まったく抽選されていない」を含む）`[]` を返す
- エラー: `404`（未知の公演）、`403`（他の事務所の公演）
- UI: マネージャー — 公演の抽選後の結果テーブル／エクスポート。`lottery_draw_completed`/`lottery_draw_failed` の
  通知が届いた後にポーリングまたは更新する（`project_status_JP.md` §8 を参照）

### `POST /lottery_preferences/set` 🔒 fan
ファンが受け入れる券種のティア（1 つの公演内）に優先順位を付ける — 一部の抽選に応募する前に必要（上のトリガーの
注記を参照）。
- リクエスト（`LotteryPreferenceSet`）: `concert_id`（uuid）、`ticket_type_ids_in_order`（list[uuid]、最低 1 件 — 並び順が
  順位）
- レスポンス: `List[LotteryPreferenceRead]`（`id`、`concert_id`、`user_id`、`ticket_type_id`、`rank`、`created_at`）
- UI: 抽選前の「希望するティアに順位を付ける」ステップ。公演の券種をドラッグで並べ替えるリスト

### `GET /lottery_preferences/mine/{concert_id}` 🔒 fan
- レスポンス: `List[LotteryPreferenceRead]`
- UI: 同じページで、既存の順位付けを表示／編集する

### `DELETE /lottery_preferences/mine/{concert_id}` 🔒 fan
その公演についてのファンの順位付けをクリアする。
- レスポンス: `{"msg": "Preferences cleared successfully"}`
- UI:「順位付けをクリア」のコントロール

### `POST /tickets/checkout` 🔒 fan
`sale_method="direct"` の券種のティアを直接購入する — 抽選なし。そのティアに、現在時刻を含む期間の `open` な一般
販売キャンペーンがある間だけ（上の `Direct Sale Campaigns` を参照）。
- リクエスト（`TicketCheckoutCreate`）: `ticket_type_id`（uuid、`sale_method="direct"` でなければならない）、`amount`、
  `gateway`、`simulate_succ`、`idempotency_key` — `POST /order/checkout` の決済フィールドと同じ形。`amount` は税込みの
  ティアの価格と等しくなければならない。`gateway="paypal"` の場合、チケットは `pending_payment`、決済は `pending` で作成される。
  `GET /payment/status/ticket/{ticket_id}` から `pg_approval_url` を読む — §6 の PayPal のフローを参照。
- レスポンス（`TicketRead`）
- エラー: `400` は、とりわけ、この公演に未解決の抽選応募を持つファンをカバーする — 同じ公演の *別の* ティアに対する
  そのファンの `lottery_entries` がまだ `pending` または `won` なら、一般販売での購入はブロックされる（`"You have a
  pending or won lottery application for this concert — resolve it before buying a direct-sale ticket"`）。これを解消する
  のは `lost` の応募（または応募なし）だけ。「この公演の有効なチケットをすでに持っている」
  （`trg_tickets_one_per_concert`）、販売期間外、売り切れ、金額の不一致も `400`。
- UI: 一般販売のチケット購入ページ — 抽選との衝突のエラーは区別して表示すること。「この公演の抽選でまだ結果待ちです」
  は「売り切れ」とは別のメッセージである

### `POST /tickets/{ticket_id}/checkout` 🔒 fan
抽選で当選したチケット（抽選によって作成された、ステータス `pending_payment` のもの）の代金を支払う。
- リクエスト（`WonTicketCheckoutCreate`）: `amount`（int、税込みのティアの価格）、`gateway`（`mock` | `paypal`）、
  `simulate_succ`（mock のみ）、`idempotency_key`
- レスポンス: `TicketRead`
- エラー: チケットが呼び出し元のものでなければ `404`。支払い可能な抽選当選チケットでない、金額が一致しない、
  ゲートウェイが未対応、または `payment_deadline_at` を過ぎている（その場合チケットは `expired` になり、席は解放
  される）なら `400`。冪等性キーが再利用されていれば `409`
- UI:「マイチケット」／抽選結果のページ — 期限前の「今すぐ支払う」

### `POST /tickets/add` 🔒 `platform.tickets`
手動発行 — サポート／テスト用のツール。通常のチケットは抽選（`PUT /concerts/lottery-draw/{id}`）または一般販売の
購入（`POST /tickets/checkout`）から生まれる。受取人は、その公演の有効なチケットを持っていないファンでなければ
ならない。
- リクエスト（`TicketCreate`）: `ticket_type_id`（uuid）、`user_id`（uuid）、`lottery_entry_id`（uuid、任意 — 当選した
  応募への紐づけ）
- レスポンス（`TicketRead`）: `id`、`payment_id`、`status`、`issued_code`、`reserved_at`、`payment_deadline_at`、
  `created_at`、`updated_at` が加わる
- UI: 管理者 — チケットの手動発行ツール

### `GET /tickets/mine` 🔒 fan
- レスポンス: `List[TicketRead]`
- UI:「マイチケット」ページ

### `GET /tickets/{id}` 🔒 fan
チケットの持ち主か管理者だけ。それ以外は、マネージャーも含めて `403`。
- レスポンス: `TicketRead`
- UI: チケットの詳細（例: `issued_code` を QR／バーコードのペイロードとして表示する）

### `GET /tickets/concert/{concert_id}/sales` 🔒 `console.read` (company-scoped)
フロントエンドでは未使用。
- リクエスト: クエリパラメータ `page`（デフォルト 1）、`limit`（デフォルト 10、最大 50）
- レスポンス（`TicketSalesPageRead`）: `ticket_id`、`tier`、`status`、`price`、`source`（`lottery` | `direct`）、
  `created_at` のページ分けされた `data`
- エラー: マネージャーの事務所の外なら `403`、未知の公演なら `404`

### `PUT /tickets/update/{id}` 🔒 `platform.tickets`
- リクエスト（`TicketUpdate`）: `status`、`issued_code`、`payment_id`、`payment_deadline_at`（すべて任意）
- UI: 管理者 — チケットのレコードの編集

### `DELETE /tickets/delete/{id}` 🔒 `platform.tickets`
- レスポンス: `{"msg": "Ticket deleted successfully"}`

---

## 5. マーケットプレイス — 商品、カテゴリ、アルバム／グッズの詳細、ジャンル

### `POST /categories/add` 🔒 `platform.catalog`
- リクエスト（`CategoryBase`）: `name`（str、1〜100 文字）
- レスポンス: `{"msg": "Category added successfully"}` — 作成されたカテゴリでは **ない**。`id` を得るには
  `/categories/all` を再取得する
- UI: 管理者 — カテゴリのカタログ

### `GET /categories/all` 🔓
- レスポンス: `List[CategoryRead]`（`id`、`name`、`is_resale_capped`）
- UI: グッズのカタログページのカテゴリのフィルタ／ナビゲーション。商品フォームのカテゴリの選択肢

### `PUT /categories/update` 🔒 `platform.catalog`
注: ここでは `id` はパスのセグメントではなくクエリパラメータ。
- リクエスト: クエリパラメータ `id`（uuid）+ ボディ（`CategoryUpdate`）: `name`、`is_resale_capped`（任意）
- レスポンス: `{"msg": "Category updated successfully"}`

### `DELETE /categories/delete/{id}` 🔒 `platform.catalog`
- レスポンス: `{"msg": "Category deleted successfully"}`
- エラー: 無効化されたものを含め、カテゴリに商品がある間は `400` `category_in_use`

### `GET /products/all` 🔓
- レスポンス: `List[ProductRead]`（`id`、`name`、`price`、`description`、`quantity`、`image_url`、`category` — ID では
  なく、カテゴリの *名前* の文字列。`is_active` はここでは常に `true`）。無効化された商品は含まれない
- UI: グッズのカタログのグリッド

### `GET /products/store-page` 🔓
- レスポンス（`StorePageRead`）: `products`（`List[ProductCard]`）、`groups`（`id`、`name` — アーティストのフィルタ用）。
  `ProductCard` は `id`、`name`、`price`、`description`、`quantity`、`image_url`、`category`（名前）、`album`（アルバムの
  詳細または `null`）、`genres`、`artist`（クレジットされているアイドル／グループまたは `null`）、`resale_cap_quantity`
  （ファンごとの生涯の上限。カテゴリに上限がなければ `null`）
- 無効化された商品は含まれない
- エラー: 商品がなければ `404`
- UI: ストアページ

### `GET /products/{id}/detail` 🔓
- レスポンス（`ProductDetailRead`）: `product`（`ProductCard`）、`recommendations`（`List[ProductCard]`）
- エラー: 商品が存在しない、または無効化されていれば `404`。無効化された商品は `recommendations` にも含まれない
- UI: 商品の詳細ページ

### `GET /products/manager-products-page` 🔒 `console.read` (company-scoped)
- リクエスト: クエリパラメータ `company_id`（uuid、任意、**管理者のみ** — マネージャーは常に自分の事務所のものを
  受け取り、パラメータは無視される。管理者が省略するとすべての商品を受け取る）
- レスポンス（`ManagerProductsPageRead`）: `products`（`List[ProductRead]`）— その事務所の商品。管理者は所有者のない
  商品（アルバム／グッズの詳細なし）も受け取る。無効化された商品も含まれ、各行に `is_active`（bool）がある
- エラー: トークンなしなら `401`、ファンなら `403`
- UI: マネージャー — 商品のテーブル

### `GET /products/manager-product-form-page` 🔒 `console.read` (company-scoped)
- リクエスト: クエリパラメータ `company_id`（uuid、任意、**管理者のみ** — 上と同じ）
- レスポンス（`ManagerProductFormPageRead`）: `products`（上と同じスコープ、`is_active` を含む）、`categories`、`idols`、`groups`、`colors` —
  作成／編集フォームの選択肢に必要なものすべて。マネージャーの場合、`idols` と `groups` は自分の事務所のもの。
  管理者はすべての事務所のものを受け取る。`categories`/`colors` は共有
- エラー: トークンなしなら `401`、ファンなら `403`
- UI: マネージャー — 商品の作成／編集フォーム

### `GET /products/{id}/sales` 🔒 `console.read` (company-scoped)
- リクエスト: クエリパラメータ `page`（デフォルト 1）、`limit`（デフォルト 10、最大 50）
- レスポンス（`ProductSalesPageRead`）: `order_id`、`order_status`、`order_created_at`、`quantity`、`price`、
  `line_total`（行ごとに請求した金額）のページ分けされた `data`
- エラー: マネージャーの事務所の外なら `403`、未知の商品なら `404`
- UI: マネージャー — 商品ごとの販売テーブル

### `GET /products/search/{id}` 🔓
フロントエンドでは未使用（`GET /products/{id}/detail` を使う）。
- レスポンス（`ProductWithCategoryRead`）: `id`、`name`、`price`、`description`、`quantity`、`image_url`、`category`
  （完全な `CategoryRead` オブジェクト）

### `GET /products/pagination` 🔓
- リクエスト: クエリパラメータ `page`（int、デフォルト 1）、`limit`（int、デフォルト 10、最大 50）
- レスポンス: `{"page", "limit", "count", "data": [Product...]}` — 本当のページネーションを持つ唯一のエンドポイント。
  メインのカタログページには `/all` よりこちらを優先する
- UI: グッズのカタログのグリッド、ページ分けあり

### `GET /products/filter` 🔓
- リクエスト: クエリパラメータ `category`（str、必須）、`name`（str、任意）、`min_price`（int、任意）、`max_price`
  （int、任意）、`limit`/`page`（上と同じ）
- レスポンス: `/pagination` と同じ形
- UI: フィルタ／検索を適用したグッズのカタログ

### `POST /products/add_product` 🔒 `platform.catalog` — **multipart/form-data**, not JSON
（JSON ではなく **multipart/form-data**）
作られる商品にはアルバム／グッズの詳細がないので、所有者なしでプラットフォームのものになる。マネージャーは自分の
事務所の商品を `POST /products/add_with_detail` で作る。
- リクエスト（フォームのフィールド）: `name`（str）、`price`（円の int、>0）、`description`（str）、`quantity`（int）、
  `category_id`（uuid）、`image`（ファイル、任意、アイドルの画像と同じ制約）
- レスポンス: `{"msg": "Product added successfully"}` — 新しい商品の `id` を得るには再取得する
- UI: マネージャー — 商品の作成。作成時には意図的にどの事務所にもスコープされない（`project_status_JP.md` §4 の
  項目 10 を参照）— 素の商品は、アルバム／グッズの詳細が紐づけられる（下記）まで、アイドル／グループとの結びつきを
  持たない

### `POST /products/add_with_detail` 🔒 `product.manage` (company-scoped) — **multipart/form-data**
商品とそのアルバムまたはグッズの詳細の行を 1 つのトランザクションで作成するので、商品が所有者なしのまま残ることは
ない。マネージャーの商品フォームが使うのはこれ。
- リクエスト（フォームのフィールド）: `add_product` のフィールド（`name`、`price`、`description`、`quantity`、
  `category_id`、`image`）に加えて、`detail_kind`（`album` | `merch`）、`idol_id`/`group_id`（アルバム: 少なくとも
  一方、グッズ: ちょうど一方）、アルバムのみの `release_date`、`track_count`、`format`（デフォルト `physical`）、
  グッズのみの `edition`、`color_id`
- レスポンス: `{"msg": "Product added successfully"}`
- エラー: 不正なフィールドの組み合わせなら `422`、拒否された画像なら `400`、マネージャーの事務所の外のアイドル／
  グループなら `403`

### `PUT /products/update/{id}` 🔒 `product.manage` — **company-scoped once the product has album/merch details attached**
（**アルバム／グッズの詳細が紐づけられた後は事務所スコープあり**）
- リクエスト（`ProductCreate`）: `name`、`price`、`description`、`quantity`、`image_url`、`category_id`
- レスポンス: `{"msg": "Product Updated successfully"}` — `category_id` が既存のカテゴリを参照していなければ `400`
  （`project_status_JP.md` の項目 13）
- UI: マネージャー — 商品の編集。商品が（アルバム／グッズの詳細を通じて）マネージャーとは別の事務所に紐づいていれば
  `403`

### `POST /products/{id}/image` 🔒 `product.manage` (same company-scoping as update)
（更新と同じ事務所スコープ）
商品の画像だけを置き換える。
- リクエスト: `multipart/form-data`、`image`（ファイル、必須）
- レスポンス: `{"msg": "Product image updated successfully"}`
- UI: マネージャー — 商品の編集、「写真を変更」

### `DELETE /products/delete/{id}` 🔒 `product.manage` (same company-scoping as update)
（更新と同じ事務所スコープ）
論理削除 — `is_active = false` を設定する。行と、それを参照するすべての注文の明細は残る。商品はストアとすべての
カートから消え、購入できなくなる。
- レスポンス: `{"msg": "Product Deleted successfully"}`
- UI: マネージャー — 商品のテーブルの「削除」（表示は「無効化」のほうが正確）

### `PATCH /products/activate/{id}` 🔒 `product.manage` (same company-scoping as update)
（更新と同じ事務所スコープ）
上の削除を取り消す — `is_active = true` を設定する。削除で空になったカートは元に戻らない。
- レスポンス: `{"msg": "Product activated successfully"}`
- エラー: `404`（その商品がない）、`403`（他の事務所の商品）
- UI: マネージャー — 商品のテーブルで、無効化された商品の「再有効化」

### `POST /products/bulk_products` 🔒 `platform.catalog`
作られる商品にはアルバム／グッズの詳細がないので、所有者なしでプラットフォームのものになる。
- リクエスト: `List[ProductCreate]`（JSON の配列。各項目に `category_id` が必要 — 一括では画像をサポートしない）
- レスポンス: `{"msg": "<n> bulk products added successfully"}`
- UI: マネージャー — CSV／一括インポートのツール（作るなら）

### `POST /album_details/add` 🔒 `product.manage`
既存の商品にアルバム固有のデータを紐づけるもので、これがその商品の事務所の所有関係を確立する。
- リクエスト（`AlbumDetailCreate`）: `product_id`（uuid、すでに存在していなければならない）、`idol_id`（uuid、任意）、
  `group_id`（uuid、任意 — 2 つのうちちょうど一方が必須）、`release_date`（date、任意）、`track_count`（int、任意、
  >0）、`format`（str、デフォルト `"physical"`）— ここにはジャケット画像のフィールドはない。アルバムかどうかに
  かかわらず、すべての商品の画像は `products.image_url` だけである（`POST /products/{id}/image`）。
  `database-design_JP.md` §3.16 を参照
- レスポンス（`AlbumDetailRead`）: `product_id`、`idol_id`、`group_id`、加えて基本のフィールド
- 参照している `idol_id`/`group_id` が無効化されている（`is_active=false`）なら `400` — 無効なアーティストに新しい
  リリースを紐づけることはできない（database-design_JP.md §3.3/§3.4）
- マネージャーなら `403`: 詳細の行のない商品は所有者なしなので、アイドルやグループに紐付けられるのは管理者だけ
  （マネージャーは `POST /products/add_with_detail` で、所有者のある商品を 1 回で作る）
- UI: マネージャー — 商品フォームの「これはアルバム」のトグルで、これらのフィールドを表示する

### `GET /album_details/all` 🔓
- レスポンス: `List[AlbumDetailRead]`
- UI: グッズのカタログ — アルバム固有のバッジ／フィルタ

### `GET /album_details/{product_id}` 🔓
- レスポンス: `AlbumDetailRead`
- UI: 商品の詳細ページ（アルバム版）

### `PUT /album_details/update/{product_id}` 🔒 `product.manage` (company-scoped)
- リクエスト（`AlbumDetailUpdate`）: `release_date`、`track_count`、`format`（`idol_id`/`group_id` は作成後に変更
  できない）

### `DELETE /album_details/delete/{product_id}` 🔒 `product.manage` (company-scoped)
- レスポンス: `{"msg": "Album details deleted successfully"}`

### `POST /genres/add` 🔒 `lookup.manage`
- リクエスト（`GenreCreate`）: `name`（str、1〜100 文字）
- レスポンス（`GenreRead`）: `id` が加わる
- UI: マネージャー — ジャンルのカタログ（共有、事務所ごとではない）

### `GET /genres/all` 🔓
- レスポンス: `List[GenreRead]`
- UI: アルバムの編集フォームのジャンルの選択肢

### `DELETE /genres/delete/{id}` 🔒 `platform.catalog`
- レスポンス: `{"msg": "Genre deleted successfully"}`

### `POST /genres/album_genres/assign` 🔒 `product.manage`
- リクエスト（`AlbumGenreAssign`）: `product_id`（uuid）、`genre_id`（uuid）
- レスポンス（`AlbumGenreRead`）: `product_id`、`genre_id`
- UI: アルバムの編集ページ —「ジャンル」の複数選択

### `GET /genres/album_genres/album/{product_id}` 🔓
- レスポンス: `List[AlbumGenreRead]`
- UI: アルバムの詳細ページ — ジャンルのタグ

### `GET /genres/album_genres/all` 🔓
フロントエンドでは未使用。
- レスポンス: `List[AlbumGenreRead]`（`product_id`、`genre_id`）
- エラー: ジャンルを持つアルバムがなければ `404`

### `DELETE /genres/album_genres/{product_id}/{genre_id}` 🔒 `product.manage`
- レスポンス: `{"msg": "Genre unassigned from album successfully"}`
- UI: アルバムの編集ページ — ジャンルのタグの削除

### `POST /merch_details/add` 🔒 `product.manage`
アルバムの詳細と同じパターンで、1 人のアイドルまたは 1 つのグループに紐づく公式グッズのためのもの — ペンライト、
ツアーパーカー、1 つの明確な看板のもとで販売されるものなら何でも。（元は `/lightstick_details/*` でペンライトだけに
スコープされていた。`Lightstick` カテゴリが `Merch` に統合されたときに一般化した — `database-design_JP.md`
§3.15/§3.17 を参照。リクエスト／レスポンスのフィールドの形は改名前から変わっていない。）
- リクエスト（`MerchDetailCreate`）: `product_id`（uuid）、`idol_id`（uuid、任意）、`group_id`（uuid、任意 — ちょうど
  一方）、`edition`（str、任意）、`color_id`（uuid、任意 — `idol_colors` への紐づけ）
- レスポンス（`MerchDetailRead`）: `created_at` が加わる
- 参照している `idol_id`/`group_id` が無効化されている（`is_active=false`）なら `400` — `POST /album_details/add` と
  同じルール
- マネージャーなら `POST /album_details/add` と同じく `403`: 所有者のない商品を紐付けられるのは管理者だけ
- UI: マネージャー — 商品フォームで所有者を紐づける（これがペンライトだけでなくあらゆるブランドのグッズをカバーする
  ようになった今、ペンライト固有のトグルはもう意味をなさない）

### `GET /merch_details/all` 🔓
- レスポンス: `List[MerchDetailRead]`

### `GET /merch_details/{product_id}` 🔓
- レスポンス: `MerchDetailRead`
- UI: 商品の詳細ページ（グッズ版）

### `PUT /merch_details/update/{product_id}` 🔒 `product.manage` (company-scoped)
- リクエスト（`MerchDetailUpdate`）: `edition`、`color_id`

### `DELETE /merch_details/delete/{product_id}` 🔒 `product.manage` (company-scoped)
- レスポンス: `{"msg": "Merch details deleted successfully"}`

---

## 6. ショッピング — カート、配送、注文、決済

### `POST /cart/add_cart` 🔒 fan
- リクエスト（`CartItem`）: `product_id`（uuid）、`quantity`（int、≥1）
- レスポンス（`CartRead`）: カートの行（`id`、`product_id`、`quantity`、`user_id`、`price`、
  `total_price`）— すでにカートにある商品を追加すると、重複した行を作るのではなく数量が増える
- エラー: 商品が存在しない、または無効化されていれば `404`。`400` `insufficient_stock`
- UI: 商品が表示されるあらゆる場所の「カートに追加」ボタン

### `GET /cart/see_cart` 🔒 fan
- レスポンス（`CartDetailRead`）: `{"items": [CartRead...], "total_price": int}`
- UI: カートページ／カートのドロワー

### `DELETE /cart/delete_cart/{cart_id}` 🔒 fan
`cart_id` は商品の ID ではなく、カートの行の ID（`see_cart` の `items` から）。
- レスポンス: `{"msg": "Cart item deleted successfully"}`
- UI: カートページ — 商品の削除

### `POST /shipping_addresses/add` 🔒 fan
- リクエスト（`ShippingBase`）: `address_line1`（str）、`address_line2`（str、任意）、`city`（str）、`postal_code`
  （int — **注意:** 整数型なので、英国／カナダの形式のような英数字の郵便番号は正しく保存できない。
  `project_status_JP.md` §4 の項目 5 を参照）、`state`（str）、`country`（str）
- レスポンス（`ShippingAddress`）: `id`、`user_id` が加わる
- UI: 購入手続き —「新しい住所を追加」、およびアカウント設定

### `GET /shipping_addresses/fetch` 🔒 fan
- レスポンス: `List[ShippingAddress]`
- UI: 購入手続き — 保存済みの住所の選択肢。アカウント設定 — 住所の一覧

### `GET /shipping_addresses/fetch_byid/{address_id}` 🔒 fan
- レスポンス: `ShippingAddress` — 呼び出し元自身の住所のみ。他人の ID は `404`
- UI: 住所の詳細／編集フォームの初期値

### `PUT /shipping_addresses/update/{address_id}` 🔒 fan
- リクエスト（`ShippingBase`）: 追加と同じフィールド
- レスポンス: `{"msg": "Address updated successfully"}`

### `DELETE /shipping_addresses/delete/{address_id}` 🔒 fan
- レスポンス: `{"msg": "Address deleted successfully"}`

### `POST /order/checkout` 🔒 fan
1 回の呼び出しでカートを注文と決済に変換する。**レスポンスは決済ではなく `Order`** — それ自体は
`payment_id`/`pg_order_id` を持たないので、`gateway="paypal"` の購入手続きでは、続けて
`GET /payment/status/order/{order_id}`（下記）を呼んで決済とその `pg_approval_url` を取得しなければならない。
リダイレクトの流れ全体は下の「PayPal の購入フロー」を参照。
- リクエスト（`PaymentCreate`）: `amount`（int — カートの現在の合計と等しくなければならず、サーバー側でチェック
  される）、`shipping_address_id`（uuid）、`gateway`（`"mock"` | `"paypal"`、デフォルト `"mock"`）、`simulate_succ`
  （bool、任意 — モックゲートウェイのみで、モックの成功／失敗を強制する）、`idempotency_key`（uuid、**必須** — 購入の
  試行ごとに新しいものを生成する。すでに決着した決済に対して同じキーで再試行すると、重複した注文ではなく `409` が
  返る）
- レスポンス（`Order`）: `id`、`user_id`、`shipping_address_id`、`total_price`、`status`
  （`"pending"|"confirmed"|"cancelled"` — `paypal` の購入手続きは、決済がキャプチャされるまで `"confirmed"` ではなく
  `"pending"` で返ってくる）、`created_at`、`items`（`product_id`、`product_name`、`quantity`、税込みの単価の `price`、
  行ごとに請求した金額の `line_total`。明細の `line_total` の合計は `total_price` と一致する）、`shippingstatus`（常に存在する — すべての注文は、後から遅延して
  作成されるのではなく、同じ購入手続きのトランザクションで `"pending"` の `shipping_status` 行を得る）、
  `shippingaddress`
- エラー: `404`（`cart_empty` / `address_not_found`）、`400`（`insufficient_stock`、`product_unavailable`、`amount_mismatch`、
  `unsupported_gateway`、`resale_cap_exceeded`）、`403`（`fan_only_purchase`）、`409`（`duplicate_idempotency_key`）。
  拒否されたモック決済はエラーでは **ない**: `status: "cancelled"` とともに `200` — 汎用的な「購入に失敗しました」を
  1 つ表示するのではなく、UI でこれらを区別すること
- UI: 購入手続きのページの最後の「注文を確定」の操作

### `GET /order/fetch_placed_order` 🔒 fan
- レスポンス: `List[Order]` — 各 `Order` は `status`（`"pending"|"confirmed"|"cancelled"`）、ネストした `items`
  （`OrderItem[]`: `product_id`、`product_name`（無効化された商品も保たれる）、`quantity`、`price`）、`shippingstatus`、`shippingaddress` を含む
- UI:「注文履歴」の一覧

### `GET /order/single_placed_order/{order_id}` 🔒 fan
- レスポンス: `Order`
- UI: 注文の詳細ページ

### `GET /order/shipping_status/{order_id}` 🔒 fan
- レスポンス（`ShippingStatusRead`）: `id`、`order_id`、`status`、`updated_at`（`status` が最後に変わった時刻）
- UI: 注文の詳細ページ — 配送の追跡

### `PATCH /order/update_shipping_status/{order_id}` 🔒 `platform.orders`
自由な上書き — 後戻りを含め、任意のステータスを設定できる。日常の発送処理の経路ではなく、手動の修正ツールである。
そちらは下の `PATCH /order/{order_id}/ship` を参照。
- リクエスト（`ShippingStatus` enum）: `"pending" | "processing" | "shipped" | "delivered" | "cancelled"`
- レスポンス（`ShippingStatusRead`）: 注文ではなく、上の `GET` と同じ配送のステータス
- 注文がすでに `cancelled` なら `400`。注文が `confirmed` でなく、新しいステータスが `"cancelled"` 以外の場合も
  `400`（`order_not_paid`）
- UI: 管理者 — 発送処理／配送のダッシュボード、手動の上書き

### `PATCH /order/{order_id}/ship` 🔒 `order.fulfil` (company-scoped)
日常の「発送済みにする」操作 — ボタン 1 つで、ステータスの選択肢はない。`pending`/`processing` → `shipped` にだけ
進め、対象は支払い済み（`confirmed`）の注文だけ。マネージャーは、自分の事務所の商品を少なくとも 1 つ含む注文しか発送できない（所有者のない商品はどの事務所のものとも数えない。管理者はスコープされない）。
ステータスの切り替えと同じコミットで、購入者に `order_shipped` のアプリ内通知を書き込む。
- レスポンス（`Order`）: 更新された注文全体で、`POST /order/checkout` のレスポンスと同じ形 —
  `shippingstatus.status` は `"shipped"` になり、`updated_at` も新しくなる
- エラー: `404`（注文が存在しない）、`403`（マネージャーの事務所の商品がこの注文にない）、`400`（注文が
  `pending`/`processing` でない — すでに発送済み／配達済み、またはキャンセル済み）、`400` `order_not_paid`（注文の
  ステータスが `confirmed` でない: 未払いまたは放置された PayPal の注文、あるいはキャンセル済みの注文）
- UI: マネージャーの注文ページ — 注文の行ごと、または注文の詳細ページの「発送」ボタン。注文の `status` が
  `"confirmed"` のときだけ表示する

### `GET /order/manager-orders-page` 🔒 `buyer.read` (company-scoped)
- リクエスト: クエリパラメータ `page`（デフォルト 1）、`limit`（デフォルト 10、最大 50）、`company_id`（uuid、
  管理者のみ — マネージャーは常に自分の事務所のものを受け取る）
- レスポンス（`ManagerOrdersPageRead`）: `id`、`buyer_name`、`buyer_email`、`status`、`created_at`、`items`（この事務所の
  明細のみ。管理者は所有者のない商品の明細も受け取る）、`company_total`（それらの明細の `line_total` の合計）、`shippingstatus` の
  ページ分けされた `data`
- UI: マネージャー — 発送待ちの注文

### `GET /payment/status/order/{order_id}` 🔒 fan
注文の決済の読み取り専用の取得。その注文の決済がない、または注文が呼び出し元のものでなければ `404`。
- レスポンス（`PaymentResponse`）: `id`、`order_id`、`ticket_id`（ここでは null — チケットの決済でのみ設定される）、
  `user_id`、`amount`、`status`（`"pending"|"success"|"failed"|"cancelled"`）、`payment_gateway`（`"mock"|"paypal"`）、
  `is_paid`、`pg_order_id`、`pg_payment_id`、`pg_signature`、`pg_approval_url`（PayPal のリダイレクトのリンク — 下記
  参照。`"mock"` の場合や決済が決着した後は常に `null`）、`created_at`、`updated_at`
- UI: 注文の詳細／購入完了ページ — 非同期のゲートウェイを待つ間、これをポーリングする

### `GET /payment/status/ticket/{ticket_id}` 🔒 fan
上と同じ `PaymentResponse` の形で、代わりに `ticket_id` で取得する（`order_id` は null、`ticket_id` が設定される）。
一般販売のチケットの購入でも同じように使う。

### `GET /payment/status/all` 🔒 fan
- レスポンス: `List[PaymentResponse]` — ファンに決済がなければ `[]`
- UI:「支払い履歴」ページ（注文とは別に表示するなら）

### PayPal checkout flow (redirect + capture)
（PayPal の購入フロー: リダイレクト + キャプチャ）

以下はすべて、`POST /order/checkout`、`POST /tickets/checkout`、または `POST /tickets/{ticket_id}/checkout` に
`gateway="paypal"` を渡した場合にのみ当てはまる。モックゲートウェイはその 1 回の呼び出しで同期的に決着するが、PayPal は
そうではない — ファンはまずアプリを離れて、PayPal のサイトで決済を承認しなければならない。

1. **購入手続き** — `gateway="paypal"` で `POST /order/checkout`（または `/tickets/checkout`）。注文／チケットは
   `"pending"` で返ってくる — エラーではなく、これは想定どおりで、止まった状態ではない。
2. **承認リンクの取得** — `GET /payment/status/order/{order_id}`（または `.../ticket/{ticket_id}`）を呼び、レスポンスから
   `pg_approval_url` を読む。
3. **ファンをリダイレクトする** — `pg_approval_url`（この API ではなく `paypal.com` のページ）へ。これは API 呼び出し
   ではなくページ全体のリダイレクトである — 他のリダイレクト型の決済フローと同じく、ファンをサードパーティの購入
   手続きに送るものとして扱う。
4. **ファンが承認し、PayPal がフロントエンドのルートへリダイレクトで戻す** —
   `{FRONTEND_BASE_URL}/payment/paypal/return`（`app/utils/paypal_client.py::create_order` で設定）。PayPal はクエリ
   パラメータとして `token`（PayPal の注文 ID — `pg_order_id` と同じ値）と `PayerID` を付ける。
5. **キャプチャ** — ステップ 4 のフロントエンドのルートが `POST /payment/paypal/capture/{pg_order_id}` を呼ぶ（`token`
   クエリパラメータを `pg_order_id` として使う）🔒 fan。レスポンスは更新された `PaymentResponse` — `status` は
   `"success"`、`"failed"`、まれに `"pending"` のままになる。`"pending"` は、まだ確実な答えがないことを
   表す: PayPal がキャプチャを審査のために保留しているか、答えが失われた。お金はまだ動くかもしれず、席や在庫は確保された
   ままになる。バックエンドが後で決着させる（Webhook、または 5 分ごとのジョブ）ので、フロントエンドは決済ステータスを
   あと数回読み、それでも pending なら失敗ではなく「処理中」と伝えるべき。`"failed"` は、拒否されたキャプチャに加えて、支払い対象がなくなったために
     キャプチャできない決済も表す: 券種が売り切れた、商品の在庫が足りなくなった、ファンが注文した後で商品が販売停止に
     なった。これらの場合、何もキャプチャされず、お金は動かず、チケットや注文はすでに `"cancelled"` になっているので、
     フロントエンドは手元のコピーを更新すべき。レスポンスに理由のフィールドはない。
   - ここでの `404` の意味: 見つからない、すでに決着済み（例: 下の Webhook がこの呼び出しより先に処理した — これは
     表に出すべきエラーではなく、普通の競合として扱う）、または決済が呼び出し元のものではない。
   - `409`: `payment_not_approved`（ファンはまだ承認して支払える）、または `payment_in_progress`（同じ抽選の当選に
     対する別の決済が処理中）。
6. **キャンセル**: ファンが PayPal 側で取りやめた場合、PayPal は `token` とともに
   `{FRONTEND_BASE_URL}/payment/paypal/cancel` にリダイレクトする。フロントエンドはその `token` で
   `POST /payment/paypal/cancel/{pg_order_id}`（下記）を呼ぶ。
7. **放置された購入手続き** — ファンが PayPal のタブを閉じただけの場合、どちらのエンドポイントも呼ばれない。その
   購入手続きは、そのファンが次に購入手続きをしたときにキャンセルされる: `POST /tickets/checkout` は、同じ公演の
   一般販売のチケットについての、本人の pending の PayPal の購入手続きをキャンセルし、`POST /order/checkout` は本人の
   pending の PayPal の注文をキャンセルする。二度と戻らないファンの場合は `"pending"` の行が残るが、在庫も席も確保
   しない。抽選の当選はこの方法ではキャンセルされない: 自身の支払い期限まで席を保つ。

### `POST /payment/paypal/cancel/{pg_order_id}` 🔒 fan
呼び出し元の pending の PayPal の決済と、それが支払おうとしていたものをキャンセルする。
- リクエスト: パスの `pg_order_id` — PayPal がキャンセル URL に付ける `token` クエリパラメータ
- レスポンス: `status: "cancelled"` の `PaymentResponse`。一般販売のチケットは `"cancelled"` になる（ファンは再び
  購入できる）。注文は `"cancelled"` になり、発送ステータスも `"cancelled"` になる。抽選の当選のチケットは期限まで
  `"pending_payment"` のままなので、ファンは新しい支払いを始められる
- エラー: 決済が存在しない、呼び出し元のものでない、PayPal のものでない、またはもう pending でない（キャプチャ済み
  またはキャンセル済み）ときは `404`（キャプチャと同じ）。決済が承認済みで処理中のときは `409` `payment_in_progress`
  になり、キャンセルされない。1 分に 5 回を超えると `429`
- UI: `/payment/paypal/cancel` ページの読み込み時

### `POST /payment/paypal/webhook` 🔓 (PayPal signature-verified)
（PayPal の署名で検証）
**フロントエンドがこれを直接呼ぶことはない** — このエンドポイントは、PayPal 自身のサーバー間の配信のためだけに存在する。
`CHECKOUT.ORDER.APPROVED` は、ステップ 5 が起きなかった場合（ファンが承認後にタブを閉じた）に決済をキャプチャする。
`PAYMENT.CAPTURE.*` のイベントでは、バックエンドが PayPal に注文を照会するだけ。イベントは遅れて、2 回、または順番が
入れ替わって届くことがあるためである。その他のイベントは無視する。することが残っていなければ `200` を、PayPal に
接続できないときは `502` `payment_gateway_unavailable` を返し、PayPal にイベントを再送させる。

## 7. 通知

WebSocket／SSE のレイヤーは存在しない — これはショートポーリングの設計である（database-design_JP.md §3.19）。
プッシュの仕組みを持たないクライアントは、一定の間隔（15〜30 秒を推奨。タブ／アプリがバックグラウンドにある間は
止める）で `GET /notifications/unread-count` をポーリングし、毎回通知の本文全体を再取得するのではなく、件数が
増えたときにだけ重い `GET /notifications/mine` を取得すべきである。

### `GET /notifications/unread-count` 🔒 fan
軽く、ポーリングされることを想定している — 上記参照。ユーザーごとに 30 リクエスト／60 秒でレート制限されており、
まともなポーリング間隔よりはるかに上である。ここでの `429` は、クライアントのポーリングが積極的すぎることを意味し、
ユーザーに表示すべき本当のエラーではない。
- レスポンス（`NotificationUnreadCount`）: `{"count": int}`
- UI: ナビゲーションバーの通知ベルのバッジ

### `GET /notifications/mine` 🔒 fan
- クエリ: `unread_only`（bool、デフォルト `false`）
- レスポンス: `List[NotificationRead]` — `id`、`user_id`、`type`
  （`"order_confirmation"|"order_shipped"|"ticket_confirmation"|"lottery_registered"|
  "lottery_draw_triggered"|"lottery_draw_failed"|"lottery_draw_completed"|"lottery_result"|
  "lottery_payment_reminder"|"lottery_payment_confirmation"|"event_reminder"|"password_reset"`）、
  `order_id`/`ticket_id`/`lottery_entry_id`/`concert_id`（`type` に応じてちょうど 1 つが設定される）、`status`、
  `sent_at`、`is_read`、`read_at`、`created_at`
- 何もなければ（または `unread_only` に一致するものがなければ）`[]` を返す
- UI: 通知のフィード／ドロップダウン

### `POST /notifications/{notification_id}/read` 🔒 fan
- レスポンス: `NotificationRead`（更新後）
- エラー: `404`（見つからない）、`403`（他のユーザーのもの）
- UI: クリック／閉じる操作で 1 件の通知を既読にする

### `POST /notifications/read-all` 🔒 fan
- レスポンス: `{"msg": "<n> notification(s) marked as read"}`
- UI:「すべて既読にする」の操作

## 8. お問い合わせ（contact form、お問い合わせ）

### `POST /inquiries/submit` 🔓 (auth optional)
（認証は任意）
誰でも送信できる。有効な `Authorization` ヘッダーが送られた場合、お問い合わせはそのアカウントに紐づけられる。
どちらの場合も `email` フィールドは必須。
- ボディ（`InquiryCreate`）: `email`（有効なメールアドレス）、`topic`
  （`"tickets"|"lottery"|"orders"|"payment"|"account"|"other"`）、`content`（文字列、5〜2000 文字。Unicode のコード
  ポイントで数え、長さのチェックの前に、全角スペース `U+3000` を含む前後の空白が取り除かれる）。最小が 5 なのは、
  完結した日本語の質問がとても短いことがあるため。
- `email` は通常の（半角の）文字でなければならない。全角の `＠` や文字は `422` になるので、フロントエンドは送信前に
  メールアドレスを NFKC で正規化すべきである。
- レスポンス（`InquiryCreated`）: `{"id": uuid, "msg": "Your inquiry has been received"}`
- 副作用: `email` 宛てに、トピックと参照 ID を含む確認メール（メッセージ本文は決して含めない）。直近 1 時間にすでに
  3 通の確認メールを受け取ったアドレスにはそれ以上メールが送られないが、レスポンスは引き続き `200` で、お問い合わせ
  も保存される。そのため、UI の文言でユーザーにメールを約束しないこと。
- エラー: `422`（検証: 不正なメールアドレス、未知のトピック、内容が短すぎる／長すぎる）、`429`（同じアカウント、
  ゲストなら同じ IP から、10 分あたり 3 件を超える送信。`detail` に何秒待てばよいかが書かれている）
- UI: お問い合わせページのフォーム

### `POST /inquiries/instant-answer` 🔓 (auth optional)
（認証は任意）
サイトの FAQ だけから取った AI の回答で、ユーザーがお問い合わせフォームを送信する前に表示することを想定している。
何も保存されない。ログイン中のユーザーはアカウントごとに、ゲストは IP ごとにレート制限される。
- ボディ（`InstantAnswerRequest`）: `topic`（`/inquiries/submit` と同じ値）、`content`（5〜2000 文字、
  `/inquiries/submit` と同じルール）、`lang`（`"en"` または `"ja"`、デフォルト `"en"`）。
- `lang` はどの FAQ を使うかを選ぶ: `app/content/faq.md`（`en`）または `app/content/faq.ja.md`（`ja`）。UI の現在の
  言語を送ること。回答は質問の言語で返ってくるので、`lang: "en"` でも日本語の質問には日本語の回答が返るが、`lang` を
  一致させるとサイト自身の言い回しに最も近くなる。
- レスポンス（`InstantAnswerRead`）: `{"answerable": bool, "answer": string | null}`。`answer` は `answerable` が `true`
  のときだけ設定される。
- `answerable: false` は、表示するものがないすべてのケースをカバーする: FAQ がその質問をカバーしていない、機能が
  オフになっている（`ANTHROPIC_API_KEY` がない）、または AI の呼び出しが失敗した。これは決してエラーではない。
  単にフォームを表示すること。
- エラー: `422`（検証）、`429`（10 分あたり 5 リクエストを超える）。`429` はエラーを表示するのではなく、
  `answerable: false` と同じように扱うこと。
- 数秒かかることがある。読み込み中の状態を表示し、ユーザーがそのまま送信に進めるようにすること。
- UI: お問い合わせページで、質問の入力と送信ボタンの間。回答が AI によって生成されたものであることを表示すること。

## 9. 分析（マネージャー／管理者）

### `GET /analytics/concerts/{concert_id}` 🔒 `console.read` (company-scoped)
1 つの公演の売上と抽選のファネルを、分析のファクトから読む。数字は実際の購入から最大で ETL の 1 間隔（デフォルト 60 秒）
遅れる。
- レスポンス（`ConcertAnalyticsRead`）: `concert_id`、`tickets_sold`、`revenue`（円、税込み）、`by_day`
  （`[{day, sale_method, tickets_sold, revenue}]`、日付は日本時間）、`lottery`
  （`{entries, wins, losses, paid_wins, win_rate, payment_rate}`。率は割るものができるまで `null`）
- エラー: `403`（ファンは `forbidden`、他の事務所のマネージャーは `other_company`）、`404`（未知の公演）、
  `429`（毎分 30）
- UI: コンソールのイベントの分析ページ（`/console/events/:id/analytics`）
