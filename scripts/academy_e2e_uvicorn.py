"""E2E-only uvicorn driver: mounts the academy router at runtime.

EN: main.py is owned by the integrator (Agent AA must not modify it). This
    driver exists ONLY for the academy browser smoke: it mounts
    backend.app.api.academy.router with the exact ordering the integrator
    will apply (registered BEFORE the SPA catch-all
    @app.get("/{full_path:path}"), together with the other API routers),
    then serves the app on loopback. It is NOT a production entry point and
    changes nothing on disk.

    ZH: 仅限 E2E 的 uvicorn 驱动。main.py 归集成者所有(Agent AA 不得修改),
        本驱动只服务 academy 浏览器冒烟: 运行时按集成者最终接线顺序(在 SPA
        catch-all @app.get("/{full_path:path}") 之前、与其余 API 路由同块)
        挂载 academy 路由, 然后 loopback 起服务。非生产入口, 不改任何文件。

Run / 运行:
    PYTHONPATH=. ACADEMY_E2E_PORT=8907 python scripts/academy_e2e_uvicorn.py
"""
from __future__ import annotations

import os

import uvicorn

from backend.app.api import academy
from backend.app.main import app


def mount_academy_before_catchall() -> None:
    """Insert academy routes before the SPA catch-all (integration preview).

    ZH: 把 academy 路由插到 SPA catch-all 之前(集成接线预览) — catch-all 按
        注册顺序会遮蔽其后的一切 GET 路由, 顺序错误会使 academy GET 全部 404。
    """
    snapshot = list(app.router.routes)
    app.include_router(academy.router, prefix="/api/v1")
    added = list(app.router.routes[len(snapshot):])
    rest = list(app.router.routes[:len(snapshot)])
    catchall_idx = next(
        (i for i, r in enumerate(rest) if "full_path" in str(getattr(r, "path", ""))),
        None,
    )
    if catchall_idx is not None:
        app.router.routes = rest[:catchall_idx] + added + rest[catchall_idx:]


if __name__ == "__main__":
    mount_academy_before_catchall()
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("ACADEMY_E2E_PORT", "8907")))
