"""The environment variables a test run must not see, one list for the root `conftest.py` and the repo test that
checks it (tests/test_env_reads.py, #2455).

A test sees the same environment wherever it runs: on a host, in a cloud VM, in a PR's CI, in the merge queue. The
root conftest clears every variable here before each test, and a test that needs one sets it itself. Product code
under `tools/` and a package's `scripts/` that reads an environment variable by literal name must find the name in
RUNNER, SESSION, SESSION_PREFIXES or HOST_NEUTRAL, so a new read is decided when it is written, not after a queue run
fails.
"""

# git's repository variables: a git hook (pre-push in a linked worktree) exports them, and a test that runs `git` in its
# own temp repo would act on the pushing repo instead (#4355, #5110). Matches `git rev-parse --local-env-vars`. The root
# conftest drops them when it is imported, since a session or module fixture runs before the per-test clearing.
GIT_REPO = (
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_CONFIG",
    "GIT_CONFIG_COUNT",
    "GIT_CONFIG_PARAMETERS",
    "GIT_DIR",
    "GIT_GRAFT_FILE",
    "GIT_IMPLICIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_NO_REPLACE_OBJECTS",
    "GIT_OBJECT_DIRECTORY",
    "GIT_PREFIX",
    "GIT_REPLACE_REF_BASE",
    "GIT_SHALLOW_FILE",
    "GIT_WORK_TREE",
)

# Where the run happens: the merge queue's batch (GITHUB_HEAD_REF under `mergify/merge-queue/`, GATE_IN_QUEUE) and the
# runner's own variables, which product code reads to pick a policy or an output.
RUNNER = (
    "GATE_IN_QUEUE",
    "GITHUB_ACTIONS",
    "GITHUB_API_URL",
    "GITHUB_EVENT_NAME",
    "GITHUB_HEAD_REF",
    "GITHUB_OUTPUT",
    "GITHUB_REF_NAME",
    "GITHUB_REPOSITORY",
    "GITHUB_SHA",
    "GITHUB_STEP_SUMMARY",
    "GITHUB_TOKEN",
    "GITHUB_WORKFLOW_REF",
    "GITHUB_WORKSPACE",
    "AGENT_SKILLS_GATEKEEPER_DIR",  # one_shot.py's pointer at the gatekeeper skill (#3019): a test names it itself
    "REPO",
    "RUN_JSON",
    # the pre-commit framework's pre-push variables, which the gatekeeper's push guards read in place of git's stdin
    # rows (#3880): a test run from a pre-push hook must not see the push that started it (#4238)
    "PRE_COMMIT",
    "PRE_COMMIT_LOCAL_BRANCH",
    "PRE_COMMIT_REMOTE_BRANCH",
    "PRE_COMMIT_TO_REF",
    "PRE_COMMIT_REMOTE_NAME",  # the remote the push goes to, read as the destination of every pushed ref (#4238)
    "PRE_COMMIT_REMOTE_URL",  # its push URL, which names the repo the guards ask about (#4238)
    # gh CLI's target repository override, read by hold_guard for `gh pr create` (#4238)
    "GH_REPO",
    # the resources queue's test seams (heavy.py): another /proc/meminfo, /proc/self/cgroup and cgroup root (#4757)
    "RESOURCES_MEMINFO",
    "RESOURCES_SELF_CGROUP",
    "RESOURCES_CGROUP_ROOT",
    # a host's collector and the trace it runs in: gatekeeper_otel.py sends spans when the endpoint is set (#5154)
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
    "OTEL_EXPORTER_OTLP_HEADERS",
    "TRACEPARENT",
)
RUNNER += GIT_REPO

