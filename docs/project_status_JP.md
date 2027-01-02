# プロジェクトの状況

[English](project_status.md) | 日本語

何が作られ、何が検証済みで、何がまだ未解決かのスナップショットです — 何かが存在する、あるいは完成していると判断する
前にこれを読んでください。`database-design_JP.md`（同じフォルダ）はスキーマ／ビジネスロジックの設計、
`architecture_JP.md` はコードの構成を扱います。このファイルは「今どこにいるか」の層であり、最も古くなりやすいもの
です — 機能が実際に入ったり既知の問題が修正されたりしたら、そのたびに更新し、願望の状態に流れていかないようにして
ください。

## 1. 現在のマイグレーションの状態

**チェーンのヘッド: `9e4a6c1f3d52`**（`products_price_not_null_positive`、§4 の項目 82）— 84 個のマイグレーション、一本の
直線的なチェーンで、分岐はない。`c5e9a3b7d1f6` より後の各マイグレーションは §4 のそれぞれの項目で説明している。CI は
すべての push でチェーン全体を空の状態から適用する。この節の残りは以前の経緯: `a1c5e7f9b3d2`、`b3d7f1a5c9e4`、
`c5e9a3b7d1f6`（§4 の項目 51）は、結合テスト
スイートの空の状態からの `alembic upgrade head` でローカルの Postgres に適用し、手動で一度往復させた
（`d4a7c9e2f1b5` までダウングレードし、ヘッドまでアップグレード）。Supabase にはまだ適用していない。CI はすべての push／PR で、Postgres 16 に対して空の状態から `alembic upgrade head` を実行し、その後
テストスイート全体を実行する。`b8e2d4f6a1c3` までのチェーンは `develop` 上でそこを通過した（2026-09-29、CI の実行
131）。Supabase にはまだ再適用していない。`a3f7c9e2b6d4`（`add_password_reset_to_notification_type`）までは、本物の
Postgres インスタンスに対して適用・確認済み: `alembic upgrade head` は空の状態からクリーンに実行でき、
`alembic current` はヘッドのリビジョンを報告し、`notifications` のテーブル／enum はモデルと一致した。通知の機能は
実際の HTTP でもエンドツーエンドで試され（パスワードリセット → 通知の作成 → 読み取り → 未読数がクリアされる）、
ルートごとのレートリミッターが負荷の下で発動することも確認した（30/60s の予算は 30 回目を超えたリクエストに `429`
を返す）。アプリは今では本物の Supabase の Postgres に対してもデプロイされており（§3）、そこでは現在のヘッドまで
マイグレーションがクリーンに実行される。`54347349d0f2` と `bfadb696c92a`（項目 5 のスキーマの型の修正）は、これまで
静的にしか検証していない（`py_compile`、`alembic` 自身のリビジョンチェーンのチェック）。まだ Supabase に対して再実行
していない。`c7f2a4d8e1b5` と `d3a9e5f1c8b7` は、使い捨ての Postgres データベース（このドキュメント全体で使っている
シード／検証のパターン）に対して再実行 *した*: 空の状態からの `alembic upgrade head` は毎回クリーンに完了し、
`enum_range(NULL::notification_type_enum)` で `lottery_draw_triggered`/`lottery_draw_failed` が存在することを確認した —
これらが追加した 3 つの新しい発行元については、下の §2 の「通知」の項目を参照。特に `d3a9e5f1c8b7` の発行元は、enum
だけでなくそれ以上まで試した: 同じデータベースに対して、抽選キャンペーンがまだ締め切られていない公演で
`draw_lottery_task` を直接呼び、`BadRequestError` が伝播し、`lottery_draw_failed` の行が入ることを 1 回の実行で確認した。
`7c7c3f5e19fc`（`add_lottery_draw_completed_to_notification_type`）、`e4f8b2a6c9d1`
（`drop_album_details_cover_image_url`）、`f1a7c3e9b5d2`（`add_order_shipped_to_notification_type`、今回のセッションの
発送ステータスの作業、項目 43）、`a9d3f5b7c1e2`（`unique_shipping_status_order_id` — 一意制約を追加、項目 43）は、
これまで静的にしか検証していない（`py_compile`、`alembic` 自身のリビジョンチェーンのチェック）— 当時は Docker
Desktop のエンジンに接続できなかった。**その後、実際に実行した（2026-09-25）:** 結合テストスイートの空の状態からの
`alembic upgrade head` で、4 つすべてがクリーンに適用された（235/235 のテストが成功）。

`database-design_JP.md` の 18 のドメインテーブルと、既存の EC のテーブルはすべてマイグレーション済み。
`database-design_JP.md` 全体で「参照用の DDL」として引用されている `schema.sql` は、このリポジトリにファイルとしては
存在しない — すべてのマイグレーションは DDL ファイルから書き写したのではなく、設計ドキュメントに対して直接書いた。
必要になったら、稼働中のマイグレーション／モデルから生成すること。

列挙への耐性のため、すべての主キー／外部キーは連番の整数ではなく UUID である。これはすべてのモデル、
マイグレーション、スキーマ、ルーター／サービスの ID パラメータ、JWT の `sub` クレームの扱い、そして商品一覧の Redis
キャッシュに影響する（msgpack にはネイティブの UUID 型がないので、`msgpack.packb` の前に `p.id` を文字列化する）。

`lightstick_details` → `merch_details` の改名（`b60aec9ffc02`）は、`ALTER TABLE ... RENAME TO` が制約の名前に触れない
ため、Postgres が自動で名前を付けた 5 つの制約（主キーと 4 つの外部キーすべて。元のマイグレーションで明示的に名前を
付けていなかった）を最初は取りこぼしていた — `133d9b4f9d17` が残りを改名する。`database-design_JP.md` §3.17 を参照。

## 2. 作られているもの

- **Identity／RBAC**: `users.role`/`company_id`、`management_companies`、そして `app/authz`: スタッフ用のすべての
  ルートが権限を宣言し、サービスが `authorize` で事務所を確認し、一覧は `scope_for` を使う（§4 項目 74。再設計の後の
  フェーズは `plans/rbac-redesign_JP.md`）。`UserOut` は
  `role`/`company_id` を返す。管理者は `POST /profile/create-manager` で、事務所に紐づく `role="manager"` の
  アカウントを直接作成できる。
- **Talent**: `groups`、`idols`、`idol_colors`、`positions`/`idol_positions` — 完全な ORM + スキーマ + サービス +
  ルーター、事務所スコープの CRUD。
- **Events & ticketing**: `venues`、`concerts`/`concert_performers`、`ticket_types`、`lottery_preferences`、
  `lottery_campaigns`、`lottery_entries`、`direct_sale_campaigns`、`tickets` — 完全な ORM + スキーマ + サービス +
  ルーター。チケットは 3 つの方法で作成される: 抽選（§8）、一般販売の購入（`POST /tickets/checkout`、§5）、そして
  管理者専用の手動発行（`POST /tickets/add`、サポート／テストのために残している暫定措置）。
- **Marketplace**: `categories.is_resale_capped`、`album_details`、`genres`/`album_genres`、`merch_details` — 完全な
  ORM + スキーマ + サービス + ルーター。
- **画像のアップロード**: `idols.profile_image_url` / `products.image_url`、ローカル／S3 のストレージの抽象化
  （`app/utils/storage.py`）、作成時のインラインのアップロードと、後で置き換えるための専用の
  `POST /{domain}/{id}/image`。詳細: `database-design_JP.md` §9。
- **シードデータ**（`scripts/seed.py`）: 冪等 — 事務所 3 社、ユーザー 8 人、5 グループ + ソロ 3 人にわたるアイドル
  25 人、会場 6、公演 6、券種 18（抽選 + 一般販売）、カテゴリ 5、20 品目のマーケットプレイス、希望／応募付きの抽選
  キャンペーン 2 件、手動発行のチケット 1 枚。アイドルの肖像と商品のジャケットは、本物の `get_storage().save()` の
  パイプラインを通した手続き的なプレースホルダーのアート — `tests/fixtures/README.md` を参照。`scripts/seed_ja.py` は
  同じ構造の日本語版の代替（`seed.py` のヘルパーを再利用する。カラー／ポジション／ジャンル／カテゴリのような
  ルックアップのキーとフィクスチャのファイル名は英語のまま）。この 2 つはデータベースごとに排他的で — どちらかの
  目印となる事務所が存在すれば、それぞれスキップする。
- **通知**（`app/db/models/shared/notification.py`）: 12 種類のイベントをカバーし、参照するエンティティの種類ごとに
  nullable な FK を 1 つずつ持つ `notifications` テーブル（`database-design_JP.md` §3.19）。発行元はインラインで発火
  する（cron／Beat のジョブはない）: `order_service.checkout()`、`ticket_service.checkout_ticket()`/
  `checkout_won_ticket()`、`user_service.verify_rtoken()`、`lottery_draw_service.draw_lottery()`（すべての当選者と
  落選者に `lottery_result`、加えて当選者には支払いのリマインダー。期限が近づいてから予定どおりにではなく、抽選時に
  発火する。自身のコミットが入った直後に、`lottery_draw_completed` のために、
  `draw_lottery_task` が抽選のコミットの後に `concert_service.notify_managers_of_draw_completion()` を、ベストエフォートで
  呼ぶ — 実行した人だけでなく、公演の事務所のすべてのマネージャーに）、`lottery_entry_service._stage_entry()`（`lottery_registered`。ファンの応募がステージされた瞬間に
  発火する — 単一と一括の応募エンドポイントで共通で、応募自体と同じコミット）、
  `concert_service.notify_managers_of_draw_trigger()`（`lottery_draw_triggered`。マネージャー／管理者が抽選を押した
  瞬間に `PUT /concerts/lottery-draw/{id}` のルーターから発火する — クリックした人だけでなく、公演の事務所のすべての
  マネージャーが受け取る。抽選自体は Celery ワーカーに投げっぱなしで、これが、抽選が進行中であることを彼らの誰もが
  得られる唯一の記録だからである）、`concert_service.notify_managers_of_draw_failure()`（`lottery_draw_failed`。
  `app/tasks/lottery.py` の `draw_lottery_task` 自身の `except Exception` ブロックから呼ばれる — ロールバックし、
  トリガーの通知と同じ対象に通知し、その後元の例外を再送出するので、タスクは黙って成功したように見えるのではなく、
  Celery の `FAILURE` として表に出る。§8 の更新された通知の注記を参照）、そして `order_service.ship_order()`
  （`order_shipped`。マネージャー向けの「発送」ボタンである `PATCH /order/{order_id}/ship`（§4 の項目 43）から、
  注文の購入者本人に、`"shipped"` へのステータスの切り替えと同じコミットで発火する）。すべての書き込みは、それが
  説明するイベントと同じコミットに入る。ファン向けの API: `GET /notifications/mine`、`GET /notifications/unread-count`
  （ポーリング型、WebSocket／SSE のレイヤーはない）、`POST /notifications/{id}/read`、`POST /notifications/read-all` —
  自己スコープ、レート制限あり。`event_reminder` にはまだ発行元がない。`notifications.status`/`sent_at` はいずれに
  しても永久に `pending`/`null` のまま — その組は、このテーブル自体が駆動しない受信箱へのプッシュのステップを追跡
  するものである（下のメール送信を参照。別の経路）。
- **お問い合わせ（contact form、お問い合わせ）**: `POST /inquiries/submit`。ゲストにも開かれている（ログイン中の
  送信者は `user_id` で紐づけられる）。すべてのお問い合わせは `inquiries` テーブル（`database-design_JP.md` §3.20）に
  保存され、他のすべてのメールと同じ Celery の `send_email` タスクを通じて、入力されたアドレスに確認メールが送られる。
  メールは入力されたどんなアドレスにも届くので、悪用対策として 2 つの選択をした: 確認メールにはユーザー自身の
  テキストを決して含めない（トピックのラベルと参照 ID だけ）ので、このフォームを使ってこちらのアドレスから任意の
  内容を送ることはできない。そして 1 つのアドレスが受け取る確認メールは 1 時間に最大 3 通
  （`InquiryService.CONFIRMATIONS_PER_ADDRESS`）で、ルート自体もユーザーまたは IP ごとに 10 分あたり 3 件の送信に制限
  されている。アドレスごとの上限を超えた場合でも、お問い合わせは保存され、メールだけが省かれる。既知の隙間: 同じ
  アドレスへの 2 件の同時送信が両方とも上限のチェックを通過しうる（お金に関わるものではないので許容）。`+tag` の
  エイリアスは別のアドレスとして数えられる。そして **スタッフ向けの閲覧の経路はまだない** — お問い合わせは
  データベースの中でしか見られず、届いても誰にも通知されない。8 件のユニットテストとユニットテストスイート全体
  （475/475）、そしてルートが登録されることを確認する `import main` で検証した。マイグレーションとスイートは、その後
  CI で Postgres に対して通過した（§1）。まだ実際に Resend を通して送ったことはなく、ルートの結合テストもない。
- **お問い合わせページの FAQ の即時回答 — 実装済み、まだ本物の API に対して実行していない**。モデル:
  `claude-haiku-4-5`。最も安い選択肢で、`effort` の設定はなく（Haiku 4.5 はそれを拒否する）、プロンプトキャッシュも
  使わない（Haiku 4.5 は 4,096 トークン以上のプロンプトしかキャッシュせず、トラフィックの少ないサイトでは
  キャッシュの書き込みのほうが節約分より高くつく）。`DEBUG=true` の場合、サービスは `send_email()` と同じく、質問を
  ログに出力するだけで Claude を呼ばない。途中で切れた（`max_tokens`）回答や拒否された回答は「回答不可」を返す。ユニット
  テストは自分で `DEBUG` を設定し、呼び出し経路が実行される箇所ではすべて `_client` を偽物にするので、`.env` の内容に
  かかわらず、どのテストも実際のリクエストを送ることはできない。語り口は開発者が決めた: 明るくかわいらしく、事実は
  正確に述べる（§5 の商品のパーソナリティを参照）。`POST /inquiries/instant-answer`（認証は任意、ユーザーまたは IP
  ごとに 10 分あたり 5 回）は `FaqAnswerService.answer` を実行する。これは `app/content/faq.md` の内容だけから回答し、
  役に立てないときは常に `{"answerable": false}` を返す: FAQ がそれをカバーしていない、`ANTHROPIC_API_KEY` が未設定、
  モデルが断った、または呼び出しが失敗した。お問い合わせフォームが常にフォールバックなので、エラーにはならない。
  Claude の呼び出し（`faq_answer_service._ask_claude`）は、FAQ をシステムプロンプトに入れ、`messages.parse` で
  `FaqAnswer` への構造化出力を得る。`requirements.txt` に `anthropic==1.8.0` を追加した（ドライランのインストールで
  衝突はなかった）。FAQ にはコードで確認された事実だけを載せている。返金、チケットの譲渡、会場への入場、送料、
  支払い方法のポリシーはまだどこでも決まっていないので、ファイルのヘッダーのコメントに TODO として挙げている。
  検証: 9 件のユニットテスト（ユニットテストスイート 484/484）と、キーを設定しない状態でのプロセス内の HTTP 呼び出しが
  `200 {"answerable": false}` を返すこと。**日本語対応**: 日本語の FAQ（`app/content/faq.ja.md`）が `faq.md` を項目
  ごとに対応させており、即時回答のリクエストの新しい `lang` フィールド（`"en"`/`"ja"`、デフォルト `"en"`）で選ばれる。
  2 つのファイルは手で同期させなければならない。完結した日本語の質問は 10 文字より短いことがある（「返金できますか？」
  は 8 文字）ので、両方のお問い合わせのエンドポイントでメッセージの最小の長さを 10 から 5 文字に下げた。確認済み:
  全角スペースは通常のスペースと同じように取り除かれ、全角のメールアドレスの文字は拒否され（フロントエンドは NFKC で
  正規化する）、サーバーは長さを Unicode のコードポイントで数える。**まだ英語のみ**: 確認メール
  （`EmailTemplate.INQUIRY_RECEIVED`、およびその他すべてのトランザクションメール）と、`422`/`429` のエラーの
  テキスト。フロントエンドはそれらを表示する代わりに、エラーを独自の日本語のメッセージにマッピングする。この変更後の
  ユニットテストスイートは 489/489。
- **メール送信**: すべてのトランザクションメール — 認証のリンク、パスワードリセット、注文の受付、チケットの確定、
  抽選チケットの支払いの確定、お問い合わせの受付 — は `celery_app.send_task("app.tasks.email.send_email", ...)` を
  通り、`app/tasks/email.py` のワーカータスクに拾われ、それが `app/utils/email_sender.py` の Resend のラッパーを呼ぶ。
  各メールの件名／本文は、それぞれの呼び出し箇所に直接書くのではなく、`app/utils/email_templates.py` の
  `EmailTemplate` enum（`.subject`、`.render(**fields)`）に置いている。元の `BackgroundTasks.add_task` のやり方
  （認証メールのみ）を置き換えるもの — それは Celery タスク自身のワーカープロセスからは動かなかった（送信をぶら
  下げるためのリクエストスコープの `BackgroundTasks` がない）。これは `draw_lottery` がまだ自分で当落のメールを送って
  いたときに問題になった。今はもう送っていない（下記参照）が、アプリの残りは元に戻すのではなく、一貫性のために
  Celery ベースの送信を保った。これは上のアプリ内の `notifications` テーブルとは独立している: どちらも同じきっかけの
  イベントで発火するが、一方がもう一方にデータを送ることはない。**`draw_lottery` は意図的にメールを一切送らない** —
  当落はアプリ内の `lottery_result` 通知だけ（§8）。シードのファンの実際のメールアドレスに対して抽選のフローを
  テストしても、抽選のたびに本物の受信箱に大量のメールが届かないようにするためのスコープ変更である。もう何も参照
  しないので、`LOTTERY_WON`/`LOTTERY_LOST` は `EmailTemplate` から削除した。
- **Celery ワーカー**（`app/celery_app.py`、`app/tasks/`）: ブローカー + リザルトバックエンドは同じ Redis
  インスタンス上で、キャッシュ／レートリミッターとは別の DB インデックス。4 つのタスクモジュール:
  `app.tasks.lottery.draw_lottery`（マネージャーが実行、§8）、`app.tasks.email.send_email`（上のすべてのメール送信）、
  そしてワーカーに内蔵した Celery Beat が実行する定期ジョブ: `app.tasks.maintenance`（未払いの当選、§4 項目 69。監査
  ログの削除。終わった公演とデモの公演、項目 84。答えのない PayPal の決済、項目 85）と `app.tasks.analytics.run_etl`（項目 71）。通知の発行元は今もインラインで発火する。支払い期限の
  リマインダーは未解決のまま — §5 を参照。
- **12 個の DB トリガー／8 個のトリガー関数** が、`database-design_JP.md` §4 に挙げたお金／公平性の不変条件を強制
  している（ファンのみ購入可能、転売防止の上限、公演のチケットキャパシティ、抽選の応募上限、希望の必須チェック、
  抽選の希望と公演の一致、アルバム／グッズの相互排他のペア）。
- **機械可読なエラーコード**（2026-09-29）: すべてのエラーボディは `{"detail", "code"}`。例外は `code`
  （`CodedError`）を持ち、`app/exception/handlers.py` がそれをレスポンスに加え、空の結果は `404` ではなく `200`（`[]`
  または空のページオブジェクト）を返す。予期しない例外は CORS ヘッダーを保った JSON の 500（`internal_error`）を返し
  （`UnhandledErrorMiddleware`）、手動で検証したフォームのモデルは FastAPI 自身のものと同じ 422 のフィールドエラーの
  リストを返す。一覧: `api-spec_JP.md` §0。仕組み: `architecture_JP.md` §2。追加的な変更なので、`detail` だけを読む
  既存のクライアントは影響を受けない。

## 3. 検証方法（とその限界）

~~このプロジェクトのほとんどは、稼働中の Postgres／ネットワーク接続に到達できない状態で作られてきた~~ —
**完了**: アプリは Supabase を Postgres のバックエンドとして Render（API）にデプロイされている。
`alembic upgrade head` は本物の Supabase インスタンスに対してクリーンに実行でき、デプロイされたアプリは稼働していて
到達可能であり、実際のエンドポイントがエンドツーエンドで試されている — §7 の PayPal Sandbox での購入は、ローカルと、
この同じデプロイ済みの Render アプリの両方で確認した具体例の 1 つである。`pytest` のスイート自体は依然として、
デプロイ済みの Supabase のデータベースではなく、使い捨ての Postgres（`tests/integration/conftest.py`）に対して
ローカルで実行している — それは「デプロイ済みのアプリがエンドツーエンドで動く」とは別の作業であり、ここでは主張
していない。

日々のローカル開発は、ほとんどの変更について依然として稼働中の Postgres に到達できない状態で行っているので、
それらは次の方法で検証する:

1. `app/`、`main.py`、`alembic/` 全体に対する `py_compile` の一括チェック。
2. すべての ORM モデルの `ForeignKey` の参照先と `relationship(back_populates=...)` のペアを AST ベースでスキャンし、
   すべての FK とリレーションシップのペアが解決できることを確認する。
3. アプリ内のすべての `from app.X import Y` 文を AST ベースでスキャンし、インポートされた名前が参照先のモジュールに
   存在することを確認する。

どちらも実際の SQL や稼働中のアプリを試すものではない — ある変更がそこで別途試されていないものについては、上の
デプロイレベルの検証の代用であって、置き換えではない。ローカルで稼働中の Postgres／Redis に到達できたときは、検証は
さらに進んでいる: `pip install` + `import main` のエンドツーエンド、実際のインポートに対する（構文だけでない）
`pytest tests/unit`、そして特に通知の機能については、空の状態からの完全な `alembic upgrade head` に加えて、実際の
HTTP で機能を動かし（登録 → パスワードリセットを要求 → それを完了 → `/notifications/mine`、`/unread-count`、`/read`
で通知を確認）、負荷の下でレートリミッターを確認した（予算を超えると 429）。その実行: 339/339 のテストが成功し、
リグレッションはなかった。

**結合テストは以前、共有の開発用データベースに対して直接実行されていた** — `app`/`worker`/`scripts/seed.py` が使う
のと同じもの。いくつかのテストは、テーブルが 0 行で `404`／空を返すことをアサートしていたが、それは本当に空の
データベースに対してしか成り立たず、実際のシードデータがあると失敗していた。根本から修正した: `tests/conftest.py` は
今、他の何かが `app.config.settings` をインポートする前に、`DATABASE_URL` を専用の `<name>_test` データベースに向け
直し、`tests/integration/conftest.py` はテストセッションごとに一度、そのデータベースを削除・再作成・完全に
マイグレーションする。`pytest tests` は今や開発用 DB の状態にかかわらず決定的で、実際のデータに触れることはない。
`pytest tests/unit` は稼働中の Postgres をまったく必要としない — 向け直しは純粋な文字列の書き換えである。

**ユニットのカバレッジの取り組み（`pytest --cov=app`、46% → 大幅に上昇、213 → 393 のユニットテスト）**: ユニットの
カバレッジがゼロだったすべてのイベントドメインのサービス（`ticket_type_service`、`lottery_campaign_service`、
`direct_sale_campaign_service`、`lottery_entry_service`、`lottery_preference_service`、`concert_service`、
`venue_service`）を埋め、`test_cache_service.py` を追加し（`CacheService` がキャッシュ層のすべてであるにもかかわらず、
以前はテストがなかった — そのテストはテストごとのモックではなく `tests/conftest.py` のセッション全体の `fake_redis`
に対して実行されるので、キャッシュヒットは本当にラップされたサービスの呼び出しを飛ばし、削除は本当にキーを消す）、
`test_notification_service.py` を追加し、既存の `product_service`/`payment_service`/`shipping_service`/`user_service` の
テストファイルで欠けていた分岐（`get_product_detail` のおすすめのロジック、`finalize_paypal_payment` のチケット／
注文の分岐、`verify_rtoken` など）を埋めた。

**ここでは意図的にカバーしていないもの**: `ticket_service.checkout_ticket`/`checkout_won_ticket` と
`order_service.checkout` — 項目 1 の売り越しの競合の修正の背後にある、`with_for_update()` による悲観的ロックの経路。
これらは代わりに本物の Postgres に対して競合のテストをしている（§5 を参照）: `checkout` は
`test_orders_concurrency.py`、`checkout_ticket` は `test_ticket_checkout_concurrency.py`、`checkout_won_ticket` は
`test_won_ticket_checkout.py`。

**結合テストのカバレッジの取り組み 2（本物の Postgres 16 + Redis に対する `pytest --cov=app`、行カバレッジ 85.3% →
94.6%、745 → 923 のテスト、すべて成功）**: 最初の 2 回の取り組みがモックに任せたり飛ばしたりした RBAC／事務所
スコープとお金の経路を狙った。`tests/integration/_seed.py`（DB に直接入れるフィクスチャの行 + 任意のロールの JWT の
発行。一括の `DELETE` で後片付けし、Postgres の `ON DELETE CASCADE` が API の作成した行も削除する）、注文の発送処理
（キャンセル／発送／管理者の上書き、事務所スコープのマネージャーの注文ページ）、商品の管理（詳細付き作成の
スコープ、画像のアップロード、一括追加、マネージャーページ、販売履歴、アーティストの解決）、アイドル／グループの
書き込み、配送先住所の所有権、チケット／公演のルーターのエラーのマッピングについての HTTP レベルのスイート、3 つの
競合テストを含む `checkout_won_ticket` のサービスレベルのスイート、そして Celery タスク、`email_sender`、
`db_triggers`、両方のストレージバックエンドのユニットテストを追加した。その過程で実際のバグを見つけて修正し
（§4 の項目 47）、それが浮き彫りにしたマネージャーページの認証の穴を塞いだ（項目 48）。モジュールごとの数値、各
スイートが証明していること、残っている隙間: **`docs/test-coverage_JP.md`**。

**dev での手動の結合テスト**（リリースの前）: **`docs/it-test-cases_JP.md`** に、準備中のリリースの
ケースがある（1.8.0 は 25 件: マイグレーションと PayPal のジョブ、PayPal サンドボックス、リグレッション。
9 件はローカル環境で成功、デプロイした環境ではまだ実行していない）。
本物のデプロイでしか分からないこと（dev のマイグレーションと定期ジョブ、本物のメール、デプロイしたフロントエンドと
API の組み合わせ、マイグレーション前のデータ）を確認する。ロジックは自動テストが証明している。

## 4. 既知の問題／技術的負債（単独ではなく、周辺のコードとあわせて修正する）

アイドルチケットのドメインにとっての重要度のおおよその順に並べている。「修正済み」と記した項目は、フォーク元の
ボイラープレートにもともとあったバグで、このプロジェクトの間に解消したもの — 新たに持ち込んだものではない。

