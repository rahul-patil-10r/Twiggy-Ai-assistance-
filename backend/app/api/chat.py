"""Phase 6 Chat API: multi-turn sessions, G1 SSE streaming trace, and G2 order memory.

Note on 3-Layer Defense:
This REST route handles session persistence (`chat_sessions`/`chat_messages`) and
reads the user's own past-order summary (G2 memory) strictly by `current_user.id`.
All ordering actions performed by Genie still go EXCLUSIVELY through `/mcp` via
`GenieAgent` + the caller's Bearer JWT token.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

from backend.app.agent import GenieAgent, GenieStreamEvent, GenieTurnResult
from backend.app.api.deps import bearer_scheme, get_current_user
from backend.app.database.db import get_db
from backend.app.database.models import (
    ChatMessage,
    ChatSession,
    Order,
    OrderStatusEnum,
    User,
    UserProfile,
)

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatSessionCreateRequest(BaseModel):
    title: str = Field(default="New Order Chat", min_length=1, max_length=160)


class ChatMessageOut(BaseModel):
    id: int
    role: str
    content: str
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime


class ChatSessionSummaryOut(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class ChatSessionDetailOut(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    messages: list[ChatMessageOut] = Field(default_factory=list)


class ChatMemoryOut(BaseModel):
    past_order_count: int
    favorite_restaurants: list[dict[str, Any]] = Field(default_factory=list)
    favorite_dishes: list[dict[str, Any]] = Field(default_factory=list)
    summary_text: str | None = None


class ChatTurnRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = None


class ChatTurnResponse(BaseModel):
    session_id: str
    reply: str
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    guardrail_flags: list[str] = Field(default_factory=list)
    usage: dict[str, Any] = Field(default_factory=dict)
    latency_ms: float = 0.0
    model: str = ""
    memory_used: bool = False


def build_user_order_memory(db: Session, user_id: str, *, limit: int = 20) -> ChatMemoryOut:
    """Build G2 preference memory summary from the user's own non-cancelled past orders."""
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
        .where(
            Order.user_id == user_id,
            Order.status != OrderStatusEnum.CANCELLED.value,
        )
        .order_by(desc(Order.created_at))
        .limit(limit)
    )
    orders = list(db.scalars(stmt).all())
    if not orders:
        return ChatMemoryOut(past_order_count=0)

    rest_counts: Counter[tuple[str, str]] = Counter()
    dish_counts: Counter[tuple[str, str, str]] = Counter()
    for order in orders:
        rest_name = order.restaurant.name if order.restaurant else order.restaurant_id
        rest_counts[(order.restaurant_id, rest_name)] += 1
        for item in order.items:
            dish_counts[(item.dish_id, item.dish_name, rest_name)] += item.quantity

    fav_rests = [
        {"restaurant_id": rid, "name": rname, "orders": count}
        for (rid, rname), count in rest_counts.most_common(3)
    ]
    fav_dishes = [
        {"dish_id": did, "name": dname, "restaurant_name": rname, "quantity_ordered": count}
        for (did, dname, rname), count in dish_counts.most_common(5)
    ]

    lines = [f"User has {len(orders)} past non-cancelled order(s):"]
    if fav_rests:
        lines.append(
            "- Favorite restaurants: "
            + ", ".join(f"{r['name']} ({r['restaurant_id']}, {r['orders']}x)" for r in fav_rests)
        )
    if fav_dishes:
        lines.append(
            "- Frequently ordered dishes: "
            + ", ".join(
                f"{d['name']} [{d['dish_id']}] from {d['restaurant_name']} ({d['quantity_ordered']}x)"
                for d in fav_dishes
            )
        )
    latest = orders[0]
    latest_name = latest.restaurant.name if latest.restaurant else latest.restaurant_id
    lines.append(
        f"- Most recent order: {latest.id} from {latest_name} (₹{latest.total_amount}, status={latest.status})."
    )
    return ChatMemoryOut(
        past_order_count=len(orders),
        favorite_restaurants=fav_rests,
        favorite_dishes=fav_dishes,
        summary_text="\n".join(lines),
    )


