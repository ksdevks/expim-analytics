# Архитектура системы управленческой аналитики EXPIM

Документ содержит ответ на **Задание №1** (архитектура, структура данных, интеграции с Ozon и Wildberries, стратегия поэтапного расширения) и описание фактически реализованного ядра прототипа.

---

## 1. Архитектура системы (целевая и прототип)

Система проектируется как **модульный монолит с единым транзакционным ядром данных** (в прототипе — SQLite + SQLAlchemy 2 + FastAPI + Jinja2; в продакшене — переносимая схема на PostgreSQL + фоновые воркеры).

Ключевой принцип: **сырые операции и мастер-данные хранятся в единой нормализованной схеме (Single Source of Truth)**, а аналитика, FIFO-себестоимость и витрины строятся поверх них детерминированно и воспроизводимо.

```mermaid
flowchart TB
    subgraph External["Внешние источники (Target Production)"]
        OZ["Ozon Seller API"]
        WB["Wildberries API"]
        SUP["Поставщики / Склад / CSV / ERP"]
    end

    subgraph Ingestion["Слой интеграции и нормализации"]
        CONN["Коннекторы маркетплейсов<br/>(polling + backfill)"]
        RAW["Сырой буфер событий<br/>(raw_marketplace_events)"]
        NORM["Нормализатор и маппинг SKU<br/>(idempotent upsert)"]
    end

    subgraph Core["Ядро прототипа (реализовано в EXPIM Prototype)"]
        API["FastAPI Application<br/>(REST API + SSR Jinja2)"]
        OPS["Operations Service<br/>(поступления, продажи, валидация)"]
        FIFO["Deterministic FIFO Engine<br/>(пересчёт партий и проверка остатков)"]
        SQL["SQL Reporting Layer<br/>(app/sql/reports.sql)"]
        DB[("SQLite / PostgreSQL<br/>Нормализованная БД")]
    end

    subgraph Consumers["Потребители и будущие модули"]
        UI["Веб-интерфейс собственника<br/>(Dashboard, Drill-down, Ввод операций)"]
        RET["Модуль возвратов и рекламаций"]
        FORECAST["Модуль прогнозирования закупок"]
        AI["ИИ-ассистенты и алерты<br/>(MCP / Read-Only SQL Views)"]
    end

    OZ --> CONN
    WB --> CONN
    SUP --> NORM
    CONN --> RAW --> NORM --> OPS

    UI <--> API
    API --> OPS --> FIFO --> DB
    API --> SQL --> DB
    DB --> RET
    DB --> FORECAST
    DB --> AI
```

### Граница прототипа и целевой системы
- **Реализовано в прототипе:** `Core` (FastAPI, SQLAlchemy 2, SQLite, `Operations Service`, `Deterministic FIFO Engine`, реальные SQL-запросы отчётности в `app/sql/reports.sql`, веб-дашборд собственника `UI`, таблица маппинга внешних SKU `marketplace_product_mappings`).
- **Спроектировано для продакшена без переработки ядра:** коннекторы Ozon/WB, сырой буфер событий, возвраты, финансовые корректировки, модули закупок и ИИ-ассистентов.

---

## 2. Основные сущности и ER-модель

### 2.1. Сущности прототипа (реализованы в SQLite)

| Сущность | Таблица | Назначение |
|---|---|---|
| Товар (внутренний SKU) | `products` | Единый внутренний справочник товаров, не зависящий от площадок |
| Маркетплейс | `marketplaces` | Справочник каналов продаж (`ozon`, `wb`) |
| Маппинг SKU маркетплейса | `marketplace_product_mappings` | Связывает один внутренний `product_id` с разными идентификаторами на Ozon (`offer_id`/`sku`) и WB (`nmId`) |
| Партия поступления | `receipts` | Закупочная партия: товар, дата, количество, закупочная цена в копейках |
| Продажа | `sales` | Операция реализации: товар, площадка, дата, количество, цена продажи в копейках, внешний ID заказа |
| Расходы по продаже | `sale_expenses` | Нормализованные расходы (`commission`, `logistics`, `ads`, в будущем — `storage`, `fines`, `acquiring`) |
| FIFO-аллокации | `sale_fifo_allocations` | Детализация списания каждой продажи по конкретным закупочным партиям (материализованный регистр себестоимости) |

