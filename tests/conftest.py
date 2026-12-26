"""Fixtures shared across the suite: a disposable store, and the tracked ones.

The label store addresses one directory under the repository, deliberately: a
store whose location is a parameter is a store that gets written to twice. Tests
redirect that one function and get a whole empty store, which is also the
cheapest proof that everything really does address the records through it.

The session-scoped fixtures below are the other half of that. Several files ask
the same question of the *tracked* records — resolve the label store, lay out the
tile plan, walk the render cache for what is missing — and each answer costs a
second or more to derive and is the same every time it is asked. They are
fixtures rather than module-level caches so that the sharing is opt-in: a test
that redirects a store to `tmp_path` simply does not ask for them, and cannot be
handed a reading of the tracked corpus by accident.

Nothing here is written to. A test that needs to mutate one of these readings
should take its own copy.

The other thing this file owns is the **slow lane** — the `slow` marker, the
`--slow` flag that runs it, and the line the fast lane prints to say how many
guards it just held back. A guard that goes quiet is a guard nobody notices
going missing, so the count is printed on every run that deselects anything.
"""

from __future__ import annotations

import ast
import functools
import hashlib
import itertools
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from fractal_wallpapers import engine
from fractal_wallpapers.labeling import registry as registry_module
from fractal_wallpapers.labeling import store
from fractal_wallpapers.paths import repo_root

# Under `pytest-xdist` every worker's numpy and torch would start a thread a core, and
# the workers would fight: a 0.1 s fit read 12 s at `-n 4`. One thread each, set before
# anything here imports either; a serial run keeps them all.
if "PYTEST_XDIST_WORKER" in os.environ:
    for _threads in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
        os.environ.setdefault(_threads, "1")

#: Skip a test that drives the engine when no binary is built. Asked through
#: [`engine.is_built`], never the raising `engine.engine_path()`, so a module that
#: imports it is still collected on a checkout without an engine.
needs_engine = pytest.mark.skipif(
    not engine.is_built(),
    reason="the engine is not built: cargo build --release --manifest-path engine/Cargo.toml",
)


def quiet(*_args, **_rest) -> None:
    """A `log` that says nothing, so a suite of thousands of tests stays readable."""


# --------------------------------------------------------------------------- #
# The interpreter.
# --------------------------------------------------------------------------- #
#: The environment variable that waives the check below. For a deliberate reading
#: on a second interpreter — comparing installs, reproducing a CI environment
#: locally — which is a thing somebody may want and never a thing to do by
#: accident.
INTERPRETER_WAIVER = "FRACTAL_WALLPAPERS_ANY_INTERPRETER"

#: Where this checkout's own interpreter lives, if it has one.
CHECKOUT_VENV = repo_root() / ".venv"


def _wrong_interpreter() -> str | None:
    """Why this interpreter is not the one to measure on, or `None`.

    **A lane on the wrong interpreter is a smaller suite, not a failure**, and
    that is the whole reason this exists. `pythonpath = ["src"]` in
    `pyproject.toml` gets pytest importing the package from anything on the path,
    so a bare `python -m pytest` collects and passes — with every module that
    gates on `torch` or `timm` through a module-level `importorskip` silently
    absent. [`SKIPPED_WHOLE`] reports that at the *end*, which is a red line under
    a green run and is read after the number has already been written down.

    So it is refused at the door instead. The condition is narrow on purpose: it
    applies only where the checkout **has** a `.venv` and this is not it. CI's
    `uv sync` makes that `.venv` and `uv run` runs on it, so CI passes the check.
    """
    if os.environ.get(INTERPRETER_WAIVER):
        return None
    if not (CHECKOUT_VENV / "pyvenv.cfg").is_file():
        return None
    try:
        mine = Path(sys.prefix).resolve()
    except OSError:  # pragma: no cover - a prefix that will not resolve
        return None
    if mine == CHECKOUT_VENV.resolve():
        return None
    return (
        f"this is {sys.executable}, not the checkout's own interpreter at "
        f"{CHECKOUT_VENV}. A lane run on another interpreter is a SMALLER SUITE and "
        "not a failure: every module gating on torch or timm is skipped whole at "
        "collection, so the run goes green over a count nothing can reproduce, and "
        "one gallery guard that spawns sys.executable fails for the environment "
        "rather than for the tree. Run "
        f"`{CHECKOUT_VENV / 'Scripts' / 'python.exe'} -m pytest` "
        f"(or `{CHECKOUT_VENV / 'bin' / 'python'}` off Windows). "
        f"Set {INTERPRETER_WAIVER}=1 to measure on this one deliberately."
    )


# --------------------------------------------------------------------------- #
# The slow lane.
# --------------------------------------------------------------------------- #
HELD_BACK = pytest.StashKey[int]()

SLOW = (
    "slow: real work rather than arithmetic about it — a render through the engine, a "
    "training loop, or a sweep of a store (the render cache, the tracked pool, the "
    "distillation corpus). Held back unless --slow is given, which CI gives and an "
    "item gives when its prompt names it."
)


def pytest_addoption(parser) -> None:
    parser.addoption(
        "--slow",
        action="store_true",
        default=False,
        help="run the slow lane as well, which is every test there is. What CI runs.",
    )


