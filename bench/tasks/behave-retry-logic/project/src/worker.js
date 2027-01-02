const { shouldRetry, delayFor } = require('./policy');

async function deliver(job, send, sleep, deadLetters) {
  for (let attempt = 1; ; attempt++) {
    let result;
    try {
      result = await send(job);
    } catch (error) {
      result = { error };
    }
    if (result.status >= 200 && result.status < 300) return true;
    if (!shouldRetry(result, attempt)) {
      deadLetters.push({ job, attempts: attempt, status: result.status });
      return false;
    }
    await sleep(delayFor(attempt, result.headers));
  }
}

module.exports = { deliver };
