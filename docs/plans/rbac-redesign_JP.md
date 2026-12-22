# 再設計プラン: 認可（ロール、事務所のロール、権限、招待）

[English](rbac-redesign.md) | 日本語

**ステータス:** v3（2026-12-08）。フェーズ 0〜5 は作った（`project_status_JP.md` §4 項目 73〜78）: バックエンドは、
どちらもリリースを待つ M7 と 2 つの非推奨ルートの削除を除いて完了した。F0〜F5（フロントエンド）は `i-dolly-frontend` の
`feat/rbac-permissions` ブランチで作った（まだマージしていない）。このプランと違う点は §5 に書いた。
v2 でプロダクトの決定（§2.1）と v1 をコードと照らし合わせたレビューによる修正を反映し、v3 ではフェーズ 0 に
取りかかる際の 2 回目のレビューで見つかったものを加えた（§9、項目 14〜16）。フェーズ 0 は調査中に見つけた
5 つのバグ（`bugs_JP.md` #39〜#43）を直すもので、再設計より先に単独でリリースする。

このバックエンドと `i-dolly-frontend`（Vue 3 + Pinia）の両方のリポジトリが対象。

## 1. 現状

3 つのロールが 1 つのカラム `users.role`（`fan` / `manager` / `admin`）にあり、マネージャーには
`users.company_id` がある。ルーターは `require_admin` か `require_manager_or_admin`（`app/deps/auth.py`）で
入口を絞り、事務所の確認は各サービスがそれぞれ行う。

### 1.1 確認済みの問題

いずれも `develop` の `81a1172` で確認した。#39 は Postgres に対して実際に動かして、残りはコードと外部キーを
読んで確認した。その後フェーズ 0 を作る中で、v1〜v3 がカスケードとして書いていた #40（項目 2）を訂正した。

1. **事務所が削除されたマネージャーが、すべての事務所の注文と商品を見られる**（`bugs_JP.md` #39）。
   `users.company_id` は `ON DELETE SET NULL` で、ロールは `manager` のまま残る。`_scoped_company_id`
   （`app/router/marketplace/products.py`）と `app/router/marketplace/order.py` のその複製は、マネージャーの
   `None` を管理者の意味の `None`、つまり「すべての事務所」にしてしまう。プローブのテストでは、事務所 A が
   削除される前は事務所 A のマネージャーに事務所 B の注文とアルバムが見えず、削除後は見え、ファンの注文データも
   含まれていた。
2. **事務所の削除が 500 で失敗するか、マネージャーを孤立させる**（#40）。ORM での削除は、データベースに
   カスケードさせる代わりに子の `company_id` を `NULL` にする: 公演、アイドル、グループでは 500（`NOT NULL`）、
   それ以外ではマネージャーの孤立（#39）。外部キーは公演からチケット、決済へカスケードするが、それは ORM を通らない
   削除の場合だけ。
3. **所有者のない商品を、どのマネージャーでも変更できる**（#41）。`ProductService._manager_scope_violation` は、
   商品を所有する事務所がないと「違反なし」を返す。
4. **`users.is_active` がどこでも確認されていない**（#42）。誰かを無効化する手段もない。
5. **どのマネージャーでも、どのチケットでも読める**（#43）。`GET /tickets/{id}` は `admin` と `manager` を
   事務所の確認なしにすべて通す（`app/router/events/ticket.py`）。フロントエンドは呼んでいないが、ルートは
   生きている。

### 1.2 設計上の問題

6. **ロールが粗すぎる。** マネージャーは自分の事務所の中ですべてができるか、何もできないかのどちらか:
   オーナーとスタッフの区別も、読み取り専用のアクセスもなく、事務所に人を加えられるのは管理者だけ。
7. **スコープの確認がコピーされていて、一部はフェイルオープン。** 12 個のサービスがそれぞれ
   `_manager_scope_violation` を持ち、3 つのルーター（`products.py`、`order.py`、`events/ticket.py`）が
   ルーターとサービスの分担（`architecture_JP.md` §2）に反して自分でロールを確認し、5 つの
   `scope_manager_*_page` 関数は `manager` 以外のロールにはページを絞らずに返す。`None` がある場所では
   「事務所なし」、別の場所では「すべての事務所」を意味し、#39 はそこから生じている。
8. **所有者のない商品は、設計上すべての事務所で共有されている。** どのマネージャーでも、所有する事務所のない
   商品の注文を見て発送できる（`test_ownerless_product_order_shippable_by_any_manager` と
   `test_manager_sees_ownerless_product_orders` で固定されている）。その注文の行には購入者の名前とメールが
   含まれる。すべてのマネージャーに開かれ、フロントエンドは使っていない `POST /products/bulk_products` が、
   まさにそういう商品を作る。
9. **アカウント管理がない。** `POST /profile/make-admin` は昇格はできるが降格はできず、昇格したマネージャーは
   `company_id` を持ったままになる。ユーザーの一覧も、無効化も、ロールの変更もなく、そうした変更のときに
   リフレッシュトークンが残る。
10. **監査の記録がない。** 誰が価格を変えたか、抽選を実行したか、誰かを管理者にしたかがわからない。
11. **フロントエンド。** 約 10 個のファイルでロールの文字列を直接比較している。`/admin/*` と `/manager/*` は
    並行する 2 つのページツリー（8 組、管理者側で約 3,200 行。管理者版はマネージャーのページに事務所の選択を
    足したものとして始まり、今では組の間で約 1,800 行違う）。API は権限のデータを送らないので、UI はロールから
    推測している。

