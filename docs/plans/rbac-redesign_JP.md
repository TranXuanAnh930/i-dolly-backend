# 再設計プラン: 認可（ロール、事務所への所属、権限）

[English](rbac-redesign.md) | 日本語

**ステータス:** 提案（2026-12-08）。以下はまだ何も作っていない。フェーズ 0 は、現在の設計を調べていて見つけた
4 つのバグ（`bugs_JP.md` #39〜#42）を直すもので、再設計より先に単独でリリースできる。

このバックエンドと `i-dolly-frontend`（Vue 3 + Pinia）の両方のリポジトリが対象。

## 1. 現状

3 つのロールが 1 つのカラム `users.role`（`fan` / `manager` / `admin`）にあり、マネージャーには
`users.company_id` がある。ルーターは `require_admin` か `require_manager_or_admin`（`app/deps/auth.py`）で
入口を絞り、事務所の確認は各サービスがそれぞれ行う。

### 1.1 確認済みの問題

いずれも現在の `develop`（`81a1172`）で確認した。1 つ目は Postgres に対して実際に動かして、残りの 3 つは
コードと外部キーを読んで確認した。

1. **事務所が削除されたマネージャーが、すべての事務所の注文と商品を見られる**（`bugs_JP.md` #39）。
   `users.company_id` は `ON DELETE SET NULL` で、ロールは `manager` のまま残る。`_scoped_company_id`
   （`app/router/marketplace/products.py`）と `app/router/marketplace/order.py` のその複製は、マネージャーの
   `None` を管理者の意味の `None`、つまり「すべての事務所」にしてしまう。プローブのテストで確認: 事務所が
   削除される前は、事務所 A のマネージャーには事務所 B の注文とアルバムが見えないが、削除後は両方が見え、
   ファンの注文データも含まれる。
2. **事務所を削除すると、支払い済みのチケットと決済が削除される**（#40）。`concerts.company_id` がカスケードし、
   `ticket_types` → `tickets` → `payments` と続く。アルバム／グッズの詳細行は `NULL` になり、事務所の商品は
   「所有者なし」になる。
3. **所有者のない商品を、どのマネージャーでも編集できる**（#41）。`ProductService._manager_scope_violation` は、
   商品を所有する事務所がないと「違反なし」を返す。#40 と合わせると、削除された事務所のカタログが
   プラットフォーム上のすべてのマネージャーに開かれる。
4. **`users.is_active` がどこでも確認されていない**（#42）。無効化されたアカウントでもログインでき、すべての
   依存関係を通る。誰かを無効化するエンドポイントもない。

### 1.2 設計上の問題

5. **ロールが粗すぎる。** マネージャーは自分の事務所の中ですべてができるか、何もできないかのどちらか。
   オーナーとスタッフの区別も、売上の数字だけが必要な人のための読み取り専用のアクセスもなく、事務所が
   自分のチームを管理することもできない: マネージャーのアカウントを作れるのは管理者だけ。
6. **スコープの確認がコピーされている。** 12 個のサービスがそれぞれ自分の `_manager_scope_violation` を持ち、
   3 つのルーター（`products.py`、`order.py`、`events/ticket.py`）が自分でロールを確認していて、ルーターと
   サービスの分担（`architecture_JP.md` §2）を崩している。`None` がある場所では「事務所なし」、別の場所では
   「すべての事務所」を意味する。#39 はそこから直接生じている。
7. **アカウント管理がない。** `POST /profile/make-admin` は昇格はできるが降格はできず、昇格したマネージャーは
   `company_id` を持ったままになる。ユーザーの一覧も、無効化も、ロールの変更も、事務所の付け替えもなく、
   そのような変更のときにリフレッシュトークンが残ったままになる。
8. **監査の記録がない。** 「この価格を誰が変えたか」「この抽選を誰が実行したか」「この人を誰が管理者に
   したか」に誰も答えられない。
9. **フロントエンド。** 約 10 個のファイルでロールの文字列（`'manager'`、`'admin'`）を直接比較している。
   `/admin/*` と `/manager/*` は並行する 2 つのページツリー: 8 組、管理者側で約 3,200 行。管理者版は
   マネージャーのページに事務所の選択を足したもので、その後両者は離れていった（組の間で約 1,800 行の差分）。
   API は権限のデータを送らないので、UI はユーザーに何ができるかを知ることができず、ロールから推測する
   しかない。

