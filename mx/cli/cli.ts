// A command line declared as data: a command's arguments are one object of fields, the handler's
// argument type is inferred from it, and each flag's name is derived from its key (`blockedBy` is
// `--blocked-by`).

// ── Fields ──────────────────────────────────────────────────────────────────

export type Field<T> = {
  readonly kind: "option" | "flag" | "positional" | "rest";
  readonly help: string;
  readonly metavar: string;
  /** Converts one command-line token, throwing an Error whose message says what was expected. */
  readonly convert: (raw: string) => unknown;
  readonly many: boolean;
  readonly choices?: readonly (string | number)[];
  /** One letter the flag also answers to: `-v`, and `-vq` for two of them. */
  readonly short?: string;
  /** Present, even as `undefined`, on a field the command line may leave out. */
  readonly default?: T;
};

/** A field type of your own: `custom("PORT", (raw) => …)("the port to bind", 8080)`. */
export const custom =
  <T>(metavar: string, convert: (raw: string) => T) =>
  (help: string, ...fallback: [T?]): Field<T> => ({
    kind: "option", help, metavar, convert, many: false, ...(fallback.length ? { default: fallback[0] as T } : {}),
  });

export const str = custom("STR", (raw) => raw);
export const int = custom("INT", (raw) => {
  const n = raw.trim() === "" ? NaN : Number(raw);
  if (!Number.isInteger(n)) throw new Error(`expected an integer; got "${raw}"`);
  return n;
});

export const choice = <const V extends readonly (string | number)[]>(values: V, help: string, ...fallback: [V[number]?]): Field<V[number]> =>
  ({
    ...custom(`{${values.join(",")}}`, (raw) => {
      const found = values.find((value) => String(value) === raw);
      if (found === undefined) throw new Error(`expected one of ${values.join(", ")}; got "${raw}"`);
      return found as V[number];
    })(help, ...fallback),
    choices: values,
  });

/** `--name` sets it and `--no-name` clears it. */
export const flag = (help: string, fallback = false): Field<boolean> => ({ ...str(help), kind: "flag", default: fallback } as Field<boolean>);
/** A flag given once per value: `--tag a --tag b`. */
export const list = <T>(field: Field<T>): Field<T[]> => ({ ...field, many: true, default: [] });
export const optional = <T>(field: Field<T>): Field<T | undefined> => ({ ...field, default: undefined });
export const short = <T>(letter: string, field: Field<T>): Field<T> => ({ ...field, short: letter });
/** Taken by position, in the order the fields are written. */
export const pos = <T>(field: Field<T>): Field<T> => ({ ...field, kind: "positional" });
/** Every positional left over. */
export const rest = <T>(field: Field<T>): Field<T[]> => ({ ...field, kind: "rest", many: true, default: [] });

// ── Commands ────────────────────────────────────────────────────────────────

export type Args = Record<string, Field<any>>;
export type Parsed<A extends Args> = { [K in keyof A]: A[K] extends Field<infer T> ? T : never };

export type Command<A extends Args = Args> = {
  /** Paragraphs are wrapped to the terminal; an indented line is printed as written. */
  help: string;
  examples?: string;
  args?: A;
  run: (args: Parsed<A>, io: Io) => number | void | Promise<number | void>;
} & (A extends { json: Field<boolean> } ? { /** The shape `--json` prints. */ schema: string } : { schema?: string });

export type App<A extends Args = Args> = { name: string; commands?: Record<string, Command<any>> } & (Command<A> | { help: string; examples?: string });

export const command = <A extends Args = {}>(spec: Command<A>): Command<A> => spec;

/** Runs the command the process was called with and sets its exit status. */
export async function cli<A extends Args = {}>(app: App<A>): Promise<void> {
  process.exitCode = await run(app, process.argv.slice(2));
}