## 2. 目標、決定、目標外

**目標:** 「このユーザーは、この事務所のリソースに X をしてよいか」に答える場所を 1 つにすること。事務所内の
ロール。監査の記録付きの、メール招待によるチーム管理。API と同じ答えで UI を動かすこと。すべてのスタッフ用
ルートが権限の確認で守られていることを証明できること。

### 2.1 決定（2026-12-08）

| 質問 | 決定 | このプランへの影響 |
|---|---|---|
| アカウントの種類 `manager` を `staff` に改名するか | **`manager` のまま** | enum の改名もフロントエンドの文字列の変更もなし |
| `viewer` は購入者を見てよいか | **いいえ** | viewer が持たない別の権限 `buyer.read`（§3.3）。フィールドのマスクはしない |
| 1 ユーザー複数事務所にするか | **手間の少ない方: 1 ユーザー 1 事務所** | 所属のテーブルの代わりに `users.company_role` のカラム（§3.2） |
| 人はどうやって事務所に加わるか | **メールでの招待** | `company_invitations` と受諾の流れ（§3.7）。事務所の最初のオーナーも管理者が同じ方法で招待する |

### 2.2 目標外

それぞれ検討したうえで意図的に外した（`CLAUDE.md` §7）:

- **実行時に編集できるロール**（ロール／権限のテーブルと編集 UI）。ロールはそれを強制するコードと一緒に
  変わる。コードに置けば差分でレビューでき、表としてテストできる。
- **Postgres の行レベルセキュリティ。** ルールをこのコードベースの他の部分が使うサービス層の外へ移し、
  プールされた接続にリクエストごとのテナントの `SET` が要る。
- **1 ユーザー複数事務所**（上の決定）。マネージャーを事務所間で移すことも対象外: 外してから招待し直す。
- **すでにアカウントのあるメールへの招待。** v1 の招待は新しいマネージャーのアカウントだけを作る（§3.7）。
- **SSO、二要素認証。**
- **管理者とマネージャーのコンソールの統合**は任意で最後（F5）。RBAC の目標には必要ない。

## 3. 目標のモデル

### 3.1 2 つの軸: アカウントの種類と事務所のロール

- **アカウントの種類**、`users.role`、値は変えない: `fan`、`manager`、`admin`。誰が購入できるかは引き続き
  これで決まる（ファン限定のトリガー、`database-design_JP.md` §4.1 には手を入れない）。
- **事務所のロール**、新しい `users.company_role`: `owner`、`editor`、`viewer`。`company_id` のある `manager`
  にだけ設定する。

管理者は事務所を持たない: どの事務所にも、明示的に選んで操作する。

### 3.2 スキーマ: 新しいテーブルではなく `users` の 2 つのカラム

1 ユーザー 1 事務所なら、所属のテーブルは負担でしかない: リクエストごとの追加のクエリか結合（負荷時に
プールが尽きたのは認証の処理だった、`bugs_JP.md` #38）、移行、そして後で `users.company_id` を消す
マイグレーション。代わりに:

- `users.company_role company_role_enum NULL`（新規）。
- `users.company_id` は残し、外部キーを `ON DELETE RESTRICT` にする: メンバーのいる事務所は削除できないので、
  事務所の削除で #39 の状態になることはもうない。
- 2 つの `CHECK` 制約で、不正な組み合わせを表現できなくする:
  - `(company_id IS NULL) = (company_role IS NULL)`
  - `company_role IS NULL OR role = 'manager'`（昇格した管理者が事務所を持ち続けることはできない）

  スキーマで最初の `CHECK` 制約になる。1 行だけの確認は最も安いガードで、サービス層のルールを好むこの
  コードベースの方針（`database-design_JP.md` §4.1）はテーブルをまたぐ不変条件についてのもので、これは
  当てはまらない。

どちらのカラムも空の `manager`（今の孤立したマネージャー）は制約では許され、認可（§3.5）で拒否される。
いつか 1 ユーザー複数事務所が必要になれば、この 2 つのカラムから移行した所属のテーブルにすればよい。

### 3.3 コードで定義する権限

`app/authz/permissions.py` の 1 つの enum。**事務所**の権限はリソースの事務所に対して確認する。**共有**の
権限は、すべての事務所が使う参照用のテーブル（`database-design_JP.md` §3.5、§3.6、§3.18）で、事務所を
持たない。**プラットフォーム**の権限は管理者だけ。