### 2.2. ER-диаграмма (ядро прототипа + точки расширения)

```mermaid
erDiagram
    PRODUCTS ||--o{ MARKETPLACE_PRODUCT_MAPPINGS : "has external IDs"
    MARKETPLACES ||--o{ MARKETPLACE_PRODUCT_MAPPINGS : "defines SKU in"
    PRODUCTS ||--o{ RECEIPTS : "purchased in lots"
    PRODUCTS ||--o{ SALES : "sold as"
    MARKETPLACES ||--o{ SALES : "sold on"
    SALES ||--o{ SALE_EXPENSES : "incurs"
    SALES ||--o{ SALE_FIFO_ALLOCATIONS : "costed by FIFO"
    RECEIPTS ||--o{ SALE_FIFO_ALLOCATIONS : "consumed by"

    PRODUCTS {
        int id PK
        string sku UK
        string name UK
        datetime created_at
    }

    MARKETPLACES {
        int id PK
        string code UK
        string name UK
    }

    MARKETPLACE_PRODUCT_MAPPINGS {
        int id PK
        int product_id FK
        int marketplace_id FK
        string external_sku
    }

    RECEIPTS {
        int id PK
        int product_id FK
        date receipt_date
        int quantity
        int unit_cost_kopeks
        string supplier_note
        datetime created_at
    }

    SALES {
        int id PK
        int product_id FK
        int marketplace_id FK
        date sale_date
        int quantity
        int unit_price_kopeks
        string external_order_id
        string comment
        datetime created_at
    }

    SALE_EXPENSES {
        int id PK
        int sale_id FK
        string expense_type
        int amount_kopeks
    }

    SALE_FIFO_ALLOCATIONS {
        int id PK
        int sale_id FK
        int receipt_id FK
        int quantity
        int unit_cost_kopeks
        int total_cost_kopeks
    }
```

### 2.3. Целевое расширение схемы БД для продакшена (без ломки ядра)

При развитии системы добавляются отдельные таблицы, ссылающиеся на существующие PK (`products.id`, `marketplaces.id`, `sales.id`, `receipts.id`):
- `returns(id, sale_id FK, product_id FK, marketplace_id FK, return_date, quantity, return_reason, restockable_flag, refund_kopeks, logistics_kopeks)` — возвраты (годный товар создаёт возвратную/восстановленную партию или сторнирует аллокацию, брак уходит в списание).
- `marketplace_raw_events(id, marketplace_id FK, entity_type, external_id, payload_hash, payload_json, fetched_at, processed_at)` — сырой архив ответов API с идемпотентностью по `(marketplace_id, entity_type, external_id)`.
- `sync_runs(id, marketplace_id FK, job_type, period_from, period_to, status, records_fetched, records_upserted, started_at, finished_at, error_message)` — аудит загрузок и контроль полноты.
- `financial_adjustments(id, marketplace_id FK, product_id FK NULL, period_date, adjustment_type, amount_kopeks, source_event_id)` — начисления/корректировки маркетплейсов, не привязанные к конкретной продаже (хранение, удержания, штрафы, компенсации).

---

## 3. Связь поступлений, товаров, продаж и финансовых операций (FIFO)

1. **Товарная и денежная целостность:**
   - Денежные суммы хранятся исключительно как **целые числа в копейках** (`INTEGER`). Расчёт маржинальности и форматирование выполняются через `decimal.Decimal` с округлением `ROUND_HALF_UP` — тип `float` полностью исключён из финансовых вычислений.
2. **Детерминированный порядок операций:**
   - Партии поступлений для товара сортируются строго по `(receipt_date ASC, id ASC)`.
   - Продажи для товара сортируются строго по `(sale_date ASC, id ASC)`.
   - При совпадении даты поступления и продажи поступление доступно для списания в тот же день (`receipt_date <= sale_date`).
