#!/usr/bin/env bash
# 打包 skill 成 zip(Chromebook / Mac 用)
# 用法:  ./tools/package.sh                 打包全部 skill
#        ./tools/package.sh ziwei mingli-master   只打包指定的
# 產出在 dist/,每個 skill 一個 zip(claude.ai 不接受多資料夾 zip)
# config.json(存檔網址)只存在本機、不進 GitHub;打包時若有就自動帶入。
# config.json 為選用(存入自己的 Google Sheets 才需要);沒有也照常打包。
set -euo pipefail
cd "$(dirname "$0")/.."
command -v zip >/dev/null || { echo "缺少 zip:Chromebook 請先執行 sudo apt install -y zip"; exit 1; }
mkdir -p dist
if [ $# -gt 0 ]; then skills=("$@"); else skills=($(ls skills)); fi
for s in "${skills[@]}"; do
  [ -f "skills/$s/SKILL.md" ] || { echo "略過 $s(找不到 SKILL.md)"; continue; }
  rm -f "dist/$s.zip"
  (cd skills && zip -qr "../dist/$s.zip" "$s" -x "*/__pycache__/*" "*/.hko_cache/*" "*.pyc")
  extra=""; [ -f "skills/$s/config.json" ] && extra="(含 config.json)"
  echo "✓ dist/$s.zip $extra"
done
