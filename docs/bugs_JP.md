# バグ／コードスメル — 監査バックログ

[English](bugs.md) | 日本語

認証、購入／決済、チケット、抽選、キャッシュ、ストレージのコードを静的に読み通した結果（2026-09-24）です。
**稼働中のアプリやテスト実行で再現したものではありません** — 各項目は実行時に観測したものではなく、コード上で
追跡したものです。修正したら項目にチェックを付けてください（または `project_status_JP.md` §4 に移してください）。

未解決の項目はすべて 2026-11-13 にコードと照らして読み直しました（今回も静的な確認で、実行はしていません）。
いずれも現在も当てはまります。この見直しで行番号の参照を直し、以下の **レビュー** の注記と #30〜#32 を追加しました。

## 🔴 致命的

- [x] **1. 注文ごとに `shipping_status` 行が重複する** — 修正済み（`project_status_JP.md` §4 の項目 43 を参照。
  マイグレーション `a9d3f5b7c1e2`、その後結合テストスイートと CI で Postgres に対して適用済み）。`OrderService.checkout`
  （`order_service.py:98`）が 1 行挿入するようになったが、`PaymentService.create_payment`（`payment_service.py:54`）が
  すでに挿入しており、`finalize_paypal_payment`（210 行目）がさらにもう 1 行追加する。`UNIQUE(order_id)` がなく、
  `Order.shippingstatus` は `uselist=False` なので、どの行が読み込まれるかは不定 — 決済が拒否された注文が `pending` と
  して読まれ、発送されてしまうことがある。`project_status_JP.md` の項目 43 の前提（「shipping_status 行を挿入する処理が
  なかった」）は誤り。修正 + 一意制約を追加する。
- [x] **2. 商品を削除すると注文履歴が削除される。** `order_items.product_id` は `ON DELETE CASCADE`
  （`models/marketplace/order.py:34`）で、`delete_product` はハードデリートする（`product_service.py:201`）。どの
  マネージャーでも、所有者のないグッズに対してこれを実行できる。項目 17 と同じ種類。
  **修正済み**（`project_status_JP.md` §4 の項目 51）: 商品は新しい `products.is_active` フラグによる論理削除に
  なり、`orders_items.product_id` は `ON DELETE RESTRICT` になったので、注文されたことのある商品の削除はデータベースが
  拒否する。カテゴリ経由の同じ穴も塞いだ: `products.category_id` は `RESTRICT` になり、`delete_category` は商品が
  残っているカテゴリを拒否する。残りの課題: #33。
- [x] **3. カートの IDOR。** **修正済み**: クエリが `Cart.user_id` でもフィルタするようになった。
  `CartService.remove_cart`（`cart_service.py:51`）は `Cart.id` だけでフィルタしており、`user_id` は受け取るが使われて
  いない — どのユーザーでも他人のカートの行を削除できる。
- [x] **4. 抽選への応募が受付期間とキャンペーンのステータスを無視する。** `_stage_entry`
  （`lottery_entry_service.py:31`）は `entry_start_at`/`entry_end_at`/`status == open` をチェックせず、それをする
  トリガーもない。抽選後の応募は永久に `pending` のまま残り、`_unresolved_lottery_entry` を通じてその公演の一般販売での
  購入をブロックする。
  **サービスで修正済み**: `_stage_entry` はキャンペーンを `FOR SHARE` で読み込み、`status == open` かつ現在時刻が
  受付期間内でない限り応募を拒否する。共有ロックにより、応募と抽選の `FOR UPDATE` が直列化される。
  `tests/integration/events/test_lottery_apply_window.py` は実際の Postgres に対してこの 2 つを競合させる（ロックを
  外すと失敗する）。未解決の点: DB トリガーによる保険はなく、open でないキャンペーンで `pending` のまま止まっている
  既存の応募は一度きりのクリーンアップが必要。
- [x] **5. 希望の編集で公演の抽選が壊れる。** `set_preferences`/`clear_my_preferences` は pending の応募があっても
  動作し、その後抽選の `next(p for p in preferences ...)`（`lottery_draw_service.py:55`）が `StopIteration` を送出して
  全員分の抽選が中断される。受付終了後の順位の付け直しも許してしまう。
  **修正済み**: `set_preferences`/`clear_my_preferences` は `_check_ranking_change_allowed` を実行する。現在と新しい
  ティアのキャンペーンを `FOR SHARE` で読み込み、終了済み／抽選済みのキャンペーンがあれば変更を拒否する。新しく順位を
  付けるティアにはすべて、受付期間が始まっている open なキャンペーンが必要（ファンは既存のキャンペーンを通じて順位を
  付ける）。pending の応募があるティアの削除は拒否される。
  `tests/integration/events/test_lottery_preference_guard.py` が実際の Postgres に対してこれをカバーしており、抽選の
  ロックとの競合も含む（ロックを外すと失敗する）。
- [x] **6. 同じファンが 1 つのティアで 2 回当選しうる。** `max_entries_per_user > 1` の場合、
  `sample(candidates, ...)` が同じユーザーの 2 つの応募を選ぶことがあり（`won_user_ids` は候補を組み立てるときにしか
  チェックされない）、`trg_tickets_one_per_concert` がコミット全体を失敗させる。
  **緩和済み**: このフィールドは `LotteryCampaignCreate`/`Update` から削除されたので、DB のデフォルト値 1 のままになる。
  抽選自体はまだユーザー単位で重複を除いていない。このフィールドを再び公開する前にそれを修正すること。すでに 1 より
  大きく設定されている行は変更されていない。`SELECT id FROM lottery_campaigns WHERE max_entries_per_user > 1` で確認する。
