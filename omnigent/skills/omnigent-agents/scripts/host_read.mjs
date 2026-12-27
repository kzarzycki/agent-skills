/**
 * Generalized multi-host read helpers for Omnigent MCP tools.
 *
 * Replaces `ssh <host> cat ...` in coordinators and code-mode REPLs with
 * `sys_host_list`, `sys_host_read_file` (with transparent >64 KB chunked
 * reassembly), and `sys_host_inspect_workspace`.
 *
 * Usage in a code-mode REPL (where `sys_host_*` tools are globals):
 *   import { rd, rd1, has, hostLoad, hostId, hostRows } from "./host_read.mjs";
 *   const files = await rd("worker-a", "/workspace/a.md", "/workspace/b.md");
 *
 * Usage with explicit tool bindings (scripts or unit tests):
 *   import { createHostReaders } from "./host_read.mjs";
 *   const { rd, rd1, has, hostLoad } = createHostReaders({
 *     sys_host_list,
 *     sys_host_read_file,
 *     sys_host_inspect_workspace,
 *   });
 */

export const DEFAULT_CHUNK_LIMIT = 65536;

const MISSING_ERROR_RE = /not found|enoent|no such file|does not exist/i;

function resolveTool(tools, name) {
  const source = tools ?? globalThis;
  const fn = source?.[name];
  if (typeof fn !== "function") {
    throw new Error(`Missing required Omnigent MCP tool: ${name}`);
  }
  return fn;
}

function normalizeHostRows(response) {
  if (response == null) {
    return [];
  }
  if (Array.isArray(response)) {
    return response;
  }
  if (typeof response === "object") {
    if (response.error) {
      throw new Error(`sys_host_list failed: ${response.error}`);
    }
    if (Array.isArray(response.hosts)) {
      return response.hosts;
    }
    if (Array.isArray(response.items)) {
      return response.items;
    }
    if (Array.isArray(response.data)) {
      return response.data;
    }
  }
  return [];
}

function rowId(row) {
  if (!row || typeof row !== "object") {
    return null;
  }
  return row.host_id ?? row.id ?? null;
}

/**
 * Create a self-contained set of multi-host read helpers with an isolated
 * host-name-to-ID cache.
 *
 * @param {object} [tools] Optional object providing `sys_host_list`,
 *   `sys_host_read_file`, and `sys_host_inspect_workspace`. Defaults to
 *   `globalThis` (resolved lazily on each call).
 * @param {object} [options]
 * @param {number} [options.chunkLimit=65536] Max bytes per `sys_host_read_file` call.
 */
export function createHostReaders(tools, options = {}) {
  const chunkLimit = options.chunkLimit ?? DEFAULT_CHUNK_LIMIT;
  if (!Number.isInteger(chunkLimit) || chunkLimit <= 0) {
    throw new RangeError(`chunkLimit must be a positive integer, got ${chunkLimit}`);
  }

  const hostIdCache = new Map();

  function clearHostCache() {
    hostIdCache.clear();
  }

  async function hostRows() {
    const sysHostList = resolveTool(tools, "sys_host_list");
    const response = await sysHostList({ compact: true });
    return normalizeHostRows(response);
  }

  async function hostId(name) {
    if (typeof name !== "string" || name.trim() === "") {
      throw new Error("Host name must be a non-empty string");
    }
    if (hostIdCache.has(name)) {
      return hostIdCache.get(name);
    }

    const rows = await hostRows();
    const knownNames = [];
    for (const row of rows) {
      const id = rowId(row);
      if (row && typeof row.name === "string" && row.name !== "") {
        knownNames.push(row.name);
        if (id != null) {
          hostIdCache.set(row.name, id);
        }
      }
      if (id != null) {
        hostIdCache.set(String(id), id);
      }
    }

    if (hostIdCache.has(name)) {
      return hostIdCache.get(name);
    }

    const known = knownNames.length > 0 ? knownNames.join(", ") : "(none)";
    throw new Error(`Unknown host "${name}". Known hosts: ${known}`);
  }

  async function readHostFileWithId(host, host_id, path) {
    if (typeof path !== "string" || path.trim() === "") {
      throw new Error("File path must be a non-empty string");
    }
    const sysHostReadFile = resolveTool(tools, "sys_host_read_file");
    const chunks = [];
    let offset = 0;

    while (true) {
      const r = await sysHostReadFile({
        host_id,
        path,
        offset,
        limit: chunkLimit,
      });
      if (!r || typeof r !== "object") {
        const err = new Error(`Failed to read ${host}:${path}: empty response`);
        err.host = host;
        err.path = path;
        throw err;
      }
      if (r.error) {
        const err = new Error(`Failed to read ${host}:${path}: ${r.error}`);
        err.host = host;
        err.path = path;
        err.remoteError = r.error;
        throw err;
      }
      if (typeof r.content === "string") {
        chunks.push(r.content);
      }
      if (r.next_offset == null || r.next_offset <= offset) {
        break;
      }
      offset = r.next_offset;
    }

    return chunks.join("");
  }

  async function readHostFile(host, path) {
    const host_id = await hostId(host);
    return readHostFileWithId(host, host_id, path);
  }

  async function readHostFiles(host, ...paths) {
    const flatPaths = paths.flat();
    if (flatPaths.length === 0) {
      return {};
    }
    const host_id = await hostId(host);
    const entries = await Promise.all(
      flatPaths.map(async (path) => {
        try {
          const content = await readHostFileWithId(host, host_id, path);
          return [path, content];
        } catch (err) {
          const message = err instanceof Error ? err.message : String(err);
          return [path, { error: message }];
        }
      }),
    );
    return Object.fromEntries(entries);
  }

  async function inspectHostPath(host, path) {
    if (typeof path !== "string" || path.trim() === "") {
      throw new Error("Path must be a non-empty string");
    }
    const host_id = await hostId(host);
    const sysHostInspectWorkspace = resolveTool(tools, "sys_host_inspect_workspace");
    return sysHostInspectWorkspace({ host_id, path });
  }

  async function has(host, path) {
    try {
      const r = await inspectHostPath(host, path);
      if (!r || typeof r !== "object" || r.error) {
        return false;
      }
      if (typeof r.exists === "boolean") {
        return r.exists;
      }
      return true;
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      if (MISSING_ERROR_RE.test(message)) {
        return false;
      }
      throw err;
    }
  }

  async function hostLoad() {
    const rows = await hostRows();
    return rows
      .filter((h) => h && (h.status === "online" || (h.status == null && h.online === true)))
      .map((h) => ({
        name: h.name,
        status: h.status ?? "online",
        running: h.running_sessions ?? h.running ?? h.active_sessions ?? null,
        res: h.resources ?? h.res ?? null,
      }));
  }

  return {
    hostRows,
    hostId,
    rd1: readHostFile,
    readHostFile,
    rd: readHostFiles,
    readHostFiles,
    has,
    inspectHostPath,
    hostLoad,
    clearHostCache,
  };
}

const defaultReaders = createHostReaders();

export const {
  hostRows,
  hostId,
  rd1,
  readHostFile,
  rd,
  readHostFiles,
  has,
  inspectHostPath,
  hostLoad,
  clearHostCache,
} = defaultReaders;