def _get_user_context(db: Session, user: User) -> dict[str, Any]:
    profile = db.get(UserProfile, user.id)
    ctx: dict[str, Any] = {}
    if profile is not None:
        if profile.full_name:
            ctx["name"] = profile.full_name
        ctx.update(
            {
                "city": profile.city,
                "diet": profile.diet,
                "allergens": list(profile.allergens or []),
                "default_budget": profile.default_budget,
                "address_text": profile.address_text,
            }
        )
    return ctx


def _load_or_create_session(
    db: Session,
    user_id: str,
    session_id: str | None,
    first_message: str,
) -> ChatSession:
    if session_id:
        stmt = (
            select(ChatSession)
            .options(selectinload(ChatSession.messages))
            .where(ChatSession.id == session_id, ChatSession.user_id == user_id)
        )
        session = db.scalars(stmt).first()
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chat session not found.",
            )
        return session

    title = first_message.strip()[:80] or "New Order Chat"
    session = ChatSession(user_id=user_id, title=title)
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


def _history_dicts(session: ChatSession, *, max_messages: int = 24) -> list[dict[str, Any]]:
    messages = sorted(session.messages or [], key=lambda m: (m.created_at, m.id or 0))
    recent = messages[-max_messages:]
    return [
        {
            "role": m.role,
            "content": m.content,
            "tool_calls": list(m.tool_calls or []),
        }
        for m in recent
    ]


def _build_agent(
    request: Request,
    bearer_token: str,
    user_context: dict[str, Any],
    memory_summary: str | None,
) -> GenieAgent:
    mcp_transport = getattr(request.app.state, "genie_mcp_transport", None)
    mcp_server_url = getattr(request.app.state, "genie_mcp_server_url", None)
    gemini_client = getattr(request.app.state, "genie_gemini_client", None)
    return GenieAgent(
        bearer_token,
        user_context=user_context,
        memory_summary=memory_summary,
        server_url=mcp_server_url,
        mcp_transport=mcp_transport,
        gemini_client=gemini_client,
    )


@router.post("/sessions", response_model=ChatSessionSummaryOut, status_code=status.HTTP_201_CREATED)
def create_session(
    payload: ChatSessionCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionSummaryOut:
    session = ChatSession(user_id=current_user.id, title=payload.title.strip())
    db.add(session)
    db.commit()
    db.refresh(session)
    return ChatSessionSummaryOut(
        id=session.id,
        title=session.title,
        created_at=session.created_at,
        updated_at=session.updated_at,
        message_count=0,
    )


@router.get("/sessions", response_model=list[ChatSessionSummaryOut])
def list_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ChatSessionSummaryOut]:
    stmt = (
        select(ChatSession)
        .options(selectinload(ChatSession.messages))
        .where(ChatSession.user_id == current_user.id)
        .order_by(desc(ChatSession.updated_at))
    )
    sessions = list(db.scalars(stmt).all())
    return [
        ChatSessionSummaryOut(
            id=s.id,
            title=s.title,
            created_at=s.created_at,
            updated_at=s.updated_at,
            message_count=len(s.messages or []),
        )
        for s in sessions
    ]