1. ~~**購入手続きが 1 つのアトミックなトランザクションになっておらず、在庫の売り越しの競合がある**~~ — **修正済み**。
   `order_service.checkout()` はカートの合計と転売上限をチェックし、必要なすべての `Product` の行にわたって 1 つの
   `ORDER BY Product.id ... with_for_update()` のロックを取り（UUID の順で、デッドロックに対して安全）、`Order`/
   `OrderItem` の挿入と `create_payment()`（コミットしない）の間それを保持し、`commit_or_raise()` で一度だけコミット
   する — `ticket_type`/`sold_quantity` についての `ticket_service.checkout_ticket()` の「ロックを保持して一度だけ
   コミットする」パターンと同じである。まだ未解決: 抽選ジョブ（§8）にも最初から同じガードを設計する必要がある。

   **見つけて修正したリグレッション**: 上のロックは本物だったが、転売上限のあるカテゴリの商品では黙って効いて
   いなかった（`categories.is_resale_capped` は DB レベルでデフォルトが `true()` — category.py:16 — なので、これは
   エッジケースではなく普通のケースだった）。数行前にある転売上限の事前チェック
   （`capped_products = db.query(Product).filter(...).all()`）が、本当の在庫チェックのクエリの `with_for_update()` が
   実行される *前に*、同じ `Product` の行をセッションのアイデンティティマップに読み込んでいた。Postgres は依然として
   正しく行ロックを取っていたが、SQLAlchemy は新しくロックした行ではなく、ロック前の古い Python オブジェクトを
   返していたので、`product.quantity < item.quantity` は古いデータに対して実行されていた。直接確認した: 上限のある
   カテゴリで `quantity=1` に対して 3 つの同時の購入手続きを競合させると、3 つすべてが「成功」し、最終的な在庫は
   `-2` ではなく `0` になった — 典型的な更新の消失で、各スレッドが同じ古い `quantity=1` を読み、それぞれ独立に `0` を
   書き込んでいた。`with_for_update()` のクエリに `.populate_existing()` を加えて修正した。これにより SQLAlchemy は、
   アイデンティティマップのコピーを新しくロックした行で上書きする。これは目視ではなく、下の新しい並行性のテストで
   見つけて確認した — ロックは書面上は正しく読めたので、表面化させるには、本物の Postgres に対する本当の並行
   トランザクションが必要だった。

   **検証**: `tests/integration/marketplace/test_orders_concurrency.py`（2 つのテスト: 在庫 1 個に対して 3 つの購入手続きを
   競合させる売り越しのガードと、N 個の在庫に対して N 個の購入手続きを競合させ、ロックが過度に直列化しないことも
   確認する在庫ちょうどのバリエーション）と `tests/integration/events/test_lottery_concurrency.py`（同じ公演に対して
   2 つの同時の `LotteryDrawService.draw_lottery` の呼び出しを競合させ、そこでの同じ `with_for_update()` のパターン —
   下の項目 8 — が実際に直列化することを確認する）。どちらも共有の `tests/integration/_concurrency.py` のハーネス
   （モックではなく、Docker で動かした本物のテスト用 Postgres に対して `threading.Barrier` で同期させた競合スレッド）
   を使う。修正後、スイート全体がクリーンであることを再確認した: ユニット 393/393、結合 235/235（既存の 232 + これら
   新しい 3 つ）。
2. ~~**レートリミッターのキーにルートが含まれていない**~~ — **修正済み**。`ip_key`/`user_key` は今、
   `request.scope["route"].path` を Redis のキー（`rate:ip:<route>:<ip>`）に含めるので、`key_func` を共有するエンド
   ポイント同士が 1 つのカウンターを共有することはもうない。
   ~~**`ip_key` に `X-Forwarded-For`/`X-Real-IP` の処理がなかった**~~ — **修正済み**。Render のリバースプロキシの背後
   では、`request.client.host` はすべての訪問者について Render 自身のエッジの IP だった。手作りの `X-Forwarded-For` の
   解析ではなく、`uvicorn.middleware.proxy_headers.ProxyHeadersMiddleware`（Render のネットワークだけがコンテナに
   直接到達できるので `trusted_hosts="*"`）でトランスポート層で修正した — そのヘッダーはクライアントが設定できる
   ので、素朴な解析では攻撃者がリクエストごとに新しいバケットを作れてしまう。（この修正自体も偽装可能だったため、
   置き換えた — 項目 49 を参照。）
   ~~**さらに 2 つの本当のバグ**~~ — **修正済み**: (a) リミッターの `GET` → 条件付きの `SETEX`/`INCR` の流れは
   アトミックでない「チェックしてから実行」で、同時リクエストの集中がすべて「まだカウンターがない」と見て、決して
   制限に引っかからないことがありえた。1 つの `MULTI` トランザクション（`SET key 0 EX window NX` + `INCR`、下の注記を
   参照）に置き換えた。(b) Redis の呼び出しの周りにエラー処理がなかった — 障害時には、ログインを含むレート制限された
   すべてのルートが 500 になっていた。今は `try/except redis.RedisError` で包み、障害時には強制よりも可用性が重要
   なので、フェイルクローズではなくフェイルオープン（リクエストを通す）にしている。`tests/unit/test_rate_limit.py`
   （逐次的な制限のテストと、`limit=10` のバケットに 50 件のリクエストを投げるスレッドによる並行性のテスト）で
   カバーしている。`user_key` は依然として、`request.state.user` を設定するために `get_current_user` が先に実行される
   ことに暗黙的に依存している — 規約によって成り立っている、強制されていない順序であり、それ自体はバグではない。

   ~~**残るリスク: `INCR` と条件付きの `EXPIRE` が 2 つの別々の呼び出しだった**~~ — **修正済み**（`docs/bugs_JP.md`
   #22）。その間でのクラッシュ、再起動、接続の切断があると、TTL のないカウンターが残り、それは増え続けるだけなので、
   そのクライアントはそのルートで永久に 429 を受けていた。今は `SET key 0 EX window NX` と `INCR` が 1 つの
   `MULTI`/`EXEC` トランザクションに入る: キーは常に TTL 付きで作成され、2 つのコマンドの間に何も実行されることは
   ない。Lua スクリプトでも動くが、必要ない: 古い版で Lua が必要だったのは `INCR` の結果（`if count == 1`）で分岐して
   いたからにすぎず、`SET … NX` はその条件を Redis の中に移すので、固定のコマンドのリストで十分である。これにより、
   `EVAL` のための `fakeredis` の追加の `lupa` への依存も避けられる。ユニットテスト: `test_counter_always_has_a_ttl`
   （TTL が設定されていることをチェックする。クラッシュの時間の隙間自体はユニットテストでは再現できない）。
3. ~~`app/db/base.py` がすべてのモデルをインポートしていなかった~~ — **修正済み**。`Base` は今
   `app/db/base_class.py` にあり、`app/db/base.py` は純粋な集約モジュールである。`architecture_JP.md` §5 を参照。
4. ~~**Webhook の処理が冪等でない**~~ — PayPal を実際に統合した時点で **修正済み**（§7）。`finalize_paypal_payment` は
   `payment.status == pending` のときだけ実際の処理を行うので、重複した、または順序の乱れた Webhook の配信は、二重の
   処理ではなく何もしない操作になる — 別のイベント ID の台帳が必要なかった理由は §7 を参照。
5. ~~**スキーマの型の小さな不整合**: `Product.price` は `Float` なのに `OrderItem.price` は `Integer`（注文履歴で
   小数の価格が切り捨てられる）。`ShippingAddress.postal_code` は `Integer` で、英数字の郵便番号（英国、カナダ、
   日本）で壊れる~~ — **修正済み**。2 つのマイグレーション（`54347349d0f2`、`bfadb696c92a`）: `orders_items.price` →
   `Float`、`shipping_addresses.postal_code` → `String`。どちらも既存のカラムを広げるものなので、バックフィルは不要。
   HTTP の境界での `response_model=`／リクエストボディの型変換によって型の修正が黙って元に戻されないよう、対応する
   Pydantic のスキーマ（`OrderItem`、`ManagerOrderItemRead`、`ProductSaleRead`、`ShippingBase`）もあわせて更新した。
6. ~~**CORS の `allow_origins` がハードコードされている**~~ — **修正済み**。`main.py` は `CORS_ORIGINS` の設定（カンマ
   区切り、デフォルト `http://localhost:8080`）から `origins` を組み立てる — `docs/deployment_JP.md` を参照。
7. ~~**`cart_service.add_to_cart` が `Product` の行をロックしない**~~ — **修正済み**。在庫のチェックは今、隣の `Cart` の
   行の検索と同じく、`with_for_update()` でロックした行に対して実行される。購入手続き自身のロック（項目 1）がすでに
   お金の安全性の本当のゲートだった — `add_to_cart` は決して `product.quantity` を減らさない — が、このロックがないと、
   同時のカート追加が購入手続きの途中で減らす前の数量を読んでしまいうる。売り越しの問題ではなく、古いデータを読む
   問題である。
8. ~~**抽選ジョブに独自の並行性ガードが必要**~~ — **修正済み**。§8 を参照。
9. ~~**トリガーのエラーにきれいな着地点がない。**~~ — **修正済み**。`app/exception/db_triggers.py` は
   `TriggerViolationError` + 型付きの 8 つのサブクラス、捕捉した `DBAPIError` の Postgres のメッセージを各トリガーの
   既知の文言と照合する `translate_trigger_error()`、そしてトリガーが発火しうるあらゆる書き込みで素の
   `db.commit()`/`db.flush()` を置き換える `commit_or_raise()`/`flush_or_raise()` を追加する。トリガーでカバーされた
   挿入／更新に到達するサービス関数とそのルーターに組み込まれ、それぞれが `TriggerViolationError` を捕捉して
   `e.status_code`（ファンのみ購入可能のトリガーは 403、それ以外は 400）でマッピングする。
   `app/exception/checkout.py` と同じ「サービスで送出し、ルーターで捕捉する」形に従う — `architecture_JP.md` §2 を参照。
10. ~~`products`/`categories` にまだ事務所スコープがない~~ — **`products` については修正済み**。`categories` は、
    カテゴリを変更するすべてのエンドポイントがすでに `require_admin` 専用なので、そもそも必要なかった。商品には
    `company_id` のカラムがないので、`product_service._resolve_product_company_id()` は、それを参照している
    `album_details`/`merch_details` のいずれかを通じて、次にその行の `idol_id`/`group_id` を通じて所有者を解決する。
    `update_product`、`set_product_image`、`delete_product` は今これをチェックし、自分の事務所の外のマネージャーに
    対して `ForbiddenError` を送出する。どちらのテーブルにも紐づかない商品（素のグッズ）は所有者なしに解決され、
    どのマネージャーのものでもないままになる — 隙間ではなく意図的な状態である。素の `Product` は作成時にはまだ
    アイドル／グループとのつながりを持たないので、`add_product`/`add_bulk_products` はスコープされないままにする。
11. ~~**古くなったユニット／結合テストが本番のコードからずれていた**~~ — **修正済み**。`TestProductService`、
    `TestCategoryService`、`TestCartService`、`TestUserService`、`TestPaymentService` にまたがるいくつかのテストが、
    すでに正しいサービスのコードからずれていた — 項目 10 のスコープの修正で追加された必須パラメータ、間違った
    `*Update` クラスに入れ替わったスキーマ、新しい `with_for_update()` の段を考慮していないモックのチェーン、文書化
    された列挙対策の挙動（§4 の項目 18）と矛盾するアサーション、そして必須の `idempotency_key` フィールドの欠如
    （項目 16）。すべてアプリのバグではなくテストのバグだった — どの失敗も、入ったサービスの変更にスイートが追い
    ついていなかったもので、テストをそれに合わせて更新して修正した。
12. ~~**シードのアカウントが、ハードコードされ公開でコミットされたパスワードを共有している**~~ — **修正済み**。
    `scripts/seed.py` は管理者 1 人、マネージャー 3 人、ファン 12 人をすべて同じパスワードで作成する — 今は環境変数
    から読む `SEED_PASSWORD`（`os.environ.get("SEED_PASSWORD", ...)`）で、古いハードコードされた文字列はローカル開発
    用のフォールバックのデフォルトとしてだけ残している。`.env.example` はこの変数を記載している（任意で開発専用なので
    コメントアウトしている）。本物のデータベースに対してこのスクリプトを実行する前に実際にそれを設定するのは、依然
    としてデプロイする人の責任である — これが解決するのは「リポジトリにコミットされ、どこでも黙って同じ」という
    問題であって、「そもそも推測可能なアカウントで本番のデプロイにシードしない」という問題ではない。それは
    デプロイする人の別の判断である。
13. ~~**商品の書き込みで不正な `category_id` を渡すと生の 500 でクラッシュした**~~ — **修正済み**。
    `add_product`/`update_product`/`add_bulk_products` は存在チェックなしで `category_id` を設定していたので、不正な ID は
    4xx ではなく、コミット時に捕捉されない `IntegrityError` を送出していた。`update_product` は今 `NotFoundError` を送出
    する。`add_bulk_products` は参照されるすべてのカテゴリを最初にチェックし、全件成功か全件失敗かにする。
14. ~~**素の「Merch」の商品に事務所の所有者がまったくない**~~ — **修正済み**。マネージャーは、*名前* がどの事務所の
    ものかを示しているのに、それを強制する構造上のつながりがないグッズを編集／削除できた — `_resolve_product_
    company_id` にはグッズの所有者を解決する対象が何もなかった。ほぼ同じ 2 つ目の詳細テーブルを作るのではなく、
    `Lightstick` カテゴリを `Merch` に統合し、`lightstick_details` を `merch_details` に一般化することで修正した —
    ビジネスルールの中で、ペンライトとその他の公式グッズを実際に区別するものは何もなかった。理由の全体:
    `database-design_JP.md` §3.15/§3.17。
15. ~~**`shipping_addresses` の行を持つユーザーでは `DELETE /profile/delete` が 500 になった**~~ — **修正済み**。
    `Users` の `shipping_addresses`/`cart`/`orders`/`payment` へのリレーションシップに `passive_deletes` がなかったので、
    SQLAlchemy は親の削除の前に各子の `user_id` を null にしようとし — FK はすでに DB レベルで `ON DELETE CASCADE` を
    宣言しているのに、それが `NOT NULL` 制約に違反していた。4 つすべてに `passive_deletes=True` を加えて修正し、
    SQLAlchemy が Postgres 自身のカスケードに任せるようにした。
16. ~~**どちらの購入のエンドポイントにも、クライアントの再試行に対する冪等性がない**~~ — **修正済み**。
    `payment.idempotency_key` は `UUID NOT NULL UNIQUE` のカラムで、`PaymentCreate`/`TicketCheckoutCreate` はどちらも
    それを必須とし、購入手続きは他のことをする前に一致するキーをチェックして、2 つ目の `Payment` 行を作るのではなく
    `DuplicateIdempotencyKeyError` を送出する。ダブルクリックや再試行は今、二重課金ではなくきれいな拒否を受ける。
17. ~~**`delete_group`/`delete_idol` が行をハードデリートしていた**~~ — **修正済み**。どちらも実際のカスケードの挙動を
    持つ FK の参照先である — ハードデリートは公演の出演者の履歴を消したり（`ondelete="CASCADE"`）、商品のアーティストの
    帰属を宙に浮かせたり（`ondelete="SET NULL"`）してしまう。どちらのサービスも今は `is_active` による論理削除を行い、
    対応する `reactivate_group`/`reactivate_idol` のエンドポイントがある。ストア向けの読み取りは `is_active=True` に
    フィルタし、マネージャー／管理者の読み取りと ID による取得はフィルタしないので、編集フォームは無効化された行を
    読み込んで再有効化できる。グループを無効化してもそのアイドルには連鎖しない。無効化されたアイドル／グループは
    *新しい* 紐づけ（アイドルをそこに割り当てる、新しいリリースを紐づける）を受け付けないが、既存のものには触れない。
    どちらの `Update` スキーマも部分的なボディではないので、再有効化は一般的な `PUT /update` のフィールドではなく、
    専用の `PATCH .../activate/{id}` である。
18. ~~**認証／リセットのトークンを開発中に確認する手段がなかった**~~ — **修正済み**。ローカル開発では
    `SENDGRID_API_KEY` はプレースホルダーなので、認証／リセットのメールは常に送信に失敗し、送信はリクエスト／
    レスポンスのサイクルの外で行われる（元は `BackgroundTasks` の呼び出しで、今は Celery タスク — 項目 27）ので、
    中のトークンが目に見える形で着地する場所がなかった。`settings.DEBUG=true` は今、本物の SendGrid の呼び出しを
    試みる前に、トークンを含むメール本文全体をコンソールに出力する。API のレスポンスでトークンを返すことで解決
    しなかったのは意図的である: `forgot-password` は意図的に列挙対策をしており（メールアドレスが登録されているか
    どうかにかかわらず同じレスポンス）、レスポンスに本物のトークンがあると、そのサイドチャネルが再び開いてしまう。
    本番では `DEBUG` は必ず `false` にすること。

19. ~~**ファンが同じ公演について、一般販売のチケットと有効な抽選の権利の両方を持てた**~~ — **修正済み**。
    `lottery_entry_service.apply_to_lottery` は、ファンに別のティアの抽選への応募を許す前に、既存の有効なチケットを
    チェックしていなかった — 今は存在すれば `BadRequestError` を送出する。`ticket_service.checkout_ticket` は一般販売の
    購入の前に抽選の状況をチェックしていなかった — 今はその公演の抽選の応募がまだ `pending` または `won` なら
    `LotteryEntryUnresolvedError` を送出する。有効なチケットなしで `won` のケース（当選したのに支払い期限を過ぎさせた
    ファン）は、`trg_tickets_one_per_concert` だけでは捕まえられない隙間である。本物のフィクスチャの行に対する 4 つの
    新しい結合テストで検証した。
20. ~~**`pytest tests` が共有の開発用データベースに対して直接結合テストを実行していた**~~ — **修正済み**。修正の全体は
    §3 を参照。これが、本当に空のデータベースに対してしか成り立たない「空のテーブル」の挙動をアサートしていた十数件の
    テストの実際の根本原因だった — 十数件の別々のバグではなく、1 つの共通のバグ。
21. ~~**購入のたびに商品一覧のキャッシュが古くなる**~~ — **修正済み**。`order_service.checkout()` も
    `payment_service.finalize_paypal_payment()` も、どちらも `Product.quantity` を減らすのに、購入が成功しても商品の
    キャッシュを無効化していなかった。どちらも今、数量の書き込みを制御するのと同じ成功条件のもとで、コミットの直後に
    `delete_cached_products()` を呼ぶ。`get_cached_products` は依然として、スキーマを再利用するのではなく `ProductRead` の
    一部を生の dict として手で組み立てている — スキーマの変更はキャッシュの経路には伝わらない。ここでは対処して
    いない。同じ取り組みで `get_store_page_data` をキャッシュの対象に加え、2 つ目の手作りの dict ではなく、本物の
    `StorePageRead` モデルをダンプして組み立てた。`paginated_product`/`filter_product` はキャッシュしないまま —
    `filter_product` のキーの空間は無制限でクライアントが制御するので、キャッシュすると、めったに読み返されない
    書き込みのコストを払い、認証されていない呼び出し元に Redis をゴミのキーで埋める手段を与えることになる。
22. ~~**ほとんどの関数に戻り値の型がなく、約 3% の引数に型がなかった**~~ — **修正済み**。`app/router` と
    `app/services` にわたる 406 件の実際の指摘で、今後は ruff の `ANN` ルールで強制する — `tests/*`/`scripts/*` は対象外。
    センチネルを返す関数には、ゆるい `str` ではなく正確な `Literal["forbidden", "not_found"]` のユニオンを付けた。
    注釈を書く過程で 2 つの本当のバグ（余分な引数による `TypeError`、インスタンスが期待される箇所でのリストによる
    `ValidationError`）と、FastAPI の落とし穴を見つけた — デコレーターに `response_model` がない場合、ルート自身の
    戻り値の型注釈が暗黙の `response_model` になるので、そこに素の ORM クラスがあるとインポート時にアプリが
    クラッシュする。必要な箇所で `response_model=None` にして修正した。理由の全体: `docs/architecture_JP.md` §5。
23. ~~**2 つのエラー処理の規約が共存していた: RBAC／事務所スコープの失敗のほとんどには文字列のセンチネル、購入／
    決済と DB トリガーの違反には本物の例外**~~ — **修正済み、例外に統一**。古い `_raise_for`/`_raise_for_link` の
    センチネルのパターンを使っていた 14 組のルーター + サービスはすべて、今は `NotFoundError`/`ForbiddenError`/
    `BadRequestError`（`app/exception/common.py`）を送出する — `docs/architecture_JP.md` §2 を参照。古いパターンが
    すべての失敗理由を 1 つの包括的な文字列で済ませていたのに対し、各送出箇所にはより具体的なメッセージを付けた。
    `idol_service._validate_refs` とその兄弟は、エラーだと判断する前に呼び出し元が結果を調べて上書きする必要がある
    ので、意図的にセンチネルを返す形を保っている。このグループの削除／割り当て解除の関数はすべて今、
    `Literal[True]` ではなく、削除／紐づけ解除した ORM オブジェクト自体を返すので、実際の行を必要とする呼び出し元が
    使える。
24. ~~**`{"msg": "..."}` を返すルーターがすべて素の `dict[str, str]` で、OpenAPI に文書化されたスキーマとして見えて
    いなかった**~~ — **修正済み**。`app/schema/common.py::MessageResponse` を追加し、そのようなエンドポイントを
    すべて（22 のルーターファイルにわたる 40 件）`response_model=MessageResponse` に切り替えた。
    `/account/login`/`/account/refresh`/`/profile/logout` は生の `JSONResponse` のまま（Cookie の処理、または `msg` と
    並ぶ追加のフィールドのため）。フロントエンドから見える本当の変更が 1 つ:
    `products.py::delete_existing_product` は `{"msg": ...}` ではなく `{"detail": ...}` を使っていた — 今は兄弟のすべての
    エンドポイントと一致するので、そこで `response.detail` を読んでいるクライアントは `response.msg` に切り替える必要が
    ある。
25. ~~**さらに 4 つのルーター関数が `response_model` なしで生の `dict` を返していた**~~ — **修正済み**。
    `cart.py::check_cart`、`products.py::search_existing_product`/`paginated_product`/`filter_product` は今、本物の
    `response_model`（`CartDetailRead`、`ProductWithCategoryRead`、`ProductsPageRead`）を宣言する。
    `ProductWithCategoryRead` は `ProductRead` の変更ではなく新しいスキーマである — `ProductRead.category` は解決済みの
    名前（`str`）で、これら 3 つの関数は `Category` のリレーションシップが付いたままの生の `Product` の行を返すので、
    それらには `CategoryRead` を直接埋め込むのが正しい。`POST /cart/add_cart` にも同じ根本的な隙間がある
    （`response_model=None` でオプトアウトし、生の `Cart` オブジェクトを返す）が、ここでは触れていない。
26. ~~**`-> dict[str, Any]` と型付けされた残りのサービス関数はすべて素の dict を組み立てて返し、HTTP の境界で
    `response_model=` がそれをスキーマに整形することに頼っていた**~~ — **修正済み**。7 つのサービスファイルにわたる
    21 の関数が今、本物のスキーマのインスタンスを組み立てて返す — どれもすでに対応するスキーマと、ルーターでの
    `response_model=` を持っていた。`product_service._build_product_cards` が `list[dict]` ではなく
    `list[ProductCard]` を返すようになったことは波及効果を持った: カードを dict のキーで読んでいた呼び出し元
    （`get_product_detail` のおすすめのロジック、`group_service.get_group_detail` のアーティストのフィルタ）は属性アクセスに
    切り替えた。`ProductCard` は意図的に `from_attributes` の設定を持たない — 常に解決済みの値から手で組み立てられ、
    生の ORM の行から検証されることはない。これはユニットテストの落とし穴も浮き彫りにした: `MagicMock` はあらゆる
    属性アクセスを自動生成するので、`from_attributes` のスキーマの「属性がない → デフォルトを使う」というフォール
    バックが働かない — `debut_date`/`created_at`/などを明示的に設定していなかったモックは、以前は黙って通過していたが、
    サービスが本物のスキーマを組み立て始めると検証に失敗した。共有のモックのファクトリが、対象のスキーマが必要と
    するすべてのフィールドを設定するようにして修正した。
27. **メール送信を `BackgroundTasks` から Celery に移し、認証だけでなくそれ以外にも広げた**。
    `email_verification_process` は以前 `BackgroundTasks.add_task` で発火していた — リクエストスコープのフローなら
    問題ないが、`lottery_draw_service.draw_lottery` はそれ自体が Celery タスクで、`BackgroundTasks` をぶら下げる
    リクエストがないので、その当選／落選／支払いのリマインダーの通知には対応するメールがなかった。すべてのメール
    送信（認証、注文の受付、チケットの確定、抽選の当選、抽選の落選、抽選チケットの支払いの確定）は今、各呼び出し
    箇所で `celery_app.send_task(...)` によって送られる 1 つの `app.tasks.email.send_email` Celery タスクを通る。件名／
    本文のテキストはインラインの f 文字列から、`app/utils/email_templates.py` の `EmailTemplate` enum に移した。
    メールごとに 1 つのメンバーで、`.subject` と `.render(**fields)` を持つ。これを組み込む過程で 2 つの本当のバグを
    見つけた: `app/tasks/email.py` のタスク関数が、呼んでいる `send_email` ヘルパーと同じ名前だったので、自分の
    インポートを覆い隠し、何かを送る代わりに自分自身を再帰的に呼んでいた。そして `app/celery_app.py` の `include` の
    リストに新しい `app.tasks.email` モジュールが載っていなかったので、ワーカーがタスクを見つけることは決してなかった。
28. **Redis のキャッシュを商品一覧の先へ、認証不要で個人化されていない他のすべてのページ単位の読み取りに広げた**:
    `GET /concerts/events-page`、`GET /idols/members-page`、`GET /groups/groups-page`、`GET /venues/all`、
    `GET /idol_colors/all`。既存の商品キャッシュ（`app/cache/cache_service.py`）と同じ形: msgpack でシリアライズ、
    TTL 5 分（`_TTL_SECONDS`）、キャッシュされたページを変えうるすべての追加／更新／削除／再有効化で無効化し、
    それは更新系のサービス呼び出しが成功した直後にルーターから呼ぶ — サービスの中からではない。`cache_service.py` は
    読み取り側のためにすでにこれらのサービスをインポートしており、サービスがそれをインポートし返すと循環インポートに
    なるからである。`groups-page` の `member_count` と `members-page` のアクティブなグループのフィルタは、それぞれ
    *もう一方の* ドメインの行に依存しているので、アイドルの追加／更新／削除／再有効化は両方のキャッシュを無効化し、
    グループの追加／更新／削除／再有効化も同様である。会場／メンバーカラーの編集は、`events-page` に埋め込まれた
    `VenueRead` や、アイドルに埋め込まれたカラーの 16 進数値を無効化 **しない** — お金に関わらない見た目のフィールドで
    の（最大 5 分の）古さを許容しており、商品キャッシュが項目 21 ですでに行い文書化したのと同じトレードオフで、ここ
    ではそれ以上追いかけていない。
29. **同じキャッシュを、マネージャー／管理者のすべての設定ページに広げた**: `GET /idols/manager-idols-page`、
    `GET /idols/manager-idol-form-page`、`GET /groups/manager-groups-page`、`GET /concerts/manager-events-page`、
    `GET /products/manager-products-page`、`GET /products/manager-product-form-page`、`GET /management_companies/all`。
    項目 28 と同じ TTL + 書き込み時に無効化する形。これらは空の結果で 404 になることはない（新しい事務所の空の商品
    一覧は普通の状態）ので、ストア向けのページと違い、キャッシュの前後で扱う `None` の分岐はない。事務所ごとに
    キーを分けているのは 2 つの商品ページだけ（`products:manager_products_page:<company_id|"all">`）で、それはこれらが
    スコープされている唯一のものだからである — マネージャーのキャッシュされたページが、他の事務所のものや管理者の
    フィルタなしの表示に漏れてはならない。その `company_id` は `Product` 自体のカラムではない（`album_details`/
    `merch_details` を通じて間接的に解決される）ので、無効化は、ある書き込みが実際にどれに触れたかを計算するのでは
    なく、`redis_client.keys(...)` ですべての事務所のキーを消す — O(N) のスキャンで、このプロジェクトのキーの数なら
    問題ないが、トラフィックの多いデプロイでそのままにしたいものではない。アイドル／グループ／メンバーカラーの変更は、
    それらの行を埋め込んでいるマネージャーページ（アイドル／グループのフォームのドロップダウン、カラーの選択肢）を
    相互に無効化する。項目 28 のメンバー／グループの相互無効化と同じ理由付けである。当時、これらの GET エンドポイントは
    どれも認証をチェックしていなかった。6 つの `manager-*-page` は今はチェックする（項目 48）。
    `/management_companies/all` は設計上公開のまま（事務所名だけで、選択肢用、`api-spec_JP.md`）。