## 2. 目標と目標外

**目標:** 「このユーザーは、この事務所のリソースに X をしてよいか」に答える場所を 1 つにすること。事務所内の
ロール。監査の記録付きのアカウントとチームの管理。API と同じ答えで UI を動かすこと。すべてのスタッフ用
ルートが権限の確認で守られていることを証明できること。

**このプランの目標外**（それぞれ検討したうえで意図的に外した、`CLAUDE.md` §7）:

- **実行時に編集できるロール**（ロール／権限のテーブルと編集 UI）。ロールはそれを強制するコードと一緒に
  変わる。コードに置けば差分でレビューでき、表としてテストでき、ここでは誰も必要としない編集画面を作らずに
  済む。
- **Postgres の行レベルセキュリティ。** 強力だが、ルールをこのコードベースの他の部分が使うサービス層の外へ
  移し、コネクションプールを複雑にする（リクエストごとのテナントの `SET`）。別の利用者がデータベースを
  直接読むようになったときにだけ見直す。
- **UI での 1 ユーザー複数事務所。** スキーマは許す（§3.2）が、v1 は 1 つに制限する。
- **メールでの招待。** v1 では、今管理者がマネージャーを作るのと同じように、オーナーがスタッフのアカウントを
  直接作る。招待の流れ（トークン、受諾ページ）は後でよい。
- **SSO と二要素認証。**

## 3. 目標のモデル

### 3.1 2 つの軸: アカウントの種類と事務所のロール

- **アカウントの種類**、`users.role`、値は変えない: `fan`、`manager`、`admin`。誰が購入できるかは引き続き
  これで決まる（ファン限定のトリガー、`database-design_JP.md` §4.1 は手を入れずに動き続ける）。`manager` は
  単に「どこかの事務所のスタッフのアカウント」を意味するようになり、何ができるかは所属で決まる。
- **事務所のロール**、新しい `company_memberships` の行に持つ: `owner`、`editor`、`viewer`。

管理者は所属を持たない: どの事務所にも、明示的に選んで操作する。

### 3.2 `company_memberships`（新しいテーブル）

| カラム | メモ |
|---|---|
| `id` | UUID の主キー |
| `user_id` | `users` への外部キー、`ON DELETE CASCADE` |
| `company_id` | `management_companies` への外部キー、`ON DELETE CASCADE`: 事務所がなくなると所属が終わり、その後はすべてが拒否される（#39 の逆） |
| `role` | `company_role_enum`: `owner` / `editor` / `viewer` |
| `created_at`、`created_by` | `created_by` は `users` への外部キー、`ON DELETE SET NULL` |

`(user_id, company_id)` に一意制約、さらに v1 の「1 ユーザー 1 事務所」のために `user_id` だけの一意インデックス。
後で複数事務所にするとき、バックエンドで必要なのはこの 2 つ目のインデックスを消すことだけ。

このコードベースの他の部分と同じくサービス層で守るルール: 所属を持てるのは `manager` のアカウントだけ。
メンバーのいる事務所には少なくとも 1 人の `owner` がいる。

### 3.3 コードで定義する権限

1 つの enum、`app/authz/permissions.py`:

| 権限 | 対象となる今のルート |
|---|---|
| `console.read` | `manager-*-page` の読み取り、抽選の応募／結果、公演と商品の売上ページ |
| `talent.manage` | アイドル、グループ、アイドルのポジション、アイドル／グループの画像、カラー／ポジションの作成と更新 |
| `event.manage` | 公演、出演者、券種、抽選と直販のキャンペーン |
| `lottery.draw` | `PUT /concerts/lottery-draw/{id}` |
| `product.manage` | 商品、アルバム／グッズの詳細、ジャンルの作成とアルバムとジャンルの紐付け、商品の画像 |
| `order.read` | `GET /order/manager-orders-page` |
| `order.fulfil` | `PATCH /order/{id}/ship` |
| `sales.read` | 売上ページ、`GET /analytics/concerts/{id}` |
| `members.manage` | 新しい所属のエンドポイント（§4、フェーズ 3） |
| `audit.read` | 事務所の監査ログ |
| `platform.companies` | 事務所の CRUD |
| `platform.users` | ユーザーの一覧、アカウントの種類、無効化、どの事務所の所属でも |
| `platform.catalog` | カテゴリー、会場。ジャンル、カラー、ポジションの削除。所有者のない商品 |
| `platform.tickets` | 管理者のチケット CRUD（`/tickets/add` など） |
| `platform.orders` | `PATCH /order/update_shipping_status/{id}` |