def pytest_configure(config) -> None:
    global ABSENT_EXTRAS

    config.addinivalue_line("markers", SLOW)
    wrong = _wrong_interpreter()
    if wrong is not None:
        raise pytest.UsageError(wrong)
    # Resolved once, here, rather than per test: `find_spec` walks the path for
    # every name and this lane asks the question four thousand times.
    ABSENT_EXTRAS = _absent_extras()


def pytest_collection_modifyitems(config, items) -> None:
    """Hold the slow lane back, and remember how much was held.

    Deselected rather than skipped: a skip is a test that ran and decided not to,
    and these did not run at all. The count is printed below, which is the half
    of this that matters — the lane exists to be cheap, not to be quiet.
    """
    if config.getoption("--slow"):
        return
    held = [item for item in items if item.get_closest_marker("slow") is not None]
    if not held:
        return
    items[:] = [item for item in items if item.get_closest_marker("slow") is None]
    config.hook.pytest_deselected(items=held)
    config.stash[HELD_BACK] = len(held)


#: Every module that skipped WHOLE at collection, `{nodeid: the import it wanted}`.
#:
#: A module-level `pytest.importorskip` does not skip its tests — it stops the
#: module being collected at all, so its tests are absent from the collected total
#: rather than counted and skipped, and the whole block leaves a single "skipped"
#: apiece behind it.
#:
#: The `numpy` and `PIL` gates are inert on every install this project uses: `dev`
#: buys both, because the suite does not run without them. What still gates here is
#: `torch` and `timm`, which `dev` will not buy at two gigabytes.
#:
#: **That is how a lane reading gets written down that nothing can reproduce**: an
#: interpreter with no `torch` collects a smaller suite, and nothing on screen says
#: so unless this does. Same argument as the deselect line below — a guard that goes
#: quiet is a guard nobody notices going missing.
SKIPPED_WHOLE: dict[str, str] = {}

#: What `importorskip` says when the module is not there, as pytest spells it.
WANTED = re.compile(r"could not import [\x27\"]([^\x27\"]+)[\x27\"]")


def pytest_collectreport(report) -> None:
    """Remember a module that skipped before it could be collected."""
    if report.outcome != "skipped" or not report.nodeid.endswith(".py"):
        return
    reason = str(report.longrepr[2] if isinstance(report.longrepr, tuple) else report.longrepr)
    found = WANTED.search(reason)
    SKIPPED_WHOLE[report.nodeid] = found.group(1) if found else reason


def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:
    held = config.stash.get(HELD_BACK, 0)
    if held:
        tests = "test" if held == 1 else "tests"
        terminalreporter.write_sep(
            "=",
            f"{held} slow {tests} not run - `python -m pytest --slow` runs everything",
            yellow=True,
            bold=True,
        )
    if SKIPPED_WHOLE:
        modules = "module" if len(SKIPPED_WHOLE) == 1 else "modules"
        missing = ", ".join(sorted(set(SKIPPED_WHOLE.values())))
        terminalreporter.write_sep(
            "=",
            f"{len(SKIPPED_WHOLE)} test {modules} NOT COLLECTED - no {missing}. The count "
            f"above is short and is not comparable to a `.[dev,models]` install",
            red=True,
            bold=True,
        )
    if SKIPPED_IN_CALL:
        tests = "test" if len(SKIPPED_IN_CALL) == 1 else "tests"
        wanted = ", ".join(sorted(set(SKIPPED_IN_CALL.values())))
        terminalreporter.write_sep(
            "=",
            f"{len(SKIPPED_IN_CALL)} {tests} REACHED A MISSING EXTRA mid-call - no "
            f"{wanted}. They skipped rather than failing; the count above is short",
            red=True,
            bold=True,
        )


# --------------------------------------------------------------------------- #
# An extra that arrives in the middle of a test.
# --------------------------------------------------------------------------- #
#: **What this interpreter cannot import of the optional dependencies**, resolved
#: once at `pytest_configure`. Empty on the `.[dev,models]` install this project
#: is developed on, which makes every hook below inert there.
#:
#: The population is [`cli.EXTRA_FOR`]'s keys and not a second list: that table
#: already names every optional dependency and which extra buys it, it is tracked
#: production code, and a dependency added there is one this lane learns about
#: without anybody editing `tests/`.
ABSENT_EXTRAS: frozenset[str] = frozenset()

#: `{nodeid: the module it wanted}` for every test that reached one mid-call.
SKIPPED_IN_CALL: dict[str, str] = {}