30. ~~**`POST /order/checkout` が、モック決済が拒否された場合でも「ご注文を受け付けました」とメールしていた**~~ —
    **修正済み**。`OrderService.checkout` はアプリ内の `order_confirmation` 通知を正しく
    `payment.status == PaymentStatus.success` で制御しているが、ルーターの `EmailTemplate.ORDER_PLACED` の送信には
    そのような制御がなかった — 例外でない戻り値ならいつでも発火し、拒否（`simulate_succ=false`）は送出せず、単に
    `order.status = cancelled` にして普通に戻る。monolith の README のために購入のフローを書いている途中で見つけた。
    `order.status == OrderStatus.cancelled` のときはメールを省くことで修正した。対応するチケットの経路
    （`ticket_service.checkout_ticket`）にはこのバグはなかった — そのメール送信は、ルーターではなくサービスの中の、
    通知と同じ `if payment.status == PaymentStatus.success:` ブロックの中にすでにある。
31. **同じキャッシュをアイドル／グループの詳細ページに広げた**: `GET /idols/{id}/detail`、`GET /groups/{id}/detail`。
    項目 28/29 と同じ TTL + 書き込み時に無効化する形だが、1 つの共有キーではなく ID ごとのキー（`idols:detail:<id>`、
    `groups:detail:<id>`）で、各 ID がそれぞれのキャッシュエントリになる。アイドルの詳細ページはそのグループと兄弟
    （同じ `group_id` を持つ他のアイドル）を埋め込み、グループの詳細ページはすべてのメンバーのアイドルのデータを埋め
    込む — そのため、どちらの側への書き込みも、その書き込みが直接扱わない ID をキーにした詳細ページを無効化しうる
    （グループの改名では、更新のエンドポイントが ID を知ることのないアイドルのキャッシュを破棄しなければならない）。
    毎回の書き込みの前にどの ID が `group_id` を共有しているかを解決するのではなく、
    `CacheService.delete_cached_idol_details`/`CacheService.delete_cached_group_details` はそれぞれ
    `redis_client.keys(...)` で名前空間全体を消す。項目 29 のマネージャーの商品の無効化と同じ O(N) のスキャンの
    トレードオフ — どちらの側の書き込みも両方のキャッシュに影響しうるので、アイドルとグループのすべての変更
    （追加／更新／削除／再有効化／画像のアップロード）から一緒に呼ばれる。
32. **`cache_service.py` を関数を並べただけのモジュールから `class CacheService`（すべて `@staticmethod`）に変換した**。
    `architecture_JP.md` §2 の 2 番で文書化しているルーター／サービス層の規約に合わせたもの — 9 つのファイルにわたる
    すべての呼び出し元は今、各関数を名前でインポートする代わりに `CacheService` をインポートし、
    `CacheService.get_cached_x(...)`/`CacheService.delete_cached_x(...)` を呼ぶ。`cache_service.py` の外に残っていた
    `redis_client` の直接の呼び出しを洗い出す中で、`products.py` に 2 か所（`add_new_product`、
    `add_new_product_with_detail`）見つけた。これらは、`products:store_page` も消す
    `CacheService.delete_cached_products()` を通さずに、`redis_client.delete("products:list")` を直接呼んでいた。
    どちらも `/products/all` のキャッシュしか消していなかったので、どちらかのエンドポイントで追加された商品は、ストア
    ページのキャッシュされた商品一覧を最大 5 分古いままにしていた。両方を `CacheService` 経由にした副作用として、今は
    修正されている。`rate_limit.py` の Redis の直接の呼び出し（今は `SET NX` + `INCR` のトランザクション、その後
    `ttl`）は意図的にそのままにした — 固定ウィンドウのレート制限はページのキャッシュとは別の関心事で、経由させる
    べき `CacheService` の対応物がない。
33. **`GET /products/{id}/detail` と `GET /concerts/{id}/detail` をキャッシュした**。どちらもフロントエンドから
    ホットパスとして報告されたもの（`ProductDetailPage.vue`/`EventDetailPage.vue`）。商品のほうは項目 31 の形を
    そのまま拡張したもの: `products:<id>:detail` で、すべての商品の変更のエンドポイントから無効化する（名前空間全体。
    アイドル／グループの詳細と同じ波及の理由付け — おすすめは他のすべての商品から引いてくる）。

    公演のほうはそう単純ではない: `ConcertDetailRead` は公開の公演／会場／券種／ラインナップ／キャンペーンのデータと
    並んで `has_ticket`/`has_won_lottery`/`entered_campaign_ids`/`my_lottery_preferences` をまとめており、この 4 つの
    フィールドは閲覧者ごとのものである — レスポンスをそのままキャッシュすると、あるファンのキャッシュヒットで別の
    ファンのチケット／抽選の状態が漏れてしまう。`concert_service.get_concert_detail`（削除）を、
    `get_concert_detail_public`（公演／会場／券種／ラインナップ／出演グループ／キャンペーンだけで、個人化された
    フィールドはスキーマのデフォルトの False／空のまま — これが `CacheService.get_cached_concert_detail` が
    `concerts:<id>:detail` にキャッシュする部分）と `get_personalization`（閲覧者ごとの 4 つのフィールドで、毎回の
    リクエストで新たに計算し、決してキャッシュしない）に分けることで修正した。`get_concert_detail_by_id` は、ファンが
    ログインしているときだけ `result.model_copy(update=...)` でそれらをマージする。ゲストはキャッシュされたものを
    そのまま受け取る。より単純な代替案（ログイン中のファンについてはキャッシュを完全に飛ばす）ではなくこちらを選んだ
    のは、チケット／抽選の状態のために毎回のリクエストで小さなキャッシュなしのクエリを 1 つ払う代わりに、ログイン中の
    トラフィックでもキャッシュヒット率を保てるからである — `get_cached_store_page` と同じ形。

    アイドル／グループの名前空間全体の無効化とは違い、公演のキャッシュされたまとまりを変えうるすべての書き込み（公演
    自体、その券種の 1 つ、抽選／一般販売のキャンペーン、出演者のクレジット）はすでに自分の `concert_id` を知っている
    （または、`ticket_type_id` しか持たないキャンペーンについては `TicketTypeService.get_ticket_type` で解決できる）ので、
    `CacheService.delete_cached_concert_detail(concert_id)` は正確な単一キーの削除で、`concert.py`（更新／キャンセル／
    出演者の割り当て／割り当て解除）、`ticket_type.py`（追加／更新／削除）、`lottery_campaign.py`、
    `direct_sale_campaign.py`（どちらも追加／更新／削除）に組み込まれている。

    **既知で許容している隙間、ここでは修正していない**: `TicketType.sold_quantity` と抽選キャンペーンの
    `entry_count`/`status` は、チケットの購入（`ticket_service`、`payment_service`）と抽選（`lottery_draw_service`、
    Celery ワーカーで非同期に実行）の間に変わる — どちらもこのキャッシュを無効化しないので、公演の表示上の残数／応募数
    は、購入や抽選の後、最大 5 分遅れることがある。意図的にそれらのフローの中まで追いかけていない: 項目 21 の商品
    キャッシュのバグとは違い、これが売り越しのリスクになることは決してない（`ticket_service`/`payment_service` の実際の
    キャパシティのチェックは、キャッシュではなく DB の現在の状態を読む）— 表示だけの古さであり、項目 28 の許容した
    会場／メンバーカラーの古さと同じ種類だが、見た目のフィールドではなくチケットの残数に関わるので、明示的に挙げて
    いる。
34. **結合テストのカバレッジの取り組み**。本物の Postgres + Redis（既存のローカルの `i-dolly-backend` Docker Compose
    プロジェクトの `postgres`/`redis` コンテナで、新しい環境ではなく、すでにビルドされた `i-dolly-backend-app` の
    イメージから動かした）に対して実行した — この項目のすべてのテストは静的に検証しただけでなく実際に実行しており、
    §3 のとおり、それ以外では稼働中の DB に到達できないセッションで結合テストについてそれが可能になったのはこれが
    初めてである。`tests/integration/identity/test_profile.py`（`/profile/me`、`/change-password`、
    `/forgot-password`、`/set-password`、`/logout`、`/make-admin`、`/create-manager`）と `test_account.py`
    （`/account/refresh`、`/verify-request`、`/verify`）、`tests/integration/events/test_venues.py`（`/venues` の完全な
    CRUD）、`tests/integration/shared/test_notifications.py`（4 つすべての `/notifications/*` エンドポイントで、
    `type="password_reset"` の行を直接投入 — order/ticket/lottery_entry/concert の FK を必要としない唯一の通知の種類）、
    `tests/integration/marketplace/test_payment.py`（`/payment/status/*`、加えて `create_order`/`capture_order`/
    `verify_webhook_signature` をモックした `/payment/paypal/capture` と `/payment/paypal/webhook` — 本物の PayPal
    サンドボックスの呼び出しはない）を追加した。`tests/integration/test_permissions.py`（既存の `Factory` を再利用）を、
    `/lottery_preferences/*`、`/apply` 以外の `/lottery_entries/*`、`/checkout` 以外の `/tickets/*` で拡張した。

    **途中で見つけて修正したもの**: `UserService.promote_admin`（`/profile/make-admin` の裏側）は、非推奨の `is_admin`
    カラムしか設定しておらず、`role` は決して設定していなかった — しかし `require_admin` がチェックするのは `role` で
    あり、`database-design_JP.md`/`architecture_JP.md` はそれを実際の正となる情報源としてすでに文書化している。その
    ため、それを行う唯一のエンドポイントでユーザーを昇格させても、そのユーザーは以前と同じく管理者のルートに到達
    できないままだった。今は両方を設定する（そのカラムはまだ削除されていないので、`is_admin` も設定し続ける）。
    `test_profile.py` のリグレッションテスト（`test_make_admin_promotes_role_not_just_the_deprecated_flag`）で捕まえた。
    これは、`role` がトークンに焼き込まれるのではなくリクエストごとに DB から新たに読まれるので、昇格したユーザーの
    *既存の* アクセストークンがすぐに管理者のアクセス権を得ることをアサートする。古い `is_admin` だけのチェックを
    試していた 2 つのユニットテスト（`test_user_service.py`）はそれに合わせて更新した。

    **ここではカバーしておらず、まだ未解決**: 実際に認証されたマネージャー／管理者としてのグループ／アイドルの CRUD の
    *成功* の経路（`test_permissions.py` の `Factory` には `group()` のビルダーがなく、既存のグループ／アイドルのテスト —
    ドメインごとに分かれた `test_main` のファイルにある — はどれも 401/403/404 の RBAC の境界までしか到達せず、本当の
    200 には至らない）。`/payment/status/order/{id}` の見つかった場合（本物の `/order/checkout` の裏に、商品／カート／
    配送先住所の完全なチェーンが必要で、ここでは作っていない — 401/404 の経路だけをカバーしている）。どちらも §5 を
    参照。
35. **すべての単純な読み取りのサービスメソッドで `Object | Literal[False]` → `Object | None`**（約 60 のメソッド、23 の
    サービスファイルと `cache_service.py`）。`None` は Python における本来の「何もない」を表す値であり、
    `db.get(...)`/`.first()` が見つからなかったときにすでに返す値なので、それらをラップする読み取りに、同じ意味の
    2 つ目の偽の値はもう必要ない — `architecture_JP.md` §2 の更新された規約の注記を参照。他の文字列の結果と並んで
    たまたま `False` を含む複数値のセンチネル（`product_service.update_product` の
    `Literal[False, "forbidden", "price_locked", "category_not_found"]` など）は意図的にそのままにした — それは別の、
    今も有効なパターン（`architecture_JP.md` §2 の「プライベートな複数値のヘルパー」のケース）で、この項目が触れた
    ものではない。`if not result:` をチェックしている呼び出し元はどれも変更が不要だった（`None` と `False` はどちらも
    偽）。明示的に `is False` を使っていたルーター／テストは `is None` に更新した。

    **途中で 2 つの本当の衝突を見つけた** — 同じ関数の中で、`False` と `None` がすでに 2 つの *異なる* 役割を果たして
    いたケースで、改名するとそれらが黙って 1 つに統合され、呼び出し元が頼っていた情報が失われるところだった:
    - `OrderService.cancel_placed_order` は、「注文が見つからない」に `None` を、「見つかったが、すでに発送済み」に
      `False` を返していた — `order.py` のルーターはそれらをそれぞれ 404 と 400 にしていた。2 つ目の偽の値を返す
      代わりに、「すでに発送済み」のケースで `BadRequestError` を送出して修正した。`architecture_JP.md` がこれについて
      すでに文書化している例外階層の規約に合わせたもの。ルーターは今、そのエンドポイントで `ServiceError` を捕捉する。
    - `CartService.add_to_cart` は、「在庫不足／商品が見つからない」に `None` を、「ユーザーが見つからない」に `False` を
      返していた（実際には到達しない — `user_id` は常にすでに検証済みの `get_current_user` から来るが、ルーターは
      それでもそれで分岐していた）。同じ修正: 2 つ目の偽の値の代わりに `NotFoundError`。

    どちらの衝突もテストでは捕まらなかった — 「すでに発送済み」の 400 の経路も、（実際には到達しない）「ユーザーが
    見つからない」の経路も、試しているものがなかったので、機械的な改名をしていたら、赤いテストが 1 つも出ないまま、
    両方の `HTTPException` の分岐が黙ってデッドコードになっていた。代わりに、何かを実行する前のレビューの間に、各
    ルーター自身の `is False`/`is None` の分岐を読んで見つけた。その後クリーンであることを確認した: ユニット
    393/393、結合 232/232（後者は項目 34 のとおり本物の Postgres/Redis のスタックに対して）。

36. **identity/events/shared にわたって、ハードコードされた値の集合の文字列 → `class X(str, Enum)`。マーケットプレイスで
    `OrderStatus`/`PaymentStatus`/`ShippingStatus` がすでに使っていたパターンに合わせた。** それまでは、ステータスの
    カラムを本物の Python の enum クラスで裏付けていたのはマーケットプレイスだけで、他のすべてのドメインは Python 側の
    型を持たない素の SQLAlchemy の `Enum("a", "b", "c", name=...)` を使い、サービスのコードは呼び出し箇所に散らばった
    生の文字列リテラルと比較していた（`current_user.role == "manager"`、`ticket.status = "paid"`、
    `NotificationService.create_notification(db, user_id, "order_confirmation", ...)` など）— そのどれかでタイプミスが
    あれば、境界で捕まる検証エラーではなく、黙って何もしないか、コミット時の `IntegrityError` になっていた。モデルの
    カラムごとに 1 つの新しいクラスを、そのフィールドの Read/Update モデルをすでに持っているスキーマファイルに置いた
    （`architecture_JP.md` §2 を参照）: `UserRole`（`schema/identity/user.py`）、`TicketTier`/`SaleMethod`
    （`schema/events/ticket_type.py`）、`ConcertStatus`（`schema/events/concert.py`）、`CampaignStatus`
    （`schema/events/lottery_campaign.py`）、`DirectSaleCampaignStatus`（`schema/events/direct_sale_campaign.py`）、
    `LotteryEntryStatus`（`schema/events/lottery_entry.py`）、`TicketStatus`（`schema/events/ticket.py`）、
    `NotificationStatus`/`NotificationType`（`schema/shared/notification.py`）、`ReleaseFormat`
    （`schema/marketplace/album_detail.py`）。すべてのモデルの `Column` は今、素のインラインの値のリストではなく、対応する
    クラスを使う（`Column(Enum(TicketStatus, name="ticket_status_enum"))`）。`server_default=` は Python のデフォルト値
    ではなく DDL のテキストなので、素の文字列ラベルのまま — 下にある Postgres の enum 型とラベルは変わらないので、
    マイグレーションは不要。触れたサービス／ルーターのファイル（約 30 ファイル: すべての `_manager_scope_violation`
    ヘルパー、`require_admin`/`require_manager_or_admin`、購入／決済／抽選のステータスの遷移、すべての
    `NotificationService.create_notification(..., notification_type=...)` の呼び出し箇所）にわたるすべての比較と代入は、
    今は生の文字列ではなく enum のメンバーを使う。意図的にそのままにしたもの: 前の項目の注記がすでに除外している
    センチネルを返す文字列（`Literal["forbidden", "not_found"]` などの複数分岐の関数の結果 — モデルのカラムの値の集合
    ではない）と、すべてのテストファイル。`str, Enum` のメンバーは素の文字列と等しいと比較され、既存のテストは、すでに
    enum を持っていたフィールド（`OrderStatus`/`PaymentStatus`）についてリテラルの文字列と enum のメンバーをすでに混在
    させているので、これを 22 ファイルにわたる約 280 か所のテストファイルに広げても、挙動の変化のない純粋な手間に
    なるだけだった。クリーンであることを確認した: ユニット 393/393、結合 232/232（項目 34 のとおり本物の Postgres/
    Redis のスタック）。

37. **項目 23 が残した隙間を閉じた: 項目 23 の一掃が対象にした古い `_raise_for`/`_raise_for_link` のルーターの
    ヘルパーを通っていなかったために、送出せずにまだ `Literal["forbidden", "not_found", ...]` のセンチネルを返していた
    6 つのサービスメソッド。** 他のすべての場所と同じ `NotFoundError`/`ForbiddenError`/`BadRequestError` の階層に変換した:
    `UserService.create_manager_user`、`ProductService.add_product_with_detail`/`update_product`/`set_product_image`/
    `delete_product`/`get_product_sales_page`、そして `LotteryDrawService.draw_lottery`（ルーターではなく
    `app/tasks/lottery.py` の Celery タスクから呼ばれる — そこで捕捉されない `ServiceError` はタスクを失敗させるだけで、
    これは以前の誰も読んでいなかった文字列のセンチネルより厳密に多くの情報を持つ。`PUT /concerts/lottery-draw/{id}` は
    投げっぱなしで、タスクの戻り値を調べることは決してなかったからである）。`draw_lottery` の戻り値の型は、早期
    リターンがどれも `dict` に一致しない素の文字列だったのに `-> dict` だった — 今は `-> LotteryResult` で、成功時は
    型のない dict のリテラルではなく本物の `LotteryResult(...)` のインスタンスとして組み立てる。すべてのルーターの
    呼び出し元は今、`if result == "...":` のチェックの連鎖の代わりに、1 行の `except ServiceError as e: raise
    HTTPException(status_code=e.status_code, detail=str(e)) from e` を行う。意図的なステータスコードの変更が 1 つ:
    `add_product_with_detail` の `category_not_found`/`owner_not_found`（POST のボディ内の不正な FK の参照）を 400 から
    404 に変えた。このコードベースで他のすべての「参照された行が存在しない」ケースがすでに扱われている方法に合わせた
    もの（`concert_service.add_concert`、`lottery_campaign_service.add_campaign` などはすべて、まさにこの形について
    `NotFoundError` を送出する）— 古い 400 をテストしているものは何もなかったので、これは文書化された契約を壊すのでは
    なく、本当の不整合を直したものである。`artist_inactive` は `BadRequestError`/400 のまま（参照の欠如ではなく状態の
    問題）、`forbidden`/`price_locked` は `ForbiddenError`/403 のまま。どちらも以前から変わらない。

    意図的に触れなかったもの: `idol_service._validate_refs` — 依然としてセンチネルを返し、そうあるべきである。これは
    プライベートなヘルパーで、その呼び出し元（`add_idol`/`update_idol`）は、エラーだと判断する前にその結果を調べて、
    ときには上書きする必要がある（`update_idol` は、アイドルがグループの無効化の前からすでにそのグループにいた場合、
    `"group_inactive"` をエラーではないものとして扱う）。すぐに `raise` される例外ではそれを表現できない —
    `docs/architecture_JP.md` §2 はすでに、これを見落としではなく「センチネルを返さずに送出する」ルールの唯一の正当な
    例外として文書化している。ただし、そのセンチネルの値自体は依然として素の `Literal["company_not_found", ...]`
    だったので、追加対応として、今は `idol_service.py` のヘルパーの隣に置いたローカルな `class _RefIssue(str, Enum)` に
    なっている — これはモデルのカラムの値の集合ではなく、2 か所（`add_idol`/`update_idol`）で比較されるプライベートな
    ヘルパー自身の複数分岐の結果にすぎないので、`app/schema/` ではない。項目 36 の enum の一掃と同じ動機（メンバー名の
    タイプミスは、`if error == "...":` の分岐に黙って決して一致しない文字列ではなく、捕まる `AttributeError` になる）を、
    `Column` ではなかったために項目 36 が届かなかった唯一のセンチネルを返すケースに適用したもの。挙動の変化はない —
    このヘルパーの内部の戻り値ではなく、その周りで送出される公開の `NotFoundError`/`BadRequestError` をすでにアサート
    していた既存の `add_idol`/`update_idol` のテストで確認した: ユニット 393/393、結合 232/232（項目 34 のとおり本物の
    Postgres/Redis のスタック）。

38. **偽または非 `None` だとすでにわかっている結果を再チェックし、クエリをそのまま返すのと決して違う挙動をしえない
    分岐を加えていた、約 33 の本当の読み取りメソッドを簡略化した。** 2 つの形:
    - 素の `list[X]` を返す読み取り（`result = db.query(X)...all(); if not result: return None; return result`）は
      `return db.query(X)...all()` にまとめ、型は `list[X] | None` ではなく `-> list[X]:` とした。`.all()` は `None` では
      なく常に `[]` を返し、ルーターの既存の `if not result: raise HTTPException(404, ...)` にとって `[]` は `None` と
      まったく同じく偽なので — 1 つのルーター（下記）を除くすべてのルーターについて、これは挙動の変化ではなく純粋な
      簡略化である。
    - `db_x = db.get(X, id); if not db_x: return None; return db_x`（間に他のロジックなし）だけの単一オブジェクトの
      読み取りは、直接 `return db.get(X, id)` にまとめた。型は `X | None` のまま — リストの場合と違い、
      `.get()`/`.first()` は本当に `None` を返しうる。
    26 ファイル: `concert_service`（`get_concerts`/`get_performers`/`get_all_performers`）、`idol_service.get_idols`、
    `group_service.get_groups`、`venue_service.get_venues`、`ticket_type_service.get_ticket_types`、
    `lottery_campaign_service.get_campaigns`、`direct_sale_campaign_service.get_campaigns`、`lottery_entry_service`
    （`get_my_entries`/`get_entries_for_campaign` — 既存の `NotFoundError`/`ForbiddenError` の事前チェックは残し、最後の
    リストの返却だけを簡略化した）、`lottery_preference_service.get_my_preferences`、
    `management_company_service.get_companies`、`position_service`（`get_positions`/`get_idol_positions`/
    `get_all_idol_positions`）、`idol_color_service.get_idol_colors`、`merch_detail_service.get_merch_details`、
    `album_detail_service.get_album_details`、`genre_service`（`get_genres`/`get_album_genres`/`get_all_album_genres`）、
    `category_service.get_categories`、`product_service.list_of_products`、`payment_service`（`fetch_payment_status`/
    `fetch_ticket_payment_status`/`fetch_all_payments`）、`order_service.fetch_single_placed_order`（と
    `get_user_shipping_status`。行そのものではなく、問い合わせた行から `.shippingstatus` を取り出すので、1 行の三項演算に
    書き直した）、`shipping_service`（`fetch_address`/`get_address_by_id`）、`notification_service.get_my_notifications`、
    `ticket_service.get_my_tickets`。

    **意図的に触れなかったもの**: クエリの結果を返す前により大きな Pydantic オブジェクトで包む読み取り
    （`get_events_page`、`get_members_page`、`get_group_detail`、`get_idol_detail`、`get_groups_page`、
    `get_concert_detail_public`、`get_store_page`、`get_product_detail`、`cart_service.see_cart`、
    `product_service.search_product`）。Pydantic モデルのインスタンスは `__bool__`/`__len__` を持たず常に真なので、
    それを組み立てる前の `if not entity: return None` だけが、ルーターが「何もない」と「見つかった」を区別できる
    *唯一の* 手段である — そのチェックをまとめて消すと、すべての空の結果が、404 ではなく、半分しか組み立てられて
    いないページを持つ 200 に黙って変わってしまう。`authenticate_user`/`verify_refresh_token`（クエリと返却の間に本当の
    検証のロジックがあり、冗長な再チェックではない）と、プライベートなヘルパー `idol_service._validate_refs`/
    `ticket_service._existing_live_ticket`/`_unresolved_lottery_entry` についても同じ理由付けである。

    **リストの形の変更についてルーターの呼び出し元を監査していて、本当のバグを 1 つ見つけた**:
    `router/marketplace/payment.py::check_payment_status_all` は `fetch_all_payments` の結果に対して
    `if payment is None:` をチェックしていた — 古い `list[Payment] | None` に対しては正しかったが、新しい
    `list[Payment]` に対しては黙って間違っていた（空のリストは決して `None` ではないので、決済が 0 件のユーザーは
    意図された 404 ではなく `[]` 付きの 200 を受け取っていた）。兄弟のすべてのルーター自身のチェックに合わせて
    `if not payment:` に修正した。他のすべての呼び出し元（ルーターと、`list_of_products`/`get_venues`/`get_idol_colors`/
    `get_companies` を包む `CacheService` 自身のラッパー）は、`is None` のチェックではなくすでに偽のチェックを使って
    いたので、変更は不要だった。

    テストへの影響: 変換したリストを返すメソッドのすべての `test_*_empty` のユニットテストは `result is None` を
    アサートしていた。約 27 件すべてを `result == []` に切り替えた（HTTP の境界での挙動は同じ — `[]` と `None` は
    どちらもルーターの `if not result:` にとって依然として偽である）。クリーンであることを確認した: ユニット 393/393、
    結合 232/232（項目 34 のとおり本物の Postgres/Redis のスタック）。

    古いセンチネルの値をアサートしていたすべてのテスト（`test_lottery_draw_service.py` ×6、
    `test_product_service.py` ×4、`test_user_service.py` ×3）は `pytest.raises(...)` に切り替えた。クリーンであることを
    確認した: ユニット 393/393、結合 232/232（項目 34 のとおり本物の Postgres/Redis のスタック）。