# Which agent session the run is in: an Omnigent session, a cloud VM's marker, the host's model and effort defaults.
SESSION = (
    "OMNIGENT_RUNNER_PRIMARY_SESSION_ID",
    "OMNIGENT_SESSION_ID",
    "OMNIGENT_QUESTION_SESSION_ID",
    "OMNIGENT_SESSION_URL",
    "LOOP_SESSION_URL",
    # the harnesses' own marks, by which `approve` says an agent session recorded it (#5304)
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CODEX_CI",
    "AGENT_SESSION_ID",
    "CURSOR_AGENT",
    "ANTIGRAVITY_SESSION_ID",
    "OMNIGENT_SESSION_LINK",  # engineering-loop's loop.session_link() reads it, through a constant (#3879, #4679)
    "OMNIGENT_TERMINAL_LAUNCH_SESSION_ID",
    "LOOP_HEAVY_LOCK",
    "LOOP_HEAVY_ADMITTED",
    "OMNIGENT_PERMISSION_MODE",
    "OMNIGENT_RUNNER_TOKEN",  # cloud_verifier.py reads it; main's own test_env_reads was red on it (#2804)
    "CLAUDE_CODE_REMOTE",
    "ANTIGRAVITY_CLOUD",  # agy-cloud VM marker read by cloud-run's claude_cloud.py (#5505)
    "JULES_SESSION_ID",  # agy-cloud VM session marker read by cloud-run's claude_cloud.py (#5505)
    "LOOP_HOST_NAME",  # the gatekeeper's name for this host and its cloud route, which a repo's `land.needs` is matched for (#3133)
    "LOOP_CLOUD_KIND",
    "OMNIGENT_AGY_PANE_CMD",  # a shell command omnigent_agent.py runs to read an agy pane; a test that needs it sets it (#3020)
    "OMNIGENT_MCP_REGISTRY_SERVICES",  # services omnigent_agent.py start attaches to every session; a test that needs it sets it (#3203)
    "NOTIFY_OWNER_CONFIG",  # notify_owner.py's config file: a test must not reach the host's real one (#5294)
    "CODEX_AUTH_JSON",  # a cloud VM's seeded Codex login, which allows the codex harness there (#5258)
    # the Omnigent host rows the gatekeeper matches `land.needs` against: a supplied file, else the server (#4040)
    "LOOP_HOSTS_JSON",
    "OMNIGENT_SERVER",
)
SESSION_PREFIXES = ("OMNIGENT_MODEL_", "OMNIGENT_EFFORT_")

# Read by name and left alone: the user's home and tool locations, and tuning knobs a host sets on purpose. A test that
# depends on one sets it itself.
HOST_NEUTRAL = (
    "AGENT_HOST_COMMANDS",
    "OMNIGENT_DATA_DIR",  # the host data dir a script reads for its own state; main already reads it (#2679)
    "CDP_URL",
    "CLAUDE_CDP_PORT",
    "CLAUDE_CLOUD_API_BASE",
    "COVERAGE_FILE",  # the nightly's coverage data file, which tools/shard_plugin.py splits across its shards (#2804)
    "CODEX_CLOUD_HOME",
    "CODEX_CLOUD_USAGE",
    "CODEX_CLOUD_WS",
    "CODEX_HOME",
    "DEMO_HIDE",  # demo-video's recorder reads it: rows to hide in a take, set per take by whoever records
    "GATEKEEPER_REST_ONLY",
    "GATE_DURATIONS",
    "GATE_INCUBATING",
    "GATE_INCUBATING_WAIVES",
    "GATE_JOBS",
    "GATE_SETUP_SECONDS",
    "GATEKEEPER_RUN_PREFIX",
    "GATE_WORKERS",
    "GH_QUOTA_LOG",
    "GIT_CEILING_DIRECTORIES",
    "HINDSIGHT_API_URL",
    "HINDSIGHT_CONFIG",
    "HOME",
    "LOOP_NOTIFY",
    "OMNIGENT_CAPACITY_WAIT_SECONDS",
    "RELEASE_SMOKE_PR",  # the on-demand smoke-run command's `pr` input, set by the caller (#1454)
    "OMNIGENT_CLOUD_MIN_AVAILABLE_MB",
    "OMNIGENT_MAX_LOAD_PER_CORE",
    "OMNIGENT_MAX_SWAP_MB",
    "OMNIGENT_MIN_AVAILABLE_MB",
    "OMNIGENT_MIN_CPU_IDLE",
    "OMNIGENT_PROJECT",
    "OMNIGENT_SHARED_CLOUD_MIN_AVAILABLE_MB",
    "OMNIGENT_SMALL_MODEL",
    "OMNIGENT_STUCK_SECONDS",
    "OMNIGENT_SUPERVISE_REGISTRY",
    "PATH",
    "PYTEST_ADDOPTS",
    "PYTEST_TIMEOUT",
    "RUNNER_SERVER_URL",
    "TEST_MAP",
    "USER",
    "UV_RUN_RECURSION_DEPTH",
    "VIRTUAL_ENV",
    "XDG_CACHE_HOME",
    "XDG_CONFIG_HOME",
    "XDG_STATE_HOME",
    "environmentId",
)


def covered(name: str) -> bool:
    """Whether a variable read by literal name is cleared for tests or listed as host-neutral."""
    return (
        name in RUNNER
        or name in SESSION
        or name in HOST_NEUTRAL
        or name.startswith(SESSION_PREFIXES)
    )