/** Exit status 2 is a command line that could not be read; anything else is the handler's. */
export async function run<A extends Args = {}>(app: App<A>, argv: readonly string[], sys: Sys = system()): Promise<number> {
  const end = argv.indexOf("--");
  const flags = end < 0 ? argv : argv.slice(0, end);
  const plain = flags.includes("--plain");
  const out = io(sys, "out", plain);
  const tokens = argv.filter((token, i) => token !== "--plain" || (end >= 0 && i > end));
  const sub = Object.hasOwn(app.commands ?? {}, tokens[0] ?? "") ? app.commands?.[tokens[0]!] : undefined;
  const spec: Partial<Command> = sub ?? app;
  const name = sub ? `${app.name} ${tokens[0]}` : app.name;
  const refuse = (errors: readonly string[]) => {
    const err = io(sys, "err", plain);
    for (const error of errors) err.print(`${err.paint(["bold", "red"], "error")} ${name}: ${error}`);
    err.print(err.paint("dim", `${name} --help says what it takes`));
    return 2;
  };

  if (flags.includes("--zsh-completion")) {
    sys.out(zshCompletion(app));
    return 0;
  }
  if (flags.some((token) => token === "--help" || token === "-h")) {
    out.print(helpText(name, spec, sub ? undefined : app.commands, out));
    return 0;
  }
  if (!spec.run) {
    const given = tokens[0];
    const names = Object.keys(app.commands ?? {});
    return refuse([given === undefined ? `missing a command: ${names.join(", ")}` : `unknown command ${given}${nearest(given, names, "")}`]);
  }
  const { values, errors } = parse(spec.args ?? {}, sub ? tokens.slice(1) : tokens);
  if (errors.length) return refuse(errors);
  return (await spec.run(values as never, out)) ?? 0;
}

// ── Parsing ─────────────────────────────────────────────────────────────────

function parse(args: Args, argv: readonly string[]): { values: Record<string, unknown>; errors: string[] } {
  const fields = Object.entries(args);
  const named = new Map(fields.filter(([, field]) => field.kind === "option" || field.kind === "flag").map(([key, field]) => [kebab(key), [key, field] as const]));
  const lettered = new Map(fields.filter(([, field]) => field.short).map(([key, field]) => [field.short!, [key, field] as const]));
  const given: Record<string, unknown[]> = {};
  const loose: string[] = [];
  const errors: string[] = [];
  const unknown: string[] = [];
  const take = (key: string, field: Field<unknown>, label: string, value: () => unknown) => {
    if (given[key] && !field.many) return void errors.push(`${label} is given twice`);
    try {
      (given[key] ??= []).push(value());
    } catch (error) {
      errors.push(`${label}: ${(error as Error).message}`);
    }
  };
  // A value that starts with `-` and is no number is written `--message=--amend`, so a forgotten value is not read from the next flag.
  const valued = (key: string, field: Field<unknown>, label: string, attached: string | undefined, next: () => string | undefined) => {
    const raw = attached ?? next();
    if (raw === undefined) errors.push(`${label} takes a value: ${field.metavar}`);
    else take(key, field, label, () => field.convert(raw));
  };

  for (let i = 0; i < argv.length; i++) {
    const token = argv[i]!;
    const next = () => (isFlag(argv[i + 1] ?? "") ? undefined : argv[++i]);
    if (token === "--") {
      loose.push(...argv.slice(i + 1));
      break;
    }
    if (!isFlag(token)) {
      loose.push(token);
    } else if (token.startsWith("--")) {
      const eq = token.indexOf("=");
      const flagName = token.slice(0, eq < 0 ? undefined : eq);
      const hit = named.get(flagName.slice(2));
      const negated = !hit && flagName.startsWith("--no-") ? named.get(flagName.slice(5)) : undefined;
      const [key, field] = hit ?? (negated?.[1].kind === "flag" ? negated : undefined) ?? [];
      if (!key || !field) unknown.push(`unknown flag ${flagName}${nearest(flagName.slice(2), [...named.keys()], "--")}`);
      else if (field.kind !== "flag") valued(key, field, flagName, eq < 0 ? undefined : token.slice(eq + 1), next);
      else if (eq >= 0) errors.push(`${flagName} takes no value`);
      else take(key, field, flagName, () => !!hit);
    } else {
      // `-vq` is `-v -q`; the last letter may take a value, attached (`-n3`) or next (`-n 3`).
      const letters = [...token];
      for (let at = 1; at < letters.length; at++) {
        const [key, field] = lettered.get(letters[at]!) ?? [];
        if (!key || !field) unknown.push(`unknown flag -${letters[at]}${letters.length > 2 ? ` in ${token}` : ""}`);
        else if (field.kind === "flag") take(key, field, `-${letters[at]}`, () => true);
        else {
          valued(key, field, `-${letters[at]}`, letters.slice(at + 1).join("").replace(/^=/, "") || undefined, next);
          break;
        }
      }
    }
  }

  for (const [key, field] of fields) {
    if (field.kind === "positional" && loose.length) valued(key, field, placeholder(key), loose.shift(), () => undefined);
    if (field.kind === "rest") loose.splice(0).forEach((raw) => valued(key, field, placeholder(key), raw, () => undefined));
  }
  // The value an unknown flag was given reads as a stray positional, so only the flag is named.
  if (unknown.length) return { values: {}, errors: unknown };
  errors.push(...loose.map((raw) => `unexpected argument "${raw}"`));

  const values: Record<string, unknown> = {};
  for (const [key, field] of fields) {
    const got = given[key];
    if (got) values[key] = field.many ? got : got[0];
    else if ("default" in field) values[key] = field.default;
    else errors.push(`missing ${usageOf(key, field)}`);
  }
  return { values, errors };
}

