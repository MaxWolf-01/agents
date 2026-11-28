PLUGIN := mx/.claude-plugin/plugin.json
MARKETPLACE := .claude-plugin/marketplace.json
HOOKS := mx/hooks/hooks.json
# Each release puts its section on top, as tools/changelog_section.py writes it. A session moved to a newer mx reads the sections it
# skipped (mx/hooks/plugin_updates.py).
CHANGELOG := mx/CHANGELOG.md

.PHONY: check test test-affected test-full-path coverage version release-patch release-minor release-major

check:
	@jq -e . $(PLUGIN) >/dev/null
	@jq -e . $(MARKETPLACE) >/dev/null
	@jq -e . $(HOOKS) >/dev/null
	@jq -r '.hooks[][].hooks[].command' $(HOOKS) | tr -d '"' | sed 's|$${CLAUDE_PLUGIN_ROOT}|mx|' | cut -d' ' -f1 | \
	  while read -r c; do [ -x "$$c" ] || { echo "$(HOOKS): $$c is not an executable file"; exit 1; }; done
	@for f in mx/bin/*; do $$f --help >/dev/null || { echo "$$f --help failed"; exit 1; }; done
	@uvx --quiet ruff@0.17.0 check --quiet --select F811 mx/
	@[ ! -f $(CHANGELOG) ] || [ "$$(sed -n 's/^## //p' $(CHANGELOG) | head -1)" = "$$(jq -r .version $(PLUGIN))" ] || \
	  { echo "$(CHANGELOG): its top section is not $(PLUGIN)'s version, which the release that wrote both left equal"; exit 1; }
	@PYTHONDONTWRITEBYTECODE=1 uv run --quiet --with pytest --with pyyaml pytest -q -p no:cacheprovider --tb=short mx/test_launches.py mx/test_skill_injections.py mx/test_skill_workflow.py mx/test_module_names.py tools/test_show_conventions.py tools/test_changelog_section.py
	@PYTHONDONTWRITEBYTECODE=1 uv run --quiet --script docs/figures/render.py --check
	@uv run --quiet tools/show_conventions.py
	@echo "manifests parse, hooks point at executables, bin/ answers --help, every claude launch names what it inherits, every skill approves its own ! lines, CLAUDE.md and the worker prompt carry one line on WORKFLOW.md and one artefact table, every WORKFLOW.md sits beside its skill and every section named in one exists, no model-invoked one but dispatch carries allowed-tools, no two scripts under mx share a name and no check imports another, no file under mx defines one name twice, every README image was rendered from its sources as they are now, every show directory belongs to live work, no render is tracked beside its source"

# One test process per fast CPU thread; JOBS=1 runs them one after another. On a CPU with efficiency
# cores, processes beyond the performance threads use more CPU and finish no sooner. Only such a CPU
# has cpu_core; on any other, auto gives one per thread.
JOBS ?= $(shell taskset -c "$$(cat /sys/devices/cpu_core/cpus 2>/dev/null)" nproc 2>/dev/null || echo auto)
# What `make test-affected` measures the change from: the merge-base of this tree with BASE.
BASE ?= master
# nice: a run fills every thread it is given, and whatever else the machine is doing should go first.
UV_RUN = PYTHONDONTWRITEBYTECODE=1 nice -n 10 uv run --quiet --with pytest --with pytest-xdist --with hypothesis --with tyro --with pyyaml --with markdown --with 'markdown-it-py[linkify]'
UV_PYTEST = $(UV_RUN) pytest -p no:cacheprovider
PYTEST = $(UV_PYTEST) -n $(JOBS)
# The full-path checks test-full-path runs: every one, or those in the test files TESTS names on
# the command line. Never read from the environment, so an exported TESTS cannot narrow a release.
TESTS = mx/ $(EXTENSION_FULL_PATH)

EXTENSION := hypervisor/extension
# The hypervisor extension's full-path checks, which drive real tmux and a real pi TUI.
EXTENSION_FULL_PATH := $(wildcard $(EXTENSION)/tests/full-path/*.full.ts)

# The whole fast suite.
test: $(EXTENSION)/node_modules
	$(PYTEST) -m 'not full_path' mx/
	cd $(EXTENSION) && npm run -s typecheck
	node --test "$(EXTENSION)/tests/**/*.test.ts"

