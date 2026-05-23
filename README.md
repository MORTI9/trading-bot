HEAD
# Sentinel-M — инфраструктура (роль 1)

Адаптивный мультиагентный комплекс для ArenaGo. Этот репозиторий содержит **ядро**: БД, event loop, Docker/CI. Бизнес-логика ролей 2–5 живёт в `src/modules/`.

## Структура

```
src/
  main.py           # только цикл — не менять логику модулей здесь
  database.py       # SQLAlchemy, /data/trading_bot.db
  modules/
    market.py       # роль 2 — цены
    rag.py          # роль 2 — RAG-контекст
    llm.py          # роль 3 — ИИ-коллегия
    risk.py         # роль 4 — риск-менеджер
    arenago.py      # роль 5 — биржа + on_startup()
mocks/
  context.json      # локальная заглушка для RAG (опционально)
```

## Правила для команды

1. **Меняйте только свой файл** в `src/modules/`.
2. **Не ломайте сигнатуры** async-функций (имя, аргументы, тип возврата `dict`).
3. Пишите в БД через `database.py`: `SessionLocal`, модели, `write_system_log()`.
4. Порядок шагов в `main.py` → `run_cycle()` **фиксирован**.

## JSON-контракты между шагами

### 1. `get_market_data()` → роль 2 (`market.py`)

**Выход:**

```json
{
  "symbol": "SBER",
  "price": 285.4,
  "bid": 285.35,
  "ask": 285.45,
  "volume": 1250000,
  "timestamp": "2026-05-20T12:00:00Z"
}
```

| Поле | Тип | Обязательно |
|------|-----|-------------|
| `symbol` | string | да |
| `price` | number | да |
| `bid`, `ask`, `volume`, `timestamp` | — | рекомендуется |

---

### 2. `get_rag_context(market)` → роль 2 (`rag.py`)

**Вход:** объект из шага 1.

**Выход:**

```json
{
  "symbol": "SBER",
  "context": "текстовое описание похожих ситуаций в истории",
  "similar_patterns": 3,
  "historical_stats": {
    "avg_return_5d": 0.012,
    "volatility": 0.18
  }
}
```

Локальная разработка: положите `mocks/context.json` — `rag.py` подхватит его автоматически.

---

### 3. `get_llm_decision(market, rag)` → роль 3 (`llm.py`)

**Выход:**

```json
{
  "action": "buy",
  "symbol": "SBER",
  "reasoning": "обоснование коллегии",
  "confidence": 0.85,
  "agents": {
    "quant": { "vote": "buy", "confidence": 0.8 },
    "historian": { "vote": "hold", "confidence": 0.7 },
    "strategist": { "vote": "buy", "confidence": 0.9 }
  }
}
```

| `action` | Значение |
|----------|----------|
| `buy`, `sell`, `hold` | команда для риск-модуля |

---

### 4. `calculate_risk(decision)` → роль 4 (`risk.py`)

**Выход:**

```json
{
  "approved": true,
  "max_position_pct": 5.0,
  "stop_loss_pct": 2.0,
  "take_profit_pct": 4.0,
  "original_action": "buy",
  "adjusted_quantity": 10
}
```

Если `approved: false` — роль 5 не выставляет ордер.

---

### 5. `execute_order(decision, risk, market)` → роль 5 (`arenago.py`)

**Выход:**

```json
{
  "status": "filled",
  "symbol": "SBER",
  "side": "buy",
  "quantity": 10,
  "price": 285.4,
  "external_id": "arenago-order-123"
}
```

| `status` | Смысл |
|----------|--------|
| `skipped` | hold или риск отклонил |
| `mock_open` / `open` | ордер создан |
| `filled` | сделка исполнена → писать в `trades` |

---

### 6. `on_startup()` → роль 5 (`arenago.py`)

Вызывается **один раз** до цикла. Сейчас: читает `open_orders` из SQLite и логирует.

**Выход:** список ордеров:

```json
[
  {
    "id": 1,
    "external_id": null,
    "symbol": "SBER",
    "side": "buy",
    "quantity": 10,
    "price": 285.4,
    "status": "open"
  }
]
```

Роль 5 дописывает: сверку с ArenaGo, отмену «зависших», восстановление позиций.

---

## База данных (`/data/trading_bot.db`)

| Таблица | Кто пишет |
|---------|-----------|
| `price_history` | роль 2 |
| `llm_decisions` | роль 3 |
| `open_orders` | роль 5 |
| `trades` | роль 5 (после fill) |
| `system_logs` | все |

## Запуск

**Локально:**

```powershell
py -m pip install -r requirements.txt
$env:TRADING_BOT_DATA_DIR = ".\data"
$env:CYCLE_INTERVAL_SEC = "60"
py src\main.py
```

**Docker:**

```bash
docker build -t sentinel-m .
docker run -d -v /var/lib/trading-bot/data:/data --name trading-bot sentinel-m
```

## GitLab CI

Пайплайн **не запускается сам** при каждом коммите — после push появляется запись в **CI/CD → Pipelines** с кнопками ▶ (manual):

1. **build** — собрать и отправить Docker-образ в registry (нажать ▶).
2. **deploy** — выкатить бота на runner (только ветка `main`, после успешного build).
3. **stop_bot** — остановить контейнер (кнопка в том же пайплайне или в **Deployments → production**).

В **Deployments → Environments → production** доступны Restart / Stop, если в GitLab задана переменная `ENABLE_OPS_BUTTONS=yes` (в `.gitlab-ci.yml` уже прописана).

