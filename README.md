# comfyui-minimaxh3-play-chain

MiniMax H3 用に、**15秒×3クリップ＝合計45秒**の成人向けシーンを
1クリップずつ生成するためのカスタムノード。

MiniMax H3 は長時間生成に向かないため、1生成を1ショット（約15秒）に絞り、
生成した動画の**最終フレームを次のクリップの Frame 参照へ渡して**続きを作る。

| Stage | 内容 | Frame 参照 |
|---|---|---|
| 1 - Introduction | 導入・脱衣工程・挿入前 | 任意（開始構図） |
| 2 - Main Act | 行為中 | Stage 1 の最終フレーム |
| 3 - Finish | フィニッシュ・絶頂・余韻 | Stage 2 の最終フレーム |

動画の結合と最終フレーム抽出はこのノードの範囲外（ComfyUI の他ノード等で）。

## ノード構成（4個）

旧3パッケージの再構築。参照は simple 系の
**キャラ／フレーム／オーディオのみ**に絞った。

- **H3 Play Character Ref** — キャラ参照（最大2枚）。
  `refs/characters/<名前>/` に画像（＋任意で `ref.json`）を置くとプリセット選択可能。
  画像を直接つないだ場合はそちらが優先。脱衣工程がある場合は
  `include_clothing` をオフにすると衣装固定が外れる。
- **H3 Play Frame Ref** — このクリップの開始フレーム。
  `role`: `start_frame`（冒頭フレームそのもの）/
  `pose_composition`（構図・ポーズ参照）/ `loose_reference`（雰囲気のみ）。
- **H3 Play Audio Ref** — 声質参照。character か frame と併用する。
- **H3 Play Chain** — プレイと Stage を選んで、完成プロンプトと参照メディアを出力。

## H3 Play Chain の入出力

入力: character / frame / audio 参照（全て任意）、stage、play（選択 or
カテゴリ指定ランダム）、partner_type、dialogue_mode（auto / none / custom）、
custom_action / camera / soundscape の上書き、extra_text（`{A|B|C}`
ワイルドカード可）、duration（基本15秒）、seed。

出力: `prompt`、`dialogue`（確認用）、`status`（プレイ・Stage・参照採番・警告）、
`play_id`、`stage_name`、`character_1` / `character_2` / `frame_image` / `audio`
（H3 側の参照入力へそのままつなぐ。採番は status に表示）。

- **参照なし** → T2VA 形式（`integrated_multimodal_description` 他3フィールド）
- **参照あり** → Ref2VA 形式（公式6セクション）。キャラが `<Subject 1>`、
  フレームはその次の `<Picture N>`、音声は `<Audio 1>`。
- Stage 2/3 で frame 参照が無い場合は status に警告が出る（生成自体は可能）。
- seed は用途別に独立した乱数列を使う。同じ seed なら Stage 1〜3 で
  同じプレイが選ばれ、フィールドを1つ変えても他が振り直されない。

## プレイライブラリ

`play_library.json` に12プレイ×3 Stage を新規に書き直した
（正常位・騎乗位・後背位・種付けプレス・対面座位・立位・フェラチオ・
パイズリ・指/クリ責め・クンニ・アナル後背位・側位）。

各 Stage は `action`（英語、開始状態→変化→終了状態）、`camera`、
`soundscape`、`dialogue`（日本語3案）、`partner_dialogue`、`delivery` を持つ。
`{subject}` / `{partner}` プレースホルダと `{A|B|C}` ワイルドカードが使える。
プレイを追加する場合は同じ形式で3 Stage 分を書くこと
（起動時とテストで検証される）。

Stage 1/2 では誰も絶頂せず、次クリップへつながる保持ポーズで終わる文、
Stage 3 では絶頂＋余韻で終わる文が自動で付く。

## 使い方の流れ

1. Character Ref（任意）と H3 Play Chain を置き、Stage 1 で生成する。
2. 生成動画の最終フレームを取り出し、Frame Ref へつなぐ。
3. Stage を 2 に変えて生成する（play と seed は同じまま）。
4. 同様に Stage 3 を生成し、3本を結合する。

## 開発

- `compiler.py` は ComfyUI 非依存の純粋なプロンプト生成ロジック。
- テスト: `python3 -m unittest discover -s tests`
- 対象は成人同士・合意あり・架空キャラクターのローカル生成ワークフロー。
  Hailuo アプリ／公式 API は露骨な性的コンテンツがモデレーション対象。