# The test files this tree's changes since BASE reach (tools/affected_tests.py says how), less
# their full-path checks. The recipe then prints the test-full-path command that runs those.
# pytest exits 5 when it ran nothing: every test it collected was a full-path check.
test-affected:
	@tests=$$(BASE=$(BASE) uv run --quiet tools/affected_tests.py) || exit 1; \
	if [ -z "$$tests" ]; then echo "no test reaches what changed since $(BASE); make test runs every one"; exit 0; fi; \
	echo "+ $$(echo $$tests | wc -w) test files reached from $(BASE)"; \
	py=$$(echo "$$tests" | grep '\.py$$'); ts=$$(echo "$$tests" | grep '\.ts$$'); full=; \
	if [ -n "$$py" ]; then \
	  $(PYTEST) -m 'not full_path' $$py || [ $$? -eq 5 ] || exit 1; \
	  full=$$($(UV_PYTEST) -q --co -m full_path $$py 2>/dev/null | sed -n 's/::.*//p' | sort -u); fi; \
	if [ -n "$$ts" ]; then \
	  $(MAKE) -s $(EXTENSION)/node_modules && node --test $$ts || exit 1; \
	  full="$$full $(EXTENSION_FULL_PATH)"; fi; \
	[ -z "$$(echo $$full)" ] || echo "+ full-path checks reached: make test-full-path TESTS=\"$$(echo $$full)\""

# The fast suite's line coverage of mx's Python, against .coveragerc. The scripts the tests start run in environments
# `uv run --script` builds, which hold no coverage, so PYTHONPATH carries tools/coverage/sitecustomize.py and a directory
# holding coverage alone into them.
coverage:
	@rm -f .coverage .coverage.*; only=$$(mktemp -d) && trap 'rm -r "$$only"' EXIT && \
	ln -s "$$($(UV_RUN) --with pytest-cov python -c 'import coverage, os; print(os.path.dirname(coverage.__file__))')" "$$only/coverage" && \
	COVERAGE_FILE=$(CURDIR)/.coverage PYTHONPATH=$(CURDIR)/tools/coverage:$$only $(UV_RUN) --with pytest-cov pytest -p no:cacheprovider -n $(JOBS) \
	  -q -m 'not full_path' --cov --cov-report=term mx/

# A .ts file in TESTS is one of the extension's full-path checks, which node runs; the rest go to pytest.
test-full-path: $(EXTENSION)/node_modules
	@py=$$(printf '%s\n' $(TESTS) | grep -v '\.ts$$'); ts=$$(printf '%s\n' $(TESTS) | grep '\.ts$$'); \
	{ [ -z "$$py" ] || $(PYTEST) -m full_path $$py; } && { [ -z "$$ts" ] || node --test $$ts; }

$(EXTENSION)/node_modules: $(EXTENSION)/package-lock.json
	cd $(EXTENSION) && npm ci --no-audit --no-fund
	@touch $@

version:
	@jq -r .version $(PLUGIN)

release-patch: PART = patch
release-minor: PART = minor
release-major: PART = major

release-patch release-minor release-major: check test test-full-path
	@set -e; V=$$(jq -r .version $(PLUGIN)); \
	NEW=$$(echo $$V | awk -F. -v part=$(PART) '{ \
	  if (part == "major") { printf "%d.0.0", $$1+1 } \
	  else if (part == "minor") { printf "%d.%d.0", $$1, $$2+1 } \
	  else { printf "%d.%d.%d", $$1, $$2, $$3+1 } }'); \
	last=$$(git log --first-parent --grep='^mx v[0-9]' --format=%H -1); \
	section=$$(uv run --quiet tools/changelog_section.py $$last $$NEW); \
	tmp=$$(mktemp); jq --arg v "$$NEW" '.version = $$v' $(PLUGIN) >$$tmp && mv $$tmp $(PLUGIN); \
	{ printf '%s\n\n' "$$section"; [ ! -f $(CHANGELOG) ] || cat $(CHANGELOG); } >$$tmp; mv $$tmp $(CHANGELOG); \
	git add $(CHANGELOG); \
	git commit -q -m "mx v$$NEW" -- $(PLUGIN) $(CHANGELOG); \
	git tag -a "mx-v$$NEW" -m "mx v$$NEW"; \
	echo "$$V -> $$NEW"
