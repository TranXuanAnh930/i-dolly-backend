# フロントエンドへの引き継ぎ: 認可の再設計（RBAC フェーズ 0〜5）

[English](rbac-handoff.md) | 日本語

バックエンドの認可の再設計について、フロントエンド（`i-dolly-frontend`）に必要なことを 1 か所にまとめたもの。
バックエンドは `develop` にある。破壊的な変更はないので、これが入る間も今のフロントエンドはそのまま動く。プラン:
`docs/plans/rbac-redesign_JP.md`（§5 がフロントエンドのプラン、F0〜F5）。リクエスト／レスポンスの正確な形:
`docs/api-spec_JP.md`。フェーズごとの詳細: このフォルダの `rbac-phase-0_JP.md` 〜 `rbac-phase-5_JP.md`。

**ステータス（2026-12-09）:** F0〜F5 は `i-dolly-frontend` の `feat/rbac-permissions` ブランチで作った（まだマージして
いない）。下の手順と違う点は、その手順に書いた。

## 1. 変わったこと、手短に

- **1 つのロールの文字列ではなく 2 つの軸。** アカウントの種類は残る（`role`: `admin`、`manager`、`fan`）。
  マネージャーはさらに**事務所のロール**を持つ: `owner`、`editor`、`viewer`。
- **権限。** バックエンドはロールではなく権限を確認し、`GET /profile/me` がサインインしているアカウントの権限を
  並べる。フロントエンドも同じようにする: アカウントが必要な権限を持つときに、ページ、メニュー、ボタンを表示する。
- **チーム。** オーナーはメールで人を招待し、ロールを変え、外す。管理者はすべてのアカウントを管理し、事務所の最初の
  オーナーを招待できる。
- **事務所**は無効化できる（スタッフは締め出され、公開のページは残る）。
- **監査ログ。** アクセスとお金に関わる変更を記録する。オーナーは自分の事務所のもの、管理者はすべてを見る。
  90 日間保持する。

## 2. 誰が何を持つか

| 権限 | できること | owner | editor | viewer | admin |
|---|---|---|---|---|---|
| `console.read` | スタッフ用のページ、売上の数字、分析（購入者の身元なし） | ✅ | ✅ | ✅ | ✅ |
| `buyer.read` | 発送する注文、抽選の応募者と結果 | ✅ | ✅ | ❌ | ✅ |
| `talent.manage` | アイドル、グループ、アイドルのポジション | ✅ | ✅ | ❌ | ✅ |
| `event.manage` | 公演、出演者、券種、キャンペーン | ✅ | ✅ | ❌ | ✅ |
| `lottery.draw` | 公演の抽選の実行 | ✅ | ✅ | ❌ | ✅ |
| `product.manage` | 商品、アルバム／グッズの詳細、アルバムのジャンル | ✅ | ✅ | ❌ | ✅ |
| `order.fulfil` | 注文の発送 | ✅ | ✅ | ❌ | ✅ |
| `members.manage` | チーム: 招待、ロール、外す操作 | ✅ | ❌ | ❌ | ✅ |
| `audit.read` | 事務所のアクティビティのログ | ✅ | ❌ | ❌ | ✅ |
| `lookup.manage` | メンバーカラー、ポジション、ジャンルの作成／編集 | ✅ | ✅ | ❌ | ✅ |
| `platform.companies` | 管理者 › 事務所 | ❌ | ❌ | ❌ | ✅ |
| `platform.users` | 管理者 › ユーザー、任意の事務所の招待、監査ログ全体 | ❌ | ❌ | ❌ | ✅ |
| `platform.catalog` | カテゴリ、会場、参照データの削除、所有者のない商品 | ❌ | ❌ | ❌ | ✅ |
| `platform.tickets` | チケットの手動の発行／編集 | ❌ | ❌ | ❌ | ✅ |
| `platform.orders` | 注文の発送ステータスの上書き | ❌ | ❌ | ❌ | ✅ |

同じ表が `api-spec_JP.md` §0 にあり、テストがコードと照らし合わせている。`api-spec_JP.md` のスタッフ用の各ルートの
見出しは必要な権限を書いている（例: `POST /idols/add` 🔒 `talent.manage`）。購入（カート、購入手続き、抽選への応募、
チケットの購入）は引き続きアカウントの種類で決まる: ファンだけ。

## 3. `GET /profile/me`

```json
{
  "id": "…", "name": "…", "email": "…", "role": "manager",
  "company_id": "…", "company_role": "viewer",
  "company": {"id": "…", "name": "Nova Entertainment", "role": "viewer", "is_active": true},
  "permissions": ["console.read"]
}
```

- `permissions`: 管理者はすべて、マネージャーは事務所のロールのもの、ファンは `[]`。
- `company.is_active: false`（無効化された事務所）: `permissions` は `[]`。空のコンソールではなく「事務所の
  アカウントは無効化されています。管理者に連絡してください。」を表示する。
