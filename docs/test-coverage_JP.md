# テストカバレッジレポート

[English](test-coverage.md) | 日本語

テストスイートが何をカバーしているかのスナップショットで、推定ではなく実測したものです。ある時点のレポートなので
`project_status_JP.md` とは分けています: 数値が意味のある形で動いたら、個々の数字を手で編集するのではなく、下記の
コマンドを再実行して表を更新してください。

**計測日:** 2027-01-02。`fix/paypal-reconciliation` 上（未リリース）。
**結果:** 1,950 件成功、0 件失敗、0 件スキップ。`app/` の **行カバレッジ 96.7%**（7,972 / 8,244 ステートメント）。
2026-09-29 のスナップショットの 94.6%（923 テスト、6,242 ステートメント）から上昇。下の §4 と §5 は、そのスナップ
ショットの「各スイートが証明していること」を残し、まだカバーされていないものを更新した。その前後の数値は過去のもの。

## 1. 計測方法

CI の `test` ジョブ（`.github/workflows/test.yml`）と同じ方法を、ローカルで実行した:

- PostgreSQL 16 と Redis をローカルで起動し、`DATABASE_URL` は作業用のデータベースを指す。スイートがそれに直接
  触れることはない: `tests/conftest.py` がすべての接続を `<name>_test` に向け直し、`tests/integration/conftest.py` が
  セッションごとに一度、そのデータベースを削除・再作成・マイグレーション（空の状態から `alembic upgrade head`）する。
- JWT／Resend のシークレットにはダミーの値。メールを送信したり PayPal に到達したりするテストはない。
- コマンド: `pytest --cov=app --cov-report=term-missing`。今回はスイートを 8 つに分け、それぞれ専用のデータベースで
  実行し、カバレッジのファイルを結合した。

これは **行カバレッジのみ** である。ブランチカバレッジ（`--cov-branch`）は有効にしていないので、一方向にしか
実行されなかった `if` を含む行もカバー済みとして数えられる。

## 2. 合計

| スイート | テスト数 | 単独での行カバレッジ | Postgres が必要か |
|---|---:|---:|---|
| `tests/unit` | 1,089 | 76% | 不要（モックの `Session`、`fakeredis`） |
| `tests/integration` | 861 | 91% | 必要（本物の Postgres。Redis は `fakeredis`） |
| **両方** | **1,950** | **96.7%** | |

各スイートは単独でこの数字になる: ユニットテストは 76%（2026-09-29 は 66%）、結合テストは 91%。ルーター、実際の SQL、
DB トリガーは主に結合テストで実行されるため、ユニットテスト単独では低めになる。2 つのスイートは補完関係にある。

## 3. パッケージ別

| パッケージ | ステートメント数 | 2026-09-29 | 現在 |
|---|---:|---:|---:|
| `app/services` | 3402 | 96.9% | 97.7% |
| `app/router` | 1820 | 86.2% | 90.2% |
| `app/schema` | 1071 | 99.5% | 99.6% |
| `app/db` | 646 | 100.0% | 100.0% |
| `app/cache` | 428 | 98.8% | 98.1% |
| `app/utils` | 253 | 85.1% | 100.0% |
| `app/authz` | 195 | —（新規） | 98.5% |
| `app/exception` | 174 | 100.0% | 99.4% |
| `app/tasks` | 115 | 100.0% | 100.0% |
| `app/config` | 62 | 100.0% | 100.0% |
| `app/deps` | 42 | 100.0% | 100.0% |
| `app/middleware` | 28 | —（新規） | 100.0% |
| `app/celery_app`、`app/__init__` | 8 | 100.0% | 100.0% |
| **合計** | **8244** | **94.6%** | **96.7%** |

`app/db` と `app/schema` がほぼ 100% なのは、主にモデルとスキーマのモジュールが宣言的で、インポート時に実行される
ためである。そのカバレッジは正しさについてほとんど何も語らない。その裏にあるトリガーや制約の振る舞いこそが、以下の
結合テストがチェックしているものである。

## 4. 2026-09-29 の作業で追加したものと、各スイートが証明していること

（過去のもの: 以下のファイルと数値はその作業のもの。それ以降に追加したものはこの節の最後に書いた。）

5 ポイント以上変動したファイル:

| ファイル | Before | After |
|---|---:|---:|
| `app/utils/email_sender.py` | 0.0% | 100.0% |
| `app/tasks/lottery.py` | 0.0% | 100.0% |
| `app/tasks/example.py` | 0.0% | 100.0% |
| `app/tasks/email.py` | 0.0% | 100.0% |
| `app/utils/storage.py` | 37.9% | 100.0% |
| `app/router/talent/idol.py` | 43.4% | 100.0% |
| `app/router/marketplace/products.py` | 45.8% | 99.3% |
| `app/router/talent/group.py` | 47.9% | 100.0% |
| `app/router/marketplace/shipping.py` | 57.1% | 100.0% |
| `app/exception/db_triggers.py` | 59.5% | 100.0% |
| `app/services/marketplace/order_service.py` | 60.1% | 95.9% |
| `app/services/marketplace/product_service.py` | 59.4% | 94.9% |
| `app/router/events/concert.py` | 63.2% | 97.4% |
| `app/router/events/ticket.py` | 65.5% | 90.8% |
| `app/router/marketplace/order.py` | 74.7% | 88.6% |
| `app/cache/rate_limit.py` | 82.4% | 94.1% |
| `app/services/events/ticket_service.py` | 83.4% | 94.7% |
| `app/schema/marketplace/products.py` | 91.8% | 100.0% |

### 結合テスト（特記のない限り、本物の HTTP + Postgres）

- **`events/test_won_ticket_checkout.py`**: 他の競合テストと同様に、`checkout_won_ticket` をサービスレベルで、呼び出し
  ごとに 1 つの `Session` で呼ぶ。逐次的なケース: 支払っても `sold_quantity` は変わらない（抽選がすでに席を数えている）、
  拒否された決済の後もチケットは再試行のために支払い可能なまま残る、他のファンのチケット・一般販売のチケット・
  支払い済みのチケット・誤った金額・再利用された冪等性キーは拒否される。期限を過ぎるとチケットは失効し、席を解放する。
  **競合**: 二重送信でも支払いはちょうど 1 回。同じ冪等性キーを 2 回使っても決済は 1 件だけ記録される。期限後の
  3 つの並行した試行でも席はちょうど 1 回だけ解放される（`sold_quantity` は 1 → 0 で、-1 や -2 にはならない）。
- **`marketplace/test_order_fulfillment.py`**: ファンによるキャンセル（`pending`/`processing` の間のみ、自分の注文
  のみ）、`album_details`/`merch_details` を通じて事務所でスコープされたマネージャーの発送ボタン（複数の事務所が
  混在する注文、所有者のない商品、管理者による上書き、終端ステータス）、`order_shipped` 通知、管理者による発送
  ステータスの上書き（キャンセルされた注文は復活できない）、マネージャーの注文ページ。マネージャーには自分の事務所の
  明細と合計だけが表示され、`?company_id=` でそれを広げることはできない。
- **`marketplace/test_product_management.py`**: マネージャーの事務所にスコープされた詳細付きの作成（アルバム／
  グッズ）、無効化された所有者や存在しない参照の拒否、不正な詳細の組み合わせ、一時ディレクトリへの画像アップロード、
  画像の置き換え／更新／削除のスコープ、全件成功か全件失敗かの一括追加、マネージャーページ（マネージャーが指定した
  `company_id` は無視され、自分の事務所のものが使われる。フォームページのアイドル／グループの選択肢もスコープされる）、
  販売履歴、商品詳細ページでのアーティストの解決とおすすめ。
- **`marketplace/test_shipping_addresses.py`**: ID によるすべての読み取りと書き込みでの所有権。このスイートは実際の
  IDOR を見つけた（`project_status_JP.md` §4 の項目 47、同じブランチで修正）。10 件のテストのうち 5 件は修正前の
  コードに対して失敗する。
- **`talent/test_idol_group_management.py`**: 所有者のマネージャーと管理者によるアイドル／グループの作成、更新、
  論理削除、再有効化、画像アップロード。事務所をまたぐ操作の 403。他の事務所のグループ、無効化されたグループ、未知の
  カラーの検証。無効な行が公開の読み取りから消えること。マネージャーのアイドル／グループ設定ページがそのマネージャーの
  事務所のものだけを返すこと（管理者にはすべての事務所）。
