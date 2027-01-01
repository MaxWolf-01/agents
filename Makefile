PLUGIN := mx/.claude-plugin/plugin.json
AGY_PLUGIN := mx/.antigravity-plugin/plugin.json
BUN := $(CURDIR)/node_modules/.bin/bun
MARKETPLACE := .claude-plugin/marketplace.json
HOOKS := mx/hooks/hooks.json
EXTENSION := hypervisor/extension
AGY_HOOKS := mx/hooks.json
# Each release puts its section on top, as tools/changelog_section.py writes it. A session moved to a newer mx reads the sections it
# skipped (mx/hooks/plugin_updates.py).
CHANGELOG := mx/CHANGELOG.md
# The scripts of the hub tab and of diffview's page, translated for a machine without bun (mx/hub/translation.py): a release commit alone writes them.
PAGE_SCRIPTS := mx/hub/page/released.js mx/diffview/page/released.js

# What a run starts by name is this tree's own command, never the installed plugin's.
export PATH := $(CURDIR)/mx/bin:$(PATH)

.PHONY: install browsers packages check test test-affected test-full-path coverage version release-patch release-minor release-major release-commit release-check

# Fetches the browsers the checks drive, and puts .githooks/pre-commit, which hints where a commit breaks one sentence per line, among this clone's hooks; another pre-commit there stays and is named.
install: browsers
	@hooks=$$(git rev-parse --path-format=absolute --git-path hooks) && mkdir -p "$$hooks" && \
	if [ ! -e "$$hooks/pre-commit" ] || cmp -s .githooks/pre-commit "$$hooks/pre-commit"; then \
	  install -m 755 .githooks/pre-commit "$$hooks/pre-commit"; \
	else echo "install: $$hooks/pre-commit is another hook, left as it is; add .githooks/pre-commit's middle line to it" >&2; fi

# These targets ask no package index: `packages` has fetched what uv's cache lacked, and without UV_OFFLINE uv asks
# again once an answer is ten minutes old. npm asks only for what its cache lacks.
# private keeps UV_OFFLINE from the prerequisites, `packages` among them. Where the caller set it, as for a make that a
# test runs, `packages` has nothing it may fetch.
OFFLINE = check test test-affected coverage test-full-path
$(OFFLINE): private export UV_OFFLINE = 1
# uv keeps its cache and its Pythons under HOME, where a check that moves HOME would find neither.
UV_CACHE := $(shell uv cache dir)
UV_PYTHONS := $(shell uv python dir)
$(OFFLINE): private export UV_CACHE_DIR = $(UV_CACHE)
$(OFFLINE): private export UV_PYTHON_INSTALL_DIR = $(UV_PYTHONS)
export npm_config_prefer_offline = true

packages:
	@[ -n "$$UV_OFFLINE" ] || tools/cache_packages.py "$(UV_RUN) true" "$(UV_COVERAGE) true" "$(RUFF) --version"

# The browsers of the checks that drive nix's, fetched before the clock of a check runs. A host with no nix, or no line to fetch
# them over, goes without: those checks skip there, or fail and say so.
browsers:
	@[ -n "$$UV_OFFLINE" ] || ! command -v nix >/dev/null || tools/nix_browsers.py || echo "make browsers: not fetched" >&2