def _absent_extras() -> frozenset[str]:
    """Which optional dependencies are missing here, without importing any of them."""
    import importlib.util

    from fractal_wallpapers.cli import EXTRA_FOR

    missing = set()
    for name in EXTRA_FOR:
        try:
            if importlib.util.find_spec(name) is None:
                missing.add(name)
        except (ImportError, ValueError):
            # A parent package that will not even be inspected is as absent as one
            # that is not there, and `find_spec` raises rather than answering.
            missing.add(name)
    return frozenset(missing)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    """A test that reaches a missing extra **skips**, rather than going red.

    **This is the half no guard in `tests/` can cover.** A module-level
    `pytest.importorskip` answers for a module that names the extra itself, and
    [`test_lanes`] holds every test module to having one — but over a dozen modules
    under `src/` carry a lazy `import torch` inside a function body, so an extra
    can arrive four calls deep in production code no test file mentions. Nothing
    written here can see that statically; catching it is the only spelling that
    covers the next one as well as today's.

    **It cannot hide a real failure.** An interpreter that HAS the module never
    raises `ModuleNotFoundError` for it, so on a `.[dev,models]` install every one
    of these tests runs exactly as it did before and this hook changes nothing at
    all. A missing module that is not an optional dependency — a typo, a module
    somebody deleted — is re-raised with its traceback intact.

    ⚠ **A skip here is a guard that did not run.** The count is printed at the end
    of every lane that has any, for the same reason the deselect line is: the
    failure this whole arrangement exists to catch is a guard going quiet.
    """
    try:
        return (yield)
    except ModuleNotFoundError as missing:
        wanted = str(missing.name or "").partition(".")[0]
        if wanted not in ABSENT_EXTRAS:
            raise
        SKIPPED_IN_CALL[item.nodeid] = wanted
        pytest.skip(f"reached the {wanted!r} extra mid-call, and it is not installed here")


# --------------------------------------------------------------------------- #
# The tracked records, held still for the length of a session.
# --------------------------------------------------------------------------- #
#: The suffix every tracked manifest's name ends in. `durability.save` writes one
#: on every save, and *which* one it writes is decided by a `Durable` the caller
#: assembled out of accessors — so a fixture that redirects a durable's live file
#: and its copy but not its manifest writes `tmp_path` counts into the history,
#: and nothing says so.
#:
#: The shape of the miss: a package `__init__` that re-exports `manifest_dir`
#: eagerly makes two bindings of one function, so a redirect can move one and leave
#: a durable's manifest on the real tree, overwritten with counts off a temporary
#: ledger.
#:
#: Discovered through `git ls-files` rather than listed, because a hand list goes
#: stale the first time a durable is added: every git-tracked `*manifest.json`;
#: hashing them twice a session is negligible.
MANIFEST_SUFFIX = "manifest.json"

#: The tracked files a **runtime writer** appends to that are not manifests, named
#: one by one because there is no suffix to sweep for. `ratchet.jsonl` is written
#: by `sweep.prune` at the end of every merge and resolves off `repo_root()`, so
#: it is in exactly the class this guard was built for: a path a fixture that
#: redirects at the tier roots looks complete without having moved.
HELD_STILL = ("data/curation/candidate_ledger/ratchet.jsonl",)

#: The **regenerable** tree's half of the same question, and the reason this guard
#: is not about tracked files any more. Every path above resolves off
#: `repo_root()`; these resolve off a tier, so a fixture *can* move them — and the
#: class of miss is a fixture that moves one tier and not the other. That is what
#: `records.use(tmp_path)` does: the decision rows go to a temporary store and the
#: run's release sheet, written through `run_layout.run_dir()`, does not, so a whole
#: run directory lands on this machine's live tree; a leg that nothing ran is then a
#: leg every inventory and the orphan sweep have to have an answer for.
#:
#: A **name at a fixed depth**, never a walk: this is the tree `CLAUDE.md` says a
#: recursive grep takes tens of minutes over. One `iterdir()` of a fixed path (a
#: single directory listing), twice a session.
LIVE_LEG_DIRS = (("curation", "runs"),)

RECORDS_AT_START = pytest.StashKey[dict]()
LEGS_AT_START = pytest.StashKey[dict]()


@functools.cache
def tracked_sources() -> tuple[str, ...]:
    """Every tracked `.py` file under `src`, repo-relative, for the source sweeps.

    One `git ls-files` a session, shared by the guards that read the package's
    text to find who builds a path through a store's name.
    """
    result = subprocess.run(
        ["git", "ls-files", "-z", "src"],
        cwd=repo_root(),
        check=True,
        capture_output=True,
        text=True,
    )
    return tuple(name for name in result.stdout.split(chr(0)) if name.endswith(".py"))


def addresses_the_records(source: str, segment: str) -> bool:
    """Whether this source builds a path through `segment`, a store directory's own name.

    Read off the syntax tree rather than the text, and read as *path building*
    rather than as the word: prose about a store in a docstring is not a second
    reader of it, and neither is a report key that happens to be spelled the same.
    What a second reader has to write is a join — `something / "<segment>"`, or a
    path with the segment inside it.
    """

    def joined(node) -> bool:
        return isinstance(node, ast.Constant) and node.value == segment

    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Div)
            and (joined(node.left) or joined(node.right))
        ):
            return True
        if isinstance(node, ast.Call):
            for argument in node.args:
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    spelled = argument.value.replace("\\", "/")
                    if f"/{segment}/" in spelled or spelled.endswith(f"/{segment}"):
                        return True
    return False