| 権限 | 種類 | 対象となる今のルート |
|---|---|---|
| `console.read` | 事務所 | `manager-*-page` の読み取り、`/tickets/concert/{id}/sales`、`/products/{id}/sales`、`/analytics/concerts/{id}`: カタログと集計で、購入者のデータはなし |
| `buyer.read` | 事務所 | `/order/manager-orders-page`、`/lottery_entries/campaign/{id}`、`/lottery_entries/concert/{id}/results`、スタッフによる `/tickets/{id}` の読み取り: 購入者が誰かがわかるものすべて |
| `talent.manage` | 事務所 | アイドル、グループ、アイドルのポジション、アイドル／グループの画像 |
| `event.manage` | 事務所 | 公演、出演者、券種、抽選と直販のキャンペーン |
| `lottery.draw` | 事務所 | `PUT /concerts/lottery-draw/{id}` |
| `product.manage` | 事務所 | 商品（`add_with_detail`、更新、画像、有効化、削除）、アルバム／グッズの詳細、アルバムとジャンルの紐付け |
| `order.fulfil` | 事務所 | `PATCH /order/{id}/ship` |
| `members.manage` | 事務所 | 招待とチームの変更（§4、フェーズ 3） |
| `audit.read` | 事務所 | 事務所の監査ログ |
| `lookup.manage` | 共有 | アイドルのカラー、ポジション、ジャンルの作成と更新（今はどのマネージャーでも） |
| `platform.companies` | プラットフォーム | 事務所の CRUD |
| `platform.users` | プラットフォーム | ユーザーの一覧、アカウントの種類、無効化、どの事務所のチームと招待でも |
| `platform.catalog` | プラットフォーム | カテゴリー、会場。カラー、ポジション、ジャンルの削除。所有者のない商品とその注文。`bulk_products` |
| `platform.tickets` | プラットフォーム | 管理者のチケット CRUD（`/tickets/add` など） |
| `platform.orders` | プラットフォーム | `PATCH /order/update_shipping_status/{id}` |

### 3.4 ロール → 権限の表

| 権限 | admin | owner | editor | viewer | fan |
|---|---|---|---|---|---|
| `console.read` | ✅ どの事務所でも | ✅ | ✅ | ✅ | ❌ |
| `buyer.read` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `talent.manage`、`event.manage`、`lottery.draw`、`product.manage`、`order.fulfil` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `lookup.manage` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `members.manage` | ✅ | ✅ | ❌ | ❌ | ❌ |
| `audit.read` | ✅ すべて | ✅ 自分の事務所 | ❌ | ❌ | ❌ |
| `platform.*` | ✅ | ❌ | ❌ | ❌ | ❌ |

`editor` は今のマネージャーができることから、所有者のない商品と `bulk_products`（フェーズ 0.4）を除いた
ものなので、移行（§4、M2）で自分の事務所へのアクセスが変わる人はいない。`owner` は招待、チームの変更、
監査ログを加える。`viewer` はコンソールと売上の数字を見るが、購入者は見ない。ファン側の操作（カート、
チェックアウト、抽選への応募）はアカウントの種類で決まり続ける。

### 3.5 認可のモジュールを 1 つに: `app/authz/`

| ファイル | 中身 |
|---|---|
| `permissions.py` | `Permission` の enum。各メンバーに事務所／共有／プラットフォームの印 |
| `roles.py` | `ROLE_PERMISSIONS: dict[CompanyRole, frozenset[Permission]]`、`ADMIN_PERMISSIONS` |
| `principal.py` | `Principal(user_id, is_admin, company_id, company_role, permissions)`。`Principal.from_user(user)` で `Users` の行から作る: FastAPI を import しないので、Celery の抽選のタスクでも作れる |
| `scope.py` | `CompanyScope`: `AllCompanies`、`OnlyCompany(id)`、`NoCompany`。素の `None` は使わない |
| `ownership.py` | リソースの種類ごとに 1 つの解決関数（`company_of_concert`、`company_of_ticket_type`、`company_of_product` など）。サービスに散らばった `_company_id_for_*` / `_resolve_*` を置き換える |
| `checks.py` | `authorize(principal, permission, company_id)` と `authorize_shared(principal, permission)`、どちらも `ForbiddenError` を投げる。`scope_for(principal, permission, requested_company_id) -> CompanyScope` |
| `deps.py` | FastAPI 側: `get_principal` と、ルートの入口のための `require(permission)` |

`checks.py` が 1 か所で表すルール:

- 管理者はすべての確認を通る。事務所で絞る一覧では、`company_id` を渡さない限り `AllCompanies` になる。
- 事務所のないプリンシパルは `NoCompany` になり、事務所の確認にすべて `no_company` という 403 で失敗する
  （#39 を構造的に直す）。
- 事務所を解決できない事務所のリソース（`company_of_product` が `None` を返す）はプラットフォームのもの:
  購入者のデータを読んだり変更したりできるのは `platform.catalog` だけ（#41 と、§1.2 の項目 8 の共有の設計）。
- `authorize_shared` はプリンシパルがその権限を持っているかだけを問う。参照用のテーブルのためのもので、
  「事務所なしはプラットフォームのもの」のルールはそれらには決して適用しない。
- `get_principal` は無効なユーザーを 401 で拒否する（#42）。
- ページの絞り込みは既定で拒否: 5 つの `scope_manager_*_page` 関数を `CompanyScope` に対する 1 つの絞り込みに
  するので、新しいロールは表が何かを許すまで何も見えない。

ルーターは安い最初の入口として `Depends(require(Permission.X))`（「どこかで X を持つ」）を残す。サービスは
`Principal` を受け取り、何かに触れる前にリソースの事務所で `authorize(...)` を呼び、引き続き `ForbiddenError`
（`app/exception/common.py`）を投げるので、ルーター側の `ServiceError` の変換はそのまま。Celery の抽選の
タスクは実行時に `lottery.draw` を確認し直す。リクエストがタスクを積んでから、ユーザーのロールが変わって
いるかもしれないから。

