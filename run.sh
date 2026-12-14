#!/usr/bin/env bash
# 一条命令入口：把 /input 跑成 /app/output；也接受单个 PDF/TXT 文件。
#
#   bash /skills/weekly-skill/run.sh                       # 输入 /input，输出 /app/output
#   bash run.sh <目录> <输出目录>                            # 显式给输入目录
#   bash run.sh paper.pdf out/                             # 单个文件
#   bash run.sh /input /app/output --mode extract --max-claims 20 [额外参数原样转发]
#
# 脚本自己解析所在目录，不依赖当前工作目录；python3 不在时退回 python。
set -eu

DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
IN="${1:-/input}"
OUT="${2:-/app/output}"
if [ "$#" -gt 2 ]; then
  shift 2
  EXTRA="$*"
else
  EXTRA=""
fi

if [ ! -e "$IN" ]; then
  echo "run.sh: 输入不存在：$IN（评测机通常是 /input，也可以传一个 PDF/TXT 或材料目录）" >&2
  exit 2
fi
mkdir -p "$OUT"

PY=""
# 逐个试：Windows 上 python3 常是商店占位符（存在但跑不起来），所以要真跑一次 import sys。
for cand in python3 python; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c "import sys" >/dev/null 2>&1; then
    PY="$cand"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "run.sh: 找不到可用的 python3/python；本技能需要 Python 3.8+（纯标准库，无需安装依赖）" >&2
  exit 3
fi

if [ -f "$IN" ]; then
  # shellcheck disable=SC2086
  exec "$PY" "$DIR/scripts/run.py" --text "$IN" --out "$OUT" $EXTRA
fi
# shellcheck disable=SC2086
exec "$PY" "$DIR/scripts/run.py" --input "$IN" --out "$OUT" $EXTRA