check: packages node_modules $(EXTENSION)/node_modules
	@jq -e . $(PLUGIN) >/dev/null
	@[ "$$(jq -r .version $(AGY_PLUGIN))" = "$$(jq -r .version $(PLUGIN))" ] || \
	  { echo "$(AGY_PLUGIN): its version is not $(PLUGIN)'s, which the release that wrote both left equal"; exit 1; }
	@jq -e . $(MARKETPLACE) >/dev/null
	@jq -e . $(HOOKS) >/dev/null
	@jq -r '.hooks[][].hooks[].command' $(HOOKS) | tr -d '"' | sed 's|$${CLAUDE_PLUGIN_ROOT}|mx|g' | grep -oE '(^| )mx/[^ ]+' | tr -d ' ' | sort -u | \
	  while read -r c; do [ -x "$$c" ] || { echo "$(HOOKS): $$c is not an executable file"; exit 1; }; done
	@# Loaded outside pytest, whose pythonpath (pytest.ini) finds a module that the hook's own sys.path does not.
	@jq -r '.hooks[][].hooks[].command' $(HOOKS) | tr -d '"' | sed 's|$${CLAUDE_PLUGIN_ROOT}|mx|g' | grep -oE '(^| )mx/[^ ]+' | tr -d ' ' | sort -u | grep '\.py$$' | \
	  while read -r c; do PYTHONDONTWRITEBYTECODE=1 $(UV_RUN) python -c 'import runpy, sys; runpy.run_path(sys.argv[1], run_name="loaded")' "$$c" </dev/null || \
	    { echo "$(HOOKS): $$c does not load on its own"; exit 1; }; done
	@jq -e . $(AGY_HOOKS) >/dev/null
	@jq -r '.. | .command? // empty' $(AGY_HOOKS) | while read -r line; do \
	  scripts=$$(echo "$$line" | grep -oE '(^| )\./[^ ]+') || { echo "$(AGY_HOOKS): no ./script in: $$line"; exit 1; }; \
	  for c in $$scripts; do [ -x "mx/$$c" ] || { echo "$(AGY_HOOKS): mx/$${c#./} is not an executable file"; exit 1; }; done; done
	@{ find $(wildcard mx/bin mx/services bin) -maxdepth 1 ! -type d -executable; echo mx/adapters/install; } | \
	  xargs -P "$$(nproc)" -I '{}' sh -c '"$$1" --help >/dev/null || { echo "$$1 --help failed"; exit 1; }' sh '{}'
	@$(RUFF) check --quiet --select F811 mx/
	@[ ! -f $(CHANGELOG) ] || [ "$$(sed -n 's/^## //p' $(CHANGELOG) | head -1)" = "$$(jq -r .version $(PLUGIN))" ] || \
	  { echo "$(CHANGELOG): its top section is not $(PLUGIN)'s version, which the release that wrote both left equal"; exit 1; }
	@PYTHONDONTWRITEBYTECODE=1 uv run --quiet --script docs/figures/render.py --check
	@BASE=$(BASE) tools/process_starts.py check
	@BASE=$(BASE) tools/script_tests.py check
	@BASE=$(BASE) tools/may_miss.py check
	@uv run --quiet tools/show_conventions.py
	@tools/model_guide.py --check
	@mx/bin/trials check
	@$(BUN) tools/typecheck_scripts
	@$(BUN) tools/typecheck_scripts mx/adapters/pi
	@$(BUN) tools/typecheck_scripts mx/hub/page
	@$(BUN) tools/typecheck_scripts mx/hub/page/shell
	@$(BUN) tools/typecheck_scripts mx/diffview/page
	@$(BUN) tools/typecheck_scripts mx/diffview/page/shell
	@PYTHONDONTWRITEBYTECODE=1 $(CURDIR)/mx/bin/room run --needs $(ROOM_NEEDS) --as '$(ROOM_AS)' -- $(PYTEST) -q --tb=short mx/adapters/test_adapters.py mx/test_launches.py mx/test_skill_files.py mx/test_skill_workflow.py mx/test_module_names.py mx/test_hub_modules.py mx/test_house_tokens.py mx/test_house_schemes.py mx/test_house_keys.py mx/test_outside_styles.py tools/test_show_conventions.py tools/test_changelog_section.py tools/test_release.py tools/test_prompt_files.py tools/test_model_guide.py tools/test_real_gemini.py tools/test_run_stage.py tools/test_forked.py tools/test_nightly_check.py tools/test_browsing.py tools/test_coverage_target.py tools/test_contained_run.py tools/test_cache_packages.py tools/test_leak_check.py tools/test_process_starts.py tools/test_script_tests.py tools/test_may_miss.py tools/test_affected_tests.py tools/test_sembr.py tools/test_thread_reader_check.py docs/figures/test_rendered_from.py docs/figures/test_board_fixture.py docs/test_how_a_ui_behaves.py
	@echo "manifests parse and carry one version, hooks point at executables, every command and the install answer --help, every claude and agy launch written out under mx names what it inherits, Claude Code and agy load the core, every file agy loads fits under its cut and together in its budget, every sentence of the base harnesses' prompts stands in one file, the model guide's table is written from what pick-model decides by and says what it answers, every trial's file says what it asks, by what it is decided and when, and can show what it expects, every skill holds no ! line or allowed-tools and loads whole in Antigravity, base-harness/AGENTS.md and the worker prompt carry one line on WORKFLOW.md and one artefact table, every WORKFLOW.md sits beside its skill and every section named in one exists, no two scripts under mx share a name and no check imports another, the hub's modules import only from those above them and assign no name again, no file outside a base harness's adapter imports it or names what it holds, no file under mx defines one name twice, only the schemes of show's house style declare the house colours, each gives every colour and is readable, no page holds a colour of its own, no page asks another host for a font or a stylesheet, a page that wears the house style's keys.js listens for no key itself, every README image was rendered from its sources as they are now, docs/how-a-ui-behaves.html quotes each rule of How a UI behaves as the house style words it, every show directory belongs to live work, no render is tracked beside its source, tools/sembr.py hints at each line a commit adds that breaks one sentence per line and writes no file, a test run the Makefile starts ends every process it started and writes no file past FILE_LIMIT, a test that leaves a process running fails naming it, a .test file gets the verdict its exit and its output give it, a test starts a process only where it is marked starts_process, which no fast test gains, the set of .test files only shrinks, the sum of what files may miss in make coverage only falls, the CLI library, every bun script under tools/, pi's extension and the modules of the hub tab and of diffview's page type-check, stages sharing a log each keep their output whole, a script run on a fork ends and speaks as one started by its path, a night whose slow check failed leaves one open ticket with its whole output and a good one nothing, a test run asks the network for no package uv has cached, the thread reader's check tells the known from what was raised for nothing"