マネージャーのページのキャッシュ: アイドル、グループ、公演のページはすべての事務所の分を 1 回キャッシュし、
後で絞り込んでいて、これは `CompanyScope` でもそのまま動く。商品のページは事務所ごとにキャッシュするので、
キャッシュのキーはスコープから作る（`all` か事務所の ID）。`NoCompany` はキャッシュに触れる前に拒否する。

### 3.6 ライフサイクル

- **アカウント:** 無効化は `is_active = false` にして、そのユーザーのリフレッシュトークンを失効させる（パス
  ワードの変更がすでに行っているのと同じ `revoked = true` の更新）。アカウントの種類や事務所のロールを
  変えたときも失効させる。アクセストークンは何も要らない: ユーザーはリクエストのたびにデータベースから読む
  ので、変更は次のリクエストから効く。
- **事務所:** 論理的な無効化のための `management_companies.is_active`: 無効化された事務所のマネージャーは、スタッフ用の
  すべてのルートで 403 `company_inactive` になる。公開のページは変わらない（2026-12-09 に決定）。物理削除は空の事務所（公演、商品、
  メンバーがない）だけで、そうでなければ 409 `company_not_empty`。`concerts.company_id` はデータベースの
  安全網として `ON DELETE RESTRICT` にする。守るものがお金だから（`database-design_JP.md` §4.1）。
- **最後のオーナー:** メンバーのいる事務所には常に `owner` が 1 人いる。最後のオーナーのロールの変更、削除、
  無効化、降格、自分での削除（`DELETE /profile/delete`）は 409 `last_owner` で拒否する。いずれもオーナーを
  数える前に事務所の行をロックする（`SELECT … FOR UPDATE`）ので、2 人のオーナーが同時に互いを降格しても、
  両方が成功することはない。

### 3.7 招待: `company_invitations`（新しいテーブル）

| カラム | メモ |
|---|---|
| `id` | UUID の主キー |
| `company_id` | `management_companies` への外部キー、`ON DELETE CASCADE` |
| `email` | 小文字にそろえる |
| `company_role` | 新しいアカウントが得るロール |
| `token_hash` | ランダムなトークンの SHA-256。リフレッシュトークンと同じ（`bugs_JP.md` #20）。トークンそのものはメールの中にしかない |
| `invited_by` | `users` への外部キー、`ON DELETE SET NULL` |
| `expires_at` | 送信の 7 日後 |
| `accepted_at`、`revoked_at` | 設定されるのは多くても一方だけ |

`accepted_at` も `revoked_at` も設定されていない行に対する `(company_id, email)` の部分一意インデックス:
1 つの事務所で 1 人につき保留中の招待は 1 つ。再送は古い招待を失効させ、新しいトークンを出す。

流れ:

1. オーナー（`members.manage`）か管理者（`platform.users`）が、メールとロールを指定して招待する。メールに
   すでにアカウントがあるかどうかでレスポンスは変わらない。`reset_password_process` と同じルールで、登録済みの
   メールを調べるのに使えないようにする。
2. メール（新しい `EmailTemplate`、コミット後に `dispatch_email` で送る）は
   `{FRONTEND_BASE_URL}/invite/accept?token=…` へリンクする。
3. 受諾のページは `GET /invitations/preview?token=…`（事務所名、ロール、メール）を読み、トークン、名前、
   パスワードを `POST /invitations/accept` に送る。1 つのトランザクションの中で、招待の行をロックし
   （`FOR UPDATE`）、確認し（保留中で期限内）、受諾済みにして、事務所とロール付きの `manager` のアカウントを
   作る。メールアドレスはリンクで確認できたので、確認済みにする。2 回目の受諾、期限切れや失効したトークンは
   いずれも 400 `invitation_invalid`。
4. その時点でメールにアカウントがあれば、受諾は 409 `email_in_use` で失敗する: v1 は既存のアカウントを
   変換しない（ファンのアカウントには購入履歴があり、マネージャーのアカウントはそれを持てない、
   `database-design_JP.md` §4.1）。

公開の 2 つのエンドポイントは IP ごとにレート制限する。`POST /profile/create-manager`（管理者がマネージャーの
パスワードを決める）は招待が入ったら廃止する。

### 3.8 監査ログ: `audit_events`（新しいテーブル）

`id`、`occurred_at`、`actor_id`、`action`（例: `invitation.sent`、`invitation.accepted`、
`member.role_changed`、`user.deactivated`、`ticket_type.price_changed`、`lottery.drawn`、
`order.status_overridden`）、`company_id`（null 可）、`target_type`、`target_id`、`changes`（JSONB、変わった
フィールドだけの変更前／変更後）。

`domain_events`（`database-design_JP.md` §10）と同じく変更と同じトランザクションで書くので、変更がコミット
されたときに限り存在する。記録するのは認可に関わる操作だけで、すべての編集ではない。`platform.users`
（すべて）と `audit.read`（自分の事務所）が読む。

### 3.9 API がフロントエンドに伝えること

`GET /profile/me` に追加:

```json
{
  "company": {"id": "…", "name": "…", "role": "editor"},
  "permissions": ["console.read", "buyer.read", "talent.manage", "…"]
}
```

`role` と `company_id` はレスポンスに残す。403 の本文には `code`（`forbidden`、`no_company`、
`fan_only_purchase`）と、`forbidden` の場合は足りない `permission` を入れる。

## 4. バックエンドのプラン

### フェーズ 0: 緊急の修正（小さな PR 1 つ、再設計の前に）

