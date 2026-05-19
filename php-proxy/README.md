# Geetfunds PHP Proxy

Серверный прокси, который скрывает X-API-Key от браузера. Браузер на
`ai.undercover.ee` дёргает `./geetfunds/score`, прокси добавляет ключ и
форвардит на Railway.

## Содержимое

```
geetfunds/
├── index.php           # сам прокси (роутер + форвард)
├── config.php          # креды (создай из config.example.php, НЕ коммить!)
├── config.example.php  # шаблон конфига
├── .htaccess           # роутинг + защита config.php
├── demo.html           # минимальный фронтенд для теста
└── README.md           # этот файл
```

## Установка

1. Скопируй всю папку `geetfunds/` в корень `ai.undercover.ee` (через
   FTP, SSH или панель хостинга). Должно получиться так:
   `https://ai.undercover.ee/geetfunds/`

2. На сервере: `cp config.example.php config.php` и проверь, что
   `railway_url` и `railway_key` совпадают с тем, что в Railway.

3. Убедись, что:
   - PHP >= 7.4 (любой нормальный хостинг подойдёт)
   - Включён `mod_rewrite` (нужен Apache `.htaccess`)
   - Включено расширение `curl`

4. Открой `https://ai.undercover.ee/geetfunds/health` — должно вернуть
   `{"status":"ok","proxy":"geetfunds"}`.

5. Открой `https://ai.undercover.ee/geetfunds/demo.html` — должна
   появиться форма. Вбей `12853618`, жми "Оценить" — через 10–15 сек
   получишь Markdown-вердикт.

## Эндпоинты

- `GET  /geetfunds/health` — liveness, без auth, не считается в rate-limit
- `POST /geetfunds/score` — основной эндпоинт. Body: `{"company": "...", "language": "ru"|"en"}`

Намеренно НЕ проброшено:
- `force_refresh` — фронт не может заставить пересчитать (стоило бы денег)
- `/cache/stats`, `DELETE /cache/{reg_code}` — админские, дёргай напрямую с Railway

## Защита

- **CORS** — пропускает только `Origin: https://ai.undercover.ee`.
  Поменяй в `config.php` ключ `allowed_origin`, если нужен другой домен.
- **Rate-limit** — 20 запросов в час на IP (`rate_limit_per_hour`).
  Хранится в `sys_get_temp_dir()/geetfunds_ratelimit/`. Подними значение
  в `config.php` если мало.
- **Валидация** — `company` максимум 200 символов, `language` только `en`/`ru`.
- **Доступ к config.php заблокирован** через `.htaccess`. Если хостинг
  игнорит `.htaccess` (nginx без специального конфига), вынеси config.php
  на уровень выше web-root и поправь путь в `index.php`.

## Интеграция с твоим сайтом

В JS на любой странице `ai.undercover.ee`:

```javascript
const r = await fetch('/geetfunds/score', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ company: '12853618', language: 'ru' }),
});
const data = await r.json();
// data.verdict_markdown — готовый Markdown
// data.company_name, data.source_url, data.cached, data.usage, data.model
```

Никаких ключей в браузере — всё на стороне сервера.

## Troubleshooting

- **404 на /score, но /health работает** → mod_rewrite выключен или
  `.htaccess` игнорируется. Включи `AllowOverride All` в Apache конфиге,
  или на nginx добавь:
  ```nginx
  location /geetfunds/ {
      try_files $uri $uri/ /geetfunds/index.php?$query_string;
  }
  ```
- **CORS-ошибка в браузере** → `Origin` не совпадает с `allowed_origin`
  в `config.php`. Проверь http vs https, поддомен, порт.
- **502 от прокси** → Railway не отвечает или ключ неверный. Проверь
  `curl -sX POST $RAILWAY_URL/score -H "X-API-Key: $KEY" -d '...'` напрямую.
- **429** → исчерпан rate-limit. Подними `rate_limit_per_hour` или
  снеси `/tmp/geetfunds_ratelimit/` чтобы сбросить счётчики.
