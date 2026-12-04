"""Hermetic command-isolation adapter (`chroot` + `PR_SET_NO_NEW_PRIVS` + `uid 65534`).

Separates untrusted LLM tool execution from host filesystem state and benchmark
evaluation metadata while keeping `swegemma.sandbox.subprocess.SubprocessManager`
path translation, inode identity, and file-editing tools intact.

Security & Hermeticity Invariants:
1. Exported runtime cache includes only verified system ELF binaries, shared
   libraries (`ldd` closure), Python stdlib (excluding `sitecustomize.py` /
   `usercustomize.py`), and pinned repository test dependencies.
2. Child command launcher enforces `prctl(PR_SET_NO_NEW_PRIVS, 1)`, `chroot(jail)`,
   `setgroups([])`, `setgid(65534)`, `setuid(65534)`, and `closerange(3, 65536)`
   before `execvpe`.
3. Neither `/proc`, `/root`, nor host dataset directories exist inside `jail`.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.metadata
import inspect
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import sysconfig
import tempfile
import textwrap
import time
from pathlib import Path, PurePosixPath
from packaging.requirements import Requirement

import swegemma.sandbox.subprocess as manager_module
from swegemma.sandbox.subprocess import SubprocessManager as OfficialManager

LAUNCHER_SOURCE = r"""import ctypes, os, sys
jail, cwd, *command = sys.argv[1:]
assert command and os.geteuid() == 0
lib = ctypes.CDLL(None, use_errno=True)
assert lib.prctl(38, 1, 0, 0, 0) == 0, "Cannot enforce PR_SET_NO_NEW_PRIVS"
os.chroot(jail)
os.chdir(cwd)
os.setgroups([])
os.setgid(65534)
os.setuid(65534)
assert os.geteuid() == 65534 and os.getegid() == 65534
os.closerange(3, 65536)
os.execvpe(command[0], command, os.environ)
"""

ALLOWED_RUNTIME_ROOTS = {"usr", "lib", "lib64", "bin", "sbin", "opt"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_runtime_origin(source: str | Path) -> str:
    value = posixpath.normpath(str(source))
    parts = PurePosixPath(value).parts
    assert (
        value.startswith("/")
        and len(parts) > 1
        and parts[1] in ALLOWED_RUNTIME_ROOTS
    ), f"Disallowed runtime-library origin: {value}"
    return value


def build_runtime_cache(cache: Path) -> dict[str, object]:
    assert os.geteuid() == 0 and not cache.exists()
    cache.mkdir()
    begun = time.monotonic()
    files: dict[str, dict[str, object]] = {}
    binaries: list[Path] = []
    total_bytes = 0

    def copy_file(source: Path) -> None:
        nonlocal total_bytes
        source = Path(normalize_runtime_origin(source))
        assert source.is_absolute() and ".." not in source.parts
        if not source.is_file():
            return
        resolved = source.resolve()
        assert (
            resolved.parts[1] in ALLOWED_RUNTIME_ROOTS
        ), f"Runtime symlink escaped allowed origins: {resolved}"
        rel = source.as_posix().lstrip("/")
        if rel in files:
            return
        size = source.stat().st_size
        total_bytes += size
        assert (
            total_bytes <= 1_200_000_000
            and len(files) < 30_000
            and time.monotonic() - begun < 240
        ), "Bounded CPU runtime export budget exceeded"
        destination = cache / rel
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        mode = stat.S_IMODE(source.stat().st_mode) & 0o555
        destination.chmod(mode or 0o444)
        files[rel] = {
            "path": rel,
            "bytes": size,
            "sha256": _sha256(destination),
            "origin": str(source),
            "mode": mode or 0o444,
        }
        with source.open("rb") as handle:
            if handle.read(4) == b"\x7fELF":
                binaries.append(source)

    stdlib = Path(sysconfig.get_path("stdlib"))
    excluded_stdlib_dirs = {
        "site-packages",
        "dist-packages",
        "__pycache__",
        "test",
        "tests",
        "idlelib",
        "tkinter",
        "turtledemo",
    }
    for directory, dirs, names in os.walk(stdlib, followlinks=False):
        dirs[:] = [d for d in dirs if d not in excluded_stdlib_dirs]
        for name in names:
            if not name.endswith((".pyc", ".pyo")) and name not in {
                "sitecustomize.py",
                "usercustomize.py",
            }:
                copy_file(Path(directory) / name)

    roots = [
        "pip",
        "setuptools",
        "wheel",
        "pytest",
        "inline-snapshot",
        "dirty-equals",
        "rich",
        "Pygments",
        "fastapi",
        "httpx",
        "numpy",
    ]
    optional = ["hatchling", "hatch-vcs", "editables", "setuptools-scm", "poetry-core"]
    distributions: dict[str, str] = {}
    missing_optional: list[str] = []
    pending = list(roots)

    for name in optional:
        try:
            importlib.metadata.distribution(name)
            pending.append(name)
        except importlib.metadata.PackageNotFoundError:
            missing_optional.append(name)

    while pending:
        name = pending.pop()
        canonical = re.sub(r"[-_.]+", "-", name).lower()
        if canonical in distributions:
            continue
        dist = importlib.metadata.distribution(name)
        distributions[canonical] = dist.version
        assert len(distributions) <= 100, "Unexpected dependency closure size"
        for item in dist.files or []:
            if "__pycache__" not in item.parts and not str(item).endswith((".pyc", ".pyo")):
                copy_file(Path(os.path.abspath(dist.locate_file(item))))
        for requirement in dist.requires or []:
            req = Requirement(requirement)
            if req.marker is None or req.marker.evaluate({"extra": ""}):
                pending.append(req.name)

    required_bins = [
        "sh", "tar", "gzip", "ln", "chmod", "basename", "dirname", "readlink",
        "bash", "git", "python3", "cat", "ls", "grep", "find", "cp", "mv", "rm",
        "sed", "head", "tail", "mkdir", "touch", "timeout", "env", "wc", "sort",
        "uniq", "cut", "tr", "xargs", "tee", "diff", "true", "false",
    ]
    for binary_name in required_bins:
        located = shutil.which(binary_name)
        assert located, f"Required runtime binary absent: {binary_name}"
        copy_file(Path(located))
        copy_file(Path(located).resolve())

    for core_path in [sys.executable, Path(sys.executable).resolve(), "/bin/bash", "/bin/sh", "/usr/bin/env"]:
        copy_file(Path(core_path))

    index = 0
    while index < len(binaries):
        binary = binaries[index]
        index += 1
        ldd_out = subprocess.run(["ldd", str(binary)], capture_output=True, text=True, timeout=8)
        for line in ldd_out.stdout.splitlines():
            for token in line.split():
                if token.startswith("/") and Path(token).is_file():
                    copy_file(Path(token))

    manifest: dict[str, object] = {
        "protocol": "chroot_runtime_cache_v1",
        "python": sys.version,
        "stdlib": str(stdlib),
        "distributions": distributions,
        "missing_optional": missing_optional,
        "omitted_ambient_stdlib_hooks": ["sitecustomize.py", "usercustomize.py"],
        "files": list(files.values()),
        "bytes": total_bytes,
        "seconds": time.monotonic() - begun,
    }
    (cache / "runtime_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def validate_runtime_cache(cache: Path) -> dict[str, object]:
    manifest = json.loads((cache / "runtime_manifest.json").read_text(encoding="utf-8"))
    assert manifest["protocol"] == "chroot_runtime_cache_v1"
    for row in manifest["files"]:
        path = cache / row["path"]
        assert not Path(row["path"]).is_absolute() and ".." not in Path(row["path"]).parts
        assert (
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_size == row["bytes"]
            and _sha256(path) == row["sha256"]
        )
    return manifest


def isolated_execute(*, isolation_root: str | Path, **kwargs):
    root = Path(isolation_root)
    record = ChrootManager.JAILS[str(root)]
    record["manager"]._claim_mutable_files(record["sid"])
    original = list(kwargs["command"])
    kwargs["command"] = [
        sys.executable,
        "-I",
        "-S",
        str(record["launcher"]),
        str(record["jail"]),
        str(kwargs["cwd"]),
        *original,
    ]
    return manager_module.execute_subprocess_command(**kwargs)


_tree = ast.parse(textwrap.dedent(inspect.getsource(OfficialManager.exec)))
_calls = [
    node
    for node in ast.walk(_tree)
    if isinstance(node, ast.Call)
    and isinstance(node.func, ast.Name)
    and node.func.id == "execute_subprocess_command"
]
assert len(_calls) == 1
_calls[0].func.id = "isolated_execute"
_calls[0].keywords.append(
    ast.keyword(
        arg="isolation_root",
        value=ast.Subscript(
            value=ast.Name(id="paths", ctx=ast.Load()),
            slice=ast.Constant("root"),
            ctx=ast.Load(),
        ),
    )
)
_scope = {**vars(manager_module), "isolated_execute": isolated_execute}
exec(compile(ast.fix_missing_locations(_tree), "<official_exec_with_chroot_child>", "exec"), _scope)


class ChrootManager(OfficialManager):
    CACHE: Path | None = None
    LAUNCHER: Path | None = None
    JAILS: dict[str, dict[str, object]] = {}
    exec = _scope["exec"]

    def _claim_mutable_files(self, sid: str) -> None:
        entry = self._sandboxes[sid]
        record = self.JAILS[str(entry["root"])]
        inside: Path = record["inside"]  # type: ignore[assignment]
        jail: Path = record["jail"]  # type: ignore[assignment]
        assert not inside.is_symlink() and inside.is_relative_to(jail)
        for directory, dirs, names in os.walk(inside, followlinks=False):
            for path in [Path(directory), *(Path(directory) / n for n in dirs + names)]:
                info = path.lstat()
                if info.st_uid != 65534 or info.st_gid != 65534:
                    os.lchown(path, 65534, 65534)

    def write_file(self, path: str, content: str):
        super().write_file(path, content)
        self._claim_mutable_files(self._default_sandbox_id)

    def _copy_to_sandbox(self, sandbox_id: str, src: Path, dst: Path):
        super()._copy_to_sandbox(sandbox_id, src, dst)
        self._claim_mutable_files(sandbox_id)

    def start(self) -> str:
        assert self.CACHE and self.LAUNCHER and os.geteuid() == 0
        sid = super().start()
        nominal: Path = self._sandboxes[sid]["root"]
        assert (
            nominal.is_absolute()
            and nominal.parent == Path(tempfile.gettempdir())
            and nominal.name.startswith("swegemma_sandbox_")
        )
        jail = Path(tempfile.mkdtemp(prefix="gemma_chroot_"))
        jail.chmod(0o755)
        inside = jail / str(nominal).lstrip("/")
        record: dict[str, object] = {
            "jail": jail,
            "launcher": self.LAUNCHER,
            "nominal": nominal,
            "manager": self,
            "sid": sid,
            "inside": inside,
        }
        self.JAILS[str(nominal)] = record
        try:
            for top in self.CACHE.iterdir():
                if top.is_dir():

                    def link_or_copy(src: str, dst: str) -> None:
                        try:
                            os.link(src, dst)
                        except OSError:
                            shutil.copyfile(src, dst)
                            shutil.copymode(src, dst)

                    shutil.copytree(top, jail / top.name, copy_function=link_or_copy, symlinks=False)

            inside.parent.mkdir(parents=True, exist_ok=True)
            os.rename(nominal, inside)
            nominal.symlink_to(inside, target_is_directory=True)
            for directory, dirs, names in os.walk(inside, followlinks=False):
                os.chown(directory, 65534, 65534)
                for name in dirs + names:
                    os.lchown(Path(directory) / name, 65534, 65534)
            (jail / "tmp").chmod(0o1777)
            dev = jail / "dev"
            dev.mkdir(exist_ok=True)
            for dev_name, minor in [("null", 3), ("zero", 5), ("random", 8), ("urandom", 9)]:
                os.mknod(dev / dev_name, stat.S_IFCHR | 0o666, os.makedev(1, minor))
                (dev / dev_name).chmod(0o666)
            assert not (jail / "proc").exists() and not (jail / "root").exists()
            return sid
        except BaseException:
            self.stop(sid)
            raise

    def stop(self, sandbox_id: str) -> None:
        entry = self._sandboxes.get(sandbox_id)
        record = self.JAILS.pop(str(entry["root"]), None) if entry else None
        if record:
            nominal: Path = record["nominal"]  # type: ignore[assignment]
            jail: Path = record["jail"]  # type: ignore[assignment]
            if nominal.is_symlink():
                assert nominal.resolve().is_relative_to(jail)
                nominal.unlink()
            shutil.rmtree(jail)
        super().stop(sandbox_id)


def configure_runtime(cache: Path, launcher: Path) -> None:
    assert not launcher.exists()
    launcher.write_text(LAUNCHER_SOURCE, encoding="utf-8")
    launcher.chmod(0o500)
    ChrootManager.CACHE = cache
    ChrootManager.LAUNCHER = launcher