# One test process per fast CPU thread; JOBS=1 runs them one after another. On a CPU with efficiency
# cores, processes beyond the performance threads use more CPU and finish no sooner. Only such a CPU
# has cpu_core; on any other, each thread gets one.
# Read once, here: a $(shell) read inside a recipe runs in that recipe's shell, which for a test run asks for room.
# MOST_JOBS, where it is set, is the most a run starts by itself.
ifeq ($(origin JOBS),undefined)
JOBS := $(shell { taskset -c "$$(cat /sys/devices/cpu_core/cpus 2>/dev/null)" nproc 2>/dev/null || nproc; } | awk -v most="$(MOST_JOBS)" '{ print most && most + 0 < $$1 ? most : $$1 }')
endif
# How many of those a full-path run starts where JOBS is not set: as many as there are CPUs idle over two seconds, and four at
# least. The recipe's own shell counts them, so after the run was given room. Its checks drive real browsers and terminals,
# which are waited for by the clock in the end, and several runs side by side on one machine, each with a process per thread,
# leave none of them the time.
IDLE_JOBS = $$({ cat /proc/stat; sleep 2; cat /proc/stat; } | awk -v most=$(JOBS) '/^cpu[0-9]/ { cpus++ } \
  /^cpu / { idle = $$5 + $$6 - idle; all = $$2 + $$3 + $$4 + $$5 + $$6 + $$7 + $$8 + $$9 - all } \
  END { cpus /= 2; n = int(cpus * idle / all); if (n < 4) n = 4; print (n > most ? most : n) }')
# What `make test-affected` measures the change from: the merge-base of this tree with BASE.
BASE ?= master
# Every test run runs contained: in a PID namespace of its own (bubblewrap), so whatever it started ends
# with it, however it ends and whatever session it moved to, and with no file it writes growing past
# FILE_LIMIT bytes.
# It has no user bus: a tmux asks systemd over it to move its pane, by pid, into a scope, and systemd takes the
# namespace's pid for the host's process of that number, which then dies with the test run's scope. The
# runtime directory is empty there too: a process without the bus's address in its environment looks for the socket in it.
# pytest's full-path checks are offered KEYRING_BUS, for one that drives a program signed in through the keyring.
# `systemctl --user` refuses a caller in another PID namespace than the user manager's, so the checks
# marked user_systemd, full-path checks all, run outside it, in a stage of their own, under FILE_LIMIT and OWN_ENVIRONMENTS all the same.
FILE_LIMIT ?= 2147483648
# A shell starts a command behind `&` deaf to SIGINT and SIGQUIT, and so what that starts: a check that interrupts what it
# started would then wait for it for ever.
LIMITED = env --default-signal=INT,QUIT prlimit --fsize=$(FILE_LIMIT)
RUNTIME_DIR := $(wildcard /run/user/$(shell id -u))
NO_USER_BUS = $(if $(RUNTIME_DIR),--perms 0700 --tmpfs $(RUNTIME_DIR)) --setenv DBUS_SESSION_BUS_ADDRESS unix:path=/dev/null
# A contained run is handed no variable naming a path in RUNTIME_DIR, empty there, nor one pointing at the caller's tmux server,
# nor the slice the caller's jobs run in: with no user bus every `job` under one fails.
# PATH stays whatever it names: a run without it finds no command.
IN_RUNTIME_DIR := $(if $(RUNTIME_DIR),$(foreach v,$(filter-out PATH,$(.VARIABLES)),$(if $(findstring environment,$(origin $v)),$(if $(findstring $(RUNTIME_DIR)/,$(value $v)),$v))))
NO_CALLER_PATHS = $(addprefix --unsetenv ,TMUX TMUX_PANE TMUX_TMPDIR JOB_TMUX_SOCKET JOB_SLICE $(IN_RUNTIME_DIR))
# The agent that signs commits is in the runtime directory, so git signs none here. Nor does a commit start
# git's background maintenance, which no repo a check makes lives long enough to need.
GIT_SETTINGS = --setenv GIT_CONFIG_COUNT 2 --setenv GIT_CONFIG_KEY_0 commit.gpgsign --setenv GIT_CONFIG_VALUE_0 false \
  --setenv GIT_CONFIG_KEY_1 maintenance.auto --setenv GIT_CONFIG_VALUE_1 false