40. ~~**ユニットテストが SendGrid を通じて本物のメールを送っていた**~~ — **修正済み**。重なり合う 2 つのバグ:
    - `app/utils/email_sender.py::send_email` は `settings.DEBUG` を開発用のバナーを出力するためだけに使っていた — その
      後も、ローカルの `SENDGRID_API_KEY` は常にプレースホルダーなので本物の送信は無害に失敗するだけ、という前提で、
      いずれにせよ本物の SendGrid の API を呼んでいた。その前提は、本物のキーがローカルで設定されると（例: メールの
      フローをエンドツーエンドでテストするため）成り立たず、それがまさにこのプロジェクトの実際のローカルの設定
      だった: `DEBUG=true` *かつ* 本物のキー。開発用のバナーを出力した直後に、そのまま進まずに `return` することで
      修正した。
    - `tests/unit/events/test_lottery_draw_service.py` の当選／落選のテストは `celery_app.send_task` をモックしていな
      かった（すでにモックしていた `test_user_service.py`/`test_auth_service.py` とは違い）ので、`draw_lottery` が生み
      出すすべての当選者／落選者が、本物の `LOTTERY_WON`/`LOTTERY_LOST` のメールタスクをキューに入れていた — それが、
      同じ Redis のブローカーを消費する本物のワーカーと上の `send_email` のバグによって、実際に配信されていた。その
      1 ファイルにパッチを当てるのではなく根本から修正した: `tests/unit/conftest.py` の新しい autouse のフィクスチャが
      すべてのユニットテストについて `app.celery_app.celery_app.send_task` をモックするので、このテストであれ将来の
      テストであれ、自分でモックすることを覚えているかどうかにかかわらず、本物の Celery の送信に到達することは
      できない。`tests/conftest.py` の既存の `fake_redis` のパッチと同じ、多層防御の理由付けである。

    `sendgrid.SendGridAPIClient.send` を、呼ばれたら送出するように一時的に細工してユニットテストスイート全体を実行
    することで検証した — 393/393 が成功し、何もそこに到達しないことを確認した。2 つ目の修正（`send_email` の DEBUG
    による早期リターン）を、ここから稼働中の SendGrid のアカウントに対して検証する方法は `docs/` にはない。代わりに
    安全だと判断した。`email_sender.py` を直接試すテストはなく、この変更は、以前は黙って失敗していた（プレース
    ホルダーのキー）か、そもそも実行されるべきでなかった（本物のキーで、それが実際のバグだった）分岐を早期リターン
    させるだけだからである。

41. ~~**トランザクションメールを SendGrid から Resend に移行した**~~ — **修正済み**。`app/utils/email_sender.py` は今、
    `SendGridAPIClient.send(...)` ではなく `resend.Emails.send(...)` を呼ぶ。`send_email(to_email, subject, body)` の
    シグネチャも、`settings.DEBUG` による開発用の早期リターン（項目 40）も同じ。`Settings.SENDGRID_API_KEY` はなくなり、
    `RESEND_API_KEY` に置き換わった。`FROM_EMAIL` は変わらないが、任意のアドレスではなく、Resend で検証済みのドメイン
    （またはサンドボックスの `onboarding@resend.dev`）上のものでなければならなくなった。`requirements.txt`、
    `.env.example`、CI（`.github/workflows/test.yml` の 2 か所の `SENDGRID_API_KEY` のシークレットの参照）、`render.yaml` を
    すべてそれに合わせて更新した。

    `render.yaml` を更新しているときに、この移行とは無関係の既存の隙間を見つけた: `i-dolly-backend-worker` サービスの
    `envVars` には `SENDGRID_API_KEY`/`FROM_EMAIL` がまったく含まれていなかった（Web サービスだけが持っていた）。実際に
    `app.tasks.email.send_email` を実行するプロセスはワーカーで、`Settings` にはそのキーのデフォルトがないにもかかわらず
    — そのため、この設定から最後に（再）デプロイされたときには、ワーカーのコンテナは Render 上で起動に失敗していた
    はずである。この変更の一部として、ワーカーの `envVars` に `RESEND_API_KEY`/`FROM_EMAIL`/`DEBUG` を追加した。次の
    本当の Render のデプロイで、ワーカーが実際に何か別の方法で（例: このエクスポートされたファイルと同期していない、
    ダッシュボードでの手動の設定で）これらを得ていたのかを確認する価値がある。

    検証: `py_compile` + `ruff check --select F401,F811,F821` はクリーン。ユニットテストスイート全体（393/393）は影響を
    受けない。項目 40 の autouse の `celery_app.send_task` のモックにより、どのテストもそもそも `email_sender.py` に到達
    しないからである。実際の配信をスモークテストするための稼働中の Resend のアカウントはここからは使えない — 項目 40 の
    SendGrid の検証と同じ注意点。

    **追加対応**: `i-dolly-app.site`（Cloudflare Registrar）を購入し、`mail.i-dolly-app.site` を Resend の送信ドメインとして
    検証した — DKIM（TXT）、SPF 関連の 2 つの CNAME（Resend の `forge.rmta.net` の基盤を指す `rsend.mail`/`send.mail`）、
    DMARC の TXT（`_dmarc`、`p=none`）を、すべて Cloudflare の DNS で追加し、2 つの CNAME は「DNS only」に設定した
    （Cloudflare のプロキシは HTTP(S) しか話さないので、プロキシされた／オレンジの雲の CNAME だと検証が壊れていた）。
    `.env` の `FROM_EMAIL` を `noreply@mail.i-dolly-app.site` に更新した — 以前の誤った値（`i-dolly-backend.onrender.com`。
    `@` のない素のホスト名で、そもそも有効なメールアドレスではない）も修正した。ドメインが検証されたので、送信は
    もう Resend のアカウント所有者自身の受信箱に限定されたサンドボックスではない — これで、ローカル／手動のテスト
    については上の「テストするための稼働中のアカウントがない」という注意点は解消されるが、CI とデプロイされた
    Render のサービスは、そこでも `RESEND_API_KEY`/`FROM_EMAIL` を更新しない限り、依然としてプレースホルダー／未設定の
    キーしか持たない（`render.yaml` の `sync: false` は、このファイルではなく Render のダッシュボードが本当の値を持つ
    ことを意味する）。

42. ~~**メール本文がプレーンテキストなのに Resend の `html` パラメータで送られていた**~~ — **修正済み**。
    `app/utils/email_sender.py` の `resend.Emails.send(...)` の呼び出しは、ずっと `body` を `html` フィールドとして渡して
    いた（項目 41 の SendGrid → Resend の移行以来）が、`app/utils/email_templates.py` のすべての `EmailTemplate` の本文は
    `\n\n` で区切ったプレーンテキストだった — HTML は素の改行をスペースに潰すので、どのメールも改行のない 1 つの
    続いた段落として表示され、認証／リセットのリンクはリンクではなく、クリックできない素の URL のテキストとして
    表示されていた。7 つのテンプレートすべて（`EMAIL_VERIFICATION`、`ORDER_PLACED`、`TICKET_CONFIRMED`、
    `LOTTERY_WON`、`LOTTERY_LOST`、`LOTTERY_PAYMENT_CONFIRMED`、`RESET_PASSWORD`）を本物の HTML に変換した: 段落ごとに
    `<p>`、同じ段落内の改行に `<br>`、認証／リセットのリンクに `<a href="{link}">`。埋め込まれるフィールドはどれも、
    スキーマの境界で検証される `EmailStr`（`{email}`）か、サーバーが生成した値（ID、価格、HMAC で署名された `{link}` の
    トークン）であり — 任意のユーザーのテキストはないので、プレースホルダー自体の HTML エスケープは不要だった。

    検証: `py_compile` + `ruff check --select F401,F811,F821` はクリーン。ユニットテストスイート全体（393/393）—
    メール本文の内容を調べる唯一のテスト（`test_user_service.py::test_reset_password_process`）は、リンクの部分文字列が
    存在することだけをアサートしており、それは新しい `<a href="...">` のマークアップの中でもそのまま成り立つ。

43. ~~**`orders.shippingstatus` が一度も設定されていなかった**~~ — **前提が誤っていたので訂正。本当のバグはその逆
    （行の重複）だった — 修正済み**。この項目は元々、`ShippingStatus(` を grep した結果に基づいて、`shipping_status` の
    行を挿入するものが何もないと主張していた。その grep は、モデルを `ModelShipStatus` としてインポートし、
    `PaymentService.create_payment` でずっと 1 行挿入していた（すべての購入手続きで、ステータスは決済の結果で設定）
    `payment_service.py` を見落としていた — そして `finalize_paypal_payment` は PayPal のキャプチャ時に *もう 1 行* 挿入
    していた。ここでの「修正」（`OrderService.checkout()` での 3 回目の挿入）によって、すべての注文が 2〜3 行を持つ
    ようになった。`Order.shippingstatus` が `uselist=False` で一意制約がないので、どの行が読み込まれるかは不定だった —
    拒否されたモックの注文は `pending` と `cancelled` の両方を持っていたので、`ship_order` は未払いの注文を発送できて
    しまった（`docs/bugs_JP.md` #1）。

    本当の修正: `create_payment` をその行の唯一の作成者にし、`checkout()` の余分な挿入を削除し、
    `finalize_paypal_payment` は挿入する代わりに既存の行（ステータス + `updated_at`）を更新するようにした。保険として
    マイグレーション `a9d3f5b7c1e2` が `uq_shipping_status_order_id` を追加する（重複除去のステップはない — 行を重複させる
    コードが稼働している間に作成された注文はなかった）。リグレッションのユニットテスト:
    `test_order_finalize_updates_existing_shipping_status_not_insert`。実際に検証した（2026-09-25）: 結合テストスイートの
    空の状態からの `alembic upgrade head` が `a9d3f5b7c1e2` に到達し、`uq_shipping_status_order_id` が存在し、235 件の
    結合テストすべてが成功した。

    注文の詳細ページが、発送されたことだけでなく *いつ* 発送されたかも表示できるよう、
    `ShippingStatusResponse.updated_at` も追加した（以前は `status` だけ）— これが 2 つ目の小さな問題を明らかにした:
    `shipping_status.updated_at` の `server_onupdate=func.now()` は SQLAlchemy に意図を伝えるだけで、実際の Postgres の
    トリガーの裏付けがないので、ステータスの変更で実際に更新されることは決してなかった。`OrderService.
    update_shipping_status()`（既存の管理者による自由な上書き）と新しい `ship_order()` のどちらも、それに頼らずに今は
    明示的に `updated_at` を設定する。

    検証: `py_compile` はクリーン。ユニットテストスイート全体（404/404）。`ship_order` の制御フロー（事務所をまたぐ
    マネージャーは拒否、同じ事務所のマネージャーは成功 + 通知、すでに発送済みの注文は拒否）は、このセッションでは
    いつもの使い捨ての Postgres での確認に Docker が使えなかったので、モックのセッションで試した — Docker が戻ったら、
    スキーマ／モックの層だけでなくエンドツーエンドで確認するために、購入手続き → single_placed_order の往復全体を本物の
    稼働中の DB で実行する価値がある。

44. ~~**トランザクションメールが価格をドルで表示し、チケットのメールは税抜きの価格を表示していた**~~ — **修正済み**。
    `ORDER_PLACED`、`TICKET_CONFIRMED`、`LOTTERY_PAYMENT_CONFIRMED` は金額を `${x:.2f}` と整形していたが、すべての価格は
    円の整数で、PayPal の注文は `JPY` で作成される。今は `¥{x:,.0f} (tax included)` と表示する。2 つのチケットのメールは
    `ticket_type.price`（税抜きで保存）を渡していたが、ファンに請求されるのは `with_tax(price)` である。今はチェック済みの
    `total_amount` を渡すので、メールは請求額と一致する。`ORDER_PLACED` はすでに税込みの `order.total_price` を使って
    いた。これとは別に、その素の `Status: {status}` の行（生の `OrderStatus` で、発送ステータスと読み間違えやすい）は、
    今は `Payment: Paid` / `Payment: Awaiting payment confirmation`（PayPal、まだキャプチャされていない）になっている。
    まだ未解決: 注文でもチケットでも、`finalize_paypal_payment` が PayPal の決済をキャプチャしたときに追加のメールは
    送られない。

    検証: 3 つのテンプレートすべてを int/float/`Decimal` の金額で表示した。ユニットテストスイート 444/444。本物の
    メールは送っていない。
45. **レート制限の調整**。`GET /products/store-page` のベンチマークで、その `5, 60` の予算（IP ごと）が、攻撃者だけでなく
    普通の閲覧のパターンでもほとんどすぐに使い切られることがわかったのがきっかけ。`app/router` にわたるすべての
    `rate_limit(limit, window, key_func)` の呼び出しを監査し、それぞれが実際に何を防いでいるかでまとめた: お金／在庫の
    変更（購入手続き、カート、抽選の応募 — `3/60`）と認証の悪用の対象（登録、ログイン、パスワード忘れ — `3-10/60`）は
    すでに正しく厳しかったのでそのままにした。いくつかの自己スコープの、またはキャッシュされた公開の読み取りが、
    悪用の理由付けなしに、単にコピペされた数値として同じ厳しい予算を共有していた。引き上げたもの:
    `GET /products/all`/`GET /products/store-page` `5→30`（キャッシュが裏にあり TTL 5 分で、DB はすでに守られている —
    この予算は負荷ではなくスクレイピングを防いでいたもので、1 分に 5 回は、1 つの共有 IP での通常の SPA の閲覧の
    トラフィックを下回る）。`GET /profile/me` `10→60`（SPA のすべての画面遷移／起動で発火する）。
    `GET /payment/status*`（all、order、ticket）`5→20`（PayPal の非同期のキャプチャのフロー（§7）の間にポーリング
    される — 購入手続きの途中で 429 になるのは、これが最も痛い場所である）。`GET /order/single_placed_order/{id}`
    `3→15`（単純な読み取りなのに、同じファイルでその上にある `checkout_order` の実際の変更と同じ予算になっていた —
    意図的というよりコピペに見えた）。`GET /notifications/unread-count` `30→60`（ポーリングされることが明示的に文書化
    されており、`notification.py` 自身のコメントがポーリングの頻度を「十分上回る」と言っている — 余裕を広げた）。
    `GET /shipping_addresses/fetch` `5→20`（購入手続きの住所の選択のステップで叩かれる）。

    **調整の問題ではない別のバグ**: `GET /shipping_addresses/fetch_byid/{address_id}` は `ip_key` をキーにしており、
    `user_key` を使っていない唯一の配送のエンドポイントだった — 同じ IP の背後にいる全員が、任意のユーザーの ID に
    よる住所の取得について 1 つのバケットを共有し、ネットワークを切り替えたユーザーは自分のものをリセットできた。
    このリソースの兄弟のすべてのエンドポイントに合わせて `user_key` に修正した。間違っていたのはキーだけで数値では
    なかったので、上限は `5/60` のままにした。**これでルートが壊れた**: 兄弟と違い、これには `get_current_user` の依存性が
    ないので、`user_key` はユーザーを見つけられず、すべてのリクエストが 500 になる — `docs/bugs_JP.md` #28 として
    未解決。

    **ベンチマーク中に見つけ、ここで修正した隙間**: `GET /products/{id}/detail`、`GET /groups/{id}/detail`、
    `GET /idols/{id}/detail` には、同じパターン（項目 31/33 の ID ごとの詳細のキャッシュ）のキャッシュが裏にある兄弟の
    読み取り（`/products/all`、`/products/store-page`、`/groups/all`、`/idols/all`、すべて `10-30/60, ip_key`）と違い、
    `rate_limit` の依存性がまったくなかった。3 つすべてに `rate_limit(30, 60, ip_key)` を追加し、
    `/products/all`/`/products/store-page` ですでに使っている予算に合わせた — ID ごとの詳細ページは少なくとも一覧ページと
    同じくらい閲覧されるので、ここでより厳しい数値にする理由はない。

    **`GET /concerts/{id}/detail`** にも同じリミッターの欠如があったが、他の 3 つが得た一律の `ip_key` をそのまま使う
    ことはできなかった: これは認証が任意（`get_current_user_optional`）で、トークンが実際に提示されたときにだけ
    `request.state.user` を設定する（`app/deps/auth.py`）— 素の `user_key` では、ゲストのすべてのリクエストで
    `AttributeError` を送出してしまう。`app/cache/rate_limit.py::user_or_ip_key`（`request.state.user` が設定されて
    いれば `user.id` をキーにし、そうでなければ `ip_key` のバケットにフォールバックする）を追加し、
    `rate_limit(30, 60, user_or_ip_key)` を組み込んだ。リミッターが `request.state.user` を設定される前ではなく、実際に
    設定された後に読むよう、シグネチャの中で `current_user` の `Depends(get_current_user_optional)` の後に置いた。

    マネージャー／管理者の CRUD（キャンペーン／アルバム／券種／ジャンル／グッズで一律 `20/60`）と、管理者に関わる
    機微な操作（`make-admin`/`create-manager`、`3/60`）は見直したうえでそのままにした — 認証済みで特権的であり、
    通常の利用で摩擦になるところではない。
46. **`GET /products/store-page` のベンチマークで、同時実行時のレイテンシーについての疑問が浮上した。まだ解決して
    いない。** 新しい `30/60` の制限に対するローカルでの 2 回の実行: 同時実行数 1（15 秒）では p50/p90/p99/max が
    76/88/111/680ms、同時実行数 3（20 秒）では 133/220/1735/1853ms — テールは同時実行数とともに急激に伸びるのに、
    スループットはほとんど伸びない（約 9.7 → 約 11.6 req/s で、3 倍にはほど遠い）。`app/router` にわたる 161 個
    （現在は 163 個）のルートハンドラーのどれもが `async def` ではなく素の `def` であることを `grep` で確認した（ツリーの
    中で唯一の `async def` である `payment.py::_raw_body` は、ルートハンドラーではなく、Webhook の生のボディを読むための
    非同期の依存性である）— `architecture_JP.md` §2 と正確に一致しており、そこにドキュメントのずれはない。

    最初の仮説（スレッドプール／DB のコネクションプールの競合）は成り立たない: `app/db/session.py` は、約 40 スレッドの
    FastAPI のスレッドプールに対して、少数の接続で多くの同時リクエストをさばけるよう、プールを 10 接続
    （`pool_size=5, max_overflow=5`）にしている — 3 つの同時リクエストはどちらの上限にもほど遠く、§2 で `async def` を
    やめた目的そのものが、リクエストを列に並ばせるのではなく本当に並行して実行させることだった。より裏付けがあるが
    まだ確認されていない仮説: CPython の GIL — ブロッキングな Redis/Postgres の I/O は待っている間それを解放するが、
    その周りの CPU を使う処理（Pydantic の検証、msgpack のパック／アンパック、JSON のエンコード）は解放しないので、
    並行するスレッドには、逐次的な単一の呼び出し元では決して起きない GIL の受け渡しの遅延が見えうる。既存のコールド
    キャッシュのミスの仮説（キャッシュヒットのレスポンスの中に 1 回の本当の Postgres の往復がある）は別物で、これも
    まだ確認されていない。どちらも切り分けられていない: `benchmark/bench.py` の `Results` は現在、`200`/`429` の
    レイテンシーを 1 組のパーセンタイルに混ぜており、どのリクエストが実際に遅かったのかが見えない。次のステップで、
    まだやっていないもの: より確かな結論を出す前に、レイテンシーの追跡をステータスコードで分ける（または CSV の出力に
    リクエストごとのタイムスタンプを加える）— これが確定した知見として誤って引用されないよう明記しておく。

    **更新 — ステータスごとの分割を作って実行した**（`bench.py` は今、ステータスコードごとのパーセンタイルを報告し、
    `timestamp,status,latency_ms` の行を書き出す）。知見、Windows 上のローカルの Docker Compose:
    - **下限**: `429`（Redis の `INCR`+`TTL` を 1 回、DB なし）は同時実行数 1 で p50 約 88ms かかる。Redis は Compose の
      ネットワーク上にあるので、これはキャッシュのコストではなく環境のオーバーヘッド（Docker Desktop のポート
      フォワーディング、単一の `uvicorn --reload` のプロセス）である。すべてのリクエストに当てはまり、Render には
      持ち越されない。
    - **温まったキャッシュヒットのコスト**: 同時実行数 1 で `200` の p50 102.6ms に対して `429` の p50 87.6ms なので、
      Redis の `GET` + msgpack のアンパック + `StorePageRead` の検証 + レスポンスのエンコードで約 15ms 加わる。
    - **同時実行数 3 では**、`200` は `429` よりはるかに劣化する（p50 で ×3.2 対 ×1.4）。方向は GIL の仮説に合う（`200`
      の経路のほうが CPU の処理が多い）が、約 15ms の追加の処理だけでは、約 230ms の追加のレイテンシーは説明できない。
    - **分割によって露わになった交絡**: IP ごとに `30/60` の予算だと、すべての `200` は実行の最初の数秒に入り、すべての
      `429` はその後に入るので、この比較はウォームアップと定常状態の比較でもある。同時実行数 3 では、30 件の `200` の
      うちちょうど 3 件が 688ms の p90 を上回っており、これは **キャッシュスタンピード** に合う:
      `CacheService.get_cached_store_page` には再構築のロックがないので、N 件の同時のミスがすべて
      `ProductService.get_store_page` を実行し、すべてが同じキーを `setex` する。N=3 なら無害だが、実際のトラフィック
      では `TTL_SECONDS`（5 分）の期限切れのたびに繰り返される。コールドな実行（先に `products:store_page` を削除し、
      同時実行数 3）で **確認した**: 最も遅い 3 件の `200` はリクエスト #1〜3 で、互いに 53ms 以内に開始し、それぞれ
      約 1.0〜1.1 秒かかった。3 つとも、どれかが終わる前に開始していたので、3 つとも必然的にキャッシュをミスして
      再構築した。
    - **スタンピードが説明するのはテールだけで、中央値ではない。** キャッシュが温まった後（リクエスト #4〜30）も、
      `200` は同時実行数 1 での約 100ms に対して、同時実行数 3 では約 300〜500ms かかった。同時実行数 3 倍でおよそ
      3 倍である。スループットが同時実行数とともにほとんど伸びないこととあわせると、どこかでリクエストがほぼ 1 件
      ずつ処理されているように見える。それがどこかはまだ未解決: ローカルの環境（Windows 上の Docker Desktop の
      ネットワーク、`--reload`）と GIL の下での CPU の処理のどちらも候補である。Docker の外で `--reload` なしでアプリを
      実行すれば、それらを切り分けられる。
    - **説明できていないこと**: 実行がカバーする時間が `--duration` より短い。コールドな同時実行数 3 の実行の
      リクエストは、20 秒の期間のうち 12.7 秒にわたっており、その範囲の中に計測されていない隙間はない（各ワーカーの
      レイテンシーの合計 ≈ 12.65 秒）。そのため、欠けている約 7 秒は最初のリクエストの前か、最後のリクエストの後に
      ある。以前の同時実行数 1 の実行でも同じことが見られた（15 秒で 34 リクエスト、計測されたのは約 3.5 秒）。

47. ~~**ログインしている任意のユーザーが、任意の配送先住所を更新・削除できた**~~ — **修正済み**。
    `ShippingService.update_address`/`delete_address` は `ShippingAddress.user_id==user_id` ではなく
    `user_id==user_id` — Python の引数を自分自身と比較するもので、常に `True` — でフィルタしていたので、本当のフィルタは
    住所の ID だけだった。実際の HTTP で確認した: 2 人目のファンが 1 人目のファンの住所に対して行った `PUT` と `DELETE`
    は、どちらも `200` を返した。モックの `Session` を使ったユニットテストではこれを捕まえられなかった: `MagicMock` の
    `.filter()` はどんな条件でも受け付ける。これとは別に、`GET /shipping_addresses/fetch_byid/{address_id}` には認証の
    依存性がまったくなく、すべての呼び出し元に `500` を返していた（その `user_key` のレートリミッターは、
    `get_current_user` だけが設定する `request.state.user` を読む）。そのクエリも所有者でフィルタしていなかったので、
    500 だけを直していたら、ID によってすべての住所が露出するところだった。今は認証を必須とし、所有者でフィルタする —
    他人の ID は `404`。`docs/api-spec_JP.md` を更新した（🔓 → 🔒）。リグレッションテスト:
    `tests/integration/marketplace/test_shipping_addresses.py` — 10 件のテストのうち 5 件が古いコードに対して失敗する。

48. ~~**マネージャー／管理者の設定ページの読み取りに、認証もサーバー側の事務所スコープもなかった**~~ — **修正済み**
    （`docs/bugs_JP.md` #29）。`GET /products/manager-products-page`、`/products/manager-product-form-page`、
    `/idols/manager-idols-page`、`/idols/manager-idol-form-page`、`/groups/manager-groups-page`、
    `/concerts/manager-events-page` は匿名で呼び出せ（HTTP で確認: トークンなしの呼び出し元に、無効化されたアイドルと
    一覧に載っていない商品が返ってきた）、2 つの商品ページはクエリ文字列から任意の `company_id` を受け取っていた。
    6 つすべてが今、`GET /order/manager-orders-page` に合わせて、`require_manager_or_admin` と
    `rate_limit(30, 60, user_key)`（マネージャー／管理者のティア、`architecture_JP.md` §3）を必須にしている。
    マネージャーは自分の事務所の行だけを受け取る:
    - 商品ページは `company_id` をマネージャーの事務所に固定する（管理者は引き続き指定でき、省略すればすべての商品を
      得る）— これらのキャッシュはすでに事務所ごとのキーだった。
    - アイドル、グループ、イベントのページは全事務所の Redis のエントリを 1 つのまま保ち、ルーターが各サービスの純粋な
      `scope_manager_*` ヘルパーを通じてリクエストごとにそれをフィルタするので、キャッシュのキーと書き込み側の
      無効化は変わらない。商品フォームのページのアイドル／グループの選択肢も同じ方法でフィルタされる。
    会場、メンバーカラー、カテゴリは事務所間で共有されており、フィルタされないまま。フロントエンドへの影響（すべての
    呼び出しでトークンを送らなければならない。クライアント側の事務所のフィルタリングは削除できる）:
    `docs/frontend-tasks/manager-pages-and-address-auth_JP.md`。テスト:
    `test_permissions.py::test_manager_settings_page_role_gate`（7 つすべてのマネージャーページについて 401/403/200）、
    加えて `test_idol_group_management.py`、`test_product_management.py`、`test_ticket_and_concert_endpoints.py` の
    マネージャーと管理者のスコープのテスト。

49. ~~**偽の `X-Forwarded-For` で IP のレート制限を回避できた**~~（`bugs_JP.md` #7）—
    **修正済み。** `ProxyHeadersMiddleware(trusted_hosts="*")` は、
    クライアントが書くヘッダーの一番左のエントリから `request.client.host` を設定していたので、それを変え続ければ
    リクエストごとに新しいバケットが得られた。現在は:
    - `main.py` はこのミドルウェアを組み込まない。訪問者のアドレスを決めるのは `rate_limit.client_ip()` だけ:
      `X-Forwarded-For` の右から `TRUSTED_PROXY_HOPS` 番目のエントリ（信頼できる各プロキシが 1 つずつ追記する）を
      使い、設定が `0` の場合、ヘッダーが短すぎる場合、エントリが IP でない場合は接続元のアドレスにフォールバック
      する。
    - `POST /account/login` はさらに、メールアドレスごとに 15 分あたり 5 回の失敗まで、
      `POST /profile/forgot-password` はメールアドレスごとに 1 時間あたり 3 回までで、それを超えると 429 を返す。
      未登録のアドレスも数えるので、429 からアカウントの有無は分からない。
    - テスト: `tests/unit/test_rate_limit.py`（`client_ip` の各ケース、メールアドレスごとの 2 つの制限）と
      `tests/unit/identity/test_auth_rate_limits.py`。後者はデータベースをモックにして実際のルーターを HTTP 経由で
      動かす — 偽のエントリを変え続けながら本物の IP は 1 つのままログインを 11 回 → 11 回目が 429。`client_ip` と
      偽装のテストは、コードが一番左のエントリを読むと失敗する。
    - 確認したのはユニットテスト（594 件成功）と ruff だけ。この変更について結合テストはローカルで実行しておらず
      （Postgres が使えなかった）、CI に委ねている。
    - **デプロイして確認済み（2026-11-14）:** Render 上で計測したホップ数は 3（訪問者、Cloudflare、Render の
      プロキシ。独自ドメイン経由でも `onrender.com` のアドレス経由でも同じ）なので、そこでは
      `TRUSTED_PROXY_HOPS=3`。本番に対して、毎回違う偽の `X-Forwarded-For` とメールアドレスを付け、パスワードを
      間違えたログインを 12 回送ると、401 が 10 回、その後 429 が返った。プロキシの構成が変わったら計測し直す
      （`deployment_JP.md` §7）。
    - **既知の制限:** メールアドレスを知っている人は誰でも、そのログインを最大 15 分間ロックできる。IPv6 の
      クライアントは自分のプレフィックス内でアドレスを変え続けられる。ミドルウェアがなくなったので、Render の背後
      では `request.url.scheme` が `http` になる（現時点でこれを読むコードはない）。