const isFlag = (token: string) => token.startsWith("-") && token !== "-" && Number.isNaN(Number(token));
const kebab = (key: string) => key.replace(/_/g, "-").replace(/[A-Z]/g, (upper) => `-${upper.toLowerCase()}`);
const placeholder = (key: string) => kebab(key).toUpperCase();

function usageOf(key: string, field: Field<unknown>): string {
  if (field.kind === "positional") return "default" in field ? `[${placeholder(key)}]` : placeholder(key);
  if (field.kind === "rest") return `[${placeholder(key)}…]`;
  if (field.kind === "flag") return field.default ? `--no-${kebab(key)}` : `--${kebab(key)}`;
  return `--${kebab(key)} ${field.metavar}`;
}

function nearest(word: string, candidates: readonly string[], prefix: string): string {
  const scored = candidates.map((candidate) => [distance(word, candidate), candidate] as const).sort((a, b) => a[0] - b[0])[0];
  return scored && scored[0] <= Math.max(2, word.length / 3) ? `; did you mean ${prefix}${scored[1]}?` : "";
}

function distance(a: string, b: string): number {
  let row = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const next = [i];
    for (let j = 1; j <= b.length; j++) next.push(Math.min(row[j]! + 1, next[j - 1]! + 1, row[j - 1]! + (a[i - 1] === b[j - 1] ? 0 : 1)));
    row = next;
  }
  return row[b.length]!;
}

// ── Help ────────────────────────────────────────────────────────────────────