OWN_ENVIRONMENTS = $(CURDIR)/tools/own_environments
CONTAINED = $(LIMITED) $(OWN_ENVIRONMENTS) bwrap --unshare-pid --die-with-parent --dev-bind / / --proc /proc $(NO_CALLER_PATHS) $(NO_USER_BUS) $(GIT_SETTINGS)
# The fast suite finds stand-ins that fail for the programs that are signed in on one machine and missing on the next, so what
# it covers is the same on both.
test coverage: CONTAINED += --setenv PATH "$(CURDIR)/tests/kept-out:$$PATH"
# nice: a run fills every thread it is given, and whatever else the machine is doing should go first.
UV_RUN = nice -n 10 uv run --quiet --with pytest --with pytest-xdist --with hypothesis --with tyro --with pyyaml --with 'markdown-it-py[linkify]' --with numpy --with networkx
UV_PYTEST = $(UV_RUN) pytest -p no:cacheprovider
UV_COVERAGE = $(UV_RUN) --with pytest-cov
RUFF = uvx --quiet ruff@0.17.0
# A check still running after CHECK_LIMIT seconds fails, by name and with where it stood, and the others run on: the process
# it held ends, and xdist puts another in its place. A .test file is ended before that, and what it said is kept (tests/conftest.py).
export CHECK_LIMIT ?= 1200
UV_LIMITED = $(UV_PYTEST) -o faulthandler_timeout=$(CHECK_LIMIT) -o faulthandler_exit_on_timeout=true
# worksteal: neighbouring checks take alike long, and the default scheduler hands a file's slow ones to one process.
DIST = worksteal
PYTEST = $(CONTAINED) $(UV_LIMITED) -n $(or $(FREE_JOBS),$(JOBS)) --dist $(DIST)
# A test run fills the machine for minutes, so it asks for room first (mx/bin/room), and what runs contained in one asks for none.
# Private, as what these depend on is light.
# Never read from the environment, where a make that a recipe starts finds what the outer target needs.
export ROOM_NEEDS = $(if $(filter test-full-path,$@),8G,4G)
export ROOM_AS = make $@
export ROOM_OF = $(NAMED)
test coverage test-full-path: private SHELL = $(CURDIR)/tools/heavy/sh
CONTAINED += --setenv ROOM_DIR /dev/null
# The test files a run is held to, where the command line names some: test runs their fast checks, test-full-path their
# full-path ones. Never read from the environment, so an exported TESTS cannot narrow a release.
TESTS = tests/ mx/ $(EXTENSION_FULL_PATH) $(BUN_FULL_PATH)
NAMED = $(if $(filter command line,$(origin TESTS)),$(strip $(TESTS)))

