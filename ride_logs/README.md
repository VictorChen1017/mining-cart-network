# 搭車記錄

把遊戲 `minescript/ride_logs/` 裡的 `.json` 放到這裡（`.csv` 可以不放）。併入網站：

```
python3 update_network.py dist index.html ride_logs/*.json minescript/高鐵運河站距_手填.csv --dry-run
```

看過報告再拿掉 `--dry-run`。詳細說明見 `minescript/使用說明.md`。