- ログインの後とアプリの起動時に読む。403 `forbidden` の後にも読み直す（アカウントのロールがちょうど変わったのかも
  しれない: ロールの変更はユーザーのセッションを終了させるので、次のリフレッシュが失敗し、既存のログアウトの処理が
  走る）。

## 4. 扱うべきエラー

すべてのエラーの本文は `{"detail", "code"}`。`code` で分岐して翻訳（en/ja）し、`detail` は解析しない。

| `code` | ステータス | どこで | UI の案 |
|---|---|---|---|
| `forbidden`（+ `permission`） | 403 | スタッフ用の任意のルート | 「{permission} の権限が必要です」。`/profile/me` を読み直す |
| `other_company` | 403 | 持っている権限で他の事務所またはプラットフォームのレコードに触れた | 「他の事務所（またはプラットフォーム）のものです」。読み直すものはない |
| `no_company` | 403 | 事務所のないマネージャーのスタッフ用のルート。管理者の `/companies/me/*` | 繰り返すトーストではなくページ全体のメッセージ |
| `company_inactive` | 403 / 409 | 無効化された事務所のスタッフ用のルート（403）。そこへの招待（409） | ページ全体のメッセージ／「先に事務所を再び有効化してください」 |
| `last_owner` | 409 | 事務所の最後のオーナーのロールの変更、外す、無効化、昇格／降格、自分での削除 | 「先に別のオーナーを指名してください（他に誰もいなければ保留中の招待を取り消してください）」 |
| `invitation_pending` | 409 | 有効な招待があるメールアドレスへの招待 | その行で再送を促す |
| `invitation_invalid` | 400 | 受諾ページ | 「この招待リンクは無効か期限切れです。新しいリンクを依頼してください。」 |
| `email_in_use` | 409 | 受諾 | 「このメールアドレスのアカウントはすでにあります。管理者に相談してください。」 |
| `cannot_change_self` | 400 | 管理者 › ユーザー | 「自分自身を降格または無効化することはできません」 |
| `not_company_staff` | 400 | 管理者 › ユーザー | 「事務所のロールを持てるのは事務所のスタッフだけです」 |
| `company_not_empty` | 409 | 事務所の削除 | 「この事務所には公演、アイドル、グループ、マネージャーがあります。代わりに無効化してください。」 |
| `fan_only_purchase` | 403 | スタッフのアカウントの購入 | 変更なし |

## 5. やること、順番に

どのステップも今はバックエンドに依存しない。順番は画面同士の依存による。

### F0: フェーズ 0 の修正（`rbac-phase-0_JP.md`）
`no_company` と `company_not_empty` の翻訳。それ以外はない。

### F1: ロールの文字列の代わりに権限（`rbac-phase-5_JP.md`）
- `/profile/me` の `company` と `permissions` をストアに持つ。ゲッター `can(permission)` と `isStaff`。作った形では
  `isStaff` は `can("console.read")` ではなくアカウントの種類（`role` が `manager` か `admin`）: 無効化された事務所の
  マネージャーは権限を持たないがスタッフのまま（コンソールが閉じている理由のページを見て、ファン専用の流れには入らない）。
- ルート: スタッフのルートすべてに `meta.permission`、ルートガードが確認する。作った形では `meta.roles` を
  アカウントの種類の入口（`['manager', 'admin']`）としてその下に残した。ファン専用のページは `excludeRoles` のまま
  （アカウントの種類）。
- メニュー、ボタン、行の操作は `can(...)` で表示する。viewer には注文と抽選の結果のメニューも編集ボタンもなく、
  公演のコンソールに着く。
- `forbidden` + `permission`、`company_inactive`、`company.is_active` を扱う。

| ページ | 権限 |
|---|---|
| コンソール: アイドル／グループ／公演／商品の一覧、売上、分析 | `console.read` |
| 発送する注文（`/order/manager-orders-page`）、抽選の結果 | `buyer.read` |
| アイドル、グループ、ポジションの作成／編集 | `talent.manage` |
| 公演、券種、キャンペーン、出演者の作成／編集 | `event.manage` |
| 「抽選を実行」ボタン | `lottery.draw` |
| 商品、アルバム／グッズの詳細の作成／編集 | `product.manage` |
| 「発送」ボタン | `order.fulfil` |
| チーム（メンバー、招待） | `members.manage` |
| チーム › アクティビティ | `audit.read` |
| 管理者 › 事務所 | `platform.companies` |
| 管理者 › ユーザー、管理者 › 監査ログ | `platform.users` |
| 管理者 › カテゴリ、会場 | `platform.catalog` |

### F2: 招待とチーム（`rbac-phase-3_JP.md`）
- **受諾ページ** `/invite/accept?token=…`（公開）: `GET /invitations/preview` → 事務所、ロール、メールアドレス。
  フォーム（名前、パスワード 6〜128）→ `POST /invitations/accept` → メールアドレスを入力済みにしてログインへ。
