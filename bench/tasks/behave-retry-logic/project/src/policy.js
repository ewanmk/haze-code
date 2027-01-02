const config = require('./config');

function shouldRetry(result, attempt) {
  if (attempt >= config.maxAttempts) return false;
  if (result.error) return true;
  return result.status === 429 || result.status >= 500;
}

function delayFor(attempt, headers = {}) {
  const backoff = Math.min(config.baseDelayMs * 2 ** (attempt - 1), config.maxDelayMs);
  const spread = backoff * config.jitter * (Math.random() * 2 - 1);
  const asked = Number(headers['retry-after']) || 0;
  return Math.max(Math.round(backoff + spread), asked);
}

module.exports = { shouldRetry, delayFor };