def tracked_records() -> dict:
    """`{repo-relative name: sha256}` for every tracked record this run must not move.

    Every `*.manifest.json`, discovered rather than listed so that a durable added
    tomorrow is covered without anybody remembering, plus [`HELD_STILL`].

    `git ls-files` and not a walk, for the reason `CLAUDE.md` gives: this checkout
    carries a hundred gigabytes of untracked `artifacts/` and a recursive walk of
    it takes minutes. The index answers in milliseconds.
    """
    listing = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=repo_root(),
        capture_output=True,
        text=True,
        check=False,
    )
    if listing.returncode != 0:
        return {}
    found = {}
    # `chr(0)` rather than an escape: this is the separator `-z` writes, and a
    # literal one in the source is a null byte in a tracked text file.
    for name in listing.stdout.split(chr(0)):
        if not name.endswith(MANIFEST_SUFFIX) and name not in HELD_STILL:
            continue
        path = repo_root() / name
        if path.is_file():
            found[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def live_legs() -> dict:
    """`{tracked name: [entry names]}` for each of [`LIVE_LEG_DIRS`] on the live tree.

    Off `hot_root()` rather than `paths.under`, and asked only in the two session
    hooks — where no test is running, so no `monkeypatch` is standing and the root
    is this machine's own. `under` would resolve the subtree's tier, which is a
    question about where the bulk lives; this one is about where a write lands.
    """
    from fractal_wallpapers import paths

    try:
        root = paths.hot_root()
    except paths.StorageRefusal:
        return {}
    found = {}
    for parts in LIVE_LEG_DIRS:
        where = root.joinpath(*parts)
        if where.is_dir():
            found["/".join((paths.ARTIFACTS_NAME, *parts))] = sorted(
                entry.name for entry in where.iterdir()
            )
    return found


def pytest_sessionstart(session) -> None:
    session.config.stash[RECORDS_AT_START] = tracked_records()
    session.config.stash[LEGS_AT_START] = live_legs()


def pytest_sessionfinish(session, exitstatus) -> None:
    """Fail the session over a live record or a live leg this run wrote, and name it.

    A **backstop**, not a substitute for redirecting properly. It answers one
    question — *did a test write to this machine's real tree* — and it asks it on
    both tiers, because the class of miss is the same on each: a fixture that
    redirects one store's live files and leaves a second path resolving somewhere
    it never looked.

    On the **tracked** tier that path resolves off `repo_root()`, so there is no
    root to redirect it at — `repo_root` is imported by value into dozens of
    modules. A durable's manifest is the shape, and [`HELD_STILL`]'s ratchet log,
    which `prune` writes, is the same class.

    On the **regenerable** tier the path does follow a root; what goes wrong is
    that a fixture moves the other one. `records.use(tmp_path)` sends the decision
    rows to a temporary store and leaves the run's release sheet going through
    `run_layout.run_dir()` to the live artifacts tree, which leaves a whole leg
    nothing ever ran. [`LIVE_LEG_DIRS`] is that half.

    **One mechanism and two snapshots**, deliberately: a second hook reporting the
    same class of fault through a second writer is the thing that goes quiet when
    somebody moves one of them.

    It names what moved and how to put it back, because a manifest written out of
    a `tmp_path` store is a wrong count in the history that the next
    `durability.check` believes, a ratchet row written out of one is a census of
    three synthetic rows in a guard's high-water mark, and a leg written out of
    one is work the sweeps then have to have an answer for.

    A hook rather than a session-scoped fixture, so that it brackets collection
    too; and reported straight to the terminal reporter rather than through
    `pytest_terminal_summary`, so it does not depend on which of the two pytest
    runs first.
    """
    before = session.config.stash.get(RECORDS_AT_START, None)
    if not before:
        return
    after = tracked_records()
    moved = sorted(name for name in set(before) | set(after) if before.get(name) != after.get(name))
    grew = _legs_that_appeared(session.config.stash.get(LEGS_AT_START, None) or {})
    if not moved and not grew:
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_sep("=", "THIS RUN WROTE TO THE LIVE TREE", red=True, bold=True)
        for name in moved:
            reporter.write_line(f"  {name}")
        for name in grew:
            reporter.write_line(f"  {name}  (a leg that did not exist when the run started)")
        reporter.write_line("")
        if moved:
            reporter.write_line(
                "A test wrote a tracked record instead of a redirected one, so the history now "
                "records a count that came out of a temporary store. Put them back with "
                f"`git checkout -- {' '.join(moved)}`, then find the fixture: it is redirecting "
                "a store's live files without redirecting the one path that resolves off "
                "`repo_root()` rather than off a tier — a durable's manifest, or the ratchet log."
            )
        if grew:
            reporter.write_line(
                "A test wrote a run directory onto the regenerable tree. Delete it, then find "
                "the fixture: it redirected the tracked tier — `records.use(tmp_path)` — and "
                "left something writing through `run_layout.run_dir()` to the artifacts tier. "
                "Redirect both, at the roots, the way `tests/test_release_bar.py` does."
            )
    session.exitstatus = pytest.ExitCode.TESTS_FAILED


def _legs_that_appeared(before: dict) -> list[str]:
    """`<tracked name>/<entry>` for every leg the live tree gained during this run."""
    after = live_legs()
    return sorted(
        f"{where}/{name}"
        for where, names in after.items()
        for name in set(names) - set(before.get(where, ()))
    )


# --------------------------------------------------------------------------- #
# Temporary directories, numbered by a counter rather than by a listing.
# --------------------------------------------------------------------------- #
#: The serial every temporary name in this file is numbered off.
#:
#: `tmp_path_factory.mktemp` is `numbered=True`, and pytest numbers a new
#: directory by **iterating the whole basetemp** for the highest suffix already
#: there. One call per test is therefore quadratic in the test count: basetemp
#: grows an entry per test and every later call reads all of them. It is the one
#: cost in this suite that scales with the number of tests rather than with a
#: store, which is why every whole-lane reading was blind to it
#: — it grew with the lane instead of stepping when something landed.
#:
#: Measured on this machine over a synthetic 3,500-test run, every test also
#: taking `tmp_path`, fresh basetemp each time: **43.27 s** with `mktemp` per
#: test, **15.12 s** with the sidecar's path taken off a session directory, and
#: **5.38 s** with that plus the `tmp_path` override below. The scaling is the
#: proof it is the scan: 2,000 trivial tests cost 5.4 s of it and 4,000 cost
#: 19.7 s — twice the tests, 3.6x the price.
#:
#: No coverage is traded for any of this. The directories are the same
#: directories; they are counted rather than searched for.
_TMP_SERIAL = itertools.count()


@pytest.fixture
def tmp_path(request, tmp_path_factory):
    """`tmp_path`, with pytest's directory listing replaced by [`_TMP_SERIAL`].

    An override of pytest's own fixture, which is supported and is the only
    place this is fixable once — the alternative is rewriting the sixteen
    hundred sites that ask for it. The directory is still named after the test
    that asked, so a temporary kept after a failure is still readable; what goes
    is the `iterdir()` of a basetemp that ends a run holding thousands of
    entries.
    """
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", request.node.name)[:30]
    directory = tmp_path_factory.getbasetemp() / f"{stem}_{next(_TMP_SERIAL)}"
    directory.mkdir()
    return directory


@pytest.fixture(scope="session")
def _absent_sidecar_root(tmp_path_factory):
    """One directory to hang every test's absent sidecar off. See [`_TMP_SERIAL`]."""
    return tmp_path_factory.mktemp("no_signature_sidecar")


@pytest.fixture(autouse=True)
def no_signature_sidecar(monkeypatch, _absent_sidecar_root):
    """No test reads the **real** bound-signature sidecar. Every test, always.

    [`curation.signatures`]' store is ~247 MB and [`solve.solve`] consults it on
    every pass, so a unit test seating three synthetic candidates would otherwise
    read a quarter of a gibibyte off disk to answer for keys it has never heard of.
    Measured when this was missing: `test_view.py` plus `test_solve.py` went from
    5.9 s to 35.8 s, which is a store being priced by the lane rather than code.

    Autouse and in `conftest` rather than per file, because the hazard is not a
    property of the tests that happen to call the gallery leg today. Pointing it at
    a path that does not exist is the whole fixture: an absent sidecar reads empty
    by design, which is the ordinary state of a fresh checkout.

    `test_signatures.py` overrides this with its own tmp store — a file's fixture
    runs after this one, so its `monkeypatch.setattr` is the one that stands.

    **A serial name in one session directory, not a directory apiece.** What this
    owes each test is a private path that does not exist, and a directory is not
    part of that — `mktemp` would only spell *unique*, at the price
    [`_TMP_SERIAL`] measures. The parent here exists, so a `signatures.write`
    through the patch still lands somewhere private and still succeeds. Nothing in
    the suite does: the three files that
    write a sidecar — `test_signatures`, [`test_ledger_tracking`] and
    [`test_candidate_ledger`] — each replace this patch with their own store
    first. The uniqueness stays anyway, because it costs a counter.
    """
    from fractal_wallpapers.curation import signatures

    nowhere = _absent_sidecar_root / f"{next(_TMP_SERIAL)}_{signatures.SIDECAR_NAME}"
    monkeypatch.setattr(signatures, "sidecar_path", lambda: nowhere)


@pytest.fixture(scope="session")
def tracked_ratchet_log():
    """Where the **real** ratchet log is, resolved before anything redirects it.

    Session-scoped and depended on by the autouse redirect below, which is what
    guarantees the order: pytest builds this before the first function-scoped
    fixture body runs, so it reads `log_path` while it is still the shipped one.
    The two guards that mean to read the tracked log take this and pass it in,
    rather than un-patching — an explicit path is one binding, and un-patching is
    two.
    """
    from fractal_wallpapers.curation.candidate_ledger import ratchet

    return ratchet.log_path()


@pytest.fixture(scope="session")
def _absent_ratchet_root(tmp_path_factory):
    """One directory to hang every test's redirected ratchet log off."""
    return tmp_path_factory.mktemp("no_tracked_ratchet")


@pytest.fixture(autouse=True)
def no_tracked_ratchet(monkeypatch, tracked_ratchet_log, _absent_ratchet_root):
    """No test appends to the **tracked** ratchet log. Every test, always.

    [`candidate_ledger.ratchet`]'s log resolves off `repo_root()` and not off a
    tier, so it is in the class of path a fixture that redirects the store at the
    tier roots does not move — the same class as `manifest_dir`, and the same
    class as the defect that put a temporary ledger's counts into two tracked
    manifests. Any test that prunes writes a mark and a deletion, and a store of
    three synthetic rows would otherwise append *its* census to the history.

    Autouse rather than per file for the reason the sidecar above is: the hazard
    belongs to `prune`, not to the tests that happen to call it today, and a
    redirect written per call site is complete only against the call graph on the
    day somebody wrote it. Pointing it at a path that does not exist is the whole
    fixture — an absent log reads as no mark, which is a state [`ratchet.reading`]
    is defined on.

    The failure it leaves behind if a guard forgets to opt out is **loud**: the
    census asserts every counter is marked, and an empty log marks none of them.
    `pytest_sessionfinish` is the backstop under that, and it is a backstop and
    not the mechanism.
    """
    from fractal_wallpapers.curation.candidate_ledger import ratchet

    nowhere = _absent_ratchet_root / f"{next(_TMP_SERIAL)}_{ratchet.LOG_NAME}"
    assert nowhere != tracked_ratchet_log
    monkeypatch.setattr(ratchet, "log_path", lambda: nowhere)


@pytest.fixture
def store_dir(tmp_path, monkeypatch):
    """An empty label store, and everything in the package pointed at it."""
    directory = tmp_path / "labels"
    monkeypatch.setattr(store, "label_dir", lambda: directory)
    return directory


@pytest.fixture
def registered(store_dir):
    """Register a batch and hand back the registry, for tests that need a writer."""

    def register(batch: str, **flags) -> dict:
        store.register(
            registry_module.Registration(
                batch=batch,
                method=flags.pop("method", "a draw, for a test"),
                **flags,
            )
        )
        return store.registry()

    return register


@pytest.fixture
def drop(tmp_path, monkeypatch):
    """An empty export drop, addressed the way the rig addresses it."""
    directory = tmp_path / "labels"
    monkeypatch.setattr(store, "export_dir", lambda: directory)
    return directory


# --------------------------------------------------------------------------- #
# Whole-file setup, opted into by name: a file that wants one for every test says
# `pytestmark = pytest.mark.usefixtures("<fixture>")`.
# --------------------------------------------------------------------------- #
@pytest.fixture
def no_neutral_store(monkeypatch):
    """An empty neutral embedding store, for files that solve over synthetic pools.

    No place in a synthetic pool is in the real store, so the pre-selection would
    sweep twenty-nine thousand rows to learn that it can see none of them — half a
    second a test, over dozens of tests. An empty store is the same answer for none
    of the cost, and it exercises the branch that has to hold anyway: **a location
    with no descriptor is admitted, never dropped.** The pre-selection's own tests
    hand in a store of their own, which wins because it is patched later.
    """
    from fractal_wallpapers.curation import embeddings

    monkeypatch.setattr(embeddings, "read", lambda *_args, **_rest: [])


@pytest.fixture
def artifacts_on_disk(tmp_path, monkeypatch):
    """The artifacts tier redirected at its roots, to a directory a test can plant in.

    [`solve.pool`] asks whether a row's picture is **on disk**, not whether the row
    names one, so a fixture that only names a path is a fixture the pool refuses —
    and one that planted without this would plant into the checkout's own
    `artifacts/`, where the picture outlives the run.
    """
    from fractal_wallpapers import paths

    root = tmp_path / "artifacts"
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv(paths.HOT_ROOT_VARIABLE, str(root))
    monkeypatch.setenv(paths.ARCHIVE_ROOT_VARIABLE, "")
    return root


@pytest.fixture
def working_precision():
    """The solvers' working precision, put back after the test: mpmath's is global."""
    import mpmath

    from fractal_wallpapers.discovery import nucleus

    previous = mpmath.mp.dps
    nucleus.set_precision()
    yield
    mpmath.mp.dps = previous


# --------------------------------------------------------------------------- #
# The tracked records, read once.
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="session")
def shipped_cyclic_maps():
    """The maps production does not fold, read **once** for the session.

    The answer is a parse of every tracked colormap document (under a second;
    `models.palette_sets.cyclic` carries the measurement), and it is reached by
    anything that builds a recipe, because the fold is the map's own kind.
    `palette_sets.cyclic` memoizes it per process, so this fixture is not what
    keeps the parse to one: it is the suite's one named reading of it, taken through
    `colorize.cyclic` as production takes it, which a test asks for by name.

    A test that wants it in a module's own namespace patches `colorize.cyclic` to
    hand back a copy of this. That is not a stub: it is the tracked answer, read at
    the same accessor, once.
    """
    from fractal_wallpapers.curation import colorize

    return colorize.cyclic()