- [x] **7. IP ベースのレート制限が偽装可能。** `ProxyHeadersMiddleware(trusted_hosts="*")`（`main.py:70`）により、
  uvicorn 0.38 は `X-Forwarded-For` の *一番左* のホップを採用するが、これはクライアントが制御できる（Render は追記する
  だけで、取り除かない）。ヘッダーを変え続けることで、ログイン／登録の制限を回避できる。
  **修正計画あり:** `docs/plans/rate-limit-client-ip_JP.md`。
  **レビュー:** 「致命的」より「高」に近い — ログイン／登録の制限は破れるが、それだけでデータが漏れることはない。
  **修正済み**（`project_status_JP.md` §4 の項目 49）: `ProxyHeadersMiddleware` を削除した。
  `rate_limit.client_ip()` が `X-Forwarded-For` の右から `TRUSTED_PROXY_HOPS` 番目のエントリを読み、ログインと
  パスワード再設定の依頼にはメールアドレスごとの制限も加わった。Render では `TRUSTED_PROXY_HOPS=3`
  （2026-11-14 に計測: 訪問者、Cloudflare、Render のプロキシ）。偽のヘッダーを変え続けた 12 回のログインは、
  11 回目から 429 を返した。
- [ ] **8. 行ロックを保持したままの PayPal キャプチャ、突き合わせ処理なし。** `finalize_paypal_payment` は、
  payment/ticket_type/products に対する `FOR UPDATE` を保持したまま `capture_order`（ネットワーク呼び出し、タイムアウト
  10 秒）を呼ぶ（`payment_service.py:153`、`:182`）。PayPal がキャプチャしたのにレスポンスがタイムアウトした、または
  こちらのコミットが失敗した場合 → 課金済みなのに DB は `pending`。Webhook が再び `capture_order` を呼ぶ → 422 already
  captured → 500 → 3 日間リトライされ、決して解決しない。Webhook は再キャプチャするのではなく、イベントを適用すべき。
  #30、#32 とあわせて設計する（同じ関数、同じ PayPal 呼び出し）。
  **計画:** `plans/paypal-reconciliation_JP.md`（2027-01-02 提案）。
  #36 の残りもここで扱う: `capture_order` と `verify_webhook_signature` は `httpx` のエラーを処理されない 500 として
  出す。購入手続きのような単純な 502 にはできない: タイムアウトしたキャプチャはファンに課金済みかもしれず、
  `ORDER_NOT_APPROVED` / `ORDER_ALREADY_CAPTURED` は個別の処理が必要なので、何を返すかは PayPal との突き合わせ次第。
  #32 が pending のまま残したキャプチャの決着もここで扱う: 決済はキャプチャ ID 付きで `pending` のままで、現在は後の
  キャプチャ呼び出しや Webhook が再キャプチャして `ORDER_ALREADY_CAPTURED` になる。Webhook は代わりに
  `PAYMENT.CAPTURE.COMPLETED` / `DENIED` を適用すべき。

## 🟠 高

- [x] **9. 同期的な処理をする `async def` のルート。** 161 個の非同期ハンドラーすべてが、同期的な SQLAlchemy、bcrypt、
  PayPal の httpx、boto3 を呼んでいる → イベントループをブロックする。素の `def` のルートならスレッドプールを使う。
  **ハンドラーは修正済み**: すべてのルートハンドラー（現在 163 個）は `def`（`architecture_JP.md` §2）。何かを await
  していた 6 個も変換した: `storage.save()` は同期になり、Webhook は非同期の依存性でボディを読む。アップロードと
  Webhook がスレッドプールで実行されることを TestClient で確認済み。S3 へのアップロードは最大で MAX+1 バイトしか
  読まなくなった（下記の「ファイル全体をメモリに読み込む」スメルを修正）。
  - ~~`app/db/session.py` で `pool_size`/`max_overflow` を明示的に設定する~~ — 対応済み（5 + 5、タイムアウト 10 秒）
- [x] **10. `DEBUG` のデフォルトが `True`**（`settings.py`）で、`deployment_JP.md` や `email_sender.py` のコメントと
  矛盾している。`DEBUG` が設定されていない環境では、リセットトークンがログに出力され、メールは送信されない。
  **修正済み**: `DEBUG` のデフォルトは `False` になり、`deployment_JP.md` と一致した。
- [x] **11. Redis の障害 → 500。** `CacheService` に `RedisError` の処理がない。無効化はコミット後に実行されるので、
  実際には成功した注文で購入／決済が 500 になる。
  **修正計画あり:** `docs/plans/redis-outage_JP.md`（読み取りのフェイルオープン、ベストエフォートの無効化とメール
  送信、クライアントのタイムアウト）。
  **修正済み**（`project_status_JP.md` §4 の項目 56）: キャッシュの読み取りは Postgres にフォールバックし、コミット後の
  キャッシュのクリアはログに出してスキップし、トランザクションメールはベストエフォートになり、抽選はキューに入れられ
  ないときに 503 を返し、Redis の呼び出しは 1 秒でタイムアウトする（再試行 1 回、最悪でも約 2 秒）。
- [x] **12. 放置された一般販売の PayPal チケットがファンを締め出す。** `pending_payment` は有効なものとして数えられる
  （`ticket_service.py:54`）が、一般販売のチケットには期限も掃除処理もない。
  **掃除処理なしで修正済み**（`project_status_JP.md` §4 の項目 55）: 同じ公演についてのファンの次の `checkout_ticket`
  が、本人の pending の一般販売の PayPal の購入手続きをキャンセルし、新しい `POST /payment/paypal/cancel/{pg_order_id}`
  が、PayPal で取りやめたときにそれをキャンセルする。pending の一般販売のチケットは席を確保しないので、他に必要な
  処理はない。
