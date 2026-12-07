// PreToolUse hook: stop an action that breaks a workspace invariant while it is being taken.
// Contract: docs/exo-guard.md. Cards: guard-cards.json. Node built-ins only.
//
// Acts only inside a workspace (walking up to .exocortex/instance.toml). Two strengths: deny
// and annotate. Fail-open: anything unexpected (bad stdin, broken card file, internal error)
// exits 0 with no output. It never writes anything.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const CASELESS = process.platform === "win32" || process.platform === "darwin";
const fold = (s) => (CASELESS ? s.toLowerCase() : s);
const isTable = (v) => typeof v === "object" && v !== null && !Array.isArray(v);

// ---- workspace and instance.toml --------------------------------------------

// Same walk as check-persona.mjs.
function findInstanceToml(startDir) {
  let dir = path.resolve(startDir);
  for (;;) {
    const file = path.join(dir, ".exocortex", "instance.toml");
    if (fs.existsSync(file)) return { file, workspace: dir };
    const up = path.dirname(dir);
    if (up === dir) return null;
    dir = up;
  }
}

// The TOML needed here: table headers and key = value with strings, scalars, arrays and inline
// tables, each value rewritten as JSON. A statement it cannot read marks the document broken
// and is skipped; the rest is still read.
function readToml(text) {
  const src = text.replace(/^﻿/, "");
  const data = {};
  let table = [];
  let broken = false;
  let statement = [];
  let depth = 0;
  const unquote = (t) => t.replace(/^(["'])(.*)\1$/, "$2");
  const json = (token, k, all) => {
    if (token === "=") return ":";
    if (all[k + 1] === "=") return JSON.stringify(unquote(token)); // a key of an inline table
    if (token.length > 1 && token.startsWith("'")) return JSON.stringify(unquote(token));
    return /^[+-]?(\d[\w.:+-]*|inf|nan)$/.test(token) ? JSON.stringify(token) : token;
  };
  const close = () => {
    const tokens = statement.filter((t) => t !== "\n");
    statement = [];
    if (!tokens.length) return;
    try {
      if (tokens[0] === "[") {
        const edge = tokens[1] === "[" ? 2 : 1; // [[array]] tables are read and ignored
        table = ["?"]; // an unreadable header must not leave keys in the previous table
        if (tokens.length !== 2 * edge + 1 || tokens.at(-1) !== "]") throw new SyntaxError("toml header");
        table = edge === 2 ? ["[[]]"] : unquote(tokens[1]).split(".");
        return;
      }
      if (tokens[1] !== "=") throw new SyntaxError("toml key");
      const value = JSON.parse(tokens.slice(2).map(json).join(" ").replace(/, (?=[\]}])/g, ""));
      const parts = [...table, ...unquote(tokens[0]).split(".")];
      let into = data;
      for (const p of parts.slice(0, -1)) into = isTable(into[p]) ? into[p] : (into[p] = {});
      into[parts.at(-1)] = value;
    } catch {
      broken = true;
    }
  };
  // Strings, comments, punctuation, newlines, bare words; a lone quote falls through to \S.
  const tokens = /"(?:[^"\\\n]|\\.)*"|'[^'\n]*'|#[^\n]*|[[\]{},=\n]|[^\s"'#[\]{},=]+|\S/g;
  for (const [token] of src.matchAll(tokens)) {
    if (token.startsWith("#")) continue;
    if (token === "[" || token === "{") depth += 1;
    if (token === "]" || token === "}") depth -= 1;
    // A newline ends the statement unless a value's array is still open.
    if (token === "\n" && (depth <= 0 || statement[0] === "[")) {
      close();
      depth = 0;
    } else statement.push(token);
  }
  if (depth > 0) broken = true;
  close();
  return { data, broken };
}

// executor is null (G5 skipped) when the file is broken or has no usable [executor].python.
function loadConfig(file) {
  let toml = { data: {}, broken: true };
  try {
    toml = readToml(fs.readFileSync(file, "utf8"));
  } catch {
    // unreadable: the other cards stay on with default settings
  }
  const { executor, guard } = toml.data;
  const python = executor?.python;
  const disable = guard?.disable;
  return {
    enabled: guard?.enabled !== false,
    disabled: new Set(Array.isArray(disable) ? disable : []),
    executor: !toml.broken && typeof python === "string" && python.trim()
      ? { python, env: isTable(executor.env) ? executor.env : {} }
      : null,
  };
}

// ---- command splitting ------------------------------------------------------