# The hypervisor extension's full-path checks, which drive real tmux and a real pi TUI.
EXTENSION_FULL_PATH := $(wildcard $(EXTENSION)/tests/full-path/*.full.ts)
# What bun runs: the CLI library's (a real zsh asked for completions, a second repo that installs this one, the library in
# Blood compared with it), two machines' jobs, and those of pi's extension, a real pi in tmux.
BUN_FULL_PATH := $(wildcard mx/cli/*.full.ts mx/job/*.full.ts mx/adapters/pi/*.full.ts)

# A test run writes each stage's whole output to TEST_LOG and prints a few lines of its own, one
# `ERROR <test> - <reason>` line per failure among them (tools/run_stage). Every stage runs, so one run names
# every failure, and the run fails if any stage did. Each *_ERRORS script makes those
# lines from its tool's output: pytest's -rfEs summary, which -vv keeps whole; tsc's error lines;
# tools/node_test_reporter.mjs's own; and bun's `(fail)` lines, each with the `error:` line printed before it.
TEST_LOG := .test.log
STAGE := $(CURDIR)/tools/run_stage
PYTEST_ERRORS := 's/^(FAILED|ERROR) /ERROR /p'
TSC_ERRORS := 's/^(.*): error (TS[0-9]+: .*)/ERROR \1 - \2/p'
NODE_ERRORS := '/^ERROR /p'
BUN_ERRORS := '/^\# Unhandled error/,/^error: /{s/^error: (.*)/ERROR unhandled error between tests - \1/p;d};/^error: /h;/^\(fail\) /{G;s/^\(fail\) (.*) \[[0-9.]+m?s\]\n(error: )?/ERROR \1 - /;s/ - $$/ - failed without a message/;p;s/.*//;h}'
PYTEST_REPORT := -vv -rfEs --tb=short
PYTEST_STAGE = $(STAGE) $(PYTEST_PASSING) pytest $(TEST_LOG) $(PYTEST_ERRORS) $(WITH_KEYRING_BUS) $(PYTEST) $(PYTEST_REPORT)
# pytest exits 5 when it ran nothing, as here on a tree whose files hold no such check.
USER_SYSTEMD_STAGE = $(STAGE) --passing 5 pytest-user-systemd $(TEST_LOG) $(PYTEST_ERRORS) $(LIMITED) $(OWN_ENVIRONMENTS) $(UV_LIMITED) -n 1 $(PYTEST_REPORT) -m user_systemd
NODE_STAGE = $(STAGE) node $(TEST_LOG) $(NODE_ERRORS) $(CONTAINED) node --test --test-timeout=$(CHECK_LIMIT)000 --test-force-exit --import=$(CURDIR)/$(EXTENSION)/tests/scratch-home.ts --test-reporter=$(CURDIR)/tools/node_test_reporter.mjs
# BUN_TIMEOUT, in ms, ends a wait that never ends. A busy host can take longer than bun's own 5 s, and only the flag reaches every
# file: bunfig.toml takes no timeout, and a preload's setDefaultTimeout holds for the first file alone (bun 1.4.5).
BUN_TIMEOUT ?= 120000
BUN_STAGE = $(STAGE) bun $(TEST_LOG) $(BUN_ERRORS) $(CONTAINED) $(BUN) test --timeout $(BUN_TIMEOUT)

# What the fast suite runs, by the runner of each: the whole of it, or what TESTS names.
FAST_PYTEST = $(if $(NAMED),$(filter-out %.ts,$(NAMED)),mx/ tests/)
FAST_NODE = $(if $(NAMED),$(filter $(EXTENSION)/%.test.ts,$(NAMED)),"$(EXTENSION)/tests/**/*.test.ts")
FAST_BUN = $(if $(NAMED),$(patsubst %,./%,$(filter-out $(EXTENSION)/%,$(filter %.test.ts,$(NAMED)))),./mx/cli ./mx/job ./mx/adapters/pi ./mx/hub/page ./mx/diffview/page ./tools)

# The fast suite, its stages side by side; the type check belongs to the whole suite alone. A shell starts a background
# command deaf to Ctrl-C, hence the trap.
# A run that was killed leaves its stages' own logs, which go once they are an hour old: a run under way may hold a newer one.
# pytest exits 5 when it ran nothing: every check in the files named was a full-path one.
test: PYTEST_PASSING = $(if $(NAMED),--passing 5)
# pi's extension is checked against the pi the hypervisor's extension has.
test: packages $(if $(FAST_NODE)$(FAST_BUN),$(EXTENSION)/node_modules) $(if $(FAST_BUN),node_modules)
	@find $(dir $(TEST_LOG)) -maxdepth 1 -name '$(notdir $(TEST_LOG)).*' -mmin +60 -delete; : >$(TEST_LOG); s=0; beside=; trap 'kill $$beside 2>/dev/null; exit 130' INT TERM; \
	$(if $(NAMED),,$(STAGE) typecheck $(TEST_LOG) $(TSC_ERRORS) $(EXTENSION)/node_modules/.bin/tsc -p $(EXTENSION) --pretty false & beside="$$beside $$!";) \
	$(if $(FAST_NODE),$(NODE_STAGE) $(FAST_NODE) & beside="$$beside $$!";) \
	$(if $(FAST_BUN),$(BUN_STAGE) $(FAST_BUN) & beside="$$beside $$!";) \
	$(if $(FAST_PYTEST),$(PYTEST_STAGE) -m 'not full_path' $(FAST_PYTEST) || s=1;) \
	for stage in $$beside; do wait $$stage || s=1; done; exit $$s