### 3.4 ロール → 権限の表

| 権限 | admin | owner | editor | viewer | fan |
|---|---|---|---|---|---|
| `console.read` | ✅ どの事務所でも | ✅ | ✅ | ✅ | ❌ |
| `talent.manage` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `event.manage` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `lottery.draw` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `product.manage` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `order.read` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `order.fulfil` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `sales.read` | ✅ | ✅ | ✅ | ✅ | ❌ |
| `members.manage` | ✅ | ✅ | ❌ | ❌ | ❌ |
| `audit.read` | ✅ すべて | ✅ 自分の事務所 | ❌ | ❌ | ❌ |
| `platform.*` | ✅ | ❌ | ❌ | ❌ | ❌ |

`editor` は今のマネージャーができることそのものなので、移行（§4、M2）で誰のアクセスも変わらない。`owner` は
チームの管理と監査ログを加える。ファン側の操作（カート、チェックアウト、抽選への応募）は、この表ではなく
アカウントの種類で決まり続ける。

### 3.5 認可のモジュールを 1 つに: `app/authz/`

| ファイル | 中身 |
|---|---|
| `permissions.py` | `Permission` の enum |
| `roles.py` | `ROLE_PERMISSIONS: dict[CompanyRole, frozenset[Permission]]`、管理者用の `PLATFORM_PERMISSIONS` |
| `principal.py` | `Principal(user, is_admin, company_id, company_role, permissions)`、リクエストごとに 1 回作る |
| `scope.py` | `CompanyScope`: `AllCompanies`、`OnlyCompany(id)`、`NoCompany`。素の `None` は使わない |
| `ownership.py` | リソースの種類ごとに 1 つの解決関数: `company_of_concert`、`company_of_ticket_type`、`company_of_product` など（今は各サービスに `_company_id_for_*` / `_resolve_*` として散らばっている） |
| `checks.py` | `ForbiddenError` を投げる `authorize(principal, permission, company_id)` と、`scope_for(principal, permission, requested_company_id) -> CompanyScope` |
| `deps.py` | FastAPI 側: `get_principal` と、ルートの大まかな入口のための `require(permission)` |

`checks.py` が 1 か所で表すルール:

- 管理者はすべての確認を通る。事務所で絞る読み取りでは、`company_id` を渡さない限り `AllCompanies` になる。
- 所属のない `manager` のアカウントは `NoCompany` になり、事務所の確認にすべて失敗し、`no_company` という
  コードの 403 になる（#39 を構造的に直す）。
- 所有する事務所のないリソース（`company_id is None`）はプラットフォームのもの: 変更できるのは
  `platform.catalog` だけ（#41 を直す）。
- `get_principal` は無効なユーザーを 401 で拒否する（#42 を直す）。

ルーターは安い最初の入口として `Depends(require(Permission.X))` を残す。サービスは `Principal` を受け取り、
何かに触れる前に `authorize(principal, Permission.X, ownership.company_of_...(db, id))` を呼ぶ。サービスは
引き続き `ForbiddenError`（`app/exception/common.py`）を投げるので、ルーター側の `ServiceError` の変換は
そのまま。

### 3.6 ライフサイクル

- **アカウント:** 無効化は `is_active = false` にして、そのユーザーのリフレッシュトークンを失効させる。
  アカウントの種類や所属を変えたときも失効させる。アクセストークンの失効は要らない: プリンシパルは
  リクエストのたびにデータベースから読むので、変更は次のリクエストから効く。
- **事務所:** `management_companies.is_active`（論理的な無効化で、商品やアイドルがすでにそうしているように、
  事務所とその内容を隠す）。物理削除は空の事務所だけ: 公演も商品もメンバーもないこと。そうでなければ 409
  `company_not_empty`。`concerts.company_id` をデータベースの安全網として `ON DELETE RESTRICT` にする。
  守るものがお金であり、それがこのコードベースがそもそもデータベースのガードを使う理由だから
  （`database-design_JP.md` §4.1）。