50. ~~**未払いの注文を発送済みにできた**~~（`bugs_JP.md` #26）— **修正済み**。あわせて、ファン用のキャンセルの
    ルート（`bugs_JP.md` #14）の**登録を外した**。
    - PayPal での購入は、決済がキャプチャされる前に注文の `shipping_status` 行を `pending` で作成し、`ship_order` は
      その行しか確認していなかった。放置された注文やまだキャプチャされていない注文を、支払いなしで発送済みにし、
      購入者に通知できてしまった。現在は `OrderService._require_paid` が、ステータスが `confirmed` でない注文を
      すべて `400 order_not_paid` で拒否する。これは `ship_order`（事務所スコープの確認の後）と、管理者用の
      `update_shipping_status`（変更先が `cancelled` の場合を除く）で実行されるので、管理者は未払いの注文を
      引き続き閉じられる。
    - `PATCH /order/cancel/{order_id}` をルーターから削除した。ファンが支払い済みの自分の注文を、返金も在庫の
      戻しもなくキャンセルでき、レート制限もなく、フロントエンドから呼ばれることもなかった。
      `OrderService.cancel_placed_order` は、キャンセル機能をきちんと作るときのために、変更せず、到達できない
      状態で残してある。
    - テスト: 新しい `tests/unit/marketplace/test_order_service.py`（pending／cancelled／confirmed の注文に対する
      両方の発送経路と、キャンセルのルートが登録されていないこと。ガードのテストはチェックを外すと失敗する）。
      `tests/integration/marketplace/test_order_fulfillment.py` では、シードされる注文がデフォルトで `confirmed` に
      なり、両方のルートについて未払いの注文のケースを追加した。キャンセルのルートのテストは、ルートがなくなった
      ことを確認する 1 件に置き換えた。
    - 確認したのはユニットテスト（604 件成功）と ruff。この変更について結合テストはローカルで実行しておらず
      （Postgres が使えなかった）、CI に委ねている。
    - **フロントエンド側の残作業:** マネージャーの注文ページは、発送ステータスが `pending`/`processing` の注文なら
      どれにでも「発送」を表示する。`status == "confirmed"` も条件にすべき。それまでは、未払いの注文でボタンを
      押すと `order_not_paid` のエラーが返る。引き継ぎ資料（項目 49 のメールアドレスごとの 429 のコード 2 つも
      含む）: `docs/frontend-tasks/auth-limits-and-unpaid-orders_JP.md`。

51. ~~**商品を削除すると、過去の注文からその明細が削除された**~~（`bugs_JP.md` #2）— グループやアイドル（項目 17）と
    同じパターンの論理削除で**修正済み**。
    - **スキーマ**（関心事ごとにマイグレーション 1 つ）: `a1c5e7f9b3d2` が `products.is_active`（NOT NULL、デフォルト
      true）を追加する。`b3d7f1a5c9e4` が `orders_items.product_id` を `ON DELETE CASCADE` から `RESTRICT` に変える。
      `c5e9a3b7d1f6` が `products.category_id` に同じ変更をする。この 2 つの `RESTRICT` が保険になる: コードが何を
      しようと、注文されたことのある商品や、商品を持つカテゴリの削除は、データベースが拒否する。
    - **削除**（`DELETE /products/delete/{id}`）は `is_active = false` を設定し、その商品をすべてのカートから取り除く。
      **再有効化**は新しい `PATCH /products/activate/{id}` で、事務所スコープは同じ。
    - **読み取り:** ファン向けの読み取りは有効な商品だけに絞る — `/products/all`、`store-page`、`search`、`filter`、
      `pagination`、商品自身の詳細ページ（無効化されると 404）、他の詳細ページのおすすめ、グループ詳細ページの
      商品一覧。マネージャー向けの 2 つのページは、再有効化できるように、各行に新しい `is_active` フィールドを付けて
      無効化された商品も引き続き一覧に出す。編集、画像のアップロード、売上ページは無効化された商品でも動く。
    - **購入:** `add_to_cart` は無効化された商品に 404 を返す。購入手続きは、カートにまだ無効化された商品があると
      `ProductUnavailableError`（`400 product_unavailable`）を送出する。これが起きるのは、カートを読んでから商品を
      ロックするまでの間だけ。
    - **カテゴリ:** `delete_category` は、有効かどうかにかかわらずカテゴリに商品がある間は `400 category_in_use` で
      拒否する。以前は、カスケードによって商品とその注文の明細が削除されていた。
    - **テスト:** 削除／再有効化、カートのガード、カテゴリのガードのユニットテスト。`test_product_management.py` の
      結合テスト: 削除しても注文の明細と売上が残る。商品はファン向けのすべての読み取りから消え、マネージャーの
      ページには残る。カートが空になる。購入手続きは無効化された商品を拒否する。再有効化とそのスコープ。注文
      された商品、および商品を持つカテゴリに対する生の SQL の `DELETE` は外部キーエラーになる。
      `test_orders_concurrency.py` の後片付けは、カテゴリを削除してカスケードに頼っていたので、先にそのカテゴリの
      商品を削除するようにした。
    - **確認:** ローカルの Postgres と Redis に対して、ユニットテスト 611 件と結合テスト 402 件が成功、ruff も問題なし。
    - **既知の制限:** 商品が無効化された時点でまだ pending の PayPal 注文は、キャプチャできてしまう
      （`bugs_JP.md` #33）。一度も注文されていない商品であっても、物理削除する手段はない。グループ詳細ページは最大
      5 分間キャッシュされ、商品の削除／再有効化のときにだけ無効化される（商品の他の編集については従来どおり）。
    - **フロントエンド側の残作業:** `docs/frontend-tasks/product-soft-delete_JP.md`。

52. ~~**ユーザー単位のレート制限が、ルートの依存性の順序に依存していた**~~（`bugs_JP.md` #22）— **修正済み**。
    - `user_key` と `user_or_ip_key` は `request.state.user` を読むが、これを設定するのは `get_current_user` /
      `get_current_user_optional` だけ。`rate_limit(..., user_key)` を認証の依存性より前に書いたルートは、毎回の
      呼び出しが 500 になり（#28 の原因）、`user_or_ip_key` のリミッターを先に書いたルートは、ログイン済みの
      ユーザーをゲストの IP のバケットで数えていた。
    - `rate_limit()` は、適切な認証の依存性にリミッター自体が依存するようにして返すようになった。FastAPI は依存性を
      リクエストごとに 1 回だけ解決するので、同じ依存性を宣言しているルートで認証が 2 回走ることはない。認証の
      依存性を持たないルートに `user_key` のリミッターを付けると、トークンなしで 500 ではなく 401 を返す。変更した
      ルートはない: これらのキー関数を使う 54 個のルートは、すべてすでに認証を先に書いていた。
    - テスト: `tests/unit/test_rate_limit_auth_order.py` は、実際の認証の依存性を使って、リミッターを先に書いた
      ルート（と、認証の依存性をまったく持たないルート 1 つ）を作る。6 件すべてが、以前の `rate_limit()` に対しては
      失敗する。
    - 確認: ローカルの Postgres と Redis に対して、ユニットテスト 617 件と結合テスト 402 件が成功、ruff も問題なし。

53. ~~**ログがない: `print()` だけで、送信に失敗したメールは痕跡を残さなかった**~~（`bugs_JP.md` のコードスメル）—
    **修正済み**。
    - 新しい `app/config/log_config.py::configure_logging()` を `main.py` と `app/celery_app.py` から呼ぶ: `app` の
      ロガーの枝を新しい設定 `LOG_LEVEL`（デフォルト `INFO`）にし、ルートロガーにハンドラーがなければ標準出力の
      ハンドラー（`時刻 レベル ロガー名: メッセージ`）を追加する。Celery のワーカーでは Celery 自身のルートハンドラーが
      引き継ぐので、レコードは Celery の形式で 1 回だけ出る。ライブラリのロガーは `WARNING` のまま。
    - `app/` の 10 個の `print()` はすべてなくなった: 開発モードのメールと FAQ の質問は INFO でログに出す。送信に失敗
      したメールは `logger.exception`（トレースバック付き）で出す。失敗した、または途中で切れた FAQ の回答は警告。
      レートリミッターでの Redis エラーは、トレースバックなしの 1 行の警告。
    - テスト: `tests/unit/test_log_config.py`（設定からのレベル、標準出力のハンドラーが 1 つ、既存のルートハンドラーは
      残す、ライブラリは WARNING のまま）。メール送信、FAQ、レートリミッターのテストは、出力された文字列ではなく
      ログレコードを確認するようにした。
    - 確認: ローカルの Postgres と Redis に対して、ユニットテスト 623 件と結合テスト 402 件が成功、ruff も問題なし。
      コンテナ内では、API の下でアプリのレコードが新しい形式で出力され、DEBUG とライブラリの INFO のレコードは
      隠れたまま。Celery のロギングを設定した状態では、レコードが Celery の形式で 1 回だけ出た。ワーカーは問題なく
      再起動した。Resend での送信を避けるため、実際のメールのタスクは実行していない。
    - **残っている課題:** 送信に失敗したメールはログに出るが、リトライはされない。リトライするには `send_email` が
      例外を送出し、Celery のタスクがリトライする必要があり、送信が中途半端に成功した場合にメールが重複する恐れが
      ある。項目 56 でメールのキューへの投入もベストエフォートになった。どちらの段階もリトライはしない。

54. ~~**パスワードを変更しても古いセッションが残った。リセットのリンクは期限切れまで再利用できた**~~
    （`bugs_JP.md` #18、#19）— **修正済み**。マイグレーションは不要。
    - **#18:** `change_password_process` は、新しいパスワードと同じコミットで、すべてのリフレッシュトークンを失効
      させる。その後 `PUT /profile/change-password` は `AuthService.create_tokens` を呼び、`POST /account/refresh` と
      同じ形で応答する（本文に `access_token`、新しい `refresh_token` の Cookie）。盗まれたリフレッシュトークンは無効に
      なり、フロントエンドがリクエストを credentials 付きで送って新しいアクセストークンを使えば、呼び出し元はログイン
      したままになる（フロントエンドのタスクは `docs/frontend-tasks/password-session-and-reset-links_JP.md`）。それまでは
      安全な側に倒れる: アクセストークンの期限が切れた時点でユーザーはログアウトされる。
    - **#19:** リセットトークンは `pwd` を持つ。これは発行時のパスワードハッシュの SHA-256 を切り詰めたもの
      （`jwt_manager.create_password_reset_token(user_id, hashed_password)`）。`verify_rtoken` はこれを現在のハッシュと
      比較し（`hmac.compare_digest`）、一致しなければ `401 invalid_token` として拒否する。リンクからパスワードを設定
      するとハッシュが変わるので、リンクは 1 回だけ使える。`change-password` での変更でも、未使用のリンクは無効に
      なる。bcrypt のハッシュそのものはトークンに入らない。このデプロイより前にメールで送られたリンクには `pwd` が
      ないので拒否される。いずれにせよ `EMAIL_TOKEN_EXPIRE_MINUTES` 以内に期限切れになっていたもの。
    - テスト: 新しい `tests/unit/identity/test_jwt_manager.py`（往復、ハッシュがトークンに入らないこと、`pwd` のない古い
      トークンの拒否、トークンの種類を取り違えられないこと、期限切れ）。`test_user_service.py` を更新（変更時の失効、
      フィンガープリントの不一致の拒否）。`test_profile.py` の結合テスト: 変更後は古いリフレッシュトークンが拒否され、
      新しいものは使える。現在のパスワードが間違っていればセッションはそのまま。リセットのリンクは 1 回だけ使える。
      別の方法でパスワードが変わるとリンクは無効になる。動作を確認する 3 件のテストは、以前のコードに対しては失敗する。
    - 確認: ローカルの Postgres と Redis に対して、ユニットテスト 629 件と結合テスト 406 件が成功、ruff も問題なし。
55. ~~**放置された PayPal の購入手続きが、ファンを公演から締め出し、pending の注文として積み上がった**~~
    （`bugs_JP.md` #12、#27）— **定期実行のジョブなしで修正済み**。
    - pending の PayPal の購入手続きは席も在庫も確保しない（どちらもキャプチャ時にだけ変わる）ので、古いものが
      困らせるのは、それを残したファン本人だけで、そのファンが戻ってきたときだけ。次の 2 つの時点で片付ける:
      - **次の購入手続き:** `checkout_ticket` は、同じ公演についての、本人の pending の一般販売の PayPal の購入手続きを
        キャンセルし（`TicketService._release_stale_paypal_ticket`）、`OrderService.checkout` は本人の pending の
        PayPal の注文をキャンセルする（`_release_stale_paypal_orders`）。どちらも購入手続きの単一のトランザクション内。
      - **PayPal の「キャンセル」:** 新しい `POST /payment/paypal/cancel/{pg_order_id}`
        （`PaymentService.cancel_paypal_payment`）。本人のみで、それ以外はキャプチャと同じく 404。
      - どちらも `PaymentService.cancel_pending_paypal_payment` を通る: 決済を `cancelled` にし、一般販売の
        チケットを `cancelled` にするか、注文とその発送ステータスを `cancelled` にする。
    - **ロック:** まず決済をロックし（`with_for_update(of=Payment)`）、次にチケットか注文をロックする。
      `finalize_paypal_payment` と同じ順序なので、同じ決済のキャンセルとキャプチャはデッドロックせずに直列化される。
      pending のステータスはロックするクエリに含まれているので、キャンセルが待っている間にキャプチャされた決済は
      結果から外れ、上書きされることはない。同じ理由で、チケットの解放は `checkout_ticket` が券種をロックする前に
      実行される。キャンセルされた決済は、後からキャプチャできない: キャプチャは pending のものしか受け付けない。
    - **抽選の当選**は、一般販売の購入手続きでは決して解放されない。PayPal でキャンセルすると決済はキャンセルされる
      が、チケットは `pending_payment` のままなので、当選は期限まで席を保つ。
    - テスト: `tests/integration/marketplace/test_abandoned_paypal.py`。PayPal をモックにして実際の HTTP と Postgres
      で動かす 17 件 — チケットと注文の、次の購入手続きでの解放、解放された決済のキャプチャ拒否、チケット・注文・
      抽選の当選に対するキャンセルのエンドポイント、変えてはいけないもの（支払い済みのチケット、他のファン、抽選の
      当選、確定済みの注文、キャプチャ済みの決済）のガード。
    - 確認: ローカルの Postgres と Redis に対して、ユニットテスト 626 件と結合テスト 419 件が成功、ruff も問題なし。
    - **残っている課題:** 二度と戻らないファンが残した行は `pending` のまま残る（何もブロックしない）。pending の
      注文は引き続き転売防止の上限に数えられる（#13）。席を確保する未払いの抽選の当選には、引き続き定期的な掃除処理が
      必要（§8）。フロントエンドのタスク: `docs/frontend-tasks/paypal-cancel-page_JP.md`。

56. ~~**Redis の障害で、キャッシュされたページとコミット済みの書き込みが 500 になった**~~（`bugs_JP.md` #11）—
    **修正済み**。
    - **タイムアウト**（`app/cache/redis_client.py`）: 接続とソケットのタイムアウトを `REDIS_SOCKET_TIMEOUT`（1 秒）にし、
      redis-py 7 のデフォルトの再試行（指数バックオフ付きで 3 回）を、即時の 1 回に制限した。コンテナ内で到達できない
      ホストに対して計測すると、1 回の呼び出しが以前は約 11 秒、現在は約 2 秒。正常な呼び出しは約 1 ms のまま。
      Celery のブローカーの接続は独自の設定のまま: ワーカーは設計上 Redis で待機する。
    - **読み取り**（`app/cache/guards.py`）: 18 個の `get_cached_*` メソッドはすべて `cache_get` / `cache_set` を通して
      読み書きする。Redis のエラーはキャッシュミスとして Postgres から応答し、失敗した書き込みはスキップする。どちらも
      キーを含む警告を 1 行ログに出す。
    - **キャッシュのクリア:** 16 個の `delete_cached_*` メソッドすべてに `@best_effort` を付けた（`functools.wraps` に
      より名前とシグネチャが保たれる）: Redis のエラーはメソッド名とともにログに出し、呼び出しは `None` を返す。それ
      以外の例外はそのまま送出する。これらはコミットの後に実行されるので、レスポンスはコミットされた書き込みを報告
      する。スキップされたクリアにより、ページが最大 `TTL_SECONDS`（5 分）古くなりうる。Redis が空の状態で再起動した
      場合は古くならない。
    - **メール:** 6 つのトランザクションメールは `app/utils/email_dispatch.py::dispatch_email` を通り、ブローカーが受け
      取れないメールはログ（宛先と件名）に出して捨てる。
    - **抽選:** `PUT /concerts/lottery-draw/{id}` は、タスクをキューに入れられないときに 503 を返し、キューに入れた
      後にだけ、事務所のマネージャーに抽選の開始を通知する。
    - テスト: `tests/unit/test_redis_client.py`（タイムアウト、再試行 1 回）。`tests/unit/test_redis_outage.py`（3 つの
      ガード、Redis が落ちている状態でのすべてのキャッシュのクリア、Postgres にフォールバックする 2 つのキャッシュの
      読み取り、`dispatch_email`）。`tests/integration/test_redis_outage.py`（Redis とブローカーが落ちている状態での実際の
      HTTP: ストアページ、公演の詳細、注文とチケットの購入手続き、マネージャーの編集、抽選。それぞれに正常時のガード
      付き）。モジュールごとに `celery_app.send_task` をモックしていた既存のユニットテスト 11 件は、`dispatch_email` を
      モックするようにした。
    - 確認: ローカルの Postgres と Redis に対して、ユニットテスト 663 件と結合テスト 431 件が成功、ruff も問題なし。
    - **既知の制限:** 障害中に送られたメールは失われる（アウトボックスで解決できる）。Celery の publish の再試行
      ポリシーはデフォルトのままなので、ブローカーの障害時には `dispatch_email` があきらめるまでに少し遅れが出うる。
      レートリミッターはフェイルオープンなので、Redis が落ちている間は制限がかからない。

57. ~~**コミット済みの抽選が、マネージャーに失敗として報告された**~~（`bugs_JP.md` #25）—
    **修正済み**。`docs/plans/lottery-draw-post-commit_JP.md` から手作業で書かれた。
    - コミットが境界になる。`LotteryDrawService.draw_lottery` は `commit_or_raise` で終わり、`LotteryResult` を返す。
      キャッシュのクリアも、完了通知も、もう行わない。以前は、コミットの後にあるもの（Redis が落ちているときのキャッシュの
      クリア、または完了通知自身のコミット）がタスクの唯一の `except` に送出され、そこでロールバックし、マネージャーに
      抽選が *失敗した* と通知し、Celery に失敗を記録させていた。当選者がすでにチケットを持っていたにもかかわらず。
      その後の再試行は「開いている抽選キャンペーンがない」と答えた。
    - `draw_lottery_task`（`app/tasks/lottery.py`）は 2 段になっている。内側の `try` は抽選だけを囲む: エラーのときは
      ロールバックし、その後、独自のガードの中でマネージャーに失敗を通知し（公演がもうなければスキップ）、元のエラーを
      再送出するので、失敗通知が失敗しても（接続が切れたなど）ログに出るだけで、元のエラーを置き換えることはない。
      抽選が成功した後、`_after_draw` がその `try` の外で実行され、キャッシュのクリアと完了通知がそれぞれ独自の
      catch-all の中にある: 失敗はトレースバック付きでログに出て、失敗の経路には何も到達しない。公演の ID はセッションを
      開く前に解析されるので、不正な ID でセッションが漏れることはない。
    - **テスト:** `tests/unit/test_tasks.py`（完了通知やキャッシュのクリアが失敗しても抽選は失敗にならず、キャッシュの
      クリアが失敗しても通知は送られる。これらの手順は、抽選の後に、その公演について実行され、抽選が失敗したときは
      まったく実行されない。失敗通知や公演の検索が失敗しても、抽選のエラーは隠されない。不正な ID ではセッションが
      開かれない）。`tests/unit/events/test_lottery_draw_service.py` は、サービスがコミットし、両方の手順をタスクに任せる
      ことを確認するようにした。ミューテーションで確認済み: これらの手順を失敗の経路に戻すと、タスクのテスト 3 件が
      失敗する。
    - 確認: ローカルの Postgres と Redis に対して、ユニットテスト 670 件と結合テスト 431 件が成功、ruff も問題なし。
    - **既知の制限:** 完了通知はリトライされない。失敗した場合、マネージャーには完了の通知が届かないが、結果は
      引き続き結果ページ（`GET /lottery_entries/concert/{concert_id}/results`）で見られる。

58. ~~**転売防止の上限がキャンセルされた注文も数えていた**~~（`bugs_JP.md` #13）— **修正済み**。手作業で書かれた。
    - 商品ごと 3 個の上限（転売防止の対象カテゴリ）は、ファンの過去の注文明細を注文のステータスで絞らずに合計して
      いたので、キャンセルされた注文が上限を消費し続けていた: 拒否されたモック決済や、次の購入手続きでキャンセルされた
      PayPal の購入手続き（項目 55）。2 個買おうとして PayPal の購入手続きを放置し、やり直したファンは、1 個も持って
      いないのに「上限を超える」と言われた。
    - **ルール:** まだ有効な注文 — 確定済みと pending — を数え、キャンセル済みは数えない。pending の注文は意図的に
      数え続ける: pending の PayPal 注文はその数量を確保するので、複数の注文がそれぞれ上限を通過し、その後すべて
      キャプチャされる（キャプチャは上限を再チェックしない）ことはない。ファン本人の古い pending の PayPal 注文は、
      次の購入手続きで、上限のチェックより前にキャンセルされるので、放置された注文がやり直しを妨げることはない。
    - **2 か所を揃えた:** `OrderService._units_already_ordered`（以前は `checkout` の中に直接あったクエリ）と、
      トリガー関数 `fn_enforce_resale_cap`。後者はマイグレーション `e8b4d6f0a2c5` で置き換え、合計に
      `AND o.status != 'cancelled'` を加えた。`d4a7c9e2f1b5` のアドバイザリーロックは残し、`downgrade()` はそのバージョン
      を正確に復元する。サービスだけを変えても、トリガーが挿入を拒否してしまう。
    - **テスト:** `tests/integration/marketplace/test_resale_cap_status.py` の 14 件: ヘルパー単体、行を直接挿入する
      トリガー、そして `POST /order/checkout` 経由のエンドツーエンド（拒否された決済、放置された PayPal の購入手続きと
      そのやり直し）、変えてはいけないもの（確定済みと pending の注文は数える、4 個目は拒否される、他のファンと
      上限のない商品には影響しない）のガード。既存の同時実行のテスト（`test_resale_cap_concurrency.py`）は緑のまま。
      マイグレーションの往復はテスト用データベースで確認した: `downgrade` の後はトリガーにロックがありステータスの
      絞り込みはなく、`upgrade` の後は両方ある。
    - 確認: ローカルの Postgres と Redis に対して、ユニットテスト 670 件と結合テスト 445 件が成功、ruff も問題なし。
    - **既知の制限:** 二度と戻らないファンが残した pending の注文は、そのファンの次の購入手続きまで、本人の上限に
      数えられ続ける。比較には `!=` を使っているので、ステータスが `NULL` の注文（ORM では起こりえない）は数えられない。

59. ~~**支払い対象がなくなった PayPal のキャプチャが、チケットや注文を pending のまま残した**~~（`bugs_JP.md` #31、
    #33）— **修正済み**。
    - `finalize_paypal_payment` はキャプチャの前に在庫を再確認するが、一般販売の券種が売り切れた、または商品の在庫が
      足りないときは `None` を返していた: すでに PayPal で承認したファンには 404 が返り、チケットや注文は `pending` の
      まま残った。販売停止になった商品（項目 51）はまったく確認されなかったので、注文はキャプチャされて確定した。
    - 現在は 3 つのケースすべてが `PaymentService._fail_uncapturable_payment` を通る: 決済を `failed` で終わらせ、
      チケットまたは注文とその発送ステータスを解放し（PayPal のキャンセル（項目 55）と同じヘルパーで、`final_status`
      引数が加わった）、コミットして決済を返す。何もキャプチャされないのでお金は動かず、エンドポイントは拒否された
      キャプチャと同じく `status: "failed"` で 200 を返す。抽選の当選は影響を受けない: 席は抽選時に数えられているので、
      そこでは券種が満杯なのが普通。その後のキャプチャや Webhook は、決済がもう pending でないことを見て何もしない。
    - **テスト:** `tests/integration/marketplace/test_paypal_capture_unavailable.py`（売り切れの券種、在庫不足、販売停止の
      商品。それぞれ PayPal は呼ばれず、在庫は変わらない。通常のチケットと注文のキャプチャ、満杯の抽選の券種、拒否
      されたキャプチャのガード）と、`test_payment_service.py` のユニットテスト 3 件。3 件の動作を確認するテストは、以前の
      コードに対しては失敗する。
    - 確認: ローカルの Postgres と Redis に対して、ユニットテスト 672 件と結合テスト 452 件が成功、ruff も問題なし。
    - **既知の制限:** レスポンスに理由のフィールドがないので、フロントエンドは「売り切れ」と拒否されたキャプチャを
      区別できない。フロントエンドのタスク: `docs/frontend-tasks/paypal-capture-failed_JP.md`。

60. **すぐできる 3 件: ページの本当の合計、ブローカー停止時に止まらない、Redis の再起動**（`bugs_JP.md` #23 の一部、
    #11 の続き）。
    - ページネーションされた 5 つのエンドポイント（`/products/pagination`、`/products/filter`、
      `/order/manager-orders-page`、`/products/{id}/sales`、`/tickets/concert/{id}/sales`）の `count` は、ページの長さ
      ではなく、ページをまたぐ合計になった。`ProductService.pagination_process` と `filter_products` は
      `(rows, total)` を返す。マネージャーの注文ページのメモリ使用は項目 62。
    - `dispatch_email` と抽選開始は、`send_task` を `ignore_result=True, retry=False` で呼ぶ。これがないと、呼び出しごとに
      結果バックエンドを購読し、発行を再試行するので、ブローカーが落ちているとリクエストが数分止まった。現在は約 6 秒
      （ブローカー接続のタイムアウト 4 秒）で失敗し、既存のハンドラーがログに出す（メール）か 503 を返す（抽選）。
    - `redis` に `app` や `worker` と同じ `restart: unless-stopped` を付けた。Redis のコンテナが止まっていて、結合テストが
      止まったことがあった。
    - **テスト:** 商品と注文のページの合計の検証をユニットと結合に追加。2 つの `send_task` の検証は新しいオプションを確認する。
    - 確認: ユニットテスト 672 件と結合テスト 452 件が成功、ruff も問題なし。

