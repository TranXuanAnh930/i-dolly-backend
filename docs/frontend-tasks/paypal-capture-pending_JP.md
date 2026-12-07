# フロントエンドのタスク: PayPal のキャプチャが pending で返ることがある

[English](paypal-capture-pending.md) | 日本語

**バックエンドの変更:** `docs/bugs_JP.md` #32（ブランチ `fix/paypal-capture-status`）。
**種類:** 破壊的ではないが、このタスクがないと、まだ通る可能性のある決済について、ファンに失敗したと伝えてしまう。
**参照:** `docs/api-spec_JP.md` §6、PayPal のフロー、ステップ 5。ファイル名は `i-dolly-frontend` のもの。

## 1. バックエンドで変わったこと

`POST /payment/paypal/capture/{pg_order_id}` は `status: "success"` か `"failed"` を返していた。これからは
**`status: "pending"` で 200** を返すこともある: PayPal はキャプチャを受け付けたが、まだ決着していない（キャプチャが
`PENDING`、例: 審査のための保留）。お金はまだ動くかもしれない。チケットや注文は pending のままで、何もキャンセルされていない。

まれなケースで、バックエンドにはまだこれを自動で決着させる仕組みがない（`bugs_JP.md` #8）。

## 2. フロントエンドでやること

`src/pages/payment/PaypalReturnPage.vue` は `outcome = payment.status === 'success' ? 'success' : 'failed'` としている
ので、pending のキャプチャは **失敗** と表示される。これは誤りで、ファンが二重に支払うおそれがある。

- `status: "pending"` を既存の `'unconfirmed'`（「支払いを確認できませんでした…やり直す前に履歴を確認してください」）に
  対応させるか、エラーを思わせない文言がよければ新しい「処理中」のメッセージにする。失敗の状態は表示しない。
- 成功や失敗と同じく、この場合も注文またはチケットのストアを取り直す。

## 3. 受け入れ条件

`{ "status": "pending", ... }` を返すようにモックしたキャプチャで、「支払いに失敗しました」ではなく確認できない（または処理中の）
状態が表示され、履歴が取り直される。