### 3.7 監査ログ: `audit_events`（新しいテーブル）

`id`、`occurred_at`、`actor_id`、`action`（例: `membership.created`、`user.deactivated`、
`ticket_type.price_changed`、`lottery.drawn`、`order.status_overridden`）、`company_id`（null 可）、
`target_type`、`target_id`、`changes`（JSONB: 変わったフィールドだけの変更前／変更後）。

`domain_events`（`database-design_JP.md` §10）と同じく、変更と同じトランザクションで書くので、変更が
コミットされたときに限り存在する。記録するのは認可に関わる操作だけで、すべての編集ではない。読み取り:
`platform.users` はすべて、`audit.read` は自分の事務所を見る。

### 3.8 API がフロントエンドに伝えること

`GET /profile/me` に追加:

```json
{
  "membership": {"company_id": "…", "company_name": "…", "role": "editor"},
  "permissions": ["console.read", "talent.manage", "…"]
}
```

移行の間（§7）、レスポンスには `role` と `company_id` も残す。403 の本文には `code`（`forbidden`、
`no_company`、`fan_only_purchase`）と、`forbidden` の場合は足りない `permission` を入れ、UI が拒否の理由を
説明できるようにする。

## 4. バックエンドのプラン

### フェーズ 0: 緊急の修正（小さな PR 1 つ、再設計とは独立）

| ステップ | 変更 | テスト |
|---|---|---|
| 0.1 | `require_manager_or_admin` が `company_id is None` のマネージャーを拒否する（403 `no_company`）。これで `_scoped_company_id` と `order.py` の複製がマネージャーの `None` を受け取ることはなくなる | §1.1 のプローブを結合テストに: 削除された事務所のマネージャーは、どのマネージャーのページでも 403 |
| 0.2 | `_user_from_token` が無効なユーザーに `None` を返す。ログインが無効なユーザーを拒否する | 無効なユーザー: `/profile/me` で 401、ログインは拒否 |
| 0.3 | `ManagementCompanyService.delete_company` が公演、商品、マネージャーのある事務所を拒否する（409 `company_not_empty`） | 支払い済みのチケットがある事務所の削除 → 409、チケットと決済は残る |
| 0.4 | 所有者のない商品: マネージャーは読めるが変更できない | 所有者のない商品へのマネージャーの更新／削除／有効化 → 403 |

ドキュメント: `bugs_JP.md` で #39〜#42 を修正済みにし、`project_status_JP.md` §4 に項目を追加する。

### フェーズ 1: 振る舞いを変えずに `app/authz` を入れる

1. モジュール（§3.5）を追加する。`Principal` は**今の**カラム（`users.role`、`users.company_id`）から作り、
   今のマネージャーを `editor` に対応させる。
2. ユニットテスト: 表全体（§3.4）をパラメーター化した表として、あらゆる種類のプリンシパルでの `scope_for`、
   所有者なしと事務所なしのルール。
3. 1 つの PR で 1 つのドメインを移し、そのドメインの `_manager_scope_violation` を消していく:
   talent → events → marketplace → analytics。`products.py`、`order.py`、`events/ticket.py` のロールの確認を
   サービスへ移す。
4. `require_admin` / `require_manager_or_admin` をルートごとに `require(Permission.X)` に置き換え、その後
   古い 2 つの依存関係を消す。
5. **ルートの網羅テスト:** `app.routes` をたどり、`get_current_user` に依存するルートはすべて `require(...)` にも
   依存するか、ユーザー自身のデータのルートの短く明示的な許可リスト（`/profile/me`、カート、自分の注文など）に
   載っていなければならない。こうすれば、権限のない新しいエンドポイントは、誰かが覚えていることに頼らず、
   CI で失敗する。

`tests/integration/test_permissions.py` の既存の 69 件のテストは、最後まで変更なしで通らなければならない:
それがフェーズ 1 が振る舞いを変えないことの証明になる。

### フェーズ 2: 所属

マイグレーションは 1 つにつき 1 つの関心事（`architecture_JP.md` §4）、enum は冪等な
`DO $$ … EXCEPTION WHEN duplicate_object …` のブロックで作る:

| # | マイグレーション | メモ |
|---|---|---|
| M1 | `company_role_enum` と `company_memberships` を作る | インデックスは §3.2 のとおり |
| M2 | 移行: `company_id` のある `manager` ごとに `editor` の所属を 1 つ | 事務所のないマネージャーには作らないので、0.1 の後と同じく拒否されたまま |
| M3 | `management_companies.is_active` | デフォルトは `true` |
| M4 | `concerts.company_id` → `ON DELETE RESTRICT` | 外部キーを消して付け直す |
| M5 | `users.company_id` を消す | コードが読まなくなった後の**別のリリース**で |
| M6 | `users.is_admin` を消す | すでに非推奨で、その時点では何も読んでいないはず |

コード: `get_principal` が `users.company_id` の代わりに所属を読む（M2 の後にデプロイ）。
`UserService.create_manager_user` はユーザーと `owner` の所属を 1 つのトランザクションで作る: 事務所の最初の
アカウントがオーナーになる。

### フェーズ 3: アカウントとチームの管理 API

| ルート | 権限 | メモ |
|---|---|---|
| `GET /admin/users?q=&role=&company_id=&page=` | `platform.users` | ページ付きの検索 |
| `PATCH /admin/users/{id}` | `platform.users` | `role` と `is_active`。`fan` への降格で所属を消す。リフレッシュトークンを失効させる。管理者は自分を降格も無効化もできない |
| `POST /admin/companies/{id}/members` | `platform.users` | 既存のマネージャーのアカウントを追加する |
| `GET /companies/me/members` | `members.manage` | オーナーのチーム |
| `POST /companies/me/members` | `members.manage` | オーナー自身の事務所にスタッフのアカウントを作る（`company_id` のない `ManagerCreate`） |
| `PATCH /companies/me/members/{membership_id}` | `members.manage` | ロールを変える。最後のオーナーを外すことは拒否する（409 `last_owner`） |
| `DELETE /companies/me/members/{membership_id}` | `members.manage` | 同じ最後のオーナーのルール。アカウントはすぐにアクセスを失う |

`POST /profile/make-admin` と `POST /profile/create-manager` は、1 リリースの間だけ薄い別名として残し、その後
消す。

### フェーズ 4: 監査ログ

M7 で `audit_events` を作る。`app/services/shared/audit.py` の `record(db, principal, action, target, changes,
company_id)` は呼び出し元のセッションに追加し、単独ではコミットしない。呼び出し元: フェーズ 3 の
エンドポイント、事務所の変更、券種の価格の変更、抽選、配送ステータスの上書き、管理者のチケット CRUD。
読み取り: `GET /admin/audit`（`platform.users`）と `GET /companies/me/audit`（`audit.read`）、ページ付きで、
操作と対象で絞り込める。

### フェーズ 5: 契約とドキュメント

- `/profile/me` に `membership` と `permissions`、§3.8 の 403 の本文の形。
- `api-spec_JP.md`: 変わったすべてのルートの認証の行に権限を書く。
- `database-design_JP.md` §4: ロールの表を §3.4 の表に置き換える。§3.1: 所属のテーブル。
- `architecture_JP.md`: `app/authz` のモジュールと、新しいエンドポイントが権限を宣言する方法。
- `project_status_JP.md`: フェーズが入るたびに 1 項目。

## 5. フロントエンドのプラン（`i-dolly-frontend`）

### F0: フェーズ 0 に合わせる

- 403 `no_company` のとき: 空のコンソールではなく「アカウントが事務所に紐付いていません」のページを出す。
  無効化されたアカウントの 401 のとき: 既存のログアウトの流れ。

### F1: ロールの文字列ではなく権限で（フェーズ 5 の `/me` が必要）

- `src/store/auth/user.js`: `membership` と `permissions` を持ち、ゲッター `can(permission)`、`isStaff`、
  `companyId`。
- `src/router/routes.js`: `meta.roles` の代わりに `meta.permission: 'event.manage'`。
  `src/router/middlewares.js`（`checkAccessMiddleware`）がそれを確認する。`excludeRoles` はアカウントの種類の
  話なので、ファン向けのページのために残す。