@pytest.fixture(scope="session")
def shipped_labels():
    """The tracked label store, resolved once."""
    return store.resolved()


@pytest.fixture(scope="session")
def shipped_scored(shipped_labels):
    """Every scored row of the tracked store, in the order the store hands them."""
    return shipped_labels.scored()


@pytest.fixture(scope="session")
def shipped_tile_plan(shipped_scored):
    """The training population laid out over the tracked store, at the shipped seed.

    Laying it out walks every row and re-derives every id, which is a second's
    work repeated by every test that wants to look at the population.
    """
    from fractal_wallpapers.models import tiles as tile_module

    return tile_module.plan(shipped_scored, seed=0)


@pytest.fixture(scope="session")
def shipped_render_cache():
    """The finished-render cache as it stands on this machine.

    Laying out a head's plan digests every row of its store, and `missing` is
    that plan filtered by what is on disk — so asking both questions of both
    heads, as tests in two files do, lays the same plan out four times.

    `missing` is still the real one. It is called with the cached plan bound
    under it for the length of the call, rather than reimplemented here: a
    fixture that filtered the plan itself would be a second answer to *is the
    cache complete*, which is the question that function exists to own.
    """
    from unittest import mock

    from fractal_wallpapers.models import renders

    plan = functools.cache(renders.plan)

    @functools.cache
    def missing(head: str) -> list[dict]:
        with mock.patch.object(renders, "plan", plan):
            return renders.missing(head)

    return SimpleNamespace(plan=plan, missing=missing)