- [x] **13. 転売防止の上限がキャンセル／拒否された注文も数える**（`order_service.py`、ステータスのフィルタなし）。
  ~~ロックの前に計算されている（並行した購入が両方とも通過しうる）~~ — **競合は修正済み**: `checkout` はカートの
  商品に対する `FOR UPDATE` の後に上限をチェックし、`fn_enforce_resale_cap` は合計の前に（購入者, 商品）で
  `pg_advisory_xact_lock` を取る（マイグレーション `d4a7c9e2f1b5`）ので、トリガー単体でも成り立つ。
  `tests/integration/marketplace/test_resale_cap_concurrency.py` で競合をテスト済み。ステータスのフィルタの方は
  まだ未解決。放置された PayPal の購入がこれを悪化させる: それぞれが永久に上限に数えられる `pending` の注文を残す
  （#27）ので、ファンは 1 つも所有していないのに `ResaleCapExceededError` に当たることがある。`confirmed` の注文だけを
  数えるべき。
  **スコープ外**: ユーザーによるキャンセルの経路（`cancel_placed_order`）はフロントエンドで使われておらず、現在の
  スコープに入っていない。ただし、拒否されたモック決済（`payment_service.py:34`）と放置された PayPal の注文（#27）は、
  そのエンドポイントがなくても上限に数えられる点に注意。
  **レビュー:** 修正はサービスのフィルタだけでは足りない。`fn_enforce_resale_cap` もステータスのフィルタなしで
  すべての注文を合計しているので、別途マイグレーションが必要。また、`confirmed` の注文だけを数えるようにすると、
  ファンはそれぞれ上限内に収まる `pending` の PayPal 注文を複数作り、すべてキャプチャできてしまう —
  `finalize_paypal_payment` がキャプチャの前に上限を再チェックする必要がある。
  **修正済み**（`project_status_JP.md` §4 の項目 58）: 上限はキャンセルされた注文を除くすべての注文を数える。これは
  `OrderService._units_already_ordered` と `fn_enforce_resale_cap`（マイグレーション `e8b4d6f0a2c5`）の両方で行う。
  pending の注文は引き続き数えるので、pending の PayPal 注文はその数量を確保しており、キャプチャ時の再チェックは
  不要。ファン本人の古い pending の PayPal 注文は、次の購入手続きで、上限のチェックより前にキャンセルされる。
- [x] **14. `cancel_placed_order` が在庫の戻し、返金、商品キャッシュの破棄を行わない。**
  **スコープ外**: フロントエンドはこのエンドポイントを使っておらず、現在のスコープに入っていない。
  **レビュー:** ルート自体は今も有効。`PATCH /order/cancel/{order_id}`（`router/marketplace/order.py:80`）には
  レート制限がなく、ファンは支払い済みで未発送の自分の注文を、返金も在庫の戻しもなくキャンセルできる。サービスが
  完成するまで、このルートを削除するか無効にする。
  **緩和済み**（`project_status_JP.md` §4 の項目 50）: このルートは登録されなくなったので、この関数を呼び出せる
  ものはない。関数自体は変更していない。再びルートを登録する前に、関数を完成させること（返金、在庫の戻し、
  キャッシュ）。
- [x] **15. カートの価格のずれ。** 商品を再度追加すると `total_price` は現在の価格で更新されるが、`Cart.price` は古い
  まま残る（`cart_service.py` の add_to_cart）。購入時は注文合計に `total_price` を、明細に `price` を使う → 両者が
  一致しない。
  **修正済み**: 商品を再度追加すると行の価格が付け直される（`price` と `total_price` の両方を現在の価格から）。
- [x] **16. コミット前にメールが送信される**（`checkout_ticket` / `checkout_won_ticket`）。
  **修正済み**: どちらの購入も `commit_or_raise` の後にだけ確認メールを送る。ユニットテストがその順序と、コミットが
  失敗したら何も送信されないことをチェックしている（古いコードに対しては失敗する）。
- [x] **17. Webhook の `KeyError`**: `resource.supplementary_data.related_ids.order_id` を持たないイベントタイプで
  発生 → 500 → PayPal がリトライする。
  **修正済み**: `paypal_client.order_id_from_webhook` は `CHECKOUT.ORDER.*`（`resource.id`）または
  `PAYMENT.CAPTURE.*`（`supplementary_data`）のイベントから注文 ID を読む。それ以外は 200 を返して無視する。注文 ID が
  見つかった後の処理は変わっていない（#8）。
- [x] **26. 未払いの PayPal の注文が発送できてしまう。** PayPal の経路は、支払いの前に注文の `shipping_status` 行を
  `pending` で作成し（`payment_service.py:51`）、`ship_order` は `order.status` ではなく発送ステータスだけをチェック
  する（`order_service.py:202`）。放置された、またはまだキャプチャされていない注文がマネージャーの注文ページに表示され、
  発送済みにできてしまう。`ship_order` で `order.status == confirmed` を必須にすべき。
  **レビュー:** 延期を取り消す — このガードは #12 にも #27 にも依存しない（チェック 1 つとテスト 1 つ）。
  `update_shipping_status`（`order_service.py:164`）にも同じチェックが必要。
  **修正済み**（`project_status_JP.md` §4 の項目 50）: `ship_order` は `confirmed` でない注文をすべて
  `400 order_not_paid` で拒否する。管理者用の `update_shipping_status` も、変更先が `cancelled` の場合を除いて
  同じように拒否する。
