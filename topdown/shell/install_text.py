"""Install commands Topdown prints (setup, doctor hints, README): one GitHub URL, no PyPI."""

REPO_URL = "git+https://github.com/HughN7/topdown"
INSTALL_COMMAND = f"uv tool install {REPO_URL}"
REINSTALL_COMMAND = f"uv tool install --reinstall {REPO_URL}"


# [L3] Reinstall Command That Adds One Optional Extra (`topdown-arch[<extra>]`) From The Repo
def extra_install_command(extra: str) -> str:
    return f'uv tool install --reinstall "topdown-arch[{extra}] @ {REPO_URL}"'