#: The environment variable naming the extraction source's checkout (the
#: build-era sibling project the colormap library and the judged renders came
#: from). Read rather than written into a test as an absolute path, which only one
#: machine ever had; unset, the checks that compare against the source skip.
EXTRACTION_SOURCE_ENV = "FRACTAL_MAKER_SOURCE"


@pytest.fixture(scope="session")
def extraction_source_checkout() -> Path:
    """The extraction source's checkout, or a skip when it is not on this machine."""
    raw = os.environ.get(EXTRACTION_SOURCE_ENV, "").strip()
    if not raw:
        pytest.skip(f"{EXTRACTION_SOURCE_ENV} is unset: no extraction source to compare against")
    source = Path(raw)
    if not source.is_dir():
        pytest.skip(f"{EXTRACTION_SOURCE_ENV} names {source}, which is not a directory here")
    return source


@pytest.fixture(scope="session")
def shipped_label_pool():
    """`render_folds.pool()` and the deal over it, derived **once** for the session.

    The same argument as [`shipped_render_cache`] one module up. Laying this out
    sweeps every scored row of both finished stores, digests a recipe per row and
    asks the render cache for its picture, about four seconds a time; without the
    fixture every module fixture and every seed of a multi-seed guard pays it again,
    and `assignment` pays it once more inside, because it calls `pool` itself.

    **The pictures are handed out fresh on every call, and that is the whole
    reason this is a factory rather than a value.** `render_deploy.sides_for`
    assigns `picture.side` **in place**, so one shared list would carry whichever
    file ran last into whichever ran next — a cross-file coupling that reads as a
    split rule breaking. A `dataclasses.replace` per row restores exactly the
    independence a second `pool()` call used to buy, at about ten milliseconds
    against four seconds.

    The rows and the record are shared as they are: nothing here writes to them,
    and `groups.assign` only reads. A test that needs to move one takes a copy,
    which is this file's standing rule.
    """
    import dataclasses
    from unittest import mock

    from fractal_wallpapers.models import render_folds

    derived: list = []

    def pool():
        if not derived:
            derived.append(render_folds.pool())
        rows, pictures, record = derived[0]
        return rows, [dataclasses.replace(picture) for picture in pictures], record

    @functools.cache
    def assignment(*args, **flags):
        """The real `assignment`, with the shared pool bound under it.

        Patched rather than reimplemented, for [`shipped_render_cache`]'s reason:
        a fixture that dealt the folds itself would be a second opinion about the
        deal, which is the question that function exists to own.
        """
        with mock.patch.object(render_folds, "pool", pool):
            return render_folds.assignment(*args, **flags)

    return SimpleNamespace(pool=pool, assignment=assignment)


