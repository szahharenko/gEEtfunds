# Grant Scorer API

HTTP API на FastAPI, который оценивает эстонские SMB на пригодность к грантам
AIRE (EDIH) и EIS — выдаёт тот же Markdown-вердикт, что и Cowork-скилл
`grant-scorer`.

Архитектура: сервер сам фетчит публичную страницу Inforegister по
регистрационному коду компании, передаёт очищенный текст в Claude API,
получает Markdown-скоркард и отдаёт его клиенту. Результаты кешируются в
SQLite по `(reg_code, language)` — кеш-хит обходится практически бесплатно.

## Структура

```
grant-scorer-api/
├── app/
│   ├── main.py            # FastAPI, маршруты /score /health /cache/*
│   ├── models.py          # Pydantic request/response модели
│   ├── auth.py            # Проверка X-API-Key
│   ├── inforegister.py    # Фетч и очистка HTML Inforegister
│   ├── prompts.py         # System prompt с правилами скоринга
│   ├── cache.py           # SQLite-кеш вердиктов
│   └── claude_client.py   # Обёртка над Anthropic SDK
├── requirements.txt
├── Dockerfile
├── docker-compose.yml
└── .env.example
```

## Установка локально

```bash
cd grant-scorer-api
cp .env.example .env
# отредактируй .env — впиши ANTHROPIC_API_KEY и API_KEY

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

uvicorn app.main:app --reload --port 8000
```

Сервер поднимется на `http://127.0.0.1:8000`. Swagger UI — `/docs`.

## Запуск в Docker

```bash
cp .env.example .env  # заполни ключи
docker compose up -d --build
```

Кеш живёт в named-volume `grant_scorer_data`, не теряется при `docker compose
down`. Чтобы стереть кеш полностью: `docker volume rm grant-scorer-api_grant_scorer_data`.

## Использование

### Health

```bash
curl http://127.0.0.1:8000/health
# {"status":"ok"}
```

### Скоринг

```bash
curl -X POST http://127.0.0.1:8000/score \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $API_KEY" \
  -d '{"company": "12853618", "language": "ru"}'
```

Параметры `company`:
- 8-значный регистрационный код: `12853618`
- Inforegister / Teatmik / e-Äriregister URL — будет извлечён reg-код
- Plain name (`HIGHWAY ENGINEERING OÜ`) — резолвится через Inforegister-поиск

Параметры:
- `language` — `en` (по умолчанию) или `ru`
- `force_refresh` — `true` чтобы пропустить кеш и сделать свежий запрос

Пример ответа:

```json
{
  "reg_code": "12853618",
  "company_name": "HIGHWAY ENGINEERING OÜ",
  "source_url": "https://www.inforegister.ee/en/12853618-HIGHWAY-ENGINEERING-OU/",
  "verdict_markdown": "🏢 HIGHWAY ENGINEERING OÜ ...",
  "model": "claude-opus-4-6",
  "usage": {"input_tokens": 8421, "output_tokens": 1124},
  "cached": false,
  "cached_at": "2026-05-19T11:22:00+00:00"
}
```

При повторном запросе с тем же `(reg_code, language)` в течение TTL ответ
вернётся с `"cached": true` и тем же `cached_at` — Claude-вызов не делается.

### Управление кешем

```bash
# Статистика
curl http://127.0.0.1:8000/cache/stats -H "X-API-Key: $API_KEY"
# {"total_rows": 42, "fresh_rows": 38, "ttl_hours": 24.0, "db_path": "/data/cache.db"}

# Инвалидация одной компании (все языки)
curl -X DELETE http://127.0.0.1:8000/cache/12853618 -H "X-API-Key: $API_KEY"
# {"reg_code":"12853618","language":null,"deleted_rows":2}

# Инвалидация только русской версии
curl -X DELETE "http://127.0.0.1:8000/cache/12853618?language=ru" \
  -H "X-API-Key: $API_KEY"
```

## Кеширование

- Ключ: `(reg_code, language)`. Один и тот же reg_code в разных языках —
  две разные записи.
- TTL: по умолчанию 24 часа (`CACHE_TTL_HOURS` в .env).
- TTL — soft expiry: устаревшая строка остаётся в базе, но `get` возвращает
  None. Так удобнее отлаживать и можно вручную сервить старые данные при
  Anthropic-аварии.
- Сам SQLite-файл указывается через `CACHE_DB_PATH`. В Docker — внутри
  volume `/data/cache.db`. Для multi-instance деплоя замени на Redis.

## Экономика

Один скоринг без кеша: ~8K input + ~1.5K output токенов.
- Opus: $0.10–0.15
- Sonnet: $0.03–0.05
- Haiku: $0.005–0.01

Скоринг из кеша: $0 (только проверка SQLite).

## Замечания

- **Inforegister rate-limit**. Публичная страница, но не злоупотребляй.
  Кеш убирает повторные обращения за один и тот же reg_code в течение TTL.
- **Когда промахивается резолв имени**. Передавай 8-значный код или URL —
  это надёжнее, чем имя компании.
- **CORS**. Если будешь дёргать API с публичного сайта — добавь
  `CORSMiddleware` в `main.py` с whitelist'ом домена.

## Дальше

Идеи:
- CORS middleware с конфигом из env
- Batch-эндпоинт `/score/batch` для пачки кодов
- Background queue (arq / celery) для долгих ответов
- Хранение истории скорингов и сравнение версий
- Webhook callback после готовности