- [ ] **30. PayPal の `create_order` が行ロックを保持したまま実行される。** #8 と同じ種類で、キャプチャではなく
  購入時に起きる。`OrderService.checkout` はカートの商品を `FOR UPDATE` でロックし（`order_service.py:69`）、
  `checkout_ticket` はユーザーとチケット種別をロックする（`ticket_service.py:91`、`:99`）。どちらもその後、コミットの
  前に `create_payment` / `create_ticket_payment` を通じて `create_order`（ネットワーク呼び出し、タイムアウト 10 秒）を
  呼ぶ（`payment_service.py:46`、`:94`）。PayPal の呼び出しが遅いと、その商品やティアの他のすべての購入がブロック
  される。2026-11-13 のレビューで発見。
- [x] **28. `GET /shipping_addresses/fetch_byid/{id}` が常に 500 になり、所有者のチェックもない。**
  このルート（`app/router/marketplace/shipping.py:30`）には `get_current_user` の依存性がないのに、リミッターは
  `request.state.user` を読む `user_key` を使っている → `AttributeError`（リミッターは `RedisError` しか捕捉しない）→
  すべての呼び出しで 500。`TestClient` で確認（2026-09-29）。その裏で、`ShippingService.get_address_by_id` は ID だけで
  フィルタしているので、500 が修正されると他のユーザーの住所に対する IDOR になる。修正: 兄弟の `update`/`delete` の
  ルートと同じく、`get_current_user` を追加して `user_id` でフィルタする。
  **修正済み**（`project_status_JP.md` §4 の項目 47）: このルートはログインを必須とし、所有者でフィルタするように
  なった。兄弟の `update`/`delete` のクエリにも同じ穴（`user_id==user_id`、常に真）があり、あわせて修正した。

## 🟡 中

- [x] **18.** `change_password_process` がリフレッシュトークンを失効させない（リセットは失効させる）。
  **レビュー:** 現状の影響は小さい — `create_tokens` がログイン時に他のすべてのトークンを失効させるので、その時点で
  有効なトークンは使用中の 1 つだけ。問題になるのは、そのトークン自体が盗まれている場合。
  **修正済み**（`project_status_JP.md` §4 の項目 54）: 変更時にすべてのリフレッシュトークンを失効させ、その後
  `PUT /profile/change-password` が呼び出し元に新しいセッション（新しいリフレッシュ用 Cookie と、レスポンス内の
  アクセストークン）を発行する。盗まれたコピーは無効になり、ユーザーはログインしたままになる。
- [x] **19.** パスワードリセットの JWT が期限切れまで再利用できる（`jti` やパスワードハッシュとの紐付けがない）。
  **修正済み**（`project_status_JP.md` §4 の項目 54）: リセットトークンは、発行時のパスワードハッシュのフィンガー
  プリントを持ち、ハッシュが変わると `set-password` がそれを拒否する。リンクは 1 回だけ使え、別の方法でパスワードが
  変わった場合も早めに無効になる。マイグレーションは不要。
- [x] **20.** リフレッシュトークンが平文で保存されている。ログインのたびに他のすべてのセッションが失効する
  （`auth_service.py` の `create_tokens`）。
  **レビュー:** 欠陥なのは平文での保存だけ。1 ユーザー 1 セッションは文書化された設計（`create_tokens` のコメントを
  参照）。
  **修正済み**（`project_status_JP.md` §4 項目 64）: テーブルはトークンの SHA-256 を保存する（`refresh_tokens.token_hash`、
  一意インデックス）。既存の行はその場でハッシュ化したので、誰もログアウトされなかった。1 ユーザー 1 セッションは変わらない。
- [x] **21.** `get_current_user`: `sub` がないと `uuid.UUID(payload.get("sub"))` が 500 になる。存在しないユーザーは
  401 ではなく 404 を返す。
  **修正済み**: `sub` がない、または不正な形式の場合と、存在しないユーザーの場合はすべて 401 を返す
  （`get_current_user_optional` では `None`）。
- [x] **22.** レートリミッターの `INCR` + `EXPIRE` がアトミックでない（間でクラッシュすると → キーが期限切れに
  ならない）。`user_key` は暗黙的に `get_current_user` が先に実行されることに依存している。
  **半分修正済み**: カウンターは 1 つの `MULTI` トランザクション（`SET key 0 EX window NX` + `INCR`）で TTL 付きで
  作成・加算されるので、有効期限なしで存在することはない。`user_key` の順序への依存はまだ未解決。
  **修正済み**（`project_status_JP.md` §4 の項目 52）: `rate_limit()` は、`user_key` のリミッターを
  `get_current_user` に、`user_or_ip_key` のリミッターを `get_current_user_optional` に依存させるので、ルートの
  依存性の順序は問題にならなくなった。逆の順序で書くと、以前は `user_key` が 500 になり、`user_or_ip_key` は
  ログイン済みのユーザーをゲストの IP のバケットに入れていた。
- [x] **23.** ページネーションされたページが `count=len(data)`（合計ではなくページのサイズ）を返す。マネージャーの注文ページは
  すべての商品と注文の ID をメモリに読み込んでいた。**修正済み**（`project_status_JP.md` §4 項目 60 と 62）:
  5 つのエンドポイントすべてがページをまたぐ合計を返し、マネージャーの注文ページは絞り込み、件数、ページングを SQL で行う
  （事務所の商品のサブクエリ 1 つ）。読み込むのはそのページの注文と商品だけ。