- **マネージャー設定ページ**（`test_permissions.py::test_manager_settings_page_role_gate`）: 7 つすべての
  `manager-*-page` の読み取りが、トークンなしでは 401、ファンには 403、マネージャーまたは管理者には 200 を返す。
  それぞれの事務所スコープは、そのドメインのスイート（上記と下記）でチェックしている。
- **`events/test_ticket_and_concert_endpoints.py`**: 両方のチケット購入と管理者による手動発券で、どのサービスの例外が
  どのステータスコードにマッピングされるか、`/tickets/mine`、公演詳細ページでの閲覧者ごとの表示内容（ゲスト、
  チケット保有者、他のファン）、出演者の割り当て／解除のスコープ、抽選のトリガー（Celery タスクをキューに入れ、
  マネージャーに通知する）、マネージャーのイベントページがそのマネージャーの公演だけを返すこと（会場は共有のまま）。

共有フィクスチャ: **`tests/integration/_seed.py`**（`seed`、`tests/integration/conftest.py` で登録）は行を直接挿入し、
任意のロールの JWT を発行し、逆順の一括 `DELETE` で後片付けをする。その後、Postgres の `ON DELETE CASCADE` によって、
テストが API 経由で作成した行も削除される。既存の「空のテーブルは空のリストを返す」テスト（例:
`test_idols.py::test_list_idols_empty`）は、これらのスイートの実行後も成功しており、後片付けが完全であることを
確認している。

### ユニットテスト

- **`test_tasks.py`**: 3 つの Celery タスクをプロセス内で実行する。抽選タスクについて: 成功時は JSON で安全な dict を
  返す。失敗時はロールバックし、マネージャーに通知し（公演が存在しなければそれを省略し）、再送出し、必ずセッションを
  閉じる。
- **`test_email_sender.py`**: `DEBUG` のときは送信せずに出力する。Resend のペイロード。配信の失敗はログに出され、
  送出されない。
- **`test_db_triggers.py`**: すべてのトリガー／制約のメッセージが、型付きの例外と HTTP ステータスにマッピングされる。
  `diag.message_primary` が優先される。未知の DB エラーはそのまま返される。コミット／フラッシュのヘルパーは必ず
  ロールバックする。
- **`test_storage.py`**（拡張）: ローカルバックエンドの書き込みとサイズ上限時のクリーンアップ。モックの boto3
  クライアントを使った S3 バックエンド（アップロード、サイズ上限、バケットの欠如、3 種類すべての公開 URL の形）。
  `get_storage()` によるバックエンドの選択とキャッシュ。

### それ以降

- **認可**: `tests/unit/test_authz.py`、`tests/unit/test_route_permissions.py`、
  `tests/integration/test_api_contract.py`。ロール → 権限の表、`authorize` と `scope_for`。入口のあるルートの見出しが
  `api-spec_JP.md` でその入口の権限を書いていること、表が `app/authz/roles.py` と一致することを確認するドリフトの
  テスト。ロールごとの `/profile/me` と 403 の本文（足りない権限を示す `forbidden`、権限を示さない `other_company`）。
- **招待とチーム**: `tests/integration/identity/`（`test_invitations.py`、`test_team_members.py`、
  `test_team_concurrency.py`）。招待 → 受諾の一巡、ロールの変更、外すこと、並行した変更を含む最後のオーナーのルール。
- **監査ログ**: `tests/unit/test_audit.py`、`tests/integration/shared/test_audit_log.py`。変更と同じトランザクション
  で書かれるイベント、読み取りのルート、90 日の削除タスク。
- **分析**: `tests/integration/test_analytics.py`（28 件）。すべての支払いの経路からのアウトボックスのイベント、
  ちょうど 1 回の ETL（並行した実行、バッチの途中の失敗、再構築）、日本の日付、レポートのスコープと数値。
- **未払いの当選の掃除**: `tests/integration/events/test_lottery_expiry_sweep.py`（19 件）。期限切れと席の解放、
  支払いのキャンセル、遅れた支払いとの競合、バッチ処理とキャッシュの失敗。
- **PayPal**: `tests/unit/test_paypal_client.py` と `test_paypal_client_http.py`（HTTP の経路と webhook の署名の確認）、
  `tests/integration/marketplace/test_paypal_decline.py`、`test_abandoned_paypal.py`、
  `test_paypal_capture_unavailable.py`。`test_paypal_reconciliation.py` と `test_paypal_crashes.py` は、自分の帳簿を持つ
  偽の PayPal（`_paypal.py`）を使う: 失われた答え、競合、4 つの地点でのプロセスの停止、ランダムな順序のイベント。その後、
  両側が一致しなければならない。