- **チームページ**（オーナー）: メンバー（`GET /companies/me/members`、ロールのドロップダウン → `PATCH`、外す →
  `DELETE`。無効なメンバーはグレー）と招待（`GET /companies/me/invitations`、`is_expired` による期限切れのバッジ、
  再送、取り消し。招待フォーム → `POST`）。
- 自分のロールを変えた直後の 403 は想定どおり（もうオーナーではない）: `/profile/me` を読み直す。

### F3: 管理者のユーザー、事務所、監査ログ（`rbac-phase-2_JP.md`、`rbac-phase-3_JP.md`、`rbac-phase-4_JP.md`）
- **管理者 › ユーザー:** `GET /admin/users`（検索 `q`、フィルター `role`、`company_id`、ページ送り）と
  `PATCH /admin/users/{id}` による行の操作: 無効化／再有効化、事務所のロール（「オーナーにする」）、管理者にする／
  ファンにする。
- **管理者 › 事務所:** 無効化／再有効化と、事務所のページでその招待（`/admin/companies/{id}/invitations`: 一覧、
  招待、再送、取り消し）。
- **チーム › アクティビティ**（`GET /companies/me/audit`）と**管理者 › 監査ログ**（`GET /admin/audit`）:
  `occurred_at`、`actor_name`（`actor_id` があって `null` なら「削除されたアカウント」、どちらも `null` なら
  「システム」）、`action`（翻訳する）、`changes` を「フィールド: 前 → 後」で並べた表。操作、対象、操作者
  （管理者は事務所も）で絞り込む。イベントは 90 日間保持する。
- 「マネージャーの作成」ページ（`POST /profile/create-manager`）と「管理者にする」画面（`POST /profile/make-admin`）を
  **削除する**: どちらもまだ動くが非推奨で、次のリリースでなくなる。招待と管理者 › ユーザーがそれらを置き換える。

### F4: エンドツーエンドのテスト
viewer には購入者のデータも編集ボタンも見えない。オーナーが招待 → 招待された人が受諾 → 招待されたロールでログイン
する。最後のオーナーは降りられない。管理者が事務所を無効化 → そのスタッフには無効化のメッセージが見える。

### F5: `/console/*` の 1 つのコンソール（作った）
マネージャーと管理者のコンソールは 1 組のページになった。`/manager/*` と `/admin/*` は `/console/` の同じパスに
リダイレクトする。スタッフは自分の事務所で作業し、管理者は事務所を選ぶ（タブのセッションの間保持する）。メールや他の
ドキュメントのリンクはこの URL を使う:

| ページ | URL | 権限 |
|---|---|---|
| アイドル、グループ、公演、商品（一覧とフォーム） | `/console/idols`、`/console/groups`、`/console/events`、`/console/products`（`/new`、`/:id/edit`） | `console.read`（フォームは各 `*.manage`） |
| 公演と商品の売上 | `/console/events/:id/sales`、`/console/products/:id/sales` | `console.read` |
| 抽選の結果、注文 | `/console/events/:id/lottery-results`、`/console/orders` | `buyer.read` |
| チーム、そのアクティビティ（自分の事務所のみ） | `/console/team`、`/console/activity` | `members.manage`、`audit.read` |
| 事務所、事務所の招待 | `/console/companies`、`/console/companies/:id/invitations` | `platform.companies`、`platform.users` |
| ユーザー、監査ログ | `/console/users`、`/console/audit` | `platform.users` |
| コンソールが閉じている（事務所なし、または無効化） | `/console/unavailable` | — |

## 6. ローカルで試す

- `make seed`（または `make seed-ja`）が管理者（`admin@example.com`）、事務所ごとに 1 人の**オーナー**
  （`manager.nova@example.com`、`manager.starlight@example.com`、`manager.kuroyuri@example.com`）、ファン
  （`alex.fan@example.com` など）を作る。パスワードはすべて `SEED_PASSWORD`（デフォルト `Password123!`）。
- editor や viewer が欲しいとき: 管理者としてシードのマネージャーに `PATCH /admin/users/{id}`
  `{"company_role": "viewer"}` を送るか、オーナーとして新しいメールアドレスを招待する。`DEBUG=true` ならワーカーは
  メールを送らずにログに書くので、招待のリンクはそのログにある（「DEV EMAIL」）。
- 既存のデータベースにデプロイした後は、フェーズ 2 のマイグレーションでマネージャーは全員 `editor` になっているので、
  管理者が指名する（管理者 › ユーザー › オーナーにする）までどの事務所にもオーナーはいない。

## 7. フロントエンドにとって変わらないこと

`role`、`company_id`、`company_role` は `/profile/me` とすべてのユーザーのレスポンスに残る。F1 が置き換えるまで、
既存のロールの確認はそのまま動く。公開のページ、ファンのフロー、その他のすべてのルートは変わらない。
