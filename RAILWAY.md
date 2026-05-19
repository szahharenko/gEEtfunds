# Деплой на Railway

Пошаговая инструкция: от чистого кода до публичного URL, который будет
дёргаться с `ai.undercover.ee`.

Времени займёт ~10 минут.

## Что понадобится

- Аккаунт на [railway.com](https://railway.com) (логин через GitHub — проще всего)
- GitHub-аккаунт + приватный репо с этим проектом
- Anthropic API key с пополненным балансом
- Подписка Hobby ($5/мес) — бесплатного тира на Railway больше нет с 2023 года

## Шаг 1. Залить код на GitHub

Если репо ещё нет:

```bash
cd grant-scorer-api
git init
git add .
git commit -m "Initial commit: grant scorer API"
# создай приватный репо на github.com (например, svarga-design/grant-scorer-api)
git remote add origin git@github.com:svarga-design/grant-scorer-api.git
git branch -M main
git push -u origin main
```

Проверь, что `.env` НЕ закоммитился (в `.gitignore` он уже есть, но
перепроверь — там твои секреты).

## Шаг 2. Создать проект на Railway

1. Открой [railway.com](https://railway.com), залогинься через GitHub.
2. На дашборде — **New Project** → **Deploy from GitHub repo**.
3. Если репо не виден — нажми **Configure GitHub App**, дай Railway доступ
   к нужному репо.
4. Выбери `grant-scorer-api`.
5. Railway увидит `Dockerfile` и автоматически запустит сборку.

На этой стадии деплой упадёт — это нормально, env vars ещё не выставлены.

## Шаг 3. Выставить переменные окружения

В проекте → **Variables** → **+ New Variable**. Добавь по очереди:

| Variable | Value | Комментарий |
|----------|-------|-------------|
| `ANTHROPIC_API_KEY` | `sk-ant-...` | Из console.anthropic.com |
| `API_KEY` | сгенерируй длинную строку | Это пароль для X-API-Key. Не для Anthropic! |
| `CLAUDE_MODEL` | `claude-opus-4-6` | Или `claude-sonnet-4-6` если хочешь дешевле |
| `CACHE_DB_PATH` | `/data/cache.db` | Путь внутри volume — см. шаг 4 |
| `CACHE_TTL_HOURS` | `24` | Сколько часов держать вердикт в кеше |
| `CORS_ORIGINS` | `https://ai.undercover.ee` | Источники, которым можно звать API |
| `LOG_LEVEL` | `INFO` | Опционально |

Сгенерировать секрет для `API_KEY` — например:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Шаг 4. Прицепить volume для SQLite-кеша

Кеш живёт в SQLite-файле — без volume он будет терятьcя при каждом редеплое.

1. В проекте → твой сервис → вкладка **Volumes** → **+ Volume**.
2. Mount path: `/data`
3. Сохраняй.

После этого Railway автоматически рестартует сервис, и кеш будет жить в
персистентном volume.

> Альтернатива: указать `CACHE_DB_PATH=/data/cache.db` (уже сделано в шаге 3)
> — путь должен совпадать с mount-path volume'а.

## Шаг 5. Открыть публичный URL

1. В проекте → твой сервис → вкладка **Settings** → **Networking**.
2. Нажми **Generate Domain**. Получишь что-то вроде
   `grant-scorer-api-production.up.railway.app`.
3. Можно сразу прицепить свой домен (например `grants-api.undercover.ee`)
   — кнопка **+ Custom Domain**, добавь CNAME в DNS-провайдере.

Порт Railway назначает динамически через `$PORT`. Наш Dockerfile это
учитывает:

```dockerfile
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
```

Если uvicorn хардкодит `--port 8000`, Railway будет возвращать 502
("Application failed to respond"), потому что трафик пойдёт на другой
порт. Если видишь 502 — проверь, что Dockerfile использует именно
`${PORT:-8000}`.

В Settings → Networking → **Target Port** можно явно выставить 8000,
но при правильном `$PORT`-биндинге Railway сам разберётся.

## Шаг 6. Проверить

```bash
# health должен работать без ключа
curl https://grant-scorer-api-production.up.railway.app/health
# {"status":"ok"}

# реальный скоринг
curl -X POST https://grant-scorer-api-production.up.railway.app/score \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <твой API_KEY>" \
  -d '{"company": "12853618", "language": "ru"}'
```

Первый запрос — ~10–15 сек (Claude думает + Inforegister фетч).
Повторный — мгновенно (cache hit).

## Шаг 7. Прицепить к ai.undercover.ee

На фронте:

```javascript
const API_URL = "https://grant-scorer-api-production.up.railway.app";
const API_KEY = "..."; // не клади в публичный JS! проксируй через свой backend

async function scoreCompany(regCode) {
  const r = await fetch(`${API_URL}/score`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-API-Key": API_KEY,
    },
    body: JSON.stringify({ company: regCode, language: "ru" }),
  });
  if (!r.ok) throw new Error(`API error: ${r.status}`);
  const data = await r.json();
  // data.verdict_markdown — рендеришь через marked.js или подобное
  return data;
}
```

> ⚠️ **Не клади `API_KEY` в публичный JS**. Браузер увидит ключ, любой
> сможет скопировать его и расходовать твой Anthropic-баланс. Варианты:
> - Проксируй через свой server-side endpoint на ai.undercover.ee — там
>   и держи ключ.
> - Если фронт SPA без бэкенда — поставь rate-limit на Railway-сервис
>   (через middleware или сторонний сервис вроде Upstash Ratelimit).
> - Минимум: смени ключ периодически и мониторь usage в Anthropic Console.

## Шаг 8. Авто-деплой при пуше в main

Уже включён по умолчанию: пушишь в `main` → Railway пересобирает и катит.
Volume не теряется при редеплое.

Если хочется деплоить только определённую ветку — Settings → **Source** →
смени **Branch**.

## Деньги

- **Railway**: $5/мес Hobby plan (включает $5 кредитов на использование).
  Для одного маленького сервиса с малым трафиком этого ~хватает с запасом.
  Перерасход показывается в реальном времени на дашборде.
- **Anthropic**: ~$0.10–0.15 за скоринг на Opus / $0.03–0.05 на Sonnet.
  Кеш-хит = $0.
- **Inforegister**: бесплатно (публичная страница).

## Что мониторить

В Railway:
- **Metrics** — CPU/RAM/Network.
- **Deployments** → клик на активный деплой → **Logs** — увидишь все
  `cache HIT` / `cache MISS` / `scoring company=...` строки.
- Health check сам не настроен (Dockerfile `HEALTHCHECK` — это для Docker,
  не для Railway). Если нужно — добавь в **Settings → Healthcheck Path: /health**.

В Anthropic Console:
- **Usage** — сколько токенов уходит.
- **Budget alerts** — выставь лимит, чтоб не сюрприз в конце месяца.

## Откат

В **Deployments** — рядом с каждым успешным деплоем кнопка **Redeploy**.
Откатываешься на любой предыдущий ровно одним кликом.

## Дальше

- Прицепить **custom domain** (`grants-api.undercover.ee`) — Settings → Networking.
- Включить **GitHub status checks** (Railway покажет статус деплоя прямо в PR).
- Поставить **rate-limit middleware** (например `slowapi`) — иначе с
  публичным API можно случайно влететь на расходы.
- Прокинуть **Sentry** для error tracking — `pip install sentry-sdk` + 2
  строки в `main.py`.