61. **注文明細の商品名と PayPal ゲートウェイのエラー**（`bugs_JP.md` #34、#36。#35 は項目 63）。
    - 注文のレスポンスの `OrderItem` に `product_name` が加わった。モデルのプロパティが商品の行を読むので、無効化された
      商品もファンの過去の注文で名前を保つ。ファン向けの 2 つの注文クエリは、明細と一緒に商品を読み込む。
    - `PaymentService._create_paypal_order` が `httpx.HTTPError` を `PaymentGatewayError`
      （`app/exception/checkout.py`、502、`payment_gateway_unavailable`）に変え、アプリ全体のハンドラーが応答する。
      共有している注文、チケット、抽選の購入手続きすべてに効く。リクエストは何もコミットされる前に中断され、カートと在庫は
      変わらない。`capture_order` と Webhook は、まだ `httpx` のエラーをそのまま出す（この部分は `bugs_JP.md` #8 に含めた）。
    - **テスト:** `tests/integration/marketplace/test_order_item_name_and_gateway.py`（3 つの注文エンドポイントの名前、
      無効化後の名前、接続エラーと 401 がそれぞれ、注文・決済・カートの変更なしで 502 になる）。
    - 確認: ユニットテスト 673 件と結合テスト 456 件が成功、ruff も問題なし。
    - フロントエンド: `docs/frontend-tasks/order-item-name-and-gateway-error_JP.md`。

62. **マネージャーの注文ページが SQL で動く**（`bugs_JP.md` #23 の残り）。
    - `get_manager_orders_page` は、すべての商品を読み込み、それぞれの事務所を Python で解決し、数えてページングするだけの
      ために該当する注文 ID をすべてメモリに読み込んでいた。現在は `OrderService._company_products_query` が事務所の商品
      （自分のものと所有者なしのもの。所有者は詳細の行のアイドル、なければグループ）を 1 つの SQL クエリで選び、ページの
      絞り込み、件数、切り出しをデータベースで行い、読み込むのはそのページの注文と商品だけ。結果とスコープは以前と同じ。
    - **テスト:** 既存のマネージャーの注文のテスト（事務所のスコープ、ページネーション、管理者の表示）は変更なしで成功。
      確認: ユニットテスト 675 件と結合テスト 456 件、ruff も問題なし。

63. **パスワード忘れの IP 単位の上限を毎分 8 回に上げた**（`bugs_JP.md` #35）。
    - `POST /profile/forgot-password` は `rate_limit(3, 60, ip_key)` を持っていたので、1 人のユーザーの 1 分以内の 4 回目は、
      メール単位の上限（1 時間に 3 回）が `too_many_reset_requests` を返す前に、IP 単位の 429（`code` なし）になった。
      毎分 8 回なら、1 人のユーザーにはメール単位の上限が先に答える。IP 単位の上限は、1 つの IP から多くのアドレスを
      試すことを引き続き止める。
    - **テスト:** `tests/unit/identity/test_auth_rate_limits.py` に 2 件（1 つの IP と 1 つのメールで
      `too_many_reset_requests` に届く。1 つの IP と 9 つのメールで 9 回目が IP 単位の上限になる）。どちらも毎分 3 回では失敗する。
    - 確認: ユニットテスト 675 件と結合テスト 456 件が成功、ruff も問題なし。

64. **リフレッシュトークンを保存時にハッシュ化する**（`bugs_JP.md` #20）。
    - `refresh_tokens.token` は生のトークンを保持していたので、テーブルを読める人（バックアップ、流出したダンプ、読み取り
      専用の DB ユーザー）は、有効なすべてのセッションを使えた。列は `token_hash` になった: `create_tokens` は
      `hash_refresh_token(token)`（SHA-256 の 16 進、`app/utils/hashing.py`）を保存し、生の値を Cookie 用に返す。
      `verify_refresh_token` と `revoke_token` はハッシュで検索する。bcrypt ではなく SHA-256 なのは、トークンが推測できる
      秘密ではなくランダムな UUID4 で、決定的なハッシュなら検索がインデックスでの等値比較のままだから。
    - マイグレーション `f2a6c8e0b4d1` は既存の行を同じダイジェスト（`encode(sha256(convert_to(token, 'UTF8')), 'hex')`）で
      SQL でハッシュ化し、列名を変えるので、誰もログアウトされない。ダウングレードは生のトークンを戻せないので、すべての
      行を削除する（全員が再ログインする）。マイグレーション `a4c8e2f6b0d3` は、モデルが宣言していたのにどのマイグレーション
      も作っていなかった一意インデックスを追加する。これまではリフレッシュのたびにテーブル全体を走査し、一意性も保証されて
      いなかった。
    - 1 ユーザー 1 セッションは変わらない（ログインは引き続き他のセッションを失効させる）。
    - **テスト:** `tests/integration/identity/test_refresh_token_storage.py`（行はハッシュを持つ、ハッシュは Cookie として
      使えない、リフレッシュとログアウトは引き続き動く）と、`test_auth_service.py` のユニットテスト 1 件。ハッシュを生の
      トークンに置き換えると、保存の 3 件のテストは失敗する。マイグレーションはスクラッチのデータベースで手動で確認した:
      アップグレード前に入れたトークンがアップグレード後もログインでき、インデックスがあり、ダウングレードと再アップグレードが
      動く。
    - 確認: ユニットテスト 676 件と結合テスト 459 件が成功、ruff も問題なし。

65. **PayPal のキャプチャを、キャプチャ自体のステータスで判断する**（`bugs_JP.md` #32）。
    - `finalize_paypal_payment` は、キャプチャのレスポンスの最上位の `status == "COMPLETED"` を支払い済みとしていた。これは
      注文のステータス: 完了した注文でも、キャプチャは `PENDING`（審査のための保留、お金はまだ動いていない）や `DECLINED` に
      なりえて、どちらも支払い済みとして確定されていた。
    - `PaymentService._capture_outcome` は `purchase_units[].payments.captures[].status`
      （`paypal_client.capture_status_from_response`）を読む: `COMPLETED` は支払い済み。`PENDING`、またはキャプチャが
      載っていない完了した注文は `_hold_pending_capture` が保留する（決済とチケットや注文は pending のまま、在庫と席は
      変えず、キャプチャ ID を `pg_payment_id` に保存し、警告をログに出す）。それ以外は、拒否されたキャプチャと同じく決済を
      失敗にする。
    - `capture_order` は `Prefer: return=representation` を送る。これがないと PayPal は最小の形（`id`、`status`、`links`）で
      答えることがあり、キャプチャが含まれない: 確認するステータスも、返金に使うキャプチャ ID もない。
    - **既知の制限:** 保留したキャプチャを決着させる仕組みはまだない。後のキャプチャ呼び出しや Webhook は再キャプチャして
      `ORDER_ALREADY_CAPTURED` になる。Webhook から `PAYMENT.CAPTURE.COMPLETED` / `DENIED` を適用するのは `bugs_JP.md` #8 の
      一部。この場合、キャプチャのエンドポイントは `status: "pending"` を返す。
      `docs/frontend-tasks/paypal-capture-pending_JP.md` が終わるまで、フロントエンドはこれを失敗として表示する。
    - **テスト:** `test_paypal_capture_unavailable.py` に 5 件（pending の注文、pending のチケット、完了した注文での拒否された
      キャプチャ、キャプチャのない完了した注文、完了したキャプチャのガード）と、`tests/unit/test_paypal_client.py` に 3 件。
      動作を確認する 4 件は、以前の注文ステータスのチェックに対しては失敗する。成功を `{"status": "COMPLETED"}` だけで
      モックしていた既存のテスト 8 件は、完了したキャプチャを含む完全なレスポンスをモックするようにした。
    - 確認: #20 のマージ後、ユニットテスト 682 件と結合テスト 464 件が成功、ruff も問題なし。

68. **テストの穴を埋めた: PayPal クライアント、期限後の抽選のキャプチャ、マイグレーションの往復。**
    - `tests/unit/test_paypal_client_http.py`（20 件）: OAuth トークンのキャッシュと更新の余裕、live/sandbox のホスト、
      `create_order` の本文（金額、JPY、フロントエンドの戻り先とキャンセル先の URL）、エラーのレスポンス、
      `verify_webhook_signature`（PayPal の SUCCESS/FAILURE、大文字小文字を区別しないヘッダー、ヘッダーの欠落や解析できない
      本文は PayPal を呼ばずに拒否、検証エンドポイントのエラーは通さずに例外）。
    - `test_won_ticket_checkout.py` に結合テスト 2 件: 抽選の当選の期限後に来た PayPal のキャプチャはチケットを期限切れに
      して席を解放し、PayPal を呼ばない。2 回目の遅いキャプチャは何も解放しない。これで `bugs_JP.md` #37（決済が
      `pending` のまま残る）が見つかった。
    - `tests/integration/test_migrations.py`: スクラッチのデータベースで、すべてのマイグレーションが base までダウン
      グレードして再びアップグレードでき、リフレッシュトークンのハッシュ化のマイグレーションはその前に入れたトークンを使える
      ままにする。CI は `upgrade head` しか実行していなかった。往復で、テーブルは削除するが作った enum 型
      （`order_status_enum`、`payment_status_enum`、`payment_gateway_enum`、`shipping_status_enum`）を削除しない古い
      ダウングレードが 3 つ（`e063e15e6210`、`cc69b18aa506`、`a8b378fe0c4f`）見つかり、再アップグレードが失敗していた。
      これらのダウングレードは型を削除するようになった。アップグレードは変わらない。
    - 確認: ユニットテスト 702 件と結合テスト 468 件が成功、ruff も問題なし。

69. **期限切れの未払いの抽選の当選が、定期的に席を返す**（`bugs_JP.md` #37 も）。
    - 支払わなかった抽選の当選者は、席を永久に保っていた: 解放されるのは、ファンが `payment_deadline_at` の後に
      戻ってきたとき（`checkout_won_ticket`）か、PayPal のキャプチャが遅れて来たとき（`finalize_paypal_payment`）だけだった。
    - `LotteryExpiryService`（`app/services/events/lottery_expiry_service.py`）: `expire_win` は当選を期限切れにする唯一の
      場所（チケットを `expired`、`sold_quantity - 1`）で、2 つの遅延の経路と `sweep` が使う。スイープは期限を過ぎた
      `pending_payment` の抽選のチケットを選び、それぞれについてすべての決済の経路と同じ順序（payment -> ticket ->
      ticket_type）で `SKIP LOCKED` 付きでロックし、ロックの下でチケットを確認し直し、期限切れにし、pending の決済を
      キャンセルしてコミットする（1 チケット 1 トランザクション）。決済を別のトランザクションが持っている（キャプチャ中の）
      チケットはスキップされ、次の実行で処理される。2 回目の処理で、すでに期限切れのチケットに残った pending の決済を
      キャンセルする（モックの遅い経路はそれを終わらせない）。公演のキャッシュはその後ベストエフォートでクリアする。
    - `bugs_JP.md` #37: 遅れた PayPal のキャプチャは、決済も `cancelled` で終わらせるようになった。
    - スケジュール: `app.tasks.maintenance.expire_unpaid_lottery_wins` を、`celery_app` の `beat_schedule` で
      `LOTTERY_SWEEP_INTERVAL_SECONDS`（デフォルト 300）ごとに実行する。ワーカーが Beat を内蔵して動く
      （`celery worker --beat`、`Dockerfile` の `/start-worker.sh`）ので、新しいサービスは要らない。`--beat` 付きの
      ワーカーは 1 つだけ動かすこと。2 つ目のスケジューラーはスイープを 2 回実行するだけで、害はない。
    - **テスト:** `tests/integration/events/test_lottery_expiry_sweep.py`（15 件）: 期限切れと席の解放、2 回の実行、期限前
      ／期限なし／支払い済み／先着販売の当選はそのまま、スイープ後の遅延のチェック、pending の PayPal の決済のキャンセル、
      モックの遅い経路の残り、決済がロックされたチケットのスキップとその後の期限切れ、ロックの下での確認し直し（その間に
      期限切れや支払い済みになった場合）、スイープと遅い支払いの競合、タスクと Beat の設定。#37 の修正、`SKIP LOCKED`、
      確認し直しのどれを外してもテストが失敗する。
    - 確認: ユニットテスト 702 件と結合テスト 483 件が成功、ruff も問題なし。
    - **未対応:** 解放した席を落選者から再抽選すること（`database-design_JP.md` §5.2 の「任意」）、ロードマップにある
      放置された先着販売の PayPal の購入手続きの掃除。

70. **負荷テストのツールが完成し、負荷時の停止を見つけた**（`bugs_JP.md` #38）。
    - `benchmark/bench.py`（項目 45〜46 から TODO 付きの骨組みだった）にシナリオがそろった: `rate_limit`（新しい 1 つの
      クライアント IP が、毎分 30 の枠をちょうど得る）、`cached_reads`（イベントのページ、公演の詳細、ストアのページ、商品の
      詳細）、`product_store`、一度きりの `checkout_contention`（シードしたファン全員が同じ券種を同時に買う。バリアで
      一斉に放す。成功できるのはちょうど `min(seats, fans)` 件で、残りは `sold_out` でなければならない）。チェックに失敗
      すると 0 以外で終了する。レイテンシは HTTP ステータスごとに報告し、エラーコードも数える。
    - `benchmark/seed_bench.py` は独立したシナリオをシードし、トークンを発行して（ログインはレート制限があり、測る対象では
      ない）gitignore された `plan.json` に書き、`check` はデータベースから券種を読み直す。`benchmark/run_local.sh` は、
      使い捨ての `<db>_bench` データベース、ホストのポートを持たない API のコンテナ（`--spoof-ips` で群衆を模擬できるよう
      `TRUSTED_PROXY_HOPS=1`、専用の Celery のブローカー DB）に対してすべてを実行する。手順は `benchmark/README.md`。
    - `_percentile` は `round()` を使っていて、偶数への丸めのため小さく報告していた（5 件の p50 が 2 番目）。最近順位法の
      定義どおり `math.ceil` を使うようにした。
    - ベースライン（ノート PC）: レート制限は正確（30 件が通り、429 は約 2 ms）。キャッシュされた読み取りは 646 req/s、
      p99 302 ms。25 席に 40 人 -> ちょうど 25 件購入、15 件 `sold_out`、データベースも整合。同時に 100 人以上が買うと API が
      止まる（#38）。どの実行でも売り過ぎはなかった。
    - **テスト:** `tests/unit/test_benchmark.py`（21 件）: パーセンタイル、ステータスごとの集計、プレースホルダー、偽装 IP、
      2 つのチェック、プロセス内の偽の API に対する 2 つのランナー。
    - 確認: ユニットテスト 723 件が成功、ruff も問題なし。シナリオは `run_local.sh 40 25 50 10`（すべてのチェックが成功）と
      `run_local.sh 200 25 50 15`（#38 のとおり競合のシナリオが失敗）で最後まで実行した。

71. **分析のパイプライン: アウトボックス、exactly-once の ETL、ファクトテーブル**（§5 の ETL の目標）。
    - **アウトボックス:** `domain_events`（マイグレーション `b7d1f5a9c3e2`）に、ビジネスのイベントごとに 1 行を、
      `app/services/analytics/domain_events.py` が変更と同じセッションに追加するので、変更と一緒にコミットされるか、まったく
      されないかのどちらか: `ticket.paid`（`PaymentService` の 4 つの決済成功の経路）、`order.confirmed`、
      `lottery.entry_created`（`_stage_entry`）、`lottery.entry_decided`（抽選）。ペイロードはファクトに必要なものを持つので、
      ETL はその後変わったかもしれない OLTP の行を読まない。
    - **ファクト:** スキーマ `analytics`（マイグレーション `c9e3a7b1d5f4`）に `fact_sales_by_concert`（公演、日本の日付、販売方法
      → 枚数、売上）、`fact_lottery_conversion`（公演 → 応募、当選、落選、支払い済みの当選）、`fact_fan_activity`（ファン、
      日本の日付 → チケット、応募、注文、支出）。OLTP のテーブルへの外部キーはない: ファクトはアウトボックスから作り直す。
    - **ETL:** `AnalyticsEtl.run` は未処理のイベントを一括で確保し（`FOR UPDATE SKIP LOCKED`）、それぞれの寄与を UPSERT し、
      同じトランザクションで処理済みにするので、並行して実行しても途中で落ちても、イベントはちょうど 1 回だけ数えられる。
      `rebuild` はファクトを空にしてアウトボックス全体を再生する。`app.tasks.analytics.run_etl` は、ワーカーに内蔵した Beat
      （項目 69）で `ANALYTICS_ETL_INTERVAL_SECONDS`（60）ごとに実行される。
    - **読み取り側:** `GET /analytics/concerts/{concert_id}`（公演の事務所のマネージャーまたは管理者）: 販売枚数、売上、日付と
      販売方法ごとの内訳、当選率と支払率付きの抽選のファネル。ファクトだけを読むので、数字は最大で ETL の 1 間隔遅れる。
    - **テスト:** `tests/integration/test_analytics.py`（20 件）: 売上を記録するすべての場所（モックのチケット、直販チケットと抽選の
      当選の PayPal キャプチャー、モックの注文、注文の PayPal キャプチャー。キャプチャーを繰り返しても増えない）からちょうど 1 件の
      イベントとそのペイロード、拒否された決済やキャプチャーではなし、抽選の期限後のキャプチャーではなし、トランザクションが
      ロールバックされればなし、応募と抽選のイベント、ETL の計算、日本の日付での集計、再実行、300 件の
      イベントに対する 4 つの並行実行、途中の失敗で中途半端なファクトが残らないこと、作り直し、未知のイベントの種類、
      エンドポイントのスコープ、Beat の設定。行ロックなしで確保すると二重に数え、UTC の日付ではテストが失敗する。
      マイグレーションの往復（項目 68）が 2 つの新しいマイグレーションもカバーする。
    - 確認: ユニットテスト 702 件と結合テスト 503 件が成功、ruff も問題なし。`PaymentService` の 5 か所のイベント書き込みの
      どれを消してもテストが失敗する。
    - **未対応:** アウトボックス以前の履歴（OLTP の行からのバックフィルなし）、支払い後の返金やキャンセル（そのイベントは
      まだない）、商品ごとのグッズの売上、ダッシュボード。

72. **リクエストが集中しても API が止まらなくなった**（`bugs_JP.md` #38）。
    - ルートと依存関係はすべて同期なので、FastAPI はそれぞれを 40 個のワーカースレッド上の別々のホップとして実行し、
      リクエストのセッションはそのホップの間、プールの接続を持ち続ける。処理中のリクエストがスレッド + プールの接続に
      達すると、すべてのスレッドが、スレッドを待つリクエストが持つ接続を待ち、`pool_timeout` が 10 秒後に 500 で
      失敗させるまで進まなかった。
    - `app/middleware/concurrency_limit.py`（`ConcurrencyLimitMiddleware`、いちばん内側なので CORS と 500 のハンドラーが
      外側に残る）が、処理中のリクエストを `MAX_CONCURRENT_REQUESTS`（32、40 スレッドより少ない）に制限する。処理中の
      リクエストがスレッドより少なければ、接続を持つリクエストは必ず空いたスレッドを見つけるので、デッドロックは起き
      ない。残りはスレッドも接続も持たずに `asyncio.Semaphore` で待ち、`REQUEST_QUEUE_TIMEOUT_SECONDS`（10）を過ぎると
      `Retry-After: 1` 付きの速い 503 `server_busy` を受け取る。`/`（ヘルスチェック）は対象外。上限がスレッド数より
      少なくなければ、起動時に警告を出す。
    - `benchmark/` で計測（項目 70 と同じマシン）: 同時に 100、200、400 人が買っても全員成功（p99 0.67 秒、1.13 秒、
      1.90 秒）、プールのタイムアウト 0、`server_busy` 0。以前は 100 人で 80 件が 500 だった。上限を外すと
      （`MAX_CONCURRENT_REQUESTS=1000`）停止がそのまま戻る（500 が 80 件、プールのタイムアウト 80 件）。キャッシュされた
      読み取りは変わらず（658 req/s、p99 308 ms）、25 席に 200 人 → ちょうど 25 件購入、175 件 `sold_out`。
    - 未対応（この数字では不要）: ハンドラーの前に認証の依存関係のトランザクションを終え、待機中の接続がスレッドを
      待たないようにすること。
    - **テスト:** `tests/unit/test_concurrency_limit.py`（8 件）: 上限が守られ並んだ全員が処理される、長く待つと
      コードと `Retry-After` 付きの 503、対象外のパスは並ばない、失敗したリクエストは枠を返す、HTTP 以外はそのまま通る、
      アプリがスレッド数より少ない上限で組み込まれている。
    - 確認: ユニットテスト 731 件と結合テスト 503 件が成功、ruff も問題なし（項目 69〜71 のマージ後）。

73. **アクセスの緊急修正: RBAC の再設計のフェーズ 0**（`bugs_JP.md` #39〜#43、`plans/rbac-redesign_JP.md`）。
    - **#39:** `require_manager_or_admin` が事務所のないマネージャーを 403 `no_company`（`ApiHTTPException`）で拒否する
      ので、マネージャーの `company_id` の `None` が、`None` が「すべての事務所」を意味していた `_scoped_company_id` や
      注文のページに届くことはもうない。
    - **#42:** `_user_from_token` は無効なユーザーを存在しないユーザーと同じに扱う（401）。
      `AuthService.authenticate_user` と `verify_refresh_token` も拒否する。ログインはパスワード違いと同じ答え。
    - **#40:** `ManagementCompanyService.delete_company` は、公演、アイドル、グループ、マネージャーが残っている事務所を
      409 `company_not_empty` で拒否する。以前は ORM が子の `company_id` を `NULL` にしていた: `NOT NULL` のものは 500、
      それ以外はマネージャーの孤立（#39）。
    - **#41:** 所有者のない商品（アルバム／グッズの詳細なし）はプラットフォームのもの。
      `ProductService._manager_scope_violation` はそれらをどの事務所のものでもないと扱う。商品と注文のページは
      `include_ownerless` を受け取る（管理者は true、マネージャーは false。商品のページは 2 つを別々にキャッシュし、キーの
      末尾が `:own`）。マネージャーが発送できるのは自分の事務所の商品を含む注文だけ。`POST /album_details/add` と
      `/merch_details/add` はマネージャーを拒否する（商品にまだ詳細がないので所有者なし）。`POST /products/bulk_products`
      は管理者だけ。管理者はどの事務所を選んでも所有者のない商品を見られるので、管理者の UI にはそれらが残る。
    - **#43:** `GET /tickets/{id}` は持ち主か管理者のもので、`TicketService.get_ticket_for_user` で確認する。ルーターは
      もう自分でロールを確認しない。
    - **意図した振る舞いの変更、書き直したテスト:** マネージャーは所有者のない商品の注文を見ることも発送することも
      もうない（`test_ownerless_product_order_shippable_by_admin_only`、
      `test_ownerless_product_orders_show_on_admin_pages_only`）、それらを削除することもなく（`test_delete_scoping`）、
      マネージャーの商品のページでも見ない。
    - **テスト:** `tests/integration/identity/test_access_lifecycle.py`（18 件: 事務所の削除前と削除後の 6 つの
      マネージャーのページ、書き込み、管理者、無効化されたアカウントのトークン、ログイン、リフレッシュ）、
      `tests/integration/talent/test_company_delete_guard.py`（5 件）、`tests/integration/marketplace/test_ownerless_products.py`
      （6 件）、`test_permissions.py` に 1 件（#43）、ユニットテスト 2 件（409 の経路、別々のキャッシュのエントリー）。
      どの修正のテストも、修正なしでは失敗する。
    - 確認: ユニットテスト 733 件と結合テスト 533 件が成功、ruff も問題なし。
    - **未対応（後のフェーズ）:** データベースの安全網（`ON DELETE RESTRICT`、`CHECK` 制約）、事務所の論理的な無効化、
      ユーザーを無効化するエンドポイント、`buyer.read` によるチケットの事務所への `GET /tickets/{id}` の開放。

74. **RBAC の再設計のフェーズ 1: 認可のモジュールを 1 つに、振る舞いは変えない**（`plans/rbac-redesign_JP.md` §3.5、
    フェーズ 1）。
    - **`app/authz`**: `Permission`（事務所／共有／プラットフォーム）、`ROLE_PERMISSIONS`（§3.4 の表。`editor` は
      マネージャーがすでにできたこと）、`Principal.from_user`（事務所のあるマネージャーは、事務所のロールが保存される
      フェーズ 2 までは `editor`）、`CompanyScope`、`authorize` / `authorize_shared` / `scope_for`（`ForbiddenError` を
      送出する。`authorize` は事務所の遅延の調べ方を受け取るので、管理者のリクエストでは調べない）、`ownership.py`
      （サービスからそのまま移した事務所の解決関数）、ルートの入口の `deps.require(permission)`。
    - **サービス:** 12 個の `_manager_scope_violation` の複製、抽選のサービス自身の確認、インラインの事務所の確認
      （チケットの売上、分析、`add_with_detail`）は、元のメッセージのまま `authorize` の呼び出しになった。5 つの
      `scope_manager_*_page` の絞り込みは `scope_for` を使い、既定で拒否する。発送は `order.fulfil` を使う。まったく
      同じ 3 つのアイドル／グループから事務所への関数は 1 つの `company_of_artist` になった。
    - **ルーター:** 入口のある 78 のルートすべてが権限を宣言する。`require_admin` と `require_manager_or_admin` は
      削除した。ロールを比較するルーターはもうない: 商品と注文のページは `CompanyScope` を受け取り、
      `PUT /concerts/lottery-draw/{id}` はサービスの非公開のヘルパーではなく `ConcertService.get_drawable_concert` を
      呼ぶ。抽選のタスクは実行時に `lottery.draw` をもう一度確認する。
    - **ルートの網羅テスト**（`tests/unit/test_route_permissions.py`）: ユーザーが必要なルートはすべて入口があるか、
      ユーザー自身のルートの明示的なリストにあり、各入口は表と一致する。入口を 1 つ外すと、そのルートの名前を挙げて
      失敗する。
    - **振る舞いの変更は 1 つで、別のコミット:** `POST /products/add_product` は管理者だけ（`platform.catalog`）。
      詳細のない商品を作り、それはフェーズ 0 でプラットフォームのものになったので、マネージャーが作っても管理できな
      かった。フェーズ 0 は `bulk_products` を閉じたがこのルートを見落としていて、すべてのルートを権限に対応させて
      見つかった（`bugs_JP.md` #41）。
    - **振る舞いが変わらないことの証明:** `tests/integration/test_permissions.py` は `develop` から変更なしで成功する。
      残りのテストも成功する。
    - **テスト:** `tests/unit/test_authz.py`（122 件: 表としての権限の表、スコープ、事務所なし・所有者なし・共有の
      参照のルール、遅延の調べ方、入口の拒否）、`test_route_permissions.py`（3 件）、`add_product` の結合テスト 1 件。
    - **フェーズ 0〜1 のレビュー、このブランチで修正:** `POST /profile/make-admin` は昇格したユーザーの `company_id` を
      消し、事務所の削除のガードはマネージャーだけを数えるので、管理者に昇格した元マネージャーが削除を永遠に妨げることは
      もうない。ガードは事務所の行をロックする（`Session.get(..., with_for_update=True)`）ので、同時に追加された
      マネージャーやタレントは孤立せず、削除が待ってから拒否する。409 は不可能な後片付けをもう求めない。アルバム／グッズの
      詳細の書き込みは、商品の所有者に依存するすべてのキャッシュを消す
      （`CacheInvalidation.delete_cached_product_ownership_views`）。`include_ownerless` はどこでも必須のキーワード
      引数なので、既定で所有者のない商品を受け取る呼び出し元はない。無効なユーザーは権限を持たず管理者でもない
      （`Principal.active`）ので、Celery の抽選は積まれた後に無効化されたユーザーを拒否し、その後削除されたユーザーは
      抽選の前に拒否される。認可のコメントから経緯の記述を除いた。どの修正にも、修正なしでは失敗するテストがある。
    - 確認: ユニットテスト 862 件と結合テスト 538 件が成功、ruff も問題なし。
    - **未対応（後のフェーズ）:** `users.company_role` と `owner` / `viewer` のロール（フェーズ 2）、招待とチームの管理
      （フェーズ 3）、監査ログ（フェーズ 4）、`/profile/me` の権限と 403 の本文（フェーズ 5）。フェーズ 2 までは
      マネージャーは全員 editor。