# The fast tests in the files this tree's changes since BASE reach (tools/affected_tests.py says how).
# The recipe then prints the test-full-path command that runs those files' full-path checks.
test-affected: packages
	@s=0; tests=$$(BASE=$(BASE) uv run --quiet tools/affected_tests.py) || exit 1; \
	if [ -z "$$tests" ]; then echo "no test reaches what changed since $(BASE); make test runs every one"; exit 0; fi; \
	echo "+ $$(echo $$tests | wc -w) test files reached from $(BASE)"; \
	$(MAKE) -s test TESTS="$$(echo $$tests)" || s=1; \
	py=$$(echo "$$tests" | grep -E '\.(py|test)$$'); full=; \
	[ -z "$$py" ] || full=$$($(UV_PYTEST) -q --co -m full_path $$py 2>/dev/null | sed -n 's/::.*//p' | sort -u); \
	! echo "$$tests" | grep -q '^$(EXTENSION)/.*\.ts$$' || full="$$full $(EXTENSION_FULL_PATH)"; \
	! echo "$$tests" | grep -qE '^(mx|tools)/.*\.ts$$' || full="$$full $(BUN_FULL_PATH)"; \
	[ -z "$$(echo $$full)" ] || echo "+ full-path checks reached: make test-full-path TESTS=\"$$(echo $$full)\""; \
	exit $$s

# The fast suite's line and branch coverage of mx's Python, against .coveragerc. The scripts the tests start run in
# environments `uv run --script` builds, which hold no coverage, so PYTHONPATH carries tools/coverage/sitecustomize.py
# and a directory holding coverage alone into them. It fails where a file misses more than tools/may_miss.toml lets it.
# The seed gives every property the same examples each run: drawn anew, they reach a line in one run and miss it in the next.
# TESTS on the command line names the test files to run instead, and the report is then held to nothing, since a part of
# the suite runs a part of the code.
coverage: packages
	@only=$$(mktemp -d) && trap 'rm -r "$$only"' EXIT && \
	ln -s "$$($(UV_COVERAGE) python -c 'import coverage, os; print(os.path.dirname(coverage.__file__))')" "$$only/coverage" && \
	COVERAGE_FILE=$$only/data PYTHONPATH=$(CURDIR)/tools/coverage:$$only$${PYTHONPATH:+:$$PYTHONPATH} $(CONTAINED) $(UV_COVERAGE) pytest -p no:cacheprovider -n $(JOBS) --dist worksteal \
	  -q -m 'not full_path' --hypothesis-seed=0 --cov --cov-report=term --cov-report=json:$$only/coverage.json $(or $(NAMED),mx/ tests/ && tools/may_miss.py measured $$only/coverage.json)

