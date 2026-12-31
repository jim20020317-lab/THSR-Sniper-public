# THSR-Sniper

[繁體中文](README.zh-TW.md) · [English](README.md)

改作自 [SeanChangX/THSR-Sniper](https://github.com/SeanChangX/THSR-Sniper)。本版讓 Agent 用 JSON 查高鐵班次，旅客用本機網頁確認行程、訂票及管理排程。可指定候選車次，或只搜尋出發時間以後的班次。

```mermaid
flowchart LR
  A[Agent] --> B[agent.py] --> C[JSON 班次]
  C --> D[確認行程]
  H[旅客] --> D --> E[本機 GUI] --> F[訂票或排程]
```

## Agent 查班次

在專案根目錄使用 Python 3.11 虛擬環境。查車站和時段可以離線執行，查班次才需要 requests 和網路。以下範例查台北到台中，台灣時間 08:00 至 09:00。請替換為實際乘車日期。

```bash
python -m pip install requests==2.32.3
python agent.py stations
python agent.py times
python agent.py timetable --from 2 --to 7 --date 2027-01-10 --time 7 --hours 1
```

先確認 `timetable_available`，再讀取 `matched_trains`。時刻表無法保證有餘票。[AGENTS.md](AGENTS.md) 說明輸出格式、指定車次及錯誤處理。

## 旅客使用 GUI

準備 Node.js 20+，沿用上述 Python 環境。本機模式使用相對路徑，請勿套用前端 Docker 環境變數。

```bash
python -m pip install -r requirements.txt -r auth_service/requirements.txt
cd frontend
npm ci
npm run build
cd ..
python local_web.py
```

開啟 [本機網頁](http://127.0.0.1:3000/)，註冊本機帳號，在個人設定填寫乘車資料。送出前確認日期、票種和候選車次。關閉瀏覽器後排程仍會執行，請保持伺服器運作。

服務也提供 `GET /api/stations`、`GET /api/times` 和 `GET /api/timetable`，詳見 [Agent 指南](AGENTS.md)。請只在可信任的電腦執行。帳號與金鑰位於 `.local-web/`，排程位於 `~/.thsr/`。這些資料、日誌及訂位資訊都不要貼到 Issue 或提交至 Git。

[Docker 與 CLI 參考](docs/reference.zh-TW.md) · [遠端連線](啟動.md) · [Apache 2.0 授權](LICENSE)

本專案與台灣高鐵無隸屬關係。請遵守高鐵訂票規範，訂位結果以官方系統為準。
