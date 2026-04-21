#!/bin/bash
# Stock Tracker — Lightsail 部署脚本
# 在 Lightsail 服务器上运行:
#   bash setup-lightsail.sh
set -euo pipefail

echo "=== Stock Tracker — Lightsail Setup ==="
echo ""

PROJECT_DIR="/opt/stock_tracker"
LOG_DIR="/opt/stock_tracker/logs"

# 1. 检查 Python3
echo "[1/5] 检查 Python3..."
if command -v python3 &>/dev/null; then
    echo "  Python3: $(python3 --version)"
else
    echo "  安装 Python3..."
    sudo apt update -y && sudo apt install -y python3
fi

# 2. 创建项目目录
echo "[2/5] 创建项目目录..."
sudo mkdir -p "$PROJECT_DIR"/{data,logs}
sudo chown -R "$USER:$USER" "$PROJECT_DIR"
echo "  项目目录: $PROJECT_DIR"

# 3. 复制文件
echo "[3/5] 复制文件..."
SCRIPT_DIR="$(cd "$(dirname "$0")/.." && pwd)"

for f in cli.py backtest.py analyze.py vision.py run_daily.py alert.py monitor.py signal_watch.py __init__.py; do
    if [ -f "$SCRIPT_DIR/$f" ]; then
        cp "$SCRIPT_DIR/$f" "$PROJECT_DIR/$f"
        echo "  ✓ $f"
    fi
done

# 复制数据文件
cp "$SCRIPT_DIR/data/watchlist.json" "$PROJECT_DIR/data/watchlist.json" 2>/dev/null || true
cp "$SCRIPT_DIR/data/daily.csv" "$PROJECT_DIR/data/daily.csv" 2>/dev/null || true
echo "  ✓ data/watchlist.json"
echo "  ✓ data/daily.csv"

# 创建空的告警配置
if [ ! -f "$PROJECT_DIR/data/alert_config.json" ]; then
    cat > "$PROJECT_DIR/data/alert_config.json" <<'JSON'
{
    "feishu_webhook": "",
    "webhook_url": "",
    "smtp": {
        "host": "",
        "port": 465,
        "user": "",
        "password": "",
        "from": "",
        "to": ""
    }
}
JSON
    chmod 600 "$PROJECT_DIR/data/alert_config.json"
    echo "  ✓ data/alert_config.json (请编辑配置)"
fi

# 4. 设置 cron
echo "[4/5] 配置定时任务..."

# 移除旧的 stock_tracker cron (如果有)
crontab -l 2>/dev/null | grep -v stock_tracker | crontab - 2>/dev/null || true

# 添加新的 cron
# 港股: 10:00 北京 = 02:00 UTC (首尔比北京快1小时=03:00 KST)
# 美股: 04:30 北京 = 20:30 UTC (前一天)
(crontab -l 2>/dev/null; cat <<'CRON'
# Stock Tracker — 港股 10:00 北京时间 (02:00 UTC)
0 2 * * 1-5 cd /opt/stock_tracker && python3 run_daily.py --market hk >> /opt/stock_tracker/logs/hk.log 2>&1
# Stock Tracker — 美股收盘后 04:30 北京时间 (20:30 UTC)
30 20 * * 1-5 cd /opt/stock_tracker && python3 run_daily.py --market us >> /opt/stock_tracker/logs/us.log 2>&1
# Stock Tracker — 港股盘中信号观察 每15分钟 (港股 09:30-16:00 = UTC 01:30-08:00)
*/15 1-8 * * 1-5 cd /opt/stock_tracker && python3 signal_watch.py >> /opt/stock_tracker/logs/signal.log 2>&1
CRON
) | crontab -

echo "  ✓ 港股: 每工作日 10:00 北京时间"
echo "  ✓ 美股: 每工作日 04:30 北京时间"

# 5. logrotate
echo "[5/5] 配置日志轮转..."
sudo tee /etc/logrotate.d/stock-tracker > /dev/null <<'LOGROTATE'
/opt/stock_tracker/logs/*.log {
    daily
    rotate 14
    compress
    missingok
    notifempty
    copytruncate
}
LOGROTATE
echo "  ✓ 日志保留 14 天"

echo ""
echo "=== 部署完成 ==="
echo ""
echo "后续步骤:"
echo "  1. 编辑告警配置 (飞书/邮件):"
echo "     nano $PROJECT_DIR/data/alert_config.json"
echo ""
echo "  2. 手动测试:"
echo "     cd $PROJECT_DIR && python3 run_daily.py --market all"
echo ""
echo "  3. 查看 cron:"
echo "     crontab -l"
echo ""
echo "  4. 查看日志:"
echo "     tail -f $PROJECT_DIR/logs/hk.log"
echo "     tail -f $PROJECT_DIR/logs/us.log"
echo ""
echo "  5. 初始化历史数据 (首次):"
echo "     cd $PROJECT_DIR && python3 cli.py fetch --init"