| ステップ | 変更 | テスト |
|---|---|---|
| 0.1 | `require_manager_or_admin` が `company_id is None` のマネージャーを拒否する（403 `no_company`）。これで `_scoped_company_id` と `order.py` の複製がマネージャーの `None` を受け取ることはない | §1.1 のプローブを結合テストに: 削除された事務所のマネージャーは、どのマネージャーのページでも 403 |
| 0.2 | `_user_from_token` が無効なユーザーに `None` を返す。ログインとリフレッシュも拒否する | 無効なユーザー: `/profile/me` で 401、ログインとリフレッシュは拒否 |
| 0.3 | `ManagementCompanyService.delete_company` が公演、アイドル、グループ、マネージャーのある事務所を拒否する（409 `company_not_empty`）。事務所の商品はそのアイドルとグループのものなので、別に確認する必要はない | 支払い済みのチケットがある事務所の削除 → 409、チケットと決済は残る |
| 0.4 | 所有者のない商品をプラットフォームのものにする: 変更、アルバム／グッズの詳細の紐付け、注文の閲覧、発送は管理者だけ。マネージャーのコンソールのページには出さない（公開のストアには引き続き出る）。`bulk_products` は管理者だけ | マネージャーの更新／削除／有効化／画像／詳細の紐付け → 403。所有者のない商品はマネージャーのページに出ない。所有者のない注文の 2 つのテスト（§1.2 の項目 8）は、意図した変更として新しいルールに書き直す |
| 0.5 | `GET /tickets/{id}`: 管理者かチケットの持ち主だけ（フロントエンドは使っていない。フェーズ 1 でチケットの事務所に対する `buyer.read` に開く） | 他の事務所のマネージャー → 403 |

ドキュメント: `bugs_JP.md` で #39〜#43 を修正済みに、`project_status_JP.md` §4 に 1 項目、所有者なしの
ルールについて `database-design_JP.md` §4。

### フェーズ 1: 振る舞いを変えずに `app/authz` を入れる

1. モジュール（§3.5）を追加する。`Principal.from_user` は今の（事務所のある）マネージャーを `editor` に
   対応させる。
2. ユニットテスト: 表（§3.4）をパラメーター化した表として。あらゆる種類のプリンシパルでの `scope_for`。
   事務所なし、所有者なし、共有の参照のルール。
3. 1 つの PR で 1 つのドメインを移し、その `_manager_scope_violation` と `scope_manager_*_page` を消す:
   talent → events → marketplace → analytics。`products.py`、`order.py`、`events/ticket.py` のロールの確認を
   サービスへ移す。
4. `require_admin` / `require_manager_or_admin` をルートごとに `require(Permission.X)` に置き換え、その後
   古い 2 つの依存関係を消す。
5. **ルートの網羅テスト:** `app.routes` をたどり、`get_current_user` に依存するルートはすべて `require(...)`
   （依存関係に付けた目印の属性で見分ける）にも依存するか、ユーザー自身のルートの短く明示的な許可リスト
   （`/profile/me`、カート、自分の注文など）に載っていなければならない。権限のない新しいエンドポイントは
   CI で失敗する。

`tests/integration/test_permissions.py`（69 件）はフェーズ 1 を通して変更なしで通らなければならない: それが
振る舞いを変えないことの証明になる。

### フェーズ 2: 事務所のロール

マイグレーションは 1 つにつき 1 つの関心事（`architecture_JP.md` §4）。enum は冪等な
`DO $$ … EXCEPTION WHEN duplicate_object …` のブロックで作る。

| # | マイグレーション | メモ |
|---|---|---|
| M1 | `company_role_enum`、`users.company_role`（null 可） | |
| M2 | データ: 事務所のあるすべてのマネージャーを `company_role = 'editor'` に。マネージャー以外（昇格した管理者）の `company_id` を消す | 孤立したマネージャーはどちらのカラムも空のままで、拒否されたまま |
| M3 | 2 つの `CHECK` 制約（§3.2） | 既存の行が満たすよう M2 の後に |
| M4 | `users.company_id` の外部キー → `ON DELETE RESTRICT` | 消して付け直す |
| M5 | `management_companies.is_active` | デフォルトは `true` |
| M6 | `concerts.company_id` の外部キー → `ON DELETE RESTRICT` | 消して付け直す |
| M7 | `users.is_admin` を消す | 何も書かなくなってからの**後のリリース**で（今も `promote_admin` が書いている） |

コード: `Principal.from_user` は `company_role` を読む。管理者への昇格では事務所のカラムを消す。

作る中で決めたこと（2026-12-09）: `PATCH /management_companies/deactivate|activate/{id}`（`platform.companies`）が
M5 のカラムを切り替え、効果は §3.6 のとおり。`POST /profile/create-manager` は任意の `company_role`（デフォルトは
`editor`）を受け取るので、管理者はフェーズ 3 のチーム管理より前に owner と viewer を作れる。

**リリース時の手順:** M2 で全員が `editor` になるので、まだどの事務所にもオーナーがおらず、誰も招待できない。
デプロイ後、管理者が事務所ごとに 1 人のオーナーを決める（`PATCH /admin/users/{id}`、フェーズ 3）。

### フェーズ 3: 招待、アカウント、チーム