- [ ] **24.** 抽選の計算量が O(応募数 × 希望数) + O(順位数 × キャンペーン数 × 応募数)。
- [x] **25.** `notify_managers_of_draw_completion` がコミット後に失敗すると、Celery タスクの `except` がマネージャーに
  抽選が *失敗した* と通知する。`draw_lottery` 内で `commit_or_raise` の後にあるものなら何でもこれを引き起こす:
  完了通知自身のコミットや、Redis が落ちているときの `delete_cached_concert_detail`（#11）。マネージャーにはコミット
  済みの抽選が「失敗」と表示され、Celery はタスクを失敗として記録し、失敗通知のコミット自体も失敗して元のエラーを
  隠してしまうことがある。修正: コミット後のステップはベストエフォートとして扱い（ログに出し、再送出しない）、
  コミット前のエラーだけがタスクの失敗経路に到達するようにする。
  **修正計画あり:** `docs/plans/lottery-draw-post-commit_JP.md`（コミット後のステップをタスクに移す）。
  **修正済み**（`project_status_JP.md` §4 の項目 57）: `draw_lottery` はコミットで終わる。`draw_lottery_task` が、その後に
  キャッシュのクリアと完了通知を、それぞれ独自のガードの中で、失敗通知につながる `try` の外で実行する。失敗通知も
  ガードされているので、元のエラーを隠すことはない。
- [x] **27. 放置された PayPal のマーケットプレイス注文が永久に `pending` のまま残る。** ファンが PayPal で承認しない
  場合、`finalize_paypal_payment` は実行されない: 注文、その決済、発送ステータスが、期限も掃除処理もないまま
  `pending` に留まる。在庫は確保されず、カートもクリアされないので、ファンは再度購入できるが、古い注文が注文履歴と
  マネージャーの注文ページを散らかし、転売防止の上限に加算され（#13）、発送可能に見える（#26）。#12 と根本原因が同じ
  （PayPal の pending 状態に有効期限がない）なので、あわせて修正する。
  **掃除処理なしで修正済み**（`project_status_JP.md` §4 の項目 55）: ファンの次の購入手続きが、本人の pending の
  PayPal の注文をキャンセルし、キャンセルのエンドポイントが、PayPal で取りやめたときにそれをキャンセルする。二度と
  戻らないファンが残した注文は引き続き `pending` のままだが、何もブロックしない。転売防止の上限（#13）には、そのファンの
  次の購入手続きがそれをキャンセルするまで数えられる。
- [x] **31. PayPal の承認からキャプチャまでの間に在庫がなくなると、すべてが pending のまま残る。** キャプチャの
  時点でティアが売り切れ、または商品の在庫が不足していると、`finalize_paypal_payment` は何も変更せずに `None` を
  返す（`payment_service.py:142`、`:180`）: すでに PayPal で承認したファンには 404 が返り、チケットや注文は
  `pending` のまま残る。キャプチャはされていないのでお金は失われないが、#12 と #27 を悪化させる。代わりに決済を
  失敗にし、チケット／注文をキャンセルすべき。2026-11-13 のレビューで発見。
  **修正済み**（`project_status_JP.md` §4 の項目 59）: 決済は失敗になり、チケットまたは注文（と発送ステータス）が
  キャンセルされ、何もキャプチャされず、エンドポイントは拒否されたキャプチャと同じく `status: "failed"` で 200 を返す。
- [x] **32. キャプチャの成否を注文のステータスだけで判断している。** `finalize_paypal_payment` は、キャプチャの
  レスポンスの最上位の `status == "COMPLETED"` を支払い済みとして扱い（`payment_service.py:154`、`:183`）、
  キャプチャ自体のステータス（`purchase_units[].payments.captures[].status`）を読まない。これは完了した注文でも
  `PENDING` や `DECLINED` になりうる。サンドボックスでは再現していない。キャプチャのステータスもチェックすべき。
  2026-11-13 のレビューで発見。
  **修正済み**（`project_status_JP.md` §4 項目 65）: 支払い済みになるのは `COMPLETED` のキャプチャだけ。`DECLINED`
  （その他も）は決済を失敗にする。`PENDING`、またはキャプチャが載っていない完了した注文は、決済とそのチケットや注文を
  pending のまま残し、キャプチャ ID を保存する。`capture_order` は完全なレスポンスを要求するようになった
  （`Prefer: return=representation`）。pending のキャプチャを後で決着させるのは #8 の一部。
- [x] **33. 商品が無効化された後でも、pending の PayPal 注文をキャプチャできる。** 商品が論理削除されるように
  なってから当てはまる（#2）。`finalize_paypal_payment` はキャプチャの前に在庫を再チェックするが、商品がまだ販売中
  かどうかは確認しない。そのため、商品が有効な間に入った注文は、マネージャーが商品を無効化した後でもキャプチャ
  され、確定する。当面はこのままにする: ファンは販売中に注文しており、在庫は引き続き守られる。後で、PayPal の
  pending 状態に関する他の項目（#27、#31）とあわせて修正する: キャプチャ時に無効な商品を在庫不足と同じように
  扱い、キャプチャせずに決済を失敗にして注文をキャンセルする。2026-11-14 に記録。
  **修正済み**（`project_status_JP.md` §4 の項目 59）。#31 と同じコードの経路で、あわせて修正した。
- [x] **34. ファンの注文明細に商品名がない。** `OrderItem`（`schema/marketplace/order.py`）は ID、数量、価格しか返さず、
  無効化された商品（ストアの一覧になく、詳細は 404）は、ファンの過去の注文で「Unknown product」と表示された。
  フロントエンドの本物のバックエンドに対する e2e で見つかった（2026-11-17）。**修正済み**（`project_status_JP.md` §4
  項目 61）: すべての注文明細に `product_name` を追加。`is_active` に関係なく商品の行から読む。
- [x] **35. パスワード忘れの IP 単位の制限が、メール単位の制限より先に働く。**
  `POST /profile/forgot-password` は依存性として `rate_limit(3, 60, ip_key)` を持つので、同じネットワークからは 1 分以内の
  4 回目が IP 単位の 429（`code` なし）になり、メール単位の `too_many_reset_requests` はほぼ到達できない。どちらも拒否
  するので安全で、違うのはメッセージだけ。選択肢: このルートの IP 単位の上限を上げる（毎分 5〜10 回）、またはメールを先に
  確認する。2026-11-17 に発見。**修正済み**（`project_status_JP.md` §4 項目 63）: このルートの IP 単位の上限を
  毎分 8 回にしたので、1 人のユーザーの 4 回目は `too_many_reset_requests` になる。