@router.get("/sessions/{session_id}", response_model=ChatSessionDetailOut)
def get_session(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionDetailOut:
    stmt = (
        select(ChatSession)
        .options(selectinload(ChatSession.messages))
        .where(ChatSession.id == session_id, ChatSession.user_id == current_user.id)
    )
    session = db.scalars(stmt).first()
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chat session not found.",
        )
    ordered = sorted(session.messages or [], key=lambda m: (m.created_at, m.id or 0))
    return ChatSessionDetailOut(
        id=session.id,
        title=session.title,
        created_at=session.created_at,
        updated_at=session.updated_at,
        messages=[
            ChatMessageOut(
                id=m.id,
                role=m.role,
                content=m.content,
                tool_calls=list(m.tool_calls or []),
                created_at=m.created_at,
            )
            for m in ordered
        ],
    )


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_session(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    stmt = select(ChatSession).where(
        ChatSession.id == session_id, ChatSession.user_id == current_user.id
    )
    session = db.scalars(stmt).first()
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Chat session not found.",
        )
    db.delete(session)
    db.commit()


@router.get("/memory", response_model=ChatMemoryOut)
def get_memory(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatMemoryOut:
    return build_user_order_memory(db, current_user.id)


@router.post("", response_model=ChatTurnResponse)
async def chat_turn(
    request: Request,
    payload: ChatTurnRequest,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatTurnResponse:
    session = _load_or_create_session(db, current_user.id, payload.session_id, payload.message)
    history = _history_dicts(session)
    user_ctx = _get_user_context(db, current_user)
    memory = build_user_order_memory(db, current_user.id)

    db.add(ChatMessage(session_id=session.id, role="user", content=payload.message.strip(), tool_calls=[]))
    db.commit()

    agent = _build_agent(request, credentials.credentials, user_ctx, memory.summary_text)
    result: GenieTurnResult = await agent.run_turn(payload.message, history=history)

    serialized_calls = [tc.model_dump(mode="json") for tc in result.tool_calls]
    db.add(
        ChatMessage(
            session_id=session.id,
            role="assistant",
            content=result.reply,
            tool_calls=serialized_calls,
        )
    )
    db.commit()

    return ChatTurnResponse(
        session_id=session.id,
        reply=result.reply,
        tool_calls=serialized_calls,
        guardrail_flags=result.guardrail_flags,
        usage=result.usage.model_dump(mode="json"),
        latency_ms=result.latency_ms,
        model=result.model,
        memory_used=bool(memory.summary_text),
    )


@router.post("/stream")
async def chat_stream(
    request: Request,
    payload: ChatTurnRequest,
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    session = _load_or_create_session(db, current_user.id, payload.session_id, payload.message)
    session_id = session.id
    history = _history_dicts(session)
    user_ctx = _get_user_context(db, current_user)
    memory = build_user_order_memory(db, current_user.id)
    cleaned_msg = payload.message.strip()

    db.add(ChatMessage(session_id=session_id, role="user", content=cleaned_msg, tool_calls=[]))
    db.commit()

    agent = _build_agent(request, credentials.credentials, user_ctx, memory.summary_text)
    db_factory = request.app.dependency_overrides.get(get_db, get_db)

    async def _event_generator():
        yield GenieStreamEvent(
            event="session",
            data={"session_id": session_id, "memory_used": bool(memory.summary_text)},
        ).to_sse()

        final_done: dict[str, Any] | None = None
        try:
            async for ev in agent.stream_turn(cleaned_msg, history=history):
                if ev.event == "done":
                    final_done = ev.data
                    enriched = dict(ev.data)
                    enriched["session_id"] = session_id
                    enriched["memory_used"] = bool(memory.summary_text)
                    yield GenieStreamEvent(event="done", data=enriched).to_sse()
                else:
                    yield ev.to_sse()
        except Exception as exc:
            yield GenieStreamEvent(
                event="error",
                data={"session_id": session_id, "message": str(exc)},
            ).to_sse()
            return

        if final_done is not None:
            gen = db_factory()
            try:
                save_db = next(gen)
                save_db.add(
                    ChatMessage(
                        session_id=session_id,
                        role="assistant",
                        content=str(final_done.get("reply") or ""),
                        tool_calls=list(final_done.get("tool_calls") or []),
                    )
                )
                save_db.commit()
            finally:
                try:
                    next(gen)
                except StopIteration:
                    pass

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
