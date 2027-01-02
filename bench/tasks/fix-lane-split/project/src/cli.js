'use strict';

const fs = require('fs');
const path = require('path');
const { formatTask, formatList } = require('./core');
const { loadConfig } = require('./config');
const { loadStore, saveStore } = require('./persist');
const { TaskService } = require('./service');
const report = require('./report');

const HELP = `usage: tasklane [--file FILE] [--today DATE] <command>
  add TITLE [--tag T]... [--due DATE] [--priority P] [--repeat RULE]
  list [query...]            done ID          reopen ID
  edit ID [--title T] [--priority P] [--due DATE|none] [--repeat RULE|none]
  tag ID [+tag|-tag]...      rename-tag OLD NEW
  postpone ID DAYS           check ID TEXT    tick ID NUMBER
  rm ID                      stats            week
  run SCRIPT`;

function splitWords(line) {
  const words = [];
  const pattern = /"([^"]*)"|(\S+)/g;
  let match;
  while ((match = pattern.exec(line))) words.push(match[1] !== undefined ? match[1] : match[2]);
  return words;
}

function parseOptions(args) {
  const words = [];
  const options = { tags: [] };
  for (let i = 0; i < args.length; i += 1) {
    const arg = args[i];
    if (!arg.startsWith('--')) {
      words.push(arg);
      continue;
    }
    const name = arg.slice(2);
    const value = args[i + 1];
    if (value === undefined) throw new Error(`--${name} needs a value`);
    i += 1;
    if (name === 'tag') options.tags.push(value);
    else if (['due', 'priority', 'repeat', 'title'].includes(name)) options[name] = value;
    else throw new Error(`unknown option --${name}`);
  }
  return { words, options };
}

function toId(text) {
  const id = Number(String(text).replace(/^#/, ''));
  if (!Number.isInteger(id) || id < 1) throw new Error(`not a task number: ${text}`);
  return id;
}

function execute(service, config, argv, io) {
  const [command, ...rest] = argv;
  const show = (task) => io.out(formatTask(task, service.today, config));
  if (command === 'list') return io.out(formatList(service.list(rest.join(' ')), service.today, config));
  if (command === 'echo') return io.out(rest.join(' '));
  if (command === 'stats') return io.out(report.stats(service));
  if (command === 'week') return io.out(report.weekly(service, config));
  if (command === 'tag') {
    const [id, ...changes] = rest;
    const add = changes.filter((c) => !c.startsWith('-')).map((c) => c.replace(/^\+/, ''));
    const remove = changes.filter((c) => c.startsWith('-')).map((c) => c.slice(1));
    return show(service.tag(toId(id), add, remove));
  }
  const { words, options } = parseOptions(rest);
  switch (command) {
    case 'add':
      return show(service.add(words.join(' '), { priority: config.defaultPriority, ...options }));
    case 'done': {
      const { task, next } = service.complete(toId(words[0]));
      show(task);
      if (next) show(next);
      return undefined;
    }
    case 'reopen':
      return show(service.reopen(toId(words[0])));
    case 'edit':
      return show(service.edit(toId(words[0]), options));
    case 'rename-tag':
      return io.out(`${service.renameTag(words[0], words[1])} tasks retagged`);
    case 'postpone':
      return show(service.postpone(toId(words[0]), Number(words[1] || 1)));
    case 'check':
      return show(service.check(toId(words[0]), words.slice(1).join(' ')));
    case 'tick':
      return show(service.tick(toId(words[0]), Number(words[1])));
    case 'rm':
      return io.out(`removed #${service.remove(toId(words[0])).id}`);
    default:
      throw new Error(`unknown command: ${command}`);
  }
}

function runScript(service, config, file, io) {
  const lines = fs.readFileSync(file, 'utf8').split(/\r?\n/);
  for (const [index, line] of lines.entries()) {
    const words = splitWords(line.trim());
    if (!words.length || words[0].startsWith('#')) continue;
    try {
      execute(service, config, words, io);
    } catch (error) {
      throw new Error(`line ${index + 1}: ${error.message}`);
    }
  }
}

function run(argv, io) {
  const args = [...argv];
  let file = null;
  let today = new Date().toISOString().slice(0, 10);
  while (args[0] === '--file' || args[0] === '--today') {
    const [name, value] = args.splice(0, 2);
    if (name === '--file') file = value;
    else today = value;
  }
  if (!args.length) {
    io.out(HELP);
    return 0;
  }
  try {
    const config = loadConfig(file ? path.dirname(path.resolve(file)) : process.cwd());
    const target = file || config.file;
    const service = new TaskService(loadStore(target), today);
    if (args[0] === 'run') runScript(service, config, args[1], io);
    else execute(service, config, args, io);
    saveStore(target, service.store);
    return 0;
  } catch (error) {
    io.err(`error: ${error.message}`);
    return 1;
  }
}

module.exports = { run, splitWords, HELP };