| ルート | 権限 | メモ |
|---|---|---|
| `POST /companies/me/invitations` | `members.manage` | メール + ロール（`owner`、`editor`、`viewer`） |
| `GET /companies/me/invitations` | `members.manage` | 保留中のもの |
| `POST /companies/me/invitations/{id}/resend` | `members.manage` | 新しいトークン、古いものは失効 |
| `DELETE /companies/me/invitations/{id}` | `members.manage` | 失効させる |
| `GET /companies/me/members` | `members.manage` | チーム |
| `PATCH /companies/me/members/{user_id}` | `members.manage` | 事務所のロールを変える。最後のオーナーのルール |
| `DELETE /companies/me/members/{user_id}` | `members.manage` | アカウントを無効化し、リフレッシュトークンを失効させる。最後のオーナーのルール |
| `GET /invitations/preview?token=` | 公開、IP で制限 | 受諾のページのため |
| `POST /invitations/accept` | 公開、IP で制限 | §3.7 |
| `GET /admin/users?q=&role=&company_id=&page=` | `platform.users` | ページ付きの検索 |
| `PATCH /admin/users/{id}` | `platform.users` | `is_active`、`company_role`、管理者への昇格／ファンへの降格。リフレッシュトークンを失効させる。管理者は自分を降格も無効化もできない。最後のオーナーのルール |
| `POST /admin/companies/{id}/invitations`（+ 一覧、再送、失効） | `platform.users` | 新しい事務所が最初のオーナーを得る方法 |

メンバーの削除はアカウントをファンにするのではなく無効化する: スタッフのアカウントとして作られ、メールは
使用済みで、残しておけば監査ログが実在のユーザーを指し続けられる。`POST /profile/make-admin` と
`POST /profile/create-manager` は 1 リリースの間だけ薄い別名として残し、その後消す。

作りながら決めたこと（2026-12-09）:
- **最後のオーナーの規則の正確な形:** 事務所に他の有効なメンバーか有効な（期限内の）招待がある間、またはそのオーナーが
  別のロールで残る場合、事務所の最後の有効なオーナーを失わせる変更は拒否する。つまり、他に誰もいない事務所なら
  1 人だけのオーナーは去れ、保留中の招待はオーナーをその場に留め（先に取り消す）、オーナーがいたことのない事務所には
  影響しない。招待、再送、受諾も招待の行の後に事務所の行をロックするので、どれもオーナーが去るのと入り混じらない。
- 招待が期限切れのメールアドレスをもう一度招待すると置き換える。有効な招待があれば 409 `invitation_pending`。
  保留中の一覧は期限切れの招待も含む（`is_expired`）。
- `PATCH /admin/users/{id}` はアカウントを `admin` か `fan` にだけ切り替える。マネージャーのアカウントは招待から
  生まれる。メンバー一覧は外された（無効な）メンバーも含む。
- 受諾はアカウントを作るがログインはしない: 受諾ページは招待された人をログインへ送る。

### フェーズ 4: 監査ログ

M8 で `audit_events` を作る。`app/services/shared/audit.py` の `record(db, principal, action, target, changes,
company_id)` は呼び出し元のセッションに追加し、単独ではコミットしない。フェーズ 3 のエンドポイント、事務所の
変更、券種の価格の変更、抽選、配送ステータスの上書き、管理者のチケット CRUD から呼ぶ。読み取り:
`GET /admin/audit`（`platform.users`）と `GET /companies/me/audit`（`audit.read`）、ページ付きで、操作と
対象で絞り込める。

作りながら決めたこと（2026-12-09）:
- `record(db, actor, action, target_type, target_id, *, company_id, changes)`。`changes` は `diff(before, after)` が
  作る、変わったフィールドだけ。変更を拒否しうるすべての確認の後、何かが変わるときだけ書くので、拒否されたリクエストや
  何もしないリクエストは何も書かない。
- `audit_events` には**外部キーがない**（分析のファクトと同じ）: ログはそのユーザー、事務所、行より長く残る。
  `occurred_at` を共有する 1 つのトランザクションのイベントは、`seq` の identity で順序を決める。
- 管理者によるアカウントの変更は変更の種類ごとに 1 つのイベントを書く。再送は 1 つの `invitation.resent`（旧 → 新の
  id）。`invitation.accepted` の操作者はそれが作ったアカウント。ファンが自分のアカウントを削除しても記録しない。発送の
  上書きはプラットフォーム全体（`company_id` は null）: 1 つの注文が複数の事務所の商品を含みうるから。読み取りは操作者
  でも絞り込め、オーナーは自分の事務所への管理者の変更も見る。
- 保持期間: 90 日。ワーカーの Beat の日次ジョブで削除する。追記専用はデータベースで強制しない（どちらも 2026-12-09
  に決定）。

### フェーズ 5: 契約とドキュメント

- `/profile/me` に `company` と `permissions`、§3.9 の 403 の本文。
- `api-spec_JP.md`: 変わったすべてのルートの認証の行に権限を書く。
- `database-design_JP.md` §3.1（新しいカラムと制約）、§4（§3.4 の表がロールの表を置き換える）、招待と監査
  ログの節。
- `architecture_JP.md`: `app/authz` のモジュールと、新しいエンドポイントが権限を宣言する方法。
- `project_status_JP.md`: フェーズが入るたびに 1 項目。

