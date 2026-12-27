import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  DEFAULT_CHUNK_LIMIT,
  clearHostCache,
  createHostReaders,
  hostId as globalHostId,
  rd1 as globalRd1,
} from "../skills/omnigent-agents/scripts/host_read.mjs";

const HELPER_PATH = fileURLToPath(
  new URL("../skills/omnigent-agents/scripts/host_read.mjs", import.meta.url),
);
const SKILL_MD_PATH = fileURLToPath(
  new URL("../skills/omnigent-agents/SKILL.md", import.meta.url),
);

const SAMPLE_HOSTS = [
  {
    host_id: "h-alpha",
    name: "alpha",
    status: "online",
    running_sessions_count: 3,
    running_sessions: 99,
    resources: { load_1m: 0.75, mem_available_mb: 8192 },
  },
  {
    host_id: "h-beta",
    name: "beta",
    status: "online",
    running_sessions_count: 0,
    running_sessions: 5,
    res: { load_1m: 1.5, mem_available_mb: 4096 },
  },
  {
    host_id: "h-delta",
    name: "delta",
    status: "online",
    running_sessions: 2,
    resources: { load_1m: 0.25, mem_available_mb: 16384 },
  },
  {
    host_id: "h-gamma",
    name: "gamma",
    status: "offline",
    running_sessions_count: 0,
    resources: { load_1m: 0.0, mem_available_mb: 0 },
  },
];

function makeTools(overrides = {}) {
  const calls = {
    list: [],
    read: [],
    inspect: [],
  };
  const files = overrides.files ?? new Map();
  const inspectMap = overrides.inspectMap ?? new Map();
  const hostsResponse =
    "hostsResponse" in overrides ? overrides.hostsResponse : { hosts: SAMPLE_HOSTS };

  const tools = {
    sys_host_list:
      overrides.sys_host_list ??
      (async (args) => {
        calls.list.push(args);
        return hostsResponse;
      }),
    sys_host_read_file:
      overrides.sys_host_read_file ??
      (async (args) => {
        calls.read.push(args);
        const key = `${args.host_id}:${args.path}`;
        if (!files.has(key)) {
          return { error: `ENOENT: no such file: ${args.path}` };
        }
        const full = files.get(key);
        const offset = args.offset ?? 0;
        const limit = args.limit ?? DEFAULT_CHUNK_LIMIT;
        const slice = full.slice(offset, offset + limit);
        const nextOffset = offset + slice.length < full.length ? offset + slice.length : null;
        return {
          content: slice,
          next_offset: nextOffset,
          truncated: nextOffset !== null,
        };
      }),
    sys_host_inspect_workspace:
      overrides.sys_host_inspect_workspace ??
      (async (args) => {
        calls.inspect.push(args);
        const key = `${args.host_id}:${args.path}`;
        if (inspectMap.has(key)) {
          return inspectMap.get(key);
        }
        return { exists: files.has(key) };
      }),
  };

  return { tools, calls };
}

test("hostRows calls sys_host_list({ compact: true }), normalizes shapes, and rejects unrecognized replies", async () => {
  for (const response of [
    SAMPLE_HOSTS,
    { hosts: SAMPLE_HOSTS },
    { items: SAMPLE_HOSTS },
    { data: SAMPLE_HOSTS },
  ]) {
    const { tools, calls } = makeTools({ hostsResponse: response });
    const api = createHostReaders(tools);
    const rows = await api.hostRows();
    assert.deepEqual(rows, SAMPLE_HOSTS);
    assert.deepEqual(calls.list, [{ compact: true }]);
  }

  for (const badResponse of [null, undefined, "not-an-object", 42, { unexpected: true }]) {
    const { tools: badTools } = makeTools({ hostsResponse: badResponse });
    await assert.rejects(() => createHostReaders(badTools).hostRows(), /unrecognized response/i);
  }

  const { tools: errTools } = makeTools({ hostsResponse: { error: "server down" } });
  await assert.rejects(
    () => createHostReaders(errTools).hostRows(),
    /sys_host_list failed: server down/,
  );
});