// Split a command line into segments, one list of words per simple command. Separators are
// ; && || | & newlines and parentheses (braces too in PowerShell). Heredoc bodies and comments
// are dropped, redirections are taken out of the words (the targets they write are listed in
// `segments.redirects`); $(...), backticks and <(...) become segments of their own. A word
// keeps its unquoted `value` and its source text `raw`. Throws on an unclosed quote or
// substitution. `ps` switches to PowerShell quoting (backtick escapes, backslash is literal).
function splitCommand(src, ps) {
  const escape = ps ? "`" : "\\";
  const segments = [];
  const redirects = []; // targets of > >> >| &> N>, kept apart from the words
  segments.redirects = redirects;
  const unparsable = () => {
    throw new SyntaxError("command");
  };

  // Reads from `i` up to `closer` (")" or a backtick; null = end of string).
  function scan(i, closer) {
    let words = [];
    let word = null;
    let redirect = false;
    let depth = 0;
    const heredocs = [];
    const add = (text, from, to) => {
      word ??= { value: "", start: from };
      word.value += text;
      word.end = to;
    };
    const endWord = () => {
      if (!word) return;
      if (redirect) {
        if (redirect === "write") redirects.push(word.value); // not an argument, but a file written
        redirect = false;
      } else words.push({ value: word.value, raw: src.slice(word.start, word.end) });
      word = null;
    };
    const endSegment = () => {
      endWord();
      redirect = false;
      if (words.length) segments.push(words);
      words = [];
    };
    // A substitution at src[from]: its commands are scanned as separate segments.
    const substitute = (from, bodyAt, close) => {
      const end = scan(bodyAt, close);
      add("$()", from, end);
      return end;
    };
    const doubleQuoted = (from) => {
      add("", from, from + 1);
      let j = from + 1;
      while (j < src.length) {
        const c = src[j];
        const n = src[j + 1] ?? "";
        if (c === '"') {
          if (ps && n === '"') {
            add('"', from, j + 2);
            j += 2;
            continue;
          }
          add("", from, j + 1);
          return j + 1;
        }
        if (c === escape && (ps || '$`"\\\n'.includes(n))) {
          add(n === "\n" ? "" : n, from, j + 2);
          j += 2;
        } else if (c === "$" && n === "(") {
          j = substitute(from, j + 2, ")");
        } else if (!ps && c === "`") {
          j = substitute(from, j + 1, "`");
        } else {
          add(c, from, j + 1);
          j += 1;
        }
      }
      return unparsable();
    };
    const skipHeredocs = () => {
      for (const h of heredocs.splice(0)) {
        while (i < src.length) {
          let nl = src.indexOf("\n", i);
          if (nl < 0) nl = src.length;
          const full = src.slice(i, nl).replace(/\r$/, "");
          const line = h.tabs ? full.replace(/^\t+/, "") : full;
          if (line === h.delim) {
            i = nl + 1;
            break;
          }
          if (closer === ")" && line.startsWith(`${h.delim})`)) {
            i += full.length - line.length + h.delim.length;
            break;
          }
          i = nl + 1;
        }
      }
    };

    while (i < src.length) {
      const c = src[i];
      const n = src[i + 1] ?? "";
      if (c === closer && (closer === "`" || depth === 0)) {
        endSegment();
        return i + 1;
      }
      let m;
      if (c === escape) {
        if (n === "\r" && src[i + 2] === "\n") i += 3; // line continuation
        else {
          if (n !== "\n") add(n, i, i + 2);
          i += 2;
        }
      } else if (c === "'") {
        let j = src.indexOf("'", i + 1);
        while (ps && j >= 0 && src[j + 1] === "'") j = src.indexOf("'", j + 2);
        if (j < 0) unparsable();
        const body = src.slice(i + 1, j);
        add(ps ? body.replaceAll("''", "'") : body, i, j + 1);
        i = j + 1;
      } else if (c === '"') {
        i = doubleQuoted(i);
      } else if (ps && c === "@" && (n === "'" || n === '"') && /^[ \t\r]*\n/.test(src.slice(i + 2))) {
        const j = src.indexOf(`\n${n}@`, i + 2); // PowerShell here-string
        if (j < 0) unparsable();
        add("$()", i, j + 3);
        i = j + 3;
      } else if (c === "$" && n === "(" && src[i + 2] === "(") {
        const j = src.indexOf("))", i + 3); // arithmetic: no commands inside
        if (j < 0) unparsable();
        add("$()", i, j + 2);
        i = j + 2;
      } else if ((c === "$" || c === "<" || c === ">") && n === "(") {
        i = substitute(i, i + 2, ")");
      } else if (!ps && c === "`") {
        i = substitute(i, i + 1, "`");
      } else if (ps && c === "<" && n === "#") {
        const j = src.indexOf("#>", i + 2);
        i = j < 0 ? src.length : j + 2;
      } else if (c === "#" && !word) {
        const j = src.indexOf("\n", i);
        i = j < 0 ? src.length : j;
      } else if (!ps && c === "<" && (m = /^<<(?!<)(-?)[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|\\?([^\s;&|()<>'"]+))/.exec(src.slice(i)))) {
        endWord();
        heredocs.push({ tabs: m[1] === "-", delim: m[2] ?? m[3] ?? m[4] });
        i += m[0].length;
      } else if (c === "<" || c === ">" || (c === "&" && n === ">")) {
        if (word && /^(\d+|\*)$/.test(word.value)) word = null; // the fd of 2>file
        else endWord();
        const op = /^(?:<<<|&>>?|[<>]+[&|]?)/.exec(src.slice(i))[0];
        i += op.length;
        redirect = op.includes(">") ? "write" : "read";
      } else if (c === "\n") {
        endSegment();
        i += 1;
        skipHeredocs();
      } else if (";|&()".includes(c) || (ps && (c === "{" || c === "}"))) {
        endSegment();
        if (c === "(") depth += 1;
        if (c === ")" && depth > 0) depth -= 1;
        i += 1;
      } else if (c === " " || c === "\t" || c === "\r") {
        endWord();
        i += 1;
      } else {
        add(c, i, i + 1);
        i += 1;
      }
    }
    if (closer) unparsable();
    endSegment();
    return i;
  }

  scan(0, null);
  return segments;
}

// Used when splitting fails: every `git` word anywhere starts a segment, so a git card errs on
// the side of firing. The interpreter card is skipped on this path (it prefers to miss).
function roughSegments(command) {
  return command.split(/[;&|\n()`]+/).flatMap((chunk) => {
    const words = chunk.split(/\s+/).map((w) => w.replace(/["']/g, "")).filter(Boolean).map((value) => ({ value, raw: value }));
    return words.flatMap((w, k) => (/(^|[\\/])git(\.exe)?$/i.test(w.value) ? [words.slice(k)] : []));
  });
}

// Words that may precede the program of a segment, with the flags of theirs that take a value.
const PREFIXES = new Map(
  Object.entries({
    env: ["-u", "--unset", "-C", "--chdir", "-S", "--split-string"],
    sudo: ["-u", "-g", "-h", "-p", "-C", "-r", "-t", "-U", "-D"],
    exec: ["-a"],
    timeout: ["-s", "--signal", "-k", "--kill-after"],
    command: [], nohup: [], time: [], if: [], then: [], elif: [], else: [], while: [], until: [], do: [], "!": [], "{": [],
  }),
);

// The program a segment runs: { name, word, args }, or null.
function programOf(words, ps) {
  let k = 0;
  let prefix = "";
  for (; k < words.length; k++) {
    const v = words[k].value;
    if (/^[A-Za-z_]\w*\+?=/.test(v)) continue;
    if (ps && v.startsWith("$") && words[k + 1]?.value === "=") k += 1;
    else if (PREFIXES.has(v)) prefix = v;
    else if (prefix && v.startsWith("-")) k += PREFIXES.get(prefix).includes(v) ? 1 : 0;
    else if (!(prefix === "timeout" && /^\d+(\.\d+)?[smhd]?$/.test(v))) break;
  }
  const word = words[k];
  if (!word) return null;
  const name = word.value.split(/[\\/]/).pop().replace(/\.exe$/i, "").toLowerCase();
  return { name, word, args: words.slice(k + 1) };
}

// ---- what a segment does ----------------------------------------------------

const GIT_VALUE_OPTIONS = new Set(["-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"]);

function gitCall(words) {
  let k = 0;
  const dirs = [];
  let pinned = false;
  while (k < words.length && words[k].value.startsWith("-")) {
    const v = words[k].value;
    if (v === "-C") dirs.push(words[k + 1]?.value ?? "");
    if (/^--(git-dir|work-tree)(=|$)/.test(v)) pinned = true;
    k += GIT_VALUE_OPTIONS.has(v) ? 2 : 1;
  }
  if (k >= words.length) return null;
  const args = words.slice(k + 1).map((w) => w.value);
  if (args.includes("-h") || args.includes("--help")) return null;
  return { subject: words[k].value, args, dirs, pinned };
}

// The engine module an interpreter segment runs: { subject, rest }, or null.
function engineCall({ name, args }) {
  const found = (subject, k) => (/^exocortex_engine(\.\w+)*$/.test(subject) ? { subject, rest: args.slice(k) } : null);
  if (name === "uv") {
    const run = args.findIndex((w) => w.value === "run");
    if (run < 0) return null;
    for (let k = run + 1; k < args.length; k++) {
      const hit = found(args[k].value.replace(/^-m/, ""), k + 1);
      if (hit) return hit;
    }
    return null;
  }
  // The interpreter's own options end at -c, -m or the first operand.
  for (let k = 0; k < args.length; k++) {
    const v = args[k].value;
    const m = /^-[bBdEhiIOPqRsSuvx]*m(.*)$/.exec(v);
    if (m) return m[1] ? found(m[1], k + 1) : found(args[k + 1]?.value ?? "", k + 2);
    if (v === "-W" || v === "-X") k += 1;
    else if (!v.startsWith("-") || /^-[bBdEiIOPqRsSuvx]*c/.test(v)) return null;
  }
  return null;
}

// git arguments -> flags (short clusters expanded), operands before `--`, paths after it.
// `valued` lists the options whose value is the next word.
function parseArgs(args, valued = []) {
  const flags = new Map();
  const operands = [];
  let paths = [];
  for (let k = 0; k < args.length; k++) {
    const a = args[k];
    if (a === "--") {
      paths = args.slice(k + 1);
      break;
    }
    if (a.startsWith("--")) {
      const eq = a.indexOf("=");
      if (eq >= 0) flags.set(a.slice(0, eq), a.slice(eq + 1));
      else flags.set(a, valued.includes(a) ? (args[++k] ?? "") : true);
    } else if (a.length > 1 && a.startsWith("-")) {
      for (let j = 1; j < a.length; j++) {
        const f = `-${a[j]}`;
        if (valued.includes(f)) {
          flags.set(f, a.slice(j + 1) || (args[++k] ?? ""));
          break;
        }
        flags.set(f, true);
      }
    } else operands.push(a);
  }
  const has = (...names) => names.some((f) => flags.has(f));
  return { flags, has, operands, paths };
}

// content/* or project/*, local or remote-tracking, alone or inside a refspec or range.
const MANAGED = /^(?:refs\/heads\/|heads\/|(?:refs\/)?remotes\/[^/]+\/|origin\/)?(?:content|project)\/./;
const namesManaged = (arg) => arg.split(/\.\.\.?|:/).some((part) => MANAGED.test(part.replace(/^[+^]+/, "")));

function switchesToManaged({ subject, args }) {
  let valued = ["-b", "-B", "--orphan", "--conflict", "--pathspec-from-file"];
  let rest = args;
  if (subject === "switch") valued = ["-c", "-C", "--create", "--force-create", "--orphan", "--conflict"];
  if (subject === "worktree") {
    if (args[0] !== "add") return false;
    valued = ["-b", "-B", "--reason"];
    rest = args.slice(1);
  }
  const p = parseArgs(rest, valued);
  const created = ["-b", "-B", "-c", "-C", "--create", "--force-create", "--orphan"].map((f) => p.flags.get(f));
  let targets = p.operands;
  if (subject === "worktree") targets = [...p.operands, ...p.paths].slice(1); // the first is the directory
  if (subject === "checkout") {
    // With paths (or hunks) it restores files and stays on the current branch.
    if (p.paths.length || p.has("-p", "--patch", "--pathspec-from-file")) return false;
    if (p.operands.length > 1 && !created.some(Boolean)) return false;
  }
  return [...created, ...targets].some((t) => typeof t === "string" && namesManaged(t));
}

const RAW_WRITE_VALUED = {
  merge: ["-m", "--message", "-F", "--file", "-s", "--strategy", "-X", "--strategy-option"],
  rebase: ["-x", "--exec", "-s", "--strategy", "-X", "--strategy-option"],
  "update-ref": ["-m"],
  push: ["-o", "--push-option", "--repo", "--receive-pack", "--exec"],
  fetch: [
    "--depth", "--deepen", "--shallow-since", "--shallow-exclude", "-j", "--jobs", "--upload-pack", "-o", "--server-option",
    "--refmap", "--negotiation-tip", "--filter", "--submodule-prefix", "--recurse-submodules-default",
  ],
};
// `git pull` takes fetch's options and merge's.
RAW_WRITE_VALUED.pull = [...RAW_WRITE_VALUED.fetch, "-s", "--strategy", "-X", "--strategy-option", "--cleanup"];

// `git branch` options that list, filter or edit settings of existing branches: no creation.
const BRANCH_READS = [
  "-l", "--list", "-a", "--all", "-r", "--remotes", "--show-current", "--contains", "--no-contains",
  "--merged", "--no-merged", "--points-at", "-v", "--verbose", "-u", "--set-upstream-to",
  "--unset-upstream", "--edit-description",
];

// `git branch <name> <start>` for a managed <name> is allowed only as the fetch-back that survey
// suggests: <start> is `<remote>/<name>` (also spelled remotes/… or refs/remotes/…).
function branchWritesManaged(p) {
  if (p.has("-f", "-d", "-D", "-m", "-M", "-c", "-C", "--force", "--delete", "--move", "--copy")) {
    return p.operands.some(namesManaged);
  }
  if (p.has(...BRANCH_READS)) return false;
  const [name, start = "HEAD"] = p.operands;
  if (name === undefined || !namesManaged(name)) return false;
  const remote = start.replace(/^(?:refs\/)?remotes\//, "");
  const slash = remote.indexOf("/");
  return !(slash > 0 && remote.slice(slash + 1) === name);
}

// `git fetch <remote> <src>:<dst>` writes the local branch <dst>. Like `git branch`, it is allowed
// only as the fetch-back of the same-named branch (`project/<name>:project/<name>`, either side
// also spelled refs/heads/…), and only without `+` or -f, so a diverged local branch is refused
// rather than overwritten. A <dst> that is every local branch (`*`, `refs/heads/*`, `refs/*`) writes
// the managed ones too; a narrower glob that can expand into them (`pro*`) is judged like a managed
// name. A refspec without `:` and a remote-tracking <dst> write no local branch.
const heads = (ref) => ref.replace(/^(?:refs\/)?heads\//, "");

// True for a glob whose text before `*` can still grow into `content/…` or `project/…`. A glob that
// already spells the whole directory (`project/al*`) is not one: the name patterns match it.
function globReachesManaged(name) {
  const star = name.indexOf("*");
  if (star < 0) return false;
  const prefix = name.slice(0, star);
  return "project/".startsWith(prefix) || "content/".startsWith(prefix);
}

function fetchWritesManaged(p) {
  if (p.has("--all", "--multiple")) return false; // the operands are remotes, never refspecs
  const forced = p.has("-f", "--force");
  return [...p.operands, ...p.paths].slice(1).some((spec) => { // the first operand is the remote
    const colon = spec.indexOf(":");
    if (colon < 0) return false;
    const plus = spec.startsWith("+");
    const src = heads(spec.slice(plus ? 1 : 0, colon));
    const dst = heads(spec.slice(colon + 1));
    if (dst === "*" || dst === "refs/*") return true;
    if (!/^(?:content|project)\/./.test(dst) && !globReachesManaged(dst)) return false;
    return plus || forced || src !== dst;
  });
}

// `git push` refspecs that name no branch but may carry managed ones: the matching refspec `:`
// (every branch that already exists on both sides) and a glob <dst> that covers `content/` or
// `project/` (`*`, `refs/heads/*`, `refs/*`, `pro*`); without `:` the <dst> is the <src>.
// A <dst> outside refs/heads (tags, remote-tracking) is not a branch.
function pushesManagedByGlob(spec) {
  const body = spec.replace(/^\+/, "");
  if (body === ":") return true;
  return globReachesManaged(heads(body.slice(body.indexOf(":") + 1).replace(/^refs\/(?!heads\/)/, "")));
}

function rawWritesManaged({ subject, args }) {
  const p = parseArgs(args, RAW_WRITE_VALUED[subject]);
  if (subject === "branch") return branchWritesManaged(p);
  if (subject === "fetch" || subject === "pull") return fetchWritesManaged(p);
  if (subject === "push") {
    if (p.has("--all", "--branches")) return true; // takes every local branch, managed ones too
    if ([...p.operands, ...p.paths].slice(1).some(pushesManagedByGlob)) return true; // the first is the remote
  }
  const onto = p.flags.get("--onto");
  return [...p.operands, ...(typeof onto === "string" ? [onto] : [])].some(namesManaged);
}

const WHOLE_TREE = new Set([".", "./", ".\\", ":/", "*", "./*", ".\\*", ":/*"]);

function discardsWorktree({ subject, args }) {
  if (subject === "reset") return parseArgs(args).has("--hard");
  if (subject === "stash") return args[0] === "drop" || args[0] === "clear";
  if (subject === "clean") {
    const p = parseArgs(args, ["-e", "--exclude"]);
    return p.has("-f", "--force") && !p.has("-n", "--dry-run");
  }
  if (subject === "switch") {
    return parseArgs(args, ["-c", "-C", "--create", "--force-create", "--orphan", "--conflict"]).has("-f", "--force", "--discard-changes");
  }
  const p = parseArgs(args, subject === "restore" ? ["-s", "--source", "--conflict"] : ["-b", "-B", "--orphan", "--conflict"]);
  if (subject === "checkout" && p.has("-f", "--force")) return true;
  const paths = [...p.operands, ...p.paths];
  if (subject === "restore" && paths.length === 0) return true;
  return paths.some((a) => WHOLE_TREE.has(a));
}

function forcesPush({ args }) {
  const p = parseArgs(args, RAW_WRITE_VALUED.push);
  if ([...p.flags.keys()].some((f) => f === "-f" || f === "--mirror" || f.startsWith("--force"))) return true;
  const refs = [...p.operands, ...p.paths];
  const isMain = (r) => r === "main" || r === "refs/heads/main";
  if (refs.some((r) => r.startsWith("+"))) return true;
  if (p.has("-d", "--delete")) return refs.some(isMain);
  return refs.some((r) => r.startsWith(":") && isMain(r.slice(1)));
}

// ---- the interpreter card ---------------------------------------------------

// Resolve symlinked directories but not the file itself (a venv python is a symlink).
// The native realpath also expands Windows 8.3 short names (a "~1" component becomes the
// long name), which the JavaScript one keeps; without it the workspace root and a path
// spelled in the other form never compare equal.
function realDir(file) {
  const real = (dir) => {
    try {
      return fs.realpathSync.native(dir);
    } catch {
      const up = path.dirname(dir);
      return up === dir ? dir : path.join(real(up), path.basename(dir));
    }
  };
  return path.join(real(path.dirname(file)), path.basename(file));
}

const VARIABLE = /[$%`*?]/;

// An executor with variables, or one that is a command line ("py -3.11"), can neither be
// compared nor quoted into a suggestion: the card is then skipped (it prefers to miss).
const usable = ({ executor: { python }, workspace }) =>
  !VARIABLE.test(python) && (!/\s/.test(python) || fs.existsSync(path.resolve(workspace, python)));

// True when the segment's program is the configured executor, or cannot be compared with it.
function runsExecutor(word, { executor: { python }, workspace, cwd }) {
  const typed = [word.value, word.raw.replace(/^(["'])(.*)\1$/, "$2")]; // raw keeps unquoted backslashes
  if (typed.some((s) => VARIABLE.test(s))) return true;
  const bare = !/[\\/]/.test(python);
  const key = (s, base) => {
    let p = s.replace(/\\/g, "/").replace(/\.exe$/i, "");
    if (bare) return fold(p.split("/").pop());
    if (p.startsWith("~/")) p = os.homedir() + p.slice(1);
    return fold(realDir(path.resolve(base, p)));
  };
  const want = key(python, workspace);
  return typed.some((s) => [workspace, cwd].some((base) => key(s, base) === want));
}

const quoteSh = (s) => (/^[\w./~:=@+-]+$/.test(s) ? s : `'${s.replaceAll("'", "'\\''")}'`);
const quotePs = (s) => `'${s.replaceAll("'", "''")}'`;

// The command line to run instead, built from [executor], ready to copy.
function correctCommand(module, rest, { executor, workspace, cwd, ps }) {
  const quote = ps ? quotePs : quoteSh;
  const env = Object.entries(executor.env).filter(([k, v]) => /^[A-Za-z_]\w*$/.test(k) && typeof v === "string");
  const run = [quote(executor.python), "-m", module, ...rest.map((w) => w.raw)].join(" ");
  const moved = fold(realDir(path.join(cwd, "x"))) !== fold(realDir(path.join(workspace, "x")));
  if (ps) {
    return `${moved ? `Set-Location ${quote(workspace)}; ` : ""}${env.map(([k, v]) => `$env:${k}=${quote(v)}; `).join("")}& ${run}`;
  }
  return `${moved ? `cd ${quote(workspace)} && ` : ""}${env.map(([k, v]) => `${k}=${quote(v)} `).join("")}${run}`;
}

function bareInterpreter(call, run, ctx) {
  if (!ctx.executor || !usable(ctx) || (run.name !== "uv" && runsExecutor(run.word, ctx))) return false;
  return correctCommand(call.subject, call.rest, ctx);
}

// ---- where a git command acts -----------------------------------------------

const CD_PROGRAMS = new Set(["cd", "pushd", "popd", "chdir", "set-location", "sl"]);
const changesDirectory = (segments, ps) => segments.some((words) => CD_PROGRAMS.has(programOf(words, ps)?.name));

// Only a path spelled out in full is resolved; a variable, `~` or a drive-less path is not.
const absolute = (v) =>
  (process.platform === "win32" ? /^[A-Za-z]:[\\/]/.test(v) : v.startsWith("/")) && !VARIABLE.test(v);

const within = (outer, inner) => {
  const rel = path.relative(fold(outer), fold(inner));
  return rel !== ".." && !rel.startsWith(`..${path.sep}`) && !path.isAbsolute(rel);
};
const realTree = (dir) => path.dirname(realDir(path.join(dir, "x")));

// The root of the repository holding `dir`, and whether its `.git` is a directory (a linked
// worktree or submodule has a file and shares refs with another repository).
function repositoryOf(dir) {
  for (let d = dir; ; d = path.dirname(d)) {
    try {
      return { root: d, plain: fs.statSync(path.join(d, ".git")).isDirectory() };
    } catch {
      // not here: look one level up
    }
    if (path.dirname(d) === d) return null;
  }
}

// True only when `dir` is in a plain repository that neither is nor contains the workspace.
function leavesWorkspace(dir, workspace) {
  const target = realTree(dir);
  const home = realTree(workspace);
  if (within(home, target)) return false;
  const repository = repositoryOf(target);
  return Boolean(repository?.plain) && !within(repository.root, home);
}

// The directory a git segment acts in, from its -C values (the first must be absolute) or the
// directory the command was moved to; null when that cannot be told.
function gitDirectory({ dirs, pinned }, base) {
  if (pinned || (!dirs.length && !base)) return null;
  let dir = base ?? null;
  for (const d of dirs) {
    if (VARIABLE.test(d) || d.startsWith("~")) return null;
    if (dir === null && !absolute(d)) return null;
    dir = dir === null ? d : path.resolve(dir, d);
  }
  return dir;
}

// `cd <absolute> && <rest>` -> { dir, rest } when the command starts that way, else null. Only
// an `&&` chain: after `;`, a newline or `||` the rest would run in the old directory if `cd` failed.
function leadingCd(command, ps) {
  for (let at = command.indexOf("&&"); at >= 0; at = command.indexOf("&&", at + 2)) {
    let head;
    try {
      head = splitCommand(command.slice(0, at), ps);
    } catch {
      continue; // that && sits inside a quote
    }
    if (head.length !== 1 || head[0].length !== 2 || head[0][0].value !== "cd") continue;
    const rest = command.slice(at + 2);
    const chained = !/[;|&\n()`]/.test(rest.replaceAll("&&", " "));
    return chained && absolute(head[0][1].value) ? { dir: head[0][1].value, rest } : null;
  }
  return null;
}

// Conditions beyond a card's `program` and `pattern`, keyed by card id. A check returns false
// (no hit), true, or a string appended to the card's message.
const CHECKS = {
  G1: switchesToManaged,
  G2: rawWritesManaged,
  G3: discardsWorktree,
  G4: ({ args }) => !["list", "show", "drop", "clear"].includes(args[0]), // drop and clear are G3
  G5: bareInterpreter,
  G6: forcesPush,
};

// ---- judging ----------------------------------------------------------------

// Throws when the card file is unreadable or not a list (the hook then passes everything); a
// single malformed card is dropped.
function loadCards() {
  const cards = JSON.parse(fs.readFileSync(new URL("./guard-cards.json", import.meta.url), "utf8"));
  if (!Array.isArray(cards)) throw new TypeError("guard-cards.json is not a list");
  return cards.flatMap((card) => {
    try {
      const text = [card.id, card.invariant, card.message, card.pattern];
      if (!text.every((s) => typeof s === "string" && s) || !["deny", "annotate"].includes(card.strength)) return [];
      if (card.tool === "write") {
        // `shell`: a looser pattern; when present the card also judges what a shell command writes.
        const shellRe = typeof card.shell === "string" ? new RegExp(card.shell, CASELESS ? "i" : "") : null;
        return [{ ...card, re: new RegExp(card.pattern, CASELESS ? "i" : ""), shellRe }];
      }
      if (card.tool !== "shell" || typeof card.program !== "string") return [];
      return [{ ...card, re: new RegExp(card.pattern), programRe: new RegExp(`^(?:${card.program})$`) }];
    } catch {
      return [];
    }
  });
}

function parseShell(command, ps) {
  try {
    return { segments: splitCommand(command, ps), parsed: true };
  } catch {
    return { segments: roughSegments(command), parsed: false };
  }
}

function judgeShell(command, cards, ctx, hit) {
  const whole = parseShell(command, ctx.ps);
  const lead = whole.parsed ? leadingCd(command, ctx.ps) : null;
  const chain = lead && parseShell(lead.rest, ctx.ps);
  if (chain?.parsed && !changesDirectory(chain.segments, ctx.ps)) {
    judgeSegments(chain, cards, { ...ctx, base: lead.dir }, hit);
    judgeShellWrites(chain, lead.rest, cards, { ...ctx, base: lead.dir }, hit);
  } else {
    const moved = changesDirectory(whole.segments, ctx.ps); // relative paths no longer mean the cwd
    judgeSegments(whole, cards, ctx, hit);
    judgeShellWrites(whole, command, cards, { ...ctx, moved }, hit);
  }
}

// ---- files a shell command writes (only the cards that ask for it) ----------

const WRITES_EACH = new Set([
  "tee", "mv", "rm", "truncate", "set-content", "add-content", "out-file", "clear-content", "remove-item",
  "move-item", "sc", "ac", "ri", "del", "erase", "mi", "move",
]);
const WRITES_LAST = new Set(["cp", "install", "copy-item", "copy", "cpi"]);
const IN_PLACE = /^(?:--in-place(?:=.*)?|-[A-Za-z]*i.*)$/;
const WRITER_WORDS = />|\b(?:tee|sed|mv|cp|rm|dd|truncate|install|set-content|add-content|out-file|clear-content|remove-item)\b/i;

// The files a command's program overwrites, moves or removes, as typed.
function writtenBy({ name, args }) {
  const values = args.map((w) => w.value);
  const files = values.filter((v) => !v.startsWith("-"));
  if (WRITES_EACH.has(name)) return files;
  if (WRITES_LAST.has(name)) return files.slice(-1);
  if (name === "sed") return values.some((v) => IN_PLACE.test(v)) ? files : [];
  if (name === "dd") return values.filter((v) => v.startsWith("of=")).map((v) => v.slice(3));
  return [];
}

function judgeShellWrites({ segments, parsed }, command, cards, ctx, hit) {
  const guarded = cards.filter((card) => card.tool === "write" && card.shellRe);
  if (!guarded.length) return;
  if (!parsed) {
    // Unsplittable: any word that looks like the file, next to anything that looks like a write.
    const words = command.split(/[\s"'<>=]+/);
    for (const card of guarded) if (WRITER_WORDS.test(command) && words.some((w) => card.shellRe.test(w))) hit(card, "");
    return;
  }
  const targets = [...segments.redirects, ...segments.flatMap((words) => {
    const run = programOf(words, ctx.ps);
    return run ? writtenBy(run) : [];
  })];
  for (const target of targets) {
    const text = ctx.ps || process.platform === "win32" ? target.replace(/\\/g, "/") : target;
    if (ctx.moved || VARIABLE.test(target) || target.startsWith("~")) {
      // Where it points cannot be told: the file name alone decides.
      for (const card of guarded) if (card.shellRe.test(target.replace(/\\/g, "/"))) hit(card, "");
    } else judgeWrite(text, guarded, ctx, hit, ctx.base ?? ctx.cwd);
  }
}

function judgeSegments({ segments, parsed }, cards, ctx, hit) {
  for (const words of segments) {
    const run = programOf(words, ctx.ps);
    if (!run) continue;
    let call = null;
    if (run.name === "git") {
      call = gitCall(run.args);
      // A command aimed at a repository elsewhere is not about this workspace.
      const pinned = words.some((w) => /^GIT_(DIR|WORK_TREE|COMMON_DIR)=/.test(w.value));
      const dir = call && parsed && !pinned ? gitDirectory(call, ctx.base) : null;
      if (dir && leavesWorkspace(dir, ctx.workspace)) continue;
    } else if (parsed) call = engineCall(run);
    if (!call) continue;
    for (const card of cards) {
      if (card.tool !== "shell" || !card.programRe.test(run.name) || !card.re.test(call.subject)) continue;
      const result = CHECKS[card.id] ? CHECKS[card.id](call, run, ctx) : true;
      if (result) hit(card, typeof result === "string" ? `\n${result}` : "");
    }
  }
}

// A path is judged relative to the workspace and, when it sits in a linked worktree inside the
// workspace (.claude/worktrees/<x>), relative to that worktree as well: its inbox/, contexts/ and
// .exocortex/ are the same files one level deeper, and a session started there reads that
// .exocortex/instance.toml as its configuration. A worktree outside the workspace is not judged.
function judgeWrite(file, cards, ctx, hit, from = ctx.cwd) {
  const target = realDir(path.resolve(from, file));
  const root = path.dirname(realDir(path.join(ctx.workspace, "x")));
  const roots = [root];
  const repository = repositoryOf(path.dirname(target));
  if (repository && !repository.plain && within(root, repository.root)) roots.push(repository.root);
  for (const base of roots) {
    const relative = path.relative(fold(base), fold(target)).split(path.sep).join("/");
    for (const card of cards) {
      if (card.tool === "write" && card.re.test(relative)) hit(card, "");
    }
  }
}

// -> the hookSpecificOutput fields to send, or null.
function judge(input, ctx) {
  const tool = input.tool_name;
  const args = input.tool_input ?? {};
  const cards = loadCards().filter((card) => !ctx.disabled.has(card.id));
  const hits = new Map();
  const hit = (card, detail) => hits.has(card) || hits.set(card, `[exo guard ${card.id} · ${card.invariant}] ${card.message}${detail}`);
  if ((tool === "Bash" || tool === "PowerShell") && typeof args.command === "string") {
    judgeShell(args.command, cards, { ...ctx, ps: tool === "PowerShell" }, hit);
  } else if (["Write", "Edit", "MultiEdit"].includes(tool) && typeof args.file_path === "string") {
    judgeWrite(args.file_path, cards, ctx, hit);
  }
  const of = (strength) => [...hits].filter(([card]) => card.strength === strength).map(([, text]) => text);
  const denied = of("deny");
  if (denied.length) {
    return {
      permissionDecision: "deny",
      permissionDecisionReason: `${denied.join("\n")}\n不要改寫指令或換工具繞過；確實需要時交給使用者自己做。`,
    };
  }
  // No permissionDecision here: "allow" would skip the user's own permission prompt.
  return hits.size ? { additionalContext: of("annotate").join("\n") } : null;
}

function main() {
  const input = JSON.parse(fs.readFileSync(0, "utf8").replace(/^﻿/, ""));
  const start = process.env.CLAUDE_PROJECT_DIR || input.cwd;
  if (!start) return;
  const found = findInstanceToml(start);
  if (!found) return;
  const config = loadConfig(found.file);
  if (!config.enabled) return;
  const output = judge(input, { ...config, workspace: found.workspace, cwd: input.cwd || found.workspace });
  if (output) process.stdout.write(JSON.stringify({ hookSpecificOutput: { hookEventName: "PreToolUse", ...output } }) + "\n");
}

try {
  main();
} catch {
  // fail open: exit 0, no output
}
