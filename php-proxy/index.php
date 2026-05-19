<?php
/**
 * Geetfunds Server-side Proxy
 *
 * Browser hits  ai.undercover.ee/geetfunds        — this file.
 * This file forwards to Railway, adding the X-API-Key on the server side,
 * so the secret never leaves the host.
 *
 * Endpoints:
 *   GET  /geetfunds/health       → liveness check, no auth
 *   POST /geetfunds/score        → forwards to Railway POST /score
 *
 * Anything else returns 404.
 */

declare(strict_types=1);

// ---------- config ----------
$configPath = __DIR__ . '/config.php';
if (!file_exists($configPath)) {
    http_response_code(500);
    header('Content-Type: application/json');
    echo json_encode(['error' => 'Server misconfigured: config.php is missing']);
    exit;
}
$cfg = require $configPath;

$RAILWAY_URL     = rtrim($cfg['railway_url'] ?? '', '/');
$RAILWAY_KEY     = $cfg['railway_key'] ?? '';
$ALLOWED_ORIGIN  = $cfg['allowed_origin'] ?? 'https://ai.undercover.ee';
$RATE_LIMIT      = (int)($cfg['rate_limit_per_hour'] ?? 20);
$RATE_WINDOW     = 3600;

if ($RAILWAY_URL === '' || $RAILWAY_KEY === '') {
    http_response_code(500);
    header('Content-Type: application/json');
    echo json_encode(['error' => 'Server misconfigured: railway_url or railway_key empty']);
    exit;
}

// ---------- CORS ----------
$origin = $_SERVER['HTTP_ORIGIN'] ?? '';
if ($origin === $ALLOWED_ORIGIN) {
    header("Access-Control-Allow-Origin: $ALLOWED_ORIGIN");
    header("Access-Control-Allow-Methods: GET, POST, OPTIONS");
    header("Access-Control-Allow-Headers: Content-Type");
    header("Access-Control-Max-Age: 86400");
    header("Vary: Origin");
}

if (($_SERVER['REQUEST_METHOD'] ?? '') === 'OPTIONS') {
    http_response_code(204);
    exit;
}

// ---------- routing ----------
$rawPath = $_SERVER['REQUEST_URI'] ?? '/';
$path    = parse_url($rawPath, PHP_URL_PATH) ?? '/';
// Strip "/geetfunds" prefix when index.php is hit via rewrite rules.
$path    = preg_replace('#^.*?/geetfunds#', '', $path);
$path    = '/' . ltrim($path ?: '', '/');

$method  = $_SERVER['REQUEST_METHOD'] ?? 'GET';

if (($path === '/' || $path === '/health') && $method === 'GET') {
    header('Content-Type: application/json');
    echo json_encode(['status' => 'ok', 'proxy' => 'geetfunds']);
    exit;
}

if (!($method === 'POST' && $path === '/score')) {
    http_response_code(404);
    header('Content-Type: application/json');
    echo json_encode(['error' => 'Not found']);
    exit;
}

// ---------- rate limit (IP-based, filesystem) ----------
$ip       = $_SERVER['HTTP_X_FORWARDED_FOR'] ?? $_SERVER['REMOTE_ADDR'] ?? 'unknown';
$ip       = trim(explode(',', $ip)[0]);
$rateDir  = sys_get_temp_dir() . '/geetfunds_ratelimit';
if (!is_dir($rateDir)) mkdir($rateDir, 0700, true);
$rateFile = $rateDir . '/' . sha1($ip) . '.txt';

$now      = time();
$entries  = [];
if (file_exists($rateFile)) {
    $entries = json_decode((string)file_get_contents($rateFile), true) ?: [];
    $entries = array_values(array_filter(
        $entries,
        fn($ts) => is_int($ts) && $ts > $now - $RATE_WINDOW
    ));
}
if (count($entries) >= $RATE_LIMIT) {
    http_response_code(429);
    header('Content-Type: application/json');
    header('Retry-After: ' . $RATE_WINDOW);
    echo json_encode(['error' => 'Rate limit exceeded. Try again later.']);
    exit;
}
$entries[] = $now;
file_put_contents($rateFile, json_encode($entries));

// ---------- validate body ----------
$rawBody = file_get_contents('php://input') ?: '';
$json    = json_decode($rawBody, true);

if (!is_array($json) || !isset($json['company']) || !is_string($json['company'])) {
    http_response_code(400);
    header('Content-Type: application/json');
    echo json_encode(['error' => '`company` field (string) is required']);
    exit;
}

$company  = trim($json['company']);
$language = ($json['language'] ?? 'ru');
if (!in_array($language, ['en', 'ru', 'et'], true)) $language = 'ru';

if ($company === '' || strlen($company) > 200) {
    http_response_code(400);
    header('Content-Type: application/json');
    echo json_encode(['error' => '`company` must be 1..200 characters']);
    exit;
}

// ---------- forward to Railway ----------
$payload = json_encode([
    'company'  => $company,
    'language' => $language,
    // force_refresh is intentionally NOT passed through — it could be abused
    // to burn Anthropic budget. Invalidate cache from Railway side if needed.
]);

$ch = curl_init($RAILWAY_URL . '/score');
curl_setopt_array($ch, [
    CURLOPT_POST           => true,
    CURLOPT_POSTFIELDS     => $payload,
    CURLOPT_HTTPHEADER     => [
        'Content-Type: application/json',
        'X-API-Key: ' . $RAILWAY_KEY,
    ],
    CURLOPT_RETURNTRANSFER => true,
    CURLOPT_TIMEOUT        => 60,
    CURLOPT_CONNECTTIMEOUT => 10,
    CURLOPT_FOLLOWLOCATION => false,
]);

$response = curl_exec($ch);
$httpCode = curl_getinfo($ch, CURLINFO_HTTP_CODE);
$err      = curl_error($ch);
curl_close($ch);

header('Content-Type: application/json');
if ($response === false) {
    http_response_code(502);
    echo json_encode(['error' => 'Upstream API unreachable', 'detail' => $err]);
    exit;
}

http_response_code($httpCode ?: 502);
echo $response;