test("hostId resolves names, caches lookups, clears cache, and errors with known hosts", async () => {
  const { tools, calls } = makeTools();
  const api = createHostReaders(tools);

  assert.equal(await api.hostId("alpha"), "h-alpha");
  assert.equal(await api.hostId("beta"), "h-beta");
  assert.equal(await api.hostId("alpha"), "h-alpha");
  assert.equal(calls.list.length, 1, "host_id lookups should be cached after first list call");

  api.clearHostCache();
  assert.equal(await api.hostId("alpha"), "h-alpha");
  assert.equal(calls.list.length, 2, "clearHostCache should force a fresh sys_host_list call");

  await assert.rejects(
    () => api.hostId("unknown-box"),
    (err) => {
      assert.match(err.message, /Unknown host "unknown-box"/);
      assert.match(err.message, /alpha/);
      assert.match(err.message, /beta/);
      assert.match(err.message, /gamma/);
      return true;
    },
  );

  await assert.rejects(() => api.hostId(""), /non-empty string/);
});

test("rd1 / readHostFile reads small and empty files and surfaces remote errors", async () => {
  const files = new Map([
    ["h-alpha:/workspace/small.txt", "hello world\n"],
    ["h-alpha:/workspace/empty.txt", ""],
  ]);
  const { tools, calls } = makeTools({ files });
  const api = createHostReaders(tools);

  assert.equal(await api.rd1("alpha", "/workspace/small.txt"), "hello world\n");
  assert.equal(await api.readHostFile("alpha", "/workspace/empty.txt"), "");
  assert.deepEqual(calls.read[0], {
    host_id: "h-alpha",
    path: "/workspace/small.txt",
    offset: 0,
    limit: DEFAULT_CHUNK_LIMIT,
  });

  await assert.rejects(
    () => api.rd1("alpha", "/workspace/missing.txt"),
    (err) => {
      assert.match(err.message, /Failed to read alpha:\/workspace\/missing\.txt/);
      assert.match(err.message, /ENOENT/);
      assert.equal(err.host, "alpha");
      assert.equal(err.path, "/workspace/missing.txt");
      assert.match(err.remoteError, /ENOENT/);
      return true;
    },
  );
});

test("rd1 transparently reassembles >64 KB multi-chunk files until EOF", async () => {
  const chunkA = "A".repeat(DEFAULT_CHUNK_LIMIT);
  const chunkB = "B".repeat(DEFAULT_CHUNK_LIMIT);
  const chunkC = "C".repeat(19_456);
  const expected = chunkA + chunkB + chunkC;
  assert.ok(expected.length > 2 * DEFAULT_CHUNK_LIMIT);

  const files = new Map([["h-alpha:/workspace/large.log", expected]]);
  const { tools, calls } = makeTools({ files });
  const api = createHostReaders(tools);

  const actual = await api.rd1("alpha", "/workspace/large.log");
  assert.equal(actual.length, expected.length);
  assert.equal(actual, expected);
  assert.deepEqual(
    calls.read.map((c) => ({ offset: c.offset, limit: c.limit })),
    [
      { offset: 0, limit: DEFAULT_CHUNK_LIMIT },
      { offset: DEFAULT_CHUNK_LIMIT, limit: DEFAULT_CHUNK_LIMIT },
      { offset: DEFAULT_CHUNK_LIMIT * 2, limit: DEFAULT_CHUNK_LIMIT },
    ],
  );
});

test("rd1 stops cleanly when next_offset does not advance (next_offset <= offset)", async () => {
  let readCount = 0;
  const { tools } = makeTools({
    sys_host_read_file: async ({ offset }) => {
      readCount += 1;
      if (offset === 0) {
        return { content: "part1-", next_offset: 6 };
      }
      return { content: "part2", next_offset: 6 };
    },
  });
  const api = createHostReaders(tools);

  assert.equal(await api.rd1("alpha", "/workspace/stalled.txt"), "part1-part2");
  assert.equal(readCount, 2);
});

