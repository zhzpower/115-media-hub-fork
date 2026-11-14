import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from ..core import *  # noqa: F401,F403

router = APIRouter()


async def _build_status_payload() -> Dict[str, Any]:
    """构造状态快照：内含多次同步 sqlite 查询，放到线程池避免阻塞事件循环。"""
    cfg = get_config()
    return await asyncio.to_thread(build_ui_state_payload, cfg)


@router.get("/events")
async def stream_events(request: Request) -> StreamingResponse:
    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=8)
    ui_event_subscribers.add(queue)
    try:
        # 首帧是全量状态，直接同步构造会卡住整个事件循环（每开一个页面都会触发）
        payload = await _build_status_payload()
        queue.put_nowait(json.dumps(payload, ensure_ascii=False))
    except Exception:
        ui_event_subscribers.discard(queue)
        raise

    async def event_stream() -> AsyncIterator[str]:
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=UI_HEARTBEAT_SECONDS)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                yield f"retry: {UI_EVENT_RETRY_MS}\nevent: state\ndata: {payload}\n\n"
        finally:
            ui_event_subscribers.discard(queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/status-summary")
async def get_status_summary(request: Request) -> Dict[str, Any]:
    return await _build_status_payload()
