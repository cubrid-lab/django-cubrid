"""Run focused groups of Django's own test suite against CUBRID.

Usage: python tests/upstream/run_upstream.py [module ...]

With no modules, runs those listed in tests/upstream/modules.txt. The Django test
suite comes from a sparse checkout of django/django at the tag of the installed Django
version, kept in DJANGO_TESTS_DIR (default: .django-tests/<version> in the repository).

Needs an empty, disposable CUBRID server with three databases: CUBRID_DATABASE
(NAME of both aliases), and CUBRID_TEST_DATABASE and CUBRID_OTHER_TEST_DATABASE, the
pre-created TEST.NAME databases of Django's "default" and "other" aliases. The run
uses this interpreter, so it tests whichever django_pycubrid that interpreter imports.
"""

import os
import pathlib
import subprocess
import sys

import django

HERE = pathlib.Path(__file__).resolve().parent
REPOSITORY = HERE.parent.parent
REQUIRED = (
    "CUBRID_DATABASE",
    "CUBRID_TEST_DATABASE",
    "CUBRID_OTHER_TEST_DATABASE",
    "CUBRID_PASSWORD",
)


def django_tests(version: str) -> pathlib.Path:
    default = REPOSITORY / ".django-tests" / version
    checkout = pathlib.Path(os.environ.get("DJANGO_TESTS_DIR", default))
    if not (checkout / "tests" / "runtests.py").exists():
        checkout.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "git",
                "-c",
                "advice.detachedHead=false",
                "clone",
                "--quiet",
                "--depth=1",
                "--filter=blob:none",
                "--sparse",
                f"--branch={version}",
                "https://github.com/django/django.git",
                str(checkout),
            ],
            check=True,
        )
        subprocess.run(["git", "-C", str(checkout), "sparse-checkout", "set", "tests"], check=True)
    return checkout / "tests"


def main() -> int:
    missing = [name for name in REQUIRED if name not in os.environ]
    if missing:
        print(f"ERROR: set {', '.join(missing)} (see the module docstring)", file=sys.stderr)
        return 2
    modules = sys.argv[1:] or [
        line.strip()
        for line in (HERE / "modules.txt").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    tests = django_tests(django.get_version())
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(filter(None, [str(HERE), os.environ.get("PYTHONPATH")])),
    }
    command = [
        sys.executable,
        "runtests.py",
        "--settings=cubrid_settings",
        "--parallel=1",
        "--noinput",
        *modules,
    ]
    print("Running", " ".join(modules), "from Django", django.get_version(), flush=True)
    return subprocess.run(command, cwd=tests, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