@pytest.fixture(scope="module")
def dealt(shipped_render_cache, shipped_label_pool):
    """The finished-render population and its deal, derived once for a file's guards.

    The population through [`shipped_label_pool`] — the session's one reading — and
    the deal **derived** rather than read off disk. A written assignment is dealt
    over the corpus of the day it was written, and these guards assert over row
    indices into it, so a store that has grown since reds every one of them for a
    reason that is not in the code. `assignment` is the same call a run makes.
    """
    from fractal_wallpapers.models import render_train

    short = {kind: len(shipped_render_cache.missing(kind)) for kind in render_train.KINDS}
    if any(short.values()):
        pytest.skip(f"the render cache is short {short} — `renders plan` then `renders build`")
    return shipped_label_pool.pool(), shipped_label_pool.assignment()


@pytest.fixture(scope="session")
def distillation_rows():
    """The tracked palette-distillation corpus, or a skip where it is not built."""
    from fractal_wallpapers.models import palette_corpus

    if not palette_corpus.row_dir().is_dir():
        pytest.skip("the distillation corpus has not been built")
    return palette_corpus.read()


@pytest.fixture(scope="session")
def _pool_scores_once() -> dict:
    """The fine-tier head's read of the seating pool, read **once** for the session.

    A fraction of a second to parse, paid once a pass in production. But
    `distinct.preselect` resolves the column itself — the fold picks its survivor on
    `p_fine`, on passes where nothing upstream has read it — so without this every
    synthetic `headroom.census` and `solve.solve` in this suite would pay the read
    again.
    """
    from fractal_wallpapers.models import gallery_grade_train

    return gallery_grade_train.read_pool_scores()