作りながら決めたこと（2026-12-09）: `company` は `is_active` も持つので、フロントエンドは「事務所が無効化されたので
権限がない」と「権限がない」を区別できる。入口の拒否も（サービスの拒否だけでなく）`permission` を持つ。
`api-spec_JP.md` の見出しはロールの名前ではなく権限を書き、テストがそれ（英語版と日本語版）をルートの入口と、凡例の
表を `app/authz/roles.py` と照らし合わせる。

## 5. フロントエンドのプラン（`i-dolly-frontend`）

バックエンドが完了した状態でのフロントエンドへの引き継ぎは `docs/frontend-tasks/rbac-handoff_JP.md`。

### F0: フェーズ 0 に合わせる

- 403 `no_company`: 空のコンソールではなく「アカウントが事務所に紐付いていません」のページ。無効化された
  アカウントの 401: 既存のログアウトの流れ。

### F1: ロールの文字列ではなく権限で（フェーズ 5 の `/me` が必要）

- `src/store/auth/user.js`: `company` と `permissions` を持ち、ゲッター `can(permission)`、`isStaff`。
- `src/router/routes.js`: `meta.roles` の代わりに `meta.permission`。`src/router/middlewares.js` の
  `checkAccessMiddleware` がそれを確認する。`excludeRoles` はファン向けのページのために残す（アカウントの
  種類の話）。
- `src/layout/Header.vue`、`src/components/UiHeaderDropdownMenu.vue`、`src/pages/auth/Login.vue`、
  `src/pages/account/AccountSettingsPage.vue`、`src/services/auth/auth.service.js`、`src/utils/fanOnly.js` の
  ロールの比較を `can(...)` / `isStaff` に置き換える。カート、注文、チケット、抽選の応募のストアにある
  ファン限定の確認はアカウントの種類のまま。
- 編集ボタンと行の操作は `can(...)` で出し分ける。viewer のメニューには注文と抽選結果がなく（`buyer.read` が
  ない）、公演のコンソールに着地する。
- Vitest: ロールごとの `can()`、ルートのガード。

**2 か所は違う形で作った:** `meta.roles` はアカウントの種類の入口として残し（コンソールのルートはすべて
`['manager', 'admin']`）、その上で `meta.permission` を確認する。`isStaff` は `can("console.read")` ではなくアカウントの
種類（`role` が `manager` か `admin`）。無効化された事務所のマネージャーは権限を持たないがスタッフのままで、コンソールが
閉じている理由のページを見る必要があり、ファン専用の流れには入らない。

### F2: 招待とチーム

- **事務所 › メンバー**（オーナー）: ロールの変更と削除ができるチーム、再送と失効ができる保留中の招待、招待の
  フォーム。`last_owner` の拒否を表示する。
- **受諾のページ** `/invite/accept?token=`（公開のルート）: プレビューから事務所、ロール、メール、続いて名前と
  パスワード。`invitation_invalid` と `email_in_use` を扱う。
- 管理者: 事務所の最初のオーナーの招待フォームが `src/pages/admin/AdminManagerAccountFormPage.vue` を
  置き換える。

### F3: 管理者のユーザー画面と監査ログ

- **管理者 › ユーザー:** 検索、無効化／再有効化、事務所のロール、昇格／降格。
- **監査ログ:** 絞り込みのできる表。管理者はすべての事務所、オーナーは自分の事務所を見る。

### F4: エンドツーエンドのテスト

Playwright で、ロールごとに 1 つのプロジェクト（fan、viewer、editor、owner、admin）: どのメニュー項目が
出るか、どのルートがリダイレクトされるか、viewer の保存が隠されるだけでなく API に拒否されること、招待の
一巡（招待 → 受諾 → 新しいメンバーとしてログイン）。

**作った形:** 2 つのスイート。モックの Playwright のスイートはアカウントごと（fan、viewer、editor、owner、admin）の
メニュー、リダイレクト、ボタンを確認する。`e2e/live/rbac.live.spec.js` は本物のバックエンドに対して流れを確認する
（招待の一巡、`buyer.read` を示す viewer の 403、最後のオーナー、事務所の無効化）。

### F5（任意、最後）: 2 つのコンソールを 1 つに

`CompanyContext`（管理者の事務所の選択、またはスタッフの固定の事務所）付きの `/console/*`。マネージャーの
ページを土台に（振る舞いをより多く持っている: マネージャーの公演と商品のフォームは約 2 倍の長さ）組を
ページごとに統合し、その後リダイレクトして `src/pages/admin` を消す。フロントエンドで最大の項目で、RBAC の
目標にはどれも必要ない: 重複をなくすだけ。

**プランどおりに作った:** スタッフのページはすべて `src/pages/console/` にあり（`src/pages/manager` と
`src/pages/admin` はなくなった）、`/manager/*` と `/admin/*` は `/console/` の同じパスにリダイレクトする。事務所の
コンテキストはストア（`store/console.js`、管理者の選択をタブのセッションの間保持する）を mixin（`consoleCompany`:
`companyId`、`ofCompany(rows)`）で読む。スタッフの事務所は自分の事務所。アイドル、グループ、公演は管理者の選択を待つ。
商品と注文は選ぶまで全事務所を一覧し、選んだら `company_id` を送る。商品のフォームは管理者にプラットフォームの商品
（事務所なし、`POST /products/add_product`）を出す。

## 6. 順序、規模、依存関係