test("rd / readHostFiles reads in parallel with deterministic barrier and isolates per-path failures", async () => {
  const large = "X".repeat(DEFAULT_CHUNK_LIMIT + 512);
  const files = new Map([
    ["h-alpha:/workspace/one.txt", "first"],
    ["h-alpha:/workspace/big.txt", large],
  ]);

  let inFlight = 0;
  let maxInFlight = 0;
  let arrived = 0;
  let releaseBarrier;
  const barrier = new Promise((resolve) => {
    releaseBarrier = resolve;
  });

  const base = makeTools({ files });
  const tools = {
    ...base.tools,
    sys_host_read_file: async (args) => {
      inFlight += 1;
      maxInFlight = Math.max(maxInFlight, inFlight);
      if ((args.offset ?? 0) === 0 && arrived < 3) {
        arrived += 1;
        if (arrived === 3) {
          releaseBarrier();
        }
        await barrier;
      }
      try {
        return await base.tools.sys_host_read_file(args);
      } finally {
        inFlight -= 1;
      }
    },
  };

  const api = createHostReaders(tools);
  const out = await api.rd(
    "alpha",
    "/workspace/one.txt",
    "/workspace/missing.txt",
    "/workspace/big.txt",
  );

  assert.equal(base.calls.list.length, 1, "cold cache should resolve host once before Promise.all");
  assert.equal(maxInFlight, 3, `expected all 3 reads in flight concurrently, got ${maxInFlight}`);
  assert.equal(out["/workspace/one.txt"], "first");
  assert.equal(out["/workspace/big.txt"], large);
  assert.equal(typeof out["/workspace/missing.txt"], "object");
  assert.match(out["/workspace/missing.txt"].error, /ENOENT/);

  // Array form and empty form also work cleanly
  const arrOut = await api.readHostFiles("alpha", ["/workspace/one.txt"]);
  assert.deepEqual(arrOut, { "/workspace/one.txt": "first" });
  assert.deepEqual(await api.rd("alpha"), {});
});

test("has distinguishes missing paths from gateway and invalid-path inspection errors", async () => {
  const files = new Map([["h-alpha:/workspace/present.md", "ok"]]);
  const inspectMap = new Map([
    ["h-alpha:/workspace/err-missing.md", { error: "ENOENT: not found" }],
    ["h-alpha:/workspace/meta-only", { path: "/workspace/meta-only", is_git_repo: true }],
    ["h-alpha:/workspace/meta-size", { path: "/workspace/meta-size", size: 42 }],
    ["h-alpha:/workspace/gateway-err", { error: "502 bad gateway" }],
    ["h-alpha:relative/path.md", { error: "path must be absolute" }],
    ["h-alpha:relative/ENOENT", { isError: true, error: "invalid_arguments" }],
    ["h-alpha:/workspace/ENOENT.log", { error: "502 bad gateway" }],
  ]);
  const { tools, calls } = makeTools({ files, inspectMap });
  const api = createHostReaders(tools);

  assert.equal(await api.has("alpha", "/workspace/present.md"), true);
  assert.equal(await api.has("alpha", "/workspace/absent.md"), false);
  assert.equal(await api.has("alpha", "/workspace/err-missing.md"), false);
  assert.equal(await api.has("alpha", "/workspace/meta-only"), true);
  assert.equal(await api.has("alpha", "/workspace/meta-size"), true);
  assert.deepEqual(calls.inspect[0], {
    host_id: "h-alpha",
    path: "/workspace/present.md",
  });

  // Returned non-missing errors must throw rather than silently returning false,
  // even when the echoed file path itself contains ENOENT
  await assert.rejects(() => api.has("alpha", "/workspace/gateway-err"), /502 bad gateway/);
  await assert.rejects(() => api.has("alpha", "relative/path.md"), /path must be absolute/);
  await assert.rejects(() => api.has("alpha", "relative/ENOENT"), /invalid_arguments/);
  await assert.rejects(() => api.has("alpha", "/workspace/ENOENT.log"), /502 bad gateway/);

  // Strict inspection object validation (F4): reject unrecognized objects, non-boolean exists, arrays
  for (const badInspect of [
    { unexpected: true },
    { content: [{ type: "text", text: JSON.stringify({ unexpected: true }) }] },
    { exists: "false" },
    { exists: 1 },
    [],
    { content: [{ type: "text", text: "[]" }] },
  ]) {
    const { tools: badInspectTools } = makeTools({
      sys_host_inspect_workspace: async () => badInspect,
    });
    const badInspectApi = createHostReaders(badInspectTools);
    await assert.rejects(
      () => badInspectApi.has("alpha", "/workspace/check"),
      /unrecognized response/i,
    );
    await assert.rejects(
      () => badInspectApi.inspectHostPath("alpha", "/workspace/check"),
      /unrecognized response/i,
    );
  }

  // Host-lookup errors must propagate even if the error message matches missing-file patterns
  const { tools: hostNotFoundTools } = makeTools({
    hostsResponse: { error: "host not found" },
  });
  await assert.rejects(
    () => createHostReaders(hostNotFoundTools).has("alpha", "/workspace/present.md"),
    /host not found/,
  );

  // Thrown not-found error also returns false; gateway/unknown-host errors still throw
  const { tools: throwingTools } = makeTools({
    sys_host_inspect_workspace: async ({ path }) => {
      if (path === "/workspace/boom" || path === "/workspace/ENOENT.log") {
        throw new Error("502 bad gateway");
      }
      throw new Error("No such file or directory");
    },
  });
  const throwingApi = createHostReaders(throwingTools);
  assert.equal(await throwingApi.has("alpha", "/workspace/gone"), false);
  await assert.rejects(() => throwingApi.has("alpha", "/workspace/boom"), /502 bad gateway/);
  await assert.rejects(() => throwingApi.has("alpha", "/workspace/ENOENT.log"), /502 bad gateway/);
  await assert.rejects(() => throwingApi.has("ghost", "/workspace/gone"), /Unknown host "ghost"/);
});