- **円の整数**: `tests/unit/test_money.py`、`tests/integration/marketplace/test_integer_yen.py`、
  `tests/integration/test_migrations.py`。税の計算、小数の価格の拒否、整数の JSON、注文と一致する明細、
  マイグレーションの丸めとバックフィル。
- **API スキーマ**: `tests/unit/test_openapi.py`、`tests/integration/test_response_shapes.py`。コミットした
  `openapi.json` がアプリと一致し、すべてのルートにレスポンスモデルがある。
- **シードスクリプト**: `tests/integration/test_seed_scripts.py`。どちらも空のデータベースで動く。
- **終わった公演**: `tests/integration/events/test_closed_concerts.py`、`test_complete_past_concerts.py`、
  `test_demo_schedule.py`。始まった、終了した、キャンセルされた公演を、すべての販売の経路が拒否すること。公演を終了に
  するジョブ。1 年間のシミュレーションでのデモの次の公演。

## 5. まだカバーされていないもの

90% 未満のファイル:

| ファイル | カバレッジ | 未実行のステートメント数 |
|---|---:|---:|
| `app/router/talent/idol_color.py` | 56.5% | 20 |
| `app/router/talent/position.py` | 63.9% | 22 |
| `app/router/marketplace/merch_detail.py` | 69.8% | 16 |
| `app/router/events/lottery_campaign.py` | 70.0% | 18 |
| `app/router/events/ticket_type.py` | 70.9% | 16 |
| `app/router/marketplace/genre.py` | 71.4% | 14 |
| `app/router/marketplace/category.py` | 74.4% | 10 |
| `app/router/events/lottery_entry.py` | 76.0% | 12 |
| `app/router/events/direct_sale_campaign.py` | 76.7% | 14 |
| `app/router/marketplace/album_detail.py` | 81.1% | 10 |
| `app/router/shared/inquiry.py` | 82.4% | 3 |
| `app/services/events/lottery_entry_service.py` | 85.3% | 15 |

- **小さな CRUD ルーター**（メンバーカラー、ポジション、グッズとアルバムの詳細、キャンペーン、券種、ジャンル、
  カテゴリ、抽選の応募）: サービスはユニットテストされ、ロールのゲートは結合テストされているが、足りないものの
  大半（これら 11 のルーターの 155 ステートメントの約 70%）は **HTTP を通した成功の経路**: サービスの呼び出し、その後の
  キャッシュの削除、`return`。成功する追加、更新、削除は、ほとんどルーターを通っていない。残りは
  `except ServiceError → HTTPException` のマッピングである。これが残っている最大の穴。
- **`lottery_entry_service.get_draw_results_for_concert`** とそのルート
  （`GET /lottery_entries/concert/{id}/results`）: 抽選結果の読み取りには、どちらのレベルでも成功の経路のテストがない。
- **`order.py`**: 残りは 2 行。スコープが「なし」のときの防御的な 403（ルートの入口が先に拒否する）と、
  `single_placed_order` の 404。
- **本物のサンドボックスでの PayPal**: `paypal_client.py` はモックした HTTP レスポンスで行カバレッジ 100% で、
  残りは偽の PayPal を使う。本物のサンドボックスは手動でのみ確認している（`it-test-cases_JP.md` §2）。本物の Webhook の配信は
  まだ確認できていない（`project_status_JP.md` §7）。

## 6. これらの数値の限界

- カバレッジはどの行が実行されたかを示すだけで、その周りのアサーションが正しいことは示さない。§4 の発送先住所の
  IDOR がその例: どのファンでも他人の住所を削除できる状態だったのに、`shipping_service.py` はモックの `Session` を
  使ったユニットテストですでに行カバレッジ 100% だった。
- Redis はどちらのスイートでも `fakeredis` なので、レート制限とキャッシュの振る舞いは本物の Redis サーバーではなく、
  その実装に対してチェックされている。
- この実行はローカルで行った。CI は GitHub Actions 上で `postgres:16` に対して同じコマンドを実行するが、これらの数値は
  CI のアーティファクトではなく、ローカルでの実行から得たものである。
