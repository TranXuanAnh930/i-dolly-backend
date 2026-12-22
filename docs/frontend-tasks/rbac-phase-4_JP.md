# フロントエンドのタスク: 監査ログ（RBAC の再設計、フェーズ 4）

[English](rbac-phase-4.md) | 日本語

**バックエンドの変更:** `docs/plans/rbac-redesign_JP.md` のフェーズ 4（ブランチ `feat/rbac-phase-4-audit-log`）。
ルート、操作の表、形: `docs/api-spec_JP.md` §2 `Audit log`。
**種類:** 破壊的ではない。読み取り専用の新しいページが 2 つ。F3 の残り。

- **チームページ › アクティビティ（オーナーのみ）:** `GET /companies/me/audit?action=&target_type=&target_id=&actor_id=&page=&limit=`。
  新しい順の表: 時刻（`occurred_at`）、誰が（`actor_name`。それが `null` で `actor_id` がある場合は「削除された
  アカウント」、どちらも `null` なら「システム」）、何を（`action`、翻訳する）、変更（`changes` を「フィールド: 前 →
  後」で。作成は「後」だけ、削除は「前」だけ）。フィルター: 操作、メンバー（ユーザーの `target_id`、または
  `actor_id`）。`count` によるページ送り。チームページのメンバーの行からその履歴
  （`target_type=user&target_id=…`）にリンクできる。
- **管理者 › 監査ログ（新しいページ）:** `GET /admin/audit`、同じ表に事務所の列と事務所のフィルター（`company_id`）を
  加える。`company_id: null` のイベントはプラットフォーム全体（「プラットフォーム」）。
- **エラー:** editor と viewer には `/companies/me/audit` が `403`: `company_role` が `"owner"` でなければタブを隠す
  （F1 でこの確認を権限に置き換える）。`422` はフィルターの値が不正なときだけ。
- **翻訳（en/ja）:** 表の操作名（例: `member.role_changed`「Changed a member's role」／「メンバーのロールを変更」）、
  `changes` のフィールド名、「システム」、「削除されたアカウント」、「プラットフォーム」。