- [x] **36. チェックアウト時の PayPal の失敗が、処理されない 500 だった。** `create_order` が `httpx.HTTPError` を
  そのまま出していた。**注文の作成については修正済み**（`project_status_JP.md` §4 項目 61）: 502
  `payment_gateway_unavailable` になり、何も作られない。キャプチャと Webhook の側は、何を返すかが突き合わせ次第なので
  #8 に含めた。2026-11-17 に発見。
- [x] **37. 期限後に PayPal で支払われた抽選の当選で、決済が `pending` のまま残る。** `finalize_paypal_payment` は、
  キャプチャが `payment_deadline_at` の後に来ると、チケットを期限切れにして席を解放するが、決済には触れずに戻るので、
  決済は期限切れのチケットに対して永久に `pending`（`is_paid = false`）のまま残る。お金は動かない（何もキャプチャ
  されない）ので、データの整合性のバグ: 履歴や決済ステータスのエンドポイントが、なくなったチケットの pending の決済を
  表示しうる。修正: `_fail_uncapturable_payment` のように、同じコミットで決済を `cancelled`（または `failed`）で
  終わらせる。2026-12-08、`test_a_paypal_capture_after_the_deadline_expires_the_ticket_without_capturing` を追加する
  ときに発見。
  **修正済み**（`project_status_JP.md` §4 項目 69）: 遅れたキャプチャは決済を `cancelled` で終わらせ、定期的なスイープが
  期限切れのチケットに残った pending の決済をキャンセルする。
- [x] **38. 約 50 件の認証済みリクエストが同時に来ると、API 全体が 10 秒以上止まる。** `benchmark/` で発見
  （2026-12-08）: 1 つの券種を同時に買うファンが 40 人までなら、すべての購入が 300 ms 未満で応答する。100 人では 80 件が
  10 秒または 20 秒後に 500 を返し、残りはタイムアウトし、その間は他のリクエストもすべて待たされる。停止中、プールの
  接続はすべて `idle in transaction` で、最後の文は認証の依存関係の `SELECT users`。リクエストは FastAPI のワーカー
  スレッドの 1 つで認証し（`get_current_user` / `get_db`、同期）、セッションはその接続を保ったままにし、同期のルート
  ハンドラーは 2 つ目のワーカースレッドを必要とする。処理中のリクエストがスレッド（40）+ プールの接続（5 + 5 の
  オーバーフロー）に達すると、すべてのスレッドが、スレッドを待つリクエストが持つ接続を待つ。`pool_timeout`（10 秒）が
  `QueuePool limit ... reached` を出すまで何も進まない -> 500。プールを 50 にしても閾値が動くだけだった（100 件中 40 件が
  失敗）。データは正しい: 売り過ぎはなく、データベースは整合している。選択肢: ハンドラーの前に認証の依存関係の
  トランザクションを終える（ユーザーを読み込んでから `commit()` して接続をプールに返す。`expire_on_commit` に注意）、
  または認証とハンドラーを 1 つのスレッドで実行する（async のルート + 1 つの `run_in_threadpool`）。加えて流入制御
  （スレッド + プールより小さい `uvicorn --limit-concurrency`）で、急増時に 10 秒の停止ではなく速い 503 を返す。
  再現: `benchmark/run_local.sh 100 1000 50 5`。
  **修正済み**（`project_status_JP.md` §4 項目 72）: 流入制御で処理中のリクエストをワーカースレッド数より少なく制限した。
  同時に 100／200／400 人が買っても全員成功し、プールのタイムアウトは 0。
- [x] **39. 事務所が削除されたマネージャーが、すべての事務所の注文と商品を見られる。**
  事務所を削除すると、そのマネージャーの `users.company_id` が `NULL` になり（ORM がそうするし、外部キーもどのみち
  `ON DELETE SET NULL`）、ロールは `manager` のまま残る。`_scoped_company_id`（`app/router/marketplace/products.py`）と
  `app/router/marketplace/order.py` のその複製は、マネージャーの `None` をそのまま渡し、そこでの `None` は「すべての
  事務所」（管理者の意味）になっていた。2026-12-08 に結合テストのプローブで再現: 事務所 A のマネージャーには事務所 B の
  注文とアルバムが見えなかったが、事務所 A を削除すると `/order/manager-orders-page` と
  `/products/manager-products-page` に両方が表示され、ファンの注文データも含まれていた。
  **修正済み**（`project_status_JP.md` §4 項目 73）: `require_manager_or_admin` が事務所のないマネージャーを 403
  `no_company` で拒否するので、どのサービスもそういうマネージャーを受け取らない。また、マネージャーのいる事務所は
  もう削除できない（#40）。
- [x] **40. 事務所の削除が 500 で失敗するか、マネージャーを孤立させる。**
  `DELETE /management_companies/delete/{id}` は ORM での削除。リレーションシップに `passive_deletes` がないので、
  SQLAlchemy はデータベースにカスケードさせる代わりに子の `company_id` を `NULL` にする: 公演、アイドル、グループでは
  `NOT NULL` に違反してリクエストは 500 で失敗し（何も失われない）、マネージャーでは成功して事務所のないマネージャーを
  残す（#39）。公演からチケット、決済へのデータベースのカスケードに届くのは、ORM を通らない削除だけ。2026-12-08 に
  RBAC の再設計のため外部キーを追っていて発見。最初はカスケードとして書いたが、再現してから訂正した。
  **修正済み**（`project_status_JP.md` §4 項目 73）: 空の事務所（公演、アイドル、グループ、マネージャーがない）だけを
  削除し、そうでなければ 409 `company_not_empty`。データベースの安全網（`concerts.company_id ON DELETE RESTRICT`）と
  論理的な無効化は `plans/rbac-redesign_JP.md` のフェーズ 2。
