# フロントエンドのタスク: 事務所のロールと事務所の無効化（RBAC の再設計、フェーズ 2）

[English](rbac-phase-2.md) | 日本語

**バックエンドの変更:** `docs/plans/rbac-redesign_JP.md` のフェーズ 2（ブランチ `feat/rbac-phase-2-company-roles`）。
**種類:** 破壊的ではない。既存のマネージャーは全員 `editor` で、以前と同じアクセスを持つ。

- **`/profile/me`** は `company_role` を返す: `"owner"`、`"editor"`、`"viewer"`、または事務所のあるマネージャー以外は
  `null`。`viewer` はすべての書き込みと、注文と抽選結果のページで 403 になる。viewer にそれらを隠すのは F1（ロールの
  文字列ではなく権限で）。それまでは viewer には拒否だけが見える。
- **403 `company_inactive`** がマネージャーのどのルートでも返りうる: マネージャーの事務所が管理者に無効化された。
  翻訳（en/ja）を追加する。例:「事務所のアカウントが無効化されています。管理者に連絡してください。」`no_company` と同じく、
  繰り返すトーストではなくページの代わりに表示する。
- **管理者 › 事務所:** 各事務所に `is_active` が加わった。無効化／再有効化の操作
  （`PATCH /management_companies/deactivate/{id}`、`/activate/{id}`）と状態の表示を加える。
- **管理者 › マネージャーの作成**（`src/pages/admin/AdminManagerAccountFormPage.vue`）: 任意で `company_role` の選択
  （owner / editor / viewer）を加える。省くと editor が作られる。
