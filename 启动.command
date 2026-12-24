#!/bin/bash
# 双击启动，自动打开浏览器
cd "$(dirname "$0")" || exit 1
for py in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  if [ -x "$py" ] && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    exec "$py" server.py --open
  fi
done
echo "没有找到 Python 3.9 或更新的版本。"
echo "请在终端运行 xcode-select --install，安装后再双击一次。"
read -r -p "按回车关闭"
