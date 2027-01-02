const file = require('../config.json');

module.exports = { maxAttempts: 3, baseDelayMs: 1000, maxDelayMs: 60000, jitter: 0, ...file };