test("hostLoad reads canonical running_sessions_count first (preserving 0) for online hosts only", async () => {
  const { tools } = makeTools();
  const api = createHostReaders(tools);

  const load = await api.hostLoad();
  assert.deepEqual(load, [
    {
      name: "alpha",
      status: "online",
      running: 3,
      res: { load_1m: 0.75, mem_available_mb: 8192 },
    },
    {
      name: "beta",
      status: "online",
      running: 0,
      res: { load_1m: 1.5, mem_available_mb: 4096 },
    },
    {
      name: "delta",
      status: "online",
      running: 2,
      res: { load_1m: 0.25, mem_available_mb: 16384 },
    },
  ]);
});

test("createHostReaders resolves mcp__omnigent__sys_host_* bindings and documented code-mode REPL snippets run with res.output", async () => {
  const files = new Map([["h-alpha:/workspace/repl.txt", "from-repl"]]);
  const { tools } = makeTools({ files });
  const rawSrc = fs.readFileSync(HELPER_PATH, "utf8");
  const skillMd = fs.readFileSync(SKILL_MD_PATH, "utf8");

  const jsBlocks = [...skillMd.matchAll(/```js\n([\s\S]*?)\n```/g)].map((m) => m[1]);
  const skillSnippet = jsBlocks.find((block) => block.includes("tools.exec_command"));
  assert.ok(skillSnippet, "SKILL.md must contain a documented code-mode REPL js snippet");

  const headerCommentMatch = rawSrc.match(/^\/\*\*([\s\S]*?)\*\//);
  assert.ok(headerCommentMatch, "host_read.mjs must have a header doc comment");
  const headerLines = headerCommentMatch[1]
    .split("\n")
    .map((line) => line.replace(/^\s*\*\s?/, ""));
  const startIdx = headerLines.findIndex((line) => line.trim().startsWith("const res = await tools.exec_command"));
  const endIdx = headerLines.findIndex(
    (line, idx) => idx >= startIdx && line.includes("createHostReaders(tools);"),
  );
  assert.ok(
    startIdx !== -1 && endIdx >= startIdx,
    "host_read.mjs header must contain the documented code-mode REPL snippet",
  );
  const headerSnippet = headerLines
    .slice(startIdx, endIdx + 1)
    .map((line) => line.trim())
    .join("\n");

  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;

  const prefixedTools = {
    mcp__omnigent__sys_host_list: tools.sys_host_list,
    mcp__omnigent__sys_host_read_file: tools.sys_host_read_file,
    mcp__omnigent__sys_host_inspect_workspace: tools.sys_host_inspect_workspace,
  };

  const api = createHostReaders(prefixedTools);
  assert.equal(await api.hostId("alpha"), "h-alpha");
  assert.equal(await api.rd1("alpha", "/workspace/repl.txt"), "from-repl");
  assert.equal(await api.has("alpha", "/workspace/repl.txt"), true);
  assert.equal((await api.hostLoad())[0].running, 3);

  // Execute both documented REPL snippets in an isolated scope with NO `fs` global
  // and a fake `tools.exec_command` returning `{ exit_code, output }` (no `stdout`/`stderr`)
  for (const [label, snippet] of [
    ["SKILL.md", skillSnippet],
    ["host_read.mjs header", headerSnippet],
  ]) {
    assert.doesNotMatch(snippet, /\bfs\b/, `${label} snippet must not rely on fs`);
    assert.doesNotMatch(snippet, /\bres\.stdout\b/, `${label} snippet must use res.output`);
    assert.doesNotMatch(snippet, /\bres\.stderr\b/, `${label} snippet must use res.output`);

    const execCalls = [];
    const replTools = {
      ...prefixedTools,
      exec_command: async (args) => {
        execCalls.push(args);
        return { exit_code: 0, output: rawSrc };
      },
    };
    const runner = new AsyncFunction(
      "tools",
      `"use strict";\n${snippet}\nreturn { rd, rd1, has, hostLoad, hostId };`,
    );
    const replApi = await runner(replTools);
    assert.equal(execCalls.length, 1, `${label}: should invoke tools.exec_command once`);
    assert.equal(
      await replApi.rd1("alpha", "/workspace/repl.txt"),
      "from-repl",
      `${label}: rd1`,
    );
    assert.equal(
      await replApi.has("alpha", "/workspace/missing.txt"),
      false,
      `${label}: has`,
    );
    assert.equal((await replApi.hostLoad())[0].running, 3, `${label}: hostLoad`);

    // Non-zero exit_code must surface res.output as the error diagnostic
    const failingTools = {
      ...prefixedTools,
      exec_command: async () => ({ exit_code: 1, output: "cat: permission denied" }),
    };
    await assert.rejects(
      () => runner(failingTools),
      /cat: permission denied/,
      `${label}: non-zero exit_code should surface res.output`,
    );
  }
});

test("decodes MCP envelopes ({ content: [...] } and [{ type: 'text', text }]) across all helpers", async () => {
  const files = new Map([
    ["h-alpha:/workspace/a.txt", "alpha-data"],
    ["h-alpha:/workspace/b.txt", "beta-data"],
  ]);

  const wrapEnvelope = (payload) => ({
    content: [{ type: "text", text: JSON.stringify(payload) }],
  });
  const wrapBlocks = (payload) => [{ type: "text", text: JSON.stringify(payload) }];

  for (const [label, wrap] of [
    ["envelope", wrapEnvelope],
    ["blocks", wrapBlocks],
  ]) {
    const base = makeTools({ files });
    const wrappedTools = {
      mcp__omnigent__sys_host_list: async (args) => wrap(await base.tools.sys_host_list(args)),
      mcp__omnigent__sys_host_read_file: async (args) =>
        wrap(await base.tools.sys_host_read_file(args)),
      mcp__omnigent__sys_host_inspect_workspace: async (args) =>
        wrap(await base.tools.sys_host_inspect_workspace(args)),
    };
    const api = createHostReaders(wrappedTools);

    assert.equal((await api.hostRows()).length, SAMPLE_HOSTS.length, `${label}: hostRows`);
    assert.equal(await api.rd1("alpha", "/workspace/a.txt"), "alpha-data", `${label}: rd1`);
    assert.deepEqual(
      await api.rd("alpha", "/workspace/a.txt", "/workspace/b.txt"),
      { "/workspace/a.txt": "alpha-data", "/workspace/b.txt": "beta-data" },
      `${label}: rd`,
    );
    assert.equal(await api.has("alpha", "/workspace/a.txt"), true, `${label}: has true`);
    assert.equal(await api.has("alpha", "/workspace/nope.txt"), false, `${label}: has false`);
    assert.equal((await api.hostLoad())[1].running, 0, `${label}: hostLoad`);
  }

  // isError: true envelopes and unrecognized replies throw clear errors
  const { tools: isErrListTools } = makeTools({
    sys_host_list: async () => ({
      content: [{ type: "text", text: "daemon unavailable" }],
      isError: true,
    }),
  });
  await assert.rejects(
    () => createHostReaders(isErrListTools).hostRows(),
    /sys_host_list failed: daemon unavailable/,
  );

  const { tools: isErrReadTools } = makeTools({
    sys_host_read_file: async () => ({
      content: [{ type: "text", text: "permission denied" }],
      isError: true,
    }),
    sys_host_inspect_workspace: async ({ path }) => {
      if (path === "/workspace/missing") {
        return { content: [{ type: "text", text: "ENOENT: not found" }], isError: true };
      }
      if (path === "relative/ENOENT") {
        return {
          content: [
            {
              type: "text",
              text: JSON.stringify({ error: "invalid_arguments", path: "relative/ENOENT" }),
            },
          ],
          isError: true,
        };
      }
      if (path === "ENOENT.log") {
        return {
          content: [
            {
              type: "text",
              text: JSON.stringify({ error: "502 bad gateway", path: "ENOENT.log" }),
            },
          ],
          isError: true,
        };
      }
      if (path === "/workspace/code-only-enoent") {
        return {
          content: [{ type: "text", text: JSON.stringify({ code: "ENOENT" }) }],
          isError: true,
        };
      }
      if (path === "/workspace/code-only-enoent-with-generic-error") {
        return {
          content: [
            {
              type: "text",
              text: JSON.stringify({
                error: "stat_failed",
                message: "request failed",
                code: "ENOENT",
              }),
            },
          ],
          isError: true,
        };
      }
      if (path === "/workspace/structured-code-only-enoent") {
        return { error: "stat_failed", message: "request failed", code: "ENOENT" };
      }
      return { content: [{ type: "text", text: "502 bad gateway" }], isError: true };
    },
  });
  const isErrApi = createHostReaders(isErrReadTools);
  await assert.rejects(() => isErrApi.rd1("alpha", "/workspace/secret"), /permission denied/);
  const rdOut = await isErrApi.rd("alpha", "/workspace/secret");
  assert.match(rdOut["/workspace/secret"].error, /permission denied/);
  assert.equal(await isErrApi.has("alpha", "/workspace/missing"), false);
  await assert.rejects(() => isErrApi.has("alpha", "/workspace/err"), /502 bad gateway/);

  // F6: JSON-encoded MCP isError envelopes extract structured error/code/message
  // without leaking echoed path fields (e.g. containing "ENOENT") into remoteError
  await assert.rejects(
    () => isErrApi.has("alpha", "relative/ENOENT"),
    (err) => {
      assert.match(err.message, /invalid_arguments/);
      assert.equal(err.remoteError, "invalid_arguments");
      return true;
    },
  );
  await assert.rejects(
    () => isErrApi.has("alpha", "ENOENT.log"),
    (err) => {
      assert.match(err.message, /502 bad gateway/);
      assert.equal(err.remoteError, "502 bad gateway");
      return true;
    },
  );
  assert.equal(await isErrApi.has("alpha", "/workspace/code-only-enoent"), false);
  assert.equal(
    await isErrApi.has("alpha", "/workspace/code-only-enoent-with-generic-error"),
    false,
  );
  assert.equal(await isErrApi.has("alpha", "/workspace/structured-code-only-enoent"), false);

  // Unrecognized/non-object/malformed MCP replies must throw rather than returning empty values
  for (const badPayload of [
    null,
    "raw-string",
    [],
    { unexpected: true },
    { content: [{ type: "text", text: JSON.stringify({ unexpected: true }) }] },
    { content: [{ type: "text", text: "not-json" }] },
    { content: [] },
    [{ type: "image", data: "abc" }],
  ]) {
    const { tools: badReadTools } = makeTools({
      sys_host_read_file: async () => badPayload,
      sys_host_inspect_workspace: async () => badPayload,
    });
    const badApi = createHostReaders(badReadTools);
    await assert.rejects(
      () => badApi.rd1("alpha", "/workspace/x.txt"),
      /unrecognized|invalid JSON|without a text payload/i,
    );
    await assert.rejects(
      () => badApi.has("alpha", "/workspace/x.txt"),
      /unrecognized|invalid JSON|without a text payload/i,
    );
  }
});

test("top-level exports bind lazily to globalThis and globalThis.tools (prefixed and unprefixed)", async () => {
  const files = new Map([["h-alpha:/workspace/hi.txt", "hi"]]);
  const { tools } = makeTools({ files });
  const keys = [
    "tools",
    "sys_host_list",
    "sys_host_read_file",
    "sys_host_inspect_workspace",
    "mcp__omnigent__sys_host_list",
    "mcp__omnigent__sys_host_read_file",
    "mcp__omnigent__sys_host_inspect_workspace",
  ];
  const saved = Object.fromEntries(keys.map((k) => [k, globalThis[k]]));
  const resetGlobals = () => {
    clearHostCache();
    for (const k of keys) {
      delete globalThis[k];
    }
  };
  try {
    // 1. globalThis.tools with short names (sys_host_*)
    resetGlobals();
    globalThis.tools = {
      sys_host_list: tools.sys_host_list,
      sys_host_read_file: tools.sys_host_read_file,
      sys_host_inspect_workspace: tools.sys_host_inspect_workspace,
    };
    assert.equal(await globalHostId("alpha"), "h-alpha");
    assert.equal(await globalRd1("alpha", "/workspace/hi.txt"), "hi");

    // 2. globalThis.tools with prefixed names (mcp__omnigent__sys_host_*)
    resetGlobals();
    globalThis.tools = {
      mcp__omnigent__sys_host_list: tools.sys_host_list,
      mcp__omnigent__sys_host_read_file: tools.sys_host_read_file,
      mcp__omnigent__sys_host_inspect_workspace: tools.sys_host_inspect_workspace,
    };
    assert.equal(await globalHostId("alpha"), "h-alpha");
    assert.equal(await globalRd1("alpha", "/workspace/hi.txt"), "hi");

    // 3. globalThis with short names (sys_host_*)
    resetGlobals();
    globalThis.sys_host_list = tools.sys_host_list;
    globalThis.sys_host_read_file = tools.sys_host_read_file;
    globalThis.sys_host_inspect_workspace = tools.sys_host_inspect_workspace;
    assert.equal(await globalHostId("alpha"), "h-alpha");
    assert.equal(await globalRd1("alpha", "/workspace/hi.txt"), "hi");

    // 4. globalThis with prefixed names (mcp__omnigent__sys_host_*)
    resetGlobals();
    globalThis.mcp__omnigent__sys_host_list = tools.sys_host_list;
    globalThis.mcp__omnigent__sys_host_read_file = tools.sys_host_read_file;
    globalThis.mcp__omnigent__sys_host_inspect_workspace = tools.sys_host_inspect_workspace;
    assert.equal(await globalHostId("alpha"), "h-alpha");
    assert.equal(await globalRd1("alpha", "/workspace/hi.txt"), "hi");
  } finally {
    clearHostCache();
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) {
        delete globalThis[k];
      } else {
        globalThis[k] = v;
      }
    }
  }
});

test("missing required MCP tool throws a clear error", async () => {
  const api = createHostReaders({});
  await assert.rejects(() => api.hostRows(), /Missing required Omnigent MCP tool: sys_host_list/);
});