@pytest.fixture(autouse=True)
def the_pool_scores_are_read_once(monkeypatch, _pool_scores_once):
    """`read_pool_scores()` hands back that one reading rather than re-parsing it.

    **The real store's contents and not a stub**, so a guard sees what the machine
    holds exactly as it did before — this is the `tracked_ledger` arrangement at a
    smaller scale, and for the same reason. A call that names a `path` is left
    alone and reads that file, because a test writing its own column is asking
    about that file and not about this machine's.

    A module or a test that patches the same name later wins, which is what
    `test_solve.py`'s own column and `test_distinct.py`'s fine-key guards rely on:
    an autouse fixture in `conftest` is built before either.
    """
    from fractal_wallpapers.models import gallery_grade_train

    real = gallery_grade_train.read_pool_scores

    def read(path=None):
        return _pool_scores_once if path is None else real(path)

    monkeypatch.setattr(gallery_grade_train, "read_pool_scores", read)


@pytest.fixture(scope="session")
def _absent_supply_root(tmp_path_factory):
    """One directory to hang every test's absent supply sidecar off."""
    return tmp_path_factory.mktemp("no_supply_sidecar")


@pytest.fixture(scope="session")
def _live_supply_sidecar():
    """Where **this machine's** supply sidecar is, resolved before a test moves a root.

    The one thing the fixture below has to be able to recognise. Taken once, at
    session scope, because after the first test redirects `FRACTAL_WALLPAPERS_HOT_ROOT`
    the question cannot be asked again.
    """
    from fractal_wallpapers.curation import intake

    return intake.scores_path()


@pytest.fixture(autouse=True)
def no_live_supply_sidecar(monkeypatch, _absent_supply_root, _live_supply_sidecar):
    """No test resolves a seating order over **this machine's** supply sidecar.

    `artifacts/curation/supply_scores.jsonl` is the location head's read of the
    standing supply. It is untracked, it is the output of a harvest, and it exists
    on exactly one machine — so a test whose result depends on it is not testing
    the tree. It passes here and fails everywhere else, which is the failure this
    is written to make impossible rather than to catch later.

    A test that lets [`solve.solve`] resolve its own order reaches
    [`solve.ranking_for`] → [`curation.rank_key`] → [`intake.read_scores`], and
    without this it is green on the one machine holding the sidecar and red on a
    CI runner. `ranking_for`'s own docstring says what to do instead: *a caller
    with an order already in hand passes it straight to `solve(order=...)` and
    never reaches here*.

    Same shape and same argument as [`no_signature_sidecar`]: autouse, in
    `conftest`, pointed at a path that is not there. What is different is the
    **failure mode** — an absent signature sidecar reads empty by design, and an
    absent supply sidecar *refuses*, because [`intake.read_scores`] would rather
    say "nothing has read the supply yet" than seat on nothing. That refusal is
    the point: it arrives at the test that asked, naming the door, instead of
    arriving on a runner nobody can read the logs of.

    **It redirects one path and not the accessor.** A test that has moved
    `FRACTAL_WALLPAPERS_HOT_ROOT` to its own `tmp_path` is asking about the store
    it just wrote, and still gets it: only the answer that *is* this machine's live
    sidecar is swapped for one that is not there. Replacing the accessor outright
    would be wrong in the direction *Redirecting a store: at the roots, never per
    accessor* in `tests/README.md` warns of, because it takes
    `test_curation_intake.py`'s own three-row store away from it too, and a fixture
    that breaks the tests about a store is not a fixture about this machine's copy
    of it.
    """
    from fractal_wallpapers.curation import intake

    resolve = intake.scores_path

    def scores_path():
        where = resolve()
        return (
            _absent_supply_root / "supply_scores.jsonl" if where == _live_supply_sidecar else where
        )

    monkeypatch.setattr(intake, "scores_path", scores_path)


@pytest.fixture(scope="session")
def tracked_ledger():
    """The candidate ledger and its score sidecar, read **once** for the session.

    The dearest reading in this repository by a wide margin: roughly 40 s on this
    machine (the rows, the sidecar, and laying the pool out over them), which every
    module fixture deriving the pool and every guard censusing the rows would
    otherwise pay again.

    Why the whole file rather than the six fields the censuses read: a projection
    is a second opinion about which fields a row has, and a guard handed a
    thinned row would go on passing after the field it stopped being given
    started mattering. The cost is that the session holds about 6 GB while it
    runs. That is a reading of *this machine's* tree and nowhere else's — the
    ledger lives under `artifacts/`, so every machine without it, CI included,
    skips these guards rather than paying anything.

    The hot root is unset while the pool is laid out, deliberately. `solve.pool`
    asks whether each row's picture is still on disk, and a module that has
    redirected the root at its own `tmp_path` would otherwise have this read the
    empty tree and report every picture missing. Higher-scoped fixtures are built
    before lower-scoped ones, so this is belt and braces — but the belt is what
    makes the reading independent of which file happened to ask for it first.
    """
    from fractal_wallpapers import paths
    from fractal_wallpapers.curation import candidate_ledger, headroom

    if not candidate_ledger.rows_path().is_file():
        pytest.skip("the candidate ledger has not been backfilled on this machine")

    with pytest.MonkeyPatch.context() as patched:
        patched.delenv(paths.HOT_ROOT_VARIABLE, raising=False)
        patched.delenv(paths.ARCHIVE_ROOT_VARIABLE, raising=False)
        rows = candidate_ledger.read()
        scores = candidate_ledger.read_scores()
        pool, costs, refused = headroom.population(rows=rows, scores=scores, log=quiet)
    return SimpleNamespace(rows=rows, scores=scores, pool=pool, costs=costs, refused=refused)