Volume при деплое: `HOST_DATA_PATH:/data` (переменная CI или путь по умолчанию в job).

## Переменные окружения

| Переменная | По умолчанию | Описание |
|------------|--------------|----------|
| `TRADING_BOT_DATA_DIR` | `/data` | каталог с `trading_bot.db` |
| `CYCLE_INTERVAL_SEC` | `60` | пауза между циклами |
=======
# team-34



## Getting started

To make it easy for you to get started with GitLab, here's a list of recommended next steps.

Already a pro? Just edit this README.md and make it your own. Want to make it easy? [Use the template at the bottom](#editing-this-readme)!

## Add your files

* [Create](https://docs.gitlab.com/user/project/repository/web_editor/#create-a-file) or [upload](https://docs.gitlab.com/user/project/repository/web_editor/#upload-a-file) files
* [Add files using the command line](https://docs.gitlab.com/topics/git/add_files/#add-files-to-a-git-repository) or push an existing Git repository with the following command:

```
cd existing_repo
git remote add origin https://hackaton.gitlab.yandexcloud.net/hackathon/team-34.git
git branch -M main
git push -uf origin main
```

## Integrate with your tools

* [Set up project integrations](https://hackaton.gitlab.yandexcloud.net/hackathon/team-34/-/settings/integrations)

## Collaborate with your team

* [Invite team members and collaborators](https://docs.gitlab.com/user/project/members/)
* [Create a new merge request](https://docs.gitlab.com/user/project/merge_requests/creating_merge_requests/)
* [Automatically close issues from merge requests](https://docs.gitlab.com/user/project/issues/managing_issues/#closing-issues-automatically)
* [Enable merge request approvals](https://docs.gitlab.com/user/project/merge_requests/approvals/)
* [Set auto-merge](https://docs.gitlab.com/user/project/merge_requests/auto_merge/)

## Test and Deploy

Use the built-in continuous integration in GitLab.

* [Get started with GitLab CI/CD](https://docs.gitlab.com/ci/quick_start/)
* [Analyze your code for known vulnerabilities with Static Application Security Testing (SAST)](https://docs.gitlab.com/user/application_security/sast/)
* [Deploy to Kubernetes, Amazon EC2, or Amazon ECS using Auto Deploy](https://docs.gitlab.com/topics/autodevops/requirements/)
* [Use pull-based deployments for improved Kubernetes management](https://docs.gitlab.com/user/clusters/agent/)
* [Set up protected environments](https://docs.gitlab.com/ci/environments/protected_environments/)

***

# Editing this README

When you're ready to make this README your own, just edit this file and use the handy template below (or feel free to structure it however you want - this is just a starting point!). Thanks to [makeareadme.com](https://www.makeareadme.com/) for this template.

## Suggestions for a good README

Every project is different, so consider which of these sections apply to yours. The sections used in the template are suggestions for most open source projects. Also keep in mind that while a README can be too long and detailed, too long is better than too short. If you think your README is too long, consider utilizing another form of documentation rather than cutting out information.

## Name
Choose a self-explaining name for your project.

## Description
Let people know what your project can do specifically. Provide context and add a link to any reference visitors might be unfamiliar with. A list of Features or a Background subsection can also be added here. If there are alternatives to your project, this is a good place to list differentiating factors.

## Badges
On some READMEs, you may see small images that convey metadata, such as whether or not all the tests are passing for the project. You can use Shields to add some to your README. Many services also have instructions for adding a badge.

## Visuals
Depending on what you are making, it can be a good idea to include screenshots or even a video (you'll frequently see GIFs rather than actual videos). Tools like ttygif can help, but check out Asciinema for a more sophisticated method.

## Installation
Within a particular ecosystem, there may be a common way of installing things, such as using Yarn, NuGet, or Homebrew. However, consider the possibility that whoever is reading your README is a novice and would like more guidance. Listing specific steps helps remove ambiguity and gets people to using your project as quickly as possible. If it only runs in a specific context like a particular programming language version or operating system or has dependencies that have to be installed manually, also add a Requirements subsection.

## Usage
Use examples liberally, and show the expected output if you can. It's helpful to have inline the smallest example of usage that you can demonstrate, while providing links to more sophisticated examples if they are too long to reasonably include in the README.

## Support
Tell people where they can go to for help. It can be any combination of an issue tracker, a chat room, an email address, etc.

## Roadmap
If you have ideas for releases in the future, it is a good idea to list them in the README.

## Contributing
State if you are open to contributions and what your requirements are for accepting them.

For people who want to make changes to your project, it's helpful to have some documentation on how to get started. Perhaps there is a script that they should run or some environment variables that they need to set. Make these steps explicit. These instructions could also be useful to your future self.

You can also document commands to lint the code or run tests. These steps help to ensure high code quality and reduce the likelihood that the changes inadvertently break something. Having instructions for running tests is especially helpful if it requires external setup, such as starting a Selenium server for testing in a browser.

## Authors and acknowledgment
Show your appreciation to those who have contributed to the project.

## License
For open source projects, say how it is licensed.

## Project status
If you have run out of energy or time for your project, put a note at the top of the README saying that development has slowed down or stopped completely. Someone may choose to fork your project or volunteer to step in as a maintainer or owner, allowing your project to keep going. You can also make an explicit request for maintainers.
>>>>>>> 8d743cc83109d1c02d9e88ce1d2e50d4efe41068
