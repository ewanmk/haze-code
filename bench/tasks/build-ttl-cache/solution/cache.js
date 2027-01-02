function createCache({ max = Infinity, ttl = 0, now = Date.now, onEvict } = {}) {
  if (max !== Infinity && !(Number.isInteger(max) && max > 0)) throw new RangeError('max must be a positive integer');
  const map = new Map();
  const pending = new Map();

  const drop = (key, reason) => {
    const entry = map.get(key);
    map.delete(key);
    if (onEvict) onEvict(key, entry.value, reason);
  };
  const live = (key) => {
    const entry = map.get(key);
    if (!entry) return undefined;
    if (now() >= entry.expires) {
      drop(key, 'expired');
      return undefined;
    }
    return entry;
  };
  const purge = () => { for (const key of [...map.keys()]) live(key); };

  const cache = {
    set(key, value, options = {}) {
      const life = options.ttl ?? ttl;
      map.delete(key);
      if (map.size >= max) purge();
      while (map.size >= max) drop(map.keys().next().value, 'lru');
      map.set(key, { value, expires: life ? now() + life : Infinity });
      return cache;
    },
    get(key) {
      const entry = live(key);
      if (!entry) return undefined;
      map.delete(key);
      map.set(key, entry);
      return entry.value;
    },
    has: (key) => live(key) !== undefined,
    delete: (key) => live(key) !== undefined && map.delete(key),
    clear: () => map.clear(),
    keys() {
      purge();
      return [...map.keys()].reverse();
    },
    get size() {
      purge();
      return map.size;
    },
    getOrSet(key, loader, options) {
      if (live(key)) return Promise.resolve(cache.get(key));
      if (!pending.has(key)) {
        pending.set(key, Promise.resolve().then(loader).then(
          (value) => { pending.delete(key); cache.set(key, value, options); return value; },
          (error) => { pending.delete(key); throw error; },
        ));
      }
      return pending.get(key);
    },
  };
  return cache;
}

module.exports = { createCache };