function helpText(name: string, spec: Partial<Command>, commands: Record<string, Command<any>> | undefined, io: Io): string {
  const fields = Object.entries(spec.args ?? {});
  const positionals = fields.filter(([, field]) => field.kind === "positional" || field.kind === "rest");
  const options = fields.filter(([, field]) => field.kind === "option" || field.kind === "flag");
  const required = options.filter(([, field]) => !("default" in field));
  const usages = [
    ...(spec.run ? [[name, ...positionals.map((f) => usageOf(...f)), ...required.map((f) => usageOf(...f)), "[options]"].join(" ")] : []),
    ...(commands ? [`${name} COMMAND [options]`] : []),
  ];
  const heading = (title: string) => io.paint("bold", title);
  const section = (title: string, rows: readonly (readonly [string, string, string])[]) => {
    const width = Math.min(28, Math.max(...rows.map(([term]) => term.length)));
    const lines = rows.flatMap(([term, text, note]) => {
      const body = wrap(text, io.width - width - 4).split("\n");
      if (note) body.push(body.length && (body.at(-1) + " " + note).length <= io.width - width - 4 ? `${body.pop()} ${io.paint("dim", note)}` : io.paint("dim", note));
      const first = term.length > width ? [`  ${io.paint("cyan", term)}`] : [];
      const lead = term.length > width ? "" : term;
      return [...first, ...body.map((line, i) => `  ${io.paint("cyan", (i === 0 ? lead : "").padEnd(width))}  ${line}`.trimEnd())];
    });
    return [heading(title), ...lines].join("\n");
  };
  const note = (field: Field<unknown>) =>
    !("default" in field) ? "(required)"
    : field.many ? "(repeatable)"
    : field.kind === "flag" || field.default === undefined || field.default === "" ? ""
    : `(default: ${field.default})`;
  const verbatim = (title: string, block: string) => `${heading(title)}\n${dedent(block).split("\n").map((line) => `  ${line.replace(/ {2,}#.*$/, (comment) => io.paint("dim", comment))}`.trimEnd()).join("\n")}`;

  return [
    usages.map((usage, i) => `${heading(i ? "       " : "Usage: ")}${usage}`).join("\n"),
    ...(spec.help ?? "").trim().split(/\n\s*\n/).map((block) => (/^\s/.test(block) ? block : wrap(block.replace(/\s*\n\s*/g, " "), io.width))),
    ...(positionals.length ? [section("Arguments", positionals.map(([key, field]) => [usageOf(key, field), field.help, "default" in field ? note(field) : ""]))] : []),
    ...(commands ? [section("Commands", Object.entries(commands).map(([key, sub]) => [key, firstSentence(sub.help), ""]))] : []),
    section("Options", [
      ...options.map(([key, field]) => [`${field.short ? `-${field.short}, ` : ""}${usageOf(key, field)}`, field.help, note(field)] as const),
      ["--plain", "no colour, no padding; what a pipe gets anyway", ""],
      ...(name.includes(" ") ? [] : [["--zsh-completion", `print a zsh completion script, to save as _cli_${name} on your fpath`, ""] as const]),
      ["-h, --help", commands ? `this page; ${name} COMMAND --help for a command's` : "this page", ""],
    ]),
    ...(spec.examples ? [verbatim("Examples", spec.examples)] : []),
    ...(spec.schema ? [verbatim(spec.args?.json ? "JSON schema (--json)" : "JSON schema", spec.schema)] : []),
  ].filter(Boolean).join("\n\n");
}

const firstSentence = (text: string) => (text.trim().split(/\n\s*\n/)[0] ?? "").replace(/\s*\n\s*/g, " ").replace(/(?<=[^.]{12}\.) .*$/, "");

function wrap(text: string, width: number): string {
  const lines: string[] = [];
  for (const word of text.split(" ")) {
    const last = lines.at(-1);
    if (last !== undefined && last.length + 1 + word.length <= Math.max(width, 20)) lines[lines.length - 1] = `${last} ${word}`;
    else lines.push(word);
  }
  return lines.join("\n");
}

function dedent(block: string): string {
  const lines = block.replace(/^\n+|\s+$/g, "").split("\n");
  const indent = Math.min(...lines.filter((line) => line.trim()).map((line) => line.search(/\S/)));
  return lines.map((line) => line.slice(indent)).join("\n");
}

// ── Completion ──────────────────────────────────────────────────────────────

/** A zsh completion function for the whole program: its commands, flags and choices. */
export function zshCompletion(app: App<any>): string {
  const quote = (text: string) => `'${text.replace(/'/g, `'\\''`)}'`;
  const brief = (text: string) => firstSentence(text).replace(/[\\[\]:]/g, "\\$&");
  const values = (field: Field<unknown>) => (field.choices ? `(${field.choices.join(" ")})` : " ");
  const common = ["(-h --help)-h[this page]", "(-h --help)--help[this page]", "--plain[no colour, no padding]"].map(quote);
  const specs = (args: Args = {}, positionals = true) => {
    let position = 0;
    return Object.entries(args).flatMap(([key, field]) => {
      if (field.kind === "positional") return positionals ? [quote(`${++position}:${kebab(key)}:${values(field)}`)] : [];
      if (field.kind === "rest") return positionals ? [quote(`*:${kebab(key)}:${values(field)}`)] : [];
      const names = [...(field.short ? [`-${field.short}`] : []), usageOf(key, field).split(" ")[0]!];
      const value = field.kind === "flag" ? "" : `:${kebab(key)}:${values(field)}`;
      return names.map((name) => quote(`${field.many ? "*" : `(${names.join(" ")})`}${name}${value && name.startsWith("--") ? "=" : ""}[${brief(field.help)}]${value}`));
    });
  };
  const own = "args" in app ? app.args : undefined;
  const commands = Object.entries(app.commands ?? {});
  const body = !commands.length
    ? [`_arguments ${[...common, ...specs(own)].join(" ")}`]
    : [
        `local curcontext="$curcontext" state line`,
        `_arguments -C ${[...common, ...specs(own, false), `'1: :->command'`, `'*::arg:->args'`].join(" ")}`,
        `case $state in`,
        `  command) local -a commands=(${commands.map(([key, sub]) => quote(`${key}:${brief(sub.help)}`)).join(" ")}); _describe -t commands command commands ;;`,
        `  args) case $words[1] in`,
        ...commands.map(([key, sub]) => `    ${key}) _arguments ${[...common, ...specs(sub.args)].join(" ")} ;;`),
        `    *) _arguments ${[...common, ...specs(own, false)].join(" ")} ;;`,
        `  esac ;;`,
        `esac`,
      ];
  // zsh has functions of its own named after a noun (`_hosts` completes host names), so ours carries a prefix.
  return [`#compdef ${app.name}`, `_cli_${app.name}() {`, ...body.map((line) => `  ${line}`), `}`, `_cli_${app.name} "$@"`, ""].join("\n");
}

