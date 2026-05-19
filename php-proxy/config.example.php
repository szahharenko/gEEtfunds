<?php
/**
 * Geetfunds proxy config.
 *
 * Copy this file to config.php and fill in your values.
 * Both files are protected from direct access by .htaccess.
 */

return [
    // Public URL of your Railway-deployed grant-scorer-api
    'railway_url'         => 'https://xxxx-production.up.railway.app',

    // X-API-Key value set in Railway env (NOT your Anthropic key)
    'railway_key'         => 'xx-xx-xx-xx',

    // Browser origin allowed for CORS. Strict match.
    'allowed_origin'      => 'https://ai.undercover.ee',

    // Hourly request cap per IP (cheap fuse against abuse).
    'rate_limit_per_hour' => 20,
];
