import assert from "node:assert/strict";
import test from "node:test";

import {
  DEFAULT_CHUNK_LIMIT,
  clearHostCache,
  createHostReaders,
  hostId as globalHostId,
  rd1 as globalRd1,
} from "../skills/omnigent-agents/scripts/host_read.mjs";

const SAMPLE_HOSTS = [
  {
    host_id: "h-alpha",
    name: "alpha",
    status: "online",
    running_sessions: 2,
    resources: { load_1m: 0.75, mem_available_mb: 8192 },
  },
  {
    host_id: "h-beta",
    name: "beta",
    status: "online",
    running: 1,
    res: { load_1m: 1.5, mem_available_mb: 4096 },
  },
  {
    host_id: "h-gamma",
    name: "gamma",
    status: "offline",
    running_sessions: 0,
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

test("hostRows calls sys_host_list({ compact: true }) and normalizes shapes", async () => {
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

  const { tools: nullTools } = makeTools({ hostsResponse: null });
  assert.deepEqual(await createHostReaders(nullTools).hostRows(), []);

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

test("rd / readHostFiles reads in parallel and isolates per-path failures", async () => {
  const large = "X".repeat(DEFAULT_CHUNK_LIMIT + 512);
  const files = new Map([
    ["h-alpha:/workspace/one.txt", "first"],
    ["h-alpha:/workspace/big.txt", large],
  ]);

  let inFlight = 0;
  let maxInFlight = 0;
  const base = makeTools({ files });
  const tools = {
    ...base.tools,
    sys_host_read_file: async (args) => {
      inFlight += 1;
      maxInFlight = Math.max(maxInFlight, inFlight);
      await new Promise((resolve) => setTimeout(resolve, 15));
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
  assert.ok(maxInFlight >= 2, `expected parallel reads, max in-flight was ${maxInFlight}`);
  assert.equal(out["/workspace/one.txt"], "first");
  assert.equal(out["/workspace/big.txt"], large);
  assert.equal(typeof out["/workspace/missing.txt"], "object");
  assert.match(out["/workspace/missing.txt"].error, /ENOENT/);

  // Array form and empty form also work cleanly
  const arrOut = await api.readHostFiles("alpha", ["/workspace/one.txt"]);
  assert.deepEqual(arrOut, { "/workspace/one.txt": "first" });
  assert.deepEqual(await api.rd("alpha"), {});
});

test("has checks path existence without throwing on missing files", async () => {
  const files = new Map([["h-alpha:/workspace/present.md", "ok"]]);
  const inspectMap = new Map([
    ["h-alpha:/workspace/err-missing.md", { error: "ENOENT: not found" }],
    ["h-alpha:/workspace/meta-only", { path: "/workspace/meta-only", is_git_repo: true }],
  ]);
  const { tools, calls } = makeTools({ files, inspectMap });
  const api = createHostReaders(tools);

  assert.equal(await api.has("alpha", "/workspace/present.md"), true);
  assert.equal(await api.has("alpha", "/workspace/absent.md"), false);
  assert.equal(await api.has("alpha", "/workspace/err-missing.md"), false);
  assert.equal(await api.has("alpha", "/workspace/meta-only"), true);
  assert.deepEqual(calls.inspect[0], {
    host_id: "h-alpha",
    path: "/workspace/present.md",
  });

  // Thrown not-found error also returns false; unknown host still throws
  const { tools: throwingTools } = makeTools({
    sys_host_inspect_workspace: async ({ path }) => {
      if (path === "/workspace/boom") {
        throw new Error("502 bad gateway");
      }
      throw new Error("No such file or directory");
    },
  });
  const throwingApi = createHostReaders(throwingTools);
  assert.equal(await throwingApi.has("alpha", "/workspace/gone"), false);
  await assert.rejects(() => throwingApi.has("alpha", "/workspace/boom"), /502 bad gateway/);
  await assert.rejects(() => throwingApi.has("ghost", "/workspace/gone"), /Unknown host "ghost"/);
});

test("hostLoad returns concise { name, status, running, res } for online hosts only", async () => {
  const { tools } = makeTools();
  const api = createHostReaders(tools);

  const load = await api.hostLoad();
  assert.deepEqual(load, [
    {
      name: "alpha",
      status: "online",
      running: 2,
      res: { load_1m: 0.75, mem_available_mb: 8192 },
    },
    {
      name: "beta",
      status: "online",
      running: 1,
      res: { load_1m: 1.5, mem_available_mb: 4096 },
    },
  ]);
});

test("top-level exports bind lazily to globalThis tools", async () => {
  const files = new Map([["h-alpha:/workspace/hi.txt", "hi"]]);
  const { tools } = makeTools({ files });
  const saved = {
    sys_host_list: globalThis.sys_host_list,
    sys_host_read_file: globalThis.sys_host_read_file,
    sys_host_inspect_workspace: globalThis.sys_host_inspect_workspace,
  };
  try {
    clearHostCache();
    globalThis.sys_host_list = tools.sys_host_list;
    globalThis.sys_host_read_file = tools.sys_host_read_file;
    globalThis.sys_host_inspect_workspace = tools.sys_host_inspect_workspace;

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