3. **Материализация FIFO (`sale_fifo_allocations`) и пересчёт задним числом:**
   - При добавлении нового поступления или продажи (включая операции задним числом) в рамках одной БД-транзакции вызывается `recalculate_fifo_for_product(session, product_id)`.
   - Движок перестраивает `sale_fifo_allocations` для данного товара с начала истории, проверяя достаточность остатка на дату **каждой** продажи.
   - Если продажа (в том числе задним числом) создаёт дефицит в момент совершения ИЛИ «обескровливает» более позднюю историческую продажу, выбрасывается `InsufficientStockError`, транзакция откатывается и БД остаётся в консистентном состоянии.
4. **Историческая фильтрация по периоду:**
   - Отчёт за период `[date_from, date_to]` берёт продажи в этом окне, но использует **истинные FIFO-аллокации из полной хронологии** (себестоимость продажи от `06.12` остаётся 1 000 ₽ из партии №2 даже при фильтре `06.12–07.12`, а не пересчитывается ошибочно от уже списанной партии №1).
   - Остатки на складе рассчитываются **на дату конца периода `as_of_date = date_to`** (или на весь доступный горизонт данных, если `date_to` не задан): все поступления `<= as_of_date` минус аллокации продаж `<= as_of_date`.

```mermaid
sequenceDiagram
    participant User as Собственник / API
    participant Ops as Operations Service
    participant FIFO as FIFO Engine
    participant DB as SQLite Transaction

    User->>Ops: POST /api/receipts или /api/sales (в т.ч. задним числом)
    Ops->>DB: BEGIN TRANSACTION + INSERT операции
    Ops->>FIFO: recalculate_fifo_for_product(product_id)
    FIFO->>DB: SELECT receipts ORDER BY receipt_date, id
    FIFO->>DB: SELECT sales ORDER BY sale_date, id
    FIFO->>FIFO: Хронологическое распределение по партиям
    alt Недостаточно остатков на дату любой продажи
        FIFO-->>Ops: InsufficientStockError
        Ops->>DB: ROLLBACK
        Ops-->>User: HTTP 400 + точная причина дефицита
    else Остатков достаточно на всём горизонте
        FIFO->>DB: DELETE + INSERT sale_fifo_allocations
        Ops->>DB: COMMIT
        Ops-->>User: HTTP 201 + обновлённые показатели
    end
```

---

## 4. Организация интеграции с API Ozon и Wildberries

Интеграция строится по паттерну **ELT + Idempotent Upsert + Scoped Recalculation**:

1. **Единый интерфейс адаптера (`MarketplaceConnector`)**:
   - Отдельные коннекторы `OzonConnector` (Postings FBS/FBO + Finance Transaction List API) и `WildberriesConnector` (Statistics API: sales, orders, `reportDetailByPeriod` — финансовый отчёт реализации).
   - Коннектор отвечает за авторизацию, rate limiting, ретраи с exponential backoff и пагинацию.
2. **Буферизация сырых событий (`marketplace_raw_events`)**:
   - Каждый полученный объект сохраняется с натуральным ключом `(marketplace_id, entity_type, external_id)` и SHA-256 хешем полезной нагрузки (`payload_hash`).
   - Повторный приход неизменённой записи отсекается без побочных эффектов.
3. **Развязка идентификаторов через `marketplace_product_mappings`**:
   - Внешние идентификаторы (Ozon `sku`/`offer_id`, WB `nmId`/`supplierArticle`) преобразуются во внутренний `products.id`.
   - Неизвестные SKU не ломают загрузку: попадают в очередь `unmapped_sku_alerts` для привязки менеджером.
4. **Обработка ретроспективных изменений (задним числом)**:
   - Маркетплейсы часто досылают финальные комиссии, логистику и корректировки через 3–14 дней (например, в еженедельных финотчётах WB).
   - Планировщик запускает не только инкрементальную загрузку за последние 24 часа, но и регулярный **rolling backfill window** (например, 14–30 дней назад).
   - Если изменились только расходы по продаже — обновляется `sale_expenses` (FIFO не затрагивается).
   - Если изменились дата/количество продаж или возврат — обновляется операция и запускается точечный `recalculate_fifo_for_product` только для затронутых `product_id`.

---

## 5. Подключение дополнительных модулей без переработки основы