75. **RBAC の再設計のフェーズ 2: 事務所のロールを保存、事務所の削除を制限、事務所を無効化できる**
    （`plans/rbac-redesign_JP.md` フェーズ 2）。
    - **マイグレーション**（1 つにつき 1 つの関心事）: `33f46beaa058` `company_role_enum` + `users.company_role`。
      `5923efdf2e5a` 移行（事務所のあるマネージャーは全員 `editor` に。マネージャーの以前の権限そのもの。マネージャー
      以外は残っていた `company_id` を失う）。`7844a3f619ea` 2 つの `CHECK` 制約（事務所とロールは一緒に、マネージャー
      だけに）。`108c4483375a` `users.company_id` と `cabcc08c0e0e` `concerts.company_id` → `ON DELETE RESTRICT`。
      `4dec1d3469bc` `management_companies.is_active`。
    - **コード:** `Principal.from_user` は保存されたロール（owner / editor / viewer）を読み、無効化された事務所の
      マネージャーは何も持たない。ルートの入口は 403 `company_inactive` を返す。`get_current_user` は同じクエリで事務所も
      読み込む。`PATCH /management_companies/deactivate|activate/{id}`（管理者）。公開のページは変わらない。
      `create-manager` は任意の `company_role`（デフォルトは `editor`）を受け取り、`make-admin` は事務所の 2 つのカラムを
      消し、`/profile/me` は `company_role` を返す。`ManagementCompany.staff` / `.concerts` は `passive_deletes="all"`
      なので、データベースの `RESTRICT` が安全網になる。
    - **フィクスチャー:** テストのシードと開発用のシードスクリプトは `company_role` を設定する（シードのマネージャーは
      それぞれの事務所のオーナー）。公演のシナリオの後片付けは事務所の前に公演を消す。#39 のテストは事務所のない
      マネージャーを直接作る。マネージャーのいる事務所の削除は、今ではデータベースが拒否するから。
    - **テスト:** `tests/integration/identity/test_company_roles.py`（21 件: 実際のルートでの viewer、owner、editor。
      create-manager のロール。`/profile/me`。`CHECK` 制約。`RESTRICT` に当たる直接の削除。無効化と再有効化）、
      フェーズ 2 より前の行での移行のマイグレーションとそのダウングレード、保存されたロールを読むユニットテストの表。
      保存されたロールや事務所の状態を無視すると、これらが失敗する。
    - 確認: ユニットテスト 867 件と結合テスト 560 件が成功、ruff も問題なし。マイグレーションの連鎖はベースまで下がり、
      また上がる。
    - **リリース:** `alembic upgrade head` の後、マネージャーは全員 `editor` で、どの事務所にもオーナーはいない。
      オーナーは今は `create-manager` で作れ、既存の editor はフェーズ 3 が `PATCH /admin/users/{id}` を加えたら昇格できる。
    - **未対応:** M7（`users.is_admin` の削除）は後のリリースで。招待とチームの管理（フェーズ 3）。フロントエンドでの
      `company_role` の利用（F1）。

76. **RBAC の再設計のフェーズ 3: 招待、事務所のチーム、管理者のユーザー管理**（`plans/rbac-redesign_JP.md` フェーズ 3）。
    - **マイグレーション:** `0f0df8bcf162` `company_invitations`（`database-design_JP.md` §3.23）: トークンは SHA-256
      のハッシュで保存、1 つの事務所に 1 つのメールアドレスにつき保留中の招待は 1 つ（部分一意インデックス）、
      `accepted_at` / `revoked_at` のうち多くとも 1 つ。
    - **ルート:** オーナー（`members.manage`）向けに `/companies/me/invitations`（+ 再送、取り消し）と
      `/companies/me/members`（一覧、ロールの変更、外す）。公開の `GET /invitations/preview` と
      `POST /invitations/accept`、IP ごとに制限。管理者（`platform.users`）向けに `GET|PATCH /admin/users` と
      `/admin/companies/{id}/invitations`（+ 一覧、再送、取り消し）。`make-admin` と `create-manager` は非推奨と
      した（OpenAPI の `deprecated`）。どちらも 1 リリースの間は残る。
    - **招待:** メールアドレスにアカウントがあるかどうかに関係なく応答は同じ。メールは
      `{FRONTEND_BASE_URL}/invite/accept?token=…` にリンクし、`INVITATION_EXPIRE_DAYS`（7）日間有効。受諾は招待の行を
      ロックし、招待されたロールでその事務所に属する認証済みのマネージャーを作る。不明、期限切れ、取り消し済み、
      使用済みのトークンや無効化された事務所には 400 `invitation_invalid`、既存のアカウント（大文字小文字を区別せずに
      照合）には 409 `email_in_use` を返す。有効な招待があるメールアドレスへの招待は 409 `invitation_pending`。期限切れの
      ものは置き換える。メールの中の事務所名は HTML エスケープする。
    - **最後のオーナーの規則**（`app/services/identity/membership.py`）: 事務所に他の有効なメンバーか有効な招待がある
      間、またはそのオーナーが別のロールで残る場合、事務所の最後の有効なオーナーを失わせる変更は 409 `last_owner` で
      拒否する。オーナーによるロールの変更と外す操作、`PATCH /admin/users` のすべての変更、`make-admin`、
      `DELETE /profile/delete` に適用する。最初に事務所の行をロックする。招待、再送、受諾もそれをロックし（招待の行の後、
      どこでも同じ順序）、招待はロックの下で招待する人の権限をもう一度確認するので、オーナーが去るのと、招待の送信や
      受諾が両方とも通ることはない。オーナーがいたことのない事務所（フェーズ 2 のマイグレーション後のすべての事務所）
      には影響しない。
    - **セッション:** アカウントへのどの変更（ロール、事務所のロール、無効化、外す、昇格）でも、1 つのヘルパー
      `revoke_sessions` を通してリフレッシュトークンを失効させる。パスワードの変更とリセットもこれを使うようになった。
    - **作りながら決めたこと:** メンバーを外すとアカウントは無効化され、事務所に残って無効として一覧に出る（管理者は
      再び有効化できる）。`PATCH /admin/users` はアカウントを `admin` か `fan` にだけ切り替える（マネージャーは招待
      から生まれる）。他に誰もいない事務所なら、1 人だけのオーナーは去れる。メンバー一覧は無効なメンバーも含む。
    - **テスト:** `tests/integration/identity/test_invitations.py`（25 件: 捕まえたメールを通した往復、保存された
      ハッシュ、小文字化、オーナーによるオーナーの招待、列挙できないこと、1 回限りの使用、期限切れ、取り消し、再送、
      無効化された事務所、誰が招待できるか、管理者のルート、エスケープされた名前）、`test_team_members.py`（37 件:
      メンバー、セッションの終了、すべてのルートでの最後のオーナーの規則、管理者の検索、フィルター、ページ送り、変更）、
      `test_team_concurrency.py`（4 件、それぞれ 5 回: 互いを降格させる 2 人のオーナー、2 回同時に受諾される 1 つの
      トークン、招待の受諾中と送信中に去る最後のオーナー）。新しいコードの 20 個のミューテーションのうち 19 個は
      テストを失敗させる（3 つのロックの削除は繰り返し実行して）。失敗させない 1 つは `accept` の事務所のロックを外すもので、新しいユーザーの外部キーの確認がすでに事務所の
      行に `KEY SHARE` ロックを取り、最後のオーナーの規則の `FOR UPDATE` との順序を決めるからである。順序がそれに依存
      しないよう、明示的なロックは残す。
    - 確認: ユニットテスト 867 件と結合テスト 626 件が成功、ruff も問題なし。マイグレーションの連鎖はベースまで下がり、
      また上がる。
    - **リリース:** デプロイの後、管理者が `PATCH /admin/users/{id}` `{"company_role": "owner"}` で事務所ごとに
      オーナーを 1 人指名するか、`POST /admin/companies/{id}/invitations` で招待する。それまではどの事務所も招待できない。
    - **未対応:** 監査ログ（フェーズ 4）。`/profile/me` と 403 の本文の権限（フェーズ 5）。`make-admin` /
      `create-manager` の削除（次のリリース）。フロントエンドのページ（F2、F3、`docs/frontend-tasks/rbac-phase-3_JP.md`）。

77. **RBAC の再設計のフェーズ 4: 監査ログ**（`plans/rbac-redesign_JP.md` フェーズ 4）。
    - **マイグレーション:** `1a6d3f8c2b47` `audit_events`（`database-design_JP.md` §3.24）: 外部キーはない（ログは
      指しているものより長く残る）。1 つのトランザクションのイベント（`occurred_at` が同じ）の順序を決める `seq` の
      identity。1 つの事務所のログ、ログ全体、1 つの対象のためのインデックス。
    - **書き込み**（`app/services/shared/audit.py`）: `record` はイベントを呼び出し元のセッションに加え、自分では
      コミットしないので、変更と一緒にコミットされるか、まったくされないかのどちらか。`diff` は変わったフィールド
      だけを JSON にできる `{"before", "after"}` の組で残す。`AuditAction` / `AuditTarget` が記録するものを並べる
      （`api-spec_JP.md` §2 `Audit log`）。
    - **記録するもの:** 招待の送信、再送、取り消し（新しい招待に置き換えられた期限切れのものも）、受諾（新しい
      アカウントが操作者）。メンバーのロールの変更と外す操作。管理者によるアカウントの変更、種類ごとに 1 つ（無効化／
      再有効化、アカウントの種類、事務所のロール）。`make-admin`、`create-manager`、マネージャーか管理者の自分での削除
      （ファンのものは認可の変更ではない）。事務所の作成、更新、無効化、再有効化、削除。券種の価格の変更。抽選（抽選の
      トランザクションで、キューに入れたユーザーが操作者）。発送ステータスの上書き（プラットフォーム全体: 1 つの注文が
      複数の事務所の商品を含みうる）。管理者によるチケットの作成、更新、削除。どれも変更を拒否しうるすべての確認の後、
      何かが変わるときだけ書く。事務所、券種、注文、チケットのサービスは操作するユーザーを受け取るようになった。
    - **読み取り:** `GET /admin/audit`（`platform.users`、すべてのイベント、事務所で絞り込み）と
      `GET /companies/me/audit`（`audit.read`、オーナー: 自分の事務所のもの、管理者による変更も含む。管理者は 403
      `no_company`）。どちらもページ送り、新しい順、操作、対象、操作者で絞り込める。削除された操作者には名前がない。
    - **テスト:** `tests/integration/shared/test_audit_log.py`（20 件: 呼び出し箇所ごとに 1 つのイベント、その操作者、
      事務所、変更。拒否された変更や何も変えない変更では何も書かない。読み取りのスコープ、絞り込み、順序、ページ、削除
      された操作者）、`tests/unit/test_audit.py`（6 件: `diff`、`record`）、操作者を受け取るようになったサービスの
      ユニットテスト。新しいコードの 24 個のミューテーションのうち 24 個がテストを失敗させる。
    - **テスト中に見つけたこと:** 1 つのトランザクションのイベントは `occurred_at` が同じなので、読み取りの順序が
      不定だった。`seq` の列で直した。
    - **保持期間（2026-12-09 に決定）: 90 日。** `AuditService.prune` がそれより古いイベントを削除し、ワーカーの Beat
      が毎日実行する（`app.tasks.maintenance.prune_audit_events`、`AUDIT_RETENTION_DAYS` 90、
      `AUDIT_PRUNE_INTERVAL_SECONDS` 86400）。テスト 2 件: 期限を 1 日過ぎたイベントは消え、1 日内側のものは残る。
      ジョブがスケジュールされ、セッションを閉じる。
    - **追記専用はデータベースで強制しない（2026-12-09 に決定）。** アプリはイベントを更新せず、90 日より新しいものを
      削除しない。後で必要になったら: `UPDATE` と `TRUNCATE`、保持期間内の行の `DELETE` を拒否するトリガーにすれば、
      削除ジョブはそのまま動く。防げるのは事故だけ: アプリのデータベースユーザーがテーブルを所有しているので、トリガーを
      削除できてしまう。
    - 確認: ユニットテスト 873 件と結合テスト 648 件が成功、ruff も問題なし。マイグレーションの連鎖はベースまで下がり、
      また上がる。
    - **未対応:** フロントエンドの監査ログのページ（F3、`docs/frontend-tasks/rbac-phase-4_JP.md`）。`/profile/me` と
      403 の本文の権限（フェーズ 5）。

78. **RBAC の再設計のフェーズ 5: フロントエンドとの契約**（`plans/rbac-redesign_JP.md` フェーズ 5、§3.9）。
    マイグレーションなし。
    - **`GET /profile/me`**（`MeOut`）に `company`（`{id, name, role, is_active}`、事務所のあるマネージャー以外は
      `null`）と `permissions`（アカウントが今持つもの、`Permission` の順: 管理者はすべて、マネージャーは事務所のロール
      のもの、ファンと無効化された事務所のマネージャーはなし）が加わる。`role`、`company_id`、`company_role` は残る。
    - **403 の本文:** 権限がないことによる拒否には `permission` が加わる。ルートの入口
      （`ApiHTTPException(..., permission=)`）が拒否しても、サービスの `authorize` / `authorize_shared`
      （`ForbiddenError(..., permission=)`）が拒否しても付き、エラーハンドラーがどちらからでも写す。入口の拒否は
      `code` `forbidden` を明示するようになった（以前ステータスから付いていたのと同じ値）。`no_company`、
      `company_inactive`、`fan_only_purchase` など他の 403 には付かない。
    - **ドキュメント:** `api-spec.md`（英語版と日本語版）の入口のあるすべてのルートの見出しは、ロールの名前ではなく
      その権限を書く（``🔒 `talent.manage` ``）。認証の凡例はロール → 権限の表を持つ。`database-design.md` §4 の
      ロールの表は、各権限でできることを書いた同じ表と、アカウントの種類だけで決まることに置き換えた。
      `architecture.md` は契約と新しいルートのチェックリストを扱う。
    - **テスト:** `tests/integration/test_api_contract.py`（9 件: ロールごとと無効化された事務所の `/profile/me`。
      入口とサービスからの 403 の本文、他の 403 にはないこと）。`tests/unit/test_route_permissions.py` は仕様書ごと
      （英語版、日本語版）に 2 つの確認を加える: 入口のあるルートの見出しが入口の権限を書いていること、表が
      `app/authz/roles.py` と一致すること。`test_authz.py` は入口と `authorize` の拒否の権限を確認する。ハンドラー、
      `authorize`、プロフィール、見出し、表のセル、ロールの表のミューテーションはどれもテストを失敗させる。
    - 確認: ユニットテスト 878 件と結合テスト 657 件が成功、ruff も問題なし。
    - **再設計はリリースを待つ 2 つの削除を除いて完了した:** `users.is_admin`（M7）と、非推奨の
      `POST /profile/make-admin` / `POST /profile/create-manager`。フロントエンドの作業 F0〜F5 は
      `docs/frontend-tasks/rbac-handoff_JP.md` で引き継ぎ（詳細は `rbac-phase-0_JP.md` 〜 `rbac-phase-5_JP.md`）、
      `i-dolly-frontend` の `feat/rbac-permissions` ブランチで作った（1.6.0 でリリース済み）。任意の F5 も含む:
      `/console/*` の 1 つのコンソールで、旧 URL の `/manager/*` と `/admin/*` はリダイレクトする。

79. **支払いのテストの穴を埋めた: 注文の支払いステータスと PayPal の拒否**（テストのみ）。
    - `GET /payment/status/order/{id}`（`tests/integration/marketplace/test_payment.py`、新規 3 件）: 本物のモック
      ゲートウェイの購入手続きの後、購入者は自分の注文の支払いを読める（200、`success`、税込みの金額）。拒否された購入
      手続きは `failed` と読める。他のファンは 403 ではなく 404 になる。延期の理由（「注文の完全なチェーンが必要」）は
      もう成り立たなかった: `Seed` とカート、購入手続きのルートで数行で作れる。
    - PayPal によるキャプチャの拒否（`tests/integration/marketplace/test_paypal_decline.py`、新規 4 件。
      `events/test_won_ticket_checkout.py`、新規 1 件）。PayPal がそのときに送るレスポンス、つまりキャプチャが
      `DECLINED` の `COMPLETED` の注文を使う。一般販売のチケットはキャンセルされ、席は空いたままで、ファンは買い直せる。
      注文はキャンセルされ、在庫はそのまま、カートは残る。抽選の当選は支払える状態のまま（期限まで席は当選者のもの）で、
      再試行は支払える。2 回目のキャプチャはもう PayPal を呼ばない。支払いステータスのルートは `failed` を返す。
      これらは `bugs_JP.md` #8 が `finalize_paypal_payment` を書き直す前にその動きを固定する。
    - 捕まえたミューテーション: `user_id` の絞り込みを外す、拒否を完了として扱う、拒否された一般販売のチケットを
      キャンセルしない、拒否された抽選の当選をキャンセルする、拒否のときにカートを空にする。
    - 確認: ユニットテストと結合テストのすべてが成功、ruff も問題なし。

80. **他の事務所のレコードは `other_company` で拒否する**（フロントエンドのイベントの分析ページを本物のバックエンドに
    対して動かして見つけた）。`authorize` は、マネージャーが他の事務所（またはプラットフォーム）のリソースに触れると、
    その人が*持っている* `permission` 付きの `forbidden` で拒否していた。フロントエンドは `permission` を足りない権限と
    読むので、オーナーに「“コンソールの閲覧”の権限が必要です」と表示していた。この拒否は `permission` のない 403
    `other_company` になった。`forbidden` + `permission` は足りない権限だけを意味する（`api-spec_JP.md` §0、
    `rbac-handoff_JP.md` §4）。
    - テスト: `test_authz.py`（他の事務所とプラットフォームのリソース: `other_company` で権限なし。足りない権限は
      引き続き示す）、`test_api_contract.py`（HTTP での本文）。権限を再び付けても、`forbidden` に戻しても、それぞれ
      2 件のテストが失敗する。
    - 確認: ユニットテスト 879 件と結合テストすべてが成功、ruff も問題なし。

81. **分析パイプラインと未払いの当選の掃除: 残っていたテストの穴**（テストのみ。項目 69 と 71 の見直し）。
    - `tests/integration/test_analytics.py`（8 件追加）: モックで支払った当選は `lottery` の `ticket.paid` を 1 つ書き、
      拒否されたものは書かない。モックで拒否された注文は `order.confirmed` を書かない。HTTP のレポートは日付と販売方法の
      順に各行を返し、当選率と支払い率（小数 4 桁に丸める）を付ける。ビューアーは読め、無効化された事務所の
      マネージャーは `company_inactive`。ETL の 1 回の実行はバッチの上限で止まり、次の実行が残りを処理する。拒否された
      抽選（応募がまだ開いている）は `lottery.entry_decided` を書かない。ETL のタスクはセッションを閉じる。
    - `tests/integration/events/test_lottery_expiry_sweep.py`（4 件追加）: 1 回の実行は期限の古い順にバッチの大きさまで
      処理し、次の実行が残りを処理する。キャッシュの失敗で掃除は止まらない。1 回の実行で触れたすべての公演の
      キャッシュを消す。期限切れになった当選は `ticket.paid` を生まない。
    - 捕まえたミューテーション（12）: 拒否された注文や当選でのイベントの書き込み、モックの当選でのイベントの欠落、率の
      丸め、日付の順、ETL のバッチの上限、抽選の期間のチェック、タスクの `close()`、掃除の順と上限、キャッシュの
      エラーのガード、1 つの公演だけを消すこと。
    - 確認: ユニットテスト 878 件と結合テスト 677 件が成功、ruff も問題なし。
82. **お金は円の整数**（`plans/integer-yen_JP.md`。`bugs_JP.md` の #44 と「お金を `float` で扱っている」コードスメルを
    修正）。
    - 3 つのマイグレーション（それぞれ 1 つの関心事）: `7c2e4a9d1b30` は `products.price`、`cart.price`、
      `orders_items.price`、`ticket_types.price` を `INTEGER` に、`cart.total_price` と `orders.total_price` を `BIGINT` に
      し、小数の値は `NUMERIC` 経由で四捨五入する。`8d3f5b0e2c41` は `orders_items.line_total`（行ごとに請求した金額）を
      追加し、各注文の明細が合計と一致するようにバックフィルする。`9e4a6c1f3d52` は `products.price` を `NOT NULL` にし、
      `CHECK (price > 0)` を付ける。デプロイ前に本番で計画の事前チェックを実行すること。
    - `with_tax` は整数の演算（`(amount * 110 + 50) // 100`）で、以前の float の式とすべての価格で同じ結果になり
      （¥200,000 までのすべての価格で確認）、フロントエンドとも同じになる。
    - API は円の整数だけを受け付ける: `price` は `int`（商品は 0 より大きく、券種は 0 以上、どちらも最大
      `MAX_PRICE_YEN`、¥10,000,000）。`1000.0` は受け付け、`1000.5` は 422。レスポンスの金額は JSON の整数。注文の明細に
      `line_total` が加わり、マネージャーの `company_total` と商品の売上の `line_total` はそこから集計する。
    - 価格の `round(x, 2)` での比較と、監査ログの `Decimal` の変換はなくなった。
    - テスト: `tests/unit/test_money.py`（フロントエンドと共有する `with_tax` の表、同等性のチェック、円の整数の検証、
      整数の JSON）、`tests/integration/marketplace/test_integer_yen.py`（2 x ¥15 が注文、決済、明細、マネージャーの
      ページ、商品の売上、ファンの注文のすべてで ¥33、小数の価格は 422、整数の JSON）、マイグレーションのテスト
      （四捨五入、明細のバックフィル、列の型、ダウングレード）。
    - 捕まえたミューテーション: `price * quantity` での集計に戻すこと、`float` の価格を受け付けること。
    - 確認: ユニットテスト 900 件と結合テスト 681 件が成功、ruff も問題なし。
83. **API スキーマをコミットし、検査する**（フロントエンドの `docs/plans/typescript_JP.md` のフェーズ 3。フロントエンドは
    ここから型を生成する）。
    - リポジトリのルートの `openapi.json` を `make openapi`（`scripts/export_openapi.py`）で書き出すので、API の変更が
      PR の差分に現れる。スキーマにはバージョンが入っているので、リリースのときにも書き直す。
    - `response_model` のなかった 6 つのルートにモデルを付けた: ログイン（`AccessTokenRead`）、リフレッシュとパスワードの
      変更（`SessionRenewedRead`）、カートへの追加（`CartRead`）、配送のステータスの 2 つのルート
      （`ShippingStatusRead`）。返す JSON は変わらない。`api-spec_JP.md` は、ログインがリフレッシュトークンをボディで返すと
      誤って書いていた。
    - すべてのスキーマが `ApiModel` を継承し、既定値のあるレスポンスのフィールドを必須にする。スキーマではレスポンスモデル
      27 個が変わり、リクエストモデルは変わらない。
    - テスト: `tests/unit/test_openapi.py`（ファイルがアプリと一致すること、すべてのルートにレスポンスモデルがあること、
      レスポンスのすべてのフィールドが必須であること、リクエストの既定値は省略可能のままであること）、
      `tests/integration/test_response_shapes.py`（6 つのルートの正確なフィールド）。
    - 捕まえたミューテーション: ファイルを書き直さずに `line_total` の名前を変えること、`response_model` を外すこと、
      `ApiModel` の設定を切ること、レスポンスモデルを素の `BaseModel` にすること。
    - 確認: ユニットテスト 1088 件と結合テスト 684 件が成功、ruff も問題なし。
    - 制限: フロントエンドの型を生成し直していないバックエンドの変更を止めるものはない。異なるときは、フロントエンドの
      CI が警告を出す。
84. **終わった公演と、古くならないデモ**（`plans/concert-dates_JP.md`。`bugs_JP.md` の #46 と #47 を修正）。
    - `Concert.is_open_for_sales`: キャンセルでも終了でもなく、まだ始まっていないこと。チケットの購入、抽選の応募、抽選
      （開始時と、タスクの中でもう一度）、当選の支払い、PayPal のキャプチャで確認する。キャプチャではお金が動く前に
      支払いを失敗にする。
    - `complete_past_concerts`（Beat、10 分ごと）: 開演の 6 時間後に、1 つの `UPDATE` で終了にする。
    - `schedule_demo_shows`（Beat、1 時間ごと、`DEMO_AUTO_SCHEDULE` が有効なときだけ）: シードした事務所の一般販売のある
      公演が終わると、同じタイトルの新しい公演を 5〜10 週間先に追加する。古い公演には触れない。アドバイザリーロックに
      より、2 つの実行が二重に追加することはない。
    - テスト: `test_closed_concerts.py`（古いコードで 21 件失敗）、`test_complete_past_concerts.py`、
      `test_demo_schedule.py`。最後のものは、それぞれのシードスクリプトの後の 1 年間、毎日両方のジョブを実行する。
      捕まえたミューテーション: アドバイザリーロックを外すこと。
    - 確認: ユニットテスト 1088 件と結合テスト 730 件が成功、ruff も問題なし。フロントエンドの実際のバックエンドでの e2e も
      成功し、両方のジョブを実際のワーカーで実行した。本番のサイトと同じ日付のデータベースでのリハーサル: 8 公演が終了、
      新しい公演が 5 つ、ほかのテーブルに変更なし。
    - 制限: 公演をキャンセルしても、売れたチケットは返金されない。開演までに誰も抽選しなかった抽選はもう実行できず、
      応募は `pending` のまま残る。