# Of the .ts files in TESTS, node runs the extension's and bun the ones under mx/; the rest go to pytest.
# A named file's full-path checks may all be marked user_systemd, which leaves the first stage none.
test-full-path: PYTEST_PASSING = $(if $(NAMED),--passing 5)
test-full-path: WITH_KEYRING_BUS = $(CURDIR)/tools/with_keyring_bus
# Each process holds one check beyond the one it runs, in the order collected, which puts the longest, those under
# tests/, first: a check of a minute handed out last would run alone.
test-full-path: DIST = load --maxschedchunk 1
# The checks' scratch files, off a disk where one write can wait seconds behind other runs' (/home on xmg19: 4.3 s for 2 kB),
# longer than some of what they drive waits for its own files, such as a prompt for its session's record.
test-full-path: export TMPDIR = /tmp
test-full-path: FREE_JOBS = $(if $(filter file,$(origin JOBS)),$(IDLE_JOBS))
test-full-path: packages browsers $(EXTENSION)/node_modules node_modules
	@: >$(TEST_LOG); py=$$(printf '%s\n' $(TESTS) | grep -v '\.ts$$'); ts=$$(printf '%s\n' $(TESTS) | grep '^$(EXTENSION)/.*\.ts$$'); \
	bun=$$(printf '%s\n' $(TESTS) | grep '^mx/.*\.ts$$'); \
	s=0; beside=; trap 'kill $$beside 2>/dev/null; exit 130' INT TERM; \
	[ -z "$$py" ] || { $(USER_SYSTEMD_STAGE) $$py & beside="$$beside $$!"; }; \
	[ -z "$$ts" ] || { $(NODE_STAGE) $$ts & beside="$$beside $$!"; }; \
	[ -z "$$bun" ] || { $(BUN_STAGE) $$(printf './%s ' $$bun) & beside="$$beside $$!"; }; \
	[ -z "$$py" ] || $(PYTEST_STAGE) -m 'full_path and not user_systemd' $$py || s=1; \
	for stage in $$beside; do wait $$stage || s=1; done; exit $$s

$(EXTENSION)/node_modules: $(EXTENSION)/package-lock.json
	cd $(EXTENSION) && npm ci --no-audit --no-fund
	@touch $@

node_modules: package-lock.json
	npm ci --no-audit --no-fund
	@touch $@

version:
	@jq -r .version $(PLUGIN)

release-patch: PART = patch
release-minor: PART = minor
release-major: PART = major

# What a release has to pass, run on the release commit itself, in a clone run-checks makes of it. That tree holds
# nothing git ignores, so each release installs the extension's node_modules afresh, from the network. Never read from
# the environment, so an exported RELEASE_CHECK cannot narrow a release.
RELEASE_CHECK = MOST_JOBS=9 tools/release_check
# The memory the whole of it asks its machine for. One that leaks far past it is ended alone (`room`), and not with the machine's other work.
# At 12 processes it held 13.2G, so at RELEASE_CHECK's number about 10G: `room` asks for a tenth more than a run of that name
# held before. A machine of 22G beside open sessions has no more than that free.
RELEASE_NEEDS = mem=11G

release-check:
	@$(RELEASE_CHECK)

# The release commit lands through mq on the branch this checkout has out, and is tagged where it landed.
release-patch release-minor release-major:
	@set -e; landed=$$(mx/bin/mq commit --into "$$(git branch --show-current)" \
	  --build 'make release-commit PART=$(PART)' $(addprefix --needs ,$(RELEASE_NEEDS)) --check '$(RELEASE_CHECK)'); \
	V=$$(git show "$$landed:$(PLUGIN)" | jq -r .version); \
	git tag -a "mx-v$$V" -m "mx v$$V" "$$landed"; \
	echo "mx v$$V"

# The release's commit on HEAD of the tree it runs in, which is mq's scratch worktree.
release-commit:
	@set -e; V=$$(jq -r .version $(PLUGIN)); \
	NEW=$$(echo $$V | awk -F. -v part=$(PART) '{ \
	  if (part == "major") { printf "%d.0.0", $$1+1 } \
	  else if (part == "minor") { printf "%d.%d.0", $$1, $$2+1 } \
	  else { printf "%d.%d.%d", $$1, $$2, $$3+1 } }'); \
	last=$$(git log --first-parent --grep='^mx v[0-9]' --format=%H -1); \
	section=$$(uv run --quiet tools/changelog_section.py $$last $$NEW); \
	tmp=$$(mktemp); for m in $(PLUGIN) $(AGY_PLUGIN); do jq --arg v "$$NEW" '.version = $$v' $$m >$$tmp && mv $$tmp $$m; done; \
	{ printf '%s\n\n' "$$section"; [ ! -f $(CHANGELOG) ] || cat $(CHANGELOG); } >$$tmp; mv $$tmp $(CHANGELOG); \
	PYTHONPATH=mx PYTHONDONTWRITEBYTECODE=1 uv run --quiet --no-project python -c 'from hub import translation; [translation.release(page) for page in translation.PAGES]'; \
	git add $(CHANGELOG) $(PAGE_SCRIPTS); \
	git commit -q -m "mx v$$NEW" -- $(PLUGIN) $(AGY_PLUGIN) $(CHANGELOG) $(PAGE_SCRIPTS)