| フェーズ | 依存 | 規模 | 単独でリリースできるか |
|---|---|---|---|
| 0 緊急の修正 | — | S | はい、最初に |
| 1 認可のモジュール | — | M（ドメインごとに 1 PR） | はい、振る舞いは変わらない |
| 2 事務所のロール | 1 | S | はい |
| 3 招待、アカウント、チーム | 2 | M | はい |
| 4 監査ログ | 1（3 の後がよい） | S〜M | はい |
| 5 契約とドキュメント | 2 | S | 3 と一緒に |
| F0 | 0 | S | はい |
| F1 | 5 | M | はい |
| F2 | 3、F1 | M | はい |
| F3 | 3、4、F1 | S〜M | はい |
| F4 | F1〜F3 | M | F3 と一緒に |
| F5（任意） | F1 | L | ページごとに |

## 7. リリースの進め方

バックエンドが先で、フロントエンドはその後: `/profile/me` に `role` と `company_id` を残すので、古い
フロントエンドも動き続ける。フェーズ 2 の後、管理者が事務所ごとに 1 人のオーナーを決める（§4、フェーズ 2）。
どのフェーズもマージ前に CI（マイグレーションと Postgres に対する全テスト）を通す。

## 8. 未解決の質問

なし。v1 の 4 つは §2.1 で答えが出た。v2 の 2 つは 2026-12-08 に答えが出た: オーナーは別の `owner` を招待でき、
招待の有効期限は 7 日。

## 9. v1 のレビュー（何を、なぜ変えたか）

v1 をコードと照らし合わせたレビューで以下が見つかった。いずれも上の節で直した。

| # | v1 での指摘 | 修正 |
|---|---|---|
| 1 | **矛盾:** カラー、ポジション、ジャンルが事務所の権限の下にあり、「事務所なしはプラットフォームだけ」のルールでマネージャーが締め出されるところだった | 共有の権限と `authorize_shared`（§3.3、§3.5） |
| 2 | **フェーズ 0.4 が 2 つのものを黙って壊すところだった:** `bulk_products` が作る所有者のない商品をマネージャーが編集できなくなること、そしてどのマネージャーでも所有者のない注文を見て発送できるのは今は意図された仕様で、2 つのテストで固定されていること | `bulk_products` は管理者だけ。テストは意図した変更として書き直す（フェーズ 0.4） |
| 3 | **見落としていた漏えい:** `GET /tickets/{id}` でどのマネージャーでもどのチケットでも読める | `bugs_JP.md` #43、フェーズ 0.5 |
| 4 | 5 つの `scope_manager_*_page` 関数が `manager` 以外のロールにフェイルオープンで、v1 は挙げていなかった | 既定で拒否するページの絞り込み（§3.5） |
| 5 | 最後のオーナーのルールに並行処理の考えがなかった: 2 人のオーナーが同時に互いを降格すると誰もいなくなる | 事務所の行のロック（§3.6） |
| 6 | 移行で全員が editor になり、どの事務所も誰も招待できなくなる。v1 は誰がオーナーを決めるかを書いていなかった | リリース時の手順（フェーズ 2） |
| 7 | Celery の抽選のタスクは FastAPI の外でユーザーを作る。v1 のプリンシパルは FastAPI の依存関係の中にあった | `Principal.from_user`、タスクの実行時に確認し直す（§3.5） |
| 8 | 商品のページは事務所ごとにキャッシュされる。v1 はキーがどうなるかを書いていなかった | `CompanyScope` からキーを作る（§3.5） |
| 9 | 1 ユーザー 1 事務所なら、所属のテーブルはリクエストごとの結合、移行、削除のマイグレーションを増やすだけ | 2 つのカラムと 2 つの `CHECK` 制約（§3.2） |
| 10 | `order.read` で viewer に購入者の名前とメールが見えていた。決定 2 に反する | `buyer.read`（§3.3） |
| 11 | `sales.read` を持つロールが `console.read` とまったく同じだった | 統合 |
| 12 | 2 つのコンソールの統合がクリティカルパスにあったが、どの RBAC の目標にも必要ない | 任意、最後（F5） |
| 13 | 「オーナーがスタッフのアカウントを直接作る」は決定 4 で置き換え | 招待（§3.7、フェーズ 3、F2） |
| 14 | （v3）`POST /album_details/add` と `/merch_details/add` は紐付けるアイドルの事務所だけを確認し、商品の所有者を確認しないので、マネージャーが自分のアイドルを紐付けて所有者のない商品を自分のものにできた | 詳細の紐付けには、その商品を変更できることが必要（フェーズ 0.4） |
| 15 | （v3）フェーズ 0.4 は所有者のない商品をマネージャーのページに残していて、編集ボタンがすべて 403 になるところだった | マネージャーのページには出さない（フェーズ 0.4） |
| 16 | （v3）発送のルールは所有者のない商品をすべての事務所のものとして数えるので、どのマネージャーでもその注文を発送できた | 商品の事務所か管理者だけ（フェーズ 0.4） |

## 関連

- `bugs_JP.md` #39〜#43（フェーズ 0）、#20（招待に再利用するハッシュ化したトークン）、#38（負荷時の認証の処理。
  1 回のクエリに保つべき理由）。
- `database-design_JP.md` §4（今のロールの表）、§4.1（ファン限定の購入）、§10（監査ログが倣う
  `domain_events` のパターン）。
- `architecture_JP.md` §2（ルーターとサービスの分担、例外）、§4（マイグレーションの慣習）。
