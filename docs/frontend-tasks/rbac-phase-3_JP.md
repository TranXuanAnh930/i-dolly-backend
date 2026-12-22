# フロントエンドのタスク: 招待、事務所のチーム、管理者のユーザー管理（RBAC の再設計、フェーズ 3）

[English](rbac-phase-3.md) | 日本語

**バックエンドの変更:** `docs/plans/rbac-redesign_JP.md` のフェーズ 3（ブランチ `feat/rbac-phase-3-teams`）。
ルート、形、エラー: `docs/api-spec_JP.md` §2（`Company team`、`Invitations`、`Admin users`）。
**種類:** 破壊的ではない。`POST /profile/make-admin` と `POST /profile/create-manager` は 1 リリースの間は動く。この
タスクでそれらから移行する。プランの F2 と F3 から監査ログを除いたもの。

- **受諾ページ（公開）、`/invite/accept?token=…`:** 招待メールのリンク。読み込み時に
  `GET /invitations/preview?token=…` → 事務所、ロール、メールアドレスを表示する（読み取り専用）。フォームは名前と
  パスワード（6〜128）を受け取り `POST /invitations/accept` に送る。`201` ならメールアドレスを入力済みにしてログインへ。
  `400` `invitation_invalid`:「この招待リンクは無効か期限切れです。招待した人に新しいリンクを送ってもらってください。」
  `409` `email_in_use`:「このメールアドレスのアカウントはすでにあります。管理者に相談してください。」どちらもフォームの
  代わりに表示する。
- **チームページ（オーナーのみ）:** `/profile/me` の `company_role` が `"owner"` のときに表示する（F1 でこの確認を権限に
  置き換える）。メンバー（`GET /companies/me/members`）: 名前、メールアドレス、ロールのドロップダウン
  （`PATCH /companies/me/members/{id}`）、確認付きの「外す」（`DELETE`）。無効なメンバーはグレーにして操作なし。
  保留中の招待（`GET /companies/me/invitations`）: メールアドレス、ロール、期限、`is_expired` のとき「期限切れ」の
  バッジ、再送と取り消し。「メンバーを招待」フォーム（メールアドレス + ロール、`POST /companies/me/invitations`）。
- **チームページのエラー:** `409` `last_owner`:「先に別のオーナーを指名してください（他に誰もいなければ、保留中の招待を
  取り消してください）。」`409` `invitation_pending`: 既存の行で再送を促す。自分のロールを変えた後の `403` は想定どおり
  （もうオーナーではない）: `/profile/me` を読み直してページを離れる。
- **管理者 › ユーザー（新しいページ）:** `GET /admin/users?q=&role=&company_id=&page=&limit=`、検索ボックス、ロールと
  事務所のフィルター、ページ送り（`count`）付きの表。行の操作は `PATCH /admin/users/{id}` で: 無効化／再有効化
  （`is_active`）、マネージャーの事務所のロール（`company_role`）、管理者にする／ファンにする（`role`）。エラー:
  `400` `cannot_change_self`、`400` `not_company_staff`、`409` `last_owner`。make-admin の画面をこのページに置き換える。
- **管理者 › 事務所 › 招待:** 事務所の詳細ページに、`/admin/companies/{id}/invitations`
  （+ `/{invitation_id}/resend`、`DELETE /{invitation_id}`）を使った同じ招待の一覧とフォーム。これが管理者 ›
  マネージャーの作成（`src/pages/admin/AdminManagerAccountFormPage.vue`）を置き換える: そのページは削除する。
  `409` `company_inactive`:「招待する前に事務所を再び有効化してください。」
- **デプロイの後:** どの事務所にもまだオーナーがいない。管理者が管理者 › ユーザーを開き、事務所で絞り込んで、事務所ごとに
  1 人のマネージャーに「オーナーにする」（`{"company_role": "owner"}`）を選ぶ。
- **翻訳（en/ja）:** 上のコード（`invitation_invalid`、`email_in_use`、`last_owner`、`invitation_pending`、
  `cannot_change_self`、`not_company_staff`、409 の `company_inactive`）とロール名 owner / editor / viewer。