// ── Output ──────────────────────────────────────────────────────────────────

const SGR = { bold: 1, dim: 2, red: 31, green: 32, yellow: 33, cyan: 36 } as const;
export type Style = keyof typeof SGR | readonly (keyof typeof SGR)[];

/** Where a run writes and what it can tell about its terminal; a test passes its own. */
export type Sys = {
  out: (text: string) => void;
  err: (text: string) => void;
  outTty: boolean;
  errTty: boolean;
  columns: number;
  env: Record<string, string | undefined>;
};

export type Io = {
  /** True for a pipe, `--plain` and `NO_COLOR`: no colour, no padding, tab-separated tables. */
  plain: boolean;
  width: number;
  paint: (style: Style, text: string) => string;
  print: (line: string) => void;
  /** Aligned columns under a bold header for a person; TSV when plain. */
  table: (head: readonly string[], rows: readonly (readonly string[])[], style?: (cell: string, column: number) => Style) => void;
};

const system = (): Sys => ({
  out: (text) => void process.stdout.write(text),
  err: (text) => void process.stderr.write(text),
  outTty: !!process.stdout.isTTY,
  errTty: !!process.stderr.isTTY,
  columns: process.stdout.columns ?? 100,
  env: process.env,
});

function io(sys: Sys, stream: "out" | "err", plainFlag: boolean): Io {
  const tty = stream === "out" ? sys.outTty : sys.errTty;
  const plain = plainFlag || !!sys.env.NO_COLOR || !(tty || !["", "0"].includes(sys.env.FORCE_COLOR ?? ""));
  const paint = (style: Style, text: string) => {
    const codes = (typeof style === "string" ? [style] : style).map((s) => SGR[s]);
    return plain || !codes.length || !text ? text : `\x1b[${codes.join(";")}m${text}\x1b[0m`;
  };
  const print = (line: string) => sys[stream](line + "\n");
  return {
    plain,
    width: Math.min(sys.columns, 100),
    paint,
    print,
    table(head, rows, style = () => []) {
      if (plain) return [head, ...rows].forEach((row) => print(row.join("\t")));
      const widths = head.map((h, c) => Math.max(h.length, ...rows.map((row) => (row[c] ?? "").length)));
      const line = (row: readonly string[], styleOf: (cell: string, column: number) => Style) =>
        print(row.map((cell, c) => paint(styleOf(cell, c), cell) + " ".repeat((widths[c] ?? 0) - cell.length)).join("  ").trimEnd());
      line(head.map((h) => h.toUpperCase()), () => "bold");
      for (const row of rows) line(row, style);
    },
  };
}
