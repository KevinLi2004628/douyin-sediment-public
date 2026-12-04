"""Keep every sediment entry point away from the vaults the user protects."""

from __future__ import annotations

import os
from pathlib import Path

PROTECTED_VAULTS_ENV = "DOUYIN_SEDIMENT_PROTECTED_VAULTS"
ALLOWED_TARGET_ENV = "DOUYIN_SEDIMENT_ALLOWED_TARGET"


def _same_or_inside(path: Path, other: Path) -> bool:
    """True when ``path`` is ``other`` or lies below it, however either is spelled."""
    for candidate in (path, *path.parents):
        try:
            if candidate.exists() and candidate.samefile(other):
                return True
        except OSError:
            continue
    return False


def protected_vaults() -> tuple[Path, ...]:
    raw = os.environ.get(PROTECTED_VAULTS_ENV, "")
    paths = tuple(Path(item.strip()).expanduser() for item in raw.split(os.pathsep) if item.strip())
    if not paths:
        raise ValueError(f"请设置 {PROTECTED_VAULTS_ENV}，列出绝不能写入的真实 Vault 路径")
    return paths


def allowed_target() -> Path | None:
    """The one protected vault production may write to, or ``None`` when not set."""
    raw = os.environ.get(ALLOWED_TARGET_ENV, "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_dir():
        raise ValueError(f"{ALLOWED_TARGET_ENV} 指向的目录不存在，请核对拼写：{path}")
    return path


def _same(path: Path, other: Path) -> bool:
    try:
        return path.exists() and other.exists() and path.samefile(other)
    except OSError:
        return False


def is_allowed_target(vault: Path, protected: tuple[Path, ...], allowed: Path | None) -> bool:
    """True only when ``vault`` is ``allowed`` and ``allowed`` is itself a protected vault."""
    if allowed is None:
        return False
    if not any(_same(allowed, item) for item in protected):
        raise ValueError(f"{ALLOWED_TARGET_ENV} 必须正好是受保护列表里的某个 Vault")
    return _same(vault, allowed)


def check_vault_not_protected(
    vault: Path, protected: tuple[Path, ...], allowed: Path | None = None
) -> None:
    """Refuse a vault that is, sits inside, or contains any protected vault.

    Comparison uses filesystem identity (``samefile``), so symlink aliases,
    renamed folders and case variants cannot slip past a name check. The single
    exception is the vault named in ``allowed``, and only that exact directory.
    """
    others = protected
    if is_allowed_target(vault, protected, allowed):
        others = tuple(item for item in protected if not _same(item, vault))
    check_outside_protected(
        vault, others, "该目录是受保护的 Vault，或与它互相包含，请选择独立的测试 Vault"
    )


def check_outside_protected(path: Path, protected: tuple[Path, ...], message: str) -> None:
    for item in protected:
        if not item.exists():
            raise ValueError(f"受保护的 Vault 路径不存在，请核对拼写：{item}")
        if _same_or_inside(path, item) or _same_or_inside(item, path):
            raise ValueError(message)


def check_working_paths(
    vault: Path,
    state: Path,
    profile: Path | None,
    protected: tuple[Path, ...],
    allowed: Path | None = None,
) -> None:
    """The vault is unprotected or the allowed one; state and profile always stay clear."""
    check_vault_not_protected(vault, protected, allowed)
    check_outside_protected(state, protected, "状态目录位于受保护的 Vault 内或包含它，请换到别处")
    if profile is not None:
        check_outside_protected(
            profile, protected, "专用浏览器目录位于受保护的 Vault 内或包含它，请换到别处"
        )
