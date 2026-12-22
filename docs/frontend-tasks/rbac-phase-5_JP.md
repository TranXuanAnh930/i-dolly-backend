# フロントエンドのタスク: ロールの文字列の代わりに権限（RBAC の再設計、フェーズ 5 → F1）

[English](rbac-phase-5.md) | 日本語

**バックエンドの変更:** `docs/plans/rbac-redesign_JP.md` のフェーズ 5（ブランチ `feat/rbac-phase-5-contract`）。
形: `docs/api-spec_JP.md` §0（認証の凡例、表、エラーの形）と §2 `GET /profile/me`。
**種類:** 破壊的ではない。`role`、`company_id`、`company_role` は `/profile/me` に残る。このタスクで UI をそれらから
移す。プランの F1。

- **`/profile/me`** は `company`（`{id, name, role, is_active}` または `null`）と `permissions`（例:
  `["console.read", "buyer.read", …]`）も返す。どちらも `src/store/auth/user.js` に持つ。ゲッター `can(permission)`
  （`permissions.includes(permission)`）と `isStaff` を加える。作った形では `isStaff` はアカウントの種類（`role` が
  `manager` か `admin`）: 無効化された事務所のマネージャーは権限を持たないがスタッフのまま。
- **ルート:** `src/router/routes.js` で `meta.permission` を使い、`checkAccessMiddleware`
  （`src/router/middlewares.js`）が確認する。作った形では `meta.roles` をアカウントの種類の入口としてその下に残した
  （`/console/*` のルートはすべて `['manager', 'admin']`。`rbac-handoff_JP.md` の F5 を参照）。スタッフ用のページの対応: コンソール、売上、分析は `console.read`。発送する
  注文と抽選の結果は `buyer.read`。アイドル／グループは `talent.manage`。公演、券種、キャンペーンは `event.manage`。商品は
  `product.manage`。チームは `members.manage`。アクティビティは `audit.read`。管理者のページはそれぞれの `platform.*` の
  権限（表を参照）。ファン専用のページの `excludeRoles` は残す: 購入はアカウントの種類で決まる。
- **コンポーネント:** `src/layout/Header.vue`、`src/components/UiHeaderDropdownMenu.vue`、`src/pages/auth/Login.vue`、
  `src/pages/account/AccountSettingsPage.vue`、`src/services/auth/auth.service.js`、`src/utils/fanOnly.js` のロールの
  比較を `can(...)` / `isStaff` に置き換える。編集ボタンと行の操作は `can(...)` で表示する。viewer には注文と抽選の
  結果のメニューがなく、公演のコンソールに着く。カート、注文、チケット、抽選の応募のストアのファン専用の確認は
  アカウントの種類のまま。
- **無効化された事務所:** `company.is_active === false` で `permissions` は空。空のコンソールではなく「事務所の
  アカウントは無効化されています」を表示する（`company_inactive` の 403 と同じ）。
- **403:** `forbidden` の本文に `permission` が付くようになった。例えば「{permission} の権限が必要です」（権限ごとに
  翻訳）を表示し、アカウントのロールが変わったかもしれないので `/profile/me` を読み直す。
- **Vitest:** 表に基づくロールごと（owner、editor、viewer、admin、fan）の `can()`、`meta.permission` によるルートガード。