85. **PayPal の決済は PayPal 自身の答えで決着する**（`plans/paypal-reconciliation_JP.md`。`bugs_JP.md` の #8 と #30 を
    修正）。
    - `PaypalCaptureService`: **claim**（ロック、チェック、席や在庫の確保、`payment.capture_started_at` の設定、コミット）、
      トランザクションを開かずに PayPal に **ask**、一度だけ **settle**。`PaymentService.finalize_paypal_payment` を置き
      換えた。`PaymentGoods` は決済の対象（チケット、または注文の商品）を表す。
    - 決済は確実な答えがあったときにだけ終わる。答えがなければ `pending` のまま確保を続け、`reconcile` が注文を照会する。
      Webhook と、`reconcile_paypal_payments`（ワーカーの Beat、5 分ごと、最大 10 件）がこれを呼ぶ。PayPal が一度も
      キャプチャしなかった決済は 1 時間で諦める。
    - キャンセル、再度の購入手続き、未払いの当選のスイープは、処理中の決済に触れない（409 `payment_in_progress`、または
      スキップ）。
    - 購入手続きは先にチェックし、ロックなしで PayPal の注文を作り、もう一度ロックしてチェックする。リクエスト ID は
      冪等性キーと金額なので、カートを変えてから再試行しても、古い価格の古い注文は返ってこない。
    - テスト: 自分の帳簿を持つ偽の PayPal を使う `test_paypal_reconciliation.py` と、4 つの地点でプロセスを止め、ランダムな
      順序のイベントを実行してから両側を比べる `test_paypal_crashes.py`。サービスに 18 個のミューテーションを入れ、すべて
      捕まえた。
    - 確認: ユニットテスト 1,089 件と結合テスト 861 件が成功、ruff も問題なし。フロントエンドのモックを使った e2e も
      成功。**ローカル環境から本物の PayPal サンドボックスに対して実行した**（2027-01-02、`it-test-cases_JP.md` §2）:
      支払い、キャンセル、拒否と、答えが失われる 2 つのケース。後者は定期ジョブが二重に課金せずに決着させた。
      **まだ確認していないもの**: 本物の Webhook の配信と、デプロイしたワーカーでのジョブ。
    - 制限: 返金はない。すでに終わった決済に対して課金された場合は、手動で返金できるように、キャプチャ ID をエラーとして
      ログに出す。ワーカーは 1 つのキューのタスクを 1 つずつ実行するので、メールが大量にたまるとジョブが遅れる:
      ローカルでは1,500 件を超えるメールで 8 分遅れた。決済が `pending` のままの時間が延びるだけである。
86. **応募の多い抽選が遅くなくなった**（`bugs_JP.md` の #24 を修正）。
    - `draw_lottery` はファンの順位を辞書で調べ、各ラウンドの前に応募をキャンペーンと順位で分ける。以前は、応募ごとに
      すべての希望を、ラウンドごとにすべての応募を探していた。
    - すでに当選したファンは、グループを作るときではなく、ラウンドの抽選のときに除く。希望順位のない応募があれば、
      これまでどおり、何も保存せずに抽選を止める。
    - テスト: `TestDrawCost` は時間を測る代わりに読んだ行の数を数え、`TestDrawOutcome` は誰が当選するかを確認する。
      モックの行で、ファン 1,600 人、3 券種の抽選が 3.0 秒から 0.4 秒になった。

## 5. 意図的に延期したもの — 次のフェーズで、忘れてはいない

- ~~**グループ／アイドルの CRUD の成功の経路の結合テストのカバレッジ**~~ — **完了**:
  `tests/integration/talent/test_idol_group_management.py` が、所有者のマネージャーと管理者による実際の HTTP での作成／
  更新／論理削除／再有効化／画像のアップロード、事務所をまたぐ 403、参照の検証（他の事務所のグループ、無効化された
  グループ、未知のカラー）をカバーしている。
- ~~**`/payment/status/order/{id}` の見つかった場合**~~ — **完了**（§4 項目 79）: 購入者は自分の注文の支払いを読め
  （200、成功したものと拒否されたもの）、他のファンは 404 になる。これがクエリの `user_id` の絞り込みを証明する。
- ~~**購入の並行性／ロックの経路のユニットテスト**~~ — **一部完了**。ユニットテストではなく、稼働中の Postgres に
  対する本物の結合テストとして。これはこの種類のバグにとってより強い証明の形である（§4 の項目 1 のリグレッションの
  記述を参照 — そのバグは目視では見えず、本当の並行トランザクションの下でしか表面化しなかった）。
  `order_service.checkout` と `lottery_draw_service.draw_lottery`（項目 8）は今カバーされている —
  `tests/integration/marketplace/test_orders_concurrency.py`、`tests/integration/events/test_lottery_concurrency.py`、
  そして `tests/integration/events/test_ticket_checkout_concurrency.py` の `ticket_service.checkout_ticket`（最後の席は
  一度だけ売れる、二重送信、1 つの公演の 2 つのティアを同時に、同じ冪等性キーを 2 回）と、
  `tests/integration/events/test_won_ticket_checkout.py` の `ticket_service.checkout_won_ticket`（支払いを二重送信した
  当選者は一度だけ支払う、同じ冪等性キーを 2 回、期限後の並行した試行でも席はちょうど一度だけ解放される）。
- **支払いの失敗の処理** — **一部完了**（§4 項目 79）。モックゲートウェイの拒否の経路（`simulate_succ=false`）は
  ずっと動いており、テストもある。PayPal がレスポンスまたは HTTP エラー（422 `INSTRUMENT_DECLINED`、項目 85）で
  キャプチャを拒否する場合は、一般販売のチケット、注文、抽選の当選について HTTP + Postgres で結合テストしている。
  本物のサンドボックスに拒否された注文（PayPal の `PayPal-Mock-Response` ヘッダーでシミュレート）は、2027-01-02 に
  手動で確認した。
- ~~**一般販売／「予約」（抽選なし）の購入フロー**~~ — **完了**: `TicketService.checkout_ticket`
  （`POST /tickets/checkout`）が本当の一般販売の購入経路である — `ticket_types.sale_method == 'direct'`、open な
  `DirectSaleCampaign` の期間、残りの在庫、そして抽選の経路が使うのと同じ「1 公演に有効なチケット 1 枚」／「未解決の
  抽選の状況」のゲートをチェックし、`checkout_won_ticket` と同じ方法でロックして支払う。`add_ticket`（管理者専用の
  手動発行、`POST /tickets/add`）は別の暫定措置のまま。抽選は自分でチケットを挿入し、それを通らない。
- ~~**抽選ジョブの実際の実行方式**~~ — **完了**: Celery Beat のスケジュールではなく、マネージャーが実行する。実行の
  エンドポイントが、抽選を実行する Celery タスクをキューに入れる（§8）。
- ~~**支払われなかった抽選当選チケットの失効を掃除するジョブがない**~~ — **完了**（§4 項目 69）。`database-design_JP.md` §5.2 のシーケンス図で
  設計されているが、作っていない。今日これが遅延的にでも発見される唯一の場所
  （`PaymentService.finalize_paypal_payment`）は、そこへの狭い経路の 1 つしかカバーしない。新しい購入／抽選の並行性の
  テストで明示的にスコープ外にしている理由を含む全体の記述: §8 の「既知の制限事項」の注記。
- 「そのティアにまだ順位を付けていないので、この抽選には応募できません」に対する **UI のメッセージ** — 応募は
  サーバー側で正しく拒否されるが、クライアント向けの促しは設計されていない。
- **`idols.real_name`** — 意図的にモデル化していない。
- ~~**ETL／データパイプライン**~~ — 下の設計どおり**完了**（§4 項目 71）。アーキテクチャと並ぶ、プロジェクトの概要のもう 1 つの主要な目標で、当時は未着手。自然な
  発生源のイベント（チケットの購入、抽選の応募 + 抽選結果、決済の Webhook、発送ステータスの変化）は、将来のジョブが
  OLTP のテーブルをかき集めたり `updated_at` をポーリングしたりするのではなく、ビジネスの書き込みと同じ
  トランザクションで書き込まれるアウトボックス／イベントのテーブル（`domain_events`: type、payload、occurred_at、
  処理済みフラグ）に送るのがおそらくよい。下流の形の候補: 分析に向いたファクトテーブル（`fact_sales_by_concert`、
  `fact_lottery_conversion`、`fact_fan_activity`）への定期的な変換で、同じ Postgres インスタンスの別のスキーマか、
  スコープが広がれば本物のデータウェアハウスに置く。OLTP の形がさらに固まる前にファクトテーブルを設計しないこと —
  `lottery_entries.source_order_item_id` が削除された（`database-design_JP.md` §3.13）ことで、抽選の応募はもう購入の
  文脈を持たず、これは作った後ではなく作る前に解決する価値がある。
- **商品の「パーソナリティ」** — 概要の 3 つ目の目標（文言の語り口、アイドル／ファンダム特有の味付け、`/docs` の
  ブランディング、エラーメッセージ、メールのテンプレート）。`idol_colors` のパステルのパレットはその種の 1 つで、
  もう 1 つは FAQ アシスタントの語り口（「明るく、遊び心があってかわいらしく」、事実は正確に述べる）で、開発者が
  `faq_answer_service.SYSTEM_PROMPT` で選んだ。それ以外は何も設計されていない。推測で細部を作り出さないこと —
  次の計画の話し合いで挙げること。
- **`schema.sql`** — `database-design_JP.md` 全体で存在するかのように引用されているが、存在しない（上の §1）。稼働中の
  マイグレーション／モデルから生成するか、引用をやめて、マイグレーション自体を参照用の DDL として扱うこと。
- **すべての商品は所有者を持たなければならない（`album_details` または `merch_details` の行を持つ）— 提案済みだが
  未設計。** 今日、所有者のない商品は完全に正当な状態である（`database-design_JP.md` §3.15/§6）— それを強制したり
  挙げたりするものは何もなく、それが項目 14 のバグを存在させた。所有者を *必須* にするのはバグ修正ではなくポリシーの
  変更であり、商品の作成が意図的に 2 段階（まず素の `Product`、その後に所有者の行）であることと衝突する — 作成時に
  それを強制するには、アトミックな作成フローか、コミット時にチェックされる `DEFERRABLE` 制約のどちらかが必要になる。
  より穏やかな代替案: `products.status`（`draft`/`published`）によるゲート、または DB レベルの強制なしの定期的な監査
  クエリ。これもまだ決まっていない: これはすべての商品に適用されるのか、それとも一部のグッズは意図的に所有者なしの
  ままにすべきか？ **項目 73 で一部に答えが出た:** 所有者なしは正当な状態のままだが、プラットフォームのもの（管理は
  管理者だけ）で、マネージャーはもう作れない。すべての商品に所有者を必須にするかは、まだ未解決。

## 6. 推奨する次のステップ（順番に）

1. ~~稼働中の Postgres/Redis に対する本物の `alembic upgrade head` + エンドポイントのスモークテスト~~ — **完了**:
   Render + Supabase にデプロイ済みで、CI が Postgres に対してマイグレーション + スイート全体を実行する（§3）。
2. ~~抽選ジョブや一般販売の購入フローをその上に作る前に、購入／チケットの在庫の競合を修正する~~ — **完了**。§4 の
   項目 1 を参照。
3. ~~並行性のガードを最初から設計に組み込んで、抽選ジョブ（§5/§8）を作る~~ — **完了**。§8 を参照。
4. ~~サービス層で欠けていた *主要な* ファンのみ購入可能のチェックを埋める~~ — **修正済み**。
   `cart_service.add_to_cart`、`order_service.checkout`、`ticket_service.checkout_ticket` はそれぞれ、他のことをする前に
   購入者の `role == "fan"` をチェックし、`FanOnlyPurchaseError`（既存の DB トリガーの保険の例外で、新しいものを追加
   するのではなく再利用した）を送出する。`lottery_entry_service.apply_to_lottery`/`apply_to_lotteries` は同じチェックを
   行うが `ForbiddenError` を送出し、`ticket_service.add_ticket`（管理者の手動発行）は *受取人* がファンであることを
   チェックして `ForbiddenError` を送出する。

## 7. PayPal ゲートウェイの統合 — 実装済み、一部検証済み

**モックゲートウェイの設計が解決していなかった中心的な問題**: モックゲートウェイは `simulate_succ` フラグで成功／
失敗を同期的に決着させる。PayPal はそのようには動けない — 非同期の 3 段階の受け渡し（注文の作成 → 購入者の承認 →
サーバーによるキャプチャ）に加えて、キャプチャの呼び出しの前に、後に、あるいはその代わりに、ときには複数回届く
Webhook がある。`PaypalCaptureService`（§4 項目 85）で解決した: キャプチャのエンドポイント、Webhook、定期ジョブの
すべてが、同じ claim → ask → settle の手順を通る。すでに決着した決済に対して再実行しても何も起きない。決済自体の状態が
冪等性の仕組みであり、別のイベント ID のテーブルではない。

**出荷したもの**:
1. `app/config/settings.py`: `PAYPAL_CLIENT_ID`/`SECRET`、`PAYPAL_MODE`、`PAYPAL_WEBHOOK_ID`。`httpx` 以外に新しい
   依存関係はない。
2. `app/utils/paypal_client.py`: `get_access_token()`（OAuth2 のクライアントクレデンシャル、プロセス内でキャッシュ）、
   `create_order()`、`capture_order()`、`get_order()`、`verify_webhook_signature()`（証明書チェーンの検証を実装し直すのではなく、
   PayPal 自身の verify-webhook-signature エンドポイントに送り返す）、`extract_approval_url()`。
3. マイグレーションで `payment_gateway_enum` に `'paypal'` を、`payment.pg_approval_url` を追加する。
4. スキーマの `PaymentGateway.paypal` と `PaymentResponse.pg_approval_url`。
5. `order_service.checkout()`/`ticket_service.checkout_ticket()` の `paypal` の分岐は、ロックを持たずに `create_order()` を
   呼び、それから Order/Ticket の行を pending で作成して `pg_order_id`/`pg_approval_url` を保存する — まだ在庫は減らさない。
   キャプチャは、`capture_order()`（取り消せない外部の副作用 — 後でチェックすると、結果的に処理できない注文について
   PayPal が購入者のお金を取ってしまいうる）を呼ぶ *前に* 在庫／キャパシティを確保してコミットする。2 つの
   エンドポイント: `POST /payment/paypal/capture/{pg_order_id}`（速い経路、認証あり）と `POST /payment/paypal/webhook`
   （突き合わせ、署名で検証、認証なし）。フロントエンドは完全に作られている: `PaypalReturnPage.vue` がクエリ文字列から
   トークンを読み、キャプチャのエンドポイントを呼び、本物の確認の UI を表示する。`PaypalCancelPage.vue` がキャンセルの
   リダイレクトを扱う。フロントエンド向けの流れの全体は `docs/api-spec_JP.md` §6 を参照。

**元の計画からの逸脱**: 予定していた `processed_webhook_events` テーブル（PayPal のイベント ID をキーにした冪等性）は
取りやめた — 決済の行ロックの下で claim と settle を行うので、どの呼び出し元が先に到達しても、Webhook が何回再配信
されても、維持すべき 2 つ目のテーブルなしに冪等になる。

**検証済み**: 本物の PayPal Sandbox でのチケットの購入をエンドツーエンドで（注文の作成 → 承認 → キャプチャ →
`Payment`/`Ticket` が success/paid に変わる）、ローカルとデプロイ済みの Render アプリの両方で確認した（そのため、
`PAYPAL_MODE`/`FRONTEND_BASE_URL`/CORS もそこで正しく組み込まれている）。
~~注文のフロー（マーケットプレイス）の購入は、本物の PayPal に対してエンドツーエンドで実行していない~~ — **完了**:
チケットのフローと同じ方法で、本物の PayPal Sandbox に対して、同じ注文の作成 → 承認 → キャプチャ →
`Payment`/`Order` の成功の流れで実行した。どちらも項目 85 より前の実行である。書き直したキャプチャは、
2027-01-02 に、ローカル環境からのみサンドボックスに対して実行した。

**まだ検証していない — 既知の制限事項**:
- Webhook の経路は本物の配信もシミュレートされた配信も一度も受け取ったことがない — 本物の ngrok のトンネルでも
  PayPal 自身のシミュレーターでも、受信したリクエストはゼロで、これはハンドラーの確認されたバグというより、
  トンネルとしてフラグの付いたドメインへの配信を PayPal が黙って落とすという既知のパターンと一致する。ハンドラーの
  コードが悪いと判断する前に、ngrok の代わりに `cloudflared` を試すこと。
- 放置された PayPal の購入手続きを掃除する処理がない — 承認もキャンセルもされなかった `pending` の注文／チケットは
  いつまでも `pending` のまま残る。在庫が誤って確保されることはない（一度も減らされていない）が、行は残り続ける。
  これに失効のジョブが必要かどうかはまだ未解決。

## 8. マネージャーが実行する抽選ジョブ — 実装済み

`PUT /concerts/lottery-draw/{id}`（`app/router/events/concert.py`）は `app.tasks.lottery.draw_lottery`
（`app/tasks/lottery.py`、`celery_app` の `include` のリストに登録済み）をキューに入れ、それが
`LotteryDrawService.draw_lottery`（`app/services/events/lottery_draw_service.py`）を呼ぶ。

**実行方式: 事務所のマネージャー（または管理者）が HTTP の操作で抽選を実行する**。自分の事務所の公演にスコープ
される — `lottery_campaigns.draw_at` に対する Celery Beat の cron ではない。これはプロジェクトの他の部分が使っている
のと同じ RBAC／事務所スコープの話を広げるものであり、在庫を確保するものについて、無人の予定されたジョブではなく、
責任を持つ人間の操作を与える。`draw_at` はファン向けの予定時刻としてスキーマに残る — それが抽選が実際に実行される
瞬間である必要はない。

**実行のエンドポイントは、アルゴリズムをインラインで実行するのではなく Celery タスクをキューに入れる** — 抽選は
公演のすべてのキャンペーン／応募／希望／券種の行に触れるので、リクエスト／レスポンスのサイクルには収まらない。
ルーターは同期的で小さいままにする: 公演が存在することとマネージャーの事務所スコープをチェックし、
`lottery_draw_triggered` 通知を送り、タスクを送り出し、「scheduled」のメッセージとともに `200` を返す。「受付が終了した
open なキャンペーンがあるか」のチェックはタスクの中で実行されるので、その失敗は HTTP のエラーではなく
`lottery_draw_failed` として表に出る。タスクは（FastAPI のリクエストスコープの `get_db` ではなく）
`app.db.session.session()` で自分の DB セッションを開き、抽選のアルゴリズムを直接呼ぶ。実行の粒度はキャンペーン
ごとではなく公演ごとである — `database-design_JP.md` §5.2 の順位の繰り下げには、1 つの公演のすべてのティアの
キャンペーンをまとめて抽選する必要があり、そうでないとファンの「1 公演に最大 1 枚」の保証が壊れる。

**RBAC**: 公演は `company_id` を直接持つので、`authorize(current_user, Permission.lottery_draw, concert.company_id)`。
抽選が要求されたときと、タスクの実行時にもう一度確認する。

**並行性のガード**: 公演の対象となるすべての `ticket_types` の行、その下の `lottery_campaigns` の行、それらの
`pending` の `lottery_entries` に対する `with_for_update()`。明示的なロックの順序はない — 今日安全なのは、1 回の抽選の
すべてのロックがその 1 つの公演自身の行にスコープされているからにすぎず、2 つの同時の抽選がデッドロックする形で
部分的に重なることはない。そのスコープの前提が変わることがあれば、明示的な順序を付ける価値がある。対象になるのは
`status='open'` のキャンペーンだけなので、エンドポイントは自己冪等になる — ダブルクリックや 2 人のマネージャーの
間の競合では、2 回目の呼び出しは open なものを何も見つけない。

**アルゴリズム**（`database-design_JP.md` §5.2 のシーケンス図に対応）: 対象のキャンペーンのいずれかで受付が終了して
いなければ拒否する。次に `rank = 1, 2, 3, ...` について、今回の実行でこの公演の他のティアでまだ当選していない
ユーザーがこの順位を付けた、すべてのティアの `pending` の応募を集め、各ティアの残りのキャパシティまで当選者を
サンプリングし、それらを `won` にして `Ticket(status='pending_payment')` を挿入し `sold_quantity` を増やす。最後の
順位の後、まだ `pending` のすべての応募は `lost` になる。処理したキャンペーンを `drawn` にする。最後に一度だけ
コミットする。

**乱数**: デフォルトの `random` モジュールや `ORDER BY random()` ではなく、`secrets.SystemRandom().sample(candidates,
k)`。ビジネスルール（購入による倍率なし、すべてのファンがちょうど 1 回のチャンスを得る）がすでに方法を一様な
サンプリングに決めている — 正しくする価値があるのはその源である: `random` の Mersenne-Twister の PRNG は統計的には
一様だが暗号学的に安全ではなく、`secrets.SystemRandom()` は OS の CSPRNG に裏付けられ、そのまま置き換えられる。
順位やティアをまたいだ除外の管理は本質的に手続き的なので、サンプリングは SQL ではなく Python で実行する。

**通知**: `draw_lottery` は `lottery_result`（すべての当選者と落選者）と、当選者だけには
`lottery_payment_reminder`（抽選時に一度だけ発火し、後のスケジュールではない）を、抽選自体と同じトランザクションの
中で書き込む — 同じデータベースへの安い挿入なので、抽選のコミットに結びつけても何のコストもかからず、アトミック性が
得られる。当落は **アプリ内通知だけで、メールはない**: `draw_lottery` は以前、応募ごとに `celery_app.send_task` で
`LOTTERY_WON`/`LOTTERY_LOST` のメールも送っていたが、シードのファンの実際のメールアドレス（ローカル開発の早期
リターンではなく Resend）に対して抽選のフローをテストしても、抽選のたびに本物の受信箱に大量のメールが届かない
ように削除した。テンプレート自体も、組み込みを外しただけでなく `EmailTemplate` から削除した。当選したチケットが
実際に支払われたとき（`PaymentService.finalize_paypal_payment`）の `lottery_payment_confirmation` については引き続き
メールが発火する — 決済の成功とチケットの確定はメールに値するイベントのままで、抽選ごとの当落はそうではない。
再現可能／監査可能な抽選（順位ごとにシード + 候補のスナップショットをログに出す）も検討したが、意図的に作らなかった
— このプロジェクトのスコープの中に、異議申し立てのプロセスをモデル化するものは何もない。

別の `lottery_draw_triggered` 通知は、より早く、このトランザクションの完全に外で発火する — ルーターから、
マネージャー／管理者が抽選を押した瞬間に（`ConcertService.notify_managers_of_draw_trigger`、§2 の通知の項目）、上の
Celery タスクが実行されるより前に。それは事務所のすべてのマネージャーに、抽選が今進行中であることを伝える。

その後タスク自体が送出した場合 — 受付がまだ終わっていないというチェック、ダブルクリックによる終了済みキャンペーンの
競合、本当のバグ — `draw_lottery_task`（`app/tasks/lottery.py`）がそれを捕捉し、ロールバックし、公演を検索し直し
（`draw_lottery` の中のローカルな `Concert` オブジェクトは送出した時点でなくなっている）、同じ対象への
`lottery_draw_failed` 通知のために `ConcertService.notify_managers_of_draw_failure` を呼び、その後元の例外をそのまま
再送出する — そのため、失敗の通知と Celery 自身の `FAILURE` のタスクの状態は両方とも起き、どちらかがもう一方を
置き換えることはない。正常な経路では、`draw_lottery_task` が、抽選のコミットの後に
`ConcertService.notify_managers_of_draw_completion`（`lottery_draw_completed`）も、ベストエフォートの手順として呼ぶ
（項目 57）— そのため、抽選が終わったときに
公演の編集ページを見ていなかったマネージャーも、抽選が始まったことや失敗したことだけでなく、実際に完了したという
永続的な記録を持てる。3 つのマネージャー向けの通知（`lottery_draw_triggered`/`lottery_draw_failed`/
`lottery_draw_completed`）はすべて `concert_id` だけを持ち — 当選者ごとの詳細は持たない — 実際の結果は
`GET /lottery_entries/concert/{concert_id}/results`（`api-spec_JP.md` の Lottery Entries）で、決着したすべての応募を、
当選者のメールアドレスとそのチケットの支払い状況／期限とともに返すマネージャー向けのエンドポイントである。

`draw_lottery_task` の Celery の戻り値も、生の `LotteryResult` ではなく `.model_dump(mode="json")` でシリアライズして
いる — そのモデルは JSON でシリアライズできなかったので、抽選自体はすでに正常にコミットされていたのに、Celery の
kombu のエンコーダーが送出してタスクを `FAILURE` として記録していた。本物のワーカーのログから捕まえ、タスクを直接
呼んでその戻り値を `kombu.utils.json.dumps` でエンコードすることで再現し、修正し、同じ方法で再検証した。これとは
別に、`LotteryEntry.drawn_at` — `LotteryEntryRead` で公開され、上の結果のエンドポイントで使われる本物のカラム — は、
実際には `draw_lottery` によって一度も設定されていなかった（`LotteryCampaign.draw_at` だけが設定されていた）。
そのエンドポイントを作っているときに見つけ、各ステータスの変更とあわせて `entry.drawn_at`/`candidate.drawn_at` を
設定することで修正した。

**配置**: `lottery_campaign_service.py` に組み込むのではなく、`app/services/events/lottery_draw_service.py`。抽選は、
素のキャンペーンの CRUD とは意味のある形で異なる関心事（`LotteryCampaign`/`LotteryEntry`/`LotteryPreference`/
`TicketType`/`Ticket` に触れる）である。

**未解決の問い**: エンドポイントは受付が終了していることだけをゲートにすべきか（マネージャーがタイミングについて
完全な裁量を持つ）、それとも `now() >= draw_at` も必須にすべきか（実行が完全な裁量ではなく「確認」になる）？ 前者に
傾いている。スキーマの話の中で `draw_at` が意味するものが変わるので、ここで推測で決めてはいない。

**検証**: 実装済みで、ユニット／結合テスト済み。特に並行性のガード（上で述べた `with_for_update()` のロック）は今、
本物の稼働中の Postgres に対して確認されている — `tests/integration/events/test_lottery_concurrency.py` は同じ公演に
対して 2 つの同時の `draw_lottery` の呼び出しを競合させ、ちょうど 1 つが勝ち、負けたほうは open なキャンペーンが
残っていないことを正しく見つけ、`sold_quantity`／チケット／当選した応募の数が一貫したままであることを確認する
（§4 の項目 1 のリグレッションの記述に全体の文脈がある — その同じテストを書く取り組みが、購入の別の場所で本当の
売り越しのバグを捕まえた）。まだ未解決: 多数のファンによる完全な抽選（その競合テストが投入するティアごと 3 人の
候補より多い）は、稼働中の Postgres に対して試していない。

**既知の制限事項 — 支払われなかったチケットの失効を掃除するジョブがない**（解決済み: §4 項目 69）（`database-design_JP.md` §5.2 の
シーケンス図の「支払われなかったチケットの失効を掃除するジョブ」）: 抽選に当選したのに `tickets.payment_deadline_at`
までに支払わなかったファンの枠は、永久に確保されたままにならないよう解放されるべきである
（`tickets.status='expired'`、`ticket_types.sold_quantity -= 1`、任意で落選者の中から再抽選）。今日これがチェック
される唯一の場所は `PaymentService.finalize_paypal_payment` の遅延的な発見（そのコメント自身が「no sweep job exists
yet ... so this is the one place that does it」と言っている）で — それは、誰かがたまたまそのチケットについてその
特定の PayPal の確定の経路を叩いたときにしか発火しない。他に `payment_deadline_at` を読むものは何もない。作って
おらず、どこにも予定されていない — §5 の延期のリストを参照。**項目 1 の修正とあわせて追加した並行性のテストからは
除外している**（`test_orders_concurrency.py`、`test_lottery_concurrency.py`）: それらは `order_service.checkout` と
`draw_lottery` という、どちらも本物のコードの経路を競合させる — まだ存在しない掃除のジョブには、競合させるものが
何もない。