- [x] **41. 所有者のない商品を、どのマネージャーでも変更できる。**
  `ProductService._manager_scope_violation` は、商品の詳細行にアイドルもグループもないと「違反なし」を返していたので、
  どの事務所のマネージャーでも更新、無効化、削除ができ、その注文を購入者の名前とメールも含めて見て、発送できた。
  `POST /album_details/add` / `/merch_details/add` は紐付けるアイドルの事務所しか確認しないので、マネージャーがそういう
  商品を自分のものにすることもできた。所有者のない商品は管理者が作るか（マネージャーの `add_with_detail` には自分の
  アイドルかグループが必要）、どのマネージャーでも呼べた `POST /products/bulk_products` で作られる。2026-12-08 に発見。
  **修正済み**（`project_status_JP.md` §4 項目 73）: 所有者のない商品はプラットフォームのもの。変更、アイドルや
  グループへの紐付け、注文の閲覧と発送は管理者だけ。マネージャーのページには出ない。`bulk_products` は管理者だけ。
  その時に見落とした `POST /products/add_product` は、フェーズ 1 で管理者だけになった（`project_status_JP.md` §4
  項目 74）。
- [x] **42. `users.is_active` がどこでも確認されていない。** 依存関係もログインもこれを読まなかったので、無効化された
  アカウントも動き続けていた。2026-12-08 に発見。
  **修正済み**（`project_status_JP.md` §4 項目 73）: 無効なユーザーのトークンは 401 になり、ログインとリフレッシュも
  拒否される（ログインはパスワード違いと同じ答え）。誰かを無効化する手段は `plans/rbac-redesign_JP.md` のフェーズ 3。
- [x] **43. どのマネージャーでも、どのチケットでも読める。** `GET /tickets/{id}`（`app/router/events/ticket.py`）は
  `admin` と `manager` をすべて通し、所有者の確認はファンにしかしなかったので、どの事務所のマネージャーでも他の事務所の
  チケットを、持ち主の `user_id` も含めて読めた。フロントエンドは呼んでいない。2026-12-08 に RBAC のプランを
  レビューしていて発見。
  **修正済み**（`project_status_JP.md` §4 項目 73）: 持ち主か管理者だけ。`TicketService.get_ticket_for_user` で
  確認する。
- [x] **29. `manager-*-page` の読み取りに認証もサーバー側の事務所スコープもない。**
  `GET /concerts/manager-events-page`、`/groups/manager-groups-page`、`/idols/manager-idols-page`、
  `/idols/manager-idol-form-page`、`/products/manager-products-page`、`/products/manager-product-form-page` は認証の
  依存性を取らず、商品系のものはクライアントが指定した `company_id` でフィルタする。データは公開の一覧と同じなので
  現時点で新たに漏れるものはないが、他のすべてのマネージャー向けルートにある RBAC を飛ばしており、レート制限もない。
  `GET /order/manager-orders-page` は例外で、正しくスコープされている。
  **修正済み**（`project_status_JP.md` §4 の項目 48）: 6 つすべてが `require_manager_or_admin` を必須とし、レート制限
  （`30/60s`、`user_key`）がかかり、マネージャーは自分の事務所の行だけを取得する。
- [x] **44. 注文の明細の合計が、請求した金額と一致しない。** 購入手続きは合計のためにカートの行ごとに税を計算する
  （`with_tax(単価 * 数量)`）が、注文の明細には税込みの *単価* を保存し、マネージャーの注文ページと商品の売上はそれを
  掛け戻していた（`price * quantity`）。2 x ¥15 ではファンが ¥33 を払い、マネージャーには ¥34 と表示された。¥10 の
  倍数の価格では起きないので、シードのデータでは見えなかった。2026-12-23、整数の円の計画中に発見。
  **修正済み**（`project_status_JP.md` §4 の項目 82）: `orders_items.line_total` に行ごとに請求した金額を保存し、
  各注文の明細が合計と一致するようにバックフィルした。表示するすべての合計はこの列から集計する。
- [x] **45. 2026-12-15 を過ぎると、シードスクリプトが空のデータベースでクラッシュする。** `seed.py` と `seed_ja.py` は 4 つの
  抽選を 2026 年 12 月 15 日の固定日で締め切っていた。その日を過ぎると応募期間の終わりが始まりより前になり、
  `chk_lottery_campaigns_window` が行を拒否して、何もシードされなかった。一般販売の終わりも固定日（12 月 31 日）
  だったので、それ以降にシードした公演のチケットは購入できなくなるところだった。2026-12-23、実際のバックエンドを使う
  e2e の準備中に発見。
  **修正済み**: どちらもスクリプトを実行した日からの相対的な日付にした（抽選は 60 日後、一般販売は 120 日後に終わる）。
  `tests/integration/test_seed_scripts.py` が、両方のスクリプトを空のデータベースで、今日と 1 年後の日付で実行する。