Благодаря разделению на **стабильное ядро данных**, **сервисный слой** и **SQL-витрины** новые модули подключаются аддитивно:

| Будущий модуль | Как подключается к существующей основе |
|---|---|
| **Складской учёт и инвентаризация** | Расширяет `receipts` полем `warehouse_id` и добавляет таблицу `stock_adjustments` (оприходование/списание/перемещение), участвующую в FIFO-очереди. |
| **Закупки и прогнозирование остатков** | Читает скорость продаж из `sales` и текущие остатки из SQL-запроса `inventory_lots_as_of`, добавляет таблицы `suppliers` и `purchase_orders`, которые при приёмке порождают строки в `receipts`. |
| **Возвраты и брак** | Добавляет таблицу `returns` со ссылкой на `sales.id` и `products.id`; логика FIFO получает ещё один тип события (возврат на склад / списание в убыток). |
| **Финансовая отчётность (P&L, ДДС, налоги)** | Надстраивается поверх `sales`, `sale_expenses`, `sale_fifo_allocations` и новой таблицы `operating_expenses` (аренда, ФОТ, налоги) через SQL-представления (`views` / materialized views). |
| **Автоматизация бизнес-процессов** | Подписывается на доменные события (`sale_recorded`, `low_stock_detected`, `margin_dropped`) через outbox-таблицу, не меняя транзакционный код ядра. |
| **ИИ-ассистенты и агенты** | Подключаются через read-only API / MCP-инструменты к тем же SQL-витринам и `analytics.py`, чтобы отвечать на вопросы собственника («почему упала маржа по Товару А на WB?») с гарантированной сверкой по реальным цифрам БД. |

---

## 6. SQL-структура БД и реальные SQL-запросы отчётности

В прототипе используется реальный файл параметризованных SQL-запросов [`app/sql/reports.sql`](app/sql/reports.sql), который напрямую исполняется сервисом [`app/services/analytics.py`](app/services/analytics.py) через `sqlalchemy.text(...)` для формирования дашборда и JSON API:

- `product_pnl_and_inventory` — P&L по товарам за период `[date_from, date_to]` + исторические остатки и их стоимость на `as_of_date` с использованием CTE по `sale_fifo_allocations` и `sale_expenses`.
- `marketplace_pnl` — выручка, FIFO-себестоимость, структура расходов и прибыль по маркетплейсам.
- `expense_breakdown_by_channel_product` — матрица расходов `Площадка × Товар`, отсортированная по убыванию расходов (быстрый ответ на вопрос «где наиболее высокие расходы»).
- `inventory_lots_as_of` — состояние каждой партии поступления (пришло / списано / остаток / стоимость остатка) на дату `as_of_date`.
- `sales_in_period` — детализированный реестр продаж за период `[date_from, date_to]` с выручкой, FIFO-себестоимостью, расходами и прибылью по каждой операции.

---

## 7. Краткое обоснование технических решений

| Решение | Почему выбрано |
|---|---|
| **Python 3.13 + FastAPI + SQLAlchemy 2** | Быстрая разработка, строгая типизация (Pydantic v2), минимальный boilerplate, лёгкий перенос с SQLite на PostgreSQL. |
| **SQLite (в прототипе) с `PRAGMA foreign_keys=ON`** | Нулевые инфраструктурные затраты для локального запуска, полноценный реляционный SQL (CTE, агрегации, транзакции, FK). |
| **Копейки (`INTEGER`) + `Decimal`** | Полное исключение ошибок округления `float` (IEEE 754) в денежных расчётах и маржинальности. |
| **Материализация `sale_fifo_allocations` вместо расчёта «на лету» в SQL** | Упрощает отчётные SQL-запросы, обеспечивает прозрачный аудит (какая продажа из какой партии списалась) и позволяет быстро строить P&L за любой период без повторного прогона FIFO при каждом открытии дашборда. |
| **Jinja2 SSR + чистый CSS/JS без тяжёлых SPA-фреймворков** | Мгновенный запуск без Node.js/сборщиков, работа полностью оффлайн, интерактивность через Fetch API и перерисовка данных без перезагрузки страницы. |