- `src/layout/Header.vue`、`src/components/UiHeaderDropdownMenu.vue`、`src/pages/auth/Login.vue`、
  `src/pages/account/AccountSettingsPage.vue`、`src/services/auth/auth.service.js`、`src/utils/fanOnly.js` の
  ロールの直接比較を `can(...)` / `isStaff` に置き換える。カート、注文、チケット、抽選の応募のストアにある
  ファン限定の確認は、アカウントの種類のまま。
- ボタンと行の操作は `can(...)` で出し分ける: viewer は編集ボタンのないコンソールを見る。
- Vitest: ロールごとのフィクスチャーに対する `can()` と、ルートのガード。

### F2: 2 つのコンソールを 1 つに

- `CompanyContext`（小さなストア）付きの新しい `/console/*` のルート: 管理者にとっては、今すべての
  `Admin*Page` の上にある事務所の選択。スタッフにとっては、所属に固定される。
- 組を 1 つずつ統合する。マネージャーのページを土台にし（振る舞いをより多く持っている: マネージャーの公演と
  商品のフォームは約 2 倍の長さ）、管理者には事務所の選択を加える: アイドル、グループ、公演、商品とそれらの
  フォーム、続いて注文、売上と抽選結果のページ。
- 1 リリースの間 `/manager/*` と `/admin/*` を `/console/*` へリダイレクトし、その後 `src/pages/admin` の
  複製を消す。

### F3: 新しいページ

- **管理者 › ユーザー:** 検索、アカウントの種類、無効化／再有効化、事務所への所属。
- **事務所 › メンバー**（オーナー）: 一覧、スタッフのアカウントの作成、ロールの変更、削除。最後のオーナーの
  拒否を表示する。
- **監査ログ:** フィルター付きの表。管理者はすべての事務所、オーナーは自分の事務所を見る。

### F4: エンドツーエンドのテスト

Playwright で、ロールごとに 1 つのプロジェクト（fan、viewer、editor、owner、admin）: どのメニュー項目が
出るか、どのルートがリダイレクトされるか、viewer が保存しようとすると UI で隠されるだけでなく API に
拒否されること。

## 6. 順序、規模、依存関係

| フェーズ | 依存 | 規模 | 単独でリリースできるか |
|---|---|---|---|
| 0 緊急の修正 | — | S | はい、最初に |
| 1 認可のモジュール | — | M（ドメインごとに 1 PR） | はい、振る舞いは変わらない |
| 2 所属 | 1 | M | はい |
| 3 管理 API | 2 | M | はい |
| 4 監査ログ | 1（3 の後がよい） | S〜M | はい |
| 5 契約とドキュメント | 2 | S | 3 と一緒に |
| F0 | 0 | S | はい |
| F1 | 5 | M | はい |
| F2 | F1 | L | ページごとに |
| F3 | 3、4、F1 | M | はい |
| F4 | F1〜F3 | M | F3 と一緒に |

## 7. リリースの進め方

バックエンドが先で、フロントエンドはその後。F1 がリリースされるまで `/profile/me` に `role` と `company_id` を
残すので、更新されていないフロントエンドも動き続ける。M5（`users.company_id` の削除）は、何も読まなくなる
まで待ち、M2 より後のリリースにする。どのフェーズもマージ前に CI（マイグレーションと Postgres に対する全
テスト）を通す。

## 8. 未解決の質問

1. アカウントの種類の値を `manager` のままにするか、`staff` に変えるか（`ALTER TYPE … RENAME VALUE` と、
   フロントエンドのすべての文字列）。このプランは `manager` のままにする: 変更が少なく、意味は事務所のロールが
   担うようになる。
2. `viewer` は注文ページで購入者の情報（名前、配送先住所）を見てよいか、それとも注文の明細と合計だけか。
3. 1 ユーザー複数事務所は v1 でか、後でか。後でなら、インデックスの削除（§3.2）と `CompanyContext` の事務所の
   切り替えだけで済む。
4. オーナーがスタッフのパスワードを直接決める代わりに、メールでの招待にするか。

## 関連

- `bugs_JP.md` #39〜#42（フェーズ 0）。
- `database-design_JP.md` §4（今のロールの表）、§4.1（ファン限定の購入）、§10（監査ログが倣う
  `domain_events` のパターン）。
- `architecture_JP.md` §2（ルーターとサービスの分担、例外）、§4（マイグレーションの慣習）。