- [x] **46. 終わった公演やキャンセルされた公演のチケットが売れる。** 購入手続きと抽選の応募はキャンペーンのステータスと
  期間だけを確認し、公演は見ていなかった。公演をキャンセルしてもキャンペーンはそのまま残る。10 月 7 日の公演は、
  サイト上でも 12 月 31 日まで一般販売が続いていた。キャンセルされた公演では、ページのボタンは隠れるが API では
  買えた。抽選、当選の支払い、PayPal のキャプチャにも同じ穴があった。2027-01-01、本番のサイトで発見。21 件の失敗する
  テストで再現した。
  **修正済み**（`project_status_JP.md` §4 項目 84）: 5 つの経路すべてで `Concert.is_open_for_sales` を確認する。承認が
  遅すぎた PayPal の支払いはキャプチャの前に失敗するので、お金は動かない。キャンセルの前に売れたチケットの返金は対象外。
- [x] **47. 公演が自動で終わらない。** `completed` にできるのはマネージャーだけだったので、10 月の公演が 1 月になっても
  「発売中」のままだった。
  **修正済み**（項目 84）: 定期ジョブが、開演の 6 時間後に公演を終了にする。

## 🔵 コードスメル

- ~~お金を `float` で扱っている（`total_price=float(...)`、`with_tax(float(...))`）~~ — 修正済み: すべての価格と合計が
  円の整数になった（`project_status_JP.md` §4 の項目 82、`plans/integer-yen_JP.md`）。
- ~~読み取り専用の `/payment/status/*` エンドポイントが `PATCH` を使っている~~ — 修正済み: `GET` になった（フロント
  エンドの `payment.service.js` も同じリリースで切り替える必要がある）。
- ~~空のリストが 404 を返す~~ — 修正済み: すべてのリストのエンドポイントは `[]` を、ページのエンドポイントは空の
  ページオブジェクトを返す（2026-09-29）。
- ~~`/account/verify` が「認証済み」の場合に 401 を返す~~ — 修正済み: 認証済みなら `409`、不正なトークンや存在しない
  ユーザーなら `400`（`app/exception/common.py` に `ConflictError` を追加）。
- ~~`app/` のどこにも `logging` がない — `print()` だけ。メールの失敗は握りつぶされる~~ — 修正済み
  （`project_status_JP.md` §4 の項目 53）: すべてのモジュールが `logging` でログを出し、送信に失敗したメールは
  トレースバック付きでログに出る。リトライはまだされない。
- ~~`verify_token_and_get_user_id` / `verify_rtoken_and_get_user_id` がほぼ重複~~ — 修正済み:
  `jwt_manager.decode_email_token(token, expected_type)` に統合した。
- ~~`CacheService` とサービスが相互にインポートしている~~ — 修正済み: 無効化を `app/cache/invalidation.py`
  （Redis のみ）に分離し、`CacheService` がそれを継承する（`architecture_JP.md` §2）。
- ~~アップロードの拡張子をクライアントのファイル名から取っている — `Content-Type: image/png` の `.html` が、API の
  オリジン上で `StaticFiles` によって HTML として配信される（格納型 XSS）~~ — 修正済み: 拡張子はホワイトリストに
  ある Content-Type から決める（`storage.IMAGE_EXTENSIONS`）。~~S3 の経路がサイズチェックの前にアップロード全体を
  読み込む~~（#9 で修正済み）。
- ~~PayPal の `pg_payment_id` が、本物のキャプチャ ID ではなく `generate_mock_id()` から設定されている（返金に必要）~~
  — 修正済み: `paypal_client.capture_id_from_response` を通じてキャプチャのレスポンスから設定する。
- ~~大文字のローカル変数 `MAX_RANK`、すべての呼び出し元が `"JPY"` を渡すのに `create_order` の通貨のデフォルトが
  `"USD"`、`main.py` に残ったチュートリアルのコメント~~ — 修正済み: `max_rank` に改名し、デフォルトは `"JPY"` に
  なり、コメントは削除した。

## 推奨する順序（2026-11-18 更新）

これまでに修正済み: #1、#2、#3、#4、#5、#6（緩和）、#7、#9、#10、#11、#12、#13、#14（緩和）、#15、#16、#17、#18、#19、#20、#21、#22、#23、#25、#26、#27、#28、#29、#31、#32、#33、#34、#35、#36（購入手続き。キャプチャ側は #8）、#37、#38、#39、#40、#41、#42、#43、#44、#45、#46、#47、
コードスメル 10 件。

1. ~~すぐにできるもの: #10、#15、#16、#17~~（完了）。
2. ~~新たにすぐできるもの: #26 発送の前に `confirmed` を必須にする、#14 キャンセルのルートを削除または無効にする~~（完了）。
3. **セキュリティ:** ~~#28 壊れていて保護されていない住所の取得~~（完了）、~~#7 偽装可能な IP のレート制限~~
   （完了）、~~#29 認証のないマネージャーページ~~（完了）。
4. ~~データの整合性とお金: #2 商品の削除で注文履歴が消える（`RESTRICT` へのマイグレーション + 論理削除または
   ブロック）~~（完了）。
5. ~~**計画あり:** #11 Redis 障害の処理と、#25 コミット済みの抽選が失敗として報告される問題~~（どちらも完了）。
6. ~~**認証:** #18、#19、その後 #20 のうち平文保存の部分~~（完了）。
7. **PayPal の pending 状態:** ~~#12、#27~~（掃除処理なしで完了: ファンの次の購入手続きか、PayPal でのキャンセルで
   解放する）、~~#13~~（上限はキャンセルされた注文を無視する）、~~#31、#33~~（商品がなくなったキャプチャは決済を
   失敗にする）。席を確保する未払いの抽選の当選には、引き続き定期的な掃除処理が必要（`project_status_JP.md` §8）。
8. **先に設計が必要:** #8 ロック中の PayPal キャプチャ／Webhook の突き合わせ、#30、#36 のキャプチャ側、#32 が pending のまま残したキャプチャの決着もあわせて（~~#32~~ 自体は完了）。
9. **都合のよいときに:** ~~#22、#23~~（完了）、#24。
