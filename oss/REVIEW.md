# Offline candidate handoff / 候補引き渡しの独立レビュー

**Functional review: PASS.** No blocking logic errors in the isolated adapter,
its synthetic tests or its Lean model. This directory is not connected to the
collector. It does not create a draft, send a PR or change repository settings.

2026-12-30 JST · Antigravity CLI 1.6.5 · requested `gemini-4-neon-high` (high).
The CLI returned a verdict but did not echo the model identifier.

## Contract and evidence

Slot zero records, odd slots report, and positive even slots select the first
ranked candidate for a local draft only after successful collection. Failed and
empty collections remain distinct. An outstanding reservation blocks the next slot.
Only matching completion evidence closes it, once.

Four local Python tests passed. They covered selection, mismatched input, competing
writers and recovery after reopening SQLite. The reader uses `mode=ro`; the writer
and issuer share a key. This is not OS-level isolation. Six Lean theorems checked
selection restrictions and one-time closure in the model, not the Python or SQLite
implementation. Four selection projections matched the frozen expectations; an
altered draft projection was detected.

```sh
python3 -IB oss/test_handoff.py -v
lean -DwarningAsError=true oss/Policy.lean
```

## Optional follow-ups

1. Exercise generation transitions, pending work at rollover and out-of-order slots.
2. Cover empty draft inputs, failed collection contents, return values and unknown slots.
3. Extend the model with positive selection, initial state and failed-vs-empty proofs.
4. Document that hold and no-evidence verdicts return without validating a slot.

## 日本語

オフラインの候補引き渡し処理に限って合格。収集失敗と候補なしを区別し、競合時の
二重予約を防ぎ、再開時は一致する完了証拠だけで一度だけ確定する。既存のPython試験は
4件合格。Leanの6定理は抽象モデルに対するもので、実装全体の証明ではない。
世代移行、空入力、追加の定理、保留時の動作説明は今後の改善候補。収集処理・本番環境とは
接続しておらず、OS権限の分離や外部投稿を保証しない。

## Reviewed files / 対象ファイル (SHA-256)

From the repository root / リポジトリのルートから照合:

```text
ed0ee98370d191850b208beb772afabf229a44be32836f8d7fc9a24b335d2325  oss/handoff.py
e20e95ecf9fdee3133b7a1221769e5fb27e254c1d6d26139900b0e864872ba25  oss/test_handoff.py
6d32e21d046b23711df12c89277ccaad08cdb2b640b874cc7f0e0e4aa1782394  oss/Policy.lean
```
